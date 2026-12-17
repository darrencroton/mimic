# Core-alignment set

## Purpose

The core-alignment set is a series of four patches that make Mimic reproduce core-level choices of SAGE26 v1.1.2 (tag `v1.1.2`, commit `5523e99d`): its cosmic-time integrator, its substep count, its float storage of halo state and its written halo values. Mimic's core keeps its own behaviour in each of these on purpose (see `items.md`); the set exists only to measure parity, so that the `sage26` package can be compared with SAGE26 on a Mimic whose remaining core differences from SAGE26 have been switched to SAGE26's behaviour.

Measured result: none yet against SAGE26 v1.1.2. No comparison of the `sage26` package with SAGE26 v1.1.2's output has been made with this set, and no item's contribution has been measured against the v1.1.2 reference. `items.md` gives each item's expected effect from reading SAGE26 v1.1.2's code, which a measurement must confirm.

History, measured against SAGE26 v1.0.1 (commit `d71022d`) and kept only as that history: with the six patches of the set written for v1.0.1 (02, 03, 04, 05, 07 stacked on 03, and 11) applied to the Mimic commit that set was written for, the vertical driver in one process and the package's run file `models/sage26/input/sage26_mini-millennium.yaml` unchanged, the output compared by [`../compare_sage26.py`](../compare_sage26.py) with SAGE26 v1.0.1's own output on mini-Millennium in its default configuration gave `pass` with no failed threshold: at each of the eight snapshots 63, 37, 32, 27, 23, 20, 18 and 16 every galaxy was matched one to one (187,833 galaxies in all) and all 80 compared properties were bit-identical for every galaxy, 640 property-snapshots of 640; with every snapshot from 8 to 63 written and compared, all 4,480 property-snapshots were bit-identical. Without the set the same comparison failed 242 thresholds. These figures say nothing about SAGE26 v1.1.2.

The set is applied only in a disposable clone, never in a checkout anyone works in, and the result is never merged. Nothing in it is a proposal to change Mimic.

## The Patches

`series` lists the patches in application order; `series.sha256` pins each by its SHA-256. Each patch begins with a header comment stating the SAGE26 v1.1.2 behaviour it reproduces, the Mimic behaviour it replaces, what it changes, what it would change in other packages, and, as history, what differs from the patch written for SAGE26 v1.0.1. Together they change five files, each patch its own: `Makefile` and `src/core/init.c` (02), `src/core/halo_evolution.c` (04), `src/core/inheritance.c` (05) and `src/io/output/util.c` (07).

| # | Patch | What it does |
|---|---|---|
| 02 | `02-cosmic-time.patch` | Computes the cosmic-time table with GSL's `gsl_integration_qag`, as SAGE26 does, instead of the core's adaptive Simpson rule; the build then needs GSL. |
| 04 | `04-substep-count.patch` | Replaces the run file's substep count with SAGE26's rule, N = min(30, max(10, ceil(10 dT / t_dyn))), from the central's double interval and its stored `Rvir` and `Vvir`. |
| 05 | `05-float-halo-state.patch` | Rounds each store of `Mvir`, `deltaMvir`, `Rvir`, `Vvir`, `Vmax` and the infall values through float, as SAGE26 stores them. |
| 07 | `07-written-halo-values.patch` | Writes `MostBoundID` (as its absolute value), `Spin`, `VelDisp`, `Rvir` and `Vvir` from the host halo for every row, as SAGE26's writer does. |

Dependencies: 04 depends on 05, because the count reads the central's stored `Rvir` and `Vvir`, which 05 rounds through float as SAGE26 stores them. No other item depends on another. Because each patch changes files no other patch changes, any subset of the series applies; the order in `series` is application order only. `items.md` documents each item in full: the core difference, the SAGE26 v1.1.2 code it mirrors, the Mimic code it changes, its dependencies, and its measured contribution (none yet against v1.1.2, with the v1.0.1 figures kept as history).

Known core differences that no item covers: for a FoF group at a simulation's first snapshot, whose central has no previous snapshot and so a zero interval, SAGE26 v1.1.2 adds the infall to the central once and runs zero substeps (`src/core_build_model.c:501-504`), while Mimic runs its substeps over the zero interval, with or without 04. The written `dT` of such a row differs too: SAGE26 v1.1.2 stores and writes 0 (`src/core_build_model.c:439`, `src/io/save_gals_hdf5.c:995`), while Mimic writes the row's -1 sentinel unconverted; this is not the association residual that would reopen 03. Neither difference arises on mini-Millennium, whose trees hold no halo before snapshot 8, and both do on micro-Uchuu. `items.md` gives them under *Considered and Not in the Set*; covering either would be a new item, which the set does not hold.

Retired items keep their numbers, so the numbering has gaps. Their patches are kept unchanged in `retired/` and are never applied: 01, 06, 08, 09 and 10, whose differences SAGE26 v1.0.1 removed; 12, whose difference remains in Mimic's code but changed no value compared against v1.0.1; and 03 (the written `dT`) and 11 (the float `dT` in the physics), whose differences SAGE26 v1.1.2 removed by holding `dT` in double. The retirement of 03 and 11 rests on reading SAGE26 v1.1.2's code, not on a measurement, and is unconfirmed until measured: a residual found by measurement (for example a one-ulp difference in the written `dT` from the association of `dT * UnitTime_in_s / SEC_PER_MEGAYEAR`) reopens 03 as a re-base. `items.md` explains each under *Retired*.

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

- It refuses with exit status 2, applying nothing, when the clone is not clean (`git status --porcelain --untracked-files=all --ignore-submodules=none` prints anything: any change to a tracked file, or any untracked file that is not ignored), when it is not run from the clone's root, or when its branch is `integration/sage26`, `main`, `integration/sage26-v112`, `landing/sage26-v112` or any branch under `campaign/sage26-v112/`. A detached HEAD is allowed; any other failure to read the branch is refused.
- Before applying anything it reads `series` and `series.sha256` and refuses with exit status 2, naming the line or entry, unless every non-blank line of either file is well formed, the two files name the same patches in the same order, and each patch file's SHA-256 equals its `series.sha256` line.
- It applies each patch named in `series`, in order, with `git apply --index`, so the changes are staged. It commits nothing.
- If any patch fails, it restores the clone to its starting commit with `git reset --hard HEAD` and exits 2 naming the patch. The reset discards only what the script staged, because the whole clone was clean when it started.
- Otherwise it prints one line `<SHA-256>  <name>` per applied patch, which must equal `series.sha256` line for line, and exits 0. With an empty `series` and an empty `series.sha256` it applies nothing, says so, and exits 0.

A parity measurement with the set:

1. Make a disposable clone of the commit to measure, checked out detached: `git clone --shared --no-checkout <repository> <clone>`, then `git -C <clone> checkout --detach <commit>`.
2. From the clone's root, before creating any untracked file, run `sh models/sage26/tools/core-alignment/apply.sh`. It must exit 0 and print four digest lines equal to `series.sha256`. Links the repository ignores (the mini-Millennium `snapshots` link, `mimic_venv`) do not make the clone unclean.
3. Commit the staged changes in the clone only. That commit is never pushed and never merged.
4. Build with `make MODEL=sage26 SIMULATION=mini-millennium` (GSL must be installed, for patch 02) and run the vertical run file `models/sage26/input/sage26_mini-millennium.yaml` unchanged.
5. Compare the run with the reference using `models/sage26/tools/compare_sage26.py` with `--partitions 8` at its default snapshots (see [`../README.md`](../README.md)).

To measure one item's contribution, leave it out: in the clone, write `series` and `series.sha256` for the other patches, commit them in the clone (`apply.sh` refuses a dirty tree), and apply as above. Leaving 05 out also changes what 04 reads, since 04 depends on it.

The set as it stands has not been measured. A patch whose context does not match a later commit makes `apply.sh` fail at that patch and restore the clone; the patch must then be remade against the new code, its header kept, and `series.sha256` updated.

## Controls

`controls.sh` checks `apply.sh` against known-good and known-bad cases: inputs built so that what `apply.sh` must do is known in advance. Run it from anywhere inside a checkout of the repository:

```sh
sh models/sage26/tools/core-alignment/controls.sh
```

It controls the `apply.sh` of the commit the checkout's `HEAD` names, not of the checkout's working tree, and writes nothing in the checkout. Every case runs in its own new clone of that commit, made as above (`git clone --shared --no-checkout`, then, before any checkout, `git sparse-checkout set --no-cone '/*' '!/docs/dev/'`, then `git checkout --detach <commit>`, then a scratch branch made with `git checkout -B`), and runs the clone's own committed `apply.sh`. A case that changes `series`, `series.sha256` or a patch commits the change in its clone, with a clone-local identity and hooks disabled (`-c core.hooksPath=/dev/null`); nothing leaves the clone. The clones, each case's stdout, stderr and logs, and the files the cases plant go under one new directory made with `mktemp -d` under `$TMPDIR` (or `/tmp`); the script refuses one that lies inside a git repository, prints its path first and removes nothing (a sparse clone is about 60 MB, so a run leaves about 2 GB to clear by hand). A run takes about two minutes.

It prints the commit, the directory, the `patch` tool and its version line, then one line per case, `MET`, `MISSED` (`apply.sh` did not do what the case expects) or `ERROR` (the case could not be built or judged), then the count met. It exits 0 only when every case is met, 1 when any case is missed or in error, and 2 when it cannot start (an argument given, no `git`, `sh` or `patch`, no hash tool, a series of fewer than two entries, or an unusable temporary directory).

The known-goods:

| Case | What it checks |
|---|---|
| `good-apply` | `apply.sh` exits 0 with nothing on stderr, prints its applied line followed by `series.sha256`'s lines exactly, leaves `HEAD` where it was, every change staged and no untracked file, and an index whose tree (`git write-tree`) equals, by hash, the tree a second clone gives with `patch -p1 -F0` applied to each patch in `series` order and `git add -A`. In the second clone every line `patch` prints (stdout and stderr) must be a plain `patching file` line, no `.orig` or `.rej` file may be left, and the only untracked files before `git add -A` must be those the series creates; a patch holding a mode, rename, copy, deletion or binary record, any of which `patch -p1` would not reproduce, makes the case an error. |
| `good-empty-series` | With an empty `series` and an empty `series.sha256` committed, `apply.sh` exits 0, prints `apply.sh: series is empty; nothing applied` and leaves the clone as it was. |

Each known-bad plants one fault and expects exit 2, nothing on stdout, the refusal's whole message as `apply.sh` states it (where `git`, a hash tool or `cd` prints its own message first, the message must be the last line of stderr and its only line that starts `apply.sh:`), and the clone exactly as before the run: its `HEAD` and branch, its index tree, the tree of its working tree as `git add -A` would stage it (built in a separate index) and its `git status --porcelain` output. A fault in `series`, `series.sha256` or a patch is committed in the clone first, so the clean-tree refusal cannot answer for it. The faults:

| Case | Fault | Expected refusal |
|---|---|---|
| `bad-arguments` | an argument given | `takes no arguments` |
| `bad-no-hash-tool` | `PATH` an empty directory, so neither tool is found | `neither sha256sum nor shasum is available` |
| `bad-script-dir` | `$0` names a directory that does not exist (the script read with `.` by a shell given that `$0`) | `cannot locate the script directory` |
| `bad-missing-series` | `series` moved away | `series file not found: <path>` |
| `bad-missing-digests` | `series.sha256` moved away | `digest file not found: <path>` |
| `bad-not-a-worktree` | run from a new empty directory outside every git repository, which must still be empty afterwards | `not inside a git worktree` |
| `bad-not-root` | run from the clone's `models/` | `run from the root of the worktree (<root>)` |
| `bad-branch-unreadable` | `HEAD` names the invalid branch `a..b` (the planted `HEAD` file must be unchanged; the clone is compared after it is restored) | `cannot determine the branch: git symbolic-ref -q HEAD exited <status>` |
| `bad-branch-integration-sage26`, `bad-branch-main`, `bad-branch-integration-sage26-v112`, `bad-branch-landing-sage26-v112`, `bad-branch-campaign-sage26-v112` | the branch `integration/sage26`, `main`, `integration/sage26-v112`, `landing/sage26-v112` or `campaign/sage26-v112/controls-case`, set by name alone | `refusing to run on branch '<branch>'` |
| `bad-status-fails` | the index file replaced by text, so `git status` fails while the branch can still be read (the planted index must be unchanged; the clone is compared after it is restored) | `git status failed` |
| `bad-dirty-tracked`, `bad-dirty-untracked` | a change to a tracked file, or an untracked file, not committed | `worktree is not clean; commit or discard changes first` |
| `bad-unreadable-series`, `bad-unreadable-digests` | the file a committed symbolic link to a file outside the clone that nobody may read | `series file is not readable: <path>`, `digest file is not readable: <path>` |
| `bad-malformed-series-line`, `bad-malformed-series-slug` | `series` line 2 given a directory, or an upper-case letter in its slug | `series line 2 is not a bare NN-<slug>.patch: '<line>'` |
| `bad-malformed-digest-line`, `bad-malformed-digest-length`, `bad-malformed-digest-name` | `series.sha256` line 2's digest upper-cased, or one character short, or its name given a directory | `series.sha256 line 2 is not '<64 lower-case hex>  NN-<slug>.patch': '<line>'` |
| `bad-count-mismatch` | `series.sha256` without its last line | `series names <n> patch(es) but series.sha256 has <n - 1> line(s); nothing applied` |
| `bad-entry-mismatch` | `series.sha256` lines 1 and 2 swapped | `series entry 1 (<name>) does not match series.sha256 line 1 (<line>); nothing applied` |
| `bad-missing-patch` | entry 2's patch moved away | `series entry 2 (<name>): file not found; nothing applied` |
| `bad-unreadable-patch` | entry 2's patch a committed symbolic link to a file nobody may read | `series entry 2 (<name>): could not compute its SHA-256; nothing applied` |
| `bad-digest-mismatch` | the first byte of entry 2's patch changed, its digest line kept | `series entry 2 (<name>): SHA-256 <digest of the changed file> does not equal series.sha256's <pinned digest>; nothing applied` |
| `bad-patch-fails` | the series followed by its first entry again, `series.sha256` to match: every entry applies, then the repeated one, already applied, does not apply again; the clone must show all of them undone | `patch failed: <first entry>; worktree restored to its starting commit` |
| `bad-patch-digest-fails` | the first entry, then a patch whose only record renames the patch file itself, so its SHA-256 cannot be computed after it applies | `patch failed: <name> (could not compute its SHA-256); worktree restored to its starting commit` |
| `bad-restore-fails` | the repeated-entry series with a `git` on `PATH` that refuses `git reset` and passes every other command to `git`; the restore must be tried once, `HEAD` must not move, and the staged changes must be, blob for blob, those `patch -p1` gives | `patch failed: <first entry>; restoring the worktree FAILED (git reset --hard HEAD), it may hold staged changes` |

Two of `apply.sh`'s refusals have no case, because no input reaches them alone: `cannot read the series file` and `cannot read the digest file` follow a readability check of the same file, so they need the file to become unreadable between that check and its read; and `applied <count> of <n> series entries` cannot arise, because every pass of the applying loop either counts its entry or exits, so the count always equals the number of entries, whether the restore that follows it succeeds or fails.
