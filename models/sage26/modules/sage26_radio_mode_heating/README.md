# `sage26_radio_mode_heating`

Suppresses the hot-halo cooling mass with radio-mode AGN heating, following SAGE26's `do_AGN_heating` on the hot-gas cooling path (`CGMrecipeOn 0`): the heating radius left by earlier episodes reduces the cooling mass, and the central black hole accretes hot gas at the Bondi-Hoyle rate, whose heating pushes the heating radius outward. The arithmetic is the shared `mimic_sage_do_agn_heating_hot` and `mimic_sage_agn_accretion_compute` (`shared/sage_cooling_physics.h`).

## Physics

The radio mode follows Croton et al. (2006, 2016). SAGE26 calls `do_AGN_heating` from `cooling_recipe_hot` for every galaxy it cools, so each galaxy's cooling is suppressed by its own black hole. The module acts only with `AGNrecipe 2` and a positive cooling mass; otherwise it leaves every field unchanged.

1. **Suppression.** With `Rheat < Rcool` the cooling mass becomes `(1 - Rheat / Rcool) * CoolingGas`; otherwise it is 0.
2. **Accretion** (only with `HotGas > 0`). The Bondi-Hoyle rate `2.5 pi G (0.375 * 0.6 x / Hubble_h) BlackHoleMass * RadioModeEfficiency` uses the cooling coefficient `x` carried in `CoolingX` from `sage26_calculate_cooling_budget`; the factor 1/h puts the rate in code units, since the unit system carries no h while the black-hole mass is in 1e10 Msun/h, and it divides only the rate (`CoolingX` itself carries no factor). It is capped at the Eddington rate, multiplied by the timestep, and capped at the hot gas. With `Vvir > 0` the heating mass is `(1.34e5 / Vvir)^2` times the accreted mass, capped at the suppressed cooling mass, which lowers the accreted mass to match.
3. **Update.** The black hole grows by the accreted mass, drawn from the hot gas with its metals at the hot gas's metallicity. `RadioModeBHaccretionMass` gains the accreted mass and `RadioModeBHaccretionMassUncapped` the accretion after the Eddington and hot-gas caps but before the heating cap; both are output diagnostics, reset each snapshot, that no recipe reads. `Rheat` ratchets to `(heating / CoolingGas) * Rcool` when that is larger; it is not capped at `Rvir`, so it can reach `Rcool` where that exceeds `Rvir`. `Heating` gains `0.5 * heating * Vvir^2`, undivided; `sage26_finalize_cooling_heating` normalises it once per snapshot.

The returned cooling mass is only the `Rheat`-suppressed one; the new heating is not subtracted a second time, as in SAGE26. With `CGMrecipeOn 1` the AGN heating of a hot-regime galaxy runs inside `sage26_regime_aware_cooling` through the same helpers (adding a 0.99 saturation of `Rheat / Rcool`), the budget carries `CoolingGas` 0, and this module writes nothing. A CGM-regime galaxy, and the residual CGM gas of a hot-regime one, cools with no radio mode at all.

This is SAGE26's heating. The heating radius as published, `PublishedRadioHeating` 1, acts in [`sage26_regime_aware_cooling`](../sage26_regime_aware_cooling/README.md) alone, whose README gives its equations; this module's own heating is the same with either value.

## Processing Contract

- Supported mode: `process_by_galaxy`, in `galaxy_physics`, after `sage26_calculate_cooling_budget` and before `sage26_apply_cooling`
- Receives one galaxy at a time; every non-merged galaxy is heated by its own black hole, Type 2 orphans included

## Ordering

- When `sage26_calculate_cooling_budget` is configured, `init()` refuses a run in which it does not precede this module in the same substep phase (both `process_by_galaxy`).
- When `sage26_apply_cooling` is configured, `init()` refuses a run in which this module does not precede it in the same substep phase.
- Not refused: running without either partner (without the budget `CoolingGas` stays 0 and the module writes nothing; without the apply step the suppressed mass is never applied), or with `CGMrecipeOn 1`, where it writes nothing. The module reads `CGMrecipeOn` only when `PublishedRadioHeating` is 1.

## Properties

- Reads: `HaloNr`, `SnapNum`, `dT`, `Vvir`, `CoolingGas`, `CoolingX`, `Rcool`, `BlackHoleMass`, `HotGas`, `MetalsHotGas`, `Rheat`
- Writes: `CoolingGas` (the suppressed mass), `BlackHoleMass`, `RadioModeBHaccretionMass`, `RadioModeBHaccretionMassUncapped`, `HotGas`, `MetalsHotGas`, `Rheat`, `Heating`

## Parameters

The first two are required with no default; a missing one or a value outside the accepted range fails `init()` naming the parameter.

- `RadioModeEfficiency` (in [0, 1], or [0, 10] with `PublishedRadioHeating` 1, the range `sage26_regime_aware_cooling` accepts): the radio-mode accretion efficiency. The accretion rate's normalisation is `RadioModeEfficiency / h` (at fixed inputs, before the rate's caps). The shipped run files use 0.0584, SAGE26's value (0.08 times h at h 0.73), except the mini-Uchuu files, which use 0.054192 to give Paper I's 0.08 at h 0.6774. The other Uchuu-family files (h = 0.6774), which Paper I does not cover, keep 0.0584, which gives 0.0862.
- `AGNrecipe` (0 or 2, validated by `shared/sage_agn_recipe.h`): 2 (the shipped value) selects Bondi-Hoyle accretion; 0 switches the radio mode off and, read by `sage26_regime_aware_cooling`, `sage26_quasar_mode` and `sage26_starburst_feedback` too, also stops black-hole growth at mergers and disk instabilities. SAGE26's empirical (1) and cold-cloud (3) accretion rates are not supported; refused at initialisation.
- `PublishedRadioHeating` (optional, 0 when absent): read and checked as `sage26_regime_aware_cooling` does, through the same validator of `shared/sage_agn_recipe.h`. `init()` refuses any value but 0 and 1, and 1 with `AGNrecipe` 0 or with `CGMrecipeOn` 0, where this module's heating would act and is not the published one.
- `CGMrecipeOn`: read only when `PublishedRadioHeating` is 1, for that refusal.

## Tests

- `_tests/test_unit_sage26_radio_mode_heating.c`: suppression, the Eddington cap, the `Rheat` ratchet and `Heating` accumulation, the two radio-mode accretion outputs, the off and empty cases, and the `CGMrecipeOn 1` saturation of the shared AGN helper. The uncapped `Rheat` (a ratchet past `Rvir`) is tested in `../../shared/_tests/test_unit_sage_cooling_physics.c` (`test_hot_agn_rheat_ratchets_past_rvir`) and `../sage26_regime_aware_cooling/_tests/test_unit_sage26_regime_aware_cooling.c` (`test_residual_cgm_cooling_has_no_agn`).
- `_tests/test_integration_sage26_radio_mode_heating.py`: the module in a full run behind a pipeline that supplies gas, with a clean run, finiteness and range checks on the output and checks that `AGNrecipe 0` heats nothing and that `RadioModeEfficiency` changes `Heating` and `BlackHoleMass`.
- The `AGNrecipe`, `RadioModeEfficiency` and `PublishedRadioHeating` refusals are covered at package level by `../_tests/test_unit_sage26_parameter_refusals.c`.
