# `sage26_determine_ffb_regime`

Classifies the FoF central (the `Type` 0 galaxy) of the FoF group, once per snapshot before the substeps, as a feedback-free-burst (FFB) galaxy (`FFBRegime` 1) or a normal one (`FFBRegime` 0), from the Li et al. (2024) FFB fraction and the galaxy's own deterministic draw, `FFBDraw`. An FFB galaxy then forms its stars through `sage26_ffb_star_formation` instead of the ordinary disk chain. The module classifies only with `EnhancedStarFormationOn 1`.

## Physics

The FFB threshold mass at the current redshift `z` is `Mvir_ffb = 10^(0.8 + log10(h) - 6.2 log10((1 + z) / 10))` in 1e10 Msun/h (Li et al. 2024, Eq. 2), and the FFB fraction is the sigmoid `f_ffb = 1 / (1 + exp(-x))` with `x = log10(Mvir / Mvir_ffb) / 0.15` (Eq. 3), zero for a non-positive `Mvir`. A galaxy is FFB when its `FFBDraw < f_ffb`, a strict comparison. The arithmetic lives in `shared/sage_ffb_regime.h`.

`FFBDraw` is the galaxy's own uniform deviate in (0, 1], fixed for its life. The module sets it the first time it sees the row, to `halo_uniform` (`shared/sage_regime_draws.h`, SAGE26's SplitMix64 hash; Steele, Lea & Flood 2014) of the row's `MostBoundID`, the snapshot being evolved to and stream 3, and never writes it again. A galaxy is created in its FoF central halo and the module sees every unmerged row at every snapshot, so the first sighting is the creation snapshot and the row's halo is the creating halo; a satellite or orphan keeps the draw it was created with, whatever its `MostBoundID` is later. Each galaxy therefore has its own threshold mass, and the draw depends on no seed, traversal order or driver.

Only centrals are classified, as for the CGM regime: a satellite's subhalo `Mvir` shrinks as it is stripped and an orphan's is 0, so neither measures the halo the criterion refers to, and satellites and orphans keep the `FFBRegime` of their last snapshot as a central. The CGM regime does not enter the classification. A NaN `Mvir` gives FFB 0 and an infinite one FFB 1. The current redshift and snapshot come from the module context, never from a galaxy's stored snapshot.

## Processing Contract

- Supported mode: `process_full_halo`
- Expected phase: `pre_timestep`, once; the run files place it last, after `sage26_prepare_infall_budget`
- Receives the full FoF workspace; only `Type` 0 rows are classified; every unmerged row's `FFBDraw` is set at its first sighting; merged rows (`Type` 3) and rows without a galaxy are skipped

## Ordering

**Enforced at init (fails with ERROR if violated):**

1. Exactly one entry, in `pre_timestep`, as `process_full_halo`: an entry in a substep phase or `post_timestep`, a second entry or another mode is refused.
2. Where `sage26_determine_regime` and `sage26_prepare_infall_budget` are configured in `pre_timestep`, this module must follow them.
3. Only with `EnhancedStarFormationOn 1`: `sage26_ffb_star_formation` must be configured as `process_by_galaxy` in a substep phase — an FFB galaxy skips the ordinary star-formation chain, so without the FFB transaction it would form no stars.

## Properties

- Reads: `Type`, `Mvir`, `MostBoundID`, `FFBDraw`
- Writes: `FFBRegime` of `Type` 0 rows (only with `EnhancedStarFormationOn 1`; with 0 it keeps its creation value 0), which carries over between snapshots, and `FFBDraw` of every unmerged row once, when it is still unset

`Hubble_h` is read from the run configuration.

## Parameters

- `EnhancedStarFormationOn`: required, 0 (no classification) or 1 (the Li et al. 2024 classifier and FFB star formation, the run files' value). Value 2, the Boylan-Kolchin (2025) acceleration criterion, is not supported; it and any other value are refused at initialisation, naming the parameter.

## Notes

`sage26_determine_ffb_regime.h` declares the first-sighting step, the classification (which refuses a row whose `FFBDraw` is still unset, naming the row) and `sage26_determine_ffb_regime_set_test_seam()`, through which a test can substitute the compared deviate (to reach the tie `draw == f_ffb`) and read back each classified row's values; a run never installs one.

## Tests

- `_tests/test_unit_sage26_determine_ffb_regime.c`: no writes at `EnhancedStarFormationOn 0`, the classification of centrals only (a satellite and an orphan keep their `FFBRegime`), independence of the CGM regime, the inputs the result depends on (narrowed `Mvir`, current redshift, the stored draw), the first-sighting step (the draw set once from `MostBoundID`, the snapshot and stream 3, unchanged when the host's `MostBoundID` differs later, so a galaxy's threshold stays the same across snapshots), the refusal of an unset draw, the tie through the seam, and the misplacements.
- `_tests/test_integration_sage26_determine_ffb_regime.py`: runs the module in Mimic and checks the no-op at `EnhancedStarFormationOn 0` and the written `FFBRegime` at 1.
- The shared arithmetic is tested by `../../shared/_tests/test_unit_sage_ffb_regime.c`, and `halo_uniform` by `../../shared/_tests/test_unit_sage_regime_draws.c`.
- The parameter refusals and the placement checks are also covered at package level by `../_tests/test_unit_sage26_parameter_refusals.c` and `../_tests/test_unit_sage_dependency_contracts.c`.
