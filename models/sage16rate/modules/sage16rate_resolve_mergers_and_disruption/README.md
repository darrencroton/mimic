# `sage16rate_resolve_mergers_and_disruption`

Single-pass merger/disruption handler: decrements `MergTime`, evaluates disruption vs. merger from live substep state, mutates the target immediately, and emits per-merger events for `process_per_event` consumers in the same substep phase.

## Processing Contract

- Supported mode: `process_full_halo`
- Expects the full halo workspace for the current FoF system
- Emits the `merger` event (declared under `events.emits` in `module_info.yaml`), consumed by modules such as `sage16rate_quasar_mode` and `sage16rate_starburst_feedback`

## Ordering

**Enforced at init (fails with ERROR if violated):**

1. `sage16rate_initialise_merger_clock` must be in `pre_timestep` as `process_full_halo` — without it, satellites carry the sentinel `MergTime` value (999.9) from the tree load and the module hard-errors on the first satellite it encounters at runtime.

## Properties

- Reads: `Type`, `Mvir`, `deltaMvir`, `dT`, `SnapNum`, `Len`, `CentralHalo`, `StellarMass`, `ColdGas`, `MergTime`, `BulgeMass`, `MetalsBulgeMass`, `MetalsStellarMass`, `TimeOfLastMinorMerger`, `TimeOfLastMajorMerger`, `ICS`, `MetalsICS`
- Writes: `MergTime`, `Type` (sets to 3 after merge/disruption), `BulgeMass`, `MetalsBulgeMass`, `TimeOfLastMinorMerger`, `TimeOfLastMajorMerger`, plus all fields modified by `mimic_sage_merge_transfer` and `mimic_sage_disruption_transfer`

## Parameters

- `ThresholdMajorMerger`
- `ThresholdSatDisruption`

## Notes

Processing-mode validation is enforced through `module_info.yaml`. End-to-end event-chain coverage lives in `_tests/test_integration_sage16rate_merger_event_consumers.py`.

## Differences from the Parent

- **A disrupted satellite's black hole goes to its target**, the galaxy that receives the rest of it: the cold and hot gas join the target's hot gas, the ejected gas its ejected gas, and the stars and `ICS` its `ICS`. The parent moves everything but the black hole, whose mass vanishes.
- **An orphan whose target has been consumed goes to the FoF central.** An orphan goes to the galaxy its `CentralHalo` names, the Type 0 or Type 1 of its own subhalo. A Type 1 may itself have been consumed, earlier in the same pass or in an earlier substep, and the FoF central, which is never consumed, then receives the orphan. The parent follows the consumed galaxy's own `CentralHalo` instead, which names that same galaxy, so the orphan's mass is added to a galaxy that no longer exists and is lost.

With these, a merger or a disruption conserves the sums of the six baryon reservoirs and of the five metal tracers over the live galaxies of the group.
