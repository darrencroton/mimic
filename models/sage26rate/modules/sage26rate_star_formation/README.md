# `sage26rate_star_formation`

Rate laws of star formation and the supernovae it brings. Cold gas forms stars; their supernovae reheat more of it, into the diffuse gas of the FoF central, and eject some of that gas from the central's halo. Feedback-free bursts are included.

## Transfers and Laws

The diffuse gas of the central (subscript `c`) is its CGM where its `Regime` is 0 and its hot gas otherwise. `SFR` is the mass of stars formed per unit time and `R` is `RecycleFraction`.

| Transfer | Kind | Coefficient |
|---|---|---|
| `stars`: `ColdGas` to `StellarMass` | Internal, specific rate | `(1 - R) SFR / Cold` |
| `reheating_hot`, `reheating_cgm`: `ColdGas` to the central's `HotGas` or `CGMgas` | Internal, specific rate | `eta SFR / Cold` |
| `ejection_hot`, `ejection_cgm`: the central's `HotGas` or `CGMgas` to its `EjectedGas` | Internal on the central, specific rate | `limited_rate(r D, Diffuse_c, t_w)` |

Of each pair, the transfer of the reservoir that the central's `Regime` does not name is 0.

**Star formation** runs on the dynamical time of the disc, `t_disc = StarFormingDiskFactor * DiskScaleRadius / Vvir`:

    SFR = SfrEfficiency * M_H2 / t_disc            FFBRegime 0
    SFR = EnhancedSFEfficiency * Cold / t_disc     FFBRegime 1, a feedback-free burst

`M_H2` is the molecular gas of the disc (Blitz & Rosolowsky 2006), one function in [`shared/sage_h2_physics.h`](../../shared/sage_h2_physics.h). There is no threshold and no limiter: every rate falls with the cold gas.

**Reheating.** `eta = min(FeedbackReheatingEpsilon * F, 2 V_w^2 / Vvir^2)`. `F` is the scaling of Muratov et al. (2015) with the galaxy's own `Vvir` and with redshift, `(1 + z)^1.25 (V / 60 km/s)^-3.2` below 60 km/s and `(1 + z)^1.25 (V / 60 km/s)^-1` above, `V` being `Vvir` but at least 1 km/s. `V_w = sqrt(EtaSN * EnergySN)` is about 501 km/s at the run files' values.

**Ejection.** The energy left over after the reheating ejects `D = max(0, e V_w^2 / Vvir^2 - eta) SFR` of gas per unit time, with `e = min(FeedbackEjectionEfficiency * F, 2)`. It is taken from the central's diffuse gas, no faster than on `t_w = Rvir_c / V_w`, the time gas at `V_w` needs to cross the central's halo.

**Two clocks.** The core applies a rate on the central's reservoir over the central's interval, while `D` is per unit of the galaxy's own time. `r = dT / dT_c` turns one into the other, inside the limit, so that a satellite whose interval differs from the central's ejects what its own stars call for.

Stars form where there is cold gas, a disc radius and a positive `Vvir`; all five coefficients are 0 otherwise. Ejection also needs positive intervals of both galaxies and a positive `Rvir` of the central.

The top of `sage26rate_star_formation.c` gives every equation and every symbol with its unit.

## Processing Contract

- Supported mode: `process_rates`, in the run's one rate phase; it reads the FoF central
- Acts on centrals, satellites and orphans alike
- Observers: `DiscStarsFormed` gathers the mass the stars gain in a snapshot, after recycling, and `ReheatedGas` the gas reheated, both on the galaxy that forms the stars. [`sage26rate_record_rates`](../sage26rate_record_rates/README.md) turns them into outputs, and [`sage26rate_sample_disk_history`](../sage26rate_sample_disk_history/README.md) samples the first in every substep
- [`sage26rate_metal_yield`](../sage26rate_metal_yield/README.md) is slaved to the transfer `stars`
- `sage26rate_star_formation.h` exports the mass loading, which the metal yield and `sage26rate_record_rates` use

## Properties

- Reads: `Vvir`, `dT`, `FFBRegime`, `ColdGas`, `StellarMass`, `BulgeMass`, `DiskScaleRadius`; of the central: `Rvir`, `dT`, `Regime`, `HotGas`, `CGMgas`
- Changes, through the core: `ColdGas` and `StellarMass`, the central's `HotGas`, `CGMgas` and `EjectedGas`, the metals of each, `DiscStarsFormed`, `ReheatedGas`

## Parameters

All are required.

- `SfrEfficiency` and `EnhancedSFEfficiency`, from 0 to 1
- `StarFormingDiskFactor`, above 0 and at most 10
- `RecycleFraction`, from 0 to below 1
- `EnergySN` (erg) and `EtaSN` (per solar mass of stars formed), positive
- `FeedbackReheatingEpsilon`, at least 0
- `FeedbackEjectionEfficiency`, from 0 to 10

## Differences from the Parent

- **One law in place of a chain.** `sage26` works out the stars of a step, then the feedback, then scales both down when they exceed the cold gas. Here the gas falls as it is used, so nothing is scaled.
- **A feedback-free burst reheats and ejects by the same equations** as any other galaxy. The parent caps the burst's stars at the cold gas and leaves the mass they reheat as it was.
- **Every annulus of the disc has its molecular gas.** The parent leaves out an annulus with less than 0.001 Msun/pc^2 of gas.
- **Ejection has a time scale.** The parent takes the ejected gas from the central at once, up to all it holds.

## Tests

- `_tests/test_unit_sage26rate_star_formation.c`: every coefficient against values worked out by hand, for both efficiencies and every branch of the feedback, for a central and a satellite; finite coefficients on degenerate rows; the mass ejected across two clocks, through the core; the start-up checks.
- `../../shared/_tests/test_unit_sage_hydrogen_phases.c`: the molecular gas.

## References

- Blitz & Rosolowsky (2006)
- Croton et al. (2006, 2016)
- Hirschmann et al. (2016)
- Li et al. (2024)
- Muratov et al. (2015)
