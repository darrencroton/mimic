#!/usr/bin/env python3
"""
Generated Code Validator for Mimic

Verifies that generated files in the working tree are up-to-date with their
source metadata. Generated files are build artifacts and are not committed.

Current scope:
- Property metadata outputs generated from halo/model property YAML
- Module-generated event and rate contract headers

Usage:
    MODEL=sage16 python3 scripts/check_generated.py

Exit codes:
    0 - All generated files are up-to-date
    1 - Generated files are out of date or missing
"""

import hashlib
import json
import os
import sys
from pathlib import Path
from typing import List, Optional, Tuple

from discovery import (
    REPO_ROOT,
    generated_module_dir,
    halo_property_files,
    model_property_files,
    module_metadata_files,
    parameter_unit_files,
    rel,
    simulation_root,
    standalone_module_files,
)
from snapshot_arrays import SnapshotArrayLength, resolve_for_build, update_source_hash

# ==============================================================================
# PATHS
# ==============================================================================

# Property YAML inputs. Production generation only: the test-fixture property files a
# test build adds are not hashed here, so run these checks without TEST_BUILD.
PROPERTY_YAML_FILES = halo_property_files() + model_property_files() + parameter_unit_files()
# The galaxy property files among them, which decide whether the build is per-snapshot.
GALAXY_PROPERTY_YAML_FILES = model_property_files()

# Property-generated files to check
PROPERTY_GENERATED_FILES = [
    REPO_ROOT / "src" / "include" / "generated" / "property_defs.h",
    REPO_ROOT / "src" / "include" / "generated" / "reservoir_table.h",
    REPO_ROOT / "src" / "include" / "generated" / "raw_halo_defs.h",
    REPO_ROOT / "src" / "include" / "generated" / "reference_units.h",
    REPO_ROOT / "src" / "include" / "generated" / "unit_registry.h",
    REPO_ROOT / "src" / "include" / "generated" / "tree_property_accessors.h",
    REPO_ROOT / "src" / "include" / "generated" / "read_tree_hdf5_properties.inc",
    REPO_ROOT / "src" / "include" / "generated" / "catalog_field_metadata.inc",
    REPO_ROOT / "src" / "include" / "generated" / "parameter_unit_conversions.h",
    REPO_ROOT / "src" / "include" / "generated" / "populate_halo_payload.inc",
    REPO_ROOT / "src" / "include" / "generated" / "property_test_helpers.h",
    REPO_ROOT / "src" / "include" / "generated" / "copy_to_output.inc",
    REPO_ROOT / "src" / "include" / "generated" / "hdf5_field_count.inc",
    REPO_ROOT / "src" / "include" / "generated" / "hdf5_field_definitions.inc",
    REPO_ROOT / "src" / "include" / "generated" / "hdf5_field_metadata.inc",
    REPO_ROOT / "src" / "include" / "generated" / "output_schema_writer.inc",
    REPO_ROOT / "tests" / "generated" / "property_ranges.json",
]

# Module metadata inputs / generated outputs. The shared processing-mode
# descriptors are a module-generation input alongside the generator itself.
MODULE_MODES_PY = REPO_ROOT / "scripts" / "module_modes.py"
MODULE_EVENT_CONTRACTS_H = generated_module_dir() / "event_contracts.h"
MODULE_RATE_CONTRACTS_H = generated_module_dir() / "rate_contracts.h"
MODULE_GENERATED_FILES = [MODULE_EVENT_CONTRACTS_H, MODULE_RATE_CONTRACTS_H]

# ==============================================================================
# UTILITIES
# ==============================================================================


def property_snapshot_array() -> Optional[SnapshotArrayLength]:
    """Return the per-snapshot length of the hashed galaxy files, or None when none is declared.

    Raises:
        ValueError: A per-snapshot property is declared and the selected
            simulation's snapshot list is missing, empty or too long.
    """
    return resolve_for_build(GALAXY_PROPERTY_YAML_FILES, simulation_root())


def compute_property_yaml_hash(snapshot_array: Optional[SnapshotArrayLength]) -> str:
    """Compute MD5 hash of property-generation inputs (same logic as generator).

    Args:
        snapshot_array: The resolved per-snapshot length, from
            property_snapshot_array(); None adds no per-snapshot term. It has
            no default, so no caller gets the no-array hash by leaving it out.
    """
    md5 = hashlib.md5()

    generator_path = REPO_ROOT / "scripts" / "generate_properties.py"
    if not generator_path.exists():
        return ""
    md5.update(rel(generator_path).encode("utf-8"))
    md5.update(generator_path.read_bytes())

    # Hash every property package in the same order as the generator.
    for yaml_file in PROPERTY_YAML_FILES:
        if not yaml_file.exists():
            return ""
        with open(yaml_file, "rb") as f:
            md5.update(rel(yaml_file).encode("utf-8"))
            md5.update(f.read())

    update_source_hash(md5, snapshot_array)
    return md5.hexdigest()


def discover_module_metadata_entries() -> List[Tuple[str, str, Path]]:
    """Discover module metadata inputs using the same file-selection rules as the generator.

    Returns:
        Tuples of (kind, module_name, path).
    """
    entries: List[Tuple[str, str, Path]] = []

    for yaml_path in module_metadata_files():
        entries.append(("yaml", yaml_path.parent.name, yaml_path))

    for c_file in standalone_module_files():
        entries.append(("standalone", c_file.stem, c_file))

    entries.sort(key=lambda entry: entry[1])
    return entries


def compute_module_metadata_hash() -> str:
    """Compute MD5 hash of module-generation inputs (same logic as the generator)."""
    entries = discover_module_metadata_entries()
    if not entries:
        return ""

    md5 = hashlib.md5()
    generator_path = REPO_ROOT / "scripts" / "generate_module_registry.py"
    if not generator_path.exists():
        return ""
    md5.update(rel(generator_path).encode("utf-8"))
    md5.update(generator_path.read_bytes())

    # Same path and bytes as compute_metadata_hash() in the generator.
    if not MODULE_MODES_PY.exists():
        return ""
    md5.update(rel(MODULE_MODES_PY).encode("utf-8"))
    md5.update(MODULE_MODES_PY.read_bytes())

    for kind, _module_name, path in entries:
        if kind == "standalone":
            md5.update(f"standalone:{rel(path)}".encode("utf-8"))
        with open(path, "rb") as f:
            md5.update(f.read())

    return md5.hexdigest()


def extract_yaml_hash_from_file(path: Path) -> str:
    """Extract 'Source MD5:' hash from generated file header."""
    if not path.exists():
        return ""

    try:
        if path.suffix == ".json":
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data.get("_metadata", {}).get("source_md5", "")

        with open(path, "r", encoding="utf-8") as f:
            # Read first 20 lines (hash should be in header)
            for _ in range(20):
                line = f.readline()
                if not line:
                    break
                # Look for "Source MD5: <hash>"
                if "Source MD5:" in line:
                    # Extract hash (32 hex chars)
                    parts = line.split("Source MD5:")
                    if len(parts) >= 2:
                        hash_str = parts[1].strip().strip("*/").strip()
                        if len(hash_str) == 32:  # MD5 is 32 hex chars
                            return hash_str
    except Exception:
        return ""

    return ""


def check_file_exists(path: Path, description: str) -> bool:
    """Check if file exists and report."""
    if not path.exists():
        print(f"✗ MISSING: {description}")
        print(f"  Expected: {path.relative_to(REPO_ROOT)}")
        return False
    return True


# ==============================================================================
# VALIDATION
# ==============================================================================


def validate_property_yaml_files() -> bool:
    """Check that property YAML metadata files exist."""
    all_exist = True
    for yaml_file in PROPERTY_YAML_FILES:
        if not check_file_exists(yaml_file, f"Property metadata: {yaml_file.name}"):
            all_exist = False
    return all_exist


def validate_module_metadata_inputs() -> bool:
    """Check that module metadata inputs can be discovered."""
    entries = discover_module_metadata_entries()
    if not entries:
        print("✗ MISSING: No module metadata inputs discovered")
        print("  Expected under configured model/module roots")
        return False
    return True


def validate_generated_files(files: List[Path], description: str) -> bool:
    """Check that all generated files in a set exist."""
    all_exist = True
    for gen_file in files:
        if not check_file_exists(gen_file, f"{description}: {gen_file.name}"):
            all_exist = False
    return all_exist


def check_hashes(files: List[Path], current_hash: str, scope_label: str) -> bool:
    """Check if generated files match current metadata via embedded MD5 hash."""
    if not current_hash:
        print(f"✗ ERROR: Cannot compute {scope_label} hash (inputs missing or unreadable)")
        return False

    mismatches = []  # (filename, embedded_hash) for each out-of-date file
    missing_hash = []

    for gen_file in files:
        if not gen_file.exists():
            mismatches.append((gen_file.name, "(file missing)"))
            continue

        embedded_hash = extract_yaml_hash_from_file(gen_file)
        if not embedded_hash:
            missing_hash.append(gen_file.name)
            continue

        if embedded_hash != current_hash:
            mismatches.append((gen_file.name, embedded_hash))

    if missing_hash:
        print(f"✗ WARNING: Some {scope_label} files are missing embedded hash")
        for filename in missing_hash:
            print(f"    - {filename}")
        print()

    if mismatches:
        print(f"✗ OUT OF DATE: {scope_label} changed, generated files need updating")
        print()
        print(f"  Current {scope_label} hash: {current_hash}")
        print()
        print("  Files need regeneration (embedded hash shown):")
        for filename, embedded in mismatches:
            print(f"    - {filename}: {embedded}")
        return False

    return True


def check_file_markers(files: List[Path], scope_label: str) -> bool:
    """Check that generated files have the AUTO-GENERATED marker."""

    marker = b"AUTO-GENERATED"
    missing_marker = []

    for gen_file in files:
        if not gen_file.exists():
            continue

        if gen_file.suffix == ".json":
            with open(gen_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if data.get("_metadata", {}).get("auto_generated") is True:
                continue
            missing_marker.append(gen_file.name)
            continue

        with open(gen_file, "rb") as f:
            first_100_bytes = f.read(100)
            if marker not in first_100_bytes:
                missing_marker.append(gen_file.name)

    if missing_marker:
        print(f"✗ WARNING: {scope_label} files missing AUTO-GENERATED marker")
        print("  (May be hand-written files, not generated)")
        print()
        for filename in missing_marker:
            print(f"    - {filename}")
        return False

    return True


# ==============================================================================
# MAIN
# ==============================================================================


def main():
    """Main entry point."""

    print("=" * 70)
    print("Checking Generated Code Status")
    print("=" * 70)
    print()

    checks_passed = 0
    checks_total = 6

    # Check 1: Property YAML files exist
    print("[1/6] Checking property YAML metadata files...")
    if validate_property_yaml_files():
        print("✓ All property YAML metadata files present")
        checks_passed += 1
    print()

    # Check 2: Module metadata inputs exist
    print("[2/6] Checking module metadata inputs...")
    if validate_module_metadata_inputs():
        print("✓ Module metadata inputs discovered successfully")
        checks_passed += 1
    print()

    # Check 3: Generated files exist
    print("[3/6] Checking generated files...")
    property_files_ok = validate_generated_files(
        PROPERTY_GENERATED_FILES, "Property-generated file"
    )
    module_files_ok = validate_generated_files(MODULE_GENERATED_FILES, "Module-generated file")
    if property_files_ok and module_files_ok:
        total_files = len(PROPERTY_GENERATED_FILES) + len(MODULE_GENERATED_FILES)
        print(f"✓ All {total_files} generated files present")
        checks_passed += 1
    print()

    # Check 4: Property hash consistency
    print("[4/6] Checking property metadata hash consistency...")
    try:
        property_hash = compute_property_yaml_hash(property_snapshot_array())
    except ValueError as exc:
        print(f"✗ ERROR: {exc}")
        property_hash = ""
    if check_hashes(
        PROPERTY_GENERATED_FILES,
        property_hash,
        "property metadata",
    ):
        print("✓ Property-generated files match current property metadata")
        checks_passed += 1
    print()

    # Check 5: Module hash consistency
    print("[5/6] Checking module metadata hash consistency...")
    if check_hashes(
        MODULE_GENERATED_FILES,
        compute_module_metadata_hash(),
        "module metadata",
    ):
        print("✓ Module-generated files match current module metadata")
        checks_passed += 1
    print()

    # Check 6: AUTO-GENERATED marker
    print("[6/6] Checking AUTO-GENERATED markers...")
    all_generated_files = PROPERTY_GENERATED_FILES + MODULE_GENERATED_FILES
    if check_file_markers(all_generated_files, "Generated"):
        print("✓ All generated files have proper markers")
        checks_passed += 1
    print()

    # Summary
    print("=" * 70)
    if checks_passed == checks_total:
        print("✓ PASS: All checks passed")
        print("=" * 70)
        print()
        print("Generated code is up-to-date with property and module metadata.")
        return 0
    else:
        print(f"✗ FAIL: {checks_total - checks_passed} check(s) failed")
        print("=" * 70)
        print()
        print("ACTION REQUIRED:")
        print(
            f"  Run: make MODEL={os.environ.get('MODEL') or '<MODEL>'} "
            f"SIMULATION={os.environ.get('SIMULATION') or '<SIMULATION>'} generate"
        )
        print()
        print("This will refresh ignored build artifacts from property and module metadata.")
        print()
        return 1


if __name__ == "__main__":
    sys.exit(main())
