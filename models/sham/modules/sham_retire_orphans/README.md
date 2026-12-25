# `sham_retire_orphans`

Survival module that keeps no lost subhalo: it turns every `Type` 2 row to `Type` 3, so the row is neither written nor inherited. With a galaxy on every halo (`model.seed_all_subhalos: true`), the run then holds exactly the halos of the catalogue.

A *survival module* decides what happens to a galaxy once its subhalo is lost. The core hands such a galaxy on as a `Type` 2 row, and only a module can remove it.

## Processing Contract

- Supported mode: `process_full_halo`, once in `modules.pre_timestep`, under the vertical or the horizontal driver
- Expects the full workspace of the current FoF group
- Changes nothing but the `Type` of `Type` 2 rows

## Ordering

**Enforced at init (the run is refused with an ERROR):** exactly one survival module must run. A run that lists `sham_halo_history` or any survival module needs [`sham_halo_history`](../sham_halo_history/README.md) exactly once in `modules.pre_timestep` and, after it, exactly one survival module exactly once; neither may be in another phase. Placed earlier, a survival module would change the rows that show each merger.

The rule is stated in `../../shared/sham_pipeline.h`. Each refusal starts with `SHAM pipeline order:` and names the module.

The module also refuses to start unless `model.seed_all_subhalos` is `true`: without it a halo that first appears as a satellite has no galaxy, and the run does not hold every halo of the catalogue.

## Properties

- Reads: `Type`
- Writes: `Type` (2 becomes 3)

## Parameters

None.

## Adding Another Survival Module

Another survival rule is a module of its own, listed after `sham_halo_history` in place of this one. The package has one recipe for it: [Change the Population](../../ADAPTING.md#recipe-3-change-the-population). It also says why a survival module alone does not change which rows are matched.

## Notes

`_tests/test_unit_sham_retire_orphans.c` checks that only `Type` 2 rows change and that the seeding setting is required. The order rule is tested by the package's `modules/_tests/test_unit_sham_pipeline_order.c`, and both modules together by `modules/_tests/test_integration_sham_history_pipeline.py`.
