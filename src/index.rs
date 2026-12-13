#![allow(clippy::new_ret_no_self)]

use std::collections::HashMap;

use pyo3::{exceptions, prelude::*, types::PyAny};

use crate::{
    directory::open_directory,
    document::{extract_value_for_type, Document},
    get_field,
    parser_error::QueryParserErrorIntoPy,
    query::Query,
    schema::Schema,
    searcher::{Order, Searcher},
    to_pyerr,
    tokenizer::TextAnalyzer as PyTextAnalyzer,
};
use tantivy as tv;
use tantivy::{
    schema::{
        document::TantivyDocument, NamedFieldDocument, OwnedValue as Value,
        Term,
    },
    tokenizer::{
        Language, LowerCaser, RemoveLongFilter, SimpleTokenizer, Stemmer,
        TextAnalyzer,
    },
};

const RELOAD_POLICY: &str = "commit";

/// IndexWriter is the user entry-point to add documents to the index.
///
/// To create an IndexWriter first create an Index and call the writer() method
/// on the index object.
#[pyclass(module = "tantivy.tantivy")]
pub(crate) struct IndexWriter {
    inner_index_writer: Option<tv::IndexWriter>,
    schema: tv::schema::Schema,
}

impl IndexWriter {
    fn inner(&self) -> PyResult<&tv::IndexWriter> {
        self.inner_index_writer.as_ref().ok_or_else(|| {
            exceptions::PyRuntimeError::new_err(
                "IndexWriter was consumed and no longer in a valid state",
            )
        })
    }

    fn inner_mut(&mut self) -> PyResult<&mut tv::IndexWriter> {
        self.inner_index_writer.as_mut().ok_or_else(|| {
            exceptions::PyRuntimeError::new_err(
                "IndexWriter was consumed and no longer in a valid state",
            )
        })
    }

    fn take_inner(&mut self) -> PyResult<tv::IndexWriter> {
        self.inner_index_writer.take().ok_or_else(|| {
            exceptions::PyRuntimeError::new_err(
                "IndexWriter was consumed and no longer in a valid state",
            )
        })
    }
}

impl Drop for IndexWriter {
    /// Dropping a tantivy `IndexWriter` joins its indexing threads and
    /// releases the writer lock, which for an object store index is a network
    /// request. Python drops the writer with the GIL held, so release it
    /// meanwhile rather than block every other Python thread.
    fn drop(&mut self) {
        if let Some(writer) = self.inner_index_writer.take() {
            Python::attach(|py| py.detach(move || drop(writer)));
        }
    }
}

#[pymethods]
impl IndexWriter {
    /// Add a document to the index.
    ///
    /// If the indexing pipeline is full, this call may block.
    ///
    /// Returns an `opstamp`, which is an increasing integer that can be used
    /// by the client to align commits with its own document queue.
    /// The `opstamp` represents the number of documents that have been added
    /// since the creation of the index.
    pub fn add_document(
        &mut self,
        py: Python,
        doc: &Document,
    ) -> PyResult<u64> {
        py.detach(move || {
            let named_doc = NamedFieldDocument(doc.field_values.clone());
            let doc =
                TantivyDocument::convert_named_doc(&self.schema, named_doc)
                    .map_err(to_pyerr)?;
            self.inner()?.add_document(doc).map_err(to_pyerr)
        })
    }

    /// Helper for the `add_document` method, but passing a json string.
    ///
    /// If the indexing pipeline is full, this call may block.
    ///
    /// Returns an `opstamp`, which is an increasing integer that can be used
    /// by the client to align commits with its own document queue.
    /// The `opstamp` represents the number of documents that have been added
    /// since the creation of the index.
    pub fn add_json(&mut self, py: Python, json: &str) -> PyResult<u64> {
        py.detach(move || {
            let doc = TantivyDocument::parse_json(&self.schema, json)
                .map_err(to_pyerr)?;
            let opstamp = self.inner()?.add_document(doc);
            opstamp.map_err(to_pyerr)
        })
    }

    /// Commits all of the pending changes
    ///
    /// A call to commit blocks. After it returns, all of the document that
    /// were added since the last commit are published and persisted.
    ///
    /// In case of a crash or an hardware failure (as long as the hard disk is
    /// spared), it will be possible to resume indexing from this point.
    ///
    /// Returns the `opstamp` of the last document that made it in the commit.
    fn commit(&mut self, py: Python) -> PyResult<u64> {
        py.detach(move || self.inner_mut()?.commit().map_err(to_pyerr))
    }

    /// Rollback to the last commit
    ///
    /// This cancels all of the update that happened before after the last
    /// commit. After calling rollback, the index is in the same state as it
    /// was after the last commit.
    fn rollback(&mut self, py: Python) -> PyResult<u64> {
        py.detach(move || self.inner_mut()?.rollback().map_err(to_pyerr))
    }

    /// Detect and removes the files that are not used by the index anymore.
    fn garbage_collect_files(&mut self, py: Python) -> PyResult<()> {
        py.detach(move || {
            use futures::executor::block_on;
            block_on(self.inner()?.garbage_collect_files())
                .map_err(to_pyerr)?;
            Ok(())
        })
    }

    /// Deletes all documents from the index.
    fn delete_all_documents(&mut self, py: Python) -> PyResult<()> {
        py.detach(move || {
            self.inner()?.delete_all_documents().map_err(to_pyerr)?;
            Ok(())
        })
    }

    /// The opstamp of the last successful commit.
    ///
    /// This is the opstamp the index will rollback to if there is a failure
    /// like a power surge.
    ///
    /// This is also the opstamp of the commit that is currently available
    /// for searchers.
    #[getter]
    fn commit_opstamp(&self, py: Python) -> PyResult<u64> {
        py.detach(move || Ok(self.inner()?.commit_opstamp()))
    }

    /// Deprecated alias of `delete_documents_by_term`. Calling it emits a
    /// `DeprecationWarning`; use `delete_documents_by_term` or
    /// `delete_documents_by_query` instead.
    fn delete_documents(
        &mut self,
        py: Python,
        field_name: &str,
        field_value: &Bound<PyAny>,
    ) -> PyResult<u64> {
        PyErr::warn(
            py,
            &py.get_type::<exceptions::PyDeprecationWarning>(),
            c"delete_documents is deprecated; use delete_documents_by_term or delete_documents_by_query instead",
            1,
        )?;
        self.delete_documents_by_term(py, field_name, field_value)
    }

    /// Delete all documents containing a given term.
    ///
    /// This method does not parse the given term and it expects the term to be
    /// already tokenized according to any tokenizers attached to the field. This
    /// can often result in surprising behaviour. For example, if you want to store
    /// UUIDs as text in a field, and those values have hyphens, and you use the
    /// default tokenizer which removes punctuation, you will not be able to delete
    /// a document added with particular UUID, by passing the same UUID to this
    /// method. In such workflows where deletions are required, particularly with
    /// string values, it is strongly recommended to use the
    /// "raw" tokenizer as this will match exactly. In situations where you do
    /// want tokenization to be applied, it is recommended to instead use the
    /// `delete_documents_by_query` method instead, which will delete documents
    /// matching the given query using the same query parser as used in search queries.
    ///
    /// Args:
    ///     field_name (str): The field name for which we want to filter deleted docs.
    ///     field_value (PyAny): Python object with the value we want to filter.
    ///
    /// Raises ValueError if the field is missing from the schema, if an unsigned
    /// field receives a negative integer or a string, or if an IP address field
    /// receives an invalid address.
    fn delete_documents_by_term(
        &mut self,
        py: Python,
        field_name: &str,
        field_value: &Bound<PyAny>,
    ) -> PyResult<u64> {
        let field = get_field(&self.schema, field_name)?;
        // Use the schema's type as in make_term. The term dictionary compares
        // value bytes without the type tag, so a mistyped term can miss the
        // intended document or delete a different one.
        let field_type =
            self.schema.get_field_entry(field).field_type().value_type();
        let value =
            extract_value_for_type(field_value, field_type, field_name)?;
        py.detach(move || {
            let term = match value {
                Value::Null => {
                    return Err(exceptions::PyValueError::new_err(format!(
                        "Field `{field_name}` is null type not deletable."
                    )))
                },
                Value::Str(text) => Term::from_field_text(field, &text),
                Value::U64(num) => Term::from_field_u64(field, num),
                Value::I64(num) => Term::from_field_i64(field, num),
                Value::F64(num) => Term::from_field_f64(field, num),
                Value::Date(d) => crate::make_date_term(&self.schema, field, d),
                Value::Facet(facet) => Term::from_facet(field, &facet),
                Value::Bytes(_) => {
                    return Err(exceptions::PyValueError::new_err(format!(
                        "Field `{field_name}` is bytes type not deletable."
                    )))
                }
                Value::PreTokStr(_pretok) => {
                    return Err(exceptions::PyValueError::new_err(format!(
                        "Field `{field_name}` is pretokenized. This is not authorized for delete."
                    )))
                }
                Value::Array(_) => {
                    return Err(exceptions::PyValueError::new_err(format!(
                        "Field `{field_name}` is array type not deletable."
                    )))
                }
                Value::Object(_) => {
                    return Err(exceptions::PyValueError::new_err(format!(
                        "Field `{field_name}` is json object type not deletable."
                    )))
                },
                Value::Bool(b) => Term::from_field_bool(field, b),
                Value::IpAddr(i) => Term::from_field_ip_addr(field, i),
                Value::Custom(_) => {
                    return Err(exceptions::PyValueError::new_err(format!(
                        "Field `{field_name}` is custom type not deletable."
                    )))
                }
            };
            Ok(self.inner()?.delete_term(term))
        })
    }

    /// Delete all documents matching a given query.
    ///
    /// Example:
    ///
    ///     ```python
    ///     schema_builder = SchemaBuilder()
    ///     schema_builder.add_text_field("title", fast=True)
    ///     schema = schema_builder.build()
    ///     index = Index(schema)
    ///     writer = index.writer()
    ///     source_doc = {
    ///         "title": "Here is some text"
    ///     }
    ///     writer.add_json(json.dumps(source_doc))
    ///     writer.commit()
    ///     writer.wait_merging_threads()
    ///
    ///     query = index.parse_query("title:text")
    ///     writer = index.writer()
    ///     writer.delete_documents_by_query(query)
    ///     writer.commit()
    ///     writer.wait_merging_threads()
    ///     ```
    ///
    /// Args:
    ///    query (Query): The query to filter the deleted documents.
    ///
    /// If the query is not valid raises ValueError exception.
    /// If the query is not supported raises Exception.
    fn delete_documents_by_query(
        &mut self,
        py: Python,
        query: &Query,
    ) -> PyResult<u64> {
        let q = query.inner.box_clone();
        py.detach(move || self.inner()?.delete_query(q).map_err(to_pyerr))
    }

    /// If there are some merging threads, blocks until they all finish
    /// their work and then drop the `IndexWriter`.
    ///
    /// This will consume the `IndexWriter`. Further accesses to the
    /// object will result in an error.
    pub fn wait_merging_threads(&mut self, py: Python) -> PyResult<()> {
        py.detach(move || {
            self.take_inner()?.wait_merging_threads().map_err(to_pyerr)
        })
    }

    pub fn __enter__(slf: Py<Self>) -> Py<Self> {
        slf
    }

    pub fn __exit__(
        &mut self,
        py: Python,
        _exc_type: Py<PyAny>,
        _exc_value: Py<PyAny>,
        _traceback: Py<PyAny>,
    ) {
        let _ = self.commit(py);
        let _ = self.wait_merging_threads(py);
    }
}

/// Create a new index object.
///
/// Args:
///     schema (Schema): The schema of the index.
///     path (str, optional): Where the index should be stored: a filesystem
///         path, or an object store URI such as `s3://bucket/prefix`,
///         `gs://bucket/prefix` or `az://container/prefix`. If no path is
///         provided, the index will be stored in memory.
///     reuse (bool, optional): Should we open an existing index if one exists
///         or always create a new one.
///     sort_by_field (str, optional): Store documents sorted by this field,
///         which must be a single-valued fast field of type int, unsigned,
///         float, date, text or bytes. Applies only when the index is
///         created: an existing index that is opened keeps its own sorting.
///     sort_order (Order, optional): The direction of `sort_by_field`.
///         Defaults to `Order.Asc`.
///     storage_options (dict[str, str], optional): Settings for the object
///         store, such as credentials, region or endpoint, overriding the
///         provider's environment variables. Only valid with an object
///         store URI.
///     credential_provider (callable, optional): Supplies object store
///         credentials, for example `tantivy.CredentialProviderAWS()`. A
///         callable taking no arguments and returning `(credentials,
///         expiry)`, where `expiry` is a Unix timestamp or None. It is
///         called again shortly before the credentials expire.
///
/// If an index already exists it will be opened and reused. Raises OSError
/// if there was a problem during the opening or creation of the index.
#[pyclass(module = "tantivy.tantivy")]
pub(crate) struct Index {
    pub(crate) index: tv::Index,
    reader: tv::IndexReader,
}

#[pymethods]
impl Index {
    /// Open an existing index.
    ///
    /// Args:
    ///     path (str): A filesystem path or an object store URI.
    ///     storage_options (dict[str, str], optional): Object store settings;
    ///         see `Index`.
    ///     credential_provider (callable, optional): Supplies object store
    ///         credentials; see `Index`.
    #[staticmethod]
    #[pyo3(signature = (path, storage_options = None, credential_provider = None))]
    fn open(
        py: Python,
        path: &str,
        storage_options: Option<HashMap<String, String>>,
        credential_provider: Option<Py<PyAny>>,
    ) -> PyResult<Index> {
        py.detach(move || {
            let directory =
                open_directory(path, storage_options, credential_provider)?;
            let index = tv::Index::open(directory).map_err(to_pyerr)?;

            Index::register_custom_text_analyzers(&index);

            let reader = index.reader().map_err(to_pyerr)?;
            Ok(Index { index, reader })
        })
    }

    #[new]
    #[pyo3(signature = (schema, path = None, reuse = true, sort_by_field = None, sort_order = Order::Asc, storage_options = None, credential_provider = None))]
    // Mirrors the Python signature, which takes these as keyword arguments.
    #[allow(clippy::too_many_arguments)]
    fn new(
        py: Python,
        schema: &Schema,
        path: Option<&str>,
        reuse: bool,
        sort_by_field: Option<String>,
        sort_order: Order,
        storage_options: Option<HashMap<String, String>>,
        credential_provider: Option<Py<PyAny>>,
    ) -> PyResult<Self> {
        py.detach(move || {
            let settings = tv::IndexSettings {
                sort_by_field: sort_by_field.map(|field| {
                    tv::IndexSortByField {
                        field,
                        order: sort_order.into(),
                    }
                }),
                ..tv::IndexSettings::default()
            };
            let index = match path {
                Some(p) => {
                    let directory = open_directory(
                        p,
                        storage_options,
                        credential_provider,
                    )?;
                    if reuse {
                        tv::Index::builder()
                            .schema(schema.inner.clone())
                            .settings(settings)
                            .open_or_create(directory)
                    } else {
                        tv::Index::create(
                            directory,
                            schema.inner.clone(),
                            settings,
                        )
                    }
                }
                None if storage_options.is_some()
                    || credential_provider.is_some() =>
                {
                    return Err(exceptions::PyValueError::new_err(
                        "storage_options and credential_provider require an \
                         object store URI as path",
                    ))
                }
                None => tv::Index::builder()
                    .schema(schema.inner.clone())
                    .settings(settings)
                    .create_in_ram(),
            }
            .map_err(to_pyerr)?;

            Index::register_custom_text_analyzers(&index);

            let reader = index.reader().map_err(to_pyerr)?;
            Ok(Index { index, reader })
        })
    }

    /// Create a `IndexWriter` for the index.
    ///
    /// The writer will be multithreaded and the provided heap size will be
    /// split between the given number of threads.
    ///
    /// Args:
    ///     overall_heap_size (int, optional): The total target heap memory usage of
    ///         the writer. Tantivy requires that this can't be less
    ///         than 3000000 *per thread*. Lower values will result in more
    ///         frequent internal commits when adding documents (slowing down
    ///         write progress), and larger values will results in fewer
    ///         commits but greater memory usage. The best value will depend
    ///         on your specific use case.
    ///     num_threads (int, optional): The number of threads that the writer
    ///         should use. If this value is 0, tantivy will choose
    ///         automatically the number of threads.
    ///
    /// Raises ValueError if there was an error while creating the writer.
    #[pyo3(signature = (heap_size = 128_000_000, num_threads = 0))]
    fn writer(
        &self,
        py: Python,
        heap_size: usize,
        num_threads: usize,
    ) -> PyResult<IndexWriter> {
        py.detach(move || {
            let writer = match num_threads {
                0 => self.index.writer(heap_size),
                _ => self.index.writer_with_num_threads(num_threads, heap_size),
            }
            .map_err(to_pyerr)?;
            let schema = self.index.schema();
            Ok(IndexWriter {
                inner_index_writer: Some(writer),
                schema,
            })
        })
    }

    /// Configure the index reader.
    ///
    /// Args:
    ///     reload_policy (str, optional): The reload policy that the
    ///         IndexReader should use. Can be `Manual` or `OnCommit`.
    ///     num_warmers (int, optional): The number of searchers that the
    ///         reader should create.
    #[pyo3(signature = (reload_policy = RELOAD_POLICY, num_warmers = 0))]
    fn config_reader(
        &mut self,
        py: Python,
        reload_policy: &str,
        num_warmers: usize,
    ) -> Result<(), PyErr> {
        py.detach(move || {
            let reload_policy = reload_policy.to_lowercase();
            let reload_policy = match reload_policy.as_ref() {
                "commit" => tv::ReloadPolicy::OnCommitWithDelay,
                "on-commit" => tv::ReloadPolicy::OnCommitWithDelay,
                "oncommit" => tv::ReloadPolicy::OnCommitWithDelay,
                "manual" => tv::ReloadPolicy::Manual,
                _ => return Err(exceptions::PyValueError::new_err(
                    "Invalid reload policy, valid choices are: 'manual' and 'OnCommit'"
                ))
            };
            let builder = self.index.reader_builder();
            let builder = builder.reload_policy(reload_policy);
            let builder = if num_warmers > 0 {
                builder.num_warming_threads(num_warmers)
            } else {
                builder
            };

            self.reader = builder.try_into().map_err(to_pyerr)?;
            Ok(())
        })
    }

    /// Returns a searcher
    ///
    /// This method should be called every single time a search query is performed.
    /// The same searcher must be used for a given query, as it ensures the use of a consistent segment set.
    fn searcher(&self, py: Python) -> Searcher {
        py.detach(move || Searcher {
            inner: self.reader.searcher(),
        })
    }

    /// Check if the given path contains an existing index.
    /// Args:
    ///     path: The path or object store URI where tantivy will search for
    ///         an index.
    ///     storage_options (dict[str, str], optional): Object store settings;
    ///         see `Index`.
    ///     credential_provider (callable, optional): Supplies object store
    ///         credentials; see `Index`.
    ///
    /// Returns True if an index exists at the given path, False otherwise.
    ///
    /// Raises OSError if the directory cannot be opened.
    #[staticmethod]
    #[pyo3(signature = (path, storage_options = None, credential_provider = None))]
    fn exists(
        py: Python,
        path: &str,
        storage_options: Option<HashMap<String, String>>,
        credential_provider: Option<Py<PyAny>>,
    ) -> PyResult<bool> {
        py.detach(move || {
            let directory =
                open_directory(path, storage_options, credential_provider)?;
            tv::Index::exists(&*directory).map_err(to_pyerr)
        })
    }

    /// Check whether the index stored at `path` can be opened by this version
    /// of tantivy.
    ///
    /// Tantivy stores the index format version in each segment file. When that
    /// version falls outside the range supported by the installed tantivy, the
    /// index cannot be opened. This method reports that without raising, so a
    /// caller can decide how to handle an incompatible index (for example, by
    /// rebuilding it).
    ///
    /// Args:
    ///     path (str): The directory or object store URI containing the
    ///         index.
    ///     storage_options (dict[str, str], optional): Object store settings;
    ///         see `Index`.
    ///     credential_provider (callable, optional): Supplies object store
    ///         credentials; see `Index`.
    ///
    /// Returns True if the index is compatible, False if it was built with an
    /// unsupported index format version.
    ///
    /// Raises ValueError if no index could be found at the given path or if it
    /// could not be read for any other reason.
    #[staticmethod]
    #[pyo3(signature = (path, storage_options = None, credential_provider = None))]
    fn is_compatible(
        py: Python,
        path: &str,
        storage_options: Option<HashMap<String, String>>,
        credential_provider: Option<Py<PyAny>>,
    ) -> PyResult<bool> {
        py.detach(move || {
            let directory =
                open_directory(path, storage_options, credential_provider)?;
            match tv::Index::open(directory)
                .and_then(|index| index.reader().map(|_| ()))
            {
                Ok(()) => Ok(true),
                Err(tv::TantivyError::IncompatibleIndex(_)) => Ok(false),
                Err(e) => Err(to_pyerr(e)),
            }
        })
    }

    /// The schema of the current index.
    #[getter]
    fn schema(&self, py: Python) -> Schema {
        py.detach(move || {
            let schema = self.index.schema();
            Schema { inner: schema }
        })
    }

    /// Update searchers so that they reflect the state of the last .commit().
    ///
    /// If you set up the the reload policy to be on 'commit' (which is the
    /// default) every commit should be rapidly reflected on your IndexReader
    /// and you should not need to call reload() at all.
    fn reload(&self, py: Python) -> PyResult<()> {
        py.detach(move || self.reader.reload().map_err(to_pyerr))
    }

    /// Parse a query
    ///
    /// Args:
    ///     query: the query, following the tantivy query language.
    ///
    ///     default_fields_names (List[Field]): A list of fields used to search if no
    ///         field is specified in the query.
    ///
    ///     field_boosts: A dictionary keyed on field names which provides default boosts
    ///         for the query constructed by this method.
    ///
    ///     fuzzy_fields: A dictionary keyed on field names which provides (prefix, distance, transpose_cost_one)
    ///         triples making queries constructed by this method fuzzy against the given fields
    ///         and using the given parameters.
    ///         `prefix` determines if terms which are prefixes of the given term match the query.
    ///         `distance` determines the maximum Levenshtein distance between terms matching the query and the given term.
    ///         `transpose_cost_one` determines if transpositions of neighbouring characters are counted only once against the Levenshtein distance.
    ///
    ///     conjunction_by_default: If true, the query will be parsed as a conjunction query. Defaults to a disjunction query.
    ///
    ///     allow_regexes: If true, allow regexes in queries.
    #[pyo3(signature = (query, default_field_names = None, field_boosts = None, fuzzy_fields = None, conjunction_by_default = false, allow_regexes = false))]
    // Each argument is a distinct keyword in the exposed Python API.
    #[allow(clippy::too_many_arguments)]
    pub fn parse_query(
        &self,
        py: Python,
        query: &str,
        default_field_names: Option<Vec<String>>,
        field_boosts: Option<HashMap<String, tv::Score>>,
        fuzzy_fields: Option<HashMap<String, (bool, u8, bool)>>,
        conjunction_by_default: bool,
        allow_regexes: bool,
    ) -> PyResult<Query> {
        py.detach(move || {
            let parser = self.prepare_query_parser(
                default_field_names,
                field_boosts.unwrap_or_default(),
                fuzzy_fields.unwrap_or_default(),
                conjunction_by_default,
                allow_regexes,
            )?;

            let query = parser.parse_query(query).map_err(to_pyerr)?;

            Ok(Query { inner: query })
        })
    }

    /// Parse a query leniently.
    ///
    /// This variant parses invalid query on a best effort basis. If some part of the query can't
    /// reasonably be executed (range query without field, searching on a non existing field,
    /// searching without precising field when no default field is provided...), they may get turned
    /// into a "match-nothing" subquery.
    ///
    /// Args:
    ///     query: the query, following the tantivy query language.
    ///
    ///     default_fields_names (List[Field]): A list of fields used to search if no
    ///         field is specified in the query.
    ///
    ///     field_boosts: A dictionary keyed on field names which provides default boosts
    ///         for the query constructed by this method.
    ///
    ///     fuzzy_fields: A dictionary keyed on field names which provides (prefix, distance, transpose_cost_one)
    ///         triples making queries constructed by this method fuzzy against the given fields
    ///         and using the given parameters.
    ///         `prefix` determines if terms which are prefixes of the given term match the query.
    ///         `distance` determines the maximum Levenshtein distance between terms matching the query and the given term.
    ///         `transpose_cost_one` determines if transpositions of neighbouring characters are counted only once against the Levenshtein distance.
    ///
    ///     conjunction_by_default: If true, the query will be parsed as a conjunction query. Defaults to a disjunction query.
    ///
    ///     allow_regexes: If true, allow regexes in queries.
    ///
    /// Returns a tuple containing the parsed query and a list of errors.
    ///
    /// Raises ValueError if a field in `default_field_names` is not defined or marked as indexed.
    #[pyo3(signature = (query, default_field_names = None, field_boosts = None, fuzzy_fields = None, conjunction_by_default = false, allow_regexes = false))]
    // Each argument is a distinct keyword in the exposed Python API.
    #[allow(clippy::too_many_arguments)]
    pub fn parse_query_lenient(
        &self,
        py: Python,
        query: &str,
        default_field_names: Option<Vec<String>>,
        field_boosts: Option<HashMap<String, tv::Score>>,
        fuzzy_fields: Option<HashMap<String, (bool, u8, bool)>>,
        conjunction_by_default: bool,
        allow_regexes: bool,
    ) -> PyResult<(Query, Vec<Py<PyAny>>)> {
        let parser = self.prepare_query_parser(
            default_field_names,
            field_boosts.unwrap_or_default(),
            fuzzy_fields.unwrap_or_default(),
            conjunction_by_default,
            allow_regexes,
        )?;

        let (query, errors) =
            py.detach(move || parser.parse_query_lenient(query));

        let errors = errors
            .into_iter()
            .map(|err| err.into_py(py))
            // This is a rust idiom, but just in case you're not familiar
            // with it, we're converting from an iterator of PyResult<Py<PyAny>>
            // into a PyResult<Vec<Py<PyAny>>>, by specifying the `PyResult`
            // on the outside of the turbofish type signature.
            .collect::<PyResult<_>>()?;

        Ok((Query { inner: query }, errors))
    }

    /// Register a custom text analyzer by name. (Confusingly,
    /// this is one of the places where Tantivy uses 'tokenizer' to refer to a
    /// TextAnalyzer instance.)
    ///
    // Implementation notes: Skipped indirection of TokenizerManager.
    pub fn register_tokenizer(
        &self,
        py: Python,
        name: &str,
        analyzer: PyTextAnalyzer,
    ) {
        py.detach(move || {
            self.index.tokenizers().register(name, analyzer.analyzer);
        });
    }

    /// Register a custom text analyzer for fast fields by name. (Confusingly,
    /// this is one of the places where Tantivy uses 'tokenizer' to refer to a
    /// TextAnalyzer instance.)
    ///
    // Implementation notes: Skipped indirection of TokenizerManager.
    pub fn register_fast_field_tokenizer(
        &self,
        py: Python,
        name: &str,
        analyzer: PyTextAnalyzer,
    ) {
        py.detach(move || {
            self.index
                .fast_field_tokenizer()
                .register(name, analyzer.analyzer);
        });
    }
}

impl Index {
    fn prepare_query_parser(
        &self,
        default_field_names: Option<Vec<String>>,
        field_boosts: HashMap<String, tv::Score>,
        fuzzy_fields: HashMap<String, (bool, u8, bool)>,
        conjunction_by_default: bool,
        allow_regexes: bool,
    ) -> PyResult<tv::query::QueryParser> {
        let schema = self.index.schema();

        let default_fields = if let Some(default_field_names) =
            default_field_names
        {
            default_field_names.iter().map(|field_name| {
                let field = schema.get_field(field_name).map_err(|_err| {
                    exceptions::PyValueError::new_err(format!(
                        "Field `{field_name}` is not defined in the schema."
                    ))
                })?;

                let field_entry = schema.get_field_entry(field);
                if !field_entry.is_indexed() {
                    return Err(exceptions::PyValueError::new_err(
                        format!("Field `{field_name}` is not set as indexed in the schema.")
                    ));
                }

                Ok(field)
            }).collect::<PyResult<_>>()?
        } else {
            schema
                .fields()
                .filter(|(_, field_entry)| field_entry.is_indexed())
                .map(|(field, _)| field)
                .collect()
        };

        let mut parser =
            tv::query::QueryParser::for_index(&self.index, default_fields);

        if conjunction_by_default {
            parser.set_conjunction_by_default();
        }

        if allow_regexes {
            parser.allow_regexes();
        }

        for (field_name, boost) in field_boosts {
            let field = schema.get_field(&field_name).map_err(|_err| {
                exceptions::PyValueError::new_err(format!(
                    "Field `{field_name}` is not defined in the schema."
                ))
            })?;
            parser.set_field_boost(field, boost);
        }

        for (field_name, (prefix, distance, transpose_cost_one)) in fuzzy_fields
        {
            let field = schema.get_field(&field_name).map_err(|_err| {
                exceptions::PyValueError::new_err(format!(
                    "Field `{field_name}` is not defined in the schema."
                ))
            })?;
            parser.set_field_fuzzy(field, prefix, distance, transpose_cost_one);
        }

        Ok(parser)
    }

    fn register_custom_text_analyzers(index: &tv::Index) {
        let analyzers = [
            ("ar_stem", Language::Arabic),
            ("da_stem", Language::Danish),
            ("nl_stem", Language::Dutch),
            ("fi_stem", Language::Finnish),
            ("fr_stem", Language::French),
            ("de_stem", Language::German),
            ("el_stem", Language::Greek),
            ("hu_stem", Language::Hungarian),
            ("it_stem", Language::Italian),
            ("no_stem", Language::Norwegian),
            ("pt_stem", Language::Portuguese),
            ("ro_stem", Language::Romanian),
            ("ru_stem", Language::Russian),
            ("es_stem", Language::Spanish),
            ("sv_stem", Language::Swedish),
            ("ta_stem", Language::Tamil),
            ("tr_stem", Language::Turkish),
        ];

        for (name, lang) in &analyzers {
            let an = TextAnalyzer::builder(SimpleTokenizer::default())
                .filter(RemoveLongFilter::limit(40))
                .filter(LowerCaser)
                .filter(Stemmer::new(*lang))
                .build();
            index.tokenizers().register(name, an);
        }
    }
}
