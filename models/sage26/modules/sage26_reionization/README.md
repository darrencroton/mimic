# `sage26_reionization`

Calculates the reionization suppression factor for each galaxy from its own halo mass and the current redshift, following SAGE26's `do_reionization`, and stores the galaxy's local baryon fraction `HaloBaryonFraction`.

## Physics

The Gnedin (2000) filtering-mass model with the Kravtsov et al. (2004) Appendix B fitting formulas: `modifier = 1 / (1 + 0.26 * (M / Mvir))^3`, with `M` the larger of the filtering mass and the characteristic mass of a 10^4 K halo at the current redshift. Reionization begins at `Reionization_z0` and completes at `Reionization_zr` (SAGE26's parameters, 8.0 and 7.0 in the run files); each must be finite and above -1, and `Reionization_zr` below `Reionization_z0`, or `init()` refuses the run naming the parameter and the value. A galaxy with `Mvir = 0` gets a modifier of 0. The module stores `HaloBaryonFraction = modifier * GlobalBaryonFraction`, which `sage26_prepare_infall_budget` and `sage26_satellite_stripping` multiply by the halo mass to form their budgets. The expressions keep SAGE26's forms, including both `pow(x, -0.5)` and `1 / sqrt(x)` and the float `Mvir` (`SAGE parity:` in the source). The Hubble parameter in the characteristic mass is SAGE26's `run_params->Hubble = HUBBLE * UnitTime_in_s`, H0 in code units with no factor of h; using `100 * h` would inflate the characteristic mass by `1 / h`.

## Processing Contract

- Supported mode: `process_full_halo`, expected in `pre_timestep`
- Receives the full FoF workspace

## Ordering

- With `sage26_prepare_infall_budget` in `pre_timestep` as `process_full_halo`, `init()` refuses a run unless this module precedes it in `pre_timestep`, with an error naming both; `sage26_prepare_infall_budget`'s `init()` refuses the same misorder. Substep-phase consumers such as `sage26_satellite_stripping` always run after `pre_timestep`.
- Without this module, `HaloBaryonFraction` keeps its creation value -1, and `sage26_prepare_infall_budget` and `sage26_satellite_stripping` use `GlobalBaryonFraction` in its place, which is SAGE26's `ReionizationOn 0`.

## Properties

- Reads: `Type`, `Mvir`
- Writes: `HaloBaryonFraction`, on every row with a galaxy except a Type 3

## Parameters

- `ReionizationOn` (required, 1): SAGE26's switch. The package switches reionization off by leaving this module out of the run file together with `ReionizationOn`, `Reionization_z0` and `Reionization_zr`, so a 0 is refused, naming the parameter and the value and saying so; any other value is refused too.
- `GlobalBaryonFraction` (required, in (0, 1]): the cosmic baryon fraction. The shipped run files use 0.17, and the mini-Uchuu files 0.15.
- `Reionization_z0` (required, 8.0 in the run files) and `Reionization_zr` (required, 7.0): the redshifts at which reionization begins and completes, as above.

The module also reads the core's cosmology (`Omega`, `OmegaLambda`, `Hubble`, `G`) and the snapshot redshift.

## Tests

- `_tests/test_unit_sage26_reionization.c`: lifecycle, the accepted `GlobalBaryonFraction` values reaching `HaloBaryonFraction`, and the suppression's range and its dependence on mass and redshift on hand-built rows.
- `_tests/test_integration_sage26_reionization.py`: the module alone in a full run, with range and mass-trend checks on `HaloBaryonFraction`.
- The `GlobalBaryonFraction` refusals are covered at package level by `../_tests/test_unit_sage26_parameter_refusals.c`, and the misorder refusal by `../_tests/test_unit_sage_dependency_contracts.c`.
