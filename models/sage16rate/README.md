# sage16rate Model Package

**sage16rate** is a worked example of Mimic's rate mode built from [`sage16`](../sage16/README.md), not a published model. At this stage it is a stepped copy of that package: the modules carry the `sage16rate_` prefix, the physics, numerics and default parameter values are unchanged, and no rate law or reservoir declaration exists yet.

Scientific scope, pipeline, parameters and references are those of the parent `sage16`; the full documents of this package come later.

Build and run:

```bash
make MODEL=sage16rate SIMULATION=mini-millennium
./mimic models/sage16rate/input/sage16rate_mini-millennium.yaml
```
