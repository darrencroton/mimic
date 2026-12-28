# `sage26rate_ram_pressure_stripping`

Strips cold gas from Type 1 satellites by the ram pressure of their FoF central's hot-phase gas, following SAGE26's `ram_pressure_strip_cold_gas` for its bulk disc (Gunn & Gott 1972). The stripped gas and its metals join the satellite's own CGM or hot gas, from which `sage26rate_satellite_stripping` passes the baryon excess to the central.

## Physics

The medium is all of the central's hot-phase gas, each reservoir in the profile its cooling recipe assumes: `HotGas` as the singular isothermal sphere `HotGas / (4 pi Rvir r^2)` and `CGMgas` as the CGM recipe's power law (`mimic_sage_cgm_gas_density` in `shared/sage_cooling_physics.h`: `alpha` 1.4 from `0.1 Rvir` to `Rvir`, flat inside `0.1 Rvir`, zero beyond `Rvir`). Both are evaluated at the satellite's physical distance `r` from the central: the comoving separation of their positions, each component wrapped into `[-BoxSize / 2, BoxSize / 2]`, times the scale factor of the snapshot being evolved to (`AA[ctx->snapshot_number]`; the row's `SnapNum` is still its progenitor's during the substeps, and SAGE26 has already moved its galaxy's `SnapNum` to the snapshot being evolved to, so the two name the same snapshot). The ram pressure is `P_ram = rho v^2`, with `v` the satellite's velocity relative to the central.

The satellite's cold gas and disc stars are exponential discs with the common scale radius `r_d = DiskScaleRadius`, so the restoring pressure at radius `x r_d` is `P0 exp(-2x)`, with `P0 = 2 pi G Sigma_gas,0 (Sigma_gas,0 + Sigma_*,0)`, `Sigma_*,0` from the disc stars `StellarMass - BulgeMass` (0 when not positive). The gas beyond `x_s = 0.5 ln(P0 / P_ram)` is stripped, all of it when `P_ram >= P0` (`x_s = 0`).

`RamPressureRadius` holds the truncation `x_t` as a ratchet (-1 for a disc never truncated). The gas left inside `x_t` fills the truncated disc, so its central surface density is `ColdGas / (2 pi r_d^2 m(x_t))`, with `m(x) = 1 - (1 + x) exp(-x)` the disc mass inside `x`, and only the gas between `x_s` and `x_t`, `ColdGas (1 - m(x_s) / m(x_t))`, is removed, when `x_s < x_t`. In exact arithmetic a second call at fixed pressure removes nothing, so the stripping does not depend on the substep count. When gas is removed `RamPressureRadius` becomes `x_s`, narrowed to float (the property is a float), so in the module a second call at fixed pressure can remove an amount of the size of that rounding.

The metals go with the gas at the cold gas's metallicity, all of them when all the gas goes (`mimic_remove_gas`, `shared/metallicity.h`). With the satellite's `Regime` 0 the gas and metals join the satellite's `CGMgas` and `MetalsCGMgas`; otherwise its `HotGas` and `MetalsHotGas`. Then `H2gas` and `H1gas` are fitted into the hydrogen `0.74 ColdGas` of the cold gas left (`mimic_sage_clamp_phases_to_hydrogen`).

SAGE26 returns without stripping when the satellite has no cold gas, the central has no hot plus CGM gas, the central's `Rvir` is not positive, `r` is not in `(0, Rvir]`, `P_ram` is not positive, `DiskScaleRadius` is not positive, `m(x_t)` is not positive, `x_s >= x_t` for a truncated disc, or the gas to strip is not positive; the module returns at each of them.

Two SAGE26 behaviours are mirrored and marked `SAGE parity:` in the source:

- A disc stripped to `x_s = 0` stores `RamPressureRadius` 0, so `m(x_t) = 0` and the satellite is never stripped again, even after it cools new cold gas.
- `RamPressureRadius` is written only when gas is removed: at a very large `x_s` the disc mass inside it is 1 in double, nothing is stripped and the disc stays untruncated.

The dust SAGE26 moves with the gas (`ColdDust`, `CGMDust`, `HotDust`) has no package counterpart: the package has no dust.

Positions, velocities and the central's `Rvir` are the floats SAGE26 holds: the central's `Rvir` is narrowed to float and the position and velocity differences are float subtractions. The reservoirs and the rest of the arithmetic, `StellarMass - BulgeMass` included, are double precision. The core updates a galaxy's `Rvir` only at a snapshot where its `Mvir` grows, as SAGE26 does.

Every Type 0 row's `RamPressureRadius` is reset to -1 at its turn: a central's disc is not truncated. SAGE26 resets it for every FoF central at progenitor joining; only a Type 1 call stores a value and a central's value is never read, so the two give the same output.

## Processing Contract

- Supported mode: `process_by_galaxy`, expected in `galaxy_physics` immediately before `sage26rate_satellite_stripping`, SAGE26's position in its galaxy loop.
- Receives one galaxy at a time and reads the FoF central through `ctx->central_galaxy`. Only a live Type 1 row is stripped; a Type 2 (orphan) row is never stripped and a Type 0 row is only reset.
- The routine takes no interval, so the module reads no `dT` and acts at the first snapshot as at any other (a first-snapshot group holds no Type 1).

## Ordering

`init()` refuses a pipeline without `sage26rate_set_disk_scale_radius` in `pre_timestep` as `process_full_halo`, since every `DiskScaleRadius` would be 0 and nothing stripped. Advisory:

- In the by-galaxy pass the rows run in workspace order, SAGE26's order, which puts the central ahead of every Type 1 satellite, so the module reads the central's hot and CGM gas after the central's own update in the substep and after the credits of galaxies earlier in the order, as SAGE26 does. An orphan can come before its central: its feedback can then change the central's hot-phase or ejected gas after Mimic's infall and reincorporation and before SAGE26's, so the gas a later satellite reads can differ from SAGE26's. Such a group occurs in 18 of 20,960,121 FoF group builds on Millennium tree files 0 to 15 and in none on mini-Millennium, micro-Uchuu or mini-Uchuu tree files 0 to 3 (the counts are in the [`models/sage26/README.md`](../../../sage26/README.md)); the effect of that order on those groups is not measured. A full-halo placement is refused at start-up, since the module supports only `process_by_galaxy`. A by-galaxy placement in a phase before `galaxy_physics` would read the central before those updates.
- Placed before `sage26rate_satellite_stripping`, the gas a satellite loses here joins its own hot gas or CGM, from which that module passes the baryon excess to the central in the same substep.
- A run without `sage26rate_determine_regime` is not refused here (`sage26rate_regime_aware_cooling` refuses it): every `Regime` keeps its creation value -1, so the gas goes to the hot gas.

## Properties

- Reads: `Type`, `ColdGas`, `MetalsColdGas`, `StellarMass`, `BulgeMass`, `DiskScaleRadius`, `RamPressureRadius`, `Regime`, `H2gas`, `H1gas`, `HotGas`, `MetalsHotGas`, `CGMgas`, `MetalsCGMgas` and the halo's `Pos` and `Vel` (the satellite's); `HotGas`, `CGMgas` and the halo's `Pos`, `Vel` and `Rvir` (the central's)
- Reads from the run configuration: `BoxSize`, `AA[ctx->snapshot_number]` and `G`
- Writes (the satellite's): `ColdGas`, `MetalsColdGas`, `RamPressureRadius`, `H2gas`, `H1gas`, and `HotGas` and `MetalsHotGas` or `CGMgas` and `MetalsCGMgas`; `RamPressureRadius` of a Type 0 row

`RamPressureRadius` (`model_properties.yaml`) is package-private state, not written to output; this module is its only writer.

## Parameters

None.

## Tests

- `_tests/test_unit_sage26rate_ram_pressure_stripping.c`, each case on one reference configuration worked by hand:
  - `test_reference_strip`: the reference strip at a stated distance, velocity, central hot and CGM gas and disc, with its gas, metals, destination, hydrogen and `RamPressureRadius`, the central unchanged.
  - `test_full_strip_leaves_no_metals`: a disc stripped whole hands on all of its metals, though a plain subtraction would leave some behind.
  - `test_strip_against_cgm_or_hot_gas_alone`: each reservoir of the central alone sets the pressure.
  - `test_early_returns`: every early return leaves both galaxies unchanged.
  - `test_ratchet`: half the velocity difference strips nothing and keeps `RamPressureRadius`; twice it strips the gas between the new radius and the old.
  - `test_fully_stripped_satellite_is_never_stripped_again`: a pressure above `P0` strips the whole disc, and the satellite is not stripped again after new cold gas.
  - `test_radius_kept_from_one_snapshot_to_the_next`: the core's inheritance carries `RamPressureRadius` bit for bit into the descendant, whose strip beyond the kept radius removes nothing.
  - `test_destination`: the CGM for `Regime` 0 and the hot gas for `Regime` 1.
  - `test_hydrogen_clamp`: `H2gas` and `H1gas` fitted into the hydrogen of the cold gas left.
  - `test_periodic_distance`: the periodic distance across both box edges.
  - `test_scale_factor_of_the_snapshot_evolved_to`: the scale factor of `ctx->snapshot_number`, not of `SnapNum`.
  - `test_central_reset_and_orphan_untouched`: the Type 0 reset and an untouched Type 2.
  - `test_central_rvir_narrowed_to_float`: a satellite at a distance between the central's double `Rvir` and its float `Rvir` is stripped, as SAGE26's comparison with the float gives.
  - `test_null_and_ngal`: `ngal` other than 1 is an error; a NULL galaxy is skipped; a missing context, central or central galaxy is an error and strips nothing.
  - `test_strip_reads_central_after_its_update`: through the core's by-galaxy pass, with the central first, a later satellite's strip reads the central's hot gas or CGM after `sage26rate_satellite_stripping` has credited it with an earlier satellite's baryon excess in the same substep, and the central's `RamPressureRadius` is reset to -1 at its own turn.
- `_tests/test_integration_sage26rate_ram_pressure_stripping.py`: a regime, infall, disc and cooling pipeline run without the module and with it on the trees of the simulation package the tier is built for (mini-Millennium has the bound).
  - `test_stripping_moves_satellites_cold_gas_to_their_hot_gas`: the runs complete without a memory leak and with finite values, satellites lose cold gas to their hot and CGM gas, and the population's cold, hot and CGM gas stays within the bound a moved, not deleted, strip gives, one bound per simulation package (`GAS_TOLERANCES`).

## References

- Gunn, J. E. & Gott, J. R. (1972), ApJ 176, 1: the ram-pressure stripping criterion.
- Stevens, A. R. H., Croton, D. J. & Mutch, S. J. (2016), MNRAS 461, 859 (DarkSage): the same criterion per annulus, with the host's hot gas.
