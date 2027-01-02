#!/usr/bin/env python3
"""
Immediate merger event consumer integration tests.

Validates the production runtime chain:
sage26rate_resolve_mergers_and_disruption -> module_emit_event() -> process_per_event consumers,
the written merger timestamps (SAGE26's lookback times times UnitTime_in_Megayears, the
never-merged -1 included), and the bound SAGE26's arithmetic puts on the merger
transaction's bulge writes.

Test cases:
  - test_quasar_consumer_receives_merger_events: removing the quasar consumer removes
    merger-driven black-hole growth (base run against the no-quasar run)
  - test_starburst_consumer_receives_merger_events: removing the burst consumer removes
    merger-driven bulge growth and burst star formation (base run against the no-burst run)
  - test_merger_bulge_bound: BulgeMass <= StellarMass exactly on the bound run
  - test_written_merger_timestamps: the written timestamps on the bound run are float(t * factor)
    for a substep midpoint lookback time t

Each of the four configurations (base, no quasar, no burst, bound) runs once and is shared
between the cases that read it.
"""

import sys
from pathlib import Path

import numpy as np
import yaml
from scipy.integrate import quad

# Add tests directory to path to import framework
# This test is one level deeper than models/sage26rate/modules/_tests/ so needs 5 parent hops
REPO_ROOT = Path(__file__).parent.parent.parent.parent.parent.parent
sys.path.insert(0, str(REPO_ROOT / "tests"))

from framework import (
    MIMIC_EXE,
    SharedRuns,
    TestSkipped,
    load_binary_halos,
    run_test_suite,
)

MERGER_MODEL_PARAMS = {
    "GlobalBaryonFraction": 0.17,
    "Reionization_z0": 8.0,
    "Reionization_zr": 7.0,
    "SfrEfficiency": 0.05,
    "EnhancedSFEfficiency": 0.2,
    "FFBMaxMassLoading": 4.0,
    "StarFormingDiskFactor": 3.0,
    "EnergySN": 1.0e51,
    "EtaSN": 5.0e-3,
    "FeedbackReheatingEpsilon": 3.0,
    "FeedbackEjectionEfficiency": 0.3,
    "ReIncorporationFactor": 0.15,
    "MShockMsun": 6.0e11,
    "RadioModeEfficiency": 0.08,
    "BlackHoleGrowthRate": 0.015,
    "QuasarModeEfficiency": 0.005,
    "RecycleFraction": 0.43,
    "Yield": 0.025,
    "FracZleaveDisk": 0.0,
    "ThresholdMajorMerger": 0.3,
    "ThresholdSatDisruption": 1.0,
}

PRE_TIMESTEP_PHASE = [
    ("sage26rate_reionization", "process_full_halo"),
    ("sage26rate_determine_regime", "process_full_halo"),
    ("sage26rate_prepare_infall_budget", "process_full_halo"),
    ("sage26rate_set_disk_scale_radius", "process_full_halo"),
    ("sage26rate_initialise_merger_clock", "process_full_halo"),
]

FLOWS_PHASE = [
    ("sage26rate_infall", "process_rates"),
    ("sage26rate_reincorporation", "process_rates"),
    ("sage26rate_stripping", "process_rates"),
    ("sage26rate_cooling", "process_rates"),
    ("sage26rate_star_formation", "process_rates"),
]

GALAXY_PHYSICS_MODULES = [
    ("sage26rate_disk_instability", "process_by_galaxy"),
    ("sage26rate_quasar_mode", "process_by_galaxy"),
    ("sage26rate_starburst_feedback", "process_by_galaxy"),
]


def build_phase_config(quasar_consumer=True, starburst_consumer=True, galaxy_physics=None):
    """Build the smallest deterministic pipeline that exercises merger events."""
    satellite_mergers = [("sage26rate_resolve_mergers_and_disruption", "process_full_halo")]
    if quasar_consumer:
        satellite_mergers.append(("sage26rate_quasar_mode", "process_per_event"))
    if starburst_consumer:
        satellite_mergers.append(("sage26rate_starburst_feedback", "process_per_event"))

    return {
        "pre_timestep": PRE_TIMESTEP_PHASE,
        "heating_before_flows": [("sage26rate_remember_heating", "process_by_galaxy")],
        "flows": FLOWS_PHASE,
        "heating_after_flows": [("sage26rate_remember_heating", "process_by_galaxy")],
        "galaxy_physics": GALAXY_PHYSICS_MODULES if galaxy_physics is None else galaxy_physics,
        "satellite_mergers": satellite_mergers,
        "post_timestep": [],
    }


RUNS = SharedRuns()

# How long ago, in Myr/h as the timestamps are written, a recent merger happened at most: within the
# last two snapshot intervals of mini-Millennium, which are 192 and 201 Myr/h long
RECENT_MERGER_MYR_PER_H = 300.0


def merger_run(name, phase_config, model_params=MERGER_MODEL_PARAMS):
    """Return the shared run `name` of `model_params`, asserting it succeeded

    Skips the calling case when Mimic is not built.
    """
    if not MIMIC_EXE.exists():
        raise TestSkipped("Mimic not built")
    run = RUNS.run(name, phase_config=phase_config, model_params=model_params)
    assert run.returncode == 0, f"the {name} pipeline should succeed\nSTDERR: {run.stderr}"
    return run


def load_output_halos(output_dir):
    """Load the single-snapshot binary output for a test run."""
    output_file = output_dir / "model_z0.000_0"
    halos, _ = load_binary_halos(output_file)
    return halos


def merger_remnant_mask(halos):
    """Select galaxies that recorded a merger in the current run."""
    return (halos["TimeOfLastMinorMerger"] > 0.0) | (halos["TimeOfLastMajorMerger"] > 0.0)


def common_merger_field_values(halos_a, halos_b, field_name):
    """Return aligned field values for merger remnants present in both outputs."""
    subset_a = halos_a[merger_remnant_mask(halos_a)]
    subset_b = halos_b[merger_remnant_mask(halos_b)]

    order_a = np.argsort(subset_a["UniqueGalaxyID"])
    order_b = np.argsort(subset_b["UniqueGalaxyID"])

    ids_a = subset_a["UniqueGalaxyID"][order_a]
    ids_b = subset_b["UniqueGalaxyID"][order_b]

    common_ids, idx_a, idx_b = np.intersect1d(ids_a, ids_b, return_indices=True)

    values_a = subset_a[field_name][order_a][idx_a]
    values_b = subset_b[field_name][order_b][idx_b]
    return common_ids, values_a, values_b


# The merger-bound pipeline: the supply, cooling and disk star formation of the base
# pipeline, without the disk instability and without any burst (no process_by_galaxy
# quasar or burst, no merger-event burst consumer), so the merger transaction's own
# writes are the only bulge writes. The quasar consumer stays (it writes no stars).
BOUND_GALAXY_PHYSICS_MODULES = [
    module
    for module in GALAXY_PHYSICS_MODULES
    if module[0]
    not in (
        "sage26rate_disk_instability",
        "sage26rate_quasar_mode",
        "sage26rate_starburst_feedback",
    )
]

# The four run configurations, one launch each
BASE_PHASES = build_phase_config()
NO_QUASAR_PHASES = build_phase_config(quasar_consumer=False)
NO_STARBURST_PHASES = build_phase_config(starburst_consumer=False)
BOUND_PHASES = build_phase_config(
    starburst_consumer=False, galaxy_physics=BOUND_GALAXY_PHYSICS_MODULES
)
# Mimic refuses a parameter no configured module reads: the metal-yield keys belong to modules
# this pipeline omits or never had (the burst module, the metal yield of the disk)
BOUND_MODEL_PARAMS = {
    name: value
    for name, value in MERGER_MODEL_PARAMS.items()
    if name not in ("Yield", "FracZleaveDisk")
}

# SAGE26's never-merged timestamp, -1
NEVER_MERGED = -1.0


def unit_time_in_megayears():
    """Mimic's UnitTime_in_Megayears, formed as the core forms it

    UnitTime_in_s = UnitLength_in_cm / UnitVelocity_in_cm_per_s, divided by
    SEC_PER_MEGAYEAR (src/module_system/physical_constants.h), in double precision, the
    same operations as SAGE26's set_units. Mimic's reference units are fixed
    (src/core/core_properties.yaml reference_units).
    """
    unit_length_in_cm = 3.08568e24
    unit_velocity_in_cm_per_s = 1.0e5
    sec_per_megayear = 3.155e13
    return (unit_length_in_cm / unit_velocity_in_cm_per_s) / sec_per_megayear


def substep_event_times(param_file):
    """Every substep midpoint lookback time of the run, in code units

    Mimic's event time is Age[SnapNum] - (step + 0.5) * dT / SubSteps, with Age the
    lookback time to each snapshot (the resolver's pass) and
    dT the interval back to the progenitor's snapshot. Returns the midpoints of every
    interval of up to five snapshots, enough for any progenitor gap of these trees.
    """
    with open(param_file) as handle:
        params = yaml.safe_load(handle)
    substeps = int(params.get("SubSteps", 1))
    with open(params["simulation"]["config"]) as handle:
        simulation = yaml.safe_load(handle)
    cosmology = simulation["simulation"]["cosmology"]
    omega = float(cosmology["omega_matter"])
    omega_lambda = float(cosmology["omega_lambda"])
    a_list = Path(simulation["input"]["snapshot_list_file"])
    if not a_list.is_absolute():
        a_list = REPO_ROOT / a_list
    scale_factors = [float(line) for line in a_list.read_text().split() if line.strip()]
    hubble = 3.2407789e-18 * 3.08568e24 / 1.0e5

    def lookback(a):
        integrand = lambda x: 1.0 / np.sqrt(
            omega / x + (1 - omega - omega_lambda) + omega_lambda * x * x
        )
        return quad(integrand, a, 1.0, epsabs=1e-13, epsrel=1e-12)[0] / hubble

    ages = [lookback(a) for a in scale_factors]
    times = []
    for snap in range(1, len(ages)):
        for gap in range(1, 6):
            if snap - gap < 0:
                break
            interval = ages[snap - gap] - ages[snap]
            for step in range(substeps):
                times.append(ages[snap - gap] - (step + 0.5) * interval / substeps)
    return np.array(sorted(times)), substeps


def merger_bulge_bound_holds(stellar, bulge):
    """SAGE26's arithmetic bound on the merger transaction's bulge writes: bulge <= stellar

    Applies to BulgeMass <= StellarMass and MetalsBulgeMass <= MetalsStellarMass of every
    row of the merger-bound pipeline, exactly, with no rounding allowance.

    Why it holds. In that pipeline a galaxy's StellarMass, BulgeMass and their metals
    start at 0 (creation) and change only through:

    - star formation in the rate phase, which only moves gas and its metals into StellarMass and
      MetalsStellarMass: non-negative addends, and rounding is monotone, so the double result is
      never below the old value, and the bulge is untouched;
    - add_galaxies_together, StellarMass += p.StellarMass and BulgeMass += p.StellarMass,
      and the same for the metals: the same double addend on both sides, and double addition
      is monotone (x <= y implies fl(x + s) <= fl(y + s) for any s), so bulge <= stellar
      survives;
    - make_bulge_from_burst, BulgeMass = StellarMass and MetalsBulgeMass =
      MetalsStellarMass: exact copies, equality.

    Nothing else writes these four fields here (no burst, no disk instability, and a
    satellite's own bulge excess never reaches its target, which adds the satellite's
    StellarMass to its bulge). By induction bulge <= stellar holds after every write,
    and the copy shows the bound is attained, so it cannot be tightened. With the
    merger-event burst in the pipeline MetalsBulgeMass can exceed MetalsStellarMass by
    roundings that grow with the number of burst writes (the burst clamps BulgeMass to
    StellarMass, not the bulge metals); the number of merger bursts a galaxy receives has no
    limit the run's configuration fixes, so this test isolates the merger writes.
    """
    stellar = np.asarray(stellar, dtype=np.float64)
    bulge = np.asarray(bulge, dtype=np.float64)
    return bulge <= stellar


def test_quasar_consumer_receives_merger_events():
    """Disabling the satellite_mergers quasar consumer must remove merger-driven BH growth."""
    base = merger_run("merger_event_base", BASE_PHASES)
    no_quasar = merger_run("merger_event_no_quasar", NO_QUASAR_PHASES)
    base_halos = load_output_halos(base.output_dir)
    no_quasar_halos = load_output_halos(no_quasar.output_dir)

    common_ids, base_bh, no_quasar_bh = common_merger_field_values(
        base_halos, no_quasar_halos, "BlackHoleMass"
    )
    assert len(common_ids) >= 100, "Test dataset should produce merger remnants"

    _, base_accretion, no_quasar_accretion = common_merger_field_values(
        base_halos, no_quasar_halos, "QuasarModeBHaccretionMass"
    )

    bh_delta = float(np.sum(base_bh - no_quasar_bh))
    accretion_delta = float(np.sum(base_accretion - no_quasar_accretion))

    # About 0.31 (1e10 Msun/h) of total BH mass is added across merger remnants in the test snapshot
    assert (
        bh_delta > 0.05
    ), "satellite_mergers quasar consumer should increase remnant BH mass via merger events"
    # About 0.0069 (1e10 Msun/h) of total accretion is recorded across merger remnants
    assert (
        accretion_delta > 0.002
    ), "satellite_mergers quasar consumer should record merger-driven BH accretion"


def test_starburst_consumer_receives_merger_events():
    """Disabling the satellite_mergers starburst consumer must remove merger-driven bulge growth.

    The burst also consumes cold gas, which shows in the remnants of recent mergers only: the
    others have cooled gas again since, and the difference between the two runs then has either
    sign.
    """
    base = merger_run("merger_event_base", BASE_PHASES)
    no_starburst = merger_run("merger_event_no_starburst", NO_STARBURST_PHASES)
    base_halos = load_output_halos(base.output_dir)
    no_starburst_halos = load_output_halos(no_starburst.output_dir)

    common_ids, base_bulge, no_starburst_bulge = common_merger_field_values(
        base_halos, no_starburst_halos, "BulgeMass"
    )
    assert len(common_ids) >= 100, "Test dataset should produce merger remnants"

    _, base_stellar, no_starburst_stellar = common_merger_field_values(
        base_halos, no_starburst_halos, "StellarMass"
    )
    _, base_cold_gas, no_starburst_cold_gas = common_merger_field_values(
        base_halos, no_starburst_halos, "ColdGas"
    )
    _, base_minor, _ = common_merger_field_values(
        base_halos, no_starburst_halos, "TimeOfLastMinorMerger"
    )
    _, base_major, _ = common_merger_field_values(
        base_halos, no_starburst_halos, "TimeOfLastMajorMerger"
    )
    recent = ((base_minor > 0.0) & (base_minor <= RECENT_MERGER_MYR_PER_H)) | (
        (base_major > 0.0) & (base_major <= RECENT_MERGER_MYR_PER_H)
    )

    bulge_delta = float(np.sum(base_bulge - no_starburst_bulge))
    stellar_delta = float(np.sum(base_stellar - no_starburst_stellar))
    recent_cold_gas = float(np.sum(base_cold_gas[recent], dtype=np.float64))
    recent_cold_gas_unburnt = float(np.sum(no_starburst_cold_gas[recent], dtype=np.float64))

    # About 30 (1e10 Msun/h) of total bulge mass is added across merger remnants
    assert (
        bulge_delta > 5.0
    ), "satellite_mergers starburst consumer should increase merger-remnant bulge mass"
    # About 33 (1e10 Msun/h) of net stellar mass comes from burst star formation
    assert (
        stellar_delta > 5.0
    ), "satellite_mergers starburst consumer should form additional stars in merger remnants"
    # The 42 recent remnants hold 11.4 (1e10 Msun/h) of cold gas with bursts and 14.5 without,
    # 22% less
    assert np.count_nonzero(recent) >= 20, "Test dataset should produce recent mergers"
    assert recent_cold_gas < 0.9 * recent_cold_gas_unburnt, (
        "satellite_mergers starburst consumer should consume cold gas in recent merger remnants: "
        f"{recent_cold_gas} with it, {recent_cold_gas_unburnt} without"
    )


def test_merger_bulge_bound():
    """The merger transaction's bulge writes keep BulgeMass <= StellarMass exactly

    Runs the merger-bound pipeline (see merger_bulge_bound_holds), which reaches the merger
    transaction's bulge writes (every merger, and major mergers), and requires both bounds on
    every row, with major and minor mergers present and the bound attained.
    """
    halos = load_output_halos(
        merger_run("merger_bound", BOUND_PHASES, BOUND_MODEL_PARAMS).output_dir
    )

    never = np.float32(np.float32(NEVER_MERGED) * unit_time_in_megayears())
    major = halos["TimeOfLastMajorMerger"] != never
    minor = halos["TimeOfLastMinorMerger"] != never
    assert np.count_nonzero(major) >= 10, "the pipeline should reach major mergers"
    assert np.count_nonzero(minor) >= 10, "the pipeline should reach minor mergers"

    stellar_ok = merger_bulge_bound_holds(halos["StellarMass"], halos["BulgeMass"])
    metals_ok = merger_bulge_bound_holds(halos["MetalsStellarMass"], halos["MetalsBulgeMass"])
    attained = (halos["BulgeMass"] == halos["StellarMass"]) & (halos["StellarMass"] > 0)
    print(
        f"  rows {len(halos)}, with a major merger {np.count_nonzero(major)}, with a minor "
        f"merger {np.count_nonzero(minor)}; BulgeMass <= StellarMass violated "
        f"{np.count_nonzero(~stellar_ok)}, MetalsBulgeMass <= MetalsStellarMass violated "
        f"{np.count_nonzero(~metals_ok)}; bound attained (BulgeMass == StellarMass > 0) "
        f"{np.count_nonzero(attained)}"
    )
    assert stellar_ok.all(), "BulgeMass must not exceed StellarMass"
    assert metals_ok.all(), "MetalsBulgeMass must not exceed MetalsStellarMass"
    assert np.count_nonzero(attained) >= 1, "major mergers should attain the bound"


def test_written_merger_timestamps():
    """The timestamps are written as SAGE26 writes them: value * UnitTime_in_Megayears

    A galaxy that never had a merger of a kind is written as float(-1 * factor); a merged
    one as float(t * factor) for its float lookback time t, a substep midpoint event time.
    """
    run = merger_run("merger_bound", BOUND_PHASES, BOUND_MODEL_PARAMS)
    halos = load_output_halos(run.output_dir)
    factor = unit_time_in_megayears()
    never = np.float32(np.float64(np.float32(NEVER_MERGED)) * factor)
    # create_test_param_file writes the run file beside its output directory, named after it
    event_times, substeps = substep_event_times(run.output_dir.with_suffix(".yaml"))
    print(
        f"  UnitTime_in_Megayears = {factor!r} ({float(factor).hex()}); never merged "
        f"written as {never!r} ({hex(never.view(np.uint32))})"
    )

    for field in ("TimeOfLastMajorMerger", "TimeOfLastMinorMerger"):
        written = np.asarray(halos[field], dtype=np.float32)
        never_rows = written == never
        merged = written[~never_rows]
        assert np.count_nonzero(never_rows) >= 1, f"{field}: some galaxy never merged"
        assert len(merged) >= 10, f"{field}: the pipeline should reach mergers"
        assert np.all(written[never_rows].view(np.uint32) == never.view(np.uint32))

        # Each merged value is float(t * factor) for a float lookback time t: the
        # float nearest written / factor, or a neighbour, reproduces it exactly
        lookback = np.float32(merged.astype(np.float64) / factor)
        candidates = [
            lookback,
            np.nextafter(lookback, np.float32(np.inf)),
            np.nextafter(lookback, np.float32(-np.inf)),
        ]
        reproduced = np.zeros(len(merged), dtype=bool)
        t = np.full(len(merged), np.nan)
        for c in candidates:
            hit = np.float32(c.astype(np.float64) * factor) == merged
            t = np.where(hit & ~reproduced, c.astype(np.float64), t)
            reproduced |= hit
        assert reproduced.all(), f"{field}: a written value is not float(t * factor)"

        # And t is a substep midpoint lookback time of the run
        nearest = np.searchsorted(event_times, t)
        lo = event_times[np.clip(nearest - 1, 0, len(event_times) - 1)]
        hi = event_times[np.clip(nearest, 0, len(event_times) - 1)]
        distance = np.minimum(np.abs(t - lo), np.abs(t - hi)) / t
        print(
            f"  {field}: never merged {np.count_nonzero(never_rows)}, merged "
            f"{len(merged)} with lookback t in [{t.min():.6g}, {t.max():.6g}] code units, "
            f"written [{merged.min():.6g}, {merged.max():.6g}] Myr, largest relative "
            f"distance to a substep midpoint ({substeps} substeps) {distance.max():.2e}"
        )
        assert np.all(t > 0), f"{field}: a merged lookback time must be positive"
        assert distance.max() < 1e-5, f"{field}: t is not a substep midpoint event time"


def main():
    """Run the immediate merger event integration suite."""
    tests = [
        test_quasar_consumer_receives_merger_events,
        test_starburst_consumer_receives_merger_events,
        test_merger_bulge_bound,
        test_written_merger_timestamps,
    ]
    try:
        return run_test_suite(tests, Path(__file__).name)
    finally:
        RUNS.cleanup()


if __name__ == "__main__":
    sys.exit(main())
