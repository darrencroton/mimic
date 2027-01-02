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

`M_H2` is the molecular gas of the disc (Blitz & Rosolowsky 2006), one function in [`shared/sage_h2_physics.h`](../../shared/sage_h2_physics.h). There is no threshold and no limiter, because every flux out of the cold gas vanishes with it. The rate per unit of cold gas need not fall all the way. It can first rise as the gas drains, where the new stars press on the gas enough to raise its molecular fraction; it then turns and falls while much of the gas is still there. Where the surface density of the stars stays below 0.1 Msun/pc^2, the least the function uses, new stars add no pressure and the rate falls from the start. In a burst it stays the same.

**Reheating.** `eta = min(FeedbackReheatingEpsilon * F, 2 V_w^2 / Vvir^2)`, and in a feedback-free burst no more than `FFBMaxMassLoading`. `F` is the scaling of Muratov et al. (2015) with the galaxy's own `Vvir` and with redshift, `(1 + z)^1.25 (V / 60 km/s)^-3.2` below 60 km/s and `(1 + z)^1.25 (V / 60 km/s)^-1` above, `V` being `Vvir` but at least 1 km/s. `V_w = sqrt(EtaSN * EnergySN)` is about 501 km/s at the run files' values.

**Ejection.** The energy left over after the reheating ejects `D = max(0, e V_w^2 / Vvir^2 - eta) SFR` of gas per unit time, with `e = min(FeedbackEjectionEfficiency * F, 2)`. It is taken from the central's diffuse gas, which gives the demand until it could no longer meet it for the time `t_w = Rvir_c / V_w` that gas at `V_w` needs to cross the central's halo; what is left then leaves on that time. The time bounds each galaxy's share: several galaxies that form stars at once can drain the central faster. In the table, `limited_rate(demand, content, time)` is `demand / content`, but no more than `1 / time`, and 0 when nothing is demanded (`shared/limited_rate.h`).

**The limit of a burst.** With `FFBRegime` 1 the limited `eta` is the loading everywhere: in the reheating, in `D`, where the energy that the limit leaves unused adds to the ejection, in the metals that leave the disc (`sage26rate_metal_yield`) and in the output `MassLoading`. The limit is an addition to the published model. SAGE26 Paper I (Bradley et al. 2026) gives the star formation rate of a burst, and Paper II (arXiv:2612.10074) has supernova feedback operate in one as in the normal mode, at the same mass loading. Li et al. (2024, equations 23 to 25) have a burst entrain `(1 - epsilon) / epsilon` times its star formation rate in outflowing gas, 4 for `epsilon` = 0.2. Their `epsilon` is a fraction of the inflow and `EnhancedSFEfficiency` an efficiency per dynamical time of the disc, so the one does not follow from the other. Of the cold gas that leaves the disc, the share `(1 - R) / (1 - R + eta)` stays in stars: without the limit a burst with a large loading would make hardly more stars from its gas than any galaxy. Starbursts in mergers and disc instabilities, [`sage26rate_starburst_feedback`](../sage26rate_starburst_feedback/README.md), are not feedback-free bursts and do not read the limit, also where the galaxy's `FFBRegime` is 1.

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
- `FFBMaxMassLoading`, finite and above 0: the largest mass loading of a feedback-free burst. The run files hold 4.0

## Differences from the Parent

- **One law in place of a chain.** `sage26` works out the stars of a step, then the feedback, then scales both down when they exceed the cold gas. Here the gas falls as it is used, so nothing is scaled.
- **The mass loading of a feedback-free burst has a limit.** `sage26` has the same parameter `FFBMaxMassLoading`, with the same place in the reheating, the ejection and `MassLoading`, but there it is optional, and its run files leave it out, so its bursts have the ordinary loading. Setting it to 4 there gives the same loading. The parent still forms the stars of a substep first and lets the reheating take what is left; here the two drain the cold gas together, so the share of it that becomes stars does not depend on the length of a substep.
- **Every annulus of the disc has its molecular gas.** The parent leaves out an annulus with less than 0.001 Msun/pc^2 of gas.
- **Ejection has another limit.** The parent limits a mass: in each substep it ejects what the supernovae ask for, at most all the diffuse gas the central then holds, so it can empty the halo in one substep. This law limits a specific rate, to `1 / t_w` for each galaxy that forms stars: it ejects what they ask for while the gas could meet that for a time `t_w`, and what is left after that drains on `t_w`.

## Tests

- `_tests/test_unit_sage26rate_star_formation.c`: every coefficient against values worked out by hand, for both efficiencies and every branch of the feedback, for a central and a satellite; the loading, reheating and ejection of a burst above, below and at `FFBMaxMassLoading`, and that no value of it changes a bit outside a burst; finite coefficients on degenerate rows; the mass ejected across two clocks, through the core; the start-up checks.
- `../../shared/_tests/test_unit_sage_hydrogen_phases.c`: the molecular gas.

## References

- Blitz & Rosolowsky (2006)
- Croton et al. (2006, 2016)
- Hirschmann et al. (2016)
- Li et al. (2024)
- Muratov et al. (2015)
