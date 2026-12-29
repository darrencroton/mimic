# `sage26_finalize_cooling_heating`

Turns the cooling and AGN-heating energies and the supernova-reheated mass accumulated over a snapshot's substeps into rates, once per FoF group after the last substep, and writes the output cooling and cold-stream rates `mdot_cool` and `mdot_stream`.

## Processing Contract

- Supported mode: `process_full_halo`
- Required phase: `post_timestep` only, after all substep and merger work; in a substep phase it would divide by the interval once per substep
- Receives the full FoF workspace; rows without a galaxy are skipped

## Ordering

**Enforced at init (fails with ERROR if violated):**

1. No entry of this module, in any mode, in `pre_timestep` or a substep phase, and exactly one entry in `post_timestep`, as `process_full_halo`.

**Not refused:** its position among the other `post_timestep` modules; the absence of the modules that accumulate the sums or write the raw rates (it normalises whatever the substeps left); `CGMrecipeOn`, which it does not read.

## Properties

- Reads: `Type`, `dT`, `Cooling`, `Heating`, `SupernovaOutflowRate`, `mdot_cool_raw`, `mdot_stream_raw`
- Writes: `Cooling`, `Heating`, `SupernovaOutflowRate`, `mdot_cool`, `mdot_stream`

## Parameters

None. The unit factors are the run's (`UnitMass_in_g`, `UnitTime_in_s`).

## Notes

During the substeps, `sage26_apply_cooling` and `sage26_radio_mode_heating` (or, with `CGMrecipeOn 1`, `sage26_regime_aware_cooling`) add `0.5 * m * Vvir^2` to `Cooling` and `Heating`, and the feedback commits add each event's reheated mass to `SupernovaOutflowRate`, all undivided. This module multiplies the three by `1 / dT` of each row's own `dT`, the interval that galaxy accumulated them over, for every galaxy that has not merged or been disrupted this snapshot (`Type` other than 3). Where a row has no positive interval (the core's snapshot-zero birth) no physics ran for it, and its three are set to 0.

`mdot_cool_raw` and `mdot_stream_raw` are package-private code-unit rates written only by `sage26_regime_aware_cooling`: the hot recipe's quasi-static and cold-stream rates as applied, each stored as a float and then multiplied in double by the applied mass over the pre-cap mass (after the reservoir cap and the AGN suppression) and narrowed to float again. That description of the applied rates holds without `PublishedRadioHeating`. With `PublishedRadioHeating` 1 the radio-mode heating reduces `mdot_cool` alone, through the heating radius, and not `mdot_stream`; both are then scaled only by the limit to the gas available. For every galaxy this module finalises, on both paths, it converts them to the outputs `mdot_cool` and `mdot_stream` in Msun/yr with SAGE26's writer arithmetic (`raw * UnitMass_in_g / UnitTime_in_s * SEC_PER_YEAR / SOLAR_MASS`, left to right, narrowed to float). The conversion is done here rather than by an `output_convert`, whose grouping of the factors can round differently. `SEC_PER_YEAR` (3.155e7) and `SOLAR_MASS` (1.989e33) equal SAGE26's. A rate never assigned is the raw creation value 0, written as 0; with `CGMrecipeOn 0` nothing writes the raw rates and both outputs are 0.

## Tests

- `_tests/test_unit_sage26_finalize_cooling_heating.c`: the normalisation by each row's own interval (two rows of different intervals in one group) and the no-interval path, and the writer conversion against SAGE26's expression written inline on both paths, including a never-assigned rate.
- `_tests/test_integration_sage26_finalize_cooling_heating.py`: checks that the module initialises in `post_timestep` and that, in a `CGMrecipeOn 0` cooling run, adding it changes only `Cooling` and `Heating`, leaving zero energies zero and raising every positive one.
- The placement checks are covered at package level by `../_tests/test_unit_sage_dependency_contracts.c`.
