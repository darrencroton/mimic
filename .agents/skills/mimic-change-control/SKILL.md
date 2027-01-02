---
name: mimic-change-control
description: How changes to Mimic are classified, gated, and reviewed before commit. Load this skill before committing anything, when deciding which validation a change needs (generate, check-generated, validate-modules, lint-parameters, test tiers, check-format, check-docs), when touching generated code or baselines, when renaming or refactoring across packages, when asked "is this change done?", or when planning a structural change. Owns the project non-negotiables and the pre-commit checklist.
---

# Mimic Change Control

This skill defines what "done" means for a change in the Mimic repository: how to classify a change, which validation gates each class must pass, the non-negotiable rules (with the incident behind each), and the pre-commit checklist. It is the last skill you consult before a commit and the first one you consult when planning one.

## When to use / when NOT to use

Use this skill when you are about to modify the repo, deciding what validation a finished change needs, preparing a commit, or planning a rename/refactor/structural change.

Do NOT use it for:
- Test mechanics (tiers, markers, registration, tolerances, baseline internals) — see the `mimic-validation-and-qa` skill.
- The evidence method for scientific claims (parity recipes, tolerance design, hypothesis testing) — see the `mimic-scientific-method` skill.
- Diagnosing a failure you hit while validating — see the `mimic-debugging-playbook` skill.
- Writing the actual module/property/plot/simulation change — see `mimic-modules`, `mimic-properties`, `mimic-plots-and-analysis`, `mimic-simulations-and-readers`.
- Doc style and the docs/dev reference rule — see the `mimic-docs-and-writing` skill.

## First actions

Before editing anything:

1. Classify the change using the table below. A change usually touches more than one class; apply the union of gates.
2. Note the MODEL/SIMULATION pair you will use for the entire change. Defaults are `sage16` + `mini-millennium` (from `DEFAULT_MODEL` / `DEFAULT_SIMULATION` in the `Makefile`), so plain `make` is valid; if you override, use the identical pair on every command.
3. Confirm you are on the intended branch (`git branch --show-current`) — never auto-create a branch, never commit without asking the user.
4. If the change is structural (new driver, new package type, cross-package moves), note that structural work is planned under the owner's development pathway in `docs/dev/`.
5. If any file you intend to edit lives under a `generated/` directory, stop: edit the metadata or the generator instead (non-negotiable A below).

## 1. Change classification and required gates

Classify by what the change touches. Run gates in the order listed; each column's commands are copy-pasteable with default selectors (add `MODEL=<m> SIMULATION=<s>` uniformly for non-defaults).

| Class | Typical files | Required gates, in order |
|---|---|---|
| Property/parameter metadata | `src/core/core_properties.yaml`, `simulations/<s>/halo_properties.yaml`, `models/<m>/model_properties.yaml`, `models/<m>/parameter_units.yaml` | `make generate` → `make check-generated` → `make` → `make tests-integration` + `make tests-scientific` → format/style/docs sweep; a per-snapshot array property makes the galaxy record depend on `SIMULATION` too, so the same selectors everywhere |
| Module metadata | `models/<m>/modules/<mod>/module_info.yaml` | `make validate-modules` → `make lint-parameters` → `make generate` → `make check-generated` → `make` → module's own tests + affected tiers |
| Module physics (C) | `models/<m>/modules/**/*.c`, `models/<m>/shared/` | build clean (`make clean && make`) → `make validate-modules` → `make lint-parameters` → all three tiers (unit, integration, scientific) → physics baseline verdict (see non-negotiable F) |
| Core/framework | `src/core/`, `src/io/`, `src/util/`, `src/module_system/` (never `*/generated/`) | `make clean && make` → `make check-generated` → all three tiers → baseline comparisons must pass or be deliberately regenerated with justification |
| Simulation package | `simulations/<s>/` (halo_properties.yaml, simulation_info.yaml, a_list, fixtures) | `make MODEL=<m> SIMULATION=<s> generate` → `make MODEL=<m> SIMULATION=<s> check-generated` → `make MODEL=<m> SIMULATION=<s>` → `make MODEL=<m> SIMULATION=<s> tests` (same selector everywhere) |
| Converter | `convert/mimic-convert/`, or a Mimic file its suite reads or builds (`src/`, `scripts/`, simulation metadata and fixtures; full list under Testing in `docs/DEVELOPER-GUIDE.md`) | `make tests-converter` (~6 min, delegate it) on top of the other classes' gates; `make tests` does not run it |
| Bench | `bench/mimic-bench/`, the run-file keys it writes or verifies, the `RunProperties` and `version_info.json` fields it verifies, the output schema, or `plot/mimic-plot/hdf5_reader.py` / `output_schema.py`, or `observations/mimic_observations.py` (full list under Testing in `docs/DEVELOPER-GUIDE.md`) | `make tests-bench` (about 7 min, delegate it) on top of the other classes' gates; `make tests` does not run it; a change to what a command prints, costs or refuses, or to what a verdict means → sweep the `mimic-calibration` skill |
| Ladder experiment | `experiments/lab-ladder/`, or a Mimic file its suite reads: the shipped `sage16` and `sage26` run files of mini-Millennium, Millennium and mini-Uchuu (`models/<m>/input/<m>_<box>.yaml`), those boxes' `simulation_info.yaml`, `observations/mimic_observations.py` and the `baldry2008_smf` table, the `RunProperties`, `FieldMetadata` and `metadata/` output it reads, or the marker runner (full list under Testing in `docs/DEVELOPER-GUIDE.md`) | `make tests-ladder` (about 3 min, no Mimic build needed) on top of the other classes' gates; `make tests` does not run it. **Editing a shipped run file or a box's `simulation_info.yaml` requires `python experiments/lab-ladder/generate.py` and committing the regenerated `experiments/lab-ladder/runfiles/`**: the suite compares them with a fresh generation byte for byte, so it fails until you do |
| Rate mode | `src/core/rate_integrator.*`, `rate_assembly.*`, the rate parts of `module_registry.c`, `reservoir:` and `rates:`/`changes_totals` metadata, `src/module_system/test_rate_*` | Core/framework gates plus `make tests-converter` and `make tests-bench` when run-file keys, `RunProperties` or the schema change, `make tests-rate` (manual, needs MPI), `make tests-reference-identity REFERENCE_COMMIT=<hash>` (production output must not move, apart from the `source_md5` provenance label the gates treat as build provenance), and, for a change to the core's rate code, the suites of the two packages that run it: `make MODEL=sage16rate SIMULATION=mini-millennium tests` and `make MODEL=sage26rate SIMULATION=mini-millennium tests`; the `Rate Callback Contract` in `docs/DEVELOPER-GUIDE.md` and the Doxygen of `rate_assembly.h` / `rate_integrator.h` change in the same commit |
| Plotting | `plot/mimic-plot/`, `models/<m>/plots/` | plot tests under `plot/mimic-plot/tests/` → run `mimic-plot` on real output → see the `mimic-plots-and-analysis` skill |
| Docs only | `*.md`, `docs/` | `make check-docs` → no hard-wrapped prose → `make check-format` (harmless, CI runs it anyway) |
| Generated output | any `*/generated/*`, `tests/generated/` | never edited directly — regenerate via `make generate` and commit alongside the metadata change that produced it |
| Baselines | `tests/data/output/baseline/`, `models/sage16/modules/_tests/baseline/`, `models/sage26/modules/_tests/baseline/` | only via documented regeneration procedures (non-negotiable F), never hand-edited, justification in the commit message |

Core, property-metadata and simulation-package changes usually also fall in the Converter class, and a change to a shipped `sage16` or `sage26` run file or a box's `simulation_info.yaml` also in the Ladder class. Every class additionally passes through the pre-commit checklist (section 3). Long-running tiers (unit and integration, up to ~3 min each with large output) should be delegated to a subagent that captures a log and returns a pass/fail summary; scientific is fast (~30 s). Capture pattern:

```bash
mkdir -p archive/test-logs   # archive/ is a gitignored local dir; create it if absent
make tests-unit > archive/test-logs/tests-unit.log 2>&1; rc=$?
echo "exit_code=$rc"
```

Treat any non-zero exit code as failure regardless of what the log text looks like. `make tests` runs the core suite (clean + build + check-docs + validate-modules + the three tiers; not `tests-converter`, `tests-bench` or `tests-ladder`); append the `summary` goal to any test target to filter output down to `MIMIC_RESULT:` FAIL/SKIP/WARN/ERROR lines (PASS and NA are suppressed; NA means not applicable to the selected pair).

## 2. Non-negotiables

Each rule below exists because of a real incident or a deliberate architectural decision. Do not relitigate them; if you believe one is wrong, raise it with the project owner instead of quietly violating it.

### A. Never hand-edit files under `*/generated/`

Generated C, headers, and schemas are outputs of `make generate`, driven by YAML metadata (metadata-first architecture — the YAML is the single source of truth, the C is a projection). Hand edits are overwritten on the next regeneration and, until then, put code and metadata silently out of sync. `make check-generated` catches drift deterministically: every generated file embeds a `Source MD5:` header hash of its source metadata, and `scripts/check_generated.py` recomputes and compares it. STYLE-GUIDE: "Generated files are outputs, not editing targets." Fix path: edit the metadata (or the generator in `scripts/`), run `make generate`, commit both together.

### B. Same MODEL/SIMULATION selectors across generate, validate, tests, build, and run

Mimic compiles exactly one model package against one simulation package. Generation, module validation, test-input generation, the build, and the test harness all key off the same two selectors; mixing them (e.g. `make MODEL=sham generate` then plain `make`) produces silently inconsistent generated code and binaries. Two guards exist because this bit people: the Makefile fails loudly on an unknown package (`Unknown MODEL`/`Unknown SIMULATION`) and on lowercase `model=`/`simulation=` typos, and at runtime `src/core/read_parameter_file.c` refuses to run when the run YAML's `model.name` does not match the compile-time `MIMIC_COMPILED_MODEL`. Baseline-comparison tests report NA (with a stated reason) when the selected pair differs from the committed-baseline pair, and summary mode hides NA — so under a non-default pair you tested less than you think, not that you passed.

### C. Failing tests are real problems — never weaken them to pass

STYLE-GUIDE, verbatim: "Do not weaken errors into warnings merely to get a test or run to pass" and "Never simplify failing tests to make them pass." Lenient float comparisons can mask a real inheritance comparison bug (see the `mimic-failure-archaeology` skill for the account), and a silently re-narrowed local float is found only when the FULL suite runs with strict tolerances (the dated record is in Provenance and maintenance). A weakened test is worse than no test: it certifies broken behaviour. Legitimate escape hatches are `TEST_SKIP_WITH("reason")` (C) / `TestSkipped` (Python) for a test that applies but genuinely cannot run here, and `TEST_NA_WITH("reason")` / `TestNotApplicable` for one that does not apply to the selected pair — never for inconvenient failures.

### D. Respect package ownership boundaries

STYLE-GUIDE "Repository Boundaries": `src/core/` owns execution and dispatch; `src/io/` owns readers/writers; `src/module_system/` owns framework helpers and fixtures; `models/<model>/` owns model physics, parameters, model tests, and plot figures; `simulations/<simulation>/` owns catalog properties, metadata, and fixtures; `plot/mimic-plot/` owns the plotting engine; `tests/` owns cross-package tests. No model-specific physics in the core; no simulation package depending on a model package. Mixing modules from different model families means creating a new model package with reconciled properties, parameters, units, tests, and plots — not runtime mixing. This boundary is what keeps the framework physics-agnostic (docs/VISION.md); every violation is a future extraction job.

### E. Numbers before claims

Never claim parity, correctness, or improvement from eyeballing plots or "it looks right". Every scientific claim needs a measured comparison — per-galaxy/per-property where relevant — with stated tolerances, before the claim appears in a commit message, doc, or report. This is the project's evidence bar, confirmed directly by the project owner (2026-07-03). The `mimic-scientific-method` skill owns the method (comparison recipes, tolerance design, refutation); change control's part is the gate: a commit whose message makes a scientific claim without a measured number behind it is not done.

### F. Baselines are recorded run outputs — regenerate via documented procedures only

Baselines are byte-committed outputs of a known-good run, so hand-editing one is fabricating evidence. Three baselines, three procedures:
- Physics-free core baseline (`tests/data/output/baseline/`): regenerate the HDF5 side with `./scripts/regenerate_baseline.sh`, which validates the run is physics-free before copying. The script's own header says it best: "Never regenerate to fix a failing test — investigate the failure first!"
- sage16 full-physics baseline (`models/sage16/modules/_tests/baseline/physics-binary/`): the exact refresh procedure lives in the docstring of `models/sage16/modules/_tests/test_scientific_sage_physics_baseline.py` — run the test's own YAML, copy the output and its `output_schema.json`, and document why in the commit message.
- sage26 full-physics baseline (`models/sage26/modules/_tests/baseline/physics-binary/`): the exact refresh procedure lives in the docstring of `models/sage26/modules/_tests/test_scientific_sage26_physics_baseline.py` — copy the run file's timestep keys (`SubSteps`, `TimestepScheme`, `MinDynamicSubsteps`, `MaxDynamicSubsteps`) and modules block into the input if the run file changed, rerun the input, copy both output files and the schema, and give the reason, the build's commit, compiler and platform and each file's SHA-256 in the commit message.

Regeneration is legitimate only after a deliberate, validated change that moved the outputs, and the commit says so (a baseline refresh that follows a change to every baryonic property is the model case). Baseline regeneration and the code change that necessitates it belong in the same commit with the justification spelled out.

### G. sage16 preserves SAGE quirks deliberately — corrected physics means a new model package

sage16 is scientifically close to original SAGE, not identical: halo properties are bit-identical and baryonic properties agree to 1e-6 for most galaxies at z=0, a result the owner accepted after the precision widening loosened the per-galaxy agreement (`mimic-failure-archaeology`, incident 1; the dated record is in Provenance and maintenance). That parity baseline is the package's validation anchor. Dozens of `SAGE parity:` comments, concentrated in `models/sage16/`, mark code that intentionally mirrors legacy SAGE behaviour, including behaviour you may recognise as physically wrong. Do NOT "fix" them in sage16 — changing what the package does by default silently invalidates the parity baseline. (`PublishedRadioHeating` is an optional correction that leaves the default alone: it acts only in a run file that sets it, and no shipped sage16 run file does.) Per `models/sage16/README.md`: create a new model family by copying the needed modules into a new `models/<model>/` package and reconciling properties, units, parameters, tests, and plots there. If a change to sage16 is genuinely intended to diverge from SAGE, it must be deliberate, measured (non-negotiable E), and accompanied by a physics-baseline refresh (non-negotiable F).

### H. Git discipline (from AGENTS.md — restated, not replaced)

- Run `./scripts/beautify.sh` before every commit (full formatter, both languages, regardless of what you touched — CI checks both).
- Never use `--no-verify` or bypass hooks.
- Always ask the user before committing; never commit without explicit approval.
- Never amend a previous commit — always create a new one.
- Commit to the current branch; do not auto-create branches unless told to.
- Never delete files — archive to `archive/` in the project root (gitignored; create it if needed).
- Commit messages must be meaningful and list every changed file with reasons, grouped logically.

## 3. Pre-commit checklist (from AGENTS.md, in substance)

Complete all three steps for every commit and report the outcome:

1. **Format** — run `./scripts/beautify.sh` (clang-format for C, black + isort for Python, both at 100 columns). Run it in full even for single-language changes; `make check-format` in CI covers both. It uses the pinned `mimic_venv` tools without needing the venv activated, and **exits non-zero if a formatter is missing or errors** — check the exit code rather than the banner.
2. **Style sweep** — re-read your diff against `docs/STYLE-GUIDE.md`. Fix sub-par local style in the files you touched even where it predates your change, but do not expand into whole-repo cleanup. State that the sweep was done.
3. **Skill sweep** — if the change touched modules, tests, properties, simulations, plots, or core architecture, review the relevant `.agents/skills/mimic-*` skill files and update anything now stale or missing. State that the sweep was done, or flag a skill needing a larger update.

## 4. The rename/refactor trap

A rename leaves stale references across the repo (guides, READMEs, scripts, a run-file path in `first_run.sh`), and worse, a guard that still names the old model **silently skips** its test (the sage16 physics baseline test did exactly that after the `models/sage → models/sage16` rename, because its model-name guard, its paths and the harness model defaults still said "sage"). The harness defaults derive from the Makefile's `DEFAULT_MODEL` (see `tests/framework/harness.py` → `scripts/discovery.py:makefile_default`), which is the one source of truth.

Rule — after ANY rename or path move:

```bash
rg -n '<old-name>' --hidden -g '!.git' .          # docs, scripts, YAML, harness defaults, CI
make tests summary                                 # then read every SKIP line and its reason
```

A test that skips because a guard still references the old name reports green while testing nothing. Grep is not optional, and neither is reading the SKIP reasons. NA lines are suppressed in summary mode, so a stale guard that raises NA is just as silent: when a rename touches a pair guard, run the affected test file directly and confirm its PASS marker.

## 5. Structural changes: planning in docs/dev

Structural work is planned under the owner's development pathway in `docs/dev/`; plans there are ephemeral and never a source of facts. Durable knowledge belongs in the permanent docs and skills, and nothing outside `docs/dev/` references anything inside it (docs of record, code comments, skills, tests).

## 6. What CI runs (`.github/workflows/ci.yml`)

Six jobs on `ubuntu-26.04` (the release is pinned, not `ubuntu-latest`; image and APT updates within it still apply), triggered on push/PR to `main` and `develop`; five set up the Python of `.python-version` and `python-canary` sets up 3.14, and each installs `requirements.txt` and runs a "Report toolchain" step (`make info`) before it builds. Five of the six gate you remotely; `python-canary` does not.

Job `test` (Build and Test), default selectors, steps in order after setup:

0. Report toolchain (`make info`)
1. `make check-format`
2. `make clean && make`
3. `make check-generated`
4. `make check-docs`
5. `make validate-modules`
6. `make tests-converter` (not part of `make tests`)
7. `make tests-bench` (not part of `make tests`)
8. `make tests-ladder` (not part of `make tests`)
9. every `plot/mimic-plot/tests/test_*.py` (the plotter's unit tests, not part of `make tests`)
10. `make tests-unit`
11. `make tests-integration`
12. `make tests-scientific` with `MIMIC_BASELINE_RTOL=1e-3` — the physics baselines are generated on macOS and Linux libm/compiler reproduces them only approximately (on Linux (Ubuntu 26.04, x86-64, gcc) the sage26 baseline differs by at most 3.3e-4 relative apart from `tcool`, `CoolingRate`, `CGMgas` and `MetalsCGMgas`, which differ by up to 1.43e-3 in one or two galaxies at snapshot 63 and which its baseline test holds to 1e-2 under the relaxed gate, every other field to 1e-3; the regenerated sage16 baseline reproduced exactly in an Ubuntu 24.04 gcc 13.3 container), so CI relaxes the gate above the measured noise floor; the strict 1e-6 default still applies locally, and diffs in (1e-6, 1e-3] surface as warnings.

Job `horizontal-v3` (45 min timeout), needs no real dataset:

1. `make tests-horizontal-v3`
2. `make MODEL=halos-only SIMULATION=mini-millennium-horizontal tests-integration`, requiring the four named horizontal-run cases and the seven galaxy-seeding cases to PASS
3. `make tests-snapshot-global`
4. `make tests-distributed` with `MPIRUN="mpirun --oversubscribe"`
5. `make tests-rate` with the same `MPIRUN` (the whole rate battery)

Job `sage26`: `make MODEL=sage26 SIMULATION=mini-millennium` build, `check-generated` and `validate-modules`, the three tiers, with `make tests-scientific` at `MIMIC_BASELINE_RTOL=1e-3`, where the package's baseline test holds `tcool`, `CoolingRate`, `CGMgas` and `MetalsCGMgas` to 1e-2 and every other field to 1e-3.

Job `sage16rate`: `make MODEL=sage16rate SIMULATION=mini-millennium` build, `check-generated` and `validate-modules`, then the three tiers, with no relaxed baseline tolerance (the package has no baseline test).

Job `sage26rate`: the same steps with `MODEL=sage26rate`; that package has no baseline test either.

Job `python-canary` ("Python 3.14 canary (non-blocking)", `continue-on-error: true`): builds Mimic and runs `make tests-converter`, `tests-bench` and `tests-ladder` on Python 3.14, the candidate next `.python-version`; a failure is reported and does not fail the workflow.

Notes: `make` runs `lint-parameters` automatically as pre-build validation, so CI's build step covers it. Memory-leak gating happens inside the test suites themselves (C unit tests call `check_memory_leaks()` in-process; integration tests assert against each run's captured output). If local validation followed section 1, CI holds no surprises except the Linux-vs-macOS tolerance band.

## Provenance and maintenance

Verified against the live repo on 2026-07-03; §6 re-verified against `ci.yml` on 2026-12-18 (pinned runner, toolchain report, Python canary job; the ladder step added 2026-12-16, the `sage16rate` job 2026-12-28, the `sage26rate` job 2026-12-29); the note on per-snapshot arrays added on 2026-12-10 and checked against `scripts/generate_properties.py` then. Re-verify before relying on volatile specifics:

Dated records moved out of the rules above: commit `6cbeafe4` found a silently re-narrowed local float in `sage_reincorporation.c` only because the FULL suite ran with strict tolerances (rule C). Commit `a646e7b4` regenerated all baselines after the parity campaign changed every baryonic property, and said so (rule F). The parity campaign of 2026-06-11 brought sage16 close to original SAGE (halo properties bit-identical, baryonic properties within 1e-6 for 90–100% of galaxies at z=0), the deliberate precision widening of 2026-07-01 loosened the per-galaxy agreement, and the owner accepted the result as scientifically close on 2026-10-23 (rule G). The rename of `models/sage` to `models/sage16` (commit `3c40e2b5`) left stale references; commit `332153c7` fixed the docs fallout, about 62 stale `models/sage/` references across guides, READMEs and scripts, including a broken run-file path in `first_run.sh` that made fresh-clone setup fail; commit `a646e7b4` found that the sage16 physics baseline test had been silently skipping since the rename and derived the harness defaults from the Makefile's `DEFAULT_MODEL` (section 4).

```bash
grep -n 'DEFAULT_MODEL\|DEFAULT_SIMULATION' Makefile             # current default selectors
# CI jobs and step list still as documented
grep -n 'name:' .github/workflows/ci.yml
rg -n 'SAGE parity' models/sage16/ src/core/ | wc -l             # parity-comment count
rg -n 'weaken errors into warnings|Never simplify failing' docs/STYLE-GUIDE.md
rg -n 'Repository Boundaries' docs/STYLE-GUIDE.md
git log --oneline -n1 3c40e2b5 a646e7b4 332153c7 6cbeafe4        # incident commits still resolvable
sed -n '1,30p' scripts/regenerate_baseline.sh                    # HDF5 baseline procedure unchanged
# physics refresh
sed -n '1,30p' models/sage16/modules/_tests/test_scientific_sage_physics_baseline.py
make help | grep -E 'generate|check-|validate|lint|tests'         # target names still current
```

The Makefile target set, CI step order, tolerance values (1e-6 local / 1e-3 CI), and default selectors are the most drift-prone facts here; everything in section 2 is historical or doctrinal and durable.
