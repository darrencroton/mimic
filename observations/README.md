# Observations

This directory is the repository's one source of observational tables. Each table is a CSV with a YAML sidecar of the same stem (`<stem>.csv`, `<stem>.yaml`), and `mimic_observations.py` is the small reader that loads them and holds the conversion functions. The tests are in `bench/mimic-bench/tests/test_observations.py`.

A table is loaded with `read_table(stem, directory=None)`, which returns `(columns, meta)`: a dict from column name to array (float64 for a `number` column, text for a `label` column) and the sidecar as a dict. `directory` defaults to this directory. The reader applies no conversion. It refuses, with a `ValueError` naming the file, a sidecar that breaks the schema below, a CSV whose header differs from the sidecar's columns, a row of the wrong length, and a cell that is not valid for its column's kind (an empty `number` cell is allowed and becomes NaN).

## The CSV

`#` comment lines first (the table's source and any note on how the file was made), then a header row of column names, then data rows. Blank lines are skipped anywhere, a `#` line after the header is refused, and every cell is stripped of surrounding whitespace. Cells are separated by commas, with no quoting.

## The sidecar schema

Keys in this order, every key present. Any value the source does not state is the string `not stated`.

```yaml
quantity: <what is measured, one line>
paper: <authors, year, journal reference or arXiv id, as the source states it>
source: <where the numbers were taken from: a Mimic figure file at d181c887, SAGEswarm 89ff292 data/<file>, a data file the authors released, or the paper's own tables>
redshift: <the redshift or range the measurement is at>
columns:            # one entry per CSV column, in order
  - {name: <column>, kind: <number|label>, units: <units, or not stated>, h_power: <the power of h the column carries (a number), or not stated>, log: <true|false|not stated>}
table_h: <the h the table's values assume (a number greater than zero), or not stated>
imf: <the IMF of the masses, or not stated>
errors: <what the error columns mean, as the source states it, or not stated>
checked: <"yes: <how>" or "not checked: <reason>">
```

- A `label` column holds text identifiers (no commas, no quotes); its `units` is `none`, `h_power` 0 and `log` false. Every other column is `number`. A column entry's `units`, `h_power` or `log` that the source does not state is `not stated`.
- A YAML value containing a colon followed by a space (for example every `checked:` value) is quoted.
- A column's `h_power` is a number only where the source states one. Where it is `not stated`, the table's conversion is not yet defined: whoever first compares a statistic with such a table declares the conversion where it is used.
- Where the source is a Mimic figure, what the source states includes what its code does: a figure's conversion code is its statement of the h power it assumes. Such a value is recorded in the sidecar and flagged in this README as the figure's treatment, not verified against the paper.
- A `source` that is a data file the authors released names its URL and the date it was fetched; one rebuilt from the paper's own tables names the tables and the version of the paper read.
- `checked` must start with `yes:` or `not checked:`, followed by a space. A `yes:` names exactly what was compared (a data file the authors released counts, and the text says that is what it was), and an h power derived from the paper's stated H0 and units (a mass in Msun at H0 = 70 carries `h_power` -2, a number density per Mpc^3 carries 3) counts as stated when `checked` says it was derived that way.

## The h convention

A conversion takes the simulation's `h` (the run's `hubble_h`) and the table's `table_h`, and multiplies a quantity carrying `h_power = p` by `(h / table_h)**p`. A table whose values are written in units that carry explicit powers of h (as `Msun h^-2`) has `table_h = 1`. A table computed at one assumed Hubble constant (H0 = 70) has `table_h = 0.7`.

The module provides `convert_log_mass`, `convert_density` and `convert_log_density`. `h` and `table_h` must be finite real scalars greater than zero, and `h_power` and the optional `imf_shift_dex` finite real scalars; a bool is refused for each. The result has the data argument's floating dtype (a float32 array stays float32; a Python scalar returns a NumPy float64), and NaN in the data propagates.

**A conversion is a call written where the table is used, and is never applied inside the reader.** The reader returns the table's values as stored, so each use states its own `h`, `h_power` and IMF shift in plain sight.

## Binned medians

`binned_median(x, y, edges, min_count, n_boot, seed)` reduces per-galaxy pairs to `(centres, median, sigma, count)`: the median of `y` in bins of `x` with a bootstrap scatter. It sits beside the readers because a per-galaxy table is compared as medians in bins, and the reducer that defines that comparison is controlled with the tables. Its bin, NaN, `min_count` and generator rules are in its docstring.

## Tables

Every table was compared with its paper on 2026-12-15; each sidecar's `checked` says what was compared and where.

- `baldry2008_smf`: the field galaxy stellar mass function of Baldry, Glazebrook & Driver 2008 at 0.0033 < z < 0.05 (50 rows, 0.1 dex bins from 7.05 to 11.95), the authors' data file `gsmf-BGD08.txt` with its six columns unchanged: the bin centre, the galaxy count, phi from the average stellar masses, its Poisson error (`sigma_phi`), and the minimum and maximum phi over the stellar mass estimates (`phi_max` multiplied by 1.13 to renormalise to z < 0.1). Every value assumes H0 = 70 (`table_h` 0.7) and each galaxy's log M is the mean of two Kroupa and two Chabrier estimates. Rows below 10^8.5 Msun are lower limits.
- `smd_marchesini2009_compilation`: the stellar mass density compilation of Marchesini et al. 2009, table 7 (43 rows, one per point of seven surveys, `survey` holding the survey's name as the figure array it was taken from), every value equal to the table. The densities are in Msun Mpc^-3 at H0 = 70 in the paper's pseudo-Kroupa IMF (Salpeter divided by 1.6); the paper gives 1.12 as the factor from Chabrier masses to it (its section 7) and 1.6 from Salpeter (its table 7 note). The error columns mix definitions: random errors for most surveys, cosmic variance included for Rudnick et al. and Dickinson et al., and Dickinson et al.'s systematic-inclusive errors in three rows.
- `driver2018_csfrd`: the cosmic star formation rate density of Driver et al. 2018, table 4 (19 rows, all 8 columns), from SAGEswarm 89ff292 `data/Driver_SFRD.dat` (MIT licence), every cell equal to the table. The density is in Msun yr^-1 h_0.7 Mpc^-3 (`h_power` 1, `table_h` 0.7) with a Chabrier IMF, the Eddington bias already subtracted; `err_poisson`, `err_cosmic_variance` and `err_agn` are the table's three error components in dex, which the paper shows added linearly. The `age_gyr` column, which the table's footnote calls the age of the Universe at each bin's volume midpoint, is a lookback time: by the checking session's own calculation at the paper's cosmology, 18 of the 19 values equal the lookback time at the bin's comoving-volume midpoint to within 0.015 Gyr (the 0.06-0.14 row is 0.06 Gyr off), while the age of the Universe there would be 12.6 Gyr for the first row; its `h_power` is `not stated`.
- `bhbm_davis19_sahu19`: black hole mass against spheroid stellar mass for 81 nearby galaxies, rebuilt from the papers: the 40 spirals of Davis, Graham & Cameron 2019 Table 3 that have a bulge mass (Cygnus A excluded, as Davis et al. exclude it), and the 41 early-type galaxies of Sahu, Graham & Davis 2019 Table 4. Both use the same Chabrier 3.6 um mass scale. The masses are used as published: most distances are redshift-independent, but a few are Hubble-flow distances (flagged in each paper's table), so no single h conversion applies and the mass columns' `h_power` is `not stated`. Two caveats for a comparison with a model's bulge mass: Davis et al. say 35 of their 43 spirals have been alleged to contain pseudobulges, so a spiral's "bulge" is a Sersic component that need not be a classical bulge; and Sahu et al. leave four of the 41 galaxies here (NGC 404, NGC 2787, NGC 4342 and NGC 4486B) out of their own regressions, which this table keeps.
- `muzzin2013_smf`: the all-galaxies stellar mass function of Muzzin et al. 2013 in seven redshift bins (131 rows), from SAGEswarm 89ff292 `data/SMF_Muzzin2013.dat` (MIT licence; the file's header says the data were obtained from the authors by Michelle Furlong). The source file's header says the values are the 1/Vmax points of the paper's Fig. 6, obtained from the authors; the paper does not tabulate them, so they were compared with its Table 1 fits and completeness limits. The quiescent and star-forming columns are dropped. Masses are in Msun and phi per Mpc^3 per dex at H0 = 70 (`table_h` 0.7), with a Kroupa (2001) IMF, M(Kroupa) = M(Chabrier) + 0.04 dex. The paper's Omega_m = 0.3 is not converted to a simulation's: at z > 1 that leaves about +0.03 to 0.04 dex in mass and -0.06 to -0.08 dex in density (the checking session's calculation), a source for the statistic's discrepancy floor.
- `driver2022_smf`: the galaxy stellar mass function of all galaxies at z < 0.1 from GAMA DR4, Driver et al. 2022 Table 6, column "All" (24 rows, 0.25 dex bins from 6.125 to 11.875; the three bins with no detection are empty cells, read as NaN), every value equal to the table. Masses in Msun h70^-2 and densities per dex per Mpc^3 h70^-3 (`table_h` 0.7) with a Chabrier (2003) IMF. The values are as published, without the paper's renormalisation to SDSS and to redshift zero ("add 0.0807 dex to all number-density values"); the per-bin errors are not defined in the paper, which gives the cosmic variance of the whole measurement separately (12.5 per cent, 6.5 per cent once renormalised). Two points the paper leaves open: the ProSpect masses were fitted at H0 = 67.8 (Bellstedt et al. 2020b) and the table is labelled h70 without saying they were rescaled (0.028 dex if not), and it does not say whether the binned points are corrected for Eddington bias. It sits beside `baldry2008_smf` as a modern z ~ 0 comparison: within 0.03 dex of Baldry et al.'s central values from 10^9.25 to 10^11.0 Msun, and 0.1 to 0.35 dex above them from 10^11.1 Msun.

The SAGEswarm CSVs were converted from whitespace-delimited text with the values unchanged; each CSV's comment lines say so.

The bench (`bench/mimic-bench/`) reads its observation tables from this directory, through `mimic_observations.py`: a calibration spec's table target names a table by its stem and declares, with its witnesses, the conversion it applies.
