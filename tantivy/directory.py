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
"""

from __future__ import annotations

from typing import Optional, Protocol, runtime_checkable

__all__ = ["Directory", "DirectoryLock", "FileWriter"]


@runtime_checkable
class FileWriter(Protocol):
    """A file being written, returned by ``Directory.open_write``.

    The file must not become visible (to ``exists``, ``file_size`` or
    ``read_range``) until ``close`` returns. Index files are written once and
    never modified afterwards.
    """

    def write(self, data: bytes) -> None:
        """Append ``data``. Called with chunks of up to about 1 MiB."""

    def close(self) -> None:
        """Finish the file and make it visible. Called once."""

    def abort(self) -> None:
        """Discard a file that will not be finished. Optional.

        Called instead of ``close`` when tantivy abandons a file, for example
        after an error. If the writer has no ``abort`` method, nothing is
        called.
        """


@runtime_checkable
class DirectoryLock(Protocol):
    """A held lock, returned by ``Directory.acquire_lock``."""

    def release(self) -> None:
        """Release the lock. Called once, when tantivy no longer needs it."""


@runtime_checkable
class Directory(Protocol):
    """Storage for one index."""

    def file_size(self, path: str) -> int:
        """Size of the file in bytes. Raises FileNotFoundError if missing."""

    def read_range(self, path: str, start: int, end: int) -> bytes:
        """Bytes ``start`` to ``end`` (exclusive) of the file.

        Must return exactly ``end - start`` bytes. Searches make many small
        reads, so a remote directory will usually want to cache them; index
        files never change once written, which makes caching safe.
        """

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
        """Start writing a new file. tantivy never writes an existing file."""

    def acquire_lock(self, path: str) -> Optional[DirectoryLock]:
        """Try to take the lock named ``path``, without waiting.

        Return a handle whose ``release()`` gives the lock up, or ``None`` if
        someone else holds it; tantivy retries when it wants to wait. Only
        one writer may hold ``.tantivy-writer.lock`` at a time, including
        writers in other processes or on other machines, so a shared
        directory needs a lock that works across them (for example a
        conditional create in object storage).
        """
