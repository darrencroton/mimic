# mini-Uchuu Simulation Package — L-Halo Binary

This package runs Mimic against the mini-Uchuu merger trees in L-Halo binary format (`lhalo_binary` reader). mini-Uchuu is the intermediate-box tier of the Uchuu suite: 400 Mpc/h box, same particle mass and cosmology as micro-Uchuu, 25,843,142 forests.

- `simulation_info.yaml`: tree input paths, snapshot list path, cosmology, units, box size, and particle mass
- `halo_properties.yaml`: 104-byte L-Halo record, identical layout to `simulations/micro-uchuu/` and `simulations/mini-millennium/`
- `mini-uchuu.a_list`: 50 snapshot scale factors (a=0.066964 to a=0.999887)
- `snapshots/`: symlink to your local copy of the tree data directory
- `plot_profile.yaml`: simulation-specific plotting axis limits and defaults
- `_tests/`: integration test scaffolding, including a tiny synthetic L-Halo binary fixture for fast core and reader smoke tests

**Data files required in `snapshots/`:**

128 binary files (151.0 GB total), made from the public Uchuu Consistent-Trees catalogues by `convert/mimic-convert/ctrees_to_lhalo.py`, with `Len` derived using a particle mass of `0.0327 × 10^10 Msun/h`. Regenerate them with [the converter manual's mini-Uchuu command](../../convert/mimic-convert/CTREES-TO-LHALO.md#example-the-mini-uchuu-set):
```text
Uchuu400_Planck_lhalo_binary.0
Uchuu400_Planck_lhalo_binary.1
...
Uchuu400_Planck_lhalo_binary.127
```

Earlier copies carry the flyby-demotion signature and are superseded; `convert_trees.py ingest` refuses them.

**Mirror maintenance:** `halo_properties.yaml` follows the `simulations/micro-uchuu/` and `simulations/mini-millennium/` layout (same 104-byte L-Halo record). When changing the lhalo field schema, apply the same change to those packages. The `Pos` and `Spin` ranges differ between packages.

**Preferred format for this tier:** L-Halo binary is the preferred mini-Uchuu production format (151 GB, compact and validated format). No forests-HDF5 packaging exists for mini-Uchuu; if needed it must be generated from the Consistent-Trees ASCII trees.

**Production-scale smoke:** default integration tests use the tiny fixture and do not touch the 151 GB production catalog. To smoke-test the mounted production files explicitly, build for this package and run `./mimic models/halos-only/input/halos-only_mini-uchuu.yaml`.

**Horizontal conversion (format version 3).** `converter_columns.yaml` is this package's profile for `convert/mimic-convert/convert_trees.py --source-format lhalo_binary`. `simulation_info.yaml` declares files 0–127 and the whole simulation has been converted (1,451,359,554 halos), which is wider than the files 0–3 that `halos-only_mini-uchuu.yaml` pins so that it stays quick to run. Name the file range you hold: a requested file that is missing fails the conversion rather than narrowing it. The conversion runs as the version 3 package `simulations/mini-uchuu-horizontal/`, whose parity gate compares its horizontal output with this package's vertical output over all 128 files (see [`mini-uchuu-horizontal/README.md`](../mini-uchuu-horizontal/README.md#parity-gate)). Commands, flags and what the evidence covers: [`convert/mimic-convert/README.md`](../../convert/mimic-convert/README.md).

## Main branch, halo mass and `Len`

`convert/mimic-convert/ctrees_to_lhalo.py` chose the main branch when it made the files (`_assign_mergertree_indices()`), by sage-model's rule. A halo's `FirstProgenitor` is its progenitor with the largest `mvir`. Ties go to the progenitor of the later snapshot and, within a snapshot, to the first in ascending `upid`, `pid`, `id` order after host resolution. `upid` is the FoF central's ID, and `pid` is -1 for a central and the central's ID for a satellite. The other progenitors follow in `NextProgenitor`, not sorted by mass. The Consistent-Trees main-progenitor flag, `mmp?`, is not used.

The field named `M_Crit200` holds the Consistent-Trees `mvir`, the Rockstar virial mass, in 1e10 Msun/h (`_convert_conventions()` in the same file; the record calls the field `Mvir`). It is not M200c: the converter puts the catalogue's M200c in `M_TopHat`, which Mimic reads only to keep the record's layout, and its M200b in `M_Mean200`. The overdensity that defines `mvir` is not recorded in this repository.

`Len` is not a particle count from the halo finder. The converter derives it from the same mass, as `mvir` over the particle mass `0.0327 × 10^10 Msun/h` rounded to a whole number, so it adds nothing to the mass. Mimic uses `M_Crit200` for a FoF central when it is non-negative and `Len` times the particle mass for satellites and centrals with a negative catalogue mass, so a satellite's mass is its own `mvir` rounded to a whole number of particles.
