# Benchmark parameter sets

Each `*.yaml` file here records the parameter values a calibration found for one model package, with the SHA-256 of its fit definition, spec, run-file template and parameter ranges, the fit definition's identity (which covers the observation tables the fit reads), and the run-store entries that are its receipts. `bench/mimic-bench/tests/test_calibrations.py` checks that every file still agrees with the repository.

A file is named `<model>-<simulation>-ss<substeps>.yaml` for the first file of a set. Every later file of the set, re-calibrated or re-recorded (below), takes the next revision suffix not used in this directory or in `withdrawn/`: `-r2`, then `-r3`. The directory holds one current file for each model, simulation, substeps and fit definition.

A file is withdrawn, not edited, when any of these changes: its values answer the fit as it was. The model is then re-calibrated and the new file added. A withdrawn file moves with `git mv` into `withdrawn/`, which the check compares only with the file that re-records it, so the directory may hold no current file in between.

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
