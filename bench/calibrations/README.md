# Benchmark parameter sets

Each `*.yaml` file here records the parameter values a calibration found for one model package, with the SHA-256 of its fit definition, spec, run-file template and parameter ranges, the fit definition's identity (which covers the observation tables the fit reads), and the run-store entries that are its receipts. `bench/mimic-bench/tests/test_calibrations.py` checks that every file still agrees with the repository.

A file is named `<model>[-<variant>]-<simulation>-ss<substeps>.yaml` for the first file of a set. Every later file of the set, re-calibrated or re-recorded (below), takes the next revision suffix not used in this directory or in `withdrawn/`: `-r2`, then `-r3`. The directory holds one current file for each model, variant, simulation, substeps and fit definition.

A **variant** is a model package run with settings its shipped run file for the simulation does not have. Its file names it in `variant` and lists those settings in `options`: every top-level key and model parameter of the file's template that the shipped run file lacks or sets to another value, apart from `SubSteps` and the searched parameters, which the file gives itself. A file without a variant has neither key, and its template has no such setting. The `corrected` variants of `sage16` and `sage26` have the published radio-mode heating switched on, and that of `sage26` also a limit on a burst's mass loading and the fixed time-step scheme.

To use a set, copy its `parameters` into `modules.parameters` of a copy of the package's run file for the simulation, and set there the file's `substeps` as `SubSteps` and its `tree_files` as `first_file` and `last_file`. **A variant's values belong only with its options on**: set every entry of `options` in the copy too, `TimestepScheme` at the top level and a model parameter in `modules.parameters`. Without them the run is of a model that was not calibrated. Read the file's header first: it gives the set's limits.

`search_settings` lists the options of the bench's `benchmark` command that shape its search and were not at their defaults when the best run was found, by option name (`polish_max_runs` for `--polish-max-runs`). Every new file whose search departed from the defaults has it. A file without it does not state its search's options.

A file is withdrawn, not edited, when any file whose SHA-256 it records, or the fit definition's identity, changes: its values answer the fit as it was. The model is then re-calibrated and the new file added. A withdrawn file moves with `git mv` into `withdrawn/`, which the check compares only with the file that re-records it, so the directory may hold no current file in between.

When only comment-level SHA-256 values of recorded files change and every identity is unchanged, the set is re-recorded, not re-calibrated: a new file names the same receipts (store entries, best run, executable, commit and check records) with the new SHA-256 values and names the file it re-records in a top-level `re_records` entry, and the old file is withdrawn. A change to any identity, or to a value a recorded file loads to, is a re-calibration. The spec is the exception: the stored region, posterior, benchmark and check records bind its exact bytes, so any edit to it, a comment included, leaves those receipts unreadable under the edited file, and the spec is changed only at a re-calibration. One edit is allowed without one: a change to the spec's `store:` entry alone (its line and the comment lines directly above it), which says where a store is kept and enters no result. The set is then re-recorded with a `receipts_spec` entry, which gives the release whose spec the receipts were made under, that spec's SHA-256, and the SHA-256 the two specs share once their `store:` entries are removed. The check pins the released spec's two digests in `RELEASED_SPECS`.

To read the receipts of a file that has a `receipts_spec`, give the bench that release's spec and the store the calibration was made in; for `sage16-millennium-ss10-r3.yaml`:

```bash
SPEC=bench/mimic-bench/specs/sage16-calibration.yaml
OLD=/path/to/your/work/sage16-calibration-v1.8.yaml
git show v1.8:$SPEC > $OLD
shasum -a 256 $OLD    # receipts_spec.sha256
diff $OLD $SPEC       # the store entry only
```

Then pass the saved file as `--spec`, with `--store`.
