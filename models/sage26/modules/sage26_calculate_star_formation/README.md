# `sage26_calculate_star_formation`

Calculates the stellar mass formed in the disk this substep and stores it in the `NewStellarMass` transport field for the feedback and apply steps. `SFprescription` selects the law: Blitz & Rosolowsky (2006) molecular gas from a radial integration of the disk (1, the run files' value) or the Croton et al. (2006) critical-mass law (0). It also writes the H I diagnostic `H1gas` and, with `SFprescription 1`, `H2gas`.

## Physics

Both laws use the star-forming radius `reff = StarFormingDiskFactor * DiskScaleRadius` and the dynamical time `tdyn = reff / Vvir` of the galaxy's own `Vvir`; a galaxy with a non-positive `Vvir` forms no stars.

- `SFprescription 0`: `strdot = SfrEfficiency * (ColdGas - cold_crit) / tdyn` above the critical mass `cold_crit = 0.19 * Vvir * reff`, and zero below it.
- `SFprescription 1`: the molecular gas `H2gas` of an exponential disk integrated over radius (`shared/sage_h2_physics.h`), capped at `0.74 * ColdGas`, the hydrogen mass; `strdot = SfrEfficiency * H2gas / tdyn` with no critical-mass threshold. A non-positive `Vvir` or disk radius writes `H2gas` 0.
- H I: `H1gas = max(0.74 * ColdGas - H2gas, 0) * (1 - f_ion)`, where `f_ion` is the ionised fraction of an exponential gas disk beyond the radius at which its surface density falls to 0.5 Msun/pc^2 (`shared/sage_hi_physics.h`). It is formed on every ordinary (non-FFB) call, from the cold gas before this substep's star formation and the `H2gas` at that point (inherited under `SFprescription 0`, the BR06 value under `SFprescription 1`). Under both prescriptions the commits of `sage26_apply_star_formation_supernova` then fit it, with `H2gas`, into the hydrogen of the cold gas left after star formation and after feedback.
- `NewStellarMass = strdot * dt`, floored at zero.
- A feedback-free-burst row (`FFBRegime` 1, which occurs only with `EnhancedStarFormationOn` 1) gets no star formation, no H I block and no `NewStellarMass` here.

## Processing Contract

- Supported mode: `process_by_galaxy`
- Expected phase: `galaxy_physics`, before `sage26_calculate_supernova_feedback` and `sage26_apply_star_formation_supernova` (and, in the run files, immediately after `sage26_ffb_star_formation`)
- Receives one galaxy at a time
- A feedback-free-burst row (`FFBRegime` 1) is skipped and nothing on it is written: `sage26_ffb_star_formation` runs that row's transaction
- In the core's first-snapshot boundary state (stored `SnapNum` negative, `dT` not positive) the module writes nothing; any other non-positive interval is an error

## Ordering

**Enforced at init (fails with ERROR if violated):**

1. `sage26_apply_star_formation_supernova` must be configured somewhere in the pipeline — without it `NewStellarMass` is never committed to the reservoirs (silent output loss).

**Not refused:** the apply step's position (its own `init()` requires this module before it in the same substep phase); `sage26_calculate_supernova_feedback` absent or anywhere (its own `init()` checks the order); `sage26_ffb_star_formation` absent (with `EnhancedStarFormationOn 1`, `sage26_determine_ffb_regime` refuses that).

## Properties

- Reads: `FFBRegime`, `Type`, `HaloNr`, `SnapNum`, `dT`, `Vvir`, `ColdGas`, `DiskScaleRadius`, `H2gas`, and with `SFprescription 1` `StellarMass` and `BulgeMass` (the disk stars of the radial integration)
- Writes: `NewStellarMass`, `H1gas`, and with `SFprescription 1` `H2gas`

## Parameters

- `SfrEfficiency`: the star-formation efficiency per dynamical time; required, within [0, 1]; the run files hold 0.05.
- `StarFormingDiskFactor`: the number of disk scale radii over which stars form; required, within [0, 10]; the run files hold 3.0.
- `SFprescription`: required, 0 (Croton et al. 2006) or 1 (Blitz & Rosolowsky 2006, the run files' value).
- `H2RadialIntegrationOn` (1), `H2RadialNBins` (25), `H2RadialRMaxFactor` (5.0): the radial integration, required and accepted only at these values (the single-slab branch is not supported); the integration runs over 25 bins out to 5 disk scale radii.
- `H2DepletionMode`: optional, absent meaning SAGE26's default 0, the only supported value; 1 to 5 and every other value are refused at initialisation naming the parameter and the value (the molecular depletion-time laws are not implemented).

A missing required key, or a value outside the accepted ones (also when `SFprescription` is 0), fails initialisation naming the parameter; `H2DepletionMode` is optional.

## Notes

`NewStellarMass` is a transport field; `sage26_apply_star_formation_supernova` updates the persistent reservoirs. Under `SFprescription 0` the module never writes `H2gas`; the `H1gas` it forms from the cold gas before star formation is fitted into the hydrogen left by the commits' clamp, which runs under both prescriptions, as in SAGE26. `H2DepletionTime_Gyr` is not written.

## Tests

- `_tests/test_unit_sage26_calculate_star_formation.c`: the Croton law above, at and below the critical mass, zero disk radius and `Vvir`, the efficiency's effect, the BR06 branch (guards, stale `H2gas` cleared, `H2gas` within the hydrogen budget, no threshold), lifecycle and memory safety, and the skipped FFB row.
- `_tests/test_integration_sage26_calculate_star_formation.py`: runs the module with the apply step at `SFprescription 0` behind a pipeline that supplies cold gas, checking no memory leak, a finite, non-negative `StarFormationRate` that is positive on some rows, the stars formed bounded by the stellar mass, and no star formation without cold gas.
