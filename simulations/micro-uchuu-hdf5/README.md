# micro-Uchuu Simulation Package — uchuutools forests-HDF5

This package runs Mimic against the micro-Uchuu merger trees in uchuutools forests-HDF5 format (`consistent_trees_hdf5` reader). It is the HDF5 cross-validation sibling of the L-Halo binary package (`simulations/micro-uchuu/`) — both cover the same halo catalog so the readers can be validated against each other.

- `simulation_info.yaml`: tree input paths, snapshot list path, cosmology, units, box size, and particle mass
- `halo_properties.yaml`: RawHalo field contract for the ctrees readers (see file header for the key unit difference from L-Halo binary: M_Crit200 in native Msun/h)
- `micro-uchuu.a_list`: 50 snapshot scale factors (a=0.06688 to a=0.99951)
- `snapshots/`: symlink to your local copy of the tree data directory
- `plot_profile.yaml`: simulation-specific plotting axis limits and defaults
- `_tests/`: integration test scaffolding, including a tiny synthetic forests-HDF5 fixture for fast core and reader smoke tests

**Data files required in `snapshots/`:**

Both `MicroUchuu_mergertree_info.h5` (1.2 KB index) and `MicroUchuu_mergertree.h5` (13 GB data) must be present. The package sets `tree_name: MicroUchuu_mergertree_info.h5`; HDF5 external links transparently resolve into the data file.

**Cross-validation sibling:**

- `simulations/micro-uchuu/` — same halos via L-Halo binary (`lhalo_binary`)

**Mirror maintenance:** `halo_properties.yaml` uses the same ctrees RawHalo contract as the `simulations/uchuu/` package. When changing the ctrees HDF5 field schema, apply the same change there. The L-Halo package (`simulations/micro-uchuu/`) uses a different field set (26-field L-Halo struct) and is not mirrored here.

**Historical z=0 behaviour difference from the ASCII format (removed):**

`fix_flybys()`, which demoted every FoF central except the most massive at each forest's final snapshot and so merged unrelated groups, has been removed from the Consistent-Trees ASCII reader and the converter. Until then, the ASCII reader collapsed multiple z=0 FoF groups within a ctrees forest into one, demoting the non-dominant ones from Type 0 (central) to Type 1 (satellite) and negating their `MostBoundID`. This reader reads `FirstHaloInFOFgroup` and `NextHaloInFOFgroup` directly from the pre-stored uchuutools columns and never applied that fix, so flyby FoF groups always appeared here as independent Type 0 centrals — consistent with the L-Halo format. That made this reader and the ASCII reader disagree at snap49 (z=0), by approximately 55,362 halos that were Type 1 in ASCII output but Type 0 here; with `fix_flybys` gone, the three micro-Uchuu readers agree on population, Types and `MostBoundID` sets (measured at snap49 when the fix landed; at earlier snapshots `fix_flybys` never acted). All snapshots before snap49 are byte-identical between L-Halo and HDF5 formats.

**Production-scale smoke:** default integration tests use the tiny fixture and do not touch the 13 GB production catalog. To smoke-test the mounted production files explicitly, build for this package and run `./mimic models/halos-only/input/halos-only_micro-uchuu-hdf5.yaml`.

## Main branch, halo mass and `Len`

The main branch is the one stored in the files. uchuutools wrote `FirstProgenitor` and `NextProgenitor` there, and the reader (`src/io/vertical/read_ctrees_hdf5.c`) takes them as they are. The rule uchuutools used to choose the first progenitor is not recorded in this repository.

The field named `M_Crit200` holds the files' `Mvir` dataset, the Consistent-Trees virial mass, in Msun/h. `halo_properties.yaml` describes the field as `Mvir (M200c)`; the `Mvir` is right and the `(M200c)` is wrong, because the Consistent-Trees catalogue gives M200c in a column of its own, `M200c`, beside `mvir` (see [`micro-uchuu-ascii`](../micro-uchuu-ascii/README.md#main-branch-halo-mass-and-len), the same catalogue).

`Len` is not a particle count from the halo finder. The reader derives it as `round(Mvir / particle mass)`, with the same function as the ASCII reader (`apply_ctrees_value_conventions()` in `src/io/vertical/read_ctrees_ascii.c`). Mimic uses `M_Crit200` for a FoF central when it is non-negative and `Len` times the particle mass for satellites and centrals with a negative catalogue mass, so a satellite's mass is its own `Mvir` rounded to a whole number of particles.
