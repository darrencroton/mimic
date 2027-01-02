---
name: mimic-calibration
description: Planning and judging a calibration of a Mimic model against observations with the bench (bench/mimic-bench/, mimic-bench.py). Load when a task asks which parameters or prescriptions drive a statistic, which parameter values agree with observations, what a fit implies for an unfitted population, whether fixing one statistic breaks others, whether a new module or a model variant can match a target, or how many runs a calibration costs; or, when planning or interpreting a calibration with the bench, mentions a calibration spec, a fit or check definition, sigma_disc, an emulator and its validation, a region or posterior, a wave, a benchmark parameter set, a planted-truth control, rescore, compare, trend, a correspondence file, `validation.substeps_bins`, predict, a study of the time step or other numerics setting, or a rare population as a calibration target. Not for changing the bench's code, timing Mimic, or comparing a run with SAGE.
---

# Mimic Calibration

How to turn a science question into a calibration with the bench, what it will cost, and how to judge what it returns. The manual, [`bench/mimic-bench/README.md`](../../../bench/mimic-bench/README.md), owns every command, option, file format and number; this skill points at its sections and adds how to decide. What the bench is for, and its boundary: [`bench/mimic-bench/VISION.md`](../../../bench/mimic-bench/VISION.md).

## When to use / when NOT to use

Do NOT use for:
- Building the model, module or variant a calibration tests — see the `mimic-modules` skill.
- Running `./mimic` by hand or reading one run's output — see the `mimic-run-and-operate` skill.
- Changing the bench's own code — see the Developer Guide's [The Bench](../../../docs/DEVELOPER-GUIDE.md#the-bench).
- The evidence bar for a claim in general — see the `mimic-scientific-method` skill.

## First actions

1. Read the manual's [What it answers](../../../bench/mimic-bench/README.md#what-it-answers) and [A calibration, start to finish](../../../bench/mimic-bench/README.md#a-calibration-start-to-finish).
2. Write the question as one of the five answers, its negative answer worded by what will be searched (*Reporting*), and the thresholds that will decide it, before anything runs.
3. Check *Limits* below against your model and simulation.
4. Plan the pilot (*Sizing*): it settles the box and gives the time per run.

## What the bench answers, and what is yours

A claim about the model needs a real run behind it; the manual says which answers rest on real runs and which on the emulator. Sensitivity's total index includes interactions, over the whole searched box, at one SubSteps value: a parameter that moves a statistic only where the anchors exclude still ranks high, so read it beside the region's ranges.

The bench judges no physics; the campaign owns the model or variants, any table not yet under `observations/`, any statistic the built-in kinds and `select` cannot express, the list of structures to try, the discrepancies and thresholds (fixed before the result they decide), and the verdict's wording.

## Turning a question into a calibration

**Declare every statistic before paying for the design** ([The calibration spec](../../../bench/mimic-bench/README.md#the-calibration-spec) says why), including those you only want predicted (no target) and the independent checks (`held_back: true`).

**The cut forgives one column.** A point is non-implausible, and a real run `consistent`, when its *second*-largest implausibility is under the cut. A one-column target can be the forgiven miss: fit B's region can equal fit A's and its best run read consistent while the target is missed. Give a target that matters at least two usable columns (two bins or two snapshots) where the observation allows, and in any case judge the target's own residual on the real run (the columns of the benchmark's `score_breakdown`) against a threshold written beforehand.

**Fits express the question.** Anchors in fit A; anchors plus the target in fit B. `rescore` asks the benchmark's question of B over the stored runs, a free first look; `compare` sets the regions side by side (the same `--n` and `--seed` pair their volumes); a target known only as a bound is a limit (`sense`).

**One emulator, two fits.** Each column's variance scale is calibrated on one set, by default the last training set. If that is a wave inside B's region, the emulator can be over-confident outside it, where A's larger region and the whole-box sensitivity are read. Calibrate on the whole-box design (`--calibrate-set`) or fit one emulator per fit, and validate each fit on a hold-out covering its own region (for A, the original validation set).

**A study of the model's numerics** (the time step, say) is a calibration along one axis. Read the manual's [Studying the time step](../../../bench/mimic-bench/README.md#the-calibration-spec) beside this.
- **Range or fixed specs.** A `SubSteps` range spec gives one emulator over the axis and is cheaper; the emulator then interpolates across the axis. Fixed specs, one per value (`substeps: {fixed: N}`, each with its own store), emulate nothing across the axis and cost a design per value; they suit a few values, or a check of the range spec at one of them.
- **The `sage16` range spec.** `specs/sage16-substeps-calibration.yaml` varies `SubSteps` over 1 to 200 and takes the shipped `sage16` fits and check; its plant rule is `specs/sage16-substeps-plant-rule.yaml` (a point at 1 substep and one at 200), since the held spec's `sage16-plant-rule.yaml` is refused against a range; how it is used is in the manual's [The calibration spec](../../../bench/mimic-bench/README.md#the-calibration-spec). A wave takes its parameter region at one step count, so propose waves from regions at several.
- **The `sage26` range spec.** `specs/sage26-millennium-calibration.yaml` is `sage26`'s on the same axis, data and set sizes, with a fixed-scheme template under `specs/templates/`; its fits, check and plant rule are the `specs/sage26-millennium-*` files, with `sage26`'s own floors, while `sage26-calibration.yaml` and `sage26-fit-core.yaml` are a check of the bench. How it differs from the package's shipped run is in the manual's [The calibration spec](../../../bench/mimic-bench/README.md#the-calibration-spec).
- **A fixed-scheme template.** A step-count axis needs a template that states `TimestepScheme: fixed`, one per numerics setting. Under the dynamic scheme `SubSteps` moves the count only inside the `MinDynamicSubsteps` to `MaxDynamicSubsteps` clamp, and no spec key sets the numerics, so the template is the only place to hold them.
- **Judge both ends.** On a range spec, declare `validation.substeps_bins` so each bin of the axis is judged, not only the whole set; size the hold-out to it (the manual's hold-out notes): a set with too few runs in a bin fails, and its failed record blocks the emulator, while a set that leaves a bin empty (one at a single step count, a `predict --confirm` set, say) is refused ([The validation verdict](../../../bench/mimic-bench/README.md#the-validation-verdict)). A bin's verdict covers its pooled runs, so run `predict --confirm K` at the step count a claim is made at, on a region conditioned there.
- **The result.** `trend` sets the regions' posteriors side by side along `SubSteps` against a reference step count you declare beforehand, with each shift beside its noise reference and no verdict (check `same_executable` and the numerics line before reading a shift); the discrepancy floor is not drawn from this variation (*Setting the discrepancy*).

**A model and a revision of itself** (a fork whose laws are re-derived) are two models, so `compare` pairs no parameter by name. Give it a correspondence file (`--correspondence`) with a reason per pair; a parameter not declared is listed, not compared. A parameter that keeps its name may not keep its meaning when the law around it changes, so declare a pair only where the quantity is the same, and write each reason for a reader who did not make the fork, since it is recorded in `compare.json` and shown in `compare.md`: it must say why the two parameters are the same quantity.

**One calibration per structure.** A switch, module set or pipeline is fixed for a spec; each variant is its own spec, design and calibration, compared within the limits under [compare](../../../bench/mimic-bench/README.md#compare). A new module is not a new structure when its strength is a searched parameter whose range includes "off": one calibration covers with and without.

- **Attribute and repair**: a high total index on the target and low ones on the anchors only shortlists; the report's sensitivity summary groups parameters by the modules that declare them. Isolation is its own test, which the all-parameter benchmark does not give: a second spec holding every other parameter with `{name, searched: false}`, in its own store, whose region under fit B is the answer, verified by its benchmark. The hold is at the template's values, so first check that fit A's region contains them (its `shipped point` line). For damage elsewhere, compare A's and B's regions and `check` B's best run on the held-back statistics, against a "weak effect" written down beforehand.
- **A new module, and what follows**: X without a target, the low-redshift fit as anchors, `predict` over the anchors' posterior, `--confirm` for real runs.
- **Several designs, which works**: one calibration per design against the same anchors; word a negative as *Reporting* says.

## Decision points

A negative answer is a result. Only rows marked **Stop** mean the instrument cannot yet answer. Reading each output: [Reading the outputs, and what things cost](../../../bench/mimic-bench/README.md#reading-the-outputs-and-what-things-cost).

| Outcome | Meaning | Next |
|---|---|---|
| Planning a planted control | Per point, one run plus the benchmark's bound; `plant run` uses each command's defaults (except `--floor-empty` and `--min-finite-fraction`, which train the planted emulator as `emulate` does), the model's own values as targets and `sigma_disc` 0, so it certifies the chain at those settings | Run one per new model, structure or set of fitted statistics, before real data; under a changed fit it shows whether the parameters that fit must pin (`identifiable`) are recovered. Lower `points.count` to spend less; run the stages by hand to certify other settings (a smaller benchmark budget). A point whose posterior is short only of chain length is scored by hand with `plant score --independent-region`, a region of the same planted calibration at another region seed and posterior seed (a `plant run` with another `--region-seed`, whose posterior seed is its region seed): its convergence clause is then `posterior-agree`'s rule on the two posteriors. |
| Plant control FAIL | The chain misses a truth it was given | **Stop**; read the failed clauses |
| Plant `not tested` | A clause judged nothing | Caveat |
| Validation `fail` | Stated uncertainty does not match errors on unseen runs | **Stop** before any region you will quote, and branch on the failed clause. Read the `dropped` lines and their reasons first: a statistic the emulator does not carry fails `group` whatever the hold-out's size, and the reason (too few finite rows, a constant column) says what it needs. Otherwise `group`, `runs` or a pair-count failure needs a larger hold-out, not more training; coverage, a sharpness value or false exclusion needs more training runs or another calibration set. A failed record blocks the emulator for that fit even beside a passing one. |
| Validation `marginal` | An interval crosses a threshold | Caveat |
| Validation `not judged` | The fit declares no criterion | A quoted result needs a `validation` block declared before validating, its thresholds adapted to your columns ([The validation verdict](../../../bench/mimic-bench/README.md#the-validation-verdict)) |
| Empty region | No sampled emulator point passed; the region prints the rule-of-three value `3 / n` on the volume fraction, not a guaranteed bound (the region's points are a scrambled Sobol sample) | A result; run the benchmark before stating it. Its posterior covers the whole box, so a `predict` from it describes no consistent population. |
| Posterior not converged | Intervals are not final | Caveat, or a new region with another `--seed` and larger `--max-steps`. One short only of chain length: `posterior-agree` judges it against an independent region at another `--seed` and `--posterior-seed`, at the default `--ess`, `--min-draws` and R-hat bound or stricter, each chain at least 20 tau long, passing the pair when every searched coordinate's central quantiles agree within a tolerance its Monte Carlo error resolves; `not tested` means the chains are too short to tell (size the second from the first's ESS), never a pass. It is a reproducibility check under one sampler, not a convergence test: a bias both chains share passes. Read the posterior's mode-loss check (`mode-loss check:` line) before trusting a region a reset emptied |
| Another wave? | Is the region still moving | Propose waves from the region of the fit you will benchmark. Declare `wave_stop_change` before the first region; stop at `met` with a passing validation on the wave's hold-out; at `undetermined`, recompute both regions with a larger `--n`. |
| `searches disagree in ...` | The searches did not narrow to one answer | Read the tightening; new `--seeds` cost another bound. |
| `vacuous` | No parameter is constrained | The best point is one of many: quote scores, not values |
| `on a face of the search box` | The optimum may lie beyond the range | Widening a range in `parameter_ranges.yaml` re-keys every design row (a whole new design), as a spec override does for one spec; or state the range as a limit of the claim |
| `outside the region's bounding box` | The best real run lies outside the bounds of the region's sample | Read that run's own label: the real run decides |
| `check` fails | The best run misses a held-back statistic | The "damage elsewhere" answer |
| Large `confirm` differences | Those statistics depend on the box | Find which box is too small with the pilot (*Setting the discrepancy*) before trusting them |
| `predict --confirm` rates well below nominal | The band is too narrow or biased | Do not quote that band; use at least about 20 runs |

## Cost

Count runs from [What a command launches](../../../bench/mimic-bench/README.md#what-a-command-launches), and recompute the term a setting touches: the benchmark's swarm term moves with `--size` and `--generations`, its polish term with `--starts` and the polish caps; a planted control multiplies the benchmark's bound by `points.count`; `adopt` runs again on every invocation. Emulator fits, regions and posteriors cost time and memory, not runs ([Posterior convergence](../../../bench/mimic-bench/README.md#posterior-convergence) and the notes under the cost table). Time Mimic on the pilot.

## Sizing, and rare populations

The tool gives no rule for a design's size; the floors and the shipped sizes are in [Sizing a design and a held-out set](../../../bench/mimic-bench/README.md#sizing-a-design-and-a-held-out-set). Size every hold-out to the floors, waves included: the walk-through's `--holdout 256` is sized to the shipped fit's `min_runs` of 200, and 64 passes only when every fitted statistic has four or more columns and `min_runs` is at most 64; size it to your `min_runs`, and to 200 held-out runs with a value for a one-column statistic.

Test a rare population first, the usual late failure: run a pilot set of a few dozen runs with `--keep` equal to its size, then `emulate` on it and read the count read-out's minimum over rows. A column finite in too few training rows is not emulated (`--min-finite-fraction`) and drops out of validation and the region, so the fit no longer tests the population; `--floor-empty` keeps empty mass-function bins as upper bounds.

A number density has a width: a one-bin `mass_function` is counts over the volume and over the bin's width in dex. Widening the bin or lowering the threshold changes the observable, so do it only if the observation is stated for that selection; otherwise the lever is volume, the only one that multiplies the time per run. Counts scale with volume, so the pilot's minimum count gives the factor of tree files needed; a minimum of zero gives none, so enlarge and pilot again.

The box and the snapshot union are in the run key, so pilot runs at another box or snapshot set are not reused: settle both on the pilot before buying the design. Kept output serves a reducer change at the same box and snapshots; if a selection, a bin or a first target may still change after the design, keep the design's output too (`run --keep N`) if the disk allows.

## Setting the discrepancy

`sigma_disc`, per statistic in the fit and in its output space (dex for the built-in kinds), is the error granted to the model itself. At zero, a numerical artefact larger than the observational error can empty a region alone. Set a floor from measurements made before the region it decides: the substep residual (for a study whose axis is not the time step) and the partial-box offset at matched pilot points, by running the pilot set under a second spec, with its own store, that differs only in `box` or only in `substeps: {fixed: N}` (the rows then match; fix SubSteps in both, since a range adds a design dimension); and scatter between surveys in a compilation that the table's errors do not already include. A floor for a study of a numerics axis must not be built from the variation along that axis: it would absorb the signal the study measures, so take it from another source (the partial-box offset, survey scatter). Do not count again what the bench counts separately: the observational error and each run's own counting noise. Write its source and number in a comment beside it. The shipped fit and check definitions for calibration carry floors measured this way, each with its sources, values and rule in a comment beside it.

**A floor belongs to the model it was measured for.** Do not judge one model with another's file, except as the two rate specs do (below):

| Model | Files that carry its floors | Used with |
|---|---|---|
| `sage16` | `sage16-fit-core.yaml`, `sage16-fit-driver.yaml`, `sage16-check-heldback.yaml` | `sage16-calibration.yaml`, `sage16-substeps-calibration.yaml` |
| `sage26` | `sage26-millennium-fit-core.yaml`, `sage26-millennium-fit-driver.yaml`, `sage26-millennium-check-heldback.yaml` | `sage26-millennium-calibration.yaml` |

The exception is the two rate specs. `sage16rate-calibration.yaml` borrows the `sage16` files and `sage26rate-calibration.yaml` the `sage26-millennium-` files, and no floor of their own is shipped. The partial-box offset in those files was measured for the stepped parent and not for the rate model; a user who wants a rate model's own must measure it.

- The partial-box offset is the model's own and was measured at 10 substeps; survey scatter and the cosmology residual come from the tables and the simulation, so the two models share them. For a new model (the two rate specs, which borrow their parents' offsets, aside), measure the offset and carry the others over where the tables, bins and simulation are the same.
- An offset entered as 0 was not resolved above the counting noise; it is not evidence that the boxes agree. `sage26`'s floor for the z = 2.25 mass function is about half `sage16`'s for this reason, so compare the two models there by their differences from the table in dex, not by a pass or a standardised residual, both of which the floor sets.
- Not precedents, both being checks of the bench: `sage26-fit-core.yaml`, which carries `sage16`'s floor, and the 0 of `sham-fit.yaml`.

## Adding things

- **An observation table**: a CSV and sidecar under `observations/` ([the sidecar schema](../../../observations/README.md#the-sidecar-schema)), its values, h powers, IMF and error meanings checked against the paper before it enters a fit (check the mass conversion independently of the plotted values), then a `table` target with its conversion and witness ([Statistics and targets](../../../bench/mimic-bench/README.md#statistics-and-targets)). It is a spec edit: make it before the design.
- **A statistic**: a built-in kind with `select` first; a fraction is the shipped `selection_fraction` extension; anything else is an extension file ([Extending the Calibration Instrument](../../../docs/DEVELOPER-GUIDE.md#extending-the-calibration-instrument)).
- **A structure**: build it with `mimic-modules`; then its `parameter_ranges.yaml` with a reason per entry, its own spec, design, planted control and calibration ([A new model package](../../../docs/DEVELOPER-GUIDE.md#a-new-model-package)).
- **A benchmark parameter set**: a file in `bench/calibrations/`, by the rules of [its README](../../../bench/calibrations/README.md). A model run with settings its shipped run file does not have is a *variant*: the file's name and `variant` say which, `options` lists the settings, and the values belong only with them on. A search made with other than the default `benchmark` options is recorded in `search_settings`. `make tests-bench` checks each file against the repository.

## Limits that shape a plan

- A `horizontal_hdf5` spec runs the whole file range: a model needing the horizontal driver pays a whole box per run and has no other box to `confirm` on.
- A store is shared only within one platform, and one writing command holds it at a time: variants run in parallel need separate stores.
- The emulator is one exact Gaussian process per column, whose cost grows steeply with training rows; no limit is measured: watch the `fitted in S s` line.
- The rest: [Limits](../../../bench/mimic-bench/README.md#limits), and [What invalidates what](../../../bench/mimic-bench/README.md#what-invalidates-what) before editing anything under a calibration.

## Reporting

Quote numbers only from stored files, with their SHA-256, and state every caveat the decision table raised. Word a negative by what was searched: an empty region means no sampled emulator point passed, and `outside` is about the benchmark's best-scoring run (score and the consistency rule rank differently), so write "no sampled point and not the best run, in these ranges at this box and discrepancy", never "the model cannot". The general bar is the `mimic-scientific-method` skill.
