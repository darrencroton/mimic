---
name: mimic-modules
description: Creating, modifying, validating, testing, and documenting Mimic runtime physics modules. Load when a task involves model package module files, a module_info.yaml, module lifecycle functions such as name_init/process/process_snapshot/cleanup, processing modes (process_full_halo, process_per_event, process_by_galaxy, process_snapshot), module phases (pre_timestep, modules.phases, post_timestep), events (module_emit_event, events.emits/consumes), module parameters and LOAD_PARAM macros, transport properties between modules, converting a standalone .c prototype into a directory module, "add a new physics module", "change module X", "module not registered", or module-local tests under _tests/.
---

# Mimic Modules

Runtime physics modules are the unit of scientific extension in Mimic. The core never names them; it discovers them from `models/<MODEL>/modules/`, registers them through generated code, and dispatches them according to the run YAML. This skill is the complete workflow for writing and changing them correctly.

## When to use / when NOT to use

Use for: creating a module, modifying module C code or `module_info.yaml`, wiring events, loading parameters, module tests, pipeline ordering questions.

Do NOT use for:
- Adding or changing galaxy/halo properties (the fields modules read/write) — see the `mimic-properties` skill.
- Test-system mechanics (tiers, markers, registration internals, baselines) — see the `mimic-validation-and-qa` skill.
- What the physics *means* scientifically — see the `mimic-sam-reference` skill.
- Whether a behavior change is allowed and what gates it — see the `mimic-change-control` skill.
- Core dispatch internals and invariants — see the `mimic-architecture-contract` skill.

## First actions

Before touching any module:

1. Read the module's `README.md` and `module_info.yaml`, then its `_tests/` — they are the local contract.
2. `grep -n "SAGE parity" <module>.c` — parity-marked code is deliberately quirky; never "fix" it in sage16 (fork a new model package instead; see `mimic-failure-archaeology`).
3. Find where the module sits in the pipeline: open a shipped run file for the selected model and simulation (such as `models/sage16/input/sage16_mini-millennium.yaml`) and locate the module in `pre_timestep`, `phases`, `post_timestep` or `post_snapshot`. Note which transport properties it reads or writes (its `dependencies.properties` plus the README).
4. `make validate-modules` before and after any metadata edit; `make lint-parameters` after any parameter change.
5. Use one MODEL/SIMULATION pair for everything. Defaults (`sage16` + `mini-millennium`) mean plain `make` is fine.

## 1. Standalone vs directory modules

**Standalone module** (prototype): a single `my_prototype.c` placed directly under `models/<model>/modules/`. The registry generator synthesizes minimal metadata from the filename (`scripts/generate_module_registry.py`, `create_standalone_module_metadata`): module name = filename stem, exactly the three FoF processing modes assumed supported (`STANDALONE_FALLBACK_MODES` in `scripts/module_modes.py`; never `process_snapshot`), no dependencies/parameters/tests/docs/events. The C file must still implement `<name>_init`, `<name>_process` and `<name>_cleanup`. A directory module and a standalone module must not share a name (generation fails).

**Directory module** (production): `models/<model>/modules/<name>/` containing `<name>.c`, `module_info.yaml`, `README.md`, optional helper files, and `_tests/`.

Convert a standalone to a directory module as soon as ANY of these matter: a real mode constraint, declared property/parameter dependencies, events, tests, extra source files, `compilation_requires`, or documentation. Conversion checklist: `mkdir models/<model>/modules/<name>/`, move the `.c` in, write `module_info.yaml` (below), write `README.md`, add `_tests/`, then `make validate-modules && make generate && make`.

## 2. The lifecycle contract

Every module implements `init` and `cleanup` plus one typed callback per callback family its `supported_processing_modes` advertise, all prefixed with `module.name` (and, for directory modules, the directory name):

```c
int <name>_init(void);      /* once at startup: load+validate params, alloc tables    */
int <name>_cleanup(void);   /* at shutdown: free module-owned memory                  */
/* FoF family (process_full_halo / process_per_event / process_by_galaxy): */
int <name>_process(struct ModuleContext *ctx, struct Halo *halos, int ngal);
/* Snapshot family (process_snapshot): */
int <name>_process_snapshot(const struct SnapshotContext *ctx, const struct Halo *halos,
                            int64_t count);
/* Rate family (process_rates): */
int <name>_rates(const struct RateContext *ctx, const struct Halo *halo, double *coefficients);
```

FoF-only modules implement `process` only, snapshot-only modules `process_snapshot` only, rate-only modules `rates` only, multi-family modules one callback per family (`test_rate_faults` is rate plus full-halo); generated registration sets an unadvertised family's member to `NULL` and `module_registry_add()` aborts on a missing advertised callback, an empty mode list or an unknown mode. Never add a stub for an unadvertised family. `init`/`cleanup` run once per configured module.

`process_snapshot` borrows the current snapshot population for the call only: `count` may be 0 (with `halos` possibly `NULL`); for a positive count `halos` and every `halos[i].galaxy` are non-`NULL`; index with `int64_t`; write only galaxy properties through `halos[i].galaxy`. The `const` is shallow and `-Wcast-qual` is not in the warning set, so **casting away `const`, retaining the pointer in static/heap storage, and indexing by `CentralHalo` compile silently but are forbidden** — check for all three in every snapshot-callback review. The horizontal driver dispatches it from `modules.post_snapshot` (`execute_post_snapshot()`), once per snapshot, after the FoF sweep and before publication, release and output; the population is the current generation's processed buffer only (no Type 3, no older generation), writes are seen by the next entry, descendants and the snapshot's output, `module_emit_event()` returns `-1` during the call, and a non-zero return is fatal with module, snapshot and code. Full contract: `struct Module.process_snapshot` in `src/core/module_interface.h` and the DEVELOPER-GUIDE "Snapshot Callback Contract".

**Under MPI the population is partial.** With `NTask > 1` a `process_snapshot` call sees only its rank's forests' rows (possibly `count == 0`) and every rank still makes every call, so whole-population quantities come from the core snapshot collectives in `src/core/snapshot_collectives.h` (rank, sums, extents, `module_snapshot_any` to agree a failure before writing); the DEVELOPER-GUIDE "Snapshot Callback Contract" lists them, their return kinds and the ordering rule (every rank reaches every collective in the same order, branching only on `ctx` or a prior result, never a local count). They are the identity in a serial run and are refused in `init`, FoF and `cleanup` callbacks, except `module_snapshot_is_root_task()`, which is allowed in every callback kind. Declare `snapshot_distribution: collective` in `module_info.yaml` once the module follows this (only legal with `process_snapshot`); the default `serial_only` is refused at startup for any `modules.post_snapshot` entry when `NTask > 1`. A chunked run (`input.forest_chunks > 1`) never holds a whole snapshot, so a `modules.post_snapshot` phase is rejected at configuration under it: snapshot modules need `forest_chunks: 1` (the `sham` matching modules, and `hod_populate` with its audit configured; `hod_populate`'s full-halo step alone is chunkable). Distribute over ranks instead to reduce their memory. Patterns: `sham_match_stellar_mass`, `hod_populate`.

**Creating records.** A `process_full_halo` module can add galaxy records to its FoF group with `int module_create_record(struct ModuleContext *ctx, int host_index, struct Halo **row)` (`src/core/module_interface.h`; full contract in the DEVELOPER-GUIDE "Record Creation Contract"). The host must be a committed Type 0/1 row with a galaxy that was present when the pipeline started (created rows cannot host). On success it returns the row's future index (at least `ngal`) and a staged row: a copy of the host through `make_orphan()` (Type 2, `Mvir`/`Len` zero, infall set from a Type 0 host), a fresh pool galaxy from `init_galaxy_defaults()`, and a negative `UniqueGalaxyID` from `mimic_encode_created_galaxy_id()`. Fill it before returning and never keep the pointer. The core appends staged rows when the callback returns, before the next module runs (events the callback emitted were delivered as it emitted them, against the committed rows only, so none can name a row it created); later modules, phases, substeps and by-galaxy passes see them, and the marshaller writes them after their host's subhalo slice so the next snapshot inherits them as orphans. It returns `-1` with an `ERROR_LOG` (and stages nothing) from any other callback or `init()`, for a bad host, past `MAX_CREATED_RECORDS_PER_HOST` (1024) records per host per FoF step, or when the run's identity space does not fit int64; propagate it as a non-zero `process()` return. A module cannot tell its dispatch mode, so a creating module must be configured `process_full_halo`; in a substep phase it creates once per substep unless it guards on `ctx->substep_number`; retiring a slice's only Type 0/1 row while its created rows survive makes the next inheritance fatal. `test_fixture`'s optional `TestFixtureCreateRecords` parameter exercises all of this in tests; its optional `TestFixtureCreatedContent` parameter sets the rate fixture's `RateFixtureHot` and `RateFixtureCold` on the created records (a declared change to `rate_fixture_mass`, in its `changes_totals`); its optional `TestFixtureWriteHistory` parameter (1) writes the per-snapshot array `TestFixtureHistory` (a test-build output column, zero otherwise): `s + 1` into element `s` of every Type 0 row at snapshot `s` and `-(s + 1)` into element `s` of every record it creates.

Return-code semantics: `init` non-zero aborts startup (before any tree is processed); `process` non-zero exits the run with failure — log an `ERROR_LOG()` with the physics reason first, because the core only knows the module and substep; `cleanup` non-zero is logged and cleanup continues for other modules.

## 3. module_info.yaml schema

Enforced by `scripts/validate_modules.py` (exit codes: 1 schema, 2 missing file, 3 dependency, 4 naming) and consumed by `scripts/generate_module_registry.py`. Required: `name` (C identifier, `lowercase_with_underscores`) and `supported_processing_modes`. Everything else optional:

| Key | Meaning |
|---|---|
| `description` | One-sentence module contract |
| `display_name`, `version` (semver), `author` | Cosmetic/bookkeeping |
| `supported_processing_modes` | Non-empty, duplicate-free subset of `process_full_halo`, `process_per_event`, `process_by_galaxy`, `process_snapshot`, `process_rates` — the descriptors in `scripts/module_modes.py`, shared by generator and validator |
| `additional_files` | Helper sources ONLY. **The primary `<name>.c` is implicit — never list it.** Only `.c` entries are compiled; `.h` entries are documentary |
| `compilation_requires` | Subset of `HDF5`, `MPI`, `GSL` (exact spelling) — module only builds when the feature is enabled |
| `snapshot_distribution` | `serial_only` (default) or `collective`; legal only with `process_snapshot`; `collective` = whole-population quantities come from the snapshot collectives, so the module may run under `NTask > 1` |
| `rates` | Required with `process_rates` and refused without it; keys `transfers`, `observers`, `reads_central`, unknown keys refused at every level; also refused: an internal transfer whose `from` and `to` are one reservoir of one record, an internal transfer from the central to the evaluated row, and a repeated `(property, transfer)` observer. Rules shared by generator and validator (`rate_metadata_errors()` in `scripts/module_modes.py`), checked against the properties' `reservoir:` kinds |
| `rates.transfers` | Non-empty list, in coefficient-slot order, of `{name, from, to, from_record, to_record, slaved_to}`: `name` unique in the module even upper-cased; `from` a `reservoir` or `external`; `to` a `reservoir`, `external`, or a `tracer` from `external`; not both `external`; reservoir-to-reservoir stays in one total; `from_record` and `to_record`: `self` (default) or `central`, never `central` on an `external` end; `from_record: central` takes from the FoF central: the law is evaluated on every row (the central included, so a satellites-only law returns 0 on Type 0), its coefficient is a specific rate on the central's reservoir over the central's interval while `ctx->time` is the evaluated row's, an internal one also needs `to_record: central`, an observer of it accumulates on the evaluated row, and it does not imply `reads_central`; `slaved_to: <module>.<transfer>` only on a source, naming a transfer out of a reservoir in another total. Coefficient: specific rate out of a reservoir, absolute rate for a source, dimensionless multiple of the master's flux for a slaved source. A cycle of total dependencies (slaved source: master donor's total → recipient's total) is refused over every compiled rate module, against each module on it; so are generated names (`<MODULE>_TRANSFER_<NAME>`, `<MODULE>_NUM_TRANSFERS`, enum tag `<Module>Transfer`) that collide with another module's, a core name, a `reservoir_table.h` name (`RESERVOIR_INDEX_<Property>`, ...) or an event identifier. Generated: `<MODULE>_TRANSFER_<NAME>` slot constants in `module_system/generated/rate_contracts.h`; tables in the registration (`struct Module.rate_transfers`, ends as `RESERVOIR_INDEX_*` symbols, global index by module name then declaration order) |
| `rates.observers` | List of `{property, transfer}`: a property of reservoir kind `observer` accumulating the amount a transfer of the same module moves |
| `rates.reads_central` | `true`/`false` (default `false`); only a declaring module gets a non-NULL `RateContext.central` |
| `changes_totals` | Non-empty list of distinct conserved-total names (a `total` some reservoir/tracer property declares), only on a module advertising `process_full_halo`, `process_per_event` or `process_by_galaxy`: the totals its discrete callbacks may change. Read only when a rate phase is configured: the core sums each total over the workspace's active rows around every dispatch unit of every other FoF phase (one full-halo call with the per-event consumers its events trigger, or the by-galaxy pass as a whole); a change beyond `max(8u (n_F + 2), 2^-40) S_F` (about 1e-12 of the total at the smallest) is fatal naming phase, module and total (a total left not finite is fatal whatever is declared) unless the full-halo module, a per-event consumer in the phase subscribed to its events, or (for the by-galaxy pass) any by-galaxy module of the phase lists it. Covered changes are counted in `RunProperties/RateIntegration/DeclaredDiscreteChanges`. Same shared rules (`rate_metadata_errors()`); an undeclared total is exit code 3. Generated: the names in `struct Module.changes_totals`, resolved against the reservoir table at startup |
| `dependencies.properties` / `dependencies.parameters` | Names the module uses. Validation aids checked against property metadata and `modules.parameters` — they do NOT order the pipeline; YAML phase order does |
| `events.emits` | List of `{name, description}` — producers only (`process_full_halo`); a snapshot-only module cannot emit |
| `events.consumes` | List of `{producer, event}` — consumers only (`process_per_event`); a snapshot-only module cannot consume |
| `tests.unit` / `tests.integration` / `tests.scientific` | Path(s) relative to the module dir, e.g. `_tests/test_unit_<name>.c` |
| `docs.physics` | Usually `README.md` |
| `is_utility` | True for non-runtime collections (e.g. `models/sage16/shared/`) — compiles no runtime module |

Real example — `models/sage16/modules/sage_apply_cooling/module_info.yaml` declares `process_by_galaxy`, nine property dependencies, `parameters: []`, both test paths, and `docs.physics: README.md`. Use it as the template for new production metadata.

## 4. Processing modes and the ordering law

| YAML mode | Module receives | Use for |
|---|---|---|
| `process_full_halo` | Whole FoF workspace, `ngal >= 1` | Cross-galaxy physics (infall budgets, merger detection); the ONLY mode that may emit events |
| `process_per_event` | One event target, `ngal == 1`, `ctx->active_event != NULL` | Physics triggered by a producer's event |
| `process_by_galaxy` | One galaxy, `ngal == 1` | Local per-galaxy physics and time integration |
| `process_snapshot` | Borrowed whole-snapshot population via `process_snapshot` (snapshot family) | Snapshot-wide calculations; accepted only in `modules.post_snapshot` (horizontal driver), and FoF phases reject it at startup |
| `process_rates` | One read-only scratch galaxy at a trial state via `rates`, returning coefficients (rate family) | Conservative transfers between reservoirs integrated together by the core; accepted only in the one rate phase under `modules.phases`, and every other phase rejects it at startup |

`process_full_halo`, `process_per_event` and `process_by_galaxy` are the FoF family (`process`), `process_snapshot` the snapshot family and `process_rates` the rate family (`rates`). Mode → name → family lives in one C table (`processing_mode_descriptors` in `src/core/processing_modes.c`, with a `_Static_assert` that every enumerator has an entry) mirrored by `scripts/module_modes.py`; lookups fail closed, and a new family needs explicit entries in both plus an implementation.

Choose the narrowest mode that gives enough context. Validate the expectation at the top of `process()` (e.g. `if (ngal != 1) { ERROR_LOG(...); return -1; }`) and skip `halos[i].galaxy == NULL` and `Type == 3` entries.

**The ordering law** (per phase, enforced by the core — see `execute_phase` in `src/core/module_registry.c`): all `process_full_halo` modules run first in YAML order; events they emit are dispatched immediately to subscribed `process_per_event` consumers (consumer YAML order); then all `process_by_galaxy` modules run galaxy-major (for each galaxy, every by-galaxy module in YAML order). Mode grouping beats YAML line position: a by-galaxy module listed above a full-halo module still runs after it. That law governs discrete phases. A **rate phase** (a `modules.phases` entry whose modules are all `process_rates`; one per run, never in `pre_timestep`, `post_timestep` or `post_snapshot`, never mixed with another mode, a module at most once) has no module order at all: its substep pass gathers each component, integrates every module's declared transfers together and writes back, so permuting its entries changes no byte of the galaxy output (`EnabledModules` and the run-file copy still record the configured order).

**Writing a rate module.** Declare the reservoirs, tracers and observers in the property YAML (`reservoir:`), the transfers in `module_info.yaml` (`rates:`), and implement `<name>_rates()`: return one finite, non-negative coefficient per declared transfer, indexed by the generated `<MODULE>_TRANSFER_<NAME>` constants — a specific rate (1/time) for a transfer or sink, an absolute rate for a source, a dimensionless multiple of the master's flux for a slaved source. The law must be pure (a function of the row, trial state, time, parameters, and the central only if `rates.reads_central: true`), must not write through `halo`, retain pointers, emit events (refused) or create records (refused), and may not use static counters. `const` is shallow, so verify with `modules.rate_integration.check_purity: true` (bit-compares a reversed-order second pass and the scratch bytes; failure cause `impure_law`; it catches state kept between calls and writes, not every hidden read). Observer fields keep their segment-start value inside a segment, so a law must not read an observer as dynamics. A yield law (a source into a tracer) must vanish as the pristine part of its parent is exhausted, or a tracer that overtakes its parent fails `tracer_bound` by design: a step that adds to a tracer's excess over its parent by more than its rounding allowance is retried shorter, so a law that vanishes in time passes unless it is too fast for the steps the rejection budget reaches (an absolute rate into a nearly empty parent), and one that takes the tracer past fails if the retries cannot get past the crossing, even if the tracer would fall back by the segment's end. A discrete module must not leave a tracer above its parent either: moved into an empty reservoir that nothing else flows into, a donor's excess beyond one step's rounding allowance, about 8u (L + 2) of its content, left by a module or by earlier steps, fails `tracer_bound`. A first-snapshot sentinel row (`SnapNum < 0`, `dT <= 0`) has zero segment length: its law time is the snapshot time and it donates nothing. A discrete module of any mode that changes a conserved total while a rate phase is configured must list it in `changes_totals` (per dispatch unit, never finer; a `post_snapshot` module is outside the ledger), and must leave every reservoir and tracer finite and not negative: a negative rounding residue ends the run when the next rate segment starts. For an example, copy from `models/sage16rate/` (its `ADAPTING.md` takes a process from a stepped module to a rate law and shows how a law can remember, through a held property that a discrete module advances beside the rate phase) or `models/sage26rate/` (part of `sage26` as rate laws), neither with calibrated run files (each has one calibrated set, `bench/calibrations/sage16rate-millennium-ss10.yaml` and `bench/calibrations/sage26rate-millennium-ss10.yaml`), or, for the core's behaviour on a model-neutral problem, from `test_rate_supply`, `test_rate_formation`, `test_rate_feedback` and `test_rate_stripping` under `src/module_system/`, which are test-build only (`test_rate_faults` injects faults on purpose, so do not copy it); the contract is the DEVELOPER-GUIDE's "Rate Callback Contract".

Phases: `pre_timestep` (once per snapshot interval) → each named phase under `modules.phases:` (once per substep, in YAML order; max 32 phases) → `post_timestep` (once). Adding a phase is a pure run-YAML change. Separately, under the horizontal driver only, `modules.post_snapshot` (`process_snapshot` entries, each module at most once) runs once per snapshot after every FoF group; `post_snapshot` is a reserved phase name, and `for_each_phase()` visits it last and only when non-empty.

**Known shipped exception**: `sage_satellite_stripping` runs `process_by_galaxy` yet mutates the FoF central through `ctx->central_galaxy` — a deliberate SAGE-parity placement so stripping interleaves per-satellite with cooling (the `// SAGE parity:` comments in its `.c` explain it). Do not generalize from it without the same justification.

## 5. Events end to end

Events connect one `process_full_halo` producer to `process_per_event` consumers **in the same phase**. Generated constants live in `src/module_system/generated/event_contracts.h`: producer IDs as `MODULE_ID_<UPPER_NAME>` and per-producer enums named `<PascalName>EventId` with members `<UPPER_NAME>_EVENT_<UPPER_EVENT>` (IDs start at 1; 0 is reserved). Current shipped contract: `sage_resolve_mergers_and_disruption` emits `merger` (payload convention documented in its `events.emits` description: `value0` = baryonic mass ratio, `value1` = source substep dt), consumed by `sage_quasar_mode` and `sage_starburst_feedback`.

Producer code:

```c
#include "module_system/generated/event_contracts.h"
if (module_emit_event(ctx, SAGE_RESOLVE_MERGERS_AND_DISRUPTION_EVENT_MERGER,
                      source_idx, target_idx, mass_ratio, source_dt) != 0) {
  ERROR_LOG("Failed to emit merger event");
  return -1;
}
```

`module_emit_event(ctx, event_id, source_index, target_index, value0, value1)` (declared in `src/core/module_interface.h`) validates that the emitting module declared the event and that indices are in bounds: both must name committed rows, so a row the running callback created with `module_create_record()` cannot be named until a later callback. Consumers read `ctx->active_event->value0/value1/source_index/target_index`; subscription routing guarantees only subscribed events arrive. Startup validation fails fast on: a per-event module with no `events.consumes`, a consumed producer/event that is not declared, or a producer not configured as `process_full_halo` in the same phase. Resolved contracts are recorded in HDF5 output under `RunProperties/EventContracts`.

## 6. Parameters

Parameters come from `modules.parameters` in the run YAML. There are **no defaults**: a missing required parameter fails the module's `init()` before any tree is processed — this is deliberate (reproducibility over convenience). Load and validate in `init()` with the macros from `src/module_system/parameter_helpers.h`, storing into module-private statics:

`LOAD_PARAM_DOUBLE`, `LOAD_PARAM_DOUBLE_INTERNAL`, `LOAD_PARAM_INT`, `LOAD_PARAM_STRING`, `VALIDATE_RANGE_EXCLUSIVE`, `VALIDATE_RANGE_INCLUSIVE`, `VALIDATE_OPTION`, `LOAD_AND_VALIDATE_RANGE_EXCLUSIVE`, `LOAD_AND_VALIDATE_RANGE_INCLUSIVE`, `LOAD_AND_VALIDATE_RANGE_INCLUSIVE_INTERNAL`, `LOAD_AND_VALIDATE_OPTION`. The two range macros test "not inside the range", so a NaN is refused, and their context argument may be a literal `NULL` (`tests/unit/test_parameter_helpers.c`); a parameter two modules read has one accepted range, validated the same way in each (a shared validator in the model's `shared/` header, as `sage26`'s `FeedbackEjectionEfficiency`, [0, 10], is).

The `*_INTERNAL` variants convert a dimensional parameter from the units declared in `models/<model>/parameter_units.yaml` into the internal reference basis on load (see `mimic-properties`; no shipped model declares one today, and neither `hod` nor `sham` uses an `*_INTERNAL` loader: `hod` loads nine ordinary doubles plus the integer seed `HODSeed`, and the `sham` modules ordinary doubles, integers and strings, in the units their READMEs state). Declare every parameter in `dependencies.parameters`; `scripts/lint_parameter_usage.py` exits 1 for used-but-undeclared parameters and 2 for declared-but-unused parameters, and either non-zero exit fails `make lint-parameters`. Validate physical ranges locally — only the module knows its constraints.

The converse holds at run time: after every configured module's `init()`, `main()` calls `module_system_refuse_unread_parameters()`, so a run-file key that no configured module looked up fails at startup, naming the key. Read every parameter in `init()`, read an optional one behind `model_has_param()` (it counts as a read), and give a test only the keys its configured modules read; tests that call `module_system_init()` directly skip the check.

## 7. Ordering guards and the transport-property pattern

Metadata dependencies do not enforce order, so modules that require a specific pipeline arrangement enforce it themselves at `init()` using the registry queries in `src/core/module_registry.h`:

- `module_precedes_in_substep_phase(first, first_mode, second, second_mode)` — e.g. `sage_apply_cooling` refuses to start unless `sage_calculate_cooling_budget` precedes it in the same phase.
- `modules_in_same_substep_phase(a, mode_a, b, mode_b)` — e.g. `sage_quasar_mode` requires its event producer in the same phase.

Copy this pattern whenever your module consumes another module's output within a substep.

**The dual-mode module pattern** (`hod_populate`): a module that advertises `[process_full_halo, process_snapshot]` is one module configured twice, so it checks its own placement in `init()`. It counts its own entries in `MimicConfig.pre_timestep`/`post_timestep`/`substep_phases` and calls `module_configured_in_phase()` for `post_snapshot`, because the registry rejects only a duplicate or non-snapshot `post_snapshot` entry. `hod_populate` requires exactly one `post_timestep` `process_full_halo` entry, none in `pre_timestep` or any substep phase (it retires, resets and draws once per FoF step, and would redraw per substep), and `post_snapshot` only optionally (the vertical driver has no such phase and runs without the audit); the alternative is one module per job with a shared order check, as in `models/sham` (`shared/sham_pipeline.h`: histories and survival in `pre_timestep`, matching in `post_snapshot`). Each failure is an `ERROR_LOG` naming the module and the phase, returned from `init()`. Share state between the two callbacks only through galaxy properties (`HODGhost`) or module-private statics, never through the borrowed snapshot pointers, and release any snapshot scratch before `process_snapshot` returns.

A record a module creates is a full struct copy of its host (through `make_orphan()`), so `MostBoundID`, `Spin`, `Vmax`, `VelDisp` and the other halo-side fields are the host's: overwrite `Pos` and `Vel` and set your own properties, and do not read any other halo-side field of a created row as a statement about it.

**Transport properties** are the inter-module data bus: galaxy properties declared with `output: false` + `init_repeat: true` (see `mimic-properties` for the schema). A "calculate" module writes the budget; an "apply" module commits and usually zeroes it. Shipped pairs: `sage_calculate_cooling_budget` → `CoolingGas` → `sage_apply_cooling`; `sage_calculate_star_formation` / `sage_calculate_supernova_feedback` → `NewStellarMass`, `SupernovaReheatedMass`, `SupernovaEjectedMass` → `sage_apply_star_formation_supernova` (with `NewStellarMass` finally consumed and zeroed by `sage_apply_metal_enrichment`, which must come after the disk-instability chain — a parity ordering enforced at init). Disabling one half of a pair silently breaks the other: check the module's README and `dependencies.properties` before removing anything from a pipeline.

## 8. Worked examples (read these files, in this order)

1. `src/module_system/template/` — `template_module.c` + `template_module_info.yaml`: the fill-in-the-blank skeleton for a new module. Keep the test paths as `_tests/...`, matching live modules and `docs/DEVELOPER-GUIDE.md`.
2. `models/sage16/modules/sage_apply_cooling/` — minimal production module: by-galaxy, no parameters, one ordering guard, uses the model-local shared helper `shared/metallicity.h`, guards `ngal == 1` and `halo->dT > 0`.
3. `models/sage16/modules/sage_calculate_cooling_budget/` — module with data tables: `additional_files: [cooling_tables.c, cooling_tables.h]`, loads its `CoolFunctions/` table directory in `init()` via the compile-time `MIMIC_COMPILED_MODEL_PATH`, frees in `cleanup()`, reads per-object substep time through `shared/time_parity.h` (`mimic_object_substep_dt`).
4. `models/sage16/modules/sage_resolve_mergers_and_disruption/` — event producer; its 29-line `README.md` is the house model for module documentation (what/mode/position/properties/parameters/events/notes/references).
5. `models/hod/modules/hod_populate/` — the record-creating module and a dual-mode module: `module_create_record()` in `post_timestep`, a counter-based RNG in `models/hod/shared/hod_random.h`, a `post_snapshot` audit, and the unit-test harness pattern (hand-built `struct FoFWorkspace` driven through `execute_module_pipeline()`; `module_create_record()` returns `-1` outside a running dispatch, so there is no direct-call shortcut).
6. `models/sham/modules/sham_match_stellar_mass/` — a whole-snapshot `process_snapshot` module that loads its parameters, owns its matching state and writes `StellarMass`, `StellarMassStatus` and `ShamGhost`, sharing the matching calculation (`models/sham/shared/`) with `sham_match_black_hole_mass`; its integration test calculates every expected row from the definitions, in Python.

## 9. Module code rules

- Logging: `DEBUG_LOG`/`VERBOSE_LOG`/`INFO_LOG`/`WARNING_LOG`/`ERROR_LOG`/`FATAL_ERROR` from `src/util/error.h` — never `printf`.
- Constants: universal physics from `src/module_system/physical_constants.h` (G, c, Z_SUN, ENERGY_SN...); model-specific science constants in `models/<model>/shared/` (e.g. `sage_constants.h`), never inline magic numbers.
- Memory: module-owned allocations via `mymalloc_cat(size, MEM_UTILITY)` and freed in `cleanup()` — the leak checker reports what you forget.
- Treat all `ctx` fields as read-only (`ctx->substep_dt`, `ctx->central_galaxy`, `ctx->params`, ...).
- Style: 2-space indent, 100-column, warning-clean under `-Wall -Wextra -Wshadow -Wformat-security -Wundef`; comments explain *why*, one line; mark a deliberately mirrored quirk (behaviour that looks wrong) or an arithmetic form that is deliberate (a fused multiply-add, a float rounding) with `// SAGE parity:`, in one or two lines, once per function or file when the same note would repeat (the long explanation belongs in the module README); comments say what the code does, not how it came to be.
- First-snapshot state: the core gives a galaxy created at the first snapshot of the list no preceding interval (`SnapNum < 0`, `dT` not positive), and a module that evolves a galaxy over an interval returns early for it (`mimic_object_substep_dt()` in `models/sage26/shared/time_parity.h` reports `MIMIC_OBJECT_TIME_SKIP_INITIAL`; every `sage26` module that uses it returns on that status except `sage26_apply_infall`, which adds the FoF central's whole infall once, on the first substep, and returns on later ones; and `sage26_quasar_mode` does not read `MergerEventTime` when `AGNrecipe` is 0).
- Model-local shared helpers (`models/<model>/shared/*.h`) are the home for calculations several modules need; they are model-private, not framework API.

## 10. Checklists

A further matched quantity, rank property or survival module of the `sham` package has its own recipe: [Adapting This Package](../../../models/sham/ADAPTING.md).

**Add a module** (default selectors shown; substitute your pair uniformly):

```bash
mkdir -p models/sage16/modules/my_module/_tests
# 1. Write my_module.c from src/module_system/template/template_module.c
# 2. Write module_info.yaml (section 3) and README.md (section 8.4 pattern)
# 3. Add tests from tests/framework templates; register them in module_info.yaml
make validate-modules && make lint-parameters
make generate && make
# 4. Add the module + parameters to a run YAML (modules.phases + modules.parameters)
./mimic --debug models/sage16/input/sage16_mini-millennium.yaml > debug.log 2>&1
rc=$?; tail -n 80 debug.log; echo "run_exit_code=$rc"
# MODEL and SIMULATION choose the package; without them the default package is built,
# and another package's test is reported as not found.
tests/unit/run_tests.sh test_unit_my_module
# Delegate this full-suite run unless you are the test subagent; unit/integration are long.
mkdir -p archive/test-logs && make tests summary > archive/test-logs/tests.log 2>&1
rc=$?; echo "exit_code=$rc"
```

**Modify an existing module**: read README + module_info + tests first → check for `SAGE parity:` markers (behavior changes to parity code route through `mimic-change-control` and need the evidence bar of `mimic-scientific-method`) → make the change → `make validate-modules && make lint-parameters && make generate && make` → module tests → full relevant tiers → update README/metadata if the contract changed.

## Provenance and maintenance

Verified against the live repo 2026-07-04; processing-mode and lifecycle sections re-verified 2026-10-02; record creation added 2026-10-04; the range-macro and parity-marker notes added 2026-12-10 and checked against `parameter_helpers.h` and `docs/STYLE-GUIDE.md` then. Re-verify drift-prone specifics:

```bash
grep -n "^#define LOAD\|^#define VALIDATE" src/module_system/parameter_helpers.h   # macro set
grep -n "module_precedes_in_substep_phase\|modules_in_same_substep_phase" src/core/module_registry.h
# ID naming pattern
sed -n '1,45p' src/module_system/generated/event_contracts.h
# mode descriptors
grep -n "PROCESSING_MODES\|STANDALONE_FALLBACK_MODES" scripts/module_modes.py
grep -n "processing_mode_descriptors" -A6 src/core/processing_modes.c              # C mode table
grep -n "VALID_COMPILATION_FEATURES" scripts/validate_modules.py
# prototype semantics
grep -n "standalone" scripts/generate_module_registry.py | head -5
ls src/module_system/template/                                                    # template files
# reference metadata
cat models/sage16/modules/sage_apply_cooling/module_info.yaml
grep -rn "MAX_SUBSTEP_PHASES" src/ | head -3                                      # phase cap (32)
# creation API
grep -n "module_create_record" src/core/module_interface.h src/core/module_registry.c
```

The schema tables (sections 3–6) drift only when the generator/validator scripts change; the ordering law and lifecycle contract are architectural and durable (see `mimic-architecture-contract`).
