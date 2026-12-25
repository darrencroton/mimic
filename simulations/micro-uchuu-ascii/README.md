# micro-Uchuu Simulation Package — Consistent-Trees ASCII

This package runs Mimic against the micro-Uchuu merger trees in Consistent-Trees ASCII format (`consistent_trees_ascii` reader). It is one of three micro-Uchuu packages that cover all three supported formats so the readers can be cross-validated against the same underlying halo catalog.

- `simulation_info.yaml`: tree input paths, snapshot list path, cosmology, units, box size, and particle mass
- `halo_properties.yaml`: RawHalo field contract for the ctrees readers (see file header for the key unit difference from L-Halo binary: M_Crit200 in native Msun/h)
- `micro-uchuu.a_list`: 50 snapshot scale factors (a=0.06688 to a=0.99951)
- `snapshots/`: symlink to the tree data directory
- `plot_profile.yaml`: simulation-specific plotting axis limits and defaults
- `_tests/`: integration test scaffolding (runs once the symlink and data are in place)

**Data files required in `snapshots/`:**

- `forests.list` — 561,266 forest/tree ids
- `locations.dat` — symlink to `MicroUchuu.locations.dat`
- `tree_0_0_0.dat` — symlink to `MicroUchuu.trees` (~11 GB monolithic ASCII tree)

**Setting up the snapshots symlink:**

```bash
ln -s /path/to/micro-uchuu-ascii simulations/micro-uchuu-ascii/snapshots
```

**Cross-validation siblings:**

- `simulations/micro-uchuu-hdf5/` — same halos via uchuutools forests-HDF5 (`consistent_trees_hdf5`)
- `simulations/micro-uchuu/` — same halos via L-Halo binary (`lhalo_binary`)

**Mirror maintenance:** `halo_properties.yaml` and `micro-uchuu.a_list` are intentional mirrors of the `micro-uchuu-hdf5` package (both use the ctrees RawHalo contract). Keep them in sync. The lhalo package uses a different field set (26-field L-Halo struct) and is not mirrored.

**Historical z=0 behaviour difference from lhalo and hdf5 formats (removed):**

Until it was removed from this reader and the converter, the Consistent-Trees ASCII reader called `fix_flybys()` (`src/io/vertical/ctrees/ctrees_utils.c`) during forest topology reconstruction. At the final snapshot (snap49, z=0), a ctrees forest can contain multiple FoF groups — halos that share a forest because they had a close flyby interaction at some earlier time but never merged. `fix_flybys` picked the most massive z=0 FoF group as the sole central and demoted all others to satellites by modifying their host-pointer before `FirstHaloInFOFgroup` was computed, negating their `MostBoundID` as a flyby marker that propagated into the output HDF5.

This was found to be scientifically wrong, not a tolerable approximation, when the same mechanism collapsed 33% of the Shin-Uchuu z=0 population into one bogus FoF group and truncated the z=0 halo mass function by ~2 dex. `fix_flybys` was therefore deleted from the reader and the converter, `MostBoundID` is always positive, and the three micro-Uchuu readers now agree on population, Types and `MostBoundID` sets, measured at snap49 when the fix landed (at earlier snapshots `fix_flybys` never acted).

In the micro-Uchuu dataset the demotion used to affect approximately 55,362 halos at snap49 (around 12.5% of forests contained at least one flyby FoF group), producing ~10–25% fewer Type 0 halos per mass bin there relative to lhalo/hdf5, a negated `MostBoundID` on the demoted halos (which fed the random seed of the legacy local-proxy SHAM module, since removed from the repository, so its stellar masses for those halos used to differ from the lhalo/hdf5 outputs), and one timestep of satellite rather than central sage16 physics for the demoted halos at z=0. None of that occurs any longer.

**Galaxy outputs are not byte-identical across the ASCII and HDF5 readers.** A pre-existing float32-ULP reader precision difference remains between them: about 2 × 10⁻⁸ relative in `Mvir`, with `Len` bit-identical. It is unrelated to `fix_flybys`, is present at every snapshot including well before snap49, and `sage16` amplifies it, so `sage16` galaxy output differs between the two readers. Halo-level agreement is what is validated across the three formats; do not read it as galaxy-level identity.

## Main branch, halo mass and `Len`

Consistent-Trees ASCII stores each halo's descendant but no progenitor links, so this reader sets the main branch itself, in `assign_mergertree_indices()` (`src/io/vertical/ctrees/ctrees_utils.c`). A halo's `FirstProgenitor` is its progenitor with the largest `mvir`. Ties go to the progenitor of the later snapshot and, within a snapshot, to the first in ascending `upid`, `pid`, `id` order after host resolution. `upid` is the FoF central's ID, and `pid` is -1 for a central and the central's ID for a satellite. The other progenitors follow in `NextProgenitor`, not sorted by mass. The catalogue's own main-progenitor flag, `mmp?`, is not used.

The field named `M_Crit200` holds the Consistent-Trees `mvir`, the Rockstar virial mass, in Msun/h (`bridge_halo_data_to_rawhalo()` in `src/io/vertical/read_ctrees_ascii.c`). `halo_properties.yaml` describes the field as `Mvir (M200c)`; the `Mvir` is right and the `(M200c)` is wrong, because the Consistent-Trees catalogue gives M200c in a column of its own, `M200c`, beside `mvir`. The overdensity that defines `mvir` is not recorded in this repository.

`Len` is not a particle count from the halo finder. The reader derives it as `round(mvir / particle mass)` (`apply_ctrees_value_conventions()` in the same file), so it adds nothing to the mass. Mimic uses `M_Crit200` for a FoF central when it is non-negative and `Len` times the particle mass for satellites and centrals with a negative catalogue mass, so a satellite's mass is its own `mvir` rounded to a whole number of particles.
