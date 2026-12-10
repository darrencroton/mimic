# `sage26_calculate_supernova_feedback`

Calculates the gas reheated and ejected by supernovae from the stars formed this substep, and stores them in `SupernovaReheatedMass` and `SupernovaEjectedMass` for `sage26_apply_star_formation_supernova`. `FIREmodeOn` selects fixed-efficiency feedback (Croton et al. 2016) or feedback calibrated on the FIRE simulations, with the Muratov et al. (2015) mass loading and the Hirschmann et al. (2016) energy-driven ejection.

## Physics

Both modes use the forming galaxy's own `Vvir`, also for satellites and orphans, and the supernova energy per unit stellar mass `EtaSNcode * EnergySNcode` (`shared/sage_sf_feedback_physics.h`), formed from the required parameters `EnergySN` (1.0e51 erg in the run files) and `EtaSN` (5.0e-3), each of which must be finite and positive. In both, when `stars + reheated` exceeds `ColdGas` the two are scaled down together by `ColdGas / (stars + reheated)` before the ejection is formed, and `NewStellarMass` is overwritten with the reduced stars. A non-positive `Vvir` gives no ejection, and the ejection is floored at zero.

- `FIREmodeOn 0`: `reheated = FeedbackReheatingEpsilon * stars` and `ejected = (FeedbackEjectionEfficiency * EtaSNcode * EnergySNcode / Vvir^2 - FeedbackReheatingEpsilon) * stars`.
- `FIREmodeOn 1` (`shared/sage_fire_feedback_physics.h`): the scaling `(1 + z)^1.25 * (max(Vvir, 1) / 60)^beta`, with `beta` -3.2 below 60 km/s and -1.0 at and above, and `z` the redshift of the snapshot being evolved to, the module context's `snapshot_number` (zero scaling for a non-positive `Vvir` or a negative redshift). The reheating loading `FeedbackReheatingEpsilon * scaling` is capped at `2 * EtaSNcode * EnergySNcode / Vvir^2`, the whole supernova budget, stored in `MassLoading` on every call (also with no stars), and `reheated = loading * stars`. The ejection is energy-driven: with the coupling `min(FeedbackEjectionEfficiency * scaling, 2)`, `E_FB = coupling * 0.5 * stars * EtaSNcode * EnergySNcode` and `E_lift = 0.5 * reheated * Vvir^2`, `ejected = (E_FB - E_lift) / (0.5 * Vvir^2)` when `E_FB > E_lift`, else 0. The reheating can therefore consume all the coupled energy and leave nothing to eject.

The 1 km/s floor applies to the scaling only. The reheated gas goes to the FoF central's reservoir, and the ejection is capped against it, in `sage26_apply_star_formation_supernova`. A feedback-free-burst row (`FFBRegime` 1, which occurs only with `EnhancedStarFormationOn` 1) gets no `MassLoading` and no transport field here; `sage26_ffb_star_formation` runs its own FFB feedback.

## Processing Contract

- Supported mode: `process_by_galaxy`
- Expected phase: `galaxy_physics`, after `sage26_calculate_star_formation` and before `sage26_apply_star_formation_supernova`
- Receives one galaxy at a time
- A feedback-free-burst row (`FFBRegime` 1) is skipped and nothing on it is written: `sage26_ffb_star_formation` runs that row's transaction
- In the core's first-snapshot boundary state (stored `SnapNum` negative, `dT` not positive) the module writes nothing, `MassLoading` included
- With `FIREmodeOn 1`, a snapshot outside the run's redshift table is an error naming it

## Ordering

**Enforced at init (fails with ERROR if violated):**

1. `sage26_apply_star_formation_supernova` must be configured somewhere in the pipeline — without it the budgets are never committed (silent output loss).
2. When `sage26_calculate_star_formation` is configured, it must precede this module as `process_by_galaxy` in the same substep phase — otherwise the feedback reads a stale `NewStellarMass` from the previous substep.

**Not refused:** `sage26_calculate_star_formation` absent (the module uses whatever `NewStellarMass` holds); the apply step's position (its own `init()` requires this module before it).

## Properties

- Reads: `FFBRegime`, `Vvir`, `ColdGas`, `NewStellarMass`, `dT` and `SnapNum` for the boundary state's check only; `HaloNr` and `Type` in log messages only
- Writes: `NewStellarMass` (assigned whenever the galaxy reaches the budgets: the stars as read, or scaled down when the budgets renormalise; a missing galaxy, an `FFBRegime` 1 galaxy and the initial-boundary state return earlier and leave it untouched), `SupernovaReheatedMass`, `SupernovaEjectedMass`, and with `FIREmodeOn 1` `MassLoading`

## Parameters

- `EnergySN` (energy per supernova, 1.0e51 erg in the run files) and `EtaSN` (supernovae per solar mass of stars formed, 5.0e-3): required, each finite and positive, or `init()` refuses the run naming the parameter and the value. They are package parameters, not constants, and form SAGE26's `EnergySNcode` and `EtaSNcode` through `shared/sage_sf_feedback_physics.h`, as in `sage26_ffb_star_formation` and `sage26_starburst_feedback`.
- `FeedbackReheatingEpsilon`: the reheating efficiency (mass reheated per unit stellar mass, before the FIRE scaling); required, finite and >= 0; the run files hold 2.9.
- `FeedbackEjectionEfficiency`: the fraction of supernova energy available for ejection (before the FIRE scaling); required, within [0, 10] (the shared validator in `shared/sage_sf_feedback_physics.h`, as in the burst and feedback-free-burst modules); the run files hold 0.3.
- `FIREmodeOn`: required, 0 (fixed efficiency) or 1 (FIRE scaling, the run files' value). Any other value, or a missing key, fails initialisation naming the parameter. `sage26_starburst_feedback` reads the same parameter for every burst.
- `SupernovaRecipeOn`: required, 1. A 0 is refused, naming the module, the parameter and the value, because the package does not support switching supernova feedback off: leaving this module and the key out of the run file removes only the disk-path feedback, and the burst feedback of `sage26_starburst_feedback` and the feedback-free-burst feedback of `sage26_ffb_star_formation` stay on; any other value is refused too.
- `KarpovModeOn`: optional, absent meaning SAGE26's default 0, the only supported value; 1 and every other value are refused at initialisation naming the parameter and the value (SAGE26's Karpov et al. model is not implemented).

## Tests

- `_tests/test_unit_sage26_calculate_supernova_feedback.c`: registration and parameter reading, the fixed-efficiency reheating, renormalisation and ejection with its floor, edge cases (no stars, zero `Vvir`, little cold gas), and for `FIREmodeOn 1` the scaling's guards, floor and slopes, the loading cap and `MassLoading`, the energy-driven ejection, the boundary skip and the redshift-table refusal, plus the skipped FFB row.
- `_tests/test_integration_sage26_calculate_supernova_feedback.py`: runs the star-formation chain at `FIREmodeOn 0` and checks that `SupernovaOutflowRate` is exactly the reheating efficiency times the star formation rate, also at a very high efficiency where the renormalisation binds, and that `FeedbackEjectionEfficiency` 0.3 ejects gas into `EjectedGas` where 0 ejects none, with no memory leak.
- The `FIREmodeOn` refusals are covered at package level by `../_tests/test_unit_sage26_parameter_refusals.c`.
