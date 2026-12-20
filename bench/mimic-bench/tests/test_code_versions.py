"""The frozen code table of the three identities: the stored identities it reproduces, its guard,
the golden outputs that catch an unbumped behavioural change, and what a version bump moves.

Every expected identity and digest here is a literal, never computed by the code under test. The
scoring-code value is the one the bench's stored benchmark carries. The ``sage16`` reducer-set,
fit-definition and check-definition values pin the shipped spec, Baldry and Driver fit definitions
and check definition; each is computed from its file's loaded content and the code, so it moves
when that content changes with the code unchanged, and a record stored under an earlier file
carries the earlier value the constant's docstring gives, where it gives one. The training value
is synthetic (an all-zero data digest), so no stored record carries it.
The golden outputs and the ``sham`` fit identity were computed from
the code before the table existed, when each identity still hashed its files' bytes. Those
historical values are asserted with every code version patched to 1 (:data:`VERSION_1`), so they
hold whatever the live versions become; the bump controls advance from the live version, and the
golden outputs are bound to it. Outside this file, ``test_store.py``'s ``TestRunSetUnchanged`` pins
the fixture store's reduction file names and records, which carry the reducer-set identity, so a
reducer-set bump also re-records its literals (:data:`REDUCER_SET_BUMP_NOTE`).

The guard recomputes each row's source fingerprint (:func:`source_fingerprint`) from the file in
the repository and fails, naming the file, its identities and both remedies, when
:data:`FINGERPRINTS`, this file's record of them, does not hold it; a copy with a constant altered
fails it, a copy with its docstring, a comment and its layout changed passes it. The golden
outputs pin, per identity and code version, the SHA-256 of what the identity's code computes on
fixed fixtures, rounded to :data:`SIGNIFICANT_DIGITS` significant digits: the reductions of a
fake-Mimic run, the training data of a hand-written store, and a fit definition's observed values
and sigmas.
"""

import ast
import hashlib
import io
import json
import math
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mimic_bench.fit_definition as fit_definition  # noqa: E402
import mimic_bench.reducers as reducers  # noqa: E402
import mimic_bench.reduction as reduction  # noqa: E402
import mimic_bench.statistic_columns as statistic_columns  # noqa: E402
import mimic_bench.target_kinds as target_kinds  # noqa: E402
import mimic_bench.training as training  # noqa: E402
from common import (  # noqa: E402
    BENCH_DIR,
    MINI_STORE_SPEC,
    REPO_ROOT,
    fake_calibration_mimic_script,
    fake_mimic_root,
    tmp_path,
)
from fixtures import HandStoreCase, fit_spec_raw, good_fit  # noqa: E402
from mimic_bench.calibration_spec import load_calibration_spec  # noqa: E402
from mimic_bench.code_versions import (  # noqa: E402
    CODE_TABLE,
    CODE_VERSIONS,
    FIT,
    REDUCER_SET,
    TRAINING,
    VERSION_KEY,
    CodeFile,
)
from mimic_bench.error_models import TableLinear  # noqa: E402
from mimic_bench.fit_definition import load_check_definition, load_fit_definition  # noqa: E402
from mimic_bench.reduction import read_run_info, reduce_run, reducer_set_identity  # noqa: E402
from mimic_bench.scoring import scoring_code_sha256  # noqa: E402
from mimic_bench.training import column_id, training_identity  # noqa: E402

SPECS = BENCH_DIR / "specs"
SAGE16_SPEC = SPECS / "sage16-calibration.yaml"
SAGE16_FIT = SPECS / "sage16-fit-core.yaml"
SAGE16_DRIVER_FIT = SPECS / "sage16-fit-driver.yaml"
SHAM_SPEC = SPECS / "sham-calibration.yaml"
SHAM_FIT = SPECS / "sham-fit.yaml"
SAGE16_CHECK = SPECS / "sage16-check-heldback.yaml"
SHAM_EXTENSION = "bench/mimic-bench/specs/extensions/double_schechter.py"
"""The shipped specs, fit and check definitions, and the sham spec's extension file."""

VERSION_1 = {REDUCER_SET: 1, TRAINING: 1, FIT: 1}
"""The code versions the literals below are asserted under."""

REDUCER_SET_IDENTITY = "a6893519eaa45fd9f17370d938bf9fce3b706cc9c8789b3a9a502e3a7ecbadc8"
"""The shipped sage16 spec's reducer-set identity: the key of every stored reduction of its
runs. Earlier, newest first: 0a861704bcd762f4dd482bfe2aec4c3a46ca3c0770ecf5e6307c5116261a55f5,
afbac499aee1e1805d415e13beefa9e626a741a427dcfe609a5c6b71eb7bc8c2 and
3e915d45ec500d596516ea4b0247882f0140e655cda7f4c20ad429c68302171d."""

FIT_IDENTITY = "2cddd8a527fb002e9b9996ba933d24478c25d986ebdd973db36670ea4f7c2423"
"""The ``sage16-fit-core`` fit identity. Earlier, newest first:
a93b5621de8f47f4ee6f71b60a7e98a39c09a778ff3f033c9833ee110e1a684a and
1dde0e2349da08149351822b3f312639b975b86ed3628505bdd4f78e810c8a1f; before that (the withdrawn
benchmark parameter set's): 75a317c04005518a60a55f61d1b9c15fb5d4f7ce765dfc2e0880bf211ebdc340."""

DRIVER_FIT_IDENTITY = "15c97b5743b055b2101a9d35f9222c66c5c61ed634c427c8433b75d2fc1ab57e"
"""The ``sage16-fit-driver`` fit identity, of ``specs/sage16-fit-driver.yaml`` against the shipped
sage16 spec. Earlier: 6b338f7e903ecd9b947bc19e9753f90e4e715909eaf7a58baf64c14d894bc864."""

SYNTHETIC_TRAINING_IDENTITY = "8982ac32a914253c8c2540c7f5885358f837bf25afaed66071e6dbfe3add3b51"
"""``training_identity`` of :data:`REDUCER_SET_IDENTITY`, the shipped sage16 spec's training code
and a data digest of 64 zeros. Earlier, newest first:
bc0a7117d27207bbf1bd73c2c4f47f732fe7d156cf480cc7af626df47a083d6a and
4a44e968de41676d47e7d9953cc97cf512f10acfaf1f5fd34c7a3a02fd8e1602."""

SCORING_CODE_SHA256 = "e7b4b8583504d17fe59f5ba2d6c21b77516217a5f4d2a98acecf9a11a1c0ff40"
"""``scoring_code_sha256`` of the shipped sage16 spec and fit, as its stored benchmark records
it."""

SHAM_FIT_IDENTITY = "1661f2159de73dc4bab6bed7535639da70d3f789ba5f752e9fcac0f7ed674bb8"
"""The extension-backed ``sham-fit`` identity against ``sham-calibration.yaml``."""

CHECK_IDENTITY = "7b46c623cd96f50ee2da05fd73914bc88646249dffce0e4e90df549ed2969958"
"""The ``sage16-check-heldback`` check-definition identity: the prefix of its checks. Earlier,
newest first: 509dd114bb40368ba1ecea66987c738e7ef84882a3c485360dd6bae7ff79136e,
60d84f0db431393a0bc1a03c7265be94184bcc735b76e1d816a2cf13b96b58c6 and
6ca6bcb30f222309bdd5a0c3dc4c91d23ff4cd7eebe1527666fde52c41e749cf."""

REDUCER_SET_CODE = [
    ("reducers.py", "2546df5816ad400b84df5c3bdc065fb093d3e04c7ecb3365df8bb983152d616f"),
    ("reduction.py", "2964f9c111e7b15f2ed0e82a7518c0a1ff2819553983bc9164a230c39ae8e388"),
    ("statistics.py", "e6eaf588bfd3a8962cba65a85e82fe8a086b74652effd5ad65d9c8b43b6f8949"),
    ("mimic_observations.py", "8a3e9946270c913d98d0ca2dd0844f5abf7d90089c139806f1b99d9bb58f65b2"),
    ("statistic_kinds.py", "63b63b3601a4d3b2a905f3a5d25d429d7740da1e0f7bef47817acdeb6f3929e9"),
    ("extensions.py", "ac22585be1bcbe87bdc556fb27cdf75895041d0e6217de40487835f659778e34"),
    ("mimic:hdf5_reader.py", "6615ddb38a2aeca6ad35d5a1979b93d74c269b8e92cea9000538fb33499a0d51"),
    ("mimic:output_schema.py", "a17dbb1015c0948c7ba227d57ebf3b716e45410e80d47dacab10ed83e0de308b"),
]
"""The reducer-set code mapping, in the order a stored reduction's ``code`` lists it."""

TRAINING_CODE = [
    ("statistic_columns.py", "3f6634d600470822d2313bd257e18a57bafbf1ca2e6d50153e22ebb9974ba356"),
    ("training.py", "1f7994d11e45a58eff359f9489ff79a26f2257e67e6d0050e2a0587ee173b04e"),
    ("component_contracts.py", "74b040b19b9e03416e1dc2d37efb790f51a92e44fe8afd3ca620eba47053e072"),
]
"""The training code mapping, as the stored emulators record it under ``training.code``."""

FIT_CODE = [
    ("component_contracts.py", "74b040b19b9e03416e1dc2d37efb790f51a92e44fe8afd3ca620eba47053e072"),
    ("error_models.py", "a107bac0ce509f809676694dc734005f1b8dc3bb71755ad505f792be65bb25c6"),
    ("fit_definition.py", "7b23d20fbc9a4b230facbf0ee202d6e9647c9906f4e55a6e3e85b57d95770492"),
    ("target_kinds.py", "650e34665bc16060e2680a14b0ccdbc5574a8fa4af4f4a0db50c60a7396f0b31"),
]
"""The fit-definition code mapping of a fit without extension files, sorted by name."""

FINGERPRINTS = {
    "reducers.py": "8ea1a221dd037e53e0cb1248c50e2db0574c1daadf9d9fef3cb3d66d21256ba3",
    "reduction.py": "b225f96ef8e30656bc88f2fba80f51bd22abd8ac184a6b21ad757f4c6a7b03b9",
    "statistics.py": "047270ca9c9ccc72d0b934a486140373a1cb364ceeebf28910ddc235af5711aa",
    "mimic_observations.py": "0b3bd917dd5577eb540e793d303436c6799a674bfbee393f5dcfc6428856f577",
    "statistic_kinds.py": "2c2e38d649fe06e651d6fd487c094dde9356ea2c61b917d7c2959b3e0be8b642",
    "extensions.py": "e32c92bf348140d548d428d6d0259d39efc6f51eb90e0fd4b9c34eddafb75cda",
    "mimic:hdf5_reader.py": "9cbfa784242e2873f385100b3703a9679db3d1fa7688a7f787c07bf76cef7560",
    "mimic:output_schema.py": "4f7b6683c34fd6eecba75cbc57e2f3fca01bfd869118a0be7fffc386da675b1b",
    "statistic_columns.py": "748d2ab6ac9921cace5253be960f4dd8f22d6d8e865f8e852181f3bda13077ef",
    "training.py": "058e5f6ff2436aee839967f3d84ee4568adbb6cc73e7a0c21050550aa22fd851",
    "component_contracts.py": "e07555d5ba38a1e14b5c343cdfbb2086a5a9aa9ad616f4c654dc77ad03ad25af",
    "fit_definition.py": "91483dd945c22092899bd1bf2797ebc681b733d2fbd7adeb8e3d88209e90a7c6",
    "target_kinds.py": "d3896379d48d1a501203b21876d8d56a2dfd8b0cedb95f4afac84522f873664c",
    "error_models.py": "dd5164328276eb89644725bc1c6264fc36efaa21cd99f79e210e70ed9d0b6c2b",
}
"""Each listed file's source fingerprint (:func:`source_fingerprint`) as it stands now, by its
label in ``code_versions.CODE_TABLE``: the guard's record, which nothing in the package reads."""

GOLDEN_OUTPUTS = {
    REDUCER_SET: {1: "0eb645267be1a6779cd8b81e4b3c3705ff97d4db5a246f6b0cc02e9c75038390"},
    TRAINING: {1: "c9e1283c1cc9c95e343bf77d7cbd5fef9badace8cb3a637d830ed6c7f79a459d"},
    FIT: {1: "2b37f03b72e2a2fbae8d838fe7463d25c1056cf62d654922c635555c8b574d9f"},
}
"""Per identity and code version, the SHA-256 of its golden output (:func:`output_sha256`).

Two causes move an output. An edit to the identity's code: then the identity's version in
``code_versions.py`` is bumped and the next entry added, and an entry so recorded is never edited.
Or drift under the code: a change to a fixture the output rests on (``tests/common.py``'s fake
Mimic, ``test_training.py``'s store, ``test_fit_definition.py``'s fit, the fixtures they build on in
``test_target_kinds.py``, ``test_reduction.py``, ``test_calibration_spec.py`` and
``tests/specs/mini-store-test.yaml``, or the Sobol design of ``mimic_bench/design.py``) or to a
pinned library such as numpy or scipy. To tell them apart, run the previous commit's identity code
against the new fixtures or library: if its output moves the same way, the move is drift, and the
current version's entry is re-recorded without a bump."""

REDUCER_SET_BUMP_NOTE = (
    "A reducer_set bump also re-records test_store.py's TestRunSetUnchanged literals: the "
    "reduction file names and the record.json digests in RUN_SET_FILES, and "
    "RUN_SET_RESULTS_SHA256, since the stored reduction file names carry the reducer-set identity "
    "and each result summary's planned_with holds it."
)
"""Part of the remedy of a reducer-set bump that lies outside this file."""

SIGNIFICANT_DIGITS = 12
"""The significant digits a golden output's numbers are rounded to before hashing."""

GOLDEN_MEDIAN = {
    "name": "bhbm_z0",
    "kind": "binned_median",
    "x_property": "BulgeMass",
    "y_property": "BlackHoleMass",
    "snapshots": [63],
    "bins": {"edges": [8.0, 9.0, 10.0, 11.0, 12.0]},
    "min_count": 3,
}
"""A binned median without a target, added to the test spec so all three built-in statistic kinds
reach the reducer-set golden output."""

GOLDEN_SELECTED = {
    "name": "sfrd_selected",
    "kind": "density",
    "property": "StarFormationRate",
    "snapshots": [63, 58],
    "select": [{"property": "Type", "in": [0, 1]}],
}
"""A density without a target over the galaxies of Type 0 or 1, added to the test spec so the
selection (a clause matching more than one value, a mask per snapshot) reaches the reducer-set
golden output."""

GOLDEN_PARAMETERS = {"SfrEfficiency": 0.05, "FeedbackReheatingEpsilon": 3.0}
"""The fixed run file's parameters, from which the fake Mimic seeds its galaxies."""


def rounded(value):
    """A JSON-able copy of ``value`` with every float rounded to :data:`SIGNIFICANT_DIGITS`
    significant digits, NaN as None and an infinity as text."""
    if isinstance(value, dict):
        return {str(key): rounded(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [rounded(item) for item in value]
    if isinstance(value, np.ndarray):
        return rounded(value.tolist())
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        number = float(value)
        if math.isnan(number):
            return None
        if math.isinf(number):
            return "inf" if number > 0 else "-inf"
        return float(f"{number:.{SIGNIFICANT_DIGITS - 1}e}")
    return value


def output_sha256(document) -> str:
    """The SHA-256 of the canonical JSON of a golden output, its numbers :func:`rounded`."""
    text = json.dumps(rounded(document), sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def golden_failure(identity: str, digest: str, golden=GOLDEN_OUTPUTS) -> str | None:
    """Why ``digest`` is not the golden output recorded for ``identity`` at its current code
    version, or None when it is."""
    version = CODE_VERSIONS[identity]
    recorded = golden[identity].get(version)
    if recorded == digest:
        return None
    note = f" {REDUCER_SET_BUMP_NOTE}" if identity == REDUCER_SET else ""
    if recorded is None:
        return (
            f"{identity}: GOLDEN_OUTPUTS has no entry for code version {version}; add "
            f"{version}: {digest!r}" + note
        )
    return (
        f"{identity}: at code version {version} the golden output is {digest}, but GOLDEN_OUTPUTS "
        f"records {recorded}. If an edit to the identity's code moved it, bump "
        f"CODE_VERSIONS[{identity!r}] in code_versions.py and add the next entry, "
        f"{version + 1}: {digest!r} (an entry so recorded is never edited). If instead a fixture "
        "the output rests on (tests/common.py, test_training.py, test_fit_definition.py and the "
        "fixtures they build on, the Sobol design) or a pinned library (numpy, scipy) changed, run "
        "the previous commit's identity code against the new fixtures or library: if its output "
        f"moves the same way, it is drift, so re-record entry {version} without a bump." + note
    )


class _WithoutStrings(ast.NodeTransformer):
    """Removes every bare string-expression statement (docstrings and attribute docstrings)."""

    def visit_Expr(self, node):
        if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            return None
        return node


def source_fingerprint(source: str) -> str:
    """The SHA-256 of ``ast.unparse`` of ``source`` without its bare string statements: it ignores
    docstrings, comments and layout, and follows every other change."""
    tree = _WithoutStrings().visit(ast.parse(source))
    return hashlib.sha256(ast.unparse(tree).encode("utf-8")).hexdigest()


def fingerprint_failure(row: CodeFile, root: Path) -> str | None:
    """Why the file of ``row`` under ``root`` does not have the fingerprint :data:`FINGERPRINTS`
    records, or None when it does."""
    found = source_fingerprint((root / row.path).read_text(encoding="utf-8"))
    recorded = FINGERPRINTS[row.label]
    if found == recorded:
        return None
    versions = " and ".join(f"CODE_VERSIONS[{name!r}]" for name in row.identities)
    return (
        f"{row.path}: its source fingerprint is {found}, but FINGERPRINTS in "
        f"test_code_versions.py records {recorded}. It is code of these identities: "
        f"{', '.join(row.identities)}. If the "
        "edit would give a different stored reduction, column or score, or a different identity "
        "document, for the same inputs, "
        f"bump {versions} for each identity whose output it moves, add the next GOLDEN_OUTPUTS "
        "entry and record the new fingerprint; if it is not behavioural (a docstring, comment, "
        "formatting or behaviour-neutral refactor), record the new fingerprint only."
        + (f" {REDUCER_SET_BUMP_NOTE}" if REDUCER_SET in row.identities else "")
    )


class TestStoredIdentities(unittest.TestCase):
    """At code version 1 the table reproduces the pinned identities of the shipped specs."""

    @classmethod
    def setUpClass(cls):
        versions = mock.patch.dict(CODE_VERSIONS, VERSION_1)
        versions.start()
        cls.addClassCleanup(versions.stop)
        cls.spec = load_calibration_spec(SAGE16_SPEC, REPO_ROOT)
        cls.fit = load_fit_definition(SAGE16_FIT, cls.spec)

    def test_reducer_set_identity_of_the_shipped_sage16_spec(self):
        code = reduction.code_sha256(self.spec)
        self.assertEqual(list(code.items()), REDUCER_SET_CODE)
        self.assertEqual(reducer_set_identity(self.spec), REDUCER_SET_IDENTITY)

    def test_fit_identity_of_the_shipped_sage16_fit(self):
        self.assertEqual(list(self.fit.identity_document["code"].items()), FIT_CODE)
        self.assertEqual(self.fit.identity, FIT_IDENTITY)

    def test_fit_identity_of_the_shipped_sage16_driver_fit(self):
        fit = load_fit_definition(SAGE16_DRIVER_FIT, self.spec)
        self.assertEqual(fit.identity, DRIVER_FIT_IDENTITY)

    def test_check_identity_of_the_shipped_sage16_check(self):
        """The held-back check definition's identity is built from the same fit code."""
        check = load_check_definition(SAGE16_CHECK, self.spec)
        self.assertEqual(list(check.identity_document["code"].items()), FIT_CODE)
        self.assertEqual(check.identity, CHECK_IDENTITY)

    def test_training_code_and_a_training_identity(self):
        """The training code is exactly the table's three training rows; with the reducer-set
        identity, the only other code-dependent input, it gives the recorded training identity."""
        code = training.code_sha256(self.spec, self.spec.statistics)
        self.assertEqual(list(code.items()), TRAINING_CODE)
        self.assertEqual(
            training_identity(REDUCER_SET_IDENTITY, code, "0" * 64), SYNTHETIC_TRAINING_IDENTITY
        )

    def test_scoring_code_sha256(self):
        self.assertEqual(scoring_code_sha256(self.spec, self.fit), SCORING_CODE_SHA256)

    def test_an_extension_backed_fit_still_hashes_its_extension_live(self):
        """The sham fit's identity is the one the code gave before the table; its extension file
        is hashed from its bytes, under its repository-relative path."""
        spec = load_calibration_spec(SHAM_SPEC, REPO_ROOT)
        fit = load_fit_definition(SHAM_FIT, spec)
        digest = hashlib.sha256((REPO_ROOT / SHAM_EXTENSION).read_bytes()).hexdigest()
        self.assertEqual(fit.identity_document["code"], {**dict(FIT_CODE), SHAM_EXTENSION: digest})
        self.assertEqual(fit.identity, SHAM_FIT_IDENTITY)

    def test_no_identity_function_reads_a_listed_file(self):
        """Known-good: the recorder sees the fit definition's own files read. The identity
        functions open none of the fourteen files, and the replaced mappings are gone."""
        listed = {(REPO_ROOT / row.path).resolve() for row in CODE_TABLE}
        opened = []
        real_open = io.open

        def recording_open(file, *arguments, **keywords):
            if isinstance(file, (str, os.PathLike)):
                opened.append(Path(file).resolve())
            return real_open(file, *arguments, **keywords)

        with mock.patch("builtins.open", recording_open), mock.patch("io.open", recording_open):
            reducer_set_identity(self.spec)
            training.code_sha256(self.spec, self.spec.statistics)
            load_fit_definition(SAGE16_FIT, self.spec)
        self.assertIn(SAGE16_FIT.resolve(), opened)
        self.assertEqual(listed & set(opened), set())
        for module in (reduction, training, fit_definition):
            self.assertFalse(hasattr(module, "CODE_FILES"), module.__name__)


class TestTable(unittest.TestCase):
    """The table's fourteen rows, and the guard on their fingerprints."""

    def test_the_table_holds_the_fourteen_files(self):
        self.assertEqual(len(CODE_TABLE), 14)
        self.assertEqual(len({row.path for row in CODE_TABLE}), 14)
        self.assertEqual(set(FINGERPRINTS), {row.label for row in CODE_TABLE})
        for row in CODE_TABLE:
            with self.subTest(path=row.path):
                self.assertTrue((REPO_ROOT / row.path).is_file())
        expected = {REDUCER_SET: REDUCER_SET_CODE, TRAINING: TRAINING_CODE, FIT: FIT_CODE}
        for identity, code in expected.items():
            with self.subTest(identity=identity):
                rows = [(r.label, r.sha256) for r in CODE_TABLE if identity in r.identities]
                self.assertEqual(sorted(rows), sorted(code))

    def test_every_fingerprint_is_recorded(self):
        """The guard: each file's source fingerprint is the one :data:`FINGERPRINTS` records."""
        failures = [
            failure for row in CODE_TABLE if (failure := fingerprint_failure(row, REPO_ROOT))
        ]
        self.assertEqual(failures, [], "\n".join(failures))

    def control_copy(self, label: str, old: str, new: str) -> tuple[CodeFile, Path]:
        """A copy of the row ``label``'s file under a new root, with ``old`` replaced by ``new``."""
        (row,) = [row for row in CODE_TABLE if row.label == label]
        root = tmp_path(self)
        copy = root / row.path
        copy.parent.mkdir(parents=True)
        shutil.copyfile(REPO_ROOT / row.path, copy)
        text = copy.read_text(encoding="utf-8")
        self.assertEqual(text.count(old), 1)
        copy.write_text(text.replace(old, new), encoding="utf-8")
        return row, root

    def test_known_bad_an_altered_constant_fails_the_guard(self):
        """A constant altered fails it, naming the file, its identities and both remedies."""
        cases = {
            "reducers.py": ("MEDIAN_N_BOOT = 2\n", "MEDIAN_N_BOOT = 3\n", [REDUCER_SET]),
            "component_contracts.py": (
                'LABEL_FORMAT = "%.6g"\n',
                'LABEL_FORMAT = "%.7g"\n',
                [TRAINING, FIT],
            ),
        }
        for label, (old, new, identities) in cases.items():
            with self.subTest(file=label):
                row, root = self.control_copy(label, old, new)
                failure = fingerprint_failure(row, root)
                self.assertIsNotNone(failure)
                self.assertIn(row.path, failure)
                for identity in identities:
                    self.assertIn(f"CODE_VERSIONS[{identity!r}]", failure)
                self.assertIn("bump", failure)
                self.assertIn("record the new fingerprint only", failure)
                self.assertEqual(REDUCER_SET_BUMP_NOTE in failure, REDUCER_SET in identities)

    def test_known_good_a_docstring_comment_and_layout_edit_passes_the_guard(self):
        """The module docstring reworded, a comment added and a constant laid out over three
        lines: the bytes differ, the fingerprint does not."""
        row, root = self.control_copy(
            "reducers.py",
            "MEDIAN_N_BOOT = 2\n",
            "\n\nMEDIAN_N_BOOT = (\n    2  # a comment\n)\n",
        )
        copy = root / row.path
        text = copy.read_text(encoding="utf-8")
        self.assertEqual(text.count("The statistic reducers:"), 1)
        copy.write_text(text.replace("The statistic reducers:", "The reducers:"))
        self.assertNotEqual(copy.read_bytes(), (REPO_ROOT / row.path).read_bytes())
        self.assertIsNone(fingerprint_failure(row, root))


class TestGoldenOutputs(HandStoreCase):
    """What each identity's code computes on fixed fixtures, pinned per code version.

    The reducer set: :func:`reduce_run` of a fake-Mimic run of a fixed run file under the test
    spec ``tests/specs/mini-store-test.yaml`` plus :data:`GOLDEN_MEDIAN`. Training:
    ``test_training``'s hand-written store (sets ``a`` and ``b``). The fit:
    ``test_fit_definition``'s known-good fit definition, its observed values and sigmas.
    """

    def setUp(self):
        super().setUp()
        self.reduction_spec, self.output = self.fake_run(tmp_path(self))

    def fake_run(self, directory: Path):
        """The fake Mimic run on a fixed run file: the spec it is reduced under, and its output."""
        root = fake_mimic_root(directory, fake_calibration_mimic_script())
        raw = yaml.safe_load(MINI_STORE_SPEC.read_text())
        raw["statistics"] += [dict(GOLDEN_MEDIAN), dict(GOLDEN_SELECTED)]
        raw["store"] = str(directory / "store")
        spec_path = directory / "spec.yaml"
        spec_path.write_text(yaml.safe_dump(raw, sort_keys=False))
        spec = load_calibration_spec(spec_path, root)
        output = directory / "output"
        run_file = {
            "model": {"name": spec.model},
            "simulation": {"name": spec.simulation},
            "input": {"first_file": spec.box.first_file, "last_file": spec.box.last_file},
            "output": {
                "output_filename": "model",
                "output_directory": str(output),
                "snapshot_list": sorted({s for stat in spec.statistics for s in stat.snapshots}),
            },
            "SubSteps": 10,
            "modules": {"parameters": dict(GOLDEN_PARAMETERS)},
        }
        run_path = directory / "run.yaml"
        run_path.write_text(yaml.safe_dump(run_file, sort_keys=False))
        subprocess.run(
            [str(root / "mimic"), "-q", str(run_path)], cwd=root, check=True, capture_output=True
        )
        return spec, output

    def reduced(self):
        return reduce_run(
            self.reduction_spec, self.output, read_run_info(self.output / "model.hdf5")
        )

    def outputs(self) -> dict[str, str]:
        """Each identity's golden-output digest from the code as it is now."""
        result = self.reduced()
        data = self.data()
        fit = self.fit(fit_spec_raw(), good_fit())
        observed = fit.identity_document["observed"]
        return {
            REDUCER_SET: output_sha256(
                {"definition": result.definition, "statistics": result.statistics}
            ),
            TRAINING: output_sha256(
                {
                    "inputs": list(data.inputs),
                    "columns": [list(column_id(column)) for column in data.columns],
                    "X": data.X,
                    "Y": data.Y,
                    "V": data.V,
                    "supported": list(data.supported),
                    "floored": list(data.floored),
                }
            ),
            FIT: output_sha256(
                {
                    name: [[point["label"], point["value"], point["sigma"]] for point in points]
                    for name, points in observed.items()
                }
            ),
        }

    def test_each_output_is_the_one_recorded_for_its_version(self):
        for identity, digest in self.outputs().items():
            with self.subTest(identity=identity):
                self.assertIsNone(golden_failure(identity, digest))

    def test_a_stored_reduction_records_the_frozen_code(self):
        """The code mapping ``reduce_run`` records at version 1: the eight reducer-set rows, in
        their order."""
        with mock.patch.dict(CODE_VERSIONS, VERSION_1):
            self.assertEqual(list(self.reduced().code.items()), REDUCER_SET_CODE)

    def test_a_behavioural_change_fails_until_its_version_is_bumped(self):
        """A reducer's constant, the training transform, a target kind's conversion and an error
        model's sigma, each altered in turn: the identity's output moves, so it fails at its
        version, and passes once the version is bumped and the next entry added."""
        linear_sigma = TableLinear.sigma
        converted = target_kinds.Table._converted
        changes = {
            REDUCER_SET: mock.patch.object(reducers, "PERCENTILES", (10.0, 90.0)),
            TRAINING: mock.patch.object(statistic_columns, "MEDIAN_EFFICIENCY", 1.3),
            f"{FIT} (target kind)": mock.patch.object(
                target_kinds.Table,
                "_converted",
                lambda self, target, conversion: converted(self, target, conversion) * 1.01,
            ),
            f"{FIT} (error model)": mock.patch.object(
                TableLinear,
                "sigma",
                lambda self, model, data, columns: linear_sigma(self, model, data, columns) * 1.1,
            ),
        }
        before = self.outputs()
        for label, change in changes.items():
            identity = label.split(" ")[0]
            with self.subTest(change=label):
                with change:
                    after = self.outputs()
                self.assertNotEqual(after[identity], before[identity])
                self.assertIsNotNone(golden_failure(identity, after[identity]))
                for golden in (GOLDEN_OUTPUTS, {identity: {}}):
                    failure = golden_failure(identity, after[identity], golden)
                    self.assertEqual(REDUCER_SET_BUMP_NOTE in failure, identity == REDUCER_SET)
                version = CODE_VERSIONS[identity] + 1
                bumped = {
                    **GOLDEN_OUTPUTS,
                    identity: {**GOLDEN_OUTPUTS[identity], version: after[identity]},
                }
                with mock.patch.dict(CODE_VERSIONS, {identity: version}):
                    self.assertIsNone(golden_failure(identity, after[identity], bumped))


class TestVersionBumps(unittest.TestCase):
    """A bump changes its identity and every identity that embeds it, and nothing else."""

    def identities(self) -> dict[str, str]:
        spec = load_calibration_spec(SAGE16_SPEC, REPO_ROOT)
        reducer_identity = reducer_set_identity(spec)
        code = training.code_sha256(spec, spec.statistics)
        fit = load_fit_definition(SAGE16_FIT, spec)
        return {
            REDUCER_SET: reducer_identity,
            TRAINING: training_identity(reducer_identity, code, "0" * 64),
            FIT: fit.identity,
            "check": load_check_definition(SAGE16_CHECK, spec).identity,
            "scoring code": scoring_code_sha256(spec, fit),
        }

    def mappings(self) -> dict[str, dict]:
        spec = load_calibration_spec(SAGE16_SPEC, REPO_ROOT)
        return {
            REDUCER_SET: reduction.code_sha256(spec),
            TRAINING: training.code_sha256(spec, spec.statistics),
            FIT: dict(load_fit_definition(SAGE16_FIT, spec).identity_document["code"]),
        }

    def test_version_1_adds_no_key(self):
        with mock.patch.dict(CODE_VERSIONS, VERSION_1):
            mappings = self.mappings()
        for identity, code in mappings.items():
            with self.subTest(identity=identity):
                self.assertNotIn(VERSION_KEY, code)

    def test_each_bump_moves_exactly_the_identities_that_embed_it(self):
        """From the live versions, one identity's version advanced by one at a time; at version 1
        the identities are the stored ones."""
        with mock.patch.dict(CODE_VERSIONS, VERSION_1):
            historical = self.identities()
        self.assertEqual(
            (historical[REDUCER_SET], historical[TRAINING], historical[FIT], historical["check"]),
            (REDUCER_SET_IDENTITY, SYNTHETIC_TRAINING_IDENTITY, FIT_IDENTITY, CHECK_IDENTITY),
        )
        base = self.identities()
        moved = {
            REDUCER_SET: {REDUCER_SET, TRAINING},
            TRAINING: {TRAINING, "scoring code"},
            FIT: {FIT, "check"},
        }
        for bumped, expected in moved.items():
            with self.subTest(bumped=bumped):
                version = CODE_VERSIONS[bumped] + 1
                with mock.patch.dict(CODE_VERSIONS, {bumped: version}):
                    current = self.identities()
                    code = self.mappings()[bumped]
                self.assertEqual(code[VERSION_KEY], str(version))
                self.assertEqual({name for name in base if current[name] != base[name]}, expected)
        self.assertEqual(self.identities(), base)


if __name__ == "__main__":
    unittest.main()
