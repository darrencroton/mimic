# sage16rate Model Package

**sage16rate** is a rate version of [`sage16`](../sage16/README.md), its parent, and a worked example of Mimic's rate mode. It is not a published model. Its run files carry the parameter values of `sage16`, which were chosen for that package's equations and are not fitted to this package's. One calibrated set exists, for the Millennium simulation, in `bench/calibrations/sage16rate-millennium-ss10.yaml` ([What It Does Not Claim](#what-it-does-not-claim)). Use it to learn how a galaxy formation model is written as rate laws, or as the start of a model of your own.

In a stepped model such as the parent, each process in turn moves a finite amount of gas in every time step. In the rate mode a process only says how fast gas flows, and Mimic's core follows all the flows together, with error control. [From a Stepped Model to a Rate Model](ADAPTING.md) takes one process from the first form to the second and shows how to add and check a law of your own. The rules a law must follow are in the Developer Guide's [Rate Callback Contract](../../docs/DEVELOPER-GUIDE.md#rate-callback-contract).

## What It Does

The package follows the same reservoirs as the parent (hot, cold and ejected gas, stars, black holes and intracluster stars, with their metals) through the same processes. The interval between two snapshots is cut into `SubSteps` equal substeps, and the run file lists what happens in seven phases:

| Phase | When | What runs |
|---|---|---|
| `pre_timestep` | Once per snapshot | [Reionisation](modules/sage16rate_reionization/README.md), [the infall budget](modules/sage16rate_prepare_infall_budget/README.md), [the disc radius](modules/sage16rate_set_disk_scale_radius/README.md) and [the merger clock](modules/sage16rate_initialise_merger_clock/README.md) |
| `heating_before_flows` | Every substep | [The heating radius](modules/sage16rate_remember_heating/README.md) of the radio mode, brought up to date for the laws |
| `flows`, the rate phase | Every substep | [Infall](modules/sage16rate_infall/README.md), [reincorporation](modules/sage16rate_reincorporation/README.md), [stripping](modules/sage16rate_stripping/README.md), [cooling with the radio mode](modules/sage16rate_cooling/README.md), [star formation with supernovae](modules/sage16rate_star_formation/README.md) and [the metal yield](modules/sage16rate_metal_yield/README.md) |
| `heating_after_flows` | Every substep | The heating radius again, from what the laws have made |
| `disk_instability` | Every substep | [Disc instability](modules/sage16rate_disk_instability/README.md), with the [quasar mode](modules/sage16rate_quasar_mode/README.md) and the [starburst](modules/sage16rate_starburst_feedback/README.md) it triggers |
| `satellite_mergers` | Every substep | [Mergers and disruption](modules/sage16rate_resolve_mergers_and_disruption/README.md), with the quasar mode and starbursts that mergers trigger |
| `post_timestep` | Once per snapshot | [The output rates](modules/sage16rate_record_rates/README.md) of star formation, supernova outflow, cooling and radio-mode heating, from the masses the laws moved |

What goes on through the interval is a rate law. What happens at a moment, an instability or a merger, is an event, as in the parent. The comment at the top of each rate module's source file states its law as an equation, with every symbol and its unit.

The run files let the core retry a step of the rate phase 200 times in a row (`max_rejections_per_step`), where Mimic's default is 30. When supernovae eject gas from a halo that has only begun to fill, the first step must be very short, and the core can need more than 30 retries to reach it.

The core checks conservation as the model runs. The six baryon reservoirs form the conserved total `baryons`, and their metals the total `metals`. A black hole keeps no record of metals, so those that fall into one leave the total, in the radio mode as in the quasar mode. In the rate phase each total must change by what comes in from outside or leaves it, to rounding, or the run stops. The core also sums the totals around the events, and stops if one changes undeclared. None of the events declares a change to `baryons`. Two declare one to `metals`: the quasar mode, because metals fall into the black hole, and the starbursts, because a burst makes new ones and because the disc instability that the module checks for after a minor merger can also feed the black hole. The check covers events in units, not one by one; [`ADAPTING.md`](ADAPTING.md#conservation) says what that leaves open.

## Build, Run and Plot

Run these from the repository root. The first line puts Mimic's Python environment, which `./scripts/first_run.sh` creates, on your path.

```bash
export PATH="$PWD/mimic_venv/bin:$PATH"
make MODEL=sage16rate SIMULATION=mini-millennium
./mimic models/sage16rate/input/sage16rate_mini-millennium.yaml
python plot/mimic-plot/mimic-plot.py --param-file=models/sage16rate/input/sage16rate_mini-millennium.yaml
```

The galaxies are written to `output/sage16rate-mini-millennium/` and the figures to `plots/` inside it.

A build serves one simulation, so build again for the Millennium simulation:

```bash
make MODEL=sage16rate SIMULATION=millennium
./mimic models/sage16rate/input/sage16rate_millennium.yaml
python plot/mimic-plot/mimic-plot.py --param-file=models/sage16rate/input/sage16rate_millennium.yaml
```

That run file reads the first 16 of the simulation's 512 tree files; to read all of them, set `last_file: 511` in a copy of it and run the copy. You need the Millennium trees in `simulations/millennium/snapshots`; see [that package's README](../../simulations/millennium/README.md).

To check the package after a change, build it for mini-Millennium again first, because `check-generated` compares with the last build:

```bash
make MODEL=sage16rate SIMULATION=mini-millennium
make MODEL=sage16rate SIMULATION=mini-millennium validate-modules lint-parameters check-generated
make MODEL=sage16rate SIMULATION=mini-millennium tests
make tests-bench
```

`make tests` does not run the tests of the [calibration bench](../../bench/mimic-bench/README.md). `make tests-bench` does, in about 7 minutes. For this package they check that `parameter_ranges.yaml` and the parameters of the Millennium run file agree, that the bench's calibration spec for the package loads, and that the files recorded by the calibrated set, `bench/calibrations/sage16rate-millennium-ss10.yaml`, are unchanged. Those that run Mimic need a build of `sage16` and skip without one.

The calibrated set records the SHA-256 of the Millennium run file and of `parameter_ranges.yaml`, so `make tests-bench` fails on it after a change to either. If you are turning this package into a model of your own, the set does not belong to it: take its file out. If the package stays this one, withdraw the set as [`bench/calibrations/README.md`](../../bench/calibrations/README.md) says.

The tests leave a test build behind, so build again before the next run.

## How It Differs from the Parent

**Rate laws.** The six modules of the rate phase act together through each substep, where the parent runs its modules one after another. The parent limits each amount to what the reservoir holds at that moment. No law here has such a cap, for one of these reasons:

- The flow fades as the reservoir empties: reincorporation, which is proportional to what is left, and cooling and the radio mode, which together never drain the hot gas faster than the halo's dynamical time.
- The flow stops before the reservoir is empty: star formation and the gas it reheats, which vanish as the cold gas falls to the critical mass.
- The demand is bounded by the function `limited_rate` ([`shared/`](shared/README.md)), which meets the demand for as long as the reservoir could go on meeting it for a chosen time, and then lets what is left drain on that time and no faster: the gas a shrinking halo loses, stripping, and ejection by supernovae. For ejection the time bounds each galaxy's share, so several galaxies of a group together can drain the central's hot gas faster.

A shrinking halo loses its ejected gas first and then its hot gas, as in the parent, except that the hot gas starts to go when the ejected gas can no longer meet the loss, not when it is all gone. With no other flow the ejected gas gives the whole loss only if it holds at least twice the loss at the start of the interval; with ejected gas equal to the loss, and enough hot gas, the hot gas supplies 37% of it (`exp(-1)`).

New metals have no reservoir to empty. The law limits them to what metal-free gas can carry.

**Free fall sets in without a jump.** The parent's cooling rate doubles suddenly when the cooling radius passes the virial radius. Here it makes the same rise between 1 and 1.1 virial radii, so that the law is continuous; outside that range the two rates are the same.

**The radio mode follows the published heating.** Both packages keep a heating radius that only grows and holds the cooling back. By default the parent measures the heating against the cooling that this radius has already reduced, and the black hole stops accreting when the radius reaches the cooling radius. Here the heating is measured against the full cooling, as in equations 16 to 20 of Croton et al. (2016), and the black hole goes on accreting while the radius holds the cooling back. The parent does the same with its option `PublishedRadioHeating` 1.

**Three corrections to the events:**

- A disrupted satellite's black hole goes to the galaxy that receives the rest of the satellite. In the parent its mass vanishes.
- An orphan whose target galaxy has itself been consumed goes to the group's central, which is never consumed. The parent can add it to the consumed galaxy, where it is lost.
- A starburst's new metals go only where metal-free gas can carry them. The parent can add them to hot gas that the same burst has just removed.

**Double precision.** The mass reservoirs and their metals are `double`, where the parent's are `float`.

**One parameter fewer.** `AGNrecipe` is gone. The parent uses it to choose between three recipes for radio-mode accretion, or to turn off black hole growth and feedback in both modes. This package has the Bondi recipe, which the parent's run files select, and the quasar mode acts wherever its module is listed.

**Three values are refused** that the parent accepts, each because a law divides by it or by what it leaves: `ReIncorporationFactor: 0`, `RecycleFraction: 1` and `StarFormingDiskFactor: 0`.

Each module's README lists its own differences in full.

**What they amount to.** The table gives masses summed over all galaxies of mini-Millennium at z = 0, each as a ratio to the parent's. Both packages ran from their shipped run files, at 10 substeps, and the parent a second time with `PublishedRadioHeating: 1` added to its parameters.

| Mass | Ratio to the parent as shipped | Ratio to the parent with `PublishedRadioHeating` 1 |
|---|---|---|
| Stars | 1.29 | 0.89 |
| Cold gas | 1.34 | 0.97 |
| Hot gas | 0.88 | 1.06 |
| Black holes | 2.03 | 1.37 |

Nothing was tuned to bring the two together. Each ratio is the effect of all the differences that remain between the two runs at once, and these runs do not say which of them causes it.

## What the Package Contains

- `model_properties.yaml`: the galaxy properties, with the `reservoir:` entries that tell the core what is conserved
- `input/`: run files for mini-Millennium, for Millennium, and for mini-Millennium in horizontal form, the same trees stored snapshot by snapshot (build with `SIMULATION=mini-millennium-horizontal`)
- `modules/`: the sixteen modules of the table above, each with its source, `module_info.yaml`, README and tests; `modules/_tests/` holds the tests of the model as a whole
- [`shared/`](shared/README.md): functions and constants that several modules use
- `parameter_ranges.yaml`: a range for each parameter, for Mimic's [calibration bench](../../bench/mimic-bench/README.md)
- `plots/`: the figures are those of `sage16`, named in `plots/figures.yaml`; the profiles inherit `sage16`'s, and the tests check that this package writes every field the figures need
- [`ADAPTING.md`](ADAPTING.md): the guide to writing and checking rate laws

[`kept_from_parent.yaml`](kept_from_parent.yaml) lists the files that are still `sage16`'s, unchanged but for the package's name, and the test `tests/integration/test_kept_from_parent.py` checks that each still matches. When it fails, apply the change to both files, or remove the pair from the list because the two now differ on purpose.

The scientific scope, the parameters and the papers to cite are those of the parent; see [its README](../sage16/README.md).

## What It Does Not Claim

- The shipped run files are not calibrated: their values are the parent's and are not fitted to this package's equations, and they give different masses here. Nothing is claimed about the agreement of their galaxies with observations.
- One calibrated set exists, in `bench/calibrations/sage16rate-millennium-ss10.yaml`. It was fitted to one statistic, the z = 0 stellar mass function of Baldry et al. (2008), on Millennium tree files 0 to 7 at 10 substeps. Its best run fails three of the four statistics held back from the fit, so no agreement with those is claimed; the file's header gives them and the set's other limits. To use it, copy its `parameters` into `modules.parameters` of a copy of `input/sage16rate_millennium.yaml`, and in that copy set `first_file: 0`, `last_file: 7` and `SubSteps: 10`, the box and step count the set belongs to, and an `output_directory` of its own. Do not edit the shipped run file.
- That a run conserves mass says that the bookkeeping is right, not that the physics is.
- How the results depend on `SubSteps` and how long a run takes are not stated here. `ADAPTING.md` shows how to look at the first for the quantity you care about.
