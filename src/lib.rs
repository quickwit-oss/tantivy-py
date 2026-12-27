use ::tantivy as tv;
use ::tantivy::schema::{OwnedValue as Value, Term};
use pyo3::{exceptions, prelude::*, wrap_pymodule};

mod directory;
mod document;
mod explanation;
mod facet;
mod index;
mod parser_error;
mod pre_tokenized;
pub(crate) mod py_directory;
mod query;
mod query_grammar;
mod schema;
mod schemabuilder;
mod searcher;
mod snippet;
mod tokenizer;

use document::{extract_value, extract_value_for_type, Document};
use explanation::Explanation;
use facet::Facet;
use index::{Index, IndexWriter};
use pre_tokenized::{PreTokenizedString, Token};
use query::{Occur, Query};
use query_grammar::{parse_query, parse_query_lenient};
use schema::{FieldType, Schema};
use schemabuilder::{DateTimePrecision, SchemaBuilder};
use searcher::{DocAddress, Order, SearchResult, Searcher};
use snippet::{Snippet, SnippetGenerator};
use tokenizer::{Filter, TextAnalyzer, TextAnalyzerBuilder, Tokenizer};

/// Python bindings for the search engine library Tantivy.
///
/// Tantivy is a full text search engine library written in rust.
///
/// It is closer to Apache Lucene than to Elasticsearch and Apache Solr in
/// the sense it is not an off-the-shelf search engine server, but rather
/// a library that can be used to build such a search engine.
/// Tantivy is, in fact, strongly inspired by Lucene's design.
///
/// Example:
///     >>> import json
///     >>> import tantivy
///     >>> builder = tantivy.SchemaBuilder()
///     >>> title = builder.add_text_field("title", stored=True)
///     >>> body = builder.add_text_field("body")
///     >>> schema = builder.build()
///     >>> index = tantivy.Index(schema)
///     >>> doc = tantivy.Document()
///     >>> doc.add_text(title, "The Old Man and the Sea")
///     >>> doc.add_text(body, ("He was an old man who fished alone in a "
///                             "skiff in the Gulf Stream and he had gone "
///                             "eighty-four days now without taking a fish."))
///     >>> writer.add_document(doc)
///     >>> doc = schema.parse_document(json.dumps({
///            "title": ["Frankenstein", "The Modern Prometheus"],
///            "body": ("You will rejoice to hear that no disaster has "
///                     "accompanied the commencement of an enterprise which "
///                     "you have regarded with such evil forebodings.  "
///                     "I arrived here yesterday, and my first task is to "
///                     "assure my dear sister of my welfare and increasing "
///                     "confidence in the success of my undertaking.")
///     }))
///     >>> writer.add_document(doc)
///     >>> writer.commit()
///     >>> reader = index.reader()
///     >>> searcher = reader.searcher()
///     >>> query = index.parse_query("sea whale", [title, body])
///     >>> result = searcher.search(query, 10)
///     >>> assert len(result) == 1
///
#[pymodule]
fn tantivy(_py: Python, m: &Bound<PyModule>) -> PyResult<()> {
    m.add_class::<Order>()?;
    m.add_class::<Schema>()?;
    m.add_class::<DateTimePrecision>()?;
    m.add_class::<SchemaBuilder>()?;
    m.add_class::<Searcher>()?;
    m.add_class::<SearchResult>()?;
    m.add_class::<Document>()?;
    m.add_class::<Index>()?;
    m.add_class::<IndexWriter>()?;
    m.add_class::<DocAddress>()?;
    m.add_class::<Facet>()?;
    m.add_class::<Query>()?;
    m.add_class::<Explanation>()?;
    m.add_class::<Snippet>()?;
    m.add_class::<SnippetGenerator>()?;
    m.add_class::<Occur>()?;
    m.add_class::<FieldType>()?;
    m.add_class::<Tokenizer>()?;
    m.add_class::<TextAnalyzerBuilder>()?;
    m.add_class::<Filter>()?;
    m.add_class::<TextAnalyzer>()?;
    m.add_class::<Token>()?;
    m.add_class::<PreTokenizedString>()?;

    m.add_function(wrap_pyfunction!(parse_query, m)?)?;
    m.add_function(wrap_pyfunction!(parse_query_lenient, m)?)?;

    m.add_wrapped(wrap_pymodule!(query_parser_error))?;

    m.add("__version__", tv::version_string())?;

    let (min_datetime, max_datetime) = document::datetime_bounds();
    m.add("MIN_DATETIME", min_datetime)?;
    m.add("MAX_DATETIME", max_datetime)?;

    Ok(())
}

/// Submodule containing all the possible errors that can be raised during
/// query parsing.
///
/// Example:
///     >>> import tantivy
///     >>> from tantivy import query_parser_error
///
///     >>> builder = tantivy.SchemaBuilder()
///
///     >>> title = builder.add_text_field("title", stored=True)
///     >>> body = builder.add_text_field("body")
///     >>> id = builder.add_unsigned_field("id")
///     >>> rating = builder.add_float_field("rating")
///
///     >>> schema = builder.build()
///     >>> index = tantivy.Index(schema)
///
///     >>> query, errors = index.parse_query_lenient(
///             "bod:'world' AND id:<3.5 AND rating:5.0"
///         )
///
///     >>> assert len(errors) == 2
///     >>> assert isinstance(errors[0], query_parser_error.FieldDoesNotExistError)
///     >>> assert isinstance(errors[1], query_parser_error.ExpectedIntError)
#[pymodule]
fn query_parser_error(_py: Python, m: &Bound<PyModule>) -> PyResult<()> {
    m.add_class::<parser_error::SyntaxError>()?;
    m.add_class::<parser_error::UnsupportedQueryError>()?;
    m.add_class::<parser_error::FieldDoesNotExistError>()?;
    m.add_class::<parser_error::ExpectedIntError>()?;
    m.add_class::<parser_error::ExpectedBase64Error>()?;
    m.add_class::<parser_error::ExpectedFloatError>()?;
    m.add_class::<parser_error::ExpectedBoolError>()?;
    m.add_class::<parser_error::AllButQueryForbiddenError>()?;
    m.add_class::<parser_error::NoDefaultFieldDeclaredError>()?;
    m.add_class::<parser_error::FieldNotIndexedError>()?;
    m.add_class::<parser_error::FieldDoesNotHavePositionsIndexedError>()?;
    m.add_class::<parser_error::PhrasePrefixRequiresAtLeastTwoTermsError>()?;
    m.add_class::<parser_error::UnknownTokenizerError>()?;
    m.add_class::<parser_error::RangeMustNotHavePhraseError>()?;
    m.add_class::<parser_error::DateFormatError>()?;
    m.add_class::<parser_error::FacetFormatError>()?;
    m.add_class::<parser_error::IpFormatError>()?;

    Ok(())
}

pub(crate) fn to_pyerr<E: ToString + 'static>(err: E) -> PyErr {
    // An error raised by a Python directory method keeps its exception: an
    // interrupt (KeyboardInterrupt, SystemExit, ...) propagates as itself,
    // and anything else becomes the ValueError's __cause__.
    let any: &dyn std::any::Any = &err;
    if let Some(exception) = any
        .downcast_ref::<tv::TantivyError>()
        .and_then(py_directory::directory_exception)
    {
        return Python::attach(|py| {
            let cause = PyErr::from_value(exception.bind(py).clone());
            if !cause.is_instance_of::<exceptions::PyException>(py) {
                return cause;
            }
            let chained = exceptions::PyValueError::new_err(err.to_string());
            chained.set_cause(py, Some(cause));
            chained
        });
    }
    exceptions::PyValueError::new_err(err.to_string())
}

pub(crate) fn get_field(
    schema: &tv::schema::Schema,
    field_name: &str,
) -> PyResult<tv::schema::Field> {
    let field = schema.get_field(field_name).map_err(|_err| {
        exceptions::PyValueError::new_err(format!(
            "Field `{field_name}` is not defined in the schema."
        ))
    })?;

    Ok(field)
}

/// Like `make_term`, but for text-only operations (phrase words and fuzzy
/// queries). On a JSON subpath the value must be a `str`, as on a plain text
/// field: any other Python type would produce a typed term, which has no
/// positions (phrases) and no text to fuzz, so the query would silently match
/// nothing.
pub(crate) fn make_text_term(
    schema: &tv::schema::Schema,
    field_name: &str,
    field_value: &Bound<PyAny>,
) -> PyResult<tv::Term> {
    if let Some((_, json_path)) = schema.find_field(field_name) {
        if !json_path.is_empty()
            && !field_value.is_instance_of::<pyo3::types::PyString>()
        {
            return Err(exceptions::PyValueError::new_err(format!(
                "Expected Str type for JSON path `{field_name}`, got `{field_value}`."
            )));
        }
    }
    make_term(schema, field_name, field_value)
}

/// Builds a date term truncated to the precision it is looked up at: the
/// inverted index keeps whole seconds, while a fast-only field (which
/// TermQuery scans instead when scoring is off, as deletes do) keeps the
/// field's own precision.
pub(crate) fn make_date_term(
    schema: &tv::schema::Schema,
    field: tv::schema::Field,
    date: tv::DateTime,
) -> tv::Term {
    let precision = match schema.get_field_entry(field).field_type() {
        tv::schema::FieldType::Date(opts) if !opts.is_indexed() => {
            opts.get_precision()
        }
        _ => tv::schema::DATE_TIME_PRECISION_INDEXED,
    };
    Term::from_field_date(field, date.truncate(precision))
}

pub(crate) fn make_term(
    schema: &tv::schema::Schema,
    field_name: &str,
    field_value: &Bound<PyAny>,
) -> PyResult<tv::Term> {
    let (field, json_path) =
        schema.find_field(field_name).ok_or_else(|| {
            exceptions::PyValueError::new_err(format!(
                "Field `{field_name}` is not defined in the schema."
            ))
        })?;

    if !json_path.is_empty() {
        return make_json_path_term(
            schema,
            field,
            field_name,
            json_path,
            field_value,
        );
    }

    // Look up the actual field type from the schema so that Python integers
    // are extracted as the correct numeric type (u64 vs i64).  The generic
    // extract_value() path always infers integers as i64 because Python ints
    // have no inherent type, which silently produces wrong terms for u64 fields.
    let field_type = schema.get_field_entry(field).field_type().value_type();
    let value = extract_value_for_type(field_value, field_type, field_name)?;
    let term = match value {
        Value::Str(text) => Term::from_field_text(field, &text),
        Value::U64(num) => Term::from_field_u64(field, num),
        Value::I64(num) => Term::from_field_i64(field, num),
        Value::F64(num) => Term::from_field_f64(field, num),
        Value::Date(d) => make_date_term(schema, field, d),
        Value::Facet(facet) => Term::from_facet(field, &facet),
        Value::Bool(b) => Term::from_field_bool(field, b),
        Value::IpAddr(i) => Term::from_field_ip_addr(field, i),
        Value::Bytes(ref bytes) => Term::from_field_bytes(field, bytes),
        _ => {
            return Err(exceptions::PyValueError::new_err(format!(
                "Can't create a term for Field `{field_name}` with value `{field_value}`."
            )))
        }
    };

    Ok(term)
}

/// Builds a `Term` addressing a JSON subpath, e.g. `field_name` = `"notes.user"`
/// resolving to the `notes` field with `json_path` `"user"`.
///
/// A JSON field has no single declared value type, so unlike the plain-field
/// path in `make_term`, the Python value is read with its own type
/// (`extract_value`) rather than coerced to a schema-declared one: the Python
/// type alone decides the term type. A `str` is always the literal string (it
/// is never reinterpreted as a number, bool or date), so `"5"` addresses a
/// string leaf and `5` an integer leaf. Numeric handling follows tantivy's
/// JSON indexing path (`index_json_value` in `json_utils.rs`): a float that is
/// a whole number is normalized to the same int representation the JSON
/// indexer would have stored it as, and a non-finite float is rejected.
fn make_json_path_term(
    schema: &tv::schema::Schema,
    field: tv::schema::Field,
    field_name: &str,
    json_path: &str,
    field_value: &Bound<PyAny>,
) -> PyResult<tv::Term> {
    let json_options = match schema.get_field_entry(field).field_type() {
        tv::schema::FieldType::JsonObject(json_options) => json_options,
        _ => {
            return Err(exceptions::PyValueError::new_err(format!(
                "Field `{}` is not a JSON field.",
                schema.get_field_name(field)
            )))
        }
    };

    let mut term = Term::from_field_json_path(
        field,
        json_path,
        json_options.is_expand_dots_enabled(),
    );

    let value = if field_value.is_instance_of::<pyo3::types::PyInt>()
        && !field_value.is_instance_of::<pyo3::types::PyBool>()
        && field_value.extract::<i64>().is_err()
    {
        // extract_value() only ever produces Value::I64 for Python ints (it
        // tries i64, then falls through to f64), which silently loses
        // precision for ints between i64::MAX and u64::MAX -- the JSON
        // indexer itself stores such a value as u64. Intercept that one case
        // before generic extraction. An int outside both ranges is rejected
        // rather than handed to extract_value(), which would round it to an
        // f64 and could match a different indexed integer.
        match field_value.extract::<u64>() {
            Ok(num) => Value::U64(num),
            Err(_) => {
                return Err(exceptions::PyValueError::new_err(format!(
                    "Integer value `{field_value}` for field `{field_name}` is outside the supported range [-9223372036854775808, 18446744073709551615]."
                )));
            }
        }
    } else {
        extract_value(field_value)?
    };
    match value {
        Value::Str(text) => term.append_type_and_str(&text),
        Value::U64(num) => term.append_type_and_fast_value(num),
        Value::Bool(b) => term.append_type_and_fast_value(b),
        Value::I64(num) => term.append_type_and_fast_value(num),
        Value::F64(num) => {
            // The JSON indexer never writes a term for a non-finite float
            // (`json_utils.rs`'s leaf indexing silently drops it), so a term
            // built from one here could never match anything indexed.
            if !num.is_finite() {
                return Err(exceptions::PyValueError::new_err(format!(
                    "Can't create a term for Field `{field_name}` with non-finite value `{field_value}`."
                )));
            }
            match tv::columnar::NumericalValue::F64(num).normalize() {
                tv::columnar::NumericalValue::I64(v) => {
                    term.append_type_and_fast_value(v)
                }
                tv::columnar::NumericalValue::U64(v) => {
                    term.append_type_and_fast_value(v)
                }
                tv::columnar::NumericalValue::F64(v) => {
                    term.append_type_and_fast_value(v)
                }
            }
        }
        Value::Date(d) => {
            term.append_type_and_fast_value(d.truncate(tv::schema::DATE_TIME_PRECISION_INDEXED))
        }
        _ => {
            return Err(exceptions::PyValueError::new_err(format!(
                "Can't create a term for Field `{field_name}` with value `{field_value}`."
            )))
        }
    }

    Ok(term)
}

pub(crate) fn make_term_for_type(
    schema: &tv::schema::Schema,
    field_name: &str,
    field_type: FieldType,
    field_value: &Bound<PyAny>,
) -> PyResult<tv::Term> {
    let field = get_field(schema, field_name)?;
    let value =
        extract_value_for_type(field_value, field_type.into(), field_name)?;
    let term = match value {
        Value::Str(text) => Term::from_field_text(field, &text),
        Value::U64(num) => Term::from_field_u64(field, num),
        Value::I64(num) => Term::from_field_i64(field, num),
        Value::F64(num) => Term::from_field_f64(field, num),
        Value::Date(d) => Term::from_field_date(field, d),
        Value::Facet(facet) => Term::from_facet(field, &facet),
        Value::Bool(b) => Term::from_field_bool(field, b),
        Value::IpAddr(i) => Term::from_field_ip_addr(field, i),
        Value::Bytes(ref bytes) => Term::from_field_bytes(field, bytes),
        _ => {
            return Err(exceptions::PyValueError::new_err(format!(
                "Can't create a term for Field `{field_name}` with value `{field_value}`."
            )))
        }
    };

    Ok(term)
}
