# Bench Programme: Post-Run Review (Plans 1 and 2)

**Purpose**: The owner's post-run code review of the bench programme (`BENCH-PROGRAMME-PLAN-1.md`, `BENCH-PROGRAMME-PLAN-2.md`; programme in `CALIBRATION-CAMPAIGN-REVIEW.md` section 13): whether the work met the programme's goals, whether it is correct, what it is worth and what it weighs, what to do with the Project Manager's recorded residuals and decisions, and whether the result realises `bench/mimic-bench/VISION.md` far enough to empower a Campaign Manager.

**Status**: Review of `bench/programme` at `3c722174` (2026-12-08), 110 commits since `1950f720`, the last 81 (all of Plan 2) unpushed. Nothing was changed, committed or pushed by this review. Paths: `mb/` is `bench/mimic-bench/mimic_bench/`, `t/` is `bench/mimic-bench/tests/`.

**Revised twice** the same day. First, after the owner asked whether the plans had intended a light, generic bench that a Campaign Manager extends: they had (see *The Lean Stance*), so F3 was re-rated from P1 to P2, F28 and F29 were added and *Contract Defects* was corrected. Second, after the owner asked for an honest view on building the deferred capabilities now: six are recommended now and the rest left (see *Build now, or leave it to the Campaign Manager?*).

**After the review** (2026-12-08): the branch was pushed and draft pull request #19 opened; Linux CI is green at `90952d2a` after two test fixes (section 1); `adopt` was run on a clone of the campaign store and admits a freshly built binary (section 9). The owner then set Python 3.12 as the one version throughout, and the local environment, the setup script and the documents were brought to it (F30).

**How it was done**: eleven independent area reviewers (read-only, each probing its own area by execution), one agent that used the bench cold from the manual alone on real `sage16` runs, one gate run, and the lead's verification of every P1 and every headline P2 against the code. The premise, as instructed, is that the finished result outranks the plan: a slice that met its contract is still a finding if the result is wrong, heavy or of little value. Findings marked *executed* were reproduced by a probe; *read* means traced through the code. The reviewers' full reports (`reports/`), their probe scripts and the gate logs (`scratch/`) are in the git-ignored `archive/2026-12-08-bench-programme-review/`.

---

## Executive Summary

**Verdict: FAIL as it stands on the `code-review` scale, on three P1s; two are fixes of 15 to 20 lines and the third needs one trial. With them fixed it is PASS WITH RISKS. Nothing found changes a stored campaign result.** The programme should not be called done, and phase G's re-analysis should not start, until the short correction list in section 9 is in.

**What the programme delivered, and it is a lot.** The stored identities were frozen and held through 30 fingerprint re-records with no version bump, and none should have been one. The posterior's estimator is now honest (reported and actual effective sample size agree within 4%). `adopt` works on a real rebuilt binary: 2 runs, 378 values, largest difference 0.0, and a build with one coefficient changed by one part in a million is refused naming the statistic and bin. Design mapping 2 is bit-identical between macOS and three Linux environments. The run path is single, the manifest is incremental, the unit-cube search is the right answer, and `select`, `model_run` and the run-time input rules are sound. A cold agent ran the whole loop from the manual alone, 636 real Mimic runs in ten minutes, without once reading source, and its spec, fit and check loaded first time. The gates are green: 1,563 tests pass, formatter, docs and identity goldens clean.

**Where it falls short, in order of consequence.**

1. **Three trust features can report "pass" while judging nothing, and one reports "fail" for a sound emulator.** The validation gate skips sharpness when a held-out set has under 200 runs and still prints `pass` (F1). `plant score` passes a control with no identifiable or constrained parameter (F5). The benchmark's `vacuous` flag tracks dimension and chance, not search quality (F7). `predict` judges real runs against a band that omits their own noise, so a perfectly calibrated emulator reads 0.47 where 0.90 is nominal (F2). These are the features the programme added to make the tool's answers defensible.
2. **The posterior cannot finish at its defaults, and its state does not travel.** The cause is the sampler's move, not the posterior: on a flat 14-dimensional box it needs about 550,000 steps, and a different move needed about thirty times fewer in a reviewer's trial (F4). An unconverged posterior runs silently for hours, cannot be extended, and is not flagged in `predict`, `compare` or the report's parameter table (F10).
3. **The plans scoped the new capabilities lean on purpose, and that was right; the weight came from how each was specified, not from how much was attempted.** The vision's boundary (the toolkit solves the general problems, the Campaign Manager its own) and Plan 2's standing lean rule are why `compare` takes one fit and one parameter set, a fraction of a selection waits for a campaign that needs one, and `plant` has no driver. As a default that is right, and a few of the deferrals have since met the vision's own test for building (below). Three things near them are not scope choices: the gate that passes unjudged (F1) and the per-command scan of every record (F18) are defects in what was built, and `plant`'s refusal of a spec with no SubSteps range (F3) is a small limit that blocks the control on the next two models. What a lean bench does owe its user, and lacks, is its limits stated where the reader meets them and a current route for building one's own additions (F28, F29).
4. **The weight went the other way.** The programme expected the tool to end slightly smaller. The package is 33,699 lines (was 28,332; code up 30%), the tests 39,532 (was 27,985), the manual 22,184 words (was 10,738), and the suite takes 653 s against a documented "about 5 min". About 2,400 lines of code are the four new commands, which landed at 2.2 times their estimate; the tightening slices added code where they were meant to remove it.
5. **Operation.** A killed command can leave live `./mimic` processes and a stale lock (F19); `report` and `compare` take the exclusive lock and can stop a running benchmark (F20); a moved store loses its kept outputs (F21); `rescore` on the campaign store with today's binary silently writes a zero-candidate answer (F22); a benchmark rerun exits 2 after a library upgrade or from another checkout (F23).

**Does it realise the vision, far enough to empower a Campaign Manager?** In design, yes: the seven principles are followed and nothing contradicts them. In effect, part way. Of the vision's five answers, attribution and the benchmark are delivered; consistency, consequence and comparison are each delivered with a hole (section 3). A Campaign Manager is empowered mechanically today: every command ran from the manual, cheaply, and every refusal was fixable from its message. It is not yet empowered scientifically or unattended: it cannot size or cost the work beforehand, cannot finish a posterior, finds the tool's limits only by hitting them, and the outputs do not carry their caveats to where the claims sit. Scripting the planted-truth control across points is the Campaign Manager's own work by design; the tool should hand it the commands (F6). A Project Manager extending the bench is slowed by an 11-minute suite and a manual with no route through it.

**The owner's decisions were sound** (section 7). Two need a follow-through: Plan 2 had never run on Linux CI because it was never pushed (done since: section 1), and the kept T4 emulators are needed once more, for the sampler trial.

**Recommendation.** A third plan in four batches (correct, posterior, lighten, build out: section 9), with a net reduction in package, test and manual size. The fourth batch builds six things a campaign is bound to need, about 600 lines, and is affordable only because the third removes about three times as much. Then phases G and H as programmed. Seven decisions are the owner's (section 9).

---

## The Lean Stance: What the Plans Intended

The owner asked whether the plans leant deliberately toward a light, generic bench, relying on the Campaign Manager to build its own additions and building the bench out only once campaigns show the gaps. **They did, explicitly, and the record is consistent.**

- The vision's boundary: "A capability belongs in the bench when several different campaigns would need it. Anything particular to one question is the Campaign Manager's to build in its campaign, as an extension or a script, and the bench's job is to make that easy, not to anticipate it." This was the owner's decision 3 of 2026-12-04.
- Plan 2's standing requirement, repeated in every slice: "Lean is a requirement: each slice adds only the code and tests its acceptance needs, no speculative abstraction, no compatibility code for a format nothing wrote, and no new document beyond what it says."
- Recorded deferrals. A fraction or number density of a selection "waits for a campaign that needs one" (decision O; Slice 27's non-goals). "A wrapper that runs the whole sequence" is a non-goal of both `plant build` and `plant score`. `compare` requires equal fit identity and equal searched parameters by its contract (Slice 29). Prediction over a region without a posterior is deferred (Slice 30). A counts command and count-masked columns are non-goals (Slice 25). Threshold values and shipped criteria are left to the next fit (decision B). The planning panel declined additive findings unless an acceptance needed them.

**Read against that intent, the findings sort into four groups.**

| Group | The test | Findings | Action |
|---|---|---|---|
| What exists must be right | A lean tool may do little. It may not print `pass` having judged nothing, or read a sound emulator as failing | F1, F2, F4, F5, F7, F8, F10 to F13, F18 to F23, F27 | Fix (batches 1 and 2) |
| The seams must work | The lean stance moves work to the Campaign Manager, so the extension route, the stated limits and the files its scripts read become the product | F3, F9, F28, F29, and the limit statements of F6, F14 and F15 | Fix; mostly text |
| Lean in scope, heavy in execution | Each capability was scoped narrowly and still landed at 2.2 times its estimate | F24 to F26; sections 4 to 6 | Lighten (batch 3) |
| Build-out | Wider `compare`, a `plant` driver, a fraction kind, a better sensitivity summary, and the rest of what was deferred | The capability halves of F6, F7, F14, F15, F17 and F29 | Six now, the rest left: see below |

**The third group is the lesson for the next plan.** The lean rule governed scope and not the contracts. Slice 29 required a source file and SHA-256 on every number in `compare.json`; the reader slices enumerated refusals for files only a hand edit can produce; `plant` carries two path-containment rules. Each criterion was reasonable alone, and each was implemented and given its tests. A lean contract refuses what a user can type or the writer can produce, checks identity and the shape it indexes, and stops there.

**Is the bench fit for purpose as a lean, generic core?** Yes, once batches 1 and 2 are in. Its design suits the role: one store, an emulator of statistics, fits separate from runs, registered components, strict specs, every number traced. What it still lacks for the role is small and mostly text: its limits stated up front, one current home for the extension contract, and a manual with a route. Whether it should also gain capability now is the next question.

### Build now, or leave it to the Campaign Manager?

The owner asked for an honest view. **Mine is a split: build six things now and leave the rest.** The lean stance is right as a default, and this review's second version over-corrected toward it. The vision's test is not "wait until a campaign fails for want of it". It is "a capability belongs in the bench when several different campaigns would need it". Three tests decide each item:

1. **Would several campaigns need it?** The vision's own test; the three example campaigns of the original review (its section 12.5) are the evidence to hand.
2. **Would a Campaign Manager building it have to reach into the bench's internals** (units, selections, the emulator, the posterior, stored identities), where its mistake is a silent science error and its work is redone by the next campaign?
3. **Has a campaign-built version already failed?** The last campaign wrote about 17,000 lines of scripts around the bench and lost four of twelve control nodes to its own runners and verdict scripts.

"The Campaign Manager will build what it needs" holds for what sits on top of the stored files: a figure, a table, a question's own statistic through the extension route, the wording of a verdict. It did not hold last time for orchestration, or for anything that needs the bench's own controls.

| Item | Tests met | Verdict | Size | Why |
|---|---|---|---|---|
| `compare` over two fits or two parameter sets: the parameters in common, the one-sided ones listed, paired quantities withheld, a store per side | 1, 2 | **Build now** | about 115 | All three example campaigns need it: with and without a module, a second fit against the first, one design against another. As built it compares a calibration only with a near-copy of itself, which is the vision's fifth answer in name. The last campaign's version was a 3,590-line script. |
| `plant run`: one command that takes a rule and a spec through every point, with the verdict over all points | 1, 3 | **Build now** | 150 to 250 | Needed once on every new model (principle 7), costs about 9,000 runs, and is the orchestration that failed last time. It must reuse a finished step and print its cost before it starts. |
| A relative margin for the agreement gate, as the default of new benchmarks | 1, 2 | **Build now, before phase G** | about 20 | The "agree" label proves little as it stands (F7), and phase G writes new benchmarks: changing the rule afterwards pays for them twice. |
| The sensitivity summary picked by effect, parameters as rows; a Markdown table from `predict` | 1 | **Build now** | about 90 | Attribution and consequence are two of the five answers. The first can mislead as printed (F17); the second is the only answer with no readable output. |
| A spec that can hold a searched parameter | 1 | **Build now** | about 30 | The number of searched parameters is the main lever on cost, and "vary this subset" is how an attribution question is asked. Today it means editing the model package's tracked ranges file (F29). |
| A fraction of a selection, as a shipped extension kind and not in the core | 1, 2 | **Build now, last** | about 120, no core change | The quenched fraction is among the commonest calibration constraints, and its units and selection rules should not be re-derived by each campaign. Shipped as an extension it costs the core nothing and is the worked example the extension route lacks (F28). A test extension of 177 lines already does a one-property version. The first to drop if the batch must shrink. |
| Extending a posterior in place | Depends on the trial | Decide after the sampler trial | | If the new move works, a posterior takes minutes to an hour and the need goes. If it does not, build it: a run that hits its cap after 12 hours is otherwise lost. |
| `adopt --origin` | None | Leave | | No store needs it: the campaign store's records name one executable. |
| Prediction over a region with no posterior; a `predict` section inside `report`; columns masked by expected count; a general numerics key; cross-platform stores | None yet | Leave | | No example needs them. Each is recorded above with what it would take. |

**The cost, plainly.** About 550 to 650 package lines, on a package this review finds about 5,000 lines heavier than intended. It is affordable only with batch 3, which removes about three times as much, and only if these slices have lean contracts: a line budget each, no refusal for a file the writer cannot produce, no new document. The same capabilities landed at 2.2 times their estimates last time for want of exactly that.

---

## 1. Authorization and Gates

- **Authorization**: every elevated slice had a drift audit and a two-reviewer panel under the PM; standard slices had the PM's own checks. This review did not re-audit authorization. One drift item surfaced: `t/lm_polish_base.py` (381 lines) is still tracked although Slice 5's commit says it was deleted; the acceptance grep searched for a name the file does not contain.
- **Gates at `3c722174`** (executed): `make tests-bench` 1,563 passed, 0 failed, 0 skipped, 653 s, with-Mimic classes ran; `make check-format` 0; `make check-docs` 0; `test_code_versions` 16 of 16, `CODE_VERSIONS` all 1; ruff clean; tree clean afterwards.
- **Linux CI** (draft pull request #19, opened by this review): green at `90952d2a`, 1,555 passed, 0 failed, 7 skipped (the three with-Mimic classes, for want of tree files on the runner, and four case-sensitivity tests). It took two fixes, both in tests:
  - `t/test_store.py` (`4db81f53`): a manifest test's own oracle raised under CI's Python 3.12, where `Path.is_file()` raises on a file in a directory that can be listed but not entered; later versions return False. The store code was not at fault. See F30.
  - `t/test_polish.py` (`90952d2a`, approved by the owner): a campaign-era known-bad control asserted a score of at most 3.25 for a polish variant that stops at its runs cap before converging. Its eight scores run from 3.2400 to 3.2473 on the reference machine; one kind of CI runner gives 3.2551, identically on a re-run, another passes. The bound is now 3.30. The same control asserts "at least 200 runs in at least 7 of 8 starts" with one start at 199, which is as close to its edge.
  - The exact-float control on design mapping 1 that the PM flagged passes on Linux.

## 2. Findings

Severity follows the `code-review` skill. Sizes are package lines unless stated.

### P1

| ID | Where | Defect | Evidence | Fix |
|---|---|---|---|---|
| F1 | `mb/validation.py:594` | Sharpness is judged only for a column with at least 200 held-out pairs; below that no clause is added and the verdict prints `pass`. A fit that declares `sharpness_max` and validates on fewer than 200 runs admits an emulator whose variance is inflated 4 or 100 times. | Executed: at 128 runs both inflations pass with 0 of 34 sharpness clauses. Hit independently by the cold walkthrough (32 runs, `sharpness_max: 3`, verdict `pass`). The shipped `sage26` and `sham` validation sets (32 and 16 runs) can never be judged. | Judge every column with about 30 pairs or more (the statistic's relative error is about 1/sqrt(2n)); a column below the floor fails its clause, as an unusable group already does. About 20 lines; bump the record format. |
| F2 | `mb/predict.py:167` | The inside-rate is the fraction of real runs inside the central 90% of a band built from `var_emu + nugget`, without the run's own counting variance, and is printed beside "nominal 0.9". The `\|z\| < 2` rate on the same line does include it. | Executed: a perfectly calibrated emulator reads 0.75 when the run variance equals the band variance and 0.38 at ten times; on the suite's fixture `smf_z0` prints 0.474, and 0.926 once the run variance is added. Sparse columns, the case `predict` was added for, are the worst. | Compute each pair's rank in the band with its run variance added; keep the reported bands as they are. About 15 lines. |
| F4 | `mb/posterior.py:842-945` | The stretch move mixes too slowly for a posterior with broad or flat directions in a bounded box, which every calibration has (the inert coordinate is one by construction). The default cap of 300,000 steps cannot converge it; raising the cap costs 4.5 to 12 hours and about 13 GB a posterior. | Executed: on a flat 14-D box at 56 walkers the bench's sampler has an autocorrelation time of about 5,500 steps (acceptance 0.105). A differential-evolution move, in the reviewer's own implementation with the same cost per step, gave 172. The campaign's stored posteriors record acceptance 0.16 to 0.21 and the T4 re-run measured 3,000 to 8,700 steps, the same regime. The walkthrough's 14-D posterior was still at 22 autocorrelation times after 150,000 steps. | Trial a differential-evolution move on a kept T4 emulator clone against the converged 1,000,000-step summaries. If the autocorrelation time falls five-fold or more, make it the default and record the move in `settings`. About 40 lines. Not shown yet on a real emulator posterior, and it is not a cure for curved targets. |

### P2: trust in what is reported

| ID | Where | Defect | Fix |
|---|---|---|---|
| F5 | `mb/plant.py:804-885, 1046` | `plant score` can PASS a control that tests nothing: containment is judged only for constrained or identifiable parameters, so `identifiable: []` with nothing constrained passes with empty clause groups (executed), and a benchmark flagged `vacuous` prints `agreement pass`. The score is bound to neither the rule that drew the points nor the point, so a rule loosened afterwards is accepted (executed). Containment is judged at the posterior's widest interval (99.74%). | Judge containment for every searched parameter; print a third state for an empty group; refuse `identifiable: []`; take `--points` and `--point` and refuse another rule's SHA-256; make the containment level a rule key (0.90 passes all three campaign points). About 100 lines in all. |
| F6 | `README.md:544` | The planted-truth control is an eight-step recipe a point, 25 invocations for three points, with five values copied by hand between steps. The recipe omits `--substeps`, the shipped rule plants its third point at 30, and the mismatch is refused only at `plant score`, after the posterior and up to about 3,000 benchmark runs are spent. No test or record shows the command returning PASS end to end. | `plant build` writes the commands that follow, with their arguments; `region --truth` refuses a SubSteps mismatch. About 15 lines. A driver was a recorded non-goal; this review recommends building one now (batch 4). |
| F7 | `mb/agreement.py:164` | The null control has little power: with starts drawn from the true posterior the null "agrees" 15% of the time at 13 constrained parameters and 88% at 6, so `vacuous` tracks dimension. The cause the original review named (an absolute score margin and a tolerance equal to the width the starts are drawn from) was kept by plan decision C. | Record how much each search tightened its spread over the null's (both numbers are already in the file) and print it. About 15 lines. A relative margin as the default of new benchmarks, before phase G (batch 4; the rule is an owner decision). |
| F8 | `mb/validation.py:590-604` | Sharpness is one-sided and coverage is pooled, so one over-confident column in twenty passes (executed, variance deflated 100 times). The threshold has no interval and is a maximum over columns: `sharpness_max: 1.10` fails an exact emulator 53% to 95% of the time, and the manual gives no guidance. | A README paragraph with starting values (the probes suggest 1.3, coverage 0.88 to 0.90, false exclusion 0.05, 200 runs for about 34 columns and 256 hold-outs). A `sharpness_min` beside the maximum (about 15 lines) closes the first gap in code; do it with F1, or leave it and say so in that paragraph. |
| F9 | `VISION.md:41`, `README.md:71-76` | As shipped the gate judges nothing: no shipped fit declares a criterion, every command prints "not judged", and the walk-through never produces a verdict. Slice 18 removed the principle 7 bullet from the vision's "not yet delivered" list. | Restore the bullet; add a commented `validation:` block to the provisional fits; see the owner decision in section 9. |
| F10 | `mb/region.py:1514`, `mb/predict.py:380`, `mb/compare.py:290` | An unconverged posterior prints nothing while it runs; its directory cannot be extended (a rerun with a larger cap is refused, "choose another --seed", which also forfeits the pairing `compare` asks for); `predict` and `compare` output carries nothing about convergence; the report marks parameters "constrained" at line 24 and says "converged no" once near line 870. A 1,000,000-step run peaks near 13 GB where the manual says about 4. | A progress line with projected steps at each check (the estimate is within 20% by 4 to 6 autocorrelation times); convergence state in `predict`, `compare` and beside the report's parameter table; `uint8` cells in `summarise`. About 50 lines. |
| F11 | `mb/scoring.py:311`, `mb/posterior.py:335` | One-sided targets misbehave for rare populations, their intended use. An `upper` limit penalises a bin with no objects (scored at the one-galaxy floor, chi-squared 23; infinite for an unfloored kind, which a test pins as intended). The posterior keeps the variance term on the satisfied side, so among points that satisfy a limit it prefers those with more objects, by a factor of about 4 between 1 and 100. | A floored value satisfies an upper limit; use the censored likelihood (`log_ndtr`) or drop the term for sensed columns. About 45 lines. |
| F12 | `mb/multi_emulator.py:452` | When counting noise dominates a column's residuals the variance scale is undetermined and the code settles it at its lower bound, 0.001, by a coin flip (4 of 12 synthetic fits at 100 to 1,000 objects a bin). Total variance stays calibrated; `predict`'s band and `sensitivity`, which omit counting variance, get a 30-fold understated spread, and no consumer reads the flag. Older code, exposed by the sparse-column and `predict` slices. **All 538 columns of the campaign's seven emulators are flagged `solved`** (lead's read-only check), so no campaign number is affected. | Keep 1.0 under a new flag when the scale is undetermined. About 10 lines. |
| F13 | `mb/training.py:455`, `mb/benchmark.py:575`, `mb/predict.py:362` | No command compares the inputs hash of an emulator's training runs with the current inputs. After tree files or the scale-factor list are replaced in place, `benchmark` and `predict --confirm` run under the new inputs against an emulator that learned the old (executed). | Carry the rows' one inputs hash in `TrainingData` and compare it in `check_emulator_current`, `predict --confirm` and `plant`. About 25 lines. |

### P2: limits of the new capabilities

The scopes of F14, F15 and F17 were chosen on purpose (see *The Lean Stance*). Each row's fix states the limit and closes its small defects; which capabilities to build out now is argued in *Build now, or leave it to the Campaign Manager?*.

| ID | Where | Defect | Fix |
|---|---|---|---|
| F3 | `mb/plant.py:174` | `plant points` refuses a spec with no SubSteps range. `sage26` and `sham` have none, so the control the vision asks for "on a new model" cannot start on the two packages that need it next (executed: exit 1 on both shipped specs). Slice 31 declared "SubSteps as a range" as an input, so this is capped at P2. The planted-truth control is in the vision's own list of general problems, so the limit is the bench's to lift and not a campaign's. | Make `points.numerics` optional when the spec has no range; `design.proposed_cells` already handles the case. About 30 lines. |
| F14 | `mb/compare.py:578-599, 969` | `compare` requires equal fit identities and equal searched parameters, so "with and without a module" and "a second fit against the first" are outside it. The synopsis offers `--b-fit` and the limit sits twelve lines into a paragraph; the walkthrough found it by spending a validation and a region. One store override serves both sides. The TV null is anti-conservative on sparse tables (36 of 78 pairs "above the null" where 3.9 are expected). | Say at the head of the section what may differ, what must match and what `--b-fit` is for; give "above the null" as k of N and mark sparse pairs not judged. About 20 lines and a paragraph. The wider comparison is recommended now (batch 4). |
| F15 | `mb/reduction.py:554` | A fraction of a selection needs an extension file, as decision O intended. Two things around it are not intended: a number density is available today as a one-bin mass function and is not documented, and `km/s` and particle-count properties are refused as selection properties, the refusal coming only at the first reduction, after a run. | Document the density recipe (two sentences); allow the two labels (2 lines). A fraction is recommended now as a shipped extension kind, with no core change (batch 4). |
| F16 | `mb/multi_emulator.py:1240` | The count read-out prints only columns with an empty row; a bin holding one to five objects in every run, the rare-population column, is never shown, and the read-out exists only inside a full `emulate`. | Print every column under a stated count. About 10 lines. |
| F17 | `mb/report.py:987-1061` | The sensitivity summary leads its section and does not fix the complaint it answered: per-column tables are still 74% of the report and duplicate the file `sensitivity` writes; matrix rows are about 1,300 characters; a cell picks the column with the largest index, not the largest effect (it shows a parameter at index 1.28 whose range is 1.6e-06 dex). `report` takes no `predict` input. | Subtract now: drop the per-column tables from the report and cite the sensitivity file (about 40 lines out, three quarters of the report). The matrix picked by effect with parameters as rows is recommended now (batch 4); a `predict` section inside `report` waits. |

### P2: the seams a Campaign Manager builds on

| ID | Where | Defect | Fix |
|---|---|---|---|
| F28 | `mb/extensions.py`, `mb/component_contracts.py`, `docs/DEVELOPER-GUIDE.md:569` | The extension contract, the route by which a campaign adds its own statistic, target or error model, has three homes that have drifted. The manual sends the reader to two module docstrings ("those docstrings are the reference"), the Developer Guide has its own walk-through, and the Protocol classes restate both. All three still say every galaxy of the snapshot is passed to a kind, which is false for a statistic with `select`, and the guide mentions neither `select`, `needs_spec` nor the error model's `column_labels`. | One home, brought current: the guide's walk-through teaches, the Protocol docstrings are the contract, the two module docstrings become pointers. Net about 250 lines out; free in the identity files, since fingerprints ignore docstrings. |
| F29 | `README.md`, `mb/predict.py:380` | Nothing tells a Campaign Manager what its own scripts may build on, though the campaign wrote about 17,000 lines of them and the lean stance expects more. The stored files, and the one reader each now has, are the natural surface and are not named as one. `predict`'s JSON, the file a consequence script reads, gives bands with no units, no central value and no convergence state. A spec cannot reduce the searched set (an override changes a range or a scale only), which the spec section does not say. | A short manual section naming the stored files and their readers as what a script may rely on (about 200 words, no code); units, a median and the convergence flag in the `predict` file (about 10 lines); a spec that can hold a searched parameter (batch 4). |

### P2: operation

| ID | Where | Defect | Fix |
|---|---|---|---|
| F18 | `mb/store.py:625-645, 985` | Every command parses every record, about 50 s at 20,000 keys (executed; 0.2 s with the scan stubbed), On a clone of the campaign store (22,272 records, a USB volume, partly cold) `run --set design` with nothing to run took 10 minutes and `adopt` spent 21 of its 25 minutes before its first run, both printing nothing meanwhile. The scan feeds a check that a binary's commit and version agree with earlier runs of the same SHA-256. They are compile-time constants, so the check cannot fire outside a test fake. A benchmark pays the scan every round. | Delete the scan and the check: about 45 package and 110 test lines out. |
| F19 | `mb/store.py:1302` | Only SIGINT and SIGTERM are handled. SIGHUP or a kill leaves the lock and live `./mimic` children in their own sessions (executed); once the lock is removed a new run starts at the same output path while the orphan writes. | Handle SIGHUP (one line); name surviving processes in the lock message. |
| F20 | `mb/report.py:737` | `report`, `compare` and `plant score` take the exclusive lock, so none can be made during a run, a read-only store cannot be reported, and a report that gets the lock between two benchmark rounds stops the benchmark. Older code, newly consequential. Dropping it is safe: it reads only write-once files already cross-checked by SHA-256. | About 5 lines. |
| F21 | `mb/store.py:818-845` | A store moved or mounted under another path loses its kept raw outputs: the run file is rebuilt with the new path, its MD5 no longer matches, the outputs are deleted and the runs made again (executed). | Verify against the stored run file's bytes. About 10 lines. |
| F22 | `mb/rescore.py:537`, `mb/store.py:549` | On a store with no `lineage.json`, which is the campaign store, `rescore` with a rebuilt binary exits 0 and replaces `rescore.json` with a zero-candidate file (read). A pre-lineage store whose records name two executables can never be written or adopted (executed). All 22,272 records of the campaign store name one executable, the kept campaign binary `82ef2c8c…`, and `adopt` run on a clone of it admits a binary built from `3c722174` (section 9). | Read-only commands infer the origin and refuse, naming `adopt`. About 15 lines. `adopt --origin` waits for a store that needs it. Adopt the campaign store itself before phase G, with the binary phase G will use. |
| F23 | `mb/benchmark.py:724` | A written `benchmark.json` is compared byte for byte, paths and library versions included, so a rerun after a numpy upgrade, from another checkout, or after a comment is added to the fit exits 2 after replaying every round (executed). `check` and `confirm` strip path fields, and `check` exits 1 where the others exit 2. | Compare without provenance-only fields; one exit class for all three. About 30 lines. |

### P2: weight, tests and documents

| ID | Defect | Detail |
|---|---|---|
| F24 | The weight goal was missed by about 9,000 lines against the programme's "near 24,000". | Section 4. |
| F25 | The suite takes 653 s; three documents say "about 5 min". One fixture choice costs about 190 s. | Section 5. |
| F26 | The manual doubled and has no route for a first reader; it gives three answers where the vision gives five. | Section 6. |
| F27 | The identity goldens reach none of what Plan 2 added to the hashed files: replacing the selection mask, the floor, the counts, `sided`, `model_run` or `column_sigmas` with a function that raises moves no golden (executed). It matters for the reducer-set identity, which holds no computed value. | One selected statistic in the reducer-set golden fixture. About 15 lines. |
| F30 | Plan 2 was developed and tested under Python 3.14.6, the local environment's version; CI runs 3.12, which the documents gave only as a floor ("3.12+"). Every local "suite green" of the run was a 3.14 result, and the first 3.12 run found a test that 3.14 hides. | **Decided by the owner and done (2026-12-08): Python 3.12 throughout.** `mimic_venv` rebuilt on 3.12.9 with the same package versions; `scripts/first_run.sh` prefers `python3.12`; the documents state 3.12 as the one tested version. Under it locally: core suite 552, 213 and 114 passed; converter suite 1,415; bench suite 1,563; none failed or skipped. The campaign's stored emulators, built under 3.14, load under 3.12. |

### P3 worth recording

- `mb/sensitivity.py:798` analyses a stale emulator silently after a template edit; every other consumer re-checks.
- `mb/region.py:418`, `mb/posterior.py:335`: the non-finite guard tests the implausibility, so an infinite variance passes. Test the mean and total instead.
- `mb/region.py:938`: `stop_met` compares point fractions and ignores the intervals printed beside it; at 100 points a side a 0.10 rule reads "not met" about half the time on an unchanged region.
- `mb/benchmark.py`: the best point's position against the region's bounding box is not reported, the most useful diagnostic now that the cube is searched. About 15 lines.
- `--help` still says `benchmark` searches "inside a region"; so does `docs/USER-GUIDE.md:854`.
- The walk-through's `B="..."; $B run` idiom fails in zsh, which does not split an unquoted variable.
- `region` prints a width as a fraction of range and `benchmark` prints one in dex, neither labelled.
- Campaign labels remain in `models/sage16/parameter_ranges.yaml:97, 104` (printed by `report`) and `bench/calibrations/sage16-fit-core-ss10.yaml`; the label guard covers only the package and the manual.
- Mapping-1 stores cannot be used from Linux, `adopt` included (430 of 1,280 design rows differ in the last bit). Inside the same-platform limit; it is the first step of cross-platform sharing.

## 3. Goals and the Vision

### Programme items

"Partly" against WF1, WF2 and WF5 measures the result against the programme's own done-when. For those three the narrower scope was the plan's deliberate choice, not a fault of the slices.

| Item | State | Note |
|---|---|---|
| WA3 identities frozen | Met | 30 re-records, 0 bumps, none owed. See F27. |
| WB1 training by planned key | Met for template edits | Not for inputs (F13) or `sensitivity`. |
| WB2 posterior convergence | Estimator met; cap not | F4, F10. |
| WB3, WB4 records and run-time inputs | Met | The recorded set was checked against every file Mimic opens. |
| WC1 delete what nothing uses | Partly | `lm_polish_base.py`; the dead `Thresholds` judge; the build check (F18). |
| WC2 one home for command docs | Met | Launcher docstring 4,643 words to 45. |
| WC3 one reader per artifact | Met in structure | +249 lines where −250 to −350 was expected. |
| WC4 the store | Structure met; rate not | F18. |
| WC5 docstrings | Partly | 2,050 lines removed, 1,527 added by the programme itself: net −523. |
| WC6 tests | Not met on three of four counts | Section 5. |
| WC7, WC8 split and weight rules | Met | Later slices did not follow "one home per rule". |
| WD1 validation gate | Partly | F1, F8, F9. |
| WD2 agreement gate | Partly | F7. |
| WD3 unit cube | Met | The right decision (section 7). |
| WD4, WD5 region and confirmation | Met | |
| WD6 sparse columns | Partly | F12, F16; no count-aware treatment. |
| WD7, WE1, WE3 mapping and `--store` | Met | Mapping 2 verified across platforms. |
| WD8 report | Partly | F17. |
| WE2 adoption | Met, and shown on a clone of the campaign store | F22; each rebuild after a commit needs its own adoption. |
| WF1 `compare` | Partly | F14. |
| WF2 `plant` | Partly | F3, F5, F6. |
| WF3 `model_run` | Met | Identity probed and sound. |
| WF4 `predict` | Partly | F2; JSON only. |
| WF5 selection | Partly | F15. |
| WF6 one-sided targets | Met to the letter | F11. |

### The vision's five answers

| Answer | State | What stands in the way |
|---|---|---|
| Attribution | Delivered | The summary is hard to read (F17). |
| Consistency | Delivered with a hole | The posterior does not finish at defaults (F4, F10); the gate that should precede it judges nothing as shipped (F1, F9). |
| Consequence | Delivered with a hole | The one validation number is biased (F2); output is JSON with no units or central value and is not in the report. |
| A benchmark | Delivered | The agreement label proves less than it reads (F7). |
| Comparison | Narrow | Same fit, same parameters only (F14). |

### The principles

Principles 1, 2, 4 and 6 are met; the exceptions are named above. Principle 3 waits on phase G, as planned. **Principle 5 is the least met**: "the cost of a question is knowable before it is paid" has no support beyond one cost line in `predict` (no run-count line, no dry run, no step estimate; a default benchmark is up to 3,069 runs and the reader must assemble that from the manual and `--help`), and "no code, format or document that nothing uses, and one home for each rule" is breached by the items in section 4. Principle 7 is met in mechanism and not in effect: the gate is off as shipped, and the planted-truth control refuses two of the three shipped models and can pass having tested nothing. The vision's own "not yet delivered" list omits both.

### Is a Campaign Manager empowered?

The cold walkthrough is the evidence. **Worked**: the spec, fit and check written from the manual loaded first time; `select` and untargeted statistics behaved as documented; `--store` kept everything out of the checkout; every command printed where it wrote and a verdict line; both refusals met were fixable from the message alone; total cost was 636 runs and ten minutes. **Did not**: no guidance on design size or thresholds; no way to know a command's cost beforehand; the posterior never converged and could not be extended; `validation verdict: pass` with a declared criterion unjudged; `compare` under a second fit refused after the synopsis offered it; `plant` could not be planned from the text. Its verdict, which I share: mechanically yes, scientifically not yet. The three things most needed are sizing and cost guidance with a cost line on the commands that launch runs, a posterior that finishes and carries its state into every output, and a five-answer walk-through in the manual.

Under the lean stance the test is not whether the bench covers the campaign. It is whether a Campaign Manager can tell quickly what is covered, and build the rest. On the first it fails today: the walkthrough found `compare`'s limit by spending a validation and a region, and `plant`'s in a refusal list. On the second the mechanism is good (the agent declared a selected statistic and an untargeted one with no extension file, first time) and the documents are not (F28, F29).

## 4. Weight and Simplification

| | Before (`30e604a7`) | Now | Programme's expectation |
|---|---|---|---|
| Package lines (code / docstring) | 28,332 (17,223 / 7,428) | 33,699 (22,474 / 6,905) | Near 24,000 |
| Test lines | 27,985 | 39,532 | Near its present size |
| Manual, words | 10,738 | 22,184 | Not stated |
| All prose (manual, module docstrings, launcher), words | about 43,650 | about 43,500 | Lower |
| Suite wall time | 8 to 9 min | 10.9 min | Under about 5 min |

Where the 5,251 new code lines went: 2,049 in the four new commands (estimated at 1,430 lines in all; landed at 3,191), 1,663 in new functions of existing modules (about 500 of them readers and guards), 1,045 in growth of existing functions (`cli.build_parser` alone 396 to 596). Refusal density did not rise (7.9% of code lines, was 8.4%); the growth is proportional to capability. **The capability weight is real and should be accepted; the package will not return to 28,000 with thirteen commands.** Two lessons: feature slices were estimated at half their size, and the tightening steps moved prose (launcher and docstrings into the manual) more than they cut it.

Ranked simplifications. All are behaviour-preserving unless marked; a code edit to one of the fourteen identity files re-records a fingerprint and bumps nothing.

| # | What | Lines | Note |
|---|---|---|---|
| 1 | Delete `t/lm_polish_base.py` | −381 tests | |
| 2 | Module docstrings to the algorithm's definition and a pointer; `component_contracts.py` and `extensions.py` restate the Protocol docstrings and the Developer Guide | −700 to −1,100 | Free in identity files; with F28 |
| 3 | `cli.py`: fourteen handlers repeat one `except` ladder; map error class to exit status once, share the common options | −150 | A `StoreError` from `region` or `report` becomes a message, same exit |
| 4 | One `read_json_object` in `store_files.py` for about 20 read, decode, parse, check sites | −80 to −120 | Messages become uniform |
| 5 | Delete the record scan and build check (F18) | −45, −110 tests | Removes an unreachable refusal |
| 6 | Remove the dead `Thresholds` judge in `validation.py`; port its controls to `judge` | −75, −40 tests | Also closes the gap that the gate's own controls never reach `judge` |
| 7 | Reader checks that defend only against hand-edited artifacts (overflow, range and order checks, the BOM check) | −60, about 26 table rows | Hand-edited files only |
| 8 | One home each for the small helpers written three to five times (finite-or-None, is-number, SHA-256 of bytes and of a file, canonical JSON, dotted-field access, strict YAML values) | −150 | |
| 9 | Drop the unused `helpers` parameter of `reducer_set_identity`; six callers load Mimic's plot helpers only to pass it | −35 | Fingerprint re-record |
| 10 | Names only tests reference (`search.run_search`, `swarm.minimise`, `posterior.log_prior`, `polish.TRR_STOP_REASONS`) | −80 | |
| 11 | `compare.py`: the interval self-check that is not a comparison; a per-section source in place of a wrapper on every number | −115 | Changes `compare.json` |
| 12 | `plant.py`: the `--mapping` option, the pre-correction scoring path, the second `--out` rule, private copies of spec helpers | −70, −100 tests | Removes an option |
| 13 | Move the fingerprints out of `code_versions.py` into its test, so a hashed-file edit stops forcing a package edit | −15 | |
| 14 | Split `adopt._adopt_locked` (180 lines, complexity 45) into its five phases; give `benchmark._finish` a context object for its 14 arguments | about 0 | |

Together about 1,500 to 2,000 package lines. The import graph has no module-level cycle; `compare` and `plant` import `report.load_inputs`, using a command module as a library, which should move when `report` is next touched.

## 5. Tests

**The suite is not padded, and it is still too heavy.** A stratified random sample of 72 methods, read in full, found 92% would catch a plausible defect; the convention of a passing and a failing control is applied where it matters (coverage, sharpness, R-hat, volume, Sobol indices, W1). The weight is capability at about 30 lines a test with nothing table-driven: the three test-wording slices netted +10 lines against a target of −1,500 to −2,500, because their contract froze the test count and made tables optional. Assertions that pin text rose from 448 to 514; refusals are now mostly rewordable (four of five sampled), printed output is not (about 56 assertions pin the `run` summary line).

Against the style guide's rule that a case must assert an outcome a plausible defect would change, these do not earn their place:

| What | Lines |
|---|---|
| `test_store.py`: tests that pin implementation since the run-path fold (a read-once test that inspects stack frames, manifest call counts, `TestStoreImportGraph`, three of four `TestRunSetUnchanged` cases), and duplicates (one signal-handler test appears twice with identical bodies at `:1243` and `:4784`; four "refused key runs nothing" cases) | −900 to −1,100 |
| `test_environment.py` and `TestEnvironmentRecord`: 473 lines for a 189-line record nothing reads | −250 |
| Controls that cannot fail for their stated cause (`test_polish.py:1121`; two full benchmarks in `test_c4` to prove that bytes holding a clock differ; `test_posterior.py:1696`, constants against themselves) | −50 |
| `TestImportBoundary` (misses relative and transitive imports): replace with a 12-line subprocess check | −25 |

**Suite time**: 49% is `test_benchmark.py`. Since the unit-cube slice every fixture benchmark polishes in 13 dimensions, an artefact of a fixture that used to hold 11 of them at zero width. With two searched parameters in the fixture (executed) `TestSearchControls` falls from 142 s to 41 s, the command and gate classes from about 90 s to 40 s and `test_confirm.py` from 64 s to 26.5 s; two assertions of the literal 13 need changing; 13-D polishing stays covered in `test_polish.py` and the with-Mimic test. Sharing two fixtures that are rebuilt (`ScoreCase` twice, `ReportCase.build` three times) saves about 37 s. Together the suite comes to about 370 s for about 30 lines. `AGENTS.md:50`, `Makefile:520, 829` and `docs/DEVELOPER-GUIDE.md:1898` say "about 5 min" and `CHANGELOG.md:122` says nine.

**New tests this review asks for, and no others**: the sharpness floor (with F1); a `predict` control with run noise that goes through `judge_pairs`, replacing the one that bypasses it (F2); one selected statistic in the reducer-set golden (F27); one planted control that passes on a toy model and fails when the emulator is sabotaged, replacing hand-built PASS fragments (F6). Net test lines fall by about 1,500.

## 6. Documents

The manual is accurate and has no route. Of its 22,184 words, 26% sit in refusal and exit-status sentences, 24 paragraphs exceed 200 words, and the only path for a first reader is 580 words covering the original loop: `adopt`, `predict`, `compare` and `plant` are absent from it. The walkthrough agent's estimate was one part "what to do" to three or four parts refusals and invalidation, and nothing on what to do after a bad outcome that is not a refusal. Option rules now have three homes (manual, `--help`, module docstrings).

Proposal, to about 9,500 words with a separate reference of about 7,000 and about 5,000 cut:

- **Keep in the manual**: what it answers (the vision's five); setup; a walk-through of about 1,200 words in the order a campaign runs, planted control first on a new model, each step with the line to look for and what a negative answer means; a new "reading the outputs and what it costs" of about 1,000 words (the validation verdict, convergence, a vacuous agreement, `on_face`, runs per command, design sizes); the spec, fit and store sections trimmed; each command as a synopsis, a few sentences and its limits first; a short section on building one's own additions (F28, F29).
- **Replace** the per-command exit-status bullets (2,470 words) with one rule: 1 is a refused input, named, nothing written; 2 is a run or store failure, stored runs remain; exceptions only.
- **Cut** the module map (711 words, a copy of module docstring first lines) and refusals reachable only by hand-editing a stored file.
- **Move** stored-file field lists and refusal catalogues to a reference file.
- `docs/USER-GUIDE.md`'s thirteen-command list is a third copy and should point at the walk-through.

## 7. Decisions in Hindsight

### The plan's decisions A to P

| Decision | Verdict | Reason |
|---|---|---|
| A verdicts exit 0 | Keep | Stable JSON verdict fields exist. Fix the overload of exit 2 (F23). |
| B validation in the fit | Revise | The 200-pair rule (F1); one-sided sharpness (F8); shipping no criterion while removing the vision's caveat (F9). Keying records by fit identity is right. |
| C agreement gate keeps its rule | Revise | F7. |
| D search the unit cube | Keep | Executed on a 13-parameter synthetic: with the optimum inside the region's box, the same bests at the same cost; with it six widths outside, the box-era search stops on the wall at a score of 13 to 30 and the gate says "agree", the cube-era search finds 0.02 to 0.16. The PM's worry that polishes became full-dimensional and coarser is a test-fixture artefact: real polishes were always 13-D and starts are still posterior draws. |
| E the region states its numbers | Keep | `stop_met` should respect its intervals. |
| F confirmation takes `--fit` | Keep | Default it to the fit the benchmark records. |
| G sparse columns opt-in | Partly | F12, F16. |
| H mapping 2; deferrals | Keep | Verified across platforms. Deferring rounding and array emulators was right: loading an emulator checks library versions and file hashes, so an upgrade strands it loudly. |
| I `--store` | Keep | Add `--b-store` (F14). |
| J adoption by verification | Keep | Works on real builds. F22. |
| K run-time input rules | Keep | Complete and right. |
| L deletion; never replace `benchmark.json` | Revise the comparison | F23. |
| M widths from the summary | Keep | |
| N no structured error key | Keep | |
| O phase F absent when unused, with narrow scopes | Keep the rule; widen three scopes now | Identity hygiene held exactly. The narrow scopes were a sound first cut. `compare`, the `plant` driver and a fraction have since met the vision's test for building (batch 4); lift F3. |
| P the tail | Disappointing | Net −523 docstring lines and +10 test lines. |

### The owner's decisions

| Decision | Verdict |
|---|---|
| Adoption by verification, exact equality, same-platform (2026-12-04) | Sound, and now proven on real binaries. Consequence to plan for: every rebuild after a commit has a new hash and needs an adoption of 2d+1 runs (29 for `sage16`, roughly 40 CPU-minutes at campaign scale); a dedicated calibration build avoids it. `rescore` and `predict` run nothing and should not need the binary to be a member. |
| Work on `bench/programme`, each slice reaching `main` through a pull request so CI runs on Linux; Developers commit and never push (2026-12-04, 05) | Sound, with one gap: 81 commits accumulated with no Linux run. Push now. |
| Keep the T4 emulators until the estimator landed | Vindicated: the T4 re-check used them. Keep them once more for the sampler trial (F4). |
| Re-run T4 with the higher cap (2026-12-06) | Sound. It settled T4 by every rule and measured what the default cannot do. |
| The four general capabilities join the tool | Sound. Each is delivered with a qualification (F2, F11, F15, F17). |
| Two plans under a PM; phases C to F as one plan of forty slices (2026-12-05) | Sound for throughput: 40 of 40 accepted in 58 hours with no stop. One cost: the lean rule governed scope and not the contracts, so capabilities landed at 2.2 times their estimates. A plan of this size needs a line budget per phase, and contracts that are themselves lean. |
| Review protocol: decline findings that add bloat; stop review spirals after two rounds | Sound, and it held the reader slices in check. It was applied finding by finding, not as a budget, so each correction round still added tests. |
| "No over-testing" (stated at Slice 18) | Sound. It came after 17 slices; in a future plan it belongs in the standing requirements with a number. |
| Discrepancy method, ranges, the vision's own file | Not yet exercised (phase G), or done. |

## 8. The PM's Record

The record is accurate and the PM's judgement was good. Where the PM overrode the plan (keeping the set-by-set comparisons, placing the manifest update outside a `finally`, moving the `column_sigmas` label check to parse time) the reviewers found the PM right each time. **Of the 45 delegated readings, all are accepted except the two below (D-S25-2 and D-S27-1's cost note).** Residuals not listed here are accepted as recorded: they concern hand-edited artifacts, contrived magnitudes or wording.

**Disagree with the PM's ruling or framing**

| Item | Ruling |
|---|---|
| Owner's attention, Slice 20: the cube frees every parameter and coarsens the polish | Wrong premise; a fixture artefact. Keep the cube; fix the fixture (section 5). |
| Owner's attention, Slice 25: floored rows pull the variance scale down | Wrong cause. Excluding floored rows changes nothing; the scale is undetermined whenever counting noise dominates (F12). |
| Owner's attention, Slice 17: unjudged sharpness, left to fit-authoring guidance | Fix in code (F1); `min_runs` does not guard against missing values. |
| Owner's attention, Slice 30: alternatively state that 0.90 is nominal | Fix the calculation (F2). |
| Slice 33 owner question (a): a vacuous PASS is contract-conformant | It needs a third state (F5). |
| Slice 33 owner question (b): record the 99.74% containment level | Make it a rule key (F5). |
| T4 note: decide the default cap | Raising the cap is the wrong fix (F4, F10). |
| Deferred: a lazy record scan at command start | Do not defer; delete the check it serves (F18). |
| D-S25-2: the read-out governs, amend the vision's sentence | Change the read-out (F16), which makes the sentence true. |
| D-S27-1: fixing "every galaxy" re-records fingerprints | It does not. Fix the five sentences. |
| Slice 9: refuse BOM-less UTF-16 with `detect_encoding` | Delete the BOM check instead. |
| Slice 16 amendment: let a kind declare its measured fields | Do not build for a case nothing has. |
| Slice 38 criteria miss: 42 bare `assertRaises` | 23; the other 19 are correctly bare. Fix when a file is next touched, not as a slice. |

**Closed by this review**

- Slice 10 observation (the fixture benchmark is not reproducible): not nondeterminism. Two runs give the same emulator, best key and score; only a temporary path inside the spec bytes differs.
- Owner's attention, Slice 31 (exact mapping-1 floats on Linux CI): the control passes in CI on Linux, as three Linux containers had predicted.
- Slice 23 (a broken `module_info.yaml` exits 2): not reproducible; it exits 1.
- Slice 2 and Slice 22 text residuals: fixed by the docstring slices, verified.
- Slice 32 scientific gap (planted run's executable unchecked): recording is enough; a mismatch biases toward FAIL. Add a comparison at build time when `plant` is next touched.

**Fix now (each a few lines; batch as one text slice and one code slice)**

- Slice 32 plan defect: call `check_truth` when points are chosen, so an endpoint is refused before its run.
- Slice 16: write `finite_stored_values` for transform-free kinds while no store holds a lineage.
- Slice 18: a record under a fit with no criterion is listed as malformed; say "not judged (no criterion)".
- Slices 19 and 29: call the interval "nominal 95% binomial, sampling only" (measured conservative: 0.957 to 1.000).
- Text: `README.md:283` (a region without a wave does write), `:550` (the planted calibration does not reuse the emulators), the `vacuous_reason` sentence, "1 other run keys" at `mb/store.py:673`, the two-sided formula in the `region.py` and `posterior.py` module docstrings, the plant rule file's header, stale docstrings at `mb/search.py:127` and `mb/swarm.py:25`.

**Follow-up, when the code is next touched**: the posterior draws held for a whole benchmark (3 lines); shared test fixtures out of `test_benchmark.py`; mapping-1 designs verified within one ulp from Linux; write-only record fields at the next record-format change. The deferral of F17 (reductions not bound to their attempt) stands: the narrowed retry rule closes the only path.

## 9. Recommendations, in Order

**Now, no code (done 2026-12-08).**

- **Pushed, and draft pull request #19 opened.** Linux CI is green at `90952d2a` after two test fixes (section 1). The pull request is left as a draft and unmerged: merging is the owner's call, and this review's verdict stands until batch 1.
- **`adopt` on a clone of the campaign store: it admits a freshly built binary.** A copy-on-write clone of the store, a binary built from `3c722174` for `sage16` on `millennium` (`7905c305…`, against the campaign's `82ef2c8c…`): 29 evidence rows of the 1,280 in `design` re-run, 12,035 reduced values compared over the six statistics, largest difference 0.0, exit 0; then `run --set design` reused all 1,280 rows and ran nothing. The real store was verified untouched. The clone, the build and the logs are under `/Volumes/Scratch/calibration-campaign/workspace/adopt-check/`. What it also showed is under F18.
- **The T4 emulators and clones are kept** for the sampler trial.

**Batch 1, correct (before the work is called done).** F1, F2; F3; F5; F11; F12; F13; F18 to F23; the P3 guards; the "fix now" list of section 8; the limit statements and seams of F6, F9, F14, F15, F28 and F29. About 400 lines changed, much of it text, with the four tests named in section 5.

**Batch 2, the posterior (before phase G's re-analysis).** The sampler trial (F4); progress, projection and carried convergence state (F10); the memory fix. If the trial fails, the manual must say that a 13-parameter posterior needs `--max-steps 1000000`, about 13 GB and up to 12 hours.

**Batch 3, lighten.** Section 4's list, section 5's deletions and fixture changes, section 6's manual. Expected: package about −1,500 to −2,000 lines, tests about −1,500, manual to about 9,500 words, suite to about 6 minutes. Correct the stated suite time in the three documents.

**Then** phase G and phase H as programmed. Phase H's skill should take its cost and sizing guidance from cost lines the commands print, not from prose alone.

**Batch 4, build out (after batch 3, so the new code lands on the lighter base; the agreement margin earlier, before phase G).** The six items marked *Build now* in *Build now, or leave it to the Campaign Manager?*: the wider `compare`, `plant run`, the relative agreement margin, the sensitivity summary and `predict` table, a spec-level hold, and a fraction as a shipped extension. About 550 to 650 lines, each slice with a line budget.

**Leave.** `adopt --origin`; prediction over a region with no posterior; a `predict` section inside `report`; columns masked by expected count; a general numerics key; cross-platform stores. Extending a posterior in place is decided by the sampler trial.

**For the owner to decide.**

1. Whether to trial and adopt a new sampler move (F4). Recommended.
2. Whether the shipped provisional fits gain a `validation:` block with starting values, so the walk-through is gated (F9). Recommended; it gives them new identities, and they are marked provisional.
3. Batch 4 as a whole, or with items struck. Recommended as listed; the fraction is the first to drop.
4. The agreement gate's relative rule (F7): what margin, relative to what. It needs a short study on the stored benchmarks before it is declared, and it should be declared before phase G.
5. Cost before it is paid: a run-count line before `run`, `benchmark` and `plant` launch anything, and a projected step count from `region --posterior`. Recommended; small, and the unmet half of principle 5.
6. Splitting the manual into a manual and a reference file (section 6).
7. The reference Python version (F30). **Decided 2026-12-08: Python 3.12 throughout; done.**



## Contract Defects

The plans are self-consistent. This review's first version listed six of the programme's done-whens as narrowed by Plan 2 with no recorded decision. On re-reading, most were deliberate and recorded, in line with the lean stance:

- **Recorded and deliberate**: a fraction of a selection (decision O; Slice 27's non-goals); a `plant` driver (non-goals of Slices 32 and 33); `compare`'s equal fit and parameters (Slice 29's contract); the record scan (the handoff's *Deferred deliberately*, though F18 shows the scan serves nothing).
- **A recorded rule whose consequence was not seen**: decision B's 200-pair floor on sharpness, under which the programme's own control ("the ×4 inflated control fails the gate") passes unjudged (F1).
- **Not recorded as a narrowing**: Slice 31 lists "SubSteps as a range" as an input, against the programme's "acceptance test for any new model" (F3); Slice 38 froze the test count and made tables optional, against the programme's "168 refusals table-driven" and −1,500 to −2,500 lines (section 5).


## Open Questions

- Does a differential-evolution move keep its advantage on a real emulator posterior, with its hard wall and a likelihood that steps where the nearest run changes? Only the trial answers it.
- What are the real ratios of run variance to band variance on the T5 region? They decide how wrong the stored `predict` rates are (F2).
- Is a noise-free plant what is wanted? It tests displacement of the truth, not coverage.
- On the real model, do swarm generations 2 to 12 (594 runs) earn their cost? On a unimodal synthetic they bought nothing.

## Coverage Summary

- **Scope**: the whole of `mb/` and `t/` as changed since `1950f720`, the manual, the bench's vision, the bench sections of the guides, both plans, the programme, `HANDOFF.md` in full and the PM's notes file.
- **Dimensions**: requirements and design fit, correctness, boundary conditions, state and resources, interfaces, concurrency, numerical and statistical validity, performance, tests, diagnosability, portability, maintainability, documentation. Security was not examined beyond path handling.
- **Executed**: the gates of section 1; about 70 probe scripts across the areas; a real `adopt` with a second real build; mapping probes in three Linux containers; a cold end-to-end calibration of 636 real runs; three read-only reads of the campaign store by the lead (emulator scale flags, posterior acceptance fractions, the executables its records name).
- **Not examined**: the internals of `polish.py`, `swarm.py` and `search.py` beyond the cube question; `sensitivity.py`'s numerics; `observations/`; several test files beyond sampling (`test_training`, `test_multi_emulator`, `test_polish`, `test_swarm`, `test_search`); the suite on native Linux; any claim that needs the real model at campaign scale. Lint coverage is ruff and the formatter only; pyflakes is not installed.

## Verdict

`FAIL` on F1, F2 and F4 as the tree stands. With batch 1 and the sampler trial done: `PASS WITH RISKS`, the risks being the weight (batch 3) and the decisions of section 9.
