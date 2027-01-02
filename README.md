# Mimic: A Physics-Agnostic Galaxy Evolution Framework

```text
    __  ___  ____  __  ___  ____  ______
   /  |/  / /  _/ /  |/  / /  _/ / ____/
  / /|_/ /  / /  / /|_/ /  / /  / /
 / /  / / _/ /  / /  / / _/ /  / /___
/_/  /_/ /___/ /_/  /_/ /___/  \____/
```

## The Problem

Cosmological N-body simulations tell us where dark matter halos form and how they merge, but they say nothing about the galaxies inside them. Semi-analytic models (SAMs) bridge that gap: they apply physically motivated prescriptions for gas cooling, star formation, feedback, and mergers to halo merger trees, producing mock galaxy catalogues in minutes rather than the months a full hydrodynamic simulation would take.

The catch is that traditional SAMs are monolithic. The physics is hard-wired into the source code, so testing a different feedback prescription, dropping a process to measure its effect, or comparing two model variants means editing C code, recompiling, and hoping nothing else silently changed. The science question — *what does this physics choice do to the galaxy population?* — gets buried under software archaeology.

**Mimic** separates the two concerns. A physics-agnostic core owns tree processing, memory, I/O, validation, and output provenance. The astrophysics lives in self-contained **model packages** — collections of runtime modules that you select, order, and parameterise in a YAML file. The input side is modular in the same way: **simulation packages** wrap each merger-tree catalogue with its cosmology and units. Changing the physics pipeline means editing configuration, not code; entirely different galaxy formation models run on the same infrastructure, and the same model runs unchanged across different simulations.

## What You Can Do With It

- **Generate mock galaxy catalogues** from halo merger trees: stellar masses, gas reservoirs, star formation rates, black holes, metals, and positions, written as self-documenting HDF5 or compact binary.
- **Experiment with the physics.** Disable a feedback channel, swap an AGN mode, reorder a pipeline stage, or use the `halos-only` package for pure halo tracking with no galaxy physics — all with the active pipeline recorded in the output for reproducibility.
- **Swap the simulation under the model.** Simulation packages are as interchangeable as models: run identical physics on different merger-tree catalogues — a small box for development, a larger one for production, different resolutions or cosmologies to test the robustness of your conclusions.
- **Process a whole snapshot at a time.** Besides walking each merger tree through its history, Mimic can sweep a simulation one entire snapshot at a time with its horizontal driver — the groundwork for physics that needs a snapshot's whole population at once (FoF physics still runs one FoF group at a time; the horizontal driver additionally runs `modules.post_snapshot` modules once per snapshot over the whole population, see [Snapshot-wide modules](docs/USER-GUIDE.md#snapshot-wide-modules)). Horizontal input is converted once from the tree formats Mimic already reads, and the shipped horizontal packages are set up for data that has already been converted.
- **Build your own model.** Properties and modules are declared in YAML metadata and generated into type-safe C, so a new physics module is a small, testable unit rather than a patch across a monolith. Every model package is self-contained: its physics, properties, parameters, tests, and plots live together under `models/<model>/`.
- **Start from shipped, validated physics.** Mimic comes with ready-to-run model packages — the current default, `sage16`, is a modular port of the published SAGE model, scientifically close to the original code: on mini-Millennium, halo properties are bit-identical, galaxies match one to one apart from a single z = 0 satellite, and most agree to about one part in 10⁶ in their baryonic properties, not bit for bit (see [its README](models/sage16/README.md#agreement-with-original-sage)). `sage26` implements SAGE26 v1.1.2, a major update to SAGE (Bradley et al. 2026, arXiv:2610.09564), and ships run files for the same simulations as `sage16`; with Mimic's remaining core differences from SAGE26 switched to SAGE26's behaviour in a separate build that is not shipped it reproduces SAGE26 v1.1.2's output on mini-Millennium bit for bit, at the precision SAGE26 stores it, in every compared property, and on Mimic's own core it agrees at the population level (on mini-Millennium every population total within 0.2% and 84 of 89 mass-function bins within 1%) but not galaxy for galaxy (see [its README](models/sage26/README.md#agreement-with-sage26-v112)).
- **Inspect results immediately** with a plotting suite covering the standard diagnostics: mass functions, scaling relations, gas fractions, star formation histories, and more.

## Who It's For

- **Researchers** who need mock catalogues for survey design, clustering studies, or comparison with observations.
- **Galaxy formation modellers** who want to isolate and test individual physical prescriptions, or develop new models on proven infrastructure.
- **Developers** who want a disciplined, metadata-driven SAM framework with a three-tier test suite (unit, integration, scientific) underneath.

## Quick Start

From a fresh clone to your first galaxy catalogue and plots:

```bash
git clone https://github.com/darrencroton/mimic.git
cd mimic
./scripts/first_run.sh    # creates directories, downloads mini-Millennium trees, sets up Python
make                      # builds the default model and simulation (sage16, mini-Millennium)
./mimic models/sage16/input/sage16_mini-millennium.yaml
```

This evolves galaxies through the mini-Millennium simulation ([Springel et al. 2005](http://arxiv.org/abs/astro-ph/0504097)) with the default model's full physics pipeline and writes the catalogue to `output/sage16-mini-millennium/`. Then visualise it:

```bash
source mimic_venv/bin/activate
python plot/mimic-plot/mimic-plot.py --param-file=models/sage16/input/sage16_mini-millennium.yaml
deactivate
```

You'll find mass functions, scaling relations, star formation histories, and more under `output/sage16-mini-millennium/plots/`. Mimic also writes a ready-to-run analysis script (`example_Mvir_Len_plot.py`) into the output directory so you can start exploring the catalogue in Python straight away.

Any other model + simulation pairing runs the same way — build with `make MODEL=<name> SIMULATION=<name>` and point `./mimic` at the matching run file. For dark-matter halo catalogues without galaxy physics, use `make MODEL=halos-only SIMULATION=mini-millennium` and `models/halos-only/input/halos-only_mini-millennium.yaml`. For `sage26`, build with `make MODEL=sage26 SIMULATION=mini-millennium` and run `./mimic models/sage26/input/sage26_mini-millennium.yaml`; its `input/` directory has a run file for every simulation `sage16` supports. The `sage16rate` package is a worked example of Mimic's rate mode, built from `sage16`: its continuous processes are written as rate laws that the core integrates together. It is not a published model: its run files carry the parameter values of `sage16`, which are not fitted to these equations, and one calibrated set exists, for Millennium tree files 0 to 7 at 10 substeps, in `bench/calibrations/sage16rate-millennium-ss10.yaml`. Start with [its README](models/sage16rate/README.md), and [`ADAPTING.md`](models/sage16rate/ADAPTING.md) shows how to write a law of your own. The [`sage26rate`](models/sage26rate/README.md) package does the same for part of `sage26`: six of its processes are rate laws and the rest stepped modules. The parameter values of its run files are likewise not fitted to these equations, and it too has one calibrated set, for the same trees and step count, in `bench/calibrations/sage26rate-millennium-ss10.yaml`. The `hod` package populates halos with a halo occupation distribution, creating its satellite galaxies at run time. The `sham` package assigns stellar masses, black hole masses or both by abundance matching to target mass functions. `hod` and `sham`'s matching run on the horizontal fixtures and the real micro-Uchuu box, and each package's README lists its run files.

**Prerequisites**: a C compiler (gcc or clang), GNU Make, and Python 3.12, the one version Mimic is developed and tested on (see the [User Guide](docs/USER-GUIDE.md#prerequisites)). HDF5 libraries are recommended (build with `make USE-HDF5=no` without them); MPI is optional for parallel runs.

## Where to Go Next

The documentation follows your journey:

| You're asking | Read |
| --- | --- |
| *How do I use Mimic for my science?* | **[User Guide](docs/USER-GUIDE.md)** — workflows for running simulations, configuring physics, reading outputs, and plotting, plus troubleshooting |
| *How do I extend or modify Mimic?* | **[Developer Guide](docs/DEVELOPER-GUIDE.md)** — architecture, writing physics modules, the property system, adding simulations, and testing |
| *Why is it designed this way?* | **[Vision](docs/VISION.md)** — the architectural principles and design boundaries |
| *What style should contributions follow?* | **[Style Guide](docs/STYLE-GUIDE.md)** — naming, comments, documentation, metadata, tests, and review conventions |

Useful entry points along the way:

- **`models/<model>/README.md`** — every model package documents its own scientific scope, pipeline, and references; see [models/](models/) for what's shipped
- **[plot/mimic-plot/README.md](plot/mimic-plot/README.md)** — the plotting manual: available plots, options, and adding new figures
- **[convert/mimic-convert/README.md](convert/mimic-convert/README.md)** — the converter manual: converting merger trees to horizontal input
- **[bench/mimic-bench/README.md](bench/mimic-bench/README.md)** — the bench manual: calibrating a model against observations
- **[experiments/lab-ladder/README.md](experiments/lab-ladder/README.md)** — the ladder manual: galaxy formation built up one step at a time, on three boxes
- **[tests/README.md](tests/README.md)** — running the test suite
- **[CHANGELOG.md](CHANGELOG.md)** — what changed in each release

## Citation

Cite Mimic as given in [`CITATION.cff`](CITATION.cff) (GitHub's *Cite this repository*). The DOI [10.5281/zenodo.25675803](https://doi.org/10.5281/zenodo.25675803) always resolves to the latest release; its Zenodo page lists the DOI of each release from v1.8 on, which is the one to cite for the version you ran. Also cite the references for the model package you use in your research — each package's README lists them. For the default `sage16` package, that is:

- Croton et al. 2016, [Semi-Analytic Galaxy Evolution (SAGE): Model Calibration and Basic Results](http://arxiv.org/abs/1601.04709), ApJS, 222, 22

## Contributing

Contributions are welcome — new physics modules, new model packages, new simulation support, or framework improvements. Start with the [Developer Guide](docs/DEVELOPER-GUIDE.md) for development workflow, the [Style Guide](docs/STYLE-GUIDE.md) for coding and documentation conventions, and the [Vision](docs/VISION.md) document for the architectural principles new code should follow. All changes should come with tests — see [tests/README.md](tests/README.md).

## License and Contact

Mimic is open source; see [LICENSE.txt](LICENSE.txt) for details.

**Darren Croton** · <dcroton@swin.edu.au> · [darrencroton.github.io](https://darrencroton.github.io)
