# Benchmark parameter sets

Each `*.yaml` file here records the parameter values a calibration found for one model package, with the SHA-256 of its fit definition, spec, run-file template and parameter ranges, the fit definition's identity (which covers the observation tables the fit reads), and the run-store entries that are its receipts. `bench/mimic-bench/tests/test_calibrations.py` checks that every file still agrees with the repository.

A file is withdrawn, not edited, when any of these changes: its values answer the fit as it was. The model is then re-calibrated and the new file added. The directory may hold no file in between.
