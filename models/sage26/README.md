# sage26 Model Package

**sage26** is a model package for Mimic that implements SAGE26 (Bradley et al. 2026, arXiv:2610.09564), the successor to the SAGE model of Croton et al. (2016). Mimic's physics-agnostic core handles tree traversal, memory, configuration, validation and output, while this package owns the baryonic physics, as runtime modules that follow SAGE26's routines and their arithmetic.

The package is self-contained: its properties, modules, shared helpers, tests, run files and plotting figures all live under `models/sage26/`. It is not the build default, so every `make` command names `MODEL=sage26` with the simulation package of the run file. For the general model-package concepts, see the [Developer Guide](../../docs/DEVELOPER-GUIDE.md); for running and configuring a model, see the [User Guide](../../docs/USER-GUIDE.md).

## Scientific Scope

The package follows the baryonic reservoirs that [`model_properties.yaml`](model_properties.yaml) declares on dark-matter merger trees: hot gas, the circumgalactic medium (`CGMgas`), cold gas (with its molecular and atomic hydrogen, `H2gas` and `H1gas`), ejected gas, stellar mass, the bulge (with its merger and instability channels, `MergerBulgeMass` and `InstabilityBulgeMass`), the intracluster stars (`ICS`) and the black hole, each gas and stellar reservoir with its metals.

The package follows the SAGE26 code at v1.1.2. The published model of Paper I (Bradley et al. 2026) was run with SAGE26 v1.0.x, and v1.1.x added ram-pressure stripping (off with `RamPressureStrippingOn 0`), made the stripping of satellites' excess gas depend on elapsed time, and corrected factors of h and conservation. On the whole Millennium box, ram pressure changes the z = 0 stellar mass function by 0.0013 dex rms over stellar masses 10^8 to 10^11.6 Msun/h (bins with at least 100 galaxies) and lowers satellites' cold gas by 8%, as measured between the [ladder](../../experiments/lab-ladder/README.md)'s rungs `sage26-05-bursts` and `sage26-06-ram-pressure`.

The run files configure SAGE26's default physics. By subsystem:

- **The baryon cycle inherited from Croton et al. (2006, 2016):** reionization, gas infall, reincorporation of ejected gas, stripping of satellites' excess gas (over each satellite's own dynamical time), radiative cooling with radio-mode AGN heating (`AGNrecipe 2`, Bondi-Hoyle accretion), star formation, supernova feedback, disk instabilities, black-hole growth and quasar-mode winds, starbursts, mergers and satellite disruption into the intracluster stars.
- **Ram-pressure stripping, `RamPressureStrippingOn 1`:** a satellite's cold gas beyond the radius where the ram pressure of its FoF central's hot gas and CGM exceeds the restoring pressure of its exponential disc (Gunn & Gott 1972) joins the satellite's own CGM or hot gas, from which the excess-gas stripping passes it to the central.
- **Bulge sizes, `BulgeSizeOn 3`:** the Tonini et al. (2016) merger and instability bulges, each with its own mass and radius.
- **Star formation, `SFprescription 1`:** the Blitz & Rosolowsky (2006) molecular fraction, integrated radially over the exponential disk (`H2RadialIntegrationOn 1`, 25 bins out to 5 disk scale radii), with stars formed from the molecular gas (`H2gas`).
- **Supernova feedback, `FIREmodeOn 1`:** the Muratov et al. (2015) FIRE mass loading, scaled with redshift and the galaxy's own virial velocity and capped, with the Hirschmann et al. (2016) energy-based ejection, on the disk path and in every starburst.
- **The two-regime CGM, `CGMrecipeOn 1`:** once per snapshot every central galaxy is classified as CGM regime (`Regime` 0) or hot-halo regime (`Regime` 1) by a sigmoid 0.1 dex wide about the Dekel & Birnboim (2006) shock mass (`MShockMsun`), against the galaxy's own uniform deviate, fixed when it is created (see [Notes on Behaviour](#notes-on-behaviour)); satellites and orphans keep the regime they had. Infall, reincorporated gas and supernova-reheated gas go to the receiving central's CGM reservoir when it is in the CGM regime and to its hot gas otherwise, and cooling follows SAGE26's regime-aware recipe: bulk cooling of the CGM, and hot-halo cooling with cold streams. Radio-mode AGN heating acts on the hot regime's hot gas only, and its heating radius (`Rheat`) is not capped at the virial radius; CGM cooling, in either regime, has no radio mode. SAGE26's README cites Dekel & Birnboim (2006) and Voit (2015) for the model and Carr et al. (2023) for the recipe it follows.
- **Halo concentration, `ConcentrationOn 3`:** each new FoF central's NFW (Navarro, Frenk & White 1997) concentration, inverted at progenitor joining from its halo's current `Vmax/Vvir`, a former satellite's included. `Concentration` is an output only: no other module reads it.
- **Feedback-free bursts, `EnhancedStarFormationOn 1`:** once per snapshot every central galaxy is classified as a feedback-free-burst row (`FFBRegime` 1) with the probability of the Li et al. (2024) sigmoid about their threshold halo mass; satellites and orphans keep the value set when they were last classified. An FFB row forms its stars from the cold gas at efficiency `EnhancedSFEfficiency` over the disk's dynamical time, with FIRE feedback and no disk instability, in place of the ordinary star-formation chain. The optional `FFBMaxMassLoading` limits the mass loading of that feedback (see [Feedback in a Feedback-Free Burst](#feedback-in-a-feedback-free-burst)).

The package does not implement SAGE26's other options. Each value below is refused at initialisation with an error naming the parameter and the value, by the modules that read it:

| Parameter | Refused values | SAGE26 option not supported |
|---|---|---|
| `AGNrecipe` | anything but 0 and 2 | Radio-mode accretion 1 (empirical) and 3 (cold cloud) |
| `SFprescription` | anything but 0 and 1 | Prescriptions 2–7 |
| `H2RadialIntegrationOn`, `H2RadialNBins`, `H2RadialRMaxFactor` | anything but 1, 25 and 5.0 respectively | The single-slab molecular fraction and other integration grids |
| `StarburstColdGasOn` | anything but 1 | Bursts fuelled by the molecular gas |
| `BulgeSizeOn` | anything but 0 and 3 | Modes 1 and 2 |
| `ConcentrationOn` | anything but 0 and 3 | Mode 1 (the lookup table), mode 2 (`Vmax/Vvir` for every galaxy) and mode 4 (DarkSage's concentration) |
| `EnhancedStarFormationOn` | anything but 0 and 1 | Mode 2, the acceleration criterion |
| `FIREmodeOn` | 0 when `EnhancedStarFormationOn` is 1 (by `sage26_ffb_star_formation`) | The fixed-efficiency feedback of feedback-free bursts |
| `ReionizationOn`, `DiskInstabilityOn` | anything but 1 | Switching the physics off by the parameter: the package switches it off by leaving `sage26_reionization` or `sage26_disk_instability` out of the run file, together with the key (a key no module reads is refused); the refusal of 0 says so |
| `SupernovaRecipeOn` | anything but 1 | Switching supernova feedback off: SAGE26's 0 also switches off the burst and feedback-free-burst feedback, which stay on in `sage26_starburst_feedback` and `sage26_ffb_star_formation` when `sage26_calculate_supernova_feedback` is left out, so the refusal of 0 says the package does not support it |
| `KarpovModeOn` | anything but 0 | The Karpov et al. supernova feedback model |
| `H2DepletionMode` | anything but 0 | The molecular depletion-time star-formation laws 1 to 5 |
| `DarkSAGEMode` | anything but 0 | The radially resolved discs, modes 1 to 3 |
| `DustySAGEMode` | anything but 0 | The dust modes 1 and 2 |

A parameter that only one of these refused modes reads (`H2DiskAreaOption`, `ConcentrationScatter`, `DustSNIIYields`, `DustSNIaYields`, `DustBinaryFraction`, `DustGrowthMaxDtoZ`) is not a package parameter: a run file that carries one is refused, naming the key, as is any key no configured module reads. SAGE26's `UseM200c`, which selects its halo mass definition, is refused the same way at any value when it is under `modules.parameters`, because Mimic takes the halo mass definition from the simulation package; a run file derived from a SAGE26 parameter file needs it removed.

SAGE26's adaptive substep count is set by the run files' timestep keys, not by a package parameter: see [Notes on Behaviour](#notes-on-behaviour).

### Radio-Mode Heating

The radio mode heats the hot halo by the black hole's accretion, and a heating radius `Rheat`, which never shrinks, sets the part of the halo whose gas no longer cools. The package runs SAGE26's code by default. It reduces the whole cooling of a hot-regime galaxy, the cold streams included, by the factor `1 - Rheat / rcool` (to zero from `Rheat = 0.99 rcool`), measures the new heating against the cooling so reduced, and lets a new radius act one substep late. Under steady heating `Rheat` therefore moves out over successive substeps: from no earlier radius, to at most half of `rcool` for heating up to a quarter of the whole cooling, and on to `0.99 rcool`, where cooling stops, above that. The pace is set by the number of substeps, not by their length, as long as the limits to the gas available do not bind.

The optional parameter `PublishedRadioHeating` set to 1 runs the published equations instead, equations 16 to 20 of Croton et al. (2016) with the cold streams of Paper I's equations 19, 20 and 23. The heating is measured against the full radiative cooling rate `C`, the radius acts at once, and the cold streams `S` flow whatever the heating:

```text
S      = f HotGas / t_dyn,    C = (1 - f) (HotGas / Rvir) rcool / (2 t_dyn),    t_dyn = Rvir / Vvir
Rheat  = max(Rheat, rcool * b A / C),    b = (1.34e5 km/s / Vvir)^2
cooled = dt (S + C max(0, 1 - Rheat / rcool))
```

`f` is the stream fraction and `A` the black hole's Bondi accretion rate, scaled by `RadioModeEfficiency` and limited to the Eddington rate and to `C / b`; the last limit is this package's assumption. The accreted and cooled masses are limited to the hot gas available. It needs `AGNrecipe` 2 and `CGMrecipeOn` 1, does not touch the cooling of CGM gas, and accepts `RadioModeEfficiency` from 0 to 10 instead of 0 to 1. Absent or 0, the package behaves as SAGE26 does; no shipped run file sets it, and the agreement below is that of the default. The README of [`sage26_regime_aware_cooling`](modules/sage26_regime_aware_cooling/README.md) gives the full equations.

### Feedback in a Feedback-Free Burst

Paper I gives the star formation rate of a burst and does not say what supernovae do in one. The package runs SAGE26's code by default: a substep forms its stars first, and the ordinary FIRE mass loading `eta` then reheats cold gas from what they leave, with nothing in the burst to hold it back but the supernova energy. In the shipped mini-Millennium run the bursts at redshift 7.3 have a median `eta` of 14. The mass of stars such a substep forms per unit mass of cold gas it removes from the disk is

```text
max(x, 1 / (1 - RecycleFraction + eta)),    x = min(1, EnhancedSFEfficiency dt / t_dyn)
```

with `dt` the length of the substep and `t_dyn` the dynamical time of the star-forming disk. The stars are counted as formed, before the fraction `RecycleFraction` of them returns to the cold gas, so this ratio is not a fraction of the gas removed and exceeds 1 for a loading below `RecycleFraction`; the share of the gas removed that stays in stars is `(1 - RecycleFraction)` times it. While the reheating empties the disk in every substep the ratio is `x`: it is set by the length of the substep, and it falls as substeps are added, until a substep leaves cold gas behind and the ratio stays at the second term, 0.07 for a loading of 14.

The optional parameter `FFBMaxMassLoading` limits the loading of a burst to its value, `min(eta, FFBMaxMassLoading)`, in the reheated mass, in the energy the reheating takes from the ejection, and in the output `MassLoading`; the supernova energy that a limited reheating leaves is there for the ejection, which can then take more of the gas that would have cooled onto the burst, so the limit does not always raise a burst's stellar mass (the README of [`sage26_ffb_star_formation`](modules/sage26_ffb_star_formation/README.md) gives the equations and a comparison). It is an addition to the published model. Li et al. (2024, equations 23 to 25) have a burst blow out the inflow it does not turn into stars, entraining `(1 - epsilon) / epsilon` times the star formation rate in gas, which is 4 for `epsilon` = 0.2. Their `epsilon` is a fraction of the inflow, while `EnhancedSFEfficiency` is an efficiency per dynamical time of the disk, so the one does not follow from the other. Where a limit of 4 binds, the second term above is 0.22 at the shipped `RecycleFraction`, reached at longer substeps. The parameter needs `EnhancedStarFormationOn` 1. It limits only the feedback of the burst's own star formation: a merger starburst in an `FFBRegime` 1 galaxy keeps its loading ([`shared/sage_starburst_physics.h`](shared/sage_starburst_physics.h)), and a galaxy outside a burst forms its stars and reheats its gas as without the limit from the same state. Such a galaxy can still change: the feedback of a bursting satellite goes to its central, whether or not that is in a burst, and the later evolution follows. Absent, the package behaves as SAGE26 does; no run file of this package sets it, and the agreement below is that of the default.

## Agreement with SAGE26 v1.1.2

Measured against SAGE26 v1.1.2 at Mimic commit `77588326`, built from a clean export of its release and run serially on the mini-Millennium trees `trees_063.0` to `trees_063.7` with its own `input/millennium.par`, changed only in its input and output paths and in `SaveFullSFH 1`, `SaveFullMH 1` and `SaveFullICS 1`, which write its history arrays, and `NumOutputs -1`, which writes every snapshot. The package ran with its shipped run file [`input/sage26_mini-millennium.yaml`](input/sage26_mini-millennium.yaml), under the vertical driver: output snapshots 63, 37, 32, 27, 23, 20, 18 and 16, the eight compared, with `SubSteps: 10`, `TimestepScheme: dynamic`, `MinDynamicSubsteps: 10` and `MaxDynamicSubsteps: 30`.

- **Scope.** SAGE26 writes 92 datasets per snapshot group. 80 are compared, each with its Mimic counterpart, the four history arrays (`SFHMassDisk`, `SFHMassBulge`, `MHMetalsDisk` and `MHMetalsBulge`) element by element. The counts 80 and 640 (8 snapshots × 80) below count SAGE26's datasets: SAGE26 writes position, velocity and spin as three datasets each (`Posx` to `Spinz`) where Mimic writes each as one vector property, so the 74 of a run's 79 properties that have a SAGE26 counterpart cover the 80. Eight SAGE26 datasets are not compared, each for its own reason: `GalaxyIndex` and `CentralGalaxyIndex` are SAGE26's identity encodings, which Mimic encodes differently by design (`UniqueGalaxyID` and `UniqueCentralGalaxyID`, see [Output Contract](#output-contract)), and galaxies are matched one to one by position and `Type` instead; `SAGEHaloIndex` is SAGE26's forest-local halo numbering and `SAGETreeIndex` the tree's number in its original input file, neither of which Mimic's core reproduces; SAGE26 writes `mergeType`, `mergeIntoID` and `mergeIntoSnapNum` by back-patching a galaxy's earlier output record after it merges in the following step, where Mimic writes each record once and a merged galaxy leaves the output, so they have no counterpart; and SAGE26 assigns `g_max` only under `EnhancedStarFormationOn 2`, which its configuration does not select. The remaining four, SAGE26's histories of the intracluster stars (`SFHMassICSDisrupt`, `SFHMassICSAccrete`, `MHMetalsICSDisrupt` and `MHMetalsICSAccrete`), are checked for presence and shape but not compared: the package has no counterpart.
- **Tolerance.** The per-galaxy standard, at each compared snapshot: galaxy counts within 0.1%; at least 99.9% of each side's galaxies matched one to one; for every float property at least 90% of matched galaxies within 1e-6 relative (1e-10 absolute where SAGE26's value is zero), over all matched galaxies and over those outside the zero band, and for a history array a shape exactly SAGE26's, one column for each of the 64 entries of the scale-factor list, and the same two fractions over its elements; integer properties exactly equal for at least 99.5%. Over the eight snapshots the standard sets 1,256 thresholds. Each Mimic value is compared at the precision SAGE26 stores it: rounded, where Mimic stores it wider, to float32, the storage of every compared SAGE26 float dataset, with −0.0 equal to +0.0. A property is *bit-identical* at a snapshot when, for every matched galaxy and every element of a history array, the value so rounded has SAGE26's bit pattern (two NaNs only with equal bit patterns) and every integer is exactly equal; SAGE26 writes `SimulationHaloIndex` as the absolute value of the halo's `MostBoundID`, so it is compared with the absolute value of Mimic's `MostBoundID`. Bit-identity is reported, not part of the standard.
- **With Mimic's remaining core differences from SAGE26 switched to SAGE26's behaviour in a separate build that is not shipped:** SAGE26's cosmic-time integration; its substep count per FoF group from the central's stored `Rvir` and `Vvir`; its float storage of halo state; and its written halo values. `dT` needs no switching: SAGE26 holds it in double, as Mimic's core does. At each of the eight snapshots every galaxy is matched one to one (36,534 at z = 0, 187,838 over the eight snapshots), no threshold fails (0 of 1,256), and every one of the 80 compared properties is bit-identical for every galaxy, 640 of 640 property-snapshots. Without the cosmic-time integration the comparison still passes every threshold but is not bit-identical; without the substep count or the float halo state it fails thresholds; without the written halo values nothing compared changes.
- **On Mimic's own core, as shipped:** every galaxy is matched one to one at every snapshot (36,534 at z = 0, 187,838 over the eight snapshots), and 276 of 640 property-snapshots are bit-identical (a property bit-identical for every galaxy at a snapshot), 26 of the 80 at z = 0. 87 of the 1,256 thresholds fail, all at snapshots 63 to 23 and none at 20, 18 and 16; the comparison reports this and does not gate on it. At the population level the comparison holds 97 readings: 8 totals, none of which differs from SAGE26's by more than 0.2%, and 89 held mass-function bins (a bin with at least 20 galaxies on either side), 5 of which differ by more than 1%, all in the black-hole mass function at z = 0: bins holding 19 to 80 galaxies, which differ by 1.6% to 5.0%. In a wider context set, none of 72 totals differs by more than 0.2%, and 113 of 3,768 held mass-function bins differ by more than 1%. Since switching the core differences above alone gives bit-for-bit agreement, the per-galaxy differences on Mimic's own core come from those core differences; they are not attributed to a core difference item by item.
- **Drivers.** The horizontal driver is compared with the vertical driver, not with SAGE26: the `mini-millennium-horizontal` cross-format identity gate passes on the complete gapped mini-Millennium data, both `sage26` legs (fixed and dynamic) bitwise identical per `UniqueGalaxyID` between the vertical and horizontal drivers, 187,838 galaxies in all 79 fields (the four history arrays among them) over the eight output snapshots each.

Three limits of the bit-for-bit statement, beyond the scope above:

- **Toolchain.** The package's arithmetic uses explicit `fma()` calls and Apple's `__exp10` to match SAGE26's build with Apple Clang on macOS; other compilers and platforms compute slightly different floating-point results. The package's regression baseline reproduces bit for bit on macOS on arm64 with Apple Clang. Measured by CI on Linux (Ubuntu 26.04, x86-64, gcc) against the baseline as committed at Mimic commit `640a4ffa`, at snapshot 63 one of the baseline's 4,196 galaxies differs from it by 1.43e-3 relative in `CGMgas` and 1.42e-3 in `MetalsCGMgas`, one by 1.12e-3 in `CoolingRate` and 5.6e-4 in `tcool`, and every other property of every galaxy by at most 3.3e-4; at snapshot 16 every property lies within 1.6e-5. Apple Clang fuses float multiply-adds where x86-64 gcc does not: the float sum of the spin magnitude in `sage26_set_disk_scale_radius`, the expression SAGE26 uses, then moves a disk scale radius by one float ulp, which ram-pressure stripping amplifies where a galaxy's CGM is almost empty. CI on Linux therefore holds the baseline to 1e-3 relative, and `tcool`, `CoolingRate`, `CGMgas` and `MetalsCGMgas` to 1e-2. No Linux run on arm64 was measured.
- **Order around the central.** The galaxies of a FoF group run in SAGE26's order, which puts the central ahead of every Type 1 satellite but can put an orphan (`Type` 2) ahead of its central. SAGE26 runs infall and reincorporation when its galaxy loop reaches the central, and Mimic runs them before any galaxy of the FoF group, so the two differ where an orphan precedes its central: the orphan's feedback can change the central's hot-phase or ejected gas before SAGE26 applies its capped infall and reincorporation, and after Mimic has applied them. Counted with an instrumented build of Mimic `3e64b63d` (its output byte-identical to the uninstrumented build), a FoF group in which a galaxy (always an orphan) is processed before its central occurs in 18 of 20,960,121 FoF group builds on Millennium tree files 0 to 15, and in none on mini-Millennium (1,365,471 builds), micro-Uchuu (19,985,222) or mini-Uchuu tree files 0 to 3 (40,224,885); the effect of that order on those groups is not measured. Ram-pressure and excess-gas stripping read the central's gas at the satellite's turn: Mimic's by-galaxy pass takes the central before every Type 1 satellite, as SAGE26's galaxy loop does, so both read the central after its own update in the substep.
- **The first snapshot.** Mimic's core gives a FoF group at the simulation's first snapshot no preceding interval. As SAGE26 does, the package adds such a group's whole infall once, on the first substep, and its modules that evolve a galaxy over an interval (cooling, radio-mode heating, reincorporation, star formation and feedback, black-hole growth, disk instability, mergers and excess-gas stripping) return without acting; the core still runs its substeps there and writes the galaxy's `dT` as -1, where SAGE26 writes 0. mini-Millennium has no halo before snapshot 8, so its comparison does not meet the case. On micro-Uchuu, whose first snapshot holds 43 FoF groups of one galaxy each, each central is credited its whole infall budget once (its hot plus CGM gas equals `HaloBaryonFraction * Mvir` to within 6e-8), all of it into the CGM, with no metals and no ejected gas, and nothing that needs an interval acts; this is a reading of the package's output, not a comparison with SAGE26.

Other simulations, run-file settings, compilers and platforms are not compared with SAGE26. The comparison tooling is not on `main`: it is kept on the branch `sage26/import-tooling-v1.1.2` of this repository.

## Notes on Behaviour

- **Random draws.** Each galaxy carries two uniform deviates fixed when it is created, `RegimeDraw` for the CGM/hot classification and `FFBDraw` for the feedback-free-burst classification. Each is SAGE26's `halo_uniform`, a SplitMix64 hash of the creating halo's `MostBoundID`, its snapshot and a stream number ([`shared/sage_regime_draws.h`](shared/sage_regime_draws.h)), set by the classifier the first time it sees the galaxy and carried unchanged for life. A draw is a pure function of that halo's data, so both drivers, any MPI layout and any traversal order classify a galaxy alike; the package consumes no global random stream.
- **Substeps.** The run files carry SAGE26 v1.1.2's adaptive rule as Mimic's dynamic scheme: `TimestepScheme: dynamic` with `SubSteps: 10`, `MinDynamicSubsteps: 10` and `MaxDynamicSubsteps: 30` gives each FoF group N = min(30, max(10, ceil(10 dT / t_dyn))) substeps over a snapshot interval dT, with t_dyn = `Rvir` / `Vvir` of the group's halo as Mimic's core computes it. A run file without `TimestepScheme` runs Mimic's fixed scheme, exactly `SubSteps` substeps per interval. The request, `ceil(10 dT / t_dyn)`, scales with `SubSteps` and with the snapshot interval, so how many groups run more than 10 substeps depends on the snapshot list and the trees.
- **Precision.** Seven core properties that SAGE26 holds and writes as float (`Mvir`, `CentralMvir`, `Rvir`, `Vvir`, `infallMvir`, `infallVvir` and `infallVmax`) are double in Mimic's core and written as float64. `dT` is double in both codes; SAGE26 writes it as float32 and Mimic as float64. The package's own reservoirs are float, as SAGE26's.
- **Undefined reads are refused.** The redshift of the snapshot being evolved to is read from the run's redshift table, `ZZ[snapshot_number]`; the package refuses a snapshot outside the table with an error naming it, a defensive bounds check.
- **Parameters have no defaults.** Every parameter is required, `RamPressureStrippingOn` among them, except `MergerTimeFactor` (default 2.0), `KarpovModeOn` and `H2DepletionMode` (default 0, SAGE26's defaults), and the package's own `PublishedRadioHeating` (default 0, SAGE26's heating) and `FFBMaxMassLoading` (absent, no limit, as in SAGE26). Values SAGE26 accepts but the package does not implement are refused at initialisation (the table under [Scientific Scope](#scientific-scope)).
- **Partial pipelines.** Modules refuse a missing or misplaced partner where a wrong answer would follow silently (see [Runtime Pipeline](#runtime-pipeline)). Removing a module also means removing from the run file each key that only it reads, because the core refuses a key that no configured module reads: `EnhancedStarFormationOn` goes with `sage26_determine_ffb_regime` and `sage26_ffb_star_formation` together, `EnhancedSFEfficiency` and, where it is set, `FFBMaxMassLoading` with `sage26_ffb_star_formation`, `ConcentrationOn` with `sage26_set_halo_concentration`, `DarkSAGEMode` with `sage26_set_disk_scale_radius` and `RamPressureStrippingOn` with `sage26_ram_pressure_stripping` (each module's `module_info.yaml` lists the keys it reads). With those keys removed, three omissions are accepted without a message: a pipeline with neither FFB module leaves `FFBRegime` at 0; one without `sage26_set_halo_concentration` leaves `Concentration` at 0; and a pipeline without `sage26_calculate_cooling_budget` does not require the regime classifier, so without it `Regime` stays -1 and every regime-routed deposit goes to the hot gas. `sage26_ram_pressure_stripping` with `RamPressureStrippingOn 1` is refused without `sage26_set_disk_scale_radius`, since every `DiskScaleRadius` would be 0 and nothing stripped. Other omissions run with a warning naming what is lost: star formation without `sage26_apply_metal_enrichment`, `sage26_starburst_feedback` by galaxy without `sage26_disk_instability` before it, the burst and instability modules without `sage26_quasar_mode` as a merger-event consumer, and `sage26_initialise_merger_clock` without `sage26_record_transition_state` (each module's README lists its checks). A pipeline without `sage26_resolve_mergers_and_disruption` keeps every orphan (`Type` 2, a galaxy whose halo is not the main progenitor of any descendant halo) in its output, since nothing else in the core removes one, so galaxy counts and all-galaxy statistics include them.

## Package Contents

- `model_properties.yaml`: the package's galaxy property metadata: reservoirs, transport properties, SAGE26's diagnostics and outputs. Edit it when the galaxy state changes, then run `make MODEL=sage26 SIMULATION=<name> generate`.
- `input/`: a run file for every supported simulation package: mini-Millennium, full Millennium, micro-Uchuu (L-Halo binary, HDF5 forests and ASCII trees), mini-Uchuu, full Uchuu and Shin-Uchuu, each under both drivers except full Uchuu, which has a vertical run file only. Every file configures the same pipeline and parameters. The integration test [`modules/_tests/test_integration_sage26_run_file_consistency.py`](modules/_tests/test_integration_sage26_run_file_consistency.py) holds each file, and the distributed identity gate's `forest_blocks_sage26.yaml`, to the same modules block, model parameters and timestep keys as the mini-Millennium run file of its driver.
- `modules/`: the 27 runtime modules. Each has its own directory with C source, `module_info.yaml`, README and `_tests/` with its unit and integration tests; `sage26_apply_metal_enrichment` has unit tests only.
- `modules/_tests/`: the package's shared tests (processing-mode and dependency contracts, the central parameter-refusal and placement tables, mixed-interval timesteps), the shared test fixture header, and the full-physics baseline input with its committed reference output.
- `shared/`: model-local helper headers (SAGE26's physics kernels, the regime draws, constants), described in [`shared/README.md`](shared/README.md), with their unit tests in `shared/_tests/`. They are not framework APIs.
- `plots/figures/`: the package's diagnostic figures for `mimic-plot.py`, and `plots/profiles/` the plot profiles (`default.yaml`).
- `LICENSE-SAGE26`: SAGE26's MIT licence (see [Licence and Attribution](#licence-and-attribution)).

## Runtime Pipeline

Every run file under `input/` configures the same pipeline; [`input/sage26_mini-millennium.yaml`](input/sage26_mini-millennium.yaml) lists the modules and their order. It builds the pipeline as:

- `pre_timestep`, once per FoF group at the start of each snapshot, in SAGE26's order: progenitor joining (the merger clocks, the SFR-history reset and the infall records, then the central's halo concentration and disk radius), reionization, the CGM regime classifier, the FoF infall budget, and the feedback-free-burst classifier.
- `galaxy_physics`, a substep phase run once per substep: infall, reincorporation, ram-pressure stripping and excess-gas stripping; cooling and AGN heating (with `CGMrecipeOn 1` the classic budget writes only its no-cooling transport and `sage26_regime_aware_cooling` cools); the feedback-free-burst transaction, then the ordinary star formation, supernova feedback and their commit; disk instability with its quasar-mode and starburst consumers; and the disk star formation's metal yield.
- `satellite_mergers`, a substep phase run after `galaxy_physics`: the merger and disruption pass, with the quasar-mode and starburst modules consuming its merger events.
- `post_timestep`, once per FoF group after the last substep: the normalisation of the accumulated `Cooling` and `Heating`, the averaging of the SFR histories into `SfrDisk`, `SfrBulge`, `SfrDiskZ` and `SfrBulgeZ`, and the record of each galaxy's final `Type` with the outputs `infallStellarMass` and `TimeOfInfall`.

Eleven transport properties, which are not written, carry a value from the module that computes it to the modules that use it, separating calculation from commit. In `model_properties.yaml` order, they are: `InfallingGas`, `CoolingGas`, `NewStellarMass`, `SupernovaReheatedMass`, `SupernovaEjectedMass`, `Rcool`, `CoolingX`, `CoolingReturnPath`, `UnstableDiskGasFraction`, `MergerDiskDominated` and `MergerEventTime`. A row whose `FFBRegime` is 1 skips the ordinary star-formation chain (`sage26_calculate_star_formation`, `sage26_calculate_supernova_feedback`, `sage26_apply_star_formation_supernova`, `sage26_disk_instability` and `sage26_apply_metal_enrichment` return at once on it), as in SAGE26's dispatch.

Modules refuse a missing or misplaced partner at initialisation, naming it (each module's README gives its checks):

- `sage26_apply_infall` needs `sage26_prepare_infall_budget` in `pre_timestep`; with `RamPressureStrippingOn 1`, `sage26_ram_pressure_stripping` needs `sage26_set_disk_scale_radius` in `pre_timestep` (without it every disc radius is 0 and nothing is stripped); `sage26_apply_cooling` needs `sage26_calculate_cooling_budget` before it in the same substep phase; `sage26_calculate_star_formation` and `sage26_calculate_supernova_feedback` each need `sage26_apply_star_formation_supernova` in the pipeline, which needs each of them that is configured before it in the same substep phase, star formation before feedback; `sage26_apply_metal_enrichment` needs `sage26_apply_star_formation_supernova` and the by-galaxy `sage26_starburst_feedback`, where configured, before it.
- With `CGMrecipeOn 1`, `sage26_calculate_cooling_budget` needs `sage26_regime_aware_cooling` in its substep phase and `sage26_determine_regime` in `pre_timestep`, and `sage26_regime_aware_cooling` must sit once, by galaxy in a substep phase, immediately after `sage26_apply_cooling`.
- `sage26_ffb_star_formation` must appear once, by galaxy in a substep phase. With `EnhancedStarFormationOn 1`, `sage26_determine_ffb_regime` and `sage26_ffb_star_formation` need each other, and the transaction must sit immediately before `sage26_calculate_star_formation`.
- With `ConcentrationOn 3`, `sage26_set_halo_concentration` needs `sage26_record_transition_state` in `post_timestep`.
- When its partners are configured, `sage26_radio_mode_heating` must sit after `sage26_calculate_cooling_budget` and before `sage26_apply_cooling` in the same substep phase, and `sage26_disk_instability` before the by-galaxy `sage26_quasar_mode` entry in the same substep phase, so neither reads the previous substep's values.
- `sage26_initialise_merger_clock`, `sage26_set_halo_concentration`, `sage26_determine_regime` and `sage26_determine_ffb_regime` must each appear once, in `pre_timestep`. Where they are configured there, `sage26_reionization` and `sage26_determine_regime` must precede `sage26_prepare_infall_budget`, and `sage26_determine_ffb_regime` must follow both `sage26_determine_regime` and `sage26_prepare_infall_budget`.
- `sage26_finalize_cooling_heating`, `sage26_finalize_sfr_histories` and `sage26_record_transition_state` must each appear once, in `post_timestep`, the recorder last; `sage26_finalize_sfr_histories` and `sage26_resolve_mergers_and_disruption` need `sage26_initialise_merger_clock` in `pre_timestep`, and a resolver configured in `pre_timestep` must follow it.
- The merger-event consumers `sage26_quasar_mode` and `sage26_starburst_feedback` need `sage26_resolve_mergers_and_disruption` in their substep phase, the quasar consumer first.

`TimestepScheme: dynamic` with `SubSteps: 10`, `MinDynamicSubsteps: 10` and `MaxDynamicSubsteps: 30` runs between 10 and 30 substeps per snapshot interval for each FoF group, SAGE26's adaptive rule (see [Notes on Behaviour](#notes-on-behaviour)).

## Parameters

Every key below is required by each module that reads it, with no default: a missing key fails initialisation. The exceptions are `MergerTimeFactor`, which is optional and defaults to 2.0, `KarpovModeOn` and `H2DepletionMode`, which are optional, default to 0 (SAGE26's defaults) and are written into no run file, and the package's own `PublishedRadioHeating` and `FFBMaxMassLoading`, which are optional and written into no run file of this package: without the first the heating is SAGE26's, as at its 0, and without the second a burst's mass loading has no limit, as in SAGE26. Every run file holds the same parameters, with the values SAGE26 v1.1.2 runs with its own parameter file (`input/millennium.par`), except that the mini-Uchuu run files, vertical and horizontal, take Paper I's `GlobalBaryonFraction` 0.15 and `RadioModeEfficiency` 0.054192. Of the parameter file's values only `RadioModeEfficiency` differs from SAGE26's code default, at 0.0584 where the code default is 0.08. No parameter goes through the core's unit conversion (the package has no `parameter_units.yaml`); the modules that read `MShockMsun` convert it to 1e10 Msun/h themselves. The accepted values are those every reading module enforces. A `nan` or infinite value is refused when a module reads the parameter, before any range check, and the range checks refuse a NaN themselves.

| Parameter | Units | Value | Accepted values | Meaning |
|---|---|---|---|---|
| `ReionizationOn` | flag | 1 | 1 | Reionization; 0 is refused: reionization is switched off by leaving `sage26_reionization`, `ReionizationOn`, `Reionization_z0` and `Reionization_zr` out of the run file |
| `GlobalBaryonFraction` | dimensionless | 0.17 (mini-Uchuu: 0.15) | (0, 1] | Cosmic baryon fraction, which reionization suppresses in low-mass halos |
| `Reionization_z0` | dimensionless | 8.0 | finite, above -1 and above `Reionization_zr` | Redshift at which the reionization filtering mass peaks; read by `sage26_reionization` |
| `Reionization_zr` | dimensionless | 7.0 | finite, above -1 and below `Reionization_z0` | Redshift at which reionization completes; read by `sage26_reionization` |
| `CGMrecipeOn` | flag | 1 | 0 or 1 | 1: the two-regime CGM (classifier, regime-aware routing and cooling); 0: `Regime` stays -1 and cooling takes the hot path |
| `MShockMsun` | Msun (physical, no h) | 6.0e11 | positive and finite | Shock mass of the regime classifier and the cold streams |
| `EnhancedStarFormationOn` | flag | 1 | 0 or 1 | 1: the feedback-free-burst classifier and star formation; 0: `FFBRegime` stays 0 |
| `EnhancedSFEfficiency` | dimensionless | 0.2 | finite, in [0, 1] | Star-formation efficiency of a feedback-free burst |
| `FFBMaxMassLoading` | dimensionless | optional, no limit | finite, above 0; needs `EnhancedStarFormationOn` 1 | Largest supernova mass loading of a feedback-free burst's own star formation; a merger starburst in an `FFBRegime` 1 galaxy keeps its loading. Absent, no limit, as in SAGE26 (see [Feedback in a Feedback-Free Burst](#feedback-in-a-feedback-free-burst)). Read by `sage26_ffb_star_formation` |
| `ConcentrationOn` | flag | 3 | 0 or 3 | 3: the `Vmax/Vvir` concentration of each new FoF central; 0: `Concentration` stays 0 |
| `SfrEfficiency` | dimensionless | 0.05 | [0, 1] | Star-formation efficiency |
| `StarFormingDiskFactor` | dimensionless | 3.0 | [0, 10] | Disk scale radii over which stars form; also the factor in the disk-instability critical mass |
| `SFprescription` | flag | 1 | 0 or 1 | 1: Blitz & Rosolowsky (2006) molecular star formation; 0: Croton et al. (2006) |
| `H2RadialIntegrationOn` | flag | 1 | 1 | Radial integration of the molecular fraction |
| `H2RadialNBins` | count | 25 | 25 | Radial bins of the integration |
| `H2RadialRMaxFactor` | dimensionless | 5.0 | 5.0 | Outer radius of the integration, in disk scale radii |
| `H2DepletionMode` | flag | optional, 0 | 0 | SAGE26's molecular depletion-time laws, read by `sage26_calculate_star_formation`; 1 to 5 and other values are refused |
| `StarburstColdGasOn` | flag | 1 | 1 | Bursts consume the cold gas |
| `EnergySN` | erg | 1.0e51 | positive and finite | Energy released per supernova; read by `sage26_calculate_supernova_feedback`, `sage26_ffb_star_formation` and `sage26_starburst_feedback`, which form SAGE26's `EnergySNcode` from it |
| `EtaSN` | dimensionless | 5.0e-3 | positive and finite | Supernovae per solar mass of stars formed; read by the same three modules, which form SAGE26's `EtaSNcode` from it |
| `SupernovaRecipeOn` | flag | 1 | 1 | Supernova feedback, read by `sage26_calculate_supernova_feedback`; 0 is refused: the package does not support switching supernova feedback off (leaving that module and the key out removes only the disk-path feedback; the burst and feedback-free-burst feedback stays on) |
| `KarpovModeOn` | flag | optional, 0 | 0 | SAGE26's Karpov et al. supernova feedback model, read by `sage26_calculate_supernova_feedback`; 1 and other values are refused |
| `FeedbackReheatingEpsilon` | dimensionless | 2.9 | finite and ≥ 0 | Supernova reheating efficiency |
| `FeedbackEjectionEfficiency` | dimensionless | 0.3 | [0, 10] | Supernova ejection efficiency, the fraction of supernova energy available for ejection; read by `sage26_calculate_supernova_feedback`, `sage26_ffb_star_formation` and `sage26_starburst_feedback`, each accepting the same range |
| `FIREmodeOn` | flag | 1 | 0 or 1; 0 is refused when `EnhancedStarFormationOn` is 1 and `sage26_ffb_star_formation` is configured | 1: FIRE feedback on the disk path and in every burst; 0: fixed-efficiency feedback |
| `ReIncorporationFactor` | dimensionless | 0.19 | [0, 10] | Scales the critical velocity of reincorporation, 354.53 km/s |
| `RamPressureStrippingOn` | flag | 1 | 0 or 1 | 1: ram-pressure stripping of satellites' cold gas; 0: nothing is stripped (a central's `RamPressureRadius` is still reset to -1). Read by `sage26_ram_pressure_stripping` |
| `AGNrecipe` | flag | 2 | 0 or 2 | 0: no radio-mode heating and no black-hole growth in mergers, instabilities or the post-minor-merger recheck, as SAGE26's `AGNrecipeOn 0`; 2: SAGE26's Bondi-Hoyle radio-mode accretion. Read by `sage26_radio_mode_heating`, `sage26_regime_aware_cooling`, `sage26_quasar_mode` and `sage26_starburst_feedback` (the last when the recheck can grow the black hole) |
| `RadioModeEfficiency` | dimensionless | 0.0584 (mini-Uchuu: 0.054192) | [0, 1]; [0, 10] with `PublishedRadioHeating` 1 | Radio-mode AGN heating efficiency. In the Bondi-Hoyle recipe, at fixed inputs and before the rate's caps, the accretion rate's normalisation is `RadioModeEfficiency / h`: on the Millennium boxes (h = 0.73) 0.0584 gives 0.08 and on mini-Uchuu (h = 0.6774) 0.054192 gives 0.08, Paper I's value; the other Uchuu-family run files (h = 0.6774), which Paper I does not cover, keep 0.0584, which gives 0.0862 |
| `PublishedRadioHeating` | flag | optional, 0 | 0 or 1; 1 needs `AGNrecipe` 2 and `CGMrecipeOn` 1 | 0: SAGE26's heating radius; 1: the published one, with cold streams it does not hold back (see [Radio-Mode Heating](#radio-mode-heating)). Read by `sage26_radio_mode_heating` and `sage26_regime_aware_cooling` |
| `BlackHoleGrowthRate` | dimensionless | 0.015 | (0, 1] | Black-hole growth efficiency in mergers and instabilities |
| `QuasarModeEfficiency` | dimensionless | 0.005 | [0, 1] | Quasar-mode wind efficiency |
| `RecycleFraction` | dimensionless | 0.43 | [0, 1] | Instantaneous recycling fraction |
| `Yield` | dimensionless | 0.025 | [0, 1] | Metal yield per unit stellar mass formed |
| `FracZleaveDisk` | dimensionless | 0.0 | [0, 1] | Low-mass limit of the fraction of the metal yield of disk, feedback-free-burst and starburst star formation sent directly to the FoF central's hot gas (CGM in the CGM regime). The applied fraction is `FracZleaveDisk * exp(-Mvir / 30.0)`, with the central's `Mvir` in 1e10 Msun/h, where the forming galaxy's cold gas exceeds 1e-8 (and, for a merger burst, its mass ratio is at most `ThresholdMajorMerger`; an instability burst always qualifies); otherwise the whole yield goes there |
| `ThresholdMajorMerger` | dimensionless | 0.3 | [0, 1] | Mass-ratio threshold of a major merger |
| `ThresholdSatDisruption` | dimensionless | 1.0 | (0, 1000] | `Mvir`-to-baryonic mass-ratio threshold of a satellite's merger or disruption |
| `MergerTimeFactor` | dimensionless | 2.0 | optional, default 2.0; (0, 1000] | Scaling of the dynamical-friction merger clock |
| `BulgeSizeOn` | flag | 3 | 0 or 3 | 3: Tonini et al. (2016) merger and instability bulges; 0: no bulge sizes |
| `DiskInstabilityOn` | flag | 1 | 1 | Disk instability, read by `sage26_disk_instability`; 0 is refused: it is switched off by leaving that module and `DiskInstabilityOn` out of the run file |
| `DarkSAGEMode` | flag | 0 | 0 | SAGE26's radially resolved discs, read by `sage26_set_disk_scale_radius`; 1 to 3 and other values are refused |
| `DustySAGEMode` | flag | 0 | 0 | SAGE26's dust, read by `sage26_apply_metal_enrichment`; 1, 2 and other values are refused |

## Output Contract

A run writes 79 properties per galaxy: the 59 `output: true` properties of [`model_properties.yaml`](model_properties.yaml) and 20 core and simulation halo properties (the run's `metadata/output_schema.json` lists them with their units).

Four of the 59 are per-snapshot arrays, one `float` bin for each entry of the simulation package's scale-factor list (64 on Millennium): `SFHMassDisk` and `SFHMassBulge`, the stellar mass formed into the disk and the bulge during each snapshot, and `MHMetalsDisk` and `MHMetalsBulge`, the metal mass locked into those stars, all in 1e10 Msun/h with the recycled fraction excluded. They are SAGE26's star-formation and metal histories, which SAGE26 writes only with `SaveFullSFH 1` (the metal histories with `SaveFullMH 1` as well) and the package always computes and writes; SAGE26's four histories of the intracluster stars, which it writes only with `SaveFullICS 1` as well, have no package counterpart. In the package, disk and feedback-free-burst star formation write the disk bins and every collisional starburst the bulge bins, at the snapshot being evolved to; a merger adds the satellite's whole history to the target's bulge bins; a major merger moves every disk bin to the bulge, and a disk instability the share of the disk its unstable stars take. They are carried from progenitor to descendant and never reset; each bin holds what formed during its snapshot, not a cumulative sum, as SAGE26's dataset descriptions say. In HDF5 output each is one `(galaxies, N)` column, N the number of entries in that list (64 on Millennium).

The four arrays cost 16 bytes per snapshot per galaxy: 1,024 bytes on the Millennium packages, 800 on the Uchuu packages and 1,120 on Shin-Uchuu, in memory and in the output, so a `sage26` output file is about 1 KB larger per written galaxy on the Millennium packages than it would be without them. Their indexing, the start-up check on the scale-factor list and how to leave them out (`output: false` on all four, then `make MODEL=sage26 SIMULATION=<name>`; the memory is still used) are in the User Guide's [per-snapshot array properties](../../docs/USER-GUIDE.md#units-and-schema).

Property names and storage types follow SAGE26's own output datasets wherever a counterpart exists, so analysis written for SAGE26 output needs little adaptation, with these differences: seven properties carry Mimic's names (`EjectedGas`, `ICS`, `MetalsEjectedGas`, `MetalsICS`, `DiskScaleRadius`, `SupernovaOutflowRate` and `Rheat`, for SAGE26's `EjectedMass`, `IntraClusterStars`, `MetalsEjectedMass`, `MetalsIntraClusterStars`, `DiskRadius`, `OutflowRate` and `r_heat`); positions, velocities and spins are three-element vectors (`Pos`, `Vel`, `Spin`) where SAGE26 writes one dataset per component (`Posx` to `Spinz`); SAGE26's `SimulationHaloIndex` is the absolute value of Mimic's `MostBoundID`; and ten properties SAGE26 writes as float32 are written as float64, the seven core properties named under *Precision*, `dT` and the package's `Cooling` and `Heating`. SAGE26's identity encodings (`GalaxyIndex`, `CentralGalaxyIndex`) are replaced by Mimic's `UniqueGalaxyID` and `UniqueCentralGalaxyID`; its forest-local halo numbering (`SAGEHaloIndex`) and the tree's number in its original input file (`SAGETreeIndex`), the merger fields it back-patches into a galaxy's earlier record (`mergeType`, `mergeIntoID`, `mergeIntoSnapNum`) and `g_max` have no counterpart. `tcool` and `tff` are in Gyr/h on both cooling paths. `CoolingRate` is the cooling rate in Msun/Gyr, with no factor of h. `Cooling` and `Heating` are luminosities in log10(erg/s), the energy of the gas cooled or heated over the snapshot's substeps divided by the galaxy's own snapshot interval, and 0 for a galaxy with no positive interval.

The written properties with no SAGE26 dataset are the package's `HaloBaryonFraction` and `StarFormationRate` and the core's `UniqueGalaxyID`, `UniqueCentralGalaxyID` and `deltaMvir`.

The run files write HDF5 (`output_format: hdf5`): a master file `model.hdf5` and partition files, with `Snap<NNN>/Galaxies` tables and a `RunProperties` group recording the run's parameters, enabled modules, event contracts, field metadata, redshifts and version. A vertical run writes one partition per input tree file (on mini-Millennium `model_000.hdf5` to `model_007.hdf5`), each holding every output snapshot's `Snap<NNN>` group; a horizontal run writes one partition per selected output snapshot, named by snapshot number, each holding only its own group. A vertical run file may select `binary` instead, whose record layout `metadata/output_schema.json` gives; horizontal runs are HDF5-only.

## Plots

The figure registry is [`plots/figures/__init__.py`](plots/figures/__init__.py) and the plot profiles are in `plots/profiles/`. After a run, plot it with its run file:

```bash
source mimic_venv/bin/activate
python plot/mimic-plot/mimic-plot.py --param-file=models/sage26/input/sage26_mini-millennium.yaml
```

The registry holds 49 figures: 31 snapshot figures and 18 evolution figures. Twenty-two are Mimic's standard galaxy and halo diagnostics; of these, `baryon_fraction` and `mass_reservoir_scatter` add the `CGMgas` reservoir and `gas_mass_function` adds model H2 and H I mass functions from `H2gas` and `H1gas`. Twenty-six correspond to a figure of SAGE26's own plotting scripts: twelve z = 0 figures that correspond to figures of `allresults-local.py`, thirteen evolution figures that correspond to figures of `allresults-history.py`, and `ffb_fraction_cut_down`, a cut-down counterpart of figure 8 of `paper2_plots.py` (its header lists it as `plot_23c_ffb_fraction_bk25`) drawn without SAGE26's comparison run. The last, `star_formation_history`, is the package's own figure of its star-formation history arrays, which SAGE26's plotting scripts do not draw.

No figure reproduces a SAGE26 plotting script. Each draws what its title, axis labels and legend say, from this run's output, so a figure can differ from its SAGE26 counterpart in the quantity drawn, the selection, the sampling and the axis window. A figure that draws a selection says which (for example "Centrals" in the legend), and a figure with nothing to draw under its selection is skipped with a message.

The profile `plots/profiles/default.yaml` lists the 49 figures in registry order and holds no `axes` entry, so a figure's axis window is the one its own code sets, or its autoscale, unless a layered profile gives it an `axes` entry.

The evolution figures read the run's output snapshots (the run file's `output.snapshot_list`) in increasing redshift. A figure that bins by redshift uses fifteen redshift bins between z = 0.2 and z = 12 (`Z_BINS` in [`plots/figures/_snapshot_selection.py`](plots/figures/_snapshot_selection.py)), so a bin that holds no written snapshot draws nothing, and on Millennium's snapshot list z = 0 falls in none of them; a figure drawn at the snapshot nearest a target redshift takes the nearest written snapshot and labels its actual redshift.

The figures in registry order, the 31 snapshot figures first. The *SAGE26 counterpart* column names, where there is one, the script in SAGE26's `plotting/` directory and the figure there that the package's figure corresponds to; it does not say that the figure reproduces that code. "None" marks a figure with no counterpart.

| Figure | What it shows | SAGE26 counterpart |
|---|---|---|
| `halo_mass_function` | Halo mass function: abundance against halo mass. | None (a Mimic diagnostic) |
| `halo_occupation` | Number of galaxies per halo against halo mass. | None (a Mimic diagnostic) |
| `spin_distribution` | Distribution of halo spin parameters. | None (a Mimic diagnostic) |
| `velocity_distribution` | Distribution of velocities. | None (a Mimic diagnostic) |
| `spatial_distribution` | Galaxy positions in the box, in projection. | `allresults-local.py` `SpatialDistribution` (a Mimic diagnostic) |
| `stellar_mass_function` | Stellar mass function with observations. | `allresults-local.py` `StellarMassFunction` (a Mimic diagnostic) |
| `cold_gas_function` | Cold gas mass function. | None (a Mimic diagnostic) |
| `baryon_fraction` | Mean baryon fraction of haloes by reservoir (stars, cold, hot, CGM, ejected, ICS, black hole) against halo mass. | `allresults-local.py` `BaryonFraction` (a Mimic diagnostic, with SAGE26's CGM curve) |
| `baryonic_mass_function` | Mass function of stars plus cold gas. | `allresults-local.py` `BaryonicMassFunction` (a Mimic diagnostic) |
| `gas_mass_function` | Cold gas mass function with the H2 and H I model curves and observations. | `allresults-local.py` `GasMassFunction` (a Mimic diagnostic, with SAGE26's H2 and H I curves) |
| `baryonic_tully_fisher` | Baryonic mass against maximum circular velocity. | `allresults-local.py` `BaryonicTullyFisher` (a Mimic diagnostic) |
| `specific_sfr` | Specific star formation rate against stellar mass. | `allresults-local.py` `SpecificStarFormationRate` (a Mimic diagnostic) |
| `black_hole_bulge_relation` | Black hole mass against bulge mass. | `allresults-local.py` `BlackHoleBulgeRelationship` (a Mimic diagnostic) |
| `gas_fraction` | Cold gas fraction against stellar mass. | `allresults-local.py` `GasFraction` (a Mimic diagnostic) |
| `metallicity` | Cold gas metallicity against stellar mass. | `allresults-local.py` `Metallicity` (a Mimic diagnostic) |
| `bulge_mass_fraction` | Bulge and disk mass fractions against stellar mass. | `allresults-local.py` `BulgeMassFraction` (a Mimic diagnostic) |
| `quiescent_fraction` | Fraction of quiescent galaxies against stellar mass. | `allresults-local.py` `QuiescentFraction` (a Mimic diagnostic) |
| `mass_reservoir_scatter` | Mass in each reservoir (stars, cold, hot, ejected, ICS, CGM) against halo mass, per central. | `allresults-local.py` `MassReservoirScatter` (a Mimic diagnostic, with SAGE26's CGM series) |
| `bulge_to_total` | Bulge-to-total ratio against stellar mass, split into merger- and instability-driven bulges. | `allresults-local.py` `BulgeToTotal` |
| `spatial_distribution_3d_box` | Galaxy positions in the 3-D box, coloured by local density. | `allresults-local.py` `SpatialDistribution3D_Box` |
| `star_formation_rate` | Star formation rate against stellar mass. | `allresults-local.py` `StarFormationRate` |
| `mass_loading_vs_vvir` | Supernova mass-loading factor against virial velocity (in a feedback-free burst at most `FFBMaxMassLoading`, where that is set). | `allresults-local.py` `mass_loading_vs_vvir` |
| `stellar_vs_halo_mass_by_regime` | Stellar mass against halo mass of centrals (the legend says so), coloured by CGM or hot regime; skipped when no central of either regime is selected. | `allresults-local.py` `stellar_vs_halo_mass_by_regime` |
| `specific_star_formation_rate` | Density of galaxies in specific SFR against stellar mass, with the quiescent cut. | `allresults-local.py` `specific_star_formation_rate` |
| `concentration_vs_mvir` | Halo concentration against halo mass for centrals and for satellites (orphans included), coloured by stellar mass. | `allresults-local.py` `concentration_vs_mvir` |
| `sfr_vs_halo_accretion_rate` | Star formation rate against the gas supply rate (cooling plus cold streams, as applied, after the reservoir cap and the AGN suppression, which with `PublishedRadioHeating` 1 does not reduce the cold streams) of centrals. | `allresults-local.py` `sfr_vs_halo_accretion_rate` |
| `cooling_rate_vs_mvir` | Cooling rate (the stored `CoolingRate`, in Msun/Gyr, drawn as stored) against halo mass of centrals, by regime; skipped when no central has a cooling rate. | `allresults-local.py` `cooling_rate_vs_mvir` |
| `cgm_fraction_vs_mvir` | log10 of the CGM fraction of centrals, the CGM gas over the baryon budget (the run's `GlobalBaryonFraction` times `Mvir`), against halo mass; skipped when no central has CGM gas. | `allresults-local.py` `cgm_fraction_vs_mvir` |
| `ejection_efficiency_vs_vvir` | log10 of the ejection efficiency estimated from the mass loading (an estimated ejection rate over the star formation rate) against virial velocity. The estimate takes the supernova energy to be proportional to the loading, so it is too low for a burst whose loading `FFBMaxMassLoading` limits. | `allresults-local.py` `ejection_efficiency_vs_vvir` |
| `disk_radius_vs_stellar_mass` | Effective disk radius against virial radius for galaxies of stellar mass 10^9.3 to 10^11.3 Msun, with Somerville et al. (2018). | `allresults-local.py` `disk_radius_vs_stellar_mass` |
| `star_formation_history` | Mean star formation net of recycling against cosmic age of the galaxies in four stellar-mass bins, from the `SFHMassDisk` and `SFHMassBulge` histories. | None (the package's own figure) |
| `hmf_evolution` | Halo mass function at up to four of the written snapshots, those nearest z = 0, 1, 2 and 3. | `allresults-history.py` `HaloMassFunctionEvolution` (a Mimic diagnostic) |
| `smf_evolution` | Stellar mass function at several redshifts. | `allresults-history.py` `StellarMassFunction_z` (a Mimic diagnostic) |
| `sfr_density_evolution` | Cosmic star formation rate density against redshift. | `allresults-history.py` `History-SFR-density` (a Mimic diagnostic) |
| `stellar_mass_density_evolution` | Cosmic stellar mass density against redshift. | `allresults-history.py` `History-stellar-mass-density` (a Mimic diagnostic) |
| `rcool_to_rvir_above_mshock` | Distribution of cooling radius over virial radius for haloes above 6×10^11 Msun, near z = 0, 2 and 6. | `allresults-history.py` `RcoolToRvir_above_Mshock` |
| `sfr_evolution` | Mean log10 star formation rate against stellar mass in redshift bins. | `allresults-history.py` `SFR_evolution` |
| `stellar_mass_halo_mass_relation` | Log10 of the mean stellar mass against halo mass in redshift bins. | `allresults-history.py` `StellarMassHaloMassRelation` |
| `black_hole_mass_function` | Black hole mass function near z = 0.1, 1, 2, 4, 6 and 8, with the TRINITY empirical model's mass functions. | `allresults-history.py` `BlackHoleMassFunction` |
| `quenched_fraction_evolution` | Quenched fraction of centrals and of satellites (orphans included) against stellar mass in redshift bins. | `allresults-history.py` `QuenchedFraction.StellarMassFunctionEvolution` |
| `concentration_evolution` | Median halo concentration against redshift in four halo-mass bins. | `allresults-history.py` `ConcentrationEvolution` |
| `metallicity_evolution` | Mean log10 of the stellar metallicity, in solar units (`MetalsStellarMass` over `StellarMass`, over a solar 0.02), against stellar mass in redshift bins. | `allresults-history.py` `MetallicityEvolution` |
| `h2_fraction_evolution` | Mean H2 fraction of cold gas against stellar mass in redshift bins. | `allresults-history.py` `H2FractionEvolution` |
| `star_formation_efficiency` | Median integrated star formation efficiency of centrals against cosmic time. | `allresults-history.py` `StarFormationEfficiency` |
| `central_satellite_counts` | Average numbers of centrals and satellites (orphans included) per redshift bin. | `allresults-history.py` `CentralSatelliteCounts` |
| `central_satellite_fraction` | Central and satellite (orphans included) fractions against redshift. | `allresults-history.py` `CentralSatelliteFraction` |
| `central_satellite_fraction_massive_quiescent` | Central and satellite (orphans included) fractions among the most massive quiescent galaxies against redshift. | `allresults-history.py` `CentralSatelliteFraction_MassiveQuiescent` |
| `quenched_central_satellite_counts` | Average numbers of quenched centrals and satellites (orphans included) per redshift bin. | `allresults-history.py` `QuenchedCentralSatelliteCounts` |
| `ffb_fraction_cut_down` | Fraction of resolved galaxies in the feedback-free-burst regime against redshift at the run's written snapshots, without a comparison run; satellites and orphans carry the value set when they were last classified as centrals. | `paper2_plots.py` figure 8 (listed in its header as `plot_23c_ffb_fraction_bk25`), cut down |

The package does not provide counterparts of `allresults-local.py`'s `half_mass_radius_vs_stellar_mass` or of `allresults-history.py`'s `StellarMassFunctionEvolution` and `SFRFunctionEvolution`. The other figures of `paper1_plots.py` (figures 2 to 12 and the referee-letter figures) and of `paper2_plots.py` (figures 1 to 7 and `FFBPropertiesContours_Combined`) have no registered counterpart; several of the same relations appear among the figures that correspond to figures of `allresults-local.py` and `allresults-history.py`.

## Build, Run, and Test

Build with the simulation package of the run file, from the repository root; for example, on mini-Millennium under each driver:

```bash
make MODEL=sage26 SIMULATION=mini-millennium
./mimic models/sage26/input/sage26_mini-millennium.yaml

make MODEL=sage26 SIMULATION=mini-millennium-horizontal
./mimic models/sage26/input/sage26_mini-millennium-horizontal.yaml
```

Any other run file under `input/` runs the same way with its own `SIMULATION=` selector; the output goes to `output/sage26-<simulation>/`. Useful checks, with the same `MODEL` and `SIMULATION` as the build:

```bash
make MODEL=sage26 SIMULATION=mini-millennium validate-modules
make MODEL=sage26 SIMULATION=mini-millennium check-generated
make MODEL=sage26 SIMULATION=mini-millennium tests-unit
make MODEL=sage26 SIMULATION=mini-millennium tests-integration
make MODEL=sage26 SIMULATION=mini-millennium tests-scientific
```

The scientific tier compares a run of the complete pipeline on the committed test trees with the package's baseline under `modules/_tests/baseline/`, and checks that the fresh output holds only finite values inside the ranges its property metadata declares; it belongs to the `mini-millennium` pair and reports not-applicable elsewhere. Model tests register in the default tiers only for the simulations in `FULL_MODEL_TEST_SIMULATIONS` (`scripts/discovery.py`); the horizontal packages' guard is the cross-format identity gate of `simulations/mini-millennium-horizontal/`, which runs `sage26` as one of its models.

## Memory Under the Horizontal Driver

On whole micro-Uchuu (50 snapshots, 100 Mpc/h box), [`input/sage26_micro-uchuu-horizontal.yaml`](input/sage26_micro-uchuu-horizontal.yaml), with only its output directory changed, peaked at 3.32 GB resident: the `Peak process RSS` line of the run's own memory profile, in GB of 1e9 bytes (a repeat read 3.36 GB). The run was unchunked (no `input.forest_chunks`), serial (no MPI), and used the default macOS allocator, on an Apple M3 Ultra with 512 GB of memory under macOS 27.3, built from commit `8cf73c60`.

`input.forest_chunks` bounds the working set by sweeping the forests in contiguous chunks; see the User Guide's [Chunked Horizontal Runs](../../docs/USER-GUIDE.md#chunked-horizontal-runs). What it saves for `sage26` has not been measured.

## Extending sage26

To add or change a module:

1. Work under `models/sage26/modules/<module_name>/`.
2. Declare supported processing modes, property dependencies, parameter dependencies, event contracts, tests and docs in `module_info.yaml`.
3. Add or update properties in `model_properties.yaml` only when the model's galaxy state changes.
4. Keep reusable model-local helper logic in `shared/`; do not promote it to core unless it is genuinely physics-agnostic.
5. Load each new SAGE26 parameter as required, with no default, and refuse every value the package does not support, naming the parameter.
6. Regenerate and validate with `make MODEL=sage26 SIMULATION=mini-millennium generate` and `make MODEL=sage26 SIMULATION=mini-millennium validate-modules`.

When creating a new model family from `sage26`, copy the needed modules into a new `models/<model>/` package and reconcile property names, units, parameters, tests, plots and run YAML there instead of mixing model packages at runtime. See [Creating Physics Modules](../../docs/DEVELOPER-GUIDE.md#creating-physics-modules) for the full workflow.

## Licence and Attribution

The package implements SAGE26, which is released under the MIT licence, Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE). SAGE26's licence is reproduced verbatim in [`LICENSE-SAGE26`](LICENSE-SAGE26), and every source file and header derived from SAGE26 carries a one-line notice pointing to it; Mimic's own MIT licence is the repository's [`LICENSE.txt`](../../LICENSE.txt). Redistributions of Mimic that include this package must keep both notices. SAGE26's software citation (its `CITATION.cff` at v1.1.2) is: Bradley, M. and Croton, D. J., *SAGE26: Semi-Analytic Galaxy Evolution model*, version 1.1.2, released 2026-12-13, Swinburne University of Technology, doi:10.5281/zenodo.24966616, <https://github.com/MBradley1985/SAGE26>; its preferred paper citation is the Bradley et al. (2026) entry under [References](#references).

## References

- Blitz & Rosolowsky (2006), ApJ, 650, 933 — the pressure-based molecular fraction.
- Bradley, M., Croton, D. J., Mostoghiu Paun, R. A., Dutta Chowdhury, D. and Willingham, J. (2026), SAGE26 Paper I: Modelling the baryon cycle from cosmic dawn to the present day, arXiv:2610.09564 — SAGE26.
- Carr et al. (2023), ApJ, 949, 21 — the bulk CGM cooling SAGE26's CGM recipe follows.
- Croton et al. (2006), MNRAS, 365, 11 — the original SAGE cooling and AGN feedback.
- Croton et al. (2016), ApJS, 222, 22 — SAGE: model calibration and basic results.
- Dekel & Birnboim (2006), MNRAS, 368, 2 — the shock mass.
- Gunn, J. E. & Gott, J. R. (1972), ApJ, 176, 1 — the ram-pressure stripping criterion.
- Hirschmann et al. (2016), MNRAS, 461, 1760 — the energy-based ejection.
- Li et al. (2024), arXiv:2311.14662 — the feedback-free-burst threshold halo mass (their eq. 2) and fraction (their eq. 3), as SAGE26 cites them, and the outflow of a burst (their eqs. 23 to 25), the source of `FFBMaxMassLoading`.
- Muratov et al. (2015), MNRAS, 454, 2691 — the FIRE mass loading.
- Navarro, Frenk & White (1997), ApJ, 490, 493 — the NFW halo profile.
- Tonini et al. (2016), MNRAS, 459, 4109 — merger and instability bulges.
- Voit (2015), ApJL, 808, L30 — self-regulating precipitation, cited by SAGE26's README for the two-regime CGM.
