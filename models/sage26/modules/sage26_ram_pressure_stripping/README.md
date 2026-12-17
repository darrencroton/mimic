# `sage26_ram_pressure_stripping`

Strips cold gas from Type 1 satellites by the ram pressure of their FoF central's hot-phase gas, following SAGE26's `ram_pressure_strip_cold_gas` for its bulk disc (`DarkSAGEMode` 0, the only mode the package accepts; Gunn & Gott 1972). The stripped gas and its metals join the satellite's own CGM or hot gas, from which `sage26_satellite_stripping` passes the baryon excess to the central.

## Physics

The medium is all of the central's hot-phase gas, each reservoir in the profile its cooling recipe assumes: `HotGas` as the singular isothermal sphere `HotGas / (4 pi Rvir r^2)` and `CGMgas` as the CGM recipe's power law (`mimic_sage_cgm_gas_density` in `shared/sage_cooling_physics.h`: `alpha` 1.4 from `0.1 Rvir` to `Rvir`, flat inside `0.1 Rvir`, zero beyond `Rvir`). Both are evaluated at the satellite's physical distance `r` from the central: the comoving separation of their positions, each component wrapped into `[-BoxSize / 2, BoxSize / 2]`, times the scale factor of the snapshot being evolved to (`AA[ctx->snapshot_number]`; the row's `SnapNum` is still its progenitor's during the substeps, and SAGE26 has already moved its galaxy's `SnapNum` to the snapshot being evolved to, so the two name the same snapshot). The ram pressure is `P_ram = rho v^2`, with `v` the satellite's velocity relative to the central.

The satellite's cold gas and disc stars are exponential discs with the common scale radius `r_d = DiskScaleRadius`, so the restoring pressure at radius `x r_d` is `P0 exp(-2x)`, with `P0 = 2 pi G Sigma_gas,0 (Sigma_gas,0 + Sigma_*,0)`, `Sigma_*,0` from the disc stars `StellarMass - BulgeMass` (0 when not positive). The gas beyond `x_s = 0.5 ln(P0 / P_ram)` is stripped, all of it when `P_ram >= P0` (`x_s = 0`).

`RamPressureRadius` holds the truncation `x_t` as a ratchet (-1 for a disc never truncated). The gas left inside `x_t` fills the truncated disc, so its central surface density is `ColdGas / (2 pi r_d^2 m(x_t))`, with `m(x) = 1 - (1 + x) exp(-x)` the disc mass inside `x`, and only the gas between `x_s` and `x_t`, `ColdGas (1 - m(x_s) / m(x_t))`, is removed, when `x_s < x_t`. At fixed pressure a second call removes nothing, so the stripping does not depend on the substep count. When gas is removed `RamPressureRadius` becomes `x_s`, narrowed to float.

The metals go with the gas at the cold gas's metallicity (all of them when all the gas goes), capped at `MetalsColdGas`. With `CGMrecipeOn` 1 and the satellite's `Regime` 0 the gas and metals join the satellite's `CGMgas` and `MetalsCGMgas`; otherwise its `HotGas` and `MetalsHotGas`. Then `H2gas` and `H1gas` are fitted into the hydrogen `0.74 ColdGas` of the cold gas left (`mimic_sage_clamp_phases_to_hydrogen`, under every star-formation prescription, as SAGE26 applies it here).

SAGE26 returns without stripping when the satellite has no cold gas, the central has no hot plus CGM gas, the central's `Rvir` is not positive, `r` is not in `(0, Rvir]`, `P_ram` is not positive, `DiskScaleRadius` is not positive, `m(x_t)` is not positive, `x_s >= x_t` for a truncated disc, or the gas to strip is not positive; the module returns at each of them, in that order.

Two SAGE26 behaviours are mirrored and marked `SAGE parity:` in the source:

- A disc stripped to `x_s = 0` stores `RamPressureRadius` 0, so `m(x_t) = 0` and the satellite is never stripped again, even after it cools new cold gas.
- `RamPressureRadius` is written only when gas is removed: at a very large `x_s` the disc mass inside it is 1 in double, nothing is stripped and the disc stays untruncated.

The dust SAGE26 moves with the gas (`ColdDust`, `CGMDust`, `HotDust`) has no package counterpart: the package refuses `DustySAGEMode` other than 0, under which SAGE26's dust is zero.

Positions, velocities, the central's `Rvir` and the reservoirs are the floats SAGE26 holds: the central's `Rvir` is narrowed to float, the position and velocity differences and `StellarMass - BulgeMass` are float subtractions, the rest is double arithmetic, and the reservoirs are stored as floats. The core updates a galaxy's `Rvir` only at a snapshot where its `Mvir` grows, as SAGE26 does.

Every Type 0 row's `RamPressureRadius` is reset to -1 at its turn, whatever the switch: a central's disc is not truncated. SAGE26 resets it for every FoF central at progenitor joining; only a Type 1 call stores a value and a central's value is never read, so the two give the same output.

## Processing Contract

- Supported mode: `process_by_galaxy`, expected in `galaxy_physics` immediately before `sage26_satellite_stripping`, SAGE26's position in its galaxy loop.
- Receives one galaxy at a time and reads the FoF central through `ctx->central_galaxy`. Only a live Type 1 row is stripped; a Type 2 (orphan) row is never stripped and a Type 0 row is only reset.
- The routine takes no interval, so the module reads no `dT` and acts at the first snapshot as at any other (a first-snapshot group holds no Type 1).

## Ordering

`init()` checks only its two parameters and refuses no placement or partner. Advisory:

- In the by-galaxy pass the rows run in workspace order, the central first, so the module reads the central's hot and CGM gas after the central's own update in the substep and after the credits of satellites earlier in the order, as SAGE26 does. A full-halo placement, or a phase before `galaxy_physics`, would read the central before those updates.
- Placed before `sage26_satellite_stripping`, the gas a satellite loses here is counted in the baryon excess that module passes to the central in the same substep.
- Without `sage26_set_disk_scale_radius` every `DiskScaleRadius` keeps its creation value 0 and nothing is stripped.
- `CGMrecipeOn 1` without `sage26_determine_regime` is not refused: every `Regime` keeps its creation value -1, so the gas goes to the hot gas.

## Properties

- Reads: `Type`, `ColdGas`, `MetalsColdGas`, `StellarMass`, `BulgeMass`, `DiskScaleRadius`, `RamPressureRadius`, `Regime`, `H2gas`, `H1gas`, `HotGas`, `MetalsHotGas`, `CGMgas`, `MetalsCGMgas` and the halo's `Pos` and `Vel` (the satellite's); `HotGas`, `CGMgas` and the halo's `Pos`, `Vel` and `Rvir` (the central's)
- Reads from the run configuration: `BoxSize`, `AA[ctx->snapshot_number]` and `G`
- Writes (the satellite's): `ColdGas`, `MetalsColdGas`, `RamPressureRadius`, `H2gas`, `H1gas`, and `HotGas` and `MetalsHotGas` or `CGMgas` and `MetalsCGMgas`; `RamPressureRadius` of a Type 0 row

`RamPressureRadius` (`model_properties.yaml`) is package-private state, not written to output; this module is its only writer.

## Parameters

- `RamPressureStrippingOn` (required, 0 or 1): 1 strips; 0 strips nothing (Type 0 rows are still reset).
- `CGMrecipeOn` (required, 0 or 1): 1 sends the gas of a satellite in `Regime` 0 to its CGM; 0 sends all of it to the hot gas.

A missing key or any other value fails initialisation naming the parameter and the value.

## Tests

- `_tests/test_unit_sage26_ram_pressure_stripping.c`: a reference strip at a stated distance, velocity, central hot and CGM gas and disc, with its gas, metals, hydrogen and `RamPressureRadius` worked by hand; each reservoir of the central alone; every early return; the ratchet; a fully stripped satellite never stripped again; the destination in the four `CGMrecipeOn` and `Regime` combinations; the hydrogen clamp; the periodic distance across both box edges; the scale factor of `ctx->snapshot_number`, not of `SnapNum`; the switch at 0; the Type 0 reset and an untouched Type 2; and, through the core's by-galaxy pass, a satellite's strip reading the central's hot gas or CGM after an earlier satellite's stripping has credited it in the same substep.
- `_tests/test_integration_sage26_ram_pressure_stripping.py`: an infall, disc and cooling pipeline on the committed mini-Millennium test trees, run without the module, with it at 0 (every output field identical to the run without it) and at 1 (satellites lose cold gas to their hot gas, and the population's cold plus hot gas stays within the bound a moved, not deleted, strip gives).
- The `RamPressureStrippingOn` and `CGMrecipeOn` refusals are covered at package level by `../_tests/test_unit_sage26_parameter_refusals.c`.

## References

- Gunn, J. E. & Gott, J. R. (1972), ApJ 176, 1: the ram-pressure stripping criterion.
- Stevens, A. R. H., Croton, D. J. & Mutch, S. J. (2016), MNRAS 461, 859 (DarkSage): the same criterion per annulus, with the host's hot gas.
