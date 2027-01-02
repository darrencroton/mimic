# Mimic Bench: Calibrating a Model Against Observations

**Purpose**: The manual for `bench/mimic-bench/`, the offline instrument that calibrates a Mimic model package against observations: what it answers, how to run a calibration from start to finish, how to read what it prints, and what each command costs and refuses. The stored files' field lists and the per-command refusal catalogue are in [REFERENCE.md](REFERENCE.md); nothing there is needed to run a calibration. What the bench is for and the principles it follows are in [VISION.md](VISION.md).

The bench sits beside `plot/mimic-plot/` and `convert/mimic-convert/` as Mimic's third standalone tool, and most Mimic users never need it. It uses Mimic only through its public interface: a run file in, an HDF5 output and its metadata out. Its code names no model, parameter, galaxy property or paper (a test enforces this). Everything specific to a model lives in a calibration spec, a fit or check definition, the model package's `parameter_ranges.yaml` and the tables under `observations/`.

## Contents

1. [What it answers](#what-it-answers)
2. [Setup](#setup)
3. [A calibration, start to finish](#a-calibration-start-to-finish)
4. [Reading the outputs, and what things cost](#reading-the-outputs-and-what-things-cost)
5. [The calibration spec](#the-calibration-spec)
6. [Parameter ranges](#parameter-ranges)
7. [Statistics and targets](#statistics-and-targets)
8. [Fit and check definitions](#fit-and-check-definitions)
9. [The run store](#the-run-store)
10. [Commands](#commands)
11. [Exit statuses](#exit-statuses)
12. [What invalidates what](#what-invalidates-what)
13. [Building on the bench](#building-on-the-bench)
14. [Controls and tests](#controls-and-tests)
15. [Limits](#limits)
16. [Documentation Directory](#documentation-directory)
17. [REFERENCE.md](REFERENCE.md): stored files and refusals

## What it answers

The bench answers five questions about one model package, one simulation box and a set of observations. Each answer is relative to the spec, the fit definition and the runs in the store.

| Question | Answer | Command |
|---|---|---|
| **Attribution**: which parameters move which statistics, in which direction, and which do nothing? | First-order and total Sobol indices, main-effect curves and directions for every emulated column; the inputs that move nothing | `sensitivity` |
| **Consistency**: which parameter values agree with the observations, and how tightly? | The non-implausible region (its volume, each parameter's range in it, where the shipped values sit) and the posterior inside it (intervals, constrained and degenerate parameters) | `region --posterior` |
| **Consequence**: what do the consistent values imply for statistics that were not fitted? | The band the emulator predicts for any spec statistic over the posterior, optionally tested against real runs at posterior draws | `predict` |
| **A benchmark**: one justified parameter set, confirmed on the real model | The best run of three searches on the real model, labelled consistent or not, with the searches' agreement, a held-back check and a re-run on another box | `benchmark`, `check`, `confirm` |
| **Comparison**: how two calibrations differ, or how one model's calibration moves with its time step | Two calibrations' stored outputs side by side, or the posteriors of several calibrations along the `SubSteps` axis, each difference with its noise reference, never a verdict | `compare`, `trend` |

Around these, `run` fills the store with verified runs, `emulate` fits and validates the emulator that the first three answers rest on, `rescore` asks the benchmark's question again under a second fit with no new run, `posterior-agree` judges a posterior against an independent one of the same calibration, `adopt` keeps a store usable after `./mimic` is rebuilt, `plant` checks on a new model that the whole chain recovers a truth it was given, and `report` writes the answers up with every number traced to its file.

**What it is not.** It is not an optimiser that returns a best point whatever the data constrain, and it does not judge a model's physics. Sensitivity, the region, the posterior and the prediction describe the emulator; validation measures the emulator against held-out runs. Only the benchmark, the check, the confirmation and `predict --confirm` rest on real runs.

## Setup

**Python.** Python 3.12 and the packages pinned in `requirements.txt` at the repository root. The Python version a store was made under does not affect its stored runs and reductions; a saved emulator loads only under the scikit-learn and joblib versions that wrote it (both pinned). If you used `scripts/first_run.sh`, `mimic_venv` already holds them. Otherwise, from the repository root:

```bash
python3.12 -m venv mimic_venv
source mimic_venv/bin/activate
pip install -r requirements.txt
```

**Running a command.** Run every command from the repository root. The bench's Mimic root is the repository the tool lives in, found from the package's own path, never the working directory. Define a shell function once per session; it works in bash and zsh:

```bash
bench() { mimic_venv/bin/python3 bench/mimic-bench/mimic-bench.py --store "$STORE" "$@"; }
```

Set `STORE` (see *The store* below) before calling it: an empty `--store` is a usage error. `bench --help` lists the commands and `bench <command> --help` gives one command's options and defaults. This manual does not repeat them.

**A built executable.** `run`, `adopt`, `benchmark`, `confirm`, `predict --confirm` and `plant run` start `./mimic -q <run file>` from the repository root, so `./mimic` must be built for the spec's model and simulation, with the simulation's tree files in place. The template's output format must be HDF5.

```bash
make MODEL=sage16 SIMULATION=millennium                 # the three specs/sage16-*calibration.yaml
make MODEL=sage16rate SIMULATION=millennium             # specs/sage16rate-calibration.yaml
make MODEL=sage26 SIMULATION=mini-millennium            # specs/sage26-calibration.yaml
make MODEL=sage26 SIMULATION=millennium                 # specs/sage26-millennium- and sage26-corrected-calibration.yaml
make MODEL=sage26rate SIMULATION=millennium             # specs/sage26rate-calibration.yaml
make MODEL=sham SIMULATION=micro-uchuu-horizontal       # specs/sham-calibration.yaml
```

A run made by an executable built for another model or simulation fails verification. After a rebuild, the store refuses the new binary until `adopt` has shown that it reproduces the store's runs (see [adopt](#adopt)). `rescore` starts no run but hashes `./mimic` and the tree files, so they must be present.

**The store.** The store is the directory where every run and every analysis is kept. A spec names one under `store:`, or leaves it null; the shipped specs all leave it null, so name your own with the top-level `--store PATH` (given before the command word, as the function above does) or the environment variable `MIMIC_BENCH_STORE`. The flag wins over the variable and the variable over the spec. A spec with a null `store:` has no default: every command but `plant points` (which reads and writes no store) then needs the flag or the variable, and refuses naming both without one. A relative path is taken from the working directory. Prefer these to editing the spec: `report` records the spec file's SHA-256 and refuses outputs made under other bytes. Choose a disk with room for the runs, the emulators and the analyses. The bench writes nothing in the checkout.

## A calibration, start to finish

This is the order a calibration runs, with the shipped `sage16-calibration.yaml` spec, its core fit definition, its held-back check definition and its plant rule. Each step says what to run, the line to look for, and what a negative answer means. Set the variables once:

```bash
STORE=/path/to/your/store
WORK=/path/to/your/work            # a directory outside the store, for outputs you name
SPEC=bench/mimic-bench/specs/sage16-calibration.yaml
FIT=bench/mimic-bench/specs/sage16-fit-core.yaml
CHECK=bench/mimic-bench/specs/sage16-check-heldback.yaml
RULE=bench/mimic-bench/specs/sage16-plant-rule.yaml
```

The shipped fit definition declares a validation criterion, so `region`, `benchmark` and `rescore` refuse an emulator that has not passed validation under it. For a calibration of other statistics, write your own fit definition with a `validation` block (see [Fit and check definitions](#fit-and-check-definitions)) before you look at any region.

**1. Fill the store.** Run the spec's design set and its held-out validation set (1,280 and 256 runs for this spec).

```bash
bench run --spec "$SPEC" --set design
bench run --spec "$SPEC" --set validation
```

Before any run starts, `run` prints the keys it holds at the template's values, then `of N runs: X to run (or reduce from kept output), Y reused, Z skipped as failed`. It ends with `reused Y, reduced from kept output R, run X, failed 0, skipped failed 0`. A failed run exits 2 and leaves every finished run stored: read `<store>/runs/<key>/mimic.log`, fix the cause, and run the same command again with `--retry-failed`.

**2. On a new model, recover a planted truth first.** A planted-truth control stands a real run at a chosen point in for the observations and asks whether the chain finds that point again. It trains on the store's design runs, so it comes after step 1 and before you look at real data.

```bash
bench plant run --spec "$SPEC" --fit "$FIT" --rule "$RULE" --points "$WORK/points.json" \
    --seed 1 --planted-store "$WORK/planted-store" --out "$WORK/control" \
    --train design --validate validation
```

Before starting any Mimic run, the control states its cost: `plant run: 1 point(s), at most 3016 Mimic runs (...) and a posterior per point (region --posterior)`. The last line is the verdict: `plant run: PASS over 1 point(s); written to ...`. FAIL means the instrument did not recover a truth it was given: read the failed clauses in each `P<N>/plant-score.json` and do not trust a calibration made with these settings. `not tested` means a clause judged nothing (for example a vacuous agreement). A point whose posterior does not converge stops the control with exit 2; run it again with a larger `--max-steps` and another `--region-seed`, and it goes on from the finished steps. The `--out` directory belongs to this request (the spec, fit, rule and points files, the training and validation sets and the two stores): another control needs another `--out`.

**3. Fit and validate the emulator.**

```bash
bench emulate --spec "$SPEC" --train design --validate validation --fit "$FIT"
```

Note the id in `emulator <id> (N columns fitted in S s)`. The last lines are the validation and its verdict, `validation verdict: pass`, `fail (failed: ...)` naming each failed clause, or `not judged (the fit declares no validation criterion)`. A failed validation means the emulator's stated uncertainty does not match its errors on runs it never saw; `region`, `benchmark` and `rescore` then refuse it. Fit on more runs, or check whether the failed columns are sparse ones the count read-out listed, and validate again. See [Reading the outputs](#reading-the-outputs-and-what-things-cost) for what each clause measures.

**4. Attribution.**

```bash
bench sensitivity --spec "$SPEC" --emulator <id>
```

Look for `inert inputs: ...`. The spec's inert control is a design coordinate written to no run file, so it should be listed there; if it is not, the emulator responds to an input the model never sees, and an effect of that size elsewhere is not evidence. The Markdown written beside the JSON holds one table per statistic.

**5. Consistency: the region and its posterior.**

```bash
bench region --spec "$SPEC" --fit "$FIT" --emulator <id> --posterior \
    --propose-wave wave1 --runs 256 --holdout 256
```

Look for `volume fraction ...`, `shipped point: non-implausible` or `implausible`, one `posterior: <steps> steps; largest tau T (NAME; T' without walker W) ...` line per convergence check, naming the coordinate of the largest `tau` and that `tau` without the walker contributing most to it, so one walker's long excursion shows as it happens (the line ends `stop withheld: ...` when the stop rule is met before the retained steps begin five `tau` after the last reset or step-size update, and the chain goes on), a `posterior: <steps> steps; reset <k> walker(s) ...` line for each chunk end with resets in the burn-in (a `warning: ... half or more, so none is reset` line for a chunk that resets none), and at the end the adapted step, the resets and their mode-loss check, and `window found, ESS target, chain length, split R-hat and minimum draws reached for every sampled coordinate, and the retained chain settled`. An empty region prints `non-implausible ranges: none (the region is empty)` and a `best attainable, not consistent` line with the rule-of-three value `3 / n` on the volume fraction, `n` the points sampled (a 95% upper bound if the points were independent uniform draws; the region's points are a scrambled Sobol sample, for which it is not a guaranteed bound): no sampled point is non-implausible under this fit and emulator, which is an answer. The region and its posterior are written, but the wave is refused (exit 1), since an empty region has no point to draw it from. `not converged at the step limit ...` means the intervals are not final; a region directory cannot be extended, so compute a new region with another `--seed` and a larger `--max-steps`.

**6. Waves, and when to stop.** A wave puts new runs where the region is, so the emulator is refitted where it matters.

```bash
bench run --spec "$SPEC" --set wave1
bench run --spec "$SPEC" --set wave1-holdout
bench emulate --spec "$SPEC" --train design,wave1 --validate wave1-holdout --fit "$FIT"
bench region --spec "$SPEC" --fit "$FIT" --emulator <new id> --seed 1 --posterior \
    --previous <store>/regions/<first region>/region.json
```

Give each wave's region a new `--seed`: the same seed draws the same points. Size `--holdout` to the validation criterion: the shipped fit's `min_runs` is 200, so step 5 asks for 256; 64 passes only when every fitted statistic has four or more columns and `min_runs` is at most 64; a fitted statistic with one column needs 200 held-out runs with a value, and a hold-out that fails its validation blocks the emulator. On a spec with a `SubSteps` range, a fit that declares `substeps_bins` needs a larger hold-out: a wave draws each row's `SubSteps` independently across the range, and each bin needs its own 200 pairs from 30 runs. Over `[1, 200]` a hold-out of 64 puts about 28 runs on average in the smaller bin at K of 2 (both bins reach 30 in about 30% of hold-outs), and fewer at any larger K, so 64 rarely suffices (see the `SubSteps` bins under [Sizing a design and a held-out set](#sizing-a-design-and-a-held-out-set)). The `volume change:` line gives the relative change with both intervals. When the fit declares `wave_stop_change`, the line ends `stopping rule (change below X): met`, `not met` or `undetermined (...)`. The rule is reported only; it starts and stops nothing. Without it the bench gives no stopping rule, and the decision is yours.

**7. The benchmark, the held-back check and the confirmation.**

```bash
bench benchmark --spec "$SPEC" --fit "$FIT" --emulator <id> --region <store>/regions/<dir>
bench check --spec "$SPEC" --check "$CHECK" --benchmark <store>/benchmarks/<dir>/benchmark.json
bench confirm --spec "$SPEC" --benchmark <store>/benchmarks/<dir>/benchmark.json --box 0,511
```

`benchmark` first prints `at most 3015 Mimic runs (612 in the swarms, 2403 in the polishes), fewer by those already stored` for 12 searched parameters at the defaults. Its verdict line reads, for example, `benchmark verdict: searches agree; best run: consistent`, followed by `posterior: converged` or `posterior: not converged (...)`. `check` prints one line per held-back statistic ending `passes` or `fails`; `confirm` prints the largest difference per statistic in sigma and both scores. [The benchmark's verdict](#the-benchmarks-verdict) says how to read each.

**8. Consequence.**

```bash
bench predict --spec "$SPEC" --fit "$FIT" --region <store>/regions/<dir> --confirm 20
```

It prints the region's validation, a line when the posterior is not converged, and the cost before evaluating anything: `predict: 4000 draws of N stored rows (seed 0), C columns of S statistics; --confirm requests 20 runs`. With `--confirm`, each statistic's line gives the fraction of run values inside the central 90% of the band and the fraction with `|z| < 2`, against their nominal rates. The `|z| < 2` rate judges the emulator at each run's own parameters. The inside-90% rate judges the band over the whole posterior, and its nominal 90% is approximate when the runs' own noise varies strongly across the posterior. Rates well below nominal mean the emulator's prediction is too narrow, or biased, for that statistic. Use at least about 20 runs: below 20 the interval is printed as unreliable.

**9. Comparison.** To compare two calibrations (two fits, two specs or two stores), compute each side's region with the same `--n` and `--seed` so their volumes can be paired, then:

```bash
bench compare --spec "$SPEC" --fit "$FIT" --b-fit <second fit> \
    --a-region <region A> --b-region <region B> --out "$WORK/compare-A-B"
```

Read the limits under [compare](#compare) before paying for side B: what is withheld depends on what the two sides share. Two calibrations of different models (a model and a revision of it in another package, say) compare no parameter unless a correspondence file (`--correspondence`) declares which parameters are the same quantity.

To see how one model's calibration moves with its time step, compute a region with its posterior at each `SubSteps` value (with `--substeps N` on a spec whose `SubSteps` is a range, or one spec held at each value; `--spec` and at least one `--region` are always given, and each other spec's region comes in through `--entry SPEC DIR`), then set them side by side against one of them. The `bench` function's `--store` serves every entry, so each region here is in `$STORE`; for entries in stores of their own, call `mimic-bench.py` without `--store`, with `MIMIC_BENCH_STORE` unset, and each entry is read from its own spec's store:

```bash
bench trend --spec "$SPEC" --fit "$FIT" --region <region at 10> \
    --entry <spec held at 20> <region at 20> --entry <spec held at 50> <region at 50> \
    --reference 50 --out "$WORK/trend"
```

**10. After a rebuild of `./mimic`.**

```bash
bench adopt --spec "$SPEC"
```

`adopt: <12 digits> adopted into the store's lineage (origin <12 digits>)` means the store's runs stay valid for the new binary. A refusal (exit 1) naming a statistic and its difference means the rebuild changes the output: its runs need a new store.

**11. The write-up.**

```bash
bench report --spec "$SPEC" --fit "$FIT" --sensitivity <file> --region <dir> \
    --benchmark <benchmark.json> --check <check.json> --confirm <confirm-h.json> \
    --out "$WORK/report"
```

`report.md` carries every number with the tag of the file it came from, and `Posterior converged: yes` or `no` above the parameter table. It takes no `predict`, `compare` or `trend` output; those files stand on their own.

## Reading the outputs, and what things cost

### The validation verdict

`emulate --validate` measures the emulator on a held-out set, over the fit definition's masked columns. A pair is one held-out run's value of one column. A run counts once: a held-out row that repeats an earlier row's run (rows that differ only in the inert coordinate, or repeated posterior draws in a `predict --confirm` set) is listed as excluded. The measures are:

- **coverage**, per statistic (a *group* below is one statistic's masked columns): the fraction of pairs with `|z| < 2`, where `z` is the residual over the predictive standard deviation. An exact emulator gives 0.9545.
- **sharpness**, per masked column: the RMS predictive standard deviation over the RMS residual. Above 1 the emulator is over-cautious, below 1 over-confident.
- **false exclusion**, joint over the masked columns: the fraction of held-out runs implausible against their own values.

The verdict is judged only when the fit declares a `validation` criterion. A clause fails on its point estimate; a passing clause is *marginal* when its interval crosses its threshold, and the verdict line names both. Three floors are built in:

- A fitted group needs at least **200 pairs**, or its `group` clause fails.
- A column needs at least **30 pairs**, or its sharpness clauses fail whatever the value: a held-out set of under 30 rows cannot pass a criterion.
- The `runs` clause counts distinct held-out runs against `min_runs`.

The verdict covers the masked columns the emulator supports. A masked column it does not support is printed as `dropped` with its reason and judged by no clause; `region` leaves the same column out and says so in its column counts.

**Judging in `SubSteps` bins.** With `SubSteps` an emulator input over a wide range, the emulator can understate its error at one end of the range while the whole set's coverage passes. A fit that declares `validation.substeps_bins: K` also splits the held-out runs into K bins of equal width in `u_SubSteps` (bin k holds `k/K <= u < (k+1)/K`, the last also `u = 1`) and judges each bin, per fitted group, on two clauses: `bin_group`, which needs 200 pairs from at least 30 distinct held-out runs (so one run's many columns cannot carry a bin), and `bin_coverage`, against `coverage_min` with the whole set's marginal rule. Sharpness, false exclusion and the run count are judged on the whole set only. `emulate --validate` refuses (exit 1, no record written) a held-out set that leaves any bin with no run, since it could not pass and its failed record would block the emulator, so under such a fit a set whose runs are all at one `SubSteps` (a `predict --confirm` set, say) is refused. A set with a run in every bin but too few pairs or runs in one fails and is recorded; its failed record blocks the emulator under that fit, and validating on further sets does not admit it; only `--allow-unvalidated` runs it. The verdict passes only when every clause passes, the bins' included, and its line names each failed bin. A bin's verdict covers the bin's pooled runs, not one exact step count: to check the step count a claim is made at, run `predict --confirm K` on a region conditioned there. On a spec that holds `SubSteps` the bins are not applied, and the record and the printout say so. Declaring the key makes a new fit identity, so validation and everything downstream of it (regions, posteriors, benchmarks) is redone under it; the stored runs and the emulator are reused.

**Choosing thresholds.** These starting values were set for about 34 masked columns validated on 256 held-out runs: `coverage_min: 0.88`, `false_exclusion_max: 0.05`, `sharpness_max: 1.3`, `min_runs: 200`. Judge them for your own statistics. The false-exclusion limit must sit above the target fraction at the held-out size used, because the fraction is a count and fails when it exceeds the limit: at 256 held-out runs an emulator whose true fraction is 0.05 falsely excludes more than 12 runs, and so fails a limit of 0.05, about half the time under independent draws (a spec's held-out design sets are scrambled Sobol samples, and a wave's hold-out is drawn from one). The shipped `sage16` fits and the two `sage26` fits on Millennium use 0.075, and each fit's comment gives the reason. A column's sharpness over `n` pairs has a relative standard deviation of about `1/sqrt(2n)`, and every column is judged, so the largest sits well above 1 even for an exact emulator: a `sharpness_max` near 1.1 fails an exact emulator more often than not at that size. No starting value for `sharpness_min` has been measured. Fewer held-out runs or more columns need wider margins, and a `min_runs` near the held-out set's size fails a set that lost rows to exclusion. Under `substeps_bins` each bin's coverage rests on about one K-th of the pairs, so it scatters more than the whole set's, and `coverage_min` needs more margin or the held-out set more runs.

### The variance scales

`emulate` ends with one line per statistic: the median and range of its columns' variance scales and a count of each flag. `solved` is a fitted scale. `undetermined` keeps 1 because the residuals do not determine it (usually where the runs' own counting noise dominates). `upper` is a scale held at its cap of 1000. `too_few_rows` keeps 1 because fewer than 30 calibration runs had a value for the column. Many `too_few_rows` or `upper` flags mean the calibration set is too small or the emulator is poor in those columns.

### Posterior convergence

A coordinate has converged when its autocorrelation window is found, its effective sample size reaches `--ess`, its retained chain is at least 50 autocorrelation times (`tau`) long, and its split R-hat is at most 1.1; the posterior, when every coordinate has, its retained draws reach `--min-draws` and its retained steps begin at least five `tau` after the last burn-in reset or step-size update. At the defaults (adaptation and resets until step 5,000, burn-in half the steps) a posterior cannot converge before about `2 × (5,000 + 5 tau)` steps, about 10,000 plus ten `tau`. The progress lines give the largest `tau` (marked `a lower bound` while its window is not found), the shortest retained chain in units of `tau` and the projected need in steps. In the one long trial measured, the projection ran about 25% low until late in the chain.

A posterior that stops short is written and exits 0 with its shortfall recorded; `benchmark`, `predict`, `report`, `compare` and `trend` print or record that it is not converged and never refuse it. Its intervals and constrained flags are not final. A region directory cannot be extended: compute a new region with another `--seed` and a larger `--max-steps`. [posterior-agree](#posterior-agree) judges such a posterior against an independent one at another region seed and posterior seed, passing a pair whose only shortfall is the chain length and whose central quantiles agree within what both chains' Monte Carlo error resolves; `plant score --independent-region` takes that judgement for its convergence clause.

### The benchmark's verdict

- **`best run: consistent`** means the best run's second-largest implausibility, computed from its real values with no emulator variance, is below the fit's cut. With two or more columns, the rule forgives one column, here and in the region (with one, that column itself must pass the cut): a consistent run, or a non-implausible point, may miss one column by any amount, so read a single-column statistic's own residual in the score's breakdown. **`best attainable, outside the region`** means the best-scoring run is not consistent (the searches rank by score, and only that run is labelled): a negative answer.
- **`searches agree`** means the three searches' best scores agree and every constrained parameter's best values lie within its posterior 68% width. The scores agree when their spread is at most `--score-null-fraction` (0.5) of the spread of the searches' start-batch best scores, so the searches must narrow what their starts already gave. `x of the null's spread` on each agreement line shows by how much. The rule is conservative in one case: where the start batches' best scores already agree about as closely as the searches' final scores can, the searches have little left to gain, cannot halve that spread, and the scores read `differ` even when the searches found the same thing; the tightening shows it. Where the start batches' best scores are already equal (a fit of limits that every start satisfies, for example), the rule has nothing to compare: equal final scores read `agree`, and the tightening is not defined.
- **`vacuous: no parameter constrained, only the scores are judged`** means agreement was judged on scores alone.
- **`on a face of the search box: ...`** names each parameter whose best value lies within 0.01 of an end of its range in unit coordinates. The optimum may lie beyond the range.
- **`outside the region's bounding box: ...`** names each parameter whose best value lies outside the region's bounding box, in box widths. The real model and the emulator's region disagree there; it is recorded, not judged.

The bench does not say what to do after a disagreement. A benchmark with other `--seeds` is a new benchmark, and its runs are stored and reused like any other.

The parameter sets that ship with Mimic are in `bench/calibrations/`. [Its README](../calibrations/README.md) says how to use one, how the files are named, and what a file of a model *variant*, one with settings the package's shipped run file does not have, must record.

### The held-back check and the confirmation

`check` passes a statistic when its chi-squared per point is at most 1.5 and no point lies beyond 3 sigma. `confirm` re-runs the best point on another box and gives each column's difference in output units, in the larger noise sigma and in the fit's observational sigma. Large differences mean the spec's box is too small for those statistics.

### What a command launches

Only `run`, `adopt`, `benchmark`, `confirm`, `predict --confirm` and `plant run` start Mimic runs. Every round of runs prints, before its pool starts, `of N runs: X to run (or reduce from kept output), Y reused, Z skipped as failed`. There is no dry run.

| Command | Mimic runs |
|---|---|
| `run --set S` | At most the set's size; stored runs are reused. |
| `adopt` | At most `2 d + 1` (`d` the design's searched coordinates): 25 for 12 searched parameters, 27 with a SubSteps range. Every invocation runs them again. |
| `benchmark` | At most `3 x size x generations` in the swarms plus `3 x starts x min(polish-max-runs - 1 + 2 D + 4, polish-max-iterations x (2 D + 4))` in the polishes, `D` the searched parameters and `size` by default `ceil(10 + 2 sqrt(D))`; printed first. At the defaults with 12 searched parameters (size 17): 612 + 2,403 = 3,015. The polishes' run cap dominates, so `--starts` and `--polish-max-runs` move the bound far more than `D` does. |
| `confirm` | One. |
| `predict --confirm K` | At most `K`. |
| `plant run` | Per point one planted run and one benchmark's bound, printed before any Mimic run: 3,016 for the one point of `sage16-plant-rule.yaml` at the defaults. Plus one posterior per point. |

Mimic's own time per run depends on the model, the box and the machine. In one measured case, `sage16` on mini-Millennium tree files 0-3 at fixed SubSteps with eight workers on the development machine, 128 runs took 29 s. Time a small set of your own before paying for a design.

**The posterior's cost.** The sampler's work is linear in steps. In one measured case, the posterior of the shipped `sage16` fit definition (`sage16-fit-core.yaml`: 12 searched parameters and the inert coordinate, 52 walkers) converged on the development machine at 227,000 steps (largest `tau` about 2,000). The sampling took about 4.8 h, about 76 ms per step, and `region --posterior` about 4.9 h in all, the region of 131,072 points included. Converging needs about `100 x tau_max` steps, so the default cap of 300,000 steps covers `tau_max` up to 3,000. The whole chain is held in memory, so peak memory grows linearly with the steps.

### Sizing a design and a held-out set

The tool gives no rule for a design's size; the shipped specs use 1,280 and 256 (`sage16`, 12 parameters with `SubSteps` held at 10, beside a `pilot` set of 128 and a second design set and held-out set of 1,280 and 256, `design2` and `validation2`, for an emulator trained on both design sets and judged on a fresh held-out set), 2,560 and 512 (`sage16` and `sage26` on Millennium with `SubSteps` varied over `[1, 200]`, each beside a `pilot` set of 128), 1,280 and 256 (`sage16rate`, with the five sets of the `sage16` spec, and `sage26rate`, beside a `pilot` set of 128, both with `SubSteps` held at 10), 64 and 32 (`sage26` on mini-Millennium) and 32 and 16 (`sham`, 5 parameters), and the last two are checks of the bench, not calibrations. The floors the code applies are:

- **Calibration runs**: a column's variance scale needs at least 30 runs of the calibration set with a value, or it keeps 1 (`too_few_rows`).
- **Held-out runs**: a column needs at least 30 pairs for its sharpness clause, and a group 200 pairs, so a held-out set of under 30 rows cannot pass a criterion.
- **Usable columns**: `region` warns when fewer than three masked columns are usable, since a point matching one column can then pass.
- **Objects per bin**: before fitting, `emulate` lists every column finite in fewer than all training rows or with fewer than 10 objects in some row, with the count's minimum and median. Run a small pilot set and read this list before paying for the design: a bin holding a rare population needs a larger box or a coarser bin.
- **Confirmation runs**: `predict --confirm` needs at least about 20 runs for a rate's interval to mean anything.
- **`SubSteps` bins**: each bin needs its own 200 pairs from 30 runs, and the bins do not share the held-out runs equally, because each integer owns a whole cell of the log axis. For 256 held-out runs over `[1, 200]` with K of 4, the smallest bin expects about 56 runs, and four masked columns per fitted group, the minimum, give 200 pairs there from 50 runs with a value in every column. A spec's Sobol set fills each bin close to its share (at least 55 runs here, before any exclusion); a wave's hold-out draws each row's `SubSteps` independently, so its bin counts scatter by about 7 and all four bins reach 50 in about 65% of such hold-outs. Five or more columns per group, or about 320 held-out runs, leave a wave's hold-out a margin.

## The calibration spec

A calibration spec is one YAML file declaring what one calibration holds fixed and what it varies. A minimal one, which loads as written, reduces each run to one stellar mass function and compares it with nothing (a target is added under [Statistics and targets](#statistics-and-targets)):

```yaml
model: sage16
simulation: mini-millennium
template: models/sage16/input/sage16_mini-millennium.yaml
box: {first_file: 0, last_file: 3}
parameters: {from_metadata: true, overrides: []}
inert_control: {name: InertControl, range: [0.1, 10], scale: log}
statistics:
  - name: smf_z0
    kind: mass_function
    property: StellarMass
    snapshots: [63]
    bins: {edges: [9.0, 9.5, 10.0, 10.5, 11.0]}
design:
  seed: 1
  sets: [{name: design, size: 128}, {name: validation, size: 32}]
store: /path/to/store
```

The loader is strict: an unknown, missing, repeated or non-scalar key is refused, naming the dotted key at fault (for example `statistics[0].target.conversion.x.h_power`), with exit 1. Scalars follow the YAML 1.2 core schema: only `true` and `false` are booleans, and `yes`, `on` or a date stay strings. Nine specs are shipped under `specs/`:

| Spec | Model on simulation | Box | Searched | Design sets |
|---|---|---|---|---|
| `sage16-calibration.yaml` | `sage16` on `millennium` | files 0-7 of 0-511 | 12 parameters; `SubSteps` held at 10 | `design` 1280, `validation` 256, `pilot` 128, `design2` 1280, `validation2` 256 |
| `sage16-substeps-calibration.yaml` | `sage16` on `millennium` | files 0-7 of 0-511 | 12 parameters; `SubSteps` varied over `[1, 200]` (log) | `design` 2560, `validation` 512, `pilot` 128 |
| `sage16-corrected-calibration.yaml` | `sage16`, corrected, on `millennium` | files 0-7 of 0-511 | 12 parameters; `SubSteps` varied over `[1, 200]` (log) | `design` 2560, `validation` 512, `pilot` 128 |
| `sage16rate-calibration.yaml` | `sage16rate` on `millennium` | files 0-7 of 0-511 | 12 parameters; `SubSteps` held at 10 | `design` 1280, `validation` 256, `pilot` 128, `design2` 1280, `validation2` 256 |
| `sage26-calibration.yaml` | `sage26` on `mini-millennium` | files 0-7, the whole box | 15 parameters; `SubSteps` held at 10 | `design` 64, `validation` 32 |
| `sage26-millennium-calibration.yaml` | `sage26` on `millennium` | files 0-7 of 0-511 | 15 parameters; `SubSteps` varied over `[1, 200]` (log) | `design` 2560, `validation` 512, `pilot` 128 |
| `sage26-corrected-calibration.yaml` | `sage26`, corrected, on `millennium` | files 0-7 of 0-511 | 15 parameters; `SubSteps` varied over `[1, 200]` (log) | `design` 2560, `validation` 512, `pilot` 128 |
| `sage26rate-calibration.yaml` | `sage26rate` on `millennium` | files 0-7 of 0-511 | 15 parameters; `SubSteps` held at 10 | `design` 1280, `validation` 256, `pilot` 128 |
| `sham-calibration.yaml` | `sham` on `micro-uchuu-horizontal` | files 0-3, the whole box | 5 parameters; `SubSteps` held at 1 | `design` 32, `validation` 16 |

`sage26-calibration.yaml` and `sham-calibration.yaml` are checks that the bench works on other packages; each says in its header that no result from it is quoted. The specs that calibrate `sage26` are `sage26-millennium-calibration.yaml` and, for the corrected model, `sage26-corrected-calibration.yaml`.

The fits, check and plant rule shipped for each calibration, all under `specs/`:

| Spec | Fit against Baldry et al. (2008) | Fit against Driver et al. (2022) | Held-back check | Plant rule |
|---|---|---|---|---|
| `sage16-calibration.yaml` | `sage16-fit-core.yaml` | `sage16-fit-driver.yaml` | `sage16-check-heldback.yaml` | `sage16-plant-rule.yaml` |
| `sage16-substeps-calibration.yaml` | `sage16-fit-core.yaml` | `sage16-fit-driver.yaml` | `sage16-check-heldback.yaml` | `sage16-substeps-plant-rule.yaml` |
| `sage26-millennium-calibration.yaml` | `sage26-millennium-fit-core.yaml` | `sage26-millennium-fit-driver.yaml` | `sage26-millennium-check-heldback.yaml` | `sage26-millennium-plant-rule.yaml` |
| `sage16-corrected-calibration.yaml` | `sage16-fit-core.yaml` | `sage16-fit-driver.yaml` | `sage16-check-heldback.yaml` | none shipped |
| `sage16rate-calibration.yaml` | `sage16-fit-core.yaml` | `sage16-fit-driver.yaml` | `sage16-check-heldback.yaml` | none shipped |
| `sage26-corrected-calibration.yaml` | `sage26-millennium-fit-core.yaml` | `sage26-millennium-fit-driver.yaml` | `sage26-millennium-check-heldback.yaml` | none shipped |
| `sage26rate-calibration.yaml` | `sage26-millennium-fit-core.yaml` | `sage26-millennium-fit-driver.yaml` | `sage26-millennium-check-heldback.yaml` | none shipped |

A model's discrepancies are its own: the `sage26-millennium-` fits and check are the `sage16` ones in everything but their names and `sigma_disc` values, so the two models are judged alike, each with its own floor. The exception is the two rate specs, `sage16rate-calibration.yaml` and `sage26rate-calibration.yaml`, which borrow their parents' fits and checks: the partial-box offset in them was measured for the stepped parent and not for the rate model, and a user who wants a rate model's own must measure it. The two checks of the bench have one fit each, `sage26-fit-core.yaml` and `sham-fit.yaml`; `sage26-fit-core.yaml` carries `sage16`'s discrepancy and is not a fit for calibrating `sage26`.

**The `sage16` spec over a `SubSteps` range.** `sage16-substeps-calibration.yaml` is `sage16-calibration.yaml` with `SubSteps` an input over `[1, 200]` on a log scale and a larger design and held-out set. Its template states no `TimestepScheme`, so the fixed scheme is in force and `SubSteps` is the substep count. `sage16-fit-core.yaml`, `sage16-fit-driver.yaml` and `sage16-check-heldback.yaml` load against it with the identities they have against the held spec; their model discrepancies include a partial-box offset measured at `SubSteps` 10, carried unchanged over the range. The spec's comment states the chance that its held-out set meets the fits' false-exclusion limit. It is used in the order of [A calibration, start to finish](#a-calibration-start-to-finish) (`pilot`, then `design` and `validation`, then `emulate`), with these differences:

- A run's time grows with its substep count. Give the pilot a generous `--timeout-s` (default 900 s), and read its run times at the top of the range before setting the limit for the design.
- `region` is computed at one step count, `--substeps N`, by default the template's 10. Compute a region with its posterior at each step count of interest, then set them side by side with `trend` against a reference you declare beforehand:

  ```bash
  RANGE=bench/mimic-bench/specs/sage16-substeps-calibration.yaml
  bench region --spec "$RANGE" --fit "$FIT" --emulator <id> --substeps 1 --posterior    # again at 10 and 200
  bench trend --spec "$RANGE" --fit "$FIT" --region <region at 1> --region <region at 10> \
      --region <region at 200> --reference 10 --out "$WORK/trend-substeps"
  ```

- A wave takes its parameter region at one step count, the region's `--substeps`, while each of its rows draws its own `SubSteps` across the range. A wave from one region therefore takes only parameters that are non-implausible at that count, so propose waves from regions at several step counts, each wave with its own name and `--seed`, and train on them together (`--train design,<wave>,<wave>`). Size each `--holdout` as the `SubSteps` bins note under [Sizing a design and a held-out set](#sizing-a-design-and-a-held-out-set) says. `--previous` compares the volumes of regions at one step count only.
- Its plant rule is `sage16-substeps-plant-rule.yaml`, which plants one point at 1 substep and one at 200 (`points.numerics`); `sage16-plant-rule.yaml` declares none and is refused against this spec. The range rule has the same domain, distances and other bounds, but judges containment at 0.9974, since every searched parameter must pass at both points; its comment gives the chances.

**The `sage26` spec for calibration.** `sage26-millennium-calibration.yaml` runs `sage26` on Millennium tree files 0-7 with the statistics, box, `SubSteps` range and design set sizes of the `sage16` range spec, a null `store:`, the package's 15 searched parameters and its other 17 template parameters as switches. Its template, `specs/templates/sage26_millennium-fixed.yaml`, is the package's `sage26_millennium.yaml` with `TimestepScheme: fixed` in place of the dynamic scheme and its two clamps, so the shipped `sage26` configuration does not lie on the spec's axis. Its fits are `sage26-millennium-fit-core.yaml` and `sage26-millennium-fit-driver.yaml`, its check `sage26-millennium-check-heldback.yaml` and its plant rule `sage26-millennium-plant-rule.yaml`. Their model discrepancies include a partial-box offset measured for `sage26` at `SubSteps` 10 and carried unchanged over the range; at z = 2.25 and for the black hole-bulge relation that offset was not resolved above the counting noise and is entered as 0, which does not show that the two boxes agree. The spec is used as the `sage16` range spec is, above, with these files in place of the `sage16` ones.

**The rate specs.** `sage16rate-calibration.yaml` runs `sage16rate` with the statistics, box, seed and design sets of `sage16-calibration.yaml`, and `sage26rate-calibration.yaml` runs `sage26rate` with the statistics, box and seed of `sage26-millennium-calibration.yaml`, `SubSteps` held at 10 and the set sizes 1280, 256 and 128. Each takes its template, searched parameters and ranges from its own package and has no switches; `sage26rate` holds `FFBMaxMassLoading` at 4.0. In these packages `SubSteps` counts the segments between which events act, not the integrator's steps. The fits and check of the parent serve each, as the table above says, with the partial-box offset measured for the stepped parent carried unchanged: it was not measured for the rate model, and a user who wants the rate model's own must measure it. No plant rule is shipped for them.

**The corrected models.** `sage16-corrected-calibration.yaml` and `sage26-corrected-calibration.yaml` calibrate `sage16` and `sage26` with optional corrections switched on. Both packages have the parameter `PublishedRadioHeating`: at 1 the radio-mode heating radius follows the published equations (Croton et al. 2016, equations 16 to 20), measuring the heating against the full cooling and not against the cooling already reduced by the radius, and in `sage26` (SAGE26 Paper I, equations 19, 20 and 23) reducing the radiative cooling only, so that the cold streams flow whatever the heating. `sage26` is also run with `FFBMaxMassLoading: 4.0`, a limit on the supernova mass loading of a feedback-free burst. That limit is an addition to the published model, not a correction of it; its source is Li et al. (2024, equations 23 to 25). The package READMEs ([`sage16`](../../models/sage16/README.md), [`sage26`](../../models/sage26/README.md)) give the equations.

Each spec is its original (the `sage16` range spec, and `sage26-millennium-calibration.yaml`) with three differences: its template (`specs/templates/sage16_millennium-corrected.yaml` or `sage26_millennium-corrected.yaml`), the new parameters among `switches`, and the range of `RadioModeEfficiency`, which runs on a log scale from the package's lower end to five times its upper end: 0.0016 to 2.0 for `sage16` and 0.001168 to 1.46 for `sage26`. Under sustained heating the same efficiency suppresses less cooling when the heating is measured against the full cooling. The original specs' fits and checks load against the new ones with the identities they have against the originals. Their model discrepancies include a partial-box offset measured without these parameters, carried unchanged. The parameters are read at run time, so the executable is the one the original spec uses; `sage16` and `sage26` need different executables in any case. Each spec needs a store of its own: its design sets have the names of the original's (`design`, `validation`, `pilot`) and, with another range of `RadioModeEfficiency`, other rows, and a store refuses a set whose stored design differs from the one the spec builds.

Near the top of the range a `sage26` run overruns the default limit of 900 s, and a run on the whole Millennium box (`confirm`) does so at 10 substeps already. Every command that starts Mimic runs takes `--timeout-s`. Give the pilot a generous one, then size the rest from its run times: `run` for the design, the held-out set and every wave, `adopt`, `confirm`, `predict --confirm`, `benchmark` and `plant run`, whose rule plants a point at 200 substeps and which passes its limit to the benchmark it runs. For example, on the development machine the shipped point took about 1,420 s at 200 substeps, and the longest of the 128 pilot runs, at eight workers, about 1,580 s; whole-box runs at 10 substeps, three at once, took just under 2 hours each.

The top-level keys, all required but `substeps`, `switches` and `extensions`:

| Key | What it declares |
|---|---|
| `model`, `simulation` | The package names under `models/` and `simulations/`. The template's `model.name` and `simulation.name` must be these. |
| `template` | The run-file template, relative to the repository root. Every value the bench does not set is written to each run file as the template writes it. |
| `box` | `{first_file, last_file}`: the tree files run, within the simulation's file range. The volume is `BoxSize^3 x n_files / total_files` in (Mpc/h)^3. A `horizontal_hdf5` spec must use the whole file range, since its reader reads every snapshot file. |
| `substeps` | Optional. `{fixed: N}` (a constant design column) or `{range: [low, high], scale: log}` (integers drawn in log10 and rounded; the emulator sees `u_SubSteps`). Without it `SubSteps` is held at the template's value and the design has no SubSteps column. |
| `parameters` | `{from_metadata: true, overrides: [...]}`. The searched parameters are the package's [parameter ranges](#parameter-ranges). An override `{name, range?, scale?}` replaces a searched parameter's range, scale or both, leaving the template's value inside. An override `{name, searched: false}` holds it at the template's value for this spec (no `range` or `scale` with it). |
| `inert_control` | `{name, range: [low, high], scale}`: a design coordinate written to no run file, so any response the emulator finds to it measures the emulator, not the model. Its name must not be a template parameter. |
| `switches` | Optional. `{<modules.parameters key>: <the template's value>, ...}`: settings held fixed that the parameter ranges do not list. With `switches`, every template `modules.parameters` key must be a ranges entry or a switch. |
| `extensions` | Optional. Extension files, relative to the repository root (see [Extension files](#extension-files)). |
| `statistics` | What each run is reduced to and what each is compared with (see [Statistics and targets](#statistics-and-targets)). |
| `design` | `{seed, sets: [{name, size}, ...]}`: the integer seed and the design sets. A set's name is one path component: an ASCII letter or digit, then at most 63 letters, digits, `.`, `_` or `-`. A set's rows are drawn with the seed plus the set's position in `sets`, so add a new set at the end: inserting or reordering sets changes their rows. |
| `store` | The run store's directory, absolute or relative to the spec file, or null (`~`) for no default store; `--store` or `MIMIC_BENCH_STORE` replaces it, and a null `store` needs one of them (but for `plant points`, which uses no store). The key is always present. |

Holding a parameter changes the design, the training identity and the region for that spec. Rows whose held parameter sits at the template's value keep their run keys, so stored runs are reused. Nothing is held silently: `run` first prints every key held at the template's value with its value and why.

**Studying the time step.** The template's numerics settings (`TimestepScheme`, `MinDynamicSubsteps`, `MaxDynamicSubsteps` and each `modules.rate_integration` key it states) are held at its values and listed with the other held keys; no spec key sets them. Under `TimestepScheme: fixed`, Mimic's default when the template states no scheme, `SubSteps` is the substep count of every snapshot interval. Under `dynamic` it is a resolution per dynamical time, and the count is clamped to `[MinDynamicSubsteps, MaxDynamicSubsteps]`, so a `SubSteps` axis on a dynamic template moves the count only inside the clamp. A study of the count therefore uses a template that states `TimestepScheme: fixed`, one template per numerics setting (`specs/templates/sage26_millennium-fixed.yaml` is one); a dynamic package's shipped point does not lie on that axis.

**Declare every statistic before paying for the design.** Each run writes the union of the statistics' snapshots, so a statistic at a new snapshot changes every run key; any other change to a statistic's model-side definition (its kind, property, selection or bin edges in model coordinates) re-reduces the runs whose output was kept and re-runs the rest. A statistic declared at the start without a target costs nothing extra and is still emulated, so declare then what you may want predicted or checked later. Once analyses exist that you will report, the spec file's bytes are fixed too, comments included: `report` refuses outputs made under other bytes.

A **design set** is a scrambled Sobol sample over the searched parameters in metadata order, `log10 SubSteps` when SubSteps is a range, and the inert control. A unit coordinate maps to a parameter's range linearly in its scale. The design's columns are listed in [REFERENCE.md](REFERENCE.md#design-sets).

## Parameter ranges

The searched parameters come from the model package: `models/<model>/parameter_ranges.yaml` lists, for each run-file parameter the bench may vary, its range, its scale and whether it is searched. `sage16`, `sage16rate`, `sage26`, `sage26rate` and `sham` ship one. Each entry holds exactly these keys, in this order:

```yaml
parameters:
  - name: SfrEfficiency                  # a key under the template's modules.parameters
    description: Star formation efficiency
    range: [0.01, 0.25]                  # two finite numbers, low < high
    scale: log                           # log (low > 0) or linear
    searched: true                       # false holds it at the template's value
    reason: why it is searched, or why it is held
```

A parameter's default is the template's value, which must be a number inside its closed range. The reader (`mimic_bench.metadata`) refuses a missing, extra or out-of-order key, a name the template does not carry, a repeated name, a bad range or scale, and an empty `description` or `reason`, naming the file, the entry and the key (exit 1). `report` prints each searched parameter's description and reason.

## Statistics and targets

Each entry of `statistics` names a `kind`, the kind's own keys, and optionally a `target`, `held_back` and `select`. A held-back statistic is reduced and emulated like any other, but no fit definition may use it, so it stays an independent check. A statistic without a target is reduced, with its bin edges declared in model coordinates, and compared with nothing.

**The built-in statistic kinds**, all keys required:

| Kind | Keys | Columns and values |
|---|---|---|
| `mass_function` | `property` (a mass), `snapshots` (exactly one), `bins: {edges}` in log10 | One per bin: log10 phi, phi in comoving h-free Mpc^-3 dex^-1, over galaxies of positive mass. |
| `binned_median` | `x_property`, `y_property`, `snapshots` (exactly one), `bins: {edges}` in log10 of x, `min_count` (>= 1) | One per bin: the median of log10 y over galaxies with both properties positive (no value below `min_count`). |
| `density` | `property`, `snapshots` (one or more) | One per snapshot: log10 of the sum of the property over the galaxies reduced, over the comoving h-free volume. |

Every galaxy of a snapshot is reduced (central, satellite and orphan alike) unless the statistic declares a `select`. Properties arrive in h-free units: Mimic's four mass labels are converted to Msun at the run's own `Hubble_h`, and `Msun/yr` is taken as it is; any other unit label is refused unless the kind converts it itself. The volume is the spec's volume divided by `hubble_h` cubed. Bins are `[lo, hi)`, the last closed.

**Selections.** `select` reduces a statistic over a subset of galaxies, with no extension file: a non-empty list of clauses, all of which a galaxy must satisfy.

- `{property: P, in: [v, ...]}`: P equals one of the values, for example `{property: Type, in: [0]}` for centrals only.
- `{property: P, above: x}` or `{property: P, below: x}`: P is strictly above or below `x`.
- `{ratio: [P, Q], above: x}` or `{ratio: [P, Q], below: x}`: P over Q is strictly above or below `x`; a galaxy whose Q is not positive fails.

A selection property is converted as any property is and may also be labelled `dimensionless`, `none`, `km/s` or `particles` (taken as written). A threshold is in those units: `{ratio: [StarFormationRate, StellarMass], below: 1.0e-11}`, a quiescent selection, is in 1/yr. The kind receives only the selected galaxies, but the volume stays the box's: a selected mass function is the selected counts over the whole box. A number density of a selection is a one-bin `mass_function` with `select`: its value is log10 of the count over the volume and the bin's width in dex, so a bin one dex wide gives the number density in Mpc^-3. The clauses are part of the reducer-set identity, so adding or changing a selection changes it for every statistic of the spec: declare selections before design runs are paid for.

**The built-in target kinds**:

- **`table`** (the default) reads `observations/<table>.csv` and its YAML sidecar. It names the table's columns by role: `x` (the bin coordinate) and `y`; `err`, or `err_low` and `err_high`; optionally `label_column` and `label` to select one sample; `comparison_window: [z_low, z_high]`, which must hold every snapshot's redshift; for a `density` statistic, `matches: [{snapshot, rows, window?}, ...]`, the table rows matched to each snapshot (rows count from 0, the first data row); and `columns:` for further columns an error model reads. Each converted role takes a `conversion` with a witness (below).
- **`analytic`** (`{kind: analytic, function, params, label, note}`) compares a statistic with a target function an extension file registers. `specs/sham-calibration.yaml` uses `double_schechter`, registered by `specs/extensions/double_schechter.py`.
- **`model_run`** (`{kind: model_run, run, store?}`) compares a statistic with a stored run's own values: `run` is a run key and `store` the run store holding it (the spec's own when absent). `plant build` writes planted specs with this kind.

**Conversions and witnesses.** A table target's `conversion` gives one entry per role: `{function, h_power, table_h?, imf_shift_dex?, note?}` with `function` one of `convert_log_mass`, `convert_density` or `convert_log_density`, or `{function: none, note, scale}`. Every converted column carries a witness, `{row, column, expected}`: a table cell whose converted value the loader recomputes and refuses unless it agrees. `specs/sage16-calibration.yaml` shows each form, and [REFERENCE.md](REFERENCE.md#targets-and-conversions) gives the full rules.

## Fit and check definitions

A **fit definition** says, for one spec, which statistics a calibration fits, which of their columns, how each column's observational error is made and how much each statistic counts. This one loads against `specs/sage16-calibration.yaml`:

```yaml
name: my-fit
statistics:
  - name: smf_z0                  # a spec statistic with a target, not held back
    weight: 1                     # > 0
    sigma_disc: 0.05              # >= 0, the model discrepancy, in the statistic's output space
    error_model: {kind: table_linear, column: sigma_phi}
    mask: {centres: [9.25, 9.75, 10.25, 10.75]}
    sense: upper                  # optional: upper or lower makes the target a limit
implausibility_cut: 3
validation:                       # optional; every key but the last two required
  coverage_min: 0.88
  false_exclusion_max: 0.05
  sharpness_max: 1.3
  min_runs: 200
  sharpness_min: 0.7              # optional, below sharpness_max
  substeps_bins: 4                # optional, an integer from 2
wave_stop_change: 0.1             # optional
```

The example's `coverage_min`, `false_exclusion_max`, `sharpness_max` and `min_runs` are starting values for about 34 masked columns and 256 held-out runs (see [The validation verdict](#the-validation-verdict)); judge them for your own statistics, with `false_exclusion_max` above the target fraction at the held-out size (see [The validation verdict](#the-validation-verdict)). `substeps_bins: K` also judges the validation in K bins of `u_SubSteps` (see [The validation verdict](#the-validation-verdict)). Against a spec with a `SubSteps` range, a K that leaves a bin no integer of the range to run is refused: over `[1, 200]` the integer 2 already lies at `u = 0.13`, so 16 bins leave `[0.0625, 0.125)` empty. Against a spec that holds `SubSteps` the key is accepted and not applied, so one fit definition serves a range spec and the fixed-`SubSteps` specs that cross-check it. `wave_stop_change` is the relative change of the region's volume below which another wave is not needed. Each optional key enters the fit's identity only when declared. `specs/sage16-fit-core.yaml` (the z = 0 stellar mass function against Baldry et al. 2008) and `specs/sage16-fit-driver.yaml` (the same model galaxies against Driver et al. 2022, a second fit for `rescore` and `compare`), and their `sage26` counterparts `specs/sage26-millennium-fit-core.yaml` and `specs/sage26-millennium-fit-driver.yaml`, declare both, with the starting values of `coverage_min`, `sharpness_max` and `min_runs` above, a `false_exclusion_max` of 0.075 (each fit's comment says why), no `sharpness_min`, and `substeps_bins: 4`; `sage26-fit-core.yaml` and `sham-fit.yaml`, checks of the bench, declare neither.

`mask` names the columns used: by label (a bin's `"[lo, hi)"` of its declared edges, a snapshot's `"snapNNN"`), by declared bin centre, or by snapshot. Each masked column's target value and sigma must be finite. The loader refuses an error model the target cannot serve.

`sense` makes a target a limit: `upper` says the model must not exceed it, `lower` that it must not fall below it. A limit counts only on its wrong side, in scores, consistency labels, checks and the region's implausibility. A count-floored empty bin satisfies an `upper` limit. The posterior uses a censored term for a limit, `w ln Phi(d)`, with `d` the standardised distance from the target on the satisfied side. Validation stays two-sided, since it measures the emulator at a run's own point.

A **check definition** has the same format for held-back statistics only, with no `weight`, `implausibility_cut`, `validation` or `wave_stop_change`. It is never an objective: nothing that scores or searches accepts one. Each matched table row is its own point, except that a table of objects gives one point per bin. Shipped: `specs/sage16-check-heldback.yaml` and `specs/sage26-millennium-check-heldback.yaml`.

**The built-in error models**, their keys all required:

| Error model | Keys | Sigma per column |
|---|---|---|
| `table_linear` | `column` | A linear table error, converted as its column declares; in a log10 output space `sigma / (value ln 10)`. |
| `table_log` | `column` | A log10 table error, as the table gives it. |
| `table_log_asymmetric` | `low`, `high` | The larger of two log10 error magnitudes. |
| `table_sum` | `columns` | The plain sum of log10 error components the table states are summable. |
| `bootstrap_median` | `n_boot`, `seed` | For a table of objects: the standard deviation of `n_boot` bootstrap medians per bin. |
| `assumed` | `sigma`, `label` | One declared sigma for every column, labelled assumed in every report. Serves `analytic` and `model_run` targets. |
| `column_sigmas` | `sigmas`, `label` | One declared sigma per column label; a masked column with no entry is refused. Serves `analytic` and `model_run` targets. |

A fit's identity hashes the loaded definition, every masked column's observed value, sigma and provenance, the tables read and the fit code. What changes it is in [What invalidates what](#what-invalidates-what).

## The run store

The run store holds one verified, reduced Mimic run per physical run key, reused by every command that needs it. A command reuses a verified run when the store holds the required reduction or can reproduce it from kept output.

**The run key** is a SHA-256 of what makes a run: the model, simulation and box, `SubSteps`, every `modules.parameters` value, the whole run file's hash, the store's executable and the hash of the tree files and scale-factor list. The inert control is not in it, so design rows that differ only there share one run. **Run-time inputs** that the key does not hash (the simulation's `simulation_info.yaml` and the model package's data files, such as `sage16`'s cooling tables) are recorded with each new attempt and compared with the current ones.

**Verification.** Mimic accepts a misspelled run-file key, so a run is trusted only from what it recorded: its exit status, the run-file MD5 in its completion marker, `RunProperties` (model, simulation, files, SubSteps and parameters) and a group for every snapshot. The tree files, executable, template and run-time inputs are checked before, during and after a command; a change stops it (exit 2).

**Reduction.** A verified run is reduced under the spec's reducer set (the statistics' model-side definitions and the reduction code). One run may hold reductions under several reducer sets.

**Reuse.** For each key a command needs:

- a run whose latest attempt passed and holds a reduction under the requested reducer set is reused;
- a run whose raw output was kept is reduced again from it under a new reducer set, with no new run;
- a verified run without the requested reduction and no kept output is re-run as a new attempt;
- a key whose latest attempt failed is reported, skipped and counted, and `run` exits 2; `--retry-failed` re-runs it;
- an `unverified` or `interrupted` attempt is re-run, and a key with no record is run;
- a key with a passed attempt recorded under other run-time inputs is refused and stops the command before any run: restore the file, or use a new store;
- a run record that cannot be read is reported and left unchanged: archive it by hand to run the key again.

[REFERENCE.md](REFERENCE.md#reuse-in-full) gives each rule's edge cases.

**Keep.** Raw output is deleted once a run is reduced, unless its row is marked `keep`. `run --keep N` marks the set's first N rows; kept output lets a new reducer set re-reduce without a run.

**Layout.** Runs live under `runs/<key>/` (`run.yaml`, `mimic.log`, `record.json`, `reductions/`), designs under `designs/`, and each analysis under its own directory: `emulators/<id>/` (with validations and sensitivity analyses), `regions/<dir>/` (with posteriors and predictions), `benchmarks/<dir>/` (with confirmations), `checks/<dir>/` and `rescores/<fit id>/`. [REFERENCE.md](REFERENCE.md#store-layout) has the full layout.

**The manifest**, `manifest.sha256`, lists every file under `runs/` and `designs/` in the format `shasum -a 256 -c` reads. The analyses' directories are outside it; each analysis file records the SHA-256 of the files it rests on instead. Verify the runs by hand with `cd <store> && shasum -a 256 -c manifest.sha256`. It is not verified when a command starts; after a hand edit or a killed command, remove it and the next command that writes to the store rebuilds it.

**The lock.** A writing command holds `<store>/.lock` and removes it when it ends. A locked store refuses a command (exit 1). `report`, `compare` and `trend` read without the lock, so they work while another command runs and on a read-only store. A lock left by a crash or SIGKILL is never removed by the bench: check that no command is running, end any `./mimic` the killed command started (each run is in its own process group and outlives the command), then remove the lock by hand.

**The lineage.** `<store>/lineage.json` lists the binaries whose runs the store treats as one executable: the origin, and each rebuild `adopt` admitted. Every run key carries the origin's SHA-256, whichever member ran it. A binary the lineage does not list is refused before any run by `run`, `benchmark`, `confirm`, `predict --confirm` and `plant run`, naming `adopt`.

**Proposed sets.** Besides the spec's Sobol sets, the store holds proposed sets: rows an analysis chose (a `region` wave, a `benchmark` generation, a `confirm` run `cf-<h>`, a `predict --confirm` set `pr-<h>`, a planted point `plant-p<N>`). Each is stored once and never overwritten.

**Design mappings.** How a unit coordinate becomes a value is versioned, and each design records its mapping. New sets take mapping 2, which maps a log-scale coordinate the same on every platform and gives the two end integers of a SubSteps range full cells. A stored design keeps its own mapping and its run keys. Sharing one store across platforms requires the output to be shown the same on both platforms, which has not been shown, so a store is shared between machines of one platform only.

## Commands

Every command takes `--spec` and reports a refusal as `error: <message>` on stderr; a command that writes prints where it wrote (`posterior-agree` writes nothing). `<command> --help` lists every option with its default. Each section below gives the synopsis, what the command is for, its limits, what it writes and its exceptions to the [exit statuses](#exit-statuses). The full refusal list of each command is in [REFERENCE.md](REFERENCE.md#refusals-by-command).

### run

```text
run --spec S --set NAME [--workers 8] [--timeout-s 900] [--keep N] [--retry-failed]
```

Makes every row of a design set (one of the spec's, or a stored proposed set) a verified run reduced under the spec's reducer set, starting `./mimic` only for what the store lacks. It prints the held-fixed keys first, the forecast line before the pool starts, and the counts at the end. SIGINT, SIGTERM or SIGHUP stops it cleanly: no new run starts, running Mimic process groups are terminated, and what is finished is recorded.

**Limits.** The store can name the tree files of `lhalo_binary` and `horizontal_hdf5` runs only; any other tree type is refused before any run.

**Exceptions.** A binary the lineage does not list, and a key with a passed attempt under other run-time inputs, exit 2 before any run.

### adopt

```text
adopt --spec S [--workers 8] [--timeout-s 900]
```

Admits the `./mimic` on disk (a rebuild) to the store's lineage once it reproduces stored runs exactly, so the store's runs, regions, benchmarks and rescores stay valid across the rebuild. It takes its evidence from the spec's **first** design set: of the rows whose stored run is reusable, the lowest and highest on each axis and the row nearest the centre. It runs them in a fresh trial store under `<store>/adoptions/`, its lines prefixed `trial store:`, and compares each row's stored statistics with the new ones, value for value. Whatever the outcome it prints, per statistic, the values compared, the finite values and the largest absolute difference.

**Limits.** The evidence shows that the rebuild reproduces what the spec's statistics retain at a few points on this platform, not that its whole output is the same. No tolerance is applied. A changed tree file or scale-factor list is never adopted: those change the inputs' hash and are meant to give new runs. Every invocation makes a new trial and re-runs its evidence.

**Exceptions.** An output that differs exits 1, naming the statistic, the field and both values: the rebuild's runs need a new store.

### emulate

```text
emulate --spec S --train SET[,SET] [--restarts 1] [--seed 0] [--workers 1] [--calibrate-set SET]
        [--min-finite-fraction 0.95] [--floor-empty] [--validate SET --fit F]
emulate --spec S --emulator ID --validate SET --fit F
```

The first form fits the multi-output emulator to the store's runs of the named sets: one Gaussian process per supported column (finite in at least `--min-finite-fraction` of the rows and not constant), with a fitted noise nugget, each training run's own noise variance, and a variance scale per column fitted on the calibration set (by default the last training set) from leave-one-run-out residuals. It saves `<store>/emulators/<id>/` and prints the id, the supported and unsupported columns, the count read-out and the variance scales. `--floor-empty` trains empty mass-function bins as count-floored upper bounds; it changes the training identity.

With `--validate SET --fit F`, or in the second form for a stored emulator, it validates the emulator on a held-out set and writes `<store>/emulators/<id>/validation/<fit identity>/<set>.json`, replacing an earlier validation of that set under the same fit. The verdict and its floors are under [The validation verdict](#the-validation-verdict).

**Limits.** The variance scale is one number per column, fitted on the calibration set's runs: when that set is a focused wave, the variance is calibrated for that region and may be too small far from it. An emulator is exact to the bytes of its fit, so the same data refitted elsewhere may give another id. A held-out set must not share a run with the training sets, and its runs must come from the same executable, tree files and scale-factor list as the training runs.

**Exceptions.** Every validation verdict exits 0. A refused validation of a newly fitted emulator leaves it saved, and the message names its id.

### sensitivity

```text
sensitivity --spec S --emulator ID [--substeps N] [--n 4096] [--draws 100] [--seed 0]
```

Per supported column, over the searched box with SubSteps conditioned at one value: the first-order and total Sobol indices of the emulator mean, each input's main-effect curve and its classification (moves it at a total index of 0.05 or more; acts only together; rising, falling, flat or non-monotonic), and each index's spread over posterior draws of the emulator. An input whose total index is below 0.01 in every supported column is inert. It writes `sensitivity-ss<SubSteps>-<hash>.json` and a Markdown table per statistic beside it in the emulator's directory, and prints the inert inputs and one line per validation record of the emulator.

**Limits.** It describes the emulator, not the model, and it is conditioned at one SubSteps value. It lists the validation records but never refuses on them.

### region

```text
region --spec S --fit F --emulator ID [--n 131072] [--seed 0] [--substeps N] [--inert 0.5]
       [--previous <region.json>] [--propose-wave NAME --runs N --holdout N]
       [--posterior [--walkers N] [--ess 1000] [--min-draws 200000] [--max-steps 300000]
                    [--posterior-seed 0] [--truth FILE]] [--allow-unvalidated]
```

Evaluates, on a scrambled Sobol sample of `--n` points, the implausibility of every usable masked column:

```text
I_k = |E_k - z_k| / sqrt(var_emu_k + nugget_k + V_k + sigma_obs_k^2 + sigma_disc_k^2)
```

with `V_k` the noise variance of the nearest training run. A point is non-implausible when its second-largest `I_k` is below the fit's `implausibility_cut`. It writes `<store>/regions/<fit id>-<emulator id>-ss<SubSteps>-<settings hash>/` and prints the volume fraction with its 95% interval, the columns, each parameter's non-implausible range, the shipped point's verdict, the best attainable point when the region is empty and, with `--previous`, the volume change.

`--propose-wave NAME --runs N --holdout N` stores the proposed sets `NAME` and `NAME-holdout`, drawn from the non-implausible sample. `--posterior` also samples the posterior inside the region (a Gaussian likelihood with the implausibility's variances; a flat prior on the region, the whole box when it is empty) with an ensemble sampler using the differential-evolution move, and writes `posterior.json` and `posterior-draws.npz`. In the burn-in only, up to step 5,000 or the step limit's burn-in if that is smaller, the move's step is adapted every 50 steps toward an acceptance fraction of 0.2, never above the full step, then frozen, and a walker whose mean log p over a chunk falls more than `sqrt(D / 2)` below the median of the walkers' chunk means, or that accepts nothing in it, is moved onto a copy of a walker drawn uniformly from those not so flagged (none is reset, with a warning, when half the walkers or more are flagged). The chain stops only when its retained steps begin at least five `tau` after the last reset or step-size update, so every retained draw comes from one fixed kernel. A reset does not mean the walker was stuck: walkers that mix normally fall that far below in some chunks too. The resets' bias is stated once, in `posterior.json`'s `convergence.resets.note`: they can empty a real mode the move cannot cross back into, and the split R-hat does not show it. After sampling, a mode-loss check measures each reset walker's position before the copy against the retained draws and flags a reset after the first chunk that the retained chain never comes near; it reports and does not gate, and cannot see a mode emptied in the first chunk. The posterior also samples the inert coordinate, so its width shows how much the emulator responds to an input no run file carries. `--truth FILE` records where a planted truth falls in the chain in `posterior.json`; the progress log never prints it (`plant score` writes its placement).

**Limits.** A written region is never replaced and cannot be extended; the directory's settings hash covers `--n`, `--seed`, `--substeps` and `--inert` (see [REFERENCE.md](REFERENCE.md#regionjson-and-regionnpz)), so a new region needs one of those changed, and `--propose-wave` must be given in the call that writes the region. The volume's interval is the sampling error for this emulator only, not the emulator's own uncertainty. With fewer than three usable columns it warns that a point matching one column can pass. Give each wave's region a new `--seed`, since the same seed draws the same points. When the fit declares a validation criterion, the emulator needs a passing validation under that fit, unless `--allow-unvalidated` (which is recorded).

**Exceptions.** A posterior that does not converge exits 0, its shortfall printed and recorded. A non-finite predicted mean or total variance is an internal failure (exit 2).

### benchmark

```text
benchmark --spec S --fit F --emulator ID --region DIR [--seeds 1,2,3] [--size N]
          [--generations 12] [--starts 3] [--start-separation 1] [--polish-max-iterations 40]
          [--polish-max-runs 240] [--workers 8] [--timeout-s 900] [--score-null-fraction 0.5]
          [--width-threshold 0.70] [--r-threshold 0.5] [--allow-unvalidated]
```

Runs three searches with distinct seeds on the real model over the whole unit cube of the searched parameters. Each is a particle swarm started from the posterior's draws, followed by trust-region polishes of several of its own points; every evaluation is a stored Mimic run, scored as

```text
score = sum_s w_s sum_{k in mask(s)} (y_k - z_k)^2 / (sigma_obs_k^2 + sigma_disc_s^2 + V_k)
```

An empty mass-function bin is scored at its count floored at 1; any other column without a value scores `+inf`. The best run of all is labelled consistent or outside by the fit's cut, and the searches' agreement is judged against their own start batches (see [The benchmark's verdict](#the-benchmarks-verdict)). It writes `<store>/benchmarks/<fit id>-<settings hash>/benchmark.json`.

**Limits.** A search may leave the region and its bounding box. A parameter is judged in the agreement only when the posterior constrains it (its 90% width at most `--width-threshold` of its range). The posterior's convergence is recorded, not enforced. The benchmark refuses an emulator whose training runs were made under other tree files or scale-factor list than the current ones, before any run. After a rebuild or changed tree files, the same `--seeds` reuse the stored sets and stop where a batch diverges, so such a benchmark needs new `--seeds`; after a change to the reducer set or the scoring code, refit the emulator and recompute the region with its posterior, since new seeds alone would reuse the stale region. An edit to a run-time input file between rounds stops the benchmark before the next round runs. A run that timed out counts as failed, and a rerun reuses that failure whatever `--timeout-s` it is given, so a benchmark that lost runs to the limit also needs new `--seeds`. A rerun with the same settings makes no run and reports `unchanged (already written)`; one whose content would differ in anything but provenance is refused (exit 1). [REFERENCE.md](REFERENCE.md#benchmarkjson) lists what is compared.

**Exceptions.** A failed run exits 2 but still writes `benchmark.json`, listing it. A non-positive `--timeout-s` or a binary the lineage does not list exits 2 before anything is stored.

### check

```text
check --spec S --check C (--run KEY | --benchmark <benchmark.json>)
```

Compares one stored run, named by its key or as a benchmark's best run, with a check definition's held-back statistics: per point the residual and its chi-squared, per statistic the chi-squared per point and the points beyond 3 sigma, against the limits 1.5 and 3. It writes `<store>/checks/<check id>-<run key>/check.json`, never replaced; a rerun with the same content writes nothing.

**Limits.** It judges one run, not the region. A run recorded under other run-time inputs is refused.

### confirm

```text
confirm --spec S [--fit F] --benchmark <benchmark.json> --box FIRST,LAST [--timeout-s 900]
```

Re-runs a benchmark's best point on another box of tree files and compares it, column by column, with its run on the spec's box. Each difference is given in output units, in the larger noise sigma and in the fit's observational sigma; both runs are scored under the fit (by default the fit the benchmark records). It writes `confirm-<h>.json` beside the benchmark, never replaced.

**Limits.** The box must be within the simulation's files and differ from the spec's. A `horizontal_hdf5` spec runs the whole file range, so it has no other box to confirm on. It gives no consistent or outside label for the second box.

### rescore

```text
rescore --spec S --fit F2 --emulator ID [--n 131072] [--seed 0] [--substeps N]
        [--allow-unvalidated]
```

Answers the benchmark's question again for a second fit definition with no new Mimic run: it recomputes F2's region in memory, scores every stored run compatible with F2 (every run-key field but the searched values as the spec gives them now, and a reduction under the spec's reducer set), counts the incompatible runs by reason, and labels the best candidate by F2's consistency rule. It writes `<store>/rescores/<fit id>/rescore.json`, which a rerun replaces.

**Limits.** Its candidates are only the runs already stored, so its best is the best of what earlier commands happened to run. It reads every stored run. A validation under another fit does not count: validate the emulator under F2 first.

### report

```text
report --spec S --fit F --out DIR [--sensitivity FILE] [--region DIR] [--benchmark FILE]
       [--check FILE] [--confirm FILE] [--width-threshold 0.70]
```

Writes up the stored outputs with no emulator fit and no Mimic run: `report.md`, `report.json` and `figures/*.png` under `--out`. It holds the parameter table (with each parameter's description and reason, intervals, non-implausible range, constrained and degenerate flags, and the convergence line above it), a sensitivity summary of one row per parameter (listed with the modules that declare it) and one column per statistic, the region, the benchmark with its agreement and verdict, the check and the confirmation. Every number carries the tag of the file it came from.

**Limits.** It reads no `predict`, `compare` or `trend` output. Every input must belong to the spec and fit given, and to each other. `--out` must not exist and may not lie inside the store under any spelling. `--width-threshold` decides which parameters the table calls constrained.

### compare

```text
compare --spec S --fit F --a-region DIR --b-region DIR --out DIR [--b-spec S2] [--b-fit F2]
        [--b-store PATH] [--a-benchmark FILE --b-benchmark FILE] [--a-check FILE --b-check FILE]
        [--a-confirm FILE --b-confirm FILE] [--correspondence FILE]
```

Sets two calibrations' stored outputs side by side and reports each difference with its noise reference, never a verdict, with no emulator fit and no Mimic run. Side A is read with `--spec`, `--fit` and the top-level store; side B with `--b-spec` and `--b-fit` (each A's when not given) and its own store: `--b-store` when given, else the top-level `--store` or `MIMIC_BENCH_STORE` when one is set, else the `store:` of B's spec. Each side is a region written by `region --posterior` and, for both sides or neither, a benchmark, a check and a confirmation.

**Limits: what the two sides must share, and what is withheld.**

- **Refused** unless both posteriors record the same interval levels, and, when the two sides have the same coordinates (below), unless their regions use the same pair grid; and for a correspondence file that is not as described below.
- **Paired**: within one model (both specs name the same `model`), each parameter searched on both sides pairs with itself. Across two models a name is not trusted: only the pairs a correspondence file declares are made, so two models with no file compare no parameter, and each parameter both search is listed as `different models: no declared correspondence`. A correspondence file may also rename a pair within one model; every other name still pairs with itself, and a parameter the file names on the other side only is listed as `named by the correspondence on the other side`.
- **Compared**: each pair whose two parameters have the same scale and range (posterior intervals, Wasserstein-1 distance of the draws beside each side's split-half distance, best-point shifts and faces), each side looked up by its own name. Intervals and draws are compared in unit coordinates, so a pair of another scale or range is listed as `scale or range differ` with both names, not compared; nothing transforms one parameter into another. Every searched parameter in no compared pair is listed with each side's own summary and the reason.
- **Withheld unless the two sides have the same coordinates**, every searched parameter of each side in a compared pair and A's i-th paired with B's i-th: the projected region shapes, the paired volume and the best-point distance.
- **Withheld unless the two fit definitions are of one identity** (and the score rules agree): the score, check and confirmation differences. Each side's values are still shown.
- **Paired volumes** need regions of the same `--n` and `--seed`; otherwise the output says `unpaired` and why.

**The correspondence file** is YAML: a mapping with the one key `pairs`, a non-empty list of entries, each with exactly the keys `a` (a parameter searched on side A), `b` (one searched on side B) and `reason` (why they are the same quantity), all non-empty strings; no name may appear twice among the `a`s or among the `b`s:

```yaml
pairs:
  - {a: <A's name>, b: <B's name>, reason: <why the two are the same quantity>}
```

Each declared pair is shown in `compare.md` with its reason, and the file's path and SHA-256 are recorded in `compare.json`. The file is the only place a pairing of two models is decided: the bench does not infer one from the parameters' descriptions.

A pair of parameters' region shape is judged against its null only when both sides average at least 5 points per occupied cell; "above the null" is given as k of N judged pairs. The split-half distance understates the noise of an unconverged chain, so each side's convergence and lowest effective sample size are printed beside it. It writes `compare.json` and `compare.md` under `--out`, which must not exist or lie inside either store, and it takes no store lock.

### trend

```text
trend --spec S --fit F --region DIR [--region DIR ...] [--entry SPEC DIR ...] --reference N
      --out DIR
```

Sets the posteriors of several calibrations of one model side by side along the `SubSteps` axis, each against a reference entry's, judging nothing, with no emulator fit and no Mimic run. Each entry is a region written by `region --posterior`: a `--region` is one of `--spec`'s (a spec with a `SubSteps` range, its regions conditioned with `--substeps`), and an `--entry SPEC DIR` is a region of another spec, such as one held at a single `SubSteps` (`substeps: {fixed: N}`) in a store of its own. Each entry is read against its own spec, with the one `--fit`, from its spec's store (the top-level `--store` or `MIMIC_BENCH_STORE`, when set, serves every entry). An entry's `SubSteps` is its region's `settings.substeps`, and `--reference` names the entry every shift is measured from.

Per entry it gives the spec file and its SHA-256, the region directory, its emulator, executable and `SubSteps`, the region's volume fraction with its interval, whether the region was empty (its posterior then sampled the whole box), its usable columns and the emulator validation status it recorded, and the posterior's convergence and lowest effective sample size. Per searched parameter and entry it gives the intervals at each level (from the full-chain summary, in physical units), the median of the stored draws, the region's non-implausible range, and, against the reference: the median shift in unit coordinates over the reference's 68% width (null for every entry when that width is 0), the Wasserstein-1 distance between the two entries' stored draws, and each one's split-half distance as its noise reference. Every shift is the entry minus the reference. Three flags and the numerics settings open the output: `shared_emulator`, whether every region names one emulator; `same_columns`, whether every region used the same usable columns; `same_executable`, whether every entry's store names one executable (null when a store has no lineage); and `numerics`, the numerics settings the shared template states, which fix what `SubSteps` means (see *Studying the time step*). An entry of other columns or an empty region is harder to read beside the others.

**Refused** (exit 1, naming the field and the entries) unless there are at least two entries and, as far as the current files show, they differ only in `SubSteps`: the same model, simulation and box; the same fit identity and reducer-set identity; the same searched parameters (name, scale, range and order) and posterior levels; and run-file templates of the same SHA-256, so the module pipeline, the numerics settings and every held value are the same in the current files. Also refused: an entry whose `SubSteps` is not a positive integer, two entries of one `SubSteps`, a `--reference` that is no entry's `SubSteps`, and each refusal of `report`'s reader (a region without its posterior, an `--out` that exists or lies inside any entry's store).

**Limits.**

- **Posteriors only.** It reads no benchmark, check or confirmation: a difference between two benchmark points is not a measurement of how the calibration moved.
- **No verdict and no figure.** It states shifts and distances, never whether one matters; a figure is drawn from `trend.json` by the reader's own script.
- **`SubSteps` is the only axis.** Calibrations that differ in anything else (another model or a fork of it, another template setting) are compared with `compare`.
- **The noise reference's scope.** The split-half distances measure the sampler's noise within each chain only. They exclude the emulator's error, and understate even the sampler's noise when a chain has not converged; `shared_emulator` is provenance, not a statement about how the entries' emulator errors are related.
- **The executable is reported, not compared.** Entries from separate stores can have been run by different builds, and a region records no executable, so `same_executable` and each entry's `executable` (the origin SHA-256 of its store's lineage) are there for the reader to check; a `false` may be two builds of the same source.
- **The template check reads the templates as they are now.** A region does not record the template it was made under, so a template edited between two regions is not seen: keep the regions made before such an edit apart from those made after it.

It writes `trend.json` and `trend.md` under `--out`, which must not exist or lie inside any entry's store, and it takes no store lock. `trend.md` opens with the three flags, the numerics line and the note on how to read the shifts, and is written from `trend.json`'s values; [REFERENCE.md](REFERENCE.md#trendjson) lists the fields.

### predict

```text
predict --spec S --fit F --region DIR [--statistic NAME ...] [--draws 4000] [--seed 0]
        [--confirm K] [--workers 1] [--timeout-s 900]
```

Gives the band the region's emulator predicts for the spec's statistics (every one by default) over the region's posterior and, with `--confirm K`, tests that band against real runs at K posterior draws, stating rates and judging nothing. Per column and per posterior level it gives the parameter band (the spread of the emulator's mean over the draws) and the predictive band (adding the emulator's variance), with the median and the unit. With `--confirm`, the first K draws become the proposed set `pr-<h>`, and per statistic it states the fraction of (run, column) pairs inside the central 90% of the predictive mixture with each run's own noise added, and the fraction with `|z| < 2`, each with a run-clustered interval. It writes `predict-<h>.json` and `predict-<h>.md` in the region directory; the Markdown opens with the region's validation status and whether the posterior converged.

**Limits.** The bands leave out a run's own noise, so they are where the emulator predicts the statistic, not where one run's value will fall; they are in the statistic's stored, transformed space (log10 for the built-in kinds). The emulator is the region's own and is refused if its training data have changed. With `--confirm`, an emulator trained under other tree files or scale-factor list is refused before any run. A rate from fewer than 20 runs has its interval marked unreliable. A `predict-<h>.json` whose bytes differ is refused until moved aside.

### posterior-agree

```text
posterior-agree --spec S --fit F --region DIR --region DIR
```

Judges a posterior against an independent one of the same calibration, with no emulator fit and no Mimic run. The first `--region` is the primary posterior and the second the independent one, each a region directory written by `region --posterior` and read as `report` reads one. It is a reproducibility check of the central intervals under one sampler, not a convergence test.

Each posterior must have converged or miss only the chain length: every sampled coordinate's window found, its ESS at least `settings.ess_target`, its split R-hat at most `settings.rhat_max`, its retained chain at least 20 `tau` long, its retained steps times walkers at least `settings.min_draws`, the retained chain settled (recorded in format 4, computed from the burn-in, the last reset and the largest `tau` for formats 2 and 3; a record that cannot show it leaves the pair `not tested`), and no shortfall but `chain_length`. For each searched coordinate and each of the 5%, 50% and 95% quantiles of the two posteriors' stored draws (unit coordinates: the searched range, linear in log10 of the value for a log-scaled parameter), the difference is compared with the coordinate's tolerance, the smaller of 0.02 and a tenth of its pooled 90% width, and with its resolution. Each posterior's resolution at quantile `p` is an order-statistic interval in probability: `sigma = sqrt(p (1 - p) / ESS_p)`, with `ESS_p` the effective sample size of the indicator `x <= q(p)` along its stored chain (so a chain that moves slowly between the centre and a tail has a small one), and the resolution the larger of `q(p + 3 sigma) - q(p)` and `q(p) - q(p - 3 sigma)` (so a low-density gap near the quantile makes it large); the two posteriors' resolutions combine in quadrature. A walker held on one side of the quantile has a constant indicator, which the effective sample size cannot see, so each posterior's indicator also has its split R-hat over every walker, constant ones included (the local R-hat of Vehtari et al. 2021), and the walkers whose every draw lies on the quantile's minority side (at or below it for the 5% quantile, above it for the 95%, either side throughout for the median) are counted, since among many walkers one moves the R-hat little. A quantile is `not tested` when either indicator's R-hat exceeds 1.1, either posterior holds such a walker, or the resolution is not below the tolerance; otherwise it agrees when the difference is within the tolerance, disagrees when it exceeds the tolerance by more than the resolution, and is `not tested` between. `agree` therefore excludes, at about the three-standard-error level, a true difference above the tolerance plus the resolution, which is under twice the tolerance (the level is approximate: the resolution is the larger side of an interval that is asymmetric where the density changes); requiring the whole interval inside the tolerance would fail identical posteriors at the floor ESS. The pair passes when the rules are met and every searched coordinate agrees, fails when a rule is unmet or a coordinate disagrees, and is otherwise `not tested`, never a pass. The inert coordinate is judged against the uniform distribution by the same rule and reported, not gated. The mode is `converged` when both converged, else `agreement`.

It prints `posterior-agree: PASS (...)`, `FAIL (...)` or `not tested (...)` with the mode, each searched coordinate that does not agree (its largest difference and tolerance), the inert coordinate's verdicts, and each posterior's shortfalls and unmet conditions, then the whole record as JSON ([REFERENCE.md](REFERENCE.md#the-posterior-agreement-record)). It writes nothing and takes no store lock.

**Limits.** The two posteriors must share the spec file, fit definition, emulator, training data, reducer set and sampled coordinates, the region's `--n`, SubSteps and `--inert`, the prior's support (both regions empty or both not), and the judging settings `--ess`, `--min-draws` and the R-hat bound, each at least the bench's default (1,000, 200,000 and 1.1); they must differ in the region `--seed` and the `--posterior-seed`. Both chains use one sampler on one posterior, so a bias both share (a mode both miss, a trap both fall into) passes. The rule says little about a region of small mass both chains visit rarely, such as a tail below the 5% quantile: a chain-length shortfall there is tolerated, not resolved. At an ESS of 1,000 per quantile a broad coordinate cannot resolve 0.02 (its median's combined resolution is about 0.067 of its range for a near-uniform coordinate) and is `not tested`; size the second chain from the first posterior's record (an ESS of about 11,000 for each quantile's indicator resolves 0.02 on a uniform coordinate). `plant score --independent-region` judges its convergence by the same rule.

**Exceptions.** A single `--region` or three or more, and a pair of two calibrations, of one region seed or posterior seed, of different judging settings or of settings below the defaults, exit 1; no `--region` is a usage error (exit 2). Every verdict exits 0.

### plant

```text
plant run --spec S --fit F --rule RULE --points FILE [--seed N] --planted-store DIR --out DIR
          --train SET[,SET] [--validate SET] [--floor-empty] [--min-finite-fraction F]
          [--max-steps 300000] [--region-seed 0] [--workers 8] [--timeout-s 900]
          [--allow-unvalidated]
plant points --spec S --rule RULE --seed N --out FILE
plant build --spec S --fit F --points FILE --point P --planted-store DIR --out DIR
plant score --spec PLANTED_SPEC --fit PLANTED_FIT --truth FILE --region DIR --benchmark FILE
            --sensitivity FILE --rule RULE --points FILE --point P --out FILE
            [--independent-region DIR]
```

The planted-truth control asks whether the instrument recovers a truth it was given: a real run at a chosen point stands in for the observations, and the ordinary commands must find that point again. **`plant run` is the way to run one.** It carries every point of a points file through the stages and states one verdict. A control has the rule's `points.count` points (the shipped `sage16-plant-rule.yaml` plants one; the two rules for a `SubSteps` range plant two).

`plant run` chooses the points first when `--points` does not exist (`--seed` is then required). For each point it then builds the planted calibration (`plant build`, running the point in `--planted-store`), fits one emulator on the planted spec's `--train` sets (recorded in `<out>/emulator.txt`; the first point's serves the others; `--floor-empty` and `--min-finite-fraction` are `emulate`'s options of the same names, for a calibration whose emulator needs them), validates it with `--validate`, computes `region --posterior --truth` at the point's SubSteps, `sensitivity` and `benchmark`, and scores it (`plant score`, into `<out>/P<N>/plant-score.json`). It writes `<out>/plant-run.json` with the verdict, each point's verdict and its score file's path and SHA-256. A point is FAIL when its score is, `not tested` when it passes with something not tested, else PASS; the control is FAIL when any point is, else `not tested` when any point is, else PASS.

**Limits.** Every step uses its command's defaults except `--floor-empty`, `--min-finite-fraction`, `--max-steps`, `--region-seed`, `--workers`, `--timeout-s` and `--allow-unvalidated` (the emulator's `--restarts`, `--seed` and `--calibrate-set` are not offered), and a failed planted run is run again; other settings mean running the stages by hand. The planted store and `--out` may not be or lie inside the calibration store. A planted spec's store is the calibration store, so a control's benchmark runs are kept there and reused like any other. `plant build` refuses a point whose planted run has no value in a masked column, so a rare statistic needs a box in which every point has objects. A fit that declares a validation criterion needs `--validate` (or `--allow-unvalidated`), and a failed validation stops the control at `region` (exit 1) unless `--allow-unvalidated`. A rule the score would refuse (an empty `identifiable`, a `containment_level` the posterior does not record) and posterior settings the region would refuse are refused before the first run. The rule file's `gates` are optional for `plant points`, `points.fixed` is optional, `points.numerics` is required exactly when the spec has a SubSteps range (and refused otherwise), and `gates.recovery.containment_level` defaults to 0.90; every other key is required. Each shipped rule is for one spec and none is a default: `sage16-plant-rule.yaml` for `sage16-calibration.yaml`, `sage16-substeps-plant-rule.yaml` for `sage16-substeps-calibration.yaml` and `sage26-millennium-plant-rule.yaml` for `sage26-millennium-calibration.yaml`, all under `bench/mimic-bench/specs/`. A rule's keys are in [REFERENCE.md](REFERENCE.md#the-plant-rule-file).

**Resume.** `--out` belongs to the control that first used it: `<out>/plant-request.json` records the SHA-256 of the spec, fit, rule and points files, the `--train` sets, the `--validate` set, `--floor-empty`, `--min-finite-fraction` and the calibration and planted stores, and a later call that differs in any of them is refused (exit 1) before anything runs; give another `--out`. `--max-steps`, `--region-seed`, `--workers`, `--timeout-s` and `--allow-unvalidated` may change between calls. The same command again finds each finished artifact and launches no run already made, but runs a failed planted run again. An interruption between the region's two final writes leaves `region.json` without `posterior.json`, and the rerun is refused (exit 1): give another `--region-seed`.

**The stages by hand.** `plant points` chooses, by the rule and a seed, the parameter vectors at which truths will be planted, and runs nothing. `plant build` stores a point in a planted store and prints the `run` command; run it, then `plant build` again writes the planted spec, fit and truth and prints the commands that follow, with the point's `--substeps N` filled in. A planted spec needs its own `emulate`; one emulator serves every point of a points file. `plant score` reads the planted region, posterior, benchmark and sensitivity analysis, judges the rule's three gates (recovery, the inert control, the searches' agreement as the benchmark judged it) and prints `plant score: PASS (...)`, `FAIL (...)` or `not tested (...)`, as `plant run` states a point, with anything not tested named. It reads without the store lock. With `--independent-region DIR`, a region directory of the same planted calibration at another region seed and posterior seed (`region --seed` and `--posterior-seed`; `plant run` samples each region at a posterior seed equal to its region seed, so a `plant run` at another `--region-seed` makes one), the recovery gate's convergence clause is judged by the rule of [posterior-agree](#posterior-agree) on the two posteriors instead of the posterior's recorded `converged` flag, so a posterior short only of chain length can be scored: the score is then format 3, records the independent region's files, and its recovery gate holds the rules met as its `convergence` clause and each searched coordinate's verdict as an `agreement` clause, a coordinate not resolved listed as not tested (as is the `convergence` clause when a rule cannot be judged from a record and none is unmet), and its stored `verdict` is PASS, FAIL or `not tested`, as printed. `plant run` resuming over a point whose score is of another format than 1 or 3 is refused (exit 1), naming the file: move it aside and score the point again. Without it, the clause is the recorded flag and the score format 1.

**Exceptions.** `plant run` exits 2 when a point's posterior does not converge, stopping before that point's sensitivity analysis and benchmark (`plant score` fails such a point unless it is judged against an independent posterior with `--independent-region`, which `plant run` does not make: a `plant run` with another `--region-seed` writes a second region, at its own posterior seed, to judge it against); the same options stop again, while a larger `--max-steps` with another `--region-seed` goes on. It also exits 2 when a benchmark run fails, with `benchmark.json` written; a rerun reuses that benchmark, failed run included, and stops again. Read the failed runs the benchmark lists; then score the point by hand with the `plant score` command `plant build` printed into `<out>/P<N>/plant-score.json`, and run `plant run` again, which skips the scored point. A benchmark in which no run was scored has no best run and cannot be scored: find why its runs failed (each run's `mimic.log`) before anything else. Every verdict exits 0.

## Exit statuses

Every command follows one rule:

- **0**: success, a negative answer included. A failed validation, an empty region, an unconverged posterior, disagreeing searches, a failed check and a FAIL control are answers: each is printed and recorded, and the command exits 0.
- **1**: a refused input, named in the message; nothing is written. This covers an invalid spec, ranges file, fit or check definition, rule file or extension file, a locked store, an option value the command refuses, an input that belongs to another spec, fit or emulator, and an output that would overwrite a different one.
- **2**: anything else: a usage mistake (reported by argparse), a run or store failure, a changed input, an interruption, or an internal error (printed as `error: internal error:` with the traceback). Runs already stored remain and are reused.

A command's exceptions to this rule are listed in its own section.

## What invalidates what

Each stored output is keyed or checked by identities that hash what it rests on, so a change invalidates exactly what depends on it.

| Change | Invalidates | What to do |
|---|---|---|
| A rebuilt `./mimic` | Nothing, once adopted | `adopt` it. Until then the commands that run Mimic refuse it (exit 2). A rebuild whose output differs is refused by `adopt` (exit 1) and needs a new store. |
| Changed tree files or scale-factor list | Every run key; for `benchmark` and `predict --confirm`, every emulator trained before | New runs in a new store (copy any proposed wave's `designs/<set>.csv` and `.json` there first). A benchmark needs new `--seeds`. |
| A changed value in `simulation_info.yaml`, or a changed, added or removed model data file | No run key; every stored run that records run-time inputs | `run` refuses such keys and runs nothing; training counts their runs stale, `rescore` incompatible, `check` and `confirm` refuse them, and a benchmark stops. Restore the file, or use a new store. |
| The template, a switch, a held parameter, a snapshot added to any statistic | Every run key | New runs. Until they are made, `emulate` leaves out each stale row, naming the fields that differ. |
| A searched parameter's range or scale in the model's `parameter_ranges.yaml` (or a spec override of one) | Every design row's value of that parameter, so the design's run keys; every emulator, region and posterior made under the old mapping | New runs, then refit and recompute the region. The spec file's SHA-256 does not cover the ranges file, so every reader of a posterior compares its recorded scales and ranges with the spec's and refuses one made under another mapping (exit 1). |
| A statistic's model-side definition (its `select` included, and its bin edges in model coordinates, which a table target's `x` conversion sets), or an extension file registering a statistic kind used | The reducer-set identity: every stored reduction, every emulator trained on it, and everything built on them | `run` re-reduces kept output or re-runs; then refit the emulator and recompute the region. |
| A changed column transform (an extension file registering one, or an edit to the training code) | The training identity | Refit (`emulate`) and recompute the region with its posterior. |
| The fit definition, a target, a table or sidecar, or an extension file registering a target kind, target function or error model used | The fit identity: its regions and benchmarks | Recompute the region. No new run is needed, unless the change moves a statistic's bin edges (a changed `x` conversion, or a first target on a binned statistic), which is the row above. |
| A new run in a training set | The training identity of an emulator trained on that set | Refit. |

**A stale emulator**, one whose training sets give another training identity than the one it recorded, is refused by `sensitivity`, `region`, `rescore`, `benchmark`, `predict` and `plant score` (exit 1), naming what changed: run the missing or stale rows, then refit. When the emulator its `emulator.txt` records cannot serve a planted spec, `plant run` refits it. Edits to the bench's own reduction, training or fit code enter these identities through explicit code versions, not through the files' bytes; the rule is in [REFERENCE.md](REFERENCE.md#code-versions).

**What is never replaced.** A written `region.json`, `posterior.json`, `benchmark.json`, `check.json`, `confirm-<h>.json`, `predict-<h>.json`, `plant-score.json` and `plant-request.json` is never replaced: a rerun with the same content leaves it, and one with other content is refused or (for a region) needs other settings. A validation record is replaced by a rerun of the same set under the same fit, and `rescore.json` by a rerun.

## Building on the bench

The bench solves the general problems; a campaign builds what is particular to its question, as an extension file or a script of its own.

### Stored files a script may read

A campaign's script may read the store's files. Each has one reader in the package; use it rather than parsing the file yourself, since it checks what the file belongs to:

| File | Reader |
|---|---|
| `runs/<key>/record.json` | `mimic_bench.store.load_record` |
| A run's reduced columns, as an emulator trains on them | `mimic_bench.training.run_columns`; for whole sets, `training.training_data` |
| `designs/<set>.csv` and `.json` | `mimic_bench.store_designs.stored_design` |
| `emulators/<id>/` | `mimic_bench.multi_emulator.load_emulator` |
| `regions/<dir>/region.json` | `mimic_bench.region.read_region_directory` |
| `posterior.json` and `posterior-draws.npz` | `mimic_bench.posterior.read_posterior` |
| `benchmark.json` | `mimic_bench.benchmark_base.read_benchmark_file` |
| `lineage.json` | `mimic_bench.store_inputs.read_lineage` |
| A region, posterior, sensitivity analysis, benchmark, check and confirmation read together and checked against each other | `mimic_bench.report_inputs.load_inputs` |
| Any other JSON document the bench wrote | `mimic_bench.store_files.read_json_object` |

The files' fields are in [REFERENCE.md](REFERENCE.md#stored-files). A script that only reads takes no store lock. A script should not write into the store: only the commands do.

### Extension files

Statistic kinds, target kinds, error models, target functions and column transforms are components, registered by name. A spec can use what is built in and what its own extension files register; the core decides from a component's declared attributes, never its name.

An extension file is a Python file inside the repository that defines `register(registry)`, named under the spec's `extensions:`. It may import the standard library, numpy, scipy and `mimic_bench`, and nothing else; its bytes are hashed into the identities it affects. A file that registers a statistic kind may register nothing else. Shipped examples:

- `specs/extensions/selection_fraction.py` with `selection_fraction_columns.py`: the statistic kind `selection_fraction` (the fraction of the galaxies counted that satisfy a selection, in bins of one property or per snapshot, with binomial variance), the worked example of a statistic kind.
- `specs/extensions/double_schechter.py`: the target function used by the `sham` spec.

How to write each kind of component, with its contract, where its file lives and what a change to it invalidates, is the Developer Guide's [Extending the Calibration Instrument](../../docs/DEVELOPER-GUIDE.md#extending-the-calibration-instrument). The contracts themselves are the docstrings of the Protocol classes a component implements, in `mimic_bench/extensions.py` (a statistic kind) and `mimic_bench/component_contracts.py` (a target kind, error model, target function or column transform).

## Controls and tests

```bash
make tests-bench
```

It runs the unittest suite under `bench/mimic-bench/tests/` (about 7 minutes on the development machine), independent of `MODEL` and `SIMULATION`. It is manual and not part of `make tests`; CI runs it. Run it when a change touches `bench/`, the run-file keys the bench writes or verifies, the `RunProperties` or `metadata/version_info.json` fields a run records, the output schema, `plot/mimic-plot/hdf5_reader.py` or `output_schema.py`, or `observations/mimic_observations.py`.

Most tests drive the commands with a fake Mimic and synthetic stores. **Three classes run the real `./mimic`**: `TestVerificationWithMimic` (`tests/test_capture.py`), `TestStoreWithMimic` (`tests/test_store.py`) and `TestBenchmarkWithMimic` (`tests/test_benchmark.py`). They skip, with their reason, unless `./mimic` is built for `sage16` on `mini-millennium` (they read the pair from `./mimic --build-info`) and the mini-Millennium tree files exist; a skip is not a pass. The tests pair known-good with known-bad controls. `tests/test_package.py` checks that no file under `mimic_bench/` names a model, parameter, property or paper, and `tests/test_cli.py` that each usage block in this manual names exactly the options its command's parser has.

## Limits

- **Two tree types.** The store can name the tree files of `lhalo_binary` and `horizontal_hdf5` runs only. A `horizontal_hdf5` spec runs the simulation's whole file range, so it cannot be confirmed on another box.
- **Three built-in statistic kinds.** A mass function, a binned median and a density, of properties in mass or `Msun/yr` units; anything else needs an extension file.
- **The emulator's answers describe the emulator.** Sensitivity, the region, the posterior and the prediction are computed on it. Its validation is judged only against a criterion the fit declares; of the shipped fits, the two `sage16` fits and the two `sage26` fits on Millennium declare one. A point's noise variance in the region and the posterior is the nearest training run's.
- **No dry run.** Each command prints its run count before it starts, but nothing estimates time, and only a stored pilot set shows whether a statistic will contain enough objects.
- **A posterior cannot be extended.** A posterior short of convergence requires a separate region directory. Change the region seed to obtain one while holding the other region settings fixed.
- **Consequence stays outside the report.** `report` takes no `predict` output.
- **Loading an emulator unpickles code.** The bench checks library versions and every model file's SHA-256 first, but load only emulators the bench wrote into a store you trust.
- **The hash cache trusts size and modification time.** A tree file replaced by one of the same size and modification time keeps its cached SHA-256.
- **Adoption is shown at a few points, on one platform.**
- **A stale lock stays**, and a killed command's `./mimic` runs may still be running: end them before removing it.
- **A store is shared only on one platform** until the output is shown to be the same across platforms.
- **`sage26-calibration.yaml`, `sham-calibration.yaml` and their fits are checks of the bench, not calibrations.**

## Documentation Directory

- [README.md](../../README.md): project overview and shortest path to a first result
- [docs/USER-GUIDE.md](../../docs/USER-GUIDE.md): installation, run configuration, output analysis, plotting, and troubleshooting
- [docs/DEVELOPER-GUIDE.md](../../docs/DEVELOPER-GUIDE.md): extending models, modules, simulations, properties, tests, and generated metadata
- [docs/STYLE-GUIDE.md](../../docs/STYLE-GUIDE.md): naming, comments, documentation, metadata, tests, and review conventions
- [observations/README.md](../../observations/README.md): the observational tables and their reader
- [plot/mimic-plot/README.md](../../plot/mimic-plot/README.md): plotting manual
- [convert/mimic-convert/README.md](../../convert/mimic-convert/README.md): merger-tree converter manual
- [VISION.md](VISION.md): what the bench is for, how it is used, its boundary and the principles it follows
- [REFERENCE.md](REFERENCE.md): the stored files' fields and formats, and each command's refusals
- [tests/README.md](../../tests/README.md): test-suite quick reference
