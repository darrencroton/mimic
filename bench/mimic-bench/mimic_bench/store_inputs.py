"""The inputs a store command hashes before and after it runs.

The trees, the executable, the template and the helpers; this module imports only ``store_files``.

``inputs_sha256`` (:func:`inputs_digest`) is the SHA-256 of the canonical JSON of the SHA-256 of
each tree file the runs read, by file name, and of the scale-factor list they read, so a tree file
or scale-factor list replaced between commands changes every key. The tree files are those
:func:`mimic_bench.capture.tree_files` names for the ``tree_type`` the run's ``input`` block
resolves to (``simulation_info.yaml``'s, with the template's over it): for ``lhalo_binary``, files
``first_file`` to ``last_file`` of the box; for ``horizontal_hdf5``, one ``snapshot_NNN.h5`` per
scale factor of the list (not the dataset's ``forests.h5``, which the reader never opens). Every
other tree type is refused (:class:`~mimic_bench.capture.TreeLayoutError`, exit 1) before any
run. It is computed once per command, in :func:`prepare_inputs`.

Hashing every tree file is costly for a large box (the whole-box confirmation hashes 512 files; a
``horizontal_hdf5`` dataset's snapshot files can hold gigabytes), so :func:`prepare_inputs` may
use a cache, ``<store>/inputs-hash-cache.json``: per tree file, by its resolved path, the size,
``st_mtime_ns`` and SHA-256 last hashed. A file whose size and modification time equal the cached
ones takes the cached SHA-256 without being read. The trade-off:
a file replaced by one of the same size and the same modification time (a copy that preserves
times, or a clock set back) is not detected, and keeps its old key. The cache is read and written
only under the store lock, written atomically (a temporary file, then a rename), and ignored and
rebuilt when it is corrupt or unreadable; a write that fails is not fatal (its temporary file is
removed and the hashes just computed are used). It is not in the manifest.

Run-time inputs. Besides what the key hashes, a run reads two kinds of file at run time, which
:func:`run_time_inputs` hashes into a mapping from a role to a SHA-256:

* ``simulation_info``: ``simulations/<simulation.name>/simulation_info.yaml`` (cosmology, box and
  input metadata), hashed as the SHA-256 of the canonical JSON (sorted keys, no spaces) of its
  content read with YAML's base loader, which keeps every scalar as its text (so ``8`` and
  ``0o10`` stay distinct, as Mimic's reader treats them), and with a repeated key refused
  (:class:`StoreError`, naming the key), as the bench's own loader refuses one (a base loader keeps
  the last of two repeated keys, where Mimic reads the first). The two path-valued keys
  ``input.simulation_dir`` and ``input.snapshot_list_file`` are left out of the content: the
  files they name are already hashed (the tree files and the scale-factor list, in
  ``inputs_sha256``), so moving the data names nothing new, and a relocation edit refuses nothing
  (the mid-command check, on the file's bytes, still reports one made while a command runs). An
  edit to a comment or the layout changes nothing.
* ``data:<path relative to the repository>``: every regular file below
  ``models/<model.name>/modules/`` with no path component (below ``modules/``) beginning with
  ``.``, not under a ``_tests`` or ``__pycache__`` directory, and whose suffix is not one of
  :data:`NOT_DATA_SUFFIXES` (``.c``, ``.h``, ``.md``, ``.txt``, ``.py``, ``.yaml``, and an
  editor's or a patch's leftovers: ``.orig``, ``.bak``, ``.rej``, ``.swp``, ``.tmp``) and does not
  end in ``~``, hashed by its bytes: the package's data files (tables a module reads when it
  starts, such as cooling-function tables). Directory links below ``modules/`` are followed (a
  file is named by its path through the link; a loop is not followed again). A link whose target
  is missing is no data file (a recorded role is then reported ``absent``); a directory that
  cannot be listed or a candidate file that cannot be inspected for another reason is a
  :class:`StoreError`. A package with none records only ``simulation_info``.

Everything else a run reads is in the key: the compiled-in sources (the executable's hash), the
run file, the tree files and the scale-factor list. Mimic reads another simulation config when the
run file sets ``simulation.config``; the bench reads only the package's own, so a template that
sets it is refused (:func:`~mimic_bench.runfile.check_calibration_template`). The run-time inputs
are not in the key, so the stored runs keep their keys: each new attempt records them in
``record.json`` under ``run_inputs`` (:data:`RUN_INPUTS`), and a key whose latest attempt records
other ones is refused when any of its attempts passed (a key none of whose attempts passed follows
the status rules) (below; :func:`changed_run_inputs`, the one comparison, which the readers of
a stored run, :func:`mimic_bench.training.training_data`,
:func:`mimic_bench.rescore.incompatibility` and ``confirm`` in :mod:`mimic_bench.confirm`, apply
too). A latest attempt that records none
(every attempt written before they were recorded) is unrecorded: reused as before, never stamped,
since nothing shows its inputs were the current ones. The record's layout version is unchanged: the
field is additive.

Before a command the tree files the runs read are checked (as :func:`mimic_bench.capture.tree_files`
and :func:`~mimic_bench.capture.tree_state` do) and hashed, and the executable, the template,
``simulation_info.yaml`` (its bytes), the model package's data files, the scale-factor list and
Mimic's two helpers are hashed; after each run and after the command they are checked again, and any
change stops the command (exit 2), so an executable swapped mid-command cannot mislabel runs.

The lineage. ``<store>/lineage.json`` (:data:`LINEAGE`) lists the binaries whose runs the store
treats as one executable: ``{"format_version": 1, "members": [...]}``, the first member the origin
(``sha256``, ``role: origin``, ``utc``), each later one a binary admitted by ``adopt`` (``sha256``,
``role: adopted``, ``utc``, ``git_commit``, ``version`` and the ``adoption`` evidence). The origin's
SHA-256 is the store's canonical executable: every run key and record carries it, whichever member
made the run, so a rebuilt binary that ``adopt`` admitted reuses every stored run.
:attr:`StoreInputs.executable_sha256` gives the canonical hash and refuses a binary that is not a
member; :attr:`StoreInputs.binary_sha256` is the binary's own. The file is written only under the
store lock, atomically, by the first writing command of a store without one
(:func:`mimic_bench.store.ensure_lineage`) and by ``adopt``; it is in no manifest and no hash.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import yaml
from mimic_bench.calibration_spec import CalibrationSpec
from mimic_bench.capture import (
    EXECUTABLE,
    PER_FILE_TREE_TYPE,
    tree_files,
    tree_state,
)
from mimic_bench.provenance import sha256_bytes
from mimic_bench.runfile import (
    check_calibration_template,
    parse_template,
)
from mimic_bench.statistics import MimicHelpers, load_mimic_helpers
from mimic_bench.store_files import StoreError, _canonical, write_atomic

INPUTS_HASH_CACHE = "inputs-hash-cache.json"
"""The tree files' hash cache, in the store's top directory (see the module docstring)."""
INPUTS_HASH_CACHE_VERSION = 1
"""The hash cache's layout version; a cache of any other version is ignored."""
HASH_CHUNK_BYTES = 1 << 20
"""Bytes read at a time when a tree file is hashed."""
RUN_INPUTS = "run_inputs"
"""The attempt field holding the run-time inputs it ran under (:func:`run_time_inputs`)."""
SIMULATION_INFO_ROLE = "simulation_info"
"""The run-time input role of the simulation package's ``simulation_info.yaml``."""
DATA_ROLE_PREFIX = "data:"
"""The prefix of a model package data file's role, followed by its path relative to the
repository."""
NOT_DATA_SUFFIXES = frozenset(
    {".c", ".h", ".md", ".txt", ".py", ".yaml", ".orig", ".bak", ".rej", ".swp", ".tmp"}
)
"""The suffixes of the files below a package's ``modules/`` that are not run-time data: sources
(compiled into the executable), documentation and metadata, and the leftovers of an editor or a
patch (a name ending ``~`` is one too)."""
PATH_VALUED_INPUT_KEYS = ("simulation_dir", "snapshot_list_file")
"""The ``input`` keys of ``simulation_info.yaml`` that hold a path and are left out of the
``simulation_info`` hash (see the module docstring)."""
NOT_DATA_DIRECTORIES = frozenset({"_tests", "__pycache__"})
"""The directories below a package's ``modules/`` whose files are not run-time data."""
LINEAGE = "lineage.json"
"""The store's lineage of binaries, in its top directory (see the module docstring)."""
LINEAGE_FORMAT_VERSION = 1
"""The lineage file's layout version; any other is refused."""
ORIGIN = "origin"
ADOPTED = "adopted"
"""A lineage member's ``role``: the first member is the ``origin``, every later one ``adopted``."""
RUN_INPUTS_CHANGED = "run-time inputs changed"
"""The reason a key whose latest attempt recorded other run-time inputs, and of which any attempt
passed, is a failed key (a key none of whose attempts passed follows the status rules)."""


# The lineage of binaries.


@dataclass(frozen=True)
class Lineage:
    """A store's lineage (:func:`read_lineage`).

    Attributes:
        members: Each member as the file holds it, the origin first.
    """

    members: tuple[Mapping[str, Any], ...]

    @property
    def origin(self) -> str:
        """The origin's SHA-256: the store's canonical executable."""
        return self.members[0]["sha256"]

    def __contains__(self, sha256: object) -> bool:
        """Whether a binary's SHA-256 is a member's."""
        return any(member["sha256"] == sha256 for member in self.members)


def read_lineage(store: Path) -> Lineage | None:
    """The store's lineage, or None when ``lineage.json`` is absent. Reads only.

    Raises:
        StoreError: Naming the file and the field, if it cannot be read or is not a JSON object,
            its ``format_version`` is not 1, ``members`` is not a non-empty list of objects, the
            first member's ``role`` is not ``origin`` or a later one's not ``adopted``, or a
            ``sha256`` is not 64 lowercase hexadecimal digits or repeats an earlier member's.
    """
    path = Path(store) / LINEAGE
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise StoreError(f"{path}: cannot read the store's lineage ({exc})") from exc

    def refuse(field: str, why: str) -> StoreError:
        return StoreError(f"{path}: the store's lineage is refused: {field} {why}")

    if not isinstance(document, dict):
        raise refuse("the document", "is not a JSON object")
    version = document.get("format_version")
    if type(version) is not int or version != LINEAGE_FORMAT_VERSION:
        raise refuse("format_version", f"is {version!r}, not {LINEAGE_FORMAT_VERSION}")
    members = document.get("members")
    if not isinstance(members, list) or not members:
        raise refuse("members", "is not a non-empty list")
    seen: set[str] = set()
    for number, member in enumerate(members):
        where = f"members[{number}]"
        if not isinstance(member, dict):
            raise refuse(where, "is not a JSON object")
        role = ORIGIN if number == 0 else ADOPTED
        if member.get("role") != role:
            raise refuse(f"{where}.role", f"is {member.get('role')!r}, not {role!r}")
        sha256 = member.get("sha256")
        if not isinstance(sha256, str) or re.fullmatch(r"[0-9a-f]{64}", sha256) is None:
            raise refuse(f"{where}.sha256", "is not 64 lowercase hexadecimal digits")
        if sha256 in seen:
            raise refuse(f"{where}.sha256", "repeats an earlier member's")
        seen.add(sha256)
    return Lineage(tuple(members))


def lineage_bytes(lineage: Lineage) -> bytes:
    """The bytes ``lineage.json`` holds for a lineage (indented JSON, NaN refused), so a caller
    can serialize it before the one atomic write.

    Raises:
        ValueError: If a member holds a value JSON cannot write.
    """
    document = {
        "format_version": LINEAGE_FORMAT_VERSION,
        "members": [dict(member) for member in lineage.members],
    }
    return (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8")


def write_lineage(store: Path, lineage: Lineage) -> None:
    """Write ``<store>/lineage.json`` atomically; the caller holds the store lock."""
    write_atomic(Path(store) / LINEAGE, lineage_bytes(lineage))


# Inputs checked before and after a command.


@dataclass(frozen=True)
class StoreInputs:
    """What a command checks before its first run and re-checks after each run and at the end.

    Attributes:
        mimic_root: The Mimic checkout (the spec's ``repo_root``), absolute.
        template: The run-file template as read with ``BaseLoader``.
        helpers: Mimic's reader and unit conversion.
        files: Per role (``executable``, ``template``, ``simulation_info``, ``scale_factors``,
            ``helper:<name>``), the path read and its SHA-256.
        tree_directory: The directory the runs read their tree files from.
        trees: The tree directory and files as :func:`mimic_bench.capture.tree_state` found them.
        tree_sha256: Each tree file's SHA-256, by file name.
        inputs_sha256: :func:`inputs_digest` of the tree files and the scale-factor list.
        run_inputs: The run-time inputs (:func:`run_time_inputs`), as each new attempt records
            them; each data file is also in ``files``, as ``data:<path>``.
        lineage: The store's lineage (:func:`read_lineage`), or None when it has none.
    """

    mimic_root: Path
    template: dict
    helpers: MimicHelpers
    files: Mapping[str, Mapping[str, str]]
    tree_directory: Path
    trees: Mapping[str, Any]
    tree_sha256: Mapping[str, str]
    inputs_sha256: str
    run_inputs: Mapping[str, str]
    lineage: Lineage | None = None

    @property
    def binary_sha256(self) -> str:
        """The binary's own SHA-256, as hashed before the first run (and re-hashed by
        :func:`changed_store_inputs`)."""
        return self.files["executable"]["sha256"]

    @property
    def executable_sha256(self) -> str:
        """The store's canonical executable SHA-256, which run keys and records carry: the
        binary's own when the store has no lineage, the origin's when the binary is a member.

        Raises:
            StoreError: If the store has a lineage and the binary is not a member, naming the
                binary's and the origin's first 12 digits and ``adopt``.
        """
        binary = self.binary_sha256
        if self.lineage is None:
            return binary
        if binary in self.lineage:
            return self.lineage.origin
        raise StoreError(
            f"{self.files['executable']['path']}: the executable {binary[:12]} is not in the "
            f"store's lineage (origin {self.lineage.origin[:12]}), so its runs would not be the "
            "stored runs' executable: run `adopt`, or use a new store"
        )


def _read(path: Path, what: str) -> bytes:
    """A file's bytes, or :class:`StoreError` naming it."""
    try:
        return Path(path).read_bytes()
    except OSError as exc:
        raise StoreError(f"{path}: cannot read {what} ({exc.strerror})") from exc


def inputs_digest(tree_sha256: Mapping[str, str], scale_factors_sha256: str) -> str:
    """``inputs_sha256``: the SHA-256 of the canonical JSON ``{"scale_factors": <SHA-256 of the
    scale-factor list>, "tree_files": {<file name>: <its SHA-256>, ...}}``."""
    document = {"scale_factors": scale_factors_sha256, "tree_files": dict(tree_sha256)}
    return sha256_bytes(_canonical(document).encode("utf-8"))


def _sha256_file(path: Path) -> str:
    """A file's SHA-256, read in :data:`HASH_CHUNK_BYTES` chunks."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(HASH_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def _read_hash_cache(path: Path) -> dict[str, dict[str, Any]]:
    """The hash cache's entries by resolved path; empty when the file is absent, unreadable,
    corrupt or of another version. A malformed entry is dropped, never trusted."""
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(document, dict) or document.get("version") != INPUTS_HASH_CACHE_VERSION:
        return {}
    entries = document.get("files")
    if not isinstance(entries, dict):
        return {}

    def valid(entry: Any) -> bool:
        return (
            isinstance(entry, dict)
            and all(
                isinstance(entry.get(name), int) and not isinstance(entry.get(name), bool)
                for name in ("size", "mtime_ns")
            )
            and isinstance(entry.get("sha256"), str)
            and re.fullmatch(r"[0-9a-f]{64}", entry["sha256"]) is not None
        )

    return {name: entry for name, entry in entries.items() if valid(entry)}


def _hash_tree_files(
    directory: Path, trees: Mapping[str, Any], cache_path: Path | None
) -> dict[str, str]:
    """Each tree file's SHA-256, by file name, through the hash cache when one is given.

    A file is hashed only when the cache has no entry with its resolved path, size and
    ``st_mtime_ns``; the cache is rewritten (:func:`_write_hash_cache`) when an entry was added or
    changed. A cache that cannot be written does not stop the command: the hashes just computed
    are returned all the same, and the next command hashes those files again.

    Raises:
        StoreError: If a tree file cannot be read, or its size or modification time differs
            from what :func:`mimic_bench.capture.tree_state` found (it changed as the command
            started).
    """
    cache = _read_hash_cache(cache_path) if cache_path is not None else {}
    changed = False
    hashes: dict[str, str] = {}
    for name, found in trees["files"].items():
        path = (directory / name).resolve()
        entry = cache.get(str(path))
        if entry is not None and [entry["size"], entry["mtime_ns"]] == found:
            hashes[name] = entry["sha256"]
            continue
        try:
            digest = _sha256_file(path)
            status = path.stat()
        except OSError as exc:
            raise StoreError(f"{path}: cannot read the tree file ({exc.strerror})") from exc
        if [status.st_size, status.st_mtime_ns] != found:
            raise StoreError(f"{path}: the tree file changed while the command started")
        hashes[name] = digest
        cache[str(path)] = {"size": found[0], "mtime_ns": found[1], "sha256": digest}
        changed = True
    if cache_path is not None and changed:
        _write_hash_cache(
            cache_path, {"version": INPUTS_HASH_CACHE_VERSION, "files": dict(sorted(cache.items()))}
        )
    return hashes


def _write_hash_cache(path: Path, document: Mapping[str, Any]) -> bool:
    """Write the hash cache atomically (a hidden temporary file, then a rename); return whether
    it was written. An ``OSError`` (an unwritable store, or a directory where the cache should
    be) is not fatal: the temporary file is removed and False returned, since the cache only
    saves rereading tree files."""
    temporary = path.parent / f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        temporary.write_text(json.dumps(document, indent=2, allow_nan=False) + "\n")
        os.replace(temporary, path)
    except OSError:
        try:
            temporary.unlink()
        except OSError:  # never created, or already gone
            pass
        return False
    return True


class _RepeatedKeyError(yaml.YAMLError):
    """A repeated key in one mapping of ``simulation_info.yaml``; the message names it."""


class _UniqueKeyBaseLoader(yaml.BaseLoader):
    """YAML's base loader (every scalar kept as its text) that refuses a repeated key."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict:
        """Build a mapping, raising :class:`_RepeatedKeyError` when a scalar key repeats."""
        seen = set()
        for key_node, _ in node.value:
            if isinstance(key_node, yaml.ScalarNode):
                if key_node.value in seen:
                    raise _RepeatedKeyError(
                        f"key {key_node.value!r} is repeated in one mapping (line "
                        f"{key_node.start_mark.line + 1})"
                    )
                seen.add(key_node.value)
        return super().construct_mapping(node, deep)


def _simulation_info_path(mimic_root: Path, simulation: str) -> Path:
    """``simulations/<simulation>/simulation_info.yaml`` under the Mimic root."""
    return Path(mimic_root) / "simulations" / simulation / "simulation_info.yaml"


def _parse_simulation_info(data: bytes, path: Path) -> dict:
    """``simulation_info.yaml``'s content, read with :class:`_UniqueKeyBaseLoader`.

    Raises:
        StoreError: Naming the file, if it is not UTF-8 YAML whose top level is a mapping, or a
            key repeats in one mapping (naming the key).
    """
    try:
        document = yaml.load(data.decode("utf-8"), Loader=_UniqueKeyBaseLoader)
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        raise StoreError(f"{path}: cannot read the simulation's metadata ({exc})") from exc
    if not isinstance(document, dict):
        raise StoreError(f"{path}: cannot read the simulation's metadata (not a mapping)")
    return document


def _is_dangling_link(path: Path) -> bool:
    """Whether ``path`` is itself found, without following it, as a symbolic link: called once
    following it reported the target missing, so its target is confirmed missing."""
    try:
        return stat.S_ISLNK(os.lstat(path).st_mode)
    except OSError:
        return False


def _model_data_files(mimic_root: Path, model: str) -> dict[str, Path]:
    """The model package's data files below ``models/<model>/modules/`` (see the module
    docstring), by role ``data:<path relative to the Mimic root>``, sorted; empty when the package
    has no ``modules/`` directory.

    Directory links are followed, as Mimic follows them when it opens a file through one, and a
    file is named by its path through the link; a link back to a directory already on the path
    being walked (a loop) is not followed again. A link whose target is confirmed missing (the
    link itself is found, its target is not) is no data file, so a role recorded for it compares
    as absent.

    Raises:
        StoreError: Naming the path, if a directory below ``modules/`` cannot be listed, or a
            candidate file in it cannot be inspected for any other reason (an unsearchable
            directory, a link loop).
    """
    root = Path(mimic_root)
    modules = root / "models" / model / "modules"
    found: dict[str, Path] = {}
    if not modules.is_dir():
        return found

    def refuse(error: OSError) -> None:
        raise StoreError(
            f"{error.filename}: cannot list a directory of the model package's modules "
            f"({error.strerror or error})"
        ) from error

    ancestors = {str(modules): (os.path.realpath(modules),)}
    for directory, subdirectories, names in os.walk(modules, onerror=refuse, followlinks=True):
        chain = ancestors[directory]
        kept = []
        for name in sorted(subdirectories):
            if name.startswith(".") or name in NOT_DATA_DIRECTORIES:
                continue
            real = os.path.realpath(os.path.join(directory, name))
            if real in chain:  # a link back to a directory on this path: a loop
                continue
            ancestors[os.path.join(directory, name)] = (*chain, real)
            kept.append(name)
        subdirectories[:] = kept
        for name in names:
            path = Path(directory) / name
            if name.startswith(".") or name.endswith("~") or path.suffix in NOT_DATA_SUFFIXES:
                continue
            try:
                regular = stat.S_ISREG(os.stat(path).st_mode)
            except FileNotFoundError as error:
                if _is_dangling_link(path):  # its target was removed: no data file
                    continue
                raise StoreError(
                    f"{path}: cannot inspect a file of the model package's modules "
                    f"({error.strerror or error})"
                ) from error
            except OSError as error:  # an unsearchable directory, a link loop
                raise StoreError(
                    f"{path}: cannot inspect a file of the model package's modules "
                    f"({error.strerror or error})"
                ) from error
            if regular:
                found[f"{DATA_ROLE_PREFIX}{path.relative_to(root).as_posix()}"] = path
    return dict(sorted(found.items()))


def _run_time_digests(
    mimic_root: Path, model: str, info_document: Mapping[str, Any]
) -> tuple[dict[str, str], dict[str, Path]]:
    """The run-time inputs from ``simulation_info.yaml``'s parsed content and the package's data
    files, read here: the mapping :func:`run_time_inputs` returns, and each data file's path.

    Raises:
        StoreError: If a data file cannot be read.
    """
    info = dict(info_document)
    if isinstance(info.get("input"), Mapping):
        info["input"] = {
            key: value for key, value in info["input"].items() if key not in PATH_VALUED_INPUT_KEYS
        }
    digests = {SIMULATION_INFO_ROLE: sha256_bytes(_canonical(info).encode("utf-8"))}
    paths = _model_data_files(mimic_root, model)
    for role, path in paths.items():
        digests[role] = sha256_bytes(_read(path, "a model data file"))
    return dict(sorted(digests.items())), paths


def run_time_inputs(spec: CalibrationSpec) -> dict[str, str]:
    """The run-time inputs of a spec's runs (see the module docstring): per role,
    ``simulation_info`` and ``data:<path relative to the repository>`` for each data file of the
    model package, its SHA-256, sorted by role. Reads only those files (no executable, no tree
    files), so any reader of a stored run can call it.

    Raises:
        StoreError: If ``simulation_info.yaml`` cannot be read or parsed, a key repeats in one of
            its mappings (naming the key), or a data file cannot be read.
    """
    mimic_root = Path(spec.repo_root).resolve()
    info_path = _simulation_info_path(mimic_root, spec.simulation)
    document = _parse_simulation_info(_read(info_path, "the simulation's metadata"), info_path)
    return _run_time_digests(mimic_root, spec.model, document)[0]


def _run_inputs_refusal(changes: Sequence[tuple[str, Any, str | None]]) -> str:
    """The reason a key whose stored run records other run-time inputs (``changes``, from
    :func:`changed_run_inputs`) is refused by the ``run`` command."""
    return (
        f"{RUN_INPUTS_CHANGED}: {describe_run_inputs(changes)}; the stored run was made "
        "under other run-time inputs, so it is neither reused nor re-run: restore the "
        "file, or use a new store (a different `store` in the spec)"
    )


def changed_run_inputs(
    record: Mapping[str, Any] | None,
    current: Mapping[str, str] | Callable[[], Mapping[str, str]],
) -> list[tuple[str, Any, str | None]]:
    """The run-time inputs in which a stored run's latest attempt differs from ``current``: each
    role, sorted, with its recorded and current SHA-256 (None where one side has no such role).
    The one comparison of run-time inputs: the ``run`` command, training, rescoring and
    ``confirm`` all use it.

    Empty when the latest attempt records no ``run_inputs`` (an unrecorded run, reused as before),
    when there is no record, or when its attempts cannot be read (:func:`attempts_problem`; the
    callers that act on a record report that first). A recorded ``run_inputs`` that is not a
    mapping differs in every current role. ``current`` may be a callable, called only when the
    latest attempt records ``run_inputs``, so an unrecorded store costs no hashing.
    """
    if not record or attempts_problem(record) is not None:
        return []
    attempt = record["attempts"][-1]
    if RUN_INPUTS not in attempt:
        return []
    return compare_run_inputs(attempt[RUN_INPUTS], current() if callable(current) else current)


def compare_run_inputs(
    recorded: Any, current: Mapping[str, str]
) -> list[tuple[str, Any, str | None]]:
    """The roles in which two run-time input mappings differ, sorted, each with its recorded and
    current SHA-256 (None where one side has no such role); a ``recorded`` that is not a mapping
    differs in every current role. The comparison :func:`changed_run_inputs` makes of a stored
    run, for a caller that holds two mappings (``confirm``'s two runs)."""
    recorded = recorded if isinstance(recorded, Mapping) else {}
    return [
        (role, recorded.get(role), current.get(role))
        for role in sorted(set(recorded) | set(current))
        if recorded.get(role) != current.get(role)
    ]


def describe_run_inputs(changes: Sequence[tuple[str, Any, str | None]]) -> str:
    """:func:`changed_run_inputs`'s answer for a message: each role with its recorded and current
    SHA-256 shortened to 12 digits (``absent`` where it has none)."""

    def short(value: Any) -> str:
        return "absent" if value is None else str(value)[:12]

    return "; ".join(
        f"{role} recorded {short(recorded)}, now {short(now)}" for role, recorded, now in changes
    )


def _tree_files_read(merged_input: Mapping[str, Any], spec: CalibrationSpec) -> str:
    """What the runs' tree files are, for a message: the tree type, with the box's file range
    only for ``lhalo_binary`` (the one type whose files are a range)."""
    tree_type = str(merged_input.get("tree_type"))
    if tree_type.lower() == PER_FILE_TREE_TYPE:
        return f"{tree_type} files {spec.box.first_file}-{spec.box.last_file}"
    return tree_type


def prepare_inputs(spec: CalibrationSpec, hash_cache: Path | None = None) -> StoreInputs:
    """Read, hash and check every Mimic input of a command, before any run.

    Every tree file the runs read (:func:`mimic_bench.capture.tree_files`) and the scale-factor list
    are hashed into ``inputs_sha256`` (:func:`inputs_digest`), and the run-time inputs into
    ``run_inputs`` (as :func:`run_time_inputs` hashes them, ``simulation_info.yaml`` read once for
    both); each data file also joins ``files``, so the mid-command check covers it. With
    ``hash_cache`` (the store's :data:`INPUTS_HASH_CACHE`, which the caller passes only while it
    holds the store lock), a tree file whose resolved path, size and modification time the cache
    holds is not read again, and the cache is rewritten atomically when a file had to be hashed; it
    is the only file this writes, and a failure to write it is not fatal (the computed hashes are
    used). Without it, nothing is written and every tree file is read. The store's lineage is read
    (:func:`read_lineage`), never written.

    Args:
        spec: The loaded calibration spec.
        hash_cache: The hash cache's path, or None to hash every tree file and write nothing.

    Raises:
        StoreError: If the executable is missing, a file cannot be read, the store's lineage is
            refused, ``simulation_info.yaml`` cannot be parsed or repeats a key, the simulation's
            ``input`` block is unreadable or names no scale-factor list, a tree file the runs read
            is absent, or a tree file changed while it was hashed.
        RunFileError: If the template cannot carry the spec's runs.
        TreeLayoutError: If the run's ``tree_type`` is one whose tree files the bench cannot name
            (:func:`mimic_bench.capture.tree_files`).
        CaptureError: If an ``input`` key the tree files are named from is missing or unusable.
        StatisticError: If Mimic's helpers cannot be imported.
    """
    mimic_root = Path(spec.repo_root).resolve()
    executable = mimic_root / EXECUTABLE
    if not (executable.is_file() and os.access(executable, os.X_OK)):
        raise StoreError(f"{executable}: no Mimic executable (build Mimic first)")
    template_bytes = _read(spec.template, "the run-file template")
    template = parse_template(template_bytes, spec.template)
    check_calibration_template(template, spec)
    info_path = _simulation_info_path(mimic_root, spec.simulation)
    info_bytes = _read(info_path, "the simulation's metadata")
    info_document = _parse_simulation_info(info_bytes, info_path)
    try:
        info_input = info_document["input"]
        if not isinstance(info_input, dict):
            raise TypeError("input is not a mapping")
    except (KeyError, TypeError) as exc:
        raise StoreError(f"{info_path}: cannot read the simulation's input block ({exc})") from exc
    run_input = dict(template.get("input") or {})
    run_input.update(first_file=str(spec.box.first_file), last_file=str(spec.box.last_file))
    merged_input = {**info_input, **run_input}
    tree_directory, names = tree_files(mimic_root, merged_input)
    trees = tree_state(tree_directory, names)
    missing = [name for name, found in trees["files"].items() if found is None]
    if missing:
        raise StoreError(
            f"{tree_directory / missing[0]}: {len(missing)} of the {len(names)} tree files the "
            f"runs read ({_tree_files_read(merged_input, spec)}) are absent"
        )
    a_list = merged_input.get("snapshot_list_file")
    if not isinstance(a_list, str) or not a_list.strip():
        raise StoreError(f"{info_path}: input.snapshot_list_file names no scale-factor list")
    a_list_path = mimic_root / a_list
    a_list_bytes = _read(a_list_path, "the scale-factor list")
    tree_sha256 = _hash_tree_files(tree_directory, trees, hash_cache)
    helpers = load_mimic_helpers(mimic_root)
    files = {
        "executable": {
            "path": str(executable),
            "sha256": sha256_bytes(_read(executable, "the executable")),
        },
        "template": {
            "path": str(Path(spec.template).resolve()),
            "sha256": sha256_bytes(template_bytes),
        },
        "simulation_info": {"path": str(info_path), "sha256": sha256_bytes(info_bytes)},
        "scale_factors": {"path": str(a_list_path), "sha256": sha256_bytes(a_list_bytes)},
    }
    for name, path in helpers.paths.items():
        files[f"helper:{name}"] = {"path": str(path), "sha256": helpers.sha256[name]}
    run_inputs, data_files = _run_time_digests(mimic_root, spec.model, info_document)
    for role, path in data_files.items():
        files[role] = {"path": str(path), "sha256": run_inputs[role]}
    inputs_sha256 = inputs_digest(tree_sha256, files["scale_factors"]["sha256"])
    return StoreInputs(
        mimic_root,
        template,
        helpers,
        files,
        tree_directory,
        trees,
        tree_sha256,
        inputs_sha256,
        run_inputs,
        read_lineage(spec.store),
    )


def changed_store_inputs(inputs: StoreInputs) -> list[str]:
    """The inputs that differ from what :func:`prepare_inputs` found: each hashed file whose
    SHA-256 differs or that cannot be read (the executable at the launched path, through a
    symlink), and the tree directory or each tree file whose resolved directory, size or
    modification time differs (:func:`mimic_bench.capture.tree_state`)."""
    changed = []
    for recorded in inputs.files.values():
        path = Path(recorded["path"])
        try:
            same = sha256_bytes(path.read_bytes()) == recorded["sha256"]
        except OSError:
            same = False
        if not same:
            changed.append(str(path))
    now = tree_state(inputs.tree_directory, list(inputs.trees["files"]))
    if now["directory"] != inputs.trees["directory"]:
        changed.append(str(inputs.tree_directory))
    changed.extend(
        str(inputs.tree_directory / name)
        for name, found in inputs.trees["files"].items()
        if now["files"][name] != found
    )
    return changed


def attempts_problem(record: Mapping[str, Any]) -> str | None:
    """Why a readable record's ``attempts`` cannot be read, or None when they can: missing, not
    a list, empty, or holding an entry that is not a mapping, has no string ``status`` or has
    ``failures`` that are not a list of strings (the fields every reader of an attempt reads).
    Every attempt is checked, not only the latest: the run executor reads them all."""
    if "attempts" not in record:
        return "it has no attempts"
    attempts = record["attempts"]
    if not isinstance(attempts, list):
        return f"its attempts are a {type(attempts).__name__}, not a list"
    if not attempts:
        return "its attempts are empty"
    for number, attempt in enumerate(attempts):
        if not isinstance(attempt, Mapping):
            return f"attempt {number} is a {type(attempt).__name__}, not a mapping"
        if not isinstance(attempt.get("status"), str):
            return f"attempt {number} has no status"
        failures = attempt.get("failures")
        if failures is not None and (
            not isinstance(failures, list) or not all(isinstance(f, str) for f in failures)
        ):
            return f"attempt {number}'s failures are not a list of strings"
    return None
