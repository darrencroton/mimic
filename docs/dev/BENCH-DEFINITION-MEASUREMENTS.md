# Measurements for the `sage26` and Substep-Range Definitions

**Purpose:** The measured inputs to the calibration definitions Slice 8 of `MIMIC-PHASE-1-PLAN.md` writes: `sage26`'s partial-box offset for each statistic, the two parameters each model's plant rule names as `identifiable`, and what runs cost along the substep axis.

**Status:** Measurement record, 2026-12-26 to 27, at commit `3a0b8c8b`. It chooses no floor and runs no calibration. The figures hold for one machine, one commit and one dataset, and nothing outside `docs/dev/` may cite this file.

**Reading the sources:** a name in square brackets, such as [price], is a file in [Sources](#sources), which gives its path and SHA-256. Where a figure is computed, the named file holds the result and the names of the files it was computed from.

## What Slice 8 Takes From Here

| Statistic | `sage26`'s partial-box offset, dex [offset] | Terms carried over, dex [carried] |
| --- | ---: | --- |
| `smf_z0` | **0.010693** | survey 0.030460 |
| `smf_z0_driver` | **0.010795** | survey 0.030460 |
| `smf_z1p25` | **0.008471** | cosmology 0.060243, survey 0 |
| `smf_z2p25` | **0.000000** (not resolved) | cosmology 0.065393, survey 0 |
| `sfrd` | **0.009052** | survey 0.0381722 |
| `bhbm_z0` | **0.000000** (not resolved) | none |

- **`identifiable`** is `[SfrEfficiency, QuasarModeEfficiency]` for both models over the substep range. This is a ranking of each pilot's emulator, not a proof.
- **Two offsets are 0 because they are not resolved, not because the two boxes agree exactly.** For `smf_z2p25` this makes `sage26`'s term very different from `sage16`'s 0.110487 [detail-sage16], and the difference comes from one sparse `sage16` point ([Result](#result)). It is the one number here to look at before signing.
- **Run `sage26` over the range with a limit above the bench's default of 900 s** [default-limit]. Its longest pilot run took 1,576 s [pilot-sage26].
- **The full design and validation sets cost** 5.6 h of wall time for `sage16` and 29.4 h for `sage26`, at 8 workers [price], [call-pilot-sage16], [call-pilot-sage26].
- **Slice 8's stored `sage26` run** can be the `shipped` row of the offset store for files 0 to 7, or any pilot run. The whole-box store cannot serve: the box's volume is part of a reduction's identity, so its runs hold only the whole-box reduction, which the committed `sage26` spec refuses [offset].

## What Was Measured

| Aspect | Value |
|---|---|
| Data | Millennium, L-Halo binary trees, vertical driver. Files 0 to 7 are 1/64 of the box's volume [offset] |
| Specs | The two range specs, [range-sage16] and [range-sage26], for the pilots; scratch copies for the timing and offset runs |
| Machine | Mac Studio, Apple M3 Ultra (32 cores), 512 GiB. Runs on files 0 to 7 wrote to the internal SSD, whole-box runs to an external disk. The figures are the system's own answers, recorded after the runs [machine] |
| Executables | One build of `sage26` [exe-sage26] made every `sage26` run here. `sage16` was built twice from the same source, once for its timing runs [exe-sage16-timing] and once for its pilot [exe-sage16-pilot], because building `sage26` between them replaced the first; two builds of one source are not byte-identical |
| Launches | Each launch record, named `call-` in Sources, holds the command with its workers and time limit, the executable's SHA-256, the commit `3a0b8c8b`, and the start and end times |
| Order | The six timing runs, the pilots, the offset. The free space of the disk written to was checked before every launch, and only the bench's own `keep` rule removed raw output |

## Run Times

Each model's shipped parameters ran alone on files 0 to 7 at exactly 1, 10 and 200 substeps, at 1 worker with a limit of 10,800 s ([call-time-sage16-1], [call-time-sage16-10], [call-time-sage16-200], [call-time-sage26-1], [call-time-sage26-10], [call-time-sage26-200]). Each is one run, not a mean of repeats.

| Model | 1 substep | 10 substeps | 200 substeps | 200 within 900 s? |
| --- | ---: | ---: | ---: | ---: |
| `sage16` | 4.8 s [time-sage16-1] | 17.1 s [time-sage16-10] | 274.3 s [time-sage16-200] | yes |
| `sage26` | 21.2 s [time-sage26-1] | 85.8 s [time-sage26-10] | 1420.3 s [time-sage26-200] | **no** |

**`sage26` at 200 substeps does not fit the bench's default limit of 900 s; `sage16` does.** The default is in [default-limit]. A `sage26` range design launched without `--timeout-s` would lose its high-substep runs, and lose them from one end of the axis.

Other processes were on the machine, chiefly its security software, which scans in bursts. The table gives the summed CPU of the busiest processes other than Mimic, sampled about every ten seconds [load]. Both 200-substep runs overlapped bursts, so read their times as good to some per cent, not to the digits shown. The pilots ran with nothing else launched beside them.

| Run | Samples | Median, cores | Largest, cores | Samples above 4 cores |
| --- | ---: | ---: | ---: | ---: |
| `sage16 at 1` | 1 | 2.65 | 2.65 | 0 |
| `sage16 at 10` | 3 | 1.03 | 1.73 | 0 |
| `sage16 at 200` | 29 | 2.1 | 9.26 | 10 |
| `sage26 at 1` | 3 | 0.38 | 1.98 | 0 |
| `sage26 at 10` | 10 | 1.03 | 2.26 | 0 |
| `sage26 at 200` | 151 | 0.66 | 8.54 | 5 |
| `sage16` pilot | 104 | 0.43 | 3.47 | 0 |
| `sage26` pilot | 540 | 0.51 | 3.08 | 0 |

## Pilots

The `pilot` set of each range spec, 128 rows with substeps drawn over 1 to 200 [range-sage16], [range-sage26], ran at 8 workers [call-pilot-sage16], [call-pilot-sage26]. The limits were set from the times above, at about four times each model's 200-substep run.

| Model | Runs | Failed | Limit | Median run | Longest run | Runs over 900 s | Summed run time | Wall time at 8 workers | Run time over interpolated time: median (least to greatest) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `sage16` | 128 | 0 (0%) | 1,200 s [call-pilot-sage16] | 18.3 s | 286.2 s | 0 | 1.84 h | 16 min | 1.055 (0.943 to 1.215) |
| `sage26` | 128 | 0 (0%) | 6,000 s [call-pilot-sage26] | 95.6 s | 1575.8 s | 12 | 9.66 h | 86 min | 1.095 (1.015 to 1.146) |

The figures are from [pilot-sage16], [pilot-sage26] and [price]; each store's manifest, [manifest-sage16] and [manifest-sage26], covers its records. **No run of either model failed**: all 256 were verified and reduced at the first attempt, and none reached its limit, so there is no failure to explain. Twelve of `sage26`'s runs took longer than 900 s and would have failed under the default limit.

**The last column is not a slowdown against the same run alone**, because no pilot row ran alone. It divides each run's time by the time interpolated in substeps between the three timing runs, which used the shipped parameters. The ratio therefore mixes sharing the machine, the row's own parameters and the error of the interpolation. The number is the median over the 128 runs, and the brackets hold the least and the greatest.

## The Price of the Full Designs

The price is for 8 workers, as the pilots ran. Each row's time is interpolated in substeps between the three timing runs, then multiplied by one correction per model, 1.062 for `sage16` and 1.089 for `sage26`. The rows are then scheduled in order on 8 workers [price].

The correction is the pilot's summed run time over the sum of its interpolated times. It is a ratio of sums, so the long runs count most, where the median in the table above counts every run alike. It is empirical: it absorbs whatever separates the pilot's runs from the interpolation, and is not a measured slowdown from sharing the machine, although its field in [price] is called `slowdown`.

| Model | Set | Rows | Summed run time | Wall time at 8 workers | Longest run | Rows over 900 s |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `sage16` | `design` | 2,560 | 36.8 h | **4.6 h** | 291 s | 0 |
| `sage16` | `validation` | 512 | 7.4 h | **1.0 h** | 291 s | 0 |
| `sage26` | `design` | 2,560 | 193.3 h | **24.3 h** | 1,547 s | 236 |
| `sage26` | `validation` | 512 | 38.7 h | **5.1 h** | 1,547 s | 47 |

The same method gives the pilots 16.4 and 86.0 minutes, against 16.3 and 85.6 measured. The mean pilot run times the number of rows, which uses no timing run, gives the same summed run time to within 0.2% [price]. **Both agreements follow largely by construction**: the correction is fitted to the pilot's own summed time, and the design and validation sets draw their substeps from the pilot's distribution. They test the packing onto workers and the consistency of the interpolation, not the price, which rests on the pilot's 128 runs. The price covers Mimic runs of these two sets only: a calibration's waves, benchmark and planted controls come on top.

## Identified Parameters

For each model the pilot's runs trained one emulator, with empty mass-function bins floored (`--floor-empty`; [call-emulate-sage16], [call-emulate-sage26]) as for the signed `sage16` rule [signed-rule], and its sensitivity was computed at 1 and at 200 substeps. The mean is over the 23 columns of `smf_z0` that [fit-core] masks, of each column's `total` field, every column weighted equally. All 23 were supported at both step counts for both models, so none was left out [rank-sage16], [rank-sage26]. A parameter's score is the smaller of its two means, and ties would go to the parameter file's order; there were none among the leading parameters.

### `sage16`: `SfrEfficiency`, `QuasarModeEfficiency`

From [rank-sage16], computed from [sobol-sage16-1] and [sobol-sage16-200].

| Rank | Parameter | Mean total, 1 substep | Mean total, 200 substeps | Smaller of the two |
| ---: | --- | ---: | ---: | ---: |
| 1 | **`SfrEfficiency`** | 0.6646 | 0.5384 | 0.5384 |
| 2 | **`QuasarModeEfficiency`** | 0.2095 | 0.2234 | 0.2095 |
| 3 | `BlackHoleGrowthRate` | 0.1453 | 0.1654 | 0.1453 |
| 4 | `RadioModeEfficiency` | 0.1259 | 0.1815 | 0.1259 |
| 5 | `ReIncorporationFactor` | 0.0892 | 0.0770 | 0.0770 |
| 6 | `FeedbackEjectionEfficiency` | 0.0459 | 0.0477 | 0.0459 |
| 7 | `StarFormingDiskFactor` | 0.0433 | 0.0292 | 0.0292 |
| 8 | `FeedbackReheatingEpsilon` | 0.0235 | 0.0149 | 0.0149 |
| 9 | `ThresholdMajorMerger` | 0.0025 | 0.0021 | 0.0021 |
| 10 | `FracZleaveDisk` | 0.0021 | 0.0009 | 0.0009 |
| 11 | `Yield` | 0.0004 | 0.0039 | 0.0004 |
| 12 | `ThresholdSatDisruption` | 0.0003 | 0.0002 | 0.0002 |
|  | the inert control | 0.0086 | 0.0066 | not ranked |

### `sage26`: `SfrEfficiency`, `QuasarModeEfficiency`

From [rank-sage26], computed from [sobol-sage26-1] and [sobol-sage26-200].

| Rank | Parameter | Mean total, 1 substep | Mean total, 200 substeps | Smaller of the two |
| ---: | --- | ---: | ---: | ---: |
| 1 | **`SfrEfficiency`** | 0.5498 | 0.4604 | 0.4604 |
| 2 | **`QuasarModeEfficiency`** | 0.3301 | 0.2826 | 0.2826 |
| 3 | `BlackHoleGrowthRate` | 0.1207 | 0.1724 | 0.1207 |
| 4 | `ReIncorporationFactor` | 0.1022 | 0.1449 | 0.1022 |
| 5 | `FeedbackEjectionEfficiency` | 0.0541 | 0.0839 | 0.0541 |
| 6 | `StarFormingDiskFactor` | 0.0436 | 0.0523 | 0.0436 |
| 7 | `MShockMsun` | 0.0361 | 0.0416 | 0.0361 |
| 8 | `RadioModeEfficiency` | 0.0348 | 0.0395 | 0.0348 |
| 9 | `FeedbackReheatingEpsilon` | 0.0231 | 0.0277 | 0.0231 |
| 10 | `MergerTimeFactor` | 0.0058 | 0.0100 | 0.0058 |
| 11 | `ThresholdSatDisruption` | 0.0033 | 0.0035 | 0.0033 |
| 12 | `EnhancedSFEfficiency` | 0.0011 | 0.0010 | 0.0010 |
| 13 | `FracZleaveDisk` | 0.0009 | 0.0009 | 0.0009 |
| 14 | `Yield` | 0.0003 | 0.0005 | 0.0003 |
| 15 | `ThresholdMajorMerger` | 0.0000 | 0.0000 | 0.0000 |
|  | the inert control | 0.0011 | 0.0013 | not ranked |

**This is a ranking of the pilot emulator, not a proof that a calibration identifies these parameters.** A total index measures how much of a statistic's variance over the whole searched box involves a parameter, interactions included. It does not say that a fit can recover the parameter's value.

- **`sage16`'s second place is the less secure.** `QuasarModeEfficiency` leads `BlackHoleGrowthRate` by 0.064. The emulator's own posterior draws scatter each column's total by 0.03 to 0.05 for these two parameters, on average over the columns [rank-sage16]. The signed `sage16` rule, made at 10 substeps, names `BlackHoleGrowthRate` beside `SfrEfficiency` [signed-rule].
- In `sage26` the lead is 0.162, against a scatter of 0.02 to 0.03 [rank-sage26].
- One masked column of another statistic has no `sage16` emulator: `bhbm_z0` [11, 11.5), finite in 84% of the pilot's runs [emulator-sage16]. It plays no part in the ranking. `sage26`'s emulator carries every column [emulator-sage26].

## The Partial-Box Offset of `sage26`

### Method

The offset is `sage16`'s, by the same script. Six parameter points, the shipped one and the five rows of a `box-pilot` set, ran at 10 fixed substeps on files 0 to 7 and on the whole box [spec-partial], [spec-whole]. At each point a statistic's whole-box value less its files 0 to 7 value is averaged over the masked columns [masks], with inverse-variance weights from both runs' counting noise. That average is delta and its noise variance n. The offset is the root of the mean over the six points of delta² − n, or 0 where the mean is negative. A column empty in either run is left out at that point.

The two scratch specs, [spec-partial] and [spec-whole], differ in `last_file` and `store` and nothing else.

**How the runs were packed.** The bench's own `run` put all six rows through one call at 3 workers on each box, so they ran as 3 and 3 [call-box-partial], [call-box-whole]. That took an extra proposed set, `box-all`, in each of the same two stores: copies of the five `box-pilot` rows and the shipped row. Everything a copy sends to Mimic is identical to its original's; the design columns `row_id`, `u_InertControl` and `InertControl` differ [packing]. The inert control never reaches Mimic and is not part of a run's key. That is why, when the bench then ran the sets `box-pilot` and `shipped`, which the script reads, it reused all six runs on each box [packing]. No third spec or store was needed and the offset's computation is unchanged. The six whole-box runs took 4 h 49 min in all, reductions included, and the longest single run took 65% of its 10,800 s limit [call-box-whole]. The wall times [box-times]:

| Box | 0000 | 0001 | 0002 | 0003 | 0004 | shipped |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Files 0 to 7 | 95 s | 91 s | 95 s | 96 s | 94 s | 94 s |
| Whole box | 6,711 s | 6,468 s | 6,693 s | 6,976 s | 6,871 s | 6,805 s |

### The scripts

Both scripts are copies from phase G's node N7b, and **no line of either was changed**, so there is no change to give a reason for. The copies stay with the receipts.

| Script | Original's SHA-256 | Copy's SHA-256 | Lines changed |
|---|---|---|---:|
| `box_offset.py`, [original-box_offset] and [copy-box_offset] | `c7e635abf8a774f2b27e22f5e319e0442b313b948fdaea5359a275bb42ef4c3d` | `c7e635abf8a774f2b27e22f5e319e0442b313b948fdaea5359a275bb42ef4c3d` | 0 |
| `propose_shipped.py`, [original-propose_shipped] and [copy-propose_shipped] | `ad2babb599e03ed93d05eebbae3cde7b6fb61c5c0c5066b2ba5c27fb3fc991e3` | `ad2babb599e03ed93d05eebbae3cde7b6fb61c5c0c5066b2ba5c27fb3fc991e3` | 0 |

Their `--store` and `--partial-store` options fail with today's bench, which names a spec's store in another field. Each scratch spec therefore names its store itself, as N7b's did, and the options are not used.

**The copy reproduces the signed offsets.** Before any `sage26` run was reduced for the offset, it was run on N7b's stored `sage16` values. Every statistic and every point in [reproduction] equals N7b's own log [signed-offset] exactly, digit for digit, and the six offsets round to the values in the signed `sage16` definitions.

### Result

| Statistic | Offset, dex | Mean of delta² − n, dex² | `sage16`'s signed offset, dex | Galaxies, files 0 to 7 | Galaxies, whole box | One point dominates? | One bin dominates? |
| --- | ---: | ---: | ---: | ---: | ---: | --- | --- |
| `smf_z0` | **0.010693** | 1.143e-04 | 0.011724 | 20,511 to 104,086 | 1,336,581 to 6,843,486 | no | no |
| `smf_z0_driver` | **0.010795** | 1.165e-04 | 0.011776 | 20,500 to 104,073 | 1,335,805 to 6,842,596 | no | no |
| `smf_z1p25` | **0.008471** | 7.176e-05 | 0.009301 | 5,933 to 45,314 | 390,029 to 2,958,618 | no | no |
| `smf_z2p25` | **0.000000** | -1.924e-04 | 0.110487 | 316 to 3,325 | 20,170 to 215,520 | no: the sum is negative, and its largest share, point 0001, is 49% | no |
| `sfrd` | **0.009052** | 8.194e-05 | 0.010682 | 1,875,531 to 1,886,913 | 122,661,974 to 123,406,252 | no | no |
| `bhbm_z0` | **0.000000** | -1.449e-05 | 0.000000 | 4,896 to 57,760 | 322,237 to 3,797,911 | no: the sum is negative, and its largest share, point 0002, is 35% | [9.5, 10) holds 52% of the weight |

The offsets and the points behind them are in [offset]; the galaxy counts and the dominance tests, with the reduction each count was read from, are in [detail]; `sage16`'s column is from [detail-sage16], computed from the reproduction.

- **Four offsets are resolved, and no point or bin dominates any of them.** They are 0.008 to 0.011 dex, each within 0.002 dex of `sage16`'s [offset], [detail-sage16]. At every point the whole box lies above files 0 to 7, which is what one slightly underdense sub-volume would give to both models.
- **`smf_z2p25` is not resolved.** At every point the difference is smaller than its own noise, so the mean of delta² − n is negative and the rule returns 0. The estimator can say no more than that the offset is lost in noise of 0.008 to 0.025 dex a point [detail]. `sage16`'s 0.110487 comes wholly from one of its points, with 6 galaxies in the masked bins on files 0 to 7; without that point it too would be 0 [detail-sage16]. `sage26`'s sparsest point has 316 [detail].
- **`bhbm_z0` is not resolved either**, as for `sage16`. One bin, [9.5, 10), holds 52% of the weight [detail], but the offset stays 0 whichever bin is left out.

The six points of the two models are not the same points: each model's rows are drawn over its own parameters.

A galaxy count is the number in the masked bins at one point, and the table gives the range over the six points. For `sfrd` it is every galaxy of the seven snapshots [masks], star-forming or not, which overstates what the density rests on: the effective number, the square of the summed rates over the sum of their squares, is as low as 116 at one snapshot of point 0001 on files 0 to 7 [detail]. The tests were fixed before any `sage26` offset was computed:

- **One point dominates** if it supplies more than half of the sum over the points of delta² − n.
- **One bin dominates** if it holds more than half of the inverse-variance weight, averaged over the points, or if leaving it out changes the offset by more than half.

Each point's delta, with the root of its n, in dex:

| Statistic | 0000 | 0001 | 0002 | 0003 | 0004 | shipped |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `smf_z0` | +0.0125 ± 0.0016 | +0.0077 ± 0.0031 | +0.0115 ± 0.0015 | +0.0117 ± 0.0014 | +0.0103 ± 0.0017 | +0.0109 ± 0.0017 |
| `smf_z0_driver` | +0.0126 ± 0.0016 | +0.0078 ± 0.0031 | +0.0117 ± 0.0015 | +0.0117 ± 0.0014 | +0.0103 ± 0.0017 | +0.0111 ± 0.0017 |
| `smf_z1p25` | +0.0071 ± 0.0022 | +0.0111 ± 0.0057 | +0.0086 ± 0.0021 | +0.0101 ± 0.0023 | +0.0079 ± 0.0026 | +0.0089 ± 0.0023 |
| `smf_z2p25` | -0.0015 ± 0.0096 | -0.0068 ± 0.0246 | +0.0053 ± 0.0076 | -0.0029 ± 0.0169 | -0.0009 ± 0.0117 | +0.0011 ± 0.0078 |
| `sfrd` | +0.0091 ± 0.0013 | +0.0100 ± 0.0054 | +0.0074 ± 0.0016 | +0.0111 ± 0.0010 | +0.0085 ± 0.0012 | +0.0098 ± 0.0014 |
| `bhbm_z0` | +0.0003 ± 0.0049 | -0.0038 ± 0.0057 | -0.0004 ± 0.0055 | +0.0005 ± 0.0016 | +0.0005 ± 0.0025 | +0.0028 ± 0.0038 |

The galaxies in the masked bins on files 0 to 7, with the number of columns used at that point in brackets:

| Statistic | 0000 | 0001 | 0002 | 0003 | 0004 | shipped |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `smf_z0` | 78,927 (23) | 20,511 (23) | 85,636 (23) | 104,086 (23) | 65,930 (23) | 64,535 (23) |
| `smf_z0_driver` | 78,868 (9) | 20,500 (9) | 85,227 (9) | 104,073 (9) | 65,909 (9) | 64,439 (9) |
| `smf_z1p25` | 39,960 (24) | 5,933 (24) | 45,314 (24) | 36,603 (24) | 28,744 (24) | 37,161 (24) |
| `smf_z2p25` | 2,061 (13) | 316 (13) | 3,325 (13) | 667 (13) | 1,409 (13) | 3,165 (13) |
| `sfrd` | 1,875,531 (7) | 1,886,869 (7) | 1,885,869 (7) | 1,886,913 (7) | 1,886,899 (7) | 1,886,670 (7) |
| `bhbm_z0` | 11,383 (4) | 4,896 (4) | 11,928 (4) | 57,760 (4) | 23,028 (4) | 16,495 (4) |

### Offsets recomputed by hand

The offsets of three statistics were recomputed from the stored counts and sums with a few lines of arithmetic that import neither the bench nor `box_offset.py` [hand]. The deltas are in the order of the tables above.

```text
smf_z0: deltas +0.01248 +0.00769 +0.01153 +0.01167 +0.01026 +0.01089
    mean of delta^2 - n: hand +1.143370924858e-04, script +1.143370924858e-04
    offset:              hand 0.010692852402, script 0.010692852402
smf_z2p25: deltas -0.00145 -0.00679 +0.00525 -0.00289 -0.00094 +0.00109
    mean of delta^2 - n: hand -1.924242311688e-04, script -1.924242311688e-04
    offset:              hand 0.000000000000, script 0.000000000000
sfrd: deltas +0.00912 +0.01004 +0.00743 +0.01110 +0.00848 +0.00977
    mean of delta^2 - n: hand +8.194331842422e-05, script +8.194331842422e-05
    offset:              hand 0.009052254881, script 0.009052254881
```

## Terms Carried Over From `sage16`

| Statistic | Survey scatter, dex | Cosmology, dex | Signed file | Computed in |
| --- | ---: | ---: | --- | --- |
| `smf_z0` | 0.030460 | none | [fit-core] | [n6-survey] |
| `smf_z0_driver` | 0.030460 | none | [fit-driver] | [n6-survey] |
| `smf_z1p25` | 0 | 0.060243 | [check-heldback] | [n6-fit-z1p25], [n6-cosmo-z1p25] |
| `smf_z2p25` | 0 | 0.065393 | [check-heldback] | [n6-fit-z2p25], [n6-cosmo-z2p25] |
| `sfrd` | 0.0381722 | none | [check-heldback] | [n6-sfrd] |
| `bhbm_z0` | none measured | none | [check-heldback] | not applicable |

These values are copied from the signed `sage16` definitions, and [carried] checks each against the phase G log that computed it. **They do not depend on the model:** they were computed from the observation tables and the simulation's cosmology alone [n7b-notes], and `sage26`'s spec uses the same tables, bins, snapshots and simulation.

## Known Weaknesses

The estimator is `sage16`'s, unimproved, so that the two models' floors are alike. Its weaknesses come with it.

- **One bin sets most of the z = 0 survey scatter.** The term is computed from the sum over nine Driver bins of the two surveys' squared difference less its statistical variance. The bin [11.0, 11.25) gives 81% of that sum, and without it the term falls from 0.030460 to 0.0140 dex [carried]. The same value is applied to every bin, so it is likely generous below 10^11 solar masses and too small above.
- **Offsets at z > 2 rest on few galaxies.** On files 0 to 7 the 13 masked bins of `smf_z2p25` [masks] hold 316 to 3,325 galaxies in all, and single bins as few as 6 [detail]. `sage26`'s offset there is 0 for want of galaxies to resolve it, and `sage16`'s is set by a single point.
- **Six points are few.** The offset is a root mean square over six parameter points [offset], with no uncertainty attached.
- **It is one sub-volume.** Files 0 to 7 are one particular 1/64 of the box [offset], and the offset is how that one differs from the whole, not the scatter among such sub-volumes. Both models are measured on the same files, so their offsets are not independent.
- **The offset is measured at 10 substeps** [spec-partial] and is to be applied from 1 to 200 [range-sage26].
- **The run times are single runs**, and the two longest overlapped other work, as above.

## Sources

`R` is `/Volumes/Internal/results/phase1-measurements`, the receipts of this work. `D` is phase G's dossier for node N7b, `campaigns/phase-g/nodes/N7b` beside this repository, and `N` is `/Volumes/Internal/results/phase-g-campaign/nodes`; both were read and never written. Other paths are in this repository at `3a0b8c8b`. The scripts that made each file are in `R/scripts`, and the whole-box store is `/Volumes/LaCie Big/phase1-measurements/store-box-sage26-whole`.

| Name | File | SHA-256 |
| --- | --- | --- |
| [time-sage16-1] | `R/stores/timing-sage16-ss1-a/runs/db45dc02ec0ec5191fdc2939bdbb2a2710b4d95e8d1ae3db76ca984420c56afd/record.json` | `fdf9710475bffcf0c9b9af0b91e9fa98a2d7b93444a4b79050ae53258a43a0e3` |
| [time-sage16-10] | `R/stores/timing-sage16-ss10-a/runs/d6a99e12fc6af6cb1a2cba1ad1609b7760f3d96779b4ab3f828d8a930ae5ab23/record.json` | `a5adae975e706c08f99a2e768ce344c9d49ffbbc58cebe5c2b69ffd7aeff9554` |
| [time-sage16-200] | `R/stores/timing-sage16-ss200-a/runs/be17e90d7fd84a22cbf9e7c6433241c7f80bed89f5bc4dd6f5c4c9b0d4fefe13/record.json` | `2ac891740defb171fe5b666af47c9b8781302936ede3526b8b5057e5ad547d85` |
| [time-sage26-1] | `R/stores/timing-sage26-ss1-a/runs/7f040df04a7fc22c34dbabf25d48e6e4b1ccf83b6e0b4c2b9cc17f39a4cee988/record.json` | `65b9ba5674e29c3dcbcb4b7fed3bd1fa307a230cd6c2ea3b202d8ef8ee2901a5` |
| [time-sage26-10] | `R/stores/timing-sage26-ss10-a/runs/81f3a004479c2d163317dfd0d8627211ea3b6b879cd904f52b7ddf0970696c7c/record.json` | `2ef8d9a2596a030e78bf42053ee867c95581fd93b0fe476c44dfe9cbbb01505d` |
| [time-sage26-200] | `R/stores/timing-sage26-ss200-a/runs/d76d429192d905507bde42492b9dccd2f467c384ce144d6e13dcad313de00888/record.json` | `b016c2722632caee4cbd2123cb045100c3539c57fddbe8098269ac07ae4a20d3` |
| [load] | `R/logs/load-summary.json` | `874dcf57b610d0fcbc07a91902aaf6fed85f0695a9d4663693c9f30cec896773` |
| [machine] | `R/logs/machine.txt` | `e9654a1073c1d335b7cdfe34f78cb6bad55395a2d492252146c3d537e7c0bacc` |
| [default-limit] | `bench/mimic-bench/mimic_bench/store.py` | `9b8a5d110940a3c08a1944b0fac0bdda54cc3410f3ec130dbbacf7adbcd5550d` |
| [call-time-sage16-1] | `R/logs/timing-sage16-ss1-a.context` | `a92d89e621467e8567602adcd6b369829cf78001620daea970c4fc9c6d092550` |
| [call-time-sage16-10] | `R/logs/timing-sage16-ss10-a.context` | `2fb9a1f99582d2d4ceea29800ebf31f88758674dc5487a1837415e4b6628bc44` |
| [call-time-sage16-200] | `R/logs/timing-sage16-ss200-a.context` | `c31533c8f2d62f10234b2c4f453b130ea4867e1435c68e65393ee3a928f94812` |
| [call-pilot-sage16] | `R/logs/pilot-sage16.context` | `4bb879b0e3f619c00838abf6f5481ac75e5051d4069b0eb207c1fd197229abe9` |
| [call-emulate-sage16] | `R/logs/emulate-sage16.context` | `4eea9653b952f9046816e3c5b0a6804b73ecbd90c5b19a0acce40e2318bfdb39` |
| [call-time-sage26-1] | `R/logs/timing-sage26-ss1-a.context` | `ede4f4eda39bfcc17c85de288fb9fabc05d31b672be67dde05ffb00d74c24eb0` |
| [call-time-sage26-10] | `R/logs/timing-sage26-ss10-a.context` | `7305bf2b9722c7188ec4f042359b17d99c2f16c88f64b3e8c95ae3ca2fb45231` |
| [call-time-sage26-200] | `R/logs/timing-sage26-ss200-a.context` | `54ee0d9d548ce0fd8db3ac1c6f6f9cf2fdeebe4e466f85b91939d35f9fce4f00` |
| [call-pilot-sage26] | `R/logs/pilot-sage26.context` | `88dc59ca91dd9ffb361e8cc63c60ce38140e7f3dba9453f6aa437df3e32340ef` |
| [call-emulate-sage26] | `R/logs/emulate-sage26.context` | `5b116deccde49e5fac80fb7a1ca993d8c7981da8893ca1917ce95e6b5634587d` |
| [call-box-partial] | `R/logs/box-partial-box-all.context` | `f2d05be536b3d1b8e1484fe64bffec0beb38ab70bc33e92dbd737f3a1e99fcfc` |
| [call-box-whole] | `R/logs/box-whole-box-all.context` | `6613d0aaae34fa96fa4fc53dd5a84eb2fbd4e9bc4368089a55d32f59ee10b0f2` |
| [packing] | `R/logs/packing.json` | `8bd82e963a135f355d12fbd4674e43de293be1035c34801ad6afd9d56befdc9d` |
| [range-sage16] | `bench/mimic-bench/specs/sage16-substeps-calibration.yaml` | `8f85d3b1f3f44e69e399e7bb873382a419c660e8c262b87c8082ad6cb2f0c32b` |
| [range-sage26] | `bench/mimic-bench/specs/sage26-millennium-calibration.yaml` | `2f479feb9361a7c8986209d90bc039b9fb7fe399ffce9e8a98c6890a10262989` |
| [signed-rule] | `bench/mimic-bench/specs/sage16-plant-rule.yaml` | `4ae298ae76a0c26c34fc0a32c749d40914d0f9d49c252bcbcd2ca35f49405c9f` |
| [pilot-sage16] | `R/logs/pilot-summary-sage16.json` | `0716807b85835ed9f7232e9ad27ea753444afc8d592189a0a5a2faae46c2ec42` |
| [manifest-sage16] | `R/stores/pilot-sage16/manifest.sha256` | `65703f1826d41a87ad5e9e7396181432accc04943128337091eacd5626e1b12c` |
| [pilot-sage26] | `R/logs/pilot-summary-sage26.json` | `54c2286f3b2957f80d157cc1b2a5946c48cb336b8fc08d5a507698d1f4068a85` |
| [manifest-sage26] | `R/stores/pilot-sage26/manifest.sha256` | `ffac80eadbec4a6e6e02892a7ad0f9e5057989fcc49fdefb69fe2964abcde6d8` |
| [price] | `R/logs/price.json` | `8fdce66a70ef7e314413c5f5226958ae1699ec47185024146c93f1305e675c9c` |
| [rank-sage16] | `R/logs/identify-sage16.json` | `1f2469c35f5528e9904b187898ccfd8a6261744339fe6c50e96305ca36fd1645` |
| [sobol-sage16-1] | `R/stores/pilot-sage16/emulators/d9128cee437aa9b3bdc0f54c7bea2c26c3164380fdc22d52cfc74c01325bc1a5/sensitivity-ss1-bcd4dd989a6f.json` | `267b73b6b2d47f0686f8dd385dc81de84bf4bf8c1724dde4005e692504976a7b` |
| [sobol-sage16-200] | `R/stores/pilot-sage16/emulators/d9128cee437aa9b3bdc0f54c7bea2c26c3164380fdc22d52cfc74c01325bc1a5/sensitivity-ss200-a80fa10fd260.json` | `775132b103088e8b3d244231ce20bbe464c413dc32222998118bae195c17f856` |
| [emulator-sage16] | `R/logs/emulate-sage16.log` | `cde8f7f5652dc6b33107be63693be9e0d138e97ae90506f7a8ac98fdc3000aa9` |
| [rank-sage26] | `R/logs/identify-sage26.json` | `c924bc72e5faeb9a0076e14472521f6500cfa4b5dde3ee24915cf42b477f55b7` |
| [sobol-sage26-1] | `R/stores/pilot-sage26/emulators/703331150258b8d0757ceb3a7bf8c84a4dec878c660b37f6205224b6e6619dd9/sensitivity-ss1-bcd4dd989a6f.json` | `b233202210368b5dcabf06a43aa0bf5071d6d3b925b363b0f7b55c1e74f36286` |
| [sobol-sage26-200] | `R/stores/pilot-sage26/emulators/703331150258b8d0757ceb3a7bf8c84a4dec878c660b37f6205224b6e6619dd9/sensitivity-ss200-a80fa10fd260.json` | `f18e29f2a623fe981ea393d03b1ac8f22e1e189b1af10a4ae97f9ef22ac404fd` |
| [emulator-sage26] | `R/logs/emulate-sage26.log` | `58023e655844dd04770b51920dd06ee4f643b85f83ef0acf201b206949be7fdf` |
| [exe-sage26] | `R/binaries/mimic-sage26-millennium` | `e01611c5d90f2caa6ffffa771306acc011b79ecca735cf8c08cead64b7b84384` |
| [exe-sage16-timing] | `R/binaries/mimic-sage16-millennium` | `edb3f3d3631efec4feea1e1610a70fdca856023ca9545a04a4d6a2f3bbc5aacf` |
| [exe-sage16-pilot] | `R/binaries/mimic-sage16-millennium-pilot` | `e12022cc8c905ca862bfc5215e9dc80f3a65be781d64a54b1c4ab24d8ea07b65` |
| [offset] | `R/logs/box-offset-sage26.json` | `ce3a838f05de803e3649c5b2aac11f7150fde6b62fc5d4009096fa4681b361ec` |
| [detail] | `R/logs/offset-detail-sage26.json` | `cd53d6c669f11a937227cd5b0c36e187d18dfc1809d99fa5e17f8358166ee8ed` |
| [hand] | `R/logs/hand-check-sage26.txt` | `39433b726102c569258308dbb9ced935550c60fa839c128efea0b24ed04ceeb4` |
| [box-times] | `R/logs/box-times.json` | `0168bb29e29d7e843df7e7b8dd911bd6406e01a4dbbea889b65b65c54c00abb3` |
| [spec-partial] | `R/specs/box-sage26-files0-7.yaml` | `a989a1e59e724d2d5f2c095da58c6fd05f617e9af254fb945861eae6478103bd` |
| [spec-whole] | `R/specs/box-sage26-whole.yaml` | `01c895428ec4bc606dc438ff824313a6ac61351bbdd2d27be6ead3faf0148ff7` |
| [masks] | `D/pilot-masks.yaml` | `92b01a59df5b9ceb7059448ba8ee982c713c494b2762b5d9b47b391c65af5ace` |
| [reproduction] | `R/logs/repro-sage16-current-repo.json` | `aa3c18c318aff07732e94807ad605d86575b02e9bfa23832f60d0ea6c9e8598f` |
| [signed-offset] | `N/N7b/output/N7b/box-offset.log` | `f338b935b6df7133130d0f31a859cc6650e00126f768cb0091ca01104f2936e3` |
| [detail-sage16] | `R/logs/offset-detail-sage16.json` | `6a624b479ec7a7726fbef0e3ba393267e8406ab590281f99a11e6a5229c68dd8` |
| [original-box_offset] | `D/box_offset.py` | `c7e635abf8a774f2b27e22f5e319e0442b313b948fdaea5359a275bb42ef4c3d` |
| [copy-box_offset] | `R/scripts/box_offset.py` | `c7e635abf8a774f2b27e22f5e319e0442b313b948fdaea5359a275bb42ef4c3d` |
| [original-propose_shipped] | `D/propose_shipped.py` | `ad2babb599e03ed93d05eebbae3cde7b6fb61c5c0c5066b2ba5c27fb3fc991e3` |
| [copy-propose_shipped] | `R/scripts/propose_shipped.py` | `ad2babb599e03ed93d05eebbae3cde7b6fb61c5c0c5066b2ba5c27fb3fc991e3` |
| [fit-core] | `bench/mimic-bench/specs/sage16-fit-core.yaml` | `82a66335c20273be18813f72af26d7621d17f54d084c46501fb2ea702543b44a` |
| [fit-driver] | `bench/mimic-bench/specs/sage16-fit-driver.yaml` | `bf865362233d8734298eb313999b4074f1581c5054d6beba255577b42d2549e5` |
| [check-heldback] | `bench/mimic-bench/specs/sage16-check-heldback.yaml` | `b429ee2f8ba7e85cc21eee4e83e8a12f5bc9b5d3ccbea82130e2b2ee45c9ac05` |
| [carried] | `R/logs/carried-terms.json` | `ce229702c2f77d4e09776ebbff6bc409015cd0f8ac7c49e5bd2ccbfeec4a77eb` |
| [n6-survey] | `N/N6/output/N6/survey-scatter.log` | `dce10ab3e3b5392a39c2b0d4b81232b30f6c3419f0a666ea6a1c22d1fc8abed3` |
| [n6-cosmo-z1p25] | `N/N6/output/N6/cosmo-z1p25.log` | `4a0981de61dddace32c065840bf060c2c35e3926edcd3e54ecb9ada0560267da` |
| [n6-cosmo-z2p25] | `N/N6/output/N6/cosmo-z2p25.log` | `067b525c55b6710480eb6fa98e5efc8ad3ab1692786fc5b245549dd4b74c5601` |
| [n6-fit-z1p25] | `N/N6/output/N6/fit-z1p25.log` | `6a1e71a3d518ad7fb87eb65669577fed43f0c0876932cf08fb880a7b39ef4bf5` |
| [n6-fit-z2p25] | `N/N6/output/N6/fit-z2p25.log` | `3c8941cce1b4b13df45b1bb331d639f79925d45d5d7e194f7b8da58087d0487d` |
| [n6-sfrd] | `N/N6/output/N6/sfrd-scatter.log` | `2281978f6bc4464629535cbddc219cb9766397b22465f0b129d4d289f028db40` |
| [n7b-notes] | `D/NOTES.md` | `51a51b5d1b6e83cbaefe63c6c5f67d8b5f859b658081fd6454230b817932bafa` |
