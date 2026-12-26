# Implementation Plan: Phase 1, the General Capabilities v1.8 Needs

**Purpose:** The implementation plan for Phase 1 of [`MIMIC-DEVELOPMENT-PATHWAY.md`](MIMIC-DEVELOPMENT-PATHWAY.md): what the rate mode, the bench, the benchmark tool and the guides must do before v1.8 and the three campaigns. Eight slices for a Project Manager, each independently gateable, and one throwaway trial that follows them.

**Status:** Reviewed by the external panel (two reviewers, three rounds, 2026-12-26; every finding verified and settled). Decisions A to G approved by the owner the same day. Not yet run. Planned at `ba670d2d`. Moves to `archive/dev-plans/` when done.

---

## Context

Everything here is general: it would serve any rate model, any calibration over the time step, any user timing Mimic. Nothing here is a result for the paper, and no shipped model's output changes.

### Decisions this plan takes

Approved by the owner on 2026-12-26. Each is written into its slice as the contract.

| | Decision | Why |
|---|---|---|
| A | A transfer may take from the central (`from_record: central`), but not run from the central to the evaluated satellite | No shipped physics needs it, and beside any satellite-to-central transfer it makes a cycle the implicit scheme cannot solve |
| B | A transfer out of the central runs on the central's time interval, as every transfer runs on its donor's | The integrator's positivity cap needs every outflow of a reservoir to share one interval. A law whose satellites have another interval rescales by the two |
| C | A group too large for the rate mode's memory limit is refused, never split or approximated | Splitting a group changes the coupled system. The largest groups seen so far (about 3,000 rows) need tens of megabytes against a 4 GiB limit |
| D | The signed `sage16` fits and check are reused for the 1 to 200 substep range. The held-out set grows to 512 runs and the 0.075 limit stays, now fixed before any range run | They were written for that range. New fit files would have a new identity, and `compare` would then withhold score differences against the signed calibration |
| E | `sage26` gets one fixed-scheme template, and the spec sets the substep count over the same 1 to 200 range. This replaces "one template per substep count" (decided 2026-12-15) | `trend` refuses entries whose templates differ. The point of that decision, a fixed scheme rather than the dynamic one, is kept |
| F | Output field selection is not built; run stores go on a fast disk | Eight `sage16` runs at once on Millennium files 0 to 7 took 143 to 159 s each on the Scratch disk in the last calibration, 26 s on LaCie Big and 19 to 23 s on the internal SSD (2026-12-26). Writing one snapshot in place of nine, about what field selection would save, took 18 to 19 s. The disk gives most of the gain with no code |
| G | The new planted controls judge containment at the 99.74% level, where the signed rule uses 90% | Every searched parameter must pass at both planted points. If the placements of twelve parameters were perfectly calibrated and independent, across parameters and points, all would pass at 90% about 8% of the time, and at 99.74% about 94%. The signed rule is not changed |

### What is deliberately not here

- A second-order implicit scheme, caching of flux lists, or any other rate-mode performance work.
- Any model's rate laws. The trial's are thrown away, and the forks belong to the Result 3 campaign.
- A run-file key for the memory limit.
- A standing tool for measuring discrepancy floors. Slice 7 uses a pinned copy of the script that measured `sage16`'s.
- Changes to the signed `sage16` definitions or to the second-package check files.

### Where the work happens

- One branch, `phase1/capabilities`, cut from `main` with a clean worktree and this plan committed. The Project Manager never pushes. The main session pushes and opens the pull request, and the branch lands when CI is green.
- Before `init`: `mimic_venv/` exists, `mpirun` works, the mini-Millennium, Millennium and micro-Uchuu trees are linked, and `./mimic` is rebuilt (the binary in the checkout is from an older commit).
- Test suites never run in parallel with each other. Slice 7 and the trial need the machine to themselves for their timings.
- `REFERENCE_COMMIT` below is the commit the branch is cut from. `make tests-reference-identity` builds committed code only, so it runs after the slice's commit and before the slice is accepted.
- `make tests-bench` needs `./mimic` built for `sage16` on `mini-millennium`, or it skips its real-run classes. `make tests-rate` and any other-model build leave a different binary behind, so rebuild first.

---

## Slice 1: A transfer can take from the FoF central

### Intended Change
- `rates.transfers` entries gain an optional `from_record: self | central`, default `self`, the mirror of `to_record`. With `central`, the law is evaluated on each row and its coefficient is a specific rate on the **central's** reservoir.
- Everything between the metadata and the output follows: validation, generated tables, start-up checks, component choice, flux assembly, provenance, documentation.
- The test fixture gains one transfer that uses it.

### Acceptance Criteria
- [ ] `from_record: central` works for an internal transfer and for a sink, under the explicit and the implicit scheme.
- [ ] Omitting `from_record` gives the same generated tables and the same results as before.
- [ ] The metadata validator, the code generator and the start-up check each refuse: an unknown value; `from_record: central` with `from: external`; an internal transfer whose two ends are the same reservoir of the same record; an internal transfer from the central to the evaluated row (`from_record: central` with `to_record: self`).
- [ ] A law with `from_record: central` is also evaluated on the central itself, where both records are the same one, and moves the right amount there.
- [ ] `from_record: central` on its own makes the FoF group one component.
- [ ] `from_record: central` does not imply `reads_central`: a law sees the central's state only when it declares that.
- [ ] Several satellites draining one central match a closed-form solution. The test states the solution and a separate error bound for each scheme, since the implicit scheme's tolerance is not the error it delivers.
- [ ] The central's reservoir stays non-negative when the summed demand would empty it many times over in a substep.
- [ ] Mass and tracer totals close within the ledger's existing tolerance, which is not loosened.
- [ ] The central's tracers leave with the drained mass in proportion.
- [ ] A slaved source whose master is a transfer out of the central delivers its fraction of the amount that left the central, to the record its own `to_record` names.
- [ ] In a group whose rows have unequal time intervals, a transfer out of the central moves the amount its rate gives over the central's interval, while the law is still called with the evaluated row's own time. The test uses a rate that depends on time, so it fails if either clock is the wrong one. From a central whose interval is a sentinel nothing moves.
- [ ] An observer of such a transfer accumulates on the evaluated row, and the Developer Guide says so.
- [ ] A law that returns a bad coefficient on a satellite fails with a message that names the satellite and the central's reservoir.
- [ ] `RunProperties/RateTransfers` records `from_record` for every transfer.
- [ ] Module order, driver and task count do not change the fixture's results, shown by `make tests-rate` with the new transfer's rate non-zero in every leg and a check that it moved mass out of a central that has satellites.
- [ ] `make tests-reference-identity` passes on its twelve legs (`halos-only`, `sage16` and `sage26`; two layouts, two schemes). `hod` and `sham` configure no rate phase and their own tests pass.
- [ ] The Developer Guide's *Rate Callback Contract* and *Module Metadata Schema*, the User Guide's rate records, the Doxygen of the headers changed, the template `module_info.yaml`, the fixture READMEs and the affected `mimic-*` skills describe the field as it is.
- Inputs: the domain of today's rate laws: finite, non-negative coefficients.
- Behaviour that must not change: the integrator's arithmetic, the ledger's tolerances, and the expected values of existing rate tests (the new fixture transfer's rate is zero in the committed run files, and the battery and the new tests set it).

### Authorized Surface
- Files allowed to change:
  - `src/core/rate_assembly.c`
  - `src/core/rate_assembly.h`
  - `src/core/rate_integrator.h`
  - `src/core/module_interface.h`
  - `src/io/output/metadata_hdf5.c`
  - `scripts/module_modes.py`
  - `scripts/generate_module_registry.py`
  - `src/module_system/test_rate_stripping/`
  - `src/module_system/README.md`
  - `src/module_system/template/template_module_info.yaml`
  - `tests/framework/rate_fixture.py`
  - `tests/unit/rate_test_support.h`
  - `tests/unit/test_rate_transfer_tables.c`
  - `tests/unit/test_rate_dispatch.c`
  - `tests/unit/test_rate_tracers.c`
  - `tests/unit/test_rate_implicit.c`
  - `tests/unit/test_rate_mode_contract.c`
  - `tests/integration/test_rate_metadata.py`
  - `tests/integration/test_rate_phase.py`
  - `tests/integration/test_rate_provenance.py`
  - `tests/manual/run_rate_battery.py`
  - `tests/README.md`
  - `simulations/mini-millennium-horizontal/_tests/input/forest_blocks_rate.yaml`
  - `docs/DEVELOPER-GUIDE.md`
  - `docs/USER-GUIDE.md`
  - `.agents/skills/mimic-modules/SKILL.md`
  - `.agents/skills/mimic-run-and-operate/SKILL.md`
  - `CHANGELOG.md`
- Functions/classes/components allowed to change: the rate-transfer table, its validation and its assembly. The two `RATE_TRANSFER_TO_*` enumerators may be renamed neutrally and used for both ends. `rate_integrator.h` changes in comments only.
- Tests allowed or expected to change: the rate tests listed.

### Explicit Non-Goals
- No change to `rate_integrator.c`. If the work seems to need one, stop and report.
- No new fixture module and no new fixture property.
- No transfer between two satellites, or from the central to a satellite.
- No use of the mode by a model package.

### Risk Flags
- Risky surfaces touched: module metadata schema, generated code, HDF5 provenance, numerics
- Approval needed before implementation: no
- Independent audit required: yes
- Difficulty: hard
- Recommended Developer: claude claude-opus-5-6 high

### Validation Plan
- Tests to add/update: in the existing rate test files, each distinct configuration run once. A planted wrong donor row must make the closed-form test fail.
- Commands to run, one at a time: `make clean && make`; `make check-generated`; `make validate-modules`; `make tests-unit`; `make tests-integration`; `make tests-scientific`; `make tests-rate`; `make check-docs`; `make check-format`. After the commit: `make tests-reference-identity REFERENCE_COMMIT=<branch base>`. Once, on the slice's final commit, because `RunProperties` changes: `make clean && make`, `make tests-converter`, `make tests-bench`.
- Lint (differential, via the `lint` skill): required
- Manual checks: read the generated transfer table of the fixture module.

### Rollback Path
- Revert the slice's commit and run `make generate`. No model package depends on the field.

---

## Slice 2: The rate mode states and enforces its memory limit

### Intended Change
- A compile-time limit on the rate mode's scratch memory per task, 4 GiB. A group that would need more is refused with a message a user can act on.

### Acceptance Criteria
- [ ] Every reservation of the scratch is checked: one that would take it over the limit is a fatal error raised before memory is requested. That covers both reservations a group makes, its tables and then the integrator's share. The message gives the group's rows, the bytes needed, the limit, the snapshot and the central's `UniqueGalaxyID`.
- [ ] The scratch buffer's growth rule never takes its capacity over the limit while a group within the limit still fits.
- [ ] The rule that decides the capacity is a small function that takes the limit as an argument, and is unit-tested at, just below and just above it. One test drives the refusal through the assembly with a small limit, so nothing allocates gigabytes.
- [ ] The scratch a 10,000-row group requests (not the grown capacity, which can be half as much again) is measured for both schemes, with the purity check on and off. The figures are in the validation record.
- [ ] The Developer Guide states the limit, what counts towards it, the measured bytes per row of the fixture and why a group is refused and not split. The User Guide's troubleshooting names the message.
- Behaviour that must not change: every result, and the memory reported for runs with no rate phase.

### Authorized Surface
- Files allowed to change:
  - `src/core/rate_assembly.c`
  - `src/core/rate_assembly.h`
  - `src/core/module_registry.c`
  - `src/include/constants.h`
  - `tests/unit/test_rate_dispatch.c`
  - `docs/DEVELOPER-GUIDE.md`
  - `docs/USER-GUIDE.md`
  - `CHANGELOG.md`
- Functions/classes/components allowed to change: the scratch reservation; in `module_registry.c`, the scratch's initialiser only.
- Tests allowed or expected to change: `test_rate_dispatch.c`.

### Explicit Non-Goals
- No run-file key, no smaller data layout, no caching, no change to the integrator.
- No splitting of a group.

### Risk Flags
- Risky surfaces touched: memory management
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: claude claude-sonnet-5-6 high

### Validation Plan
- Tests to add/update: the capacity rule; the refusal's message.
- Commands to run, one at a time: `make clean && make`; `make tests-unit`; `make tests-integration`; `make tests-scientific`; `make tests-rate`; `make check-docs`; `make check-format`. After the commit: `make tests-reference-identity REFERENCE_COMMIT=<branch base>`.
- Lint (differential, via the `lint` skill): required
- Manual checks: none

### Rollback Path
- Revert the slice's commit.

---

## Slice 3: The benchmark matrix and `--help` work under `mpirun`

### Intended Change
- `mpirun ./mimic --help` prints the help once and exits 0. Today it exits after `MPI_Init` without `MPI_Finalize`, which `mpirun` reports as a failure.
- `scripts/benchmark_matrix.py` compares the galaxy counts of rows that differ only in their rank count, and is run through `mpirun` for the first time.

### Acceptance Criteria
- [ ] In an MPI build, `mpirun -np 2 ./mimic --help` and `-h` exit 0 and print the help text once.
- [ ] A serial build's `--help` prints what it prints today and exits 0.
- [ ] Rows of one matrix with the same model, simulation, output mode and file range must have the same `galaxies_written`. A row that differs from the successful row with the lowest rank count, whatever order they ran in, is not `ok`, its status says so, and the script exits 1.
- [ ] A failed row keeps its own status and is not compared, and a matrix with one rank count behaves as today.
- [ ] The count comparison is tested on made-up rows: equal, unequal, and one failed.
- [ ] A matrix of `halos-only` on `mini-millennium` and `mini-millennium-horizontal`, both output modes, `--ranks "1 2"`, completes with all eight rows `ok`. Its `summary.csv` is quoted in the validation record.
- [ ] Any fault that run shows in the script is fixed here, or reported if its fix is outside the surface.
- [ ] The Developer Guide's benchmarking section says what the comparison proves, and that with the L-Halo readers, which share out whole tree files, ranks beyond the number of files sit idle.
- Behaviour that must not change: the columns of `summary.csv` and `--dry-run`'s output.

### Authorized Surface
- Files allowed to change:
  - `src/core/main.c`
  - `scripts/benchmark_matrix.py`
  - `scripts/benchmark_mimic.sh`
  - `tests/integration/test_build_info.py`
  - `tests/integration/test_benchmark_matrix.py`
  - `tests/manual/test_distributed_identity.py`
  - `docs/DEVELOPER-GUIDE.md`
  - `CHANGELOG.md`
- Functions/classes/components allowed to change: the help branch of `parse_cli`; the matrix script's row checks.
- Tests allowed or expected to change: serial help in `test_build_info.py`; the MPI help in `test_distributed_identity.py`, which CI runs; `test_benchmark_matrix.py` (new, no Mimic run).

### Explicit Non-Goals
- No `--version` flag, no resume of an interrupted matrix, no refusal of a dirty tree (each row records it).
- No comparison between machines: that is the reader's of the two tables.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: easy
- Recommended Developer: claude claude-sonnet-5-6 medium

### Validation Plan
- Tests to add/update: as listed.
- Commands to run, one at a time: `make clean && make`; `make tests-unit`; `make tests-integration`; `make tests-scientific`; `make tests-distributed`; the eight-run matrix; `make check-docs`; `make check-format`. Rebuild the default binary afterwards.
- Lint (differential, via the `lint` skill): required
- Manual checks: `mpirun -np 2 ./mimic --help; echo $?`

### Rollback Path
- Revert the slice's commit.

---

## Slice 4: Three guide gaps and `sage26`'s memory under the horizontal driver

### Intended Change
- The guides say correctly which files are generated and from what, which checks run before a tree is read, and what `RunProperties` does and does not record.
- `models/sage26/README.md` gains the peak memory of the package under the horizontal driver.

### Acceptance Criteria
- [ ] The Developer Guide's code-generation table names `models/<MODEL>/parameter_units.yaml` among the property generator's inputs, and points at `PROPERTY_GENERATED_FILES` in `scripts/check_generated.py` for its outputs and does not list them.
- [ ] One short passage in the Developer Guide names each stage that can stop a build or a run before a tree is read (`make`, `make validate-modules`, `make check-generated`, start-up), says what each catches, and says that passing them all does not show that a run is right.
- [ ] The User Guide's `RunProperties` paragraph says which records are in every output file, that the run's settings (`SubSteps` among them) are in the master file only, and which run-file keys are not recorded at all.
- [ ] Every statement in the three passages is checked against the code, with `path:line` for each in the validation record.
- [ ] `sage26` is built and run on whole micro-Uchuu under the horizontal driver from its shipped run file, unchunked, with the default allocator, on an otherwise idle machine. The README quotes the peak from the run's own memory profile, with the machine, allocator, chunking and commit.
- [ ] The README paragraph says that chunking bounds the working set and points at the User Guide's section on it. It claims no saving for `sage26`, which is not measured.
- [ ] No changed text names a plan, a phase, a campaign or anything in `docs/dev/`.
- Behaviour that must not change: any code.

### Authorized Surface
- Files allowed to change:
  - `docs/DEVELOPER-GUIDE.md`
  - `docs/USER-GUIDE.md`
  - `models/sage26/README.md`
- Functions/classes/components allowed to change: none
- Tests allowed or expected to change: none

### Explicit Non-Goals
- No new per-file attributes in the output.
- No list of every generated file or every start-up refusal.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: easy
- Recommended Developer: claude claude-sonnet-5-6 high

### Validation Plan
- Tests to add/update: none
- Commands to run: `make MODEL=sage26 SIMULATION=micro-uchuu-horizontal`; `./mimic models/sage26/input/sage26_micro-uchuu-horizontal.yaml`; then `make clean && make` to restore the default build; `make check-docs`; `make check-format`.
- Lint (differential, via the `lint` skill): required
- Manual checks: read each passage as a user who has not seen the code.

### Rollback Path
- Revert the slice's commit.

---

## Slice 5: A `sage16` calibration spec over 1 to 200 substeps

### Intended Change
- A new spec, `sage16-substeps-calibration.yaml`: the signed `sage16` spec with `SubSteps` an input over 1 to 200 on a log scale, a larger design and a larger held-out set. The signed fits and check load against it unchanged.

### Acceptance Criteria
- [ ] `substeps` is exactly `range: [1, 200]`, `scale: log`, by test.
- [ ] The spec differs from `sage16-calibration.yaml` only in its comments, `substeps`, `sets` and `store`. A test compares everything else as loaded.
- [ ] `store` is null, so a user must name one.
- [ ] The sets are `pilot` (128 rows), `design` (2,560) and `validation` (512), each with its own seed.
- [ ] `sage16-fit-core.yaml`, `sage16-fit-driver.yaml` and `sage16-check-heldback.yaml` load against it and keep the identities they have against the signed spec, by test.
- [ ] All signed `sage16` files are byte-identical to the branch base.
- [ ] The comment on the held-out set states, before any run exists, the limit it will be judged by (0.075), and the chance that an emulator with a true false-exclusion fraction of 0.05, 0.08 and 0.10 meets it at 512 runs (0.99, 0.35, 0.03). It says that this is one clause of the verdict under the assumption of independent usable runs, that the verdict as a whole has no stated chance, and that each wave and each fit is one more judgement.
- [ ] The bench manual lists the spec, says how it is used with `region --substeps` and `trend`, and says that a wave takes its parameter region at one step count, so waves are proposed from regions at several.
- Behaviour that must not change: every stored identity.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/specs/sage16-substeps-calibration.yaml`
  - `bench/mimic-bench/tests/test_calibration_spec.py`
  - `bench/mimic-bench/tests/test_fit_definition.py`
  - `bench/mimic-bench/README.md`
  - `.agents/skills/mimic-calibration/SKILL.md`
  - `CHANGELOG.md`
- Functions/classes/components allowed to change: none in `mimic_bench/`
- Tests allowed or expected to change: the two test files, including the count of shipped specs.

### Explicit Non-Goals
- No new fit, check or bench code.
- No calibration and no Mimic run.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: easy
- Recommended Developer: claude claude-sonnet-5-6 high

### Validation Plan
- Tests to add/update: as in the criteria.
- Commands to run: the two test modules; `make tests-bench` with `./mimic` built for `sage16` on `mini-millennium`; `make check-docs`; `make check-format`.
- Lint (differential, via the `lint` skill): required
- Manual checks: none

### Rollback Path
- Revert the slice's commit.

---

## Slice 6: A fixed-step `sage26` template and its Millennium spec

### Intended Change
- A template for `sage26` on Millennium that differs from the shipped run file only in using the fixed time-step scheme.
- A real calibration spec for `sage26` on Millennium files 0 to 7 over the same substep range, with the statistics of the `sage16` spec.

### Acceptance Criteria
- [ ] The template states `TimestepScheme: fixed` and `SubSteps: 10` and no dynamic clamp. A test shows that every other key equals the shipped `sage26_millennium.yaml`.
- [ ] It lives in `bench/mimic-bench/specs/templates/`, not in the package's `input/`, whose consistency test covers every run file there.
- [ ] The spec takes its parameters from `models/sage26/parameter_ranges.yaml` with no overrides (15 searched, 6 held there) and names the other 17 template parameters as switches.
- [ ] Its statistics, observations, box, substep range and set sizes equal Slice 5's spec, by test, and its held-out set carries the same comment on the limit and its chances.
- [ ] Loading it lists `TimestepScheme: fixed` among the held keys.
- [ ] `store` is null.
- [ ] One row runs through the bench on mini-Millennium at each of `SubSteps` 1 and 200, and reduces without error. The two scratch specs (`fixed: 1` and `fixed: 200`) and their mini-Millennium template are written after the `sage26` build, quoted in the validation record, and live under the git-ignored `build/`, since a template must lie inside the repository.
- [ ] `sage26-calibration.yaml` and `sage26-fit-core.yaml` are unchanged, and the manual says which spec is the package check and which is for calibration.
- Behaviour that must not change: every stored identity.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/specs/templates/sage26_millennium-fixed.yaml`
  - `bench/mimic-bench/specs/sage26-millennium-calibration.yaml`
  - `bench/mimic-bench/tests/test_calibration_spec.py`
  - `bench/mimic-bench/tests/test_second_packages.py`
  - `bench/mimic-bench/README.md`
  - `.agents/skills/mimic-calibration/SKILL.md`
  - `CHANGELOG.md`
- Functions/classes/components allowed to change: none in `mimic_bench/`
- Tests allowed or expected to change: the two test files.

### Explicit Non-Goals
- No fit or check yet: their floors are not measured.
- No change to `models/sage26/`.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: claude claude-sonnet-5-6 high

### Validation Plan
- Tests to add/update: as in the criteria.
- Commands to run: the two test modules; `make tests-bench`; the two-row run, with `sage26` built for `mini-millennium` and the default build restored afterwards; `make check-docs`; `make check-format`.
- Lint (differential, via the `lint` skill): required
- Manual checks: none

### Rollback Path
- Revert the slice's commit.

---

## Slice 7: Measure what the `sage26` and range definitions need

### Intended Change
- A committed report with the measurements Slice 8 writes into definitions: `sage26`'s partial-box offset, which parameters each model's fit identifies over the substep range, and what runs cost along it.

### Acceptance Criteria
- [ ] **Partial-box offset.** `sage26` at 10 fixed substeps runs at six points (the shipped one, and the five rows of a `box-pilot` set) on files 0 to 7 and on the whole box, from two scratch specs that differ only in their box and store. The offset of each statistic is computed by the method that gave `sage16`'s, from copies of `box_offset.py` and `propose_shipped.py` in the phase G dossier (`nodes/N7b/`).
- [ ] The report gives each script's original SHA-256 and the copy's, and every changed line with its reason.
- [ ] Before it is used on `sage26`, the copy of `box_offset.py` reproduces the signed `sage16` offsets from the dossier's stored values, or the report says why that cannot be done and shows it on a planted offset.
- [ ] The report gives, for each statistic, the offset, the number of galaxies behind it, and whether one point or one bin dominates it.
- [ ] The survey-scatter and cosmology terms are carried over from the signed `sage16` files, with one line on why they do not depend on the model.
- [ ] **Pilots.** The `pilot` sets of both range specs run and reduce. The report gives, per model, the fraction that failed and why.
- [ ] **Run times.** The shipped parameters of each model run alone at exactly 1, 10 and 200 substeps on files 0 to 7, with a time limit of 10,800 s so that a slow run finishes. The pilots' limit is set from these times. The report gives the three times, says whether 200 fits the bench's default limit of 900 s, and prices the full design from these and the pilot's times.
- [ ] **Identified parameters.** For each model, the mean total Sobol index (the `total` field) of each searched parameter over the columns `sage16-fit-core.yaml` masks, with empty bins floored as for the signed rule (`--floor-empty`), at 1 and at 200 substeps. Unsupported columns are named and left out of both means.
- [ ] `identifiable` is then the two parameters with the largest **smaller** of their two means, ties broken by the order of the parameter file. The report calls this a ranking of the pilot emulator, not a proof that a calibration identifies them.
- [ ] Every figure in the report names the file it was read from and that file's SHA-256.
- [ ] A free-space check precedes each launch, and raw output is removed only by the bench's own `keep` rule.
- [ ] Nothing is written to any campaign's directory or store.
- Inputs: about 270 runs on files 0 to 7 and six whole-box runs of about two hours each, three at once at most. Expect most of a day. Whole-box runs need a time limit of 10,800 s; the bench's default would kill them. Launch in this order: the six timing runs, the pilots, the offset. If the projection after the timing runs passes 36 hours, stop and ask.
- Behaviour that must not change: any tracked file but the report.

### Authorized Surface
- Files allowed to change:
  - `docs/dev/BENCH-DEFINITION-MEASUREMENTS.md`
- Functions/classes/components allowed to change: none
- Tests allowed or expected to change: none

### Explicit Non-Goals
- No calibration, no emulator beyond the pilot's, no floor chosen here.
- No better estimator than `sage16`'s, so that the two models' floors are alike. Its known weaknesses are stated: one bin sets most of the z = 0 survey scatter, and offsets at z > 2 rest on few galaxies.
- No committed copy of the script: it stays with the receipts.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Independent audit required: yes
- Difficulty: moderate
- Recommended Developer: claude claude-opus-5-6 high

### Validation Plan
- Tests to add/update: none
- Commands to run: the bench's `run`, `emulate` and `sensitivity`, launched detached with their exit codes recorded. The stores for files 0 to 7, the scripts and the logs go under `/Volumes/Internal/results/phase1-measurements/` (an SSD), and the whole-box store, whose raw output is about 50 GB a run, under `/Volumes/LaCie Big/phase1-measurements/`. Rebuild the default `./mimic` at the end.
- Lint (differential, via the `lint` skill): required
- Manual checks: recompute two offsets by hand from the stored files.

### Rollback Path
- Revert the report. The receipts stay where they are.

---

## Slice 8: The definitions those measurements complete

### Intended Change
- For `sage26` on Millennium: a core fit against Baldry et al. (2008), the same fit against Driver et al. (2022), a held-back check and a planted-control rule, with `sage26`'s own floors.
- For `sage16` over the substep range: a planted-control rule.

### Acceptance Criteria
- [ ] Each `sage26` `sigma_disc` is the root of the sum of the squares of the terms its comment lists, each term with its value and source in words, by test.
- [ ] As loaded, the `sage26` fits and check equal the `sage16` ones in everything but their names and `sigma_disc` values, by test, so the two models are judged alike.
- [ ] Each plant rule sets one planted point at 1 substep and one at 200 (`points.numerics`), and takes `identifiable` from Slice 7.
- [ ] Each plant rule equals the signed `sage16-plant-rule.yaml` in its domain, distances, and width, score, residual and inert-coordinate bounds, by test. Only the points' count and substeps, `identifiable` and `containment_level: 0.9974` differ.
- [ ] The comment on that level says that every searched parameter must pass, at both points; that with perfectly calibrated placements, independent across parameters and points, all twelve of `sage16`'s would pass 0.90 at both points about 8% of the time and 0.9974 about 94% (92% for `sage26`'s fifteen); that this covers placement only and is not the pass rate of a real calibration; and that the level is fixed before any planted run.
- [ ] `plant points` accepts both rules and writes points inside the declared domain.
- [ ] The `sage26` fits and check judge one of Slice 7's stored runs without error, the fits through the bench's `score()` and the check through its `check()`. No planted control is run here: that is a calibration, and belongs to the campaign.
- [ ] The manual and `REFERENCE.md` list the new files. The `mimic-calibration` skill says which floors belong to which model.
- [ ] Comments in the files state values and methods, and name no plan, slice or campaign.
- [ ] The run's final report lists the SHA-256 of every new definition for the owner to sign.
- Behaviour that must not change: every signed file and every stored identity.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/specs/sage16-substeps-plant-rule.yaml`
  - `bench/mimic-bench/specs/sage26-millennium-fit-core.yaml`
  - `bench/mimic-bench/specs/sage26-millennium-fit-driver.yaml`
  - `bench/mimic-bench/specs/sage26-millennium-check-heldback.yaml`
  - `bench/mimic-bench/specs/sage26-millennium-plant-rule.yaml`
  - `bench/mimic-bench/tests/test_fit_definition.py`
  - `bench/mimic-bench/tests/test_plant.py`
  - `bench/mimic-bench/tests/test_second_packages.py`
  - `bench/mimic-bench/README.md`
  - `bench/mimic-bench/REFERENCE.md`
  - `.agents/skills/mimic-calibration/SKILL.md`
  - `CHANGELOG.md`
- Functions/classes/components allowed to change: none in `mimic_bench/`
- Tests allowed or expected to change: the three test files.

### Explicit Non-Goals
- No calibration and no benchmark set in `bench/calibrations/`.
- No change to the bench's code. A gap found is reported.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Independent audit required: yes
- Difficulty: moderate
- Recommended Developer: claude claude-opus-5-6 high

### Validation Plan
- Tests to add/update: as in the criteria.
- Commands to run: the three test modules; `make clean && make`, then `make tests-bench`; the scoring check; `make check-docs`; `make check-format`.
- Lint (differential, via the `lint` skill): required
- Manual checks: compare each floor with Slice 7's report.

### Rollback Path
- Revert the slice's commit. Until the owner signs them, the definitions bind nothing.

---

## The Trial, After the Run

A throwaway test of the rate mode on real physics, to find gaps in the core while they are cheap to fix. One session runs it, not the Project Manager, because nothing it writes is kept.

- **Where:** a local branch `trial/rate-sage16` in its own worktree, cut after Slices 1 and 2 are accepted. It is never pushed or merged, and it is removed (branch and worktree, with the owner's word) before the Result 3 dossier is written, because that campaign must derive its laws without seeing these.
- **What:** `sage16` edited in place on mini-Millennium. Cooling, star formation with its recycling and yield, and supernova feedback become rate laws. The reservoirs they touch become `double`. Every other discrete module that changes a total declares it. The split modules stay, so one binary runs both pipelines. Radio-mode heating is switched off in both, because its re-derivation is the campaign's work.
- **Record,** in `docs/dev/RATE-MODE-TRIAL.md` in the main checkout, not on the trial branch, and without the laws:
  - wall time and peak memory of five runs: `sage16` as shipped, for scale; then, all with radio-mode heating off, the split pipeline as shipped, the split pipeline in `double`, and the rate pipeline under each scheme;
  - steps, evaluations and the purity check from `RunProperties`;
  - whether module order changes the result;
  - every failure, classed as the core's, the law's or the package's, with what reproduces it.
- **Not a gap in the core:** a float cast or a negative residue in a discrete module; a yield that overtakes its parent; an ejection law that diverges as the central's hot gas runs out; step rejections at the cooling radius; `sage16`'s baseline tests failing on the branch.
- **Stop** at three working sessions, or at the first core gap that blocks the rest. Report what is known.
- **Then:** each gap in the core becomes a slice added to this plan, reviewed and approved before it is built. If there are none, the trial is complete.

---

## After Phase 1

The main session updates the pathway and the backlog, and archives this plan. The owner signs Slice 8's definitions.

## Next Chat Prompts

### Mode B (recommended)

```md
Plan file: docs/dev/MIMIC-PHASE-1-PLAN.md
Repo: /Users/dcroton/Local/git-repos/mimic
Developer: per plan (each slice's Recommended Developer line)
Drift auditor: codex gpt-6.3-astra high
Code reviewers: codex gpt-6.3-astra high; claude claude-fable-5-2 high
Run tag: mimic-phase-1
Use the project-manager skill. You are the PM: the accountable supervisor of this run. You never write slice code.

For this plan:
- Read `AGENTS.md`, `docs/VISION.md` and `docs/STYLE-GUIDE.md` first. The `mimic-change-control` skill owns the gates each kind of change must pass.
- The plan's *Where the work happens* lists what must be true before the first slice, and the order some gates need.
- Slice 7 runs Mimic for most of a day and needs the machine to itself. Tell me before it starts.
- The trial after the slices is not part of this run.

Handoff: HANDOFF.md in the repo root, git-ignored (add it to .git/info/exclude if it is not; a campaign child's is already excluded), is the sole entry point for a restart and for my post-run review. Create it after init and update it after every slice decision and before any stop with: run identity (never the token), seats, branch, commit authorisation, review protocol, slice log, plan decisions, residuals and follow-ups, and PM lessons.

Starting the run: `init` takes full model ids, efforts where the harness supports them, the run tag, and your own model and effort as `--pm-model`; set `PM_TMUX_SOCKET` exactly as the `export PM_TMUX_SOCKET=…` line init prints, for every later command of the run.

Human present:
- If HANDOFF.md names an unfinished run of this plan, read it fully and resume that run (I will supply the token). Otherwise prepare, then confirm with me once:
  - Read the whole plan, run check-plan with repo context, and check that the repo still matches what the plan assumes. Init freezes the plan, so raise any drift or warning now.
  - Require a clean worktree with the plan committed. The branch is `phase1/capabilities`, which init creates from `main`.
  - Confirm: plan read, check-plan result, seats, branch, first slice, any approval-flagged slices (each stops the run until I approve it), my standing authorisation for Developers to commit each slice, and, when the Developer's harness asks for directory trust per worktree, my permission to add the repo's trust entry yourself (project-manager's references/sandbox.md *Troubleshooting*).
- After my go-ahead, run init. Give me the run id and token, then begin.

Per slice, in plan order:
1. start-slice with the Developer seat's model and effort. Wait with one long background `observe --wait`; never poll.
2. Run finalize, then your own checks: pane, diff, validation output, full test suite, lint, differential code-health if the structure changed, and a style-guide audit (the project's guide, otherwise the baseline). Treat newly introduced, in-contract style deviations as cleanup to steer.
3. Review as project-manager's *Risk* section sets: on a standard slice your own checks in step 2 are the review, and commissioning more is your recorded review-depth discretion; an elevated slice (`Independent audit required: yes` or a risky surface) commissions the drift audit first, which you read and rate, then the code reviewers, who share one `--adjudicated-file`. Let reviews run to completion without watching them.
4. Rate every commissioned report (with its confirmed-defect count), order the code panel when there is one, and score the Developer (criteria met, confirmed defects).
5. Decide: accept, steer or stop. Steer only once every review is in, with all findings batched into one correction. Each follow-up round re-runs what the change needs: on an elevated slice, both reviews fresh at the new head, focused on the change since the last round through an adjudication line.
6. Update `pm notes` for the next Developer, and HANDOFF.md for me.

Plan defects: where the plan's goals make one resolution natural and its impact stays within the slice or touches only a few slices, decide it yourself and record it as a delegated plan decision. Never edit the plan, widen the surface except by grant, or relax a floor fact. Stop for anything serious, contested or cross-cutting, and whenever the floor or a plan gate needs a human.

Finish: run `status --report`, confirm the ledger was written, run `ledger render`, and read `run-report.md` end to end. Record the run's actual status in HANDOFF.md. Report:
- total run time, quoted from the report with its endpoints
- commits (unpushed)
- what was accepted, and on what evidence
- what stopped, and why
- plan defects, with the decisions you took and the amendments you recommend
- residual risks and follow-ups, with a convergence read
- the leaderboard path
```

### Mode A

```md
Plan file: docs/dev/MIMIC-PHASE-1-PLAN.md
Scope: Slice 1
Supervision: checkpointed — I am present: ask me before coding an approval-flagged slice and before each commit
Reviewers: drift auditor codex gpt-6.3-astra high; code reviewers codex gpt-6.3-astra high; claude claude-fable-5-2 high

Read the full plan file first. If a slice or batch receipt in scope is incomplete or the plan state is unclear, stop and tell me before coding.

Work on the branch `phase1/capabilities`; create it from `main` if it does not exist.

For this plan:
- Read `AGENTS.md`, `docs/VISION.md` and `docs/STYLE-GUIDE.md` first. The `mimic-change-control` skill owns the gates each kind of change must pass.
- The plan's *Where the work happens* lists what must be true before the first slice, and the order some gates need.
- Slice 7 runs Mimic for most of a day and needs the machine to itself. Tell me before it starts.
- The trial after the slices is not part of this run.

Use orchestrator as the controlling skill. Act as the Developer: keep implementation, validation, Git operations, and commits local. Use a read-only Reviewer (the reviewers above, when given) only for investigation, evidence gathering, the hostile drift-audit skill, and an independent code-review skill pass. If no Reviewer is configured or available, perform Developer self-audit on a default slice and record that provenance explicitly; for a slice whose Risk Flags say `Independent audit required: yes`, stop and report instead of self-auditing.

For each slice or batch in scope, in plan order:
1. Restate the frozen contract (authorized surface + non-goals) from the plan.
2. If any included slice's Risk Flags mark approval-needed, stop before coding: checkpointed, get my approval; autonomous, end the run and report — never self-approve a slice the plan gated for a human.
3. apply the scoped-implementation skill against the selected contract.
4. apply the drift-audit skill using a read-only Reviewer when available; otherwise perform Developer self-audit. Report the authorization gate result and who performed it before any quality review.
5. If the gate fails, fix the drift inside the contract and re-audit; if it cannot be fixed inside the contract, stop and report.
6. On a passing gate: for a broad or structural change, first run the code-health skill differentially against the slice's starting commit and supply its report as review evidence. Then apply the code-review skill using the code reviewers when available, in parallel if there are several; otherwise perform Developer self-audit through the code-review skill. Record who performed it.
7. Collect every finding from the current audit or review round before fixing (checkpointed, surface them to me first), record them in the slice summary, fix them as one batch, then re-run the relevant gate. If consecutive reviews return only minor findings and have clearly converged, record residuals in the slice summary and proceed.
8. Commit with the commit skill: checkpointed, ask me first; autonomous, commit a slice that has passed validation, the drift-audit gate and the code-review gate — and only such a slice.

Stop early on: a blocker, an unapproved scope change, a gate or validation failure unfixable inside the contract, or context pressure. When the scope is done, or on any stop with slices remaining, use the handoff skill to record state, audit provenance (Reviewer tool/label or Developer self-audit and fallback context), and the next slice or batch to resume from. Do not continue past the scope.

When the scope was all remaining slices and the plan is complete, use the report skill instead to write a final report covering slices committed, gate results and audit provenance per slice, validation, and every residual or post-plan consideration left for me to assess. Do not lose a non-blocking observation merely because it did not belong in the frozen plan.

Confirm before starting: plan file read, scope, supervision, branch, and the first slice. Then begin.
```
