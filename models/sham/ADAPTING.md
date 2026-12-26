# Adapting This Package

This guide is for a developer who knows C and has built Mimic once. It describes how the [`sham` package](README.md) is built for change and gives four recipes. Names that you are to make up are marked **(made up)**; every other path, name, target and command exists as written.

## Before You Start

Run every command from the repository root, with the virtual environment first on `PATH`. A file path that starts with `shared/`, `modules/`, `input/`, `plots/` or `model_properties.yaml` is relative to `models/sham/`. `./scripts/first_run.sh` creates the environment if you have not got one.

```bash
export PATH="$PWD/mimic_venv/bin:$PATH"
export PYTHONDONTWRITEBYTECODE=1   # no __pycache__ inside a package
```

A build holds one model package and one simulation package, so give the same `MODEL=` and `SIMULATION=` to every `make`. The recipes work on the committed fixture `micro-uchuu-ascii-horizontal`: three small forests over six snapshots, which needs no data of your own. Its masses mean nothing; it shows that the machinery does what you meant.

These are **the standard commands**, which every recipe refers to:

```bash
make MODEL=sham SIMULATION=micro-uchuu-ascii-horizontal
make MODEL=sham SIMULATION=micro-uchuu-ascii-horizontal validate-modules lint-parameters check-generated
make tests-snapshot-global-sham
make check-docs check-format
```

`make` generates code from the YAML metadata before it compiles, so a changed property or module needs no separate step. `make tests-snapshot-global-sham` builds test binaries and, when it ends, regenerates code for the `MODEL` and `SIMULATION` of your environment (the Makefile defaults if unset); run the first command again before you run `./mimic`. If `check-format` fails, `./scripts/beautify.sh` formats the files.

**Keep a reference run** before you change anything, so that you can show afterwards what did not change:

```bash
if [ -e output/reference ]; then
  echo "output/reference exists and is kept as it is: move it away to take a new reference"
else
  make MODEL=sham SIMULATION=micro-uchuu-ascii-horizontal &&
    mkdir -p output && new=$(mktemp -d output/reference-new.XXXXXX) &&
    ./mimic models/sham/input/sham_micro-uchuu-ascii-horizontal.yaml > "$new/stars.log" &&
    ./mimic models/sham/input/sham_micro-uchuu-ascii-horizontal-black-holes.yaml &&
    cp -r output/sham-micro-uchuu-ascii-horizontal "$new/stars" &&
    cp -r output/sham-micro-uchuu-ascii-horizontal-black-holes "$new/both" &&
    mv "$new" output/reference
fi
```

One reference serves all the recipes. It appears only when every step succeeded. It has to be taken from the unchanged package; to take a new one, first move the old `output/reference` away.

**Comparing two outputs.** This script checks that every column of the first output is in the second with the same bytes. Extra columns in the second are allowed.

```bash
cat > output/compare_outputs.py <<'EOF'
import sys
sys.path.insert(0, "plot/mimic-plot")
from hdf5_reader import read_hdf5_snapshot
for snapshot in range(6):
    old, new = (read_hdf5_snapshot(path, snapshot) for path in sys.argv[1:3])
    assert len(old) == len(new), f"snapshot {snapshot}: {len(old)} rows before, {len(new)} now"
    for name in old.dtype.names:
        assert old[name].tobytes() == new[name].tobytes(), f"snapshot {snapshot}: {name} differs"
print("every column of the first output is unchanged in the second")
EOF
python3 output/compare_outputs.py output/reference/stars/sham.hdf5 \
  output/sham-micro-uchuu-ascii-horizontal/sham.hdf5
```

`read_hdf5_snapshot(path, snapshot)` returns the rows of one snapshot as a NumPy record array, one field per output property.

## The Engine's Boundaries

Matching a snapshot is four separate steps, each a function in `shared/` that can be called alone:

| Step | Function | What it decides |
|---|---|---|
| Select the population | `sham_select_catalogue()` (`sham_population.c`) | Which rows are matched |
| Rank a subset | `sham_rank_rows()` (`sham_ranking.c`) | Their order by a rank property |
| Couple the ranks | `sham_couple_ranks()` (`sham_ranking.c`) | A second order correlated with the first, if the quantity has one |
| Assign from a target | `sham_assign_masses()` (`sham_assignment.c`) | A mass and a status for every row |

`sham_matching.c` calls them in this order. **Every MPI task calls each enabled step, even with no local rows**: the steps contain collectives, so a task that skipped one would hang the others. Code you add to a step, or between two steps, must not return early on a local condition; see `shared/sham_population.h` for the contract.

A **rank property** is one row of the table in `shared/sham_rank_property.c`. One with a parameter is also known by name to `shared/sham_matching.c`, which checks that parameter and logs the exponent or epoch. A **matched quantity** is a thin module that owns what is its own: its names, output properties, units, status, random streams and parameters. Everything else it gets from `shared/sham_matching.c`.

## A Module or a Copy

Add an optional module to this package when the **core set** stays as it is: the history module `sham_halo_history` and one survival module. A new matched quantity, rank property or target is of this kind. A new survival module that sits beside `sham_retire_orphans` as a further choice in a run file is also supported (recipe 3). Copy the package (recipe 4) when your project changes the core set: it measures different histories, or your own survival rule takes the place of the package's.

## Combining Recipes

To copy and extend, do recipe 4 first, with its checks, then recipes 1 to 3 in the copy. There every path under `models/sham/`, the short paths of [Before You Start](#before-you-start) included, is the copy's, its run files are named `sham_mine_*.yaml`, and `MODEL=` and the fuzzer's `--model` take the copy's name: with the original's, the fuzzer tests the original and may still print `0 failed`. Of the standard commands, `make tests-snapshot-global-sham` tests the original alone and says nothing about a copy; run the copy's tests by path, as recipe 4 gives. The gate (`tests/manual/run_snapshot_global_battery.py`, whose paths are the original's), the case counts, the repository's guides and skills and the distributed gate belong to the original, and a private copy leaves them alone; the patterns of `scripts/fuzz_pipeline.py` are shared.

## Recipe 1: Add a Rank Property

**Use it when** you want to order halos by something the package already measures, or can compute from a row, and keep the same targets and the same population.

The example is `vpeak_mpeak` **(made up)**: `ShamVpeak * ShamMpeak^gamma`, with `ShamMpeak` in `1e10 Msun/h` and a new exponent parameter `gamma`.

1. `shared/sham_rank_property.h`: add `double gamma; /**< vpeak_mpeak: the exponent */` to `struct ShamRankParameters`, add the name and its definition to the table in the header comment, and state below it when yours is resolved. Correct *The first four are resolved for every row* only if yours is another that always is; if it has a value for every candidate alone, say *every candidate*.
2. `shared/sham_rank_property.c`: add the property's functions, and one row to `sham_rank_properties[]` just above the closing row of `NULL`s.

```c
static double vpeak_mpeak(const struct SnapshotContext *ctx, const struct Halo *halo,
                          const struct ShamRankParameters *parameters) {
  (void)ctx;
  return (double)halo->galaxy->ShamVpeak * pow((double)halo->galaxy->ShamMpeak, parameters->gamma);
}

static bool vpeak_mpeak_resolved(const struct SnapshotContext *ctx, const struct Halo *halo,
                                 const struct ShamRankParameters *parameters) {
  (void)ctx;
  (void)parameters;
  return halo->galaxy->ShamMpeak > 0.0f;
}

static int identify_gamma(const struct SnapshotContext *ctx,
                          const struct ShamRankParameters *parameters, uint64_t *bits) {
  (void)ctx;
  if (parameters == NULL || !isfinite(parameters->gamma)) {
    ERROR_LOG("SHAM rank: vpeak_mpeak needs a finite exponent gamma");
    return -1;
  }
  *bits = sham_parameter_bits(parameters->gamma);
  return 0;
}
```

The row is `{"vpeak_mpeak", vpeak_mpeak, vpeak_mpeak_resolved, identify_gamma},`. The four entries mean:

- **Value**: called only for a resolved row. It must be finite, not negative and no larger than `FLT_MAX`: `sham_rank_rows()` (`shared/sham_ranking.c`) refuses any other, and rounds it to `float` before ranking, so values that are equal as floats are ties, ordered by the seeded hash below. Keep an exponent to a range that keeps the values inside this one; a large one overflows it.
- **Resolved**: says whether the row has a value. An unresolved row ranks after every resolved one and gets status -1, so it takes no mass from a resolved row. Use `NULL` if every candidate has a value: rows that are not candidates are never ranked. A candidate's `ShamVpeak` cannot be 0, since the floor, given or found, is at least 1 km/s.
- **Identity** (`identify`): checks the parameters and returns the bits that go, with the property's name and the seed, into the hash that orders rows with **equal values**. Uses with the same name and parameters order their ties alike, so two quantities can share an order; others order them independently. Use `NULL` if there is no parameter.
- **Name**: the word a run file gives.

A property that can be unresolved (it has a `resolved` function) can only be used by a coupled quantity with a correlation of 1.

3. A new parameter needs a place to be read, checked and passed on. A property without one skips this step.
    - `shared/sham_matching.h`: add `struct ShamOptionalDouble gamma; /**< XGamma */` to the module's own fields of `struct ShamMatchParameters`.
    - `shared/sham_matching.c`: add `#define GAMMA_PROPERTY "vpeak_mpeak"` beside `ALPHA_PROPERTY`; in `set_property()`, add `|| check_property_parameter(def, p->property, GAMMA_PROPERTY, "Gamma", &p->gamma) != 0` to the condition that returns -1, and set `matching->rank_parameters.gamma = p->gamma.value + 0.0;` where `p->gamma.given`.
    - Each matching module that may use the property (`modules/sham_match_stellar_mass/`, `modules/sham_match_black_hole_mass/`): in its `.c`, add `SHAM_OPTIONAL_LOAD_PARAM_DOUBLE("ShamStellarMassGamma", p->gamma);` (with its own prefix, as a literal, which `lint-parameters` looks for) and add the name to `dependencies.parameters` in its `module_info.yaml`.
    - The `SHAM setup` log line does not show the new parameter; the unit tests compare that line whole, so change it only with them.
4. Tests:
    - A property with `NULL` for *Resolved* also gets a case beside `mpeak` in the stellar module's unit test and beside `coupled mpeak` in `test_coupling_refusals` of the black hole module's.
    - `modules/sham_match_stellar_mass/_tests/test_unit_sham_match_stellar_mass.c` lists the names in the message `ShamStellarMassProperty = 'Vpeak' is not one of ...`; append the new name.
    - `modules/sham_match_stellar_mass/_tests/test_integration_sham_match_stellar_mass.py` calculates every property itself and runs each: add yours to `rank_value()` (`None` where unresolved), its parameter's bits to `tie_parameter()` and a run to `RUNS`, and correct the count of *eight rank properties* in the docstring of `test_every_row_follows_the_definitions()`.
    - `modules/_tests/test_unit_sham_ranking.c`: `test_property_table` asserts the number of rows of the table. Give `test_parameters` a `.gamma = 0.5`, and add an entry to `expectations[]` with the six values, ranks and resolved count, from the `haloes[]` above it (an unresolved value is `NAN`). Correct the comments that count: *Six of the properties tie two resolved ones, and four leave some unresolved* and *The table holds the eight properties*. Rows with equal values are ordered by a hash, so compute the ranks rather than guess them, with the hash of the stellar module's integration test:

```bash
PYTHONPATH=tests:models/sham/modules/sham_match_stellar_mass/_tests python3 - <<'EOF'
import numpy as np
import test_integration_sham_match_stellar_mass as t
ids = [101, 102, 103, 104, 105, 106]
vpeak, mpeak = [300, 300, 150, 200, 100, 90], [50, 80, 20, 20, 90, 0]
values = [v * m**0.5 if m > 0 else None for v, m in zip(vpeak, mpeak)]
bits = int(np.float64(0.5).view(np.uint64))  # of gamma; 0 for a property without a parameter
order = sorted(range(6), key=lambda i: (values[i] is None, -float(np.float32(values[i] or 0)),
                                        t.tie_hash(42, "vpeak_mpeak", bits, ids[i])))
print(values, [order.index(i) for i in range(6)])
EOF
```

5. Documents: the rank property table of `modules/sham_match_stellar_mass/README.md`, the parameter tables of that page and of `modules/sham_match_black_hole_mass/README.md`, the count of rank properties under [Candidates and Rank Property](README.md#candidates-and-rank-property) and, if yours can be unresolved, the list of those under *The coupling* in the black hole module's page.

**Build, test and run.** Run the standard commands, then `make MODEL=sham SIMULATION=micro-uchuu-ascii-horizontal`. Copy `input/sham_micro-uchuu-ascii-horizontal.yaml` to `input/sham_micro-uchuu-ascii-horizontal-vpeak-mpeak.yaml` **(made up)**, set `output_directory: output/sham-vpeak-mpeak`, `ShamStellarMassProperty: vpeak_mpeak`, add `ShamStellarMassGamma: 0.1`, and run `./mimic` on it. Make a second copy, `input/sham_micro-uchuu-ascii-horizontal-vpeak-mpeak-b.yaml` **(made up)**, with `output_directory: output/sham-vpeak-mpeak-b` and `ShamStellarMassGamma: 0.3`, and run that too. Afterwards move both run files out of the package, or list them under [Package Contents](README.md#package-contents).

**See that it is right.** The output does not hold the value of a rank property, so compute it from the output's columns and check the order. With no scatter, a row with a larger value, after rounding to `float`, has at least the mass of one with a smaller value; rows with equal values are tied and may take either order. The script takes the output and the exponent:

```bash
cat > output/check_vpeak_mpeak.py <<'EOF'
import sys
import numpy as np
sys.path.insert(0, "plot/mimic-plot")
from hdf5_reader import read_hdf5_snapshot

def follows(rows, key):
    """Whether no row has a smaller mass than a row with a smaller float32 key"""
    masses = rows["StellarMass"]
    order = np.lexsort((-masses, -key.astype(np.float32)))
    return bool(np.all(np.diff(masses[order]) <= 0))

gamma = float(sys.argv[2])
assigned = tied = 0
new = vpeak = mpeak = True
for snapshot in range(6):
    rows = read_hdf5_snapshot(sys.argv[1], snapshot)
    rows = rows[rows["StellarMassStatus"] == 1]
    assigned += len(rows)
    value = rows["ShamVpeak"].astype(float) * rows["ShamMpeak"].astype(float) ** gamma
    counts = np.unique(value.astype(np.float32), return_counts=True)[1]
    tied += int(counts[counts > 1].sum())
    new = new and follows(rows, value)
    vpeak = vpeak and follows(rows, rows["ShamVpeak"])
    mpeak = mpeak and follows(rows, rows["ShamMpeak"])
print(f"assigned {assigned}; masses follow the new value: {new}, ShamVpeak: {vpeak},"
      f" ShamMpeak: {mpeak}; rows sharing a value: {tied}")
assert assigned > 0, "no row was assigned a mass"
assert new, "the masses are not in the order of the new value"
assert not vpeak and not mpeak, "the order is one a component alone gives"
EOF
python3 output/check_vpeak_mpeak.py output/sham-vpeak-mpeak/sham.hdf5 0.1
python3 output/check_vpeak_mpeak.py output/sham-vpeak-mpeak-b/sham.hdf5 0.3
```

Both must pass. That shows that the property is ranked on, since neither component alone gives its order, and that the parameter reaches the ranking: the two exponents give different orders, and `python3 output/check_vpeak_mpeak.py output/sham-vpeak-mpeak-b/sham.hdf5 0.1` fails. A property that the table refuses fails at startup with the list of names. A property without a parameter has one run: take `gamma` out of the script, compute `value` from its columns, and compare those in place of `ShamVpeak` and `ShamMpeak`. The last assertion fails if one column alone gives the order, as can happen on so small a fixture, which then cannot tell your property from that column.

## Recipe 2: Add a Matched Quantity

**Use it when** you want a further mass with a target mass function of its own, on the same population.

The example is a gas mass: module `sham_match_gas_mass`, properties `GasMass` and `GasMassStatus`, parameters `ShamGasMass*` and `ShamGasTarget*` (all **made up**). Copy the black hole module, which has everything a matched quantity can have. A quantity that is not coupled to its rank property sets `.coupling_stream = NULL` and reads no `...RhoS`.

1. `shared/sham_random.h`: add two stream names, so that the new quantity's scatter and coupling are independent of every other quantity's. Do not reuse one.

```c
#define SHAM_STREAM_GAS_MASS_SCATTER "gas_mass.scatter"
#define SHAM_STREAM_GAS_MASS_COUPLING "gas_mass.coupling"
```

2. `model_properties.yaml`: add two properties. `init_value` is what a row holds in a run without the module: mass 0, status -3.

```yaml
  - name: GasMass
    type: float
    units: 1e10 Msun/h
    description: Gas mass
    output: true
    init_source: default
    init_value: 0.0
    output_source: galaxy_property
    range: [0.0, 100000.0]
    sentinels: [0.0]

  - name: GasMassStatus
    type: int
    units: dimensionless
    description: >-
      Outcome of the gas mass matching (1 = mass assigned, 0 = not in the catalogue, -1 = rank
      property unresolved, -2 = beyond the target mass function, -3 = not matched)
    output: true
    init_source: default
    init_value: -3  # SHAM_STATUS_NOT_MATCHED
    output_source: galaxy_property
    range: [-3, 1]
```

The target is in physical `Msun`; `sham_assign_masses()` converts an assigned mass `M` to `M h / 1e10`, so `store()` receives `1e10 Msun/h` and must not convert again.

3. The module. Copy the black hole module, renaming:

```bash
new=models/sham/modules/sham_match_gas_mass
old=models/sham/modules/sham_match_black_hole_mass
mkdir -p $new/_tests
rename() {
  sed -e 's/black_hole_mass/gas_mass/g' -e 's/BlackHoleMass/GasMass/g' \
      -e 's/ShamBlackHole/ShamGas/g' -e 's/BLACK_HOLE_MASS/GAS_MASS/g' \
      -e 's/BLACK_HOLE_TABLE/GAS_TABLE/g' -e 's/BLACK_HOLES/GAS/g' \
      -e 's/black_holes/gas/g' -e 's/BlackHole/Gas/g' -e 's/black holes/gas masses/g' \
      -e 's/black hole/gas/g' "$1" > "$2"
}
rename $old/sham_match_black_hole_mass.c $new/sham_match_gas_mass.c
rename $old/module_info.yaml $new/module_info.yaml
rename $old/_tests/test_unit_sham_match_black_hole_mass.c \
  $new/_tests/test_unit_sham_match_gas_mass.c
rename $old/_tests/test_integration_sham_match_black_hole_mass.py \
  $new/_tests/test_integration_sham_match_gas_mass.py
rename $old/README.md $new/README.md
```

The renaming misses words split over two lines and local names such as `holes`. After the edits below, `grep -rniE 'black|holes|pairs' $new` shows what is left: each line should be about the black hole module itself.

4. `sham_match_gas_mass.c`: delete what is the black hole mass's alone, which is the pairs line: `STELLAR_MASS_MODULE_NAME`, `stellar_mass_matched`, `log_pairs()`, and everything in `_process_snapshot()` after the call of `sham_matching_process()`, which it returns. Delete the `#include` lines that then have no use: `<inttypes.h>`, `<stdbool.h>`, `error.h`, `module_registry.h`, `snapshot_collectives.h` and `shared/sham_assignment.h`. Keep the `_init()`, `_process_snapshot()` and `_cleanup()` names, which the core finds by the module name, and the calls of `sham_check_matching_order()` and `sham_matching_init()`. The `struct ShamMatchDefinition` now names your module, `quantity=gas_mass` for the log, the parameter prefixes `ShamGasMass` and `ShamGasTarget`, the two streams and your `store()`. Correct the copied file's header comment, which still describes the deleted count and names only `sham_match_stellar_mass` as coming first.
5. `module_info.yaml`: remove `StellarMassStatus` from `dependencies.properties`, and check the description. Do not list the shared sources in `additional_files`: `sham_halo_history` lists them, and the unit-test runner would link them twice. Correct the renamed `README.md`, which is the module's contract. The pairs line's parts are the reason in rule 3 under *Ordering*, `StellarMassStatus` under what it reads, the `SHAM audit pairs` entry under *Log* and two mentions of the pairs count under *Notes*. Rule 3 must name both earlier modules. *for both modules* under *Parameters* is stale, here and in the black hole module's README.
6. The order rule. `shared/sham_pipeline.c`: append `"sham_match_gas_mass",` to `sham_matching_modules[]`. Its place there is its place in `modules.post_snapshot`: a run that lists more than one must list them in this order, and each at most once; a wrong order is refused saying that the one later in this array *must come after* the other. Correct rule 3 under *Ordering* in the READMEs of the other matching modules.
7. A run file. Copy `input/sham_micro-uchuu-ascii-horizontal-black-holes.yaml` to `input/sham_micro-uchuu-ascii-horizontal-gas.yaml` **(made up)**. Add `- sham_match_gas_mass: process_snapshot` as the third entry under `post_snapshot`, set `output_directory: output/sham-gas`, add the module's parameters under `modules.parameters`, and correct the comments, which describe two modules. This wiring test uses the stellar-only fixture's Baldry coefficients as a dummy gas target. Replace them for a physical run:

```yaml
    ShamGasMassProperty: vpeak
    ShamGasMassRhoS: 0.7
    ShamGasMassScatter: 0.3
    ShamGasTargetLogMstar: 10.66
    ShamGasTargetPhi1: 3.96e-3
    ShamGasTargetAlpha1: -0.35
    ShamGasTargetPhi2: 0.79e-3
    ShamGasTargetAlpha2: -1.47
    ShamGasTargetHubble: 0.7
    ShamGasTargetLogMassFloor: 8.0
    ShamGasTargetRedshiftMax: 0.2
```

The seed, the persistence switch and the floor are shared and are already there. The row of rank `r`, counted from 0, takes the mass above which a mass function holds the density `(r + 0.5) / volume` (`sham_rank_density()`, `shared/sham_mass_function.c`), in the volume of the box. That function is the target when the scatter is 0, and otherwise the deconvolved one (`sham_scatter_intrinsic()`), not the target itself; the scatter is then added to the mass and the result corrected (`sham_scatter_offset()`). In the `SHAM audit` line, `beyond` counts the candidates whose rank asks for a density that the function does not reach above its mass floor: they get status -2 and no mass. With another target `assigned` can therefore be less than `candidates`, and it is zero if the function holds less than half an object in the box.

8. Tests. In the unit test:
    - delete `test_pairs()` and its `TEST_RUN` line;
    - end the message of `test_matched_snapshot` at *and no other*;
    - only if a run may list it beside the black hole module, add cases to `test_order()`;
    - the ranks of `test_coupled_order` for a correlation of 0.6 come from the new stream. Compute them from the integration test's own `coupled_order()`, which is written from the definitions, and put them in place of the three rows of numbers for snapshots 5, 6 and 7:

```bash
PYTHONPATH=tests:models/sham/modules/sham_match_gas_mass/_tests python3 - <<'EOF'
import test_integration_sham_match_gas_mass as t
for snapshot in (5, 6, 7):
    final = t.coupled_order(list(range(16)), list(range(1, 17)), 0.6, 42, snapshot)
    print(snapshot, [final.index(row) for row in range(16)])
EOF
```

The integration test needs the pairs line taken out of its docstring's list of cases, out of the docstring and body of `test_log_lines()`: the `"SHAM audit pairs"` term of `per_snapshot`, the `pairs` dictionary, and the block under `if with_stars:` that counts `holes` and compares `block[-1]`, together with the two asserts on `pairs` at the end. In `test_each_module_leaves_the_other_alone()` delete the assertion that no pairs line is logged, which can no longer fail, and make the assignment above it `rows, _ = _run(name, kept)`. These tests run your module alone and beside the stellar one only. For a run beside the black hole module, name the modules in the `modules` argument of `_execute()`. Some assertions depend on the new streams' random draws (that the coupling changes the order of some rows in every coupled run, and that the order of the noise alone differs between two snapshots). On six rows a new stream can fail one by chance; change the seed in that run and say so in a comment.

9. The gate (original only). `tests/manual/run_snapshot_global_battery.py`: add the two tests to the `sham` group on `micro-uchuu-ascii-horizontal`, as the other modules have them:

```python
            Test(
                "sham_match_gas_mass unit tests",
                SHAM_MODULES / "sham_match_gas_mass/_tests/test_unit_sham_match_gas_mass.c",
            ),
            Test(
                "sham_match_gas_mass integration tests",
                SHAM_MODULES / "sham_match_gas_mass/_tests/test_integration_sham_match_gas_mass.py",
            ),
```

10. The fuzzer (a copy needs this too), `scripts/fuzz_pipeline.py`, names the modules in patterns that a search for the module names misses. In `_VALIDATION_PATTERN`, change `sham_match_(?:stellar|black_hole)_mass` to `sham_match_(?:stellar|black_hole|gas)_mass`, and `Required model parameter 'ShamBlackHole` to `Required model parameter 'Sham(?:BlackHole|Gas)`.
11. `modules/_tests/test_integration_sham_history_pipeline.py`: `test_unmatched_rows_say_so()` lists what a run without matching modules writes. Add `"GasMass": 0.0` and `"GasMassStatus": -3` to its `expected`, and name them in its docstring. It names properties, so search for those too: `git grep --untracked -n "BlackHoleMass" -- models/sham tests scripts` shows every place that names the black hole mass's, and each needs a decision for yours.
12. Every other list or sentence about the modules. In the [README](README.md): the opening paragraphs, which say what the package assigns; the module table under it; the [Output Contract](README.md#output-contract) table; under [Parameters](README.md#parameters), the list and *which both matching modules read*; under [Package Contents](README.md#package-contents), the matched quantities and the run files; and the sentences under [Plots](README.md#plots) that say which module each figure needs. For the original only: the case counts and the description of the `sham` group in `tests/README.md` and `.agents/skills/mimic-validation-and-qa/SKILL.md`, under `make tests-snapshot-global`, and the list of parameter prefixes in `.agents/skills/mimic-config-and-flags/SKILL.md`, change too. `git grep --untracked -n "sham_match_" -- docs/*.md .agents models/sham tests simulations` finds the rest: the Developer Guide and User Guide sentences that list the matching modules, the skills under `.agents/skills/` that do, the module list in the docstring of `tests/manual/run_snapshot_global_battery.py`. Search the same places for `black hole` too: some sentences name the quantities and not the modules. It misses `tests/manual/test_distributed_identity.py`, whose `SHAM_QUANTITIES` lists the quantities of the run file `simulations/mini-millennium-horizontal/_tests/input/forest_blocks_sham.yaml`. If the distributed gate should run the module, add it to both, with its parameters and target in the run file. Also correct *both statuses* in the comments of `input/sham_mini-millennium.yaml` and `input/sham_mini-millennium-horizontal.yaml`, *with both quantities* under [Scientific Status](README.md#scientific-status), *both masses* under [Build, Run, and Test](README.md#build-run-and-test), *both modules* in the black hole module's page, and the comments of `model_properties.yaml` and of the black hole run file. Neither `parameter_ranges.yaml`, which the calibration bench reads, nor a figure is needed for the module to run and be tested; [Plots](README.md#plots) describes how a figure is made.

**Build, test and run.** Run the standard commands, then `make MODEL=sham SIMULATION=micro-uchuu-ascii-horizontal`, `./mimic models/sham/input/sham_micro-uchuu-ascii-horizontal-gas.yaml`, and `python3 scripts/fuzz_pipeline.py --model sham --simulation micro-uchuu-ascii-horizontal --runs 300`, which must end with `0 failed`.

That random run may miss your module, so check step 10's patterns directly. This script runs your run file twice, once without `ShamGasMassProperty` and once with a correlation that the module refuses (`sham_match_gas_mass: ShamGasMassRhoS = 2 must be from -1 to 1`), and requires the fuzzer to classify each as `VALIDATION`, a deliberate refusal:

```bash
python3 - <<'EOF'
import sys
import tempfile
import yaml

sys.path.insert(0, "scripts")
import fuzz_pipeline as fuzz

run_file = "models/sham/input/sham_micro-uchuu-ascii-horizontal-gas.yaml"
with tempfile.TemporaryDirectory() as output:
    for name, value in (("ShamGasMassProperty", None), ("ShamGasMassRhoS", 2)):
        with open(run_file) as handle:
            config = yaml.safe_load(handle)
        config["output"]["output_directory"] = output
        if value is None:
            del config["modules"]["parameters"][name]
        else:
            config["modules"]["parameters"][name] = value
        result = fuzz.run_mimic_dropping_unread(config, 120)
        status, reason = fuzz.classify(*result, strict=False)
        print(status, reason)
        assert status == "VALIDATION", f"{name}: {status} {reason}"
EOF
```

It fails with either of the two changes of step 10 left out.

**See that it is right.** The log holds `SHAM audit quantity=gas_mass` lines with `assigned` above zero from snapshot 1. The integration test compares every row's status and mass with a calculation from the definitions. To show that other results are unchanged, compare the two-quantity reference with the new run, `python3 output/compare_outputs.py output/reference/both/sham.hdf5 output/sham-gas/sham.hdf5`: every old column must be unchanged.

## Recipe 3: Change the Population

**Use it when** a row whose subhalo is lost should stay in the run, or be handled otherwise than by dropping it.

Two places decide two different things, and a change to one does nothing to the other:

- The **survival module** decides which rows **stay in the run**. The core hands a lost galaxy on as a `Type` 2 row; `sham_retire_orphans` turns it into `Type` 3, so that it is neither written nor inherited.
- `shared/sham_population.c` decides which rows are **matched**: the catalogue is `Type` 0 and 1 rows with `ShamVpeak` at or above the floor. A survival module that keeps `Type` 2 rows puts them in the output **unmatched** until this file admits them too.

The example is `sham_keep_orphans` **(made up)**, which keeps every lost row. It demonstrates the two places; it is not an orphan model (see [below](#two-extensions-that-are-not-built)). Do it in a [copy](#recipe-4-copy-the-package) if your rule replaces the package's; here it is added beside `sham_retire_orphans`.

**Step 1: the survival module.**

1. Make `modules/sham_keep_orphans/` with `sham_keep_orphans.c`, `module_info.yaml`, `README.md` and `_tests/test_unit_sham_keep_orphans.c`. Start from the files of `modules/sham_retire_orphans/`. The `.c` has `sham_keep_orphans_init()`, `_process()` and `_cleanup()`. `_init()` calls `sham_check_pipeline_order(sham_survival_modules)` first and refuses a run without `MimicConfig.SeedAllSubhalos`, as the present module does, naming itself in the message. `_process()` keeps the present module's refusal of an empty workspace and changes no row. Correct what the copied file still says of the old rule: its header comment (the `@file` block), and the startup message `SHAM orphan retirement initialized: no lost subhalo is kept`, which becomes `SHAM orphan keeping initialized: every lost subhalo is kept`. In `module_info.yaml` change the name, description and test path; keep `supported_processing_modes: [process_full_halo]` and do not list the shared sources.
2. `shared/sham_pipeline.c`: append `"sham_keep_orphans",` to `sham_survival_modules[]`. The order rule is then: `sham_halo_history` once in `modules.pre_timestep`, and after it **exactly one** survival module in the same phase. A run lists the new module in place of the old one; earlier than the history module it would change the rows that show each merger.
3. The unit test: change the three `extern` names, the module name in the expected message, and `after[]` in `test_only_type_2_rows_change` (and its name and comment) so that no row changes. `test_init_needs_seeding` calls `sham_list_history_pipeline()` (`modules/_tests/sham_test_fixtures.h`), which lists `sham_retire_orphans`, so it would test your `init()` in a pipeline that does not hold it. Leave that shared fixture alone: add this to your test file, and call it in place of `sham_list_history_pipeline()`.

```c
static void list_keep_pipeline(void) {
  static struct PhaseModuleConfig pipeline[] = {
      {.module_name = "sham_halo_history", .processing_mode = PROCESSING_MODE_FULL_HALO},
      {.module_name = "sham_keep_orphans", .processing_mode = PROCESSING_MODE_FULL_HALO},
  };
  MimicConfig.pre_timestep = pipeline;
  MimicConfig.num_pre_timestep = 2;
}
```

4. `tests/manual/run_snapshot_global_battery.py` (original only): add the unit test to the `sham` group, beside the `sham_retire_orphans` entry:

```python
            Test(
                "sham_keep_orphans unit tests",
                SHAM_MODULES / "sham_keep_orphans/_tests/test_unit_sham_keep_orphans.c",
            ),
```

5. `scripts/fuzz_pipeline.py` (a copy needs this too) names the survival module in two places. In `_VALIDATION_PATTERN`, change `sham_(?:halo_history|retire_orphans) needs` to `sham_(?:halo_history|retire_orphans|keep_orphans) needs`, so that its refusal counts as deliberate. In `_close_sham_dependencies()`, add `"sham_keep_orphans"` to the tuple `("sham_halo_history", "sham_retire_orphans")`: the fuzzer adds only the names that the model's canonical run file, `input/sham_micro-uchuu-ascii-horizontal.yaml`, lists, so each package gets its own survival module.
6. A run file: copy `input/sham_micro-uchuu-ascii-horizontal.yaml` to `input/sham_micro-uchuu-ascii-horizontal-keep.yaml` **(made up)**, set `output_directory: output/sham-keep` and replace `sham_retire_orphans` with `sham_keep_orphans`.

7. In the [README](README.md), add the module's row to the module table as an alternative to `sham_retire_orphans`. *The first two run together or not at all*, below that table, is now the history module and one survival module; under [Parameters](README.md#parameters) the new module, like `sham_retire_orphans`, takes none. For the original only, the new unit test also changes the case count of `make tests-snapshot-global` in `tests/README.md` and `.agents/skills/mimic-validation-and-qa/SKILL.md`.

Run the standard commands, rebuild, run `./mimic models/sham/input/sham_micro-uchuu-ascii-horizontal-keep.yaml > output/sham-keep.log`, and look at the rows and the candidates:

```bash
grep -o "SHAM floor.*" output/reference/stars.log output/sham-keep.log
python3 - output/reference/stars/sham.hdf5 output/sham-keep/sham.hdf5 <<'EOF'
import sys
sys.path.insert(0, "plot/mimic-plot")
from hdf5_reader import read_hdf5_snapshot
for snapshot in range(6):
    old, new = (read_hdf5_snapshot(path, snapshot) for path in sys.argv[1:3])
    print(snapshot, "rows", len(old), "->", len(new), "Type 2:", int((new["Type"] == 2).sum()),
          "assigned", int((old["StellarMassStatus"] == 1).sum()), "->",
          int((new["StellarMassStatus"] == 1).sum()))
EOF
```

The output now has more rows, among them `Type` 2 rows, and the `rows=` and `candidates=` numbers of the `SHAM floor` lines are the same in the two logs: the lost rows are in the output and not in the population (their `StellarMassStatus` is 0 and `ShamGhost` 1).

**Step 2: the candidates.** Admit the kept rows to the matching.

1. `shared/sham_population.c`: `is_halo_row()` decides both which rows are counted and which enter the catalogue. Make it return true for `Type` 2 as well, and correct its comment and the definition of the catalogue in `sham_population.h`.
2. `modules/_tests/test_unit_sham_population.c`: `test_catalogue_rows` pins that a `Type` 2 row is not counted. Make its last row (`Type` 2 with a negative velocity, which is now checked and refused) `Type` 3, expect three catalogue rows (indices 0, 2 and 3) and `num_rows` 5, and correct the comments and the message. `modules/_tests/test_unit_sham_assignment.c` has one more: in `test_masses_without_scatter`, the row commented `a lost subhalo` is `Type` 2; make it `Type` 3.
3. A galaxy kept after its subhalo is lost still carries the history it had: `sham_halo_history` does not update a `Type` 2 row, its `Vmax` and position are those last measured and its `Mvir` is zero. Choose the rank property with this in mind, and document it in the module's README.

Run the standard commands, rebuild and run the same run file again, and repeat the check. The `rows=` and `candidates=` numbers of the `SHAM floor` lines are now higher than in the reference log at the snapshots that have `Type` 2 rows, and `assigned` with them. Correct the statements elsewhere that no longer hold: in the [README](README.md), *Halos of the catalogue only* under [Scientific Status](README.md#scientific-status), the definition of a candidate under [Candidates and Rank Property](README.md#candidates-and-rank-property), and two figures under [Plots](README.md#plots) (`sham_stellar_halo_relation` draws a `Type` 2 row neither as a central nor as a satellite, and `sham_satellite_fraction` counts `Type` 1 alone as satellites); and every `Type` 0 or 1 in the comments of `shared/sham_population.c` and `shared/sham_population.h`.

## Recipe 4: Copy the Package

**Use it when** your project changes the core set, or wants targets, run files and code that change independently of this package. One build holds one package, so the copy cannot disturb the original.

The new package is `sham_mine` **(made up)**.

```bash
rsync -a --exclude __pycache__ --exclude ADAPTING.md models/sham/ models/sham_mine/
for f in models/sham_mine/input/sham_*.yaml; do
  sed -e 's/^  name: sham$/  name: sham_mine/' -e 's#output/sham-#output/sham_mine-#' \
      -e 's#models/sham/#models/sham_mine/#' "$f" > "${f/input\/sham_/input/sham_mine_}"
  mv -f "$f" "$f.orig"
done
mkdir -p models/sham_mine/input/original && mv models/sham_mine/input/*.orig models/sham_mine/input/original/
```

**Must change:** the package directory; `model.name` in every run file (Mimic refuses a run file whose name is not the compiled model); the run files' names, to `<model>_<simulation>.yaml`, which the tests and the fuzzer look for; output directories, so that the two packages do not overwrite each other; the path of any table a run file reads from inside the package; and the package name inside the copy's tests. `models/sham_mine/input/original/` holds the untouched copies of the run files; delete it, or keep it out of your commit.

**May stay:** module names, property names and parameter names (`sham_*`, `Sham*`), because only one package is compiled at a time; the `output_filename`.

In the copy's tests, change the package name:

```bash
for f in models/sham_mine/modules/_tests/test_integration_*.py \
         models/sham_mine/modules/*/_tests/test_integration_*.py; do
  sed -e 's/compiled_model() != "sham"/compiled_model() != "sham_mine"/' \
      -e 's/not sham"/not sham_mine"/' -e 's#models/sham/#models/sham_mine/#' \
      -e 's#"models" / "sham" /#"models" / "sham_mine" /#' \
      -e 's/f"sham_{PACKAGE_SIMULATION}/f"sham_mine_{PACKAGE_SIMULATION}/' "$f" > "$f.new"
  mv -f "$f.new" "$f"
done
```

**Outside the copy**, these refer to `sham` by name, and a private copy needs no change to them: the targets `tests-snapshot-global-sham` and the `sham` groups of `tests/manual/run_snapshot_global_battery.py`; `tests/manual/test_distributed_identity.py` and its run file; the calibration specs and tests under `bench/mimic-bench/`; the plot tests under `plot/mimic-plot/tests/`; the documents and continuous integration. `scripts/fuzz_pipeline.py` is shared: change it when the copy has a module or a parameter prefix that the original has not (recipe 2, step 10; recipe 3, Step 1, item 5), and when you sample pipelines for the copy with `--sampling valid-subset`, whose `model == "sham"` branch closes them for `sham` alone: add your name there.

**Inside the copy**, the comments of the run files and of the black hole table, `modules/_tests/sham_test_fixtures.h`, `modules/_tests/module_info.yaml`, `parameter_ranges.yaml`, `plots/figures/__init__.py` and the module READMEs (which give `make tests-snapshot-global-sham`) still name the original. These find them; change each, except `output_filename` and the output file names that follow from it:

```bash
grep -rnw sham models/sham_mine --exclude='*.c' --exclude-dir=original
grep -rnE 'sham_(micro|mini)|snapshot-global-sham|models/sham/' models/sham_mine --exclude-dir=original
```

**The copy's `README.md`** describes your package. Change its names and paths, point every link to `ADAPTING.md` to `../sham/ADAPTING.md`, and remove *Real-Box Measurements* and the links to it and its subsections, which are about the original. `make tests-snapshot-global-sham` does not test a copy: replace it, and what is said of it, with the commands below, and point the module READMEs there. Point the link in `modules/sham_retire_orphans/README.md` to `../../../sham/ADAPTING.md#recipe-3-change-the-population`.

**Build and test the copy.** The package's gate does not run a copy's tests, so run them by path:

```bash
export MODEL=sham_mine SIMULATION=micro-uchuu-ascii-horizontal
make generate validate-modules lint-parameters check-generated
make TEST_BUILD=yes
bash -ec 'for t in models/sham_mine/modules/_tests/test_unit_*.c \
  models/sham_mine/modules/*/_tests/test_unit_*.c; do tests/unit/run_tests.sh "$t"; done'
bash -ec 'for t in models/sham_mine/modules/*/_tests/test_integration_*.py; do python3 "$t"; done'
export SIMULATION=mini-millennium-horizontal
make TEST_BUILD=yes
python3 models/sham_mine/modules/_tests/test_integration_sham_history_pipeline.py
unset MODEL SIMULATION
make check-docs check-format
```

**Run it and see that the original is untouched.** Both packages must still build, the original's output must be unchanged, and nothing outside the new directory may differ:

```bash
make MODEL=sham_mine SIMULATION=micro-uchuu-ascii-horizontal
./mimic models/sham_mine/input/sham_mine_micro-uchuu-ascii-horizontal.yaml
make MODEL=sham SIMULATION=micro-uchuu-ascii-horizontal
./mimic models/sham/input/sham_micro-uchuu-ascii-horizontal.yaml
python3 scripts/compare_cross_format_identity.py output/reference/stars/sham \
  output/sham-micro-uchuu-ascii-horizontal/sham
git status --porcelain --untracked-files=all | grep -v ' models/sham_mine/' || true
find models/sham_mine -name __pycache__
```

The comparison must pass, and the last two commands must print nothing, except a `scripts/fuzz_pipeline.py` line if you changed it for the copy. The copy's own output has every column of the reference, also after it has gained properties: `python3 output/compare_outputs.py output/reference/stars/sham.hdf5 output/sham_mine-micro-uchuu-ascii-horizontal/sham.hdf5`.

## What the Tests and the Gate Do Not Cover

A new module is covered only where you add it. `make tests-snapshot-global-sham` runs the test files it lists by path, so an unlisted test never runs; the `tests`, `tests-unit` and `tests-integration` targets do not register the model tests of horizontal packages. The distributed identity gate (`make tests-distributed`, which needs MPI) runs the modules listed in `forest_blocks_sham.yaml`, and the fuzzer samples the modules it discovers but checks only that a run does not fail, not that it is right. Nothing here validates a result against observations.

## Two Extensions That Are Not Built

**An orphan model** replaces the survival module and changes which rows are candidates (recipe 3). Beyond that code it has to own the rows it keeps: how long they survive; their positions and velocities, which the core leaves where the subhalo was last seen; changes of host; and the value of their rank property. It also needs its satellite fractions and its small-scale clustering validated against observations or a higher-resolution run, at more than one resolution, because the orphans it keeps stand in for what the resolution lost.

**Conditional matching** assigns a second property at fixed mass, such as colour or star formation rate. It runs after a first matcher, reuses the ranking within bins of the first mass, and needs a conditional target (the distribution of the second property at given mass) and its own validation.
