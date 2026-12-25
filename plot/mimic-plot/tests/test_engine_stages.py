#!/usr/bin/env python3
"""Unit tests for the plotting engine's snapshot and evolution stages against a stub registry.

Covers: the evolution stage returns at once, without reading any snapshot or exiting, when no
registered evolution figure is selected (an empty EVOLUTION_PLOTS, or --plots naming only other
figures), still reads snapshots when an evolution figure is selected, and the snapshot stage
hands each figure the snapshot's redshift in metadata and returns without reading when no
snapshot figure is selected, and --exclude removes figures from both stages (composing with
--plots) while unknown plot names in --plots or --exclude, or an empty --plots, are fatal; a figure
that raises is reported, the others still run and the exit status is 1; --snapshot 0 selects
snapshot 0; and a partition that cannot be read ends either stage with status 1. Needs no Mimic
output.
"""

import contextlib
import importlib.util
import io
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np

HERE = Path(__file__).resolve().parent
MIMIC_PLOT_DIR = HERE.parent
REPO_ROOT = HERE.parent.parent.parent
sys.path.insert(0, str(MIMIC_PLOT_DIR))
sys.path.insert(0, str(REPO_ROOT / "tests"))

from framework import run_test_suite


class SnapshotsRead(Exception):
    """Raised by the stub mapper: the stage went on to read snapshots."""


class StubParams:
    """The slice of the engine's parameter object the stages use."""

    def __init__(self, values):
        self.params = dict(values)

    def __getitem__(self, key):
        return self.params[key]

    def get(self, key, default=None):
        return self.params.get(key, default)


class StubMapper:
    """Snapshot/redshift mapper for one snapshot (49) at z = 0.25."""

    def __init__(self, *_args):
        self.snapshots = [49]

    def get_redshift(self, snapshot):
        assert snapshot == 49
        return 0.25

    def get_redshift_str(self, snapshot):
        return "_z0.250"


class RaisingMapper:
    """Mapper whose construction fails the test: the stage reached its snapshot reads."""

    def __init__(self, *_args):
        raise SnapshotsRead()


def load_engine():
    """Import mimic-plot.py afresh, whose filename is not importable by name."""
    spec = importlib.util.spec_from_file_location(
        "mimic_plot_stages", MIMIC_PLOT_DIR / "mimic-plot.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_args(**overrides):
    values = dict(
        quiet=False,
        verbose=False,
        all_snapshots=False,
        snapshot=None,
        first_file=None,
        last_file=None,
        param_file="stub.yaml",
        evolution_plots=True,
        format=".png",
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def run_evolution_stage(engine, selected_plots=None, **args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        result = engine.generate_evolution_plots(
            StubParams({"OutputDir": "unused"}), make_args(**args), "unused", selected_plots
        )
    return result, out.getvalue()


def test_empty_evolution_registry_returns_without_reading_or_exiting():
    """A registry with no evolution figures (a one-epoch run) is not an error."""
    engine = load_engine()
    engine.EVOLUTION_PLOTS = []
    engine.SnapshotRedshiftMapper = RaisingMapper
    result, text = run_evolution_stage(engine)
    assert result == ([], {}), f"Expected empty results, got {result}"
    assert "No evolution plots" in text, f"Expected a one-line notice, got {text!r}"


def test_quiet_run_prints_no_notice():
    """--quiet suppresses the skip notice."""
    engine = load_engine()
    engine.EVOLUTION_PLOTS = []
    engine.SnapshotRedshiftMapper = RaisingMapper
    result, text = run_evolution_stage(engine, quiet=True)
    assert result == ([], {})
    assert text == "", f"Quiet output should be empty, got {text!r}"


def test_selection_naming_only_snapshot_figures_skips_the_evolution_stage():
    """--plots=<snapshot figure> must not read every snapshot to draw nothing."""
    engine = load_engine()
    engine.EVOLUTION_PLOTS = ["stub_evolution"]
    engine.PROFILE_PLOTS = {"snapshot": None, "evolution": None}
    engine.importlib = SimpleNamespace(
        import_module=lambda _name: SimpleNamespace(plot=lambda **_kwargs: (None, "stub"))
    )
    engine.SnapshotRedshiftMapper = RaisingMapper
    result, _text = run_evolution_stage(engine, selected_plots=["halo_mass_function"])
    assert result == ([], {})


def test_selected_evolution_figure_still_reads_snapshots():
    """Positive control: a registered, selected evolution figure reaches the snapshot reads."""
    engine = load_engine()
    engine.EVOLUTION_PLOTS = ["stub_evolution"]
    engine.PROFILE_PLOTS = {"snapshot": None, "evolution": None}
    engine.importlib = SimpleNamespace(
        import_module=lambda _name: SimpleNamespace(plot=lambda **_kwargs: (None, "stub"))
    )
    engine.SnapshotRedshiftMapper = RaisingMapper
    for selected in (None, ["stub_evolution"]):
        try:
            run_evolution_stage(engine, selected_plots=selected)
        except SnapshotsRead:
            continue
        raise AssertionError(f"selected_plots={selected}: the stage did not reach the reads")


def test_snapshot_stage_passes_the_redshift_to_figures():
    """Snapshot figures receive metadata['redshift'] mapped from the snapshot, as evolution does."""
    engine = load_engine()
    seen = {}

    def stub_plot(galaxies, volume, metadata, **_kwargs):
        seen.update(metadata)
        return "stub.png", None

    engine.SNAPSHOT_PLOTS = ["stub_snapshot"]
    engine.PLOT_REQUIREMENTS = {}
    engine.SnapshotRedshiftMapper = StubMapper
    engine.get_available_plot_modules = lambda *_args: {"stub_snapshot": stub_plot}
    engine.read_data = lambda **_kwargs: (np.zeros(1), 1.0e6, {"hubble_h": 0.7})
    params = StubParams(
        {
            "OutputDir": "unused",
            "OutputFileBaseName": "stub",
            "LastSnapshotNr": 49,
            "FirstFile": 0,
            "LastFile": 0,
        }
    )
    with contextlib.redirect_stdout(io.StringIO()):
        created, skipped, available = engine.generate_snapshot_plots(
            params, make_args(), "unused", None
        )
    assert available and created == ["stub.png"] and skipped == {}
    assert seen.get("redshift") == 0.25, f"metadata redshift was {seen.get('redshift')}"
    assert seen.get("hubble_h") == 0.7, "The reader's own metadata must be kept"


def stub_registry(engine):
    """Give the engine a two-snapshot-figure, one-evolution-figure registry."""
    engine.SNAPSHOT_PLOTS = ["stub_a", "stub_b"]
    engine.EVOLUTION_PLOTS = ["stub_evolution"]


def run_snapshot_figures(engine, selected_plots):
    """Run the stub snapshot figures through the shared filter; return the names that ran."""
    ran = []

    def make_figure(name):
        def figure(**_kwargs):
            ran.append(name)
            return f"{name}.png", None

        return figure

    modules = {name: make_figure(name) for name in engine.SNAPSHOT_PLOTS}
    with contextlib.redirect_stdout(io.StringIO()):
        engine.run_plot_modules(modules, selected_plots, None, {}, "plot(s)", make_args())
    return ran


def test_exclude_removes_a_figure_from_the_stage():
    """--exclude alone runs every registered figure except the named one."""
    engine = load_engine()
    stub_registry(engine)
    selected, excluded = engine.resolve_plot_selection("all", " stub_b, ")
    assert excluded == ["stub_b"], f"Expected the stripped name only, got {excluded}"
    assert run_snapshot_figures(engine, selected) == ["stub_a"]


def test_exclude_composes_with_plots():
    """--plots picks the candidates and --exclude then removes from them."""
    engine = load_engine()
    stub_registry(engine)
    selected, _excluded = engine.resolve_plot_selection("stub_a,stub_b", "stub_b")
    assert run_snapshot_figures(engine, selected) == ["stub_a"]
    # Excluding every candidate selects nothing; it must not fall back to running everything.
    selected, _excluded = engine.resolve_plot_selection("stub_b", "stub_b")
    assert selected == [] and run_snapshot_figures(engine, selected) == []


def test_unknown_plot_name_is_fatal_and_named():
    """An unregistered name in --plots or --exclude exits non-zero and says which."""
    engine = load_engine()
    stub_registry(engine)
    for plots, exclude, flag in (
        ("all", "stub_typo", "--exclude"),
        ("stub_typo", None, "--plots"),
        (",", None, "--plots"),
    ):
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                engine.resolve_plot_selection(plots, exclude)
        except SystemExit as exit_info:
            assert exit_info.code == 1, f"{flag}: exit code {exit_info.code}"
        else:
            raise AssertionError(f"{flag}: an unknown plot name did not exit")
        text = out.getvalue()
        assert flag in text, f"{flag}: error did not name the flag: {text!r}"
        assert plots == "," or "stub_typo" in text, f"{flag}: error did not name it: {text!r}"
        assert "stub_a" in text, f"{flag}: error did not list the valid plots: {text!r}"


def test_excluding_every_evolution_figure_skips_the_evolution_stage():
    """With every evolution figure excluded the stage returns before reading any snapshot."""
    engine = load_engine()
    stub_registry(engine)
    engine.PROFILE_PLOTS = {"snapshot": None, "evolution": None}
    engine.importlib = SimpleNamespace(
        import_module=lambda _name: SimpleNamespace(plot=lambda **_kwargs: (None, "stub"))
    )
    engine.SnapshotRedshiftMapper = RaisingMapper
    selected, _excluded = engine.resolve_plot_selection("all", "stub_evolution")
    result, _text = run_evolution_stage(engine, selected_plots=selected)
    assert result == ([], {})


def test_snapshot_stage_with_no_selected_figure_returns_without_reading():
    """With every snapshot figure deselected the stage never maps a snapshot or reads data."""
    engine = load_engine()
    stub_registry(engine)
    engine.get_available_plot_modules = lambda *_args: {"stub_a": None, "stub_b": None}
    engine.SnapshotRedshiftMapper = RaisingMapper

    def read_data(**_kwargs):
        raise AssertionError("The snapshot stage read data with no figure selected")

    engine.read_data = read_data
    selected, _excluded = engine.resolve_plot_selection("all", "stub_a,stub_b")
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        result = engine.generate_snapshot_plots(StubParams({}), make_args(), "unused", selected)
    assert result == ([], {}, False), f"Expected an empty result, got {result}"
    assert "No snapshot plots" in out.getvalue(), f"Expected a notice, got {out.getvalue()!r}"


def test_a_figure_that_raises_fails_the_run_after_the_others():
    """Even with --quiet the failure is on stderr and in the summary, and the exit status is 1."""
    engine = load_engine()
    ran = []

    def bad(**_kwargs):
        raise KeyError("boom")

    def good(**_kwargs):
        ran.append("good")
        return "good.png", None

    def stage(_params, args, _output_dir, _selected):
        modules = {"bad": bad, "good": good}
        return (*engine.run_plot_modules(modules, None, None, {}, "plot(s)", args), True)

    engine.parse_arguments = lambda: make_args(
        quiet=True, snapshot_plots=True, evolution_plots=False, plots="all", exclude=None
    )
    engine.load_and_validate_config = lambda _args: None
    engine.resolve_plot_selection = lambda *_args: (None, [])
    engine.resolve_paths = lambda *_args: "unused"
    engine.generate_snapshot_plots = stage
    out, err = io.StringIO(), io.StringIO()
    code = None
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            engine.main()
    except SystemExit as exit_info:
        code = exit_info.code
    assert code == 1, f"exit status {code}"
    assert ran == ["good"], "the figure after the failing one did not run"
    assert "Error generating bad: KeyError" in err.getvalue(), f"stderr: {err.getvalue()!r}"
    assert "Failed plots    : 1 (bad)" in out.getvalue(), f"summary: {out.getvalue()!r}"


class TwoSnapshotMapper:
    """Mapper for snapshots 0 and 1."""

    def __init__(self, *_args):
        self.snapshots = [0, 1]

    def get_redshift(self, snapshot):
        return 1.0 - snapshot

    def get_redshift_str(self, snapshot):
        return f"_z{1.0 - snapshot:.3f}"

    def get_model_file_path(self, snapshot, file_num):
        return f"model_snap{snapshot}_{file_num}"

    def get_evolution_snapshots(self):
        return [0, 1]


def stage_engine():
    """An engine with one stub figure of each kind over TwoSnapshotMapper."""
    engine = load_engine()
    engine.SNAPSHOT_PLOTS = ["stub"]
    engine.EVOLUTION_PLOTS = ["stub"]
    engine.PLOT_REQUIREMENTS = {}
    engine.PROFILE_PLOTS = {"snapshot": None, "evolution": None}
    engine.get_available_plot_modules = lambda *_args: {"stub": lambda **_kw: ("stub.png", None)}
    engine.SnapshotRedshiftMapper = TwoSnapshotMapper
    return engine


STAGE_PARAMS = {
    "OutputDir": "unused",
    "OutputFileBaseName": "model",
    "LastSnapshotNr": 1,
    "FirstFile": 0,
    "LastFile": 0,
    "NumSimulationTreeFiles": 1,
}


def test_snapshot_zero_is_a_snapshot():
    """--snapshot 0 reads snapshot 0 alone, in both stages."""
    for name, file_base in (
        ("generate_snapshot_plots", "model_z1.000"),
        ("generate_evolution_plots", "model_snap0"),
    ):
        engine = stage_engine()
        read = []

        def read_data(read=read, **kwargs):
            read.append(Path(kwargs["model_path"]).name)
            return np.zeros(1), 1.0, {}

        engine.read_data = read_data
        with contextlib.redirect_stdout(io.StringIO()):
            getattr(engine, name)(StubParams(STAGE_PARAMS), make_args(snapshot=0), "unused", None)
        assert read == [file_base], f"{name} read {read}"


def test_an_unreadable_partition_ends_either_stage():
    """It is not missing data to skip, even when the other kind of plot was also asked for."""
    for name in ("generate_snapshot_plots", "generate_evolution_plots"):
        engine = stage_engine()

        def read_data(engine=engine, **_kwargs):
            raise engine.PartitionReadError("model_0: short read")

        engine.read_data = read_data
        out = io.StringIO()
        code = None
        try:
            with contextlib.redirect_stdout(out):
                getattr(engine, name)(StubParams(STAGE_PARAMS), make_args(), "unused", None)
        except SystemExit as exit_info:
            code = exit_info.code
        assert code == 1, f"{name}: exit status {code}"
        assert "model_0: short read" in out.getvalue(), f"{name}: {out.getvalue()!r}"


def main():
    """Run this file's tests via the shared framework runner."""
    return run_test_suite(
        [
            test_empty_evolution_registry_returns_without_reading_or_exiting,
            test_quiet_run_prints_no_notice,
            test_selection_naming_only_snapshot_figures_skips_the_evolution_stage,
            test_selected_evolution_figure_still_reads_snapshots,
            test_snapshot_stage_passes_the_redshift_to_figures,
            test_exclude_removes_a_figure_from_the_stage,
            test_exclude_composes_with_plots,
            test_unknown_plot_name_is_fatal_and_named,
            test_excluding_every_evolution_figure_skips_the_evolution_stage,
            test_snapshot_stage_with_no_selected_figure_returns_without_reading,
            test_a_figure_that_raises_fails_the_run_after_the_others,
            test_snapshot_zero_is_a_snapshot,
            test_an_unreadable_partition_ends_either_stage,
        ],
        "Engine snapshot and evolution stages (test_engine_stages.py)",
    )


if __name__ == "__main__":
    sys.exit(main())
