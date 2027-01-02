# From a Stepped Model to a Rate Model

This guide shows how a process written as an update per time step becomes a rate law. It takes one process, reincorporation, from [`sage16`](../sage16/README.md), the parent, to [`sage16rate`](README.md), this package, and then tells you how to add a law of your own and how to check it. It is for someone who knows galaxy formation and some C, and has built Mimic once.

## Before You Start

Run every command from the repository root, with Mimic's Python environment first on `PATH` (`./scripts/first_run.sh` creates it). All paths are from the root too.

This guide names `sage16rate` throughout. For `sage26rate`, or a package made from either, its name takes the place of `sage16rate` in every path, command and script; [`sage26rate`'s README](../sage26rate/README.md#adding-a-rate-law) says what differs there.

```bash
export PATH="$PWD/mimic_venv/bin:$PATH"
make MODEL=sage16rate SIMULATION=mini-millennium
```

`make` generates C code from the YAML files before it compiles, so after any change to a property, a module or its metadata you run the same line again.

## What Changes

Mimic follows a galaxy from one snapshot to the next. That interval, `dT` in the code, is cut into `SubSteps` equal **substeps**. In the parent, each module in turn takes a finite amount of gas from one place and puts it in another, once per substep. Two things follow. The module that runs first sees the gas before the others do, and a module may ask for more gas than there is, so each needs a **cap**: `min(asked, available)`.

In a rate model a module moves nothing. It says how fast gas flows, and Mimic's core adds up the flows of all such modules and follows them together through the substep, in as many small steps as the accuracy asks for. The words you need are these:

- A **reservoir** is a galaxy property that holds mass, such as `HotGas`. The reservoirs whose sum should be conserved belong to a **conserved total**; this package has two, `baryons` and `metals`.
- A **tracer** is mass that is part of a reservoir and moves with it. `MetalsHotGas` is a tracer of `HotGas`.
- A **transfer** is a flow from one reservoir to another, or to or from the outside, which is called `external`.
- A **rate law** is the C function that works out one number per transfer, its **coefficient**. For a flow out of a reservoir the coefficient is a **specific rate**: the fraction of what the reservoir holds that leaves per unit time.
- The **rate phase** is the part of the run file that lists the rate modules. It runs once per substep.
- An **event** happens at a moment, such as a merger. It stays an ordinary module, which changes the galaxy directly.
- Haloes come in friends-of-friends groups. The **central** is the group's main galaxy (`Type` 0). A `Type` 1 satellite still has a subhalo, and a `Type` 2, an orphan, has lost it.

## One Process, Step by Step

Supernovae throw gas out of a halo. A halo with a virial velocity above a critical value takes it back, on its dynamical time. The parent does that in each substep of length `dt_obj`. From `models/sage16/modules/sage_reincorporation/sage_reincorporation.c`:

```c
  // Calculate reincorporation rate: (Vvir/Vcrit - 1) * M_eject / (Rvir/Vvir) * dt
  double reincorporated = (Vvir / Vcrit - 1.0) * gal->EjectedGas / (Rvir / Vvir) * dt_obj;
```

After that come the cap, the metals and the update of four reservoirs:

```c
  if (reincorporated > gal->EjectedGas) {
    reincorporated = gal->EjectedGas;
  }

  const double metallicity = mimic_get_metallicity(gal->EjectedGas, gal->MetalsEjectedGas);

  gal->EjectedGas -= reincorporated;
  gal->MetalsEjectedGas -= metallicity * reincorporated;
  gal->HotGas += reincorporated;
  gal->MetalsHotGas += metallicity * reincorporated;
```

The physics is one line: gas leaves `EjectedGas` for `HotGas` at the specific rate `(Vvir / Vcrit - 1) / (Rvir / Vvir)`. The rest is bookkeeping, which the core now does.

### 1. Declare the reservoirs

The core must know which properties hold mass. In the property file each gets a `reservoir:` entry and the type `double`. From `models/sage16rate/model_properties.yaml`:

```yaml
  - name: EjectedGas
    type: double
    reservoir: {kind: reservoir, total: baryons}
```

Its metals are a tracer, so they name the reservoir they are part of:

```yaml
  - name: MetalsEjectedGas
    type: double
    reservoir: {kind: tracer, total: metals, parent: EjectedGas}
```

`HotGas` and `MetalsHotGas` are declared in the same way. From here on the metals take care of themselves: whatever fraction of the gas moves, the same fraction of its metals moves with it. If the reservoir they move into has no tracer, they leave the total `metals`. That happens to the metals of gas that falls into a black hole.

### 2. Declare the transfer

The module's metadata says what flows where. From `models/sage16rate/modules/sage16rate_reincorporation/module_info.yaml`:

```yaml
  supported_processing_modes: [process_rates]

  # One coefficient per transfer, in this order
  rates:
    transfers:
      - name: reincorporation   # internal: specific rate
        from: EjectedGas
        to: HotGas
```

What the coefficient means depends on the two ends:

| Transfer | Kind | Coefficient |
|---|---|---|
| Reservoir to reservoir | Internal | Specific rate, per time |
| Reservoir to `external` | Sink | Specific rate, per time |
| `external` to reservoir or tracer | Source | Mass per time |
| The same, with `slaved_to: <module>.<transfer>` | Slaved source: it runs in step with a transfer of another conserved total, as new metals do with new stars | Mass per unit of mass that the other transfer moves |

Both ends are on the galaxy whose law is evaluated, unless the entry says otherwise. `to_record: central` puts the receiving end on the group's central; stripping uses it, below. A flow between two reservoirs of the central that any galaxy of the group can drive needs `from_record: central` and `to_record: central` together, as the transfer `ejection` of `sage16rate_star_formation` has. A flow from the central to another galaxy is refused.

### 3. Write the law

The function stores the coefficient of each transfer in the array `coefficients`. From `models/sage16rate/modules/sage16rate_reincorporation/sage16rate_reincorporation.c`:

```c
int sage16rate_reincorporation_rates(const struct RateContext *ctx, const struct Halo *halo,
                                     double *coefficients) {
  (void)ctx;
  const double Vcrit = WIND_VCRIT * REINCORPORATION_FACTOR;

  /* Only the FoF central holds ejected gas that can return. */
  if (halo->Type != 0 || halo->Vvir <= Vcrit || halo->Rvir <= 0.0) {
    return 0;
  }

  const double t_dyn = halo->Rvir / halo->Vvir;
  coefficients[SAGE16RATE_REINCORPORATION_TRANSFER_REINCORPORATION] =
      (halo->Vvir / Vcrit - 1.0) / t_dyn;
  return 0;
}
```

The index is a constant that `make` writes for you, `<MODULE>_TRANSFER_<TRANSFER>` in capitals. The array holds zeros when the function is called, so leaving early means "no flow". The function's own return value is not a rate: `0` means "no error", and anything else stops the run. If you wrote `return rate;`, C would cut a rate below 1 to 0, and the core would read "no error, no flow". There is no `dt` and no metallicity, and `EjectedGas` does not appear, because the core multiplies the coefficient by what the reservoir holds.

The core calls the function many times, for galaxies whose reservoirs hold trial values, and may throw a trial away. So a law must be **pure**: the answer depends only on what it is given, and it changes nothing. Every number it stores must be finite and not negative.

### 4. Put it in the rate phase

From `models/sage16rate/input/sage16rate_mini-millennium.yaml`:

```yaml
    # The rate phase: these laws are integrated together, so their order here does not matter
    flows:
      - sage16rate_infall:                    process_rates
      - sage16rate_reincorporation:           process_rates
      - sage16rate_stripping:                 process_rates
      - sage16rate_cooling:                   process_rates   # with the radio mode
      - sage16rate_star_formation:            process_rates   # with supernova feedback
      - sage16rate_metal_yield:               process_rates
```

A run has one rate phase, and every module in it uses `process_rates`. Its name is yours to choose. Integration settings are optional; the [User Guide](../../docs/USER-GUIDE.md#run-file-structure) lists them. The shipped run files set one:

```yaml
  rate_integration:
    max_rejections_per_step: 200
```

It is the number of times in a row the core may retry a step with a shorter one before the run stops with the cause `rejection_budget`; the default is 30. In a reservoir that is new or has just been emptied, that failure need not mean that a law is wrong. If gas flows in while a law asks for some of it, the flow out starts at zero and reaches the demand only once the reservoir holds enough. The core must find a step shorter than the time that takes, and a retry may shorten the step by only a tenth. The file `rate_failure_task0.txt` in the output directory shows such a case: `tau`, the time in the substep, is 0, and so is the `state` of the reservoir that the named transfer empties. The remedy to try first is a larger `max_rejections_per_step`. If the run still stops, look for a fault in the law.

## What Became of the Cap

In reincorporation the cap is gone and nothing replaces it. The flow is proportional to the ejected gas, so it weakens as the gas runs out: left alone, the reservoir falls exponentially and never goes below zero.

Other processes make a demand that does not vanish as the reservoir empties. In stripping, a satellite that holds more baryons than its halo's share should lose the excess `E` over the interval `dT`, a demand of `E / dT`, even if its hot gas is less than that. Divided by the hot gas, such a demand gives a specific rate that grows without limit as the gas runs out, and the run would stop with an error. The function `limited_rate` bounds it. From `models/sage16rate/shared/limited_rate.h`:

```c
static inline double limited_rate(double demand, double content, double time) {
  if (demand <= 0.0) {
    return 0.0;
  }
  if (demand * time >= content) {
    return 1.0 / time;
  }
  return demand / content;
}
```

While the reservoir holds more than `demand * time`, the flow is the demand. Below that the specific rate stays at `1 / time`, so what is left drains on that time. The two meet without a jump. The choice of `time` matters: a steady demand on a reservoir that nothing refills is met in full over that time only if the reservoir held at least twice what is asked for. The demand of stripping is not steady: it shrinks as the excess leaves. Ejection by supernovae takes a physical time, that of the wind to cross the central's halo. Stripping and the loss of a shrinking halo take the interval `dT`, inherited from the parent's per-snapshot budgets and not a physical time, so what they move depends on the spacing of the snapshots; in a model of your own, put a physical time there. The stripping law ends like this, from `models/sage16rate/modules/sage16rate_stripping/sage16rate_stripping.c`:

```c
  coefficients[SAGE16RATE_STRIPPING_TRANSFER_STRIPPING] =
      limited_rate(fmax(0.0, excess) / dT, galaxy->HotGas, dT);
```

Its transfer goes from the satellite's hot gas to the central's. From `models/sage16rate/modules/sage16rate_stripping/module_info.yaml`:

```yaml
      - name: stripping   # internal, onto the central's record: specific rate
        from: HotGas
        to: HotGas
        to_record: central
```

The parent strips `E / N` in each of `N` substeps and works `E` out afresh each time, so what it strips in an interval depends on `N`. In the law `N` does not appear.

## What Stays an Event

A law describes a flow that goes on through the interval. Some things happen at once, and forcing them into a rate would mean inventing a time for them. The quasar mode is one. When two galaxies merge, the black hole swallows part of the cold gas. If the energy that releases is more than the cold gas is bound with, all of the cold gas leaves together. From `models/sage16rate/shared/sage_agn_physics.h`:

```c
  if (quasar_energy > cold_gas_energy) {
    gal->EjectedGas += gal->ColdGas;
    gal->MetalsEjectedGas += gal->MetalsColdGas;
    gal->ColdGas = 0.0;
    gal->MetalsColdGas = 0.0;
  }
```

This is a jump set off by a merger or a disc instability, so `sage16rate_quasar_mode` is an ordinary module in a phase after the rate phase. The rate phase of the next substep starts from what it left. Two rules bind an event in a run with a rate phase:

- It declares each conserved total it changes. Moving gas between reservoirs changes no total. Here the gas that falls into the black hole stays in `baryons`, but its metals leave `metals`, since a black hole has no metal tracer. From `models/sage16rate/modules/sage16rate_quasar_mode/module_info.yaml`:

```yaml
  # A black hole has no metal tracer: the metals that fall in with the gas leave the total
  changes_totals: [metals]
```

- It leaves no reservoir or tracer negative, not even by rounding, which `x -= f * x` can do. The next substep would refuse it and end the run. `mimic_remove_gas` in `models/sage16rate/shared/metallicity.h` takes gas out with its metals and leaves zero instead.

## How a Law Can Remember

Some processes depend on the past. In the radio mode the black hole keeps the gas inside a radius hot, and that gas stays hot when the black hole later heats less. So the galaxy needs the largest radius it has ever reached. A law cannot keep that number: it is pure, it writes nothing, and the core calls it at trial states that may be thrown away.

The work is divided instead. A **held property** carries the memory, the law reads it, and a discrete module brings it up to date before and after the rate phase of each substep. The property is an ordinary galaxy property, without a `reservoir:` entry. From `models/sage16rate/model_properties.yaml`, some of its lines left out:

```yaml
  - name: Rheat
    type: double
    units: Mpc/h
    output: false
    init_source: default
    init_value: 0.0
```

It has no `init_repeat: true`, which would set it back to 0 at every snapshot, so the galaxy carries it through its life. When two galaxies merge, the galaxy that remains keeps its own value. If yours should be combined, the module that resolves mergers must do it.

The law works out `s`, the radius that the heating of the moment supports, and lets the larger of the two hold the cooling back. While the core integrates a substep, `Rheat` stays at the value it had at the start. From `models/sage16rate/modules/sage16rate_cooling/sage16rate_cooling.c`:

```c
  const double s = rcool * (b * A / C);
  const double cooling =
      Rheat > s ? c * fmax(0.0, 1.0 - Rheat / rcool) : fmax(0.0, c - b * A / hot);
```

The module takes `s` from the same function as the law, so the two cannot disagree, and it sees the galaxy as it is and not a trial state. The function, `sage16rate_cooling_law`, belongs to the cooling module, which declares it in `sage16rate_cooling.h`, so here one module calls another's function. The Developer Guide's rule on [module communication](../../docs/DEVELOPER-GUIDE.md#module-communication) is that modules should not: a function that two modules need belongs in a header in `models/sage16rate/shared/`, and that is where to put one of yours. From `models/sage16rate/modules/sage16rate_remember_heating/sage16rate_remember_heating.c`:

```c
  const double s = sage16rate_cooling_law(&halos[0], ctx->params).heating_radius;
  galaxy->Rheat = fmax(galaxy->Rheat, s);
```

It runs in a phase of its own on either side of the rate phase. From `models/sage16rate/input/sage16rate_mini-millennium.yaml`, the first entry:

```yaml
    heating_before_flows:
      - sage16rate_remember_heating:          process_by_galaxy
```

and the second:

```yaml
    heating_after_flows:
      - sage16rate_remember_heating:          process_by_galaxy
```

The first catches what a new snapshot's halo and the events of the substep before have changed, the second what the laws have made, before an event changes it. Without them the law would run and give wrong galaxies in silence. So the law refuses at start-up a run without the module, and the module any other place for its entries.

A memory of this kind has a price: a peak of `s` inside a substep can be missed. The error vanishes as substeps get shorter, so look at `SubSteps` ([Convergence](#convergence)) when a law of yours remembers.

## Adding a Law of Your Own

Before you change anything, run the shipped file and keep what it writes. Step 9 compares the galaxies of your law with these, and the next run would overwrite them. If `output/before` exists already, choose another name.

```bash
make MODEL=sage16rate SIMULATION=mini-millennium
./mimic models/sage16rate/input/sage16rate_mini-millennium.yaml
mv output/sage16rate-mini-millennium output/before
```

1. **Write the equation first**: the donor, the recipient and the specific rate, with units. Velocities are in km/s, lengths in Mpc/h, masses in 1e10 Msun/h, and time in (Mpc/h) / (km/s), so `Rvir / Vvir` and `dT` are already in the unit of time. One unit is about 978 Gyr/h: the dynamical time `Rvir / Vvir` of a halo at z = 0 is 0.001, about 1 Gyr/h, and a flow on that time has a specific rate of 1000. If the process happens at a moment, write an event instead.

   Not every halo quantity is of the present snapshot, the one the interval ends at:

   | Property | `Type` 0 and 1 | `Type` 2 |
   |---|---|---|
   | `Mvir` | Of the present snapshot | 0 |
   | `Rvir`, `Vvir` | Of the present snapshot if `Mvir` is larger than at the snapshot before, or the galaxy is new; otherwise kept from the last snapshot at which that was so | Kept from when the galaxy last had a subhalo |

   So a law that reads `Rvir / Vvir` on a halo that is losing mass gets that of an earlier time, on a central as on a satellite. The output does not show this: for `Type` 0 and 1 it gives the `Rvir` and `Vvir` of the present snapshot.

   `DiskScaleRadius`, a property of the galaxy, is worked out again at each snapshot for `Type` 0 only, from the halo's present spin and from `Rvir` and `Vvir` as they then stand. `Type` 1 and 2 keep the value they had.
2. **Check the reservoirs** in `models/sage16rate/model_properties.yaml`. A new one needs `type: double` and a `reservoir:` entry, and so do its metals.
3. **Make the module's directory**, `models/sage16rate/modules/<name>/`, with `<name>.c`, `module_info.yaml` and a `README.md`. The easiest start is a copy of `models/sage16rate/modules/sage16rate_reincorporation/` without its `_tests/`. The directory, the `.c` file, `name:` in `module_info.yaml` and the three functions `<name>_init`, `<name>_rates` and `<name>_cleanup` must all carry the same name.
4. **Edit `module_info.yaml`**: the name, the transfers, and under `dependencies:` every property the law reads or moves and every parameter it loads. Set `unit: []` under `tests:` until you have a test. Add `reads_central: true` under `rates:` if the law reads the central's halo or gas, which it then finds in `ctx->central`. No output counts what a new transfer moved unless you declare an observer of it, a property that the core adds the amount to, and write that property out (`output: true`). The [Rate Callback Contract](../../docs/DEVELOPER-GUIDE.md#rate-callback-contract) explains observers.
5. **Write the law.** It reads the halo as `halo->Vvir` and the galaxy's reservoirs as `halo->galaxy->ColdGas`, and it is called for every galaxy of the group, so return early for the types it does not apply to. The index of each coefficient carries the new names, `<MODULE>_TRANSFER_<TRANSFER>`. Leave with `return 0`, storing nothing, wherever something you divide by is not positive. `dT` is one such thing: a galaxy at the first snapshot has no interval behind it. If the flow does not vanish as its donor empties, use `limited_rate` (`#include "shared/limited_rate.h"`). If it depends on the past, see [How a Law Can Remember](#how-a-law-can-remember).
6. **Load each parameter** in `<name>_init` with a range check, as the reincorporation module does. The package ships three run files in `models/sage16rate/input/`, for mini-Millennium, for Millennium and for mini-Millennium in horizontal form. Give the parameter a value under `modules.parameters` in each of them. There are no defaults, and a run file may not set a parameter that no module reads.

   The parameter also needs an entry in `models/sage16rate/parameter_ranges.yaml`, whose first lines say what an entry holds. Mimic's calibration bench reads that file against the Millennium run file. Its spec of this package has no switches, so it refuses a parameter of that run file that has no entry, as it refuses an entry whose parameter the run file does not set. The name of an entry with `searched: false` must also go into the `held` parameters of `sage16rate` in `bench/mimic-bench/tests/test_rate_specs.py`, in the order of `parameter_ranges.yaml`. `make tests-bench` checks all this, and `make tests` does not include it. An entry with `searched: true` also changes the count of searched parameters in the table of shipped specs in the [bench's README](../../bench/mimic-bench/README.md#the-calibration-spec); no test checks that count, so update it.

   The package's calibrated set, `bench/calibrations/sage16rate-millennium-ss10.yaml`, records the SHA-256 of the Millennium run file and of `parameter_ranges.yaml`, so after this step `make tests-bench` fails on it. If you are turning this package into a model of your own, the set does not belong to it: take its file out. If the package stays this one, withdraw the set as [`bench/calibrations/README.md`](../../bench/calibrations/README.md) says. Either way, the package's README and other documents still name the set: search the repository for the file's name, and correct what they say.

   If the parameter multiplies the coefficient, as an efficiency does, let 0 switch the law off. `LOAD_AND_VALIDATE_RANGE_INCLUSIVE` accepts the lower end of the range; the `LOAD_AND_VALIDATE_RANGE_EXCLUSIVE` of the reincorporation module refuses it. A run at 0 gives the galaxies of a run without the module, to the last bit, if the module does not change which galaxies the core integrates together. In this package it cannot: stripping moves gas to the central, so each group is integrated as one already. In a package where no law reads the central or moves its gas, each galaxy is integrated alone. A first law that does so joins the group, even at 0, and the galaxies can then change within the tolerance (*The integration domain* in the [Rate Callback Contract](../../docs/DEVELOPER-GUIDE.md#rate-callback-contract)). One rare difference remains: the rounding error that the core allows the metals in a step grows with the number of transfers, zero or not, so a step refused in one run can pass in the other. So check with the script in [What a Law Changes](#what-a-law-changes) that the two runs are identical. For the run at 0, copy the shipped run file and, in the copy, set the parameter to 0 and `output_directory` to a directory of its own; it then reads the same tree files as `output/before`, the run without the module.
7. **Add the module to `flows`** in each of the three run files, in any position, as `process_rates`. This changes the Millennium run file, so even a law with no parameter makes `make tests-bench` fail on the calibrated set; step 6 says what to do.
8. **Check the metadata, build and run:**

```bash
make MODEL=sage16rate SIMULATION=mini-millennium validate-modules lint-parameters
make MODEL=sage16rate SIMULATION=mini-millennium
./mimic models/sage16rate/input/sage16rate_mini-millennium.yaml
```

9. **Run the checks below** in the order they are printed, and again from the first one whenever you change a law: the later ones compare with the run that the first one makes. They use copies of the shipped run file, so after a change to that file run `make_runs.py` again as well. They pass whether or not your law does anything, so also compare the galaxies with the ones you kept, with the script in [What a Law Changes](#what-a-law-changes).
10. **Add a unit test** that compares the coefficient with values worked out by hand; `models/sage16rate/modules/sage16rate_reincorporation/_tests/` holds one to copy. Name it under `tests:` in `module_info.yaml`, as that module does. This runs one test alone; put the name of yours in its place:

    ```bash
    MODEL=sage16rate SIMULATION=mini-millennium tests/unit/run_tests.sh test_unit_sage16rate_reincorporation
    ```

    Without the two variables the script takes the default package, `sage16`, and reports `test file not found`.

    If the law reads the central, set `central` in the `struct RateContext` that you pass to it. If it moves gas to or from the central, a direct call cannot show that what leaves one galaxy arrives in the other. `models/sage16rate/modules/_tests/rate_group_fixture.h` takes a group that you build by hand through the pipeline, and the comment at its top shows how. The test of `sage16rate_star_formation` does both.
11. **Bring the rest of the package up to date, and check it.** These places count or list the modules:
    - [`README.md`](README.md) lists them in its table of phases, and counts the six rate modules under *How It Differs from the Parent* and all sixteen modules under *What the Package Contains*.
    - `models/sage16rate/modules/_tests/test_integration_sage16rate_rate_model.py` expects six rate modules in an assertion, and says six in two comments.
    - `models/sage16rate/modules/_tests/test_unit_sage16rate_rate_phase.c` runs the six laws together on one group. Add yours if it should be among them.

    Masses measured from the shipped run file, such as the ratios to the parent in [this package's README](README.md#how-it-differs-from-the-parent) and in [`sage26rate`'s](../sage26rate/README.md#what-they-amount-to), are out of date once a law is on in that file. Measure them again, or say without which law they were measured.

    The commands that check the whole package are in the README, under [Build, Run and Plot](README.md#build-run-and-plot).

For a package of your own rather than a change to this one, see [Creating Physics Modules](../../docs/DEVELOPER-GUIDE.md#creating-physics-modules). The full rules for a law are in the [Rate Callback Contract](../../docs/DEVELOPER-GUIDE.md#rate-callback-contract).

## Checking a Rate Model

The checks compare runs that differ in one setting. This script writes their run files from the shipped one, so a law you added there is in all of them. They read one of the eight tree files, to keep the runs short.

```bash
mkdir -p output/checks
cat > output/checks/make_runs.py <<'EOF'
import copy
import yaml

with open("models/sage16rate/input/sage16rate_mini-millennium.yaml") as f:
    shipped = yaml.safe_load(f)
shipped["input"] = {"first_file": 0, "last_file": 0}


def write(name, substeps=None, reverse=False, check_purity=False, **integration):
    run = copy.deepcopy(shipped)
    run["output"]["output_directory"] = f"output/checks/{name}"
    if substeps:
        run["SubSteps"] = substeps
    if reverse:
        run["modules"]["phases"]["flows"].reverse()
    settings = run["modules"].get("rate_integration") or {}  # an empty section reads as None
    run["modules"]["rate_integration"] = {**settings, "check_purity": check_purity, **integration}
    with open(f"output/checks/{name}.yaml", "w") as f:
        yaml.safe_dump(run, f, sort_keys=False)


write("reference")
write("purity", check_purity=True)
write("reversed", reverse=True)
write("tolerance-3", relative_tolerance=1e-3, absolute_tolerance=1e-6)
write("tolerance-4", relative_tolerance=1e-4, absolute_tolerance=1e-7)
write("tolerance-5", relative_tolerance=1e-5, absolute_tolerance=1e-8)
write("tolerance-6", relative_tolerance=1e-6, absolute_tolerance=1e-9)
for n in (5, 10, 20, 40):
    write(f"substeps-{n}", substeps=n)
EOF
python output/checks/make_runs.py
```

This one compares the runs you name. For each it prints whether its galaxies are the same as the first run's to the last bit, in every property and output snapshot, and the summed mass of three reservoirs at the last snapshot with the change from the line above. It refuses a run that did not finish, or whose output is older than its run file or than `./mimic`, so that a run you have to repeat cannot be compared by mistake.

```bash
cat > output/checks/compare.py <<'EOF'
import os
import sys

import h5py

FIELDS = ("StellarMass", "ColdGas", "BlackHoleMass")
for name in sys.argv[1:]:
    run = f"output/checks/{name}"
    last_written = f"{run}/model.hdf5"
    before = (f"{run}.yaml", "mimic", f"{run}/model_000.hdf5")
    if (
        not os.path.exists(last_written)
        or not os.path.exists(f"{run}.log")
        or "Mimic completed successfully" not in open(f"{run}.log").read()
        or any(os.path.getmtime(p) > os.path.getmtime(last_written) for p in before)
    ):
        sys.exit(f"{name}: no finished output newer than its run file and ./mimic; run it again")

first = above = None
for name in sys.argv[1:]:
    with h5py.File(f"output/checks/{name}/model_000.hdf5") as f:
        tables = {s: f[s]["Galaxies"][:] for s in sorted(f) if s.startswith("Snap")}
    data = {(s, p): t[p].tobytes() for s, t in tables.items() for p in t.dtype.names}
    first = first or data
    last = tables[max(tables)]
    sums = [float(last[p].sum(dtype="f8")) for p in FIELDS]
    line = f"{name:12s} {'identical' if data == first else 'differs':9s}"
    for i, p in enumerate(FIELDS):
        change = f"{sums[i] / above[i] - 1:+.1e}" if above else ""
        line += f"  {p} {sums[i]:.6g} {change:8s}"
    print(line)
    above = sums
EOF
```

### Conservation

The core keeps a **ledger**. In the rate phase each conserved total must change by what came in from outside less what went out, to rounding, or the run stops. The core also sums the totals around the events, and stops if a total changed that no module there declares. A run that finishes has passed both checks.

The second check does not look at each module alone. It works in **units**. In the phases that work group by group, the run file lists a module that is not a rate module in one of three ways: `process_full_halo` hands it the whole group at once, `process_by_galaxy` one galaxy at a time, and `process_per_event` calls it when a full-halo module of the same phase emits an event, such as a merger. (A run that goes through the box snapshot by snapshot can also have `process_snapshot` modules, in `post_snapshot`, which the ledger does not cover.) One unit is a full-halo module with every per-event module set up to listen to it; another is all the by-galaxy modules of a phase together. A declaration by one module covers its whole unit, even when no event is emitted. The three modules of `disk_instability` are all `process_by_galaxy`, and the quasar mode and the starburst declare `metals`, so metals lost by the instability itself would pass unseen. To check one module, give it a unit test that sums the totals before and after.

Run it, and read what was recorded:

```bash
./mimic output/checks/reference.yaml > output/checks/reference.log && echo passed &&
python - <<'EOF'
import h5py

with h5py.File("output/checks/reference/model.hdf5") as f:
    rates = f["RunProperties/RateIntegration"]
    print("substeps integrated, over all groups:", rates["StepTotals"][0]["segments"])
    for row in rates["DeclaredDiscreteChanges"][:]:
        print(row["total"].decode(), "changed in", row["count"], "event units")
    for t in f["RunProperties/RateTransfers"][:]:
        if b"external" in (t["from"], t["to"]):
            print(*(t[k].decode() for k in ("module", "transfer", "from", "to")))
EOF
```

A pass prints `passed`, a number of substeps above zero, and `baryons changed in 0 event units`. The count is of units in which a declared total changed by more than rounding. For `metals` it is not zero, because of the quasar mode and the starbursts. The last lines list every transfer declared to or from `external`. Gas should enter and leave there only through infall, and new metals enter through the yield; if a law of yours is listed, it creates or destroys mass, and you should have meant it to. The list leaves out metals that move into a reservoir without a tracer. In this package the radio mode does that: its transfer `accretion` takes hot gas to the black hole, and the metals of that gas leave `metals`. A failure ends the run with a message that starts `Rate segment failed: cause ledger` or `Undeclared change to conserved total`.

The ledger checks the bookkeeping, not the physics: a law that is wrong by a factor of ten conserves mass too.

### Purity

With `check_purity: true` the core repeats the first evaluation of the laws in each substep, with the same values and in the opposite order, and stops if an answer changed or a law wrote to the galaxy it was given.

```bash
./mimic output/checks/purity.yaml > output/checks/purity.log && echo passed &&
python output/checks/compare.py reference purity
```

A pass prints `passed`, and `identical` on the line of `purity`. A failure ends the run with `Rate law is impure`, naming the module and the transfer. The probe is there to catch a law that remembers its last call or that writes. It does not repeat the later evaluations of a substep, at the trial values, so a pass cannot show that a law is pure there. Nor can it find every law that reads something it was not given.

### Order

The rate modules must give the same answer in any order.

```bash
./mimic output/checks/reversed.yaml > output/checks/reversed.log && echo passed &&
python output/checks/compare.py reference reversed
```

A pass prints `identical` on the line of `reversed`. This holds for the rate phase only. The order of the events, and of the phases, is part of the model.

### Convergence

Two settings limit how closely a run follows the equations, and you look at them in this order.

**The tolerance** sets the error the core allows as it follows the flows through a substep. These runs tighten it by a factor of ten at a time; `tolerance-4` holds the default values.

```bash
(
  set -e
  for t in 3 4 5 6; do
    ./mimic output/checks/tolerance-$t.yaml > output/checks/tolerance-$t.log
  done
  python output/checks/compare.py tolerance-3 tolerance-4 tolerance-5 tolerance-6
)
```

If a run fails, the block stops there and prints no table. Otherwise read each column downwards. The change from line to line should shrink. Find the line of the tolerance you use: the change on the line after it estimates how sensitive that sum is to the tolerance. It is not a bound on the error that remains. If it is far smaller than the differences you want to study, that speaks for the tolerance you use. A change that stops shrinking can come from an event that a tiny difference sets off or holds back, since an event happens or does not.

**`SubSteps`** sets how often events are looked for and how often the heating radius is brought up to date. The laws do not contain it, but an event acts only at the end of a substep, on what the flows have made by then, and the law of cooling reads the radius as it was at the start of one.

```bash
(
  set -e
  for n in 5 10 20 40; do
    ./mimic output/checks/substeps-$n.yaml > output/checks/substeps-$n.log
  done
  python output/checks/compare.py substeps-5 substeps-10 substeps-20 substeps-40
)
```

Read it in the same way, beside the first table. A change no larger than the one from the tolerance says nothing about `SubSteps`. If the changes are larger and shrink with each doubling, the runs are consistent with convergence over the range you tried. A few runs do not establish a limit, and here too the last change is an estimate of the sensitivity, not a bound on the error that remains. If the changes do not shrink, the runs show no sign of convergence over that range. Look at the quantity you will use, not only at these sums: a total can settle while the galaxies in it do not.

If the changes in either table do not shrink, compare with the same runs without your law before you look for a fault in it. Take the module and its parameter out of the run file, or set the parameter to 0 if that switches the law off. Then run `make_runs.py` and the block again. Changes that are as large without the law are not its doing.

### What a Law Changes

This script compares the outputs of two runs over the same tree files. It says whether their galaxies are identical in every property and output snapshot. For each reservoir and tracer it then prints the sum at the last snapshot in the second run over that in the first, for all galaxies and for each `Type`: a law that acts on satellites can change them a great deal and the total very little. The list of reservoirs is that of the package the second run was made with. It refuses a run that did not finish, and a second run whose output is older than its run file or than `./mimic`, which may be from before your change. If the runs do not have the same files and snapshots, it lists what each has and stops. A property that only one run has is named and left out.

```bash
cat > output/checks/changes.py <<'EOF'
import glob
import json
import os
import sys

import h5py
import numpy as np
import yaml

runs = []
for run in sys.argv[1:3]:
    last_written, info = f"{run}/model.hdf5", f"{run}/metadata/version_info.json"
    before = files = sorted(glob.glob(f"{run}/model_*.hdf5"))
    if runs and os.path.exists(info):
        before = files + ["mimic", json.load(open(info))["parameters"]["file_path"]]
    if not (files and all(map(os.path.exists, (last_written, info, *before)))) or any(
        os.path.getmtime(p) > os.path.getmtime(last_written) for p in before
    ):
        sys.exit(f"{run}: no finished output, or older than its run file or ./mimic; run it again")
    runs.append({})
    for path in files:
        with h5py.File(path) as f:
            for s in (s for s in f if s.startswith("Snap")):
                runs[-1][os.path.basename(path), s] = f[s]["Galaxies"][:]

with h5py.File(last_written) as f:  # the second run's own record of its package
    declared = yaml.safe_load(open(f["RunProperties"].attrs["ModelPropertiesPath"][0]))
kinds = {p["name"]: p.get("reservoir", {}).get("kind") for p in declared["galaxy_properties"]}
a, b = runs
if a.keys() != b.keys():
    have = [" ".join(sorted({name for key in run for name in key})) for run in runs]
    sys.exit("the runs do not have the same files and snapshots:\n" + "\n".join(have))
names = [set(next(iter(run.values())).dtype.names) for run in runs]
print("fields that only one run has, left out:", *(sorted(names[0] ^ names[1]) or ["none"]))
fields = names[0] & names[1]
same = all(a[k][p].tobytes() == b[k][p].tobytes() for k in a for p in fields)
print("identical" if same else "differs")
last = max(s for _, s in a)
a, b = (np.concatenate([run[k] for k in run if k[1] == last]) for run in runs)
print(f"{last:18s}" + "".join(f"{t:>9s}" for t in ("all", "Type 0", "Type 1", "Type 2")))
for p in (p for p in kinds if p in fields and kinds[p] in ("reservoir", "tracer")):
    sums = [[t[p][np.isin(t["Type"], k)].sum() for k in ((0, 1, 2), 0, 1, 2)] for t in (a, b)]
    print(f"{p:18s}" + "".join(f"{y / x:9.4f}" if x else f"{'-':>9s}" for x, y in zip(*sums)))
EOF
python output/checks/changes.py output/before output/sage16rate-mini-millennium
```

A ratio of 1 means no change, and `-` that the first run holds none of that mass. If the first line names a new reservoir of yours, look at its mass in your own run. With the law switched off, as in step 6, it should print `identical`.

To judge the size of a change, compare it with the mass that the law itself moved. Where the change is much larger, another process is answering, and switching that process off in both runs shows it; for the radio mode, set `RadioModeEfficiency: 0`. The mass moved is what an observer on the transfer counts, summed over galaxies and snapshots, which needs a run that writes every snapshot (`snapshot_list: []`) if the observer starts again at each one. For a flow out of a reservoir you can estimate it without an observer, as the coefficient times the donor's mass times the time between snapshots, summed in the same way; the output gives that time, `dT`, in Myr/h and not in the unit of the law.
