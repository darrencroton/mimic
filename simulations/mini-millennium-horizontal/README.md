# mini-Millennium Simulation Package — Horizontal HDF5 (version 3)

This package declares the horizontal HDF5 on-disk record for the mini-Millennium halo catalog: one `snapshot_NNN.h5` file per snapshot holding that snapshot's whole halo population as a struct-of-arrays. The on-disk contract is version 3 of [`convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md`](../../convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md#version-3) (`format_version = 3`); this package conforms to that specification, never the other way around.

- `simulation_info.yaml`: input paths, snapshot list path, cosmology, units, box size, and particle mass — identical to `simulations/mini-millennium/simulation_info.yaml`'s physical values
- `halo_properties.yaml`: the payload field contract — every `/halos` dataset the converter's `/schema` declares, with the same type, units and `h_convention` as `simulations/mini-millennium/converter_columns.yaml` selects, plus the five link roles declared `long long` (version 3 stores links as int64 snapshot-local indices) and checked against the v3 format's fixed table rather than `/schema`. `SourceHaloID`, the three target-snapshot columns and the `ForestIndex`/`HaloRankInForest` identity arrays are reader-owned arrays whose type the version 3 format table fixes, not the package, so they are deliberately not declared here
- `mini-millennium.a_list`: 64 snapshot scale factors, an exact copy of `simulations/mini-millennium/mini-millennium.a_list`
- `plot_profile.yaml`: simulation-specific plotting axis limits and defaults, a copy of `simulations/mini-millennium/plot_profile.yaml` (same box) with the package name changed; `mimic-plot.py` discovers it from `simulations/<simulation.name>/`
- `snapshots/`: symlink to the converted dataset directory (machine-local, not tracked; `snapshots/` itself is gitignored)

## Data provenance

The dataset is not primary data. It was produced offline by `convert/mimic-convert/convert_trees.py` from the same `trees_063.0`–`trees_063.7` L-Halo binary files that `simulations/mini-millennium/` reads, at converter commit `83e3781ba1a47eb8f1eb41e4bae78bf891e274c0`, using the `simulations/mini-millennium/converter_columns.yaml` profile (`column_mapping_sha256 5a74a2e07eca5f3a5fef5e02b75e15c821f94370606d7608b25f082f9f5654b1`). Links, offsets and remapping keys are carried at native converter precision (int64); payload fields keep their native L-Halo storage type and units, in particular `M_Crit200` as float32 in `1e10 Msun/h`. No `fix_flybys`-style demotion or spin renormalisation is applied — version 3 preserves the source's own topology and values exactly.

Cosmology, box size and particle mass match `simulations/mini-millennium/simulation_info.yaml` exactly: Ωm 0.25, ΩΛ 0.75, h 0.73, box 62.5 Mpc/h, particle mass 0.0860657 × 10¹⁰ Msun/h.

Converted from all eight locally present `trees_063.<N>` files (the package's complete inventory, `first_file: 0`–`last_file: 7` in `simulations/mini-millennium/simulation_info.yaml`): 1,533,122 halos across 64 snapshots and 29,585 forests, with 29,291 gapped `Descendant` links (longest span 2, `links_adjacent = 0`). The producer validation battery (`convert/mimic-convert/convert_trees.py validate`) passed all 20 checks.

## Main branch, halo mass and `Len`

The conversion keeps the source's links, mass and `Len` as they are stored: it does not choose the main branch again or derive `Len` ([V3 Ordering Contracts](../../convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md#v3-ordering-contracts); `convert/mimic-convert/adapters/lhalo_binary.py`). What they are is in [`mini-millennium`](../mini-millennium/README.md#main-branch-halo-mass-and-len).

## Regenerating the dataset

Run the converter phases in order against the vertical mini-Millennium package, emitting to a workdir outside the repository, then install the written snapshot files at the permanent destination:

```bash
S=simulations/mini-millennium
W=/path/to/scratch/convert-workdir-v3
D=/path/to/mini-millennium-horizontal

mimic_venv/bin/python convert/mimic-convert/convert_trees.py ingest --workdir "$W" --source-format lhalo_binary \
    --simulation-info "$S/simulation_info.yaml" --a-list "$S/mini-millennium.a_list" \
    --column-map "$S/converter_columns.yaml" --halo-properties "$S/halo_properties.yaml" \
    --source-dir "$S/snapshots" --tree-name trees_063 --first-file 0 --last-file 7
mimic_venv/bin/python convert/mimic-convert/convert_trees.py transpose --workdir "$W"
mimic_venv/bin/python convert/mimic-convert/convert_trees.py write --workdir "$W" --simulation-info "$S/simulation_info.yaml"
mimic_venv/bin/python convert/mimic-convert/convert_trees.py validate --workdir "$W"
mimic_venv/bin/python convert/mimic-convert/convert_trees.py report --workdir "$W"

mkdir -p "$D"
cp "$W"/write/attempt_*/snapshot_*.h5 "$W"/write/attempt_*/forests.h5 "$D"/
```

`convert/mimic-convert/README.md` documents the workdir layout, resume semantics, memory budgeting and independent comparison tooling.

## Setting up the snapshots symlink

```bash
ln -s /path/to/mini-millennium-horizontal simulations/mini-millennium-horizontal/snapshots
```

The directory must hold `snapshot_000.h5` … `snapshot_063.h5` and `forests.h5`. The symlink is machine-local and gitignored; nothing in the repository ships the converted dataset.

## Running this package

Shipped run files pair this package with `halos-only`, `sage16`, `sage16rate`, `sage26`, `sage26rate` and `sham` (halo histories only), and `make generate`/`make validate-modules` pass for all six:

```bash
make MODEL=halos-only SIMULATION=mini-millennium-horizontal
./mimic models/halos-only/input/halos-only_mini-millennium-horizontal.yaml
```

**This route is runnable and gated.** The dataset carries 29,291 gapped `Descendant` links (`links_adjacent = 0`, longest span 2). The horizontal driver keeps each generation until its descendants' snapshot has been processed, so this dataset holds at most three generations at once. Its package-local gate, `_tests/scientific/test_cross_format_identity.py`, shows horizontal output bitwise identical per `UniqueGalaxyID` to the vertical `lhalo_binary` reader over the same eight files, on all six `{halos-only, sage16, sage26} × {fixed, dynamic}` legs. The gate passed all 11 stages and all six legs on real data with 29,291 gapped `Descendant` links, over output snapshots 16, 18, 20, 23, 27, 32, 37 and 63: `halos-only` matched 292,163 galaxies in all 20 fields under fixed and dynamic timesteps, `sage16` matched 187,832 (fixed) and 187,817 (dynamic) galaxies in all 42 fields, and `sage26` matched 187,838 galaxies in each of its two legs (fixed and dynamic) in all 79 fields, every one bitwise identical per `UniqueGalaxyID` with no tolerance, compared by `scripts/compare_cross_format_identity.py`. Run it on a machine holding both datasets with `make MODEL=halos-only SIMULATION=mini-millennium-horizontal tests-scientific`.

## Test fixtures

Six committed version 3 fixtures live under `_tests/data/`, each converted by `convert/mimic-convert/convert_trees.py` from a synthetic L-Halo source with mini-Millennium's cosmology, box and particle mass. The sources of the first five are written by `_tests/data/source/generate_sources.py`, and `_tests/data/regenerate.sh` rebuilds those five together; `sham_history/` has a generator and a `regenerate.sh` of its own:

- `worked_graph/` — one forest of five halos over five snapshots with gapped links, a FoF satellite and an empty snapshot; the generic test tiers run on it (`_tests/input/test_simulation.yaml`).
- `three_snapshot_chain/` — one progenitor chain spanning three snapshots.
- `adjacent/` — an all-adjacent dataset (`links_adjacent = 1`).
- `forest_blocks/` — six forests of unequal size (71 halos) over seven snapshots with snapshot 3 empty, gapped links, FoF satellites that merge and become orphans, and one forest holding 41% of the widest snapshot; the distributed identity gate (`make tests-distributed`) runs `halos-only`, `sage16`, `sage26`, `sham` and `hod` on it serially and under MPI through the `_tests/input/forest_blocks_<model>.yaml` run files (the made-up target mass functions of the `sham` one are in `_tests/data/sham_target/`), and its `array-fixture` leg (a `halos-only` test build) through `_tests/input/forest_blocks_array_fixture.yaml`, in which `test_fixture` writes the per-snapshot array `TestFixtureHistory` and creates records, whose arrays the gate compares across task and chunk counts and checks against the fixture's rules; and `_tests/integration/test_chunked_sweep.py` runs `halos-only` on it at several `forest_chunks` values.
- `wide_slab/` — one forest over two snapshots whose snapshot 0 holds 8,600 halos (one FoF group and one progenitor chain), wider than the reader's 8,192-row block, so `tests/unit/test_horizontal_v3_reader.c` reads ranges and scans `ForestIndex` across a block boundary.
- `sham_history/` — three small trees over six snapshots for the `sham` package's halo histories: major, minor and unmeasurable mergers, a skipped snapshot, a central with a negative catalogue mass, and a satellite that becomes a central again. It keeps both the L-Halo source (`source/`), which the vertical driver reads, and its conversion (`dataset/`), which the horizontal driver reads, so `models/sham/modules/_tests/test_integration_sham_history_pipeline.py` checks both against one table worked out by hand (`make tests-snapshot-global-sham` runs the horizontal case).

The first three and `wide_slab` are used by `make tests-horizontal-v3`, as is `forest_blocks` (through `test_chunked_sweep.py`).

## Related packages

- `simulations/mini-millennium/` — the same halos in L-Halo binary, the conversion source and the cosmology reference
