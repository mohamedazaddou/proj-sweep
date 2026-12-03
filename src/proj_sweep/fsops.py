"""Filesystem plumbing for the destructive path: long paths, read-only files, locked files.

Policy (what may be deleted) lives in :mod:`proj_sweep.safety`; this module only knows how
to make an already validated path disappear on the current platform.

Three Windows behaviours make a plain ``shutil.rmtree`` / ``Path.unlink`` fail:

* a file carrying the read-only attribute cannot be unlinked (``[WinError 5]``), and the
  attribute is common in trees produced by package managers and checkouts;
* a path longer than ``MAX_PATH`` (260 characters) is rejected unless it is passed in the
  ``\\\\?\\`` extended-length form (``[WinError 206]``), which ``node_modules`` nests hit;
* an antivirus, the search indexer or a file watcher can hold a handle for a moment
  (``[WinError 32]``), which is transient and worth retrying.

Every helper degrades to a no-op on POSIX: Linux behaviour is unchanged.
"""

from __future__ import annotations

import os
import shutil
import stat
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

#: Bounded retry for transient failures (locked file). Small on purpose: a scan can hold
#: hundreds of artifacts and a user waiting on it must not pay a long timeout per failure.
ATTEMPTS = 4
RETRY_DELAY = 0.15  # seconds, multiplied by the attempt number

_WINDOWS_LONG_PREFIX = "\\\\?\\"


def long_path(path: str | Path) -> str:
    """Return *path* in the extended-length form the Win32 API accepts past ``MAX_PATH``.

    The prefix is only meaningful on Windows and only for absolute, already normalised
    paths, which is what the safety gate hands over. It is left out everywhere else.
    """
    raw = str(path)
    if os.name != "nt" or raw.startswith((_WINDOWS_LONG_PREFIX, "\\\\.\\")):
        return raw
    absolute = os.path.abspath(raw)
    if absolute.startswith("\\\\"):  # UNC share: \\server\share -> \\?\UNC\server\share
        return f"{_WINDOWS_LONG_PREFIX}UNC{absolute[1:]}"
    return _WINDOWS_LONG_PREFIX + absolute


def strip_long_prefix(path: str) -> str:
    """Drop a ``\\\\?\\`` / ``\\\\?\\UNC\\`` prefix so resolved paths compare as plain ones."""
    if path.startswith(f"{_WINDOWS_LONG_PREFIX}UNC\\"):
        return "\\\\" + path[len(_WINDOWS_LONG_PREFIX) + 4 :]
    if path.startswith(_WINDOWS_LONG_PREFIX):
        return path[len(_WINDOWS_LONG_PREFIX) :]
    return path


def resolve_existing(path: Path) -> Path:
    """``Path.resolve(strict=True)`` that also works past ``MAX_PATH`` on Windows."""
    try:
        return path.resolve(strict=True)
    except OSError:
        if os.name != "nt":
            raise
        os.lstat(long_path(path))  # raises if the path really is unusable
        return Path(strip_long_prefix(os.path.realpath(long_path(path))))


def clear_readonly(path: str | Path) -> bool:
    """Clear the read-only attribute that blocks deletion on Windows.

    Returns True when the attribute was cleared. On POSIX the read-only bit does not
    prevent unlinking a file from a writable directory, so this is deliberately a no-op:
    deletion must not silently chmod files on Linux.
    """
    if os.name != "nt":
        return False
    try:
        os.chmod(long_path(path), stat.S_IWRITE)
    except OSError:
        return False
    return True


def _rmtree(target: str, errors: list[OSError]) -> None:
    def on_error(function: Callable[..., Any], failed: str, exc: BaseException) -> None:
        if isinstance(exc, FileNotFoundError):
            return  # already gone: a concurrent cleaner won the race
        # Clearing the attribute lets this pass delete as much as it can; whatever is left
        # is retried by delete_path, which re-raises the recorded cause if it never clears.
        clear_readonly(failed)
        if isinstance(exc, OSError):
            errors.append(exc)

    shutil.rmtree(target, onexc=on_error)


def _delete_once(target: str, errors: list[OSError]) -> None:
    info = os.lstat(target)
    if stat.S_ISDIR(info.st_mode):
        _rmtree(target, errors)
    else:
        os.unlink(target)


def delete_path(path: Path, *, attempts: int | None = None, delay: float | None = None) -> None:
    """Delete a file or a whole tree, surviving read-only files and transient locks.

    Raises the first recorded ``OSError`` when the path is still present after *attempts*:
    the caller must be able to report *why* the deletion failed, so nothing is swallowed.
    """
    max_attempts = ATTEMPTS if attempts is None else attempts
    pause = RETRY_DELAY if delay is None else delay
    target = long_path(path)
    errors: list[OSError] = []
    for attempt in range(1, max_attempts + 1):
        try:
            _delete_once(target, errors)
        except FileNotFoundError:
            return
        except OSError as exc:
            errors.append(exc)
        if not os.path.lexists(target):
            return
        if attempt < max_attempts and pause > 0:
            time.sleep(pause * attempt)
    raise errors[0] if errors else OSError(f"{path} is still present after {max_attempts} attempts")


def move_path(
    src: Path, dst: Path, *, attempts: int | None = None, delay: float | None = None
) -> None:
    """Move *src* to *dst*, including across volumes, without losing data on a failure.

    ``shutil.move`` copies then deletes with a plain ``rmtree``, so a quarantine on another
    drive fails halfway on a read-only or long path and leaves the source behind. Here the
    copy is completed first and the source is removed with :func:`delete_path`.
    """
    destination = long_path(dst)
    Path(destination).parent.mkdir(parents=True, exist_ok=True)
    try:
        os.rename(long_path(src), destination)  # same volume: atomic, no copy
        return
    except OSError:
        pass
    source = long_path(src)
    try:
        if os.path.isdir(source) and not os.path.islink(source):
            shutil.copytree(source, destination, symlinks=True)
        else:
            shutil.copy2(source, destination, follow_symlinks=False)
    except OSError as exc:
        shutil.rmtree(destination, ignore_errors=True)
        raise exc
    delete_path(src, attempts=attempts, delay=delay)
