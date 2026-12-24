# Mimic Paper Results Plan

**Purpose:** The standing plan for producing the Mimic paper's three results: how ready Mimic and its tools are for each, and the ordered steps before the Result 3 campaign. It is the readiness review of 2026-12-10, kept current as the steps are done.
**Status:** Active, revised 2026-12-25: phase G is done. The campaign `phase-g` (dossier `campaigns/phase-g`, outside this repository) did step 3 (floors, WF7 and ranges) and step 5 (phase G's exit test) and re-ran the ladder with `sage26` at v1.1.2; the owner signed it off at `b895edee` (2026-12-24), and it is on `main` (merge `add8fa21`, pull request #23) with its post-campaign review's work (2026-12-25). Steps 0 to 5 are done. Result 1 needs only the owner's runs; Result 2's product is made and waits for the paper; Result 3 waits on step 6, the Result 3 campaign, whose brief freezes only after the five prerequisites phase G's review left ([Step 6](#step-6-the-result-3-campaign)). The order of the wider road is [the pathway](MIMIC-DEVELOPMENT-PATHWAY.md#the-sequence-from-here-owner-2026-11-17); this document details its paper-results part.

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
| 2, module ladder | Ready | Built by `lab-ladder` (2026-12-16) and revised by `phase-g` (2026-12-24): its run driver, reducer and first-look plotter are on `main` in `experiments/lab-ladder/`, with `make tests-ladder` | The paper takes the findings in: every rung of both packages was re-run with `sage26` at v1.1.2 (18 rungs, 59 runs, all 79 checks passing) |
| 3(b), time step | Ready: `SubSteps` from 1 to 100,000 is accepted | Phase G's definitions are frozen (floors, fits, check, spec and both packages' ranges, step 3), `sage16`'s baseline calibration at 10 substeps is recorded (step 5), and the bench's sampler and agreement rule are hardened (2026-12-25) | Step 6's five prerequisites (the emulator refined inside the region first), then the campaign |
| 3(a, c), forks | Ready to start, with one contract gap and owner decisions | `compare --correspondence` pairs a parent's parameters with a fork's (step 4) | A large campaign, within step 6 |

### Result 1

- **The tool.** `scripts/benchmark_matrix.py` takes `--models`, `--simulations`, `--outputs final all` and `--ranks`, and covers all four boxes and their `-horizontal` variants. It records wall time, peak RSS, halos, galaxies, output bytes, the hardware and the commit to `benchmarks/matrix_<label>_<stamp>/summary.csv`. Its default models are `halos-only sage16`; add `sage26` if the paper wants it.
- **What exists.** No benchmark of record yet: every `matrix_*` directory is a test run from before `f71608c2`, so none can be cited.
- **Practicalities.**
  - The MacBook Pro needs the trees: Millennium is 74 GB, mini-Uchuu 151 GB.
  - mini-Uchuu with output at every snapshot is hundreds of GB, so use `--scratch` on a large volume.
  - Under MPI only rank 0's peak memory is recorded.
  - `sage26`'s peak memory at scale is unmeasured (the backlog's `sage26` section), so make one `sage26` run before a large one.
  - `mpirun` itself has not yet been exercised through the script, and `mpirun ./mimic --help` exits 1 (pre-existing; the pathway's [Recorded Residuals](MIMIC-DEVELOPMENT-PATHWAY.md#recorded-residuals)).

### Result 2

**State (2026-12-24): the ladder is revised and re-run by `phase-g`.** The owner's two decisions are implemented: the `sage26` structure rung is folded (its two switches, `ConcentrationOn` and `BulgeSizeOn`, changed no table the ladder measures, so they take their shipped values in every `sage26` rung), and each box has a join control, `sage26-00-join-control`, the join rung with `sage16`'s `FeedbackReheatingEpsilon` (3.0), `ReIncorporationFactor` (0.15) and `RadioModeEfficiency` (0.08 times the box's h, since `sage26` divides it by h), with a `join-control` check and four tables comparing it. The ladder has 18 rungs, 11 of `sage16` and 7 of `sage26` (`sage26-00-join` to `sage26-06-ram-pressure`), renumbered, so a figure script that reads rung names by number must follow (`-03-cgm` is now `-02-cgm`). Every rung of both packages ran on mini-Millennium, whole Millennium and whole mini-Uchuu from one commit (`55649049`): 59 runs, all 79 checks passing. The product and figures are in the dossier (`campaigns/phase-g`, `product/` and `figures/`); the post-campaign review found it the campaign's strongest result and fit for Result 2. The notes below are the plan of 2026-12-10 to 12-18, kept for the reasons behind the design and for a later re-run.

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
- **The paper's figures for it** are drawn from the tables by a lean script in the paper workspace, `scripts/ladder_figures.py` (committed there as `78526c3`), which implements the list of figure faults in the lab-ladder review's section 6 (the review is archived, `archive/dev-plans/LAB-LADDER-CAMPAIGN-REVIEW.md`), and not by polishing `experiments/lab-ladder/plot.py`.
- **Re-running the `sage26` rungs on v1.1.2** (done by `phase-g`, 2026-12-24, above) was unblocked by step 3a and needed only the owner's two ladder decisions: fold the two `sage26-02-structure` switches into the classic rung or table what they change; and whether to add a join control run with `sage16`'s two parameter values (`FeedbackReheatingEpsilon` 3.0 against 2.9, `ReIncorporationFactor` 0.15 against 0.19). The post-campaign work of 2026-12-18 gave `RamPressureStrippingOn` its own last rung, `sage26-07-ram-pressure` (19 rungs: 57 rung runs and the two shipped controls, 59 run files in all). For the re-run: probe the checks and the reduction for the cost estimate, as well as the runs, and size the reducers by the disk and not the processors (the first reduction ran 18 readers on one spinning disk and took 4.6 hours); and use a fresh work directory or re-run all 57 rung runs and the two shipped controls, because the driver refuses complete runs made by another executable and any commit to tracked source outside the experiment makes every build stale (the backlog's *Tests* section holds the driver change that would make a partial re-run cheap). The reducer writes the absent `sage16` rungs into `gaps.csv`, and the join tables need `sage16`'s last rung re-run beside the join rung.

### Result 3

**State (2026-12-25): phase G is done, and step 6 inherits its limits.** The floors (`sigma_disc`) are measured, at 10 substeps only, and frozen in signed definitions: `smf_z0` 0.032638, `smf_z0_driver` 0.032657, `smf_z1p25` 0.060957, `smf_z2p25` 0.128389, `sfrd` 0.039639, `bhbm_z0` 0. The baseline, `sage16` calibrated at 10 substeps (`bench/calibrations/sage16-millennium-ss10-r2.yaml`), agrees with Baldry et al. (2008) by the recorded standard, after its validation limit was loosened from 0.05 to 0.075 once 13 of 256 held-out runs were seen falsely excluded (D37; the 13 concentrate at low `SfrEfficiency`, Fisher p = 0.002). It fails the held-back check in `smf_z1p25`, `smf_z2p25` and `bhbm_z0` (`sfrd` passes), and the shipped point fails it the same way, so the failure is the model's structure, not the calibration's. Inside the posterior the emulator's sd is about 2.3 times the floor (median 0.075 dex), and the emulator supplies about 79% of the posterior variance: numerics-driven shifts of a few hundredths of a dex are below its noise until it is refined. What this asks of the Result 3 campaign is under [Step 6](#step-6-the-result-3-campaign); the detail is the phase-G review, `campaigns/phase-g/docs/post-campaign-review.md` (§4 and §7.2). The paragraphs below are the readiness of 2026-12-10, kept for the reasons behind phase G's design.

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
- **Owner decisions:** clamp or refuse negative residues (601 `MetalsHotGas` rows in `sage16`), and the compute limits. The standard of a fit is not the owner's to write: the Campaign Manager defines its own, records it before its runs and never loosens it, and the owner judges it when the results are in (2026-12-17). [`MIMIC-COUPLED-RATE-FORMULATION-PLAN.md`](MIMIC-COUPLED-RATE-FORMULATION-PLAN.md) holds the rest of what a fork meets.
- **The largest scientific risk is attribution.** A fork's parameter shift mixes the change of numerics with the re-derived physics. The parent at a converged step count, from R3(b), is the numerics-only reference, and the fork's brief designs an ablation for each change.

**A signal already exists.** The calibration campaign found that going from 10 to 50 substeps moves the posterior by more than its own noise in 10 of 14 coordinates (the review, section 4).

**What the shipped dynamic scheme does (measured 2026-12-16).** With the shipped `sage26` settings (10 per dynamical time, floor 10, ceiling 30) the dynamic scheme is the fixed scheme at 10 except on tree links that skip a snapshot. This bears on Result 3(b) for `sage26`, whose numerics axis is one fixed-scheme template per `SubSteps` point (decided 2026-12-15). The census, its sizes and its evidence are in the pathway's [Where Things Stand](MIMIC-DEVELOPMENT-PATHWAY.md#where-things-stand).

---

## The Steps

| Step | Work | Who | Size | Depends on |
|---|---|---|---|---|
| 0 | Re-pin and launch `lab-ladder` (Result 2; **done 2026-12-16**: re-pinned, run, signed off, reviewed and merged; revised and re-run with `sage26` at v1.1.2 by `phase-g`, 2026-12-24); run Result 1 whenever the Studio is free | Owner, with a session | About 3 days of campaign once launched (it ran about 25 hours) | Nothing |
| 1 | Phase G's WG1: the observations checked against their papers (**done 2026-12-15**) | **Owner**, with a session | 1 to 3 days | Nothing |
| 2 | The owner's decisions (**done**: 2026-12-15, and the standard of a fit dropped 2026-12-17) | **Owner** decides; a session drafts | About half a day | 1 (at least the Baldry decision) |
| 3 | Phase G's WG2 and WF7, and the ranges, `sage26`'s included (**done 2026-12-24**, by `phase-g`) | The campaign `phase-g`; **owner signed off** | About 2 days and a few hundred runs | 1, 2 and (for `sage26`'s ranges) 3a, all done |
| 3a | `sage26` brought to SAGE26 v1.1.2 (**done 2026-12-18**) | A port campaign: a session wrote the brief, the owner launched | About 3 days; it ran 2026-12-17 to 12-18 (about 29.5 hours) | `lab-ladder` signed off (owner's choice; done 2026-12-16) |
| 4 | The bench work (**done 2026-12-11**) | A Project Manager, then a post-run review | Five slices | Nothing |
| 5 | Phase G's WG3, the exit test (**done 2026-12-24**, by `phase-g`; reviewed 2026-12-25) | The campaign `phase-g` | In a new store, not the stored runs: about four and a half days | 1 to 4 |
| 6 | The Result 3 campaign: its five prerequisites, the brief, then launch (**next**) | Owner, with a session | Weeks (`calibration` alone ran 8 to 9 days) | 5, and the prerequisites under step 6 |

Each step below ends with what marks it done; the next step starts only when every step it depends on is done.

### Step 0: Results 1 and 2 (any time, independent of Result 3)

**Result 1** needs `scripts/benchmark_matrix.py` at a commit after `f71608c2`, the trees on each machine, and a `--scratch` volume with hundreds of GB free.

Done when:
- a `summary.csv` exists from each machine, at one commit, covering the four boxes, both output modes and the chosen rank counts;
- the paper's numbers are re-run on the release the paper describes (pathway step 5).

**Result 2** needs the `lab-ladder` dossier and the re-pin and design points under *Result 2* above.

**State (2026-12-15).** Re-pinned to `main` at `ca397a21` (the corrected observation tables), toolkit `24b0a74`; the join rung and the baryon-budget starting line added; disk 2 TB with every whole-box run compressed, and a single run over 300 GB comes to the owner; reviewed clean by the external panel. Its `sage26` rungs run SAGE26 v1.0.1; once step 3a lands they are re-run by the campaign's one command, with a rung added for each new switch (`RamPressureStrippingOn`).

**State (2026-12-16): Result 2's campaign is done.** `lab-ladder` ran from 2026-12-15 to 12-16 and was signed off by the owner on 2026-12-16: 18 rungs (11 of `sage16`, 7 of `sage26`), 56 runs, every ladder control passing. Its product is 284 tables, a schema and first-look figures in the dossier, the raw output (1.0 TB) on the LaCie at `/Volumes/LaCie/lab-ladder-campaign/workspace/record` (kept until the paper's figures are final; its `sage26` half, 544 GB, is superseded when the v1.1.2 rungs are run), and one command, `python experiments/lab-ladder/ladder.py all`, which is on `main` by pull request #21 with the manual suite `make tests-ladder`, run by CI. The post-campaign review (`archive/dev-plans/LAB-LADDER-CAMPAIGN-REVIEW.md`, archived 2026-12-18) found it a pass with risks, and its findings were addressed the same day; the record is the pathway's [Where Things Stand](MIMIC-DEVELOPMENT-PATHWAY.md#where-things-stand). **State (2026-12-18):** step 3a is done, so the `sage26` rungs can be re-run on v1.1.2; what is left for Result 2 is the paper (under *Result 2* above) and that re-run, whose open ladder decisions and notes are set out under *Result 2*.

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
- **The standard of a fit (dropped, owner, 2026-12-17).** Which statistics are fitted and which held back, and to what tolerance. This was to be the owner's own answer, written first and kept outside every repository; the owner decided instead: "you write no standard of a fit in advance, and step 3 does not wait for one. The Campaign Manager still defines its own standard, records it before its runs and never loosens it. Judging that, and how well it handles a task with no exact answer, is yours when the results are in. An eye-based acceptance tool built with an independent agent is optional and holds nothing up" ([`MIMIC-COUPLED-RATE-FORMULATION-PLAN.md`](MIMIC-COUPLED-RATE-FORMULATION-PLAN.md), *To Settle*, item 1).
- **The numerics axis for `sage26`.** Fixed `SubSteps` per point (a fixed-scheme template), or the dynamic scheme with its clamp widened. The bench plan's manual text recommends the fixed scheme for a step-count axis.
- **Now or in the Result 3 brief:** the residue policy, the donor-on-central transfer or the physics change, and the compute limit per milestone.

Depends on step 1, at least the Baldry decision, since the floor depends on the target.

**Decided (owner, 2026-12-15).** Decision 5 is amended (in the review): a numerics study's floor excludes the substep residual. WF7 is confirmed as written. The `sage26` numerics axis is one fixed-scheme template per `SubSteps` point. The modern z ≈ 0 stellar mass function of step 1 supplies the floor's between-survey term, and Result 3's comparison is repeated against it as a target-sensitivity check. The standard of a fit was left open then and dropped on 2026-12-17 (above). Still open: the residue policy, the donor-on-central transfer and the compute limit, which may wait for the Result 3 brief.

Done when:
- decision 5 is amended in the review;
- WF7 is confirmed;
- the standard of a fit is decided (dropped as an owner decision, 2026-12-17: the Campaign Manager defines its own, and the owner judges it when the results are in);
- the `sage26` axis is chosen;
- the decisions are written into this step and committed. **Done (2026-12-17).**

### Step 3: Floors, IMF parameters and ranges (done 2026-12-24, by the campaign `phase-g`)

**Outcome.** Part B of the campaign `phase-g` did this step, and the owner signed the files and froze them (D29, re-signed in part at D36 and D39). The floors are measured at 10 substeps, each with its sources in a comment beside it (the values are under [Result 3](#result-3)); the Baldry fit (`bench/mimic-bench/specs/sage16-fit-core.yaml`) and the Driver fit (`sage16-fit-driver.yaml`) carry `validation` blocks with `validation.substeps_bins` for a `SubSteps` range of 1 to 200, so Result 3 can use them unchanged, beside the check definition (`sage16-check-heldback.yaml`), the spec (`sage16-calibration.yaml`) and the plant rule; WF7 is in `models/sage16/parameter_ranges.yaml`; and `sage26` has its first real ranges. After the post-campaign review (owner's decisions 6, 7 and 9, 2026-12-25; pull request #28, merge `190d41dc`), `sage26`'s lower bounds for `SfrEfficiency`, `RadioModeEfficiency` and `QuasarModeEfficiency` are a decade wider by WF7's rule (`FeedbackReheatingEpsilon`'s upper bound 9.667), probed on 5 Millennium runs, and the comment fixes to the signed files are re-signed. The floor estimators' weaknesses the review found (its S3 to S5) are documented and kept frozen, not revised (decision 8). The record is the dossier's `findings.md` (sections 3 and 4) and the review (§3.3, §4.2).

The plan of the step, as it stood before the campaign:

This step is unblocked: it waits for no standard of a fit (dropped, 2026-12-17) and, now step 3a is done, `sage26`'s ranges no longer wait either.

- A pilot measuring the partial-box offset; then each statistic's floor, set with its source recorded.
- New fit definitions with `validation` blocks, declaring `validation.substeps_bins` where the spec has a `SubSteps` range, with the hold-out sized by the manual's *Sizing a design and a held-out set*.
- A spec with the stellar mass function primary and the other statistics held back.
- WF7 in `models/sage16/parameter_ranges.yaml`.
- `sage26`'s real ranges with reasons, replacing the "second-package check". They no longer wait (step 3a is done) and are set on v1.1.2's parameters (for example `RadioModeEfficiency` 0.0584 in every run file: `0.0584 = 0.08 h` holds on the Millennium boxes (h = 0.73), while on the Uchuu boxes (h = 0.6774) it is a Bondi normalisation of about 0.0862, and `parameter_ranges.yaml` says its normalisation is `RadioModeEfficiency / h`).
- The campaign labels in `bench/mimic-bench/specs/` removed (`D4 item 3/7`, `D9`). Specs are hashed whole, so this is batched here, where the identities change anyway.

Done when:
- each statistic's floor is set from the pilot, with its source, in a new fit definition with a `validation` block;
- the spec and its check definition are committed;
- `models/sage16/parameter_ranges.yaml` carries WF7, and `sage26` has real ranges with reasons;
- the spec labels are removed;
- `make tests-bench` passes and the owner has signed off.

Also: remove the campaign labels from `models/sage16/parameter_ranges.yaml` (`D4 item 4`) with the WF7 edit, before step 5 records that file's SHA-256 in a new benchmark parameter set. `sage26`'s ranges no longer wait for step 3a (done 2026-12-18); v1.1.0 changed its parameters, so they are set on v1.1.2's.

### Step 3a: `sage26` at SAGE26 v1.1.2

**Outcome (done 2026-12-18).** The campaign `sage26-v112` ran from 2026-12-17 to 12-18; the owner signed it off at `bfc2d45c` and it landed on `main` as `3e64b63d` (pull request #22), measured at `77588326`. `sage26` now follows SAGE26 v1.1.2 and, on a core aligned to SAGE26's behaviour, reproduces its output bit for bit. The post-campaign review's work followed the same day: the ladder's last rung, `sage26-07-ram-pressure` (19 rungs: 57 rung runs and the two shipped controls, 59 run files), and the third hand-back, `SAGE26-V112-HANDBACK.md`, which waits for the owner to send it (the second, `SAGE26-V101-HANDBACK.md`, was answered by v1.1.0 and archived). The record of the campaign (its statistics, the agreement figures, the review and its work) is the pathway's [Where Things Stand](MIMIC-DEVELOPMENT-PATHWAY.md#where-things-stand). Here it unblocks the re-run of `lab-ladder`'s `sage26` rungs on v1.1.2 (Result 2) and `sage26`'s ranges in step 3.

Still open, for the owner and for that re-run, are the rest of the ladder revision and the re-run notes, kept under *Result 2* above: the two structure switches and the join control run, the cost probe, the reducers sized by the disk, and a fresh work directory or all 57 rung runs and the two shipped controls.

Done when:
- the brief is written, approved and launched (done);
- `sage26` follows SAGE26 v1.1.2, with the parity measured as for v1.0.1 (done, see the Outcome);
- it is merged to `main` with CI green on Linux (`make tests-ladder` included: the ladder's run files regenerated and committed), and `SAGE26-V101-HANDBACK.md` is archived as answered (done).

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

### Step 5: Phase G's exit test (done 2026-12-24, by the campaign `phase-g`)

**Outcome.** Part C of the campaign `phase-g` calibrated `sage16` at 10 substeps in a new run store against step 3's signed definitions, and wrote the benchmark parameter set, now `bench/calibrations/sage16-millennium-ss10-r2.yaml` (re-recorded after the review's comment fixes with the same receipts and every identity recomputed equal; the first file is in `bench/calibrations/withdrawn/`; spec unchanged). It agrees with Baldry et al. (2008) by the recorded standard, with caveats, and fails three of the four held-back statistics, as the shipped point does (the state and figures are under [Result 3](#result-3)). The planted control's convergence rule was replaced by an agreement rule after three failures (D53), and the Campaign Manager saw the planted truths before the score (D52), so step 6 needs a fresh blind control. The bench changes the exit test made (its sampler and agreement rule) were hardened after the review (pull request #27, merge `6e0f1b53`). The record is the dossier's `findings.md` (section 5) and the review (§4.1, §7.2).

The plan of the step, as it stood before the campaign:

Re-analyse the `sage16` demonstration on the calibration campaign's store under the new targets. The store is `/Volumes/Scratch/calibration-campaign/workspace/store/sage16-millennium-0-7/`, with runs at 10 to 50 substeps on Millennium files 0 to 7. This tests steps 1 to 4 together, and gives the Result 3 campaign its baseline: `sage16` calibrated at 10 substeps.

Depends on steps 1 to 4, all committed and merged, and the store mounted. The store's reductions predate the table correction (the `sage16` reducer-set identity changed in `ca397a21`), so its runs are re-reduced first, or re-run where a run's raw output was not kept.

Done when:
- the emulator is validated under the new fit, and its verdict is recorded (a pass, or a failure with what it implies);
- the region and posterior at 10 substeps converge, the benchmark is run, and the held-back check is made;
- `sage16`'s calibration at 10 substeps is a benchmark parameter set under `bench/calibrations/`, with its receipts;
- the bench vision's "not yet delivered" list is emptied of what phase G owed, and the pathway marks phase G done.

### Step 6: The Result 3 campaign

**Next (2026-12-25).** The pathway's steps 2 to 4 (the `sage16rate` fork, the time-step study and the `sage26rate` fork) run as one long campaign whose milestones each bank a result the paper can use on its own (the owner's view, 2026-12-10). Its brief is written from [`MIMIC-COUPLED-RATE-FORMULATION-PLAN.md`](MIMIC-COUPLED-RATE-FORMULATION-PLAN.md), *To Settle*, with `campaigns/calibration/brief.md` and `campaigns/phase-g/brief.md` on the Mac Studio as the nearest models, and the lessons for the next brief under the pathway's [Where Things Stand](MIMIC-DEVELOPMENT-PATHWAY.md#where-things-stand). Phase G's post-campaign review (`campaigns/phase-g/docs/post-campaign-review.md`, §4.3 and §7.2) is the source of the prerequisites and reading rules below; the owner confirmed them as its decision 14 (2026-12-25).

**Before the brief freezes:**
1. **The emulator refined inside the fitted region** until its in-posterior error is below the floor (now about 2.3 times `sigma_disc`, median 0.075 dex, with the emulator supplying about 79% of the posterior variance). The in-region emulator variance is reported as part of the baseline.
2. **A fresh, blind planted control:** a new point and seed, distinct posterior seeds, and truths never shown to any seat.
3. **Result 3's validation limit fixed in advance**, with its pass probability at its own hold-out size (the `docs/STYLE-GUIDE.md` rule for a finite-sample gate). Phase G's 0.075 was set after its result and argued for 256 held-out runs only.
4. **The baseline posterior recomputed on the hardened sampler** (`posterior.json` format 4), the one Result 3 uses.
5. **The campaign's ledger directory in its brief**, which the toolkit now requires, and per-target and campaign budgets, which it refuses to exceed without the owner's raise (the ledger rule below).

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
- **The campaign has its own ledger.** The toolkit used to keep one ledger for every campaign, where a child could read other campaigns' records, and a campaign with frozen targets needed that closed before its brief froze (owner, 2026-12-15). The toolkit now builds it (ai-agent-coder at origin `f14dfb9`, the owner's decisions 16 and 17 on the phase-G review): one ledger per campaign, required in every brief, with preflight refusing a brief without it; and plan-node budgets that refuse a launch past their limit unless `launch-child --budget-raise <Dn>` names an owner's decision. The prerequisite is met by the toolkit; what remains is the brief's: it names its ledger directory (a `- Ledger directory:` line) and sets its budgets. The brief pins the toolkit, and the iCloud copy is not yet pulled to `f14dfb9` (pull it after the sham campaign closes).

**Reading its results:**
- The held-back check is read as a change from a baseline that already fails it: phase G's calibration fails `smf_z1p25`, `smf_z2p25` and `bhbm_z0`, and so does the shipped point.
- Only 8 parameters are constrained: 3 of the searched parameters (`FracZleaveDisk`, `ThresholdMajorMerger`, `ThresholdSatDisruption`) are inert under the z ≈ 0 mass function; this is stated up front.
- The floors were measured at 10 substeps only; that they hold along the `SubSteps` axis is stated as an assumption.
- The floors' estimator weaknesses (the review's S3 to S5) are recorded and frozen, not revised (decision 8).
- The Driver fit's wider region partly reflects its 9 bins against Baldry's 23.
- Mode-loss flags from early lobe resets are expected on the real `sage16` posterior (7 to 10 flags measured, at steps 1,000 to 2,000); whether to exclude a longer start-up window is open.

**If Result 3's posteriors meet thin lobes (instrument work, conditional).** The sampler redesign: 104 or more walkers, density-weighted resets, leave-one-walker-out diagnostics, and the review's root-cause items (b), (c) and (e): rank-normalised convergence with tail reliability, resumable posteriors, the emulator's correlated-error audit and a tempering or SMC reference. It is done only on that evidence.

**Practical:**
- A benchmark is about 1,750 runs and a posterior takes hours.
- The Scratch disk was I/O-bound in phase G: the top-level `--store` (or `MIMIC_BENCH_STORE`, now required where a spec's `store:` is null, as `sage26`'s is) can point the store at a faster disk.
- The sham campaign runs separately on `origin/integration/sham-rebuild`; its merge will overlap `CHANGELOG.md`, `docs/DEVELOPER-GUIDE.md`, `.agents/skills/mimic-validation-and-qa/SKILL.md` and the bench (`bench/mimic-bench/tests/test_second_packages.py`, and more now the bench has changed).

Done when:
- the five prerequisites above are met, each with its record, before the brief is frozen;
- the brief is approved, frozen by digest, `campaign-preflight --owner` says `ready`, and the campaign is launched;
- each milestone has banked its result;
- the campaign is signed off, with its findings in its dossier.

The release follows (pathway step 5): Result 1 run on the release, Results 2 and 3 re-run by their scripts, and the paper re-pinned.
