#!/bin/bash
###############################################################################
# regenerate.sh - Rebuild the committed halo-history fixture
#
# Runs source/generate_source.py, which writes the L-Halo source
# source/trees_sham_history.0 and its snapshot list source/sham_history.a_list,
# converts the source with convert/mimic-convert/convert_trees.py (ingest,
# transpose, write, then report, which runs the producer validation battery)
# using the mini-Millennium converter profile, and installs the written dataset
# under dataset/, overwriting the files of the same names. The converter is the
# only producer of the dataset: nothing here edits a written file. The
# conversion report stays in the temporary workdir because it records that
# workdir's absolute path.
#
# The vertical driver reads source/ and the horizontal driver dataset/, so one
# table of expected values serves both
# (models/sham/modules/_tests/test_integration_sham_history_pipeline.py).
#
# Usage (from anywhere):
#   simulations/mini-millennium-horizontal/_tests/data/sham_history/regenerate.sh
#
# Exit codes: 0 on success; non-zero if the generator or any converter stage
# fails.
###############################################################################

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../.." && pwd)"
cd "$REPO_ROOT"

# Resolved from REPO_ROOT at run time, so shellcheck cannot follow it without -x.
# shellcheck source=scripts/lib/python.sh disable=SC1091
. "${REPO_ROOT}/scripts/lib/python.sh"

FIXTURE_DIR="simulations/mini-millennium-horizontal/_tests/data/sham_history"
SOURCE_DIR="${FIXTURE_DIR}/source"
DATASET_DIR="${FIXTURE_DIR}/dataset"
SIM_INFO="simulations/mini-millennium/simulation_info.yaml"
HALO_PROPERTIES="simulations/mini-millennium/halo_properties.yaml"
PROFILE="simulations/mini-millennium/converter_columns.yaml"
CONVERT="convert/mimic-convert/convert_trees.py"

WORKDIR="$(mktemp -d "${TMPDIR:-/tmp}/mimic_sham_history_fixture.XXXXXX")"
trap 'rm -rf "$WORKDIR"' EXIT

"$MIMIC_PYTHON" "${SOURCE_DIR}/generate_source.py"

"$MIMIC_PYTHON" "$CONVERT" ingest --workdir "$WORKDIR" --source-format lhalo_binary \
    --simulation-info "$SIM_INFO" --a-list "${SOURCE_DIR}/sham_history.a_list" \
    --column-map "$PROFILE" --source-dir "$SOURCE_DIR" \
    --tree-name trees_sham_history --halo-properties "$HALO_PROPERTIES" \
    --first-file 0 --last-file 0
"$MIMIC_PYTHON" "$CONVERT" transpose --workdir "$WORKDIR"
"$MIMIC_PYTHON" "$CONVERT" write --workdir "$WORKDIR" --simulation-info "$SIM_INFO"
"$MIMIC_PYTHON" "$CONVERT" report --workdir "$WORKDIR"

mkdir -p "$DATASET_DIR"
cp "$WORKDIR"/write/attempt_*/snapshot_*.h5 "$WORKDIR"/write/attempt_*/forests.h5 "$DATASET_DIR"/
cp "${SOURCE_DIR}/sham_history.a_list" "$DATASET_DIR"/
echo "Installed the halo-history fixture under ${DATASET_DIR}"
