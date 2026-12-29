---
name: mimic-properties
description: Mimic's property system - the YAML metadata that generates all C structs, output schemas, and unit conversions. Load when a task involves core_properties.yaml, halo_properties.yaml, model_properties.yaml, parameter_units.yaml, adding/removing/renaming a galaxy or halo property, property fields (init_source, output_source, init_repeat, range, sentinels, h_convention, provides_core_role, output_convert), units and the reference basis, float vs double precision decisions, struct GalaxyData / RawHalo / HaloOutput, anything under src/include/generated/, "make generate", "make check-generated", generated-code drift, or transport/scratch properties between modules.
---

# Mimic Properties

Properties are declared in YAML and generated into C. The YAML is the single source of structural truth: struct fields, initialization, output records, HDF5 metadata, binary schemas, and unit conversions are all projections of it. You never edit generated files; you edit metadata and regenerate. This skill is the schema, the semantics, and the workflows.

## When to use / when NOT to use

Use for: any change to the four property/parameter metadata files, precision decisions, unit questions, generated-code questions, transport-field design.

Do NOT use for:
- How modules consume properties in C — see the `mimic-modules` skill.
- Simulation package structure and reader binding beyond the schema — see the `mimic-simulations-and-readers` skill.
- What a property means astrophysically — see the `mimic-sam-reference` skill.
- Whether the change is gated and what tests it needs — see `mimic-change-control` and `mimic-validation-and-qa`.

## First actions

1. Identify which file owns the property (table below) — ownership decides the blast radius and the bar.
2. Search source metadata and consumers before changing anything, excluding generated files unless you are specifically checking generator drift:

```bash
rg -n "<PropertyName>" src models simulations plot tests \
  --glob '*.{c,h,py,yaml}' \
  --glob '!src/**/generated/**' \
  --glob '!src/module_system/generated/**'
```
3. Read 2–3 neighboring entries in the target YAML and copy their key order and style.
4. After ANY edit: `make generate && make check-generated && make` (add `MODEL=<m> SIMULATION=<s>` uniformly for non-default pairs).

## 1. The three property files

| File | Owns | Generated into |
|---|---|---|
| `src/core/core_properties.yaml` | Minimum halo-tracking state every model needs, plus the `reference_units` block and the `required_inputs` roles | `struct Halo` core fields |
| `simulations/<SIM>/halo_properties.yaml` | The COMPLETE on-disk catalog record, **in on-disk order** | `struct RawHalo` (the binary record layout) + reader binding |
| `models/<MODEL>/model_properties.yaml` | Galaxy state the model's physics evolves (`galaxy_properties:` list) | `struct GalaxyData` |

One compiled set at a time (`MODEL=` + `SIMULATION=`). A property name must be unique across all three files; incompatible duplicates fail at generation. A name that is both an on-disk field and a core property (e.g. `SnapNum`, `Len`) is bound via `provides_core_role`, not duplicated.

The core `required_inputs` roles that a simulation package must bind with `provides_core_role`: `Descendant`, `FirstProgenitor`, `NextProgenitor`, `FirstHaloInFOFgroup`, `NextHaloInFOFgroup` (tree links), `SnapNum` (index), `Len` (count), `HaloMass` (mass). The generator emits `mimic_tree_get_<Role>()` accessors so core traversal never hard-codes catalog names, and a `mimic_tree_set_<Role>()` setter for each of the five link roles beside the getters (driver-only: the horizontal driver uses them to rebase links to local rows).

## 2. The per-property schema (as the generator enforces it)

From `scripts/generate_properties.py`. Required on every entry: `name` (valid C identifier), `type`, `units`, `description`, `output` (bool).

| Field | Allowed values / semantics |
|---|---|
| `type` | `int`, `float`, `double`, `long long`, the halo-only `vec3_float` and `vec3_int`, and the galaxy-only per-snapshot arrays `float_per_snapshot`, `double_per_snapshot`: one element per entry of the compiled simulation's snapshot list (`input.snapshot_list_file` in its `simulation_info.yaml`, counted as `read_snap_list()` counts; 64 Millennium, 50 Uchuu, 70 Shin-Uchuu), resolved at generation as `MIMIC_SNAPSHOT_ARRAY_LENGTH`. Member `<base> Name[MIMIC_SNAPSHOT_ARRAY_LENGTH]` in `GalaxyData` and `HaloOutput`, indexed directly by modules; every element initialised to `init_value`, carried whole by inheritance, never reset. Refused, naming the property and the key: the type on a core or catalog property; `init_repeat`, `output_convert`, `output_transform`, `sentinels`, `reservoir`; `init_source` other than `default`; `output_source` other than `galaxy_property` (either may be omitted); and, on an output property, `units` whose derived output conversion is not the identity (e.g. `1e10 Msun`), since it is written as held. `range` applies to every element. Cost: `N × sizeof(base)` per galaxy in memory, and per written record only when `output: true`. The galaxy record then depends on SIMULATION as well as MODEL (changing `SIMULATION` changes the generated code; `make check-generated` reports a stale build). A build declaring one refuses at start-up a run whose scale-factor list (`input.snapshot_list_file`, not `output.snapshot_list`) is longer than `N`, naming both counts and the path (`snapshot_list_exceeds_array_length()`, `src/core/init.c`); a shorter list leaves the later elements at `init_value`. Every test build declares `TestFixtureHistory` |
| `init_source` | `default` (requires `init_value`), `copy_from_tree`, `copy_from_tree_array`, `calculate` (requires `init_function`), `skip` |
| `output_source` | `copy_direct`, `copy_direct_array`, `recalculate` (requires `output_function` + `output_function_arg`), `conditional` (requires `output_condition` + `output_true_value` + `output_false_value`), `custom`, `galaxy_property` |
| `output_transform` | `log10` only |
| `output_convert` | Raw C expression escape hatch (e.g. `MimicConfig.UnitMass_in_g / MimicConfig.UnitTime_in_s * SEC_PER_YEAR / SOLAR_MASS`) — bypasses registry conversion |
| `init_repeat` | Galaxy properties only; requires `init_source: default`; marks the field a per-snapshot accumulator (section 3) |
| `range: [min, max]` | Inclusive physical validation range; emitted to `tests/generated/property_ranges.json` only for `output: true` properties |
| `sentinels: [v, ...]` | Values exempt from range checks AND from output conversion/transforms (e.g. `-1.0` for "never set") |
| `h_convention` | `carried` (h folded in, e.g. Mpc/h), `free` (physical, e.g. Mpc), `none` (h-independent, e.g. km/s); defaults from the unit registry |
| `source` | Catalog entries only: on-disk dataset/column name when it differs from `name` |
| `provides_core_role` | Catalog entries only: binds the field to a core `required_inputs` role |
| `notes` | Free text, documentary only — the generator ignores it |
| `reservoir` | Galaxy properties only: `{kind, total, parent}` entering the property in the generated reservoir table. `kind` is `reservoir`, `tracer` or `observer`; `total` (the conserved total's name) is required for a reservoir or tracer and refused for an observer, and must be identifier-like, matching `[A-Za-z_][A-Za-z0-9_]*` (no leading digit, spaces or hyphens); `parent` (the reservoir carrying a tracer) is required for a tracer and refused otherwise. Requires scalar `double`; no `init_repeat: true` on a reservoir or tracer. Refused: unknown keys, the mapping on halo/core/catalog properties, a tracer whose parent is missing, not a reservoir or in the same total, two tracers of one parent in one total, a total mixing reservoirs and tracers, members of one total with different `units` |

**There is no `transport:` key.** A transport/scratch field between modules is exactly: `output: false` + `init_repeat: true` + producer/consumer recorded in `notes`. That combination *is* the contract.

**There is no `bool` type; a flag is `type: int`, `init_source: default`, `range: [0, 1]`, `output_source: galaxy_property`.** `HODGhost` (`models/hod/model_properties.yaml`; 1 = scaffold row outside the sample, 0 = sample member) and `ShamGhost` (`models/sham/model_properties.yaml`; 1 = not a sample member) are the shipped instances: the module sets the flag on every row and clears it on the rows it admits, `init_value` is what a row holds when no module has run (0 for `HODGhost`, 1 for `ShamGhost`), the flag removes no row from the output (`sham` seeds every resolved subhalo and retires orphans; `hod` retains its Type 0 and Type 1 scaffold rows and creates sample satellites separately), and consumers (including the plots) select the sample with `== 0` (`sham`'s black hole mass function selects `BlackHoleMassStatus == 1` instead). State the meaning of 0 and 1 in `description`, since the output is read without the module.

## 3. Init and reset semantics — the code truth

Two generated functions in `src/include/generated/property_defs.h`, with distinct jobs:

- `init_galaxy_defaults(galaxy)` — full defaults for a **new** galaxy (called from `init_new_halo` in `src/core/inheritance.c`). Every galaxy property gets its `init_value` (e.g. `MergTime = 999.9`, `HaloBaryonFraction = -1.0`).
- `reset_galaxy_snapshot_accumulators(galaxy)` — zeroes only the `init_repeat: true` fields. Called at `src/core/inheritance.c:30`, inside progenitor deep-copy — i.e. **once per snapshot interval at inheritance time, NOT once per substep**. (Currently 13 fields in `sage16`: InfallingGas, CoolingGas, NewStellarMass, StarFormationRate, QuasarModeBHaccretionMass, SupernovaReheatedMass, SupernovaEjectedMass, Cooling, Heating, Rcool, CoolingLambda, SupernovaOutflowRate, UnstableDiskGasFraction.)

Practical consequences: accumulators like `StarFormationRate` accumulate across all substeps within a snapshot interval and reset at the next snapshot's inheritance; a transport value persists across substeps unless its consumer zeroes it — which is why apply-modules explicitly zero what they commit (e.g. `sage_apply_cooling` zeroes `CoolingGas`; `sage_apply_metal_enrichment` consumes and zeroes `NewStellarMass`). When you add an `init_repeat` field, decide who zeroes it intra-snapshot, or document that carryover across substeps is intended.

## 4. Units and the reference basis

Mimic runs in one fixed internal basis declared under `reference_units` in `src/core/core_properties.yaml`: mass `1e10 Msun/h`, length `Mpc/h`, velocity `km/s`, time derived (length/velocity), all `carried` except velocity (`none`). `reference_units` also declares derived (composite) dimensions available for property declarations (currently `specific_angular_momentum`, `Mpc/h km/s`); these are not additional basis elements — mass/length/velocity/time remains the complete dimensional basis. Catalogue fields and simulation scalars declare `units` (+ optional `h_convention`; a scalar given as a bare number declares none and is taken to be in reference units already) and are converted at the boundary by generated code, as is a module parameter loaded through an `*_INTERNAL` macro (`src/include/generated/unit_registry.h` for catalog fields; `parameter_unit_conversions.h` + `*_INTERNAL` macros for parameters declared in `models/<MODEL>/parameter_units.yaml` — name/type[`double` only]/units/h_convention; no shipped model package declares one today (sage16, hod and sham use no `*_INTERNAL` loader: `hod` reads nine ordinary doubles plus the integer seed `HODSeed`, and the `sham` modules ordinary doubles, integers and strings, in the units their READMEs state)). An `*_INTERNAL` loader converts only a parameter that `parameter_units.yaml` declares and returns an unlisted one unchanged, without an error, so a dimensional parameter left out of the file keeps its supplied units. Ordinary loaders return the supplied value in the module's documented convention; `sham`, for example, converts a published mass function from its reference `h` to the simulation's `h` itself.

Registered unit labels (the ONLY valid `units:` values; generation fails loudly on unknown labels): `dimensionless`, `index`, `identifier`, `count`, `particles`, `Internal`, `dex`, `Msun`, `Msun/h`, `1e10 Msun`, `1e10 Msun/h`, `cm`, `kpc`, `kpc/h`, `Mpc`, `Mpc/h`, `cm/s`, `km/s`, `s`, `yr`, `Myr`, `Myr/h`, `Gyr`, `Gyr/h`, `erg`, `erg/s`, `log10(erg/s)`, `Msun/yr`, `Msun/Gyr`, `erg cm^3/s`, `Mpc/h km/s`. To add a label, extend `UNIT_REGISTRY` in `scripts/generate_properties.py` with its dimension, cgs magnitude, and default h_convention. Conversion rule: linear cgs scale plus a `Hubble_h` factor when source and target are both h-dependent but differ between `carried` and `free`; `none` cannot convert to/from h-dependent conventions. Time-unit conversions are deliberately rejected (reference time is derived).

## 5. Precision policy (doctrine, with the history)

`type:` is a scientific decision. The settled policy (full stories in `mimic-failure-archaeology`):

1. **Core and simulation halo properties default to `double`.** They serve every model. The prior `float` choice masked a real bug: a float-rounded comparison in inheritance (`descendant->virial_mass > halo->Mvir`) could freeze an orphan's preserved Rvir/Vvir on the wrong branch (fixed by the 2026-07-01 widening).
2. **Catalog fields match the SOURCE data's real precision.** Rockstar/Consistent-Trees ASCII carries ~7 significant figures; storing it in `double` adds nothing. This was investigated and settled as don't-widen (`mimic-failure-archaeology`, incident 4) — check actual catalog values, not a reader's C variable type, before widening.
3. **Model accumulators default to `double` in new models** (and a property that declares `reservoir:` must be a scalar `double`, so a `float` reservoir such as sage16's cannot take part in a rate phase without a precision change that package has not made). sage16's reservoirs stay `float` ONLY for byte-parity with original SAGE — the YAML's own comments say which and why. Never inherit that choice into a new model package.
4. **Widening a stored field is incomplete until every local copy is chased.** After the core widening, `sage_reincorporation.c` still copied values into local `float`s, silently re-narrowing them; only the FULL test suite caught it (`mimic-failure-archaeology`, incident 3). After any precision change: `grep` the modules for local copies of the field, then run the full suite.

## 6. What generation produces

`make generate` runs `scripts/generate_properties.py`, which writes into `src/include/generated/`: `property_defs.h` (structs + init/reset inline functions), `reservoir_table.h` (the galaxy properties that declare `reservoir:`, in YAML order: index enumeration, `{name, offsetof(struct GalaxyData, …), kind, parent, total}` table, total names and counts; zero counts and NULL accessors when nothing declares one, as in a production build of any shipped package but `sage16rate` and `sage26rate`; test builds carry the seven `RateFixture*` fixture properties), `raw_halo_defs.h`, `tree_property_accessors.h`, `reference_units.h`, `unit_registry.h`, `parameter_unit_conversions.h`, `populate_halo_payload.inc`, `read_tree_hdf5_properties.inc`, `catalog_field_metadata.inc`, `copy_to_output.inc`, `output_schema_writer.inc` (the binary schema), `hdf5_field_count.inc`, `hdf5_field_definitions.inc`, `hdf5_field_metadata.inc`, `property_test_helpers.h`; plus `tests/generated/property_ranges.json`. Every file embeds a `Source MD5:` header; `make check-generated` recomputes and compares (that is the drift check — never diff generated files by eye).

**Per-snapshot arrays**, only when a galaxy property declares one (a build with none generates what it would without the types, apart from the digest): `property_defs.h` gains `MIMIC_SNAPSHOT_ARRAY_LENGTH`, the array member in `GalaxyData` and `HaloOutput`, and an element loop in `init_galaxy_defaults()`; `copy_to_output.inc` an element copy; `hdf5_field_definitions.inc` one `H5Tarray_create` type per base type in use, stored in `src/io/output/hdf5.c`'s handle list and closed by `free_hdf5_ids()` at output teardown (an array is one compound member of array type, `(ngal, N)` in h5py); `hdf5_field_count.inc` and `hdf5_field_metadata.inc` one row per array, same columns as any property; `output_schema_writer.inc` `shape: [N]` with offset and size (`metadata_type` carries the type string); `property_test_helpers.h` element loops; `property_ranges.json` the property's `length`. The length rule lives once in `scripts/snapshot_arrays.py`, shared by `generate_properties.py` and `check_generated.py`; when an array is declared, the length, the snapshot list's path and the helper's own path and bytes join both scripts' source hash, so an edited list regenerates and `make check-generated` catches a stale build.

**Both `src/include/generated/` and `tests/generated/` are gitignored, so `git diff` and `git status` can never verify them** — they show nothing whether generation is correct, stale, or absent. Use `make check-generated` (without `TEST_BUILD=yes`, which hashes a different input set) and read the files directly. Note the provenance hash lands in three shapes, not one: the `Source MD5:` comment header, a runtime JSON value inside `output_schema_writer.inc` that reaches every run's `metadata/output_schema.json`, and headerless `tests/generated/property_ranges.json`.

Known quirk: `tests/generated/module_sources.mk` exists on disk but is a **stale legacy artifact no current generator writes** (init/reset logic moved into `property_defs.h` inline functions). Don't chase it as drift and don't hand-edit it. The Makefile's `GENERATED_HEADERS` **no longer names any of that class**: `init_halo_properties.inc` and `init_galaxy_properties.inc` were verified orphaned on both ends (no generator writes them, no C source includes them), removed from `GENERATED_HEADERS`, and moved to `archive/orphaned-generated/` on 2026-08-13; `reset_galaxy_properties.inc` was verified the same way and archived there on 2026-08-14. Because `src/include/generated/` is gitignored, an older worktree may still carry any of them.

Generation is hash-gated: the Makefile re-runs the generator every build (stamp + FORCE), and the generator itself no-ops when the MD5 of generator+YAMLs matches `build/generated/property_hash.txt`.

## 7. Workflows

**Add a galaxy property** (model-owned; commonest case):

```bash
# 1. Add the entry to models/sage16/model_properties.yaml next to similar fields,
#    copying neighbor key order. Decide: output? init_value? init_repeat? range/sentinels?
make generate && make check-generated && make
# 2. Use the new field in module code (gal-><Name>); declare it in that module's
#    dependencies.properties; make validate-modules
# 3. Tests: initialization/reset/output behavior + physics use (mimic-validation-and-qa)
# Delegate this full-suite run unless you are the test subagent; unit/integration are long.
mkdir -p archive/test-logs && make tests summary > archive/test-logs/tests.log 2>&1
rc=$?; echo "exit_code=$rc"
```

**Add a catalog halo property** (simulation-owned): the `halo_properties:` list is the on-disk record — **position matters** (it defines `struct RawHalo`'s binary layout for L-Halo formats), and unused on-disk fields must still be listed to preserve layout. Declare `source:` if the on-disk name differs, `units` + `h_convention` for dimensioned fields, `provides_core_role` if it feeds a core role. Then `make MODEL=<model> SIMULATION=<sim> generate && make MODEL=<model> SIMULATION=<sim> check-generated && make MODEL=<model> SIMULATION=<sim>` (same selector everywhere). Reader-side detail: `mimic-simulations-and-readers`.

**Add or change a core property**: affects every model and every simulation — the highest bar. Default to `double`. Route through `mimic-change-control`; expect baseline impact.

**Choosing `range:` and `sentinels:`**: `range` is consumed by the metadata-driven scientific test (`tests/scientific/test_scientific.py` via `tests/generated/property_ranges.json`) — set it to the physically credible span, not the float span, and list legitimate out-of-band markers (never-set values, valid zeros) as `sentinels` so they are skipped by range checks and output transforms.

## 8. Downstream impact map

A property change can touch, in order of surprise: the struct layout (rebuild everything); the binary output schema (old outputs stay readable ONLY through their own run-local `metadata/output_schema.json` — never reinterpret old data with new metadata); HDF5 `FieldMetadata`; plots (model figure registries gate on field presence via `PLOT_REQUIREMENTS` — see `mimic-plots-and-analysis`); module dependency validation (`make validate-modules`); and baselines (any change to output fields or values forces a justified baseline regeneration — see `mimic-validation-and-qa`). Walk this list before declaring a property change done.

## Provenance and maintenance

Verified against the live repo 2026-07-04. Re-verify drift-prone specifics:

```bash
sed -n '100,121p' scripts/generate_properties.py                    # init/output/transform/h lists
python3 - <<'EOF'
import re; s=open('scripts/generate_properties.py').read()
print(re.findall(r'\n    "([^"]+)":', re.search(r'UNIT_REGISTRY.*?=\s*\{(.*?)\n\}', s, re.S).group(1)))
EOF
grep -n "reset_galaxy_snapshot_accumulators" src/core/inheritance.c  # reset call site (per snapshot)
sed -n '/void reset_galaxy_snapshot_accumulators/,/^}/p' src/include/generated/property_defs.h
sed -n '/^required_inputs/,/^halo_properties/p' src/core/core_properties.yaml   # core roles
ls src/include/generated/                                            # generated set incl. stale legacy reset_ file
grep -n "init_halo_properties\|init_galaxy_properties" Makefile      # expect no hits since 2026-08-13
```

The schema tables and unit-label list drift only with `scripts/generate_properties.py`; the reset-at-inheritance semantics is core architecture (re-check the call site if `src/core/inheritance.c` changes); the precision policy is doctrine anchored in verified history.
