---
name: mimic-diagnostics-and-tooling
description: "Mimic's measurement toolbox - how to MEASURE instead of eyeball. Load when a task needs to inspect or quantify anything: validator exit codes (validate-modules, check-generated, lint-parameters, check-docs, check-format, make info), grepping MIMIC_RESULT markers from logs, memory leak reports and valgrind, inspecting HDF5 or binary galaxy output (h5ls, h5py, output_schema.json), NaN/Inf/range scanning, baseline comparison tools (compare_halos_comprehensive, baseline_rtol), the pipeline fuzzer (fuzz_pipeline.py), whole-run benchmarking (benchmark_mimic.sh), component-level CPU profiling and attribution (scripts/profiling), or git-history inspection recipes. This is the toolbox; for WHERE to look when something is broken, use mimic-debugging-playbook."
---

# Mimic Diagnostics and Tooling

Every claim about Mimic's behavior should rest on a measurement, and the repo ships most of the instruments. This skill catalogs them with interpretation guides, plus one composed inspector in this skill's `scripts/`.

## When to use / when NOT to use

Use for: picking and running the right instrument, interpreting its output.

Do NOT use for:
- Triage flow when something is broken (which instrument first, what the symptom means) — see the `mimic-debugging-playbook` skill.
- Writing/registering tests or baseline policy — see the `mimic-validation-and-qa` skill.
- Designing scientific evidence and tolerances — see the `mimic-scientific-method` skill.
- The bench's `benchmark` command and benchmark parameter sets (a model calibrated against observations, not a timing) — see the `mimic-calibration` skill.

## First actions

1. `make info` — the configuration instrument: compiler and its version line, selected MODEL/SIMULATION packages, full CFLAGS, YAML/HDF5/MPI detection (a library's version only when pkg-config finds it), the Python environment against `.python-version` and the `requirements.txt` pins (mismatches marked, from `scripts/report_python_env.py`), module/source counts. Read it before trusting any other measurement.
2. Capture, don't scroll: every long-running measurement goes to a file with its exit code recorded (`cmd > log 2>&1; echo rc=$?`).
3. Prefer the repo's own instruments (below) over hand-rolled scripts; compose only when nothing fits.

## 1. The validator battery

| Command | Measures | Exit codes / interpretation |
|---|---|---|
| `make validate-modules` | Module metadata schema + consistency | 1 schema error, 2 declared file missing, 3 dependency (unknown property / unused declared unit), 4 naming violation; 0 clean |
| `make check-generated` | Generated-code drift | Compares the `Source MD5:` hash embedded in each generated file against a recomputation from the YAML + generator; on failure prints the exact `make MODEL=<m> generate` fix. Never diff generated files by eye |
| `make lint-parameters` | Module parameter honesty | 1 = parameter used in C but not declared in `module_info.yaml` (error), 2 = declared but never used (warning), 0 clean. Runs automatically before every build |
| `make check-docs` | Markdown link/anchor integrity + leftover review markers | Non-zero lists each broken link/anchor with file:line |
| `make check-format` | clang-format + black + isort conformance | What CI enforces; fix with `./scripts/beautify.sh` |

## 2. Test markers as a diagnostic surface

Captured suite logs are machine-readable via the marker protocol (`mimic-validation-and-qa` owns the protocol):

```bash
rg -n "^MIMIC_RESULT: (FAIL|ERROR)" archive/test-logs/tests.log     # hard failures
rg -n "^MIMIC_RESULT: SKIP" archive/test-logs/tests.log             # READ EVERY REASON
rg -c "^MIMIC_RESULT: NA" archive/test-logs/tests.log               # full log only; see n/a=
rg -c "^MIMIC_RESULT: PASS" archive/test-logs/tests.log             # pass count sanity
```

A SKIP audit is a real measurement (NA is the not-applicable outcome, suppressed in summary mode, so a full log is where its reasons live): a guard checking a stale name once silently skipped the sage16 physics baseline test for weeks while suites reported green.

## 3. Memory measurement

- End-of-run leak report: `check_memory_leaks()` runs at exit and reports leaked block counts and MB per category (`MEM_GALAXIES`, `MEM_HALOS`, `MEM_TREES`, `MEM_IO`, `MEM_UTILITY`); a clean run logs "No memory leaks detected" under `--verbose`. Nonzero blocks at exit = leak; growth during a run is often design (`ProcessedHalos` grows with orphan count × snapshot depth; the galaxy pool bulk-resets per tree — see `mimic-architecture-contract`).
- **Run-end memory profile (added 2026-08-19): peak process RSS plus three measured terms** — `C`, the output buffer's realised capacity, and `G`, the galaxy pool's allocation high-water (with resident slot count and chunk slack), which are the two the horizontal driver's footprint is parametric in; plus `P`, the largest output population any one live buffer reached, which is what `MAX_HALO_ARRAY_SIZE` must be checked against. **Term `R` (added 2026-09-29), horizontal runs only:** `Retained generations R: at most K concurrently` plus `Retention pool resident: at most N B`, the peak count of snapshot generations the horizontal driver retained at once and the peak bytes resident across them (raw slabs with reader-owned arrays, aux, output buffers and galaxy pools), noted by `run_profile_note_retention()`; a vertical run reports `R` as `unmeasured`. Adjacent input peaks at two; gapped version 3 input higher (mini-Millennium at most three, because its longest descendant span is 2). The per-generation sizing that feeds `input.retention_memory_ceiling_mb` is logged under `--verbose` as `Snapshot N generation needs ... B`. **`C` and `P` are different measurements and must not be conflated** — `C` is a capacity, seeded by the rule both drivers share (input halos plus 5% headroom, at least 1,000 records) or grown past it, while `P` is a population; on the default vertical run they read 15,869 and 14,648. `P` is scoped to whatever buffer the driver keeps live: one snapshot under the horizontal driver, one tree under the vertical driver. Reported by `print_run_memory_profile()` (`src/util/run_profile.h`) from rank 0 at run end, **unconditionally — neither gated on `--verbose` nor suppressed by `--quiet`** (it saves, lowers and restores the log threshold around the block for exactly that reason), because a long run whose peak went unrecorded cannot be re-measured without repeating it. **Unit trap: this block reports GB = 1e9 B, while the allocator's own reports use MB = 1024²** — convert before comparing them. A term reads `unmeasured` rather than `0` when nothing sized that structure during the run. Peak RSS comes from `getrusage` (`ru_maxrss`: bytes on macOS, kilobytes on Linux — both branches verified against an independent measurement, Linux on RHEL 9 as of 2026-08-20) and is the number to trust: the tracked allocator's high-water cannot see a `realloc` that has to move its block, since `myrealloc_cat` subtracts the old allocation before calling libc.
- In-code instruments: `print_allocated()` / `print_allocated_by_category()` (`src/util/memory.h`) for point-in-time snapshots; `galaxy_pool_stats()` (`src/core/galaxy_pool.h`) for one pool's high-water, resident slots and chunk count.
- External: `valgrind --leak-check=full ./mimic <run.yaml>` (Developer Guide recipe) when the tracked allocator isn't enough (untracked/system allocations).
- Integration tests assert on the captured leak report via `check_no_memory_leaks(stdout)` from `tests/framework`.

## 4. Output inspection

**HDF5 quick looks** (structure first, values second):

```bash
h5ls -r output/sage16-mini-millennium/model_000.hdf5 | head -30
python3 - <<'EOF'
import h5py
with h5py.File("output/sage16-mini-millennium/model_000.hdf5") as f:
    print([m.decode() for m in f["RunProperties/EnabledModules"]["module_name"]])
    print({r["name"].decode(): r["value"].decode() for r in f["RunProperties/Parameters"][:6]})
    print({r["field_name"].decode(): r["units"].decode() for r in list(f["RunProperties/FieldMetadata"])[:6]})
EOF
```

(`RunProperties` also carries `EventContracts`, `Redshifts`, and `Version` — the full reproducibility record; the master file's group also holds the run's settings as attributes, the substep rule (`SubSteps`, `TimestepScheme`, `MinDynamicSubsteps`, `MaxDynamicSubsteps`) among them; see `mimic-run-and-operate`.)

**Binary**: always through the run's own `metadata/output_schema.json` via `plot/mimic-plot/output_schema.py` (`load_schema`, `dtype_from_schema(binary=True)`, `units_from_schema`).

**Composed inspector (this skill's `scripts/`)** — one command for "is this run output sane?":

```bash
mimic_venv/bin/python3 .agents/skills/mimic-diagnostics-and-tooling/scripts/inspect_run_output.py \
    <run_output_dir> --ranges tests/generated/property_ranges.json
```

Prints per-field min/max/NaN/Inf plus range-violation counts (sentinel-aware), and — critically — refuses to read any partition file whose header-implied size disagrees with the schema, reporting `SCHEMA MISMATCH` instead of garbage. That guard exists because mixed-era directories are real: `tests/data/output/baseline/binary/` contains intentionally frozen old-schema `model_uniquegalid_*` fixtures alongside current-schema files (verified 2026-07-04: the inspector loads 9265 records from the current file and correctly rejects the two frozen ones). Exit 0 clean, 1 on any finding.

**Framework loaders as instruments** (importable with `cd tests` or `sys.path` on `tests/`): `load_binary_halos`, `load_hdf5_halos`, `load_hdf5_run_properties`, `assert_hdf5_schema_layout(path, expected_format_version)` (version is required — state the one your input carries), `validate_no_nans` / `validate_no_infs` / `find_nonfinite(halos, max_examples=5)` (rich per-field NaN/Inf report), `validate_range` / `assert_range` — all in `tests/framework/data_loader.py`. A field with a second dimension, whatever its width (a three-element vector as much as a per-snapshot array), is checked element by element, and each example index is a `(row, column)` tuple instead of a row.

**Rate-phase runs.** A run with a rate phase writes `RunProperties/RateTransfers` (master and every per-file output) and `RunProperties/RateIntegration` (master only: settings attributes, a method string, integer step-statistics datasets); a run without one writes neither, so absence is the expected state for every shipped run file but those of `sage16rate` and `sage26rate`. The statistics are integers merged by sum and maximum, so two runs that should agree (drivers, task counts, chunk counts) are compared by reading the datasets and requiring exact equality, never a tolerance. A failed rate segment ends the run and leaves `<output_directory>/rate_failure_task<N>.txt` (plain text with exact hexadecimal floats; contents and triage in `docs/USER-GUIDE.md`, Troubleshooting); it is not removed by a later run, so compare its `mimic_version`, `git_commit` and `snapshot` lines with the run's before trusting it. To separate a bad law from the integrator, rerun with `modules.rate_integration.check_purity: true` (cause `impure_law` names the module and transfer). `make tests-rate` is the identity battery and `python3 tests/manual/run_rate_cost.py` (standard library only; it needs a built tree) runs the integrator-alone cost driver (`tests/manual/rate_cost.c`); both are manual, the second reports time per galaxy per law evaluation and workspace bytes per galaxy and exits non-zero when a stated bound misses.

## 5. Regression comparison tools

- `compare_halos_comprehensive(...)` (`tests/framework/comparison.py`): all-property, all-halo comparison with `rtol` / `atol` and a `warn_rtol` band that surfaces worst offenders as warnings without failing — the instrument behind the physics baseline test, reusable for any two same-schema outputs. A field with a second dimension, whatever its width (a vector or a per-snapshot array), is compared element by element by its dtype (float elements at the tolerances, integer elements exactly), each listed as `Halo {row} [{column}]`; a field whose shape differs between the two outputs fails without being compared.
- `convert/mimic-convert/tests/run_generalisation_acceptance.py` (`build-dump`, `dump`, `compare`, `compare-extras`, `exec`): the halo-level instrument. `dump` writes any vertical reader's view of a package (identity as (forest, rank), links as target ranks, exact payload bits) and `compare` proves a version 3 dataset says what that reading says; `--dataset-source-format` names the dataset header's format when it differs from the reader's, as for a Consistent-Trees ASCII dataset against its `lhalo_binary` conversion by `write_vertical_trees.py`. Its gate-level counterpart for galaxies is `tests/framework/parity_gate.py`, whose `GatePackage.vertical_dataset` (beside `horizontal_dataset`) points a gate's vertical side at a dataset outside the package, as `shin-uchuu`'s gate does.
- `baseline_rtol()` (`tests/framework/harness.py`): strict 1e-6 unless `MIMIC_BASELINE_RTOL` overrides (validated). Tolerance policy: `mimic-validation-and-qa` §6; design rationale: `mimic-scientific-method` §3.
- Fast regression measurement without the full suite: run the two baseline tests directly (`python3 tests/scientific/test_scientific.py`; `python3 models/sage16/modules/_tests/test_scientific_sage_physics_baseline.py`).
- `tests/generated/property_ranges.json` is the generated physical-range manifest (dict keyed by property name, entries carrying `range` and `sentinels`) — the metadata-driven core scientific test consumes it; so does the composed inspector above.

## 6. The pipeline fuzzer

`scripts/fuzz_pipeline.py` stress-tests the module system's validation and dispatch (not scientific correctness — it only checks exit codes and ERROR/FATAL lines):

```bash
python3 scripts/fuzz_pipeline.py --runs 200                     # random pipelines
python3 scripts/fuzz_pipeline.py --sampling valid-subset --hours 2
python3 scripts/fuzz_pipeline.py --seed 12345                   # replay one failure
```

Options: `--runs/--hours`, `--seed`, `--model`/`--simulation`, `--timeout` (120 s default), `--sampling random|valid-subset` (random stresses the validation boundary; valid-subset builds dependency-closed executable pipelines), `--strict` (count as failures the startup refusals its pattern recognises, counted apart otherwise), `--log-dir`, `--progress-every`. Failure artifacts (config + stdout/stderr + result) land under `archive/fuzz-logs/failures/<seed>/` — note `archive/` is a gitignored machine-local dir; create it if absent. Reach for the fuzzer after changes to dispatch, phase parsing, or pipeline validation.

Because Mimic refuses a `modules.parameters` key that no configured module reads, each fuzz config carries only the base run file's parameters that its modules declare (`dependencies.parameters`; none for the empty pipeline). A starburst module declares keys it reads only beside another module, so a run refused for unread keys is rerun once without exactly the keys named; the saved config is the rerun's, and a run still refused is a FAIL.

## 7. Benchmarking and CPU profiling

`./scripts/benchmark_mimic.sh [--verbose] [--compress] [--param-file FILE]` — clean-builds, times a full run (`/usr/bin/time`, platform-aware), and writes timestamped JSON under `benchmarks/` (gitignored machine-local symlink; results include git SHA, system, runtime, peak memory) beside the run's own log (`baseline_<stamp>.log`: Mimic's run memory profile, warnings and the timing report). Env vars: `MIMIC_FLAGS`, `EXTRA_CFLAGS` (e.g. `-O3 -march=native`), `EXTRA_LDFLAGS` (its link-step counterpart, e.g. `-flto` beside `EXTRA_CFLAGS=-flto`; both are recorded in the result JSON), `MAKE_FLAGS` (e.g. `USE-HDF5=no`), `MPI_RUN_COMMAND` (e.g. `mpirun -np 4`), `MIMIC_EXECUTABLE`, `BENCHMARK_DIR` (where the JSON and log go). Discipline: same machine, before AND after, for any performance-sensitive change; a faster generated test input exists via `make generate-test-inputs` + `--param-file build/generated/test_inputs/sage16/mini-millennium/core/test_binary.yaml`.

`scripts/benchmark_matrix.py` (run with `mimic_venv/bin/python3`; `--dry-run` first) wraps it over model × simulation × output mode (`final`/`all`) × rank count, one clean-built run at a time, for L-Halo binary and horizontal HDF5 inputs, and writes `benchmarks/matrix_<label>_<stamp>/summary.csv` with each run's files; a run it cannot measure is a failed row. Compare memory with `mimic_peak_rss_rank0_gb`, since `time_max_rss_mb` under MPI is only what `/usr/bin/time` accounts to the launcher, and treat a mini-Millennium timing as noise: the matrix is meant for whole boxes. What it refuses and what each column means: "Benchmarking" in `docs/DEVELOPER-GUIDE.md` and the script's module docstring.

`benchmark_mimic.sh` answers "how long does the run take". For **where the time goes**, use the CPU attribution harness in `scripts/profiling/` (**macOS only** — it depends on `/usr/bin/sample` for `file:line` call-graph annotations; `scripts/profiling/README.md` covers the absent Linux path). It samples a run, assigns every self-sample to exactly one component along the VISION ownership boundaries, and writes per-component, per-line, libm-payer and inclusive tables as JSON:

```bash
python3 scripts/profiling/nm_index.py                             # symbol -> source index (gitignored)
scripts/profiling/sample_runs.sh <run.yaml> 20 /tmp/samples       # serialised sampled runs
python3 scripts/profiling/run_wall.py <run.yaml> 15 baseline -o /tmp/wall.json   # sampler-free wall time
python3 scripts/profiling/attribute.py /tmp/samples /tmp/agg.json --skip-first --wall-mean-s <mean_s>
```

Discipline that makes the output trustworthy: pass the **sampler-free** wall mean (`--wall-mean-s`), because the realised sampling interval is coarser than the nominal 1 ms and sample counts must never be multiplied by it; `--skip-first` to drop the cold-cache repeat. **The harness's failure mode is not a crash but a plausible-looking wrong profile**, so `attribute.py` exits non-zero when source-annotated samples stop mapping to components (a `MIMIC_REPO` mismatch, recorded as `source_attribution.mapped_fraction`) or when the `Unattributed` share grows. Trust per-component totals; per-line attribution inside a translation unit is soft because `-O2` inlines static helpers into their caller. The harness under `scripts/profiling/` produces a component-level CPU profile; results are perishable, so re-measure before acting on any of them.

**Comparing two builds** (an optimisation's before and after). Run every timing with the repository root as the working directory and a scratch build invoked by absolute path: a build measured about 4% slower when launched from a worktree's own directory (the other build in the comparison did not move). Take a saving of a few percent from an interleaved comparison (the two builds round-robin, the starting build alternating, at least 30 timed runs each after a discarded warm-up round) rather than from timings in separate sessions, because a session's absolute level drifts. Gate byte identity with `make tests-reference-identity REFERENCE_COMMIT=<hash>` (see `mimic-validation-and-qa`).

## 8. Git-history instruments

```bash
git log --oneline --grep="<topic>" -i             # has this been worked on?
git log -S "<identifier>" --oneline               # when did this symbol appear/vanish?
git show <hash>^:<path>                           # read a deleted file (archived plans)
git log --diff-filter=D --name-only --oneline | head -40   # what was removed when
git tag                                           # v0.1-beta, v0.5, v0.9-pre-release, v1.0
```

Search history BEFORE re-investigating anything; the settled conclusions live in `mimic-failure-archaeology`.

## Provenance and maintenance

Verified against the live repo 2026-07-04; the composed inspector was run against `tests/data/output/baseline/binary/` with the output shown above; the element-wise comparison notes and the `RunProperties` attributes were edited 2026-12-10 and checked against `tests/framework/comparison.py`, `data_loader.py` and `metadata_hdf5.c` then, not re-run. Re-verify drift-prone specifics:

```bash
mimic_venv/bin/python3 scripts/validate_modules.py --help >/dev/null; echo rc=$?   # validator alive
grep -n "def compare_halos_comprehensive" tests/framework/comparison.py
grep -n "^def " tests/framework/data_loader.py                         # loader instrument set
mimic_venv/bin/python3 scripts/fuzz_pipeline.py --help | head -20       # fuzzer flags
sed -n '160,180p' scripts/benchmark_mimic.sh                           # benchmark env vars
mimic_venv/bin/python3 .agents/skills/mimic-diagnostics-and-tooling/scripts/inspect_run_output.py \
    tests/data/output/baseline/binary/ --ranges tests/generated/property_ranges.json  # self-test
```

If the inspector's self-test stops rejecting the `model_uniquegalid_*` fixtures, either the fixtures were regenerated to the current schema (fine — update section 4's note) or the schema guard broke (fix it).
