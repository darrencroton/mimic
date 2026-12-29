# SAGE Shared Utilities

This directory contains helper APIs that are local to the SAGE model package. They are available when Mimic is built with `MODEL=sage16rate` and should not be treated as framework-wide conventions for other model sets.

If another model needs similar behavior, copy or reimplement the helper in that model package and reconcile the property names, units, parameters, and tests there.

Utility tests are registered in `shared/module_info.yaml`: `_tests/test_unit_limited_rate.c` (`limited_rate`), `_tests/test_unit_metallicity.c` (`mimic_get_metallicity`, `mimic_remove_gas` and `mimic_add_carried_metals`) and `_tests/test_unit_time_parity.c` (`mimic_object_substep_dt` and `mimic_object_substep_time`, the status each input maps to).

## Available Helpers

- **`limited_rate.h`** — `limited_rate(demand, content, time)`: the specific rate on a reservoir that is asked for `demand`: 0 when `demand <= 0`, `1 / time` when `demand * time >= content`, and `demand / content` otherwise. The flux is `min(demand, content / time)`: the reservoir gives the demand for as long as it could meet it for the length of `time`, and what is left after that drains on `time` and no faster. The rate laws of infall, stripping and ejection use it.
- **`recycle_fraction.h`** — `mimic_validate_recycle_fraction(module_name, value)`: refuse a `RecycleFraction` outside [0, 1). The modules that divide by `1 - RecycleFraction` use it.
- **`metallicity.h`** — `mimic_get_metallicity(gas, metals)`: safe metal mass fraction with zero/negative guards and a 1.0 cap (SAGE parity). `mimic_remove_gas(&gas, &metals, amount)`: take gas out of a reservoir with its share of the metals, leaving nothing negative. `mimic_add_carried_metals(gas, &metals, amount)`: add new metals as far as the metal-free gas can carry them, returning the rest.
- **`central_link.h`** — FoF central index resolution: `mimic_find_fof_central_index`, `mimic_resolve_type2_target_index`, `mimic_resolve_immediate_target_index` for the live galaxy that receives a merging or disrupted satellite.
- **`time_parity.h`** — Substep timestep and midpoint time: `mimic_object_substep_dt` and `mimic_object_substep_time` with strict initial-boundary handling (SAGE parity).
- **`sage_constants.h`** — Shared literal constants: `MergTime` sentinel protocol values (`SAGE_MERGTIME_UNSET`, `SAGE_MERGTIME_CEILING`, `SAGE_MERGTIME_IMMEDIATE`), cold-gas yield threshold, metal-ejection halo-mass scale, and radio-mode accretion energy as a velocity.
- **`sage_agn_physics.h`** — BH growth and quasar-mode wind kernels: `mimic_apply_black_hole_growth` and `mimic_apply_quasar_mode_wind` (shared by sage16rate_starburst_feedback and sage16rate_quasar_mode).
- **`sage_starburst_physics.h`** — Collisional starburst kernel: `mimic_apply_collisional_starburst` with SN feedback and metal enrichment (used by sage16rate_starburst_feedback for both disk-instability and merger channels).
- **`sage_disk_instability_physics.h`** — Disk-instability structural response: `mimic_sage_apply_disk_instability` applies the Efstathiou stability criterion and returns the unstable gas fraction.
