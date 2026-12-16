#!/usr/bin/env python3
"""Synthetic fixture controls S0-S6, S8, S10, S12 and S13 for the T1 parity instrument.

Writes a small SAGE26-layout reference and a Mimic-layout candidate built directly from
the literal tables below, then one control directory per synthetic control (S0, S0e,
S1a-S1g, S2a-S2b, S3a-S3c, S4a-S4b, S5a-S5c, S6, S8a-S8e, S10a-S10g with S10c2,
S12a-S12i, S12l and S13a-S13e), each holding its inputs and an ``expect.json`` for
``run_control.py``. S7, S9, S11, S12j and S12k (an altered field map, an altered input or
an altered comparator run beside S0's or S8a's files) are built by ``alter_map.py``.

Independence from ``field_map.yaml``: this file never reads the map (it imports the
comparator only for its ``T1_REFERENCE_SHA256``, which S0e passes). ``FIELDS`` pairs
each SAGE26 dataset with its Mimic property, component, storage types and unit factor,
written from SAGE26's writer field list in the staged SAGE26 v1.1.2 source (the 81
entries of ``GALAXY_OUTPUT_FIELDS(X)`` at ``src/io/save_gals_hdf5_fields.h:70-313``, which
``src/io/save_gals_hdf5.c`` expands; the eight history arrays that
``src/io/save_gals_hdf5.c:343-421`` creates after them; and the three ICS channels of
``ICS_CHANNEL_OUTPUT_FIELDS`` at ``src/io/save_gals_hdf5_fields.h:65-68``, which
``src/io/save_gals_hdf5.c:424-428`` creates last) and from Mimic's metadata
(``models/sage26/model_properties.yaml``, ``src/core/core_properties.yaml``,
``simulations/mini-millennium/halo_properties.yaml``, as written in a ``sage26`` run's
``Galaxies`` table). Every factor is 1: each SAGE26 unit in the field list equals the
Mimic output unit of the paired property. A history array (``HISTORY`` in the table) is a
float32 dataset of shape (n, L) in the reference and a float32 compound member of shape
(L,) in the candidate, with L = 64, the reference's. A checked dataset (``CHECKED``: the
last four history arrays, which the package does not write) is a float32 dataset of
shape (n, L) with a ``NumSnapshots`` attribute in the reference alone.

Values: every float dataset f (its row in ``FIELDS``) holds, for galaxy i at snapshot
s, ``float32((f + 1) * (1000 + i) * (1 + s / 128))``. Element (i, k) of a history array
or checked dataset f at snapshot s is 0 for k > s and ``float32((f + 1) * (1000 + i) *
(1 + s / 128) * (1 + k / 64))`` otherwise, so at snapshot 16 each history has 17
non-empty bins (k = 0 to 16) and 47 empty ones, and at snapshot 63 all 64 are non-empty.
The table's 92 rows are numbered f = 0 to 91, so the formula values of two different
rows of the same galaxy differ by the ratio of their (f + 1), at least 1/92 relative
(rows 90 and 91), and the stored float32 values by 1/92 to within float32 rounding, far
outside the 1e-6 tolerance; so do the three components of ``Pos``, ``Vel`` and ``Spin``
and the non-empty bins of two history arrays. A swapped field, a swapped component or a
wrong factor in the field map therefore moves every affected pair (every non-empty
element of a history array) outside tolerance. Each value is stored in the reference as
the float32 nearest the formula evaluated in float64 (not every formula value is a
float32), and the candidate is derived from that stored value, so the Mimic float32 and
float64 properties hold it exactly and the unperturbed fixture is bit-identical. Integer
datasets take the literal per-galaxy rules in ``FIELDS``, and ``TRANSFORMS`` names the one
integer compared through the absolute value of its Mimic property.

Each pass-or-fail control's expected outcome is computed by ``control_lib.evaluate`` from
the control's own tables (the expected pairing is known by construction), and checked
against the outcome the control is designed to give before anything is written. Some
controls also state, from their construction alone, values ``evaluate`` does not compute:
the rule 11 difference statistics at the values they plant (``STATISTICS``, merged into
their expected tables), the outliers CSV's exact header and rows (``OUTLIER_CSV``, every
row; ``OUTLIER_CSV_ROWS``, a few, by position), each from the value formulas and the
planted change and checked against the reference written, the per-snapshot table printed
before the verdict line (``PRINTED_TABLES``) and, for S13e, the uncompared reports as
literals. The error
controls (S0e, S8b-S8e, S12a-S12i) are built without ``evaluate``: each expects ``error``
and a fragment of its message.
"""

import argparse
import os
import sys

import control_lib as cl
import numpy as np

#: Galaxies per snapshot in the fixture.
N = 1000

#: Partition files in the fixture's candidate.
PARTITIONS = 2


FLOAT = None  # marks a float dataset: its values follow the formula in the docstring
HISTORY = cl.HISTORY  # marks a history array: its values follow the formula in the docstring
CHECKED = "checked"  # marks a checked dataset: a history formula array, reference only

#: L, the history arrays' second dimension.
L = cl.HISTORY_LENGTH


def _i(_s):
    return np.arange(N, dtype=np.int64)


#: The pairing table: (SAGE26 dataset, SAGE26 storage type, Mimic property or None for
#: an uncompared or checked dataset, component, Mimic storage type, factor, integer value
#: rule or marker). SAGE26 v1.1.2 order and types: save_gals_hdf5_fields.h lines 70-313
#: (int32_t and H5T_NATIVE_INT are int32, long long is int64, float is float32, double is
#: float64), then the eight history arrays of save_gals_hdf5.c:343-421 (H5T_NATIVE_FLOAT
#: at :391, float32; the last four checked), then the three ICS channels of
#: save_gals_hdf5_fields.h:65-68, created at save_gals_hdf5.c:424-428 (H5T_NATIVE_FLOAT at
#: :1496, float32).
FIELDS = (
    ("SnapNum", "int32", "SnapNum", None, "int32", 1, lambda s: np.full(N, s)),
    ("Type", "int32", "Type", None, "int32", 1, lambda s: _i(s) % 3),
    ("GalaxyIndex", "int64", None, None, None, None, lambda s: s * 10**9 + _i(s)),
    ("CentralGalaxyIndex", "int64", None, None, None, None, lambda s: s * 10**9 + _i(s) // 5),
    ("SAGEHaloIndex", "int32", None, None, None, None, lambda s: _i(s)),
    ("SAGETreeIndex", "int32", None, None, None, None, lambda s: _i(s) // 10),
    (
        "SimulationHaloIndex",
        "int64",
        "MostBoundID",
        None,
        "int64",
        1,
        lambda s: 10**12 + 10**4 * s + _i(s),
    ),
    ("mergeType", "int32", None, None, None, None, lambda s: np.zeros(N)),
    ("mergeIntoID", "int32", None, None, None, None, lambda s: np.full(N, -1)),
    ("mergeIntoSnapNum", "int32", None, None, None, None, lambda s: np.full(N, -1)),
    ("dT", "float32", "dT", None, "float64", 1, FLOAT),
    ("Posx", "float32", "Pos", 0, "float32", 1, FLOAT),
    ("Posy", "float32", "Pos", 1, "float32", 1, FLOAT),
    ("Posz", "float32", "Pos", 2, "float32", 1, FLOAT),
    ("Velx", "float32", "Vel", 0, "float32", 1, FLOAT),
    ("Vely", "float32", "Vel", 1, "float32", 1, FLOAT),
    ("Velz", "float32", "Vel", 2, "float32", 1, FLOAT),
    ("Spinx", "float32", "Spin", 0, "float32", 1, FLOAT),
    ("Spiny", "float32", "Spin", 1, "float32", 1, FLOAT),
    ("Spinz", "float32", "Spin", 2, "float32", 1, FLOAT),
    ("Len", "int32", "Len", None, "int32", 1, lambda s: 20 + 7 * _i(s) + s),
    ("Mvir", "float32", "Mvir", None, "float64", 1, FLOAT),
    ("CentralMvir", "float32", "CentralMvir", None, "float64", 1, FLOAT),
    ("Rvir", "float32", "Rvir", None, "float64", 1, FLOAT),
    ("Vvir", "float32", "Vvir", None, "float64", 1, FLOAT),
    ("Vmax", "float32", "Vmax", None, "float32", 1, FLOAT),
    ("VelDisp", "float32", "VelDisp", None, "float32", 1, FLOAT),
    ("ColdGas", "float32", "ColdGas", None, "float32", 1, FLOAT),
    ("StellarMass", "float32", "StellarMass", None, "float32", 1, FLOAT),
    ("BulgeMass", "float32", "BulgeMass", None, "float32", 1, FLOAT),
    ("HotGas", "float32", "HotGas", None, "float32", 1, FLOAT),
    ("EjectedMass", "float32", "EjectedGas", None, "float32", 1, FLOAT),
    ("BlackHoleMass", "float32", "BlackHoleMass", None, "float32", 1, FLOAT),
    ("IntraClusterStars", "float32", "ICS", None, "float32", 1, FLOAT),
    ("MetalsColdGas", "float32", "MetalsColdGas", None, "float32", 1, FLOAT),
    ("MetalsStellarMass", "float32", "MetalsStellarMass", None, "float32", 1, FLOAT),
    ("MetalsBulgeMass", "float32", "MetalsBulgeMass", None, "float32", 1, FLOAT),
    ("MetalsHotGas", "float32", "MetalsHotGas", None, "float32", 1, FLOAT),
    ("MetalsEjectedMass", "float32", "MetalsEjectedGas", None, "float32", 1, FLOAT),
    ("MetalsIntraClusterStars", "float32", "MetalsICS", None, "float32", 1, FLOAT),
    ("SfrDisk", "float32", "SfrDisk", None, "float32", 1, FLOAT),
    ("SfrBulge", "float32", "SfrBulge", None, "float32", 1, FLOAT),
    ("SfrDiskZ", "float32", "SfrDiskZ", None, "float32", 1, FLOAT),
    ("SfrBulgeZ", "float32", "SfrBulgeZ", None, "float32", 1, FLOAT),
    ("DiskRadius", "float32", "DiskScaleRadius", None, "float32", 1, FLOAT),
    ("BulgeRadius", "float32", "BulgeRadius", None, "float32", 1, FLOAT),
    ("MergerBulgeRadius", "float32", "MergerBulgeRadius", None, "float32", 1, FLOAT),
    ("InstabilityBulgeRadius", "float32", "InstabilityBulgeRadius", None, "float32", 1, FLOAT),
    ("MergerBulgeMass", "float32", "MergerBulgeMass", None, "float32", 1, FLOAT),
    ("InstabilityBulgeMass", "float32", "InstabilityBulgeMass", None, "float32", 1, FLOAT),
    ("Cooling", "float32", "Cooling", None, "float64", 1, FLOAT),
    ("Heating", "float32", "Heating", None, "float64", 1, FLOAT),
    (
        "QuasarModeBHaccretionMass",
        "float32",
        "QuasarModeBHaccretionMass",
        None,
        "float32",
        1,
        FLOAT,
    ),
    (
        "RadioModeBHaccretionMass",
        "float32",
        "RadioModeBHaccretionMass",
        None,
        "float32",
        1,
        FLOAT,
    ),
    (
        "RadioModeBHaccretionMassUncapped",
        "float32",
        "RadioModeBHaccretionMassUncapped",
        None,
        "float32",
        1,
        FLOAT,
    ),
    ("TimeOfLastMajorMerger", "float32", "TimeOfLastMajorMerger", None, "float32", 1, FLOAT),
    ("TimeOfLastMinorMerger", "float32", "TimeOfLastMinorMerger", None, "float32", 1, FLOAT),
    ("TimeOfLastQuasarBurst", "float32", "TimeOfLastQuasarBurst", None, "float32", 1, FLOAT),
    ("OutflowRate", "float32", "SupernovaOutflowRate", None, "float32", 1, FLOAT),
    ("infallMvir", "float32", "infallMvir", None, "float64", 1, FLOAT),
    ("infallVvir", "float32", "infallVvir", None, "float64", 1, FLOAT),
    ("infallVmax", "float32", "infallVmax", None, "float64", 1, FLOAT),
    ("infallStellarMass", "float32", "infallStellarMass", None, "float32", 1, FLOAT),
    ("Regime", "int32", "Regime", None, "int32", 1, lambda s: _i(s) % 2),
    ("CGMgas", "float32", "CGMgas", None, "float32", 1, FLOAT),
    ("MetalsCGMgas", "float32", "MetalsCGMgas", None, "float32", 1, FLOAT),
    ("MassLoading", "float32", "MassLoading", None, "float32", 1, FLOAT),
    ("H2gas", "float32", "H2gas", None, "float32", 1, FLOAT),
    ("H1gas", "float32", "H1gas", None, "float32", 1, FLOAT),
    ("tcool", "float32", "tcool", None, "float32", 1, FLOAT),
    ("tff", "float32", "tff", None, "float32", 1, FLOAT),
    ("H2DepletionTime_Gyr", "float32", "H2DepletionTime_Gyr", None, "float32", 1, FLOAT),
    ("RcoolToRvir", "float32", "RcoolToRvir", None, "float32", 1, FLOAT),
    ("TimeOfInfall", "float32", "TimeOfInfall", None, "float32", 1, FLOAT),
    ("FFBRegime", "int32", "FFBRegime", None, "int32", 1, lambda s: (_i(s) + 1) % 2),
    ("Concentration", "float32", "Concentration", None, "float32", 1, FLOAT),
    ("mdot_cool", "float32", "mdot_cool", None, "float32", 1, FLOAT),
    ("mdot_stream", "float32", "mdot_stream", None, "float32", 1, FLOAT),
    ("g_max", "float64", None, None, None, None, lambda s: np.zeros(N)),
    ("r_heat", "float32", "Rheat", None, "float32", 1, FLOAT),
    ("CoolingRate", "float32", "CoolingRate", None, "float32", 1, FLOAT),
    ("SFHMassDisk", "float32", "SFHMassDisk", None, "float32", 1, HISTORY),
    ("SFHMassBulge", "float32", "SFHMassBulge", None, "float32", 1, HISTORY),
    ("MHMetalsDisk", "float32", "MHMetalsDisk", None, "float32", 1, HISTORY),
    ("MHMetalsBulge", "float32", "MHMetalsBulge", None, "float32", 1, HISTORY),
    ("SFHMassICSDisrupt", "float32", None, None, None, None, CHECKED),
    ("SFHMassICSAccrete", "float32", None, None, None, None, CHECKED),
    ("MHMetalsICSDisrupt", "float32", None, None, None, None, CHECKED),
    ("MHMetalsICSAccrete", "float32", None, None, None, None, CHECKED),
    ("ICS_disrupt", "float32", "ICS_disrupt", None, "float32", 1, FLOAT),
    ("ICS_accrete", "float32", "ICS_accrete", None, "float32", 1, FLOAT),
    ("ICS_sum_mt", "float32", "ICS_sum_mt", None, "float32", 1, FLOAT),
)

#: The integer mappings compared through a transform: SAGE26 writes
#: ``llabs(halos[g->HaloNr].MostBoundID)`` as ``SimulationHaloIndex``
#: (``src/io/save_gals_hdf5.c:989``), so the absolute value of Mimic's ``MostBoundID`` is
#: compared with it.
TRANSFORMS = {"SimulationHaloIndex": "abs"}

ORDER = [row[0] for row in FIELDS]
#: Each dataset's row f in ``FIELDS``, the f of the value formula.
ROW = {row[0]: f for f, row in enumerate(FIELDS)}
MAPPINGS = [
    cl.Mapping(
        ds,
        "int" if st.startswith("int") else "float",
        st,
        mimic,
        comp,
        mt,
        factor,
        shape=HISTORY if rule is HISTORY else None,
        transform=TRANSFORMS.get(ds),
    )
    for ds, st, mimic, comp, mt, factor, rule in FIELDS
    if mimic is not None
]
HISTORIES = [mp.ds for mp in MAPPINGS if mp.history]
CHECKED_DS = [row[0] for row in FIELDS if row[6] is CHECKED]
UNCOMPARED = [row[0] for row in FIELDS if row[2] is None and row[6] is not CHECKED]
#: Every reference dataset that carries a ``NumSnapshots`` attribute.
REFERENCE_HISTORIES = HISTORIES + CHECKED_DS
BY_DS = {mp.ds: mp for mp in MAPPINGS}
MIMIC_DTYPE = cl.mimic_dtype(MAPPINGS)
SNAP = 63  # the snapshot most controls perturb; the early history controls use EARLY = 16


def reference_snapshot(s):
    """The fixture's SAGE26-layout datasets at snapshot s, from the literal table."""
    data = {}
    galaxy = np.arange(N, dtype=np.float64)
    bins = np.arange(L, dtype=np.float64)
    for f, (ds, st, _, _, _, _, rule) in enumerate(FIELDS):
        if rule is FLOAT:
            values = (f + 1) * (1000 + galaxy) * (1 + s / 128.0)
        elif rule is HISTORY or rule is CHECKED:
            values = np.outer((f + 1) * (1000 + galaxy) * (1 + s / 128.0), 1 + bins / 64.0)
            values[:, bins > s] = 0.0
        else:
            values = rule(s)
        data[ds] = np.asarray(values).astype(st)
    return data


def candidate_from(ref):
    """The Mimic-layout table holding ``ref``'s values (each factor inverted)."""
    cand = np.zeros(N, dtype=MIMIC_DTYPE)
    for mp in MAPPINGS:
        values = (ref[mp.ds].astype(np.float64) / mp.factor) if mp.kind == "float" else ref[mp.ds]
        values = values.astype(mp.mimic_type)
        if mp.component is None:
            cand[mp.mimic] = values
        else:
            cand[mp.mimic][:, mp.component] = values
    return cand


def base():
    """``{snap: [ref, cand, origin]}`` for the unperturbed fixture."""
    out = {}
    for s in cl.T1_SNAPSHOTS:
        ref = reference_snapshot(s)
        out[s] = [ref, candidate_from(ref), np.arange(N, dtype=np.int64)]
    return out


def path_prop(ds, key, snap=SNAP):
    return ["snapshot_tables", "snap=%d" % snap, "properties", ds, key]


def path_threshold(name, snap=SNAP):
    return ["snapshot_tables", "snap=%d" % snap, "thresholds", "threshold=%s" % name, "passed"]


def checked_group():
    """The checked datasets' rule 11 rows at every snapshot: N rows, width L, float32."""
    items = [
        {"path": ["snapshot_tables", "snap=%d" % s, "checked", ds, key], "equals": value}
        for s in cl.T1_SNAPSHOTS
        for ds in CHECKED_DS
        for key, value in (("rows", N), ("width", L), ("storage_type", "float32"))
    ]
    return {
        "label": "every checked dataset reported with %d rows, width %d, float32 "
        "(%d datasets x 8 snapshots)" % (N, L, len(CHECKED_DS)),
        "items": items,
    }


def fact(label, path, equals, of=None):
    out = {"label": label, "path": path, "equals": equals}
    if of is not None:
        out["of"] = of
    return out


def _scale(cand, prop, rows, factor):
    """Multiply a float32 candidate property by ``factor`` (in float64) on ``rows``."""
    cand[prop][rows] = (cand[prop][rows].astype(np.float64) * factor).astype(cand.dtype[prop])


def formula(ds, i, s, k=None):
    """The stored float32 value of float dataset ``ds`` for galaxy i at snapshot s (element
    k of a history array), from the formula in the module docstring."""
    value = (ROW[ds] + 1) * (1000.0 + i) * (1 + s / 128.0)
    if k is not None:
        value = 0.0 if k > s else value * (1 + k / 64.0)
    return np.float32(value)


def simulation_halo_index(i, s):
    """The fixture's ``SimulationHaloIndex`` of galaxy i at snapshot s (``FIELDS``)."""
    return 10**12 + 10**4 * s + i


def csv_row(s, i, ds, index, kind, r, m, halo_index=None):
    """One outliers CSV row, from the construction: reference galaxy i at snapshot s (its
    ``Type`` i mod 3, its formula position and its ``SimulationHaloIndex``, or
    ``halo_index`` where the control changed it), the dataset, the history index (None for
    a scalar), the kind, and r and m as the control planted them."""
    if halo_index is None:
        halo_index = simulation_halo_index(i, s)
    return [
        cl.csv_text(s),
        cl.csv_text(i % 3),
        cl.csv_text(formula("Posx", i, s)),
        cl.csv_text(formula("Posy", i, s)),
        cl.csv_text(formula("Posz", i, s)),
        cl.csv_text(halo_index),
        ds,
        "" if index is None else cl.csv_text(index),
        kind,
        cl.csv_text(r),
        cl.csv_text(m),
    ]


def scaled(value, factor):
    """``value`` (a float32) multiplied by ``factor`` in float64 and stored as float32, as
    ``_scale`` and ``_scale_elements`` plant it."""
    return np.float32(np.float64(value) * factor)


def approximately(value, tolerance):
    """An expected value met by any number within ``tolerance`` of ``value``."""
    return {"approximately": value, "tolerance": tolerance}


def statistics(rel_pairs, rel_median, rel_p99, zero_pairs, nonfinite, zero_median, zero_p99):
    """The rule 11 difference statistics of one property, as the JSON reports them."""
    return {
        "relative_difference": {"pairs": rel_pairs, "median": rel_median, "p99": rel_p99},
        "abs_candidate_where_reference_zero": {
            "pairs": zero_pairs,
            "pairs_nonfinite_candidate": nonfinite,
            "median": zero_median,
            "p99": zero_p99,
        },
    }


# ---------------------------------------------------------------------------
# The synthetic controls: each but S0, S8a, S12l and S13e perturbs one snapshot of a
# fresh base fixture, 63 or (the early history controls) 16, leaving the other seven as
# written, and returns (description, designed verdict, designed failures, facts[, groups]).
# ---------------------------------------------------------------------------


def s0(fx):
    facts = []
    for s in cl.T1_SNAPSHOTS:
        for mp in MAPPINGS:
            key = "exact_equal" if mp.kind == "int" else "bit_identical"
            facts.append({"path": path_prop(mp.ds, key, s), "equals": N * L if mp.history else N})
    group = {
        "label": "every mapped property 100%% bit-identical (%d mappings x 8 snapshots)"
        % len(MAPPINGS),
        "items": facts,
    }
    return ("the fixture as written", "pass", [], [], [group, checked_group()])


def s1a(fx):
    _scale(fx[SNAP][1], "StellarMass", slice(0, 100), 1 + 1e-3)
    return (
        "float boundary: StellarMass outside tolerance in 100 of 1000 pairs (900 within)",
        "pass",
        [],
        [
            fact("StellarMass within", path_prop("StellarMass", "within_tolerance"), 900, N),
            fact("over_M gate passed", path_threshold("float:StellarMass:over_M"), True),
        ],
    )


def s1b(fx):
    _scale(fx[SNAP][1], "StellarMass", slice(0, 101), 1 + 1e-3)
    return (
        "float boundary: StellarMass outside tolerance in 101 of 1000 pairs (899 within)",
        "fail",
        ["Snap 63: float:StellarMass:over_M", "Snap 63: float:StellarMass:over_M_sig"],
        [
            fact("StellarMass within", path_prop("StellarMass", "within_tolerance"), 899, N),
            fact("over_M gate passed", path_threshold("float:StellarMass:over_M"), False),
        ],
    )


def s1c(fx):
    fx[SNAP][1]["Len"][0:5] += 1
    return (
        "integer boundary: Len unequal in 5 of 1000 pairs (995 equal)",
        "pass",
        [],
        [
            fact("Len exactly equal", path_prop("Len", "exact_equal"), 995, N),
            fact("int gate passed", path_threshold("int:Len"), True),
        ],
    )


def s1d(fx):
    fx[SNAP][1]["Len"][0:6] += 1
    return (
        "integer boundary: Len unequal in 6 of 1000 pairs (994 equal)",
        "fail",
        ["Snap 63: int:Len"],
        [
            fact("Len exactly equal", path_prop("Len", "exact_equal"), 994, N),
            fact("int gate passed", path_threshold("int:Len"), False),
        ],
    )


def _drop_rows(fx, rows):
    ref, cand, origin = fx[SNAP]
    keep = np.setdiff1d(np.arange(cand.shape[0]), rows)
    fx[SNAP][1], fx[SNAP][2] = cand[keep], origin[keep]


def _count_facts(n_cand, matched, count_ok, ref_ok, cand_ok):
    t = ["snapshot_tables", "snap=63"]
    return [
        fact("N_ref", t + ["n_ref"], N),
        fact("N_cand", t + ["n_cand"], n_cand),
        fact("M", t + ["matched"], matched),
        fact("count threshold passed", path_threshold("count"), count_ok),
        fact("matching vs N_ref passed", path_threshold("matching_vs_n_ref"), ref_ok),
        fact("matching vs N_cand passed", path_threshold("matching_vs_n_cand"), cand_ok),
    ]


def s1e(fx):
    _drop_rows(fx, [0])
    return (
        "count and matching at exactly 0.1%: one candidate galaxy removed (N_cand = M = 999)",
        "pass",
        [],
        _count_facts(999, 999, True, True, True),
    )


def s1f(fx):
    _drop_rows(fx, [0, 1])
    return (
        "count and matching just beyond 0.1%: two candidate galaxies removed (N_cand = M = 998)",
        "fail",
        ["Snap 63: count", "Snap 63: matching_vs_n_ref"],
        _count_facts(998, 998, False, False, True),
    )


def s1g(fx):
    ref, cand, origin = fx[SNAP]
    cand = cand.copy()
    cand["Pos"][0, 0] = -1.0  # no fixture position is negative: this galaxy is unmatched
    extra = cand[1:2].copy()
    extra["Pos"][0, 0] = -2.0
    fx[SNAP][1] = np.concatenate([cand, extra])
    origin = origin.copy()
    origin[0] = -1
    fx[SNAP][2] = np.concatenate([origin, [-1]])
    return (
        "candidate-side matching alone: N_ref = 1000, N_cand = 1001, M = 999",
        "fail",
        ["Snap 63: matching_vs_n_cand"],
        _count_facts(1001, 999, True, True, False),
    )


def s2a(fx):
    _scale(fx[SNAP][1], "StellarMass", slice(None), 1 + 5e-7)
    return (
        "tolerance arithmetic: every StellarMass candidate 5e-7 relative from its reference",
        "pass",
        [],
        [
            fact("StellarMass within", path_prop("StellarMass", "within_tolerance"), N, N),
            fact("StellarMass bit-identical", path_prop("StellarMass", "bit_identical"), 0, N),
        ],
    )


def s2b(fx):
    _scale(fx[SNAP][1], "StellarMass", slice(0, 110), 1 + 2e-6)
    return (
        "tolerance arithmetic: StellarMass 2e-6 relative from its reference in 11% of galaxies",
        "fail",
        ["Snap 63: float:StellarMass:over_M", "Snap 63: float:StellarMass:over_M_sig"],
        [fact("StellarMass within", path_prop("StellarMass", "within_tolerance"), 890, N)],
    )


def _set(fx, side, prop, rows, value):
    """Set a float32 property on one side (0 = reference, 1 = candidate) at snapshot 63."""
    fx[SNAP][side][prop][rows] = value


def s3a(fx):
    _set(fx, 0, "HotGas", slice(None), 0.0)
    _set(fx, 1, "HotGas", slice(None), 5e-11)
    return (
        "zero references: HotGas reference 0 and candidate 5e-11 for every galaxy",
        "pass",
        [],
        [
            fact("HotGas within", path_prop("HotGas", "within_tolerance"), N, N),
            fact("HotGas M_sig", path_prop("HotGas", "M_sig"), 0),
        ],
    )


def s3b(fx):
    _set(fx, 0, "HotGas", slice(None), 0.0)
    _set(fx, 1, "HotGas", slice(None), 0.0)
    _set(fx, 1, "HotGas", slice(0, 110), 2e-10)
    return (
        "zero references: HotGas reference 0, candidate 2e-10 in 11% of galaxies (else 0)",
        "fail",
        ["Snap 63: float:HotGas:over_M", "Snap 63: float:HotGas:over_M_sig"],
        [
            fact("HotGas within", path_prop("HotGas", "within_tolerance"), 890, N),
            fact("HotGas M_sig", path_prop("HotGas", "M_sig"), 110),
            fact("HotGas within over M_sig", path_prop("HotGas", "within_tolerance_sig"), 0, 110),
        ],
    )


def s3c(fx):
    _set(fx, 0, "HotGas", slice(None), 1e-12)
    _set(fx, 1, "HotGas", slice(None), 1e-12 * (1 + 1e-5))
    return (
        "tiny non-zero references: HotGas reference 1e-12, candidate 1e-12 (1 + 1e-5)",
        "fail",
        ["Snap 63: float:HotGas:over_M"],
        [
            fact("HotGas within (relative rule)", path_prop("HotGas", "within_tolerance"), 0, N),
            fact("HotGas M_sig (inside the band)", path_prop("HotGas", "M_sig"), 0),
        ],
    )


def _float32_spacing(ref32):
    """Distance from each float32 value to the next float32 above it, in float64."""
    return (np.nextafter(ref32, np.float32(np.inf)) - ref32).astype(np.float64)


def s4a(fx):
    ref, cand, _ = fx[SNAP]
    r = ref["Mvir"].astype(np.float64)
    cand["Mvir"] = r + 0.4 * _float32_spacing(ref["Mvir"])
    if not np.all(cand["Mvir"] != r):
        raise AssertionError("S4a: a candidate equals its reference before rounding")
    return (
        "precision: Mimic float64 Mvir 0.4 float32 ulp above the reference",
        "pass",
        [],
        [
            fact("Mvir bit-identical after rounding", path_prop("Mvir", "bit_identical"), N, N),
            fact(
                "Mvir within_tolerance_unrounded",
                path_prop("Mvir", "within_tolerance_unrounded"),
                N,
                N,
            ),
        ],
    )


#: S4b's design: galaxies outside 1e-6 before rounding but inside after (OUT_IN) and
#: inside before but outside after (IN_OUT).
OUT_IN, IN_OUT = 150, 50


def s4b(fx):
    ref, cand, _ = fx[SNAP]
    r32 = ref["Rvir"]
    r = r32.astype(np.float64)
    u = _float32_spacing(r32)
    t = cl.REL_TOL * r / u  # the 1e-6 boundary, in float32 ulps above r
    frac = t - np.floor(t)
    out_in = np.nonzero((frac > 0.1) & (frac < 0.4))[0][:OUT_IN]
    in_out = np.nonzero((frac > 0.6) & (frac < 0.9))[0][:IN_OUT]
    if out_in.size != OUT_IN or in_out.size != IN_OUT:
        raise AssertionError("S4b: the fixture lacks galaxies for the design")
    m = r.copy()
    # Just outside 1e-6 before rounding, and nearer the float32 inside the boundary.
    m[out_in] = r[out_in] + (t[out_in] + (0.5 - frac[out_in]) / 2) * u[out_in]
    # Just inside 1e-6 before rounding, and nearer the float32 outside the boundary.
    m[in_out] = r[in_out] + (t[in_out] - (frac[in_out] - 0.5) / 2) * u[in_out]
    cand["Rvir"] = m
    return (
        "precision: Mimic float64 Rvir straddling 1e-6 before rounding "
        "(%d just outside that round inside, %d just inside that round outside)" % (OUT_IN, IN_OUT),
        "pass",
        [],
        [
            fact(
                "Rvir within_tolerance_unrounded (would fail the gate)",
                path_prop("Rvir", "within_tolerance_unrounded"),
                N - OUT_IN,
                N,
            ),
            fact(
                "Rvir within_tolerance (gated, after rounding)",
                path_prop("Rvir", "within_tolerance"),
                N - IN_OUT,
                N,
            ),
        ],
    )


def s5a(fx):
    _set(fx, 0, "ColdGas", slice(0, 200), np.nan)
    _set(fx, 1, "ColdGas", slice(0, 200), np.nan)
    return (
        "non-finite: ColdGas NaN on both sides in 200 galaxies",
        "pass",
        [],
        [fact("ColdGas within", path_prop("ColdGas", "within_tolerance"), N, N)],
    )


def s5b(fx):
    _set(fx, 1, "ColdGas", slice(0, 55), np.nan)
    _set(fx, 1, "ColdGas", slice(55, 110), np.inf)
    return (
        "non-finite: ColdGas NaN (55) or +inf (55) in the candidate only, 11% of galaxies",
        "fail",
        ["Snap 63: float:ColdGas:over_M", "Snap 63: float:ColdGas:over_M_sig"],
        [fact("ColdGas within", path_prop("ColdGas", "within_tolerance"), 890, N)],
    )


def s5c(fx):
    for side in (0, 1):
        _set(fx, side, "ColdGas", slice(0, 100), np.inf)
        _set(fx, side, "ColdGas", slice(100, 200), -np.inf)
    return (
        "non-finite: the same infinity on both sides (+inf in 100, -inf in 100 galaxies)",
        "pass",
        [],
        [fact("ColdGas within", path_prop("ColdGas", "within_tolerance"), N, N)],
    )


def s6(fx):
    ref, cand, _ = fx[SNAP]
    big = 2**60 + 1024 * np.arange(N, dtype=np.int64)
    ref["SimulationHaloIndex"] = big
    cand["MostBoundID"] = big
    cand["MostBoundID"][0:6] ^= 1
    as_float = cand["MostBoundID"][0:6].astype(np.float64) == big[0:6].astype(np.float64)
    if not np.all(as_float):
        raise AssertionError("S6: the IDs must be indistinguishable in float64")
    return (
        "64-bit integers: MostBoundID above 2^60 differing only in the lowest bit in 6 galaxies",
        "fail",
        ["Snap 63: int:SimulationHaloIndex"],
        [
            fact(
                "SimulationHaloIndex exactly equal",
                path_prop("SimulationHaloIndex", "exact_equal"),
                N - 6,
                N,
            )
        ],
    )


# ---------------------------------------------------------------------------
# The history-array controls (the README's *History arrays* paragraph): S8a passes the
# arrays as written; each S10 control perturbs one array at snapshot 63 or 16 and keeps
# the other snapshots as written. Every count below is over the 1000 galaxies' L = 64
# elements, 64,000 per array and snapshot.
# ---------------------------------------------------------------------------

#: The elements of one history array at one snapshot.
ELEMENTS = N * L

#: The snapshot at which a history control wants empty bins: 17 non-empty (k = 0 to 16).
EARLY = 16


def _history_facts(ds, snap, within, m_sig, within_sig, gates):
    """The facts of one history array at one snapshot: its counts and its two gates."""
    return [
        fact("%s within" % ds, path_prop(ds, "within_tolerance", snap), within, ELEMENTS),
        fact("%s significant elements" % ds, path_prop(ds, "M_sig", snap), m_sig),
        fact(
            "%s within over its significant elements" % ds,
            path_prop(ds, "within_tolerance_sig", snap),
            within_sig,
            m_sig,
        ),
        fact(
            "over_elements gate passed",
            path_threshold("float:%s:over_elements" % ds, snap),
            gates[0],
        ),
        fact(
            "over_elements_sig gate passed",
            path_threshold("float:%s:over_elements_sig" % ds, snap),
            gates[1],
        ),
    ]


def _scale_elements(cand, prop, rows, columns, factor):
    """Multiply elements of a float32 history member by ``factor`` (in float64)."""
    block = cand[prop][rows, columns].astype(np.float64) * factor
    cand[prop][rows, columns] = block.astype(np.float32)


def s8a(fx):
    items = [
        {"path": path_prop(ds, "bit_identical", s), "equals": ELEMENTS}
        for s in cl.T1_SNAPSHOTS
        for ds in HISTORIES
    ]
    group = {
        "label": "every element of every history array bit-identical (%d arrays x 8 snapshots)"
        % len(HISTORIES),
        "items": items,
    }
    return ("history arrays: the arrays as written", "pass", [], [], [group, checked_group()])


def s10a(fx):
    cand = fx[SNAP][1]
    _scale_elements(cand, "SFHMassDisk", slice(None), slice(0, 6), 1.01)
    _scale_elements(cand, "SFHMassDisk", slice(0, 400), 6, 1.01)
    return (
        "history gates at exactly 90%: SFHMassDisk x 1.01 at 63 in bins 0-5 of every galaxy "
        "and bin 6 of 400 (6,400 of 64,000 elements, all significant)",
        "pass",
        [],
        _history_facts("SFHMassDisk", SNAP, 57600, ELEMENTS, 57600, (True, True)),
    )


def s10b(fx):
    fx[EARLY][0]["MHMetalsDisk"][:] = 0.0
    fx[EARLY][1]["MHMetalsDisk"][:] = 5e-11
    return (
        "history zero band: MHMetalsDisk reference 0 and candidate 5e-11 in every element at 16",
        "pass",
        [],
        _history_facts("MHMetalsDisk", EARLY, ELEMENTS, 0, 0, (True, True)),
    )


def s10c(fx):
    _scale_elements(fx[EARLY][1], "SFHMassDisk", slice(None), slice(15, 17), 1.01)
    return (
        "history wrong in a few non-empty bins: SFHMassDisk x 1.01 at 16 in bins 15 and 16 "
        "(62/64 within, 15/17 significant within)",
        "fail",
        ["Snap 16: float:SFHMassDisk:over_elements_sig"],
        _history_facts("SFHMassDisk", EARLY, 62000, 17000, 15000, (True, False)),
    )


def s10c2(fx):
    _scale_elements(fx[EARLY][1], "SFHMassDisk", slice(None), 16, 1.01)
    return (
        "history wrong in one non-empty bin: SFHMassDisk x 1.01 at 16 in bin 16 "
        "(63/64 within, 16/17 significant within)",
        "pass",
        [],
        _history_facts("SFHMassDisk", EARLY, 63000, 17000, 16000, (True, True)),
    )


def s10d(fx):
    fx[EARLY][1]["SFHMassBulge"][:, 17:21] = 2e-10
    return (
        "history filled where SAGE26 is empty: SFHMassBulge candidate 2e-10 at 16 in bins "
        "17-20 (60/64 within, 17/21 significant within)",
        "fail",
        ["Snap 16: float:SFHMassBulge:over_elements_sig"],
        _history_facts("SFHMassBulge", EARLY, 60000, 21000, 17000, (True, False)),
    )


def s10e(fx):
    ref, cand, _ = fx[SNAP]
    cand["SFHMassDisk"][:, :-1] = ref["SFHMassDisk"][:, 1:]
    cand["SFHMassDisk"][:, -1] = 0.0
    return (
        "history shifted by one bin: SFHMassDisk candidate column k holds the reference's "
        "column k + 1 at 63 (column 63 holds 0)",
        "fail",
        [
            "Snap 63: float:SFHMassDisk:over_elements",
            "Snap 63: float:SFHMassDisk:over_elements_sig",
        ],
        _history_facts("SFHMassDisk", SNAP, 0, ELEMENTS, 0, (False, False)),
    )


def s10f(fx):
    for side in (0, 1):
        fx[SNAP][side]["MHMetalsDisk"][:, 0:13] = np.nan
    return (
        "history non-finite: MHMetalsDisk NaN on both sides at 63 in bins 0-12 of every galaxy",
        "pass",
        [],
        _history_facts("MHMetalsDisk", SNAP, ELEMENTS, ELEMENTS, ELEMENTS, (True, True)),
    )


def s10g(fx):
    fx[EARLY][1]["MHMetalsDisk"][:] = np.nan
    return (
        "history non-finite: MHMetalsDisk NaN in every candidate element at 16",
        "fail",
        [
            "Snap 16: float:MHMetalsDisk:over_elements",
            "Snap 16: float:MHMetalsDisk:over_elements_sig",
        ],
        _history_facts("MHMetalsDisk", EARLY, 0, ELEMENTS, 0, (False, False)),
    )


# ---------------------------------------------------------------------------
# The checked datasets' pass control (rule 7): S12l gives the four reference arrays
# arbitrary values at every snapshot; they are never compared or gated, so the verdict is
# S0's.
# ---------------------------------------------------------------------------


def s12l(fx):
    rng = np.random.default_rng(12)
    for s in cl.T1_SNAPSHOTS:
        for ds in CHECKED_DS:
            values = (rng.standard_normal((N, L)) * 1e3).astype(np.float32)
            values[::7, ::5] = np.nan
            values[1::11, 3] = np.inf
            values[2::13, 7] = -np.inf
            fx[s][0][ds] = values
    return (
        "checked datasets with arbitrary values: the four reference arrays random, with NaN "
        "and infinities, at every snapshot",
        "pass",
        [],
        [],
        [checked_group()],
    )


# ---------------------------------------------------------------------------
# The reported-value controls (S13): the abs transform of ``SimulationHaloIndex`` (rule 8
# and the field map's ``transform``), the difference statistics of rule 11 and reading 1
# at planted values, and the uncompared reports of rule 7 with planted non-creation and
# non-finite values. Each acts on snapshot 63, except S13e, which also plants infinities
# at 16.
# ---------------------------------------------------------------------------

#: The rows whose candidate ``MostBoundID`` S13a and S13b negate.
NEGATED = slice(0, 100)

#: The rows of those in which S13b gives the reference a different positive value.
RENUMBERED = slice(0, 6)


def _negate_ids(fx):
    """Negate the candidate's ``MostBoundID`` on NEGATED: 100 of 1000 values negative."""
    ref, cand, _ = fx[SNAP]
    cand["MostBoundID"][NEGATED] = -ref["SimulationHaloIndex"][NEGATED]
    if np.count_nonzero(cand["MostBoundID"] < 0) != 100:
        raise AssertionError("S13a: the candidate must hold exactly 100 negative MostBoundID")


def s13a(fx):
    _negate_ids(fx)
    return (
        "abs transform: MostBoundID the negative of SimulationHaloIndex in 100 of 1000 galaxies "
        "(900 equal without the transform)",
        "pass",
        [],
        [
            fact(
                "SimulationHaloIndex exactly equal",
                path_prop("SimulationHaloIndex", "exact_equal"),
                N,
                N,
            ),
            fact("int gate passed", path_threshold("int:SimulationHaloIndex"), True),
        ],
    )


def s13b(fx):
    _negate_ids(fx)
    fx[SNAP][0]["SimulationHaloIndex"][RENUMBERED] += 1
    return (
        "abs transform: S13a with the reference SimulationHaloIndex one higher in 6 of the "
        "negated galaxies (994 equal)",
        "fail",
        ["Snap 63: int:SimulationHaloIndex"],
        [
            fact(
                "SimulationHaloIndex exactly equal",
                path_prop("SimulationHaloIndex", "exact_equal"),
                N - 6,
                N,
            ),
            fact("int gate passed", path_threshold("int:SimulationHaloIndex"), False),
        ],
    )


#: S13c's unit: the spacing of float32 values in [1, 2), so 1 + j * U is a float32 for an
#: integer j < 2**23 and its difference from 1, j * U, is exact in float64.
U = 2.0**-23

#: S13c's relative differences: (galaxies, j), the candidate ``StellarMass`` 1 + j * U
#: against a reference of 1. Sorted, the 1000 differences are U at positions 0-599, 2U at
#: 600-984, 4U at 985-994 and 1000U at 995-999, so the median (positions 499 and 500) is U,
#: the 99th percentile (989 and 990, linear interpolation) 4U, the 95th and 98th 2U, the
#: maximum 1000U and the mean 6.41U. 1000U = 1.2e-4 is outside rule 6's 1e-6, so 995 pairs
#: are within tolerance.
RELATIVE_LEVELS = ((600, 1), (385, 2), (10, 4), (5, 1000))


def s13c(fx):
    ref, cand, _ = fx[SNAP]
    ref["StellarMass"][:] = 1.0
    js = np.repeat([j for _, j in RELATIVE_LEVELS], [n for n, _ in RELATIVE_LEVELS])
    cand["StellarMass"] = (1.0 + js * U).astype(np.float32)
    if not np.array_equal(cand["StellarMass"].astype(np.float64) - 1.0, js * U):
        raise AssertionError("S13c: a candidate is not exactly 1 + j U")
    return (
        "relative-difference statistics: StellarMass reference 1, candidate 1 + j 2^-23 "
        "with j = 1 (600), 2 (385), 4 (10) and 1000 (5)",
        "pass",
        [],
        [
            fact("StellarMass within", path_prop("StellarMass", "within_tolerance"), 995, N),
            fact("StellarMass bit-identical", path_prop("StellarMass", "bit_identical"), 0, N),
        ],
    )


#: S13d's unit: 2**-40 (9.1e-13), a float32, inside rule 6's 1e-10 band with its multiples
#: below.
V = 2.0**-40

#: S13d's candidate ``HotGas`` against a reference of 0: (galaxies, value), in row order.
#: The ten non-finite values are the pairs reading 1 counts as ``pairs_nonfinite_candidate``;
#: the 990 finite ones have |m| = V (600, 500 of them negative), 2V (375), 4V (10) and 8V
#: (5), so sorted their median (positions 494 and 495 of 990) is V, their 99th percentile
#: (979 and 980) 4V, their 98th 2V and their mean 1.44V; without the absolute value the
#: median would be -V.
ZERO_LEVELS = (
    (5, np.nan),
    (3, np.inf),
    (2, -np.inf),
    (500, -V),
    (100, V),
    (375, 2 * V),
    (10, 4 * V),
    (5, 8 * V),
)

#: S13d's non-finite candidates, the first rows of ZERO_LEVELS.
NONFINITE = 10


def s13d(fx):
    ref, cand, _ = fx[SNAP]
    ref["HotGas"][:] = 0.0
    cand["HotGas"] = np.repeat([v for _, v in ZERO_LEVELS], [n for n, _ in ZERO_LEVELS])
    return (
        "zero-reference statistics: HotGas reference 0, candidate NaN (5), +inf (3), -inf (2), "
        "then -2^-40 (500), 2^-40 (100), 2^-39 (375), 2^-38 (10) and 2^-37 (5)",
        "fail",
        ["Snap 63: float:HotGas:over_M_sig"],
        [
            fact("HotGas within", path_prop("HotGas", "within_tolerance"), N - NONFINITE, N),
            fact("HotGas M_sig (the non-finite pairs)", path_prop("HotGas", "M_sig"), NONFINITE),
            fact(
                "HotGas within over M_sig",
                path_prop("HotGas", "within_tolerance_sig"),
                0,
                NONFINITE,
            ),
        ],
    )


def _uncompared_group(snap, expected):
    """Literal rule 7 summaries of the uncompared datasets at one snapshot."""
    items = [
        {"path": ["snapshot_tables", "snap=%d" % snap, "uncompared", ds, key], "equals": value}
        for ds, summary in expected.items()
        for key, value in summary.items()
    ]
    return {"label": "uncompared reports at %d, as planted" % snap, "items": items}


def s13e(fx):
    ref = fx[SNAP][0]
    ref["mergeType"][0:10] = 1
    ref["mergeType"][10:13] = 3
    ref["mergeIntoID"][0:7] = 42
    ref["mergeIntoID"][7] = 0
    ref["mergeIntoSnapNum"][0:5] = 37
    ref["g_max"][0:4] = 2.5
    ref["g_max"][4:6] = np.nan
    early = fx[EARLY][0]
    early["g_max"][0:2] = np.inf
    early["g_max"][2] = -np.inf
    early["g_max"][3] = 0.75
    # Written from the plants above: reading 9 counts NaN as non-zero, NaN differs from
    # the creation value 0, and the minimum and maximum of an array holding NaN are NaN.
    at_63 = {
        "mergeType": {"nonzero": 13, "min": 0, "max": 3, "creation_value": 0},
        "mergeIntoID": {"nonzero": 999, "min": -1, "max": 42, "creation_value": -1},
        "mergeIntoSnapNum": {"nonzero": 1000, "min": -1, "max": 37, "creation_value": -1},
        "g_max": {"nonzero": 6, "min": "nan", "max": "nan", "creation_value": 0},
    }
    for ds, count in (("mergeType", 13), ("mergeIntoID", 8), ("mergeIntoSnapNum", 5), ("g_max", 6)):
        at_63[ds]["differ_from_creation"] = count
    at_16 = {
        "mergeType": {"nonzero": 0, "differ_from_creation": 0},
        "g_max": {
            "nonzero": 4,
            "min": "-inf",
            "max": "inf",
            "creation_value": 0,
            "differ_from_creation": 4,
        },
    }
    return (
        "uncompared reports: mergeType, mergeIntoID, mergeIntoSnapNum and g_max given "
        "non-creation values at 63, with NaN in g_max, and g_max +inf and -inf at 16",
        "pass",
        [],
        [],
        [_uncompared_group(SNAP, at_63), _uncompared_group(EARLY, at_16)],
    )


#: The outliers CSV rows of a few controls, known from their construction: none for the
#: fixture as written, one per perturbed pair at snapshot 63 for S1b (101 StellarMass
#: pairs scaled by 1 + 1e-3), S1d (6 Len values incremented) and S6 (6 MostBoundID values
#: with the lowest bit flipped), and one per perturbed element at snapshot 16 for S10c
#: (bins 15 and 16 of 1000 galaxies' SFHMassDisk).
OUTLIER_ROWS = {
    "S0": {},
    "S12l": {},
    "S1b": {"Snap 63: StellarMass": 101},
    "S1d": {"Snap 63: Len": 6},
    "S6": {"Snap 63: SimulationHaloIndex": 6},
    "S10c": {"Snap 16: SFHMassDisk": 2 * N},
    "S13a": {},
    "S13b": {"Snap 63: SimulationHaloIndex": 6},
    "S13d": {"Snap 63: HotGas": NONFINITE},
}

#: The outliers CSV's ``index`` column for those rows, counted per value: empty for a
#: scalar property (S1b), the bin k for a history array (S10c).
OUTLIER_INDICES = {
    "S1b": {"Snap 63: StellarMass": {"": 101}},
    "S10c": {"Snap 16: SFHMassDisk": {"15": N, "16": N}},
}


def outlier_csv_s1b(fx):
    """S1b's CSV: one row per scaled galaxy i = 0 to 100 at 63, r its formula
    ``StellarMass`` and m = float32(1.001 r), in reference row order."""
    rows = []
    for i in range(101):
        r = formula("StellarMass", i, SNAP)
        rows.append(csv_row(SNAP, i, "StellarMass", None, "float", r, scaled(r, 1 + 1e-3)))
    return {"header": list(cl.OUTLIER_COLUMNS), "rows": rows}


def outlier_csv_s13b(fx):
    """S13b's CSV: the six renumbered galaxies at 63, r the reference's
    ``SimulationHaloIndex`` (one higher) and m the absolute value of the negated
    candidate."""
    rows = []
    for i in range(RENUMBERED.stop):
        r = simulation_halo_index(i, SNAP) + 1
        m = abs(-simulation_halo_index(i, SNAP))
        rows.append(csv_row(SNAP, i, "SimulationHaloIndex", None, "int", r, m, halo_index=r))
    return {"header": list(cl.OUTLIER_COLUMNS), "rows": rows}


def outlier_csv_s13d(fx):
    """S13d's CSV: the ten non-finite candidates at 63, r 0 and m NaN, +inf or -inf."""
    values = [np.nan] * 5 + [np.inf] * 3 + [-np.inf] * 2
    rows = [
        csv_row(SNAP, i, "HotGas", None, "float", np.float32(0.0), values[i])
        for i in range(NONFINITE)
    ]
    return {"header": list(cl.OUTLIER_COLUMNS), "rows": rows}


def outlier_csv_rows_s10c(fx):
    """Four of S10c's 2000 rows, ordered by reference row then index: galaxy 0's bins 15
    and 16 (rows 1 and 2) and galaxy 999's (rows 1999 and 2000), r the formula element
    and m = float32(1.01 r)."""
    pins = []
    for row, i, k in ((1, 0, 15), (2, 0, 16), (1999, 999, 15), (2000, 999, 16)):
        r = formula("SFHMassDisk", i, EARLY, k)
        cells = csv_row(EARLY, i, "SFHMassDisk", k, "float", r, scaled(r, 1.01))
        pins.append({"row": row, "cells": cells})
    return {"header": list(cl.OUTLIER_COLUMNS), "rows": pins}


#: The controls whose outliers CSV is stated whole, header and every row in order.
OUTLIER_CSV = {"S1b": outlier_csv_s1b, "S13b": outlier_csv_s13b, "S13d": outlier_csv_s13d}

#: The controls whose CSV header and some rows are stated.
OUTLIER_CSV_ROWS = {"S10c": outlier_csv_rows_s10c}


def _check_rows(name, fx, csv):
    """Each stated row's Type, position, ``SimulationHaloIndex`` and r, which ``csv_row``
    takes from the formulas, are those of a reference galaxy the control writes."""
    rows = csv["rows"]
    rows = [pin["cells"] for pin in rows] if rows and isinstance(rows[0], dict) else rows
    galaxies = {}
    for cells in rows:
        snap = int(cells[0])
        if snap not in galaxies:
            ref = fx[snap][0]
            columns = (ref[ds] for ds in ("Type", "Posx", "Posy", "Posz", "SimulationHaloIndex"))
            keys = zip(*columns, strict=True)
            galaxies[snap] = {tuple(cl.csv_text(v) for v in key): i for i, key in enumerate(keys)}
        i = galaxies[snap].get(tuple(cells[1:6]))
        if i is None:
            raise AssertionError("%s: a stated CSV row is no reference galaxy: %s" % (name, cells))
        stored = fx[snap][0][cells[6]][i]
        r = stored if cells[7] == "" else stored[int(cells[7])]
        if cl.csv_text(r) != cells[9]:
            raise AssertionError(
                "%s: a stated CSV row's r is not the reference's: %s" % (name, cells)
            )


#: The rule 11 difference statistics of a few controls, stated from their planted values:
#: ``{control: {snapshot: {dataset: statistics}}}``. A float32 rounding of the candidate
#: moves a relative difference d by at most 2^-24 (1 + d), below the 6e-8 and 6.1e-8
#: tolerances stated (S2a's d = 5e-7, S10c's d = 0.01); every other value is exact.
STATISTICS = {
    "S2a": {
        SNAP: {
            "StellarMass": statistics(
                N, approximately(5e-7, 6e-8), approximately(5e-7, 6e-8), 0, 0, None, None
            )
        }
    },
    "S3a": {
        SNAP: {
            "HotGas": statistics(
                0, None, None, N, 0, float(np.float32(5e-11)), float(np.float32(5e-11))
            )
        }
    },
    "S5a": {SNAP: {"ColdGas": statistics(N - 200, 0.0, 0.0, 0, 0, None, None)}},
    "S5b": {SNAP: {"ColdGas": statistics(N - 110, 0.0, 0.0, 0, 0, None, None)}},
    "S10c": {
        EARLY: {
            "SFHMassDisk": statistics(17 * N, 0.0, approximately(0.01, 6.1e-8), 47 * N, 0, 0.0, 0.0)
        }
    },
    "S13c": {SNAP: {"StellarMass": statistics(N, U, 4 * U, 0, 0, None, None)}},
    "S13d": {SNAP: {"HotGas": statistics(0, None, None, N - NONFINITE, NONFINITE, V, 4 * V)}},
}


def _printed(failed_at, n_cand=N, matched=N):
    """The printed per-snapshot table: every snapshot N_ref = N; snapshot 63 with the
    given N_cand, M and failed thresholds, every other N_cand = M = N and passed."""
    rows = []
    for s in cl.T1_SNAPSHOTS:
        if s == SNAP and failed_at:
            rows.append([s, N, n_cand, matched, "fail", list(failed_at)])
        else:
            rows.append([s, N, N, N, "pass", []])
    return rows


#: The table printed before the verdict line, for a pass control and three fail controls.
PRINTED_TABLES = {
    "S0": _printed(()),
    "S1f": _printed(("count", "matching_vs_n_ref"), n_cand=998, matched=998),
    "S1g": _printed(("matching_vs_n_cand",), n_cand=1001, matched=999),
    "S13b": _printed(("int:SimulationHaloIndex",)),
}

CONTROLS = (
    ("S0", s0),
    ("S1a", s1a),
    ("S1b", s1b),
    ("S1c", s1c),
    ("S1d", s1d),
    ("S1e", s1e),
    ("S1f", s1f),
    ("S1g", s1g),
    ("S2a", s2a),
    ("S2b", s2b),
    ("S3a", s3a),
    ("S3b", s3b),
    ("S3c", s3c),
    ("S4a", s4a),
    ("S4b", s4b),
    ("S5a", s5a),
    ("S5b", s5b),
    ("S5c", s5c),
    ("S6", s6),
    ("S8a", s8a),
    ("S10a", s10a),
    ("S10b", s10b),
    ("S10c", s10c),
    ("S10c2", s10c2),
    ("S10d", s10d),
    ("S10e", s10e),
    ("S10f", s10f),
    ("S10g", s10g),
    ("S12l", s12l),
    ("S13a", s13a),
    ("S13b", s13b),
    ("S13c", s13c),
    ("S13d", s13d),
    ("S13e", s13e),
)

#: The controls whose expectation also states that no threshold names a checked dataset
#: and no snapshot table compares one (``run_control.py``'s ``never_gated``).
NEVER_GATED = ("S0", "S8a", "S12l")


# ---------------------------------------------------------------------------
# The history-array error controls (rule 3): each alters the fixture as written so that
# the comparator must stop with ``error``, and returns (description, error message
# fragment, write_reference options).
# ---------------------------------------------------------------------------


def _member_length(cand, prop, length):
    """``cand`` with member ``prop`` stored with ``length`` elements (its first ones)."""
    fields = [
        (name, cand.dtype[name].base, (length,) if name == prop else cand.dtype[name].shape)
        for name in cand.dtype.names
    ]
    out = np.zeros(cand.shape[0], dtype=fields)
    for name in cand.dtype.names:
        out[name] = cand[name][:, :length] if name == prop else cand[name]
    return out


def s8b(fx):
    for s in cl.T1_SNAPSHOTS:
        fx[s][1] = _member_length(fx[s][1], "SFHMassDisk", L - 1)
    return (
        "history length: the candidate's SFHMassDisk member of length L - 1 = 63",
        "has 63 elements per galaxy, the reference's L is 64",
        {},
    )


def s8c(fx):
    return (
        "history length: the reference's SFHMassDisk NumSnapshots attribute 63",
        "NumSnapshots attribute 63, not L = 64",
        {"num_snapshots": {"SFHMassDisk": L - 1}},
    )


def s8d(fx):
    for s in cl.T1_SNAPSHOTS:
        fx[s][0]["SFHMassDisk"] = fx[s][0]["SFHMassDisk"][:, 0].copy()
    return (
        "history shape: the reference's SFHMassDisk written one-dimensional (its bin 0)",
        "the field map declares a history array, of shape (n, L) with L = 64",
        {},
    )


def s8e(fx):
    return (
        "history length: a reference without Header/snapshot_redshifts",
        "reference has no Header/snapshot_redshifts",
        {"redshifts": False},
    )


# ---------------------------------------------------------------------------
# The checked-dataset error controls (rules 3 and 7): each writes the reference's
# SFHMassICSDisrupt, at every snapshot, broken in one way, or adds an unknown dataset,
# and returns (description, error message fragment, write_reference options; an
# ``order`` or ``history`` option replaces the fixture's dataset order or its list of
# datasets given a NumSnapshots attribute).
# ---------------------------------------------------------------------------

#: The checked dataset the S12 error controls break.
BROKEN = "SFHMassICSDisrupt"

#: The unknown two-dimensional dataset S12i adds to the reference.
UNKNOWN = "SFHMassICSMerger"


def _break_checked(fx, change):
    """Replace the reference's BROKEN dataset with ``change(array)`` at every snapshot."""
    for s in cl.T1_SNAPSHOTS:
        fx[s][0][BROKEN] = change(fx[s][0][BROKEN])


def s12a(fx):
    return (
        "checked dataset absent: the reference without SFHMassICSDisrupt",
        "field-map datasets absent from reference Snap_63: ['%s']" % BROKEN,
        {"order": [ds for ds in ORDER if ds != BROKEN]},
    )


def s12b(fx):
    _break_checked(fx, lambda a: a[:, : L - 1].copy())
    return (
        "checked dataset width: the reference's SFHMassICSDisrupt of shape (n, L - 1)",
        "Snap_63/%s has shape (%d, %d); the field map declares it a checked dataset"
        % (BROKEN, N, L - 1),
        {},
    )


def s12c(fx):
    _break_checked(fx, lambda a: a[: N - 1].copy())
    return (
        "checked dataset rows: the reference's SFHMassICSDisrupt with n - 1 rows",
        "Snap_63/%s, a checked dataset, has %d rows, not the group's galaxy count n = %d"
        % (BROKEN, N - 1, N),
        {},
    )


def s12d(fx):
    _break_checked(fx, lambda a: a.astype(np.float64))
    return (
        "checked dataset type: the reference's SFHMassICSDisrupt stored as float64",
        "Snap_63/%s, a checked dataset, is stored as float64, not float32" % BROKEN,
        {},
    )


def s12e(fx):
    _break_checked(fx, lambda a: a.astype(np.int32))
    return (
        "checked dataset type: the reference's SFHMassICSDisrupt stored as int32",
        "Snap_63/%s, a checked dataset, is stored as int32, not float32" % BROKEN,
        {},
    )


def s12f(fx):
    _break_checked(fx, lambda a: a[:, 0].copy())
    return (
        "checked dataset rank: the reference's SFHMassICSDisrupt written one-dimensional",
        "Snap_63/%s has shape (%d,); the field map declares it a checked dataset" % (BROKEN, N),
        {},
    )


def s12g(fx):
    return (
        "checked dataset attribute: the reference's SFHMassICSDisrupt without NumSnapshots",
        "Snap_63/%s has no NumSnapshots attribute" % BROKEN,
        {"num_snapshots": {BROKEN: None}},
    )


def s12h(fx):
    return (
        "checked dataset attribute: the reference's SFHMassICSDisrupt NumSnapshots 63",
        "Snap_63/%s has NumSnapshots attribute %d, not L = %d" % (BROKEN, L - 1, L),
        {"num_snapshots": {BROKEN: L - 1}},
    )


def s12i(fx):
    for s in cl.T1_SNAPSHOTS:
        fx[s][0][UNKNOWN] = fx[s][0][BROKEN].copy()
    return (
        "unknown dataset: the reference with an extra (n, L) float32 dataset SFHMassICSMerger",
        "datasets with no field-map entry: ['%s']" % UNKNOWN,
        {"order": ORDER + [UNKNOWN], "history": REFERENCE_HISTORIES + [UNKNOWN]},
    )


ERROR_CONTROLS = (
    ("S8b", s8b),
    ("S8c", s8c),
    ("S8d", s8d),
    ("S8e", s8e),
    ("S12a", s12a),
    ("S12b", s12b),
    ("S12c", s12c),
    ("S12d", s12d),
    ("S12e", s12e),
    ("S12f", s12f),
    ("S12g", s12g),
    ("S12h", s12h),
    ("S12i", s12i),
)


def build(out, comparator):
    for name, make in CONTROLS:
        fx = base()
        result = make(fx)
        description, verdict, failures, facts = result[:4]
        groups = result[4] if len(result) > 4 else []
        snapshots = [(s, fx[s][0], fx[s][1], fx[s][2]) for s in cl.T1_SNAPSHOTS]
        own = cl.evaluate(snapshots, MAPPINGS, UNCOMPARED)
        if own["verdict"] != verdict or sorted(own["failures"]) != sorted(failures):
            raise AssertionError(
                "%s: the control's own evaluation (%s, %s) is not its design (%s, %s)"
                % (name, own["verdict"], own["failures"], verdict, failures)
            )
        for snap, by_dataset in STATISTICS.get(name, {}).items():
            for ds, stats in by_dataset.items():
                own["tables"][str(snap)]["properties"][ds].update(stats)
        cdir = os.path.join(out, name)
        os.makedirs(cdir)
        ref_path = os.path.join(cdir, "reference.hdf5")
        cl.write_reference(
            ref_path, {s: fx[s][0] for s in cl.T1_SNAPSHOTS}, ORDER, history=REFERENCE_HISTORIES
        )
        cl.write_candidate(
            os.path.join(cdir, "candidate"), {s: fx[s][1] for s in cl.T1_SNAPSHOTS}, PARTITIONS
        )
        digest = cl.sha256_file(ref_path)
        expect = {
            "verdict": verdict,
            "exit": 0 if verdict == "pass" else 1,
            "printed": "verdict: pass (not T1-eligible)" if verdict == "pass" else "verdict: fail",
            "t1_eligible": False,
            "failures": failures,
            "tables": own["tables"],
            "facts": facts,
            "groups": groups,
        }
        if name in OUTLIER_ROWS:
            expect["outlier_rows"] = OUTLIER_ROWS[name]
        if name in OUTLIER_INDICES:
            expect["outlier_indices"] = OUTLIER_INDICES[name]
        if name in NEVER_GATED:
            expect["never_gated"] = CHECKED_DS
        for key, builders in (("outlier_csv", OUTLIER_CSV), ("outlier_csv_rows", OUTLIER_CSV_ROWS)):
            if name in builders:
                expect[key] = builders[name](fx)
                _check_rows(name, fx, expect[key])
        if name in PRINTED_TABLES:
            expect["printed_table"] = PRINTED_TABLES[name]
        doc = cl.expectation(
            name,
            description,
            comparator,
            ref_path,
            digest,
            os.path.join(cdir, "candidate"),
            partitions=PARTITIONS,
            expect=expect,
        )
        cl.write_expectation(cdir, doc)
        print("built %-5s %s" % (name, description))
        if name == "S0":
            build_s0e(out, comparator, ref_path, os.path.join(cdir, "candidate"))
    for name, make in ERROR_CONTROLS:
        build_error_control(out, comparator, name, make)


def build_error_control(out, comparator, name, make):
    """Build one rule 3 error control: the fixture as altered by ``make``."""
    fx = base()
    description, error_contains, ref_options = make(fx)
    order = ref_options.pop("order", ORDER)
    history = ref_options.pop("history", REFERENCE_HISTORIES)
    cdir = os.path.join(out, name)
    os.makedirs(cdir)
    ref_path = os.path.join(cdir, "reference.hdf5")
    cl.write_reference(
        ref_path, {s: fx[s][0] for s in cl.T1_SNAPSHOTS}, order, history=history, **ref_options
    )
    candidate = os.path.join(cdir, "candidate")
    cl.write_candidate(candidate, {s: fx[s][1] for s in cl.T1_SNAPSHOTS}, PARTITIONS)
    doc = cl.expectation(
        name,
        description,
        comparator,
        ref_path,
        cl.sha256_file(ref_path),
        candidate,
        partitions=PARTITIONS,
        expect={"verdict": "error", "exit": 2, "error_contains": error_contains},
    )
    cl.write_expectation(cdir, doc)
    print("built %-5s %s" % (name, description))


def build_s0e(out, comparator, ref_path, candidate):
    cdir = os.path.join(out, "S0e")
    os.makedirs(cdir)
    doc = cl.expectation(
        "S0e",
        "S0's files with the T1 reference's digest as --reference-sha256 (rule 1)",
        comparator,
        ref_path,
        cl.import_comparator(comparator).T1_REFERENCE_SHA256,
        candidate,
        partitions=PARTITIONS,
        expect={
            "verdict": "error",
            "exit": 2,
            "error_contains": "does not equal --reference-sha256",
        },
    )
    cl.write_expectation(cdir, doc)
    print("built S0e   S0's files with the T1 reference's digest")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", required=True, help="new directory for the control directories")
    parser.add_argument("--comparator", required=True, help="compare_sage26.py to run")
    args = parser.parse_args(argv)
    os.makedirs(args.out, exist_ok=True)
    build(args.out, args.comparator)
    return 0


if __name__ == "__main__":
    sys.exit(main())
