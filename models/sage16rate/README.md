# sage16rate Model Package

**sage16rate** is a worked example of Mimic's rate mode built from [`sage16`](../sage16/README.md), not a published model. The modules carry the `sage16rate_` prefix and the default parameter values are the parent's. The flows of gas, stars and metals are written as rate laws, which the core integrates together with error control. What happens at a moment, a disc instability or a merger, is an event, as in the parent:

| Phase | What runs |
|---|---|
| `pre_timestep` | Reionisation, the infall budget, the disc radius and the merger clock, once per snapshot |
| `flows`, the rate phase | [Infall](modules/sage16rate_infall/README.md), [reincorporation](modules/sage16rate_reincorporation/README.md), [stripping](modules/sage16rate_stripping/README.md), [cooling with the radio mode](modules/sage16rate_cooling/README.md), [star formation with supernovae](modules/sage16rate_star_formation/README.md) and [the metal yield](modules/sage16rate_metal_yield/README.md) |
| `disk_instability` | Disc instability, with the quasar mode and starbursts it triggers |
| `satellite_mergers` | Mergers and disruption, with the quasar mode and starbursts they trigger |
| `post_timestep` | [The output rates](modules/sage16rate_record_rates/README.md) of star formation, supernova outflow, cooling and radio-mode heating, from the masses the laws moved |

Each rate module does one process, and the comment at the top of its source file states its law as an equation. The laws share one function, `limited_rate` (`shared/limited_rate.h`), which bounds what a process may ask of a reservoir that is running empty. The recipes are the parent's, with one kept where the parent offers a choice of radio-mode accretion; the README of each module states where it departs from the parent.

Galaxies differ from the parent's for three reasons:

- **Rate laws.** The six rate modules act together through the interval instead of one after another in each substep, and none is cut off when a reservoir runs empty. The heat of the radio mode offsets cooling as it is released, where the parent keeps a heating radius that only grows.
- **Corrected events.** A merger and a disruption conserve baryons and metals, where the parent loses a disrupted satellite's black hole and an orphan whose target has been consumed. The quasar and starburst events conserve baryons in the parent as they do here; what changes in a burst is that new metals go only where there is gas to carry them. The largest effect of these corrections is that of the black hole: on mini-Millennium at z = 0, with everything else stepped as in the parent, it raises the summed black hole mass by about a third and lowers the summed stellar mass by about 3%.
- **Precision.** The baryon and metal reservoirs are `double`, where the parent holds them in `float`, which changes rounding.

The six baryon reservoirs are declared as the conserved total `baryons` and their metals as tracers in `metals`. The core checks both: the rate phase must close to rounding, no other module changes `baryons`, and the events that change `metals` (the yield of a starburst, and the quasar mode's gas that falls into a black hole, which has no metal tracer) declare it.

Scientific scope, parameters and references are those of the parent `sage16`; the full documents of this package come later.

Build and run:

```bash
make MODEL=sage16rate SIMULATION=mini-millennium
./mimic models/sage16rate/input/sage16rate_mini-millennium.yaml
```
