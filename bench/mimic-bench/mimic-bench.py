#!/usr/bin/env python

"""
Mimic Bench - calibrate a Mimic model against observations, driven by a declared calibration
spec: verified, reduced runs in a run store, a multi-output emulator, its sensitivity, the
non-implausible region and posterior, a benchmark on the real model, a held-back check, a
confirmation on another box, a rescore under a second fit, and a report

Usage:
  python bench/mimic-bench/mimic-bench.py <stage> [options]

Stages:
  run             Run, verify and reduce a calibration design set into the spec's run store,
                  reusing every run the store already holds; it first prints the run-file keys
                  the spec holds at the template's values
                  run --spec <calibration spec> --set <name> [--workers 8] [--timeout-s 900]
                      [--keep N] [--retry-failed]
  emulate         Fit the multi-output emulator to the store's verified runs of the named design
                  sets, reduced under the spec's reducer set, save it under <store>/emulators/<id>/
                  and print its id and the supported and unsupported columns; a store lock
                  another command takes during the fit is waited for before the save. With
                  --validate it then validates the new emulator on a held-out set
                  emulate --spec <calibration spec> --train <set>[,<set>] [--restarts 1] [--seed 0]
                          [--calibrate-set <set>]
                          [--workers 1] [--validate <set> --fit <fit definition>]
                  Validate a stored emulator on a held-out design set (never one it was fitted
                  to), over the fit definition's masked columns: print the coverage (|z| < 2),
                  the sharpness and the false exclusion (information) per statistic group, and
                  the false exclusion joint over every masked column, each with its denominator,
                  the masked columns dropped with their reasons, and the per-bin failures and
                  predictive widths; write them, holding the store lock, to
                  <store>/emulators/<id>/validation-<set>.json (replacing an earlier validation
                  of that set)
                  emulate --spec <calibration spec> --emulator <id> --validate <set>
                          --fit <fit definition>
                  Exactly one of --train and --emulator; --emulator needs --validate; --validate
                  and --fit go together; --restarts, --seed and --workers only with --train
                  --calibrate-set also goes only with --train, and names one of its sets
  sensitivity     Analyse a stored emulator's sensitivity to its inputs over the searched box,
                  with SubSteps conditioned at one value: per supported column, the first-order
                  and total Sobol indices of the emulator mean, the main-effect curve of each
                  input, its classification (moves it, acts only together, range, direction) and
                  each index's spread over joint posterior draws of the latent function (no
                  nugget) on a capped design of at most 2048 points; write, holding the store
                  lock, <store>/emulators/<id>/sensitivity-ss<SubSteps>-<settings hash>.json and a
                  Markdown table per statistic beside it (.md), and print the inert inputs
                  sensitivity --spec <calibration spec> --emulator <id> [--substeps N] [--n 4096]
                              [--draws 100] [--seed 0]
  region          Compute the non-implausible region of a fit definition on a stored emulator:
                  re-read its training data (refused unless its identity is the recorded one),
                  evaluate the implausibility of every usable masked column (supported by the
                  emulator, with a training run's finite noise variance) on a scrambled Sobol
                  sample of the searched parameters, SubSteps conditioned at one value and the
                  inert coordinate at --inert; write, holding the store lock,
                  <store>/regions/<fit id>-<emulator id>-ss<SubSteps>-<settings hash>/region.json
                  and region.npz, and print the volume fraction with its 95% interval, the
                  declared, emulated and usable columns, the non-implausible ranges, the shipped
                  point's verdict, the best attainable point of an empty region and, with
                  --previous, the relative volume change. With --propose-wave it stores the
                  proposed sets NAME (--runs rows) and NAME-holdout (--holdout rows), drawn from
                  the non-implausible sample, for run --set and emulate --validate (a refused
                  wave stores neither set). A written region is never replaced: a rerun with the
                  same settings is refused before the sample is computed, so --propose-wave is
                  given in the call that writes the region (a wave from a region already written
                  needs a new --seed); give each wave's region a new --seed, since the same seed
                  draws the same sample points and can repeat earlier waves' run keys
                  region --spec <calibration spec> --fit <fit definition> --emulator <id>
                         [--n 131072] [--seed 0] [--substeps N] [--inert 0.5]
                         [--previous <region.json>] [--propose-wave NAME --runs N --holdout N]
                         [--posterior [--walkers N] [--ess 1000] [--min-draws 200000]
                          [--max-steps 300000] [--posterior-seed 0] [--truth <file>]]
                  With --posterior it also samples the posterior of the fit definition inside
                  the region (a Gaussian likelihood with the implausibility's variances, each
                  statistic's weight on its chi^2 term; a flat prior in the unit coordinates on
                  the non-implausible region, the whole box when it is empty) with an
                  affine-invariant ensemble sampler (stretch move), started from distinct
                  non-implausible sample points, until every parameter's effective sample size
                  reaches --ess, the retained chain is at least 50 autocorrelation times and its
                  split R-hat at most 1.1, and the retained draws reach --min-draws, or
                  --max-steps; writes posterior.json and posterior-draws.npz beside region.json
                  and prints each parameter's ESS, split R-hat, mean, mode and central intervals
                  (0.68, 0.9, 0.9974), the pairs with |r| > 0.5, any shortfall per parameter
                  and, with --truth, each parameter's CDF value q on the whole chain and each
                  half of it
  benchmark       Run three particle swarms (one after another) on the real model inside a
                  region's bounding box (the whole box when the region is empty), started from
                  its posterior's draws, every evaluation a stored Mimic run: each generation is
                  stored as the proposed set sw-<hash>-s<seed>-g<NN> and run through the store
                  (runs reused when their keys are stored), each run scored on its stored
                  reduction (the fit definition's weighted chi^2 over its masked columns with
                  sigma_obs, sigma_disc and the run's own noise variance; an empty mass-function
                  bin at its count floored at 1, any other column without a value scoring +inf);
                  choose the best of all, label it consistent or best attainable, outside the
                  region (its second-largest implausibility on its real values against the cut),
                  break its score down per statistic, judge the swarms' agreement (best scores
                  within margin + fraction x the lowest; each constrained parameter's best
                  values within its 68% interval width), and write, holding the store lock,
                  <store>/benchmarks/<fit id>-<settings hash>/benchmark.json (the settings hash
                  also covers the executable, the trees, the reducer set and the scoring code;
                  after a rebuild or changed trees use new --seeds; after a reducer edit or a
                  scoring-code change (an edited column transform or the training code) the
                  region is stale and refused: refit the emulator and recompute the region, since
                  new --seeds alone would reuse the stale region). Each input file is recorded
                  by one spelling (resolved, as its directory lists it, relative to the store
                  when inside it), so naming the same files differently writes the same bytes
                  benchmark --spec <calibration spec> --fit <fit definition> --emulator <id>
                            --region <region directory> [--seeds 1,2,3] [--size N]
                            [--generations 12] [--workers 8] [--score-margin 2]
                            [--score-fraction 0.05] [--width-threshold 0.70]
                            [--r-threshold 0.5]
  check           Compare one stored run with a check definition's held-back statistics (never
                  an objective): the run named by its key, or the best run of a benchmark.json of
                  the same spec file; per statistic and per observed point (each table row matched
                  to a column its own point, rows never combined) the residual (y - z) / sqrt(
                  sigma_obs^2 + sigma_disc^2 + V) and its chi^2 (a column without a run value at
                  its count-floored value, else chi^2 +inf and beyond 3 sigma), per statistic the
                  chi^2 per point and the points beyond 3 sigma against D4's thresholds (chi^2 per
                  point at most 1.5, no point beyond 3 sigma) and the masked columns without real
                  data; write, holding the store lock, <store>/checks/<check id>-<run key>/
                  check.json (never replaced: a rerun giving the same bytes writes nothing, one
                  giving other content is refused)
                  check --spec <calibration spec> --check <check definition>
                        (--run <key> | --benchmark <benchmark.json>)
  confirm         Re-run a benchmark's best point on another box of tree files (the whole
                  Millennium box, 0,511, say): the point the benchmark.json records (the store's
                  own, of the same spec file) is stored as the one-row proposed set cf-<h> (<h>
                  from the benchmark file's SHA-256 and the box) at the benchmark's SubSteps and
                  run through the store on the spec with its box replaced, a run with its own key
                  and reducer set; checked first that the point maps to the recorded values and,
                  on the spec's box, to the benchmark's best run key. Each column of every
                  statistic is compared with the spec-box run's, the difference in units of the
                  larger noise sigma, and written, holding the store lock, to
                  <store>/benchmarks/<the benchmark's directory>/confirm-<h>.json (never
                  replaced: a rerun giving the same comparison writes nothing)
                  confirm --spec <calibration spec> --benchmark <benchmark.json>
                          --box FIRST,LAST [--timeout-s 900]
  rescore         Score every stored run compatible with a second fit definition (every run-key
                  field but the searched parameters' values as the spec gives it now: the box,
                  the SubSteps value, the executable, the inputs, every held-fixed run-file value;
                  and a reduction under the spec's reducer set) by its score, with no new Mimic
                  run: recompute its region on the emulator (in memory, nothing written under
                  regions/), count the incompatible runs by reason, choose the best candidate,
                  label it by the fit's consistency rule and write, holding the store lock,
                  <store>/rescores/<fit id>/rescore.json (replaced by a rerun), with the store's
                  run count before and after
                  rescore --spec <calibration spec> --fit <fit definition> --emulator <id>
                          [--n 131072] [--seed 0] [--substeps N]
  report          Write up the stored outputs, with no emulator fit and no Mimic run: report.md
                  (the parameter table: each searched parameter's description and reason from the
                  package's parameter_ranges.yaml, its range and scale, its posterior 68% and 90%
                  intervals, non-implausible min-max, 90% width as a fraction of its searched
                  range and its constrained and degenerate flags, and the held values; the shipped
                  point's I per column and each parameter's posterior CDF at its shipped value; the
                  sensitivity tables; the region's volume, denominators and corner figure; the
                  benchmark's label, score breakdown, consistency, agreement and one figure per
                  fitted statistic; the held-back check per point, every matched row its own
                  point, with one figure per held-back statistic; the confirmation), figures/*.png
                  and report.json, under --out (which must not exist). Every number is followed by
                  the tag of the one file it comes from, which its Sources table resolves to the
                  file's path relative to the store and its SHA-256; an input whose identities do
                  not match the spec and fit definition is refused
                  report --spec <calibration spec> --fit <fit definition> --out <dir>
                         [--sensitivity <file>] [--region <dir>] [--benchmark <benchmark.json>]
                         [--check <check.json>] [--confirm <confirm-h.json>]
                         [--width-threshold 0.70]

Options:
  --spec=<file>     Calibration spec (YAML), for example
                    bench/mimic-bench/specs/sage16-calibration.yaml
  --out=<dir>       The report directory, which must not exist (report)
  --set=<name>      The calibration spec's design set to run: one path component, an ASCII letter
                    or digit then at most 63 ASCII letters, digits, '.', '_' or '-'
  --workers=<n>     Runs at once (run, benchmark) [default: 8]; processes fitting columns at
                    once (emulate) [default: 1]
  --timeout-s=<s>   Seconds one run may take [default: 900] (run, confirm)
  --keep=<n>        Keep the raw output of the set's first n rows after reduction (run)
  --retry-failed    Re-run, as a new attempt, each key whose last attempt failed (a failed run, or a
                    failed reduction under this command's reducer set; a reduction failed only
                    under another reducer set, with kept output, is re-reduced, not skipped);
                    without it such a key is reported, skipped and counted, and run exits 2; a
                    key whose record's attempts cannot be read is never re-run (run)
  --train=<names>   Comma-separated design sets the emulator is trained on (emulate)
  --emulator=<id>   The id of a stored emulator to validate, instead of --train (emulate)
  --validate=<set>  The held-out design set to validate the emulator on; needs --fit (emulate)
  --fit=<file>      Fit definition (YAML) whose masked columns are validated, with its targets'
                    sigmas, discrepancy sigmas and implausibility cut (emulate)
  --restarts=<n>    Optimiser restarts per column beyond the first [default: 1] (emulate --train)
  --calibrate-set=<set>  The training set whose leave-one-run-out residuals scale the predictive
                    variance [default: the last of --train's sets]; one of them (emulate --train)
  --seed=<n>        Seed of the optimiser restarts, 0 to 2**32 - 1 [default: 0]; a negative seed
                    is a usage mistake (exit 2), one above 2**32 - 1 a refused input (exit 1)
                    (emulate --train); the seed of the samples and draws (sensitivity), and of
                    the region's sample and the wave's draws (region; a new seed for each wave),
                    with the same range and exits
  --substeps=<n>    The SubSteps value the analysis conditions on [default: the template's
                    SubSteps]; it must lie in the spec's substeps range, and is refused for an
                    emulator without a SubSteps input (the spec's substeps fixed or absent), whose
                    fixed value is used and names the file (sensitivity, region); the region's
                    value and the compatible runs' (rescore)
  --n=<n>           Base sample of the main Saltelli design, a power of two [default: 4096]
                    (sensitivity); the region's sample size, a power of two [default: 131072]
                    (region, rescore)
  --draws=<n>       Posterior draws of each column, at least 2 [default: 100] (sensitivity)
  --inert=<u>       The inert coordinate's unit value, in [0, 1] [default: 0.5] (region)
  --previous=<file> The previous wave's region.json, of the same fit definition and SubSteps
                    (region)
  --propose-wave=<name>  Store the proposed sets <name> and <name>-holdout drawn from the
                    non-implausible sample; needs --runs and --holdout (region)
  --runs=<n>        Training rows of the proposed wave, at least 1 (region)
  --holdout=<n>     Hold-out rows of the proposed wave, at least 1 (region)
  --posterior       Also sample the posterior inside the region (region)
  --walkers=<n>     Ensemble walkers, at least twice the searched parameters [default: 4 x their
                    number] (region --posterior)
  --ess=<n>         Effective-sample-size target per parameter [default: 1000] (region --posterior)
  --min-draws=<n>   Minimum retained draws [default: 200000] (region --posterior)
  --max-steps=<n>   Step limit; reaching it reports any shortfall and still exits 0 [default:
                    300000] (region --posterior)
  --posterior-seed=<n>  Seed of the starts' choice and the sampler, separate from --seed, 0 to
                    2**32 - 1 [default: 0] (region --posterior)
  --truth=<file>    Planted values, YAML or JSON (each searched parameter to its value in physical
                    units), whose CDF value q is reported on the whole chain and each half
                    (region --posterior)
  --region=<dir>    A region directory holding region.json, posterior.json and
                    posterior-draws.npz, as region --posterior writes it (benchmark, report)
  --seeds=<a,b,c>   The three swarms' seeds, distinct, 0 to 9999999999 [default: 1,2,3]
                    (benchmark)
  --size=<n>        Particles per swarm [default: ceil(10 + 2 sqrt(D)), D the searched
                    parameters] (benchmark)
  --generations=<n> Batches per swarm, the start batch counted as the first, at most 99
                    [default: 12] (benchmark)
  --score-margin=<x>  The best scores agree within margin + fraction x the lowest [default: 2]
                    (benchmark)
  --score-fraction=<x>  See --score-margin [default: 0.05] (benchmark)
  --width-threshold=<x>  A parameter is constrained when its posterior 90% width is at most this
                    fraction of its searched range [default: 0.70] (benchmark, report)
  --r-threshold=<x> A parameter is degenerate above this |r| [default: 0.5] (benchmark)
  --check=<file>    Check definition (YAML): held-back statistics with their error models,
                    sigma_disc and masks, no weight and no implausibility_cut (check); a
                    check.json the check stage wrote for the benchmark's best run (report)
  --run=<key>       The run to check: its key, 64 lowercase hex digits (check)
  --benchmark=<file>  A benchmark.json of the same spec file, whose best run is checked (check)
                    or re-run on another box (confirm), or which is reported (report)
  --box=<first,last>  The tree files to run the confirmation on, within the simulation's files and
                    not the spec's own box (confirm)
  --sensitivity=<file>  A sensitivity-ss<N>-<hash>.json of the region's emulator (report)
  --confirm=<file>  A confirm-<h>.json of the --benchmark given (report)
  --version         Show the version
  --help            Show this help message

Exit status: 0 on success, 1 for a refused input, 2 on any other error (a usage mistake, a
failure the command reports, or an unexpected exception). For run:
  0  every row of the set has a verified run reduced under the spec's reducer set
  1  a refused input, which stops the command before any run: an invalid calibration spec or
     parameter metadata, a refused extension file, a set name outside the pattern above, an
     unknown set, a stored design that differs from the rebuilt one, a tree_type whose tree files
     the bench cannot name (any but lhalo_binary and horizontal_hdf5, or a horizontal_hdf5
     tree_name other than snapshot_%03d.h5), a locked store
  2  anything else: a failed run or reduction, a failed key skipped without --retry-failed, a key
     whose record.json holds attempts that cannot be read (reported as "malformed run record:
     <path>": never re-run, even with --retry-failed, and left unchanged; archive the record by
     hand to run the key again), a changed input, a commit or version mismatch, an interruption,
     an internal error
For emulate:
  0  the emulator is fitted and saved, and validated and its validation written when --validate
     is given
  1  a refused input: an invalid calibration spec or parameter metadata, a refused extension file
     or column transform, a set name outside the pattern above, an unknown set or one the store
     holds no design for, a stored design that differs from the rebuilt one, a statistic whose
     kind has no column transform, no usable run, no supported column, training rows whose runs
     were made by more than one executable, a seed above 2**32 - 1, a --calibrate-set that is not
     one of the training sets, a store that does not exist, a store locked when the training data
     is read; with --validate or --emulator: options outside the two forms above (both or neither
     of --train and --emulator, --emulator without --validate, --validate without --fit or --fit
     without --validate, --restarts, --seed, --workers or --calibrate-set with --emulator), an
     invalid fit definition, a held-out set among the training sets, an unknown or
     altered emulator, an emulator whose recorded reducer set differs from the spec's current one (a
     changed statistic, reduction code or extension file), a held-out run that is one of the
     emulator's training runs (named), a held-out set run by another executable than the emulator's
     training runs, a store that no longer shows the emulator's training runs (its recorded training
     sets, read again, give other runs or cannot be read), no masked column the emulator supports
     with a held-out value, no usable held-out run, a store locked when the validation starts. A
     refused validation of a newly fitted emulator leaves the emulator saved, and the message names
     its id for --emulator
  2  anything else: a usage mistake (a negative seed among them), an interruption while waiting
     for a store lock taken during the fit (the fitted emulator is not saved; a lock that is
     freed is waited for, not refused), an interruption during the save (the save finishes: the
     emulator is saved), an internal error
For sensitivity:
  0  the analysis is written
  1  a refused input: an invalid calibration spec or parameter metadata, a refused extension file,
     a store that does not exist, an unknown or altered emulator, an emulator whose recorded
     reducer set differs from the spec's current one or whose inputs are not the spec's,
     --substeps outside the spec's substeps range or given for an emulator without a SubSteps
     input, no template SubSteps to default to, --n not a power of two, a seed above 2**32 - 1, a
     locked store
  2  anything else: a usage mistake (a negative seed, --draws below 2, --n or --substeps below 1
     among them), an internal error
For region:
  0  the region is written (an empty region included), the wave stored and the posterior written
     when asked (a posterior that has not converged within --max-steps included: the shortfall
     is printed per parameter and recorded)
  1  a refused input: an invalid calibration spec, parameter metadata or fit definition (a check
     definition given as the fit definition among them), a refused extension file, a store that
     does not exist, an unknown or altered emulator, an emulator whose recorded reducer set differs
     from the spec's current one or whose inputs are not the spec's, training data whose identity
     is not the emulator's recorded one, no usable masked column, --substeps refused as for
     sensitivity, --n not a power of two, a seed above 2**32 - 1, --inert outside [0, 1], a region
     already written with these settings (refused before the sample is computed; a written region
     is never replaced), a --previous region that is unreadable, of another fit definition or
     SubSteps, or holds a field that is not finite or out of range (a fraction outside [0, 1], a
     count below 0, an interval not ordered; refused before anything is written), --propose-wave,
     --runs and --holdout not given together, a wave from an empty region or one with fewer
     non-implausible points than requested (the region is written), a wave set name refused or
     already holding a set (also before the sample is computed), the posterior's options without
     --posterior, --walkers below twice the searched parameters, a --posterior-seed above 2**32 - 1,
     a --truth file unreadable or not giving every searched parameter a value in its range (each
     before the sample is computed), fewer distinct starts than walkers (after the sample is
     computed, before anything is written; the message names a larger --n), a locked store
  2  anything else: a usage mistake (a negative seed, --n, --runs, --holdout, --substeps,
     --walkers, --ess, --min-draws or --max-steps below 1 among them), an internal error
For benchmark:
  0  every run succeeded and benchmark.json is written
  1  a refused input, before any set is stored: an invalid calibration spec, parameter metadata
     or fit definition, a refused extension file, a store that does not exist, a region
     directory without region.json, posterior.json or posterior-draws.npz (refused even without
     a built ./mimic), a region of another fit definition, emulator, spec file or reducer set or
     of other searched parameters, a region SubSteps value the spec's rows cannot carry, a
     posterior whose recorded region or draws file is not the one on disk, an unknown or altered
     emulator, a stale emulator (its recorded training identity is not the one its training sets
     give under the current code: a changed run, reduction, column transform or training code;
     the identity and both values named), a tree_type whose tree files the bench cannot name,
     posterior levels without 0.68 or 0.9, --seeds not three distinct seeds or one above 9999999999,
     --generations above 99, a threshold out of range, a locked store, another refusal before any
     set is stored (its message naming the seed, generation and reason when it came from a swarm,
     such as a stored first-generation set that differs from the one recomputed now)
  2  anything else: a run failed or had no reduction (benchmark.json is still written, the run
     listed with its reason; a failed run is reused as a failure on a rerun, never re-run; to
     retry failed runs, run a new benchmark with new --seeds); a store error before any set is
     stored (a missing executable, unreadable inputs), as for run; a swarm stopped after a set is
     stored (the store locked by another command between its steps, a stored generation set that
     differs from the one recomputed now because the swarm's inputs or an earlier generation's
     stored run outcomes changed, another refusal, a fatal error of the run command, or a
     generation whose run keys would be planned with another executable, inputs or reducer set,
     refused before its runs; the seed, generation and reason are named) or an interruption
     (SIGINT or Ctrl-C at any step, SIGTERM during a run command; SIGTERM outside one is not
     handled); in both benchmark.json is not written (an interruption after it is written says
     so), and the sets and runs stored remain and are reused; a usage mistake (a negative seed,
     --size, --generations or --workers below 1 among them); an internal error
  A change to what the run keys or scores rest on gives a new benchmark directory. After a rebuild
  or changed trees use new --seeds: the same seeds reuse the stored sets and stop, with exit 2,
  where a generation diverges. After a reducer edit or a scoring-code change (an edited column
  transform, or the training code) the region is stale and refused (exit 1): refit the emulator
  (emulate) and recompute the region with its posterior (region --posterior), since new --seeds
  alone would reuse the stale region
For check:
  0  check.json is written, or already holds the same bytes (whatever the statistics' verdicts)
  1  a refused input: an invalid calibration spec, parameter metadata or check definition (a
     statistic not held back, a weight or an implausibility_cut, a masked point without a finite
     value or sigma), a refused extension file, a --run that is not a run key, a --benchmark file
     unreadable, of another layout or spec file or without a best run key, a store that does not
     exist, a run not stored, not verified or without a reduction under the spec's reducer set, a
     check.json already holding other content, a locked store
  2  anything else: a usage mistake (both or neither of --run and --benchmark among them), an
     internal error
For confirm:
  0  the confirmation run is verified and reduced, and confirm-<h>.json is written or already
     holds the same comparison
  1  a refused input, before its set is stored: an invalid calibration spec or parameter metadata,
     a refused extension file, a store that does not exist, a box outside the simulation's files or
     equal to the spec's own, a --benchmark file unreadable, of another layout or spec file,
     without a best point or not the benchmark.json the store holds in its directory (a copy
     elsewhere included), a recorded point the spec no longer maps to the recorded values, a best
     run key the spec no longer plans for that point on its own box (a rebuild, changed tree files
     or template since the benchmark), a best run not stored, not verified or without a reduction,
     a tree_type whose tree files the bench cannot name, a confirm-<h>.json already holding a
     confirmation run planned with another executable, inputs or reducer set, or that is not a
     confirmation file (not JSON, not a JSON object, or without a runs.box mapping; nothing is
     run), a locked store. The --benchmark file is the store's own by file, whatever its spelling:
     a relative, symlinked or case-variant path to it is accepted
  2  anything else: a usage mistake (--box not two comma-separated non-negative integers, or
     --timeout-s not positive, among them, each before anything is stored); a missing executable or
     an unreadable input of either box; after the set is stored, a store locked between the steps or
     another refusal of the run command, a failed run or one without a reduction or that cannot be
     read or compared, a changed input, an interruption, or a confirm-<h>.json already holding
     another comparison (the set and run stored remain and are reused); an internal error
For rescore:
  0  rescore.json is written (no candidate, or an empty region, included); no Mimic run is started
  1  a refused input: an invalid calibration spec, parameter metadata or fit definition, a refused
     extension file, a store that does not exist, an unknown or altered emulator, an emulator of
     another reducer set or inputs, training data whose identity is not the emulator's recorded
     one (a stale emulator), --substeps refused as for sensitivity, --n not a power of two, a seed
     above 2**32 - 1, a tree_type whose tree files the bench cannot name, a locked store. A stored
     run whose record holds attempts that cannot be read is counted among the incompatible runs
     under the store's "malformed run record" reason, and the scan goes on
  2  anything else: a usage mistake (a negative seed, --n or --substeps below 1 among them), a
     missing executable or an unreadable input, the store's run count changed during the rescore
     (nothing written), an internal error
For report:
  0  report.md, report.json and the figures are written under --out
  1  a refused input, before anything is written: an invalid calibration spec, parameter metadata
     or fit definition, a refused extension file, a store that does not exist, an --out that
     exists or lies inside the store, a --width-threshold outside (0, 1], an input file
     unreadable or not of its command's layout (a missing field, or not a number or a flag where
     the report reads one), an input whose spec SHA-256, fit-definition identity, reducer-set
     identity or searched parameters are not the spec's and fit definition's, a region directory
     without region.json, region.npz, posterior.json and posterior-draws.npz or whose archives
     are not the ones its JSON records, a benchmark of another region, posterior or emulator, a
     sensitivity analysis not under the store's directory of its emulator or of another emulator
     or other inputs, a check of another run than the benchmark's best, a confirmation without
     --benchmark or of another benchmark or best run, a locked store
  2  anything else: a usage mistake, an internal error (a fault in rendering included)
"""

import sys

# The script's own directory is on sys.path, so the package beside it is found.
from mimic_bench.cli import main

if __name__ == "__main__":
    sys.exit(main())
