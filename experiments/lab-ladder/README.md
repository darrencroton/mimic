# The Ladder

The ladder builds galaxy formation up one step at a time: each rung is a Mimic run that builds on the rung before it, until the last rung is the shipped model. It is climbed with two model packages (`sage16`, then `sage26`) on three boxes: mini-Millennium, Millennium and mini-Uchuu. A `sage16` rung adds one group of physics modules, and the first adds none. The `sage26` rungs run the shipped pipeline whole: the join rung sets the five switches under `classic_switches` in `ladder.yaml` to their classic values, ram-pressure stripping among them, and uses a fixed time step; the classic rung restores the shipped time-step keys; and each later rung restores one group of switches, ram-pressure stripping last. Beside the rungs, each box has one more run, the join control, which is not a rung ([The join control](#the-join-control)). This directory holds everything needed to make its run files, runs, tables and figures again.

Every command below is run from the repository root.

## The rungs

There are 18 rungs, 11 of `sage16` and 7 of `sage26`. Each is named `<package>-<place>-<what it adds>`, and the part before the first hyphen is its model package. A `sage16` rung adds the modules of one group (the empty rung adds none), in the shipped order, with the parameters the group lists; a `sage26` rung runs the shipped `sage26` pipeline whole: the join rung holds the switches under `classic_switches` at their classic values with a fixed time step, the classic rung restores the shipped time-step keys, and each later rung restores one group of switches to their shipped values. The last rung of each package is the package's shipped run file for the box, apart from the keys that are a rung's own: its tree-file range, output directory and output snapshots.

| Rung | What it adds to the rung before it |
|---|---|
| `sage16-00-empty` | nothing: no physics module, the halos alone |
| `sage16-01-infall` | infall and satellite stripping (`sage_prepare_infall_budget`, `sage_apply_infall`, `sage_satellite_stripping`) |
| `sage16-02-cooling` | cooling (`sage_calculate_cooling_budget`, `sage_apply_cooling`) |
| `sage16-03-star-formation` | the disk scale radius, star formation with its supernova, and metal enrichment (`sage_set_disk_scale_radius`, `sage_calculate_star_formation`, `sage_apply_star_formation_supernova`, `sage_apply_metal_enrichment`) |
| `sage16-04-reionization` | reionization (`sage_reionization`) |
| `sage16-05-supernova` | supernova feedback (`sage_calculate_supernova_feedback`) |
| `sage16-06-reincorporation` | reincorporation of ejected gas (`sage_reincorporation`) |
| `sage16-07-mergers` | the merger clock, mergers and disruption, and starburst feedback in mergers (`sage_initialise_merger_clock`, `sage_resolve_mergers_and_disruption`, `sage_starburst_feedback`) |
| `sage16-08-black-holes` | the quasar mode in mergers (`sage_quasar_mode`) |
| `sage16-09-disk-instability` | disk instability, with its quasar mode and starburst feedback (`sage_disk_instability`, `sage_quasar_mode`, `sage_starburst_feedback`) |
| `sage16-10-radio-mode` | radio-mode heating (`sage_radio_mode_heating`): the shipped `sage16` model |
| `sage26-00-join` | the shipped `sage26` pipeline with `CGMrecipeOn`, `EnhancedStarFormationOn`, `SFprescription`, `FIREmodeOn` and `RamPressureStrippingOn` at their classic values, `0`, and a fixed time step (`TimestepScheme: fixed`, without `MinDynamicSubsteps` and `MaxDynamicSubsteps`) |
| `sage26-01-classic` | the shipped time-step keys |
| `sage26-02-cgm` | `CGMrecipeOn` |
| `sage26-03-molecular` | `SFprescription` |
| `sage26-04-fire` | `FIREmodeOn` |
| `sage26-05-bursts` | `EnhancedStarFormationOn` |
| `sage26-06-ram-pressure` | `RamPressureStrippingOn`: the shipped `sage26` model |

`ladder.yaml` defines the rungs; this table describes them. The two structure switches of `sage26`, `ConcentrationOn` and `BulgeSizeOn`, are at their shipped values in every `sage26` rung, the join included, and so form no rung of their own.

## The join control

The join compares the last `sage16` rung, `sage16-10-radio-mode`, with the first `sage26` rung, `sage26-00-join`. The join control, `sage26-00-join-control`, is one more run on every box, made to compare with both: it is the join rung's run file with three parameters set as `sage16` sets them for that box. It is a control of the join, not a rung, so it is not in the table above, and no rung is made from it.

- `FeedbackReheatingEpsilon` and `ReIncorporationFactor` take `sage16`'s shipped values for the box, from `models/sage16/input/sage16_<box>.yaml`.
- `RadioModeEfficiency` takes `sage16`'s shipped value for the box times the box's `hubble_h` (`simulation.cosmology.hubble_h` in `simulations/<box>/simulation_info.yaml`), because the Bondi-Hoyle accretion rate of `sage26` is divided by `hubble_h` and that of `sage16` is not: `sage26` is normalised by `RadioModeEfficiency / h` and `sage16` by `RadioModeEfficiency` as it is. The product is computed in decimal arithmetic from the two values as written, and written as a plain decimal with no redundant fractional zeros and at least one digit after the decimal point.

With the shipped run files of this repository the three values are 3.0, 0.15 and 0.0584 on mini-Millennium and Millennium (h = 0.73), where the radio value is the join rung's own, so the control differs from the join rung in two parameters; and 3.0, 0.15 and 0.054192 on mini-Uchuu (h = 0.6774), where it differs in all three. The join rung's values are 2.9, 0.19 and 0.0584 on every box.

`ladder.yaml` states the control under `join_control`: its name, the rung it is made from (the join rung), the package whose shipped values it takes (`sage16`), and a rule for each parameter, `shipped` or `shipped_times_hubble_h`. It states no value: `generate.py` derives each one when it writes the run file, `runfiles/<box>/sage26-00-join-control.yaml`. A ladder without `join_control` has no join control, and every step works without it once its join-control run files, `runfiles/<box>/sage26-00-join-control.yaml`, are moved to `archive/`, as any run file the ladder does not name must be. A join-control run left in a work directory used again, `runs/<box>/sage26-00-join-control/`, is then no run of the ladder, which the command and the reducer refuse: move it to `archive/` too, or use another work directory.

Each step handles the control as follows:

- **Check.** `checks.py join-control BOX`, in the `check-runfiles` step, passes only when the control's run file equals the join rung's in every key but its output directory and the three parameters, its output directory is its own (`experiments/lab-ladder/work/runs/<box>/sage26-00-join-control/output`), its `model.name` and `simulation.name` are the join rung's package and the box, and each parameter equals the value its rule gives, compared as decimals. Its JSON lists each of the three parameters whose value differs from the join rung's, with both values. The `check-runs` step checks the control's run with `verify-run`, as it does every run.
- **Run.** `drive.py run` makes it with the rungs of its box, in `runs/<box>/sage26-00-join-control/` in the work directory.
- **Tables.** `reduce.py` writes its five tables of a rung under `tables/<box>/sage26-00-join-control/`, and four more per box: `join_control_match.csv` and `join_control_match_bins.csv` compare it with `sage16-10-radio-mode` as the join tables compare the join rung; `join_vs_control_match.csv` and `join_vs_control_match_bins.csv` compare it with the join rung. `SCHEMA.md` gives their columns and their place in `gaps.csv`.
- **Figures.** `plot.py` draws it in the `sage26` panels of `smf_ladder`, `shmr_ladder` and `sfrd_ladder`, beside the join rung, as a reddish-purple dash-dot-dot line with square markers, and names it in their captions. `budget_ladder`, whose axis is the rungs, does not draw it. A box without its tables is drawn without it, and the captions say so.

## What you need

**A clean checkout of this repository**, with no modified tracked file outside `experiments/lab-ladder/`, the only files the build reads. A build records the commit it was made from; one made while such a file is modified is never kept by a later invocation, so commit first. A checkout has one build tree and one work link, so every invocation in it shares the same builds and runs. One build at a time is made in a checkout: a second `ladder.py` or `drive.py build` waits for the first and says so, and an invocation keeps, instead of making it again, any build another invocation finished after it began, when that build can be kept (below). Do not run two `ladder.py` commands on one work directory at once: each would plan and run the same runs. A work directory belongs to one checkout: the build lock is per checkout, so two checkouts, linked worktrees included, must not share a work directory.

**What Mimic needs to build**: git, a C compiler, `make`, libyaml and HDF5. See [Prerequisites](../../docs/USER-GUIDE.md#prerequisites) in the User Guide.

**A Python with four modules**: PyYAML, numpy, h5py and matplotlib. Mimic's `requirements.txt` gives the versions it is tested with. Either of these supplies them:

```bash
python -m pip install -r requirements.txt
python -m pip install PyYAML numpy h5py matplotlib
```

Every step is run by the interpreter that runs `ladder.py`. The exception is `make`, which chooses its own Python to generate code: that of the activated virtual environment, else `mimic_venv/`, else `python3`. With a virtual environment activated the two are the same.

**A `snapshots` link for each box**, leading to the directory that holds its merger-tree files. The files are named `<tree_name>.<number>`, and `simulations/<box>/simulation_info.yaml` gives the name and the first and last numbers:

```bash
ln -s "$MINI_MILLENNIUM_TREES" simulations/mini-millennium/snapshots
ln -s "$MILLENNIUM_TREES" simulations/millennium/snapshots
ln -s "$MINI_UCHUU_TREES" simulations/mini-uchuu/snapshots
```

Only the boxes you name need one. The mini-Millennium trees can be downloaded as [Manual Setup](../../docs/USER-GUIDE.md#manual-setup) in the User Guide shows.

**Three directories, outside the repository**: a work directory for builds and runs, a product directory for the tables and a figures directory. The work directory must exist; the product directory must not hold `tables` yet and the figures directory must be empty.

```bash
mkdir -p "$WORK" "$PRODUCT" "$FIGURES"
```

The run files write through the link `experiments/lab-ladder/work`, which git ignores and the command makes. If it already points at another directory, name that directory as `--work`, or point it at the new one:

```bash
python experiments/lab-ladder/drive.py link --work "$WORK" --replace
```

**Enough disk and time.** To measure what a whole-box ladder takes of each on your own machine, run one rung on one tree file first (the work link and that pair's build must be there); `drive.py status` then shows its time, memory and output size, and `ladder.py` gives the work directory's free space in the heading of its `run` step:

```bash
python experiments/lab-ladder/drive.py run --box millennium --rung sage26-06-ram-pressure \
    --first-file 0 --last-file 0 --tag first
python experiments/lab-ladder/drive.py status
```

## The one command

See first what it would do. This reports every refusal the command would make before the first step, prints the command of every step, and changes nothing:

```bash
python experiments/lab-ladder/ladder.py all --work "$WORK" --product "$PRODUCT" \
    --figures "$FIGURES" --dry-run
```

Then make everything, on all three boxes:

```bash
python experiments/lab-ladder/ladder.py all --work "$WORK" --product "$PRODUCT" \
    --figures "$FIGURES"
```

Or on mini-Millennium alone, which is the place to start:

```bash
python experiments/lab-ladder/ladder.py all --work "$WORK" --product "$PRODUCT" \
    --figures "$FIGURES" --box mini-millennium
```

`--box` takes one or more boxes. `--jobs N` sets how many runs, and later how many reductions, go side by side; each run is one process, and their memory adds up.

The `reduce` step is given every run in the work directory but the shipped controls (`shipped-*`), whichever boxes are named, and it fails on one that is not complete. So the command refuses to start while any such run is failed, running or unreadable ([Clearing a run](#clearing-a-run)). The shipped controls of the boxes you name are judged before the first step as every run there is: the command refuses to start while one is failed, running or unreadable. A complete run of a rung or the join control that this invocation does not make enters the tables and figures unchecked, and the command warns of it by name. If it is a run of a box you did not name, name that box too, or use another work directory. A directory under `runs/` that is not a rung, the join control or a shipped control (`shipped-*`), or of no box of the ladder, as after a rung is renamed, or a link there that leads to no directory, makes the reducer refuse the whole product, so the command refuses it before the first step whatever its state: move it to `archive/`. The runs of a box you did not name are read as the reducer will read them, and refused for what it would refuse; the controls (`shipped-*`) there are passed over, as the reducer passes them over.

The first step that fails stops the command, which names the step and exits with a non-zero status: a failed step's own status is passed on, so a status of 2 can come from a step that refused (the driver, say) as well as from the command's own refusal before the first step. Standard error tells them apart: a refusal before the first step is printed as `refused:` lines, and a step that stopped the command as `stopped at step N of 8, NAME:` and its reason. An interrupt (Ctrl-C, SIGTERM or SIGHUP) is passed on to the step that is running, and the driver then stops its runs and records them as failed.

To continue after either, clear the runs that did not finish ([Clearing a run](#clearing-a-run)) and give the same command again. Complete runs are skipped, and a build is kept while its source and toolchain are unchanged.

## What each step writes

| Step | Command | What it writes, and where |
|---|---|---|
| `generate` | `generate.py` | The run files, `experiments/lab-ladder/runfiles/<box>/<run name>.yaml`. They are committed, so on a clean checkout nothing changes. |
| `check-runfiles` | `checks.py` | `checks.json` in the work directory: that each last rung is the shipped run file, that consecutive rungs differ by one group, and that each box's join control is the join rung with the ladder's three changes. |
| `link` | `drive.py link --work DIR` | The link `experiments/lab-ladder/work`, when it is absent. |
| `build` | `drive.py build` | `builds/<package>-<box>/` in the work directory: the executable, `build.log`, and `build.json` (the commit, whether a source file was modified, the toolchain, the exit status and the reason of a failure, the executable's digest, the start and end times). Only for the pairs whose build cannot be kept. |
| `run` | `drive.py run` | `runs/<box>/<run name>/` in the work directory: Mimic's `output/`, `run.log`, `run.json` (state, times, memory, digests) and `manifest.sha256`. |
| `check-runs` | `checks.py` | `checks.json` again, now with the verdicts on the runs after those on the run files: that each run is whole and is what its run file says, that an empty rung made no stars, and that each last rung has the content of its shipped control. It reads and hashes every run's output again on every invocation, one run after another. |
| `reduce` | `reduce.py` | `tables/` in the product directory. `tables/gaps.csv` lists every table of the full ladder that could not be made, such as those of a box that was not run. |
| `draw` | `plot.py` | The figures, in the figures directory, from the tables alone. |

Only the boxes listed under `shipped_controls` in `ladder.yaml` have shipped controls: runs of the shipped run files themselves, to compare the last rungs with.

A build's source is every tracked file outside `experiments/lab-ladder/`. A build is kept when its record shows that it succeeded with no source file modified, the toolchain is the one it was made with, its executable is the one recorded, and no source file differs from the commit it was built from. The toolchain is the C compiler `make` resolves for the pair (asked of `make` itself, so a `CC` given through `MAKEFLAGS` counts) and its version, the version of the `ld` on `PATH`, the macOS SDK's version, and the environment variables that change what `make` builds (`CC`, `CFLAGS`, `EXTRA_CFLAGS`, `LDFLAGS`, `EXTRA_LDFLAGS`, `USE-HDF5`, `USE-MPI`, `TEST_BUILD`, `MIMIC_TEST_BUILD`, `PKG_CONFIG_PATH`, `CPATH`, `LIBRARY_PATH`, `MACOSX_DEPLOYMENT_TARGET`, `MAKEFLAGS`); a linker chosen through a flag such as `-fuse-ld=` is not probed, and shows only as that flag. The plan says what differs, as in "the compiler is now ... and the build was made with ...". The record also names the libraries the executable links and the system, which are not compared. A build whose commit, modified state or modified content changed while `make` ran fails, and so does a run whose executable was replaced between its check and its start; once Mimic has started, a new build of its pair does not affect it. A stop (Ctrl-C, say) that arrives while the last record of a finished build or run is being written does not undo it. **A source file that git does not track goes unseen**: after adding one, commit it.

## Rerunning one step

`--dry-run` prints the exact command of every step, to be run from the repository root. These are the steps on mini-Millennium, with one of the `check-runs` step's checks, the `verify-run` of one run, shown for all of them:

```bash
python experiments/lab-ladder/generate.py
python experiments/lab-ladder/checks.py last-rung-is-shipped sage16 mini-millennium
python experiments/lab-ladder/checks.py one-group-apart sage16 mini-millennium
python experiments/lab-ladder/checks.py last-rung-is-shipped sage26 mini-millennium
python experiments/lab-ladder/checks.py one-group-apart sage26 mini-millennium
python experiments/lab-ladder/checks.py join-control mini-millennium
python experiments/lab-ladder/drive.py link --work "$WORK"
python experiments/lab-ladder/drive.py build --pair sage16:mini-millennium \
    --pair sage26:mini-millennium
python experiments/lab-ladder/drive.py run --box mini-millennium
python experiments/lab-ladder/checks.py verify-run \
    experiments/lab-ladder/work/runs/mini-millennium/sage16-05-supernova
python experiments/lab-ladder/reduce.py all --runs experiments/lab-ladder/work/runs \
    --out "$PRODUCT"
python experiments/lab-ladder/plot.py --product "$PRODUCT" --figures "$FIGURES"
```

To see whether the run files are up to date without writing them, or to make one run:

```bash
python experiments/lab-ladder/generate.py --check
python experiments/lab-ladder/drive.py run --box mini-millennium --rung sage16-05-supernova
```

`drive.py build` builds the pairs it is given, replacing their executables (it keeps instead a build that another invocation finished after it began, when that build can be kept), and the driver refuses complete runs made by another executable. Move those runs away first, as below.

For a run made again, `checks.py same-record RUN_DIR_A RUN_DIR_B` compares the two run records, provenance and measurements aside, and `checks.py same-content OUTPUT_A OUTPUT_B` the two runs' output.

## Clearing a run

Nothing here ever moves, overwrites or deletes a run directory. One that is failed, interrupted or unreadable, or that was made from another run file or by another executable than the present ones, is refused until you move it away. List them with their states and reasons:

```bash
python experiments/lab-ladder/drive.py status
```

Read `run.log` and the `reason` in `run.json`. A run still marked `running` either is running or was killed with its driver, and `status` says which from `driver.json`, the file a driver keeps in each run directory while the run is in progress: `running` while its driver is alive on this machine, `running (its driver is gone)` once it is not, `running (its driver is gone, and its Mimic is still running as pid N)` while a Mimic it started outlives it, which you stop yourself, and `running (no driver is recorded)` for a run whose directory has no `driver.json`, which you judge by hand. Each process is named by its id and the time it started, so a process that took the id of a killed one after a restart is not taken for it (where `ps` can tell their start). Move a run only once neither its driver nor its Mimic is running; for a run started on another machine `status` names that machine, and there you check by hand. Then move the directory, under a name not used there yet:

```bash
mkdir -p "$WORK/archive"
mv "$WORK/runs/mini-millennium/sage16-05-supernova" "$WORK/archive/sage16-05-supernova-failed"
```

Give the same `ladder.py` command again, and the run is made afresh.

## Clearing an extra run file

`runfiles/` holds only what `generate.py` writes, and `generate.py` fails on any other file there. The command names each one before it starts. Move it away, and give the same command again:

```bash
mkdir -p "$WORK/archive"
mv experiments/lab-ladder/runfiles/mini-millennium/mine.yaml "$WORK/archive/"
```

A run file that is missing or out of date needs nothing from you: the `generate` step writes it again. To add a rung, add it to `ladder.yaml`: its run file is then generated, and the rung is checked, built, run, reduced to tables (each listed in `gaps.csv` until it has run) and drawn like the others, the reducer and the plotter reading the same file. The reducer has the reservoirs of `sage16` and `sage26` only, so a rung of another package is refused before the first step.

## Continuing after a failed reduce or draw step

A step that fails can leave files behind, and neither step writes over them. The runs are complete and checked by then, so run only what is left.

When `reduce` failed, move its tables away, then reduce and draw. `reduce.py run` and `reduce.py all` must not be run on the same product directory at the same time, since both write under `tables`:

```bash
mkdir -p "$PRODUCT/archive"
mv "$PRODUCT/tables" "$PRODUCT/archive/tables-failed"
python experiments/lab-ladder/reduce.py all --runs experiments/lab-ladder/work/runs \
    --out "$PRODUCT"
python experiments/lab-ladder/plot.py --product "$PRODUCT" --figures "$FIGURES"
```

When `draw` failed, the tables are whole. Move the figures away, then draw:

```bash
mv "$FIGURES" "$FIGURES-failed"
mkdir "$FIGURES"
python experiments/lab-ladder/plot.py --product "$PRODUCT" --figures "$FIGURES"
```

The whole command can be given again instead, once the tables and the figures are moved away. It skips the complete runs but checks them all again.

## Where things are defined

- **The ladder**: `ladder.yaml` says which rungs there are, what each adds, the boxes, and the join control. It states structure and two kinds of value only, the classic values of the `sage26` switches (`classic_switches`) and a rung's own time-step settings (`timestep`, which only the join rung has); every module entry and every other parameter value comes from the shipped run files, `models/<package>/input/<package>_<box>.yaml`, and the join control's from those of `sage16` and the box's `hubble_h`.
- **The tables**: `SCHEMA.md`, in this directory, defines every table and column.
- **The checks**: `checks.py` defines each verdict, in the documentation of the function of that name. A verdict is `pass`, `fail` (the thing checked is wrong) or `error` (the check could not be made), and only `pass` lets the command go on.
- **The driver**: `drive.py` says, at its top, what it keeps for each build and run and when it refuses one.
- **The tests**: `python -m unittest discover -s experiments/lab-ladder/tests`.
