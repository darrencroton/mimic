# AGENTS.md — Mimic

Guidance for AI coding assistants (Claude Code, Codex CLI, etc.) working in Mimic. Global behavioural rules (code quality, git workflow, file organisation) live in the global AGENTS.md and are not repeated here. Claude Code reads this file through the one-line `CLAUDE.md` that imports it.

**Mimic is a physics-agnostic core with runtime-configurable physics modules.** The core owns execution, memory, I/O, metadata, and validation; physics modules own astrophysical prescriptions and are combined at runtime through YAML run files. See `docs/VISION.md` for the design principles.

Depth lives in the project-local **skill library** (`.agents/skills/mimic-*`) and the guides under `docs/`. Claude Code does not look in `.agents/skills/`; it finds the library through the committed link `.claude/skills`. This file is the always-loaded map: it orients you and routes you to the skill that owns each task. **Load the narrowest skill set for the task before acting**, and always use `mimic-change-control` before deciding a change is done or committing.

---

## Skill Routing

| Task | Load these skills |
|---|---|
| Build, first-run setup, venv, compiler/library detection | `mimic-build-and-env`; add `mimic-debugging-playbook` if something fails |
| Broken build, rejected run file, failing run/test/plot, memory report | `mimic-debugging-playbook`; add the relevant domain skill once the failure is localized |
| Core architecture, data flow, reader/driver boundary, ownership changes | `mimic-architecture-contract` plus `mimic-change-control` |
| Runtime module work under `models/<model>/modules/` | `mimic-modules`, `mimic-validation-and-qa`, `mimic-change-control`; add `mimic-properties` for new fields and `mimic-scientific-method` for physics claims |
| Property YAML, generated structs/schemas, units, precision | `mimic-properties`, then `mimic-validation-and-qa` and `mimic-change-control` |
| Run YAML keys, Make variables, CLI flags, unknown-key errors | `mimic-config-and-flags`; add `mimic-run-and-operate` for execution |
| Running Mimic and reading binary/HDF5 output | `mimic-run-and-operate`; add `mimic-diagnostics-and-tooling` for inspection |
| Simulation package or vertical reader work | `mimic-simulations-and-readers`; add `mimic-properties` for `halo_properties.yaml` |
| Plot generation, figure/profile edits, skipped plots | `mimic-plots-and-analysis`; add `mimic-run-and-operate` if output is missing |
| Test selection, test writing, baselines, marker interpretation | `mimic-validation-and-qa`; use subagents for long unit/integration suite runs |
| Scientific output differences, parity/correctness claims, tolerances | `mimic-scientific-method`; add `mimic-sam-reference` for domain meaning |
| Calibrating a model against observations with the bench: planning, cost, sizing, judging its outputs | `mimic-calibration`; add `mimic-scientific-method` before stating a result, `mimic-modules` to build what it tests |
| Historical quirks, reverted ideas, SAGE parity comments | `mimic-failure-archaeology` |
| Documentation, README, docs/dev plans, external claims | `mimic-docs-and-writing`; add `mimic-scientific-method` before measured science claims |
| Performance benchmarking (timing), HDF5/binary inspection, validator exit codes, leak scans | `mimic-diagnostics-and-tooling` |

---

## Command Cheat-Sheet

The commands below cover the common path. Full flag/target/variable catalogs live in `mimic-build-and-env` and `mimic-config-and-flags`.

```bash
./scripts/first_run.sh        # Fresh-clone setup: dirs, data, mimic_venv/ (see mimic-build-and-env)

make                          # Build defaults (MODEL=sage16, SIMULATION=mini-millennium)
make info                     # Show library detection, compiler, enabled features
make generate                 # Regenerate code after property or module YAML edits
make -j$(sysctl -n hw.ncpu)   # Parallel build on macOS (Linux: -j$(nproc))
make clean                    # Remove build artifacts

./mimic models/sage16/input/sage16_mini-millennium.yaml   # Run (flags in mimic-run-and-operate)

make tests                    # Core suite: check-docs, validate-modules and three test tiers
make tests summary            # Same, showing only warnings/failures/skips/outcomes
make tests-converter          # Converter self-tests (~6 min); manual, not part of make tests
make tests-bench              # Bench self-tests (about 7 min); manual, not part of make tests
make tests-ladder             # Manual ladder tests (~3 min, no Mimic build)
```

**MODEL/SIMULATION invariant (footgun):** Mimic builds one model set and one simulation package at a time. Use the **same** `MODEL=` and `SIMULATION=` for `generate`, `validate-modules`, tests, and `make` — mixing selectors produces silently inconsistent output. Missing packages fail loudly (`Unknown MODEL` / `Unknown SIMULATION`). Defaults are `sage16` / `mini-millennium`.

**Testing note:** Unit and integration tiers take up to ~3 min and produce large output — **delegate them to a subagent** that captures logs and returns a pass/fail summary; act on that in the main context. Scientific tests are fast (~30 s). The converter, bench and ladder suites are manual: run `make tests-converter` when a change touches `convert/mimic-convert/` or a Mimic file it reads or builds, and `make tests-bench` when a change touches `bench/`, the run-file keys or `RunProperties`/`version_info.json` metadata it verifies, the output schema, or `plot/mimic-plot/hdf5_reader.py` or `output_schema.py`, or `observations/mimic_observations.py`, and `make tests-ladder` when a change touches `experiments/lab-ladder/`, the shipped `sage16` or `sage26` run files or `simulation_info.yaml` of mini-Millennium, Millennium or mini-Uchuu (after editing a run file, regenerate the ladder's copies with `python experiments/lab-ladder/generate.py`), the `RunProperties`, `FieldMetadata` or `metadata/` output it reads, `observations/mimic_observations.py` or the Baldry table (the lists are under Testing in `docs/DEVELOPER-GUIDE.md`). Never run multiple test suites in parallel. Details, markers, and baselines: `mimic-validation-and-qa`.

---

## Architecture Orientation

Full architecture, data flow, and invariants: `mimic-architecture-contract` and `docs/DEVELOPER-GUIDE.md`. Structural work is planned under `docs/dev/` (the owner's development pathway); plans there are ephemeral and never a source of facts for code or docs.

```text
src/
├── core/            Execution (main, init, build_model, params); core_properties.yaml
├── io/vertical/     Per-forest merger-tree readers   io/output/  Output writers
├── io/horizontal/   Per-snapshot slab reader
├── util/            Memory, error, numeric, version, I/O
├── module_system/   Framework (do not modify): physical_constants.h, generated/, template/
└── include/         Headers; generated/ holds auto-generated property + validation code

models/<model>/      Self-contained package: input/ run YAMLs, model_properties.yaml, modules/,
                     shared/ helpers, plots/  (sage16, sage16rate, sage26, sage26rate, sham, hod, halos-only)
simulations/<sim>/   Catalog halo_properties.yaml, tree fixtures, snapshot lists
                     vertical: mini-millennium, millennium, micro-uchuu, micro-uchuu-ascii,
                     micro-uchuu-hdf5, mini-uchuu, uchuu, shin-uchuu
                     horizontal v3: mini-millennium-horizontal, micro-uchuu-horizontal,
                     micro-uchuu-hdf5-horizontal, millennium-horizontal, mini-uchuu-horizontal,
                     micro-uchuu-ascii-horizontal, shin-uchuu-ascii-horizontal
build/generated/     Build-time generated files (git_version.h, test lists, module registry)
tests/               Unit, integration, scientific tests
plot/mimic-plot/     Plotting system (registry is model-local)
convert/mimic-convert/  Merger-tree converters and the horizontal HDF5 format specification
bench/mimic-bench/   Offline calibration bench (run store, emulator, specs). Commands: run,
                     adopt, emulate, sensitivity, region, benchmark, check, confirm, rescore,
                     report, compare, trend, predict, posterior-agree, plant
bench/calibrations/  Benchmark parameter sets: the values a calibration found, with their receipts
experiments/lab-ladder/  Galaxy formation in stages (run files, driver, checks,
                     reducer, plots, tests); consumes Mimic's run files, executable, output
                     and the observation tables' reader
```

**Load-bearing boundaries** (details in the architecture skill):
- **Property system** — properties defined in YAML (`core_properties.yaml`, `simulations/<sim>/halo_properties.yaml`, `models/<model>/model_properties.yaml`) generate C structs, init/output logic, HDF5 metadata, and run-local output schemas via `make generate`; with a per-snapshot array property the generated galaxy record also depends on SIMULATION. Never hand-edit `*/generated/`.
- **Model/Simulation boundary** — one model set + one simulation package per build. Run files declare `model.name` and `simulation.name`; paths derive from those. Mixing module families means creating a new model package and reconciling properties, parameters, units, tests, and plots.
- **Reader/driver boundary** — `input.tree_type` selects the on-disk reader; `input.processing_order` selects the driver (`vertical` default, per-forest depth-first; `horizontal` per-snapshot in increasing time order). Startup validation rejects any reader/driver pair that disagrees.
- **Module system** — modules run through optional `pre_timestep`/`post_timestep` phases plus ordered user-named substep phases under `modules.phases:`, in the discrete FoF modes `PROCESSING_MODE_FULL_HALO`, `PROCESSING_MODE_PER_EVENT`, `PROCESSING_MODE_BY_GALAXY`; at most one of those phases may instead be a rate phase, whose modules all run in `PROCESSING_MODE_RATES`: they declare conservative transfers between reservoirs in `module_info.yaml` (`rates:`) and return coefficients from a pure callback, and the core integrates them as one system, so their run-file order does not matter and discrete modules that change a conserved total declare it with `changes_totals`; a fixed `post_snapshot` phase (horizontal driver only) runs whole-snapshot modules in `PROCESSING_MODE_SNAPSHOT`. Lifecycle: `init()` → `process()`, `process_snapshot()` and/or `rates()` → `cleanup()`, one typed callback per advertised family (FoF, snapshot, rate). The rate mode itself is proven on test-build fixtures; two model packages use it, `models/sage16rate/` (a worked example built from `sage16`; its `ADAPTING.md` shows how to write a law) and `models/sage26rate/` (part of `sage26` as rate laws), neither with calibrated run files, for which only what their tests assert has been shown, and for each also the record of one calibration, `bench/calibrations/sage16rate-millennium-ss10.yaml` and `bench/calibrations/sage26rate-millennium-ss10.yaml`. Standalone `.c` modules are fine for prototypes; convert to a directory module with `module_info.yaml` once tests/metadata/events/dependencies matter.

---

## Code Style & Committing

Full rules: `docs/STYLE-GUIDE.md` (human readability) and the formatter (mechanical layout). Change classification and the pre-commit gate: `mimic-change-control`.

- **C** — 2-space indent, LLVM base, 100-char limit (`.clang-format`). Compile clean under `-Wall -Wextra -Wshadow -Wformat-security -Wundef`; write for both macOS Clang and Linux GCC/mpicc. Never `printf` in module code — use the logging macros in `src/util/error.h`. Universal constants come from `physical_constants.h`; model-specific constants from model-local shared headers. `// SAGE parity:` marks intentional legacy behaviour — check the baseline before "fixing".
- **Python** — black + isort (line-length 100, profile black); Python 3.12 (`.python-version`), the version of CI and of `mimic_venv`; `scripts/first_run.sh` requires it unless `MIMIC_ALLOW_UNTESTED_PYTHON=1`.
- **Markdown** — do not hard-wrap prose; the 100-char guideline applies to code blocks only.
- **Never hand-edit `*/generated/`** — regenerated by `make generate`.
- Check without modifying: `make check-format` (what CI runs).

**Pre-commit checklist** (owned by `mimic-change-control` — load it for the full gate): 1) run `./scripts/beautify.sh`; 2) re-read the diff against `docs/STYLE-GUIDE.md`; 3) for changes touching modules/tests/properties/simulations/plots/architecture, sweep the relevant `mimic-*` skills for staleness. Report the outcome of all three.

---

## Documentation Map

- `docs/VISION.md` — architectural principles and design boundaries
- `docs/USER-GUIDE.md` — installation, run configuration, output, plotting, troubleshooting
- `docs/DEVELOPER-GUIDE.md` — architecture, modules, simulations, properties, tests, generated metadata
- `docs/STYLE-GUIDE.md` — naming, comments, metadata, tests, review conventions
- `convert/mimic-convert/README.md` — merger-tree converter manual (producing horizontal HDF5 input)
- `convert/mimic-convert/HORIZONTAL-HDF5-FORMAT.md` — horizontal HDF5 input contract (`format_version` ratchet)
- `bench/mimic-bench/README.md` — bench manual (calibrating a model against observations: a calibration start to finish, reading the outputs and their cost, commands, calibration spec, fit and check definitions, run store); `bench/mimic-bench/REFERENCE.md` — its stored files' fields and each command's refusals
- `experiments/lab-ladder/README.md` — the ladder manual (its run files, runs, tables and figures) · `experiments/lab-ladder/SCHEMA.md` — its table schema
- `docs/dev/` — Mimic's own development pathway (plans and briefs); not user documentation. **Reference rule:** documents inside `docs/dev/` may reference anything, but no document outside it (the guides, READMEs, CHANGELOG, skills, code comments, tests) may reference a `docs/dev/` document; completed plans leave the tree for the gitignored `archive/`, so such a reference would break for anyone who clones the repository
- `plot/mimic-plot/README.md` — plotting manual · `tests/README.md` — test-suite quick reference
- `models/<model>/README.md` — package science scope, pipeline, parameters, plots, references
- `simulations/<sim>/README.md` — data, units, snapshot lists, maintenance notes
