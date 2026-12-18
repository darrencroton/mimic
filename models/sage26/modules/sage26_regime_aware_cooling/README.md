# `sage26_regime_aware_cooling`

SAGE26's regime-aware cooling (`cooling_recipe_regime_aware`) as one by-galaxy transaction. With `CGMrecipeOn 1` (the shipped configuration) it owns every galaxy's cooling: the hot regime's cold streams and hot-halo cooling with its radio-mode AGN call, bulk CGM cooling, the cooling diagnostics, the application of the cooled mass to the cold gas, and the final `CoolingRate`. With `CGMrecipeOn 0` it writes nothing and the classic modules (`sage26_calculate_cooling_budget`, `sage26_radio_mode_heating`, `sage26_apply_cooling`) cool instead. The recipes are the shared helpers of `shared/sage_cooling_physics.h`.

## Physics

A galaxy's `Regime` is set each snapshot by [`sage26_determine_regime`](../sage26_determine_regime/README.md), which classifies each central against the shock mass with the galaxy's own `RegimeDraw`; satellites and orphans keep the regime they had.

- **CGM regime (`Regime` 0, below the shock mass).** The circumgalactic gas cools in bulk (Carr et al. 2023) when `CGMgas > 0`, with no radio-mode AGN: the black hole, `Heating` and `Rheat` are left as they are (`Rheat` is the entropy floor of a hot atmosphere, which a CGM-regime halo lacks).
- **Hot-halo regime (`Regime` 1, or any value other than 0).** When `HotGas > 0`, a fraction `f_stream` of the hot gas cools as cold streams on the cooling time, `f_stream * HotGas / tcool * dt`, and the rest by classic hot-halo cooling, `(1 - f_stream) * (HotGas / Rvir) * (rcool / (2 tcool)) * dt`, followed by the hot AGN heating, whose `Rheat` ratchet is not capped at `Rvir` and whose accretion is booked in `RadioModeBHaccretionMass` (after the heating cap) and `RadioModeBHaccretionMassUncapped` (before it). The stream fraction follows Dekel & Birnboim (2006): `f_stream = 1 / (1 + ratio^(1/0.15))` with `ratio = (3 M_* / Mvir)^(2/3) (Mvir / M_shock)^(4/3)`, `M_*` the clustering mass at the redshift of the snapshot being evolved to (the module context's `snapshot_number`) and `M_shock` from `MShockMsun`; streams are switched off for a halo above the shock mass once `3 M_*` reaches it, and a galaxy with `Mvir <= 0` (an orphan that kept the hot regime) has none. Any residual CGM then cools in bulk, with no AGN call.
- **Application.** The CGM cooling mass is applied, capped to `CGMgas`, then the hot one, capped to the `HotGas` the hot AGN left, each moved to the cold gas with its reservoir's metallicity; a transfer that empties its reservoir moves all of the reservoir's metals. `CoolingRate` is overwritten with the total applied mass per unit time.
- **Diagnostics.** `RcoolToRvir` is set to -1 at the start of every call, and only the hot recipe sets it to `rcool / Rvir` once it forms a cooling radius. `tcool`, `tff` and `RcoolToRvir` are reset (to 0, -1 and -1) in two cases: in the CGM regime when the galaxy has no CGM gas, and in the hot regime when it has no CGM gas and the hot diagnostics are not valid. The hot diagnostics are valid when the hot recipe ran (`HotGas > 0`) with `Vvir > 0` and left a positive `tcool`. When the CGM recipe is called but its guard fails (a `Vvir`, `Mvir` or `Rvir` that is not positive as a float, or a cooling function that is not positive), it leaves `tcool` and `tff` as they were: in the CGM regime as the galaxy last held them, and in the hot regime, when the hot diagnostics are not valid, as the hot recipe left them or, without hot gas, as the galaxy last held them. Valid hot diagnostics restore `tcool` to its hot value and set `tff` to -1, even after a CGM call wrote its own. The hot recipe's stream and hot-halo rates, each scaled by the applied mass over the pre-cap mass after the reservoir cap and the AGN suppression, are stored in `mdot_cool_raw` and `mdot_stream_raw`, from which `sage26_finalize_cooling_heating` writes the outputs `mdot_cool` and `mdot_stream`. `Cooling` and `Heating` accumulate inside the recipes and are normalised once per snapshot by the same finaliser.

CGM cooling never sets `RcoolToRvir`. An orphan (`Mvir` 0) with CGM gas fails the CGM recipe's guard, as in SAGE26 (marked `SAGE parity:` in `shared/sage_cooling_physics.h`): in the CGM regime, and in the hot regime without hot gas, it keeps the `tcool` and `tff` it last held; in the hot regime with hot gas and valid hot diagnostics it takes the hot `tcool` and `tff` -1 like any other galaxy.

## Processing Contract

- Supported mode: `process_by_galaxy`. With `CGMrecipeOn 1`, exactly once, in the substep phase that holds the classic cooling modules (`galaxy_physics` in the shipped run files), immediately after `sage26_apply_cooling`; `init()` refuses any other placement. With `CGMrecipeOn 0` no placement is checked.
- Every non-merged galaxy cools, Type 2 orphans included.
- Without a positive interval (the core's snapshot-zero birth) the module writes nothing. A snapshot outside the redshift table is refused with an error naming it, and `process()` returns -1.

## Ordering

- `sage26_calculate_cooling_budget` refuses `CGMrecipeOn 1` unless this module is in its substep phase and `sage26_determine_regime` is in `pre_timestep`; it then writes only a no-cooling transport, so the classic radio and apply modules write nothing.
- This module's `init()` does not itself check the budget, `sage26_radio_mode_heating` or `sage26_determine_regime`, and does not refuse `AGNrecipe 0`, with which the hot AGN call is not made.

## Properties

- Reads: `HaloNr`, `SnapNum` (for the boundary state and error messages; the cold streams read the context's snapshot), `dT`, `Mvir`, `Rvir`, `Vvir`, `Regime`
- Reads and writes: `HotGas`, `MetalsHotGas`, `CGMgas`, `MetalsCGMgas`, `ColdGas`, `MetalsColdGas`, `BlackHoleMass`, `RadioModeBHaccretionMass`, `RadioModeBHaccretionMassUncapped`, `Rheat`, `Cooling`, `Heating`, `tcool`
- Writes: `tff`, `RcoolToRvir`, `CoolingRate`, and `mdot_cool_raw`, `mdot_stream_raw` (package-private state, never output)

## Parameters

All four are required with no default and are validated whatever `CGMrecipeOn` holds; a missing key or invalid value fails `init()` naming the parameter.

- `CGMrecipeOn` (0 or 1): 1 runs the transaction; 0 makes the module a no-op.
- `MShockMsun` (positive and finite): the Dekel & Birnboim shock mass in physical Msun; SAGE26's default is 6.0e11.
- `AGNrecipe` (0 or 2, validated by `shared/sage_agn_recipe.h`): 2 selects Bondi-Hoyle radio-mode accretion in the hot recipe's AGN call; 0 skips it. SAGE26's 1 and 3 are not supported; refused at initialisation.
- `RadioModeEfficiency` (in [0, 1]): the radio-mode accretion efficiency, as `sage26_radio_mode_heating` reads it.

## Tests

- `_tests/test_unit_sage26_regime_aware_cooling.c`: each branch of the transaction, the application order and caps, the diagnostic paths, and the initial boundary.
- `_tests/test_integration_sage26_regime_aware_cooling.py`: runs the module in Mimic and checks the no-op with `CGMrecipeOn 0`; its `CGMrecipeOn 1` output on the run file's full pipeline is covered by the physics baseline, `../_tests/test_scientific_sage26_physics_baseline.py`.
- The parameter refusals and the placement guard of this module and the budget are covered at package level by `../_tests/test_unit_sage26_parameter_refusals.c` and `../_tests/test_unit_sage_dependency_contracts.c`.
