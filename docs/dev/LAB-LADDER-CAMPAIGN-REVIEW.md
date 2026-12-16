# Lab-Ladder Campaign: Post-Campaign Review

**Purpose:** The record of the post-campaign review of the campaign `lab-ladder` (Result 2 of [`MIMIC-PAPER-RESULTS-PLAN.md`](MIMIC-PAPER-RESULTS-PLAN.md)): whether it met its goals, the correctness, quality and value of what it delivered, an assessment of every decision made during the run and of the Campaign Manager's notes, and what to do next, including what to remove.
**Status:** Review complete, 2026-12-16, and its recommendations carried out the same day on the owner's instruction (*What Was Done*, below). Sections 1 to 10 are the review as written before that work, with one correction marked in place (finding 12); they say what was found, and *What Was Done* says what became of it.
**Scope:** The dossier `~/Local/git-repos/campaigns/lab-ladder` (signed off at `8932fa0`, D10); its product on `integration/lab-ladder` at `a69f8742` against the base `ca397a21` (74 files, +20,059, all under `experiments/lab-ladder/`); the Campaign Manager's notes (`work.md` *For the post-campaign review*, `evidence.md` E1–E12, `retrospective.md`); the decisions `decisions.md` D1–D10 and those made below it in plans, launchers and handoffs; and what the campaign left on disk and in git.
**Method:** the `code-review` skill, with `code-simplifier` and `code-health` as the secondary pass. I read the brief, decisions, evidence, work record, findings, retrospective and platform notes, and `ladder.yaml`, `ladder_tables.py`, `reduce.py`, `generate.py`, `SCHEMA.md` and the README in full. Four independent reviewers each read one part in full with its tests and probed it: the verdict functions (`checks.py`), the driver and the one command (`drive.py`, `ladder.py`), the plotting script and all figures (`plot.py`), and the dossier's records below the top level (plans, plan reviews, handoffs, five audit rounds, readers, attacks, value map). I verified every finding of theirs that is reported here. I also re-ran the gates and recomputed table values from the raw output with a script of my own (section 4).

---

## What Was Done (2026-12-16)

The owner read the review and asked for all of it to be addressed. Implementation was delegated to lower-powered agents (Sonnet, and Opus for the driver), each change was verified here, and the external panel (Claude Opus high and Codex gpt-6.2-sol high, through the `orchestrator` skill) reviewed the Mimic branch and the toolkit change over two rounds each.

| Recommendation (section 9) | Outcome |
|---|---|
| A. Stop the processes, clear the scratch, tag and push | Done. Both processes stopped; about 91 GB trashed (the workspace's four scratch directories and the repeated runs' output); 86 stale trust entries removed from `~/.claude.json`, lab-ladder's 12 among them (21 older ones that hold more than the trust flag were left); `lab-ladder/frozen` tagged at `a69f8742` and pushed; the node branches tagged under `archive/lab-ladder/<node>` and deleted, as was done for `calibration`. |
| A3. The pathway documents | Done: [`MIMIC-DEVELOPMENT-PATHWAY.md`](MIMIC-DEVELOPMENT-PATHWAY.md), [`MIMIC-PAPER-RESULTS-PLAN.md`](MIMIC-PAPER-RESULTS-PLAN.md) and [`MIMIC-BACKLOG.md`](MIMIC-BACKLOG.md). Step 3a is unblocked. |
| B. Correct the record | Done: section 10 of the dossier's `findings.md`, *Corrections after sign-off*, with `findings/centrals_vs_baryon_line.py` and its output as the receipt for finding 2. |
| C. The fix list on the branch | Done, in three commits on `integration/lab-ladder` (`3ebae314`, `0910e958`, `3de5dede`): findings 3, 4, 6 to 11, 13, 14 and 17. The suite grew from 487 to 584 tests. For the committed ladder every table and every drawn value is unchanged. |
| D. Mimic itself | Done in `13e1801b`: the `compiler` field (finding 15), the orphan note in the User Guide and the `sage26` README, and, with it measured, the dynamic scheme's behaviour in the `sage26` README. The substep statistics are in the backlog. |
| E. Merge to `main` | Done by pull request #21 (`39dc466b`), with `make tests-ladder` in CI (its first run on Linux passed) and the entries in `AGENTS.md`, the guides, the changelog and four skills. |
| F. Before the v1.1.2 re-run | Recorded in step 3a of the results plan, not done: the ladder is revised when the re-run is planned. |
| G. The paper's figures | Not done here, by choice: the paper workspace is the `paper` skill's, and the `sage26` half of the figures is redrawn after the port. Recorded in the results plan under *Result 2* with the list of section 6. |
| H. The toolkit | Done in ai-agent-coder `8bad9f5` (the held ledger entry) and `830540d`: a review with no verdict is a failed review, `stop-child` lists surviving processes, and the contract sentences. |

**The time-step explanation is now a measurement** (finding 5; section 8, E9 and E10). An instrumented build at `6dd30afe` counted the substeps the dynamic scheme gave every FoF group under the shipped `sage26` settings, with the code's own selection and dynamical time: on the whole of mini-Millennium, Millennium tree files 0 to 15 and mini-Uchuu tree files 0 to 3, no group evolved over one snapshot spacing got more than the floor of 10 (largest request 8, 8 and 9, of 1.35, 20.7 and 40.2 million groups); 6,086 of 16,632 and 97,475 of 262,556 groups linked across two snapshots did, with at most 14; those mini-Uchuu files hold no such link. Controls: a fixed-scheme run evaluated no group; a floor of 1 showed the request varying from 1 to 8; the instrumented output was byte-equal to an uninstrumented build's. Evidence: `archive/lab-ladder-review-2026-12-16/substep-census/`.

**What the panel changed.** Its findings were real and are worth reading for the next piece of tooling written this way (reports under `/Volumes/Internal/results/lab-ladder-campaign/orchestrator/review-mimic-*` and `review-toolkit-*`).

- *On the Mimic branch:* the first fixes had regressed `concurrent_max` (sampling missed a neighbour that started and ended between two samples; the driver's own tracker is back and the record is the larger of the two); the build lock did not outlive a killed driver (make now holds it); the reducer's empty-rung rule counted a switch rung, and the plotter still hard-coded the name (one derivation in `generate.py` now serves both); the budget figure's caption said curves coincide where points are merely equal. The confirmation round then found two hazards the fixes had made: a re-hash of the executable after a run could fail a valid run when another invocation rebuilt its pair (the check now happens as Mimic starts), and the process start time used to detect a reused pid depended on the time zone (read in UTC now, with two seconds of tolerance). I settled the second round by rule and verified it by reading and tests, without a third round.
- *On the toolkit:* the first verdict parser was replaced after the panel showed it rejecting complete reviews; the second version rejected seven complete historical reports that were wrapped in a Markdown fence. The principle adopted is that a false rejection costs more than a false acceptance. I ran the final check over all 1,411 distinct archived slice-review reports of every campaign: it rejects 23, all empty or cut short (the largest 3,217 bytes), and no complete one.

**Corrections to this review.** Finding 12 said a unit test's stand-in could wait for ever. That was wrong for the delivered code (the wait is bounded at 10 seconds); the two processes came from a draft inside the node's sandbox. Corrected in place; the lesson went to the toolkit.

**Left for the owner.**

1. **The port's brief must settle a coupling this merge creates.** The ladder's 56 committed run files are generated from the shipped run files, and `make tests-ladder`, now in CI, compares them byte for byte. The port will change `sage26`'s run files, so CI fails until `python experiments/lab-ladder/generate.py` is run and committed. The brief should allow `experiments/lab-ladder/runfiles/` (results plan, step 3a).
2. **A partial re-run is not cheap.** The driver refuses a complete run made by another executable, and any commit to tracked source makes every build stale, so re-running only the `sage26` rungs after the port needs a fresh work directory or all 54 runs (backlog).
3. **`same-content` treats the `compiler` field as content**, so a run made after `13e1801b` differs from one made before on that field. It is surfaced, which is defensible; whether to allow it by form is in the backlog as a decision.
4. **One toolkit test fails on this machine before and after the change**: `TestSandboxedChild.test_the_toolkits_boundary_probe_passes_inside_a_sandboxed_child` needs a writable `/tmp/claude`, which is absent here. Not investigated.
5. **The LaCie's trash holds the 91 GB** until it is emptied.
6. **Result 2 is not yet in the paper workspace**; taking it in, with the two corrections, is the next step there.

---

## Executive Summary

**The campaign met its goal, and its numbers are right.** All seven targets are met (T5 (d) under the owner's ruling D8). The data product is sound: I recomputed the stellar mass function, the cosmic densities, the type counts and stellar-to-halo quantiles of two whole-box runs from the raw output with an independent script, and every value equals the product's (all 80 mass-function bins, densities to the last or second-last bit). The 487 unit tests pass, formatting and the documentation check pass, nothing outside `experiments/lab-ladder/` changed, and the branch merges cleanly into `main`. **Verdict: PASS WITH RISKS.** There is no P0 or P1.

**What needs attention, in order of consequence:**

1. **Two statements in the findings report should be corrected before anything is quoted from it.** (a) The join between the packages is described as "`sage26` with its newer physics off", but the join rung also differs from `sage16`'s last rung in two shipped parameter values (`FeedbackReheatingEpsilon` 3.0 against 2.9, `ReIncorporationFactor` 0.15 against 0.19), which the report never says; the 6 to 8 per cent lower stellar density and the thinner massive end are therefore code and parameters together. (b) The excess of the star formation rung over the baryon line, twice marked "not explained", **is explained by the product's own tables**: it is satellites in subhalos (`Type` 1), which the mass function counts and the `Type` 0 line does not. With centrals alone, no bin of any rung in any box lies above the line.
2. **The one command will fail at its `reduce` step, after every run, as soon as a rung is added the way the README says** (`ladder.yaml` only): the reducer carries its own hard-coded list of rungs. The planned re-run after the SAGE26 v1.1.2 port, "with a rung for each new switch", walks straight into this.
3. **The toolchain lesson is real and has a second half the campaign did not find.** No build record holds a compiler or linker version (known). Mimic's own run metadata does have a `compiler` field, and it is wrong on every Mac: `src/util/version.c` tests `__GNUC__` before `__clang__`, so every clang build records `gcc 4.2.1`. That is a pre-existing core defect, in the committed test baselines too.
4. **Two processes from node n3-checks ran from 15 December 19:40 until this review stopped them** (PIDs 41001 and 41004): a unit test's stand-in step waiting for a file, orphaned when its test runner was killed inside the node's sandbox. The delivered test bounds that wait at 10 seconds, so they came from a draft during the node; the lesson is the toolkit's (`stop-child` should report survivors), not the product's.
5. **A handful of P2s in the driver and checks**, none of which touched a value of record: the count of runs "beside" is per driver process (the two repeated runs record 0 while they ran side by side); the build record reads git after `make`, not before; no lock on the shared build tree; `same-content` passes when there is nothing to compare; no verdict checks that a run file's tree-file range is the whole box (the reducer does).
6. **The figures are what the brief asked for, first looks, and are not paper figures.** Units, scalings and the no-statistic rule are right. Layout, labels, colours, coincident curves and the stellar-to-halo axes all need work, and the plotting script is about twice the size it needs to be. They should be redrawn from the tables for the paper, not polished in place.

**On the decisions:** all ten recorded decisions were sound. The ladder (D6) is a good ladder with two weak rungs: `sage26-02-structure` changes no table by construction, and `sage26-01-classic` changes none on mini-Uchuu; together with the join they give three coincident curves that the figures do not mark. The linker ruling (D8) was right, and the clause it settled was over-specified in the brief: three nodes and three audit rounds went on comparing executables when the outputs already agreed in content.

**On process:** the independent auditor on another model was the campaign's most valuable control (31 findings, all upheld). All 47 plan-review rounds used one seat on the Campaign Manager's model family, and none caught an instrument flaw; every blocking finding came from the other model. That, more than anything in the retrospective, is the change to make for the next campaign.

**Recommended next:** stop the two processes and clear about 91 GB of scratch (section 10); record the two corrections where the dossier is read (section 9, B); fix the short list of code items on the branch in one small plan; then merge to `main` behind a pull request, as `calibration` was, so that the paper's "one command" lives in the released repository. Revise the ladder before the v1.1.2 re-run.

---

## 1. Authorization Status

- **Check performed:** the campaign's own. Each change node ran under a frozen policy that the Campaign Manager compared with its plan at acceptance, T6 was measured by the final evidence node, and the auditor re-ran the diff each round. I re-ran it: `git diff --name-only ca397a21 integration/lab-ladder` lists 74 paths, every one under `experiments/lab-ladder/`.
- **Notes:** no drift audit is owed. `main` has moved by two documentation commits since the base and the branch merges cleanly (`git merge-tree`).

## 2. The Brief's Goals, Target by Target

| Target | Verdict | Notes |
|---|---|---|
| T1 The ladder | Met | D6 was recorded 21 seconds before n6-boxes launched (10:53:02Z against 10:53:23Z): before the first run of record, as required, and with no margin. The choices are assessed in section 7. |
| T2 The runs | Met | 56 runs, 73 of 73 verdicts. The content control of a last rung against its shipped run file exists on mini-Millennium only, as the brief allows. Two verdict functions can pass vacuously on inputs this campaign did not give them (findings 8 and 9). |
| T3 The data product | Met | 284 tables, schema, records. Independently recomputed for two whole-box runs (section 4). Units and h scalings are right, including the observed mass function's conversion. |
| T4 Figures | Met as first looks | Drawn from the tables alone; every axis states quantity, units and h. Not paper-ready (section 6), and the dossier's `figures/captions.md` is no longer what the script writes (finding 6). |
| T5 One command | Met, (d) under D8 | (a) to (c) are clean. (d) cost three nodes and a ruling (section 7). The command has a latent failure when a rung is added (finding 3). |
| T6 Mimic otherwise unchanged | Met | Verified here. |
| T7 Findings and cost | Met, with two corrections owed | Numbers are right (five audit rounds, and my own spot checks of the headline figures). Two explanations are wrong or incomplete (findings 1 and 2). |

**The goal itself**, a demonstration of Mimic as a framework to build with, is met and is the campaign's best result: 18 configurations and 12 distinct pipelines were accepted at startup as first written, each run recorded enough about itself to be checked exactly against its run file, and two packages on the same trees matched galaxy for galaxy by identifier.

## 3. Findings

Severity is the `code-review` skill's. Nothing is P0 or P1. Paths are relative to `experiments/lab-ladder/` on `integration/lab-ladder` unless they begin with the dossier's `findings.md`, `figures/`, `validation/` or `nodes/`.

### The results and the report

1. **[P2] `findings.md:9`, `:101` — the join is described as newer physics off, and two parameter differences are not stated.** `runfiles/*/sage16-10-radio-mode.yaml` and `runfiles/*/sage26-00-join.yaml` share 15 parameters; two differ: `FeedbackReheatingEpsilon` 3.0 and 2.9, `ReIncorporationFactor` 0.15 and 0.19. The brief's rule (shipped values, nothing recalibrated) makes this correct as run, and `inputs/platform-notes.md` item 22 says so, but the report's reader is told only that the join is "`sage26` with its newer physics off, at `sage16`'s time step". The join's differences (stellar density lower by 6 to 8 per cent, ratio 0.04 in the 10^11.5 bin on mini-Uchuu) cannot be attributed to the package's code alone. **Fix:** state it wherever the join is described; if the paper wants the code difference by itself, one more join run per box with `sage16`'s two values separates them (about 1.3 and 2.1 hours on the whole boxes, seconds on mini-Millennium).

2. **[P2] `findings.md:78`, `:246`; `evidence.md` E11 — the "unexplained" excess over the baryon line is satellites.** The line counts `Type` 0 halos; the mass function, with orphans left out, still counts `Type` 1 galaxies, which have no place in the line. From `smf.csv`'s `count_type_0` against `baryon_hmf.csv`'s `count`, at z = 0, from the line's peak upwards: with every galaxy the star formation rung is above the line in 13 to 16 bins per box (up to 2.53 times); without orphans in 6 bins (up to 1.14, 1.14 and 1.25 times), which is the report's remainder; **with centrals alone in none, in any rung, in any box.** E11's own uncertainty line records that `Type` 1 was kept and did not follow it through. **Fix:** correct the sentence, and compare like with like in the figure (draw the centrals' mass function against the line, or say in the caption what each counts). This is the same habit the retrospective names, an explanation checked less than a number, and here the check was three lines against tables already in the product.

3. **[P2] `reduce.py:37-65`, `:174`; `README.md` ("To add a rung, add it to `ladder.yaml`") — the reducer has its own list of boxes and rungs.** `generate.py`, `drive.py`, `ladder.py`, `checks.py` and `plot.py` read `ladder.yaml`; `reduce.py` hard-codes `BOXES`, `RUNGS`, `EMPTY_RUNG` and `JOIN_RUNGS`, and `read_ladder_run` refuses any directory not in them. Nothing ties the two (the tests copy the list a second and third time, `tests/test_reduce.py:41`, `tests/test_ladder.py:59`). A rung added as documented is generated, built, run and verified, and then the `reduce` step refuses the whole product. **Reachability:** the README's own instruction; step 3a of the results plan intends exactly this. **Fix:** read the lists from `ladder.yaml` (mark the empty and join rungs there), and have `ladder.py`'s plan fail before the first run when the reducer would refuse.

4. **[P3] `findings.md` section 2; `figures/captions.md` — three `sage26` curves coincide and the figures do not say so.** `sage26-01-classic` and `sage26-02-structure` are byte-identical in every table of every box, and the join nearly so, so in each `sage26` panel two legend entries have no visible curve. The report says it in its text; no caption or legend does. See section 7 on whether these should be rungs at all.

5. **[P3] The time-step explanation was narrowed four times and never tested** (audit 1.6, 2.5, 3.4, 4.3; the challenger's census with the code's own selection was declined as further work). As worded now it claims little and is acceptable. It is worth one cheap test, because it is a statement about the shipped `sage26` package and not only about this ladder (section 8, E9 and E10).

6. **[P2] `plot.py:764-786`; `tests/test_plot.py:519-526`; `figures/captions.md:161`, `:310` — the baryon line is never counted as outside the axes, a test requires that, and the dossier's captions were then edited by hand.** The module's own description says every value outside an axis is listed. The line's far end (6 bins in each whole box at z = 0) is not, and `test_baryon_line_past_the_limits_gives_no_warning` locks the omission in. The Campaign Manager added the two notes by hand, so `figures/captions.md` is not what the one command produces (the 24 image files are: all byte-identical on a re-draw). **Fix:** count it, invert the test, re-draw, drop the hand edits.

### The product's code

7. **[P2] `drive.py:288-346`; `ladder.py:245-277` — a build record holds no toolchain, and a build is kept across a toolchain change.** `build.json` has the commit, the `make` arguments and the executable's digest. It has no compiler, linker, SDK, HDF5 or libyaml version, no effective `CC` or `EXTRA_CFLAGS` (the Makefile takes both from the environment), and no host. The keep rule looks only at the source diff. This is E12's lesson; the fix is in the driver. Finding 15 is the other half.

8. **[P2] `checks.py:1627-1691` — `same_content` passes when there is nothing to compare.** Two outputs holding no HDF5 file give `pass`, with or without `--control` (demonstrated by probe). Inside the one command `verify-run` has already run on both; the README offers `same-content` by itself for a run made again, which is T5 (d)'s use. `same_bytes` already refuses this case (the value map's gap 3); its sibling was not given the same guard. **Fix:** `error` when no galaxy rows were compared.

9. **[P2, mitigated] `checks.py:418-428`, `:764` — no verdict checks that a run file's tree-file range is the whole box.** `verify_run` measures "every tree file read" against the run file's own range, `last_rung_is_shipped` sets the range aside as the rung's own, and `one_group_apart` compares rungs with each other. A generator that narrowed every range would pass all 73 verdicts (demonstrated on a stand-in). The reducer closes it (`ladder_tables.py:278-287` refuses a run whose range differs from the simulation package's), so nothing wrong could have reached a table, and the committed run files state 0 to 511, 0 to 127 and 0 to 7. T2 names those ranges, and the check belongs in a verdict. **Fix:** require the range to equal `simulation_info.yaml`'s in `verify_run`.

10. **[P2] `drive.py:524-543` — "runs beside" counts the threads of one driver process.** The two runs the final node repeated started in the same second under two drivers and overlapped for 1.4 hours; both records say `concurrent_at_start` 0 and `concurrent_max` 0 (`validation/n7-final/artifacts/records/`). The 54 runs of record went through one driver, so `run_costs.csv` is right. The brief asked for this number with every run. **Fix:** count across the work directory, or name the field for what it is.

11. **[P2] `drive.py:333` — git state is read after `make`, not before.** A commit or checkout during a build is recorded as the build's source with `tracked_files_modified` false, and the build is then kept (demonstrated on a scratch repository). **Fix:** read before and after and fail the build when they differ. With it: **`drive.py:288-348` has no lock on the shared build tree** (`make clean`, `make` and the copy of `./mimic` run in the repository root), so two `build` invocations in one checkout can mix objects; and `drive.py:178-187` and `ladder.py:259-277` apply two different rules for "modified".

12. **[Toolkit, not the product; corrected 2026-12-16] Two processes outlived node n3-checks by 22 hours.** PIDs 41001 and 41004 were a `ladder.py` and its stand-in `generate.py` step, started at 19:40 on 15 December inside the node's sandbox by a draft of `test_output_is_shown_as_it_comes`, and orphaned when their test runner was killed. `ladder.py` gives each step its own session (`ladder.py:550-558`), so a test's cleanup cannot reach a step. As first written this finding said the stand-in's wait has no deadline; that is wrong for the delivered code: at the frozen head the stand-in exits after 10 seconds (`tests/test_ladder.py:93-96`), and every other wait in that file is bounded (the fix agent checked each; `tests/test_drive.py`'s longest is a 600-second sleep). My own full run of the suite left nothing behind. What remains is the toolkit's: `stop-child` removed the worktree and the sandbox directory and did not notice two live processes whose command lines named both.

13. **[P3] Smaller items in the driver**, none reached in this campaign: no free-disk check before a node of runs (a full disk is found hours in); hashing in `finally` cannot be interrupted (397 s for one Millennium run); `run.json` has no pid or host, so `status` cannot tell a live run from one whose driver was killed; a log without the peak-memory line still gives `complete` with `null` and no warning; `write_manifest` does not fsync where `write_json_atomic` does; `check-runs` re-hashes every manifest serially on every invocation (about 1.1 TB) and ignores `--jobs`; a driver refusal passes through `ladder.py` with the exit status reserved for a refusal before the first step.

14. **[P3] Smaller items in the checks and the one command**: `one_group_apart` passes a rung that changes nothing (`checks.py:909-981`); the empty-rung check is scheduled by what a run file contains and not by the ladder's named empty rung, so it disappears, not fails, if that run file gains a module (`ladder.py:285-293`; `one_group_apart` would still fail it); `same_record` accepts any value for `executable_sha256` and four measurement fields, wider than T5's list, and its docstring should say so (`checks.py:1791-1806`); seven of its fields are compared for equality with no known-bad control, the flaw `findings.md` already lists.

### Mimic itself (pre-existing; surfaced by this campaign)

15. **[P2, pre-existing] `src/util/version.c:93-101` — the `compiler` recorded in every run's metadata is `gcc 4.2.1` under clang.** `get_compiler_info` tests `#ifdef __GNUC__` first; clang defines `__GNUC__` 4, `__GNUC_MINOR__` 2, `__GNUC_PATCHLEVEL__` 1 for compatibility, so the `__clang__` branch is never reached. `metadata/version_info.json` of the runs of record (15 December) and of the repeats (16 December, after the Xcode update) both say `gcc 4.2.1`, as do the committed baselines under `tests/data/output/`. A correct field would have settled E12's open point, whether the compiler changed with the linker. **Fix:** test `__clang__` first and record the full version string; a small change to core, outside this campaign's allowed paths, for the backlog.

16. **[Note] Two platform behaviours deserve a sentence in the guides**, each found by the campaign and recorded only in its dossier: a pipeline without the merger module keeps every orphan in its output (E3; more than twice the galaxies at z = 0), which belongs beside "Disable a module" in the User Guide; and `sage26`'s shipped dynamic scheme (10 per dynamical time, floor 10, ceiling 30) asks for more than its floor only on tree links that skip a snapshot, so on mini-Uchuu it is the fixed scheme (E9, E10), which belongs in `models/sage26/README.md` once tested (section 8).

### Style, against `docs/STYLE-GUIDE.md`

17. **[P3]** `ladder_tables.py:342-343`: the docstring says only the named members of a record are read from disk; whole records are read (the flaw `findings.md` lists; it is why 18 reducers on one disk crawled). `ladder_tables.py:72-73` and `SCHEMA.md` cite line numbers of `models/sage16/plots/figures/stellar_mass_function.py`, which go stale with the next edit there: name the function. `plot.py:152-158` documents the axis limits by values of "the runs of record", and `README.md:44` sends the reader to "the campaign's records", which no clone holds; `tests/test_plot.py:665` narrates history. `plot.py:219` (`Refusal`) is dead. `drive.py` uses the private `generate._with_input_range`, which n1's handoff said to make public. Otherwise the code is clean of campaign labels, and the README and schema read well for a stranger.

### The dossier's records

18. **[P3] Stale lines left by late fixes**, for the record only, since the dossier is signed off: `validation/n7-final/receipt.md:11` ends mid-claim after the round-5 edit; the header of `findings/off_axis.txt` still says the captions do not list the baryon line; `work.md` gives n8 and n9 as "receipt pass" while both receipts are headed as superseded; the docstring of `nodes/n10-same/objects.py` still says each object's header is compared and does not name the optimization hints it skips; `nodes/n10-same/run.sh` keeps the template's "replace the REPLACE_ values" header; all twelve `validation/*/status.txt` are empty. The three round-5 corrections that were not audited again are right: I read `direct_check.py`, E12 and `findings.md:252` against what the auditor asked.

### Contract observations

- **T5 (d) asked for more than the goal needed.** "A digest of a file differing only in these" made the executables themselves an object of proof in a campaign the brief calls a demonstration to be kept light. The outputs agreed in content from the first repeat. The clause could not be checked by form, and checking it by substance took n8, n9, n10, two attacks and three audit rounds. The next brief should compare outputs by content, record the toolchain, and hold it fixed for the campaign's length.
- **"Each run's wall time and peak memory as recorded" and "how many others ran beside it"** left the recorder unspecified; the driver's per-process count (finding 10) met the letter for the runs of record and not for the repeats.

## 4. What I Verified Independently

| Check | Result |
|---|---|
| Unit suite, `python -m unittest discover -s experiments/lab-ladder/tests` | 487 tests, OK, 166 s; no process left behind |
| `black --check`, `isort --check` on `experiments/lab-ladder` | clean |
| `scripts/check_docs.py` in the integration checkout | passes |
| T6, and a trial merge into `main` | 74 paths, all under `experiments/lab-ladder/`; merge is clean |
| Dossier copies (`product/SCHEMA.md`, `findings/product-files/*`) against the branch | byte-identical |
| Millennium `sage16-10-radio-mode`, z = 0, from the 512 raw files with my own script (log-space binning, not the reducer's) | 17,924,110 galaxies by type; stellar and star-formation densities; all 80 mass-function counts; the count at 10^12 Msun/h and above (5); stellar-to-halo counts, medians and 16th percentiles in two bins: all equal to the product |
| mini-Uchuu `sage26-03-cgm`, z = 0, from the 128 raw files | the same quantities, all equal (36 galaxies at 10^12 and above) |
| Headline percentages of `findings.md` against `density.csv` | reproduce |
| Figures | re-drawn by the plot reviewer: all 24 image files byte-identical; captions differ only in the two hand edits |
| The observed mass function's conversion | agrees with `observations/baldry2008_smf.yaml` and the shipped figure's conversion |

The reducer's controls (`tests/test_ladder_tables.py`) are the best tests in the product: one small catalogue reduced by hand, a fault planted per function, and accounting identities that tie the tables to each other.

## 5. Quality and Simplification (secondary pass)

**Size.** 7,214 lines of Python and 8,784 of tests for a ladder of 18 run files. The reducer and generator are proportionate (1,300 and 690 lines for the instruments and a text-preserving run-file writer). The weight is in refusing and resuming: `drive.py`, `ladder.py` and their tests are about 4,200 lines, most of it state handling for interrupted builds and runs. That was the right call for runs that take four hours, and it is more than a first reader expects of an experiment directory.

**`code-health`, differential against the base** (Python fully covered; no cycles; no new cross-package dependency except the import of `observations/mimic_observations.py`): the complexity tail is `drive.execute` (34), `ladder.make_plan` (28), `checks.one_group_apart` (26), `generate.resolve_claims` (22) and `checks.same_content` (19). I read each: all are long sequences of independent refusals, and splitting them would hide the order of the checks. No change justified. The duplication it found that matters is finding 3 (the rung list, three times).

**Simplification candidates, behaviour unchanged:**

- `plot.py` (1,465 lines) can be about 700 to 800: the rung-curve loop is written three times (`:904-1072`), `read_baryon_hmf` repeats `_binned`, the observed series' outside-the-axes bookkeeping and the caption machinery for every absent-table variant are long, and the no-overwrite and rollback logic is more than a plotting script needs. Since the paper's figures will be redrawn (section 6), do this by writing the paper's script lean, not by refactoring this one.
- `drive.py` and `ladder.py`: three copies of the start-and-poll-for-stop loop (`drive.py:258-285`, `:724-746`; `ladder.py:550-573`); `ladder.py:303-347` re-implements the driver's keep-or-refuse rule (`drive.py:656-670`) and the two can drift; `checks._sha256_file` repeats `drive.sha256_file`; `drive.PACKAGES` repeats `ladder.yaml`.
- `checks.py`: the "same type and value" leaf rule is written three times; "a file only one side holds" three times. `_Hdf5Comparison` overlaps `tests/framework/parity_gate.py` by about 150 lines; leave it, since the provenance rules differ and the campaign could not touch the framework.
- Tests: the absent-input and unreadable-file cases of two classes in `test_checks.py` are near-identical; the signal triplets in `test_drive.py` should be tables; `test_drive.py:730` greps the source for a word and should go; several `test_plot.py` cases assert the fixture's own constants.

## 6. Value

**What the campaign bought.** For about US$115 on Claude Code, 2.4 million Codex tokens, 25 hours of wall time and three answers from the owner: a verified data product for Result 2 on two whole boxes and one small one, twelve first-look figures, a command that regenerates it, and four findings about the platform that nobody had written down (orphans in partial pipelines, the inert dynamic step, an unrecorded toolchain, galaxies matched exactly across packages). The product's numbers survived five audit rounds and my recomputation without a single wrong value. That is good value.

**Where the effort was out of proportion.** Three nodes and three audit rounds on one clause about executables (section 3, contract observations). Forty-seven plan-review rounds by one seat, of which the later rounds on n2, n3 and n10 circled failure-path corners and none asked the question the auditor kept asking, whether a check could pass with its claim false. Eleven hours for the runs of record against six planned, because the estimate timed the runs and not the checks and the reduction.

**What the paper can use as it stands:** the tables and the schema; the ladder's story for `sage16`; the join comparison, once finding 1 is stated; the platform findings.

**What will be redone:** the `sage26` rungs, after the port to v1.1.2 (already planned), and with them 544 GB of the 1.0 TB of raw output; and every figure. For the figures: one legend per row and a size set for the journal's width (the legends now take about 40 per cent of each figure and would shrink to 3 pt); mathtext labels as Mimic's own figures use; colours for the rungs that are drawn (three empty rungs take the darkest slots, and 07 to 09 are nearly indistinguishable); a stated resolution cut for the baryon line, which shows particle-number aliasing at its low end on mini-Uchuu; stellar-to-halo axes that fit the data (the 10^10 limit cuts well-defined medians, and one Millennium curve runs off the top); the coincident `sage26` rungs marked; the centrals' mass function against the baryon line (finding 2).

**Should the code merge to `main`?** Yes, after the short fix list. The pathway says every result's product is "one command and its data on disk", and a reader of the paper can only run that command if it is in the released repository. The dossier's default (never lands unless the owner merges) was right for the campaign and is wrong for the release. It needs, on merge: a manual `make tests-ladder` beside `tests-bench` and `tests-converter` (its tests have never run on Linux, and `calibration` found four macOS-pinned tests that way); an `experiments/` line in the architecture map of `AGENTS.md` and in the Style Guide's *Repository Boundaries*; and the style items of finding 17.

## 7. The Decisions

### Recorded in `decisions.md`

| Decision | Assessment |
|---|---|
| D1 Trust entries for node worktrees | Sound. It leaves 12 stale entries in `~/.claude.json` (and 95 from earlier campaigns); the launcher should carry the permission and `stop-child` should remove the entry. |
| D2 Working ladder for the tool nodes | Sound: tools first, the binding entry after every rung had run. |
| D3, D4 Codex as second reviewer; Qwen, then DeepSeek as fallbacks | Sound, and the most consequential decision of the run in hindsight: every blocking finding of the campaign came from that model. The auditor is the same model as the second code reviewer, which the brief allows; it did not weaken the audit. |
| D5 Cost gate | Sound. Estimated 1.53 TB at peak and 5 hours for the longest run; actual 1.1 TB and 4.5 hours. The estimate left out the checks and the reduction. |
| D6 The ladder, snapshots, run files, conventions | Sound with two weak rungs and two conventions to revisit; see below. |
| D7, D9 Overnight, then standing authority for natural choices | Sound and well bounded; used once visibly (n6b-axes) and recorded. The bounds the Campaign Manager wrote for itself (no target, tolerance, narrowing, outside change, deletion or sign-off) are the right template for a brief to carry from the start. |
| D8 The linker's version may differ | Right. The alternative offered (repeat both runs under the old linker from a system snapshot) would have bought nothing the content comparison had not already shown. |
| D10 Sign-off | Sound. The three corrections not audited again are right (finding 18). |

**D6 in detail, answering the Campaign Manager's question "whether the ladder's order and its output snapshots were the right choices".**

- **The `sage16` order is right** and is the natural one: supply, cooling, stars, then each limiter after star formation so that it shows, mergers before the black holes they grow, radio mode last. Its one surprise, the orphans kept by the seven rungs before mergers, is a property of any such path and is a result worth showing, not a flaw.
- **`sage26-02-structure` should not be a rung of this ladder as tabled.** It was known before the campaign (platform notes, item 23) that its two switches change only their own output fields, and the tables hold neither. Two whole-box runs (4 hours, about 75 GB) demonstrated a null already known, and the figure gained an invisible curve. Either fold the two switches into the classic rung, or table `Concentration` and the bulge radii so the rung shows something.
- **`sage26-01-classic` is a rung about numerics inside a ladder about physics.** It is worth keeping for the paper's third result, and in the figures it should be marked as coincident (or drawn once with the join).
- **The join needs a sentence, or a control** (finding 1).
- **Eight shipped snapshots per box was the right choice**: it kept every last rung comparable with its shipped run file and fitted the disk.
- **Two conventions to revisit for the paper:** the baryon line counts `Type` 0 halos while the mass function counts every galaxy (finding 2), and the stellar-to-halo quantiles include centrals without stars, which puts many medians at zero and off a logarithmic axis. Both are stated in the schema and are defensible; both made a figure harder to read.

### Made below `decisions.md`

These shaped the product and were recorded only in plans, launchers and handoffs.

| Decision | Where | Assessment |
|---|---|---|
| Whole-box shipped controls dropped; content control on mini-Millennium only | `nodes/n1-ladder/reviews/round-1/dispositions.md` | Sound, and within the brief. |
| One read per snapshot per file accepted, whole-box time out of scope | `validation/n2-reduce/HANDOFF.md` | The root of the disk-bound reduction. Sound for correctness; it should have reached the cost probe. |
| The second reviewer's final FAIL on n2-reduce overridden as "double faults" | `work.md`, n2 judgement | Sound in substance: every case is loud and none gives a wrong value. Two of the four are single faults or operator misuse, not double faults, and the limit (do not run `reduce.py run` and `all` on one product at once) is not in the README. |
| The second reviewer's FAIL on n3-checks slice 1 overridden as output Mimic cannot write | `work.md`, n3 judgement | Sound. The child offered those items as one small follow-up; no record shows a decision, and `checks.py` was then frozen against every later node. |
| "No curve clipped" read as a layout criterion | `validation/n4-figures/HANDOFF.md` | Wrong reading, and the cause of n6b-axes: the one criterion that could have caught the tight limits was made a non-check. |
| The cost probe timed the runs only | `nodes/n5-probe/plan.md` | Incomplete; n6 took 11 hours against 6. Three test suites of n5b also ran inside the probe's window, which the receipt does not say. |
| Controls for seven equality-only record fields deferred | `validation/n5b-gaps/HANDOFF.md` | Acceptable under time pressure; never done (finding 14). |
| Stellar-to-halo axes kept "by choice" | `nodes/n6b-axes/plan.md` | Acceptable for a first look; not for a paper figure. |
| Twelve differing run-record fields accepted by form, the executable's digest among them | n7-final's assessment | The T5 (d) flaw. |
| Two of 36 whole-box runs repeated | D5, owner-approved | Sound; it bounds what "reproducible" covers, and the report says so. |
| The challenger's two tests declined as further work (a tree-link census with the code's own selection; tree completeness at low mass) | `nodes/t3-readers/dispositions.md` | Questionable: both open explanations in the report rest on them, and the first is cheap. |

## 8. The Campaign Manager's Notes

### `work.md`, *For the post-campaign review*

| Question or item | Answer |
|---|---|
| Were the ladder's order and snapshots right? | Yes, with the changes in section 7. |
| How could a Campaign Manager's explanations be challenged before they reach the owner? | Treat an explanation as a claim. A causal sentence goes to the owner, or into the report, only with a receipt or with the words "not tested". Give the report a challenger before its first audit, and give the challenger's proposed tests a cost: the two declined here were cheaper than the audit rounds spent narrowing the wording. Finding 2 is the proof: the answer was in the product. |
| How to have a new check attacked before its node runs? | Make it part of plan review for any evidence node that introduces a comparison: one seat on a different model from the author's, one question (could it pass with the claim false?), against the script and not the plan's prose. n8 passed plan review in one round and n9 in two; the auditor broke both in minutes. A known-bad control should also match on its planted fault alone: n10's count as expected when the expected reason appears anywhere among the reasons returned (`nodes/n10-same/controls.py:172`). |
| What should a build record hold of the toolchain? | The compiler's and linker's version strings, the SDK, the HDF5 and libyaml versions and the linked library paths, the effective `CC` and flags, the host and OS version, and build start as well as end; and the keep rule should compare them (finding 7). Fix Mimic's own field first (finding 15), because every run already carries it. |
| Raw output on one disk, 1.1 TB, no backup | Keep `record/` until the paper's figures are final. Its `sage26` half (544 GB) is superseded when the v1.1.2 rungs are run. The tables, which are what the figures need, are in the dossier's git. A backup of 1 TB of re-derivable output is not worth buying; the run files, the command and the manifests are the backup. |
| The node branches | All twelve can go: six are merged into the integration branch, and the other six hold one file each, the node's report, which is byte-identical in the dossier (`validation/<node>/artifacts/report-<node>.md`; checked). |
| `integration/lab-ladder`, not pushed | Tag the frozen head and push it (section 9, A). Not listed in the notes: its checkout at `~/Local/git-repos/mimic-lab-ladder`, which stays until the merge. |
| Trust entries in `~/.claude.json` | Harmless; remove with the others (section 10). |

### `evidence.md`

| Entry | Assessment and what to do with it |
|---|---|
| E1 Wall time included hashing | Fixed in n3 before any run of record; verified (`drive.py:755`, with a test). |
| E2 Partial pipelines accepted with no warning | The demonstration's headline. Use in the paper. |
| E3 Orphans without a merger module | True and worth a sentence in the User Guide (finding 16). Not a core defect: the core cannot know which module would remove them. |
| E4 DeepSeek reviews ending with no report | A toolkit defect: a review with no verdict line must count as failed. |
| E5, E7 Exploration and cost probes | Superseded by the runs of record. |
| E6 Value map: gaps closed before the first run of record | The campaign's best habit. Its six open questions answered by argument held up, bar one: nobody asked whether the generator's ranges were checked by a verdict (finding 9). |
| E8 Reduction limited by the disk | Real. Size readers by the disk, not the processors. The reducer cannot avoid reading whole records (HDF5 compound layout), and the docstring should stop saying it does. |
| E9, E10 The dynamic step acts only where a tree link skips a snapshot | Consistent with the code I read (`src/core/halo_evolution.c:167-182`: the interval runs from the progenitor's snapshot; `src/core/timestep.c:11-38`). With a floor of 10 and snapshot spacings of 0.02 to 0.08 in ln a, the request is 2 to 8 between neighbours. It means the shipped `sage26` scheme is the fixed scheme except on gap links, in every box, which matters for the paper's third result. Still an association, not a trace. **Test it properly once**: a run-level count of substeps per FoF group (the rate phase already writes step statistics; the discrete phases write none) is a small backlog item and would turn this into a fact the `sage26` README can state. |
| E11 Orphans are only part of the excess | Incomplete: finding 2 completes it. |
| E12 The linker changed | Right, and see findings 7 and 15. The pre-update system snapshot has expired, so whether the compiler also changed can no longer be established. |

### `retrospective.md`

I agree with every item under *What went wrong* and *For the toolkit*. Four things it does not say:

1. **Plan review had one seat.** All 47 rounds used `claude-sonnet-5-5`; code review was commissioned on four of the twelve nodes; every blocking finding came from `gpt-6.2-sol` as auditor, attacker or challenger. The retrospective credits the auditor and does not draw the conclusion: put the second model in front of the work, not only behind it.
2. **Fixes did not propagate.** Corrections reached `findings.md` and not the evidence entry, the receipt or the child's report that said the same thing (E11 until round 4; finding 18). A search for the corrected phrase across the dossier belongs in every fix.
3. **Nobody opened a whole-box figure inside the evidence node.** The n4 reading, the n5 warnings and the n6 child all let the axis limits through; the Campaign Manager found them at acceptance.
4. **The Campaign Manager accepted n8 and n9 within minutes, each through the instrument's own lens**, and told the owner twice that the matter was settled. The retrospective says this; the rule that follows is that a check written to answer an audit finding is not accepted by its author.

## 9. Recommendations, in Order

**A. Now (minutes; the owner's go for each).**
1. Stop the two orphaned processes and clear the scratch (section 10).
2. Tag the frozen head, as `calibration` did: `git tag lab-ladder/frozen a69f8742`. Push the branch and the tag for a copy off this machine (the brief reserved any push for the owner).
3. Bring `MIMIC-DEVELOPMENT-PATHWAY.md` and `MIMIC-PAPER-RESULTS-PLAN.md` up to date: both still say `lab-ladder` is "ready to launch". Step 3a is now unblocked, and its first item (committing the toolkit's deferred-machinery entry, held back because the preflight pinned the toolkit at `24b0a74`) can go ahead.

**B. Correct the record (an hour).** The dossier is signed off, so do not rewrite it. Add a dated section at the end of `findings.md`, *Corrections after sign-off*, with findings 1 and 2 (and a pointer to this review). Anyone who quotes the dossier for the paper then meets them.

**C. One small implementation plan on `integration/lab-ladder` (about a day).** In order of consequence:
1. `reduce.py` reads its boxes and rungs from `ladder.yaml`; `ladder.py` refuses before the first run when the reducer would (finding 3).
2. Build record and keep rule: toolchain, git state before and after, one rule for "modified", a lock on the build tree (findings 7, 11).
3. Checks: `same_content` errors on nothing to compare; `verify_run` requires the whole-box range; `one_group_apart` fails a rung that changes nothing; the empty-rung check scheduled by name; the deferred record-field controls (findings 8, 9, 14).
4. Runs beside counted across the work directory, or the field renamed (finding 10).
5. (Withdrawn: the delivered stand-in already has a deadline; see finding 12.)
6. `plot.py` counts the baryon line; the test inverted; captions mark coincident rungs (findings 4, 6).
7. Style items (finding 17), and the README's missing limit on running two reducers on one product.

**D. Mimic itself (small, separate).** Fix `get_compiler_info` (finding 15; check whether any test compares the field before regenerating baseline metadata). Add the two sentences of finding 16 to the User Guide and, after the test of E10, to `models/sage26/README.md`. Backlog: substep statistics in `RunProperties` for discrete phases.

**E. Merge to `main` behind a pull request**, after C, with `make tests-ladder`, the `AGENTS.md` and Style Guide entries, and one run of the suite on Linux (section 6).

**F. Before the v1.1.2 re-run of the `sage26` rungs:** revise the ladder (section 7: fold or table the structure rung; a rung per new switch; decide on a join control with `sage16`'s two parameter values); probe the checks and the reduction as well as the runs; size reducers by the disk.

**G. The paper's figures:** redraw from the tables in the paper workspace with a lean script (sections 5 and 6); do not polish `plot.py`.

**H. For the toolkit and the next brief:** a second model at plan review for any node that introduces a check; a review with no verdict counts as failed; a check answering an audit finding is reviewed by someone other than its author; an explanation needs a receipt or "not tested"; fixes are propagated by search; `stop-child` looks for surviving processes and removes the node's trust entry; the brief compares outputs by content and does not make executables an object of proof; the standing-authority bounds of D7 go into the brief from the start.

## 10. Cleanup Plan

Nothing here has been done. `trash` on an external volume moves the item to that volume's own trash, so space on the LaCie is freed only when the trash is emptied.

**Stop (not mine to stop without the owner's word):**

```bash
kill 41004 41001    # stand-in generate.py and its ladder.py, from n3-checks, since 15 Dec 19:40
```

**Remove, no value left (about 37 GB):**

```bash
trash /Volumes/LaCie/lab-ladder-campaign/workspace/n1-ladder    # 864 MB: exploration runs, superseded by the runs of record
trash /Volumes/LaCie/lab-ladder-campaign/workspace/n5-probe     # 36 GB: cost probes and the rehearsal
trash /Volumes/LaCie/lab-ladder-campaign/workspace/n4-figures   # 7.6 MB: first figures, with a superseded attempt
trash /Volumes/LaCie/lab-ladder-campaign/workspace/n6b-axes     # 4.6 MB: intermediate figures
trash /Users/dcroton/Local/git-repos/campaign-worktrees/lab-ladder   # empty directory
```

**Remove once this review is accepted (54 GB):**

```bash
trash /Volumes/LaCie/lab-ladder-campaign/workspace/n7-final/work/runs   # the repeated runs: equal in content to record/
```

Keep `n7-final/work/builds` (3 MB) and `/Volumes/Internal/results/lab-ladder-campaign` (739 MB) while the T5 (d) comparison is meant to be replayable: `validation/n10-same/direct_check.py` reads those executables by path.

**Git, after the merge (or with `-D` now; every commit is on `integration/lab-ladder` or copied in the dossier):**

```bash
git branch -D campaign/lab-ladder/n1-ladder campaign/lab-ladder/n2-reduce campaign/lab-ladder/n3-checks \
    campaign/lab-ladder/n4-figures campaign/lab-ladder/n5-probe campaign/lab-ladder/n5b-gaps \
    campaign/lab-ladder/n6-boxes campaign/lab-ladder/n6b-axes campaign/lab-ladder/n7-final \
    campaign/lab-ladder/n8-answers campaign/lab-ladder/n9-loader campaign/lab-ladder/n10-same
git worktree remove /Users/dcroton/Local/git-repos/mimic-lab-ladder   # after the merge to main
```

**Trust entries:** the 12 keys under `projects` in `~/.claude.json` that begin `/Users/dcroton/Local/git-repos/campaign-worktrees/lab-ladder/`. Edit with no Claude Code session open (a running session rewrites the file). The 95 stale entries of earlier campaigns can go the same way.

**Keep:** the dossier, whole; `workspace/record` (1.0 TB) until the paper's figures are final, its `sage26` runs (544 GB) until the v1.1.2 rungs replace them.

**In the product**, removed by the plan of 9 C and not by hand: `plot.py`'s dead `Refusal`; the two copies of the rung list in the tests once the reducer reads `ladder.yaml`; `tests/test_drive.py:730`.

## Review Coverage Summary

- **Scope reviewed:** every file under `experiments/lab-ladder/` on `integration/lab-ladder` at `a69f8742` (seven modules, seven test files, `ladder.yaml`, README, schema; the 56 generated run files by sample and by the generator's own check); the dossier's top-level records in full and its node records through one reviewer; the figures; the raw output of two runs; what the campaign left on disk, in git and in the process table.
- **Requirements checked against:** `brief.md` (T1 to T7, *Instruments*, *The findings report*), `docs/VISION.md`, `docs/STYLE-GUIDE.md`.
- **Dimensions checked:** requirements fit, correctness, boundary conditions, interfaces and units, numerical validity, resources and processes, failure handling, tests, reproducibility, maintainability, documentation. Security and concurrency only as they arise in the driver (argument lists, no shell; signal handling; the build tree).
- **Validation run:** section 4. **Not run:** any Mimic build or run; the whole-box reduction; `make tests` (nothing outside the experiment changed); the suite on Linux; the join's sensitivity to its two thresholds, which no one has examined.
- **Verdict: PASS WITH RISKS.** No P0 or P1. The P2s are corrections to two explanations, one latent failure on the product's documented extension path, and reproducibility records.
