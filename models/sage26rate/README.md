# sage26rate Model Package

**sage26rate** is a rate version of [`sage26`](../sage26/README.md), its parent, and an example of Mimic's rate mode. It is not a published model. Its modules are of three kinds. Six are rate laws, which the core integrates together. Fourteen are stepped modules with the prescriptions that `sage26`'s run files [select](#one-configuration) and [corrections to the metals](#corrections-to-the-metals), each named as its counterpart there with `sage26rate_` for `sage26_`. Four serve the rate phase and have no counterpart: `sage26rate_remember_heating`, `sage26rate_note_segment_start`, `sage26rate_sample_disk_history` and `sage26rate_record_rates`. The parameters have the values they have in the run files of `sage26`. One parameter is not set there, the limit on the [mass loading of a feedback-free burst](#the-mass-loading-of-a-feedback-free-burst). The package's baryonic reservoirs, their metals and the bulge pair (`BulgeMass`, `MetalsBulgeMass`) are double precision, and the reservoirs and their metals are declared as conserved quantities. The values of its run files are not fitted to this package's equations, and its galaxies differ from `sage26`'s ([What They Amount To](#what-they-amount-to)). One calibrated set exists, for the Millennium simulation ([The Calibrated Set](#the-calibrated-set)). How a law is written and checked is shown in [From a Stepped Model to a Rate Model](../sage16rate/ADAPTING.md), on the sister package `sage16rate`.

It ships run files for mini-Millennium (vertical and horizontal) and Millennium in `input/`, so build and run it with `MODEL=sage26rate` and the matching `SIMULATION`. The science scope, pipeline, parameters and figures are described in [`models/sage26/README.md`](../sage26/README.md), apart from what this README says and the switches [below](#one-configuration). The figures are `sage26`'s, named in `plots/figures.yaml`, except for the five modules in `plots/figures/`, whose labels or descriptions say what this package's output fields hold.

## Build, Run and Test

Run these from the repository root. The first line puts Mimic's Python environment, which `./scripts/first_run.sh` creates, on your path.

```bash
export PATH="$PWD/mimic_venv/bin:$PATH"
make MODEL=sage26rate SIMULATION=mini-millennium
./mimic models/sage26rate/input/sage26rate_mini-millennium.yaml
```

The galaxies are written to `output/sage26rate-mini-millennium/`. This tests the package, and leaves a test build behind, so build the package again before the next run:

```bash
make MODEL=sage26rate SIMULATION=mini-millennium tests
```

The tests of the [calibration bench](../../bench/mimic-bench/README.md), which also read this package's parameters and their ranges, are run by `make tests-bench`. Those that run Mimic need a build of `sage16`, from `make MODEL=sage16 SIMULATION=mini-millennium`, and skip without one.

[`kept_from_parent.yaml`](kept_from_parent.yaml) lists the files that are still `sage26`'s, unchanged but for the package's name, and the test `tests/integration/test_kept_from_parent.py` checks that each still matches. When it fails, apply the change to both files, or remove the pair from the list because the two now differ on purpose.

## The Rate Phase

The run files put these modules in the rate phase `flows`, which runs in each of ten substeps of fixed length, before any event. The core chooses the integrator's own steps within a substep, so the dynamic substeps of `sage26` are not used. The run files let it retry a step 200 times in a row (`max_rejections_per_step`), where Mimic's default is 30: when supernovae eject gas from a halo that has only begun to fill, the first step must be very short, and the core can need more than 30 retries to reach it.

- [`sage26rate_infall`](modules/sage26rate_infall/README.md): the snapshot's infall budget, gained by the FoF central's diffuse gas or lost from its gas, the ejected gas first
- [`sage26rate_reincorporation`](modules/sage26rate_reincorporation/README.md): the central's ejected gas back into its diffuse gas
- [`sage26rate_stripping`](modules/sage26rate_stripping/README.md): the excess diffuse gas of a Type 1 satellite to the central's
- [`sage26rate_cooling`](modules/sage26rate_cooling/README.md): a galaxy's hot gas and CGM to its cold gas, and a little of the hot gas to its black hole, whose heat holds back the radiative cooling and not the cold streams
- [`sage26rate_star_formation`](modules/sage26rate_star_formation/README.md): a galaxy's cold gas to stars, in feedback-free bursts too, and the gas their supernovae reheat and eject
- [`sage26rate_metal_yield`](modules/sage26rate_metal_yield/README.md): the metals those stars make

A central's diffuse gas is its CGM where its `Regime` is 0 and its hot gas otherwise. The README of each module gives its law and how it differs from `sage26`.

Three small modules stand around the rate phase, each entry in a phase of its own. [`sage26rate_remember_heating`](modules/sage26rate_remember_heating/README.md) comes first and last, and keeps the [heating radius](#the-heating-radius). Two sample the star formation histories of the disc: [`sage26rate_note_segment_start`](modules/sage26rate_note_segment_start/README.md) directly before the rate phase and [`sage26rate_sample_disk_history`](modules/sage26rate_sample_disk_history/README.md) directly after it.

The other modules of the substep are discrete events and run after that, ram-pressure stripping first. No discrete module changes the summed baryons of a FoF group. Those that make metals, or feed them to a black hole, which has no metal reservoir, declare `metals` in `changes_totals` of their `module_info.yaml`. The core stops a run in which a total changes undeclared. It judges a whole pass at once, all the galaxy-by-galaxy modules of a phase or one full-halo module with the consumers of its events, and lets the change through when any module of the pass declares the total, so it does not guard each module.

After the last substep [`sage26rate_record_rates`](modules/sage26rate_record_rates/README.md) turns the masses the laws and the bursts moved into the output rates, and writes the mass loading, the phases of the cold gas and the state of the cooling at the end of the snapshot.

## The Heating Radius

The black hole's accretion of hot gas keeps the gas inside a radius hot. The radius `Rheat` never shrinks, so past heating goes on holding the cooling back. The package follows equations 16 to 20 of Croton et al. (2016), with the cold streams of equations 19, 20 and 23 of Bradley et al. (2026): the heating is measured against the full radiative cooling, the black hole goes on accreting while the radius holds that cooling back, and the cold streams flow whatever the heating. By default `sage26` measures the heating against the whole cooling, streams included, that its radius has already reduced, holds the streams back too, and stops the accretion when the radius holds back all the cooling. Its option `PublishedRadioHeating` 1 gives the physics of this package. The README of [`sage26rate_cooling`](modules/sage26rate_cooling/README.md) gives the equations.

## The Mass Loading of a Feedback-Free Burst

Supernovae reheat `eta` units of cold gas per unit of stars formed. In a feedback-free burst (`FFBRegime` 1) this package takes `min(eta, FFBMaxMassLoading)`, in the gas reheated, in the energy left for ejection, in the metals that leave the disc and in the output `MassLoading`. The parameter is required, above 0, and 4.0 in the run files, where [`parameter_ranges.yaml`](parameter_ranges.yaml) holds it: the bench does not search it. In `sage26` the same parameter is optional, and its run files leave it out, so that its bursts have the ordinary loading. The starbursts of mergers and disc instabilities do not read it in either package.

The limit is an addition to the published model, in which supernova feedback operates in a burst as in the normal mode, at the same mass loading (SAGE26 Paper II, Bradley et al. 2026, arXiv:2612.10074). The value 4 is the outflow per unit of stars formed of Li et al. (2024, equations 23 to 25) for an efficiency of 0.2. The README of [`sage26rate_star_formation`](modules/sage26rate_star_formation/README.md) gives the equations and the reason.

## Rules to Know

- **A fully stripped disc is not stripped again, as in `sage26`.** Once ram pressure has stripped a satellite's gas disc to zero radius, gas that later cools onto it is not stripped again until the galaxy is a central again ([`sage26rate_ram_pressure_stripping`](modules/sage26rate_ram_pressure_stripping/README.md)). This is the rule of SAGE26 v1.1.2, which `sage26` follows; SAGE26 v1.2.0 and later strip such gas again.
- **A loss takes ejected gas first only in part, unlike `sage26`.** With no other flow, the ejected gas alone meets a halo's loss only if it holds at least twice the loss at the start of the interval. Otherwise part of the loss is drawn from the gas in the halo: with ejected gas equal to the loss, and enough gas in the halo, the halo supplies 37% of it (`exp(-1)`). The README of [`sage26rate_infall`](modules/sage26rate_infall/README.md) gives the law.

## Corrections to the Metals

These keep the metals of a gas reservoir from exceeding its gas. `sage26` can leave metals in a CGM that holds no gas.

- **New metals need a carrier.** The yield of the disk's star formation, a rate law, falls with the metal-free fraction of the gas that takes it. The yield of a starburst goes to the reservoirs `sage26` names only as far as their metal-free gas can carry it, then to the central's ejected gas under the same limit. What finds no carrier is not made.
- **Gas that leaves entirely takes all of its metals.** Every discrete module that takes part of a reservoir's gas does so through one function, `mimic_remove_gas` in [`shared/metallicity.h`](shared/metallicity.h), which leaves no metals without gas and nothing below zero. In the rate phase the core moves the metals with the gas, at the same specific rate.

The README of each module that a correction changes says what `sage26` does there.

## What They Amount To

The README of each module lists how it differs from `sage26`. The table gives masses summed over all galaxies of mini-Millennium at z = 0, each as a ratio to the parent's. This package ran from its shipped run file. The parent ran twice, both times with the fixed time-step scheme at 10 substeps in place of its dynamic one, as this package has: once otherwise as shipped, and once with `PublishedRadioHeating: 1` and `FFBMaxMassLoading: 4.0` added to its parameters and otherwise as shipped.

| Mass | Ratio to the parent as shipped, at 10 fixed substeps | Ratio to the same with `PublishedRadioHeating` 1 and `FFBMaxMassLoading` 4 |
| --- | --- | --- |
| Stars | 1.22 | 0.96 |
| Cold gas | 1.17 | 1.00 |
| Hot gas | 0.92 | 1.01 |
| CGM | 1.03 | 1.03 |
| Black holes | 1.77 | 1.11 |

Nothing was tuned to bring the two together. Each ratio is the effect of all the differences that remain between the two runs at once, and these runs do not say which of them causes it.

## The Calibrated Set

The set is in `bench/calibrations/sage26rate-millennium-ss10.yaml`. It was fitted to one statistic, the z = 0 stellar mass function of Baldry et al. (2008), on Millennium tree files 0 to 7 at 10 substeps. Its best run fails all four statistics held back from the fit, so no agreement with those is claimed; the file's header gives them and the set's other limits. To use it, copy its `parameters` into `modules.parameters` of a copy of `input/sage26rate_millennium.yaml`, and in that copy set `first_file: 0`, `last_file: 7` and `SubSteps: 10`, the box and step count the set belongs to, and an `output_directory` of its own. Do not edit the shipped run file.

The set records the SHA-256 of the Millennium run file and of `parameter_ranges.yaml`, so `make tests-bench` fails on it after a change to either. If you are turning this package into a model of your own, the set does not belong to it: take its file out. If the package stays this one, withdraw the set as [`bench/calibrations/README.md`](../../bench/calibrations/README.md) says.

## Adding a Rate Law

[From a Stepped Model to a Rate Model](../sage16rate/ADAPTING.md) explains [the metadata and the law](../sage16rate/ADAPTING.md#one-process-step-by-step), lists [the steps for a law of your own](../sage16rate/ADAPTING.md#adding-a-law-of-your-own), and has the scripts that [check it](../sage16rate/ADAPTING.md#checking-a-rate-model) and show [what it changes](../sage16rate/ADAPTING.md#what-a-law-changes). Here a central's diffuse gas is its CGM or its hot gas ([The Rate Phase](#the-rate-phase)), so a law that moves it declares a transfer for each, as `sage26rate_reincorporation` does. In place of those in the guide's last step, these places count or list this package's modules or parameters:

- This README counts the modules of each kind in its first paragraph, and lists the six laws under [The Rate Phase](#the-rate-phase).
- `models/sage26rate/modules/_tests/test_integration_sage26rate_rate_model.py` expects six rate modules in an assertion, and says six in two docstrings.
- `models/sage26rate/modules/_tests/test_unit_sage26rate_rate_phase.c` runs the six laws together in `test_ejection_from_a_filling_halo`. Add yours if it should be among them.
- The [Developer Guide](../../docs/DEVELOPER-GUIDE.md#rate-callback-contract), the [User Guide](../../docs/USER-GUIDE.md) and Mimic's [README](../../README.md) say that six of `sage26`'s processes are rate laws.
- `bench/mimic-bench/tests/test_rate_specs.py` lists, as `held` under `sage26rate`, the parameters that `parameter_ranges.yaml` does not search. That list and [the calibrated set](#the-calibrated-set) belong to the packages Mimic ships, not to a package made from them.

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
| `H2RadialNBins` | 25 | `MIMIC_SAGE_H2_ANNULI` in `shared/sage_h2_physics.h` |
| `H2RadialRMaxFactor` | 5.0 | 25 annuli of `MIMIC_SAGE_H2_ANNULUS_WIDTH`, 0.2 scale radii, in the same header |
| `StarburstColdGasOn` | 1 | Starbursts that consume the total cold gas |
| `SupernovaRecipeOn` | 1 | Supernova feedback |
| `FIREmodeOn` | 1 | The FIRE mass loading and energy-based ejection |
| `RamPressureStrippingOn` | 1 | Ram-pressure stripping of satellites' cold gas |
| `AGNrecipe` | 2 | Bondi–Hoyle radio-mode accretion, and black-hole growth in mergers and instabilities |
| `BulgeSizeOn` | 3 | Separate merger and instability bulge sizes (Tonini et al. 2016) |
| `DiskInstabilityOn` | 1 | The disk instability |
| `DarkSAGEMode` | 0 | Disks that are not radially resolved |
| `DustySAGEMode` | 0 | No dust |

`sage26`'s optional `KarpovModeOn` and `H2DepletionMode`, which accept only 0 and which its run files leave out, are not here either. Nor are its modules `sage26_calculate_cooling_budget`, `sage26_radio_mode_heating` and `sage26_apply_cooling`, which cool only with `CGMrecipeOn` 0: `sage26rate_cooling` owns all the cooling, and the cooling tables with it. A process is switched off by removing its module and the parameters only that module reads from the run file, where the other modules' start-up checks allow it.

## Licence and Attribution

The package implements SAGE26, which is released under the MIT licence, Copyright (c) 2019-2026 Semi-Analytic Galaxy Evolution (SAGE). SAGE26's licence is reproduced verbatim in [`LICENSE-SAGE26`](LICENSE-SAGE26), and every source file and header derived from SAGE26 carries a one-line notice pointing to it; Mimic's own MIT licence is the repository's [`LICENSE.txt`](../../LICENSE.txt). Redistributions of Mimic that include this package must keep both notices. SAGE26's software citation (its `CITATION.cff` at v1.1.2) is: Bradley, M. and Croton, D. J., *SAGE26: Semi-Analytic Galaxy Evolution model*, version 1.1.2, released 2026-12-13, Swinburne University of Technology, doi:10.5281/zenodo.24966616, <https://github.com/MBradley1985/SAGE26>; its preferred paper citation is the Bradley et al. (2026) entry under [References in `models/sage26/README.md`](../sage26/README.md#references).
