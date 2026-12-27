"""Indexes stored through a user-supplied directory object (tantivy.Directory).

`MemoryDirectory` below is a minimal, thread-safe implementation of the
protocol, the kind of thing a separate package would provide for object
storage.
"""

import os
import pathlib
import subprocess
import sys
import threading
import time

import pytest

from tantivy import (
    Directory,
    Document,
    FileReader,
    FileWriter,
    Index,
    SchemaBuilder,
)


class MemoryDirectory:
    def __init__(self):
        self.files = {}
        self.locks = set()
        self.mutex = threading.Lock()
        self.calls = []
        self.aborted = []

    def _log(self, *call):
        with self.mutex:
            self.calls.append(call)

    def open_read(self, path):
        self._log("open_read", path)
        with self.mutex:
            if path not in self.files:
                raise FileNotFoundError(path)
            # The reader holds the immutable bytes, so it keeps working after
            # the file is deleted or its name reused.
            return MemoryReader(self, self.files[path])

    def exists(self, path):
        self._log("exists", path)
        with self.mutex:
            return path in self.files

    def delete(self, path):
        self._log("delete", path)
        with self.mutex:
            if path not in self.files:
                raise FileNotFoundError(path)
            del self.files[path]

    def atomic_read(self, path):
        with self.mutex:
            if path not in self.files:
                raise FileNotFoundError(path)
            return self.files[path]

    def atomic_write(self, path, data):
        with self.mutex:
            self.files[path] = bytes(data)

    def open_write(self, path):
        self._log("open_write", path)
        with self.mutex:
            if path in self.files:
                raise FileExistsError(path)
        return MemoryWriter(self, path)

    def acquire_lock(self, path):
        with self.mutex:
            if path in self.locks:
                return None
            self.locks.add(path)
        return MemoryLock(self, path)


class MemoryReader:
    def __init__(self, directory, data):
        self.directory = directory
        self.data = data

    def size(self):
        return len(self.data)

    def read_range(self, start, end):
        self.directory._log("read_range", start, end)
        return self.data[start:end]


class MemoryWriter:
    def __init__(self, directory, path):
        self.directory = directory
        self.path = path
        self.chunks = []

    def write(self, data):
        self.chunks.append(bytes(data))

    def close(self):
        with self.directory.mutex:
            self.directory.files[self.path] = b"".join(self.chunks)

    def abort(self):
        self.directory.aborted.append(self.path)


class MemoryLock:
    def __init__(self, directory, path):
        self.directory = directory
        self.path = path

    def release(self):
        with self.directory.mutex:
            self.directory.locks.discard(self.path)


class DiskDirectory:
    """A directory on local disk whose locks are files created exclusively,
    so, like a lock in object storage, a lock that is never released
    outlives the process."""

    def __init__(self, root):
        self.root = os.fspath(root)

    def _path(self, path):
        return os.path.join(self.root, path)

    def open_read(self, path):
        # Read it all now: the bytes stay valid after the file is deleted.
        with open(self._path(path), "rb") as f:
            return BytesReader(f.read())

    def exists(self, path):
        return os.path.exists(self._path(path))

    def delete(self, path):
        os.remove(self._path(path))

    def atomic_read(self, path):
        with open(self._path(path), "rb") as f:
            return f.read()

    def atomic_write(self, path, data):
        tmp = self._path(path) + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        _replace(tmp, self._path(path))

    def open_write(self, path):
        if os.path.exists(self._path(path)):
            raise FileExistsError(path)
        return DiskWriter(self._path(path))

    def acquire_lock(self, path):
        try:
            fd = os.open(self._path(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            return None
        except PermissionError:
            if os.name != "nt":
                raise
            return None  # Windows: the previous holder's file is being deleted
        os.close(fd)
        return DiskLock(self._path(path))

    def held_locks(self):
        return sorted(p for p in os.listdir(self.root) if p.endswith(".lock"))


def _replace(src, dst):
    # On Windows, replacing a file another thread has open fails for a moment.
    for attempt in range(50):
        try:
            return os.replace(src, dst)
        except PermissionError:
            if os.name != "nt" or attempt == 49:
                raise
            time.sleep(0.01)


class BytesReader:
    def __init__(self, data):
        self.data = data

    def size(self):
        return len(self.data)

    def read_range(self, start, end):
        return self.data[start:end]


class DiskWriter:
    def __init__(self, path):
        self.path = path
        self.file = open(path + ".partial", "wb")

    def write(self, data):
        self.file.write(data)

    def close(self):
        self.file.close()
        _replace(self.path + ".partial", self.path)

    def abort(self):
        self.file.close()
        os.remove(self.path + ".partial")


class DiskLock:
    def __init__(self, path):
        self.path = path

    def release(self):
        os.remove(self.path)


def _schema():
    return (
        SchemaBuilder()
        .add_text_field("title", stored=True)
        .add_text_field("body")
        .add_integer_field("n", fast=True)
        .build()
    )


def _add(index, *titles, num_threads=1):
    writer = index.writer(15_000_000 * num_threads, num_threads)
    for i, title in enumerate(titles):
        writer.add_document(Document(title=title, body=f"body of {title}", n=i))
    writer.commit()
    writer.wait_merging_threads()


def _titles(index, query="body", limit=1000):
    searcher = index.searcher()
    result = searcher.search(index.parse_query(query, ["title", "body"]), limit)
    return sorted(searcher.doc(addr)["title"][0] for _, addr in result.hits)


@pytest.fixture
def directory():
    return MemoryDirectory()


def test_reference_directory_satisfies_the_protocols(directory):
    assert isinstance(directory, Directory)
    assert isinstance(directory.open_write("x"), FileWriter)
    directory.files["y"] = b"abc"
    assert isinstance(directory.open_read("y"), FileReader)


def test_abort_is_optional(directory):
    # A writer without abort() still matches the protocol and works.
    class PlainWriter:
        def __init__(self, inner):
            self.inner = inner

        def write(self, data):
            self.inner.write(data)

        def close(self):
            self.inner.close()

    class Plain(MemoryDirectory):
        def open_write(self, path):
            return PlainWriter(super().open_write(path))

    plain = Plain()
    assert isinstance(plain.open_write("x"), FileWriter)
    _add(Index(_schema(), path=plain), "one")
    assert _titles(Index.open(plain)) == ["one"]


def test_writes_do_not_check_exists_first(directory):
    index = Index(_schema(), path=directory)
    directory.calls.clear()
    _add(index, "one")
    written = {call[1] for call in directory.calls if call[0] == "open_write"}
    assert written, "the commit opened its new files"
    assert not [c for c in directory.calls if c[0] == "exists" and c[1] in written]


def test_create_search_and_reopen(directory):
    assert not Index.exists(directory)
    index = Index(_schema(), path=directory)
    _add(index, "old man and the sea", "of mice and men")
    index.reload()
    assert _titles(index, "sea") == ["old man and the sea"]

    assert Index.exists(directory)
    assert Index.is_compatible(directory)
    assert "meta.json" in directory.files
    assert any(call[0] == "read_range" for call in directory.calls)

    reopened = Index.open(directory)
    assert _titles(reopened) == ["of mice and men", "old man and the sea"]


def test_successful_writes_are_never_aborted(directory):
    _add(Index(_schema(), path=directory), "one", "two", num_threads=2)
    assert directory.aborted == []


def test_meta_lock_is_retried_while_busy(directory):
    # tantivy waits for .tantivy-meta.lock by asking again; a directory only
    # ever answers without waiting.
    busy = {"count": 3}
    acquire = directory.acquire_lock

    def acquire_lock(path):
        if path == ".tantivy-meta.lock" and busy["count"]:
            busy["count"] -= 1
            return None
        return acquire(path)

    directory.acquire_lock = acquire_lock
    _add(Index(_schema(), path=directory), "one")
    assert busy["count"] == 0
    assert _titles(Index.open(directory)) == ["one"]


def test_writer_lock_busy_fails_without_waiting(directory):
    index = Index(_schema(), path=directory)
    directory.acquire_lock = lambda path: None
    started = time.monotonic()
    with pytest.raises(ValueError, match="LockBusy"):
        index.writer()
    assert time.monotonic() - started < 1


def test_failed_release_is_reported_as_unraisable(directory, monkeypatch):
    reported = []
    monkeypatch.setattr(sys, "unraisablehook", reported.append)
    acquire = directory.acquire_lock

    class Stuck:
        def __init__(self, lock):
            self.lock = lock

        def release(self):
            self.lock.release()
            raise RuntimeError("cannot release")

    directory.acquire_lock = lambda path: Stuck(acquire(path))
    index = Index(_schema(), path=directory)
    index.config_reader("Manual")  # no background reload to wait for
    _add(index, "one")
    assert reported
    assert all(isinstance(r.exc_value, RuntimeError) for r in reported)
    assert directory.locks == set()


def test_reuse_appends_to_existing_index(directory):
    _add(Index(_schema(), path=directory), "first")
    index = Index(_schema(), path=directory, reuse=True)
    _add(index, "second")
    index.reload()
    assert _titles(index) == ["first", "second"]


def test_reuse_false_replaces_existing_index(directory):
    # As on disk: the new, empty index replaces the old one.
    _add(Index(_schema(), path=directory), "first")
    index = Index(_schema(), path=directory, reuse=False)
    index.reload()
    assert index.searcher().num_docs == 0


def test_index_reloads_on_its_own_commits(directory):
    index = Index(_schema(), path=directory)
    _add(index, "one")
    deadline = time.time() + 10
    while _titles(index) != ["one"]:
        assert time.time() < deadline, "reader never reloaded"
        time.sleep(0.05)


def test_only_one_writer_at_a_time(directory):
    index = Index(_schema(), path=directory)
    writer = index.writer(15_000_000, 1)
    assert ".tantivy-writer.lock" in directory.locks
    with pytest.raises(ValueError, match="(?i)lock"):
        Index.open(directory).writer(15_000_000, 1)
    writer.commit()
    writer.wait_merging_threads()
    del writer
    assert ".tantivy-writer.lock" not in directory.locks
    Index.open(directory).writer(15_000_000, 1)


def test_dropping_an_uncommitted_writer_releases_its_lock(directory):
    index = Index(_schema(), path=directory)
    writer = index.writer(15_000_000, 1)
    writer.add_document(Document(title="never committed", body="body", n=0))
    del writer
    assert ".tantivy-writer.lock" not in directory.locks
    assert not _titles(Index.open(directory))


def test_many_threads_merges_and_garbage_collection(directory):
    # Several indexing threads and background merges all call back into
    # Python at once; this would deadlock if any of them waited on the GIL
    # while it was held by a thread waiting on them.
    index = Index(_schema(), path=directory)
    for batch in range(5):
        _add(index, *[f"b{batch}d{i}" for i in range(200)], num_threads=4)
    index.reload()
    assert len(_titles(index)) == 1000
    # Merges replaced segments, and the replaced files were deleted.
    assert any(call[0] == "delete" for call in directory.calls)


CHUNK = 1024 * 1024


class RecordingDirectory(MemoryDirectory):
    """Records the size of every write(), per file."""

    def __init__(self):
        super().__init__()
        self.writes = {}

    def open_write(self, path):
        directory = self
        sizes = self.writes.setdefault(path, [])

        class Recording(MemoryWriter):
            def write(self, data):
                sizes.append(len(data))
                super().write(data)

        return Recording(directory, path)


def test_large_file_is_streamed_in_bounded_chunks():
    # 5 MB of incompressible bytes in one stored field: the .store file must
    # arrive in several write() calls of at most 1 MiB, and read back intact.
    directory = RecordingDirectory()
    schema = SchemaBuilder().add_bytes_field("data", stored=True).build()
    payload = os.urandom(5_000_000)
    index = Index(schema, path=directory)
    writer = index.writer(50_000_000, 1)
    writer.add_document(Document(data=payload))
    writer.commit()
    writer.wait_merging_threads()

    store = [p for p in directory.writes if p.endswith(".store")]
    assert len(store) == 1
    sizes = directory.writes[store[0]]
    assert len(sizes) >= 5, sizes
    assert max(max(s, default=0) for s in directory.writes.values()) <= CHUNK
    assert sum(sizes) == len(directory.files[store[0]])

    reopened = Index.open(directory)
    searcher = reopened.searcher()
    assert searcher.doc(tantivy_doc_address(0, 0))["data"] == [payload]


def tantivy_doc_address(segment_ord, doc):
    from tantivy import DocAddress

    return DocAddress(segment_ord, doc)


def _failing_store_writes(directory, write):
    """A copy of `directory` whose writers call `write(writer, data)` for
    .store files, and record aborted files."""

    class Failing(MemoryDirectory):
        def open_write(self, path):
            writer = MemoryWriter(self, path)
            if path.endswith(".store"):
                writer.write = lambda data: write(writer, data)
            return writer

    failing = Failing()
    failing.files = directory.files
    failing.locks = directory.locks
    return failing


def _commit_fails_and_index_is_unchanged(directory, broken, match):
    _add(Index(_schema(), path=directory), "kept")
    meta_before = directory.files["meta.json"]

    index = Index.open(broken)
    writer = index.writer(15_000_000, 1)
    writer.add_document(Document(title="lost", body="body", n=1))
    with pytest.raises(ValueError, match=match):
        writer.commit()
    del writer

    # No commit was published, the half-written file was aborted rather
    # than closed, and the index still opens with its previous contents.
    assert directory.files["meta.json"] == meta_before
    assert any(p.endswith(".store") for p in broken.aborted)
    assert not any(
        p.endswith(".store") and p in directory.files and p in broken.aborted
        for p in directory.files
    )
    assert _titles(Index.open(directory)) == ["kept"]


def test_short_write_fails_the_commit(directory):
    def short(writer, data):
        writer.chunks.append(bytes(data[:-1]))
        return len(data) - 1

    _commit_fails_and_index_is_unchanged(
        directory,
        _failing_store_writes(directory, short),
        r"wrote \d+ of \d+ bytes",
    )


def test_write_exception_fails_the_commit(directory):
    def full(writer, data):
        raise OSError("no space left on device")

    _commit_fails_and_index_is_unchanged(
        directory,
        _failing_store_writes(directory, full),
        "no space left on device",
    )


def test_write_must_return_none_or_the_length(directory):
    def wrong(writer, data):
        writer.chunks.append(bytes(data))
        return "ok"

    _commit_fails_and_index_is_unchanged(
        directory,
        _failing_store_writes(directory, wrong),
        "must return None or the number of bytes",
    )


def test_failed_close_fails_the_commit_without_abort(directory):
    # If close() raises, the commit fails with its error, and abort() is not
    # called: cleaning up after a failed close() is the backend's job.
    _add(Index(_schema(), path=directory), "kept")
    meta_before = directory.files["meta.json"]

    class FailingClose(MemoryDirectory):
        def open_write(self, path):
            writer = super().open_write(path)
            if path.endswith(".store"):

                def close():
                    raise OSError("multipart upload could not be completed")

                writer.close = close
            return writer

    broken = FailingClose()
    broken.files = directory.files
    broken.locks = directory.locks
    writer = Index.open(broken).writer(15_000_000, 1)
    writer.add_document(Document(title="lost", body="body", n=1))
    with pytest.raises(ValueError, match="multipart upload could not be completed"):
        writer.commit()
    del writer

    assert not any(p.endswith(".store") for p in broken.aborted)
    assert directory.files["meta.json"] == meta_before
    assert _titles(Index.open(directory)) == ["kept"]


def test_write_may_return_the_byte_count(directory):
    # Like a Python file object's write().
    def counting(writer, data):
        writer.chunks.append(bytes(data))
        return len(data)

    counted = _failing_store_writes(directory, counting)
    _add(Index(_schema(), path=counted), "one", "two")
    assert _titles(Index.open(counted)) == ["one", "two"]


def test_fast_fields_snippets_and_explain(directory):
    import tantivy

    index = Index(_schema(), path=directory)
    _add(index, "alpha", "beta")
    index.reload()
    searcher = index.searcher()
    query = index.parse_query("alpha", ["title"])
    hits = searcher.search(query, 10).hits
    addrs = [addr for _, addr in hits]
    assert searcher.fast_field_values("n", addrs) == [0]
    snippet = tantivy.SnippetGenerator.create(
        searcher, query, index.schema, "title"
    ).snippet_from_doc(searcher.doc(addrs[0]))
    assert "alpha" in snippet.to_html()
    assert query.explain(searcher, addrs[0]).to_json()


def _with_reader(directory, reader_class):
    """A copy of `directory` whose open_read returns `reader_class`."""

    class Wrapped(MemoryDirectory):
        def open_read(self, path):
            return reader_class(self, super().open_read(path).data)

    wrapped = Wrapped()
    wrapped.files = directory.files
    return wrapped


def test_python_errors_reach_the_caller(directory):
    _add(Index(_schema(), path=directory), "one")

    class Broken(MemoryReader):
        def read_range(self, start, end):
            raise RuntimeError("storage is down")

    with pytest.raises(ValueError, match="RuntimeError: storage is down") as info:
        _titles(Index.open(_with_reader(directory, Broken)))
    assert isinstance(info.value.__cause__, RuntimeError)


@pytest.mark.parametrize("method", ["open_write", "atomic_write", "acquire_lock"])
def test_backend_exception_is_the_cause(directory, method):
    _add(Index(_schema(), path=directory), "one")
    index = Index.open(directory)
    error = PermissionError("denied")

    def fail(*args):
        raise error

    setattr(directory, method, fail)
    with pytest.raises(ValueError) as info:
        _add(index, "two")
    assert info.value.__cause__ is error


def test_keyboard_interrupt_is_not_converted(directory):
    index = Index(_schema(), path=directory)
    writer = index.writer()
    writer.add_document(Document(title="one"))

    def interrupt(*args):
        raise KeyboardInterrupt

    directory.atomic_write = interrupt
    with pytest.raises(KeyboardInterrupt):
        writer.commit()


def test_missing_file_must_be_reported_as_file_not_found(directory):
    # Any other exception is surfaced, not mistaken for a missing file.
    _add(Index(_schema(), path=directory), "one")

    class Loose(MemoryDirectory):
        def open_read(self, path):
            return MemoryReader(self, self.files[path])  # KeyError

    loose = Loose()
    loose.files = directory.files
    del loose.files[next(p for p in loose.files if p.endswith(".idx"))]
    with pytest.raises(ValueError, match="KeyError"):
        Index.open(loose)


def test_short_read_is_an_error(directory):
    _add(Index(_schema(), path=directory), "one")

    class Short(MemoryReader):
        def read_range(self, start, end):
            return super().read_range(start, end)[: max(0, end - start - 1)]

    with pytest.raises(ValueError, match="returned .* bytes, expected"):
        _titles(Index.open(_with_reader(directory, Short)))


def test_old_searcher_survives_gc(directory):
    # tantivy's Directory::delete contract: deleting a file leaves existing
    # readers of it usable. (Test from the review of #772.)
    first = Index(_schema(), path=directory)
    _add(first, "first")
    first.reload()
    searcher = first.searcher()
    query = first.parse_query("first", ["title"])
    addr = searcher.search(query, 1).hits[0][1]

    second = Index.open(directory)
    writer = second.writer(15_000_000, 1)
    writer.delete_all_documents()
    writer.commit()
    second.reload()
    writer.garbage_collect_files()
    writer.wait_merging_threads()

    # The segment's files really were deleted...
    assert not any(p.endswith(".store") for p in directory.files)
    # ...and the old searcher still reads them.
    assert searcher.doc(addr)["title"] == ["first"]


def test_old_searcher_survives_gc_on_disk(tmp_path):
    # The same sequence against the filesystem, for comparison.
    first = Index(_schema(), path=str(tmp_path))
    _add(first, "first")
    first.reload()
    searcher = first.searcher()
    addr = searcher.search(first.parse_query("first", ["title"]), 1).hits[0][1]
    writer = Index.open(str(tmp_path)).writer(15_000_000, 1)
    writer.delete_all_documents()
    writer.commit()
    writer.garbage_collect_files()
    writer.wait_merging_threads()
    assert searcher.doc(addr)["title"] == ["first"]


def test_object_without_the_methods_is_rejected():
    class NotADirectory:
        def exists(self, path):
            return False

    with pytest.raises(
        TypeError, match="NotADirectory is not a complete tantivy.Directory: "
        "it is missing open_read, delete"
    ):
        Index(_schema(), path=NotADirectory())
    for wrong in (42, None, b"/tmp"):
        with pytest.raises(TypeError, match="path must be a str, an os.PathLike"):
            Index.open(wrong)


def test_directory_methods_must_be_callable():
    class Half(MemoryDirectory):
        exists = True

    with pytest.raises(TypeError, match="these are not callable: exists"):
        Index(_schema(), path=Half())


def test_errors_looking_up_methods_propagate():
    class Raising(MemoryDirectory):
        @property
        def delete(self):
            raise RuntimeError("cannot connect")

    with pytest.raises(RuntimeError, match="cannot connect"):
        Index(_schema(), path=Raising())


def test_repr_is_not_needed_to_report_errors():
    class Secret:
        def __repr__(self):
            raise AssertionError("repr() was called")

    with pytest.raises(TypeError, match="Secret"):
        Index.open(Secret())


def test_directory_repr_is_never_called(directory):
    # repr() can fail or reveal connection details.
    class Secret(MemoryDirectory):
        def __repr__(self):
            raise AssertionError("repr() was called")

    _add(Index(_schema(), path=Secret()), "one")


def test_os_pathlike_paths_are_accepted(tmp_path: pathlib.Path):
    # An addition: the bindings previously took only str.
    index = Index(_schema(), path=tmp_path)
    _add(index, "on disk")
    assert Index.exists(tmp_path)
    assert _titles(Index.open(tmp_path)) == ["on disk"]
    assert Index.is_compatible(str(tmp_path))


def test_fspath_errors_propagate():
    class BrokenPath:
        def __fspath__(self):
            raise RuntimeError("no path today")

    with pytest.raises(RuntimeError, match="no path today"):
        Index.open(BrokenPath())


def test_directory_with_fspath_is_used_as_a_directory():
    # A directory class may also implement __fspath__ (for logging, say);
    # having every directory method decides that it is a directory.
    class Named(MemoryDirectory):
        def __fspath__(self):
            raise AssertionError("treated as a path")

    named = Named()
    _add(Index(_schema(), path=named), "one")
    assert _titles(Index.open(named)) == ["one"]


def test_bytes_fspath_is_rejected():
    class BytesPath:
        def __fspath__(self):
            return b"/tmp/index"

    with pytest.raises(TypeError, match=r"BytesPath.__fspath__\(\) returned bytes"):
        Index.open(BytesPath())


# Child processes for the shutdown tests: argv = tests dir, index dir,
# scenario. Each ends with the interpreter shutting down while index work
# might still be using the directory.
_SHUTDOWN_CHILD = """
import sys, threading, time
sys.path.insert(0, sys.argv[1])
import test_directory as t

root, scenario = sys.argv[2], sys.argv[3]
reading = threading.Event()


class SlowMetaRead(t.DiskDirectory):
    # A background reader reload holds the meta lock and is still reading
    # meta.json when the interpreter starts shutting down.
    def atomic_read(self, path):
        if (
            path == "meta.json"
            and ".tantivy-meta.lock" in self.held_locks()
            and threading.current_thread() is not threading.main_thread()
        ):
            reading.set()
            time.sleep(0.5)
        return super().atomic_read(path)


if scenario == "rapid-commits":
    index = t.Index(t._schema(), path=t.DiskDirectory(root))
    writer = index.writer(15_000_000, 1)
    for i in range(20):
        writer.add_document(t.Document(title="hello", body="body", n=i))
        writer.commit()
elif scenario == "slow-reload":
    index = t.Index(t._schema(), path=SlowMetaRead(root))
    t._add(index, "hello")
    assert reading.wait(3), "the background reload never started"
elif scenario in ("live-writer", "leaked-writer"):
    index = t.Index(t._schema(), path=t.DiskDirectory(root))
    index.config_reader("Manual")
    writer = index.writer(15_000_000, 1)
    writer.add_document(t.Document(title="hello", body="body", n=0))
    writer.commit()
    if scenario == "leaked-writer":
        # CPython need not destroy objects still alive at exit; force that
        # with a reference that is never released.
        import ctypes
        ctypes.pythonapi.Py_IncRef(ctypes.py_object(writer))
"""


@pytest.mark.parametrize(
    "scenario", ["rapid-commits", "slow-reload", "live-writer", "leaked-writer"]
)
def test_shutdown_exits_cleanly_and_releases_locks(tmp_path, scenario):
    # Regression tests for interpreter shutdown with a Python directory:
    # - reload threads entering Python during finalisation crashed the
    #   process (SIGSEGV, or "Fatal Python error: gilstate_tss_set");
    # - a lock held by a background reload, or by a writer not destroyed at
    #   exit, was never released, so the next process could not open the
    #   index.
    # The locks are files created exclusively, so a leaked one persists.
    here = os.path.dirname(os.path.abspath(__file__))
    for run in range(3):
        root = tmp_path / f"run{run}"
        root.mkdir()
        result = subprocess.run(
            [sys.executable, "-c", _SHUTDOWN_CHILD, here, str(root), scenario],
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert result.returncode == 0, (
            f"exit status {result.returncode}\n{result.stderr[-2000:]}"
        )
        assert result.stderr == ""
        directory = DiskDirectory(root)
        assert directory.held_locks() == [], result.stderr[-2000:]
        index = Index.open(directory)
        assert "hello" in _titles(index, "hello")
        index.writer(15_000_000, 1)  # the writer lock is free


# Exits right after committing, while the reader-reload threads tantivy
# starts on each commit are still calling into the directory.
_EXIT_AFTER_COMMITS = """
import sys
sys.path.insert(0, sys.argv[1])
import test_directory as t

index = t.Index(t._schema(), path=t.MemoryDirectory())
writer = index.writer(15_000_000, 1)
for i in range(20):
    writer.add_document(t.Document(title=f"doc {i}", body="body", n=i))
    writer.commit()
"""


def test_process_exits_cleanly_after_commits():
    # Regression test: reload threads entering Python while the interpreter
    # finalised crashed the process (SIGSEGV, or "Fatal Python error:
    # gilstate_tss_set") after all work had succeeded. It was intermittent,
    # so run several fresh processes and check every exit status.
    here = os.path.dirname(os.path.abspath(__file__))
    for _ in range(5):
        result = subprocess.run(
            [sys.executable, "-c", _EXIT_AFTER_COMMITS, here],
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert result.returncode == 0, (
            f"exit status {result.returncode}\n{result.stderr[-2000:]}"
        )


_FORKED_CHILD = """
import os, sys
sys.path.insert(0, sys.argv[1])
import test_directory as t

directory = t.DiskDirectory(sys.argv[2])
index = t.Index(t._schema(), path=directory)
index.config_reader("Manual")
writer = index.writer(15_000_000, 1)
if os.fork() == 0:
    sys.exit(0)  # runs the child's exit hooks
os.wait()
assert ".tantivy-writer.lock" in directory.held_locks(), directory.held_locks()
try:
    t.Index.open(t.DiskDirectory(sys.argv[2])).writer(15_000_000, 1)
except ValueError as e:
    assert "LockBusy" in str(e), e
else:
    raise AssertionError("a second writer got the lock")
"""


@pytest.mark.skipif(not hasattr(os, "fork"), reason="needs os.fork")
def test_forked_child_does_not_release_the_parents_locks(tmp_path):
    # Regression test: a forked child's exit released locks the parent
    # still held, letting a second writer open the index.
    here = os.path.dirname(os.path.abspath(__file__))
    result = subprocess.run(
        [sys.executable, "-c", _FORKED_CHILD, here, str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr[-2000:]


_GC_ON_INDEXING_THREAD = """
import gc, os, sys, threading
sys.path.insert(0, sys.argv[1])
import test_directory as t

dropped = threading.Event()
collected = threading.Event()


class CollectingWriter(t.MemoryWriter):
    def write(self, data):
        if dropped.is_set() and threading.current_thread() is not threading.main_thread():
            gc.collect()
            collected.set()
        return super().write(data)


class Directory(t.MemoryDirectory):
    def open_write(self, path):
        super().open_write(path)
        return CollectingWriter(self, path)


index = t.Index(t._schema(), path=Directory())
gc.disable()
writer = index.writer(15_000_000, 1)
for i in range(8000):
    writer.add_document(t.Document(title=os.urandom(600).hex(), body="x", n=i))
cycle = [writer]
cycle.append(cycle)
del writer, cycle
dropped.set()
assert collected.wait(60), "no indexing thread wrote a file"
"""


def test_writer_collected_on_an_indexing_thread(tmp_path):
    # Regression test: a writer freed by the garbage collector on one of
    # its own indexing threads waited for that thread to finish, forever.
    here = os.path.dirname(os.path.abspath(__file__))
    result = subprocess.run(
        [sys.executable, "-c", _GC_ON_INDEXING_THREAD, here],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr[-2000:]
