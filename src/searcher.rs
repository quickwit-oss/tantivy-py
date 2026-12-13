#![allow(clippy::new_ret_no_self)]

use crate::{document::Document, query::Query, to_pyerr};
use pyo3::types::PyDict;
use pyo3::IntoPyObjectExt;
use pyo3::{basic::CompareOp, exceptions::PyValueError, prelude::*};
use pythonize::{depythonize, pythonize};
use serde::{Deserialize, Serialize};
use std::cmp::Reverse;
use std::collections::{BinaryHeap, HashMap};
use tantivy as tv;
use tantivy::aggregation::AggregationCollector;
use tantivy::collector::{
    Collector, Count, MultiCollector, SegmentCollector, TopDocs,
};
use tantivy::schema::{IndexRecordOption, Type};
use tantivy::TantivyDocument;
use tantivy::{DocId, DocSet, Score, SegmentOrdinal, TERMINATED};
use tantivy_common::BitSet;

// Bring the trait into scope. This is required for the `to_named_doc` method.
// However, tantivy-py declares its own `Document` class, so we need to avoid
// introduce the `Document` trait into the namespace.
use tantivy::Document as _;

/// Returns the smallest byte string strictly greater than `prefix`.
///
/// Increments the last non-0xFF byte in place and truncates. Returns None
/// if every byte is 0xFF (caller must fall back to a manual prefix check).
fn next_prefix_bound(prefix: &[u8]) -> Option<Vec<u8>> {
    let mut bound = prefix.to_vec();
    for i in (0..bound.len()).rev() {
        if bound[i] < 0xFF {
            bound[i] += 1;
            bound.truncate(i + 1);
            return Some(bound);
        }
    }
    None
}

/// Private collector that gathers matching DocIds per segment as a BitSet.
///
/// Each segment's BitSet is sized to that segment's `max_doc()`, so total
/// memory is ~1 bit per indexed document regardless of how many docs the
/// query matches. `merge_fruits` places each segment's BitSet at index
/// `segment_ord` so `terms_with_prefix` can look up visibility by segment
/// index. Slots for segments that produced no fruit remain `None`.
struct PerSegmentBitSetCollector {
    num_segments: usize,
}

struct PerSegmentBitSetSegmentCollector {
    segment_ord: u32,
    docs: BitSet,
}

impl SegmentCollector for PerSegmentBitSetSegmentCollector {
    type Fruit = (u32, BitSet);

    fn collect(&mut self, doc: DocId, _score: Score) {
        self.docs.insert(doc);
    }

    fn harvest(self) -> Self::Fruit {
        (self.segment_ord, self.docs)
    }
}

impl Collector for PerSegmentBitSetCollector {
    type Fruit = Vec<Option<BitSet>>;
    type Child = PerSegmentBitSetSegmentCollector;

    fn for_segment(
        &self,
        segment_local_id: SegmentOrdinal,
        reader: &tv::SegmentReader,
    ) -> tv::Result<Self::Child> {
        Ok(PerSegmentBitSetSegmentCollector {
            segment_ord: segment_local_id,
            docs: BitSet::with_max_value(reader.max_doc()),
        })
    }

    fn requires_scoring(&self) -> bool {
        false
    }

    fn merge_fruits(
        &self,
        segment_fruits: Vec<(u32, BitSet)>,
    ) -> tv::Result<Vec<Option<BitSet>>> {
        // None marks "no fruit for this segment". In practice tantivy calls
        // for_segment for every segment, so every slot ends up as Some(_) —
        // but a None default keeps merge_fruits robust to any future change.
        let mut result: Vec<Option<BitSet>> =
            (0..self.num_segments).map(|_| None).collect();
        for (seg_ord, docs) in segment_fruits {
            result[seg_ord as usize] = Some(docs);
        }
        Ok(result)
    }
}

/// Tantivy's Searcher class
///
/// A Searcher is used to search the index given a prepared Query.
#[pyclass(module = "tantivy.tantivy")]
pub(crate) struct Searcher {
    pub(crate) inner: tv::Searcher,
}

#[derive(
    Clone, Deserialize, PartialEq, Serialize, FromPyObject, IntoPyObject,
)]
enum Fruit {
    #[pyo3(transparent)]
    Score(f32),
    #[pyo3(transparent)]
    OrderU64(Option<u64>),
    #[pyo3(transparent)]
    OrderI64(Option<i64>),
    #[pyo3(transparent)]
    OrderF64(Option<f64>),
    #[pyo3(transparent)]
    OrderBool(Option<bool>),
    #[pyo3(transparent)]
    OrderDate(Option<i64>),
    #[pyo3(transparent)]
    OrderStr(Option<String>),
}

impl std::fmt::Debug for Fruit {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Fruit::Score(s) => write!(f, "{s}"),
            Fruit::OrderU64(Some(v)) => write!(f, "{v}"),
            Fruit::OrderU64(None) => f.write_str("None"),
            Fruit::OrderI64(Some(v)) => write!(f, "{v}"),
            Fruit::OrderI64(None) => f.write_str("None"),
            Fruit::OrderF64(Some(v)) => write!(f, "{v}"),
            Fruit::OrderF64(None) => f.write_str("None"),
            Fruit::OrderBool(Some(v)) => write!(f, "{v}"),
            Fruit::OrderBool(None) => f.write_str("None"),
            Fruit::OrderDate(Some(v)) => write!(f, "{v}"),
            Fruit::OrderDate(None) => f.write_str("None"),
            Fruit::OrderStr(Some(v)) => write!(f, "{v}"),
            Fruit::OrderStr(None) => f.write_str("None"),
        }
    }
}

/// Open one column per segment, map each DocAddress to its value, and wrap in
/// the given `FastFieldValue` variant.  Used by `fast_field_values()` to avoid
/// repeating the same iterator chain for each numeric type.
macro_rules! read_fast_field_column_values {
    ($readers:expr, $field:expr, $addrs:expr, $method:ident, $variant:path) => {{
        let columns: Vec<Option<_>> = $readers
            .iter()
            .map(|reader| reader.fast_fields().$method($field).ok())
            .collect();
        Ok($addrs
            .iter()
            .map(|addr| {
                columns[addr.segment_ord as usize]
                    .as_ref()
                    .and_then(|col| col.first(addr.doc))
                    .map($variant)
            })
            .collect())
    }};
}

/// A typed value read from a numeric fast field.
///
/// PyO3 converts U64/I64 to Python int and F64 to Python float, so Python
/// callers receive `int | float` without needing to know the underlying type.
#[derive(IntoPyObject)]
enum FastFieldValue {
    #[pyo3(transparent)]
    U64(u64),
    #[pyo3(transparent)]
    I64(i64),
    #[pyo3(transparent)]
    F64(f64),
    #[pyo3(transparent)]
    Bool(bool),
}

#[pyclass(from_py_object, frozen, module = "tantivy.tantivy")]
#[derive(Clone, Copy, Deserialize, PartialEq, Serialize)]
/// Enum representing the direction in which something should be sorted.
pub(crate) enum Order {
    /// Ascending. Smaller values appear first.
    Asc,

    /// Descending. Larger values appear first.
    Desc,
}

impl From<Order> for tv::Order {
    fn from(order: Order) -> Self {
        match order {
            Order::Asc => tv::Order::Asc,
            Order::Desc => tv::Order::Desc,
        }
    }
}

/// A search hit as exposed to Python: the (score or sort key) object paired
/// with the address of the matching document.
type PyHit = (Py<PyAny>, DocAddress);

#[pyclass(skip_from_py_object, frozen, module = "tantivy.tantivy")]
#[derive(Clone, Default, Deserialize, PartialEq, Serialize)]
/// Object holding a results successful search.
pub(crate) struct SearchResult {
    hits: Vec<(Fruit, DocAddress)>,
    #[pyo3(get)]
    /// How many documents matched the query. Only available if `count` was set
    /// to true during the search.
    count: Option<usize>,
}

#[pymethods]
impl SearchResult {
    #[new]
    fn new(
        py: Python,
        hits: Vec<PyHit>,
        count: Option<usize>,
    ) -> PyResult<Self> {
        let hits = hits
            .iter()
            .map(|(f, d)| Ok((f.extract(py)?, d.clone())))
            .collect::<PyResult<Vec<_>>>()?;
        Ok(Self { hits, count })
    }

    fn __repr__(&self) -> PyResult<String> {
        if let Some(count) = self.count {
            Ok(format!(
                "SearchResult(hits: {:?}, count: {})",
                self.hits, count
            ))
        } else {
            Ok(format!("SearchResult(hits: {:?})", self.hits))
        }
    }

    fn __richcmp__(
        &self,
        other: &Self,
        op: CompareOp,
        py: Python<'_>,
    ) -> PyResult<Py<PyAny>> {
        match op {
            CompareOp::Eq => (self == other).into_py_any(py),
            CompareOp::Ne => (self != other).into_py_any(py),
            _ => Ok(py.NotImplemented()),
        }
    }

    fn __getnewargs__(
        &self,
        py: Python,
    ) -> PyResult<(Vec<PyHit>, Option<usize>)> {
        Ok((self.hits(py)?, self.count))
    }

    #[getter]
    /// The list of tuples that contains the scores and DocAddress of the
    /// search results.
    fn hits(&self, py: Python) -> PyResult<Vec<PyHit>> {
        let ret = self
            .hits
            .iter()
            .map(|(result, address)| -> PyResult<_> {
                Ok((result.clone().into_py_any(py)?, address.clone()))
            })
            .collect::<PyResult<_>>()?;
        Ok(ret)
    }
}

impl Searcher {
    /// Execute an aggregation from an already-deserialized spec.
    /// Shared by `aggregate()` and `cardinality()` so neither needs to
    /// round-trip through JSON or Python when the spec is already a
    /// `serde_json::Value`.
    fn aggregate_value(
        &self,
        py: Python,
        query: &Query,
        aggs: tv::aggregation::agg_req::Aggregations,
    ) -> PyResult<Py<PyDict>> {
        let agg_res = py.detach(move || {
            let agg_collector =
                AggregationCollector::from_aggs(aggs, Default::default());
            self.inner
                .search(query.get(), &agg_collector)
                .map_err(to_pyerr)
        })?;

        pythonize(py, &agg_res)
            .map_err(to_pyerr)?
            .cast_into::<PyDict>()
            .map(|d| d.unbind())
            .map_err(Into::into)
    }
}

#[pymethods]
impl Searcher {
    /// Search the index with the given query and collect results.
    ///
    /// Args:
    ///     query (Query): The query that will be used for the search.
    ///     limit (int, optional): The maximum number of search results to
    ///         return. Defaults to 10.
    ///     count (bool, optional): Should the number of documents that match
    ///         the query be returned as well. Defaults to true.
    ///     order_by_field (str, optional): Name of a field that the results
    ///         should be ordered by. The field must be declared as a fast field
    ///         when building the schema. Supported field types: Text, Unsigned,
    ///         Integer, Float, Boolean and Date.
    ///     offset (int, optional): The offset from which the results have
    ///         to be returned.
    ///     order (Order, optional): The order in which the results
    ///         should be sorted. If not specified, defaults to descending.
    ///     weight_by_field (str, optional): Name of a field that the results
    ///         should be weighted by. The field must be declared as a fast
    ///         field when building the schema. Note, this only works for
    ///         Float, Integer and Unsigned fields. The given field value is first
    ///         transformed using the formula `log2(2.0 + value)` and then
    ///         multiplied with the original score. This means that a weight field
    ///         value of 0.0 results in no change to the original score.
    ///         If the weight value is negative, it is treated as 0.0.
    ///
    /// Returns `SearchResult` object whose `hits` is a list of `(order_key,
    /// DocAddress)` tuples. When no `order_by_field` is given, `order_key` is
    /// a float score. When ordering by a field, `order_key` matches the
    /// field's Python type (int, float, bool, or str), except for date fields
    /// which return an int of nanoseconds since the epoch.
    ///
    /// Raises a ValueError if there was an error with the search.
    #[pyo3(signature = (query, limit = 10, count = true, order_by_field = None, offset = 0, order = Order::Desc,
            weight_by_field = None))]
    #[allow(clippy::too_many_arguments)]
    fn search(
        &self,
        py: Python,
        query: &Query,
        limit: usize,
        count: bool,
        order_by_field: Option<&str>,
        offset: usize,
        order: Order,
        weight_by_field: Option<&str>,
    ) -> PyResult<SearchResult> {
        if limit == 0 {
            return Err(PyValueError::new_err("limit must be greater than 0"));
        }
        py.detach(move || {
            let mut multicollector = MultiCollector::new();

            let count_handle = if count {
                Some(multicollector.add_collector(Count))
            } else {
                None
            };

            let (mut multifruit, hits) = {
                let collector = TopDocs::with_limit(limit).and_offset(offset);
                if let Some(weight_by_field) = weight_by_field {
                    let weight_by_field = weight_by_field.to_string();

                    // Get field type from schema
                    let schema = self.inner.schema();
                    let field = crate::get_field(schema, &weight_by_field)
                        .map_err(|e| PyValueError::new_err(e.to_string()))?;
                    let field_entry = schema.get_field_entry(field);
                    let field_type = field_entry.field_type().value_type();

                    if !field_entry.is_fast() {
                        return Err(PyValueError::new_err(format!(
                            "Field '{}' is not a fast field. The field must be declared with fast=True in the schema.",
                            weight_by_field
                        )));
                    }

                    // Check if field type is supported
                    if !matches!(field_type, tv::schema::Type::F64 | tv::schema::Type::I64 | tv::schema::Type::U64) {
                        return Err(PyValueError::new_err(format!(
                            "Unsupported field type for weighting: {:?}. Only f64, i64, and u64 fastfields are supported.",
                            field_type
                        )));
                    }

                    let collector = collector.tweak_score(
                        move |segment_reader: &tv::SegmentReader| {
                            // Create all three readers upfront. Only one will succeed based on
                            // the actual field type, but we must create all three because:
                            // 1. Rust closures have a single concrete type - we can't return
                            //    different closure types from different match arms
                            // 2. The alternative (Box<dyn Fn>) adds heap allocation per segment
                            //    and virtual dispatch overhead per document
                            // 3. This approach enables monomorphization: the inner closure has
                            //    a concrete type, allowing LLVM to inline get_val() calls
                            let f64_reader = segment_reader
                                .fast_fields()
                                .f64(&weight_by_field)
                                .ok()
                                .map(|r| r.first_or_default_col(0.0));
                            let i64_reader = segment_reader
                                .fast_fields()
                                .i64(&weight_by_field)
                                .ok()
                                .map(|r| r.first_or_default_col(0));
                            let u64_reader = segment_reader
                                .fast_fields()
                                .u64(&weight_by_field)
                                .ok()
                                .map(|r| r.first_or_default_col(0));

                            move |doc: tv::DocId, original_score: tv::Score| {
                                let value: f64 = match field_type {
                                    // Runtime type dispatch is required here even though field_type
                                    // was checked earlier because:
                                    // 1. field_type is moved into this closure and can't be matched
                                    //    at compile time to select which reader to use
                                    // 2. All three readers must exist at this point for the closure
                                    //    to have a single concrete type
                                    //
                                    // Use map_or(0.0, ...) instead of unwrap() because segments
                                    // created before a schema change may lack this fast field.
                                    // Default value 0.0 results in neutral scoring:
                                    // boost = log2(2.0 + 0.0) = 1.0, so score * 1.0 = score
                                    tv::schema::Type::F64 => f64_reader.as_ref().map_or(0.0, |r| r.get_val(doc)),
                                    tv::schema::Type::I64 => i64_reader.as_ref().map_or(0.0, |r| r.get_val(doc) as f64),
                                    tv::schema::Type::U64 => u64_reader.as_ref().map_or(0.0, |r| r.get_val(doc) as f64),
                                    _ => unreachable!(),
                                };
                                let value = value.max(0.0); // Negative values are not allowed
                                let value_boost_score = ((2f64 + value) as tv::Score).log2();
                                value_boost_score * original_score
                            }
                        },
                    );
                    let top_docs_handle =
                        multicollector.add_collector(collector);
                    let ret = self.inner.search(query.get(), &multicollector);
                    match ret {
                        Ok(mut r) => {
                            let top_docs = top_docs_handle.extract(&mut r);
                            let result: Vec<(Fruit, DocAddress)> = top_docs
                                .iter()
                                .map(|(f, d)| {
                                    (Fruit::Score(*f), DocAddress::from(d))
                                })
                                .collect();
                            (r, result)
                        }
                        Err(e) => {
                            return Err(PyValueError::new_err(e.to_string()))
                        }
                    }
                } else if let Some(order_by) = order_by_field {
                    let schema = self.inner.schema();
                    let field = crate::get_field(schema, order_by)
                        .map_err(|e| PyValueError::new_err(e.to_string()))?;
                    let field_type =
                        schema.get_field_entry(field).field_type().value_type();
                    macro_rules! run_order_by_fast {
                        ($t:ty, $to_fruit:expr) => {{
                            let top_docs_handle = multicollector.add_collector(
                                collector.order_by_fast_field::<$t>(order_by, order.into()),
                            );
                            let ret =
                                self.inner.search(query.get(), &multicollector);
                            match ret {
                                Ok(mut r) => {
                                    let top_docs = top_docs_handle.extract(&mut r);
                                    let result: Vec<(Fruit, DocAddress)> = top_docs
                                        .into_iter()
                                        .map(|(f, d)| {
                                            (
                                                $to_fruit(f),
                                                DocAddress::from(&d),
                                            )
                                        })
                                        .collect();
                                    (r, result)
                                }
                                Err(e) => {
                                    return Err(PyValueError::new_err(e.to_string()))
                                }
                            }
                        }};
                    }
                    match field_type {
                        tv::schema::Type::U64  => run_order_by_fast!(u64, Fruit::OrderU64),
                        tv::schema::Type::I64  => run_order_by_fast!(i64, Fruit::OrderI64),
                        tv::schema::Type::F64  => run_order_by_fast!(f64, Fruit::OrderF64),
                        tv::schema::Type::Bool => run_order_by_fast!(bool, Fruit::OrderBool),
                        tv::schema::Type::Date => run_order_by_fast!(
                            tv::DateTime,
                            |f: Option<tv::DateTime>| {
                                Fruit::OrderDate(f.map(|dt| dt.into_timestamp_nanos()))
                            }
                        ),
                        tv::schema::Type::Str  => {
                            let top_docs_handle = multicollector.add_collector(
                                collector.order_by_string_fast_field(order_by, order.into()),
                            );
                            let ret =
                                self.inner.search(query.get(), &multicollector);
                            match ret {
                                Ok(mut r) => {
                                    let top_docs = top_docs_handle.extract(&mut r);
                                    let result: Vec<(Fruit, DocAddress)> = top_docs
                                        .into_iter()
                                        .map(|(f, d)| {
                                            (
                                                Fruit::OrderStr(f),
                                                DocAddress::from(&d),
                                            )
                                        })
                                        .collect();
                                    (r, result)
                                }
                                Err(e) => {
                                    return Err(PyValueError::new_err(e.to_string()))
                                }
                            }
                        }
                        other => {
                            return Err(PyValueError::new_err(format!(
                                "Field '{}' has type {:?}; order_by_field only supports \
                                 Text, Unsigned, Integer, Float, Boolean and Date fast fields.",
                                order_by, other
                            )));
                        }
                    }
                } else {
                    let top_docs_handle = multicollector
                        .add_collector(collector.order_by_score());
                    let ret = self.inner.search(query.get(), &multicollector);

                    match ret {
                        Ok(mut r) => {
                            let top_docs = top_docs_handle.extract(&mut r);
                            let result: Vec<(Fruit, DocAddress)> = top_docs
                                .iter()
                                .map(|(f, d)| {
                                    (Fruit::Score(*f), DocAddress::from(d))
                                })
                                .collect();
                            (r, result)
                        }
                        Err(e) => {
                            return Err(PyValueError::new_err(e.to_string()))
                        }
                    }
                }
            };

            let count = count_handle.map(|h| h.extract(&mut multifruit));

            Ok(SearchResult { hits, count })
        })
    }

    /// Execute an aggregation query and return the results as a dict.
    ///
    /// Args:
    ///     query (Query): The query that filters the documents to aggregate over.
    ///     agg (dict): The aggregation specification as a Python dict.
    ///
    /// Returns a dict containing the aggregation results.
    #[pyo3(signature = (query, agg))]
    fn aggregate(
        &self,
        py: Python,
        query: &Query,
        agg: Py<PyDict>,
    ) -> PyResult<Py<PyDict>> {
        let aggs: tv::aggregation::agg_req::Aggregations =
            depythonize(agg.bind(py)).map_err(to_pyerr)?;
        self.aggregate_value(py, query, aggs)
    }

    /// Returns the cardinality of a query.
    ///
    /// Args:
    ///     query (Query): The query that will be used for the search.
    ///     field_name (str): The field for which to compute the cardinality.
    ///
    /// Returns the cardinality.
    #[pyo3(signature = (query, field_name))]
    fn cardinality(
        &self,
        py: Python,
        query: &Query,
        field_name: &str,
    ) -> PyResult<f64> {
        let agg_spec = serde_json::json!({
            "cardinality": {
                "cardinality": {
                    "field": field_name,
                }
            }
        });

        let aggs = serde_json::from_value(agg_spec).map_err(to_pyerr)?;
        let agg_res = self.aggregate_value(py, query, aggs)?;
        let agg_res: &Bound<PyDict> = agg_res.bind(py);

        let res = agg_res.get_item("cardinality")?.ok_or_else(|| {
            PyValueError::new_err("Unexpected aggregation result")
        })?;
        let res_dict: &Bound<PyDict> = res.cast()?;
        let value = res_dict.get_item("value")?.ok_or_else(|| {
            PyValueError::new_err("Unexpected aggregation result")
        })?;
        value.extract::<f64>()
    }

    /// Returns the overall number of documents in the index.
    #[getter]
    fn num_docs(&self) -> u64 {
        self.inner.num_docs()
    }

    /// Returns the number of segments in the index.
    #[getter]
    fn num_segments(&self) -> usize {
        self.inner.segment_readers().len()
    }

    /// Return the overall number of documents containing
    /// the given term.
    ///
    /// `field_name` accepts a JSON subpath the same way `Query.term_query`
    /// does, e.g. `"attrs.user"`.
    #[pyo3(signature = (field_name, field_value))]
    fn doc_freq(
        &self,
        py: Python,
        field_name: &str,
        field_value: &Bound<PyAny>,
    ) -> PyResult<u64> {
        // make_term() needs the GIL (Python type extraction); doc_freq() does not.
        let schema = self.inner.schema();
        let term = crate::make_term(schema, field_name, field_value)?;
        py.detach(move || self.inner.doc_freq(&term).map_err(to_pyerr))
    }

    /// Fetches a document from Tantivy's store given a DocAddress.
    ///
    /// Args:
    ///     doc_address (DocAddress): The DocAddress that is associated with
    ///         the document that we wish to fetch.
    ///
    /// Returns the Document, raises ValueError if the document can't be found.
    fn doc(&self, py: Python, doc_address: &DocAddress) -> PyResult<Document> {
        let addr: tv::DocAddress = doc_address.into();
        py.detach(move || {
            let doc: TantivyDocument =
                self.inner.doc(addr).map_err(to_pyerr)?;
            let named_doc = doc.to_named_doc(self.inner.schema());
            Ok(crate::document::Document {
                field_values: named_doc.0,
            })
        })
    }

    /// Read a numeric fast field for a batch of DocAddresses without fetching
    /// stored documents.
    ///
    /// Fast fields are column-oriented and support O(1) random access by
    /// segment-local DocId.  Use this instead of doc().to_dict()[field] when
    /// you only need a single numeric field for many documents.
    ///
    /// The field type is resolved from the schema automatically: u64 and i64
    /// fields return Python int; f64 fields return Python float; bool fields
    /// return Python bool.
    ///
    /// Args:
    ///     field_name: Name of a u64, i64, f64, or bool field declared with fast=True.
    ///     doc_addresses: List of DocAddress objects (e.g. from search().hits).
    ///
    /// Returns:
    ///     A list of values in the same order as doc_addresses.
    ///     None is returned for any address where the column is absent
    ///     (e.g. a segment written before the field was added to the schema).
    ///
    /// Raises:
    ///     ValueError: if the field does not exist, is not a fast field, or
    ///         has an unsupported type (only u64, i64, f64, and bool are supported).
    #[pyo3(signature = (field_name, doc_addresses))]
    fn fast_field_values(
        &self,
        py: Python,
        field_name: &str,
        doc_addresses: Vec<DocAddress>,
    ) -> PyResult<Vec<Option<FastFieldValue>>> {
        let schema = self.inner.schema();

        let field = schema.get_field(field_name).map_err(|_| {
            PyValueError::new_err(format!("Unknown field: '{field_name}'"))
        })?;
        let field_entry = schema.get_field_entry(field);
        if !field_entry.is_fast() {
            return Err(PyValueError::new_err(format!(
                "Field '{field_name}' is not a fast field."
            )));
        }

        let field_type = field_entry.field_type().value_type();
        let segment_readers = self.inner.segment_readers();
        let num_segments = segment_readers.len();

        // Validate all segment_ords before reading so we don't produce a
        // partial result on error.
        for doc_address in &doc_addresses {
            if doc_address.segment_ord as usize >= num_segments {
                return Err(PyValueError::new_err(format!(
                    "Invalid segment_ord: {}",
                    doc_address.segment_ord
                )));
            }
        }

        // Pre-open one Column per segment so it is not reopened per document.
        // Column::first() returns Option<T>, so no sentinel value is needed.
        // Opening the columns reads from the index, which may be remote.
        py.detach(move || {
            match field_type {
                tv::schema::Type::U64 => read_fast_field_column_values!(
                    segment_readers,
                    field_name,
                    doc_addresses,
                    u64,
                    FastFieldValue::U64
                ),
                tv::schema::Type::I64 => read_fast_field_column_values!(
                    segment_readers,
                    field_name,
                    doc_addresses,
                    i64,
                    FastFieldValue::I64
                ),
                tv::schema::Type::F64 => read_fast_field_column_values!(
                    segment_readers,
                    field_name,
                    doc_addresses,
                    f64,
                    FastFieldValue::F64
                ),
                tv::schema::Type::Bool => read_fast_field_column_values!(
                    segment_readers,
                    field_name,
                    doc_addresses,
                    bool,
                    FastFieldValue::Bool
                ),
                _ => Err(PyValueError::new_err(format!(
                    "Field '{field_name}' has unsupported type for fast field access. \
                     Only u64, i64, f64, and bool fast fields are supported."
                ))),
            }
        })
    }

    /// Walk the term dictionary for `field_name` and return all terms that
    /// begin with `prefix`, together with their document frequencies.
    ///
    /// Args:
    ///     field_name: Name of an indexed text field in the schema.
    ///     prefix: Only terms beginning with this string are returned.
    ///         An empty string returns all terms in the field.
    ///     filter_query: Optional Query. When provided, each term's count
    ///         reflects only documents matched by the query (e.g. for
    ///         permission filtering). Counts are still summed across segments.
    ///     limit: If given, only the top-`limit` entries (by count) are returned.
    ///
    /// Returns:
    ///     ``[(term, count), ...]`` sorted by count descending, then
    ///     alphabetically. Terms present in multiple segments have their
    ///     counts summed.
    ///
    /// Raises:
    ///     ValueError: if the field does not exist or is not a text field.
    #[pyo3(signature = (field_name, prefix, filter_query = None, limit = None))]
    fn terms_with_prefix(
        &self,
        py: Python,
        field_name: &str,
        prefix: &str,
        filter_query: Option<&Query>,
        limit: Option<usize>,
    ) -> PyResult<Vec<(String, u32)>> {
        let schema = self.inner.schema();
        let field = crate::get_field(schema, field_name)?;
        if !matches!(
            schema.get_field_entry(field).field_type().value_type(),
            Type::Str
        ) {
            return Err(PyValueError::new_err(format!(
                "Field '{field_name}' is not an indexed text field."
            )));
        }

        let prefix_bytes = prefix.as_bytes().to_vec();
        let upper_bound = next_prefix_bound(&prefix_bytes);
        let num_segments = self.inner.segment_readers().len();
        // When every byte of prefix is 0xFF no FST upper bound can be expressed;
        // the inner loop falls back to a manual starts_with check.
        let open_ended = upper_bound.is_none() && !prefix_bytes.is_empty();

        py.detach(move || {
            let filter_sets: Option<Vec<Option<BitSet>>> = filter_query
                .map(|fq| {
                    self.inner
                        .search(
                            fq.get(),
                            &PerSegmentBitSetCollector { num_segments },
                        )
                        .map_err(to_pyerr)
                })
                .transpose()?;

            if let Some(ref sets) = filter_sets {
                if sets
                    .iter()
                    .all(|s| s.as_ref().is_none_or(|bs| bs.len() == 0))
                {
                    return Ok(vec![]);
                }
            }

            let mut counts: HashMap<String, u32> = HashMap::new();

            for (seg_ord, segment_reader) in
                self.inner.segment_readers().iter().enumerate()
            {
                // Resolve this segment's filter once per segment, not per term.
                // - None outer  → no filter at all; use term doc_freq below.
                // - Some(None)  → segment produced no fruit; skip it entirely.
                // - Some(Some(bs)) with len() == 0 → no docs match here; skip.
                // - Some(Some(bs)) with len() > 0  → intersect postings against bs.
                let segment_filter: Option<&BitSet> = match &filter_sets {
                    None => None,
                    Some(sets) => {
                        debug_assert!(seg_ord < sets.len());
                        match sets[seg_ord].as_ref() {
                            Some(bs) if bs.len() > 0 => Some(bs),
                            _ => continue,
                        }
                    }
                };

                let inv_index =
                    segment_reader.inverted_index(field).map_err(to_pyerr)?;

                let mut stream = {
                    let mut builder =
                        inv_index.terms().range().ge(prefix_bytes.as_slice());
                    if let Some(ref ub) = upper_bound {
                        builder = builder.lt(ub.as_slice());
                    }
                    builder.into_stream().map_err(to_pyerr)?
                };

                while stream.advance() {
                    let key = stream.key();
                    if open_ended && !key.starts_with(prefix_bytes.as_slice()) {
                        break;
                    }
                    let Ok(term_str) = std::str::from_utf8(key) else {
                        continue;
                    };

                    let count = match segment_filter {
                        None => stream.value().doc_freq,
                        Some(filter_set) => {
                            let mut postings = inv_index
                                .read_postings_from_terminfo(
                                    stream.value(),
                                    IndexRecordOption::Basic,
                                )
                                .map_err(to_pyerr)?;
                            let mut c = 0u32;
                            // SegmentPostings initialises at doc 0; read doc()
                            // before the first advance().
                            loop {
                                let doc = postings.doc();
                                if doc == TERMINATED {
                                    break;
                                }
                                if filter_set.contains(doc) {
                                    c += 1;
                                }
                                postings.advance();
                            }
                            c
                        }
                    };

                    if count > 0 {
                        *counts.entry(term_str.to_owned()).or_insert(0) +=
                            count;
                    }
                }
            }

            let result: Vec<(String, u32)> = match limit {
                None => {
                    let mut pairs: Vec<(String, u32)> =
                        counts.into_iter().collect();
                    pairs.sort_by(|a, b| {
                        b.1.cmp(&a.1).then_with(|| a.0.cmp(&b.0))
                    });
                    pairs
                }
                Some(0) => Vec::new(),
                Some(n) => {
                    // Bounded min-heap of size n. The key (count, Reverse(term))
                    // is constructed so "larger" means "more deserving" — higher
                    // count, or on ties, lexicographically smaller term.
                    // BinaryHeap is a max-heap, so wrapping in an outer Reverse
                    // flips it to a min-heap whose peek() is the worst currently
                    // kept entry — the candidate for eviction when a new term
                    // outranks it.
                    // Pop-then-push when full keeps the heap at exactly n
                    // entries, so n is the precise capacity needed.
                    let mut heap: BinaryHeap<Reverse<(u32, Reverse<String>)>> =
                        BinaryHeap::with_capacity(n);
                    for (term, count) in counts {
                        let key = (count, Reverse(term));
                        if heap.len() < n {
                            heap.push(Reverse(key));
                        } else if heap
                            .peek()
                            .is_some_and(|Reverse(worst)| &key > worst)
                        {
                            heap.pop();
                            heap.push(Reverse(key));
                        }
                    }
                    let mut top: Vec<(u32, Reverse<String>)> =
                        heap.into_iter().map(|Reverse(k)| k).collect();
                    // Heap order is unspecified; sort the survivors descending
                    // (largest key first) for the documented output order.
                    top.sort_by(|a, b| b.cmp(a));
                    top.into_iter()
                        .map(|(count, Reverse(term))| (term, count))
                        .collect()
                }
            };

            Ok(result)
        })
    }

    fn __repr__(&self) -> PyResult<String> {
        Ok(format!(
            "Searcher(num_docs={}, num_segments={})",
            self.inner.num_docs(),
            self.inner.segment_readers().len()
        ))
    }
}

/// DocAddress contains all the necessary information to identify a document
/// given a Searcher object.
///
/// It consists in an id identifying its segment, and its segment-local DocId.
/// The id used for the segment is actually an ordinal in the list of segment
/// hold by a Searcher.
#[pyclass(from_py_object, frozen, module = "tantivy.tantivy")]
#[derive(
    Clone, Debug, Deserialize, PartialEq, PartialOrd, Eq, Ord, Serialize,
)]
pub(crate) struct DocAddress {
    pub(crate) segment_ord: tv::SegmentOrdinal,
    pub(crate) doc: tv::DocId,
}

#[pymethods]
impl DocAddress {
    #[new]
    fn new(segment_ord: tv::SegmentOrdinal, doc: tv::DocId) -> Self {
        DocAddress { segment_ord, doc }
    }

    /// The segment ordinal is an id identifying the segment hosting the
    /// document. It is only meaningful, in the context of a searcher.
    #[getter]
    fn segment_ord(&self) -> u32 {
        self.segment_ord
    }

    /// The segment local DocId
    #[getter]
    fn doc(&self) -> u32 {
        self.doc
    }

    fn __richcmp__(
        &self,
        other: &Self,
        op: CompareOp,
        _py: Python<'_>,
    ) -> bool {
        op.matches(self.cmp(other))
    }

    fn __getnewargs__(&self) -> PyResult<(tv::SegmentOrdinal, tv::DocId)> {
        Ok((self.segment_ord, self.doc))
    }
}

impl From<&tv::DocAddress> for DocAddress {
    fn from(doc_address: &tv::DocAddress) -> Self {
        DocAddress {
            segment_ord: doc_address.segment_ord,
            doc: doc_address.doc_id,
        }
    }
}

impl From<&DocAddress> for tv::DocAddress {
    fn from(val: &DocAddress) -> Self {
        tv::DocAddress {
            segment_ord: val.segment_ord(),
            doc_id: val.doc(),
        }
    }
}
