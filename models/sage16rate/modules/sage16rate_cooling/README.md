# `sage16rate_cooling`

Rate laws of cooling and the radio mode. A galaxy's hot gas cools onto its cold gas. Its black hole accretes a little of the same hot gas, and the energy released keeps the gas inside a radius hot. That radius never shrinks, so past heating goes on holding the cooling back.

## Transfers and Laws

`t_dyn` is `Rvir / Vvir`. Without heating the hot gas would cool at the rate `C`, in mass per time, or `c` per unit of hot gas. A unit of gas accreted keeps `b` units from cooling:

    c = g(y) / t_dyn,  y = rcool / Rvir
    g = y / 2                for y <= 1
      = 1/2 + 5 (y - 1)      for 1 < y < 1.1
      = 1                    for y >= 1.1
    C = c * HotGas
    b = (1.34e5 km/s / Vvir)^2
    A = min(Bondi, Eddington, C / b)
    s = rcool * b A / C

`A` is the accretion rate of the black hole, in mass per time, and `s` the radius that its present heating supports. `Rheat` is the largest `s` the galaxy has reached, which [`sage16rate_remember_heating`](../sage16rate_remember_heating/README.md) keeps. The cooling below the virial radius is equation 6 of Croton et al. (2016), and the heating is its equations 16 to 20 with the limit `C / b` added.

While the cooling radius lies inside the halo the gas cools at the rate of that equation 6, which reaches half of free fall at `rcool = Rvir`. It holds for `rcool < Rvir`; beyond, the gas falls in on the dynamical time. The rate therefore doubles at the virial radius, and the short rise up to `1.1 Rvir` keeps the law continuous for the integrator.

| Transfer | Kind | Coefficient |
|---|---|---|
| `cooling`: `HotGas` to `ColdGas` | Internal, specific rate | `c * max(0, 1 - max(Rheat, s) / rcool)` |
| `accretion`: `HotGas` to `BlackHoleMass` | Internal, specific rate | `A / HotGas` |

Where `Rheat` is not above `s` the first is `c - b * A / HotGas`, and the code evaluates it so. Both are 0 where `HotGas`, `Rvir`, `Vvir`, `rcool` or `C` is not positive.

**The memory.** The law reads `Rheat` as it stands at the start of the rate segment and does not write it. The black hole goes on accreting, at the rate its present state gives, while past heating holds the cooling back; the paper does not say whether it should.

**The limit `C / b`** is the one the parent's code applies to its heating, which it holds to the cooling, here measured against the full cooling; the paper states none. Without it `s` could pass the cooling radius of the moment. Where it sets `A`, `s` is `rcool`, no gas cools, and the accretion coefficient is `c / b`, formed without dividing by the hot gas.

The laws hold for every galaxy, orphans included: an orphan keeps the `Rvir` and `Vvir` it had and cools its own hot gas until it merges.

**The cooling radius** `rcool` is where the cooling time of an isothermal halo at the virial temperature, `35.9 K * (Vvir / km/s)^2`, equals `t_dyn`. It grows as the square root of the hot gas. The cooling function is that of Sutherland & Dopita (1993), tabulated in `CoolFunctions/` from 10^4 to 10^8.5 K at eight metallicities and interpolated in both by `cooling_tables.c`. `init()` reads the tables, and a lookup changes nothing.

**The Bondi rate** is `RadioModeEfficiency * 2.5 pi G * 0.375 * 0.6 * x * BlackHoleMass`, where `x` is the product of the gas density and the time it takes to cool, but for a factor of order 1. **The Eddington rate** is the accretion that powers 1.3e38 erg/s per solar mass of black hole at a radiative efficiency of 0.1.

The top of `sage16rate_cooling.c` gives every symbol with its unit. The gas that cools takes its metals with it. A black hole has no metal tracer, so the metals that fall in leave the galaxy; the core counts them as leaving the total `metals`.

## Processing Contract

- Supported mode: `process_rates`, in the run's one rate phase
- Acts on the galaxy's own reservoirs
- Requires `sage16rate_remember_heating` alone in the substep phases directly before and directly after the rate phase. `init()` refuses to start without that module, which checks where its two entries stand
- Observers: `CooledGas` and `RadioModeAccretedGas` gather the mass each transfer moves in a snapshot. `sage16rate_record_rates` turns them into the outputs `Cooling` and `Heating`, which stay 0 if it does not run

## Properties

- Reads: `Rvir`, `Vvir`, `HotGas`, `MetalsHotGas`, `BlackHoleMass`, `Rheat`
- Changes, through the core: `HotGas`, `ColdGas` and their metals, `BlackHoleMass`, `CooledGas`, `RadioModeAccretedGas`

## Parameters

- `RadioModeEfficiency`, from 0 to 10; 0 turns the radio mode off

## Differences from the Parent

- **Heating is measured against the full cooling.** By default the parent measures the heating against the cooling that its heating radius has already reduced, so under steady heating the radius moves out from substep to substep, and a new radius acts only from the next substep. Here `s` is measured against the cooling without heating, as published, and acts at once. The parent's option `PublishedRadioHeating` 1 gives this physics, with the same limit `C / b`.
- **The black hole goes on accreting while the radius holds the cooling back.** By default the parent's accretion is limited to what offsets the cooling that is left, so it stops once the heating radius reaches the cooling radius and starts again when the cooling radius has outgrown it. Here it depends on the present state alone, as it does in the parent with `PublishedRadioHeating` 1. On mini-Millennium at z = 0, with the shipped parameters of both packages, the heating power summed over all galaxies (`Heating`, not its logarithm) is 133 times the parent's, and 1.10 times the parent's with that option at 1.
- **The radius of the moment acts throughout a substep.** The parent forms its rates once in a substep, with either setting. Here `s` follows the gas and the black hole as the laws are integrated, and only `Rheat` is brought up to date between the rate segments.
- **The cooling rate is continuous.** The parent's rate doubles suddenly when `rcool` passes `Rvir`. The option `PublishedRadioHeating` does not change that. Here the rate rises to the free-fall rate between `rcool = Rvir` and `1.1 Rvir`. Outside that short range the two have the same rate.
- **There is no cap.** The fluxes depend on the hot gas in different ways. Without heating the gas cools in proportion to `HotGas` at the free-fall rate (`rcool` of `1.1 Rvir` or more), and as `HotGas^1.5` for `rcool` up to `Rvir`, at a given metallicity. The accretion does not depend on `HotGas` at the Bondi rate, at a given metallicity, nor at the Eddington rate, and follows the cooling at the third limit. In every case the reservoir cannot be overdrawn, because both transfers are finite specific rates on it and the third limit on `A` lowers the accretion as the gas empties, so that neither coefficient exceeds `1 / t_dyn`. The parent limits the gas that cools and the gas accreted in a step to what is there.
- **One accretion recipe.** The parent offers a choice of three; this is the Bondi recipe, the one its run files select.

## References

- Sutherland & Dopita (1993)
- White & Frenk (1991)
- Croton et al. (2006, 2016)
