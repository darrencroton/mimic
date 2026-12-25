#!/bin/bash
# Rebuild the committed galaxy-seeding fixture; see ../regenerate_lhalo_fixture.sh.
# Usage (from anywhere): tests/data/seeding/regenerate.sh
exec "$(dirname "${BASH_SOURCE[0]}")/../regenerate_lhalo_fixture.sh" tests/data/seeding seeding
