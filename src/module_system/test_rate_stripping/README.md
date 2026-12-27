# `test_rate_stripping`

**WARNING: This module is for TESTING INFRASTRUCTURE ONLY. DO NOT USE IN PRODUCTION RUNS.**

One of the four `process_rates` modules of the model-neutral rate fixture, with [`test_rate_supply`](../test_rate_supply/README.md), [`test_rate_formation`](../test_rate_formation/README.md) and [`test_rate_feedback`](../test_rate_feedback/README.md); the fixture's state is described in `test_rate_supply`'s README. This module strips a satellite's hot reservoir onto the FoF central's hot reservoir, ejects cold out of every row through a sink, and lets each satellite drain the central's hot reservoir into the central's cold one. The first and the last are the fixture's only transfers that end on another record than the evaluated row's.

## Transfers and Laws

The law returns one coefficient per transfer, in declaration order (the slots `TEST_RATE_STRIPPING_TRANSFER_*` in the generated `rate_contracts.h`). Rates are in Mimic internal units; `Type` is the row's halo field.

| Slot | Transfer | Kind | Coefficient |
|---|---|---|---|
| 0 | `stripping`: `RateFixtureHot` to `RateFixtureHot`, `to_record: central` | Internal (specific rate) | `TestRateStrippingRate` when `Type != 0`, else 0 |
| 1 | `ejection`: `RateFixtureCold` to `external` | Sink (specific rate) | `TestRateStrippingEjectionRate` |
| 2 | `central_drain`: `RateFixtureHot` to `RateFixtureCold`, `from_record: central`, `to_record: central` | Internal (specific rate, on the central's hot reservoir) | `TestRateStrippingCentralDrainRate * Hot / (Hot + Cold)` of the evaluated row when `Type != 0` and `Hot + Cold > 0`, else 0 |

`to_record: central` puts the recipient on the FoF central's record. On the central itself the transfer would move hot onto its own hot reservoir and contribute nothing, and the law returns 0 there. A transfer whose two ends are one reservoir is legal only in this form, `from_record: self` (the default) with `to_record: central`; with both ends on one record the metadata is refused.

`from_record: central` takes the transfer out of the FoF central's record. The law is evaluated on every row, as every law is, and what it returns on a satellite is a specific rate on the central's hot reservoir, over the central's time interval, so the central drains at the sum of its satellites' coefficients. The coefficient depends on the evaluated satellite's own trial state (the hot fraction of its gas), so the satellites' contributions differ. The law reads no other record: the module does not declare `reads_central`. The transfer stays on the central (`to_record: central`), because a transfer from the central to the evaluated row is refused.

## Parameters

All three are required under `modules.parameters` whenever the module is configured; `init()` refuses a missing or invalid value.

| Parameter | Meaning | Accepted values |
|---|---|---|
| `TestRateStrippingRate` | Specific rate at which a satellite's hot reservoir moves onto the central's | Finite, `>= 0` |
| `TestRateStrippingEjectionRate` | Specific rate at which cold leaves the row | Finite, `>= 0` |
| `TestRateStrippingCentralDrainRate` | Largest specific rate at which one satellite drains the central's hot reservoir into its cold one; 0 in the committed run file, set by `tests/manual/run_rate_battery.py` | Finite, `>= 0` |

## Build Membership

Like the other `src/module_system/test_*` fixtures, it is compiled and registered only in test builds: the `Makefile` adds its source to the `TEST_BUILD=yes` executable, and the generated `tests/generated/module_sources.txt` adds it to the unit-test runner. Production registration and the production executable exclude it. Test builds dispatch the rate mode: the law runs in the rate phase through the core integrator, and unit tests also call it directly.

## Tests

- `tests/unit/test_rate_transfer_tables.c` — the generated transfer table and the law against a table of hand-built rows.
- `tests/integration/test_rate_metadata.py` — the `rates:` rules shared by the generator and the validator.

## Production Use

Do not use this module in production parameter files, scientific runs, or benchmarks.
