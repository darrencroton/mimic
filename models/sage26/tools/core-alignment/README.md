# Core-alignment set

## Purpose

The core-alignment set is a series of six patches that make Mimic reproduce the core-level choices of SAGE26 v1.0.1 (commit `d71022d`): its cosmic-time integrator, its written `dT`, its substep count, its float storage of halo state, its written halo values and its float `dT` in the physics. Mimic's core keeps its own behaviour in each of these on purpose (see `items.md`); the set exists only to measure parity, so that the `sage26` package can be compared with SAGE26 on a Mimic whose remaining core differences from SAGE26 have been switched to SAGE26's behaviour.

Measured result. With the six patches applied to Mimic at commit `076818727a99` (the vertical driver, one process, the package's run file `models/sage26/input/sage26_mini-millennium.yaml` unchanged) and the output compared by [`../compare_sage26.py`](../compare_sage26.py) with the T1 reference, SAGE26 v1.0.1's own output on mini-Millennium in its default configuration, the verdict is `pass` with no failed threshold: at each of T1's eight snapshots (63, 37, 32, 27, 23, 20, 18 and 16) every galaxy is matched one to one (187,833 galaxies in all) and all 80 compared properties (74 float, the four history arrays among them, and 6 integer) are bit-identical for every galaxy, 640 property-snapshots of 640. Run with every snapshot from 8 to 63 written and compared (a report-only comparison, `pass (not T1-eligible)`), all 4,480 property-snapshots are bit-identical. Without the set the same comparison fails 242 thresholds. `items.md` gives each patch's contribution, measured by leaving it out.

The set is applied only in a disposable clone, never in a checkout anyone works in, and the result is never merged. Nothing in it is a proposal to change Mimic.

## The Patches

`series` lists the patches in application order; `series.sha256` pins each by its SHA-256. Each patch begins with a header comment stating the SAGE26 v1.0.1 behaviour it reproduces, the Mimic behaviour it replaces, what it changes, and what it would change in other packages. Together they change five files: `Makefile`, `src/core/init.c`, `src/core/halo_evolution.c`, `src/core/inheritance.c` and `src/io/output/util.c`.

| # | Patch | What it does |
|---|---|---|
| 02 | `02-cosmic-time.patch` | Computes the cosmic-time table with GSL's `gsl_integration_qag`, as SAGE26 does, instead of the core's adaptive Simpson rule; the build then needs GSL. |
| 03 | `03-written-dt.patch` | Writes `dT` rounded through float, as SAGE26 does; the stored double `dT` is unchanged. |
| 04 | `04-substep-count.patch` | Replaces the run file's substep count with SAGE26's rule, N = min(30, max(10, ceil(10 dT / t_dyn))), from the central's float-rounded interval and its stored `Rvir` and `Vvir`. |
| 05 | `05-float-halo-state.patch` | Rounds each store of `Mvir`, `deltaMvir`, `Rvir`, `Vvir`, `Vmax` and the infall values through float, as SAGE26 stores them. |
| 07 | `07-written-halo-values-stacked.patch` | Writes `MostBoundID` (as its absolute value), `Spin`, `VelDisp`, `Rvir` and `Vvir` from the host halo for every row, as SAGE26's writer does; it applies only after 03. |
| 11 | `11-float-dt-physics.patch` | Rounds every row's `dT` through float for the module pipeline, as the physics of SAGE26 reads its float `dT`, and restores the double afterwards. |

Each rounding of the interval belongs to one item: 03 rounds the written `dT`, 04 the interval of the substep count, 11 the interval the physics reads. `items.md` documents each item in full: the core difference, the SAGE26 v1.0.1 code it mirrors, the Mimic code it changes, its measured contribution and its dependencies.

Retired items keep their numbers, so the numbering has gaps. Their patches are kept unchanged in `retired/` and are never applied: 01, 06, 08, 09 and 10, whose differences SAGE26 v1.0.1 removed, and 12, whose difference remains in Mimic's code but changes no compared value. `items.md` explains each under *Retired*.

## Format

- One patch per item, named `NN-<slug>.patch`, where `NN` is a two-digit sequence number and `<slug>` is lower-case letters, digits and hyphens (for example `02-cosmic-time.patch`). A new item takes the next free number; a retired item's number is not reused.
- Each patch's header comment is placed before the first `diff --git` line, which `git apply` ignores.
- `series` lists the patch file names in application order, one per line. Blank lines name no patch; any other line must be a bare `NN-<slug>.patch` (no directory, no carriage return).
- `series.sha256` lists, for each `series` entry in the same order, one line `<64 lower-case hex>  <name>`: the patch file's SHA-256, two spaces and its name (the format `shasum -a 256` prints and `shasum -a 256 -c series.sha256` checks from this directory).
- The patches, `series` and `series.sha256` live in this directory; retired patches live in `retired/`.

## Applying the Set

`apply.sh` is POSIX `sh`. Run it from the root of a disposable clone that is on a throwaway branch or a detached HEAD and is fully clean:

```sh
sh models/sage26/tools/core-alignment/apply.sh
```

- It refuses with exit status 2, applying nothing, when the clone is not clean (`git status --porcelain --untracked-files=all --ignore-submodules=none` prints anything: any change to a tracked file, or any untracked file that is not ignored), when it is not run from the clone's root, or when its branch is `integration/sage26` or `main`. A detached HEAD is allowed; any other failure to read the branch is refused.
- Before applying anything it reads `series` and `series.sha256` and refuses with exit status 2, naming the line or entry, unless every non-blank line of either file is well formed, the two files name the same patches in the same order, and each patch file's SHA-256 equals its `series.sha256` line.
- It applies each patch named in `series`, in order, with `git apply --index`, so the changes are staged. It commits nothing.
- If any patch fails, it restores the clone to its starting commit with `git reset --hard HEAD` and exits 2 naming the patch. The reset discards only what the script staged, because the whole clone was clean when it started.
- Otherwise it prints one line `<SHA-256>  <name>` per applied patch, which must equal `series.sha256` line for line, and exits 0. With an empty `series` and an empty `series.sha256` it applies nothing, says so, and exits 0.

A parity measurement with the set:

1. Make a disposable clone of the commit to measure, checked out detached: `git clone --shared --no-checkout <repository> <clone>`, then `git -C <clone> checkout --detach <commit>`.
2. From the clone's root, before creating any untracked file, run `sh models/sage26/tools/core-alignment/apply.sh`. It must exit 0 and print six digest lines equal to `series.sha256`. Links the repository ignores (the mini-Millennium `snapshots` link, `mimic_venv`) do not make the clone unclean.
3. Commit the staged changes in the clone only. That commit is never pushed and never merged.
4. Build with `make MODEL=sage26 SIMULATION=mini-millennium` (GSL must be installed, for patch 02) and run the vertical run file `models/sage26/input/sage26_mini-millennium.yaml` unchanged.
5. Compare the run with the T1 reference using `models/sage26/tools/compare_sage26.py` with `--partitions 8` at its default snapshots (see [`../README.md`](../README.md)).

To measure one item's contribution, leave it out: in the clone, write `series` and `series.sha256` for the other patches, commit them in the clone (`apply.sh` refuses a dirty tree), and apply as above. 07 needs 03 before it; to leave 03 out, 07 needs a variant with the same added lines on the unpatched `prepare_halo_for_output`, kept outside the repository.

The set has been measured under the vertical driver in one process only. A patch whose context no longer matches a later commit makes `apply.sh` fail at that patch and restore the clone; the patch must then be remade against the new code, its header kept, and `series.sha256` updated.
