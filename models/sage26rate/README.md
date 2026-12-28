# sage26rate Model Package

**sage26rate** will hold a rate version of [`sage26`](../sage26/README.md) as an example of Mimic's rate mode, and is not a published model. At this stage it is a stepped copy of that package, with its modules renamed to `sage26rate_*`: the physics of `sage26`'s shipped run files, with their timestep scheme and parameter values. Its baryonic reservoirs, their metals and the bulge pair (`BulgeMass`, `MetalsBulgeMass`) are double precision, and the reservoirs and their metals are declared as conserved quantities, so its galaxies differ from `sage26`'s. The change of precision propagates through the recipes, so individual galaxies can differ by more than rounding: on mini-Millennium at z = 0 the two packages give the same galaxies, types and regimes, the median relative difference in each of those fifteen properties is below 1e-6 and their summed values agree to better than 1e-6, while the largest difference among them is 0.9% (one `MetalsColdGas`) and `CoolingRate` differs by 2.5% in one galaxy. These figures are for that run only.

It ships run files for mini-Millennium (vertical and horizontal) and Millennium in `input/`, so build and run it with `MODEL=sage26rate` and the matching `SIMULATION`. The science scope, pipeline, parameters and figures are described in [`models/sage26/README.md`](../sage26/README.md), apart from the switches below.

## One Configuration

`sage26` selects among prescriptions with run-file switches. This package has none of them: each module holds the one path that `sage26`'s shipped values select, and a run file that carries one of these keys is refused at start-up, as any key no module reads is.

| Switch of `sage26` | Its value there | What this package runs |
| --- | --- | --- |
| `ReionizationOn` | 1 | Gnedin (2000) suppression of the infall |
| `CGMrecipeOn` | 1 | The two-regime circumgalactic medium |
| `EnhancedStarFormationOn` | 1 | Feedback-free bursts, classified as Li et al. (2024) |
| `ConcentrationOn` | 3 | The halo concentration inverted from Vmax/Vvir |
| `SFprescription` | 1 | Star formation from the Blitz & Rosolowsky (2006) molecular gas |
| `H2RadialIntegrationOn` | 1 | That gas integrated over the disk's annuli |
| `H2RadialNBins` | 25 | `MIMIC_SAGE_H2_RADIAL_NBINS` in `shared/sage_h2_physics.h` |
| `H2RadialRMaxFactor` | 5.0 | `MIMIC_SAGE_H2_RADIAL_RMAX_FACTOR` in the same header |
| `StarburstColdGasOn` | 1 | Starbursts that consume the total cold gas |
| `SupernovaRecipeOn` | 1 | Supernova feedback |
| `FIREmodeOn` | 1 | The FIRE mass loading and energy-based ejection |
| `RamPressureStrippingOn` | 1 | Ram-pressure stripping of satellites' cold gas |
| `AGNrecipe` | 2 | Bondi–Hoyle radio-mode accretion, and black-hole growth in mergers and instabilities |
| `BulgeSizeOn` | 3 | Separate merger and instability bulge sizes (Tonini et al. 2016) |
| `DiskInstabilityOn` | 1 | The disk instability |
| `DarkSAGEMode` | 0 | Disks that are not radially resolved |
| `DustySAGEMode` | 0 | No dust |

`sage26`'s optional `KarpovModeOn` and `H2DepletionMode`, which accept only 0 and which its run files leave out, are not here either. Nor are its modules `sage26_calculate_cooling_budget`, `sage26_radio_mode_heating` and `sage26_apply_cooling`, which cool only with `CGMrecipeOn` 0: `sage26rate_regime_aware_cooling` owns all the cooling, and the cooling tables with it. A process is switched off by removing its module and the parameters only that module reads from the run file, where the other modules' start-up checks allow it.

## Licence and Attribution

The package implements SAGE26, which is released under the MIT licence, Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE). SAGE26's licence is reproduced verbatim in [`LICENSE-SAGE26`](LICENSE-SAGE26), and every source file and header derived from SAGE26 carries a one-line notice pointing to it; Mimic's own MIT licence is the repository's [`LICENSE.txt`](../../LICENSE.txt). Redistributions of Mimic that include this package must keep both notices. SAGE26's software citation (its `CITATION.cff` at v1.1.2) is: Bradley, M. and Croton, D. J., *SAGE26: Semi-Analytic Galaxy Evolution model*, version 1.1.2, released 2026-12-13, Swinburne University of Technology, doi:10.5281/zenodo.24966616, <https://github.com/MBradley1985/SAGE26>; its preferred paper citation is the Bradley et al. (2026) entry under [References in `models/sage26/README.md`](../sage26/README.md#references).
