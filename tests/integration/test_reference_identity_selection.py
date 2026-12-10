#!/usr/bin/env python3
"""
The reference-identity gate's model selection (``REFERENCE_IDENTITY_MODELS``).

``tests/manual/test_reference_identity.py`` runs the legs of the models the variable selects, or all
twelve legs when it is unset. These tests load the gate's module from its path and check, without
a build, a worktree or the real data: the parsing of the value and its refusals; the legs, stages,
build pairs and input checks a selection gives, and those of no selection; that ``main()`` refuses
a bad value before taking the worktree lock, with a ``REFUSED:`` line, and names a selection that
excludes a leg in the closing line; the selection's record in the log and in ``evidence.json``;
that an unselected leg has no stage and so no marker; and the verdict function.
Every collaborator that would touch git, a worktree, a build or the main tree's ``archive/`` is
stubbed, and the variable is passed explicitly or cleared from the environment, because
``make tests`` inherits the caller's.

Run with: python3 tests/integration/test_reference_identity_selection.py
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from framework import load_module_from_path, parity_gate, run_test_suite  # noqa: E402

GATE_PATH = Path(__file__).resolve().parents[1] / "manual" / "test_reference_identity.py"
VARIABLE = "REFERENCE_IDENTITY_MODELS"
ACCEPTED = ("halos-only", "sage16", "sage26")

#: The base gate's twelve legs, in its order (model, then layout, then scheme), written out by hand.
ALL_LEGS = (
    "halos_only__vertical__fixed",
    "halos_only__vertical__dynamic",
    "halos_only__horizontal__fixed",
    "halos_only__horizontal__dynamic",
    "sage16__vertical__fixed",
    "sage16__vertical__dynamic",
    "sage16__horizontal__fixed",
    "sage16__horizontal__dynamic",
    "sage26__vertical__fixed",
    "sage26__vertical__dynamic",
    "sage26__horizontal__fixed",
    "sage26__horizontal__dynamic",
)
SELECTED_LEGS = ALL_LEGS[:8]  # halos-only and sage16
UNSELECTED_LEGS = ALL_LEGS[8:]  # sage26
RUN_WIDE_STAGES = ("test_reference_commit_resolution", "test_builds_name_their_commits")
VERDICT_STAGE = "test_verdicts"
SAGE26_RUN_FILE = "models/sage26/input/sage26_mini-millennium.yaml"
REFERENCE = "a" * 40
HEAD = "b" * 40


GATE = load_module_from_path(GATE_PATH, "reference_identity_selection_gate")


@contextlib.contextmanager
def _environment(**values):
    """``os.environ`` with ``REFERENCE_IDENTITY_MODELS`` cleared and ``values`` set (a value of
    None leaves its variable unset), restored after."""
    with mock.patch.dict(os.environ):
        os.environ.pop(VARIABLE, None)
        os.environ.update({name: value for name, value in values.items() if value is not None})
        yield


def _gate(value):
    """A gate object for the raw value ``value`` (``None`` for unset), as ``main()`` builds it."""
    return GATE.ReferenceIdentity(GATE.parse_model_selection(value), value)


def _refusal(value) -> str:
    """The refusal message for ``value``; fails when it is accepted."""
    try:
        selected = GATE.parse_model_selection(value)
    except GATE.SelectionError as error:
        return str(error)
    raise AssertionError(f"{value!r} was accepted, selecting {selected}")


def _fake_git(missing: set[str], queried: list[str]):
    """A ``git`` stub answering ``cat-file -e <commit>:<path>``: absent exactly for ``missing``."""

    def git(*args, check=True, cwd=None):
        assert args[:2] == ("cat-file", "-e"), f"unexpected git call {args}"
        queried.append(args[2])
        return subprocess.CompletedProcess(["git", *args], 1 if args[2] in missing else 0, "", "")

    return git


def _stubbed_build(gate, root: Path) -> list[str]:
    """Run ``gate.build()`` with git, the worktree helpers, the build and the archive stubbed.

    Returns each build pair's key in the order built. Nothing touches a worktree, git or the main
    tree's ``archive/``.
    """
    built = []

    def scratch(*parts):
        path = root.joinpath(*parts)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def no_git(*args, **kwargs):
        raise AssertionError(f"the build stage called git {args}")

    gate.commits = {"reference": REFERENCE, "head": HEAD}
    gate.root = root
    with contextlib.ExitStack() as stack:
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        stack.enter_context(mock.patch.object(gate, "scratch", scratch))
        stack.enter_context(
            mock.patch.multiple(
                GATE,
                git=no_git,
                cached_worktree=lambda commit, model, simulation, **_: root / f"r__{model}",
                head_worktree=lambda commit, model, simulation, **_: root / f"h__{model}",
                build_pair=lambda worktree, model, simulation, env, logs, key, timeout: built.append(
                    key
                ),
                assert_untracked_free=lambda worktree: None,
                assert_build_flags=lambda worktree, flags: {},
                point_output_at=lambda worktree, output_root: None,
                worktree_env=lambda worktree, model, simulation: {},
            )
        )
        gate.build()
    return built


def _expected_pairs(models) -> list[str]:
    return [
        f"{tree}__{model}__{simulation}"
        for tree in ("reference", "head")
        for model in models
        for simulation in ("mini-millennium", "mini-millennium-horizontal")
    ]


# ---------------------------------------------------------------------------
# Parsing the value
# ---------------------------------------------------------------------------


def test_unset_empty_or_blank_selects_every_model():
    for value in (None, "", " ", "\t", " \t "):
        selected = GATE.parse_model_selection(value)
        assert selected == ACCEPTED, f"{value!r} selected {selected}"


def test_names_select_their_models_in_gate_order():
    for value in ("halos-only,sage16", "sage16,halos-only", " sage16 ,\thalos-only "):
        selected = GATE.parse_model_selection(value)
        assert selected == ("halos-only", "sage16"), f"{value!r} selected {selected}"
    for value in ("sage26,sage16,halos-only", "halos-only,sage16,sage26"):
        assert GATE.parse_model_selection(value) == ACCEPTED, value
    assert GATE.parse_model_selection("sage26") == ("sage26",)


def test_unknown_repeated_or_empty_names_are_refused():
    refused = (
        "sage-16",
        "SAGE16",
        "sage16,sage16",
        ",",
        "sage16,",
        ",sage16",
        "sage16, ",
        "sage16\n",
        "\n",
        "sage26,unknown",
    )
    for value in refused:
        message = _refusal(value)
        assert VARIABLE in message, message
        assert repr(value) in message, f"{value!r} not named in: {message}"
        for name in ACCEPTED:
            assert name in message, f"accepted name {name} not named in: {message}"


# ---------------------------------------------------------------------------
# Wiring: legs, stages, builds and input checks, with and without a selection
# ---------------------------------------------------------------------------


#: Each selection the gate wiring is checked for: (value, the legs it runs, the closing line's
#: target as ``main()`` names it).
SELECTIONS = (
    (
        "sage16,halos-only",
        SELECTED_LEGS,
        "tests-reference-identity [models: halos-only, sage16; 8 of 12 legs]",
    ),
    (" sage16 ", ALL_LEGS[4:8], "tests-reference-identity [models: sage16; 4 of 12 legs]"),
    ("sage26", UNSELECTED_LEGS, "tests-reference-identity [models: sage26; 4 of 12 legs]"),
    (None, ALL_LEGS, "tests-reference-identity"),
    ("sage26,sage16,halos-only", ALL_LEGS, "tests-reference-identity"),
)


def test_a_selection_gives_its_legs_stages_and_closing_target_only():
    """Each selection gives its legs, and so its stages (the run-wide ones, one per leg, the
    verdict), both from the gate object and as ``main()`` hands them to the gate runner, and the
    closing line's target."""
    for value, legs, target in SELECTIONS:
        with _environment():
            gate = _gate(value)
        assert tuple(leg.name for leg in gate.legs) == legs, (
            value,
            [leg.name for leg in gate.legs],
        )
        expected = [*RUN_WIDE_STAGES, *(f"test_leg_{name}" for name in legs), VERDICT_STAGE]
        names = [stage.__name__ for stage in gate.stages()]
        assert names == expected, f"{value!r}: {names}"
        status, stderr, entered, ran, targets = _drive_main(value)
        assert (status, stderr, entered) == (0, "", [True]), (value, status, stderr, entered)
        assert ran == [expected] and targets == [target], f"{value!r}: {ran}, {targets}"


def test_a_selection_gives_its_build_pairs_only():
    """The legs' build pairs are those of the selected models, both packages each."""
    for value, models in (("sage16,halos-only", ("halos-only", "sage16")), (None, ACCEPTED)):
        with tempfile.TemporaryDirectory() as directory, _environment():
            built = _stubbed_build(_gate(value), Path(directory))
        assert built == _expected_pairs(models), f"{value!r}: {built}"


def test_no_selection_checks_the_paths_of_every_model():
    """With no selection the gate queries every model's three committed paths at both commits
    (34 in all: the legs' run files, each model's properties, each package's info)."""
    with _environment():
        gate = _gate(os.environ.get(VARIABLE))
    assert gate.selection_value is None
    assert tuple(leg.name for leg in GATE.LEGS) == ALL_LEGS
    queried = []
    with mock.patch.object(GATE, "git", _fake_git(set(), queried)):
        gate.check_selected_paths(REFERENCE, HEAD)
    paths = [
        f"models/{model}/input/{model}_{simulation}.yaml"
        for model in ACCEPTED
        for simulation in ("mini-millennium", "mini-millennium-horizontal")
        for _ in ("fixed", "dynamic")
    ]
    paths += [f"models/{model}/model_properties.yaml" for model in ACCEPTED]
    paths += [
        "simulations/mini-millennium/simulation_info.yaml",
        "simulations/mini-millennium-horizontal/simulation_info.yaml",
    ]
    expected = [f"{commit}:{path}" for commit in (REFERENCE, HEAD) for path in paths]
    assert len(expected) == 34 and queried == expected, queried


def test_an_unselected_package_need_not_exist_at_either_commit():
    queried = []
    gate = _gate("halos-only,sage16")
    with mock.patch.object(GATE, "git", _fake_git({f"{REFERENCE}:{SAGE26_RUN_FILE}"}, queried)):
        gate.check_selected_paths(REFERENCE, HEAD)
    assert not [spec for spec in queried if "sage26" in spec], queried
    for model in ("halos-only", "sage16"):
        for commit in (REFERENCE, HEAD):
            assert f"{commit}:models/{model}/model_properties.yaml" in queried, queried
    for simulation in ("mini-millennium", "mini-millennium-horizontal"):
        assert f"{REFERENCE}:simulations/{simulation}/simulation_info.yaml" in queried, queried


def test_a_selected_package_absent_at_one_commit_is_refused():
    for value in ("sage26", None, "halos-only,sage26"):
        queried = []
        gate = _gate(value)
        missing = {f"{REFERENCE}:{SAGE26_RUN_FILE}"}
        with mock.patch.object(GATE, "git", _fake_git(missing, queried)):
            try:
                gate.check_selected_paths(REFERENCE, HEAD)
            except AssertionError as error:
                assert SAGE26_RUN_FILE in str(error), str(error)
            else:
                raise AssertionError(f"{value!r}: the absent sage26 run file was not refused")


# ---------------------------------------------------------------------------
# main(): a refused value never reaches the lock
# ---------------------------------------------------------------------------


def _drive_main(value):
    """``main()`` with the variable set to ``value`` (None: unset), the lock and the gate runner
    stubbed: (status, standard error, lock entries, the stage names given to the runner, the
    targets given to it)."""
    entered, ran, targets = [], [], []

    @contextlib.contextmanager
    def lock():
        entered.append(True)
        yield

    def run(stages, title, log_path, target):
        ran.append([stage.__name__ for stage in stages])
        targets.append(target)
        return 0

    stderr = io.StringIO()
    with _environment(**{VARIABLE: value}), contextlib.redirect_stderr(stderr):
        with mock.patch.multiple(GATE, worktree_root_lock=lock, run_manual_gate=run):
            status = GATE.main()
    return status, stderr.getvalue(), entered, ran, targets


def test_main_refuses_a_bad_value_before_the_lock():
    """A refused value exits 2 with the reason and then one fixed ``REFUSED:`` line naming the
    variable and the value, before the lock is taken or any stage or log is opened."""
    for value in ("SAGE16", "sage16,", "sage16\n"):
        status, stderr, entered, ran, _ = _drive_main(value)
        assert status == 2, f"{value!r}: main() returned {status}"
        assert not entered, f"{value!r}: the worktree lock was taken"
        assert not ran, f"{value!r}: the gate's stages were run (and its log opened)"
        reason, refused = stderr.strip().splitlines()
        assert VARIABLE in reason and repr(value) in reason, reason
        assert all(name in reason for name in ACCEPTED), reason
        assert refused == GATE.refusal_line(value), refused
        assert refused.startswith("REFUSED: tests-reference-identity"), refused
        assert f"{VARIABLE}={value!r}" in refused, refused


def test_the_closing_line_names_the_selection_only_when_it_excludes_a_leg():
    """The runner's closing line is ``PASS: <target> (log: ...)``, with the selection in the
    target when a leg is excluded and byte-identical to the unqualified line when none is."""
    for value, legs, target in SELECTIONS:
        with tempfile.TemporaryDirectory() as directory:
            log_path = Path(directory) / "gate.log"
            console = io.StringIO()
            with contextlib.redirect_stdout(console):
                parity_gate.run_manual_gate([lambda: None], "Controls", log_path, target)
        closing = console.getvalue().splitlines()[-1]
        assert closing == f"PASS: {target} (log: {log_path})", f"{value!r}: {closing}"
        assert ("[" in closing) == (len(legs) < len(ALL_LEGS)), closing


# ---------------------------------------------------------------------------
# Recording the selection
# ---------------------------------------------------------------------------


def _resolve(value, outcome, archive: Path):
    """Drive ``resolve()`` with ``resolve_reference`` stubbed to ``outcome``.

    Returns the gate, the log text, the legs whose run file was read, the error raised (if any) and
    each ``(value, checks)`` pair ``resolve()`` gave ``resolve_reference``.
    """
    gate = _gate(value)
    read = []
    given = []

    def resolve_reference(requested, checks):
        given.append((requested, checks))
        return outcome(requested, checks)

    def committed_run_file(leg, reference, head):
        read.append(leg.name)
        return "output:\n  output_directory: output/somewhere\n"

    def no_git(*args, **kwargs):
        raise AssertionError(f"resolve() called git {args}")

    stdout = io.StringIO()
    error = None
    with _environment(REFERENCE_COMMIT=REFERENCE), contextlib.redirect_stdout(stdout):
        with mock.patch.multiple(
            GATE,
            ARCHIVE_ROOT=archive,
            resolve_reference=resolve_reference,
            runtime_tree_differences=lambda: [],
            committed_run_file=committed_run_file,
            git=no_git,
        ):
            try:
                gate.resolve()
            except AssertionError as raised:
                error = raised
    return gate, stdout.getvalue(), read, error, given


def _fails_to_resolve(value, checks):
    raise AssertionError("reference 'x' is not a commit in this repository")


def _resolves(value, checks):
    return REFERENCE, HEAD


def test_a_failed_resolution_still_logs_the_selection():
    cases = (
        (" sage16 ", f"{VARIABLE}: ' sage16 '; models selected: sage16"),
        (None, f"{VARIABLE}: unset; models selected: halos-only, sage16, sage26"),
    )
    for value, line in cases:
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "archive"
            gate, text, read, error, given = _resolve(value, _fails_to_resolve, archive)
            assert error is not None, "resolve() did not fail"
            assert given == [(REFERENCE, (gate.check_selected_paths,))], given
            assert line in text, f"{line!r} not in log: {text!r}"
            assert not archive.exists(), "an archive was written before the reference resolved"
            assert not read, read


def test_a_resolved_run_records_the_selection_and_reads_selected_run_files():
    cases = (
        (" sage16 ", {"value": " sage16 ", "models": ["sage16"]}, ALL_LEGS[4:8]),
        (None, {"value": None, "models": list(ACCEPTED)}, ALL_LEGS),
    )
    for value, selection, legs in cases:
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "archive"
            gate, _, read, error, given = _resolve(value, _resolves, archive)
            assert error is None, error
            # The input check resolve_reference runs is this gate's, bound to its selection.
            assert given == [(REFERENCE, (gate.check_selected_paths,))], given
            assert gate.evidence["selection"] == selection, gate.evidence["selection"]
            assert tuple(read) == legs, read
            saved = json.loads((gate.root / "evidence.json").read_text())
            assert saved["selection"] == selection, saved
            assert gate.root.parent == archive, gate.root


# ---------------------------------------------------------------------------
# Markers: an unselected leg has no stage
# ---------------------------------------------------------------------------


def test_an_unselected_leg_emits_no_marker():
    gate = _gate("halos-only,sage16")

    def leg(chosen):
        gate.verdicts[chosen.name] = "PASS"

    stdout = io.StringIO()
    with contextlib.ExitStack() as stack:
        stack.enter_context(contextlib.redirect_stdout(stdout))
        stack.enter_context(mock.patch.object(gate, "resolve", lambda: None))
        stack.enter_context(mock.patch.object(gate, "build", lambda: None))
        stack.enter_context(mock.patch.object(gate, "leg", leg))
        status = run_test_suite(gate.stages(), "stubbed reference identity")
    text = stdout.getvalue()
    markers = [line for line in text.splitlines() if line.startswith("MIMIC_RESULT:")]
    assert status == 0, text
    assert len(markers) == 2 + 8 + 1, markers
    assert all(line.startswith("MIMIC_RESULT: PASS") for line in markers), markers
    assert not [line for line in markers if "sage26" in line], markers
    assert "8 of 12 legs passed, 4 not selected; evidence:" in text, text
    for name in UNSELECTED_LEGS:
        assert f"  {name}: not selected" in text, text


# ---------------------------------------------------------------------------
# The verdict function
# ---------------------------------------------------------------------------


def test_selected_passes_pass_the_gate_and_unselected_legs_read_not_selected():
    models = ("halos-only", "sage16")
    reported, passed, line = GATE.leg_verdicts(models, {name: "PASS" for name in SELECTED_LEGS})
    assert passed and line == "8 of 12 legs passed, 4 not selected", (passed, line)
    assert list(reported) == list(ALL_LEGS), list(reported)
    assert all(reported[name] == "PASS" for name in SELECTED_LEGS), reported
    assert all(reported[name] == "not selected" for name in UNSELECTED_LEGS), reported
    reported, passed, line = GATE.leg_verdicts(ACCEPTED, {name: "PASS" for name in ALL_LEGS})
    assert passed and line == "all 12 legs passed", (passed, line)
    assert all(verdict == "PASS" for verdict in reported.values()), reported


def test_failure_messages_count_selected_legs_and_name_extra_entries():
    models = ("halos-only", "sage16")
    verdicts = {name: "PASS" for name in SELECTED_LEGS}
    verdicts[SELECTED_LEGS[0]] = "FAIL: differs"
    verdicts[UNSELECTED_LEGS[0]] = "PASS"
    _, passed, message = GATE.leg_verdicts(models, verdicts)
    assert not passed
    assert message.startswith(f"1 of 8 selected legs did not pass: ['{SELECTED_LEGS[0]}']"), message
    assert UNSELECTED_LEGS[0] in message, message

    verdicts = {name: "PASS" for name in SELECTED_LEGS}
    verdicts["not_a_leg"] = "PASS"
    _, passed, message = GATE.leg_verdicts(models, verdicts)
    assert not passed
    assert message == "unexpected entries for unselected or unknown legs: ['not_a_leg']", message

    verdicts = {name: "PASS" for name in ALL_LEGS}
    verdicts[ALL_LEGS[11]] = "FAIL: differs"
    _, passed, message = GATE.leg_verdicts(ACCEPTED, verdicts)
    assert not passed and message == f"1 of 12 legs did not pass: ['{ALL_LEGS[11]}']", message


def test_an_empty_selection_fails_the_gate():
    """No selected leg is not a pass, whatever the verdicts hold."""
    for verdicts in ({}, {"halos_only__vertical__fixed": "PASS"}):
        reported, passed, message = GATE.leg_verdicts((), verdicts)
        assert not passed, f"an empty selection passed with {verdicts}"
        assert set(reported.values()) == {"not selected"}, reported
        assert message.startswith("no leg is selected"), message


def test_incomplete_or_misreported_verdicts_fail_the_gate():
    models = ("halos-only", "sage16")
    target = SELECTED_LEGS[3]
    cases = {
        "selected leg did not run": ({target: "did not run"}, "did not run"),
        "selected leg absent": ({target: None}, "did not run"),
        "selected leg failed": ({target: "FAIL: differs"}, "FAIL: differs"),
        "selected leg not selected": ({target: "not selected"}, "did not run"),
    }
    for case, (change, reported_as) in cases.items():
        verdicts = {name: "PASS" for name in SELECTED_LEGS}
        for name, verdict in change.items():
            if verdict is None:
                del verdicts[name]
            else:
                verdicts[name] = verdict
        reported, passed, message = GATE.leg_verdicts(models, verdicts)
        assert not passed, f"{case}: the gate passed"
        assert reported[target] == reported_as, f"{case}: reported {reported[target]!r}"
        assert target in message and "1 of 8 selected legs did not pass" in message, message
    verdicts = {name: "PASS" for name in SELECTED_LEGS}
    verdicts[UNSELECTED_LEGS[2]] = "PASS"
    reported, passed, message = GATE.leg_verdicts(models, verdicts)
    assert not passed, "an unselected leg's PASS let the gate pass"
    assert reported[UNSELECTED_LEGS[2]] == "not selected", reported
    assert UNSELECTED_LEGS[2] in message, message


if __name__ == "__main__":
    sys.exit(
        run_test_suite(
            [
                test_unset_empty_or_blank_selects_every_model,
                test_names_select_their_models_in_gate_order,
                test_unknown_repeated_or_empty_names_are_refused,
                test_a_selection_gives_its_legs_stages_and_closing_target_only,
                test_a_selection_gives_its_build_pairs_only,
                test_no_selection_checks_the_paths_of_every_model,
                test_an_unselected_package_need_not_exist_at_either_commit,
                test_a_selected_package_absent_at_one_commit_is_refused,
                test_main_refuses_a_bad_value_before_the_lock,
                test_the_closing_line_names_the_selection_only_when_it_excludes_a_leg,
                test_a_failed_resolution_still_logs_the_selection,
                test_a_resolved_run_records_the_selection_and_reads_selected_run_files,
                test_an_unselected_leg_emits_no_marker,
                test_selected_passes_pass_the_gate_and_unselected_legs_read_not_selected,
                test_failure_messages_count_selected_legs_and_name_extra_entries,
                test_an_empty_selection_fails_the_gate,
                test_incomplete_or_misreported_verdicts_fail_the_gate,
            ],
            "Reference-identity model selection (test_reference_identity_selection.py)",
        )
    )
