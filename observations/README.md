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

None yet.
