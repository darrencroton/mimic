# `sham_retire_orphans`

Survival module that keeps no lost subhalo: it turns every `Type` 2 row to `Type` 3, so the row is neither written nor inherited. With a galaxy on every halo (`model.seed_all_subhalos: true`), the run then holds exactly the halos of the catalogue.

A *survival module* decides what happens to a galaxy once its subhalo is lost. The core hands such a galaxy on as a `Type` 2 row, and only a module can remove it.

## Processing Contract

- Supported mode: `process_full_halo`, once in `modules.pre_timestep`, under the vertical or the horizontal driver
- Expects the full workspace of the current FoF group
- Changes nothing but the `Type` of `Type` 2 rows

## Ordering

**Enforced at init (the run is refused with an ERROR):**

1. Exactly one survival module must run. A run that lists `sham_halo_history` or any survival module needs [`sham_halo_history`](../sham_halo_history/README.md) exactly once in `modules.pre_timestep` and, after it, exactly one survival module exactly once; neither may be in another phase. Placed earlier, a survival module would change the rows that show each merger.
2. `sham_rank_match` may not be listed with them, because it retires `Type` 2 rows itself.

The rule is stated in `../../shared/sham_pipeline.h`. Each refusal starts with `SHAM pipeline order:` and names the module.

The module also refuses to start unless `model.seed_all_subhalos` is `true`: without it a halo that first appears as a satellite has no galaxy, and the run does not hold every halo of the catalogue.

## Properties

- Reads: `Type`
- Writes: `Type` (2 becomes 3)

## Parameters

None.

## Adding Another Survival Module

A model that keeps some lost subhalos, for a limited time for example, replaces this module in the run file. It is a new directory module of this package:

1. Create `models/sham/modules/<name>/` with its source, `module_info.yaml`, README and tests, as [Creating Physics Modules](../../../../docs/DEVELOPER-GUIDE.md#creating-physics-modules) describes. Support `process_full_halo`. Do not list the shared sources in `additional_files`: `sham_halo_history` lists them, and the unit-test runner would link them twice.
2. Add its name to `sham_survival_modules[]` in `models/sham/shared/sham_pipeline.c`.
3. Call `sham_check_pipeline_order(sham_survival_modules)` first in its `init()`, and refuse a run without `model.seed_all_subhalos` if the module needs it.
4. List it after `sham_halo_history` in `modules.pre_timestep`, in place of this module.

The new module owns the `Type` 2 rows it keeps: how long they last, and their positions and velocities, which the core does not update once the subhalo is lost. `sham_halo_history` does not update their histories and does not count their mergers again.

## Notes

`_tests/test_unit_sham_retire_orphans.c` checks that only `Type` 2 rows change and that the seeding setting is required. The order rule is tested by the package's `modules/_tests/test_unit_sham_pipeline_order.c`, and both modules together by `modules/_tests/test_integration_sham_history_pipeline.py`.
