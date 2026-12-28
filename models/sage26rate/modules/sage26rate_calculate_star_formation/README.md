# `sage26rate_calculate_star_formation`

Calculates the stellar mass formed in the disk this substep and stores it in the `NewStellarMass` transport field for the feedback and apply steps. The stars form from the Blitz & Rosolowsky (2006) molecular gas, a radial integration of the disk. It also writes that gas, `H2gas`, and the H I diagnostic `H1gas`.

## Physics

The law uses the star-forming radius `reff = StarFormingDiskFactor * DiskScaleRadius` and the dynamical time `tdyn = reff / Vvir` of the galaxy's own `Vvir`; a galaxy with a non-positive `Vvir` forms no stars.

- The molecular gas `H2gas` of an exponential disk is integrated over radius, in 25 annuli out to 5 disk scale radii (`shared/sage_h2_physics.h`), and capped at `0.74 * ColdGas`, the hydrogen mass; `strdot = SfrEfficiency * H2gas / tdyn` with no critical-mass threshold. A non-positive `Vvir` or disk radius writes `H2gas` 0.
- H I: `H1gas = max(0.74 * ColdGas - H2gas, 0) * (1 - f_ion)`, where `f_ion` is the ionised fraction of an exponential gas disk beyond the radius at which its surface density falls to 0.5 Msun/pc^2 (`shared/sage_hi_physics.h`). It is formed on every ordinary (non-FFB) call, from the cold gas before this substep's star formation and the `H2gas` just written. The commits of `sage26rate_apply_star_formation_supernova` then fit it, with `H2gas`, into the hydrogen of the cold gas left after star formation and after feedback.
- `NewStellarMass = strdot * dt`, floored at zero.
- A feedback-free-burst row (`FFBRegime` 1) gets no star formation, no H I block and no `NewStellarMass` here.

## Processing Contract

- Supported mode: `process_by_galaxy`
- Expected phase: `galaxy_physics`, before `sage26rate_calculate_supernova_feedback` and `sage26rate_apply_star_formation_supernova` (and, in the run files, immediately after `sage26rate_ffb_star_formation`)
- Receives one galaxy at a time
- A feedback-free-burst row (`FFBRegime` 1) is skipped and nothing on it is written: `sage26rate_ffb_star_formation` runs that row's transaction
- In the core's first-snapshot boundary state (stored `SnapNum` negative, `dT` not positive) the module writes nothing; any other non-positive interval is an error

## Ordering

**Enforced at init (fails with ERROR if violated):**

1. `sage26rate_apply_star_formation_supernova` must be configured somewhere in the pipeline — without it `NewStellarMass` is never committed to the reservoirs (silent output loss).

**Not refused:** the apply step's position (its own `init()` requires this module before it in the same substep phase); `sage26rate_calculate_supernova_feedback` absent or anywhere (its own `init()` checks the order); `sage26rate_ffb_star_formation` absent (`sage26rate_determine_ffb_regime` refuses that).

## Properties

- Reads: `FFBRegime`, `Type`, `HaloNr`, `SnapNum`, `dT`, `Vvir`, `ColdGas`, `DiskScaleRadius`, `H2gas`, `StellarMass` and `BulgeMass` (the disk stars of the radial integration)
- Writes: `NewStellarMass`, `H1gas`, `H2gas`

## Parameters

- `SfrEfficiency`: the star-formation efficiency per dynamical time; required, within [0, 1]; the run files hold 0.05.
- `StarFormingDiskFactor`: the number of disk scale radii over which stars form; required, within [0, 10]; the run files hold 3.0.

A missing key, or a value outside the accepted ones, fails initialisation naming the parameter.

## Notes

`NewStellarMass` is a transport field; `sage26rate_apply_star_formation_supernova` updates the persistent reservoirs. `H2DepletionTime_Gyr` is not written.

## Tests

This package holds no unit or integration test of this module.
