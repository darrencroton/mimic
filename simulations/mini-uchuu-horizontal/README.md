# mini-Uchuu Simulation Package — Horizontal HDF5 (version 3)

This package declares the horizontal HDF5 on-disk record for the mini-Uchuu halo catalog, converted from its L-Halo binary files: one `snapshot_NNN.h5` file per snapshot holding that snapshot's whole halo population as a struct-of-arrays. The on-disk contract is version 3 of [`convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md`](../../convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md#version-3) (`format_version = 3`); this package conforms to that specification, never the other way around. It is one package per (simulation, source format) because a version 3 file's `/schema` declares the source's native units and precision and the reader checks this package's `halo_properties.yaml` against it, so each source format needs its own package. Its source is `simulations/mini-uchuu/` (L-Halo binary, `lhalo_binary`), and its results are promised equal to that package's only.

**Coverage: the whole simulation.** The dataset converts all 128 files `simulations/mini-uchuu/simulation_info.yaml` declares, `Uchuu400_Planck_lhalo_binary.0`–`Uchuu400_Planck_lhalo_binary.127`, so every tree is present (every L-Halo tree is complete within one file). The shipped vertical run file `halos-only_mini-uchuu.yaml` reads only files 0–3 so that it stays quick to run, so the package's parity gate runs a scratch copy of it with the input range set to 0–127 and nothing else changed, and checks that both runs record that range.

- `simulation_info.yaml`: input paths, snapshot list path, cosmology, units, box size and particle mass — identical to `simulations/mini-uchuu/simulation_info.yaml`'s physical values. `first_file`/`last_file` (0–127) declare the full simulation extent, as the vertical package does; the horizontal reader ignores them and derives its file set from the snapshot list, and `mimic-plot` uses the extent as the denominator of the volume fraction (the run file's `input.first_file`/`last_file` give the numerator, the files processed)
- `halo_properties.yaml`: the payload field contract — every `/halos` dataset the converter's `/schema` declares for this route, with the same type, units and `h_convention` — in particular `M_Crit200` as float `1e10 Msun/h`, plus the five link roles declared `long long` (version 3 stores links as int64 snapshot-local indices) and checked against the v3 format's fixed table rather than `/schema`. `SourceHaloID`, the three target-snapshot columns and the `ForestIndex`/`HaloRankInForest` identity arrays are reader-owned arrays whose type the version 3 format table fixes, not the package, so they are deliberately not declared here. Declaration order mirrors the vertical package's, because it fixes the output record's field order
- `mini-uchuu.a_list`: 50 snapshot scale factors, an exact copy of `simulations/mini-uchuu/mini-uchuu.a_list`
- `_tests/integration/test_schema_conformance.py`: checks the compiled declarations against the converter's own `/schema` derivation for this route (no data needed) and against the real dataset's `/schema` when present
- `_tests/scientific/test_cross_format_identity.py`: the parity gate (below)
- `plot_profile.yaml`: simulation-specific plotting axis limits and defaults, a copy of `simulations/mini-uchuu/plot_profile.yaml` (same box) with the package name changed; `mimic-plot.py` discovers it from `simulations/<simulation.name>/`
- `snapshots/`: symlink to the converted dataset directory (machine-local, not tracked; `snapshots/` itself is gitignored)

## Data provenance

The dataset is not primary data. It was made by `convert/mimic-convert/convert_trees.py` from the `mini-uchuu` L-Halo files, `Uchuu400_Planck_lhalo_binary.0`–`.127`, all 128 files, the same files that `simulations/mini-uchuu/` reads (see [its README](../mini-uchuu/README.md)), using that package's converter profile (`column_mapping_sha256 5a74a2e07eca5f3a5fef5e02b75e15c821f94370606d7608b25f082f9f5654b1`). Links, offsets and remapping keys are carried at native converter precision (int64); payload fields keep their native L-Halo binary storage type and units, in particular `M_Crit200` as float32 in `1e10 Msun/h`.

Converted: 1,451,359,554 halos across 50 snapshots and 25,843,142 forests, with no gapped links (`links_adjacent = 1`). The largest snapshot holds 39,798,251 halos and the largest `HaloRankInForest` is 770,679. The producer validation battery passed, and the dataset occupies 204.0 GB (140.6 B/halo). These figures are the whole simulation's.

Cosmology, box size and particle mass match `simulations/mini-uchuu/simulation_info.yaml` exactly.

## Main branch, halo mass and `Len`

The conversion keeps the source's links, mass and `Len` as they are stored: it does not choose the main branch again or derive `Len` ([V3 Ordering Contracts](../../convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md#v3-ordering-contracts); `convert/mimic-convert/adapters/lhalo_binary.py`). What they are is in [`mini-uchuu`](../mini-uchuu/README.md#main-branch-halo-mass-and-len). In short, `M_Crit200` holds the Consistent-Trees `mvir`, not the M200c that `halo_properties.yaml` calls it, and `Len` is derived from that mass, not the particle count it is described as.

## Regenerating the dataset

The source is the `mini-uchuu` L-Halo set; [the converter manual's mini-Uchuu example](../../convert/mimic-convert/CTREES-TO-LHALO.md#example-the-mini-uchuu-set) makes it from the Consistent-Trees ASCII trees. Point `simulations/mini-uchuu/snapshots` at it, since `ingest` below reads its source through `--source-dir "$S/snapshots"`. `ingest` refuses L-Halo files carrying the flyby-demotion signature, as earlier mini-Uchuu copies do, unless `--allow-flyby-signature` is given; a dataset converted from them should be remade from the current files.

Run the converter phases in order against the vertical package, emitting to a workdir outside the repository, then install the written snapshot files at the permanent destination. The converter's default `--memory-budget-mb` of 2048 is refused for this inventory (its per-tree inventory term alone is larger), so pass a larger budget on `ingest`; the value is recorded in the workdir and `transpose` reuses it.

```bash
C="mimic_venv/bin/python convert/mimic-convert/convert_trees.py"
S=simulations/mini-uchuu
W=/path/to/scratch/convert-workdir
D=/path/to/mini-uchuu-horizontal

$C ingest --workdir "$W" --source-format lhalo_binary --memory-budget-mb 32768 \
    --simulation-info "$S/simulation_info.yaml" --a-list "$S/mini-uchuu.a_list" \
    --column-map "$S/converter_columns.yaml" \
    --halo-properties "$S/halo_properties.yaml" --source-dir "$S/snapshots" \
    --tree-name Uchuu400_Planck_lhalo_binary --first-file 0 --last-file 127
$C transpose --workdir "$W"
$C write --workdir "$W" --simulation-info "$S/simulation_info.yaml"
$C report --workdir "$W" --memory-budget-mb 8192 --spill-dir /path/to/scratch/spill

mkdir -p "$D"
cp "$W"/write/attempt_*/snapshot_*.h5 "$W"/write/attempt_*/forests.h5 "$D"/
```

`report` runs the producer validation battery itself and writes `conversion_report.{json,txt}`, so a separate `validate` would repeat it. Do not browse the workdir in Finder while the conversion runs: macOS writes `.DS_Store` files into the directories the converter checks, and the converter refuses a directory that holds anything it did not write.

The four phases take about 4 hours together, and the workdir needs a volume with well over a terabyte free.

`convert/mimic-convert/README.md` documents the workdir layout, resume semantics, memory budgeting and independent comparison tooling.

## Setting up the snapshots symlink

```bash
ln -s /path/to/mini-uchuu-horizontal simulations/mini-uchuu-horizontal/snapshots
```

The directory must hold `snapshot_000.h5` … `snapshot_049.h5` and `forests.h5`. The symlink is machine-local and gitignored; nothing in the repository ships the converted dataset.

## Running this package

Shipped run files pair this package with `halos-only` and `sage16`; `make generate` and `make validate-modules` pass for the `halos-only` pairing, and the package's parity gate covers `halos-only` only. The run files declare `input.first_file: 0` and `last_file: 127`, the files the dataset covers; the horizontal reader ignores them, and they set the range the output records and the files-processed numerator of `mimic-plot`'s volume fraction.

```bash
make MODEL=halos-only SIMULATION=mini-uchuu-horizontal
./mimic models/halos-only/input/halos-only_mini-uchuu-horizontal.yaml
```

## Parity gate

`_tests/scientific/test_cross_format_identity.py` builds `halos-only` for `mini-uchuu` and for this package in isolated worktrees at HEAD, runs both over files 0–127 (the vertical side through a scratch copy of `halos-only_mini-uchuu.yaml` that overrides its shipped 0–3 range to 0–127) under fixed and dynamic timesteps, and requires per-`UniqueGalaxyID` bitwise identity of every output field at every output snapshot, compared by `scripts/compare_cross_format_identity.py`. It fails, rather than skipping, when either dataset is absent or is not the pinned conversion, and it needs the scratch space its `required_free_bytes` pins. It is registered only when this package is selected:

```bash
make MODEL=halos-only SIMULATION=mini-uchuu-horizontal tests-scientific
```

The recorded gate of 2026-11-22 passed: over all 128 files (adjacent links), 299,210,551 galaxies over output snapshots 7, 8, 10, 12, 16, 23, 28 and 49, bitwise identical per `UniqueGalaxyID` in all 20 fields with no tolerance, under fixed and dynamic timesteps; the gate took about 35 minutes, and the horizontal run's retention pool held at most 47.1 GB. It is `halos-only` evidence for this route against its own source format only: no identity with any other micro-Uchuu, Millennium or Uchuu packaging is claimed, and no `sage16` parity is claimed.

## Related packages

- `simulations/mini-uchuu/` — the same halos in L-Halo binary, the conversion source and the cosmology reference
- `simulations/micro-uchuu-horizontal/` — the complete micro-Uchuu L-Halo version 3 package
