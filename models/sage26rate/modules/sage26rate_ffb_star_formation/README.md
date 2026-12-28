# `sage26rate_ffb_star_formation`

Forms the stars of a feedback-free-burst (FFB) galaxy, `FFBRegime` 1 as set by `sage26rate_determine_ffb_regime`, in one by-galaxy transaction per substep that replaces the ordinary disk chain: star formation from the whole cold gas at `EnhancedSFEfficiency` per disk dynamical time, the history sample, the FIRE supernova budget, the star-formation commit, the feedback commit and the metal yield, with no disk instability. It implements SAGE26's `starformation_ffb` (feedback-free starbursts, Li et al. 2024) and writes nothing on any other galaxy.

## Physics

1. `reff = StarFormingDiskFactor * DiskScaleRadius` and `tdyn = reff / Vvir` from the galaxy's own `Vvir`; `tdyn` is 0 unless `reff` and `Vvir` are both positive.
2. `H2gas` is set to 0 and `H1gas` is the H I block of `shared/sage_hi_physics.h`, formed from the whole cold hydrogen with the ionisation cut; `H2DepletionTime_Gyr` is not written. The hydrogen clamp of the commits (steps 6 and 7) still applies.
3. `stars = EnhancedSFEfficiency * ColdGas / tdyn * dt`, capped at `ColdGas`; a NaN or infinite input, a zero `tdyn`, or a NaN, infinite or negative result gives 0.
4. The disk history is sampled in the substep's bin (`shared/sage_sfr_history.h`).
5. The FFB supernova budget (`shared/sage_ffb_feedback_physics.h`, with `EtaSNcode` and `EnergySNcode` formed from the required parameters `EnergySN` and `EtaSN`, each finite and positive), against the cold gas before the star-formation commit, applies the FIRE scaling from the galaxy's own `Vvir` and the redshift of the snapshot being evolved to, the capped loading (stored in `MassLoading`; 0 with an invalid scaling), the reheated mass `loading * stars`, the stars capped at the cold gas, and the energy-driven ejection from those stars and that reheated mass (Muratov et al. 2015; Hirschmann et al. 2016). Stars plus reheated mass are not balanced against the cold gas: the burst is feedback-free, so the reheated mass does not limit the stars.
6. The stars are committed with their share of the cold gas's metals (`update_from_star_formation`, `shared/sage_sf_feedback_physics.h`, with its hydrogen clamp) and added to the `StarFormationRate` diagnostic; `(1 - RecycleFraction) * stars` goes into the per-snapshot disk history `SFHMassDisk` and its locked metals, at that metallicity, into `MHMetalsDisk`, in the bin of the snapshot being evolved to (SAGE26's `SaveFullSFH` and `SaveFullMH` blocks, always run).
7. The reheated mass, clamped to the cold gas the commit left, and the ejection are committed (`update_from_feedback`) to the FoF central's reservoir selected by the central's `Regime`, each with its share of the metals of the gas it leaves; gas that leaves entirely takes all of them, leaving both at exactly 0.
8. The yield is applied from the stars committed (`shared/sage_metal_yield_physics.h`), to the cold gas and the central's selected reservoir as in `sage26rate_apply_metal_enrichment`. Each takes new metals only as far as its metal-free gas can carry them. What they cannot carry goes to the central's `MetalsEjectedGas`, under the same limit, and what still finds no carrier is not made.

As in SAGE26, the history, the committed stars, the supernova masses and the yield all use the same stars; an invalid FIRE scaling (non-positive `Vvir` or negative redshift) writes `MassLoading` 0, with no reheating or ejection; and only this disk call skips the instability, so merger events are unchanged.

## Processing Contract

- Supported mode: `process_by_galaxy`
- Expected phase: a substep phase, once, immediately before `sage26rate_calculate_star_formation`
- Receives one galaxy at a time and uses the FoF central for the feedback and yield
- On an FFB galaxy `sage26rate_calculate_star_formation`, `sage26rate_calculate_supernova_feedback`, `sage26rate_apply_star_formation_supernova`, `sage26rate_disk_instability` and `sage26rate_apply_metal_enrichment` each write nothing, so its `UnstableDiskGasFraction` stays 0 and the by-galaxy quasar and burst entries do not act on it; merger consumers are not bypassed
- In the core's first-snapshot boundary state (stored `SnapNum` negative, `dT` not positive) the module writes nothing; any other invalid interval, or a snapshot outside the run's redshift table, is an error. With no FoF central galaxy it writes `H2gas`, `H1gas` and the history sample and commits nothing

## Ordering

**Enforced at init (fails with ERROR if violated):**

1. Exactly one entry, in a substep phase, as `process_by_galaxy`: an entry in `pre_timestep` or `post_timestep`, a second entry or another mode is refused.
2. The entry must sit immediately before `sage26rate_calculate_star_formation` (`process_by_galaxy`, same substep phase), and `sage26rate_determine_ffb_regime` must be configured in `pre_timestep` as `process_full_halo`, without which no galaxy is ever FFB.

In turn, `sage26rate_determine_ffb_regime`'s `init()` refuses a run without this module.

## Properties

- Reads: `dT`, `SnapNum` (for the boundary state and log messages; the FIRE redshift is the context's snapshot), `FFBRegime`, the galaxy's own `Vvir`, `DiskScaleRadius`, `ColdGas`, `MetalsColdGas`, the FoF central's `Mvir` (for the yield) and `Regime`, and its selected `HotGas`/`MetalsHotGas` or `CGMgas`/`MetalsCGMgas`, `EjectedGas` and `MetalsEjectedGas`; `HaloNr` and `Type` in log messages only
- Writes (FFB galaxies only): `H2gas`, `H1gas`, `ColdGas`, `MetalsColdGas`, `StellarMass`, `MetalsStellarMass`, the disk history bins (`SfrDiskBin<k>`, `SfrDiskColdGasBin<k>`, `SfrDiskColdGasMetalsBin<k>`), the per-snapshot disk bins `SFHMassDisk` and `MHMetalsDisk`, `StarFormationRate`, `SupernovaOutflowRate`, `MassLoading` (the capped loading, or 0 with an invalid FIRE scaling), and the FoF central's selected `HotGas`/`MetalsHotGas` or `CGMgas`/`MetalsCGMgas`, `EjectedGas` and `MetalsEjectedGas`

## Parameters

- `EnhancedSFEfficiency`: the FFB star-formation efficiency per dynamical time; required, finite and within [0, 1]; the run files hold 0.2.
- `EnergySN` (1.0e51 erg in the run files) and `EtaSN` (5.0e-3): required, each finite and positive, or `init()` refuses the run naming the parameter and the value; they form `EnergySNcode` and `EtaSNcode` through `shared/sage_sf_feedback_physics.h`, as in `sage26rate_calculate_supernova_feedback` and `sage26rate_starburst_feedback`.
- Shared keys, each with its usual validation: `StarFormingDiskFactor`, `RecycleFraction`, `FeedbackReheatingEpsilon`, `FeedbackEjectionEfficiency`, `Yield`, `FracZleaveDisk`.

## Notes

`sage26rate_ffb_star_formation.h` declares `sage26rate_ffb_star_formation_set_test_observer()`, through which a test can read each transaction's intermediate values; it never changes the result and a run never installs one.

## Differences from the Parent

- **The yield needs a carrier.** `sage26` adds the yield without looking at the gas, and so can put it in hot-phase gas that the same feedback has just emptied, or raise the cold gas's metals above the gas a burst leaves. Here new metals go only where there is metal-free gas to carry them, as step 8 says.
- **Emptied gas keeps no metals.** `sage26` removes the metals of ejected gas, and of gas locked into stars, at the reservoir's metallicity, so taking all of the gas can leave what the subtraction rounds to, metals with no gas. Here gas that leaves entirely takes all of its metals, and a subtraction that rounds below zero leaves zero (`mimic_remove_gas`, `shared/metallicity.h`).

## Tests

- `_tests/test_unit_sage26rate_ffb_star_formation.c`: the cold gas emptied by the stars and by the reheating and the central's selected gas by the ejection, with metals a plain subtraction would leave behind; and the yield offered to gas with room for all, for part and for none of it; for a central of either `Regime`.
