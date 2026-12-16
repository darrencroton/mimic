# Mimic Paper Results Plan

**Purpose:** The standing plan for producing the Mimic paper's three results: how ready Mimic and its tools are for each, and the ordered steps before the Result 3 campaign. It is the readiness review of 2026-12-10, kept current as the steps are done.
**Status:** Active, revised 2026-12-16: `lab-ladder` (Result 2) ran, was signed off, reviewed and merged into `main`, and step 3a, the port of `sage26` to SAGE26 v1.1.2, is ready for the owner to launch (dossier `campaigns/sage26-v112`, written and reviewed 2026-12-16); steps 1 and 2 are done (the standard of a fit apart) and committed in `ca397a21`; SAGE26 has released v1.1.x, which answers the second hand-back and changes the model, which is why step 3a exists. Result 1 needs no Mimic work, and Result 2's product is made and waits for the paper and for the `sage26` rungs to be re-run after step 3a. Result 3 needs phase G (the owner's), phase G's re-analysis, and then its campaign; the bench work it needed (step 4) is done and on `main` (2026-12-11). The order of the wider road is [the pathway](MIMIC-DEVELOPMENT-PATHWAY.md#the-sequence-from-here-owner-2026-11-17); this document details its paper-results part.

---

## The Three Results

The paper is a platform paper for PASA (its workspace is `mimic-paper-workspace/`, outside this repository). It rests on three results, chosen on 2026-11-23:

- **Result 1, the benchmark.** Whole Millennium, mini-Millennium, micro-Uchuu and mini-Uchuu, on a MacBook Pro and a Mac Studio. Output at the final snapshot and at every snapshot, with and without MPI. Reported as a table of wall time, halos and galaxies processed, peak memory and output size, run on the release the paper describes.
- **Result 2, the module ladder.** `sage16` built up from no physics modules (halo tracking, the halo mass function times the baryon fraction) one logical group at a time to the full model, then through `sage26`'s switches to the shipped `sage26`. Shown as the stellar mass function at each step, one line per addition, with the stellar-to-halo mass relation, the star formation history and the baryon budget beside it.
- **Result 3, recalibration when the numerics change.** How far the calibrated parameters must move to keep the same fit to the observations (the z = 0 stellar mass function first, with others held back as checks):
  - (b) when the time step goes from 1 to 200 substeps, with the shipped 10 marked;
  - (a) when the model is integrated as coupled rate equations, in the forks `sage16rate` and later `sage26rate`;
  - (c) both together.

## Readiness

| Result | Mimic itself | Tools | What is left |
|---|---|---|---|
| 1, benchmark | Ready | Ready (`scripts/benchmark_matrix.py`); a script from its CSV files to the paper's table is the only gap | Runs only; the paper's numbers come from the release |
| 2, module ladder | Ready | Built by `lab-ladder` (2026-12-16): its run driver, reducer and first-look plotter are on `main` in `experiments/lab-ladder/`, with `make tests-ladder` | The paper takes the findings in; the `sage26` rungs are re-run after step 3a |
| 3(b), time step | Ready: `SubSteps` from 1 to 100,000 is accepted | The bench runs it, but its observations and discrepancy floors are not ready (phase G), (phase G); the four capabilities it lacked are built (step 4, done 2026-12-11) | Phase G, then a campaign |
| 3(a, c), forks | Ready to start, with one contract gap and owner decisions | `compare` cannot compare different parameter sets (the bench plan adds it) | A large campaign |

### Result 1

- **The tool.** `scripts/benchmark_matrix.py` takes `--models`, `--simulations`, `--outputs final all` and `--ranks`, and covers all four boxes and their `-horizontal` variants. It records wall time, peak RSS, halos, galaxies, output bytes, the hardware and the commit to `benchmarks/matrix_<label>_<stamp>/summary.csv`. Its default models are `halos-only sage16`; add `sage26` if the paper wants it.
- **What exists.** No benchmark of record yet: every `matrix_*` directory is a test run from before `f71608c2`, so none can be cited.
- **Practicalities.**
  - The MacBook Pro needs the trees: Millennium is 74 GB, mini-Uchuu 151 GB.
  - mini-Uchuu with output at every snapshot is hundreds of GB, so use `--scratch` on a large volume.
  - Under MPI only rank 0's peak memory is recorded.
  - `sage26`'s peak memory at scale is unmeasured (the backlog's `sage26` section), so make one `sage26` run before a large one.
  - `mpirun` itself has not yet been exercised through the script.

### Result 2

- **Re-pinning `lab-ladder`** (done 2026-12-15; the campaign ran and closed on 2026-12-16, [Step 0](#step-0-results-1-and-2-any-time-independent-of-result-3) has its state). The dossier is `campaigns/lab-ladder` on the Mac Studio, outside this repository. Before launch:
  - move its base to a commit that carries the `sage26` v1.0.1 import (`08b861bf` or later);
  - update the `campaign-policy.json` hash it pins;
  - bring its platform notes to v1.0.1: the refusal of an unread run-file parameter, and `sage26`'s dynamic substep scheme at 10 to 30;
  - correct "SAGE26 v1.0" to v1.0.1.
- **Design points for its brief.**
  - Modules declare dependencies that are enforced at start-up (infall needs the infall budget, which needs reionization; star formation needs its apply module; mergers need the merger clock). The ladder therefore adds dependency-closed groups, not strictly one module at a time.
  - Each rung drops the parameters its modules do not read, or Mimic refuses the run file.
  - The join between the packages: run `sage26`'s classic configuration at fixed 10 substeps, since `sage16` runs fixed 10 and the shipped `sage26` runs dynamic 10 to 30. Re-check that it still matches `sage16`; before v1.0.1 it did, with 0.98 of galaxies within 0.1 dex at z = 0 (`lab-physics`).
  - Add the halo mass function times the baryon fraction as the starting line.
  - The `ConcentrationOn` and `BulgeSizeOn` rungs will look flat: in `lab-physics` they changed no compared property.
- **Not needed, but useful:** a multi-run overlay in `mimic-plot`, and a stellar-to-halo mass figure for `sage16`.
- **Taking it into the paper.** Result 2's findings are not yet in the paper workspace; taking them in is the paper skill's next step for this result, with two corrections to the campaign's findings report, both recorded in the dossier:
  - the join between the packages differs from `sage16`'s last rung in two shipped parameter values as well as in code (`FeedbackReheatingEpsilon` 3.0 in `sage16` and 2.9 in `sage26`, `ReIncorporationFactor` 0.15 and 0.19), so its differences are not the code's alone;
  - the "unexplained" excess of the star formation rung over the baryon line is satellites: with centrals alone no bin lies above the line.
- **The paper's figures for it** are to be redrawn from the tables with a lean script in the paper workspace, to the list in the review's section 6 ([`LAB-LADDER-CAMPAIGN-REVIEW.md`](LAB-LADDER-CAMPAIGN-REVIEW.md)), and not by polishing `experiments/lab-ladder/plot.py`.

### Result 3

**The observations and floors (phase G, [`CALIBRATION-CAMPAIGN-REVIEW.md`](CALIBRATION-CAMPAIGN-REVIEW.md), section 13).**
- All five sidecars in `observations/*.yaml` read `checked: "not checked: the paper was not consulted"`, and every shipped `sigma_disc` is 0.
- The z = 0 stellar mass function, R3's primary target, is a third party's rework of Baldry et al. (2008) (Salpeter, h = 1). Its `sigma_phi` is about seven times the table's own scatter, and it sits 0.064 dex above the paper's fit, unexplained (the review, section 3). Its conversion was copied from SAGE's figure.
- **The floor method would hide R3's signal.** Decision 5 of the review builds each statistic's floor partly from "the 10-to-50 substep residual". For a numerics study that residual is the measurement: a floor built from it widens the regions and absorbs the effect. For R3 the floor uses the partial-box offset and the scatter between surveys only.

**The bench.** Four capabilities were missing, and all four are built (step 4, done 2026-12-11):
- validation judged in bins of `SubSteps`, so the ends of the range are checked;
- the template's numerics settings (`TimestepScheme` and the dynamic clamp, which keeps every `sage26` run between 10 and 30 substeps) declared rather than held silently;
- `compare` with a declared parent-to-fork correspondence, since today it pairs parameters by name;
- `trend`, reading posteriors along the `SubSteps` axis.

**The rate mode.**
- It is tested only on fixtures with constant coefficients. No real model's cost, memory or stiffness has been measured.
- **One contract gap.** In `sage16` a satellite's star formation ejects gas from its central's `HotGas` (`models/sage16/modules/sage_apply_star_formation_supernova/`). A rate transfer can deliver to the central (`to_record: central`) but always takes from the evaluated record. The fork either gains a donor-on-central transfer in the core (medium-sized work) or accepts a physics change (ejecting from the satellite's own reheated gas). `sage26` meets the same gap through its CGM-regime ejection.
- **Everything else can be handled inside a package.**
  - The radio-mode heating radius updated at each segment boundary, or a core state kind for it.
  - Caps re-derived as laws: the bulk of the work, and physics, not porting.
  - Reservoirs widened to `double`.
  - Observers for the rate outputs.
  - `sage26`'s star-formation history arrays written by a discrete module.
- **Owner decisions:** clamp or refuse negative residues (601 `MetalsHotGas` rows in `sage16`), the standard of a fit, and the compute limits. [`MIMIC-COUPLED-RATE-FORMULATION-PLAN.md`](MIMIC-COUPLED-RATE-FORMULATION-PLAN.md) holds the rest of what a fork meets.
- **The largest scientific risk is attribution.** A fork's parameter shift mixes the change of numerics with the re-derived physics. The parent at a converged step count, from R3(b), is the numerics-only reference, and the fork's brief designs an ablation for each change.

**A signal already exists.** The calibration campaign found that going from 10 to 50 substeps moves the posterior by more than its own noise in 10 of 14 coordinates (the review, section 4).

**What the shipped dynamic scheme does (measured 2026-12-16).** With the shipped `sage26` settings (10 per dynamical time, floor 10, ceiling 30) the dynamic scheme is the fixed scheme at 10 except on tree links that skip a snapshot. This bears on Result 3(b) for `sage26`, whose numerics axis is one fixed-scheme template per `SubSteps` point (decided 2026-12-15). The census, its sizes and its evidence are in the pathway's [Where Things Stand](MIMIC-DEVELOPMENT-PATHWAY.md#where-things-stand).

---

## The Steps

| Step | Work | Who | Size | Depends on |
|---|---|---|---|---|
| 0 | Re-pin and launch `lab-ladder` (Result 2; **done 2026-12-16**: re-pinned, run, signed off, reviewed and merged); run Result 1 whenever the Studio is free | Owner, with a session | About 3 days of campaign once launched (it ran about 25 hours) | Nothing |
| 1 | Phase G's WG1: the observations checked against their papers (**done 2026-12-15**) | **Owner**, with a session | 1 to 3 days | Nothing |
| 2 | The owner's decisions (**done 2026-12-15**, except the standard of a fit) | **Owner** decides; a session drafts | About half a day | 1 (at least the Baldry decision) |
| 3 | Phase G's WG2 and WF7, and `sage26`'s ranges | A session; **owner signs off** | About 2 days and a few hundred runs | 1 and 2; `sage26`'s ranges on 3a |
| 3a | `sage26` brought to SAGE26 v1.1.2 | A port campaign: a session writes the brief, the owner launches | About 3 days (`sage26-v101` ran 2026-12-08 to 12-10) | `lab-ladder` signed off (owner's choice; done 2026-12-16) |
| 4 | The bench work (**done 2026-12-11**) | A Project Manager, then a post-run review | Five slices | Nothing |
| 5 | Phase G's WG3, the exit test | A session | Mostly reuses the stored runs | 1 to 4 |
| 6 | The Result 3 campaign: brief, then launch | Owner, with a session | Weeks (`calibration` alone ran 8 to 9 days) | 5 |

Each step below ends with what marks it done; the next step starts only when every step it depends on is done.

### Step 0: Results 1 and 2 (any time, independent of Result 3)

**Result 1** needs `scripts/benchmark_matrix.py` at a commit after `f71608c2`, the trees on each machine, and a `--scratch` volume with hundreds of GB free.

Done when:
- a `summary.csv` exists from each machine, at one commit, covering the four boxes, both output modes and the chosen rank counts;
- the paper's numbers are re-run on the release the paper describes (pathway step 5).

**Result 2** needs the `lab-ladder` dossier and the re-pin and design points under *Result 2* above.

**State (2026-12-15).** Re-pinned to `main` at `ca397a21` (the corrected observation tables), toolkit `24b0a74`; the join rung and the baryon-budget starting line added; disk 2 TB with every whole-box run compressed, and a single run over 300 GB comes to the owner; reviewed clean by the external panel. Its `sage26` rungs run SAGE26 v1.0.1; once step 3a lands they are re-run by the campaign's one command, with a rung added for each new switch (`RamPressureStrippingOn`).

**State (2026-12-16): Result 2's campaign is done.** `lab-ladder` ran from 2026-12-15 to 12-16 and was signed off by the owner on 2026-12-16: 18 rungs (11 of `sage16`, 7 of `sage26`), 56 runs, every ladder control passing. Its product is 284 tables, a schema and first-look figures in the dossier, the raw output (1.0 TB) on the LaCie at `/Volumes/LaCie/lab-ladder-campaign/workspace/record` (kept until the paper's figures are final; its `sage26` half, 544 GB, is superseded when the v1.1.2 rungs are run), and one command, `python experiments/lab-ladder/ladder.py all`, which is on `main` by pull request #21 with the manual suite `make tests-ladder`, run by CI. The post-campaign review ([`LAB-LADDER-CAMPAIGN-REVIEW.md`](LAB-LADDER-CAMPAIGN-REVIEW.md)) found it a pass with risks, and its findings were addressed the same day; the record is the pathway's [Where Things Stand](MIMIC-DEVELOPMENT-PATHWAY.md#where-things-stand). What is left for Result 2 is the paper (under *Result 2* above) and the re-run of the `sage26` rungs after step 3a, whose revision of the ladder is set out there.

Done when:
- the brief is re-pinned, with the halo-mass-function start and the fixed-10 join added;
- `campaign-preflight --owner` says `ready`, and the campaign is launched;
- the campaign is signed off, with its findings and figures in its dossier.

### Step 1: The observations (the owner's)

1. Get the five source papers with the `literature` skill:
   - Baldry et al. (2008) for the stellar mass function;
   - Muzzin et al. (2013) for the stellar mass functions at higher redshift;
   - Marchesini et al. (2009) for the stellar mass density compilation;
   - Driver et al. (2018) for the cosmic star formation rate density;
   - Scott et al. (2013), Davis et al. (2019) and Sahu et al. (2019) for the black-hole–bulge compilation.
2. Check each table in `observations/*.yaml` against its paper: the values, the power of h, the IMF, the units and what the errors mean. Fill the "not stated" fields and set `checked:`.
3. Decide whether the Baldry table stays or is replaced. It is Result 3's primary target, so it must be right.
4. Choose Result 3's held-back checks from the tables that exist: the Muzzin mass functions at z ≈ 1.25 and 2.25, the black-hole–bulge relation and the star formation rate density.
   - The stellar mass density "cannot be passed by any model" (the review, *Executive Summary*).
   - Decide whether a missing table is worth adding: gas fractions, the Tully–Fisher relation, the HI mass function, the quiescent fraction or metallicity (WG4).

Done when:
- each of the five sidecars states its units, power of h, IMF and what its errors mean, from its paper, and its `checked:` names the paper consulted;
- the conversions the specs declare agree with the sidecars;
- the Baldry table is decided (kept, or replaced by a named table), with the reason written down;
- Result 3's held-back checks are chosen, and any new table (WG4) is named or ruled out.

**State (2026-12-15).** The five tables were checked against their papers; the findings and the owner's decisions (O1 to O8, every recommendation taken) are in [`WG1-OBSERVATIONS-CHECK.md`](WG1-OBSERVATIONS-CHECK.md). In short: Baldry et al. (2008) stays the primary target, re-taken from the authors' own data file with the conversion corrected (the shipped one placed it 0.05 dex high in mass); the held-back checks are Muzzin et al.'s mass functions at z 1.0 to 1.5 and 2.0 to 2.5 and Driver et al.'s star formation rate density; the stellar mass density is corrected but is not a Result 3 check; the black-hole–bulge table is rebuilt from Davis et al. and Sahu et al. only; no further table except one modern z ≈ 0 stellar mass function, added as a target-sensitivity check for Result 3 and as the source of the floor's between-survey term (owner, 2026-12-15), and being chosen. The corrections land as one reviewed change.

Editing an observation file changes the identity of any fit that uses it. That is expected, since step 3 writes new fit definitions.

### Step 2: The owner's decisions

- **The discrepancy floor.** Amend the review's decision 5 so that a numerics study's floor excludes the substep residual: the partial-box offset and the scatter between surveys only.
- **WF7.** Hold `RecycleFraction` at the IMF value (0.43, Chabrier), keep `Yield` free with a justified range, and widen a lower bound by a decade where a posterior piles on its face.
- **The standard of a fit.** Which statistics are fitted and which held back, and to what tolerance. The owner writes their own answer first and keeps it outside every repository ([`MIMIC-COUPLED-RATE-FORMULATION-PLAN.md`](MIMIC-COUPLED-RATE-FORMULATION-PLAN.md), *To Settle*, item 1).
- **The numerics axis for `sage26`.** Fixed `SubSteps` per point (a fixed-scheme template), or the dynamic scheme with its clamp widened. The bench plan's manual text recommends the fixed scheme for a step-count axis.
- **Now or in the Result 3 brief:** the residue policy, the donor-on-central transfer or the physics change, and the compute limit per milestone.

Depends on step 1, at least the Baldry decision, since the floor depends on the target.

**Decided (owner, 2026-12-15).** Decision 5 is amended (in the review): a numerics study's floor excludes the substep residual. WF7 is confirmed as written. The `sage26` numerics axis is one fixed-scheme template per `SubSteps` point. The modern z ≈ 0 stellar mass function of step 1 supplies the floor's between-survey term, and Result 3's comparison is repeated against it as a target-sensitivity check. Still open: the standard of a fit (the owner's, written first and kept outside every repository), and the residue policy, the donor-on-central transfer and the compute limit, which may wait for the Result 3 brief.

Done when:
- decision 5 is amended in the review;
- WF7 is confirmed;
- the standard of a fit is decided, with the owner's own answer kept outside every repository;
- the `sage26` axis is chosen;
- the decisions are written into this step and committed.

### Step 3: Floors, IMF parameters and ranges (a session, signed off by the owner)

- A pilot measuring the partial-box offset; then each statistic's floor, set with its source recorded.
- New fit definitions with `validation` blocks, declaring `validation.substeps_bins` where the spec has a `SubSteps` range, with the hold-out sized by the manual's *Sizing a design and a held-out set*.
- A spec with the stellar mass function primary and the other statistics held back.
- WF7 in `models/sage16/parameter_ranges.yaml`.
- `sage26`'s real ranges with reasons, replacing the "second-package check".
- The campaign labels in `bench/mimic-bench/specs/` removed (`D4 item 3/7`, `D9`). Specs are hashed whole, so this is batched here, where the identities change anyway.

Done when:
- each statistic's floor is set from the pilot, with its source, in a new fit definition with a `validation` block;
- the spec and its check definition are committed;
- `models/sage16/parameter_ranges.yaml` carries WF7, and `sage26` has real ranges with reasons;
- the spec labels are removed;
- `make tests-bench` passes and the owner has signed off.

Also: remove the campaign labels from `models/sage16/parameter_ranges.yaml` (`D4 item 4`) with the WF7 edit, before step 5 records that file's SHA-256 in a new benchmark parameter set. `sage26`'s ranges wait for step 3a, since v1.1.0 changes its parameters (for example `RadioModeEfficiency` is now 0.0584, which is 0.08 h).

### Step 3a: `sage26` at SAGE26 v1.1.2

**Decided (owner, 2026-12-15): launched after `lab-ladder` closes, and its brief and dossier are written then, not before.** `lab-ladder` was signed off on 2026-12-16, so a session now does these, in order:
1. **Done (2026-12-16):** the ai-agent-coder entry *One ledger per campaign* in `docs/deferred-machinery.md`, left uncommitted on 2026-12-15 because `lab-ladder`'s preflight required the toolkit checkout at its pinned `24b0a74`, is committed (`8bad9f5`). The new brief pins the toolkit at `830540d` or later, which also carries the lessons of `lab-ladder`'s review.
2. **Done (2026-12-16):** SAGE26's tags were fetched and v1.1.2 (`5523e99d`) is still the newest; its `main` was five commits past the tag, none touching a model source file. The target is the tag.
3. **Done (2026-12-16):** the dossier `campaigns/sage26-v112`, with its launcher and owner guide beside it and the staged SAGE26 source at `/Volumes/Internal/results/sage26-v112-campaign/reference-src`, written from `campaigns/sage26-v101` (brief, launcher, owner guide, setup, sandbox), carrying the lessons under the pathway's *Where Things Stand* (*For the next campaign's brief*), the coupling with the ladder's run files below, and the exclusions `lab-ladder`'s brief has gained (the `calibration`, `sage26-v101` and `lab-ladder` campaigns, the second checkout `mimic2` and `/Volumes/Internal/results/archive`); its base is `main` at that time.
4. **Reviewed (2026-12-16), launch is the owner's.** The external panel read the dossier twice (round one: "fit after fixes" and "not fit"; round two: "fit to launch" and "fit after fixes", the remaining points applied). Before the brief was frozen its three reference controls were run for real on SAGE26 v1.1.2 built here: SAGE26's own regression check passed (660 datasets bit-identical), the history switches changed no value, and the snapshot count changed only `mergeIntoID`, by an exact rule. `campaign-preflight --owner` says `ready`. The owner reads `campaigns/sage26-v112-OWNER.md` (the decisions made in the brief, the steps before launch), runs `campaign-preflight --owner --commit` and launches. Differences from `sage26-v101`: the brief pins `main` at the commit that records this and the toolkit at `830540d`; the owner pushes the integration branch as a draft pull request three times so that CI sees the work before sign-off; the package's run files carry `RadioModeEfficiency: 0.0584` for every simulation; `RamPressureStrippingOn` is a new required key; the ladder's 56 run files are regenerated in the same commit as the package's.
5. When it lands: archive `SAGE26-V101-HANDBACK.md` as answered, write step 3's `sage26` ranges, and re-run `lab-ladder`'s `sage26` rungs (Result 2), the ladder revised first, per the review's section 7 ([`LAB-LADDER-CAMPAIGN-REVIEW.md`](LAB-LADDER-CAMPAIGN-REVIEW.md)):
   - fold the two structure switches into the classic rung, or table what they change (the `sage26-02-structure` rung changes no table);
   - give each new v1.1.2 switch a rung (`RamPressureStrippingOn`, for one);
   - decide whether to add a join control run with `sage16`'s two parameter values (see *Result 2* above);
   - probe the checks and the reduction for the cost estimate, as well as the runs, and size the reducers by the disk and not the processors (the first reduction ran 18 readers on one spinning disk and took 4.6 hours);
   - use a fresh work directory, or re-run all 54: the driver refuses complete runs made by another executable, and any commit to tracked source outside the experiment makes every build stale, so re-running only the `sage26` rungs in the existing work directory is not possible. The reducer writes the absent `sage16` rungs into `gaps.csv`, and the join tables need `sage16`'s last rung re-run beside the join rung.

SAGE26 answered the second hand-back in v1.1.0 (2026-12-11) and has released v1.1.1 and v1.1.2 since; its `CHANGELOG.md` lists the changes. v1.1.0 changes the model: satellite stripping becomes time-based (1 - exp(-dt / t_dyn) per substep, no longer dependent on the substep count), a new `RamPressureStrippingOn` (default 1), the factor 1/h in the CGM cooling time and the hot-halo cooling density, the 1/h in the Bondi-Hoyle rate with `RadioModeEfficiency` rescaled to keep the calibration, feedback-free-burst classification for centrals only, the merger and round-off conservation fixes, `dT` held in double, and diagnostics corrected. v1.1.1 reverts its feedback-free-burst ejection change; v1.1.2 adds output options only (bit-identical); the commits after it change provenance, plotting and data only.

What it changes here: Mimic's `sage26` is behind its upstream, so every `sage26` result (Result 2's `sage26` half, Result 3's `sage26` milestones, step 3's `sage26` ranges) should be made on v1.1.2. Time-based stripping removes one substep dependence from the model Result 3(b) studies. Several items of Mimic's alignment set and of the hand-back are answered upstream, so the import also shrinks them.

**A coupling the brief must settle.** The ladder's 56 committed run files under `experiments/lab-ladder/runfiles/` are generated from the shipped `sage16` and `sage26` run files, and `make tests-ladder`, which CI runs, compares them byte for byte. Any change to a shipped run file (the port will change `sage26`'s) fails CI until `python experiments/lab-ladder/generate.py` is run and its output committed. The brief puts `experiments/lab-ladder/runfiles/` (and `experiments/lab-ladder/ladder.yaml`, if a switch the ladder restores is renamed or removed) in its allowed paths, or excludes that regeneration explicitly and accepts a red `tests-ladder` until the ladder is revised.

How: a port campaign like `sage26-v101` (dossier `campaigns/sage26-v101`, with the lessons under the pathway's *Where Things Stand*), targeting the tag `v1.1.2`. It is expected to touch mainly `models/sage26/` (the brief settles any core change it needs). Launching it after `lab-ladder` also keeps the campaign toolkit's one shared ledger from being written by two campaigns at once, which is untested.

Done when:
- the brief is written, approved and launched;
- `sage26` follows SAGE26 v1.1.2, with the parity measured as for v1.0.1;
- it is merged to `main` with CI green on Linux (`make tests-ladder` included: the ladder's run files regenerated and committed, or the red suite accepted by the brief until the ladder is revised), and `SAGE26-V101-HANDBACK.md` is archived as answered.

### Step 4: The bench work (done 2026-12-11)

Five slices, run by a Project Manager on 2026-12-10 from a plan reviewed by an external panel over four rounds (archived, as is its post-run review, in `archive/dev-plans/`); the review's findings were implemented and panel-reviewed on 2026-12-11. The manual, `bench/mimic-bench/README.md`, describes each as built:
1. Validation coverage judged in `SubSteps` bins, opt-in through `validation.substeps_bins`.
2. The template's numerics settings listed among the held keys, with the manual's guidance for a time-step study: one fixed-scheme template per setting.
3. `compare --correspondence FILE`, with names trusted only within one model.
4. `trend`: posteriors along the `SubSteps` axis against a declared reference, guarded so that its entries differ only in `SubSteps`, and recording each entry's store executable and the template's numerics settings.
5. The skills and `AGENTS.md`.


The review added one rule to the first: a held-out set that leaves a `SubSteps` bin with no run (a `predict --confirm` set, whose runs share one `SubSteps`, say) is refused before a record is written, because a failed record blocks the emulator under that fit.

Left out on purpose:
- a general numerics key, because one template per setting already works;
- `SubSteps` in every per-file output, because the bench records it in every run key and region, and the change would touch the identity gates;
- a figure, because the paper draws its own.

Done: all five slices were accepted, the branch `bench/numerics` was merged to `main` after CI on Linux, the plan and its review are archived, and the pathway records the landing.

### Step 5: Phase G's exit test (a session)

Re-analyse the `sage16` demonstration on the calibration campaign's store under the new targets. The store is `/Volumes/Scratch/calibration-campaign/workspace/store/sage16-millennium-0-7/`, with runs at 10 to 50 substeps on Millennium files 0 to 7. This tests steps 1 to 4 together, and gives the Result 3 campaign its baseline: `sage16` calibrated at 10 substeps.

Depends on steps 1 to 4, all committed and merged, and the store mounted. The store's reductions predate the table correction (the `sage16` reducer-set identity changed in `ca397a21`), so its runs are re-reduced first, or re-run where a run's raw output was not kept.

Done when:
- the emulator is validated under the new fit, and its verdict is recorded (a pass, or a failure with what it implies);
- the region and posterior at 10 substeps converge, the benchmark is run, and the held-back check is made;
- `sage16`'s calibration at 10 substeps is a benchmark parameter set under `bench/calibrations/`, with its receipts;
- the bench vision's "not yet delivered" list is emptied of what phase G owed, and the pathway marks phase G done.

### Step 6: The Result 3 campaign

The pathway's steps 2 to 4 (the `sage16rate` fork, the time-step study and the `sage26rate` fork) run as one long campaign whose milestones each bank a result the paper can use on its own (the owner's view, 2026-12-10). Its brief is written from [`MIMIC-COUPLED-RATE-FORMULATION-PLAN.md`](MIMIC-COUPLED-RATE-FORMULATION-PLAN.md), *To Settle*, with `campaigns/calibration/brief.md` on the Mac Studio as the nearest model.

**Milestones:**
1. Cost pilots at N = 1, 10 and 200, and a reproducible re-measurement of the 66% non-convergence figure.
2. Result 3(b) for `sage16`, then for `sage26`.
3. A `sage16rate` trial: cooling and star formation as rate laws on mini-Millennium, with the purity probe, the cost and the memory of whole-group components. **The owner's go or no-go.**
4. The fork's build: convergence, order-independence, and the core changes it asks for, under the identity gates.
5. The fork's calibration, compared calibration against calibration, and with `sage16`'s published results with equal weight.
6. `sage26rate`, conditionally, or as a follow-on campaign.

**Rules:**
- Phase G's outputs are inputs frozen by digest; the campaign never sets its own target.
- Code the campaign writes is independently reviewed, merged and green in CI before a later milestone measures with it. The calibration campaign's post-campaign review found three blocking defects in a bench it had built and used.
- Results 1 and 2 stay out of it.
- A refused fork is a result.
- **Literature access is allowed**, unlike the four lab campaigns, whose briefs staged pinned literature threads under `inputs/` instead. The Campaign Manager uses ai-agent-science's `literature`, `frame` and `readers` skills, which are written to be called by a campaign with no paper: to re-derive the fork's rate laws, say, or to check an observation it adds.
  - The brief says so.
  - The sandbox policy allows ADS/SciX and its API token.
  - The hold-out list still keeps out what the campaign must not read.
  - The targets phase G froze stay out of its reach: it may read the literature around them, but never revise them.
- **The campaign has its own ledger.** Today the campaign toolkit keeps one ledger for every campaign, and a child can read other campaigns' records in it (ai-agent-coder `docs/deferred-machinery.md`, *One ledger per campaign*). A campaign with frozen targets needs that closed, so the ai-agent-coder machinery is built and reviewed before this brief is frozen (owner, 2026-12-15).

Done when:
- the brief is approved, frozen by digest, `campaign-preflight --owner` says `ready`, and the campaign is launched;
- each milestone has banked its result;
- the campaign is signed off, with its findings in its dossier.

The release follows (pathway step 5): Result 1 run on the release, Results 2 and 3 re-run by their scripts, and the paper re-pinned.
