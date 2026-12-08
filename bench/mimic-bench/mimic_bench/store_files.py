"""Store filesystem primitives: the lock, the manifest, atomic writes and the errors.

The lowest module of the store: it imports no other store module. Every store module reads the clock
as ``store_files._utc_now()``, by attribute, so a test patches it in one place.
"""

from __future__ import annotations

import datetime
import json
import math
import os
import re
import socket
import stat
import sys
import threading
from pathlib import Path
from typing import Any, Callable, Mapping

from mimic_bench.provenance import sha256_bytes

LOCK_NAME = ".lock"
RUNS = "runs"
DESIGNS = "designs"
MANIFEST = "manifest.sha256"
"""The manifest's name: the format ``shasum -a 256 -c`` reads from inside the store."""


class StoreLockedError(ValueError):
    """The store is locked by another command (or by a crashed one, whose lock is stale)."""


class StoreError(RuntimeError):
    """A store command that cannot start or must stop on a failed check or an unusable argument;
    exit status 2."""


class PlannedKeysChanged(StoreError):
    """The run keys would be planned with another executable, inputs or reducer set than asked."""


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


def number(value: float) -> float | None:
    """A float for JSON: None for NaN or an infinity."""
    return float(value) if math.isfinite(value) else None


def _write_json(path: Path, document: Any) -> None:
    """Write a JSON document atomically, indented, NaN refused."""
    write_atomic(path, (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8"))


def _refuse_constant(constant: str) -> Any:
    raise ValueError(f"{constant} is not strict JSON")


def read_json_object(
    path: Path, what: str, error: type[Exception], *, strict: bool = False
) -> tuple[dict[str, Any], bytes]:
    """The JSON object a UTF-8 file holds, and the bytes it was read from: the one reader of a
    JSON document the bench wrote.

    ``what`` names the document after "a" in a refusal (``"region record"``). With ``strict``, a
    bare ``NaN``, ``Infinity`` or ``-Infinity`` is refused, as the writers refuse them.

    Raises:
        error: Naming ``path`` and ``what``, if the file cannot be read, is not UTF-8 JSON (with
            no byte-order mark) or holds a value other than an object.
    """
    path = Path(path)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise error(f"{path}: not a readable {what} (unreadable: {exc.strerror})") from exc
    try:
        constant = _refuse_constant if strict else None
        document = json.loads(data.decode("utf-8"), parse_constant=constant)
    except ValueError as exc:
        raise error(f"{path}: not a readable {what} ({exc})") from exc
    if not isinstance(document, dict):
        raise error(f"{path}: not a readable {what} (not a JSON object)")
    return document, data


def field_at(document: Any, key: str, where: Any, error: type[Exception]) -> Any:
    """The field at the dotted ``key`` (``"spec.sha256"``) of a JSON document.

    Raises:
        error: Naming ``where`` and ``key`` when the field, or an object on its path, is missing.
    """
    value = document
    for part in key.split("."):
        if not isinstance(value, Mapping) or part not in value:
            raise error(f"{where}: {key}: no such field")
        value = value[part]
    return value


def _split_existing(path: Path) -> tuple[Path, list[str]]:
    """The deepest existing ancestor of ``path`` (or itself) and the names below it."""
    names: list[str] = []
    while not path.exists():
        names.insert(0, path.name)
        path = path.parent
    return path, names


def is_or_inside(path: Path, directory: Path) -> bool:
    """Whether ``path`` is ``directory`` or inside it, as directories: the deepest existing
    ancestor of each is compared by filesystem identity (case variants, firmlinks) and, when
    ``directory`` does not exist yet, the names below its ancestor are compared case-insensitively,
    so a spelling that may later be the same directory is refused."""
    anchor, rest = _split_existing(directory.resolve())
    base, tail = _split_existing(path.resolve())
    for candidate in (base, *base.parents):
        if os.path.samefile(candidate, anchor):
            names = [*base.relative_to(candidate).parts, *tail]
            return [n.casefold() for n in names[: len(rest)]] == [n.casefold() for n in rest]
    return False


# The lock.


class StoreLock:
    """``<store>/.lock``, created with ``O_EXCL``; a context manager that removes it on exit,
    interrupted or not.

    The file holds the host, PID and start time. An existing file refuses the lock
    (:class:`StoreLockedError`): it is another command's, or a stale one left by a crash or SIGKILL,
    which only a person may remove, after ending the ``./mimic`` runs the killed command left
    running.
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
                "lock, which the instrument never removes), the ./mimic runs it started may still "
                "be running, each in its own process group: end them, then remove the lock by hand"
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
"""One line of ``manifest.sha256`` without its newline: the SHA-256, two spaces, the path."""


class StoreManifest:
    """The store's one flat manifest of every file under ``runs/`` and ``designs/``.

    Lines are ``<sha256>  <path relative to the store>``, sorted by path, written through a
    temporary file and a rename. Hidden names are not listed. ``runs/`` and ``designs/`` are
    followed when they are links; no link below them is (a linked directory is neither listed nor
    entered, a linked file is listed by its target's bytes).

    The manifest is updated once per storing step, when the step ends, however it ends: once per
    ``run`` command, once per benchmark round, and once for each proposed set or region wave stored
    on its own (so ``confirm``, which stores its set and then runs it, updates it twice).
    :meth:`update` recomputes the lines under the keys the step wrote (:meth:`touch_run`) and, when
    asked, under ``designs/``, and keeps every other line. When ``manifest.sha256`` is absent,
    unreadable or malformed, the update rebuilds it from every file, as :meth:`write` does. The
    manifest is not verified when a command starts: a key's directory edited by hand keeps its old
    lines until a command writes under that key, and removing the file makes the next writing
    command rebuild it in full.

    An entry gone while it is listed is left out. One present that cannot be inspected, read or
    scanned (permission denied, a link loop, a link below a regular file, a dangling link) is left
    out, counted and reported in one line; neither raises. A failure writing the manifest itself
    raises.
    """

    def __init__(self, store: Path) -> None:
        """A writer for ``store``'s manifest, with no key touched yet."""
        self.store = Path(store)
        self._lock = threading.Lock()
        self._touched: set[str] = set()

    def touch_run(self, key: str) -> None:
        """Record that this step writes, or may have written, under ``runs/<key>/``; safe to call
        from any thread."""
        with self._lock:
            self._touched.add(key)

    def write(self, report: Callable[[str], None] = print) -> Path:
        """Write ``<store>/manifest.sha256`` from every file under ``runs/`` and ``designs/``;
        return its path."""
        with self._lock:
            return self._list({}, [self.store / RUNS, self.store / DESIGNS], report)

    def update(self, *, designs: bool = False, report: Callable[[str], None] = print) -> Path:
        """Rewrite the manifest with the lines under each touched key (and, with ``designs``, under
        ``designs/``) recomputed, lines of files gone dropped and every other line kept; return its
        path."""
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
        malformed (empty, no final newline, a bad line, a repeated path, or a path not relative
        below ``runs/`` or ``designs/`` with no empty or hidden component)."""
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
        """Add to ``lines`` every listed file at or below ``entries``, write the manifest, then
        report the entries that could not be read."""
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
        write_atomic(path, text.encode("utf-8"))
        if unreadable:
            report(f"manifest: {unreadable} files could not be read and are not listed")
        return path

    def update_after_error(self, report: Callable[[str], None]) -> None:
        """Update the manifest, with the designs, while another exception propagates; nothing here
        replaces that exception.

        The count line goes to ``report`` and a failed update to stderr, each as far as it can be.
        """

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
