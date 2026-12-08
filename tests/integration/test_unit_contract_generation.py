#!/usr/bin/env python3
"""Generator-level tests for the Mimic unit contract.

These exercise the catalog/parameter/output conversion-expression generator
directly so the non-identity paths are covered without an Uchuu fixture. They
also exercise per-snapshot galaxy properties on synthetic metadata: what the
generator emits for them, what it refuses, the length helper that sizes them
(scripts/snapshot_arrays.py) and the source hash that length joins.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).parent.parent))

import check_generated
import generate_properties
import snapshot_arrays
from discovery import (
    REPO_ROOT,
    halo_property_files,
    model_property_files,
    parameter_unit_files,
    rel,
    simulation_root,
    test_property_files,
)
from framework import TestSkipped, run_test_suite
from generate_properties import (
    _effective_h_convention,
    _linear_conversion_expr,
    _unit_info,
    attach_output_conversions,
    core_property_files,
    generate_catalog_field_metadata_inc,
    generate_copy_to_output,
    generate_hdf5_field_count,
    generate_hdf5_field_definitions,
    generate_hdf5_field_metadata,
    generate_output_schema_writer,
    generate_property_defs_h,
    generate_property_test_helpers,
    generate_raw_halo_defs_h,
    generate_tree_property_accessors_h,
    generate_validation_manifest,
    load_core_metadata,
    merge_property_packages,
    normalize_catalog_contract,
    reference_units_from_core,
    validate_property,
)
from snapshot_arrays import SnapshotArrayLength


def test_non_identity_catalog_mass_to_reference_factor():
    expr = _linear_conversion_expr(
        "Msun",
        "free",
        "1e10 Msun/h",
        "carried",
        "test non-identity catalog mass",
    )
    assert expr != "1.0", "non-reference catalog mass must not generate identity conversion"
    assert "MimicConfig.Hubble_h" in expr, "h-free mass must be converted to h-carried reference"
    assert "1e-10" in expr, "Msun to 1e10 Msun/h must include a 1e-10 scale factor"


def test_h_free_length_to_carried_reference_multiplies_by_h():
    # A physical (h-free) Mpc length converted into the h-carried Mpc/h reference
    # is a pure factor of little-h, with no scale change.
    expr = _linear_conversion_expr("Mpc", "free", "Mpc/h", "carried", "test h-free length")
    assert expr == "MimicConfig.Hubble_h", expr


def test_identity_when_label_equals_reference():
    expr = _linear_conversion_expr(
        "1e10 Msun/h", "carried", "1e10 Msun/h", "carried", "test identity mass"
    )
    assert expr == "1.0", expr


def test_velocity_is_h_independent():
    expr = _linear_conversion_expr("km/s", "none", "km/s", "none", "test velocity")
    assert expr == "1.0", expr


def test_specific_angular_momentum_is_identity_when_carried():
    # Pins the Spin units-label contract: the registered "Mpc/h km/s" label
    # converts to itself as a literal "1.0", not merely a numerically-equal
    # expression. That identity rests on two registry-derived facts, pinned
    # here the same way the generator itself resolves them: the label's
    # effective h_convention derives to "carried" (via _effective_h_convention,
    # with no explicit override), and its dimension is
    # "specific_angular_momentum" (via _unit_info). Either drifting would
    # silently break the identity below without failing any other test.
    assert _effective_h_convention({"units": "Mpc/h km/s"}) == "carried"
    assert _unit_info("Mpc/h km/s")["dimension"] == "specific_angular_momentum"

    # The target side of the real generator path is resolved from
    # reference_units, not hardcoded -- pin that resolution too, so an edit to
    # core_properties.yaml's specific_angular_momentum entry (e.g. changing its
    # h_convention) fails this test rather than silently changing Spin values.
    reference_units = reference_units_from_core(load_core_metadata())
    sam_reference = reference_units["specific_angular_momentum"]
    assert sam_reference["label"] == "Mpc/h km/s"
    assert sam_reference["h_convention"] == "carried"

    expr = _linear_conversion_expr(
        "Mpc/h km/s",
        "carried",
        sam_reference["label"],
        sam_reference["h_convention"],
        "test specific angular momentum",
    )
    assert expr == "1.0", expr


def test_time_conversion_is_rejected():
    # The reference time unit is derived (length/velocity); registry-driven time
    # conversion must fail loudly rather than emit a silently wrong factor.
    try:
        _linear_conversion_expr("Gyr", "free", "Myr/h", "carried", "test time")
    except ValueError as exc:
        assert "time" in str(exc).lower(), str(exc)
        return
    raise AssertionError("time conversion must raise ValueError")


def _core_halo_props_and_reference_units():
    """Return (merged halo property map, reference unit dict) from core metadata YAML files."""
    core_meta = load_core_metadata()
    return (
        merge_property_packages(core_property_files(), "halo_properties"),
        reference_units_from_core(core_meta),
    )


def test_required_input_roles_generate_accessors_from_inline_bindings():
    halo_props, reference_units = _core_halo_props_and_reference_units()
    catalog_contract = {
        "path": Path("synthetic/halo_properties.yaml"),
        "catalog_fields": [
            {
                "name": "Desc",
                "type": "int",
                "units": "dimensionless",
                "provides_core_role": "Descendant",
            },
            {
                "name": "FirstProg",
                "type": "int",
                "units": "dimensionless",
                "provides_core_role": "FirstProgenitor",
            },
            {
                "name": "NextProg",
                "type": "int",
                "units": "dimensionless",
                "provides_core_role": "NextProgenitor",
            },
            {
                "name": "FirstFOF",
                "type": "int",
                "units": "dimensionless",
                "provides_core_role": "FirstHaloInFOFgroup",
            },
            {
                "name": "NextFOF",
                "type": "int",
                "units": "dimensionless",
                "provides_core_role": "NextHaloInFOFgroup",
            },
            {
                "name": "Snap",
                "type": "int",
                "units": "dimensionless",
                "provides_core_role": "SnapNum",
            },
            {
                "name": "NPart",
                "type": "int",
                "units": "particles",
                "provides_core_role": "Len",
            },
            {
                "name": "Mass200",
                "type": "float",
                "units": "1e10 Msun/h",
                "h_convention": "carried",
                "provides_core_role": "HaloMass",
            },
        ],
    }

    catalog_info = normalize_catalog_contract(halo_props, catalog_contract, reference_units)
    accessors = generate_tree_property_accessors_h(halo_props, catalog_info, "0" * 32)

    # Pins the calling convention as well as the array source: without the
    # signature assertion, reverting the accessors to (int halonr) over a
    # file-scope `view` object would still satisfy every check below.
    assert (
        "int64_t mimic_tree_get_FirstProgenitor(struct HaloInputView view, int64_t halonr)"
        in accessors
    )
    assert "view.halos[halonr].FirstProg" in accessors
    assert "mimic_tree_get_SnapNum" in accessors
    assert "view.halos[halonr].Snap" in accessors
    assert "mimic_tree_get_Len" in accessors
    assert "view.halos[halonr].NPart" in accessors
    assert "mimic_tree_get_HaloMass" in accessors
    assert "view.halos[halonr].Mass200" in accessors


def test_tree_link_core_roles_reject_non_integer_catalog_fields():
    halo_props, reference_units = _core_halo_props_and_reference_units()
    catalog_contract = {
        "path": Path("synthetic/halo_properties.yaml"),
        "catalog_fields": [
            {
                "name": "Desc",
                "type": "float",
                "units": "dimensionless",
                "provides_core_role": "Descendant",
            },
            {
                "name": "FirstProgenitor",
                "type": "int",
                "units": "dimensionless",
                "provides_core_role": "FirstProgenitor",
            },
            {
                "name": "NextProgenitor",
                "type": "int",
                "units": "dimensionless",
                "provides_core_role": "NextProgenitor",
            },
            {
                "name": "FirstHaloInFOFgroup",
                "type": "int",
                "units": "dimensionless",
                "provides_core_role": "FirstHaloInFOFgroup",
            },
            {
                "name": "NextHaloInFOFgroup",
                "type": "int",
                "units": "dimensionless",
                "provides_core_role": "NextHaloInFOFgroup",
            },
            {
                "name": "SnapNum",
                "type": "int",
                "units": "dimensionless",
                "provides_core_role": "SnapNum",
            },
            {"name": "Len", "type": "int", "units": "particles", "provides_core_role": "Len"},
            {
                "name": "M_Crit200",
                "type": "float",
                "units": "1e10 Msun/h",
                "h_convention": "carried",
                "provides_core_role": "HaloMass",
            },
        ],
    }

    try:
        normalize_catalog_contract(halo_props, catalog_contract, reference_units)
    except ValueError as exc:
        assert "core role 'Descendant' requires an int or long long catalog field" in str(exc)
        return
    raise AssertionError("non-integer tree-link role must raise ValueError")


# Core role -> synthetic catalog field name. The names deliberately differ from the
# role names so the generated accessors are seen to read the bound field.
_SYNTHETIC_ROLE_FIELDS = {
    "Descendant": "Desc",
    "FirstProgenitor": "FirstProg",
    "NextProgenitor": "NextProg",
    "FirstHaloInFOFgroup": "FirstFOF",
    "NextHaloInFOFgroup": "NextFOF",
    "SnapNum": "Snap",
    "Len": "NPart",
    "HaloMass": "Mass200",
}
_TREE_LINK_ROLES = (
    "Descendant",
    "FirstProgenitor",
    "NextProgenitor",
    "FirstHaloInFOFgroup",
    "NextHaloInFOFgroup",
)


def _synthetic_role_catalog(link_type="int", role_types=None):
    """Return a catalog contract binding every core role, links stored as `link_type`.

    `role_types` overrides the storage type of individual roles by role name.
    """
    role_types = role_types or {}
    fields = []
    for role, name in _SYNTHETIC_ROLE_FIELDS.items():
        if role == "HaloMass":
            field = {"type": "float", "units": "1e10 Msun/h", "h_convention": "carried"}
        elif role == "Len":
            field = {"type": "int", "units": "particles"}
        elif role == "SnapNum":
            field = {"type": "int", "units": "dimensionless"}
        else:
            field = {"type": link_type, "units": "dimensionless"}
        field["type"] = role_types.get(role, field["type"])
        fields.append({"name": name, **field, "provides_core_role": role})
    return {"path": Path("synthetic/halo_properties.yaml"), "catalog_fields": fields}


def _expect_role_type_error(catalog_contract, expected_message):
    halo_props, reference_units = _core_halo_props_and_reference_units()
    try:
        normalize_catalog_contract(halo_props, catalog_contract, reference_units)
    except ValueError as exc:
        assert expected_message in str(exc), str(exc)
        return
    raise AssertionError(f"expected ValueError containing {expected_message!r}")


def test_tree_link_core_roles_accept_long_long_catalog_fields():
    # A version 3 horizontal package stores its links as long long; the raw
    # record keeps that storage and every link accessor returns int64_t.
    halo_props, reference_units = _core_halo_props_and_reference_units()
    catalog_info = normalize_catalog_contract(
        halo_props, _synthetic_role_catalog("long long"), reference_units
    )
    accessors = generate_tree_property_accessors_h(halo_props, catalog_info, "0" * 32)
    raw_halo = generate_raw_halo_defs_h(catalog_info, "0" * 32)

    for role in _TREE_LINK_ROLES:
        field = _SYNTHETIC_ROLE_FIELDS[role]
        assert f"  long long {field};" in raw_halo, raw_halo
        assert (
            f"static inline int64_t mimic_tree_get_{role}"
            "(struct HaloInputView view, int64_t halonr)" in accessors
        ), accessors
        assert f"return (int64_t)(view.halos[halonr].{field});" in accessors, accessors
    # Index and count roles keep their int return type; only the index widens.
    assert (
        "static inline int mimic_tree_get_SnapNum(struct HaloInputView view, int64_t halonr)"
        in (accessors)
    )
    assert "static inline int mimic_tree_get_Len(struct HaloInputView view, int64_t halonr)" in (
        accessors
    )


def test_catalog_field_metadata_carries_compiled_declarations():
    # The horizontal-HDF5 v3 reader compares a file's /schema against this
    # table, so each entry must carry the on-disk dataset name, the declared
    # type and units, the *effective* h_convention (explicit, else derived from
    # the unit label, exactly as every conversion resolves it) and the core
    # role with its kind -- in catalog declaration order.
    halo_props, reference_units = _core_halo_props_and_reference_units()
    catalog = _synthetic_role_catalog("long long")
    catalog["catalog_fields"].append(
        {"name": "Extra", "source": "ExtraOnDisk", "type": "vec3_float", "units": "Mpc/h"}
    )
    catalog_info = normalize_catalog_contract(halo_props, catalog, reference_units)
    table = generate_catalog_field_metadata_inc(catalog_info, "0" * 32)
    entries = [line for line in table.splitlines() if line.startswith("CATALOG_FIELD(")]

    assert len(entries) == len(catalog["catalog_fields"]), table
    assert entries[0] == (
        'CATALOG_FIELD(Desc, "Desc", "long long", "dimensionless", "none", "Descendant", '
        '"tree_link")'
    ), entries[0]
    assert (
        'CATALOG_FIELD(Mass200, "Mass200", "float", "1e10 Msun/h", "carried", "HaloMass", '
        '"mass")' in entries
    ), table
    npart = 'CATALOG_FIELD(NPart, "NPart", "int", "particles", "none", "Len", "count")'
    assert npart in entries, table
    # No explicit h_convention: Mpc/h derives "carried" from the unit registry;
    # the dataset name is the entry's `source`, the member its `name`.
    assert entries[-1] == (
        'CATALOG_FIELD(Extra, "ExtraOnDisk", "vec3_float", "Mpc/h", "carried", "", "")'
    ), entries[-1]


def test_unitless_catalog_field_defaults_to_dimensionless():
    # normalize_catalog_contract accepts a field without `units` (validating it as
    # "dimensionless"), so the normalised entry must carry that default and the
    # metadata table must not fail resolving the h convention of a None label.
    halo_props, reference_units = _core_halo_props_and_reference_units()
    catalog = _synthetic_role_catalog("long long")
    catalog["catalog_fields"].append({"name": "Bare", "type": "float"})
    catalog_info = normalize_catalog_contract(halo_props, catalog, reference_units)
    table = generate_catalog_field_metadata_inc(catalog_info, "0" * 32)
    assert catalog_info["catalog_by_name"]["Bare"]["units"] == "dimensionless"
    entries = [line for line in table.splitlines() if line.startswith("CATALOG_FIELD(")]
    assert entries[-1] == (
        'CATALOG_FIELD(Bare, "Bare", "float", "dimensionless", "none", "", "")'
    ), entries[-1]


def test_int_tree_links_still_generate_int64_accessors():
    # Vertical packages keep int storage; the accessor widens it.
    halo_props, reference_units = _core_halo_props_and_reference_units()
    catalog_info = normalize_catalog_contract(
        halo_props, _synthetic_role_catalog("int"), reference_units
    )
    accessors = generate_tree_property_accessors_h(halo_props, catalog_info, "0" * 32)
    raw_halo = generate_raw_halo_defs_h(catalog_info, "0" * 32)

    assert "  int Desc;" in raw_halo, raw_halo
    for role in _TREE_LINK_ROLES:
        assert (
            f"static inline int64_t mimic_tree_get_{role}"
            "(struct HaloInputView view, int64_t halonr)" in accessors
        ), accessors


def test_tree_link_core_roles_reject_every_other_type():
    for bad_type in ("float", "double", "vec3_int", "vec3_float"):
        _expect_role_type_error(
            _synthetic_role_catalog("int", {"NextProgenitor": bad_type}),
            "core role 'NextProgenitor' requires an int or long long catalog field, "
            f"but 'NextProg' has type '{bad_type}'",
        )


def test_index_and_count_core_roles_reject_long_long():
    # Only tree links may widen their storage; SnapNum (index) and Len (count)
    # stay int, so long long -- and every other non-int type -- is still rejected.
    for bad_type in ("long long", "float", "double", "vec3_int"):
        _expect_role_type_error(
            _synthetic_role_catalog("long long", {"SnapNum": bad_type}),
            f"core role 'SnapNum' requires an int catalog field, but 'Snap' has type '{bad_type}'",
        )
        _expect_role_type_error(
            _synthetic_role_catalog("long long", {"Len": bad_type}),
            f"core role 'Len' requires an int catalog field, but 'NPart' has type '{bad_type}'",
        )


# A C driver for the generated accessors over long long link storage. Every link
# value sits above INT32_MAX (or is the -1 sentinel), so a narrowing anywhere
# between the stored field and the returned value changes what is printed.
_WIDE_LINK_PROGRAM = r"""
#include <inttypes.h>
#include <stdio.h>
#include <string.h>

#include "tree_property_accessors.h"

#define IS_INT64(expr) _Generic((expr), int64_t: 1, default: 0)

int main(void) {
  struct RawHalo halos[2];
  memset(halos, 0, sizeof(halos));
  halos[1].Desc = 3000000000LL;
  halos[1].FirstProg = -1LL;
  halos[1].NextProg = 4294967296LL + 5;
  halos[1].FirstFOF = 9007199254740993LL;
  halos[1].NextFOF = 2147483648LL;

  const struct HaloInputView view = {halos, 2};
  const int64_t index = 1;
  if (!IS_INT64(mimic_tree_get_Descendant(view, index))) {
    return 2;
  }
  printf("%" PRId64 " %" PRId64 " %" PRId64 " %" PRId64 " %" PRId64 "\n",
         mimic_tree_get_Descendant(view, index), mimic_tree_get_FirstProgenitor(view, index),
         mimic_tree_get_NextProgenitor(view, index),
         mimic_tree_get_FirstHaloInFOFgroup(view, index),
         mimic_tree_get_NextHaloInFOFgroup(view, index));
  return 0;
}
"""

# Stand-in for globals.h: only the two types the generated accessors need.
_WIDE_LINK_GLOBALS = """
#include <stdint.h>
#include "raw_halo_defs.h"
struct HaloInputView {
  const struct RawHalo *halos;
  int64_t count;
};
"""


def test_long_long_link_accessors_round_trip_values_above_int32():
    # No committed package stores long long links yet, so a C unit test cannot put
    # a link above 2^31 into a real RawHalo. Generate the synthetic package's
    # struct and accessors, compile them warning-free with conversion warnings as
    # errors, and check every link value above INT32_MAX comes back exactly.
    compiler = os.environ.get("CC", "cc")
    if shutil.which(compiler) is None:
        raise TestSkipped(f"C compiler '{compiler}' not found")

    halo_props, reference_units = _core_halo_props_and_reference_units()
    catalog_info = normalize_catalog_contract(
        halo_props, _synthetic_role_catalog("long long"), reference_units
    )
    with tempfile.TemporaryDirectory(prefix="mimic_wide_links_") as tmp:
        tmp_path = Path(tmp)
        (tmp_path / "raw_halo_defs.h").write_text(generate_raw_halo_defs_h(catalog_info, "0" * 32))
        (tmp_path / "tree_property_accessors.h").write_text(
            generate_tree_property_accessors_h(halo_props, catalog_info, "0" * 32)
        )
        (tmp_path / "globals.h").write_text(_WIDE_LINK_GLOBALS)
        (tmp_path / "main.c").write_text(_WIDE_LINK_PROGRAM)
        exe = tmp_path / "wide_links"
        compile_cmd = [
            compiler,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Wconversion",
            "-Werror",
            f"-I{tmp_path}",
            str(tmp_path / "main.c"),
            "-o",
            str(exe),
        ]
        built = subprocess.run(compile_cmd, capture_output=True, text=True)
        assert built.returncode == 0, built.stdout + built.stderr
        ran = subprocess.run([str(exe)], capture_output=True, text=True)
        assert ran.returncode == 0, f"exit {ran.returncode}: {ran.stdout}{ran.stderr}"
        assert ran.stdout.split() == [
            "3000000000",
            "-1",
            "4294967301",
            "9007199254740993",
            "2147483648",
        ], ran.stdout


def test_provides_core_role_must_be_non_empty_string():
    halo_props, reference_units = _core_halo_props_and_reference_units()
    catalog_contract = {
        "path": Path("synthetic/halo_properties.yaml"),
        "catalog_fields": [
            {
                "name": "Descendant",
                "type": "int",
                "units": "dimensionless",
                "provides_core_role": ["Descendant"],
            }
        ],
    }

    try:
        normalize_catalog_contract(halo_props, catalog_contract, reference_units)
    except ValueError as exc:
        assert "invalid provides_core_role" in str(exc)
        return
    raise AssertionError("non-string provides_core_role must raise ValueError")


# ------------------------------------------------------------------------------
# Per-snapshot galaxy properties
# ------------------------------------------------------------------------------

_ZERO_HASH = "0" * 32
# A length no simulation package has, so a literal match cannot come from elsewhere.
_SYNTHETIC_LENGTH = 37
_SYNTHETIC_SNAPSHOT_ARRAY = SnapshotArrayLength(
    length=_SYNTHETIC_LENGTH, snapshot_list=Path("synthetic/synthetic.a_list")
)

# Per base type: the declared type, its C type, HDF5 base type, array type id, numpy
# type and the test helpers' seed and comparison.
_PER_SNAPSHOT_CASES = (
    {
        "type": "float_per_snapshot",
        "c_type": "float",
        "h5_base": "H5T_NATIVE_FLOAT",
        "tid": "snapshot_array_float_tid",
        "numpy": "float32",
        "seed": "((float)(0.5) + 123.25f)",
        "compare": "fabsf(galaxy->History[j] - (float)(0.5)) <= 1.0e-6f",
    },
    {
        "type": "double_per_snapshot",
        "c_type": "double",
        "h5_base": "H5T_NATIVE_DOUBLE",
        "tid": "snapshot_array_double_tid",
        "numpy": "float64",
        "seed": "((double)(0.5) + 123.25)",
        "compare": "fabs(galaxy->History[j] - (double)(0.5)) <= 1.0e-12",
    },
)


def _galaxy_prop(name, prop_type, **extra):
    """Return a synthetic output galaxy property with default initialisation."""
    prop = {
        "name": name,
        "type": prop_type,
        "units": "dimensionless",
        "description": f"Synthetic {name}",
        "output": True,
        "init_source": "default",
        "init_value": 0.5,
    }
    prop.update(extra)
    return prop


def _generate_all(galaxy_props, snapshot_array):
    """Return every generated artefact that per-snapshot properties reach, by file name."""
    halo_props, reference_units = _core_halo_props_and_reference_units()
    attach_output_conversions(galaxy_props, reference_units, "galaxy")
    return {
        "property_defs.h": generate_property_defs_h(
            halo_props, galaxy_props, _ZERO_HASH, snapshot_array
        ),
        "property_test_helpers.h": generate_property_test_helpers(galaxy_props, _ZERO_HASH),
        "copy_to_output.inc": generate_copy_to_output(halo_props, galaxy_props, _ZERO_HASH),
        "hdf5_field_count.inc": generate_hdf5_field_count(halo_props, galaxy_props, _ZERO_HASH),
        "hdf5_field_definitions.inc": generate_hdf5_field_definitions(
            halo_props, galaxy_props, _ZERO_HASH
        ),
        "hdf5_field_metadata.inc": generate_hdf5_field_metadata(
            halo_props, galaxy_props, _ZERO_HASH
        ),
        "output_schema_writer.inc": generate_output_schema_writer(
            halo_props, galaxy_props, reference_units, _ZERO_HASH, snapshot_array
        ),
        "property_ranges.json": generate_validation_manifest(
            halo_props, galaxy_props, _ZERO_HASH, snapshot_array
        ),
        "_output_count": sum(1 for p in halo_props if p["output"])
        + sum(1 for p in galaxy_props if p["output"]),
    }


def _c_block(code, opening):
    """Return the text from `opening` to the first closing brace at column 0 after it."""
    start = code.index(opening)
    return code[start : code.index("\n}", start) + 2]


def test_per_snapshot_property_emits_every_artefact():
    # One table row per base type. Every artefact generated for a per-snapshot
    # property is pinned to its text, so dropping or changing any of them fails the
    # row that names it.
    for case in _PER_SNAPSHOT_CASES:
        row = case["type"]
        files = _generate_all(
            [_galaxy_prop("Plain", "float"), _galaxy_prop("History", case["type"])],
            _SYNTHETIC_SNAPSHOT_ARRAY,
        )
        defs = files["property_defs.h"]
        member = f"  {case['c_type']} History[MIMIC_SNAPSHOT_ARRAY_LENGTH];\n"

        assert f"#define MIMIC_SNAPSHOT_ARRAY_LENGTH {_SYNTHETIC_LENGTH}\n" in defs, (row, defs)
        assert defs.index("#define MIMIC_SNAPSHOT_ARRAY_LENGTH") < defs.index(
            "struct GalaxyData {"
        ), row
        assert member in _c_block(defs, "struct GalaxyData {"), (row, defs)
        assert member in _c_block(defs, "struct HaloOutput {"), (row, defs)
        init_loop = (
            "  for (int j = 0; j < MIMIC_SNAPSHOT_ARRAY_LENGTH; j++) {\n"
            "    galaxy->History[j] = 0.5;\n"
            "  }\n"
        )
        assert init_loop in _c_block(defs, "static inline void init_galaxy_defaults("), (row, defs)
        assert "History" not in _c_block(
            defs, "static inline void reset_galaxy_snapshot_accumulators("
        ), row

        copy_loop = (
            "for (int j = 0; j < MIMIC_SNAPSHOT_ARRAY_LENGTH; j++) {\n"
            "  o->History[j] = g->galaxy->History[j];\n"
            "}\n"
        )
        assert copy_loop in files["copy_to_output.inc"], (row, files["copy_to_output.inc"])
        assert "o->History = " not in files["copy_to_output.inc"], row

        definitions = files["hdf5_field_definitions.inc"]
        tid = case["tid"]
        assert (
            f"hid_t {tid} = H5Tarray_create({case['h5_base']}, 1, "
            "(hsize_t[]){MIMIC_SNAPSHOT_ARRAY_LENGTH});\n" in definitions
        ), (row, definitions)
        assert f"hdf5_snapshot_array_tids[hdf5_snapshot_array_tid_count++] = {tid};\n" in (
            definitions
        ), (row, definitions)
        assert (
            "/* History */\n"
            "HDF5_dst_offsets[i] = HOFFSET(struct HaloOutput, History);\n"
            "HDF5_dst_sizes[i] = sizeof(galout.History);\n"
            'HDF5_field_names[i] = "History";\n'
            f"HDF5_field_types[i++] = {tid};\n"
        ) in definitions, (row, definitions)
        assert definitions.index(f"hid_t {tid}") < definitions.index("/* History */"), row

        assert f"HDF5_n_props = {files['_output_count']};\n" in files["hdf5_field_count.inc"], row
        assert '  {"History", "dimensionless", "Synthetic History"},\n' in (
            files["hdf5_field_metadata.inc"]
        ), row

        schema = files["output_schema_writer.inc"]
        history = schema[schema.index('\\"name\\": \\"History\\"') :]
        history = history[: history.index('\\"description\\"')]
        assert f'\\"numpy_type\\": \\"{case["numpy"]}\\"' in history, (row, history)
        assert f'\\"shape\\": [{_SYNTHETIC_LENGTH}],' in history, (row, history)
        assert "offsetof(struct HaloOutput, History)" in history, row
        assert "sizeof(((struct HaloOutput *)0)->History)" in history, row

        ranges = json.loads(files["property_ranges.json"])["properties"]
        assert ranges["History"]["length"] == _SYNTHETIC_LENGTH, (row, ranges["History"])
        assert ranges["History"]["is_vector"] is False, (row, ranges["History"])
        assert "length" not in ranges["Plain"], (row, ranges["Plain"])

        helpers = files["property_test_helpers.h"]
        assert (
            "  for (int j = 0; j < MIMIC_SNAPSHOT_ARRAY_LENGTH; j++) {\n"
            f"    galaxy->History[j] = {case['seed']};\n"
            "  }\n"
        ) in helpers, (row, helpers)
        assert (
            "  for (int j = 0; j < MIMIC_SNAPSHOT_ARRAY_LENGTH; j++) {\n"
            f"    ok = ok && ({case['compare']});\n"
            "  }\n"
        ) in helpers, (row, helpers)


def test_one_hdf5_array_type_per_base_type_in_output():
    # Two float arrays share one type; a double array adds the second; an array
    # that is not written creates none.
    files = _generate_all(
        [
            _galaxy_prop("HistoryA", "float_per_snapshot"),
            _galaxy_prop("HistoryB", "float_per_snapshot"),
            _galaxy_prop("Internal", "double_per_snapshot", output=False),
        ],
        _SYNTHETIC_SNAPSHOT_ARRAY,
    )
    definitions = files["hdf5_field_definitions.inc"]
    assert definitions.count("H5Tarray_create(") == 1, definitions
    assert definitions.count("hdf5_snapshot_array_tids[") == 1, definitions
    assert "snapshot_array_double_tid" not in definitions, definitions

    files = _generate_all(
        [
            _galaxy_prop("HistoryD", "double_per_snapshot"),
            _galaxy_prop("HistoryF", "float_per_snapshot"),
        ],
        _SYNTHETIC_SNAPSHOT_ARRAY,
    )
    definitions = files["hdf5_field_definitions.inc"]
    assert definitions.count("H5Tarray_create(") == 2, definitions
    assert definitions.index("snapshot_array_float_tid =") < definitions.index(
        "snapshot_array_double_tid ="
    ), definitions


def test_hdf5_writer_closes_the_stored_array_types_at_teardown():
    # The generated definitions store each array type in hdf5.c's handle list;
    # free_hdf5_ids(), called at output teardown, must close every stored type
    # and empty the list, and the list must hold one type per base type.
    source = (REPO_ROOT / "src" / "io" / "output" / "hdf5.c").read_text(encoding="utf-8")
    assert "#define HDF5_SNAPSHOT_ARRAY_TID_CAPACITY 2\n" in source, "capacity of two base types"
    assert "static hid_t hdf5_snapshot_array_tids[HDF5_SNAPSHOT_ARRAY_TID_CAPACITY];" in source
    assert "static int hdf5_snapshot_array_tid_count = 0;" in source
    teardown = _c_block(source, "void free_hdf5_ids(void) {")
    assert (
        "  for (int k = 0; k < hdf5_snapshot_array_tid_count; k++) {\n"
        "    H5Tclose(hdf5_snapshot_array_tids[k]);\n"
        "  }\n"
        "  hdf5_snapshot_array_tid_count = 0;\n"
    ) in teardown, teardown


def test_scalar_only_metadata_emits_no_array_text():
    files = _generate_all(
        [_galaxy_prop("Plain", "float"), _galaxy_prop("Wide", "double")], snapshot_array=None
    )
    for name, text in files.items():
        if name == "_output_count":
            continue
        assert "MIMIC_SNAPSHOT_ARRAY_LENGTH" not in text, name
        assert "snapshot_array_" not in text, name
        assert "H5Tarray_create" not in text, name
        assert "for (int j" not in text, name
    ranges = json.loads(files["property_ranges.json"])["properties"]
    assert all("length" not in entry for entry in ranges.values()), ranges


def test_per_snapshot_property_without_a_length_is_refused():
    halo_props, _ = _core_halo_props_and_reference_units()
    try:
        generate_property_defs_h(
            halo_props, [_galaxy_prop("History", "float_per_snapshot")], _ZERO_HASH, None
        )
    except ValueError as exc:
        assert "no snapshot-array length was resolved" in str(exc), str(exc)
        return
    raise AssertionError("a per-snapshot property with no resolved length must be refused")


def _expect_refusal(expected_fragments, row, call, *args):
    """Call `call(*args)` and check it raises a ValueError naming every fragment."""
    try:
        call(*args)
    except ValueError as exc:
        for fragment in expected_fragments:
            assert fragment in str(exc), (row, fragment, str(exc))
        return
    raise AssertionError(f"{row}: expected a refusal naming {expected_fragments}")


def test_per_snapshot_refused_keys_and_values_are_named():
    # Each row adds one key or value a per-snapshot property may not declare; the
    # refusal names the property and the key.
    rows = [
        ({"init_repeat": True}, "'init_repeat'"),
        ({"init_repeat": False}, "'init_repeat'"),
        ({"output_convert": "2.0"}, "'output_convert'"),
        ({"output_transform": "log10"}, "'output_transform'"),
        ({"sentinels": [0.0]}, "'sentinels'"),
        ({"reservoir": {"kind": "observer"}}, "'reservoir'"),
        ({"init_source": "copy_from_tree"}, "'init_source: copy_from_tree'"),
        ({"init_source": "calculate", "init_function": "f"}, "'init_source: calculate'"),
        ({"init_source": "skip"}, "'init_source: skip'"),
        ({"output_source": "custom"}, "'output_source: custom'"),
        ({"output_source": "copy_direct"}, "'output_source: copy_direct'"),
        ({"output_source": "conditional"}, "'output_source: conditional'"),
    ]
    for prop_type in ("float_per_snapshot", "double_per_snapshot"):
        for extra, key in rows:
            prop = _galaxy_prop("History", prop_type, **extra)
            _expect_refusal(
                ["'History'", key, prop_type],
                f"{prop_type} {extra}",
                validate_property,
                prop,
                "galaxy",
            )
        # The accepted forms: init_source and output_source absent or the defaults.
        validate_property(_galaxy_prop("History", prop_type), "galaxy")
        validate_property(
            _galaxy_prop("History", prop_type, output_source="galaxy_property"), "galaxy"
        )
        bare = _galaxy_prop("History", prop_type)
        del bare["init_source"]
        validate_property(bare, "galaxy")


def test_per_snapshot_units_must_need_no_output_conversion():
    _, reference_units = _core_halo_props_and_reference_units()
    for prop_type in ("float_per_snapshot", "double_per_snapshot"):
        prop = _galaxy_prop("History", prop_type, units="1e10 Msun")
        _expect_refusal(
            ["'History'", "units '1e10 Msun'", "not the identity"],
            f"{prop_type} in 1e10 Msun",
            attach_output_conversions,
            [prop],
            reference_units,
            "galaxy",
        )
        # The reference unit itself, a dimensionless one and a time (written
        # verbatim) need no conversion and are accepted.
        for units in ("1e10 Msun/h", "dimensionless", "Myr"):
            accepted = _galaxy_prop("History", prop_type, units=units)
            attach_output_conversions([accepted], reference_units, "galaxy")
            assert "_output_convert" not in accepted, (prop_type, units)
    # A scalar in the same units still gets its conversion.
    scalar = _galaxy_prop("Mass", "float", units="1e10 Msun")
    attach_output_conversions([scalar], reference_units, "galaxy")
    assert scalar["_output_convert"] == "1.0 / MimicConfig.Hubble_h", scalar


def test_per_snapshot_type_is_refused_on_halo_and_catalogue_properties():
    for prop_type in ("float_per_snapshot", "double_per_snapshot"):
        halo = _galaxy_prop("HaloHistory", prop_type)
        _expect_refusal(
            ["'HaloHistory'", f"'{prop_type}'", "only a galaxy property"],
            f"halo {prop_type}",
            validate_property,
            halo,
            "halo",
        )
        halo_props, reference_units = _core_halo_props_and_reference_units()
        catalog = _synthetic_role_catalog("int")
        catalog["catalog_fields"].append(
            {"name": "CatalogHistory", "type": prop_type, "units": "dimensionless"}
        )
        _expect_refusal(
            ["'CatalogHistory'", f"'{prop_type}'", "only a galaxy"],
            f"catalogue {prop_type}",
            normalize_catalog_contract,
            halo_props,
            catalog,
            reference_units,
        )


_GENERATED_PROGRAM = r"""
#include <stdio.h>
#include <string.h>

#include "property_test_helpers.h"

int main(void) {
  struct GalaxyData galaxy;
  struct Halo halo;
  struct HaloOutput out;
  memset(&galaxy, 0x7f, sizeof(galaxy));
  memset(&halo, 0, sizeof(halo));
  memset(&out, 0, sizeof(out));

  if (sizeof(galaxy.History) != MIMIC_SNAPSHOT_ARRAY_LENGTH * sizeof(float) ||
      sizeof(galaxy.Wide) != MIMIC_SNAPSHOT_ARRAY_LENGTH * sizeof(double) ||
      sizeof(out.History) != sizeof(galaxy.History) || sizeof(out.Wide) != sizeof(galaxy.Wide)) {
    return 2;
  }

  init_galaxy_defaults(&galaxy);
  for (int s = 0; s < MIMIC_SNAPSHOT_ARRAY_LENGTH; s++) {
    if (galaxy.History[s] != 0.5f || galaxy.Wide[s] != 0.5) {
      return 3;
    }
  }
  if (!generated_test_default_galaxy_properties_equal_init(&galaxy)) {
    return 4;
  }
  galaxy.Wide[MIMIC_SNAPSHOT_ARRAY_LENGTH - 1] = 9.0;
  if (generated_test_default_galaxy_properties_equal_init(&galaxy)) {
    return 5;
  }
  generated_test_seed_default_galaxy_properties(&galaxy);
  if (galaxy.History[MIMIC_SNAPSHOT_ARRAY_LENGTH - 1] != 123.75f) {
    return 6;
  }

  for (int s = 0; s < MIMIC_SNAPSHOT_ARRAY_LENGTH; s++) {
    galaxy.History[s] = (float)(s + 1);
    galaxy.Wide[s] = -(double)(s + 1);
  }
  halo.galaxy = &galaxy;
  {
    const struct Halo *g = &halo;
    struct HaloOutput *o = &out;
#include "copy_to_output.inc"
  }
  for (int s = 0; s < MIMIC_SNAPSHOT_ARRAY_LENGTH; s++) {
    if (out.History[s] != (float)(s + 1) || out.Wide[s] != -(double)(s + 1)) {
      return 7;
    }
  }
  printf("%d\n", MIMIC_SNAPSHOT_ARRAY_LENGTH);
  return 0;
}
"""


def test_generated_per_snapshot_code_compiles_and_runs():
    # The generated struct members, init loop, test-helper loops and element copy
    # compiled warning-free and run: every element is initialised, compared and
    # copied, the last one included.
    compiler = os.environ.get("CC", "cc")
    if shutil.which(compiler) is None:
        raise TestSkipped(f"C compiler '{compiler}' not found")

    halo_props = [
        {
            "name": "HaloIndex",
            "type": "int",
            "units": "dimensionless",
            "description": "Synthetic halo index",
            "output": True,
            "init_source": "copy_from_tree",
        }
    ]
    galaxy_props = [
        _galaxy_prop("Plain", "float"),
        _galaxy_prop("History", "float_per_snapshot"),
        _galaxy_prop("Wide", "double_per_snapshot"),
    ]
    with tempfile.TemporaryDirectory(prefix="mimic_snapshot_arrays_") as tmp:
        tmp_path = Path(tmp)
        (tmp_path / "property_defs.h").write_text(
            generate_property_defs_h(
                halo_props, galaxy_props, _ZERO_HASH, _SYNTHETIC_SNAPSHOT_ARRAY
            )
        )
        (tmp_path / "property_test_helpers.h").write_text(
            generate_property_test_helpers(galaxy_props, _ZERO_HASH)
        )
        (tmp_path / "copy_to_output.inc").write_text(
            generate_copy_to_output(halo_props, galaxy_props, _ZERO_HASH)
        )
        (tmp_path / "main.c").write_text(_GENERATED_PROGRAM)
        exe = tmp_path / "snapshot_arrays"
        built = subprocess.run(
            [
                compiler,
                "-std=c11",
                "-Wall",
                "-Wextra",
                "-Wshadow",
                "-Werror",
                f"-I{tmp_path}",
                str(tmp_path / "main.c"),
                "-o",
                str(exe),
            ],
            capture_output=True,
            text=True,
        )
        assert built.returncode == 0, built.stdout + built.stderr
        ran = subprocess.run([str(exe)], capture_output=True, text=True)
        assert ran.returncode == 0, f"exit {ran.returncode}: {ran.stdout}{ran.stderr}"
        assert ran.stdout.split() == [str(_SYNTHETIC_LENGTH)], ran.stdout


def test_length_helper_counts_the_packages_snapshot_lists():
    expected = {
        "mini-millennium": 64,
        "mini-millennium-horizontal": 64,
        "micro-uchuu": 50,
        "shin-uchuu": 70,
    }
    for simulation, length in expected.items():
        resolved = snapshot_arrays.resolve_snapshot_array_length(simulation_root(simulation))
        assert resolved.length == length, (simulation, resolved)
        declared = snapshot_arrays.snapshot_list_path(simulation_root(simulation))
        assert resolved.snapshot_list == declared, (simulation, resolved)
        assert rel(declared).startswith(f"simulations/{simulation}/"), (simulation, declared)
    assert snapshot_arrays.absolute_max_snaps() == 1000


def _write_simulation(root, list_path, list_text=None):
    """Write a synthetic simulation package whose info names `list_path`."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "simulation_info.yaml").write_text(
        f"input:\n  snapshot_list_file: {list_path}\n", encoding="utf-8"
    )
    if list_text is not None:
        Path(list_path).write_text(list_text, encoding="utf-8")
    return root


def _scale_factors(count):
    return "".join(f"{(i + 1) / (count + 1):.6f}\n" for i in range(count))


def test_length_helper_counts_as_read_snap_list_does():
    # Leading whitespace is skipped; a blank line, a whitespace-only line and a
    # line whose first other character is # are not entries; a trailing comment
    # does not stop a line counting.
    with tempfile.TemporaryDirectory(prefix="mimic_snap_count_") as tmp:
        path = Path(tmp) / "list.a_list"
        path.write_bytes(b"# header\n  0.1\n\n \t \n   # indented comment\n0.2 # note\r\n\t0.3")
        assert snapshot_arrays.count_snapshot_entries(path) == 3


def test_length_helper_refuses_unusable_lists_naming_the_path():
    with tempfile.TemporaryDirectory(prefix="mimic_snap_refuse_") as tmp:
        tmp_path = Path(tmp)
        rows = [
            ("missing", None, "does not exist"),
            ("empty", "# only a comment\n\n   \n", "has no entries"),
            (
                "overlong",
                _scale_factors(1001),
                "has 1001 entries, more than ABSOLUTEMAXSNAPS (1000)",
            ),
        ]
        for name, text, fragment in rows:
            list_path = tmp_path / f"{name}.a_list"
            root = _write_simulation(tmp_path / name, list_path, text)
            _expect_refusal(
                [str(list_path), fragment],
                name,
                snapshot_arrays.resolve_snapshot_array_length,
                root,
            )
        # The longest accepted list.
        list_path = tmp_path / "longest.a_list"
        root = _write_simulation(tmp_path / "longest", list_path, _scale_factors(1000))
        assert snapshot_arrays.resolve_snapshot_array_length(root).length == 1000


def _write_galaxy_file(path, prop_type):
    path.write_text(
        "galaxy_properties:\n"
        "  - name: History\n"
        f"    type: {prop_type}\n"
        "    units: dimensionless\n"
        "    description: Synthetic history\n"
        "    output: true\n"
        "    init_source: default\n"
        "    init_value: 0.0\n",
        encoding="utf-8",
    )
    return path


def _base_md5(paths, generator_path):
    """Recompute a source hash from the base term list: generator, then each file."""
    md5 = hashlib.md5()
    md5.update(rel(generator_path).encode("utf-8"))
    md5.update(generator_path.read_bytes())
    for path in paths:
        md5.update(rel(path).encode("utf-8"))
        md5.update(path.read_bytes())
    return md5.hexdigest()


def test_snapshot_list_length_joins_the_hash_of_both_scripts():
    # With a per-snapshot property declared, rewriting one snapshot list (same path)
    # with another number of entries changes the hash of both scripts, so the change
    # comes from the length term alone; re-reading the list unchanged, or rewriting it
    # with other values but the same number of entries, gives the same hash.
    with tempfile.TemporaryDirectory(prefix="mimic_snap_hash_") as tmp:
        tmp_path = Path(tmp)
        galaxy_file = _write_galaxy_file(tmp_path / "model_properties.yaml", "float_per_snapshot")
        list_path = tmp_path / "simulation.a_list"
        root = _write_simulation(tmp_path / "sim", list_path, _scale_factors(64))
        first = snapshot_arrays.resolve_for_build([galaxy_file], root)
        reread = snapshot_arrays.resolve_for_build([galaxy_file], root)
        _write_simulation(
            tmp_path / "sim", list_path, "".join(f"{(i + 1) / 70:.6f}\n" for i in range(64))
        )
        same_count = snapshot_arrays.resolve_for_build([galaxy_file], root)
        _write_simulation(tmp_path / "sim", list_path, _scale_factors(65))
        longer = snapshot_arrays.resolve_for_build([galaxy_file], root)
        assert (first.length, same_count.length, longer.length) == (64, 64, 65)
        assert first.snapshot_list == longer.snapshot_list == list_path

        for label, compute in (
            ("generate_properties", generate_properties.compute_yaml_hash),
            ("check_generated", check_generated.compute_property_yaml_hash),
        ):
            first_hash = compute(first)
            assert compute(longer) != first_hash, f"{label}: a 65-entry list must change the hash"
            assert compute(reread) == first_hash, f"{label}: re-reading the list must not"
            assert compute(same_count) == first_hash, f"{label}: other values, same count"
            assert compute(None) != first_hash, f"{label}: no array declared"


def test_hash_terms_are_the_base_terms_when_no_array_is_declared():
    with tempfile.TemporaryDirectory(prefix="mimic_snap_base_") as tmp:
        tmp_path = Path(tmp)
        scalar_file = _write_galaxy_file(tmp_path / "model_properties.yaml", "float")
        # No per-snapshot property: nothing is resolved, not even a missing list.
        missing_root = _write_simulation(tmp_path / "sim", tmp_path / "absent.a_list")
        assert snapshot_arrays.resolve_for_build([scalar_file], missing_root) is None

    generator = REPO_ROOT / "scripts" / "generate_properties.py"
    generator_files = (
        halo_property_files()
        + model_property_files()
        + parameter_unit_files()
        + test_property_files()
    )
    assert generate_properties.compute_yaml_hash(None) == _base_md5(generator_files, generator)
    checker_files = halo_property_files() + model_property_files() + parameter_unit_files()
    assert check_generated.compute_property_yaml_hash(None) == _base_md5(checker_files, generator)


def main():
    return run_test_suite(
        [
            test_non_identity_catalog_mass_to_reference_factor,
            test_h_free_length_to_carried_reference_multiplies_by_h,
            test_identity_when_label_equals_reference,
            test_velocity_is_h_independent,
            test_specific_angular_momentum_is_identity_when_carried,
            test_time_conversion_is_rejected,
            test_required_input_roles_generate_accessors_from_inline_bindings,
            test_tree_link_core_roles_reject_non_integer_catalog_fields,
            test_tree_link_core_roles_accept_long_long_catalog_fields,
            test_catalog_field_metadata_carries_compiled_declarations,
            test_unitless_catalog_field_defaults_to_dimensionless,
            test_int_tree_links_still_generate_int64_accessors,
            test_tree_link_core_roles_reject_every_other_type,
            test_index_and_count_core_roles_reject_long_long,
            test_long_long_link_accessors_round_trip_values_above_int32,
            test_provides_core_role_must_be_non_empty_string,
            test_per_snapshot_property_emits_every_artefact,
            test_one_hdf5_array_type_per_base_type_in_output,
            test_hdf5_writer_closes_the_stored_array_types_at_teardown,
            test_scalar_only_metadata_emits_no_array_text,
            test_per_snapshot_property_without_a_length_is_refused,
            test_per_snapshot_refused_keys_and_values_are_named,
            test_per_snapshot_units_must_need_no_output_conversion,
            test_per_snapshot_type_is_refused_on_halo_and_catalogue_properties,
            test_generated_per_snapshot_code_compiles_and_runs,
            test_length_helper_counts_the_packages_snapshot_lists,
            test_length_helper_counts_as_read_snap_list_does,
            test_length_helper_refuses_unusable_lists_naming_the_path,
            test_snapshot_list_length_joins_the_hash_of_both_scripts,
            test_hash_terms_are_the_base_terms_when_no_array_is_declared,
        ],
        "Unit Contract Generation (test_unit_contract_generation.py)",
    )


if __name__ == "__main__":
    sys.exit(main())
