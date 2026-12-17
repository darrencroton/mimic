# `sage26_apply_star_formation_supernova`

Commits the disk star formation and supernova feedback computed by `sage26_calculate_star_formation` and `sage26_calculate_supernova_feedback` to the galaxy reservoirs, and samples the disk star-formation history. This is an infrastructure commit step, not a swappable star-formation or feedback prescription.

## Physics

Before any reservoir changes, the module samples the disk history in the substep's bin, `(substep * 10) / num_substeps` capped at 9: `SfrDiskBin<k>` gains `NewStellarMass / dt`, and `SfrDiskColdGasBin<k>` and `SfrDiskColdGasMetalsBin<k>` gain the cold gas and its metals, so a bin that several substeps share holds the sum of their samples; `sage26_finalize_sfr_histories` averages them after the last substep. Between the star-formation commit and the feedback commit below, as SAGE26's `SaveFullSFH` and `SaveFullMH` blocks do, the stars committed go into the per-snapshot history `SFHMassDisk` as `(1 - RecycleFraction) * stars`, and their locked metals, at the cold-gas metallicity from before the commit, into `MHMetalsDisk`, both in the bin of the snapshot being evolved to (the module context's `snapshot_number`, never the row's stored `SnapNum`, which is still its progenitor's). The two commits are SAGE26's `update_from_star_formation` and `update_from_feedback` (`shared/sage_sf_feedback_physics.h`, which both starburst channels share):

- `(1 - RecycleFraction) * NewStellarMass` moves from the cold gas to the stellar mass at the cold gas's metallicity; under both `SFprescription` values `H2gas` is then capped at the hydrogen of the cold gas left, 0.74 of it, and `H1gas` at what is left of that hydrogen after `H2gas`, so that together they fit within it (under `SFprescription 0`, `H1gas` was formed from the cold gas before the stars, so the clamp can lower it).
- The reheated mass, clamped to the cold gas left, moves from the galaxy's cold gas to the FoF central's hot reservoir (`H2gas` and `H1gas` are fitted into the hydrogen of the cold gas left in the same way, under both prescriptions), or with `CGMrecipeOn 1` and a central in `Regime` 0 to its CGM reservoir; the central's regime selects the reservoir, whatever the forming galaxy's own. Its metals move at the cold gas's metallicity, except that a reheating that takes all the cold gas moves all its metals, leaving `ColdGas` and `MetalsColdGas` at exactly 0.
- The ejected mass, capped at that reservoir's gas after reheating, moves from it to the central's `EjectedGas` at the reservoir's metallicity, with the metals capped separately; the reservoir not selected is untouched.
- `SupernovaOutflowRate` accumulates the reheated mass, which `sage26_finalize_cooling_heating` turns into a rate; `StarFormationRate` accumulates `NewStellarMass / dT`, a snapshot-averaged diagnostic.

Both commits run on every substep a galaxy takes the ordinary chain, also when no stars formed: a zero event still runs their clamps and caps, which can move a negative or -0.0 metal reservoir. A feedback-free-burst row (`FFBRegime` 1, which occurs only with `EnhancedStarFormationOn` 1) is sampled and committed by `sage26_ffb_star_formation` instead.

## Processing Contract

- Supported mode: `process_by_galaxy`
- Expected phase: `galaxy_physics`, after `sage26_calculate_star_formation` and `sage26_calculate_supernova_feedback`
- Receives one galaxy at a time and uses the FoF central for the feedback transfers
- A feedback-free-burst row (`FFBRegime` 1) is skipped and nothing on it is written: `sage26_ffb_star_formation` runs that row's transaction
- In the core's first-snapshot boundary state (stored `SnapNum` negative, `dT` not positive) the module writes nothing; any other non-positive interval is an error. With no FoF central galaxy the module samples the history but commits nothing and writes no per-snapshot bin

## Ordering

**Enforced at init (fails with ERROR if violated):**

1. When `sage26_calculate_star_formation` is configured, it must precede this module as `process_by_galaxy` in the same substep phase — otherwise a stale `NewStellarMass` from the previous substep is committed.
2. When `sage26_calculate_supernova_feedback` is configured, the same holds for it — the same stale-value risk for `SupernovaReheatedMass` and `SupernovaEjectedMass`.

**Advisory (emits WARNING if violated):**

- Neither calculator is configured — every transport field is zero; likely a configuration mistake.
- `sage26_apply_metal_enrichment` is not configured while star formation is — the disk metal yield is never applied.

## Properties

- Reads: `FFBRegime`, `dT`, `SnapNum`, `ColdGas`, `MetalsColdGas`, `NewStellarMass`, `SupernovaReheatedMass`, `SupernovaEjectedMass`, the FoF central's `Regime` and its selected `HotGas`/`MetalsHotGas` or `CGMgas`/`MetalsCGMgas`, `H2gas` and `H1gas`; `HaloNr` and `Type` in log messages only
- Writes: `ColdGas`, `MetalsColdGas`, `StellarMass`, `MetalsStellarMass`, the central's selected pair, `EjectedGas`, `MetalsEjectedGas`, `StarFormationRate`, `SupernovaOutflowRate`, `SupernovaReheatedMass` and `SupernovaEjectedMass` (zeroed after the commit), `H2gas` and `H1gas` (the hydrogen clamp, under both prescriptions), the history bins `SfrDiskBin<k>`, `SfrDiskColdGasBin<k>`, `SfrDiskColdGasMetalsBin<k>`, the per-snapshot bins `SFHMassDisk` and `MHMetalsDisk` of the snapshot being evolved to, and `NewStellarMass` only when the cold-gas cap below binds

## Parameters

- `RecycleFraction`: the fraction of the formed stellar mass returned at once to the cold gas; required, within [0, 1]; the run files hold 0.43.
- `SFprescription`: required, 0 or 1 (1, Blitz & Rosolowsky 2006, is the run files' value); it selects nothing in this module, since the commits' hydrogen clamp runs under both. Any other value, or a missing key, fails initialisation naming the parameter.
- `CGMrecipeOn`: required, 0 or 1; 1 (the run files' value) routes the feedback by the central's `Regime`, 0 always to its hot reservoir. Any other value, or a missing key, fails initialisation naming the parameter.

## Notes

`sage26_calculate_supernova_feedback` scales star formation and reheating together so that their sum does not exceed the cold gas, and this module applies its result unchanged. Without that calculator nothing else limits star formation, so this module caps `NewStellarMass` at `ColdGas` before sampling and committing, and writes the capped value back for `sage26_apply_metal_enrichment`. `Yield` and `FracZleaveDisk` belong to `sage26_apply_metal_enrichment`, which applies the disk yield after the disk-instability chain.

## Tests

- `_tests/test_unit_sage26_apply_star_formation_supernova.c`: the transfers and their edge cases (the zero event and a reheating that empties the cold gas included), the hydrogen clamp after each commit, the module at `SFprescription 0` fitting an `H1gas` and an `H2gas` above the hydrogen into it, the disk history sampling over a multi-substep snapshot, the per-snapshot disk bins at the snapshot being evolved to for a row whose stored `SnapNum` is its progenitor's, the `CGMrecipeOn` feedback destinations with the ejection and metal caps, the skipped FFB row and the lifecycle.
- `_tests/test_integration_sage26_apply_star_formation_supernova.py`: a run that supplies cold gas through the star-formation chain, checking that stars and metals are bounded by what was formed, that every reservoir is populated, finite and non-negative, and that a galaxy without cold gas forms no stars; a second run without the supernova calculator checks that the cold-gas cap leaves no reservoir negative.
- The `CGMrecipeOn` refusals are covered at package level by `../_tests/test_unit_sage26_parameter_refusals.c`.
