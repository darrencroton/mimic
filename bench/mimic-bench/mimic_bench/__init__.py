"""The bench: an instrument that calibrates a Mimic model against observations.

A calibration spec (:mod:`mimic_bench.calibration_spec`) declares the model, simulation and box,
the searched parameters (their ranges and scales from the model package's
``parameter_ranges.yaml``), the statistics and their observation targets, the design sets and the
run store. ``run`` fills the store with verified Mimic runs reduced under the spec's reducer set,
reusing every run it already holds (:mod:`mimic_bench.store`); ``emulate`` fits and validates a
multi-output emulator of the reduced statistics; ``sensitivity`` analyses it; ``region`` computes
a fit definition's non-implausible region and posterior and proposes the next wave of runs;
``benchmark`` searches the region on the real model; ``check`` compares a run with held-back
statistics; ``confirm`` re-runs the best point on another box; ``rescore`` scores the stored runs
under a second fit definition; and ``report`` writes up the stored outputs.

The package depends on Mimic's run-file interface and output format, and on three files of the
repository it lives in, imported as code: Mimic's ``hdf5_reader`` and ``output_schema``
(``plot/mimic-plot``, executed from their hashed bytes, :mod:`mimic_bench.statistics`) and the
observations reader (``observations/mimic_observations.py``, :mod:`mimic_bench.calibration_spec`).
Everything specific to a model (the run-file template, the parameters, the measured properties, the
targets and the thresholds) is declared in a calibration spec, a fit or check definition or the
package's metadata, and named nowhere in code; new statistic kinds, target kinds and error models
are registered by extension files (:mod:`mimic_bench.extensions`).

Commands are run as ``mimic-bench.py <stage>``; see :mod:`mimic_bench.cli`.
"""

__version__ = "0.1.0"
