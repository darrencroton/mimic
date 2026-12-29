# `sage26rate_remember_heating`

Keeps the heating radius of the radio mode, inside which past and present heating keep a galaxy's hot gas from cooling. The radius never shrinks:

    Rheat = max(Rheat, s)
    s     = rcool * b A / C

`s`, in Mpc/h, is the radius that the present heating supports: `rcool` is the cooling radius, `A` the accretion rate of the black hole, `b` the mass kept from cooling per mass accreted, and `C` the rate at which the hot gas would cool by radiation without heating, the cold streams not counted (Croton et al. 2016, equations 18 to 20). It comes from the function that [`sage26rate_cooling`](../sage26rate_cooling/README.md) itself uses, at the state the galaxy is in. That law reads `Rheat` and holds the radiative cooling back by it.

Every galaxy with hot gas is treated, satellites and orphans included. `s` is 0 without accretion, `rcool` where the heating stops all the radiative cooling, and 0 where `HotGas`, `Rvir`, `Vvir`, `rcool` or `C` is not positive; there `Rheat` is kept.

The module does not read the galaxy's `Regime`, and neither does the law, which cools hot gas whatever the label. A period in the CGM regime leaves `Rheat` untouched because the galaxy then has no hot gas: [`sage26rate_prepare_infall_budget`](../sage26rate_prepare_infall_budget/README.md) moves a central's to its CGM. Hot gas that a galaxy of `Regime` 0 did hold would be treated as any other.

## Processing Contract

- Supported mode: `process_by_galaxy`
- Required phases: exactly two entries, each alone in a substep phase, one before the rate phase and one after it. With the star formation histories in the run the order is `sage26rate_remember_heating`, [`sage26rate_note_segment_start`](../sage26rate_note_segment_start/README.md), the rate phase, [`sage26rate_sample_disk_history`](../sage26rate_sample_disk_history/README.md), `sage26rate_remember_heating`, each in a phase of its own; the histories need the two places beside the rate phase, and change nothing that `s` depends on. Without them the two entries stand directly beside the rate phase. Start-up refuses any other arrangement: this module's `init()` checks its own two entries, and `sage26rate_sample_disk_history` those of the histories. It also refuses a run without `sage26rate_cooling`; that law refuses a run without this module

The first entry also catches what the events of the substep before, or the halo of a new snapshot, changed. The second takes the state the laws leave, before any event changes it. A peak of `s` inside a rate segment can be missed; the error vanishes as segments get shorter.

## What Happens to the Radius

It is kept across snapshots. It stays with its galaxy when the galaxy becomes a satellite or an orphan, and when its hot gas is stripped, ejected or refilled. A merger or a disruption leaves the receiving galaxy's radius as it is, and the consumed galaxy's is lost, as in the parent. It is not written to the output.

## Properties

- Reads: `Mvir`, `Rvir`, `Vvir`, `HotGas`, `MetalsHotGas`, `BlackHoleMass`, `Rheat`
- Writes: `Rheat`

## Parameters

None of its own. The law's function uses the `RadioModeEfficiency` and `MShockMsun` that `sage26rate_cooling` loads.

## Differences from the Parent

- **The radius is the published one.** By default `sage26` measures the heating against the whole cooling, streams included, that its radius has already reduced; with its option `PublishedRadioHeating` 1 it uses the equations above.
- **It is a module of its own.** The parent raises the radius in the module that cools the gas. A rate law may not write a property, so here a discrete module keeps the radius for it.
- **It is `double` and not written**, where the parent's is a `float` output.

## Tests

- `_tests/test_unit_sage26rate_remember_heating.c`: the radius rises and never falls; repeated calls change nothing; it is the law's own, for every type and `Regime`; no other field changes; through the pipeline, past heating holds back the next segment and not the streams, both entries are needed, and the radius stays with its galaxy, through the CGM regime too; the refused placements, with and without the star formation histories.
- `../_tests/test_unit_sage26rate_event_conservation.c`: mergers, disruptions and the other events leave each surviving galaxy its own radius.

## References

- Croton et al. (2016), equations 16 to 20
