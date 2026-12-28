# sage16rate Model Package

**sage16rate** is a worked example of Mimic's rate mode built from [`sage16`](../sage16/README.md), not a published model. At this stage it is a stepped copy of that package: the modules carry the `sage16rate_` prefix, the module order and default parameter values are unchanged, and no rate law exists yet. The recipes are the parent's, with one kept where the parent offers a choice of radio-mode accretion, and with corrections to the events that the README of each module concerned states.

Galaxies differ from the parent's for two reasons:

- **Corrected events.** A merger and a disruption conserve baryons and metals, where the parent loses a disrupted satellite's black hole and an orphan whose target has been consumed. The quasar and starburst events conserve baryons in the parent as they do here; what changes in a burst is that new metals go only where there is gas to carry them. The largest effect is that of the black hole: on mini-Millennium at z = 0 this raises the summed black hole mass by about a third and lowers the summed stellar mass by about 3%.
- **Precision.** The baryon and metal reservoirs are `double`, where the parent holds them in `float`, which changes rounding.

The stepped disc yield, `sage16rate_apply_metal_enrichment`, does not follow the carrier rule of the burst, so it can still leave metals in hot gas that has been emptied. The six baryon reservoirs are declared as the conserved total `baryons` and their metals as tracers in `metals`.

Scientific scope, pipeline, parameters and references are those of the parent `sage16`; the full documents of this package come later.

Build and run:

```bash
make MODEL=sage16rate SIMULATION=mini-millennium
./mimic models/sage16rate/input/sage16rate_mini-millennium.yaml
```
