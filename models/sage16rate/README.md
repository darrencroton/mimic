# sage16rate Model Package

**sage16rate** is a worked example of Mimic's rate mode built from [`sage16`](../sage16/README.md), not a published model. At this stage it is a stepped copy of that package: the modules carry the `sage16rate_` prefix, the module order and default parameter values are unchanged, and no rate law exists yet. The recipes are the parent's, with corrections that make the merger, disruption, quasar and starburst events conserve mass and keep every tracer within its gas; the README of each module that differs states how, and one recipe is kept where the parent offers a choice of radio-mode accretion. The baryon and metal reservoirs are `double` (the parent holds them in `float`), so galaxies differ from the parent's by rounding; the six baryon reservoirs are declared as the conserved total `baryons` and their metals as tracers in `metals`.

Scientific scope, pipeline, parameters and references are those of the parent `sage16`; the full documents of this package come later.

Build and run:

```bash
make MODEL=sage16rate SIMULATION=mini-millennium
./mimic models/sage16rate/input/sage16rate_mini-millennium.yaml
```
