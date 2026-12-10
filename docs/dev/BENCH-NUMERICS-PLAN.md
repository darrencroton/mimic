# Bench Numerics Plan: Time-Step Studies and Fork Comparisons

**Purpose:** The implementation plan for the bench work the Mimic paper's Result 3 needs before its campaign: what a calibration of the same model at many time steps, and a calibration of a rate-equation fork beside its parent, need from `bench/mimic-bench/` that it does not yet do. Five slices, each independently gateable, run under a Project Manager.
**Status:** Ready to run (2026-12-10). Written by the main session after a readiness review of the three paper results, and reviewed by an independent external panel over four rounds (see *Review* at the end). Not yet frozen by a Project Manager; nothing here has been run.

---

## Context and Preconditions

**Why this work.** Result 3 measures how far a model's calibrated parameters must move to keep the same fit to observations when its numerics change: (b) the time step from 1 to 200 substeps, (a) a rate-equation fork (`sage16rate`, later `sage26rate`), (c) both. The bench already does most of it:
- a spec can vary `SubSteps` as an emulator input (`substeps: {range: [low, high], scale: log}`) or hold it per calibration (`substeps: {fixed: N}`);
- `region`, `sensitivity` and `benchmark` condition on one value with `--substeps N`;
- `predict --confirm K` tests a region's predictions against real runs at its `SubSteps`;
- `compare` sets two calibrations side by side.

Four gaps remain. Each is general to any study of a model's numerics or any comparison of a model with a revision of itself, so each belongs in the bench by its own boundary rule (`bench/mimic-bench/VISION.md`, *The boundary*):

1. **Validation is judged over the whole held-out set** (`validation.py`, `judge`). With `SubSteps` an emulator input over two decades, the emulator can understate its error at one end of the range while the whole-set coverage passes, and a region conditioned there then rests on an uncertainty nobody checked.
2. **The template's numerics settings are held silently.** `build_calibration_run_file` (`runfile.py`) copies the template verbatim apart from the keys it sets, so `TimestepScheme`, `MinDynamicSubsteps`, `MaxDynamicSubsteps` and any `modules.rate_integration` setting reach every run. But `CalibrationSpec.held_fixed` lists only `SubSteps` and `modules.parameters` keys, against the spec loader's and the manual's "Nothing is held silently". This matters here: `sage26`'s templates run the dynamic scheme clamped to 10 to 30 substeps, so a `SubSteps` axis of 1 to 200 on them moves the step count only inside that clamp, and nothing in the run log or the report says so.
3. **`compare` pairs parameters by name alone** (`compare.py`, `compare_parameters`). A fork re-derives laws, so a parameter may keep its name with a changed meaning, which `compare` would compare silently, or change its name for the same quantity, which it cannot compare at all.
4. **Nothing reads several calibrations along the `SubSteps` axis** and checks that they differ only in it. Today a convergence study is a pairwise `compare` per step count plus a campaign script that must itself check that the calibrations are otherwise alike.

**What is deliberately not here.**
- **A general numerics key in place of `SubSteps`** (the calibration review's WF8; the backlog's "a general numerics key beside SubSteps"). One template per numerics setting already works with no code: the template's bytes are in every run key through `run_file_sha256`, and Mimic's completion marker verifies them. Slice 2 makes such settings visible; varying them per row stays deferred until a campaign needs it. A convergence axis other than `SubSteps` (a fork's integration tolerance, say) is studied with `compare`.
- **`SubSteps` written into every per-file output** (the backlog's *What `RunProperties` does not record*). The bench records `SubSteps` in every run key and in each region's settings, so Result 3 does not need it, and the change touches the identity gates' shared comparison. It stays in the backlog.
- **A figure.** The paper's figures are drawn by the paper's own scripts from stored outputs, through the readers the manual lists under *Stored files a script may read*.
- **Any fork, template variant, spec or fit definition for Result 3 itself.** Those are the campaign's. The fit definitions and discrepancy floors follow phase G of `docs/dev/CALIBRATION-CAMPAIGN-REVIEW.md`, which is the owner's work.
- **Any change to Mimic's core, to a model package, or to the campaign store.**

**Where the work happens.** All slices run on one feature branch cut from `main` at or after the commit that carries this plan (the PM proposes its name; `bench/numerics` is suggested). The PM never pushes. The main session pushes the branch and opens the pull request so CI runs the bench suite on Linux, and the branch lands on `main` only after that CI is green.

**Preconditions the PM checks before `init`** (a failure of any one stops the run for the owner):

1. The branch is cut from `main` with a clean worktree and this plan committed.
2. `./mimic` is built for `sage16` on `mini-millennium` (`make MODEL=sage16 SIMULATION=mini-millennium`), the mini-Millennium trees are present and `mimic_venv/` exists, so the bench suite's three with-Mimic test classes run. The PM runs `make tests-bench` once at the branch head before Slice 1 (delegated to a subagent) and records the pass count and that no with-Mimic class skipped.
3. The campaign store at `/Volumes/Scratch/calibration-campaign/workspace/store/` is the owner's and is never written by any slice. A slice may read it only where its Validation Plan says so; it is never locked or written.

**Facts the slices share** (verified by the planner at `26d7d4ff`, and by the review panel; each slice states the ones it relies on; line numbers are hints, the named symbols are the locators).

- **Identities.** Three identities name what the bench stores. Their code mappings are frozen in `mimic_bench/code_versions.py` (`CODE_TABLE`, `CODE_VERSIONS`).
  - `fit_definition.py` and `training.py` are listed there; `validation.py`, `compare.py`, `calibration_spec.py`, `runfile.py` and `cli.py` are not.
  - An edit to a listed file fails `tests/test_code_versions.py` until its fingerprint is re-recorded (`FINGERPRINTS`).
  - A version is bumped only when the edit changes an identity document or a stored value for the same inputs (the bump rule in the module docstring).
  - A fit definition's optional `validation` key enters the fit identity through `ValidationBlock.as_json` only when it is declared.
- **Validation.** `validate_command` → `validate_emulator` (`validation.py`) drops repeated run keys (`_first_row_of_each_run`), computes `compute_measures(...)` over (runs, columns) arrays, and judges them with `judge(measures, block, groups, runs)`.
  - Its clauses are dicts with `clause`, `group`, `column`, `value`, `threshold`, `passed` and the pair count; `Verdict.text` prints the failed ones.
  - Floors: `MIN_GROUP_PAIRS = 200`, `MIN_COLUMN_PAIRS = 30`.
  - The record is `<store>/emulators/<id>/validation/<fit identity>/<set>.json`, `FORMAT_VERSION = 3`.
  - `emulator_gate` reads only each record's verdict `status`, `marginal` and format. It is called by `region`, `benchmark` and `rescore`; `plant` reaches it through `region`.
- **The `SubSteps` input.** With a `SubSteps` range, the emulator input `u_SubSteps` is the log unit coordinate of the integer actually run (`training.py`, `input_names`; `design.py`, `_substeps_cells`).
  - Mapping version 2 gives each integer a full cell, so the lowest integers own wide stretches of the axis: over `[1, 200]`, `SubSteps` 1 owns about 18% of it, and 200 gets about 0.2 of a draw in a 256-row set.
  - Two specs whose design sets share names and differ in their rows cannot share one store (`store_designs.py`).
- **`held_fixed`.** `CalibrationSpec.held_fixed` (`HeldValue(key, value, reason)`) is built in `calibration_spec._parse` and described in the module docstring.
  - It is printed by `run` (`store.report_held_fixed`) and by `report` (*Held at the template's value*).
  - `sensitivity.resolve_substeps` and `searches` read it only for the `SubSteps` key.
  - It enters no identity, run key or stored document; `rescore`'s `held` is built from the template's parameters. `runfile.py` never reads it.
- **Mimic's numerics keys.** Top-level `TimestepScheme` (`fixed`, the default, or `dynamic`), `MinDynamicSubsteps` and `MaxDynamicSubsteps` (`src/core/read_parameter_file.c`); and `modules.rate_integration.{scheme, relative_tolerance, absolute_tolerance, max_steps_per_segment, max_rejections_per_step, check_purity}`, which Mimic refuses without a rate phase.
  - Under `dynamic`, `SubSteps` is a resolution per dynamical time, and the count per interval is `clamp(ceil(dT · SubSteps / t_dyn), Min, Max)` (`src/core/timestep.c`). Under `fixed` it is the count.
  - No `sage16` template states any of these keys. The `sage26` templates state `TimestepScheme: dynamic` with Min 10 and Max 30.
- **`compare`.** It reads each side with `report_inputs.load_inputs`, whose own refusals (a region with no posterior, an `--out` that exists or lies in a store) raise `ReportError`, which `compare` lets stand.
  - Whether the two sides search the same parameters is computed in three places today: `compare_parameters`, `compare_regions` and `check_comparable`, and the last runs before the first.
  - `compare_benchmarks` intersects constrained names.
  - Posterior intervals come from each side's full-chain summary (`posterior.json`). Medians and the Wasserstein-1 distance come from the stored draws (`posterior-draws.npz`, thinned). Both are in unit coordinates, which is why a compared pair must share scale and range.
  - `compare.json` is `FORMAT_VERSION = 2`; nothing in the bench reads it.
  - Strict YAML in the bench is `yaml_loading.CoreSchemaLoader` (YAML 1.2 core scalars; a repeated or non-scalar key is refused with its key and line).
  - `tests/test_compare.py`'s `TestSecondSpec` compares a side of model `sage16` with one of model `sage16b`, by name, with no correspondence.
- **Regions.** A region records its `SubSteps` in `region.json` under `settings.substeps`, whether it was conditioned (a range spec) or held. The region reader checks only that value's type. A region whose non-implausible set is empty samples its posterior over the whole box.
- **Tests that pin the surface.**
  - `tests/test_cli.py` pins the command list (`COMMANDS`, whose docstrings say "thirteen") and checks that each usage block in the README names exactly its parser's options.
  - `tests/test_package.py` checks that nothing under `mimic_bench/` names a model, parameter, property or paper. Its campaign-label pattern refuses `[Ss]lice [0-9]` in the package and the manual.
  - `REFERENCE.md` lists each command's refusals under *Refusals by command*.

### Plan decisions

These are the points where the work leaves room for judgement. Each is written into its slice as the contract; changing one means editing that slice before the run.

- **A. `SubSteps` bins, opt-in, judging coverage only (Slice 1).**
  - **The key.** A fit definition declares `validation.substeps_bins: K` to have its validation also judged in K bins of equal width in `u_SubSteps`.
  - **What a bin judges.** Each bin judges, per fitted group, a floor (at least `MIN_GROUP_PAIRS` pairs from at least `MIN_COLUMN_PAIRS` distinct runs, so one run's many columns cannot carry a bin, and the coverage interval, which needs two runs, exists) and the group's coverage, with the whole set's threshold and marginal rule.
  - **What it does not judge.** Per-column sharpness is not judged per bin. With about a quarter of the pairs, a sharpness clause at the whole-set threshold would fail an exact emulator about half the time with about 34 masked columns in all (the panel's estimate), and the only remedy would be to loosen the whole-set clause too. Coverage is what an understated error at one end of the axis breaks.
  - **What a bin verdict means.** It covers its pooled bin, not one exact step count. The manual says so and points to `predict --confirm K` at the step count a claim is made at.
  - **Specs without a range.** On a spec without a `SubSteps` range the key is not applied, and the record and printout say so. One fit definition can then serve a range spec and the fixed-`SubSteps` specs that cross-check it.
  - **Unpassable K.** A K that leaves a bin no integer of the range can occupy is refused when the fit loads against a range spec.
  - **Without the key** nothing changes.
  - Considered and not chosen:
    - a report-only breakdown, which would leave the gate blind at the ends of the range;
    - per-bin sharpness with its own thresholds, which adds three keys for a measure too noisy per bin to carry a verdict;
    - gating only the bin that holds a region's `SubSteps`, which needs the gate to know the region's value and changes `region`, `benchmark` and `rescore`.
- **B. Template numerics are declared, not varied (Slice 2).** The fix is the listing. The manual says how to study the time step: one template per numerics setting, with `TimestepScheme: fixed` when the axis is meant as a substep count. No spec key sets these values, since one would duplicate the template as their source.
- **C. Name identity is trusted only within one model (Slice 3).**
  - **Different models.** When the two sides' specs name different models, `compare` pairs only the parameters a correspondence file declares, each with its reason. This changes today's default for two models (by name), and `TestSecondSpec` is rewritten for it.
  - **One model.** Names pair with themselves as today, and a correspondence may still rename a pair.
  - **When a pair is compared.** Only when its two parameters share scale and range, as today.
  - **The same coordinates on both sides.** Projected shapes, paired volume and best-point distance require every searched parameter of each side to sit in a compared pair at the same position.
  - Considered and not chosen:
    - detecting a change of meaning from the parameter-ranges descriptions, which no rule could do reliably;
    - transforms between paired parameters, which belong to the campaign that knows the physics.
- **D. `trend` is a guarded table, not a figure (Slice 4).**
  - **What it reads.** The posteriors of calibrations of one model, simulation, box and fit, whose specs name run-file templates of the same bytes now, so that as far as the current files show they differ only in `SubSteps`. A region does not record the template bytes it was made under, so an edit to a template between two regions is not detected; the manual says so, and a campaign that edits a template keeps the regions made before the edit apart.
  - **What it reports.** Per step count, each parameter's intervals, and its shift from a declared reference step count with the noise reference `compare` uses, reusing `compare`'s measures. It flags what would make an entry's shift hard to read: an empty region, other usable columns, and (as provenance) whether the entries share one emulator.
  - **What it does not do.** It judges nothing, reads no benchmark (a difference between two benchmark points is not a measurement) and draws no figure.
  - **Why it is the bench's and not a campaign script.** Its guards, that as far as the current files show the entries differ only in `SubSteps` (with regions made before a template edit kept apart by the campaign), are what a script would most easily get wrong, and every numerics study needs them: the time step for each published model and each fork.
  - Considered and not chosen: leaving it all to `compare` plus a campaign script (the panel's alternative), and the figure, which the paper draws itself.
- **E. Docs travel with their code.** Each slice updates the README and REFERENCE text for what it changes, including REFERENCE's *Refusals by command*; the CLI test needs the usage blocks in the same commit. Each slice also adds its own line under *Unreleased* in `CHANGELOG.md`. Slice 5 brings the skills and `AGENTS.md` to the finished state.

## Implementation Profiles

- Recommended for Mode B: run the slices in plan order, each in a fresh Developer session with the seat in its `Recommended Developer` line. Slices 1 and 3 are where a wrong reading is costly: one changes what the emulator gate passes, the other what `compare` calls comparable.
- Slices 1 to 4 are independent of one another in code and can be reviewed alone. Slice 5 reads the finished state of all four.

---

## Slice 1: Validation judged in SubSteps bins

### Intended Change
- **Context the Developer needs.**
  - A fit definition's optional `validation` key enters the fit identity through `ValidationBlock.as_json` only when declared.
  - `fit_definition.py` is identity-hashed: its row in `tests/test_code_versions.py`'s `FINGERPRINTS` must be re-recorded, with no `CODE_VERSIONS` bump, because no existing identity document changes.
  - The validation record is `FORMAT_VERSION = 3`, and `emulator_gate` reads only its verdict's `status`, `marginal` and format.
  - With a `SubSteps` range, the emulator input `u_SubSteps` is the log unit coordinate of the integer run, each integer owning a full cell of the log axis (`design.py`, `_substeps_cells`).
  - `tests/test_package.py` refuses the text `slice` or `Slice` followed by a digit in the package and the manual. This slice's word is "bin".
- **The key.** In `bench/mimic-bench/mimic_bench/fit_definition.py`, the `validation` block accepts one more optional key, `substeps_bins`.
  - It is an integer of at least 2. Anything else is refused with `FitDefinitionError` naming `validation.substeps_bins`.
  - When the spec given to `load_fit_definition` has a `substeps` range, a K is also refused, naming the key, if any of its bins can hold no integer of the range under the current design mapping. Over `[1, 200]`, K = 16 leaves `u` in `[0.0625, 0.125)` empty.
  - When the spec has no range, the key is accepted and later not applied.
  - `ValidationBlock` gains `substeps_bins: int | None = None`, and `as_json` writes it only when declared.
- **The bins.** In `bench/mimic-bench/mimic_bench/validation.py`, when the block declares `substeps_bins: K` and the emulator has a `u_SubSteps` input, `validate_emulator` also partitions the held-out runs (after `_first_row_of_each_run`) into K bins of equal width in `u_SubSteps` over `[0, 1]`. Bin k holds `k/K <= u < (k+1)/K`; the last also holds `u = 1`.
- **The clauses.** It computes `compute_measures` on each bin's rows. For each bin and fitted group, `judge` adds two clauses: `bin_group`, passed when the group has at least `MIN_GROUP_PAIRS` pairs in the bin from at least `MIN_COLUMN_PAIRS` distinct held-out runs (the run floor reuses the per-column pair floor, since a column's pairs are its runs); and `bin_coverage`, against `coverage_min` with the whole-set coverage clause's marginal rule.
  - Each carries one more key, `bin` (its index from 0); only bin clauses carry it.
  - No per-column, false-exclusion or runs clause is made per bin.
  - A bin with no held-out run fails its `bin_group` clauses.
  - The verdict's `status` and `marginal` follow from all clauses, bins included, by the existing rule. `Verdict.text` names the bin of a failed bin clause.
- **The record.** `Validation.as_json` gains `measures.bins`:
  - when applied: per bin, its index, its `u_SubSteps` interval, the smallest and largest `SubSteps` run among its held-out runs (null when none), its run count, and its per-group measures in the shape the whole-set group measures use;
  - when declared but the emulator has no `u_SubSteps` input: the text `not applied: the spec holds SubSteps`;
  - when not declared: absent.
  - `FORMAT_VERSION` stays 3.
- **The printout.** `report_validation` prints one line per bin (index, `SubSteps` range, runs, passed or failed), or the not-applied line.
- **Not changed:** `emulator_gate` and every command that reads a verdict.
- **Docs.**
  - `bench/mimic-bench/README.md`:
    - the key, under *Fit and check definitions*;
    - in *The validation verdict*, what a bin judges and that a bin verdict covers its pooled bin, not an exact step count, with `predict --confirm K` named for checking the step count a claim is made at;
    - in *Sizing a design and a held-out set*, how to size for bins: about 56 runs in the smallest bin for 256 held-out runs over `[1, 200]` with K of 4, so a fitted group needs at least four columns to reach 200 pairs, or a larger held-out set;
    - that declaring the key makes a new fit identity, so validation and the analyses downstream of it are redone, with the stored runs and the emulator reused.
  - `bench/mimic-bench/REFERENCE.md`: `measures.bins` and the `bin` key of a clause.
  - One line under *Unreleased* in `CHANGELOG.md`.
- Expected about +70 package lines and +130 test lines; the reviewer flags a large overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label and no citation of `docs/dev/` in any text outside `docs/dev/`; nothing under `mimic_bench/` names a model, parameter, property or paper; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] `validation.substeps_bins` of `1`, `0`, `-2`, `2.5`, `"4"` or `true` is refused with `FitDefinitionError` naming the key.
- [ ] On a spec with `substeps: {range: [1, 200]}`, K = 4 loads and K = 16 is refused naming the key.
- [ ] On a spec with `substeps: {fixed: N}`, and on one with no `substeps`, K = 4 loads.
- [ ] A fit definition without the key has exactly the identity it has today. This is shown on the shipped `specs/sage16-fit-core.yaml`, and by `tests/test_code_versions.py` passing with only `fit_definition.py`'s fingerprint re-recorded and no `CODE_VERSIONS` entry changed.
- [ ] Without the key, a validation record has no `measures.bins` and no clause with a `bin` key, and every existing test in `tests/test_validation.py` passes with no assertion changed.
- [ ] Known-good: synthetic held-out arrays well calibrated at every `u_SubSteps` give K bins whose clauses all pass, and a passing verdict.
- [ ] Known-bad: synthetic arrays whose standardised errors are inflated (coverage below `coverage_min`) only in the bin nearest `u = 1`, and well calibrated elsewhere, have a whole-set coverage that passes. That bin's `bin_coverage` clause fails, the verdict fails, and `Verdict.text` names the bin. With the key absent the same arrays pass.
- [ ] A bin with fewer group pairs than `MIN_GROUP_PAIRS` fails its `bin_group` clause; a bin whose group has `MIN_GROUP_PAIRS` or more pairs from fewer than `MIN_COLUMN_PAIRS` distinct runs (one run with 200 columns, say) fails it; and a bin with no held-out run fails its `bin_group` clauses (each asserted by clause name, bin index and `passed`).
- [ ] Bin boundaries:
  - a run at `u_SubSteps` exactly `k/K` falls in bin k;
  - a run at exactly 1 falls in bin K-1;
  - each bin's recorded `SubSteps` range is the smallest and largest value among its runs.
- [ ] Through `validate_command` on a fixture store (the suite's `CommandCase` pattern, a fake Mimic):
  - a fit declaring the key writes a record with K entries in `measures.bins` and `format_version` 3, and `emulator_gate` passes or refuses as its verdict says;
  - on a spec holding `SubSteps`, the record's `measures.bins` is the not-applied text and the verdict is the one without the key.
- [ ] No text added to the package or the manual matches `tests/test_package.py`'s campaign-label pattern, and `tests/test_package.py` and `tests/test_cli.py` pass.
- Inputs: K an integer from 2; held-out runs with `u_SubSteps` in `[0, 1]`. Behaviour outside that domain is unspecified apart from the refusals above.
- Behaviour that must not change: every fit identity, validation record and verdict of a fit that does not declare the key; the gate's reading of a record; `FORMAT_VERSION`.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/fit_definition.py`
  - `bench/mimic-bench/mimic_bench/validation.py`
  - `bench/mimic-bench/tests/test_fit_definition.py`
  - `bench/mimic-bench/tests/test_validation.py`
  - `bench/mimic-bench/tests/test_code_versions.py`
  - `bench/mimic-bench/tests/fixtures.py`
  - `bench/mimic-bench/README.md`
  - `bench/mimic-bench/REFERENCE.md`
  - `CHANGELOG.md`
- Functions/classes/components allowed to change:
  - in `fit_definition.py`: `ValidationBlock`, the `validation` block's parsing and the constants naming its keys;
  - in `validation.py`: `validate_emulator`, `judge`, `Verdict` (its text), `Validation` and its `as_json`, `report_validation`, and one helper for the partition if the Developer adds one;
  - in `test_code_versions.py`: the `fit_definition.py` row of `FINGERPRINTS` only;
  - new fixture builders in `fixtures.py`.
- Tests allowed or expected to change: new cases in `test_fit_definition.py` and `test_validation.py`; no existing assertion changes.

### Explicit Non-Goals
- Per-column sharpness, false exclusion or runs judged per bin; thresholds of their own for bins.
- Any change to `emulator_gate` or to a command that reads a verdict; gating on only the bin that holds a region's `SubSteps`.
- Any change to the value of `MIN_GROUP_PAIRS` or `MIN_COLUMN_PAIRS`, or to the whole-set clauses, `FORMAT_VERSION` or a `CODE_VERSIONS` entry.
- A default number of bins.
- Editing a shipped fit definition or spec, or anything in a store.

### Risk Flags
- Risky surfaces touched: an identity-hashed file (`fit_definition.py`, the fit-definition identity) and the stored validation record
- Approval needed before implementation: no
- Independent audit required: yes
- Difficulty: moderate
- Recommended Developer: `claude-opus-5-5`, high effort

### Validation Plan
- Tests to add/update: the cases above in `test_fit_definition.py` and `test_validation.py`; the fingerprint row in `test_code_versions.py`.
- Commands to run:
  - `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_validation.py'`, and the same with `-p 'test_fit_definition.py'`, `-p 'test_code_versions.py'`, `-p 'test_package.py'` and `-p 'test_cli.py'`;
  - `mimic_venv/bin/python3 -m black --check` and `mimic_venv/bin/python3 -m isort --check-only` on the changed Python files;
  - `make check-docs`;
  - `make tests-bench`, delegated to a subagent, with `./mimic` built so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required.
- Manual checks: none against the store; `validation.md` records that no stored artifact is read or written.

### Rollback Path
- Revert the slice's commits. No stored state is written. A fit file that declares the key is refused by the earlier bench, so a rollback also needs the fit file without it.

---

## Slice 2: The template's numerics settings held and declared

### Intended Change
- **Context the Developer needs.**
  - `CalibrationSpec.held_fixed` (`HeldValue(key, value, reason)`) is built in `calibration_spec._parse` and described in the module docstring as everything held at the template's value.
  - `run` (`store.report_held_fixed`) and `report` print it unchanged.
  - `sensitivity` and `searches` read only its `SubSteps` entry.
  - It enters no identity, run key or stored document, and `runfile.py` never reads it.
  - Mimic's numerics keys:
    - top-level `TimestepScheme` (`fixed`, the default, or `dynamic`), `MinDynamicSubsteps` and `MaxDynamicSubsteps`;
    - `modules.rate_integration.<name>`, for a run file with a rate phase.
  - Under `dynamic`, `SubSteps` is a resolution per dynamical time, and the count per interval is `clamp(ceil(dT · SubSteps / t_dyn), Min, Max)`. Under `fixed` it is the count. The `sage26` templates state `dynamic` with Min 10 and Max 30; no `sage16` template states any of these keys.
- **The listing.** `_parse` in `bench/mimic-bench/mimic_bench/calibration_spec.py` appends to `held_fixed`, after the existing entries, one `HeldValue` for each numerics key the template states:
  - `TimestepScheme`, `MinDynamicSubsteps` and `MaxDynamicSubsteps`, in that order;
  - then each key under `modules.rate_integration` in the template's order, keyed `modules.rate_integration.<name>`. A `modules.rate_integration` that is not a mapping is one entry keyed `modules.rate_integration`, with its value as written, so the loader's refusals do not change.
  - Each entry has a new reason constant, `HELD_NUMERICS = "a numerics setting of the template"`, and its value read as `held_fixed` reads its other values.
  - A key the template does not state is not listed.
  - The module docstring's sentence on what `held_fixed` lists names the numerics keys.
- **Docs.**
  - `bench/mimic-bench/README.md`, *The calibration spec*, gains a short paragraph, *Studying the time step*. It says:
    - the template's numerics settings are held and listed;
    - under `TimestepScheme: fixed` (Mimic's default when the template states no scheme) `SubSteps` is the substep count of every snapshot interval;
    - under `dynamic` it is a resolution per dynamical time, clamped to `[MinDynamicSubsteps, MaxDynamicSubsteps]`, so a `SubSteps` axis on a dynamic template moves the count only inside the clamp;
    - a study of the count therefore uses a template that states `TimestepScheme: fixed`, one template per numerics setting;
    - a dynamic package's shipped point does not lie on that axis.
  - One line under *Unreleased* in `CHANGELOG.md`.
- Expected about +25 package lines and +40 test lines.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label and no citation of `docs/dev/` in any text outside `docs/dev/`; nothing under `mimic_bench/` names a model, parameter, property or paper; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] On the shipped `specs/sage26-calibration.yaml`, `held_fixed` ends with `TimestepScheme` (`"dynamic"`), `MinDynamicSubsteps` (10) and `MaxDynamicSubsteps` (30), each with reason `HELD_NUMERICS`, and its earlier entries are unchanged in content and order.
- [ ] On the shipped `specs/sage16-calibration.yaml` (a template that states no numerics key), `held_fixed` is exactly what it is today.
- [ ] A fixture template that states `modules.rate_integration` with two keys gives two entries keyed `modules.rate_integration.<name>`, in the template's order, with the template's values.
- [ ] Any existing assertion of the held keys' count or list (for example in `tests/test_second_packages.py`) is updated only by the new entries, each change named in `validation.md`.
- [ ] `runfile.py`, `store.py` and `report.py` are unchanged, and `tests/test_store.py` and `tests/test_code_versions.py` pass unmodified.
- [ ] The README paragraph is present and states the fixed and dynamic meanings and the clamp (the reviewer reads the diff).
- Inputs: any template the spec loader accepts.
- Behaviour that must not change: run files, run keys, designs, identities, `rescore`, and the spec loader's refusals.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/calibration_spec.py`
  - `bench/mimic-bench/tests/test_calibration_spec.py`
  - `bench/mimic-bench/tests/test_second_packages.py`
  - `bench/mimic-bench/tests/fixtures.py`
  - `bench/mimic-bench/README.md`
  - `CHANGELOG.md`
- Functions/classes/components allowed to change: `_parse`, one new helper beside `_held_substeps` and `_held_parameters`, the reason constants, and the module docstring.
- Tests allowed or expected to change:
  - new cases in `test_calibration_spec.py`;
  - in `test_second_packages.py`, only an assertion of the held keys that the new entries change;
  - a fixture template in `fixtures.py`.

### Explicit Non-Goals
- A spec key that sets a numerics value, or any variation of one per row (the general numerics key).
- Listing a key the template does not state, or Mimic's defaults.
- A warning or refusal for a `SubSteps` range on a dynamic template (it is a legitimate study of the resolution).
- Any new template, spec or model-package file.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: easy
- Recommended Developer: `claude-sonnet-5-5`, medium effort

### Validation Plan
- Tests to add/update: the cases above.
- Commands to run:
  - `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_calibration_spec.py'`, and the same for `test_second_packages.py`, `test_store.py` and `test_code_versions.py`;
  - black and isort checks on the changed Python files;
  - `make check-docs`;
  - `make tests-bench`, delegated to a subagent, with no with-Mimic class skipped.
- Lint (differential, via the `lint` skill): required.
- Manual checks: none against the store.

### Rollback Path
- Revert the slice's commit. No stored state is written.

---

## Slice 3: `compare` with a declared parameter correspondence

### Intended Change
- **Context the Developer needs.**
  - `compare` (`compare.py`) reads each side with `report_inputs.load_inputs`.
  - Whether the sides search the same parameters is computed today in `compare_parameters`, `compare_regions` and `check_comparable`; `check_comparable` runs first, in `compare_document`.
  - `compare_benchmarks` looks up both sides by one name and intersects constrained names.
  - Intervals are from each side's full-chain summary and in unit coordinates, so a compared pair must share scale and range.
  - `compare.json` is `FORMAT_VERSION = 2` and nothing in the bench reads it.
  - Strict YAML is `yaml_loading.CoreSchemaLoader`, which refuses a repeated or non-scalar key with its key and line.
  - `tests/test_compare.py`'s `TestSecondSpec` compares models `sage16` and `sage16b` by name with no correspondence, which this slice changes.
- **The option.** `compare` gains `--correspondence FILE` (in `bench/mimic-bench/mimic_bench/cli.py` and `compare.py`). The file is YAML read with `CoreSchemaLoader`: a mapping with exactly the key `pairs`, a non-empty list of mappings, each with exactly the keys `a`, `b` and `reason`, all non-empty strings.
- **Refusals.** Each raises `CompareError` (exit 1):
  - an unreadable file, a file that is not YAML, or a repeated or non-scalar key is refused naming the file and the loader's message (with its key and line where the loader gives them);
  - an unknown, missing or non-string key, or an empty list or string, is refused naming the dotted key (for example `pairs[2].b`);
  - an `a` not searched on side A, a `b` not searched on side B, or a name that appears twice among the `a`s or among the `b`s, is refused naming the name.
- **The pairing**, computed once, before `check_comparable`, and used by every section:
  - Each entry pairs its `a` with its `b`.
  - When both sides' specs name the same `model`, a parameter searched on both sides and named by no entry on either side pairs with itself (today's rule when no file is given).
  - When the specs name different models, a parameter searched on both sides and named by no entry is not compared. Its reason is `different models: no declared correspondence`, which takes precedence over any other reason.
  - A pair is compared only when its two parameters share scale and range. Otherwise it is listed as not compared, with the reason `scale or range differ` and both names.
  - Every searched parameter in no compared pair is listed as not compared, with each side's own summary and the reason it has today, or one of the two above. A parameter named by the file on the other side only has the reason `named by the correspondence on the other side`.
- **`same`**, on which the projected shapes, the paired volume, the best-point distances and `check_comparable`'s pair-grid refusal depend, holds only when:
  - every searched parameter of each side is in a compared pair; and
  - each pair joins A's i-th searched parameter with B's i-th.
  - With the same model and no file, this equals today's `_searched(a) == _searched(b)`.
- **Lookups per side.** `compare_posteriors` and `compare_benchmarks` take the compared pairs and look each side up by its own name:
  - intervals, draws, best-point unit and physical values, and faces;
  - the constrained set: a pair counts as constrained in both when A's name is constrained on A and B's name on B.
  - Each coordinate or parameter row keeps `name` (A's name) and gains `name_b` (B's name). The inert coordinate is paired by name as today.
- **The output.** `compare.json`'s `FORMAT_VERSION` becomes 3.
  - Its `parameters` section gains `pairs` (the compared pairs as `{a, b, reason}`, `reason` null for a pair made by name) and `correspondence` (null, or `{file, sha256}`).
  - The file is listed under `files` with its SHA-256. `compared` stays the list of A's compared names.
  - `compare.md` lists each declared pair with its reason, and its row labels name both sides' names where they differ.
- **Docs.**
  - The README's `compare` usage block and section: the option, the file's form, the pairing rule, and that two models now need a correspondence for any parameter to be compared.
  - REFERENCE: the `compare.json` fields and format version, and `compare`'s *Refusals by command*.
  - One line under *Unreleased* in `CHANGELOG.md`, saying that a comparison of two models now compares only declared pairs.
- Expected about +100 package lines and +180 test lines.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label and no citation of `docs/dev/` in any text outside `docs/dev/`; nothing under `mimic_bench/` names a model, parameter, property or paper; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] Known-good, unchanged behaviour: for two sides of one model with no correspondence, every existing `tests/test_compare.py` case other than `TestSecondSpec` passes. Their assertions change only to add the new fields (`pairs`, `correspondence`, `name_b`) and `format_version` 3.
- [ ] Known-bad, the guard: `TestSecondSpec`'s two models with no correspondence compare no parameter. Each parameter searched on both sides is listed with the reason `different models: no declared correspondence`, including one whose range also differs, and the shapes, paired volume and best-point distances are withheld.
- [ ] Known-good, a correspondence: the same two sides with a file pairing their alike parameters, each with a reason, compare exactly the parameters `TestSecondSpec` compares today.
- [ ] A file pairing `X` on A with `Y` on B (equal scale and range) compares them:
  - the row has `name` X and `name_b` Y, and `pairs` holds the reason;
  - with benchmarks on both sides whose best points differ in that pair, the shift, the faces and the constrained-in-both count use each side's own name and are nonzero where planted.
- [ ] Within one model, a file that renames one pair (A's `X` with B's `Y`, both searched on both sides) leaves every other name paired with itself. B's `X` and A's `Y` are not paired with themselves, and are listed with the reason `named by the correspondence on the other side`.
- [ ] A declared pair whose scale or range differ is listed as not compared, with the reason `scale or range differ` and both names.
- [ ] Every refusal listed above raises `CompareError` naming the file with the loader's key and line, the dotted key, or the name at fault, exits 1 through `cli.main`, and writes nothing under `--out` (one table-driven test).
- [ ] `compare.json` has:
  - `format_version` 3;
  - `parameters.pairs`;
  - `parameters.correspondence`: null without a file, the path and SHA-256 with one;
  - the file listed in `files`.
- [ ] `compare.md` names each declared pair's reason.
- [ ] `tests/test_cli.py` passes with the README's `compare` usage block naming `--correspondence`, and `tests/test_package.py` passes.
- Inputs: two sides `compare` accepts today; a correspondence file of any content.
- Behaviour that must not change: `compare`'s output values for one model without a file; its other refusals (posterior levels, pair grids when `same`); that it takes no store lock and writes nothing to either store.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/compare.py`
  - `bench/mimic-bench/mimic_bench/cli.py`
  - `bench/mimic-bench/tests/test_compare.py`
  - `bench/mimic-bench/tests/fixtures.py`
  - `bench/mimic-bench/tests/common.py`
  - `bench/mimic-bench/README.md`
  - `bench/mimic-bench/REFERENCE.md`
  - `CHANGELOG.md`
- Functions/classes/components allowed to change:
  - in `compare.py`: the correspondence loader (new), one pairing helper (new), `compare_parameters`, `compare_regions`, `compare_posteriors`, `compare_benchmarks`, `check_comparable`, `compare_document`, `compare_command`, the Markdown writers and `FORMAT_VERSION`;
  - in `cli.py`: the `compare` parser and `_run_compare`;
  - fixture builders for a second model's side.
- Tests allowed or expected to change:
  - new cases in `test_compare.py`;
  - `TestSecondSpec` rewritten as the guard and correspondence cases above;
  - other existing `test_compare.py` assertions only to add the new fields and `format_version` 3.

### Explicit Non-Goals
- Transforms between paired parameters, or comparing parameters of different scale or range.
- Inferring a change of meaning from parameter descriptions.
- Any change to `report`, `predict` or `trend`, or to what `compare` requires of the fit definitions.
- Pairing inert coordinates through the file.

### Risk Flags
- Risky surfaces touched: a written output's format (`compare.json` format version 3) and the rule that decides what `compare` calls comparable
- Approval needed before implementation: no
- Independent audit required: yes
- Difficulty: moderate
- Recommended Developer: `claude-opus-5-5`, high effort

### Validation Plan
- Tests to add/update: the cases above in `test_compare.py`.
- Commands to run:
  - `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_compare.py'`, and the same with `-p 'test_cli.py'` and `-p 'test_package.py'`;
  - black and isort checks on the changed Python files;
  - `make check-docs`;
  - `make tests-bench`, delegated to a subagent, with no with-Mimic class skipped.
- Lint (differential, via the `lint` skill): required.
- Manual checks: none against the store.

### Rollback Path
- Revert the slice's commit. Nothing stored is written; a `compare.json` of format 3 written meanwhile is a report under `--out`, not store content.

---

## Slice 4: `trend`: calibrations along the SubSteps axis

### Intended Change
- **Context the Developer needs.**
  - `report_inputs.load_inputs(spec, repo_root, fit, region=DIR)` reads and checks a spec, a fit definition and a region with its posterior. A missing posterior raises `ReportError`, as does an `--out` that exists or lies inside the store (`report_inputs.check_out`); those stand, as `compare` lets them stand.
  - A region records its `SubSteps` in `region.json` under `settings.substeps`.
  - A region whose non-implausible set is empty samples its posterior over the whole box.
  - `compare.py` holds the measures this command reuses: `wasserstein1`, `split_half` and the convergence summary.
  - Posterior intervals come from the full-chain summary (`posterior.json`). Medians and distances come from the stored, thinned draws (`posterior-draws.npz`). All are in unit coordinates.
  - `load_inputs` registers each spec's run-file template in `Inputs.files` under `template`, with the SHA-256 of its bytes. A spec with `substeps` (fixed or a range) sets `SubSteps` in every run file itself, so specs at different fixed `SubSteps` can share one template file.
  - `tests/test_cli.py` pins the command list (`COMMANDS`; its docstrings say "thirteen") and the README's usage blocks.
  - `cli._stage` adds a stage with `--spec` and an optional required `--fit`.
- **The command.** A new command, `trend`, in a new module `bench/mimic-bench/mimic_bench/trend.py`, wired in `cli.py`:

  ```text
  trend --spec S --fit F --region DIR [--region DIR ...] [--entry SPEC DIR ...] --reference N --out DIR
  ```

  - Each `--region` is a region of `--spec`. Each `--entry SPEC DIR` is a region of another spec, for calibrations held at one `SubSteps` each (`substeps: {fixed: N}`).
  - There are at least two entries in all. Each is read with `load_inputs`, the fit definition loaded against each entry's spec, and `--out` passed to every entry's `load_inputs` (as `compare` passes it for both sides), so an `--out` that exists or lies inside any entry's store is refused there with `ReportError`, which stands.
- **Refusals.** It refuses with `TrendError` (exit 1), naming the entries and the field at fault, when the entries differ in any of:
  - model, simulation or box;
  - fit identity or reducer-set identity;
  - searched parameters (name, scale, range and order) or posterior levels;
  - the run-file template's SHA-256 as `load_inputs` registers it, from the file as it is now (so the module pipeline, the numerics settings and every held value are the same in the current files; a region records no template digest, so an edit made between two regions is outside what this can see).

  It also refuses when:
  - there are fewer than two entries;
  - an entry's `settings.substeps` is not a positive integer;
  - two entries have the same `SubSteps`;
  - `--reference` is not one of the entries' `SubSteps`.
- **`trend.json`** (`format_version` 1), written under `--out`. It judges nothing and writes nothing to any store.
  - `files`: every file read, with its SHA-256.
  - `entries`, ordered by `SubSteps`, each with:
    - its spec path and SHA-256, region directory, emulator identity and `SubSteps`;
    - its region's volume fraction with its interval, and `empty_region` (true when the posterior was sampled over the whole box);
    - its region's usable columns and the validation status the region recorded;
    - its posterior's convergence and lowest effective sample size.
  - Top-level flags:
    - `shared_emulator`: whether every entry's region names one emulator;
    - `same_columns`: whether every entry's region used the same usable columns.
  - `parameters`: per searched parameter, per entry:
    - the central intervals at each level, in physical units, from the full-chain summary;
    - the median, in physical units, from the stored draws;
    - the region's non-implausible range.
  - Against the reference entry:
    - `median_shift_in_reference_widths`: the entry's median minus the reference's, in unit coordinates, over the reference's 68% width; null for every entry, the reference included, when that width is 0, and otherwise 0 for the reference;
    - `wasserstein1`: the distance between the two entries' stored unit-coordinate draws;
    - `split_half_wasserstein1` and `split_half_wasserstein1_reference`: each side's split-half distance;
    - the reference's own `wasserstein1` is 0.
  - A `note` stating that every shift is entry minus reference, and that the split-half distances measure the sampler's noise within each chain only and exclude the emulator's error. `shared_emulator` is provenance, not a statement about how the entries' emulator errors are related.
- **`trend.md`**, written from the JSON's values, opens with the two flags and the note. It takes no store lock and draws no figure.
- **Reuse.** `compare`'s `wasserstein1`, `split_half` and convergence summary are reused, not reimplemented; the convergence summary may be made public in `compare.py` (a rename and its call sites, nothing else).
- **Docs.**
  - README: under *Commands*, a `trend` section with its usage block, what it reads, its refusals and its limits (posteriors only, no verdict, no figure, `SubSteps` the only axis, the noise reference's scope, and that the template check reads the templates as they are now, not as each region was made); and the contents list.
  - REFERENCE: `trend.json`'s fields, and `trend` under *Refusals by command*.
  - `CHANGELOG.md`, *Unreleased*: one line for `trend`, and the three places that count or list the bench's commands ("thirteen commands", under *Upgrading*, *New capabilities* and the removals) updated to fourteen, with `trend` among them.
- Expected about +200 package lines and +220 test lines.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label and no citation of `docs/dev/` in any text outside `docs/dev/`; nothing under `mimic_bench/` names a model, parameter, property or paper; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] Known-good, one range spec: three regions of one fixture emulator, conditioned at three `SubSteps` values, give `trend.json` with:
  - three entries ordered by `SubSteps`, and `shared_emulator` true;
  - each entry's intervals equal to those its `posterior.json` records;
  - the reference entry's `wasserstein1` 0, and its shift 0 (null in a second fixture whose reference 68% width is 0, where every entry's shift is null).
- [ ] Known-good, fixed specs: two specs that differ only in `substeps: {fixed: N}`, each with its own store and a region, give two entries through `--region` and `--entry`, with `shared_emulator` false.
- [ ] Known-bad, a moved posterior (a deterministic, seeded fixture): one coordinate's draws at one `SubSteps` are displaced by a planted amount. For that coordinate and entry:
  - `median_shift_in_reference_widths` has the planted sign and is within 10% of the planted size;
  - `wasserstein1` is at least ten times the larger split-half distance.

  For the undisplaced coordinates, `wasserstein1` is at most three times the larger split-half distance.
- [ ] Every refusal listed above raises `TrendError` naming its cause, exits 1 through `cli.main`, and writes nothing under `--out`. One table-driven test covers them, including two entries whose templates differ only in `TimestepScheme`, and asserts the class of each row; it also has one row each for a missing posterior and for an `--out` inside the second entry's store, which raise `ReportError`.
- [ ] An entry whose region is empty has `empty_region` true, and entries with different usable columns give `same_columns` false.
- [ ] `trend.md` holds no number absent from `trend.json` (the test checks a sample of values against the JSON).
- [ ] `tests/test_cli.py` passes with `trend` in `COMMANDS` (its count in the docstrings updated), `--help` lists `trend`, and the README's `trend` usage block matches its parser.
- [ ] `tests/test_package.py` passes, and nothing under any store is created or modified (the test compares the store's file list and modification times before and after).
- Inputs: entries `load_inputs` accepts; regions with posteriors.
- Behaviour that must not change: every other command; `compare`'s outputs (its helpers are reused, not altered in what they compute).

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/trend.py` (new file)
  - `bench/mimic-bench/mimic_bench/cli.py`
  - `bench/mimic-bench/mimic_bench/compare.py`
  - `bench/mimic-bench/tests/test_trend.py` (new file)
  - `bench/mimic-bench/tests/test_cli.py`
  - `bench/mimic-bench/tests/fixtures.py`
  - `bench/mimic-bench/tests/common.py`
  - `bench/mimic-bench/README.md`
  - `bench/mimic-bench/REFERENCE.md`
  - `CHANGELOG.md`
- Functions/classes/components allowed to change:
  - everything in `trend.py`;
  - the `trend` parser and handler in `cli.py`, and adding `TrendError` to its refused-input errors;
  - in `compare.py`, only making the convergence summary public (a rename and its call sites), with no change to what any function computes;
  - in `test_cli.py`, `COMMANDS` and the docstrings that count it.
- Tests allowed or expected to change: the new `test_trend.py`; `COMMANDS` in `test_cli.py`; fixture builders.

### Explicit Non-Goals
- A figure; benchmarks, checks or confirmations along the axis; any verdict or threshold on a shift.
- An axis other than `SubSteps`; two models on one trend (a fork beside its parent is two trends, or `compare`).
- Any input to `report`, or `report` reading `trend.json`.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Independent audit required: yes
- Difficulty: moderate
- Recommended Developer: `claude-opus-5-5`, high effort

### Validation Plan
- Tests to add/update: `test_trend.py`; `COMMANDS` in `test_cli.py`.
- Commands to run:
  - `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_trend.py'`, and the same with `-p 'test_compare.py'`, `-p 'test_cli.py'` and `-p 'test_package.py'`;
  - black and isort checks on the changed Python files;
  - `make check-docs`;
  - `make tests-bench`, delegated to a subagent, with no with-Mimic class skipped.
- Lint (differential, via the `lint` skill): required.
- Manual checks: none against the store.

### Rollback Path
- Revert the slice's commit; the command and its module go with it. Nothing stored is written.

---

## Slice 5: The skills and the agent map

### Intended Change
- **Context the Developer needs.** Slices 1 to 4 have added to the bench:
  - `validation.substeps_bins` (coverage judged in bins of `SubSteps`);
  - the template's numerics settings listed among the held keys, with the manual's *Studying the time step*;
  - `compare --correspondence` (two models compare only declared pairs);
  - the `trend` command.

  The manual (`bench/mimic-bench/README.md`) is their reference; read it first.
- **`.agents/skills/mimic-calibration/SKILL.md`** gains short guidance, within its existing structure and voice, for a reader planning one of two kinds of study.
  - A study of a model's numerics:
    - the time step as a `SubSteps` range spec (one emulator, cheaper) or as fixed specs per value (no emulation across the axis), and when each fits;
    - a fixed-scheme template for a step-count axis, and the dynamic scheme's clamp, by reference to the manual;
    - declaring `validation.substeps_bins` so the ends of the axis are judged, with `predict --confirm` at a step count a claim is made at;
    - `trend` for the result, with a declared reference step count.
  - A comparison of a model with a revision of itself (a fork whose laws are re-derived): a correspondence file with a reason per pair, what is not compared without one, and why a parameter that keeps its name may not keep its meaning.
- **The floor sentence.** The skill's sentence that sets a discrepancy floor from "the substep residual" is amended: a floor for a study of a numerics axis must not be built from the variation along that axis, or it absorbs the signal being measured.
- **The description line** names `trend` and the correspondence among its triggers if it lists commands or terms.
- **`.agents/skills/mimic-validation-and-qa/SKILL.md`:** where it enumerates the bench suite's commands, it gains `trend`.
- **`AGENTS.md`:** the bench's command list under *Architecture Orientation* gains `trend`.
- Text only; no code.
- Standing requirements: `docs/STYLE-GUIDE.md`; no campaign label and no citation of `docs/dev/` in any file; Markdown not hard-wrapped; each skill keeps its own length discipline (add only what a planner needs; point to the manual for detail).

### Acceptance Criteria
- [ ] The calibration skill names `trend`, `validation.substeps_bins`, `--correspondence` and the fixed-scheme template for a step-count axis, each consistent with the manual (the reviewer checks each against the README).
- [ ] The calibration skill no longer tells a numerics study to build its floor from the substep residual, and states that such a floor excludes the variation along the studied axis.
- [ ] `mimic-validation-and-qa` and `AGENTS.md` list `trend` among the bench's commands.
- [ ] `make check-docs` passes, and no `docs/dev/` path or campaign label appears in any changed file's diff.

### Authorized Surface
- Files allowed to change:
  - `.agents/skills/mimic-calibration/SKILL.md`
  - `.agents/skills/mimic-validation-and-qa/SKILL.md`
  - `AGENTS.md`
- Functions/classes/components allowed to change: none (text).
- Tests allowed or expected to change: none.

### Explicit Non-Goals
- Any change to the manual beyond what Slices 1 to 4 made; any skill other than the two named; the bench's vision.
- Guidance on Result 3's own fits, observations or floors (phase G, the owner's).

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: easy
- Recommended Developer: `claude-sonnet-5-5`, medium effort

### Validation Plan
- Tests to add/update: none.
- Commands to run: `make check-docs`.
- Lint (differential, via the `lint` skill): required unless the slice changes no linted file.
- Manual checks: the reviewer reads the skills' additions against the README.

### Rollback Path
- Revert the slice's commit.

---

## After the Run

The main session pushes the branch, opens the pull request and lands it once CI (including the bench suite on Linux) is green. It then records the outcome in `MIMIC-DEVELOPMENT-PATHWAY.md` and moves this plan to `archive/dev-plans/` with its status line updated. The backlog's *a general numerics key beside SubSteps* stays open; the remaining pre-Result 3 work (phase G's observations, floors and ranges, then the re-analysis that is phase G's exit test) is the owner's and follows its own steps.

## Review

Independent external panel, read-only, at high effort: Codex with `gpt-6.2-sol` and Claude Code with `claude-fable-5-2`, launched in parallel with staggered starts. The main session verified every finding against the code before acting on it.

- **Round 1** (both `revise`, 21 findings). These shaped the plan as it stands:
  - Per-bin validation judges coverage only. Sharpness per bin would fail an exact emulator about half the time.
  - "Slices" became "bins", which the label guard and the plan's own slices required.
  - An unpassable K is refused, and the key is not applied, and says so, on a spec that holds `SubSteps`.
  - `TestSecondSpec` is rewritten for the cross-model guard.
  - `compare` looks each side up by its own name.
  - `trend` gained its comparability guards and lost its figure.
  - `test_cli.py` joined Slice 4's surface.
  - The skills' floor sentence is amended.
- **Round 2** (both `revise`, 7 findings): the template comparison in place of `held_fixed`; a run floor for a bin; the noise-reference wording; zero-width shifts; which refusals keep `ReportError`.
- **Round 3:** Claude `clean`. Codex `revise` on one point: the template check reads the current files, not the bytes each region was made under. The guard's scope is now stated, with no new provenance mechanism, since `report` has the same exposure.
- **Round 4** (Codex only, on that point): one sentence of Decision D qualified as it asked.
- **Declined, with reasons:**
  - The phrase "Nothing is held silently" stays attributed to the manual as well as the loader, because the README carries it.
  - `trend` was kept against both reviewers' notes questioning its value. Its guards are the part a campaign script would get wrong, and every numerics study needs them; its figure was dropped as they suggested.

---

## Next Chat Prompts

### Mode A — Human-managed plan

```md
Plan file: /Users/dcroton/Local/git-repos/mimic/docs/dev/BENCH-NUMERICS-PLAN.md
Scope: all remaining slices, in plan order
Supervision: checkpointed — I am present: ask me before coding an approval-flagged slice and before each commit
Reviewers (optional): drift auditor opencode opencode-go/deepseek-v4.1-flash max; code reviewers codex gpt-6.2-sol high; claude claude-fable-5-2 high

Read the full plan file first. If a slice or batch receipt in scope is incomplete or the plan state is unclear, stop and tell me before coding.

Work on the current feature branch for this plan; if none exists, create one and tell me the name.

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

### Mode B — PM-managed plan

```md
Plan file: /Users/dcroton/Local/git-repos/mimic/docs/dev/BENCH-NUMERICS-PLAN.md
Repo: /Users/dcroton/Local/git-repos/mimic
Developer: per plan (each slice's Recommended Developer line: claude claude-opus-5-5 or claude-sonnet-5-5, with the stated effort)
Drift auditor: opencode opencode-go/deepseek-v4.1-flash max
Code reviewers: codex gpt-6.2-sol high; claude claude-opus-5-5 high (claude claude-fable-5-2 high in place of Opus for every slice marked `Independent audit required: yes`, which is Slices 1, 3 and 4)
Fallback reviewer (optional): opencode opencode-go/deepseek-v4.1-flash max
Run tag (optional): bench-numerics
Use the project-manager skill. You are the PM: the accountable supervisor of this run. You never write slice code.

Handoff: HANDOFF.md in the repo root, git-ignored (add it to .git/info/exclude if it is not; a campaign child's is already excluded), is the sole entry point for a restart and for my post-run review. Create it after init and update it after every slice decision and before any stop with: run identity (never the token), seats, branch, commit authorisation, review protocol, slice log, plan decisions, residuals and follow-ups, and PM lessons.

Starting the run: `init` takes full model ids, efforts where the harness supports them, the run tag, your own model and effort as `--pm-model` and, when a sandbox policy is given, `--sandbox <path>`; set `PM_TMUX_SOCKET` exactly as the `export PM_TMUX_SOCKET=…` line init prints, for every later command of the run.

Human present:
- If HANDOFF.md names an unfinished run of this plan, read it fully and resume that run (I will supply the token). Otherwise prepare, then confirm with me once:
  - Read the whole plan, run check-plan with repo context, and check that the repo still matches what the plan assumes. Init freezes the plan, so raise any drift or warning now.
  - Require a clean worktree with the plan committed. Propose the plan's feature branch, or a new branch name to create.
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
