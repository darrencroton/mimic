#!/usr/bin/env python3
"""Run the comparator on one control and check the outcome against its expect.json.

Usage: ``run_control.py CONTROL_DIR``. The comparator named in ``expect.json`` is run
with the same Python interpreter, writing ``report.json``, ``outliers.csv``,
``stdout.txt`` and ``stderr.txt`` into CONTROL_DIR (none of which may exist yet). The
script prints the control's expected and actual verdict and exit status and each fact
its criterion names, and exits 0 when every expectation is met, 1 otherwise.

Command line (all under ``args``): ``reference``, ``reference_sha256``, ``candidate``,
``partitions`` and ``snapshots`` (None for the default), and, for a control of the
command line alone, ``json`` and ``outliers`` (the paths passed as ``--json`` and
``--outliers``, instead of CONTROL_DIR's ``report.json`` and ``outliers.csv``) and
``basename`` (passed as ``--basename``).

Expectation keys (all under ``expect``):

- ``verdict``: ``pass``, ``fail``, ``error`` or ``usage``; ``exit``: the exit status (both
  required); ``printed``: the exact last line of standard output.
- ``t1_eligible``: the JSON's ``t1_eligible``.
- ``failures``: the exact list of failed thresholds (compared as a multiset).
- ``error_contains``: a fragment of the JSON's ``error`` message, or ``error_matches``: a
  regular expression the whole message must match (``re.fullmatch``). A fragment that does
  not itself start ``internal failure: `` is not met by a message that does: the comparator
  writes that prefix only on its catch-all for an unexpected exception, so the control's
  stopping rule must be the comparator's own error, not an exception carrying its text.
  An ``error`` must also
  have no ``snapshot_tables`` or ``failures`` in its JSON and leave no outliers CSV.
- ``json_written``: false for an ``error`` that cannot write its JSON (the README's
  reading 10): nothing may then exist at ``--json``, the verdict is read from the last
  line printed, which must start ``verdict: error: ``, and ``error_contains`` or
  ``error_matches`` applies to the message on that line.
- ``usage`` (the verdict): the comparator rejects the command line before it runs:
  the exit status ``exit``, nothing on standard output, the last line of standard error
  exactly ``usage_line`` (argparse's diagnostic, ``compare_sage26.py: error: <message>``,
  the program name included), and no file written at ``--json`` or ``--outliers``.
- An ``error`` whose JSON is written prints, as its last line, ``verdict: error: `` and
  the same message as the JSON's ``error``.
- For an ``error`` or ``usage``, a path given as ``--json`` or ``--outliers`` that held a
  file before the run must be named in ``unchanged``; one that held none must hold none
  after the run.
- ``absent``: paths at which nothing may exist after the run.
- ``unchanged``: ``{path, sha256}``, files whose SHA-256 after the run must be the one
  stated (the control's construction wrote them).
- ``no_temporaries``: true when no temporary file ``.<name>.<random>.tmp`` may be left
  beside ``--json`` or ``--outliers`` (the README's *Outputs*: each output is written to
  such a file and renamed into place, and an ``error`` removes them). A directory that
  cannot be listed misses, unless it does not exist and ``absent`` names it.
- ``tables``: the control's own expected per-snapshot values (``control_lib.evaluate``'s
  counts, fractions and gate outcomes, and the difference statistics a control states
  from the values it plants): every one must equal the comparator's, and the compared
  datasets must be the same. A value that is an object is compared key by key; an object
  ``{"approximately": x, "tolerance": t}`` is met by a number within t of x.
- ``facts``: ``{label, path, equals | at_least, of?}``, printed one per line.
- ``groups``: ``{label, items: [{path, equals}]}``, printed as one line each.
- ``outlier_rows``: ``{"Snap <N>: <dataset>": rows}``, the exact number of rows the
  outliers CSV holds for each snapshot and dataset; the CSV must hold no other row.
- ``outlier_indices``: ``{"Snap <N>: <dataset>": {"<index>": rows}}``, for each snapshot
  and dataset named, the exact number of the CSV's rows carrying each value of its
  ``index`` column (empty for a scalar property, the bin k for a history array).
- ``outlier_csv``: ``{header, rows}``, the outliers CSV's exact contents: its header and
  every row, in order, each a list of the cells' text. A difference is reported by its
  row (counted from 1 after the header) and column.
- ``outlier_csv_rows``: ``{header, rows: [{row, cells}]}``, the CSV's exact header and
  the exact cells of the rows named (counted from 1 after the header).
- ``printed_table``: ``[[snapshot, N_ref, N_cand, M, "pass" | "fail", [failed
  thresholds]], ...]``, the per-snapshot table printed before the verdict line: a header
  line naming N_ref, N_cand and M, then exactly one line per row, in order, whose
  whitespace-separated fields are the row's first five values and whose remainder is its
  failed thresholds separated by ", ".
- ``never_gated``: datasets that no threshold may name and that no snapshot table may
  hold under ``properties`` (the checked datasets: never compared, never gated).
- ``notes``: lines printed as they are.

A ``path`` is a list of JSON keys; ``snap=<N>`` selects the snapshot table of snapshot N
and ``threshold=<name>`` the threshold of that name.
"""

import csv
import hashlib
import json
import os
import re
import subprocess
import sys
from collections import Counter

OUTPUTS = ("report.json", "outliers.csv", "stdout.txt", "stderr.txt")

#: The start of the last line an ``error`` prints.
ERROR_LINE = "verdict: error: "

#: The start of the message the comparator writes for an unexpected exception.
INTERNAL_FAILURE = "internal failure: "


class Missing(Exception):
    pass


def resolve(doc, path):
    node = doc
    for key in path:
        if isinstance(key, str) and key.startswith("snap="):
            hits = [t for t in node if t.get("snapshot") == int(key[5:])]
        elif isinstance(key, str) and key.startswith("threshold="):
            hits = [t for t in node if t.get("name") == key[10:]]
        elif isinstance(node, dict) and key in node:
            node = node[key]
            continue
        else:
            raise Missing("/".join(str(k) for k in path))
        if len(hits) != 1:
            raise Missing("/".join(str(k) for k in path))
        node = hits[0]
    return node


def same(expected, actual):
    """Equality for JSON values; a boolean equals only a boolean (``True != 1`` here)."""
    if isinstance(expected, bool) or isinstance(actual, bool):
        return isinstance(expected, bool) and isinstance(actual, bool) and expected == actual
    return expected == actual


def is_approximate(expected):
    """True for an expected value ``{"approximately": x, "tolerance": t}``."""
    return isinstance(expected, dict) and set(expected) == {"approximately", "tolerance"}


def agrees(expected, actual):
    """``same``, except that an approximate expected value is met by a number within its
    tolerance (never by a boolean, a string or null)."""
    if is_approximate(expected):
        number = isinstance(actual, (int, float)) and not isinstance(actual, bool)
        return number and abs(actual - expected["approximately"]) <= expected["tolerance"]
    return same(expected, actual)


def flatten(label, expected, actual):
    """``(label, expected, actual)`` for each leaf of ``expected``: an object (other than
    an approximate value) is followed key by key, a key absent from ``actual`` being
    ``<absent>``."""
    if isinstance(expected, dict) and not is_approximate(expected):
        out = []
        for key, value in expected.items():
            got = actual.get(key, "<absent>") if isinstance(actual, dict) else "<absent>"
            out.extend(flatten("%s/%s" % (label, key), value, got))
        return out
    return [(label, expected, actual)]


def read_csv(path):
    """The CSV at ``path`` as ``(header, rows)`` of cell texts, or None if unreadable."""
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            lines = list(csv.reader(fh))
    except OSError:
        return None
    return (lines[0] if lines else None), lines[1:]


class Checker:
    def __init__(self):
        self.missed = []

    def line(self, ok, text):
        print("   [%s] %s" % ("ok" if ok else "MISSED", text))
        if not ok:
            self.missed.append(text)

    def fact(self, doc, f):
        try:
            actual = resolve(doc, f["path"])
        except Missing as exc:
            self.line(False, "%s: absent from the JSON (%s)" % (f["label"], exc))
            return
        if "at_least" in f:
            ok = isinstance(actual, int) and actual >= f["at_least"]
            want = ">= %s" % f["at_least"]
        else:
            ok = same(f["equals"], actual)
            want = json.dumps(f["equals"])
        shown = json.dumps(actual)
        if "of" in f and isinstance(actual, int) and f["of"]:
            shown = "%d/%d (%.6f)" % (actual, f["of"], actual / f["of"])
        self.line(ok, "%s: expected %s, actual %s" % (f["label"], want, shown))

    def group(self, doc, g):
        bad = []
        for item in g["items"]:
            try:
                actual = resolve(doc, item["path"])
            except Missing:
                actual = "<absent>"
            if not same(item["equals"], actual):
                bad.append(
                    "%s = %s (expected %s)" % ("/".join(item["path"]), actual, item["equals"])
                )
        n = len(g["items"])
        self.line(not bad and n > 0, "%s: %d of %d hold" % (g["label"], n - len(bad), n))
        for b in bad[:10]:
            print("          " + b)

    def outlier_rows(self, path, expected):
        """The outliers CSV's rows, counted per snapshot and dataset, against ``expected``."""
        try:
            with open(path, newline="", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
        except OSError as exc:
            self.line(False, "outliers CSV rows: cannot read %s (%s)" % (path, exc))
            return
        got = Counter("Snap %s: %s" % (row["snapshot"], row["property"]) for row in rows)
        self.line(
            got == Counter(expected),
            "outliers CSV rows: expected %s, actual %s" % (dict(expected), dict(got)),
        )

    def outlier_indices(self, path, expected):
        """The CSV's ``index`` values, counted per named snapshot and dataset."""
        try:
            with open(path, newline="", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
        except OSError as exc:
            self.line(False, "outliers CSV index column: cannot read %s (%s)" % (path, exc))
            return
        for key, want in expected.items():
            got = Counter(
                row.get("index", "<no index column>")
                for row in rows
                if "Snap %s: %s" % (row["snapshot"], row["property"]) == key
            )
            self.line(
                got == Counter(want),
                "outliers CSV index column, %s: expected %s, actual %s" % (key, want, dict(got)),
            )

    def _row_differences(self, row_number, header, want, got):
        """The cells of one CSV row that differ, by column name."""
        if len(got) != len(want):
            return ["row %d: %d cells, expected %d" % (row_number, len(got), len(want))]
        return [
            "row %d, column %s: expected %r, actual %r"
            % (row_number, header[c] if c < len(header) else c, want[c], got[c])
            for c in range(len(want))
            if want[c] != got[c]
        ]

    def outlier_csv(self, path, expected):
        """The outliers CSV equals ``expected``'s header and rows exactly, in order."""
        read = read_csv(path)
        if read is None:
            self.line(False, "outliers CSV contents: cannot read %s" % path)
            return
        header, rows = read
        want_header, want_rows = expected["header"], expected["rows"]
        bad = []
        if header != want_header:
            bad.append("header: expected %s, actual %s" % (want_header, header))
        if len(rows) != len(want_rows):
            bad.append("%d rows, expected %d" % (len(rows), len(want_rows)))
        # A row count that differs is reported above; the rows both hold are compared.
        for n, (want, got) in enumerate(zip(want_rows, rows, strict=False), start=1):
            bad.extend(self._row_differences(n, want_header, want, got))
        self.line(
            not bad,
            "outliers CSV contents: header and %d rows, every cell as constructed (%d differences)"
            % (len(want_rows), len(bad)),
        )
        for b in bad[:10]:
            print("          " + b)

    def outlier_csv_rows(self, path, expected):
        """The outliers CSV's header and the named rows equal ``expected`` exactly."""
        read = read_csv(path)
        if read is None:
            self.line(False, "outliers CSV pinned rows: cannot read %s" % path)
            return
        header, rows = read
        want_header = expected["header"]
        bad = []
        if header != want_header:
            bad.append("header: expected %s, actual %s" % (want_header, header))
        for pin in expected["rows"]:
            n = pin["row"]
            if not 1 <= n <= len(rows):
                bad.append("row %d: absent (the CSV has %d rows)" % (n, len(rows)))
                continue
            bad.extend(self._row_differences(n, want_header, pin["cells"], rows[n - 1]))
        self.line(
            not bad,
            "outliers CSV pinned rows %s: header and cells as constructed (%d differences)"
            % ([pin["row"] for pin in expected["rows"]], len(bad)),
        )
        for b in bad[:10]:
            print("          " + b)

    def printed_table(self, lines, expected):
        """The per-snapshot table printed before the verdict line, line by line."""
        table = lines[:-1]
        bad = []
        if not table or not {"N_ref", "N_cand", "M"} <= set(table[0].split()):
            bad.append("no header line naming N_ref, N_cand and M before the rows")
        body = table[1:]
        if len(body) != len(expected):
            bad.append("%d table lines, expected %d" % (len(body), len(expected)))
        # A line count that differs is reported above; the lines both hold are compared.
        for n, (want, line) in enumerate(zip(expected, body, strict=False), start=1):
            fields = line.split(None, 5)
            got = [int(f) if f.lstrip("-").isdigit() else f for f in fields[:5]]
            got.append(fields[5].split(", ") if len(fields) > 5 else [])
            if got != want:
                bad.append("line %d: expected %s, actual %r" % (n, want, line))
        self.line(
            not bad,
            "printed per-snapshot table: %d lines as constructed (%d differences)"
            % (len(expected), len(bad)),
        )
        for b in bad[:10]:
            print("          " + b)

    def never_gated(self, doc, datasets):
        """No threshold names any of ``datasets`` and no table compares one of them."""
        named = []
        for t in doc.get("snapshot_tables", []):
            for threshold in t.get("thresholds", []):
                if set(threshold["name"].split(":")) & set(datasets):
                    named.append("Snap %d threshold %s" % (t["snapshot"], threshold["name"]))
            for ds in sorted(set(t.get("properties", {})) & set(datasets)):
                named.append("Snap %d property %s" % (t["snapshot"], ds))
        tables = len(doc.get("snapshot_tables", []))
        self.line(
            tables > 0 and not named,
            "never compared or gated: %s, over %d snapshot tables%s"
            % (", ".join(datasets), tables, (" (named: %s)" % named[:10]) if named else ""),
        )

    def unchanged(self, items):
        """Each file named still has the SHA-256 the control's construction states."""
        for item in items:
            try:
                with open(item["path"], "rb") as fh:
                    actual = hashlib.sha256(fh.read()).hexdigest()
            except OSError as exc:
                actual = "<unreadable: %s>" % exc
            self.line(
                actual == item["sha256"],
                "unchanged: %s (SHA-256 %s, expected %s)" % (item["path"], actual, item["sha256"]),
            )

    def error_message(self, expect, message, label):
        """The ``error`` message against ``error_matches`` (the whole message) or
        ``error_contains`` (a fragment)."""
        if "error_matches" in expect:
            ok = re.fullmatch(expect["error_matches"], message) is not None
            self.line(ok, "%s matches %s: %s" % (label, expect["error_matches"], message))
        else:
            fragment = expect["error_contains"]
            caught_all = message.startswith(INTERNAL_FAILURE) and not fragment.startswith(
                INTERNAL_FAILURE
            )
            self.line(
                fragment in message and not caught_all,
                "%s%s: %s"
                % (
                    label,
                    " (the internal-failure catch-all, not the rule)" if caught_all else "",
                    message,
                ),
            )

    def no_temporaries(self, paths, absent):
        """No ``.<name>.<random>.tmp`` file is left beside any of ``paths``. A directory
        that cannot be listed misses, except one that does not exist and that ``absent``
        names (the control expects it absent, so nothing can be left in it)."""
        expected_absent = {os.path.abspath(p) for p in absent}
        for path in paths:
            directory, name = os.path.split(os.path.abspath(path))
            try:
                entries = os.listdir(directory)
            except FileNotFoundError:
                self.line(
                    directory in expected_absent,
                    "no temporary file left beside %s (its directory, expected absent, "
                    "does not exist)" % path,
                )
                continue
            except OSError as exc:
                self.line(
                    False, "temporary files beside %s: cannot list %s (%s)" % (path, directory, exc)
                )
                continue
            left = sorted(
                e for e in entries if e.startswith("." + name + ".") and e.endswith(".tmp")
            )
            self.line(not left, "no temporary file left beside %s%s" % (path, left or ""))

    def left_alone(self, option, path, held_before, unchanged):
        """An output path of an ``error`` or ``usage`` run: a file it held before the run
        is one ``unchanged`` names, and a path that held none still holds none."""
        if held_before:
            named = any(
                os.path.abspath(item["path"]) == os.path.abspath(path) for item in unchanged
            )
            self.line(
                named, "%s held a file before the run, checked unchanged: %s" % (option, path)
            )
        else:
            self.line(not os.path.lexists(path), "nothing written at %s: %s" % (option, path))

    def tables(self, doc, expected):
        tables = doc.get("snapshot_tables", [])
        got = [t["snapshot"] for t in tables]
        want = [int(s) for s in expected]
        if got != want:
            self.line(False, "compared snapshots %s, expected %s" % (got, want))
            return
        checked, bad, layout = 0, [], []
        for t in tables:
            e = expected[str(t["snapshot"])]
            pairs = [
                ("n_ref", e["n_ref"], t["n_ref"]),
                ("n_cand", e["n_cand"], t["n_cand"]),
                ("matched", e["matched"], t["matched"]),
                (
                    "reference unmatched",
                    e["unmatched_reference"],
                    t["sides"]["reference"]["unmatched"],
                ),
                (
                    "candidate unmatched",
                    e["unmatched_candidate"],
                    t["sides"]["candidate"]["unmatched"],
                ),
            ]
            if set(t["properties"]) != set(e["properties"]):
                layout.append(
                    "Snap %d compared datasets differ: only comparator %s, only control %s"
                    % (
                        t["snapshot"],
                        sorted(set(t["properties"]) - set(e["properties"])),
                        sorted(set(e["properties"]) - set(t["properties"])),
                    )
                )
            for ds, counts in e["properties"].items():
                pairs.extend(flatten(ds, counts, t["properties"].get(ds, {})))
            if set(t["uncompared"]) != set(e["uncompared"]):
                layout.append("Snap %d uncompared datasets differ" % t["snapshot"])
            for ds, summary in e["uncompared"].items():
                pairs.extend(flatten("uncompared " + ds, summary, t["uncompared"].get(ds, {})))
            for what, want_value, actual in pairs:
                checked += 1
                if not agrees(want_value, actual):
                    bad.append(
                        "Snap %d %s: expected %s, actual %s"
                        % (t["snapshot"], what, want_value, actual)
                    )
        self.line(
            not bad,
            "control's own evaluation: %d of %d per-snapshot values agree with the JSON"
            % (checked - len(bad), checked),
        )
        for b in bad[:10]:
            print("          " + b)
        if layout:
            # Dataset-set mismatches are not values, so they are tallied apart from them.
            self.line(False, "compared datasets differ at %d snapshot(s)" % len(layout))
            for b in layout[:10]:
                print("          " + b)


def run_control(control_dir):
    with open(os.path.join(control_dir, "expect.json"), encoding="utf-8") as fh:
        spec = json.load(fh)
    expect, args = spec["expect"], spec["args"]
    paths = {name: os.path.join(control_dir, name) for name in OUTPUTS}
    clash = [p for p in paths.values() if os.path.lexists(p)]
    if clash:
        print("== %s: refusing to run, outputs already exist: %s" % (spec["control"], clash))
        return 1
    json_path = args.get("json") or paths["report.json"]
    outliers_path = args.get("outliers") or paths["outliers.csv"]
    held_before = {p: os.path.lexists(p) for p in (json_path, outliers_path)}
    argv = [
        sys.executable,
        spec["comparator"],
        "--reference",
        args["reference"],
        "--reference-sha256",
        args["reference_sha256"],
        "--candidate",
        args["candidate"],
        "--partitions",
        str(args["partitions"]),
        "--json",
        json_path,
        "--outliers",
        outliers_path,
    ]
    if args.get("snapshots"):
        argv += ["--snapshots", args["snapshots"]]
    if args.get("basename"):
        argv += ["--basename", args["basename"]]
    with open(paths["stdout.txt"], "w") as out, open(paths["stderr.txt"], "w") as err:
        status = subprocess.call(argv, stdout=out, stderr=err)
    with open(paths["stdout.txt"], encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    with open(paths["stderr.txt"], encoding="utf-8") as fh:
        stderr_text = fh.read()
    last = lines[-1] if lines else ""
    json_expected = expect["verdict"] != "usage" and expect.get("json_written", True)
    doc = {}
    if json_expected:
        try:
            with open(json_path, encoding="utf-8") as fh:
                doc = json.load(fh)
        except (OSError, ValueError) as exc:
            doc = {"verdict": "<no JSON: %s>" % exc}

    print("== %s: %s" % (spec["control"], spec["description"]))
    if json_expected:
        verdict = doc.get("verdict")
    elif expect["verdict"] == "usage":
        # A usage error prints nothing on standard output (its message goes to stderr).
        verdict = "usage" if not lines else "<printed %r>" % last
    else:
        verdict = "error" if last.startswith(ERROR_LINE) else "<printed %r>" % last
    want_exit = expect["exit"]
    print(
        "   expected: verdict %s, exit %d | actual: verdict %s, exit %d"
        % (expect["verdict"], want_exit, verdict, status)
    )
    c = Checker()
    c.line(verdict == expect["verdict"] and status == want_exit, "verdict and exit status")
    if "printed" in expect:
        c.line(last == expect["printed"], "last line printed: %r" % last)
    elif expect["verdict"] == "error":
        c.line(last.startswith(ERROR_LINE), "last line printed: %r" % last)
    if "t1_eligible" in expect:
        c.line(
            same(expect["t1_eligible"], doc.get("t1_eligible")),
            "t1_eligible: expected %s, actual %s" % (expect["t1_eligible"], doc.get("t1_eligible")),
        )
    unchanged = expect.get("unchanged", [])
    if expect["verdict"] == "usage":
        diagnostic = stderr_text.strip().splitlines()[-1] if stderr_text.strip() else ""
        c.line(
            diagnostic == expect["usage_line"],
            "argparse's last line on stderr: %r, expected %r" % (diagnostic, expect["usage_line"]),
        )
        c.left_alone("--json", json_path, held_before[json_path], unchanged)
        c.left_alone("--outliers", outliers_path, held_before[outliers_path], unchanged)
    if expect["verdict"] == "error":
        if json_expected:
            c.error_message(expect, doc.get("error") or "", "error message")
            printed = last[len(ERROR_LINE) :] if last.startswith(ERROR_LINE) else None
            c.line(
                printed is not None and printed == doc.get("error"),
                "the printed verdict line's message equals the JSON's error",
            )
            c.line(
                "snapshot_tables" not in doc and "failures" not in doc,
                "no verdict tables in the JSON",
            )
        else:
            message = last[len(ERROR_LINE) :] if last.startswith(ERROR_LINE) else ""
            c.error_message(expect, message, "error message printed")
            c.left_alone("--json", json_path, held_before[json_path], unchanged)
        if held_before[outliers_path]:
            c.left_alone("--outliers", outliers_path, True, unchanged)
        else:
            c.line(not os.path.lexists(outliers_path), "no outliers CSV written")
    for path in expect.get("absent", []):
        c.line(not os.path.lexists(path), "nothing exists at %s" % path)
    if unchanged:
        c.unchanged(unchanged)
    if expect.get("no_temporaries"):
        c.no_temporaries([json_path, outliers_path], expect.get("absent", []))
    if "failures" in expect:
        got = doc.get("failures")
        ok = got is not None and Counter(got) == Counter(expect["failures"])
        c.line(ok, "failed thresholds: expected %s, actual %s" % (expect["failures"], got))
        c.line(os.path.isfile(outliers_path), "outliers CSV written")
    if "outlier_rows" in expect:
        c.outlier_rows(outliers_path, expect["outlier_rows"])
    if "outlier_indices" in expect:
        c.outlier_indices(outliers_path, expect["outlier_indices"])
    if "outlier_csv" in expect:
        c.outlier_csv(outliers_path, expect["outlier_csv"])
    if "outlier_csv_rows" in expect:
        c.outlier_csv_rows(outliers_path, expect["outlier_csv_rows"])
    if "printed_table" in expect:
        c.printed_table(lines, expect["printed_table"])
    for f in expect.get("facts", []):
        c.fact(doc, f)
    for g in expect.get("groups", []):
        c.group(doc, g)
    if "never_gated" in expect:
        c.never_gated(doc, expect["never_gated"])
    if "tables" in expect:
        c.tables(doc, expect["tables"])
    for note in expect.get("notes", []):
        print("   note: %s" % note)
    print("   result: %s" % ("MET" if not c.missed else "MISSED (%d)" % len(c.missed)))
    return 0 if not c.missed else 1


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: run_control.py CONTROL_DIR", file=sys.stderr)
        return 2
    return run_control(argv[0])


if __name__ == "__main__":
    sys.exit(main())
