# Mimic Developer Guide

**Practical guide to extending Mimic with physics modules, properties, tests, and generated metadata.**

This guide is for contributors and researchers modifying Mimic internals: writing a new physics module, adding properties, wiring up a new simulation, or working on the framework itself. It assumes you have already run Mimic successfully — if not, start with the [User Guide](USER-GUIDE.md). For the architectural principles and design rationale behind the structures described here, see [VISION.md](VISION.md). The shipped model packages are worked examples of everything in this guide: [models/sage16/](../models/sage16/README.md) is a mature production package, [models/sage26/](../models/sage26/README.md) is an implementation of SAGE26 v1.1.2 with unit, integration and full-physics baseline tests, [models/sham/](../models/sham/README.md) is a compact example with a whole-snapshot module, [models/sage16rate/](../models/sage16rate/README.md) is a worked example of the rate mode built from `sage16`, and [models/sage26rate/](../models/sage26rate/README.md) has part of `sage26` as rate laws; the run files of neither of the last two are calibrated, though each has one calibrated set, for Millennium tree files 0 to 7 at 10 substeps.

---

## Table of Contents

1. [Quick Start](#quick-start)
2. [Architecture Overview](#architecture-overview)
3. [Creating Physics Modules](#creating-physics-modules)
4. [Extending the Calibration Instrument](#extending-the-calibration-instrument)
5. [Processing Modes and Phases](#processing-modes-and-phases)
6. [Events](#events)
7. [Parameters](#parameters)
8. [Property System](#property-system)
9. [Adding a New Simulation](#adding-a-new-simulation)
10. [Adding a Vertical Reader](#adding-a-vertical-reader)
11. [The Horizontal Driver](#the-horizontal-driver)
12. [The Bench](#the-bench)
13. [Testing](#testing)
14. [Development Workflow](#development-workflow)
15. [Debugging](#debugging)
16. [Reference](#reference)
17. [Documentation Directory](#documentation-directory)

Common tasks:

- Adding a module: [Creating Physics Modules](#creating-physics-modules)
- Adding a model package: [Adding a New Model Package](#adding-a-new-model-package)
- Adding a statistic kind, a target kind, an error model or a calibration package to the bench: [Extending the Calibration Instrument](#extending-the-calibration-instrument)
- Creating galaxy records from a module: [Record Creation Contract](#record-creation-contract)
- Writing a module that declares conservative transfers between reservoirs: [Rate Callback Contract](#rate-callback-contract)
- Choosing a processing mode: [Processing Modes and Phases](#processing-modes-and-phases)
- Adding a property: [Property System](#property-system)
- Working with units (different from Millennium): [Units and the Reference Basis](#units-and-the-reference-basis)
- Loading parameters: [Parameters](#parameters)
- Adding a simulation: [Adding a New Simulation](#adding-a-new-simulation)
- Adding a tree input format: [Adding a Vertical Reader](#adding-a-vertical-reader)
- Working on horizontal input: [Horizontal readers](#horizontal-readers)
- Working on the horizontal driver or the cross-format identity gate: [The Horizontal Driver](#the-horizontal-driver)
- Distributing horizontal runs over MPI tasks or sweeping them in chunks: [Distributed operation](#distributed-operation) and [Chunked sweeps](#chunked-sweeps)
- Bringing a simulation to the horizontal driver: [Converting Trees to Horizontal Input](#converting-trees-to-horizontal-input)
- Wiring event-triggered modules: [Events](#events)
- Working on the bench, or calibrating a model against observations: [The Bench](#the-bench)
- Running tests: [Testing](#testing)
- Day-to-day development (including regenerating code): [Development Workflow](#development-workflow)

---

## Quick Start

This minimal example creates a directory module. Directory modules are the recommended production pattern because they declare supported processing modes, dependencies, tests, event contracts, and documentation in `module_info.yaml`. For simple prototypes, model packages also support standalone source modules; see [Standalone Modules](#standalone-modules).

```bash
mkdir -p models/<model>/modules/my_module/_tests
```

Create `models/<model>/modules/my_module/my_module.c`:

```c
#include "module_system/parameter_helpers.h"

static double my_efficiency;

int my_module_init(void)
{
    LOAD_AND_VALIDATE_RANGE_INCLUSIVE("MyEfficiency", my_efficiency,
                                      0.0, 1.0,
                                      "fractional efficiency");
    return 0;
}

int my_module_process(struct ModuleContext *ctx, struct Halo *halos, int ngal)
{
    if (ngal != 1) {
        ERROR_LOG("my_module expects process_by_galaxy mode (ngal=1), got %d", ngal);
        return -1;
    }

    struct GalaxyData *gal = halos[0].galaxy;
    if (gal == NULL) {
        return 0;
    }

    double dt = ctx->substep_dt;
    gal->ColdGas += (float)(my_efficiency * dt);
    return 0;
}

int my_module_cleanup(void)
{
    return 0;
}
```

`ctx->substep_dt` is the shared FoF substep duration. If a model package needs per-object timing semantics, follow its model-local helper pattern, such as SAGE's `mimic_object_substep_dt()` wrapper.

Create `models/<model>/modules/my_module/module_info.yaml`:

```yaml
module:
  name: my_module
  description: "Minimal example module"
  supported_processing_modes: [process_by_galaxy]

  dependencies:
    properties:
      - ColdGas
    parameters:
      - MyEfficiency

  tests:
    unit: []
    integration: []
    scientific: []

  docs:
    physics: README.md
```

Add the module to an input YAML file:

```yaml
modules:
  phases:
    galaxy_physics:
      - my_module: process_by_galaxy
  parameters:
    MyEfficiency: 0.5
```

Then regenerate, build, and run:

```bash
make validate-modules
make generate
make
./mimic models/sage16/input/sage16_mini-millennium.yaml
```

---

## Architecture Overview

Mimic separates core infrastructure from physics modules. Most scientific customisation should happen under `models/<model>/` and `simulations/<simulation>/`: new physics modules, galaxy properties, model-local helpers, run files, plot definitions, catalog halo properties, and simulation metadata all belong there. Core code under `src/` is shared infrastructure; changing it is appropriate for framework work such as new vertical readers, output writers, dispatch behavior, generated-code support, or memory/I/O changes, but it can affect every model package at once.

```text
Mimic application
  configuration and validation
  module registry and generated metadata
  physics-agnostic core
    tree loading
    FoF workspace construction
    shared inheritance
    phase dispatch
    output buffering
    output writing
  runtime physics modules
```

Key directories:

| Path | Purpose |
| --- | --- |
| `src/core/` | Main execution, configuration parsing, unit setup, tree processing, module dispatch |
| `src/io/` | Vertical and horizontal readers and binary/HDF5 output writers |
| `models/<model>/modules/` | Runtime physics modules and module-owned tests for one model set |
| `src/module_system/` | Framework helpers, templates, generated module code, constants |
| `models/<model>/shared/` | Model-local helper APIs used by modules in that model set |
| `models/<model>/modules/_tests/` | Cross-module tests that do not belong to one module |
| `simulations/<simulation>/` | Simulation metadata, snapshot lists, catalog halo properties, tree data, and simulation-owned tests |
| `src/include/generated/` | Generated property structs and output helpers |
| `tests/` | Core unit, integration, scientific, framework, and generated test support |
| `plot/mimic-plot/` | Plotting, schema readers, and model-local plot discovery |

### FoF Workspaces

Mimic processes each snapshot interval by building FoF workspaces. A FoF workspace is an array of `struct Halo` entries for one FoF system: the Type 0 central and any Type 1/Type 2 satellites. The same workspace is passed to all modules in a phase.

Both drivers hold their workspace in one `struct FoFWorkspace` descriptor (`src/core/fof_workspace.h`): the rows (`halos`, `count`, `capacity`), the galaxy pool those rows' galaxies come from (borrowed, never owned), the created-record identity space the driver published, and the record-creation bookkeeping (`base_count`, the row count when the module pipeline started, and the owned `created_host` map giving each created row's host). The vertical driver owns one descriptor whose rows are sized per unit by `load_unit()` and released by `free_unit_halos()`, whose pool is `VerticalGalaxyPool` and whose identity `process_partition()` copies after each load; the horizontal driver owns one for the run, and before each FoF group sets its pool to the current generation's and copies its identity from the run's published space, of which `unit` is per snapshot, and so is `row_offset` under a partitioned (distributed or chunked) run (`rows_per_unit`, `fits` and `units` are run-wide). Both grow the rows through the one `fof_workspace_reserve()` (factor `HALO_ARRAY_GROWTH_FACTOR`, at least `MIN_HALO_ARRAY_GROWTH` rows, capped at `MAX_HALO_ARRAY_SIZE`, `myrealloc_cat` in `MEM_HALOS`, new rows zeroed) and hand the descriptor itself to `process_halo_evolution()`, `execute_module_pipeline()`, `execute_phase()` and `marshal_workspace_to_output_buffer()`. `execute_phase()` hands every full-halo and by-galaxy callback the current `ws->halos` and `ws->count`: the by-galaxy pass reads them at each callback, and the full-halo pass reads them before its first callback and again after every commit of created records, the only point at which the workspace changes during a phase; and the module `process()` ABI receives a plain `(halos, ngal)` pair. Rows grow during the pipeline only when records a full-halo callback created are committed as it returns; that commit refreshes `ctx->central_galaxy` and the phase's event-dispatch view, the two caches of the rows' address and count the phase holds. See [Record Creation Contract](#record-creation-contract).

Galaxy types:

| Type | Meaning |
| --- | --- |
| 0 | FoF central galaxy with a resolved halo |
| 1 | Satellite galaxy with a resolved subhalo |
| 2 | Orphan satellite whose subhalo is no longer resolved |
| 3 | Internal consumed/invalid entry; skipped by by-galaxy dispatch and not output as a normal galaxy |

Core data structures:

| Structure | Role |
| --- | --- |
| `InputTreeHalos` / `struct RawHalo` | Immutable input merger tree data (`struct RawHalo` is generated from the simulation's `halo_properties.yaml`) |
| `struct FoFWorkspace` / `struct Halo` | Temporary processing workspace modified by modules, carried by its descriptor |
| `ProcessedHalos` / `struct Halo` | Vertical-driver output buffer and processed progenitor state |
| `OutputBufferSegment` | Driver-supplied range/snapshot metadata for shared output marshalling |
| `struct GalaxyData` | Generated galaxy/model property storage attached to `struct Halo` |
| `struct HaloOutput` | Generated output record written to binary/HDF5 |

Galaxy inheritance copies previous processed galaxy state into the current workspace, resets snapshot-scoped properties marked `init_repeat: true`, and updates halo properties from driver-supplied descendant data. After physics execution, the shared output-buffer marshaller copies surviving workspace entries into the driver-owned output buffer and frees Type 3 entries.

A new galaxy is created only on a halo that no progenitor galaxy reaches. With `model.seed_all_subhalos` off (the default) that halo must also be its FoF group's central, so a branch that first appears as a satellite stays empty until a descendant is a central or inherits a galaxy from another occupied progenitor; with it on, any such halo gets one, central or satellite. The rule is one predicate, `descendant_gets_new_galaxy()` (`src/core/inheritance.c`), which returns true when no progenitor galaxy survives and the descendant is a FoF central or `model.seed_all_subhalos` is on. Both drivers use it when reserving workspace before gathering progenitors, and `inherit_descendant_halos()` applies it to the surviving count (Type 3 rows are discarded) and creates the galaxy when required. The galaxy is Type 0 on a FoF central and Type 1 on any other halo, and takes its `UniqueGalaxyID` from the halo it is created on. Its three infall properties hold their unset value, `-1`, until it goes from central to satellite or orphan, so a module that reads them must allow for `-1` on a Type 1 or Type 2 galaxy when the setting is on. HDF5 output records the setting as `RunProperties/SeedAllSubhalos` = 1, in the master and every per-file output, only when it is on.

The main progenitor of a halo, the one whose Type 0 and 1 galaxies take the descendant's properties while the other progenitors' become orphans, is chosen by `find_most_massive_progenitor()` (`src/core/build_model.c`; its horizontal twin applies the same rule across retained generations). An occupied progenitor is one with at least one galaxy in the output buffer. If the halo's `FirstProgenitor` is occupied, it is the main progenitor, whatever the other progenitors' sizes. Otherwise the first occupied progenitor with the largest positive `Len` wins. If none qualifies, the answer remains `FirstProgenitor`, or `-1` when there are no progenitors.

### Per-Tree Memory Lifecycle

Four arrays are allocated per unit and freed together by `free_unit_halos()` after output is written:

| Array | Category | Lifetime note |
| --- | --- | --- |
| `InputTreeHalos` | `MEM_TREES` | Fixed size: `InputTreeNHalos[treenr]` entries; immutable after load |
| `HaloAux` | `MEM_HALOS` | Fixed size: parallel to `InputTreeHalos`; tracks per-halo processing flags |
| FoF workspace rows (`struct FoFWorkspace.halos`) | `MEM_HALOS` | Not a global: the vertical driver's descriptor, reached through `vertical_fof_workspace()`. Seeded at the larger of `INITIAL_FOF_HALOS` and half the input-tree halo count, clamped to `MAX_HALO_ARRAY_SIZE` (a rule of its own, not derived from the output seed); grows through `fof_workspace_reserve()` as deep or wide FoF groups are encountered or records are created; released by `fof_workspace_destroy()`, which also frees the descriptor's `created_host` map (allocated only once a record is created) |
| `ProcessedHalos` | `MEM_HALOS` | Grows dynamically via `myrealloc_cat`; see below |

`GalaxyData` is not in this table because it is pool-managed: `galaxy_pool_alloc()` hands out slots from a chunk pool, and the whole pool is reset in one call rather than per-halo. The pool API takes an explicit `struct GalaxyPool *` handle (`src/core/galaxy_pool.h`) rather than reaching into file-static state, so each driver owns its own instance(s) with the same chunked-allocation, stable-pointer, and bulk-reset discipline: the vertical driver holds one pool, reset per tree; the horizontal driver holds one per retained snapshot generation, recycling released pools through a spare stack (see [The Horizontal Driver](#the-horizontal-driver)).

**Why `ProcessedHalos` must grow**

`ProcessedHalos` accumulates every marshalled output halo across all snapshot intervals for the entire tree. Each time a FoF group is processed, `marshal_workspace_to_output_buffer` appends the surviving workspace entries. The initial allocation is `InputTreeNHalos` plus `OUTPUT_SEED_HEADROOM` (5%) of it, the headroom at least `MIN_HALO_ARRAY_GROWTH` records, by `output_buffer_seed_capacity()` (`src/core/output_buffer.h`), the seed rule the horizontal driver shares; it is not zero-filled, because every reader is bounded by `NumProcessedHalos` or a progenitor's marshalled range. This is only an estimate. Orphan halos (Type 2) persist across snapshots and produce one new output record per snapshot they survive; in deep simulations with many snapshots (e.g., full Millennium at 64 snapshots), a single catalog subhalo that disappears early can generate dozens of output records. The actual count therefore scales with simulation depth and cannot be bounded by a fixed multiple of the tree input size.

`marshal_workspace_to_output_buffer` grows the buffer using the same factor / minimum / cap policy as `fof_workspace_reserve()` (`HALO_ARRAY_GROWTH_FACTOR`, `MIN_HALO_ARRAY_GROWTH`, `MAX_HALO_ARRAY_SIZE`). After each marshal call, `build_halo_tree` syncs the global `ProcessedHalos` pointer and `MaxProcessedHalos` back from the `OutputBuffer` struct. `myfree(ProcessedHalos)` in `free_unit_halos()` correctly frees the final (possibly grown) allocation because the custom allocator tracks the pointer through every `myrealloc_cat` call.

**OutputBuffer contract**

`marshal_workspace_to_output_buffer` takes a `struct OutputBuffer *`. The `halos` field must be a tracked heap allocation (`mymalloc_cat` or `myrealloc_cat`); passing a stack array will produce a fatal error on overflow because the allocator cannot find a stack address in its tracking table. After the call, callers must read back `buffer->halos` and `buffer->capacity` if they mirror those values in globals.

**Observing what these structures actually cost**

Because neither the output buffer's realised capacity nor the galaxy pool's occupancy can be derived from the input size — the paragraphs above explain why — both are measured rather than predicted. `src/util/run_profile.h` accumulates the run-level maximum of each measured term — plus peak RSS, which the operating system reports as a single high-water reading — and `print_run_memory_profile()` reports them once at run end, from rank 0, at every verbosity including `--quiet`:

| Term | Source | Notes |
| --- | --- | --- |
| `C` | output buffer capacity, noted wherever a buffer is seeded or grown | At least `P`; both drivers seed it at the input halo count (a tree under the vertical driver, a snapshot slab under the horizontal one) plus `OUTPUT_SEED_HEADROOM` (5%, at least `MIN_HALO_ARRAY_GROWTH` records) before any growth, so it tracks the input size |
| `P` | output buffer count, noted after each marshal | The population the record ceilings (`MAX_HALO_ARRAY_SIZE`) apply to, scoped to the live buffer: one snapshot under the horizontal driver, one tree under the vertical driver. Includes records modules created |
| `G` | `galaxy_pool_stats()`, harvested before each pool is destroyed | Peak concurrent galaxies, including created records' galaxies. Survives `galaxy_pool_reset()`, which zeroes the live count but not the high-water. Can exceed `P` because Type 3 galaxies are allocated and never emitted |
| Peak RSS | `getrusage(RUSAGE_SELF).ru_maxrss` | Bytes on macOS, kilobytes on Linux. The authoritative figure: the tracked allocator cannot see a `myrealloc_cat` whose block has to move, since it subtracts the old allocation before calling libc `realloc`, so old and new coexist invisibly to it. On macOS the default allocator also keeps freed large blocks mapped (`MallocLargeCache=0` disables that), so peak RSS can exceed the working set several-fold on a run that turns over generation buffers quickly |

Adding a term means adding a note call at the site that owns the quantity, not deriving it in the reporter. Sizes are reported in GB = 1e9 B, unlike the allocator's own MB = 1024² reports.

### Module Lifecycle

Every runtime module implements `init` and `cleanup`, plus one typed process callback for each callback family its `supported_processing_modes` advertise. All are named after the module:

```c
int module_name_init(void);
int module_name_cleanup(void);

/* FoF family: process_full_halo, process_per_event, process_by_galaxy */
int module_name_process(struct ModuleContext *ctx, struct Halo *halos, int ngal);

/* Snapshot family: process_snapshot */
int module_name_process_snapshot(const struct SnapshotContext *ctx, const struct Halo *halos,
                                 int64_t count);

/* Rate family: process_rates */
int module_name_rates(const struct RateContext *ctx, const struct Halo *halo,
                      double *coefficients);
```

A module that advertises only FoF modes implements `process` and no other callback; a snapshot-only module implements `process_snapshot` and no `process`; a rate-only module implements `rates` and no `process`; a module that advertises modes of several families implements one callback per family. The three families are the FoF family (`process_full_halo`, `process_per_event`, `process_by_galaxy`), the snapshot family and the rate family. Generated registration binds each advertised callback and sets each unadvertised family's callback to `NULL`, and `module_registry_add()` aborts startup if an advertised family's callback is missing, the mode list is empty, or a mode is unknown. No module needs a stub for a family it does not support.

Lifecycle behavior:

- `init()` runs once at startup for each configured module, however many phases it appears in. Load and validate module parameters here.
- `process()` runs during configured FoF phases. Return non-zero after logging an `ERROR_LOG()` message if the module cannot continue. A `process_full_halo` callback is the only place a module may create galaxy records (`module_create_record()`); see the [Record Creation Contract](#record-creation-contract). `init()`, `cleanup()` and every other callback that tries it is refused.
- `process_snapshot()` runs once per snapshot from the `modules.post_snapshot` phase (horizontal driver only) and follows the [snapshot callback contract](#snapshot-callback-contract); it can never create records, because the snapshot scope is topology-immutable.
- `rates()` runs only in the rate phase, once per active row at every law evaluation of the integrator, at a trial state, and follows the [rate callback contract](#rate-callback-contract); it returns coefficients, never updates state, and can neither emit events nor create records.
- `cleanup()` runs once during shutdown for each configured module. Free module-owned memory here.

Return conventions:

- `init()` non-zero: startup aborts.
- `process()` non-zero: Mimic exits with failure.
- `process_snapshot()` non-zero: Mimic exits with failure, naming the module, the `post_snapshot` phase, the snapshot and the return code.
- `rates()` non-zero: the rate segment fails (cause `bad_coefficient`), naming the module and the return code (no transfer is named: only the law knows what failed), and Mimic exits with failure.
- `cleanup()` non-zero: error is logged and cleanup continues for other modules.

### Snapshot Callback Contract

`process_snapshot` receives one whole snapshot population rather than one FoF workspace. Its `struct SnapshotContext` (in `src/core/module_interface.h`) carries only snapshot-level state:

| Field | Meaning |
| --- | --- |
| `snapshot_number` | Snapshot index |
| `redshift` | Snapshot redshift |
| `time` | Lookback time from z=0 at the snapshot, in internal units (the same units as `ModuleContext.time`) |
| `params` | Read-only pointer to `MimicConfig` |

There is deliberately no FoF central, active event, substep or common galaxy timestep: a snapshot population spans every FoF group and has none of these.

The population is borrowed:

- `halos` is the caller's current-generation storage, valid only for the duration of the call. Neither it nor any pointer reached through it may be retained after the callback returns.
- `count` may be zero, and `halos` may then be `NULL` or non-`NULL`. For a positive count, `halos` is non-`NULL` and every `halos[i].galaxy` is non-`NULL`.
- Index with `int64_t` over `[0, count)`; never narrow the count to `int`.
- The only permitted writes are galaxy properties through `halos[i].galaxy`. A callback must not reorder or resize the population, change any halo field or pointer, or interpret `CentralHalo` as an offset into this array: `CentralHalo` is a FoF-workspace-local index.

The `const` on the view is shallow. It makes a write to a halo field or to `halos[i].galaxy` itself a compile error, while `halos[i].galaxy` remains a mutable `struct GalaxyData *`. The project warning set does not include `-Wcast-qual`, so three violations compile silently and are forbidden by contract rather than by the compiler: casting away `const` to write a halo, retaining `halos` (or a pointer derived from it) in static or heap storage, and indexing `halos` by `CentralHalo`. Every review of a snapshot callback checks for these three patterns explicitly. `tests/integration/test_snapshot_module_schema.py` pins all of these compile-time behaviors.

Snapshot callbacks have no event contract: `events.emits` and `events.consumes` stay tied to the FoF modes `process_full_halo` and `process_per_event`, so a snapshot-only module cannot declare events, while a dual-mode module keeps valid FoF event declarations. At run time `execute_post_snapshot()` (`src/core/module_registry.c`) keeps a snapshot-dispatch-active flag that `module_emit_event()` checks before its no-active-phase shortcut, so an emission attempted from a snapshot callback returns `-1` rather than being accepted as if it came from a direct unit test; outside snapshot dispatch the no-active-phase shortcut applies.

**When it runs.** The horizontal driver calls `execute_post_snapshot()` once per input snapshot, from `horizontal_run_post_snapshot()` in `run_horizontal_driver()`, after the FoF coverage check and before the generation is published for later progenitor lookup, before any earlier generation is released and before the snapshot is written. The context is rebuilt for each snapshot from its index, `MimicConfig.ZZ`, `Age` and `&MimicConfig`. The population is the generation's own output buffer, `cur->processed.halos[0:count]`: every surviving Type 0, 1 and 2 galaxy of the snapshot, across all its FoF groups, in marshalling order. The marshaller has already dropped Type 3 entries, and neither the raw slab nor any other retained generation is passed. Because the buffer's halos carry the same galaxy pointers inheritance later deep-copies from, a callback's writes reach the next `post_snapshot` entry, every descendant (adjacent or across a gap) and the snapshot's own output without any copy. Each entry is called in YAML order, including for an empty snapshot (count zero, whatever the buffer pointer holds) and for snapshots not selected for output; the dispatcher has no count shortcut. A non-zero return is fatal, and the driver's existing exit-time failure cleanup releases every retained generation and removes the master and any in-flight partition.

Memory a snapshot module allocates for its callback is outside the retention-pool accounting and `input.retention_memory_ceiling_mb`; it is the module's own, tracked through the usual allocator categories, and released by the module like any module-private allocation (before the callback returns, or in `cleanup()`). Nothing here bounds total process memory.

**Under MPI.** A distributed horizontal run (more than one task; see [Distributed operation](#distributed-operation)) gives each task only its own forests' rows of every snapshot, so `halos` and `count` describe that task's part of the population, not the whole box. Every task still calls every `post_snapshot` entry for every snapshot, including with `count == 0`. A module that needs a whole-population quantity obtains it through the **snapshot collectives** (`src/core/snapshot_collectives.h`, whose Doxygen is the normative statement), whose results are functions of the complete population (exactly so for ranks, integer sums, extents and agreement; a floating-point sum may differ in its last bits with the reduction order):

| Function | Returns | Purpose |
| --- | --- | --- |
| `module_snapshot_rank(ctx, keys, count, ranks)` | status | Exact global rank of each `struct SnapshotRankKey { double value; int64_t id; }`: descending `value`, ties by ascending `id`, so rank 0 is the largest value |
| `module_snapshot_sum_i64(ctx, values, n)` | status | Sum `n` `int64_t` values over all tasks, in place |
| `module_snapshot_sum_f64(ctx, values, n)` | status | Sum `n` doubles over all tasks, in place; identical on every task of one run, but may differ from a serial sum in the last bits (reduction order) |
| `module_snapshot_min_max_f64(ctx, minima, maxima, n)` | status | Element-wise minimum and maximum over all tasks, in place |
| `module_snapshot_any(ctx, flag)` | 1, 0 or -1 | Logical or of every task's flag, for agreeing on a failure before anyone writes |
| `module_snapshot_is_root_task()` | 1 or 0 | 1 on task 0 and in every serial run; use it to log a whole-population line once. Cannot fail, makes no collective call |

*Return kinds.* The first four are **status** functions (0 on success, -1 on error, the same on every task); `module_snapshot_any` is a **predicate** that returns -1 only when refused; `module_snapshot_is_root_task` has no error path. *Callback-kind gate.* Every function except `module_snapshot_is_root_task` is refused (`ERROR_LOG`, -1) while an `init`, full-halo, per-event, by-galaxy or `cleanup` callback is running, because those are not synchronised across tasks; they are allowed during snapshot dispatch and when no callback is running, so a unit test may call a `process_snapshot` entry point directly. *Ordering rule.* Every task reaches every collective, in the same order, with the same `n`: branch only on snapshot-level facts (`ctx`) or on a previous collective's result, never on a local count, and let a failure set a flag that `module_snapshot_any` agrees before any task writes, rather than returning early. NaN-free input is the caller's precondition for the two floating-point reductions (`module_snapshot_rank` rejects NaN itself); ids passed to `module_snapshot_rank` must be unique within the caller's keys (checked) and across tasks (`UniqueGalaxyID` gives this, because forests are disjoint). In a serial run or a non-MPI build every function is the identity (the rank is the position in the local sort), so a module that uses the collectives keeps its serial output.

*Declaring it.* A module whose `process_snapshot` reaches every whole-population quantity through these functions declares `snapshot_distribution: collective` in `module_info.yaml`; the default, `serial_only`, means it assumes the complete population is resident. The key is accepted only for a module that advertises `process_snapshot`, and startup refuses (`ERROR_LOG`, naming the module and `NTask`) any `serial_only` module configured under `modules.post_snapshot` when `NTask > 1`. `sham_match_stellar_mass`, `sham_match_black_hole_mass` and `hod_populate` declare `collective`; the framework fixtures stay `serial_only`.

### Rate Callback Contract

A `process_rates` module does not update galaxies. It declares conservative transfers between reservoirs, and its callback returns the rate coefficients of those transfers at a trial state; the core integrates the transfers of every rate module in the phase together, as one system, with error control. Because no module applies an update, the result does not depend on the order of the rate modules in the run file, on the driver, or on the MPI task or chunk count. The Doxygen of `src/core/module_interface.h` (`struct RateContext`, `struct Module.rates`), `src/core/rate_assembly.h` (the phase, segments and failure file) and `src/core/rate_integrator.h` (the numerics) is the normative statement; this section explains it and must agree with it. Two model packages use the mode, neither with calibrated run files: [`sage16rate`](../models/sage16rate/README.md), a worked example built from `sage16`, whose [`ADAPTING.md`](../models/sage16rate/ADAPTING.md) takes one process from a stepped module to a rate law and shows how to check it, and [`sage26rate`](../models/sage26rate/README.md), which has six of `sage26`'s processes as rate laws and the rest as stepped modules. Besides their rate modules, the only ones in the tree are the test-build fixtures `test_rate_supply`, `test_rate_formation`, `test_rate_feedback`, `test_rate_stripping` and `test_rate_faults` under `src/module_system/`; `test_rate_jump` beside them is not a rate module but a discrete `process_full_halo` fixture that declares `changes_totals`. The mode itself is proven on the fixtures; what has been shown for `sage16rate` and `sage26rate` is only what their tests assert and the record of one calibration of each (all are set out under *Limits* below). Test builds merge the fixture-owned properties of `src/module_system/test_fixture/test_properties.yaml` into every package, and among them seven `double` `RateFixture*` output columns (three reservoirs, three tracers and one observer, zero unless a rate phase runs or `test_fixture`'s `TestFixtureCreatedContent` is set), and the per-snapshot array column `TestFixtureHistory` (`float_per_snapshot`, one element per snapshot of the compiled snapshot list, zero unless `test_fixture`'s `TestFixtureWriteHistory` is 1), so a test build's output has those columns whatever the model, and every test build compiles the start-up refusal of a snapshot list longer than its per-snapshot properties; a production build has none of them.

**Declaring.** Three kinds of galaxy property take part, declared with the `reservoir:` mapping in property metadata (see the [Property Metadata Schema](#property-metadata-schema)): a `reservoir` holds a conserved quantity and belongs to a conserved total; a `tracer` rides on a parent reservoir (metal mass in gas, say) and belongs to a total of its own; an `observer` accumulates the amount a named transfer moves and belongs to no total. A module declares its transfers in `module_info.yaml` under `rates:` (see the [Module Metadata Schema](#module-metadata-schema)), naming both ends of each: a reservoir, or the word `external`. Each reservoir end is on the evaluated row's own record, or on the FoF central's: `from_record` and `to_record` say which, `self` (the default) or `central`. An external donor is a source and an external recipient a sink; the integrator keeps per-total source and sink accumulators as solver state, so no property stands for the outside. A transfer that names an undeclared reservoir, or ends of a kind its declaration does not allow, fails at generation, in `make validate-modules` and again at startup against the generated reservoir table, before any `init()`. An internal transfer from the central to the evaluated row (`from_record: central` with `to_record: self`) is refused at the same three points: beside a transfer from a satellite to the central it would make a cycle among rows, which the implicit scheme cannot solve. Two declarations that would do nothing useful are refused the same way: an internal transfer whose `from` and `to` are the same reservoir of the same record, which moves nothing, its coefficient still evaluated and checked (the same pair with `to_record: central` alone is a real move to the central's record and stays legal), and a repeated `(property, transfer)` observer pair in one module, which would add the transfer's amount twice. The startup check against the generated tables refuses a repeated observer pair too, so stale metadata cannot run.

**The callback.**

```c
int module_name_rates(const struct RateContext *ctx, const struct Halo *halo, double *coefficients);
```

It is called once per active row (a row with a galaxy and `Type != 3`) per law evaluation. `halo` is a core-owned scratch copy of the row whose `galaxy` points at a scratch `struct GalaxyData` holding the trial state: the reservoir and tracer fields carry the state at the evaluation point, and every other field, observers included, keeps its value at the start of the segment (an observer is not integrator state, so it must not feed the dynamics). The law reads properties as typed fields, as every module does, and never sees the committed workspace. `coefficients` has one slot per declared transfer, zeroed before the call; the generated constant `<MODULE>_TRANSFER_<NAME>` is the slot of a transfer. `struct RateContext` carries:

| Field | Meaning |
| --- | --- |
| `snapshot_number` | Snapshot index |
| `redshift` | Snapshot redshift |
| `time` | Lookback time from z=0 at the evaluation point, on the evaluated row's own clock, in internal units (the convention of `ModuleContext.time`); rows with different elapsed times see different values |
| `central` | `const` pointer to the scratch copy of the FoF central at the trial state, non-NULL only for a module that declares `rates.reads_central: true`; NULL for every other module |
| `params` | Read-only pointer to `MimicConfig` |

The context carries no solver step, substep index or substep count: a law is a function of a state and a time.

**The rate-law contract.** A law returns one finite, non-negative coefficient per declared transfer. What the coefficient means depends on the declaration:

| Declaration | Kind | Coefficient | Flux, per time of the row it is clocked on |
| --- | --- | --- | --- |
| `from` and `to` both reservoirs | Internal transfer | Specific rate, inverse time | Coefficient times the donor's content |
| `to: external` | Sink | Specific rate, inverse time | Coefficient times the donor's content |
| `from: external`, no `slaved_to` | Source | Absolute rate, content per time | The coefficient |
| `from: external` with `slaved_to` | Slaved source | Dimensionless | Coefficient times the master transfer's flux |

**Taking from the central.** With `from_record: central` a transfer or sink leaves the FoF central's reservoir. The law is still evaluated on every active row, and the coefficient it returns there is a specific rate on the central's reservoir, so the central drains at the sum of its rows' coefficients: a satellite's supernovae can eject the central's hot gas. Four things follow from the declaration:

- The central is one of the rows. The law is evaluated on it too, where both records are the same one, and what it returns moves; a law meant for satellites returns 0 when `halo->Type == 0`.
- The flux runs over the central's time interval, as every flux runs over its donor's, while `RateContext.time` stays the evaluated row's own clock. A law whose satellites have another elapsed time than their central, and which means an amount per satellite interval, rescales its coefficient by the ratio of the two `dT`; to see the central's `dT` it must also declare `reads_central: true`, since `RateContext.central` is NULL without it. Nothing leaves a central that carries the first-snapshot sentinel.
- It is not a read. A law that needs the central's state, for instance to turn a mass rate into a specific one, also declares `reads_central: true`.
- An observer of the transfer accumulates on the evaluated row, not on the central: each satellite records what its own law moved. A slaved source of the transfer brings its fraction of that amount to the record its own `to_record` names, by default the evaluated row's.

A tracer needs no declaration: for every transfer out of a reservoir, each tracer of that reservoir moves at the same coefficient times the tracer's own content into the recipient's tracer of the same total (for a sink, or a recipient with no tracer of that total, the tracer amount leaves its total as a sink of that total; a source or slaved source carries no tracer, so a source into a parent dilutes its tracers). A slaved source is an external source into a different total whose amount is a multiple of a named master transfer's flux; the master is an internal transfer or a sink, never a source or another slaved source. An observer is not integrator state and belongs to no total: the integrator reports each declared transfer's committed amount over the segment, and at write-back the observer's property gains its transfer's amount on that row (several observers of one property add in global transfer order); the row is the one whose law was evaluated, also when the transfer took from the central. A law sees observer fields at their segment-start values.

Four rules bind every law, and they are what lets the integrator evaluate it at trial states, in any order and more than once:

- **Pure.** The coefficients are a function of the row, the trial state, the time, the configured parameters and, for a module that declared it, the central's trial state, and of nothing else: no static counters, no caches, no random draws consumed in call order, no reads of anything the callback was not given.
- **No side effects.** A law never writes the halo, the galaxy or the central it was handed, never retains a pointer to them, never emits an event (`module_emit_event()` refuses a call from a rate callback, naming the module) and never creates a record (`module_create_record()` refuses it). The `const` on `halo` and `ctx->central` is shallow, so a write through `halo->galaxy` compiles; the purity probe, not the signature, is what catches it (a write that changes the scratch copy's bytes).
- **Total.** A negative coefficient or a coefficient that is not finite fails the segment with cause `bad_coefficient`, naming the module and transfer; a non-zero return fails it with the same cause, naming the module and the return code, with no transfer named (the message reads "none named: the law returned <rc>"). Nothing is clamped.
- **Declared reads.** A law that reads another record declares it with `rates.reads_central: true`, which is the only cross-record read, and gets the FoF central. A transfer to or from the central does not imply it. A law that does not declare it receives NULL, so it cannot depend on another galaxy's state.

**The purity probe.** `modules.rate_integration.check_purity` (`true` or `false`, default `false`; exactly those two spellings) switches a probe on in any build. At the first law evaluation of each segment every law is evaluated a second time, rows and modules in reversed canonical order, at the same trial state; every coefficient must match the first pass bit for bit (compared as 64-bit patterns), a law may not fail the second time, and the scratch halo and galaxy each law was given (and the central's, for a module that reads it) must be byte-identical, after every call (the first pass included), to a snapshot taken before any law ran. A mismatch fails the run with cause `impure_law`, naming the module and transfer, and writes the failure file. The probe catches laws that keep state between calls and laws that write; it does not catch every hidden read (a law that reads something outside its arguments that happens not to change between the two passes passes). With the probe off no law is evaluated beyond the integrator's own. Run it whenever a new law is written, and on a real model's laws before trusting a campaign.

**The integration domain.** The domain is fixed at startup from declared metadata only: the whole FoF workspace is one component when any configured transfer has `from_record: central` or `to_record: central` or any configured rate module declares `reads_central: true`; otherwise every galaxy is its own component, and its integrated state is bit-identical whatever the content of every other galaxy in its group. A transfer's ends are on the evaluated row's own record or on the FoF central's (`from_record: central`, `to_record: central`) and nowhere else; on the central itself both are its own record. State is gathered at the start of each segment and written back at its end, so a discrete phase may change the number of rows between segments, and a record created in an earlier phase joins the component at its own content, which is zero unless its creator set it. Every reservoir and tracer must be finite and not negative when a segment starts: the gather refuses, never clamps, a value that is not, ending the run before any law runs, naming the phase, snapshot, substep, workspace row, `UniqueGalaxyID`, `Type`, property and value, and telling the reader to check the module that last wrote that property (the value was left by a discrete phase or by initialisation). A discrete module beside a rate phase must therefore not leave a negative rounding residue (`x -= f * x` arithmetic can) and must declare in `changes_totals` every conserved total it changes.

**Mixed elapsed times.** A substep is a segment, and segment time is normalised, τ from 0 to 1. Row r's segment length is Δ_r, the row's own `dT` divided by the group's substep count, and every flux is scaled by the Δ of the row whose clock it runs on: a transfer or sink by its donor's (the central's, for one with `from_record: central`, whichever row evaluates it), a source by its recipient's, a slaved source by its master's. One amount is formed per transfer and applied to both its ends, so a cross-record transfer conserves whatever the two rows' Δ. A row carrying the first-snapshot sentinel (`SnapNum < 0` and `dT <= 0`) has Δ = 0: it donates nothing, its own sources and the transfers out of it move nothing, its law time is the snapshot's own `ctx->time`, but it still receives what a donor with positive Δ sends it. Any other row whose `dT` is not positive and finite is fatal, naming the row. A segment whose every Δ is zero takes no step and evaluates no law.

**Integration.** `modules.rate_integration.scheme` selects the scheme (the [User Guide](USER-GUIDE.md#run-file-structure) documents the keys and how to choose). The default `explicit` scheme is SSPRK(4,3) with an embedded second-order estimate, a positivity guard (a step is capped, and rejected, so that no stage or committed entry goes negative, and nothing is clamped), and a step controller. `implicit` is experimental: first-order Patankar–Euler with coefficients frozen at the step start, solved block by block (one block per galaxy and total) in a subtraction-free form so every entry stays non-negative at any step, with an error estimate filtered twice through the solve. It integrates an ill-posed law without complaint, which is why it is never the default, its step control is proven on test-build fixtures only, and its tolerance is not the error it delivers: the unit test of its stiff pair accepts a relative error of up to 5% at a relative tolerance of 1e-3, where the explicit scheme's error falls with its tolerance (the [User Guide](USER-GUIDE.md#run-file-structure), "Choosing the scheme", states what the unit tests assert, including the step counts).

*Starting step.* Every segment starts with a step of min(1, cap) under the explicit scheme, cap being the positivity cap σC/K_max at the segment start, and of 1 under the implicit scheme. The error control and the rejection rules size every step from there; starting costs no law evaluation, and a segment that needs a small step begins with rejections, which is why `max_rejections_per_step` has a minimum (`RATE_MIN_REJECTIONS_PER_STEP`, with its reason, in `src/core/rate_integrator.h`). No in-domain start state fails with `step_underflow` at τ = 0 unless the positivity cap itself is below the minimum step, 2⁻⁴⁶; what the starting step cannot prevent is a law whose error does not fall as the step shrinks, whose rejections at τ = 0 can still drive the step below it.

*Error weight.* Under both schemes the weight of an entry is `absolute_tolerance` times a scale S plus `relative_tolerance` times the larger of its content at the step start and at the trial end. S is the largest of three sums over the entries of the relevant conserved total (the entry's own total, or its parent's for a tracer) on the entry's own galaxy: at the segment start, at the step start and at the trial end, floored at 1e-12 times the largest of the component's sums of that total at the same three states. A reservoir that drains is therefore followed to an absolute accuracy of `absolute_tolerance` times its galaxy's segment-start total, not relatively through every decade it falls, and a reservoir that holds a small fraction of its galaxy's total is held to that absolute accuracy, not to the relative tolerance. Observers carry no weight: they are not state.

*Order.* Entries and fluxes are processed in a canonical order (state entries by row index among the active rows and reservoir table index; fluxes by clock row and global transfer index, the clock row being the donor's for a transfer or sink, the recipient's for a source (a source into the central runs on the central's row, as a transfer out of it does) and the master's clock row for a slaved source, and the global index ordering every compiled rate module's transfers by module name, then declaration order; ties among one transfer evaluated on several rows keep the assembly's canonical row-by-row listing) and every order-sensitive sum runs in it; nothing uses run-file order, registration order, IDs or pointers, which is why permuting the rate modules in the run file changes no byte of the galaxy output (`EnabledModules` and the run-file copy still record the configured order) and no step statistic.

**The ledger.** Each segment is checked against its own bookkeeping: for every conserved total F, the change of the total over the segment must equal the external amounts into and out of it to a rounding tolerance, `8u [(L + 2) N_acc + n_F + 2] (Σ|x(start)| + Src_F + Snk_F)` (`u = 2^-53`, `L` the largest number of inflow and outflow terms on one entry, `N_acc` the accepted steps, `n_F` the entries of F; under the implicit scheme `L` is at least the most reservoir and tracer entries on one row, which covers the block solve's rounding, and that `L` enters both this closure bound and the tracer bound below). `L` is a maximum over the whole component, so in a whole-group component with a central that receives or gives one transfer per satellite it is about the satellite count: the closure tolerance of every total grows, and its sensitivity to an imbalance falls, in proportion. A violation fails the segment with cause `ledger`.

*Tracer bound.* A tracer z of parent p may not go above its parent by more than its starting excess plus rounding. Over N accepted steps, with e0 = max(0, z − p) at their start, z − p may end at most at e0 + 8u (L + 2) N (Θ_p + e0), where Θ_p, the parent's gross throughput, is its content at their start plus the inflow amounts into it over them. The bound limits the growth of the excess, not its level: a rounding residue a discrete phase left above an empty parent passes steps that do not add to it, and a segment that takes no step passes its unchanged state.

An adaptive step is held to the bound on its own (N = 1): one that breaks it is a positivity rejection and retried shorter. The segment is held to the bound at its end, over all its accepted steps, and fails with `tracer_bound` if it breaks it; under fixed steps, which only unit tests select and which cannot be retried, that is the only check. The bound is looked at where a step ends, not inside it, so a crossing that a step spans is not seen; one that the retries cannot get past fails, even if the tracer would fall back by the segment's end. Each step is allowed its own rounding error, so a law that takes a tracer past its parent by no more than the accepted steps' rounding together succeeds. The allowance is relative to the parent, so where the parent's throughput is subnormal (below about 2.2e-308) it can underflow to zero, and a step may then be rejected and retried for rounding alone, with a law that keeps the tracer within its parent.

An accepted step cures a tracer's rejection when it adds nothing to the excess. When the minimum step or a budget ends the segment, the cause is `tracer_bound` if the latest rejection was a tracer's and is not cured, otherwise the failure's own; τ is the start of the step that could not be taken. The usual reason is a law that takes the tracer past its parent. The schemes preserve the bound when every inflow to a tracer is matched by a parent inflow at least as large; a source or slaved source into the tracer (a yield) can break that premise in the exact solution, so a yield law must vanish as the pristine part of its parent is exhausted, and the two schemes can differ in when a law that does not vanish fails. Two others need no such law:

- A source that does vanish can be too fast for the steps the rejection budget reaches, as an absolute rate into a nearly empty parent can be.
- A donor whose tracer starts above its parent by more than about 8u (L + 2) of its content can carry an excess into a recipient. Into an empty one that nothing else flows into no step is short enough, since excess and allowance shrink together; into a nearly empty one with its tracer at its parent the step needed may be too short for the rejection budget.

A larger `max_rejections_per_step` can help where that budget is the limit. The failure says whether the tracer has sources of its own.

Changes that discrete phases make to a conserved total are checked too; see [Phase Order](#phase-order).

**Failures.** The causes are `bad_coefficient`, `step_budget` (`max_steps_per_segment` attempts without reaching τ = 1), `rejection_budget` (`max_rejections_per_step` consecutive rejections of one step, or any rejection of a fixed step), `step_underflow` (a step below 2⁻⁴⁶ of the segment), `ledger`, `tracer_bound`, and `impure_law` from the purity probe. A failed segment ends the run through `FATAL_ERROR`. The integrator works on a gathered copy and writes back only on success, so a failed segment leaves the workspace untouched. What the message names depends on the cause: `RateFailure` in `src/core/rate_integrator.h` fixes what each cause identifies, and the "Write-back" and "Failure file" paragraphs of `src/core/rate_assembly.h` specify the message and `<output_directory>/rate_failure_task<N>.txt`. A failure always names its cause and τ and names the module, transfer, galaxy and entry only where the cause has them; the [User Guide](USER-GUIDE.md#runtime-issues) tells a user how to read them. Under the explicit scheme a law that diverges as its donor empties ends in a named failure (`step_underflow` or `rejection_budget`), never in a negative reservoir.

**Memory limit.** Each task holds the rate mode's working memory in one scratch buffer of at most `RATE_SCRATCH_LIMIT_BYTES` (4 GiB, `src/include/constants.h`). There is no run-file key for it. A component reserves the buffer twice, first for its tables and then for the tables with the integrator's workspace, and a reservation over the limit is a fatal error raised before any memory is requested; the message gives the phase, the snapshot, the component's row count, the FoF central's `UniqueGalaxyID`, the bytes needed, the limit and the scheme and `check_purity` in force (the first refusal gives the tables' bytes only, so the integrator's share comes on top of them). What counts towards the limit is everything a segment needs: the row, entry and flux tables, the flux amounts, the scratch copies of every row's halo and galaxy, the purity probe's second set of copies when `check_purity` is on, and the integrator's workspace. The plan, the FoF workspace, the galaxies themselves and the output buffers do not count. The buffer grows to the largest component's need and is kept until the module system is cleaned up; each growth takes it to half as much again, or to what is needed when that is more, never past the limit, and while it grows the allocator may briefly hold the old and the new block together.

The memory grows in proportion to the rows. Measured for one group of 10,000 rows of the rate fixture (the four rate modules of `simulations/mini-millennium-horizontal/_tests/input/forest_blocks_rate.yaml`, nine transfers, a test build of `sage16` on mini-Millennium with a 184-byte `struct Halo` and a 496-byte `struct GalaxyData`), the bytes requested are:

| Scheme | `check_purity` | Bytes requested for 10,000 rows | Bytes per row |
| --- | --- | --- | --- |
| `explicit` | off | 36,880,152 | 3,688 |
| `explicit` | on | 43,680,152 | 4,368 |
| `implicit` | off | 46,680,232 | 4,668 |
| `implicit` | on | 53,480,232 | 5,348 |

To measure another model's figures, build with `RATE_SCRATCH_LIMIT_BYTES` set to 1 and run on one MPI task (on more, another task could refuse first): the refusal gives the first component's row count and its tables' bytes, and a second build with exactly that number as the limit is refused at the same component with the bytes of the whole.

At those rates the limit holds a group of about 0.8 million (implicit, probe on) to 1.2 million (explicit, probe off) fixture rows, and a group of 3,000 rows takes under 17 MB. A real model's figures differ: they grow with its reservoirs, tracers, transfers and the size of its galaxy record. A group that would need more is refused and not split, because the rows of a component are coupled (through the central) and integrating parts of it separately would change the system being solved, and so the result.

**Provenance and statistics.** A run with a rate phase records the integrator, its tolerances and budgets, the declared transfers and integer step statistics in `RunProperties` (see the [User Guide](USER-GUIDE.md#reading-hdf5-output)); a run without one writes none of it. Statistics are integer counts and maxima, merged across MPI tasks by sum and maximum, so they are identical for any task count, chunk count or driver.

**Limits.** There are no located events: a jump fires at a segment boundary, not at the moment a threshold is crossed. Rate phases hold no auxiliary state, so a law that depends on the past reads a held property that a discrete module advances before and after the rate phase in each substep, as the heating radius of `sage16rate` and `sage26rate` is ([How a Law Can Remember](../models/sage16rate/ADAPTING.md#how-a-law-can-remember)); one rate phase is allowed per run file; a transfer's ends are on the evaluated row's record or the FoF central's only, and none runs from the central to a satellite. The implicit scheme is experimental and first order, and its tolerance is not the error it delivers. Identity (permutation, driver, task count, chunk count) is proven for tree rows only, bit for bit per binary, and the record-creation leg compares created rows, which carry non-zero fixture state through `TestFixtureCreatedContent`, across task counts only. The statements above about what is proven rest on the test-build fixtures and the core's rate tests. For [`sage16rate`](../models/sage16rate/README.md) and [`sage26rate`](../models/sage26rate/README.md) no more is shown than their tests assert, except that each has the record of one calibration, for Millennium tree files 0 to 7 at 10 substeps, in `bench/calibrations/sage16rate-millennium-ss10.yaml` and `bench/calibrations/sage26rate-millennium-ss10.yaml`. Their module tests check their modules' laws and events, and their package tests ([`sage16rate`](../models/sage16rate/modules/_tests/test_integration_sage16rate_rate_model.py), [`sage26rate`](../models/sage26rate/modules/_tests/test_integration_sage26rate_rate_model.py)) each run the shipped pipeline and parameters on one mini-Millennium tree file, under the vertical driver and the explicit scheme, and assert that reversing the rate modules' order changes no bit of any galaxy field; that `check_purity` passes and changes no bit of any galaxy field; that the summed stellar and cold mass at the last output snapshot agree better between the two tighter of three relative tolerances than between the two looser (or that both differences are below 1e-6); that no reservoir or tracer is negative or not finite and no tracer exceeds its parent beyond rounding; and that the run passes the ledger with no discrete phase changing `baryons`. `make tests-rate` adds that each package's shipped mini-Millennium run files give identical galaxies and step statistics under the vertical and the horizontal driver, on one tree file. None of their tests asserts identity across task counts or chunk counts, anything about the implicit scheme, or how the results of the model as a whole depend on `SubSteps`. No production cost figure exists, and nothing here claims that a model package's physics in this form is correct.

### Record Creation Contract

A `process_full_halo` module can add galaxy records to the FoF group it is processing through one core function. Its Doxygen in `src/core/module_interface.h` is the normative statement of the contract; this section explains it and must agree with it:

```c
int module_create_record(struct ModuleContext *ctx, int host_index, struct Halo **row);
```

The created record is an ordinary workspace row from the moment its callback returns: every later module, phase, substep and by-galaxy pass of the same snapshot sees it, it is written with its host's subhalo, and the next snapshot inherits it like any orphan. The snapshot scope stays topology-immutable: only FoF callbacks create.

**API.** Legal only while a `process_full_halo` callback is running, the same gate as event emission. `host_index` must name a committed workspace row of Type 0 or 1 with a non-`NULL` galaxy that was present when the pipeline started: created rows cannot host. "Per host" throughout this contract means per Type 0/1 row as inheritance assembled it: `set_local_centrals()` (`src/core/inheritance.c`) writes each subhalo slice's Type 0/1 row index into every row of the slice as `CentralHalo`, so a host must have `CentralHalo == host_index`, and a row a module promoted to Type 1 is refused (per-host ordinals are kept per row, so two Type 0/1 rows of one `HaloNr` would otherwise draw the same created IDs). On success the function returns the new row's future logical index (at least the committed row count, the `ngal` the callback received) and sets `*row` to a staged row the caller may fill until its callback returns; the pointer stays valid across further creations in the same callback. It returns `-1` with an `ERROR_LOG` naming the module and the reason, sets `*row` to `NULL`, stages nothing and allocates no galaxy when it is called outside a running full-halo callback (from `init()`, `cleanup()`, a by-galaxy, per-event, snapshot or rate callback, or no callback at all), when `host_index` is outside the committed rows or names a created row, when the host is not Type 0 or 1, has no galaxy or is not its slice's assembled Type 0/1 row (`CentralHalo` names another row), when the host already has `MAX_CREATED_RECORDS_PER_HOST` (1024) records in this FoF step, or when the run's identity space does not fit `int64`. A module propagates the `-1` as a non-zero `process()` return, which ends the run. Two core-invariant breaches abort with `FATAL_ERROR` instead of returning, because no module can cause or handle them: a workspace the core did not set up for creation (`base_count`, the created-host map or the pool), and a host whose `HaloNr` or the unit lies outside the identity space the driver published, or a space published as fitting that does not fit `int64` (the predicate is re-derived on every creation, so a mis-built descriptor never reaches the encoder's `assert()`). Where the vertical driver falls back to the forest multiplier as `rows_per_unit`, the bound on `HaloNr` is the reader's own forest-size guard (`consistent_trees_ascii` refuses a forest of the multiplier's size or more); otherwise the breach is a driver defect, distinct from the recoverable refusal of a run whose space does not fit `int64`.

**Initialisation.** The staged row is a full struct copy of the host passed through `make_orphan()` (`src/core/inheritance.c`): Type 2, `Mvir` and `Len` zero, `deltaMvir = -host Mvir`, `Rvir` and `Vvir` kept, and the infall fields set to the host's current `Mvir`, `Vvir` and `Vmax` for a Type 0 host or kept as the host's recorded infall values for a Type 1 host. Every other halo-side field starts as the host's: `HaloNr`, `CentralHalo`, `CentralMvir`, `UniqueCentralGalaxyID`, `SnapNum`, `dT`, `Pos` and `Vel`, and equally the catalogue fields such as `MostBoundID`, `Spin`, `Vmax` and `VelDisp`. Every created row therefore shares its host's `MostBoundID`, so a consumer must not match created rows to halos, or to each other, by `MostBoundID`. `UniqueGalaxyID` is the created ID below, and `galaxy` is a fresh slot from the workspace's galaxy pool initialised by `init_galaxy_defaults()`. The module then sets whatever physics it owns.

**Commit.** When the callback returns, before the next module runs and before the phase's post-callback safety dispatch of any undelivered event, `execute_phase()` appends every staged row in creation order to the end of the workspace through `fof_workspace_reserve()`, records each row's host in `ws->created_host`, grows `ws->count`, and refreshes `ctx->central_galaxy` (same index, possibly a new address) and the event-dispatch view. Events the callback emitted were already delivered as it emitted them, against the committed rows only. The next full-halo module receives the complete array, the same phase's by-galaxy pass visits the created rows, and later phases and substeps see them. No cached pointer is used across a growth, so a module must not keep a `halos` pointer from one callback to the next.

**Events.** An event cannot name a row created in the same callback: `module_emit_event()` validates both indices against the committed row count and rejects such an index with an `ERROR_LOG`. A later callback, in the same phase or a later one, may target created rows.

**Marshal.** `struct FoFWorkspace` carries `base_count`, set by `process_halo_evolution()` before the pipeline, and `created_host[row - base_count]`, the host of each row at or beyond it. `marshal_workspace_to_output_buffer()` emits, per segment in segment order, the slice's surviving rows followed by the surviving rows created on hosts in that slice, in creation order, and counts both in the segment's `output_count`. Each source halo's output range therefore stays contiguous, so `FirstHalo`/`NHalos` and next-snapshot gathering are unchanged, and created rows are inherited as Type 2 rows of their host's descendant with their `UniqueGalaxyID` unchanged; their lifetime from then on is the model's. A created row retired to Type 3 before marshalling is dropped like any other, and a created row whose host lies in no segment is fatal. A descriptor whose `created_host` is `NULL` holds no created rows.

**Identity.** `UniqueGalaxyID = -(1 + ordinal + MAX_CREATED_RECORDS_PER_HOST * (row + rows_per_unit * unit))` (`mimic_encode_created_galaxy_id()`, `src/include/galaxy_id.h`), with `row` the host's global row in its unit (`HaloNr + row_offset`, where `row_offset` is the `struct RecordIdentitySpace` member naming the unit's global row of the driver's local row 0: the first row, in the current snapshot, of the range being swept under a partitioned (distributed or chunked) horizontal run, and 0 for the vertical driver and an unpartitioned horizontal run (one task, one chunk); a space built by hand, as in a unit test, sets its own), `ordinal` the host's created-record count within the FoF step in creation order, and `(unit, rows_per_unit)` the driver's published space (vertical: global forest number and the run-wide largest forest; horizontal: snapshot number and the largest slab; see [Adding a Vertical Reader](#adding-a-vertical-reader)); `mimic_decode_created_galaxy_id()` beside the encoder inverts it. Created IDs are negative, unique run-wide and deterministic for a fixed dataset and run file; tree rows keep their positive IDs. They are independent of MPI layout (including the rank count of a distributed horizontal run and the chunk count of a chunked one, because `row_offset` makes the encoded row the global one while `HaloNr` stays the local row that indexes the slab view), output chunking and `--skip`, with one qualification: under the vertical driver `rows_per_unit` is the largest forest over the run's `first_file..last_file` range, so a run over a subset of the files can give the same host a different created ID when the largest forest lies outside the shared range (positive IDs already shift with the forest offset in subset runs). They are not identical across drivers, and the cross-format identity comparator (`scripts/compare_cross_format_identity.py`) compares tree rows only by default, reporting created rows by count; its `--compare-created` flag compares created rows by the same byte-exact per-ID rule, for runs of the same driver (a serial horizontal run against a distributed one). Each driver evaluates at startup whether `1024 × units × rows_per_unit` fits `int64` and logs the numbers and the verdict at INFO, both through one shared helper (`record_identity_space_evaluate()`, `src/core/halo_evolution.c`) so the two lines share a format. A run that never creates a record is never affected; the first creation in a run whose space does not fit is refused with a message carrying `units`, `rows_per_unit`, the radix and the driver name. Two measured ceilings are known: the vertical driver on Shin-Uchuu ASCII and on full Uchuu, where `1024 × units × rows_per_unit` exceeds `int64` (their runs are unaffected until a module creates a record; a horizontal package of the same dataset would be budgeted on its own snapshot count and largest slab, which no committed package records for either). Pair identity, the source halo's ID plus an ordinal column, is the recorded escape beyond the scalar budget; it is not implemented.

**Memory.** Created galaxies come from the workspace's pool and raise the profile's `G`; created rows end in the output buffer and raise `C`/`P`. The staging blocks, staged-host map and per-host ordinal array are run-persistent, grow-to-high-water `MEM_HALOS` scratch in `module_registry.c`, allocated only once a record is created and released at driver teardown by `module_release_record_creation_scratch()` (the vertical driver through `free_vertical_driver_scratch()`, the horizontal driver in its teardown). The horizontal generation footprint check still covers only the seeded allocation; in-sweep growth from created rows is reported, as other in-sweep growth is.

**Footguns.**

- A module that creates in a substep phase creates once per substep unless it guards on `ctx->substep_number`; its ordinals continue across the substeps, so the IDs stay distinct but the records multiply.
- The staged row pointer is callback-scoped; write through it before returning and never keep it.
- Retiring a subhalo slice's only Type 0/1 row while leaving created dependants makes the next snapshot's inheritance fatal, as it does for tree orphans; the marshal itself still emits those records after the retired host's slice.
- Promoting a row to Type 1 does not make it a host: its `CentralHalo` still names its slice's assembled Type 0/1 row, so creation on it is refused.
- A module cannot tell its dispatch mode from `ModuleContext`. A module that creates must be configured as `process_full_halo`; any other configuration fails at its first creation call.

The framework fixture `test_fixture` creates records when its optional `TestFixtureCreateRecords` parameter is set; its optional `TestFixtureCreatedContent` parameter sets the rate fixture's `RateFixtureHot` and `RateFixtureCold` on every record it creates (a declared change to the conserved total `rate_fixture_mass`, in its `changes_totals`); with its optional `TestFixtureWriteHistory` parameter set to 1 it writes `s + 1` into element `s` of the per-snapshot array `TestFixtureHistory` of every Type 0 row at snapshot `s`, before creating any record for it, and `-(s + 1)` into element `s` of every record it creates, so a created row carries its creation snapshot (absent or 0, the array stays zero). `tests/unit/test_record_creation.c` and `tests/integration/test_record_creation.py` prove this contract under both drivers.

### Module Communication

Mimic is compiled against one model set and one simulation/catalog property package at a time with `make MODEL=<name> SIMULATION=<name>`. Discovery, property generation, module registration, model-local shared helpers, selected-simulation tests, selected-model tests, and plotting all come from those selected packages. If a researcher wants to mix modules from different model families, they should create a new model package and copy the desired modules/helpers/plots into it, then reconcile property names, parameter names, units, dependencies, and tests there.

Modules should not call each other directly. They communicate through:

- generated properties in `struct Halo` and `struct GalaxyData`
- explicit event contracts for `process_per_event` consumers
- model-local utility functions in `models/<model>/shared/` when multiple modules in the selected model set need the same calculation

Module metadata dependencies are validation aids. They document properties and parameters a module uses, but they do not automatically sort modules into a scientifically valid order. The YAML phase configuration remains the source of execution ordering.

---

## Creating Physics Modules

### Directory Modules

Directory modules are the production pattern:

```text
models/<model>/modules/my_module/
  my_module.c
  module_info.yaml
  README.md
  helper.c              # optional
  helper.h              # optional
  _tests/
    test_unit_my_module.c
```

Use a directory module when the module has any real mode constraint, tests, helper files, events, or module-local documentation.

Key rules:

- The directory name and `module.name` should match.
- `{module_name}.c` is implicit; do not list it in `additional_files`.
- List only helper `.c` files in `additional_files`; headers may be listed for documentation but only `.c` files are compiled from that field.
- Declare every supported processing mode explicitly.
- Add module-specific tests under `models/<model>/modules/<module>/_tests/`.
- Put model-level cross-module tests under `models/<model>/modules/_tests/`.

### Standalone Modules

A single `.c` file placed directly under a model package module root is also a valid runtime module:

```text
models/<model>/modules/my_prototype.c
```

Standalone modules are package-local.

The generator derives minimal metadata from the file name:

- module name: `my_prototype`
- source file: `my_prototype.c`
- supported modes: exactly the three FoF modes `process_full_halo`, `process_per_event`, and `process_by_galaxy` (a standalone module never advertises `process_snapshot` or `process_rates`)
- no declared dependencies, parameters, tests, docs, or events

The C file must still implement the normal lifecycle symbols:

```c
int my_prototype_init(void);
int my_prototype_process(struct ModuleContext *ctx, struct Halo *halos, int ngal);
int my_prototype_cleanup(void);
```

Use standalone modules for small experiments and model-builder prototypes. Convert to a directory module when the module needs explicit mode constraints, dependency validation, parameters, tests, event contracts, additional source files, or module-local documentation.

### Module Metadata

Minimal `module_info.yaml`:

```yaml
module:
  name: my_module
  supported_processing_modes: [process_by_galaxy]
```

Recommended production metadata:

```yaml
module:
  name: my_module
  description: "One-sentence scientific or infrastructure contract"
  supported_processing_modes: [process_by_galaxy]

  additional_files:
    - helper.c

  dependencies:
    properties:
      - ColdGas
      - StellarMass
    parameters:
      - MyEfficiency

  tests:
    unit: _tests/test_unit_my_module.c
    integration: _tests/test_integration_my_module.py
    scientific: []

  docs:
    physics: README.md
```

Use `docs.physics` for production modules. If documentation is intentionally centralised elsewhere, make that explicit in the module metadata or validator policy rather than leaving unexplained warnings.

For the metadata field reference, see [Module Metadata Schema](#module-metadata-schema).

### Module README

Module READMEs should be short, local contracts rather than full papers. Include:

- what the module does
- supported processing mode(s)
- where it belongs in the pipeline
- properties read/written, including transport fields
- parameters used
- events emitted or consumed
- implementation notes that affect configuration
- key references

The concise README in `models/sage16/modules/sage_resolve_mergers_and_disruption/README.md` is a good model.

### Adding a New Model Package

A model package is discovered by directory under `models/`. The one mandatory file is `models/<model>/model_properties.yaml`; everything else is optional, and a package with an empty properties file and no modules is valid (`halos-only` is close to that). Use the conventions of the `hod` and `sham` packages:

To change or copy the `sham` package, start from its [adapting guide](../models/sham/ADAPTING.md): recipes for a rank property, a matched quantity, another survival rule and a copy under a new name.

- **Layout.** `model_properties.yaml`, `README.md`, `input/<model>_<simulation>.yaml` run files, `modules/<module>/` directory modules (each with `module_info.yaml`, a README and `_tests/`), `shared/` for model-private headers (the HOD's counter-based RNG lives in `shared/hod_random.h`), and `plots/` for the model's registry. Name a run file `<model>_<simulation>.yaml`; `scripts/fuzz_pipeline.py` loads that canonical name first and falls back to a lone `*_<simulation>.yaml` in `input/` only when the canonical file is absent (several candidates are an error).
- **Properties.** Declare only the properties the model owns. There is no `bool` type: a flag such as `HODGhost` or `ShamGhost` is `type: int` with `range: [0, 1]` and the `init_value` a row should have before any module sets it (0 for `HODGhost`, 1 for `ShamGhost`). Do not add a `parameter_units.yaml` unless a parameter uses an `*_INTERNAL` loader.
- **Ship what you document.** One run file for the committed fixture of the horizontal or vertical simulation the model targets, one for a real dataset, and a README that states the science scope, the parameters with units, the output contract, the caveats and what the first real-data run measured. A model that demonstrates a published prescription says so and makes no observational parity claim it has not tested.
- **Dual-mode modules.** A module that needs both a per-FoF callback and a whole-snapshot callback advertises `[process_full_halo, process_snapshot]` and checks its own phase placement in `init()`, because the pipeline validator checks only each phase's own rules. `hod_populate` requires one `post_timestep` entry as `process_full_halo` and, when a `post_snapshot` phase is configured, one entry there as `process_snapshot`. The `sham` package splits the two jobs between modules instead and checks their order in one shared function (`models/sham/shared/sham_pipeline.h`). The strict parameter parser already refuses `nan`, `inf` and any other non-finite value, so a module's range check receives only finite parameters.
- **Determinism.** Stochastic modules seed from stable per-halo keys, never a global stream (see [VISION](VISION.md) Principle 4). A module that creates records keys its draws on the host's `UniqueGalaxyID`.
- **Tests.** Module tests registered through `module_info.yaml` join the default tiers only for the vertical simulations in `FULL_MODEL_TEST_SIMULATIONS` (`scripts/discovery.py`). A package that targets a horizontal simulation adds a group to `tests/manual/run_snapshot_global_battery.py`, which runs its tests by path under the right `MODEL`/`SIMULATION`; export both selectors when you run a test standalone, because `tests/unit/run_tests.sh` falls back to the defaults otherwise. The battery treats any `FAIL`, `ERROR` or `SKIP` as a failure.
- **Plots.** The registry is model-local (`plots/figures/__init__.py`); register only figures whose required properties the model declares, and filter ghost or scaffold rows (`HODGhost == 0`, `ShamGhost == 0`, or a matched quantity's status such as `BlackHoleMassStatus == 1`) in the figure, not in the output. A package built from another can take that package's registry and figures by naming it in `plots/figures.yaml` and keep only the figure modules that differ; see [Extending Another Package's Figures](../plot/mimic-plot/README.md#extending-another-packages-figures).
- **Calibration.** To calibrate the package with the bench (`bench/mimic-bench/`), it needs a `parameter_ranges.yaml` and a calibration spec; the bench manual describes both, under [Parameter ranges](../bench/mimic-bench/README.md#parameter-ranges) and [The calibration spec](../bench/mimic-bench/README.md#the-calibration-spec).
- **One pair per build.** Use the same `MODEL=` and `SIMULATION=` for `generate`, `validate-modules`, tests and `make`; `make check-generated`, `make validate-modules` and `make lint-parameters` must pass for each simulation you support, and the default pair's generated code must be restored before the default-tier run.

---

## Extending the Calibration Instrument

The bench ([The Bench](#the-bench)) calibrates a model package against observations, and its core never names a statistic kind, a target kind or an error model. Each is a **component**: an object registered under a unique name in a registry that is built afresh for every spec load, and written against a contract stated in the docstrings of its Protocol class. This section is the walk-through for writing one, in the manner of [Creating Physics Modules](#creating-physics-modules) and [Adding a New Model Package](#adding-a-new-model-package): for each of four things (a statistic kind with its column transform, a target kind with its target function, an error model and a new model package) it says what the thing is, the contract it meets, where its file lives and how a spec names it, which identity it enters and what a change to it invalidates, and the controls its shipped example carries.

The commands that use these components (`run`, `emulate`, `region`, `benchmark` and the rest), the spec and fit-definition formats and the run store are in the bench manual, [`bench/mimic-bench/README.md`](../bench/mimic-bench/README.md), under [Commands](../bench/mimic-bench/README.md#commands), [The calibration spec](../bench/mimic-bench/README.md#the-calibration-spec), [Fit and check definitions](../bench/mimic-bench/README.md#fit-and-check-definitions), [Extension files](../bench/mimic-bench/README.md#extension-files) and [What invalidates what](../bench/mimic-bench/README.md#what-invalidates-what). The contract itself is the docstrings of the Protocol classes: `StatisticKind`, with `ParseContext`, `Field`, `ReduceContext` and `TargetNeeds`, in `mimic_bench/extensions.py`, which also holds the `Registry` and the loader; and `TargetKind`, `ErrorModel`, `ErrorModelParseContext`, `TargetFunction` and `ColumnTransform` in `mimic_bench/component_contracts.py`. This section teaches; where it and those docstrings differ, the docstrings and the code win. Every block of code below is quoted from a file in the repository, named above it, and copied exactly; lines left out are marked `# ...`.

**Controls are the instrument's practice, not a rule the code enforces.** The registry checks a component only for its attributes and names when it is registered. The behavioural contracts are documented, not enforced by the registry (the `Registry` docstring says so); the core checks some of a component's answers later, when a spec or fit definition is loaded, when a run is reduced and when training reads a transform; this section describes those checks where it describes each component, and the list is not closed. Nothing requires an extension to ship a known-good and a known-bad control. The instrument's practice is that each shipped example does, and each part below names those tests so you can copy the pattern.

### The registry and extension files

A registry holds five types of component, each registered by a unique name. A file registers them by calling these methods of the `registry` it is handed:

| Component | Registered with | The registry checks |
|---|---|---|
| Statistic kind | `register_statistic_kind(kind)` | `kind` has the ten attributes of `STATISTIC_KIND_ATTRIBUTES`, and its `name` is a non-empty string not already taken |
| Target kind | `register_target_kind(kind)` | the six attributes of `TARGET_KIND_ATTRIBUTES`; `default` is a boolean; at most one registered target kind is the default |
| Error model | `register_error_model(model)` | the five attributes of `ERROR_MODEL_ATTRIBUTES` |
| Target function | `register_target_function(name, function)` | `name` is a non-empty string not already taken; `function` is callable |
| Column transform | `register_column_transform(statistic_kind, transform)` | `transform` has `columns`; the statistic kind named has no transform yet, so a kind has at most one |

Every refusal is an `ExtensionError`, which names the file that registered the component (a repeated name names both files). The checks are by attribute, so a name carries no meaning to the core: it decides everything from what a component declares.

The registry is per spec load. The built-in modules register first (`statistic_kinds`, `target_kinds`, `error_models`, `statistic_columns`, in the order of `MODULES` in `builtin_components.py`), then each extension file the spec's top-level `extensions:` list names, in order. A spec can therefore use only what is built in or what its own extension files register.

An **extension file** is a Python file inside the repository that defines `register(registry)`. A spec names it by its path relative to the repository root:

From `bench/mimic-bench/specs/sham-calibration.yaml`:

```yaml
extensions:
  - bench/mimic-bench/specs/extensions/double_schechter.py
```

The loader (`load_extension_file`) refuses a path that is absolute, outside the repository, not an existing `.py` file, or spelled differently from the names on disk (in case or Unicode normalisation), so the identity never depends on how a spec spells the path. It reads the file's bytes once, takes their SHA-256, executes those same bytes in a fresh module (not through the import system) and calls `register`. A file that raises, has no callable `register`, or registers nothing is refused. Three consequences matter when you write one:

- **Imports.** An extension file may import the standard library, numpy, scipy and `mimic_bench`, and nothing else. The loader does not police imports, and the SHA-256 covers only the file's own bytes, so a file that imports anything else is outside the contract and its identity would not follow what it imports.
- **The file-split rule.** A file that registers a statistic kind may register nothing else; the registry refuses it otherwise. The reducer-set identity hashes only reduction-side files, so a change to a target kind, error model, target function or column transform, which lives in another file, does not re-key a stored reduction through the hashed code files. The one route by which target-kind code reaches the reducer-set identity is a target kind's `model_coordinate`, whose result enters it as the statistic's model-space edges (see the target-kind part).
- **Pure methods.** Every method of a component must be a pure function of its arguments. This is documented, not enforced: one kind instance serves every statistic of its kind, and the run store calls `reduce` from several threads on that one instance.

### Rules every component keeps

Each rule below is stated because the code or a test enforces it, and the enforcement is named so you can see how far it goes.

| Rule | What enforces it |
|---|---|
| Nothing under `mimic_bench/` names a model, a parameter, a property or a paper; model-specific choices live in a spec, a fit or check definition, or an extension file | `tests/test_package.py` `TestPackage.test_no_module_names_a_model_parameter_property_or_publication` searches every `mimic_bench/*.py` line for four patterns (`sage16`, `SfrEfficiency`, `baldry`, `StellarMass`). It catches those four, not every possible name; the rest is review |
| The core decides compatibility from a component's declared attributes, never from its name, so a component an extension registers is reached the way a built-in is | The core code reads `requires`, `provides`, `scales`, `layout` and the rest (`ErrorModelUse.sigma` checks `requires` against the data it is handed). `tests/test_target_kinds.py` `TestAnalyticTarget.test_no_core_module_names_the_outside_components` checks that the outside controls' names, `selection_fraction` and `constant_fraction`, appear in no file under `mimic_bench/`. It does not search for a branch on a built-in's name |
| A spec or fit definition that a component or an extension file makes unloadable is refused with exit 1 and the message on standard error | Exit 1 holds for the classes in `REFUSED_INPUT_ERRORS` (`cli.py`), which includes `ExtensionError`, `CalibrationSpecError` and `FitDefinitionError`; being a `ValueError` subclass is not enough (`ObservedError` and `ReductionError` are `ValueError` subclasses and are not in that tuple). `tests/test_extensions.py` `TestRunCommand.test_extension_error_is_a_refused_input` checks only that `ExtensionError` is in `REFUSED_INPUT_ERRORS`, and `test_a_bad_extension_file_exits_1` checks that a bad extension file exits 1. `ctx.refuse(key, message)` raises the loader's own error naming the file and the dotted key: `CalibrationSpecError` for a statistic kind or a target kind (parsed while the spec loads), `FitDefinitionError` for an error model (parsed while the fit definition loads). While a spec loads, any other exception a component raises is turned into an `ExtensionError` naming the spec, the statistic and the registering file (`TestLoader.test_an_exception_in_a_kinds_code_at_load_is_an_extension_error`). While a fit definition loads, a component's `ObservedError` becomes a `FitDefinitionError` and any other exception an `ExtensionError` naming the fit file and the method. Where a component's method is called, `KeyboardInterrupt` and `MemoryError` pass through unconverted, as do the loader's own refusals (`CalibrationSpecError` at spec load, `FitDefinitionError` at fit load) (`TestLoader.test_a_memory_error_at_load_propagates`, `TestKindFaultsAtReduction.test_a_memory_error_from_reduce_propagates`). An exception from `reduce` is not a refused input. A `ReductionError` that `reduce` itself raises is re-raised prefixed with the output and the statistic; any other exception becomes a `ReductionError` naming the statistic, the kind and the exception's type. Either way the run is a failed reduction, and `run` exits 2 (`TestKindFaultsAtReduction.test_an_exception_from_reduce` checks the message; `TestRunCommand.test_a_kind_that_raises_is_a_failed_reduction_then_skipped` checks the exit status) |
| A statistic's snapshots are part of its identity whatever the kind's own `identity()` returns | `reducer_set_definition` in `reduction.py` writes each statistic's `snapshots` itself, beside its name, kind, `raw_units`, model-space edges and volume. `tests/test_extensions.py` `TestIdentity.test_a_kind_whose_identity_omits_its_snapshots_is_still_keyed_by_them` shows a kind that leaves them out of `identity()` is still keyed by them |
| A kind's answers are checked when the spec is loaded, and `reduce` is handed read-only arrays | `TestLoader.test_a_kind_breaking_its_contract_is_refused` (one refusal per check of `snapshots`, `properties`, `raw_units`, `declared_edges` and `target_needs`) and `TestKindFaultsAtReduction.test_an_in_place_change_of_a_field` |

### A statistic kind, with its column transform

**What it is.** A statistic kind turns one entry of the spec's `statistics:` list into what each run is reduced to: it parses the entry, says which snapshots and output fields the core must read, what its columns are, what of it the identity hashes, and reduces a run's galaxies to a result the store keeps. The built-in kinds are `mass_function`, `binned_median` and `density`; anything else needs an extension file. The worked example is the shipped `selection_fraction`, the fraction of the galaxies that satisfy a declared selection, in bins of one property or per snapshot (a quiescent fraction against stellar mass, say). Its **column transform** is the training-side partner: it turns one run's stored reduction into the statistic's training columns, a value and a noise variance per column, which the emulator is fitted to.

**The contract.** A kind is one object with the attributes `STATISTIC_KIND_ATTRIBUTES` names:

From `bench/mimic-bench/mimic_bench/extensions.py`:

```python
STATISTIC_KIND_ATTRIBUTES = (
    "name",
    "parse",
    "snapshots",
    "properties",
    "raw_units",
    "declared_edges",
    "target_needs",
    "identity",
    "reduce",
    "output_space",
)
```

`name` is the value of a statistic's `kind:` key. `parse(entry, ctx)` validates the entry (every key but the loader's common ones, `COMMON_STATISTIC_KEYS` in `calibration_spec.py`: `name`, `kind`, `target`, `held_back` and `select`) and returns a frozen definition, refusing through `ctx.refuse`. `snapshots`, `properties` and `raw_units` say what the core must read; `declared_edges` gives the bin edges or `None`; `target_needs` returns a `TargetNeeds(layout, value_scale, rows)`, which a target reads instead of the kind's name; `identity` returns the model-side fields as canonical JSON-able data; `reduce(definition, fields, ctx)` returns a JSON-able mapping for one run (NaN is stored as null; the core refuses, as a `ReductionError`, a result that is not a mapping or holds a value JSON cannot write, an infinity or an object, for example); `output_space` names the units of the training values. The core checks at load that `snapshots` are valid for the simulation, `properties` and `raw_units` are tuples of non-empty strings, `declared_edges` is `None` or strictly increasing, and `target_needs.layout` is `bins` exactly when `declared_edges` is not `None`.

**The units boundary.** The core hands `reduce` each field as a read-only float64 array of the statistic's galaxies at the snapshot, with the unit label from the run's `metadata/output_schema.json`. Those are every galaxy (central, satellite and orphan alike), or, for a statistic with a `select`, only the galaxies that satisfy it: the core applies the selection before the kind sees any array and does not tell the kind, so the kind's counts are of the selected galaxies while `ctx.volume` stays the box's. A label the core knows is converted to h-free units at the run's own `Hubble_h` (the four mass labels arrive in `Msun`; `Msun/yr` arrives as it is). Any other label arrives unconverted only if the kind lists it in `raw_units`, and a label neither known nor listed is refused, naming the property and the label.

**The shipped example.** The kind, quoted from `selection_fraction.py`; its comments mark where each contract point is met:

From `bench/mimic-bench/specs/extensions/selection_fraction.py`:

```python
class SelectionFraction:
    """The ``selection_fraction`` statistic kind (see the module docstring)."""

    name = KIND_NAME

    def parse(self, entry, ctx) -> SelectionFractionDefinition:
        # Every refusal goes through ctx, so it names the spec file and the dotted key.
        ctx.check_keys(entry, ("satisfy", "snapshots"), ("property", "bins"))
        if ("property" in entry) != ("bins" in entry):
            ctx.refuse("bins" if "property" in entry else "property", "give property and bins")
        binned = "bins" in entry
        return SelectionFractionDefinition(
            satisfy=ctx.selection(entry["satisfy"], "satisfy"),
            snapshots=ctx.snapshots(entry["snapshots"], "snapshots", count=1 if binned else None),
            property=ctx.text(entry["property"], "property") if binned else None,
            edges=ctx.edges(entry["bins"], "bins") if binned else None,
        )
    # ...
    # The units boundary: the labels select accepts beside the converted ones, taken as written.
    def raw_units(self, definition: SelectionFractionDefinition) -> tuple[str, ...]:
        return SELECTION_RAW_UNITS
    # ...
    # A fraction is linear; layout bins exactly when declared_edges is not None.
    def target_needs(self, definition: SelectionFractionDefinition) -> TargetNeeds:
        layout = "snapshots" if definition.edges is None else "bins"
        return TargetNeeds(layout, "linear", "one_per_column")
    # ...
```

`ctx.selection` parses `satisfy` in the grammar of a statistic's `select`, and `reduce` evaluates the clauses with the core's own `mimic_bench.reduction.selection_mask` on the fields the core converted, so the thresholds are in the units a `select` threshold is in and no unit is re-derived. The statistic a spec declares for it, from the file's docstring:

From `bench/mimic-bench/specs/extensions/selection_fraction.py`:

```yaml
    - name: quiescent_fraction
      kind: selection_fraction
      satisfy: [{ratio: [StarFormationRate, StellarMass], below: 1.0e-11}]
      property: StellarMass          # optional, with bins: the binned property
      bins: {edges: [9.0, 9.5, 10.0, 10.5, 11.0]}   # in log10 of it
      snapshots: [63]                # exactly one when binned, one or more otherwise
      select: [{property: Type, in: [0]}]           # optional: the core's own selection
```

**The column transform.** A transform is registered under the name of the statistic kind it serves, and has one method, `columns(definition, reduction, target_columns)`. It returns one `Column` per target column, in order, built with `column_of` so each carries the target column's label, statistic, group, centre and snapshot with only `y` and `variance` attached; the core refuses an answer whose columns differ in number, order, label, statistic, group, centre or snapshot. `y` is the run's value (NaN where it has none) and `variance` its noise variance in output units squared, finite and non-negative wherever `y` is finite. `stored_floats` reads the stored lists back (a JSON null becomes NaN). A statistic whose kind has no column transform cannot be emulated: training refuses it, naming the statistic. A transform may also supply the optional `floored_columns` capability, which scores and consistency tests use; the shipped example does not.

From `bench/mimic-bench/specs/extensions/selection_fraction_columns.py`:

```python
class SelectionFractionColumns:
    """The fraction satisfying the clauses and its binomial variance, per column."""

    # The reduction is read back from JSON: arrays are lists, which stored_floats reads.
    def columns(self, definition, reduction, target_columns):
        count = len(target_columns)
        n = stored_floats(reduction["n"], count)
        satisfying = stored_floats(reduction["satisfying"], count)
        with np.errstate(invalid="ignore", divide="ignore"):
            fraction = np.where(n > 0, satisfying / n, np.nan)
            variance = fraction * (1.0 - fraction) / n
        # One column per target column, in order, each with only y and variance attached.
        return [
            column_of(column, y, var)
            for column, y, var in zip(target_columns, fraction, variance, strict=True)
        ]


def register(registry) -> None:
    """Register the column transform of ``selection_fraction``."""
    registry.register_column_transform(KIND_NAME, SelectionFractionColumns())
```

**Where the files live, and how a spec names them.** Each is a Python file inside the repository; the shipped pair are under `bench/mimic-bench/specs/extensions/`. A spec lists the kind's file and the transform's file under `extensions:` by path relative to the repository root (the shipped example lists the transform's file after the kind's, a convention its docstring states: `register_column_transform` does not check that the kind exists, so the code does not require the order), then declares a statistic with `kind: selection_fraction`. The kind's file registers only the kind, as the file-split rule requires.

**Identity, and what a change invalidates.**

- The **kind's file** enters the **reducer-set identity**. That identity hashes each statistic's definition (the core's name, kind, snapshots, `raw_units`, model-space edges and volume, with the kind's own `identity()` under `identity`) and the code the reduction runs: the bench's own reduction code by the frozen digests and reducer-set code version of `bench/mimic-bench/mimic_bench/code_versions.py`, and the SHA-256 of each extension file that registered a statistic kind the spec uses, as `extension:<path>`. Changing the kind's file, or a statistic's model-side definition, changes the reducer-set identity, so every stored reduction, every emulator trained on it and everything built on them is invalidated: `run` re-reduces kept output or re-runs, then refit the emulator and recompute the region ([What invalidates what](../bench/mimic-bench/README.md#what-invalidates-what)).
- The **transform's file** enters the **training identity** (and the scoring code's SHA-256), not the reducer-set identity: a change to a variance formula never forces a new Mimic run. Changing it invalidates the emulator trained on it: refit with `emulate` and recompute the region with its posterior, since `region`, `benchmark` and `rescore` refuse an emulator whose recorded training identity is not the one its training sets give now. A file that registers a transform and also a target function the fit uses enters the fit-definition identity too.

**The controls the shipped example carries.** Under `bench/mimic-bench/tests/`:

- `test_extensions.py` `TestOutsideKindReduction`: the kind's counts, worked out in the test, for a dimensionless property passed unconverted and for a mass converted to h-free `Msun`, a binned quiescent fraction after a `select` with its binomial columns and an empty bin (`test_a_binned_fraction_after_select_with_its_binomial_columns`), and, as refusals, a label neither converted nor listed and a kind whose `raw_units` lacks the label.
- `test_extensions.py` `TestIdentity`: the file's hash is in the identity and follows its bytes, an observation-side extension file is not hashed, every statistic carries the core's fields, and a kind that leaves its snapshots out of `identity()` is still keyed by them.
- `test_extensions.py` `TestLoader` and `TestRunCommand`: the kind loads with its keys validated by the kind, each bad file is refused, and the kind is reduced into the store through the `run` command.
- `test_training.py` `TestTransformContract` and `TestIdentity`: the core's checks of a transform's answer (a mismatched label is refused), and that editing `selection_fraction_columns.py` changes the training identity and not the reducer-set identity.

**Steps.** The test beside a step is the one that exercises it.

1. Write the kind class with the ten attributes, `parse` returning a frozen definition, in a file of its own (`TestLoader.test_the_outside_kind_loads_with_its_keys_validated_by_the_kind`).
2. Register only the kind in `register(registry)` (`TestLoader.test_a_file_registering_a_statistic_kind_and_another_component` shows a mixed file refused).
3. List in `raw_units` the labels `reduce` must receive unconverted (`TestOutsideKindReduction.test_mimics_dimensionless_label_is_passed_unconverted`, `test_a_kind_without_the_label_in_raw_units_is_refused_it`).
4. Return the model-side fields from `identity` (`TestIdentity.test_every_statistic_carries_the_core_fields_with_or_without_a_target`).
5. Write the column transform in a second file and register it under the kind's name (`test_training.py` `TestTransformContract`).
6. List the files under `extensions:` and declare a statistic of the kind (`TestRunCommand.test_the_outside_kind_is_reduced_into_the_store` for the kind's file alone; `test_training.py` `StoreCase` loads a spec that lists both files, and its `TestIdentity` class builds training data from it).
7. Edit each file and confirm which identity moves (`TestIdentity.test_the_extension_files_hash_is_in_the_identity_and_follows_its_bytes`; `test_training.py` `TestIdentity.test_a_transform_extension_file_changes_the_training_identity_only`).

### A target kind, with its target function

**What it is.** A statistic may name a `target`: what its values are compared with. The `target` block's `kind` names a registered **target kind**; without `kind` the single default one is used. Three are built in: `table`, the default, reads a table under `observations/`, `model_run` reads a stored run's values, and `analytic` compares a statistic with a **target function**, a callable an extension file registers. The worked example is the target function `double_schechter`, a double Schechter stellar mass function, and the `sham` spec that uses it. No shipped extension file registers a new target kind (the built-in `analytic` kind serves the example), so the target-kind contract below is quoted from the built-in `analytic` kind, which meets it; an extension that needs another kind registers one with `register_target_kind` against the same contract.

**The contract of a target kind.** It has the attributes `TARGET_KIND_ATTRIBUTES` names, and the registry refuses one whose `default` is not a boolean or that is a second default:

From `bench/mimic-bench/mimic_bench/extensions.py`:

```python
TARGET_KIND_ATTRIBUTES = ("name", "default", "provides", "parse", "model_coordinate", "observed")
"""The attributes a target kind must have (:class:`mimic_bench.component_contracts.TargetKind`)."""

ERROR_MODEL_ATTRIBUTES = ("name", "requires", "scales", "parse", "sigma")
"""The attributes an error model must have."""

COLUMN_TRANSFORM_ATTRIBUTES = ("columns",)
"""The attributes a column transform must have."""
```

`provides(target)` returns the capabilities the parsed target can hand an error model (`table_rows` or `table_objects`; none for an analytic target). `parse(entry, needs, definition, ctx)` validates the target block and returns a frozen parsed target with `table_columns`, `files` and `components`; `model_coordinate` gives the statistic's declared bin edges in model coordinates (the result enters the reducer-set identity as the statistic's model-space edges); `observed(target, target_columns, error_model)` returns, per target column, the value in the statistic's output space, its sigma from the error model, and the provenance, raising `ObservedError` for an input it cannot serve at all. Two capabilities are optional: `observed_rows` serves a held-back check, and a kind with a true `needs_spec` is called as `observed(target, target_columns, error_model, spec=spec)`, with the loaded calibration spec, for a target read from the spec's own run store. The built-in `analytic` kind, in part:

From `bench/mimic-bench/mimic_bench/target_kinds.py`:

```python
class Analytic:
    """The ``analytic`` target kind (see the module docstring)."""

    name = "analytic"
    default = False
    # ...
    def provides(self, target: AnalyticTarget) -> frozenset[str]:
        """None: an analytic target hands an error model no data."""
        return frozenset()

    def model_coordinate(
        self, target: AnalyticTarget, values: tuple[float, ...], ctx: CoordinateContext
    ) -> tuple[float, ...]:
        """The identity: an analytic target's edges are declared in model coordinates."""
        return tuple(float(value) for value in values)
```

**The contract of a target function.** It is a callable registered under a name with `register_target_function(name, function)`, which an analytic target names. It is called as `function(centres, snapshots, redshifts, **params)`: `centres` are the statistic's model-space column centres (a float64 array) or `None` for snapshot columns, `snapshots` and `redshifts` the statistic's, and `params` the target's declared parameters. It returns one value per column in the statistic's output space and must be pure. The built-in `analytic` kind refuses a function that does not give one number per column, as a broken component. The Protocol, its class docstring elided:

From `bench/mimic-bench/mimic_bench/component_contracts.py`:

```python
class TargetFunction(Protocol):
    # ...
    def __call__(
        self,
        centres: np.ndarray | None,
        snapshots: tuple[int, ...],
        redshifts: tuple[float, ...],
        **params: Any,
    ) -> Sequence[float]:
        """One target value per column, in the statistic's output space."""
```

**The shipped example.** The function's signature and its refusal of snapshot columns, from `double_schechter.py`:

From `bench/mimic-bench/specs/extensions/double_schechter.py`:

```python
def double_schechter(
    centres,
    snapshots,
    redshifts,
    *,
    log_mstar: float,
    phi1: float,
    alpha1: float,
    phi2: float,
    alpha2: float,
    h_obs: float,
    h_sim: float,
) -> np.ndarray:
    # ...
    if centres is None:
        raise ValueError("double_schechter: serves binned statistics only (centres is None)")
# ...
def register(registry) -> None:
    """Register the target function :func:`double_schechter`."""
    registry.register_target_function(FUNCTION_NAME, double_schechter)
```

and the target block of the `sham` spec that names it, with the whole-box and statistic keys elided:

From `bench/mimic-bench/specs/sham-calibration.yaml`:

```yaml
statistics:
  - name: smf_z0
    kind: mass_function
    property: StellarMass
    # ...
    target:
      kind: analytic
      function: double_schechter
      # The template's coefficients (the published values), h_obs = ShamTargetHubble's template
      # value and h_sim = the simulation's hubble_h; the function converts the coefficients to
      # h_sim as models/sham/README.md states.
      params:
        log_mstar: 10.66
        phi1: 3.96e-3
        alpha1: -0.35
        phi2: 0.79e-3
        alpha2: -1.47
        h_obs: 0.7
        h_sim: 0.6774
      label: "Baldry et al. (2012) GAMA z < 0.06 double Schechter stellar mass function, per dex"
      note: "sham's template coefficients at h_obs 0.7, converted to micro-Uchuu's h 0.6774"
```

The function takes its h convention as parameters (`h_obs`, `h_sim`), so the convention is written in the spec and recorded in the target's provenance, never assumed in the function.

**Where the file lives, and how a spec names it.** The function's file is `bench/mimic-bench/specs/extensions/double_schechter.py`, listed under the spec's `extensions:` (the quoted lines above), and the statistic's `target:` block gives `kind: analytic`, `function: double_schechter`, its `params`, a `label` and a `note`. A target kind is named by `kind:` in the same block.

**Identity, and what a change invalidates.** A target kind, a target function and an error model belong to the **fit-definition identity**, which hashes the loaded fit definition, each masked column's observed value, sigma and provenance, the SHA-256 of each table and sidecar read, and the fit code: `fit_definition.py`, `target_kinds.py`, `error_models.py` and `component_contracts.py` by the frozen digests and fit code version of `code_versions.py` (an edit to one of them enters the code mapping only through a version bump, which its bump rule asks for when the edit changes an observed value or sigma; the changed values enter the identity directly as well), and the SHA-256 of each extension file that registered a target kind, target function or error model the fit uses. Changing the function's file therefore changes the fit-definition identity, which invalidates its regions and benchmarks; recompute the region, and a benchmark refuses a region of another fit-definition identity. No new run is needed, because none of these is in the reducer-set identity. The one exception is a target kind's `model_coordinate`: its result enters the reducer-set identity as the statistic's model-space edges, so a change that moves the edges shows there although target-kind code is not hashed.

**The controls the shipped example carries.**

- `test_second_packages.py` `TestDoubleSchechter`: the h conversion for micro-Uchuu (`test_the_readme_conversion_for_micro_uchuu`), values at three masses worked by hand with 40-digit arithmetic (`test_hand_worked_values_at_three_masses`), as the known-bad a wrong `h_sim`, which moves every value (`test_a_wrong_h_sim_gives_a_different_value`), and the function's signature and refusals (`test_the_contracts_signature_and_its_refusals`).
- `test_second_packages.py` `TestShamSpec`: the shipped `sham` spec and fit load as they state, the analytic target states its h convention, and the fit's observed values are the function's values.
- `test_target_kinds.py` `TestAnalyticTarget`: a constant function observed (`test_known_good_constant_fraction_observed`), the centres and redshifts reaching the function, and as known-bad an unregistered function, bad parameters and keys, a table error model on an analytic target, and a function giving the wrong number of values (`test_known_bad_a_function_giving_the_wrong_count_is_a_broken_component`).

**Steps.**

1. Write the function with the contract's signature (`TestDoubleSchechter.test_the_contracts_signature_and_its_refusals`), pure, taking its conventions as parameters.
2. Check it against values worked by hand and against a wrong convention (`TestDoubleSchechter.test_hand_worked_values_at_three_masses`, `test_a_wrong_h_sim_gives_a_different_value`).
3. Register it with `register_target_function` in an extension file that registers no statistic kind (the file-split rule; the test file `bench/mimic-bench/tests/extensions/constant_fraction.py` registers `constant_fraction` alone) (`TestAnalyticTarget.test_known_good_constant_fraction_observed` drives a registered function through the `analytic` kind).
4. List the file under `extensions:` and give the statistic an `analytic` target naming the function (`TestShamSpec.test_the_analytic_target_states_its_h_convention`).
5. Declare the statistic's edges in model coordinates (`TestAnalyticTarget.test_model_coordinate_is_the_identity`), and name an error model the target can serve: an analytic target provides no table data, so any error model with an empty `requires` and a `scales` pair that matches can serve it (`TestOutsideErrorModel.test_known_good_it_serves_an_analytic_target`); among the built-ins only `assumed` does (`TestAnalyticTarget.test_known_bad_a_table_error_model_is_refused_by_capability`).
6. Writing a new target kind, rather than a function for the `analytic` one, has no shipped extension to copy; `test_extensions.py` `TestLoader.test_an_exception_in_a_target_kinds_parse_is_an_extension_error` exercises only a target kind that fails.

### An error model

**What it is.** An error model gives each column of a statistic its sigma, from what a target hands it. A fit definition names one per statistic (`error_model: {kind: <name>, ...}`). The built-in models are `table_linear`, `table_log`, `table_log_asymmetric`, `table_sum`, `bootstrap_median`, `assumed` and `column_sigmas` (the manual's [Fit and check definitions](../bench/mimic-bench/README.md#fit-and-check-definitions) table lists their keys). The worked example is `assumed`, the simplest: a declared sigma in the output space, the same for every column, labelled assumed in every report.

**The contract.** It has the attributes `ERROR_MODEL_ATTRIBUTES` names (quoted above): `name`; `requires`, a frozenset of the capabilities it needs a target to provide (empty for a model that reads no table); `scales`, the `(table scale, output scale)` pairs it supports; `parse(entry, target, ctx)`, which validates the fit definition's `error_model` block for one statistic and returns a frozen parsed model with `table_scale` and `provenance` (its `ctx`, an `ErrorModelParseContext`, refuses naming the fit file and the dotted key, resolves a table column the target declares by name with `column` or by role with `role`, and carries the statistic's `output_scale` and `column_labels`, the labels of every target column of the statistic, masked or not); and `sigma(model, data, target_columns)`, which returns one sigma per target column in the statistic's output space (NaN where it cannot give one; `ObservedError` for an input it must not use). The core decides compatibility from these attributes only: a model whose `requires` the target does not provide is refused, and so is one whose table scale, paired with the statistic's output scale, is not in its `scales`. A model must resolve by `ctx.column` every table column it makes its sigma from, and the core refuses a model whose `table_scale` is not their one scale. The core also checks every `sigma` answer: the data it is handed must hold exactly the capabilities it requires, and the answer must be one number per target column. The Protocol, its docstrings elided:

From `bench/mimic-bench/mimic_bench/component_contracts.py`:

```python
class ErrorModel(Protocol):
    # ...
    name: str
    requires: frozenset[str]
    scales: frozenset[tuple[str | None, str]]

    def parse(self, entry: Mapping[str, Any], target: Any, ctx: ErrorModelParseContext) -> Any:
        # ...
    def sigma(
        self, model: Any, data: Mapping[str, Any], target_columns: tuple[TargetColumn, ...]
    ) -> np.ndarray:
        # ...
```

**The shipped example.** The built-in `assumed`, quoted from `error_models.py`, with its registration:

From `bench/mimic-bench/mimic_bench/error_models.py`:

```python
class Assumed:
    """``assumed`` (see the module docstring)."""

    name = "assumed"
    requires = frozenset()
    scales = frozenset(
        (table, output) for table in (None, *TABLE_SCALES) for output in VALUE_SCALES
    )

    def parse(
        self, entry: Mapping[str, Any], target: Any, ctx: ErrorModelParseContext
    ) -> AssumedModel:
        ctx.check_keys(entry, ("sigma", "label"))
        sigma = ctx.number(entry["sigma"], "sigma")
        if sigma <= 0:
            ctx.refuse("sigma", f"must be positive, found {sigma!r}")
        label = ctx.one_line(entry["label"], "label")
        return AssumedModel(
            sigma=sigma,
            label=label,
            table_scale=None,
            provenance={"assumed": True, "sigma": sigma, "label": label},
        )

    def sigma(
        self,
        model: AssumedModel,
        data: Mapping[str, Any],
        target_columns: tuple[TargetColumn, ...],
    ) -> np.ndarray:
        return np.full(len(target_columns), model.sigma)
# ...
def register(registry: Registry) -> None:
    """Register the built-in error models."""
    for model in ERROR_MODELS:
        registry.register_error_model(model)
```

**Where the file lives, and how a spec names it.** The built-in models are in `bench/mimic-bench/mimic_bench/error_models.py`, registered by `builtin_components.py`; a model of your own goes in an extension file that registers nothing of the statistic-kind side, listed under the spec's `extensions:`. The fit definition (not the calibration spec) names it, by `kind`, with the model's own keys:

From `bench/mimic-bench/specs/sham-fit.yaml`:

```yaml
  - name: smf_z0
    weight: 1
    sigma_disc: 0
    error_model:
      kind: assumed
      sigma: 0.1
      label: "assumed 0.1 dex on the analytic target (second-package check: no error is claimed)"
```

**Identity, and what a change invalidates.** An error model belongs to the fit-definition identity: the identity records each masked column's observed value, sigma and provenance, the model's parsed `provenance` included, and hashes each extension file that registered an error model the fit uses (a built-in model is covered by the fit code version of `code_versions.py`, which a behavioural edit to `error_models.py` bumps). Changing the model, or its keys in the fit definition, invalidates the fit-definition identity: recompute the region; a benchmark refuses a region of another fit-definition identity. No new run is needed.

**The controls the shipped example carries.** Each built-in model has a test class under `bench/mimic-bench/tests/test_error_models.py` with `test_known_good_*` and `test_known_bad_*` methods: `TestTableLinear`, `TestTableLog`, `TestTableLogAsymmetric`, `TestTableSum`, `TestBootstrapMedian` and `TestAssumed`. For `assumed`, the known-good case is sigma 0.2 at each of three bins labelled assumed in the provenance (`test_known_good_the_same_sigma_with_its_label`), and the known-bad cases are no label, a sigma of 0 and an empty label (`test_known_bad_no_label_or_no_positive_sigma`). `TestOutsideErrorModel` is the control for a model an extension file registers with no edit to the core: it serves an analytic target and its file enters the fit identity (`test_known_good_it_serves_an_analytic_target`), its `scales` decide compatibility (`test_known_bad_its_scales_decide_compatibility`), a misreported table scale is refused (`test_known_bad_a_misreported_table_scale_is_refused`), and a sigma of the wrong length is refused as a broken component (`test_known_bad_a_sigma_of_the_wrong_length_is_a_broken_component`).

**Steps.**

1. Write the class with `name`, `requires`, `scales`, `parse` and `sigma` (`TestOutsideErrorModel.test_known_good_it_serves_an_analytic_target`).
2. Declare `scales` for every `(table scale, output scale)` pair it serves and no other (`TestOutsideErrorModel.test_known_bad_its_scales_decide_compatibility`).
3. In `parse`, resolve each table column it reads with `ctx.column` and report the scale those columns share (`TestOutsideErrorModel.test_known_bad_a_misreported_table_scale_is_refused`).
4. Return one sigma per target column (`TestOutsideErrorModel.test_known_bad_a_sigma_of_the_wrong_length_is_a_broken_component`).
5. Register it with `register_error_model` in an extension file, list the file under `extensions:` and name it in a fit definition (`TestOutsideErrorModel.test_known_good_it_serves_an_analytic_target` does both through a test-local file).

### A new model package

**What it is.** A package under `models/<model>/` (see [Adding a New Model Package](#adding-a-new-model-package)) that the bench can calibrate. Beyond the package itself it needs three things: a `models/<model>/parameter_ranges.yaml`, a calibration spec and a fit definition. The worked examples are the shipped `sage26` and `sham` packages: their ranges files (`models/sage26/parameter_ranges.yaml`, `models/sham/parameter_ranges.yaml`), specs (`bench/mimic-bench/specs/sage26-calibration.yaml`, `sham-calibration.yaml`) and fit definitions (`sage26-fit-core.yaml`, `sham-fit.yaml`). Each says in its header that no result from it is quoted, and the specs, the fit definitions and the `sham` ranges file are checks of the bench, not calibrations.

**The contract.**

- **`parameter_ranges.yaml`** is a mapping with one key, `parameters`, a list of entries each holding exactly the keys `name`, `description`, `range`, `scale`, `searched` and `reason`, in that order. `name` is a key under the run-file template's `modules.parameters`; there is no separate default key, and each default is the template's value, which must lie inside its closed range. The reader (`mimic_bench.metadata`) refuses a missing or extra key, keys out of order, a name the template does not carry, a repeated name, a bad range or scale, a non-boolean `searched` and an empty `description` or `reason`, each as a `MetadataError`.

From `models/sham/parameter_ranges.yaml`:

```yaml
parameters:

  - name: ShamTargetLogMstar
    description: Schechter mass log10 Ms, in log10(Msun) at the published fit's h
    range: [10.36, 10.96]
    scale: linear
    searched: true
    reason: >-
      second-package and modularity check: a target coefficient, +-0.3 about the
      published value
```

- **The calibration spec** has the top-level keys `model`, `simulation`, `template`, `box`, `substeps`, `parameters`, `inert_control`, `switches`, `extensions`, `statistics`, `design` and `store`, all required except `substeps`, `switches` and `extensions`. A package that does not vary `SubSteps` either **leaves `substeps` out**, so `SubSteps` is held at the template's value (the template must carry it as a positive integer written in ASCII digits) and the design has no SubSteps column, or declares `substeps: {fixed: N}`, which holds it at N in a constant SubSteps column of the design. A package with no switches **leaves `switches` out**, and every template parameter the ranges do not list is held at the template's value. The loaded `CalibrationSpec`'s `held_fixed` attribute (not a key of the YAML file) records unsearched `modules.parameters` values, `SubSteps` when the spec omits `substeps`, and the template's declared timestep and rate-integration settings, each with the reason it is held; a fixed `SubSteps` is a design column. The `sham` and `sage26` specs leave out `substeps` and declare their `switches`:

From `bench/mimic-bench/specs/sham-calibration.yaml`:

```yaml
model: sham
simulation: micro-uchuu-horizontal
template: models/sham/input/sham_micro-uchuu-horizontal.yaml
# ...
box:
  first_file: 0
  last_file: 3
# ...
# No substeps: SubSteps is held at the template's value (1).
# ...
parameters:
  from_metadata: true
  overrides: []
# ...
switches:
  ShamStellarMassProperty: vpeak
```

- **The fit definition** has three required keys: `name`, `statistics` (each with `weight`, `sigma_disc`, an `error_model` and a `mask`) and `implausibility_cut`. The loader refuses a statistic with no target or held back, a masked column whose target value or sigma is not finite, and an error model the statistic's target cannot serve.

From `bench/mimic-bench/specs/sham-fit.yaml`:

```yaml
name: sham-fit

statistics:
# ...
implausibility_cut: 3
```

**Where the files live, and how a spec names them.** The ranges file is `models/<model>/parameter_ranges.yaml`; the spec names the package with `model:` and `simulation:`, and the template with `template:` (a path relative to the repository root, which must name that model and simulation). The shipped specs and fit definitions are under `bench/mimic-bench/specs/`, and the commands take them with `--spec` and `--fit`. A statistic kind or target function the package needs goes in an extension file the spec lists under `extensions:`, as the `sham` spec does for `double_schechter`.

**Identity, and what a change invalidates.** Per the manual's [What invalidates what](../bench/mimic-bench/README.md#what-invalidates-what): a change to the template, a switch or a held parameter changes every run key (the run file's SHA-256 is in it), so it needs new runs; a change to the fit definition changes the fit-definition identity, so recompute the region. A change to `parameter_ranges.yaml` is not a row of the manual's table; as the code behaves, it depends on the entry. The design holds the searched parameters, the inert control and `SubSteps` whenever the spec has a `substeps` entry (`sobol_columns` in `design.py`): a range gives the drawn, unit and value columns, a fixed value gives the value column, and with no `substeps` entry `SubSteps` stays at the template's value and has no column. The Sobol seed depends on no range. So a changed range or scale of a **searched** entry changes the design's cells, and a stored design set is then refused (a spec's own set by the comparison of the stored design with the rebuilt one, in `stored_design` and on the `run` path in `store.py`; a proposed set by `_check_proposed_rows`), so a new design and new runs are needed; changing an entry's `searched` flag changes which columns the design has. A **held** entry's range or scale is outside the design and invalidates nothing stored: a held parameter's value comes from the template, so it changes a run file only if the template changes (the template row above). `test_store.py` `TestProposedSets.test_known_bad_a_spec_whose_range_changed_refuses_the_stored_set` stores a proposed set, changes the range through the spec's `parameters.overrides`, and checks that `stored_design` refuses the set and the command exits 1 with no run; it covers the proposed set, not the spec's own set.

**The controls the shipped examples carry.** Under `bench/mimic-bench/tests/`:

- `test_second_packages.py` `TestSage26Ranges` and `TestShamRanges`: the ranges are the interval parameters and nothing else, held entries carry the stated reason, and a switch with a range is refused (`TestSage26Ranges.test_a_switch_with_a_range_is_refused`).
- `test_second_packages.py` `TestSage26Spec` and `TestShamSpec`: what is run, the searched and held parameters and switches, the small design and no default store, and the marking that no result is quoted.
- `test_metadata.py` `TestReadParameterRanges`: the reader accepts a known-good file and refuses, one test each, every malformed form listed above.
- `test_calibration_spec.py` `TestOptionalSubstepsAndSwitches`: a spec without `substeps` or `switches` holds the template's values and lists them (`test_without_either_the_template_values_are_held_and_listed`).
- `test_second_packages.py` `TestSage26RunEndToEnd`: the `run` command, against a fake Mimic, on the `sage26` spec with its design replaced by a four-row set, stores a verified reduction of every statistic for each of those four runs.

**Steps.**

1. Write `models/<model>/parameter_ranges.yaml` (`test_metadata.py` `TestReadParameterRanges.test_known_good_fixture_gives_the_written_out_records`; for a shipped package, `TestSage26Ranges` and `TestShamRanges`).
2. Write the calibration spec, leaving out `substeps` and `switches` if the package has none (`test_calibration_spec.py` `TestOptionalSubstepsAndSwitches.test_without_either_the_template_values_are_held_and_listed`; for the shipped specs, `TestSage26Spec.test_sage26_uses_the_full_mini_millennium_box_and_holds_substeps_at_ten` and `TestShamSpec.test_sham_uses_the_full_horizontal_box_and_double_schechter_extension`).
3. If the package needs a statistic kind, a target function or an error model, write it as an extension file and list it under `extensions:` (the parts above).
4. Write the fit definition for the spec (`TestShamSpec.test_the_fit_uses_an_assumed_error_and_the_functions_values`; `TestSage26Spec.test_the_fit_is_sage16s_restated`).
5. Run the commands the manual describes. Only the `run` command is exercised on a shipped spec by a test in `test_second_packages.py`, for `sage26` with its design replaced by a four-row set, against a fake Mimic (`TestSage26RunEndToEnd.test_run_reduces_every_statistic_of_every_row`); that file's other tests load the specs and fit definitions and do not run `emulate`, `region` or `benchmark` on them.

---

## Processing Modes and Phases

### Processing Modes

| YAML mode | C enum | Module receives | Use for |
| --- | --- | --- | --- |
| `process_full_halo` | `PROCESSING_MODE_FULL_HALO` | Entire FoF workspace, `ngal >= 1` | Calculations needing central plus satellites; event producers |
| `process_per_event` | `PROCESSING_MODE_PER_EVENT` | One event target, `ngal = 1`, `ctx->active_event != NULL` | Physics triggered by emitted events |
| `process_by_galaxy` | `PROCESSING_MODE_BY_GALAXY` | One galaxy, `ngal = 1` | Local per-galaxy physics and time integration |
| `process_snapshot` | `PROCESSING_MODE_SNAPSHOT` | Borrowed whole-snapshot population through `process_snapshot` | Snapshot-wide calculations; see [Snapshot Callback Contract](#snapshot-callback-contract) |
| `process_rates` | `PROCESSING_MODE_RATES` | One read-only galaxy at a trial state, through `rates`; returns coefficients | Conservative transfers between reservoirs integrated together by the core; see [Rate Callback Contract](#rate-callback-contract) |

`process_full_halo`, `process_per_event` and `process_by_galaxy` form the FoF callback family (`process`); `process_snapshot` is the snapshot family (`process_snapshot`); `process_rates` is the rate family (`rates`). Each mode belongs to exactly one family, defined once in the C table in `src/core/processing_modes.c` (a `_Static_assert` makes an enumerator without an entry a compile error) and mirrored by `scripts/module_modes.py` for the generator and validator. A module may declare `process_snapshot` or `process_rates` alone or alongside FoF modes. Each phase accepts the modes of one family: the discrete phases (`pre_timestep`, `post_timestep` and every `modules.phases` entry that is not the rate phase) accept only FoF modes, `modules.post_snapshot` accepts only `process_snapshot`, and the rate phase accepts only `process_rates`. The run-file parser maps mode names through the same table (`processing_mode_from_string()`) and rejects, in every phase, an entry mapping that names more than one module, and `module_system_init()` checks each entry's mode against its phase's family through the table, and against the module's supported modes and callbacks, before any `init()` runs.

**Rate phase rules.** A phase under `modules.phases` whose entries are all `process_rates` is the rate phase; every other phase is discrete. A phase is one or the other, a run file configures at most one rate phase, and the rate phase is always a named substep phase. At startup, before any `init()`, the run is refused, naming the phase and the module, key or totals, for: a phase that mixes `process_rates` with another mode; `process_rates` in `pre_timestep`, `post_timestep` or `post_snapshot`; a second rate phase; a module listed twice in the rate phase; a slaved source whose master transfer belongs to a module not configured in the rate phase; a dependency cycle among the conserved totals of the configured rate modules (a slaved source makes its recipient's total depend on its master donor's total, a tracer's total on its parent's); a configured transfer whose ends the generated reservoir table does not hold as the kinds its declaration allows, or a module that observes one transfer into one property twice, so stale generated metadata cannot run; and a `modules.rate_integration` section with no rate phase, with an unknown or non-scalar key, or with an out-of-range value (see the [User Guide](USER-GUIDE.md#run-file-structure) for the keys). With a rate phase and no section, the defaults apply. `rate_integration` is a reserved key under `modules:` and cannot name a phase.

Choose the narrowest mode that gives the module the context it needs. A module that only modifies one galaxy at a time should usually use `process_by_galaxy`. A module that redistributes reservoirs across a FoF group or emits merger events should use `process_full_halo`. A module whose physics is a set of continuous, conservative exchanges between reservoirs (cooling, star formation, reheating, stripping), and whose result should not depend on which module is listed first, can declare them and use `process_rates`; a discrete jump (a merger, a destruction) stays in a discrete mode. `process_full_halo` is also the only mode that may create galaxy records: a created record joins the FoF workspace when the creating callback returns, so the modules after it, the by-galaxy passes of the same phase and every later phase and substep receive it as an ordinary row (see the [Record Creation Contract](#record-creation-contract)). A module cannot tell its dispatch mode from `ModuleContext`, so a module that creates must be configured as `process_full_halo`; configured as `process_by_galaxy` or `process_per_event` it fails at its first creation call. By-galaxy, per-event and snapshot callbacks cannot create.

### Phase Order

For each snapshot interval:

```text
pre_timestep
for each substep:
  each modules.phases entry in declared order
post_timestep
```

Under the horizontal driver, once every FoF group of a snapshot has run that sequence, each `modules.post_snapshot` entry runs once over the snapshot population (each task's own part under MPI), in YAML order. `for_each_phase()` visits the phases in this order, and visits `post_snapshot` only when it has entries, so pipeline collection, validation, event-contract enumeration and the HDF5 `EnabledModules` rows of a run without snapshot modules exclude the empty snapshot phase.

Inside a discrete phase:

1. All `process_full_halo` modules run in YAML order.
2. Events emitted by full-halo modules are dispatched immediately to matching `process_per_event` consumers in YAML order.
3. All `process_by_galaxy` modules run in galaxy-major order: for each galaxy, each by-galaxy module runs in YAML order.

That means mode grouping takes precedence over raw YAML line position. If a by-galaxy module appears before a full-halo module in the same phase, it still runs after full-halo/event work.

Inside the rate phase there is one step instead: the substep's rate segment, in which every component of the workspace is gathered, integrated across the substep by the core and written back (see the [Rate Callback Contract](#rate-callback-contract)). It runs inside the same event-dispatch window as a discrete phase, but emission is refused for a rate callback, and the order of the modules in the run file has no effect on the result. The phases themselves still run in the order listed, so the position of the rate phase among the substep phases is a scientific choice, and a discrete phase that changes a conserved quantity before or after it does so between segments.

Each phase's dispatch lists are fixed at startup: once every module's `init()` has succeeded, `module_system_init()` splits each non-empty FoF phase's entries into its full-halo, per-event, by-galaxy and rate lists, in YAML order (the rate list is non-empty only in the rate phase), and `execute_phase()` walks those lists, so the phase configuration must not change between `module_system_init()` and `module_system_cleanup()`. The split must cover every entry of the phase: an entry no list takes is a fatal core error rather than a module silently dropped.

**The discrete-phase ledger.** Only when a rate phase is configured, the core also guards the conserved totals across the discrete phases. Before and after each dispatch unit of every other FoF-workspace phase (`pre_timestep`, each discrete substep phase and `post_timestep`) it sums each conserved total over the workspace's active rows; a unit is one full-halo module's call together with the per-event consumers its events trigger (and the commit of the records it created), or the phase's by-galaxy pass as a whole (that pass is galaxy-major, so its modules cannot be separated without a sum per call). `src/core/module_registry.h` ("Discrete-phase ledger") is the normative statement. A total left not finite by a unit is fatal whatever `changes_totals` declares, and so is a total that enters the phase's first unit not finite (a value left by initialisation, by a phase outside the ledger or by a `post_snapshot` module), reported as having entered it. A total changes when `|after − before|` exceeds `max(8u (n_F + 2), 2^-40) S_F` (`u = 2^-53`, `n_F` the larger of the total's entry counts before and after, `S_F` the larger of its sums of magnitudes), so a change smaller than about 1e-12 of a total's magnitude within one unit is not detected: the floor keeps a conservative module's own rounding over many exchanges in one unit from reading as a change. A change is fatal, naming the phase, the module and the total, unless it was declared. A module declares the totals its discrete callbacks may change with a `changes_totals: [<total>, ...]` key beside `supported_processing_modes` in `module_info.yaml`: a full-halo unit is excused by a declaration from that full-halo module or from a per-event module configured in the phase that subscribes to an event it emits; the by-galaxy pass is excused by a declaration from any by-galaxy module configured in the phase. A declared change is counted per total in the step statistics. Attribution is per unit, never finer: among the by-galaxy modules of one phase, and between a producer and the consumers subscribed to its events, one declaration covers the whole unit, so the ledger cannot say which of them changed the total, and the module a message names is the full-halo module whose unit made the change, not necessarily the one that wrote the value. With no rate phase no sum is computed and the hook is not entered.

The ledger covers the FoF-workspace phases only. A `post_snapshot` module that writes a reservoir does so outside the ledger: nothing checks its change to a conserved total, and `changes_totals` is refused on a module that advertises only `process_snapshot`, so such a module has no way to declare it.

Phase selection guide:

| Phase | Runs | Typical use |
| --- | --- | --- |
| `pre_timestep` | Once before substeps | Setup, reionization, infall budgets, merger clock setup |
| `modules.phases.<name>` | Each substep, in YAML order | Named physical stages such as `galaxy_physics` or `satellite_mergers`; at most one of them may be the rate phase |
| `post_timestep` | Once after substeps | Finalization and accumulator conversion |
| `post_snapshot` | Once per snapshot, after every FoF group (horizontal driver only) | `process_snapshot` modules needing the whole snapshot population |

### Accessing the Central Galaxy

`ctx->central_galaxy` points to the Type 0 central for the current FoF workspace and is available during module execution.

```c
struct Halo *central = ctx->central_galaxy;
double central_vvir = central->Vvir;
double central_hot_gas = central->galaxy->HotGas;
```

Use this when a satellite calculation depends on the central potential or when a module moves material to the central reservoir. Do not assume every entry in the `halos` array is valid for processing; check `halos[i].galaxy != NULL` and any relevant `Type` constraints.

For the full context field reference, see [ModuleContext Fields](#modulecontext-fields).

---

## Events

Events connect a `process_full_halo` producer to one or more `process_per_event` consumers in the same phase. Use them when a full-halo module detects a discrete event, such as a merger, and downstream modules need to respond immediately to the event target. Event contracts belong in each directory module's `module_info.yaml`, alongside supported modes and dependencies; see [Module Metadata Schema](#module-metadata-schema) for the full metadata field list.

Producer `module_info.yaml`:

```yaml
module:
  name: my_merge_producer
  supported_processing_modes: [process_full_halo]
  events:
    emits:
      - name: merger
        description: "value0=mass_ratio, value1=source_dt"
```

Consumer `module_info.yaml`:

```yaml
module:
  name: my_consumer
  supported_processing_modes: [process_per_event]
  events:
    consumes:
      - producer: my_merge_producer
        event: merger
```

Producer code:

```c
#include "module_system/generated/event_contracts.h"

if (module_emit_event(ctx, MY_MERGE_PRODUCER_EVENT_MERGER,
                      satellite_idx, central_idx,
                      mass_ratio, source_dt) != 0) {
    ERROR_LOG("Failed to emit merger event");
    return -1;
}
```

Consumer code:

```c
int my_consumer_process(struct ModuleContext *ctx, struct Halo *halos, int ngal)
{
    if (ctx->active_event == NULL || ngal != 1) {
        ERROR_LOG("my_consumer needs an active event and ngal == 1, got ngal=%d", ngal);
        return -1;
    }

    double mass_ratio = ctx->active_event->value0;
    apply_event_physics(&halos[0], mass_ratio);
    return 0;
}
```

Configuration:

```yaml
modules:
  phases:
    satellite_mergers:
      - my_merge_producer: process_full_halo
      - my_consumer: process_per_event
```

Rules:

- Only `process_full_halo` modules can emit events.
- Consumers must declare `events.consumes` in their module metadata.
- The producer must be configured in the same phase as the consumer.
- Events are dispatched immediately when emitted.
- Consumer YAML order controls the order of consumers subscribed to the same event.
- HDF5 output records resolved event contracts under `RunProperties/EventContracts`.

---

## Parameters

Module parameters live under `modules.parameters` in the input YAML:

```yaml
modules:
  parameters:
    MyEfficiency: 0.5
    MyMode: 1
    MyTablePath: ./tables/
```

A module should:

1. List required parameters in `module_info.yaml`.
2. Load parameters in `init()`.
3. Validate physical ranges locally.
4. Store validated values in module-private static variables.

Parameters belong to the model package that declares them: `hod_populate`'s ten `HOD*` parameters and the `Sham*` parameters of the `sham` modules are listed in their `module_info.yaml` and set in the run file, and nothing in the core knows them. A parameter that needs a unit conversion uses the `*_INTERNAL` loaders and a model-local `parameter_units.yaml`; the `hod` and `sham` packages use no such loader and ship none. A module that creates records takes its draw parameters, such as the HOD's seed, from here too, so a run file fully determines the created rows.

```c
#include "module_system/parameter_helpers.h"

static double my_efficiency;
static int my_mode;
static char my_table_path[MAX_STRING_LEN];

int my_module_init(void)
{
    LOAD_AND_VALIDATE_RANGE_INCLUSIVE("MyEfficiency", my_efficiency,
                                      0.0, 1.0, "efficiency");
    LOAD_AND_VALIDATE_OPTION("MyMode", my_mode, 3, "mode selector");
    LOAD_PARAM_STRING("MyTablePath", my_table_path, MAX_STRING_LEN);
    return 0;
}
```

There are no core defaults for module parameters. Missing required parameters fail during module initialization. The converse is enforced too: once every configured module's `init()` has run, `main()` calls `module_system_refuse_unread_parameters()`, which refuses any `modules.parameters` key that no lookup (`model_get_*()` or `model_has_param()`) reached. So read every parameter in `init()`, read an optional one behind `model_has_param()` (which counts as a read), and give a test run file only the keys its configured modules read. Tests that call `module_system_init()` directly do not run the check. The refusal names each unread key with its value. The parser closes the two ways a key could escape it: a key repeated in any mapping of the run file (a second `parameters:` under `modules:` among them, refused at load by `refuse_repeated_keys()` in `src/core/read_parameter_file.c`, naming the key, the mapping and the file) and a non-scalar `modules.parameters` key or value are fatal.

Parameter helper definitions live in `src/module_system/parameter_helpers.h`. The reference table is in [Parameter Loading Macros](#parameter-loading-macros).

---

## Property System

Properties are generated from YAML metadata and then accessed as normal C struct fields. Core and simulation halo properties together define the merger-tree fields that Mimic uses to build workspaces; model properties define the galaxy state that physics modules evolve.

| Property type | Metadata file | Typical owner |
| --- | --- | --- |
| Core halo properties | `src/core/core_properties.yaml` | Minimum halo-tracking state Mimic requires to run |
| Simulation halo properties | `simulations/<SIMULATION>/halo_properties.yaml` | Catalog-specific merger-tree fields such as positions, velocities, spins, and IDs |
| Galaxy/model properties | `models/<MODEL>/model_properties.yaml` | Selected model-set physics modules |

Workflow for adding a galaxy property:

1. Add a metadata entry to `models/<MODEL>/model_properties.yaml`.
2. Run `make generate` for the default package pair, or add `MODEL=<name> SIMULATION=<name>` for a non-default pair.
3. Rebuild.
4. Use the generated field in modules.
5. Add or update tests that validate initialization, reset behavior, output behavior, and physics use.

Example galaxy property:

```yaml
- name: MyNewProperty
  type: float
  units: "1e10 Msun/h"
  description: "Short physical meaning"
  output: true
  init_source: default
  init_value: 0.0
  output_source: galaxy_property
  range: [0.0, 100000.0]
  sentinels: [0.0]
```

Use it in a module:

```c
float current = gal->MyNewProperty;
gal->MyNewProperty = current + delta;
```

### Transport Properties

Inter-module scratch fields are simply `output: false` with `init_repeat: true`: not written to output, and reset once per snapshot, after inheritance, so a stale value never leaks from one snapshot's galaxy into the next; within a snapshot the producing module overwrites the field each substep before its consumers read it. There is no dedicated `role` key — that combination *is* the transport contract. Record the producer and consumer modules in the optional free-text `notes` field (purely documentary; the generator ignores it).

```yaml
- name: CoolingGas
  type: float
  units: "1e10 Msun/h"
  description: "Gas mass cooling from hot to cold this substep"
  notes: "Transport scratch buffer: written by sage_calculate_cooling_budget;
    consumed by sage_apply_cooling."
  output: false
  init_source: default
  init_value: 0.0
  init_repeat: true
  range: [0.0, 100000.0]
  sentinels: [0.0]
```

### Per-Snapshot Array Properties

A galaxy property declared with `type: float_per_snapshot` or `type: double_per_snapshot` holds one `float` or `double` per snapshot of the simulation package the build serves, inline in the galaxy record:

```yaml
- name: MyHistory
  type: float_per_snapshot
  units: dimensionless
  description: "Value recorded at each snapshot"
  output: true
  init_source: default
  init_value: 0.0
```

- **Length.** The length `N` is resolved when the code is generated: the number of entries in the compiled simulation package's snapshot list, `input.snapshot_list_file` in `simulations/<SIMULATION>/simulation_info.yaml`, counted as `read_snap_list()` counts them (a blank line, or one whose first non-blank character is `#`, is not an entry), and between 1 and `ABSOLUTEMAXSNAPS`. The Millennium packages give 64, the Uchuu packages 50 and the Shin-Uchuu packages 70. A run file's override of `input.snapshot_list_file` never sets it, and neither does `output.snapshot_list`, which selects the snapshots written. The generated `property_defs.h` defines it as `MIMIC_SNAPSHOT_ARRAY_LENGTH`, only in a build that declares a per-snapshot property.
- **The record depends on SIMULATION as well as MODEL.** With a per-snapshot property the layout of the galaxy record (`struct GalaxyData` and `struct HaloOutput`) depends on the simulation package as well as the model package, because `N` comes from the simulation's snapshot list. Changing `SIMULATION`, or the entry count of that package's snapshot list, changes the generated code, and `make check-generated` then reports a stale build until `make generate` is run with the same `MODEL=` and `SIMULATION=`.
- **Access.** The member is `<base> Name[MIMIC_SNAPSHOT_ARRAY_LENGTH]` in `struct GalaxyData` and `struct HaloOutput`. A module indexes it directly, typically with the current snapshot (`gal->MyHistory[ctx->snapshot_number]`), keeping the index below `MIMIC_SNAPSHOT_ARRAY_LENGTH`; there is no accessor API.
- **Initialisation and inheritance.** `init_galaxy_defaults()` sets every element to `init_value`, for a galaxy new to a halo and for a record a module creates. Inheritance copies the whole galaxy record, so the descendant carries every element; nothing resets an array.
- **Start-up guard.** A build that declares a per-snapshot property refuses at start-up a run whose scale-factor list (`input.snapshot_list_file`, the simulation package's or the run file's override of it) has more entries than `MIMIC_SNAPSHOT_ARRAY_LENGTH`, naming both counts and the list's path (`snapshot_list_exceeds_array_length()` in `src/core/init.c`, called from `read_snap_list()`). A shorter list is accepted, and the elements past the run's last snapshot keep their `init_value`. A build that declares none compiles no such check.
- **Cost.** Each such property adds `N × sizeof(base)` bytes to every galaxy held in memory, under either driver (256 bytes for a `float` array at `N = 64`), and, when it is an `output: true` property, to every record written (see [Output Properties](#output-properties)); with `output: false` it costs memory only. The galaxy pool sizes its chunks from `sizeof(struct GalaxyData)`, and the HDF5 writer sizes its table chunk and its per-snapshot buffer in bytes from `sizeof(struct HaloOutput)` (see [HDF5 Output Writer](#hdf5-output-writer)), so a wider record changes both. A build that declares none pays nothing: its generated files are those it would have without the types, apart from the generator's digest.
- **Restrictions.** Only a galaxy property may use the types, and several keys are refused on them; see the `type` row of the [Property Metadata Schema](#property-metadata-schema).

Every test build declares one, the fixture column `TestFixtureHistory`, so every test build compiles the start-up guard.

### Output Properties

Set `output: true` to write a property. Generated output code copies or recalculates values according to `output_source`.

For simple galaxy properties:

```yaml
output_source: galaxy_property
```

For simple halo properties:

```yaml
output_source: copy_direct
```

For conditional or recalculated output, use an output helper in `src/module_system/output_helpers.h`:

```yaml
output_source: recalculate
output_function: output_infall_property_or_zero
output_function_arg: "g, g->infallMvir"
```

A per-snapshot array property is written whole and as it is held. In HDF5 it is one member of the `Galaxies` compound table, of array type (an `H5Tarray_create` of its base type with dimension `N`), so h5py's `galaxies["MyHistory"]` is an `(ngal, N)` array; its `RunProperties/FieldMetadata` row carries its name, units and description like any other field's. In binary output it occupies `N × sizeof(base)` contiguous bytes of the record, and `metadata/output_schema.json` gives it `shape: [N]`, a `numpy_type` of `float32` or `float64`, its type string as `metadata_type`, and its offset and size. Each written record grows by `N × sizeof(base)` bytes per output array property, in both formats and under both drivers. `plot/mimic-plot/output_schema.py` builds a sub-array field from the `shape`, and `hdf5_reader.py` reads the compound member as it is, so neither reader needs a special case.

Property metadata is the source of truth for output fields and unit labels. Do not maintain manual exhaustive property tables in prose documentation unless they are generated or deliberately illustrative. For the metadata field reference, see [Property Metadata Schema](#property-metadata-schema).

### Property Precision

`type:` in property metadata is a precision decision, not a display detail — choose it deliberately.

- Core and simulation properties are shared by every model, so default to `double`. Storing core virial fields as `float` risks a rounding error: comparing a fresh calculation against a rounded stored value (tracking a halo's historical-maximum `Rvir`/`Vvir`) could pick the wrong branch near the rounding boundary.
- Catalog fields (`simulations/<SIMULATION>/halo_properties.yaml`) should match the source data's *real* precision, not a reader's C variable type or a neighboring package's declaration. A `double` HDF5 dataset can still only hold values a Rockstar/Consistent-Trees ASCII catalog originally wrote to ~7 significant figures — check actual catalog values (not just the reader code) before widening.
- Model-local accumulator properties (gas/mass/metal reservoirs) should also default to `double`. sage16's are `float` only for byte-for-byte parity with sage-model's `struct GALAXY` — see the comment at the top of `models/sage16/model_properties.yaml`. A new model with no parity constraint should not inherit that choice.

### Units and the Reference Basis

Mimic runs entirely in one fixed internal reference basis, declared once in `src/core/core_properties.yaml` under `reference_units`:

| Dimension | Reference unit | `h_convention` |
| --- | --- | --- |
| mass | `1e10 Msun/h` | `carried` |
| length | `Mpc/h` | `carried` |
| velocity | `km/s` | `none` |
| time | derived (`length/velocity`) | `carried` |

`reference_units` also registers derived (composite) reference dimensions built from this basis — currently `specific_angular_momentum` (`Mpc/h km/s`, i.e. length·velocity), used by properties whose natural unit is a product of basis dimensions. These are not additional basis elements: mass/length/velocity/time remains the complete, unchanged four-dimensional basis; a composite dimension is registered only so its label participates in the same registry-driven conversion and dimension-checking machinery as the four basis dimensions.

Catalogue fields and simulation scalars declare their own units (except a scalar given as a bare number, which is taken to be in reference units already) and are converted into this basis at the boundary by the generated unit conversions, so internal code and output never have to ask which simulation produced a value. Two metadata fields drive conversion:

- `units` — a label from the unit registry in `scripts/generate_properties.py` (e.g. `Mpc`, `Mpc/h`, `Msun`, `1e10 Msun/h`, `km/s`). The label is the single source of dimensional truth: the registry maps each label to its dimension (`mass`, `length`, `velocity`, `time`, `specific_angular_momentum`, `dimensionless`, `count`, …) and default `h_convention`. The label must match the field's dimension: for run-file scalar parameters (`simulation.box_size`, `simulation.particle_mass`), `convert_unit_scalar()` rejects a source/reference dimension mismatch before computing any conversion factor, so a dimensionally-wrong `units` value is rejected at load rather than silently mis-scaling.
- `h_convention` — whether the value carries the Hubble parameter: `carried` (h folded in, e.g. `Mpc/h`), `free` (h divided out / physical, e.g. `Mpc`), or `none` (h-independent, e.g. `km/s`). Defaults to the registry value for the label.

The generator emits a linear conversion — a cgs scale factor, plus a factor of `MimicConfig.Hubble_h` where source and target are both h-dependent but differ between `carried` and `free` — into `src/include/generated/unit_registry.h`. Catalog fields are converted at the vertical-reader boundary. An output property is labelled with its own `units`, and the generator derives a conversion from the reference basis to that label only for the mass, length, velocity and specific-angular-momentum dimensions, and only when the property has no `output_convert` and no `output_transform`. Every other output property is written as held in memory, or as its hand-written `output_convert` or `output_transform` makes it: a time, a rate or a luminosity matches its label only if the module stores it in the label's unit or its `output_convert` is right. A label can therefore differ from the in-memory value. `dT` in `src/core/core_properties.yaml` is labelled `Myr/h` and held in (Mpc/h)/(km/s), the reference basis' derived time unit, and its `output_convert` rescales it on output. Values with `h_convention: none` are h-independent and cannot be converted to or from h-dependent conventions. Millennium catalogs are already in the reference basis, so their conversion is the identity and output stays byte-identical.

**Adding a catalog whose units differ from Millennium.** Declare the on-disk units on the field's entry in the simulation's single `halo_properties` list (see [halo_properties.yaml](#halo_propertiesyaml)); the generator converts them. For example, a catalog storing the virial-mass column in `Msun` (h-free) under a different on-disk name, and positions in `Mpc` (h-free):

```yaml
halo_properties:
  - name: M_Crit200
    source: Mass_200crit   # on-disk dataset/column name (defaults to `name`)
    type: float
    units: Msun
    h_convention: free
    provides_core_role: HaloMass
  - name: Pos
    type: vec3_float
    units: Mpc
    h_convention: free
    output: true
    init_source: copy_from_tree_array
    output_source: copy_direct_array
```

The reader converts `Msun → 1e10 Msun/h` (× 1e-10 × `Hubble_h`) and `Mpc → Mpc/h` (× `Hubble_h`) on copy-in. No core or module code changes — only the catalog metadata.

**Parameters with units.** A model parameter loaded with the `*_INTERNAL` parameter macros is declared in `models/<MODEL>/parameter_units.yaml`, and the macros convert it into the reference basis on load. An `*_INTERNAL` loader converts only a parameter that `parameter_units.yaml` declares and returns an unlisted one unchanged, without an error, so a dimensional parameter left out of the file keeps its supplied units. Ordinary loaders return the supplied value in the module's documented convention; `sham`, for example, converts a published mass function from its reference `h` to the simulation's `h` itself.

```yaml
# models/<MODEL>/parameter_units.yaml
parameters:
  - name: MyMassThreshold
    type: double
    units: 1e10 Msun/h
    h_convention: carried
```

```c
LOAD_AND_VALIDATE_RANGE_INCLUSIVE_INTERNAL("MyMassThreshold", my_threshold, 0.0, 1.0e8,
                                           "mass threshold in internal units");
```

If you need a unit label the registry does not yet know, add it to `UNIT_REGISTRY` in `scripts/generate_properties.py` with its cgs magnitude and `h_convention`; generation fails loudly on unknown labels rather than guessing.

### HDF5 Output Writer

`src/io/output/hdf5.c` writes each output snapshot as a single compound `Galaxies` table (one row per `struct HaloOutput`), matching the binary record layout so both formats share `prepare_halo_for_output()`.

- **Buffered writes.** Prepared records accumulate in a fixed-size per-snapshot buffer that flushes when full and once more at end of file (`flush_hdf5_buffers`). This decouples write granularity from tree boundaries and from file size, so memory stays bounded at large scale and the number of `H5TBappend_records` calls drops from O(trees × snapshots) to O(records / buffer).
- **Sizes are set by bytes, not by record count.** `hdf5_chunk_records()` and `hdf5_write_buffer_records()` (`src/io/output/hdf5_internal.h`) give the records per `Galaxies` chunk, min(1000, 512 KiB / record size), and per write buffer, min(8192, 4 MiB / record size), each at least 1, for the record size `sizeof(struct HaloOutput)`. The 512 KiB chunk is half of HDF5's default 1 MiB chunk cache, so the chunk a run of appends is filling stays cached; the 4 MiB bound keeps the buffer's memory per output snapshot (and per MPI rank) from growing with the record. A record of at most 512 bytes gets the 1000-record chunk and the 8192-record buffer (the `halos-only`, `hod` and `sage16` records, 160 to 264 bytes, and the `sham` record, which is 512 bytes with the 70 snapshots of Shin-Uchuu and less with any shorter list); `sage26` on mini-Millennium, a 1,424-byte record, gets 368-record chunks and a 2,945-record buffer, about 4.2 MB per output snapshot per rank. The sizes change the file's chunk layout, never a dataset's contents.
- **FieldMetadata** (field names, units, descriptions) is identical for every snapshot, so it is written once per file under `RunProperties/FieldMetadata`, not duplicated per snapshot group. Its creation is generated by `scripts/generate_properties.py`; edit the generator, never the generated include.
- **Compression** is off by default and enabled per run with `--compress`, which sets `MimicConfig.HDF5CompressionLevel` and turns on gzip for the `Galaxies` table. HDF5's table API applies a fixed deflate level, so the flag is on/off only. Compression changes on-disk bytes, not stored values.

---

## Adding a New Simulation

A simulation package lives under `simulations/<name>/` and provides the merger tree catalog, cosmology, units, snapshot list, and any catalog-specific halo properties for a particular N-body simulation run. The shipped `simulations/mini-millennium/` package is the reference example.

### Directory Structure

```text
simulations/my_sim/
  simulation_info.yaml      required — catalog paths, cosmology, units, box size, chunking defaults
  my_sim.a_list             required — one scale factor per line per snapshot
  halo_properties.yaml      required — catalog halo fields beyond the core set
  snapshots/                required — tree data directory or symlink to local data
  plot_profile.yaml         optional — simulation-specific plotting defaults
  README.md                 optional — human description of this simulation package
```

### simulation_info.yaml

This file is the authoritative source for catalog paths, cosmology, and units. Its values become defaults for any run that references this simulation package; `input:` keys in the run YAML override them per-run.

```yaml
input:
  first_file: 0             # index of the first tree file to process
  last_file: 7              # index of the last tree file (inclusive)
  tree_name: trees_063      # base filename prefix (without file-number suffix)
  tree_type: lhalo_binary   # format; see Supported Tree Formats below
  processing_order: vertical  # optional; processing driver selector
  simulation_dir: ./simulations/my_sim/snapshots/
  snapshot_list_file: simulations/my_sim/my_sim.a_list

output:
  target_file_size_mb: 4096     # optional soft HDF5 chunk target in MiB (4 GiB default)
  forests_per_file: 0           # optional exact forest-count chunk size

simulation:
  cosmology:
    omega_matter: 0.25
    omega_lambda: 0.75
    hubble_h: 0.73
  box_size:
    value: 62.5
    units: Mpc/h
    h_convention: carried
  particle_mass:
    value: 0.0860657
    units: 1e10 Msun/h
    h_convention: carried
```

Core reference units are fixed in `src/core/core_properties.yaml`; `init.c` derives runtime constants from generated reference-unit definitions, not from the simulation package. Simulation scalar values and catalog fields declare their own units and `h_convention`, and generated code (`src/include/generated/unit_registry.h`) converts them into the fixed reference basis at the reader boundary. A scalar may still be written as a bare number (e.g. `box_size: 62.5`), which is taken to be already in reference units. For how units, dimensions, and `h_convention` are declared and converted, see [Units and the Reference Basis](#units-and-the-reference-basis).

Only catalogue-scale output planning defaults belong in `simulation_info.yaml`: `output.target_file_size_mb` and `output.forests_per_file`. They are defaults because large Consistent-Trees catalogues impose the chunking requirement regardless of which model runs on them. Run files may override those two keys, while output paths, output format, and snapshot selection remain run-file settings. `consistent_trees_ascii` cannot derive chunk sizes from `target_file_size_mb`, so ASCII simulation packages that use chunked output should set a positive `forests_per_file` default.

**Supported tree formats:**

| `tree_type` value | Format | Build |
| --- | --- | --- |
| `lhalo_binary` | Standard LHaloTree binary format (Springel et al.) | any |
| `lhalo_hdf5` | LHaloTree HDF5 layout (per-tree `tree_NNN/<field>` groups) | HDF5 |
| `consistent_trees_ascii` | Consistent-Trees / Rockstar ASCII output (`forests.list` + `locations.dat` + `tree_i_j_k.dat`) | any |
| `consistent_trees_hdf5` | Consistent-Trees forests-HDF5 packaging (uchuutools) | HDF5 |
| `horizontal_hdf5` | Horizontal HDF5 (`snapshot_NNN.h5` per snapshot); feeds `horizontal` | HDF5 |

`tree_type` selects a format, not a simulation: the same reader serves any simulation whose catalogue is written in that format. The HDF5-based readers are only present in an HDF5-enabled build; selecting one in a `USE-HDF5=no` build is a fatal configuration error. `processing_order` selects the processing driver independently of the reader format, and startup validation rejects any combination whose reader and driver disagree. It defaults to `vertical`; the four forest-ordered readers above feed that driver, while `horizontal_hdf5` feeds `horizontal`, whose driver (`run_horizontal_driver()`) opens and validates the dataset, processes every snapshot, and writes HDF5 output. To add a forest-ordered format of your own, see [Adding a Vertical Reader](#adding-a-vertical-reader) — it is a self-contained reader file plus one registry row, with no changes to the core read path; for the horizontal family, see [Horizontal readers](#horizontal-readers) and [The Horizontal Driver](#the-horizontal-driver).

`tree_name` is interpreted by the selected reader. `lhalo_binary` uses it as the prefix before the file number (`tree_name.<file_number>`). `consistent_trees_ascii` and `consistent_trees_hdf5` use it as a literal filename under `simulation_dir`, including any extension. `lhalo_hdf5` also uses explicit HDF5 filenames: for one file, set `tree_name` to that filename; for multiple files, include a `%d` file-number placeholder such as `trees_063.%d.hdf5`. `horizontal_hdf5` uses it as a declaration of the format's fixed filename convention and accepts exactly the literal `snapshot_%03d.h5`, rejecting every other value at startup.

The `consistent_trees_hdf5` reader is the reference high-throughput HDF5 input path. It caches chunk-range `ForestInfo`, opens each per-file `Forests/<field>` dataset once for the partition lifetime, validates field extents and datatypes at cache-open time, and serves normal forests from a fixed `CTREES_READ_WINDOW_BYTES` slab window (`128 MiB` per rank). Forests larger than the window use the same cached-handle direct read primitive, so the persistent window stays bounded. Do not add run-YAML knobs or whole-file slab buffering for this path without a new plan and validation gate.

### Snapshot Scale Factor List

The `.a_list` file contains one scale factor per line, ordered from earliest to latest snapshot (increasing `a`, decreasing redshift). Mimic derives the last valid snapshot index from this file, so a file with 64 entries defines snapshots `0..63`:

```text
0.0078125
0.012346
0.019608
...
1.0
```

These values drive all redshift and timestep calculations. Mimic counts snapshots by position in this file, so the ordering is critical. The last line corresponds to the highest snapshot index, normally `a = 1.0` (z = 0).

### halo_properties.yaml

This file is the single self-contained description of the simulation's on-disk halo catalog. Its `halo_properties` list contains **every** field of the on-disk catalog record, **in on-disk order**. This one list is the source of truth for the generated `struct RawHalo` (the binary record layout) and the HDF5 reader.

An entry that satisfies a core required-input role declares `provides_core_role`, using a role from `src/core/core_properties.yaml` under `required_inputs` (for example `HaloMass`, the tree links, `SnapNum`, or `Len`). The generator emits `mimic_tree_get_<Role>()` accessors from those bindings (and, for the five link roles only, `mimic_tree_set_<Role>(view, halonr, value)` setters, used by the distributed horizontal driver to rebase links), and core tree traversal uses those accessors rather than hard-coded catalog member names. An entry that Mimic copies into a halo property and/or writes to output also carries `output`, `init_source`, `output_source`, `description`, and `range`; entries with none of those (tree links, the virial-mass input, unused accounting fields) are registered for a complete record but produce no halo property.

Per-entry keys: `name` (the generated `RawHalo` member and Mimic-internal name), `source` (the on-disk dataset/column name, defaulting to `name` — declare it only when they differ), `type`, and, for dimensioned fields, `units` and `h_convention`. A field with no `output`, `provides_core_role`, or `init_source` is read only to preserve the complete on-disk record layout and produces no halo property; record that (or any other developer note) in the optional free-text `notes` field. `notes` is documentary only — the generator does not parse or enforce it. When a raw catalog field feeds an effective Mimic property through core policy rather than being copied directly, note that policy too. For example, Millennium `M_Crit200` provides the `HaloMass` role and is interpreted as output `Mvir` for FoF centrals when non-negative; otherwise core falls back to `Len * particle_mass` (policy lives in C core). Tree-link, index, and count roles must bind to scalar integer catalog fields; mass roles must bind to scalar numeric fields. There is no separate `catalog_properties` list and no hand-written `raw_member`: the struct is generated from this list, so list order and types are the binary layout.

The generator includes exactly one simulation package at a time, selected with `SIMULATION=<name>`. Adding a new simulation package is not enough by itself; regenerate and rebuild with that selector so the executable, `struct RawHalo`, `struct Halo`, output schema, validation ranges, and module dependency checks all use the intended catalog.

- A field name must be unique within the selected `src/core/core_properties.yaml` + `simulations/<SIMULATION>/halo_properties.yaml` + `models/<MODEL>/model_properties.yaml` set. A name that is both an on-disk field and a core-owned halo property (e.g. `SnapNum`, `Len`) is bound by `provides_core_role`, not duplicated as a separate halo property. Incompatible duplicate names fail at generation time.
- After adding or editing the default simulation package, run `make generate` followed by `make`. For another simulation, run `make SIMULATION=<name> generate` followed by `make SIMULATION=<name>`; add `MODEL=<name>` too when pairing it with a non-default model.

```yaml
halo_properties:
  # catalog-only entry (registered for the on-disk record; not a halo property)
  - name: M_Crit200
    source: Mvir            # on-disk dataset name differs from the Mimic name
    type: float
    units: 1e10 Msun/h
    h_convention: carried
    description: Catalog spherical-overdensity halo mass, M200c
    provides_core_role: HaloMass
    notes: >-
      Interpreted as output Mvir for FoF centrals when non-negative; otherwise core uses
      Len times particle_mass. Policy lives in C core, not enforced by this field.

  # catalog-only field that Mimic reads but does not use
  - name: M_TopHat
    type: float
    units: 1e10 Msun/h
    h_convention: carried
    notes: Unused catalog field, read only to preserve the on-disk record layout.

  # output halo property copied from the tree
  - name: Pos
    type: vec3_float
    units: Mpc/h
    h_convention: carried
    description: 3D position vector (comoving)
    output: true
    init_source: copy_from_tree_array
    output_source: copy_direct_array
    range: [0.0, 10000.0]
```

See [Property Metadata Schema](#property-metadata-schema) in the Reference section for the full field list.

### Wiring Up the Run YAML

Reference the simulation package from a model-local run file under `models/<model>/input/`:

```yaml
model:
  name: my_model

simulation:
  name: my_sim
```

Mimic derives `models/<model.name>`, `models/<model.name>/model_properties.yaml`, `simulations/<simulation.name>`, `simulations/<simulation.name>/simulation_info.yaml`, and `simulations/<simulation.name>/halo_properties.yaml`. The package paths and property metadata files are not run-file knobs because they must match the generated executable. Use `simulation.config` only when the run needs an alternate simulation metadata file with the same compiled simulation package, for example a smaller fixture:

```yaml
simulation:
  name: my_sim
  config: simulations/my_sim/_tests/input/test_simulation.yaml
```

To override simulation defaults for a specific run without changing the shared config:

```yaml
input:
  first_file: 0
  last_file: 0  # process only the first file
```

Any `input:` key in the run file takes precedence over the same key in `simulation_info.yaml`. The same precedence applies to `output.target_file_size_mb` and `output.forests_per_file`; other `output:` keys are intentionally run-owned and are not valid in simulation metadata. The top level of `simulation_info.yaml` accepts only `input`, `output` and `simulation`, and any other key is refused at startup.

### Optional: plot_profile.yaml

Provide a simulation-level `plot_profile.yaml` when plots need simulation-specific axis limits, units, or display defaults. `mimic-plot.py` discovers it automatically from `simulations/<simulation.name>/plot_profile.yaml`. It also discovers model-level defaults from `models/<model.name>/plots/profiles/default.yaml` and model/simulation-specific defaults from `models/<model.name>/plots/profiles/<simulation.name>_plot_profile.yaml`.

Use `plotting.profile` only for an additional run-specific override:

```yaml
plotting:
  profile: models/my_model/plots/profiles/custom_validation.yaml
```

The binary itself ignores the plotting section except for recording the configured path in run metadata. Profile `inherits` entries are resolved relative to the profile file that declares them, so package-local profiles should inherit neighbouring defaults with local paths such as `default.yaml`. See `simulations/mini-millennium/plot_profile.yaml` for the format.

### Workflow Summary

```bash
# 1. Create the simulation package directory
mkdir -p simulations/my_sim/snapshots

# 2. Create simulation_info.yaml, my_sim.a_list, and halo_properties.yaml

# 3. Place or symlink tree data under simulations/my_sim/snapshots/

# 4. Create the run file
cp models/sage16/input/sage16_mini-millennium.yaml models/sage16/input/sage16_my_sim.yaml
# Set simulation.name: my_sim (the package paths derive from it)

# 5. Regenerate property code for the selected model + simulation package
make MODEL=sage16 SIMULATION=my_sim generate

# 6. Build and run
make MODEL=sage16 SIMULATION=my_sim
./mimic models/sage16/input/sage16_my_sim.yaml
```

A horizontal simulation package has the same shape, plus a converted dataset behind `snapshots/` and a converter profile in the vertical package it was converted from; see [Converting Trees to Horizontal Input](#converting-trees-to-horizontal-input).

---

## Adding a Vertical Reader

A vertical reader teaches Mimic to read a new on-disk merger-tree *format*. It is independent of [Adding a New Simulation](#adding-a-new-simulation): a simulation package describes one catalogue (its cosmology, units, snapshot list, and `RawHalo` fields), while a reader describes how any catalogue stored in a given format is parsed into Mimic's halo structures. One reader serves every simulation written in its format.

Readers are registry-driven. Adding one is a self-contained implementation file plus a single row in `src/io/vertical/registry.c`; the core read path in `src/io/vertical/interface.c` and the driver loops in `src/core/vertical_driver.c` (`run_per_file_driver()` and `run_enumerated_driver()`) never change; `main()` only calls `run_processing_driver()`.

### The reader interface

Each format defines exactly one `struct VerticalReader` (declared in `src/io/vertical/reader.h`). The core dispatches through its function pointers rather than switching on a format enum:

```c
struct VerticalReader {
  const char *name;           /* tree_type string in the run YAML */
  const char *file_extension; /* optional fixed suffix for legacy readers */

  enum TreePartitionModel partition_model; /* per-file or reader-enumerated */
  enum InputProcessingOrder processing_order; /* currently INPUT_PROCESSING_ORDER_VERTICAL */

  /* Optional run-scoped hooks; NULL for a reader that keeps no run-scoped state */
  void (*prepare_run)(void);  /* once, before any partition opens */
  void (*teardown_run)(void); /* once, after the partition loop, on idle ranks too */

  /* PARTITION_PER_FILE and PARTITION_ENUMERATED readers: */
  int (*num_partitions)(void);
  int (*partition_output_id)(int partition);
  int (*partition_exists)(int partition);
  void (*format_partition_path)(char *buf, size_t size, int output_id);
  int64_t (*count_partition_units)(int partition);
  int64_t (*max_partition_unit_halos)(int partition); /* largest unit, or -1 if unknown */
  int64_t (*global_forest_offset)(int partition);
  double (*partition_cost)(int partition);

  void (*open_partition)(int output_id); /* open + read the unit table */
  void (*load_unit)(int unit);           /* read one unit into InputTreeHalos */
  void (*close_partition)(void);         /* release per-partition scaffolding */
};
```

The vtable is deliberately minimal — fields exist only because a wired reader uses them. Do not add speculative callbacks. Per-partition set-up and tear-down belong in `open_partition`/`close_partition`; state that lives for the whole run belongs in the optional `prepare_run`/`teardown_run` pair, which the driver calls once before the first partition opens and once after the partition loop, including on a task that was assigned no partition.

`max_partition_unit_halos(partition)` is required of every reader (`REQUIRE_READER_HOOK` fails a run whose reader leaves it `NULL`). It answers the largest halo count of any unit in a present partition, `0` for a partition with no units, or `-1` when the reader cannot know it without reading halo rows. Like `count_partition_units` it stages nothing and holds no open handle. The driver calls it in the same startup scan as `count_partition_units`, on every rank, and folds the answers into a run-wide largest unit, where one `-1` makes the whole run's value unknown. That value sizes the created-record identity space (`struct RecordIdentitySpace` in `src/include/types.h`, encoded by `mimic_encode_created_galaxy_id()` in `src/include/galaxy_id.h`): `rows_per_unit` is the run-wide largest unit, or `MimicConfig.UniqueGalaxyIDMultiplier` when it is unknown, and `units` is the run's total forest count. The driver logs `units`, `rows_per_unit`, the radix `MAX_CREATED_RECORDS_PER_HOST` (1024) and whether `1024 * units * rows_per_unit` fits int64 once at INFO, then publishes `(unit = GlobalForestOffset + unit index, rows_per_unit, fits, units)` before loading each unit (`vertical_driver_record_identity_space()`). A space that does not fit is accepted at startup, but the first record-creation request fails. The shipped answers: `lhalo_binary` reads the `InputTreeNHalos` table in the file header, `lhalo_hdf5` the `/Header` `InputTreeNHalos` attribute, `consistent_trees_hdf5` the `ForestNhalos` column of each file's `ForestInfo` index over the chunk's forest range, and `consistent_trees_ascii` answers `-1` because its catalogues carry no per-forest halo count.

### Partition and unit model

The core iterates the input as **partitions** of **units**. A partition is the unit of output: the driver opens one set of output files per partition, names them by the partition's `output_id`, and finalises them when the partition is done. A unit is one independently processed merger structure within a partition. This section describes the vertical-reader partition models below, where a partition is one **input chunk** — a whole file or a reader-defined chunk of forests. The horizontal driver partitions its output the same way conceptually but on the other side of the seam: a partition there is one **requested output snapshot**, with the snapshot number as its `output_id`, and it has no units, no `partition_model` field and no vertical reader, its input coming through `struct HorizontalReader` (see [The Horizontal Driver](#the-horizontal-driver) → "Output-partition seam"). Current readers use these partition models:

| Model | Partition | Unit | Output id | Example |
| --- | --- | --- | --- | --- |
| `PARTITION_PER_FILE` | one input file | one tree | file number | both L-Halo readers |
| `PARTITION_ENUMERATED` | reader-defined chunk | one tree/forest | chunk or reader id | both Consistent-Trees readers |

- **`PARTITION_PER_FILE`**: the driver strides partitions across MPI tasks. Supply the enumeration via the shared helpers `tree_partition_per_file_count()` / `tree_partition_per_file_output_id()` (in `interface.c`) as your `num_partitions` / `partition_output_id`. Implement `count_partition_units(partition)` as an allocation-free header read so the driver can build the run-scoped global forest-offset table before processing. `open_partition(output_id)` opens file `output_id` and reads its tree table.
- **`PARTITION_ENUMERATED`**: the reader publishes a deterministic list of output partitions and costs. The driver assigns those partitions to MPI tasks, but output ids remain the reader's partition ids and therefore do not depend on `NTask`. The Consistent-Trees readers use this for chunked output: each partition is a forest-range chunk, `GlobalForestOffset` is the chunk's first global forest, and chunk ids drive output names and per-chunk resume. An enumerated reader's `global_forest_offset(partition)` plus each partition's unit count must tile `[0, total units)` contiguously, with no gap and no overlap, because the created-record identity and the uniqueness of positive IDs depend on it; the driver does not check it.

### Where the partition model is observed outside the reader

Three pieces of the core key on `partition_model`; a new reader inherits them by setting the field correctly and supplying the matching callbacks:

- **Unique galaxy ids** — `make_unique_galaxy_id()` in `src/core/build_model.c` computes `forestnr_global = GlobalForestOffset + unit`, range-checks both components, and encodes through `mimic_encode_unique_galaxy_id()` (`src/include/galaxy_id.h:53`), which is `halonr + multiplier * (forestnr_global + 1LL)` for the configured `MimicConfig.UniqueGalaxyIDMultiplier`. **The `+ 1` is load-bearing** — it reserves the first multiplier block, so dropping it shifts every id by a whole block and breaks cross-driver identity. Encode through that helper rather than reimplementing the arithmetic. `PARTITION_PER_FILE` readers get `GlobalForestOffset` from the driver's prefix-sum scan over present files; `PARTITION_ENUMERATED` readers publish chunk offsets. Partition ids and MPI task ranks are not part of the identity.
- **Per-file offset scan** — `run_vertical_driver()` calls `count_partition_units(partition)` for every present `PARTITION_PER_FILE` input file before processing so missing files keep the existing skip semantics and present files receive contiguous run-scoped offsets.
- **HDF5 master file** — `write_master_file()` asks readers for their partition ids, creates links to existing output files, and records per-snapshot totals from each partition file.

### Steps

1. Create `src/io/vertical/read_<format>.c` (and a `.h` only if it exposes a shared seam). Implement the callbacks and define one `const struct VerticalReader <Format>Reader = { ... }`. Bridge the format's halo records into the generated `struct RawHalo` by field name; let the generated reference-unit accessors apply unit conversion at the boundary (declare native units in the simulation package, not in reader code).
2. Append one row to `reader_table[]` in `src/io/vertical/registry.c`. If the reader requires HDF5, guard both the `extern` declaration and the table entry with `#ifdef HDF5` so non-HDF5 builds simply do not register it (`vertical_reader_lookup` then returns `NULL` and the run fails fast with a clear message).
3. If the reader pulls in `src/io/vertical/<format>/*.c` support code that compiles in every build, keep it warning-clean under `-Wall -Wextra -Wshadow -Wformat-security -Wundef` and exercise it from `tests/unit/` so nothing is dead. The unit harness enables HDF5 reader sources when HDF5 development libraries are available, while HDF5 integration paths are still validated end-to-end against real or fixture datasets.
4. A new *format* needs no run-YAML changes beyond `tree_type` when it feeds the existing `vertical` driver. Set `.processing_order = INPUT_PROCESSING_ORDER_VERTICAL` in the reader initializer. A horizontal format belongs to the other reader family instead of being squeezed in here — see [Horizontal readers](#horizontal-readers).

The Consistent-Trees readers (`src/io/vertical/read_ctrees_ascii.c`, `read_ctrees_hdf5.c`) are the worked reference for `PARTITION_ENUMERATED` chunked readers, including forest load-balancing and the `RawHalo` bridge.

### Horizontal readers

Horizontal input is a second reader family, not a variant of the vertical readers. A vertical reader hands the core one forest at a time; a horizontal reader hands it one snapshot's whole halo population — a *slab* — so global, snapshot-synchronous operations become expressible. The on-disk contract these readers consume is [`convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md`](../convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md), which specifies the normative [`format_version = 3`](../convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md#version-3), the only supported version (version 2 is retained there as history). Versions 1 and 2 are rejected outright, with no legacy-read path. One horizontal reader ships: `horizontal_hdf5` (`src/io/horizontal/read_horizontal_hdf5.c`), which accepts version 3 only; a dataset never mixes versions. `micro-uchuu-ascii-horizontal` is a version 3 package, and `mini-millennium-horizontal` is the reference version 3 package.

**Version 3.** `convert/mimic-convert/convert_trees.py` writes a lossless `format_version = 3` from L-Halo binary, Consistent-Trees forests-HDF5 and Consistent-Trees ASCII sources (manual: [`convert/mimic-convert/README.md`](../convert/mimic-convert/README.md)). It carries int64 links, three target-snapshot columns (`DescendantSnapshot`, `FirstProgenitorSnapshot`, `NextProgenitorSnapshot`) so a link may skip snapshots, a `SourceHaloID` row key, and a `/schema` group declaring each payload field's type, units and `h_convention` in the source's native units. The runtime consumes it as follows:

- **Index width.** The property generator accepts `type: long long` for the five `tree_link` roles (index and count roles such as `SnapNum` and `Len` stay `int`). Every generated `mimic_tree_get_*` accessor takes an `int64_t` halo number, and the link accessors return `int64_t` whatever the storage, so vertical packages keep `int` link storage while all index arithmetic is 64-bit. `struct Halo.HaloNr` is `long long`; `struct HaloAuxData`, the output-buffer segments, the inheritance descendant index and every driver walk, capacity and slab-loop variable are `int64_t`. The driver refuses a slab above `INT_MAX` only when it is a requested output snapshot, a conservative limit on its global input halo count (the output writer separately checks each task's record count, `output_increment_halo_counters_checked` in `src/io/output/util.c`), and warns above `MAX_HALO_ARRAY_SIZE`, where the output marshaller cannot grow a buffer; otherwise it admits the slab. The remaining `int` boundary is the module pipeline's galaxy count and central index, reached through a checked narrowing bounded by `MAX_HALO_ARRAY_SIZE`.
- **Reader-owned arrays.** The three target-snapshot columns and `SourceHaloID` are format metadata, not catalog properties: `load_slab` reads them into `struct SnapshotSlab`'s own `descendant_snapshot`, `first_progenitor_snapshot`, `next_progenitor_snapshot` and `source_halo_id` arrays, alongside `ForestIndex` and `HaloRankInForest`. A package never declares them.
- **Schema agreement.** `make generate` emits `src/include/generated/catalog_field_metadata.inc`, the compiled `units` and `h_convention` of every catalog field, and `open_run` compares each field the package declares against the file's `/schema`, aborting on any disagreement (see [What `open_run` validates](#what-open_run-validates)). A `/schema` field the package does not declare is validated for internal consistency and not materialised.
- **One simulation package per (simulation, source format).** Because payload units are the source's own — L-Halo mass is float32 `1e10 Msun/h`, Consistent-Trees mass float32 `Msun/h` — every field a consuming package's `halo_properties.yaml` declares must match that source format's `/schema` (the rule is one-way: undeclared `/schema` fields are validated and not materialised). The shipped packages happen to declare every payload field their converter profile selects. An L-Halo and a forests-HDF5 conversion of one simulation therefore need two packages (`micro-uchuu-horizontal` and `micro-uchuu-hdf5-horizontal`). Each version 3 package declares its five links `long long`, declares none of the reader-owned arrays, mirrors its vertical package's declaration order and ranges, carries its vertical package's cosmology and a byte copy of its a_list, and ships `_tests/integration/test_schema_conformance.py`, which checks the declarations against the converter's `/schema` derivation and the compiled metadata. Its `snapshots/` is a gitignored link to a dataset converted outside the repository.
- **Gaps.** The driver resolves every progenitor link through its target-snapshot column and retains a generation for as long as a later snapshot can name it; see [The Horizontal Driver](#the-horizontal-driver).

**What is supported is what has been gated.** A version 3 route is supported only where a parity gate has shown horizontal output bitwise identical, per `UniqueGalaxyID`, to the vertical reader of the same source format over the same files. The routes, their evidence and their limits are listed in [V3 Runtime Support](../convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md#v3-runtime-support): mini-Millennium (complete, gapped) under `halos-only`, `sage16` and `sage26`; micro-Uchuu from L-Halo and from forests-HDF5 (complete) under `halos-only`; micro-Uchuu from Consistent-Trees ASCII (complete) under `halos-only` and `sage16`; Millennium (complete, gapped) and mini-Uchuu (complete) under `halos-only`, over all their files; and Shin-Uchuu (Consistent-Trees ASCII, complete by migration of its version 2 conversion) under `sage16` and `halos-only`, `halos-only` on the subset gate only, on evidence of a different kind, because the uncut catalogue cannot run through its source format's vertical reader: the uncut dataset's `sage16` output against the recorded version 2 run, `sage16` on the cut dataset written as L-Halo binary under the vertical driver against the cut horizontal run, and the vertical-against-horizontal gate over the Shin-Uchuu subset, with the cut dataset's differences from the uncut one reported, not gated. Each gate is the package-local `_tests/scientific/test_cross_format_identity.py`, run with `make MODEL=halos-only SIMULATION=<package> tests-scientific` on a machine holding both datasets; the Shin-Uchuu subset gate is kept, with its vertical package `shin-uchuu-ascii`, on the `shin-uchuu/ascii-validation` branch. Do not describe any other route as runnable. **Full Uchuu is not claimed**: int64 indices make its slabs addressable, not small enough to hold. Chunked sweeps (see [Chunked sweeps](#chunked-sweeps)) bound a run's memory by its chunk rather than its widest slab, but full Uchuu stays unclaimed because it is storage-bound before it is memory-bound, and its largest forest bounds any chunk.

The horizontal **driver** (`run_horizontal_driver()`, `src/core/horizontal_driver.c`) is the second live driver, so every level of reader checking is on the run path:

- **Configuration validation — runs on every run.** Two-registry `tree_type` resolution, the reader/order compatibility check, the exact `tree_name` literal, the identity-multiplier rules, and the horizontal rejections (HDF5-only output and no `--skip`; a multi-task run is accepted here and refused later, at startup of the driver, if the dataset is not a forest-blocked version 3 dataset; see [The Horizontal Driver](#the-horizontal-driver)), all in `src/core/read_parameter_file.c`.
- **Dataset validation (`open_run`) — the driver's first call.** `horizontal_reader_open_run()` is called from `run_horizontal_driver()` before any snapshot is loaded, so a missing, unreadable, or corrupt dataset aborts here with the file, object, and value that failed.
- **Link-range validation (`load_slab`)** — runs once per snapshot as the driver loads each slab.

The run path is `read_parameter_file()` → `init()` → `run_processing_driver()` → `run_horizontal_driver()` for a horizontal configuration (`src/core/vertical_driver.c`, the `INPUT_PROCESSING_ORDER_HORIZONTAL` dispatch case). A horizontal run therefore opens its dataset and runs every open-time check before processing anything, and checks links and ranges as each slab loads; producer-only obligations (chain topology, `SourceHaloID` order, `Len ≥ 0`) are not re-checked ([V3 Validation Requirements](../convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md#v3-validation-requirements)).

#### The horizontal reader interface

`struct HorizontalReader` (`src/io/horizontal/reader.h`) is a separate, small vtable rather than a widening of `struct VerticalReader`, whose thirteen hooks cover run setup, teardown, partitions and units and carry no meaning for horizontal input. `enum InputProcessingOrder` and `input_processing_order_name()` are shared with the vertical side, because the processing order is a property of the run rather than of one reader family:

```c
struct HorizontalReader {
  const char *name;                        /* tree_type string in the input YAML */
  enum InputProcessingOrder processing_order;

  void (*open_run)(const struct HorizontalOpenOptions *options,
                   struct HorizontalRunInfo *info);  /* open + run the open-time checks */
  void (*close_run)(void);                         /* release every run-scoped resource */
  int64_t (*snapshot_halo_count)(int64_t snapnum); /* count without loading */
  void (*load_slab)(int64_t snapnum, int64_t row_lo, int64_t row_hi,
                    struct SnapshotSlab *slab);    /* rows [row_lo, row_hi) of one snapshot */
  void (*release_slab)(struct SnapshotSlab *slab);
  void (*scan_forest_index)(int64_t snapnum, horizontal_forest_index_visitor visit, void *user);
};
```

Three hooks support distributed operation, and the reader stays MPI-free and partition-agnostic throughout:

- **`open_run` takes options.** `struct HorizontalOpenOptions { int validate_columns; }` (a NULL pointer aborts). With `validate_columns == 0` the whole-column data scans of `SnapNum`, `HaloRankInForest` and `ForestIndex` are skipped and the header's `max_halo_rank_in_forest` and `n_forests_total` are published as the measured values; every structural, header, schema and identity-bound check still runs. A serial run passes 1; a distributed run passes 1 on task 0 and 0 elsewhere, so only one task pays for the scans. `struct HorizontalRunInfo` carries `source_format`, the header's string.
- **`load_slab` takes a row range.** `0 <= row_lo <= row_hi <= snapshot_halo_count(snapnum)` (abort otherwise); `slab->nhalos == row_hi - row_lo` and `slab->row_offset == row_lo`, so element `i` of every slab array is snapshot row `row_offset + i`. Every `/halos` dataset, the aux columns included, is read for exactly that range through hyperslab selections. The links stay the dataset's **global** row indices, validated against the global per-snapshot counts; the driver rebases them (see [Distributed operation](#distributed-operation)), and no reader check compares a link to the row's own index. The unchunked serial driver passes the whole range, so the reader loads the complete slab.
- **`scan_forest_index` streams a snapshot's forest index.** It passes one snapshot's `ForestIndex` column to `visit(first_row, values, count, user)` in ascending row order, in blocks of at most `HORIZONTAL_HDF5_SCAN_BLOCK` rows, without allocating per halo; a snapshot with no halos makes no call. `values` points into the reader's buffer, so the visitor copies what it keeps and never calls back into the reader. The values are not range-checked: rely on a `validate_columns = 1` open. The distributed driver uses it to compute the partition and verify forest blocking.

`struct HorizontalRunInfo` carries the run-scoped metadata `open_run` publishes: snapshot count, `format_version`, `source_format`, `links_adjacent` (0 or 1, measured over the whole dataset), `slab_row_bytes` (the bytes `load_slab` allocates per halo across every reader-owned slab array, which the driver's retention accounting consumes), `n_forests_total`, and `max_halo_rank_in_forest`. Slab indices, counts, and offsets are `int64_t` throughout — production slabs reach hundreds of millions of halos, so the vertical driver's `int` idiom does not carry over.

Readers register in `src/io/horizontal/registry.c`, a static table mirroring `src/io/vertical/registry.c` with case-insensitive lookup through `horizontal_reader_lookup()`. Both the `extern` and the table row are `#ifdef HDF5`, so a non-HDF5 build registers nothing and the lookup returns `NULL` for every name. `horizontal_reader_count()` and `horizontal_reader_at()` enumerate the table, which is how tests assert that the vertical and horizontal name sets stay disjoint. Dispatch goes through the thin wrappers in `src/io/horizontal/interface.c`, each of which checks at its point of use that the hook it needs is implemented and aborts naming that hook otherwise.

Two filename rules follow from the format being fixed rather than user-chosen. `input.tree_name` must be exactly the literal `snapshot_%03d.h5` (`HORIZONTAL_READER_TREE_NAME`), and the reader builds every path with a fixed internal format string and truncation checking — configured text is never passed to a `printf`-family format argument.

#### How `tree_type` resolves to a reader

`input.tree_type` is the single reader selector, with exactly one resolution site (`parse_input_section` in `src/core/read_parameter_file.c`). It consults two registries: `vertical_reader_lookup()` first, then `horizontal_reader_lookup()`. The two name sets are disjoint, so the order fixes only which registry answers first, never which reader a name resolves to. After a successful resolution exactly one of `MimicConfig.vertical_reader` and `MimicConfig.horizontal_reader` is non-`NULL`, and `MimicConfig.TreeExtension` is set from `reader->file_extension` for a vertical reader and left empty for a horizontal reader. An unrecognised `tree_type` fails with one message naming both registries.

Startup validation then reads the resolved reader's declared `processing_order` and rejects any mismatch with `input.processing_order`, whichever registry answered. Consequently `MimicConfig.vertical_reader` is legitimately `NULL` for a horizontal configuration, and every consumer must either guard for that or run only on the vertical path. `validate_and_postprocess()` consumes it on the configuration path itself (`src/core/read_parameter_file.c:1432-1445`) and is correctly guarded — it tests both pointers for `NULL` and then branches on `is_vertical_reader`. The vertical-only consumers `src/io/vertical/interface.c` (`:53`, `:90`, `:120`, `:134`) and `src/core/vertical_driver.c:514` dereference `MimicConfig.vertical_reader` unguarded, which is safe because they run only inside `run_vertical_driver()`. **No file under `src/io/output/` reads `MimicConfig.vertical_reader`**: both HDF5 output writers go through the driver-neutral `struct OutputPartitionSource get_output_partition_source(void)` (`src/io/output/util.h`, constructed in `src/core/vertical_driver.c`), which the vertical driver populates from `MimicConfig.vertical_reader`'s hooks and the horizontal driver from its own partition source, one partition per requested output snapshot — see [The Horizontal Driver](#the-horizontal-driver).

#### What `open_run` validates

`open_run` runs on every horizontal run, called from `run_horizontal_driver()` before any snapshot is processed. The reader validates structure before reading any data, so a non-conforming file is rejected rather than read into a buffer sized from different assumptions. In order, for every snapshot in the configured snapshot list:

1. **Structure** — exactly the `/header`, `/halos` and `/schema` groups, and no object under the root, `/halos` or `/schema` may be a soft or external link (checked before the object is opened); exactly the contract header attribute set, `source_format` and `column_mapping_sha256` included, each scalar and of the contract dtype; exactly the contract `/halos` dataset set, each of the contract dtype, rank 1 for scalars and shape `[n_halos, 3]` for `Pos`, `Vel`, and `Spin`.
2. **Header values** — `format_version == 3`; `links_adjacent` 0 or 1; `snapshot_number` equal to the filename index; `n_halos` (int64, with no int32 ceiling) non-negative and equal to the length of every `/halos` dataset in that file; `n_forests_total` and `max_halo_rank_in_forest` identical across all files; `links_adjacent`, `source_format`, `column_mapping_sha256` and the whole `/schema` group identical in every file.
3. **Agreement with the snapshot list and configuration** — each file's `scale_factor` equals its a_list entry **exactly**, with no tolerance, matching the producer's own comparison. The five physical header attributes — `box_size_mpc_h`, `particle_mass_msun_h`, `omega_matter`, `omega_lambda`, `hubble_h` — are compared against `MimicConfig`'s configured values for **every** snapshot file, not only the first, and the run aborts on mismatch naming the file, the attribute, and both values. The comparison is a rounding tolerance, not a scientific one: reject non-finite values, require exact equality when both are zero, otherwise accept iff `fabs(header - configured) <= 16 * DBL_EPSILON * fmax(fabs(header), fabs(configured))`. Particle mass is compared against `MimicConfig.PartMass * 1e10`, multiplying the configured value up to native units rather than dividing the header down, because a naive comparison in the wrong direction fails by exactly the 10¹⁰ unit factor.
4. **Identity bounds against measured data** — every `SnapNum` equals the file's `snapshot_number`; `max_halo_rank_in_forest` equals the measured maximum of `HaloRankInForest`; every `ForestIndex` lies in `[0, n_forests_total)`, and the measured maximum `ForestIndex` equals `n_forests_total - 1`. These run as fixed-size hyperslab scans that accumulate a running maximum or range, never allocating a buffer proportional to `n_halos`. A dataset with no halos in any snapshot carries the sentinel `(n_forests_total, max_halo_rank_in_forest) == (0, -1)` and skips the measured-maximum equalities.
5. **Encodability** — `horizontal_identity_bounds_valid()` checks the published bounds against the configured identity multiplier before the run info is published.

**The schema.** `/schema` must be internally consistent (each subgroup carries exactly the four string attributes, with a valid `type` and `h_convention`, and its dataset's dtype and shape match its `type`), and every field the package declares must appear in `/schema` and `/halos` with the `type`, `units` and `h_convention` of the package's compiled declaration. Topology and identity fields are checked against the format's fixed table instead, because `/schema` never declares them.

Every failure aborts with the file path, the offending object, attribute, or field, and the value; nothing is repaired. Chain *construction* is the producer's obligation, discharged by the converter and its topology gate — the reader reads the links and validates their index ranges, and never reconstructs or reorders them.

#### Slab lifecycle

```text
open_run  ->  [ load_slab / release_slab ]*  ->  close_run
```

A slab handle has a defined empty state (`SNAPSHOT_SLAB_INIT`, tested with `snapshot_slab_is_empty()`); `snapnum` is the marker, not `nhalos`, because a snapshot containing zero halos is a legal load result. `load_slab` requires an empty destination and aborts otherwise, allocates `struct RawHalo[nhalos]` through `mymalloc_cat(..., MEM_TREES)`, and fills every field by including the generated `src/include/generated/read_tree_hdf5_properties.inc` under horizontal-flavoured macros — the same mechanism `src/io/vertical/hdf5.c` uses. `release_slab` frees the array and returns the handle to its empty state; releasing an already-empty slab is a no-op. `close_run` aborts if any slab is still loaded.

At load time — once per snapshot as `run_horizontal_driver()` loads each slab — the reader validates link ranges: `NextHaloInFOFgroup` is `-1` or an index into snapshot `N`; `FirstHaloInFOFgroup` is always a valid index into snapshot `N` and never `-1`; `Descendant` is `-1` for every halo in the final snapshot. The other ranges come from the target-snapshot columns, not from `N±1`: every non-null link must be a valid row of the file its column names, every column must be `-1` exactly when its link is `-1`, `DescendantSnapshot` must be later than the owner's snapshot and `FirstProgenitorSnapshot` earlier, and `links_adjacent == 1` additionally requires every descendant at `N+1`. Diagnostics are bounded counted summaries — one line per snapshot and field, carrying the count and the first offending index and value — never one line per halo. Slabs are filled through fixed-size hyperslab blocks, so the only allocations proportional to `n_halos` are the slab arrays themselves.

#### The identity multiplier

`UniqueGalaxyID` encodes `halonr + multiplier × (forestnr_global + 1)`, and the compile-time `TREE_MUL_FAC = 10⁹` cannot represent a super-forest whose within-forest halo ranks reach into the billions. `simulation.unique_galaxy_id_multiplier` makes the multiplier per-simulation metadata: it is legal in `simulation_info.yaml` and in the run file, defaults to `TREE_MUL_FAC`, must be positive, and is stored in `MimicConfig.UniqueGalaxyIDMultiplier`. Because `parse_simulation_section` runs once per file, the default is seeded once before either pass and the parser assigns only when the key is present — so a package value survives a run file that omits it, and an explicit run-file value wins.

One bound is enforced, at two points. The horizontal reader checks the configured multiplier against the dataset's own bounds at `open_run`, which runs on every horizontal run (`horizontal_identity_bounds_valid()`: the multiplier must exceed every halo rank, and `multiplier × (n_forests_total + 1)` must fit in `int64_t` — the `+ 1` reserves the encoder's forest offset). Every helper in `src/include/galaxy_id.h` also takes the multiplier as an explicit `int64_t` parameter — the same bound expression, `mimic_unique_galaxy_id_max_forests()` — so **both** processing orders encode with the configured value and a vertical configuration may set a non-default multiplier; what a run enforces at startup for the value itself is only that it is positive. The three Consistent-Trees forest-size guards (`read_ctrees_ascii.c`, `read_ctrees_hdf5.c`) check against the same configured value, so raising the multiplier genuinely raises the forest size those readers accept. HDF5 output records the value as an `int64` `RunProperties/UniqueGalaxyIDMultiplier` attribute, written to both per-file outputs and the master file, so any output file can be decoded back into its identity components.

#### Adding a horizontal reader

1. Implement one `const struct HorizontalReader` in `src/io/horizontal/read_<format>.c`. If it needs HDF5, the filename **must** end in `hdf5.c` — the Makefile drops that pattern from `USE-HDF5=no` builds.
2. Append one row to `horizontal_reader_table[]` in `src/io/horizontal/registry.c`, guarding both the `extern` and the row with `#ifdef HDF5` when the reader needs it. Never reuse a name registered in `src/io/vertical/registry.c`; the two sets must stay disjoint. `registry.c` and `interface.c` must **not** be named `*hdf5.c`, because the configuration path calls `horizontal_reader_lookup()` in every build.
3. Run the dataset's open-time checks at `open_run`, structure before values and values before bulk reads, and abort rather than repair; state which invariants remain producer obligations.
4. Keep slab counts and indices `int64_t`, honour the empty-state lifecycle above, and allocate through `mymalloc_cat(..., MEM_TREES)`.
5. Ship a fixture simulation package with committed, small fixtures and C unit tests under `simulations/<name>/_tests/unit/`; `mini-millennium-horizontal` is the worked reference.

## The Horizontal Driver

`run_horizontal_driver()` (`src/core/horizontal_driver.c`) is the second live driver behind `run_processing_driver()`'s dispatch (`src/core/vertical_driver.c`), reached when `input.processing_order: horizontal` resolves against a horizontal reader. Where the vertical driver walks one forest's full history depth-first with exactly one input generation live, the horizontal driver sweeps snapshots in increasing time order and holds a **pool of retained generations keyed by snapshot number**. A generation is one snapshot's raw slab with its reader-owned arrays, its aux ranges, its processed output buffer and its galaxy pool; the driver is its single owner, and the reader holds no retention state.

- **Horizon.** When a slab loads, `horizontal_generation_horizon()` computes its horizon: the largest `DescendantSnapshot` over its halos with a descendant, or its own snapshot if none has one. The generation stays live until the snapshot at its horizon has been processed, and is released then (`horizontal_release_expired_generations()`, after every FoF group at that snapshot has deep-copied what it inherits), in ascending order. Released galaxy pools return to a spare stack sized up front, so releasing never allocates.
- **Adjacent input keeps two.** For a `links_adjacent == 1` dataset, every generation's horizon is the next snapshot (or its own, when none of its halos has a descendant), so the pool never holds more than two generations (a two-generation rotation). Gapped input keeps a generation across the snapshots its descendants skip: mini-Millennium and Millennium hold at most three, because their longest descendant span is 2.
- **Progenitor resolution.** `FirstProgenitor` resolves through `FirstProgenitorSnapshot` and each `NextProgenitor` through its own `NextProgenitorSnapshot`, into the retained generation of that snapshot; a chain may span several. `horizontal_find_most_massive_progenitor()` returns a `struct HorizontalProgenitorRef` (snapshot and row), because a row index alone is ambiguous across generations, and `struct HorizontalGatherContext` indexes the pool by snapshot. The chain-walk cycle guard is bounded by the total retained population. No synthetic halo, phantom generation or interpolated state is ever created, and an empty snapshot is processed as empty.
- **Inheritance across a gap.** An inherited galaxy keeps its progenitor's `SnapNum` until marshalling, so `setup_module_context()` derives the time interval and dynamic substep count over the real gap, `Age[k] → Age[m]`.
- **Sizing and the ceiling.** `horizontal_require_generation_fits()` computes each generation's resident bytes from its halo count before the reader loads its slab, taking the slab term from the per-row width the reader publishes as `HorizontalRunInfo.slab_row_bytes` (measured against the allocator by the fixture tests, so it excludes the allocator's rounding of each block up to 8 bytes) and the aux, output-buffer and pool terms from struct widths, logs them under `--verbose`, and aborts before allocation if they overflow `int64_t` or if `input.retention_memory_ceiling_mb` (stored in `MimicConfig.RetentionMemoryCeiling`, in bytes, 0 for none) is set and the pool plus the new generation would exceed it. A total exactly at the ceiling is accepted. The refusal names the snapshot, the bytes and the ceiling, and names more MPI tasks (or `input.forest_chunks`, when `modules.post_snapshot` is empty) as the lever, down to the rows of the largest forest, which no setting splits. Before that sizing it makes two width checks (`horizontal_require_slab_emittable()`): it refuses a snapshot above `INT_MAX` rows at a requested output snapshot (a conservative limit on the snapshot's global input halo count that neither chunks nor tasks lift), and warns once for any sweep whose rows exceed `MAX_HALO_ARRAY_SIZE`, where failure is likely (that one judges the rows a sweep holds, so chunks and tasks do lift it). The ceiling bounds admission only: in-sweep growth of an output buffer or galaxy pool is allocated mid-sweep, so it is measured and warned about once rather than refused, and the driver's run-wide workspace and process RSS are not covered. The configuration parser rejects the key for vertical runs and for zero, negative or non-integer values. The key is not recorded in `RunProperties`. Under chunking every figure in this bullet is the current chunk's, except that the `INT_MAX` refusal judges the snapshot's global count (see [Chunked sweeps](#chunked-sweeps)).
- **Reporting.** The run memory profile's term `R` reports the most generations retained at once and the most bytes resident across them (`run_profile_note_retention()`, `src/util/run_profile.c`). Under `--verbose` the driver logs each load (`Loaded snapshot N (...); K slab(s) live`), each horizon, each release and the peak; `tests/integration/test_processing_order.py` asserts that lifecycle wording.
- **Failure path.** A driver-local `atexit` handler, `horizontal_failure_cleanup()`, releases every retained generation if the run aborts, so `close_run` never finds a slab loaded.
- **Snapshot-wide modules.** After a snapshot's FoF coverage check, `horizontal_run_post_snapshot()` runs the configured `modules.post_snapshot` entries over that generation's processed buffer, before it is published, before any release and before output. See [Snapshot Callback Contract](#snapshot-callback-contract).

Horizontal configurations are gated at config time (`validate_and_postprocess()`, `src/core/read_parameter_file.c`): `output_format: binary` is rejected (HDF5-only) and `--skip` is rejected (no resume). `NTask > 1` is accepted at configuration: the driver distributes the run over its tasks by forest, and refuses at startup, once it has opened the dataset, any dataset that is not a forest-blocked version 3 dataset. `input.forest_chunks > 1` is accepted at configuration for a horizontal reader without a `modules.post_snapshot` phase, and the driver applies the same startup refusals to it as to `NTask > 1`. The same function rejects a non-empty `modules.post_snapshot` under a vertical reader, since only the horizontal driver holds a complete snapshot, and rejects `input.forest_chunks > 1` under a vertical reader, which sweeps no slab.

**Explicit input view.** The generated `mimic_tree_get_*` accessors and the virial helpers (`get_virial_mass`/`get_virial_velocity`/`get_virial_radius`, `src/core/virial.c`) take a `struct HaloInputView { const struct RawHalo *halos; int64_t count; }` (`src/include/types.h`) as their first argument instead of reading a global array. The vertical driver constructs its view from `InputTreeHalos` and the loaded unit's halo count; the horizontal driver constructs its view from whichever retained slab a call site needs — the current snapshot's, or the generation a progenitor link names. The five link roles also have generated setters, `mimic_tree_set_<role>(view, halonr, value)`, which store `value` cast to the field's declared C type with no range guard; the const view is cast away once inside the setter because the horizontal driver owns the slab it rebases, and the caller range-checks first. This is what lets exactly the same physics-coupled code serve both drivers with no duplicated arithmetic: there is one shared generated payload populator (`populate_halo_payload.inc`), and `prepare_halo_for_output()` (`src/io/output/util.c`) takes the view too, so no file under `src/io/output/` reads a raw input global.

**Instanced galaxy pools.** `struct GalaxyPool` (`src/core/galaxy_pool.h`) is created with `galaxy_pool_create()` and threaded explicitly through `inherit_descendant_halos()`; the horizontal driver holds one instance per retained generation and returns a released generation's pool, bulk-reset, to its spare stack, where the vertical driver resets its single instance once per tree.

**Driver parity.** The physics engine, inheritance service, and output-buffer marshaller are shared unchanged, and so are the driver adapters in `src/core/halo_evolution.c` (`process_halo_evolution()`, `setup_module_context()`, `count_fof_subhalos()`, `make_halo_init_payload()`), which both drivers call with their own FoF workspace. What is replicated in `horizontal_driver.c` is only the code that crosses generations — progenitor lookup, count, and gather resolve each link into the retained generation its target-snapshot column names and have no tree equivalent — as line-for-line equivalents of `find_most_massive_progenitor()` and `gather_progenitor_galaxies()` in `src/core/build_model.c`, plus the FoF assembly built on them. At a summary level, the horizontal driver replicates: stamping `CentralMvir` from the FoF-central catalog mass onto every workspace member before physics; the new-object `SnapNum = current − 1` and `dT` sentinel; deriving `ctx->time_interval` and dynamic substep counts from the workspace's pre-marshal progenitor `SnapNum`; propagating `UniqueCentralGalaxyID` from the FoF Type 0 central to all members before physics; and stamping output `SnapNum` at marshal time. These parity behaviours are exactly what the cross-format identity gate below checks.

**Output-partition seam.** `write_master_file()` and the metadata writers do not read `MimicConfig.vertical_reader` directly; they call `struct OutputPartitionSource get_output_partition_source(void)` (`src/io/output/util.h`), which the vertical driver populates from its reader's partition hooks and the horizontal driver from its own partition source: `MimicConfig.NOUT` partitions, one per requested output snapshot, with `partition_output_id(p)` returning `MimicConfig.ListOutputSnaps[p]` — the snapshot number, not a dense index, so filenames stay self-describing even for an unsorted `output.snapshot_list` — and `partition_snapshots(p)` returning that partition's single selection index. Under a distributed run the source enumerates `NOUT × NTask` partitions and `partition_task(p)` names each one's task; see [Distributed operation](#distributed-operation). Horizontal-run provenance records the resolved reader-format name (`horizontal_hdf5`) through this seam rather than dereferencing a `NULL` vertical reader.

**Per-partition cleanup.** The horizontal driver's incomplete-output cleanup registry has the vertical driver's shape: a partition's cleanup registration is released once its file is finalised (at `G = 1`, its close), exactly as the vertical driver releases its own on the success path (`src/core/vertical_driver.c:311`), and a failure removes only the in-flight partition and the (never-written) master (the `forest_chunks: 1` case, where closing a partition finalises it). Cleanup is per partition, not all-or-nothing: a finalised partition file is never partial, so it is final output and survives a later failure. Under `input.forest_chunks > 1` a partition stays in flight from the chunk that creates it to the chunk that finalises it, so the registry holds one slot per requested output snapshot and a failure removes every partition of the failing task that is not yet final (see [Chunked sweeps](#chunked-sweeps)).

**Snapshot output schema.** A horizontal run's per-snapshot HDF5 groups omit `Ntrees` and the `TreeHalosPerSnap` dataset entirely — absent, not zero or empty — because there is no per-tree structure to report; a consumer that needs one must fail loudly on the missing attribute rather than read a plausible lie. `TotHalosPerSnap` is `int64` under both drivers, in both the per-file writer (`src/io/output/hdf5.c`) and the master's read/republish path (`src/io/output/master_hdf5.c`), which the vertical path shares. A serial (one-task) horizontal run writes one HDF5 partition file per requested output snapshot, named by that snapshot's number zero-padded to at least three digits (`model_<snapnum>.hdf5`, `%03d`-formatted — e.g. snapshot 5 is `model_005.hdf5`), plus the master; each partition file holds exactly one `Snap%03d` group, its own, and the master's per-snapshot group holds exactly one `File%03d` link resolving into that snapshot's own file. `hdf5_format_version` is `1.2`, reflecting the `int64` type of `TotHalosPerSnap`. **Per-snapshot partitioning does not change the per-file schema: the fields, groups, datasets, attributes, and dtypes inside any one partition file are those a single-partition horizontal file would carry.** Partitioning is a property of the run's *file topology* — each horizontal-run partition carries one `Snap%03d` group rather than all of them, and there are `NOUT` such files in a serial run and `NOUT × NTask` in a distributed run (see [Distributed operation](#distributed-operation)), rather than one. That distinction is why partitioning does not bump `hdf5_format_version`: the schema-version rule (`src/io/output/metadata_hdf5.c:132-133`) is tied to the per-file schema, not to how many files a run produces.

**The configured identity multiplier on both paths.** See [The identity multiplier](#the-identity-multiplier) above — the same `MimicConfig.UniqueGalaxyIDMultiplier` value, parsed once, is honoured by every `galaxy_id.h` helper regardless of driver, so a vertical and a horizontal run over the same catalogue with the same multiplier encode identical `UniqueGalaxyID`s for identical `(halonr, forestnr_global)` pairs.

### Distributed operation

An MPI build run with more than one task (`mpirun -np N ./mimic <run file>`, `N > 1`) distributes the horizontal driver by **forest**. Unchunked serial runs (one task, one chunk), including an MPI build at `-np 1`, take none of the steps below, load whole slabs with `row_offset = 0` and produce exactly the output a non-MPI build produces; a serial run at `forest_chunks > 1` builds the partition and runs the checks (see [Chunked sweeps](#chunked-sweeps)). Each task may in turn sweep its forests in several chunks, which compose with the task partition below (see [Chunked sweeps](#chunked-sweeps)). The shape of the decision, in the order a run meets it:

- **Decomposition unit and partition rule.** Task `r` owns the forests whose `ForestIndex` lies in `[forest_cuts[r·G], forest_cuts[(r+1)·G])`, and in every snapshot slab those forests' rows are one contiguous range `[row_cuts[s][r·G], row_cuts[s][(r+1)·G])`, where `G` is `input.forest_chunks` (1 unless the run is chunked, so the indices are `r` and `r+1`; see [Chunked sweeps](#chunked-sweeps)). Nothing a task processes needs a row another task holds: progenitor, descendant and FoF links never leave a forest (a producer obligation the converter enforces), inheritance is pull-based through those links, and created records marshal inside their host's segment. There are no ghost regions and no communication inside the FoF sweep. The partition is the minimum-makespan contiguous partition of the forests' **peak occupancies**, each forest weighing its largest row count in any one slab (`src/core/horizontal_partition.c`): a binary search on the per-task capacity with left-to-right greedy packing, computed on task 0 and broadcast. Task 0 reads every slab's `ForestIndex` column once for the peaks, checking on the way that each slab is forest-blocked, then once more for the row cuts; the first pass adds 8 B × (total halos − the widest slab's halos) of startup reads over weighting by the widest slab alone. The widest slab alone would under-weigh every forest that grows late: forests nearly empty there but large in a later slab would pack into one range that swells in that slab. A range's summed peaks bound its rows in every slab. Trailing tasks may be idle when fewer ranges than tasks are needed, and a heavy forest may share its range with lighter neighbours that fit under the optimum. It minimises the largest per-task sum of peaks exactly, which bounds every slab's per-task rows, and each slab's own largest per-task rows only approximately; the task cuts are a pure function of (dataset, `NTask`), the chunk cuts also of `G`. Task 0 logs it at INFO (each task's forest range, its peak weight and its rows of the widest slab).
- **The forest-blocked precondition and its check.** A dataset is *forest-blocked* when, in every slab, `ForestIndex` is non-decreasing along the row order. Version 3 gives it by construction (rows are sorted by `SourceHaloID`, the halo's (`ForestIndex`, `HaloRankInForest`) position of the complete catalogue; see [V3 Source Identity](../convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md#v3-source-identity) and the non-normative note under [V3 Ordering Contracts](../convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md#v3-ordering-contracts)): datasets from all three routes (`lhalo_binary`, `consistent_trees_hdf5` and, under the forest-rank identity convention, `consistent_trees_ascii`) have it. A distributed or chunked run therefore has task 0 stream every slab's `ForestIndex` through `scan_forest_index`, aborting on the first descent (which no dataset the current converter writes has; an ASCII conversion written before the forest-rank identity convention may) with a message naming the snapshot, the two rows and values and the dataset's `source_format`. Unchunked serial runs never run either check. All tasks open the dataset (`validate_columns = 1` on task 0 only), so an `open_run` abort is identical everywhere; a task 0 abort before the partition broadcast ends the job through `MPI_Abort` (below).
- **Per-snapshot acquisition and the rebase.** Each task loads its own row range of each snapshot (`load_slab`, above; its current chunk's range under chunking) and then rewrites the five link fields to **local** row indices through the generated setters: `FirstHaloInFOFgroup` and `NextHaloInFOFgroup` minus the slab's `row_offset`, and `FirstProgenitor`, `NextProgenitor` and `Descendant` minus `row_cuts[t][q]`, where `t` is the link's target snapshot from the version 3 columns and `q` is the range being swept (`r·G + c` for task `r`'s chunk `c`; `r` when unchunked). A rebased value outside the swept range of the target snapshot aborts naming the link, the snapshot, the global row and the target snapshot ("the forest is cut by the partition"): that is a dataset defect or a partition bug, never something to repair. Everything downstream (FoF discovery, `count_fof_subhalos`, progenitor resolution, inheritance, the virial helpers, marshalling, output) then runs unchanged on a slab that is locally self-consistent. `HaloNr` stays the local row, because the output conversion indexes the slab view with it.
- **Identity.** Tree-row `UniqueGalaxyID` is unchanged (it comes from the slab's `ForestIndex` and `HaloRankInForest` columns). Created-record identity keeps `unit = snapnum` and `rows_per_unit` = the largest **global** slab, and encodes the host's global row, `HaloNr + row_offset` (see [Record Creation Contract](#record-creation-contract)), so created ids are identical across task and chunk counts. Computing `rows_per_unit` from local counts would change them.
- **Per-task accounting.** `input.retention_memory_ceiling_mb` and the retention accounting are **per task**: a generation's footprint is computed from the task's local row counts, plus the partition tables (the `struct HorizontalForestPartition` itself, its `NTask + 1` forest cuts and its `snapshot_count × (NTask + 1)` row cuts at one chunk (`NTask·nchunk + 1` and `snapshot_count × (NTask·nchunk + 1)` when chunked, see [Chunked sweeps](#chunked-sweeps)), 8 bytes each, on every task; the `n_forests_total × 8` byte weights are transiently on task 0 and reported rather than counted), with the exclusions that the *Sizing and the ceiling* bullet of [The Horizontal Driver](#the-horizontal-driver) lists. `rows_per_unit` and the `INT_MAX` emittability check use the global counts. A forest is never split, so the largest forest's share of the widest slab is a floor on what any task count achieves.
- **Output layout.** Every task writes one HDF5 partition per requested output snapshot, named `<base>_<snap:03d>_task<task:03d>.hdf5`, including an empty partition for a task with no galaxies there; task 0 writes the master after the existing barrier, with external links `Snap<snap:03d>/File<snap:03d>_task<task:03d>` for every `(snapshot, task)` and `TotHalosPerSnap` republished per link. The horizontal partition source enumerates `NOUT × NTask` partitions (`partition_task(p)` returns the task, -1 for no task component, which the vertical source and every serial run return), a task writes only its own, and the master path is armed on task 0 only so a failing task never unlinks it. Under `NTask <= 1` names and master groups follow the serial layout. `RunProperties/NCores` records the task count; the plot reader iterates every `File*` group, so it needs no change.
- **Thread model.** Tasks are single-threaded (`MPI_Init`). Every MPI call the horizontal driver makes sits between FoF sweeps (the partition broadcast at startup, the snapshot collectives inside `execute_post_snapshot()`, and the pre-master barrier), none inside a FoF callback, so thread-per-forest parallelism inside a task needs only `MPI_THREAD_FUNNELED`.
- **MPI lifecycle (all drivers).** Three lifecycle rules also apply to a vertical `mpirun`: `myexit()` calls `MPI_Abort` when `NTask > 1` and the exit code is non-zero (after removing that task's in-progress outputs), so a failing task ends the job instead of leaving the others waiting at the barrier; `write_run_metadata()` runs on task 0 only, so concurrent writers cannot truncate the same files; and every log line (`log_message()` and `log_io_error()`, through their shared emitter) carries a `task <n>:` prefix when `NTask > 1`. A vertical run also marks each partition in flight with a `<basename>_<NNN>.inflight` file in the output directory from just before its output files are claimed until they are closed (`claim_and_process_partition()`, `src/core/vertical_driver.c`), so the partitions an aborted multi-task run or a killed process left mid-write keep their marker; `--skip` redoes any marked partition, skips an unmarked one whose files all exist, and is fatal on an unmarked one with only some of its files.
- **Snapshot modules.** A `post_snapshot` module sees only its task's rows; see [Snapshot Callback Contract](#snapshot-callback-contract) for the collectives and the `snapshot_distribution` declaration.
- **Measured** with each forest weighted by its rows in the widest slab, not by its peak occupancy, which is the driver's weighting. On `micro-uchuu-horizontal` (440,651 forests, 22,580,924 halos) at `-np 4`, on one 32-core macOS host with Open MPI 5.0.9, the widest slab split into four ranges of 155,340 halos; per-task peak RSS was 0.53–0.73 GB against 2.24–2.45 GB for serial runs of `sage16`, `sham` and `hod` (the largest task at 28–30% of serial), and wall-clock fell from 41.32, 8.49 and 6.26 s to 11.24, 2.25 and 2.34 s. The serial side is a build that predates distribution, and the output was bitwise identical to it. The `sham` runs were made with the package's earlier matching module, since replaced; its present modules have not been run distributed on this box. At `-np 4` wall-clock and per-task memory both fell, but the job's total memory did not (the four `sage16` task peaks sum to 2.63 GB against 2.45 GB serial), because the tasks together still hold every row plus per-process overheads.
- **Proof.** The acceptance predicate is per-`UniqueGalaxyID` byte equality of every field, tree and created rows, every output snapshot, between a serial non-MPI build and an MPI build at 1, 2, 3, 4 and 8 tasks, with no tolerance (the one documented exception is the last-bit difference `module_snapshot_sum_f64` may show in a log line). `make tests-distributed` proves it on the committed `forest_blocks` fixture for `halos-only`, `sage16`, `sage26`, `sham` and `hod`, and for an `array-fixture` leg (a `halos-only` test build whose framework fixture writes the per-snapshot array `TestFixtureHistory` and creates records, so the array is compared on tree and created rows and its serial reference is checked against the fixture's rules), and runs the collectives' MPI control test and `sham`'s test of a completeness floor found over three tasks (each leg also records, as a `timestep_scheme_<leg>` marker, that its serial run recorded the scheme its run file declares: `sage26` dynamic, every other leg fixed; a run restricted with `--only` ends `PARTIAL: tests-distributed (legs <the legs run> only; ...)` with exit status 3); non-MPI unit builds compile only the serial paths, so the MPI paths are proven by that gate. Task diagnostics inside the sage16 modules print task-local rows; the reader's link diagnostics print snapshot rows (`row_lo + i`).

### Chunked sweeps

`input.forest_chunks: G` (`MimicConfig.ForestChunks`, default 1) bounds a task's memory by a size the run file chooses rather than by the widest slab the dataset produces. It works on one task or under MPI, with the same precondition as distribution: a forest-blocked version 3 dataset. A forest is never split, so the largest forest's peak occupancy over all slabs is a floor on what any `(NTask, G)` achieves (its share of the widest slab is the measured example below).

- **The chunk is the range unit.** Each task's forest range is divided into `G` contiguous sub-ranges, its chunks, and the task runs the whole snapshot loop once per chunk, in order, loading only that chunk's rows of every slab. A chunk is the same object a task's range is (a contiguous forest range whose rows are one contiguous range of every slab), so links never leave it, inheritance stays pull-based inside it, created records marshal inside their host's segment, and the rebase of [Distributed operation](#distributed-operation) applies unchanged to the chunk's range.
- **Two-level partition.** The task cuts are exactly those of a distributed run, so `G` never changes which forests a task owns or which rows its partition files hold. Each task's range is then cut into `G` chunks by the same minimum-makespan algorithm over that range's peak occupancies (`horizontal_partition_cut()`), so a run of forests that hold few rows in the widest slab but many later is spread over chunks instead of sharing one that swells late. `struct HorizontalForestPartition` carries `nchunk`; its `forest_cuts` hold `ntask·nchunk + 1` entries and its `row_cuts` hold `snapshot_count × (ntask·nchunk + 1)`, row-major by snapshot, so range `t·nchunk + c` is task `t`'s chunk `c` and entry `t·nchunk` is task `t`'s first cut (`horizontal_partition_range_count()` is `ntask·nchunk`). `G = 1` reproduces the task tables entry for entry, and on one task the `G` chunks are the ranges `G` tasks would own, so a serial run at `forest_chunks: G` loads exactly the rows `mpirun -np G` loads, one range at a time. Trailing chunks may be idle. A chunked run on one task computes the partition on that task and broadcasts nothing; under MPI the larger tables are broadcast from task 0.
- **The per-chunk loop.** `horizontal_sweep_chunk()` runs the snapshot loop for `range = task·nchunk + c`: row ranges, `identity.row_offset`, the rebase, the coverage check, sizing and the ceiling all use the chunk's rows. Every generation is released by the end of a chunk's sweep (a still-retained generation is fatal, naming the chunk); the spare pools, the FoF workspace and the scratch carry over to the next chunk. Modules are initialised and cleaned up once per process, and no shipped FoF module keeps cross-snapshot state, so returning to snapshot 0 for the next chunk changes nothing a module sees.
- **Per-chunk accounting.** The retention accounting, `horizontal_require_generation_fits()`, the ceiling and the in-sweep warning are the chunk's: a generation's footprint is computed from the chunk's local counts, plus the resident capacity of every galaxy pool, active and spare (a released pool keeps its capacity, so spare capacity carries an earlier chunk's high-water mark into later chunks), plus the partition tables, with the same exclusions. The run's `R` term and `max_retained_*` are maxima over chunks. `rows_per_unit` stays the global largest slab and `row_offset` is the chunk's first row (`row_cuts[s][range]`), so created-record ids are the same at every `G` and every task count.
- **Per-visit output and the registry.** The output layout is unchanged at every `G`: the same partitions, names, master links and `TotHalosPerSnap`. A partition is created, with its empty `Galaxies` table and per-file `RunProperties`, when chunk 0 reaches its snapshot; each later chunk reopens it read-write (`reopen_hdf5_output_file()`) and appends through the batched `H5TBappend_records` path; the last chunk stamps `TotHalosPerSnap` and finalises it. A chunk with no rows at a snapshot still takes its turn, so an empty partition is still created and finalised. At most one writable output file is open at a time. Chunks are ascending row ranges and the sweep visits FoF groups in row order, so a partition's rows are in the same order at every `G`. The cleanup registry is an allocation-free table with one in-flight slot per requested output snapshot: a partition is armed at creation and released at finalisation, so under `G > 1` a failure removes every partition of the failing task that is not yet final, while partitions finalised earlier survive.
- **The snapshot scope is refused.** A chunked sweep never holds a whole snapshot's population at once, within a task or collectively, so `modules.post_snapshot` with `forest_chunks > 1` is rejected at configuration time, naming the phase, the first module and the chunk count. Principle 4 defines the snapshot scope's determinism over the complete population and the collectives synchronise tasks at one moment, which sequential chunks never share. The matching modules of `sham` therefore need `forest_chunks: 1`, and so does `hod_populate` whenever its whole-box audit (its `post_snapshot` phase) is configured; `sage16`, `halos-only` and `hod_populate`'s full-halo step alone are chunkable.
- **Startup refusals and logging.** A chunked run applies the not-forest-blocked refusal exactly as a distributed one, with messages naming both the task count and `input.forest_chunks`; a serial `G = 1` run never runs the checks. At `G > 1` task 0 logs the partition (`Chunked horizontal partition` on one task, `Distributed horizontal partition` with more than one rank, each naming the chunk count), each chunk's forest range, peak weight (its forests' summed peak occupancies, which bound its rows in every slab, where the widest slab alone would under-weigh forests that grow late) and rows of the widest slab, and each chunk's sweep opens with one `INFO` line naming it; the `Loaded snapshot` row note names the chunk and the progress bar spans `snapshot_count × G` steps. At `G = 1` the log carries none of these chunk lines. The width messages name `input.forest_chunks` as the lever.
- **The floor.** A forest is never split, so the largest forest's peak occupancy over all slabs bounds what any `(NTask, G)` saves; measured as its share of the widest slab: 1.60% on micro-Uchuu, which leaves room to chunk nearly linearly (see the measured bullet below), and [61.86% on Shin-Uchuu's percolation super-forest](../simulations/shin-uchuu-ascii-horizontal/README.md#largest-forest-in-the-widest-slab) in the uncut dataset, which neither distribution nor chunking can bring below that forest's own rows. The driver never splits a forest, so Shin-Uchuu's production dataset splits it in the data instead: every forest is partitioned into its z = 0 FoF groups, and the largest forest then holds 126,380,326 halos, peaking at 3,415,844 rows at snapshot 31. Measured on it, one task at `forest_chunks: 128` ran `sage16` at a peak RSS of 6.170 GB (6,170,116,096 B) against the 10 GiB usable budget of the 16 GiB laptop class: a **proxy** (a Mac measurement under `MallocLargeCache=0`), the laptop acceptance only when a laptop of that class runs it. On the cut subset, `forest_chunks: 8` and `mpirun -np 4` give galaxies bitwise identical to the serial run, and chunking in 8 lowers the peak RSS (measured under `MallocLargeCache=0`) of `halos-only` from 9.012 to 1.503 GB and of `sage16` from 9.712 to 1.777 GB. A dataset that fails the forest-blocking check is not chunkable.
- **Measured** with each forest weighted by its rows in the widest slab, not by its peak occupancy, which is the driver's weighting. On `micro-uchuu-horizontal` (widest slab 621,360 halos), with the shipped run files and serial builds on one macOS host, single runs at `G` = 1, 2, 4, 8 peaked at 2.452, 1.215, 0.577 and 0.307 GB for `sage16` and 4.998, 3.701, 2.477 and 1.453 GB for `halos-only`, with wall-clock within about 6% of `G = 1`, and every run bitwise identical to `G = 1`; at `-np 2` with `forest_chunks: 2` the ranks peaked at 0.615 and 0.772 GB (`sage16`) and 2.288 and 2.238 GB (`halos-only`). Those default-allocator figures overstate the working set: macOS libc's large-allocation cache keeps freed generation buffers mapped, and `halos-only`, which turns a generation over every tenth of a second, accumulates them fastest. With the cache disabled (`MallocLargeCache=0`), output still identical, peak RSS was 0.655 and 0.097 GB (`halos-only`) and 0.698 and 0.102 GB (`sage16`) at `G` = 1 and 8, within 15% of the accounted retention (0.738 and 0.093 GB; 0.810 and 0.099 GB) and falling nearly as `1/G` (0.15 at `G = 8`). On Linux, glibc returns blocks above its mmap threshold (up to 32 MiB) to the kernel on `free`, so default peak RSS is expected to track the cache-disabled figures at `G = 1` and may retain some at large `G`, where chunk buffers approach that threshold; that is an expectation from glibc's documented behaviour, not a measurement.
- **Proof.** `make tests-distributed` also runs chunked serial legs at `forest_chunks` 2, 3 and 8 and MPI legs at `-np 2 × 2` and `-np 3 × 3` for `halos-only`, `sage16`, `sage26`, `hod` (through a run file without the snapshot audit) and the `array-fixture` leg, requiring per-`UniqueGalaxyID` identity with the `G = 1` run (and, on every chunked leg, serial and MPI, the same partition row order, the MPI task partitions concatenated in task order; the MPI legs also get the task-layout checks), and checks that `sham` and the shipped `hod` run file are refused. The fixture integration test `test_chunked_sweep.py` covers `halos-only` serial identity at `forest_chunks` 1, 2, 3, 8 and 2 with `--compress`, idle chunks, the chunk log lines and the failure window.

### The cross-format identity gate

The gate proves the two drivers agree: for every output snapshot, the same set of `UniqueGalaxyID`s and per-ID bitwise-identical fields, aggregated across every output partition, with no tolerance of any kind. It compares `micro-uchuu-ascii` read vertical against `micro-uchuu-ascii-horizontal` read horizontal, under **both** models (`halos-only`, then `sage16`) and **both** timestep schemes (fixed, then dynamic).

- **Comparator** — `scripts/compare_cross_format_identity.py`: one implementation of the frozen algorithm (duplicate-ID assertion, then ID-set equality, then per-field raw-byte comparison). Its own adversarial self-test is `tests/scientific/test_compare_cross_format_identity.py`, which runs on every default-pair suite: it synthesises tiny HDF5 runs and checks that the comparator reports each kind of disagreement, and separates unreadable input (exit 2) and a failure of the comparator itself (exit 3, a traceback) from a real difference (exit 1). Run it after any comparator change. The default mode pairs every compared row by `UniqueGalaxyID`; `--match-by-catalogue-id` pairs tree rows by `MostBoundID` within a snapshot and `--match-created-by-lineage` pairs created rows by their birth host's `MostBoundID` and creation ordinal (both with int64 sort keys), and in those two modes each paired `UniqueGalaxyID` must keep its partner from one compared snapshot to the next (16 B per pair held between snapshots), a check that cannot see an id relabelled identically in both runs or across a snapshot where it is not paired. A run directory must hold its master file and exactly the partitions that master links, and the cut report (`--cut-record`) requires the record's dataset identity to match one of the two sidecars and the runs to carry `UniqueCentralGalaxyID`; each is an input error (exit 2). The module docstring states the memory per compared row, which the self-test's memory case pins.
- **Harness/test** — every gate is a thin package-local file, `simulations/<package>/_tests/scientific/test_cross_format_identity.py`, holding one `GatePackage` (the vertical and horizontal packages, file range, format version, `source_format`, `column_mapping_sha256`, `links_adjacent`, halo, forest and gap census, models, schemes) over the shared harness `tests/framework/parity_gate.py` (`ParityGate`). Being package-local, a gate is registered by the scientific-tier test registry only when its package is selected. The harness builds each `{model} × {vertical, horizontal}` pair in its own git worktree at the one HEAD it captures up front (never touching the ambient tier build), pins the dataset's provenance, checks the run files against HEAD, and for every leg asserts that both runs recorded `RunProperties/TimestepScheme` equal to the leg's scheme before running the horizontal worktree's copy of the comparator. A gate whose vertical side reads a dataset other than its package's own `snapshots` (the reverse direction, a vertical package whose files were converted from a horizontal dataset) names it through `GatePackage.vertical_dataset`, a (directory, first file, last file) triple, beside `horizontal_dataset`: `ParityGate` then runs a scratch variant of the committed vertical run file that adds exactly `input.simulation_dir`, `input.first_file` and `input.last_file` (`vertical_dataset_variant`), diffs the horizontal run file against the committed vertical one and checks the variant separately as the committed file plus those three keys, and takes the dataset stage's inventory from the conversion directory's `manifest.json` instead of the dataset's `forests.h5` (which names the original source files, not the converted ones), requiring the manifest's dataset identity and file list to equal the horizontal dataset's and the files the vertical side reads. `GatePackage.header_source_format` pins the dataset header's `source_format` apart from the vertical package's `tree_type` when the two differ. A gate whose horizontal side reads a dataset other than its package's own `snapshots` names it through `GatePackage.horizontal_dataset`, and `ParityGate` threads it itself: the presence check, the horizontal run file's `dataset_variant` (`<stem>_dataset.yaml`, which sets `simulation_dir` and `snapshot_list_file` to the named dataset and the worktree's a_list), the expected snapshot files, the recorded file range and `SimulationDir` of each leg, and the run-file comparison against the vertical file. A leg's run file is taken through `fixed_variant` for a fixed leg and `dynamic_variant` for a dynamic leg (the same two helpers build the reference identity test's legs): a run file declaring no `TimestepScheme` runs as it is in the fixed leg and, in the dynamic leg, as a scratch copy with one line `TimestepScheme: dynamic` added after its `SubSteps:` line; a run file declaring one scheme (exactly one line starting `TimestepScheme:`, parsing as `fixed` or `dynamic`) runs as it is in that scheme's leg and, in the other leg, as a scratch copy with that one line set to the other scheme and every other line, `MinDynamicSubsteps` and `MaxDynamicSubsteps` included, unchanged; a doubled line, an unknown value, or a key and a line that disagree is refused. The pure run-file helpers (`fixed_variant`, `dynamic_variant`, `declared_timestep_scheme`, the function both variant helpers call to read a run file's declared scheme, `range_override_variant`, `dataset_variant`, `vertical_dataset_variant`, `assert_horizontal_run_file_diff`) and the named-dataset threading are covered in the core tier by `tests/integration/test_parity_gate_helpers.py`, which reaches `declared_timestep_scheme` through the two variant helpers' cases rather than calling it directly, and which also covers `tests/framework/fs.py`'s `remove_tree` (a scratch-tree removal that retries once and refuses a tree that remains). The `micro-uchuu-ascii-horizontal` gate subclasses `ParityGate`: it runs `sage16` only after both `halos-only` legs pass, requires the vertical run to write several partitions, and appends Stage 8, which re-proves the vertical path byte-identical against the `BASELINE_COMMIT` reference; it gains from the harness the provenance stage (format version, `links_adjacent`, forest and halo totals and, for version 3, the gap census and conversion inventory), the per-use comparator re-check, the `TimestepScheme` guard and the leg-verdict stage.
- **How to run it** — `make MODEL=halos-only SIMULATION=micro-uchuu-ascii-horizontal tests-scientific`, on a machine holding both the `micro-uchuu-ascii` and `micro-uchuu-ascii-horizontal` datasets. This is a **manual, dataset-present operation**: it is not part of the default-pair suite or CI, takes on the order of hours (four builds, nine full runs), and fails loudly rather than skipping when a dataset is absent.

Each version 3 horizontal package but `shin-uchuu-ascii-horizontal` carries its own gate over the same harness, comparing it against the vertical package of its own source format (that package's subset gate is kept, with its vertical package, on the `shin-uchuu/ascii-validation` branch), and the vertical package `shin-uchuu` carries the reverse gate: `simulations/mini-millennium-horizontal/_tests/scientific/test_cross_format_identity.py` runs six legs, `{halos-only, sage16, sage26} × {fixed, dynamic}`, `simulations/micro-uchuu-ascii-horizontal/_tests/scientific/test_cross_format_identity.py` runs all four `{halos-only, sage16} × {fixed, dynamic}` legs, and `simulations/shin-uchuu/_tests/scientific/test_cross_format_identity.py` runs the same four legs in the reverse direction, vertical `shin-uchuu` (the cut trees converted to L-Halo binary) against horizontal `shin-uchuu-ascii-horizontal`, over the cut Shin-Uchuu subset (a plain `ParityGate` with `vertical_dataset` and `horizontal_dataset` both set: it runs the comparison only when `MIMIC_SHIN_UCHUU_CUT_SUBSET_LHALO` names the subset's L-Halo conversion directory, holding its `file_plan.json` and `manifest.json`, and `MIMIC_SHIN_UCHUU_CUT_SUBSET_DATASET` the horizontal dataset it was converted from, and otherwise checks, without data, that its pins name the subset and that each committed run file's variants differ from its counterpart in exactly the authorized keys), and the four `halos-only`-gated version 3 packages — `micro-uchuu-horizontal`, `micro-uchuu-hdf5-horizontal`, `millennium-horizontal` and `mini-uchuu-horizontal` — run the two `halos-only` legs, pinning the dataset's provenance (format version, `source_format`, `column_mapping_sha256`, `links_adjacent`, halo, forest and gap totals, longest span, the `forests.h5` source-file inventory, and the file range recorded by both runs). They use the same comparator unchanged and fail, never skip, when data is missing or is not the pinned conversion (the `shin-uchuu` gate skips while either `MIMIC_SHIN_UCHUU_CUT_SUBSET_LHALO` or `MIMIC_SHIN_UCHUU_CUT_SUBSET_DATASET` is unset and fails on a conversion directory without a readable `file_plan.json` and `manifest.json`). Each horizontal package's `_tests/integration/test_schema_conformance.py` is likewise one `SchemaPackage` over `tests/framework/schema_conformance.py`; `shin-uchuu` ships `_tests/integration/test_fixture_halo_identity.py` instead, which proves its committed fixture says what its source dataset says. Run the parity gates with `make MODEL=halos-only SIMULATION=<package> tests-scientific` and the integration tests with `make MODEL=halos-only SIMULATION=<package> tests-integration`.

### Converting Trees to Horizontal Input

The converter, `convert/mimic-convert/`, is an offline Python tool that sits beside `plot/mimic-plot/` rather than inside the executable: it turns a simulation's forest-ordered trees (L-Halo binary, Consistent-Trees forests-HDF5 or Consistent-Trees ASCII) into the snapshot-major horizontal HDF5 dataset the `horizontal_hdf5` reader consumes. `convert_trees.py` is the one converter: it writes `format_version = 3`, lossless, keeping skipped-snapshot links, int64 indices and each source's native units and precision. It is not linked into `mimic`; the runtime depends only on the format specification, not on the converter's code.

A developer needs the converter when bringing a simulation to the horizontal driver. The workflow has four parts:

1. **Profile.** Convert the trees under a package profile, `simulations/<package>/converter_columns.yaml`, kept in the vertical package that already reads the source. It selects the columns and fixes the mapping whose `column_mapping_sha256` the dataset records.
2. **Package.** Create a horizontal simulation package whose `halo_properties.yaml` matches the dataset's `/schema` group — type, units and `h_convention` of every declared field — with `input.tree_type: horizontal_hdf5`, `input.processing_order: horizontal` and a `snapshots/` link to the converted dataset. There is one package per simulation and source format, because the dataset keeps its source's native units: a package built from L-Halo binary and one built from forests-HDF5 are different packages even for the same simulation.
3. **Schema conformance.** Add `_tests/integration/test_schema_conformance.py`, one `SchemaPackage` over `tests/framework/schema_conformance.py`, which checks the package's declarations against the dataset's `/schema`.
4. **Parity gate.** Add `_tests/scientific/test_cross_format_identity.py`, one `GatePackage` over `tests/framework/parity_gate.py`, comparing the horizontal package against the vertical package of the same source format over the same files (see [The cross-format identity gate](#the-cross-format-identity-gate)), and run it with `make MODEL=halos-only SIMULATION=<package> tests-scientific` on a machine holding both datasets.

Conversion evidence is not runtime evidence. The converter's validation battery (`convert_trees.py validate`) and the acceptance harness's comparisons against the source's own reader establish that a dataset faithfully represents its source; only a passing parity gate establishes that the horizontal driver reproduces the vertical result on that route, and a route is listed as supported in the specification's [V3 Runtime Support](../convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md#v3-runtime-support) table only on that basis. Record the conversion command, converter commit and profile checksum in the package README so the gate's pinned provenance can be reproduced.

Beside `convert_trees.py` the converter directory ships the tools that work on a finished dataset or on its forests: `convert_trees.py validate --bounded`, the producer battery's bounded mode for datasets whose links are adjacent (the default external-sort mode validates every dataset; `convert_trees.py` exits 1 when a battery fails and 2 when a command is refused); `rewrite_trees.py`, which reads a version 3 dataset slab by slab and writes another, with `cut` rewriting it under a declared cut table and `noop` as its self-test; `forest_census.py`, which measures a dataset's forests and builds the cut table the rewriter applies; `convert_trees.py ingest --cut-table`, which converts a Consistent-Trees ASCII catalogue directly into its cut form; and `convert/mimic-convert/tests/tools/transform_ascii_fixture.py`, which writes a small ASCII fixture's cut form so the unmodified C reference reader reads the cut catalogue, the independent check of a cut. The converter manual covers the bounded mode, the rewriter and the census; the last two tools are described in their own docstrings.

**The reverse direction.** `write_vertical_trees.py` (`plan`, then `convert`) turns any forest-blocked version 3 dataset, whatever its source route, into L-Halo binary trees for the vertical driver, for a dataset whose vertical form cannot be made from its catalogue. It derives the on-disk record from the target package's `halo_properties.yaml` (C layout, trailing padding included), cuts the forests into files of contiguous `ForestIndex` ranges, writes each forest in `HaloRankInForest` order with links remapped to forest-local ranks (a link that leaves its forest is refused), and writes and re-reads every file before renaming it, with a manifest and resume. Because forests keep their `ForestIndex` and halos their rank, the vertical driver's `UniqueGalaxyID` equals the horizontal driver's on the same dataset. The vertical package is created like a horizontal one, with the roles reversed: a `halo_properties.yaml` that is the record, `input.tree_type: lhalo_binary`, a `snapshots/` link to the converted directory, a test-sized fixture converted by the tool, and a parity gate with `GatePackage.vertical_dataset` set (see [The cross-format identity gate](#the-cross-format-identity-gate)); `simulations/shin-uchuu/` is the worked example, and its README records the conversion. The halo-level check of a conversion is the acceptance harness's `compare` against the C dump of the converted files.

Commands, routes, field selection and restart behaviour are in the converter manual, [`convert/mimic-convert/README.md`](../convert/mimic-convert/README.md); the on-disk contract is [`convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md`](../convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md). `simulations/mini-millennium-horizontal/` is the worked example: its README records the conversion, and its `_tests/` holds the schema-conformance test, the six-leg parity gate against `mini-millennium`, and small committed fixture datasets.

---

## The Bench

The bench, `bench/mimic-bench/`, is an offline Python tool that sits beside `plot/mimic-plot/` and `convert/mimic-convert/` rather than inside the executable: it calibrates a model package against observations, from verified Mimic runs kept in a run store to an emulator, sensitivities, a non-implausible region and posterior, and a best point checked on the real model. It is not linked into `mimic`, and Mimic's runtime knows nothing of it. It depends on things Mimic owns, and a change to any of them can break it without breaking anything else: the run-file interface (the keys it writes and the `RunProperties` and `metadata/version_info.json` fields it verifies), the output schema and `plot/mimic-plot/hdf5_reader.py` and `output_schema.py`, which it imports from the checkout, `observations/mimic_observations.py`, and each model package's `parameter_ranges.yaml`. Its package names no model, parameter, property or paper; keep it that way, with model-specific choices in a calibration spec, a fit or check definition, or an extension file. Everything else (a calibration from start to finish, the commands, the spec, the run store, extension files, what invalidates what and the limits) is in the bench manual, [`bench/mimic-bench/README.md`](../bench/mimic-bench/README.md), and the stored files' fields and each command's refusals are in [`bench/mimic-bench/REFERENCE.md`](../bench/mimic-bench/REFERENCE.md); writing a statistic kind, a target kind, an error model or a new package's calibration files is the subject of [Extending the Calibration Instrument](#extending-the-calibration-instrument); its tests are described under [Testing](#testing). The benchmark parameter sets, the parameter values a calibration found, kept with the receipt that records them, live beside it in `bench/calibrations/`.

Rules for new bench code:

- Give each rule one home: the bench README for what a user needs, its `REFERENCE.md` for stored-file fields and refusals, and a docstring only for a contract the code cannot show.
- Write no reader without a writer, and no compatibility code for a format before a release has written it.
- Identify a stored thing by an explicit version, never by the bytes of its source.
- Have tests assert outcomes (the error class, the key or field at fault, the value), not wording.
- Put a capability a campaign needs into the product with its controls, not into a parallel campaign script.
- Run a differential structural-health check on each bench change (the `code-health` skill where it is available).

---

## Testing

Mimic uses three test tiers, plus separate converter, bench and ladder suites. Every tier runs the core tests, selected-simulation tests under `simulations/<SIMULATION>/_tests/`, and, for full-validation simulations, tests declared by the selected model package. Empty generated lists are valid; if a simulation or model has no tests in a tier, that tier still runs the core tests and exits successfully. Unit and integration tiers can each take about three minutes; scientific validation is usually shorter, around tens of seconds for the shipped configuration. The quick-reference version of this section is [tests/README.md](../tests/README.md).

| Tier | Command | Scope |
| --- | --- | --- |
| Unit | `make tests-unit` | C unit tests for core functions, selected-simulation fixtures, selected-model modules, and infrastructure |
| Integration | `make tests-integration` | End-to-end Python tests for core workflows, selected-simulation fixtures, and selected-model modules |
| Scientific | `make tests-scientific` | Core scientific contracts plus selected-simulation and selected-model scientific regressions |
| Converter | `make tests-converter` | The converter's stdlib-unittest suite (`convert/mimic-convert/tests/`), run through `tests/framework/unittest_runner.py` so each test case emits a marker |
| Bench | `make tests-bench` | The bench's stdlib-unittest suite (`bench/mimic-bench/tests/`), run through the same runner |
| Ladder | `make tests-ladder` | The ladder experiment's stdlib-unittest suite (`experiments/lab-ladder/tests/`), run through the same runner |

Run `check-docs`, `validate-modules` and the three tiers:

```bash
make tests
```

`make tests` also leaves out the plotter's unit tests (`plot/mimic-plot/tests/test_*.py`, which need no Mimic output); CI runs them.

`make tests` does not run the converter suite, which takes about 6 min; CI does. Run `make tests-converter` by hand when a change touches `convert/mimic-convert/` or a Mimic file the suite reads, builds or runs through: `src/` (drift guards read `src/core/core_properties.yaml` and `src/io/vertical/read_ctrees_hdf5.c`; the acceptance tests compile core, util and vertical-reader sources through `tests/unit/tools/build_topology_dump.sh`), `scripts/`, the `Makefile`, `models/halos-only/`, `tests/unit/tools/`, `tests/framework/` (the marker runner), or a simulation package's metadata or `_tests/` fixtures.

`make tests` does not run the bench suite either, which takes about 7 min; CI does. Run `make tests-bench` by hand when a change touches `bench/`, the run-file keys the bench writes or verifies (`modules.parameters`, `output.output_directory`, `output.output_filename`, `output.output_format`, `output.snapshot_list`, `input.first_file`, `input.last_file`, `SubSteps`, `model.name`, `simulation.name`), the `RunProperties` or `metadata/version_info.json` fields it verifies, the output schema (`metadata/output_schema.json`), or `plot/mimic-plot/hdf5_reader.py` or `plot/mimic-plot/output_schema.py`, which it imports, or `observations/mimic_observations.py`, which it also imports. Most of its tests need no Mimic run; the three classes that run `./mimic` (`TestVerificationWithMimic` in `test_capture.py`, `TestStoreWithMimic` in `test_store.py` and `TestBenchmarkWithMimic` in `test_benchmark.py`, all under `bench/mimic-bench/tests/`) skip, with a stated reason, unless it is built for `sage16` on `mini-millennium` (read from `./mimic --build-info`) and the mini-Millennium trees are present, so build `make MODEL=sage16 SIMULATION=mini-millennium` first for the whole suite to exercise them (the suite is described in the [bench manual](../bench/mimic-bench/README.md#controls-and-tests)).

`make tests` does not run the ladder suite either, which takes about 3 min and needs no Mimic build and no merger-tree data (its driver tests run a stand-in repository and a stand-in Mimic) but needs `git`, `make` and PyYAML, numpy, h5py and matplotlib; CI runs it. Run `make tests-ladder` by hand when a change touches `experiments/lab-ladder/` or a Mimic file outside it that the suite reads:

- **The shipped run files `models/sage16/input/sage16_<box>.yaml` and `models/sage26/input/sage26_<box>.yaml`, for `<box>` in `mini-millennium`, `millennium` and `mini-uchuu`.** The run files under `experiments/lab-ladder/runfiles/` are generated from them (every module entry, parameter value and timestep key, and the output snapshot list) and committed, and `test_committed_run_files_are_what_the_generator_writes` (`experiments/lab-ladder/tests/test_generate.py`) compares them with a fresh generation byte for byte. So editing a shipped run file, in any value or in the order of an entry, fails the suite until the ladder's run files are regenerated: run `python experiments/lab-ladder/generate.py` (`--check` says whether they are out of date) and commit the result with the edit. The `check-runfiles` checks (`checks.py`) and the reducer, which reads `GlobalBaryonFraction` from the `sage16` files, read the same six files.
- **`simulations/<box>/simulation_info.yaml` for the same three boxes:** `input.first_file` and `input.last_file` (the whole box, which every generated run file requests, so a change needs the same regeneration), `simulation.box_size.value` and `simulation.cosmology.hubble_h` (the tests pin all four).
- **`observations/mimic_observations.py` (`read_table`, `convert_log_mass`, `convert_density`) and the `baldry2008_smf` table and sidecar:** the columns `log10_mass`, `phi`, `sigma_phi`, `phi_min`, `phi_max` and `n_gal`, each column's `h_power`, `table_h`, and the table's values (a test pins a converted row).
- **What a run writes, as the checks and the reducer read it:** in the master file's `RunProperties`, the attributes `FirstFile`, `LastFile`, `BoxSize`, `Hubble_h`, `UniqueGalaxyIDMultiplier`, `SubSteps`, `TimestepScheme`, `MinDynamicSubsteps`, `MaxDynamicSubsteps`, `ModelName`, `SimulationName` and `RunEndTime`, the `Redshifts` dataset, the `EnabledModules` table (`module_name`, `phase`, `processing_mode`), the `Parameters` table (`param_name`, `value`), the `FieldMetadata` table (`field_name`, `units`: `Type` and `UniqueGalaxyID` dimensionless, the masses `1e10 Msun/h`, `StarFormationRate` `Msun/yr`) and the `RunProperties/Version` attributes `version`, `git_commit`, `git_branch`, `git_date` and `build_date`; the per-file `Snap%03d/Galaxies` datasets with the fields `Type`, `UniqueGalaxyID`, `Mvir`, `CentralMvir`, `StarFormationRate`, `StellarMass`, `HotGas`, `ColdGas`, `EjectedGas`, `ICS`, `BlackHoleMass` and `CGMgas`; the `model_NNN.hdf5` naming; `metadata/version_info.json` (`version`, `git_commit`, `git_branch`, `build_date`, `run_date`, `parameters.parameter_md5_checksum`, `parameters.file_path`), `metadata/output_schema.json` (`source_md5`), and the run-file copy and `simulation_info.yaml` in `metadata/`; and the two driver messages for a skipped tree file (`Missing tree` and `are missing and were skipped`, `src/core/vertical_driver.c`). The committed HDF5 baseline `tests/data/output/baseline/hdf5/model_000.hdf5` (snapshot 63) is read by `test_mimics_own_output_is_read`, so a regenerated baseline must keep those fields.
- **`tests/framework/unittest_runner.py` and `markers.py`** (the marker runner), `scripts/lib/test_tally.sh` and the `tests-ladder` recipe in the `Makefile`.

The ladder's driver also runs `make MODEL=<package> SIMULATION=<box>` and `./mimic --compress <run file>`; the suite does not exercise them, so a change to either is checked by running one rung (the ladder README, *What you need*).

A change that must not move a result (an optimisation, a build-flag change, a refactor) is gated by `make tests-reference-identity REFERENCE_COMMIT=<hash>`, a manual test that builds an ancestor commit and HEAD and requires per-`UniqueGalaxyID` byte identity, with the same files, HDF5 objects, attributes and metadata, on real mini-Millennium under both drivers, for `halos-only`, `sage16` and `sage26` (or the models `REFERENCE_IDENTITY_MODELS` selects, as a comma-separated list), with fixed and dynamic timestepping; the reference must carry the selected packages with run files identical to HEAD's (for `sage26`, at or after the last commit that changed `models/sage26/input/sage26_mini-millennium.yaml` or `sage26_mini-millennium-horizontal.yaml`, which `git log -1 -- <the two files>` names) (a reference from before `MinDynamicSubsteps` was recorded in `RunProperties` is accepted: the comparison names that one attribute, held by HEAD alone, as allowed), and the gate needs the `snapshots` data links and no uncommitted edit under `src/`, `models/`, `simulations/`, `scripts/` or the `Makefile` ([tests/README.md](../tests/README.md) describes it). A run that selects a subset of the models ends with `PASS: tests-reference-identity [models: <list>; N of 12 legs] (log: ...)`, and a refused selection prints a `REFUSED: tests-reference-identity:` line and exits 2 with no log. The gates' shared comparison (`tests/framework/parity_gate.py`) treats the `source_md5` of `metadata/output_schema.json` as build provenance, not content: it digests the generator and its inputs, so it changes when the generator's bytes do while the schema stays put. Two schemas that differ are permitted, under one fixed label, only when they are equal apart from `source_md5` and each side's value equals the digest its own build generated; any other difference, a wrong digest or an unknown digest is an error. The rule has no commit key and no expiry and applies to every caller of `compare_outputs()` whose `metadata_delta` hook does not judge the file first; the disabled-mode battery's hook does, and keeps a `source_md5` change alone an error.

The rate mode's identity predicates are gated by `make tests-rate`, a manual battery (`tests/manual/run_rate_battery.py`, never globbed by the registry) that builds its own pairs and needs MPI and no data outside the repository (its cross-driver leg runs on the committed `tests/data/input/trees_063.0` and a conversion of it made by the battery). On the rate fixtures it proves that a rate phase's output is byte-identical across the vertical and horizontal drivers, across task and chunk counts, across every order of the rate modules and with records created, with a transfer that satellites take out of the central active in every leg, and for `sage16rate` and `sage26rate` that their shipped mini-Millennium run files give the same galaxies under both drivers on that tree file. Each leg's compared-case count is gated, and any FAIL, ERROR, SKIP or NA marker fails the target. The battery leaves a test build behind, so rebuild with `make` afterwards. The CI `horizontal-v3` job runs it with `MPIRUN="mpirun --oversubscribe"`. The integrator's cost driver is separate: `python3 tests/manual/run_rate_cost.py` (standard library only, needs a built tree). [tests/README.md](../tests/README.md) describes the battery in full.

To see only warnings, failures, skipped tests (those that should run but cannot), and final suite outcomes, add the `summary` goal modifier (e.g. `make tests summary`).

Summary mode works by filtering for structured result markers. Every test emits one of:

```text
MIMIC_RESULT: PASS <test_name>
MIMIC_RESULT: FAIL <test_name> [-- <reason>]
MIMIC_RESULT: SKIP <test_name> [-- <reason>]
MIMIC_RESULT: NA <test_name> [-- <reason>]
MIMIC_RESULT: WARN <test_name> [-- <reason>]
MIMIC_RESULT: ERROR <test_name> [-- <reason>]
```

SKIP and NA are different promises. SKIP means the test applies to the selected `MODEL`/`SIMULATION` pair but cannot run here (HDF5 not built, data or fixtures missing, `mimic` not built), so it must stay visible. NA (not applicable) means the test does not apply to the pair at all, a deterministic consequence of the selection (a horizontal-only case under a vertical package, or a fixture built for a different compiled package). Neither is a failure.

Summary mode filters structured markers directly: pass and NA markers are suppressed, while fail, skip, warning, and error markers are shown. NA lines stay in the full log and are counted, so a test that disappears into NA is still auditable; a gate that must run a case treats NA as a failure, as it does SKIP. The filter is deterministic by design, with no natural-language heuristics or exclusion lists. Each tier ends with a counts line, `<Tier> Test Summary: passed=N failed=N skipped=N n/a=N` (plus `warned=N` when non-zero, and `compile_errors=N` for the unit tier), shown in both modes just before the tier's TL;DR. It counts test cases from the markers, not test files: passed includes WARN, failed includes ERROR, and a test file or binary that exits non-zero without emitting a FAIL or ERROR marker adds one failure, so a crash never reads as zero failures. The tally and the live-or-summary running of each test file live in `scripts/lib/test_tally.sh`, shared by the Makefile recipes and `tests/unit/run_tests.sh`. The converter package stays free of any Mimic import and still runs under plain `python -m unittest discover`; `tests/framework/unittest_runner.py` is the Mimic-side adapter that runs the same discovery and prints one marker per test case (a failing `subTest` is one FAIL, and an import or fixture failure is an ERROR), followed by the failure tracebacks. A failing pre-tier check (`check-docs`, `validate-modules`) is dumped under a `=== CHECK FAILED: <check> ===` heading and silent otherwise. New tests must emit these markers:

- **C unit tests** — use `TEST_MARKER_*` macros from `tests/framework/test_framework.h`. `TEST_RUN` and `TEST_ASSERT*` emit them automatically; no per-test changes needed. To skip a test that applies but cannot run, `return TEST_SKIP_WITH("reason")`; for a test that does not apply to the selected pair, `return TEST_NA_WITH("reason")`. `TEST_RUN` emits the SKIP or NA marker and counts each separately from passes.
- **Python tests** — call `result_pass / result_fail / result_skip / result_na / result_warn / result_error` from `tests/framework` in the `main()` loop. Raise `TestSkipped` to skip a test that applies but cannot run, and `TestNotApplicable` for one that does not apply to the selected pair; the standard loop (`run_test_suite`) catches them and calls `result_skip` or `result_na` automatically.

For long-running test sessions, capture logs and check the exit code:

```bash
mkdir -p archive/test-logs
make tests > archive/test-logs/tests.log 2>&1
test_rc=$?
tail -n 80 archive/test-logs/tests.log
rg -n "^MIMIC_RESULT: (FAIL|SKIP|WARN|ERROR)" archive/test-logs/tests.log
rg -n -i "traceback|fatal|segmentation fault" archive/test-logs/tests.log
echo "exit_code=${test_rc}"
```

A non-zero exit code is a failure even if the log text looks harmless.

### Test Templates

Starting points for new tests live in `tests/framework/`: `c_unit_test_template.c`, `python_integration_test_template.py`, and `python_scientific_test_template.py`. Each template's header documents where to copy it, how to register the test, and what its tier should (and should not) validate — they are written for any model package, not just the bundled ones.

### Unit Tests

Module unit tests live in `models/<model>/modules/<module>/_tests/` and are registered in `module_info.yaml`:

```yaml
tests:
  unit: _tests/test_unit_my_module.c
```

Run a specific unit test from the repository root, naming the model and simulation:

```bash
MODEL=sage16rate SIMULATION=mini-millennium tests/unit/run_tests.sh test_unit_sage16rate_reincorporation
```

Without the two variables the default package is built, so another package's test is reported as not found.

The runner compiles tests on demand and uses generated module/test registries.

New sage16 unit tests should include the shared fixture header instead of re-declaring the common boilerplate (test counters, `reset_config()`, `ensure_modules_registered()`, `free_test_halo()`):

```c
#include "modules/_tests/sage_test_fixtures.h"
```

Model-level tests that span multiple modules live in `models/<model>/modules/_tests/` and are registered by `models/<model>/modules/_tests/module_info.yaml`.

### Integration and Scientific Tests

Run Python tests by path:

```bash
python3 tests/integration/test_full_pipeline.py
python3 models/<model>/modules/my_module/_tests/test_integration_my_module.py
python3 tests/scientific/test_scientific.py
```

Use the Python virtual environment when tests need plotting or scientific Python dependencies:

```bash
source mimic_venv/bin/activate
```

An integration test runs each distinct configuration once and makes all its assertions about that run. Declare `RUNS = SharedRuns()` (`tests/framework`) at module level and ask it for the run by name; the first request runs Mimic and later requests return the same result, and `create_test_param_file()`'s arguments (`phase_config`, `model_params`, `substeps`, `snapshot_list` and the rest) pass straight through:

```python
RUNS = SharedRuns()

def test_cold_gas_forms():
    run = RUNS.run("cooling_chain", phase_config=CHAIN, model_params=PARAMS)
    assert run.returncode == 0, run.stderr
    halos, _metadata = load_binary_halos(run.output_dir / "model_z0.000_0")
    ...

def main():
    try:
        return run_test_suite([test_cold_gas_forms], "My module")
    finally:
        RUNS.cleanup()
```

A module that acts on gas or stars needs a pipeline that supplies them (reionization, the infall budget, infall, cooling and star formation, as its physics requires). A module run alone writes zeros in every baryon reservoir, and a sign or bound check on zeros cannot fail, so assert that the field under test is non-zero in some rows before asserting a relation on it.

Each full-physics package keeps a committed baseline under `models/<model>/modules/_tests/baseline/` and a scientific test that reruns its input and compares every property of every row. The same test checks that the input's `SubSteps` and modules block equal the package run file's, so the baseline pins the pipeline the package ships, and that the fresh output holds no non-finite value and no value outside the `range:` its property metadata declares (`find_validity_violations()` in `tests/framework`). The core scientific tier makes the finite-value and range checks too, but on a run with an empty module pipeline, so a model's galaxy properties are checked only by its own baseline test.

`tests/framework` judges a field with a second dimension, whatever its width, element by element and by its dtype: `compare_halos_comprehensive` compares float elements at the scalar tolerances and integer elements exactly (a width-3 integer field is therefore exact), `validate_range` checks every element against the field's range, and `find_nonfinite` returns `((row, column), value)` examples; a comparison report labels an element `[column]`. `array_history.py` holds the row rules of the per-snapshot array fixture (a Type 0 tree row holds `s + 1` at output snapshot `s`, a tree row of another Type holds 0 there, a created row holds one non-zero element), used by `tests/integration/test_snapshot_array_properties.py` and by the distributed gate's array-fixture leg, and `gate_testing.py` holds the helpers of the tests that call the identity gates' own functions (loading a gate script by path, throwaway git repositories, refusal messages).

A package's figures are tested without a Mimic run through `tests/framework/plot_checks.py` and `plot_derivations.py`, which name no model, figure or property. The package's test files under `models/<model>/plots/tests/` bind its figure registry and a small synthetic catalogue to the generic cases (every registered figure renders, and its declared requirements match the fields it reads) and supply the package's own derivation rows: for each figure whose plotted quantity is derived, a hand-built catalogue and the points the figure must plot from it. A package that extends another's figures tests only what is its own: that the registry is the other package's, that it declares every field the figures name as an output property, and the generic cases of the modules it keeps.

### Tests on Horizontal Packages

The generic tiers run on every simulation package, and the run files they use are generated for the selected package's declared processing order: `scripts/generate_test_inputs.py` reads `input.processing_order` from the package's `simulation_info.yaml` and its `_tests/input/test_simulation.yaml` (`package_processing_order()` in `scripts/discovery.py`, which stops if the two disagree), never from the package's name. A vertical package gets binary and HDF5 run files; a horizontal package gets HDF5-only run files with no input file range, because a horizontal run cannot write binary output and its reader takes its file set from the snapshot list. The generated `manifest.json` records the processing order, the run files written and, when the tier cannot run, a `skip_reason`.

A horizontal package runs the generic tiers only on committed fixture data, which its `_tests/input/test_simulation.yaml` points at. A horizontal package without that file has no runnable test dataset, so every test that needs a generated run file skips with the manifest's `skip_reason` (a SKIP, not NA: a coverage gap stays visible) and nothing opens the production data. Each fixture is small, synthetic and rebuilt by the `regenerate.sh` beside it under the package's `_tests/data/`; it exercises the package's compiled schema, reader and driver, not its halo population.

When writing an integration test:

- Take a run from `default_run_file()` in `tests/framework/harness.py` (or let `create_test_param_file()` default to it) rather than naming `test_binary.yaml` or `test_hdf5.yaml`. It returns the binary run file on a vertical package and the HDF5 one on a horizontal package.
- A model test that mirrors the shipped pipeline, parameters or output snapshots reads them from `shipped_run_file()` (`models/<model>/input/<model>_<simulation>.yaml` of the selected pair), and takes cosmology and the last snapshot from `read_param_file(default_run_file())`, never from mini-Millennium's literals: model tests also run on the micro-Uchuu packages (`FULL_MODEL_TEST_SIMULATIONS`).
- Guard behaviour that only a vertical package has (binary output, `--skip`, an input file range, vertical input-file partitioning or a vertical reader) with `not_applicable_if_selected_package_is_horizontal("<what the test needs>")`. The argument completes the sentence "this test needs ...", so the NA reason names what is missing. The guard raises `TestNotApplicable`, which is reported as NA rather than SKIP because the decision follows from the package's kind; a missing fixture or missing data stays a `TestSkipped`. Do not hard-code an output format or a package name to decide.

The selected model's own tests run only on the vertical packages listed in `FULL_MODEL_TEST_SIMULATIONS` in `scripts/discovery.py`, never on a horizontal package, because the `sage16` module tests read the binary `model_z0.000_0` output that a horizontal run cannot write; cross-format gates cover the model and driver pairs they name. Horizontal-only modules such as `sham`'s matchers have explicit fixture tests in `make tests-snapshot-global`. Which packages ship fixtures, and the full target list, are in [tests/README.md](../tests/README.md).

---

## Development Workflow

Daily loop:

```bash
make validate-modules
make generate
make
./mimic --debug models/sage16/input/sage16_mini-millennium.yaml
make check-docs
make tests
```

Format code before requesting review or committing:

```bash
./scripts/beautify.sh
```

Use focused tests while developing, then broader tests before handing work over.

### Documentation Ownership

Keep documentation close to the decision it supports:

| File or location | Owns |
| --- | --- |
| `README.md` | Project overview and shortest viable first run |
| `docs/VISION.md` | Stable architecture principles and boundaries |
| `docs/USER-GUIDE.md` | User workflows, configuration, output, plotting, and troubleshooting |
| `docs/DEVELOPER-GUIDE.md` | Extension workflows, APIs, metadata, tests, and development practices |
| `docs/STYLE-GUIDE.md` | Naming, comments, documentation, metadata, tests, and review conventions |
| `CHANGELOG.md` | What each release changed and what it claims |
| `convert/mimic-convert/README.md` | Converter usage: converting merger trees to horizontal input |
| `bench/mimic-bench/README.md` | Bench manual: the commands, the calibration spec, fit and check definitions, the run store, what invalidates what, controls and limits |
| `convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md` | The horizontal input contract (`format_version` 3; version 2 is retained as history) |
| `models/<model>/modules/<module>/README.md` | Module-local physics contract, dependencies, parameters, events, and tests |
| Metadata and generated output | Exhaustive field lists, unit labels, module registries, and event IDs |

Prefer prose in guides when it explains decisions and tradeoffs. Prefer links to metadata or code when a list is mechanical, generated, or likely to drift.

### Code Generation

Run `make generate` after editing the default package pair, or add `MODEL=<name> SIMULATION=<name>` when working on another pair:

- `src/core/core_properties.yaml`
- `simulations/<SIMULATION>/halo_properties.yaml`
- `models/<MODEL>/model_properties.yaml`
- `models/<MODEL>/parameter_units.yaml`, if the package has one
- any `module_info.yaml`
- module layout that affects discovery

Use the same model and simulation selectors for generation, validation, tests, and build. For the default packages, plain `make generate` and `make` are enough; for a non-default pair, add the same `MODEL=<name> SIMULATION=<name>` values to each command.

To change the project default (e.g. when promoting a new model or simulation package), update `DEFAULT_MODEL` and/or `DEFAULT_SIMULATION` in the Makefile. `scripts/lib/defaults.sh` reads these values at runtime, so `scripts/benchmark_mimic.sh`, `scripts/regenerate_baseline.sh`, and `plot/mimic-plot/tests/test_plotting.sh` all pick up the new defaults automatically. Also update the `model.name` and `simulation.name` fields in the affected model input YAML files to match.

The generator and validator scripts share a few single-source helpers rather than re-implementing them per file: `scripts/discovery.py` resolves the selected model/simulation package paths, and `scripts/console.py` (Python) and `scripts/lib/colors.sh` (shell) provide the common `ERROR:`/`WARNING:` coloured console output. Colour is emitted only when stdout is a TTY and `NO_COLOR` is unset, so piped or CI output stays free of escape codes.

Generated files include:

| Generator | Inputs | Outputs |
| --- | --- | --- |
| `scripts/generate_properties.py` | `src/core/core_properties.yaml`, `simulations/<SIMULATION>/halo_properties.yaml`, `models/<MODEL>/model_properties.yaml`, `models/<MODEL>/parameter_units.yaml` (optional: the units of dimensional model parameters), and, when a galaxy property is per-snapshot, the compiled simulation's snapshot list (through `scripts/snapshot_arrays.py`) | The files listed in `PROPERTY_GENERATED_FILES` in `scripts/check_generated.py` |
| `scripts/generate_module_registry.py` | selected model `shared/module_info.yaml`, module `module_info.yaml` files, standalone module files, and the galaxy property YAML (the model's, plus the test-fixture properties in test builds), which it reads to validate `rates:` and `changes_totals` | `src/module_system/generated/module_init.c` (registration, including each rate module's transfer and observer tables, `reads_central` flag, `changes_totals` list and `rates` binding), `src/module_system/generated/event_contracts.h`, `src/module_system/generated/rate_contracts.h` (one coefficient-slot constant per transfer and the transfer counts), `tests/generated/module_sources.txt`, and `build/generated/module_registry_hash.txt` |
| `scripts/generate_test_registry.py` | core tests plus selected simulation and model test metadata | `build/generated/unit_tests.txt`, `integration_tests.txt`, `scientific_tests.txt`, and `test_registry_hash.txt` |
| `scripts/generate_test_inputs.py` | selected model and simulation package metadata | shared test run files under `build/generated/test_inputs/<MODEL>/<SIMULATION>/` |

Use:

```bash
make check-generated
```

to verify ignored generated files are current after generation.

`scripts/snapshot_arrays.py` holds the per-snapshot length rule (see [Per-Snapshot Array Properties](#per-snapshot-array-properties)) once for `scripts/generate_properties.py` and `scripts/check_generated.py`. From the `type` strings of the galaxy property files it is handed, it decides whether a per-snapshot property is declared and, if so, counts the entries of `input.snapshot_list_file` in the compiled package's `simulation_info.yaml`, refusing a missing list and a count of 0 or above `ABSOLUTEMAXSNAPS`, naming the path. When a per-snapshot property is declared, the length, the list's path and the helper's own path and bytes join the source hash of both scripts, so an edited snapshot list or an edited rule regenerates the code and `make check-generated` reports a stale build; when none is declared, the hash is computed exactly as without it.

For a per-snapshot property the generated files gain, each only when such a property is declared:

- `property_defs.h`: `MIMIC_SNAPSHOT_ARRAY_LENGTH`; the member `<base> Name[MIMIC_SNAPSHOT_ARRAY_LENGTH];` in `struct GalaxyData` and in `struct HaloOutput`; in `init_galaxy_defaults()`, a loop setting every element to `init_value` (`reset_galaxy_snapshot_accumulators()` is unchanged).
- `copy_to_output.inc`: an element-by-element copy from the galaxy member to the output member.
- `hdf5_field_definitions.inc`: one HDF5 array type per base type in use, created when `calc_hdf5_props()` builds the field types, stored in a handle list in `src/io/output/hdf5.c` and closed by `free_hdf5_ids()` at output teardown, since every output file's tables are made from the stored types.
- `hdf5_field_count.inc` and `hdf5_field_metadata.inc`: one row per array property, with the same name, units and description columns as every other property.
- `output_schema_writer.inc`: the field's `shape` as `[N]`, with its offset and size.
- `property_test_helpers.h`: element loops for the seed and compare helpers.
- `tests/generated/property_ranges.json`: the property's `length` (its `range`, when given, applies to every element; scalar and vector entries carry no `length`).

The rate tables name reservoirs by the index symbols of `reservoir_table.h`, never by literal integers, so removing or renaming a reservoir a transfer names is a compile error rather than a silent mis-wiring, and startup re-checks every configured transfer's end kinds against the table. Adding, removing or retyping a `reservoir:` mapping, or editing any `rates:` or `changes_totals` key, needs `make generate` for the pair; a build with no rate module generates empty tables, and among production builds of the shipped packages only those of `sage16rate` and `sage26rate` contain any.

### Checks Before a Run

Four checks can fail before any tree is processed: `make` and start-up run with every build and run, and the other two are commands you run yourself. Give the three `make` commands the same `MODEL` and `SIMULATION`.

- **`make`** stops on an unknown `MODEL` or `SIMULATION`, a required library or MPI compiler wrapper it cannot find, a module that reads a parameter its `module_info.yaml` does not declare or declares one it does not read, property or module metadata that the two code generators reject, and C code that does not compile or link. It regenerates stale generated code itself.
- **`make validate-modules`**, which `make` does not run, checks `module_info.yaml` more strictly than the generators do (among other things, field types, the format of `version`, and a name that matches its directory), and refuses a `parameter_units.yaml` entry that no module declares. A missing test or documentation file only warns.
- **`make check-generated`**, which `make` does not run either, fails when a property output or a module contract header is missing, or was generated from metadata or a generator that has since changed. It tells you, without building, that the generated code is stale.
- **Start-up** (`./mimic`, before it processes the first tree or snapshot) refuses a run file with an unknown, repeated, invalid or missing key, or one naming a model or simulation other than the one the executable was built with; a `tree_type` that does not match `input.processing_order`; an output directory it cannot create; a pipeline that names an unknown module or an unsupported mode, or wires events or rates inconsistently; a parameter that a module rejects or that none reads; a vertical run with none of its requested input files present (if only some are missing it warns and skips them); and a horizontal dataset that fails [`open_run`'s checks](#what-open_run-validates).

Passing all four shows that the build and the configuration hang together, not that a run is right: none of them judges the physics, the numerics or the galaxies written. [Testing](#testing) covers that.

### Benchmarking

Use `scripts/benchmark_mimic.sh` when you need a repeatable runtime and memory baseline before or after performance-sensitive changes. The default invocation benchmarks `models/sage16/input/sage16_mini-millennium.yaml` and writes a timestamped JSON result under `benchmarks/`:

```bash
./scripts/benchmark_mimic.sh
```

For a faster generated test input or a specific run file:

```bash
make MODEL=sage16 SIMULATION=mini-millennium generate-test-inputs
./scripts/benchmark_mimic.sh \
  --param-file build/generated/test_inputs/sage16/mini-millennium/core/test_binary.yaml
./scripts/benchmark_mimic.sh models/sage16/input/sage16_mini-millennium.yaml
```

Run `./scripts/benchmark_mimic.sh --help` for MPI, HDF5, and custom build-flag options. Each result JSON has the timed run's log beside it (`baseline_<stamp>.log`, which holds Mimic's run memory profile), and `BENCHMARK_DIR` sets where both are written.

To benchmark a matrix of configurations, `scripts/benchmark_matrix.py` calls `benchmark_mimic.sh` once per point of model × simulation × output mode (`final`, the last snapshot only, or `all`) × MPI rank count, one run at a time, for L-Halo binary and horizontal HDF5 inputs. Each point runs a copy of the package's shipped run file with only the tree-file range (the whole box, or `--files FIRST:LAST`), the snapshot list and the output directory changed. Every run clean-builds Mimic in the checkout, so nothing else should build or test there while a matrix runs.

```bash
mimic_venv/bin/python3 scripts/benchmark_matrix.py --label <machine> --ranks "1 4 8" --dry-run
mimic_venv/bin/python3 scripts/benchmark_matrix.py --label <machine> --ranks "1 4 8"
```

Results land in `benchmarks/matrix_<label>_<stamp>/`: `summary.csv`, one row per run and rewritten after every run, with each run's run file, result JSON, log and `metadata/`. A run that cannot be measured is a failed row with its reason, and the matrix goes on. Rows with the same model, simulation, output mode and file range differ only in their rank count, so their `galaxies_written` must be equal: each is compared with the successful row of the lowest rank count, whatever order they ran in, and one that differs gets a `mismatch:` status and makes the script exit 1; failed rows are not compared. Equal counts show that no rank count lost or repeated galaxies in total, not that the galaxies are the same (`make tests-distributed` checks identity on fixtures). With the L-Halo readers, which share out whole tree files, ranks beyond the number of files sit idle, so give a rank count no larger than the file count. Before anything runs, the script refuses what it could not measure faithfully: a missing package, run file or input file, an unsupported tree type, a run file that sets `simulation.config`, an existing scratch run directory, `MIMIC_EXECUTABLE`, an inherited `MAKEFLAGS`, and `USE-MPI` in `MAKE_FLAGS`. Its module docstring defines every column and where each is read from.

To compare machines, run the same command on each, from the same commit and on the same tree data, and compare the tables: `galaxies_written` must agree, every row records its file range, and the memory to compare is `mimic_peak_rss_rank0_gb` (the total memory of an MPI job is not measured). The scratch location (`--scratch DIR`, by default under `output/`) must hold one run's whole output, which for the `all` mode on a large box is hundreds of GB.

---

## Debugging

### Broken Module Startup

Start with metadata validation:

```bash
make validate-modules
```

Common failures:

| Message | Meaning | Fix |
| --- | --- | --- |
| Missing `supported_processing_modes` | Directory module metadata is incomplete | Add supported modes |
| Module name mismatch | Directory and `module.name` disagree | Rename one side |
| Unknown property dependency | Metadata references a property not in property YAML | Fix spelling or add the property |
| Invalid processing mode | YAML uses an unsupported mode string, or a mode a phase does not accept | Use `process_full_halo`, `process_per_event`, `process_by_galaxy`, `process_snapshot` (only under `modules.post_snapshot`) or `process_rates` (only in a rate phase) |
| `Configuration error in phase '<phase>'` naming `process_rates` | A rate phase mixes modes, is a second one, lists a module twice, or sits in `pre_timestep`, `post_timestep` or `post_snapshot`; or a slaved source's master module, a transfer's ends or the totals' dependencies fail the startup checks | Put every `process_rates` module in one named substep phase and correct the declaration the message names |
| `rates:` refusal from `make validate-modules` or `make generate` | A transfer names an undeclared reservoir, ends its declaration does not allow, moves a reservoir into itself on the same record, repeats an observer, or a total cycle | Fix the `rates:` block or the property's `reservoir:` mapping |

Then regenerate and rebuild:

```bash
make generate
make clean && make
```

### Runtime Failures

Run with debug logs:

```bash
./mimic --debug models/sage16/input/sage16_mini-millennium.yaml 2>&1 | tee debug.log
```

If `process()` fails without a useful reason, add `ERROR_LOG()` immediately before the failing `return -1` in the module. The core can identify the module and substep, but only the module knows the physics reason.

A rate-phase failure ends the run with a message that names its cause and segment time (see the [Rate Callback Contract](#rate-callback-contract) for the causes) and leaves `<output_directory>/rate_failure_task<N>.txt`; the [User Guide](USER-GUIDE.md#runtime-issues) describes both and how to triage each cause. Rerun with `modules.rate_integration.check_purity: true` before suspecting the integrator, because an impure law (cause `impure_law`) makes every other symptom unreliable. A reservoir or tracer that is negative or not finite when a segment starts ends the run before any law runs, naming the property and the row: look at the discrete module that last wrote it. A `Conserved total ... is not finite` or `Undeclared change to conserved total` message means a discrete module left a conserved total not finite, or changed it without listing it in `changes_totals`; the message names the phase and the module (or the by-galaxy pass).

### Memory Issues

Use the tracked allocator for module-owned allocations:

```c
#include "util/memory.h"

double *table = mymalloc_cat(n * sizeof(double), MEM_UTILITY);
myfree(table);
```

For deeper checks:

```bash
./mimic --debug models/sage16/input/sage16_mini-millennium.yaml
valgrind --leak-check=full ./mimic models/sage16/input/sage16_mini-millennium.yaml
```

**Sanitizer builds.** AddressSanitizer and UndefinedBehaviorSanitizer catch out-of-bounds access, use-after-free and undefined arithmetic that the tracked allocator cannot see. `EXTRA_CFLAGS` and `EXTRA_LDFLAGS` add the flags to the compile and link steps without editing the `Makefile`:

```bash
make EXTRA_CFLAGS="-fsanitize=address,undefined -fno-omit-frame-pointer" \
    EXTRA_LDFLAGS="-fsanitize=address,undefined"
```

Add `MODEL=<name> SIMULATION=<name>` when you are not working on the default pair, then run a run file under that build as usual. To sanitize a test tier, pass the same `EXTRA_CFLAGS`/`EXTRA_LDFLAGS` on every `make` command that builds or runs a tier (`make tests-unit`, `make tests-integration`, `make tests-scientific`, `make tests-horizontal-v3`), because each rebuilds through `make`; `tests/unit/run_tests.sh` honours both hooks so the C unit tests are instrumented too, and a plain `make` afterwards rebuilds without sanitizers. Each sanitizer report prints a stack trace, and an AddressSanitizer error stops the run. On macOS Clang, where LeakSanitizer is unsupported, set `ASAN_OPTIONS=detect_leaks=0`; Mimic's own allocator leak report still runs at exit.

---

## Reference

### Module Metadata Schema

Used by [Creating Physics Modules](#creating-physics-modules) and [Events](#events).

Required fields for directory runtime modules:

| Field | Type | Description |
| --- | --- | --- |
| `name` | string | Module name, usually matching directory and C function prefix |
| `supported_processing_modes` | array | Allowed processing modes: a non-empty list without duplicates, drawn from `scripts/module_modes.py` (`process_full_halo`, `process_per_event`, `process_by_galaxy`, `process_snapshot`, `process_rates`). The generator and validator reject unknown, duplicate and empty lists identically |

Common optional fields:

| Field | Description |
| --- | --- |
| `description` | One-sentence module contract |
| `additional_files` | Helper source files; `{module_name}.c` is implicit |
| `dependencies.properties` | Properties used by the module, validated against metadata |
| `dependencies.parameters` | Parameter names expected in `modules.parameters` |
| `events.emits` | Events emitted by a full-halo producer |
| `events.consumes` | Producer/event subscriptions for per-event consumers |
| `tests.unit` | C unit test path |
| `tests.integration` | Python integration test path |
| `tests.scientific` | Python scientific test path |
| `docs.physics` | Module-local physics/contract documentation |
| `compilation_requires` | Required optional features such as HDF5 or MPI |
| `snapshot_distribution` | `serial_only` (default) or `collective`; only for a module that advertises `process_snapshot`. `collective` declares that the module reaches every whole-population quantity through the snapshot collectives and may run under `NTask > 1` (see [Snapshot Callback Contract](#snapshot-callback-contract)) |
| `rates` | Required for a module that advertises `process_rates`, and refused on any other module: the mapping of `rates.*` keys below. Unknown keys are refused inside `rates`, inside a transfer and inside an observer |
| `rates.transfers` | Non-empty list, in coefficient-slot order, of `{name, from, to, from_record, to_record, slaved_to}`. `name`: a C identifier unique in the module, also when upper-cased (it generates the constant `<MODULE>_TRANSFER_<NAME>`). `from`: a galaxy property of reservoir kind `reservoir`, or `external`. `to`: a `reservoir`, `external`, or a `tracer` when `from` is `external`; never both ends `external`. A transfer between two reservoirs must stay within one conserved total, and one whose `from` and `to` are the same reservoir needs `to_record: central` alone: with both ends on one record it moves nothing and is refused. `from_record` and `to_record`: `self` (default, the evaluated row's record) or `central` (the FoF central's record), each refused as `central` when its end is `external`. A transfer between two reservoirs with `from_record: central` needs `to_record: central` too: from the central to the evaluated row is refused. With `from_record: central` the law is evaluated on every row and its coefficient is a specific rate on the central's reservoir, over the central's time interval. `slaved_to: <module>.<transfer>`: only on a transfer from `external`, naming a transfer out of a reservoir whose total differs from the recipient's. The law's coefficient is a specific rate for a transfer out of a reservoir, an absolute rate for a source, and a dimensionless multiple of the master's flux for a slaved source. A slaved source makes its recipient's total depend on its master donor's total; a cycle of such dependencies among totals is refused over every compiled rate module, naming the totals, against every module on the cycle. A module or transfer whose generated names (coefficient constants, count macro `<MODULE>_NUM_TRANSFERS`, enum tag `<Module>Transfer`) would collide with another module's, with a core name of the same form, with a name `reservoir_table.h` declares (such as `RESERVOIR_INDEX_<Property>`) or with an event identifier is refused against each module involved |
| `rates.observers` | List of `{property, transfer}`: a galaxy property of reservoir kind `observer` that accumulates the amount moved by `transfer`, which the same module declares. A repeated `(property, transfer)` pair in one module is refused, because the property would receive the amount twice |
| `rates.reads_central` | `true` or `false` (default `false`): whether the law reads the FoF central through `RateContext.central`, which is NULL for a module that does not declare it |
| `changes_totals` | A non-empty list of distinct conserved-total names (each a `total` some reservoir or tracer property declares), on a module that advertises `process_full_halo`, `process_per_event` or `process_by_galaxy`: the totals its discrete callbacks may change. Read only when a rate phase is configured: the core then sums each conserved total over the FoF workspace's active rows before and after each dispatch unit of every other FoF phase, a unit being one full-halo module's call with the per-event consumers its events trigger, or the phase's by-galaxy pass as a whole. A change beyond `max(8u (n_F + 2), 2^-40) S_F` (`u = 2^-53`, `n_F` the total's entry count and `S_F` its sum of magnitudes, each the larger of the two sides; a change smaller than about 1e-12 of the total is not detected) is fatal, naming the phase, the module and the total, unless that full-halo module, or a per-event module in the phase subscribed to one of its events, lists the total; in the by-galaxy pass, unless any by-galaxy module of the phase lists it. A covered change is counted in `RunProperties/RateIntegration/DeclaredDiscreteChanges`. Attribution is per unit, never finer: one declaration covers every module of its unit. Refused: a value that is not such a list, a non-string or repeated entry (exit code 1), a total no property declares (exit code 3), and the key on a module with no discrete FoF mode |

The validator implementation in `scripts/validate_modules.py` is the enforcement source for this schema. Processing-mode lists are checked through the descriptors in `scripts/module_modes.py`, which the registry generator shares. Every `rates:` rule lives there too (`rate_metadata_errors()`), so both tools check `rates:` declarations against the galaxy properties' `reservoir:` declarations identically. For each rate module the generator emits a coefficient index constant per transfer, `<MODULE>_TRANSFER_<NAME>`, into `src/module_system/generated/rate_contracts.h`, and the module's transfer and observer tables, naming reservoirs by their generated index symbols, into its registration (`struct Module.rate_transfers`, `rate_observers` and `reads_central`). For a module that declares `changes_totals` it emits the list of total names into its registration (`struct Module.changes_totals`); startup resolves each name against the reservoir table when a rate phase is configured and refuses one the table does not hold, so stale generated code cannot run. Each transfer's global index orders every compiled rate module's transfers by module name, then declaration order. `scripts/module_modes.py` is a module-generation input, so the generator's freshness hash and `make check-generated` both cover its path and bytes and the `Makefile` module-generation stamp depends on it.

### Property Metadata Schema

Used by [Property System](#property-system) and [Adding a New Simulation](#adding-a-new-simulation).

Required fields:

| Field | Description |
| --- | --- |
| `name` | Generated C field name |
| `type` | C/Python type: `int`, `float`, `double`, `long long`, the vector types `vec3_float` and `vec3_int` (halo properties only), or the per-snapshot array types `float_per_snapshot` and `double_per_snapshot`, one element per entry of the compiled simulation's snapshot list (see [Per-Snapshot Array Properties](#per-snapshot-array-properties)). Only a galaxy property may be per-snapshot; generation refuses the type on a core or simulation halo property. A per-snapshot property may not declare `init_repeat`, `output_convert`, `output_transform`, `sentinels` or `reservoir`, takes `init_source` `default` only and `output_source` `galaxy_property` only (each may be omitted), and, when written, is refused if its `units` need an output conversion from the reference basis (for example `1e10 Msun` rather than `1e10 Msun/h`), since it is written as held; each refusal names the property and the key or the units. Its `range`, when given, applies to every element |
| `units` | Output unit label; the property's in-memory unit is the reference basis unless a module stores it otherwise, and an `output_convert` or `output_transform` can make the written value differ from the held one (see [Units and the Reference Basis](#units-and-the-reference-basis)) |
| `description` | Human-readable meaning |
| `output` | Whether the property is written to output |

Common initialization sources:

| Value | Meaning |
| --- | --- |
| `default` | Initialize from `init_value` |
| `copy_from_tree` | Copy scalar input tree field |
| `copy_from_tree_array` | Copy vector input tree field |
| `calculate` | Call `init_function` |
| `skip` | Custom initialization outside generated code |

Common optional fields:

| Field | Meaning |
| --- | --- |
| `source` | (Simulation catalog fields) on-disk dataset/column name; defaults to `name`. Declare only when the on-disk name differs |
| `h_convention` | Hubble-parameter convention: `carried`, `free`, or `none`; defaults to the registry value for `units` |
| `init_source` | Initialization method; defaults differ by property category and generator context |
| `output_source` | Output method; defaults to direct halo copy or galaxy-property copy when omitted |
| `init_value` | Default value or tree field, depending on `init_source` |
| `init_repeat` | Reset after inheritance each snapshot |
| `output_convert` | Unit conversion expression |
| `output_transform` | Output transform such as `log10` |
| `output_function` | Helper function for recalculated output |
| `output_function_arg` | Arguments passed to helper function |
| `range` | Validation range used by tests (output properties only) |
| `sentinels` | Values exempt from range checks and from output unit conversion / transforms (output properties only) |
| `notes` | Free-text developer notes (provenance, core-policy descriptions); not parsed or enforced by the generator |
| `reservoir` | (Galaxy properties only) mapping that enters the property in the generated reservoir table `src/include/generated/reservoir_table.h`. Keys: `kind` (`reservoir`, `tracer` or `observer`); `total`, the name of the conserved total it belongs to (required for a reservoir or tracer, refused for an observer; an identifier-like name matching `[A-Za-z_][A-Za-z0-9_]*`, so it may not start with a digit or contain spaces, hyphens or other characters); `parent`, the reservoir that carries a tracer (required for a tracer, refused otherwise). The property must be a scalar `double`; a reservoir or tracer may not set `init_repeat: true`. Generation refuses an unknown key, the mapping on a halo or catalog property, a tracer whose parent is missing, is not a reservoir or shares its total, two tracers of one parent in one total, a total holding both reservoirs and tracers, and members of one total with different `units`. The table lists every entry in property YAML order with its `struct GalaxyData` offset, kind, parent index and total index, plus the total names; a build with no declaration generates counts of zero |

### ModuleContext Fields

`struct ModuleContext` is defined in `src/core/module_interface.h`. Treat all fields as read-only.

Used by [Processing Modes and Phases](#processing-modes-and-phases), especially [Accessing the Central Galaxy](#accessing-the-central-galaxy), and by [Events](#events) through `active_event`.

Common fields:

| Field | Meaning |
| --- | --- |
| `redshift` | Current snapshot redshift |
| `time` | Lookback time from z=0 in internal units |
| `snapshot_number` | Current snapshot index |
| `substep_number` | Zero-based substep index |
| `num_substeps` | Active substep count for this timestep; fixed from `SubSteps` or scheme-derived |
| `time_interval` | Full snapshot interval, in internal units; a halo's own interval, `dT`, is held in the same units, whatever its output label says |
| `substep_dt` | Shared substep duration; model packages may provide per-object helpers for integration |
| `central_index` | Index of Type 0 central in the FoF workspace |
| `central_galaxy` | Pointer to Type 0 central |
| `active_event` | Event payload for `process_per_event`; otherwise `NULL` |
| `params` | Read-only pointer to `MimicConfig` |

`struct ModuleContext` carries data, not operations; the context is passed to the two operations a module may invoke, event emission (`module_emit_event(ctx, ...)`, see [Events](#events)) and record creation (`module_create_record(ctx, host_index, &row)`), and creation is legal only inside a running `process_full_halo` callback (see the [Record Creation Contract](#record-creation-contract)). `central_galaxy` is refreshed when created records are committed, so a module must not cache it, or any row pointer, across a callback boundary.

`num_substeps` is `SubSteps` under `TimestepScheme: fixed`, or computed per FoF group from the halo dynamical time under `TimestepScheme: dynamic` and clamped to `[MinDynamicSubsteps, MaxDynamicSubsteps]` (`src/core/timestep.c`; defaults `DEFAULT_MIN_DYNAMIC_SUBSTEPS` and `DEFAULT_MAX_DYNAMIC_SUBSTEPS`, and the parse-time bound `MAX_SUBSTEPS_PER_SNAPSHOT`, in `src/include/constants.h`) — see `docs/USER-GUIDE.md` for the run-configuration view.

### Parameter Loading Macros

Definitions live in `src/module_system/parameter_helpers.h`.

Used by [Parameters](#parameters).

| Macro | Use |
| --- | --- |
| `LOAD_PARAM_DOUBLE(name, var)` | Load a double |
| `LOAD_PARAM_INT(name, var)` | Load an int |
| `LOAD_PARAM_STRING(name, var, len)` | Load a string |
| `VALIDATE_RANGE_EXCLUSIVE(param, val, min, max, msg)` | Validate `(min, max]` |
| `VALIDATE_RANGE_INCLUSIVE(param, val, min, max, msg)` | Validate `[min, max]` |
| `VALIDATE_OPTION(param, val, max, msg)` | Validate integer selector `[0, max]` |
| `LOAD_AND_VALIDATE_RANGE_EXCLUSIVE(...)` | Load double and validate |
| `LOAD_AND_VALIDATE_RANGE_INCLUSIVE(...)` | Load double and validate |
| `LOAD_AND_VALIDATE_OPTION(...)` | Load int and validate |
| `LOAD_PARAM_DOUBLE_INTERNAL(name, var)` | Load a double declared in `parameter_units.yaml`, converting it into the reference basis |
| `LOAD_AND_VALIDATE_RANGE_INCLUSIVE_INTERNAL(...)` | Load such a double and validate, in reference units |

The two range validators refuse a NaN (they test "not inside the range", which a NaN fails) and accept a literal `NULL` as `msg`. The `*_INTERNAL` variants convert a parameter from its declared units (in `models/<MODEL>/parameter_units.yaml`) into the fixed internal reference basis on load; see [Units and the Reference Basis](#units-and-the-reference-basis).

### Memory Categories

Definitions live in `src/util/memory.h`.

Used by [Memory Issues](#memory-issues) and by modules that allocate tables or other persistent state.

| Category | Use |
| --- | --- |
| `MEM_GALAXIES` | Galaxy data |
| `MEM_HALOS` | Halo/workspace data |
| `MEM_TREES` | Tree input data |
| `MEM_IO` | I/O buffers |
| `MEM_UTILITY` | Utility and module-owned allocations |

### Logging Macros

Definitions live in `src/util/error.h`.

Used throughout module `init()`, `process()`, and cleanup paths; see [Broken Module Startup](#broken-module-startup) and [Runtime Failures](#runtime-failures).

| Macro | Visible when | Use for |
| --- | --- | --- |
| `DEBUG_LOG` | `--debug` | Detailed diagnostics |
| `VERBOSE_LOG` | `--verbose` or `--debug` | Configuration/lifecycle detail |
| `INFO_LOG` | default | Normal progress |
| `WARNING_LOG` | always | Non-fatal issues |
| `ERROR_LOG` | always | Errors before returning failure |
| `FATAL_ERROR` | always | Fatal errors that exit |

`DEBUG_LOG` tests the log level inline before anything else: when debug output is off it makes no call and **does not evaluate its arguments**, so an argument must never carry a side effect the program relies on. Under rate limiting, which the drivers arm around their processing loop, each call site emits its first `DEBUG_LOG_MAX_CALLS` messages and one suppression line; only an emitted message spends that budget.

### Physical Constants

Do not duplicate the physical constants table in documentation. The source of truth is `src/module_system/physical_constants.h`. Runtime-derived unit quantities are computed in `src/core/init.c` from generated fixed reference-unit metadata, while simulation catalog values are converted at the reader boundary.

Used by [Adding a New Simulation](#adding-a-new-simulation) when defining catalog units and by model modules that need shared constants.

---

## Documentation Directory

- [README.md](../README.md): project overview and shortest path to a first result
- [VISION.md](VISION.md): architectural principles and design boundaries
- [USER-GUIDE.md](USER-GUIDE.md): installation, run configuration, output analysis, plotting, and troubleshooting
- [STYLE-GUIDE.md](STYLE-GUIDE.md): naming, comments, documentation, metadata, tests, and review conventions
- [convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md](../convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md): on-disk contract for horizontal HDF5 merger-tree input
- [plot/mimic-plot/README.md](../plot/mimic-plot/README.md): detailed plotting manual
- [convert/mimic-convert/README.md](../convert/mimic-convert/README.md): merger-tree converter manual
- [bench/mimic-bench/README.md](../bench/mimic-bench/README.md): bench manual (calibrating a model against observations)
- [tests/README.md](../tests/README.md): test-suite quick reference
- `models/<model>/README.md`: model-package science scope, module pipeline, parameters, plots, and references
- `simulations/<simulation>/README.md`: simulation-package data, units, snapshot lists, and maintenance notes
