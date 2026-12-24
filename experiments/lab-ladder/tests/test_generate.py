"""Tests for the ladder generator (``generate.py``).

Run with ``python -m unittest discover -s experiments/lab-ladder/tests``.

The expected ladder is typed out below from the ladder's own tables, independently of
``ladder.yaml`` and the generator, so that a mistake in either shows as a failure here. The
refusals run on a stand-in repository root copied into a temporary directory and then damaged.
"""

from __future__ import annotations

import contextlib
import io
import re
import shutil
import socket
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
REPO = LAB.parent.parent
sys.path.insert(0, str(LAB))

import generate  # noqa: E402  (the path is set just above)

BOXES = ("mini-millennium", "millennium", "mini-uchuu")
PACKAGES = ("sage16", "sage26")
WHOLE_BOX = {"mini-millennium": (0, 7), "millennium": (0, 511), "mini-uchuu": (0, 127)}
TIMESTEP_KEYS = ("SubSteps", "TimestepScheme", "MinDynamicSubsteps", "MaxDynamicSubsteps")

# (rung, [(phase, module, mode) added], [parameters added]), from the ladder table.
SAGE16_RUNGS = [
    ("sage16-00-empty", [], []),
    (
        "sage16-01-infall",
        [
            ("pre_timestep", "sage_prepare_infall_budget", "process_full_halo"),
            ("galaxy_physics", "sage_apply_infall", "process_full_halo"),
            ("galaxy_physics", "sage_satellite_stripping", "process_by_galaxy"),
        ],
        ["GlobalBaryonFraction"],
    ),
    (
        "sage16-02-cooling",
        [
            ("galaxy_physics", "sage_calculate_cooling_budget", "process_by_galaxy"),
            ("galaxy_physics", "sage_apply_cooling", "process_by_galaxy"),
        ],
        [],
    ),
    (
        "sage16-03-star-formation",
        [
            ("pre_timestep", "sage_set_disk_scale_radius", "process_full_halo"),
            ("galaxy_physics", "sage_calculate_star_formation", "process_by_galaxy"),
            ("galaxy_physics", "sage_apply_star_formation_supernova", "process_by_galaxy"),
            ("galaxy_physics", "sage_apply_metal_enrichment", "process_by_galaxy"),
        ],
        ["SfrEfficiency", "StarFormingDiskFactor", "RecycleFraction", "Yield", "FracZleaveDisk"],
    ),
    (
        "sage16-04-reionization",
        [("pre_timestep", "sage_reionization", "process_full_halo")],
        [],
    ),
    (
        "sage16-05-supernova",
        [("galaxy_physics", "sage_calculate_supernova_feedback", "process_by_galaxy")],
        ["FeedbackReheatingEpsilon", "FeedbackEjectionEfficiency"],
    ),
    (
        "sage16-06-reincorporation",
        [("galaxy_physics", "sage_reincorporation", "process_full_halo")],
        ["ReIncorporationFactor"],
    ),
    (
        "sage16-07-mergers",
        [
            ("pre_timestep", "sage_initialise_merger_clock", "process_full_halo"),
            ("satellite_mergers", "sage_resolve_mergers_and_disruption", "process_full_halo"),
            ("satellite_mergers", "sage_starburst_feedback", "process_per_event"),
        ],
        ["ThresholdMajorMerger", "ThresholdSatDisruption"],
    ),
    (
        "sage16-08-black-holes",
        [("satellite_mergers", "sage_quasar_mode", "process_per_event")],
        ["AGNrecipe", "BlackHoleGrowthRate", "QuasarModeEfficiency"],
    ),
    (
        "sage16-09-disk-instability",
        [
            ("galaxy_physics", "sage_disk_instability", "process_by_galaxy"),
            ("galaxy_physics", "sage_quasar_mode", "process_by_galaxy"),
            ("galaxy_physics", "sage_starburst_feedback", "process_by_galaxy"),
        ],
        [],
    ),
    (
        "sage16-10-radio-mode",
        [("galaxy_physics", "sage_radio_mode_heating", "process_by_galaxy")],
        ["RadioModeEfficiency"],
    ),
]

CLASSIC = {
    "CGMrecipeOn": 0,
    "EnhancedStarFormationOn": 0,
    "SFprescription": 0,
    "FIREmodeOn": 0,
    "RamPressureStrippingOn": 0,
}

# (rung, switches restored to shipped by that rung)
SAGE26_RUNGS = [
    ("sage26-00-join", []),
    ("sage26-01-classic", []),
    ("sage26-02-cgm", ["CGMrecipeOn"]),
    ("sage26-03-molecular", ["SFprescription"]),
    ("sage26-04-fire", ["FIREmodeOn"]),
    ("sage26-05-bursts", ["EnhancedStarFormationOn"]),
    ("sage26-06-ram-pressure", ["RamPressureStrippingOn"]),
]

RUNG_NAMES = {
    "sage16": [name for name, _, _ in SAGE16_RUNGS],
    "sage26": [name for name, _ in SAGE26_RUNGS],
}

# The join control: the join rung's run file with these parameters at sage16's shipped values,
# RadioModeEfficiency times the box's hubble_h (0.73 for both Millennium boxes, 0.6774 for
# mini-Uchuu: 0.08 x 0.73 = 0.0584 and 0.08 x 0.6774 = 0.054192).
JOIN_CONTROL = "sage26-00-join-control"
JOIN_RUNG = "sage26-00-join"
JOIN_CONTROL_VALUES = {
    box: {
        "FeedbackReheatingEpsilon": "3.0",
        "ReIncorporationFactor": "0.15",
        "RadioModeEfficiency": "0.054192" if box == "mini-uchuu" else "0.0584",
    }
    for box in BOXES
}


def ordered(value):
    """Turn nested dicts into lists of items, so that equality also compares key order."""
    if isinstance(value, dict):
        return [(key, ordered(item)) for key, item in value.items()]
    if isinstance(value, list):
        return [ordered(item) for item in value]
    return value


def load(path: Path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def shipped(package: str, box: str):
    return load(REPO / "models" / package / "input" / f"{package}_{box}.yaml")


def triples(run) -> list[tuple[str, str, str]]:
    """List a parsed run file's module entries as (phase, module, mode), in order."""
    modules = run["modules"]
    sections = [("pre_timestep", modules["pre_timestep"])]
    sections += list((modules["phases"] or {}).items())
    sections.append(("post_timestep", modules["post_timestep"]))
    return [
        (phase, name, mode)
        for phase, entries in sections
        for e in entries or []
        for name, mode in e.items()
    ]


def is_subsequence(small: list, big: list) -> bool:
    it = iter(big)
    return all(item in it for item in small)


def without(run: dict, *paths: str) -> dict:
    """Return a deep copy of a parsed run file with the dotted `paths` removed."""
    copy = yaml.safe_load(yaml.safe_dump(run, sort_keys=False))
    for path in paths:
        *parents, leaf = path.split(".")
        node = copy
        for parent in parents:
            node = node.get(parent)
            if node is None:
                break
        else:
            node.pop(leaf, None)
    return copy


def files_under(base: Path) -> set[str]:
    """List the regular files under `base`, relative to it, as POSIX paths."""
    return {p.relative_to(base).as_posix() for p in base.glob("**/*") if p.is_file()}


class GeneratedOnce(unittest.TestCase):
    """Generate every run file once into a temporary directory and examine the result."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="lab-ladder-test-"))
        cls.out = cls.tmp / "runfiles"
        with contextlib.redirect_stdout(io.StringIO()):
            cls.status = generate.main(["--out", str(cls.out)])
        cls.runs = {
            (box, path.stem): load(path)
            for box in BOXES
            for path in sorted((cls.out / box).glob("*.yaml"))
        }

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # --- the set of files, idempotence, --check -------------------------------

    def test_writes_exactly_the_59_run_files(self) -> None:
        self.assertEqual(self.status, 0)
        expected = {
            f"{box}/{name}.yaml" for box in BOXES for p in PACKAGES for name in RUNG_NAMES[p]
        }
        expected |= {f"mini-millennium/shipped-{p}.yaml" for p in PACKAGES}
        expected |= {f"{box}/{JOIN_CONTROL}.yaml" for box in BOXES}
        self.assertEqual(len(expected), 59)
        self.assertEqual(generate.existing_files(self.out), expected)

    def test_second_invocation_leaves_every_byte_unchanged(self) -> None:
        before = {p: (self.out / p).read_bytes() for p in generate.existing_files(self.out)}
        with contextlib.redirect_stdout(io.StringIO()) as out:
            status = generate.main(["--out", str(self.out)])
        after = {p: (self.out / p).read_bytes() for p in generate.existing_files(self.out)}
        self.assertEqual(status, 0)
        self.assertEqual(before, after)
        self.assertIn("0 written", out.getvalue())

    def test_committed_run_files_are_what_the_generator_writes(self) -> None:
        for rel in sorted(generate.existing_files(self.out)):
            committed = LAB / "runfiles" / rel
            self.assertTrue(committed.is_file(), f"{rel} is not committed")
            self.assertEqual(committed.read_bytes(), (self.out / rel).read_bytes(), rel)
        self.assertEqual(files_under(LAB / "runfiles"), files_under(self.out))

    # --- the last rungs are the shipped pipeline -------------------------------

    def test_last_rung_of_each_package_has_the_shipped_modules_and_timestep_keys(self) -> None:
        for box in BOXES:
            for package, last in (
                ("sage16", "sage16-10-radio-mode"),
                ("sage26", "sage26-06-ram-pressure"),
            ):
                run, ship = self.runs[(box, last)], shipped(package, box)
                self.assertEqual(ordered(run["modules"]), ordered(ship["modules"]), (box, last))
                for key in TIMESTEP_KEYS:
                    self.assertEqual(run.get(key), ship.get(key), (box, last, key))
                self.assertEqual(
                    [k for k in run if k in TIMESTEP_KEYS], [k for k in ship if k in TIMESTEP_KEYS]
                )

    def test_shipped_value_text_is_kept(self) -> None:
        text = (self.out / "mini-millennium" / "sage26-06-ram-pressure.yaml").read_text()
        self.assertIn("    MShockMsun: 6.0e11\n", text)
        self.assertIn("    EnergySN: 1.0e51\n", text)

    # --- consecutive rungs differ by the table's change only -----------------

    def test_sage16_rungs_add_only_what_the_table_gives(self) -> None:
        for box in BOXES:
            kept_entries: list = []
            kept_params: list = []
            for index, (name, entries, params) in enumerate(SAGE16_RUNGS):
                run = self.runs[(box, name)]
                kept_entries += entries
                kept_params += params
                self.assertEqual(sorted(triples(run)), sorted(kept_entries), (box, name))
                self.assertEqual(sorted(run["modules"]["parameters"]), sorted(kept_params))
                if index == 0:
                    continue
                prev = self.runs[(box, SAGE16_RUNGS[index - 1][0])]
                self.assertTrue(is_subsequence(triples(prev), triples(run)), (box, name))
                self.assertTrue(
                    is_subsequence(
                        list(prev["modules"]["parameters"]), list(run["modules"]["parameters"])
                    )
                )
                self.assertEqual(
                    without(prev, "modules", "output.output_directory"),
                    without(run, "modules", "output.output_directory"),
                    (box, name),
                )
                self.assertNotEqual(
                    prev["output"]["output_directory"], run["output"]["output_directory"]
                )

    def test_sage26_rungs_change_only_what_the_table_gives(self) -> None:
        for box in BOXES:
            ship = shipped("sage26", box)
            at_shipped: set[str] = set()
            for index, (name, restored) in enumerate(SAGE26_RUNGS):
                run = self.runs[(box, name)]
                at_shipped |= set(restored)
                expected = {
                    key: (value if key in at_shipped or key not in CLASSIC else CLASSIC[key])
                    for key, value in ship["modules"]["parameters"].items()
                }
                self.assertEqual(
                    ordered(run["modules"]["parameters"]), ordered(expected), (box, name)
                )
                self.assertEqual(
                    ordered(run["modules"]["phases"]), ordered(ship["modules"]["phases"])
                )
                if index == 0:
                    continue
                prev = self.runs[(box, SAGE26_RUNGS[index - 1][0])]
                changed = {
                    key
                    for key, value in run["modules"]["parameters"].items()
                    if prev["modules"]["parameters"][key] != value
                }
                self.assertEqual(changed, set(restored), (box, name))
                if name == "sage26-01-classic":
                    # Only the time-step keys move from the join rung to the next.
                    self.assertEqual(
                        without(prev, *TIMESTEP_KEYS, "output.output_directory"),
                        without(run, *TIMESTEP_KEYS, "output.output_directory"),
                    )
                else:
                    self.assertEqual(
                        without(prev, "modules.parameters", "output.output_directory"),
                        without(run, "modules.parameters", "output.output_directory"),
                        (box, name),
                    )

    def test_join_rung_is_fixed_ten_substeps_with_no_dynamic_bounds(self) -> None:
        for box in BOXES:
            join = self.runs[(box, "sage26-00-join")]
            self.assertEqual(join["SubSteps"], 10)
            self.assertEqual(join["TimestepScheme"], "fixed")
            self.assertNotIn("MinDynamicSubsteps", join)
            self.assertNotIn("MaxDynamicSubsteps", join)
            classic = self.runs[(box, "sage26-01-classic")]
            self.assertEqual([classic[k] for k in TIMESTEP_KEYS], [10, "dynamic", 10, 30])

    # --- against the shipped run file -----------------------------------------

    def test_rungs_differ_from_shipped_only_where_allowed(self) -> None:
        allowed = (
            "modules",
            "input.first_file",
            "input.last_file",
            "output.snapshot_list",
            "output.output_directory",
        )
        for (box, name), run in self.runs.items():
            if name.startswith("shipped-") or name == JOIN_CONTROL:
                continue
            ship = shipped(name[:6], box)
            drop = allowed + (TIMESTEP_KEYS if name == "sage26-00-join" else ())
            if name != "sage26-00-join":
                for key in TIMESTEP_KEYS:
                    self.assertEqual(run.get(key), ship.get(key), (box, name, key))
            run_rest, ship_rest = without(run, *drop), without(ship, *drop)
            for rest in (run_rest, ship_rest):
                if rest.get("input") == {}:
                    del rest["input"]
            self.assertEqual(ordered(run_rest), ordered(ship_rest), (box, name))
            self.assertEqual(run["output"]["snapshot_list"], ship["output"]["snapshot_list"])

    def test_every_rung_requests_the_whole_box(self) -> None:
        for (box, name), run in self.runs.items():
            if name.startswith("shipped-"):
                continue
            info = load(REPO / "simulations" / box / "simulation_info.yaml")
            self.assertEqual(
                WHOLE_BOX[box], (info["input"]["first_file"], info["input"]["last_file"])
            )
            first, last = WHOLE_BOX[box]
            self.assertEqual((run["input"]["first_file"], run["input"]["last_file"]), (first, last))

    def test_output_directory_is_relative_and_named_for_the_run(self) -> None:
        for (box, name), run in self.runs.items():
            self.assertEqual(
                run["output"]["output_directory"],
                f"experiments/lab-ladder/work/runs/{box}/{name}/output",
            )

    # --- the controls ----------------------------------------------------------

    def test_shipped_controls_equal_their_source_but_for_the_output_directory(self) -> None:
        for package in PACKAGES:
            control = self.runs[("mini-millennium", f"shipped-{package}")]
            ship = shipped(package, "mini-millennium")
            self.assertEqual(
                ordered(without(control, "output.output_directory")),
                ordered(without(ship, "output.output_directory")),
            )
            self.assertNotEqual(
                control["output"]["output_directory"], ship["output"]["output_directory"]
            )
            self.assertNotIn(
                "input", control, "the shipped mini-Millennium file has no input section"
            )

    def test_join_control_is_the_join_rung_with_sage16s_values(self) -> None:
        for box in BOXES:
            control, join = self.runs[(box, JOIN_CONTROL)], self.runs[(box, JOIN_RUNG)]
            named = JOIN_CONTROL_VALUES[box]
            drop = ("output.output_directory", *(f"modules.parameters.{key}" for key in named))
            self.assertEqual(ordered(without(control, *drop)), ordered(without(join, *drop)), box)
            self.assertEqual(
                list(control["modules"]["parameters"]), list(join["modules"]["parameters"])
            )
            text = (self.out / box / f"{JOIN_CONTROL}.yaml").read_text()
            for key, value in named.items():
                self.assertIn(f"\n    {key}: {value}\n", text, (box, key))
            changed = {
                key
                for key, value in control["modules"]["parameters"].items()
                if value != join["modules"]["parameters"][key]
            }
            expected = {"FeedbackReheatingEpsilon", "ReIncorporationFactor"}
            if box == "mini-uchuu":
                expected.add("RadioModeEfficiency")
            self.assertEqual(changed, expected, box)
            self.assertEqual(
                control["output"]["output_directory"],
                f"experiments/lab-ladder/work/runs/{box}/{JOIN_CONTROL}/output",
            )
            join_text = (self.out / box / f"{JOIN_RUNG}.yaml").read_text().splitlines()
            control_lines = text.splitlines()
            self.assertEqual(control_lines[:2], join_text[:2], "the generated header")
            self.assertTrue(control_lines[2].startswith(f"# {JOIN_CONTROL} on {box}: {JOIN_RUNG} "))
            self.assertIn("RadioModeEfficiency times hubble_h", control_lines[2])

    def test_join_control_inputs_of_each_box_have_their_pinned_values(self) -> None:
        for box in BOXES:
            ship = shipped("sage16", box)["modules"]["parameters"]
            self.assertEqual(ship["FeedbackReheatingEpsilon"], 3.0)
            self.assertEqual(ship["ReIncorporationFactor"], 0.15)
            self.assertEqual(ship["RadioModeEfficiency"], 0.08)
            info = load(REPO / "simulations" / box / "simulation_info.yaml")
            hubble_h = 0.6774 if box == "mini-uchuu" else 0.73
            self.assertEqual(info["simulation"]["cosmology"]["hubble_h"], hubble_h)

    # --- nothing machine- or time-specific ------------------------------------

    def test_no_absolute_path_date_commit_or_host_name(self) -> None:
        host = socket.gethostname().split(".")[0].lower()
        for rel in sorted(generate.existing_files(self.out)):
            text = (self.out / rel).read_text()
            self.assertIsNone(re.search(r"(^|[\s:\[,\"'])/[A-Za-z~.]", text), rel)
            self.assertIsNone(re.search(r"\b[A-Za-z]:\\", text), rel)
            self.assertIsNone(re.search(r"\b\d{4}-\d{2}-\d{2}\b", text), rel)
            self.assertIsNone(re.search(r"\b(?=[0-9a-f]*\d)[0-9a-f]{7,40}\b", text), rel)
            self.assertNotIn("/Users", text)
            if host:
                self.assertNotIn(host, text.lower(), rel)

    def test_empty_rung_has_the_empty_forms(self) -> None:
        for box in BOXES:
            self.assertEqual(
                self.runs[(box, "sage16-00-empty")]["modules"],
                {"pre_timestep": None, "phases": {}, "post_timestep": None, "parameters": {}},
            )

    def test_phase_first_appearing_in_a_rung_is_added_with_its_entry(self) -> None:
        phases = lambda n: list(self.runs[("millennium", n)]["modules"]["phases"])  # noqa: E731
        self.assertEqual(phases("sage16-00-empty"), [])
        self.assertEqual(phases("sage16-01-infall"), ["galaxy_physics"])
        self.assertEqual(phases("sage16-07-mergers"), ["galaxy_physics", "satellite_mergers"])


class EmptyRung(unittest.TestCase):
    """The empty rung is the first rung of a package of cumulative groups that lists no entries."""

    def ladder(self) -> dict:
        return generate.load_ladder(LAB / "ladder.yaml")

    def test_the_committed_ladder_has_the_one_empty_rung(self) -> None:
        ladder = self.ladder()
        self.assertEqual(generate.empty_rungs(ladder), ["sage16-00-empty"])
        self.assertEqual(generate.empty_rung(ladder), "sage16-00-empty")

    def test_a_first_rung_with_entries_is_not_empty(self) -> None:
        ladder = self.ladder()
        ladder["packages"]["sage16"]["rungs"][0]["entries"] = [{"phase": "p", "module": "m"}]
        self.assertEqual(generate.empty_rungs(ladder), [])
        self.assertIsNone(generate.empty_rung(ladder))

    def test_only_a_first_rung_can_be_empty(self) -> None:
        ladder = self.ladder()
        ladder["packages"]["sage16"]["rungs"][1]["entries"] = []
        self.assertEqual(generate.empty_rungs(ladder), ["sage16-00-empty"])

    def test_a_switch_packages_first_rung_is_not_empty_whatever_it_lists(self) -> None:
        ladder = self.ladder()
        self.assertIn("classic_switches", ladder["packages"]["sage26"])
        ladder["packages"]["sage26"]["rungs"][0]["entries"] = []
        self.assertEqual(generate.empty_rungs(ladder), ["sage16-00-empty"])
        ladder["packages"]["sage16"]["rungs"][0]["entries"] = [{"phase": "p", "module": "m"}]
        self.assertEqual(generate.empty_rungs(ladder), [])

    def test_two_empty_rungs_are_listed_and_refused_by_the_single_form(self) -> None:
        ladder = self.ladder()
        ladder["packages"]["sage27"] = {"rungs": [{"name": "sage27-00-empty", "entries": []}]}
        self.assertEqual(generate.empty_rungs(ladder), ["sage16-00-empty", "sage27-00-empty"])
        with self.assertRaisesRegex(generate.LadderError, "more than one empty rung"):
            generate.empty_rung(ladder)


class JoinControlSpec(unittest.TestCase):
    """``ladder.yaml``'s ``join_control`` states structure only, and its product is decimal."""

    def test_join_control_specifies_derivation_rules_without_parameter_values(self) -> None:
        spec = load(LAB / "ladder.yaml")["join_control"]
        self.assertEqual(list(spec), ["name", "rung", "package", "parameters"])
        self.assertEqual(
            (spec["name"], spec["rung"], spec["package"]), (JOIN_CONTROL, JOIN_RUNG, "sage16")
        )
        self.assertEqual(
            spec["parameters"],
            {
                "FeedbackReheatingEpsilon": "shipped",
                "ReIncorporationFactor": "shipped",
                "RadioModeEfficiency": "shipped_times_hubble_h",
            },
        )
        for rule in spec["parameters"].values():
            self.assertIn(rule, generate.JOIN_CONTROL_RULES)

    def test_product_uses_plain_decimal_with_at_least_one_fractional_digit(self) -> None:
        for left, right, product in (
            ("0.08", "0.73", "0.0584"),
            ("0.08", "0.6774", "0.054192"),
            ("0.10", "0.5", "0.05"),
            ("2", "0.5", "1.0"),
            ("3", "100", "300.0"),
            ("0", "0.73", "0.0"),
            ("-0.5", "0.5", "-0.25"),
        ):
            with self.subTest(left=left, right=right):
                self.assertEqual(generate.decimal_product(left, right), product)

    def test_product_is_decimal_where_the_binary_product_prints_differently(self) -> None:
        self.assertEqual(repr(0.08 * 0.6774), "0.054192000000000004")
        self.assertEqual(generate.decimal_product("0.08", "0.6774"), "0.054192")
        # 29 significant digits, beyond the decimal module's default precision of 28.
        long = "1.23456789012345678901234567890"
        self.assertEqual(generate.decimal_product(long, "3"), "3.7037036703703703670370370367")

    def test_product_refuses_a_value_that_is_not_a_plain_decimal(self) -> None:
        for text in ("NaN", ".nan", ".inf", "-.inf", "Infinity", "8.0e-2", "1_0", "", "0x10"):
            with self.subTest(text=text):
                with self.assertRaisesRegex(generate.LadderError, "not a finite decimal"):
                    generate.decimal_product(text, "0.5")


class CheckMode(unittest.TestCase):
    """``--check`` writes nothing and names every file that differs, is missing or is extra."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="lab-ladder-check-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.out = self.tmp / "runfiles"
        shutil.copytree(LAB / "runfiles", self.out)

    def run_check(self) -> tuple[int, str]:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            status = generate.main(["--check", "--out", str(self.out)])
        return status, err.getvalue()

    def snapshot(self) -> dict[str, bytes]:
        return {p: (self.out / p).read_bytes() for p in generate.existing_files(self.out)}

    def test_matching_directory_passes(self) -> None:
        self.assertEqual(self.run_check()[0], 0)

    def test_differing_file_is_named_and_nothing_is_written(self) -> None:
        target = self.out / "millennium" / "sage26-02-cgm.yaml"
        target.write_text(target.read_text().replace("CGMrecipeOn: 1", "CGMrecipeOn: 0"))
        before = self.snapshot()
        status, err = self.run_check()
        self.assertNotEqual(status, 0)
        self.assertIn("differs: millennium/sage26-02-cgm.yaml", err)
        self.assertEqual(before, self.snapshot())

    def test_missing_file_is_named_and_not_created(self) -> None:
        (self.out / "mini-uchuu" / "sage16-04-reionization.yaml").unlink()
        status, err = self.run_check()
        self.assertNotEqual(status, 0)
        self.assertIn("missing: mini-uchuu/sage16-04-reionization.yaml", err)
        self.assertFalse((self.out / "mini-uchuu" / "sage16-04-reionization.yaml").exists())

    def test_extra_file_is_named_and_not_removed(self) -> None:
        extra = self.out / "mini-millennium" / "sage16-11-extra.yaml"
        extra.write_text("model: {}\n")
        status, err = self.run_check()
        self.assertNotEqual(status, 0)
        self.assertIn("extra: mini-millennium/sage16-11-extra.yaml", err)
        self.assertTrue(extra.exists())

    def test_check_names_and_generate_restores_byte_differences(self) -> None:
        for rel, label, spoil in (
            (
                "millennium/sage16-02-cooling.yaml",
                "CRLF",
                lambda good: good.replace(b"\n", b"\r\n"),
            ),
            ("mini-uchuu/sage26-00-join.yaml", "non-UTF-8", lambda good: good + b"# \xff\xfe\n"),
        ):
            with self.subTest(case=label, file=rel):
                target = self.out / rel
                good = target.read_bytes()
                target.write_bytes(spoil(good))
                status, err = self.run_check()
                self.assertNotEqual(status, 0)
                self.assertIn(f"differs: {rel}", err)
                self.assertNotIn("Traceback", err)
                with (
                    contextlib.redirect_stderr(io.StringIO()),
                    contextlib.redirect_stdout(io.StringIO()),
                ):
                    self.assertEqual(generate.main(["--out", str(self.out)]), 0)
                self.assertEqual(target.read_bytes(), good)

    def test_generating_into_a_directory_with_an_extra_file_reports_it(self) -> None:
        (self.out / "stray.yaml").write_text("a: b\n")
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            status = generate.main(["--out", str(self.out)])
        self.assertEqual(status, 1)
        self.assertIn("extra: stray.yaml", err.getvalue())
        self.assertTrue((self.out / "stray.yaml").exists())


class Refusals(unittest.TestCase):
    """The generator refuses, naming the offender, a ladder the shipped files do not support."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="lab-ladder-refuse-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "repo"
        for box in BOXES:
            for package in PACKAGES:
                rel = Path("models") / package / "input" / f"{package}_{box}.yaml"
                (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(REPO / rel, self.root / rel)
            rel = Path("simulations") / box / "simulation_info.yaml"
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO / rel, self.root / rel)
        self.ladder = self.tmp / "ladder.yaml"
        self.ladder.write_text((LAB / "ladder.yaml").read_text())
        self.out = self.tmp / "runfiles"

    def edit_ladder(self, old: str, new: str) -> None:
        text = self.ladder.read_text()
        self.assertEqual(text.count(old), 1, old)
        self.ladder.write_text(text.replace(old, new))

    def edit_shipped(self, package: str, old: str, new: str, box: str | None = None) -> None:
        for b in [box] if box else BOXES:
            path = self.root / "models" / package / "input" / f"{package}_{b}.yaml"
            text = path.read_text()
            self.assertIn(old, text, (path, old))
            path.write_text(text.replace(old, new))

    def refused(self) -> str:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            status = generate.main(
                ["--ladder", str(self.ladder), "--root", str(self.root), "--out", str(self.out)]
            )
        self.assertEqual(status, 2, err.getvalue())
        self.assertEqual(generate.existing_files(self.out), set(), "a refusal wrote files")
        return err.getvalue()

    def test_stand_in_root_generates_the_same_files(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(
                generate.main(
                    ["--ladder", str(self.ladder), "--root", str(self.root), "--out", str(self.out)]
                ),
                0,
            )
        self.assertEqual(files_under(self.out), files_under(LAB / "runfiles"))

    def test_entry_absent_from_the_shipped_file(self) -> None:
        self.edit_ladder("module: sage_apply_infall}", "module: sage_apply_infall_typo}")
        message = self.refused()
        self.assertIn("sage_apply_infall_typo", message)
        self.assertIn("absent", message)

    def test_entry_in_the_wrong_phase(self) -> None:
        self.edit_ladder(
            "{phase: galaxy_physics, module: sage_reincorporation}",
            "{phase: satellite_mergers, module: sage_reincorporation}",
        )
        self.assertIn("satellite_mergers:sage_reincorporation", self.refused())

    def test_entry_with_the_wrong_mode(self) -> None:
        self.edit_ladder(
            "{phase: satellite_mergers, module: sage_quasar_mode}",
            "{phase: satellite_mergers, module: sage_quasar_mode, mode: process_full_halo}",
        )
        self.assertIn("satellite_mergers:sage_quasar_mode:process_full_halo", self.refused())

    def test_entry_whose_phase_holds_the_module_under_two_modes(self) -> None:
        self.edit_shipped(
            "sage16",
            "      - sage_apply_infall:              process_full_halo\n",
            "      - sage_apply_infall:              process_full_halo\n"
            "      - sage_apply_infall:              process_by_galaxy\n",
        )
        message = self.refused()
        self.assertIn("galaxy_physics:sage_apply_infall", message)
        self.assertIn("ambiguous", message)

    def test_entry_with_a_mode_picks_between_two(self) -> None:
        self.edit_shipped(
            "sage16",
            "      - sage_apply_infall:              process_full_halo\n",
            "      - sage_apply_infall:              process_full_halo\n"
            "      - sage_apply_infall:              process_by_galaxy\n",
        )
        self.edit_ladder(
            "{phase: galaxy_physics, module: sage_apply_infall}",
            "{phase: galaxy_physics, module: sage_apply_infall, mode: process_full_halo}",
        )
        # The second copy is then claimed by no group.
        self.assertIn("sage_apply_infall:process_by_galaxy", self.refused())

    def test_parameter_absent_from_the_shipped_file(self) -> None:
        self.edit_ladder("[GlobalBaryonFraction]", "[GlobalBaryonFractionX]")
        message = self.refused()
        self.assertIn("GlobalBaryonFractionX", message)
        self.assertIn("absent", message)

    def test_shipped_entry_that_no_group_claims(self) -> None:
        self.edit_shipped(
            "sage16",
            "    - sage_initialise_merger_clock:   process_full_halo\n",
            "    - sage_initialise_merger_clock:   process_full_halo\n"
            "    - sage_unclaimed_module:          process_full_halo\n",
        )
        message = self.refused()
        self.assertIn("sage_unclaimed_module", message)
        self.assertIn("claimed by no group", message)

    def test_shipped_parameter_that_no_group_claims(self) -> None:
        self.edit_shipped(
            "sage16", "    Yield: 0.025 ", "    UnclaimedParam: 1.0\n    Yield: 0.025 "
        )
        message = self.refused()
        self.assertIn("UnclaimedParam", message)
        self.assertIn("claimed by no group", message)

    def test_entry_claimed_by_two_groups(self) -> None:
        self.edit_ladder(
            "          - {phase: galaxy_physics, module: sage_radio_mode_heating}",
            "          - {phase: galaxy_physics, module: sage_radio_mode_heating}\n"
            "          - {phase: galaxy_physics, module: sage_reincorporation}",
        )
        message = self.refused()
        self.assertIn("sage_reincorporation", message)
        self.assertIn("sage16-06-reincorporation", message)
        self.assertIn("sage16-10-radio-mode", message)

    def test_parameter_claimed_by_two_groups(self) -> None:
        self.edit_ladder("[RadioModeEfficiency]", "[RadioModeEfficiency, Yield]")
        message = self.refused()
        self.assertIn("Yield", message)
        self.assertIn("sage16-03-star-formation", message)
        self.assertIn("sage16-10-radio-mode", message)

    def test_switch_that_the_shipped_sage26_file_does_not_carry(self) -> None:
        self.edit_shipped("sage26", "    FIREmodeOn: 1 ", "    FIREmodeOnRenamed: 1 ")
        message = self.refused()
        self.assertIn("FIREmodeOn", message)
        self.assertIn("not carried", message)

    def test_restored_switch_with_no_classic_value(self) -> None:
        self.edit_ladder("restore: [CGMrecipeOn]", "restore: [MShockMsun]")
        self.assertIn("MShockMsun", self.refused())

    def test_switch_never_restored(self) -> None:
        self.edit_ladder("restore: [FIREmodeOn]", "restore: []")
        self.assertIn("FIREmodeOn", self.refused())

    def test_duplicate_key_in_a_shipped_file(self) -> None:
        self.edit_shipped("sage16", "SubSteps: 10\n", "SubSteps: 10\nSubSteps: 20\n", "millennium")
        message = self.refused()
        self.assertIn("SubSteps", message)
        self.assertIn("twice", message)

    def test_timestep_key_missing_from_the_shipped_file(self) -> None:
        self.edit_shipped("sage26", "TimestepScheme: dynamic", "TimestepSchemeX: dynamic")
        self.assertIn("TimestepScheme", self.refused())

    def test_missing_shipped_file(self) -> None:
        (self.root / "models" / "sage16" / "input" / "sage16_millennium.yaml").unlink()
        self.assertIn("sage16_millennium.yaml", self.refused())

    def test_shipped_file_that_sets_hubble_h_or_config_is_refused_and_other_cosmology_is_not(
        self,
    ) -> None:
        # Mimic runs with a run file's hubble_h in place of the box's, and loads the simulation
        # defaults from the file simulation.config names, which the join control's product does
        # not read. sage16's file gives the control its values; sage26's makes the join rung.
        cosmology = "  cosmology:\n    {}: 0.5\n"
        for package, setting, refusal in (
            ("sage16", cosmology.format("hubble_h"), "simulation.cosmology.hubble_h is set"),
            ("sage26", cosmology.format("hubble_h"), "simulation.cosmology.hubble_h is set"),
            ("sage26", "  config: other/simulation_info.yaml\n", "simulation.config is set"),
            ("sage26", cosmology.format("omega_matter"), None),  # last: it writes the run files
        ):
            with self.subTest(package=package, setting=setting):
                path = self.root / "models" / package / "input" / f"{package}_millennium.yaml"
                original = path.read_text()
                old = "simulation:\n  name: millennium\n"
                self.edit_shipped(package, old, old + setting, "millennium")
                try:
                    if refusal:
                        self.assertIn(f"{path}: {refusal}", self.refused())
                    else:
                        self.generated()
                finally:
                    path.write_text(original)

    # --- the join control ---------------------------------------------------------------------

    def edit_info(self, box: str, old: str, new: str) -> None:
        path = self.root / "simulations" / box / "simulation_info.yaml"
        text = path.read_text()
        self.assertEqual(text.count(old), 1, (path, old))
        path.write_text(text.replace(old, new))

    def generated(self) -> Path:
        with contextlib.redirect_stdout(io.StringIO()):
            status = generate.main(
                ["--ladder", str(self.ladder), "--root", str(self.root), "--out", str(self.out)]
            )
        self.assertEqual(status, 0)
        return self.out

    def test_join_control_takes_each_box_values_as_texts(self) -> None:
        self.edit_shipped(
            "sage16", "FeedbackReheatingEpsilon: 3.0 ", "FeedbackReheatingEpsilon: 3.00 "
        )
        self.edit_shipped("sage16", "RadioModeEfficiency: 0.08 ", "RadioModeEfficiency: 0.10 ")
        self.edit_info("millennium", "hubble_h: 0.73\n", "hubble_h: 0.5\n")
        out = self.generated()
        for box, radio in (
            ("mini-millennium", "0.073"),
            ("millennium", "0.05"),
            ("mini-uchuu", "0.06774"),
        ):
            text = (out / box / f"{JOIN_CONTROL}.yaml").read_text()
            self.assertIn("\n    FeedbackReheatingEpsilon: 3.00\n", text, box)
            self.assertIn(f"\n    RadioModeEfficiency: {radio}\n", text, box)

    def test_ladder_without_a_join_control_writes_only_rungs_and_shipped_controls(self) -> None:
        text = self.ladder.read_text()
        start = text.index("join_control:\n")
        self.ladder.write_text(text[:start] + text[text.index("\npackages:\n", start) + 1 :])
        self.assertNotIn("join_control", load(self.ladder))
        out = self.generated()
        committed = LAB / "runfiles"
        expected = {
            rel for rel in files_under(committed) if not rel.endswith(f"/{JOIN_CONTROL}.yaml")
        }
        self.assertEqual(len(expected), 56)
        self.assertEqual(files_under(out), expected)
        for rel in sorted(expected):
            self.assertEqual((out / rel).read_bytes(), (committed / rel).read_bytes(), rel)

    def assert_join_control_refused(self, *messages: str) -> None:
        message = self.refused()
        for text in messages:
            self.assertIn(text, message)

    def test_join_control_parameter_absent_from_the_join_rung(self) -> None:
        self.edit_shipped("sage26", "ReIncorporationFactor: 0.19 ", "ReIncorporationFactorX: 0.19 ")
        self.assert_join_control_refused(
            "join_control.parameters.ReIncorporationFactor", "absent from the join rung"
        )

    def test_join_control_ladder_edits_that_are_refused(self) -> None:
        original = self.ladder.read_text()
        for old, new, messages in (
            (
                "RadioModeEfficiency: shipped_times_hubble_h",
                "RadioModeEfficiency: halved",
                ("join_control.parameters.RadioModeEfficiency", "unknown rule 'halved'"),
            ),
            (
                "    RadioModeEfficiency: shipped_times_hubble_h\n",
                "    RadioModeEfficiency: shipped_times_hubble_h\n    MShockMsun: shipped\n",
                ("join_control.parameters.MShockMsun", "absent from models/sage16/input/sage16_"),
            ),
            (
                "  rung: sage26-00-join\n",
                "  rung: sage26-01-classic\n",
                ("join_control.rung", "not the join rung, sage26-00-join"),
            ),
            (
                "  package: sage16\n",
                "  package: sage26\n",
                ("join_control.package", "not the first package, sage16"),
            ),
        ):
            with self.subTest(field=messages[0]):
                self.ladder.write_text(original)
                self.edit_ladder(old, new)
                self.assert_join_control_refused(*messages)

    def test_join_control_name_that_is_reserved_a_rung_or_of_another_package(self) -> None:
        original = self.ladder.read_text()
        for name, message in (
            ("shipped-sage26", "begins with `shipped-`"),
            ("sage26-01-classic", "is the name of a rung"),
            ("sage26-00-join", "is the name of a rung"),
            ("sage16-00-join-control", "does not begin with sage26-"),
        ):
            with self.subTest(name=name):
                self.ladder.write_text(original)
                self.edit_ladder(f"  name: {JOIN_CONTROL}\n", f"  name: {name}\n")
                self.assert_join_control_refused("join_control.name", message)

    def test_join_control_in_a_one_package_ladder(self) -> None:
        text = self.ladder.read_text()
        self.ladder.write_text(text[: text.index("  # An sage26 rung")])
        self.assertEqual(list(load(self.ladder)["packages"]), ["sage16"])
        self.assert_join_control_refused("join_control needs a ladder of two packages")

    def test_join_control_in_a_three_package_ladder(self) -> None:
        self.edit_ladder(
            "  sage26:\n",
            "  sage27:\n    rungs:\n      - name: sage27-00-empty\n        entries: []\n\n"
            "  sage26:\n",
        )
        self.assertEqual(list(load(self.ladder)["packages"]), ["sage16", "sage27", "sage26"])
        self.assert_join_control_refused(
            "join_control needs a ladder of two packages, and it has 3"
        )

    def test_join_control_with_a_missing_or_unknown_field(self) -> None:
        original = self.ladder.read_text()
        for field, line in (
            ("name", f"  name: {JOIN_CONTROL}\n"),
            ("rung", "  rung: sage26-00-join\n"),
            ("package", "  package: sage16\n"),
            (
                "parameters",
                "  parameters:\n    FeedbackReheatingEpsilon: shipped\n"
                "    ReIncorporationFactor: shipped\n"
                "    RadioModeEfficiency: shipped_times_hubble_h\n",
            ),
        ):
            with self.subTest(field=field):
                self.ladder.write_text(original)
                self.edit_ladder(line, "")
                self.assert_join_control_refused(f"join_control.{field} is missing")
        self.ladder.write_text(original)
        self.edit_ladder("  package: sage16\n", "  package: sage16\n  box: millennium\n")
        self.assert_join_control_refused("join_control: unknown field(s) ['box']")
        self.ladder.write_text(original)
        self.edit_ladder("  rung: sage26-00-join\n", "  rung: [sage26-00-join]\n")
        self.assert_join_control_refused("join_control.rung is not a name")
        self.ladder.write_text(original)
        self.edit_ladder("    FeedbackReheatingEpsilon: shipped\n", "")
        self.edit_ladder("    ReIncorporationFactor: shipped\n", "")
        self.edit_ladder("    RadioModeEfficiency: shipped_times_hubble_h\n", "")
        self.assert_join_control_refused("join_control.parameters is missing")

    def test_join_control_that_is_not_a_mapping(self) -> None:
        text = self.ladder.read_text()
        start = text.index("join_control:\n")
        end = text.index("\npackages:\n", start) + 1
        self.ladder.write_text(text[:start] + f"join_control: [{JOIN_CONTROL}]\n" + text[end:])
        self.assertIsInstance(load(self.ladder)["join_control"], list)
        self.assert_join_control_refused("join_control: expected a mapping")

    def test_join_control_whose_second_package_has_no_rung(self) -> None:
        text = self.ladder.read_text()
        start = text.index("    rungs:\n      - name: sage26-00-join\n")
        self.ladder.write_text(text[:start] + "    rungs: []\n")
        self.assertEqual(load(self.ladder)["packages"]["sage26"]["rungs"], [])
        self.assert_join_control_refused(
            "join_control.rung: the package sage26 has no rung to join"
        )

    def test_join_control_with_empty_parameters(self) -> None:
        self.edit_ladder(
            "  parameters:\n    FeedbackReheatingEpsilon: shipped\n"
            "    ReIncorporationFactor: shipped\n"
            "    RadioModeEfficiency: shipped_times_hubble_h\n",
            "  parameters: {}\n",
        )
        self.assertEqual(load(self.ladder)["join_control"]["parameters"], {})
        self.assert_join_control_refused("join_control.parameters is empty")

    def test_join_control_shipped_value_that_is_not_a_plain_decimal(self) -> None:
        path = self.root / "models" / "sage16" / "input" / "sage16_mini-uchuu.yaml"
        original = path.read_text()
        for key, old, new in (
            ("RadioModeEfficiency", "RadioModeEfficiency: 0.08 ", "RadioModeEfficiency: 8.0e-2 "),
            ("RadioModeEfficiency", "RadioModeEfficiency: 0.08 ", "RadioModeEfficiency: .nan "),
            (
                "FeedbackReheatingEpsilon",
                "FeedbackReheatingEpsilon: 3.0 ",
                "FeedbackReheatingEpsilon: .inf ",
            ),
        ):
            with self.subTest(new=new):
                path.write_text(original)
                self.edit_shipped("sage16", old, new, "mini-uchuu")
                self.assert_join_control_refused(
                    f"join_control.parameters.{key}: the shipped value", "not a finite decimal"
                )

    def test_join_control_hubble_h_that_is_missing_not_positive_or_not_plain(self) -> None:
        path = self.root / "simulations" / "mini-uchuu" / "simulation_info.yaml"
        original = path.read_text()
        for new, message in (
            ("", "is missing"),
            ("    hubble_h: 0.0\n", "not positive"),
            ("    hubble_h: -0.6774\n", "not positive"),
            ("    hubble_h: 6.774e-1\n", "not a finite decimal"),
            ("    hubble_h: .nan\n", "not a finite decimal"),
        ):
            with self.subTest(new=new):
                path.write_text(original)
                self.edit_info("mini-uchuu", "    hubble_h: 0.6774\n", new)
                self.assert_join_control_refused("simulation.cosmology.hubble_h", message)


class InputRange(unittest.TestCase):
    """The tree-file range of a run file, which the driver's cost probes set too."""

    def test_an_input_section_gets_the_range_and_keeps_its_place(self) -> None:
        shipped = {"model": {}, "input": {"tree_type": "x", "last_file": "7"}, "output": {}}
        derived = generate.with_input_range(shipped, "1", "2")
        self.assertEqual(list(derived), ["model", "input", "output"])
        self.assertEqual(derived["input"], {"tree_type": "x", "last_file": "2", "first_file": "1"})
        self.assertEqual(shipped["input"], {"tree_type": "x", "last_file": "7"}, "a copy is made")

    def test_a_file_without_one_gets_one_after_the_simulation(self) -> None:
        derived = generate.with_input_range({"simulation": {}, "output": {}}, "0", "3")
        self.assertEqual(list(derived), ["simulation", "input", "output"])
        self.assertEqual(derived["input"], {"first_file": "0", "last_file": "3"})
        with self.assertRaisesRegex(generate.LadderError, "no simulation section"):
            generate.with_input_range({"output": {}}, "0", "3")


if __name__ == "__main__":
    unittest.main()
