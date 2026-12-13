"""The interface for storing an index somewhere other than local disk.

Pass any object with these methods as ``path`` to ``Index``, ``Index.open``,
``Index.exists`` or ``Index.is_compatible``, and tantivy reads and writes the
index through it. This is how a separate package can keep indexes in object
storage, a database, or anywhere else, without tantivy-py knowing about it.

These classes are ``typing.Protocol`` definitions for type checkers and
documentation: a directory does not need to inherit from them.

Paths are file names relative to the index's root, such as ``meta.json`` or
``0b1c....idx``. Report a missing file by raising ``FileNotFoundError``.
tantivy calls these methods from its own threads, often several at once, so
they must be thread-safe.

Interpreter shutdown
--------------------
At a normal interpreter exit (the end of the program, ``sys.exit()``, or an
uncaught exception), tantivy-py, before Python finalises:

1. waits, for up to 10 seconds, for reader reloads started by commits to
   finish, cleanup included, and for any call into a directory in progress;
2. then stops tantivy's background threads from calling into Python, so
   other background work still running (a merge, say) fails at its next
   call, without publishing a commit;
3. then releases every lock still held through a directory, including the
   writer lock of an ``IndexWriter`` that is still alive.

No cleanup is possible if the process ends abnormally: ``os._exit()``, a
signal such as SIGKILL, a crash, or a lost machine. A backend whose locks
outlive the process (for example a conditionally created object) needs its
own way to recover a lock whose holder died, such as a lease that expires or
a documented manual removal. Likewise ``abort()`` is not guaranteed to run,
so partial uploads may need the storage's own expiry.
"""

from __future__ import annotations

from typing import Optional, Protocol, runtime_checkable

__all__ = ["Directory", "DirectoryLock", "FileReader", "FileWriter"]


@runtime_checkable
class FileReader(Protocol):
    """An open file, returned by ``Directory.open_read``.

    tantivy keeps the reader for as long as it uses the file, which can be
    after the file is deleted or its name reused: a searcher opened before a
    merge keeps reading the segments it started with. So a reader must keep
    returning the same bytes for its whole life, whatever happens to the
    path. An in-memory directory can hold a reference to the immutable
    bytes; other backends can keep a file descriptor open or pin an object
    version.
    """

    def size(self) -> int:
        """Size of the file in bytes."""

    def read_range(self, start: int, end: int) -> bytes:
        """Bytes ``start`` to ``end`` (exclusive) of the file.

        Must return exactly ``end - start`` bytes. Searches make many small
        reads, so a directory over slow storage will usually want to cache
        them; index files never change once written, which makes caching
        safe. tantivy-py does no caching of its own.
        """


@runtime_checkable
class FileWriter(Protocol):
    """A file being written, returned by ``Directory.open_write``.

    The file must not become visible (to ``exists`` or ``open_read``) until
    ``close`` returns. Index files are written once and never modified
    afterwards.

    A writer may also have an ``abort()`` method, taking no arguments. If it
    does, tantivy calls it instead of ``close`` when it abandons the file,
    for example after an error or a failed ``write``, so the backend can
    discard the partial data. Without one, an abandoned file is simply never
    closed. It is not declared here, so that writers without it still match
    this protocol.
    """

    def write(self, data: bytes) -> Optional[int]:
        """Append all of ``data``, a chunk of at most 1 MiB.

        Return None, or ``len(data)`` as a Python file object would. Anything
        else, including a shorter count, fails the write, and with it the
        commit; so does raising. A file with a failed write is never closed.
        """

    def close(self) -> None:
        """Finish the file and make it visible. Called at most once.

        If ``close`` raises, the commit fails with that error and tantivy
        does not call ``abort``: whatever ``close`` had started (finalising a
        multipart upload, say) is the backend's to clean up before raising.
        The file must not be left visible unless it is complete.
        """


@runtime_checkable
class DirectoryLock(Protocol):
    """A held lock, returned by ``Directory.acquire_lock``."""

    def release(self) -> None:
        """Release the lock. Called once, when tantivy no longer needs it."""


@runtime_checkable
class Directory(Protocol):
    """Storage for one index."""

    def open_read(self, path: str) -> FileReader:
        """Open a file for reading. Raises FileNotFoundError if missing."""

    def exists(self, path: str) -> bool:
        """Whether the file exists."""

    def delete(self, path: str) -> None:
        """Delete the file. Raises FileNotFoundError if it is missing."""

    def atomic_read(self, path: str) -> bytes:
        """The whole file. Raises FileNotFoundError if it is missing.

        Used for small metadata files such as ``meta.json``.
        """

    def atomic_write(self, path: str, data: bytes) -> None:
        """Replace the file's contents atomically.

        A concurrent ``atomic_read`` must see either the old or the new
        contents, never a mix. Writing ``meta.json`` is how a commit becomes
        visible.
        """

    def open_write(self, path: str) -> FileWriter:
        """Start writing a new file.

        Raises FileExistsError if the file already exists. tantivy never
        intends to overwrite a file, so this only happens if something else
        wrote it.
        """

    def acquire_lock(self, path: str) -> Optional[DirectoryLock]:
        """Try to take the lock named ``path``, without waiting.

        Return a handle whose ``release()`` gives the lock up, or ``None`` if
        someone else holds it; tantivy retries when it wants to wait. Only
        one writer may hold ``.tantivy-writer.lock`` at a time, including
        writers in other processes or on other machines, so a shared
        directory needs a lock that works across them (for example a
        conditional create in object storage).
        """
