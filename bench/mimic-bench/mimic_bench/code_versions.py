"""The code the bench's three identities rest on, as a frozen table with one version per identity.

Three identities name what the bench stores: the reducer-set identity
(:func:`mimic_bench.reduction.reducer_set_identity`), which keys every stored reduction; the
training identity (:func:`mimic_bench.training.training_identity`), which an emulator records; and
the fit-definition identity (:attr:`mimic_bench.fit_definition.FitDefinition.identity`), which
regions and benchmarks record. A check definition's identity
(:attr:`mimic_bench.fit_definition.CheckDefinition.identity`, which keys a stored check) is built
from the same fit code mapping, so whatever is said of the fit identity here holds for it too. Each
hashes a document whose ``code`` mapping names, under a label, the SHA-256 of each source file the
identity rests on. Those digests are not read from the files: they are the constants of
:data:`CODE_TABLE`, the SHA-256 of each file's bytes at commit ``df0177cd``, which is what every
identity stored before this table existed carries. An edit to a listed file therefore does not
enter the code mapping by itself, so a stored run, emulator, region or benchmark is not orphaned by
an edit that changes nothing it computed. The training and fit-definition identities also hold
what the code computes (the training data; each observed value and sigma), so an edit that moves
those values moves them directly, bump or not. The reducer-set identity holds no reduced value, and
the scoring code's SHA-256 (:func:`mimic_bench.benchmark.scoring_code_sha256`) hashes only the
training code mapping, so for them a change to what a reduction or a column computes arrives only
through a version bump.

What changes a code mapping is its identity's version in :data:`CODE_VERSIONS`
(:func:`code_digests`): at version 1 the mapping is the table's rows alone, and at version ``n``
above 1 it holds one more key, :data:`VERSION_KEY`, with the text of ``n``. A bump changes that
identity and every identity that embeds it: the reducer-set version also moves the training
identity (which holds the reducer-set identity); the training version moves only the training
identity (and the scoring code's SHA-256, which hashes the same mapping); the fit version moves the
fit-definition and check-definition identities.

The bump rule. Bump a version when an edit to a listed file would give a different stored
reduction, column or score, or a different identity document, for the same inputs; a docstring,
comment, formatting or behaviour-neutral refactor edit bumps nothing. A file listed under two
identities bumps each identity whose output the edit moves. A reducer-set bump also re-records the
literals of ``tests/test_store.py``'s ``TestRunSetUnchanged``: the reduction file names and the
``record.json`` digests in ``RUN_SET_FILES``, and ``RUN_SET_RESULTS_SHA256``, since the stored
reduction file names carry the reducer-set identity and each result summary's ``planned_with``
holds it.

The guard. Each row also records the file's source fingerprint: the SHA-256 of ``ast.unparse`` of
the file's parsed source with every bare string-expression statement removed (docstrings and
attribute docstrings; comments never enter the syntax tree), so it ignores docstrings, comments and
layout and follows every other change. ``tests/test_code_versions.py`` recomputes each fingerprint
from the file in the repository and fails, naming the file and the identities that use it, when it
differs from the recorded one; the remedy is either to bump the affected version or versions and
record the new fingerprint, or, when the edit is not behavioural, to record the new fingerprint
only. The same test pins, per identity and version, a digest of what the identity's code computes
on fixed fixtures, so a behavioural edit recorded without a bump fails there as well. Neither proves
an edit neutral where the fixtures do not reach; there the bump rule is the reviewer's to apply.

Extension files (a spec's own files that register a statistic kind, column transform, target kind,
target function or error model) are not in the table: each identity hashes their bytes as the spec
was loaded (:attr:`mimic_bench.calibration_spec.CalibrationSpec.extension_hashes`), under
``extension:<path>`` in the reducer-set and training mappings and under the bare
repository-relative path in the fit-definition mapping.

Usage:
    code = code_digests(REDUCER_SET)  # {label: SHA-256, ...}, plus "code_version" above 1
"""

from __future__ import annotations

from dataclasses import dataclass

REDUCER_SET = "reducer_set"
TRAINING = "training"
FIT = "fit"
"""The identities the table serves, as :data:`CODE_VERSIONS` names them."""

CODE_VERSIONS = {REDUCER_SET: 1, TRAINING: 1, FIT: 1}
"""Each identity's code version (see the module docstring for when to bump one)."""

VERSION_KEY = "code_version"
"""The key an identity's code mapping holds, with the text of its version, above version 1."""


@dataclass(frozen=True)
class CodeFile:
    """One source file an identity rests on.

    Attributes:
        path: The file's path, relative to the repository root.
        label: The key its digest has in each identity's code mapping.
        identities: The identities whose code mapping holds it.
        sha256: The SHA-256 of its bytes at commit ``df0177cd``: a constant, never recomputed.
        fingerprint: The SHA-256 of its source with docstrings, comments and layout removed, as it
            stands now (see the module docstring; checked by the test suite, never at run time).
    """

    path: str
    label: str
    identities: tuple[str, ...]
    sha256: str
    fingerprint: str


_BENCH = "bench/mimic-bench/mimic_bench"

CODE_TABLE = (
    CodeFile(
        f"{_BENCH}/reducers.py",
        "reducers.py",
        (REDUCER_SET,),
        "2546df5816ad400b84df5c3bdc065fb093d3e04c7ecb3365df8bb983152d616f",
        "8ea1a221dd037e53e0cb1248c50e2db0574c1daadf9d9fef3cb3d66d21256ba3",
    ),
    CodeFile(
        f"{_BENCH}/reduction.py",
        "reduction.py",
        (REDUCER_SET,),
        "2964f9c111e7b15f2ed0e82a7518c0a1ff2819553983bc9164a230c39ae8e388",
        "1f90bad13d256df41d46b2f7493e4ad6ce9f2420c02be2dd2f14d3a8f0175057",
    ),
    CodeFile(
        f"{_BENCH}/statistics.py",
        "statistics.py",
        (REDUCER_SET,),
        "e6eaf588bfd3a8962cba65a85e82fe8a086b74652effd5ad65d9c8b43b6f8949",
        "047270ca9c9ccc72d0b934a486140373a1cb364ceeebf28910ddc235af5711aa",
    ),
    CodeFile(
        "observations/mimic_observations.py",
        "mimic_observations.py",
        (REDUCER_SET,),
        "8a3e9946270c913d98d0ca2dd0844f5abf7d90089c139806f1b99d9bb58f65b2",
        "0b3bd917dd5577eb540e793d303436c6799a674bfbee393f5dcfc6428856f577",
    ),
    CodeFile(
        f"{_BENCH}/statistic_kinds.py",
        "statistic_kinds.py",
        (REDUCER_SET,),
        "63b63b3601a4d3b2a905f3a5d25d429d7740da1e0f7bef47817acdeb6f3929e9",
        "2c2e38d649fe06e651d6fd487c094dde9356ea2c61b917d7c2959b3e0be8b642",
    ),
    CodeFile(
        f"{_BENCH}/extensions.py",
        "extensions.py",
        (REDUCER_SET,),
        "ac22585be1bcbe87bdc556fb27cdf75895041d0e6217de40487835f659778e34",
        "6aa4738481786c75fe302d91470ebe442377087f02d429cad3b0badee19f108d",
    ),
    CodeFile(
        "plot/mimic-plot/hdf5_reader.py",
        "mimic:hdf5_reader.py",
        (REDUCER_SET,),
        "6615ddb38a2aeca6ad35d5a1979b93d74c269b8e92cea9000538fb33499a0d51",
        "9cbfa784242e2873f385100b3703a9679db3d1fa7688a7f787c07bf76cef7560",
    ),
    CodeFile(
        "plot/mimic-plot/output_schema.py",
        "mimic:output_schema.py",
        (REDUCER_SET,),
        "a17dbb1015c0948c7ba227d57ebf3b716e45410e80d47dacab10ed83e0de308b",
        "4f7b6683c34fd6eecba75cbc57e2f3fca01bfd869118a0be7fffc386da675b1b",
    ),
    CodeFile(
        f"{_BENCH}/statistic_columns.py",
        "statistic_columns.py",
        (TRAINING,),
        "3f6634d600470822d2313bd257e18a57bafbf1ca2e6d50153e22ebb9974ba356",
        "1d47f4c37b72a768ea4b008e8ecba8ef7fcc58fa22fe33c3a26c106647179a6c",
    ),
    CodeFile(
        f"{_BENCH}/training.py",
        "training.py",
        (TRAINING,),
        "1f7994d11e45a58eff359f9489ff79a26f2257e67e6d0050e2a0587ee173b04e",
        "6d62aee93aed1bdce58bd396570280bedb774c9006addf04588a0233a0e80d8c",
    ),
    CodeFile(
        f"{_BENCH}/component_contracts.py",
        "component_contracts.py",
        (TRAINING, FIT),
        "74b040b19b9e03416e1dc2d37efb790f51a92e44fe8afd3ca620eba47053e072",
        "ba894cfb37684757d478376fefe8a9e5e53265562ca7b6e5655b72e51acecc69",
    ),
    CodeFile(
        f"{_BENCH}/fit_definition.py",
        "fit_definition.py",
        (FIT,),
        "7b23d20fbc9a4b230facbf0ee202d6e9647c9906f4e55a6e3e85b57d95770492",
        "6bca06ed4fab61a548191fab825a26280738c0fad4bdcf7675b698c59b6b9112",
    ),
    CodeFile(
        f"{_BENCH}/target_kinds.py",
        "target_kinds.py",
        (FIT,),
        "650e34665bc16060e2680a14b0ccdbc5574a8fa4af4f4a0db50c60a7396f0b31",
        "9f204116c41eff365397494e48fc10b296118f66359c1484d12c4a1562d3c5db",
    ),
    CodeFile(
        f"{_BENCH}/error_models.py",
        "error_models.py",
        (FIT,),
        "a107bac0ce509f809676694dc734005f1b8dc3bb71755ad505f792be65bb25c6",
        "3cb47fd164560c3ddee86226c188e9252bf1c390e9bc09783c19bd16cabbae1e",
    ),
)
"""The fourteen source files the three identities rest on, in the order each identity's code
mapping has always listed them."""


def code_digests(identity: str) -> dict[str, str]:
    """An identity's code mapping from the table: each of its files' recorded SHA-256 under its
    label, in table order, then :data:`VERSION_KEY` with the text of its version when that is above
    1. No file is read.

    Raises:
        KeyError: If ``identity`` is not one of :data:`CODE_VERSIONS`.
    """
    version = CODE_VERSIONS[identity]
    digests = {row.label: row.sha256 for row in CODE_TABLE if identity in row.identities}
    if version != 1:
        digests[VERSION_KEY] = str(version)
    return digests
