"""Atomic file helpers: write to a temp path, then rename into place."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import tomli_w
import yaml


def write_bytes_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write_yaml(path: Path, data: dict[str, Any]) -> None:
    text = yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
    write_bytes_atomic(path, text.encode("utf-8"))


def read_yaml(path: Path) -> object:
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def write_toml(path: Path, data: dict[str, Any]) -> None:
    write_bytes_atomic(path, tomli_w.dumps(data).encode("utf-8"))


def append_jsonl(path: Path, record: dict[str, Any]) -> None:
    """Append one JSON line; a single write so concurrent appenders do not interleave.

    A last line cut short (a crash, a full disk) is closed first, or it would swallow the
    new record."""
    line = json.dumps(record, ensure_ascii=False, sort_keys=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise OSError(f"{path} is a link to another file; nothing is written through it")
    with path.open("ab+", buffering=0) as fh:
        if fh.seek(0, os.SEEK_END):
            fh.seek(-1, os.SEEK_END)
            if fh.read(1) != b"\n":
                line = "\n" + line
        data = memoryview(line.encode("utf-8"))
        while data:
            data = data[fh.write(data) :]


if sys.platform == "win32":
    import msvcrt

    def _os_lock(fd: int) -> None:
        while True:
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                return
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EDEADLK):
                    return  # a folder without locks: only this process is in order
                time.sleep(0.02)

    def _os_unlock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        with suppress(OSError):
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _os_lock(fd: int) -> None:
        with suppress(OSError):  # a network folder without locks: only this process is in order
            fcntl.flock(fd, fcntl.LOCK_EX)

    def _os_unlock(fd: int) -> None:
        pass  # closing the file lets go of it


@dataclass
class _Held:
    lock: threading.RLock = field(default_factory=threading.RLock)
    depth: int = 0


_held: dict[Path, _Held] = {}
_held_guard = threading.Lock()


@contextmanager
def file_lock(path: Path) -> Iterator[None]:
    """Only one thread of one process at a time is inside, for the same `path`. The same
    thread may enter again. The file stays: deleting it would let two writers in."""
    with _held_guard:
        held = _held.setdefault(path, _Held())
    with held.lock:
        if held.depth:
            held.depth += 1
            try:
                yield
            finally:
                held.depth -= 1
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o644)
        try:
            _os_lock(fd)
            held.depth = 1
            try:
                yield
            finally:
                held.depth = 0
                _os_unlock(fd)
        finally:
            os.close(fd)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())
