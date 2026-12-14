//! A tantivy `Directory` backed by a Python object.
//!
//! This lets a separate package store indexes anywhere (object storage, a
//! database, ...) without that code living in tantivy-py: it implements the
//! small protocol documented in `tantivy.Directory`, and tantivy-py adapts it.
//! A Rust trait object cannot be handed between separately compiled Python
//! extensions, so a Python-level protocol is the boundary.
//!
//! tantivy calls the directory from its own threads (indexing, merging) as
//! well as the caller's, so every call here takes the GIL with
//! `Python::attach`, which is re-entrant on a thread that already holds it.
//! A deadlock needs a thread holding the GIL while it waits on another
//! thread that wants it. tantivy-py's methods that wait on tantivy's threads
//! (`commit`, `wait_merging_threads`, `add_document` when the queue is full,
//! creating a writer) already release the GIL; dropping an `IndexWriter`,
//! which joins its threads, is made to as well (see `index.rs`).

use std::{
    fmt,
    io::{self, BufWriter, Write},
    ops::Range,
    path::Path,
    sync::{
        atomic::{AtomicU8, AtomicUsize, Ordering},
        Arc, OnceLock,
    },
    thread::{self, ThreadId},
    time::{Duration, Instant},
};

use pyo3::{
    exceptions::{
        PyAttributeError, PyFileExistsError, PyFileNotFoundError,
        PyPermissionError,
    },
    prelude::*,
    sync::PyOnceLock,
    types::PyBytes,
};
use tantivy::{
    directory::{
        error::{DeleteError, LockError, OpenReadError, OpenWriteError},
        AntiCallToken, Directory, DirectoryLock, FileHandle, Lock, OwnedBytes,
        TerminatingWrite, WatchCallback, WatchCallbackList, WatchHandle,
        WritePtr,
    },
    HasLen,
};

use crate::directory::{not_a_directory, type_name};

/// The methods a directory object must have; see `tantivy.Directory`.
const REQUIRED_METHODS: [&str; 7] = [
    "open_read",
    "exists",
    "delete",
    "atomic_read",
    "atomic_write",
    "open_write",
    "acquire_lock",
];

/// Data written to a file is passed to Python in chunks of this size, to
/// keep the number of GIL round trips low without holding whole files.
const WRITE_CHUNK: usize = 1024 * 1024;

/// Retry schedule for a blocking lock; matches tantivy's own directories.
const LOCK_RETRIES: usize = 100;
const LOCK_RETRY_WAIT: Duration = Duration::from_millis(100);

const META_FILEPATH: &str = "meta.json";

/// Interpreter shutdown.
///
/// tantivy calls the directory from threads it does not join. Each commit
/// spawns a `watch-callbacks` thread that reloads readers, which takes the
/// meta lock and reads `meta.json` and the new segments through the
/// directory; a live writer's merge threads, and readers reloaded on other
/// threads, do the same. A thread that takes the GIL while CPython finalises
/// crashes the process (a segmentation fault, or "Fatal Python error:
/// gilstate_tss_set"). And a lock whose `release()` never runs stays held in
/// the backend, possibly for good.
///
/// So the first Python directory registers an `atexit` hook. `atexit` hooks
/// run while the interpreter is still fully usable, before finalisation.
/// The hook:
///
/// 1. Drains: with every call still allowed, waits (up to `DRAIN_TIMEOUT`)
///    until every reader reload started by a commit has completed, cleanup
///    included, and no call into Python is in progress. Commits never wait
///    for their reloads; only shutdown does. Other background work (a
///    merge, a reload on a daemon thread) is not waited for as a whole.
/// 2. Closes: from then on, calls into Python from any thread other than the
///    one running the hook fail with an error instead.
/// 3. Releases every directory lock this process still holds. Locks stay in
///    the registry until actually released, so a release refused in step 2
///    is done here; and CPython does not guarantee that objects alive at
///    exit (such as an `IndexWriter`) are ever destroyed, so a lock's own
///    destructor cannot be relied on.
///
/// After `fork()`, the child inherits the parent's locks and pending reloads
/// but none of its threads. Locks remember the process that took them and
/// are never released by another, and an `os.register_at_fork` handler
/// clears the inherited state in the child.
mod shutdown {
    use std::sync::{Mutex, MutexGuard};

    use futures::FutureExt;
    use tantivy::FutureResult;

    use super::*;

    const OPEN: u8 = 0;
    const DRAINING: u8 = 1;
    const CLOSED: u8 = 2;

    static STATE: AtomicU8 = AtomicU8::new(OPEN);
    static IN_FLIGHT: AtomicUsize = AtomicUsize::new(0);
    static SHUTDOWN_THREAD: OnceLock<ThreadId> = OnceLock::new();
    static HOOK: PyOnceLock<()> = PyOnceLock::new();
    /// Reader reloads started by commits and not yet known to be complete.
    static RELOADS: Mutex<Vec<FutureResult<()>>> = Mutex::new(Vec::new());
    /// Every lock acquired through a Python directory and not yet released.
    static LOCKS: Mutex<Vec<Arc<HeldLock>>> = Mutex::new(Vec::new());

    /// Longest the hook waits for background work to finish.
    const DRAIN_TIMEOUT: Duration = Duration::from_secs(10);
    /// After that, how long calls already inside Python get to return.
    const GRACE: Duration = Duration::from_secs(2);

    fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
        mutex.lock().unwrap_or_else(|e| e.into_inner())
    }

    /// `lock`, giving up at `deadline`: after a fork, a mutex held by a
    /// parent thread at the time stays locked in the child for good.
    fn lock_by<T>(
        mutex: &Mutex<T>,
        deadline: Instant,
    ) -> Option<MutexGuard<'_, T>> {
        loop {
            match mutex.try_lock() {
                Ok(guard) => return Some(guard),
                Err(std::sync::TryLockError::Poisoned(e)) => {
                    return Some(e.into_inner())
                }
                Err(std::sync::TryLockError::WouldBlock) => {}
            }
            if Instant::now() >= deadline {
                return None;
            }
            thread::sleep(Duration::from_millis(1));
        }
    }

    /// Register the shutdown and fork hooks, once per process.
    pub(super) fn register(py: Python<'_>) -> PyResult<()> {
        HOOK.get_or_try_init(py, || {
            let hook = wrap_pyfunction!(stop_directory_callbacks, py)?;
            py.import("atexit")?.call_method1("register", (hook,))?;
            let os = py.import("os")?;
            if os.hasattr("register_at_fork")? {
                let kwargs = pyo3::types::PyDict::new(py);
                kwargs.set_item(
                    "after_in_child",
                    wrap_pyfunction!(forget_parent_state, py)?,
                )?;
                os.call_method("register_at_fork", (), Some(&kwargs))?;
            }
            Ok::<_, PyErr>(())
        })?;
        Ok(())
    }

    /// Remember a reload so shutdown can wait for it.
    pub(super) fn track_reload(reload: FutureResult<()>) {
        let mut reloads = lock(&RELOADS);
        prune_finished(&mut reloads);
        reloads.push(reload);
    }

    /// Drop the reloads that have completed. Polling a `FutureResult` does
    /// not block.
    fn prune_finished(reloads: &mut Vec<FutureResult<()>>) {
        reloads.retain_mut(|reload| reload.now_or_never().is_none());
    }

    /// Remember a lock so shutdown can release it if nothing else does.
    pub(super) fn track_lock(held: &Arc<HeldLock>) {
        let mut locks = lock(&LOCKS);
        locks.retain(|held| held.is_held());
        locks.push(held.clone());
    }

    fn idle(deadline: Instant) -> bool {
        let Some(mut reloads) = lock_by(&RELOADS, deadline) else {
            return false;
        };
        prune_finished(&mut reloads);
        reloads.is_empty() && IN_FLIGHT.load(Ordering::SeqCst) == 0
    }

    #[pyfunction]
    fn stop_directory_callbacks(py: Python<'_>) {
        let _ = SHUTDOWN_THREAD.set(thread::current().id());
        STATE.store(DRAINING, Ordering::SeqCst);
        // Release the GIL: the work being waited for needs it.
        let (drained, locks) = py.detach(|| {
            let deadline = Instant::now() + DRAIN_TIMEOUT;
            while !idle(deadline) && Instant::now() < deadline {
                thread::sleep(Duration::from_millis(1));
            }
            let drained = idle(deadline);
            STATE.store(CLOSED, Ordering::SeqCst);
            // Calls that started before the state changed are given time to
            // finish; no new ones from other threads can start.
            let grace = Instant::now() + GRACE;
            while IN_FLIGHT.load(Ordering::SeqCst) > 0 && Instant::now() < grace
            {
                thread::sleep(Duration::from_millis(1));
            }
            // Taken after closing: a lock dropped from now on by another
            // thread cannot release itself, so it must be in this list.
            let locks = lock_by(&LOCKS, grace + GRACE)
                .map(|mut locks| std::mem::take(&mut *locks))
                .unwrap_or_default();
            (drained, locks)
        });
        if !drained {
            eprintln!(
                "tantivy: background index work was still running at exit \
                 after {}s; it was stopped",
                DRAIN_TIMEOUT.as_secs()
            );
        }
        for held in locks {
            held.release(py);
        }
    }

    /// In a child after `fork()`: the parent's threads, and so its in-flight
    /// calls and reloads, don't exist here; its locks are not ours to
    /// release (`HeldLock` checks the process too).
    #[pyfunction]
    fn forget_parent_state() {
        IN_FLIGHT.store(0, Ordering::SeqCst);
        let now = Instant::now();
        if let Some(mut reloads) = lock_by(&RELOADS, now) {
            // Their senders live in threads that don't exist in this process.
            std::mem::forget(std::mem::take(&mut *reloads));
        }
        if let Some(mut locks) = lock_by(&LOCKS, now) {
            locks.clear();
        }
    }

    thread_local! {
        /// How many directory calls this thread is inside of.
        static DEPTH: std::cell::Cell<usize> = const { std::cell::Cell::new(0) };
    }

    /// Whether this thread is running a directory method right now. Python
    /// code run there (including garbage collection) may drop objects such
    /// as an `IndexWriter`, whose destructor must then not block on this
    /// thread's own work.
    pub(crate) fn in_directory_call() -> bool {
        DEPTH.with(|depth| depth.get() > 0)
    }

    /// Marks a call into Python as running; refused once closed.
    pub(super) struct InFlight(());

    impl InFlight {
        pub(super) fn enter() -> io::Result<Self> {
            // Count first, then check: the hook changes the state first,
            // then waits for the count, so a call is either refused or
            // waited for.
            IN_FLIGHT.fetch_add(1, Ordering::SeqCst);
            DEPTH.with(|depth| depth.set(depth.get() + 1));
            let guard = InFlight(());
            if STATE.load(Ordering::SeqCst) == CLOSED
                && SHUTDOWN_THREAD.get() != Some(&thread::current().id())
            {
                return Err(io::Error::other(
                    "the Python interpreter is shutting down",
                ));
            }
            Ok(guard)
        }
    }

    impl Drop for InFlight {
        fn drop(&mut self) {
            DEPTH.with(|depth| depth.set(depth.get() - 1));
            IN_FLIGHT.fetch_sub(1, Ordering::SeqCst);
        }
    }
}

pub(crate) use shutdown::in_directory_call;

/// Run `f` with the GIL, unless the interpreter is shutting down; see
/// `shutdown`. Every call from the adapter into Python goes through here.
fn with_gil<T>(f: impl FnOnce(Python<'_>) -> T) -> io::Result<T> {
    let _running = shutdown::InFlight::enter()?;
    Ok(Python::attach(f))
}

#[derive(Clone)]
pub(crate) struct PyDirectory {
    inner: Arc<Py<PyAny>>,
    /// The object's type name, for debug output.
    name: Arc<str>,
    watchers: Arc<WatchCallbackList>,
}

impl fmt::Debug for PyDirectory {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "PyDirectory({})", self.name)
    }
}

impl PyDirectory {
    /// Whether `obj` has every method a directory needs. Decides between a
    /// directory and an `os.PathLike` for an object that is both.
    pub(crate) fn has_all_methods(obj: &Bound<'_, PyAny>) -> PyResult<bool> {
        for method in REQUIRED_METHODS {
            if !obj.hasattr(method)? {
                return Ok(false);
            }
        }
        Ok(true)
    }

    pub(crate) fn new(obj: &Bound<'_, PyAny>) -> PyResult<Self> {
        let mut missing = Vec::new();
        let mut not_callable = Vec::new();
        for method in REQUIRED_METHODS {
            match obj.getattr(method) {
                Ok(attr) if attr.is_callable() => {}
                Ok(_) => not_callable.push(method),
                Err(e) if e.is_instance_of::<PyAttributeError>(obj.py()) => {
                    missing.push(method)
                }
                // A property or __getattr__ that raised something else.
                Err(e) => return Err(e),
            }
        }
        if !missing.is_empty() || !not_callable.is_empty() {
            return Err(not_a_directory(
                obj,
                &missing,
                &not_callable,
                REQUIRED_METHODS.len(),
            ));
        }
        shutdown::register(obj.py())?;
        Ok(PyDirectory {
            inner: Arc::new(obj.clone().unbind()),
            name: type_name(obj).into(),
            watchers: Arc::default(),
        })
    }

    /// Call into the Python object with the GIL held, translating a Python
    /// exception into an `io::Error`.
    fn call<T>(
        &self,
        f: impl FnOnce(&Bound<'_, PyAny>) -> PyResult<T>,
    ) -> io::Result<T> {
        with_gil(|py| f(self.inner.bind(py)).map_err(|e| to_io_error(py, e)))?
    }
}

/// A Python exception raised by a directory method, carried through tantivy
/// as the payload of an `io::Error`, so that `python_cause` can hand the
/// original exception back to Python.
struct PyDirectoryError {
    /// "ExceptionType: message", for tantivy's error messages.
    summary: String,
    exception: Py<PyAny>,
}

impl fmt::Display for PyDirectoryError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.summary)
    }
}

impl fmt::Debug for PyDirectoryError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        // tantivy formats I/O errors with {:?}; keep that readable.
        f.write_str(&self.summary)
    }
}

impl std::error::Error for PyDirectoryError {}

/// Map a Python exception to the `io::ErrorKind` tantivy acts on, keeping
/// the exception itself.
fn to_io_error(py: Python<'_>, err: PyErr) -> io::Error {
    let kind = if err.is_instance_of::<PyFileNotFoundError>(py) {
        io::ErrorKind::NotFound
    } else if err.is_instance_of::<PyFileExistsError>(py) {
        io::ErrorKind::AlreadyExists
    } else if err.is_instance_of::<PyPermissionError>(py) {
        io::ErrorKind::PermissionDenied
    } else {
        io::ErrorKind::Other
    };
    io::Error::new(
        kind,
        PyDirectoryError {
            summary: err.to_string(),
            exception: err.into_value(py).into_any(),
        },
    )
}

/// A directory method's exception behind a tantivy error, if any. tantivy
/// keeps I/O errors in a few variants but does not expose them through
/// `Error::source`, so they are matched here. Needs no GIL, so errors that
/// have nothing to do with a Python directory cost nothing extra.
pub(crate) fn directory_exception(
    err: &tantivy::TantivyError,
) -> Option<&Py<PyAny>> {
    use tantivy::directory::error::{LockError, OpenReadError, OpenWriteError};
    use tantivy::TantivyError as E;
    let io_error: &io::Error = match err {
        E::IoError(e)
        | E::OpenReadError(OpenReadError::IoError { io_error: e, .. })
        | E::OpenWriteError(OpenWriteError::IoError { io_error: e, .. })
        | E::LockFailure(LockError::IoError(e), _) => e,
        _ => return None,
    };
    let cause = io_error.get_ref()?.downcast_ref::<PyDirectoryError>()?;
    Some(&cause.exception)
}

fn path_str(path: &Path) -> io::Result<&str> {
    path.to_str().ok_or_else(|| {
        io::Error::new(
            io::ErrorKind::InvalidInput,
            format!("path is not valid UTF-8: {path:?}"),
        )
    })
}

/// The contents of a returned `bytes`, `bytearray` or other buffer.
fn to_vec(obj: &Bound<'_, PyAny>) -> PyResult<Vec<u8>> {
    if let Ok(bytes) = obj.cast::<PyBytes>() {
        return Ok(bytes.as_bytes().to_vec());
    }
    // bytearray, memoryview, ...: copy through `bytes()`.
    let bytes = obj.py().get_type::<PyBytes>().call1((obj,))?;
    Ok(bytes.cast::<PyBytes>()?.as_bytes().to_vec())
}

impl Directory for PyDirectory {
    fn get_file_handle(
        &self,
        path: &Path,
    ) -> Result<Arc<dyn FileHandle>, OpenReadError> {
        let wrap = |e: io::Error| match e.kind() {
            io::ErrorKind::NotFound => {
                OpenReadError::FileDoesNotExist(path.to_owned())
            }
            _ => OpenReadError::wrap_io_error(e, path.to_owned()),
        };
        let name = path_str(path).map_err(wrap)?;
        let (reader, len) = self
            .call(|dir| {
                let reader = dir.call_method1("open_read", (name,))?;
                let len = reader.call_method0("size")?.extract::<usize>()?;
                Ok((reader.unbind(), len))
            })
            .map_err(wrap)?;
        Ok(Arc::new(PyFileHandle {
            reader,
            path: name.to_owned(),
            len,
        }))
    }

    fn delete(&self, path: &Path) -> Result<(), DeleteError> {
        let io_error = |io_error: io::Error| DeleteError::IoError {
            io_error: Arc::new(io_error),
            filepath: path.to_owned(),
        };
        let name = path_str(path).map_err(io_error)?;
        match self.call(|dir| dir.call_method1("delete", (name,)).map(drop)) {
            Ok(()) => Ok(()),
            Err(e) if e.kind() == io::ErrorKind::NotFound => {
                Err(DeleteError::FileDoesNotExist(path.to_owned()))
            }
            Err(e) => Err(io_error(e)),
        }
    }

    fn exists(&self, path: &Path) -> Result<bool, OpenReadError> {
        let wrap = |e| OpenReadError::wrap_io_error(e, path.to_owned());
        let name = path_str(path).map_err(wrap)?;
        self.call(|dir| dir.call_method1("exists", (name,))?.extract::<bool>())
            .map_err(wrap)
    }

    fn open_write(&self, path: &Path) -> Result<WritePtr, OpenWriteError> {
        let io_error = |e: io::Error| match e.kind() {
            io::ErrorKind::AlreadyExists => {
                OpenWriteError::FileAlreadyExists(path.to_owned())
            }
            _ => OpenWriteError::IoError {
                io_error: Arc::new(e),
                filepath: path.to_owned(),
            },
        };
        let name = path_str(path).map_err(io_error)?;
        // No exists() check first: it costs a round trip and cannot make
        // creation exclusive anyway. The backend raises FileExistsError,
        // which `io_error` turns into FileAlreadyExists.
        let writer = self
            .call(|dir| Ok(dir.call_method1("open_write", (name,))?.unbind()))
            .map_err(io_error)?;
        Ok(BufWriter::new(Box::new(PyFileWriter {
            writer: Some(writer),
            buffer: Vec::new(),
            failed: false,
        })))
    }

    fn atomic_read(&self, path: &Path) -> Result<Vec<u8>, OpenReadError> {
        let wrap = |e: io::Error| match e.kind() {
            io::ErrorKind::NotFound => {
                OpenReadError::FileDoesNotExist(path.to_owned())
            }
            _ => OpenReadError::wrap_io_error(e, path.to_owned()),
        };
        let name = path_str(path).map_err(wrap)?;
        self.call(|dir| to_vec(&dir.call_method1("atomic_read", (name,))?))
            .map_err(wrap)
    }

    fn atomic_write(&self, path: &Path, data: &[u8]) -> io::Result<()> {
        let name = path_str(path)?;
        self.call(|dir| {
            let data = PyBytes::new(dir.py(), data);
            dir.call_method1("atomic_write", (name, data)).map(drop)
        })?;
        if path == Path::new(META_FILEPATH) {
            // Readers on this directory reload on commit, as with tantivy's
            // RamDirectory. Commits by other processes are picked up with
            // `Index.reload()`.
            // Shutdown waits for the reload to finish; the commit doesn't.
            shutdown::track_reload(self.watchers.broadcast());
        }
        Ok(())
    }

    fn sync_directory(&self) -> io::Result<()> {
        // Durability is the directory's business: a completed `close()` or
        // `atomic_write()` is taken as durable.
        Ok(())
    }

    fn acquire_lock(&self, lock: &Lock) -> Result<DirectoryLock, LockError> {
        let io_error = |e: io::Error| LockError::IoError(Arc::new(e));
        let name = path_str(&lock.filepath).map_err(io_error)?;
        let mut retries_left = if lock.is_blocking { LOCK_RETRIES } else { 0 };
        loop {
            let handle = self
                .call(|dir| {
                    let handle = dir.call_method1("acquire_lock", (name,))?;
                    Ok((!handle.is_none()).then(|| handle.unbind()))
                })
                .map_err(io_error)?;
            if let Some(handle) = handle {
                let lock = Arc::new(HeldLock::new(handle));
                shutdown::track_lock(&lock);
                return Ok(DirectoryLock::from(Box::new(PyLock(lock))));
            }
            if retries_left == 0 {
                return Err(LockError::LockBusy);
            }
            retries_left -= 1;
            thread::sleep(LOCK_RETRY_WAIT);
        }
    }

    fn watch(
        &self,
        watch_callback: WatchCallback,
    ) -> tantivy::Result<WatchHandle> {
        Ok(self.watchers.subscribe(watch_callback))
    }
}

/// A lock taken through `acquire_lock`, released exactly once: when tantivy
/// drops it, or by the shutdown hook if that comes first. Never released by
/// a process other than the one that took it (a forked child).
pub(crate) struct HeldLock {
    /// The handle `acquire_lock` returned; `None` once released.
    handle: std::sync::Mutex<Option<Py<PyAny>>>,
    pid: u32,
}

impl HeldLock {
    fn new(handle: Py<PyAny>) -> Self {
        HeldLock {
            handle: std::sync::Mutex::new(Some(handle)),
            pid: std::process::id(),
        }
    }

    fn is_held(&self) -> bool {
        self.handle
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .is_some()
    }

    /// Release with the GIL held.
    fn release(&self, py: Python<'_>) {
        let handle =
            self.handle.lock().unwrap_or_else(|e| e.into_inner()).take();
        let Some(handle) = handle else {
            return;
        };
        if self.pid != std::process::id() {
            // A copy inherited through fork(): the lock is the parent's.
            return;
        }
        if let Err(e) = handle.call_method0(py, "release") {
            // Nothing to return it to: report it as Python does an error in
            // a __del__ method.
            e.write_unraisable(py, Some(handle.bind(py)));
        }
    }
}

/// tantivy's handle on a `HeldLock`.
struct PyLock(Arc<HeldLock>);

impl Drop for PyLock {
    fn drop(&mut self) {
        // Refused only once shutdown has closed; the lock is still in the
        // shutdown registry then, and the hook releases it.
        let _ = with_gil(|py| self.0.release(py));
    }
}

/// An open file. It keeps the reader `open_read` returned for as long as
/// tantivy holds the file, which may be after the file is deleted: a
/// searcher opened before a merge keeps reading the segments it started
/// with, as tantivy's `Directory::delete` contract requires.
struct PyFileHandle {
    reader: Py<PyAny>,
    /// For error messages.
    path: String,
    len: usize,
}

impl fmt::Debug for PyFileHandle {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "PyFileHandle({:?}, {} bytes)", self.path, self.len)
    }
}

impl HasLen for PyFileHandle {
    fn len(&self) -> usize {
        self.len
    }
}

impl FileHandle for PyFileHandle {
    fn read_bytes(&self, range: Range<usize>) -> io::Result<OwnedBytes> {
        if range.is_empty() {
            return Ok(OwnedBytes::empty());
        }
        let data = with_gil(|py| {
            self.reader
                .call_method1(py, "read_range", (range.start, range.end))
                .and_then(|data| to_vec(data.bind(py)))
                .map_err(|e| to_io_error(py, e))
        })??;
        if data.len() != range.len() {
            return Err(io::Error::new(
                io::ErrorKind::UnexpectedEof,
                format!(
                    "read_range({}, {}) on {:?} returned {} bytes, expected {}",
                    range.start,
                    range.end,
                    self.path,
                    data.len(),
                    range.len()
                ),
            ));
        }
        Ok(OwnedBytes::new(data))
    }
}

/// Streams a file to the writer object `open_write` returned: `write()` for
/// each chunk of at most `WRITE_CHUNK` bytes, then `close()` once tantivy
/// terminates the file. A file dropped without being terminated, or whose
/// writing failed, gets `abort()` instead, if the writer has one, and is
/// never closed, so a partial file is never published.
struct PyFileWriter {
    /// `None` once closed or aborted.
    writer: Option<Py<PyAny>>,
    buffer: Vec<u8>,
    /// Set when a `write()` failed: the file can no longer be completed.
    failed: bool,
}

impl PyFileWriter {
    /// Pass the buffered bytes (at most `WRITE_CHUNK`) to `write()`.
    fn send_buffer(&mut self) -> io::Result<()> {
        if self.buffer.is_empty() {
            return Ok(());
        }
        let chunk = std::mem::take(&mut self.buffer);
        let writer = self.writer.as_ref().ok_or_else(closed)?;
        let result = with_gil(|py| {
            let returned = writer
                .call_method1(py, "write", (PyBytes::new(py, &chunk),))
                .map_err(|e| to_io_error(py, e))?;
            check_written(returned.bind(py), chunk.len())
        })
        .and_then(|result| result);
        if result.is_err() {
            self.failed = true;
        }
        result
    }

    fn check_usable(&self) -> io::Result<()> {
        if self.writer.is_none() {
            return Err(closed());
        }
        if self.failed {
            return Err(io::Error::other(
                "an earlier write() to this file failed",
            ));
        }
        Ok(())
    }
}

/// `write()` may return None (it wrote everything or raised) or the number
/// of bytes written, which must be the whole chunk: a short write would
/// silently corrupt the index.
fn check_written(returned: &Bound<'_, PyAny>, len: usize) -> io::Result<()> {
    if returned.is_none() {
        return Ok(());
    }
    match returned.extract::<usize>() {
        Ok(written) if written == len => Ok(()),
        Ok(written) => Err(io::Error::new(
            io::ErrorKind::WriteZero,
            format!(
                "write() wrote {written} of {len} bytes; it must write the \
                 whole chunk (return None or {len}) or raise"
            ),
        )),
        Err(_) => Err(io::Error::other(format!(
            "write() returned {}; it must return None or the number of bytes \
             written",
            returned
                .repr()
                .map(|r| r.to_string())
                .unwrap_or_else(|_| "an unprintable value".into())
        ))),
    }
}

fn closed() -> io::Error {
    io::Error::other("write to a file that was already closed")
}

impl Write for PyFileWriter {
    fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
        self.check_usable()?;
        // Fill the buffer up to WRITE_CHUNK at a time, so no call to Python
        // receives more than that, however large `buf` is.
        let mut rest = buf;
        while !rest.is_empty() {
            let take = (WRITE_CHUNK - self.buffer.len()).min(rest.len());
            self.buffer.extend_from_slice(&rest[..take]);
            rest = &rest[take..];
            if self.buffer.len() == WRITE_CHUNK {
                self.send_buffer()?;
            }
        }
        Ok(buf.len())
    }

    fn flush(&mut self) -> io::Result<()> {
        // Nothing to do: the file becomes visible only when closed.
        Ok(())
    }
}

impl TerminatingWrite for PyFileWriter {
    fn terminate_ref(&mut self, _: AntiCallToken) -> io::Result<()> {
        if self.writer.is_none() {
            return Ok(());
        }
        // Never close a file with a failed write: Drop aborts it instead.
        self.check_usable()?;
        self.send_buffer()?;
        // Taken before close(): whatever happens, close() and abort() are
        // never both called. A failed close() is the backend's to clean up
        // (see tantivy.FileWriter.close).
        let writer = self.writer.take().expect("checked above");
        with_gil(|py| {
            writer
                .call_method0(py, "close")
                .map(drop)
                .map_err(|e| to_io_error(py, e))
        })?
    }
}

impl Drop for PyFileWriter {
    fn drop(&mut self) {
        let Some(writer) = self.writer.take() else {
            return;
        };
        // An error here (including shutdown) leaves the file unfinished,
        // which it already is; there is no caller to report it to.
        let _ = with_gil(|py| {
            let writer = writer.bind(py);
            if writer.hasattr("abort").unwrap_or(false) {
                if let Err(e) = writer.call_method0("abort") {
                    eprintln!(
                        "tantivy: failed to abort an unfinished file: {e}"
                    );
                }
            }
        });
    }
}
