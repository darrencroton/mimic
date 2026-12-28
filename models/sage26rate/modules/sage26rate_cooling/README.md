# `sage26rate_cooling`

Rate laws of cooling and the radio mode. A galaxy's hot gas and CGM cool onto its cold gas. Its black hole accretes a little of the hot gas, and the energy released keeps some of the rest from cooling.

## Transfers and Laws

`t_dyn` is `Rvir / Vvir`. The CGM cools on its cooling time `t_cool` and then falls in on the free-fall time `t_ff`. Without heating the hot gas would cool at the specific rate `c`: a fraction `f_s` falls in as cold streams within `t_dyn`, and the rest cools inside the cooling radius `rcool`. A unit of gas accreted keeps `b` units from cooling.

    c = (f_s + (1 - f_s) min(1, rcool / (2 Rvir))) / t_dyn
    b = (1.34e5 km/s / Vvir)^2
    A = min(Bondi, Eddington, c * HotGas / b)

`A` is the accretion rate of the black hole, in mass per time.

| Transfer | Kind | Coefficient |
|---|---|---|
| `hot_cooling`: `HotGas` to `ColdGas` | Internal, specific rate | `c - b * A / HotGas` |
| `accretion`: `HotGas` to `BlackHoleMass` | Internal, specific rate | `A / HotGas` |
| `cgm_cooling`: `CGMgas` to `ColdGas` | Internal, specific rate | `1 / (t_cool + t_ff)` |

The first two are 0 where there is no hot gas, or `Rvir` or `Vvir` is not positive. The third is 0 where there is no CGM, or `Mvir`, `Rvir` or `Vvir` is not positive. So an orphan, which keeps its `Rvir` and `Vvir` but has no `Mvir`, cools its hot gas, without cold streams, and keeps its CGM. Both reservoirs cool wherever they hold gas, whatever the galaxy's `Regime`; the CGM has no radio mode.

**The CGM's cooling time** is `0.885 x / (h rho_eff)`. `rho_eff` is the density of the CGM weighted by mass, for a profile falling as `r^-1.4` from `0.1 Rvir` to `Rvir` (Carr et al. 2023), and `x` is the product of the gas density and the time it takes to cool, but for a factor of order 1. The free-fall time is `sqrt(2 Rvir^3 / (G Mvir))`.

**The cooling radius** is where the cooling time of an isothermal halo at the virial temperature, `35.9 K * (Vvir / km/s)^2`, equals `t_dyn`. It grows as the square root of the hot gas.

**The cold streams** follow Dekel & Birnboim (2006): `f_s` is near 1 in haloes well below a mass set by the shock mass `MShockMsun` and the clustering mass at the snapshot's redshift, and near 0 above it. Above the shock mass it is 0 once three clustering masses reach the shock mass. `Mvir` and the redshift are fixed over the interval, and so is `f_s`. The clustering mass comes from one of two tables, chosen by `Omega`; `init()` warns when `Omega` is within 0.01 of neither 0.3089 (Uchuu, Planck15) nor 0.25 (Millennium, WMAP1), and the Millennium table is used.

**The Bondi rate** is `RadioModeEfficiency * 2.5 pi G * (0.375 * 0.6 x / h) * BlackHoleMass`. **The Eddington rate** is the accretion that powers 1.3e38 erg/s per solar mass of black hole at a radiative efficiency of 0.1. At the third limit on `A` the heating offsets the cooling in full, and no hot gas cools.

The cooling function is that of Sutherland & Dopita (1993), tabulated in `CoolFunctions/` from 10^4 to 10^8.5 K at eight metallicities and interpolated in both by `cooling_tables.c`. A temperature or metallicity outside the tables takes the value at their edge. `init()` reads the tables, and a lookup changes nothing.

The top of `sage26rate_cooling.c` gives every equation and every symbol with its unit. The factors `1 / h` are there because masses and lengths carry `h` while the unit system does not. The gas that cools takes its metals with it. A black hole has no metal tracer, so the metals that fall in leave the galaxy; the core counts them as leaving the total `metals`.

## Processing Contract

- Supported mode: `process_rates`, in the run's one rate phase
- Acts on the galaxy's own reservoirs, centrals, satellites and orphans alike
- Observers: `CooledGas` gathers what both cooling transfers move in a snapshot and `RadioModeAccretedGas` what the accretion moves. [`sage26rate_record_rates`](../sage26rate_record_rates/README.md) turns them into outputs, which stay 0 if it does not run
- `sage26rate_cooling.h` exports the law and the functions it uses, so that `sage26rate_record_rates` can write the cooling rate, times and radius the law has at the end of the interval

## Properties

- Reads: `Mvir`, `Rvir`, `Vvir`, `HotGas`, `MetalsHotGas`, `CGMgas`, `MetalsCGMgas`, `BlackHoleMass`
- Changes, through the core: `HotGas`, `CGMgas`, `ColdGas` and their metals, `BlackHoleMass`, `CooledGas`, `RadioModeAccretedGas`

## Parameters

Both are required.

- `RadioModeEfficiency`, from 0 to 10; 0 turns the radio mode off
- `MShockMsun`, positive: the shock mass in Msun, without `h`

## Differences from the Parent

- **Heating offsets cooling as it happens.** `sage26` keeps a heating radius, which only grows, and suppresses the cooling by its ratio to the cooling radius. Here there is no memory of past heating: the cooling at any moment is reduced by the accretion at that moment, and the heat offsets the cold streams and the rest of the cooling together.
- **The black hole goes on accreting while it holds the cooling back.** In the parent accretion and heating stop once the heating radius reaches the cooling radius, and the cooling stays off without them until the cooling radius outgrows the heating radius.
- **There is no cap, and the rates have a ceiling.** The parent's rate grows without limit as `rcool` passes `2 Rvir`, and it limits the gas that cools and the gas accreted in a step to what is there. Here the hot gas cools at `1 / t_dyn` at the most, and the CGM at `1 / t_ff`, so neither reservoir can be overdrawn.
- **Both reservoirs cool.** The parent cools only the CGM of a galaxy of `Regime` 0, and leaves any hot gas it holds alone.
- **Accreted gas leaves no metals behind.** An accretion of all the hot gas in the parent can leave what a subtraction rounds to. Here the core moves gas and metals at the same specific rate.

## Tests

- `_tests/test_unit_sage26rate_cooling.c`: every coefficient against values worked out by hand at every limit of the laws; the factors `1 / h`; full suppression; continuity at `rcool = 2 Rvir`; finite coefficients on degenerate rows; a table lookup that keeps no state; the start-up checks.
- `../_tests/test_unit_sage26rate_rate_phase.c`: both reservoirs and the black hole integrated by the core, against the exact solution.
- `../../shared/_tests/test_unit_sage_cooling_physics.c`: the cold-stream fraction and the CGM's density.

## References

- Carr et al. (2023)
- Croton et al. (2006, 2016)
- Dekel & Birnboim (2006)
- Sutherland & Dopita (1993)
- White & Frenk (1991)
