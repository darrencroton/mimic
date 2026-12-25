# mini-Millennium Simulation Package

This package contains mini-Millennium-specific catalog metadata used by Mimic:

- `simulation_info.yaml`: tree input paths, snapshot list path, cosmology, units, box size, and particle mass
- `halo_properties.yaml`: mini-Millennium/LHaloTree catalog fields included in the generated output schema (auto-discovered by `make generate`)
- `mini-millennium.a_list`: 64 snapshot scale factors used for redshift and timestep calculations
- `snapshots/`: tree data directory — mini-Millennium files land here on `first_run.sh`, or replace with a symlink to your local data
- `plot_profile.yaml`: simulation-specific plotting axis limits and defaults, referenced from run files that use `mimic-plot.py`
- Integration tests use the cross-package `tests/data/test_simulation.yaml` as the shared fast fixture; unlike the `simulations/millennium/` package, mini-Millennium has no simulation-local `_tests/input/` override

This is the simulation package used by the shipped quick-start configuration — see the [User Guide](../../docs/USER-GUIDE.md) for running it. To create a package like this for your own simulation, see [Adding a New Simulation](../../docs/DEVELOPER-GUIDE.md#adding-a-new-simulation) in the Developer Guide.

**Mirror maintenance:** `halo_properties.yaml`, the `.a_list` file, and the `_tests/` suites are intentional near-mirrors of the `simulations/millennium/` package (simulation packages are self-contained by design). When changing any of them, apply the same change to the other package. Exception: the `Vel` range in `simulations/millennium/` and `simulations/millennium-horizontal/` is ±6000 km/s, widened to cover the whole catalogue's measured extreme of ±5243 km/s; the other L-Halo packages keep ±5000.

**Horizontal conversion (format version 3).** `converter_columns.yaml` is this package's profile for `convert/mimic-convert/convert_trees.py --source-format lhalo_binary` over files 0–7. The whole local dataset has been converted and checked halo by halo against this package's own vertical reader: 1,533,122 halos, including 29,291 descendant links that skip a snapshot, every one preserved as a gap. Mass stays float32 in `1e10 Msun/h`, as the source stores it. The converted dataset runs as the version 3 package `simulations/mini-millennium-horizontal/`, and it is Mimic's reference gapped route: on the complete real data, horizontal output is bitwise identical per `UniqueGalaxyID` to this package's vertical output under `halos-only` and `sage16`, with fixed and dynamic timesteps, as gated by that package against this package's reader (see [`mini-millennium-horizontal/README.md`](../mini-millennium-horizontal/README.md)). Commands, flags and what the evidence covers: [`convert/mimic-convert/README.md`](../../convert/mimic-convert/README.md).

## Main branch, halo mass and `Len`

Mimic did not make these files, and it takes their `FirstProgenitor`, mass and `Len` as stored. `scripts/first_run.sh` downloads them ready made. They are the merger trees of the mini-Millennium simulation ([Springel et al. 2005](http://arxiv.org/abs/astro-ph/0504097)), in the same authors' LHaloTree binary format. Which version of their tree code built these copies is not recorded in this repository.

- **Main branch.** `FirstProgenitor` is the choice of the code that built the trees. The rule it used is not recorded here either, so do not assume that it is the most massive progenitor.
- **Halo mass.** `halo_properties.yaml` declares the field `M_Crit200` (named `Mvir` in the record) as M200c in 1e10 Msun/h. Nothing in this repository contradicts that, and nothing here derives it independently.
- **`Len`** is the particle count stored in the files. Mimic does not derive it from the mass.

Mimic uses `M_Crit200` for a FoF central when it is non-negative and `Len` times the particle mass for satellites and centrals with a negative catalogue mass, so the two are different measures of mass here.
