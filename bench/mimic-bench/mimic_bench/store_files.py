"""Store filesystem primitives: the lock, the manifest, atomic writes and the errors.

The lowest module of the store: it imports no other store module (``store_inputs``,
``store_designs`` and ``store`` import it). Every module reads the clock as
``store_files._utc_now()``, by attribute, so a test patches it in one place.

The manifest (:class:`StoreManifest`) is updated once per storing step, when the step ends,
however it ends (temp file and rename): once per command for ``run``, once per round for the
benchmark, and once for each proposed set or region wave stored on its own (so ``confirm``, which
stores its set and then runs it, updates it twice). The lines under each key the step wrote, and
under ``designs/``, are recomputed, and every other line is kept as it was. A file present that
cannot be read is left out, counted and reported in one line, and never fails the command. When
``manifest.sha256`` is absent, unreadable or malformed, the step rebuilds it from every file under
``runs/`` and ``designs/``. It is not verified when a command starts: a key's directory edited or
archived by hand keeps its old lines until a command writes under that key, and a command killed,
or whose manifest write failed, leaves it behind; removing ``manifest.sha256`` makes the next
command that writes to the store rebuild it in full.

A command holds ``<store>/.lock``, created with ``O_EXCL``, and removes it when it ends, interrupted
or not. An existing lock refuses the command (:class:`StoreLockedError`); a stale lock, left only
by a crash or SIGKILL, is never removed by the instrument.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import socket
import stat
import sys
import threading
from pathlib import Path
from typing import Any, Callable

from mimic_bench.provenance import sha256_bytes

LOCK_NAME = ".lock"
RUNS = "runs"
DESIGNS = "designs"
MANIFEST = "manifest.sha256"
"""The store manifest's name: the format ``shasum -a 256 -c`` reads from inside the store."""


class StoreLockedError(ValueError):
    """The store is locked by another command (or by a crashed one, whose lock is stale)."""


class StoreError(RuntimeError):
    """A command that cannot start or must stop: a failed check of the trees, executable,
    template, simulation metadata or helpers, or an unusable argument. Exit status 2."""


class PlannedKeysChanged(StoreError):
    """:func:`run_round` would plan its run keys with another executable, inputs or reducer set
    than its caller requires (``expected_planned_with``); nothing was stored or run. Exit status
    2."""


def _utc_now() -> str:
    """The current UTC time in ISO 8601."""
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def _canonical(document: Any) -> str:
    """Canonical JSON: sorted keys, no whitespace, no NaN."""
    return json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False)


def write_atomic(path: Path, data: bytes) -> None:
    """Write ``data`` to ``path`` through a hidden temporary file in the same directory and a
    rename, so a reader (or a crash) never sees a partial file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.parent / f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    temporary.write_bytes(data)
    os.replace(temporary, path)


_write_atomic = write_atomic
"""The name this module's own writes, and the other modules that import it, use for
:func:`write_atomic`."""


def _write_json(path: Path, document: Any) -> None:
    """Write a JSON document atomically, indented, NaN refused."""
    _write_atomic(path, (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8"))


# The lock.


class StoreLock:
    """``<store>/.lock``, created with ``O_EXCL``; a context manager that removes it on exit.

    The file holds the host, PID and start time. An existing file refuses the lock: it is either
    another command's or a stale one left by a crash or SIGKILL, which only a person may remove.
    """

    def __init__(self, store: Path) -> None:
        """A lock on ``store``, not yet taken."""
        self.path = Path(store) / LOCK_NAME
        self._held = False

    def __enter__(self) -> StoreLock:
        """Take the lock.

        Raises:
            StoreLockedError: If the lock file exists; the message names it and its contents.
        """
        content = f"host: {socket.gethostname()}\npid: {os.getpid()}\nstarted_utc: {_utc_now()}\n"
        try:
            descriptor = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            try:
                held = self.path.read_text().strip()
            except OSError as exc:
                held = f"(unreadable: {exc.strerror})"
            raise StoreLockedError(
                f"{self.path}: the store is locked ({held.replace(chr(10), ', ')}); another "
                "command is using it. If that process is gone (a crash or SIGKILL leaves a stale "
                "lock, which the instrument never removes), remove the lock by hand"
            ) from None
        # The lock is ours from here: a failure writing its content must not leave it behind.
        try:
            handle = os.fdopen(descriptor, "w")
        except BaseException:
            os.close(descriptor)
            self._remove()
            raise
        try:
            with handle:
                handle.write(content)
        except BaseException:
            self._remove()
            raise
        self._held = True
        return self

    def _remove(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass

    def __exit__(self, *exc_info: Any) -> None:
        """Remove the lock file this command created."""
        if self._held:
            self._held = False
            self._remove()


# The manifest.


MANIFEST_LINE = re.compile(r"([0-9a-f]{64})  (.+)")
"""One line of ``manifest.sha256`` (without its newline): the SHA-256, two spaces, the path."""


class StoreManifest:
    """The store's one flat manifest of every file under ``runs/`` and ``designs/``.

    Lines are ``<sha256>  <path relative to the store>``, sorted by path, as the format
    ``shasum -a 256 -c`` reads. The file is written through a temporary file and a rename. Hidden
    names (the temporary files of atomic writes) are not listed. ``runs/`` and ``designs/`` are
    followed when they are links; no link below them is (a linked directory is neither listed nor
    entered, a linked file is listed by its target's bytes). An entry gone while it is listed (its
    ``lstat`` finds nothing) is left out; one present that cannot be inspected, read or (a
    directory) scanned, any other ``OSError`` such as permission denied, a link loop, a link below
    a regular file or a dangling link, is left out and counted, and the count is reported in one
    line after the manifest is written; neither raises. A failure writing the manifest itself
    raises.

    Each storing step (a ``run`` command, a benchmark round, a stored proposed set, a region wave)
    updates the manifest once, when it ends (:meth:`update`): only the lines under the keys it
    wrote (:meth:`touch_run`) and, when asked, under ``designs/`` are recomputed, by the same walk
    as :meth:`write`; every other line is kept as the existing manifest has it.
    """

    def __init__(self, store: Path) -> None:
        """A writer for ``store``'s manifest, with no key touched yet."""
        self.store = Path(store)
        self._lock = threading.Lock()
        self._touched: set[str] = set()

    def touch_run(self, key: str) -> None:
        """Record that this command writes, or may have written, under ``runs/<key>/``; safe to
        call from any thread."""
        with self._lock:
            self._touched.add(key)

    def write(self, report: Callable[[str], None] = print) -> Path:
        """Write ``<store>/manifest.sha256`` from every file under ``runs/`` and ``designs/``;
        return its path. The count of entries that could not be read goes to ``report``."""
        with self._lock:
            return self._list({}, [self.store / RUNS, self.store / DESIGNS], report)

    def update(self, *, designs: bool = False, report: Callable[[str], None] = print) -> Path:
        """Rewrite ``<store>/manifest.sha256`` with the lines under each touched key, and with
        ``designs`` under ``designs/``, recomputed (the lines of files gone are dropped) and every
        other existing line kept; return its path. An absent, unreadable or malformed manifest
        (:meth:`_read`) is rebuilt in full, as :meth:`write` does. The count of entries that could
        not be read goes to ``report``."""
        with self._lock:
            lines = self._read()
            if lines is None:
                return self._list({}, [self.store / RUNS, self.store / DESIGNS], report)
            kept = {}
            for name, digest in lines.items():
                top, _, rest = name.partition("/")
                if top == DESIGNS and designs:
                    continue
                if top == RUNS and rest.partition("/")[0] in self._touched:
                    continue
                kept[name] = digest
            entries = [self.store / RUNS / key for key in sorted(self._touched)]
            if designs:
                entries.append(self.store / DESIGNS)
            return self._list(kept, entries, report)

    def _read(self) -> dict[str, str] | None:
        """The existing manifest's SHA-256 by path, or None when it is absent, unreadable or
        malformed: empty, without a final newline, a line not ``<64 hex digits>  <path>``, a path
        given twice, or a path not relative below ``runs/`` or ``designs/`` with no empty or
        hidden component and no NUL (so not absolute, and with no ``..``)."""
        try:
            text = (self.store / MANIFEST).read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            return None
        if not text.endswith("\n"):
            return None
        lines: dict[str, str] = {}
        for line in text.split("\n")[:-1]:
            match = MANIFEST_LINE.fullmatch(line)
            if match is None or match[2] in lines:
                return None
            parts = match[2].split("/")
            if parts[0] not in (RUNS, DESIGNS) or len(parts) < 2:
                return None
            if any(not part or part.startswith(".") or "\0" in part for part in parts):
                return None
            lines[match[2]] = match[1]
        return lines

    def _list(
        self, lines: dict[str, str], entries: list[Path], report: Callable[[str], None]
    ) -> Path:
        """Add to ``lines`` every listed file at or below ``entries`` (``runs/``, ``designs/``
        or a key's directory), write the manifest, then report the entries that could not be
        read."""
        unreadable = 0
        pending = list(entries)
        while pending:
            path = pending.pop()
            relative = path.relative_to(self.store)
            if any(part.startswith(".") for part in relative.parts):
                continue
            try:
                if path.parent == self.store:  # runs/ or designs/, followed when a link
                    if stat.S_ISDIR(path.stat().st_mode):
                        pending.extend(path.iterdir())
                elif stat.S_ISDIR(path.lstat().st_mode):  # a link below them is never entered
                    pending.extend(path.iterdir())
                elif stat.S_ISREG(path.stat().st_mode):
                    lines[relative.as_posix()] = sha256_bytes(path.read_bytes())
            except OSError:
                if not _gone(path):  # present (a dangling link too) but unreadable
                    unreadable += 1
        text = "".join(f"{lines[name]}  {name}\n" for name in sorted(lines))
        path = self.store / MANIFEST
        _write_atomic(path, text.encode("utf-8"))
        if unreadable:
            report(f"manifest: {unreadable} files could not be read and are not listed")
        return path

    def update_after_error(self, report: Callable[[str], None]) -> None:
        """Update the manifest, with the designs, while another exception propagates, which the
        caller then re-raises: nothing here replaces it. The count line goes to ``report`` and a
        failed update is reported on stderr, each as far as it can be (a report that fails after
        the manifest is written is not a failed update)."""

        def count(line: str) -> None:
            try:
                report(line)
            except Exception:  # best effort: the manifest is written
                pass

        try:
            self.update(designs=True, report=count)
        except Exception as exc:
            try:
                print(
                    f"error: the store's manifest could not be updated "
                    f"({type(exc).__name__}: {exc})",
                    file=sys.stderr,
                )
            except Exception:  # best effort (a closed stderr): the caller's exception stands
                pass


def _gone(path: Path) -> bool:
    """Whether ``path`` no longer exists: its ``lstat`` finds nothing. Any other error means it is
    present."""
    try:
        path.lstat()
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return False
