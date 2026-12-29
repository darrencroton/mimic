# `sage16rate_cooling`

Rate laws of cooling and the radio mode. A galaxy's hot gas cools onto its cold gas. Its black hole accretes a little of the same hot gas, and the energy released keeps some of the rest from cooling.

## Transfers and Laws

`t_dyn` is `Rvir / Vvir`. Without heating the hot gas would cool at the specific rate `c`, and a unit of gas accreted keeps `b` units from cooling:

    c = g(y) / t_dyn,  y = rcool / Rvir
    g = y / 2                for y <= 1
      = 1/2 + 5 (y - 1)      for 1 < y < 1.1
      = 1                    for y >= 1.1
    b = (1.34e5 km/s / Vvir)^2
    A = min(Bondi, Eddington, c * HotGas / b)

`A` is the accretion rate of the black hole, in mass per time.

While the cooling radius lies inside the halo the gas cools at the rate of equation 6 of Croton et al. (2016), which reaches half of free fall at `rcool = Rvir`. That equation holds for `rcool < Rvir`; beyond, the gas falls in on the dynamical time. The rate therefore doubles at the virial radius, and the short rise up to `1.1 Rvir` keeps the law continuous for the integrator.

| Transfer | Kind | Coefficient |
|---|---|---|
| `cooling`: `HotGas` to `ColdGas` | Internal, specific rate | `c - b * A / HotGas` |
| `accretion`: `HotGas` to `BlackHoleMass` | Internal, specific rate | `A / HotGas` |

Both are 0 where there is no hot gas, or `Rvir` or `Vvir` is not positive. The laws hold for every galaxy, orphans included: an orphan keeps the `Rvir` and `Vvir` it had and cools its own hot gas until it merges.

**The cooling radius** `rcool` is where the cooling time of an isothermal halo at the virial temperature, `35.9 K * (Vvir / km/s)^2`, equals `t_dyn`. It grows as the square root of the hot gas. The cooling function is that of Sutherland & Dopita (1993), tabulated in `CoolFunctions/` from 10^4 to 10^8.5 K at eight metallicities and interpolated in both by `cooling_tables.c`. `init()` reads the tables, and a lookup changes nothing.

**The Bondi rate** is `RadioModeEfficiency * 2.5 pi G * 0.375 * 0.6 * x * BlackHoleMass`, where `x` is the product of the gas density and the time it takes to cool, but for a factor of order 1. **The Eddington rate** is the accretion that powers 1.3e38 erg/s per solar mass of black hole at a radiative efficiency of 0.1. At the third limit on `A` the heating offsets the cooling in full, and no gas cools.

The top of `sage16rate_cooling.c` gives every symbol with its unit. The gas that cools takes its metals with it. A black hole has no metal tracer, so the metals that fall in leave the galaxy; the core counts them as leaving the total `metals`.

## Processing Contract

- Supported mode: `process_rates`, in the run's one rate phase
- Acts on the galaxy's own reservoirs
- Observers: `CooledGas` and `RadioModeAccretedGas` gather the mass each transfer moves in a snapshot. `sage16rate_record_rates` turns them into the outputs `Cooling` and `Heating`, which stay 0 if it does not run

## Properties

- Reads: `Rvir`, `Vvir`, `HotGas`, `MetalsHotGas`, `BlackHoleMass`
- Changes, through the core: `HotGas`, `ColdGas` and their metals, `BlackHoleMass`, `CooledGas`, `RadioModeAccretedGas`

## Parameters

- `RadioModeEfficiency`, from 0 to 10; 0 turns the radio mode off

## Differences from the Parent

- **Heating offsets cooling as it happens.** The parent keeps a heating radius, which only grows, and suppresses the cooling by its ratio to the cooling radius. Here there is no memory of past heating: the cooling at any moment is reduced by the accretion at that moment.
- **The black hole goes on accreting while it holds the cooling back.** In the parent, accretion and heating stop once the heating radius reaches the cooling radius, and the cooling stays off without them until the cooling radius outgrows the heating radius. Here the black hole goes on accreting what it takes to offset the cooling. On mini-Millennium at z = 0, with the shipped parameters, the sum of `Heating` over all galaxies is larger than the parent's, though not the value of every galaxy.
- **The cooling rate is continuous.** The parent's rate doubles suddenly when `rcool` passes `Rvir`. Here it rises to the free-fall rate between `rcool = Rvir` and `1.1 Rvir`. Outside that short range the two have the same rate.
- **There is no cap.** The fluxes depend on the hot gas in different ways. Without heating the gas cools in proportion to `HotGas` at the free-fall rate (`rcool` of `1.1 Rvir` or more), and as `HotGas^1.5` for `rcool` up to `Rvir`, at a given metallicity. The accretion does not depend on `HotGas` at the Bondi rate, at a given metallicity, nor at the Eddington rate, and follows the cooling at the third limit. In every case the reservoir cannot be overdrawn, because both transfers are finite specific rates on it and the third limit on `A` lowers the accretion as the gas empties, so that neither coefficient exceeds `1 / t_dyn`. The parent limits the gas that cools and the gas accreted in a step to what is there.
- **One accretion recipe.** The parent offers a choice of three; this is the Bondi recipe, the one its run files select.

## References

- Sutherland & Dopita (1993)
- White & Frenk (1991)
- Croton et al. (2006, 2016)
