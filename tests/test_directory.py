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

from tantivy import Directory, Document, FileWriter, Index, SchemaBuilder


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

    def file_size(self, path):
        self._log("file_size", path)
        with self.mutex:
            return len(self.files[path])  # KeyError is not FileNotFoundError

    def read_range(self, path, start, end):
        self._log("read_range", path, start, end)
        with self.mutex:
            return self.files[path][start:end]

    def exists(self, path):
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
        return MemoryWriter(self, path)

    def acquire_lock(self, path):
        with self.mutex:
            if path in self.locks:
                return None
            self.locks.add(path)
        return MemoryLock(self, path)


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


class StrictMemoryDirectory(MemoryDirectory):
    """Raises FileNotFoundError for missing files, as the protocol asks."""

    def file_size(self, path):
        try:
            return super().file_size(path)
        except KeyError:
            raise FileNotFoundError(path) from None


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
    return StrictMemoryDirectory()


def test_reference_directory_satisfies_the_protocols(directory):
    assert isinstance(directory, Directory)
    assert isinstance(directory.open_write("x"), FileWriter)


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


def test_large_files_are_streamed_in_chunks(directory):
    chunk_sizes = []

    class CountingWriter(MemoryWriter):
        def write(self, data):
            chunk_sizes.append(len(data))
            super().write(data)

    directory.open_write = lambda path: CountingWriter(directory, path)
    index = Index(_schema(), path=directory)
    writer = index.writer(50_000_000, 1)
    for i in range(3000):
        writer.add_document(Document(title=f"t{i}", body="word " * 300, n=i))
    writer.commit()
    writer.wait_merging_threads()
    assert max(chunk_sizes) <= 2 * 1024 * 1024
    assert len(chunk_sizes) > 1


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


def test_python_errors_reach_the_caller(directory):
    index = Index(_schema(), path=directory)
    _add(index, "one")

    class Broken(StrictMemoryDirectory):
        def read_range(self, path, start, end):
            raise RuntimeError("storage is down")

    broken = Broken()
    broken.files = directory.files
    with pytest.raises(ValueError, match="RuntimeError: storage is down"):
        _titles(Index.open(broken))


def test_missing_file_must_be_reported_as_file_not_found():
    # A KeyError instead of FileNotFoundError is surfaced, not mistaken for
    # a missing file.
    loose = MemoryDirectory()
    index = Index(_schema(), path=loose)
    _add(index, "one")
    del loose.files[next(p for p in loose.files if p.endswith(".idx"))]
    with pytest.raises(ValueError, match="KeyError"):
        Index.open(loose)


def test_short_read_is_an_error(directory):
    index = Index(_schema(), path=directory)
    _add(index, "one")

    class Short(StrictMemoryDirectory):
        def read_range(self, path, start, end):
            return super().read_range(path, start, end)[:-1] if end - start > 1 else b"x"

    short = Short()
    short.files = directory.files
    with pytest.raises(ValueError, match="returned .* bytes, expected"):
        _titles(Index.open(short))


def test_object_without_the_methods_is_rejected():
    class NotADirectory:
        def exists(self, path):
            return False

    with pytest.raises(
        TypeError, match="NotADirectory is not a complete tantivy.Directory: "
        "it is missing file_size, read_range"
    ):
        Index(_schema(), path=NotADirectory())
    for wrong in (42, None, b"/tmp"):
        with pytest.raises(TypeError, match="path must be a str, an os.PathLike"):
            Index.open(wrong)


def test_pathlib_paths_still_work(tmp_path: pathlib.Path):
    index = Index(_schema(), path=tmp_path)
    _add(index, "on disk")
    assert Index.exists(tmp_path)
    assert _titles(Index.open(tmp_path)) == ["on disk"]
    assert Index.is_compatible(str(tmp_path))


# Exits right after committing, while the reader-reload threads tantivy
# starts on each commit are still calling into the directory.
_EXIT_AFTER_COMMITS = """
import sys
sys.path.insert(0, sys.argv[1])
import test_directory as t

index = t.Index(t._schema(), path=t.StrictMemoryDirectory())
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
    for _ in range(10):
        result = subprocess.run(
            [sys.executable, "-c", _EXIT_AFTER_COMMITS, here],
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert result.returncode == 0, (
            f"exit status {result.returncode}\n{result.stderr[-2000:]}"
        )
