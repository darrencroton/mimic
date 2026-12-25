#!/bin/bash
# Rebuild the committed halo-history fixture; see tests/data/regenerate_lhalo_fixture.sh.
# The vertical driver reads source/ and the horizontal driver dataset/, so one table of expected
# values serves both (models/sham/modules/_tests/test_integration_sham_history_pipeline.py).
# Usage (from anywhere): simulations/mini-millennium-horizontal/_tests/data/sham_history/regenerate.sh
exec "$(dirname "${BASH_SOURCE[0]}")/../../../../../tests/data/regenerate_lhalo_fixture.sh" \
    simulations/mini-millennium-horizontal/_tests/data/sham_history sham_history
