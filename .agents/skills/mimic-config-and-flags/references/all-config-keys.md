# All Configuration Keys — Verified Catalog

Exhaustive per-key reference for Mimic's YAML configuration, transcribed from `src/core/read_parameter_file.c` (1437 lines) on 2026-07-04. If this file and the code disagree, the code wins. Later edits include the repeated-key refusal and the `MinDynamicSubsteps` attribute (2026-12-10, checked against the code when added), and the entries on `model.seed_all_subhalos` and `modules.post_snapshot`. Line numbers drift; use the grep commands in the SKILL.md Provenance section to relocate.

## How parsing works (load order and precedence)

`read_parameter_file()` processes the run file in this order:

1. `simulation:` section is peeked first (`set_default_simulation_config_path`): `simulation.name` derives `simulations/<name>/` package paths and the default config path `simulations/<name>/simulation_info.yaml`; an explicit `simulation.config` overrides that path (resolved as-is if absolute or readable, otherwise relative to the run file's directory — `resolve_config_path`).
2. The simulation config file is parsed FIRST (`parse_simulation_config_file`): its `input:`, `output:` (restricted whitelist), and `simulation:` sections load as defaults.
3. Run-file sections then parse in order: `output`, `input`, `model`, `simulation`, `plotting`, top-level `SubSteps`/`TimestepScheme`/`MinDynamicSubsteps`/`MaxDynamicSubsteps`, `modules`. Any key present in both files takes the run-file value.
4. `validate_and_postprocess()` enforces required keys, model/simulation-vs-binary match, reader/processing-order compatibility, then reads the snapshot list and expands `output.snapshot_list`.

**Unknown-key rejection** (`first_unknown_key()` and `reject_unknown_keys()`): the top level of each file and each fixed-schema section are checked against a `valid_keys[]` whitelist, case-sensitively. A stray top-level key is `FATAL_ERROR` `<parameter file|simulation config file> '<file>': unknown top-level key '<key>'` (run file: `simulation`, `output`, `input`, `model`, `plotting`, `modules`, `SubSteps`, `TimestepScheme`, `MinDynamicSubsteps`, `MaxDynamicSubsteps`; simulation config: `input`, `output`, `simulation`); inside a section it is `Unknown key '<section>.<key>'`, e.g. `Unknown key 'output.snapshotlist'`. A key that is not a scalar is fatal (`<mapping or file> has a key that is not a scalar`).

**Sections** (`get_section()`): `model`, `simulation`, `simulation.cosmology`, `input`, `output`, `plotting` and `modules` may be absent or null, which mean the same; any other non-mapping value is fatal (`<section> must be a mapping of keys and values`). `modules.parameters` is read the same way. A list or mapping under a text key is fatal too (`get_text_value()`: `<key> must be a scalar, not a list or mapping`).

**Strings** (`copy_config_string()`): a value that does not fit its field (more than 1023 bytes) is fatal, naming the key and the limit; it is never cut.

**Repeated keys** (`refuse_repeated_keys()`, called by `yaml_file_open()` as each YAML file loads, so for the run file and for the simulation config): a key that appears twice in one mapping, at any depth and at the top level, is `FATAL_ERROR` before any value is read, naming the key, the mapping's path and the file: `<parameter file|simulation config file> '<file>': key '<key>' appears more than once in mapping '<path>' (Mimic would read the first and the Python tools the last)` (`... at the top level` for a top-level key). Two scalar keys are equal when they are equal as C strings.

All numeric scalars use strict parsers (`get_strict_int_value`, `get_strict_int64_value`, `get_strict_double_value`): trailing junk, overflow, or non-finite values are fatal with the field name in the message.

## `model:` section — valid keys: `name`, `seed_all_subhalos`

| Key | Type | Behavior |
|---|---|---|
| `model.name` | string | Required. Derives `models/<name>/` and `models/<name>/model_properties.yaml`. Validation: must equal the compiled-in `MIMIC_COMPILED_MODEL` or startup errors with "Run file selects model.name='X' but this executable was built with MODEL=Y" |
| `model.seed_all_subhalos` | exactly `true` or `false` | Optional, default `false`; reset to 0 at the top of every `read_parameter_file()` and stored in `MimicConfig.SeedAllSubhalos`. With `true`, the predicate `descendant_gets_new_galaxy()` (`src/core/inheritance.c`) holds for every halo that no progenitor galaxy reaches, satellites included, and `inherit_descendant_halos()` creates a galaxy on it; with `false` it holds for FoF centrals only. Both drivers honour it. Fatal otherwise: `model.seed_all_subhalos must be true or false, got '<v>'`; non-scalar: `... must be a scalar, true or false`. HDF5 output carries the int attribute `RunProperties/SeedAllSubhalos` = 1, in the master and every per-file output, only when it is on. What it changes in a catalogue: `docs/USER-GUIDE.md`, Run File Structure |

## `simulation:` section — valid keys: `name`, `config`, `cosmology`, `box_size`, `particle_mass`, `unique_galaxy_id_multiplier`

| Key | Type | Behavior |
|---|---|---|
| `simulation.name` | string | Required. Derives `simulations/<name>/` and `halo_properties.yaml` path. Must equal compiled `MIMIC_COMPILED_SIMULATION` |
| `simulation.config` | string path | Default: `simulations/<name>/simulation_info.yaml`. Pre-loaded before run-file sections so run-file values override its defaults; the run-file `parse_simulation_section` does NOT reload it. May point at a smaller test fixture while keeping the compiled property package fixed |
| `simulation.cosmology` | mapping | Sub-whitelist: `omega_matter`, `omega_lambda`, `hubble_h` (all strict doubles → `MimicConfig.Omega`, `OmegaLambda`, `Hubble_h`). `hubble_h` is required non-zero |
| `simulation.box_size` | unit scalar | Reference label `Mpc/h`. Required non-zero |
| `simulation.particle_mass` | unit scalar | Reference label `1e10 Msun/h` |
| `simulation.unique_galaxy_id_multiplier` | int64 > 0 | Optional. Forest multiplier in `UniqueGalaxyID = halonr + multiplier × (forestnr_global + 1)`. **Default: `TREE_MUL_FAC`** (10⁹, `src/include/constants.h`), seeded once before either parser pass, so the parser assigns only when the key is present — a `simulation_info.yaml` value survives a run file that omits it, and a run-file value wins. Zero or negative is fatal at parse time. **Both processing orders honour a non-default value:** every helper in `src/include/galaxy_id.h` takes the multiplier as an explicit `int64_t` parameter, and the three Consistent-Trees forest-size guards check against the same configured value, so a vertical configuration may set one. Every HDF5 run records the value as the `int64` `RunProperties/UniqueGalaxyIDMultiplier` attribute, in per-file outputs and in the master file. Horizontal readers additionally bounds-check it against the dataset headers at `open_run` (`horizontal_identity_bounds_valid`, which derives its bound from the same `galaxy_id.h` helper) |

**Unit scalar form** (`get_unit_scalar_value`): a bare number is taken as already in the reference units. A mapping form accepts ONLY `value`, `units`, `h_convention` (unknown keys fatal); `value` and `units` are required; `h_convention` defaults to the unit label's own convention from the generated unit registry and must be one of `carried`, `free`, `none`. Conversion = cgs ratio × h-convention correction (`× Hubble_h` when converting into `carried`, `÷` when out of it); converting between `none` and an h-dependent convention is fatal.

## `input:` section — valid keys: `first_file`, `last_file`, `tree_name`, `tree_type`, `processing_order`, `simulation_dir`, `snapshot_list_file`, `max_tree_depth`, `forest_distribution_scheme`, `exponent_forest_dist_scheme`, `retention_memory_ceiling_mb`, `forest_chunks`

| Key | Type | Behavior |
|---|---|---|
| `first_file` / `last_file` | int | Tree-file number range to process (split across MPI tasks when built with `USE-MPI`) |
| `tree_name` | string | Required unconditionally, but its **meaning is reader-specific** — it is not a general filename pattern. `lhalo_binary`: filename base before the file-number suffix, with the reader's extension appended. Both ctrees readers: a literal filename under `simulation_dir`. `lhalo_hdf5`: an explicit filename, optionally with a `%d` file-number placeholder. `horizontal_hdf5`: a *declaration of the format's fixed convention* — accepted only as the exact literal `snapshot_%03d.h5` (`HORIZONTAL_READER_TREE_NAME`, `src/io/horizontal/reader.h`), every other value rejected by `validate_and_postprocess` with a message naming the literal. The reader builds paths from a fixed internal format string; configured text is never used as a `printf` format |
| `tree_type` | string | Required. Resolved at parse time against **two** registries: `vertical_reader_lookup()` (`src/io/vertical/registry.c`) first, then `horizontal_reader_lookup()` (`src/io/horizontal/registry.c`). The name sets are disjoint, so the order fixes only which registry answers first. Unknown → FATAL naming both registries and reminding that HDF5 types need an HDF5-enabled build. Exactly one of `MimicConfig.vertical_reader` / `MimicConfig.horizontal_reader` is left non-NULL; `TreeExtension` is set only for vertical readers. Registered names: forest-ordered `lhalo_binary`, `lhalo_hdf5`, `consistent_trees_ascii`, `consistent_trees_hdf5`; horizontal `horizontal_hdf5` |
| `processing_order` | string | Case-insensitive `vertical` (default) or `horizontal`; anything else fatal. Validated against the resolved reader's own declared `processing_order`, whichever registry answered it, so a mismatched reader/order pair is a config error. A correctly paired `horizontal` configuration passes configuration validation (including the three horizontal-only rejections below the table) and reaches the live horizontal driver, `run_horizontal_driver()` (`src/core/horizontal_driver.c`), which calls the reader's `open_run` before processing anything, so the dataset is fully validated and a bad file aborts naming the file, object, and value |
| `simulation_dir` | string | Required. Directory containing the tree files |
| `snapshot_list_file` | string | Required. Path to the `.a_list` scale-factor file; entry count defines `MAXSNAPS`. A build that declares a per-snapshot galaxy property (`MIMIC_SNAPSHOT_ARRAY_LENGTH`, the entry count of the compiled simulation package's list) refuses a run whose list, this key's value, has more entries; `output.snapshot_list` is unrelated to it |
| `max_tree_depth` | int | Default 500 (seeded in `parse_cli`). Recursion guard for `build_halo_tree` |
| `forest_distribution_scheme` | string | `uniform` (default), `linear`, `quadratic`, `exponent`, `generic_power`; unknown value fatal listing the valid five. Consistent-Trees forest→task load balancing only; other readers ignore it, and the ASCII reader always splits uniformly |
| `exponent_forest_dist_scheme` | double | Default 0.7. Exponent for the power-law schemes |
| `retention_memory_ceiling_mb` | int64 > 0 (MB) | Optional, horizontal runs only; absent means no ceiling. Per rank under MPI: each rank applies it to its own rows' retention. Parsed by `get_strict_int64_value`: zero or negative is fatal ("must be a positive whole number of MB (1 MB = 1024^2 B) ... omit the key for no ceiling"), as is a value whose byte count overflows int64. Stored as bytes in `MimicConfig.RetentionMemoryCeiling` (default 0 = none). `validate_and_postprocess()` rejects it when the resolved reader feeds the vertical driver, which retains nothing. The horizontal driver (`horizontal_require_generation_fits()`) sizes each snapshot generation before allocating it (slab term from the reader-published `slab_row_bytes`, the rest from struct widths) and aborts if the retained pool plus that generation would exceed the ceiling (a total exactly at the ceiling is accepted); the message names the snapshot, the bytes, the ceiling and `input.forest_chunks` (or more ranks) as the lever, and the ceiling applies per chunk under chunking. It bounds retention admission only (struct-width payload; allocator rounding can add a few bytes): in-sweep output-buffer and galaxy-pool growth is warned about once, not refused, and run-wide workspace and process RSS are not covered. Not recorded in `RunProperties` |
| `forest_chunks` | int, 1 ≤ n ≤ `INT_MAX` | Optional, horizontal runs only; absent means 1. Parsed by `get_strict_int64_value` (stored as `int` in `MimicConfig.ForestChunks`, seeded to 1 at the top of `read_parameter_file()`): zero, negative, fractional, non-numeric, a sequence or an overflowing value is fatal, naming the key. `validate_and_postprocess()` rejects it with `ERROR_LOG` when `> 1` and the reader feeds the vertical driver, and, for a horizontal reader, when `> 1` with a non-empty `modules.post_snapshot` (message contains "never holds a whole snapshot" and "needs forest_chunks: 1"). The driver divides each task's forests into this many contiguous chunks and sweeps them in turn; at startup a value `> 1` refuses a dataset that is not forest-blocked (every route's current output is), as distribution does. Not recorded in `RunProperties` |

### Horizontal-only rejections (`validate_and_postprocess()`, beside the `processing_order` check above)

These are not separate `input:` keys — they are additional config-time checks that apply only when the resolved `processing_order` is `horizontal`. `NTask > 1` is not among them: a multi-rank horizontal configuration is accepted here, and the driver refuses a dataset not grouped by forest (for example an older Consistent-Trees ASCII conversion) at startup, once it has opened the dataset. Each rejection is accumulated into the same "Parameter validation failed" report as every other required-key violation:

| Condition | Rejection |
|---|---|
| `output.output_format: binary` | "output_format is 'binary', but horizontal runs are HDF5-only" |
| `--skip` given (`MimicConfig.OverwriteOutputFiles == 0`) | "--skip was given, but resume is not supported for horizontal runs" |
| `input.forest_chunks > 1` with a non-empty `modules.post_snapshot` | "... never holds a whole snapshot ... needs forest_chunks: 1" (names the phase, module count, first module and chunk count) |

## `output:` section — valid keys: `output_filename`, `output_directory`, `output_format`, `snapshot_list`, `target_file_size_mb`, `forests_per_file`

| Key | Type | Behavior |
|---|---|---|
| `output_filename` | string | Required. Output base name |
| `output_directory` | string | Required. Destination for output files and the run-local `metadata/` |
| `output_format` | string | `binary` (default) or `hdf5`, case-insensitive; any other value, or a non-scalar, is fatal. `hdf5` in a non-HDF5 build is fatal with "Recompile with HDF5 enabled (default) or remove USE-HDF5=no" |
| `snapshot_list` | int sequence | Which snapshots to output. Empty or omitted → ALL snapshots (`validate_output_snapshots` fills 0..MAXSNAPS-1 and logs "All N snapshots selected"). Max `ABSOLUTEMAXSNAPS` (1000) entries; each must be in `[0, LastSnapshotNr]`; duplicates fatal |
| `target_file_size_mb` | int64 > 0 | Stored as bytes in `TargetFileSize`; a value whose byte count overflows int64 is fatal; drives forest chunking into output files |
| `forests_per_file` | int64 ≥ 0 | Alternative chunking control |

## Simulation-owned `output:` defaults (inside simulation_info.yaml) — valid keys: `target_file_size_mb`, `forests_per_file` ONLY

`parse_simulation_output_section` (section name in errors: "simulation output defaults") accepts just the two chunking keys. Output destinations, format, and snapshot selection are deliberately run-file-only concerns — putting `output_directory` in a simulation_info.yaml is fatal.

## `plotting:` section — valid keys: `profile`

`plotting.profile` is a repo-relative path to a plot profile YAML. Validation: a leading `/` errors "plotting.profile must be package-relative, not absolute". Profile stack semantics belong to the `mimic-plots-and-analysis` skill.

## Top-level timestep keys (not in any section)

| Key | Type | Default | Behavior |
|---|---|---|---|
| `SubSteps` | int 1 to 100000 | 1 | Fixed scheme: substeps per snapshot interval. Dynamic scheme: substeps per dynamical time (resolution) |
| `TimestepScheme` | string | `fixed` | Case-insensitive `fixed` or `dynamic`; unknown value fatal; non-scalar fatal |
| `MinDynamicSubsteps` | int 1 to 100000, ≤ `MaxDynamicSubsteps` | 1 (`DEFAULT_MIN_DYNAMIC_SUBSTEPS`, `src/include/constants.h`) | Floor only; ignored by `fixed`. Recorded in the master file's HDF5 `RunProperties` group as an int32 attribute beside `SubSteps` and `MaxDynamicSubsteps` (`store_run_properties()`, `src/io/output/metadata_hdf5.c`) |
| `MaxDynamicSubsteps` | int 1 to 100000 | 200 (`DEFAULT_MAX_DYNAMIC_SUBSTEPS`, `src/include/constants.h`) | Ceiling only. `compute_dynamic_substeps` (`src/core/timestep.c`): `n = ceil(dt × SubSteps / t_dyn)` clamped to `[MinDynamicSubsteps, MaxDynamicSubsteps]`, `t_dyn = Rvir/Vvir`, evaluated per FoF group; non-finite or non-positive inputs fall back to the floor. The 100000 bound is `MAX_SUBSTEPS_PER_SNAPSHOT` |

## `modules:` section — accepted keys: `pre_timestep`, `phases`, `post_timestep`, `post_snapshot`, `rate_integration`, `parameters`

Unknown keys here get a dedicated fatal: `Unknown key 'modules.<key>'; supported keys are pre_timestep, phases, post_timestep, post_snapshot, rate_integration, parameters` (this deliberately kills stale pre-multi-phase forms like `phase_1:`/`enabled:`).

- `pre_timestep` / `post_timestep`: module sequences run once per snapshot around the substep loop. An absent key, explicit `null`/`~`, or a fully commented-out list all count as a valid empty phase.
- `post_snapshot`: a module sequence run once per input snapshot by the horizontal driver, after the snapshot's FoF sweep and before it is inherited from or written, over the snapshot's processed rows. Each `process_snapshot` callback receives the processed rows of the current snapshot on its own task. With more than one task, the module must declare `snapshot_distribution: collective` and obtain whole-population quantities through the snapshot collectives. Absent, `null` and `[]` all mean no snapshot modules (and leave the pipeline and `EnabledModules` unchanged). Every entry must be `module_name: process_snapshot`; a FoF mode here, or `process_snapshot` in any other phase, fails in `module_system_init` before any `init()` (`Configuration error in phase '<name>':` then `... only process_snapshot is allowed in this phase` or `... which is not a FoF mode`). A module listed twice fails in `module_system_init` before any `init()` (`Configuration error in phase 'post_snapshot':` then `Module '<m>' is listed more than once`). A non-empty list under a vertical reader fails in `validate_and_postprocess` (`modules.post_snapshot lists N module(s) ..., but it runs only under the horizontal driver ...`); horizontal runs require HDF5 output and reject `--skip`, and a non-empty `post_snapshot` requires `forest_chunks: 1`.
- `phases`: an ordered mapping `phase_name -> module sequence`. libyaml preserves mapping order, so phases execute in declared order. Phase names must be non-empty, unique, shorter than `MAX_STRING_LEN`, and not one of the reserved words `pre_timestep`, `post_timestep`, `post_snapshot`, `parameters`, `phases`, `rate_integration`. Hard cap `MAX_SUBSTEP_PHASES` = 32 (`src/core/module_registry.h`).
- Each module entry is a single-pair mapping `module_name: mode` where mode is exactly `process_full_halo`, `process_per_event`, `process_by_galaxy`, `process_snapshot` or `process_rates`; anything else is a parse error naming the phase and module and listing the five. An entry mapping holding more than one pair fails at parse time in every phase (`Phase '<phase>': entry N lists K modules (...); each entry must be exactly one 'name: mode' pair`) instead of being read up to its first pair. The parser maps names through the processing-mode table (`processing_mode_from_string()`, `src/core/processing_modes.c`, which the topology-dump harness links on its own) and keeps no name list of its own. Whether a mode is legal in its phase (FoF modes in `pre_timestep`/`phases`/`post_timestep`, only `process_snapshot` in `post_snapshot`, `process_rates` only in the rate phase: one `phases` entry whose modules are all `process_rates`, each listed once; a mixed phase, a second rate phase, or `process_rates` in a fixed phase fails with `Configuration error in phase '<name>':`) and whether the module SUPPORTS it (and has the callback) is validated by `module_system_init` through the registry's mode table, before any `init()` — see the `mimic-modules` skill.
- `rate_integration`: optional mapping, the rate phase's settings (`struct MimicRateIntegration` in `MimicConfig.RateIntegration`), parsed by `parse_rate_integration_section()` after the phases. Absent keeps every default; a `null` section also keeps them, but only when a phase runs `process_rates` (a `null` section with no rate phase is still refused). The defaults are seeded on every `modules:` parse from `RATE_DEFAULT_*` (`src/core/rate_integrator.h`, the same constants `rate_integrator_default_settings()` uses), with `check_purity` false. Fatal, before any `init()`: a non-mapping (`modules.rate_integration must be a mapping ...`), a key that is not a scalar (`modules.rate_integration has a key that is not a scalar ...`), an unknown key (`Unknown key 'modules.rate_integration.<key>'`), no phase under `phases` running `process_rates` (`modules.rate_integration is set, but no phase under modules.phases runs process_rates ...`; a `null` section too), or a value out of range:

  | Key | Type, range | Default | Notes |
  |---|---|---|---|
  | `scheme` | string `explicit` or `implicit` (case-insensitive) | `explicit` | Unknown value: `Unknown modules.rate_integration.scheme '<v>'`; non-scalar fatal |
  | `relative_tolerance` | finite number in (0, 1) | `1e-4` | `get_strict_double_value`; out of range: `... must lie in (0, 1), got <v>` |
  | `absolute_tolerance` | finite number in (0, 1) | `1e-7` | As above; scaled by the galaxy's total of the conserved quantity (`rate_integrator.h`, Error control) |
  | `max_steps_per_segment` | int64 ≥ 1 | 100000 | Attempts per segment, accepted and rejected (`... must be >= 1, got <v>`) |
  | `max_rejections_per_step` | int ≥ `RATE_MIN_REJECTIONS_PER_STEP` (20) | 30 | Consecutive rejections of one step; a smaller value: `... must be >= 20, got <v>` and the reason (`rate_integrator.h`) |
  | `check_purity` | exactly `true` or `false` | `false` | The purity probe (`rate_assembly.c`): at each segment's first law evaluation every law is evaluated again in reversed canonical order; every coefficient must match bit for bit and the scratch rows must be unchanged, or the run fails naming the module and transfer and writes the failure file (catches state kept between calls and writes, not every hidden read). Any other value: `modules.rate_integration.check_purity must be true or false, got '<v>'`; non-scalar: `... must be a scalar, true or false` |

  `module_system_init()` re-checks the ranges for a configuration built in C (`rate_assembly_plan_build()`, `src/core/rate_assembly.c`). A failed rate segment writes `<output_directory>/rate_failure_task<N>.txt` before the run ends; its contents are specified in `src/core/rate_assembly.h` and described for users in `docs/USER-GUIDE.md` (Troubleshooting).
- `parameters`: flat mapping `param_name: value`, max `MAX_MODEL_PARAMS` = 256 entries, stored as strings and interpreted by typed getters (`model_get_double/int/string`) during module `init()`. There are NO defaults: a parameter a module asks for that is missing here fails that module's init.

## Ownership matrix: simulation_info.yaml vs run file

| Axis | simulation_info.yaml (defaults) | Run file (overrides) |
|---|---|---|
| `input.*` (all ten keys) | yes — typical home for tree_name, tree_type, simulation_dir, snapshot_list_file, file range | yes — any key can be overridden |
| `simulation.cosmology`, `box_size`, `particle_mass`, `unique_galaxy_id_multiplier` | yes — canonical home | yes, but overriding catalog physics is almost always wrong |
| `output.target_file_size_mb`, `forests_per_file` | yes (the ONLY output keys allowed) | yes |
| `output.output_filename/directory/format/snapshot_list` | NO — fatal if present | run-file only |
| `model.*`, `plotting.*`, `SubSteps`, `TimestepScheme`, `MinDynamicSubsteps`, `MaxDynamicSubsteps`, `modules.*` | not parsed from simulation config | run-file only |

## Required keys (enforced by `validate_and_postprocess`)

`output.output_directory`, `output.output_filename`, `model.name` (must match binary), `simulation.name` (must match binary), a resolvable `simulation.config`, `input.simulation_dir`, `input.tree_name`, `input.tree_type` (recognized), `input.snapshot_list_file`, `simulation.box_size` non-zero, `simulation.cosmology.hubble_h` non-zero. All errors are accumulated and reported together before the single fatal "Parameter validation failed", so fix everything listed in one pass.
