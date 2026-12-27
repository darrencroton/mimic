# Mimic Paper Results Plan

**Purpose:** Define the three results the Mimic paper rests on: for each, the question, the runs, the data and figures, the checks, and what counts as done.
**Status:** Active, revised 2026-12-27. The order of work is [the pathway](MIMIC-DEVELOPMENT-PATHWAY.md)'s: Mimic and the toolkits are made ready, v1.8 is released, and the owner then starts the results one at a time, in the order 3, 2, 1. Results 1 and 2 are run from their definitions here; Result 3 is a campaign.

| Result | Tools | Data today |
|---|---|---|
| [1. The benchmark](#result-1-the-benchmark) | Ready: the matrix has run through `mpirun`, and `sage26` peaks at 3.3 GB on whole micro-Uchuu under the horizontal driver | None. Every `benchmarks/matrix_*` directory is a test from before the wall-time fix `f71608c2` and cannot be cited |
| [2. The module ladder](#result-2-the-module-ladder) | Ready | A complete set from 2026-12-24, made before v1.8 and not yet read into the paper |
| [3. Recalibration](#result-3-recalibration-when-the-numerics-change) | The core changes and the definitions are in; the campaign's first milestone makes the instrument precise enough | The `sage16` baseline at 10 substeps only |

*Phase G* below is the campaign `phase-g` (December 2026), which measured the floors, calibrated `sage16` at 10 substeps and made the present ladder tables. Its dossier is `/Users/dcroton/Local/git-repos/campaigns/phase-g` on the Mac Studio.

Result 3 runs first, on v1.8. Results 2 and 1 follow, in that order, on *the final version*: v1.8, or the release that closes Result 3 if it changed Mimic ([the pathway](MIMIC-DEVELOPMENT-PATHWAY.md#phase-5-the-three-results) says why). Each ends as data on disk that one command can remake, so a figure can change without new runs.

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

**What the text must say.**
- The boxes' parameters are those of SAGE26 Paper I: the baryon fraction is 0.17 on the Millennium boxes and 0.15 on mini-Uchuu, for both packages. The tables of 2026-12-24 used 0.17 on mini-Uchuu.
- `sage26` is the SAGE26 code at v1.1.2, not the model as Paper I ran it: v1.1.x added ram-pressure stripping, which the last rung isolates, and corrected factors of h and conservation.
- This is one path through the physics, and the order of the steps matters.
- The first `sage26` rung differs from the last `sage16` rung in parameter values as well as in code: `FeedbackReheatingEpsilon` (2.9 against 3.0) and `ReIncorporationFactor` (0.19 against 0.15) on every box. `RadioModeEfficiency` is the same in effect, `sage26`'s being `sage16`'s 0.08 times the box's h. The join control, at `sage16`'s values, separates parameters from code.
- Where the star formation rung lies above the baryon line, the excess is satellites: with centrals alone no bin does.
- By eye, the shipped `sage26` lies above Baldry et al. (2008) at the high-mass end on Millennium. Quantify this before it is written.

**Practical.** Use a fresh work directory: the driver refuses complete runs made by another executable. Compress the whole-box output and allow 1.6 TB (about 1.2 TB was used). The last run took 24.5 hours, of which the reduction, limited by the disk, took about 10.5: size the reducers by the disk, not the processors.

**Done when** all 59 runs are made at the release commit, every check passes, the tables and figures are in one results directory the paper can name, and the findings are read into the paper's claims.

---

## Result 3: Recalibration When the Numerics Change

**Question.** How far must the calibrated parameters move to keep the same fit to the observations when the numerics change?

- **(a)** The model integrated as coupled rate equations, in the fork `sage16rate` and, if wanted, `sage26rate`. Each fork is compared with its parent in two ways of equal weight: calibration against calibration, and against the parent's published results.
- **(b)** The time step, from 1 to 200 substeps, with the shipped 10 marked: the convergence curve at fixed parameters, and the parameters the same fit requires at each step count. This comes first, because it needs no fork.
- **(c)** Both together: the fork against its own substep count.

The fit is to the z = 0 stellar mass function. Mass functions at higher redshift, the star formation history and the black hole relation are held back as checks.

### Milestones

Each banks a result the paper can use alone. The campaign stops at a gate that does not pass.

| # | Milestone | Ends with |
|---|---|---|
| 1 | **The instrument made fit for this measurement** (below) | **A hard gate:** no Result 3 measurement is made until every item passes |
| 2 | Cost pilots at 1, 10 and 200 substeps, and a reproducible measurement of how far the shipped `sage16` is from converged | A compute limit for each later milestone, set by the owner |
| 3 | The time step for `sage16`, then for `sage26` | Result 3(b), complete without a fork |
| 4 | The case for `sage16rate`: its rate laws on mini-Millennium, with the check that they have no side effects, and their cost and memory | **The owner's go or no-go** |
| 5 | The fork built | Convergence and module-order independence shown |
| 6 | The fork calibrated and compared | Results 3(a) and 3(c) for `sage16` |
| 7 | `sage26rate`, optional | The same for `sage26`, or a follow-on campaign |

**Milestone 1, item by item.**
1. **Refine the emulator inside the fitted region** until its error there is below the floor. It is now about 2.3 times the floor (median 0.075 dex) and supplies about 79% of the posterior variance, so a shift of a few hundredths of a dex would be hidden. Look hardest at low `SfrEfficiency`, where the 13 wrongly excluded held-out runs concentrate (p = 0.002). Report the in-region emulator variance with the baseline.
2. **Run a fresh, blind planted control:** a new point and seed, distinct posterior seeds, and truths never shown to any seat. Phase G's was not blind.
3. **Keep the validation limit fixed in advance.** The range specs state it: 0.075 on 512 held-out runs, with its pass probabilities. When the signed calibration used it, it had been set after the result, on 256 runs.
4. **Recompute the baseline posterior** on the present sampler (`posterior.json` format 4).
5. **Use the planted-control rules for a range of substeps** (`sage16-substeps-plant-rule.yaml`, `sage26-millennium-plant-rule.yaml`): one point at 1 substep and one at 200, with containment judged at 99.74%. The rule signed first covers 10 substeps only.

The evidence behind this list and the reading rules is phase G's post-campaign review, `docs/post-campaign-review.md` in its dossier (sections 4.3 and 7.2).

### The baseline it starts from

- **Parameters:** `bench/calibrations/sage16-millennium-ss10-r2.yaml`, `sage16` at 10 substeps on Millennium tree files 0 to 7. It agrees with Baldry et al. (2008) by the standard recorded before its runs, with a validation limit loosened after the result was seen.
- **Frozen definitions:** the fits, check and ranges in `bench/mimic-bench/specs/` and the packages' `parameter_ranges.yaml`. The campaign never changes its own target.
- **Floors (`sigma_disc`), in dex, for `sage16` and `sage26`:** `smf_z0` 0.032638 and 0.032282, `smf_z0_driver` 0.032657 and 0.032316, `smf_z1p25` 0.060957 and 0.060836, `smf_z2p25` 0.128389 and 0.065393, `sfrd` 0.039639 and 0.039231, `bhbm_z0` 0 for both. At z = 2.25 `sage26`'s partial-box offset is lost in counting noise and entered as 0, while `sage16`'s rests on one point with 6 galaxies, so compare the two models there in dex and never by pass or fail. The floors leave out the substep residual, because that is what this result measures.
- **`sage26` has no baseline calibration yet;** Milestone 3 makes it at 10 substeps. Its range spec, fits, check and plant rule are the `specs/sage26-millennium-*` files. The owner signed the two fits, the check and the plant rule on 2026-12-27, with `sage16-substeps-plant-rule.yaml`. The measurements behind the floors, the identifiable parameters and the prices below are in `archive/dev-plans/BENCH-DEFINITION-MEASUREMENTS.md`.

### Rules for reading the results

- The baseline already fails three of the four held-back checks (`smf_z1p25`, `smf_z2p25`, `bhbm_z0`), and so does the shipped `sage16`. The check is read as a change from that.
- Only 8 parameters are constrained. `FracZleaveDisk`, `ThresholdMajorMerger` and `ThresholdSatDisruption` have no effect on the z = 0 mass function. Say so up front.
- The floors were measured at 10 substeps. That they hold at other counts is an assumption, stated as one. Their estimators' known weaknesses are recorded and stay frozen.
- The comparison is repeated against Driver et al. (2022) as a test of the choice of target. Its wider region partly reflects 9 bins against Baldry's 23.
- `sage26`'s substep axis uses one fixed-scheme template, with the count set by the spec. Its shipped dynamic scheme gives 10 substeps except where a tree link skips a snapshot.
- Each model keeps its shipped module order. Order dependence, if measured, is a separate result.
- **Attribution is the largest scientific risk.** A fork's shift mixes the change of numerics with re-derived physics. The parent at a converged step count is the numerics-only reference, and each change of physics gets its own ablation.
- Mode-loss flags from early sampler resets are expected (7 to 10 were measured). If thin lobes stop the posteriors converging, a sampler redesign is considered on that evidence only: more walkers (104 or above), density-weighted resets and leave-one-walker-out diagnostics first.

### Data, figures and practical notes

**Data.** The run store; a region, posterior and benchmark for each step count and model; the convergence tables; the fork's tagged branch.

**In the paper.** The convergence curve; each parameter against step count with its allowed region; the parent's and the fork's regions side by side. Sections 9 and 10.

**Practical.**
- **Run times on the Mac Studio,** Millennium files 0 to 7, one run alone at 1, 10 and 200 substeps: `sage16` 4.8, 17 and 274 s; `sage26` 21, 86 and 1,420 s. At eight workers the range design and held-out set (3,072 runs) are priced at 5.6 hours for `sage16` and 29.4 for `sage26`, from 128-run pilots in which no run failed (2026-12-26). A whole-box `sage26` run at 10 substeps takes just under 2 hours with three at once.
- **Benchmarks at 200 substeps come on top of that price.** At about 1,750 runs each and eight workers, one is about 18 hours for `sage16` and 3.9 days for `sage26`. A planted control needs its own benchmark at each of its points. Whether more workers shorten this is not measured.
- **Give `sage26` a larger `--timeout-s`** than the default 900 s, which it passes at roughly 115 to 125 substeps.
- **Expect `plant run` to stop when a posterior does not converge.** All three planted posteriors kept from phase G stopped short by the bench's own rule, one after 1,000,000 steps, and the control passed by comparing independent posteriors (`plant score --independent-region`). Plan for that route at both points.
- A benchmark is about 1,750 runs, and a posterior takes hours (4.9 measured). Phase G's exit test, one calibration from signed definitions to parameters, took about four and a half days.
- Put the run store on the internal SSD, or on LaCie Big when space matters, never on Scratch (`--store` or `MIMIC_BENCH_STORE`). Eight `sage16` runs at once on Millennium files 0 to 7 at 10 substeps took 143 to 159 s each on Scratch in phase G, 26 s on LaCie Big and 19 to 23 s on the SSD (2026-12-26; Mimic's own time, without the bench's reduction).
- Literature access is allowed, through ai-agent-science's `literature`, `frame` and `readers` skills, to re-derive the fork's laws for example. The frozen targets are not reopened.

**Done when** every milestone has banked its result or been refused with its reasons, the findings are signed off, and they are read into the paper's claims.

---

## What a Campaign Brief Carries

Rules earlier campaigns paid for. The brief states them or says why one does not apply.

**Before launch**
- Write each excluded product path exactly as `- product: <path>`, and check that `campaign-preflight` counts as many as were meant. Write the no-delete rule as one more bullet of the same section. The toolkit carries the Exclusions to every seat, so do not tell the Campaign Manager to copy them into node plans, as older briefs do. What a `product:` line cannot cover (git history, other checkouts, absolute paths) is a prompt rule unless a sandbox policy denies it.
- Name the ledger directory (`- Ledger directory:`), the per-target and campaign budgets, and the toolkit commit.
- Price the work from a pilot of the whole sequence, not from one run's time. Phase G's exit test was estimated at three hours of runs and took four and a half days.
- State the pass probability of every gate judged on a sample, at its planned size, before sign-off.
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

**Review and sign-off**
- The plan reviewer and the auditor are not both on the Campaign Manager's model family.
- The auditor gets a read-only clone and the upstream source, audits the product as well as the wording, and has a stated stop rule. What remains after its last round goes to the owner as a question with options.
- A rejected reviewer's finding is read by a second seat.
- The integration branch is pushed and CI is green on Linux before sign-off.
- An update from an upstream code covers its plotting scripts and documents as well as its source.
- Receipts quote logs in fenced blocks with the linter's tab rule off.
- Whether the merge into `main` waits for the post-campaign review is the owner's choice for each campaign.
