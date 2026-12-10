#!/usr/bin/env python3
"""
Parity-gate helpers: the pure functions of tests/framework/parity_gate.py every
cross-format gate uses to prove its two runs share one input, the inventory
proof from a conversion manifest, the use of a named horizontal or vertical
dataset by every stage, the scratch-tree removal the gates share, and the
identity-gate services: the output comparison on synthetic runs, the runtime-edit
and worktree refusals on a throwaway git repository created under TMPDIR (which
must lie outside this repository), the build-mode marker check, the worktree-root
lock and the output repointing; and the cross-format gate's wrappers around the comparator (its
summary-line pattern, the snapshot coverage and recorded-scheme checks, the recorded galaxy counts
and a whole leg on synthetic runs with the comparator stubbed).
Needs no dataset or build. Run with: python3 tests/integration/test_parity_gate_helpers.py
"""

import contextlib
import hashlib
import io
import json
import shutil
import sys
import tempfile
from dataclasses import replace
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import h5py
import numpy
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from framework import (  # noqa: E402
    GALAXY_DTYPE,
    GALAXY_ROWS,
    git_output,
    isolated_git,
    load_module_from_path,
    refusal_message,
    run_test_suite,
)
from framework.fs import remove_tree  # noqa: E402
from framework.parity_gate import (  # noqa: E402
    COMPARATOR_PASS_RE,
    REPO_ROOT,
    SCHEMA_PROVENANCE_LABEL,
    VERTICAL_DATASET_KEYS,
    GatePackage,
    OutputRun,
    ParityGate,
    RunOutput,
    assert_build_flags,
    assert_horizontal_run_file_diff,
    assert_manifest_inventory,
    assert_own_worktree,
    assert_snapshot_coverage,
    comparator,
    compare_outputs,
    dataset_variant,
    dynamic_variant,
    fixed_variant,
    flatten_keys,
    functional_lines,
    head_worktree,
    package_path,
    point_output_at,
    range_override_variant,
    runtime_tree_differences,
    vertical_dataset_variant,
    worktree_root_lock,
)

VERTICAL = """# vertical run file
simulation:
  name: vert
input:
  first_file: 0
  last_file: 3
SubSteps: 1
output:
  output_directory: output/run-vert
"""
HORIZONTAL = VERTICAL.replace("name: vert", "name: horiz  # package").replace("-vert", "-horiz")


def _write(directory: Path, name: str, text: str) -> Path:
    path = directory / name
    path.write_text(text)
    return path


def _refuses(call) -> bool:
    """True when ``call`` raises AssertionError (the helpers' refusal contract)."""
    try:
        call()
    except AssertionError:
        return True
    return False


def test_dynamic_variant_adds_one_line_and_never_a_second_scheme():
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        base = _write(scratch, "base.yaml", VERTICAL)
        added = dynamic_variant(base, scratch).read_text().splitlines()
        assert len(added) == len(VERTICAL.splitlines()) + 1, "expected exactly one added line"
        assert "TimestepScheme: dynamic" in added, "the added line is not the dynamic scheme"
        carrying = _write(scratch, "carrying.yaml", VERTICAL + "TimestepScheme: fixed\n")
        lines = dynamic_variant(carrying, scratch).read_text().splitlines()
        schemes = [line for line in lines if line.startswith("TimestepScheme:")]
        assert schemes == ["TimestepScheme: dynamic"], f"a declaring file ran {schemes}"


#: Run files that declare their scheme as the ``sage26`` run files do: the scheme line between
#: ``SubSteps`` and the dynamic bounds, which must survive either leg's variant unchanged.
DECLARING_DYNAMIC = VERTICAL.replace(
    "SubSteps: 1\n",
    "SubSteps: 10\nTimestepScheme: dynamic\nMinDynamicSubsteps: 10\nMaxDynamicSubsteps: 30\n",
)
DECLARING_FIXED = DECLARING_DYNAMIC.replace("TimestepScheme: dynamic", "TimestepScheme: fixed")


def _top_level_scheme(path: Path):
    """The parsed top-level ``TimestepScheme`` of a run file, or None when it carries none."""
    return yaml.safe_load(path.read_text()).get("TimestepScheme")


def test_fixed_variant_returns_a_file_declaring_no_scheme_as_it_is():
    """The fixed leg of a file declaring no scheme runs the given path, writing nothing."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        base, scratch = _write(root, "base.yaml", VERTICAL), root / "scratch"
        scratch.mkdir()
        assert fixed_variant(base, scratch) == base, "the fixed leg did not run the given path"
        assert base.read_text() == VERTICAL, "the given file changed"
        assert not any(scratch.iterdir()), f"wrote {sorted(scratch.iterdir())}"


def test_a_file_declaring_dynamic_runs_as_it_is_dynamic_and_set_to_fixed_otherwise():
    """For a file declaring dynamic, the dynamic leg runs the given path; the fixed leg a copy
    whose one scheme line reads fixed, every other line (the dynamic bounds included) unchanged."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        base, scratch = _write(root, "base.yaml", DECLARING_DYNAMIC), root / "scratch"
        scratch.mkdir()
        assert dynamic_variant(base, scratch) == base, "the dynamic leg did not run the given path"
        assert not any(scratch.iterdir()), f"the dynamic leg wrote {sorted(scratch.iterdir())}"
        variant = fixed_variant(base, scratch)
        assert variant == scratch / "base_fixed.yaml", variant
        assert variant.read_text() == DECLARING_FIXED, variant.read_text()
        assert _top_level_scheme(variant) == "fixed", _top_level_scheme(variant)
        written = variant.read_text().splitlines()
        assert "MinDynamicSubsteps: 10" in written and "MaxDynamicSubsteps: 30" in written
        mixed = _write(root, "mixed.yaml", DECLARING_DYNAMIC.replace("dynamic", "Dynamic"))
        assert dynamic_variant(mixed, scratch) == mixed, "case-insensitive 'Dynamic' not dynamic"


def test_a_file_declaring_fixed_runs_as_it_is_fixed_and_set_to_dynamic_otherwise():
    """For a file declaring fixed, the fixed leg runs the given path; the dynamic leg a copy whose
    one scheme line reads dynamic, with no line added and the dynamic bounds unchanged."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        base, scratch = _write(root, "base.yaml", DECLARING_FIXED), root / "scratch"
        scratch.mkdir()
        assert fixed_variant(base, scratch) == base, "the fixed leg did not run the given path"
        assert not any(scratch.iterdir()), f"the fixed leg wrote {sorted(scratch.iterdir())}"
        variant = dynamic_variant(base, scratch)
        assert variant == scratch / "base_dynamic.yaml", variant
        assert variant.read_text() == DECLARING_DYNAMIC, variant.read_text()
        assert _top_level_scheme(variant) == "dynamic", _top_level_scheme(variant)
        written = variant.read_text().splitlines()
        assert "MinDynamicSubsteps: 10" in written and "MaxDynamicSubsteps: 30" in written
        mixed = _write(root, "mixed.yaml", DECLARING_FIXED.replace("fixed", "FIXED"))
        assert fixed_variant(mixed, scratch) == mixed, "case-insensitive 'FIXED' not fixed"


def _assert_both_refuse(texts: tuple[str, ...], reason: str) -> None:
    """``fixed_variant`` and ``dynamic_variant`` each refuse every text, naming the file
    and ``reason``, and write no variant."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        scratch = root / "scratch"
        scratch.mkdir()
        for number, text in enumerate(texts):
            run_file = _write(root, f"refused{number}.yaml", text)
            for function in (fixed_variant, dynamic_variant):
                message = refusal_message(partial(function, run_file, scratch))
                assert str(run_file) in message and reason in message, (function, message)
        assert not any(scratch.iterdir()), f"a refused file wrote {sorted(scratch.iterdir())}"


def test_both_variants_refuse_an_unknown_scheme():
    _assert_both_refuse((VERTICAL + "TimestepScheme: adaptive\n",), "neither 'fixed' nor")


def test_both_variants_refuse_a_doubled_scheme_line():
    doubled = DECLARING_DYNAMIC.replace(
        "TimestepScheme: dynamic\n", "TimestepScheme: dynamic\nTimestepScheme: dynamic\n"
    )
    _assert_both_refuse((doubled,), "2 lines start 'TimestepScheme:'")


def test_both_variants_refuse_a_parsed_key_with_no_plain_line():
    quoted = VERTICAL + '"TimestepScheme": dynamic\n'
    flow = "{TimestepScheme: dynamic, SubSteps: 10, output: {output_directory: output/run}}\n"
    _assert_both_refuse((quoted, flow), "(a quoted key or a flow mapping)")


def test_both_variants_refuse_a_plain_line_with_no_top_level_key():
    nested = VERTICAL + "  TimestepScheme: dynamic\n"
    _assert_both_refuse((nested,), "(an indented or nested key)")


#: The reference-identity gate, loaded from its path for the wiring case.
REFERENCE_GATE_PATH = REPO_ROOT / "tests" / "manual" / "test_reference_identity.py"


def test_reference_identity_legs_take_their_run_files_through_the_two_variants():
    """The reference-identity gate's ``run_file_for`` gives the fixed leg a file parsing as
    fixed (or carrying no scheme) and the dynamic leg one parsing as dynamic, for a file declaring
    ``dynamic`` and for one declaring no scheme."""
    gate_module = load_module_from_path(REFERENCE_GATE_PATH, "reference_identity_helpers_gate")
    cases = (
        (
            DECLARING_DYNAMIC,
            {"fixed": "fixed-variant/identity_fixed.yaml", "dynamic": "fixed/identity.yaml"},
            {"fixed": "fixed", "dynamic": "dynamic"},
        ),
        (
            VERTICAL,
            {"fixed": "fixed/identity.yaml", "dynamic": "dynamic/identity_dynamic.yaml"},
            {"fixed": None, "dynamic": "dynamic"},
        ),
    )
    for text, paths, schemes in cases:
        with tempfile.TemporaryDirectory() as tmp:
            gate = gate_module.ReferenceIdentity(("halos-only",), None)
            gate.root = Path(tmp)
            for scheme in ("fixed", "dynamic"):
                leg = gate_module.Leg("halos-only", "vertical", "mini-millennium", scheme)
                gate.run_texts = {leg.run_file: text}
                ran = gate.run_file_for(leg)
                assert ran == gate.root / "run-files" / leg.name / paths[scheme], ran
                assert _top_level_scheme(ran) == schemes[scheme], (scheme, ran.read_text())


def test_parity_gate_legs_take_their_run_files_through_the_two_variants():
    """The cross-format gate's ``execute_run`` hands ``run_in_worktree`` a fixed-leg file
    parsing as fixed (or carrying no scheme) and a dynamic-leg file parsing as dynamic, for a file
    declaring ``dynamic`` and for one declaring no scheme, read from a fake worktree."""
    package = GatePackage(
        vertical="vert",
        horizontal="horiz",
        alist="horiz.a_list",
        evidence="none",
        file_range=(0, 3),
        override_vertical_range=False,
        format_version=3,
        source_format="lhalo_binary",
        column_mapping_sha256="0" * 64,
        links_adjacent=1,
        halos=0,
        forests=0,
        gapped_descendants=0,
        max_descendant_span=1,
        required_free_bytes=0,
    )
    cases = (
        (
            DECLARING_DYNAMIC,
            {"fixed": "halos-only__vert__fixed/halos-only_vert_fixed.yaml", "dynamic": None},
            {"fixed": "fixed", "dynamic": "dynamic"},
        ),
        (
            VERTICAL,
            {"fixed": None, "dynamic": "halos-only__vert__dynamic/halos-only_vert_dynamic.yaml"},
            {"fixed": None, "dynamic": "dynamic"},
        ),
    )
    for text, paths, schemes in cases:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gate = ParityGate(package)
            worktree = root / "worktree"
            run_file = worktree / gate.committed_run_file("halos-only", "vert").relative_to(
                REPO_ROOT
            )
            run_file.parent.mkdir(parents=True)
            run_file.write_text(text)
            gate.scratch = root / "scratch"
            gate.worktrees[gate.pair_key("halos-only", "vert")] = worktree
            for scheme in ("fixed", "dynamic"):
                with mock.patch.object(gate, "run_in_worktree") as stub:
                    gate.execute_run("halos-only", "vert", scheme)
                given = [call.args[2] for call in stub.call_args_list]
                expected = run_file
                if paths[scheme] is not None:
                    expected = gate.scratch / "run-files" / paths[scheme]
                assert given == [expected], (scheme, given)
                assert _top_level_scheme(given[0]) == schemes[scheme], (scheme, given)


def test_range_override_rewrites_only_the_range_keys():
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        base = _write(scratch, "base.yaml", VERTICAL)
        variant = range_override_variant(base, scratch, (1, 15))
        left, right = functional_lines(VERTICAL), functional_lines(variant.read_text())
        changed = [(a, b) for a, b in zip(left, right) if a != b]
        assert len(left) == len(right), "the override changed the line count"
        expected = [("  first_file: 0", "  first_file: 1"), ("  last_file: 3", "  last_file: 15")]
        assert changed == expected, f"changed lines: {changed}"
        bare = _write(
            scratch, "bare.yaml", VERTICAL.replace("  first_file: 0\n  last_file: 3\n", "")
        )
        assert _refuses(lambda: range_override_variant(bare, scratch, (0, 15))), "no range refused"


def test_horizontal_diff_accepts_two_keys_and_rejects_a_third():
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        vertical = _write(scratch, "vertical.yaml", VERTICAL)
        assert_horizontal_run_file_diff(vertical, _write(scratch, "h.yaml", HORIZONTAL), "horiz")
        third = _write(scratch, "third.yaml", HORIZONTAL.replace("SubSteps: 1", "SubSteps: 2"))
        msg = "a third functional change was accepted"
        assert _refuses(lambda: assert_horizontal_run_file_diff(vertical, third, "horiz")), msg


def test_horizontal_diff_admits_the_dataset_override_keys_only_with_an_override():
    """A gate naming its own horizontal dataset may set exactly its directory and a_list.

    Both shapes a run file can take are covered: one that already has an input
    section (the keys join it) and one that has none (the override opens it).
    """
    override = (Path("/data/subset-v3"), Path("/data/subset.a_list"))
    keys = f"  simulation_dir: {override[0]}\n  snapshot_list_file: {override[1]}\n"
    bare = VERTICAL.replace("input:\n  first_file: 0\n  last_file: 3\n", "")
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        for name, vertical_text, horizontal_text in (
            ("joined", VERTICAL, HORIZONTAL.replace("input:\n", "input:\n" + keys)),
            (
                "opened",
                bare,
                HORIZONTAL.replace("input:\n  first_file: 0\n  last_file: 3\n", "")
                + "input:\n"
                + keys,
            ),
        ):
            vertical = _write(scratch, f"{name}-vertical.yaml", vertical_text)
            horizontal = _write(scratch, f"{name}-horizontal.yaml", horizontal_text)
            third = _write(
                scratch, "third.yaml", horizontal_text.replace("SubSteps: 1", "SubSteps: 2")
            )
            directory_only = _write(
                scratch,
                "directory-only.yaml",
                horizontal_text.replace(f"  snapshot_list_file: {override[1]}\n", ""),
            )
            elsewhere = (Path("/data/other"), override[1])
            assert_horizontal_run_file_diff(vertical, horizontal, "horiz", override)
            for what, candidate, dataset in (
                ("the override keys without an override", horizontal, None),
                ("a directory other than the override's", horizontal, elsewhere),
                ("a third functional change beside the override", third, override),
                ("an override setting only the directory", directory_only, override),
            ):
                check = partial(
                    assert_horizontal_run_file_diff, vertical, candidate, "horiz", dataset
                )
                assert _refuses(check), f"{name}: accepted {what}"


def test_manifest_inventory_proves_a_two_file_conversion():
    """Two tree files, forest 100 spanning both: the conversion's inventory is proved, and a
    forest the index files hold in one file but the sidecar marks -1/-1 is refused."""
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        (scratch / "forests.list").write_text("#TreeRootID ForestID\n1 100\n2 100\n3 200\n")
        (scratch / "locations.dat").write_text(
            "#TreeRootID FileID Offset Filename\n"
            "1 0 10 tree_0_0_0.dat\n2 1 10 tree_0_0_1.dat\n3 0 20 tree_0_0_0.dat\n"
        )
        records = [{"path": f"/data/tree_0_0_{n}.dat", "roles": ["source"]} for n in (0, 1)]
        manifest = scratch / "manifest.json"
        manifest.write_text(json.dumps({"sources": {"dependencies": records}}))

        def sidecar(ordinals):
            path = scratch / "forests.h5"
            with h5py.File(path, "w") as handle:
                handle["ForestID"] = numpy.array([100, 200])
                handle["SourceFileOrdinal"] = numpy.array([ordinal for ordinal, _ in ordinals])
                handle["SourceUnitOrdinal"] = numpy.array([unit for _, unit in ordinals])
            return path

        assert_manifest_inventory(manifest, sidecar([(-1, -1), (0, 1)]), scratch)
        wrong = partial(assert_manifest_inventory, manifest, sidecar([(-1, -1), (-1, -1)]), scratch)
        assert _refuses(wrong), "a single-file forest marked -1/-1 was accepted"


def test_a_named_dataset_is_used_by_every_stage():
    """A package naming a horizontal dataset has it read in place of the package's own.

    Its snapshot list names the snapshot files stages 1 and 2 expect, a leg runs
    the dataset variant of the worktree's run file, and a leg refuses a horizontal
    run that read the package's own snapshots. ``shin-uchuu-ascii-horizontal`` stands in as the
    horizontal package because a leg reads the file range its package declares.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        dataset, worktree = root / "dataset", root / "worktree"
        dataset.mkdir()
        alist = _write(root, "named.a_list", "0.5\n1.0\n")
        package = GatePackage(
            vertical="vert",
            horizontal="shin-uchuu-ascii-horizontal",
            alist="shin-uchuu.a_list",
            evidence="none",
            file_range=(0, 3),
            override_vertical_range=False,
            format_version=3,
            source_format="consistent_trees_ascii",
            column_mapping_sha256="0" * 64,
            links_adjacent=1,
            halos=0,
            forests=0,
            gapped_descendants=0,
            max_descendant_span=1,
            required_free_bytes=0,
            horizontal_dataset=(dataset, alist),
        )
        gate = ParityGate(package)
        assert gate.expected_snapshot_files() == ["snapshot_000.h5", "snapshot_001.h5"]

        run_file = worktree / gate.committed_run_file(
            "halos-only", "shin-uchuu-ascii-horizontal"
        ).relative_to(REPO_ROOT)
        run_file.parent.mkdir(parents=True)
        run_file.write_text(HORIZONTAL.replace("input:\n  first_file: 0\n  last_file: 3\n", ""))
        gate.scratch, gate.worktrees[gate.pair_key("halos-only", "shin-uchuu-ascii-horizontal")] = (
            root,
            worktree,
        )
        with mock.patch.object(gate, "run_in_worktree", side_effect=lambda *args: args[2]):
            ran = gate.execute_run("halos-only", "shin-uchuu-ascii-horizontal", "fixed")
        keys = flatten_keys(yaml.safe_load(ran.read_text()))
        assert (keys["input.simulation_dir"], keys["input.snapshot_list_file"]) == (
            str(dataset),
            str(alist),
        ), keys

        def run(name, **attrs):
            (root / name).mkdir()
            with h5py.File(root / name / "model.hdf5", "w") as handle:
                group = handle.create_group("RunProperties")
                group["Redshifts"], group["FieldMetadata"] = numpy.zeros(1), numpy.zeros(1)
                group.attrs.update({"FirstFile": 0, "LastFile": 0, **attrs})
            return RunOutput(name, root / name, "model", worktree, run_file)

        gate.vertical_inventory = {
            "tree_name": "t",
            "first_file": 0,
            "last_file": 0,
            "files": ["t"],
        }
        vertical = run(
            "vertical", TreeName="t", SimulationDir=str(package_path("vert", "snapshots"))
        )
        named = run("named", SimulationDir=str(dataset), FileWithSnapList=str(alist))
        gate.assert_recorded_file_ranges(vertical, named)
        own = package_path("shin-uchuu-ascii-horizontal", "snapshots")
        own_run = run("own", SimulationDir=str(own), FileWithSnapList=str(alist))
        refused = partial(gate.assert_recorded_file_ranges, vertical, own_run)
        assert _refuses(refused), "a horizontal run of the package's own snapshots was accepted"


#: Pins of a gate over a synthetic converted pair (``_converted_pair``). The vertical
#: side is the real ``shin-uchuu`` package: its simulation_info.yaml and
#: committed run files, which declare no range, so the pinned 0-1 is an override.
CONVERTED_PAIR = dict(
    vertical="shin-uchuu",
    horizontal="shin-uchuu-ascii-horizontal",
    alist="shin-uchuu.a_list",
    evidence="none",
    file_range=(0, 1),
    override_vertical_range=True,
    format_version=3,
    source_format="lhalo_binary",
    header_source_format="consistent_trees_ascii",
    column_mapping_sha256="0" * 64,
    links_adjacent=1,
    halos=4,
    forests=2,
    gapped_descendants=0,
    max_descendant_span=1,
    required_free_bytes=0,
)


def _ready(package: GatePackage) -> ParityGate:
    """A gate whose preconditions stage is taken as done, with its vertical inventory read."""
    gate = ParityGate(package)
    gate.vertical_inventory, gate.done = gate.read_vertical_inventory(), {"preconditions"}
    return gate


def _converted_pair(root: Path) -> ParityGate:
    """A two-snapshot horizontal dataset of two forests (ForestID 100 and 200, two halos
    each, one per snapshot) and the manifest of its conversion to one forest per L-Halo
    file, ``shin-uchuu-cut.0`` and ``.1``; the gate names both datasets."""
    dataset, lhalo = root / "dataset", root / "lhalo"
    dataset.mkdir()
    lhalo.mkdir()
    for snapshot, descendants in enumerate(([1, 1], [-1, -1])):
        with h5py.File(dataset / f"snapshot_{snapshot:03d}.h5", "w") as handle:
            handle.create_group("header").attrs.update(
                {
                    "format_version": 3,
                    "links_adjacent": 1,
                    "snapshot_number": snapshot,
                    "source_format": "consistent_trees_ascii",
                    "column_mapping_sha256": "0" * 64,
                    "n_halos": 2,
                    "n_forests_total": 2,
                }
            )
            handle["halos/DescendantSnapshot"] = numpy.array(descendants, dtype=numpy.int32)
    with h5py.File(dataset / "forests.h5", "w") as handle:
        handle["ForestID"] = numpy.array([100, 200])
        handle["SourceFileOrdinal"] = numpy.array([0, 0])
    forest_ids = numpy.array([100, 200], dtype="<i8").tobytes()
    manifest = {
        "format": "mimic-vertical-conversion-manifest",
        "version": 1,
        "dataset": {
            "forest_id_sha256": hashlib.sha256(forest_ids).hexdigest(),
            "column_mapping_sha256": "0" * 64,
            "n_forests_total": 2,
            "total_halos": 4,
        },
        "plan": {"n_files": 2},
        "tree_name": "shin-uchuu-cut",
        "files": [
            {"name": f"shin-uchuu-cut.{n}", "first_forest": n, "last_forest": n, "n_halos": 2}
            for n in (0, 1)
        ],
    }
    (lhalo / "manifest.json").write_text(json.dumps(manifest))
    alist = _write(root, "pair.a_list", "0.5\n1.0\n")
    return _ready(
        GatePackage(
            **CONVERTED_PAIR, horizontal_dataset=(dataset, alist), vertical_dataset=(lhalo, 0, 1)
        )
    )


def test_vertical_dataset_variant_adds_three_keys_and_refuses_an_input_section():
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        base = _write(
            scratch, "base.yaml", VERTICAL.replace("input:\n  first_file: 0\n  last_file: 3\n", "")
        )
        variant = vertical_dataset_variant(base, scratch, (Path("/data/lhalo"), 0, 7))
        before = flatten_keys(yaml.safe_load(base.read_text()))
        after = flatten_keys(yaml.safe_load(variant.read_text()))
        assert {key: after[key] for key in before} == before, after
        added = {key: after[key] for key in set(after) - set(before)}
        assert added == dict(zip(VERTICAL_DATASET_KEYS, ("/data/lhalo", 0, 7))), added
        carrying = _write(scratch, "carrying.yaml", VERTICAL)
        refused = partial(vertical_dataset_variant, carrying, scratch, (Path("/data/lhalo"), 0, 7))
        assert _refuses(refused), "a run file with an input section of its own was accepted"


def test_dataset_variants_write_paths_that_yaml_would_otherwise_split():
    """A directory named with ``#``, ``: `` (a YAML comment and a mapping separator when
    written bare) and a character outside the Basic Multilingual Plane reaches the parsed run
    file exactly, from both dataset variants."""
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        awkward = Path("/data/run #3: subset 🌌/trees")
        alist = Path("/data/run #3: subset 🌌/snapshots.a_list")
        bare = VERTICAL.replace("input:\n  first_file: 0\n  last_file: 3\n", "")
        horizontal = _write(scratch, "horizontal.yaml", bare)
        vertical = _write(scratch, "vertical.yaml", bare)
        variant = dataset_variant(horizontal, scratch, (awkward, alist))
        keys = flatten_keys(yaml.safe_load(variant.read_text()))
        assert (keys["input.simulation_dir"], keys["input.snapshot_list_file"]) == (
            str(awkward),
            str(alist),
        ), keys
        variant = vertical_dataset_variant(vertical, scratch, (awkward, 0, 7))
        keys = flatten_keys(yaml.safe_load(variant.read_text()))
        assert [keys[key] for key in VERTICAL_DATASET_KEYS] == [str(awkward), 0, 7], keys


def test_a_named_vertical_dataset_is_used_by_every_stage():
    """A package naming a vertical dataset has it read in place of the vertical package's own.

    Stage 1 refuses pins contradicting it and looks for its files there, a leg runs
    the vertical dataset variant of the worktree's run file, and a leg refuses a
    vertical run that read the package's own snapshots.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        gate = _converted_pair(root)
        package, lhalo = gate.package, root / "lhalo"
        assert gate.vertical_inventory["files"] == ["shin-uchuu-cut.0", "shin-uchuu-cut.1"]
        other_range = partial(
            ParityGate(replace(package, file_range=(0, 2))).read_vertical_inventory
        )
        assert _refuses(other_range), "a file_range other than the vertical dataset's was accepted"
        both = ParityGate(replace(package, manifest=lhalo / "manifest.json")).stage_preconditions
        refusal = refusal_message(both)
        assert "both a conversion manifest" in refusal, refusal
        # The L-Halo files themselves are absent from the synthetic dataset.
        missing = refusal_message(ParityGate(package).stage_preconditions)
        assert f"missing {lhalo / 'shin-uchuu-cut.0'}" in missing, missing

        worktree = root / "worktree"
        committed = gate.committed_run_file("halos-only", "shin-uchuu")
        run_file = worktree / committed.relative_to(REPO_ROOT)
        run_file.parent.mkdir(parents=True)
        shutil.copyfile(committed, run_file)
        gate.scratch, gate.worktrees[gate.pair_key("halos-only", "shin-uchuu")] = (
            root,
            worktree,
        )
        with mock.patch.object(gate, "run_in_worktree", side_effect=lambda *args: args[2]):
            ran = gate.execute_run("halos-only", "shin-uchuu", "fixed")
        keys = flatten_keys(yaml.safe_load(ran.read_text()))
        assert [keys[key] for key in VERTICAL_DATASET_KEYS] == [str(lhalo), 0, 1], keys

        def run(name, **attrs):
            (root / name).mkdir()
            with h5py.File(root / name / "model.hdf5", "w") as handle:
                group = handle.create_group("RunProperties")
                group["Redshifts"], group["FieldMetadata"] = numpy.zeros(1), numpy.zeros(1)
                group.attrs.update(attrs)
            return RunOutput(name, root / name, "model", worktree, run_file)

        dataset, alist = package.horizontal_dataset
        horizontal = run(
            "horizontal",
            FirstFile=0,
            LastFile=0,
            SimulationDir=str(dataset),
            FileWithSnapList=str(alist),
        )
        recorded = dict(TreeName="shin-uchuu-cut", FirstFile=0, LastFile=1)
        named = run("named", SimulationDir=str(lhalo), **recorded)
        gate.assert_recorded_file_ranges(named, horizontal)
        own = run("own", SimulationDir=str(package_path("shin-uchuu", "snapshots")), **recorded)
        refused = partial(gate.assert_recorded_file_ranges, own, horizontal)
        assert _refuses(refused), "a vertical run of the package's own snapshots was accepted"


def test_run_files_diff_against_the_committed_vertical_file_only_with_a_vertical_dataset():
    """With a vertical dataset, each horizontal run file (and its dataset variant) is diffed
    against the committed vertical run file, which the vertical variant's three keys would
    otherwise fail; without one, against the effective vertical run file as before."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        gate = _converted_pair(root)
        vertical = gate.committed_run_file("halos-only", "shin-uchuu")
        horizontal = gate.committed_run_file("halos-only", "shin-uchuu-ascii-horizontal")
        variant = gate.effective_vertical_run_file(vertical, root)
        assert _refuses(
            partial(
                assert_horizontal_run_file_diff, variant, horizontal, "shin-uchuu-ascii-horizontal"
            )
        )

        # Without a vertical dataset the pinned 0-1 is a range override, which a committed
        # file declaring no range cannot take, so the effective file is stood in for.
        effective = _write(root, "effective.yaml", vertical.read_text())
        plain = _ready(replace(gate.package, vertical_dataset=None))
        plain.effective_vertical_run_file = lambda *_args: effective
        for subject, expected in ((gate, vertical), (plain, effective)):
            subject.scratch, subject.done = root, {"dataset"}
            # The HEAD-match check is the gate's, not this rule's: skipped so that an
            # uncommitted edit to the comparator or a run file cannot fail this test.
            with mock.patch.object(subject, "assert_matches_head"):
                with mock.patch(
                    "framework.parity_gate.assert_horizontal_run_file_diff",
                    wraps=assert_horizontal_run_file_diff,
                ) as diff:
                    subject.stage_run_files()
            # Once for the committed horizontal file, once for its dataset variant.
            bases = [call.args[0] for call in diff.call_args_list]
            assert bases == [expected, expected], bases


def test_header_source_format_is_pinned_apart_from_the_tree_type():
    """The header's source_format is checked against ``header_source_format`` when given,
    while the vertical package's tree type is still checked against ``source_format``."""
    with tempfile.TemporaryDirectory() as tmp:
        gate = _converted_pair(Path(tmp))
        gate.stage_dataset_provenance()
        unpinned = _ready(replace(gate.package, header_source_format=None))
        refusal = refusal_message(unpinned.stage_dataset_provenance)
        assert "header source_format is 'consistent_trees_ascii'" in refusal, refusal
        other_reader = replace(gate.package, source_format="consistent_trees_ascii")
        refusal = refusal_message(ParityGate(other_reader).read_vertical_inventory)
        assert "input.tree_type is 'lhalo_binary'" in refusal, refusal


def test_the_vertical_manifest_proves_the_inventory():
    """A manifest recording the conversion of this dataset into exactly the vertical side's
    files proves the inventory; one of another dataset, or of other files, is refused."""
    with tempfile.TemporaryDirectory() as tmp:
        gate = _converted_pair(Path(tmp))
        gate.stage_dataset_provenance()
        assert "dataset" in gate.done
        path = Path(tmp) / "lhalo" / "manifest.json"
        matching = json.loads(path.read_text())
        mismatches = {
            "another dataset's forests": lambda m: m["dataset"].update(forest_id_sha256="0" * 64),
            "a file missing": lambda m: m.update(files=m["files"][:1]),
            "a forest range gap": lambda m: m["files"][1].update(first_forest=2, last_forest=2),
        }
        for what, mutate in mismatches.items():
            manifest = json.loads(json.dumps(matching))
            mutate(manifest)
            path.write_text(json.dumps(manifest))
            refusal = refusal_message(_ready(gate.package).stage_dataset_provenance)
            assert str(path) in refusal, f"{what}: {refusal}"


def test_remove_tree_retries_once_then_refuses_a_tree_that_remains():
    """A tree whose first removal fails (an entry recreated meanwhile) is removed on the
    retry; one that still exists afterwards raises rather than being left silently."""
    real = shutil.rmtree
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp) / "tree"
        (tree / "sub").mkdir(parents=True)
        calls = []

        def racing(path, ignore_errors=False):
            calls.append(ignore_errors)
            if len(calls) == 1:
                raise OSError("Directory not empty")
            real(path, ignore_errors=ignore_errors)

        with mock.patch("framework.fs.shutil.rmtree", side_effect=racing):
            remove_tree(tree)
        assert not tree.exists() and calls == [False, True], calls

        def held_open(_path, ignore_errors=False):
            if not ignore_errors:
                raise OSError("Directory not empty")

        tree.mkdir()
        with mock.patch("framework.fs.shutil.rmtree", side_effect=held_open):
            try:
                remove_tree(tree)
            except OSError:
                pass
            else:
                raise AssertionError("a tree that remained after the retry was not reported")


# --------------------------------------------------------------------------
# Identity-gate services
# --------------------------------------------------------------------------


def _write_run(directory: Path, rows, partition: bool = True) -> OutputRun:
    """A one-snapshot run: a master file linking one partition file's Galaxies."""
    directory.mkdir(parents=True)
    with h5py.File(directory / "model.hdf5", "w") as master:
        master.create_group("RunProperties").attrs["ModelName"] = numpy.bytes_("test")
        master["Snap000/File0/Galaxies"] = h5py.ExternalLink("model_0.hdf5", "Snap000/Galaxies")
    if partition:
        with h5py.File(directory / "model_0.hdf5", "w") as handle:
            handle.create_group("RunProperties").attrs["ModelName"] = numpy.bytes_("test")
            handle["Snap000/Galaxies"] = numpy.array(rows, dtype=GALAXY_DTYPE)
    return OutputRun(directory, (str(directory),))


def _flipped(rows, index: int):
    """``rows`` with the lowest mantissa bit of row ``index``'s Mvir flipped."""
    array = numpy.array(rows, dtype=GALAXY_DTYPE)
    array["Mvir"][index : index + 1].view("<u4")[0] ^= 1
    return array.tolist()


def test_compare_outputs_checks_galaxy_bytes_created_rows_row_order_and_partitions():
    """Identical runs pass, counting the created row; a flipped bit in a tree or a created row
    and a missing partition file fail; swapped rows pass per ID and fail only when strict."""
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        base = _write_run(scratch / "base", GALAXY_ROWS)
        report = compare_outputs(base, _write_run(scratch / "same", GALAXY_ROWS))
        assert not report.errors, report.errors
        assert report.galaxies == len(GALAXY_ROWS), report.summary()
        for name, index in (("tree", 1), ("created", 2)):
            flipped = _write_run(scratch / f"flipped-{name}", _flipped(GALAXY_ROWS, index))
            report = compare_outputs(base, flipped)
            assert report.galaxy_differences, f"a flipped {name}-row bit passed: {report.errors}"
        swapped = _write_run(scratch / "swapped", [GALAXY_ROWS[1], GALAXY_ROWS[0], GALAXY_ROWS[2]])
        report = compare_outputs(base, swapped)
        assert not report.errors, f"swapped rows failed the per-ID comparison: {report.errors}"
        report = compare_outputs(base, swapped, strict_galaxies=True)
        assert any("Galaxies bytes differ" in line for line in report.errors), report.errors
        missing = _write_run(scratch / "missing", GALAXY_ROWS, partition=False)
        report = compare_outputs(base, missing)
        assert any("file sets differ" in line for line in report.errors), report.errors


def _schema_run(directory: Path, schema: "dict | str", digest: str | None) -> OutputRun:
    """A synthetic run carrying ``metadata/output_schema.json`` (a dict, written as JSON, or the
    exact text given) and the build digest ``digest``."""
    run = _write_run(directory, GALAXY_ROWS)
    (directory / "metadata").mkdir()
    text = schema if isinstance(schema, str) else json.dumps(schema, indent=2)
    (directory / "metadata" / "output_schema.json").write_text(text)
    return replace(run, source_md5=digest)


SCHEMA_FIELDS = [
    {"name": "Mvir", "units": "1e10 Msun/h", "description": "Virial mass"},
    {"name": "Type", "units": "", "description": "Galaxy type"},
]


def _schema(source_md5: str = "aaaa", **changes) -> dict:
    schema = {"source_md5": source_md5, "binary_record_size": 8, "fields": SCHEMA_FIELDS}
    schema.update(changes)
    return schema


def _first_field(**changes) -> list:
    return [{**SCHEMA_FIELDS[0], **changes}, SCHEMA_FIELDS[1]]


#: Fragments of the error each refusal names (the cause, not a path-prefix message).
WRONG_DIGEST = "source_md5 is not its build digest"
NO_DIGEST = "has no known build digest"
NO_KEY = "has no source_md5"
CONTENT = "content differs beyond source_md5"

_NO_KEY = {"binary_record_size": 8, "fields": SCHEMA_FIELDS}

#: ``_schema("bbbb")`` with its keys, and the keys of its first field, in another order.
_REORDERED = {
    "fields": [dict(reversed(SCHEMA_FIELDS[0].items())), SCHEMA_FIELDS[1]],
    "binary_record_size": 8,
    "source_md5": "bbbb",
}

#: (case, baseline schema, candidate schema, baseline digest, candidate digest, problem): the
#: digests are given explicitly ("unknown" is a side with no digest, ``OutputRun.source_md5`` None)
#: and ``problem`` is None for an accepted pair, else the fragment the error must name.
SCHEMA_PROVENANCE_CASES = [
    (
        "source_md5 only, each its own digest",
        _schema("aaaa"),
        _schema("bbbb"),
        "aaaa",
        "bbbb",
        None,
    ),
    (
        "source_md5 only, keys in another order, each its own digest",
        _schema("aaaa"),
        _REORDERED,
        "aaaa",
        "bbbb",
        None,
    ),
    (
        "baseline value is not its digest",
        _schema("aaaa"),
        _schema("bbbb"),
        "cccc",
        "bbbb",
        WRONG_DIGEST,
    ),
    (
        "candidate value is not its digest",
        _schema("aaaa"),
        _schema("bbbb"),
        "aaaa",
        "cccc",
        WRONG_DIGEST,
    ),
    ("baseline digest unknown", _schema("aaaa"), _schema("bbbb"), "unknown", "bbbb", NO_DIGEST),
    ("candidate digest unknown", _schema("aaaa"), _schema("bbbb"), "aaaa", "unknown", NO_DIGEST),
    ("both digests unknown", _schema("aaaa"), _schema("bbbb"), "unknown", "unknown", NO_DIGEST),
    ("candidate digest empty", _schema("aaaa"), _schema(""), "aaaa", "", NO_DIGEST),
    (
        "no source_md5 key, formatting differs, both digests unknown",
        json.dumps(_NO_KEY, indent=2),
        json.dumps(_NO_KEY),
        "unknown",
        "unknown",
        NO_DIGEST,
    ),
    (
        "source_md5 on the baseline only, both digests known",
        _schema("aaaa"),
        _NO_KEY,
        "aaaa",
        "bbbb",
        NO_KEY,
    ),
    ("a malformed side", _schema("aaaa"), '{"fields": [', "aaaa", "bbbb", CONTENT),
    ("a non-object side", _schema("aaaa"), "[1, 2]", "aaaa", "bbbb", CONTENT),
    (
        "a field removed",
        _schema("aaaa"),
        _schema("aaaa", fields=SCHEMA_FIELDS[:1]),
        "aaaa",
        "aaaa",
        CONTENT,
    ),
    (
        "a field added",
        _schema("aaaa"),
        _schema("aaaa", fields=SCHEMA_FIELDS + [{"name": "Rvir"}]),
        "aaaa",
        "aaaa",
        CONTENT,
    ),
    (
        "fields reordered",
        _schema("aaaa"),
        _schema("aaaa", fields=SCHEMA_FIELDS[::-1]),
        "aaaa",
        "aaaa",
        CONTENT,
    ),
    (
        "a description",
        _schema("aaaa"),
        _schema("aaaa", fields=_first_field(description="x")),
        "aaaa",
        "aaaa",
        CONTENT,
    ),
    (
        "a unit",
        _schema("aaaa"),
        _schema("aaaa", fields=_first_field(units="Msun")),
        "aaaa",
        "aaaa",
        CONTENT,
    ),
    (
        "binary_record_size",
        _schema("aaaa"),
        _schema("aaaa", binary_record_size=16),
        "aaaa",
        "aaaa",
        CONTENT,
    ),
    (
        "a field removed and source_md5",
        _schema("aaaa"),
        _schema("bbbb", fields=SCHEMA_FIELDS[:1]),
        "aaaa",
        "bbbb",
        CONTENT,
    ),
    (
        "a unit and source_md5",
        _schema("aaaa"),
        _schema("bbbb", fields=_first_field(units="Msun")),
        "aaaa",
        "bbbb",
        CONTENT,
    ),
    (
        "binary_record_size and source_md5",
        _schema("aaaa"),
        _schema("bbbb", binary_record_size=16),
        "aaaa",
        "bbbb",
        CONTENT,
    ),
    (
        "a key added and source_md5",
        _schema("aaaa"),
        _schema("bbbb", extra=1),
        "aaaa",
        "bbbb",
        CONTENT,
    ),
]


def test_a_schema_differing_only_in_its_build_digest_is_provenance_not_a_difference():
    """With no ``metadata_delta`` hook, a differing ``output_schema.json`` is accepted under one
    fixed label only when it differs in ``source_md5`` alone and each side's value is its own
    build digest (whatever the order of the schema's keys); any other difference, a wrong,
    missing or unknown digest is an error that names its cause."""
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        for number, (case, left, right, digest_left, digest_right, problem) in enumerate(
            SCHEMA_PROVENANCE_CASES
        ):
            digests = [
                None if given == "unknown" else given for given in (digest_left, digest_right)
            ]
            base = _schema_run(scratch / f"base-{number}", left, digests[0])
            other = _schema_run(scratch / f"other-{number}", right, digests[1])
            report = compare_outputs(base, other)
            if problem is None:
                assert not report.errors, f"{case}: refused: {report.errors}"
                assert report.permitted == [SCHEMA_PROVENANCE_LABEL], f"{case}: {report.permitted}"
            else:
                assert (
                    len(report.errors) == 1 and problem in report.errors[0]
                ), f"{case}: expected one error naming {problem!r}, got {report.errors}"
                assert "output_schema.json" in report.errors[0], f"{case}: {report.errors}"
                assert SCHEMA_PROVENANCE_LABEL not in report.permitted, f"{case}: labelled"


def test_identical_schemas_need_no_label_and_a_pinned_hook_keeps_its_own_verdict():
    """Byte-identical schemas pass unlabelled even with no known digest, and a hook that judges
    the file first (the snapshot-disabled battery's) is not overridden by the standing rule."""
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        base = _schema_run(scratch / "base", _schema("aaaa"), None)
        other = _schema_run(scratch / "other", _schema("aaaa"), None)
        report = compare_outputs(base, other)
        assert not report.errors and not report.permitted, (report.errors, report.permitted)

        base = _schema_run(scratch / "base2", _schema("aaaa"), "aaaa")
        other = _schema_run(scratch / "other2", _schema("bbbb"), "bbbb")

        def strict(rel, left, right, base, other, report):
            if rel == "metadata/output_schema.json" and left != right:
                report.error(f"{rel}: output schema differs")
                return True
            return False

        report = compare_outputs(base, other, metadata_delta=strict)
        assert report.errors == [
            "metadata/output_schema.json: output schema differs"
        ], report.errors
        assert not report.permitted, report.permitted


def _throwaway_repo(parent: Path) -> Path:
    """A committed repository with one runtime source and one non-runtime document."""
    repo = parent / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "docs").mkdir()
    (repo / "src" / "main.c").write_text("int main(void) { return 0; }\n")
    (repo / "docs" / "notes.md").write_text("notes\n")
    git_output(repo, "init", "--quiet")
    git_output(repo, "add", ".")
    git_output(repo, "commit", "--quiet", "--no-gpg-sign", "-m", "initial")
    return repo


def test_runtime_tree_differences_reports_tracked_and_untracked_edits_unless_exempt():
    """A tracked edit and an untracked file (its name holding a space) under the runtime paths
    are each one entry, an edit outside them is not reported, and ``exempt`` removes one."""
    parent = Path(tempfile.mkdtemp()).resolve()
    try:
        with isolated_git():
            repo = _throwaway_repo(parent)
            (repo / "src" / "main.c").write_text("int main(void) { return 1; }\n")
            (repo / "models").mkdir()
            (repo / "models" / "new module.c").write_text("\n")
            (repo / "docs" / "notes.md").write_text("edited\n")
            found = runtime_tree_differences(repo=repo)
            assert sorted(found) == ["models/new module.c", "src/main.c"], found
            kept = runtime_tree_differences(
                exempt=lambda path: path.startswith("models/"), repo=repo
            )
            assert kept == ["src/main.c"], kept
    finally:
        shutil.rmtree(parent)


def test_assert_own_worktree_accepts_only_a_registered_linked_worktree_under_the_root():
    """A linked worktree under the root is accepted; a plain directory, a symlink to the main
    checkout, a worktree outside the root and the main checkout itself are refused."""
    parent = Path(tempfile.mkdtemp()).resolve()
    try:
        with isolated_git():
            repo = _throwaway_repo(parent)
            root = parent / "worktrees"
            git_output(repo, "worktree", "add", "--quiet", "--detach", str(root / "linked"), "HEAD")
            assert_own_worktree(root / "linked", root, repo=repo)
            (root / "plain").mkdir()
            (root / "link").symlink_to(repo)
            git_output(
                repo, "worktree", "add", "--quiet", "--detach", str(parent / "outside"), "HEAD"
            )
            refused = {
                "a plain directory": (root / "plain", root, "does not name it"),
                "a symlink to the main checkout": (root / "link", root, "is a symlink"),
                "a worktree outside the root": (parent / "outside", root, "not under"),
                "the main checkout": (repo, parent, "the main checkout"),
            }
            for what, (path, under, needle) in refused.items():
                refusal = refusal_message(partial(assert_own_worktree, path, under, repo=repo))
                assert needle in refusal, f"{what}: {refusal}"
            # The refusal happens before head_worktree checks out anything: a cache entry that
            # is a symlink to the main checkout leaves that checkout's HEAD where it was.
            (root / "head__m__s").symlink_to(repo)
            head_before = git_output(repo, "rev-parse", "HEAD")
            refusal = refusal_message(
                partial(
                    head_worktree, "HEAD", "m", "s", root=root, log_line=lambda _: None, repo=repo
                )
            )
            assert "is a symlink" in refusal, refusal
            assert git_output(repo, "rev-parse", "HEAD") == head_before
            assert git_output(repo, "symbolic-ref", "HEAD").startswith("refs/heads/")
    finally:
        shutil.rmtree(parent)


def test_build_flag_check_reads_the_makefile_mode_markers():
    """Markers carrying the requested flags pass and return both files; another value, or a
    missing marker, is refused with the lines it does carry."""
    compile_mode = "TEST_BUILD=no\nCC=cc\nEXTRA_CFLAGS={}\n"
    with tempfile.TemporaryDirectory() as tmp:
        worktree = Path(tmp)
        refusal = refusal_message(partial(assert_build_flags, worktree, {}))
        assert "no build mode marker" in refusal, refusal
        (worktree / "build").mkdir()
        (worktree / "build" / ".last_exec_mode").write_text("TEST_BUILD=no\nEXTRA_LDFLAGS=\n")
        (worktree / "build" / ".last_compile_mode").write_text(compile_mode.format("-O3"))
        found = assert_build_flags(worktree, {"EXTRA_CFLAGS": "-O3"})
        assert sorted(found) == ["build/.last_compile_mode", "build/.last_exec_mode"], found
        (worktree / "build" / ".last_compile_mode").write_text(compile_mode.format("-O2"))
        refusal = refusal_message(partial(assert_build_flags, worktree, {"EXTRA_CFLAGS": "-O3"}))
        assert "EXTRA_CFLAGS=-O2" in refusal, refusal


def test_worktree_root_lock_refuses_a_second_holder():
    """While one run holds the worktree-root lock a second is refused, and afterwards it is free."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "worktrees"
        with worktree_root_lock(root):
            refusal = refusal_message(lambda: worktree_root_lock(root).__enter__())
            assert "another identity gate or battery" in refusal, refusal
        with worktree_root_lock(root):
            pass


def test_point_output_at_replaces_only_its_own_symlink():
    """A worktree's ``output`` symlink is repointed; a real directory there is refused, kept."""
    with tempfile.TemporaryDirectory() as tmp:
        worktree, first, second = (Path(tmp) / name for name in ("worktree", "first", "second"))
        for directory in (worktree, first, second):
            directory.mkdir()
        point_output_at(worktree, first)
        point_output_at(worktree, second)
        assert (worktree / "output").resolve() == second.resolve()
        (worktree / "output").unlink()
        (worktree / "output").mkdir()
        refusal = refusal_message(partial(point_output_at, worktree, first))
        assert "real directory" in refusal and (worktree / "output").is_dir(), refusal


# --------------------------------------------------------------------------
# The cross-format gate's wrappers around the comparator and the runs' records
# --------------------------------------------------------------------------

FIELDS = 3  # the field count the stubbed structural preflight reports


def _leg_run(root: Path, key: str, counts: dict, scheme="fixed", requested=(1, 2)) -> RunOutput:
    """A run whose master records, per output snapshot, one ``File`` group per entry of
    ``counts[snapshot]`` with that ``TotHalosPerSnap``, the timestep ``scheme`` (None: no such
    attribute), and a run file requesting the snapshots ``requested``; each snapshot has one
    partition file."""
    directory = root / key
    directory.mkdir(parents=True)
    run_file = _write(
        directory, "run.yaml", yaml.safe_dump({"output": {"snapshot_list": [*requested]}})
    )
    with h5py.File(directory / "model.hdf5", "w") as master:
        properties = master.create_group("RunProperties")
        if scheme is not None:
            properties.attrs["TimestepScheme"] = scheme
        properties["Redshifts"], properties["FieldMetadata"] = numpy.zeros(1), numpy.zeros(1)
        for snap, totals in counts.items():
            for number, total in enumerate(totals):
                group = f"Snap{snap:03d}/File{number}"
                master[f"{group}/Galaxies"] = h5py.ExternalLink(f"model_{snap}.hdf5", "Galaxies")
                master[group].attrs["TotHalosPerSnap"] = numpy.array([total])
            (directory / f"model_{snap}.hdf5").touch()
    return RunOutput(key, directory, "model", root, run_file)


def _passed(total: int, shared: int, fields: int, matching=None, created=0, cut=None) -> str:
    """The comparator's own summary line of a passing comparison."""
    return comparator.passed_line(
        total, shared, fields, matching or comparator.Matching("id", None), created, cut
    )


def test_comparator_pass_line_is_matched_for_the_default_pairing_only():
    """``COMPARATOR_PASS_RE`` reads the counts out of the line the comparator prints for a
    default-pairing pass (with or without created rows compared), and no other pairing's line
    and not the failure line, which the gate must then treat as no PASSED line."""
    created = comparator.Matching("id", "id")
    keyed = [comparator.Matching("catalogue", None), comparator.Matching("id", "lineage")]
    cases = [
        ("tree rows by id", _passed(7, 3, 12), (7, 3, 12)),
        ("tree and created rows by id", _passed(9, 3, 12, created, 2), (9, 3, 12)),
        *(
            (f"alternate pairing {m.tree}/{m.created}, {what}", _passed(7, 3, 12, m, 0, cut), None)
            for m in keyed
            for what, cut in (
                ("no cut", None),
                ("every forest reported", SimpleNamespace(report_all=True)),
                ("split forests reported", SimpleNamespace(report_all=False)),
            )
        ),
        ("the failure line", "FAILED: 2 difference(s) across 3 shared output snapshot(s)", None),
    ]
    for case, line, groups in cases:
        match = COMPARATOR_PASS_RE.match(line.strip())
        found = None if match is None else tuple(int(value) for value in match.groups())
        assert found == groups, f"{case}: {line!r} matched as {found}"


def test_snapshot_coverage_requires_exactly_the_requested_nonempty_snapshots():
    """``assert_snapshot_coverage``: the written snapshots are the requested ones and none is
    empty; each defect is refused naming it."""
    run = RunOutput("leg", Path("."), "model", Path("."), Path("run.yaml"))
    cases = [
        ("good", {1: 3, 2: 2}, None),
        ("a snapshot missing", {1: 3}, "missing [2]"),
        ("a snapshot not requested", {1: 3, 2: 2, 3: 1}, "unexpected [3]"),
        ("an empty snapshot", {1: 3, 2: 0}, "output snapshot(s) [2] hold no galaxies"),
    ]
    for case, counts, problem in cases:
        if problem is None:
            assert_snapshot_coverage(run, counts, {1, 2})
        else:
            refusal = refusal_message(partial(assert_snapshot_coverage, run, counts, {1, 2}))
            assert problem in refusal, f"{case}: {refusal}"


def test_the_recorded_timestep_scheme_must_be_the_legs():
    """``assert_timestep_scheme``: a run recording the leg's scheme passes; another scheme or no
    such attribute is refused, naming the run's master."""
    gate = ParityGate(GatePackage(**CONVERTED_PAIR))
    with tempfile.TemporaryDirectory() as tmp:
        for case, recorded, scheme, problem in [
            ("fixed leg, fixed run", "fixed", "fixed", None),
            ("dynamic leg, dynamic run", "dynamic", "dynamic", None),
            ("dynamic leg, fixed run", "fixed", "dynamic", "is 'fixed', the leg is 'dynamic'"),
            ("fixed leg, dynamic run", "dynamic", "fixed", "is 'dynamic', the leg is 'fixed'"),
            ("attribute absent", None, "fixed", "is None, the leg is 'fixed'"),
        ]:
            run = _leg_run(Path(tmp), case.replace(" ", "-").replace(",", ""), {1: (1,)}, recorded)
            if problem is None:
                with contextlib.redirect_stdout(io.StringIO()):
                    gate.assert_timestep_scheme(scheme, run)
            else:
                refusal = refusal_message(partial(gate.assert_timestep_scheme, scheme, run))
                assert problem in refusal and str(run.master) in refusal, f"{case}: {refusal}"


def test_recorded_records_sums_the_file_groups_and_refuses_an_unreadable_master():
    """``recorded_records``: galaxies per output snapshot, the ``TotHalosPerSnap`` of every
    ``File`` group summed; a group without the attribute and a master with no snapshot group are
    refused."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        assert _leg_run(root, "two", {1: (3,), 2: (2, 1)}).recorded_records() == {1: 3, 2: 3}
        bare = _leg_run(root, "bare", {1: (3,)})
        with h5py.File(bare.master, "r+") as master:
            del master["Snap001/File0"].attrs["TotHalosPerSnap"]
        refusal = refusal_message(bare.recorded_records)
        assert "Snap001/File0 has no TotHalosPerSnap" in refusal, refusal
        refusal = refusal_message(_leg_run(root, "none", {}).recorded_records)
        assert "no Snap### groups" in refusal, refusal


def _comparator_leg(root: Path, status: int, stdout: str, vertical: dict, horizontal: dict):
    """The verdict and the failure text of one ``leg()`` of a gate whose runs have the recorded
    ``vertical`` and ``horizontal`` counts and whose comparator exits ``status`` printing
    ``stdout``; only the runs and the comparator are stubbed."""
    gate = ParityGate(GatePackage(**CONVERTED_PAIR))
    gate.done = {"builds"}
    runs = {
        gate.package.vertical: _leg_run(root, "vertical", vertical),
        gate.package.horizontal: _leg_run(root, "horizontal", horizontal),
    }
    with contextlib.ExitStack() as stack:
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        stack.enter_context(
            mock.patch.object(
                gate, "execute_run", lambda model, simulation, scheme: runs[simulation]
            )
        )
        stack.enter_context(mock.patch.object(gate, "assert_recorded_file_ranges"))
        stack.enter_context(
            mock.patch.object(ParityGate, "structural_preflight", staticmethod(lambda v, h: FIELDS))
        )
        stack.enter_context(
            mock.patch.object(gate, "run_comparator", lambda leg, v, h: (status, stdout))
        )
        try:
            gate.leg("halos-only", "fixed")
        except AssertionError as error:
            return gate, str(error)
    return gate, ""


def test_a_parity_leg_passes_only_when_the_comparator_and_the_records_agree():
    """``parity_leg`` through ``leg()``: the good case passes; a comparator exit status of 1, 2 or
    3, an exit of 0 without a PASSED line, a PASSED line whose galaxy, snapshot or field count
    disagrees with the runs' records, and per-snapshot counts that differ between the two runs
    each give a FAIL verdict naming the cause; ``stage_leg_verdicts`` fails on an absent leg."""
    counts = {1: (3,), 2: (2,)}
    good = "\n" + _passed(5, 2, FIELDS)
    cases = [
        ("good", 0, good, counts, counts, None),
        ("comparator exit 1", 1, "", counts, counts, "(exit 1)"),
        ("comparator exit 2", 2, "", counts, counts, "(exit 2:"),
        ("comparator exit 3", 3, "", counts, counts, "(exit 3:"),
        ("exit 0 without a PASSED line", 0, "no summary\n", counts, counts, "without a PASSED"),
        (
            "PASSED galaxy count differs",
            0,
            _passed(6, 2, FIELDS),
            counts,
            counts,
            "compared 6 galaxies",
        ),
        (
            "PASSED snapshot count differs",
            0,
            _passed(5, 3, FIELDS),
            counts,
            counts,
            "over 3 snapshots",
        ),
        ("PASSED field count differs", 0, _passed(5, 2, FIELDS + 1), counts, counts, "in 4 fields"),
        (
            "per-snapshot counts differ between the runs",
            0,
            good,
            counts,
            {1: (3,), 2: (1,)},
            "different galaxy counts per output snapshot",
        ),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        for number, (case, status, stdout, vertical, horizontal, problem) in enumerate(cases):
            gate, error = _comparator_leg(
                Path(tmp) / str(number), status, stdout, vertical, horizontal
            )
            verdict = gate.verdicts[("halos-only", "fixed")]
            if problem is None:
                assert (verdict, error) == ("PASS", ""), f"{case}: {verdict}, {error}"
            else:
                assert verdict.startswith("FAIL: ") and problem in error, f"{case}: {verdict}"
    gate = ParityGate(GatePackage(**CONVERTED_PAIR))
    gate.verdicts = {("halos-only", "fixed"): "PASS", ("halos-only", "dynamic"): "PASS"}
    with contextlib.redirect_stdout(io.StringIO()):
        gate.stage_leg_verdicts()
        del gate.verdicts[("halos-only", "dynamic")]
        refusal = refusal_message(gate.stage_leg_verdicts)
    assert "1 of 2 parity leg(s) did not pass: halos-only/dynamic" in refusal, refusal


if __name__ == "__main__":
    sys.exit(
        run_test_suite(
            [
                test_dynamic_variant_adds_one_line_and_never_a_second_scheme,
                test_fixed_variant_returns_a_file_declaring_no_scheme_as_it_is,
                test_a_file_declaring_dynamic_runs_as_it_is_dynamic_and_set_to_fixed_otherwise,
                test_a_file_declaring_fixed_runs_as_it_is_fixed_and_set_to_dynamic_otherwise,
                test_both_variants_refuse_an_unknown_scheme,
                test_both_variants_refuse_a_doubled_scheme_line,
                test_both_variants_refuse_a_parsed_key_with_no_plain_line,
                test_both_variants_refuse_a_plain_line_with_no_top_level_key,
                test_reference_identity_legs_take_their_run_files_through_the_two_variants,
                test_parity_gate_legs_take_their_run_files_through_the_two_variants,
                test_range_override_rewrites_only_the_range_keys,
                test_horizontal_diff_accepts_two_keys_and_rejects_a_third,
                test_horizontal_diff_admits_the_dataset_override_keys_only_with_an_override,
                test_manifest_inventory_proves_a_two_file_conversion,
                test_a_named_dataset_is_used_by_every_stage,
                test_vertical_dataset_variant_adds_three_keys_and_refuses_an_input_section,
                test_dataset_variants_write_paths_that_yaml_would_otherwise_split,
                test_a_named_vertical_dataset_is_used_by_every_stage,
                test_run_files_diff_against_the_committed_vertical_file_only_with_a_vertical_dataset,
                test_header_source_format_is_pinned_apart_from_the_tree_type,
                test_the_vertical_manifest_proves_the_inventory,
                test_remove_tree_retries_once_then_refuses_a_tree_that_remains,
                test_compare_outputs_checks_galaxy_bytes_created_rows_row_order_and_partitions,
                test_a_schema_differing_only_in_its_build_digest_is_provenance_not_a_difference,
                test_identical_schemas_need_no_label_and_a_pinned_hook_keeps_its_own_verdict,
                test_runtime_tree_differences_reports_tracked_and_untracked_edits_unless_exempt,
                test_assert_own_worktree_accepts_only_a_registered_linked_worktree_under_the_root,
                test_build_flag_check_reads_the_makefile_mode_markers,
                test_worktree_root_lock_refuses_a_second_holder,
                test_point_output_at_replaces_only_its_own_symlink,
                test_comparator_pass_line_is_matched_for_the_default_pairing_only,
                test_snapshot_coverage_requires_exactly_the_requested_nonempty_snapshots,
                test_the_recorded_timestep_scheme_must_be_the_legs,
                test_recorded_records_sums_the_file_groups_and_refuses_an_unreadable_master,
                test_a_parity_leg_passes_only_when_the_comparator_and_the_records_agree,
            ],
            "Parity-gate run-file helpers (test_parity_gate_helpers.py)",
        )
    )
