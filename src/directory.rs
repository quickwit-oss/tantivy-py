//! Turns the `path` a user passes to `Index` into a tantivy `Directory`.
//!
//! A string is a filesystem path and opens an `MmapDirectory`, as it always
//! has. In addition, an `os.PathLike` (such as `pathlib.Path`) is accepted
//! as a path, and any other object is taken to be a user-supplied directory
//! implementing the protocol documented in `tantivy.Directory`, wrapped by
//! `PyDirectory`. This is the extension point for storing indexes somewhere
//! other than local disk (an object store, a database, ...) from a separate
//! package.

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
        // An os.PathLike, resolved as `os.fspath` does. Errors raised by its
        // `__fspath__` propagate rather than being taken as "not a path". An
        // object that is also a complete directory is used as a directory.
        if obj.get_type().hasattr("__fspath__")?
            && !PyDirectory::has_all_methods(obj)?
        {
            let fspath =
                obj.py().import("os")?.getattr("fspath")?.call1((obj,))?;
            return match fspath.cast::<PyString>() {
                Ok(path) => Ok(IndexLocation::Path(path.to_str()?.to_owned())),
                Err(_) => Err(exceptions::PyTypeError::new_err(format!(
                    "path must be a str path; {}.__fspath__() returned {}",
                    type_name(obj),
                    type_name(&fspath),
                ))),
            };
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

/// The type's qualified name, for messages. Unlike `repr()`, this cannot
/// run arbitrary code or reveal connection details held by the object.
pub(crate) fn type_name(obj: &Bound<'_, PyAny>) -> String {
    obj.get_type()
        .qualname()
        .map(|n| n.to_string())
        .unwrap_or_else(|_| "object".into())
}

/// Reject a `path` that is neither a string, a path-like object nor a
/// directory. An object with some of the directory methods is probably a
/// directory with a mistake in it, so say what is wrong; for anything else
/// (an int, None, bytes) just say what is accepted.
pub(crate) fn not_a_directory(
    obj: &Bound<'_, PyAny>,
    missing: &[&str],
    not_callable: &[&str],
    required: usize,
) -> PyErr {
    let type_name = type_name(obj);
    if missing.len() == required {
        return exceptions::PyTypeError::new_err(format!(
            "path must be a str, an os.PathLike or a tantivy.Directory, \
             not {type_name}"
        ));
    }
    let mut problems = Vec::new();
    if !missing.is_empty() {
        problems.push(format!("it is missing {}", missing.join(", ")));
    }
    if !not_callable.is_empty() {
        problems.push(format!(
            "these are not callable: {}",
            not_callable.join(", ")
        ));
    }
    exceptions::PyTypeError::new_err(format!(
        "{type_name} is not a complete tantivy.Directory: {}",
        problems.join("; ")
    ))
}
