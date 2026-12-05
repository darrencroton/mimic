# Bench Programme, Plan 2: Tighten, Trust, Share and Extend (phases C to F)

**Purpose:** The second and last implementation plan of the bench programme (`docs/dev/CALIBRATION-CAMPAIGN-REVIEW.md`, section 13, which is authoritative). It tightens the bench where it is over-built (phase C), makes what it reports trustworthy (phase D), lets a store be shared across rebuilds and machines of one platform (phase E), and adds the general capabilities the example campaigns exposed (phase F), and it closes the follow-ups the first plan's run left (`HANDOFF.md` of that run, F1 to F21). Forty slices, each independently gateable, run under a Project Manager on the branch `bench/programme`.
**Status:** Ready to run, 2026-12-05. Investigated against the merged tree by five read-only investigators, drafted by `claude-sonnet-5-5` drafters to the decisions below and gated by the main session (`claude-opus-5-5`). Reviewed by an independent panel in three rounds: the whole plan (`gpt-6.2-sol` through Codex and `claude-fable-5-2` through Claude Code, both at high effort); four slice groups by the same two seats; then a narrow verification of the P1 fixes (`claude-fable-5-2` for the persistence and identity slices, `claude-opus-5-5` for the rest), which left three P2s, applied. Every finding was verified against the code before it was acted on, and findings that would add work without need were declined with a reason. Not yet frozen by a Project Manager; nothing here has been run.

---

## Context and Preconditions

**What this plan covers.** Phases C, D, E and F of section 13 as one plan (the owner's decision of 2026-12-05): WC1 to WC8, WD1 to WD8, WE1 to WE3 (WE3's polish rounding and emulator array format deferred, decision H) and WF1 to WF6, plus the first plan's follow-ups. Out of the plan: WF7 (the ranges) and phase G (observations, discrepancy, the T5 re-analysis), which are a person's work and batched together (owner's decision 5); WF8 (a general numerics key, later); phase H (the skill and guidance, last). The owner will run a comprehensive code review and simplification pass over both plans' work after this plan lands.

**Where the work happens.** All slices run on `bench/programme`, which equals `main` at the merge of the first plan's pull request (`6cd70cd3`), and are committed there by the Developers (the PM never pushes). The main session pushes the branch and opens the pull request, so CI runs on Linux. Line numbers in the slices are hints from `6cd70cd3` (identical in code to `ea5fa1b2`, where the investigation read them); named functions and classes are the locators, and slices that run after a restructuring slice (13, 14) find their code in the new modules.

**Preconditions the PM checks before `init`** (a failure of any one stops the run for the owner):

1. `bench/programme` is checked out, clean, contains `6cd70cd3`, and carries this plan committed.
2. `./mimic` is built for `sage16` on `mini-millennium` with the mini-Millennium trees and `mimic_venv/` present, so the three with-Mimic test classes run. The PM runs `make tests-bench` once at the branch head before Slice 1 and records the count and that no with-Mimic class skipped (the first plan ended at 1,184 passed, 0 failed, 0 skipped on macOS; CI on Linux gave 1,178 passed and 5 environmental skips).
3. `tests/test_code_versions.py` passes at the head with `CODE_VERSIONS` all 1: the frozen identities are intact before anything is edited.
4. No store yet records run-time inputs, so the definition of the `simulation_info` hash can still change without a version (Slice 2): the campaign store's 22,272 `record.json` files all predate the code that writes them (none modified since 2026-12-04, checked read-only). The PM re-checks this with one `find -newer` listing.
5. The campaign's run store, binary, dossier and emulators are the owner's and are never written by any slice. A slice that names a read-only check against `/Volumes/Scratch/calibration-campaign/workspace/store/sage16-millennium-0-7/` reads (never locks, never writes); when the volume is not mounted the slice's `validation.md` says so.

**Facts the slices share** (verified at `ea5fa1b2`; each slice re-checks what it relies on).

- The fourteen identity files and `bench/mimic-bench/mimic_bench/code_versions.py`. The reducer-set, training and fit identities read frozen digests and an explicit version per identity (`CODE_VERSIONS`, all 1), guarded by a source fingerprint per file (the AST with every bare string statement removed) and golden outputs per identity (`tests/test_code_versions.py`). The bump rule: bump a version when an edit to a listed file would give a different stored reduction, column or score, or a different identity document, for the same inputs. A docstring or comment edit changes no fingerprint; a behaviour-neutral code edit, or new behaviour that is absent when unused, re-records that file's fingerprint only. A reducer-set bump orphans every stored reduction (the store keeps no raw output, so 22,272 runs would be re-run) and is not authorised anywhere in this plan; no slice bumps any version.
- What is an identity and what is not. The calibration spec files' raw bytes are the spec identity, carried and verified by every region, posterior, benchmark, check, rescore and report; no slice edits `bench/mimic-bench/specs/*-calibration.yaml` (their labels and notes are batched with the observation work). Fit and check files' comments are not in their identities, though their `note:` values are; their raw bytes are recorded by `benchmark.json` and `check.json`, which compare them on a rerun, so no slice edits the core fit's or held-back check's bytes either (they join the observation work). `parameter_ranges.yaml` `reason:` text is in no identity. `bench/calibrations/sage16-fit-core-ss10.yaml` records the SHA-256 of the fit file, spec, template and ranges file; after Slice 3 a test enforces them.
- Recorded values that must not move unless a slice says so: run keys and `GOLDEN_KEYS` (`tests/test_store.py`); the reducer-set identity `3e915d45ec500d596516ea4b0247882f0140e655cda7f4c20ad429c68302171d` and fit identity `75a317c04005518a60a55f61d1b9c15fb5d4f7ce765dfc2e0880bf211ebdc340` of the shipped `sage16` spec and core fit; the scoring-code digest `e7b4b8583504d17fe59f5ba2d6c21b77516217a5f4d2a98acecf9a11a1c0ff40`; the training identity `77e2dcb26aec25467efdbdd1984d98e22dc340d6ddc61d11ec5f6bbee14208bf` of set `design` on the campaign store; `TestRunSetUnchanged`'s record and design digests, except where a slice names the re-record.
- Exit statuses: 0 success (a negative answer included: an empty region, a failed held-back check, a benchmark whose searches disagree, a planted control that fails are answers, with the verdict in the output line and the JSON); 1 a refused input; 2 anything else.
- Stored campaign artifacts stay readable by every command that reads them today, except the two `benchmark.json` files of format 2 (a pilot fit's, not the record), which Slice 5 stops reading (decision L).

**Standing requirements** (repeated inside each slice, because only a slice's own sections reach its Developer and reviewers). Lean is a requirement: each slice adds only the code and tests its acceptance needs, no speculative abstraction, no compatibility code for a format nothing wrote, and no new document beyond what it says. Tests assert the error class, the key or field at fault and the outcome, not sentences. Code comments, docstrings, tests and any text outside `docs/dev/` follow `docs/STYLE-GUIDE.md` and never carry a campaign label (a `D`, `W`, `T` or `E` number, "finding N", a node name such as `n14`) or cite `docs/dev/`. Python is formatted with black and isort at line length 100. Markdown prose is not hard-wrapped. A slice that edits one of the fourteen identity files follows the bump rule above and shows `tests/test_code_versions.py` passing with `CODE_VERSIONS` untouched. A slice that delivers part of a principle the bench's vision lists under *What the bench does not yet deliver* (`bench/mimic-bench/VISION.md`) edits that bullet to match, and deletes it when the principle is met.

**How to run one bench test file** (from the repository root): `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_<name>.py'`. The full suite is `make tests-bench` (about 9 minutes before Slice 7; delegate it to a subagent that captures the log and returns a pass/fail summary, per `AGENTS.md`).

### Plan decisions

These were left open by the programme or found by the investigation; each was decided by the main session and is written into its slice as the contract. Changing one means editing that slice before the run.

- **A. Verdicts exit 0.** `benchmark`'s agreement verdict, `emulate --validate`'s verdict and `plant score`'s verdict are printed as one line and recorded in the JSON; the exit status stays 0, as `check` and `region` do today, because 1 and 2 already mean a refused input and a fault, and a negative answer is an answer (the bench's vision, principle 7). A refusal is not a verdict: `adopt` refusing a binary whose output differs exits 1, as a refused input, so `adopt && run` stops (Slice 16).
- **B. The validation criterion lives in the fit definition** as an optional `validation:` block, added to the fit's identity document only when present, so every existing fit identity is byte-identical (Slice 17). Sharpness is judged per column as `RMS(sd) / RMS(residual)` (exactly 1 for an exact predictive variance), so the campaign's pooled 1.027 does not carry over; no threshold is built in. A column's sharpness is judged only with at least 200 pairs. A verdict judges the point estimates as declared and labels a pass whose interval crosses a threshold "marginal"; an absent or unusable fitted group fails. Records live under the emulator in a directory named by the full fit identity, apart from the legacy per-set files. When a fit declares a criterion, `region`, `benchmark` and `rescore` refuse an emulator that has no passing record, or any failed record, under that fit (validating on further sets until one passes does not admit it) unless given `--allow-unvalidated`, which is recorded; with no criterion they print "not judged" and proceed; `sensitivity` states the records and never refuses (Slice 18). The shipped fits gain no criterion here: a criterion is declared with the next fit definition (phase G).
- **C. The agreement gate keeps its declared rule** (its thresholds are in the settings hash) and gains a null control: the same rule applied to each search's start-batch best, recorded, with a pass flagged `vacuous` when the null also agrees or no parameter is constrained (Slice 21). The investigation showed the review's "the null fails wherever the gate passes" is false on the stored benchmarks, so it is not an acceptance criterion.
- **D. The search box is the unit cube** with a domain marker in the search settings, so no new benchmark rewrites an old `benchmark.json`, and `on_face` is reported per parameter at a tolerance of 0.01 of the unit range (Slice 20).
- **E. The region states what its numbers are.** The volume interval is labelled "sampling only, this emulator"; the wave stopping rule is declared as the fit's optional top-level key `wave_stop_change` (Slice 17) and the change is reported against it, never acted on; fewer than three usable columns is warned; `benchmark` records the posterior's convergence and does not refuse an unconverged one (Slices 19, 21).
- **F. Confirmation takes `--fit`** (its identity must equal the benchmark's), leaves floored columns out of its summary, gives differences in output units and in units of the observational sigma, scores the box run, and versions its rule in the confirm hash with rule 1's hash unchanged (Slice 22).
- **G. Sparse columns are opt-in.** The finite-fraction support rule becomes an `emulate` setting and floored-count training an `emulate` option, each written to `emulator.json` and to the training identity only when not default, so every stored emulator stays current; the expected count per column is printed from stored runs, so "before a design is paid for" means from a small pilot set (Slices 24, 25).
- **H. One design mapping version for WD7 and WE3.** Mapping 2 is the decimal log mapping, which gives the same keys on every platform for the same Sobol coordinates (the pinned SciPy's scrambled Sobol generator gives them; another SciPy version is outside the guarantee, as today), with the SubSteps cells extended half a step beyond each end, so the ends are sampled at full density; each design records its mapping, stored designs keep mapping 1 and their keys, and `region.json` stays on mapping 1 (Slice 15). Rounding a polish's requested points and storing emulators as arrays are deferred: neither is needed for same-platform sharing, the first does not deliver reuse across BLAS at 12 digits, and the second would strand the kept T4 emulators.
- **I. A store override** is a top-level `--store` flag and the environment variable `MIMIC_BENCH_STORE`; precedence flag, then environment, then the spec's `store:`; an empty variable is ignored; spec bytes never change (Slice 8).
- **J. Adoption by verification** (the owner's decision 1) is a store lineage file and an `adopt` command: per-axis extremes plus the centre of the first design set as the evidence, exact equality of every stored reduction, evidence kept in a scratch store under `adoptions/`, the lineage established at the first writing command of a store that has none, `adopt` writing nothing to the lineage before its evidence passes, the evidence runs bound to the binary hash captured at the start, each invocation a fresh trial, the between-round guards of `benchmark` and `confirm` carrying the actual binary hash so a binary switched mid-command stops it, a member binary re-verified and nothing recorded, each new attempt recording its binary's hash; training also refuses rows of two inputs hashes (F6). Binding a reduction to the attempt that produced it (F17) is deferred: adoption re-runs in a scratch store and never triggers it (Slice 16).
- **K. The run-time input follow-ups:** a key whose inputs changed and whose latest attempt failed, was unverified or was interrupted is re-run under the normal status rules when no earlier attempt of it passed, and is refused otherwise, since its earlier reductions were made under the superseded inputs (F18a); editor-backup names are not data files (F18b); the two path-valued keys of `simulation_info.yaml` leave its hash, now, while no production store records it (F18c); `check` refuses a run whose recorded inputs differ and `rescore.json` records the inputs it judged against (F18d); benchmark rounds are held to one set of run-time inputs (F20); provenance's `git status` also covers the three out-of-package hashed helpers (F1) (Slice 2).
- **L. Deletion and the store.** Format-2 `benchmark.json` reading goes; the manifest functions nothing calls go; the two dead names in hashed files go with a fingerprint re-record; write-only record fields stay (deleting them changes record bytes for little gain) (Slice 5). A stored `benchmark.json` is never replaced: identical bytes are left, and different bytes (a library upgrade, a changed fit file, another checkout's paths, a newer layout) stop the command with exit 2, as `confirm` does for its file; to rerun, move the old directory aside (Slice 10). The manifest is updated incrementally once per command, in a `finally`, and a persistently unreadable file is omitted and counted, never raised (Slice 11). `run_set` folds into `run_round` with each planned key's record read once (Slice 12). `store.py` and `benchmark.py` are split with no re-export shim (Slices 13, 14).
- **M. Benchmark widths come from the posterior's summary** (F12): widths, classification and agreement read `posterior.json`'s full-chain summary; the thinned draws give start points only. The widths feed the polish start rule, so its version is bumped: new polish sets and new benchmarks get new names, and nothing stored is rewritten (Slice 9).
- **N. Text and tests.** No error class gains a structured key: tests assert the class and the dotted key in the message. The in-process fake runner lives in the tests. Calibration spec files are not edited (their labels and notes join the observation work); the `sage16` ranges file gets real reasons for its searched parameters except RecycleFraction and Yield, which the ranges work rewrites (Slice 4).
- **O. Phase F is absent-when-unused.** A selection (`select`, a closed grammar applied in the reduction core, Slice 27), a one-sided target (`sense`, per statistic, in fit and check definitions, Slice 28) and a model-run target (`model_run` with a `column_sigmas` error model, Slice 26) add nothing to the identity document of a spec or fit that does not use them, so no identity moves. WF5 adds no new statistic kind: its acceptance is a centrals-only mass function and a quiescent (specific-SFR-selected) mass function with no extension file; a number density or fraction of a selection waits for a campaign that needs one. `compare` reuses the report's loaders, one pair of calibrations per invocation (Slice 29); `predict` reports the parameter band and the predictive band and confirms with seeded random posterior draws (Slice 30); `plant` is three nested stages, `points`, `build` and `score`, with its tolerances declared in a rule file (Slices 31 to 33).
- **P. The tail.** Slices 34 to 40 are pure text and test cleanups (docstrings to the style guide; tests to class and key). They come last so they cover the code the earlier slices add, and the run may stop before them without loss, leaving them to the owner's simplification pass.

## Implementation Profiles

- Mode B: run the slices in plan order, each in a fresh Developer session with the seat in its `Recommended Developer` line. Slices 12, 15, 16, 17, 25 and 27 are the ones where a wrong reading is costly.
- Mode A: checkpointed, one slice per chat, in plan order.
- No batches: each slice is independently gateable; neighbours either cross a risky surface or edit the same files in sequence.

| Slice | Item | Difficulty | Elevated | Recommended Developer |
|---|---|---|---|---|
| 1 | F9, F10, F11, F13 | easy | no | `claude-sonnet-5-5`, medium |
| 2 | F18a–d, F20, F1 (decision K) | moderate | yes | `claude-sonnet-5-5`, high |
| 3 | WD8 (figures + calibrations test) | easy | no | `claude-sonnet-5-5`, medium |
| 4 | WC8, WC5a, F3 (decision N) | easy | no | `claude-sonnet-5-5`, medium |
| 5 | WC1 (decision L) | moderate | no | `claude-sonnet-5-5`, medium |
| 6 | WC2, F13/F15 text halves | easy | no | `claude-sonnet-5-5`, medium |
| 7 | WC6 early half, F5 | moderate | no | `claude-sonnet-5-5`, high |
| 8 | WE1 (decision I) | easy | no | `claude-sonnet-5-5`, medium |
| 9 | WC3 part 1, F12 (decision M) | hard | yes | `claude-opus-5-5`, high |
| 10 | WC3 part 2 | easy | no | `claude-sonnet-5-5`, medium |
| 11 | WC4 part 1, F14 (decision L) | moderate | yes | `claude-opus-5-5`, high |
| 12 | WC4 part 2, F21, F15 code half, F16 message | hard | yes (audit required) | `claude-opus-5-5`, high |
| 13 | WC7 | moderate | no | `claude-sonnet-5-5`, medium |
| 14 | WC4 part 3 | moderate | no | `claude-sonnet-5-5`, medium |
| 15 | WE3 (a)(c), WD7 (decision H) | hard | yes (audit required) | `claude-opus-5-5`, high |
| 16 | WE2, F6 (decision J) | hard | yes (audit required) | `claude-opus-5-5`, high |
| 17 | WD1 part 1 (decision B; with the top-level `wave_stop_change`) | hard | yes | `claude-opus-5-5`, high |
| 18 | WD1 part 2 (decision B) | moderate | yes | `claude-sonnet-5-5`, high |
| 19 | WD4, F7 (decision E) | easy | no | `claude-sonnet-5-5`, medium |
| 20 | WD3 (decision D) | moderate | yes | `claude-sonnet-5-5`, high |
| 21 | WD2, benchmark records posterior convergence (decisions A, C, E) | moderate | yes | `claude-sonnet-5-5`, high |
| 22 | WD5 (decision F) | moderate | yes | `claude-sonnet-5-5`, high |
| 23 | WD8 N5 | moderate | no | `claude-sonnet-5-5`, high |
| 24 | WD6 part 1 (decision G) | moderate | yes | `claude-sonnet-5-5`, high |
| 25 | WD6 part 2 (decision G) | hard | yes | `claude-opus-5-5`, high |
| 26 | WF3 (decision O) | moderate | yes | `claude-sonnet-5-5`, high |
| 27 | WF5 (decision O) | hard | yes (audit required) | `claude-opus-5-5`, high |
| 28 | WF6 (decision O) | moderate | yes | `claude-opus-5-5`, medium |
| 29 | WF1 (decision O) | moderate | yes | `claude-sonnet-5-5`, high |
| 30 | WF4 (decision O) | moderate | yes | `claude-sonnet-5-5`, high |
| 31 | WF2 part 1 | easy | no | `claude-sonnet-5-5`, medium |
| 32 | WF2 part 2 | moderate | yes | `claude-sonnet-5-5`, high |
| 33 | WF2 part 3 (decision A) | hard | yes | `claude-opus-5-5`, medium |
| 34 | WC5 (hashed), F2, F2b, F8 | moderate | no | `claude-opus-5-5`, medium |
| 35 | WC5 (store group) | moderate | no | `claude-sonnet-5-5`, high |
| 36 | WC5 (benchmark group) | moderate | no | `claude-sonnet-5-5`, high |
| 37 | WC5 (region, posterior, rescore, sensitivity, emulator, validation, report, compare, predict, plant, spec, metadata), F11/F13 leftovers | moderate | no | `claude-sonnet-5-5`, high |
| 38 | WC6 late (i, ii) | moderate | no | `claude-sonnet-5-5`, high |
| 39 | WC6 late (iii, iv) | moderate | no | `claude-sonnet-5-5`, high |
| 40 | WC6 late (v), split test_benchmark.py along the module seams | moderate | no | `claude-sonnet-5-5`, high |

---

## Slice 1: Guard the posterior's ESS and correct its texts

### Intended Change
- `Autocorrelation.ess` in `bench/mimic-bench/mimic_bench/posterior.py` is `draws / tau` wherever `tau` is finite, so a finite `tau` of 0 or below gives an infinite or negative ESS: an anti-correlated chain gives `tau` about -0.2 (AR(1) with rho -0.6), and a lattice-valued chain with exact cancellation gives exactly 0. `shortfalls` and `convergence_json` each compute `steps / tau` for `chain_taus`, so a negative `tau` gives a negative `chain_taus` (a spurious chain-length shortfall, and a negative number written to `posterior.json`) and a `tau` of 0 gives infinity. An infinite ESS makes `write_posterior`'s `json.dumps(..., allow_nan=False)` refuse `posterior.json` after `posterior-draws.npz` is already written.
- Change: `ess` is 0 where `tau` is not finite or not positive (a finite positive `tau`, which is all the estimator gives for a chain that has a window, is preserved exactly); `chain_taus` is NaN (not judged) under the same condition, in `shortfalls` and in `convergence_json`, from one shared rule (a helper or property used by both, so the two cannot differ). Such a coordinate is then a shortfall that records its kinds as the code already does for an ESS below the target and an unavailable `chain_taus`, `Shortfall.reason` names the `tau`, and `posterior.json` is written with `ess` 0.0 and `chain_taus` null. A coordinate with `tau > 0` computes exactly what it computed.
- Must not change: `tau`'s own value, the window rule, `MIN_CHAIN_TAUS`, `FORMAT_VERSION` (2) and every other field of `posterior.json`; no field is added.
- Text corrected in the same file: `split_rhat`'s docstring no longer calls the R-hat "a diagnostic" (the stop rule gates on it); the `Autocorrelation.window_found` attribute text says the window is also not found when a walker never moves; `stretch_sampler`'s `settings:` argument line states the check rule (window found, ESS at the target, retained chain at least `MIN_CHAIN_TAUS` tau, split R-hat at most `RHAT_MAX`, retained draws at the minimum); `report_posterior`'s all-converged line states the conditions reached instead of "ESS target and minimum draws". `Shortfall.reason`'s still-walker wording is already correct and stays.
- Not in this slice: the ragged line in the `cli.py` module docstring and the launcher's `--posterior` text (Slice 6 deletes both docstrings); no test of the sampler's buffer release is added (not a defect in any text, and a weak-reference test of it would pin an implementation detail).
- Expected about +10 package lines (+10 more of text edits) and +50 test lines; the reviewer flags a large overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] An `Autocorrelation` built with `tau = [0.0, -0.2, nan, inf, 2.0]` has `ess == [0, 0, 0, 0, draws / 2]` exactly, and computing it raises no warning (no reliance on a suppressed numpy warning leaking out).
- [ ] Known-bad: the chain `ar1(-0.6, ...)` (the test file's existing helper) gives `autocorrelation(...).tau[0] < 0`; `shortfalls(...)` lists coordinate 0 with the ESS kind among its `kinds`, `ess` 0.0 and `chain_taus` NaN (never negative or infinite).
- [ ] Known-bad: a coordinate with `tau == 0.0` (built directly, as the existing `gate` helper builds its `Autocorrelation`) is a shortfall in the same way, and `convergence_json` gives `parameters[d]["ess"] == 0.0` and `["chain_taus"] is None` for it.
- [ ] A posterior document built from such a chain (through `posterior_document` or the existing test helper that builds one) passes `json.dumps(document, allow_nan=False)` and `write_posterior` writes both files.
- [ ] For such a coordinate `Shortfall.reason(target)` contains its `tau` formatted as `{tau:.4g}`; the test asserts the kinds, the numeric fields and that substring, nothing else of the sentence.
- [ ] Known-good: `TestAutocorrelation`, `TestConvergenceGate`, `TestStepLimit` and `TestStoredThinning` pass with no assertion changed (the `gate` helper may gain a `tau` argument); a chain with `tau > 0` gives the same `ess`, `chain_taus` and shortfalls as before, shown by those tests passing.
- [ ] The four text items are done: no `a diagnostic` in `split_rhat`'s docstring, the `window_found` text and `stretch_sampler`'s `settings:` line state what is described above, and `report_posterior`'s all-converged line names the conditions (the reviewer reads the diff).
- [ ] No stored artifact is read or written; `FORMAT_VERSION` is still 2; `tests/test_code_versions.py` passes unmodified.
- [ ] A grep over the added lines for a campaign label or a `docs/dev` citation is empty (recorded in `validation.md`).
- Inputs: `tau` any finite positive value, zero, a negative value, NaN or infinity; `draws` a positive integer. A tiny positive synthetic `tau` for which `draws / tau` overflows is outside the declared input domain and is not guarded.
- Behaviour that must not change: every coordinate with `tau > 0`; the sampler's stop rule and thresholds; the `posterior.json` layout.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/posterior.py`
  - `bench/mimic-bench/tests/test_posterior.py`
- Functions/classes/components allowed to change: `Autocorrelation.ess` and its attribute text, `shortfalls`, `convergence_json`, `Shortfall.reason`, `split_rhat`'s docstring, `stretch_sampler`'s docstring, `report_posterior`'s all-converged line, and one shared helper for the guarded `chain_taus` if the Developer adds one.
- Tests allowed or expected to change: `test_posterior.py` (new cases next to `TestAutocorrelation` and `TestConvergenceGate`; the `gate` helper's signature).

### Explicit Non-Goals
- Any change to the window rule, `WINDOW_C`, `MIN_CHAIN_TAUS`, `RHAT_MAX`, the sampler or `posterior.json`'s format; a floor on `tau`.
- The `cli.py` and launcher texts (Slice 6) and the benchmark's reading of `posterior.json` (Slice 9).
- Any change to the campaign store, binary or dossier, to the calibration spec files, or to any `CODE_VERSIONS` entry.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: easy
- Recommended Developer: `claude-sonnet-5-5`, medium effort

### Validation Plan
- Tests to add/update: the cases above in `test_posterior.py`.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_posterior.py'` and the same with `-p 'test_code_versions.py'`; `mimic_venv/bin/python3 -m black --check` and `mimic_venv/bin/python3 -m isort --check-only` on the changed Python files; `make tests-bench` (delegated to a subagent, `./mimic` built so no with-Mimic class skips).
- Lint (differential, via the `lint` skill): required.
- Manual checks: none against the store; `validation.md` records that no stored artifact is read.

### Rollback Path
- Revert the slice's commit. No stored state is written by the slice.

---

## Slice 2: Run-time inputs: retry, backups, paths, check, rounds, provenance

### Intended Change
- Six follow-ups to the run-time-input rule in `bench/mimic-bench/mimic_bench/store.py` (a record's latest attempt records `run_inputs`; a key whose recorded inputs differ is refused). No run key, `RECORD_VERSION` or stored record changes; no production store records `run_inputs` yet (the campaign's 22,272 records have none), which is why the hash definition in (c) can still be corrected without a version.
- (a) Narrow the refusal. `StoreCommand.refuse_changed_run_inputs` and `StoreCommand.process` refuse today whatever the latest attempt's status, so a run that failed because an input was broken cannot be retried after the fix. A key whose latest attempt is `failed`, `unverified` or `interrupted` and whose run-time inputs changed is now re-run under the normal status rules (`unverified` and `interrupted` are re-run, `failed` is skipped without `--retry-failed` and re-run with it), and each re-run appends an attempt recording the current `run_inputs`, only when no earlier attempt of that key passed (an attempt passed when it is `verified`, or `failed` only by a reduction, the rule `StoreCommand._run_passed` applies to the latest attempt); the record then holds no reduction. A key whose latest attempt passed, or that has any earlier passed attempt, is refused as before, naming the role, because its earlier reductions were made under the superseded inputs and reductions are not yet bound to attempts. The retry-flag matrix above is `run`'s: `run_round` keeps `retry_failed=False` until Slice 12 and honours `reuse_failures`, so an `unverified` latest attempt in a benchmark round follows that exception (reused as a failure, not re-run) and a `failed` one is skipped. `changed_run_inputs` and the readers that use it (`training_data`, `rescore.incompatibility`, `confirm`) are unchanged.
- (b) `_model_data_files` skips a name ending `~` and a suffix in `.orig`, `.bak`, `.rej`, `.swp`, `.tmp`, so an editor backup is no data file and creates no role; `.cie` tables still are.
- (c) The `simulation_info` hash leaves out the two path-valued keys `input.simulation_dir` and `input.snapshot_list_file` (their content is already hashed by `inputs_sha256`), so a relocation edit refuses nothing; the mid-command check (`StoreInputs.files`, on the file's bytes) is unchanged. State the exclusion and its reason in `store.py`'s module docstring.
- (d) `check_command` (`benchmark.py`) refuses, as a refused input (`BenchmarkError`, exit 1) naming each changed role, a stored run whose latest attempt records `run_inputs` that differ from `run_time_inputs(spec)`, before writing anything; a run recording none is judged as before, and `check.json` gains no field (its re-check comparison would otherwise refuse every existing check). `rescore_document`'s `compatible_with` gains `run_inputs`, the current ones it judged against (`Expected.run_inputs`).
- (e) `run_round` and `_round_locked` accept `expected_run_inputs` and refuse, as `run_set` does (`PlannedKeysChanged` naming each role, before any set's design is stored or any key run; input preparation may still refresh the tree-hash cache). `benchmark_command` takes the `run_time_inputs(spec)` snapshot before its emulator check (`check_emulator_current`) and passes it to `run_searches`, which hands it to every round's guard, outside the settings hash, so a run-time input edited after the emulator was accepted, or between rounds, stops the command (`BenchmarkStopped`) naming the role and runs nothing under the new file. The stop says to restore the file or use a new store: `run_searches`' `PlannedKeysChanged` handler appends "a benchmark whose run keys change needs new --seeds" only to a changed-run-key stop, never to this one (the mechanism that tells them apart is the Developer's). Nothing is recorded in `benchmark.json`.
- (f) `environment._bench`'s `git status` also covers the three hashed helpers outside the package, `plot/mimic-plot/hdf5_reader.py`, `plot/mimic-plot/output_schema.py` and `observations/mimic_observations.py`, so `local_changes` is true when one is edited; the module docstring and the bench README's mention of what `local_changes` covers say so.
- `TestRunSetUnchanged` re-records the three `record.json` digests once, because (c) changes the `simulation_info` hash that each record's `run_inputs` holds; its other literals, `GOLDEN_KEYS` and `RUN_SET_RESULTS_SHA256` stay. The F21 text items are Slice 12's, not here.
- Expected about +60 package lines and +140 test lines; the reviewer flags a large overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] (a) After a key whose attempts all failed or were `unverified` (none passed), with the latest `failed` or `unverified`, and an edit of `omega_matter` in the fixture root's `simulation_info.yaml`, `run --retry-failed` re-runs the key and the new attempt records the new `simulation_info` hash; without `--retry-failed` a `failed` key is skipped as a failed key and an `unverified` one is re-run; no command reports `run-time inputs changed` for it.
- [ ] (a) A key whose latest attempt is `verified`, or failed only by its reduction, under changed inputs is still refused naming the role, with and without `--retry-failed`, its `record.json` byte-unchanged; `refuse_changed_run_inputs` and `process` apply the same gate, shown through `run` and through `run_round`.
- [ ] (a) Control: a key with a `verified` attempt under inputs A, then a `failed` attempt, then changed inputs, is refused naming the role, with and without `--retry-failed`, and its `record.json` is byte-unchanged (an earlier passed attempt refuses it although the latest failed). The kept-output half of `test_the_refusal_comes_before_a_kept_output_reduction_and_a_failed_attempt` is unchanged; its failed-attempt half is rewritten to the new rule.
- [ ] (b) `solar.cie~`, `solar.cie.orig` and `solar.cie.bak` below `modules/` create no `data:` role and, added after a run, refuse nothing; `solar.cie` still refuses when edited (a known-good and known-bad pair).
- [ ] (c) Editing `input.simulation_dir` or `input.snapshot_list_file` changes no `run_inputs` value; editing `omega_matter` changes `simulation_info`; a path-only edit while a command runs is still reported by the mid-command check.
- [ ] (d) `check --run KEY` on a run whose recorded `run_inputs` differ exits 1 naming the role and writes no `check.json`; a run recording none is checked exactly as before and `check.json`'s fields are unchanged (the existing check tests pass unmodified); `rescore.json`'s `compatible_with.run_inputs` equals the current run-time inputs.
- [ ] (e) A round given `expected_run_inputs` that differ raises `PlannedKeysChanged` naming each role with no design stored and no run started; a benchmark whose `simulation_info.yaml` is edited between two rounds (the test edits it from a patched `run_round` after the first) stops with `BenchmarkStopped` naming the role, and the second round runs nothing.
- [ ] (e) A benchmark whose `simulation_info.yaml` is edited after the emulator check and before the first round stops with `BenchmarkStopped` naming the role and runs nothing, and the stop's message names restoring the file or a new store and not `--seeds`.
- [ ] (f) In a temporary git repository, `local_changes` is false when clean and true after an edit of each of the three helper files in turn; `environment()`'s `bench` keys are unchanged.
- [ ] `GOLDEN_KEYS`, every run key and `CODE_VERSIONS` are unchanged; in `TestRunSetUnchanged` only the three `record.json` digests are re-recorded (the diff shows no other literal changed); `tests/test_code_versions.py` passes unmodified.
- [ ] The bench README rows and paragraphs that state the rule (the *Run-time inputs* and *Reuse* text, the `check` and `rescore` sections, the benchmark's exit-2 list, the *What invalidates what* row) and `store.py`'s module docstring state (a) to (e); a grep over the added lines for a campaign label or a `docs/dev` citation is empty; `make check-docs` exits 0.
- Inputs: a spec whose simulation package has a `simulation_info.yaml`; run-time input mappings as `run_time_inputs` returns them.
- Behaviour that must not change: the reuse of a record without `run_inputs`; the refusal for a passed latest attempt; every run key; the mid-command check on bytes; the bytes of every existing `check.json` and `benchmark.json`.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/store.py`
  - `bench/mimic-bench/mimic_bench/benchmark.py`
  - `bench/mimic-bench/mimic_bench/rescore.py`
  - `bench/mimic-bench/mimic_bench/environment.py`
  - `bench/mimic-bench/tests/test_store.py`
  - `bench/mimic-bench/tests/test_benchmark.py`
  - `bench/mimic-bench/tests/test_rescore.py`
  - `bench/mimic-bench/tests/test_environment.py`
  - `bench/mimic-bench/README.md`
- Functions/classes/components allowed to change: in `store.py`, `StoreCommand.process`, `StoreCommand.refuse_changed_run_inputs`, `_model_data_files` and its suffix constants, `_run_time_digests` (the projection of the parsed `simulation_info`), `run_round`, `_round_locked` and the module docstring; in `benchmark.py`, `check_command` (the refusal only), `benchmark_command` (taking the snapshot before the emulator check) and `run_searches` (accepting and passing the inputs, and the stop's remedy text); `rescore.rescore_document`; `environment._bench` and the module docstring.
- Tests allowed or expected to change: new cases in `test_store.py` (the five store rules, with the re-recorded `record.json` digests of `TestRunSetUnchanged`), `test_benchmark.py` (check refusal, rounds, the snapshot before the emulator check), `test_rescore.py` (`compatible_with`) and `test_environment.py` (a temporary repository).

### Explicit Non-Goals
- Any change to a record format, a run key, `RECORD_VERSION`, `check.json`'s or `benchmark.json`'s fields, or the readers' use of `changed_run_inputs`; stamping any stored record.
- The F21 text items and the fold of `run_set` into `run_round` (Slice 12); a link retargeted between `.` and `..` (accepted); recording each hashed helper's live SHA-256 in `environment`.
- Any `CODE_VERSIONS` bump, the campaign store, binary and dossier, and the calibration spec files.

### Risk Flags
- Risky surfaces touched: persistence (store reuse rule; the `simulation_info` hash definition)
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: `claude-sonnet-5-5`, high effort

### Validation Plan
- Tests to add/update: the cases above.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_store.py'` and the same with `-p` set to `test_benchmark.py`, `test_rescore.py`, `test_environment.py` and `test_code_versions.py`; `mimic_venv/bin/python3 -m black --check` and `mimic_venv/bin/python3 -m isort --check-only` on the changed Python files; `make check-docs`; `make tests-bench` (delegated to a subagent, `./mimic` built so no with-Mimic class skips).
- Lint (differential, via the `lint` skill): required.
- Manual checks: the before and after `TestRunSetUnchanged` digests of the three records, in `validation.md`.

### Rollback Path
- Revert the slice's commit. The slice writes no store itself; a store filled while it was in force holds `run_inputs` under the new `simulation_info` hash definition, which the reverted code would compare unequal, so such a store must not be used after a revert.

---

## Slice 3: Validate the calibrations file; legible report figures

### Intended Change
- Add `bench/mimic-bench/tests/test_calibrations.py`, a test of every `bench/calibrations/*.yaml` that reads only repository files (never the run store, which is not in the repository). It holds one function, `calibration_failures(document, repo_root)`, returning the list of what is wrong, applied to each file by glob so a later file is covered. It checks: each of `fit_definition`, `spec`, `template` and `parameter_ranges` has a `path` that exists under the repository root and a `sha256` equal to that file's SHA-256 now; the `template` and `parameter_ranges` paths are the ones the spec loader resolves for that spec (`spec.template`, and `models/<spec model>/parameter_ranges.yaml`, `metadata.RANGES_FILENAME`); the spec loads (`load_calibration_spec`) and `model`, `simulation` and `tree_files` agree with it and `substeps` lies in the spec's SubSteps range (or equals its fixed value); the fit loads against the spec and its identity equals the recorded `fit_definition.identity`; `parameters` names equal the spec's searched parameters in order and each value lies inside its declared range (inclusive). Today all of these hold for `sage16-fit-core-ss10.yaml` (the four SHAs match, the fit identity is `75a317c04005518a60a55f61d1b9c15fb5d4f7ce765dfc2e0880bf211ebdc340`, the 13 values are inside their ranges, `substeps` 10 is inside (10, 50)).
- Why first: Slice 4 edits the bytes of the ranges file and must re-record its SHA in the calibrations file; this test makes a forgotten re-record fail.
- `report.py` `heldback_figure`: one legend entry for all held-back points ("held back: every matched row") and one for the run, instead of one entry per point (24 to 40 per statistic hide the data); the row numbers leave the legend (the check's JSON holds them); the points are still drawn one per matched row, offset apart along x.
- `report.py` `corner_figure`: the colour scale runs from 0 to the largest finite grid fraction over all the region's pair grids (shared by every panel, so panels stay comparable), and to 1.0 when no finite fraction is positive (an empty region, all-NaN grids) or the region is the whole box (every fraction 1); the colourbar keeps its label. With a region volume near 0.0125 the current fixed 0 to 1 scale draws every panel near-uniform.
- Tests: rewrite `TestFigures.test_a_multi_row_column_plots_each_row_as_a_held_back_point` in `test_report.py` (it pins the per-point labels) to assert the points and the two legend entries; add the corner-scale cases. Figure tests assert data and limits, not PNG bytes.
- Expected about +20 package lines and +140 test lines (about 60 for the calibrations test); the reviewer flags a large overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] `calibration_failures` returns an empty list for `bench/calibrations/sage16-fit-core-ss10.yaml` as it stands, and the test runs with the campaign volume unmounted.
- [ ] Known-bad controls on a copy of the loaded document, each returning a failure that names the section or key at fault: one altered `sha256` in each of the four file sections (a table-driven case of four); a `template` or `parameter_ranges` path that is not the spec's; a changed `fit_definition.identity`.
- [ ] `heldback_figure` for the three-point check of the existing fixture has exactly two legend entries, one of them the run and one the held-back points, while its axes still hold one held-back point per matched row at distinct x positions.
- [ ] `corner_figure` on a hand-built set of pair grids whose largest finite fraction is 0.25 gives every drawn panel colour limits `(0.0, 0.25)`; on grids that are all 0 or all NaN, and on a grid that is all 1.0, the limits are `(0.0, 1.0)`; NaN cells do not change the maximum.
- [ ] Existing report tests (`TestFigures` write test, the report's file-set test) pass; the report text and `report.json` are unchanged by the slice (no report function other than the two figures changes).
- [ ] No stored artifact is read or written and no calibration spec byte changes (`git diff --stat -- 'bench/mimic-bench/specs/*-calibration.yaml'` is empty).
- [ ] A grep over the added lines for a campaign label or a `docs/dev` citation is empty (recorded in `validation.md`).
- Inputs: pair grids of fractions in [0, 1] or NaN; a calibrations document as the YAML loader returns it.
- Behaviour that must not change: the figures' names, the report's tables, every identity.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/report.py`
  - `bench/mimic-bench/tests/test_report.py`
  - `bench/mimic-bench/tests/test_calibrations.py` (new file)
- Functions/classes/components allowed to change: `report.heldback_figure`, `report.corner_figure`; in the new test file, `calibration_failures` and its cases.
- Tests allowed or expected to change: the one rewritten figure test and new figure cases in `test_report.py`; the new `test_calibrations.py`.

### Explicit Non-Goals
- The sensitivity summary matrix and the module map (Slice 23); the benchmark figures; any report text or JSON field.
- Editing `bench/calibrations/sage16-fit-core-ss10.yaml` (Slice 4 re-records its SHAs), any spec file, or reading the store.
- Any `CODE_VERSIONS` bump, the campaign store, binary and dossier.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: easy
- Recommended Developer: `claude-sonnet-5-5`, medium effort

### Validation Plan
- Tests to add/update: `test_calibrations.py` (new) and the figure cases in `test_report.py`.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_calibrations.py'` and the same with `-p 'test_report.py'`; `mimic_venv/bin/python3 -m black --check` and `mimic_venv/bin/python3 -m isort --check-only` on the changed Python files; `make tests-bench` (delegated to a subagent, `./mimic` built so no with-Mimic class skips).
- Lint (differential, via the `lint` skill): required.
- Manual checks: none; no stored artifact is read.

### Rollback Path
- Revert the slice's commit. No stored state is written by the slice.

---

## Slice 4: Weight rules, real reasons, fit headers and labels outside the specs

### Intended Change
- Runs after Slice 3: editing the ranges file changes its bytes, so this slice re-records `parameter_ranges.sha256` in `bench/calibrations/sage16-fit-core-ss10.yaml`, and Slice 3's test proves it. No calibration spec file is edited (a spec's raw bytes are its identity and carry into every stored analysis), and neither are `sage16-fit-core.yaml` and `sage16-check-heldback.yaml`: `check.json` and `benchmark.json` record their bytes and compare them on a rerun, so their headers join the observation work with the spec labels, and the fit's SHA-256 in the calibrations file is not re-recorded. Fit and check files' comments are in no identity (their `note:` values are), but their bytes are recorded as above.
- `models/sage16/parameter_ranges.yaml`: replace the shared placeholder `reason:` of the searched parameters with a statement of the range rule, except `RecycleFraction` and `Yield`, whose entries the ranges work rewrites and which stay unchanged. The rules, computed against the template's shipped values: `SfrEfficiency` (0.05), `FeedbackEjectionEfficiency` (0.3), `ReIncorporationFactor` (0.15), `RadioModeEfficiency` (0.08), `BlackHoleGrowthRate` (0.015) and `QuasarModeEfficiency` (0.005) a factor 5 either side; `StarFormingDiskFactor` and `FeedbackReheatingEpsilon` (both 3.0) a factor 5 below and 3.33 above; `ThresholdSatDisruption` (1.0) a factor 4 either side; `ThresholdMajorMerger` (0.3) from 0.1 to 0.5, a factor 3 below and 1.67 above; `FracZleaveDisk` from 0 to 0.6, the shipped 0 being the physical lower bound. Each reason says the range is a design choice about the shipped value, not a literature bound, and carries no measured number.
- `models/sham/parameter_ranges.yaml` and the quoted copy of its first reason in `docs/DEVELOPER-GUIDE.md`: the label prefix goes from every `reason:` and the header comment; the two stay equal.
- Headers: `sage16-fit-smf.yaml` drops its `T5` and decision labels (it is the second fit definition for `rescore`: the z = 0 stellar mass function alone, the same bins, error model, weight, `sigma_disc` and cut as its entry in `sage16-fit-core.yaml`); `sham-fit.yaml` drops its decision label. `sage16-fit-core.yaml` and `sage16-check-heldback.yaml` keep their headers, `PROVISIONAL` included, as does the bench README's matching wording. The calibrations file's line-16 comment no longer names a campaign; its `receipt:` data block stays.
- Labels in prose outside the package and tests: `CHANGELOG.md` (the three entries naming the campaign, `n10` and `n14` receipts: replace by a sentence that the receipts are in the campaign's dossier, not in the repository) and `docs/USER-GUIDE.md`'s paragraph before the remake recipe. Labels in package docstrings and in tests are the docstring and test slices' (34 to 40); `mimic-bench.py` and the `cli.py` docstring go in Slice 6.
- Weight rules: add a short list of six one-sentence rules under `## The Bench` in `docs/DEVELOPER-GUIDE.md`, worded as rules for new code: one home per rule (the README for the user, a docstring only for a contract the code cannot show); no reader without a writer and no compatibility code before a release has written the format; identity by explicit version, never by source bytes; tests assert outcomes, not wording; a capability a campaign needs goes into the product with its controls, not into a parallel campaign script; run a differential structural-health check on each bench change (the `code-health` skill where it is available). Add two bullets to `docs/STYLE-GUIDE.md`'s Python Docstrings: an `Attributes:` block states a unit, formula or invariant the field's name does not; a docstring, comment, message or document never carries a campaign label (a decision, work-item or finding number) or cites a development plan.
- F3: the list of when to run `make tests-bench` in `docs/DEVELOPER-GUIDE.md` (Testing), in the bench README's *Controls and tests*, in `AGENTS.md` and in the Bench row of `.agents/skills/mimic-change-control/SKILL.md` adds `observations/mimic_observations.py` (the bench imports it; it is one of the fourteen hashed files), one clause each.
- `bench/mimic-bench/VISION.md`: principle 3's bullet no longer says the ranges file gives one placeholder reason for most parameters; it says `RecycleFraction` and `Yield` still carry a placeholder, their ranges not being settled.
- Expected about +40 lines of YAML, +30 lines of Markdown and a test of about -5 lines net; no package line.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] Each of the eleven rewritten sage16 `reason:` values is non-empty and states the rule in the Intended Change for its parameter (the reviewer checks each against the file's range and the template's default); the `RecycleFraction` and `Yield` entries are unchanged.
- [ ] `test_metadata.py` no longer pins one reason string for every searched parameter: it asserts the eleven reasons are non-empty and each states its rule, and still asserts the held parameter's reason, the ranges, scales and flags.
- [ ] The identities are unmoved: reducer-set `3e915d45ec500d596516ea4b0247882f0140e655cda7f4c20ad429c68302171d`, fit `75a317c04005518a60a55f61d1b9c15fb5d4f7ce765dfc2e0880bf211ebdc340` and the check definition's identity as `test_code_versions.py` and `test_fit_definition.py` assert them, with those tests passing unmodified.
- [ ] `bench/calibrations/sage16-fit-core-ss10.yaml` records the new SHA-256 of `parameter_ranges.yaml`, and Slice 3's `test_calibrations.py` passes; its other fields, the fit's SHA-256 included, are unchanged.
- [ ] No calibration spec file changed (`git diff --stat -- 'bench/mimic-bench/specs/*-calibration.yaml'` is empty), and `sage16-fit-core.yaml` and `sage16-check-heldback.yaml` are byte-unchanged (`git diff --stat` on them is empty).
- [ ] The label pattern (a `D`, `T`, `W` or `E` followed by digits, a node name `n0x` or `n1x`, `finding` and a number, `PROVISIONAL`, and a campaign named `calibration`) matches none of: the `sage16-fit-smf.yaml` and `sham-fit.yaml` headers, the sham ranges file, `docs/DEVELOPER-GUIDE.md`'s quoted block (which equals the sham file's first reason), the calibrations file's comments, the three `CHANGELOG.md` entries or `docs/USER-GUIDE.md`'s paragraph before the recipe; the two unchanged placeholder reasons and the calibrations `receipt:` data are the only remaining matches in the changed files (recorded in `validation.md`).
- [ ] The six rules are in the Developer Guide under `## The Bench` as one sentence each, the two docstring bullets are in the style guide, and `observations/mimic_observations.py` is in all four `make tests-bench` lists; prose is not hard-wrapped; no `docs/dev` citation is added.
- [ ] `VISION.md`'s principle 3 bullet names the two remaining placeholders and nothing else is removed from it; `make check-docs` exits 0.
- Inputs: not numerical; no input domain to declare.
- Behaviour that must not change: every identity, run key and stored artifact; the ranges, scales and `searched` flags.

### Authorized Surface
- Files allowed to change:
  - `models/sage16/parameter_ranges.yaml`
  - `models/sham/parameter_ranges.yaml`
  - `bench/mimic-bench/specs/sage16-fit-smf.yaml` (header comment only)
  - `bench/mimic-bench/specs/sham-fit.yaml` (header comment only)
  - `bench/calibrations/sage16-fit-core-ss10.yaml` (the ranges SHA and a comment)
  - `bench/mimic-bench/tests/test_metadata.py`
  - `bench/mimic-bench/README.md`
  - `bench/mimic-bench/VISION.md`
  - `docs/DEVELOPER-GUIDE.md`
  - `docs/STYLE-GUIDE.md`
  - `docs/USER-GUIDE.md`
  - `CHANGELOG.md`
  - `AGENTS.md`
  - `.agents/skills/mimic-change-control/SKILL.md`
- Functions/classes/components allowed to change: none in the package; the `REASON_SEARCHED` constant and `test_sage16_package_declares_the_fourteen_entries` in `test_metadata.py`.
- Tests allowed or expected to change: `test_metadata.py` only.

### Explicit Non-Goals
- Any calibration spec file (`bench/mimic-bench/specs/*-calibration.yaml`: their labels and notes are batched with the observation work, with the headers of `sage16-fit-core.yaml` and `sage16-check-heldback.yaml`); a `note:` value in a fit or check file (it is in the fit identity); the `RecycleFraction` and `Yield` reasons and any range value.
- Labels in package docstrings (Slices 34 to 37), in tests (Slices 38 to 40), in `mimic-bench.py` and `cli.py` (Slice 6) and in `tests/specs/mini-store-test.yaml` (Slice 8); the calibrations file's `receipt:` data block.
- A label-grep test (blocked until the specs are edited); any `CODE_VERSIONS` bump; the campaign store, binary and dossier.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: easy
- Recommended Developer: `claude-sonnet-5-5`, medium effort

### Validation Plan
- Tests to add/update: `test_metadata.py` as above; Slice 3's `test_calibrations.py` must pass unmodified.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_metadata.py'` and the same with `-p` set to `test_calibrations.py`, `test_code_versions.py`, `test_fit_definition.py` and `test_second_packages.py`; `mimic_venv/bin/python3 -m black --check` and `mimic_venv/bin/python3 -m isort --check-only` on `test_metadata.py`; `make check-docs`; `make tests-bench` (delegated to a subagent, `./mimic` built so no with-Mimic class skips).
- Lint (differential, via the `lint` skill): required.
- Manual checks: the label grep and the `git diff --stat` of the spec, fit core and check files, recorded in `validation.md`.

### Rollback Path
- Revert the slice's commit; the calibrations file's ranges SHA reverts with the file. No stored state is written; the two files whose bytes `check.json` and `benchmark.json` record and compare on a rerun, `sage16-fit-core.yaml` and `sage16-check-heldback.yaml`, are not edited by this slice.

---

## Slice 5: Delete what nothing uses

### Intended Change
- Delete, in the package, what no production code reads, with the tests that exist only for it. No stored artifact is written differently: the written `benchmark.json` stays format 3, run keys and record bytes are unchanged.
- Format 2 of `benchmark.json`: the readers of `check`, `confirm` (`_benchmark_best_key` in `benchmark.py`) and `report` (`_load_benchmark`) accept exactly `BENCHMARK_FORMAT_VERSION` (3); `READABLE_BENCHMARK_FORMATS` and the `format_version != 2` branch in `report.py` go; the parser help text of `--benchmark` in `cli.py` says format 3. The two stored format-2 files of a pilot fit stop being readable by those three commands (they are not the record; say so in `validation.md`). Tests: `tests/benchmark_format_2.json`, `as_format_2`, `key_paths`, `layout_differences`, `COPIED_FIELDS` and `BENCHMARK_FORMAT_2` in `common.py`, and the format-2 tests in `test_benchmark.py` and `test_report.py` go; the acceptance test of the readers becomes "accepts 3, refuses others".
- `tests/lm_polish_base.py` (the retired Levenberg-Marquardt polish, 381 lines) and the 16 tests that exist only to exercise it in `test_polish.py` (`TestLinearStep`, `TestRejection`, `TestBox`, `TestDampingAndFreezing`, `TestStops` except `test_sum_of_squares`, the LM line of `TestConstants`, `Recorder` and `linear`). The ridge and valley controls port to the product polish `mimic_bench.polish.run`, measured with probes: `run` from each of the three old-start-rule bests (seeds 31, 32, 33) reaches score 21.000000000 within 1e-9 in 69 to 74 runs; on valleys A and B (20 starts each) a full `run` ends with `S <= 0.15` in 45 percent and 80 percent of starts, and `run(..., max_iterations=3)` in 0 percent and 25 percent. The known-good bound is on that share of starts, set with margin so the full run passes and the 3-iteration run fails the same bound; the ridge's known-bad is the old start rule without a polish, as now. `TestRidge`'s polished-swarm known-good (`Ridge.swarm(polished=True)`, which calls the Levenberg-Marquardt polish) is ported to the product polish like the other ridge controls.
- `tests/test_removed.py` (the removal guard) and `TestObligations` in `test_benchmark.py` go; its three behaviour tests move to a new `tests/test_cli.py`: `--help` lists exactly the nine commands, an unknown command exits 2, and `run` meeting a `CaptureError` prints `error: <message>` and exits 2 without a traceback.
- `mimic_bench/manifest.py` goes: `write_manifest`, `parse_manifest`, `check_manifest` and `ManifestError` have no production caller (the store writes its own manifest). `MANIFEST = "manifest.sha256"` moves into `store.py`, whose module docstring ("manifest.py's format") and `StoreManifest` docstring ("as :mod:`mimic_bench.manifest` writes them") stop naming the deleted module; `ManifestError` leaves `cli.py`'s `STAGE_ERRORS`; the two manifest tests of `test_removed.py` and `TestManifests` (with `write_two_manifests`) in `test_boundary.py` go. The manifest's format and the README's `shasum -a 256 -c` instruction stay true.
- Five unreferenced names go: `Registry.column_transform` (`extensions.py`, hashed), `CAPABILITIES` (`component_contracts.py`, hashed), `INPUT_PATH` and `CALIBRATION_OWNED_PATHS` (`runfile.py`; its sentence describing the owned keys folds into the module docstring) and `TRR_KINDS` (`polish.py`); the docstrings that name them are reworded. The extension-contract Protocol classes, `LOG_MASS_UNITS` and `register_target_function` stay (documented or used by an extension).
- Documentation made false: the bench README (the sentence that `check`, `confirm` and `report` read format 2 and 3, the `manifest.py` row of the module map, the sentence naming the removal guard), `CHANGELOG.md` (the two entries naming `test_removed.py` and the format-2 fixture), and `bench/mimic-bench/VISION.md` principle 5's clause that the tool still carries code and formats nothing uses (the manifest clause stays for Slice 11).
- Expected about -230 package lines and about -3,000 test lines (about -2,150 for the format-2 material, -700 for the LM material, -230 for `test_removed.py`, -110 for `TestObligations`, -110 for the manifest tests, +150 for the new and ported tests); about 26 fewer tests. The reviewer flags a deletion that is not in this list.
- Any edit to one of the fourteen identity files follows the bump rule in `bench/mimic-bench/mimic_bench/code_versions.py`: this slice bumps no version; a behaviour-neutral or absent-when-unused edit re-records that file's fingerprint only.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] `check --benchmark`, `confirm --benchmark` and `report --benchmark` accept a `benchmark.json` of `format_version` 3 and refuse 1, 2, 4, the text "3", `true` and an absent field, in one table-driven test that asserts the class (`BenchmarkError` for the first two commands, `ReportError` for the third) and that the message holds the accepted version 3 and the found value's `repr`.
- [ ] No `READABLE_BENCHMARK_FORMATS`, `as_format_2`, `layout_differences`, `key_paths`, `COPIED_FIELDS`, `BENCHMARK_FORMAT_2`, `lm_polish_base`, `TestObligations`, `test_removed` or `benchmark_format_2.json` remains anywhere in the repository outside `docs/dev/` and `archive/`, by whole-word grep (so `test_removed_property_fails_generation` in `tests/integration` is not a match; grep recorded).
- [ ] Ridge: from each of the three old-start-rule bests `run` reaches 21.0 within 1e-9 and within `MAX_RUNS`, and a swarm followed by the product polish (the ported `Ridge.swarm(polished=True)` known-good) agrees at the minimum's score; the existing known-bad (old start rule without a polish fails the agreement rule by at least 1.2 times) is unchanged.
- [ ] Valleys A and B: the full `run` meets a bound on the share of starts with `S <= 0.15` that the iteration-capped `run(..., max_iterations=3)` fails in both problems (the measured shares are recorded in `validation.md` beside the bounds chosen); no test imports Levenberg-Marquardt code.
- [ ] `tests/test_cli.py` holds the three relocated behaviour tests and they pass; `mimic_bench/manifest.py` is gone, `store.py` defines `MANIFEST`, nothing imports `mimic_bench.manifest` and `store.py` names no `manifest.py`, and `TestRunSetUnchanged` and the store manifest tests pass with their literals unchanged.
- [ ] The five names are gone and a whole-word grep for each (`column_transform` among them, so a longer name is not a match) over `bench/`, `docs/` (outside `docs/dev/`) and `README` files is empty; `START_RULE_VERSION == 2` is still asserted (in `test_search.py`).
- [ ] `tests/test_code_versions.py` passes with exactly the `extensions.py` and `component_contracts.py` fingerprints re-recorded in `code_versions.py` (`CODE_VERSIONS` still all 1, the reducer-set identity of the `sage16` spec still `3e915d45ec500d596516ea4b0247882f0140e655cda7f4c20ad429c68302171d`); the diff to `code_versions.py` is those two fingerprint literals only.
- [ ] The suite's test count is recorded in `validation.md` at the slice's start and end, with no with-Mimic class skipped; `GOLDEN_KEYS` and `RUN_SET_FILES` are unchanged.
- [ ] If the campaign store is mounted, a read-only listing records the `format_version` of every `benchmarks/*/benchmark.json` (expected 9 of format 3, 2 of format 2, 2 of format 1), and `validation.md` states which stop being readable; if not mounted it says so.
- [ ] The README, `CHANGELOG.md` and `VISION.md` edits above are made and `make check-docs` exits 0; a grep over the added lines for a campaign label or a `docs/dev` citation is empty.
- Inputs: not numerical beyond the polish controls' fixed seeds and problems.
- Behaviour that must not change: the written `benchmark.json`; every identity, run key and record byte; the store manifest's bytes; the commands' exit statuses.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/benchmark.py`
  - `bench/mimic-bench/mimic_bench/report.py`
  - `bench/mimic-bench/mimic_bench/cli.py`
  - `bench/mimic-bench/mimic_bench/runfile.py`
  - `bench/mimic-bench/mimic_bench/polish.py`
  - `bench/mimic-bench/mimic_bench/search.py` (the `GENERATION` docstring's cross-reference to `TRR_KINDS` only)
  - `bench/mimic-bench/mimic_bench/store.py`
  - `bench/mimic-bench/mimic_bench/manifest.py` (deleted)
  - `bench/mimic-bench/mimic_bench/extensions.py`
  - `bench/mimic-bench/mimic_bench/component_contracts.py`
  - `bench/mimic-bench/mimic_bench/code_versions.py` (fingerprint rows only)
  - `bench/mimic-bench/tests/benchmark_format_2.json` (deleted)
  - `bench/mimic-bench/tests/lm_polish_base.py` (deleted)
  - `bench/mimic-bench/tests/test_removed.py` (deleted)
  - `bench/mimic-bench/tests/test_cli.py` (new file)
  - `bench/mimic-bench/tests/common.py`
  - `bench/mimic-bench/tests/test_polish.py`
  - `bench/mimic-bench/tests/test_benchmark.py`
  - `bench/mimic-bench/tests/test_report.py`
  - `bench/mimic-bench/tests/test_boundary.py`
  - `bench/mimic-bench/tests/test_store.py`
  - `bench/mimic-bench/README.md`
  - `bench/mimic-bench/VISION.md`
  - `CHANGELOG.md`
- Functions/classes/components allowed to change: `READABLE_BENCHMARK_FORMATS`, `_benchmark_best_key`, `report._load_benchmark` and the `format_version != 2` branch, the `--benchmark` help strings, `STAGE_ERRORS`, the manifest module and its `MANIFEST` constant, the two `store.py` docstring references to the deleted module, the five named names and the docstrings that mention them (including the `search.GENERATION` docstring's cross-reference to `TRR_KINDS`).
- Tests allowed or expected to change: the deletions and relocations above; the ported ridge and valley controls in `test_polish.py`; the reader-acceptance test in `test_benchmark.py`; `test_cli.py` (new).

### Explicit Non-Goals
- The write-only record fields (`reduction_failures`, the attempt's copies, `recovered`, `written_utc`, `volume`): deleting them changes record bytes for little gain; they stay.
- The names that are unreferenced by production code but used by tests (`region.implausibility`, `posterior.log_prior`, `search.run_search`, `swarm.minimise`, `polish.TRR_STOP_REASONS`, test hooks), the extension-contract Protocol classes, `LOG_MASS_UNITS`; any docstring rewrite beyond the lines naming a deleted name (Slices 34 to 37); the manifest being updated once per command (Slice 11).
- Renumbering the written format, any change to what a file computes, any `CODE_VERSIONS` bump; the campaign store, binary and dossier; the calibration spec files.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: `claude-sonnet-5-5`, medium effort

### Validation Plan
- Tests to add/update: `test_cli.py` (new), the ported polish controls, the table-driven reader test.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_cli.py'` and the same with `-p` set to `test_polish.py`, `test_benchmark.py`, `test_report.py`, `test_boundary.py`, `test_store.py`, `test_code_versions.py` and `test_search.py`; `mimic_venv/bin/python3 -m black --check` and `mimic_venv/bin/python3 -m isort --check-only` on the changed Python files; `make check-docs`; `make tests-bench` (delegated to a subagent, `./mimic` built so no with-Mimic class skips).
- Lint (differential, via the `lint` skill): required (it also catches an import left behind by a deletion).
- Manual checks: the grep of each deleted name, the start and end test counts, the measured valley shares and ridge values, and the read-only listing of stored benchmark formats, in `validation.md`.

### Rollback Path
- Revert the slice's commit. No stored state is written; the two stored format-2 files are untouched and become readable again by `check`, `confirm` and `report`.

---

## Slice 6: One home for command documentation

### Intended Change
- The README's *Commands* section is the one home of every command's usage, options and exit statuses: it already has, for each of the nine commands, a usage block, a description and a 0/1/2 list, and its option names equal the parser's for all nine (checked). The launcher and `cli.py` module docstrings repeat all of it, and the launcher's copy is already stale (it lacks `--starts`, `--start-separation`, `--polish-max-iterations` and `--polish-max-runs` of `benchmark`).
- `bench/mimic-bench/mimic-bench.py`: replace the module docstring (about 410 lines) with a short usage: the name, one purpose sentence, `python bench/mimic-bench/mimic-bench.py <stage> [options]` and a pointer to `--help` and to the bench README's *Commands*; it lists no stage names (the parser supplies them, so a later command needs no launcher edit); under 25 lines. The code below it is unchanged.
- `bench/mimic-bench/mimic_bench/cli.py`: replace the module docstring (about 274 lines) with under 10 lines: the entry point, the exit-status contract in one sentence (0 success, 1 a refused input, 2 anything else) and the pointer. Its first line stays one line, `Command-line entry point of the bench: ``mimic-bench.py <stage>```, because `build_parser` uses `__doc__.split("\n")[0]` as the `--help` description.
- `README.md`: rewrite the sentence of the *Commands* intro that points at the two docstrings for "the full exit-status lists"; the per-command lists stay and are not enlarged (the README lists the main cases, the code is the authority). The unreadable-record exit cases are already in the README's run entries.
- Tests: delete the assertions that read launcher or `cli.__doc__` text: `test_the_usage_text_documents_sensitivity` (`test_sensitivity.py`) and `test_the_usage_text_documents_both_forms` (`test_validation.py`) go, and the launcher-fragment loops of the two `test_usage_mistakes_exit_2_and_usage_text` tests (`test_posterior.py`, `test_region.py`) go, their exit-2 assertions staying. Add to `tests/test_cli.py` (created by Slice 5) one test that parses the first usage block under each `### <command>` heading of the README for `--option` names and compares the set with the parser's option strings for that command (excluding `--help`): it passes now, and its control fails (a copy of the README text with one option removed).
- The ragged line in the old `cli.py` docstring and the launcher text that still names a decision label go with the docstrings; nothing is ported into the README.
- Expected about -650 package lines (launcher about -400, `cli.py` about -265) and about -15 test lines net (about -45 deleted, +30 added); the reviewer flags prose ported into the README as an overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] The launcher's module docstring is under 25 lines and `cli.py`'s module docstring under 10; neither holds an option list, a stage list or an exit-status list of a stage; `git diff` shows the launcher's code (the import and `main` call) unchanged.
- [ ] `mimic-bench.py --help` exits 0 and still lists exactly the nine commands (Slice 5's `--help` test passes unmodified), and its first description line is the one-line first line of `cli.__doc__`.
- [ ] No test reads `mimic-bench.py` or `cli.__doc__` text: a grep of `bench/mimic-bench/tests/` for `__doc__` and for `read_text` on the launcher's path is empty; the exit-2 assertions of the four edited tests are unchanged.
- [ ] The README/parser agreement test passes for all nine commands, and fails on the control, a copy of the README text with one `--option` removed from one usage block (reported with the command and the option at fault).
- [ ] The README *Commands* intro no longer says the exit-status lists are in the module docstrings; the per-command usage blocks and exit lists are unchanged apart from that sentence.
- [ ] Parser options, defaults, help strings and exit statuses are unchanged (the existing command tests pass with no assertion on them changed).
- [ ] A grep for a campaign label or a `docs/dev` citation over `mimic-bench.py`, `cli.py` and the README's added lines is empty, and the label that the old launcher docstring carried is gone with it (recorded in `validation.md`).
- [ ] `make check-docs` exits 0.
- Inputs: not numerical; no input domain to declare.
- Behaviour that must not change: every option, default and exit status; the nine commands; `--help`'s command list.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic-bench.py`
  - `bench/mimic-bench/mimic_bench/cli.py` (module docstring only)
  - `bench/mimic-bench/README.md`
  - `bench/mimic-bench/tests/test_cli.py`
  - `bench/mimic-bench/tests/test_sensitivity.py`
  - `bench/mimic-bench/tests/test_validation.py`
  - `bench/mimic-bench/tests/test_posterior.py`
  - `bench/mimic-bench/tests/test_region.py`
- Functions/classes/components allowed to change: the two module docstrings; the four named tests; the new agreement test and its control.
- Tests allowed or expected to change: as listed.

### Explicit Non-Goals
- Porting the docstrings' exit-status detail or option semantics into the README; any parser, option or default change.
- The other docstrings of `cli.py` and every other module (Slices 34 to 37); the `--store` flag (Slice 8).
- Any `CODE_VERSIONS` bump, the campaign store, binary and dossier, and the calibration spec files.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: easy
- Recommended Developer: `claude-sonnet-5-5`, medium effort

### Validation Plan
- Tests to add/update: `test_cli.py` (the agreement test and its control); the four edited tests.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_cli.py'` and the same with `-p` set to `test_sensitivity.py`, `test_validation.py`, `test_posterior.py` and `test_region.py`; `mimic_venv/bin/python3 -m black --check` and `mimic_venv/bin/python3 -m isort --check-only` on the changed Python files; `make check-docs`; `make tests-bench` (delegated to a subagent, `./mimic` built so no with-Mimic class skips).
- Lint (differential, via the `lint` skill): required.
- Manual checks: none; the greps in the criteria are recorded in `validation.md`.

### Rollback Path
- Revert the slice's commit. No stored state is written by the slice.

---

## Slice 7: Fast tests and library-independent goldens

### Intended Change
- Fast fake runs. A test that runs the fake `./mimic` pays a subprocess start of about 0.15 to 0.4 s (mostly importing numpy, h5py and yaml), and the suite starts it hundreds of times: `test_store.TestRunRound` makes 82 process starts in about 15 s, a single `TestBenchmarkCommand` test 57 in about 7 s (counted by wrapping `subprocess.Popen`). Add to `tests/common.py` a test-side in-process runner: a patch of `mimic_bench.capture.CaptureRunner.start` that, when the root's `./mimic` is a fake (its text contains `from common import run_fake_mimic`: both the standard fake script and `test_store.FIXED_FAKE_MIMIC`), runs `run_fake_mimic` in the calling thread and returns a finished stand-in with `wait()` and `returncode`, never registered in the runner's running set (so `halt` cannot signal it); every other executable goes to the real `Popen`. The patched `start` honours `runner.reason` first, under the runner's lock, and returns `None` after a halt exactly as `CaptureRunner.start` does, so a halted command starts no fake run; a direct assertion covers it (a halted fake `start` returns `None` and launches nothing), because the existing halted-run regression (`test_a_halted_runner_leaves_kept_output_and_its_record_untouched`) never reaches `start` and stays as it is. An exception raised inside the in-process fake becomes a non-zero return code on the stand-in, as the subprocess's traceback gives. No product change.
- `run_fake_mimic` takes the root and an output stream explicitly (defaulting to the working directory and standard output, as the subprocess entry uses them), so the in-process run changes no process-global state: the store runs keys in a thread pool, and a working-directory or `sys.stdout` change would race. The log line it prints is byte-identical to the subprocess's, so `mimic.log` digests hold.
- A test that sleeps, sends SIGINT or SIGTERM, kills, or checks process groups (the `sleep` mode and the signal tests of `test_store.py`) restores the real runner, and the in-process runner raises on a root whose mode file names `sleep`, so a missed opt-out fails loudly rather than hanging or signalling the test process.
- Adopt it, by a class-level `setUp`, only in classes that the Developer's measured before-times show launch-bound (the likely ones: `test_store.py`'s `TestRunRound`, `TestFailedKeys`, `TestStoreRules`, `TestRunTimeInputs`, `TestUnreadableRecords`; `test_benchmark.TestSearchControls` (about 960 launches, the largest class of the suite), `TestBenchmarkCommand` and `TestConfirm` (about 360); `test_rescore.TestRescore`; `test_extensions.TestRunCommand`; the fixture builds of `test_report.py`, `test_region.py` and `test_posterior.py`). The three with-Mimic classes keep the real `./mimic`. Class-level fixtures (`setUpClass`, built once and read-only) are in scope for the dominant classes (`TestSearchControls`, `TestConfirm`, `TestBenchmarkCommand`) wherever their tests do not mutate the shared fixture; a test that mutates it keeps its own.
- Library-independent goldens (`TestRunSetUnchanged` in `test_store.py`): the design records (`designs/*.json`) hold the installed `numpy` and `scipy` versions (`store.py` writes both), so the test fails on another version; normalise those two fields in `run_set_fingerprint`'s `normalise` before hashing and re-record the two `designs/*.json` literals once; no other literal moves.
- F5, in `test_code_versions.py` and the `code_versions.py` module docstring (text only; no fingerprint changes): the reducer-set bump note says that a bump re-records the reduction file names and `record.json` digests in `RUN_SET_FILES` and `RUN_SET_RESULTS_SHA256` always (each result summary's `planned_with` carries the reducer-set identity), not "if a summary moves"; the note is appended on `golden_failure`'s no-entry branch too; the guard's known-bad control for `reducers.py` asserts the note appears.
- The stated bench-suite time ("about 9 min", "~9 min") is updated to the measured value where it is stated: `AGENTS.md`, `docs/DEVELOPER-GUIDE.md` (Testing), the `Makefile` help line and the comment above `tests-bench`, `.agents/skills/mimic-validation-and-qa/SKILL.md` and `.agents/skills/mimic-change-control/SKILL.md`.
- Order: after Slice 2 (which re-records the three `record.json` digests); this slice re-records only the two design digests.
- Expected about +80 test lines in `common.py`, about -40 net elsewhere, no package line; the suite's wall time falls as the criteria below state.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] The full `make tests-bench` wall time, measured back to back on one host, falls by at least 30 percent (the target is about five minutes); `validation.md` records both times.
- [ ] The suite's test count is unchanged apart from the controls below.
- [ ] A halted runner starts no fake run: with the in-process runner active, `runner.start` after `halt` returns `None` and launches nothing.
- [ ] An exception raised inside the in-process fake gives the stand-in a non-zero `returncode`.
- [ ] The in-process run writes the same output as the subprocess: `TestRunSetUnchanged` passes with its literals under the real runner, and a second test runs the same sequence with the in-process runner active and passes with the same literals (the equivalence control).
- [ ] A root whose mode file is `sleep` or `sleep@<key>` is refused by the in-process runner with an error; the sleep, SIGINT and SIGTERM tests of `test_store.py` (the process-group tests) use the real runner and still pass; the three with-Mimic classes are unchanged.
- [ ] `TestRunSetUnchanged` passes with `numpy.__version__` and `scipy.__version__` patched to `9.9.9` (a new test); only `designs/prop-a.json` and `designs/test.json` are re-recorded and the diff shows no other literal changed; `test_known_bad_a_changed_record_is_seen` still fails the comparison for the cause it states.
- [ ] The F5 note names the reduction file names, the records' digests and `RUN_SET_RESULTS_SHA256`, has no conditional, appears in both `golden_failure` branches for the reducer set, and the `reducers.py` known-bad control asserts it; `git diff` of `code_versions.py` is docstring lines only and `tests/test_code_versions.py` passes with no fingerprint or `CODE_VERSIONS` change.
- [ ] The five files above state the measured suite time and no longer say "about 9 min" or "~9 min" for `make tests-bench`; `make check-docs` exits 0.
- [ ] A grep over the added lines for a campaign label or a `docs/dev` citation is empty (recorded in `validation.md`).
- Inputs: the fake `./mimic`'s modes (`exit1`, `unverified`, `bad_unit`, `commit=`, `version=`, `touch_tree`, `sleep`) with `sleep` real-runner only.
- Behaviour that must not change: every record, log and result a fake run writes; the real-process tests; the three with-Mimic classes; every run key and `GOLDEN_KEYS`.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/tests/common.py`
  - `bench/mimic-bench/tests/test_store.py`
  - `bench/mimic-bench/tests/test_code_versions.py`
  - `bench/mimic-bench/mimic_bench/code_versions.py` (module docstring only)
  - `bench/mimic-bench/tests/test_benchmark.py`
  - `bench/mimic-bench/tests/test_rescore.py`
  - `bench/mimic-bench/tests/test_extensions.py`
  - `bench/mimic-bench/tests/test_report.py`
  - `bench/mimic-bench/tests/test_region.py`
  - `bench/mimic-bench/tests/test_posterior.py`
  - `AGENTS.md` (the stated suite time)
  - `docs/DEVELOPER-GUIDE.md` (the stated suite time)
  - `Makefile` (the help line and the comment above `tests-bench`)
  - `.agents/skills/mimic-validation-and-qa/SKILL.md` (the stated suite time)
  - `.agents/skills/mimic-change-control/SKILL.md` (the stated suite time)
- Functions/classes/components allowed to change: `run_fake_mimic`'s signature and the new runner patch in `common.py`; `run_set_fingerprint`'s `normalise` and the design literals of `RUN_SET_FILES`; `REDUCER_SET_BUMP_NOTE`, `golden_failure` and the `reducers.py` known-bad control; the `code_versions.py` docstring paragraph on the reducer-set bump.
- Tests allowed or expected to change: the class setups of the adopting classes, the new equivalence, halted-start, exception, refusal and library-independence tests.

### Explicit Non-Goals
- Any product change (`capture.py` and `store.py` gain no injection point); the message-wording rewrites (Slices 38 to 40); the with-Mimic classes; any edit to the five documents above beyond the stated time.
- Re-recording any golden other than the two design digests, `GOLDEN_OUTPUTS` entries, or any `CODE_VERSIONS` value or fingerprint.
- The campaign store, binary and dossier; the calibration spec files.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: `claude-sonnet-5-5`, high effort

### Validation Plan
- Tests to add/update: the equivalence, halted-start, exception, refusal and library-independence tests above.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_store.py'` and the same with `-p` set to `test_code_versions.py`, `test_benchmark.py`, `test_rescore.py`, `test_extensions.py`, `test_report.py`, `test_region.py` and `test_posterior.py`; `mimic_venv/bin/python3 -m black --check` and `mimic_venv/bin/python3 -m isort --check-only` on the changed Python files; `make tests-bench` (delegated to a subagent, `./mimic` built so no with-Mimic class skips), once before the first edit and once after, for the timings; `make check-docs`.
- Lint (differential, via the `lint` skill): required.
- Manual checks: the before and after timings of the whole suite, and the two re-recorded design digests, in `validation.md`.

### Rollback Path
- Revert the slice's commit. No stored state is written; the suite returns to subprocess launches and the two design digests to their previous literals.

---

## Slice 8: A store named on the command line

### Intended Change
- The spec's `store:` is the one place a machine path lives, and a shipped spec's bytes are an identity (the calibrations file records the `sage16` spec's SHA-256), so a store elsewhere could not be used without editing it, and `report` then refuses every record made under the shipped spec. Add an override that leaves the spec file untouched: a top-level `--store PATH` of `mimic-bench.py` (before the stage word) and the environment variable `MIMIC_BENCH_STORE`. Precedence: the flag, then the variable, then the spec's `store:`. An empty variable is ignored; an empty `--store ""` is a usage mistake (exit 2). A relative override is made absolute against the working directory (unlike the spec's own, which is relative to the spec file).
- Mechanism, one seam: `calibration_spec.load_calibration_spec` applies the override after parsing (the loaded spec's `store` replaced; `spec.source` and its bytes unchanged), which covers all eleven command bodies and in-process callers; `cli.main` places the flag's value in the variable for the duration of the call and restores the previous state (variable absent, or its previous value) on every exit path, an error included. `--help` states that the flag must precede the stage.
- The suite must not depend on the owner's shell: `tests/common.py` removes `MIMIC_BENCH_STORE` from the environment at import, so an exported variable cannot redirect the tests into a real store.
- Tests that assert the campaign's path stop: `test_second_packages.py` drops `WORKSPACE_STORES` and the two `spec.store.parent` assertions (asserting the store's directory name where one is wanted); `tests/specs/mini-store-test.yaml`'s `store:` becomes a relative placeholder with an honest comment (the tests replace it; a hand run passes `--store`).
- Documentation: `docs/USER-GUIDE.md`'s *Where results are kept* and the remake recipe take the reader's own store (`STORE=<your store>`) and pass `--store "$STORE"` before `report` and quote every other expansion in the recipe (`"$STORE/emulators/$EMU/..."` and the rest), not only `"$STORE"`, the three sentences saying `STORE` cannot differ from the shipped spec's go, the recipe's citations of code by line number (`cli.py`, `report.py`) become citations by function name, and the paragraph says the override leaves the spec's bytes (so the records made under it are still accepted); the bench README's workspace paragraph and the `store` row of the spec table state the flag, the variable and the precedence; `bench/mimic-bench/VISION.md` principle 6's bullet loses the clause that the shipped specs name one machine's store (the other clauses stay).
- Expected about +30 package lines and about +50 test lines (about -10 removed); the reviewer flags a per-stage flag or a signature change to the command functions as an overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] The three shipped specs and every other spec file are byte-unchanged (`git diff --stat -- bench/mimic-bench/specs` is empty), and `git grep -n '/Volumes/' -- bench ':!bench/mimic-bench/specs' docs/USER-GUIDE.md` is empty (recorded).
- [ ] With the override set, each shipped spec loads with `spec.store` equal to it and `spec.source` bytes and SHA-256 unchanged; with none set, `spec.store` is the spec's own, resolved as before.
- [ ] Precedence is tested as a table: flag over variable over spec; an empty variable gives the spec's store; `--store ""` exits 2; a relative `--store` resolves against the working directory.
- [ ] `cli.main(["--store", T, "run", "--spec", MINI, "--set", "test"])` against the fake root fills `T` and creates nothing at the spec's own `store:` path; afterwards `os.environ` holds exactly what it held before, on success and when the command raises; `--store` after the stage word exits 2.
- [ ] `report` against an override store succeeds where the spec's own store does not exist, and without the override refuses (`ReportError`, exit 1, naming the store directory), as a known-good and known-bad pair.
- [ ] `test_second_packages.py` and the test spec name no campaign path; `tests/common.py` clears `MIMIC_BENCH_STORE` at import (grep and a read of the diff), and `test_code_versions.py` and `test_package.py` pass.
- [ ] The USER-GUIDE recipe passes `--store "$STORE"` and quotes every shell expansion in it, no sentence there says `STORE` is fixed, the README states flag, variable and precedence, and `VISION.md`'s principle 6 bullet keeps its other clauses; `make check-docs` exits 0.
- [ ] A grep over the added lines for a campaign label or a `docs/dev` citation is empty (recorded in `validation.md`).
- Inputs: a path text; the variable's text, possibly empty.
- Behaviour that must not change: every recorded hash and artifact layout; the spec's own resolution of `store:`; every command's arguments.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/calibration_spec.py`
  - `bench/mimic-bench/mimic_bench/cli.py`
  - `bench/mimic-bench/tests/common.py`
  - `bench/mimic-bench/tests/test_second_packages.py`
  - `bench/mimic-bench/tests/test_calibration_spec.py`
  - `bench/mimic-bench/tests/test_cli.py`
  - `bench/mimic-bench/tests/test_report.py`
  - `bench/mimic-bench/tests/specs/mini-store-test.yaml`
  - `bench/mimic-bench/README.md`
  - `bench/mimic-bench/VISION.md`
  - `docs/USER-GUIDE.md`
- Functions/classes/components allowed to change: `load_calibration_spec` and one constant for the variable's name; `cli.build_parser` (the top-level flag) and `cli.main` (setting and restoring the variable).
- Tests allowed or expected to change: new override and precedence cases in `test_calibration_spec.py`, the `cli.main` and restore cases in `test_cli.py`, one `report` pair in `test_report.py`, the two assertions in `test_second_packages.py`.

### Explicit Non-Goals
- Editing a shipped spec, a per-stage flag, a `store=` argument threaded through the command functions, moving or copying any store, reading two stores in one command.
- The executable's lineage (Slice 16), cross-platform sharing, and any change to what a spec hash covers.
- Any `CODE_VERSIONS` bump, the campaign store, binary and dossier.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: easy
- Recommended Developer: `claude-sonnet-5-5`, medium effort

### Validation Plan
- Tests to add/update: the cases above.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_calibration_spec.py'` and the same with `-p` set to `test_cli.py`, `test_report.py`, `test_second_packages.py`, `test_package.py` and `test_code_versions.py`; `mimic_venv/bin/python3 -m black --check` and `mimic_venv/bin/python3 -m isort --check-only` on the changed Python files; `make check-docs`; `make tests-bench` (delegated to a subagent, `./mimic` built so no with-Mimic class skips).
- Lint (differential, via the `lint` skill): required.
- Manual checks: the `git grep` of `/Volumes/` and the spec-file diff, recorded in `validation.md`; no command is run against the campaign store.

### Rollback Path
- Revert the slice's commit. No stored state is written; a store named only through the flag or variable is an ordinary store and stays usable under the spec's own `store:`.

---

## Slice 9: One reader for region.json and posterior.json; widths from the summary

### Intended Change
- Today `region.json` is parsed and checked by three code paths (`region.read_region` for `--previous`, `benchmark.load_region_inputs`, `report._load_region`) and `posterior.json` by two (`benchmark.load_region_inputs`, `report._load_region`), each with its own error class and a different subset of checks. The benchmark also re-summarises the stored draws (`PosteriorRecord.chain`, thinned to every k-th step once more than `posterior.MAX_STORED_STEPS` = 30,000 steps are retained) where the report reads the summary `posterior.json` records over the full retained chain. After this slice each file is parsed and validated in one function and the benchmark reads the recorded summary.
- `region.py`: `RegionRecord` moves here from `benchmark.py` (fields unchanged). `read_region_directory(directory, spec, fit, *, emulator=None, reducer_identity=None, error=RegionError)` is the one reader of a region directory's `region.json`. `read_region` stays the one parse of the file; `_region_fields` takes the error class. Each shared reader returns the bytes it validated beside the record (`RegionRecord` and `PosteriorRecord` carry them, and the posterior's draws file's bytes too), so `report` registers those bytes through `Record.register` and reads no file a second time. The function applies the union of the checks the three old readers made: format and `_region_fields`, spec file SHA-256, fit identity, reducer-set identity and emulator when given, searched parameters equal the spec's, SubSteps a positive integer, `ranges` into `bounds` (a malformed entry refused). The benchmark-only SubSteps checks (the spec's range, `check_region_substeps`) stay in `benchmark.py`. `region --previous` keeps its file-path interface (`region(..., previous=Path)` still calls `read_region`) and shares only the format and fields check (`_region_fields`: the `region.json` format version and its required fields); it makes none of the spec file SHA-256, fit-identity-against-the-spec, reducer-set, emulator, searched-parameter or `ranges` checks that `read_region_directory` makes, because it makes none today (it compares the two regions' fit definitions and SubSteps with each other, in `region_change`).
- `posterior.py`: `PosteriorRecord` moves here and gains `summary`, a `Summary` rebuilt from the document. `read_posterior(directory, region, spec, fit, *, reducer_identity=None, error=PosteriorError)` is the one reader of `posterior.json`: `refuse_format` first, then the union of the old checks (recorded spec SHA-256, fit identity, reducer-set identity when given, region SHA-256 equal to `region.sha256`, searched parameters, inert name and column, levels, summary rows exactly the searched parameters in order then the inert coordinate, draws SHA-256, chain shape, finiteness and unit range). `summary_of` and `check_summary_rows` move here from `report.py` and read a plain mapping (a missing or non-numeric value is `error`). A new `searched_summary(summary)` drops the inert row and its row and column of the correlation matrix. The levels a consumer needs stay that consumer's check (`report.LEVELS`; the 0.68 and 0.90 intervals the benchmark reads).
- `benchmark.py`: `load_region_inputs` keeps its name, signature and its order of refusals (files present first, naming those absent) and becomes a composition of the two readers with `error=BenchmarkError` plus the SubSteps checks. `posterior_classes(posterior, parameters, width_threshold, r_threshold)` returns the same `(summary, classes)` pair, now `classify(searched_summary(posterior.summary), ...)`; widths, classification and `agreement` read that summary, and the stored draws give the swarm's start points only (`PosteriorRecord.samples`). `run_searches`, `benchmark_command` and `_finish` are otherwise unchanged. `report.py`: `_load_region` calls the two readers with `error=ReportError` and wraps the documents in `Record`; its own `region.npz` reading stays, and its classes come from `classify` on the record's summary. The `PosteriorRecord` docstring and the report's draws section say the stored draws may be thinned.
- README `benchmark` section: one sentence saying widths, classification and agreement come from the summary `posterior.json` records, the stored draws giving the starts. Order: after Slice 5 (format 2 reading gone) and before Slice 13, which moves this code's neighbours; Slices 17 to 22 read any field they add through these readers.
- Must not change: the bytes of any written file other than a new benchmark's and a new polish set's name, every swarm set name, the exit status of every refusal (1), `swarm_hash` (it holds no width), and any of the fourteen identity files (none is edited).
- A new benchmark gets a new directory and new polish sets, never an old one's: `POLISH_START_RULE_VERSION` in `bench/mimic-bench/mimic_bench/search.py` goes from 1 to 2 (its docstring says what version 2 changed: the widths the start rule reads come from the posterior's summary), because the widths feed the polish start rule and widths taken from the summary of a thinned posterior can differ from widths taken from its draws. `polish_hash` hashes the version, so new polish sets are renamed; `search_settings` carries it (`start_rule_version`) and `settings_hash` hashes `search_settings`, so a new benchmark lands in a new directory. No stored polish set or `benchmark.json` is rewritten, and a rerun under the same inputs never rewrites a stored `benchmark.json` whose SHA-256 a confirmation or calibration file records. `swarm_hash` and the swarm sets do not hold the version and are reused.
- Expected about -120 package lines and -50 net test lines; the reviewer flags a large overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] Neither `benchmark.py` nor `report.py` reads or parses `region.json` or `posterior.json`; `region.read_region` holds the only parse of the first and `posterior.read_posterior` the only parse of the second (the grep is recorded in `validation.md`).
- [ ] A table-driven test per artifact has one row per distinct shared check of the union above, each row exercised through one applicable reader (`read_region_directory` or `read_posterior`) and asserting the class and that the message names the field or file at fault (a bytes-versus-draws mismatch, a posterior of another region SHA-256, a summary whose rows are not the searched parameters then the inert one, a region of another spec file, fit identity or searched parameters, and the rest of the union are rows); one CLI refusal per command (`region --previous`, `benchmark`, `report`) reaches exit status 1 through `cli.main`, and the `--previous` pair below is the one compatibility case.
- [ ] Control that passes: for one stored posterior, `posterior_classes` (benchmark) and the report's classes are equal on every field (`constrained`, `degenerate`, width, `max_abs_r`, partners) for every searched parameter, by construction of one summary.
- [ ] Known-good and known-bad for F12: a posterior whose stored draws are thinned (k > 1) while its summary is of the full chain, with `--width-threshold` set between a parameter's full-chain 90% width and its thinned-draw width, classifies that parameter as the summary says; the unmodified code, run once on the same fixture, classifies it the other way (recorded in `validation.md`).
- [ ] `searched_summary` of a summary of three searched parameters and the inert one returns three rows and the leading 3 x 3 block of the correlation matrix, equal to it exactly.
- [ ] On a fixture benchmark run before and after the edit, `swarm_hash`, every swarm set name and the `constrained` list are equal exactly, and each `classification` width and `max_abs_r` agrees to 1e-12 relative (the Developer records the unmodified results once, before editing).
- [ ] `POLISH_START_RULE_VERSION == 2` (`tests/test_search.py`'s assertion of 1 is updated); for the same inputs `polish_hash` and `settings_hash` differ from their pre-slice values (recorded once before editing), `swarm_hash` and the swarm set names are unchanged, and rerunning the fixture leaves the earlier `benchmark.json`'s bytes identical in its own directory.
- [ ] `region --previous` still takes a file path and refuses, through the shared `_region_fields`, a file of another format or with a missing field; a previous region of another spec file or searched parameters (checks it does not make today) is not newly refused (a known-good and a known-bad pair).
- [ ] `summary_of` and `check_summary_rows` are defined once, in `posterior.py` (the report's copies are gone), the report's classes are computed by `classify` on the summary the shared reader returns, and `report` registers the bytes the shared readers returned (the reviewer reads the diff: no second read of either file).
- [ ] If the campaign store is mounted, read-only: `read_region_directory` and `read_posterior` accept every directory under `/Volumes/Scratch/calibration-campaign/workspace/store/sage16-millennium-0-7/regions/` that holds `region.json`, `posterior.json` and `posterior-draws.npz` and whose fit identity is `75a317c04005518a60a55f61d1b9c15fb5d4f7ce765dfc2e0880bf211ebdc340` under the campaign spec; a directory that is refused stops the slice for the PM. If the volume is not mounted, `validation.md` says so.
- [ ] `CODE_VERSIONS` and every `code_versions.py` fingerprint are unchanged (`tests/test_code_versions.py` passes, `code_versions.py` not in the diff); `make check-docs` exits 0.
- [ ] No text added by the slice outside `docs/dev/` contains a campaign label or cites `docs/dev/` (grep over the added lines).
- Inputs: `region.json` at `region.FORMAT_VERSION` 1 and `posterior.json` at `posterior.FORMAT_VERSION` 2 as the store writes them; the summary holds the searched rows then the inert row.
- Behaviour that must not change: no refusal is dropped, and the exit status of each is as before; the report's tables and figures; the benchmark's results on an unthinned posterior up to the 1e-12 above.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/region.py`
  - `bench/mimic-bench/mimic_bench/posterior.py`
  - `bench/mimic-bench/mimic_bench/benchmark.py`
  - `bench/mimic-bench/mimic_bench/report.py`
  - `bench/mimic-bench/mimic_bench/search.py` (`POLISH_START_RULE_VERSION` and its docstring only)
  - `bench/mimic-bench/README.md`
  - `bench/mimic-bench/tests/test_region.py`
  - `bench/mimic-bench/tests/test_posterior.py`
  - `bench/mimic-bench/tests/test_benchmark.py`
  - `bench/mimic-bench/tests/test_report.py`
  - `bench/mimic-bench/tests/test_search.py` (the version assertion only)
  - `bench/mimic-bench/tests/common.py` (only a fixture helper the new tests need)
- Functions/classes/components allowed to change: `region.read_region`, `region._region_fields`, new `region.RegionRecord` and `region.read_region_directory`; `posterior.PosteriorRecord`, `posterior.read_posterior`, `posterior.summary_of`, `posterior.check_summary_rows`, `posterior.searched_summary`; `search.POLISH_START_RULE_VERSION`; in `benchmark.py`, `RegionRecord` and `PosteriorRecord` (removed), `load_region_inputs`, `posterior_classes`, `search_settings` and `polish_hash` (read the new version, no code change), `_unit_bound` and `_read_bytes` only if nothing else uses them; in `report.py`, `_load_region`, `summary_of`, `check_summary_rows`, `posterior_classes` and their callers in `_parameters_section`.
- Tests allowed or expected to change: the loader and classification tests in `test_benchmark.py` (including `test_the_classification_reads_the_searched_columns_only`, which must now rewrite the stored summary), `test_report.py` (the summary, rows and classes tests), `test_posterior.py` (the summary round trip), `test_region.py` (`read_region` users); new table-driven refusal tests and the thinned-draws control.

### Explicit Non-Goals
- The `benchmark.json` reader (Slice 10), splitting `benchmark.py` (Slice 13), any new field in `region.json`, `posterior.json` or `benchmark.json`, any change of the posterior's format version, and the report's shipped-value CDF (it keeps the stored draws).
- Any `benchmark.json` field recording the widths' source beyond the version bump, and any other change to directory naming.
- Any CODE_VERSIONS bump or edit of an identity file; writing to the campaign store, binary or dossier; the calibration spec files.

### Risk Flags
- Risky surfaces touched: stored-artifact readers; benchmark start rule inputs; persistence (a version bump that renames new polish sets and benchmark directories)
- Approval needed before implementation: no
- Difficulty: hard
- Recommended Developer: `claude-opus-5-5`, high effort

### Validation Plan
- Tests to add/update: the table-driven refusal tests, the equal-classes control, the thinned-draws control and the unthinned before/after comparison above.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_region.py'` and the same for `test_posterior.py`, `test_benchmark.py`, `test_report.py` and `test_code_versions.py`; `mimic_venv/bin/python3 -m black --check` and `mimic_venv/bin/python3 -m isort --check-only` on the changed Python files; `make check-docs`; `make tests-bench` delegated to a subagent (about 9 minutes, `./mimic` built so no with-Mimic class skips).
- Lint (differential, via the `lint` skill): required.
- Manual checks: the read-only campaign-store acceptance above (reads only, takes no lock, writes nothing).

### Rollback Path
- Revert the slice's commit; no stored artifact is written or changed by it, so nothing survives a revert.

---

## Slice 10: One reader for benchmark.json

### Intended Change
- After Slice 5 the three readers of `benchmark.json` each accept exactly `BENCHMARK_FORMAT_VERSION` (3) but parse the file separately: `_benchmark_best_key` for `check`, `read_benchmark_best` for `confirm` (which reads the same bytes a second time to compare them), `report._load_benchmark`. After this slice one function in `benchmark.py` reads the file once and the three callers add only what is theirs.
- `read_benchmark_file(path, spec, *, error=BenchmarkError) -> tuple[dict, bytes]` reads the bytes once and raises `error` unless the file is a JSON object whose `format_version` is the int `BENCHMARK_FORMAT_VERSION` (not a bool, not a string, not absent), whose `spec.sha256` equals the SHA-256 of the spec file, whose `searched` equals the spec's searched names, and whose `best.key` matches `RUN_KEY_PATTERN`; it returns the document and the bytes. `_benchmark_best_key` is removed. `check_command` takes the key and `sha256_bytes` of the bytes from it; `check --benchmark` now also refuses a benchmark of other searched parameters, as `confirm` and `report` already do.
- `read_benchmark_best` calls it, drops its second read and its `changed while it was read` check (one read cannot change), and keeps what is its own: the best point's unit, physical and SubSteps fields, the fit identity and settings hash, and the same-file and byte comparison with the benchmark the spec's store holds in `benchmarks/<fit id>-<settings hash>/`.
- `report._load_benchmark` calls it with `error=ReportError` and wraps the document in `Record`; it keeps what is its own: reducer-set and fit identity (`_check_common`) and the region, posterior and emulator links; it no longer compares the version, searched parameters or best key itself.
- A stored `benchmark.json` is never replaced. `_finish` (the writer, in `benchmark.py`) writes `benchmark.json` only when it is absent, under the store lock it already takes; when the file is present with identical bytes it writes nothing and its last report line is `unchanged (already written)` (as `check` and `confirm` print for theirs); when present with different bytes it stops the command the way `confirm` stops for its file: `BenchmarkStopped` (exit 2) naming the file and the differing content, before writing, with no change to `benchmark_command`'s wrapper (a written `benchmark.json` is never replaced). A rerun whose content differs stops after its searches: the document records the numpy and scipy versions (a library upgrade), the fit file's SHA-256 with its comments (a byte change to the fit file), the spec and fit paths (another checkout) and, after a later slice, any field that slice adds; to rerun one moves the old benchmark directory aside. `_report`'s closing line takes whether the file was written. The README's sentence that a rerun on a full store "rewrites the same bytes" says it leaves them unchanged when the content is the same, names the four causes above for a stop, and says to move the old directory aside to rerun. Later slices that add `benchmark.json` fields (18, 20, 21) need no preservation test of their own beyond their existing criteria.
- Must not change: the written bytes of any file for a first write, the refusal exit status (1), `confirm`'s other checks, `check`'s `check.json`.
- Expected about -70 package lines and -60 test lines (the write guard adds about +15 package lines and +40 test lines); the reviewer flags a large overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] No function other than `read_benchmark_file` parses a `benchmark.json` (the parses of an already written `check.json` or confirmation are unchanged); `check_command`, `read_benchmark_best` and `report._load_benchmark` call it, and `read_benchmark_best` reads the given file once for its document (the removed second read and the removed `changed while it was read` check are visible in the diff).
- [ ] One table-driven test replaces the per-command refusal tests: unreadable file, not JSON, not an object, `format_version` 2, 4, `"3"`, `true` and absent, another spec file's SHA-256, other searched parameters, `best.key` absent or not 64 lowercase hex digits; each row is run for `BenchmarkError` (once through `check`, once through `confirm`) and `ReportError`, asserts the class and that the message names the field at fault, and exit status 1 through `cli.main` for the three commands in one row each.
- [ ] Known-good: a format-3 benchmark written by the suite's own `benchmark` run is read by `check`, `confirm` and `report` and gives the same best key in all three.
- [ ] `confirm` still refuses a benchmark that is not the file the spec's store holds (a copy elsewhere, with the same bytes) and one whose bytes differ from the store's; its best-point field refusals remain (a unit coordinate outside [0, 1], a non-finite physical value, SubSteps below 1, a missing fit identity or settings hash).
- [ ] If the campaign store is mounted, read-only: `read_benchmark_file` and `read_benchmark_best` accept `/Volumes/Scratch/calibration-campaign/workspace/store/sage16-millennium-0-7/benchmarks/75a317c04005518a60a55f61d1b9c15fb5d4f7ce765dfc2e0880bf211ebdc340-46fa78506dcc/benchmark.json` under the campaign spec and return the best key it records (recorded in `validation.md`). If the volume is not mounted, `validation.md` says so.
- [ ] `_benchmark_best_key` no longer exists; no test or module imports it.
- [ ] Known-good: rerunning a finished benchmark on a full store leaves `benchmark.json`'s bytes identical, writes nothing (its modification time is unchanged) and prints `unchanged (already written)` followed by the path.
- [ ] Known-bad: with the stored `benchmark.json` changed by one byte (and its directory otherwise as written), the same rerun raises `BenchmarkStopped` (exit 2 through `cli.main`) naming the file, and the file's bytes are as the test left them (nothing was written).
- [ ] `CODE_VERSIONS` and every fingerprint are unchanged (no identity file is edited); `check.json` and `confirm-<h>.json` bytes for a fixture are equal to the unmodified code's (recorded once before editing).
- [ ] No text added by the slice outside `docs/dev/` contains a campaign label or cites `docs/dev/`.
- Inputs: `benchmark.json` of format 3 as `benchmark` writes it.
- Behaviour that must not change: the best run `check` judges and `confirm` re-runs; the reference run's run-time-input refusal in `confirm`.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/benchmark.py`
  - `bench/mimic-bench/mimic_bench/report.py`
  - `bench/mimic-bench/tests/test_benchmark.py`
  - `bench/mimic-bench/tests/test_report.py`
  - `bench/mimic-bench/README.md`
- Functions/classes/components allowed to change: new `read_benchmark_file`; `_benchmark_best_key` (removed); `read_benchmark_best`; `check_command`'s call; `report._load_benchmark`; `_finish` (the write guard) and `_report`'s closing line.
- Tests allowed or expected to change: the reader tests of `test_benchmark.py` and `test_report.py` (including the version test Slice 5 left), merged into the table-driven test; the rerun tests; the confirm tests that assert the same-file and best-point refusals.

### Explicit Non-Goals
- Any new field in `benchmark.json`, any other change to what `_finish` computes, moving the reader out of `benchmark.py` (Slice 13), the region and posterior readers (Slice 9), and any change to `confirm`'s run path (Slice 12).
- Any CODE_VERSIONS bump or edit of an identity file; writing to the campaign store, binary or dossier; the calibration spec files.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: easy
- Recommended Developer: `claude-sonnet-5-5`, medium effort

### Validation Plan
- Tests to add/update: the table-driven refusal test and the known-good and known-bad rerun tests above.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_benchmark.py'` and the same for `test_report.py`; `mimic_venv/bin/python3 -m black --check` and `mimic_venv/bin/python3 -m isort --check-only` on the changed Python files; `make tests-bench` delegated to a subagent (about 9 minutes, `./mimic` built so no with-Mimic class skips).
- Lint (differential, via the `lint` skill): required.
- Manual checks: the read-only campaign-store read above.

### Rollback Path
- Revert the slice's commit; no stored artifact is written or changed by it.

---

## Slice 11: The manifest updated once per command

### Intended Change
- `StoreManifest.write()` walks every file under `runs/` and `designs/` and is called after every finished run (`StoreCommand._finish`, `_reduce_kept`, on worker threads, serialised by the manifest's lock), once after a round's sets are stored, at the end of every command (`_run_locked`, `_round_locked`), in `store_proposed_set` and twice in a region wave (`region.py`). A fresh instance has an empty `_seen` cache, so each command's first write rehashes the whole store (92,914 files on the campaign store, 22,272 keys), and an uncaught error after N runs leaves the manifest N runs stale. A file it cannot read (mode 0, a link loop, a link below a regular file) raises on the worker thread, so the key that had just finished is reported `error: ...`, or kills the final write with a traceback.
- Replace that with `StoreManifest.touch_run(key)` (thread-safe; records that this command wrote under `runs/<key>/`) and `StoreManifest.update(*, designs=False, report=print)`. `update` parses the existing `manifest.sha256` once; recomputes only the lines under `runs/<key>/` of the touched keys (lines of files that no longer exist are dropped) and, with `designs=True`, every line under `designs/`; writes once through `_write_atomic`. When the file is absent, unreadable or malformed (a line not `<64 hex digits>  <path>`, or a path repeated), `update` does the full walk, which is `write()`; `write()` stays, with the same path rule (hidden names skipped) and the class name `StoreManifest`. The in-memory `_seen` cache is removed.
- `touch_run` is called where a command writes under a key: the start of `StoreCommand._run` (after its early returns, before anything is cleared or written, so a partial run's cleared directory is covered), `_reduce_kept`, the reused branch of `process` when it rewrites the record (`_add_rows` changed), and the locked body's handler for a key whose processing raised. The per-run `manifest.write()` calls in `_finish` and `_reduce_kept` and the mid-round write after the sets are stored go. `_run_locked` and `_round_locked` call `manifest.update(designs=True, report=report)` in a `finally` that starts once the manifest object exists; `store_proposed_set` and the two region wave sites (the refused-wave branch keeps its report-only failure rule) call `update(designs=True)`.
- F14: an `OSError` stating or reading a path means present but unhashable: its line is omitted, it is counted, and one line `manifest: N files could not be read and are not listed` goes to `report` when N is above 0; nothing raises for it. The guarantee covers the paths `update` inspects: the touched keys' files, the design files when `designs=True`, and every file when it falls back to the full walk; a file under an untouched key is not inspected, and its old line stays. A planned key whose record is unreadable (a failed key, which wrote nothing) is inspected as touched, so its manifest lines are recomputed and the lines of files that can no longer be read are dropped. A failure writing the manifest itself still raises.
- Not changed: the format of `manifest.sha256`, run keys, record and design bytes. A directory archived by hand keeps its line until a command touches that key or `manifest.sha256` is removed (a command then rebuilds it): the README says so, and says the same after a command that was killed or whose manifest write failed (`rm manifest.sha256`, and any command rebuilds it in full).
- README (the manifest paragraph and the "covers runs and designs only" limitation) and the `store.py` and `run_round` docstrings state the new guarantee; `VISION.md`, *What the bench does not yet deliver*, Principle 5: remove the clause saying the store rewrites its manifest after every finished run (the clause on code and formats nothing uses is Slice 5's), and delete the bullet if nothing is left in it.
- Order: after Slice 5 (which removed the manifest functions nothing calls, leaving `MANIFEST`); Slice 12 folds the two locked bodies and keeps this slice's `touch_run` calls and `finally`; Slice 14 moves `StoreManifest`.
- Expected about +35 package lines and +50 net test lines; the reviewer flags a large overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] No manifest write happens per finished run: with the manifest class replaced by a counting subclass, a round of three sets with four runs makes one `update` call and `test_known_good_the_manifest_is_written_once_while_storing` is rewritten to assert that (the old 1 + 4 + 1 count is the known-bad); a `run` command and `store_proposed_set` each make one.
- [ ] On every path the update happens: a command that raises after its keys were run (a `report` callback that raises on the final counts line; the signal-halted runner) still lists those keys' files, and a region wave refused after its region was written lists the files on disk (`manifest_matches_disk`).
- [ ] Oracle, control that passes: after a normal run, a cleared partial run, a re-run key, a stored proposed set, a region wave and a round, the manifest bytes equal a from-scratch `StoreManifest(store).write()`; known-bad: a record edited after it was listed is corrected by the next command that touches its key, and the lines of a key archived by hand remain until it is touched (the documented weakening, asserted).
- [ ] Scaling proxy: with `Path.stat` and `Path.read_bytes` wrapped to count, `update` for a one-key command makes the same number of calls on a store of M keys as on one of 2M keys (the design files held equal); `write()` on the same two stores makes more on the larger (known-bad).
- [ ] F14, control that passes (the unreadable file is on a path `update` inspects: under a touched key, or any file under the full walk): a store holding one unreadable file under `runs/` (mode 0, skipped when the suite runs as root; a link loop; a link below a regular file) gets a manifest listing every other file by `update` and by `write`, one line of the form `manifest: N files could not be read and are not listed` (N the number omitted), no exception, and no key reported `error:`; the same test fails on the unmodified writer (`PermissionError`, `NotADirectoryError`), run once and recorded in `validation.md`.
- [ ] An absent or malformed manifest is rebuilt by a full walk; a well-formed one makes no walk of untouched keys (the counting proxy).
- [ ] `RUN_SET_FILES`, `RUN_SET_RESULTS_SHA256` and `GOLDEN_KEYS` are unchanged and `TestRunSetUnchanged` (whose manifest assertion is the equivalence oracle) passes without edit; `CODE_VERSIONS` and every fingerprint are unchanged.
- [ ] The README says that after a command that was killed or whose manifest write failed, removing `manifest.sha256` makes any command rebuild it in full.
- [ ] The VISION bullet is edited as above; `make check-docs` exits 0; no text added outside `docs/dev/` contains a campaign label or cites `docs/dev/`.
- Inputs: a store whose manifest is absent, well formed, or malformed; keys with 0 to a handful of files.
- Behaviour that must not change: the manifest's lines for a store written command by command; the lock, signals and results of every command.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/store.py`
  - `bench/mimic-bench/mimic_bench/region.py`
  - `bench/mimic-bench/README.md`
  - `bench/mimic-bench/VISION.md`
  - `bench/mimic-bench/tests/test_store.py`
  - `bench/mimic-bench/tests/test_region.py`
  - `bench/mimic-bench/tests/common.py` (only a helper for the synthetic stores)
- Functions/classes/components allowed to change: `StoreManifest` (`touch_run`, `update`, `write`, `_seen`); `StoreCommand._finish`, `_reduce_kept`, `_run`, `process` (the touch calls and the removed writes); `_run_locked`, `_round_locked`, `store_proposed_set`; the two wave sites of `region.region_command`; the module and function docstrings that state when the manifest is written.
- Tests allowed or expected to change: `test_the_manifest_skips_a_file_removed_while_it_is_written`, `test_known_good_the_manifest_is_written_once_while_storing`, the manifest assertions of `TestRunSetUnchanged` (none edited), and `test_region.py`'s failing-manifest mock (now a failing `update`); new oracle, scaling, F14 and rebuild tests.

### Explicit Non-Goals
- Folding `run_set` into `run_round` (Slice 12), splitting `store.py` (Slice 14), the per-command parse of every record in `StoreCommand.__init__`, any record field, and deleting write-only record fields.
- Persisting a (size, mtime) cache beside the manifest, and verifying the manifest when a command starts.
- Any CODE_VERSIONS bump or edit of an identity file; writing to the campaign store, binary or dossier (the campaign `manifest.sha256` is only parsed); the calibration spec files.

### Risk Flags
- Risky surfaces touched: persistence (the store's integrity record)
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: `claude-opus-5-5`, high effort

### Validation Plan
- Tests to add/update: the oracle, scaling-proxy, F14, rebuild and failure-path tests above, and the two rewritten tests.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_store.py'` and the same for `test_region.py` and `test_code_versions.py`; `mimic_venv/bin/python3 -m black --check` and `mimic_venv/bin/python3 -m isort --check-only` on the changed Python files; `make check-docs`; `make tests-bench` delegated to a subagent (about 9 minutes, `./mimic` built so no with-Mimic class skips).
- Lint (differential, via the `lint` skill): required.
- Manual checks: record in `validation.md` one end-to-end timing, a measurement and not an assertion: on a synthetic local store of about 20,000 keys, the seconds a one-key command takes before the slice (measured before editing) and after it; and, read-only, that the new parser reads the campaign store's `manifest.sha256` (92,914 well-formed lines when investigated) without error (parse only: `update` is never run against the campaign store). If the volume is not mounted, `validation.md` says so.

### Rollback Path
- Revert the slice's commit; a manifest written by the new code has the old format, and the old writer rebuilds it by a full walk at its next command.

---

## Slice 12: One run path, each record read once

### Intended Change
- The `run` command (`run_set`, `_run_locked`) and the benchmark's rounds (`run_round`, `_round_locked`) share about 70 lines and duplicate the signal-handler wrapper, the guard, the key planning and the per-key pool. Fold them: `run_set` and `_run_locked` are deleted, and `run_round` is the one entry. Order: after Slice 2 (which gave `run_round` the `expected_run_inputs` guard with the message `run_set` had, and narrowed the changed-run-time-inputs refusal: a key is re-run under the normal status rules only when no earlier attempt of it passed, and refused otherwise) and after Slice 11 (the per-command manifest `update` in a `finally`, `touch_run` calls); this slice keeps all three behaviours exactly.
- `RoundSet(name, design=None, provenance=None, keep=None)`: with a design it is stored as a proposed set first, as today; without one it is resolved by `store_design` (a spec set, rebuilt and compared, or an already stored proposed set), with `keep` marking the first `keep` rows as `run --keep` does. A resolve-only entry is allowed only in the single-set calls of `run` and `confirm`; `run_round` refuses one in a round of several sets (`RoundSetError` naming it) before anything is written. `run_round(spec, sets, *, workers, timeout_s, retry_failed=False, reuse_failures=False, expected_planned_with=None, expected_run_inputs=None, report)` takes `retry_failed`, which `_round_locked` passes to `StoreCommand` (it passes False today). `check_set_name` is applied to a resolve-only set before anything is written. `run_command` calls it with one resolve-only set and returns `result.sets[name].status`; `confirm_command` keeps `store_proposed_set` and then calls it with `RoundSet(set_name)`, `workers=1`, `retry_failed=True` and both `expected_*` arguments, reading `result.sets[set_name]` where it read the `SetRun`; the benchmark's call is unchanged. `SetRun`, `RoundRun`, `KeyOutcome` and the signal handling (installed before the lock, restored after it) are kept, once.
- Output has one form. The line before the pool reads `store <store>: sets <name>[, <name>...]: <rows> rows, <runs> runs, reducer set <12>, inputs <12>, snapshots <list>`; the line after reads `reused N, reduced from kept output N, run N, failed N, skipped failed N` (the `round:` prefix goes). `PlannedKeysChanged` has one message per guard, naming the sets and saying nothing was stored or run.
- Read each planned key's record once. Before the pool, `StoreCommand` classifies each distinct planned key by one `load_record` call (the public name of `_load_record`; `read_record` keeps its signature, so `training.py` is untouched): absent, unreadable with the reason, malformed, or readable; a readable record whose latest attempt passed, or that has any earlier passed attempt, and whose `run_inputs` differ is refused as Slice 2 defined, halting the runner for the command. `process` and `_run` act on that classification and read no record: `_run`'s own second lookup, the per-key backstop in `process` and its comment go, since the refusal and the per-key rule can no longer disagree. A key's classification is consulted by one worker only; the store lock is held, so no other command writes.
- Text fixes in the same functions: the command error and the `not run: ...` reason name the refused key (appended after the roles, so the existing prefixes hold); "before any work" becomes "before any run starts" in the README and the `store.py` docstring, since designs, keep marks and rows can still be written; `test_a_round_refuses_before_running_its_first_key` asserts its decisive condition (no run logged, status 2) before it unpacks `result.errors`.
- F15 and F16: `unreadable_record` takes `relative=False` as `malformed_record` does, and the benchmark's `_failure_reason` calls `load_record` and gives `unreadable run record: runs/<key>/record.json (...)` (the record relative to the store) for an unreadable record, as it does for a malformed one; the temporary-error remedy reads "run the command again (the key is then judged by the usual rules)" instead of "reused untouched"; the module docstring rule and the README run-store rule for an unreadable record list the operating-system shapes (permission denied, a link loop, a link below a regular file) beside the existing ones.
- Not changed: run keys, record, design and result bytes, the other refusal guarantees, `store_proposed_set`, the dangling-link race (a link whose target returns between hashing and the run opening it is an accepted residual; one README sentence says so).
- Expected about -130 package lines and -50 net test lines (the set-by-set equality comparisons of `TestRunRound` become tautologies and are trimmed, about -150; about +100 new); the reviewer flags a large overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] `run_set` and `_run_locked` no longer exist, and `grep -rnw run_set bench/` finds nothing (no call, import, patch or docstring names them); `run`, `confirm` and the benchmark reach the store through `run_round` only, and the handler install and restore code exists once.
- [ ] `TestRunSetUnchanged` passes with `RUN_SET_FILES` and `RUN_SET_RESULTS_SHA256` unchanged (its three entry-point calls and its docstring words are the only edit) and `GOLDEN_KEYS` unchanged: records, run files, logs, reductions, designs and the three results' summaries are byte-identical to the recorded ones.
- [ ] Each planned key's record is read once: counting `load_record` calls after the `StoreCommand` is constructed gives one per distinct planned key on a `run` and on a round, and zero from `process`, `_run` and `_reduce_kept`.
- [ ] Control: a transient read error injected on a planned stale key's single lookup is reported as `unreadable run record` (never as changed run-time inputs), nothing under that key's directory changes, no run is made for it, and the next command without the error refuses or judges it by the usual rules; the unmodified code, run once on the same test, reports it as changed run-time inputs after its scan skipped it (recorded in `validation.md`).
- [ ] Slice 2's run-time-input rule holds on the one path: a key whose latest attempt passed, or that has any earlier passed attempt, recorded under other run-time inputs is refused before any run starts, runs and reduces nothing, exits 2 with stored keys still judged, with or without `--retry-failed`; a key none of whose attempts passed, under changed inputs, follows the status rules below; `expected_run_inputs` and `expected_planned_with` raise `PlannedKeysChanged` before any set is stored or key run, for `confirm` and for each benchmark round (the existing tests, edited only for the entry point, pass).
- [ ] `process`'s per-key rules are unchanged, including reuse of a valid reduction or kept output under a `failed` latest attempt (`failed_here` after eligible reuse) and the `reuse_failures` exception; the existing tests pass unedited.
- [ ] A resolve-only entry in a round of two sets is refused with `RoundSetError` naming it, and nothing is written.
- [ ] `--keep`, `--retry-failed`, `reuse_failures`, a spec set and a stored proposed set all behave as before through `run_round`; the `run` command's last line is `reused N, reduced from kept output N, run N, failed N, skipped failed N` and its first line has the one form above (the three asserts of the old forms are updated, `test_benchmark.py`'s `round: reused` among them).
- [ ] The `error:` line and the `not run: ...` reason of an unrun key name the refused key; the README and docstring say "before any run starts"; with the pre-dispatch refusal disabled once, `test_a_round_refuses_before_running_its_first_key` fails on its first assertion (recorded), not on an unpacking error.
- [ ] F15: the failure reason `benchmark.json` records for an unreadable record starts `unreadable run record: runs/<key>/record.json (` and is the same for three spellings of the store path (the three-spelling check of the malformed case); known-bad: the unmodified code records the absolute path (recorded once). The `run` command's own message keeps the full path.
- [ ] F16: no remedy text promises the key "is reused untouched"; the docstring and README list permission denied, a link loop and a link below a regular file among the unreadable shapes, and a test makes `record.json` unreadable in each of the three ways (the first skipped as root) and asserts failed key, exit 2, directory unchanged.
- [ ] The signal tests pass for the one path (handlers installed before the lock and restored after it, on `run` and on a round); `CODE_VERSIONS` and every fingerprint are unchanged.
- [ ] `make check-docs` exits 0; no text added outside `docs/dev/` contains a campaign label or cites `docs/dev/`.
- Inputs: a spec set or a stored proposed set named alone, or proposed sets given with designs; records absent, unreadable, malformed or readable.
- Behaviour that must not change: every byte a command writes, the exit statuses of `run` and `confirm`, `store_proposed_set`'s rules, and the benchmark's rounds.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/store.py`
  - `bench/mimic-bench/mimic_bench/benchmark.py`
  - `bench/mimic-bench/README.md`
  - `bench/mimic-bench/tests/test_store.py`
  - `bench/mimic-bench/tests/test_benchmark.py`
  - `bench/mimic-bench/tests/test_report.py`
  - `bench/mimic-bench/tests/test_rescore.py`
  - `bench/mimic-bench/tests/common.py` (only a helper that runs a named set through `run_round`)
- Functions/classes/components allowed to change: in `store.py`, `run_command`, `run_set` and `_run_locked` (removed), `RoundSet`, `run_round`, `_round_locked`, `_check_round`, `StoreCommand` (`refuse_changed_run_inputs`, `process`, `_run`), `_load_record` (renamed `load_record`), `unreadable_record`, the module and function docstrings and messages named above; in `benchmark.py`, `confirm_command`'s run call and its docstring, and `_failure_reason`; in both files every import, docstring and comment that names `run_set` (`benchmark.py`'s module docstring, import and the comment in `confirm_command`; `store.py`'s module docstring and the docstrings of `PlannedKeysChanged`, `KeyOutcome`, `SetRun`, `RoundRun` and `store_proposed_set`).
- Tests allowed or expected to change: the `run_set` callers in `test_store.py`, `test_report.py`, `test_rescore.py` and the `run_set` patches in the confirm tests of `test_benchmark.py` (now `run_round`); `TestUnreadableRecords` (the read-count flakiness test, and `test_run_does_not_delete_a_directory_whose_record_exists`, rewritten to go through `process`); `TestRunRound`'s set-by-set comparison tests (trimmed); the new controls above.

### Explicit Non-Goals
- Binding a reduction to the attempt that produced it, the whole-store record parse in `StoreCommand.__init__`, the dangling-link race, record or design format changes, and any run-key change.
- Splitting `store.py` (Slice 14) and rewriting docstrings beyond the sentences named (Slice 35).
- Any CODE_VERSIONS bump or edit of an identity file (`training.py` imports `read_record` and `malformed_record`, which keep their names); writing to the campaign store, binary or dossier; the calibration spec files.

### Risk Flags
- Risky surfaces touched: concurrency and signals; store refusal guarantees; public CLI `run`
- Approval needed before implementation: no
- Independent audit required: yes
- Difficulty: hard
- Recommended Developer: `claude-opus-5-5`, high effort

### Validation Plan
- Tests to add/update: the record-read count, the transient-error control, the one-path refusal and guard tests, the F15 and F16 tests and the output-form asserts above.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_store.py'` and the same for `test_benchmark.py`, `test_report.py`, `test_rescore.py` and `test_code_versions.py`; `mimic_venv/bin/python3 -m black --check` and `mimic_venv/bin/python3 -m isort --check-only` on the changed Python files; `make check-docs`; `make tests-bench` delegated to a subagent (about 9 minutes, `./mimic` built so no with-Mimic class skips).
- Lint (differential, via the `lint` skill): required.
- Manual checks: `validation.md` records the before and after of the read-count and F15 controls against the unmodified code, the old and new `run` output lines for one fixture set, and that `TestRunSetUnchanged` literals were not edited (`git diff` of the literals empty).

### Rollback Path
- Revert the slice's commit; it writes no new stored state (records, designs and results are byte-identical), so stores written under it remain valid under the reverted code.

---

## Slice 13: Split benchmark.py along its sections

### Intended Change
- `benchmark.py` (after Slices 5, 9, 10 and 12, about 3,300 lines) holds the score, the consistency label, the held-back check, the searches, the agreement, the benchmark command, `check` and `confirm`. Split it by its section comments into modules, cut from the head, by pure moves: `scoring.py` (`RunValue`, `ScoredColumn`, `UnmaskedColumn`, `Score`, `score`, `weighted_residuals`, `Consistency`, `consistency`, `scoring_code_sha256`, `_refuse_check_definition`), `searches.py` (`SwarmPoint`, `PolishRecord`, `SwarmRun`, `run_searches`, the set naming, hashes and settings checks, `planned_keys`, `KEY_FIELDS`, `check_region_substeps`, `_failure_reason`), `agreement.py` (`ParameterAgreement`, `Agreement`, `agreement`), `check.py` (the held-back `check`, `Check*`, `check_command`, `check_document`, `checks_directory`), `confirm.py` (`BenchmarkBest`, `read_benchmark_best`, `confirm_*`, `compare_runs`, `confirm_command`) and `benchmark.py` keeping the command (`benchmark_command`, `settings_hash`, `benchmark_document`, `_finish`, the module docstring).
- A seventh module, `benchmark_base.py`, is needed because the errors, file-name and format constants, defaults and a few helpers are used by several of the others and a command module cannot be imported back without a cycle: `BenchmarkError`, `BenchmarkInterrupted`, `BenchmarkStopped`, `BENCHMARK_FORMAT_VERSION`, `FORMAT_VERSION`, the directory and file names and notes, the defaults, `default_size`, `_number`, `_read_bytes`, `_file_sha256`, `_unit_bound`, `benchmark_directory` and the benchmark-file reader of Slice 10. The rule for any name: it lives in the lowest of the seven modules that every user can import without a cycle (`benchmark_base`, then `scoring`, then `searches`, then the rest; `benchmark.py` and the two command modules `check.py` and `confirm.py` import nothing from each other). A name that crosses a module boundary loses its leading underscore; that rename, the import lines and one short module docstring per new file are the only text added.
- No re-export shim: every importer (`cli.py`, `rescore.py`, `report.py`, the tests) imports each name from the module that defines it. `rescore.py` imports `scoring` and `report.py` imports `benchmark_base`; neither imports a command module. The module docstring of `benchmark.py`, and the docstrings of moved code, move with it unrewritten (Slice 36). Docstring cross-references in the unhashed modules (`cli.py`, `rescore.py`, `store.py`) that name a moved function are updated.
- README *Module map*: rows for the seven modules in place of the single `benchmark.py` row. Order: after Slices 5, 9, 10 and 12; before Slices 20 to 22 and 28, which edit the agreement, search box and confirmation in their new modules.
- Docstrings that the move makes false are corrected in this slice (a docstring edit changes no fingerprint; the identity files and `code_versions.py` change in docstrings only): `code_versions.py`'s reference to `mimic_bench.benchmark.scoring_code_sha256`, `extensions.py`'s to `canonical_spelling`'s home, and `component_contracts.py` and `training.py`'s references to `mimic_bench.benchmark`; `tests/test_code_versions.py` passes with `code_versions.py`'s tables untouched.
- Expected package lines +/-0 (about +90 for module headers and imports) and about 70 re-pointed test lines, plus about +20 for the new import-boundary test and its control; the reviewer flags a large overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] The seven modules exist and each top-level name of the old `benchmark.py` is defined in exactly one of them; `ruff check --select F401,F811 bench/mimic-bench/mimic_bench` reports nothing for the seven (no import exists to pass a name on).
- [ ] Move equivalence, recorded in `validation.md`: the multiset of non-blank, non-comment lines outside docstrings of the old `benchmark.py` equals that of the seven modules, apart from import lines, the underscore renames (listed) and the new module docstrings (a script's output is pasted; a body edited by hand shows as a difference).
- [ ] `tests/test_code_versions.py` passes with its `SCORING_CODE_SHA256` literal `e7b4b8583504d17fe59f5ba2d6c21b77516217a5f4d2a98acecf9a11a1c0ff40` unmodified (only its import line is edited), as do `GOLDEN_KEYS` and the golden-output tests and `TestRunSetUnchanged`; the identity files and `code_versions.py` change in docstrings only, and no fingerprint row or `CODE_VERSIONS` value changes.
- [ ] An AST test asserts that `rescore.py` and `report.py` import none of `mimic_bench.benchmark`, `.check`, `.confirm` or `.searches`; known-bad: the same test on a source string importing `mimic_bench.benchmark` flags it.
- [ ] `mimic-bench.py --help` and the `--help` of `benchmark`, `check` and `confirm` are byte-identical before and after (the diff is empty and recorded), and the full suite passes with the same test count as before the slice plus the new import-boundary test and its known-bad control.
- [ ] Every `mock.patch.object(benchmark_module, ...)` and `benchmark_module.<name>` in the tests names the module that defines or looks up the name after the move (the suite passes; a patch that no longer reaches its target would fail it).
- [ ] No module of the seven exceeds 1,100 lines; the README module map lists them and `make check-docs` exits 0.
- [ ] No text added outside `docs/dev/` contains a campaign label or cites `docs/dev/`; moved text counts as moved, so a label that a docstring already carries and that moves unrewritten is not added text (its cleanup is Slice 36's).
- Inputs: none new; the slice moves code.
- Behaviour that must not change: every function body, every written file's bytes, every hash, the CLI help and exit statuses.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/benchmark.py`
  - `bench/mimic-bench/mimic_bench/benchmark_base.py` (new file)
  - `bench/mimic-bench/mimic_bench/scoring.py` (new file)
  - `bench/mimic-bench/mimic_bench/searches.py` (new file)
  - `bench/mimic-bench/mimic_bench/agreement.py` (new file)
  - `bench/mimic-bench/mimic_bench/check.py` (new file)
  - `bench/mimic-bench/mimic_bench/confirm.py` (new file)
  - `bench/mimic-bench/mimic_bench/cli.py` (imports and docstring cross-references)
  - `bench/mimic-bench/mimic_bench/rescore.py` (imports and docstring cross-references)
  - `bench/mimic-bench/mimic_bench/report.py` (imports)
  - `bench/mimic-bench/mimic_bench/store.py` (a docstring cross-reference)
  - `bench/mimic-bench/mimic_bench/code_versions.py` (module docstring only)
  - `bench/mimic-bench/mimic_bench/extensions.py` (docstring only)
  - `bench/mimic-bench/mimic_bench/component_contracts.py` (docstring only)
  - `bench/mimic-bench/mimic_bench/training.py` (docstring only)
  - `bench/mimic-bench/README.md`
  - `bench/mimic-bench/tests/test_benchmark.py`
  - `bench/mimic-bench/tests/test_code_versions.py` (its import line)
  - `bench/mimic-bench/tests/test_extensions.py`
  - `bench/mimic-bench/tests/test_polish.py`
  - `bench/mimic-bench/tests/test_posterior.py`
  - `bench/mimic-bench/tests/test_report.py`
  - `bench/mimic-bench/tests/test_swarm.py`
  - `bench/mimic-bench/tests/test_rescore.py`
- Functions/classes/components allowed to change: none by content; every top-level definition of `benchmark.py` moves, the underscore of a name that crosses a boundary is dropped, and import blocks and module docstrings are written for the new files.
- Tests allowed or expected to change: imports and patch targets in the files above; the new AST import-boundary test and its known-bad control (in `test_benchmark.py`).

### Explicit Non-Goals
- Rewriting any docstring beyond the cross-reference edits this slice requires (Slice 36), deduplicating or changing any reader (Slices 9 and 10), splitting `test_benchmark.py` along the new seams (Slice 40), and any behaviour change.
- Any CODE_VERSIONS bump or fingerprint change; writing to the campaign store, binary or dossier; the calibration spec files.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: `claude-sonnet-5-5`, medium effort

### Validation Plan
- Tests to add/update: the AST import-boundary test with its known-bad control, and the re-pointed patches.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_benchmark.py'` and the same for `test_code_versions.py`, `test_rescore.py`, `test_report.py`, `test_polish.py`, `test_swarm.py`, `test_extensions.py` and `test_posterior.py`; `mimic_venv/bin/python3 -m black --check` and `mimic_venv/bin/python3 -m isort --check-only` on the changed Python files; `make check-docs`; `make tests-bench` delegated to a subagent (about 9 minutes, `./mimic` built so no with-Mimic class skips).
- Lint (differential, via the `lint` skill): required.
- Manual checks: the move-equivalence script output and the help diff pasted in `validation.md`.

### Rollback Path
- Revert the slice's commit; it writes no stored state and every stored artifact keeps its bytes.

---

## Slice 14: Split store.py into files, inputs, designs and command

### Intended Change
- `store.py` (after Slices 11 and 12, still over 2,500 lines) mixes filesystem primitives, the inputs a command hashes, the designs the store holds and the command. Split it by pure moves, cut from the head, into: `store_files.py` (`StoreLockedError`, `StoreError`, `PlannedKeysChanged`, `_utc_now`, `_canonical`, `write_atomic`, `_write_atomic`, `_write_json`, `StoreLock`, `StoreManifest`, the directory-name and lock constants, about 230 lines), `store_inputs.py` (`StoreInputs`, the hash cache, the run-time inputs and their comparison, `prepare_inputs`, `changed_store_inputs`), `store_designs.py` (`design_provenance`, `check_set_name`, the proposed-set checks and writers, `stored_design`, `store_proposed_design`, `store_proposed_set`, `store_design`, `SET_NAME_PATTERN`) and `store.py` keeping the keys, plan and verification, the records, `StoreCommand` and `run_command`, `RoundSet`, `run_round`.
- Import rule, which prevents a cycle: `store_files` imports no store module; `store_inputs` and `store_designs` import only `store_files`; `store.py` imports the three. `StoreManifest` lives in `store_files` because `store_proposed_set` (in `store_designs`) updates it and `store.py` imports `store_designs`. A constant lives in the module that uses it most; one used by several lives in `store_files`.
- One clock patch point: every module calls `store_files._utc_now()` by attribute (not a `from` import), so the test clock patches `mimic_bench.store_files._utc_now` once, and `store.py` keeps its own `time` for the monotonic readings it patches today. No re-export shim: the importers (`benchmark`, `searches`, `check`, `confirm`, `cli`, `multi_emulator`, `posterior`, `region`, `report`, `rescore`, `sensitivity`, `training`, `validation`, the tests) import each name from the module that defines it.
- `training.py` is one of the fourteen identity files and imports 17 names from `mimic_bench.store` (among them `stored_design`, `check_set_name`, `run_time_inputs`, `changed_run_inputs`, `StoreError`); moving them changes its source fingerprint. This slice edits only that import block and its docstring cross-references, behaviour-neutral, and re-records `training.py`'s `fingerprint` row in `code_versions.py` and nothing else there. Any edit to one of the fourteen identity files follows the bump rule in `bench/mimic-bench/mimic_bench/code_versions.py`: this slice bumps no version; a behaviour-neutral or absent-when-unused edit re-records that file's fingerprint only.
- Moved code and docstrings are unrewritten (Slice 35); every docstring cross-reference to a moved store function (in `design.py`, `capture.py` and `environment.py`, and in each importer below: for example `mimic_bench.store.stored_design`, `store_proposed_design`) now names the module that defines it, `mimic_bench.store_designs` for those two. README *Module map*: one row for each of the four store modules in place of the `store.py` row. Order: after Slices 11 and 12; Slices 15 and 16 put their store code in these modules.
- Expected package lines +/-0 (about +50 for headers and imports), about 25 test import lines and 15 re-pointed patches, plus about +20 for the import-graph test; the reviewer flags a large overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] The four modules exist, each of the old `store.py`'s top-level names is defined in exactly one, `store.py` is at least 1,000 lines shorter than before the slice and no module of the four exceeds 1,700 lines.
- [ ] No cycle: an import-graph test over the four modules asserts the rule above (`store_files` imports no store module, the other two import only `store_files`); known-bad: the same graph test on a synthetic source in which `store_files` imports `store_designs` flags it.
- [ ] Move equivalence, recorded in `validation.md`: the multiset of non-blank, non-comment lines outside docstrings of the old `store.py` equals that of the four modules, apart from import lines, the module docstrings and the `_utc_now()` call sites that become `store_files._utc_now()` (the script's output is pasted, the exempted lines listed).
- [ ] No byte any command writes changes: `TestRunSetUnchanged` passes with `RUN_SET_FILES` and `RUN_SET_RESULTS_SHA256` unmodified and `GOLDEN_KEYS` unmodified; `CODE_VERSIONS` is all 1; the reducer-set identity `3e915d45ec500d596516ea4b0247882f0140e655cda7f4c20ad429c68302171d` and fit identity `75a317c04005518a60a55f61d1b9c15fb5d4f7ce765dfc2e0880bf211ebdc340` of the shipped `sage16` spec and core fit, and the scoring-code digest `e7b4b8583504d17fe59f5ba2d6c21b77516217a5f4d2a98acecf9a11a1c0ff40`, are as before (the golden tests pass).
- [ ] In `code_versions.py` exactly one row changes, `training.py`'s `fingerprint`; `tests/test_code_versions.py` passes; the other thirteen identity files are not in the diff, and in `training.py` only the import block and docstring cross-references differ.
- [ ] `fixed_clock` patches `mimic_bench.store_files._utc_now` once (and `store.time`), every timestamp the fixtures write is the fixed one, and no module binds `_utc_now` by a `from` import (a grep is recorded).
- [ ] `ruff check --select F401,F811 bench/mimic-bench/mimic_bench` reports nothing for the four modules (no import exists to pass a name on), and every patch target in the tests (`StoreLock`, `StoreManifest`, `_sha256_file`, `write_record`, `reduction_json`, `environment`, `verify_stored_run`, `_utc_now`) names the module that looks the name up (the suite passes).
- [ ] The README module map lists the four modules and `make check-docs` exits 0; no text added outside `docs/dev/` contains a campaign label or cites `docs/dev/`.
- Inputs: none new; the slice moves code.
- Behaviour that must not change: every function body, every byte written, every error message, the CLI.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/store.py`
  - `bench/mimic-bench/mimic_bench/store_files.py` (new file)
  - `bench/mimic-bench/mimic_bench/store_inputs.py` (new file)
  - `bench/mimic-bench/mimic_bench/store_designs.py` (new file)
  - `bench/mimic-bench/mimic_bench/benchmark.py` (imports and docstring cross-references)
  - `bench/mimic-bench/mimic_bench/searches.py` (imports and docstring cross-references)
  - `bench/mimic-bench/mimic_bench/check.py` (imports and docstring cross-references)
  - `bench/mimic-bench/mimic_bench/confirm.py` (imports and docstring cross-references)
  - `bench/mimic-bench/mimic_bench/cli.py` (imports and docstring cross-references)
  - `bench/mimic-bench/mimic_bench/multi_emulator.py` (imports and docstring cross-references)
  - `bench/mimic-bench/mimic_bench/posterior.py` (imports and docstring cross-references)
  - `bench/mimic-bench/mimic_bench/region.py` (imports and docstring cross-references)
  - `bench/mimic-bench/mimic_bench/report.py` (imports and docstring cross-references)
  - `bench/mimic-bench/mimic_bench/rescore.py` (imports and docstring cross-references)
  - `bench/mimic-bench/mimic_bench/sensitivity.py` (imports and docstring cross-references)
  - `bench/mimic-bench/mimic_bench/validation.py` (imports and docstring cross-references)
  - `bench/mimic-bench/mimic_bench/training.py` (import block and docstring cross-references)
  - `bench/mimic-bench/mimic_bench/code_versions.py` (fingerprint rows only)
  - `bench/mimic-bench/mimic_bench/design.py` (docstring cross-references)
  - `bench/mimic-bench/mimic_bench/capture.py` (docstring cross-references)
  - `bench/mimic-bench/mimic_bench/environment.py` (docstring cross-references)
  - `bench/mimic-bench/README.md`
  - `bench/mimic-bench/tests/test_store.py`
  - `bench/mimic-bench/tests/test_benchmark.py`
  - `bench/mimic-bench/tests/test_region.py`
  - `bench/mimic-bench/tests/test_report.py`
  - `bench/mimic-bench/tests/test_rescore.py`
  - `bench/mimic-bench/tests/test_training.py`
  - `bench/mimic-bench/tests/test_validation.py`
  - `bench/mimic-bench/tests/test_capture.py`
  - `bench/mimic-bench/tests/test_posterior.py`
  - `bench/mimic-bench/tests/test_sensitivity.py`
  - `bench/mimic-bench/tests/test_multi_emulator.py`
  - `bench/mimic-bench/tests/common.py`
- Functions/classes/components allowed to change: none by content; every top-level definition of `store.py` moves or stays, import blocks and module docstrings are written for the new files, and `training.py`'s import statement and docstring cross-references are the one hashed-file edit.
- Tests allowed or expected to change: import lines and patch targets in the files above; the new import-graph test (in `test_store.py`); `fixed_clock` in `test_store.py`; `test_region.py`'s `TestOneStoreRefusal.test_region_uses_no_private_store_name`, whose AST assertion that `check_proposed_set` is imported from `mimic_bench.store` is retargeted to `mimic_bench.store_designs`.

### Explicit Non-Goals
- Any behaviour change, docstring rewriting or trimming (Slice 35), and the lineage and design-mapping code of Slices 15 and 16.
- A re-exporting `store.py`; any CODE_VERSIONS bump; any edit to the other thirteen identity files; writing to the campaign store, binary or dossier; the calibration spec files.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: `claude-sonnet-5-5`, medium effort

### Validation Plan
- Tests to add/update: the import-graph test, the re-pointed patches, `fixed_clock`.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_store.py'` and the same for `test_code_versions.py`, `test_training.py`, `test_validation.py`, `test_region.py`, `test_report.py`, `test_rescore.py`, `test_benchmark.py`, `test_capture.py`, `test_posterior.py`, `test_sensitivity.py` and `test_multi_emulator.py`; `mimic_venv/bin/python3 -m black --check` and `mimic_venv/bin/python3 -m isort --check-only` on the changed Python files; `make check-docs`; `make tests-bench` delegated to a subagent (about 9 minutes, `./mimic` built so no with-Mimic class skips).
- Lint (differential, via the `lint` skill): required.
- Manual checks: the move-equivalence script output pasted in `validation.md`.

### Rollback Path
- Revert the slice's commit; the `training.py` fingerprint row reverts with it, and no stored artifact is written or changed by the slice.

---

## Slice 15: Design mapping version 2

### Intended Change
- Today `design._from_unit` maps a log-scale unit coordinate with the C library's `log10` and `**`, which differ in the last bit between platforms, so a new design plans other run keys on another platform and a stored design refuses to rebuild there; and the SubSteps draw rounds `10**(log10 low + u (log10 high - log10 low))`, so the two end integers own half a cell and are sampled at about half the density of the interior (on `[10, 20]`, 7.0% and 3.7% of the unit interval against 13.1% for 11). This slice adds one design mapping version that fixes both, in `bench/mimic-bench/mimic_bench/design.py`: `MAPPING_VERSION = 2` and `MAPPINGS = (1, 2)`.
- Mapping 1 is today's code and is kept byte for byte (`_from_unit`, the SubSteps expression with its floor and clip, the float `u_SubSteps`), so every stored design rebuilds exactly as before. Mapping 2: a log-scale value is `float(10 ** (log10(low) + Decimal(unit) * (log10(high) - log10(low))))` in `decimal` arithmetic at precision 40 (the arithmetic of `portable_from_unit` in `tests/test_store.py`, moved into the package); a linear value is unchanged. A drawn SubSteps coordinate `u` maps through `[low - 0.5, high + 0.5]` in the same decimal arithmetic, the value is `floor(v + 0.5)` computed in `Decimal`, then clipped to `[low, high]` (so `u = 0` gives `low` and `u = 1` gives `high`), and `u_SubSteps` stays the unit coordinate of that integer over the spec's own `[low, high]`, `(log10 n - log10 low) / (log10 high - log10 low)`, now in decimal; its definition is what the emulator and every conditioned analysis already use, and does not change.
- Plumbing in `design.py`: `SobolDesign` gains `mapping: int = 1` (absent means 1); `with_keep` carries it; `parse_sobol_design(path, mapping=1)`; `sobol_design`, `proposed_cells` and `proposed_design` take `mapping=None`, read at call time as `MAPPING_VERSION` (so a test can pin it), and refuse a value outside `MAPPINGS` with `SobolDesignError` naming `mapping`. The two builders share one function for the SubSteps cells. A new public `substeps_drawn_unit(low, high, value, mapping)` returns the drawn coordinate that maps back to `value` under the mapping (mapping 1: `u_SubSteps`'s formula; mapping 2: the position of `value` in `[low - 0.5, high + 0.5]`). Mapping-1 drawn coordinates do not map back under mapping 2 (902 of the 991 integers of `[10, 1000]` fail), so the benchmark's `_drawn_substeps` calls it.
- `bench/mimic-bench/mimic_bench/store_designs.py` (the module Slice 14 made for the design readers and writers): a new `recorded_mapping(store, set_name) -> int | None`: the `mapping` of `designs/<set>.json` (1 when the file has no such key or is unreadable, leaving each reader its own refusal for that), 1 when only the CSV exists, `None` when neither does; a value outside `MAPPINGS` is refused with `SobolDesignError` naming `mapping`. `stored_design` (both branches) and `store_design` rebuild a spec set with `recorded_mapping`, falling back to `MAPPING_VERSION` only when `None`; `_check_proposed_rows` recomputes under `design.mapping`; `parse_sobol_design` is called with the recorded mapping. `design_provenance` and `_proposed_record` write `"mapping": <n>` only when the design's mapping is not 1, so a mapping-1 `designs/<set>.json` stays byte-identical to what the code before this slice wrote. `check_proposed_set`'s refusal "a different proposed set is already stored" names both mappings when they differ. A stored CSV is never rewritten; a CSV with no JSON is read as mapping 1. Publication order: for a new mapping-2 set (`store_proposed_design` and the spec-set writer in `store_design`) the JSON is written before the CSV, so an interruption never leaves a mapping-2 CSV without its JSON (which would be read as mapping 1 and refused); a mapping-2 JSON without its CSV is an incomplete store that the next store call completes (it writes the CSV the JSON's mapping builds). The existing interrupted-write coverage (`test_a_csv_left_without_its_json_is_completed_only_in_the_stores_form`) is reused for it.
- Callers that rebuild a set by name must ask for its stored mapping: in `bench/mimic-bench/mimic_bench/searches.py` (where Slice 13 put them) `entry_of` (inside `run_searches`) passes `recorded_mapping(spec.store, name)` to `proposed_design` and to `_drawn_substeps(spec, substeps, mapping)` per entry (the single `drawn` list moves inside); `check_region_substeps` calls `_drawn_substeps` and `proposed_cells` with the same mapping; in `bench/mimic-bench/mimic_bench/confirm.py` `confirm_design` rebuilds under `recorded_mapping(spec.store, best.set_name)` of the best point's own set (the benchmark file already records it as `best.set`; the best-point reader, `read_benchmark_best` and `BenchmarkBest`, gains `set_name`), because a stored benchmark's `best.physical` and `best.key` come from its set's mapping and about 70% of log-scale values differ in the last bit between the two mappings on macOS. When the best set's design files are absent, `recorded_mapping` returns `None` and `confirm_design` instead resolves the mapping as the one whose rebuilt best point equals the recorded `best.physical` exactly, and so plans the recorded reference key; if neither does the existing exact check refuses as before. New sets (a region wave's, a Sobol spec set not yet stored) take `MAPPING_VERSION`. `region.py` is not edited: its two calls use `_from_unit` (mapping 1), so `region.json` bytes do not move.
- Order: after Slices 13 and 14 (it uses their module layout) and independent of Slice 16. Expected about +150 package lines, +210 test lines and -25; the reviewer flags a large overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] Mapping 1 is unmoved: `GOLDEN_KEYS` in `tests/test_store.py` is unedited (`test`: `6f075d6605e0`..., `9d2f84a9...`; `golden`: `ee6431ab...`, `9d01239a...`, `bd9652e7...`) and `TestGoldenRunKeys` and `TestRunSetUnchanged` pass with `RUN_SET_FILES` and `RUN_SET_RESULTS_SHA256` unedited; both classes pin mapping 1 (`design_module.MAPPING_VERSION` patched to 1 beside the existing `_from_unit` patch), and the diff shows no literal in them changed.
- [ ] Mapping 2 needs no patch and gives the same keys on every platform for the same Sobol coordinates (which SciPy's scrambled Sobol generator gives for the pinned SciPy version; a different SciPy version is outside the guarantee, as today): a new class, run without the `_from_unit` patch, gets `test` keys equal to `GOLDEN_KEYS["test"]` and `golden` keys 1 and 2 equal to `GOLDEN_KEYS["golden"][1:]`, and `golden` key 0 different from `GOLDEN_KEYS["golden"][0]` with a new recorded literal, because `GOLDEN_POINTS[0]`'s drawn coordinate 0.875 gives SubSteps 19 under mapping 2 and 18 under mapping 1 on `[10, 20]`.
- [ ] Known-good decimal values of mapping 2 (`design_module._from_unit` untouched for mapping 1): log scale, unit 0.5 on `[0.001, 1.0]` gives `0.03162277660168379`; unit 0.25 and 0.75 on `[0.1, 10.0]` give `0.31622776601683794` and `3.1622776601683795`; the linear scale equals mapping 1's.
- [ ] SubSteps on `[10, 20]`, transition boundaries computed independently in `Decimal`: under mapping 2 the boundary between n - 1 and n is at `u = log10((n - 0.5) / 9.5) / log10(20.5 / 9.5)`, and a `u` just below it gives n - 1 and just above it gives n, at the 10|11 boundary (0.130), the 19|20 boundary (0.935) and one interior boundary (14|15); the known-bad control: under mapping 1 the 10|11 boundary is at 0.070, a half cell. `u = 0` gives 10 and `u = 1` gives 20 under mapping 2.
- [ ] `substeps_drawn_unit` round-trips: for every integer of `[10, 20]` and of `[10, 1000]` the coordinate it returns maps back to that integer under its own mapping; the known-bad control: mapping 1's coordinates fail to map back under mapping 2 for at least 800 integers of `[10, 1000]`.
- [ ] A design built under mapping 1 differs from the same spec set built under mapping 2 in at least one cell, and `same_design` between each design and its own rebuild is true; a design's `mapping` survives `with_keep` and `parse_sobol_design(path, mapping=1)`; `mapping=3` raises `SobolDesignError` naming `mapping`.
- [ ] A stored mapping-1 spec set and a stored mapping-1 proposed set (a fixture store written under pinned mapping 1) are read by `stored_design` and `store_design`, rebuilt under mapping 1, CSV bytes untouched, and keep their run keys; a second run of the same set reports every key reused; a benchmark rerun against a stored mapping-1 swarm set raises no `RoundSetError`; `confirm` of a benchmark whose best point sits in a mapping-1 set plans the best run's key (`planned.key == best.key`) with the default mapping now 2, and the known-bad control, `confirm_design` built under mapping 2 for that point, plans another key.
- [ ] A new spec set and a new proposed set write `"mapping": 2` to their JSON, before their CSV; a mapping-1 JSON has no `mapping` key; an unknown `mapping` value in a JSON is refused naming `mapping`; a stored set refused by `check_proposed_set` across mappings names both mappings.
- [ ] A mapping-2 JSON left without its CSV is completed by the next store call (the CSV is written, equal to a full store's), and a mapping-2 CSV is never found without its JSON after an interrupted write.
- [ ] `confirm` of a stored benchmark whose best set's design files are absent resolves the mapping as the one whose rebuilt best point equals the recorded `best.physical` and plans the recorded reference key: a known-good on a legacy (mapping-1) benchmark with its design files removed (`planned.key == best.key`), and the existing check still refuses a point neither mapping reproduces.
- [ ] `region.py` is not in the diff; a region wave's stored sets record mapping 2 and the physical box of an existing fixture region equals `_from_unit`'s value (the existing region test passes unedited).
- [ ] Read-only against the campaign store, if mounted (reads, never locks or writes): `recorded_mapping` of `design` is 1, `stored_design(spec, store, "design")` accepts the stored CSV (mapping 1 rebuilds it exactly, as today), and `training_data(spec, store, ["design"]).identity` is `77e2dcb26aec25467efdbdd1984d98e22dc340d6ddc61d11ec5f6bbee14208bf`; If the volume is not mounted, `validation.md` says so.
- [ ] `tests/test_code_versions.py` passes with `CODE_VERSIONS` and `GOLDEN_OUTPUTS` unedited and `code_versions.py` untouched; every other test that fails only because the default mapping is now 2 is edited only to pass `mapping=1` or patch `MAPPING_VERSION` where it pins a recorded literal, each listed in `validation.md` with the literal it protects.
- [ ] The README (`substeps` row and the *Proposed sets* paragraph) states the two mappings, that each design records its mapping, that stored designs keep theirs, that the end integers get full cells under mapping 2, and that sharing a store across platforms is still unshown; `make check-docs` exits 0; a grep over added text finds no `docs/dev`, no campaign label and no "finding".
- Inputs: a spec with a SubSteps range (`1 <= low < high`, integers) or without one; unit coordinates in `[0, 1]`.
- Behaviour that must not change: every stored design, run key and `region.json` byte; `u_SubSteps`'s definition; the reducer-set, fit and training identities.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/design.py`
  - `bench/mimic-bench/mimic_bench/store_designs.py`
  - `bench/mimic-bench/mimic_bench/searches.py`
  - `bench/mimic-bench/mimic_bench/confirm.py`
  - `bench/mimic-bench/tests/test_design.py`
  - `bench/mimic-bench/tests/test_store.py`
  - `bench/mimic-bench/tests/test_benchmark.py`
  - `bench/mimic-bench/tests/test_region.py`
  - `bench/mimic-bench/tests/common.py`
  - `bench/mimic-bench/README.md`
- Functions/classes/components allowed to change: in `design.py`, `SobolDesign`, `with_keep`, `parse_sobol_design`, `sobol_design`, `proposed_cells`, `proposed_design`, the new mapping and `substeps_drawn_unit` functions and the module and function docstrings; in `store_designs.py`, `recorded_mapping` (new), `design_provenance`, `_proposed_record`, `_check_proposed_rows`, `stored_design`, `store_design`, `store_proposed_design` (the write order), `check_proposed_set`; in `searches.py`, `entry_of`, `_drawn_substeps` and `check_region_substeps`; in `confirm.py`, `confirm_design` (including its resolution when the best set's design files are absent), `read_benchmark_best`, `BenchmarkBest` and the one docstring sentence on the drawn coordinate.
- Tests allowed or expected to change: `test_design.py` (mapping 2 literals, shares, round trip, controls), `test_store.py` (the two golden classes pinned, a mapping-2 golden class, stored mapping-1 sets, the JSON fields and their write order, the interrupted-write completion, the cross-mapping refusal), `test_benchmark.py` (rerun and confirm against mapping-1 sets, and confirm with the best set's design files absent), `test_region.py` (a wave records mapping 2), `common.py` only for a fixture helper; other tests only as the last criterion allows.

### Explicit Non-Goals
- Rounding a polish's requested points, a tolerance compare of a stored set, and storing emulators as arrays (deferred; none is needed for same-platform sharing).
- Rewriting any stored design, CSV or JSON; a spec key for the mapping; changing `u_SubSteps`'s definition; any edit to `region.py`, `calibration_spec.py`, `training.py`, `validation.py` or any identity file; any `CODE_VERSIONS` bump.
- Touching the campaign store, binary or dossier, or the calibration spec files.

### Risk Flags
- Risky surfaces touched: persistence and keys (design mapping; new designs re-keyed; stored designs must keep keys); numerics
- Approval needed before implementation: no
- Independent audit required: yes
- Difficulty: hard
- Recommended Developer: `claude-opus-5-5`, high effort

### Validation Plan
- Tests to add/update: those named above.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_<name>.py'` for `design`, `store`, `benchmark`, `region`, `training`, `validation` and `code_versions`; `mimic_venv/bin/python3 -m black --check` and `-m isort --check-only` on the changed Python; `make check-docs`; `make tests-bench` delegated to a subagent with `./mimic` built so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: the read-only campaign check above, in `validation.md`.

### Rollback Path
- Revert the slice's commit; no stored file was rewritten.
- A store that gained a mapping-2 design after the commit holds a design the reverted code refuses (it rebuilds mapping 1); the validation of this slice writes none into a store the owner keeps.

---

## Slice 16: A store lineage and the adopt command

### Intended Change
- Today a run key hashes the `./mimic` binary's SHA-256 (`StoreInputs.executable_sha256`), so a rebuilt binary plans every key afresh and the store's runs are not reused. This slice makes the store keep a lineage of binaries and adds `adopt`, which admits a rebuilt binary by re-running a few stored runs and requiring exact equality, so run keys, records, regions, benchmarks and rescores stay valid and unchanged across a rebuild. The evidence proves equality of what the spec's reduced statistics retain at the points re-run, not of the full output; the README says so.
- The lineage file `<store>/lineage.json`, written atomically (`_write_json`) only under the store lock, listed in neither the manifest nor any hash: `{"format_version": 1, "members": [...]}`. The first member is the origin (`{"sha256", "role": "origin", "utc"}`); each later member is `{"sha256", "role": "adopted", "utc", "git_commit", "version", "adoption": {...}}`. The origin's hash is the store's canonical executable: every key and record keeps carrying it.
- `bench/mimic-bench/mimic_bench/store_inputs.py` (made by Slice 14): `Lineage` (frozen, the parsed members, `origin`, membership), `read_lineage(store) -> Lineage | None` (absent gives `None`; an unreadable file, `format_version` other than 1, no members, a first role other than `origin`, a later role other than `adopted`, a `sha256` that is not 64 lowercase hex or is repeated is a `StoreError` naming the file and the field) and `write_lineage(store, lineage)`. `StoreInputs` gains `lineage: Lineage | None` and `binary_sha256` (the on-disk hash, still the one `changed_store_inputs` re-hashes); `executable_sha256` returns the binary's hash when the store has no lineage, the origin's when the binary is a member, and otherwise raises `StoreError` naming the binary's first 12 digits, the origin's, and the step ("run `adopt`, or use a new store"). So every reader of `executable_sha256` (`plan_runs` callers, `planned_keys`, `confirm`, `rescore.expected_fields`, `training`, `validation`) compares canonical with canonical and needs no change, and refuses a non-member at its first use, before any write. `prepare_inputs` reads the lineage (read-only).
- `bench/mimic-bench/mimic_bench/store.py`: `recorded_executables(store) -> dict[str, int]` (readable records' `key_fields.executable_sha256` with counts; it classifies each record with `load_record` and so tells an absent record, `(None, None)`, from an unreadable or malformed one, `(None, reason)`), `inferred_origin(store, binary_sha256, *, adopting=False) -> str` (the origin rules, which write nothing) and `ensure_lineage(store, binary_sha256, *, report)`, called by `_round_locked` (the one run path after Slice 12) right after `prepare_inputs`, under the lock, before any design or run is written. With a lineage `ensure_lineage` does nothing. Without one it writes the lineage with the origin `inferred_origin` returns: an unreadable or malformed record means the origin cannot be established, so `inferred_origin` raises a `StoreError` naming the record and writes nothing (a store whose records are only temporarily unreadable is not given the current binary as origin); otherwise no recorded executable (every record absent) gives origin = the binary; exactly one gives origin = that executable when it equals the binary, else a `StoreError` naming `adopt` (with `adopting=True`, which only `adopt` passes, that one is accepted as origin); more than one is a `StoreError` naming each with its run count and writes nothing. It prints `store lineage: origin <12 digits>` when it writes. Read-only commands on a store with no lineage behave as today.
- Every attempt `StoreCommand._run` appends records `executable_sha256` (`inputs.binary_sha256`); `RECORD_VERSION` stays 2 (additive). `StoreCommand._builds` is keyed by the attempt's binary hash, falling back to `key_fields.executable_sha256` for an attempt without the field (every legacy attempt was made by the origin), and `_check_build` compares against `inputs.binary_sha256` rather than the key field, so two binaries of different commits in one lineage do not halt the command and one binary reporting two commits or versions still does.
- `bench/mimic-bench/mimic_bench/adopt.py` (new), `adopt_command(spec_path, repo_root, *, workers=8, timeout_s=RUN_TIMEOUT_S, report=print) -> int`, with an `AdoptError` (added to `REFUSED_INPUT_ERRORS`, exit 1). With the store lock held for the whole command (SIGINT and SIGTERM handled so an interrupt releases it and writes nothing to `lineage.json`): (1) `prepare_inputs` (it raises for a non-member only when `executable_sha256` is read); on a store with no `lineage.json`, `inferred_origin(..., adopting=True)` infers the origin in memory (the one recorded executable) and `inputs` is rebuilt with `dataclasses.replace(inputs, lineage=<that in-memory lineage>)` so `inputs.lineage` is current; nothing is written to `lineage.json` at this step; the candidate is `inputs.binary_sha256`, captured here once; a store with no recorded run is refused. (2) Evidence rows come from the spec's first design set, read with `stored_design`: the rows whose planned key (planned with the canonical hash) has a record `StoreCommand.process` would reuse at the current reducer-set identity (a passed latest attempt, the reduction listed and its file present); a record whose latest attempt records `run_inputs` that `changed_run_inputs` says differ from the current ones is refused naming the role; a first design set none of whose rows is eligible is refused naming the set. Per axis (each searched parameter's `u_<name>` and, when SubSteps is a range, `u_SubSteps`) take the eligible rows with the lowest and the highest value, ties by row id, and the row nearest `0.5` on every axis in Euclidean distance, ties by row id; the evidence is these rows without repeats, in row order (at most 29 for `sage16`), chosen by a pure function unit-tested on a hand-made table. (3) The rows are rebuilt as a proposed set `adopt-<12 digits>` by `proposed_design` under the stored design's mapping, and each rebuilt run file must equal the one planned from the stored row (`PlannedRun.document`), else `AdoptError` (this is what refuses a rebuild that cannot reproduce stored values). They run through `run_round` in a fresh trial store `<store>/adoptions/<candidate 12 hex>-<UTC timestamp>/` created by each invocation, exclusively and uniquely (the directory is created with a call that fails when it exists, and on a collision, the timestamp having second precision, a numeric suffix is added) (a spec copy with `store` replaced; it gets its own lineage with the candidate as origin, its own manifest, and a copy of the main store's `inputs-hash-cache.json`), so every adoption, and a member's re-verification, runs its evidence afresh: a retry after a refusal or an interrupt re-runs the evidence (minutes), and no earlier trial directory is reused or deleted. The round's `expected_planned_with` is the candidate hash captured at step (1) (with the inputs hash and reducer-set identity read there), so a binary replaced between the capture and the scratch round stops the round (`PlannedKeysChanged`); the scratch records must carry the candidate hash (each attempt's `executable_sha256`) before anything is published. A failed or interrupted evidence run is a `StoreError`. (4) For each row the stored reduction's `run` and `statistics` must equal the scratch reduction's as JSON text (bit for bit; NaN as null); any difference is an `AdoptError` naming the statistic, the field and the index, both values, and the largest absolute and relative differences, saying the model's output changed and the store cannot adopt the binary, and naming the libraries when the stored reduction's `environment.libraries` differ from this process's. A statistic with no finite compared value is refused as vacuous. On every outcome it prints, per statistic, the number of values compared and the largest absolute difference (0.0 on a pass). (5) Only after the evidence passes it writes `lineage.json`: on a store with none, the inferred origin plus the adopted member in one write; on a store with one, the lineage with the member appended (`git_commit` and `version` from a scratch record, `adoption`: the evidence set and keys, the per-statistic counts and maxima, the reducer-set identity, the current `run_inputs`, the bench's `environment()` commit, libraries and platform), unless the candidate is already a member, which still re-verifies (the control that the origin reproduces its own store) and records nothing.
- The benchmark's and `confirm`'s in-memory between-round guard (the `expected` mapping `run_searches` and `confirm_command` pass to `run_round`, compared by `_round_locked`) carries the actual binary hash (`binary_sha256`) beside the canonical `executable_sha256`, so a binary switched between rounds stops the command even when both binaries are members of the lineage; keys and stored settings keep the canonical hash, and the extra entry is compared by the guard and not added to the `planned_with` that results record (so `RUN_SET_RESULTS_SHA256` is unmoved). In `confirm_command` the extra entry is passed to `run_round` only: `_refuse_other_confirmation` and the confirmation file's `runs.box` keep the three canonical fields, so no stored confirmation is refused and no new confirmation file changes.
- `cli.py`: a stage `adopt --spec` with `--workers` and `--timeout-s` as `run` has them, listed wherever the other stages are listed (the launcher lists no stage names after Slice 6, so no launcher edit is needed). `tests/test_cli.py`'s exact command list and the README/parser agreement test (Slice 6) include `adopt`. `CHANGELOG.md` (its *Unreleased* list of commands and their count), `docs/USER-GUIDE.md` (the stage list) and `AGENTS.md` (the one line in the architecture tree that lists the bench's commands) gain `adopt`. `training.py` (an identity file): `_one_executable` becomes a check of `executable_sha256` and `inputs_sha256` across the usable rows' records (same refusal form, naming the field and each value with its run count), and the remedy texts that say a rebuilt executable needs a new store now say `adopt` joins a rebuilt binary to a store but not runs already keyed under another executable; accepted runs compute what they computed, so no version is bumped.
- Any edit to one of the fourteen identity files follows the bump rule in `bench/mimic-bench/mimic_bench/code_versions.py`: this slice bumps no version; a behaviour-neutral or absent-when-unused edit re-records that file's fingerprint only. Here only the `training.py` row.
- Order: after Slices 8, 12 and 14 (it uses `--store`, the single `run_round` path and the module layout) and 15. Expected about +400 package lines (`store_inputs.py`/`store.py` about +150, `adopt.py` about +190, `cli.py` about +40, `training.py` about +20) and +330 test lines; the reviewer flags a large overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] Nothing recorded moves: `GOLDEN_KEYS` and `RUN_SET_RESULTS_SHA256` are unedited; in `TestRunSetUnchanged` only the three `record.json` digests of `RUN_SET_FILES` are re-recorded (the new attempt field) and every other literal is unchanged; `RECORD_VERSION` is 2; `CODE_VERSIONS` is all 1 and `GOLDEN_OUTPUTS` unedited; the only edit to `code_versions.py` is the `training.py` fingerprint row.
- [ ] The store's first writing command (`run`) on an empty store writes `lineage.json` with one `origin` member equal to the binary; on a store of runs with no lineage and one recorded executable it writes that executable as origin; with two recorded executables it exits 2 naming each hash and its run count and writes nothing; with one recorded executable that is not the binary it exits 2 naming `adopt`, before any run. Neither `lineage.json` nor anything under `adoptions/` is in `manifest.sha256`.
- [ ] On a store with a lineage and a binary that is not a member, `run`, `benchmark`, `confirm` and `rescore` each exit 2 naming the binary's first 12 digits, the origin's and `adopt`, and write no run, record or design; `read_lineage` refuses each malformed form listed above with a `StoreError` naming the field.
- [ ] A rebuild that changes nothing (the fake binary with a comment appended: another hash, the same output) is adopted: `adopt` exits 0 and `lineage.json` holds the origin and one `adopted` member (on a store that had no lineage the file is written once, after the evidence passed, holding both); then `run` of the same set reports every key reused and run 0, a new key runs and its attempt records the new binary's hash while its `key_fields.executable_sha256` is the origin's, `rescore` counts the old runs compatible, and the benchmark's `planned_keys` equal their values before the adoption.
- [ ] A binary whose output differs in one statistic value is refused with exit 1: the error names the statistic, the field and the index, both values and the two maxima; `lineage.json` is byte-identical afterwards; its trial directory under `adoptions/` remains; a first design set none of whose rows is eligible is refused with exit 1 naming the set, and a rebuilt run file that differs from the stored row's and a statistic with no finite compared value (vacuous) are each refused with exit 1 naming the key or the statistic.
- [ ] The origin binary's `adopt` exits 0, prints the per-statistic counts and maxima (0.0) and leaves `lineage.json` byte-identical; a second `adopt` of the same candidate, run under a different clock value from the first (the test's clock gives two distinct values), uses a new trial directory and re-runs its evidence (the earlier trial directory is untouched and no key of it is reported reused); two invocations under one clock value get two distinct directories (the suffix); a `KeyboardInterrupt` inside the command leaves no `.lock`, no `lineage.json` where there was none, and no change to one that was there.
- [ ] Control: a failed adoption on a legacy store (runs of one recorded executable, no `lineage.json`; a candidate whose output differs in one statistic value, and a second case interrupted during the evidence) exits 1 (or is interrupted) and `lineage.json` is absent afterwards, so a later `run` with the original binary still writes its lineage as before.
- [ ] The evidence function on a hand-made table returns the expected row ids: the lowest and highest row of every axis, ties by row id, and the row nearest the centre, without repeats, the same on two calls; the table's expected ids are literals in the test.
- [ ] The scratch round's guard holds the candidate hash captured at the start: a binary replaced between the capture and the scratch round stops `adopt` with `PlannedKeysChanged` and publishes nothing (`lineage.json` byte-identical or absent), and scratch records that do not carry the candidate hash are not published.
- [ ] A benchmark whose binary is replaced between two rounds by another member of the lineage stops with `BenchmarkStopped`, and a `confirm` whose binary is replaced between its preparation and its run stops with `PlannedKeysChanged` (both exit 2), and neither runs anything under the second binary although both are members; keys and stored settings keep the canonical hash.
- [ ] On a store with no lineage whose records are unreadable (mode 0, skipped as root), the first writing command refuses with a `StoreError` naming the record, writes no `lineage.json` and runs nothing; with the records absent (an empty store) it writes the binary as origin.
- [ ] `_check_build` still halts one binary reporting two commits or versions (the existing test, unedited) and does not halt for two binaries of different commits in one lineage; a legacy attempt without the field is attributed to the origin.
- [ ] `training_data` refuses rows whose usable runs hold two `inputs_sha256` with a `TrainingError` naming `inputs_sha256` (and `executable_sha256` for two executables), and accepts rows of one of each; a store with a lineage and two binaries trains, because the canonical hash is one.
- [ ] If the campaign store is mounted, a read-only check (no lock, no write; `lineage.json` is not created) shows `training_data(spec, store, ["design"]).identity` is `77e2dcb26aec25467efdbdd1984d98e22dc340d6ddc61d11ec5f6bbee14208bf`, for `design` with `t5-ss10-w1` it is `c407f9dc12caae7b1990da5eba008d000ebcfbef68d794422934bded6d382a07`, for `design` with `t5-ss50-w1` it is `13d1d18c07ac0108f0b3abf37a9a776956b985680a16754d08e835824de14b53`, with no refusal from the new `inputs_sha256` check; otherwise `validation.md` says the volume was not mounted.
- [ ] The README documents the `adopt` stage, its exit statuses (0 adopted or already a member and verified; 1 refused; 2 a failed or interrupted evidence run), the lineage file and `adoptions/` in the store layout, the per-statistic read-out, and the limit of the evidence, and its *What invalidates what* row and the paragraph on a rebuilt executable no longer say a rebuild always needs a new store; in `VISION.md` principle 6's clause that the executable is identified by one binary's hash is removed and the cross-platform clause stays; `make check-docs` exits 0; a grep over added text finds no `docs/dev`, campaign label or "finding".
- Inputs: a spec whose first design set is stored with at least one verified, reduced run; the binary on disk is the candidate.
- Behaviour that must not change: every run key and record already stored; `rescore`, `benchmark` and `confirm` on a store whose binary is the origin; `run`'s summary lines; the mid-command change check on the binary's own file.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/store_inputs.py`
  - `bench/mimic-bench/mimic_bench/store.py`
  - `bench/mimic-bench/mimic_bench/adopt.py` (new file)
  - `bench/mimic-bench/mimic_bench/searches.py` (the between-round guard only)
  - `bench/mimic-bench/mimic_bench/confirm.py` (the between-round guard only)
  - `bench/mimic-bench/mimic_bench/cli.py`
  - `bench/mimic-bench/mimic_bench/training.py`
  - `bench/mimic-bench/mimic_bench/code_versions.py` (fingerprint row of `training.py` only)
  - `bench/mimic-bench/tests/test_store.py`
  - `bench/mimic-bench/tests/test_adopt.py` (new file)
  - `bench/mimic-bench/tests/test_training.py`
  - `bench/mimic-bench/tests/test_rescore.py`
  - `bench/mimic-bench/tests/test_benchmark.py`
  - `bench/mimic-bench/tests/common.py`
  - `bench/mimic-bench/tests/test_cli.py` (the command list)
  - `CHANGELOG.md`
  - `docs/USER-GUIDE.md`
  - `AGENTS.md` (the architecture tree's one line listing the bench's commands)
  - `bench/mimic-bench/README.md`
  - `bench/mimic-bench/VISION.md`
- Functions/classes/components allowed to change: `StoreInputs`, `prepare_inputs`, the new lineage functions and `recorded_executables`, `inferred_origin`, `ensure_lineage`, `_round_locked`, `StoreCommand.__init__`, `_run` and `_check_build`; `searches.run_searches`'s and `confirm.confirm_command`'s `expected` mapping; the new `adopt` module; the `adopt` stage and `REFUSED_INPUT_ERRORS` in `cli.py`; `training._one_executable` (generalised) and the remedy texts; the `training.py` row of `code_versions.py`.
- Tests allowed or expected to change: new `TestLineage` in `test_store.py` and the re-recorded `record.json` digests; new `test_adopt.py` (fake Mimic, as `TestRunRound` builds it); `test_training.py` (two `inputs_sha256`, the reworded remedy); `test_rescore.py` and `test_benchmark.py` (compatible and stable keys across an adoption); `common.py` for a fake-binary variant helper and a fake mode that moves one statistic value.

### Explicit Non-Goals
- A tolerance (the printed maxima are the measurement a tolerance would need), cross-platform adoption, adopting changed tree files or a changed scale-factor list (the output is meant to change), a minimum evidence size, and binding a stored reduction to the attempt that made it.
- Any change to a run key, `key_fields`, `RECORD_VERSION` or an existing record; a `CODE_VERSIONS` bump; any other identity file; the manifest's scope.
- Writing to the campaign store or running its `./mimic`: a real-binary check uses a small store made with `--store` in a temporary directory.

### Risk Flags
- Risky surfaces touched: persistence and identity (executable identity, store reuse); public CLI
- Approval needed before implementation: no
- Independent audit required: yes
- Difficulty: hard
- Recommended Developer: `claude-opus-5-5`, high effort

### Validation Plan
- Tests to add/update: those named above.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_<name>.py'` for `adopt`, `store`, `training`, `rescore`, `benchmark`, `validation` and `code_versions`; `mimic_venv/bin/python3 -m black --check` and `-m isort --check-only` on the changed Python; `make check-docs`; `make tests-bench` delegated to a subagent with `./mimic` built so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: the read-only campaign check above, after the change, in `validation.md`; with the built `./mimic`, a small store in a temporary directory (`mimic-bench.py --store <dir> run --spec bench/mimic-bench/tests/specs/mini-store-test.yaml --set test`, then `adopt` of the same binary) recording the printed counts and maxima, which measure that Mimic and the reducer repeat bit for bit.

### Rollback Path
- Revert the slice's commit. A store that gained `lineage.json`, `adoptions/` or the attempt field keeps them; reverted code ignores them, but a store with an adopted member then holds runs keyed to the origin made by a binary the reverted code cannot name, so adoption on a store the owner keeps waits for the audit.

---

## Slice 17: The validation criterion in the fit and the verdict in the record

### Intended Change
- Today nothing in the product judges a validation: `validation.validate_command` passes no `Thresholds`, so every `passed` is None, and `validation-<SET>.json` is replaced by a rerun under any fit. This slice declares the criterion in the fit definition and records the verdict; it gates no other command (Slice 18). It also adds the optional top-level key `wave_stop_change` that Slice 19 reads (the wave stopping rule is a region rule, not an emulator criterion, so it is not in the block).
- `fit_definition.py`: two optional top-level keys (the three required keys stay required; pass the new keys as `optional` to `_check_keys` in `_parse`). `validation`, a block whose keys are all required when it is present: `coverage_min` (a number in (0, 1]), `false_exclusion_max` (a number in [0, 1]), `sharpness_max` (a number above 0), `min_runs` (an integer of at least 1); a missing, unknown or out-of-range key is a `FitDefinitionError` whose message names `validation.<key>`. `wave_stop_change`, a number above 0 (read by Slice 19), refused naming `wave_stop_change` otherwise. Parse into a frozen `ValidationBlock` held as `FitDefinition.validation` and a float `FitDefinition.wave_stop_change`, new last fields with default None (the test helpers that call `FitDefinition(...)` positionally stay valid). `_identity_document` adds `definition["validation"]` and `definition["wave_stop_change"]` each only when declared, so every fit without them keeps its identity byte for byte. A check definition refuses the key (`CHECK_TOP_LEVEL_KEYS` is unchanged). Update the module docstring's format description. No shipped fit is edited: a criterion is declared with the next fit definition.
- `validation.py`, measures. `ColumnReport` gains `sharpness = RMS(s_k) / RMS(y_k - mu_k)` over the column's pairs (exactly 1 for an exact predictive variance; `inf` when every residual is zero; NaN with no pairs), and `GroupReport.sharpness` becomes the largest of its columns' values (an overstated column cannot hide behind wide ones), replacing the pooled `median(s) / RMS(residual)`. `Measure` gains `interval`: for a group's coverage the run-clustered ratio interval (clusters are run keys; `p = sum c_r / sum n_r`, variance `R/(R-1) sum (c_r - p n_r)^2 / (sum n_r)^2`, `p +/- 1.96 sd` clipped to [0, 1], None below two runs), computed by one public function in `validation.py`, for example `clustered_ratio_interval(covered, totals)`, that `compute_measures` calls (Slice 30 imports it); for the joint false exclusion the exact Clopper-Pearson 95% interval of its count and denominator (`scipy.stats.binomtest(...).proportion_ci(method="exact")`; do not import `region`, which imports this module), omitted (None, and so no `marginal` label for that clause) when eligible run keys repeat across rows, because the rows are then not independent draws. `compute_measures` takes the row-to-run mapping as an optional keyword `runs` (None: each row is its own run) and `validate_emulator` passes the held-out run keys. The values of coverage and of the joint false exclusion do not change. The verdict is the only judgment: `validate_emulator` passes no `Thresholds` to `compute_measures`, the block is recorded under `thresholds`, `Measure.passed` stays null, and a group's maximum sharpness is descriptive (the `sharpness` clause is judged per column).
- Verdict. When the fit has a block, `validate_emulator` computes `verdict = {"status": "pass" | "fail", "marginal": bool, "clauses": [...]}`, each judged clause as `{"clause", "group", "column", "value", "threshold", "passed", "marginal"}`: per fitted group (the `Column.group` of the fit's masked columns) a `group` clause that fails when no masked column of it is usable or it has fewer than `MIN_GROUP_PAIRS` pairs (an absent or unusable fitted group fails; it is never skipped), a `coverage` clause (at or above `coverage_min`) and a `sharpness` clause per masked column with at least `MIN_GROUP_PAIRS` pairs (at or below `sharpness_max`, naming the column; a column with fewer pairs has its sharpness reported and not judged, since a handful of pairs makes the ratio noise); then the joint `false_exclusion` clause (at or below `false_exclusion_max`) and a `runs` clause (distinct held-out run keys at or above `min_runs`). Point estimates are judged as declared; a clause that passes is `marginal` when its interval crosses its threshold (coverage: lower end below `coverage_min`; false exclusion: upper end above `false_exclusion_max`); the verdict is marginal when it passes and any clause is. A fit with no block has `verdict` null: not judged. When the fit has a block and every masked column is unsupported by the emulator, or no held-out run has a value in any usable masked column (the two cases `validate_emulator` raises `ValidationError` for today), it writes a `fail` verdict whose clauses are the `group` clause of each fitted group, with the undefined measures (NaN, and an infinite sharpness) serialised as null so the record is strict JSON, instead of raising; with no block those two cases still raise as today.
- Record. `validation_path(store, emulator, held_out_set, fit_identity)` becomes `<store>/emulators/<id>/validation/<full fit identity>/<SET>.json`, a namespace disjoint from the legacy `<store>/emulators/<id>/validation-<SET>.json`, so validating one set under a second fit never replaces the first's record and a legacy file is never read or overwritten by a record of the new kind. `FORMAT_VERSION` becomes 2; the record gains `verdict`, per-column `sharpness`, the `interval`s, and `thresholds` including `min_runs` (null without a block). The campaign's seven `validation-<SET>.json` files are neither read, renamed nor overwritten by this command. `validate_command` drops its `thresholds` parameter (nothing passes one) and reads the block from `fit.validation`. `emulate --validate` prints one line `validation verdict: ...` naming each failed and each marginal clause, or `not judged (the fit declares no validation criterion)`, and exits 0 on every verdict (a negative answer is an answer); `report_validation`'s per-bin line gains the sharpness.
- Docs: README (`### emulate`, `## Fit and check definitions`) describe the block, the verdict and the record's name in place of "No pass/fail thresholds are applied". `bench/mimic-bench/VISION.md`, principle 7's bullet under *What the bench does not yet deliver*, becomes: "The criterion an emulator must pass is declared in a fit definition and judged by `emulate --validate`, but no later command yet checks it, and the planted-truth control, prediction over a region and comparison of calibrations are not yet commands."
- Size: expected about +190 package lines (`validation.py` +125, `fit_definition.py` +45, text) and +300 test lines (about 18 tests new or reworked; the pooled sharpness values `1/sqrt(20.7)` and `1/sqrt(4.625)` of `TestHandWorked` are re-worked as per-column values); the reviewer flags a large overrun.
- Any edit to one of the fourteen identity files follows the bump rule in `bench/mimic-bench/mimic_bench/code_versions.py`: this slice bumps no version; a behaviour-neutral or absent-when-unused edit re-records that file's fingerprint only. Here `fit_definition.py` is the one file: its fingerprint is re-recorded, `CODE_VERSIONS` stays all 1.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] The shipped `specs/sage16-fit-core.yaml` loads against the shipped `sage16` spec with identity `75a317c04005518a60a55f61d1b9c15fb5d4f7ce765dfc2e0880bf211ebdc340` and the scoring-code digest stays `e7b4b8583504d17fe59f5ba2d6c21b77516217a5f4d2a98acecf9a11a1c0ff40`; `tests/test_code_versions.py` passes with `CODE_VERSIONS` all 1, the only edit in `code_versions.py` being the `fit_definition.py` fingerprint.
- [ ] A fit with a complete block parses and has another identity whose document holds `definition.validation`; a fit declaring only `wave_stop_change` parses and has a third identity; `wave_stop_change` 0 or negative is refused naming `wave_stop_change`. Each of a missing criterion key, an unknown key, `coverage_min` 0 or 1.2, `false_exclusion_max` 1.2, `sharpness_max` 0, `min_runs` 0 or 1.5, and a boolean value is a `FitDefinitionError` naming `validation.<key>`; a check definition carrying `validation` is refused naming `validation`.
- [ ] Hand-worked per-column sharpness: sd (1, 1, 2, 2) over residuals (1, -1, 2, -2) is exactly 1; every sd times 1.5 gives 1.5; all-zero residuals give `inf`; a group's sharpness is the largest of its columns'.
- [ ] Hand-worked intervals: `clustered_ratio_interval` of (2, 3, 1) pairs covered of (3, 3, 3) gives coverage 2/3 and interval [0.2895, 1.0] (four decimals, upper end clipped), and `compute_measures` gives the same interval for those clusters; a joint false exclusion of 7 of 256 (0.0273) over distinct run keys passes `false_exclusion_max` 0.05 and is `marginal` because the exact upper end is 0.0555.
- [ ] When eligible run keys repeat across rows, the joint false exclusion's interval is None and its clause is not `marginal`, whatever the count.
- [ ] Known-good: a synthetic emulator and held-out set drawn from its own generating process (fixed seed, exact predictive variance) gives `pass` under a block its measures meet. Known-bad (must fail): the same data with every sd halved fails the `coverage` clause and with every sd doubled fails the `sharpness` clause, each naming its group or column; one column with every sd times 1.5 beside an exact column of 100 times the scale fails `sharpness` at 1.3.
- [ ] A fitted group with no usable column, a group under 200 pairs, and fewer distinct held-out runs than `min_runs` each give `fail` with the `group` or `runs` clause named; none is skipped. A masked column with fewer than 200 pairs has its sharpness in the record and no `sharpness` clause.
- [ ] With a block, an emulator that supports none of the fit's masked columns, and one whose held-out set has no value in any usable masked column, each write a record whose `verdict.status` is `fail` with a `group` clause per fitted group, exit 0, and the file parses under a strict JSON loader (undefined measures are null); the same two cases with a fit that has no block still raise `ValidationError`.
- [ ] `validate_command` writes `emulators/<id>/validation/<full fit identity>/<SET>.json` with `format_version` 2; validating the same set under a second fit leaves the first record's bytes identical; a pre-existing legacy `validation-<SET>.json` is neither read nor overwritten (its bytes and modification time are unchanged); a fit without a block writes `verdict` null and prints "not judged"; every verdict returns 0.
- [ ] Coverage and joint false-exclusion values on the existing control arrays are unchanged.
- [ ] The README and VISION edits are made as stated, and a grep of the added text for a campaign label or `docs/dev/` finds none.
- Inputs: held-out arrays with at least one pair per judged group; a group with no pair has NaN measures and is not usable; a zero residual column has sharpness `inf`.
- Behaviour that must not change: the identity of every fit without a block; `Thresholds` and `compute_measures` keep their roles and the positional arguments they had; no command other than `emulate` reads a validation record.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/fit_definition.py`
  - `bench/mimic-bench/mimic_bench/validation.py`
  - `bench/mimic-bench/mimic_bench/code_versions.py` (fingerprint rows only)
  - `bench/mimic-bench/mimic_bench/cli.py` and `bench/mimic-bench/mimic-bench.py` (only a stale mention of the record's file name, if one remains)
  - `bench/mimic-bench/tests/test_validation.py`
  - `bench/mimic-bench/tests/test_fit_definition.py`
  - `bench/mimic-bench/README.md`
  - `bench/mimic-bench/VISION.md`
- Functions/classes/components allowed to change: `fit_definition`: `_parse`, `_identity_document`, a new `ValidationBlock`, `FitDefinition` (two new fields); `validation`: `ColumnReport`, `GroupReport`, `Measure`, `compute_measures`, the new public `clustered_ratio_interval`, a new verdict function and its dataclass, `Validation.as_json`, `validate_emulator`, `validation_path`, `write_validation`, `report_validation`, `validate_command`, `FORMAT_VERSION`.
- Tests allowed or expected to change: `test_validation.py` (`TestHandWorked`, `TestKnownGood`, `TestKnownBad`, `TestValidateCommand`, `TestUsage` reworked or extended); `test_fit_definition.py` (block parse, refusals, identity).

### Explicit Non-Goals
- Gating `region`, `benchmark`, `rescore` or any other command on the verdict, `--allow-unvalidated`, and `report` text (Slice 18); acting on `wave_stop_change` (Slice 19).
- Editing any shipped fit or spec, choosing threshold values, and running `emulate --validate` against the campaign store (it writes a record).
- Any `CODE_VERSIONS` bump, the campaign store, binary and dossier, and the calibration spec files.

### Risk Flags
- Risky surfaces touched: identity (the fit definition document, in the hashed `fit_definition.py`) and the validation record format
- Approval needed before implementation: no
- Difficulty: hard
- Recommended Developer: `claude-opus-5-5`, high effort

### Validation Plan
- Tests to add/update: those above; `test_region.py` and `test_posterior.py` build `FitDefinition` directly and must pass unchanged.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_validation.py'` and the same for `test_fit_definition.py`, `test_code_versions.py`, `test_region.py` and `test_posterior.py`; `mimic_venv/bin/python3 -m black --check` and `-m isort --check-only` on the changed Python files; `make check-docs`; `make tests-bench` delegated to a subagent with `./mimic` built so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: none; no store command is run.

### Rollback Path
- Revert the slice's commit; the fingerprint row reverts with it.
- Records already written under `emulators/<id>/validation/<full fit identity>/` stay in a store and are read by nothing earlier.

---

## Slice 18: Commands state the verdict and refuse a failed emulator

### Intended Change
- After Slice 17 (the block and the fit-keyed records) and after Slices 9 and 13 (the call sites are in `region.py`, `rescore.py` and `benchmark.py`'s `benchmark_command`). `region`, `benchmark` and `rescore` each call one gate beside their `load_emulator(store, emulator_id)`, inside the store lock and before any sample, scan or run; `sensitivity` states the records and never refuses.
- `validation.py`: `emulator_gate(store, emulator_id, fit, *, allow_unvalidated=False, report=print)` returns `{"status": "passed" | "not judged" | "overridden", "records": [{"set", "file", "sha256", "verdict", "marginal"}], "reason": ...}` (`reason` only when overridden). Rules: a fit with no block is `not judged`, no file is read, and the command proceeds; otherwise it reads `<store>/emulators/<id>/validation/<full fit identity>/*.json` only (a legacy `validation-<SET>.json` is never read or overwritten), each of which must be a format-2 record of this emulator and fit identity whose verdict `status` is exactly `pass` or `fail` (else `ValidationError` naming the file), and the status is `passed` when at least one record's verdict is `pass` and none is `fail` (an emulator that failed any held-out set under this fit is not trusted, so validating on further sets until one passes does not admit it); otherwise (no record, or any failed record) it raises `ValidationError` (exit 1) naming the emulator, the fit and each record found with its verdict, and for "no record" only giving the remedy `emulate --emulator <id> --validate <set> --fit <fit>` (a failed record is named with `--allow-unvalidated` as the only way past it, since validating on further sets does not admit the emulator), unless `allow_unvalidated`, which proceeds with status `overridden` and a `reason` of `no record` or `a failed record`. It prints one line: the passing records with their SHA-256 prefix, `not judged (the fit declares no validation criterion)`, or `OVERRIDDEN (--allow-unvalidated): <reason>`.
- The block is recorded under `validation` in `region.json` (`region_document`), `rescore.json` (`rescore_document`) and `benchmark.json` (`benchmark_document`), additively, with no format bump. `region --posterior` is gated once, by `region`. `benchmark`'s gate runs before `planned_keys`, and its result reaches `benchmark_document` through `_finish`. `benchmark` reads the record at its own time, so a re-validation that failed after the region was computed refuses the benchmark. `rescore.json` keeps its replace-on-rerun policy (the recorded block is replaced with the file).
- `cli.py`: `--allow-unvalidated` (a flag) on the `region`, `benchmark` and `rescore` parsers, passed as `allow_unvalidated` to the three commands; no other command takes it.
- `sensitivity.py`: after `check_emulator`, print one line per record of the emulator, those under `validation/<full fit identity>/` and the legacy `validation-*.json` files (held-out set, first 12 hex of the fit identity where there is one, `pass`, `fail` or `not judged`; a legacy record, which has no `verdict` as the campaign's, is `not judged`); it never refuses and writes nothing new.
- `report.py`: the region and benchmark sections print the recorded block as one line when the document has it; a document without it prints as before.
- Docs: README (`### region`, `### benchmark`, `### rescore`, `### sensitivity`) state the gate, the flag and the recorded block. VISION principle 7's bullet becomes: "The planted-truth control, prediction over a region and comparison of calibrations are not yet commands."
- Size: expected about +95 package lines (`validation.py` +55, three call sites +20, `cli.py` +12, `sensitivity.py` +10, `report.py` +10) and +170 test lines (about 14 tests); the reviewer flags a large overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] With a fit that declares no block, `region`, `benchmark` and `rescore` proceed with no flag, print "not judged", and record `validation.status` `not judged` with `records` empty; `check`, `confirm` and `report` take no new flag.
- [ ] With a block and no record under the fit identity, each of the three refuses with `ValidationError` (exit 1) naming the emulator and fit identity, and writes nothing: no `region.json`, `rescore.json` or `benchmark.json`, no stored set, no run.
- [ ] Known-good and known-bad pair: with a passing record the command runs and records `passed` with the record's file name and a SHA-256 equal to the file's; the same record with its verdict changed to `fail` (and no other record) is refused, and a passing record beside a failing one under the same fit is refused; a passing record under another fit identity does not count, so `rescore` under a second fit refuses until `emulate --emulator <id> --validate <set> --fit <second>` has been run.
- [ ] `--allow-unvalidated` lets a refused command run, prints the override, and records `overridden` with the reason; given with a passing record it records `passed`.
- [ ] `benchmark` refuses when the record was replaced by a failing one after the region was written.
- [ ] A legacy `validation-<SET>.json` beside the new directory is not read by the gate: with only a legacy record, a fit with a block refuses as having no record, and the legacy file's bytes are unchanged. A fit-keyed record that is not JSON, names another emulator or fit identity, is not format 2, or has a verdict whose status is neither `pass` nor `fail` is a `ValidationError` naming the file.
- [ ] `sensitivity` on an emulator whose record fails runs, prints that line and returns 0; an emulator whose only records are format 1 prints `not judged`.
- [ ] `report` prints the recorded block for a region and a benchmark document that carry one, and renders a campaign-shaped document without one exactly as before.
- [ ] VISION is edited as stated, and a grep of the added text for a campaign label or `docs/dev/` finds none.
- Behaviour that must not change: exit statuses (1 for the refusal, 0 otherwise); the settings hash, directory names and bytes of every artifact other than the added `validation` key; the shipped fits (none declares a block).

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/validation.py`
  - `bench/mimic-bench/mimic_bench/region.py`
  - `bench/mimic-bench/mimic_bench/rescore.py`
  - `bench/mimic-bench/mimic_bench/benchmark.py`
  - `bench/mimic-bench/mimic_bench/sensitivity.py`
  - `bench/mimic-bench/mimic_bench/report.py`
  - `bench/mimic-bench/mimic_bench/cli.py`
  - `bench/mimic-bench/tests/test_validation.py`
  - `bench/mimic-bench/tests/test_region.py`
  - `bench/mimic-bench/tests/test_rescore.py`
  - `bench/mimic-bench/tests/test_benchmark.py`
  - `bench/mimic-bench/tests/test_sensitivity.py`
  - `bench/mimic-bench/tests/test_report.py`
  - `bench/mimic-bench/README.md`
  - `bench/mimic-bench/VISION.md`
- Functions/classes/components allowed to change: a new `emulator_gate` in `validation`; `region_command` and `region_document`; `rescore_command` and `rescore_document`; `benchmark_command`, `_finish` (carrying the gate result to the document) and `benchmark_document`; `sensitivity_command`; the region and benchmark sections of `report`; the three parsers and handlers in `cli`.
- Tests allowed or expected to change: new gate tests in `test_validation.py` and one refusal-and-override test per command; `test_sensitivity.py`, `test_report.py`.

### Explicit Non-Goals
- New measures or thresholds, a `--fit` option on `sensitivity`, a gate on `check`, `confirm` or `report`, and refusing on a marginal pass.
- Editing any shipped fit; a criterion for the shipped fits belongs to the next fit definition.
- Any `CODE_VERSIONS` bump (no identity file is edited), the campaign store, binary and dossier, and the calibration spec files.

### Risk Flags
- Risky surfaces touched: public CLI (three commands refuse an emulator) and record fields (`validation` in three artifacts)
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: `claude-sonnet-5-5`, high effort

### Validation Plan
- Tests to add/update: those above.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_validation.py'` and the same for `test_region.py`, `test_rescore.py`, `test_benchmark.py`, `test_sensitivity.py` and `test_report.py`; black and isort checks on the changed Python files; `make check-docs`; `make tests-bench` delegated to a subagent with `./mimic` built so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: none against the campaign store (every gated command writes or locks).

### Rollback Path
- Revert the slice's commit; no stored state changes.
- `region.json`, `rescore.json` and `benchmark.json` written meanwhile keep an extra `validation` key that every reader ignores.

---

## Slice 19: The region says what its numbers are

### Intended Change
- After Slice 17 (the fit's top-level `wave_stop_change` key) and Slice 9 (the single `region.json` reader); the changes land in `region.py` and the region section of `report.py`.
- The volume interval's scope. `region.py` gains a constant `VOLUME_INTERVAL_SCOPE` (text: sampling only, this emulator: the Monte Carlo error of the Sobol sample, not the emulator's own uncertainty and not the difference between two emulators). `region_document` records it as `volume.interval_scope`; `report_region` prints "sampling only, this emulator" beside the 95% interval; `report._region_section` prints the same constant for every region (the label is true of regions written before it was recorded, so the report does not read the field), and prints the stored `stop_below` and `stop_met` change line when the region records them (a region without them prints as before).
- The stopping rule, reported and never acted on. `region_change(previous, current, stop_below=None)` and `RegionChange` gain `stop_below` and `stop_met` (`abs(relative) < stop_below`, strictly; not met when the relative change is undefined; both null with no rule). `region_command` passes `fit.wave_stop_change` when the fit declares one. The change block of `region.json` records both, and the printed change line adds `stopping rule (change below <X>): met` or `not met`. Exit status, files and the wave proposal are unchanged by the answer.
- The column warning. A constant `MIN_USABLE_COLUMNS = 3` in `region.py`: when `usable_columns(...).usable` is below it, `region` prints `warning: ...` naming the count and saying that with fewer than three usable columns the second-largest `I` is the smaller of two or the only one, and records it in a new `warnings` list of `region.json` (always present, empty when there is none); the report's region section prints each warning.
- The training-mismatch message. `region.emulator_training` refuses an emulator whose training sets now give another identity. When the re-read rows differ from the emulator's recorded `training.runs` (a run changed, was excluded or is missing), the `RegionError` names each changed row as `<set>/<row id>` through `validation`'s row-change function (rename `_training_run_changes` to `training_run_changes`, one definition, its caller in `validation._training_executable` updated) and says to run the missing or stale rows and then refit (the existing cap of ten named rows, `MAX_NAMED_ROWS`, holds, the rest counted); when the rows are the same but the identity differs, or `training.runs` is absent or malformed, keep today's explanation (a changed reduction, column transform or training code) and "refit it".
- Docs: README `### region` states the interval's scope, the stop rule and the warning.
- Size: expected about +50 package lines (`region.py` +30, `report.py` +10, `validation.py` rename) and +95 test lines (about 8 tests); the reviewer flags a large overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] `region.json` has `volume.interval_scope` equal to `VOLUME_INTERVAL_SCOPE`; the printed region line and the report's region section both contain "sampling only, this emulator".
- [ ] The report's region section prints the stored stop-rule line for a region whose change block records `stop_below` and `stop_met`, and none for one that does not.
- [ ] With a fit declaring `wave_stop_change` 0.10 and `--previous`, a relative change of +0.04 prints and records `met`; +0.25 and -0.25 record `not met`; exactly 0.10 records `not met` (strictly below); an undefined change (previous fraction zero) records `not met`; a fit without the key records `stop_below` and `stop_met` null and prints today's change line.
- [ ] A change that meets the rule still writes the region and, with `--propose-wave`, proposes the wave, and the command returns 0.
- [ ] A fit with 2 usable columns and one with 1 record exactly one warning each naming the count; one with 3 records `warnings` equal to `[]`; the 2-column hand-worked case (the second-largest of two `I` is the smaller, so a point matching one column passes) is a test.
- [ ] Replacing, excluding or removing one training row's stored run makes `emulator_training` raise `RegionError` whose message contains that row's `<set>/<row id>` and no unchanged row's; a changed column-transform or training code with the same rows raises `RegionError` naming no row.
- [ ] `validation.training_run_changes` is the one definition and `validate_command`'s refusal of changed training runs is unchanged in outcome.
- [ ] The region report on a stored-format region fixture (no `interval_scope`, no `warnings`) renders without error.
- [ ] A grep of the added text for a campaign label or `docs/dev/` finds none.
- Behaviour that must not change: the volume fraction, its interval, the settings hash and the directory names; the exit status of every command; `region_change`'s output for a call with no rule.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/region.py`
  - `bench/mimic-bench/mimic_bench/validation.py` (the rename only)
  - `bench/mimic-bench/mimic_bench/report.py`
  - `bench/mimic-bench/tests/test_region.py`
  - `bench/mimic-bench/tests/test_report.py`
  - `bench/mimic-bench/tests/test_validation.py` (the renamed function's tests only)
  - `bench/mimic-bench/README.md`
- Functions/classes/components allowed to change: `region.region_change`, `RegionChange`, `region_document`, `report_region`, `region_command` (the argument to `region_change`), `emulator_training`, a constant each for the scope and the column count, a warnings list built where `usable_columns` is called; `validation._training_run_changes` (renamed); `report._region_section`.
- Tests allowed or expected to change: `test_region.py` (`TestRegionChange`, the command and refusal classes, the interval and warning tests); `test_report.py` (region section); the call sites of the renamed function.

### Explicit Non-Goals
- Acting on the stop rule, refusing a region on few columns, a declared minimum-column setting, and the benchmark's record of the posterior's convergence (Slice 21).
- Editing the fit definition's parser (Slice 17 added the key) or any shipped fit; any `CODE_VERSIONS` bump; the campaign store, binary and dossier; the calibration spec files.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: easy
- Recommended Developer: `claude-sonnet-5-5`, medium effort

### Validation Plan
- Tests to add/update: those above.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_region.py'` and the same for `test_report.py` and `test_validation.py`; black and isort checks on the changed Python files; `make check-docs`; `make tests-bench` delegated to a subagent with `./mimic` built so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: none (no store is read); record the wording of the three new printed lines in `validation.md`.

### Rollback Path
- Revert the slice's commit; no stored state changes.
- Regions written meanwhile keep the added `interval_scope`, `warnings` and change fields, which every reader ignores.

---

## Slice 20: Search the unit cube; report where the best sits

### Intended Change
- After Slice 13 (the code is in `searches.py` and `benchmark.py`) and Slice 9. Today `run_searches` takes `bounds = region.bounds`, the region's non-implausible bounding box, so a search cannot leave the region and a best point can sit on the region's wall unreported.
- `searches.py`: `run_searches` uses the unit cube, `((0.0, 1.0),) * dimension`, whatever the region says, for `swarm_hash`, every `Search(...)` (and so the polish's trust-region box), each set's provenance `settings.bounds` and `SwarmRun.bounds`. `RegionRecord.bounds` and the `region.bounding_box_unit` entry of `benchmark.json` stay (information). The posterior draws still give the start points, clipped to the cube.
- A domain marker keeps a rerun from overwriting an old file: `search_settings` gains `"domain": "unit_cube"`, recorded under `settings.search` and hashed by `settings_hash` (in `benchmark.py`), so the same inputs as a stored box-era benchmark give a new `<fit id>-<settings hash>` directory and never rewrite its `benchmark.json`. Old directories stay readable (`check`, `confirm` and `report` read by path, and none reads `settings.search`).
- `on_face`: `searches.py` gains `FACE_TOLERANCE = 0.01` (of the unit range) and `faces_of(unit, names)`, giving per searched parameter `"lower"` (unit at most 0.01), `"upper"` (unit at least 0.99) or null. `benchmark_document` adds it as `best.on_face`; `_report` prints `on a face of the search box: <name> (lower), ...` or `no parameter on a face`; `report._benchmark_section` prints one line from `best.on_face` when present (stored benchmarks lack it).
- Docs: README `### benchmark` and the module docstrings that say a search stays inside a region's bounding box (`benchmark.py`, `searches.py`).
- Size: expected about +25 package lines and +75 test lines net of about 10 existing tests re-pointed from `region.bounds` to the cube (about 5 new tests); the reviewer flags a large overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] For a region fixture whose bounding box is [0.4, 0.6] on every parameter, the `Search` box, every `SwarmRun.bounds` and `benchmark.json` `swarms[*].bounds` are [0.0, 1.0] per parameter, and `swarm_hash` differs from the hash computed with the region's box (the known-bad: the box-era name).
- [ ] `settings.search.domain` is `unit_cube`; `settings_hash` differs from the value for the same inputs without the marker; rerunning a fixture whose stored `benchmark.json` predates the marker writes a new directory and leaves the old file's bytes identical.
- [ ] `faces_of` at the boundary: units 0.0 and 0.01 are `lower`, 0.0101 is null, 0.99 and 1.0 are `upper`, 0.9899 is null; a best with one parameter on each face records both in `best.on_face` and prints both.
- [ ] `best.on_face` appears in `benchmark.json` for a fresh benchmark with every searched parameter as a key; the printed face line appears once.
- [ ] `check`, `confirm` and `report` read a benchmark fixture with and without `on_face` and `settings.search.domain`; `report` prints the face line only for the one that has it.
- [ ] The re-pointed tests pass with no assertion weakened, and no hashed file is edited (`tests/test_code_versions.py` passes untouched).
- [ ] A grep of the added text for a campaign label or `docs/dev/` finds none.
- Behaviour that must not change: the swarm and polish algorithms and their settings; `benchmark.json`'s other fields; the exit statuses.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/searches.py`
  - `bench/mimic-bench/mimic_bench/benchmark.py`
  - `bench/mimic-bench/mimic_bench/report.py`
  - `bench/mimic-bench/tests/test_benchmark.py`
  - `bench/mimic-bench/tests/test_report.py`
  - `bench/mimic-bench/README.md`
- Functions/classes/components allowed to change: `searches.run_searches`, `search_settings`, a new `faces_of` and `FACE_TOLERANCE`; `benchmark.benchmark_document`, `_report`, `settings_hash` (it takes the changed `search` mapping, no signature change); `report._benchmark_section`.
- Tests allowed or expected to change: the tests that read `region.bounds` or build `swarm_hash` with it in `test_benchmark.py`, new tests for the box, the marker and the faces; `test_report.py` for the face line.

### Explicit Non-Goals
- The ranges file, the swarm and polish algorithms, an option to search the region's box, the null control and verdict (Slice 21), and changing the exit status.
- Re-running any stored benchmark; the campaign store, binary and dossier; the calibration spec files; any `CODE_VERSIONS` bump.

### Risk Flags
- Risky surfaces touched: benchmark identity (the settings hash changes for new benchmarks)
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: `claude-sonnet-5-5`, high effort

### Validation Plan
- Tests to add/update: those above.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_benchmark.py'` and the same for `test_report.py` and `test_code_versions.py`; black and isort checks on the changed Python files; `make check-docs`; `make tests-bench` delegated to a subagent with `./mimic` built so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: none against the campaign store; `validation.md` records one fixture's settings hash before and after the marker.

### Rollback Path
- Revert the slice's commit.
- Benchmark directories written meanwhile keep their new names and stay readable; the reverted code does not reuse them (its settings hash lacks the marker).

---

## Slice 21: The agreement gate's null control and verdict

### Intended Change
- After Slice 20 (the start batches are on the unit-cube domain the null is defined on), Slice 13 (`agreement.py`) and Slice 9 (the posterior reader). The agreement rule keeps its declared thresholds (they are in the settings hash); this slice adds a control and states a verdict.
- `agreement.py`: `start_batch_best(swarm)` gives the lowest-score point (the earliest on a tie) of `swarm.history` with `phase == SWARM` and `generation == 1`; `null_agreement(swarms, summary, constrained, *, score_margin, score_fraction)` applies `agreement(...)` unchanged to `dataclasses.replace(swarm, best=start_batch_best(swarm))` for each swarm, with the same thresholds, so its allowance is `score_margin + score_fraction x` the null's own lowest score.
- `benchmark.py`: `_finish` computes the null and `vacuous = agreed.agree and (null.agree or no constrained parameter)`. `benchmark_document` adds `agreement.null` (the Agreement JSON of the null) and `agreement.vacuous`; `agreement.agree` and every existing field keep their meaning. It adds a top-level `verdict`: `{"searches": "agree" | "disagree", "differ": [...], "vacuous": bool, "vacuous_reason": "null control agrees" | "no parameter constrained" | null, "best": <the best's label> | null}`, `differ` listing `scores` and each parameter that differs; when both vacuity conditions hold the reason is `no parameter constrained`. `_report` prints, after the agreement lines, one line starting `benchmark verdict:` that states the agreement, names what differs, flags a vacuous pass with its reason and gives the best's label (or that no run has a score). The exit status stays 0 for every verdict (a failed run still gives 2).
- The posterior's convergence is recorded, not enforced: `benchmark.json` `posterior.convergence` is `{"converged": bool, "draws_short": bool, "shortfall": [{"name", "kinds"}]}` copied from the `convergence` block of the `posterior.json` that the posterior reader returns (`PosteriorRecord.document`), and `_report` prints `posterior: converged` or `posterior: not converged (<the shortfall coordinates, or too few draws>)`. A benchmark never refuses an unconverged posterior.
- `report.py`: the benchmark section's agreement paragraph prints the verdict, the null's best scores and the vacuous flag when `verdict` and `agreement.null` are present; a stored benchmark without them prints as before.
- Docs: README `### benchmark` states the null control, the verdict line, that the exit status is 0 for every verdict and the recorded convergence.
- Size: expected about +65 package lines (`agreement.py` +25, `benchmark.py` +30, `report.py` +10) and +140 test lines (about 10 tests); the reviewer flags a large overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] `agreement.null` equals `agreement()` applied to the generation-1 bests: three searches whose start-batch bests score 6.84, 5.55 and 6.05 give a null spread of 1.29 against an allowance of 2 + 0.05 x 5.55 = 2.2775, so the null's scores agree (hand-worked in the test).
- [ ] Known-good: three searches whose bests agree and whose start-batch bests differ by more than the null's allowance give `vacuous` false and `vacuous_reason` null.
- [ ] Known-bad (must be flagged): start-batch bests that already agree give `vacuous` true with reason `null control agrees`; a benchmark with no constrained parameter gives `vacuous` true with reason `no parameter constrained`, also when its null agrees; a gate that does not agree gives `vacuous` false whatever the null does.
- [ ] `agreement.agree`, `best_scores`, `allowed`, the thresholds and the settings hash of a fixture are identical before and after the slice.
- [ ] The verdict is written and printed for each of: searches agree, searches differ (naming `scores` or the parameter), a best labelled outside the region, and no run with a score (`best` null); the exit status is 0 for each, and 2 only when a run failed, as today.
- [ ] `posterior.convergence` (with `draws_short`) is recorded for a converged and an unconverged posterior fixture; the unconverged one does not refuse and prints the not-converged line.
- [ ] `report` prints a benchmark fixture of the previous layout (no `verdict`, `agreement.null` or `posterior.convergence`) without the new lines and prints them for a new one (the readers' acceptance of old files is the shared reader's tests).
- [ ] A grep of the added text for a campaign label or `docs/dev/` finds none.
- Inputs: a swarm history whose generation-1 points have a score of `+inf` has a null best of `+inf`, whose scores do not agree; the null of one swarm is the swarm's best when every generation-1 point is the best.
- Behaviour that must not change: the agreement rule and its thresholds; set names and directories; `benchmark.json`'s other fields.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/agreement.py`
  - `bench/mimic-bench/mimic_bench/benchmark.py`
  - `bench/mimic-bench/mimic_bench/report.py`
  - `bench/mimic-bench/tests/test_benchmark.py`
  - `bench/mimic-bench/tests/test_report.py`
  - `bench/mimic-bench/README.md`
- Functions/classes/components allowed to change: new `start_batch_best` and `null_agreement` in `agreement`; `benchmark._finish`, `benchmark_document`, `_report`; `report._benchmark_section`.
- Tests allowed or expected to change: the agreement tests (extended with the null and the vacuous cases), the benchmark command tests (verdict, convergence, exit status), `test_report.py` (benchmark section).

### Explicit Non-Goals
- Changing the thresholds, a relative margin, a new hashed setting, and an exit status for a verdict (decision: a verdict is an answer).
- Refusing an unconverged posterior, the search itself, and the unit-cube domain (Slice 20).
- Re-running or rewriting any stored benchmark; the campaign store, binary and dossier; the calibration spec files; any `CODE_VERSIONS` bump.

### Risk Flags
- Risky surfaces touched: public output (the benchmark verdict line and `benchmark.json`)
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: `claude-sonnet-5-5`, high effort

### Validation Plan
- Tests to add/update: those above.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_benchmark.py'` and the same for `test_report.py`; black and isort checks on the changed Python files; `make check-docs`; `make tests-bench` delegated to a subagent with `./mimic` built so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: none; no store is read.

### Rollback Path
- Revert the slice's commit; no stored state changes.
- Benchmarks written meanwhile keep the added `verdict`, `agreement.null`, `agreement.vacuous` and `posterior.convergence` fields, which every reader ignores.

---

## Slice 22: Confirmation scored against the fit

### Intended Change
- After Slice 13 (`confirm.py`) and Slice 10 (the single `benchmark.json` reader). All changes land in `confirm.py` (`confirm_command`, `confirm_hash`, `confirm_document`, `compare_runs`, `_report_confirm`, `CONFIRM_NOTE`), `cli.py` and the confirmation section of `report.py`.
- `confirm` takes `--fit` (required): `confirm_command(spec_path, repo_root, fit_path, benchmark_file, first_file, last_file, ...)` loads it against the spec (not the box spec) and refuses, as a `BenchmarkError` naming both identities, a fit whose identity differs from the `fit_definition.identity` the benchmark records (`confirm.read_benchmark_best` already parses and validates that identity, which prefixes the name of `BenchmarkBest.directory`; no reader change).
- Floored columns (floored in either run) leave each statistic's summary: `compared` counts only the columns valued in both runs and not floored in either, `floored` counts those left out, and every column is still listed with its flag. Each column gains `difference` (`y_box - y_spec_box`, in the column's output units, dex for the built-in kinds) and `difference_obs_sigma` (`difference / sigma_obs` from the fit's `observed`; null for a column the fit does not mask, where the fit's `sigma_obs` is 0, or when either run has no value); `difference_sigma` keeps its meaning. Each statistic's summary keeps `largest_abs_difference_sigma` and `largest_column` and gains the largest in each other unit with its column (`largest_abs_difference` and `largest_difference_column`; `largest_abs_difference_obs_sigma` and `largest_obs_sigma_column`).
- The box run is scored: the document gains `fit` (`{"name", "identity"}`) and `scores` = `{"spec_box": S, "box": S}` with `S = {"total", "per_statistic", "floored"}` from `scoring.score(fit, columns)` of each run (`spec_columns`, `box_columns`), and `_report_confirm` prints both totals.
- The rule is versioned in the hash. `confirm_hash` hashes `{"benchmark_sha256", "box", "rule": 2}` and the document records `rule_version` 2; `CONFIRM_NOTE` describes the new rule. For the campaign's benchmark SHA-256 `64fa88d6bc3645343f0b540192d6d8db119d66fed0b6ed1e1dbde166353a1dc7` and box 0 to 511 the rule-1 hash is `4378c400c74d` (the stored `confirm-4378c400c74d.json`) and the rule-2 hash is `4f959ee9d6a6`, so a rerun writes the set `cf-4f959ee9d6a6` and a new file beside the old one, never over it. No code for rule 1 is kept. The box run's key excludes the set, so no Mimic run is started for a stored box run.
- `cli.py`: `--fit` on the `confirm` parser and handler. `report.py`: `_confirm_section` prints the new columns, the per-statistic largest in each unit and both scores when the file has them; a stored rule-1 confirmation prints as before.
- Docs: README `### confirm`: the flag, the three units, floored columns left out, the scores, and the rule version.
- Size: expected about +65 package lines (`confirm.py` +45, `cli.py` +8, `report.py` +12) and +125 test lines (about 8 tests); the reviewer flags a large overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] `confirm_hash` of the SHA-256 above with box 0 to 511 is `4f959ee9d6a6`; the same document without `rule` hashed in the test is `4378c400c74d`; two different benchmarks or boxes still give different hashes.
- [ ] `--fit` is required (a usage error without it); a fit of another identity than the benchmark's is refused with `BenchmarkError` before anything is stored, naming both identities.
- [ ] Known-bad: a floored column that would otherwise be a statistic's largest difference is not the largest (`largest_column` names the next), `compared` excludes it, `floored` counts it, and it is still listed in `columns` with `floored` true.
- [ ] Hand-worked on a two-column fixture: `difference` equals `y_box - y_spec_box` and `difference_obs_sigma` equals that over the fit's `sigma_obs`; an unmasked column has `difference_obs_sigma` null.
- [ ] A masked column whose fit `sigma_obs` is 0 has `difference_obs_sigma` null and the document is strict JSON (one test).
- [ ] `scores.box.total` equals `scoring.score(fit, box_columns).total` and `scores.spec_box.total` equals `score(fit, spec_columns).total` on the fixture, with `per_statistic` and `floored` present.
- [ ] A confirmation rerun with the same inputs prints `unchanged (already written)` and rewrites nothing; a rerun whose content differs still stops as today.
- [ ] `report` renders a stored-format confirmation fixture (no `fit`, `scores`, `difference` or `rule_version`) exactly as before and a new one with the added columns and scores.
- [ ] No hashed file is edited (`tests/test_code_versions.py` passes untouched).
- [ ] A grep of the added text for a campaign label or `docs/dev/` finds none.
- Behaviour that must not change: the box run's key and the reuse of a stored box run; the refusals for changed run-time inputs; the written-once rule; `difference_sigma`.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/confirm.py`
  - `bench/mimic-bench/mimic_bench/cli.py`
  - `bench/mimic-bench/mimic_bench/report.py`
  - `bench/mimic-bench/tests/test_benchmark.py`
  - `bench/mimic-bench/tests/test_report.py`
  - `bench/mimic-bench/README.md`
- Functions/classes/components allowed to change: `confirm.BenchmarkBest` and `confirm.read_benchmark_best` (read, not changed), `confirm_command`, `confirm_hash`, `confirm_document`, `compare_runs`, `ComparedColumn`, `_confirmation`, `_report_confirm`, `CONFIRM_NOTE`; the confirm parser and handler in `cli`; `report._confirm_section`.
- Tests allowed or expected to change: the confirm tests in `test_benchmark.py` (`TestCompareRuns`, `TestConfirmSummary`, `TestConfirm` and their case class); `test_report.py` (confirmation section; `ReportCase`'s `confirm` call gains `--fit`).

### Explicit Non-Goals
- A partial-box volume term or any discrepancy model, a `consistency` label for the box run, and changing the rule-1 file.
- Re-confirming on the campaign store (it writes a new file and a set).
- The campaign store, binary and dossier; the calibration spec files; any `CODE_VERSIONS` bump.

### Risk Flags
- Risky surfaces touched: a written-once file and its hash scheme (the confirmation hash and set name), and a public CLI argument
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: `claude-sonnet-5-5`, high effort

### Validation Plan
- Tests to add/update: those above.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_benchmark.py'` and the same for `test_report.py` and `test_code_versions.py`; black and isort checks on the changed Python files; `make check-docs`; `make tests-bench` delegated to a subagent with `./mimic` built so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: none; no store is read.

### Rollback Path
- Revert the slice's commit.
- A `confirm-<h>.json` and set written under rule 2 stay in a store; the reverted code does not read them as its own.

---

## Slice 23: The sensitivity summary matrix

### Intended Change
- Today `report._sensitivity_section` prints one long table per statistic (about 1,100 of a campaign report's 1,500 lines) and no overview. This slice leads the section with a matrix and groups its parameters by the modules that read them.
- `metadata.py`: a reader `read_parameter_modules(package_dir)` returning `{parameter name: (module names, sorted)}` from `<package_dir>/modules/*/module_info.yaml` (`module.name` and `module.dependencies.parameters`, read with the strict loader `_load_yaml`; a module with no such list contributes nothing; a package with no `modules/` gives `{}`). A file that is not YAML or lacks `module.name` is a `MetadataError` naming the file. The bench names no model: the directory is the spec's, `spec.repo_root / "models" / spec.model`. A parameter declared by several modules is listed under each in the module row; a parameter no module declares is `ungrouped`.
- `report.py`: a function builds the matrix from the sensitivity document, the fit and the module map and `_sensitivity_section` prints it first, before the per-statistic tables (which follow unchanged). Rows: the document's statistics; columns: the spec's searched parameters, ordered by their first module (then spec order), `ungrouped` last, with a first row `module` giving each parameter's modules. A cell is the statistic's column with the largest `total` index for that parameter's input `u_<name>`: `<total> <direction>, <range> <range_units> at <label>`, plus `(<range / sigma_obs> sigma_obs)` when the fit masks that column (`sigma_obs` from `inputs.fit.observed(statistic)`, matched by label; the ratio is omitted for a statistic outside the fit and for a column whose `sigma_obs` is 0); a statistic with no supported column has dashes. The numbers go through the writer's `w.n`.
- Docs: README (`### report`) names the matrix and the module reader.
- Size: expected about +100 package lines (`report.py` +70, `metadata.py` +30) and +150 test lines (about 8 tests); the reviewer flags a large overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] `read_parameter_modules` on a fixture package with three modules returns the parameters each declares, a parameter declared by two modules under both (sorted), and a package without `modules/` gives `{}`; a `module_info.yaml` that is not YAML, or has no `module.name`, raises `MetadataError` naming the file.
- [ ] Run against each shipped package under `models/` it does not raise (a test over the repository, no store).
- [ ] Hand-built sensitivity document: the cell for a statistic and parameter is the column with the largest `total`, and shows that `total`, its `direction`, its `range` with `range_units` and its label; the `range / sigma_obs` ratio is the hand-worked value for a masked column and absent for a statistic outside the fit and for a column whose `sigma_obs` is 0 (all in the matrix fixture); a statistic with no supported column shows dashes.
- [ ] The matrix precedes the per-statistic tables, which are byte-identical to before; a parameter no module declares is placed last under `ungrouped`; parameter order follows the first module then the spec.
- [ ] The report on a campaign-shaped fixture renders with the matrix; with no sensitivity document nothing changes.
- [ ] No identity file is edited (`tests/test_code_versions.py` passes untouched) and a grep of the added text for a campaign label or `docs/dev/` finds none.
- Inputs: the sensitivity document's `statistics[*].columns[*].inputs[*]` with `input`, `total`, `direction`, `range`; an input named `u_<parameter>`; inert and SubSteps inputs are not matrix columns.
- Behaviour that must not change: the per-statistic tables; `sensitivity.json` and `sensitivity.md`; the parameter-ranges reader.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/metadata.py`
  - `bench/mimic-bench/mimic_bench/report.py`
  - `bench/mimic-bench/tests/test_metadata.py`
  - `bench/mimic-bench/tests/test_report.py`
  - `bench/mimic-bench/README.md`
- Functions/classes/components allowed to change: a new `read_parameter_modules` in `metadata`; `report._sensitivity_section` and a new matrix function.
- Tests allowed or expected to change: new tests in `test_metadata.py` (fixture package, repository packages) and `test_report.py` (matrix cells, order, dashes).

### Explicit Non-Goals
- A module field in `parameter_ranges.yaml`, reading the run file's enabled modules, and any change to `sensitivity.py` or its documents.
- Figures (the legible-figure edits belong to Slice 3), and the validation status in the report (Slice 18).
- The campaign store, binary and dossier; the calibration spec files; any `CODE_VERSIONS` bump.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: `claude-sonnet-5-5`, high effort

### Validation Plan
- Tests to add/update: those above.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_metadata.py'` and the same for `test_report.py`; black and isort checks on the changed Python files; `make check-docs`; `make tests-bench` delegated to a subagent with `./mimic` built so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: none; no store is read.

### Rollback Path
- Revert the slice's commit; no stored state changes.
- A report written meanwhile keeps its matrix; reports are derived and never read back.

---

## Slice 24: The support rule as a declared setting

### Intended Change
- After Slice 23; serial with every slice that re-records `code_versions.py` fingerprints. Today the finite-fraction rule is a module constant: `training.MIN_FINITE_FRACTION` (0.95), applied by `_support` only when `training_data` is given no fixed column list. This slice makes it an `emulate` setting that is recorded and, when not the default, part of the training identity.
- `training.py`: a frozen `TrainingOptions` with `min_finite_fraction: float = MIN_FINITE_FRACTION`, validated in (0, 1] and finite and not a boolean (`TrainingError` naming `--min-finite-fraction` otherwise); `non_default()` (the one mapping of the fields that differ from the defaults, used for both the identity and `emulator.json`; empty when every option is default) and a constructor from such a mapping that treats an absent one as the defaults (every stored emulator is such a record). `training_data(..., options=TrainingOptions())` passes `options.min_finite_fraction` to `_support`; `training_identity(...)` adds `"options": options.non_default()` to its document only when that mapping is not empty, so a default fit hashes to exactly the identity it had, and every later non-default option joins this one mapping; `TrainingData` gains `options` (last field, default the defaults).
- `multi_emulator.py`: `emulate_command(..., min_finite_fraction=...)` builds the options, passes them to `training_data`, prints the setting, and `_training_record` records `options` (the `non_default()` mapping) under `training` in `emulator.json` only when an option is not default, so a default fit's `emulator.json`, and so its emulator id (the SHA-256 of its text), is as before; the existing per-column "finite in X of the training rows" line for each unsupported column stays.
- `region.emulator_training` re-reads the training sets with the options recorded in `emulator.training` (the defaults when absent), so an emulator fitted with a non-default setting is accepted by `region`, `rescore` and `benchmark`'s staleness check and one fitted before this slice is read as before. `validation.py` re-reads by a fixed column list and needs no change.
- `cli.py`: `--min-finite-fraction F` on `emulate`, a fitting option that goes only with `--train` (`EMULATE_DEFAULTS` and `emulate_form_error` treat it as `--restarts` is treated). README `### emulate` states it, its default 0.95 and that a non-default value changes the training identity.
- Size: expected about +30 package lines and +80 test lines (about 8 tests); the reviewer flags a large overrun.
- Any edit to one of the fourteen identity files follows the bump rule in `bench/mimic-bench/mimic_bench/code_versions.py`: this slice bumps no version; a behaviour-neutral or absent-when-unused edit re-records that file's fingerprint only. Here `training.py` is the one file.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] The training identity of a default fit is byte-identical: `tests/test_code_versions.py` passes with `CODE_VERSIONS` all 1 and its training golden and `scoring_code_sha256` `e7b4b8583504d17fe59f5ba2d6c21b77516217a5f4d2a98acecf9a11a1c0ff40` unchanged, the only edit in `code_versions.py` being the `training.py` fingerprint.
- [ ] The boundary, with 20 training rows: a column finite in 19 (0.95) is supported and one finite in 18 (0.9) is unsupported as `sparse`; with `min_finite_fraction` 0.9 the second is supported; with 1.0 the first is unsupported.
- [ ] A non-default setting changes `TrainingData.identity` and a default does not (the default's literal is asserted); the options appear in the identity document only when non-default.
- [ ] `emulator.json` of a non-default fit records `training.options` holding `min_finite_fraction`; `_training_record` of a default `TrainingData` has exactly the keys it had before the slice (no `options`), asserted with no emulator id literal; an emulator record without `options` is read and re-read as the defaults.
- [ ] Known-good: an emulator fitted with 0.5 is accepted by `emulator_training` (identity equal). Known-bad: re-reading its training sets with the default options gives another identity.
- [ ] 0, 1.2, NaN, a string and a boolean for the setting each raise `TrainingError` naming `--min-finite-fraction`, so `emulate` exits 1; `--min-finite-fraction` with `--emulator` is the existing form error (exit 1).
- [ ] A grep of the added text for a campaign label or `docs/dev/` finds none.
- Inputs: a fraction is a float in (0, 1]; the support rule compares `finite / rows < fraction` as today.
- Behaviour that must not change: the identity, supported list and fit of every emulator trained with the default setting; the constant-column rule; the fixed-column path.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/training.py`
  - `bench/mimic-bench/mimic_bench/multi_emulator.py`
  - `bench/mimic-bench/mimic_bench/region.py`
  - `bench/mimic-bench/mimic_bench/cli.py`
  - `bench/mimic-bench/mimic_bench/code_versions.py` (fingerprint rows only)
  - `bench/mimic-bench/tests/test_training.py`
  - `bench/mimic-bench/tests/test_multi_emulator.py`
  - `bench/mimic-bench/tests/test_region.py`
  - `bench/mimic-bench/README.md`
- Functions/classes/components allowed to change: `training`: a new `TrainingOptions`, `_support`, `training_data`, `training_identity`, `TrainingData`; `multi_emulator`: `emulate_command`, `_training_record`; `region.emulator_training` (the options of the re-read only); `cli`: `EMULATE_DEFAULTS`, `emulate_form_error`, the `emulate` parser.
- Tests allowed or expected to change: `test_training.py` (support boundary, options, identity), `test_multi_emulator.py` (the record, the option), `test_region.py` (the accepted non-default emulator).

### Explicit Non-Goals
- Floored-count training and the count read-out (Slice 25, which adds its field to `TrainingOptions`); a spec key for the setting.
- Any `CODE_VERSIONS` bump; the campaign store, binary and dossier; the calibration spec files.

### Risk Flags
- Risky surfaces touched: identity (the training identity, in the hashed `training.py`)
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: `claude-sonnet-5-5`, high effort

### Validation Plan
- Tests to add/update: those above.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_training.py'` and the same for `test_multi_emulator.py`, `test_region.py`, `test_code_versions.py` and `test_validation.py`; black and isort checks on the changed Python files; `make check-docs`; `make tests-bench` delegated to a subagent with `./mimic` built so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: none against the campaign store (the training golden in `test_code_versions.py` guards the default identity).

### Rollback Path
- Revert the slice's commit; the fingerprint row reverts with it.
- An emulator fitted with a non-default setting stays in a store; the reverted code re-reads its training with the default and refuses it as stale, so refit it (an emulator fitted with the default is unaffected).

---

## Slice 25: Opt-in floored-count training and the count read-out

### Intended Change
- After Slice 24 (it created `TrainingOptions` and the identity rule); the rule, applied here, is that an option enters the training identity and the record only when non-default, so every stored emulator stays current. Today training never uses the count-floored columns: an empty mass-function bin is NaN in `Y`, and only `run_columns` (scores, checks, confirmations) reads `floored_columns`.
- Floored-count training. `TrainingOptions` gains `floor_empty: bool = False`. With it set, `training._run_outputs` takes a statistic's columns from `statistic_floored_columns_of(spec, statistic, stored, volume)` (the volume from `_recorded_volumes(reduction, ...)`) instead of `statistic_columns_of`, for the statistics whose transform has the `floored_columns` capability; an empty mass-function bin then trains on `log10(1 / (volume x width))` with the variance of one object, `LOG10E^2` (0.18861), and a statistic without the capability, or with no recorded volume, is unchanged (empty stays NaN). The value is an upper bound, not a measurement. `TrainingData` gains `count_floored` (per column, the rows whose value was floored by this option) and `counts` below as trailing fields with defaults, so every existing construction of `TrainingData` stays valid. The identity document's one `options` mapping (the non-default options, Slice 24) gains `"floor_empty": true` only when set, so a default fit's identity does not move and a fit with both non-default options holds `min_finite_fraction` and `floor_empty` together (`floor_empty` adds to the mapping and never replaces `min_finite_fraction`); the data digest changes for a flagged fit by construction.
- Count read-out. `component_contracts.py` gains the optional capability `COUNTS = "counts"` (a constant, a docstring paragraph beside `FLOORED_COLUMNS`, and a Protocol): `counts(definition, reduction, target_columns) -> Sequence[float]`, the count of objects behind each column, NaN where unknown. `statistic_columns.py` implements it for the mass function (the stored `counts`) and the binned median (the stored `count`); the density has none. `TrainingData.counts` holds, per column, the finite fraction before flooring and the minimum and median count over the rows (no rows-by-columns count matrix is kept); `training_data` fills it only on the screening path (`columns=None`) and only when the caller asks (`read_counts=True`, which `emulate` passes and no routine re-read does, so a held-out read and `emulator_training` read no counts), the counts checked as `columns` is. `emulate` prints, for every column finite in fewer than all training rows, its finite fraction before flooring and the minimum and median count over the rows (`no count recorded` for a column whose transform has no `counts`), so a small pilot set shows whether a design will contain the objects.
- `emulate --floor-empty` (a fitting option that goes only with `--train`, as in Slice 24) builds the option; `emulate` then prints each column with a non-zero `count_floored` and the stated rule (empty bins trained as count-floored upper bounds: `log10(1 / (volume x width))`, the variance of one object). `emulator.json` records `training.options` (the non-default options only, absent when none) and the non-zero `count_floored`. `region.emulator_training` already re-reads with the recorded options, so a flagged emulator is accepted by `region`, `rescore` and `benchmark`; validation reads held-out values unfloored and so judges measured values only.
- Docs: README `### emulate` (the option, the stated rule, the read-out) and `bench/mimic-bench/VISION.md`, principle 5's bullet: replace its clause "The cost of a question is not yet known before it is paid" by "Whether a statistic will contain enough objects is known only from a stored pilot set (`emulate` prints each column's finite fraction and counts from the runs stored), not before any run" and keep the bullet's other clauses as earlier slices left them.
- Size: expected about +100 package lines (`training.py` +60, `statistic_columns.py` +15, `component_contracts.py` +10, `multi_emulator.py` +15) and +180 test lines (about 11 tests); the reviewer flags a large overrun.
- Any edit to one of the fourteen identity files follows the bump rule in `bench/mimic-bench/mimic_bench/code_versions.py`: this slice bumps no version; a behaviour-neutral or absent-when-unused edit re-records that file's fingerprint only. Here `training.py`, `statistic_columns.py` and `component_contracts.py` are the files.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] The default path is identity-neutral: `tests/test_code_versions.py` passes with `CODE_VERSIONS` all 1, its training golden and `scoring_code_sha256` `e7b4b8583504d17fe59f5ba2d6c21b77516217a5f4d2a98acecf9a11a1c0ff40` unchanged, and the only edit in `code_versions.py` is the three fingerprints (`training.py`, `statistic_columns.py`, `component_contracts.py`).
- [ ] Known-good: on a fixture mass function with one empty bin (count 0, bin width and volume known), a flagged `training_data` gives `Y` equal to `log10(1 / (volume x width))` and `V` equal to `LOG10E^2` for that bin (hand-worked), `count_floored` 1 for the column, and a changed identity. Known-bad control: the unflagged read of the same runs gives NaN there and the default identity.
- [ ] With the flag, a binned-median column, a density column, a column of a transform without `floored_columns` and a statistic with no recorded volume are all identical to the unflagged values.
- [ ] A flagged emulator records `training.options` `floor_empty` true and the non-zero `count_floored` in `emulator.json`; a fit with both `floor_empty` and a non-default `min_finite_fraction` records and hashes both keys in the one `options` mapping, and a fit with neither has no `options` key (Slice 24's `_training_record` test of a default `TrainingData`, reused unchanged); the flagged emulator is accepted by `emulator_training` (identity equal), and re-reading its sets without the option gives another identity.
- [ ] `emulate` prints the stated rule and each floored column only with the flag, and `--floor-empty` with `--emulator` is the existing form error (exit 1).
- [ ] Hand-worked read-out on four rows: a column with counts (0, 3, 5, 8) prints finite fraction 0.75 (empty in one row), minimum 0 and median 4 beside it; a column whose transform has no `counts` prints the fraction and `no count recorded`; a column finite in every row is not printed.
- [ ] `TrainingData.counts` is filled only on the screening path when `read_counts` is true: a held-out `training_data(..., columns=[...])` read and a default-argument read leave it at its default.
- [ ] An extension transform without `counts` and a transform whose `counts` returns the wrong length (an `ExtensionError` naming the transform) behave as the contract says.
- [ ] VISION is edited as stated, and a grep of the added text for a campaign label or `docs/dev/` finds none.
- Inputs: a count is a non-negative float or NaN; a volume is the one the reduction document records for the statistic.
- Behaviour that must not change: columns, values and identity of every unflagged fit; the scores, checks and confirmations (they read `run_columns`); `floored_columns` itself.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/training.py`
  - `bench/mimic-bench/mimic_bench/statistic_columns.py`
  - `bench/mimic-bench/mimic_bench/component_contracts.py`
  - `bench/mimic-bench/mimic_bench/multi_emulator.py`
  - `bench/mimic-bench/mimic_bench/cli.py`
  - `bench/mimic-bench/mimic_bench/code_versions.py` (fingerprint rows only)
  - `bench/mimic-bench/tests/test_training.py`
  - `bench/mimic-bench/tests/test_multi_emulator.py`
  - `bench/mimic-bench/README.md`
  - `bench/mimic-bench/VISION.md`
- Functions/classes/components allowed to change: `training`: `TrainingOptions`, `TrainingData`, `_run_outputs`, `training_data`, `training_identity`; `statistic_columns`: `MassFunctionColumns` and `BinnedMedianColumns` (a `counts` method each); `component_contracts`: the `COUNTS` constant and Protocol; `multi_emulator`: `emulate_command`, `_training_record`; `cli`: the `emulate` parser, `EMULATE_DEFAULTS`.
- Tests allowed or expected to change: `test_training.py` (flagged and unflagged reads, the counts, the golden path), `test_multi_emulator.py` (record, printed lines); the new tests use the suite's existing store fixtures.

### Explicit Non-Goals
- Floored training by default, which would bump the training version and make every stored emulator stale; a new statistic kind; a count for the density; a separate counts command; masking a column by a declared expected count.
- Validating on floored held-out values, and any change to `run_columns`, scores, checks or confirmations.
- Any `CODE_VERSIONS` bump; the campaign store, binary and dossier; the calibration spec files.

### Risk Flags
- Risky surfaces touched: identity (the training identity; three hashed files) and the emulator record
- Approval needed before implementation: no
- Difficulty: hard
- Recommended Developer: `claude-opus-5-5`, high effort

### Validation Plan
- Tests to add/update: those above.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_training.py'` and the same for `test_multi_emulator.py`, `test_code_versions.py`, `test_region.py`, `test_validation.py` and `test_benchmark.py`; black and isort checks on the changed Python files; `make check-docs`; `make tests-bench` delegated to a subagent with `./mimic` built so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: none against the campaign store (the training golden in `test_code_versions.py` guards the default identity); `emulate` is not run against the campaign store (it saves an emulator).

### Rollback Path
- Revert the slice's commit; the three fingerprint rows revert with it.
- An emulator saved with `floor_empty` stays in a store; the reverted code re-reads its training without the option and refuses it as stale, so refit it.

---

## Slice 26: A model run as a target

### Intended Change
- A planted control (Slices 31 to 33) needs a target whose values are a stored run's own, and no built-in target kind gives it. Add the target kind `model_run` and the error model `column_sigmas`, both absent-when-unused: no existing spec, fit, identity or record changes. The error model is named `column_sigmas`, not `per_column`, because a campaign extension registers an error model named `per_column` and the registry refuses a duplicate name, so the planted-truth artifacts would stop loading. Runs after Slice 13 (the call site below is in `scoring.py`).
- `bench/mimic-bench/mimic_bench/target_kinds.py`: class `ModelRun`, appended to `TARGET_KINDS`. Block `{kind: model_run, run: <64 lowercase hex run key>, store: <absolute directory, optional: the spec's own store when absent>}`. `parse` refuses, naming the dotted key, an unknown or missing key, a `run` that is not 64 hex characters and a relative `store`; it reads no store, so a spec still loads without one. The parsed target is a frozen value whose `table_columns`, `files` and `components` are empty. `provides` is empty; `model_coordinate` is the identity (declared edges are model coordinates, as `Analytic`'s). The class has `needs_spec = True`. `observed(target, target_columns, error_model, *, spec)` reads the statistic (`target_columns[0].statistic`) of the run through `training.run_columns(spec, store, key, [statistic])`: each column's value is its `y` (the output-space training value, not the count-floored one), its sigma is `error_model.sigma({}, target_columns)`, and the provenance is `{target_kind, run, reducer_set_identity, error_model}`, never the store path, so a fit's identity does not depend on where the store sits. A `TrainingError` from `run_columns` (run not stored, latest attempt not verified, no reduction under the spec's reducer-set identity) is re-raised as `ObservedError` naming the run, which the loader turns into a `FitDefinitionError` (a target run whose latest attempt failed only by a reduction is accepted, as `StoreCommand.process` accepts it; the record is read at fit load without the store lock, which is accepted because records are written once, by temporary file and rename); a NaN `y` gives a NaN value with a note, which the loader already refuses for a masked column. Import `run_columns` inside the method if a module-level import makes a loop.
- `bench/mimic-bench/mimic_bench/component_contracts.py`: a constant `NEEDS_SPEC = "needs_spec"` beside `OBSERVED_ROWS`, and the contract text for the optional capability: a target kind with a true `needs_spec` is called as `observed(target, columns, error_model, spec=spec)`; every other kind is called as before.
- `bench/mimic-bench/mimic_bench/fit_definition.py`: a private `call_observed(spec, statistic, columns, use)` makes the call (adding `spec=spec` only when `getattr(kind, NEEDS_SPEC, False)`) and `_observed_columns` uses it. Observations are read once, at fit load, and frozen: `_observe` also returns the full tuple of `ObservedColumn` that `_observed_columns` computed, `_parse_statistic` keeps it on the `FitStatistic` for every statistic (a new trailing field, default empty, absent from the identity document), and `_all_observed` in `bench/mimic-bench/mimic_bench/scoring.py` (the one change there) is a read of that field, so the unmasked-column information of a score covers a `model_run` target and scoring never re-reads the target run's reduction (a stored run replaced or removed after the fit loaded changes no score).
- `bench/mimic-bench/mimic_bench/error_models.py`: class `ColumnSigmas`, `column_sigmas`, `requires` empty, `scales` as `Assumed`'s. Block `{kind: column_sigmas, sigmas: {<column label>: <non-negative finite number>, ...}, label: <one line>}`, all keys required, `sigmas` a non-empty mapping, each sigma in the statistic's output space (zero is accepted, so a planted fit can copy any valid fit sigma). `sigma` gives each target column its entry and NaN where it has none (the loader then refuses a masked such column, naming it); an entry whose label is no target column of the statistic raises `ObservedError` naming the label and the key `sigmas`. Provenance `{column_sigmas: true, sigmas, label}`.
- Must not change: `Table` and `Analytic` (signatures, results, provenance), a fit that does not use the kind (no store is read for it), and any identity listed below. A `model_run` fit's identity follows the run's values, key, reducer-set identity and the sigmas, by construction.
- Expected about +170 package lines (`ModelRun` about 95, `ColumnSigmas` about 55, call sites and contract text about 20) and +200 test lines; the reviewer flags a large overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped. Any edit to one of the fourteen identity files follows the bump rule in `bench/mimic-bench/mimic_bench/code_versions.py`: this slice bumps no version; a behaviour-neutral or absent-when-unused edit re-records that file's fingerprint only.

### Acceptance Criteria
- [ ] A fit whose statistic has `target: {kind: model_run, run: KEY}` and `error_model: {kind: column_sigmas, ...}` loads against a spec and a store holding that run, and `scoring.score` of that run against it has total `0.0`, every masked column's `residual` `0.0`, and every unmasked column with a known sigma a residual of `0.0` (known-good control: the planted target is the run's own value).
- [ ] The same fit scored against a second stored run whose column values differ by a known amount gives the hand-computed `(y2 - y1)^2 / (sigma^2 + V)` on that column and a total above `0` (known-bad control: the score detects another run).
- [ ] The fit's identity is the same on reload; it changes when the run's reduction values change and when one sigma changes.
- [ ] Each refusal names the dotted key or the run and has the class of the layer that raises it (`CalibrationSpecError` at spec load, `FitDefinitionError` at fit load): an unknown key; a `run` that is not 64 hex; a relative `store`; a run not stored; a run in another store when `store` is absent; a reduction under another reducer-set identity; a run whose latest attempt failed; a masked column whose value is NaN; a `column_sigmas` with no entry for a masked column; one with an entry for a label that is no column; a negative or non-finite sigma (a zero sigma loads).
- [ ] After a `model_run` fit has loaded, scoring a run (with its unmasked-column information) makes no `run_columns` call for the target run (a counting patch), and replacing the target run's reduction file afterwards leaves the score and the unmasked information unchanged.
- [ ] A fit whose extension registers an error model named `per_column` loads beside the built-in `column_sigmas` (no duplicate-name refusal), and a fit using the built-in name `column_sigmas` loads without the extension.
- [ ] A fit that does not use `model_run` loads with the store directory absent, and `run_columns` is not called for it; a registered target kind without `needs_spec` is called without the keyword.
- [ ] Unmoved, asserted by the existing tests and recorded in `validation.md`: the reducer-set identity `3e915d45ec500d596516ea4b0247882f0140e655cda7f4c20ad429c68302171d` and fit identity `75a317c04005518a60a55f61d1b9c15fb5d4f7ce765dfc2e0880bf211ebdc340` of the shipped `sage16` spec and core fit; the `sage26` fit identity `5fac1d356b1276bc40812ad5abd456cb1c690f20385a7ddceaf1dab04e75f66d` and the `sham` fit identity `1661f2159de73dc4bab6bed7535639da70d3f789ba5f752e9fcac0f7ed674bb8` (computed at the head `6cd70cd3`); the scoring-code digest `e7b4b8583504d17fe59f5ba2d6c21b77516217a5f4d2a98acecf9a11a1c0ff40`; `GOLDEN_OUTPUTS` and `CODE_VERSIONS` (all 1) untouched.
- [ ] `tests/test_code_versions.py` passes with the fingerprint rows of exactly the files whose fingerprint changed re-recorded in `code_versions.py` and nothing else there.
- [ ] README *Statistics and targets* describes `model_run` (its keys, that it reads a stored run's training values, that the store path is outside the identity) and *Fit and check definitions* describes `column_sigmas`.
- [ ] A grep of the added code, tests and README text for a campaign label (a D, W, T or E number, "finding N", a node name), for `docs/dev/` and for the campaign's script names finds nothing.
- Inputs: a run key stored by the suite's stored-run helper (`common.write_store_run`) or the stored outputs of `ReportCase`, whichever needs fewer lines; sigmas finite and positive.
- Behaviour that must not change: every existing fit and spec loads to the same identity; `scoring.score`, `consistency` and `check.check` give the same numbers for a fit without `model_run`.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/target_kinds.py`
  - `bench/mimic-bench/mimic_bench/error_models.py`
  - `bench/mimic-bench/mimic_bench/fit_definition.py`
  - `bench/mimic-bench/mimic_bench/component_contracts.py`
  - `bench/mimic-bench/mimic_bench/scoring.py` (`_all_observed` only)
  - `bench/mimic-bench/mimic_bench/code_versions.py` (fingerprint rows only)
  - `bench/mimic-bench/tests/test_target_kinds.py`
  - `bench/mimic-bench/tests/test_error_models.py`
  - `bench/mimic-bench/tests/test_fit_definition.py`
  - `bench/mimic-bench/tests/test_benchmark.py` (the score-against-its-own-run test)
  - `bench/mimic-bench/README.md`
- Functions/classes/components allowed to change: `ModelRun` and `ModelRunTarget` (new), `TARGET_KINDS`; `ColumnSigmas` and its parsed model (new), `ERROR_MODELS`; `NEEDS_SPEC` and the target-kind contract text; `fit_definition.call_observed` (new, private), `_observed_columns`, `_observe`, `_parse_statistic` (keeping the full observed tuple) and `FitStatistic` (the one new trailing field); `scoring._all_observed` (a field read); the fingerprint rows.
- Tests allowed or expected to change: new classes in `test_target_kinds.py`, `test_error_models.py` and `test_fit_definition.py` for the criteria above; one test in `test_benchmark.py`; no existing assertion changes.

### Explicit Non-Goals
- Reading a run from a store the spec does not name by an absolute path; floored columns; a `model_run` target for a held-back check's `observed_rows`; any change to `Table` or `Analytic`.
- Building planted specs and fits (Slice 32), the points (Slice 31) and the score (Slice 33).
- Any `CODE_VERSIONS` bump; the campaign store, binary and dossier; the calibration spec files.

### Risk Flags
- Risky surfaces touched: identity (four hashed fit files)
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: `claude-sonnet-5-5`, high effort

### Validation Plan
- Tests to add/update: the new classes above; the existing identity pins in `test_code_versions.py` pass unchanged.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_target_kinds.py'` and the same for `test_error_models.py`, `test_fit_definition.py`, `test_benchmark.py` and `test_code_versions.py`; `mimic_venv/bin/python3 -m black --check` and `-m isort --check-only` on the changed Python; `make check-docs`; `make tests-bench` delegated to a subagent with `./mimic` built so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: record the four unmoved identities above in `validation.md` from a short script run before and after the edit.

### Rollback Path
- Revert the slice's commit; the fingerprint rows revert with it.
- No stored state is written by the slice; a spec or fit that uses `model_run` or `column_sigmas` fails to load after a revert, and nothing else changes.

## Slice 27: A selection on a statistic

### Intended Change
- A statistic can be reduced over a selected subset of galaxies (centrals only, quiescent only), declared in the spec with no extension file. The binding deliverables are a centrals-only mass function and a quiescent (specific star formation rate below a threshold) mass function; a number density or a fraction of a selection is deferred (a count-density or fraction kind, when a campaign needs one). The selection is applied by the core before the statistic kind sees any array, so no kind changes. It is absent-when-unused: a statistic without `select` has a byte-identical definition entry and reduced result, so the reducer-set identity of every existing spec is unchanged and no stored reduction is orphaned (22,272 stored runs depend on this). Independent of Slices 26 and 28 but sequential with them (all three re-record fingerprints in `code_versions.py`).
- `bench/mimic-bench/mimic_bench/calibration_spec.py`: `select` joins `COMMON_STATISTIC_KEYS`, so a kind never sees it, and is parsed in `_parse_statistic` into `Statistic.selection` (a new trailing field, default None; a tuple of canonical clause mappings). Closed grammar: a non-empty list of clauses, all of which a galaxy must satisfy; each clause is `{property: P, in: [v, ...]}` (non-empty, distinct finite numbers), `{property: P, above: x}`, `{property: P, below: x}` (strict, finite `x`), or `{ratio: [P, Q], above|below: x}` (two distinct names; P over Q after conversion; a galaxy with Q not positive or either value not finite fails the clause). Exactly one of `property` and `ratio`, exactly one of `in`, `above`, `below`; anything else is refused as a `CalibrationSpecError` naming `statistics[i].select[j].<key>`. Canonical form: numbers as floats, `in` values sorted, so a reordered list is the same selection.
- `bench/mimic-bench/mimic_bench/reduction.py`: `_read_snapshots` also reads each selection property at each of the statistic's snapshots. `reduce_run` converts each selection property through `_field` (raw labels `dimensionless` and `none` allowed for selection properties only; a mass label goes to Msun and `Msun/yr` stays, as for any property; any other label is refused as a `ReductionError` naming the property and the label), builds one boolean mask per snapshot (clauses ANDed, a NaN comparison false), and hands the kind every field already filtered, still read-only. The kind is not told, so its `n` and counts refer to the selected galaxies, and the volume stays the simulated box's (a selection filters the galaxy arrays only, so a density is the selected counts over the box volume); a threshold on a ratio of two masses is dimensionless and one on an sSFR is in 1/yr. `reducer_set_definition` adds `"selection": <canonical clauses>` to a statistic's entry only when it has one.
- Correct the `reduction.py` module docstring ("Every galaxy of the snapshot is passed, whatever its type") for the selected case. README *Statistics and targets* gets the grammar and units; *What invalidates what* says that adding or changing a selected statistic changes the spec's reducer-set identity (it covers the whole statistic set), so stored runs under the old identity are not reused: declare selected statistics before design runs are paid for.
- Must not change: a selection-free statistic's definition entry or reduced result by a byte; `statistic_kinds.py`, `reducers.py`, `statistics.py`, `extensions.py`; any identity of a spec that does not use `select`.
- Expected about +110 package lines (spec parse about 55, reduction about 45, definition key and text about 10) and +220 test lines; the reviewer flags a large overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped. Any edit to one of the fourteen identity files follows the bump rule in `bench/mimic-bench/mimic_bench/code_versions.py`: this slice bumps no version; a behaviour-neutral or absent-when-unused edit re-records that file's fingerprint only.

### Acceptance Criteria
- [ ] Recorded before the edit and equal after it, asserted in the existing tests where they pin it and in `validation.md` otherwise: the reducer-set identities `3e915d45ec500d596516ea4b0247882f0140e655cda7f4c20ad429c68302171d` (`specs/sage16-calibration.yaml`), `ea4cac73a1c49a13e357c60b4f699d241d94bf8174ba446e02acb9bde13cca73` (`sage26`) and `c8292a24225309c31e0710af95971895ded4870aa9624e7f2a0d79ab0f8c9334` (`sham`), computed at the head `6cd70cd3`; the sage16 fit identity `75a317c04005518a60a55f61d1b9c15fb5d4f7ce765dfc2e0880bf211ebdc340`.
- [ ] `GOLDEN_OUTPUTS` and `CODE_VERSIONS` (all 1) are untouched, `tests/test_code_versions.py` passes, and the only change in `code_versions.py` is the fingerprint row of `reduction.py`.
- [ ] No entry of `definition["statistics"]` of `reduce_run` on the fixture spec of `test_reduction.py` has a `selection` key.
- [ ] A centrals-only stellar mass function (`select: [{property: Type, in: [0]}]`) reduces to counts hand-counted from `SNAP4` (galaxy types 0, 1, 2, 0, 0, 1), and those counts differ from the unselected statistic's (known-bad control: an ignored selection fails this test).
- [ ] The density of that centrals-only mass function equals the hand-counted selected count over the simulated box's volume, not a volume scaled by the selection.
- [ ] A quiescent mass function (`{ratio: [RateField, MassField], below: x}`) and a binned median over a mass-ratio selection (`{ratio: [XField, YField], above: x}`) reduce to hand-computed values; a row with a non-positive denominator does not pass.
- [ ] A selected statistic's reducer-set identity differs from the unselected one's and from another threshold's, and is equal for `in: [0, 1]` and `in: [1, 0]`.
- [ ] Each refusal names its dotted key as a `CalibrationSpecError`: two comparators, an unknown key, `property` with `ratio`, a ratio of one name, a non-numeric threshold, an empty `select` or `in` list, a repeated `in` value; and a selection property labelled `Mpc/h` is a `ReductionError` naming the property and the label.
- [ ] README *Statistics and targets* and *What invalidates what* say what the criteria above say; a grep of the added text for a campaign label, `docs/dev/` and the campaign's script names finds nothing.
- Inputs: a selection property is a field of the run's output the schema labels `dimensionless`, `none`, a mass label or `Msun/yr`; thresholds finite.
- Behaviour that must not change: the reduced values of every statistic without `select`; the three built-in kinds' `reduce` and `identity`.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/calibration_spec.py`
  - `bench/mimic-bench/mimic_bench/reduction.py`
  - `bench/mimic-bench/mimic_bench/code_versions.py` (fingerprint rows only)
  - `bench/mimic-bench/tests/test_calibration_spec.py`
  - `bench/mimic-bench/tests/test_reduction.py`
  - `bench/mimic-bench/README.md`
- Functions/classes/components allowed to change: `calibration_spec.COMMON_STATISTIC_KEYS`, `Statistic`, `_parse_statistic` and a new selection parser; `reduction._read_snapshots`, `reduce_run`, `reducer_set_definition` and a new mask builder; the `reduction.py` fingerprint row.
- Tests allowed or expected to change: new classes in `test_reduction.py` and `test_calibration_spec.py`; no existing assertion changes.

### Explicit Non-Goals
- A built-in `fraction` or number-density kind (deferred: a quiescent fraction or a number density of a selection needs one; the criteria here are a centrals-only mass function and a quiescent mass function with no extension file); a selection on a target or fit definition; a registered selection-predicate component; any change to a built-in kind.
- Any `CODE_VERSIONS` bump, in particular the reducer-set version; the campaign store, binary and dossier; the calibration spec files.

### Risk Flags
- Risky surfaces touched: identity (reducer set: a mistake orphans every stored run)
- Approval needed before implementation: no
- Independent audit required: yes
- Difficulty: hard
- Recommended Developer: `claude-opus-5-5`, high effort

### Validation Plan
- Tests to add/update: the new tests above and the pinned digest.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_reduction.py'` and the same for `test_calibration_spec.py`, `test_code_versions.py` and `test_store.py` (its `TestRunSetUnchanged` and `GOLDEN_KEYS` must not move); `mimic_venv/bin/python3 -m black --check` and `-m isort --check-only` on the changed Python; `make check-docs`; `make tests-bench` delegated to a subagent with `./mimic` built so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: the three recorded identities before and after in `validation.md`.

### Rollback Path
- Revert the slice's commit; the fingerprint row reverts with it.
- No stored state is written; a spec that declares `select` is refused by the reverted code (unknown key), and every stored reduction of a selection-free spec stays valid.

## Slice 28: One-sided targets

### Intended Change
- A target can be a limit: the model is penalised only on the wrong side of it. Declare it per statistic in the fit or check definition (not the spec), absent-when-unused: a definition without `sense` keeps its identity and every number it gave. Runs after Slices 13, 17, 21 and 26 (same files in sequence: `fit_definition.py` and the benchmark modules).
- `bench/mimic-bench/mimic_bench/fit_definition.py`: an optional statistic key `sense` (`upper` or `lower`) on fit statistics and on check statistics (through `_check_keys`' optional keys), parsed into `FitStatistic.sense` and `CheckStatistic.sense` (trailing fields, default `"two_sided"`); any other value, including `two_sided`, is a `FitDefinitionError` naming `statistics[i].sense`. `upper`: the model must not exceed the target, counted only when it does; `lower` mirrors it; a model exactly at the target is satisfied. `_identity_document` and `_check_identity_document` add `"sense"` to a statistic's entry only when it is not two-sided. One function `sided(difference, senses)` holds the rule: `difference` is model minus target; two-sided is returned unchanged, `upper` gives `max(difference, 0)`, `lower` gives `min(difference, 0)`; a NaN difference stays NaN for every sense (a column with no model value is unevaluable, never violated and never satisfied); `senses` is a string or an array of one per column, and the two-sided result is bit-identical to `difference` (clip with infinite bounds).
- `sided` applies to the difference, so the standardized residual `sided(y - z) / sqrt(sigma_obs^2 + sigma_disc^2 + V)` and the weighted chi-squared `weight x residual^2` both follow. Every place a residual enters calls `sided`, so there is one rule: `bench/mimic-bench/mimic_bench/region.py` (`_evaluate`: `I = |sided(mean - target)| / sqrt(total)`; `UsableColumn.sense`, set by `usable_columns`; `UsableColumns.as_json` adds `sense` to a column only when not two-sided); `bench/mimic-bench/mimic_bench/posterior.py` (`_terms`: the chi-squared term and the ranking `I` use the sided residual, the `ln S` term is unchanged); `bench/mimic-bench/mimic_bench/scoring.py` (`score` including `_unmasked`'s information residuals, and `consistency`; `ScoredColumn.sense`); `bench/mimic-bench/mimic_bench/check.py` (`check`; `CheckedPoint.sense`). `as_json` of those records emits `sense` only when not two-sided. A `ONE_SIDED_NOTE` sentence is appended to the rule text (`SCORE_NOTE` in `Score.as_json`, the `score_rule` of `benchmark_document` in `bench/mimic-bench/mimic_bench/benchmark.py`, `CHECK_NOTE` in `Check.as_json`) only in a document whose fit or check has a sensed statistic. `rescore.py` calls `score` and follows with no edit (confirm it holds no copy of the residual).
- `bench/mimic-bench/mimic_bench/report.py`: after the benchmark's column table and the check's points table, one sentence, written only when a column or point carries `sense`, naming each limit column, its sense and whether it is satisfied (residual 0) or violated.
- `validation.py` stays two-sided and its docstring says so: it measures the emulator at a run's own point, independent of how a target is scored. The polish's least-squares residual vector is `Score.weighted_residuals`, so it follows; its kink at the limit is accepted.
- The interpretation, stated and recorded. A one-sided target is a one-sided residual, not a censored likelihood: on the satisfied side the residual is 0 and the predictive-variance normalisation term (`ln S`) is kept, so the posterior's likelihood is continuous at the limit at fixed variance. The README says so, and `posterior.json`'s `settings` (built in `posterior.posterior_document`) record the senses the likelihood used, read from the fit the likelihood already has (no new argument), only when a statistic is not two-sided.
- Expected about +140 package lines (fit definition about 35, region about 12, posterior about 10, scoring and check about 35, report about 25, README about 25) and +220 test lines.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped. Any edit to one of the fourteen identity files follows the bump rule in `bench/mimic-bench/mimic_bench/code_versions.py`: this slice bumps no version; a behaviour-neutral or absent-when-unused edit re-records that file's fingerprint only.

### Acceptance Criteria
- [ ] For an `upper` column, `scoring.score` gives the standardized `residual` exactly `0.0` when the model value is below the target and at the target, and the two-sided value `(y - z)/sqrt(sigma_obs^2 + sigma_disc^2 + V)` (hand-computed) when above; `lower` mirrors it. The test includes the wrong-side case for each sense (known-bad control: a sign-reversed rule fails it).
- [ ] The weighted chi-squared of the same columns, asserted separately with a non-unit statistic weight, is exactly `0.0` on the satisfied side and `weight x residual^2` (hand-computed) on the wrong side.
- [ ] A column whose model value is NaN is unevaluable for `upper`, `lower` and two-sided alike: `sided` gives NaN, never 0.
- [ ] `consistency`'s `I`, `region.implausibility`'s `I` and `posterior.log_likelihood` follow the same rule on the fixture: `I` is `0` on the right side and the two-sided value on the wrong side; the likelihood's chi-squared term is `0` on the right side with `ln S` kept (hand value); `check.check` applies it to a sensed check statistic's points.
- [ ] Two-sided columns are bit-identical: every existing test passes unchanged, and `Score.as_json` of a two-sided fit on an existing fixture has the SHA-256 recorded before the edit (a literal pinned in the test); the `benchmark_document` and `posterior.json` of a two-sided fit carry no `sense` key and keep their `score_rule` text unchanged.
- [ ] Unmoved, asserted by the existing tests and recorded in `validation.md`: fit identity `75a317c04005518a60a55f61d1b9c15fb5d4f7ce765dfc2e0880bf211ebdc340` (shipped `sage16` core fit), `sage26` `5fac1d356b1276bc40812ad5abd456cb1c690f20385a7ddceaf1dab04e75f66d`, `sham` `1661f2159de73dc4bab6bed7535639da70d3f789ba5f752e9fcac0f7ed674bb8`; the scoring-code digest `e7b4b8583504d17fe59f5ba2d6c21b77516217a5f4d2a98acecf9a11a1c0ff40`; `GOLDEN_OUTPUTS` and `CODE_VERSIONS` untouched.
- [ ] A fit with `sense: upper` has an identity different from the same fit without it, and from the same fit with `sense: lower`; an invalid `sense` is a `FitDefinitionError` naming `statistics[0].sense`, in a fit and in a check definition.
- [ ] On the fixture, `region.implausibility` of a fit with one `upper` statistic is not above the two-sided fit's `I` anywhere and is strictly below where the emulator mean is under the target; the `region.json` columns and a `benchmark.json` of a sensed fit carry `sense` on those columns only, and a two-sided fit's carry none.
- [ ] `tests/test_code_versions.py` passes with only the `fit_definition.py` fingerprint row re-recorded.
- [ ] The report of a fixture with a sensed statistic holds the limit sentence naming the column, its sense and its status; a two-sided fixture's report is unchanged (the existing report tests pass).
- [ ] `posterior.json` of a sensed fit records, under `settings`, the senses the likelihood used; the posterior's chi-squared term is `0` on the satisfied side with `ln S` kept, so at fixed variance the log-likelihood is continuous at the limit (a value at the limit and just beyond it is hand-checked).
- [ ] README *Fit and check definitions* describes `sense` and states that it is a one-sided residual with the normalisation term kept (continuous at the limit at fixed variance, not a censored likelihood); a grep of the added text for a campaign label, `docs/dev/` and the campaign's script names finds nothing.
- Inputs: `sense` on a statistic whose target gives a finite value (a table target is fine); `sigma_disc` keeps its meaning.
- Behaviour that must not change: the arithmetic of every two-sided column; `validation.py`'s measures; the emulator and its fitting.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/fit_definition.py`
  - `bench/mimic-bench/mimic_bench/region.py`
  - `bench/mimic-bench/mimic_bench/posterior.py`
  - `bench/mimic-bench/mimic_bench/scoring.py`
  - `bench/mimic-bench/mimic_bench/check.py`
  - `bench/mimic-bench/mimic_bench/benchmark.py` (`benchmark_document`'s rule text only)
  - `bench/mimic-bench/mimic_bench/report.py`
  - `bench/mimic-bench/mimic_bench/validation.py` (docstring only)
  - `bench/mimic-bench/mimic_bench/code_versions.py` (fingerprint rows only)
  - `bench/mimic-bench/tests/test_fit_definition.py`
  - `bench/mimic-bench/tests/test_region.py`
  - `bench/mimic-bench/tests/test_posterior.py`
  - `bench/mimic-bench/tests/test_benchmark.py`
  - `bench/mimic-bench/tests/test_report.py`
  - `bench/mimic-bench/README.md`
- Functions/classes/components allowed to change: `fit_definition.sided` (new), `FitStatistic`, `CheckStatistic`, `_parse_statistic`, `_parse_check_statistic`, the two identity-document builders; `region._evaluate`, `UsableColumn`, `usable_columns`, `UsableColumns.as_json`; `posterior._terms` and `posterior.posterior_document` (the recorded `sense` only); `scoring.score`, `_unmasked`, `consistency`, `ScoredColumn`, `Score.as_json`; `check.check`, `CheckedPoint`, `Check.as_json`; the report's two table sections; the fingerprint row.
- Tests allowed or expected to change: new tests in the five test files for the criteria above (the `test_report.py` one only if the report fixture can carry a sensed statistic cheaply); no existing assertion changes.

### Explicit Non-Goals
- A per-column sense, a two-sided window, a sense on the spec or a target, a limit on the model side; any change to `sigma_disc`, the emulator, its validation or the spec files.
- Any `CODE_VERSIONS` bump; the campaign store, binary and dossier; the calibration spec files.

### Risk Flags
- Risky surfaces touched: identity (fit); numerics in region, posterior and score
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: `claude-opus-5-5`, medium effort

### Validation Plan
- Tests to add/update: the new tests above and the pinned digest.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_fit_definition.py'` and the same for `test_region.py`, `test_posterior.py`, `test_benchmark.py`, `test_report.py`, `test_rescore.py` and `test_code_versions.py`; `mimic_venv/bin/python3 -m black --check` and `-m isort --check-only` on the changed Python; `make check-docs`; `make tests-bench` delegated to a subagent with `./mimic` built so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: the unmoved identities above and the digest before and after, in `validation.md`.

### Rollback Path
- Revert the slice's commit; the fingerprint row reverts with it.
- No stored state is written; a stored `benchmark.json` or `region.json` of a sensed fit stays readable (its extra `sense` keys are ignored by the reverted readers).

## Slice 29: compare

### Intended Change
- A new read-only command `compare` sets two calibrations' stored outputs side by side (two regions, their posteriors, benchmarks, held-back checks and confirmations) and reports the differences with noise references, never a verdict. It lands in the new module `bench/mimic-bench/mimic_bench/compare.py` and a `compare` stage in `bench/mimic-bench/mimic_bench/cli.py` (a new error class `CompareError(ValueError)` in `REFUSED_INPUT_ERRORS`). Runs after Slices 9, 10, 13, 17 and 18. It reuses `report.load_inputs` once per side (A with `--spec`/`--fit`, B with `--b-spec`/`--b-fit`, each defaulting to A's), so each side's artifacts are checked against its own spec by the readers Slices 9 and 10 left, and no new reader is written; it must not call `region.check_comparable` or `region.region_change` (they are for waves of one fit).
- Command: `compare --spec S --fit F --a-region DIR --b-region DIR [--b-spec S2 --b-fit F2] [--a-benchmark FILE --b-benchmark FILE] [--a-check FILE --b-check FILE] [--a-confirm FILE --b-confirm FILE] --out DIR`; one pair per invocation; `--out` must not exist and must lie outside both stores (`report.check_out` for each store). It writes `compare.json` (`format_version` 1; every number carries the file it came from and that file's SHA-256) and `compare.md` (a headline table, then one compact table per section; no number the JSON lacks). Exit 0 when written (a refusal is exit 1, anything else 2). It writes nothing to either store and takes each store's lock while it reads (as `report` does), so a store with a command running refuses it.
- Comparable, else `CompareError` naming both files and nothing written: equal fit-definition identity; equal searched `name`, `scale` and declared range, compared between the two loaded specs' searched parameters (never from `region.json` `ranges[]`, which an empty region leaves null); equal `sampled` names and inert name in the posteriors; equal `score_rule` in the benchmarks; check and confirmation each linked to their benchmark as `load_inputs` requires. Reported, never refused: spec SHA-256, reducer-set identity, emulator, `settings` (n, seed, substeps, inert), conditioned inputs, benchmark settings, `stored_thinning`. No model, statistic or numerics key is named in the module.
- Regions: volume fraction, counts and the 95% interval of each, labelled "sampling only, this emulator"; difference, ratio, interval overlap (a volume ratio that is undefined, as 0/0 for two empty regions, the Jaccard index when both sets are empty and every aggregate over an empty grid are null, a self-comparison of an empty region included); "like for like" only when both are on one emulator, else "not like for like". Projected-shape TV over each pair of searched parameters from `region.npz` `grid_inside`: `TV = 0.5 * sum |a/sum(a) - b/sum(b)|`; the noise reference per pair is the pooled-multinomial null (pooled cell probabilities `(a+b)/sum(a+b)`, a fresh `numpy.random.default_rng(TV_NULL_SEED)` per pair, `TV_NULL_DRAWS` = 1000 draws of `multinomial(sum a)` and `multinomial(sum b)`, the null median and 95th percentile; `TV_NULL_SEED` = 20261203); report median and maximum TV over pairs and the number above the 95th percentile. Paired volume: when both records have equal `n`, `seed` and number of searched parameters (identical Sobol points), the Jaccard index and the exact conditional 95% interval of the volume difference from the two `non_implausible` arrays (with `b`, `c` the points non-implausible only in A, only in B and `m = b + c`: the Clopper-Pearson interval of `b/m` mapped by `(2p - 1) m / n`; null with the reason when `m = 0`); else "unpaired" and why.
- Posteriors, per sampled coordinate: the three intervals from the record (widths, overlap), the median shift in A's 68% unit-interval widths, `W1 = mean |q_A(p) - q_B(p)|` over `p = (k + 0.5)/2000` of the pooled unit-coordinate draws, and each side's split-half `W1` (first against second half of the retained steps) as the noise reference. Intervals and widths come from the record; medians, W1 and split halves from the stored draws; `stored_thinning` is stated for each side, and the check that the draws reproduce the recorded intervals runs only when it is 1 or absent (informational otherwise). The additive loader change that supplies `grid_inside` and the `non_implausible` array lands where Slice 9 put the reading of those arrays (`report.py`'s loader or `region.read_region_directory`); the full stored chain with the inert column (steps, walkers, sampled coordinates then inert) is an additive field of the shared `PosteriorRecord` that `posterior.read_posterior` returns, which Slice 30 reuses.
- Benchmarks, checks and confirmations when both sides give them: best score each and the difference, the best-point distance in unit coordinates (over all searched parameters and over those constrained in both), per parameter the unit shift, the shift in A's and B's 68% widths, the physical ratio, whether each best lies inside the other's 90% interval, the face flag the record holds (`on_face` where Slice 20 wrote it, "not recorded" otherwise), the agreement block each side recorded; per statistic the recorded check chi-squared per point and points beyond the sigma limit, and the confirmation's largest `|difference|` in sigma with its column. Fields later slices add are read when present and shown "not recorded" when absent; none is required.
- Validation status: each side's `validation` block of its `region.json` and `benchmark.json`, as Slice 18 records it (the status and the record names), or "not recorded" for an artifact written before it (every stored campaign artifact).
- README: `### compare` under *Commands* (usage block, description, exit list, "give the regions to be compared the same `--seed` so their volumes can be paired"), *Contents* untouched, a *Module map* row for `compare.py`; `bench/mimic-bench/VISION.md`: remove the clause naming comparison of calibrations from principle 7's *What the bench does not yet deliver* bullet (delete the bullet if nothing remains). `CHANGELOG.md` (its *Unreleased* list of commands and their count), `docs/USER-GUIDE.md` (the stage list) and `AGENTS.md` (the architecture tree's one line listing the bench's commands) gain the command; `tests/test_cli.py`'s exact command list gains it.
- Expected about +450 package lines (`compare.py` about 400, `cli.py` about 40, loader about 10) and +350 test lines; the reviewer flags a large overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] Self-comparison (the fixture's stored outputs of `ReportCase` against themselves): every difference, shift, W1, TV and distance is exactly `0.0`, every ratio and overlap exactly `1`, and zero pairs are above the null.
- [ ] Self-comparison of an empty region (the fixture's empty region, `ranges` null): the comparison succeeds, the volume ratio, the Jaccard index and the empty-grid aggregates are null, and no ratio of one is reported.
- [ ] Controls that pass, on the pure functions with synthetic arrays: draws shifted by `+0.05` give `W1` of `0.05` within 1e-9 and about `0` for an unshifted coordinate; a table compared with itself shifted by one cell has TV above the null's 95th percentile; a hand-worked paired interval on a 6-point example equals its hand value; two regions with equal `n`, `seed` and dimension report Jaccard and the paired interval, and with different seeds report "unpaired" and the reason.
- [ ] Controls that must fail (each exit 1, `compare.json` and `compare.md` not written): a different fit-definition identity (the fixture's `other-fit.yaml`); a changed searched range; an existing `--out`; an `--out` inside a store; a benchmark of another region.
- [ ] A thinned posterior (`stored_thinning` 2) is read: intervals from the record, medians and W1 from the draws, the output names `stored_thinning` for that side and marks the interval check informational.
- [ ] A two-spec run (a second spec file differing only in a held value, so another spec SHA-256) loads and compares; a spec of another fit identity is refused.
- [ ] Every number in `compare.json` has a source file and SHA-256, and `compare.md` contains no number absent from `compare.json` (a test over the fixture output).
- [ ] Reproduced from the stored campaign artifacts, to 1e-9 relative, by a check that is read-only on the campaign store (it copies the listed directories into a scratch directory laid out as a store, `regions/`, `benchmarks/`, `checks/`, and runs `--store <scratch> compare` through the override of Slice 8, so the lock file and `--out` land in the scratch directory; recorded in `validation.md`; if the volume is not mounted, `validation.md` says so), under `/Volumes/Scratch/calibration-campaign/workspace/store/sage16-millennium-0-7/` with `--spec bench/mimic-bench/specs/sage16-calibration.yaml --fit bench/mimic-bench/specs/sage16-fit-core.yaml`. Final regions A `regions/75a317c04005518a60a55f61d1b9c15fb5d4f7ce765dfc2e0880bf211ebdc340-8b1333613eb0fc488e27a59f6a2dfea9c28f561b1fa838cb6e80d8e5fbb7edc3-ss10-a88babcc48ce` and B `regions/75a317c04005518a60a55f61d1b9c15fb5d4f7ce765dfc2e0880bf211ebdc340-cf4059756003b97d647fe1d6f4505ced43ab20f9da8f0f7417b138fe2dc894fe-ss50-a2fe97ab49f7`: volume fractions `0.01248931884765625` and `0.008636474609375`, ratio `0.6915088576664631`, counts 1637 and 1132 of 131072, intervals `[0.01189508777005401, 0.013105260583617778]` and `[0.008142623021725118, 0.009152244731295504]` not overlapping; TV median `0.295795009832258`, maximum `0.34770091372004724`; for the first sampled coordinate (the first searched parameter) `W1` `0.04600898348809778`, split-half `W1` `0.005328582547884845` (A) and `0.007746224610416667` (B), median shift in A's 68% widths `0.11097231835488153`; `stored_thinning` absent on both; the draws reproduce every recorded interval of A exactly (difference 0).
- [ ] Same check, benchmarks `benchmarks/75a317c04005518a60a55f61d1b9c15fb5d4f7ce765dfc2e0880bf211ebdc340-68b6eb36b9f8/benchmark.json` (A, best key `216a97b7f2db8908e774e0524b200ce4060d99f4bef1869ba92110c834867520`) and `benchmarks/75a317c04005518a60a55f61d1b9c15fb5d4f7ce765dfc2e0880bf211ebdc340-46fa78506dcc/benchmark.json` (B), checks `checks/6ca6bcb30f222309bdd5a0c3dc4c91d23ff4cd7eebe1527666fde52c41e749cf-216a97b7f2db8908e774e0524b200ce4060d99f4bef1869ba92110c834867520/check.json` (A) and `checks/6ca6bcb30f222309bdd5a0c3dc4c91d23ff4cd7eebe1527666fde52c41e749cf-e811b8233a1a5560fe26c6f53b3f6e2d59855fb17a179c8fa27c66090143d874/check.json` (B), and confirmations `confirm-4378c400c74d.json` (A) and `confirm-8f36c7ce16e4.json` (B) beside them: best scores `13.763512157169728` and `12.89069291183392`, difference `-0.8728192453358083`; best-point distance `1.0699155222927121` over all searched parameters and `0.633716088365727` over the ten constrained in both; the held-back statistic `smf_z1p25`'s check chi-squared per point `89.74528069886658` (A) and `105.48895680476458` (B); the statistic `sfrd`'s confirmation largest `|difference|` `3.904979199467516` (A) and `4.432258824636334` (B); each side's validation status reads "not recorded".
- [ ] The `VISION.md` clause is removed; `README.md` has `### compare`, its option list equals the parser's (the README/parser test of Slice 6 where it exists, else by hand in `validation.md`) and `tests/test_cli.py`'s exact command list gains `compare` in the parser's registration order; a grep of the added text for a campaign label, `docs/dev/` and the campaign's script names finds nothing; no hashed file is edited and `tests/test_code_versions.py` passes unchanged.
- Inputs: `grid_inside` non-negative integer counts, chains finite in [0, 1]; a pair whose counts sum to zero on either side is "not judged" and excluded from the median and the count.
- Behaviour that must not change: `report`'s output; the stored artifacts (read, never written); every existing command's exit statuses.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/compare.py` (new file)
  - `bench/mimic-bench/mimic_bench/cli.py`
  - `bench/mimic-bench/mimic_bench/report.py` (the additive loader change only)
  - `bench/mimic-bench/mimic_bench/posterior.py` (an additive field of `PosteriorRecord` only: the full chain with the inert column)
  - `bench/mimic-bench/tests/test_compare.py` (new file)
  - `bench/mimic-bench/tests/test_cli.py` (the exact command list)
  - `bench/mimic-bench/README.md`
  - `CHANGELOG.md`
  - `docs/USER-GUIDE.md`
  - `AGENTS.md` (the architecture tree's one line listing the bench's commands)
  - `bench/mimic-bench/VISION.md`
- Functions/classes/components allowed to change: `compare` module (all new); `cli.build_parser`, a `_run_compare` handler, `REFUSED_INPUT_ERRORS`; the additive loader change in `report.py` (or the readers Slice 9 created, if the arrays are read there) and the additive `PosteriorRecord` field.
- Tests allowed or expected to change: `test_compare.py` (a subclass of `test_report.ReportCase`, table-driven, reusing its stored-output fixture); the exact command list in `test_cli.py`; any existing test that asserts the exact keys of `Inputs` only if the loader change requires it.

### Explicit Non-Goals
- A threshold or verdict; the campaign's capture layout and manifest checks; re-evaluating an emulator; a comparison of benchmarks without regions; starting any run; a store override of its own (Slice 8's is used).
- The other new commands, any hashed file, any `CODE_VERSIONS` bump; the campaign store, binary and dossier; the calibration spec files.

### Risk Flags
- Risky surfaces touched: public CLI (new command); numerics
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: `claude-sonnet-5-5`, high effort

### Validation Plan
- Tests to add/update: `test_compare.py` and the exact command list in `test_cli.py`.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_compare.py'` and the same for `test_report.py`, `test_cli.py` and `test_code_versions.py`; `mimic_venv/bin/python3 -m black --check` and `-m isort --check-only` on the changed Python; `make check-docs`; `make tests-bench` delegated to a subagent with `./mimic` built so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: the two stored-artifact reproductions above, read-only on the campaign store, with the literal values and the scratch paths recorded in `validation.md`.

### Rollback Path
- Revert the slice's commit; `compare.json` and `compare.md` written outside any store are not read by anything.
- No stored state changes; nothing in a store is written by `compare`.

## Slice 30: predict

### Intended Change
- A new command `predict` gives the band an emulator predicts for any statistic over a region's posterior, and, with `--confirm K`, tests that band against K real runs at seeded random posterior draws, stating the nominal and the observed rates and judging nothing. It lands in the new module `bench/mimic-bench/mimic_bench/predict.py` and a `predict` stage in `bench/mimic-bench/mimic_bench/cli.py` (a new error class `PredictError(ValueError)` in `REFUSED_INPUT_ERRORS`). Runs after Slices 9, 12, 17, 18 and 22.
- Command: `predict --spec S --fit F --region DIR [--statistic NAME ...] [--draws 4000] [--seed 0] [--confirm K] [--workers 1] [--timeout-s S]`. Reading goes through the readers Slice 9 left (`region.read_region_directory`, `posterior.read_posterior`) for the region and its posterior (the fit identity must equal the region's); the emulator is the region's own (`region.json` `emulator`), loaded and checked current with `region.emulator_training`, refused as `region` refuses a stale one. The emulator's free inputs must be exactly `u_<name>` for each sampled coordinate in the posterior's order, the rest being the posterior's `conditioned` inputs (refused naming both otherwise). Statistics default to every spec statistic with a supported column; the emulator's unsupported columns are listed with its own reason and never predicted.
- Band, no run: `numpy.random.default_rng(seed)` chooses `--draws` distinct rows of the stored chain (refused when `--draws` exceeds the stored rows); `MultiEmulator.predict` evaluates them. Per column and at the posterior's levels (0.68, 0.9, 0.9974): the parameter band (quantiles of the emulator mean over the draws) and the predictive band (quantiles of the equal-weight mixture of `N(mu_i, var_emu_i + nugget)`, found by bisection on the mixture CDF with `scipy.special.ndtr`; the mixture's PIT of a value is the mean of `ndtr((y - mu_i)/sd_i)`). The inert coordinate enters with each draw's own value. A cost line (draws, columns, and the K runs `--confirm` will request) is printed before any evaluation.
- Confirm: the first K of the chosen draws become the proposed set `pr-<h>` (the spec's searched unit coordinates and the drawn SubSteps coordinate for the conditioned value, built as `confirm` builds its row; the dimension and the conditioning come from the spec), stored and run through the store's single run path that `confirm` calls after Slice 12 (stored runs are reused, so a second call runs nothing). The confirmation binds its planned keys and run-time inputs before dispatch, as `confirm` does: it plans the K rows' keys, takes `run_time_inputs(spec)`, and passes both to `run_round` as `expected_planned_with` and `expected_run_inputs`, so a rebuilt executable or a changed input stops before any run; a failed run stops as `confirm` stops (exit 2). Three numbers are reported and tested separately: the rows requested (K), the unique run keys among them (two draws can plan one key), and the runs started (stored keys are reused, so this can be 0), which is printed and never written to `predict-<h>.json`, so a second call writes the same bytes. The count is an additive field of Slice 12's round result (`RoundRun`: the keys whose run was started and succeeded, the count the `run N` line prints), so `predict` reads it without scraping output. Each run's columns come from `training.run_columns`. Per column: the value's PIT in the predictive mixture and whether it lies inside the central 90%; per statistic: the fraction inside against the nominal 0.90 with the run-clustered ratio interval, imported as Slice 17's public `validation.clustered_ratio_interval` (pairs of one run are correlated, and rows that share a run key are one cluster), and the `|z| < 2` fraction with `z = (y - mu_i)/sqrt(var_emu_i + nugget + V_run)` (`validation.compute_measures`' definition) against its nominal 0.9545. A column with no run value is listed, never judged. `--confirm` above `--draws` is refused.
- Output: `<store>/regions/<region dir>/predict-<h>.json` (`format_version` 1; `h` hashes the statistics, draws, seed, K, the region and posterior SHA-256 and the emulator id), written once under the store lock: an existing file with equal bytes is left and reported unchanged, one with other bytes is refused; and a per-statistic summary printed. It records `stored_thinning` (1 or absent for an unthinned chain) and the region's `validation` block as Slice 18 records it ("not recorded" for an artifact written before it), and never refuses on it.
- README: `### predict` under *Commands* and a *Module map* row for `predict.py`; `bench/mimic-bench/VISION.md`: remove the clause naming prediction over a region from principle 7's bullet (delete the bullet if nothing remains). `CHANGELOG.md` (its *Unreleased* list of commands and their count), `docs/USER-GUIDE.md` (the stage list) and `AGENTS.md` (the architecture tree's one line listing the bench's commands) gain the command; `tests/test_cli.py`'s exact command list gains it.
- Expected about +260 package lines (`predict.py` about 230, `cli.py` about 30) and +300 test lines; the reviewer flags a large overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] On a two-draw chain with a one-column emulator stub, the parameter band and the predictive band at each level equal the hand-computed values (the predictive quantile of two equal normals equals the normal quantile; of two shifted normals, the mixture's root, to 1e-9).
- [ ] One fixture, on the suite's fake Mimic: a confirmation whose K draws include two that plan one run key reports K rows requested, one fewer unique run keys and the runs started (one per unique key on the first call) as three separate numbers, and the coverage interval treats the two rows as one cluster (a hand-worked case); a second call reports 0 runs started with the same rows and keys and writes the same `predict-<h>.json` bytes.
- [ ] With no `--confirm`, no run starts and no set is stored (the store's `designs/` and `runs/` are unchanged); with `--confirm K` one proposed set `pr-<h>` of K rows is stored.
- [ ] Known-good and known-bad control for the reported rate, on the pure functions with values drawn (seeded) from the predictive mixture itself, over at least 60 (run, column) pairs in at least 20 runs: the honest band's clustered interval about its observed 90% rate contains 0.90, and the same values judged against a band whose every `var_emu + nugget` is divided by 16 give an observed rate far below 0.90 whose interval excludes it (the control that the confirmation detects a bad band).
- [ ] An executable rebuilt or a run-time input changed after the confirmation's keys were planned stops the confirmation before any run (the `run_round` guards), and no run is started.
- [ ] An unsupported column is listed with the emulator's reason and never predicted; a stale emulator, a region of another fit, a `--confirm` above `--draws` and `--draws` above the stored rows are each refused with exit 1 naming the input at fault; a file `predict-<h>.json` with other bytes is refused and one with equal bytes is reported unchanged.
- [ ] The output carries `stored_thinning` and the region's `validation` block (or "not recorded"); a posterior written with `stored_thinning` 2 is read and the draws used are the stored ones.
- [ ] The first run of `predict` is deterministic: two invocations with one seed on a fixture give the same bytes.
- [ ] Read-only on the campaign store, recorded in `validation.md` (if the volume is not mounted, `validation.md` says so): on the stored final region A `regions/75a317c04005518a60a55f61d1b9c15fb5d4f7ce765dfc2e0880bf211ebdc340-8b1333613eb0fc488e27a59f6a2dfea9c28f561b1fa838cb6e80d8e5fbb7edc3-ss10-a88babcc48ce` with its emulator `8b1333613eb0fc488e27a59f6a2dfea9c28f561b1fa838cb6e80d8e5fbb7edc3`, `predict --draws 4000 --seed 0` run in a scratch store (symbolic links to the campaign store's `emulators/`, `runs/` and `designs/`, and a copy of that one region directory, so the lock file and `predict-<h>.json` land in the scratch directory) with `--spec bench/mimic-bench/specs/sage16-calibration.yaml --fit bench/mimic-bench/specs/sage16-fit-core.yaml` and the store override of Slice 8 writes the file with no run, reports `stored_thinning` absent (the stored chain is 26,000 steps of 56 walkers, unthinned), lists the emulator's unsupported columns with its reasons, and produces a band for each held-back statistic; a second call gives the same bytes. If `region.emulator_training` refuses the stored emulator as stale, `validation.md` records the refusal text instead.
- [ ] README has `### predict` with an option list equal to the parser's (the README/parser test of Slice 6 where it exists, else by hand in `validation.md`); the `VISION.md` clause is removed; `tests/test_cli.py`'s exact command list gains `predict`; a grep of the added text for a campaign label, `docs/dev/` and the campaign's script names finds nothing; no hashed file is edited and `tests/test_code_versions.py` passes unchanged.
- Inputs: draws are rows of a finite unit-cube chain; `var_emu + nugget` positive; K and `--draws` positive integers.
- Behaviour that must not change: the region and posterior files, the emulator, any stored run; the shared readers' refusals.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/predict.py` (new file)
  - `bench/mimic-bench/mimic_bench/store.py` (the additive started-count field of `RoundRun` only)
  - `bench/mimic-bench/mimic_bench/cli.py`
  - `bench/mimic-bench/tests/test_predict.py` (new file)
  - `bench/mimic-bench/tests/test_cli.py` (the exact command list)
  - `bench/mimic-bench/README.md`
  - `CHANGELOG.md`
  - `docs/USER-GUIDE.md`
  - `AGENTS.md` (the architecture tree's one line listing the bench's commands)
  - `bench/mimic-bench/VISION.md`
- Functions/classes/components allowed to change: `predict` module (all new); `store.RoundRun` and where `run_round` fills it (the one additive field); `cli.build_parser`, a `_run_predict` handler, `REFUSED_INPUT_ERRORS`.
- Tests allowed or expected to change: `test_predict.py` (reusing `ReportCase`'s fixture, which has an emulator and a posterior, and the suite's fake Mimic); the exact command list in `test_cli.py`.

### Explicit Non-Goals
- Refitting an emulator, a fit or target overlay, a verdict, predictions at points other than posterior draws, a store override of its own, and prediction over a region that has no posterior (deferred: the band is over posterior draws).
- Any hashed file, any `CODE_VERSIONS` bump; the campaign store, binary and dossier; the calibration spec files.

### Risk Flags
- Risky surfaces touched: public CLI (new command; runs Mimic through the store)
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: `claude-sonnet-5-5`, high effort

### Validation Plan
- Tests to add/update: `test_predict.py` and the exact command list in `test_cli.py`.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_predict.py'` and the same for `test_cli.py`, `test_report.py` and `test_code_versions.py`; `mimic_venv/bin/python3 -m black --check` and `-m isort --check-only` on the changed Python; `make check-docs`; `make tests-bench` delegated to a subagent with `./mimic` built so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: the final region A band above, read-only on the campaign store, recorded in `validation.md`.

### Rollback Path
- Revert the slice's commit; a `predict-<h>.json` in a region directory is read by nothing, and the confirmation runs are ordinary stored runs, reused by any later command.
- A stored proposed set `pr-<h>` survives a revert and is listed by `run --set` only by name.

## Slice 31: plant points

### Intended Change
- First of three nested stages of `plant`, the planted-truth control: `plant points` chooses, by a declared rule and a seed, the parameter vectors at which truths will be planted. It runs nothing. It lands in the new module `bench/mimic-bench/mimic_bench/plant.py` (rule reader, point selection, `PlantError(ValueError)` added to `REFUSED_INPUT_ERRORS`) and a nested `plant` stage with the sub-stage `points` in `bench/mimic-bench/mimic_bench/cli.py` (Slices 32 and 33 add `build` and `score`). Independent of Slices 26 to 30; after Slice 6 (the README is the one home of command usage) and Slice 15 (the design mapping versions it records).
- Command: `plant points --spec S --rule RULE --seed N [--mapping M] --out FILE`; `--out` must not exist. `--mapping` is the design mapping version (Slice 15) and defaults to the current `design.MAPPING_VERSION`; a value outside `design.MAPPINGS` is a `PlantError` naming `--mapping`. The seed is an argument (a person may derive it from a commit hash to blind the points; that is not the tool's business). Exit 0 written, 1 refused (`PlantError` and the spec loader's errors), 2 anything else.
- Rule file (YAML, read with the bench's strict loader; a missing or unknown key is a `PlantError` naming it; no defaults). Top-level keys: `identifiable` (a list of searched-parameter names, used by `points` and, in Slice 33, by `score`), `points`, and `gates`, optional here: ignored by `points`, required and validated by `score` (Slice 33). `points` keys: `count` (integer at least 1), `domain` (`[low, high]`, `0 <= low < high <= 1`; it bounds the searched coordinates only, the inert coordinate is drawn over [0, 1] and is not bounded by it), `min_distance` (`shipped`, `identifiable`, `pair`, non-negative numbers), `numerics` (one integer per point, each inside the spec's numerics range, so a spec with no range refuses), `candidates_log2` (integer 1 to 24), and optional `fixed` (`{parameter: <searched name>, unit: <number in [0, 1]>}`, applied to the first point only and exempt from `domain` for that point). One example rule file, `bench/mimic-bench/specs/sage16-plant-rule.yaml`, holds the values the first planted-truth campaign fixed beforehand (`identifiable: [SfrEfficiency, ReIncorporationFactor]`; `count` 3, `domain` `[0.1, 0.9]`, `min_distance` shipped 0.5, identifiable 0.15, pair 0.6, `numerics` `[10, 10, 30]`, `candidates_log2` 16, `fixed` `ReIncorporationFactor` at unit 0.95); it is an example, not a default.
- Selection (a pure function with the candidate matrix as an argument, so tests can feed hand-built candidates): candidates are the first `2**candidates_log2` rows of `scipy.stats.qmc.Sobol(d=n_searched + 1, scramble=True, rng=seed).random_base2(candidates_log2)`, columns the searched parameters in spec order then the inert coordinate, drawn as `design.sobol_design` draws its sets. The shipped point is each searched parameter's default mapped to its unit coordinate. In order, a candidate (its `fixed` coordinate applied first when it would be point 1) is accepted when every searched coordinate is inside `domain` (the inert coordinate is not tested against it), its Euclidean distance over the searched unit coordinates from the shipped point is at least `shipped`, each `identifiable` coordinate is at least `identifiable` from the shipped coordinate, and it is at least `pair` from every accepted point; the output records the chosen candidate indices and, per point sought, the number of rejections by reason, not every rejection; the search stops at `count`, or refuses (`PlantError`, naming how many were found) when the candidates run out.
- Output `points.json` (`format_version` 1; no timestamps, so one seed gives the same bytes): the spec's path and SHA-256, the rule's path and SHA-256, the seed, the Sobol dimension and number of candidates, the numpy and scipy versions (the scramble depends on them), per point `{label (P1, ...), candidate_index, unit {name: u}, physical {name: v}, numerics, u_numerics_drawn, inert {name, unit, physical}, distances}` and the rejection counts. Physical values and the numerics cell come from `design.proposed_cells(spec, [*unit, drawn], inert_unit, mapping=M)` (the mapping `confirm_design` uses, never a second formula), the drawn coordinate being `design.substeps_drawn_unit(low, high, numerics, M)`; the row must run at the requested numerics value or the point is refused. The file records the design mapping it used as `mapping`, so a later `plant build` rebuilds the point under it.
- README: `### plant` under *Commands* (the `points` usage block, the rule file, exit list) and a *Module map* row for `plant.py`. `CHANGELOG.md` (its *Unreleased* list of commands and their count), `docs/USER-GUIDE.md` (the stage list) and `AGENTS.md` (the architecture tree's one line listing the bench's commands) gain `plant`; `tests/test_cli.py`'s exact command list gains `plant`, and Slice 6's README/parser agreement test is extended to compare each `plant` sub-stage's usage block (under `### plant`) with its sub-parser's option strings (Slices 32 and 33 add the `build` and `score` rows). VISION is edited in Slice 33.
- Expected about +120 package lines and +150 test lines (the example rule file about 25 lines more); the reviewer flags a large overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] Known-good control, as literals copied into a test and computed under mapping 1 (`plant points --mapping 1`, the mapping the stored file was made under): on the shipped `sage16` spec with the example rule and seed `1327570842907815265938988023227171616451694205381` (the integer value of the 40-hex commit `e88a55e162e472b108141ccd344e499b02e499c5`), the points are candidates 56, 118 and 146 of the stream, with SubSteps 10, 10 and 30, inert units `0.35242567025125027`, `0.7963520837947726` and `0.9793022107332945`, searched unit coordinate of the first searched parameter `0.784099985845387`, `0.16339695639908314` and `0.26420447416603565`, point 1's fixed coordinate `0.95`, and every one of the 13 unit and physical values per point equal, as floats, to the stored points file `/Volumes/Internal/results/calibration-campaign/nodes/n13c-t4/output/n13c-t4/t4/points.json` (SHA-256 `cda2d4bcdf59b7acd5a20be5a7160e49b2ae5e961c6f39d29c095564eb5da99c`; 144 of 147 examined candidates rejected). The values are the venv's (scipy 1.18.1, numpy 2.3.4, as the stored file records); a read of that file to copy the literals is read-only, and if the volume is not mounted, `validation.md` says so and the literals come from the Developer's own run.
- [ ] Known-bad controls on the selection function with hand-built candidates, each rejected with its reason named: a searched coordinate outside the domain (the `fixed` coordinate exempt for point 1 only, and an inert coordinate outside the domain accepted); a candidate closer than `shipped` to the shipped point; one closer than `identifiable` to the shipped value in an identifiable coordinate; one closer than `pair` to an accepted point; each also has a known-good neighbour just on the accepting side of its threshold.
- [ ] Two invocations with one seed write identical bytes; another seed gives other points.
- [ ] The rule file is strict: an unknown key, a missing required key, a `numerics` list of the wrong length, a numerics value outside the spec's range, a `domain` with `low >= high`, an `identifiable` name that is not a searched parameter and an unreadable file are each a `PlantError` naming the key (exit 1); a rule that cannot be met within `2**candidates_log2` candidates is a `PlantError` naming how many points were found of `count`.
- [ ] A point whose numerics cell does not equal its requested value, and an existing `--out`, are refused (exit 1) with nothing written; an unexpected exception is exit 2, as for the other stages.
- [ ] `points.json` holds the spec and rule SHA-256 digests, the seed, both library versions, the `mapping` used and, for each point, the physical value of every searched parameter through that design mapping; the same seed under `--mapping 1` and `--mapping 2` gives the same candidates and other physical values and numerics cells where the mappings differ; `--mapping 3` is refused naming `--mapping`.
- [ ] `plant` is listed by `mimic-bench.py --help`, the exact command list in `tests/test_cli.py` gains it in registration order, `README.md` has `### plant` whose `points` option list equals the sub-parser's (the extended README/parser agreement test) and a *Module map* row; the example rule file loads through the reader.
- [ ] A grep of the added code, tests, rule file and README text for a campaign label (a D, W, T or E number, "finding N", a node name), for `docs/dev/` and for the campaign's script names finds nothing, and `tests/test_package.py`' model-name grep passes (the example rule file lies outside `mimic_bench/`, which that test scans).
- Inputs: a loaded calibration spec with searched parameters, an inert control and SubSteps as a range; `--seed` a non-negative integer of any size.
- Behaviour that must not change: every existing command; `design.py` (read, never edited).

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/plant.py` (new file)
  - `bench/mimic-bench/mimic_bench/cli.py`
  - `bench/mimic-bench/specs/sage16-plant-rule.yaml` (new file)
  - `bench/mimic-bench/tests/test_plant.py` (new file)
  - `bench/mimic-bench/tests/test_cli.py` (the exact command list and the agreement test's `plant` rows)
  - `bench/mimic-bench/README.md`
  - `CHANGELOG.md`
  - `docs/USER-GUIDE.md`
  - `AGENTS.md` (the architecture tree's one line listing the bench's commands)
- Functions/classes/components allowed to change: `plant` module (new: `PlantError`, the rule reader, the selection function, the points writer); `cli.build_parser` (the nested `plant` parser with `points`), a `_run_plant` handler, `REFUSED_INPUT_ERRORS`.
- Tests allowed or expected to change: `test_plant.py` (table-driven); the exact command list and the agreement test in `test_cli.py`.

### Explicit Non-Goals
- Running anything, storing a set, building a spec or fit (Slice 32) or scoring (Slice 33); the earlier campaign's pilot rule; blinding by commit hash; editing `design.py`.
- VISION (Slice 33), any hashed file, any `CODE_VERSIONS` bump; the campaign store, binary and dossier; the calibration spec files.

### Risk Flags
- Risky surfaces touched: public CLI (new command)
- Approval needed before implementation: no
- Difficulty: easy
- Recommended Developer: `claude-sonnet-5-5`, medium effort

### Validation Plan
- Tests to add/update: `test_plant.py`, the exact command list and the extended agreement test in `test_cli.py`.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_plant.py'` and the same for `test_cli.py` and `test_package.py`; `mimic_venv/bin/python3 -m black --check` and `-m isort --check-only` on the changed Python; `make check-docs`; `make tests-bench` delegated to a subagent with `./mimic` built so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: read the stored points file named above (read-only) and record in `validation.md` that the three points match.

### Rollback Path
- Revert the slice's commit; a `points.json` written outside any store is read by nothing until Slice 32.
- No stored state is written.

## Slice 32: plant build

### Intended Change
- Second `plant` stage: `plant build` turns one chosen point and the planted run's values into the planted spec, the planted fit and the truth file, and stores the point as a proposed set in a planted store so the ordinary `run` runs it. The planted spec replaces each fitted statistic's target with `model_run` (Slice 26) pointing at the planted run, and the planted fit carries the real fit's sigmas through `column_sigmas` with `sigma_disc` 0, so the bench's ordinary commands (`emulate`, `region --posterior --truth`, `run`, `sensitivity`, `benchmark`) then run unchanged on a problem whose answer is known. Lands in `bench/mimic-bench/mimic_bench/plant.py` and `cli.py`. Runs after Slices 8, 15, 26 and 31.
- Command: `plant build --spec S --fit F --points FILE --point P --planted-store DIR --out DIR`. It reads the points file (its recorded spec SHA-256 must equal `S`'s, and `design.proposed_cells` under the design mapping the points file records (`mapping`) must reproduce the point's recorded physical values bit for bit, else refused), resolves `--planted-store`, `--out` and the spec's store to absolute paths and refuses, before storing anything, a planted store inside or equal to the spec's store (a planted point never goes into the calibration's store) and an `--out` inside the spec's store, and works in two steps. Step one: store the point as the proposed set `plant-p<N>` (`N` the point label's number) of one row marked `keep` (`design.with_keep`), in the planted store only, through `store_designs.store_proposed_set` on the spec with its store replaced by `--planted-store`; the row's cells are `design.proposed_cells(spec, [*unit, drawn], inert_unit, mapping=<recorded>)` with the point's own inert unit (the truth carries the inert value), so the build rebuilds the point under the mapping recorded in `points.json` whatever the current default is. Storing the same design again is accepted. The first invocation persists the proposed set deliberately (the store helper writes the design and the manifest before any document is built), and a refused document build leaves `--out` absent. Step two: when the row's run is stored, verified and reduced under the spec's reducer-set identity (found as `training.training_data` binds a row to its run), write `--out` (a directory that must not exist, built beside it and renamed so a failure leaves nothing). Otherwise print the `run` command that runs the set (`--store <planted store> run --spec S --set plant-p<N>`), write nothing else and exit 0; a run that exists but is not verified or has no such reduction is refused naming why.
- `spec.yaml`: the real spec's YAML mapping with, for each statistic of the fit, `target: {kind: model_run, run: <key>, store: <absolute planted store>}` and, for a statistic of layout `bins`, its declared edges replaced by the model-space edges (`reduction.model_edges`) under `bins.edges` (a statistic that keeps its edges under another key is refused naming it); held-back statistics and every other key unchanged; `store:` set to the real spec's resolved store so the planted calibration uses the calibration's store and emulators; no `extensions:` entry added. `fit.yaml`: the real fit's mapping with `name` suffixed `-planted-p<N>`, each statistic's `sigma_disc` 0, `error_model: {kind: column_sigmas, sigmas: {<model-space column label>: <the real fit's sigma_obs for that column>}, label: ...}` for the masked columns, and `mask` rewritten in the same form (`columns`, `centres` or `snapshots`) naming the same columns by position. `truth.yaml`: each searched parameter's physical value and the inert control's, as `posterior.read_truth` reads. YAML is written with `yaml.safe_dump` (floats by `repr`, exactly), no comments.
- Control integrity, each a refusal (`PlantError`, exit 1) with nothing written: after writing, the planted spec and fit are loaded through `load_calibration_spec` and `load_fit_definition`, and the planted spec's reducer-set identity equals the real spec's (a different one means the planted run's reduction is not what the emulator trains on); every fitted statistic of the planted fit masks the same number of columns as the real fit's; each masked column's observed value equals the planted run's `y` and its sigma equals the real fit's, exactly; every `sigma_disc` is 0; the truth reads back through `posterior.check_truth` to the point's physical values.
- README: `### plant` gains the `build` usage block, the two-step behaviour, the planted store, and the order a person runs (`points`, `build`, `run`, `build`, then the ordinary commands, then `score`); a short note that a re-run after fixing a changed input needs the archive step the store's refusal names. No other docs.
- Expected about +190 package lines and +200 test lines; the reviewer flags a large overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] On the suite's fake Mimic, after the planted point's set is run, `plant build` writes `spec.yaml`, `fit.yaml` and `truth.yaml`; the loaded planted fit's observed value of every masked column equals the planted run's `y` exactly and its sigma equals the real fit's sigma exactly (known-good control), and scoring the planted run against the planted fit gives total `0.0`.
- [ ] Known-bad controls, each exit 1 with `--out` absent afterwards: a planted run reduced under another reducer-set identity; a masked column whose planted value is NaN; a run whose latest attempt is not verified; a `--planted-store` equal to the spec's store, one nested inside it, and an `--out` inside it (each refused before anything is stored); a points file written for another spec; a statistic whose edges key is not `bins.edges`.
- [ ] The planted fit's identity differs from the real fit's and is the same on a second build of the same point; the planted spec's reducer-set identity equals the real spec's (a test on the fixture; for the shipped `sage16` spec the value is `3e915d45ec500d596516ea4b0247882f0140e655cda7f4c20ad429c68302171d`, checked below).
- [ ] The point is stored as `plant-p<N>`, one row marked `keep`, in the planted store only (the spec's store gains no file), and `run --set plant-p<N>` against the planted store runs it; before the run `plant build` prints that command, writes no `--out` and exits 0.
- [ ] A points file recording mapping 1 is rebuilt under mapping 1 although the current default is 2: the stored set's row and the planted run's key equal those the recorded mapping gives, and differ from those mapping 2 would give for the same point (a known-good and a known-bad pair); a points file whose recorded values the recorded mapping cannot reproduce is refused.
- [ ] The real spec and fit files are byte-identical after the command.
- [ ] Read-only check on the earlier campaign's stored artifacts (the file `/Volumes/Internal/results/calibration-campaign/nodes/n13c-t4/output/n13c-t4/t4/points.json`, SHA-256 `cda2d4bcdf59b7acd5a20be5a7160e49b2ae5e961c6f39d29c095564eb5da99c`, and the planted run `e830a31b92672699b9b4f391256180198c3bb4ec43306354d6b9150692d31cb3` of the planted store `/Volumes/Scratch/calibration-campaign/workspace/store/sage16-planted/`, reduction `runs/e830a31b92672699b9b4f391256180198c3bb4ec43306354d6b9150692d31cb3/reductions/3e915d45ec500d596516ea4b0247882f0140e655cda7f4c20ad429c68302171d.json`): the function that builds the three documents from a run's columns, called directly (the command's storing step is not run, so the planted store is only read; if the volume is not mounted, `validation.md` says so), gives for point P1 and the shipped spec and core fit a planted spec of reducer-set identity `3e915d45ec500d596516ea4b0247882f0140e655cda7f4c20ad429c68302171d`, 34 masked columns (20 in `smf_z0`, 7 in `bhbm_z0`, 7 in `sfrd`) whose planted values and sigmas equal, exactly, those that campaign's `plant-p1.json` records and its `fit-p1.yaml` embeds, and a truth whose parsed values equal that campaign's `truth-p1.yaml` (SHA-256 `3850113dc7bed8bb584dbe097d69936938ece0a1a6dfd8e4b7255ca674ae14f2`; for example `SfrEfficiency` `0.12477418476718162`, `ReIncorporationFactor` `0.6385049418905885`, `InertControl` `0.5068171944745156`). The fit identity differs from that campaign's `d87fe9da9f18e926c6e9f2425553364aa7263de7efbb3823544acc3a229a2da5` by construction (another target kind) and is recorded, not compared.
- [ ] README `### plant` has the `build` option list equal to the sub-parser's (the `build` row added to the README/parser agreement test of Slice 6); a grep of the added text for a campaign label, `docs/dev/` and the campaign's script names finds nothing; no hashed file is edited and `tests/test_code_versions.py` passes unchanged.
- Inputs: a points file written by Slice 31; a planted store that may not exist yet; a fit whose masked columns the spec's statistics declare.
- Behaviour that must not change: the real spec, fit and store; `store_proposed_set`'s refusals (a different proposed set under the same name stays refused).

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/plant.py`
  - `bench/mimic-bench/mimic_bench/cli.py`
  - `bench/mimic-bench/tests/test_plant.py`
  - `bench/mimic-bench/tests/test_cli.py` (the agreement test's `build` row)
  - `bench/mimic-bench/README.md`
- Functions/classes/components allowed to change: `plant`: the document builder, the proposed-set storing step and the control checks (new); `cli.build_parser` (the `build` sub-stage), `_run_plant`.
- Tests allowed or expected to change: new classes in `test_plant.py` using the suite's fake Mimic and stored-run helpers (the run of the planted set through the real `run` command where the fake allows, else hand-written records).

### Explicit Non-Goals
- The wave, the emulator, the benchmark and any run beyond storing the proposed set (the ordinary commands do those); a wrapper that runs the whole sequence; planted observation-table defects.
- Slice 33's score; VISION (Slice 33); any hashed file, any `CODE_VERSIONS` bump; the campaign store, binary and dossier; the calibration spec files.

### Risk Flags
- Risky surfaces touched: identity (writes a spec and fit); stored sets
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: `claude-sonnet-5-5`, high effort

### Validation Plan
- Tests to add/update: new tests in `test_plant.py`.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_plant.py'` and the same for `test_cli.py` and `test_code_versions.py`; `mimic_venv/bin/python3 -m black --check` and `-m isort --check-only` on the changed Python; `make check-docs`; `make tests-bench` delegated to a subagent with `./mimic` built so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: the read-only comparison with the earlier campaign's planted point P1 above, recorded in `validation.md` with the literal values it matched.

### Rollback Path
- Revert the slice's commit; the planted spec, fit and truth written outside any store are read by nothing but `plant score` (Slice 33).
- A proposed set `plant-p<N>` already stored in a planted store survives a revert (the store's own file); it is harmless and `run` still runs it.

## Slice 33: plant score

### Intended Change
- Third `plant` stage and the verdict the programme relies on: `plant score` reads the stored outputs of a planted calibration (its region and posterior, benchmark and sensitivity analysis, run under the planted spec and fit of Slice 32) and states, from the rule file's declared tolerances, whether the instrument recovered the planted truth. It is one pass over stored files: no run, no wave, and no resampling or recomputation of the chain (`report.load_inputs` reads and validates the stored chain file). The gates are pure functions of the loaded records (mappings of numbers and flags in, a clause result out), so they can be run on stored JSON with no spec or fit loaded. Lands in `bench/mimic-bench/mimic_bench/plant.py` and `cli.py`. Runs after Slices 17, 18, 31 and 32, and after Slice 21 (the benchmark's agreement block it reads).
- Command: `plant score --spec PLANTED_SPEC --fit PLANTED_FIT --truth FILE --region DIR --benchmark FILE --sensitivity FILE --rule RULE --out FILE`; `--out` must not exist and lies outside the store. The emulator is the region's; the benchmark's and the sensitivity file's must equal it. Inputs are read once through `report.load_inputs` (spec, fit, region, benchmark and sensitivity checked against each other and the spec as `report` checks them). It writes `plant-score.json` (`format_version` 1; every input's path and SHA-256, both executable hashes; each clause's measured value, threshold and pass flag) and prints one line `plant score: PASS|FAIL (recovery pass, inert pass, agreement fail)`. The exit status is 0 whatever the verdict (a failed control is an answer, as `check`'s statistics are); 1 for a refused input; 2 for anything else.
- Refusals (`PlantError`, exit 1, nothing written): a posterior with no `truth` block (written without `region --truth`) or whose recorded truth SHA-256 is not the given file's; a benchmark, region or sensitivity file of another fit, region or emulator than the others; a target run, region and sensitivity analysis that do not agree on SubSteps; a planted fit with a statistic whose target is not `model_run` of one run, or with a non-zero `sigma_disc`; a planted run whose `key_fields.parameters` differ from the truth's values (the searched parameters' values only are compared, after normalising the stored strings, floats by `repr`, since the record also holds held parameters and omits the inert control); an invalid rule file. `plant-score.json` records both executable hashes, the planted run's and those of the emulator's training runs, and refuses on neither.
- Gates, tolerances read from the rule's `gates` mapping (all keys required, none built in): `width_bound` (an identifiable parameter's 90% interval width as a fraction of its searched range, at most this); `recovery: {chi2_per_bin, sigma}`; `inert: {total_index, unconstrained_width}`; `agreement: {score_margin, score_fraction}`; the `identifiable` names are the rule's top-level list. The example `bench/mimic-bench/specs/sage16-plant-rule.yaml` gains `gates` at the first planted-truth campaign's values (`width_bound` 0.80, `recovery` 1.5 and 3.0, `inert` 0.01 and 0.80, `agreement` 2.0 and 0.05). Gate `recovery` passes when all hold: the planted vector's second-largest implausibility (`region.implausibility` of the loaded emulator and its training data, `region.emulator_training`, at the truth's unit coordinates with the region's conditioned inputs and the truth's inert value, or the region's inert when the truth omits it) is below the fit's `implausibility_cut`; each identifiable parameter's 90% width is at most `width_bound`; every searched parameter's posterior `truth` is contained (`placed` is `inside`, `split_half` is `agree`) when the benchmark classifies it constrained or it is identifiable; the posterior converged (the recorded flag); and the best run's score divided by its masked columns is at most `recovery.chi2_per_bin` with no column's standardised `residual` above `recovery.sigma` in magnitude. Gate `inert` passes when the inert coordinate's total index is below `inert.total_index` in every supported column of the sensitivity file and its posterior 90% width exceeds `inert.unconstrained_width`. Gate `agreement` passes when the recorded best scores' spread is at most `score_margin + score_fraction x lowest` and each parameter the benchmark classifies constrained has its recorded `spread` at most its recorded 68% width. Verdict PASS only when all three pass. The benchmark's own `scores_agree` and `vacuous` flags are recorded as information.
- A posterior whose `convergence` has no `estimator` field was written before the estimator was corrected: it is scored and the output records `estimator: pre-correction`, uses the recorded `converged` flag as it stands and never claims convergence. The `validation` blocks of `region.json` and `benchmark.json` (Slice 18) are stated in the JSON and the printed line, or "not recorded".
- README: `### plant` gains the `score` usage block, the gates and the rule's `gates` keys; `bench/mimic-bench/VISION.md`: delete principle 7's bullet in *What the bench does not yet deliver* if nothing is left of it (remove the planted-truth clause otherwise); `CHANGELOG.md` and `docs/USER-GUIDE.md` name the `plant` stage's `score` step (the earlier command slices added their own commands).
- Expected about +300 package lines and +300 test lines; the reviewer flags a large overrun.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] Each gate clause has a known-good and a known-bad control on hand-built record fragments, at its boundary: truth `placed` inside and outside; a 90% width of `0.80` (passes) and `0.81` (fails); chi-squared per bin `1.5` (passes) and `1.51` (fails); a column residual of exactly `3.0` (passes) and `3.1` (fails); an inert total index of `0.0099` (passes) and `0.0101` (fails); an inert width of `0.81` (passes) and `0.80` (fails); a score spread at the allowed value (passes) and just above it (fails); a second-largest implausibility just below and at the cut.
- [ ] Wiring, on a planted fixture built through `plant build` and the ordinary commands: every clause is evaluated and recorded, the verdict is the conjunction of the clause flags, and the exit is 0.
- [ ] Each refusal exits 1 naming its input and writes nothing: a posterior with no `truth` block; a truth file with another SHA-256 than the posterior records; a benchmark of another fit or region; a sensitivity file of another emulator; a target run, region and sensitivity analysis that disagree on SubSteps; a planted fit with a non-zero `sigma_disc`; an existing `--out`; a rule with a missing gate key.
- [ ] A posterior without `convergence.estimator` is scored and marked `estimator: pre-correction`; the output never claims convergence for it; one with the field uses its `converged` flag.
- [ ] `plant-score.json` is written once and carries each input's path and SHA-256, both executable hashes, every clause's value, threshold and flag, the verdict and the validation statuses.
- [ ] Reproduced from the earlier campaign's stored planted-point-1 artifacts, by a check of the pure gate functions on the stored region, posterior, benchmark and sensitivity JSON, read-only on the campaign store (the files are opened with plain `json`; no spec or fit is loaded and no store is opened; if the volume is not mounted, `validation.md` says so): the region `regions/d87fe9da9f18e926c6e9f2425553364aa7263de7efbb3823544acc3a229a2da5-291e012462afc627d74b6e53ab852efc72dc35c69e446ec4fead134349046435-ss10-14f96c41e93d` (`region.json` and `posterior.json`), the benchmark `benchmarks/d87fe9da9f18e926c6e9f2425553364aa7263de7efbb3823544acc3a229a2da5-6818bf139b6a/benchmark.json`, `emulators/291e012462afc627d74b6e53ab852efc72dc35c69e446ec4fead134349046435/sensitivity-ss10-edaad3effff4.json` and the truth `/Volumes/Internal/results/calibration-campaign/nodes/n13c-t4/output/n13c-t4/t4/truth-p1.yaml` (SHA-256 `3850113dc7bed8bb584dbe097d69936938ece0a1a6dfd8e4b7255ca674ae14f2`), with the rule at the example's values. To 1e-9 relative: best score `0.46966627050824505` over 34 masked columns (chi-squared per bin `0.013813713838477796`, none beyond 3 sigma); inert largest total index `0.00016711454965163714` over 76 columns, at column `smf_z1p25` `[10.661, 10.7595)`, inert 90% width `0.8992407741680921`; best scores' spread `1.7076698912391766` against allowed `2.0234833135254124`; truth `q` `0.9356934523809524` (`placed` inside, 90% width `0.6396455989363639`) for the first identifiable parameter and `0.39151934523809523` for the second searched parameter; the recorded `converged` true with the estimator marked `pre-correction`; verdict PASS when the implausibility clause is fed the recorded second-largest value `1.659811081679573` (largest `2.0516691950410153`) as an argument, since computing it needs the emulator and this check loads none; the implausibility clause is otherwise covered by the boundary controls.
- [ ] Known-bad control on the same stored fragments and the same valid truth and planted run as the known-good: the posterior's recorded placement of the first identifiable parameter's truth is changed to `outside`, every other input staying as stored and consistent; the gates evaluate and the verdict is FAIL with the containment clause naming that parameter, computed by the pure gate functions with no command run (no store is opened).
- [ ] README `### plant` has the `score` option list equal to the sub-parser's (the `score` row added to the README/parser agreement test of Slice 6); the `VISION.md` bullet is deleted or reduced as above; `CHANGELOG.md` and `docs/USER-GUIDE.md` list `adopt`, `compare`, `predict` and `plant` with the right count; `make check-docs` passes.
- [ ] A grep of the added code, tests, rule file and docs text for a campaign label (a D, W, T or E number, "finding N", a node name), for `docs/dev/` and for the campaign's script names finds nothing; no hashed file is edited and `tests/test_code_versions.py` passes unchanged.
- Inputs: a planted spec and fit built by Slice 32 (or any whose statistics are `model_run` targets of one run), a posterior written with `--truth`, a benchmark and sensitivity file of the same emulator; all numbers in the stored files finite.
- Behaviour that must not change: every stored input (read, never written); the commands that wrote them; `benchmark`'s own agreement verdict (not recomputed through it).

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/plant.py`
  - `bench/mimic-bench/mimic_bench/cli.py`
  - `bench/mimic-bench/specs/sage16-plant-rule.yaml` (the `gates` section)
  - `bench/mimic-bench/tests/test_plant.py`
  - `bench/mimic-bench/tests/test_cli.py` (the agreement test's `score` row)
  - `bench/mimic-bench/README.md`
  - `bench/mimic-bench/VISION.md`
  - `CHANGELOG.md`
  - `docs/USER-GUIDE.md`
- Functions/classes/components allowed to change: `plant`: the gate evaluation, the control checks, the document writer (new); `cli.build_parser` (the `score` sub-stage), `_run_plant`.
- Tests allowed or expected to change: new classes in `test_plant.py` (table-driven boundary controls plus one end-to-end class on the fixture's stored outputs); the `score` row of the agreement test in `test_cli.py`.

### Explicit Non-Goals
- Chain doubling, a fresh emulator validation (Slices 17 and 18 own the criterion), planted observation-table defects, a runner for the whole sequence, a recomputed convergence verdict for a pre-correction posterior.
- Any hashed file, any `CODE_VERSIONS` bump; the campaign store, binary and dossier; the calibration spec files.

### Risk Flags
- Risky surfaces touched: a verdict the programme relies on
- Approval needed before implementation: no
- Difficulty: hard
- Recommended Developer: `claude-opus-5-5`, medium effort

### Validation Plan
- Tests to add/update: `test_plant.py` boundary and end-to-end classes.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_plant.py'` and the same for `test_cli.py` and `test_code_versions.py`; `mimic_venv/bin/python3 -m black --check` and `-m isort --check-only` on the changed Python; `make check-docs`; `make tests-bench` delegated to a subagent with `./mimic` built so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: the stored planted-point-1 reproduction above, read-only on the campaign store, with every matched value recorded in `validation.md`.

### Rollback Path
- Revert the slice's commit; a `plant-score.json` written outside any store is read by nothing.
- No stored state is written; the `CHANGELOG.md` and `USER-GUIDE.md` lines revert with the commit.

---

## Slice 34: Docstrings of the bench's identity files

### Intended Change
- Rewrite the docstrings and comments of the eleven identity files that live in the bench package (`reducers.py`, `reduction.py`, `statistics.py`, `statistic_kinds.py`, `extensions.py`, `statistic_columns.py`, `training.py`, `component_contracts.py`, `fit_definition.py`, `target_kinds.py`, `error_models.py`, all under `bench/mimic-bench/mimic_bench/`) to the Python Docstrings subsection of `docs/STYLE-GUIDE.md`: contract and intent only; `Args:`/`Returns:` only where they clarify the contract; an `Attributes:` block only for lines that state a formula, a unit or an invariant (a field whose name says it needs no line); module prose that repeats `bench/mimic-bench/README.md` goes. The other three identity files (`observations/mimic_observations.py`, `plot/mimic-plot/hdf5_reader.py`, `plot/mimic-plot/output_schema.py`) are Mimic's own and are not edited; the guard covers them.
- Docstrings only. No statement, message string, default or name changes, so no fingerprint moves: `source_fingerprint` drops every bare string statement. A class or function whose body is only a docstring (the error classes) keeps a one-line docstring, because replacing it by `pass` would change the fingerprint.
- Keep every docstring that states a contract the code cannot show. The module docstring of `extensions.py` (sections "The registry", "Extension files", "The statistic-kind contract") and of `component_contracts.py` ("The target-kind contract", "Error models", "The capability data", "Target functions", "Column transforms") are the product's extension reference named by `bench/mimic-bench/README.md` and `docs/DEVELOPER-GUIDE.md`: shorten, never drop a section.
- Correct the statements that are now false: the `statistic_kinds.py` and `extensions.py` module docstrings say an edit to the file, docstrings included, re-keys every stored reduction (the file is not hashed from its bytes; only a bump of the reducer-set version in `code_versions.py` changes an identity, and a docstring edit changes nothing); the `statistics.py` module docstring says the recorded SHA-256 "is that of the code that ran" (say what is true: `MimicHelpers.sha256` is the hash of the bytes `load_mimic_helpers` executed, while the reducer-set identity carries the frozen table digests of the two helper files); the `training.py` module docstring gives "a re-run in the same store reuses the existing key" as the reason for a new store (the true reason, as `_needs_new_store` states it: the older run stays in the store and still lists the row, so a re-run cannot clear the ambiguity); the docstring of `tests/test_training.py` `test_known_bad_the_refusal_for_two_executables_or_inputs_names_a_new_store` promises per-row remedies, but the refusal gives one remedy for the whole request.
- Remove the two campaign labels in these files: `component_contracts.py` ("design entry D4", keep the quoted rule as a plain statement) and `statistic_columns.py` (the "n03 probe" aside after `MEDIAN_EFFICIENCY`).
- Docs that quote or describe these files: `docs/DEVELOPER-GUIDE.md` quotes six blocks ("From `<path>`:" in the Extending section: `extensions.py` twice, `target_kinds.py`, `component_contracts.py` twice, `error_models.py`), some with their docstrings, "copied exactly"; every one that a shortened docstring changed is re-copied, nothing else in the guide changes. In `bench/mimic-bench/README.md`, *What invalidates what*, the row for a changed template, switch, held parameter or added snapshot says `emulate` "its validation included" excludes each stale row: correct it to say `emulate` excludes each stale row when it fits, while `emulate --validate` of a stored emulator refuses (`ValidationError`) when its training sets no longer give the runs recorded, as `region`, `benchmark` and `rescore` refuse on a training-identity change. In the same section, the row for changed tree files or a changed scale-factor list (the one whose remedy is a new store, which Slice 16 leaves in place for those two causes) also says that a proposed wave's design CSV and provenance (`designs/<set>.csv` and `designs/<set>.json`) must be carried to the new store first, or its set cannot be resolved there.
- Before-and-after counts of non-blank docstring lines and `Attributes:` blocks are recorded in `validation.md` as information, not a gate. Expected 0 test lines (one docstring) and about +3 Markdown lines.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped. Any edit to one of the fourteen identity files follows the bump rule in `bench/mimic-bench/mimic_bench/code_versions.py`: this slice bumps no version; a behaviour-neutral or absent-when-unused edit re-records that file's fingerprint only.

### Acceptance Criteria
- [ ] For each touched Python file, `ast.unparse` of the parsed source with every bare string-expression statement removed (the `_WithoutStrings` transform of `tests/test_code_versions.py`) is identical to the same computed from `git show HEAD:<path>` at the slice's starting commit; `validation.md` records the throwaway script (kept outside the repository) and `identical` for every file.
- [ ] `tests/test_code_versions.py` passes with `bench/mimic-bench/mimic_bench/code_versions.py` untouched (`git diff --stat` shows no change to it), so the fourteen recorded fingerprints, the reducer-set identity `3e915d45ec500d596516ea4b0247882f0140e655cda7f4c20ad429c68302171d`, the fit identity `75a317c04005518a60a55f61d1b9c15fb5d4f7ce765dfc2e0880bf211ebdc340` and the golden outputs are unchanged.
- [ ] `git diff --stat` shows no change to `observations/mimic_observations.py`, `plot/mimic-plot/hdf5_reader.py` or `plot/mimic-plot/output_schema.py`.
- [ ] No docstring or comment of the eleven files contains `docstrings included`, `re-keys every stored reduction`, `reducer edit`, `that of the code that ran` or `reuses the existing key`; `tests/test_training.py` no longer contains `which rows each remedy applies to`.
- [ ] `grep -nE '\bD[0-9]{1,2}\b|\bn[0-9]{2}[a-z]?\b|\bT[1-8]\b|finding [0-9]|design entry|PM.s|Campaign Manager|plan decision|[Ss]lice [0-9]|docs/dev'` over the eleven files and over the added lines of the diff prints nothing.
- [ ] Each remaining `Attributes:` line in the eleven files states a formula, unit or invariant (the reviewer reads the diff; the counts are recorded as information).
- [ ] The eight section headings listed above are still present in the two module docstrings (`extensions.py`, `component_contracts.py`), recorded before and after.
- [ ] Each of the six "From `<path>`:" blocks of the guide is, after the slice, a verbatim excerpt of its file (lines left out marked `# ...`), checked by a throwaway script whose output is recorded.
- [ ] The two README rows are edited: the first says `emulate --validate` refuses on a changed training run; the new-store row says a proposed wave's design CSV and provenance are carried to the new store first; `make check-docs` exits 0.
- [ ] `make tests-bench` passes with the test count equal to the count at the slice's starting commit and no with-Mimic class skipped.
- Behaviour that must not change: every statement, message string, default and name in the eleven files, and every identity, key and recorded digest.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/reducers.py`
  - `bench/mimic-bench/mimic_bench/reduction.py`
  - `bench/mimic-bench/mimic_bench/statistics.py`
  - `bench/mimic-bench/mimic_bench/statistic_kinds.py`
  - `bench/mimic-bench/mimic_bench/extensions.py`
  - `bench/mimic-bench/mimic_bench/statistic_columns.py`
  - `bench/mimic-bench/mimic_bench/training.py`
  - `bench/mimic-bench/mimic_bench/component_contracts.py`
  - `bench/mimic-bench/mimic_bench/fit_definition.py`
  - `bench/mimic-bench/mimic_bench/target_kinds.py`
  - `bench/mimic-bench/mimic_bench/error_models.py`
  - `bench/mimic-bench/tests/test_training.py` (the one docstring only)
  - `bench/mimic-bench/README.md` (the two rows of *What invalidates what* named above only)
  - `docs/DEVELOPER-GUIDE.md` (the quoted blocks of the Extending section only)
- Functions/classes/components allowed to change: the docstrings and comments of the eleven files; no executable statement.
- Tests allowed or expected to change: the docstring of the one `test_training.py` test named above; no assertion.

### Explicit Non-Goals
- Any change to executable code in any file (docstring and comment edits and the named Markdown edits are the slice's), any `CODE_VERSIONS` bump, any fingerprint re-record, any edit to `code_versions.py` or to the three Mimic-owned identity files.
- Message strings that say "reducer edit" (code, not text; left as they are) and the docstrings of the other bench modules (Slices 35 to 37).
- The calibration spec files, the campaign store, binary and dossier.
- Rewriting the Extending section of the guide beyond re-copying quoted blocks.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: claude-opus-5-5, medium

### Validation Plan
- Tests to add/update: none new; the docstring of one existing test.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_code_versions.py'`; the same with `test_training.py`; `mimic_venv/bin/python3 -m black --check` and `-m isort --check-only` on the changed Python; `make check-docs`; `make tests-bench` delegated to a subagent with `./mimic` built (`make MODEL=sage16 SIMULATION=mini-millennium`) so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: record in `validation.md` the AST-equality output per file, the section-heading check, the guide-excerpt check, the before-and-after counts (information) and the label grep.

### Rollback Path
- Revert the slice's commit; nothing outside the repository was written and no stored artifact depends on a docstring.

## Slice 35: Docstrings of the store, run and design modules

### Intended Change
- Rewrite the docstrings and comments of the run-store and run-path modules to the Python Docstrings subsection of `docs/STYLE-GUIDE.md`, on the code as the earlier slices left it: `store.py` and the modules Slice 14 split out of it (`store_files.py`, `store_inputs.py`, `store_designs.py`), `adopt.py` (Slice 16), `capture.py`, `runfile.py`, `environment.py`, `provenance.py` and `design.py`, all under `bench/mimic-bench/mimic_bench/`.
- Docstrings and comments only. Each rule is stated once, in the module that enforces it (the store's record, reuse and refusal rules, the key fields, the lock, the lineage and the manifest), and not again in a neighbour or in a docstring that `bench/mimic-bench/README.md` already carries for the user; keep every docstring that states a contract the code cannot show. A class or function whose body is only a docstring keeps a one-line docstring.
- Describe the code as it stands after Slices 11, 12, 14 and 16: no docstring names a function, module or step that no longer exists (the manifest is updated once per command; one run path serves `run`, `benchmark` and the sets; the split module names).
- The `Attributes:` blocks go except for lines stating a formula, unit or invariant. `store.py`'s own module docstring shrinks to the contracts the code cannot show, each stated once in the module that enforces it.
- Remove the labels in the group (at the starting commit: none in these files besides those the earlier slices may have added).
- Before-and-after counts of non-blank docstring lines and `Attributes:` blocks are recorded in `validation.md` as information, not a gate. Expected 0 test lines.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] For each touched Python file, `ast.unparse` of the parsed source with every bare string-expression statement removed equals the same computed from `git show HEAD:<path>` at the slice's starting commit (so no message string differs); `validation.md` records the throwaway script (outside the repository) and `identical` for every file.
- [ ] `tests/test_code_versions.py` passes with `code_versions.py` untouched and none of the fourteen identity files appears in `git diff --stat`.
- [ ] The label grep `grep -nE '\bD[0-9]{1,2}\b|\bn[0-9]{2}[a-z]?\b|\bT[1-8]\b|finding [0-9]|design entry|PM.s|Campaign Manager|plan decision|[Ss]lice [0-9]|docs/dev'` over the group's files and over the diff's added lines prints nothing.
- [ ] No docstring of the group names `run_set` or a path through `mimic_bench.store` for a name that now lives in a split module (a grep, recorded).
- [ ] Each remaining `Attributes:` line in the group states a formula, unit or invariant (the reviewer reads the diff; the counts are recorded as information).
- [ ] `make check-docs` exits 0 and `make tests-bench` passes with the test count equal to the count at the slice's starting commit and no with-Mimic class skipped.
- Behaviour that must not change: every statement, message string, default, record field and run key of the group; `GOLDEN_KEYS` and `TestRunSetUnchanged`'s record and design digests.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/store.py`
  - `bench/mimic-bench/mimic_bench/store_files.py`
  - `bench/mimic-bench/mimic_bench/store_inputs.py`
  - `bench/mimic-bench/mimic_bench/store_designs.py`
  - `bench/mimic-bench/mimic_bench/adopt.py`
  - `bench/mimic-bench/mimic_bench/capture.py`
  - `bench/mimic-bench/mimic_bench/runfile.py`
  - `bench/mimic-bench/mimic_bench/environment.py`
  - `bench/mimic-bench/mimic_bench/provenance.py`
  - `bench/mimic-bench/mimic_bench/design.py`
- Functions/classes/components allowed to change: the docstrings and comments of the modules above; no executable statement.
- Tests allowed or expected to change: none.

### Explicit Non-Goals
- Any change to executable code, including the messages that mention a "reducer edit" (code; left), and any record or key format; the unreadable-record texts (Slice 12 owns them).
- The docstrings of the identity files (Slice 34), the benchmark modules (Slice 36) and the analysis modules (Slice 37).
- The campaign store, binary and dossier; the calibration spec files; any `CODE_VERSIONS` bump.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: claude-sonnet-5-5, high

### Validation Plan
- Tests to add/update: none.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_code_versions.py'`; the same with `test_store.py`; `mimic_venv/bin/python3 -m black --check` and `-m isort --check-only` on the changed Python; `make check-docs`; `make tests-bench` delegated to a subagent with `./mimic` built (`make MODEL=sage16 SIMULATION=mini-millennium`) so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: record in `validation.md` the AST-equality output per file, the before-and-after counts (information) and the label grep.

### Rollback Path
- Revert the slice's commit; no stored run, manifest or lineage depends on a docstring.

## Slice 36: Docstrings of the benchmark and search modules

### Intended Change
- Rewrite the docstrings and comments of the benchmark modules to the Python Docstrings subsection of `docs/STYLE-GUIDE.md`, in the modules Slice 13 created: `benchmark.py` (the command), `benchmark_base.py`, `scoring.py`, `check.py`, `searches.py`, `agreement.py`, `confirm.py`, plus `swarm.py`, `polish.py` and `search.py`, all under `bench/mimic-bench/mimic_bench/`. Docstrings move with code in Slice 13 unrewritten, so this slice is the one that rewrites them; it follows Slices 17 to 22, so it describes the criterion, the null control, the unit-cube box and the confirmation as they stand.
- Docstrings and comments only. Each rule (the agreement gate and its null control, the search box, the settings and set-name hashes, the confirmation rule) is stated once, in the module that holds it; the `benchmark` command's usage lives only in `bench/mimic-bench/README.md`. Keep every docstring that states a contract the code cannot show (what a set name does and does not cover, what a hash holds, what a verdict means). A class or function whose body is only a docstring (the error classes) keeps a one-line docstring.
- The `Attributes:` blocks go except for lines stating a formula, unit or invariant (for example the residual and chi^2 definitions of `ScoredColumn` become one-line comments on their fields or stay as one docstring line).
- Remove the labels at the starting commit, which Slice 13 moves unchanged: the `D4` and "D4 item 6(a), 6(e), 7" references, "design entry D4" and "the PM's plan decision D2" and "D3" in the benchmark docstrings, and any in the other modules; state each rule as a plain sentence.
- Correct the "reducer edit" wording in the docstrings and comments (the bench's reducer-set identity no longer follows an edit; it follows a bump of the reducer-set version in `code_versions.py` or a changed statistic definition): the module docstring paragraphs on `run_keys_from` and the region going stale, and the `benchmark_document`/`settings_hash` text. The message strings that say "a rebuild, changed tree files or a reducer edit" are code and are not touched.
- Before-and-after counts of non-blank docstring lines and `Attributes:` blocks are recorded in `validation.md` as information, not a gate. Expected 0 test lines.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] For each touched Python file, `ast.unparse` of the parsed source with every bare string-expression statement removed equals the same computed from `git show HEAD:<path>` at the slice's starting commit; `validation.md` records the throwaway script (outside the repository) and `identical` for every file.
- [ ] `tests/test_code_versions.py` passes with `code_versions.py` untouched and none of the fourteen identity files appears in `git diff --stat`; the scoring-code digest it asserts is `e7b4b8583504d17fe59f5ba2d6c21b77516217a5f4d2a98acecf9a11a1c0ff40`.
- [ ] The label grep `grep -nE '\bD[0-9]{1,2}\b|\bn[0-9]{2}[a-z]?\b|\bT[1-8]\b|finding [0-9]|design entry|PM.s|Campaign Manager|plan decision|[Ss]lice [0-9]|docs/dev'` over the group's files and over the diff's added lines prints nothing.
- [ ] No docstring or comment of the group contains `reducer edit`; any remaining line that does is a message string, listed in `validation.md` and unchanged.
- [ ] Each remaining `Attributes:` line in the group states a formula, unit or invariant (the reviewer reads the diff; the counts are recorded as information).
- [ ] No rule of the `benchmark`, `check` or `confirm` command's usage (option lists, exit-status lists) appears in a docstring of the group: `grep -nE 'Exit status|exits? [012]\b|--[a-z-]+ <'` over the group's docstrings prints only lines recorded in `validation.md` as contract statements the README does not carry.
- [ ] `make tests-bench` passes with the test count equal to the count at the slice's starting commit, no with-Mimic class skipped, and `benchmark.json` bytes and hashes unchanged (the existing golden and set-name tests).
- Behaviour that must not change: every statement, message string, default, hash, set name and `benchmark.json`/`check.json`/`confirm-*.json` byte.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/benchmark.py`
  - `bench/mimic-bench/mimic_bench/benchmark_base.py`
  - `bench/mimic-bench/mimic_bench/scoring.py`
  - `bench/mimic-bench/mimic_bench/check.py`
  - `bench/mimic-bench/mimic_bench/searches.py`
  - `bench/mimic-bench/mimic_bench/agreement.py`
  - `bench/mimic-bench/mimic_bench/confirm.py`
  - `bench/mimic-bench/mimic_bench/swarm.py`
  - `bench/mimic-bench/mimic_bench/polish.py`
  - `bench/mimic-bench/mimic_bench/search.py`
- Functions/classes/components allowed to change: the docstrings and comments of the modules above; no executable statement.
- Tests allowed or expected to change: none.

### Explicit Non-Goals
- Any change to executable code, including the message strings that mention a "reducer edit", any hash input and any `benchmark.json` field.
- The docstrings of the identity files, the store modules and the analysis modules (Slices 34, 35, 37); the README's `Commands` text.
- The campaign store, binary and dossier; the calibration spec files; any `CODE_VERSIONS` bump.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: claude-sonnet-5-5, high

### Validation Plan
- Tests to add/update: none.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_code_versions.py'`; the same with `test_benchmark.py`; `mimic_venv/bin/python3 -m black --check` and `-m isort --check-only` on the changed Python; `make tests-bench` delegated to a subagent with `./mimic` built (`make MODEL=sage16 SIMULATION=mini-millennium`) so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: record in `validation.md` the AST-equality output per file, the before-and-after counts (information) and the label and `reducer edit` greps.

### Rollback Path
- Revert the slice's commit; no stored benchmark, check or confirmation depends on a docstring.

## Slice 37: Docstrings of the analysis and report modules

### Intended Change
- Rewrite the docstrings and comments of the remaining bench modules to the Python Docstrings subsection of `docs/STYLE-GUIDE.md`, on the code as the earlier slices left it: `region.py`, `posterior.py`, `rescore.py`, `sensitivity.py`, `multi_emulator.py`, `validation.py`, `report.py`, `compare.py` (Slice 29), `predict.py` (Slice 30), `plant.py` (Slices 31 to 33), `calibration_spec.py`, `metadata.py`, `yaml_loading.py`, `builtin_components.py`, `cli.py` and `__init__.py`, all under `bench/mimic-bench/mimic_bench/`.
- Docstrings and comments only. Each rule is stated once, in the module that holds it, and the commands' usage and exit lists live only in `bench/mimic-bench/README.md`; keep every docstring that states a contract the code cannot show (what each artifact file holds and what its reader checks, what a record means, the tracing rule of the report). A class or function whose body is only a docstring keeps a one-line docstring. `cli.py`'s module docstring keeps its first line unchanged, since `build_parser` takes `--help`'s description from it.
- The `Attributes:` blocks go except for lines stating a formula, unit or invariant.
- Remove the labels at the starting commit: `report.py` (the sensitivity analysis's node name in the module docstring, "the Campaign Manager's ruling on the citation form", "D4 item 6(a)"), `multi_emulator.py` ("the n03 probe"), `posterior.py` ("design entry D4" in the module docstring), `region.py` ("the plan's decision D1" in three places), and any others the grep finds.
- Before-and-after counts of non-blank docstring lines and `Attributes:` blocks are recorded in `validation.md` as information, not a gate. Expected +1 test (the label guard).
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] For each touched Python file, `ast.unparse` of the parsed source with every bare string-expression statement removed equals the same computed from `git show HEAD:<path>` at the slice's starting commit; `validation.md` records the throwaway script (outside the repository) and `identical` for every file.
- [ ] `tests/test_code_versions.py` passes with `code_versions.py` untouched and none of the fourteen identity files appears in `git diff --stat`.
- [ ] The label grep `grep -nE '\bD[0-9]{1,2}\b|\bn[0-9]{2}[a-z]?\b|\bT[1-8]\b|finding [0-9]|design entry|PM.s|Campaign Manager|plan decision|plan.s decision|[Ss]lice [0-9]|docs/dev'` over every `mimic_bench/*.py` and the bench `README.md` (package and README text, not the diff's added lines, which would include the guard's synthetic text) prints nothing, so after Slices 34 to 37 no package file carries a label.
- [ ] The same label grep becomes a test in `tests/test_package.py` over `mimic_bench/*.py` and the bench `README.md`, so a label cannot return: it passes on the slice's result, and the guard function applied to supplied synthetic text carrying `D12` flags it while clean text passes (the control never writes a module).
- [ ] Each remaining `Attributes:` line in the group states a formula, unit or invariant (the reviewer reads the diff; the counts are recorded as information).
- [ ] The `--help` description printed by `mimic-bench.py --help` is the same first line as at the starting commit, checked from the emitted `--help` output (never from `cli.__doc__`; `tests/test_cli.py` passes).
- [ ] No file under `mimic_bench/` names `fraction_above` or `constant_fraction` (`tests/test_target_kinds.py` `TestAnalyticTarget.test_no_core_module_names_the_outside_components` passes), and `tests/test_package.py` and `tests/test_cli.py` pass.
- [ ] `make tests-bench` passes with the test count equal to the count at the slice's starting commit plus one (the label-guard test) and no with-Mimic class skipped.
- Behaviour that must not change: every statement, message string, default, stored-artifact field and printed line of the group.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/mimic_bench/region.py`
  - `bench/mimic-bench/mimic_bench/posterior.py`
  - `bench/mimic-bench/mimic_bench/rescore.py`
  - `bench/mimic-bench/mimic_bench/sensitivity.py`
  - `bench/mimic-bench/mimic_bench/multi_emulator.py`
  - `bench/mimic-bench/mimic_bench/validation.py`
  - `bench/mimic-bench/mimic_bench/report.py`
  - `bench/mimic-bench/mimic_bench/compare.py`
  - `bench/mimic-bench/mimic_bench/predict.py`
  - `bench/mimic-bench/mimic_bench/plant.py`
  - `bench/mimic-bench/mimic_bench/calibration_spec.py`
  - `bench/mimic-bench/mimic_bench/metadata.py`
  - `bench/mimic-bench/mimic_bench/yaml_loading.py`
  - `bench/mimic-bench/mimic_bench/builtin_components.py`
  - `bench/mimic-bench/mimic_bench/cli.py`
  - `bench/mimic-bench/mimic_bench/__init__.py`
  - `bench/mimic-bench/tests/test_package.py` (the label guard only)
- Functions/classes/components allowed to change: the docstrings and comments of the modules above (no executable statement), and one label-guard test in `test_package.py`.
- Tests allowed or expected to change: `test_package.py` gains the label-guard test and its known-bad control; no other test changes.

### Explicit Non-Goals
- Any change to executable code, including the printed convergence lines, `Shortfall.reason`, the "refit it" message and every other message string.
- The docstrings of the identity files, the store modules and the benchmark modules (Slices 34 to 36); the README's `Commands` text; the label text in test files (Slices 38 to 40) and in the calibration spec files.
- The campaign store, binary and dossier; any `CODE_VERSIONS` bump.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: claude-sonnet-5-5, high

### Validation Plan
- Tests to add/update: the label-guard test in `test_package.py`.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_code_versions.py'`; the same with `test_cli.py` and `test_package.py`; `mimic_venv/bin/python3 -m black --check` and `-m isort --check-only` on the changed Python; `make tests-bench` delegated to a subagent with `./mimic` built (`make MODEL=sage16 SIMULATION=mini-millennium`) so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: record in `validation.md` the AST-equality output per file, the before-and-after counts (information) and the package-wide label grep.

### Rollback Path
- Revert the slice's commit; no stored artifact depends on a docstring.

## Slice 38: Tests by class and key: loaders, store and capture

### Intended Change
- Replace sentence assertions with the error class, the key at fault and the outcome, in two groups of test files under `bench/mimic-bench/tests/`. Group one, the loaders: `test_calibration_spec.py`, `test_fit_definition.py`, `test_target_kinds.py`, `test_error_models.py`, `test_observations.py`, `test_metadata.py`, `test_reducers.py`, `test_reduction.py`, `test_extensions.py`, `test_yaml_loading.py`, `test_statistics.py`. Group two, the store: `test_store.py`, `test_capture.py`, `test_boundary.py`, `test_design.py`, `test_environment.py`, and `test_adopt.py` if Slice 16 created it. No error class gains a structured key: the key is the dotted key, option, role or file name the refusal's message names.
- Assert a refusal as its class and key: directly (`assertRaises` and the key in the message) or through the files' own helpers (`assert_refused`, `refused`, `assert_fit_refused` and the like), which lose their `*fragments` text assertions. No shared helper is required and no helper gets a self-test file; a test may add an assertion on a constant imported from the code, never a retyped sentence.
- Keep, as the real contract: exit-status assertions (1 refused input, 2 anything else), outcome assertions (nothing written, nothing run, the store unchanged, the record's fields) and the few messages that are themselves the contract, as imported constants (`UNREADABLE_RECORD`, `MALFORMED_RECORD`, `NO_VALUE_PREFIX` and the like) rather than retyped strings. Existing separate test methods may stay separate; a table (`for case in CASES: with self.subTest(...)`) is optional, each row naming the key at fault.
- Do not weaken a test. Every `test_known_bad_*` keeps failing for its stated cause: a refusal assertion without a key is not allowed, since the key stops a refusal passing for the wrong reason, and no test method is merged away (the suite's test count does not change). Test names and classes that `docs/DEVELOPER-GUIDE.md`, `bench/mimic-bench/README.md` or `docs/USER-GUIDE.md` cite (91 backticked names at the starting commit, for example `TestLoader`, `TestIdentity`, `TestOutsideKindReduction`, `TestReadParameterRanges`, the `TestTable*` and `TestAssumed` classes of `test_error_models.py`) keep their name and file. The class `TestStoreWithMimic` stays in `test_store.py` and `TestVerificationWithMimic` in `test_capture.py`.
- Remove the labels in these files (at the starting commit: `D4`, `n06`, `n07`, "n09-R2" in docstrings and comments of `test_calibration_spec.py`, `test_extensions.py`, `test_store.py`); `tests/specs/mini-store-test.yaml` and `test_second_packages.py` are not touched.
- Expected a net decrease in test lines; the reviewer flags a net increase.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] Every refusal case that exists in the group's files at the slice's start (counted by a script at the start and the list recorded in `validation.md`) still asserts the error class and the key or field at fault after the slice, directly or through the files' own helpers; a case that names no key is listed in `validation.md` with the outcome assertion that distinguishes its cause.
- [ ] Every known-bad control present at the slice's start (each `test_known_bad_*` method and each table row, listed at the start in `validation.md`) is still present at the end and still fails for its stated cause: it asserts the class and the key or the outcome that names that cause, not only that something raised.
- [ ] Every removed assertion is a literal-text assertion on a message or captured output (the diff's removed assertions are listed by kind in `validation.md`); no `assertEqual` on an exit status, count, stored value or record field is removed.
- [ ] No test class or method name cited by the three documents is renamed, merged or removed: a throwaway script extracts the cited `Test*` and `test_*` names, finds each in its file, and its output is recorded.
- [ ] The suite's test count at the end equals the count at the slice's start (no test method is merged away), and the full `make tests-bench` wall time is within run-to-run noise of its value at the slice's start, measured as Slice 7 measures it (both recorded).
- [ ] The label grep `grep -nE '\bD[0-9]{1,2}\b|\bn[0-9]{2}[a-z]?\b|\bT[1-8]\b|finding [0-9]|design entry|PM.s|Campaign Manager|plan decision|[Ss]lice [0-9]|docs/dev'` over the group's files prints nothing, except lines recorded as false matches (a CSV value, not a label).
- [ ] `make tests-bench` passes with `./mimic` built and no with-Mimic class skipped.
- Behaviour that must not change: the product code (this slice edits only files under `bench/mimic-bench/tests/`), `GOLDEN_KEYS`, `TestRunSetUnchanged`'s digests and `GOLDEN_OUTPUTS`.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/tests/common.py` (only the per-file refusal helpers, if they live there)
  - `bench/mimic-bench/tests/test_calibration_spec.py`
  - `bench/mimic-bench/tests/test_fit_definition.py`
  - `bench/mimic-bench/tests/test_target_kinds.py`
  - `bench/mimic-bench/tests/test_error_models.py`
  - `bench/mimic-bench/tests/test_observations.py`
  - `bench/mimic-bench/tests/test_metadata.py`
  - `bench/mimic-bench/tests/test_reducers.py`
  - `bench/mimic-bench/tests/test_reduction.py`
  - `bench/mimic-bench/tests/test_extensions.py`
  - `bench/mimic-bench/tests/test_yaml_loading.py`
  - `bench/mimic-bench/tests/test_statistics.py`
  - `bench/mimic-bench/tests/test_store.py`
  - `bench/mimic-bench/tests/test_capture.py`
  - `bench/mimic-bench/tests/test_boundary.py`
  - `bench/mimic-bench/tests/test_design.py`
  - `bench/mimic-bench/tests/test_environment.py`
  - `bench/mimic-bench/tests/test_adopt.py` (only if an earlier slice created it)
- Functions/classes/components allowed to change: test helpers and test methods of the files above.
- Tests allowed or expected to change: the assertions and helpers of the listed files; every existing known-bad control stays.

### Explicit Non-Goals
- Any product file, any message wording, any structured key on an error class.
- The emulator, validation, training, sensitivity, region, posterior, rescore and report tests (Slice 39) and the benchmark tests (Slice 40).
- `test_code_versions.py` (its goldens and note), `test_second_packages.py`, `test_package.py`, `test_cli.py` and `tests/specs/mini-store-test.yaml`.
- The campaign store, binary and dossier; the calibration spec files; any `CODE_VERSIONS` bump.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: claude-sonnet-5-5, high

### Validation Plan
- Tests to add/update: the assertions of the files listed; no new test file.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_<name>.py'` for each changed file; `mimic_venv/bin/python3 -m black --check` and `-m isort --check-only` on the changed Python; `make tests-bench` delegated to a subagent with `./mimic` built (`make MODEL=sage16 SIMULATION=mini-millennium`) so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: record in `validation.md` the refusal-case and known-bad lists at the start and end, the cited-names script output and the two suite timings.

### Rollback Path
- Revert the slice's commit; the product and every stored artifact are untouched.

## Slice 39: Tests by class and key: emulator to report

### Intended Change
- Replace sentence assertions with the error class, the key at fault and the outcome, in two groups of test files under `bench/mimic-bench/tests/`. Group three, the emulator side: `test_multi_emulator.py`, `test_validation.py`, `test_training.py`, `test_sensitivity.py`. Group four, the analyses: `test_region.py`, `test_posterior.py`, `test_rescore.py`, `test_report.py`, and `test_compare.py` and `test_predict.py` if Slices 29 and 30 created them. It follows Slice 38's rule: a refusal is asserted as its class and key, directly or through the files' own helpers; this slice adds no helper.
- Keep, as the real contract: exit statuses, outcomes (nothing written, nothing run, the stored record's fields, the JSON the command wrote), and the few messages that are themselves the contract, as constants imported from the code, never retyped. A count line a command prints (`reused ..., run ...`) is asserted on the stored state it describes (the records, the manifest) except for one test per command that pins the printed line. Assertions on the rendered report or sensitivity Markdown (a heading, a caption, a table cell) read the structured file the command wrote (`sensitivity-*.json`, `region.json`, `posterior.json`) where it carries the same fact; those that check the document's own wording stay. Existing separate test methods may stay separate; a table with one named key per row is optional.
- Do not weaken a test. Every `test_known_bad_*` keeps failing for its stated cause; a refusal assertion without a key is not allowed, and no test method is merged away (the suite's test count does not change). Test names and classes that `docs/DEVELOPER-GUIDE.md`, `bench/mimic-bench/README.md` or `docs/USER-GUIDE.md` cite (for example `TestTransformContract` in `test_training.py`) keep their name and file.
- Remove the labels in these files: the constant `D4 = Thresholds(...)` of `test_validation.py` (about eleven uses; rename it to a descriptive name), "the plan's decision D1" and `D1:` in `test_region.py`, "its Slice 2 min-max" in `test_posterior.py`, and "the Campaign Manager's ruling on the citation form" in `test_report.py` (module docstring and the class docstring).
- Expected a net decrease in test lines; the reviewer flags a net increase.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] Every refusal case that exists in the group's files at the slice's start (counted by a script at the start and the list recorded in `validation.md`) still asserts the error class and the key or field at fault after the slice, directly or through the files' own helpers; a case that names no key is listed in `validation.md` with the outcome assertion that distinguishes its cause.
- [ ] Every known-bad control present at the slice's start (each `test_known_bad_*` method and each table row, listed at the start in `validation.md`) is still present at the end and still fails for its stated cause: it asserts the class and the key or the outcome that names that cause, not only that something raised.
- [ ] Every removed assertion is a literal-text assertion on a message, captured output or rendered document (the diff's removed assertions are listed by kind in `validation.md`); no `assertEqual` on an exit status, count, stored value or record field is removed.
- [ ] No test class or method name cited by the three documents is renamed, merged or removed (a throwaway script extracts the cited names, finds each in its file; output recorded).
- [ ] The suite's test count at the end equals the count at the slice's start (no test method is merged away), and the full `make tests-bench` wall time is within run-to-run noise of its value at the slice's start, measured as Slice 7 measures it (both recorded).
- [ ] The label grep `grep -nE '\bD[0-9]{1,2}\b|\bn[0-9]{2}[a-z]?\b|\bT[1-8]\b|finding [0-9]|design entry|PM.s|Campaign Manager|plan decision|plan.s decision|[Ss]lice [0-9]|docs/dev'` over the group's files prints nothing, except lines recorded as false matches.
- [ ] `make tests-bench` passes with `./mimic` built and no with-Mimic class skipped.
- Behaviour that must not change: the product code (only files under `bench/mimic-bench/tests/` change), `GOLDEN_OUTPUTS` and every recorded identity.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/tests/test_multi_emulator.py`
  - `bench/mimic-bench/tests/test_validation.py`
  - `bench/mimic-bench/tests/test_training.py`
  - `bench/mimic-bench/tests/test_sensitivity.py`
  - `bench/mimic-bench/tests/test_region.py`
  - `bench/mimic-bench/tests/test_posterior.py`
  - `bench/mimic-bench/tests/test_rescore.py`
  - `bench/mimic-bench/tests/test_report.py`
  - `bench/mimic-bench/tests/test_compare.py` (only if an earlier slice created it)
  - `bench/mimic-bench/tests/test_predict.py` (only if an earlier slice created it)
- Functions/classes/components allowed to change: test helpers and test methods of the files above.
- Tests allowed or expected to change: the assertions and helpers of the listed files; every existing known-bad control stays.

### Explicit Non-Goals
- Any product file, any message wording, any structured key on an error class, any new shared helper.
- The loader, store and capture tests (Slice 38) and the benchmark tests (Slice 40).
- `test_code_versions.py`, `test_second_packages.py`, `test_package.py`, `test_cli.py`.
- The campaign store, binary and dossier; the calibration spec files; any `CODE_VERSIONS` bump.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: claude-sonnet-5-5, high

### Validation Plan
- Tests to add/update: the assertions of the files listed; no new test file.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_<name>.py'` for each changed file; `mimic_venv/bin/python3 -m black --check` and `-m isort --check-only` on the changed Python; `make tests-bench` delegated to a subagent with `./mimic` built (`make MODEL=sage16 SIMULATION=mini-millennium`) so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: record in `validation.md` the refusal-case and known-bad lists at the start and end, the cited-names script output and the two suite timings.

### Rollback Path
- Revert the slice's commit; the product and every stored artifact are untouched.

## Slice 40: Tests by class and key: the benchmark modules

### Intended Change
- Replace sentence assertions with the error class, the key at fault and the outcome in the benchmark tests, and split `bench/mimic-bench/tests/test_benchmark.py` along the seams of the modules Slice 13 created. Files: `test_benchmark.py`, `test_polish.py`, `test_swarm.py`, `test_search.py` and `test_plant.py` (if Slices 31 to 33 created it). It follows Slice 38's rule: a refusal is asserted as its class and key, directly or through the files' own helpers; this slice adds no helper.
- The split, by the module each class tests (a class added by Slices 17 to 22 follows its module): `test_scoring.py` takes `ScoreCase`, `TestRunColumns`, `TestScore`, `TestWeightedScore`, `TestWeightedResiduals` and their helper functions; `test_check.py` takes `CheckCase`, `TestCheck`, `TestCheckWithoutRows`, `TestCheckCommand`; `test_agreement.py` takes `TestAgreement` and its helpers; `test_searches.py` takes `TestRunSearches` and `TestFailureReason`; `test_confirm.py` takes `TestCompareRuns`, `TestConfirmSummary`, `ConfirmCase` and `TestConfirm`. `test_benchmark.py` keeps `BenchmarkCase` and `write_region_directory` (the fixtures), `TestBenchmarkCommand`, `TestSearchControls` and `TestBenchmarkWithMimic`, which stays there because the README and the guide name it. A new file imports a fixture class from `test_benchmark` only if that class holds no test method (as `test_region.py` imports `StoreCase`), so no test runs twice. Each moved class is a pure move, then its assertions are rewritten; `mock.patch.object` targets name the module that looks the name up. `make tests-bench` finds the new files, since it discovers the directory.
- Keep, as the real contract: exit statuses, outcomes (nothing written, nothing run, the set's records, `benchmark.json`/`check.json`/`confirm-*.json` fields) and the few messages that are themselves the contract: a verdict line a decision defines (agreement, validation or plant verdicts print as one line and exit 0), stable prefixes, and constants imported from the code, never retyped. Existing separate test methods may stay separate; a table with one named key per row is optional (`TestBenchmarkCommand` has 32 tests at the starting commit).
- Do not weaken a test. Every `test_known_bad_*` keeps failing for its stated cause; a refusal assertion without a key is not allowed, and no test method is merged away (the suite's test count does not change). Test names and classes the documents cite (`TestBenchmarkWithMimic` in `test_benchmark.py`) keep their name and file.
- The starting inventory (the refusal cases, the known-bad controls and the test count) is taken at this slice's start, after Slice 5 deleted `TestObligations`, the format-2 tests and the Levenberg-Marquardt polish tests, so those are not counted.
- Remove the labels in these files (at the starting commit `test_benchmark.py` carries "PM decision D2" in a docstring).
- Expected a net decrease in test lines, plus about 90 lines of imports and module headers for the five new files; the reviewer flags a net increase beyond the headers.
- Standing requirements: lean (only the code and tests this acceptance needs; no speculative abstraction; no compatibility code for a format nothing wrote); tests assert the error class, the key or field at fault and the outcome, not sentences; `docs/STYLE-GUIDE.md`; no campaign label (a D, W, T or E number, "finding N", a node name) and no citation of `docs/dev/` in any text outside `docs/dev/`; black and isort at line length 100; Markdown not hard-wrapped.

### Acceptance Criteria
- [ ] Every refusal case that exists in the files of this slice at the slice's start (counted by a script at the start and the list recorded in `validation.md`) still asserts the error class and the key or field at fault after the slice, directly or through the files' own helpers; a case that names no key is listed in `validation.md` with the outcome assertion that distinguishes its cause.
- [ ] Every known-bad control present at the slice's start (each `test_known_bad_*` method and each table row, listed at the start in `validation.md`) is still present at the end and still fails for its stated cause: it asserts the class and the key or the outcome that names that cause, not only that something raised.
- [ ] The split is a move before it is a rewrite: before the assertion rewrite, the multiset of test method names over `test_benchmark.py` and the five new files equals the starting `test_benchmark.py`'s (recorded), and the suite's test count is unchanged by the move (no class runs twice).
- [ ] Every removed assertion is a literal-text assertion on a message or captured output (listed by kind in `validation.md`); no `assertEqual` on an exit status, count, stored value, hash or record field is removed; the `scoring_code_sha256` literal in `test_code_versions.py` is untouched and passes.
- [ ] `TestBenchmarkWithMimic` is still in `test_benchmark.py` and runs, not skipped, under `make tests-bench`; the suite's test count at the end equals the count at the slice's start (no test method is merged away), and the full `make tests-bench` wall time is within run-to-run noise of its value at the slice's start, measured as Slice 7 measures it (both recorded).
- [ ] No test class or method name cited by `docs/DEVELOPER-GUIDE.md`, `bench/mimic-bench/README.md` or `docs/USER-GUIDE.md` is renamed, merged, removed or moved out of its cited file (a throwaway script checks; output recorded).
- [ ] The label grep `grep -nE '\bD[0-9]{1,2}\b|\bn[0-9]{2}[a-z]?\b|\bT[1-8]\b|finding [0-9]|design entry|PM.s|Campaign Manager|plan decision|[Ss]lice [0-9]|docs/dev'` over the files prints nothing, except lines recorded as false matches.
- [ ] `make tests-bench` passes with `./mimic` built and no with-Mimic class skipped.
- Behaviour that must not change: the product code (only files under `bench/mimic-bench/tests/` change), `benchmark.json` bytes, hashes and set names.

### Authorized Surface
- Files allowed to change:
  - `bench/mimic-bench/tests/test_benchmark.py`
  - `bench/mimic-bench/tests/test_scoring.py` (new file)
  - `bench/mimic-bench/tests/test_check.py` (new file)
  - `bench/mimic-bench/tests/test_agreement.py` (new file)
  - `bench/mimic-bench/tests/test_searches.py` (new file)
  - `bench/mimic-bench/tests/test_confirm.py` (new file)
  - `bench/mimic-bench/tests/test_polish.py`
  - `bench/mimic-bench/tests/test_swarm.py`
  - `bench/mimic-bench/tests/test_search.py`
  - `bench/mimic-bench/tests/test_plant.py` (only if an earlier slice created it)
- Functions/classes/components allowed to change: the test classes, helpers and imports of the files above; no product code and no new helper in `tests/common.py`.
- Tests allowed or expected to change: every test of the listed files is moved or rewritten; every known-bad control stays.

### Explicit Non-Goals
- Any product file, any message wording, any structured key on an error class, any new shared helper.
- The tests of the other groups (Slices 38, 39), `test_code_versions.py`, `test_second_packages.py`.
- Documentation: the README and guide name only `TestBenchmarkWithMimic`, which does not move.
- The campaign store, binary and dossier; the calibration spec files; any `CODE_VERSIONS` bump.

### Risk Flags
- Risky surfaces touched: none
- Approval needed before implementation: no
- Difficulty: moderate
- Recommended Developer: claude-sonnet-5-5, high

### Validation Plan
- Tests to add/update: the five new test files (moved classes) and the assertions of the files listed.
- Commands to run: `mimic_venv/bin/python3 -m unittest discover -s bench/mimic-bench/tests -p 'test_<name>.py'` for each of `benchmark`, `scoring`, `check`, `agreement`, `searches`, `confirm`, `polish`, `swarm`, `search`; `mimic_venv/bin/python3 -m black --check` and `-m isort --check-only` on the changed Python; `make tests-bench` delegated to a subagent with `./mimic` built (`make MODEL=sage16 SIMULATION=mini-millennium`) so no with-Mimic class skips.
- Lint (differential, via the `lint` skill): required
- Manual checks: record in `validation.md` the method-name multiset before and after the move, the refusal-case and known-bad lists at the start and end, the cited-names script output and the two suite timings.

### Rollback Path
- Revert the slice's commit; the product and every stored artifact are untouched.

---

## Next Chat Prompts

Mode B is recommended: forty slices, most of them elevated, and an external audit trail is wanted. A Mode B run needs the preconditions above met first. If the owner wants an Apple-sandbox policy on the run, add the `Sandbox policy (optional, macOS)` line from `project-manager`'s launcher with its path.

### Mode A — Human-managed plan

```md
Plan file: /Users/dcroton/Local/git-repos/mimic/docs/dev/BENCH-PROGRAMME-PLAN-2.md
Scope: all remaining slices, in plan order
Supervision: checkpointed — I am present: ask me before coding an approval-flagged slice and before each commit
Reviewers (optional): drift auditor claude claude-sonnet-5-5 high; code reviewers codex gpt-6.2-sol high, claude claude-fable-5-2 high

Read the full plan file first. If a slice or batch receipt in scope is incomplete or the plan state is unclear, stop and tell me before coding.

Work on the branch `bench/programme` in /Users/dcroton/Local/git-repos/mimic (equal to main at the first plan's merge; the plan's preconditions must hold first, so check them and tell me if any does not).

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
Plan file: /Users/dcroton/Local/git-repos/mimic/docs/dev/BENCH-PROGRAMME-PLAN-2.md
Repo: /Users/dcroton/Local/git-repos/mimic
Developer: per plan (each slice's Recommended Developer line: claude claude-opus-5-5, claude-sonnet-5-5 or claude-haiku-5-5, with the stated effort)
Drift auditor: opencode opencode-go/deepseek-v4.1-flash max
Code reviewers: codex gpt-6.2-sol high; claude claude-opus-5-5 high (claude claude-fable-5-2 high in place of Opus for difficult or critical work: every slice rated `Difficulty: hard` or marked `Independent audit required: yes`, which is Slices 9, 12, 15, 16, 17, 25, 27 and 33)
Fallback reviewer (optional): opencode opencode-go/deepseek-v4.1-flash max
Run tag (optional): bench-programme-2
Use the project-manager skill. You are the PM: the accountable supervisor of this run. You never write slice code.

Review protocol: commission the two code reviewers in parallel, staggering their starts, and verify each finding independently against the repository before acting on it; wait for every review to finish before steering. Iterate with the panel until no serious findings remain, but keep follow-up reviews tight and focused on the change since the last round. Be sensitive to findings that would introduce bloat, over-testing or low-value work, and decline them with a recorded reason. Everything must be aligned with `docs/VISION.md`, the bench's vision (`bench/mimic-bench/VISION.md`) and `docs/STYLE-GUIDE.md`.

Handoff: HANDOFF.md in the repo root, git-ignored (add it to .git/info/exclude if it is not; a campaign child's is already excluded), is the sole entry point for a restart and for my post-run review. Create it after init and update it after every slice decision and before any stop with: run identity (never the token), seats, branch, commit authorisation, review protocol, slice log, plan decisions, residuals and follow-ups, and PM lessons.

Starting the run: keep exactly one of the two mode paragraphs below and delete the other. Either way, `init` takes full model ids, efforts where the harness supports them, the run tag, your own model and effort as `--pm-model` and, when a sandbox policy is given, `--sandbox <path>`; set `PM_TMUX_SOCKET` exactly as the `export PM_TMUX_SOCKET=…` line init prints, for every later command of the run.

Human present (the default):
- If HANDOFF.md names an unfinished run of this plan, read it fully and resume that run (I will supply the token). Otherwise prepare, then confirm with me once:
  - Read the whole plan, run check-plan with repo context, and check that the repo still matches what the plan assumes, including each numbered precondition under "Context and Preconditions". Init freezes the plan, so raise any drift or warning now.
  - Require a clean worktree with the plan committed. The branch is `bench/programme` (equal to main at the first plan's merge, `6cd70cd3`, plus this plan's commit); confirm it is checked out.
  - Confirm: plan read, check-plan result, seats, branch, first slice, any approval-flagged slices (none in this plan), my standing authorisation for Developers to commit each slice on `bench/programme` (never to push or merge), and, when the Developer's harness asks for directory trust per worktree, my permission to add the repo's trust entry yourself (project-manager's references/sandbox.md *Troubleshooting*).
- After my go-ahead, run init. Give me the run id and token, then begin.

Per slice, in plan order:
1. start-slice with the Developer seat's model and effort. Wait with one long background `observe --wait`; never poll.
2. Run finalize, then your own checks: pane, diff, validation output, full test suite for a slice that changes code or tests (`make tests-bench`, delegated to a subagent that returns a pass/fail summary, with `./mimic` built so no with-Mimic class skips; every slice of this plan changes code or tests, so every slice runs it), lint, differential code-health if the structure changed, and a style-guide audit (the project's guide, otherwise the baseline). Treat newly introduced, in-contract style deviations as cleanup to steer.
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
- the hand-over to the owner's review and simplification pass and to phases G and H of section 13 in `docs/dev/CALIBRATION-CAMPAIGN-REVIEW.md`
```
