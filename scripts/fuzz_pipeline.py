#!/usr/bin/env python3
"""
Mimic pipeline fuzzer.

Randomly enables/disables and reorders physics modules to stress-test the
robustness of the core execution framework. Checks only for non-zero exit codes
and ERROR/FATAL lines in output; scientific correctness of output is not evaluated.

The empty pipeline (zero modules, halos-only) is always a valid configuration. A module
listed twice is allowed except where the module or its phase refuses it.

Mimic refuses a modules.parameters key that no configured module reads, so each fuzz config
carries only the base run file's parameters that the selected modules declare in
module_info.yaml (dependencies.parameters; an empty pipeline gets none). A few modules read a
declared key only beside another module, so when a run is refused for unread keys they are
dropped and the run repeated once; the saved config is the repeated run's.

Two sampling modes are available:

  random (default): modules are independently selected, assigned to random
  phases, and shuffled. This is best for stressing Mimic's validation boundary.

  valid-subset: modules are selected from the canonical model/simulation run
  file, kept in their canonical phase and relative order, filtered to non-event
  processing modes, then closed over known hard model-specific dependency
  contracts. This produces random larger pipelines that should pass structural
  ordering validation. "Valid" here means structurally executable under the
  encoded ordering contracts, not scientifically complete or recommended. Use it
  for sham, whose pipeline order is fixed: random sampling of sham mostly tests
  refusals.

Horizontal packages (simulation_info.yaml declares input.processing_order: horizontal)
also get the fixed snapshot-wide phase: random runs may list each module that supports
process_snapshot once under modules.post_snapshot, and valid-subset runs sample the base
run file's post_snapshot entries. Vertical packages never receive the phase, and a
horizontal run writes HDF5 output with the base run file's output snapshot list, since the
horizontal driver cannot write binary output.

Two failure modes (controlled by --strict):

  Default (non-strict): startup refusals that _VALIDATION_PATTERN recognises are counted
  separately as VALIDATION results and do not surface as failures. In these a module
  rejects the configuration on purpose: the order or number of modules (e.g. "sage_X
  requires sage_Y to precede it"), a model setting, a parameter or a target. Every other
  error — runtime data failures, IO errors, crashes, a refusal the pattern does not
  know — is a failure.

  Strict (--strict): every non-zero exit and every ERROR/FATAL line in output is a
  failure, including recognised startup refusals. Use this to audit the validation
  boundary itself.

Usage:
    python3 scripts/fuzz_pipeline.py                        # run until interrupted
    python3 scripts/fuzz_pipeline.py --runs 500             # stop after 500 runs
    python3 scripts/fuzz_pipeline.py --hours 24             # stop after 24 hours
    python3 scripts/fuzz_pipeline.py --seed 1234567890      # replay one specific seed
    python3 scripts/fuzz_pipeline.py --sampling valid-subset # random valid canonical subsets
    python3 scripts/fuzz_pipeline.py --strict               # treat all errors as failures
    python3 scripts/fuzz_pipeline.py --model sage16 --simulation mini-millennium
    python3 scripts/fuzz_pipeline.py --model hod --simulation micro-uchuu-ascii-horizontal
    python3 scripts/fuzz_pipeline.py --model sham --sampling valid-subset
    python3 scripts/fuzz_pipeline.py --help

Failures are saved to archive/fuzz-logs/failures/<seed>/:
    config.yaml    the exact YAML config that produced the failure
    stdout.txt     captured stdout
    stderr.txt     captured stderr
    result.txt     one-line failure reason

The rolling summary is written to archive/fuzz-logs/summary.log, one line per run.
"""

from __future__ import annotations

import argparse
import os
import random
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

try:
    import yaml
except ImportError:
    print("ERROR: PyYAML not installed. pip install pyyaml", file=sys.stderr)
    sys.exit(1)

# ---------------------------------------------------------------------------
# Repository layout
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parent.parent
MIMIC_BIN = REPO_ROOT / "mimic"

# Use a single snapshot and one substep to keep each fuzz run fast.
FUZZ_SNAPSHOT_LIST = [63]
FUZZ_SUBSTEPS = 1

# Only fuzz non-event modes. process_per_event requires a matching producer in
# the same phase; excluding it keeps config generation simple and self-consistent.
NON_EVENT_MODES = frozenset({"process_full_halo", "process_by_galaxy"})

# Supported config generation modes.
SAMPLING_RANDOM = "random"
SAMPLING_VALID_SUBSET = "valid-subset"

# Snapshot-wide mode, allowed only under modules.post_snapshot on the horizontal driver.
SNAPSHOT_MODE = "process_snapshot"

# Pool of names for randomly generated substep phases.
_PHASE_NAME_POOL = [
    "physics",
    "feedback",
    "cooling",
    "mergers",
    "enrichment",
    "star_formation",
    "agn",
    "stripping",
    "reionization",
    "dynamics",
    "baryons",
    "evolution",
    "galaxy_physics",
    "satellite_physics",
]

# Regex pattern matched against stderr lines to catch error output.
# Mimic writes "ERROR: ..." and "FATAL: ..." to stderr (no ANSI codes when
# captured via pipe). These prefixes are always present for ERROR/FATAL levels.
_ERROR_PREFIXES = ("ERROR:", "FATAL:")

# The refusal logged for each modules.parameters key no configured module read.
_UNREAD_PARAMETER_PATTERN = re.compile(
    r"modules\.parameters: '([^']+)' is not read by any configured module"
)

# Pattern that identifies deliberate refusals of a configuration at startup, such as "module A
# requires module B to precede it", not runtime or infrastructure failures. Filtered in non-strict
# mode.
# The HOD phase-placement rules, the order of the SHAM pipeline, its need for
# model.seed_all_subhalos and the startup refusals of the SHAM matching modules, which begin with the
# module's name, are such refusals. So is a missing required parameter of the black hole module: the
# base run file does not list that module, so random sampling can add it without its parameters; a
# missing ShamSeed is one too, for a history-only base file that matches nothing. The
# two messages of the matching modules left out are failures while a snapshot is matched.
# A refused target is logged first by the shared code that builds it, in the four "SHAM ..." forms
# below: only init() calls that code. A target table that cannot be opened or read is a failure
# instead; a message that names a line of the table refuses what the line holds, and may quote it.
# The other lines of the shared code ("SHAM match", "SHAM select", "SHAM rank", "SHAM couple",
# "SHAM assign", "SHAM mass:") are failures while a snapshot is matched.
_VALIDATION_PATTERN = re.compile(
    r"ERROR: sage_\w.*(?:requires|must run after)\s+sage_"
    r"|ERROR: SHAM pipeline order: "
    r"|ERROR: sham_match_(?:stellar|black_hole)_mass: "
    r"(?!invalid snapshot |\d+ of \d+ rows have no galaxy)"
    r"|ERROR: SHAM (?:Schechter function|mass function|scatter): "
    r"|ERROR: SHAM target table (?:.* line \d+: |(?!.*: (?:cannot open: |read error$)))"
    r"|ERROR: Required model parameter 'ShamBlackHole"
    r"|ERROR: Required model parameter 'ShamSeed'"
    r"|ERROR: sham_(?:halo_history|retire_orphans) needs model\.seed_all_subhalos: true"
    r"|ERROR: hod_populate (?:is configured in |must be configured exactly once )"
    r"|ERROR: hod_populate: modules\.post_snapshot is configured but does not contain",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Module discovery
# ---------------------------------------------------------------------------


def is_horizontal_package(simulation: str) -> bool:
    """Return True when the simulation package selects the horizontal driver."""
    info_path = REPO_ROOT / "simulations" / simulation / "simulation_info.yaml"
    if not info_path.exists():
        return False
    with info_path.open() as fh:
        data = yaml.safe_load(fh) or {}
    return (data.get("input") or {}).get("processing_order") == "horizontal"


def discover_modules(model: str, horizontal: bool = False) -> List[Dict[str, Any]]:
    """Return a list of fuzzable modules for the given model.

    Each entry: {"name": str, "modes": List[str], "snapshot": bool, "parameters": Set[str]}
    where modes contains only non-event processing modes the module supports (possibly
    none), snapshot is True when the module supports process_snapshot and the run is
    horizontal, the only driver that runs the post_snapshot phase, and parameters is the
    module's dependencies.parameters.
    """
    modules_dir = REPO_ROOT / "models" / model / "modules"
    if not modules_dir.exists():
        sys.exit(f"ERROR: modules directory not found: {modules_dir}")

    result: List[Dict[str, Any]] = []
    skip_parts = {"_tests", "_archive", "archive", "template"}

    for yaml_path in sorted(modules_dir.glob("*/module_info.yaml")):
        parts = set(yaml_path.relative_to(REPO_ROOT).parts)
        if parts & skip_parts:
            continue
        with yaml_path.open() as fh:
            data = yaml.safe_load(fh)
        mod = data.get("module", {})
        name = mod.get("name")
        all_modes = mod.get("supported_processing_modes", [])
        if not name or not all_modes:
            continue
        eligible_modes = [m for m in all_modes if m in NON_EVENT_MODES]
        snapshot = horizontal and SNAPSHOT_MODE in all_modes
        if not eligible_modes and not snapshot:
            continue
        declared = (mod.get("dependencies") or {}).get("parameters") or []
        result.append(
            {
                "name": name,
                "modes": eligible_modes,
                "snapshot": snapshot,
                "parameters": {p["name"] if isinstance(p, dict) else p for p in declared},
            }
        )

    if not result:
        sys.exit(f"ERROR: no fuzzable modules found for model '{model}'")
    return result


# ---------------------------------------------------------------------------
# Base config loading
# ---------------------------------------------------------------------------


def load_base_config(model: str, simulation: str) -> Dict[str, Any]:
    """Load the canonical run YAML for the given model/simulation pair.

    The canonical name is models/<model>/input/<model>_<simulation>.yaml (for example
    sham_micro-uchuu-ascii-horizontal.yaml). When that file does not exist but exactly one
    other run file in the directory ends in ``_<simulation>.yaml``, that file is used; several
    candidates are an error rather than a guess.
    """
    input_dir = REPO_ROOT / "models" / model / "input"
    yaml_path = input_dir / f"{model}_{simulation}.yaml"
    if not yaml_path.exists():
        candidates = sorted(input_dir.glob(f"*_{simulation}.yaml"))
        if len(candidates) != 1:
            found = ", ".join(str(c) for c in candidates) or "none"
            sys.exit(f"ERROR: base config not found: {yaml_path} (other candidates: {found})")
        yaml_path = candidates[0]
    with yaml_path.open() as fh:
        return yaml.safe_load(fh)


# ---------------------------------------------------------------------------
# Config generation
# ---------------------------------------------------------------------------


def _output_block(base_config: Dict[str, Any], output_dir: Path) -> Dict[str, Any]:
    """Return the fuzz run's output section.

    Vertical runs write binary output for the single FUZZ_SNAPSHOT_LIST snapshot. Horizontal
    runs are HDF5-only and take the base run file's output snapshot list, because snapshot
    63 need not exist in a horizontal package.
    """
    output = {
        "output_filename": "fuzz",
        "output_directory": str(output_dir),
        "output_format": "binary",
        "snapshot_list": FUZZ_SNAPSHOT_LIST,
    }
    if is_horizontal_package((base_config.get("simulation") or {}).get("name", "")):
        output["output_format"] = "hdf5"
        output["snapshot_list"] = (base_config.get("output") or {}).get(
            "snapshot_list", FUZZ_SNAPSHOT_LIST
        )
    return output


def _slot_entries(bucket: List[Tuple[str, str]]) -> Optional[List[Dict[str, str]]]:
    """Convert (name, mode) pairs to the YAML list format, or None if empty."""
    if not bucket:
        return None
    return [{name: mode} for name, mode in bucket]


def _declared_parameters(
    base_config: Dict[str, Any], all_modules: List[Dict[str, Any]], module_names: Iterable[str]
) -> Dict[str, Any]:
    """Return the base run file's parameters that the named modules declare.

    Mimic refuses a parameter no configured module reads, so a mutated pipeline keeps only
    the keys its own modules declare; an empty pipeline gets an empty mapping.
    """
    names = set(module_names)
    declared: Set[str] = set()
    for module in all_modules:
        if module["name"] in names:
            declared |= module["parameters"]
    base = (base_config.get("modules") or {}).get("parameters") or {}
    return {key: value for key, value in base.items() if key in declared}


def generate_config(
    seed: int,
    base_config: Dict[str, Any],
    all_modules: List[Dict[str, Any]],
    output_dir: Path,
) -> Dict[str, Any]:
    """Generate a deterministic fuzz config from seed.

    Inclusion density is itself random so the space covers:
    - empty pipeline (no modules at all)
    - sparse pipelines (a few modules)
    - dense pipelines (most or all modules, possibly with duplicates)

    Modules are randomly assigned to pre_timestep, one of 1-3 named phases,
    or post_timestep, in a random order within each slot.
    """
    rng = random.Random(seed)

    # Occasionally include duplicates (one extra copy of a randomly chosen module)
    # to exercise pipelines that list a module twice, which some modules refuse.
    module_pool = [m for m in all_modules if m["modes"]]
    if module_pool and rng.random() < 0.15:
        extra = rng.choice(module_pool)
        module_pool.append(extra)

    # Inclusion density: bias toward a full scan of the space.
    #   10% of runs → empty pipeline
    #   15% of runs → all modules
    #   75% of runs → random density between 0.1 and 0.9
    density_roll = rng.random()
    if density_roll < 0.10:
        density = 0.0
    elif density_roll < 0.25:
        density = 1.0
    else:
        density = rng.uniform(0.1, 0.9)

    selected = [m for m in module_pool if rng.random() < density]

    # Named phase names (1-3 unique names from the pool)
    num_phases = rng.randint(1, 3)
    phase_names: List[str] = rng.sample(_PHASE_NAME_POOL, min(num_phases, len(_PHASE_NAME_POOL)))

    # All possible assignment slots
    slots = ["pre_timestep"] + phase_names + ["post_timestep"]

    # Assign each selected module to a random slot with a random eligible mode
    slot_buckets: Dict[str, List[Tuple[str, str]]] = {s: [] for s in slots}
    for mod in selected:
        slot = rng.choice(slots)
        mode = rng.choice(mod["modes"])
        slot_buckets[slot].append((mod["name"], mode))

    # Shuffle within each slot for ordering randomness
    for bucket in slot_buckets.values():
        rng.shuffle(bucket)

    # Snapshot-wide modules (horizontal runs only; none are discovered otherwise). Each is
    # listed at most once, as its own single name: mode entry, in random order. These draws
    # come last so vertical-package seeds replay exactly as before.
    snapshot_bucket = [
        (m["name"], SNAPSHOT_MODE) for m in all_modules if m["snapshot"] and rng.random() < density
    ]
    rng.shuffle(snapshot_bucket)

    # Build the phases sub-block (only include phases that have entries)
    phases_block: Optional[Dict[str, Any]] = {}
    for phase_name in phase_names:
        entries = _slot_entries(slot_buckets[phase_name])
        if entries is not None:
            phases_block[phase_name] = entries
    if not phases_block:
        phases_block = None

    # Omit lifecycle phase keys entirely when empty. The C YAML parser treats
    # absent keys as empty (valid), but rejects explicit 'null' scalars for phases
    # because yaml.dump renders None as the literal string "null" which the parser
    # sees as a non-empty scalar and rejects with "must be a sequence".
    modules_block: Dict[str, Any] = {}
    pre_entries = _slot_entries(slot_buckets["pre_timestep"])
    if pre_entries is not None:
        modules_block["pre_timestep"] = pre_entries
    if phases_block is not None:
        modules_block["phases"] = phases_block
    post_entries = _slot_entries(slot_buckets["post_timestep"])
    if post_entries is not None:
        modules_block["post_timestep"] = post_entries
    snapshot_entries = _slot_entries(snapshot_bucket)
    if snapshot_entries is not None:
        modules_block["post_snapshot"] = snapshot_entries
    configured = [name for bucket in slot_buckets.values() for name, _ in bucket]
    configured += [name for name, _ in snapshot_bucket]
    modules_block["parameters"] = _declared_parameters(base_config, all_modules, configured)

    return {
        "model": base_config["model"],
        "simulation": base_config["simulation"],
        "output": _output_block(base_config, output_dir),
        "SubSteps": FUZZ_SUBSTEPS,
        "modules": modules_block,
    }


# ---------------------------------------------------------------------------
# Valid-subset config generation
# ---------------------------------------------------------------------------


CanonicalEntry = Tuple[str, str, str]


def _module_entry_items(entries: Iterable[Any]) -> Iterable[Tuple[str, str]]:
    """Yield (module_name, mode) from YAML module-entry dictionaries."""
    for entry in entries or []:
        if not isinstance(entry, dict) or len(entry) != 1:
            continue
        name, mode = next(iter(entry.items()))
        if isinstance(name, str) and isinstance(mode, str):
            yield name, mode


def _canonical_non_event_entries(
    base_config: Dict[str, Any], all_modules: List[Dict[str, Any]]
) -> List[CanonicalEntry]:
    """Flatten the canonical input pipeline into eligible non-event entries.

    A canonical entry is one concrete occurrence of a module in the base run
    file: (phase_name, module_name, processing_mode). An entry is eligible when
    the module is fuzz-discoverable and the occurrence uses one of the fuzzer's
    non-event modes. Event consumers are deliberately excluded because they
    require same-phase producer wiring and event-contract handling that the
    current fuzzer keeps out of scope.

    The valid-subset sampler intentionally draws from the model package's
    canonical run file and preserves its phase/order. This keeps scientific
    ordering explicit in user configuration, matching the architecture vision,
    while still producing randomized subsets for stress testing.
    """
    eligible_modes = {m["name"]: set(m["modes"]) for m in all_modules}
    snapshot_names = {m["name"] for m in all_modules if m["snapshot"]}
    modules = base_config.get("modules") or {}
    result: List[CanonicalEntry] = []

    for name, mode in _module_entry_items(modules.get("pre_timestep") or []):
        if mode in eligible_modes.get(name, set()):
            result.append(("pre_timestep", name, mode))

    for phase_name, entries in (modules.get("phases") or {}).items():
        for name, mode in _module_entry_items(entries or []):
            if mode in eligible_modes.get(name, set()):
                result.append((phase_name, name, mode))

    for name, mode in _module_entry_items(modules.get("post_timestep") or []):
        if mode in eligible_modes.get(name, set()):
            result.append(("post_timestep", name, mode))

    for name, mode in _module_entry_items(modules.get("post_snapshot") or []):
        if mode == SNAPSHOT_MODE and name in snapshot_names:
            result.append(("post_snapshot", name, mode))

    if not result:
        sys.exit(
            "ERROR: --sampling valid-subset requires the base config to contain "
            "at least one non-event fuzzable module"
        )

    return result


def _add_if_canonical(
    selected: Set[CanonicalEntry],
    canonical_set: Set[CanonicalEntry],
    phase: str,
    name: str,
    mode: str,
) -> bool:
    """Add a required module only when the canonical pipeline contains it."""
    entry = (phase, name, mode)
    if entry in canonical_set and entry not in selected:
        selected.add(entry)
        return True
    return False


def _close_sage16_dependencies(
    selected: Set[CanonicalEntry], canonical_entries: List[CanonicalEntry]
) -> None:
    """Mutate selected entries to satisfy known hard SAGE16 ordering contracts.

    These are the module-init contracts that otherwise dominate fully random
    dense fuzz runs. The order itself is not solved here; it remains the
    canonical order from the run file.
    """
    canonical_set = set(canonical_entries)

    while True:
        changed = False
        selected_names = {name for _, name, _ in selected}

        if "sage_apply_infall" in selected_names:
            changed |= _add_if_canonical(
                selected,
                canonical_set,
                "pre_timestep",
                "sage_prepare_infall_budget",
                "process_full_halo",
            )

        if "sage_apply_cooling" in selected_names:
            changed |= _add_if_canonical(
                selected,
                canonical_set,
                "galaxy_physics",
                "sage_calculate_cooling_budget",
                "process_by_galaxy",
            )

        if (
            "sage_calculate_star_formation" in selected_names
            or "sage_calculate_supernova_feedback" in selected_names
        ):
            changed |= _add_if_canonical(
                selected,
                canonical_set,
                "galaxy_physics",
                "sage_apply_star_formation_supernova",
                "process_by_galaxy",
            )

        if "sage_resolve_mergers_and_disruption" in selected_names:
            changed |= _add_if_canonical(
                selected,
                canonical_set,
                "pre_timestep",
                "sage_initialise_merger_clock",
                "process_full_halo",
            )

        if not changed:
            return


def _close_sham_dependencies(
    selected: Set[CanonicalEntry], canonical_entries: List[CanonicalEntry]
) -> None:
    """Mutate selected entries to satisfy the SHAM order rule (models/sham/shared/sham_pipeline.h).

    The halo history and its survival module run together or not at all, and a matching module needs
    both, so a pipeline with any entry gets the two.
    """
    canonical_set = set(canonical_entries)
    if selected:
        for name in ("sham_halo_history", "sham_retire_orphans"):
            _add_if_canonical(selected, canonical_set, "pre_timestep", name, "process_full_halo")


def _close_known_dependencies(
    model: str, selected: Set[CanonicalEntry], canonical_entries: List[CanonicalEntry]
) -> None:
    """Apply model-specific dependency closure for valid-subset sampling.

    Dependency closure adds required canonical entries when a selected module
    has a hard startup contract on another module being present. It does not
    invent phases or reorder modules; if a required entry is absent from the
    canonical pipeline, it is not added. That keeps this mode a subset sampler,
    not a generic dependency solver.
    """
    if model == "sage16":
        _close_sage16_dependencies(selected, canonical_entries)
    elif model == "sham":
        _close_sham_dependencies(selected, canonical_entries)


def _entries_by_phase(
    selected: Set[CanonicalEntry], canonical_entries: List[CanonicalEntry]
) -> Dict[str, List[Tuple[str, str]]]:
    """Return selected entries grouped by phase in canonical order."""
    grouped: Dict[str, List[Tuple[str, str]]] = {}
    for phase, name, mode in canonical_entries:
        if (phase, name, mode) in selected:
            grouped.setdefault(phase, []).append((name, mode))
    return grouped


def _build_config_from_phase_entries(
    base_config: Dict[str, Any],
    all_modules: List[Dict[str, Any]],
    output_dir: Path,
    grouped: Dict[str, List[Tuple[str, str]]],
) -> Dict[str, Any]:
    """Build a fuzz run config from grouped phase entries."""
    modules_block: Dict[str, Any] = {}

    pre_entries = _slot_entries(grouped.get("pre_timestep", []))
    if pre_entries is not None:
        modules_block["pre_timestep"] = pre_entries

    phases_block: Dict[str, Any] = {}
    for phase_name, entries in grouped.items():
        if phase_name in ("pre_timestep", "post_timestep", "post_snapshot"):
            continue
        phase_entries = _slot_entries(entries)
        if phase_entries is not None:
            phases_block[phase_name] = phase_entries
    if phases_block:
        modules_block["phases"] = phases_block

    post_entries = _slot_entries(grouped.get("post_timestep", []))
    if post_entries is not None:
        modules_block["post_timestep"] = post_entries

    snapshot_entries = _slot_entries(grouped.get("post_snapshot", []))
    if snapshot_entries is not None:
        modules_block["post_snapshot"] = snapshot_entries

    configured = [name for entries in grouped.values() for name, _ in entries]
    modules_block["parameters"] = _declared_parameters(base_config, all_modules, configured)

    return {
        "model": base_config["model"],
        "simulation": base_config["simulation"],
        "output": _output_block(base_config, output_dir),
        "SubSteps": FUZZ_SUBSTEPS,
        "modules": modules_block,
    }


def generate_valid_subset_config(
    seed: int,
    model: str,
    base_config: Dict[str, Any],
    all_modules: List[Dict[str, Any]],
    output_dir: Path,
) -> Dict[str, Any]:
    """Generate a random dependency-closed subset of the canonical pipeline.

    "Valid subset" means:
    - every module entry comes from the canonical base config;
    - selected entries keep their canonical lifecycle phase and relative order;
    - only non-event processing modes are included;
    - known hard dependency contracts for the model are closed by adding the
      canonical prerequisite entries.

    The result is intended to pass Mimic's structural ordering checks while
    still varying which chunks of the canonical physics pipeline execute. It may
    still produce scientifically incomplete pipelines or module warnings.
    """
    rng = random.Random(seed)
    canonical_entries = _canonical_non_event_entries(base_config, all_modules)

    # Bias toward larger valid pipelines while still sampling empty/sparse cases.
    density_roll = rng.random()
    if density_roll < 0.05:
        density = 0.0
    elif density_roll < 0.20:
        density = 1.0
    else:
        density = rng.uniform(0.45, 0.95)

    selected = {entry for entry in canonical_entries if rng.random() < density}
    _close_known_dependencies(model, selected, canonical_entries)
    grouped = _entries_by_phase(selected, canonical_entries)
    return _build_config_from_phase_entries(base_config, all_modules, output_dir, grouped)


def generate_fuzz_config(
    seed: int,
    model: str,
    base_config: Dict[str, Any],
    all_modules: List[Dict[str, Any]],
    output_dir: Path,
    sampling: str,
) -> Dict[str, Any]:
    """Dispatch to the selected fuzz config generator."""
    if sampling == SAMPLING_VALID_SUBSET:
        return generate_valid_subset_config(seed, model, base_config, all_modules, output_dir)
    return generate_config(seed, base_config, all_modules, output_dir)


def _count_modules(config: Dict[str, Any]) -> int:
    """Count total module entries in a fuzz config."""
    modules = config.get("modules") or {}
    count = 0
    for key in ("pre_timestep", "post_timestep", "post_snapshot"):
        count += len(modules.get(key) or [])
    for entries in (modules.get("phases") or {}).values():
        count += len(entries or [])
    return count


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------


def run_mimic(config: Dict[str, Any], timeout: int) -> Tuple[int, str, str]:
    """Write config to a temp file, run mimic, return (exit_code, stdout, stderr).

    Returns exit_code=-1 on timeout.
    """
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".yaml", prefix="fuzz_config_", delete=False
    ) as fh:
        yaml.dump(config, fh, default_flow_style=False, sort_keys=False)
        config_path = fh.name

    try:
        proc = subprocess.run(
            [str(MIMIC_BIN), config_path],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return proc.returncode, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired:
        return -1, "", f"TIMEOUT after {timeout}s"
    finally:
        try:
            os.unlink(config_path)
        except OSError:
            pass


def run_mimic_dropping_unread(config: Dict[str, Any], timeout: int) -> Tuple[int, str, str]:
    """Run mimic; if it refuses unread modules.parameters keys, drop exactly those and rerun once.

    A module may declare a key it reads only beside another module, so the declared set can
    still hold a key the chosen pipeline never reads; that refusal is the generator's doing, not
    the pipeline's, in strict mode too. The config is updated in place, so a saved failure holds
    the run that failed, and the rerun's stdout starts with a line naming the dropped keys.
    """
    exit_code, stdout, stderr = run_mimic(config, timeout)
    unread = set(_UNREAD_PARAMETER_PATTERN.findall(stdout + stderr))
    if exit_code != 0 and unread:
        parameters = config["modules"]["parameters"]
        config["modules"]["parameters"] = {k: v for k, v in parameters.items() if k not in unread}
        exit_code, stdout, stderr = run_mimic(config, timeout)
        stdout = f"fuzz: reran without unread parameters {sorted(unread)}\n" + stdout
    return exit_code, stdout, stderr


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------


def classify(exit_code: int, stdout: str, stderr: str, strict: bool = False) -> Tuple[str, str]:
    """Return (status, reason).

    status is one of:
        'PASS'       — clean run, no errors
        'VALIDATION' — Mimic refused the config at startup with an error _VALIDATION_PATTERN
                       recognises; expected behaviour, not a framework bug (non-strict mode only)
        'FAIL'       — unexpected error: crash, runtime data failure, IO error, etc.

    In strict mode VALIDATION is promoted to FAIL so every rejection is surfaced.
    """
    if exit_code == -1:
        return "FAIL", "TIMEOUT"

    # Scan both streams; Mimic normally routes ERROR/FATAL to stderr but check
    # both to be safe.
    error_lines = [
        ln
        for ln in (stdout + stderr).splitlines()
        if any(ln.lstrip().startswith(p) for p in _ERROR_PREFIXES)
    ]

    if exit_code != 0:
        if error_lines:
            first = error_lines[0]
            reason = f"exit={exit_code} — {first[:200]}"
            if not strict and _VALIDATION_PATTERN.search(first):
                return "VALIDATION", reason
        elif stderr.strip():
            reason = f"exit={exit_code} — {stderr.strip().splitlines()[-1][:200]}"
        else:
            reason = f"exit={exit_code} (no error message captured)"
        return "FAIL", reason

    if error_lines:
        # Exit 0 but ERROR/FATAL in output — always a failure regardless of mode.
        return "FAIL", f"exit=0 but ERROR in output — {error_lines[0][:200]}"

    return "PASS", ""


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------


def save_failure(
    log_dir: Path,
    seed: int,
    config: Dict[str, Any],
    stdout: str,
    stderr: str,
    reason: str,
) -> Path:
    """Persist a failing run under archive/fuzz-logs/failures/<seed>/."""
    failure_dir = log_dir / "failures" / str(seed)
    failure_dir.mkdir(parents=True, exist_ok=True)
    (failure_dir / "config.yaml").write_text(
        yaml.dump(config, default_flow_style=False, sort_keys=False)
    )
    (failure_dir / "stdout.txt").write_text(stdout)
    (failure_dir / "stderr.txt").write_text(stderr)
    (failure_dir / "result.txt").write_text(f"FAIL: {reason}\n")
    return failure_dir


def _append_summary(summary_log: Path, line: str) -> None:
    with summary_log.open("a") as fh:
        fh.write(line + "\n")


# ---------------------------------------------------------------------------
# Single-run helper
# ---------------------------------------------------------------------------


def run_one(
    seed: int,
    model: str,
    base_config: Dict[str, Any],
    all_modules: List[Dict[str, Any]],
    log_dir: Path,
    timeout: int,
    summary_log: Optional[Path] = None,
    strict: bool = False,
    sampling: str = SAMPLING_RANDOM,
) -> str:
    """Run one fuzz iteration. Returns 'PASS', 'VALIDATION', or 'FAIL'."""
    with tempfile.TemporaryDirectory(prefix="mimic_fuzz_out_") as output_dir:
        config = generate_fuzz_config(
            seed, model, base_config, all_modules, Path(output_dir), sampling
        )
        t0 = time.monotonic()
        exit_code, stdout, stderr = run_mimic_dropping_unread(config, timeout)
        elapsed = time.monotonic() - t0

    status, reason = classify(exit_code, stdout, stderr, strict=strict)
    module_count = _count_modules(config)
    timestamp = datetime.now().isoformat(timespec="seconds")

    summary_line = (
        f"{timestamp}  seed={seed:>12}  modules={module_count:>2}"
        f"  duration={elapsed:>6.2f}s  {status}" + (f"  -- {reason}" if reason else "")
    )

    if summary_log is not None:
        _append_summary(summary_log, summary_line)

    if status == "FAIL":
        failure_dir = save_failure(log_dir, seed, config, stdout, stderr, reason)
        print(f"FAIL  seed={seed}  {reason}")
        print(f"      saved → {failure_dir}")

    return status


# ---------------------------------------------------------------------------
# Replay helper (single seed, full output to console)
# ---------------------------------------------------------------------------


def replay_seed(
    seed: int,
    model: str,
    base_config: Dict[str, Any],
    all_modules: List[Dict[str, Any]],
    log_dir: Path,
    timeout: int,
    strict: bool = False,
    sampling: str = SAMPLING_RANDOM,
) -> str:
    """Replay a single seed and print the full config and output. Returns status string."""
    with tempfile.TemporaryDirectory(prefix="mimic_fuzz_out_") as output_dir:
        config = generate_fuzz_config(
            seed, model, base_config, all_modules, Path(output_dir), sampling
        )

        t0 = time.monotonic()
        exit_code, stdout, stderr = run_mimic_dropping_unread(config, timeout)
        elapsed = time.monotonic() - t0

        print(f"=== Config for seed={seed} (as run) ===")
        print(yaml.dump(config, default_flow_style=False, sort_keys=False))

    status, reason = classify(exit_code, stdout, stderr, strict=strict)

    print("=== stdout ===")
    print(stdout or "(empty)")
    print("=== stderr ===")
    print(stderr or "(empty)")
    print("=== result ===")
    print(
        f"exit_code={exit_code}  duration={elapsed:.2f}s  {status}"
        + (f"  -- {reason}" if reason else "")
    )

    if status == "FAIL":
        failure_dir = save_failure(log_dir, seed, config, stdout, stderr, reason)
        print(f"saved → {failure_dir}")

    return status


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--runs",
        type=int,
        default=None,
        help="Stop after N completed runs (default: run until interrupted)",
    )
    parser.add_argument(
        "--hours",
        type=float,
        default=None,
        help="Stop after H hours (default: run until interrupted)",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="Replay one specific seed and exit (for debugging failures)",
    )
    parser.add_argument("--model", default="sage16", help="Model package name (default: sage16)")
    parser.add_argument(
        "--simulation",
        default="mini-millennium",
        help="Simulation package name (default: mini-millennium)",
    )
    parser.add_argument(
        "--timeout", type=int, default=120, help="Per-run timeout in seconds (default: 120)"
    )
    parser.add_argument(
        "--log-dir", default=None, help="Log directory (default: archive/fuzz-logs)"
    )
    parser.add_argument(
        "--progress-every",
        type=int,
        default=10,
        help="Print progress summary every N runs (default: 10)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Treat recognised startup refusals as failures (default: count them separately)",
    )
    parser.add_argument(
        "--sampling",
        choices=(SAMPLING_RANDOM, SAMPLING_VALID_SUBSET),
        default=SAMPLING_RANDOM,
        help=(
            "Config sampling strategy: 'random' scatters modules freely; "
            "'valid-subset' samples dependency-closed subsets of the canonical "
            "input pipeline (default: random)"
        ),
    )
    args = parser.parse_args()

    if not MIMIC_BIN.exists():
        sys.exit(f"ERROR: mimic binary not found at {MIMIC_BIN}. Run 'make' first.")

    all_modules = discover_modules(args.model, is_horizontal_package(args.simulation))
    base_config = load_base_config(args.model, args.simulation)

    print(f"Mimic pipeline fuzzer")
    print(f"  model        : {args.model}")
    print(f"  simulation   : {args.simulation}")
    module_names = ", ".join(m["name"] for m in all_modules)
    print(f"  modules      : {len(all_modules)} fuzzable ({module_names})")
    snapshots = _output_block(base_config, Path())["snapshot_list"] or "all"
    print(f"  snapshots    : {snapshots}  substeps: {FUZZ_SUBSTEPS}")
    print(f"  timeout      : {args.timeout}s per run")
    print(f"  sampling     : {args.sampling}")

    log_dir = Path(args.log_dir) if args.log_dir else REPO_ROOT / "archive" / "fuzz-logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    summary_log = log_dir / "summary.log"

    print(f"  log dir      : {log_dir}")
    print(f"  summary log  : {summary_log}")

    if args.strict:
        print(f"  mode         : strict (recognised startup refusals count as failures)")
    else:
        print(f"  mode         : default (recognised startup refusals counted separately)")

    # Single-seed replay mode
    if args.seed is not None:
        print()
        status = replay_seed(
            args.seed,
            args.model,
            base_config,
            all_modules,
            log_dir,
            args.timeout,
            strict=args.strict,
            sampling=args.sampling,
        )
        sys.exit(1 if status == "FAIL" else 0)

    # Determine stop conditions
    deadline: Optional[datetime] = None
    if args.hours is not None:
        deadline = datetime.now() + timedelta(hours=args.hours)
        print(f"  stop after   : {args.hours}h  (at {deadline.strftime('%Y-%m-%d %H:%M:%S')})")
    if args.runs is not None:
        print(f"  stop after   : {args.runs} runs")
    if deadline is None and args.runs is None:
        print(f"  stop after   : Ctrl-C")

    print()

    runs_done = 0
    passes = 0
    validations = 0
    fails = 0

    try:
        while True:
            if args.runs is not None and runs_done >= args.runs:
                break
            if deadline is not None and datetime.now() >= deadline:
                break

            seed = random.randint(0, 2**32 - 1)
            status = run_one(
                seed,
                args.model,
                base_config,
                all_modules,
                log_dir,
                args.timeout,
                summary_log,
                strict=args.strict,
                sampling=args.sampling,
            )

            runs_done += 1
            if status == "PASS":
                passes += 1
            elif status == "VALIDATION":
                validations += 1
            else:
                fails += 1

            if runs_done % args.progress_every == 0:
                parts = [f"{passes} passed"]
                if validations:
                    parts.append(f"{validations} validation")
                if fails:
                    parts.append(f"{fails} FAILED")
                print(f"  [{runs_done:>6} runs]  {', '.join(parts)}")

    except KeyboardInterrupt:
        print()

    val_tag = f", {validations} validation (startup refusals)" if validations else ""
    print(f"\nDone. {runs_done} runs: {passes} passed{val_tag}, {fails} failed.")
    if fails:
        print(f"Failures saved to: {log_dir / 'failures'}")
        replay = (
            f"python3 scripts/fuzz_pipeline.py --model {args.model} "
            f"--simulation {args.simulation} --sampling {args.sampling} "
            f"--timeout {args.timeout}" + (" --strict" if args.strict else "")
        )
        print(f"Replay a failure:  {replay} --seed <seed>")
    sys.exit(1 if fails > 0 else 0)


if __name__ == "__main__":
    main()
