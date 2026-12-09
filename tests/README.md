# Mimic Test Suite

Quick reference for running tests. See [docs/DEVELOPER-GUIDE.md](../docs/DEVELOPER-GUIDE.md#testing) for complete testing documentation.

## Table of Contents

1. [Quick Start](#quick-start)
2. [Test Tiers](#test-tiers)
3. [Structured Markers and Summary Mode](#structured-markers-and-summary-mode)
4. [Running Individual Tests](#running-individual-tests)
5. [Directory Structure](#directory-structure)
6. [Test Data](#test-data)
7. [Writing Tests](#writing-tests)
8. [Troubleshooting](#troubleshooting)
9. [Documentation Directory](#documentation-directory)

## Quick Start

```bash
# Run the core suite (from mimic root directory)
make tests

# Run specific test tiers
make tests-unit          # C unit tests
make tests-integration   # Python integration tests
make tests-scientific    # Scientific validation
make tests-converter     # manual: converter self-tests (convert/mimic-convert/tests/); not run by make tests
make tests-bench         # manual: bench self-tests (bench/mimic-bench/tests/); not run by make tests (the tests that run ./mimic skip unless it is built for sage16 on mini-millennium and the mini-millennium trees are present)
make tests-horizontal-v3  # v3 reader, retention and identity battery + package tests (including the chunked-sweep test) on fixtures (own CI job, which also runs the integration tier on `mini-millennium-horizontal`, `make tests-snapshot-global` and `make tests-distributed`)
make tests-snapshot-global  # post_snapshot phase, typed callback/schema, sham_rank_match and hod_populate batteries on fixtures
make tests-snapshot-global-sham  # sham_rank_match unit and end-to-end tests (also run by tests-snapshot-global)
make tests-snapshot-global-hod  # hod_populate unit and end-to-end tests (also run by tests-snapshot-global)
make tests-snapshot-global-identity  # manual: disabled-mode output identity vs the pre-feature reference commit
make tests-distributed  # needs MPI (CI runs it in the horizontal-v3 job): serial vs MPI identity at -np 1,2,3,4,8, plus chunked legs (forest_chunks 2,3,8 and -np 2x2, 3x3), on the forest_blocks fixture (MPIRUN="mpirun --oversubscribe" on small machines)
make tests-rate  # manual, needs MPI: the rate fixtures and test_rate_jump on halos-only: vertical vs horizontal driver, task and chunk counts, module order and record creation (CI runs it in the horizontal-v3 job; MPIRUN="mpirun --oversubscribe" on small machines)
```

Append "summary" to suppress most output and only show warnings, failures, skipped tests, and final suite outcomes (e.g. `make tests summary`).

NOTE: `MODEL` and `SIMULATION` default to `sage16` and `mini-millennium`. Change `DEFAULT_MODEL` and `DEFAULT_SIMULATION` in the `Makefile`, or override them per command, when you want a different package pair.

## Test Tiers

**Unit Tests** (`tests/unit/`)
- C-based tests for individual functions and modules
- Can take up to about 3 minutes for the selected package pair
- Core tests cover memory management, I/O, generated properties, and infrastructure
- Selected-simulation tests come from `simulations/<SIMULATION>/_tests/unit/`
- Selected-model tests come from `models/<MODEL>/modules/**/_tests/` and `models/<MODEL>/modules/_tests/`

**Integration Tests** (`tests/integration/`)
- Python-based end-to-end workflow tests
- Can take up to about 3 minutes for the selected package pair; `make MODEL=halos-only SIMULATION=micro-uchuu-ascii tests-integration` is the exception and takes about 90 minutes
- Core tests cover pipeline execution, output formats, and model-neutral contracts
- Selected-simulation tests come from `simulations/<SIMULATION>/_tests/integration/`
- Selected-model integration tests come from `models/<MODEL>/modules/**/_tests/`

**Scientific Tests** (`tests/scientific/`)
- Python-based physics validation
- Usually quicker than the other tiers for the shipped configuration, around tens of seconds
- Core scientific tests validate model-neutral scientific contracts
- Selected-simulation tests come from `simulations/<SIMULATION>/_tests/scientific/`
- Selected-model scientific tests come from `models/<MODEL>/modules/**/_tests/`

The `make MODEL=<name> SIMULATION=<name> tests-unit`, `tests-integration`, `tests-scientific`, and `tests` targets run core tests, selected-simulation tests, and, for full-validation simulations, tests declared by the selected model package; because the tiers run a TEST_BUILD executable, their registries are generated with `MIMIC_TEST_BUILD=1`, which also admits the framework fixtures' own declared tests (currently `src/module_system/test_fixture/_tests/`). Empty generated lists are valid; a tier with no model or simulation tests still runs the core tests and exits successfully. `make tests` does not run the package-independent converter suite (`tests-converter`, ~6 min, needs the `mimic_venv` Python stack; `tests/framework/unittest_runner.py` runs it and emits one marker per test case); run it by hand when a change touches the converter or a Mimic file it reads or builds ([Testing](../docs/DEVELOPER-GUIDE.md#testing)). CI runs it. `make tests-horizontal-v3` is separate and needs no real dataset: it builds `MODEL=halos-only SIMULATION=mini-millennium-horizontal` itself and runs the version 3 reader and retention C tests plus the package's gap-retention, schema-conformance and chunked-sweep tests on the committed fixtures (`_tests/integration/test_chunked_sweep.py` runs `halos-only` on `forest_blocks` at `forest_chunks` 1, 2, 3 and 8 and 2 with `--compress`, requiring identity and partition row order against `G = 1`, idle chunks at 8, and the multi-visit failure window), failing on any unexpected skip or not-applicable case (every case here is meant to apply; the one allowlisted NA is `test_int_link_package_rejects_v3`, which does not apply to a package whose links are `long long`; these tests do not apply under the default pair, so `make tests` cannot cover them); CI runs it as its own job. `make tests-snapshot-global` is likewise separate and needs no real dataset; it calls `tests/manual/run_snapshot_global_battery.py`, which in sequence builds `MODEL=halos-only` on `micro-uchuu-ascii-horizontal` and `mini-millennium-horizontal` as test builds and runs `tests/integration/test_snapshot_phase.py` on each, runs the typed-callback C unit test (`test_snapshot_module_contract`) and `tests/integration/test_snapshot_module_schema.py`, and finishes with the `sham` group (the `sham_rank_match` unit and end-to-end tests under `MODEL=sham` on the micro-Uchuu fixture), which `make tests-snapshot-global-sham` runs alone (`--only sham`), and the `hod` group (the `hod_populate` unit test and the fixture cases of its end-to-end test under `MODEL=hod` on the micro-Uchuu fixture; the test file's vertical cases are not in this group and run in the integration tier of a `MODEL=hod SIMULATION=mini-millennium` build), which `make tests-snapshot-global-hod` runs alone (`--only hod`). It takes about 30 s with warm builds, across its four test-build pairs, four groups and 115 declared cases; a cold first run rebuilds each pair and takes longer. The runner is built on the shared battery machinery in `tests/framework/battery.py`. Marker policy for both battery targets (the identity test gates only on exit status and on FAIL, ERROR, SKIP and NA markers, with no declared count): a non-zero exit, any `MIMIC_RESULT: FAIL`, `ERROR`, `SKIP` or `NA` (these batteries have no legitimate skip), or a PASS-plus-WARN count different from the cases the test file declares (`def test_` or `TEST_RUN(`; for the `hod` integration file only its `test_fixture_*` cases, which the group selects with `--cases fixture`) fails the step; a `WARN` is surfaced in the summary but is not fatal, as in `make tests`. The output goes to `build/snapshot_global_tests.log` (or `build/snapshot_global_sham_tests.log` or `build/snapshot_global_hod_tests.log`). The runner regenerates the caller's `MODEL`/`SIMULATION` generated code in a `try`/`finally`, with SIGHUP, SIGINT, SIGQUIT and SIGTERM converted to `SystemExit` so the restore also runs on an interrupt, and a failed restore fails the target; the one residual is SIGKILL, after which `make generate` with your `MODEL` and `SIMULATION` restores them. The executable is left a TEST_BUILD binary (rebuild it with `make`). It never launches a real-data gate or the reference-commit comparison. The snapshot-phase tests run `test_snapshot_fixture`, which probes `module_emit_event` from inside its callback; the core registry logs one expected `ERROR` line per snapshot (`module_emit_event called during post_snapshot dispatch`) when it rejects the probe, while the fixture logs only its INFO marker; that line is the assertion's evidence, not a failure. Model tests are not registered for horizontal packages, so these targets invoke the declared tests by path instead of widening `FULL_MODEL_TEST_SIMULATIONS`.

**Manual tests (`tests/manual/`).** Files under `tests/manual/` are explicitly invoked and never auto-discovered: `scripts/generate_test_registry.py` globs only `tests/unit`, `tests/integration`, `tests/scientific` and the packages' own `_tests/` directories, never `tests/manual/`, so nothing here enters `make tests`. `tests/manual/test_snapshot_disabled_identity.py` (run by `make tests-snapshot-global-identity`), `tests/manual/test_reference_identity.py` (run by `make tests-reference-identity`, described below) and `tests/manual/test_distributed_identity.py` (run by `make tests-distributed`, described below) are the three such tests (`tests/manual/run_snapshot_global_battery.py` and `tests/manual/run_rate_battery.py` beside them are battery runners, not tests; the latter is described below, and `tests/manual/run_rate_cost.py` runs the rate integrator's cost driver). The disabled-mode identity test requires, for `halos-only` and `sage16`, fixed and dynamic timestepping, on the committed vertical and gapped version 3 fixtures, that a run with `modules.post_snapshot` absent and a run with `post_snapshot: []` each reproduce the reference run's per-ID bytes (through the unchanged `scripts/compare_cross_format_identity.py`), files, HDF5 objects, master-file external links, datasets, attributes and metadata, apart from named provenance differences, and it proves its own comparator against injected-defect and control cases built from the `sage16` vertical fixed leg's output (every injected defect rejected, every control accepted; how many of each it ran is logged and recorded in `evidence.json`, and the number varies with the named datasets the output carries). The reference is pinned in the test as `REFERENCE_COMMIT_DEFAULT` (the pre-feature commit `501bac12f654d9622b797bc9b26c536e5385aca2`, with an in-file re-anchor procedure); `REFERENCE_COMMIT=<hash>` overrides it outright, and either way the commit must be an ancestor of HEAD with no feature symbol, carry every package and run-file path the legs select, and ship the same `sage16_mini-millennium.yaml` as HEAD. It needs no real dataset and takes about a minute; it writes `build/snapshot_global_identity.log` itself and exits non-zero on any FAIL, ERROR, SKIP or NA marker and surfaces WARN (it has no declared case count). Build worktrees are cached by commit under `output/snapshot-global-identity/worktrees/<commit12>__<model>__<simulation>` (the gates' scratch parent), created only when missing, verified to be a linked worktree registered with this repository under that root (a symlinked or unregistered entry is refused) and a clean checkout of their commit (otherwise the test stops rather than reuse one) and rebuilt incrementally, so a new HEAD adds four registrations and the reference adds none. Runs, logs, mutation copies and `evidence.json` go under `archive/snapshot-global-identity/<stamp>/`. Nothing is removed by the test: when more than 50 `snapshot-global-identity` worktree registrations exist it reports a `WARN`, and the clean-up is manual — move old worktree directories and stamps to cold storage, then run `git worktree prune`, which drops the registrations whose directories are gone without deleting anything. The reference identity test is the byte gate for a change that must not move a result: `make tests-reference-identity REFERENCE_COMMIT=<hash>` (required, with no pinned default; the commit must be an ancestor of HEAD whose Makefile already writes the build-mode markers, `15d7e8c4` of 2026-06-12 or later, that carries every selected leg's package with run files identical to HEAD's (for `sage26`, 2026-11-09 or later), and the `src/`, `models/`, `simulations/`, `scripts/` and `Makefile` trees must have no uncommitted edit) builds that commit and HEAD and requires, for the selected legs of `{halos-only, sage16, sage26} x {vertical, horizontal mini-Millennium} x {fixed, dynamic}` (every leg unless `REFERENCE_IDENTITY_MODELS` selects models, below) on the real data the two simulation packages' `snapshots` links point to, the same files, HDF5 objects, master-file links, attributes (apart from the named provenance) and `metadata/` files, byte-equal datasets including each partition's `Galaxies` (so row order inside a partition is checked) and per-`UniqueGalaxyID` byte identity of every Galaxies field, created rows included (through the unchanged comparator with its `--compare-created` pairing, since both runs of a leg come from one driver; HDF5 creation properties such as chunking and compression are not compared), using the output comparison it shares with the disabled-mode test through `tests/framework/parity_gate.py`. That comparison carries one standing rule for `metadata/output_schema.json`: two schemas that differ are permitted, and recorded under the one label `metadata/output_schema.json: source_md5 build provenance only`, only when their parsed contents are equal apart from `source_md5` and each side's `source_md5` equals the build digest of its own worktree (`build/generated/property_hash.txt`, carried as `OutputRun.source_md5`); `source_md5` digests the generator and its inputs, not the schema, so it moves with the generator's bytes alone. Any other difference (a field added, removed or reordered, a description, a unit, `binary_record_size`), a `source_md5` that is not its side's digest and a side with no known digest are errors. The rule is keyed to no commit and has no expiry; it applies to every caller of `compare_outputs()` whose `metadata_delta` hook does not judge the file first, so the reference identity test gets it, and the disabled-mode test's own hook keeps its stricter verdict (a `source_md5` change alone is an error there). Each selected leg also requires both runs to record the leg's model, simulation, commit and timestep scheme. It fails, never skips, when a dataset is absent, and when a worktree's `snapshots` link does not resolve to the main tree's. Reference worktrees are cached per commit under the same root as above; HEAD uses one reusable worktree per package pair (`head__<model>__<simulation>`), detached to HEAD (checked for untracked runtime files before and after the checkout) and rebuilt incrementally on every run; a cache entry that is a symlink, lies outside the root or is not a linked worktree registered with this repository, or a worktree holding an untracked file under the runtime paths, is refused. Each worktree's `output` points at a run's archived output only while that run executes, and at the archive's `scratch-output/` afterwards, so a later manual `./mimic` in a worktree never writes into the evidence. `REFERENCE_IDENTITY_HEAD_EXTRA_CFLAGS` and `REFERENCE_IDENTITY_HEAD_EXTRA_LDFLAGS` give the HEAD build candidate `EXTRA_CFLAGS`/`EXTRA_LDFLAGS` (named in the log) to gate a build flag against the reference without committing it; the caller's own `EXTRA_CFLAGS`/`EXTRA_LDFLAGS` reach neither build (nor the disabled-mode test's). `REFERENCE_IDENTITY_MODELS` selects the models whose legs run: a comma-separated list of `halos-only`, `sage16` and `sage26` (case-sensitive, no repeats, spaces and tabs around a name ignored), each selected model running its four legs in the gate's own order; unset, empty or only spaces and tabs selects all three and all twelve legs. A model that is not selected is not built, its legs have no stage and emit no marker, and its package need not exist at either commit or match between them; every run-wide check and every check of a selected leg still applies. Any other value is refused before the lock is taken, with a message on standard error and exit status 2, and no log or archive is written. The first stage logs the selection and records it in `evidence.json` (`selection`: the value as given, `null` when unset, and the models selected), and the verdict stage reports an unselected leg as `not selected`, never as a pass, closing with a count such as `8 of 12 legs passed, 4 not selected`; its parsing, wiring, recording and verdicts are tested in the core tier by `tests/integration/test_reference_identity_selection.py`, without a build. The Makefile's own mode markers (`build/.last_compile_mode`, `build/.last_exec_mode`) make a flag change recompile and relink, and after every build the test asserts that they record exactly the requested flags (empty for the reference) and copies both into `evidence.json`. It writes `build/reference_identity.log`, archives runs and `evidence.json` under `archive/reference-identity/<stamp>/`, and removes nothing at all. The two identity tests share the worktree root and hold an exclusive lock on it (`.lock` there) for their whole run, so one refuses to start while the other, or a second copy of itself, is running. Their worktree, comparison, marker and lock helpers are tested in the core tier by `tests/integration/test_parity_gate_helpers.py`, and the known-good and known-bad controls of the gate's verdict functions (`compare_outputs`, `compare_hdf5_file`, `compare_attributes`, `check_provenance`, `run_manual_gate`, `committed_run_file`, `redirect_output` and `resolve_reference`) by `tests/integration/test_reference_identity_controls.py`; both create throwaway git repositories or runs under `TMPDIR` and so need `TMPDIR` outside this repository. Add a manual test only for evidence that must not run with the tiers, and give it a `make` target.

**Distributed identity gate (`make tests-distributed`).** `tests/manual/test_distributed_identity.py` proves the distributed horizontal driver's acceptance predicate on committed data and needs MPI (`mpicc`, `mpirun`) but no real dataset. It first compiles `tests/mpi/test_snapshot_collectives_mpi.c` with `mpicc -DMPI` against `src/core/snapshot_collectives.c` and the util sources only (the test stubs the running-callback accessor as NONE) and runs it at `-np 3`: the rank collective against a brute-force oracle with an empty task and cross-task ties, NaN and duplicate-id errors agreed on every task, and the reductions and `any` against hand sums. Then, for `halos-only`, `sage16`, `sage26`, `sham` and `hod` on `mini-millennium-horizontal`'s `forest_blocks` fixture (six forests over seven gapped snapshots, through `simulations/mini-millennium-horizontal/_tests/input/forest_blocks_<model>.yaml`), it builds the non-MPI binary and runs serially (requiring, for `sham`, that every `SHAM audit` line assigns and masks at least one rank), then builds `USE-MPI=yes` and runs under `$MPIRUN -np N` for N in 1, 2, 3, 4 and 8: at `-np 1` the output keeps today's unsuffixed names and logs no partition; above it the master holds `File<snap>_task<t>` for every task whose `TotHalosPerSnap` sum to the serial count, and task 0 logs the partition; every count passes `scripts/compare_cross_format_identity.py --compare-created` against the serial output, and for `hod` the comparator must report created rows on both sides at every count. The gate is built on the shared battery machinery in `tests/framework/battery.py`. Both binaries are production builds (`TEST_BUILD=no`); the serial one is built with `USE-MPI=` given explicitly and any `USE-MPI` removed from the environment, so it is non-MPI whatever the caller exported. The chunk legs (`input.forest_chunks`) are interleaved per model: the serial chunk legs run right after the serial reference, before the MPI build, and the MPI chunk legs follow the rank-count runs. For `halos-only`, `sage16`, `sage26` and `hod` (the last through `_tests/input/forest_blocks_hod_chunked.yaml`, the fixture run file without its `post_snapshot` audit, against a serial run of that variant) it runs serial legs at `forest_chunks` 2, 3 and 8 and MPI legs at `-np 2` with 2 chunks and `-np 3` with 3, each through the comparator with `--compare-created` and a `row_order_` check that every partition's `UniqueGalaxyID` column is in the `G = 1` run's file order (every chunked leg, serial and MPI; the MPI task partitions concatenated in task order), with a `chunk_log_` check that the partition headline names the chunk count so a leg cannot pass without chunking, and a `chunked_refused_` check that `sham` and the shipped `hod` run file fail at configuration at `forest_chunks: 2` without reaching "Opened horizontal run". `MPIRUN` (environment, default `mpirun`) is the launcher; use `MPIRUN="mpirun --oversubscribe"` on a machine with fewer than eight cores, as CI does. Every build and launch runs in its own process group under a timeout; a timeout or an interrupt terminates the whole group (SIGTERM, then SIGKILL) before the gate continues or restores generated code. Every check emits a `MIMIC_RESULT:` marker, and any FAIL, SKIP or NA fails the target (it has no legitimate skip). Running the script directly with `--only <model>` is a development aid, not the gate: it ends with a `PARTIAL:` summary and exit status 3. The log is `build/distributed_tests.log`, run outputs go to `output/distributed-identity/gate/` (replaced each run), the caller's generated code is restored in a `finally`, and the executable is left the last MPI build (rebuild it with `make`).

**Rate battery (`make tests-rate`).** `tests/manual/run_rate_battery.py` proves the rate mode's identity predicates in 542 checks over four legs and needs MPI (`mpicc`, `mpirun`) and no data outside the repository. It builds its own test-build pairs (the rate fixtures and `test_rate_jump` are compiled in test builds only): `halos-only` on `mini-millennium`, then on `mini-millennium-horizontal` without and with `USE-MPI=yes`. Every leg runs the four rate fixtures (`test_rate_supply`, `test_rate_formation`, `test_rate_feedback`, `test_rate_stripping`) in one rate phase and `test_rate_jump` in a discrete phase after it, with the modules and parameters of `simulations/mini-millennium-horizontal/_tests/input/forest_blocks_rate.yaml`. The legs, with the number of cases each compares:

- **Cross-driver (6 cases).** The committed single-file mini-Millennium tree, `tests/data/input/trees_063.0`, in both layouts: read as it is by the vertical driver, and converted at the start of the leg by `convert/mimic-convert/convert_trees.py` (ingest, transpose and write, into `output/rate-battery/cross/convert/`) for the horizontal driver; `halos-only` with the rate modules, for four pairs of runs: explicit fixed, explicit dynamic, implicit fixed, and one stiff case (the fixture's rate coefficients scaled by `1e3` under the explicit scheme, which must show rejected steps and a largest `K_max` above the positivity cap of 1.8 in both drivers). Each pair must give per-`UniqueGalaxyID` byte identity of every field through `scripts/compare_cross_format_identity.py`, identical step statistics, and the same sequence of tree rows in every FoF group. The horizontal run is then repeated in two other orders of the four rate modules (the reverse and one other), each byte-identical to the first in every `Galaxies` field and identical in step statistics. These reordered runs are what can detect a missing canonical order: the tree file's 23,055 output rows show it (with modules and transfers listed and keyed in run-file order, both fail on `Galaxies` bytes), while the 24-order fixture leg has too few rows (9 to 13 per snapshot) for a rounding difference to surface.
- **Task and chunk (10 cases).** The committed `forest_blocks` fixture, a non-MPI serial run against `-np 1, 2, 3, 4, 8` and `forest_chunks` 2, 3 and 8, and against `-np 2` with 2 chunks and `-np 3` with 3, with `--compare-created`, the per-partition row order and identical step statistics.
- **Permutation (46 cases).** The same fixture on one binary, the four rate modules in every one of their 24 orders under each scheme, each compared against the first order: byte-identical `Galaxies` datasets in row order, identical step statistics, and every master-file `RunProperties` dataset and attribute equal except `EnabledModules`, `RunEndTime` and the `Version` build attributes.
- **Record creation (5 cases).** `test_fixture` creates records in `pre_timestep` ahead of the rate phase, with `RateFixtureHot` and `RateFixtureCold` of the created records set by its optional `TestFixtureCreatedContent` parameter. A serial run must complete with created rows, the leg asserts that created rows with non-zero fixture state exist, and `-np 1, 2, 3, 4, 8` must match it through `--compare-created`, in row order and in step statistics, so the rate pass's handling of created rows (their content, ordering and write-back) is compared, not just their presence.

Every leg first asserts that the seven `RateFixture*` properties are finite, non-negative and non-zero in some rows of its reference output, so no comparison is made over zeros, and each leg reports its compared cases against the count its design implies. Step statistics are identical when every attribute and dataset of the master file's `RunProperties/RateIntegration` is byte-equal. `MPIRUN` (environment, default `mpirun`) is the launcher, `MPIRUN="mpirun --oversubscribe"` as in CI. The CI `horizontal-v3` job runs the whole battery in its own step; the cross-driver leg's conversion and 14 runs take about 20 seconds; running the script directly with `--only <leg>` is a development aid, not the gate: it ends with a `PARTIAL:` summary and exit status 3. Every build and launch runs in its own process group under a timeout; any FAIL, ERROR, SKIP or NA marker fails the target (it has no legitimate skip). Every line the battery prints also goes to `build/rate_tests.log`, run outputs go to `output/rate-battery/` (replaced each run), the caller's generated code is restored in a `finally`, and the executable is left the last test build (rebuild it with `make`). The three manual batteries (rate, distributed identity and snapshot-global) share their machinery (the process-group runner, the log, the marker bookkeeping, the comparator call and the restore of generated code) through `tests/framework/battery.py`, and the rate fixture's run-file helpers live in `tests/framework/rate_fixture.py`. The integrator's cost driver is not part of the battery: `python3 tests/manual/run_rate_cost.py` (standard library only; it needs a built tree, because `tests/manual/rate_cost.c` includes the generated headers, and says so if they are missing) times the integrator alone under each scheme and exits non-zero when a stated bound misses.

Full model validation runs for `mini-millennium`, `micro-uchuu`, `micro-uchuu-hdf5`, and `micro-uchuu-ascii`. The three micro-Uchuu packages intentionally use their production `simulation_info.yaml` files so the same small catalogue validates the L-Halo binary, Consistent-Trees HDF5, and Consistent-Trees ASCII reader paths. Larger packages such as `millennium`, `mini-uchuu`, and `uchuu` run core and selected-simulation tests against fixture-sized inputs and skip selected-model physics tests; they rely on the default and micro catalogues for full model validation.

**Horizontal packages.** The generic tiers take a package's shape from its own metadata (`input.processing_order`, read by `scripts/discovery.py`), never from its name. For a horizontal package `scripts/generate_test_inputs.py` writes HDF5-only run files with no input file range, pointed at the package's committed fixture by `simulations/<package>/_tests/input/test_simulation.yaml` and requesting that fixture's last snapshot (plus `core/test_binary.yaml`, which only the C unit tier parses); `create_test_param_file()` and `default_run_file()` then pick the HDF5 run file. A test that needs the vertical path (binary output, `--skip`, an input file range, forest partitioning, MPI ranks or a vertical reader) reports NA through `not_applicable_if_selected_package_is_horizontal()` with a reason naming what it needs. Six horizontal packages run the generic unit and integration tiers on committed, test-sized fixtures: `mini-millennium-horizontal` (`_tests/data/worked_graph/`), `micro-uchuu-ascii-horizontal` (`_tests/data/worked_ascii/`, a version 3 dataset converted by `convert_trees.py` from the committed synthetic Consistent-Trees ASCII source in `_tests/data/source/`, at the package's own snapshot spacing and rebuilt by `_tests/data/regenerate.sh`), `millennium-horizontal`, `mini-uchuu-horizontal` and `micro-uchuu-horizontal` (each the synthetic `worked_graph` forest converted under its source package's own metadata, rebuilt by its `_tests/data/regenerate.sh`) and `shin-uchuu-ascii-horizontal` (`_tests/data/worked_ascii/`, the same synthetic source converted under Shin-Uchuu's metadata and snapshot spacing, rebuilt by `_tests/data/regenerate.sh`). The two `worked_ascii` fixtures are rebuilt by thin wrappers over `simulations/micro-uchuu-ascii-horizontal/_tests/data/source/convert_worked_ascii.sh <horizontal package> <vertical source package>`, which generates the ASCII source per package (it embeds the scale factors), converts it in a temporary directory, installs the dataset and its a_list, and fails if the installed `snapshot_*.h5` files are not exactly the converted set; re-running either wrapper must leave `git diff` empty for the committed `.h5` files. These fixtures exercise each package's compiled schema, reader and driver, not its halo population. `micro-uchuu-hdf5-horizontal` ships no fixture, because no existing generator writes a Consistent-Trees HDF5 source of test size; its generated manifest records the skip reason and every run-file-driven test skips with it, so nothing opens its production dataset. No horizontal package runs its model's own tests (`FULL_MODEL_TEST_SIMULATIONS` in `scripts/discovery.py`): the sage16 module integration tests read binary output. Runtime claims for a horizontal package still rest on its parity gate (`make MODEL=halos-only SIMULATION=<package> tests-scientific`, on a machine holding both datasets), and `make tests-horizontal-v3`.

## Structured Markers and Summary Mode

Every C unit, Python integration, and Python scientific test should emit a structured result marker:

```text
MIMIC_RESULT: PASS <test_name>
MIMIC_RESULT: FAIL <test_name> [-- <reason>]
MIMIC_RESULT: SKIP <test_name> [-- <reason>]
MIMIC_RESULT: NA <test_name> [-- <reason>]
MIMIC_RESULT: WARN <test_name> [-- <reason>]
MIMIC_RESULT: ERROR <test_name> [-- <reason>]
```

SKIP and NA are different promises. SKIP means the test applies to the selected `MODEL`/`SIMULATION` pair but cannot run here (HDF5 not built, data or fixtures missing, `mimic` not built, running as root), so it stays visible. NA (not applicable) means the test does not apply to the pair at all, a deterministic consequence of the selection: a horizontal-only case under a vertical package, a vertical-only case under a horizontal one, a fixture built for a different compiled package, or a baseline for another pair. A horizontal package that ships no committed fixture is a SKIP, not NA, because that is a coverage gap. Neither is a failure.

Summary mode filters these markers directly. Pass and NA markers are suppressed (NA stays in the full log and is counted); failures, skips, warnings, and errors stay visible. Each tier ends with a counts line, `<Tier> Test Summary: passed=N failed=N skipped=N n/a=N` (plus `warned=N` when non-zero, and `compile_errors=N` for the unit tier), shown in both modes just before the tier's TL;DR. It counts test cases from the markers, not test files: passed includes WARN, failed includes ERROR, and a test file or binary that exits non-zero without emitting a FAIL or ERROR marker adds one failure, so a crash never reads as zero failures. The tally and the live-or-summary running of each test file live in `scripts/lib/test_tally.sh`, shared by the Makefile recipes and `tests/unit/run_tests.sh`. The converter tier joins the protocol through `tests/framework/unittest_runner.py`, which runs the converter's stdlib-unittest suite (the package itself stays free of any Mimic import) and prints one marker per test case; `tests/integration/test_unittest_marker_runner.py` checks that adapter on a synthetic suite. A gate that must run every case (`tests-horizontal-v3`, the snapshot-global battery, the distributed and disabled-mode identity gates, and the CI check for the horizontal-run cases) fails on NA as well as SKIP, because for such a gate an NA means the guard is wrong.

- C tests use `TEST_MARKER_*`, `TEST_RUN`, and `TEST_ASSERT*` from `tests/framework/test_framework.h`. Use `return TEST_SKIP_WITH("reason")` when a test applies but cannot run in the current configuration, and `return TEST_NA_WITH("reason")` when it does not apply to the selected pair.
- Python tests use `result_pass`, `result_fail`, `result_skip`, `result_warn`, `result_error`, `TestSkipped` and `TestNotApplicable` (with `result_na`) from `tests/framework`.
- A package's parity gate (`_tests/scientific/test_cross_format_identity.py`) is one `GatePackage` over `tests/framework/parity_gate.py`, and a horizontal package's schema test (`_tests/integration/test_schema_conformance.py`) one `SchemaPackage` over `tests/framework/schema_conformance.py`; add checks to the framework module, not to a package file. A gate that names a dataset outside its package's own `snapshots` (`GatePackage.horizontal_dataset` for the horizontal side, `GatePackage.vertical_dataset` for the vertical side) needs no subclass: `ParityGate` threads the named dataset and its a_list through every stage, and the Shin-Uchuu subset gates are plain `ParityGate`s. The gate host is a horizontal package, or a vertical package whose gate runs the reverse direction (`shin-uchuu`). The pure run-file helpers are tested in the core tier by `tests/integration/test_parity_gate_helpers.py`.
- How `compare_halos_comprehensive`, `validate_range`, `find_nonfinite` and `plot_checks.record_dtype_of` judge an array field (a second dimension of any width but 3, such as a per-snapshot property) is tested in the core tier by `tests/integration/test_framework_array_fields.py`, on synthetic arrays with no run.

## Running Individual Tests

Run commands from the repository root so relative paths match the test fixtures.

For full or long-running test sessions, capture a log and check the exit code explicitly:

```bash
mkdir -p archive/test-logs
make tests > archive/test-logs/tests.log 2>&1
test_rc=$?
tail -n 80 archive/test-logs/tests.log
rg -n "^MIMIC_RESULT: (FAIL|SKIP|WARN|ERROR)" archive/test-logs/tests.log
rg -n -i "traceback|fatal|segmentation fault" archive/test-logs/tests.log
echo "exit_code=${test_rc}"
```

Treat any non-zero exit code as a failure.

**Unit tests**:
```bash
tests/unit/run_tests.sh test_memory_system
tests/unit/run_tests.sh test_unit_sage_apply_cooling
```

Unit tests are compiled on demand through the runner. Use the test name without `.c`; the runner refreshes generated module/test registries before building. Add `MODEL=<name> SIMULATION=<name>` when testing a non-default package pair.

**Integration tests**:
```bash
python3 tests/integration/test_full_pipeline.py
python3 tests/integration/test_output_formats.py
python3 models/sage16/modules/sage_apply_cooling/_tests/test_integration_sage_apply_cooling.py
```

Integration tests are plain Python scripts. You can run core tests under `tests/integration/`, simulation-owned tests under `simulations/<simulation>/_tests/integration/`, or module-specific scripts under `models/<model>/modules/<module>/_tests/`. Shared core and simulation test run files are generated under `build/generated/test_inputs/<MODEL>/<SIMULATION>/`; set both explicitly when the built executable is not the default sage16/mini-Millennium build.

**Scientific tests**:
```bash
python3 tests/scientific/test_scientific.py
```

Scientific validation has two repository-level scripts in `tests/scientific/`: `test_scientific.py` (model-neutral scientific contracts) and `test_compare_cross_format_identity.py` (an adversarial self-test of `scripts/compare_cross_format_identity.py`, the comparator behind the cross-format identity gate — it synthesises its own HDF5, needs no dataset and no Mimic run, and takes seconds; the comparator exits 0 when no comparison failed, 1 when one did, 2 on a usage or input error, and 3 on a failure of the comparator itself, and the self-test pins each). Future simulation or module scientific tests can be run the same way with `python3 path/to/test.py`.

## Directory Structure

```text
tests/
├── unit/               # C unit tests
├── integration/        # Python integration tests
├── scientific/         # Core scientific validation tests
├── manual/             # Explicitly invoked tests; never auto-discovered (see "Manual tests")
├── framework/          # Shared test utilities (harness, markers, runner, data loader,
│                       #   comparison helpers, C/Python test templates, and framework headers;
│                       #   parity_gate.py and schema_conformance.py carry the horizontal
│                       #   packages' parity gates and schema-conformance tests;
│                       #   plot_checks.py and plot_derivations.py carry the model
│                       #   packages' figure tests)
├── data/               # Shared mini simulation data, output fixtures, baselines
└── generated/          # Auto-generated test metadata
```

User-facing model run files live under `models/<model>/input/`. Model-owned test inputs live beside the owning model tests, for example under `models/<model>/modules/_tests/input/`.
Simulation-owned tests live under `simulations/<simulation>/_tests/`.
Generated shared test run files live under `build/generated/test_inputs/<MODEL>/<SIMULATION>/`. Run `make MODEL=<name> SIMULATION=<name> generate-test-inputs` to materialize them manually; direct Python harness usage also generates missing files on demand.

## Test Data

The default full suite uses mini-Millennium simulation data, automatically downloaded by `./scripts/first_run.sh`.

Location: `simulations/mini-millennium/snapshots/`

The micro-Uchuu full-validation suites use their package `simulation_info.yaml` data paths. Tests that require locally mounted production data should skip cleanly when that data is absent.

## Writing Tests

See [docs/DEVELOPER-GUIDE.md](../docs/DEVELOPER-GUIDE.md#testing) for:
- Writing unit tests
- Writing integration tests
- Writing scientific tests
- Test framework utilities

## Troubleshooting

**Tests fail after code changes**: Run `make clean && make` before testing

**Missing test data**: Run `./scripts/first_run.sh` to download

**Integration or scientific tests fail**: Ensure Python environment activated (`source mimic_venv/bin/activate`)

**Wrong model or simulation at runtime**: Rebuild with the same selectors as the run file, for example `make MODEL=sham SIMULATION=micro-uchuu-ascii-horizontal` for the SHAM/micro-Uchuu fixture package pair. Mimic fails fast if a run file selects a model or simulation property package that does not match the executable.

**Unit test command not found**: Do not run `./test_memory_system.test` directly from `tests/unit/`; use `MODEL=<name> SIMULATION=<name> tests/unit/run_tests.sh <test_name>` so the binary is rebuilt with current generated sources.

**Need more detail**: See [docs/DEVELOPER-GUIDE.md](../docs/DEVELOPER-GUIDE.md#testing)

## Documentation Directory

- [README.md](../README.md): project overview and shortest path to a first result
- [docs/VISION.md](../docs/VISION.md): architectural principles and design boundaries
- [docs/USER-GUIDE.md](../docs/USER-GUIDE.md): installation, run configuration, output analysis, plotting, and troubleshooting
- [docs/DEVELOPER-GUIDE.md](../docs/DEVELOPER-GUIDE.md): extending models, modules, simulations, properties, tests, and generated metadata
- [docs/STYLE-GUIDE.md](../docs/STYLE-GUIDE.md): naming, comments, documentation, metadata, tests, and review conventions
- [plot/mimic-plot/README.md](../plot/mimic-plot/README.md): detailed plotting manual
- `models/<model>/README.md`: model-package science scope, module pipeline, parameters, plots, and references
- `simulations/<simulation>/README.md`: simulation-package data, units, snapshot lists, and maintenance notes
