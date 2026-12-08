---
name: mimic-calibration
description: Planning and judging a calibration of a Mimic model against observations with the bench (bench/mimic-bench/, mimic-bench.py). Load when a task asks which parameters or prescriptions drive a statistic, which parameter values agree with observations, what a fit implies for an unfitted population, whether fixing one statistic breaks others, whether a new module or a model variant can match a target, or when it mentions a calibration spec, a fit or check definition, sigma_disc, an emulator and its validation, a region or posterior, a wave, a benchmark parameter set, a planted-truth control, rescore, compare, predict, how many runs a calibration costs, or a rare population (say massive quiescent galaxies at high redshift) as a calibration target.
---

# Mimic Calibration

How to turn a science question into a calibration with the bench, what it will cost, and how to judge what it returns. The manual, [`bench/mimic-bench/README.md`](../../../bench/mimic-bench/README.md), owns every command, option, file format and number; this skill points at its sections and adds how to decide. What the bench is for, and its boundary: [`bench/mimic-bench/VISION.md`](../../../bench/mimic-bench/VISION.md).

## When to use / when NOT to use

Use for: planning a calibration or a campaign of them, its cost and size, judging its outcomes and wording the result.

Do NOT use for:
- Building the model, module or variant a calibration tests — see the `mimic-modules` skill.
- Running `./mimic` by hand or reading one run's output — see the `mimic-run-and-operate` skill.
- Changing the bench's own code — see the Developer Guide's [The Bench](../../../docs/DEVELOPER-GUIDE.md#the-bench) and `mimic-validation-and-qa` (`make tests-bench`).
- The evidence bar for a claim in general — see the `mimic-scientific-method` skill.

## First actions

1. Read the manual's [What it answers](../../../bench/mimic-bench/README.md#what-it-answers) and [A calibration, start to finish](../../../bench/mimic-bench/README.md#a-calibration-start-to-finish). The walk-through is the order of work; this skill gives the decisions along it.
2. Write the question as one of the five answers, and write its negative answer ("no values in these ranges match the anchors and the target at this box") before anything runs.
3. Check *Limits* below against your model and simulation.
4. Plan a pilot set (*Sizing*): it gives the time per run and the object counts the plan rests on.

## What the bench answers, and what is yours

Attribution is `sensitivity`, consistency `region --posterior`, consequence `predict`, the benchmark `benchmark` with `check` and `confirm`, comparison `compare`. Sensitivity, the region, the posterior and the prediction describe the **emulator**; only the benchmark, the check, the confirmation and `predict --confirm` rest on **real runs**, and a claim about the model needs one of those behind it. Sensitivity is computed over the whole searched box, not inside the region: a parameter that moves a statistic only where the anchors exclude still ranks high, so read it beside the region's ranges.

The bench judges no physics and builds no model. The campaign owns the model or variants, any table not yet under `observations/`, any statistic the built-in kinds and `select` cannot express, the list of structures to try, the discrepancies and validation thresholds (fixed before the result they decide), and the verdict's wording, including what "cannot match" means.

## Turning a question into a calibration

**Freeze the spec early; fits are cheap.** Statistics, selections, snapshots and targets live in the spec, and changing them costs runs: each run writes the union of the statistics' snapshots, so a new snapshot re-keys every run; any other statistic change re-reduces runs whose output was kept (`run --keep`) and re-runs the rest; a table target's conversion sets the bin edges the reduction hashes; and `report` refuses outputs made under other spec bytes. So declare every statistic the campaign may want before paying for the design: the anchors, the new target, statistics you only want predicted (no target: still emulated, so `sensitivity` and `predict` cover them), and independent checks (`held_back: true`, which no fit may use). Add design sets only at the end of `design.sets`: a set's seed is the design seed plus its position. A fit definition costs no run: edit it and recompute the region.

**Fits express the question.** Anchors in one fit; anchors plus the new target in a second. `rescore` asks the benchmark's question of the second fit over the stored runs, a free first look; `compare` sets the two regions side by side (the same `--n` and `--seed` pair their volumes). A target known only as a bound is a limit (`sense`). Each fit needs its own validation of the emulator, at no run cost.

**One calibration per structure.** A switch, module set or pipeline is fixed for a spec; each variant is its own spec, design and calibration. Read the limits under [compare](../../../bench/mimic-bench/README.md#compare) before paying for a second side.

- **Attribute and repair** (which prescription drives a rare population, and does fixing it hurt others): `sensitivity` names the driver; a parameter with a large total index on the target and small ones on the anchors is the candidate to isolate. Regions under both fits show what the target costs the anchors; `benchmark` under the second fit and `check` on its best run test that on real runs against held-back statistics. Write down beforehand what "a weak effect elsewhere" will mean (for example: the checks still pass and the anchors' region keeps most of its volume).
- **A new module, and what follows**: X without a target, the low-redshift fit as anchors, `predict` over the anchors' posterior, `--confirm` for real runs. A new module is a new structure: its own calibration and planted control.
- **Several designs, which works**: one calibration per design against the same anchors. An empty region and a benchmark's `best attainable, outside the region` are the evidence that a design cannot match, within its ranges, box and discrepancy.

## Decision points

A negative answer is a result: record it and word it. Only the rows marked **Stop** mean the instrument cannot yet answer. How to read each output: [Reading the outputs, and what things cost](../../../bench/mimic-bench/README.md#reading-the-outputs-and-what-things-cost).

| Outcome | Meaning | Next |
|---|---|---|
| Plant control FAIL | The chain misses a truth it was given | **Stop**; read the failed clauses. Run a control once per new model, structure or set of fitted statistics, before real data, under the fit you will benchmark; its rule's `identifiable` are the parameters you expect that fit to pin (the shipped rule is one campaign's values, not defaults). |
| Plant `not tested` | A clause judged nothing | Caveat, naming it |
| Validation `fail` | Stated uncertainty does not match errors on unseen runs | **Stop** before any region you will quote. Sparse columns: resize (*Sizing*); otherwise more training runs. `--allow-unvalidated` is recorded and makes later numbers the emulator's guess. |
| Validation `marginal` or `not judged` | An interval crosses a threshold, or no criterion | Caveat. For a quoted result, declare a `validation` block before validating, its thresholds adapted to your columns and held-out size ([The validation verdict](../../../bench/mimic-bench/README.md#the-validation-verdict)) |
| Empty region | Nothing agrees under this fit, emulator and discrepancy | A result; run the benchmark before stating it |
| Posterior not converged | Intervals are not final | Caveat, or a new region with another `--seed` and larger `--max-steps` (hours, no runs) |
| Another wave? | Is the region still moving | Propose waves from the region of the fit you will benchmark. Declare `wave_stop_change` before the first region. Stop at `met` with a passing validation on the latest wave's hold-out; at `undetermined`, a larger `--n` narrows the intervals at no run cost. Without it, write your threshold down first. |
| `searches differ` | The searches did not narrow to one answer | Read the tightening; new `--seeds` cost another bound. Report it if it persists. |
| `vacuous` | No parameter is constrained | The best point is one of many: quote scores, not values |
| `on a face of the search box` | The optimum may lie beyond the range | Widen it in `parameter_ranges.yaml` with a reason (new runs), or state it as a limit of the claim |
| `outside the region's bounding box` | Model and emulator disagree there | Caveat |
| `check` fails | The best point misses a held-back statistic | The "damage elsewhere" answer |
| Large `confirm` differences | The box is too small for those statistics | Resize before trusting them |
| `predict --confirm` rates well below nominal | The band is too narrow or biased | Do not quote that band; use at least about 20 runs |

## Cost

Only `run`, `adopt`, `benchmark`, `confirm`, `predict --confirm` and `plant run` start Mimic; count them from [What a command launches](../../../bench/mimic-bench/README.md#what-a-command-launches). A design or wave costs its set sizes; `adopt` re-runs its evidence every time; a planted control costs, per point, one run plus one benchmark's bound, and its benchmarks' runs land in the calibration store, where `rescore` later finds them. The benchmark's bound is a formula in the searched parameters and the search settings (the swarm size's default is in `benchmark --help`); at the defaults the polishes' run cap dominates it, so `--starts` and `--polish-max-runs` move it far more than the number of parameters does.

There is no dry run: `run`, `benchmark` and `plant run` print their counts just before starting, so work them out first. Emulator fits, regions and posteriors cost time and memory, not runs; a posterior takes hours, its memory growing with its steps ([Posterior convergence](../../../bench/mimic-bench/README.md#posterior-convergence) and the cost table's notes). Time Mimic on the pilot, on your machine and box.

## Sizing, and rare populations

The tool gives no rule for a design's size. The one calibration shipped (`sage16`) used 1,280 design and 256 validation runs for 13 parameters plus a SubSteps range; the `sage26` and `sham` sizes check the bench and are not guidance. The code's floors are in [Sizing a design and a held-out set](../../../bench/mimic-bench/README.md#sizing-a-design-and-a-held-out-set).

A rare population is the usual reason a campaign fails late, so test it first: declare a small pilot set (a few dozen runs: a Sobol set spreads over the whole box, and the read-out's minimum over rows is what matters), run it with `--keep` equal to its size (rebinning then costs no run), and `emulate` on it, whose count read-out lists each column with fewer than 10 objects in a row or not finite in every row. What the floors mean for a rare statistic:

- A column finite in fewer than 95% of training rows is not emulated (`--min-finite-fraction`): validation and the region list it as dropped, and the fit no longer tests the population. `--floor-empty` keeps empty mass-function bins as upper bounds.
- Under a validation criterion a fitted statistic needs 200 held-out pairs: a one-bin number density needs 200 held-out runs where it has a value.
- A planted point whose run has no value in a masked column is refused.

The levers are a larger box (more tree files), a wider bin or lower threshold (a one-bin `mass_function` with `select` is a number density), or a larger simulation; each multiplies the time per run.

## Setting the discrepancy

`sigma_disc` is declared per statistic in the fit, one value for all its columns, in the statistic's output space (dex for the built-in kinds). It is the error granted to the model itself, added beside the observational and emulator variances in the implausibility and the score; at zero, a numerical artefact larger than the observational error can empty a region alone. Set a floor from measured sources: the change of the statistic between numerical settings at fixed parameters (two substep counts), the offset between a partial box and the whole (`confirm` gives it per column), the scatter between surveys within a compilation table. Write the source and number in a comment beside the value (comments do not enter the fit's identity; the value does), and fix it before computing the region it decides. Every shipped fit sets 0 provisionally; it is not a precedent.

## Adding things

- **An observation table**: a CSV and sidecar under `observations/` ([the sidecar schema](../../../observations/README.md#the-sidecar-schema), with `checked` stated honestly), then a `table` target with its conversion and witness ([Statistics and targets](../../../bench/mimic-bench/README.md#statistics-and-targets)). It is a spec edit: make it before the design.
- **A statistic**: a built-in kind with `select` first; a fraction is the shipped `selection_fraction` extension; anything else is an extension file ([Extending the Calibration Instrument](../../../docs/DEVELOPER-GUIDE.md#extending-the-calibration-instrument)). A new kind costs runs; a new column transform only a refit.
- **A structure**: build it with `mimic-modules`; then its `parameter_ranges.yaml` with a reason per entry, its own spec, design, planted control and calibration ([A new model package](../../../docs/DEVELOPER-GUIDE.md#a-new-model-package)).

## Limits that shape a plan

- The store takes `lhalo_binary` and `horizontal_hdf5` tree files only; convert other catalogues first (`convert/mimic-convert/`).
- A `horizontal_hdf5` spec runs the whole file range: a model needing the horizontal driver pays a whole box per run and has no other box to `confirm` on. You choose the simulation, not the file range.
- A posterior cannot be extended: budget `--max-steps` up front.
- A store is shared only within one platform, and one writing command holds it at a time: variants run in parallel need separate stores.
- The emulator is one exact Gaussian process per column, whose fit cost grows steeply with training rows; no limit has been measured, so watch the `fitted in S s` line as sets grow.
- The rest: [Limits](../../../bench/mimic-bench/README.md#limits), and [What invalidates what](../../../bench/mimic-bench/README.md#what-invalidates-what) before editing anything under a calibration.

## Reporting honestly

Quote numbers from stored files only: `report` tags each with its file and SHA-256, and `predict` and `compare` files record their own inputs. The claim covers the spec (model, structure, ranges, box, SubSteps), the fit (statistics, masks, discrepancy, cut) and the structures tried, no more: "no consistent values in these ranges at this box and discrepancy", not "the model cannot". State every caveat the decision table raised. A benchmark set worth keeping goes in `bench/calibrations/`, in that file's form. The general bar is the `mimic-scientific-method` skill.
