# Mimic Paper Results Plan

**Purpose:** Define the three results the Mimic paper rests on: for each, the question, the runs, the data and figures, the checks, and what counts as done.
**Status:** Active, revised 2027-01-02. Result 3's first campaign is closed. The order of work is [the pathway](MIMIC-DEVELOPMENT-PATHWAY.md)'s: the release that closes that campaign's changes is v1.8.1; and Result 3's second campaign, `r3-joint-fits`, is written and waits for the owner's approval, with Result 2 as one of its nodes and Result 1 as its last part.

| Result | Tools | Data today |
|---|---|---|
| [1. The benchmark](#result-1-the-benchmark) | Ready: the matrix has run through `mpirun`, and `sage26` peaks at 3.3 GB on whole micro-Uchuu under the horizontal driver | None. Every `benchmarks/matrix_*` directory is a test from before the wall-time fix `f71608c2` and cannot be cited |
| [2. The module ladder](#result-2-the-module-ladder) | Ready | A complete set from 2026-12-24, made before v1.8 and not yet read into the paper |
| [3. Recalibration](#result-3-recalibration-when-the-numerics-change) | Ready for most of what remains. Fits to several redshifts need new definitions and, for the massive end, perhaps an extension ([backlog](MIMIC-BACKLOG.md#from-the-bench-programme)) | The first campaign's: convergence curves, fits at five step counts, transfer tests, both rate versions calibrated, held-back checks. Not yet read into the paper |

*Phase G* below is the campaign `phase-g` (December 2026), which measured the floors, calibrated `sage16` at 10 substeps and made the present ladder tables. Its dossier is `campaigns/phase-g` on the Mac Studio. *The first campaign* is `r3-recalibration`, with its dossier at `campaigns/r3-recalibration`; *the seed* is `next-campaign-seed.md` there.

Results 1 and 2 run on *the final version*: the release that closes the first campaign's changes ([the pathway](MIMIC-DEVELOPMENT-PATHWAY.md#phase-5-the-three-results) says what would change it). Each result ends as data on disk that one command can remake, so a figure can change without new runs.

---

## Result 1: The Benchmark

**Question.** What does Mimic cost to run, and how does that scale with the simulation, the model, the output and the number of MPI ranks?

**Runs.**

| Axis | Values |
|---|---|
| Machines | A MacBook Pro and a Mac Studio, each separately with the same setup |
| Boxes | mini-Millennium, micro-Uchuu, Millennium, mini-Uchuu, each whole |
| Models | `halos-only`, `sage16`, `sage26` |
| Output | The final snapshot only; every snapshot |
| Ranks | Serial, and MPI at rank counts agreed with the owner for each machine before the run |

With serial and one MPI count that is 48 runs on each machine.

**Command.** `scripts/benchmark_matrix.py`, with `--models`, `--simulations`, `--outputs final all`, `--ranks` and `--scratch`.

**Data.** `benchmarks/matrix_<label>_<stamp>/summary.csv` from each machine: wall time, peak memory, halos, galaxies, output size, hardware, compiler and commit.

**In the paper.** One table per machine, made by the paper workspace's `scripts/benchmark_table.py`, in Section 8.

**Checks.**
- Every row is from the unmodified release commit, and no run failed.
- Galaxy counts agree between serial and MPI runs, which the script checks, and between machines, which it cannot. The halo count comes from the input's headers, so its agreement shows nothing.
- Nothing else ran on the machine.

**Practical.**
- It is the last part of Result 3's second campaign (owner, 2027-01-02): on the owner's word for each machine, when that machine is clear, by default both side by side at the very end. The Campaign Manager runs it on the Mac Studio and, over ssh, on the MacBook Pro, since MPI cannot run in a child's sandbox.
- mini-Uchuu with every snapshot written is hundreds of GB, so `--scratch` points at a large volume.
- Under MPI only rank 0's peak memory is recorded, and the table says so.
- With the L-Halo readers, ranks share out whole tree files, so ranks beyond the file count sit idle (mini-Millennium has 8 files, micro-Uchuu 4). The rank counts respect that.
- `sage26` is the slow one: on the Mac Studio the full model took about 2 hours on Millennium and 3.8 on mini-Uchuu in the ladder, with up to three runs side by side.
- The script clean-builds in its checkout, so nothing else is built there meanwhile.

**Done when** both machines have a complete `summary.csv` at the release commit, every check passes, and the two tables build in the paper.

---

## Result 2: The Module Ladder

**Question.** What does each group of physics do to the galaxy population, as a model is built up one step at a time?

**Runs.** 18 rungs: 11 of `sage16`, from halo tracking alone to the shipped model, then 7 of `sage26`, from its classic configuration to the shipped model. Each runs on mini-Millennium, Millennium and mini-Uchuu. With a join control and the shipped controls that is 59 runs. The rungs are listed in `experiments/lab-ladder/README.md`.

**Command.** `python experiments/lab-ladder/ladder.py all`.

**Data.** Tables per rung and box at eight snapshots: the stellar mass function, the stellar-to-halo mass relation, the mass in each reservoir, the cosmic star formation history and the galaxy counts. Their schema is `experiments/lab-ladder/SCHEMA.md`.

**In the paper.** Five figures per box, drawn by the paper workspace's `scripts/ladder_figures.py`, in Section 9. The script runs unchanged on the tables of 2026-12-24 for all three boxes (checked 2026-12-26).

**Checks.** The ladder's own (79 in the last run), all passing, from one commit.

**Three kinds of model on the same trees (owner, 2026-12-31).** The paper says that a semi-analytic model, abundance matching and a halo occupation model run on one core and the same trees, and one more figure of Result 2 shows it: the mean number of galaxies per halo against halo mass, centrals and satellites in separate panels, for `sage16`, `sham` and `hod`. It illustrates the platform and claims nothing new about galaxies. The ladder's driver does not make it.
- **The specification** is the paper workspace's `mimic-paper-workspace/paper/r2-campaign-requests.md`, from the root of this repository: the set-up, what the paper needs back, the cautions, and the earlier measurement to start from. The brief of `r3-joint-fits` has taken it (its target D), and the file says so beside the item.
- **The proposed set-up** is each model's shipped run file for `micro-uchuu-horizontal`, unchanged, at snapshot 49; the three samples cut to `hod`'s number density; and `sage16` repeated at 30 substeps, to say whether its curves move. The runs take seconds to minutes. The campaign may improve the set-up, and records why.
- **What it makes:** a binned table for each model with counts and errors; the samples' sizes, thresholds and satellite fractions; the run files and the commit; and the script that measured them. These are products of the evidence node and change nothing in Mimic. The script that draws the figure belongs in the paper workspace, beside `scripts/ladder_figures.py`.

**What the text must say.**
- The boxes' parameters are those of SAGE26 Paper I: the baryon fraction is 0.17 on the Millennium boxes and 0.15 on mini-Uchuu, for both packages. The tables of 2026-12-24 used 0.17 on mini-Uchuu.
- `sage26` is the SAGE26 code at v1.1.2, not the model as Paper I ran it: v1.1.x added ram-pressure stripping, which the last rung isolates, and corrected factors of h and conservation.
- This is one path through the physics, and the order of the steps matters.
- The first `sage26` rung differs from the last `sage16` rung in parameter values as well as in code: `FeedbackReheatingEpsilon` (2.9 against 3.0) and `ReIncorporationFactor` (0.19 against 0.15) on every box. `RadioModeEfficiency` is the same in effect, `sage26`'s being `sage16`'s 0.08 times the box's h. The join control, at `sage16`'s values, separates parameters from code.
- Where the star formation rung lies above the baryon line, the excess is satellites: with centrals alone no bin does.
- The shipped `sage26` lies far above Baldry et al. (2008) at the high-mass end. On Millennium tree files 0 to 7 it has 143 galaxies above 10^11.5 solar masses (h = 0.7), about 10 times the number Baldry et al. give, which rests on 10 observed galaxies. Mimic's table of Driver et al. (2022) gives about 2 to 2.4 times Baldry's density there, so settle the comparison with a second survey before the text quotes a multiple. The counts are in `campaigns/r3-recalibration/product/model-plots/massive-end.csv`.

**Where it runs.** As one evidence node in stage 1 of Result 3's second campaign, beside that stage's cheap runs, the three-kinds figure with it. It needs the same release, machine and disk. Rungs for the corrected model and the rate version of each family would be natural last steps, but they change `experiments/lab-ladder` and its tests, which the campaign may not do. The owner decided against them on 2027-01-02.

**Practical.** Use a fresh work directory: the driver refuses complete runs made by another executable. Compress the whole-box output and allow 1.6 TB (about 1.2 TB was used). The last run took 24.5 hours, of which the reduction, limited by the disk, took about 10.5: size the reducers by the disk, not the processors.

**Done when** all 59 runs are made at the release commit, every check passes, the three-kinds tables are made at the same commit, the tables and figures are in one results directory the paper can name, and the findings are read into the paper's claims.

---

## Result 3: Recalibration When the Numerics Change

**Question.** When a model's numerics change, how do its calibrated parameters move while its fit to the observations stays equivalent?

**What it is for (owner, 2026-12-28).** The paper presents Mimic as a toolkit and a workflow. This result demonstrates both on `sage16` and `sage26`; it is not a precise measurement of either, and it does the least that gives an honest version of each figure. *Equivalent* is roughly as good as the model fits as shipped. A shortcoming that would take days to remove goes into the paper's discussion.

Two changes are made, alone and together: the time step, from 1 to 200 substeps with the shipped 10 marked; and each model integrated as coupled rate equations, in `sage16rate` and `sage26rate`, each set beside its parent.

### What the First Campaign Banked

`r3-recalibration` fitted every model to one statistic, the z = 0 stellar mass function of Baldry et al. (2008), on Millennium tree files 0 to 7. Its findings are `campaigns/r3-recalibration/findings.md`; its tables, draft figures and index of runs are in `product/paper-data/` beside it, where one command makes the tables and figures again.

- **Convergence at fixed parameters,** 1 to 1,000 steps. At 10 steps total stellar mass is 1.66 (`sage16`) and 1.19 (`sage26`) times its value at 1,000. With the corrections on it is 1.10 and 1.07, and in both rate versions 1.03.
- **Corrections to the step-dependent updates,** as run-file options that are off by default: `PublishedRadioHeating` in both models and `FFBMaxMassLoading` in `sage26`.
- **Fits at 1, 5, 10, 50 and 200 steps** of released and corrected `sage16` and corrected `sage26`, and of both rate versions at 10 segments. Every one has an equivalent fit. The chains of corrected `sage26` at 5, 10 and 50 steps stopped before they converged, so those fits are provisional.
- **The transfer test.** From 10 to 200 steps without refitting, the same parameter sets get worse by a median factor of 3.5 in released `sage16`, 1.2 in corrected `sage16` and 0.95 in `sage16rate`; 1.12 in corrected `sage26` (provisional) and 1.00 in `sage26rate`.
- **Data held back from the fits.** Neither version of `sage16` is worse than the released model. Both versions of `sage26` are worse at z = 1.25 and in the star formation history.
- **The massive end.** Above 10^11.5 solar masses `sage26` has about 10 times the number of Baldry et al. (2008) as released, 25 times with the corrections on, and 16 times once refitted (25 as a refitted rate version).

### What the Paper Leads With

The owner accepted this order on 2027-01-02. The thread is that a calibration belongs to the numerical scheme it was made under, and that the toolkit measures by how much.

1. **The cause:** the convergence curves.
2. **The effect:** the transfer test, stated as a paired change, run by run, and not as a pass or a fail.
3. **Recalibration restores the fit at every step count,** as a claim that a good fit exists, which rests on real runs.
4. **The rate versions** as a capability: they depend least on the step count, and not at all on the order of their rate modules.

"No parameter moves" goes to the discussion. It is a null result of low power: the 68% intervals span factors of about 2 to 35, because the emulator's error sets them. The distance between fits in all parameters together, the heating radius as the main cause, the held-back data and the massive end go there too, and the paper quotes no `sage26` parameter unless part C below supplies it.

Left out on purpose, each a sentence in the discussion: a planted control over the range of substeps, a calibration of a rate version against its parent's published population, and a split of a rate version's shift between its numerics and its rewritten laws.

### What Remains: the Second Campaign

It is `r3-joint-fits`, written with the owner from the seed; its brief is `campaigns/r3-joint-fits/brief.md`. It has two stages, and Result 1 is its last part. When stage 1 closes the data for Results 2 and 3 as defined are complete, and with Result 1 run, those of all three.

**Stage 1: parts A, B and D, about three to four days.**

| Part | What it does | What it needs |
|---|---|---|
| **A. Analyse again** | The paired transfer ratios with their ranges, for every model and direction, and the figure of them, which the paper leads with and does not have. "Shifted within its uncertainty" reported beside "moved". The best fits scored on tree files 8 to 15, which no fit saw. The distance between independent replicates, as the noise floor for a distance between fits. The misfit stated as a score, with its value per bin | The data on disk, no model runs, about half a day |
| **B. Cheap runs** | The three parts of the heating correction, each on and off, at 10, 200 and 1,000 steps (24 runs). The convergence curves at the best-fit parameters (16). The corrected parents' fitted draws and best fits run in the rate versions (42). The transfer test on fresh draws, and the best fits at other step counts (100). The three short `sage26` chains run until they converge | About 100 to 300 runs and 10 hours of sampling, one to two days. `PublishedRadioHeating` switches the three parts together, so separating them needs trial builds that are not merged |
| **D. Result 2** | [The ladder](#result-2-the-module-ladder) and its figure of three kinds of model on the same trees, as one evidence node beside part B | The release tag, about a day limited by the disk, 1.6 TB. The three-kinds runs are small and need micro-Uchuu's trees |

**Stage 2: part C, the joint fits, one to two weeks.** It starts only on the owner's word, after the owner has seen stage 1, and never holds up the sign-off of stage 1.

- **What it does.** It fits each model to low and high redshift together, with the massive end constrained, and records the best sets for `sage16` and `sage26`, stepped and rate. These are the parameter sets the owner is considering for the paper. A printed `sage26` set says that it is for SAGE26 v1.1.2.
- **What it needs.** New fit definitions, emulators, posteriors and confirming runs. The first emulators need no new training runs if the stored runs can be adopted under a spec that no longer holds the high-redshift statistics back; test that first, because it decides the cost. Then a second wave of training runs near the first posterior, and a pilot to price the whole.
- **What the owner decided (2027-01-02), to confirm or change at the stage gate.** All six models get a set, in the order released `sage16`, `sage16rate`, released `sage26`, `sage26rate`, corrected `sage16`, corrected `sage26`. Each keeps its variant's rule for feedback in a burst. The fit is the mass functions at z = 0 and z = 1.25 and Driver et al. (2022) as an upper limit on its two bins from 10^11.25 to 10^11.75 solar masses, every weight 1; the star formation history, z = 2.25 and the black hole relation stay held back. The Campaign Manager writes the rule for an acceptable fit before its runs. 10 steps and segments only. Tree files 0 to 7, with each best fit run once on files 0 to 63. A second wave is allowed from the start.

**The campaign changes only `bench/`,** so that the release stays the final version for Results 1 and 2. A change to a model or the core is the owner's to decide.

### What It Starts From

- **Parameter sets:** `bench/calibrations/`, whose README says how to use one. A `corrected` set belongs only with its options on. The `sage26` and `sage26rate` sets are demonstrations, not recommended for science.
- **Frozen definitions:** the fits, checks and specs in `bench/mimic-bench/specs/` and the packages' `parameter_ranges.yaml`. A campaign never changes its own target; part C's new definitions are signed before its runs.
- **Stored runs:** `campaigns/results/r3-recalibration/workspace/stores`. Every training run's reductions hold the mass functions at z = 0, 1.25 and 2.25, the star formation history and the black hole relation.
- **Floors (`sigma_disc`), in dex, for `sage16` and `sage26`:** `smf_z0` 0.032638 and 0.032282, `smf_z0_driver` 0.032657 and 0.032316, `smf_z1p25` 0.060957 and 0.060836, `smf_z2p25` 0.128389 and 0.065393, `sfrd` 0.039639 and 0.039231, `bhbm_z0` 0 for both. At z = 2.25 `sage26`'s partial-box offset is lost in counting noise and entered as 0, while `sage16`'s rests on one point with 6 galaxies, so compare the two models there in dex and never by pass or fail. The floors leave out the substep residual, because that is what this result measures. The measurements behind them are in `archive/dev-plans/BENCH-DEFINITION-MEASUREMENTS.md`.

### Rules for Reading the Results

- **The emulator set the answer.** Its error (0.05 to 0.14 dex for `sage16`) was larger than the score's (about 0.034), so typical draws from a posterior fitted about as well as the released model while the best runs fitted far better. Plan a second wave of training runs near the first posterior from the start.
- **The massive end must be in the fit.** The z = 0 mass function below 10^11.3 does not constrain the radio mode once the heating is corrected: `RadioModeEfficiency` was unconstrained in corrected `sage26` at every step count.
- **Check at the start that every new statistic can be emulated.** In one emulator the mass function at z = 2.25 had no predicted column.
- **Run chains until they converge.** Three stopped at 300,000 steps and needed about 390,000 to 500,000.
- **Use the full number of starts for a set the paper prints.** Shortened searches for a best fit ended at different points.
- **The allowance for 8 of 512 tree files was measured on the released models, and the first campaign's fits lean on it at z = 0 only.** That it holds for the corrected and rate versions is an assumption, stated as one. So is that the floors, measured at 10 substeps, hold at other counts.
- The released models themselves pass the held-back limit of 1.5 per point in one test of eight. A check is read as a change from that.
- The z = 0 mass function constrains 5 to 8 of the 12 or 15 searched parameters, depending on the case. In `sage16`, `FracZleaveDisk`, `ThresholdMajorMerger` and `ThresholdSatDisruption` have no effect on it. Say so up front.
- A fit against Driver et al. (2022) tests the choice of target. Its wider region partly reflects 9 bins against Baldry's 23.
- `sage26`'s substep axis uses the fixed scheme, with the count set by the spec. Its shipped dynamic scheme gives nearly the same galaxies as 10 fixed steps.
- Each stepped model keeps its shipped module order. Order dependence, if measured, is a separate result.
- **Attribution is the largest scientific risk.** A rate version differs from its corrected parent in its rewritten laws as well as its numerics, and the comparison measures both together. The paper says so.
- Mode-loss flags from early sampler resets are expected. If thin lobes stop the posteriors converging, a sampler redesign is considered on that evidence only: more walkers (104 or above), density-weighted resets and leave-one-walker-out diagnostics first.

### Data, Figures and Practical Notes

**Data.** The run stores; for each fit a region, a posterior and twenty real runs, with a search for the best run at some; the tables of convergence, parameters, fits and transfers; the parameter sets.

**In the paper.** The convergence curve; the transfer test; each model beside its rate version. Each parameter against step count, with its allowed region, belongs with the discussion. Sections 9 and 10.

**Practical.**
- **Run times on the Mac Studio,** Millennium files 0 to 7, one run alone at 1, 10 and 200 substeps: `sage16` 4.8, 17 and 274 s; `sage26` 21, 86 and 1,420 s. A whole-box `sage26` run at 10 substeps takes just under 2 hours with three at once.
- **The rate versions take about 16 and 7 times their parents' time** (376 s against 23 s, and 753 s against 104 s, at 10 segments on a busy machine), so their fits dominate the bill of part C. The cost is in accepted steps, not in retried ones ([backlog](MIMIC-BACKLOG.md#rate-mode)).
- **A calibration took 16 to 24 hours** in the first campaign, with shortened searches for the best fit: 24 for `sage26rate`, 23 for corrected `sage26`, and 16 each for `sage16rate` and corrected `sage16`.
- **A full search for the best fit is about 1,750 runs.** At 200 substeps and eight workers that is about 18 hours for `sage16` and 3.9 days for `sage26`. Whether more workers shorten it in proportion is not measured.
- **Take a finish time from the pace of the first 128 runs of the real design.** Estimates from one run at the shipped parameters were wrong by up to 11 hours, because the search ranges hold much slower runs.
- **Give `sage26` a larger `--timeout-s`** than the default 900 s, which it passes at roughly 115 to 125 substeps.
- **Start chains in turn.** A posterior that finishes while another command holds the store's lock is lost ([backlog](MIMIC-BACKLOG.md#from-the-bench-programme)).
- Put the run store on the internal SSD, or on the external campaign drive when space matters, never on Scratch (`--store` or `MIMIC_BENCH_STORE`). Eight `sage16` runs at once on Millennium files 0 to 7 at 10 substeps took 143 to 159 s each on Scratch in phase G, 26 s on the campaign drive and 19 to 23 s on the SSD (2026-12-26; Mimic's own time, without the bench's reduction).
- Literature access is allowed, through ai-agent-science's `literature`, `frame` and `readers` skills. Part C's survey at the massive end needs it.

**Done when** stage 1 has banked parts A and B, its findings are signed off, and they are read into the paper's claims. Stage 2 is done when each set it was asked for is recorded, or refused with the reasons, and signed off in its turn.

---

## What a Campaign Brief Carries

Rules earlier campaigns paid for. The brief states them or says why one does not apply.

**Before launch**
- Write each excluded product path exactly as `- product: <path>`, and check that `campaign-preflight` counts as many as were meant. Write the no-delete rule as one more bullet of the same section. The toolkit carries the Exclusions to every seat, so do not tell the Campaign Manager to copy them into node plans, as older briefs do. What a `product:` line cannot cover (git history, other checkouts, absolute paths) is a prompt rule unless a sandbox policy denies it.
- Name the ledger directory (`- Ledger directory:`), the per-target and campaign budgets, and the toolkit commit.
- Price the work from a pilot of the whole sequence, not from one run's time. Phase G's exit test was estimated at three hours of runs and took four and a half days.
- State the pass probability of every gate judged on a sample, at its planned size, before sign-off.
- Make every target's "done when" stand alone. "As M3" let a condition be called met without its test.
- Put a departure from a published model among the decisions reserved to the owner. One that was not put to the owner cost about two days.
- For a campaign with a dashboard, name it and say who publishes, from which machine, and what is held back. The page is public and shows results by default, and after the owner's first approval its updates need no other.
- Grant the authority for natural or obvious choices from the start, with its bounds: no target, tolerance, narrowing, outside change, deletion or sign-off.
- Say which rules "be pragmatic about strictness" covers. A relaxation made after a result is seen is reported as not blind in every file it touches.
- Pin the toolchain and switch off its automatic updates for the campaign's length.
- Name what no seat may read, and make the exclusion mechanical (a sparse checkout, not a read denial inside a worktree): `docs/dev/`, in every checkout and in git history; the main checkout's `archive/` and `.orchestrator/`, where copies of these plans sit; ai-agent-coder's `archive/`; the Obsidian vault and the owner's page; other campaigns' workspaces; other sessions' transcripts and scratch space; and any reference the campaign is meant to work without.

**While it runs**
- Build each node's `policy.json` as an allowlist from the brief's allowed paths.
- Order comment, docstring and test-only fixes before the runs of record, with a rule for when style rounds stop. A later comment-only change is proven by identical object code and a byte-identical regenerated baseline, not by re-measuring.
- An instrument restored byte for byte gets controls for the rules that changed, not for the whole instrument.
- Compare outputs by content; executables are not an object of proof.
- A node that registers a test for a simulation runs that simulation's tests before it merges.
- Code the campaign writes is reviewed and green in CI before a later milestone measures with it.
- A wait on an outside condition, such as CI, is checked once soon after it starts. One that repeated the same error every minute, unseen, cost eight hours.
- A finish time comes from the pace of the first runs of the real design, not from one run at the shipped parameters.
- A runner is tried in the node's own sandbox with the real number of workers. A trial of two runs in turn missed a fault that 20 threads found.
- Every standard figure is drawn for a best fit as soon as there is one. An excess beyond the fitted range was found only after the audit.

**Review and sign-off**
- The plan reviewer and the auditor are not both on the Campaign Manager's model family.
- The auditor gets a read-only clone and the upstream source, audits the product as well as the wording, and has a stated stop rule. What remains after its last round goes to the owner as a question with options.
- A rejected reviewer's finding is read by a second seat.
- Anything added to the findings after the audit gets a second read, and a note for someone outside is read again after every later evidence entry. One note went stale within ten hours.
- A claim about what a paper says is checked against the paper itself.
- The integration branch is pushed and CI is green on Linux before sign-off.
- An update from an upstream code covers its plotting scripts and documents as well as its source.
- Receipts quote logs in fenced blocks with the linter's tab rule off.
- Whether the merge into `main` waits for the post-campaign review is the owner's choice for each campaign.
