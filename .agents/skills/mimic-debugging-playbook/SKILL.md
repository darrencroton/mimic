---
name: mimic-debugging-playbook
description: Symptom-to-triage playbook for every Mimic failure mode. Load when something is broken, failing, crashing, or behaving unexpectedly - build errors (Unknown MODEL, libyaml/HDF5/mpicc not found), stale generated code, module startup FATALs, YAML config rejections, model/simulation mismatch, vertical reader errors (cannot open input files, unknown tree_type), output/schema mismatches, plotting import errors or skipped plots, scientific baseline regressions, memory leak reports, or "why did my run/test/plot fail". Also load before starting any debugging session to follow the first-response protocol.
---

# Mimic Debugging Playbook

Symptom → likely cause → first command, for every failure mode Mimic is known to produce. Follow the first-response protocol before hypothesizing; most "mysterious" failures are one of the known causes below.

## When to use / when NOT to use

Use this skill when something is failing and you need to triage it: build errors, startup FATALs, config rejections, reader errors, test regressions, plot failures, memory reports.

Do NOT use for:
- History questions ("why is this quirk here?", "was this fought before?") → see the `mimic-failure-archaeology` skill.
- Writing or registering tests, tolerances, baselines → see the `mimic-validation-and-qa` skill.
- Measurement tooling (validators, fuzzer, benchmarks, HDF5/binary inspection recipes) → see the `mimic-diagnostics-and-tooling` skill.
- Environment setup from scratch (prerequisites, venv, first_run.sh) → see the `mimic-build-and-env` skill.
- Config axis reference (every YAML key, Make var, CLI flag) → see the `mimic-config-and-flags` skill.

## First actions (first-response protocol)

Run these IN ORDER before forming any hypothesis. They eliminate the four most common non-bugs (metadata drift, generated-code drift, environment drift, wrong selector) in under two minutes. Use the same `MODEL=<name> SIMULATION=<name>` pair everywhere (defaults: `sage16` + `mini-millennium`, so plain `make ...` is valid for the defaults).

```bash
cd <repo-root>
make validate-modules || exit $?   # 1. metadata sane? (exit 1 schema, 2 file, 3 dep, 4 naming)
make check-generated || exit $?    # 2. generated code in sync with YAML metadata?
make info || exit $?               # 3. what does the build actually see? (libs, compiler, features)
./mimic --debug <run.yaml> > debug.log 2>&1       # 4. captured max-verbosity rerun
rc=$?
tail -n 80 debug.log
echo "exit_code=$rc"              # 5. ALWAYS check the exit code, never just eyeball the log
```

Only after step 5: hypothesize. If check-generated fails, fix that first (`make generate && make clean && make`) — chasing a "bug" that is stale generated code wastes hours.

## Master symptom table

### Build failures

| Symptom | Likely cause | First command |
|---|---|---|
| `Unknown MODEL '<x>'` or `Unknown SIMULATION '<x>'` from make | Package renamed/removed, or typo in selector | `ls models/ simulations/` |
| Make errors about lowercase `model=` / `simulation=` | Typo guard: selectors are uppercase `MODEL=` / `SIMULATION=` | rerun with `MODEL=... SIMULATION=...` |
| libyaml not found at link/compile | libyaml not installed or not detected | `make info` (shows detection); see `mimic-build-and-env` |
| HDF5 headers/libs not found | HDF5 missing (default is `USE-HDF5=yes`) | `make info`; either install HDF5 or `make USE-HDF5=no` |
| `mpicc` not found | `USE-MPI=yes` without an MPI toolchain | drop `USE-MPI=yes` or install MPI; `make info` |
| `first_run.sh` stops: `no working python3.12 found on PATH`, or `mimic_venv was built on Python X.Y` | Mimic is tested on the one Python in `.python-version`; the script refuses another, and an environment built on another | install Python 3.12 (`uv python install 3.12`), or move the old venv to `archive/` and rerun; `MIMIC_ALLOW_UNTESTED_PYTHON=1` overrides the first; `make info` compares the environment with the pins |

Note: `clean tidy help check-docs check-format test-clean summary` are model-free targets and never trigger the Unknown-MODEL guard; everything else does.

### Stale generated code

| Symptom | Likely cause | First command |
|---|---|---|
| `make check-generated` fails; or behavior ignores your YAML edit | Generated code out of sync with property/module metadata | `make MODEL=<m> SIMULATION=<s> generate && make clean && make MODEL=<m> SIMULATION=<s>` |
| Weird build errors after switching MODEL/SIMULATION | Generated files from the other package still on disk | same fix as above, with the pair you intend to run |

Never hand-edit anything under `*/generated/` — edit the YAML/metadata source and regenerate. See the `mimic-properties` skill for which YAML feeds which generated file.

### Module startup failures (run-file parse and pipeline validation)

All of these except the mid-run rows (the callback-failure row and the `module_create_record`, event-index and marshal rows, which fire when a module first creates or emits) fail fast at startup, before any tree is processed — that is by design (no parameter defaults, no silent fallbacks).

| Symptom | Likely cause | First command |
|---|---|---|
| FATAL: unknown module named in pipeline, message lists all available modules | Typo in `modules.phases`/`pre_timestep`/`post_timestep` in the run YAML, or module not registered for this MODEL | compare run YAML against the FATAL's available-modules list |
| ERROR: unsupported processing mode | Run YAML asks for a mode not in the module's `supported_processing_modes` | check `module_info.yaml` for that module |
| ERROR: per-event module has no subscriptions | `process_per_event` module consumes no event any producer emits | check `events.consumes` vs generated `src/module_system/generated/event_contracts.h` |
| ERROR: event producer constraint | Producer must be full-halo AND in the SAME phase as its consumers | check phase placement in run YAML |
| Module init fails: missing parameter | Parameters have NO defaults; every required `model_get_*`/`LOAD_PARAM_*` param must be in `modules.parameters` | add the parameter to the run YAML |
| `modules.parameters: '<name>' is not read by any configured module (value '<value>'; misspelt, its module not configured, or read only beside another module)` | A `modules.parameters` key no configured module reads: a misspelling, an entry left from a module removed from the phases, or a key only a module that is not configured reads; the value is in the message so the line can be found | compare the key with the module's README and `module_info.yaml` `dependencies.parameters`; fix the key or the pipeline |
| `parameter file '<file>': key '<key>' appears more than once in mapping '<mapping>' (Mimic would read the first and the Python tools the last)` (or `... at the top level`; `simulation config file` for a simulation config) | A key given twice in one mapping of the run file or simulation config, refused at load before any value is read | delete the key you do not mean (a second `parameters:` under `modules:`, a second `SubSteps`, two substep phases of one name) |
| `Snapshot list '<path>' has <n> entries, more than the <N> elements of this build's per-snapshot galaxy properties (MIMIC_SNAPSHOT_ARRAY_LENGTH, ...)` | The build declares a per-snapshot array property (`sage26`'s history arrays) and the run's scale-factor list, `input.snapshot_list_file`, has more entries than the compiled simulation package's list; `output.snapshot_list` is not the cause | build with the `SIMULATION=` of the run file, or give the run a list of at most N entries |
| `Module '<m>' is configured with processing mode 'process_snapshot', which is not a FoF mode ...` | `process_snapshot` placed in `pre_timestep`, `post_timestep` or a `phases:` entry; it belongs only in `modules.post_snapshot` | move the entry under `modules.post_snapshot` |
| `Module '<m>' is configured with processing mode '<x>'; only process_snapshot is allowed in this phase` | A FoF mode (`process_full_halo`/`process_per_event`/`process_by_galaxy`) listed under `modules.post_snapshot` | change the mode to `process_snapshot` (the module must declare it in `supported_processing_modes`) or move the module to a FoF phase |
| `modules.post_snapshot lists N module(s) (first: '<m>'), but it runs only under the horizontal driver ...` | Non-empty `post_snapshot` with a vertical `tree_type`; the vertical driver never holds a complete snapshot | use a horizontal package/run file, or remove the phase (absent, `null` and `[]` are accepted) |
| `modules.post_snapshot lists N module(s) (first: '<m>') with input.forest_chunks N, but a chunked sweep never holds a whole snapshot's population at once, so the snapshot scope needs forest_chunks: 1 ...` | Snapshot scope under chunking: a chunked sweep never holds a whole snapshot, so a non-empty `post_snapshot` cannot run with `forest_chunks` above 1 | set `forest_chunks: 1`, or distribute over MPI tasks to reduce memory |
| `input.forest_chunks is N, but it splits only the horizontal driver's slab sweep and reader '<r>' feeds the vertical driver; omit the key for one chunk` | `forest_chunks` above 1 with a vertical reader (`tree_type` other than `horizontal_hdf5`); the key splits only the horizontal driver's slab sweep | omit `input.forest_chunks` (one chunk), or use a horizontal package/run file |
| `Snapshot S is not forest-blocked: ForestIndex falls from ... A distributed or chunked horizontal run (NTask = N, input.forest_chunks = G) needs every slab's rows grouped by forest ...` | Startup refusal after `open_run`: more than one rank or `forest_chunks` above 1 on a dataset whose rows are not grouped by forest (for example a Consistent-Trees ASCII dataset converted before the forest-rank identity convention) | reconvert with the current converter (every route is forest-blocked), or run with one rank and `forest_chunks: 1` |
| `Configuration error in phase 'post_snapshot':` then `Module '<m>' is listed more than once` | Duplicate module in `post_snapshot`; each entry runs once per snapshot | list the module once |
| `Phase '<phase>': entry N lists M modules (...); each entry must be exactly one 'name: mode' pair` | Two `name: mode` pairs in one sequence item, in any phase (FoF or `post_snapshot`), which would otherwise silently drop one | give each module its own `- name: mode` item |
| `Unknown module '<m>' in phase 'post_snapshot' of the pipeline configuration` | Typo, or the module is not in the compiled `MODEL`'s registry (core test fixtures such as `test_snapshot_fixture` live under `src/module_system/` and exist only in a `TEST_BUILD`) | `make info`; check the module directory and `module_info.yaml` under the compiled model |
| `SHAM pipeline order: ...`, or `sham_... needs model.seed_all_subhalos: true` | `pre_timestep` must hold `sham_halo_history` once and then exactly one survival module (`sham_retire_orphans`); a matching module needs both, is listed once, only in `post_snapshot` as `process_snapshot` (horizontal packages only; a vertical reader rejects a non-empty `post_snapshot` first), and the stellar one comes before the black hole one when both are listed | fix the run file to match `models/sham/input/sham_micro-uchuu-ascii-horizontal.yaml`; the rule is stated in `models/sham/shared/sham_pipeline.h` |
| `sham_match_stellar_mass: output snapshot N has z = ..., above ShamTargetRedshiftMax` (or the black hole module's `ShamBlackHoleTargetRedshiftMax`) | The target is cross-sectional and an output snapshot lies above the window (an empty `output.snapshot_list` means every snapshot) | select output snapshots inside the target's window (the real-box file uses `[49]`, `z = 0.0005`) or deliberately raise the limit named in the message |
| `sham_match_stellar_mass: ...` or `sham_match_black_hole_mass: ...` at startup names a parameter | A value outside its domain, a parameter missing where it is needed, or one given where it is not read (an epoch without `mass_at_epoch`, a table beside Schechter parameters). A table file's own faults are logged first, as `SHAM target table <path>`. The strict parser rejects `1e400`, `1,0`, `abc`, `nan`, `inf` and `infinity` (strtod plus a trailing-character, ERANGE and finiteness check; `Parameter '<name>': non-finite double value 'nan'`) before the module's own range checks | read the named parameter in the ERROR line; compare with the shipped `sham_micro-uchuu-ascii-horizontal.yaml` |
| Run stops mid-run naming a snapshot and a non-zero `process_snapshot` return, or `sham_halo_history: FoF step at snapshot N failed; nothing was written` | A callback returned an error (for the `sham` matching modules: a row without a galaxy or with a value that cannot be ranked, a repeated `UniqueGalaxyID` on one task (a duplicate across tasks can go undetected), no bin of `ShamVpeak` to set the floor, or a mass too large to store); a failed match leaves the matching module's own properties at their reset values on every row of the snapshot (mass 0, status -3), so no row carries a mass of that quantity, no master file is left behind (it is written only after the driver returns), and partition files of snapshots already closed are kept | read the preceding ERROR lines: a row-level failure can identify its row and `UniqueGalaxyID`, missing galaxies are reported by count, and a failed floor search reports the snapshot and bin criterion; under MPI, check the other tasks' logs too |
| `hod_populate must be configured exactly once in modules.post_timestep as process_full_halo (found N entries, M as process_full_halo)`, `hod_populate is configured in modules.pre_timestep` or `... in substep phase '<name>'`, or `hod_populate: modules.post_snapshot is configured but does not contain hod_populate as process_snapshot` | The module's placement contract is broken: its retire, reset and draw step belongs once in `post_timestep` as `process_full_halo` (anywhere else it redraws the step per entry or per substep), and a configured `post_snapshot` phase must carry it as `process_snapshot` (the vertical driver has no such phase, so a vertical run file omits it and runs without the audit) | fix the run file to match `models/hod/input/hod_micro-uchuu-horizontal.yaml` (horizontal) or `hod_mini-millennium.yaml` (vertical); see `models/hod/modules/hod_populate/README.md` |
| `hod_populate` init rejects a parameter (`HODSigmaLogM = <v> must be > 0`, `HODAlpha = <v> must be >= 0`, `HODSeed = <v> must be >= 0`, `HODConcA = <v> must be > 0`, a mass parameter whose `10^x` is not a finite positive normal double, or `hod_populate needs a finite positive BoxSize ...`) | The strict parser rejects `1e400`, `1,0`, `abc`, `nan` and `inf` (`Parameter '<name>': non-finite double value 'nan'`) before the module's own range checks | read the named parameter in the ERROR line; compare with `models/hod/input/hod_micro-uchuu-ascii-horizontal.yaml` |
| `module_create_record refused for module '<m>': called <from init() \| from a process_by_galaxy callback \| from a process_per_event callback \| from a process_snapshot callback \| from a process_rates callback \| from cleanup() \| outside any module callback> ...; records can only be created from a running process_full_halo callback` | A module asked for a record from a callback that may not create (a rate law included: it returns coefficients and creates nothing). A module cannot tell its dispatch mode, so the usual cause is a creating module (`hod_populate`, `TestFixtureCreateRecords > 0`) configured `process_by_galaxy` or `process_per_event`. Two more refusals share the prefix: `row pointer is NULL` and `mismatched ModuleContext` (the module passed a NULL row pointer, or a `ModuleContext` that is not the running callback's) | configure the creating module `process_full_halo` |
| `module_create_record refused ...: host_index=<i> is outside the <n> committed rows`, `... is a record created in this FoF step (created rows start at <b>); created rows cannot host`, `... is Type <t>; only a Type 0 or 1 row can host`, `... has no galaxy`, `... has CentralHalo <c>; only the Type 0/1 row inheritance assembled for a subhalo slice (CentralHalo equal to its own row) can host`, or `... already has 1024 created records in this FoF step, the identity radix` | The host argument is wrong, or a module tried to create more than `MAX_CREATED_RECORDS_PER_HOST` (1024) records on one host in one FoF step (creating once per substep in a substep phase multiplies the count) | pass a committed Type 0/1 row below `ngal`; guard substep creation on `ctx->substep_number`; `lambda >= 1024` in `hod_populate` is the same limit |
| `module_create_record refused ...: the <vertical\|horizontal> driver's created-record identity space does not fit int64 (units=<u>, rows_per_unit=<r>, radix=1024), so this run cannot create records`, preceded at startup by the INFO line `Created-record identity space (...): ... does not fit int64; this run cannot create records` | `1024 x units x rows_per_unit` exceeds int64. Only a run that actually creates is affected, and it stops at its first creation. The vertical driver on Shin-Uchuu ASCII (the ASCII reader answers "unknown" for its largest forest, so `rows_per_unit` falls back to the package's 2e10 identity multiplier) and on full Uchuu exceeds it (Shin-Uchuu's tree IDs already use about 61 bits; full Uchuu's startup budget is also over int64; read the logged numbers), so `hod` cannot run there under the vertical driver; the fixtures, mini-Millennium, full Millennium under either driver fit (no horizontal Uchuu package exists, so its budget is not evaluated). Runs that create nothing (every other module, `halos-only`, `sage16`, `sham`) log the verdict and carry on | use the horizontal driver for such a dataset; the recorded escape beyond the scalar budget is pair identity (source-halo ID plus an ordinal column), which is not implemented |
| `module_emit_event invalid source_index=<i>` or `target_index=<i>: outside the <n> committed rows (a record created in the running callback cannot be named until it returns)` | An event names a row the same callback just created; created rows join the workspace when the callback returns | emit the event from a later callback or phase, where the row is an ordinary entry |
| FATAL `Marshalled <p> of <n> created records: a created record's host lies in no output segment` or `FoF workspace created rows are inconsistent` | A core-invariant breach in the marshal merge, not a module error: the created-host map and the output segments disagree (a driver or workspace change) | the Record Creation Contract in `docs/DEVELOPER-GUIDE.md`; run `tests/unit/test_record_creation.c` |

### YAML config failures

`src/core/read_parameter_file.c` validates the top level of the run file and of the simulation config and each fixed-schema section, and rejects what it does not know before any module starts. The `modules` section's unknown-key message adds `; supported keys are pre_timestep, ...`.

| Symptom | Likely cause | First command |
|---|---|---|
| `Unknown key '<section>.<key>'` or `unknown top-level key '<key>'` | Typo (keys are case-sensitive), or key belongs to a different section | check the key against a shipped run file, e.g. `models/sage16/input/sage16_mini-millennium.yaml` |
| `<section> must be a mapping of keys and values`, `... has a key that is not a scalar` | Indentation put a value where a block belongs, or a key is a list or mapping | look at the named section in the YAML |
| `Unknown output.output_format`, `... is N bytes long; the limit is 1023` | Misspelt format; over-long path or name | correct the named value |
| Startup rejection: run file model/simulation vs compiled binary | Binary compiled with one `MODEL`/`SIMULATION`, run YAML declares another (`model.name`, `simulation.name`) | rebuild with the matching pair, or fix the run file |

### Rate phase failures

The run-file parser, startup checks, assembly and integrator are in every build; only the `test_rate_*` modules and the `RateFixture*` properties exist in test builds alone (`make TEST_BUILD=yes`); two model packages, `sage16rate` and `sage26rate`, declare reservoirs and rate modules (`models/sage16rate/ADAPTING.md` shows how to check a law). A run file that configures no rate phase is unaffected. Startup rejections name the phase and the module, key or totals; a failed segment names its cause and segment time, and the module, transfer, galaxy and entry only where the cause has them, and leaves `<output_directory>/rate_failure_task<N>.txt`. Message, file and triage by cause: `docs/USER-GUIDE.md`, Troubleshooting, "Rate-phase failure".

| Symptom | Likely cause | First command |
|---|---|---|
| `Configuration error in phase '<p>'` mentioning `process_rates` | Mixed modes in one phase, a second rate phase, a module listed twice, `process_rates` in `pre_timestep`, `post_timestep` or `post_snapshot`, a slaved source whose master module is not in the phase, a cycle among conserved totals, or a transfer end the reservoir table does not hold as the allowed kind | read the lines after the header; for a table mismatch `make generate` for the same `MODEL`/`SIMULATION` |
| `modules.rate_integration is set, but no phase ... runs process_rates`, an unknown key or out-of-range value | Section without a rate phase, typo (six keys only), `check_purity` not exactly `true`/`false`, tolerance outside (0, 1) | `mimic-config-and-flags` reference, `modules:` section |
| `make validate-modules` / `make generate` refuses a `rates:` block | Transfer names an undeclared reservoir, both ends `external`, a tracer as `from`, an internal transfer across totals, an internal transfer whose ends are one reservoir on the same record, a repeated `(property, transfer)` observer, duplicate transfer names, a slaved master that is not a reservoir-donor transfer, `rates:` without `process_rates` or the reverse | the message names module and transfer; `scripts/module_modes.py` `rate_metadata_errors()` holds the rules |
| Failure cause `bad_coefficient` | A law returned non-zero, a negative or a non-finite coefficient (or a step times coefficient overflowed under `implicit`) | open the failure file; rerun with `check_purity: true` |
| `step_underflow`, `rejection_budget` (explicit scheme) | A law that diverges as its donor empties, or a stage that cannot stay non-negative | the failure file's coefficients and start state; check the law near zero content. A sound law can also exhaust the default retries (`rejection_budget`) where a flow leaves a reservoir that has only begun to fill: the file shows `tau` 0 and a `state` of 0 for the reservoir the named transfer empties; once `check_purity: true` has found nothing wrong with the laws, try a larger `max_rejections_per_step` first |
| `step_budget` | Too stiff for the explicit scheme at these tolerances | confirm the law first; only then raise `max_steps_per_segment`, loosen tolerances (`scheme: implicit` is experimental and first order, and its tolerance is not the error it delivers) |
| `ledger` / `tracer_bound` | A conserved total failed to close (names the total and the component, no module or transfer), or a tracer's excess over its parent grew beyond rounding (names the tracer and its total; says whether it has sources of its own): the minimum step or a budget ran out with the latest rejection a tracer's and every step accepted since adding to its excess, and `tau` is the start of the step that could not be taken (even if the tracer would fall back by the segment's end); `tau` 1 with step 0 is the check at the segment's end | the failure file; a tracer fed by a source or slaved source (a yield) can break the bound by design, so check that law first; if it vanishes at the parent, that parent may be nearly empty and the source too fast for the rejection budget (a larger `max_rejections_per_step` can help); at `tau` 0 the start state shows that, or a donor whose tracer is above its parent, left so by a module (correct it) or by earlier steps, and feeds an empty reservoir |
| `Rate phase '<p>' at snapshot ... enters the rate segment with <Property> = <v>` | A reservoir or tracer was negative or not finite when a rate segment started, left by a discrete phase or initialisation | check the module that last wrote that property; a rounding residue from `x -= f * x` is enough |
| `module_emit_event refused for module '<m>': called from a process_rates callback` | A rate law called `module_emit_event()`; a law returns coefficients and cannot emit events (`module_create_record()` is refused likewise) | remove the call from the law; events belong to a full-halo module in a discrete phase |
| `impure_law` | The purity probe: a law's second, reversed-order evaluation differed in any bit or it changed its scratch row | fix the law (static counter, hidden state, write through `halo->galaxy`) |
| `Undeclared change to conserved total '<t>' in phase '<p>'` | With a rate phase configured, a discrete dispatch unit changed a total without `changes_totals` (the named module is the full-halo module of the unit; a per-event consumer it triggered may have made the change; a `post_snapshot` module is not checked) | add the total to the `changes_totals` of the module that changes it, or fix the module |
| `Conserved total '<t>' is not finite after ...` | A discrete module left a reservoir or tracer infinite or NaN; fatal whatever `changes_totals` declares | fix the module the message names |
| A stale `rate_failure_task<N>.txt` | A later successful run does not remove an earlier failure's file | compare its `mimic_version`, `git_commit` and `snapshot` lines with the run's |

### Vertical reader failures

| Symptom | Likely cause | First command |
|---|---|---|
| Cannot open input tree files | Wrong `input.simulation_dir` / `tree_name` / `first_file`/`last_file`, or `snapshots/` symlink missing on this machine | `ls <simulation_dir>` with the exact path from the debug log |
| Unknown/unregistered `tree_type` | Typo, or format not in the reader registry | check `src/io/vertical/registry.c` for registered names |
| `Reader '<name>' is compatible with processing_order '<x>', but input.processing_order is '<y>'` | `tree_type` and `processing_order` disagree — a vertical reader under `horizontal`, or `horizontal_hdf5` under `vertical` | pair them: `horizontal_hdf5` ↔ `horizontal`, the four forest-ordered readers ↔ `vertical` |
| HDF5 reader requested in a `USE-HDF5=no` build | `lhalo_hdf5` / `consistent_trees_hdf5` need HDF5 compiled in | rebuild without `USE-HDF5=no` |
| Relative paths in run file resolve "wrong" | Run-file relative paths resolve from the invocation CWD, not the run-file's directory | rerun from repo root or use absolute paths |

### Output / schema issues

| Symptom | Likely cause | First command |
|---|---|---|
| Binary output "corrupt" / fields misaligned when read | Reading with the wrong schema — read ONLY via that run's own `metadata/output_schema.json`, never the current checkout's metadata | inspect `<output_dir>/metadata/output_schema.json` |
| `--skip` run dies: `Partial output exists for partition <N> (<n> of <m> files)...` | `--skip` skips only when ALL files of an unmarked partition exist; partial → FATAL by design (`src/core/vertical_driver.c`), and the refusal leaves those files on disk. A partition whose `<OutputDir>/<base>_<NNN>.inflight` marker exists was left mid-write by a kill or `MPI_Abort`, and a `--skip` resume redoes it instead of accepting its files | remove the partial partition's output files (archive, don't delete, per repo rules), rerun |

See the `mimic-run-and-operate` skill for output layout and reading recipes.

### Plotting failures

| Symptom | Likely cause | First command |
|---|---|---|
| ImportError / ModuleNotFoundError running mimic-plot | Virtualenv not active | `source mimic_venv/bin/activate` |
| Plot silently missing from output | Two distinct skips: missing-property skip (printed pre-call with the missing fields) vs in-plot validation skip (reason shown only with `--verbose`) | rerun with `--verbose`; read every skip reason |
| `mimic-plot --input-format=sage-hdf5` prints `SAGE-native dataset '<name>' in <file> has width <w>, but the Mimic field '<field>' has width <N>` and exits 1 | A SAGE dataset of a per-snapshot array field has a different width from the array in the `metadata/output_schema.json` beside the SAGE output (a different snapshot list); this is a refusal, not missing data | compare the SAGE run's snapshot count with that schema's `shape` |
| Profile axis override has no effect | Trap (e): profile uses `xlim`/`ylim` keys but `get_profile_axes` reads only `xmin`/`xmax`/`ymin`/`ymax` scalars — `xlim`/`ylim` are silently ignored | verify keys in `plot/mimic-plot/output_utils.py` `get_profile_axes` |

See the `mimic-plots-and-analysis` skill for the figure contract and profile stack.

### Scientific regressions

| Symptom | Likely cause | First command |
|---|---|---|
| Scientific baseline test fails locally | Real physics change, OR stale baseline, OR precision change with un-chased local copies (trap a) | rerun with the exact failing tolerance printed; then `git log` on touched physics files |
| Passes locally (macOS), fails in CI (Linux) or vice versa | Tolerance story: local default rtol 1e-6 / atol 1e-10; CI runs `MIMIC_BASELINE_RTOL=1e-3` because the baselines are generated on macOS and Linux (Ubuntu 26.04, x86-64, gcc) differs from the sage26 baseline by at most 3.3e-4 apart from `tcool`, `CoolingRate`, `CGMgas` and `MetalsCGMgas` (up to 1.43e-3 in one or two galaxies at snapshot 63), which its baseline test holds to 1e-2 under the relaxed gate and every other field to 1e-3 | compare against both tolerances before declaring a regression |
| Need a looser/tighter comparison to bisect | `MIMIC_BASELINE_RTOL` env override on the scientific tier | `MIMIC_BASELINE_RTOL=1e-3 make tests-scientific summary` |

Numbers before claims: never declare "regression" or "fixed" from eyeballing plots — quote the measured per-property deltas and tolerance. See the `mimic-scientific-method` skill.

### Memory

| Symptom | Likely cause | First command |
|---|---|---|
| Nonzero blocks in the exit leak report | Real leak in the named category (`MEM_GALAXIES`/`MEM_HALOS`/`MEM_TREES`/`MEM_IO`/`MEM_UTILITY`) | read `check_memory_leaks()` per-category report in the run log |
| Memory grows during a run | Usually expected growth, not a leak — see next section | compare two runs of different sizes (below) |
| Need allocation-site detail | Tracked allocator narrows category; valgrind narrows call site | `valgrind --leak-check=full ./mimic <run.yaml>` |

## Expected growth vs real leak

Do not "fix" memory growth without discriminating first — some growth is designed in:

- **ProcessedHalos grows BY DESIGN.** Orphan galaxies emit one record per surviving snapshot, so ProcessedHalos scales with orphan count × snapshot depth. Bigger/deeper trees → more memory. Not a leak.
- **The galaxy pool bulk-resets per tree.** Per-tree galaxy allocations are reclaimed wholesale between trees; within-tree growth followed by reset is normal.
- **A real leak = nonzero tracked blocks in the exit report** from `check_memory_leaks()`, broken down by category.

Discriminator experiment: run a small input (e.g. one file of mini-millennium) and a larger one; if peak memory scales with tree count/depth but the exit leak report is clean both times, it is expected growth. If the exit report shows unfreed blocks — even on the small run — it is a leak; the category tells you which subsystem, then `valgrind --leak-check=full` on the SMALL run gives the call site.

## Verbosity ladder and capture discipline

| Flag | Meaning |
|---|---|
| (default) | Normal progress output |
| `-v` / `--verbose` | Adds context (timestamp, file:line) and VERBOSE_LOG messages |
| `-d` / `--debug` | Most verbose: DEBUG_LOG output plus everything above |
| `-q` / `--quiet` | Warnings and errors only |

- `DEBUG_LOG` is rate-limited to 5 messages per call site — a debug message going quiet mid-run means the limit tripped, not that the code path stopped executing.
- Always capture the program's own exit status, not the status of `tee`: `./mimic --debug <run.yaml> > debug.log 2>&1; rc=$?; tail -n 80 debug.log; echo "exit_code=$rc"`. A log without an exit code is not evidence.
- Logging macros live in `src/util/error.h` (`DEBUG_LOG`, `VERBOSE_LOG`, `INFO_LOG`, `WARNING_LOG`, `ERROR_LOG`, `FATAL_ERROR`).

## Time-costing traps (each has cost real time; do not repeat)

- **(a) Precision widening leaves stale local float copies.** Widening a struct field to double is incomplete until every local `float` copy in every consumer is chased — a local that silently re-narrows a widened field is caught only by the FULL test suite. After any precision change: run the full suite, not just the touched tier.
- **(b) Tests can skip silently after renames.** A guard that checks a stale model name skips its test silently after a package rename. ALWAYS read the SKIP reasons in `make tests ... summary` output — a green suite with silent skips proves nothing. NA (not applicable) lines are hidden there entirely; watch each tier's `n/a=` count and run a suspect test file directly to see its markers.
- **(c) Unit tests run ONLY via the runner.** Use `tests/unit/run_tests.sh <test_name>`, with `MODEL=<m> SIMULATION=<s>` env vars for non-default pairs. Never execute the `.test` binary directly — it misses the runner's environment setup.
- **(d) CI tolerance is 1e-3, local is 1e-6.** A value drift between 1e-6 and 1e-3 fails locally but passes CI (or the reverse across platforms). Know which tolerance produced the verdict you are reading before acting on it.
- **(e) Plot profile `xlim`/`ylim` keys are silently ignored.** `get_profile_axes` (`plot/mimic-plot/output_utils.py`) reads `xmin`/`xmax`/`ymin`/`ymax` scalars; shipped profiles still contain list-style `xlim`/`ylim` keys that do nothing. If an axis override "doesn't work", this is why.
- **(f) Stale `__pycache__` / orphaned `.pyc` can mislead.** A `.pyc` without its source (e.g. after a figure module rename) can keep old behavior alive or mask an ImportError. `find . -name __pycache__ -exec rm -rf {} +` before trusting weird Python behavior.
- **(g) Some "stale" generated files are not drift.** `tests/generated/module_sources.mk` exists on disk but NO current generator writes it (legacy leftover; the Makefile does not name it). `make check-generated` passing while it looks old is NOT a bug. `init_halo_properties.inc`, `init_galaxy_properties.inc` and `reset_galaxy_properties.inc` are the same class: no generator writes them and `GENERATED_HEADERS` omits them. Since `src/include/generated/` is gitignored, an older worktree may still show any of these.
- **(h) Run-file relative paths resolve from the invocation CWD**, not from the run file's location. Same run file, different directory → different behavior.
- **(i) A z=0 FoF group collapsed into one (negated `MostBoundID`) comes only from a build that still has `fix_flybys`, or from a stale converted dataset.** The deleted `fix_flybys` collapsed every z=0 FoF group into one (negated `MostBoundID`) on `consistent_trees_ascii` and `horizontal_hdf5` data; the lhalo/ctrees-HDF5 readers never had it. If a z=0 diagnostic still looks wrong this way — baryon fraction above cosmic, a truncated Type-0 halo mass function, absurd halo occupation, or any negated `MostBoundID` — check three things: (1) does the input carry the flyby-demotion signature (the mini-Uchuu L-Halo files written by sage-model do, and so does any dataset converted from them); the converter's guard (`convert/mimic-convert/flyby_signature.py`) refuses such an L-Halo source or version 3 dataset with exit 2 unless `--allow-flyby-signature` is given; (2) is the executable built from a source that still has `fix_flybys`; (3) for a `horizontal_hdf5` dataset specifically, is it stamped `format_version = 1` — such a dataset is rejected outright by the reader, naming the file and version found, so it cannot silently produce this symptom; there is no equivalent stamp on the `consistent_trees_ascii` path, so an ASCII-derived run showing this symptom means an old build, not an old file. The corrupt-input guard `verify_fof_centrals_present()` (both the C reader and the converter) FATALs if a forest's final snapshot has zero FoF centrals; don't confuse that abort with the `fix_flybys` defect. The record of the defect is `mimic-failure-archaeology` incident 9.

## Discriminating experiments

When the cause is ambiguous, run the experiment that splits the hypothesis space in half:

| Question | Experiment |
|---|---|
| Model physics bug vs core framework bug? | Run the `halos-only` model (empty pipeline, no galaxy physics): `make MODEL=halos-only SIMULATION=mini-millennium && ./mimic models/halos-only/input/halos-only_mini-millennium.yaml`. Fails → core/reader; passes → model physics |
| Reader bug vs driver/core bug? | Run the micro-uchuu triplet (`micro-uchuu` lhalo-binary, `micro-uchuu-hdf5`, `micro-uchuu-ascii`) on the same data; only one reader wrong → reader; all wrong → driver/core. Remember trap (i) for the final snapshot |
| My bug vs stale generation? | `make MODEL=<m> SIMULATION=<s> check-generated`; if it fails, regenerate/clean/rebuild and re-test before debugging anything else |
| Physics bug vs config mistake? | `make validate-modules` and `make lint-parameters` FIRST; a mis-declared parameter or metadata error masquerades as wrong physics |
| Leak vs designed growth? | Two runs of different sizes + exit leak report, as in the memory section above |

## Provenance and maintenance

Dated records moved out of the trap list: trap (a) is commit `6cbeafe4`, where `sage_reincorporation.c` locals silently re-narrowed a widened field and only the FULL test suite caught it; trap (b) is the physics baseline test skipping for a while because its model-name guard checked `"sage"` after the sage→sage16 rename; in trap (g), `init_halo_properties.inc` and `init_galaxy_properties.inc` were removed from `GENERATED_HEADERS` and archived on 2026-08-13 and `reset_galaxy_properties.inc` was archived on 2026-08-14; in trap (i), the mini-Uchuu L-Halo files sage-model wrote in 2022 carry the flyby-demotion signature.

The original facts were verified against the live repo on 2026-07-04. Later edits include the three startup-refusal rows added on 2026-12-10 (unread parameter, repeated key, snapshot list longer than the arrays), whose messages were checked against `src/core/module_registry.c`, `src/core/read_parameter_file.c` and `src/core/init.c` then, and the entries on `model.seed_all_subhalos` and the `sham` matching modules. Re-verify before trusting anything volatile:

```bash
grep -n "Unknown key" src/core/read_parameter_file.c        # unknown-key rejection messages
grep -rn "Unknown MODEL" Makefile                            # build selector guard
grep -n "def get_profile_axes" plot/mimic-plot/output_utils.py  # axis key trap (e)
grep -n "DEBUG_LOG_MAX_CALLS" src/util/error.h               # DEBUG_LOG rate limit (5/site)
grep -rn "check_memory_leaks" src/util/                      # leak report entry point
grep -n "compatible with processing_order" src/core/read_parameter_file.c  # reader/order mismatch
git log --oneline 6cbeafe4 -1                                # trap (a) story
ls models/halos-only/                                        # empty-pipeline model exists
```

The tolerance values (local rtol 1e-6 / atol 1e-10, CI `MIMIC_BASELINE_RTOL=1e-3`) live in `tests/framework/harness.py` and `.github/workflows/ci.yml` — check there if a tolerance dispute arises.
