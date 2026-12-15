# Calibration Campaign: Post-Campaign Review

**Purpose:** The record of the post-campaign review of the campaign `calibration`, the standing vision for the bench, and the work programme that follows from both. A fresh session should read *The Bench: Vision* and *Start Here*, then section 13, with section 3 (the findings every work item cites) and section 11 (the cleanup plan) beside it.
**Status:** Review complete, 2026-12-04. The owner decided the open questions the same day (section 13, *The owner's decisions on the programme*). WA1 and WA2 are done: CI on Linux found four bench tests that pinned macOS's floating point (fixed on the branch in `f1e5c875`, the product's own portability defect recorded under WE3), pull request #17 then passed, and `integration/calibration` is merged into `main` as `30e604a7` with the frozen head tagged `calibration/frozen`; the merged tree passed every gate. The first plan (phases A and B), `docs/dev/BENCH-PROGRAMME-PLAN-1.md`, ran on 2026-12-04 and was merged as `6cd70cd3` (pull request #18) on 2026-12-05. The second plan (phases C to F, one plan by the owner's decision of 2026-12-05) ran under a Project Manager from 2026-12-05 to 12-07 (forty slices). A post-implementation review of both plans followed on 2026-12-08; the owner accepted every finding and recommendation, all were implemented the same day and checked by an external panel, and the result reaches `main` through pull request #19. **Phases A to F are therefore done, and phase H's skill (WH1, `mimic-calibration`) was written and reviewed on 2026-12-08 as well; phase G is what remains** (`docs/dev/MIMIC-DEVELOPMENT-PATHWAY.md`, *Where Things Stand*, lists them with what the programme learned for each). Both plans and the review are archived (`archive/dev-plans/`). The T4 re-check of *After the first plan* step 1 is done: on the recorded chains the corrected estimator fails T4's pre-declared ESS condition at all three points, because those chains were too short (3 to 25 autocorrelation times); re-run to convergence under the corrected estimator and stop rule (355,000 to 1,000,000 steps with the sampler of the time), all three points pass every gate, with no verdict moved, so T4's science verdicts stand. The T4 clones (`/Volumes/Scratch/calibration-campaign/workspace/t4-recheck/`, about 37 GB of copy-on-write clones, whose P2 clone also holds the region directory of the 2026-12-08 sampler trial) and the clone the `adopt` check ran on (`.../workspace/adopt-check/`) are scratch, kept until the owner removes them. Step 5's backlog items are in `docs/dev/MIMIC-BACKLOG.md`. WA5 is done for the "remove now" tier (decision 3): 55.7 GB moved to the volumes' Trash (the space returns when the owner empties it), the four receipt directories, the T4 emulators and the planted store kept; the 28 node branches tagged `archive/calibration/<node>` (local tags, as for `sage26`) and deleted; the two worktrees removed and `integration/calibration` deleted locally and on `origin`. Left to the owner: the twelve `campaign-worktrees/calibration/calibration-*` trust entries in `~/.claude.json`, and `git gc` in the dossier if it is archived.
**Scope:** The campaign `calibration` (dossier `~/Local/git-repos/campaigns/calibration`), its product on `integration/calibration` at `df0177cd` against the base `d181c887` (142 files, +60,621 / −15,912), the Campaign Manager's notes (`work.md` *Post-campaign review* and the child handoffs' residuals), and every decision the owner made during the run (`decisions.md` D1–D34).
**Method:** the `code-review` skill, with `code-simplifier` as a secondary pass. Seven independent reviewers each read one module group in full with its tests (store and capture; spec, design and reducers; observations, targets and fits; emulator, validation and sensitivity; region, posterior and rescore; benchmark, swarm and polish; CLI, report and documents), one took the structural and simplification view with the `code-health` skill, and one re-ran the gates in a fresh clone. I read the brief, the owner's notes, all 34 decisions, the four acceptance-audit rounds, the evidence log, the findings, the retrospective and the CM's notes, checked the T4 and T5 numbers against the stored artifacts, and spot-checked the reviewers' highest-impact claims against the code. A finding marked *executed* was reproduced by running code or by recomputing from the campaign's stored records; *read* means established from the source only.

---

## The Bench: Vision

*Agreed with the owner on 2026-12-04 as the standing statement of what the bench is for. It is written so that the purpose need not be re-explained in each session. The owner has decided it becomes part of the bench itself, in `bench/mimic-bench/`: recommended as its own `VISION.md` beside the manual, as Mimic's own vision sits beside its guides (work item WA6); until that file exists this is the copy of record. Principles 5 and 6 and parts of 7 describe the bench the work programme delivers, not the bench as it stands on 2026-12-04: identities by version, shared stores, no unused code, a cost knowable beforehand, the validation criterion in the product, and the planted-truth control, prediction and comparison as commands are all items of section 13. It follows the principles of `docs/VISION.md` wherever they apply, and names the one it follows beside each of its own.*

### Vision statement

The bench is Mimic's instrument for finding out what a model can and cannot do against data. Given a model package, a parameter space, and declared statistics and observations, it answers a small set of general questions with answers that can be defended:

- **Attribution.** Which parameters, and so which prescriptions, shape which statistics, in which direction and by how much, and which do nothing.
- **Consistency.** Which parameter choices agree with a declared set of observations to a declared tolerance, how tightly each is pinned, which trade against each other, and whether any choice agrees at all.
- **Consequence.** What the consistent choices imply for statistics that were not fitted.
- **A benchmark.** One justified parameter set, confirmed by real runs, with its fit to what it was fitted to and to what was held back.
- **Comparison.** How two models, or two versions of one, differ, calibration against calibration and never point against point.

It is a general tool of the subject, model-agnostic as the core is physics-agnostic. It is used by a Campaign Manager, or by a person, in science campaigns and exploration on Mimic: on a new model or a refined one, against whatever observations the question needs. No one model, question or paper owns it.

### How it is used

A campaign brings a science question. The Campaign Manager turns it into a model (existing, modified or newly built), the statistics the question is about, the observations that anchor it, and a definition of what counts as a match. The bench then does the general part: it runs the model, stores every run once, emulates the statistics, attributes, constrains, predicts and compares. The Campaign Manager does the particular part: it builds the modules or the model, finds and tables the observations, sets the standard and commits it before the run that decides it, writes any statistic or target peculiar to its question as an extension, and judges and words the verdict.

Three kinds of question show the range. They are illustrations, not a specification.

- **Change the physics and ask what follows.** Implement a paper's prescription as a new module in an existing model, then say what it does to some population, over the parameter choices that keep an agreed fit to agreed observations.
- **Build a model for a purpose and ask what is possible.** Construct a model in several designs, fit each to its anchors, and say which designs can match a further set of observations and whether any of those observations cannot be matched by a model of that kind.
- **Attribute and repair.** Find which prescription most affects a population statistic, whether fixing it damages others against a fixed set of anchors, and whether a change can be isolated that helps with little effect elsewhere.

### The boundary

**The toolkit solves the general problems; the Campaign Manager solves its own.** A capability belongs in the bench when several different campaigns would need it. Anything particular to one question is the Campaign Manager's to build in its campaign, as an extension or a script, and the bench's job is to make that easy, not to anticipate it. The bench will never cover every case and should not try.

In: running and storing, emulation and its validation, sensitivity, the consistent region and its posterior, prediction over a region, the benchmark search, held-back checks, comparison of calibrations, the planted-truth control, selections and limits on statistics, the shared observation tables and their conventions. Out, unless a second campaign needs it: any one model's statistics, clustering, luminosities and colours, new samplers, the search over model designs, and the scientific verdict.

### Principles

1. **A model-agnostic instrument** (`docs/VISION.md` principle 1). The bench names no model, no statistic peculiar to one, and no observation. It drives `./mimic` only through run files, stays outside the core, and never changes a package's physics or its output.
2. **Composed at use from registered parts** (principle 2). Statistics, targets and error models are registered components; a campaign's own are extension files that need no edit to the bench. A structural choice (a switch, a pipeline, a set of modules) is fixed and declared for a calibration, and two structures are compared as two calibrations.
3. **Declared, not buried** (principle 3). The spec is the source of truth. Parameter ranges live in the package's metadata, each with its reason. Each observation has one source that states its paper, units, conventions and what its errors mean, and its conversion is declared where it is used. What counts as a match (the statistics, their weights, tolerances and discrepancy) is a file of its own, separate from the runs, so it can be revised without paying for them again.
4. **One coherent chain** (principle 4). One store of real runs feeds one emulator of the statistics, never of a fitness, and every analysis reads that. The real model has the last word: a benchmark and every confirmation are real runs.
5. **Bounded cost and explicit ownership** (principle 5). Every real run is stored once with its provenance and reused by whatever asks next. The cost of a question is knowable before it is paid: the runs it needs, and whether its statistics will contain enough objects. The store owns the runs; every analysis is derived from it and can be remade. The tool carries no code, format or document that nothing uses, and one home for each rule.
6. **Reproducible, traceable answers** (principle 6). Every reported number resolves to a stored artifact that records what produced it. Identities are explicit versions, not the bytes of a source file. A store can be shared between campaigns, branches and machines wherever the model's output is shown to be the same.
7. **Fail early, and earn trust before use** (principle 7). Specs are validated strictly before a run starts. An emulator is used only after it passes, on real runs kept out of its training, a criterion declared beforehand. On a new model the instrument first recovers planted truths. Every function that computes a reported value has a control that it passes and one that it must fail. A negative answer is an answer: an empty region, an unconstrained parameter and "best attainable, not consistent" are results, stated as plainly as a fit.

### What it is not

- Not an optimiser that returns a best point whatever the data constrain.
- Not a model builder; models and modules are built with Mimic's own tools.
- Not an orchestrator; the campaign engine runs campaigns and the bench is one of the tools it reaches for.
- Not the holder of conclusions; findings and verdicts belong to a campaign's dossier.

---

## Start Here (for a fresh session)

**What this document is.** The single record of the post-campaign review of the campaign `calibration` and of the owner's decisions about what follows. It is written to be picked up cold. Sections 1–11 are the review as delivered; section 12 answers the owner's follow-up questions; **section 13 is the authoritative work programme** and supersedes the ordering given in section 10 and in the closing paragraphs of sections 12.2 and 12.3 where they differ. Work items carry a `W` prefix (`WA1` … `WH2`) so that they cannot be confused with the owner's decisions `D1`–`D34`, the dossier's evidence entries `E1`–`E29` or the brief's targets `T1`–`T8`.

**First act of a fresh session.** Phases A to F are done and merged (the *Status* line above); the work that remains is phase G of section 13 (phase H's skill is written; the last of WH2 falls out of phase G), as `docs/dev/MIMIC-DEVELOPMENT-PATHWAY.md` gives under *Where Things Stand*. The owner's decisions are at the end of section 13; decision 5 governs phase G. The bench as it now stands is described by its manual, `bench/mimic-bench/README.md`, not by sections 3 to 12 of this document, which describe it as the campaign left it. The owner has authorised commits, pushes and the merge for this programme; deletion still follows the cleanup decision (decision 3), and no other branch is created unasked.

**State on 2026-12-04.** Nothing has been merged, pulled, changed or deleted. The product is on `integration/calibration` at `df0177cd`. Local `main` is at `d181c887`, the campaign base. **`origin/main` has moved on** to `31164923`: five commits of 2026-11-24 to 27, documentation only (`CHANGELOG.md`, a new `CITATION.cff`, `README.md`, and three files under `docs/dev/`: the architecture document, the backlog and the pathway). They were fetched for this review and not pulled. None touches `bench/`, `observations/`, `plot/`, `models/`, `src/`, the `Makefile` or any identity-hashed file, and a trial merge of `integration/calibration` onto `origin/main` (`git merge-tree`, nothing checked out) is clean; `CHANGELOG.md` and `README.md` are changed on both sides and merge without conflict. So the campaign's merge is no longer a fast-forward: `main` is brought up to `origin/main` first, then the branch is merged with a merge commit (work items WA1 and WA2). The copies of the three `docs/dev/` files read during this review were the older local ones. SAGE26 v1.0 has not landed on `origin/main`. This file is untracked.

**Where things are.**

| Thing | Path |
|---|---|
| The product at the final head (a git worktree) | `~/Local/git-repos/mimic-calibration` |
| The campaign dossier (brief, decisions, evidence, findings, receipts, the CM's notes in `work.md`) | `~/Local/git-repos/campaigns/calibration` |
| The owner's notes on what the instrument is for | `inputs/owner-notes.md` in the dossier |
| The run store (22,272 runs; do not edit by hand) | `/Volumes/Scratch/calibration-campaign/workspace/store/sage16-millennium-0-7` |
| The only binary whose hash matches that store | `/Volumes/Scratch/calibration-campaign/workspace/sage16-calibration/mimic` |
| The campaign's own scripts (trust control, comparison, runners) | `nodes/n13c-t4/scripts/t4.py`, `nodes/t10-compare-script/impl/pass4/t5cmp.py`, `nodes/n14-demo-ss10/run.sh` in the dossier |
| The reviewers' experiment scripts, logs and the brief they worked to (evidence for every finding marked *executed*) | `archive/2026-12-04-calibration-campaign-review/` in the main checkout |
| How a Campaign Manager is meant to use Mimic's tools | `docs/dev/AGENTIC-SCIENCE-ARCHITECTURE.md` |

**What the owner has decided in this review (2026-12-04).**

1. **The instrument is a general tool, not a paper deliverable.** It is a tool of the subject that a Campaign Manager uses in science campaigns and exploration on Mimic, on new models and refined ones, against whatever observations the question needs. Preparing results for the Mimic paper is only its first exercise. Judge every piece of follow-up work against that use.
2. **The tool comes first, the skill second.** A skill that interfaces the bench into the Campaign Manager's toolkit is wanted, and is written once the tool is right.
3. **The toolkit solves the general problems; the Campaign Manager solves its own.** The framework is not meant to cover every case. A capability belongs in the tool when several different campaigns would need it; a one-off is the Campaign Manager's to build in its campaign.
4. **The over-built parts are to be tightened and the under-built parts corrected**, so that the tool's weight does not become a problem as it grows and it stays effective (section 12.2 and 12.3; programme in section 13).
5. **The four general capabilities the example campaigns exposed join the tool:** prediction over a consistent region, a selection on a statistic, one-sided targets, and a sensitivity summary (section 12.5; work items WF4, WF5, WF6 and WD8). Rare populations are handled under WD6.
6. **The bench has a standing vision** (the section above), and follows `docs/VISION.md` where it applies. It is to live in the bench itself, in the manual or as `bench/mimic-bench/VISION.md` (work item WA6; the second is recommended).

**Rules for whoever picks this up.**

- Edit none of the fourteen identity-hashed files (finding 3) until the digests are frozen (work item WA3). That includes `plot/mimic-plot/hdf5_reader.py`, `plot/mimic-plot/output_schema.py` and `observations/mimic_observations.py`.
- Do not squash or rebase the campaign's history (section 8, D21).
- Do not delete the campaign binary or the store; section 11 says what may go.
- The owner's decisions on the programme are at the end of section 13. The phase A table's *Needs the owner* column records what needed the owner before those decisions; the owner has since given the word for each.
- `campaign-policy.json` protected the `Makefile`, `sage16`'s physics, `tests/framework` and two test files during the campaign. The campaign is closed, but treat those paths as the owner's unless told otherwise.
- The project's own rules apply and are not repeated here: `AGENTS.md` (build, the virtual environment, test suites and which to delegate, the pre-commit checklist, the skills to load) and `docs/STYLE-GUIDE.md`. In particular: never delete files without being told, and use `trash` when told; ask before every commit; `make tests-bench` takes about 7 minutes and its three with-Mimic test classes need `./mimic` built for `sage16` on `mini-millennium`.
- The product worktree `~/Local/git-repos/mimic-calibration` has no `./mimic` and no `mimic_venv` link; the main checkout has the virtual environment. After the merge (WA2) the work is done in the main checkout.

---

## Executive Summary

**Verdict: the campaign's results stand and the branch should be merged, without squashing. By the `code-review` scale the code is FAIL as it stands, on two P1 defects; neither changes a T4 or T5 verdict and both are small fixes that need no Mimic run, and with them fixed it is PASS WITH RISKS. Do not quote several of the T5 statements yet (section 4.2 has the list), and fix a short list before the fork and time-step campaigns lean on the instrument.**

The campaign delivered what the brief asked for in substance: a calibration instrument that, from one strict spec and nine documented commands, gives a sensitivity report, a consistent region with constraints and degeneracies, and a benchmark parameter set confirmed by real runs, on a run store that is stored once and re-scored without new runs. It names no model, ran end to end on `sage26` and `sham`, left the core untouched, and passed a blinded planted-truth control. The independent gate re-run at `df0177cd` is clean (build with no warnings, `make tests-bench` 1103 passed with the with-Mimic tests run, docs, generated-code, module and formatter gates all 0, no file under `src/` changed). Across roughly 28,000 lines of instrument code, **no reviewer found a defect that changes a T4 or T5 verdict**, and the stored records reproduce the findings' figures exactly. One reported quantity is wrong: the posterior's effective sample size is overstated by about a factor of two (item 6 below), so the posterior intervals carry more Monte Carlo error than stated. The numerical cores (reducers and units, the Gaussian process and its variance calibration, the Sobol estimators, the swarm, the trust-region polish, the store's keying and verification) are sound and carefully tested.

The risks are not in what was measured but in what the result rests on and what happens next:

1. **The run store is one edit away from being orphaned.** Stored identities hash fourteen source files byte for byte, including the observations reader and two `plot/mimic-plot/` helpers, and the run key includes an executable hash that changes with any commit or next-day rebuild. Raw output is deleted after reduction, so a one-character docstring fix in a reducer file, or an unrelated edit to the plot reader on `main`, invalidates all 22,272 stored runs (about 500 CPU-hours). The fix costs nothing if done first: freeze the current digests as an explicit version table, and keep the campaign's binary. This is the one thing to do before any other edit.
2. **Several T5 statements should not be quoted as science yet; section 4.2 has the full list. The four that matter most:** (a) "The shipped `sage16` point is implausible" at ten substeps rests on two black-hole–bulge bins of an unconverted, heterogeneous compilation with zero model discrepancy, and it flips under a 0.05 dex shift of that table (executed). (b) The findings' 0.055 dex Driver offset uses h³; an observed density scales as h¹, so it is about 0.018 dex. (c) "Not converged in volume at up to 4σ" is a coherent 0.01 dex normalisation offset measured against Poisson-only errors of 0.003–0.007 dex, negligible beside observational errors of about 0.05 dex. (d) The final regions' volumes are compared across two emulators whose own disagreement (a factor 0.87–0.90) is about twice the stated sampling interval, and each follows a single wave that changed the volume by more than half, against the design's 10% stopping rule; the shrink from 10 to 50 substeps survives on a single emulator. The held-back failure is robust to all of this.
3. **The observational side is the weakest part of a strong instrument.** Four of five tables are compared with no conversion, most "not stated" sidecar fields are in fact stated by the sources, the z = 0 mass-function errors are about seven times the data's own scatter (so the mass function carries 6% of the benchmark score), and the stellar-mass-density held-back check cannot be passed by any model. A person-day with the five papers, then a re-run of `region` and `check` on the existing store, would settle it.
4. **The benchmark's "agree" and "consistent" labels prove less than they read.** The agreement gate passes with no search at all in 2 of 7 stored seed triples (executed); the swarm phase is roughly a third of each search's runs, yet every search's best came from a polish and in 4 of 15 searches the swarm never improved on its own starting batch; the best point sits on the wall of a sampled bounding box and the instrument does not say so. The searched ranges (five times either side of the shipped values) truncate the answer: four parameters sit on the lower face at ten substeps.
5. **Cost and portability will bite the next campaigns.** The store rewrites its manifest by walking every file after every finished run (measured 12 s per walk at the campaign's size), capping throughput near 5 runs a minute whatever the worker count; this is probably the largest single reason the Mimic budget went from 48 h to 127 h. The shipped specs name this machine's store by absolute path, and tests assert that path, so nobody else can run or even clean the shipped specs without orphaning the analyses.
6. **Two defects need fixing before the instrument is used again.** The posterior's stop rule declares convergence at about half the effective sample size it reports: on the campaign's own chains an ensemble-centred estimate and batch means agree on 490–550 where the bench reports 1,000–1,140, and split R-hat is 1.05–1.14 (executed). T4's pre-declared "ESS ≥ 1,000" condition was therefore met only by the biased estimate. No T4 verdict is near enough to its bound to flip, but T5's tail readings are not resolved by the chain. And `emulate` binds design rows to runs by set and row name, not by the key the current spec plans, so after a template edit it silently trains on the old runs (executed).

The owner's decisions during the run were sound and I would not reverse any. Two deserve a second look in hindsight: the delegation in D2 let the two most consequential scientific choices of the demonstration (zero discrepancy in D29, unconverted tables in D30) through as "natural", and D31 (4)'s acceptance of the tables' "not stated" conventions should now be reopened as ordinary follow-up work, since most of those fields can be filled. The four audit rejections at sign-off were about record-keeping and the literal wording of clauses, not the product; the sign-off stands.

The instrument is worth what it cost, with a caveat on size: it is about 12–17% larger than it needs to be (prose that restates rules three times, four readers per stored artifact, format and fixture leftovers), and a calibration costs 15–20 hours of Mimic time, of which the store's per-run overhead looks to be more than half (indicative, from the records' timestamps). Neither is a reason to hold the merge. Section 13 is the work programme that follows (section 10 is its first form, kept as delivered). Section 11 is the cleanup plan: about 57 GB of the 71.5 GB the campaign left on disk can go now.

---

## 1. Authorization Status

- **The contract** is `brief.md` (T1–T8). Authorization and acceptance were checked by the campaign's own independent acceptance audit in four rounds (`nodes/t11-acceptance-audit/audit-round-1.txt` to `-4.txt`), each of which rejected on unmet clauses; the owner accepted every departure by name (D31–D34) and signed off. I did not re-audit authorization. I read all four rounds and agree with the audit's facts; section 8 gives my view of each acceptance.
- **Product surface.** Re-checked independently: no file under `src/`, `Makefile`, `simulations/`, `convert/`, `.github/`, `tests/framework`, `tests/manual` or `requirements.txt` differs from the base; under `models/` outside `plots/` only three new `parameter_ranges.yaml` files differ. `docs/VISION.md` carries the one-line link description the owner kept (D31 (3)).

## 2. The Brief's Goals, Target by Target

| Target | The campaign's status | This review |
|---|---|---|
| T1 The design | Recorded as D4; "before the first change node" missed for n04; accepted (D31) | Met in substance. D4 is a careful design entry and the instrument was built to it. The sequencing miss had no consequence. One clause is unmet in the product, not the dossier: T1's "ranges searched, with the reason for each" exists in D4 but every `reason:` in `models/sage16/parameter_ranges.yaml` is the same sentence citing campaign labels (finding 15). |
| T2 The observations | One source, shared by figures and instrument; sidecars' "not stated" fields accepted (D31) | Mechanism met and well built (tables with sidecars, conversions declared where used, witnesses). Content not met: most "not stated" fields are stated by the sources, the z = 0 errors are not the paper's and are not labelled assumed, and for the stellar mass density the figure and the instrument read one table but compare different points (finding 8). |
| T3 The instrument | Three answers from one spec; `sage26` chain at the final head; two-structure comparison unshown; 35 of 112 columns unsupported; accepted (D31) | Met in substance, with real gaps for the next use: no command compares two calibrations, no model-run target kind, the store is not portable, and "nothing remains that the design does not use" is not quite true (format-2 reading, the retired polish kept as a 381-line test fixture, unused manifest functions; section 5). |
| T4 Trust | Passed as scored on the frozen instrument; (b) not met as written; (d) on fitted columns only; accepted (D31, D33) | The control was run honestly: blind by order, tolerances fixed before the points existed, no tolerance loosened after a judging run. What it shows is narrower than "finds what is there" (section 4.1): the region and posterior contain the truth and are calibrated, though the posterior's convergence condition was met only by a biased estimate (finding 2); the benchmark reproduces the planted statistics but is not shown to recover the planted parameters; gate (e) has weak power (finding 6). |
| T5 The demonstration | Measured at 10 and 50 substeps with re-scoring and comparison | Delivered as a demonstration of the mechanics. Several of its statements about `sage16` are not robust to the observation conventions (section 4.2). The whole-box confirmation compares run with run and never scores the whole-box run against the fit, a gap the findings list. The "final" regions are not converged by the design's own rule (finding 18). |
| T6 Mimic unchanged | Met at `df0177cd` | Confirmed independently (section 3, gates). |
| T7 Documents | Five residuals accepted (D32–D34) | The manual is accurate as a reference; I found no false flag, default or file name beyond the recorded items and finding 15. As a manual it is weak (section 6). Wider than recorded: campaign labels appear in 140 lines of 36 files, and the instrument prints them in its own report. |
| T8 Findings | Audit's last round left record-keeping items open | The findings are honest about gaps and their numbers reproduce. Four statements need correcting (section 4.2). |

## 3. Findings

Ordered by severity. Severity follows the `code-review` scale; "campaign results" says whether the reported T4 or T5 numbers could be affected. Paths are relative to the product checkout; `mb/` is `bench/mimic-bench/mimic_bench/` and `t/` is `bench/mimic-bench/tests/`.

**Gates re-run independently (fresh clone at `df0177cd`, sage16 on mini-Millennium):** `make -j8` exit 0 with no compiler warning; `make tests-bench` 1103 passed, 0 failed, 0 skipped in 455 s with the with-Mimic classes run; `make check-docs`, `check-generated`, `validate-modules` exit 0; black and isort on the 78 changed Python files exit 0; no tracked file modified. Under Python 3.12 (CI's version; the campaign ran 3.14) 1101 of 1103 pass and all 167 files parse; the two failures are golden store digests that embed the installed numpy version, and that test environment had numpy 2.2.3, not the pinned 2.3.4, so CI should not show them (finding 17). Not run: `make tests`, the reference-identity gate (measured by the campaign at `df0177cd`, 12 of 12 legs), and anything on Linux.

1. **[P1, future use; campaign results unaffected] `mb/training.py:281-296`, `mb/store.py:892-897`: `emulate` binds design rows to stored runs by `(set, row id)`, never by the key the current spec plans.** *Executed with the suite's fake Mimic; confirmed by reading.* Reached through the CLI by `emulate --spec S --sets …` on a store whose template or binary has changed. With a held parameter changed in the template and no re-run, training silently uses every old-template run. After a partial re-run, the failed row trains on the old run and the good row is excluded as "several usable stored runs". After a rebuilt executable and a complete re-run, every row is excluded and the message's remedy is wrong. The manual promises that new runs suffice (`README.md:428-429`). Fix: resolve each row's key under the current plan, as `rescore.incompatibility` already does, and train only on that run; placing the check in `multi_emulator.py` or `store.py` costs no identity. This does not block the merge; it must be fixed before the store is reused after any template or binary change, which finding 3 makes likely.

2. **[P1; campaign verdicts unaffected, reported precision overstated] `mb/posterior.py:535-548` with the stop rule at `:804-810`: the posterior declares convergence at about half the effective sample size it reports.** *Executed by the reviewer on synthetic chains and on the campaign's stored chains; the code confirmed by reading.* The autocorrelation is estimated per walker, each centred on its own mean. That is the usual estimator, and it is biased low unless the chain is many autocorrelation times long; the rule stops at the first check where the estimated ESS reaches 1,000, which for 56 walkers is a retained chain of about 18 estimated τ, where the bias is largest.
   - **Synthetic:** AR(1) walkers with a true τ of 1,450 stop "converged" with τ estimated at 0.45–0.5 of truth, in 6 of 6 seeds.
   - **The campaign's chains:** an ensemble-centred estimate and batch means of walker means agree with each other and not with the bench. T5 at 10 substeps, ReIncorporationFactor: 548 and 549 against a reported 1,121. T5 at 50 substeps, SfrEfficiency: 512 and 486 against 1,144. T4 P2, ReIncorporationFactor: 545 and 538 against 1,070. Split R-hat is 1.05–1.14.
   - **Consequences:** T4's pre-declared tail-convergence condition (every parameter's ESS ≥ 1,000, D4) was met only by the biased estimate. The T4 verdicts are safe at P1 and P2 (identifiable widths 0.26–0.64 against 0.80; planted-value quantiles 0.10–0.94 against [0.0013, 0.9987]); P3's score was not re-opened. T5's 90% intervals carry about 1.4 times the Monte Carlo error implied, and tail readings are unresolved (RadioModeEfficiency's shipped value is "missed" at q = 0.9995 against 0.9987, although 0.08 against [0.0165, 0.0381] is robust).
   - **A second gap in the same code:** there is no between-walker diagnostic. On a two-mode target with true masses 0.9 and 0.1 the sampler reports "converged" with half its draws in each mode and no walker ever changing mode; starts are drawn by region volume, not posterior mass. The campaign met a barrier between search bests on the real model, so a disconnected posterior is not hypothetical.
   - **Fix:** centre on the ensemble mean and normalise by the pooled variance; report split R-hat; require a retained chain of at least 50 τ. The 60,000-step cap will then bind (about 90,000–130,000 steps needed), so raise it or thin the stored draws. Add fields and do not bump the posterior format, or existing posteriors become unreadable. `t/test_posterior.py:379` controls the estimator only on chains of at least 1,000 τ. No identity cost.

3. **[P2; the first thing to fix] Stored identities are bound to source bytes and to one binary.** *Read; the consequences executed on fixtures.*
   - The reducer-set identity hashes eight whole files: `reducers.py`, `reduction.py`, `statistics.py`, `statistic_kinds.py`, `extensions.py`, `observations/mimic_observations.py`, and Mimic's `plot/mimic-plot/hdf5_reader.py` and `output_schema.py` (`mb/reduction.py:86-93`, `291-321`). The training identity hashes three more (`mb/training.py:139-143`) and the fit identity four, one shared with training (`mb/fit_definition.py:126-131`): fourteen files in all.
   - The store keeps no raw output, so any edit to a reducer-set file, a docstring included, means re-running every run. The campaign already met this: the `extensions.py` docstring residual (post-campaign items 10 and 13) could not be fixed for exactly this reason. An unrelated edit to the plot reader on `main`, for instance in the SAGE26 import, has the same effect.
   - The run key includes the executable's SHA-256 (`mb/store.py:694`). The executable embeds the build date, commit, branch and dirty flag (`scripts/generate_git_version.sh:27-31`), and its header regenerates when `.git/HEAD` or `.git/index` changes (`Makefile:343`). Any commit, including the merge, or a rebuild on another day, gives a new binary and so new keys; `rescore` then refuses every run as "another executable" and `emulate` meets finding 1. `mb/environment.py:144` runs `git status` without `--no-optional-locks`, which can itself rewrite the index.
   - Fix, in this order: (i) replace live source hashing with a frozen table of the current per-file digests as "code version 1" for each of the three identities, bumped by hand on a behavioural change and guarded by one golden test per identity; the stored identities stay byte-identical, so the migration costs no run and no rewrite. (ii) Keep the campaign binary (section 11) and decide between keying on a physics identity and an explicit, recorded "adopt executable" step; either aliases or re-keys the store, so decide once. (iii) Take the two plot helpers and `mimic_observations.py` out of the reducer set, or freeze them with it.

4. **[P2] The shipped specs and their tests are tied to this machine.** *Executed.* `specs/sage16-calibration.yaml:221` (and the `sage26` and `sham` specs) name the store as `/Volumes/Scratch/calibration-campaign/workspace/store/…`; the spec identity is the SHA-256 of the raw file bytes, comments included, and is carried by every region, posterior, benchmark, check, rescore and report file (not by run records, so only analyses are orphaned by an edit). A copy of the spec that differs only in `store:` is refused by `report`. `t/test_second_packages.py:63, 250, 341` assert the path, `t/specs/mini-store-test.yaml:102` and `docs/USER-GUIDE.md:870` carry it, so fixing it in place fails tests. Fix: a `--store` option or environment override, which leaves the spec bytes and every recorded hash untouched; then relax the tests. Wider than post-campaign item 8 records.

5. **[P2, cost] `mb/store.py:941-974`, called at `:1717` and `:1871`: the manifest is rewritten by walking the whole store after every finished run, under the store lock.** *Read by me; timed by the reviewer on the real store.* One walk takes 11.5–12 s at 92,914 files, so throughput is capped near 5 runs a minute whatever `--workers`; achieved against ideal throughput from the records' timestamps fell from about 5.1 of 5.2 runs a minute near 1,000 runs to 3.2 of 12.3 near 19,000 (indicative; late runs came in small rounds). Each command also re-hashes the manifest from scratch and parses all 22,272 records. Fix: write the manifest once per command or update it incrementally; no identity cost. No command ever verifies the manifest (`manifest.py`'s three functions have no production caller), so T3's "manifests kept" holds in form only.

6. **[P2] `mb/benchmark.py:2566-2617` (constants `:437-446`): the agreement gate can pass with no search.** *Executed on the stored `benchmark.json` files; all seven recorded verdicts reproduced first.* Applying the rule to each search's best of its 18 posterior-drawn starts, before any move, both clauses pass in 2 of 7 seed triples and the score clause alone in 4 of 7. The causes are that all three searches start from draws of one posterior whose 68% width is the parameter tolerance, and that the score margin is an absolute 2 (at planted points the allowance is 2.02 against best scores of 0.33–2.18). `Agreement.agree` is also vacuously true when no parameter is classed constrained. In the three blinded T4 benchmarks the no-search null fails, once by a single parameter at 1.05 times its allowance, so T4 (e)'s passes are not empty, but the gate's power is low. Fix: record a null control in `benchmark.json` (the same rule on the start-batch bests must fail), make the margin relative, and flag a vacuous pass.

7. **[P2] The search box and the searched ranges truncate the benchmark.** *Executed on the stored records.* `mb/benchmark.py:1429-1445` searches the bounding box of the non-implausible *sample* (a Monte Carlo extremum that depends on the region's sample size and seed), and a best point on that wall is not reported: at ten substeps RadioModeEfficiency, QuasarModeEfficiency and RecycleFraction sit exactly on the box's lower faces, and the findings' "within 1% of a face" row was read by hand. Beneath that, `models/sage16/parameter_ranges.yaml` sets log ranges at five times either side of the shipped values, and the ten-substep best point is pinned at the lower face in four parameters (SfrEfficiency 0.0103 against shipped 0.05; RecycleFraction 0.2007 against 0.43). RecycleFraction and Yield are set by the IMF, which the spec fixes when it converts the targets (`specs/sage16-calibration.yaml:68`), so searching them lets the fit trade a quantity the observations were converted under. Fix: search the unit cube and record `on_face` per parameter; hold RecycleFraction (consider Yield) with an IMF reason; widen lower bounds by a decade where a posterior piles on a face. No identity cost for existing runs.

8. **[P2, science] The observation tables and their use.** *Executed on the tables, `check.json` and the reports; paper facts were read by the reviewer from ar5iv renderings of the four observational papers, which are not among the staged PDFs, so confirm them against the papers before repeating them.*
   - **The z = 0 errors are not the paper's.** `sigma_phi` in `observations/baldry2008_smf.csv` is 13–25% in the fitted bins, about seven times the table's own bin-to-bin scatter (a quartic through the 20 fitted bins leaves 0.010 dex rms against a median σ of 0.069). The benchmark's mass-function χ² is therefore 0.83 and 0.41 over 20 bins, and the mass function carries 6% of the score. The sidecar says `errors: not stated` and the fit uses them as published; T2 requires such an error to be labelled assumed. The table is a third party's rework (Salpeter, h = 1) of a paper that is natively H0 = 70 with Kroupa or Chabrier masses, and sits 0.064 dex above the paper's fit, unexplained.
   - **Unconverted tables, sized.** Driver's density is ∝ h¹, an offset of +0.018 dex (the findings' 0.055 dex is h³), and its IMF is Chabrier, the model's: χ² 5.61 → 5.81. Muzzin's masses are off by −0.036 (h) and −0.04 (IMF) with Φ +0.055: χ² per point 89.7 → 76.8 and 26.5 → 23.9. No verdict changes at either step count.
   - **Figure and instrument disagree on one table.** `models/sage16/plots/figures/stellar_mass_density_evolution.py:155-161` shifts the Marchesini compilation by −0.051 dex for the IMF; the instrument applies `none` (`specs/sage16-calibration.yaml:205`). That is 1.0–2.5σ of the eleven tightest rows.
   - **The stellar-mass-density held-back check cannot be passed.** Each survey row is its own point with zero discrepancy, but the surveys disagree with each other (at snapshot 32, 7.48 ± 0.04 against 7.90 ± 0.04): the best single value per snapshot gives 3.26 per point against the limit of 1.5. The reported 21.0 and 25.0 are far above that floor, so "fails" stands.
   - **Most "not stated" fields are stated.** Driver's IMF, h power and error components; Muzzin's h, units and IMF (from the source header); Marchesini's h and IMF. `t/test_observations.py:499, 504-596` assert the "not stated" and "not checked" strings, so the suite fails when a sidecar is corrected.
   - **`mb/error_models.py:286-300`** takes the larger side of an asymmetric error whichever side the model is on, which is lenient for a held-back check (P3).

9. **[P2] The surrogate's acceptance criterion is not in the product.** *Read; the sharpness claim executed.* No product code constructs `Thresholds` (`mb/validation.py:121-156`); the 0.904 / 1.027 / 0.05 criterion and the run-clustered interval exist only in the campaign's `t4.py`. `region`, `sensitivity`, `benchmark` and `report` never read a validation record, so they run silently on an unvalidated or failing emulator. Within the measure: sharpness is pooled across columns of unequal width and is not scale-free (an exactly calibrated emulator scores 0.50; one overstating every sd by 1.5 times still passes 1.027), and coverage and false exclusion carry no interval (T4's 7 of 256 has an exact 95% upper bound of 0.0555, so "≤ 0.05" passed on the point estimate). The reported values are correct as defined and err in the conservative direction. Fix: declare thresholds in the fit definition, record the verdict, have later commands state it; score sharpness per column.

10. **[P2] Columns the instrument cannot see.** *Read; counts from the stored records.* A bare 0.95 finite-fraction rule (`mb/training.py:121`) drops 35 of 112 columns in T5, 21 of them finite in at least half the runs, so the massive end is missing from the sensitivity at every redshift and `smf_z2p25` keeps 1 of 13. Supported columns below 100% are fitted on finite rows only. Separately, an empty bin is given the value and variance of a one-galaxy bin (`mb/statistic_columns.py:79-96`), a value that moves 1.81 dex with the box: 3 of 24 and 4 of 13 held-back mass-function columns are floored on the calibration box. Post-campaign item 12 is this, and it is wider than the confirmation summary. Fix: emulate the floored-count columns the score already has, or mask columns below an expected count; make the fraction a declared, tested setting.

11. **[P2, future use] `mb/store.py:436-440, 605-619`: the run key omits files Mimic reads at run time.** *Executed for the first.* `simulation_info.yaml` (cosmology) is hashed only for the mid-command check, so after an edit a later command reports "reused"; by reading, the same holds for `sage16`'s cooling tables. Fix without identity cost: record those hashes per attempt and refuse reuse on a difference.

12. **[P2, future use] `mb/store.py:804-816, 1738-1741`: an unreadable `record.json` is treated as an interrupted partial run and its directory is deleted.** *Executed.* Records are written by temp-and-rename, so an unreadable one is corruption or a transient error, the case the module's own malformed-record rule says must never be overwritten. Fix: only an absent record is partial.

13. **[P2] `mb/design.py:210-211`: SubSteps is sampled at half density at both ends of its range, and T5 conditions at exactly those ends.** *Executed by the reviewer on the 1,280-row design; confirmed by reading.* Round-half-up then clipping gives 39 rows at SubSteps 10 against 72 at 11, and 8 at 50 against 16 at 49. The region and posterior at 10 and 50 therefore sit on the emulator's input boundary with the thinnest support; the hold-outs' SubSteps coordinates spanned 0.11–0.91. The benchmark is confirmed by real runs and is unaffected. Fix: declare a range wider than the values conditioned on, or round over half a step beyond each end.

14. **[P2] The partial box is right to about 2%, and the model-side noise has no term for it.** *Recomputed by me from both `confirm.json` files.* The whole box minus files 0–7 is a coherent offset in every density statistic (mass function +0.008 to +0.010 dex mean, SFR density +0.009, stellar mass density +0.010), absent from the volume-free black-hole–bulge median; files 0–7 hold 0.979 of the mean per-file tree bytes, which predicts +0.0094 dex. The findings' "up to 4σ" divides this by Poisson-only sigmas of 0.003–0.007 dex. It is negligible for T4 and T5 but matters for the small-shift comparisons the forks need. Fix: a declared effective volume fraction per box or a sample-variance term, and a confirmation summary in dex and in units of the observational error.

15. **[P2] What a reader looks at.** *Executed: the User Guide's `report` command was re-run against the campaign store.* The held-back figure gives every point its own legend entry (24–40 entries hiding the data) and the corner figure fixes its colour scale at 1.0, so with a region volume of 0.0125 all 78 panels are uniform (`mb/report.py:1750-1775`, `1605-1612`); the figure tests assert only PNG magic and size. The report's parameter table prints "design choice exercised by the n02 and n03 probes (campaign calibration, D4 item 4)" thirteen times, from `models/sage16/parameter_ranges.yaml`. The fit and check files that are the T5 record still call themselves "PROVISIONAL … not that record" (`specs/sage16-fit-core.yaml:1-3`, `specs/sage16-check-heldback.yaml:1-4`, `README.md:101, 461`). Nothing reads or validates `bench/calibrations/sage16-fit-core-ss10.yaml`, so any of these fixes silently stales the SHAs it records.

16. **[P2] Reproducibility across machines and library versions.** *Executed for the first.* The polish's trial points depend on the BLAS through its linear solves; a 1-ULP change moves a batch by 3e-16 and sets are compared by `repr`, so a rerun on another BLAS refuses its own stored sets (`mb/polish.py:391-443`). Emulators are joblib pickles locked to exact scikit-learn and joblib versions, hold an n × n factor per column (1.37 GB each at 1,536 runs; thirteen of them are 16 GB of the store), and need about 90·n² bytes per column per worker to fit, a ceiling near 3,000 training runs. Fix: round requested points to about 12 significant digits and record the BLAS; persist plain arrays and rebuild the factor at load.

17. **[P2, validation gap] CI will run this suite on a platform it has never seen.** `.github/workflows/ci.yml` runs `make tests-bench` on `ubuntu-latest` with Python 3.12; the campaign had no remote and ran macOS, Accelerate and Python 3.14 only. Python 3.12 is not a risk (above). Linux with OpenBLAS is untested, and finding 16 and the suite's tolerance-based numerical tests are where it would show. `t/test_store.py:2508-2609` pins SHA-256 digests of whole store files that embed the installed numpy version, so the next numpy pin bump fails two tests for no defect. `make check-format` in CI covers the whole tree where the campaign checked changed files. Push the branch or open a pull request and let CI run before `main` moves.

18. **[P2] `mb/region.py:652-655, 1068-1074`: the region volume's interval covers sampling only, and the "final" regions are not converged by the design's rule.** *Executed by the reviewer on the stored emulators, paired points, n = 2¹⁶.* Evaluating the core fit on the two wave emulators at the same points gives volumes that differ by a factor 0.87–0.90 with a Jaccard overlap of 0.56–0.63, about twice what each stated ±7% interval implies, so the findings' "the intervals do not overlap" is not a valid test across two emulators. The conclusion survives on either single emulator: the 50-to-10 volume ratio is 0.71–0.73, and the two regions overlap with a Jaccard index of only 0.16, so the region moves and does not only shrink. The design emulator gave 0.94, so the size of the effect depends on the emulator. Each T5 final region follows one wave that changed the volume by −55% and −67%, against D4's stopping rule of under 10%; the findings do not say so. With only two usable columns the second-largest rule reduces to the minimum, so a point matching either statistic passes with no warning (`mb/region.py:419-425`). A posterior that falls short cannot be extended for the same region, and `benchmark` accepts an unconverged posterior silently. Fix: label the interval "sampling only, this emulator" in `region.json` and the report; state the wave's volume change against the stopping rule; warn below a declared column count. No identity cost.

**P3, for the tidy pass:** a timeout becomes a permanent `+inf` at its key (`mb/benchmark.py:118-124`); `benchmark` exits 0 with no verdict line when searches disagree or the label is "outside", as in both T5 runs; "converged (radius)" means stalled at the 1.5% radius floor, which all 45 T4 and T5 polishes report; the swarm constants, `score()` and two numerical constants are in no version hash (an edit fails safe but with a misleading message); spec checks that fire only at run time (`inert_control.name: keep`, a set named `../x`); no guard that a searched parameter is continuous (`mb/metadata.py:173`); `cli._run_emulate` scrapes the emulator id from a printed line (`mb/cli.py:416, 463-467`); Ctrl-C in `region --posterior` gives a traceback; sensitivity labels a direction for non-movers and decides "inert" on the emulator mean with no unexplained-variance figure beside it (the margin is thin for ThresholdMajorMerger, largest total index 0.0045); `convergence_warnings` mixes bound hits with optimiser failure; the store lock is held through the whole of `sensitivity` and `validate`; raw-output orphans after a killed bench; the campaign label `(D4 item 3)` sits inside a `note:` value, which is data that enters provenance and the fit identity (`specs/sage16-calibration.yaml:96-97`).

**Region, rescore and confirm, otherwise.** `mb/region.py` and `mb/rescore.py` are sound: the implausibility uses the same predictive variance as validation, `rescore` starts no run and refuses stale emulators and incompatible runs, and "best attainable, not consistent" is labelled. Conditioning the inert control at 0.5 in the region has no numerical consequence (its total index is at most 2e-4); its cost is about 60 lines of start-redraw logic and a posterior whose support differs from the region's. `rescore`'s "best" is the best stored run, not a new search, and it gives no posterior under the second fit. Two modelling choices are worth knowing: the likelihood treats columns as independent with zero discrepancy, so real-data widths are probably optimistic in a way T4 cannot show, because its truths come from the model; and the model-side variance at a point comes from the nearest stored run in thirteen dimensions, which makes the likelihood jump.

## 4. What the Control and the Demonstration Actually Show

### 4.1 T4, the planted-truth control

The control's integrity is good. The tolerances were fixed in D21 before the frozen head's hash existed, the points were drawn from that hash by a pinned script, the planted runs stayed in their own store, and I found, as the audit did, no tolerance loosened after a run it judged. The width bound's move from 0.70 to 0.80 (D12) was made before the freeze, inside a window D4 had declared in advance, after a pilot that judged nothing.

Read against the stored scores, T4 establishes three things and leaves two unshown:

- **Shown: the region and posterior do not lie.** At all three points the full planted vector is non-implausible and every checked parameter's planted value is inside its stated interval, with the surrogate passing a hold-out it had never informed. The posterior's own convergence condition was met only by a biased estimate (finding 2); no containment or width verdict is close enough to its bound for that to matter.
- **Shown: the benchmark reproduces statistics.** The recovery limit (χ² per bin ≤ 1.5 against the real tables' errors) is loose: the true minimum is 0 by construction and the three searches at P1 ended at 2.18, 0.47 and 1.89 over 34 bins.
- **Shown: unit, snapshot and bin slips in a table are refused at load.**
- **Not shown: that the benchmark recovers the planted parameters.** T4 (a) asked for the statistics, and the valley is flat and curved. This matters for the paper's Result 3 ("the parameter changes needed to fit the same observations"): a difference between two benchmark points is not a measurement. The posterior comparison of two calibrations is, and it is the part that is not yet a bench command.
- **Not shown: much marginal constraint.** "Identifiable" means a 90% interval no wider than 80% of the searched log range. The constraint the instrument finds lives mostly along joint directions (two pairs with |r| near 0.8), which is a true result about the model and the data and should be said as such.

On (b): the brief's "not marked" cannot be met on Mimic, because principle 7 of `docs/VISION.md` refuses a run-file parameter no module reads, so the instrument must know which coordinate to withhold. I would record that as a defect in the clause, not in the instrument, and D31 (1)'s acceptance is right. The `inert_control:` coordinate is a useful permanent negative control and should stay.

### 4.2 T5, the demonstration on `sage16`

Robust, and safe to state:

- The instrument produced all three answers at two step counts, re-scored under a second fit with no run, and the documented command remakes the report (re-run here against the store: exit 0 in 17 s).
- The held-back check fails at both step counts under every convention correction sized above.
- FracZleaveDisk and ThresholdSatDisruption do not shape the fitted statistics over the searched box; ThresholdMajorMerger's margin is thin.
- Going from 10 to 50 substeps moves the posterior by more than its own split-half noise in ten of fourteen coordinates (the split-half references are empirical, so finding 2 does not undo this), and on a single emulator the non-implausible region moves as well as shrinks (finding 18).

Not robust, and not to be quoted until the observation conventions are settled (finding 8):

- **"The shipped point is implausible" at ten substeps.** Every mass-function bin has I ≤ 0.81 and every SFR-density snapshot I ≤ 2.21; only two black-hole–bulge bins exceed the cut, and those targets are bootstrap medians of a heterogeneous 157-galaxy compilation whose mass conventions are unstated, with zero discrepancy. A +0.05 dex shift of the bulge masses takes the second-largest I from about 3.6–4.1 to about 2.4. The 50-substep verdict also rests on three mass-function bins and is firmer.
- **RadioModeEfficiency's exclusion of its shipped value** was not tested for the same sensitivity here; treat it as open until it is.
- **The benchmark parameter set** in `bench/calibrations/sage16-fit-core-ss10.yaml` is a wall-pinned point from a fit in which the mass function carries 6% of the score. It is a valid record of what the instrument returned, not yet "a set of parameter numbers that we can justify".
- **"Searches agree" and "consistent".** In both T5 runs the searches differ in one constrained parameter, so by T4 (e)'s own rule the real-data benchmarks are not repeatable in every parameter; the findings say "9 of 10", which is accurate, and finding 6 limits what the score clause shows.

The underlying choice is D29's zero discrepancy. History matching as the design cites it (Vernon et al. 2014) treats model discrepancy as a required term; setting it to zero asserts the model can reproduce each table to within its quoted error, and with heterogeneous compilations it cannot. The owner's notes named the time step as a first-order discrepancy term. A discrepancy policy, even a simple declared floor per statistic kind, should be set before the fork campaign compares calibrations.

**Four corrections to `findings.md`:** the Driver offset is about 0.018 dex, not 0.055 (section 3 of the findings); "not converged in volume at that level" should give the offset in dex (about 0.01) beside the σ figure (sections 3 and 4); D30's "bhbm_z0 needs neither" conversion is unsupported, since the compilation's conventions are unknown; and the final regions' "intervals do not overlap" should be limited to a single emulator, with the unmet stopping rule stated (finding 18).

## 5. Quality and Simplification (secondary pass)

Measured by the `code-health` skill and `ast`: 28,332 package lines, of which 17,223 carry code and 7,428 are non-blank docstring lines (8,259, or 29%, counting the blank lines inside docstrings; section 12.4 has the breakdown); 984 functions with a median of 10 lines, 16 over 100 lines, cyclomatic p90 of 10; no import cycle at module level; exact duplication under 300 lines. This is careful code, not copy-paste. Its size comes from prose and from re-validating its own artifacts. The honest estimate is that **3,300–4,700 package lines (12–17%) and 1,500–2,500 test lines plus a 1,890-line JSON fixture can go with no change in behaviour.**

Ranked, with identity cost:

1. **Freeze the identity digests (finding 3).** About 40 lines. Do it first: until it is done, items 7 and 8 below and every docstring fix in a hashed file cost a re-run or a refit.
2. **Delete superseded code.** `benchmark.json` format-2 reading (`READABLE_BENCHMARK_FORMATS`, a branch in `report.py`, `t/benchmark_format_2.json`, helpers in `t/common.py`, about 2,100 lines in all; its only consumers are two pre-freeze pilot files); `t/lm_polish_base.py` (the retired polish kept as a fixture, 381 lines) with the roughly 290 test lines that test only it, porting the ridge and valley controls to the product polish against the known floor; `t/test_removed.py` (294 lines of asserting that deleted files stay deleted; keep its four behaviour tests elsewhere; it also forbids a `test_runfile.py` although `runfile.py` exists and has no test module); `TestObligations`, which pins names for the campaign's own script; the unused `manifest.py` functions or wire them up; about ten unreferenced names. No identity cost except two unreferenced names in hashed files.
3. **One source for command documentation.** The same contract is written in the launcher's 404-line docstring (which `--help` never shows), `cli.py`'s 142-line exit-status paragraph, `build_parser` and the README, and it has drifted three times already (post-campaign items 6, 13 and 15). Keep the README; cut about 500–650 lines and the four tests that pin the unseen prose. No identity cost.
4. **Split `benchmark.py` (3,871 lines) along its own section comments** into scoring, held-back check, searches, agreement and confirm, so that `report` and `rescore` import scoring and not a command module. Pure moves, no identity cost.
5. **Split `store.py` (2,518 lines) and merge its two run paths** (`run_set` is `run_round` for one set); write the manifest once (finding 5). About −120 to −180 lines, no identity cost if record bytes hold; `GOLDEN_KEYS` guards that.
6. **One validated reader per stored artifact.** `region.json` and `posterior.json` are re-validated in four modules and `benchmark.json` in three. About −250 to −350 lines.
7. **Docstring diet and labels.** Module docstrings alone are 2,606 lines; `Attributes:` blocks restate field names; 140 lines in 36 files cite campaign-internal labels (`D4`, `n03`, `R9`, "Steer 3", "the Campaign Manager's ruling"), against the style guide's rule on machine-local documents, and `benchmark.py` and `region.py` carry a second, colliding D-series from a node plan. Needs item 1 for the hashed files.
8. **Smaller consolidations:** one error base and one home for exit codes (defined three times); file hashing defined five times and canonical JSON three; sampling the inert control in the region as well, which drops the redraw logic (about 120 lines; a behaviour change); the swarm phase reduced to its start batch if a measurement confirms it earns nothing (it is 216 of 520–773 evaluations per search, and every stored search's best came from a polish); the `sage26` spec restates 170 lines of `sage16`'s.

The one modularity gap that matters for what comes next: `SubSteps` is named in 14 modules as the single numerics key, so a second key is a cross-cutting change.

## 6. Tests and Documents

**Tests.** 27,808 lines and 1,103 cases, a ratio of 1.18 to 1. The Instruments rule is largely honoured: reducers, conversions, the validation measures, the Sobol indices (Ishigami closed forms), leave-one-run-out against direct refits, the fit score and the agreement arithmetic all have hand-worked known-good and known-bad controls. Weaknesses against the style guide's test rules:

- **Tests that cannot fail for their stated reason:** `t/test_reducers.py:77-86, 215-221, 238-243`; the three `*_opposite_sign_is_excluded` cases in `t/test_observations.py`; `t/test_multi_emulator.py:963` (prints only); the figure tests (PNG magic and size); the "names no model" grep, four tokens that `sage26` or `millennium` would pass.
- **Change detectors:** whole-file SHA-256 pins in `t/test_store.py:2395-2445, 2508-2609`; constant pins in `t/test_polish.py`; about 340 assertions on message wording, which will obstruct the simplifications above.
- **Missing where it matters:** a null control for the agreement gate; the region's defining rule (mutating it to `largest < cut` survives the region, posterior and rescore test modules, because the fixture has two identical columns); a short-chain, multimodal or split R-hat control for the posterior; the product search against a known optimum; a wrong-pair executable (the fake Mimic copies the model name from the run file); findings 1, 11 and 12; the 0.95 support boundary; sharpness on columns of unequal width; any control for the four `none` conversions; a test that a figure and the spec apply the same conversion to one table.
- **Runtime.** `t/test_benchmark.py` is about 45% of the suite (249 s for 92 tests); each fake-Mimic run starts a Python process and each test rebuilds a store and fits a Gaussian process. An in-process fake runner and class-level fixtures would cut minutes. The measured suite time here was 7.6 min; the campaign's 8 min 55 s.

**Documents.** The bench README is an accurate reference of 10,700 words, mostly refusal lists. It gives no guidance on cost, design size, choosing a discrepancy or a cut, reading validation numbers, or when to stop waves, and the sequence that produced T5 is not in the repository. The Developer Guide's extension section would let a scientist write the three files for a new package, with no help judging the result. Wider than the recorded residuals: the README's module map lacks `polish.py`, `search.py`, `environment.py` and `__main__.py`; the "when to run `make tests-bench`" lists in four places omit `observations/`, `parameter_ranges.yaml` and the templates the specs read; `observations/` is absent from the `AGENTS.md` tree and the plotting documents although five figures now read it; the User Guide cites dossier receipts and source line numbers that a cloner cannot resolve; `CHANGELOG.md` is complete against the diff, with the same receipt citations and one false sentence ("one module per bench module").

## 7. Value

**What it cost.** Ten days of calendar time, 28 plan nodes against 22, 206 hours of child wall time, 113 plan-review rounds, about 127 hours of Mimic time against 48, and 27,312 Mimic runs. Four of T4's twelve nodes lost their measurement to the CM's own runner and deployment defects, never to the product.

**What it bought.** An instrument that did not exist: the base bench said of itself "it is not a calibrator". The three questions are answered from one spec, the store ran 22,272 real runs with every one verified and none failed, the surrogate is validated against real runs by criteria fixed in advance, and the whole thing stays outside the core. The observational tables now have one home. These are the things the paper's Result 3 and the fork campaign need, and none could have been borrowed.

**Where it is over-built.** Bookkeeping and self-distrust: four readers per artifact, a per-run manifest nobody verifies, a status ladder the real store never exercised, golden-digest tests, rules documented three times, and legacy format support for files only the pilot wrote. **Where it is under-built** is exactly where the science claim lives: the observation conventions, a discrepancy term, the agreement gate's power, a validation gate in the product, and the comparison of two calibrations.

**Against the next uses** (the sequence in `MIMIC-DEVELOPMENT-PATHWAY.md`):

| Next use | Ready? | What is missing |
|---|---|---|
| `sage16rate` fork, calibration against calibration | Not yet | A `compare` command (specified and implemented as the campaign script `nodes/t10-compare-script/`, which requires one spec hash, so it cannot yet compare two structures); wider ranges; a discrepancy policy; a partial-box term for small shifts |
| Fork compared with `sage16`'s own results | Not yet | A model-run target kind |
| Time step from 1 to 200 substeps | Not yet | A design spanning the range (now 10–50, thin at both ends); the cost fixes: at today's throughput a calibration is 15–20 h at 10–50 substeps |
| `sage26` after the v1.0 import | Mostly | Its own ranges, spec, fit and a planted-truth control; the import will conflict with this branch's two `models/sage26/plots/figures/` edits and may touch the hashed plot helpers (finding 3) |
| A gate for a model built from a paper | Mechanically yes | The validation criterion in the product (finding 9) |
| Anyone else's machine | No | Finding 4 |

## 8. The Owner's Decisions During the Run

| Decision | What was decided | Assessment |
|---|---|---|
| D1 | Trust entries for node worktrees | Housekeeping. Twelve entries remain in `~/.claude.json`; remove them (section 11). |
| D2 | The CM may take "natural" decisions while the owner is away | Necessary for a ten-day unattended run, and mostly used well. Its test was too coarse in one place: D29 (zero discrepancy, the fit definition) and D30 (tables left unconverted) were taken as natural, offered to the owner with no recorded response, and they drive every T5 statement that is not robust. For the next brief, reserve the definition of a fit, the discrepancy and the observation conventions for the owner. |
| D8, D16, D20, D28 | Mimic limit 48 → 60 → 90 → 110 → 150 h | Each raise was justified when asked. The total (127 h used) has causes this review can now name: the per-run manifest walk (finding 5), a swarm phase that contributed no best point, and the runner defects. Budget the next campaign from a measured throughput after finding 5 is fixed. |
| D9 | The instrument is modular, with documented extension points | The right call for a "framework for a human and agents to build with", and shown to work (an outside statistic kind, `sham`, `sage26`). It cost about 2,200 lines, the longest node, and the identity scheme's tangle with `extensions.py`. Keep it. |
| D10 | Extra child attempts for converging slices | Sound; no slice abused it. |
| D11 | Makefile text deferred to this review | Do it at the merge; paste-ready text is in the appendix. |
| D12 | Identifiable width 0.70 → 0.80, before the freeze | Legitimate: inside the window D4 pre-declared, after a non-judging pilot, with the cause diagnosed as intrinsic. The consequence is that "identifiable" is a modest claim (section 4.1). |
| D13 (accepted) | Pre-freeze changes from the pilot | Sound. Item (3) sampled the inert control in the posterior but left the region conditioning it, which is the root of the T4 (b) departure. |
| D15, D17 | Refine the search, twice, in preference to a narrower claim | Right, because the swarm genuinely did not converge and the trust-region polish is the valuable product of that loop. In hindsight the gate that drove the loop should itself have been given a null control (finding 6), and the loop cost five nodes and about 35 Mimic hours. |
| D18, D20 | Confirmation plan; O4-f accepted with k = 3 | Fine. D20's narrower claim is confined to the open pilot; the blinded points passed both clauses. |
| D21 (seed form) | An empty commit as the frozen head | Fine, with one consequence: the history must not be squashed or rebased, because the receipts, the store's build identity and the changelog cite `e88a55e1`, `0322cb50` and `c10c5820`. |
| D24, D25, D26 | T4 budget to 12; the control split over two nodes; the frozen script's file selection repaired | All three were forced by CM runner defects and all three were the pragmatic answer. D26's wider-than-worded implementation stayed inside defect 4's file handling and touched no gate, tolerance, point or score. I agree with the audit that these are procedural exceptions. |
| D31 (1) | T4 (b) accepted as a disclosed deviation | Right, and the clause itself was unmeetable (section 4.1). |
| D31 (2) | A close-out round | Good value: it fixed three document errors and put the `sage26` chain on the final head. |
| D31 (3) | The `docs/VISION.md` link description kept | Fine; the line is accurate. |
| D31 (4) | T1, T2, T3 gaps accepted as disclosed | T1 and T3: agreed. T2: reopen as follow-up, not as a campaign failure. The "not stated" conventions are mostly fillable and they matter (finding 8). |
| D32, D33 | D26's scope, budget count, T5's start, (d)'s scope, document residuals | Agreed. The document residuals are all small and are listed for one tidy pass in section 9. |
| D34 | Sign-off after four audit rejections | The sign-off stands. The audit's remaining objections were to the cost record's run classification, receipt traceability and the literal wording of clauses, none of which bears on the product. What I would add to the acceptance is the list in section 4.2. |

## 9. The CM's Notes

**Post-campaign review items (`work.md`).**

| Item | Disposition |
|---|---|
| 1 Makefile stale text | Fix at the merge; text in the appendix. |
| 2 Toolkit lint refuses an allowed path under a protected glob | For the toolkit (ai-agent-coder). It forced D7, which turned out well: one package-level ranges file is cleaner than per-module entries. |
| 3 T1 sequencing | Closed; no consequence. |
| 4 Generality widenings | Closed by D9. |
| 5, 11 CM errors and lessons | For the toolkit. The recurring one is that a campaign-authored runner or verdict script is itself an instrument and needs a dry run with the runner's exact arguments against the live store before a node is spent on it. |
| 6 n12b follow-ups | Partly stale. The polish rule is now versioned (`TRR_VERSION` is in both hashes); the face-clipped zero step is moot under the new polish; the Developer Guide's "three classes" is fixed. Still true: the BLAS dependence (finding 16) and the README module map, which lacks four modules, not one. |
| 7 Seventy-one directories in `$TMPDIR` | Confirmed present, 284 KB in all. In the cleanup plan. |
| 8 Absolute store path and campaign labels in shipped files | Confirmed and wider (findings 4 and 15): tests assert the path, the report prints the labels, and one label is data inside a `note:`. |
| 9 README statements about `test_removed.py` and component docstrings | Remove with `test_removed.py` (section 5). Three places, not two. |
| 10, 13 (a) `extensions.py` docstring lists three keys of four | Fix after the identity digests are frozen (finding 3); until then it costs a full re-run. |
| 12 Confirmation summary includes floored columns | Confirmed and wider (finding 10). The fix (`mb/benchmark.py:3520-3526, 3557-3567`): in `compare_runs`, null the difference when both sides are floored; in `confirm_document`, exclude any column with a floored side from the largest-difference summary and add a floored count; version the rule in the confirm hash, since an existing `confirm-<h>.json` whose content differs is refused. Also report differences in dex and against the fit: the σ used is counting-only and is right only for nested boxes. |
| 13 (b), 14 (a) "about 5 min" for `make tests-bench` | Five live places: `Makefile:520`, `AGENTS.md:50`, `docs/DEVELOPER-GUIDE.md:1889`, and the two skills. Say "about 9 min". Leave the v1.7 changelog entry. |
| 14 (b) `run_round` docstring | Confirmed; `store.py` is not hashed, so it is free to fix. |
| 15 Launcher's `benchmark` description | Confirmed and wider (four options and two notes missing). Resolve by cutting the launcher docstring to a pointer (section 5, item 3). |

**Residuals in child handoffs that never reached the list.** n10b: `t/test_environment.py:235` is order-fragile, and `environment.py` should call `git --no-optional-locks` (now part of finding 3). n12f: Linux and OpenBLAS unverified (finding 17); the co-bump of two version constants is enforced by a docstring only. n16: nothing validates `bench/calibrations/sage16-fit-core-ss10.yaml` (finding 15). n09: two copies of the caseless-spelling rule. n18: the rest of the launcher docstring was never audited.

**The two platform proposals.** The proposed `docs/VISION.md` line (refuse an unread run-file key at any level) describes a core change that has not been made; `VISION.md` should say what is true, so put the change in the backlog under *Core* and add the line when it lands. The lack of output field selection (the dossier's evidence entry E3) is a real cost lever for calibration and belongs in the backlog too; that entry inferred, and did not measure, that output dominates run time, and finding 5 shows the store was a larger part of the throughput loss than the campaign knew.

## 10. Recommendations, in Order

*Section 13 is the authoritative work programme. This section is kept as the review delivered it; where the two differ, section 13 holds.*

**A. At the merge (no Mimic run, hours of work).**

1. Push `integration/calibration` or open a pull request and let CI run on Linux before `main` moves (finding 17).
2. Merge with history preserved: no squash, no rebase (D21). Tag the frozen head `e88a55e1`.
3. As the first change set after the merge, or on the branch before it: freeze the identity digests (finding 3 (i)), add `--no-optional-locks`, and fix the two P1s (findings 1 and 2). None of these needs a Mimic run or changes a stored identity. Until the freeze lands, edit none of the fourteen hashed files, including `plot/mimic-plot/hdf5_reader.py` and `output_schema.py`, and land this before the SAGE26 import.
4. Keep the campaign binary and the three T5 emulators (section 11).
5. The owner's hand edit to the `Makefile` (appendix), and "about 9 min" in the four other places.

**B. One tidy change set soon after (no Mimic run).**

6. A `--store` override, and tests that no longer assert the campaign path (finding 4).
7. Finding 12 (unreadable record) and finding 11 (record and compare the extra input hashes).
8. The manifest written once per command (finding 5).
9. Report figures, real `reason:` text for the thirteen parameters from D4, the "PROVISIONAL" headers, a test that validates the benchmark parameter file, the trigger lists, and the label sweep in unhashed files (finding 15, section 6).
10. The deletions in section 5, item 2, and the single source of command documentation.

**C. Before any T5 statement is quoted (a person-day, then minutes of compute on the existing store).**

11. Fill in the five sidecars from the papers; declare the real conversions and what each error means; label assumed errors; decide the black-hole–bulge target's conventions and binning; make the figure and the spec agree on the stellar mass density (finding 8). Changing a table or sidecar changes the fit identity; changing a mass-axis conversion also changes the reducer-set identity and so needs runs, so batch these.
12. Decide a discrepancy policy (section 4.2).
13. Re-run `region` with its posterior under the fixed convergence rule (finding 2), `benchmark`'s scoring and `check` on the store, and make the four corrections to `findings.md` listed at the end of section 4.2.

**D. Before the fork and time-step campaigns (a small implementation plan, not a campaign).**

14. A `compare` command for two calibrations, promoted from the campaign script and extended to two specs. The smallest sound form is read-only over two written region directories: require equal fit identity and equal searched names, ranges and scales; allow a different spec, SubSteps and emulator; pair the sampled masks for a volume ratio with a paired interval and an overlap index; say whether the emulator is shared and label the comparison "not like for like" otherwise; add posterior marginal shifts and benchmark distance.
15. A model-run target kind.
16. Ranges: hold RecycleFraction (and consider Yield), widen the faces the posterior reached, search the unit cube, report `on_face` (finding 7).
17. The agreement gate's null control and relative margin (finding 6); measure whether the swarm phase earns its runs.
18. The validation criterion in the product (finding 9); the support rule and the count floor (finding 10); the SubSteps range and a general numerics key (finding 13).
19. Decide the executable identity (finding 3 (ii)).
20. The remaining structural simplifications (section 5, items 4–8), in whatever order suits the work above.

Items 14 to 19 are what the brief for `sage16rate` should assume done.

## 11. Cleanup Plan

Nothing here has been removed. The campaign left 67 GB in `/Volumes/Scratch/calibration-campaign/workspace` (the volume is 87% full), 4.5 GB in `/Volumes/Internal/results/calibration-campaign`, 358 MB of dossier, 28 node branches and an integration worktree. Sizes were measured on 2026-12-04. Use `trash`, not `rm`, per the standing rule; where a directory is on an external volume and `trash` cannot move it, say so before deleting.

**Keep (about 7.5 GB).**

| What | Size | Why |
|---|---|---|
| `workspace/sage16-calibration/` (the calibration build) | 0.06 GB | The only executable whose SHA-256 matches the store's run keys (finding 3). Losing it makes all 22,272 runs unusable for new work. |
| `workspace/store/sage16-millennium-0-7/` except the emulators listed below | 3.3 GB | 22,272 verified runs (about 500 CPU-hours), designs, regions, benchmarks, checks, rescores, manifest. The shipped benchmark file and the User Guide's remake command read it. |
| Emulators `efd7fd09…`, `8b133361…`, `cf405975…` in that store | 3.7 GB | The T5 design and wave emulators at 10 and 50 substeps, cited by the receipts; `8b133361…` holds the sensitivity record the report reads. |
| `/Volumes/Internal/results/calibration-campaign/` except the two `refid-clone` directories | 0.3 GB | The node captures the receipts name, and the reviewers' reports under `orchestrator/`. |
| The dossier, `calibration-OWNER.md`, `calibration-launcher.md` | 0.36 GB | The record. |

**Keep until the paper's numbers are final, then remove (about 7 GB).**

| What | Size | Why it can wait |
|---|---|---|
| Emulators `44b49ec3…`, `291e0124…`, `524796ac…`, `977c4706…` | 5.0 GB | The T4 design and three planted-point wave emulators. The scores are in the receipts; the emulators are regenerable from the runs only on this BLAS and library set. |
| `workspace/store/sage16-planted/` | 1.4 GB | The three planted runs with their kept raw output; D26 cites them. |
| `workspace/n02-probe/`, `n03-emulator-probe/`, `n19-final2/store-sage26/` | 0.5 GB | Named by the cost record and the probe receipts as the raw material behind their counts. |

**Remove now (about 57 GB).** Nothing here is read by the shipped benchmark file, the remake command or the findings. Four receipts name a workspace directory as the place raw outputs, a build copy or a host log once lived (`n05-obs-figures`, `n12g-confirm`, `n17-final/ratchet`, `n16-docs`); what each measured is copied into the dossier's `validation/` and the results archive, and the first two measured nothing. If you want those four citations to keep resolving, hold those directories back with the group above (about 1.7 GB).

| What | Size |
|---|---|
| `workspace/t03-t4-script/` (23.6 GB of it is `impl-scratch/`, synthetic self-test stores) | 24.0 GB |
| `workspace/t10-compare-script/`, `t07-t4-v3/`, `t08-p2c-script/`, `t09-defect-file/`, `t05-valley-script/`, `t06-search-design/`, `t02-pilot-diagnosis/`, `t04-gate-e-diagnosis/`, `design-review/`, `n11-value-map/`, `n01-obs-survey/` (script self-tests, trials and review clones; the accepted scripts are pinned in the dossier) | 9.2 GB |
| Pilot emulators in the main store: `bdc9b6c7…`, `f22e9243…`, `c1a62538…`, `f53cd149…`, `ff64353b…`, `7385064f…` | 7.3 GB |
| Per-node build copies, ratchet copies and small test stores: `workspace/n05`–`n10b`, `n12-pilot` through `n13c-t4`, `n14`–`n18`, `n17-final/`, and `n19-final2/` except `store-sage26/` | about 10 GB |
| `workspace/acceptance-audit`, `-r2`, `-r3`, `-r4` (the auditor's copies of the dossier and product) | 1.8 GB |
| `results/…/nodes/n17-final/output/refid-clone/` and `n19-final2/output/refid-clone/` | 4.2 GB |
| The 71 `t4-write-new-*` directories in `$TMPDIR` | 284 KB |
| This review's scratch clone under the session scratchpad (`…/scratchpad/gates/clone`); the reviewers' scripts and the gate logs were copied to `archive/2026-12-04-calibration-campaign-review/` (7.5 MB), which is kept | 0.15 GB |

Before removing the pilot emulators, note that the pilot's regions and benchmarks in the store name them; those records stay readable but can no longer be re-derived, which is acceptable because the pilot judged nothing. The store's `manifest.sha256` covers `runs/` and `designs/` only, so removing emulators does not disturb it.

**Git and configuration, after the merge.**

- `workspace/t07-t4-v3/repo` is a registered git worktree (detached at `0322cb50`): remove it with `git worktree remove` before its parent directory goes, not with `trash`.

- Remove the worktree `~/Local/git-repos/mimic-calibration` with `git worktree remove`, then delete `integration/calibration`.
- The 28 branches `campaign/calibration/*`: tag each head under `archive/calibration/<node>` as was done for `sage26`, then delete the branches. The evidence branches hold only `campaign-reports/<node>.md`, which the dossier already copies.
- Remove the empty `~/Local/git-repos/campaign-worktrees/calibration/`.
- Remove the twelve `campaign-worktrees/calibration/calibration-*` trust entries from `~/.claude.json` (D1).
- Run `git gc` in the dossier (51 MB of `.git`) if it is to be archived.

**Result:** about 57 GB freed now, about 7 GB more once the paper's numbers are final, leaving roughly 7.5 GB.

## 12. Addendum: Fitness as a General Campaign Tool, and Its Weight

Added 2026-12-04 in answer to two questions from the owner. The frame is corrected here: the instrument was not built for the Mimic paper. It is a tool of the subject (`bench/` in the architecture's table of homes) that a Campaign Manager picks up in any science campaign on Mimic, on a new model or a refined one, against whatever observations the question needs; the paper is only its first exercise. Section 7's table judged it against the paper's sequence and should be read with this section.

### 12.1 How successful, as a general tool for a Campaign Manager

**Short answer: the campaign built the engine of that tool and proved it; it did not yet build the tool a Campaign Manager can pick up cold.** It was demonstrated on one model family, one simulation, three families of statistic and five tables, by a Campaign Manager who wrote about 17,000 lines of its own scripts and runners around it.

What is general today, and matches how the architecture describes a science run:

| A Campaign Manager needs to | State |
|---|---|
| Point it at a model package it did not write | Ready. No model is named in the code; a new package needs one ranges file, a spec and a fit. Shown on `sage26`, on `sham` with an analytic target, and with a statistic kind written outside the bench. |
| Define what counts as a match, commit it before the run of record, and revise it without paying for runs (the architecture's step 7) | Ready. Fit and check definitions are separate from the runs; `rescore` and `check` start no run; held-back statistics are evaluated on real runs. |
| Run unattended and leave receipts | Ready. Strict refusals, exit statuses 0, 1 and 2, JSON artifacts with provenance, every reported number traced to a stored file. |
| Guard against a numerical artefact read as physics | Partly. The time step is a first-class input. Volume is a run-for-run comparison with no fit score; resolution is not addressed; there is one numerics key, named in 14 modules. |
| Add a statistic, a target or an error model for a new question | Ready as a mechanism (registered components with contracts). Three kinds are built in: a mass function of a mass property, a binned median of one property against another, and a summed density. Fractions, scatter, selections by galaxy type and clustering are each a Python extension to write. |

What stops it being picked up cold, in order of weight:

1. **Its own acceptance test is not in the product.** The planted-truth control, the fresh validation with thresholds, the run-clustered intervals, the chain-doubling convergence rule, the gate scoring and the comparison of two calibrations live in two campaign scripts in the dossier: `t4.py` (10,650 lines) and `t5cmp.py` (3,590 lines), with four runners of 480 to 780 lines each. The findings themselves say a new package needs a planted-truth control before its results are trusted. A Campaign Manager given a new model would have to write that again, and four of this campaign's twelve T4 nodes were lost to exactly such campaign-written scripts.
2. **The observation library is thin and unverified.** Five tables; of the figures' inline observations only the z = 0 mass function and the stellar mass density moved, and the baryonic and gas mass functions, metallicity, mass-function evolution, Tully–Fisher and the rest are still literals in figure code. A question about gas, metals, quenching or clustering starts with building the table, its sidecar, its conversion and often its statistic kind. The mechanism is good; the content and the conventions are not there (finding 8).
3. **A store cannot be shared between campaigns, branches or machines.** The run key includes a binary whose bytes change with every commit, and the specs name the store by absolute path (findings 3 and 4). Every node worktree builds its own binary; this campaign worked around it with one frozen build. As it stands each new campaign pays for its design runs again.
4. **Simulation coverage.** A sub-volume can be run only for `lhalo_binary` trees, which covers `mini-millennium`, `millennium`, `micro-uchuu`, `mini-uchuu` and `shin-uchuu`; it has been exercised on Millennium only. `horizontal_hdf5` input must run the whole box, because Mimic's horizontal reader reads every snapshot file whatever the range, and that is the only driver that runs snapshot-scope modules, so every `sham` or `hod` evaluation is a whole box. `consistent_trees_ascii`, `consistent_trees_hdf5` (the `uchuu` package) and `lhalo_hdf5` are refused (`mb/capture.py:74-77`). (An earlier version of this point said calibration meant Millennium subsets in practice and that the Uchuu family was horizontal only; that was wrong for `mini-uchuu` and `shin-uchuu`, which are `lhalo_binary`.)
5. **Structural questions.** "Is structure A better supported than B" is the architecture's central use. Switches and pipelines are held fixed and declared, which is right, but there is no command that compares two calibrations and no way to use a model run as a target.
6. **No guidance for judgement, and no skill.** There is no `mimic-calibration` skill and no row in the `AGENTS.md` routing table. The manual is an accurate 10,700-word reference with nothing on cost, design size, how to choose a discrepancy or a cut, how to read the validation numbers or when to stop waves; the sequence that produced the demonstration is a 776-line runner in the dossier. `benchmark` exits 0 with no verdict line when searches disagree, and later commands do not know whether the emulator passed validation (finding 9).
7. **Scale and cost.** About 3,000 training runs is the ceiling (finding 16); 13 searched parameters is the most tried; a calibration is about 4,000 runs and 15–20 hours on 1/64 of Millennium, much of it store overhead (finding 5).
8. **Two defects to fix first** (findings 1 and 2).

None of these is a design fault. The design (one store, an emulator of statistics, fits separate from runs, registered components) is the right one for a general tool and should be kept. They are the difference between an instrument one campaign drove and a tool the next one can pick up.

### 12.2 Where it is over-built, and how to tighten it

Measured weight (section 12.4): 28,332 package lines (17,223 code, 7,428 non-blank docstring) and 27,808 lines of test Python (26,709 in test modules, 1,099 in two support files), with a further 14,240 lines in two campaign scripts outside the product, 17,200 with their runners, doing work the product should own.

**Why the weight would become a problem as the tool grows:**

- **It cannot currently be trimmed where it is densest.** Fourteen files are hashed into stored identities, and the three most prose-heavy (`component_contracts.py` 52% docstring, `extensions.py` 46%, `reducers.py` 44%) are among them.
- **Rules are written three or four times, and the copies drift.** Seven of the fifteen post-campaign items (1, 6, 9, 10, 13, 14 and 15) are documentation that no longer matched the code.
- **Tests pin wording.** About 340 assertions on message text and 112 regular expressions mean a refactor fails tests without a defect.
- **Every new capability pays the full toll:** a contract, a registry entry, three documents and a set of refusal tests. That is the pattern that produced 28,000 lines.
- **The suite takes 8–9 minutes**, about 45% of it in one module.

**Tightening, in order. Each step is behaviour-preserving and none needs a Mimic run.**

| Step | What | Size | Precondition |
|---|---|---|---|
| 1 | Freeze the identity digests as a version table (finding 3 (i)) | +40 lines | None. It unlocks every step below that touches a hashed file. |
| 2 | Delete what nothing uses: `benchmark.json` format-2 reading and its fixture; the retired polish kept as a test fixture and the tests that test only it; `test_removed.py`; the tests pinning names for the campaign's script; the unverified manifest functions (or wire them in); about ten unreferenced names; write-only store bookkeeping | about −3,000, mostly tests and the 1,890-line fixture | Step 1 for two names |
| 3 | One home for command documentation (the README); the launcher docstring and `cli.py`'s exit-status paragraph become pointers | −500 to −650 | None |
| 4 | One validated reader per stored artifact | −250 to −350 | None |
| 5 | The store: manifest once per command, one run path, split the file | −300, and the throughput gain of finding 5 | None |
| 6 | Docstrings to the style guide: contracts and intent only, no `Attributes:` blocks that restate names, no campaign labels | −2,000 to −3,000 | Step 1 |
| 7 | Tests: assert the error class and the key at fault instead of the sentence; table-drive the 168 refusal cases; an in-process fake runner and class-level fixtures | −1,500 to −2,500, and minutes off the suite | None |
| 8 | Split `benchmark.py` along its section comments | No change in lines; a lower cost of entry | None |

That is roughly 4,000 package lines and 3,000–4,000 test lines out, leaving a package near 24,000.

**Rules to keep the weight off afterwards** (candidates for the bench's section of the Developer Guide):

- One home per rule: the README for the user, a docstring only for a contract the code cannot show.
- No reader without a writer, and no compatibility code before a release has written the format.
- Identity by explicit version, never by source bytes.
- Tests assert outcomes, not wording.
- A capability a campaign needs goes into the product with its controls, not into a parallel campaign script.
- Run the `code-health` skill differentially on each bench change.

### 12.3 Where it is under-built, and how to correct it

| Gap | Correction | Size and cost |
|---|---|---|
| The two P1s (findings 1 and 2) | Resolve training rows by planned key; ensemble-centred autocorrelation, split R-hat and a 50 τ rule | About 150 lines; no run |
| A validation gate in the product (finding 9) | Thresholds declared in the fit definition; the verdict recorded beside the emulator; later commands state it and refuse a failed emulator unless told otherwise; intervals on coverage and false exclusion; sharpness per column | About 200 lines, partly by wiring up the unused `Thresholds` code |
| The agreement gate (finding 6) and the search box (finding 7) | A null control recorded in `benchmark.json`; a relative margin; a flag for a vacuous pass; search the unit cube; `on_face` per parameter; a verdict line and exit status | About 150 lines |
| Comparing two calibrations | A read-only `compare` over two region directories (section 10, item 14) | About 400–600 lines, ported from the 3,590-line campaign script |
| The trust control | A `plant` path: draw points by a declared rule, run them into their own store, build the planted spec and fit, score region containment, widths, recovery and the inert control. This is the tool's own acceptance test for any new model | About 800–1,200 lines, ported from the essentials of `t4.py` |
| A model run as a target | A target kind that reads a stored run's reduction | About 150 lines |
| Store portability and sharing (findings 3 and 4) | `--store`; an explicit "adopt executable" or a physics identity | About 150 lines; one decision on identity |
| Observation conventions (finding 8) | Fill the sidecars from the papers; label assumed errors; stop the tests pinning "not stated"; then move the remaining figure tables as questions need them, each entering a fit only once checked | A person-day, then minutes on the existing store |
| A discrepancy term | The fit already takes `sigma_disc` per statistic; what is missing is a declared method and one more term. Proposed: a floor per statistic from measured sources (the 10-to-50 substep residual, the partial-box offset of finding 14, the scatter between surveys in a compilation), stated in the fit file with its source | Guidance plus about 50 lines for a volume term |
| Columns the instrument cannot see (finding 10) | Emulate the floored-count columns or mask by expected count; the 0.95 rule as a declared setting | About 100 lines; changes the training identity, so emulators are refitted, with no run |
| Judgement and discoverability | A `mimic-calibration` skill and a routing row in `AGENTS.md`: the order of commands, a cost model, design sizes, how to read validation, when to stop waves, how to set a discrepancy | Documents only |
| Simulation coverage | State the limits in the skill: sub-volumes for `lhalo_binary` packages only, whole boxes for horizontal input. A sub-volume for the horizontal reader is a Mimic platform change, for the backlog | Not sized |

The additions come to roughly 2,500–3,000 lines against about 4,000 removed, so the tool ends slightly smaller than it is now, with its weight moved from self-defence to the places a scientific claim rests on. The two campaign scripts, about 14,000 lines, stop being necessary for the next campaign.

**How to do it** (section 13 holds the authoritative order, in which the skill comes last). This is one implementation plan of about a dozen slices under a Project Manager, not a campaign: every item is specified, the controls exist or are small, and the only compute is re-running `region`, its posterior and `check` on the existing store. Order: tightening steps 1–3; the two P1s; the validation gate, the agreement gate and the skill; portability; `compare`, `plant` and the model-run target; then tightening steps 4–8 alongside. The observation work is a person's, in parallel.

### 12.4 Size, by part

Measured at `df0177cd` with Python's `ast` and `tokenize`. "Code" is lines carrying code; "docstring" is non-blank docstring lines; blank lines make up the rest of each total.

| Part of the package (`mimic_bench/`) | Lines | Code | Docstring | Its tests |
|---|---|---|---|---|
| Benchmark search (swarm, polish, check, confirm) | 5,984 | 3,643 | 1,634 | 6,444 |
| Run store and run plumbing | 3,879 | 2,201 | 1,115 | 4,359 |
| Region, posterior and rescore | 3,833 | 2,418 | 941 | 3,279 |
| Spec, design and extension registry | 3,536 | 1,759 | 1,173 | 3,368 |
| Emulator, training and validation | 3,109 | 1,924 | 834 | 3,058 |
| CLI and report | 3,014 | 2,155 | 574 | 1,623 |
| Targets, error models and fit definitions | 2,686 | 1,788 | 563 | 2,944 |
| Statistics and reduction | 1,425 | 775 | 396 | 839 |
| Sensitivity | 866 | 560 | 198 | 795 |
| **Package total** | **28,332** | **17,223** | **7,428** | **26,709** |

| Related part | Lines |
|---|---|
| Test support: `tests/common.py` 718, the retired-polish fixture 381, two test extensions 177 | 1,276 |
| Test data: one JSON fixture 1,890, one spec 102 | 1,992 |
| Launcher `mimic-bench.py` (4 lines of code, 404 of docstring) | 418 |
| Shipped specs and fit definitions (8 YAML files) and one spec extension | 848 |
| Bench manual `README.md` (10,700 words) | 510 |
| `observations/`: reader 311, five tables 417, five sidecars 73, README 58 | 859 |
| `models/*/parameter_ranges.yaml` (three packages) | 380 |
| `bench/calibrations/` (the benchmark parameter set) | 99 |
| Guides and changelog, net added | about 545 |
| **In the product, all told** | **about 62,000** |
| Campaign scripts in the dossier, not in the product: `t4.py` 10,650, `t5cmp.py` 3,590, `planted.py` 258, four runners about 2,700 | about 17,200 |

For scale: the bench at the campaign base was 8,249 package lines and 16,459 lines of Python with its tests. Elsewhere this document's "27,808 test lines" is the test modules plus the two support files (26,709 + 718 + 381); with the two test extensions it is 27,985.

### 12.5 Three example campaigns, and how close the tool is to them

The owner gave three examples of what a Campaign Manager might be asked, as illustrations and not a specification, and asked how close the tool would be to them once the work in this document is done and a skill is written. The test applied here is the owner's: the toolkit should have the general problems solved, and the Campaign Manager fills its own gaps.

**The examples.**

- **Example 1, a new module in an existing model.** Implement a paper's positive AGN feedback at high redshift as a new `sage26` module, then say what happens to the high-redshift gas and stellar mass evolution for the parameter choices that keep the low-redshift fit to agreed observations within an agreed tolerance.
- **Example 2, a model built for a question.** Build a joint SHAM that fits the stellar and black-hole mass functions over as wide a redshift range as possible, then find whether any design of it matches the observed little-red-dot classifications in M★/M_BH against M_BH, varying how the SHAM is built and what it is abundance-matched to; say which designs work and whether any classification is essentially impossible to match this way.
- **Example 3, attribution in an existing model.** Find which `sage16` prescription most affects the abundance of massive quiescent galaxies at z > 3, whether fixing it causes problems for other population statistics at lower redshift against a fixed set of anchor observations, and whether a prescription can be isolated that improves the match with only a weak effect elsewhere.

**What each asks of the tool.**

| Step of the campaign | Example 1 | Example 2 | Example 3 | State after the programme in section 13 |
|---|---|---|---|---|
| Build or change the model | A new module and its parameter | A new package, in several variants | Possibly an alternative prescription | The Campaign Manager's, with Mimic's module skills. Not the bench's job |
| Declare the parameter space | Add the new parameter to the ranges file | Scatter, correlation and evolution parameters per variant | The existing 13 | Ready |
| Statistics the question needs | Gas and stellar mass densities and mass functions against redshift, declared without targets | Mass functions at many snapshots; a number density inside a region of the (M★/M_BH, M_BH) plane | A number density of massive, quiescent galaxies at z > 3 | Built-in kinds cover Example 1. Example 2 and Example 3 need a **selection** (N2 below) |
| Observations for the fit | Low-redshift anchors, some already tabled | A black-hole mass function; little-red-dot abundances and limits | The anchors; a z > 3 quiescent abundance | The mechanism is ready; each new table is the Campaign Manager's, with the literature skill. Example 2 needs **one-sided targets** (N4) |
| "Keep the fit to the anchors within a tolerance" | The core of the question | For the two mass functions | The anchors | Ready: a fit definition, the region and its posterior. This is what the tool is for |
| "What happens to X over those choices" | The answer the owner wants | The plane's occupancy over each consistent design | The anchors' fit once the target is imposed | **Not in the tool today: prediction over a region (N1), now work item WF4** |
| "Which parameter or prescription matters most" | For the new parameter | — | The answer the owner wants | Ready as Sobol indices per column; needs a **summary by statistic and by module (N5)** to be readable |
| "Does fixing it break something else" | — | — | A second fit with the new target, compared with the first | Ready without new runs (`region --fit`, `rescore`), and `compare` once built |
| Compare structures | With and without the module, unless its strength is a continuous parameter | Central: which design works | Alternative prescriptions | `compare` and one calibration per structure (in the programme); each structure pays for its own design runs |
| "Is it impossible" | — | The second half of the question | — | The tool's empty-region answer ("best attainable, not consistent") is the right form. The claim extends only to the structures tried, which is the Campaign Manager's to state |
| Rare objects | High-redshift bins are sparse on a small box | Little red dots are rare | A handful of objects in 1/64 of Millennium | **Weak today (finding 10, N3)**: the count floor and the 0.95 rule hide exactly these columns |
| Trust on a new model | `sage26` needs a planted-truth control once | Each variant, at least lightly | `sage16` has one | `plant`, in the programme |
| Cost per evaluation | A sub-volume of an `lhalo_binary` box | A whole box each time: SHAM runs only under the horizontal driver | A sub-volume, probably a larger one than files 0–7 | A platform limit for Example 2; measure before planning |

**General capabilities the examples reveal that the review's first programme did not have.** Each appears in more than one example, so by the owner's test each belongs in the tool. The owner agreed on 2026-12-04 that they join it; they are in section 13 as WF4 (N1), WF5 (N2), WD6 (N3), WF6 (N4) and WD8 (N5).

- **N1, prediction over a consistent region.** For any declared statistic, fitted or not, the band it spans over the region or the posterior, with a few real runs at chosen draws to confirm the emulator. The pieces exist (every declared statistic is emulated, target or not; the posterior's draws are stored); there is no command. Without it the Campaign Manager can say which parameters are allowed and nothing about what they imply, which is Example 1's whole question. About 250 lines.
- **N2, a selection on a statistic.** A declared filter on output properties (galaxy type, a threshold, a ratio of two properties such as specific star formation rate or M★/M_BH) that any statistic kind can carry. Today every galaxy of the snapshot is passed and a selection means writing an extension kind, as the test extension `fraction_above` does in about 180 lines. Centrals against satellites, quiescent against star-forming and every "population" question need it. About 200 lines, in hashed files, so after WA3.
- **N3, rare populations.** A count-aware treatment for columns with few objects, in place of a one-galaxy floor on a log scale; the expected count per column printed before a design is paid for; guidance on choosing a box so the statistic of interest has enough objects. This widens finding 10's correction.
- **N4, one-sided targets.** An upper or lower limit as a target, scored only when the model is on the wrong side. Implausibility and the score are two-sided today. About 150 lines.
- **N5, a sensitivity summary.** One matrix of statistic by parameter (the largest total index, the direction, the range in dex and in units of the observational error), with parameters grouped by the module that reads them (`module_info.yaml` already lists them). The present tables are about 1,100 lines of a 1,500-line report. About 100 lines.
- **A platform item, not the bench's:** a sub-volume for the horizontal reader, without which every SHAM or HOD evaluation costs a whole box.

**How close, once the programme and the skill are done.**

| | Verdict | What the Campaign Manager still builds for itself |
|---|---|---|
| Example 3 | **Close.** These are the tool's native questions: sensitivity, a region under one fit and under a second, no new runs between them. With N2, N3 and N5 it is a campaign the tool carries | The z > 3 quiescent table and its error; the choice of box so the statistic has objects; any alternative prescription as a module |
| Example 1 | **Close**, given N1. Everything else is in the programme or already works | The module; the new parameter's range; the high-redshift statistics' definitions; the planted-truth control on `sage26` |
| Example 2 | **Part way.** The tool is the inner loop (fit each design's continuous parameters; say whether its consistent region is empty). The outer loop, the space of designs, is the Campaign Manager's by nature, and three things make the inner loop costly: a whole box per evaluation, rare objects, and targets that are limits | The SHAM variants; the black-hole and little-red-dot tables; the plane statistic (a selection in two properties, with N2); the enumeration of designs and the wording of "impossible" |

So the answer to "how close" is: for questions about an existing or modified semi-analytic model on merger trees (Example 1, Example 3 and their kind), close, now that N1–N5 are in the programme; they are about 700–900 lines together and none needs a Mimic run to build. For a model built from scratch under the snapshot scope (Example 2 and its kind), the tool will do its part but the campaign will be dominated by work that is properly the Campaign Manager's, and its cost is set by a platform limit outside the bench.

What the examples do **not** ask for, and should stay out: clustering statistics, luminosities and colours, new samplers, and anything specific to one model. Those are a Campaign Manager's extensions if a question needs them.

## 13. Work Programme (authoritative)

One list, replacing the ordering in section 10 and gathering sections 12.2, 12.3 and 12.5. Each item names where it lives, its size, what it costs in stored identities or Mimic runs, and how to tell it is done. "Free" means no stored identity changes and no Mimic run. Paths: `mb/` is `bench/mimic-bench/mimic_bench/`, `t/` is `bench/mimic-bench/tests/`. Sizes are estimates.

**How to run it.** As two implementation plans under a Project Manager, not a campaign (decision 6): every item is specified and the only compute is re-running analyses on the existing store. The first plan holds phases A and B, in order; the second, phases C to F, is written once the first has landed. C to F can interleave. G is a person's. H is last, because the skill describes the finished tool.

### Phase A. Protect and merge

| ID | Item | Where | Needs the owner | Cost | Done when |
|---|---|---|---|---|---|
| WA1 | Run CI on Linux before `main` moves | Push `integration/calibration` and open a pull request against `origin/main`, which also shows the merge result | **Yes.** A push and a pull request leave the machine: the owner does it or says go | Free | The workflow's bench step passes on `ubuntu-latest`. CI installs the pinned numpy, so the two golden-digest failures of this review's Python 3.12 run (an unpinned numpy 2.2.3) are not expected. A real failure is fixed on the branch before WA2, with WA3 applied first if a hashed file must change (finding 17) |
| WA2 | Bring local `main` up to `origin/main` (a fast-forward of five documentation commits), then merge `integration/calibration` with a merge commit, history preserved; tag the frozen head. Re-check `CHANGELOG.md`'s *Unreleased* section and `README.md` by eye, since both sides changed them | `git pull --ff-only`, then `git merge --no-ff integration/calibration`; tag `e88a55e1` (suggested name `calibration/frozen`) | **Yes.** The merge is the owner's act, or done on the owner's word; pushing `main` and the tag is the owner's | Free. The merge commit is a new head, so a rebuilt `./mimic` has a new hash (finding 3; work item WE2) | `main` contains `31164923`, `e88a55e1`, `0322cb50` and `c10c5820`; on the merged tree `make check-format`, `make`, `make check-generated`, `make check-docs`, `make validate-modules`, `make tests-bench` and `make tests` pass (delegate the long suites, per `AGENTS.md`) |
| WA3 | Freeze the identity digests as an explicit version table for the reducer-set, training and fit identities, all fourteen files, including the observations reader and the two plot helpers (taking those three out of the set is a later, deliberate version bump); add `--no-optional-locks` to the provenance `git status` | `mb/reduction.py:86-93` (six files) and `:291-321` (the two plot helpers enter at `:300-301`, with any extension files); `mb/training.py:139-143, 538-565`; `mb/fit_definition.py:126-131, 705-784`; `mb/environment.py:144` | Decision 2: where it lands. Recommended after WA2, as the first commit of the programme, on the branch the owner names | Free if done right: that is the point | On the campaign spec `reduction.reducer_set_identity` still gives `3e915d45…` (the key under `reductions` in every stored `record.json`); the core fit's identity is still `75a317c0…` (recorded in `bench/calibrations/sage16-fit-core-ss10.yaml`); the training identity recorded in `emulator.json` of emulators `efd7fd09…`, `8b133361…` and `cf405975…` recomputes unchanged; a golden test per identity fails on an unbumped behavioural change; a docstring edit to a hashed file changes no identity |
| WA4 | The `Makefile`'s bench text (appendix); "about 9 min" in four other places | `Makefile:520, 827-831`; `AGENTS.md:50`; `docs/DEVELOPER-GUIDE.md:1889`; `.agents/skills/mimic-validation-and-qa/SKILL.md:44`; `.agents/skills/mimic-change-control/SKILL.md:43` | **Yes, for the `Makefile`** (D11 kept it as the owner's hand edit): the owner makes it or tells the session to | Free | No "~5 min" or "capture tests" remains for the bench |
| WA5 | Cleanup, by the tiers of section 11 | Section 11 | **Yes.** Decision 3: a go-ahead for each tier before anything is removed | Free | About 57 GB freed; the binary, the store and the three T5 emulators still present |
| WA6 | The bench's vision into the bench: the text of *The Bench: Vision* above, with a short note of which principles the programme is still delivering, linked from the manual's opening. It must not cite this document or anything under `docs/dev/` (the reference rule in `AGENTS.md`). The matching line in `docs/VISION.md`'s documentation directory is the owner's edit | `bench/mimic-bench/VISION.md` (recommended) or the opening of `bench/mimic-bench/README.md` | Decision 7: which of the two | Free: neither file is in any identity | The text is in the bench, `make check-docs` passes, and later work items can cite a principle by number. The note is removed at WH2 |

### Phase B. Correctness (the two P1s and the reuse rules)

No item in this phase needs the owner beyond the standing rule to ask before a commit.

| ID | Item | Where | Cost | Done when |
|---|---|---|---|---|
| WB1 | Training resolves each design row by the key the current spec plans (finding 1) | `mb/multi_emulator.py:1270` or `mb/store.py`, not `mb/training.py` | Free | A test changes a held template parameter with no re-run and `emulate` refuses or excludes, naming the reason; the manual's promise at `README.md:428-429` holds |
| WB2 | Posterior convergence: ensemble-centred autocorrelation, split R-hat reported, a retained chain of at least 50 τ, a higher step cap or thinning (finding 2) | `mb/posterior.py:535-548, 804-810` | Free; add fields, do not bump the posterior format | Synthetic AR(1) chains with a known τ are estimated within 10%; a two-mode target is not reported converged; then the T5 posteriors are re-run (WG3) |
| WB3 | An unreadable `record.json` is a failed key, never a partial run to delete (finding 12) | `mb/store.py:804-816, 1738-1741` | Free | A truncated record leaves the directory in place and the command says so |
| WB4 | Inputs Mimic reads at run time (the simulation's metadata, a package's data tables) recorded per attempt and compared on reuse (finding 11) | `mb/store.py:436-440, 605-619` | Free in this form | After editing `omega_matter` a later command refuses to reuse |

### Phase C. Tighten (section 12.2)

| ID | Item | Size | Cost | Done when |
|---|---|---|---|---|
| WC1 | Delete what nothing uses: format-2 reading and `t/benchmark_format_2.json`; `t/lm_polish_base.py` and the tests of it, with the ridge and valley controls ported to the product polish against the known floor; `t/test_removed.py` (keep its four behaviour tests elsewhere); `TestObligations`; the unverified manifest functions or wire them in; about ten unreferenced names; write-only store bookkeeping | about −3,000 | Free (two names need WA3) | Suite passes; no reader for a format no release wrote |
| WC2 | One home for command documentation: the README; the launcher docstring and `mb/cli.py:128-269` become pointers | −500 to −650 | Free | `--help` and the README agree; no test pins unseen prose |
| WC3 | One validated reader per stored artifact (`region.json`, `posterior.json`, `benchmark.json`) | −250 to −350 | Free | Each artifact has one reader, imported by the others |
| WC4 | The store: manifest written once per command or incrementally; `run_set` folded into `run_round`; the file split into inputs, designs and command (finding 5) | −300 | Free while record bytes hold (`GOLDEN_KEYS` guards it) | A measured run rate on a store of the campaign's size that does not fall with store size |
| WC5 | Docstrings to the style guide; the 140 campaign labels removed; real `reason:` text for each parameter from the design decision D4; the "PROVISIONAL" headers | −2,000 to −3,000 | Needs WA3; the spec files' bytes are identities, so batch their edits with WG1 | No campaign label outside `docs/dev/`; the report's parameter table prints real reasons |
| WC6 | Tests assert the error class and key, not the sentence; the 168 refusals table-driven; an in-process fake runner and class-level fixtures; the golden store digests no longer embed the numpy version | −1,500 to −2,500 | Free | Suite under about 5 minutes; a message can be reworded without failing a test |
| WC7 | Split `mb/benchmark.py` into scoring, held-back check, searches, agreement and confirm | No change in lines | Free | `report` and `rescore` import scoring, not a command module |
| WC8 | The weight rules of section 12.2 written into the Developer Guide's bench section | Small | Free | Present |

### Phase D. Trust in what the tool reports

| ID | Item | Where | Cost | Done when |
|---|---|---|---|---|
| WD1 | The validation criterion in the product: thresholds declared with the fit, the verdict recorded beside the emulator, later commands state it and refuse a failed emulator unless told otherwise; intervals on coverage and false exclusion; sharpness per column (finding 9) | `mb/validation.py`, `mb/fit_definition.py`, the commands | Changes the fit identity if declared there; no run | `region` on a failed emulator says so; the ×4 deflated and inflated controls fail the gate |
| WD2 | The agreement gate: a null control recorded in `benchmark.json`, a relative margin, a flag for a vacuous pass, a verdict line and exit status (finding 6) | `mb/benchmark.py:2566-2617, 437-446` | Free; new fields change new files only | On the stored benchmarks the null fails wherever the gate passes |
| WD3 | Search the unit cube; `on_face` per parameter in `best` (finding 7) | `mb/benchmark.py:1429-1445` | Free; bounds are in the set-name hash, so new sets | A best point on a face is reported as such |
| WD4 | The region's interval labelled "sampling only, this emulator"; the wave's volume change stated against the stopping rule; a warning below a declared column count (finding 18) | `mb/region.py` | Free | Present in `region.json` and the report |
| WD5 | Confirmation: floored columns out of the summary, differences in dex, and the other box's run scored against the fit (finding 10, item 12) | `mb/benchmark.py:3520-3567` | Free; version the rule in the confirm hash | A whole-box confirmation prints a fit score |
| WD6 | Sparse columns and rare populations: N3 of section 12.5, with finding 10's support rule as a declared setting | `mb/statistic_columns.py`, `mb/training.py:121` | Changes the training identity: emulators refit, no run | Expected counts printed per column; a low-count column is emulated or masked by a stated rule |
| WD7 | The numerics key sampled evenly to the ends of a range wider than the values conditioned on (finding 13) | `mb/design.py:210-211`; the spec's range | New designs only | Row counts per step value are even |
| WD8 | The report: readable held-back and corner figures; the sensitivity summary N5; a test that validates `bench/calibrations/*.yaml` (finding 15) | `mb/report.py:1605-1612, 1750-1775` | Free | Figures legible on the T5 data; the summary matrix leads the sensitivity section |

### Phase E. Sharing a store

| ID | Item | Where | Cost | Done when |
|---|---|---|---|---|
| WE1 | A `--store` option or environment override; tests no longer assert the campaign's path (finding 4) | `mb/cli.py`; `t/test_second_packages.py:63, 250, 341`; `t/specs/mini-store-test.yaml:102` | Free: the spec bytes are untouched | The shipped spec runs against a store elsewhere and `report` reads it |
| WE2 | The executable's identity (finding 3 (ii)). **Recommended, awaiting the owner's confirmation: adoption by verification.** A store keeps the identity it was created with as its build lineage, so no existing key changes. A new binary joins the lineage only through an explicit `adopt` step that re-runs a small fixed set of stored keys with it and requires every stored reduction to come back identical; the adoption is recorded with the binary's hash, commit and that evidence. A mismatch refuses, naming the statistic that moved: the model's output has changed and it needs a store of its own. `run` on an unknown binary refuses and names the step | `mb/store.py:694` and a new command | Free: existing keys are untouched. An adoption costs a handful of runs | A rebuild on another day, or on `main` after the merge, adopts in minutes and reuses the stored runs; a binary with changed physics is refused |
| WE3 | Requested points rounded to about 12 significant digits and the BLAS recorded; the design's log-scale mapping made the same on every platform; later, emulators stored as arrays and not pickles (finding 16). The mapping was found by WA1's CI: `_from_unit` computes `10 ** (...)` through the C library's `log10` and `pow`, which differ in the last bit between macOS and glibc (one value of the test fixture's Sobol row printed `…244` on macOS and `…245` on Linux), and a run key hashes the printed digits, so a design planned on another platform names other keys and reuses nothing. A portable mapping (decimal or correctly rounded arithmetic) re-keys every existing design, so it needs a mapping version recorded with each design, the stored designs keeping the values they were planned with | `mb/polish.py:391-443`; `mb/design.py` `_from_unit`; `mb/multi_emulator.py` | A polish-version bump; a mapping version for new designs; an emulator format bump for the third | A rerun on another BLAS reuses its sets; a design planned on Linux and on macOS names the same keys |

### Phase F. General capabilities

| ID | Item | Size | Cost | Done when |
|---|---|---|---|---|
| WF1 | `compare`: two calibrations, read-only, over two region directories, allowing two specs (section 10, item 14) | 400–600 | Free | It reproduces the campaign script's readings on the 10 and 50 substep calibrations and accepts two structures |
| WF2 | `plant`: the planted-truth control as a command, ported from the essentials of `t4.py`: points by a declared rule, their own store, the planted spec and fit, and the scoring of containment, widths, recovery and the inert control | 800–1,200 | Free to build; a control costs runs when used | It reproduces a T4 point's score from the stored runs |
| WF3 | A model run as a target | about 150 | Free | A fit against a stored run's own statistics loads and scores |
| WF4 | `predict` (N1): any declared statistic's band over a region or posterior, with real runs at chosen draws | about 250 | Free; confirmation runs are ordinary stored runs | For the T5 region it gives the held-back statistics' bands, and real runs fall inside them at the stated rate |
| WF5 | A selection on a statistic (N2) | about 200 | In hashed files: after WA3, with a version bump that leaves existing reductions valid | A quiescent fraction and a centrals-only mass function are declared with no extension file |
| WF6 | One-sided targets (N4) | about 150 | Changes the fit identity for fits that use one | An upper limit scores zero when satisfied |
| WF7 | The ranges: hold RecycleFraction (and consider Yield) with an IMF reason; widen the faces the posterior reached (finding 7). **Owner decision** | `models/sage16/parameter_ranges.yaml` | New designs | Recorded |
| WF8 | A general numerics key in place of `SubSteps` named in 14 modules | Not sized | Later, when a second key is needed | — |

### Phase G. Observations (a person's, in parallel)

| ID | Item | Cost | Done when |
|---|---|---|---|
| WG1 | Fill the five sidecars from the papers; declare the real conversions and what each error means; label assumed errors; settle the black-hole–bulge table's conventions and binning; make the stellar-mass-density figure and spec agree; stop `t/test_observations.py:499, 504-596` pinning "not stated" (finding 8) | A table or sidecar edit changes the fit identity; a mass-axis conversion also changes the reducer-set identity and needs runs, so batch them | Each table is marked checked against its paper or says why not |
| WG2 | A discrepancy method: a declared floor per statistic from measured sources, written in the fit file with its source (section 12.3). **Owner decision** | A new fit definition; no run | Recorded in the fit file and the manual |
| WG3 | Re-run `region` with its posterior, the benchmark's scoring and `check` on the store under WB2, WG1 and WG2; make the four corrections to `findings.md` listed at the end of section 4.2 | Minutes to hours of analysis; no Mimic run unless a mass axis changed | The T5 statements are either restated or withdrawn |
| WG4 | Move further figure tables into `observations/` as questions need them | Per table | Each enters a fit only once checked |

### Phase H. The skill and the guidance (last)

| ID | Item | Done when |
|---|---|---|
| WH1 | A `mimic-calibration` skill and a routing row in `AGENTS.md`: what the tool answers and what it does not; the order of commands; a cost model; design sizes; how to choose a box so a statistic has objects; how to read validation; when to stop waves; how to set a discrepancy; when a planted-truth control is needed; how to add a table, a statistic, a structure; the limits (tree formats, whole boxes under the horizontal driver, about 3,000 training runs) | A Campaign Manager can plan Example 3 of section 12.5 from the skill alone |
| WH2 | The manual gains the judgement guidance the skill points to; the Developer Guide's extension section loses its audit prose; the "still delivering" note comes out of the bench's vision (WA6) | Present |

### For Mimic's backlog, outside the bench

- Refuse a run-file key that nothing reads, at any level (the campaign's proposed `docs/VISION.md` line; add the line when the change lands).
- Output field selection, so a calibration run does not write every property.
- A sub-volume for the horizontal reader, so a snapshot-scope model need not run a whole box per evaluation.
- The plotting engine to expose `observations/` to model packages: the `sage16` and `sage26` mass-function and mass-density figures find it four directories above their own file, so a package outside the repository (`ModelPath`) fails the import, and with the figure registry loaded eagerly every figure of that package fails (raised by the automated review of pull request #17; the figures' own comment states the limit).
- For the toolkit: check-plan's lint refusing an allowed path under a protected glob (post-campaign item 2), and the lesson that a campaign-written runner or verdict script needs a dry run with its exact arguments against the live store.

### The owner's decisions on the programme

All eight were decided on 2026-12-04; the owner took the recommendations and authorised the session to commit, push and merge. The owner's acts in the phase A table (WA1, WA2, the `Makefile` edit of WA4 and the cleanup of WA5) are therefore done by the session on that word, not waited for.

1. **Executable identity (WE2): adoption by verification.** The alternative, a key on a "physics identity", was weighed and set aside: hashing the model's sources re-keys a store on every comment or formatting change and still misses the compiler, which is the fault finding 3 describes one level down; a hand-kept physics version is exactly the silent, stale state `docs/VISION.md` exists to prevent, in a tool whose users will be changing physics as their normal work. Verification asks the only question that matters to the store, whether the model's output is the same, and answers it by running the model. Three settings were decided with it. Equality is exact: every stored reduction re-run must come back identical, and a tolerance is introduced only if a measured difference justifies it. A store is therefore shared across platforms only where the platforms are shown to give the same output; until then sharing is same-platform, and the bench's vision says so. The adopt set spans the design (its corners and its centre) and covers every statistic. Its limit is stated in the skill: it shows equality at the points and statistics it re-runs, so a change whose effect lies wholly elsewhere would pass; a change to the module pipeline or a parameter is caught regardless, because the run file is part of the key.
2. **Where the first changes land (WA3 and phase B): after the merge, on the working branch `bench/programme`**, cut from the merged `main`, which the owner authorised the session to create. Each slice reaches `main` through a pull request, so it runs CI on Linux. One exception: if WA1's CI fails in one of the fourteen identity-hashed files, WA3 lands on `integration/calibration` first and the fix follows it there, before the merge (finding 17).
3. **The cleanup tiers (WA5): go-ahead for "remove now"**, with two changes. The four receipt directories (`n05-obs-figures`, `n12g-confirm`, `n17-final/ratchet`, `n16-docs`, about 1.7 GB) are held back so the receipts' citations keep resolving. The T4 emulators and the planted store are kept at least until WB2 lands: T4's pre-declared convergence condition was met only by the biased estimator, so a re-check of T4's posteriors under the corrected one (P3 in particular, never re-opened) must stay possible, and those emulators are regenerable only on this BLAS and library set. `trash` is used throughout; where it cannot move a directory on an external volume, the session asks before deleting it.
4. **The general capabilities:** N1, N2, N4 and N5 join the tool.
5. **The discrepancy method (WG2): a floor per statistic from measured sources** (the 10-to-50 substep residual, the partial-box offset of finding 14, the scatter between surveys within a compilation), stated in the fit file with its source and committed before the WG3 re-analysis it decides. **The IMF-set parameters (WF7): RecycleFraction is held** at the IMF value (0.43, Chabrier), because the targets are converted under a fixed IMF; **Yield stays free**, with a range justified by the uncertainty in stellar yields for that IMF; lower bounds are widened by a decade where a posterior piles on a face. WF7, WG1 and WG2 are batched, since all three change identities or designs and feed WG3. **Amended (owner, 2026-12-15):** for a numerics study (Result 3) the floor excludes the substep residual, which is that study's measurement; it is built from the partial-box offset and the scatter between surveys only, the latter including a modern z ≈ 0 stellar mass function beside Baldry et al. (2008) ([`MIMIC-PAPER-RESULTS-PLAN.md`](MIMIC-PAPER-RESULTS-PLAN.md), step 2).
6. **How to run the programme: two implementation plans under a Project Manager**, with the observation work alongside as a person's. The first plan holds phases A and B; the second, phases C to F, is written only once the first has landed, because WA3, WB1 and WB2 change the ground its items stand on.
7. **The vision's home (WA6): its own `bench/mimic-bench/VISION.md`.** The matching line in `docs/VISION.md`'s documentation directory remains the owner's edit.
8. **This document is committed**, on `main` after WA2's fast-forward to `origin/main` and not before: a local commit on `main` before it would make `git pull --ff-only` fail.

### After the first plan

The first plan (phases A and B) ends here. Its operations and slices are, in order: WA1 and WA2 done by the session before the plan runs, then WA3, WA4, WA6 and WB1 to WB4 as slices on `bench/programme`, then WA5 by the session once the merge is pushed. When the plan has landed and its pull request is merged, the next steps are these, in this order.

1. **Decide whether T4 is re-checked.** Re-run T4's posteriors (P1 to P3) under the corrected estimator of WB2, on the kept T4 emulators, and record whether the pre-declared convergence condition now holds and whether any T4 verdict moves. Then the second cleanup tier (the T4 emulators and the planted store, about 7 GB) can be removed or kept for the paper as decided then.
2. **Write the second plan**, phases C to F, with the `implementation-plan` skill, from the merged tree and its current line numbers rather than the ones cited in this section. Hold to the weight rules of section 12.2 and to the bench's vision. WC5's edits to the spec files are batched with WG1, since those files' bytes are identities. WE2 is built to decision 1's settings.
3. **Start phase G in parallel**, as a person's work: WG1 (the sidecars and conversions), WG2 under decision 5's method and WF7 under decision 5's ranges, batched. WG3, the re-analysis of T5 under WB2, WG1 and WG2 with the four corrections to `findings.md`, follows once all three are in.
4. **Phase H last**, once the tool is right: the `mimic-calibration` skill and its routing row in `AGENTS.md` (WH1), then the manual's judgement guidance and the removal of the vision's "still delivering" note (WH2).
5. **Outside the bench:** the owner's line in `docs/VISION.md`'s documentation directory for `bench/mimic-bench/VISION.md`, and the four items above carried into `docs/dev/MIMIC-BACKLOG.md`.

## Review Coverage Summary (for sections 1–11)

- **Scope reviewed:** every file under `bench/` and `observations/` at `df0177cd`, the five moved figures, the three `parameter_ranges.yaml` files, all changed documents and skills, the protected `Makefile` text; the dossier's brief, notes, decisions, evidence, findings, retrospective, four audit rounds, the T4 and T5 receipts and stored artifacts, and nine child handoffs.
- **Requirements checked against:** `brief.md` T1–T8 and *Instruments*; `inputs/owner-notes.md`; `docs/VISION.md`; `docs/STYLE-GUIDE.md`.
- **Dimensions checked:** requirements fit, correctness, boundary conditions, state and resources, data contracts, numerical and scientific validity, performance, tests, diagnosability, portability, maintainability, documentation. Concurrency was checked for the store lock only. Security was limited to path handling and the extension loader (paths are refused outside the repository; extension files and emulator pickles execute code by design).
- **Validation run:** the build and the six gates in a fresh clone; the bench suite under Python 3.12; the User Guide's remake command against the store; about twenty targeted experiments by the reviewers, whose scripts are kept in `archive/2026-12-04-calibration-campaign-review/`. **Not run:** `make tests`, the reference-identity gate, anything on Linux, any Mimic run beyond the suite's own.
- **Lint:** the formatter gates were re-run; no separate lint verdict was commissioned.

## Appendix: Paste-Ready Makefile Text (work item WA4)

Line 520:

```make
	@echo "  make tests-bench        - Run the bench self-tests (manual, ~9 min; the three test classes that run ./mimic need it built for sage16 on mini-millennium with the mini-millennium trees and otherwise skip; not run by make tests)"
```

Lines 827–831:

```make
# Bench self-tests: stdlib-unittest suite for bench/mimic-bench/ (calibrating a model package
# against observations through Mimic's run-file interface). Independent of MODEL/SIMULATION.
# Manual, about 9 minutes: `make tests` does not run it; CI does. Like the converter suite it
# needs the venv stack (numpy, scipy, h5py, PyYAML, matplotlib, scikit-learn), so it reuses
# CONVERTER_PYTHON. The three test classes that run ./mimic need it built for sage16 on
# mini-millennium, with the mini-millennium trees, and skip with a stated reason without them.
```
