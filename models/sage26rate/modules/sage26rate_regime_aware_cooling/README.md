# `sage26rate_regime_aware_cooling`

SAGE26's regime-aware cooling (`cooling_recipe_regime_aware`) as one by-galaxy transaction. It owns every galaxy's cooling: the hot regime's cold streams and hot-halo cooling with its radio-mode AGN call, bulk CGM cooling, the cooling diagnostics, the application of the cooled mass to the cold gas, and the final `CoolingRate`. The recipes are the shared helpers of `shared/sage_cooling_physics.h`.

## Physics

A galaxy's `Regime` is set each snapshot by [`sage26rate_determine_regime`](../sage26rate_determine_regime/README.md), which classifies each central against the shock mass with the galaxy's own `RegimeDraw`; satellites and orphans keep the regime they had.

- **CGM regime (`Regime` 0, below the shock mass).** The circumgalactic gas cools in bulk (Carr et al. 2023) when `CGMgas > 0`, with no radio-mode AGN: the black hole, `Heating` and `Rheat` are left as they are (`Rheat` is the entropy floor of a hot atmosphere, which a CGM-regime halo lacks).
- **Hot-halo regime (`Regime` 1, or any value other than 0).** When `HotGas > 0`, a fraction `f_stream` of the hot gas cools as cold streams on the cooling time, `f_stream * HotGas / tcool * dt`, and the rest by quasi-static cooling of an isothermal hot halo (Croton et al. 2006), `(1 - f_stream) * (HotGas / Rvir) * (rcool / (2 tcool)) * dt`, followed by the hot AGN heating, whose `Rheat` ratchet is not capped at `Rvir` and whose accretion is booked in `RadioModeBHaccretionMass` (after the heating cap) and `RadioModeBHaccretionMassUncapped` (before it). The stream fraction follows Dekel & Birnboim (2006): `f_stream = 1 / (1 + ratio^(1/0.15))` with `ratio = (3 M_* / Mvir)^(2/3) (Mvir / M_shock)^(4/3)`, `M_*` the clustering mass at the redshift of the snapshot being evolved to (the module context's `snapshot_number`) and `M_shock` from `MShockMsun`; streams are switched off for a halo above the shock mass once `3 M_*` reaches it, and a galaxy with `Mvir <= 0` (an orphan that kept the hot regime) has none. Any residual CGM then cools in bulk, with no AGN call.
- **Application.** The CGM cooling mass is applied, capped to `CGMgas`, then the hot one, capped to the `HotGas` the hot AGN left, each moved to the cold gas with its share of the reservoir's metals, all of them when it empties the reservoir. `CoolingRate` is overwritten with the total applied mass per unit time.
- **Diagnostics.** `RcoolToRvir` is set to -1 at the start of every call, and only the hot recipe sets it to `rcool / Rvir` once it forms a cooling radius. `tcool`, `tff` and `RcoolToRvir` are reset (to 0, -1 and -1) in two cases: in the CGM regime when the galaxy has no CGM gas, and in the hot regime when it has no CGM gas and the hot diagnostics are not valid. The hot diagnostics are valid when the hot recipe ran (`HotGas > 0`) with `Vvir > 0` and left a positive `tcool`. When the CGM recipe is called but its guard fails (a `Vvir`, `Mvir` or `Rvir` that is not positive as a float, or a cooling function that is not positive), it leaves `tcool` and `tff` as they were: in the CGM regime as the galaxy last held them, and in the hot regime, when the hot diagnostics are not valid, as the hot recipe left them or, without hot gas, as the galaxy last held them. Valid hot diagnostics restore `tcool` to its hot value and set `tff` to -1, even after a CGM call wrote its own. The hot recipe's stream and hot-halo rates, each scaled by the applied mass over the pre-cap mass after the reservoir cap and the AGN suppression, are stored in `mdot_cool_raw` and `mdot_stream_raw`, from which `sage26rate_finalize_cooling_heating` writes the outputs `mdot_cool` and `mdot_stream`. `Cooling` and `Heating` accumulate inside the recipes and are normalised once per snapshot by the same finaliser.

CGM cooling never sets `RcoolToRvir`. An orphan (`Mvir` 0) with CGM gas fails the CGM recipe's guard, as in SAGE26 (marked `SAGE parity:` in `shared/sage_cooling_physics.h`): in the CGM regime, and in the hot regime without hot gas, it keeps the `tcool` and `tff` it last held; in the hot regime with hot gas and valid hot diagnostics it takes the hot `tcool` and `tff` -1 like any other galaxy.

The hot recipe's cooling time is the halo dynamical time `tcool = Rvir / Vvir`. The cooling function is evaluated at `T_vir = 35.9 * Vvir^2` K and the hot gas's metallicity, and the density at which the cooling time equals `tcool`, `rho_rcool = x / tcool * (1.5 * 0.59) / Hubble_h` with `x = m_p k_B T / Lambda` in code units (the factor 1/h puts the cooling time in code time units: the unit system carries no h while masses are 1e10 Msun/h and lengths Mpc/h), sets the cooling radius `rcool = sqrt(rho0 / rho_rcool)` of a profile with `rho0 = HotGas / (4 pi Rvir)`. `tcool` and `tff` are written as `value * UnitTime_in_s / SEC_PER_GIGAYEAR`, so each is h times the time in Gyr, declared `units: Gyr/h` in `model_properties.yaml`.

The cooling functions are the Sutherland & Dopita (1993) collisional-ionisation-equilibrium tables at eight metallicities, primordial to super-solar, loaded from `CoolFunctions/` at `init()` (`cooling_tables.c`). `log10(T)` is clamped to the grid at both ends, raised to 4.0 below it and lowered to the last grid point (8.5) above it, so a temperature above 10^8.5 K (a `Vvir` above about 2970 km/s) takes the rate at 10^8.5 K; `log10(Z)` is clamped to the grid.

## Processing Contract

- Supported mode: `process_by_galaxy`. Exactly once, in a substep phase (`galaxy_physics` in the shipped run files, after the ram-pressure stripping and before star formation); `init()` refuses an entry in `pre_timestep` or `post_timestep`, a second entry and any other mode.
- Every non-merged galaxy cools, Type 2 orphans included.
- Without a positive interval (the core's snapshot-zero birth) the module writes nothing. A snapshot outside the redshift table is refused with an error naming it, and `process()` returns -1.

## Ordering

- `init()` refuses a run without `sage26rate_determine_regime` in `pre_timestep` as `process_full_halo`: every `Regime` would stay -1 and send every galaxy through the hot branch.
- `init()` also fails, naming the file, if a cooling table cannot be opened or read. With the run's `Omega` within 0.01 of neither 0.3089 (Uchuu, Planck15) nor 0.25 (Millennium, WMAP1), it logs one warning naming `Omega` and saying that the Millennium (WMAP1) clustering-mass table is selected for the cold streams (`mimic_sage_clustering_omega_tabulated` in `shared/sage_cooling_physics.h`); it does not fail.

## Properties

- Reads: `HaloNr`, `SnapNum` (for the boundary state and error messages; the cold streams read the context's snapshot), `dT`, `Mvir`, `Rvir`, `Vvir`, `Regime`
- Reads and writes: `HotGas`, `MetalsHotGas`, `CGMgas`, `MetalsCGMgas`, `ColdGas`, `MetalsColdGas`, `BlackHoleMass`, `RadioModeBHaccretionMass`, `RadioModeBHaccretionMassUncapped`, `Rheat`, `Cooling`, `Heating`, `tcool`
- Writes: `tff`, `RcoolToRvir`, `CoolingRate`, and `mdot_cool_raw`, `mdot_stream_raw` (package-private state, never output)

## Parameters

Both are required with no default; a missing key or invalid value fails `init()` naming the parameter.

- `MShockMsun` (positive and finite): the Dekel & Birnboim shock mass in physical Msun; SAGE26's default is 6.0e11.
- `RadioModeEfficiency` (in [0, 1]): the efficiency of the Bondi-Hoyle radio-mode accretion in the hot recipe's AGN call.

## Differences from the Parent

- **Accretion that empties the hot gas leaves no metals.** `sage26` removes the metals of the gas the radio mode accretes at the hot gas's metallicity, so an accretion of all of it can leave what the subtraction rounds to, metals with no gas. Here gas that leaves entirely takes all of its metals; those that fall in with accreted gas leave the galaxy, since the black hole has no metal tracer.
- **No negative residue.** A subtraction of cooled or accreted gas or metals that rounds below zero leaves zero. `sage26` keeps what rounding leaves.

Both are `mimic_remove_gas` (`shared/metallicity.h`).

## Tests

- `_tests/test_unit_sage26rate_regime_aware_cooling.c`: the CGM and the hot gas cooled entirely over a long interval and partly over a short one, without and with a black hole, with metals a plain subtraction would leave behind. The recipes themselves are tested in `shared/_tests/test_unit_sage_cooling_physics.c`.
