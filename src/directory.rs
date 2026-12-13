//! Turns the `path` a user passes to `Index` into a tantivy `Directory`.
//!
//! A string is a filesystem path and opens an `MmapDirectory`, as it always
//! has. Any other object is a user-supplied directory implementing the
//! protocol documented in `tantivy.Directory`, wrapped by `PyDirectory`. This
//! is the extension point for storing indexes somewhere other than local
//! disk (an object store, a database, ...) from a separate package.

use pyo3::{exceptions, prelude::*, types::PyString};
use tantivy as tv;
use tantivy::directory::{Directory, MmapDirectory};

use crate::{py_directory::PyDirectory, to_pyerr};

/// Where an index lives, extracted while the GIL is held so it can be used
/// after releasing it.
pub(crate) enum IndexLocation {
    Path(String),
    Directory(PyDirectory),
}

impl IndexLocation {
    pub(crate) fn from_py(obj: &Bound<'_, PyAny>) -> PyResult<Self> {
        if let Ok(path) = obj.cast::<PyString>() {
            return Ok(IndexLocation::Path(path.to_str()?.to_owned()));
        }
        // Paths given as `pathlib.Path` keep working like strings.
        if let Ok(fspath) = obj.call_method0("__fspath__") {
            return Ok(IndexLocation::Path(fspath.extract()?));
        }
        PyDirectory::new(obj).map(IndexLocation::Directory)
    }

    /// The directory, with filesystem errors reported as `Index()` and
    /// `Index.exists` always have.
    pub(crate) fn open(self) -> PyResult<Box<dyn Directory>> {
        self.open_with(to_pyerr)
    }

    /// The directory, with filesystem errors reported as `Index.open` and
    /// `Index.is_compatible` always have (they used `Index::open_in_dir`,
    /// which wraps the error in a `TantivyError`).
    pub(crate) fn open_as_index_dir(self) -> PyResult<Box<dyn Directory>> {
        self.open_with(|e| to_pyerr(tv::TantivyError::from(e)))
    }

    fn open_with(
        self,
        on_error: impl FnOnce(tv::directory::error::OpenDirectoryError) -> PyErr,
    ) -> PyResult<Box<dyn Directory>> {
        match self {
            IndexLocation::Path(path) => {
                Ok(Box::new(MmapDirectory::open(&path).map_err(on_error)?))
            }
            IndexLocation::Directory(directory) => Ok(Box::new(directory)),
        }
    }
}

/// Reject a `path` that is neither a string, a path-like object nor a
/// directory. An object with some of the directory methods is probably a
/// directory with a mistake in it, so name what is missing; for anything
/// else (an int, None, bytes) just say what is accepted.
pub(crate) fn not_a_directory(
    obj: &Bound<'_, PyAny>,
    missing: &[&str],
    required: usize,
) -> PyErr {
    let type_name = obj
        .get_type()
        .name()
        .map(|n| n.to_string())
        .unwrap_or_else(|_| "object".into());
    if missing.len() == required {
        return exceptions::PyTypeError::new_err(format!(
            "path must be a str, an os.PathLike or a tantivy.Directory, \
             not {type_name}"
        ));
    }
    exceptions::PyTypeError::new_err(format!(
        "{type_name} is not a complete tantivy.Directory: it is missing {}",
        missing.join(", ")
    ))
}
