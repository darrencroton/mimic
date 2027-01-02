# Module Template

Quick start template for creating new Mimic physics modules.

**For complete documentation, see:**
- **[docs/DEVELOPER-GUIDE.md](../../../docs/DEVELOPER-GUIDE.md)** - Complete module development guide
- **[docs/VISION.md](../../../docs/VISION.md)** - Architecture principles

---

## Quick Start

### Directory Module

For modules with metadata, tests, and documentation:

```bash
# Copy the entire template directory
cp -r src/module_system/template models/<model>/modules/my_module
cd models/<model>/modules/my_module

# Rename files
mv template_module.c my_module.c
mv template_module_info.yaml module_info.yaml
# Replace this template README with module-specific documentation

# Edit files:
# 1. Update module_info.yaml (change name, uncomment needed fields)
# 2. Edit my_module.c (change function names, implement physics)
# 3. Update README.md with this module's contract
# 4. Build and run
make generate
make
```

### Standalone Module

For a small package-local prototype, copy only the C file:

```bash
cp src/module_system/template/template_module.c models/<model>/modules/my_module.c
```

Then rename the lifecycle functions from `template_module_*` to `my_module_*`. Standalone modules are discovered only from `models/<model>/modules/*.c`; the old `src/modules/` root is not searched. They get exactly the three FoF modes (never `process_snapshot` or `process_rates`) and have no metadata-driven dependency, test, docs, or event validation, so convert them to directory modules once the module becomes maintained model code.

---

## What You Need to Implement

**Three functions for the FoF modes** (naming convention strictly enforced):

```c
int my_module_init(void);           // Load parameters, initialize
int my_module_process(...);         // Implement physics
int my_module_cleanup(void);        // Free memory
```

**That's it.** Registration is automatic.

This template is the FoF family: `process` serves `process_full_halo`, `process_per_event` and `process_by_galaxy`, and a standalone `.c` module always advertises exactly those three modes. A module that needs a whole snapshot population instead (the `process_snapshot` mode, run from `modules.post_snapshot` under the horizontal driver) must be a directory module that declares `process_snapshot` in `supported_processing_modes` and implements `my_module_process_snapshot(const struct SnapshotContext *ctx, const struct Halo *halos, int64_t count)` in place of, or alongside, `my_module_process`. `init` and `cleanup` are required either way. See the [snapshot callback contract](../../../docs/DEVELOPER-GUIDE.md#snapshot-callback-contract).

A module whose physics is a set of conservative transfers between reservoirs may instead advertise `process_rates` (the rate family), again as a directory module: it declares its transfers under `rates:` in `module_info.yaml` (see the commented block in `template_module_info.yaml`) and implements `my_module_rates(const struct RateContext *ctx, const struct Halo *halo, double *coefficients)`, which returns one non-negative coefficient per declared transfer from the galaxy's trial state and changes nothing. It is configured as `process_rates` in the one rate phase under `modules.phases`, and the core integrates all the phase's modules together, so their order does not matter. The reservoirs it names must be declared with a `reservoir:` mapping in the package's property YAML. A discrete module configured beside a rate phase must list every conserved total it changes in `changes_totals`, and must not leave a reservoir or tracer negative or not finite (`x -= f * x` arithmetic can leave a negative rounding residue): the next rate segment refuses such a value and ends the run. See the [rate callback contract](../../../docs/DEVELOPER-GUIDE.md#rate-callback-contract); the fixtures `test_rate_supply`, `test_rate_formation`, `test_rate_feedback` and `test_rate_stripping` beside this template are working examples on a model-neutral problem (`test_rate_faults` injects faults on purpose), and [`sage16rate`](../../../models/sage16rate/ADAPTING.md) and [`sage26rate`](../../../models/sage26rate/README.md) are model packages written in this form.

A `process_snapshot` module may also declare `snapshot_distribution` in `module_info.yaml` (the key is rejected for a module without `process_snapshot`). The default, `serial_only`, means the callback assumes the snapshot's complete population is resident, so startup refuses the module under `modules.post_snapshot` when the run uses more than one MPI task. Declare `snapshot_distribution: collective` only when the callback obtains every whole-population quantity (global ranks, totals, extents, failure agreement) through the snapshot collectives in `src/core/snapshot_collectives.h`, and every task reaches every collective in the same order whatever its local population.

---

## Key Points

### Include Paths

**Directory module source** (`models/<model>/modules/my_module/my_module.c`) or standalone source (`models/<model>/modules/my_module.c`):
```c
#include "module_system/parameter_helpers.h"
#include "shared/my_utility.h"
```

### Loading Parameters

```c
// Load and validate in one call
LOAD_AND_VALIDATE_RANGE_EXCLUSIVE("MyParam", my_param, 0.0, 1.0, "description");
LOAD_PARAM_INT("MyOption", my_option);
```

See `src/module_system/parameter_helpers.h` for all macros.

### Accessing Properties

```c
// Read input
float cold_gas = gal->ColdGas;

// Write output
gal->StellarMass += delta_mass;
```

Properties defined in `models/<model>/model_properties.yaml`.

### Time Integration

```c
// Use ctx->substep_dt for time integration
double dt = ctx->substep_dt;
float delta = rate * dt;
```

---

## Next Steps

1. **Copy template directory or standalone C file**
2. **Rename files and functions**
3. **Implement your physics**
4. **Add to input YAML**:
   ```yaml
   modules:
     phases:
       galaxy_physics:
         - my_module: process_by_galaxy
   ```
5. **Build and test**:
   ```bash
   make generate
   make
   ./mimic models/<model>/input/your_config.yaml
   ```

For detailed examples and the full module workflow, see the docs linked at the top.
