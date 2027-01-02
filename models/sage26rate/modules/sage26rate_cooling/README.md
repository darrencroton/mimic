# `sage26rate_cooling`

Rate laws of cooling and the radio mode. A galaxy's hot gas and CGM cool onto its cold gas, and part of the hot gas falls in as cold streams. Its black hole accretes a little of the hot gas, and the energy released keeps the gas inside a radius hot. That radius never shrinks, so past heating goes on holding the cooling back. It does not hold back the streams.

## Transfers and Laws

`t_dyn` is `Rvir / Vvir`. The CGM cools on its cooling time `t_cool` and then falls in on the free-fall time `t_ff`. A fraction `f_s` of the hot gas falls in as cold streams within `t_dyn`, at the rate `S` in mass per time. Without heating the rest would cool by radiation inside the cooling radius `rcool`, at the rate `C`, or `c` per unit of hot gas. A unit of gas accreted keeps `b` units from cooling:

    S = f_s / t_dyn * HotGas
    c = (1 - f_s) min(1, rcool / (2 Rvir)) / t_dyn
    C = c * HotGas
    b = (1.34e5 km/s / Vvir)^2
    A = min(Bondi, Eddington, C / b)
    s = rcool * b A / C

`A` is the accretion rate of the black hole, in mass per time, and `s` the radius that its present heating supports. `Rheat` is the largest `s` the galaxy has reached, which [`sage26rate_remember_heating`](../sage26rate_remember_heating/README.md) keeps. The heating is that of equations 16 to 20 of Croton et al. (2016) with the limit `C / b` added, and the streams are added after it, as in equations 19, 20 and 23 of Bradley et al. (2026).

| Transfer | Kind | Coefficient |
|---|---|---|
| `hot_cooling`: `HotGas` to `ColdGas` | Internal, specific rate | `f_s / t_dyn + c * max(0, 1 - max(Rheat, s) / rcool)` |
| `accretion`: `HotGas` to `BlackHoleMass` | Internal, specific rate | `A / HotGas` |
| `cgm_cooling`: `CGMgas` to `ColdGas` | Internal, specific rate | `1 / (t_cool + t_ff)` |

Where `Rheat` is not above `s` the second term of the first is `c - b * A / HotGas`, and the code evaluates it so. The first two coefficients are 0 where there is no hot gas, or `Rvir` or `Vvir` is not positive. Where `rcool` or `C` is not positive, as where all the hot gas is in streams (`f_s` = 1), nothing is accreted and only the streams flow. The third is 0 where there is no CGM, or `Mvir`, `Rvir` or `Vvir` is not positive. So an orphan, which keeps its `Rvir` and `Vvir` but has no `Mvir`, cools its hot gas, without cold streams, and keeps its CGM. Both reservoirs cool wherever they hold gas, whatever the galaxy's `Regime`; the CGM has no radio mode.

**The memory.** The law reads `Rheat` as it stands at the start of the rate segment and does not write it. The black hole goes on accreting, at the rate its present state gives, while past heating holds the cooling back; Croton et al. (2016) do not say whether it should.

**The limit `C / b`** is the one the parent's code applies to its heating, which it holds to the cooling, here measured against the full cooling; the paper states none. Without it `s` could pass the cooling radius of the moment. Where it sets `A`, `s` is `rcool`, only the streams bring hot gas in, and the accretion coefficient is `c / b`, formed without dividing by the hot gas.

**The CGM's cooling time** is `0.885 x / (h rho_eff)`. `rho_eff` is the density of the CGM weighted by mass, for a profile falling as `r^-1.4` from `0.1 Rvir` to `Rvir` (Carr et al. 2023), and `x` is the product of the gas density and the time it takes to cool, but for a factor of order 1. The free-fall time is `sqrt(2 Rvir^3 / (G Mvir))`.

**The cooling radius** is where the cooling time of an isothermal halo at the virial temperature, `35.9 K * (Vvir / km/s)^2`, equals `t_dyn`. It grows as the square root of the hot gas.

**The cold streams** follow Dekel & Birnboim (2006): `f_s` is near 1 in haloes well below a mass set by the shock mass `MShockMsun` and the clustering mass at the snapshot's redshift, and near 0 above it. Above the shock mass it is 0 once three clustering masses reach the shock mass. `Mvir` and the redshift are fixed over the interval, and so is `f_s`. The clustering mass comes from one of two tables, chosen by `Omega`; `init()` warns when `Omega` is within 0.01 of neither 0.3089 (Uchuu, Planck15) nor 0.25 (Millennium, WMAP1), and the Millennium table is used.

**The Bondi rate** is `RadioModeEfficiency * 2.5 pi G * (0.375 * 0.6 x / h) * BlackHoleMass`. **The Eddington rate** is the accretion that powers 1.3e38 erg/s per solar mass of black hole at a radiative efficiency of 0.1.

The cooling function is that of Sutherland & Dopita (1993), tabulated in `CoolFunctions/` from 10^4 to 10^8.5 K at eight metallicities and interpolated in both by `cooling_tables.c`. A temperature or metallicity outside the tables takes the value at their edge. `init()` reads the tables, and a lookup changes nothing.

The top of `sage26rate_cooling.c` gives every equation and every symbol with its unit. The factors `1 / h` are there because masses and lengths carry `h` while the unit system does not. The gas that cools takes its metals with it. A black hole has no metal tracer, so the metals that fall in leave the galaxy; the core counts them as leaving the total `metals`.

## Processing Contract

- Supported mode: `process_rates`, in the run's one rate phase
- Acts on the galaxy's own reservoirs, centrals, satellites and orphans alike
- Requires `sage26rate_remember_heating` alone in one substep phase before the rate phase and alone in one after it. `init()` refuses to start without that module, which checks where its two entries stand
- Observers: `CooledGas` gathers what both cooling transfers move in a snapshot and `RadioModeAccretedGas` what the accretion moves. [`sage26rate_record_rates`](../sage26rate_record_rates/README.md) turns them into outputs, which stay 0 if it does not run
- `sage26rate_cooling.h` exports the law, for `sage26rate_remember_heating`, which needs `s`, and for `sage26rate_record_rates`, which writes the cooling rate and its parts, the times and the radius the law has at the end of the interval

## Properties

- Reads: `Mvir`, `Rvir`, `Vvir`, `HotGas`, `MetalsHotGas`, `CGMgas`, `MetalsCGMgas`, `BlackHoleMass`, `Rheat`
- Changes, through the core: `HotGas`, `CGMgas`, `ColdGas` and their metals, `BlackHoleMass`, `CooledGas`, `RadioModeAccretedGas`

## Parameters

Both are required.

- `RadioModeEfficiency`, from 0 to 10; 0 turns the radio mode off
- `MShockMsun`, positive: the shock mass in Msun, without `h`

## Differences from the Parent

- **Heating is measured against the full radiative cooling.** By default `sage26` measures the heating against the whole cooling, streams included, that its heating radius has already reduced, so under steady heating the radius moves out from substep to substep, and a new radius acts only from the next substep. Here `s` is measured against `C`, as published, and acts at once. The parent's option `PublishedRadioHeating` 1 gives this physics, with the same limit `C / b`.
- **The cold streams flow whatever the heating.** By default the parent's heating radius holds back the streams with the rest of the cooling, and stops both from 0.99 of the cooling radius. Here, as in the parent with `PublishedRadioHeating` 1, it acts on the radiative cooling alone, which stops where the heating radius reaches the cooling radius.
- **The black hole goes on accreting while the radius holds the cooling back.** By default the parent's accretion is limited to what offsets the cooling that is left, so it stops once the heating radius holds back all of it, and starts again when the cooling radius has outgrown that. Here it depends on the present state alone, as it does in the parent with `PublishedRadioHeating` 1.
- **The radius of the moment acts throughout a substep.** The parent forms its rates once in a substep, with either setting. Here `s` follows the gas and the black hole as the laws are integrated, and only `Rheat` is brought up to date between the rate segments.
- **There is no cap, and the rates have a ceiling.** The parent's rate grows without limit as `rcool` passes `2 Rvir`, and it limits the gas that cools and the gas accreted in a step to what is there. Here the hot gas cools at `1 / t_dyn` at the most, and the CGM at `1 / t_ff`, so neither reservoir can be overdrawn.
- **Both reservoirs cool.** The parent cools only the CGM of a galaxy of `Regime` 0, and leaves any hot gas it holds alone.
- **Accreted gas leaves no metals behind.** An accretion of all the hot gas in the parent can leave what a subtraction rounds to. Here the core moves gas and metals at the same specific rate.

## Tests

- `_tests/test_unit_sage26rate_cooling.c`: every coefficient against values worked out by hand at every limit of the laws, without and with past heating, for no, some and only cold streams; the onset of the third limit, bit for bit; the factors `1 / h`; full suppression; continuity at `rcool = 2 Rvir`; finite coefficients on degenerate rows; a table lookup that keeps no state; the start-up checks.
- `../_tests/test_unit_sage26rate_rate_phase.c`: both reservoirs and the black hole integrated by the core, against the exact solution.
- `../../shared/_tests/test_unit_sage_cooling_physics.c`: the cold-stream fraction and the CGM's density.

## References

- Bradley et al. (2026), equations 19, 20 and 23
- Carr et al. (2023)
- Croton et al. (2006, 2016), equations 16 to 20 of the second
- Dekel & Birnboim (2006)
- Sutherland & Dopita (1993)
- White & Frenk (1991)
