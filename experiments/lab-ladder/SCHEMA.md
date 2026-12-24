# Tables of the pipeline ladder

This document describes every table that `experiments/lab-ladder/reduce.py` writes: what each column means, its unit and h scaling, and which galaxies it takes. The values are computed by `experiments/lab-ladder/ladder_tables.py`.

A ladder is a sequence of `sage16` and `sage26` pipelines, each a rung, run on the same three boxes: `mini-millennium`, `millennium` and `mini-uchuu`. There are 18 rungs, 11 of `sage16` and 7 of `sage26`: `sage16-00-empty`, `sage16-01-infall`, `sage16-02-cooling`, `sage16-03-star-formation`, `sage16-04-reionization`, `sage16-05-supernova`, `sage16-06-reincorporation`, `sage16-07-mergers`, `sage16-08-black-holes`, `sage16-09-disk-instability`, `sage16-10-radio-mode`, `sage26-00-join`, `sage26-01-classic`, `sage26-02-cgm`, `sage26-03-molecular`, `sage26-04-fire`, `sage26-05-bursts` and `sage26-06-ram-pressure`. The part of a name before its first hyphen is the rung's model package.

Each box also has the join control, `sage26-00-join-control`, a run that is not a rung: the join rung, `sage26-00-join`, with `FeedbackReheatingEpsilon` and `ReIncorporationFactor` at `sage16`'s shipped values for the box and `RadioModeEfficiency` at `sage16`'s shipped value times the box's `hubble_h`. Its package is `sage26`, the part of its name before the first hyphen, as for a rung. It is reduced to the tables of a rung and compared with the two rungs of the join, in four tables of its own. `README.md` says how its values are derived and checked.

## Layout

```text
tables/
├── run_costs.csv                 what each run took
├── gaps.csv                      what is missing from the full grid
└── <box>/
    ├── observed_smf.csv          the observed stellar mass function in the box's units
    ├── join_match.csv            sage26-00-join against sage16-10-radio-mode
    ├── join_match_bins.csv
    ├── join_control_match.csv    sage26-00-join-control against sage16-10-radio-mode
    ├── join_control_match_bins.csv
    ├── join_vs_control_match.csv sage26-00-join-control against sage26-00-join
    ├── join_vs_control_match_bins.csv
    └── <run name>/               a rung, or the join control
        ├── smf.csv
        ├── baryon_hmf.csv        sage16-00-empty only
        ├── shmr.csv
        ├── reservoirs.csv
        ├── density.csv
        └── counts.csv
```

`reduce.py all` writes all of them. `reduce.py run` writes one run's directory only, and changes neither `run_costs.csv` nor `gaps.csv`. No table says when, where or from which build it was made.

## Conventions

**Files.** Each table is a CSV file with one header line. Values and counts are linear, never logarithms. A float is written so that it reads back exactly, and an undefined value is written `nan`. Rows are in a fixed order: by increasing snapshot, then by increasing mass or, where a row is a quantity, in the order listed under its table.

**Masses** are in the output's own unit, `1e10 Msun/h`: multiply by 1e10 / h for `Msun`. **Number densities** are per `(Mpc/h)^3` per dex: multiply by h^3 for per `Mpc^3` per dex. h is the box's `hubble_h`: 0.73 for `mini-millennium` and `millennium`, 0.6774 for `mini-uchuu`. The unit of every field read is checked against `RunProperties/FieldMetadata` in every file, and a run whose unit differs is not reduced.

**Volume.** The box's volume is the cube of the `BoxSize` attribute of `RunProperties` in the run's `model.hdf5`, in `(Mpc/h)^3`. Only whole boxes are reduced: the run's file range, `BoxSize` and `Hubble_h` must equal those of `simulations/<box>/simulation_info.yaml`, and every file of the range must be there.

**Mass bins.** The edges are 10^(k w) `Msun/h` for integer k. Galaxy and baryon mass have w = 0.1 dex from 10^7 to 10^15 `Msun/h` (80 bins); halo mass has w = 0.2 dex from 10^9 to 10^16 `Msun/h` (35 bins). The edges in the tables are in `1e10 Msun/h`, so 10^10 `Msun/h` is written `1.0`. A bin holds its lower edge and not its upper edge. Every bin is written, also when it is empty. What falls outside the bins is counted in `counts.csv`.

**Galaxy types.** `Type` 0 is a central; 1 and 2 are satellites. A group is counted by its `Type` 0 galaxy, and `CentralMvir` is the `Mvir` of the group's central.

**Zero counts and undefined values.** A count or a sum of nothing is `0` (or `0.0`), and a density from a zero count is `0.0`. A quantile of no objects, or a fraction of none, is `nan`.

**Quantiles** are the median and the 16th and 84th percentiles, interpolated linearly between order statistics (the `linear` method of `numpy.quantile`).

**Reservoirs.** The baryon reservoirs of `sage16` are `HotGas`, `ColdGas`, `EjectedGas`, `StellarMass`, `ICS` and `BlackHoleMass`. Those of `sage26` are the same six and `CGMgas`. `BulgeMass`, `H2gas` and `H1gas` are parts of these and are not tabled, so the rows of one package sum to its baryons without counting any twice. Every rung, and the join control, writes every field of its package, at zero when none of its modules sets it, so the empty rung has the same rows as the others with zero mass in each reservoir.

## `smf.csv`

The stellar mass function: every galaxy of any `Type` with `StellarMass` above zero, per 0.1 dex of `StellarMass`. One row per snapshot and mass bin.

| Column | Unit | Meaning |
|---|---|---|
| `snapshot` | none | output snapshot number |
| `redshift` | none | redshift of the snapshot, from `RunProperties/Redshifts` |
| `mass_lo` | `1e10 Msun/h` | lower edge of the stellar mass bin, inclusive |
| `mass_hi` | `1e10 Msun/h` | upper edge of the bin, exclusive |
| `count` | none | galaxies in the bin |
| `count_type_0` | none | those of `Type` 0 |
| `count_type_1` | none | those of `Type` 1 |
| `count_type_2` | none | those of `Type` 2 |
| `number_density` | `(Mpc/h)^-3 dex^-1` | `count` / (volume x 0.1 dex); `0.0` in an empty bin |

## `baryon_hmf.csv`

The mass function of the baryons that halos would hold at the cosmic share, for `sage16-00-empty` only: every `Type` 0 halo, per 0.1 dex of the baryon fraction times its `Mvir`. One row per snapshot and mass bin.

The baryon fraction is `modules.parameters.GlobalBaryonFraction` of the run file shipped for the box, `models/sage16/input/sage16_<box>.yaml`, read when the table is made. It is not read from the run, whose pipeline has no parameter.

| Column | Unit | Meaning |
|---|---|---|
| `snapshot` | none | output snapshot number |
| `redshift` | none | redshift of the snapshot |
| `mass_lo` | `1e10 Msun/h` | lower edge of the baryon mass bin, inclusive |
| `mass_hi` | `1e10 Msun/h` | upper edge of the bin, exclusive |
| `count` | none | halos in the bin |
| `number_density` | `(Mpc/h)^-3 dex^-1` | `count` / (volume x 0.1 dex); `0.0` in an empty bin |
| `baryon_fraction` | none | the baryon fraction used, the same in every row |

## `shmr.csv`

The stellar-to-halo mass relation: every `Type` 0 galaxy, with or without stars, per 0.2 dex of its own `Mvir`. One row per snapshot and halo mass bin.

Centrals without stars enter the quantiles as zeros, so a quantile can be `0.0`. The three quantiles are `nan` only where the bin holds no central.

| Column | Unit | Meaning |
|---|---|---|
| `snapshot` | none | output snapshot number |
| `redshift` | none | redshift of the snapshot |
| `mvir_lo` | `1e10 Msun/h` | lower edge of the `Mvir` bin, inclusive |
| `mvir_hi` | `1e10 Msun/h` | upper edge of the bin, exclusive |
| `centrals` | none | `Type` 0 galaxies in the bin |
| `centrals_zero_stellar_mass` | none | those with `StellarMass` zero |
| `stellar_mass_median` | `1e10 Msun/h` | median `StellarMass` of the centrals in the bin |
| `stellar_mass_p16` | `1e10 Msun/h` | 16th percentile of the same |
| `stellar_mass_p84` | `1e10 Msun/h` | 84th percentile of the same |

## `reservoirs.csv`

The mass in each baryon reservoir: every galaxy, per 0.2 dex of its group's `CentralMvir`, centrals and satellites apart. One row per snapshot, halo mass bin and reservoir, the reservoirs of a bin being in the order listed under *Reservoirs* above.

After the last bin, each snapshot has one more row per reservoir with both edges `nan`. It holds the groups that no bin holds: those with `CentralMvir` zero, below 10^9 or at or above 10^16 `Msun/h`. With it, a reservoir's rows sum to the whole box's mass, which `density.csv` gives divided by the volume.

`groups` and `central_mvir_sum` describe the bin, not the reservoir, and repeat for each reservoir of it: do not sum them over reservoirs.

| Column | Unit | Meaning |
|---|---|---|
| `snapshot` | none | output snapshot number |
| `redshift` | none | redshift of the snapshot |
| `mvir_lo` | `1e10 Msun/h` | lower edge of the `CentralMvir` bin, inclusive; `nan` for the groups outside every bin |
| `mvir_hi` | `1e10 Msun/h` | upper edge of the bin, exclusive; `nan` for the groups outside every bin |
| `reservoir` | none | name of the reservoir, which is the name of the output field |
| `groups` | none | groups in the bin, counted by their `Type` 0 galaxies |
| `central_mvir_sum` | `1e10 Msun/h` | summed `Mvir` of those `Type` 0 galaxies |
| `mass_centrals` | `1e10 Msun/h` | summed reservoir mass of the bin's `Type` 0 galaxies |
| `mass_satellites` | `1e10 Msun/h` | summed reservoir mass of the bin's `Type` 1 and 2 galaxies |

## `density.csv`

Cosmic densities: the sum of one field over every galaxy in the box, over the volume. One row per snapshot and quantity.

| Column | Unit | Meaning |
|---|---|---|
| `snapshot` | none | output snapshot number |
| `redshift` | none | redshift of the snapshot |
| `quantity` | none | the output field summed; see below |
| `unit` | none | the unit of `density` in this row |
| `density` | given by `unit` | sum over every galaxy / volume; `0.0` when the sum is zero |

| Quantity | Unit | Meaning |
|---|---|---|
| `StarFormationRate` | `Msun/yr per (Mpc/h)^3` | cosmic star formation rate density; multiply by h^3 for per `Mpc^3` |
| `HotGas` | `1e10 Msun/h per (Mpc/h)^3` | cosmic density of the reservoir; multiply by 1e10 h^2 for `Msun` per `Mpc^3`, here and below |
| `ColdGas` | `1e10 Msun/h per (Mpc/h)^3` | as above |
| `EjectedGas` | `1e10 Msun/h per (Mpc/h)^3` | as above |
| `StellarMass` | `1e10 Msun/h per (Mpc/h)^3` | as above |
| `ICS` | `1e10 Msun/h per (Mpc/h)^3` | as above |
| `BlackHoleMass` | `1e10 Msun/h per (Mpc/h)^3` | as above |
| `CGMgas` | `1e10 Msun/h per (Mpc/h)^3` | as above; `sage26` runs only |

`StarFormationRate` has no h in its unit. In both packages it is the mass of stars formed over the snapshot interval divided by the interval's length, disk and burst together, so it is an average over the interval before the snapshot and not an instantaneous rate.

## `counts.csv`

How many galaxies there are, and where each binned table placed the objects it considers. One row per snapshot and quantity.

| Column | Unit | Meaning |
|---|---|---|
| `snapshot` | none | output snapshot number |
| `redshift` | none | redshift of the snapshot |
| `quantity` | none | what is counted; see below |
| `count` | none | the count |

A binned table has five quantities. `considered` is the number of objects its selection names, and the other four sum to it: `binned`, `below_range` (above zero and below the lowest edge), `above_range` (at or above the highest edge) and `zero_mass`, each judged by the mass that the table bins.

| Quantity | Meaning |
|---|---|
| `galaxies` | every galaxy in the box |
| `galaxies_type_0` | those of `Type` 0 |
| `galaxies_type_1` | those of `Type` 1 |
| `galaxies_type_2` | those of `Type` 2 |
| `galaxies_with_stellar_mass` | those with `StellarMass` above zero |
| `smf_considered` | every galaxy, placed by `StellarMass` |
| `smf_binned` | of those, in a bin of `smf.csv` |
| `smf_below_range` | of those, below 10^7 `Msun/h` |
| `smf_above_range` | of those, at or above 10^15 `Msun/h` |
| `smf_zero_mass` | of those, without stars |
| `baryon_hmf_considered` | `sage16-00-empty` only, as are the next four: every `Type` 0 halo, placed by the baryon fraction times `Mvir` |
| `baryon_hmf_binned` | of those, in a bin of `baryon_hmf.csv` |
| `baryon_hmf_below_range` | of those, below 10^7 `Msun/h` |
| `baryon_hmf_above_range` | of those, at or above 10^15 `Msun/h` |
| `baryon_hmf_zero_mass` | of those, with `Mvir` zero |
| `shmr_considered` | every `Type` 0 galaxy, placed by `Mvir` |
| `shmr_binned` | of those, in a bin of `shmr.csv` |
| `shmr_below_range` | of those, below 10^9 `Msun/h` |
| `shmr_above_range` | of those, at or above 10^16 `Msun/h` |
| `shmr_zero_mass` | of those, with `Mvir` zero |
| `reservoirs_galaxies_considered` | every galaxy, not every group, placed by `CentralMvir` |
| `reservoirs_galaxies_binned` | of those, in a bin of `reservoirs.csv` |
| `reservoirs_galaxies_below_range` | of those, in a group below 10^9 `Msun/h` |
| `reservoirs_galaxies_above_range` | of those, in a group at or above 10^16 `Msun/h` |
| `reservoirs_galaxies_zero_mass` | of those, with `CentralMvir` zero |

The `reservoirs_galaxies_*` rows count galaxies, while `groups` in `reservoirs.csv` counts groups, so the two need not be equal.

## `join_match.csv`

The same galaxies in two packages: `sage26-00-join` against `sage16-10-radio-mode` on the same box. The two runs read the same trees, so a galaxy has the same `UniqueGalaxyID` in both and is matched by it. One row per snapshot.

Two matched stellar masses agree when |log10(ratio)| is at most 0.1, the ratio being `sage26` over `sage16`. Agreement is tested on the denominator: the matched galaxies with a `sage16` `StellarMass` of at least 10^8 `Msun/h`, those above 10^15 included. A galaxy of the denominator without stars in the `sage26` run counts as disagreeing.

| Column | Unit | Meaning |
|---|---|---|
| `snapshot` | none | output snapshot number |
| `redshift` | none | redshift of the snapshot |
| `galaxies_sage16` | none | galaxies in the `sage16` run |
| `galaxies_sage26` | none | galaxies in the `sage26` run |
| `matched` | none | galaxies in both |
| `unmatched_sage16` | none | galaxies in the `sage16` run only |
| `unmatched_sage26` | none | galaxies in the `sage26` run only |
| `matched_binned` | none | matched galaxies in a bin of `join_match_bins.csv`; with the next three columns it sums to `matched` |
| `matched_below_range` | none | matched galaxies with a `sage16` `StellarMass` above zero and below 10^7 `Msun/h` |
| `matched_above_range` | none | matched galaxies with a `sage16` `StellarMass` at or above 10^15 `Msun/h` |
| `matched_zero_sage16` | none | matched galaxies without stars in the `sage16` run |
| `denominator` | none | matched galaxies with a `sage16` `StellarMass` of at least 10^8 `Msun/h` |
| `denominator_zero_sage26` | none | galaxies of the denominator without stars in the `sage26` run |
| `agree` | none | galaxies of the denominator whose two stellar masses agree |
| `agree_fraction` | none | `agree` / `denominator`; `nan` when the denominator is zero |

## `join_match_bins.csv`

The ratio of the two stellar masses of the galaxies matched in `join_match.csv`, per 0.1 dex of the `sage16` `StellarMass`. One row per snapshot and mass bin.

A galaxy without stars in the `sage26` run has ratio 0, which enters the quantiles. The quantiles are `nan` only where the bin holds no matched galaxy.

| Column | Unit | Meaning |
|---|---|---|
| `snapshot` | none | output snapshot number |
| `redshift` | none | redshift of the snapshot |
| `mass_lo` | `1e10 Msun/h` | lower edge of the `sage16` `StellarMass` bin, inclusive |
| `mass_hi` | `1e10 Msun/h` | upper edge of the bin, exclusive |
| `count` | none | matched galaxies in the bin |
| `count_zero_sage26` | none | those without stars in the `sage26` run |
| `ratio_median` | none | median of `sage26` over `sage16` `StellarMass` |
| `ratio_p16` | none | 16th percentile of the same |
| `ratio_p84` | none | 84th percentile of the same |

## `join_control_match.csv`

The same galaxies in `sage16-10-radio-mode` and in the join control, `sage26-00-join-control`, on the same box: the comparison of `join_match.csv` with the join control in the place of `sage26-00-join`. It is made as `join_match.csv` is, and its columns are the same, the `sage26` run being the join control. One row per snapshot.

Two matched stellar masses agree when |log10(ratio)| is at most 0.1, the ratio being the join control's over `sage16-10-radio-mode`'s. Agreement is tested on the denominator: the matched galaxies with a `sage16` `StellarMass` of at least 10^8 `Msun/h`, those above 10^15 included. A galaxy of the denominator without stars in the join control counts as disagreeing.

| Column | Unit | Meaning |
|---|---|---|
| `snapshot` | none | output snapshot number |
| `redshift` | none | redshift of the snapshot |
| `galaxies_sage16` | none | galaxies in the `sage16` run |
| `galaxies_sage26` | none | galaxies in the join control |
| `matched` | none | galaxies in both |
| `unmatched_sage16` | none | galaxies in the `sage16` run only |
| `unmatched_sage26` | none | galaxies in the join control only |
| `matched_binned` | none | matched galaxies in a bin of `join_control_match_bins.csv`; with the next three columns it sums to `matched` |
| `matched_below_range` | none | matched galaxies with a `sage16` `StellarMass` above zero and below 10^7 `Msun/h` |
| `matched_above_range` | none | matched galaxies with a `sage16` `StellarMass` at or above 10^15 `Msun/h` |
| `matched_zero_sage16` | none | matched galaxies without stars in the `sage16` run |
| `denominator` | none | matched galaxies with a `sage16` `StellarMass` of at least 10^8 `Msun/h` |
| `denominator_zero_sage26` | none | galaxies of the denominator without stars in the join control |
| `agree` | none | galaxies of the denominator whose two stellar masses agree |
| `agree_fraction` | none | `agree` / `denominator`; `nan` when the denominator is zero |

## `join_control_match_bins.csv`

The ratio of the two stellar masses of the galaxies matched in `join_control_match.csv`, per 0.1 dex of the `sage16` `StellarMass`. One row per snapshot and mass bin.

A galaxy without stars in the join control has ratio 0, which enters the quantiles. The quantiles are `nan` only where the bin holds no matched galaxy.

| Column | Unit | Meaning |
|---|---|---|
| `snapshot` | none | output snapshot number |
| `redshift` | none | redshift of the snapshot |
| `mass_lo` | `1e10 Msun/h` | lower edge of the `sage16` `StellarMass` bin, inclusive |
| `mass_hi` | `1e10 Msun/h` | upper edge of the bin, exclusive |
| `count` | none | matched galaxies in the bin |
| `count_zero_sage26` | none | those without stars in the join control |
| `ratio_median` | none | median of the join control's over the `sage16` `StellarMass` |
| `ratio_p16` | none | 16th percentile of the same |
| `ratio_p84` | none | 84th percentile of the same |

## `join_vs_control_match.csv`

The same galaxies in the join rung, `sage26-00-join`, and in the join control, `sage26-00-join-control`, on the same box. It is made as `join_match.csv` is, with the join rung in the place of `sage16-10-radio-mode` and the join control in the place of `sage26-00-join`, and its columns name the two runs, `join` and `join_control`, where those of `join_match.csv` name the two packages. One row per snapshot.

Two matched stellar masses agree when |log10(ratio)| is at most 0.1, the ratio being the join control's over the join rung's. Agreement is tested on the denominator: the matched galaxies with a join-rung `StellarMass` of at least 10^8 `Msun/h`, those above 10^15 included. A galaxy of the denominator without stars in the join control counts as disagreeing.

| Column | Unit | Meaning |
|---|---|---|
| `snapshot` | none | output snapshot number |
| `redshift` | none | redshift of the snapshot |
| `galaxies_join` | none | galaxies in the join rung |
| `galaxies_join_control` | none | galaxies in the join control |
| `matched` | none | galaxies in both |
| `unmatched_join` | none | galaxies in the join rung only |
| `unmatched_join_control` | none | galaxies in the join control only |
| `matched_binned` | none | matched galaxies in a bin of `join_vs_control_match_bins.csv`; with the next three columns it sums to `matched` |
| `matched_below_range` | none | matched galaxies with a join-rung `StellarMass` above zero and below 10^7 `Msun/h` |
| `matched_above_range` | none | matched galaxies with a join-rung `StellarMass` at or above 10^15 `Msun/h` |
| `matched_zero_join` | none | matched galaxies without stars in the join rung |
| `denominator` | none | matched galaxies with a join-rung `StellarMass` of at least 10^8 `Msun/h` |
| `denominator_zero_join_control` | none | galaxies of the denominator without stars in the join control |
| `agree` | none | galaxies of the denominator whose two stellar masses agree |
| `agree_fraction` | none | `agree` / `denominator`; `nan` when the denominator is zero |

## `join_vs_control_match_bins.csv`

The ratio of the two stellar masses of the galaxies matched in `join_vs_control_match.csv`, per 0.1 dex of the join rung's `StellarMass`. One row per snapshot and mass bin.

A galaxy without stars in the join control has ratio 0, which enters the quantiles. The quantiles are `nan` only where the bin holds no matched galaxy.

| Column | Unit | Meaning |
|---|---|---|
| `snapshot` | none | output snapshot number |
| `redshift` | none | redshift of the snapshot |
| `mass_lo` | `1e10 Msun/h` | lower edge of the join rung's `StellarMass` bin, inclusive |
| `mass_hi` | `1e10 Msun/h` | upper edge of the bin, exclusive |
| `count` | none | matched galaxies in the bin |
| `count_zero_join_control` | none | those without stars in the join control |
| `ratio_median` | none | median of the join control's over the join rung's `StellarMass` |
| `ratio_p16` | none | 16th percentile of the same |
| `ratio_p84` | none | 84th percentile of the same |

## `observed_smf.csv`

The observed field stellar mass function of Baldry, Glazebrook & Driver (2008), MNRAS 388, 945, in the units of `smf.csv`. One row per published row, in the published order of increasing mass. It has no snapshot: the sample covers 0.0033 < z < 0.05.

**Source.** `observations/baldry2008_smf.csv`, the authors' data file for the paper's Figure 6 with its values unchanged, and its sidecar `observations/baldry2008_smf.yaml`.

**h convention.** The published values assume H0 = 70 km/s/Mpc (h = 0.7). Stellar masses scale as h^-2 and number densities as h^3.

**Conversion.** It is the one of the shipped stellar mass function figure, the block of the `plot` function of `models/sage16/plots/figures/stellar_mass_function.py` that reads `baldry2008_smf` and sets `baldry_xval`, `baldry_yvalU` and `baldry_yvalL`, by `convert_log_mass` and `convert_density` of `observations/mimic_observations.py`, in float64, followed by one step to the units of these tables:

```text
mass    = 10^log10_mass x (h / 0.7)^-2 Msun,           then x h / 1e10   for 1e10 Msun/h
density = published     x (h / 0.7)^3  Mpc^-3 dex^-1,  then / h^3        for (Mpc/h)^-3 dex^-1
```

The box's h cancels in the density, which is the published value / 0.343 in every box, to rounding in the last digit. In the mass it does not: `mass` is 10^log10_mass x 0.49 / h / 1e10.

**IMF.** No shift is applied. Each galaxy's published log M is the mean of its estimates with a Kroupa and with a Chabrier IMF. The ladder's run files set no `WhichIMF`, and the shipped figure then takes the model as Chabrier and shifts nothing (in the `plot` function of `models/sage16/plots/figures/stellar_mass_function.py`, `whichimf` defaults to 1, Chabrier, and `imf_shift_dex` is `BALDRY_SALPETER_SHIFT_DEX` only when it is 0, Salpeter).

**Limits.** The first 15 rows, published at log10 mass below 8.5, are lower limits because the sample misses galaxies of low surface brightness. The two rows published at 11.75 and 11.85, the 48th and 49th, hold no galaxy: `n_gal` is `0` and `phi` is `0.0`. No error for cosmic variance is given.

| Column | Unit | Meaning |
|---|---|---|
| `mass` | `1e10 Msun/h` | centre of the published 0.1 dex bin of stellar mass, converted |
| `phi` | `(Mpc/h)^-3 dex^-1` | number density, from the average of each galaxy's stellar mass estimates |
| `sigma_phi` | `(Mpc/h)^-3 dex^-1` | Poisson error of `phi` |
| `phi_min` | `(Mpc/h)^-3 dex^-1` | lowest number density over the stellar mass estimates |
| `phi_max` | `(Mpc/h)^-3 dex^-1` | highest number density over the estimates, which the authors multiplied by 1.13 to renormalise to z < 0.1 |
| `n_gal` | none | observed galaxies in the bin |

## `run_costs.csv`

What each run took, copied from its `run.json`. One row per ladder run found, a rung or the join control, whether or not its reduction succeeded, ordered by box (`mini-millennium`, `millennium`, `mini-uchuu`) and then along the ladder, the join control after the last rung.

| Column | Unit | Meaning |
|---|---|---|
| `box` | none | the box |
| `run` | none | the run's name |
| `wall_seconds` | s | elapsed time of the run |
| `peak_memory_gb` | GB | peak memory of the run; `nan` when the run's log did not give it |
| `concurrent_at_start` | none | concurrency of the runs when this one started, as the run's driver recorded it |
| `concurrent_max` | none | highest concurrency while this run was under way, as the run's driver recorded it |

Runs made side by side share the machine, so compare elapsed times only between runs with the same concurrency.

## `gaps.csv`

What is missing. One row per table of the full grid that was not written; the header stands alone when nothing is missing. The full grid is, on each of the three boxes, the tables of the 18 rungs and of the join control, the two tables of each of the box's three comparisons (`join`, `join-control` and `join-vs-control`) and its observed table.

The order is by box as in `run_costs.csv`, then by group: the rungs along the ladder, the join control, then the box's `join`, `join-control`, `join-vs-control` and `observed` groups. Within a run's group the order is `smf.csv`, `baryon_hmf.csv`, `shmr.csv`, `reservoirs.csv`, `density.csv`, `counts.csv`; within a comparison's, its match table, then its bins table.

| Column | Unit | Meaning |
|---|---|---|
| `box` | none | the box |
| `run` | none | the run's name, a rung's or the join control's (`sage26-00-join-control`); `join` for `join_match*.csv`, `join-control` for `join_control_match*.csv`, `join-vs-control` for `join_vs_control_match*.csv`, and `observed` for the observed table |
| `table` | none | file name of the missing table |
| `reason` | none | why it is missing; see below |

| Reason | Meaning |
|---|---|
| `no run` | there is no directory for this run |
| `partner missing` | one or both of the two runs that the comparison compares are absent: `sage16-10-radio-mode` and `sage26-00-join` for `join`, `sage16-10-radio-mode` and the join control for `join-control`, `sage26-00-join` and the join control for `join-vs-control` |
| `reduction failed` | the runs are there and the reduction stopped; the command's standard error says why |
