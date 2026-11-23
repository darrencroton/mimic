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
source: <where the numbers were taken from: a Mimic figure file at d181c887, or SAGEswarm 89ff292 data/<file>>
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
- `checked` must start with `yes:` or `not checked:`, followed by a space.

## The h convention

A conversion takes the simulation's `h` (the run's `hubble_h`) and the table's `table_h`, and multiplies a quantity carrying `h_power = p` by `(h / table_h)**p`. A table whose values are written in units that carry explicit powers of h (as `Msun h^-2`) has `table_h = 1`. A table computed at one assumed Hubble constant (H0 = 70) has `table_h = 0.7`.

The module provides `convert_log_mass`, `convert_density` and `convert_log_density`. `h` and `table_h` must be finite real scalars greater than zero, and `h_power` and the optional `imf_shift_dex` finite real scalars; a bool is refused for each. The result has the data argument's floating dtype (a float32 array stays float32; a Python scalar returns a NumPy float64), and NaN in the data propagates.

**A conversion is a call written where the table is used, and is never applied inside the reader.** The reader returns the table's values as stored, so each use states its own `h`, `h_power` and IMF shift in plain sight.

## Binned medians

`binned_median(x, y, edges, min_count, n_boot, seed)` reduces per-galaxy pairs to `(centres, median, sigma, count)`: the median of `y` in bins of `x` with a bootstrap scatter. It sits beside the readers because a per-galaxy table is compared as medians in bins, and the reducer that defines that comparison is controlled with the tables. Its bin, NaN, `min_count` and generator rules are in its docstring.

## Tables

Every table's sidecar has `checked: "not checked: the paper was not consulted"`: no seat could reach a literature host, so no value has been compared with its paper. A column whose `h_power` is `not stated` has no conversion defined yet; whoever first compares a statistic with it declares the conversion where it is used.

- `baldry2008_smf`: the galaxy stellar mass function of Baldry, Glazebrook & Driver 2008 at z ~ 0.1 (50 rows), from the `baldry` array in `models/sage16/plots/figures/stellar_mass_function.py` at d181c887. The h powers (`log10_mass` -2, `phi` and `sigma_phi` 3, `table_h` 1) are that figure's treatment, taken from its conversion code (`log10(10**m / h / h)` and `phi * h**3`), not verified against the paper; `log10_mass` is a log because the figure takes `10**` of it. The IMF is Salpeter, as the figure's comment states.
- `smd_marchesini2009_compilation`: the stellar mass density compilation of the seven survey arrays in `models/sage16/plots/figures/stellar_mass_density_evolution.py` at d181c887 (43 rows, one per point, `survey` holding the array's variable name), with the figure's comment "Marchesini+ 2009, h=0.7" giving `table_h` 0.7. The figure applies no h conversion to this table, so `log10_rho` has `h_power` 0 as the figure's treatment, not verified against the paper. The figure's IMF factors (`* 1.6` for `WhichIMF` 0, `* 1.6 / 1.8` for 1) are the figure's treatment, not a fact about the table, and the table's IMF is `not stated`. The error columns are the comment's "-err, +err" and nothing more is stated.
- `driver2018_csfrd`: the cosmic star formation rate density of Driver et al. 2018, table 4 (19 rows, all 8 columns), from SAGEswarm 89ff292 `data/Driver_SFRD.dat` (MIT licence), `table_h` 0.7 from the file's `#h=0.7`. The three `err_sum_*` columns are summable error components on `log10_sfrd`; the meaning of each is not stated. The meaning of `edd_bias` is not stated beyond its header name "Eddbias".
- `bhbm_scott13_davis19_sahu19`: black hole mass against spheroid mass for 157 individual galaxies (Scott+2013, Davis+2019 and Sahu+2019), from SAGEswarm 89ff292 `data/bhbm_obs_combined.csv` (MIT licence). The file is a compilation its header says was rebuilt by `build_bhbm_obs_combined.py`, so it is not a primary table; its redshift, h and IMF are not stated.
- `muzzin2013_smf`: the all-galaxies stellar mass function of Muzzin et al. 2013 in seven redshift bins (131 rows), from SAGEswarm 89ff292 `data/SMF_Muzzin2013.dat` (MIT licence; the file's header says the data were obtained from the authors by Michelle Furlong). The quiescent and star-forming columns are dropped. `table_h` is 0.7 ("Ho=70."); the IMF is Kroupa (2001), with the source stating M(Kroupa) = M(Chabrier) + 0.04 dex.

The SAGEswarm CSVs were converted from whitespace-delimited text with the values unchanged; each CSV's comment lines say so.

`bench/mimic-bench/constraints/baldry2008_smf.csv` and `bench/mimic-bench/specs/sage16-smf.yaml` hold a separate copy of the Baldry table and conversion. The bench keeps that copy until it is rebuilt: the bench's package and spec do not read this directory, and a bench test checks the bench's copy against the Baldry values held elsewhere in the repository.
