# Mimic Bench: Reference

**Purpose**: The stored files' fields and formats, and each command's refusals, for a reader who needs to read a store from a script, interpret a field, or understand why a command refused. Nothing here is needed to run a calibration: the [manual](README.md) covers that, and `<command> --help` covers each option.

## Contents

1. [Stored files](#stored-files)
2. [Targets and conversions](#targets-and-conversions)
3. [Code versions](#code-versions)
4. [Refusals by command](#refusals-by-command)

## Stored files

Every JSON document the bench writes is read back through one reader, `mimic_bench.store_files.read_json_object`, unless a reader of its own is named in the manual's [Building on the bench](README.md#stored-files-a-script-may-read). Fields are listed at the top level, with the parts of nested blocks a reader is likely to need. A field marked *(note)* holds a sentence stating a rule, for a human reader.

### Store layout

```text
<store>/.lock                    held by one writing command at a time (host, PID, start time)
<store>/inputs-hash-cache.json   the tree files' SHA-256 by resolved path, size and mtime
<store>/lineage.json             the binaries whose runs are the store's executable's
<store>/adoptions/<trial>/       adopt's trial stores, one per invocation, never reused or deleted
<store>/manifest.sha256          every file under runs/ and designs/
<store>/designs/<set>.csv        a design set's rows
<store>/designs/<set>.json       its provenance (seed, set index, size, mapping, library versions;
                                 for a proposed set, its kind, CSV SHA-256 and the caller's record)
<store>/runs/<key>/run.yaml      the run file of the latest attempt
<store>/runs/<key>/mimic.log     its stdout and stderr
<store>/runs/<key>/record.json   the key's fields, every attempt, the rows mapped to it, the
                                 reductions present
<store>/runs/<key>/reductions/<reducer-set id>.json   one reduction; NaN written as null; its
                                 last key, environment, records the reducing process
<store>/output/<key>/            raw output while it is reduced; kept only when marked keep
<store>/emulators/<id>/          emulator.json, model-NNNN.joblib, environment.json, validation/,
                                 sensitivity-ss<N>-<hash>.json and .md
<store>/regions/<dir>/           region.json, region.npz, posterior.json, posterior-draws.npz,
                                 predict-<h>.json and .md
<store>/benchmarks/<dir>/        benchmark.json, confirm-<h>.json
<store>/checks/<dir>/            check.json
<store>/rescores/<fit id>/       rescore.json
```

`regions/`, `benchmarks/`, `emulators/`, `checks/` and `rescores/` are outside the store's manifest, which covers `runs/` and `designs/` only. Each analysis file records instead the SHA-256 of the files it rests on.

### The run key

The run key is the SHA-256 of a canonical JSON of: the model and simulation; the first and last tree file; `SubSteps`; the run file's parameter vector (every `modules.parameters` value as the run file writes it, a searched one as `repr` of its float); the SHA-256 of the whole run file with its output directory set to a placeholder (so the module pipeline, the snapshot list and every other key are covered); the store's executable SHA-256 (its lineage's origin); and `inputs_sha256`.

`inputs_sha256` hashes the SHA-256 of each tree file the runs read and of the scale-factor list: for `lhalo_binary`, files `first_file` to `last_file`; for `horizontal_hdf5`, one `snapshot_NNN.h5` per scale factor (the reader never opens the dataset's `forests.h5`). Tree-file hashes are cached in `inputs-hash-cache.json` by resolved path, size and modification time.

The inert control is not in the key, so design rows that differ only there share one run.

### Run files and verification

Each run file is the template with only these written: the output directory, the tree-file range (the box), `SubSteps` (the design row's, or the template's when held), the snapshot list (the sorted union of the statistics' snapshots) and the searched parameters. The template's output file name is kept, and its output format must be HDF5. A template that sets `simulation.config` is refused before any run, since the bench reads and records only the package's own simulation config.

A run is trusted only from what it recorded: its exit status, the run-file MD5 in `metadata/version_info.json` against the bytes written, `RunProperties` (`ModelName`, `SimulationName`, `FirstFile`, `LastFile`, `SubSteps` and the `Parameters` table) and a group for every snapshot of the snapshot list. Its `Hubble_h` and `BoxSize` must agree with the spec's. Before a command, after each run and after the command, the tree files, the executable, the template, `simulation_info.yaml`, the model package's data files, the scale-factor list and Mimic's two helper modules are checked; any change stops the command (exit 2).

### Run-time inputs

A run also reads files its key does not hash: the simulation's `simulations/<simulation>/simulation_info.yaml`, and the model package's data files (every file below `models/<model>/modules/` that is not hidden, not under `_tests` or `__pycache__`, not a `.c`, `.h`, `.md`, `.txt`, `.py` or `.yaml` file and not an editor or patch leftover: for `sage16` and `sage26`, the `.cie` cooling-function tables). Directory links are followed; a link whose target is missing is no data file.

Each new attempt records their SHA-256 in `record.json` under `run_inputs`, by role: `simulation_info`, hashed from its parsed content without the two path-valued keys `input.simulation_dir` and `input.snapshot_list_file` (so a comment or layout edit changes nothing), and `data:<path>` for each data file, hashed from its bytes. A run whose latest attempt records none is never compared with the current run-time inputs, and reusing it does not record them.

### Reuse in full

For each key a command needs, in order:

- A record whose latest attempt records `run_inputs` other than the current ones, and of which any attempt passed (`verified`, or `failed` only by a reduction), is a failed key, reported as `run-time inputs changed:` with each changed role and both hashes. It is looked for before any run starts, and it stops the whole command: no other key is run or reduced, while stored keys are still reported, and `run` exits 2. It is never re-run, even with `--retry-failed`, since its reductions were made under the superseded inputs: restore the file, or use a new store. A key whose attempts all failed, were `unverified` or were `interrupted` holds no reduction and is re-run under the rules below, recording the current inputs.
- A record whose latest attempt passed and holds a reduction under the requested reducer set is reused.
- A key whose latest attempt failed for this command (its run, or its reduction under this reducer set) is reported, skipped and counted, and `run` exits 2; `--retry-failed` re-runs it as a new attempt.
- A run whose raw output was kept is verified again and reduced from the kept output under a new reducer set. Kept output is verified against the stored `runs/<key>/run.yaml`, so it survives a moved or remounted store.
- A verified run without the requested reduction and with no kept output is re-run as a new attempt.
- An `unverified` or `interrupted` latest attempt is re-run.
- A record whose attempts cannot be read is reported as `malformed run record: <path>`, never re-run, and left unchanged: archive the record by hand to run the key again.
- A `record.json` that exists but cannot be read (truncated, not JSON, not an object, another key's, a directory, a dangling link, or refused by the operating system) is reported as `unreadable run record: <path>`, never re-run, and left unchanged with its directory: archive the directory by hand.
- A key with no record is run; leftovers of an interrupted run are removed first, never trusted.

No command reads runs it does not plan, except `rescore`, whose answer is every stored run, and, in a store that has no lineage yet, `adopt` and `plant build`, which read every record's executable.

### The manifest

`manifest.sha256` lists every file under `runs/` and `designs/` as `<sha256>  <relative path>` per line, sorted by path. It is updated once per storing step, when the step ends, however it ends: once per command for `run`, once per round for `benchmark`, and once for each proposed set or region wave stored on its own. Only the lines under each run key the step wrote and under `designs/` are recomputed. A file that cannot be read is left out, and the command prints `manifest: N files could not be read and are not listed`. A missing or malformed manifest is rebuilt in full by the next command that writes to the store (a `region` without `--propose-wave` writes only under `regions/` and does not rebuild it).

### The lock

`<store>/.lock` is created exclusively and removed when the command ends, interrupted or not. SIGINT, SIGTERM and SIGHUP are handled; SIGKILL cannot be. Commands that only read (`report`, `compare`, `trend`, `posterior-agree`, `plant score`) take no lock.

### `lineage.json`

`{"format_version": 1, "members": [...]}`. The first member is the origin, `{sha256, role: "origin", utc}`; each later member is a binary `adopt` admitted:

| Field | Meaning |
|---|---|
| `sha256`, `role` (`adopted`), `utc` | The binary, and when it was admitted. |
| `git_commit`, `version` | As the first evidence run recorded them. |
| `adoption.evidence` | `{source, set, rows, keys}`: the store, the design set, the evidence rows and their stored run keys. |
| `adoption.statistics.<name>` | `compared` (values compared), `finite_column_values` (or `finite_stored_values` for a kind without a column transform) and `max_abs_difference`. |
| `adoption.reducer_set_identity`, `adoption.run_inputs` | What the comparison was made under. |
| `adoption.bench` | `{commit, libraries, platform}` of the bench that adopted it. |

The first command that writes runs to a store without the file writes it before any design or run: the binary is the origin when the store holds no run, or the one executable its records carry when that is the binary. A store whose records carry another executable is refused, naming `adopt`; one whose records carry two is refused naming each with its run count. The file is in no manifest and no hash. Each new attempt records the binary that made it under `executable_sha256`.

### Design sets

A spec design set is a scrambled Sobol sample (`scipy.stats.qmc.Sobol`, seeded from `design.seed` and the set's position in `sets`), of which the first `size` points of the smallest power-of-two sample are kept. The CSV columns are `row_id` (`<set>-NNNN`, counting from zero), `u_<name>` and `<name>` per searched parameter, `u_SubSteps_drawn`, `u_SubSteps` and `SubSteps` when SubSteps is a range (only `SubSteps` when it is fixed; none when it is held), `u_<inert>` and `<inert>`, and `keep`.

Every reader of a stored set rebuilds a spec set and compares it with its CSV, and checks a proposed set's CSV against its recorded SHA-256 and every row against the spec's current mapping, bit for bit.

**Design mappings.** `designs/<set>.json` holds `mapping: 2`; a file with no `mapping` (or a CSV stored without its JSON) is mapping 1. Mapping 1 maps a log-scale coordinate with the C library's `log10` and power, whose last bit can differ between platforms, and maps a drawn SubSteps coordinate over `[low, high]`, so the two end integers get half cells. Mapping 2 maps a log-scale coordinate in 40-digit decimal arithmetic, the same on every platform for the same Sobol coordinates, and maps a drawn SubSteps coordinate over `[low - 0.5, high + 0.5]`. A linear coordinate maps the same under both. A stored design keeps its own mapping and run keys, and `confirm` rebuilds a benchmark's best point under its set's mapping.

### Run records and reductions

`record.json` holds the key, its `key_fields` (the fields the run key hashes), every attempt (its status, the binary that made it under `executable_sha256`, its `run_inputs` when recorded), the rows mapped to the key and the reductions present. A reduction file's last key, `environment`, records the reducing process (the bench's commit and local changes, library, BLAS/LAPACK and Python versions), so the manifests of the same runs reduced on two machines differ.

### `emulator.json`

`<store>/emulators/<id>/`, the id being the SHA-256 of `emulator.json`. Beside it, one `model-NNNN.joblib` per column and `environment.json` (the fitting process's versions: provenance outside the id, neither read nor required by a load).

| Field | Meaning |
|---|---|
| `format_version` | 3. An emulator of an earlier format is refused at load: refit it. |
| `libraries` | The versions a load checks before unpickling. |
| `inputs` | The emulator's inputs, in order. |
| `columns`, `supported`, `unsupported` | Every column; the supported ones; each unsupported one with its `reason` and `finite_fraction`. |
| `floored` | Columns whose training variances were floored. |
| `models[]` | Per supported column: `statistic`, `label`, `file`, `sha256`, `n_fit`, `y_mean`, `y_sd`, `nugget` (fitted), `calibrated_nugget` (the one used), `calibration`, `hyperparameters`. |
| `models[].calibration` | `lambda` (the variance scale), `flag` (`solved`, `undetermined`, `upper`, `too_few_rows`; `lower`, which no fit writes, is read and used as recorded), `set`, `finite_rows`, `rows`, `dropped`, `f_at_1` (the uncalibrated ratio), `reason`. |
| `settings` | The fit's settings and `workers`. |
| `training` | `identity`, `sets`, `runs` (key, set, row), `keys`, `excluded` (with reasons), `code`; `options` when `--min-finite-fraction` or `--floor-empty` differ from the default; `count_floored` with `--floor-empty`. |
| `reducer_set_identity` | The reducer set the training values were reduced under. |

### Validation records

`<store>/emulators/<id>/validation/<fit identity>/<set>.json`, named by the full fit-definition identity, replaced by a validation of the same set under the same fit.

| Field | Meaning |
|---|---|
| `format_version` | 3. A format-2 record is read as `not judged` and never admits an emulator: validate the set again. A `validation-<set>.json` beside the directory is never written and never admits an emulator; `sensitivity` lists it as `not judged`. |
| `emulator`, `held_out_set`, `reducer_set_identity` | What was validated. |
| `fit_definition` | `name`, `source`, `identity`, `implausibility_cut`. |
| `held_out` | `keys`, `runs` (key, set, row), `excluded` (with reasons). |
| `masked_columns` | `declared`, `emulated`, `with_real_data`, `dropped` (with reasons). |
| `measures` | Per group the coverage with its run-clustered 95% interval, per column the sharpness and pairs, the joint false exclusion with its exact 95% interval, per-bin failures and widths. |
| `measures.bins` | Only when the fit declares `substeps_bins`. Per `SubSteps` bin: `bin` (its index from 0), `u_SubSteps` (its interval `[k/K, (k+1)/K]`, half-open but for the last), `substeps_min` and `substeps_max` (the smallest and largest `SubSteps` among its held-out runs; every bin holds at least one run, because a set that leaves one empty is refused), `runs` and `groups` (each group's measures, shaped as under `measures.groups`). The text `not applied: the spec holds SubSteps` when the emulator has no `u_SubSteps` input. |
| `thresholds`, `verdict` | The criterion and the verdict (`status`, `marginal`, each clause with its value, threshold, pass and marginal flags, and pairs); both null without a criterion. A `bin_group` or `bin_coverage` clause also carries `bin`, its bin's index; no other clause does. A `bin_group` clause's `value` is the group's pairs in the bin, against 200; it also fails with fewer than 30 distinct held-out runs with a value in the group, even when its pairs reach 200. That run count is the bin's group measures' `false_exclusion_information.denominator` under `measures.bins`. A fitted group with no emulated masked column has no entry in a bin's `groups`, and its `bin_group` clause fails with `value` 0: an absent group entry means zero pairs and zero runs. |

A command that uses an emulator records the gate's result in its own output under `validation`: `{status, records: [{set, file, sha256, verdict, marginal}], reason}`, with `status` one of `passed`, `not judged` or `overridden`, and `reason` only for an override (`no record`, `a failed record` or `a record of an earlier format`).

### Sensitivity analyses

`<store>/emulators/<id>/sensitivity-ss<SubSteps>-<settings hash>.json` and a `.md` beside it. Its fields are `emulator`, `spec`, `reducer_set_identity`, `settings` and `settings_sha256`, `thresholds`, `free_inputs`, `conditioned`, `main_design`, `draw_design`, `grid`, `inert_inputs` and `statistics` (per column, each input's indices with their spread over the draws, its main-effect curve and its classification). The Markdown holds one table per statistic, and the "acts only together" role appears only in these two files.

### `region.json` and `region.npz`

The directory is `<store>/regions/<fit id>-<emulator id>-ss<SubSteps>-<settings hash>/`, the settings hash being the first 12 hex digits of the SHA-256 of the canonical JSON of `n`, `seed`, `substeps` and `inert`. A written region is never replaced: a rerun with the same settings is refused before the sample is computed. So `--propose-wave` is given in the call that writes the region, and each wave's region takes a new `--seed`.

| Field | Meaning |
|---|---|
| `format_version` | 2. Version 1, which names the rule-of-three value `best_attainable.rule_of_three_upper_bound`, is also read; any other version is refused. |
| `spec`, `fit_definition` | Each file's source and SHA-256; the fit's name, identity and cut. |
| `reducer_set_identity`, `emulator`, `training` | What the region rests on (`training`: identity and sets). |
| `validation` | The emulator gate's result. |
| `settings`, `settings_sha256_12`, `conditioned`, `searched` | The sample's settings, their hash, the conditioned inputs and the searched parameters. |
| `noise_approximation` *(note)* | The nearest-run noise approximation. |
| `masked_columns`, `warnings` | Declared, emulated and usable columns (with each column's `sense`); the fewer-than-three warning. |
| `volume` | `fraction`, `non_implausible`, `sample`, `interval`, `interval_method`, `interval_scope` ("sampling only, this emulator"). |
| `ranges`, `bounding_box` | Each parameter's non-implausible range in unit and physical coordinates; null when the region is empty. |
| `grids` | The pair grid (`cells`, 20) and the parameter pairs, whose counts are in `region.npz`. |
| `shipped`, `best_attainable` | The shipped point's implausibilities; the best attainable point when the region is empty, with the rule-of-three value `3 / n` on the volume fraction, as `rule_of_three_value` (a 95% upper bound for independent uniform draws, not a guaranteed bound for the region's scrambled Sobol sample). |
| `columns_of_npz`, `npz` | The columns of `region.npz`, and its file name and SHA-256. |
| `change` | With `--previous`: the relative volume change, both intervals and, with `wave_stop_change`, `stop_below` and `stop_met` (null when undetermined). |
| `wall_seconds` | The time taken. |

`region.json` records the SHA-256 of `region.npz`, of the spec and of the fit-definition file. `region.npz` holds each sample point's second-largest and largest implausibility and the columns they came from.

### `posterior.json` and `posterior-draws.npz`

Written beside `region.json` by `region --posterior`. Format 4; `benchmark`, `report`, `predict`, `compare`, `trend` and `plant score` also read format 3 (a fixed step-size mixture in place of the adaptation, the resets without their mode-loss check, no settling) and format 2 (one step size, no resets), and refuse any other format. Readers do not validate the adaptation, reset and settling fields.

| Field | Meaning |
|---|---|
| `region` | `region.json`'s path and SHA-256. |
| `spec`, `reducer_set_identity`, `fit_definition`, `emulator`, `training`, `region_settings` | Copied from the region. |
| `conditioned`, `searched`, `sampled` | What the posterior conditions; the searched parameters; every sampled coordinate (the searched, then the inert one). |
| `inert` | The inert coordinate's `name`, `input`, `column` in the chain (the last), `region_value` and a *(note)*. |
| `settings` | `walkers`, `ess_target`, `min_draws`, `max_steps`, `burn_fraction`, `posterior_seed`, `chunk_steps`, `check_factor`, `check_rule`, `min_chain_taus` (50), `rhat_max` (1.1), `max_stored_steps` (30,000), `move` (`differential_evolution`), `de_scale`, `de_jitter`, `de_noise`, `accept_target` (0.2), `adapt_steps` (5,000), `adapt_until_step` (the last step of the adaptation: the smaller of `adapt_steps` and the step limit's burn-in), `adapt_interval` (50), `adapt_gain` (2), `adapt_factor_bounds` (0.001 and 1), `adapt_rule` *(note)*, `settle_taus` (5), `window_c`, `reset_steps` (5,000), `reset_until_step` (the last step a walker may be reset: the smaller of `reset_steps` and the step limit's burn-in), `reset_delta_logp` and `reset_delta_rule` (`sqrt(D / 2)`), `reset_stall_steps` (the chunk), `reset_rule` *(note)*; `senses` when a likelihood statistic is a limit. Readers also accept stretch-move records, which carry `stretch_scale` in place of the differential-evolution fields. |
| `levels` | The interval levels (0.68, 0.9, 0.9974). |
| `likelihood`, `likelihood_noise`, `noise_approximation`, `prior`, `prior_support`, `region_reach` *(notes)* | The likelihood and prior as used. |
| `weights` | Each column's weight. |
| `region_empty` | Whether the prior is the whole box. |
| `starts` | How the walkers started, and how many took the region's inert value. |
| `convergence` | `estimator` *(note)*, `steps`, `burn_in_steps`, `retained_steps`, `retained_draws`, `stored_thinning`, `acceptance_fraction`, `stopped`, `converged`, `draws_short`, per coordinate `tau`, `window`, `window_found`, `ess`, `chain_taus`, `rhat`, `shortfall` (each coordinate's `name`, `reason` and `kinds`), `adaptation` (`step_factor`, the adapted fraction of the full step the retained chain used; `last_update_step`, 0 with none; `retained_acceptance`), `resets` (`count`, `last_step` (0 with none), `events` (each reset's `step`, `walker`, `source`, `chunk_mean_logp`, `median`, `accepts`, `position_before`, its unit coordinates before the copy, and `logp_before`), `skipped` (each chunk that reset none, half or more flagged: its `step` and `flagged`), `mode_loss` (null with no reset; else its `rule` *(note)*, `flagged`, the count, and per reset its `step`, `walker`, `distance` to the nearest stored retained draw and `radius`, both in retained standard deviations, `logp_quantile` and `flagged`) and a *(note)* of the resets' bias, the one statement of it) and `settled` (`last_change_step`, the last reset or adaptation update; `taus`, the burn-in after it over the largest `tau`; `required_taus` (5); `met`). |
| `summary` | Per coordinate its mean, mode and intervals; the strong pairs. |
| `truth` | With `--truth`: the truth file's SHA-256 and each coordinate's CDF value on the whole chain and each half (recorded here, never printed). |
| `npz` | `posterior-draws.npz`'s name and SHA-256. |

`posterior-draws.npz` stores the retained chain thinned to at most 30,000 steps (every k-th, `k` recorded as `convergence.stored_thinning`); the summaries use the whole retained chain.

### `benchmark.json`

`<store>/benchmarks/<fit id>-<settings hash>/benchmark.json`, format 3; `check`, `confirm` and `report` refuse another version.

| Field | Meaning |
|---|---|
| `spec`, `fit_definition` | Each file by one canonical spelling beside its SHA-256; the fit's name, identity and cut. |
| `reducer_set_identity`, `emulator`, `validation` | What it rests on, and the emulator gate's result. |
| `region`, `posterior` | Each file and its SHA-256, their settings, the region's bounding box, and the posterior's levels and `convergence` (`converged`, `draws_short`, `shortfall` names and kinds and, from a format-4 posterior, `settled`: the posterior's block of `last_change_step`, `taus`, `required_taus` and `met`). |
| `settings` | `seeds`, `size`, `generations`, `start_rule`, `search`, `polish`, the thresholds, and `run_keys_from`. |
| `settings.run_keys_from` | What fixes the runs and scores: the executable's SHA-256, `inputs_sha256`, the reducer-set identity and the scoring code's SHA-256. |
| `substeps`, `searched`, `libraries`, `score_rule` *(note)* | |
| `best` | The best run: its seed, key, unit and physical point, `score`, `score_breakdown`, `consistency`, `label`, `on_face` (per parameter `lower`, `upper` or null) and `outside_region_box` (signed distance in box widths per parameter outside the region's bounding box; null for a zero-width box). |
| `classification`, `constrained` | Each parameter's posterior width and constrained and degenerate flags. |
| `agreement` | `best_scores`, `lowest`, `spread`, `allowed`, `score_null_fraction`, `scores_agree`, per judged parameter its values, spread, 68% width and `agree`, `agree`, the `null` control (its best scores and spreads), `vacuous`, and `tightening` (each spread over the null's; null where undefined). |
| `verdict` | `searches` (`agree` or `disagree`), `differ`, `vacuous`, `vacuous_reason`, `best`. |
| `failed_runs` | Count, and each failed run's key, set, row and reason. |
| `swarms` | Per search its polish starts and shortfall, each polish's sets, runs, iterations and stop record, where its best came from, and its history in canonical order, each evaluation with its `phase`. |

The settings hash covers the region and posterior files, the emulator, the seeds, size and generations, the thresholds, the start rule's version, the search's and polish's settings, and `run_keys_from`. The proposed sets are named `sw-<g>-s<seed>-gNN` (a generation) and `sw-<p>-s<seed>-k<j>-pNN` (start `j`'s polish batch); the set names do not cover `run_keys_from`, and `<p>` does not cover the number of starts or the caps, so a benchmark at another k or caps reuses the sets and runs it shares with an earlier one.

**A change underneath a benchmark.** A rebuild, changed trees, or a change to the reducer set or the scoring code gives the benchmark a new directory but not new set names. After a rebuild or changed trees, the same `--seeds` reuse the stored sets and stop where a batch diverges, so such a benchmark needs new `--seeds`. A change to the reducer set or the scoring code also makes the region stale, and the benchmark refuses it before any run: refit the emulator and recompute the region with its posterior; new `--seeds` alone would reuse the stale region. The run-time inputs read before the emulator check are held across every round: an edit after that check, or between rounds, stops the benchmark (exit 2) before the round runs.

**A rerun.** The content is deterministic in its inputs. A rerun on a full store makes no run and reports `unchanged (already written)`. A rerun is compared without the input files' paths, the fit file's SHA-256, `validation`, `libraries`, the rule prose (`score_rule`, `manifest`), `agreement.tightening`, `best.outside_region_box` and `posterior.convergence.settled`; any other difference is refused (exit 1), before any search when the field is known then, otherwise after the searches replay from the store. A benchmark may record the absolute agreement rule's `score_margin` and `score_fraction` in place of `score_null_fraction`; its readers report it as recorded, and `benchmark` writes only `score_null_fraction`.

### `check.json`

`<store>/checks/<check id>-<run key>/check.json`: `format_version`, `spec` (source and SHA-256), `reducer_set_identity`, `check_definition` (name, source, SHA-256, identity), `run`, `scoring_code_sha256`, `check` and a *(note)*. `check` holds the run key, the rule *(note)*, the limits (`chi2_per_point_limit` 1.5, `sigma_limit` 3) and per statistic `points_from`, `denominators`, `chi2`, `chi2_per_point`, `points_beyond_sigma_limit`, `passes` (null with no point), `without_model_value`, `without_real_data` and each point. A rerun compared without the source paths and the check file's SHA-256 writes nothing when equal and is refused when it differs.

### `confirm-<h>.json`

Beside the benchmark. `<h>` covers the comparison's inputs and the rule version, so a confirmation under another rule is a different file.

| Field | Meaning |
|---|---|
| `format_version`, `rule_version` (2), `rule` *(note)* | |
| `fit`, `spec`, `benchmark` | The fit's name and identity; the spec's source and SHA-256; the benchmark's file, SHA-256 and directory. |
| `set`, `inert_seed`, `substeps`, `searched`, `unit`, `physical` | The one-row proposed set `cf-<h>` and the point. |
| `spec_box`, `box` | Each box's `first_file`, `last_file`, `n_files`, `total_files`, `volume_mpc3_h3`. |
| `runs`, `scoring_code_sha256` | The two runs; the scoring code. |
| `scores` | `spec_box` and `box`: each run's `total`, `per_statistic` and `floored` columns under the fit. |
| `statistics` | Per statistic `columns`, `compared`, `floored`, and the largest absolute difference in each unit (`largest_abs_difference_sigma`, `largest_abs_difference`, `largest_abs_difference_obs_sigma`) with its column. |
| `columns` | Each column's `difference` (output units), `difference_sigma` (in the larger noise sigma) and `difference_obs_sigma` (in the fit's observational sigma; null for an unmasked column), with its floored flag. |

### `rescore.json`

`<store>/rescores/<fit id>/rescore.json`, replaced by a rerun: `format_version` (2: the `region` block's best attainable point holds its rule-of-three value as `rule_of_three_value`), `spec`, `fit_definition`, `emulator`, `validation`, `training` (identity), `libraries`, `region` (its settings, volume, columns, ranges and best attainable point), `compatible_with` (model, simulation, box, SubSteps, `executable_sha256`, `inputs_sha256`, `run_inputs`, `held_fixed`, reducer-set identity), `scoring_code_sha256`, `store_runs` (`before`, `after`, `scanned`), `candidates` (count and each with its score), `incompatible` (count, `by_reason`, each run), `best` (key, parameters, score, breakdown, consistency, label; null with no finite score) and a *(note)*.

### `report.json`

Under `report --out`, beside `report.md` and `figures/`: `format_version`, `spec` (source and SHA-256), `reducer_set_identity`, `fit_definition`, `settings` (`width_threshold`, `r_threshold`), `inputs` (each tag's file and SHA-256) and a *(note)*. `report.md`'s Sources table resolves each tag to the file's path relative to the store and its SHA-256.

### `compare.json`

Under `compare --out`, beside `compare.md`. Format 3. Every difference is B minus A and every ratio B over A; a value with no meaning is null.

| Field | Meaning |
|---|---|
| `note` *(note)*, `files` | Every file read, by side and tag, with its SHA-256; the correspondence file, when given, under `correspondence`. |
| `inputs` | Per side the spec SHA-256, fit identity, reducer-set identity, emulator, region settings and conditioned inputs, and benchmark settings. |
| `parameters` | `same` (every searched parameter of each side in a compared pair, A's i-th with B's i-th), `compared` (A's names of the compared pairs), `pairs` (each compared pair as `a`, `b` and `reason`, null for a pair made by name), `correspondence` (null, or the file and its SHA-256) and `not_compared`: each searched parameter in no compared pair, with `name` (A's name, or B's for a row of side B only), `name_b` (B's name, null for a row of side A only), `why`, `reason` (a declared pair's reason, otherwise null) and each side's summary under the keys `a` and `b` (each `scale`, `range` and `intervals`; null on the side the row names no parameter for). |
| `regions` | Volumes, counts, intervals, difference, ratio, overlap, the projected-shape total variation per pair against its null (judged pairs only), and, when paired, the Jaccard index and the volume difference's interval; otherwise `unpaired` and why. |
| `posteriors` | Per compared coordinate (`name` A's, `name_b` B's) the intervals, widths, overlap, median shift in A's 68% widths, the Wasserstein-1 distance beside each side's split-half distance; each side's `converged`, lowest ESS and `stored_thinning`. |
| `validation` | Each side's region and benchmark validation blocks, whole. |
| `benchmarks`, `checks`, `confirmations` | When given: best scores and their difference, best-point distances and shifts (per compared pair, `name` A's and `name_b` B's), each side's agreement and null; the checks' chi-squared per point; the confirmations' largest differences, rule versions and boxes. |

Each section names under `from` the files its numbers were read from, with their SHA-256. A withheld section is replaced by a string giving the reason; a withheld number is null, with its reason under its section's `withheld`. The paired volume interval is a nominal 95% binomial interval on the sampling only.

### `trend.json`

Under `trend --out`, beside `trend.md`. Format 1. Each entry is set against the reference entry: the median shift is the entry minus the reference, Wasserstein-1 is an unsigned distance between the entry's and the reference's stored draws, and each split-half distance compares the two halves of one chain; nothing is a verdict.

| Field | Meaning |
|---|---|
| `format_version` | 1. |
| `note` *(note)*, `reference` | How to read the shifts and the noise references; the reference entry's `SubSteps`. |
| `shared_emulator`, `same_columns`, `same_executable` | Whether every entry's region names one emulator (provenance only), whether every one used the same usable columns, and whether every entry's store names one executable (provenance only; null when any store has no lineage, false for different origins, which may be two builds of one source). |
| `numerics` | The numerics settings the entries' shared run-file template states (the spec's held `TimestepScheme`, `MinDynamicSubsteps`, `MaxDynamicSubsteps` and each `modules.rate_integration.<name>`), a list of `{key, value}`; empty when the template states none. Under a dynamic scheme `SubSteps` is a resolution per dynamical time, and `MinDynamicSubsteps` and `MaxDynamicSubsteps` bound the substep count it gives. |
| `files` | Each entry's input files, keyed `ss<SubSteps>.<tag>` (`spec`, `template`, `ranges`, `fit`, `region`, `region.npz`, `posterior`, `draws`), with their SHA-256; a store's `lineage.json`, read only for `executable`, is not among them. |
| `entries` | In increasing `SubSteps`: `substeps`, `spec` (file and SHA-256), `region` (the directory), `emulator`, `executable` (the origin SHA-256 of the store's `lineage.json`, null when it has none), `volume` (`fraction` and `interval`), `empty_region` (the posterior sampled the whole box), `usable_columns` (each `[statistic, label]`), `validation_status` (the emulator validation status the region recorded) and `convergence` (`converged`, `lowest_ess` and `stored_thinning`). |
| `parameters` | Per searched parameter, its `name`, `scale` and `range`, and under `entries`, per entry in the same order: `substeps`, `intervals` (each `level` and `physical` pair, from the full-chain summary), `median` (of the stored draws, physical), `non_implausible` (the region's physical range, null for an empty region), `median_shift_in_reference_widths` (in unit coordinates over the reference's 68% width; null for every entry when that width is 0, else 0 for the reference), `wasserstein1` (between the entry's and the reference's stored unit-coordinate draws; 0 for the reference), `split_half_wasserstein1` and `split_half_wasserstein1_reference` (each one's first against second half of its stored steps). |

The split-half distances measure the sampler's noise within each chain only: they exclude the emulator's error, and understate the sampler's noise when a chain has not converged.

### `predict-<h>.json` and `.md`

In the region directory. `<h>` hashes the statistics as requested, the draws, the seed, K, the region's and posterior's SHA-256 and the emulator id.

| Field | Meaning |
|---|---|
| `format_version` | 1. |
| `spec`, `fit`, `emulator`, `region`, `posterior` | The spec's SHA-256; the fit's name and identity; the region's directory and SHA-256; the posterior's and draws' SHA-256. |
| `statistics`, `draws`, `seed`, `levels`, `conditioned` | What was asked. |
| `stored_thinning` | The posterior's (`absent` when it records none). |
| `convergence` | `converged`, the `short` coordinates, `draws_short` and, from a format-4 posterior, `settled` (the posterior's block: `last_change_step`, `taus`, `required_taus`, `met`). A rerun over a file that lacks `draws_short` or `settled`, written before they were recorded, is compared without them and leaves it unchanged, with its `.md`; a file that holds them is compared byte for byte, its `.md` included. |
| `validation` | The region's validation block (`not recorded` for a region without one). |
| `note` *(note)*, `unsupported` | Unsupported columns with reasons. |
| `columns[]` | `statistic`, `label`, `unit` (the stored, transformed space), `median`, and `bands[]` of `level`, `parameter` and `predictive`. |
| `confirm` | Null, or `set` (`pr-<h>`), `rows`, `unique_runs`, `runs` (draw and key), `pairs`, `missing`, and per statistic the inside-90% and `\|z\| < 2` rates with run-clustered intervals. |

The runs started are printed, never written. The `.md` holds one table per statistic and the rates; every number in it is in the JSON.

### The plant files

**`points.json`** (`plant points`; format 1, no timestamps, so one seed gives the same bytes): `spec` and `rule` (path and SHA-256), `seed`, `mapping`, `sobol` (`dimension`, `candidates`), `libraries`, `points` (each `label`, `candidate_index`, `unit`, `physical`, `numerics` and `u_numerics_drawn` when the spec has a SubSteps range, `inert` and `distances`) and `rejections` (per point, the candidates rejected by the first reason that failed: `domain`, `shipped`, `identifiable`, `pair`).

**The build** (`plant build --out`) holds `spec.yaml`, `fit.yaml`, `truth.yaml` and `planted-run.yaml`:

- `spec.yaml` is the spec with each fitted statistic's `target` the planted run (`model_run` in the planted store) and its edges in model space under `bins.edges`, and `store` the calibration store in effect, so the planted calibration reuses the calibration's runs but not its emulators.
- `fit.yaml` is the fit with `name` suffixed `-planted-p<N>`, each `sigma_disc` 0, each `error_model` the fit's sigma of every masked column (`column_sigmas`) and each `mask` naming the same columns.
- `truth.yaml` holds each searched parameter's physical value and the inert control's, and the point's SubSteps under `run.SubSteps` when the spec has a SubSteps range.
- `planted-run.yaml` holds `run` (the planted run's key), `executable_sha256` (the binary of its latest verified attempt), `calibration_executables` (the calibration store's lineage members, or the executables its records name) and `matches` (whether the first is among them; null when the store names none). A mismatch is recorded, never refused.

**`plant-score.json`** (format 1, or 3 with `plant score --independent-region`): `inputs` (every input's path and SHA-256: the spec, fit, region, posterior, benchmark, sensitivity analysis, truth, rule, points file and the planted run's `record.json`), `point`, `planted_run` (key and store), `emulator`, `executables` (the planted run's attempt and lineage executables, and the emulator training runs' distinct ones), `validation` (the region's and the benchmark's blocks), `benchmark_flags` (`scores_agree`, `vacuous`, as the benchmark records them), `gates` (per gate `pass`, `not_tested` and its clauses, each with its value, threshold and flag), `verdict` (format 1: PASS or FAIL, printed `not tested` when it passes with something not tested; format 3: PASS, FAIL or `not tested`, as printed) and `not_tested`. `plant run` resuming reads formats 1 and 3 and refuses any other. In format 1 the recovery gate's `convergence` clause is the posterior's recorded `converged` flag. Format 3 adds the independent region's files under `inputs` (`independent_region`, `independent_region.npz`, `independent_posterior` and `independent_draws`) and judges the convergence by the posterior agreement rule: the `convergence` clause is the rules met by both posteriors (value and flag `rules_met`, threshold true; the value `not tested` when a rule cannot be judged and none is unmet, each such rule then named in the gate's `not_tested`), with `unmet` and `unjudged` per posterior, `mode` and the whole [posterior agreement record](#the-posterior-agreement-record) as `posterior_agreement`; the `agreement` clauses, one per searched coordinate, have its verdict as value and `agree` as threshold, with its `tolerance`, `largest_delta` and `largest_resolution`; a coordinate `not tested` judges nothing and is named in the gate's `not_tested`. A score of format 2 (one convergence clause holding the largest quantile difference against an absolute tolerance) is refused by `plant run`'s resume.

**`plant-run.json`** (format 1): `verdict`, and `points[]` of `point`, `verdict`, `score` (the score file's path relative to `--out`) and `sha256`.

**`plant-request.json`** (format 2; `plant run`, in `--out`, written by its first call before anything runs): `spec_sha256`, `fit_sha256`, `rule_sha256`, `points_sha256`, `train` (the sets, as given), `validate` (null when none), `floor_empty`, `min_finite_fraction` and the resolved `calibration_store` and `planted_store`. A later call into the same `--out` must give the same values. A format-1 request, which holds no training options, is read as `floor_empty` false and `min_finite_fraction` 0.95; any other format is refused.

### The posterior agreement record

What `posterior-agree` prints after its verdict line, and what `plant-score.json` (format 3) holds as `gates.recovery.clauses.convergence.posterior_agreement`. Format 2: `format_version`, `rule` *(note)*, `mode` (`converged` when both posteriors converged, else `agreement`), `verdict` (`PASS`, `FAIL` or `not tested`), `rules_met`, `quantiles` (0.05, 0.5 and 0.95), `min_chain_taus_floor` (20), `largest_excess` (the searched coordinate and quantile whose difference most exceeds its tolerance: `value`, the excess, negative when within it, `coordinate` and `quantile`), `posteriors` (`primary` and `independent`, each with its `file`, `converged`, `region_seed`, `posterior_seed`, its recorded `ess_target`, `rhat_max` and `min_draws`, `shortfall` (each coordinate's `name`, `kinds` and `reason`, as recorded), `unmet` (each condition missed, as text) and `rules_met`), `coordinates` (per searched coordinate its `name`, `pooled_width_90`, `tolerance`, `verdict` and per quantile its `quantile`, the `primary` and `independent` values, `delta`, `ess` (each posterior's indicator ESS), `resolutions` (each posterior's), the combined `resolution`, `rhat` (each posterior's split R-hat of the indicator over every walker; null when not finite), `held` (each posterior's count of walkers whose every stored draw lies on the quantile's minority side) and `verdict`) and `inert` (per posterior the inert coordinate judged against the uniform distribution: `name`, `tolerance` (0.02), `verdict` and per quantile its `value`, `delta`, `ess`, `resolution`, `rhat`, `held` and `verdict`; reported, not gated). Each `posteriors` entry also has `unjudged` (each condition the record cannot show, as text), and `rules_met` is false when either list is not empty. The quantiles are of the stored draws (`posterior-draws.npz`, the retained chain, thinned when long) in unit coordinates. A record without `format_version` is format 1 (one absolute tolerance, no Monte Carlo error, `pass` in place of `verdict`).

### The plant rule file

A YAML file read by the strict loader: a missing or unknown key is refused, naming it. Every key is required but `points.fixed`, `gates` (which `plant points` ignores) and `gates.recovery.containment_level` (default 0.90); `points.numerics` is required exactly when the spec has a SubSteps range. Three rules are shipped, each for one spec and none a default: `specs/sage16-plant-rule.yaml` for `sage16-calibration.yaml` (one point), `specs/sage16-substeps-plant-rule.yaml` for `sage16-substeps-calibration.yaml` and `specs/sage26-millennium-plant-rule.yaml` for `sage26-millennium-calibration.yaml` (each two points, at 1 and 200 substeps, with `containment_level: 0.9974`). The fits and the check that go with each spec, among them `specs/sage26-millennium-fit-core.yaml`, `specs/sage26-millennium-fit-driver.yaml` and `specs/sage26-millennium-check-heldback.yaml`, are listed in the manual's [The calibration spec](README.md#the-calibration-spec).

| Key | Meaning |
|---|---|
| `identifiable` | A list of searched-parameter names whose coordinate must also differ from the shipped one. `plant score` refuses an empty list. |
| `points.count` | The number of points, at least 1. |
| `points.domain` | `[low, high]`, `0 <= low < high <= 1`: bounds the searched coordinates only. |
| `points.min_distance` | `shipped`, `identifiable` and `pair`: non-negative Euclidean distances in unit coordinates. |
| `points.numerics` | One SubSteps value per point, inside the spec's range. Required when the spec has a SubSteps range; refused when it has none. |
| `points.candidates_log2` | 1 to 24: the number of Sobol candidates is its power of 2. |
| `points.fixed` | Optional `{parameter, unit}`: a searched parameter set to `unit` on the first point, exempt from `domain` there. |
| `gates.width_bound` | The largest 90% width of an identifiable parameter, as a fraction of its range. |
| `gates.recovery.chi2_per_bin`, `gates.recovery.sigma` | The largest best-run score per masked column; the largest magnitude of a masked column's standardised residual. |
| `gates.recovery.containment_level` | Optional, default 0.90, in (0, 1) and one of the posterior's levels: the central interval each searched truth must lie in. |
| `gates.inert.total_index`, `gates.inert.unconstrained_width` | The inert coordinate's total index must be below the first in every supported column, and its 90% width must exceed the second. |

`gates` is optional for `plant points` and required by `plant score` and `plant run`. The agreement gate takes no tolerance. `gates.agreement` is an unknown key. The rule file's SHA-256 must match the one recorded in the points file. The **recovery** gate passes when the planted vector's second-largest implausibility is below the fit's cut, each identifiable parameter's 90% width is at most `width_bound`, every searched truth lies inside its central `containment_level` interval with both chain halves agreeing, the posterior converged (with `plant score --independent-region`, both posteriors meet the [posterior agreement rule](#the-posterior-agreement-record)'s rules and every searched coordinate agrees instead; a coordinate it cannot test, and the rules when one cannot be judged and none is unmet, are not tested), and the best run's score per masked column and its residuals are within their bounds. The **inert** gate passes on its two clauses. The **agreement** gate passes when the benchmark judged its best scores to agree (its recorded `scores_agree`, by the rule it records; the clause carries its recorded `spread` and `allowed`) and each constrained parameter's recorded spread is at most its 68% width. A clause that judged nothing does not fail its gate and is listed under `not_tested`.

`plant points` accepts candidates in order: every searched coordinate inside `domain`, the distance from the shipped point at least `shipped`, each identifiable coordinate at least `identifiable` from the shipped value, and at least `pair` from every point already accepted. `--seed` is any non-negative integer (derive it from a commit hash to blind the points; the tool does not).

## Targets and conversions

A table target's columns are named by role. For a binned statistic whose table holds one row per bin, the declared edges must be the midpoints of the table's adjacent bin centres, the outer edges mirrored, each bin holding exactly one centre. A `matches` entry's rows must each hold the snapshot's redshift in their `[z_min, z_max]` unless the match gives its own `window`.

A `conversion` gives one entry per role the target names and no other. An entry is `{function, h_power, table_h?, imf_shift_dex?, note?}` with `function` one of `convert_log_mass`, `convert_density` or `convert_log_density`, or `{function: none, note, scale}` with `scale` `linear` or `log10` (the coordinate role `x` takes no `scale`). `convert_density` is linear; the two log functions shift a log10 value, so an error column, being a difference of values, may not take one. `table_h` is required when the sidecar states none, `convert_density` takes no IMF shift, and an `h_power` that differs from the column's numeric sidecar `h_power` is refused. Every converted column carries one witness, `{row, column, expected}`, recomputed at the simulation's `hubble_h`.

An `analytic` target's function is called as `function(centres, snapshots, redshifts, **params)` with the statistic's model-space column centres (None for snapshot columns), its snapshots and their redshifts, and returns one value per column in the statistic's output space. `params` maps each keyword to a finite number, a string or a boolean.

A `model_run` target's values are read when a fit definition is loaded, as the run's training values under the spec's reducer-set identity. A run that is not stored, whose latest attempt did not pass Mimic's checks, or that has no reduction under that identity is refused, and a masked column the run has no value for is refused. The fit's identity follows the run's values, its key, the reducer-set identity and the error model, never the store's path.

A table error model's columns must be ones the target declares through an error role or its `columns:`; the statistic's own `x` and `y` columns are refused as error columns.

## Code versions

The bench's own reduction, training and fit code is not hashed from its bytes. `mimic_bench/code_versions.py` holds a table of those files, each with the frozen SHA-256 the stored identities carry, and one version per identity (reducer set, training, fit). An edit to a listed file enters no identity unless that identity's version is bumped. A version is bumped when an edit would give a different stored reduction, column or score, or a different identity document, for the same inputs; a docstring, comment, formatting or behaviour-neutral edit bumps nothing. A bump of the reducer-set version also changes the training identity, and a bump of the fit version every check-definition identity. `tests/test_code_versions.py` records a fingerprint of each listed file's code and fails when the code no longer has it, and when what an identity's code computes on fixed fixtures moves without a bump. Extension files are hashed from their bytes as the spec is loaded.

## Refusals by command

Each list gives what the command refuses with exit 1 (nothing written, but for what an entry names as kept and the emulator `emulate --validate` saves before refusing its validation), and what makes it exit 2, beyond the general rule in the manual's [Exit statuses](README.md#exit-statuses). Every command also refuses an invalid spec, ranges file, fit or check definition or extension file (exit 1), and a spec whose `store` is null when neither `--store` nor `MIMIC_BENCH_STORE` names a store (exit 1, naming both; `plant points` reads and writes no store, so it needs neither); every command that takes the store lock also refuses a locked store (exit 1); `emulate` refuses one that is locked when it reads its training data, and waits for the lock only to save the fitted emulator.

**run.** 1, before any run: a set name outside the pattern, an unknown set, a stored design that differs from the rebuilt one, a tree type whose files the bench cannot name (any but `lhalo_binary` and `horizontal_hdf5`, or a `horizontal_hdf5` `tree_name` other than `snapshot_%03d.h5`). 2: a failed run or reduction, a failed key skipped without `--retry-failed`, a malformed or unreadable record, a key with a passed attempt under other run-time inputs, a binary the lineage does not list or a store without a lineage whose origin cannot be inferred (both before any run), a changed input, an interruption, a `--workers`, `--timeout-s` or `--keep` out of range.

**adopt.** 1: a store with no run, a first design set none of whose rows is eligible, a row's run made under other run-time inputs, a rebuilt run file that differs from the stored row's, an output that differs (naming the statistic or the run block, the field and index, both values and the largest absolute and relative differences, and the libraries when they differ), a statistic whose runs produced no finite value or whose column transform cannot read its stored reduction, another refusal `run` makes before a run; its "no evidence" refusal names both causes (another reducer set, or rows that now plan other keys). 2: an evidence run that failed or was interrupted, an interruption before `lineage.json` is written, the binary replaced during the command, a scratch run not made by the candidate. SIGINT or SIGTERM is deferred to the next checkpoint: before `lineage.json` is written it stops the command with the lineage unchanged; once written, the adoption is committed and the command exits 0.

**emulate.** 1: options outside the two forms; an unknown set or one not stored; a `--calibrate-set` that is not a training set; no usable run or no supported column; a statistic whose kind has no column transform; training runs made by more than one executable; a seed above 2^32 - 1; a store that does not exist; with `--validate`, a held-out set among the training sets or holding a training run, run by another executable or under other tree files or scale-factor list, an unknown or altered emulator, one of another reducer set, a store that no longer shows the emulator's training runs, or no masked column it supports with a held-out value (when the fit declares no criterion; with one, that is a failed verdict), or, under a fit that declares `substeps_bins` for an emulator with a `u_SubSteps` input, a held-out set that leaves a bin with no run (naming the first empty bin). 2: a usage mistake (a negative seed among them); an interruption while waiting for the lock (the emulator is not saved) or during the save (it is saved); a store failure.

**sensitivity.** 1: an unknown or altered emulator, one of another reducer set or inputs, a stale emulator, `--substeps` outside the spec's range or given without a SubSteps input, no template `SubSteps`, `--n` not a power of two, a seed above 2^32 - 1, a store that does not exist. 2: a usage mistake (a negative seed, `--draws` below 2, `--n` or `--substeps` below 1); a store failure.

**region.** 1: a check definition given as the fit definition; an unknown, altered or stale emulator, or one of another reducer set or inputs; no usable masked column; an invalid `--substeps`, `--n`, seed, `--inert`, `--walkers`, `--posterior-seed` or `--truth`; a truth planted at other SubSteps than the region's; a region already written with these settings; a `--previous` region unreadable, of another format, fit or SubSteps, or holding a volume field that is not a number; wave or posterior options outside their form; a wave from an empty region or one with too few points; a wave set name refused or already stored; fewer distinct starts than walkers; fewer than half the starts keeping a drawn inert value; a fit that declares a validation criterion with an emulator that has no passing record or a failed one (without `--allow-unvalidated`) or a record that cannot be read. 2: a usage mistake; a non-finite predicted mean or total variance; a store failure.

**benchmark.** 1, before any set is stored: a region directory without `region.json`, `posterior.json` or `posterior-draws.npz`; a region of another fit, emulator, spec file, reducer set or searched parameters; a posterior that is not its region's, of another format, spec file or fit, of other searched parameters or inert coordinate, with levels that are not distinct numbers in (0, 1), or with a malformed summary or draws; an unknown, altered or stale emulator; an emulator trained under other tree files or scale-factor list than the current ones (naming both hashes); the validation gate (as for `region`); a tree type the bench cannot name; `--seeds` not three distinct seeds up to 9999999999; `--generations` above 99; `--starts` below 1; a non-positive `--start-separation`; `--polish-max-iterations` outside 1 to 49; `--polish-max-runs` below 1; a threshold out of range; and a `benchmark.json` already there with other content (before any search when known then, else after). 2: a non-positive `--timeout-s` or a binary the lineage does not list (before any set is stored); a run that failed or had no reduction (`benchmark.json` is still written, listing it); a round stopped (a lock taken between rounds, a stored set that differs from the one recomputed now, a fatal run error, or a rebuild, changed trees, reducer edit or run-time input between the emulator check and a round or between rounds), with the seed, generation or polish batch and the reason named, and no `benchmark.json` written; an interruption.

**check.** 1: a fit definition given as the check definition, a `--run` that is not 64 lowercase hex digits, a `--benchmark` unreadable, of another layout, spec file or searched parameters, or without a best run, a run not stored, verified and reduced under the spec's reducer set, a run whose latest attempt records other run-time inputs, a `check.json` holding other content. 2: a usage mistake (both or neither of `--run` and `--benchmark`); a `simulation_info.yaml` or model data file that cannot be read.

**confirm.** 1, before the set is stored: a box outside the simulation's files or equal to the spec's own, a `--fit` unreadable or of another identity than the benchmark's, a `--benchmark` unreadable, of another layout or spec file, without a best point or not the store's own, a point the spec no longer maps to the recorded values or no longer plans to the best run key, a best run not stored, verified and reduced or recorded under other run-time inputs, run-time inputs that change while confirm prepares its run, a tree type the bench cannot name, a `confirm-<h>.json` of another executable, inputs or reducer set; after the run, a `confirm-<h>.json` holding another comparison (the run stays stored). 2: a usage mistake (`--box` not two comma-separated non-negative integers, `--timeout-s` not positive); a missing executable or unreadable input; a binary the lineage does not list; after the set is stored, a failed or unreadable run, a run made under other run-time inputs than the best run, a lock or refusal between steps, a binary replaced between preparation and run, a changed input, an interruption.

**rescore.** 1: an unknown, altered or stale emulator, or one of another reducer set or inputs; the validation gate; an invalid `--substeps`, `--n` or seed; a tree type the bench cannot name; a store without `lineage.json` whose records carry several executables. A run whose record cannot be read is counted among the incompatible runs, and the scan goes on. 2: a usage mistake; a missing executable or unreadable input; a store without `lineage.json` holding a record that cannot be read; the store's run count changed during the rescore (nothing written).

**report.** 1, before anything is written: an `--out` that exists or is or lies inside the store under any spelling; a `--width-threshold` outside (0, 1]; an input file unreadable or not of its command's layout; an input whose spec SHA-256, fit identity, reducer-set identity or searched parameters are not the spec's and fit's; a region directory without its four files or whose archives are not the ones its JSON records; a posterior of another format, inert coordinate or column, or whose chain or summary rows are not the searched parameters then the inert coordinate; inputs that do not belong together (a benchmark of another region, posterior or emulator, a sensitivity analysis of another emulator, a check of another run than the benchmark's best, a confirmation without `--benchmark` or of another benchmark). 2: a usage mistake; a store failure; an internal error, a fault in rendering included.

**compare.** 1, before anything is written: an `--out` that exists or lies inside either store (the refusal says "comparison"); posteriors of other levels; pair grids of another shape for two sides with the same coordinates; a `--correspondence` file that is unreadable or not YAML, or has a repeated or non-scalar key (naming the file and the loader's message, with the key and line), that is not a mapping, has an unknown or missing key, a `pairs` that is not a non-empty list, an entry that is not a mapping, or an `a`, `b` or `reason` that is not a non-empty string (each naming the dotted key, such as `pairs[2].b`), or whose `a` is not searched on side A, whose `b` is not searched on side B, or which names a parameter twice among the `a`s or among the `b`s (naming the parameter); a benchmark, check or confirmation given for one side only, or a check or confirmation without the benchmarks that link it to its run; any input `report` refuses for its side. 2: a usage mistake; a store failure; an internal error.

**trend.** 1, before anything is written: fewer than two entries; entries that differ in model, simulation or box, fit identity or reducer-set identity, searched parameters (name, scale, range and order) or posterior levels, or whose specs' run-file templates differ in SHA-256 as the files are now (naming the field and the two entries); a region whose `settings.substeps` is not a positive integer; two entries of one `SubSteps`; a `--reference` that is no entry's `SubSteps`; any input `report` refuses for an entry (a region without its posterior, an `--out` that exists or lies inside any entry's store, the refusal saying "trend"). 2: a usage mistake; a store failure; an internal error.

**predict.** 1: a `--confirm` above `--draws`; more `--draws` than stored rows; a statistic that is not the spec's; a `--confirm` with no supported column to test; a `--region` that is not a directory of the store's `regions/`; a region or posterior that is not the spec's and fit's; an emulator that is stale or whose free inputs are not the posterior's coordinates; with `--confirm`, an emulator trained under other tree files or scale-factor list; a proposed set `pr-<h>` already stored with other rows; a `predict-<h>.json` or `.md` of other bytes. 2: a usage mistake; with `--confirm`, a missing executable, an input or the executable changed after it was read, a run that failed or was interrupted (the runs made stay stored); an internal error.

**posterior-agree.** 1, before anything is printed: a single `--region` or more than two; any input `report` refuses for a region (a region directory without its four files, a region or posterior that is not the spec's and fit's); two posteriors that differ in the spec file, fit definition, emulator, training data, reducer set, sampled coordinates or the region's `n`, SubSteps or inert value, or the prior's support (`region_empty`), or that share the region seed or the posterior seed, or that record different judging settings (`ess_target`, `rhat_max`, `min_draws`) or one below the bench's default (naming the field); a posterior that records no convergence estimator, or whose record or stored chain the rule cannot read (coordinates that are not the sampled ones, a missing or non-finite ESS target or R-hat bound, a format-4 posterior without a `convergence.settled` holding a true-or-false `met`, a stored chain that is not the recorded retained chain at its thinning or holds a non-finite value). 2: a usage mistake, including an omitted `--region`; an internal error.

**plant run.** 1: what the steps refuse, and before anything runs: a rule not the points file's, refused `gates`, an empty `identifiable` or a `containment_level` the region's posterior does not record, posterior settings the region refuses (a `--max-steps` that keeps fewer than 2 steps after the burn-in), a missing `--seed` for an absent points file or another seed than an existing one's, a validation criterion without `--validate` or `--allow-unvalidated`, a `--min-finite-fraction` that is not a number in (0, 1], a `--validate` set that is a training set, a planted store or `--out` that is or lies inside a calibration store, an `--out` whose `plant-request.json` records another request (give another `--out`); on a rerun, a region directory holding `region.json` without `posterior.json` (give another `--region-seed`), or a point's `plant-score.json` of a format other than 1 or 3 (move it aside and score the point again). 2: a usage mistake; a point whose posterior did not converge; a planted run that failed (run it again: a failed planted run is run again); a benchmark run that failed (the rerun reuses the failure: read the failed runs `benchmark.json` lists, score the point by hand with the `plant score` command `plant build` printed, into `<out>/P<N>/plant-score.json`, and run it again, which skips the scored point; a benchmark with no scored run has no best run to score); an interruption (run it again to go on); an internal error.

**plant points.** 1: an existing `--out`; an unreadable rule file; a missing, unknown or invalid rule key; a rule the candidates cannot meet (naming how many it found); a numerics cell that is not its requested value; a point outside its searched range (a log-scale endpoint can give that by one unit in the last place). 2: a usage mistake; an internal error.

**plant build.** 1: a `--point` that is not a label of the file; a points file that is unreadable, written for another spec, or whose values its recorded mapping does not reproduce bit for bit; a `--planted-store` or `--out` that is or lies inside a calibration store (compared as directories, so a case variant or a firmlink is caught); a planted store at or inside `--out`; an existing `--out` or a leftover `.<out>.partial` beside it; a locked planted store; a different proposed set under the name `plant-p<N>`; a run that exists but is not verified, has no reduction under the spec's reducer set or is one of several; a statistic whose edges are not under `bins.edges`; a masked column without a value; a failed control check after writing (the reducer-set identity, the masked columns, the observed values and sigmas, `sigma_disc` and the truth read back). Until the point's run is stored, the command prints `--store <planted store> run --spec S --set plant-p<N>` and exits 0. To build again after fixing an input, give a fresh `--planted-store`, or move `designs/plant-p<N>.*` and the stale run out of it. 2: a usage mistake; an internal error.

**plant score.** 1: an existing `--out`, or one that is or lies inside the calibration store or the planted run's store; a benchmark with no scored best run, or whose best score or a masked column's residual is not finite; a region, benchmark or sensitivity analysis of another spec, fit, region or emulator than the others; a posterior with no truth or whose recorded truth SHA-256 is not `--truth`'s; a planted fit with a statistic whose target is not `model_run` of one run or with a non-zero `sigma_disc`; a planted run whose searched values are not the truth's; a planted run, region and sensitivity analysis that disagree on SubSteps; an emulator trained under other inputs than the planted run; a rule file with a missing, unknown or invalid key, an empty `identifiable`, or a `containment_level` the posterior does not record; a rule file that is not the one the points file records; a `--point` not in the points file, or one whose physical values or numerics are not the truth's and the planted run's; a posterior that records no convergence estimator; with `--independent-region`, what `posterior-agree` refuses of the pair, `--region` the primary. 2: a usage mistake; an internal error.
