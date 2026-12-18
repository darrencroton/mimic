# `sage26_determine_regime`

Classifies every central (Type 0) galaxy of the FoF group, once per snapshot before the infall budget, as CGM regime (`Regime` 0, gas held in the `CGMgas` reservoir) or hot-halo regime (`Regime` 1, gas held in `HotGas`) from its virial mass against the Dekel & Birnboim (2006) shock mass. The module classifies only with `CGMrecipeOn 1`; the regime then selects the reservoir that infall, cooling, feedback and metal deposits use.

## Physics

The shock mass is `Mshock = MShockMsun * Hubble_h / 1e10` in 1e10 Msun/h. A galaxy with `Mvir <= 0` is CGM regime with no draw. Otherwise the hot-halo probability is the sigmoid `hot_fraction = 1 / (1 + exp(-x))` with `x = log10(Mvir / Mshock) / 0.1`, 0.1 dex wide about the shock mass, and the galaxy is hot-halo regime when its `RegimeDraw < hot_fraction`. Only centrals (`Type` 0) are classified, once per snapshot; a satellite or orphan keeps the `Regime` it had, because infall moves a central's gas into the reservoir of its regime and nothing moves a satellite's, so reclassifying a satellite from its shrinking subhalo mass would strand its gas in the other reservoir. There is no hysteresis and no redshift term, and classification moves no gas. A NaN mass ratio is classified 0. References: Dekel & Birnboim (2006), MNRAS, 368, 2; Voit (2015), ApJL, 808, L30, cited with it for the two-regime CGM model.

`RegimeDraw` is the galaxy's own uniform deviate, fixed for its life. The module sets it the first time it sees the row, to `halo_uniform` (`shared/sage_regime_draws.h`, SAGE26's SplitMix64 hash) of the row's `MostBoundID`, the snapshot being evolved to and stream 2, and never writes it again. A galaxy is created as a `Type` 0 row of its FoF central halo and the module sees every `Type` 0 row at every snapshot, so the first sighting is the creation snapshot and the row's halo is the creating halo. The draw is a pure function of that halo's data with no seed and no global state, so the vertical and horizontal drivers classify a galaxy alike and a run is reproducible. A central near the threshold changes regime only when its mass crosses its own threshold, `Mshock * 10^(0.1 * ln(u / (1 - u)))`.

## Processing Contract

- Supported mode: `process_full_halo`
- Expected phase: `pre_timestep`, once; the run files place it after `sage26_reionization` and immediately before `sage26_prepare_infall_budget`
- Receives the full FoF workspace; every row that is not `Type` 0, and rows without a galaxy, are skipped and keep their `Regime`

## Ordering

**Enforced at init (fails with ERROR if violated):**

1. Exactly one entry, in `pre_timestep`, and none in `post_timestep` or a substep phase.
2. When `sage26_prepare_infall_budget` is configured in `pre_timestep`, this module must precede it — the infall routing reads the central's regime.

**Not refused here:** the module's absence. `sage26_calculate_cooling_budget` refuses `CGMrecipeOn 1` without this module in `pre_timestep`. With `CGMrecipeOn 0` the module writes nothing and every reader of `Regime` sees its creation value -1, which takes the hot path.

## Properties

- Reads: `Type`, `Mvir`, `MostBoundID`, `RegimeDraw`
- Writes: `Regime` (only with `CGMrecipeOn 1`; with 0 it keeps its creation value -1), and `RegimeDraw` once, when it is still unset

## Parameters

- `CGMrecipeOn`: required, 0 (no classification) or 1 (the classifier, the run files' value). With 1 this module, the regime-aware routing of deposits (`shared/sage_cgm_routing.h`) and `sage26_regime_aware_cooling` together run SAGE26's CGM recipe. Any other value, or a missing key, is refused naming it.
- `MShockMsun`: the shock mass in physical Msun (no `h`); required and validated whatever `CGMrecipeOn` holds, positive and finite; the run files hold 6.0e11.

## Notes

`sage26_determine_regime.h` declares the first-sighting step, the classification (which refuses a row whose `RegimeDraw` is still unset, naming the row) and `sage26_determine_regime_set_test_seam()`, through which a test can replace the stored draw at the comparison and read back each classified row's values; a run never installs one.

## Tests

- `_tests/test_unit_sage26_determine_regime.c`: no writes at `CGMrecipeOn 0`, the no-draw branch for zero and negative masses and the draw for a NaN one, deviates either side of and equal to the sigmoid value, centrals classified while satellites and orphans keep their `Regime`, the first-sighting step (set once, unchanged when the halo's `MostBoundID` differs later) and the refusal of an unset draw.
- `_tests/test_integration_sage26_determine_regime.py`: runs the module in Mimic and checks that it writes only `Regime` at `CGMrecipeOn 1` and that both regimes occur.
- `halo_uniform` is tested by `../../shared/_tests/test_unit_sage_regime_draws.c`.
- The placement checks are covered at package level by `../_tests/test_unit_sage_dependency_contracts.c`, and the parameter refusals also by `../_tests/test_unit_sage26_parameter_refusals.c`.
