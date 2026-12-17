#!/bin/sh
# controls.sh - known-good and known-bad controls of apply.sh, the core-alignment set's
# application script.
#
# Run from anywhere inside a checkout of the repository; nothing in that checkout is written:
#
#     sh models/sage26/tools/core-alignment/controls.sh
#
# Every case runs in its own new clone of the commit the checkout's HEAD names, made as the
# set's README makes one: `git clone --shared --no-checkout`, then, before any checkout, a
# sparse checkout that leaves out docs/dev, then a detached checkout of the commit, then a
# scratch branch made with `git checkout -B`. Each case runs that clone's own committed
# apply.sh, so it controls the apply.sh of the commit, not of the checkout's working tree.
# Commits a case makes in its clone use a clone-local identity, with hooks disabled for the
# clone (-c core.hooksPath=/dev/null), and never leave the clone.
#
# Every clone, log and planted file goes under one new directory made with mktemp -d under
# $TMPDIR (or /tmp when TMPDIR is unset), refused if it lies inside a git repository. Its path
# is printed first and it is left in place: nothing is removed (a sparse clone is about 60 MB).
#
# Known-goods: the series applies (exit 0, the digest lines equal to series.sha256) to an index
# whose tree equals the tree that `patch -p1` gives in a second clone; an empty series applies
# nothing. Known-bads: one case per refusal apply.sh makes, each planting one fault, each
# expecting exit 2, that refusal's whole message and the clone as it was before the run. The
# README's Controls section lists every case.
#
# Output: three header lines, then one line per case (`MET`, `MISSED` when apply.sh did not do
# what the case expects, `ERROR` when the case could not be built or judged), then a count.
# Exit status: 0 when every case is met; 1 when any case is missed or in error; 2 when the
# controls cannot start (an argument given, no git, sh or patch, no hash tool, a series of
# fewer than two entries, an unusable temporary directory).

# The cases are functions that run_case calls through "$@".
# shellcheck disable=SC2329

set -u

die() {
  echo "controls.sh: $*" >&2
  exit 2
}

[ "$#" -eq 0 ] || die "takes no arguments"

# These would point git at another repository, index or object store.
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES \
  GIT_COMMON_DIR GIT_CEILING_DIRECTORIES GIT_NAMESPACE GIT_PREFIX

NL='
'

SH=$(command -v sh) || die "sh not found on PATH"
REAL_GIT=$(command -v git) || die "git not found on PATH"
PATCH_TOOL=$(command -v patch) || die "patch not found on PATH"
PATCH_VERSION=$("$PATCH_TOOL" --version 2>&1 | head -n 1)

# The controls' own digest tool: shasum first, where apply.sh tries sha256sum first.
if command -v shasum >/dev/null 2>&1; then
  HASH_TOOL="shasum -a 256"
elif command -v sha256sum >/dev/null 2>&1; then
  HASH_TOOL="sha256sum"
else
  die "neither shasum nor sha256sum is available"
fi

# Print the lower-case hexadecimal SHA-256 of the file $1; status 1 on any failure.
file_sha256() {
  h_out=$($HASH_TOOL "$1") || return 1
  h_digest=${h_out%% *}
  case "$h_digest" in
    *[!0123456789abcdef]*) return 1 ;;
  esac
  [ "${#h_digest}" -eq 64 ] || return 1
  printf '%s\n' "$h_digest"
}

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd -P) || die "cannot locate the script directory"
SRC=$("$REAL_GIT" -C "$SCRIPT_DIR" rev-parse --show-toplevel) ||
  die "not inside a git checkout: $SCRIPT_DIR"
SHA=$("$REAL_GIT" -C "$SRC" rev-parse --verify -q 'HEAD^{commit}') ||
  die "cannot read the commit HEAD names in $SRC"
SET_REL=$("$REAL_GIT" -C "$SCRIPT_DIR" rev-parse --show-prefix) ||
  die "cannot read the set's path in the repository"
SET_REL=${SET_REL%/}
[ -n "$SET_REL" ] || die "the set's directory is the repository root"

# The series as the commit holds it: its non-blank lines, as apply.sh reads them.
SERIES_TEXT=$("$REAL_GIT" -C "$SRC" show "$SHA:$SET_REL/series") ||
  die "cannot read $SET_REL/series at $SHA"
DIGEST_TEXT=$("$REAL_GIT" -C "$SRC" show "$SHA:$SET_REL/series.sha256") ||
  die "cannot read $SET_REL/series.sha256 at $SHA"
ENTRIES=$(printf '%s\n' "$SERIES_TEXT" | awk 'NF')
DLINES=$(printf '%s\n' "$DIGEST_TEXT" | awk 'NF')
N=$(printf '%s\n' "$ENTRIES" | awk 'NF' | wc -l | tr -d ' ')
N_DIGESTS=$(printf '%s\n' "$DLINES" | awk 'NF' | wc -l | tr -d ' ')
[ "$N" -ge 2 ] || die "the cases need a series of at least two entries; it has $N"
[ "$N" -eq "$N_DIGESTS" ] || die "series has $N entries but series.sha256 has $N_DIGESTS lines"

# Print line $2 of the newline-separated list $1.
nth() {
  printf '%s\n' "$1" | awk -v n="$2" 'NR == n'
}

E1=$(nth "$ENTRIES" 1)
E2=$(nth "$ENTRIES" 2)
D1=$(nth "$DLINES" 1)
D2=$(nth "$DLINES" 2)

TMP_BASE=${TMPDIR:-/tmp}
TMP_BASE=${TMP_BASE%/}
[ -d "$TMP_BASE" ] && [ -w "$TMP_BASE" ] ||
  die "the temporary directory $TMP_BASE is not a writable directory; set TMPDIR"
ROOT=$(mktemp -d "$TMP_BASE/alignment-controls.XXXXXX") || die "mktemp -d failed under $TMP_BASE"
ROOT=$(cd "$ROOT" && pwd -P) || die "cannot enter $ROOT"
if "$REAL_GIT" -C "$ROOT" rev-parse --git-dir >/dev/null 2>&1; then
  die "$ROOT lies inside a git repository; set TMPDIR to a directory outside every repository"
fi
# The git shim of the restore-failure case quotes these two paths in single quotes.
case "$ROOT$REAL_GIT" in
  *"'"*) die "a single quote in $ROOT or $REAL_GIT" ;;
esac

echo "controls.sh: commit $SHA"
echo "controls.sh: clones and logs under $ROOT (left in place)"
echo "controls.sh: patch tool $PATCH_TOOL: $PATCH_VERSION"

# --- verdicts --------------------------------------------------------------

N_CASES=0
N_MET=0
CASE=""
VERDICT=""

# Record the case's verdict $1 with detail $2, once: a case's first verdict is its verdict.
verdict() {
  [ -z "$VERDICT" ] || return 0
  VERDICT=$1
  printf '%-7s %s: %s\n' "$1" "$CASE" "$2"
}
met() { verdict MET "$1"; }
missed() { verdict MISSED "$1"; }
error() { verdict ERROR "$1"; }

# Run case $1 with function $2 and any further arguments.
run_case() {
  CASE=$1
  VERDICT=""
  RUN_PATH=""
  shift
  "$@"
  [ -n "$VERDICT" ] || error "the case reached no verdict"
  N_CASES=$((N_CASES + 1))
  [ "$VERDICT" = MET ] && N_MET=$((N_MET + 1))
  return 0
}

# Print the first (or last) line of file $1 for a message.
first_line() { head -n 1 "$1" 2>/dev/null; }
last_line() { tail -n 1 "$1" 2>/dev/null; }

# --- clones ----------------------------------------------------------------

# Run git in the current clone $C with hooks disabled.
cgit() {
  "$REAL_GIT" -C "$C" -c core.hooksPath=/dev/null "$@"
}

# Make the clone $ROOT/$1 as the README makes one and set C to it.
new_clone() {
  C="$ROOT/$1"
  nc_log="$ROOT/$1.log"
  "$REAL_GIT" -c core.hooksPath=/dev/null clone -q --shared --no-checkout "$SRC" "$C" \
    >>"$nc_log" 2>&1 &&
    cgit sparse-checkout set --no-cone '/*' '!/docs/dev/' >>"$nc_log" 2>&1 &&
    cgit checkout -q --detach "$SHA" >>"$nc_log" 2>&1 &&
    cgit checkout -q -B "controls/$1" >>"$nc_log" 2>&1
}

# Commit everything in the clone as a scratch commit with message $1.
commit_clone() {
  cgit add -A >>"$ROOT/$CASE.log" 2>&1 &&
    cgit -c user.name=alignment-controls -c user.email=alignment-controls@example.invalid \
      -c commit.gpgsign=false commit -q -m "$1" >>"$ROOT/$CASE.log" 2>&1
}

# Write the set file $1 of the clone from the newline-separated lines $2 (empty: an empty file).
write_set_file() {
  if [ -z "$2" ]; then
    : >"$C/$SET_REL/$1"
  else
    printf '%s\n' "$2" >"$C/$SET_REL/$1"
  fi
}

# Print the clone's state: HEAD, its branch, the index tree, the tree of the working tree as
# `git add -A` stages it (built in a separate index, so the clone's index is not touched) and
# `git status --porcelain`. Status 1 when any part cannot be read.
snapshot() {
  s_head=$(cgit rev-parse --verify -q HEAD) || return 1
  s_ref=$(cgit symbolic-ref -q HEAD)
  s_rc=$?
  case "$s_rc" in
    0) ;;
    1) s_ref="(detached)" ;;
    *) return 1 ;;
  esac
  s_tree=$(cgit write-tree 2>/dev/null) || return 1
  s_index="$ROOT/$CASE.worktree-index"
  cat "$C/.git/index" >"$s_index" || return 1
  GIT_INDEX_FILE=$s_index "$REAL_GIT" -C "$C" -c core.hooksPath=/dev/null add -A \
    >/dev/null 2>&1 || return 1
  s_work=$(GIT_INDEX_FILE=$s_index "$REAL_GIT" -C "$C" -c core.hooksPath=/dev/null write-tree) ||
    return 1
  s_status=$(cgit status --porcelain --untracked-files=all --ignore-submodules=none) || return 1
  printf 'HEAD %s\nbranch %s\nindex tree %s\nworking tree %s\nstatus:\n%s\n' \
    "$s_head" "$s_ref" "$s_tree" "$s_work" "$s_status"
}

# Set BEFORE to the clone's state; with $1 = clean (the default) the clone must be clean.
state_before() {
  BEFORE=$(snapshot) || {
    error "cannot read the clone's state before the run"
    return 1
  }
  if [ "${1:-clean}" = clean ]; then
    sb_status=$(cgit status --porcelain --untracked-files=all --ignore-submodules=none)
    [ -z "$sb_status" ] || {
      error "the clone is not clean before the run: $(printf '%s\n' "$sb_status" | head -n 1)"
      return 1
    }
  fi
  return 0
}

# Status 0 when the clone's state equals $1; otherwise the case is missed.
unchanged_since() {
  us_after=$(snapshot) || {
    error "cannot read the clone's state after the run"
    return 1
  }
  [ "$us_after" = "$1" ] && return 0
  printf '%s\n' "$1" >"$ROOT/$CASE.state-before"
  printf '%s\n' "$us_after" >"$ROOT/$CASE.state-after"
  us_diff=$(diff "$ROOT/$CASE.state-before" "$ROOT/$CASE.state-after" | grep '^[<>]' |
    head -n 2 | tr '\n' ' ')
  missed "the clone changed: $us_diff"
  return 1
}

# --- running apply.sh ------------------------------------------------------

# Run apply.sh from directory $1 as `sh $2 [arguments...]`, with PATH set to RUN_PATH when it
# is not empty. Sets RUN_RC; stdout and stderr go to RUN_OUT and RUN_ERR.
run_apply() {
  RUN_OUT="$ROOT/$CASE.stdout"
  RUN_ERR="$ROOT/$CASE.stderr"
  ra_dir=$1
  ra_script=$2
  shift 2
  (
    cd "$ra_dir" || exit 99
    if [ -n "$RUN_PATH" ]; then
      PATH=$RUN_PATH
      export PATH
    fi
    exec "$SH" "$ra_script" "$@"
  ) >"$RUN_OUT" 2>"$RUN_ERR"
  RUN_RC=$?
}

# Status 0 when apply.sh exited 2, printed nothing on stdout, and stated `apply.sh: $1` as
# its whole stderr ($2 = whole) or, after another tool's messages, as the last line of stderr
# and its only line that starts `apply.sh:` ($2 = last). Otherwise the case is missed.
refused_with() {
  rw_want="apply.sh: $1"
  if [ "$RUN_RC" -ne 2 ]; then
    missed "exit $RUN_RC, expected 2; stdout: $(first_line "$RUN_OUT"); \
stderr: $(last_line "$RUN_ERR")"
    return 1
  fi
  if [ -s "$RUN_OUT" ]; then
    missed "printed on stdout: $(first_line "$RUN_OUT")"
    return 1
  fi
  case "$2" in
    whole)
      printf '%s\n' "$rw_want" >"$ROOT/$CASE.expected-stderr"
      cmp -s "$ROOT/$CASE.expected-stderr" "$RUN_ERR" || {
        missed "stderr is not exactly '$rw_want': $(last_line "$RUN_ERR")"
        return 1
      }
      ;;
    last)
      rw_last=$(last_line "$RUN_ERR")
      rw_count=$(grep -c '^apply\.sh:' "$RUN_ERR")
      [ "$rw_last" = "$rw_want" ] && [ "$rw_count" -eq 1 ] || {
        missed "stderr's last line is not '$rw_want' alone: $rw_last ($rw_count apply.sh lines)"
        return 1
      }
      ;;
    *)
      error "unknown match mode $2"
      return 1
      ;;
  esac
  return 0
}

# The common ending of a known-bad: the refusal $1 (match mode $2), the clone as it was.
expect_refusal() {
  refused_with "$1" "$2" || return
  unchanged_since "$BEFORE" || return
  met "exit 2, '$1', clone unchanged"
}

# --- known-goods -----------------------------------------------------------

INDEPENDENT_DIFF=""

# (i) The series applies, and its index tree equals patch -p1's tree in a second clone.
case_good_apply() {
  new_clone "$CASE" || {
    error "cannot make the clone"
    return
  }
  state_before || return
  run_apply "$C" "$SET_REL/apply.sh"
  if [ "$RUN_RC" -ne 0 ]; then
    missed "exit $RUN_RC, expected 0: $(last_line "$RUN_ERR")"
    return
  fi
  if [ -s "$RUN_ERR" ]; then
    missed "printed on stderr: $(first_line "$RUN_ERR")"
    return
  fi
  {
    printf 'apply.sh: applied %s patch(es), staged in the index, nothing committed:\n' "$N"
    printf '%s\n' "$DLINES"
  } >"$ROOT/$CASE.expected-stdout"
  cmp -s "$ROOT/$CASE.expected-stdout" "$RUN_OUT" || {
    missed "stdout is not the applied line followed by series.sha256's lines"
    return
  }
  ga_head=$(cgit rev-parse --verify -q HEAD) || {
    error "cannot read HEAD after the run"
    return
  }
  [ "$ga_head" = "$SHA" ] || {
    missed "HEAD moved to $ga_head"
    return
  }
  ga_status=$(cgit status --porcelain --untracked-files=all --ignore-submodules=none) || {
    error "git status failed after the run"
    return
  }
  ga_extra=$(printf '%s\n' "$ga_status" | grep -v '^[MADRC]  ' | awk 'NF' | head -n 1)
  [ -z "$ga_extra" ] || {
    missed "the run left an unstaged change or an untracked file: $ga_extra"
    return
  }
  ga_tree=$(cgit write-tree) || {
    error "cannot write the index tree"
    return
  }

  # The independent application: patch -p1, in series order, in a second clone.
  new_clone "$CASE-patch" || {
    error "cannot make the second clone"
    return
  }
  # A mode, rename, copy, deletion or binary record: patch -p1 would not reproduce it.
  RECORDS='^(old mode |new mode |deleted file mode |rename from |rename to |copy from |copy to '
  RECORDS="$RECORDS|similarity index |dissimilarity index |GIT binary patch|Binary files )"
  ga_created=""
  for ga_name in $ENTRIES; do
    ga_file="$C/$SET_REL/$ga_name"
    ga_record=$(grep -n -E "$RECORDS" "$ga_file" | head -n 1)
    [ -z "$ga_record" ] || {
      error "$ga_name holds a record patch -p1 does not reproduce: $ga_record"
      return
    }
    ga_mode=$(grep -n '^new file mode ' "$ga_file" | grep -v ':new file mode 100644$' | head -n 1)
    [ -z "$ga_mode" ] || {
      error "$ga_name creates a file with a mode patch -p1 does not set: $ga_mode"
      return
    }
    ga_created="$ga_created$(awk 'prev == "--- /dev/null" && /^\+\+\+ b\// { print substr($0, 7) }
      { prev = $0 }' "$ga_file")$NL"
  done
  : >"$ROOT/$CASE.patch-output"
  for ga_name in $ENTRIES; do
    (cd "$C" && "$PATCH_TOOL" -p1 -F0 <"$SET_REL/$ga_name") >>"$ROOT/$CASE.patch-output" 2>&1 || {
      error "patch -p1 failed on $ga_name: $(last_line "$ROOT/$CASE.patch-output")"
      return
    }
  done
  # Every line patch prints must be a plain `patching file`: anything else (fuzz, an offset, a
  # hunk message) means the application is not exact.
  ga_other=$(grep -v '^patching file ' "$ROOT/$CASE.patch-output" | head -n 1)
  [ -z "$ga_other" ] || {
    error "patch printed more than 'patching file' lines: $ga_other"
    return
  }
  ga_left=$(find "$C" -path "$C/.git" -prune -o \( -name '*.orig' -o -name '*.rej' \) -print |
    head -n 1)
  [ -z "$ga_left" ] || {
    error "patch left $ga_left"
    return
  }
  ga_untracked=$(cgit status --porcelain --untracked-files=all --ignore-submodules=none |
    sed -n 's/^?? //p' | sort)
  ga_expected_untracked=$(printf '%s' "$ga_created" | awk 'NF' | sort)
  [ "$ga_untracked" = "$ga_expected_untracked" ] || {
    error "untracked files after patch -p1 are not the files the series creates: $ga_untracked"
    return
  }
  cgit add -A >>"$ROOT/$CASE.log" 2>&1 || {
    error "git add -A failed in the second clone"
    return
  }
  ga_patch_tree=$(cgit write-tree) || {
    error "cannot write the second clone's index tree"
    return
  }
  # What patch -p1 staged, as blob hashes against the commit: the restore-failure case
  # compares its own staged diff with this.
  INDEPENDENT_DIFF=$(cgit diff-index --cached -r --no-abbrev "$SHA") || {
    error "cannot list the second clone's staged diff"
    return
  }
  if [ "$ga_tree" = "$ga_patch_tree" ]; then
    met "exit 0, $N digest lines equal to series.sha256, index tree $ga_tree equals \
patch -p1's ($PATCH_VERSION)"
  else
    missed "index tree $ga_tree differs from patch -p1's tree $ga_patch_tree"
  fi
}

# (ii) An empty series and an empty series.sha256 apply nothing.
case_good_empty() {
  new_clone "$CASE" || {
    error "cannot make the clone"
    return
  }
  if ! { write_set_file series "" && write_set_file series.sha256 "" &&
    commit_clone "controls: empty series and series.sha256"; }; then
    error "cannot plant the empty series"
    return
  fi
  state_before || return
  run_apply "$C" "$SET_REL/apply.sh"
  if [ "$RUN_RC" -ne 0 ]; then
    missed "exit $RUN_RC, expected 0: $(last_line "$RUN_ERR")"
    return
  fi
  if [ -s "$RUN_ERR" ]; then
    missed "printed on stderr: $(first_line "$RUN_ERR")"
    return
  fi
  printf 'apply.sh: series is empty; nothing applied\n' >"$ROOT/$CASE.expected-stdout"
  cmp -s "$ROOT/$CASE.expected-stdout" "$RUN_OUT" || {
    missed "stdout is not 'apply.sh: series is empty; nothing applied': $(first_line "$RUN_OUT")"
    return
  }
  unchanged_since "$BEFORE" || return
  met "exit 0, 'series is empty; nothing applied', clone unchanged"
}

# --- known-bads: how apply.sh is run ---------------------------------------

# Make the case's clone and take its clean state; status 1 (with the verdict) on failure.
plain_clone() {
  new_clone "$CASE" || {
    error "cannot make the clone"
    return 1
  }
  state_before
}

case_arguments() {
  plain_clone || return
  run_apply "$C" "$SET_REL/apply.sh" controls-argument
  expect_refusal "takes no arguments" whole
}

case_no_hash_tool() {
  plain_clone || return
  nh_path="$ROOT/$CASE.empty-path"
  mkdir "$nh_path" || {
    error "cannot make $nh_path"
    return
  }
  # shellcheck disable=SC2030 # PATH is changed only in this subshell, on purpose.
  if (
    PATH=$nh_path
    command -v sha256sum >/dev/null 2>&1 || command -v shasum >/dev/null 2>&1
  ); then
    error "a hash tool is still found with PATH=$nh_path"
    return
  fi
  RUN_PATH=$nh_path
  run_apply "$C" "$SET_REL/apply.sh"
  expect_refusal "neither sha256sum nor shasum is available" whole
}

# $0 names a directory that does not exist: the script is read with `.` from a shell whose $0
# is that path, the way a caller that renames or moves the script directory would leave it.
case_script_dir() {
  plain_clone || return
  sd_fake="$ROOT/no-such-directory/apply.sh"
  [ ! -e "$ROOT/no-such-directory" ] || {
    error "$ROOT/no-such-directory exists"
    return
  }
  RUN_OUT="$ROOT/$CASE.stdout"
  RUN_ERR="$ROOT/$CASE.stderr"
  (
    cd "$C" || exit 99
    CONTROLS_APPLY_SH="$C/$SET_REL/apply.sh"
    export CONTROLS_APPLY_SH
    # shellcheck disable=SC2016 # the inner shell expands the variable.
    exec "$SH" -c '. "$CONTROLS_APPLY_SH"' "$sd_fake"
  ) >"$RUN_OUT" 2>"$RUN_ERR"
  RUN_RC=$?
  expect_refusal "cannot locate the script directory" last
}

case_not_a_worktree() {
  plain_clone || return
  nw_dir=$(mktemp -d "$ROOT/not-a-worktree.XXXXXX") || {
    error "mktemp -d failed"
    return
  }
  nw_dir=$(cd "$nw_dir" && pwd -P) || {
    error "cannot enter $nw_dir"
    return
  }
  if "$REAL_GIT" -C "$nw_dir" rev-parse --git-dir >/dev/null 2>&1; then
    error "$nw_dir lies inside a git repository"
    return
  fi
  [ -z "$(ls -A "$nw_dir")" ] || {
    error "$nw_dir is not empty"
    return
  }
  run_apply "$nw_dir" "$C/$SET_REL/apply.sh"
  refused_with "not inside a git worktree" whole || return
  nw_left=$(ls -A "$nw_dir") || {
    error "cannot list $nw_dir after the run"
    return
  }
  [ -z "$nw_left" ] || {
    missed "the directory holds $nw_left after the run"
    return
  }
  unchanged_since "$BEFORE" || return
  met "exit 2, 'not inside a git worktree', directory empty and clone unchanged"
}

case_not_root() {
  plain_clone || return
  run_apply "$C/models" "$C/$SET_REL/apply.sh"
  expect_refusal "run from the root of the worktree ($C)" whole
}

# --- known-bads: the clone's state -----------------------------------------

# HEAD names a branch whose name is not a valid ref name, so git symbolic-ref fails.
case_branch_unreadable() {
  plain_clone || return
  bu_head="$C/.git/HEAD"
  cat "$bu_head" >"$ROOT/$CASE.HEAD-saved" || {
    error "cannot save HEAD"
    return
  }
  printf 'ref: refs/heads/a..b\n' >"$ROOT/$CASE.HEAD-planted"
  cat "$ROOT/$CASE.HEAD-planted" >"$bu_head" || {
    error "cannot plant HEAD"
    return
  }
  cgit rev-parse --show-toplevel >/dev/null 2>&1 || {
    error "git rev-parse --show-toplevel fails with the planted HEAD"
    return
  }
  cgit symbolic-ref -q HEAD >/dev/null 2>&1
  bu_code=$?
  case "$bu_code" in
    0 | 1)
      error "git symbolic-ref -q HEAD exits $bu_code with the planted HEAD"
      return
      ;;
  esac
  run_apply "$C" "$SET_REL/apply.sh"
  bu_kept=yes
  cmp -s "$ROOT/$CASE.HEAD-planted" "$bu_head" || bu_kept=no
  cat "$ROOT/$CASE.HEAD-saved" >"$bu_head" || {
    error "cannot restore HEAD"
    return
  }
  refused_with "cannot determine the branch: git symbolic-ref -q HEAD exited $bu_code" last ||
    return
  [ "$bu_kept" = yes ] || {
    missed "the run changed the planted HEAD"
    return
  }
  unchanged_since "$BEFORE" || return
  met "exit 2, 'cannot determine the branch: git symbolic-ref -q HEAD exited $bu_code', \
HEAD file and clone unchanged"
}

# The index file is not an index, so git status fails while the branch can be read.
case_status_fails() {
  plain_clone || return
  sf_index="$C/.git/index"
  cat "$sf_index" >"$ROOT/$CASE.index-saved" || {
    error "cannot save the index"
    return
  }
  printf 'not an index\n' >"$ROOT/$CASE.index-planted"
  cat "$ROOT/$CASE.index-planted" >"$sf_index" || {
    error "cannot plant the index"
    return
  }
  if ! { cgit rev-parse --show-toplevel >/dev/null 2>&1 &&
    cgit symbolic-ref -q HEAD >/dev/null 2>&1; }; then
    error "the branch cannot be read with the planted index"
    return
  fi
  if cgit status --porcelain >/dev/null 2>&1; then
    error "git status succeeds with the planted index"
    return
  fi
  run_apply "$C" "$SET_REL/apply.sh"
  sf_kept=yes
  cmp -s "$ROOT/$CASE.index-planted" "$sf_index" || sf_kept=no
  cat "$ROOT/$CASE.index-saved" >"$sf_index" || {
    error "cannot restore the index"
    return
  }
  refused_with "git status failed" last || return
  [ "$sf_kept" = yes ] || {
    missed "the run changed the planted index"
    return
  }
  unchanged_since "$BEFORE" || return
  met "exit 2, 'git status failed', index file and clone unchanged"
}

case_dirty_tracked() {
  new_clone "$CASE" || {
    error "cannot make the clone"
    return
  }
  printf 'controls: a tracked change\n' >>"$C/$SET_REL/README.md" || {
    error "cannot change README.md"
    return
  }
  state_before dirty || return
  dt_status=$(cgit status --porcelain --untracked-files=all --ignore-submodules=none)
  [ "$dt_status" = " M $SET_REL/README.md" ] || {
    error "the planted status is not the one tracked change: $dt_status"
    return
  }
  run_apply "$C" "$SET_REL/apply.sh"
  expect_refusal "worktree is not clean; commit or discard changes first" whole
}

case_dirty_untracked() {
  new_clone "$CASE" || {
    error "cannot make the clone"
    return
  }
  printf 'controls: an untracked file\n' >"$C/controls-untracked-file" || {
    error "cannot write the untracked file"
    return
  }
  state_before dirty || return
  du_status=$(cgit status --porcelain --untracked-files=all --ignore-submodules=none)
  [ "$du_status" = "?? controls-untracked-file" ] || {
    error "the planted status is not the one untracked file: $du_status"
    return
  }
  run_apply "$C" "$SET_REL/apply.sh"
  expect_refusal "worktree is not clean; commit or discard changes first" whole
}

# The branch named $1, set on the clean clone by name alone.
case_branch() {
  new_clone "$CASE" || {
    error "cannot make the clone"
    return
  }
  cgit checkout -q -B "$1" >>"$ROOT/$CASE.log" 2>&1 || {
    error "cannot make branch $1"
    return
  }
  state_before || return
  run_apply "$C" "$SET_REL/apply.sh"
  expect_refusal "refusing to run on branch '$1'" whole
}

# --- known-bads: series and series.sha256 ----------------------------------

# Make the clone, let the planting command "$@" change it, commit, and take its clean state.
planted_clone() {
  new_clone "$CASE" || {
    error "cannot make the clone"
    return 1
  }
  "$@" || {
    error "cannot plant the fault"
    return 1
  }
  commit_clone "controls: $CASE" || {
    error "cannot commit the planted fault"
    return 1
  }
  state_before
}

plant_moved() {
  cgit mv "$SET_REL/$1" "$SET_REL/$1.moved" >>"$ROOT/$CASE.log" 2>&1
}

case_missing_series() {
  planted_clone plant_moved series || return
  run_apply "$C" "$SET_REL/apply.sh"
  expect_refusal "series file not found: $C/$SET_REL/series" whole
}

case_missing_digests() {
  planted_clone plant_moved series.sha256 || return
  run_apply "$C" "$SET_REL/apply.sh"
  expect_refusal "digest file not found: $C/$SET_REL/series.sha256" whole
}

# Replace the set file $1 with a symbolic link to a file outside the clone that nobody may
# read: the link is what git tracks, so the tree stays clean, and `[ -f ]` still holds.
plant_unreadable() {
  pu_target="$ROOT/$CASE.unreadable"
  printf 'controls: unreadable\n' >"$pu_target" && chmod 000 "$pu_target" &&
    plant_moved "$1" && ln -s "$pu_target" "$C/$SET_REL/$1"
}

# Status 0 when the set file $1 is a file that cannot be read (not so when running as root).
is_unreadable_file() {
  [ -f "$C/$SET_REL/$1" ] && [ ! -r "$C/$SET_REL/$1" ] && return 0
  error "$1 is not an unreadable file (running as root?)"
  return 1
}

case_unreadable_series() {
  planted_clone plant_unreadable series || return
  is_unreadable_file series || return
  run_apply "$C" "$SET_REL/apply.sh"
  expect_refusal "series file is not readable: $C/$SET_REL/series" whole
}

case_unreadable_digests() {
  planted_clone plant_unreadable series.sha256 || return
  is_unreadable_file series.sha256 || return
  run_apply "$C" "$SET_REL/apply.sh"
  expect_refusal "digest file is not readable: $C/$SET_REL/series.sha256" whole
}

case_malformed_series_line() {
  ms_lines=$(printf '%s\n' "$ENTRIES" | awk -v bad="patches/$E2" 'NR == 2 { $0 = bad } { print }')
  planted_clone write_set_file series "$ms_lines" || return
  run_apply "$C" "$SET_REL/apply.sh"
  expect_refusal "series line 2 is not a bare NN-<slug>.patch: 'patches/$E2'" whole
}

# A series line whose slug holds an upper-case letter: NN-<slug>.patch in shape, the slug's
# character set alone broken.
case_malformed_series_slug() {
  mg_name=$(printf '%s\n' "$E2" | awk '{ print substr($0, 1, 3) "X" substr($0, 4) }')
  mg_lines=$(printf '%s\n' "$ENTRIES" | awk -v bad="$mg_name" 'NR == 2 { $0 = bad } { print }')
  planted_clone write_set_file series "$mg_lines" || return
  run_apply "$C" "$SET_REL/apply.sh"
  expect_refusal "series line 2 is not a bare NN-<slug>.patch: '$mg_name'" whole
}

DIGEST_SHAPE="'<64 lower-case hex>  NN-<slug>.patch'"
D2_DIGEST=${D2%% *}
D2_NAME=${D2#"$D2_DIGEST  "}

# Replace series.sha256 line 2 with $1 and expect its refusal.
malformed_digest_case() {
  ml_lines=$(printf '%s\n' "$DLINES" | awk -v bad="$1" 'NR == 2 { $0 = bad } { print }')
  planted_clone write_set_file series.sha256 "$ml_lines" || return
  run_apply "$C" "$SET_REL/apply.sh"
  expect_refusal "series.sha256 line 2 is not $DIGEST_SHAPE: '$1'" whole
}

# The digest upper-cased, its length and the name kept.
case_malformed_digest_line() {
  md_upper=$(printf '%s\n' "$D2_DIGEST" | tr 'abcdef' 'ABCDEF')
  [ "$md_upper" != "$D2_DIGEST" ] || {
    error "series.sha256 line 2's digest has no letter to upper-case"
    return
  }
  malformed_digest_case "$md_upper  $D2_NAME"
}

# The digest one hexadecimal character short, the separator and the name kept.
case_malformed_digest_length() {
  malformed_digest_case "${D2_DIGEST%?}  $D2_NAME"
}

# The digest kept and the name given a directory, so only the name is malformed.
case_malformed_digest_name() {
  malformed_digest_case "$D2_DIGEST  patches/$D2_NAME"
}

case_count_mismatch() {
  cm_lines=$(printf '%s\n' "$DLINES" | sed '$d')
  planted_clone write_set_file series.sha256 "$cm_lines" || return
  run_apply "$C" "$SET_REL/apply.sh"
  cm_message="series names $N patch(es) but series.sha256 has $((N - 1)) line(s)"
  expect_refusal "$cm_message; nothing applied" whole
}

case_entry_mismatch() {
  em_lines=$(printf '%s\n' "$DLINES" | awk -v a="$D1" -v b="$D2" \
    'NR == 1 { $0 = b } NR == 2 { $0 = a } { print }')
  planted_clone write_set_file series.sha256 "$em_lines" || return
  run_apply "$C" "$SET_REL/apply.sh"
  em_message="series entry 1 ($E1) does not match series.sha256 line 1 ($D2)"
  expect_refusal "$em_message; nothing applied" whole
}

case_missing_patch() {
  planted_clone plant_moved "$E2" || return
  run_apply "$C" "$SET_REL/apply.sh"
  expect_refusal "series entry 2 ($E2): file not found; nothing applied" whole
}

case_unreadable_patch() {
  planted_clone plant_unreadable "$E2" || return
  is_unreadable_file "$E2" || return
  run_apply "$C" "$SET_REL/apply.sh"
  expect_refusal "series entry 2 ($E2): could not compute its SHA-256; nothing applied" last
}

# Replace the first byte of the set file $1 (X, or Y if it is X), changing no other byte.
plant_altered_byte() {
  ab_file="$C/$SET_REL/$1"
  ab_first=$(head -c 1 "$ab_file") || return 1
  ab_new=X
  [ "$ab_first" = X ] && ab_new=Y
  {
    printf '%s' "$ab_new"
    tail -c +2 "$ab_file"
  } >"$ROOT/$CASE.altered" || return 1
  ab_changed=$(cmp -l "$ab_file" "$ROOT/$CASE.altered" | wc -l | tr -d ' ')
  [ "$ab_changed" -eq 1 ] || return 1
  cat "$ROOT/$CASE.altered" >"$ab_file"
}

case_digest_mismatch() {
  planted_clone plant_altered_byte "$E2" || return
  dm_got=$(file_sha256 "$C/$SET_REL/$E2") || {
    error "cannot hash the altered $E2"
    return
  }
  dm_want=${D2%% *}
  [ "$dm_got" != "$dm_want" ] || {
    error "the altered $E2 still has its pinned digest"
    return
  }
  run_apply "$C" "$SET_REL/apply.sh"
  dm_message="series entry 2 ($E2): SHA-256 $dm_got does not equal series.sha256's $dm_want"
  expect_refusal "$dm_message; nothing applied" whole
}

# --- known-bads: applying the series ---------------------------------------

# The series followed by its first entry again, with series.sha256 to match: the digest check
# passes, the first N entries apply, and entry N + 1, already applied, does not apply again.
plant_repeated_entry() {
  write_set_file series "$ENTRIES$NL$E1" && write_set_file series.sha256 "$DLINES$NL$D1"
}

case_patch_fails() {
  planted_clone plant_repeated_entry || return
  run_apply "$C" "$SET_REL/apply.sh"
  refused_with "patch failed: $E1; worktree restored to its starting commit" last || return
  unchanged_since "$BEFORE" || return
  met "exit 2, 'patch failed: $E1; worktree restored to its starting commit' at entry \
$((N + 1)), the $N applied entries undone (index and working tree as at the start)"
}

SELF_RENAMING=99-renames-itself.patch

# A patch whose only record renames the patch file itself, after the series' first entry: it
# applies, and then its SHA-256 cannot be computed, because the file is gone.
plant_self_renaming() {
  sr_from="$SET_REL/$SELF_RENAMING"
  sr_to="$SET_REL/99-renamed.patch"
  [ ! -e "$C/$sr_from" ] && [ ! -e "$C/$sr_to" ] || return 1
  printf 'diff --git a/%s b/%s\nsimilarity index 100%%\nrename from %s\nrename to %s\n' \
    "$sr_from" "$sr_to" "$sr_from" "$sr_to" >"$C/$sr_from" || return 1
  sr_digest=$(file_sha256 "$C/$sr_from") || return 1
  write_set_file series "$E1$NL$SELF_RENAMING" &&
    write_set_file series.sha256 "$D1$NL$sr_digest  $SELF_RENAMING"
}

case_patch_digest_fails() {
  planted_clone plant_self_renaming || return
  run_apply "$C" "$SET_REL/apply.sh"
  pd_message="patch failed: $SELF_RENAMING (could not compute its SHA-256)"
  expect_refusal "$pd_message; worktree restored to its starting commit" last
}

# The repeated-entry series again, with a git on PATH that refuses `git reset` and passes
# every other command to git: the restore fails, so the clone keeps the N applied entries,
# staged, which is what the message warns of.
case_restore_fails() {
  planted_clone plant_repeated_entry || return
  [ -n "$INDEPENDENT_DIFF" ] || {
    error "no patch -p1 diff from the known-good to compare with"
    return
  }
  rf_before_head=$(cgit rev-parse --verify -q HEAD) || {
    error "cannot read HEAD before the run"
    return
  }
  rf_shim="$ROOT/$CASE.shim"
  rf_log="$ROOT/$CASE.shim-log"
  if ! { mkdir "$rf_shim" && : >"$rf_log"; }; then
    error "cannot make the git shim"
    return
  fi
  # shellcheck disable=SC2016 # the shim, not this script, expands its variables.
  if ! {
    printf '#!/bin/sh\n'
    printf '# Refuses git reset; runs every other command with %s.\n' "$REAL_GIT"
    printf 'if [ "${1-}" = reset ]; then\n'
    printf '  echo "refused: git $*" >>'"'"'%s'"'"'\n' "$rf_log"
    printf '  exit 1\n'
    printf 'fi\n'
    printf 'exec '"'"'%s'"'"' "$@"\n' "$REAL_GIT"
  } >"$rf_shim/git" || ! chmod +x "$rf_shim/git"; then
    error "cannot write the git shim"
    return
  fi
  # shellcheck disable=SC2031 # this is the script's own PATH, not the subshell's.
  RUN_PATH="$rf_shim:$PATH"
  run_apply "$C" "$SET_REL/apply.sh"
  rf_message="patch failed: $E1; restoring the worktree FAILED (git reset --hard HEAD)"
  refused_with "$rf_message, it may hold staged changes" last || return
  rf_resets=$(wc -l <"$rf_log" | tr -d ' ')
  [ "$rf_resets" -eq 1 ] || {
    missed "git reset was called $rf_resets times, expected once"
    return
  }
  if ! { rf_head=$(cgit rev-parse --verify -q HEAD) &&
    rf_diff=$(cgit diff-index --cached -r --no-abbrev HEAD); }; then
    error "cannot read the clone's state after the run"
    return
  fi
  [ "$rf_head" = "$rf_before_head" ] || {
    missed "HEAD moved from $rf_before_head to $rf_head"
    return
  }
  [ "$rf_diff" = "$INDEPENDENT_DIFF" ] || {
    missed "the staged diff is not patch -p1's: $(printf '%s\n' "$rf_diff" | head -n 1)"
    return
  }
  met "exit 2, 'patch failed: $E1; restoring the worktree FAILED ...', one refused reset, \
the $N entries left staged (staged blobs equal patch -p1's)"
}

# --- the cases -------------------------------------------------------------

run_case good-apply case_good_apply
run_case good-empty-series case_good_empty
run_case bad-arguments case_arguments
run_case bad-no-hash-tool case_no_hash_tool
run_case bad-script-dir case_script_dir
run_case bad-missing-series case_missing_series
run_case bad-missing-digests case_missing_digests
run_case bad-not-a-worktree case_not_a_worktree
run_case bad-not-root case_not_root
run_case bad-branch-unreadable case_branch_unreadable
run_case bad-branch-integration-sage26 case_branch integration/sage26
run_case bad-branch-main case_branch main
run_case bad-branch-integration-sage26-v112 case_branch integration/sage26-v112
run_case bad-branch-landing-sage26-v112 case_branch landing/sage26-v112
run_case bad-branch-campaign-sage26-v112 case_branch campaign/sage26-v112/controls-case
run_case bad-status-fails case_status_fails
run_case bad-dirty-tracked case_dirty_tracked
run_case bad-dirty-untracked case_dirty_untracked
run_case bad-unreadable-series case_unreadable_series
run_case bad-unreadable-digests case_unreadable_digests
run_case bad-malformed-series-line case_malformed_series_line
run_case bad-malformed-series-slug case_malformed_series_slug
run_case bad-malformed-digest-line case_malformed_digest_line
run_case bad-malformed-digest-length case_malformed_digest_length
run_case bad-malformed-digest-name case_malformed_digest_name
run_case bad-count-mismatch case_count_mismatch
run_case bad-entry-mismatch case_entry_mismatch
run_case bad-missing-patch case_missing_patch
run_case bad-unreadable-patch case_unreadable_patch
run_case bad-digest-mismatch case_digest_mismatch
run_case bad-patch-fails case_patch_fails
run_case bad-patch-digest-fails case_patch_digest_fails
run_case bad-restore-fails case_restore_fails

echo "controls.sh: $N_MET of $N_CASES cases met"
[ "$N_MET" -eq "$N_CASES" ] || exit 1
exit 0
