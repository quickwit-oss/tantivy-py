# How-to Guides

## Installation

tantivy-py can be installed using from [pypi](pypi.org) using pip:

    pip install tantivy

If no binary wheel is present for your operating system the bindings will be
build from source, this means that Rust needs to be installed before building
can succeed.

Note that the bindings are using [PyO3](https://github.com/PyO3/pyo3), which
only supports python3.

## Store an index somewhere other than local disk

`Index`, `Index.open`, `Index.exists` and `Index.is_compatible` take a
filesystem path (a `str`, or since this release any `os.PathLike` such as
`pathlib.Path`), or any object implementing the `tantivy.Directory` protocol.
tantivy then reads and writes the index through that object, which can keep
the files anywhere: object storage, a database, memory. tantivy-py itself
only ships the filesystem and in-memory (`path=None`) storage; support for
other storage belongs in separate packages built on this protocol.

A directory needs these methods. Paths are file names relative to the
index's root, such as `meta.json`.

| Method | Does |
|--------|------|
| `open_read(path) -> reader` | Open a file; raise `FileNotFoundError` if missing. The reader has `size()` and `read_range(start, end)`, which returns exactly bytes `start` to `end`. |
| `exists(path) -> bool` | Whether a file exists. |
| `delete(path)` | Delete a file; raise `FileNotFoundError` if missing. |
| `atomic_read(path) -> bytes` | A whole (small) file; raise `FileNotFoundError` if missing. |
| `atomic_write(path, data)` | Replace a file atomically. Writing `meta.json` is a commit. |
| `open_write(path) -> writer` | Start a new file; raise `FileExistsError` if it exists. The writer gets `write(data)` calls with chunks of at most 1 MiB, each returning `None` or `len(data)`, then `close()`, after which the file must be visible. An optional `abort()` is called instead if tantivy abandons the file or a write failed. |
| `acquire_lock(path) -> handle or None` | Take a lock without waiting, returning a handle with `release()`, or `None` if it is held elsewhere. |

tantivy calls these from several threads at once, so they must be
thread-safe. A reader must keep returning the same bytes for as long as it
exists, even after its file is deleted: searchers opened before a merge keep
reading the segments they started with. Index files are written once and
never changed, so a directory over slow storage can cache reads safely;
tantivy-py does no caching itself. The writer lock
(`.tantivy-writer.lock`) must exclude writers in other processes too if the
storage is shared.

A complete in-memory example:

```python
import threading

import tantivy


class MemoryDirectory:
    def __init__(self):
        self.files = {}
        self.locks = set()
        self.mutex = threading.Lock()

    def open_read(self, path):
        with self.mutex:
            if path not in self.files:
                raise FileNotFoundError(path)
            data = self.files[path]

        # Holds the immutable bytes, so it outlives a deletion.
        class Reader:
            def size(self):
                return len(data)

            def read_range(self, start, end):
                return data[start:end]

        return Reader()

    def exists(self, path):
        with self.mutex:
            return path in self.files

    def delete(self, path):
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
        with self.mutex:
            if path in self.files:
                raise FileExistsError(path)
        directory, chunks = self, []

        class Writer:
            def write(self, data):
                chunks.append(bytes(data))

            def close(self):
                with directory.mutex:
                    directory.files[path] = b"".join(chunks)

        return Writer()

    def acquire_lock(self, path):
        with self.mutex:
            if path in self.locks:
                return None
            self.locks.add(path)
        directory = self

        class Lock:
            def release(self):
                with directory.mutex:
                    directory.locks.discard(path)

        return Lock()


storage = MemoryDirectory()
schema = tantivy.SchemaBuilder().add_text_field("title", stored=True).build()
index = tantivy.Index(schema, path=storage)

writer = index.writer()
writer.add_document(tantivy.Document(title="The Old Man and the Sea"))
writer.commit()
writer.wait_merging_threads()

reopened = tantivy.Index.open(storage)
searcher = reopened.searcher()
assert searcher.search(reopened.parse_query("sea", ["title"]), 1).count == 1
assert isinstance(storage, tantivy.Directory)
```

`tantivy.Directory`, `tantivy.FileWriter` and `tantivy.DirectoryLock` are
`typing.Protocol` classes for type checkers; a directory doesn't need to
inherit from them.

An `Index` notices commits made through itself straight away. Call
`index.reload()` to pick up commits made by another process.

At a normal interpreter exit, tantivy-py first waits (for up to 10 seconds)
for reader reloads started by commits and any call into a directory in
progress to finish, then stops its background threads from calling into
Python (other background work, such as a merge, fails without publishing a
commit), then releases every lock still held, including the
writer lock of a writer that was never closed. If the process ends
abnormally (`os._exit()`, SIGKILL, a crash), nothing can be cleaned up: a
backend whose locks outlive the process needs its own way to recover a lock
whose holder died, and partial uploads may need the storage's own expiry,
since `abort()` may never be called. If `close()` raises, tantivy does not
call `abort()`; the backend cleans up whatever `close()` started.

## Set up a development environment to work on tantivy-py itself

Since tantivy-py includes Rust code, you need a working Rust toolchain.
Install it via [rustup](https://rustup.rs/):

    curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh

Setting up a development environment can be done in a virtual environment using
[`nox`](https://nox.thea.codes) or using local packages using the provided `Makefile`.

For the `nox` setup install the virtual environment and build the bindings using:

    python3 -m pip install nox
    nox

For the `Makefile` based setup run:

    make

Running the tests is done using:

    make test

The `nox` test session will pass pytest arguments through. For example,
to run only the tests including "simple_search" in the test name, and only
on Python 3.11:

    nox -s test-3.11 -- -k simple_search

## Doctests

[Doctests](https://docs.python.org/3/library/doctest.html) are automatically
enabled for all docstrings in the `tantivy` module. Here is a very basic
introduction.  Consider the following hypothetical Rust `struct`:

```rust
/// Tantivy's Document is the object that can be indexed and then searched for.
///
/// Documents are fundamentally a collection of unordered tuples
/// (field_name, value). In this list, one field may appear more than once.
///
/// Example:
///     >>> doc = tantivy.Document()
///     >>> doc.add_text("title", "The Old Man and the Sea")
///     >>> doc.add_text("body", ("He was an old man who fished alone in a "
///     ...                       "skiff in the Gulf Stream and he had gone "
///     ...                       "eighty-four days now without taking a fish."))
///     >>> doc
///     Document(body=[He was an ],title=[The Old Ma])
///
#[pyclass(module = "tantivy")]
#[derive(Clone, Default, PartialEq)]
pub(crate) struct Document {
    pub(crate) field_values: BTreeMap<String, Vec<Value>>,
}
```

When the tests are executed, pytest will automatically search all the docstrings
for `>>>` and `...` and execute the code in the docstring. The output of the
code is compared to the text that follows the code. If the output matches, the
test passes. If the output does not match, the test fails.

In the above example, a Tantivy document object is created, and then the
representation of the document is printed. This representation, and indeed any
output that manual typing would produce, is compared to the text that follows
and this is how doctests work.

Doctests are a great way to ensure that the documentation is accurate and up to
date, and doctests are therefore encouraged be present on every public 
interface that users will interact with. However, doctest are not suitable 
for coverage testing and other more advanced testing methods so you must
judge when to use them.

## Working on tantivy-py documentation

Please be aware that this documentation is structured using the [Diátaxis](https://diataxis.fr/) framework. In very simple terms, this framework will suggest the correct location for different kinds of documentation. Please make sure you gain a basic understanding of the goals of the framework before making large pull requests with new documentation.

This documentation uses the [MkDocs](https://mkdocs.readthedocs.io/en/stable/) framework. This package is specified as an optional dependency in the `pyproject.toml` file. To install all optional dev dependencies into your virtual env, run the following command:

    pip install .[dev]

The [MkDocs](https://mkdocs.readthedocs.io/en/stable/) documentation itself is comprehensive. MkDocs provides some additional context and help around [writing with markdown](https://mkdocs.readthedocs.io/en/stable/user-guide/writing-your-docs/#writing-with-markdown).

If all you want to do is make a few edits right away, the documentation content is in the `/docs` directory and consists of [Markdown](https://www.markdownguide.org/) files, which can be edited with any text editor.

The most efficient way to work is to run a MkDocs livereload server in the background. This will launch a local web server on your dev machine, serve the docs (by default at `http://localhost:8000`), and automatically reload the page after you save any changes to the documentation files.
