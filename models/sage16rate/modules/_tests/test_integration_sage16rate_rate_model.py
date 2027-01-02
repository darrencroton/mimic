#!/usr/bin/env python3
"""
sage16rate as a whole: what a rate model promises

All cases but the last run the shipped pipeline and parameters on one mini-Millennium tree file,
with every snapshot written, and check a property that no single module can show alone:
conservation, independence of module order, purity of the laws, and an answer that settles as the
integrator's tolerance tightens. Runs are shared between them. The last reads the shipped run files.

Test cases:
  - test_rate_module_order_does_not_matter: the six rate modules in the shipped and in the
    reversed order give bit-identical galaxy fields in every snapshot
  - test_purity_probe_changes_nothing: a run with check_purity succeeds and its output is
    bit-identical to the run without it
  - test_tighter_tolerance_settles: the summed stellar and cold mass agree better between the two
    tighter of three relative tolerances than between the two looser
  - test_reservoirs_and_tracers_stay_in_bounds: in every snapshot no reservoir or tracer is
    negative or not finite, and no tracer exceeds its parent beyond rounding
  - test_baryons_are_conserved: the run passes the core's ledger, no module declares a change to
    baryons, and none is counted
  - test_run_files_allow_200_retries: every shipped run file sets max_rejections_per_step to 200
    and no other integration setting

Run (from the repository root, after `make MODEL=sage16rate SIMULATION=mini-millennium`):
  MODEL=sage16rate SIMULATION=mini-millennium python3 \\
    models/sage16rate/modules/_tests/test_integration_sage16rate_rate_model.py
"""

import sys
from pathlib import Path

import numpy as np
import yaml

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "tests"))
from framework import (  # noqa: E402
    MIMIC_EXE,
    SharedRuns,
    TestSkipped,
    run_test_suite,
    shipped_run_file,
)

PACKAGE = REPO_ROOT / "models" / "sage16rate"
RATE_PHASE = "flows"
RUNS = SharedRuns()

# A tracer may stand above its parent by rounding only: this fraction of the parent, plus this
# mass in code units (1e10 Msun/h)
TRACER_RTOL = 1e-12
TRACER_ATOL = 1e-14

# The integration settings of every shipped run file: the retries that ejection from a halo that has
# only begun to fill can need (test_unit_sage16rate_rate_phase.c)
RUN_FILE_INTEGRATION = {"max_rejections_per_step": 200}


def shipped_pipeline():
    """Return (phase_config, parameters, SubSteps) as the shipped run file declares them."""
    with open(shipped_run_file()) as handle:
        config = yaml.safe_load(handle)
    modules = config["modules"]

    def entries(items):
        return [pair for item in items for pair in item.items()]

    phases = {"pre_timestep": entries(modules["pre_timestep"])}
    for name, items in modules["phases"].items():
        phases[name] = entries(items)
    phases["post_timestep"] = entries(modules["post_timestep"])
    return phases, modules["parameters"], config["SubSteps"]


def package_run(name, reverse_rate_modules=False, rate_integration=None):
    """
    Run (once) the shipped package on one tree file and assert a clean exit.

    Args:
        name (str): Name of the configuration, shared between cases
        reverse_rate_modules (bool): List the rate phase's modules in reverse order
        rate_integration (dict): The modules.rate_integration section, when not the default
    """
    if not MIMIC_EXE.exists():
        raise TestSkipped("Mimic not built")
    try:
        import h5py  # noqa: F401
    except ImportError:
        raise TestSkipped("h5py not available") from None

    phases, parameters, substeps = shipped_pipeline()
    if reverse_rate_modules:
        phases[RATE_PHASE] = phases[RATE_PHASE][::-1]
    run = RUNS.run(
        name,
        phase_config=phases,
        model_params=parameters,
        substeps=substeps,
        output_format="hdf5",
        snapshot_list=[],
        first_file=0,
        last_file=0,
        rate_integration=rate_integration,
    )
    assert run.returncode == 0, f"Mimic should execute successfully\nSTDERR: {run.stderr}"
    return run


def snapshots(run):
    """Return {snapshot group name: galaxy table} for every snapshot of a run's output."""
    import h5py

    with h5py.File(run.output_dir / "model_000.hdf5", "r") as handle:
        tables = {
            name: handle[name]["Galaxies"][:] for name in handle.keys() if name.startswith("Snap")
        }
    assert len(tables) > 1, "every snapshot should be written"
    assert sum(len(table) for table in tables.values()) > 0, "the run should hold galaxies"
    return tables


def rate_record(run):
    """Return (attributes, step totals, declared changes) from the run's RateIntegration record."""
    import h5py

    def text(value):
        value = np.asarray(value).item()
        return value.decode() if isinstance(value, bytes) else value

    with h5py.File(run.output_dir / "model.hdf5", "r") as handle:
        group = handle["RunProperties/RateIntegration"]
        attributes = {key: text(value) for key, value in group.attrs.items() if key != "method"}
        totals = group["StepTotals"][0]
        changes = {
            text(row["total"]): int(row["count"]) for row in group["DeclaredDiscreteChanges"][:]
        }
    return attributes, totals, changes


def assert_bit_identical(first, second):
    """Assert two runs wrote the same snapshots, fields and bytes."""
    a, b = snapshots(first), snapshots(second)
    assert sorted(a) == sorted(b), "the two runs should write the same snapshots"
    differing = []
    for name in sorted(a):
        assert a[name].dtype == b[name].dtype, f"{name}: the output fields differ"
        assert len(a[name]) == len(b[name]), f"{name}: the number of galaxies differs"
        differing += [
            f"{name}/{field}"
            for field in a[name].dtype.names
            if a[name][field].tobytes() != b[name][field].tobytes()
        ]
    assert not differing, f"fields differ: {differing[:20]}"


def reservoir_properties():
    """Return (reservoir names, {tracer name: parent name}) as the model's metadata declares."""
    with open(PACKAGE / "model_properties.yaml") as handle:
        properties = yaml.safe_load(handle)["galaxy_properties"]
    declared = {p["name"]: p["reservoir"] for p in properties if "reservoir" in p}
    reservoirs = [name for name, kind in declared.items() if kind["kind"] == "reservoir"]
    tracers = {name: kind["parent"] for name, kind in declared.items() if kind["kind"] == "tracer"}
    assert reservoirs and tracers, "the package should declare reservoirs and tracers"
    return reservoirs, tracers


def test_rate_module_order_does_not_matter():
    """Reversing the six rate modules changes no bit of any galaxy field in any snapshot.

    This guards a property of the core, which integrates the declared transfers of a rate phase
    together in a canonical order: no change in this package can easily break it.
    """
    phases = shipped_pipeline()[0]
    assert len(phases[RATE_PHASE]) == 6, "the rate phase should hold the six rate modules"
    assert_bit_identical(package_run("shipped"), package_run("reversed", True))


def test_purity_probe_changes_nothing():
    """A run that probes every law for hidden state succeeds and writes the same bits."""
    probed = package_run("probed", rate_integration={"check_purity": True})
    assert rate_record(probed)[0]["check_purity"] == "true", "the probe should be on"
    assert_bit_identical(package_run("shipped"), probed)


def test_tighter_tolerance_settles():
    """Tightening the relative tolerance moves the summed stellar and cold mass less and less.

    Three tolerances a decade apart are centred on the default. The two tighter runs must agree
    better than the two looser ones, unless both differences are already below 1e-6 relative. This
    guards a property of the core's error control: no change in this package can easily break it.
    """
    default = package_run("shipped")
    attributes = rate_record(default)[0]
    tolerance = attributes["relative_tolerance"]
    runs = [
        package_run("looser", rate_integration={"relative_tolerance": 10.0 * tolerance}),
        default,
        package_run("tighter", rate_integration={"relative_tolerance": 0.1 * tolerance}),
    ]
    recorded = [rate_record(run)[0]["relative_tolerance"] for run in runs]
    np.testing.assert_allclose(recorded, [10.0 * tolerance, tolerance, 0.1 * tolerance])

    tables = [snapshots(run) for run in runs]
    final = max(tables[1])
    sums = {
        "StellarMass": [t[final]["StellarMass"].sum(dtype=np.float64) for t in tables],
        "ColdGas": [t[final]["ColdGas"].sum(dtype=np.float64) for t in tables],
    }
    sums["StellarMass + ColdGas"] = [
        s + c for s, c in zip(sums["StellarMass"], sums["ColdGas"], strict=True)
    ]

    for name, (looser, middle, tighter) in sums.items():
        coarse = abs(looser - middle) / middle
        fine = abs(middle - tighter) / middle
        print(f"  {name} at {final}: relative differences {coarse:.3e} then {fine:.3e}")
        assert fine < coarse or max(coarse, fine) < 1e-6, f"{name} does not settle"


def test_reservoirs_and_tracers_stay_in_bounds():
    """No reservoir or tracer is negative or not finite, and no tracer exceeds its parent."""
    reservoirs, tracers = reservoir_properties()
    largest_excess = -np.inf
    for name, table in sorted(snapshots(package_run("shipped")).items()):
        for field in reservoirs + list(tracers):
            values = table[field]
            assert np.isfinite(values).all(), f"{name}: {field} is not finite on some rows"
            assert (values >= 0.0).all(), f"{name}: {field} is negative on some rows"
        for tracer, parent in tracers.items():
            excess = table[tracer] - table[parent]
            if len(excess):
                largest_excess = max(largest_excess, excess.max())
            beyond = excess - (TRACER_RTOL * table[parent] + TRACER_ATOL)
            assert (beyond <= 0.0).all(), (
                f"{name}: {tracer} exceeds {parent} on {int((beyond > 0).sum())} rows, "
                f"by up to {excess[beyond > 0].max():.3e}"
            )
    print(f"  largest tracer minus parent over every snapshot: {largest_excess:.3e}")


def test_baryons_are_conserved():
    """The run passes the core's ledger and no module changes the baryons.

    A ledger failure ends the run, so a clean exit with segments integrated passes it. The
    discrete modules that change a conserved total declare it: none declares baryons, and the run
    counts no declared change to them.
    """
    declaring = []
    for info in sorted(PACKAGE.glob("modules/*/module_info.yaml")):
        with open(info) as handle:
            module = yaml.safe_load(handle)["module"]
        if "baryons" in module.get("changes_totals", []):
            declaring.append(module["name"])
    assert not declaring, f"no module should declare a change to baryons: {declaring}"

    _attributes, totals, changes = rate_record(package_run("shipped"))
    assert totals["segments"] > 0, "the rate phase should have integrated something"
    assert "baryons" in changes and "metals" in changes, f"both totals should be listed: {changes}"
    print(f"  declared discrete changes: {changes}")
    assert changes["baryons"] == 0, "no discrete phase may change the baryons"


def test_run_files_allow_200_retries():
    """Every shipped run file holds exactly the settings of RUN_FILE_INTEGRATION."""
    run_files = sorted((PACKAGE / "input").glob("*.yaml"))
    assert len(run_files) == 3, f"the package should ship three run files: {run_files}"
    for run_file in run_files:
        with open(run_file) as handle:
            section = yaml.safe_load(handle)["modules"].get("rate_integration")
        assert section == RUN_FILE_INTEGRATION, f"{run_file.name}: rate_integration is {section}"


def main():
    """Run this file's tests via the shared framework runner."""
    try:
        return run_test_suite(
            [
                test_rate_module_order_does_not_matter,
                test_purity_probe_changes_nothing,
                test_tighter_tolerance_settles,
                test_reservoirs_and_tracers_stay_in_bounds,
                test_baryons_are_conserved,
                test_run_files_allow_200_retries,
            ],
            "sage16rate Rate Model Integration Tests",
        )
    finally:
        RUNS.cleanup()


if __name__ == "__main__":
    sys.exit(main())
