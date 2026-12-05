# Bench Programme, Plan 1: Protect and Correct (phases A and B)

**Purpose:** The first of the two implementation plans of the bench programme (`docs/dev/CALIBRATION-CAMPAIGN-REVIEW.md`, section 13, which is authoritative). It freezes the stored identities so that the 22,272 stored runs survive any later edit, adds the bench's own vision and the corrected test time, and fixes the five correctness defects that must be gone before the store is used again (the two P1 findings and the three reuse rules). Eight slices, each independently gateable, run under a Project Manager on the branch `bench/programme`.
**Status:** Complete. Run under a Project Manager on 2026-12-04 (all eight slices accepted, 21 commits), merged into `main` by pull request #18 as `6cd70cd3` on 2026-12-05 after CI passed on Linux. The run's record and residuals are carried into `BENCH-PROGRAMME-PLAN-2.md`. Originally: ready to run, 2026-12-04. Drafted by `claude-sonnet-5-5`, gated by the main session, and reviewed by an independent panel (`gpt-6.2-sol` through Codex and `claude-fable-5-2` through Claude Code, both at high effort) over three rounds, each finding verified against the code before it was acted on; both reviewers' last rounds were clean. Two findings were declined with their reasons recorded (Slice 5's retired estimator is the control that must fail; Slice 7 stays elevated), and one accepted limit is recorded under decision B. Not yet frozen by a Project Manager; nothing here has been run. The planner's choices, confirmed at the gate, are listed under *Plan decisions*.

---

## Context and Preconditions

**What this plan covers.** Phases A and B of section 13: WA3, WA4, WA6 and WB1 to WB4, as eight slices (WB2 is split in two at its natural seam: the estimator, then the stop rule). WA1, WA2 and WA5 are not slices: the main session does WA1 and WA2 before the run, and WA5 (the cleanup) once the merge is pushed, independently of the run. Phases C to F are the second plan, written once this one has landed; phase G is a person's work alongside it, and phase H comes last.

**Where the work happens.** All slices run on `bench/programme`, cut from the merged `main`, and are committed there by the Developers (the PM never pushes). The main session pushes the branch and opens the pull request, so CI runs on Linux. All paths in this plan are repository-relative and resolve in the main checkout once the merge has landed. The bench product was read for this plan in the worktree `~/Local/git-repos/mimic-calibration` (branch `integration/calibration`, head `df0177cd`); line numbers cited below are hints from that head, and the named functions and classes are the locators.

**Preconditions the PM checks before `init`** (the PM checks them; none is work for a slice, and a failure of any one stops the run for the owner):

1. WA1 is done: the pull request for `integration/calibration` (#17) is open against `origin/main` and its CI, including the bench step on `ubuntu-latest`, is green, or a real failure has been fixed on the branch before the merge.
2. WA2 is done: `main` has been fast-forwarded to `origin/main` and `integration/calibration` merged with `git merge --no-ff`. `git merge-base --is-ancestor` holds for each of `31164923`, `e88a55e1`, `0322cb50` and `c10c5820` against `main`; the tag `calibration/frozen` names `e88a55e1`; the merged-tree gates (`make check-format`, `make`, `make check-generated`, `make check-docs`, `make validate-modules`, `make tests-bench`, `make tests`) have passed and the main session says so.
3. The fourteen identity-hashed files (listed in Slice 1) are byte-identical on the merged `main` to their `df0177cd` versions: `git diff --quiet df0177cd main -- <the fourteen paths>` exits 0. If it does not, stop: the digests this plan freezes would no longer be the stored ones.
4. `bench/programme` exists, is cut from that `main`, has a clean worktree and carries this plan file and `docs/dev/CALIBRATION-CAMPAIGN-REVIEW.md` committed.
5. `./mimic` is built (`make MODEL=sage16 SIMULATION=mini-millennium`), the mini-Millennium trees are present and `mimic_venv/` exists, so the three with-Mimic test classes run. The PM runs `make tests-bench` once on the branch head before Slice 1 and records the count and that no with-Mimic class skipped (the review's independent run at `df0177cd` gave 1,103 passed, 0 skipped, in 455 s; the target's own text will say about 9 minutes after Slice 2).
6. The campaign's run store, binary, dossier and emulators are the owner's and are never written by any slice. Slices 1 and 4 each name one optional read-only check against the store at `/Volumes/Scratch/calibration-campaign/workspace/store/sage16-millennium-0-7/`; they read, never lock or write.

**Facts the slices share** (verified by the planner at `df0177cd`; each is re-checked by the slice that relies on it).

- Fourteen files are hashed byte for byte today into three identities: the reducer-set identity (`bench/mimic-bench/mimic_bench/reduction.py`, `CODE_FILES` and `code_sha256`, plus Mimic's two plot helpers through `load_mimic_helpers(...).sha256`), the training identity (`training.py`, `CODE_FILES` and `_code_sha256`) and the fit-definition identity (`fit_definition.py`, `CODE_FILES` and `_files_and_code`). `component_contracts.py` is in both of the last two.
- On the campaign spec `bench/mimic-bench/specs/sage16-calibration.yaml` the code at `df0177cd` gives reducer-set identity `3e915d45ec500d596516ea4b0247882f0140e655cda7f4c20ad429c68302171d` (the key under `reductions` in every stored `record.json`; its `code` mapping in the reduction files holds the eight digests of Slice 1's table). With `bench/mimic-bench/specs/sage16-fit-core.yaml` it gives fit identity `75a317c04005518a60a55f61d1b9c15fb5d4f7ce765dfc2e0880bf211ebdc340` (recorded in `bench/calibrations/sage16-fit-core-ss10.yaml`).
- The training identity is the SHA-256 of the canonical JSON of the reducer-set identity, the three training code digests and a digest of the training data; the data digest does not depend on any code file's bytes. The campaign's three emulators record these training identities in `emulator.json` under `training.identity` (and the three code digests under `training.code`): `efd7fd09414414a6c7c88d8d8dca18e2a2b47e9ac9e4dbb7d08e153c6631194c` (set `design`) has `77e2dcb26aec25467efdbdd1984d98e22dc340d6ddc61d11ec5f6bbee14208bf`; `8b1333613eb0fc488e27a59f6a2dfea9c28f561b1fa838cb6e80d8e5fbb7edc3` (sets `design`, `t5-ss10-w1`) has `c407f9dc12caae7b1990da5eba008d000ebcfbef68d794422934bded6d382a07`; `cf4059756003b97d647fe1d6f4505ced43ab20f9da8f0f7417b138fe2dc894fe` (sets `design`, `t5-ss50-w1`) has `13d1d18c07ac0108f0b3abf37a9a776956b985680a16754d08e835824de14b53`.
- The campaign's stored benchmark `benchmarks/75a317c0…-46fa78506dcc/benchmark.json` records `scoring_code_sha256` `e7b4b8583504d17fe59f5ba2d6c21b77516217a5f4d2a98acecf9a11a1c0ff40`, which is the SHA-256 of the canonical JSON of the training code mapping for the campaign spec.
- After Slice 1, an edit to any of the fourteen files is inside the frozen scheme: it changes no identity unless the slice bumps a version, and the guard test of Slice 1 forces the choice. Slice 1 rewrites the hashing in three of them (`reduction.py`, `training.py`, `fit_definition.py`) without changing what they compute. Slices 2, 3, 5, 6 and 7 change none of the fourteen. Slices 4 and 8 change `training.py` only, bump no version and record its new fingerprint.

**Standing requirements** (repeated inside each slice that needs them, because only a slice's own sections reach its Developer and reviewers). Lean is a requirement: each slice adds only the tests its acceptance needs, no speculative abstraction and no new document beyond what it says. Code comments, docstrings, tests and any text outside `docs/dev/` follow `docs/STYLE-GUIDE.md` and never carry a campaign label (a `D`, `W`, `T` or `E` number, "finding N") or cite `docs/dev/`. Python is formatted with black and isort at line length 100. Markdown prose is not hard-wrapped.

**How to run one bench test file** (from the repository root, with the virtual environment the Makefile prefers as `CONVERTER_PYTHON`): `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_<name>.py'`. The suite runner behind `make tests-bench` takes a directory only. Verified for `test_environment.py` (16 tests, 2 s). The full suite is `make tests-bench` (about 9 minutes; delegate it to a subagent that captures the log and returns a pass/fail summary, per `AGENTS.md`).

### Plan decisions

These are the points where the code and the review leave room for judgement, each confirmed at the gate and written into its slice as the contract; changing one means editing that slice before the run.

- **A. A guard on the frozen files (Slice 1).** Freezing digests alone leaves "a behavioural change requires a bump" as a convention. The slice adds a test that fails when any of the fourteen files changes behaviour without the table being touched, using a fingerprint that ignores docstrings, comments and formatting. The alternative is a table with no guard, which is smaller and would let an unbumped behavioural change through silently.
- **B. WB1 binds a row to the run the current spec would plan, apart from the executable and inputs hashes (Slice 4).** Those two hashes are taken from the stored record itself. Binding to the current executable and inputs as well would make `emulate` require a built `./mimic` and the trees, and would exclude every row of the campaign store as soon as `./mimic` is rebuilt on the merged tree, until the adoption step of the second plan exists. A record whose `key_fields` lacks the run file's fields is not checked, as `training_data` already treats one with none for the executable: only the suite's hand-written fixtures write such a record (empty, or `executable_sha256` alone, with made-up keys), and a test asserts that every record `run` writes carries every planned field. The limit is accepted: a stored record hand-edited down to that shape would pass unchecked, but the store never writes one (every one of the campaign store's 22,272 records is version 2 with all nine key fields, scanned read-only at the gate), and hand-editing a store is outside its contract; refusing such records in production would mean rewriting the fixtures of two test files with real planned keys, for no case the store can produce. Two departures from section 13 are deliberate. The binding lives in `training.training_data`, not in `multi_emulator.py` or `store.py`, because it is the one function all four callers reach (`emulate`, `region` and the two validation paths), and the review kept it out of `training.py` only for the identity cost that Slice 1 removes. And the rebuilt-executable half of the manual's promise waits for the second plan's adoption step: until then a store's runs of two executables are not combined, `emulate` says so and names a new store as the remedy, and the README row says the same.
- **C. WB2's stop rule (Slice 6).** The retained chain must be at least 50 autocorrelation times and the maximum split R-hat at most 1.1, an unavailable R-hat counting as a shortfall. The default step cap rises to 300,000: the first half of the steps is burned, so 50 τ retained is 100 τ in all, and the campaign's two stored chains (largest ensemble-centred τ about 1,722 and 2,657 steps) need about 172,000 and 266,000. At the cap a posterior costs about 3 hours and holds about 1.9 GB of chain in memory; a chain stops as soon as it converges, so only one that needs the length pays for it. Checks are spaced geometrically, since each re-analyses the whole retained chain; stored draws are thinned to at most 30,000 steps. No new command-line flag. The 1.1 threshold is a guard against walkers that never mix, not a precision claim; the re-analysis that follows this plan shows what real chains reach, and tightening it is a settings change, not a format change.
- **D. WB4's run-time inputs (Slice 8).** The inputs are the simulation package's `simulation_info.yaml`, hashed by its parsed content so an edit to a comment or the layout refuses nothing, and the model package's data files, hashed by their bytes; a template that points `simulation.config` at another file is refused, since the bench reads only the package's own; a stored run with no record of them (every run now in the campaign store) is reused as today and never stamped retroactively; a record that differs refuses reuse as a failed key and the run command never re-runs it by itself.
- **E. Scope notes.** Slice 2 also corrects "about 5 minutes" in `CHANGELOG.md`, a fifth place the review's list of four does not name. Six of the eight slices are elevated risk (each lists a risky surface); the owner may take Slice 7 (a narrowed destructive path, one file) or Slice 6 (a stop rule on a finished estimator) off the independent-review list at the gate if the cost is not wanted, by editing their `Risky surfaces touched` line to `none`. The gate kept both elevated: Slice 7 narrows the store's one destructive path. Slices 2 and 3 change only text, so they run the checks their Validation Plans name and no test suite.

## Implementation Profiles

- Recommended for Mode B: run the slices in plan order, each in a fresh Developer session with the seat in its `Recommended Developer` line. Slices 1, 5 and 8 are the ones where a wrong reading is costly.
- Recommended for a Mode A run: checkpointed, one slice per chat, in plan order.
- No batches: every slice crosses either a risky surface or a different one from its neighbours, and each must be independently gateable.

| Slice | Item | Difficulty | Elevated | Recommended Developer |
|---|---|---|---|---|
| 1 | WA3 | hard | yes (audit required) | `claude-opus-5-5`, high |
| 2 | WA4 | easy | no | `claude-haiku-5-5`, medium |
| 3 | WA6 | easy | no | `claude-sonnet-5-5`, medium |
| 4 | WB1 | moderate | yes | `claude-sonnet-5-5`, high |
| 5 | WB2, estimator | hard | yes | `claude-opus-5-5`, high |
| 6 | WB2, stop rule | moderate | yes | `claude-opus-5-5`, medium |
| 7 | WB3 | easy | yes | `claude-sonnet-5-5`, medium |
| 8 | WB4 | hard | yes (audit required) | `claude-opus-5-5`, high |

---

## Slice 1: Freeze the identity digests as a version table (WA3)

### Intended Change
- Today the reducer-set, training and fit-definition identities hash the bytes of fourteen source files at run time, so a one-character docstring edit to any of them, or an unrelated edit to Mimic's plot reader, changes an identity and orphans every stored run, emulator, region and benchmark. Replace that with an explicit, frozen table that the three identity functions read instead of the files.
- Add `bench/mimic-bench/mimic_bench/code_versions.py` with one table of fourteen rows and one integer version per identity in a mapping named `CODE_VERSIONS` (keys `reducer_set`, `training`, `fit`), all `1`. A row holds: the file's repository-relative path; the label each identity's code mapping uses for it; **the file's SHA-256 as the campaign's stored identities carry it today, written as a constant and never computed at run time**; and the file's source fingerprint (below). The constants are the SHA-256 of each file's bytes at `df0177cd` (`git show df0177cd:<path> | shasum -a 256`), and they are these:

| Label in the code mapping | Path | Identity | SHA-256 at `df0177cd` |
|---|---|---|---|
| `reducers.py` | `bench/mimic-bench/mimic_bench/reducers.py` | reducer set | `2546df5816ad400b84df5c3bdc065fb093d3e04c7ecb3365df8bb983152d616f` |
| `reduction.py` | `bench/mimic-bench/mimic_bench/reduction.py` | reducer set | `2964f9c111e7b15f2ed0e82a7518c0a1ff2819553983bc9164a230c39ae8e388` |
| `statistics.py` | `bench/mimic-bench/mimic_bench/statistics.py` | reducer set | `e6eaf588bfd3a8962cba65a85e82fe8a086b74652effd5ad65d9c8b43b6f8949` |
| `mimic_observations.py` | `observations/mimic_observations.py` | reducer set | `8a3e9946270c913d98d0ca2dd0844f5abf7d90089c139806f1b99d9bb58f65b2` |
| `statistic_kinds.py` | `bench/mimic-bench/mimic_bench/statistic_kinds.py` | reducer set | `63b63b3601a4d3b2a905f3a5d25d429d7740da1e0f7bef47817acdeb6f3929e9` |
| `extensions.py` | `bench/mimic-bench/mimic_bench/extensions.py` | reducer set | `ac22585be1bcbe87bdc556fb27cdf75895041d0e6217de40487835f659778e34` |
| `mimic:hdf5_reader.py` | `plot/mimic-plot/hdf5_reader.py` | reducer set | `6615ddb38a2aeca6ad35d5a1979b93d74c269b8e92cea9000538fb33499a0d51` |
| `mimic:output_schema.py` | `plot/mimic-plot/output_schema.py` | reducer set | `a17dbb1015c0948c7ba227d57ebf3b716e45410e80d47dacab10ed83e0de308b` |
| `statistic_columns.py` | `bench/mimic-bench/mimic_bench/statistic_columns.py` | training | `3f6634d600470822d2313bd257e18a57bafbf1ca2e6d50153e22ebb9974ba356` |
| `training.py` | `bench/mimic-bench/mimic_bench/training.py` | training | `1f7994d11e45a58eff359f9489ff79a26f2257e67e6d0050e2a0587ee173b04e` |
| `component_contracts.py` | `bench/mimic-bench/mimic_bench/component_contracts.py` | training and fit | `74b040b19b9e03416e1dc2d37efb790f51a92e44fe8afd3ca620eba47053e072` |
| `fit_definition.py` | `bench/mimic-bench/mimic_bench/fit_definition.py` | fit | `7b23d20fbc9a4b230facbf0ee202d6e9647c9906f4e55a6e3e85b57d95770492` |
| `target_kinds.py` | `bench/mimic-bench/mimic_bench/target_kinds.py` | fit | `650e34665bc16060e2680a14b0ccdbc5574a8fa4af4f4a0db50c60a7396f0b31` |
| `error_models.py` | `bench/mimic-bench/mimic_bench/error_models.py` | fit | `a107bac0ce509f809676694dc734005f1b8dc3bb71755ad505f792be65bb25c6` |

- Why a constant reproduces today's identities exactly: each identity hashes the canonical JSON of a document whose `code` mapping holds those per-file digests under those labels. The frozen function returns the same mapping, with the same keys and values, so the document and its SHA-256 are byte-identical. Version 1 adds no key. Version `n` greater than 1 adds one key, `code_version` with the text of `n`, to that identity's mapping, so a bump changes that identity and every identity that embeds it: bumping `reducer_set` also changes `training` (it embeds the reducer-set identity), `training` changes only the training identity and `fit` only the fit identity. Extension files (a spec's own files that register a statistic kind, column transform, target kind, target function or error model) are not among the fourteen and stay hashed live under the keys each identity uses for them today: `extension:<path>` in the reducer-set and training mappings, the bare repository-relative path in the fit identity's.
- The three identity functions read the table and never the files: `reduction.code_sha256` (the reducer-set identity), `training.code_sha256` and `training._code_sha256` (the training identity and the scoring-code digest built from it) and `fit_definition._files_and_code` (the fit identity). Remove the three `CODE_FILES` mappings, which the table replaces. Keep every public signature: an argument that becomes unused (the `helpers` argument of `reducer_set_identity` and `reduction.code_sha256`) stays and is documented as unused, since removing it is later cleanup. Mimic's helpers are still loaded, imported and hashed live for the run store's "an input changed during the command" check (`store.prepare_inputs`, `store.changed_store_inputs`); that check is not an identity and is not touched.
- The rule for a bump, stated in the module docstring: bump a version when an edit to a listed file would give a different stored reduction, column or score, or a different identity document, for the same inputs; a docstring, comment, formatting or behaviour-neutral refactor edit bumps nothing.
- The guard: freezing digests alone would leave "a behavioural change requires a bump" as a convention only, so a test recomputes each row's source fingerprint from the file now in the repository and fails, naming the file, the identities that use it and the two remedies, when it differs from the recorded one. The remedies are: bump the affected version or versions and record the new fingerprint, or, when the edit is not behavioural, record the new fingerprint only. The fingerprint is the SHA-256 of `ast.unparse` of the parsed source after removing every bare string-expression statement (docstrings and attribute docstrings; comments never enter the syntax tree). A planner probe of this algorithm gave identical values for all fourteen files at `df0177cd` under Python 3.12.9, 3.13.2 and 3.14.6; the Developer repeats it on every interpreter available and records the result (CI runs Python 3.12 and would show a difference). The recorded fingerprints are those of the files as they stand after this slice, since the slice itself edits three of them.
- The golden outputs. The fingerprint forces any change to a listed file's code to be recorded in `code_versions.py`, but it cannot tell a behavioural change from a neutral one, and a fingerprint refreshed alone would let an unbumped behavioural change through. So one table-driven test pins, per identity and version, the SHA-256 of a canonical output on in-repo fixtures: for the reducer set, the reductions `reduce_run` gives for the suite's fixed fake-Mimic run; for training, the `TrainingData` inputs and outputs of a small fixture store; for the fit, what the fit's own files compute from a fit definition (each masked column's observed value and sigma, as the fit identity's document holds them), not a score, since scoring is in `benchmark.py` and reads the training transform, outside the fit identity. Values are rounded to 12 significant digits before hashing, so a digest holds on every platform CI runs. The test asserts each identity's output against the entry for its current version in a `GOLDEN_OUTPUTS` table in the test; an entry, once recorded, is never edited: an edit that moves an output bumps the version and adds the next entry. Neither mechanism proves an edit neutral where the fixtures do not reach; that stays the reviewer's judgement, under the bump rule.
- `bench/mimic-bench/mimic_bench/environment.py` `_bench`: run the provenance `git status` as `git -C <dir> --no-optional-locks status --porcelain --untracked-files=all -- .` (the global option precedes the subcommand), so recording provenance can never rewrite the index.
- Documentation made false by the change is corrected in the same slice: the `README.md` of the bench, *What invalidates what* (the reducer-set, training and fit rows currently say an edit to a listed file changes an identity) and *Module map* (add `code_versions.py`); the module docstrings of `reduction.py`, `training.py` and `fit_definition.py` and the docstrings of `Reduction.code` and `TrainingData.code`; any statement in `docs/DEVELOPER-GUIDE.md` that says the same. The extension-file statements stay, they remain true.
- Tests that edit a hashed file's bytes and expect an identity to move are rewritten to bump a version instead and assert which identities move: `test_reduction.py` (`test_code_file_changes_change_it`), `test_extensions.py` (`test_statistic_kinds_and_extensions_are_hashed`), `test_training.py` (`test_statistic_columns_changes_the_training_identity_only`), and any assertion that names `CODE_FILES`. Extension-file tests are unchanged.

### Acceptance Criteria
- [ ] On `bench/mimic-bench/specs/sage16-calibration.yaml`, `reducer_set_identity(spec, load_mimic_helpers(<repo root>))` is exactly `3e915d45ec500d596516ea4b0247882f0140e655cda7f4c20ad429c68302171d`, asserted by a test whose expected value is that literal and whose inputs are only files in the repository.
- [ ] The fit-definition identity of `bench/mimic-bench/specs/sage16-fit-core.yaml` loaded against that spec is exactly `75a317c04005518a60a55f61d1b9c15fb5d4f7ce765dfc2e0880bf211ebdc340` (the value in `bench/calibrations/sage16-fit-core-ss10.yaml`), asserted likewise.
- [ ] For that spec, `training.code_sha256` returns exactly the three digests of the table's training rows (`statistic_columns.py`, `training.py`, `component_contracts.py`) and nothing else, which are the digests recorded under `training.code` in `emulator.json` of emulators `efd7fd09414414a6c7c88d8d8dca18e2a2b47e9ac9e4dbb7d08e153c6631194c`, `8b1333613eb0fc488e27a59f6a2dfea9c28f561b1fa838cb6e80d8e5fbb7edc3` and `cf4059756003b97d647fe1d6f4505ced43ab20f9da8f0f7417b138fe2dc894fe`; and `training_identity(<the reducer-set identity above>, <that mapping>, "0" * 64)` is exactly `c328542624df749559c6bc666359c21ae17ab2871ac4082dd3ff8a7a75fb4592` (the planner computed this from the unmodified code at `df0177cd`; the Developer first reproduces it on the unmodified tree and only then edits). The reducer-set identity and the code mapping are the only code-dependent inputs of a training identity, so the three recorded training identities recompute unchanged: `77e2dcb26aec25467efdbdd1984d98e22dc340d6ddc61d11ec5f6bbee14208bf` for emulator `efd7fd09…` (set `design`), `c407f9dc12caae7b1990da5eba008d000ebcfbef68d794422934bded6d382a07` for `8b133361…` (sets `design`, `t5-ss10-w1`) and `13d1d18c07ac0108f0b3abf37a9a776956b985680a16754d08e835824de14b53` for `cf405975…` (sets `design`, `t5-ss50-w1`), the recorded values in each emulator's `emulator.json`.
- [ ] `scoring_code_sha256(spec, fit)` (`bench/mimic-bench/mimic_bench/benchmark.py`) for the campaign spec and the `sage16-fit-core` fit is exactly `e7b4b8583504d17fe59f5ba2d6c21b77516217a5f4d2a98acecf9a11a1c0ff40` (the value recorded in the campaign's stored benchmark `benchmarks/75a317c04005518a60a55f61d1b9c15fb5d4f7ce765dfc2e0880bf211ebdc340-46fa78506dcc/benchmark.json`), asserted likewise.
- [ ] The reducer-set code mapping that `reduce_run` records (`Reduction.code`) has the same eight keys and values as before: the table's eight reducer-set rows under their labels.
- [ ] The table holds all fourteen files, every row's path exists in the repository, and each constant equals the SHA-256 of that path's bytes at `df0177cd` (checked once by the Developer with `git show` and recorded in `validation.md`, not by the committed tests).
- [ ] The golden-output test holds one literal per identity at version 1; a behavioural change to a listed file (a reducer's constant, the training transform, and an error model's or target kind's conversion, in turn, patched in the test) fails it for that identity, and it passes again once the version is bumped and the next entry added; it passes on Linux CI as on macOS.
- [ ] The guard fails, with a message naming the file, the identities that use it and both remedies, on a copy of a hashed file whose behaviour is changed (a constant altered), and passes on a copy whose docstring, comment and layout are changed; both are tests (a known-bad and a known-good control for the fingerprint).
- [ ] Setting the `reducer_set` version to 2 changes the reducer-set and training identities and not the fit identity; `training` to 2 changes only the training identity; `fit` to 2 changes only the fit identity; version 1 adds no key to any mapping. A test patches the versions and asserts exactly this.
- [ ] No identity function reads any of the fourteen files; `CODE_FILES` no longer exists in `reduction.py`, `training.py` or `fit_definition.py`; extension files are still hashed live under their present keys, and the fit identity of the shipped extension-backed fit (`sham-fit.yaml` against `sham-calibration.yaml`, as `test_second_packages.py` loads them) is the value the unmodified code gives (recorded before editing, asserted as a literal after).
- [ ] The provenance `git status` is run with `--no-optional-locks` placed before the subcommand, and `test_environment.py` asserts it.
- [ ] The bench README's *What invalidates what* and *Module map* describe the version table and its bump rule, and no statement in the bench README, `docs/DEVELOPER-GUIDE.md` or the three modules' docstrings says that editing the bytes of one of the fourteen files changes an identity (the Developer's grep is in `validation.md`).
- [ ] If the campaign store is mounted, a read-only script run before and after the change prints identical values for: the reducer-set and fit identities; and `training_data(spec, spec.store, ["design"]).identity`, which must equal `77e2dcb26aec25467efdbdd1984d98e22dc340d6ddc61d11ec5f6bbee14208bf` (the planner ran exactly this read-only against the store on the unmodified `df0177cd` code: it returned that identity, 1,280 rows and no exclusion, in about 80 s). If it is not mounted, `validation.md` says so.
- [ ] No text outside `docs/dev/` added by the slice cites `docs/dev/`, a campaign label or a finding number (grep on the diff, recorded).
- Inputs: not numerical; no input domain to declare.
- Behaviour that must not change: every stored artifact's bytes and every identity or key currently recorded (run keys, `GOLDEN_KEYS`, benchmark and rescore settings hashes, the scoring-code digest); the live hashing of extension files; the set of statistics and columns any function computes.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/code_versions.py` (new file)
  - `bench/mimic-bench/mimic_bench/reduction.py`
  - `bench/mimic-bench/mimic_bench/training.py`
  - `bench/mimic-bench/mimic_bench/fit_definition.py`
  - `bench/mimic-bench/mimic_bench/environment.py`
  - `bench/mimic-bench/tests/test_code_versions.py` (new file)
  - `bench/mimic-bench/tests/test_reduction.py`
  - `bench/mimic-bench/tests/test_extensions.py`
  - `bench/mimic-bench/tests/test_training.py`
  - `bench/mimic-bench/tests/test_environment.py`
  - `bench/mimic-bench/README.md`
  - `docs/DEVELOPER-GUIDE.md`
- Functions/classes/components allowed to change: `reduction.CODE_FILES` (removed), `reduction.code_sha256`, `training.CODE_FILES` (removed), `training.code_sha256`, `training._code_sha256`, `fit_definition.CODE_FILES` (removed), `fit_definition._files_and_code`, `environment._bench`, the module and attribute docstrings that describe the hashing, and the new module.
- Tests allowed or expected to change: the new `test_code_versions.py` (the golden identities, the guard and its controls, the bump control); the named tests in `test_reduction.py`, `test_extensions.py` and `test_training.py`; the `TestGitState` test in `test_environment.py`.

### Explicit Non-Goals
- Taking `mimic_observations.py`, `hdf5_reader.py` or `output_schema.py` out of the reducer-set identity: that is a later, deliberate version bump.
- Any change to what a file computes. The only edits to the fourteen files are the removals and rewrites above, in `reduction.py`, `training.py` and `fit_definition.py`, with no behaviour change.
- The executable's identity, the run key, `store.py`, any change to extension-file hashing, and the live hashing of the observation tables and sidecars that the fit identity records (they are data, not code).
- A command, flag or script for bumping versions, and any tooling beyond the table and its guard test.
- Docstring clean-up of the hashed files beyond the statements about hashing; no `CHANGELOG.md` entry; no edit to `docs/VISION.md`.
- Writing to the campaign store, the campaign binary, the dossier or `/Volumes/`.

### Risk Flags
- Risky surfaces touched: persistence and identity (the stored identities of the 22,272 stored runs, three emulators, the stored benchmark and `bench/calibrations/`; a mistake silently orphans them)
- Approval needed before implementation: no
- Independent audit required: yes
- Difficulty: hard
- Recommended Developer: `claude-opus-5-5`, high effort (identity-critical, and the reviewers are independent by plan)
- Platform note for the reviewers: the reducer-set definition holds model-space bin edges computed with floating-point logarithms, so a golden identity could in principle differ by platform. The gate checked it: at `df0177cd` the reducer-set identity `3e915d45…` and the fit identity `75a317c0…` compute exactly on macOS arm64 and on Linux x86_64 (Python 3.12, the pinned requirements). The test still asserts the code mapping separately from the identity, so a failure localises.

### Validation Plan
- Tests to add/update: `test_code_versions.py` (new) with the three golden identities, the training-code mapping and synthetic training identity, the scoring-code digest, the table's completeness, the guard with its known-good and known-bad controls, the golden-output table, and the version-bump control; the rewrites listed above. Expected values are literals, never computed by the code under test: those this plan gives are copied from it; the golden outputs and the `sham` fit identity, which it does not give, are computed from the unmodified tree before any edit, recorded in `validation.md`, and only then written into the test.
- Commands to run: each of `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_code_versions.py'` and the same with `-p` set to `test_reduction.py`, `test_extensions.py`, `test_training.py`, `test_fit_definition.py` and `test_environment.py`; `mimic_venv/bin/python3 -m black --check` and `mimic_venv/bin/python3 -m isort --check-only` on the changed Python files; `make check-docs`; `make tests-bench` (delegated, about 9 minutes, `./mimic` built so no with-Mimic class skips).
- Lint (differential, via the `lint` skill): required.
- Manual checks: before editing, record the four golden values from the unmodified tree; after, the same, with the `sham` fit identity; the Python-version probe of the fingerprint; the optional read-only store check of that criterion (about 80 s for set `design`; it reads every record, writes nothing and takes no lock).

### Rollback Path
- Revert the slice's commit. No stored artifact is written by the slice, and the identities after a revert are those of the files, which is what they were before.

---

## Slice 2: The Makefile's bench text and the test time (WA4)

### Intended Change
- Replace the `tests-bench` help line at `Makefile:520` (inside `help`) with the text below, keeping the recipe line's leading tab:

```make
	@echo "  make tests-bench        - Run the bench self-tests (manual, ~9 min; the three test classes that run ./mimic need it built for sage16 on mini-millennium with the mini-millennium trees and otherwise skip; not run by make tests)"
```

- Replace the five comment lines above the `tests-bench:` target (`Makefile:827-831`, beginning `# Bench self-tests: stdlib-unittest suite for bench/mimic-bench/` and ending `# built ./mimic and the mini-millennium trees, and skip with a stated reason without them.`) with these six:

```make
# Bench self-tests: stdlib-unittest suite for bench/mimic-bench/ (calibrating a model package
# against observations through Mimic's run-file interface). Independent of MODEL/SIMULATION.
# Manual, about 9 minutes: `make tests` does not run it; CI does. Like the converter suite it
# needs the venv stack (numpy, scipy, h5py, PyYAML, matplotlib, scikit-learn), so it reuses
# CONVERTER_PYTHON. The three test classes that run ./mimic need it built for sage16 on
# mini-millennium, with the mini-millennium trees, and skip with a stated reason without them.
```

- Say "about 9 min" where the bench suite's time is stated, in four other places: `AGENTS.md` (the `make tests-bench` line of the command cheat-sheet, `~5 min`), `docs/DEVELOPER-GUIDE.md` (Testing, `takes about 5 min`), `.agents/skills/mimic-validation-and-qa/SKILL.md` (the Bench row, `~5 min`) and `.agents/skills/mimic-change-control/SKILL.md` (the Bench row, `~5 min`); and in a fifth place not named in the programme's original list of four, the `make tests-bench` entry of `CHANGELOG.md`'s *Unreleased* section (`about 5 minutes`). Change only the time, and only where it is the bench suite's.

### Acceptance Criteria
- [ ] `make help` prints the new `tests-bench` line exactly as above, and the recipe of `tests-bench` is unchanged (`git diff` shows only the help line and the comment block changed in the `Makefile`).
- [ ] The comment block above `tests-bench:` is the six lines above, byte for byte.
- [ ] `AGENTS.md`, `docs/DEVELOPER-GUIDE.md`, the two skill files and `CHANGELOG.md` each state about 9 minutes for the bench suite, and nothing else in them changed.
- [ ] No "~5 min", "about 5 min" or "capture tests" remains for the bench in the repository's tracked files outside `docs/dev/` (a grep, recorded; `docs/dev/` is out of scope).
- [ ] `make check-docs` exits 0.
- [ ] No text added by the slice cites `docs/dev/`, a campaign label or a finding number.
- Inputs: none.
- Behaviour that must not change: every make target's behaviour; `make tests` still does not run the bench suite.

### Authorized Surface
- Files allowed to change:
  - `Makefile`
  - `AGENTS.md`
  - `docs/DEVELOPER-GUIDE.md`
  - `.agents/skills/mimic-validation-and-qa/SKILL.md`
  - `.agents/skills/mimic-change-control/SKILL.md`
  - `CHANGELOG.md`
- Functions/classes/components allowed to change: the `help` target's `tests-bench` line and the comment block above the `tests-bench` target in the `Makefile`; the five sentences named above.
- Tests allowed or expected to change: none.

### Explicit Non-Goals
- Any change to a Makefile recipe line other than the `help` target's one `tests-bench` `@echo` line, or to a variable, dependency, other target or `CONVERTER_PYTHON`; the `tests-bench` recipe is unchanged.
- Any change to the converter suite's stated time, to `.github/workflows/ci.yml` or to `docs/dev/`.
- Any other edit to the five documents.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Authorisation note: the `Makefile` was the owner's hand edit during the campaign (it was a protected path of the campaign's policy). The owner has since authorised this run to make this one edit: the record of the owner's decisions on the programme (`docs/dev/CALIBRATION-CAMPAIGN-REVIEW.md`, section 13) says the owner's acts in phase A, the `Makefile` edit of this item included, are done by the session on that word. The edit is help and comment text only, so no recipe changes.
- Difficulty: easy
- Recommended Developer: `claude-haiku-5-5`, medium effort (paste-ready text; use `claude-sonnet-5-5` if the Makefile's leading tab is mishandled)

### Validation Plan
- Tests to add/update: none.
- Commands to run: `make help | grep tests-bench`; `make -n tests-bench` (the recipe parses and is unchanged); `grep -rn -e '~5 min' -e 'about 5 min' -e 'capture tests' .` restricted to tracked files outside `docs/dev/`; `make check-docs`. No test suite: the slice changes help and comment text and Markdown, which no test reads.
- Lint (differential, via the `lint` skill): run it; the slice changes only a Makefile and Markdown, so record any unavailable coverage.
- Manual checks: read `make help` output in full once.

### Rollback Path
- Revert the slice's commit.

---

## Slice 3: The bench's vision into the bench (WA6)

### Intended Change
- Create `bench/mimic-bench/VISION.md`: a title, a one-line **Purpose** statement (as `docs/STYLE-GUIDE.md` asks of major documents), then the five parts of the bench's standing vision as sections: *Vision statement*, *How it is used*, *The boundary*, *Principles* (seven, numbered, each naming the principle of `docs/VISION.md` it follows) and *What it is not*. The source text is the subsection **The Bench: Vision** of `docs/dev/CALIBRATION-CAMPAIGN-REVIEW.md`, from `### Vision statement` to the end of `### What it is not`, without the italic preamble above it (which refers to that review). Copy it faithfully; the only changes are the headings' levels, the one wording change below, and the note below.
- One wording change, the owner's decision on store sharing: principle 6's last sentence ("A store can be shared between campaigns, branches and machines wherever the model's output is shown to be the same.") becomes: a store can be shared between campaigns and branches, and between machines of one platform; across platforms only where the model's output is shown to be the same, and until it is shown, sharing is same-platform.
- Add a short closing section, *What the bench does not yet deliver*, marked as temporary, that says which principles the bench is still being brought to. Each statement must be true of the repository when the slice lands, and the Developer checks each against the files and records the check in `validation.md`. The statements: (1) principle 3, the observation tables' sidecars do not all yet state their conventions (units, h power, IMF, what the errors mean) where their sources do, and the `sage16` ranges file gives one placeholder reason for most parameters; (2) principle 5, the cost of a question is not yet known before it is paid, the store rewrites its manifest after every finished run, and the tool still carries code and formats nothing uses; (3) principle 6, a store is shared between machines only where the output is shown to be the same, the executable is still a hash of one binary so a rebuilt `./mimic` does not reuse a store, and the shipped specs name one machine's store by absolute path; (4) principle 7, the criterion an emulator must pass is declared outside the product, and the planted-truth control, prediction over a region and comparison of calibrations are not yet commands. Identities by explicit version are delivered by the previous slices and so are not in the note.
- In `bench/mimic-bench/README.md`, add one sentence in the opening, before `## Contents`, linking to `VISION.md` (what the bench is for and the principles it follows), and one bullet for `VISION.md` in the README's *Documentation Directory*.
- Nothing outside `docs/dev/` may cite `docs/dev/` or carry a campaign label: the new file and the README edit contain no `D`, `W`, `T` or `E` number, no "finding N", no work-item name and no path under `docs/dev/`. `docs/VISION.md` is not edited (the matching line in its documentation directory is the owner's edit).

### Acceptance Criteria
- [ ] `bench/mimic-bench/VISION.md` exists and carries the five parts of the vision, each with its principles and lists intact, with the wording change to principle 6 and the closing section, and nothing else added or removed from the source text.
- [ ] The principle numbers and the `docs/VISION.md` principle numbers the vision cites are those of the current files (principles 1 to 7 of `docs/VISION.md` exist with the cited meanings).
- [ ] The closing section is present, says it is temporary, and each of its four statements is true of the repository at the slice's head (the Developer's check per statement is in `validation.md`).
- [ ] `bench/mimic-bench/README.md` links to `VISION.md` from its opening and lists it in the *Documentation Directory*; no other README text changed.
- [ ] `make check-docs` exits 0 (links and anchors resolve).
- [ ] `grep` over the two changed files for `docs/dev`, `finding [0-9]` (the vision's own "finding out" and "findings" are not labels), `WA`, `WB`, ` D[0-9]`, ` T[0-9]`, ` E[0-9]` and `work item` finds nothing.
- [ ] `docs/VISION.md` is unchanged.
- Inputs: none.
- Behaviour that must not change: every other document; the identities (no file in the code table of `code_versions.py` is touched).

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/VISION.md` (new file)
  - `bench/mimic-bench/README.md`
- Functions/classes/components allowed to change: the README's opening and its *Documentation Directory* list only.
- Tests allowed or expected to change: none.

### Explicit Non-Goals
- Editing `docs/VISION.md`, `AGENTS.md` or any guide to point at the new file.
- Rewording the vision beyond the change above, or adding commentary, history or a changelog to it.
- Any code or test change.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: easy
- Recommended Developer: `claude-sonnet-5-5`, medium effort (a faithful copy plus one rewording and four statements to verify; the reference rule is the thing to get right)

### Validation Plan
- Tests to add/update: none.
- Commands to run: `make check-docs`; the grep of the last criterion; `git diff --stat` shows two files. No test suite: Markdown only.
- Lint (differential, via the `lint` skill): run it; the slice changes only Markdown, so record any unavailable coverage.
- Manual checks: read `VISION.md` end to end against the source subsection once.

### Rollback Path
- Revert the slice's commit.

---

## Slice 4: Training binds each design row to the run the current spec plans (WB1)

### Intended Change
- Today `training.training_data` binds a design row to every stored run whose record lists the row (`training._row_keys` reads `(set, row id)` from each record), never checking that the run is the one the current spec and template would plan. After a held template parameter changes with no re-run, `emulate` silently trains on every old run; after a partial re-run the failed row trains on its old run and the re-run row is excluded as "several usable stored runs".
- A stored run is usable for a row only if its record's `key_fields` are the ones the current spec, run-file template and design row would give, apart from `executable_sha256` and `inputs_sha256`, which are taken from the record itself (binding them to the current executable and inputs as well would make `emulate` need a built `./mimic` and the trees, and would exclude every row of the campaign store once `./mimic` is rebuilt on the merged tree). Implement that as one function in `bench/mimic-bench/mimic_bench/store.py` that rebuilds the key fields the way `plan_runs` and `rescore.incompatibility` do (`build_calibration_run_file`, `key_fields`, `run_key`), compares them with the record's, and returns the names of the differing fields (empty when the run is what the plan gives, and the record's key equals `run_key` of the rebuilt fields). `rescore.incompatibility` calls the shared comparison for the fields the two have in common, so there is one comparison.
- `training_data` uses it: a stale record is not usable for its row, so it neither trains nor counts toward "several usable runs". A row all of whose listed runs are stale is excluded with a new reason that names the differing key fields (for example `run_file_sha256, parameters`). When several usable runs still list a row (as happens when a rebuilt executable has re-run it), the row is excluded as today, the reason names the key fields in which they differ (`executable_sha256`), and the refusal's remedy says that runs of two executables are not combined and that the remedy is a new store, not new runs; combining them is the executable-adoption step of the second plan, which this slice does not anticipate. A record whose `key_fields` lacks the run file's fields is not checked, as `training_data` already treats one with none for the executable: only the suite's hand-written fixtures write such a record (`common.write_store_run`, whose `key_fields` is empty or `executable_sha256` alone, under made-up keys, as `TestOneExecutable` and `test_validation.py` use it), and they stay as they are. The store writes every field, and a test asserts that every record `run` writes carries every field the plan gives, so the unchecked shape cannot arise from the store. The template is read once per call, with the store's own `parse_template` and `check_calibration_template`.
- `training.py` is one of the fourteen frozen files. This change alters which stored runs are accepted, not what any accepted run computes, so no version is bumped; the slice records the new fingerprint of `training.py` in `code_versions.py` and nothing else there.
- The bench README's *What invalidates what* row for a changed template, switch or held parameter says that `emulate` (its validation included) and `region`, which call `training_data`, now exclude rows whose stored run is not the one the spec plans, naming why; and its row for a rebuilt `./mimic` says what the bench does: new runs are needed and, until executables can be adopted, they go in a new store, since `emulate` does not combine runs of two executables.

### Acceptance Criteria
- [ ] After a held template parameter is changed with no re-run, `training_data` for a set whose rows were all run under the old template refuses, with a `TrainingError` that names the stale key fields; through `emulate` it exits 1 with that message. (The bench manual promises that new runs are all a changed template needs.)
- [ ] After a partial re-run, the re-run rows train on their new runs, a row that was not re-run is excluded with the stale reason naming `run_file_sha256` (or the other differing fields), and no row is excluded as "several usable stored runs" on account of an old run.
- [ ] On a store whose every record is what the current spec plans, no row is excluded and the `TrainingData` (rows, values, executable, `identity`) is identical to what the unmodified code returns on the same fixture store (the Developer records the unmodified result once, before editing, and the test compares against those literals).
- [ ] When two usable runs of different executables list one row, the exclusion reason names `executable_sha256` among the differing fields and its remedy names a new store, not new runs.
- [ ] A record whose `key_fields` lacks the run file's fields (empty, or `executable_sha256` alone) is not checked, as today, and the existing fixtures that write one, in `test_training.py` and `test_validation.py`, pass unchanged; every record a `run` writes carries every field the plan gives (a test); a stale record is never silently used.
- [ ] `CODE_VERSIONS` in `code_versions.py` is unchanged, the only edit there is the new fingerprint of `training.py`, and the golden-identity tests of the previous slice still pass.
- [ ] If the campaign store is mounted, `training_data(spec, spec.store, ["design"])` on the campaign spec, run read-only, excludes no row for staleness and returns `identity` `77e2dcb26aec25467efdbdd1984d98e22dc340d6ddc61d11ec5f6bbee14208bf` (the training identity of emulator `efd7fd09414414a6c7c88d8d8dca18e2a2b47e9ac9e4dbb7d08e153c6631194c`); the same for sets `design` and `t5-ss10-w1` (`c407f9dc12caae7b1990da5eba008d000ebcfbef68d794422934bded6d382a07`) and `design` and `t5-ss50-w1` (`13d1d18c07ac0108f0b3abf37a9a776956b985680a16754d08e835824de14b53`). If it is not mounted, `validation.md` says so.
- [ ] No text outside `docs/dev/` added by the slice cites `docs/dev/`, a campaign label or a finding number.
- Inputs: a stored run's `key_fields` as the store writes them (record version 2); a record without them is unchecked.
- Behaviour that must not change: which rows train on a store written by the current bench with an unchanged spec and template; `training_data`'s signature and its `TrainingData`; the run, rescore and region commands' results on a consistent store.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/store.py`
  - `bench/mimic-bench/mimic_bench/training.py`
  - `bench/mimic-bench/mimic_bench/rescore.py`
  - `bench/mimic-bench/mimic_bench/code_versions.py`
  - `bench/mimic-bench/tests/test_training.py`
  - `bench/mimic-bench/tests/test_rescore.py`
  - `bench/mimic-bench/tests/test_store.py`
  - `bench/mimic-bench/tests/common.py`
  - `bench/mimic-bench/README.md`
- Functions/classes/components allowed to change: `store`: a new function that names a record's stale key fields; `training.training_data` and its exclusion reasons (`ExcludedRun` reasons, `_unusable_reason`); `rescore.incompatibility`, made to call the shared comparison; the `training.py` fingerprint row in `code_versions.py`.
- Tests allowed or expected to change: new tests in `test_training.py` (the held-parameter case, the partial re-run, the unchanged store, the executable naming, the unchecked record), written with the suite's fake Mimic and the `run` command or with hand-written records whose `key_fields` come from `plan_runs`, whichever is smaller; `test_store.py` for the test that every record `run` writes carries every planned field; `test_rescore.py` for the shared comparison; `common.py` only for a fixture helper the new tests need.

### Explicit Non-Goals
- Binding rows to the current executable or inputs hash, which needs `./mimic` and the trees to train and would exclude the campaign store's rows after any rebuild; the executable's identity belongs to the second plan.
- Recording or comparing the files Mimic reads at run time (Slice 8).
- Changing `multi_emulator.py`, `region.py`, `validation.py` or any command's interface.
- Version bumps, and any edit to the other thirteen frozen files.
- Writing to the campaign store.

### Risk Flags
- Risky surfaces touched: an identity-hashed file (`training.py`) edited inside the frozen version table, and the choice of which stored runs an emulator trains on
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: `claude-sonnet-5-5`, high effort

### Validation Plan
- Tests to add/update: the new tests above; the existing `TestRowsAndRuns`, `TestOneExecutable` and `TestIdentity` classes pass, unchanged except where they name a reason string the slice adds.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_training.py'` and the same for `test_code_versions.py`, `test_rescore.py`, `test_multi_emulator.py` and `test_store.py`; black and isort checks on the changed Python files; `make check-docs`; `make tests-bench` (delegated, about 9 minutes).
- Lint (differential, via the `lint` skill): required.
- Manual checks: the optional read-only store check (a minute or two per set; reads every record, writes nothing, takes no lock).

### Rollback Path
- Revert the slice's commit; the fingerprint row reverts with it.

---

## Slice 5: The posterior's autocorrelation estimator and split R-hat (WB2, part 1)

### Intended Change
- In `bench/mimic-bench/mimic_bench/posterior.py`, `_walker_acf` centres each walker on its own mean, which is biased low unless a chain is many autocorrelation times long; the stop rule reaches an effective sample size of 1,000 at a retained chain of about 18 estimated τ, where the bias is largest, so the reported ESS is about twice the true one (AR(1) chains of true τ 1,450 stopped "converged" with τ estimated at 0.45 to 0.5 of the truth, in 6 of 6 seeds; on the campaign's own chains an ensemble-centred estimate gave about 490 to 550 where the bench reported 1,000 to 1,140).
- Change the estimator: for each sampled coordinate subtract one mean taken over all walkers and steps (the ensemble mean), and normalise every walker's autocorrelation by the pooled variance (the lag-0 term averaged over walkers), then average over walkers as now. Keep Sokal's automatic window (`WINDOW_C`) and the `Autocorrelation` result type; `tau`, `window`, `window_found`, `ess` keep their meanings.
- Add one pure function `split_rhat(chain)`: each walker's retained sequence is split into two halves and the standard split potential scale reduction factor is computed per coordinate over the resulting sequences, from a chain of shape (steps, walkers, coordinates). A coordinate's value is NaN when the retained chain has fewer than four steps or the within-sequence variance is zero (a walker that never moves); `convergence_json` writes NaN as `null`, so the JSON writer never meets a non-finite value. It is a diagnostic: this slice does not gate on it.
- Add fields to `posterior.json`'s `convergence` block, without changing `FORMAT_VERSION` (2), so every existing posterior stays readable: per parameter `rhat` (the split R-hat) and `chain_taus` (the retained steps divided by τ), and a top-level text field naming the estimator. `convergence_json` writes them; the per-coordinate lines `report_posterior` prints include the split R-hat. No reader may require the new fields.
- Update `posterior.py`'s module docstring (the *Effective sample size* paragraph) and the bench README's description of the ESS estimator to say what is now computed.
- The existing sampler tests whose settings relied on the biased estimate (a chain that "converged" at too few steps) are adjusted by giving the chain the steps the corrected estimate needs, never by loosening a statistical tolerance.

### Acceptance Criteria
- [ ] Control that must pass (a test): for stationary AR(1) walkers with ρ = 0.95 (true τ = 39), 56 walkers, the mean over a fixed set of eight seeds of τ̂ / τ lies within 10% of 1 at a retained length of 18τ (about 700 steps) and again at 100τ (about 3,900 steps). (The planner's probe of this estimator gave means of 0.99 and about 1.02; individual seeds scatter by up to about 14%, which is why the criterion is on the mean.)
- [ ] Control that must fail (a test): the previous per-walker-centred estimator, kept only inside the test as a short reference function, gives a mean τ̂ / τ of 0.8 or less at 18τ on the same chains (the probe gave about 0.63), so the test has power to catch a regression.
- [ ] `split_rhat` known-good: iid walkers give every coordinate's value within 0.01 of 1; known-bad: walkers split into two groups whose means differ by several standard deviations give a value above 1.1 for that coordinate, and a chain whose mean drifts within each walker gives a value above 1.1 (the point of splitting each walker).
- [ ] `split_rhat` on a chain of three steps, and on walkers that never move, gives NaN for the coordinate, recorded as `null` in `posterior.json`.
- [ ] A new `posterior.json` has `format_version` 2, per-parameter `rhat` and `chain_taus` and the estimator field; the same document with the new fields deleted is accepted by every reader that accepts a format-2 posterior today (the benchmark's posterior loader and the report), with unchanged results.
- [ ] The per-coordinate lines printed by `report_posterior` show the split R-hat, and a test asserts it.
- [ ] No change to the sampler's moves, `SamplerSettings`, the stop rule or `DEFAULT_MAX_STEPS` in this slice; `FORMAT_VERSION` is unchanged.
- [ ] Every new or modified test in `test_posterior.py` runs in about 10 seconds or less on the development machine, and the slice records the figures.
- [ ] No change to any of the fourteen frozen files (`posterior.py` is not one), and no text outside `docs/dev/` added by the slice cites `docs/dev/`, a campaign label or a finding number.
- Inputs: chains of shape (steps, walkers, coordinates) with at least 2 steps and finite values; behaviour for fewer steps is unchanged (τ is NaN, as now). A walker that never moves counts as fully correlated, as now: that in-domain case must still be a shortfall.
- Behaviour that must not change: the sampler's draws for a seed; the posterior summaries, intervals and `converged` meaning other than through the corrected τ and ESS; the format version and every field that exists.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/posterior.py`
  - `bench/mimic-bench/tests/test_posterior.py`
  - `bench/mimic-bench/README.md`
- Functions/classes/components allowed to change: `_walker_acf`, `autocorrelation`, the new `split_rhat`, `convergence_json`, `report_posterior`, and the module docstring's *Effective sample size* paragraph.
- Tests allowed or expected to change: the new controls and the posterior-document test in `test_posterior.py`; existing sampler tests only as the last Intended Change bullet says.

### Explicit Non-Goals
- The stop rule, the 50 τ requirement, the R-hat gate, the step cap and thinning (the next slice).
- Re-running any stored posterior, and changing `region`, `benchmark`, `report` or any CLI flag.
- A bump of `FORMAT_VERSION`, or removal or rename of an existing posterior field.
- Any other sampler change.

### Risk Flags
- Risky surfaces touched: persistence (`posterior.json`, additive fields only, format version unchanged); a numerical estimator that every reported ESS rests on
- Approval needed before implementation: no
- Difficulty: hard
- Recommended Developer: `claude-opus-5-5`, high effort

### Validation Plan
- Tests to add/update: the controls and document test above.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_posterior.py'` and the same for `test_region.py` and `test_benchmark.py`; black and isort checks on the changed Python files; `make check-docs`; `make tests-bench` (delegated, about 9 minutes).
- Lint (differential, via the `lint` skill): required.
- Manual checks: none.

### Rollback Path
- Revert the slice's commit; no stored file is written by it.

---

## Slice 6: The posterior's stop rule, step cap and stored draws (WB2, part 2)

### Intended Change
- In `bench/mimic-bench/mimic_bench/posterior.py`, `stretch_sampler` stops at the first check where the ESS of every coordinate reaches its target and the minimum of retained draws is met, so a chain can be declared converged at a retained length of about 18 τ, and there is no between-walker diagnostic: on a two-mode target (masses 0.9 and 0.1) the sampler reports "converged" with half its draws in each mode and no walker ever changing mode.
- Add two conditions to convergence, both constants recorded under `settings` in `posterior.json` and named in a shortfall's reason when unmet: the retained chain is at least `MIN_CHAIN_TAUS` (50) times the largest τ, and the largest split R-hat (Slice 5) is at most `RHAT_MAX` (1.1). `Chain.converged`, the shortfall list and `stopped` follow. No new command-line flag.
- Raise `DEFAULT_MAX_STEPS` from 60,000 to 300,000. `max_steps` counts every step and the first half is burned (`DEFAULT_BURN`), so a retained chain of 50 τ needs 100 τ steps: the campaign's two stored chains, whose largest ensemble-centred τ are about 1,722 and 2,657 steps, need about 172,000 and 266,000, and 300,000 covers τ up to 3,000. The constant's docstring gives that arithmetic. Each check re-analyses the whole retained chain, so checks are spaced geometrically (the next at about 1.25 times the steps of the last, never closer than `chunk`), the factor recorded under `settings`, and a check takes the retained chain without copying it. At the cap the chain in memory is about 1.9 GB (300,000 steps × 56 walkers × 14 coordinates × 8 bytes).
- An unavailable split R-hat (NaN, recorded as `null`) is a shortfall, named as such.
- Store the retained chain thinned to at most 30,000 steps (every k-th; the stored chain and its log-probabilities take the same steps), so `posterior-draws.npz` stays near its present 190 MB at the new cap, and record the factor under `convergence` (`stored_thinning`). The summaries, intervals and R-hat are computed on the full retained chain; `convergence.retained_steps` and `retained_draws` still describe the full chain. `benchmark` draws its starts from the stored (thinned) draws and needs no change.
- Update the places that state the default or the rule: `posterior.py`'s module docstring and `DEFAULT_MAX_STEPS` docstring, the `--max-steps` default in `bench/mimic-bench/mimic_bench/cli.py` (the usage text takes the constant; the module docstring at its top gives `60000`), the two `60000` literals in the usage text of `bench/mimic-bench/mimic-bench.py`, the `region` docstring in `bench/mimic-bench/mimic_bench/region.py`, the report's posterior line in `bench/mimic-bench/mimic_bench/report.py` (it prints every shortfall as an ESS figure; it now names each by its own reason: ESS, chain length in τ, or split R-hat), and the bench README's `region` usage and *Cost of `--max-steps`* paragraph. That paragraph's time (about 40 minutes for a chain run to 60,000 steps with 13 searched parameters) was measured with the campaign's emulator; the sampler's work is linear in steps, so the slice scales it to the new cap (about 200 minutes; the geometric checks add a small fraction) and says the figure is scaled, not measured. Measuring it would mean a posterior run on the campaign store, which no slice writes.
- The existing tests that pin the old default and the old rule (`TestStepLimit` and the module docstring of `test_posterior.py`, which assert `DEFAULT_MAX_STEPS == 60_000` and convergence of the curved-ridge fixture within it) are rewritten to the new rule and cap. The curved-ridge run now needs about 106,000 steps, so it may be replaced by a faster fixture; the default cap's sufficiency is then shown by the constant's docstring arithmetic.

### Acceptance Criteria
- [ ] The convergence gate on its own: a correlation result that meets the ESS target and the 50 τ length with a split R-hat of 1.3 is not converged, and R-hat is its only shortfall; with R-hat 1.05 it is converged; with R-hat unavailable it is not; a test.
- [ ] A two-mode target (a two-dimensional mixture of two well separated Gaussians with masses 0.9 and 0.1, walkers started half in each mode so none can cross) is not reported converged: its shortfall names the split R-hat, whatever else it names, and `converged` is false; a test, fast (a few seconds).
- [ ] A single-mode target (the existing Gaussian fixture, and a fixture whose τ is large enough that the 50 τ rule is the binding condition, chosen so the test stays fast) still converges, and at the stop its retained steps are at least 50 times the largest τ and its largest split R-hat is at most 1.1; tests.
- [ ] A chain that meets the ESS target and the minimum draws but is shorter than 50 τ is not reported converged and its shortfall reason says so; a test on a small synthetic target.
- [ ] `DEFAULT_MAX_STEPS` is 300,000, its docstring gives the 100 τ arithmetic, and the `--max-steps` usage text in `cli.py` and `mimic-bench.py` and every documented default agree with it (a grep for `60000` and `60,000` in the bench's code, tests and README finds only deliberate uses, listed in `validation.md`).
- [ ] `posterior.json` records `min_chain_taus`, `rhat_max`, `stored_thinning` and the check interval where it differs from `chunk`, `format_version` stays 2, and a posterior written before this slice (the new fields deleted, as in the previous slice's test) is still accepted by every format-2 reader.
- [ ] Checks are spaced geometrically with the factor recorded under `settings`, and a check does not copy the whole chain.
- [ ] The report's posterior line names an R-hat or a chain-length shortfall as such, not as an ESS figure; a test.
- [ ] The stored chain and log-probabilities have at most 30,000 steps, the same every k-th retained steps, with k recorded, and the `posterior-draws.npz` size for a 56-walker, 14-coordinate chain at the cap is about 190 MB or less (computed from shapes, not by running 300,000 steps in a test).
- [ ] The bench README's cost paragraph gives the time at the new cap scaled from its measured 60,000-step figure, says it is scaled, and its draws-file size matches the thinning.
- [ ] Every new or modified sampler test runs in 30 seconds or less on the development machine, and the figures are recorded.
- [ ] No change to any of the fourteen frozen files, and no text outside `docs/dev/` added by the slice cites `docs/dev/`, a campaign label or a finding number.
- Inputs: `SamplerSettings` as `check` already validates; the new constants are module constants, not user input.
- Behaviour that must not change: the sampler's draws for a seed up to the stop; the format version and every field that exists; the meaning of `--ess`, `--min-draws`, `--walkers` and `--burn`.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/posterior.py`
  - `bench/mimic-bench/mimic_bench/cli.py`
  - `bench/mimic-bench/mimic_bench/region.py`
  - `bench/mimic-bench/mimic_bench/report.py`
  - `bench/mimic-bench/mimic-bench.py`
  - `bench/mimic-bench/tests/test_posterior.py`
  - `bench/mimic-bench/tests/test_report.py`
  - `bench/mimic-bench/README.md`
- Functions/classes/components allowed to change: `stretch_sampler`, `Chain` (`converged`, `shortfalls`), `shortfalls`/`Shortfall.reason`, `SamplerSettings` (`as_json`), `DEFAULT_MAX_STEPS`, `posterior_npz_bytes`, `convergence_json`; docstrings and usage text in `cli.py`, `mimic-bench.py` and `region.py` only; in `report.py`, the posterior line's shortfall text only.
- Tests allowed or expected to change: the two-mode control, the 50 τ and R-hat tests, the thinning test, and the rewritten `TestStepLimit` and Gaussian-sampler settings in `test_posterior.py`; `test_region.py` only if a usage string it pins changes (add it to the commit with a note in `validation.md`); `test_report.py` for the shortfall line.

### Explicit Non-Goals
- Changing the estimator or `split_rhat` (the previous slice), and any new command-line flag or setting a user can pass.
- Re-running any stored posterior, region or benchmark.
- Changing `benchmark`, the posterior's summaries, or `report` beyond its posterior line's shortfall text.
- A bump of `FORMAT_VERSION`.

### Risk Flags
- Risky surfaces touched: persistence (`posterior.json` fields and the stored draws' thinning; format version unchanged)
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: `claude-opus-5-5`, medium effort

### Validation Plan
- Tests to add/update: as above.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_posterior.py'` and the same for `test_region.py` and `test_benchmark.py`; black and isort checks on the changed Python files; `make check-docs`; `make tests-bench` (delegated, about 9 minutes).
- Lint (differential, via the `lint` skill): required.
- Manual checks: none.

### Rollback Path
- Revert the slice's commit; no stored file is written by it.

---

## Slice 7: An unreadable record is a failed key, never a partial run to delete (WB3)

### Intended Change
- In `bench/mimic-bench/mimic_bench/store.py`, `StoreCommand.process` treats a `read_record` answer of `None` as "a partial run, cleared and run", and `StoreCommand._run` then removes the key's directory (`shutil.rmtree`). `read_record` returns `None` both when `record.json` is absent and when it is present but unreadable (truncated, not JSON, not an object, another key's, or not a file). Records are written by temporary file and rename, so a present unreadable record is corruption or a transient read error, the case the module's own malformed-record rule says must never be overwritten.
- Make only a confirmed-absent `record.json` a partial run: the directory is cleared only when looking up `record.json` itself (without following a link) reports that it does not exist. A present file, a dangling link, a directory, or any other error of the lookup makes the key a failed key. A key whose `record.json` exists but cannot be read is reported as a failed key, like a malformed record: the message names the path and the reason it is unreadable and gives the same remedy (archive the directory by hand, move it out of the store, to run the key again); the command exits 2; the key is never re-run, with or without `--retry-failed`; nothing under the key's directory is deleted or rewritten. `_run` also refuses to clear a directory whose `record.json` exists, so no other path can reach the deletion.
- `read_record`'s own contract (`None` for anything unreadable) is unchanged: `training_data`, `rescore` and the other readers still treat an unreadable record as no record.
- Update the bench README's list of run-store rules (the bullet beside "a record whose attempts cannot be read is a failed key") with the new case.

### Acceptance Criteria
- [ ] A truncated `record.json` (partial JSON) leaves the key's directory and every file in it byte-unchanged, no run is started for it, the command reports it as a failed key naming the path, and exits 2; with `--retry-failed` the outcome is the same.
- [ ] The same holds for a `record.json` that is not a JSON object, one that names another key, one that is a directory, and one that is a dangling link.
- [ ] A key directory with no `record.json` (an interrupted run) is still cleared and run, as `test_a_leftover_output_and_a_partial_run_directory_are_replaced` asserts today.
- [ ] `_run` does not delete a run directory whose `record.json` exists, asserted by calling it directly on such a key.
- [ ] After the unreadable record is restored (the original bytes written back), the next command reuses the key as before.
- [ ] `read_record` still returns `None` for each unreadable shape, and `training_data` and `rescore` results on a store with such a record are unchanged.
- [ ] The README states the rule; `make check-docs` exits 0; no text outside `docs/dev/` added by the slice cites `docs/dev/`, a campaign label or a finding number.
- Inputs: a run store's `runs/<key>/` directories; the file system errors `read_record` already folds into `None`.
- Behaviour that must not change: the malformed-attempts rule and its messages; the partial-run rule for an absent record; every other command's reading of records.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/store.py`
  - `bench/mimic-bench/tests/test_store.py`
  - `bench/mimic-bench/README.md`
- Functions/classes/components allowed to change: `StoreCommand.process`, `StoreCommand._run`, the docstrings of `read_record` and `process`, and the `store.py` module docstring's statement of the partial-run rule.
- Tests allowed or expected to change: `TestMalformedRecords` in `test_store.py` (its docstring says an unreadable record stays a partial run; correct it) and one new test class or cases beside it.

### Explicit Non-Goals
- Changing what counts as a malformed attempt, the `MALFORMED_RECORD` text, or any other deletion in the store.
- A command or flag to archive or repair a record.
- The manifest, locks and the run-key rules.

### Risk Flags
- Risky surfaces touched: persistence (the run store's one destructive path, narrowed)
- Approval needed before implementation: no
- Difficulty: easy
- Recommended Developer: `claude-sonnet-5-5`, medium effort

### Validation Plan
- Tests to add/update: the cases above.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_store.py'` (long: it includes the with-Mimic class when `./mimic` is built) and the same for `test_training.py` and `test_rescore.py`; black and isort checks on the changed Python files; `make check-docs`; `make tests-bench` (delegated, about 9 minutes).
- Lint (differential, via the `lint` skill): required.
- Manual checks: none.

### Rollback Path
- Revert the slice's commit; no stored file is written by it.

---

## Slice 8: Record the files Mimic reads at run time, and refuse reuse when they change (WB4)

### Intended Change
- A run key hashes the run file, the executable, the tree files and the scale-factor list, but not two other kinds of file a Mimic run opens: the simulation package's `simulations/<simulation.name>/simulation_info.yaml` (cosmology and box metadata) and the model package's data files. `store.prepare_inputs` hashes the first into `StoreInputs.files["simulation_info"]` only for the mid-command check, so after `omega_matter` is edited a later command reports the old runs "reused".
- What counts as a run-time input, stated in `store.py`'s module docstring: (a) `simulations/<simulation.name>/simulation_info.yaml`, hashed as the SHA-256 of the canonical JSON (sorted keys, no spaces) of its content parsed with YAML's base loader, which keeps every scalar as its text (so `8` and `0o10` stay distinct, as Mimic's reader treats them) and refuses a repeated key, as the bench's own loader does (a base loader keeps the last of two repeated keys where Mimic reads the first), so an edit to a comment or the layout changes nothing between commands; the mid-command check stays on the file's bytes; (b) every regular file below `models/<model.name>/modules/` that has no path component beginning with `.`, is not under a `_tests` or `__pycache__` directory, and whose suffix is not `.c`, `.h`, `.md`, `.txt`, `.py` or `.yaml`, hashed by its bytes (for the packages that exist these are the `.cie` cooling-function tables of `sage16` and `sage26`; the hidden `.DS_Store` files and each `CoolFunctions/ABOUT.txt` are excluded). Everything else a run reads is already in the key: the compiled-in sources (the executable's hash), the run file, the tree files and scale-factor list. The Developer confirms the inventory by reading `src/` and the model packages for file opens and run-time YAML loads, records what was found in `validation.md`, and stops and reports rather than silently widening the rule if a further class of file turns up.
- Mimic reads another simulation config when the run file sets `simulation.config`; the bench reads only the package's own. `runfile.check_calibration_template` therefore refuses a template that sets `simulation.config`, naming the key, so a recorded hash is always the hash of the file the run read.
- Add one function in `bench/mimic-bench/mimic_bench/store.py` that returns the run-time inputs of a spec as a mapping from a role (`simulation_info`, or `data:<path relative to the repository>`) to its SHA-256. It reads only those files (no executable, no trees), so every caller can use it. `prepare_inputs` uses it, and `StoreInputs` carries the result; the data files also join `StoreInputs.files`, so the existing mid-command check covers them as it covers `simulation_info`.
- Each new attempt, written by `StoreCommand._run`, records that mapping under the key `run_inputs` in its attempt entry, in `record.json`; `RECORD_VERSION` is unchanged (the field is additive and a reader that ignores it is unaffected).
- Reuse is refused when the latest attempt records `run_inputs` and they differ from the current ones: `StoreCommand.process` reports the key as failed, naming each changed role with the recorded and current hashes (shortened) and saying the stored run was made under other run-time inputs, so the file must be restored or a new store used; the command exits 2; nothing is re-run, reduced or rewritten for that key, with or without `--retry-failed`.
- A record whose latest attempt has no `run_inputs` (every one of the 22,272 runs in the campaign store, written before this slice) is treated as unrecorded: reused exactly as today and never stamped retroactively, since nothing shows its inputs were the current ones. The README says so; the command prints nothing extra for it.
- The readers that use a stored run without running it apply the same comparison with the same function: `training.training_data` (through the stale-run rule of Slice 4, as one more reason a stored run is not usable for a row), `rescore.incompatibility` (as one more incompatibility reason, with `rescore.expected_fields` carrying the current run-time inputs), and `confirm` in `benchmark.py`, which reuses the benchmark's best run as its reference and refuses, naming the role, when that run's recorded `run_inputs` differ from the current ones. A record without `run_inputs` is not excluded by any of them.
- `training.py` is a frozen file: no version is bumped (accepted runs compute what they computed), and the slice records its new fingerprint in `code_versions.py` and nothing else there.
- Every new `record.json` gains the field, so the whole-record digests that `TestRunSetUnchanged` pins (`RUN_SET_FILES`, its `record.json` entries, and `RUN_SET_RESULTS_SHA256` if a summary changes) are re-recorded once, under the test's platform-independent mapping; every run key, `GOLDEN_KEYS` and every other file digest stays as it is.
- Update the bench README: the *Verification* and run-store paragraphs that list what is checked and recorded, and a row in *What invalidates what* for a changed `simulation_info.yaml` or package data file.

### Acceptance Criteria
- [ ] In a fixture repository root (the suite's `fake_mimic_root`), after a first `run` of a set, editing a value in the copy of `simulation_info.yaml` (for example `omega_matter`) makes the next `run` of the same set report each affected key as failed, name `simulation_info` with both hashes, run nothing and exit 2; restoring the file makes the next `run` reuse every key.
- [ ] An edit to a comment or the layout of `simulation_info.yaml` alone refuses nothing; a repeated key in it is refused, naming the key, by the function that hashes it.
- [ ] Editing a data file under the package's `modules/` directory refuses likewise, naming `data:<path>`; a change to a `.c`, `.h`, `.md`, `.txt`, `.py` or `.yaml` file there, to a file under `_tests`, or to an untracked hidden file such as `.DS_Store`, does not.
- [ ] A data file edited while a command runs is reported by the mid-command check, as `simulation_info` already is.
- [ ] A template that sets `simulation.config` is refused before any run, naming the key.
- [ ] A record whose latest attempt has no `run_inputs` is reused unchanged, its `record.json` byte-identical afterwards.
- [ ] A newly written attempt carries `run_inputs` with `simulation_info` and every data file of the model package, and `RECORD_VERSION` is unchanged; existing records of version 2 are read without error.
- [ ] `training.training_data` excludes a row whose stored run's `run_inputs` differ from the current ones, with a reason naming the role; `rescore` counts such a run incompatible, naming the role; `confirm` refuses when its reference run's `run_inputs` differ, naming the role; none of the three excludes or refuses a run without `run_inputs`.
- [ ] The comparison is one function used by `process`, `training_data`, `rescore.incompatibility` and `confirm`; there is no second implementation.
- [ ] `CODE_VERSIONS` in `code_versions.py` is unchanged, the only edit there is the new fingerprint of `training.py`, and the golden-identity and golden-output tests of Slice 1 pass.
- [ ] Run keys are unchanged: `GOLDEN_KEYS` and the golden-key tests of `test_store.py` pass unmodified; in `TestRunSetUnchanged` only the digests of `record.json` files (and the results digest, if a summary changes) are re-recorded, and the diff shows no other literal changed.
- [ ] If the campaign store is mounted, a read-only check shows the 22,272 stored runs' latest attempts have no `run_inputs` and that `training_data(spec, spec.store, ["design"])` still returns `identity` `77e2dcb26aec25467efdbdd1984d98e22dc340d6ddc61d11ec5f6bbee14208bf` with no row excluded; if not mounted, `validation.md` says so.
- [ ] The README states what is recorded and how, what refuses, that unrecorded runs are reused, and that a template naming `simulation.config` is refused; `make check-docs` exits 0; no text outside `docs/dev/` added by the slice cites `docs/dev/`, a campaign label or a finding number.
- Inputs: a spec whose simulation package has a `simulation_info.yaml` and whose model package may have no data files (then only `simulation_info` is recorded).
- Behaviour that must not change: every run key; the reuse of every record without `run_inputs`; the mid-command check for the files it covers today; the results of every command on a consistent store.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/store.py`
  - `bench/mimic-bench/mimic_bench/runfile.py`
  - `bench/mimic-bench/mimic_bench/training.py`
  - `bench/mimic-bench/mimic_bench/rescore.py`
  - `bench/mimic-bench/mimic_bench/benchmark.py`
  - `bench/mimic-bench/mimic_bench/code_versions.py`
  - `bench/mimic-bench/tests/test_store.py`
  - `bench/mimic-bench/tests/test_training.py`
  - `bench/mimic-bench/tests/test_rescore.py`
  - `bench/mimic-bench/tests/test_benchmark.py`
  - `bench/mimic-bench/tests/test_calibration_spec.py`
  - `bench/mimic-bench/tests/common.py`
  - `bench/mimic-bench/README.md`
- Functions/classes/components allowed to change: in `store.py`, `StoreInputs`, `prepare_inputs`, the new run-time-inputs function and its comparison, `StoreCommand.process` and `StoreCommand._run`, and the module docstring; `runfile.check_calibration_template`, for the `simulation.config` refusal only; `training.training_data` and the stale-run reason of Slice 4; `rescore.incompatibility`, `rescore.Expected` and `rescore.expected_fields`; in `benchmark.py`, `confirm_command`'s check of its reference run only; the `training.py` fingerprint row in `code_versions.py`.
- Tests allowed or expected to change: new cases in `test_store.py` (the fixture-root edits, the comment-only edit, the hidden file, the mid-command edit, the unrecorded record, the new attempt's field) and the re-recorded `record.json` digests of `TestRunSetUnchanged`; `test_calibration_spec.py` for the `simulation.config` refusal; `test_training.py`, `test_rescore.py` and `test_benchmark.py` for the three readers; `common.py` only for a fixture helper these need.

### Explicit Non-Goals
- Adding anything to a run key or `key_fields`, changing `RECORD_VERSION`, or stamping any existing record.
- Re-running a key automatically when its inputs changed, and any flag to override a refusal.
- Supporting a template that names another simulation config, and recording the executable's lineage (the second plan's adoption step).
- Any file class beyond the two named, unless the Developer's inventory finds one and the PM resolves it as a plan decision.
- Writing to the campaign store.

### Risk Flags
- Risky surfaces touched: persistence (a field added to every new attempt in `record.json`) and the reuse rule of the run store; an identity-hashed file (`training.py`) edited inside the frozen version table
- Approval needed before implementation: no
- Independent audit required: yes
- Difficulty: hard
- Recommended Developer: `claude-opus-5-5`, high effort (a wrong reading makes the 22,272 stored runs unusable, or silently unprotected)

### Validation Plan
- Tests to add/update: the cases above.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_store.py'` and the same for `test_training.py`, `test_rescore.py`, `test_code_versions.py`, `test_benchmark.py` and `test_calibration_spec.py`; black and isort checks on the changed Python files; `make check-docs`; `make tests-bench` (delegated, about 9 minutes, `./mimic` built).
- Lint (differential, via the `lint` skill): required.
- Manual checks: the inventory of run-time file opens in `validation.md`; the optional read-only store check (reads every record, writes nothing, takes no lock).

### Rollback Path
- Revert the slice's commit; attempts written under it carry an extra `run_inputs` key that every reader ignores, and the fingerprint row reverts with it.

---

## Next steps once this plan is complete

The next steps are section 13's *After the first plan* in `docs/dev/CALIBRATION-CAMPAIGN-REVIEW.md`, in the order given there. The PM's finish report should hand over to it. After the last slice is accepted the PM's work ends with its finish report. The main session then pushes `bench/programme`, opens its pull request against `main`, merges it once CI passes, and records the plan's completion in that document's Status line; none of that is slice work.

---

## Next Chat Prompts

Mode B is recommended: eight slices, six of them elevated, and an external audit trail is wanted. A Mode B run needs the preconditions above met first. If the owner wants an Apple-sandbox policy on the run, add the `Sandbox policy (optional, macOS)` line from `project-manager`'s launcher with its path.

### Mode A — Human-managed plan

```md
Plan file: /Users/dcroton/Local/git-repos/mimic/docs/dev/BENCH-PROGRAMME-PLAN-1.md
Scope: all remaining slices, in plan order
Supervision: checkpointed — I am present: ask me before coding an approval-flagged slice and before each commit
Reviewers (optional): drift auditor claude claude-sonnet-5-5 high; code reviewers codex gpt-6.2-sol high, claude claude-fable-5-2 high

Read the full plan file first. If a slice or batch receipt in scope is incomplete or the plan state is unclear, stop and tell me before coding.

Work on the branch `bench/programme` in /Users/dcroton/Local/git-repos/mimic (cut from the merged main; the plan's preconditions must hold first, so check them and tell me if any does not).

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
Plan file: /Users/dcroton/Local/git-repos/mimic/docs/dev/BENCH-PROGRAMME-PLAN-1.md
Repo: /Users/dcroton/Local/git-repos/mimic
Developer: per plan (each slice's Recommended Developer line: claude claude-opus-5-5, claude-sonnet-5-5 or claude-haiku-5-5, with the stated effort)
Drift auditor: claude claude-sonnet-5-5 high
Code reviewers: codex gpt-6.2-sol high; claude claude-fable-5-2 high
Fallback reviewer (optional): claude claude-sonnet-5-5 high
Run tag (optional): bench-programme-1
Use the project-manager skill. You are the PM: the accountable supervisor of this run. You never write slice code.

Review protocol: commission the two code reviewers in parallel, staggering their starts, and verify each finding independently against the repository before acting on it; wait for every review to finish before steering. Iterate with the panel until no serious findings remain, but keep follow-up reviews tight and focused on the change since the last round. Be sensitive to findings that would introduce bloat, over-testing or low-value work, and decline them with a recorded reason. Everything must be aligned with `docs/VISION.md`, the bench's vision (`bench/mimic-bench/VISION.md` once Slice 3 lands) and `docs/STYLE-GUIDE.md`.

Handoff: HANDOFF.md in the repo root, git-ignored (add it to .git/info/exclude if it is not; a campaign child's is already excluded), is the sole entry point for a restart and for my post-run review. Create it after init and update it after every slice decision and before any stop with: run identity (never the token), seats, branch, commit authorisation, review protocol, slice log, plan decisions, residuals and follow-ups, and PM lessons.

Starting the run: keep exactly one of the two mode paragraphs below and delete the other. Either way, `init` takes full model ids, efforts where the harness supports them, the run tag, your own model and effort as `--pm-model` and, when a sandbox policy is given, `--sandbox <path>`; set `PM_TMUX_SOCKET` exactly as the `export PM_TMUX_SOCKET=…` line init prints, for every later command of the run.

Human present (the default):
- If HANDOFF.md names an unfinished run of this plan, read it fully and resume that run (I will supply the token). Otherwise prepare, then confirm with me once:
  - Read the whole plan, run check-plan with repo context, and check that the repo still matches what the plan assumes, including each numbered precondition under "Context and Preconditions". Init freezes the plan, so raise any drift or warning now.
  - Require a clean worktree with the plan committed. The branch is `bench/programme` (cut from the merged main); confirm it is checked out.
  - Confirm: plan read, check-plan result, seats, branch, first slice, any approval-flagged slices (none in this plan), my standing authorisation for Developers to commit each slice on `bench/programme` (never to push or merge), and, when the Developer's harness asks for directory trust per worktree, my permission to add the repo's trust entry yourself (project-manager's references/sandbox.md *Troubleshooting*).
- After my go-ahead, run init. Give me the run id and token, then begin.

Per slice, in plan order:
1. start-slice with the Developer seat's model and effort. Wait with one long background `observe --wait`; never poll.
2. Run finalize, then your own checks: pane, diff, validation output, full test suite for a slice that changes code or tests (`make tests-bench`, delegated to a subagent that returns a pass/fail summary, with `./mimic` built so no with-Mimic class skips; Slices 2 and 3 change only text and run the checks their Validation Plans name), lint, differential code-health if the structure changed, and a style-guide audit (the project's guide, otherwise the baseline). Treat newly introduced, in-contract style deviations as cleanup to steer.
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
- the hand-over to section 13's *After the first plan* in `docs/dev/CALIBRATION-CAMPAIGN-REVIEW.md`
```
