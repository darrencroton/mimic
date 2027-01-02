---
name: mimic-sam-reference
description: Domain theory pack for Mimic - semi-analytic galaxy modelling (SAM) concepts tied to this codebase. Load when a task mentions galaxy formation physics, merger trees, halos, subhalos, FoF groups, galaxy Types 0/1/2/3, baryon reservoirs (HotGas, ColdGas, EjectedGas, StellarMass, ICS), cooling, star formation, supernova or AGN feedback, black holes, metallicity, reionization, infall, reincorporation, mergers, orphans, dynamical friction, cosmology (Omega_m, h, redshift, scale factor), units like 1e10 Msun/h or Mpc/h, abundance matching / SHAM, halo occupation distribution / HOD, or when interpreting what a physics plot or property value MEANS scientifically. Assume the reader has zero astrophysics background.
---

# Mimic SAM Reference — the physics behind the code

This skill explains what Mimic actually computes, for someone with no galaxy-formation background. Every concept is tied to a real Mimic property, module, file, or data product. It is a reference, not a runbook: load it to understand *meaning*, then route to the sibling skill that owns the *mechanics*.

## When to use / when NOT to use

Use this skill when you need to understand what a property, module, parameter, or plot means physically; when judging whether an output value is credible; or when a task uses astrophysics vocabulary you do not know.

Do NOT use it for:
- Plot registry/profile/figure-contract mechanics → see the `mimic-plots-and-analysis` skill (interpretation of what plots *show* is here, in `references/diagnostics-interpretation.md`).
- Property YAML schema, generated code, precision policy mechanics → see the `mimic-properties` skill.
- Writing or modifying physics modules → see the `mimic-modules` skill.
- Vertical readers, simulation packages, catalog fields → see the `mimic-simulations-and-readers` skill.
- Proving a scientific claim with numbers and tolerances → see the `mimic-scientific-method` skill.
- Why past physics decisions were made (parity quirks, precision history) → see the `mimic-failure-archaeology` skill.

## First actions when handed a physics task

1. Read the relevant module README/docs: `models/<model>/modules/<module>/` (check `module_info.yaml` `docs.physics` key) and `models/<model>/README.md` for the science scope and citations.
2. Read the model-local shared helpers under `models/<model>/shared/` — sage16 keeps its scientific constants and common physics functions there.
3. Read the run YAML pipeline (`models/sage16/input/sage16_mini-millennium.yaml`) to see the exact module order and parameter values in force.
4. Look up every property you will touch in `models/<model>/model_properties.yaml`, `src/core/core_properties.yaml`, or `simulations/<sim>/halo_properties.yaml` — the `description`, `units`, `range`, and `notes` fields are the authoritative one-line physics definitions.
5. Before claiming any scientific result, apply numbers-before-claims (see the `mimic-scientific-method` skill).

## 1. The big picture

A **semi-analytic model (SAM)** of galaxy formation works like this:

1. An **N-body simulation** (run elsewhere, not by Mimic) evolves only dark matter — collisionless particles under gravity — in a periodic box from the early universe to today, saving **snapshots** at fixed times.
2. A halo finder groups particles into **halos** (gravitationally bound clumps of dark matter) at each snapshot, and a tree builder links each halo to its **progenitors** (the halos at the previous snapshot that merged to form it). The result is a **merger tree** per final halo. These trees are Mimic's *input*.
3. The SAM walks each tree from earliest to latest snapshot and applies simplified, calibrated equations for the **baryonic** physics (ordinary matter: gas, stars, black holes) that the dark-matter-only simulation could not follow: gas falls in, cools, forms stars, explodes, gets ejected, comes back, merges.
4. The output is a **mock galaxy catalogue**: for every surviving galaxy at each requested snapshot, a set of galaxy properties (stellar mass, gas mass, star formation rate, ...).

Why SAMs exist: a full hydrodynamic simulation of the same volume takes months on a supercomputer; a SAM re-runs the baryonic physics over precomputed trees in minutes on a laptop. That makes SAMs the tool of choice for exploring parameter space and large volumes.

What Mimic adds over legacy SAMs (e.g. original SAGE): a **physics-agnostic core** (tree traversal, memory, config, validation, output live in `src/` and know nothing about galaxies), **runtime-configurable module pipelines** (the physics is an ordered list of modules in the run YAML, not hard-coded), and separate **model and simulation package selector axes** (`models/<model>/` owns physics, `simulations/<sim>/` owns the input catalog). Supported combinations require a matching run file, consistent properties, and validation; do not claim an untested Cartesian-product guarantee. See the `mimic-architecture-contract` skill for the design contract.

## 2. Halo and galaxy taxonomy; tree vocabulary

- **FoF group**: a friends-of-friends group — the halo finder's top-level object, a cluster of dark matter that may contain several distinct bound clumps. Mimic processes one FoF group's members together in one FoF workspace.
- **Subhalo**: a bound clump inside a FoF group. The largest is the "central" subhalo; the rest are satellites that fell in earlier.
- **Galaxy `Type`** (property in `src/core/core_properties.yaml`, output range 0–2):
  - **Type 0** — central galaxy of the FoF group's main subhalo. The only galaxy that receives fresh cosmological gas infall.
  - **Type 1** — satellite galaxy in a still-resolved subhalo. Keeps its own halo properties but no longer accretes; its hot gas can be stripped.
  - **Type 2** — **orphan**: its own subhalo is no longer tracked, typically because it dropped below the simulation's resolution (particles were tidally stripped until the finder lost it), but the galaxy inside should still exist. A module can also create such records. A galaxy inherited from a non-main progenitor becomes an orphan, and its subsequent lifetime is model-dependent: SAGE uses a merger clock, while `sham_retire_orphans` retires it before matching. `make_orphan` in `src/core/inheritance.c` zeroes `Mvir`/`Len` but preserves `Rvir`/`Vvir`.
  - **Type 3** — consumed or retired record. Internal only and omitted from output.
- **The five tree links** (core roles in `core_properties.yaml` `required_inputs`): `Descendant` (the descendant at a later snapshot), `FirstProgenitor` (the start of the catalogue's ordered progenitor chain at an earlier snapshot; the rule for choosing it depends on the catalogue), `NextProgenitor` (sibling chain of additional parents), `FirstHaloInFOFgroup` (the FoF central), `NextHaloInFOFgroup` (sibling chain within the FoF group).
- **Snapshots and `a_list`**: each simulation package ships `<name>.a_list`, one scale factor `a` per line, earliest to latest; line count defines the snapshot count. Convert to **redshift** with `z = 1/a − 1` (a=1 is today, z=0; a=0.5 is z=1, when the universe was half its current size).
- **Halo structural properties** (one-liners; YAML descriptions are authoritative):
  - `Mvir` — virial mass (units 1e10 Msun/h): for a FoF central, the catalogue's halo mass where non-negative, in the definition the simulation package supplies (M200c for Millennium, the Rockstar virial mass for Uchuu); otherwise particle count times particle mass.
  - `Rvir` — virial radius: the radius within which `Mvir` would have a mean density of 200× the critical density (Mpc/h).
  - `Vvir` — virial velocity: circular orbit speed at `Rvir`, `Vvir = sqrt(G·Mvir/Rvir)` (km/s).
  - `Vmax` — the maximum of the circular-velocity curve; more robust than `Mvir` for stripped subhalos.
- **SAGE quirk**: sage16 updates `Rvir`/`Vvir` only when `Mvir` grows, mirroring legacy SAGE — halos never "shrink" structurally. Marked with `// SAGE parity:` comments; never "fix" in sage16 (see the `mimic-failure-archaeology` skill).
- **Infall properties**: when a Type 0 galaxy becomes a satellite or an orphan, Mimic records its preceding `Mvir`, `Vvir` and `Vmax` in `infallMvir`, `infallVvir` and `infallVmax`, at inheritance time in `src/core/inheritance.c`. A galaxy born on a satellite can retain `-1` until its first such transition. Output writes zero for centrals.
- **Merger clock / dynamical friction**: a satellite orbiting inside a bigger halo is dragged inward by **dynamical friction** (its gravity raises a wake behind it that pulls it back). sage16 estimates the time-to-merge when a subhalo is lost (`sage_initialise_merger_clock` sets `MergTime`, in code time units) and merges the orphan into the central when the clock expires (`sage_resolve_mergers_and_disruption`).

## 3. The baryon cycle (sage16 pipeline)

The universe's ordinary matter cycles between named **reservoirs** attached to each galaxy. In words:

```text
cosmic gas --infall--> HotGas --cooling--> ColdGas --star formation--> StellarMass
                 ^                   ^         |                            |
                 |                   |     SN feedback              recycling (RecycleFraction)
        reincorporation         reheated       |
                 |                   |         v
             EjectedGas <--ejected-- (energetic outflow)
Metals mirror every flow (MetalsHotGas, MetalsColdGas, ...); BlackHoleMass grows in
mergers/instabilities; disrupted satellites' stars -> ICS (intracluster stars).
```

Reservoir properties, all in `models/sage16/model_properties.yaml` with these descriptions: `HotGas` (hot gas mass in halo atmosphere), `ColdGas` (cold gas mass available for star formation), `EjectedGas` (mass of gas ejected from galaxy by feedback), `StellarMass` (total stellar mass), `BulgeMass` (stellar mass in bulge component — the central spheroid, built by mergers and instabilities, vs the rotating disk), `ICS` (intracluster stellar mass — stars unbound from disrupted satellites), `BlackHoleMass` (central supermassive black hole mass), plus the metal mirrors `MetalsStellarMass`, `MetalsBulgeMass`, `MetalsColdGas`, `MetalsHotGas`, `MetalsEjectedGas`, `MetalsICS`. Transport scratch properties (`output: false`, reset per snapshot) carry flows between modules within a substep: `InfallingGas`, `CoolingGas`, `NewStellarMass`, `SupernovaReheatedMass`, `SupernovaEjectedMass`, `QuasarModeBHaccretionMass`.

Pipeline order (verified against `models/sage16/input/sage16_mini-millennium.yaml`; `SubSteps: 10` divides each snapshot interval into 10 substeps):

| Stage | Module(s) | Physics in plain words | Key parameters |
|---|---|---|---|
| Reionization (pre_timestep) | `sage_reionization` | Early-universe UV radiation heats gas so small halos can't hold their share of baryons; suppresses infall in low-mass halos | `GlobalBaryonFraction` (0.17) |
| Infall budget (pre_timestep) | `sage_prepare_infall_budget` | Computes how much fresh gas the FoF halo should have: baryon fraction × Mvir minus baryons already present | `GlobalBaryonFraction` |
| Disk size (pre_timestep) | `sage_set_disk_scale_radius` | Sets `DiskScaleRadius` from halo spin — spinning gas settles into a rotating disk | — |
| Merger clock (pre_timestep) | `sage_initialise_merger_clock` | Starts `MergTime` (dynamical-friction countdown) for newly orphaned satellites | — |
| Infall + return | `sage_apply_infall`, `sage_reincorporation` | Adds the infall budget to the central's `HotGas`; slowly returns `EjectedGas` to `HotGas` | `ReIncorporationFactor` (0.15) |
| Stripping | `sage_satellite_stripping` | Removes hot gas from satellites into the central's hot atmosphere | — |
| Cooling + AGN heating | `sage_calculate_cooling_budget`, `sage_radio_mode_heating`, `sage_apply_cooling` | Hot gas radiates energy (rate set by the Sutherland & Dopita cooling function `CoolingLambda`) and condenses to `ColdGas`; the black hole's "radio mode" jets offset cooling in massive halos | `AGNrecipe` (2 = Bondi), `RadioModeEfficiency` (0.08) |
| Star formation + SN feedback | `sage_calculate_star_formation`, `sage_calculate_supernova_feedback`, `sage_apply_star_formation_supernova` | Cold gas above a critical surface density forms stars; supernovae reheat some cold gas back to hot and eject some from the halo entirely | `SfrEfficiency` (0.05), `StarFormingDiskFactor` (3.0), `FeedbackReheatingEpsilon` (3.0), `FeedbackEjectionEfficiency` (0.3) |
| Disk instability | `sage_disk_instability`, `sage_quasar_mode`, `sage_starburst_feedback` | Too-massive disks buckle: gas/stars move to the bulge, feeding the black hole (quasar mode) and triggering a starburst | `BlackHoleGrowthRate` (0.015), `QuasarModeEfficiency` (0.005) |
| Metal enrichment | `sage_apply_metal_enrichment` | Newly formed stars return metals (elements heavier than helium) to the gas; must run after the disk-instability chain (SAGE ordering) | `Yield` (0.025), `RecycleFraction` (0.43), `FracZleaveDisk` (0.0) |
| Mergers/disruption (`satellite_mergers` phase) | `sage_resolve_mergers_and_disruption` (full-halo, emits `merger` event) → `sage_quasar_mode`, `sage_starburst_feedback` (per-event consumers) | Expired merger clocks merge satellites into centrals; major mergers (mass ratio > `ThresholdMajorMerger`) destroy disks into bulges; fragile satellites are disrupted into `ICS` | `ThresholdMajorMerger` (0.3), `ThresholdSatDisruption` (1.0) |

Full physics narrative with equations-in-words per module: `references/baryon-cycle.md`.

## 4. Units and h, for non-astronomers

- **h** is the dimensionless Hubble parameter: the universe's current expansion rate is `H0 = 100·h km/s/Mpc`. Historically uncertain, so simulators bake h into their units so results can be rescaled; h is 0.73 (Millennium) or 0.6774 (Uchuu) here.
- Mimic's **fixed internal reference basis** (`reference_units:` in `src/core/core_properties.yaml`): mass `1e10 Msun/h`, length `Mpc/h`, velocity `km/s`, time derived as length/velocity. All reader input is converted to this basis at the boundary (generated `unit_registry.h`); Msun = solar mass ≈ 1.989e33 g.
- Each property's `h_convention` is `carried` (value contains an h factor you must divide out; e.g. masses, lengths), `free` (no h dependence), or `none` (h not applicable; e.g. velocities). See the `mimic-properties` skill for mechanics.
- **Worked conversions** (h = 0.73): a mass of `10` code units = 10 × 1e10 Msun/h = 1e11 Msun/h = 1e11 / 0.73 ≈ **1.37e11 Msun**. A radius of `0.2` Mpc/h = 0.2 / 0.73 ≈ **0.27 Mpc**.
- **Code time unit** = (Mpc/h)/(km/s) ≈ 3.086e19 s / h ≈ 978 Gyr/h — huge, so times in code units are small fractions. Note `dT` (time since progenitor snapshot) is in code units in memory and in **Myr/h** in the output (its YAML says so), while `MergTime` is in raw code time units. `StarFormationRate` is converted to **Msun/yr** at output (`output_convert` in its YAML entry).

Magnitude sanity table (code units unless noted; derived from `range:` fields in the property YAMLs and the particle masses — use to spot garbage values):

| Property | Dwarf galaxy halo | Milky-Way-like | Galaxy cluster | YAML range cap |
|---|---|---|---|---|
| `Mvir` (1e10 Msun/h) | ~1–10 | ~100 (1e12 Msun/h) | ~1e4–1e5 | 1e6 (1e16 Msun/h) |
| `StellarMass` (1e10 Msun/h) | ~0.01–0.1 | ~4–6 | BCG ~50–100 | — |
| `StarFormationRate` (Msun/yr, output) | ~0.01–0.1 | ~1–3 | starburst ~100s | 1e4 |
| `Rvir` (Mpc/h) | ~0.05 | ~0.2 | ~1–2 | 10 |
| `Vvir`/`Vmax` (km/s) | ~30–80 | ~150–250 | ~1000–2000 | 5000 |

For `sage16`, check baryon accounting over the FoF group using the model's infall and reionization rules. A satellite's current `Mvir` can have fallen since infall, and an orphan's is zero. `sham` imposes no such baryon budget.

## 5. Shipped simulations

Verified from `simulations/<name>/simulation_info.yaml` (2026-07-04):

| Package | Box (Mpc/h) | Particle mass (1e10 Msun/h) | Ωm / ΩΛ / h | Notes |
|---|---|---|---|---|
| mini-millennium | 62.5 | 0.0860657 | 0.25 / 0.75 / 0.73 | Default; only trees `first_run.sh` downloads |
| millennium | 500.0 | 0.0860657 | 0.25 / 0.75 / 0.73 | Metadata only; symlink your own trees |
| micro-uchuu / -hdf5 / -ascii | 100.0 | 0.0327 | 0.3089 / 0.6911 / 0.6774 | Same data in L-Halo binary / CTrees-HDF5 / CTrees-ASCII |
| mini-uchuu | 400.0 | 0.0327 | 0.3089 / 0.6911 / 0.6774 | |
| uchuu | 2000.0 | 0.0327 | 0.3089 / 0.6911 / 0.6774 | Full Uchuu, CTrees-HDF5 |

The Uchuu family uses the Planck-2015 cosmology. **Rule of thumb (community convention, not a repo-enforced fact)**: a halo needs ≳20 particles to be minimally credible, so trust nothing below ~20 × particle_mass (≈1.7 code units for Millennium, ≈0.65 for Uchuu); statistical properties (mass functions) need more like 100+ particles. Running the *same* physics on Millennium and Uchuu boxes is a first-class robustness workflow: different cosmology, resolution, volume, and tree format expose resolution artefacts, cosmology hard-coding bugs, and reader bugs that a single simulation hides.

## 6. SHAM and HOD in two paragraphs

**Subhalo abundance matching (SHAM)** is the simplest way to paint galaxies onto halos: rank all (sub)halos in a volume by a mass/velocity proxy, rank observed galaxies by stellar mass, and match the two ranked lists so the N-th biggest halo hosts the N-th biggest galaxy — a *global* operation over a whole snapshot. Mimic's `models/sham` package splits this between modules, because FoF physics sees one FoF workspace at a time and the rank needs the whole snapshot: `sham_halo_history` builds each branch's peaks and mass history in `pre_timestep`, `sham_retire_orphans` drops lost subhalos after it, and **`sham_match_stellar_mass`** in `modules.post_snapshot` (horizontal driver only) orders every Type 0/1 row with `ShamVpeak` at or above a completeness floor by a chosen halo property and, for a resolved rank `r` (counted from zero) within the target, assigns the mass above which the target has `(r + 0.5) / V` galaxies per unit comoving volume, where `V` is the box volume (with scatter, the deconvolved target gives that mass, the scatter is then added and the result corrected to follow the target). **`sham_match_black_hole_mass`** does the same for black holes, with an order that may be correlated with the property instead of equal to it. Either can scatter in log mass at a fixed rank, with the target deconvolved first. The shipped runs that match stellar masses alone use the Baldry et al. (2012) GAMA double Schechter function converted to the simulation's `h`, without scatter; the example that matches both quantities has made-up targets and scatters each. The matched rows reproduce their target by construction, within the limits under *Scientific Status* of `models/sham/README.md`; the package makes no observational parity claim; what it does on real boxes, and how two of its catalogues lie beside published observations, is in `models/sham/README.md`.

**Halo occupation distribution (HOD)** is the statistical counterpart: instead of ranking, it says how many galaxies a host halo of mass `M` contains, as a function of mass alone. Mimic's `models/hod` package ships one dual-mode module, **`hod_populate`**, that creates the galaxies as new records (`module_create_record()`), which is why it exists as a package at all. The occupation law is the five-parameter form of Zheng et al. (2005) as fitted by Zheng, Coil & Zehavi (2007) to the SDSS `Mr < -20` sample: a central is present with probability `<Ncen> = 0.5 [1 + erf((log10 M - HODLogMmin) / HODSigmaLogM)]`, and a present central above `10^HODLogM0` brings `Poisson(lambda)` satellites with `lambda = ((M - 10^HODLogM0) / 10^HODLogM1)^HODAlpha` (so no satellite exists without a central). Satellites are placed at NFW radii inside the host's virial radius with the Duffy et al. (2008) concentration, isotropic directions and a Gaussian velocity offset of `Vvir / sqrt(2)` per axis; `HODGhost == 0` marks the sample, every other halo row stays as scaffold. It assigns no stellar mass (a threshold HOD has none), draws from a counter-based random generator keyed by host ID so results do not depend on traversal order, and, when configured with its `post_snapshot` callback, audits its realised density and satellite fraction against the law at every output snapshot. The published parameters were fitted with a different halo mass definition and cosmology than Mimic's catalogues carry, so the shipped runs are framework demonstrations, not a calibrated SDSS mock; the first real-box check is in `models/hod/README.md`.

## 7. Literature anchors (as the repo cites them)

From `models/sage16/README.md`: sage16 is a modular port of **SAGE** as calibrated in **Croton et al. (2016)** "Semi-Analytic Galaxy Evolution (SAGE): Model Calibration and Basic Results", with the physics lineage of **Croton et al. (2006)** "The many lives of active galactic nuclei" (the AGN radio-mode paper). Supporting citations: White & Frenk (1991) (the founding SAM framework), Sutherland & Dopita (1993) (cooling functions), Kauffmann & Haehnelt (2000) (BH growth in mergers), Somerville et al. (2001), Mo, Mao & White (1998) (disk sizes from spin), Binney & Tremaine (1987) (dynamical friction). From `models/sage26/README.md`: sage26 ports the subsystems of SAGE26's default configuration (Bradley et al. 2026, in preparation): the Croton et al. (2006, 2016) baryon cycle, Tonini et al. (2016) bulge sizes, Blitz & Rosolowsky (2006) molecular star formation, Muratov et al. (2015) FIRE mass loading with Hirschmann et al. (2016) energy-based ejection, the two-regime CGM about the Dekel & Birnboim (2006) shock mass, the NFW (Navarro, Frenk & White 1997) halo concentration and Li et al. (2024) feedback-free bursts. From `models/sham/README.md`: Conroy et al. (2006) and Vale & Ostriker (2006) (abundance matching), Behroozi et al. (2010) (abundance matching and its uncertainties, including scatter), Reddick et al. (2013) (scatter/proxy choice), Baldry et al. (2012) (the GAMA stellar mass function used as the target).

## References

- `references/baryon-cycle.md` — the full physics narrative per pipeline stage, with the transport-property handoffs.
- `references/diagnostics-interpretation.md` — what each sage16 figure shows, what healthy output looks like, and which parameter moves which feature.

## Provenance and maintenance

All facts verified against the live repo on 2026-07-04. Re-verify before relying:

- Pipeline order and parameter values: `cat models/sage16/input/sage16_mini-millennium.yaml`
- Reservoir property definitions: `grep -n -E 'name:|description:|units:' models/sage16/model_properties.yaml`
- Core halo properties and reference units: `sed -n '1,220p' src/core/core_properties.yaml`
- Cosmology/box/particle mass: `grep -sA2 -E 'omega|hubble_h|box_size:|particle_mass:' simulations/*/simulation_info.yaml`
- Figure inventory: `grep -A25 'SNAPSHOT_PLOTS' models/sage16/plots/figures/__init__.py`
- Citations: `models/sage16/README.md`, `models/sage26/README.md`, `models/sham/README.md` and `models/hod/README.md` (Zheng et al. 2005; Zheng, Coil & Zehavi 2007; Duffy et al. 2008; Berlind & Weinberg 2002)
- SAGE parity quirks: `grep -rn 'SAGE parity' src/ models/sage16/ | wc -l`
