# `sage26rate_metal_yield`

Rate laws of the metal yield. The stars that form in the disc make new metals; some of them leave the disc with the reheated gas.

## Transfers and Laws

`f = FracZleaveDisk * exp(-Mvir_c / 30)` is the share of the new metals that would leave the disc, `Mvir_c` being the halo mass of the FoF central in 1e10 Msun/h. `Z` is the metal fraction of the cold gas, `R` is `RecycleFraction`, and `eta` is the mass loading of [`sage26rate_star_formation`](../sage26rate_star_formation/README.md).

| Transfer | Kind | Coefficient |
|---|---|---|
| `to_cold_gas`: into `MetalsColdGas` | Source, slaved to `stars` | `Yield (1 - f) max(0, 1 - Z) / (1 - R)` |
| `to_central_hot`, `to_central_cgm`: into the central's `MetalsHotGas` or `MetalsCGMgas` | Source, slaved to `stars` | `min(Yield f, eta max(0, 1 - Z)) / (1 - R)` |

Of the last two, the one that the central's `Regime` does not name is 0 (`Regime` 0 is the CGM). The core multiplies each coefficient by the mass moving into stars per unit time, which is `1 - R` times the mass formed; the division by `1 - R` makes `Yield` a yield per unit of stars formed.

New metals are part of the gas that carries them. The cold gas takes them on its metal-free part, the fraction `1 - Z`. What leaves the disc rides on the reheated gas and is never more than its metal-free part. So in the exact solution no metals exceed their gas.

The top of `sage26rate_metal_yield.c` gives every equation and every symbol with its unit.

## Processing Contract

- Supported mode: `process_rates`, in the run's one rate phase, with `sage26rate_star_formation`: the core refuses a slaved source whose master is not there. It reads the FoF central
- The core checks at the end of every segment that no metals exceed their gas, and stops the run if any do

**Where the core can stop a run.** The bound holds in the exact solution, and nearly always in the integrated one. New metals fill the cold gas while it drains, so its metal-free part shrinks a little faster than the gas. The default integrator limits a step by the fastest drain of a reservoir, at 1.8 times its time, and does not count the filling. In a step near that limit, in gas so scarce that the error control does not shorten it, the metals can pass the gas.

- **A drain whose specific rate does not rise within a step**, as in a feedback-free burst, is safe while `Yield (1 - f) / (1 - R + eta)` is below 0.11. Within the ranges of [`parameter_ranges.yaml`](../../parameter_ranges.yaml) that ratio is at most 0.1.
- **A drain that speeds up within a step is not covered**, whatever the parameters. Star formation from molecular gas can do that: the stars that form raise the pressure on the gas that is left, and with it the molecular fraction. It is rare, and known in a halo whose trace of cold gas, 2.5e-5 in 1e10 Msun/h, triples its drain rate within one step at the run files' parameters.

In either case the core stops the run with the cause `tracer_bound` at the end of the segment, and writes no galaxy in which metals exceed their gas. The second case was found on a synthetic merger tree. In real ones it has not been met: 13,654,710 segments ran through on mini-Millennium in each of three settings, the run file's and two at the ends of the parameter ranges, and 102,960,270 on Millennium tree files 0 to 7.

## Properties

- Reads: `Vvir`, `ColdGas`, `MetalsColdGas`; of the central: `Mvir`, `Regime`
- Changes, through the core: `MetalsColdGas`, and the central's `MetalsHotGas` or `MetalsCGMgas`

## Parameters

All are required.

- `Yield` and `FracZleaveDisk`, from 0 to 1
- `RecycleFraction`, from 0 to below 1

## Differences from the Parent

- **New metals need a carrier.** `sage26` adds the whole yield without looking at the gas. Here a metal-rich gas takes less, and what finds no metal-free gas is not made.
- **The yield follows star formation as it happens.** The parent adds it after the disc instability and its burst, tests the cold gas then, and sends the whole yield to the central where little is left.

## Tests

- `_tests/test_unit_sage26rate_metal_yield.c`: every coefficient against values worked out by hand; finite coefficients on degenerate rows; through the core, the metals made against the stars formed, metals that stay within their gas in rich and in drained discs, and a central with next to no diffuse gas; the start-up checks.

## References

- Croton et al. (2006, 2016)
- Krumholz & Dekel (2012)
