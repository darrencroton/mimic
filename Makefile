# =============================================================================
# Mimic Makefile - Semi-Analytic Galaxy Formation Code
# =============================================================================

EXEC = mimic
.DEFAULT_GOAL := all

# -----------------------------------------------------------------------------
# Directory Configuration
# -----------------------------------------------------------------------------
SRC_DIR = src
MODEL_DIR = models
BUILD_DIR = build
OBJ_DIR = $(BUILD_DIR)/obj
DEP_DIR = $(BUILD_DIR)/deps

# Targets that work without selected model/simulation packages.
MODEL_FREE_TARGETS := clean tidy help check-docs check-format test-clean summary

# Default model package used when MODEL is not given on the command line.
# Most users work with one model/simulation pair: leave these defaults as your
# primary pair and run plain `make`. Override per-invocation with
# `make MODEL=<name> SIMULATION=<name>`, or change these lines if your primary
# packages are not sage16/mini-Millennium.
DEFAULT_MODEL := sage16
MODEL ?= $(DEFAULT_MODEL)

# Catch the common 'model=' (lowercase) typo — Make variable names are case-sensitive.
# This fires unconditionally because lowercase 'model=' is never correct.
ifdef model
$(error Make variables are case-sensitive. Did you mean: make MODEL=$(model) ?)
endif

MODEL_ROOT = $(MODEL_DIR)/$(MODEL)
export MODEL

# Verify the selected model package exists for any target that builds or
# generates code. MODEL always has a value (DEFAULT_MODEL when unset), but the
# default — or an explicit MODEL=<name> — may name a package that has been
# renamed or removed, so fail loudly rather than silently mis-building.
ifneq ($(filter-out $(MODEL_FREE_TARGETS),$(or $(MAKECMDGOALS),all)),)
  ifeq ($(wildcard $(MODEL_ROOT)/.),)
    $(error Unknown MODEL '$(MODEL)'. Expected a package directory at $(MODEL_ROOT))
  endif
endif

# Default simulation package used when SIMULATION is not given on the command
# line. Mimic compiles one model package against one simulation/catalog property
# package at a time. Leave this as your primary simulation and run plain `make`;
# override per-invocation with `make SIMULATION=<name>` (or the `SIM=<name>`
# shorthand), or change this line if your primary simulation is not mini-millennium.
DEFAULT_SIMULATION := mini-millennium

# Catch the common 'simulation='/'sim=' (lowercase) typos — Make variable names
# are case-sensitive, so these would otherwise be silently ignored.
ifdef simulation
$(error Make variables are case-sensitive. Did you mean: make SIMULATION=$(simulation) ?)
endif
ifdef sim
$(error Make variables are case-sensitive. Did you mean: make SIM=$(sim) ?)
endif

# Accept SIM as a shorthand for SIMULATION. An explicit SIMULATION=<name> on the
# command line takes precedence; SIM only fills in when SIMULATION is unset.
ifdef SIM
  SIMULATION ?= $(SIM)
endif
SIMULATION ?= $(DEFAULT_SIMULATION)

SIMULATION_ROOT = simulations/$(SIMULATION)
export SIMULATION

# Verify the selected simulation package exists for any target that builds or
# generates code, mirroring the MODEL guard above.
ifneq ($(filter-out $(MODEL_FREE_TARGETS),$(or $(MAKECMDGOALS),all)),)
  ifeq ($(wildcard $(SIMULATION_ROOT)/.),)
    $(error Unknown SIMULATION '$(SIMULATION)'. Expected a package directory at $(SIMULATION_ROOT))
  endif
endif

.PHONY: FORCE
FORCE:

# -----------------------------------------------------------------------------
# Test build toggle
# -----------------------------------------------------------------------------
# Production builds (the default) carry no framework test scaffolding. Test
# builds (TEST_BUILD=yes) additionally compile the framework test fixture/event
# modules under src/module_system/test_* and merge their test-only property
# metadata (TestDummyProperty, the seven RateFixture* properties and the per-snapshot
# array TestFixtureHistory, from src/module_system/test_fixture/test_properties.yaml)
# into the generated schema. The generation scripts read MIMIC_TEST_BUILD via
# scripts/discovery.py. The test targets below build with TEST_BUILD=yes;
# tests/unit/run_tests.sh sets MIMIC_TEST_BUILD directly.
TEST_BUILD ?= no

# Test builds use a separate object tree (build/test) so they never share
# compiled objects with a production build. This matters because the two modes
# generate different code (the test build adds the fixture modules and their
# properties, TestDummyProperty, RateFixture* and TestFixtureHistory): a shared object
# tree could otherwise link a stale production module registry into a freshly generated
# test binary. The executable name is intentionally left as $(EXEC) (mimic) so every
# test harness, including model-local module tests, finds it without special casing.
ifeq ($(TEST_BUILD),yes)
  export MIMIC_TEST_BUILD := 1
  BUILD_DIR := build/test
endif

# -----------------------------------------------------------------------------
# Source Files Discovery
# -----------------------------------------------------------------------------
# Recursive find excluding templates, archives, generated code, and tests.
SOURCES := $(shell find $(SRC_DIR) -name '*.c' ! -path '*/module_system/template/*' ! -path '*/module_system/generated/*' ! -name 'test_*.c')
SOURCES += $(if $(MODEL),$(shell find $(MODEL_ROOT) -name '*.c' ! -path '*/_tests/*' ! -path '*/archive/*' ! -name 'test_*.c' 2>/dev/null))

# Explicitly add the generated module registry (always compiled; it registers
# the framework test modules only when generated for a test build).
SOURCES += $(SRC_DIR)/module_system/generated/module_init.c

# Framework test fixture/event modules — test builds only. In production these
# are excluded from the executable and their registrations are absent from the
# generated module_init.c, so the two stay consistent.
ifeq ($(TEST_BUILD),yes)
SOURCES += $(SRC_DIR)/module_system/test_fixture/test_fixture.c
SOURCES += $(SRC_DIR)/module_system/test_snapshot_fixture/test_snapshot_fixture.c
SOURCES += $(SRC_DIR)/module_system/test_event_producer/test_event_producer.c
SOURCES += $(SRC_DIR)/module_system/test_event_consumer_alpha/test_event_consumer_alpha.c
SOURCES += $(SRC_DIR)/module_system/test_event_consumer_beta/test_event_consumer_beta.c
SOURCES += $(SRC_DIR)/module_system/test_event_producer_b/test_event_producer_b.c
SOURCES += $(SRC_DIR)/module_system/test_event_consumer_gamma/test_event_consumer_gamma.c
SOURCES += $(SRC_DIR)/module_system/test_rate_supply/test_rate_supply.c
SOURCES += $(SRC_DIR)/module_system/test_rate_formation/test_rate_formation.c
SOURCES += $(SRC_DIR)/module_system/test_rate_feedback/test_rate_feedback.c
SOURCES += $(SRC_DIR)/module_system/test_rate_stripping/test_rate_stripping.c
SOURCES += $(SRC_DIR)/module_system/test_rate_faults/test_rate_faults.c
SOURCES += $(SRC_DIR)/module_system/test_rate_jump/test_rate_jump.c
endif

OBJECTS := $(patsubst %.c,$(OBJ_DIR)/%.o,$(SOURCES))
DEPS := $(patsubst %.c,$(DEP_DIR)/%.d,$(SOURCES))

# -----------------------------------------------------------------------------
# Compiler Configuration
# -----------------------------------------------------------------------------
CC ?= cc

# Include directories
INCLUDE_DIRS := \
    . \
    $(SRC_DIR) \
    $(SRC_DIR)/include \
    $(SRC_DIR)/core \
    $(SRC_DIR)/io \
    $(SRC_DIR)/util \
    $(SRC_DIR)/module_system \
    $(MODEL_DIR) \
    $(MODEL_ROOT) \
    $(BUILD_DIR)/generated

# Compiler flags
CFLAGS = -g -O2 -Wall -Wextra -Wshadow -Wformat-security -Wundef
CFLAGS += $(addprefix -I,$(INCLUDE_DIRS))
CFLAGS += -DMIMIC_COMPILED_MODEL=\"$(MODEL)\"
CFLAGS += -DMIMIC_COMPILED_MODEL_PATH=\"$(MODEL_ROOT)\"
CFLAGS += -DMIMIC_COMPILED_SIMULATION=\"$(SIMULATION)\"
CFLAGS += -MMD -MP
# Optional compiler flag extension — intended for benchmarking/profiling only
# (e.g., EXTRA_CFLAGS="-O3 -march=native"). Not for production builds.
ifdef EXTRA_CFLAGS
    CFLAGS += $(EXTRA_CFLAGS)
endif

# Linker configuration
LDFLAGS =
# Optional linker flag extension, the link-step counterpart of EXTRA_CFLAGS
# (e.g., EXTRA_LDFLAGS="-fsanitize=address,undefined"). Not for production builds.
ifdef EXTRA_LDFLAGS
    LDFLAGS += $(EXTRA_LDFLAGS)
endif
LIBS = -lm

# -----------------------------------------------------------------------------
# Required Library Detection - YAML
# -----------------------------------------------------------------------------
# YAML library is required for parameter file parsing
# Detection order: 1) pkg-config, 2) homebrew, 3) common paths, 4) error
YAML_FOUND := no

# Try pkg-config first (works on most Linux and properly configured macOS)
ifeq ($(shell pkg-config --exists yaml-0.1 2>/dev/null && echo yes),yes)
    CFLAGS += $(shell pkg-config --cflags yaml-0.1)
    LDFLAGS += $(shell pkg-config --libs-only-L yaml-0.1)
    LIBS += $(shell pkg-config --libs-only-l yaml-0.1)
    YAML_FOUND := yes
else
    # Try Homebrew (macOS) - use brew --prefix to get version-independent path
    BREW_YAML := $(shell command -v brew >/dev/null 2>&1 && brew --prefix libyaml 2>/dev/null)
    ifneq ($(BREW_YAML),)
        CFLAGS += -I$(BREW_YAML)/include
        LDFLAGS += -L$(BREW_YAML)/lib
        LIBS += -lyaml
        YAML_FOUND := yes
    else
        # Try common system paths (Linux distributions)
        ifneq ($(wildcard /usr/include/yaml.h),)
            LIBS += -lyaml
            YAML_FOUND := yes
        else ifneq ($(wildcard /usr/local/include/yaml.h),)
            CFLAGS += -I/usr/local/include
            LDFLAGS += -L/usr/local/lib
            LIBS += -lyaml
            YAML_FOUND := yes
        endif
    endif
endif

# Validate YAML library was found
ifneq ($(YAML_FOUND),yes)
    $(error libyaml not found! Install with: \
        Ubuntu/Debian: sudo apt-get install libyaml-dev | \
        macOS: brew install libyaml | \
        Fedora/RHEL: sudo dnf install libyaml-devel)
endif

# -----------------------------------------------------------------------------
# Optional Library Detection - HDF5
# -----------------------------------------------------------------------------
# Default: enable HDF5 unless explicitly opted out
ifndef USE-HDF5
    USE-HDF5 := yes
endif

ifeq ($(USE-HDF5),yes)
    CFLAGS += -DHDF5
    HDF5_FOUND := no

    # Try pkg-config first (works on most Linux and properly configured macOS)
    ifeq ($(shell pkg-config --exists hdf5 2>/dev/null && echo yes),yes)
        CFLAGS += $(shell pkg-config --cflags hdf5)
        LDFLAGS += $(shell pkg-config --libs-only-L hdf5)
        LIBS += -lhdf5_hl $(shell pkg-config --libs-only-l hdf5)
        HDF5_FOUND := yes
    else
        # Try Homebrew (macOS) - use brew --prefix to get version-independent
        # path. `brew --prefix hdf5` prints a path even for a formula that is
        # known but not installed, so require the header to exist before
        # accepting it (matching scripts/lib/hdf5.sh); otherwise fall through
        # to the system paths below.
        BREW_HDF5 := $(shell command -v brew >/dev/null 2>&1 && brew --prefix hdf5 2>/dev/null)
        ifneq ($(and $(BREW_HDF5),$(wildcard $(BREW_HDF5)/include/hdf5.h)),)
            CFLAGS += -I$(BREW_HDF5)/include
            LDFLAGS += -L$(BREW_HDF5)/lib
            LIBS += -lhdf5_hl -lhdf5
            HDF5_FOUND := yes
        else
            # Try common system paths (Linux distributions)
            ifneq ($(wildcard /usr/include/hdf5.h),)
                LIBS += -lhdf5_hl -lhdf5
                HDF5_FOUND := yes
            else ifneq ($(wildcard /usr/include/hdf5/serial/hdf5.h),)
                # Ubuntu/Debian specific path
                CFLAGS += -I/usr/include/hdf5/serial
                LDFLAGS += -L/usr/lib/x86_64-linux-gnu/hdf5/serial
                LIBS += -lhdf5_hl -lhdf5
                HDF5_FOUND := yes
            else ifneq ($(wildcard /usr/local/include/hdf5.h),)
                CFLAGS += -I/usr/local/include
                LDFLAGS += -L/usr/local/lib
                LIBS += -lhdf5_hl -lhdf5
                HDF5_FOUND := yes
            endif
        endif
    endif

    # Validate HDF5 library was found
    ifneq ($(HDF5_FOUND),yes)
        $(error HDF5 not found! Install with: \
            Ubuntu/Debian: sudo apt-get install libhdf5-dev | \
            macOS: brew install hdf5 | \
            Fedora/RHEL: sudo dnf install hdf5-devel | \
            Or build without HDF5: make MODEL=$(MODEL) USE-HDF5=no)
    endif
else
    # If HDF5 is not enabled, exclude HDF5-specific source files
    SOURCES := $(filter-out %hdf5.c,$(SOURCES))
    OBJECTS := $(patsubst %.c,$(OBJ_DIR)/%.o,$(SOURCES))
    DEPS := $(patsubst %.c,$(DEP_DIR)/%.d,$(SOURCES))
endif

# -----------------------------------------------------------------------------
# Optional Feature - MPI Support
# -----------------------------------------------------------------------------
ifdef USE-MPI
    # Check that mpicc is available
    ifeq ($(shell command -v mpicc >/dev/null 2>&1 && echo yes),yes)
        CC = mpicc
        CFLAGS += -DMPI
    else
        $(error MPI requested but mpicc not found! Install with: \
            Ubuntu/Debian: sudo apt-get install libopenmpi-dev | \
            macOS: brew install open-mpi | \
            Fedora/RHEL: sudo dnf install openmpi-devel | \
            Or specify compiler: make MODEL=$(MODEL) USE-MPI=yes CC=your-mpi-wrapper)
    endif
endif

# -----------------------------------------------------------------------------
# Python Configuration (for tests and code generation)
# -----------------------------------------------------------------------------
# Precedence: activated virtualenv, then mimic_venv (which holds the pinned
# packages of requirements.txt), then system python3. Every recipe that runs
# Python uses it, the converter, bench and ladder suites included.
PYTHON := $(shell if [ -n "$${VIRTUAL_ENV:-}" ] && [ -x "$${VIRTUAL_ENV}/bin/python3" ]; then echo "$${VIRTUAL_ENV}/bin/python3"; elif [ -f mimic_venv/bin/python3 ]; then echo mimic_venv/bin/python3; else echo python3; fi)
CLANG_FORMAT := $(shell if [ -f mimic_venv/bin/clang-format ]; then echo mimic_venv/bin/clang-format; else echo clang-format; fi)
TEST_SUMMARY ?= $(if $(filter summary,$(MAKECMDGOALS)),1,0)
export TEST_SUMMARY

# -----------------------------------------------------------------------------
# Git Version Tracking
# -----------------------------------------------------------------------------
GIT_VERSION_H = $(BUILD_DIR)/generated/git_version.h

# Resolve the real git directory so the version header's prerequisites work in a
# worktree (where .git is a file) and collapse to nothing in an exported tarball
# (where the recipe already degrades to 'unknown' values).
GIT_DIR := $(shell git rev-parse --git-dir 2>/dev/null)

# -----------------------------------------------------------------------------
# Build Targets
# -----------------------------------------------------------------------------
.PHONY: all clean tidy help info generate generate-modules generate-test-inputs check-generated check-docs check-format tests tests-unit tests-integration tests-scientific tests-horizontal-v3 tests-snapshot-global tests-snapshot-global-sham tests-snapshot-global-hod tests-snapshot-global-identity tests-reference-identity tests-rate tests-converter tests-bench tests-ladder test-clean validate-modules lint-parameters validate-build summary dump-ctrees-topology-tool

all: validate-build $(EXEC)

summary:
	@:

# Pre-build validation - runs on every make
validate-build:
	@echo "Running pre-build validation..."
	@$(MAKE) MODEL=$(MODEL) SIMULATION=$(SIMULATION) --no-print-directory lint-parameters
	@echo "Pre-build validation passed"

# Tags live under refs/tags or in packed-refs, so a new tag regenerates the header too.
$(GIT_VERSION_H): $(wildcard $(GIT_DIR)/HEAD $(GIT_DIR)/index $(GIT_DIR)/packed-refs $(GIT_DIR)/refs/tags/*)
	@echo "Generating git version..."
	@scripts/generate_git_version.sh $@

# Install a mode marker's new content ($@.tmp) only when it differs from the old.
# GNU Make 3.81 compares file times in whole seconds, so a marker that replaces an
# old one is written in a later second than anything built under the old mode;
# otherwise a target from the same second would not look older than it and would
# be kept.
define replace_mode_marker
@if cmp -s $@.tmp $@ 2>/dev/null; then rm -f $@.tmp; else if [ -f $@ ]; then sleep 1 && touch $@.tmp; fi && mv $@.tmp $@; fi
endef

# Records the executable mode of the last link. Production and test builds use
# separate object trees but share the $(EXEC) (mimic) path, so without this a
# production build after a test build (or vice versa) might see its own objects
# as older than the existing binary and skip relinking, leaving a mismatched
# executable. The marker is shared (always under build/) and only rewritten when
# the mode changes, forcing a relink exactly on a mode switch.
EXEC_MODE_MARKER := build/.last_exec_mode
$(EXEC_MODE_MARKER): FORCE
	@mkdir -p build
	@{ \
		printf 'TEST_BUILD=%s\n' '$(TEST_BUILD)'; \
		printf 'USE-HDF5=%s\n' '$(USE-HDF5)'; \
		printf 'USE-MPI=%s\n' '$(USE-MPI)'; \
		printf 'MODEL=%s\n' '$(MODEL)'; \
		printf 'SIMULATION=%s\n' '$(SIMULATION)'; \
		printf 'EXTRA_LDFLAGS=%s\n' '$(EXTRA_LDFLAGS)'; \
	} > $@.tmp
	$(replace_mode_marker)

# Records the compile mode for object files. Make does not automatically know
# that variables embedded in CFLAGS changed between invocations, so this marker
# forces a rebuild when feature flags or selected packages change.
COMPILE_MODE_MARKER := $(BUILD_DIR)/.last_compile_mode
$(COMPILE_MODE_MARKER): FORCE
	@mkdir -p $(BUILD_DIR)
	@{ \
		printf 'TEST_BUILD=%s\n' '$(TEST_BUILD)'; \
		printf 'USE-HDF5=%s\n' '$(USE-HDF5)'; \
		printf 'USE-MPI=%s\n' '$(USE-MPI)'; \
		printf 'MODEL=%s\n' '$(MODEL)'; \
		printf 'SIMULATION=%s\n' '$(SIMULATION)'; \
		printf 'CC=%s\n' '$(CC)'; \
		printf 'EXTRA_CFLAGS=%s\n' '$(EXTRA_CFLAGS)'; \
	} > $@.tmp
	$(replace_mode_marker)

$(EXEC): $(OBJECTS) $(EXEC_MODE_MARKER)
	@echo "Linking $@..."
	$(CC) $(LDFLAGS) -o $@ $(OBJECTS) $(LIBS)
	@echo "Build complete"

$(OBJ_DIR)/%.o: %.c $(GIT_VERSION_H) Makefile $(COMPILE_MODE_MARKER)
	@mkdir -p $(dir $@) $(dir $(DEP_DIR)/$*.d)
	@echo "Compiling $<..."
	$(CC) $(CFLAGS) -MF $(DEP_DIR)/$*.d -c $< -o $@

-include $(DEPS)

# -----------------------------------------------------------------------------
# Property metadata auto-generation
# -----------------------------------------------------------------------------

# YAML metadata inputs for property generation
PROP_YAML := src/core/core_properties.yaml \
             $(wildcard $(MODEL_ROOT)/model_properties.yaml) \
             $(wildcard $(SIMULATION_ROOT)/halo_properties.yaml)

# Test builds merge fixture-owned test-only properties (TestDummyProperty, the
# RateFixture* properties and TestFixtureHistory) so the stamp re-fires if that file
# changes; production builds omit it entirely.
ifeq ($(TEST_BUILD),yes)
PROP_YAML += $(SRC_DIR)/module_system/test_fixture/test_properties.yaml
endif

# Generated headers and include fragments required by the C build
GEN_DIR := $(SRC_DIR)/include/generated
GENERATED_HEADERS := \
    $(GEN_DIR)/property_defs.h \
    $(GEN_DIR)/copy_to_output.inc \
    $(GEN_DIR)/hdf5_field_count.inc \
    $(GEN_DIR)/hdf5_field_definitions.inc \
    $(GEN_DIR)/hdf5_field_metadata.inc \
    $(GEN_DIR)/output_schema_writer.inc

PROP_STAMP := $(BUILD_DIR)/generated/property_generation.stamp

# Run the smart property generator once per make invocation so MODEL switches
# cannot reuse a stale generated schema.
$(PROP_STAMP): $(PROP_YAML) scripts/generate_properties.py FORCE
	@echo "Generating property code from metadata..."
	@$(PYTHON) scripts/generate_properties.py
	@mkdir -p $(BUILD_DIR)/generated
	@touch $@

# Generated headers depend on property YAML - kept for explicit dependency tracking
$(GENERATED_HEADERS): $(PROP_STAMP)
	@true

# -----------------------------------------------------------------------------
# Module metadata auto-generation
# -----------------------------------------------------------------------------

# YAML metadata inputs for module generation
MODULE_YAML := $(wildcard $(MODEL_ROOT)/module_info.yaml) \
               $(wildcard $(MODEL_ROOT)/shared/module_info.yaml) \
               $(wildcard $(MODEL_ROOT)/modules/*/module_info.yaml) \
               $(wildcard $(SRC_DIR)/module_system/test_*/module_info.yaml)

# Generated module registration files
MODULE_INIT_C := $(SRC_DIR)/module_system/generated/module_init.c
# Module validation script
MODULE_VALIDATOR := scripts/validate_modules.py

# Stamp lives in build/ (always cleaned) so the generator reliably runs on fresh builds.
# Using MODULE_INIT_C directly as the prereq failed: it survives make clean (lives in
# src/), and the := assignment order meant it expanded to empty at parse time anyway.
MODULE_STAMP := $(BUILD_DIR)/generated/module_registry.stamp

# Ensure object compilation waits for generated property and module registration outputs
$(OBJECTS): | $(GENERATED_HEADERS) $(MODULE_STAMP)

# Rule to (re)generate module registration code whenever YAML, the generator, or the
# shared processing-mode descriptors it reads change
$(MODULE_STAMP): $(MODULE_YAML) scripts/generate_module_registry.py scripts/module_modes.py FORCE
	@echo ""
	@echo "Generating module registration code from metadata (auto)..."
	@$(PYTHON) scripts/generate_module_registry.py
	@echo "Generated files for $(words $(MODULE_YAML)) module(s)"
	@mkdir -p $(BUILD_DIR)/generated
	@touch $@

# Generated module files depend on the stamp (mirrors GENERATED_HEADERS → PROP_STAMP)
$(MODULE_INIT_C): $(MODULE_STAMP)
	@true

# Ensure module_init.o waits for generated module registration code
$(OBJ_DIR)/src/module_system/generated/module_init.o: $(MODULE_INIT_C)

# -----------------------------------------------------------------------------
# Housekeeping Targets
# -----------------------------------------------------------------------------

clean: test-clean
	@echo "Cleaning..."
	rm -rf build $(EXEC)
	@echo "Clean complete"

tidy:
	@echo "Removing build artifacts..."
	rm -rf $(BUILD_DIR)

help:
	@echo "Mimic Build System"
	@echo ""
	@echo "Targets:"
	@echo "  make              - Build executable"
	@echo "  make info         - Show build configuration and library detection"
	@echo "  make clean        - Remove all build artifacts"
	@echo "  make tidy         - Remove build directory only"
	@echo "  make generate     - Generate all code from metadata"
	@echo "  make check-generated - Verify generated code is up-to-date"
	@echo "  make check-docs   - Validate documentation links and anchors"
	@echo "  make check-format - Check C and Python code formatting (no-modify)"
	@echo ""
	@echo "Module targets:"
	@echo "  make generate-modules   - Generate module registration code only"
	@echo "  make validate-modules   - Validate module metadata"
	@echo "  make lint-parameters    - Verify parameter usage matches declarations"
	@echo ""
	@echo "Test targets:"
	@echo "  make tests              - Run check-docs, validate-modules and the unit, integration, scientific tiers"
	@echo "  make tests-unit         - Run unit tests only"
	@echo "  make tests-integration  - Run integration tests only"
	@echo "  make tests-scientific   - Run scientific tests only"
	@echo "  make tests-horizontal-v3 - Run the version 3 reader, retention and identity battery and the mini-millennium-horizontal package tests on committed fixtures"
	@echo "  make tests-snapshot-global - Run the post_snapshot phase, typed callback/schema, sham and hod_populate batteries on the committed horizontal fixtures"
	@echo "  make tests-snapshot-global-sham - Run the unit and end-to-end tests of the sham package on the micro-uchuu-ascii-horizontal fixture, and its history test on those of mini-millennium-horizontal and mini-millennium"
	@echo "  make tests-snapshot-global-hod - Run the hod_populate unit and end-to-end tests under MODEL=hod on the micro-uchuu-ascii-horizontal fixture"
	@echo "  make tests-snapshot-global-identity - Compare disabled-mode post_snapshot output with the pinned pre-feature reference commit (cached worktrees; about a minute; REFERENCE_COMMIT=<hash> overrides)"
	@echo "  make tests-reference-identity REFERENCE_COMMIT=<hash> - Require byte-identical galaxy output between an ancestor commit and HEAD on real mini-Millennium (manual, 12 legs, or the 4 legs of each model REFERENCE_IDENTITY_MODELS names; the reference must carry each selected model with HEAD's run files; the byte gate for performance work; REFERENCE_IDENTITY_HEAD_EXTRA_CFLAGS/_LDFLAGS gate a candidate build)"
	@echo "  make tests-distributed  - Run the distributed horizontal gate: the MPI collectives control test, sham's completeness-floor test on three tasks, serial-versus-MPI identity at -np 1, 2, 3, 4 and 8 for halos-only, sage16, sage26, sham and hod, chunked legs (input.forest_chunks 2, 3, 8 serial and -np 2 x 2, -np 3 x 3 for halos-only, sage16, sage26 and hod, with the sham/hod chunked refusal), and an array-fixture leg (a halos-only test build whose per-snapshot TestFixtureHistory and created records are compared at every task and chunk count); needs mpicc/mpirun; MPIRUN=\"mpirun --oversubscribe\" for fewer cores; a few minutes; rebuild with make afterwards"
	@echo "  make tests-rate         - Run the rate battery: the rate fixtures and test_rate_jump on halos-only, vertical against horizontal on the committed mini-Millennium tree file and its conversion (explicit fixed and dynamic, implicit fixed, and explicit with the rate coefficients scaled by 1e3) and the horizontal run in three orders of the rate modules, then on the forest_blocks fixture serial against -np 1, 2, 3, 4, 8 and forest_chunks 2, 3, 8, every order of the four rate modules under both schemes, and record creation (created rows with non-zero fixture state) across task counts; needs mpicc/mpirun; MPIRUN=\"mpirun --oversubscribe\" for fewer cores; rebuild with make afterwards. The integrator cost driver is separate: python3 tests/manual/run_rate_cost.py (needs a built tree)"
	@echo "  make tests-converter    - Run the converter self-tests (manual, ~6 min; not run by make tests)"
	@echo "  make tests-bench        - Run the bench self-tests (manual, ~7 min; the three test classes that run ./mimic need it built for sage16 on mini-millennium with the mini-millennium trees and otherwise skip; not run by make tests)"
	@echo "  make tests-ladder       - Run the lab-ladder experiment self-tests (manual, ~3 min; needs no Mimic build and no tree data, only git, make and the venv stack; not run by make tests)"
	@echo "  make tests summary      - Run make tests with concise warning/failure/skip output"
	@echo "  make test-clean         - Clean test artifacts"
	@echo "  make generate-test-registry - Discover selected tests"
	@echo "  make dump-ctrees-topology-tool - Build the reference-topology dump harness (convert/mimic-convert)"
	@echo ""
	@echo "Options:"
	@echo "  Defaults: MODEL=sage16 SIMULATION=mini-millennium"
	@echo "  make MODEL=sham SIMULATION=micro-uchuu-ascii-horizontal - Build the SHAM example"
	@echo "  make SIM=mini-millennium                    - Shorthand for SIMULATION=<name>"
	@echo "  make USE-HDF5=no                       - Disable HDF5 support"
	@echo "  make USE-MPI=yes                       - Enable MPI support"
	@echo "  make -j4                               - Parallel build"
	@echo ""
	@echo "Tips:"
	@echo "  - Use 'make info' to see detected libraries and configuration"
	@echo "  - Parallel builds significantly speed up compilation: make -j$$(nproc)"
	@echo ""
	@echo "Notes:"
	@echo "  Code is auto-regenerated when YAML metadata changes:"
	@echo ""
	@echo "  Property metadata (simulations/<simulation>/halo_properties.yaml and models/<model>/model_properties.yaml):"
	@echo "    - src/include/generated/property_defs.h"
	@echo "    - src/include/generated/populate_halo_payload.inc"
	@echo "    - src/include/generated/copy_to_output.inc"
	@echo "    - src/include/generated/hdf5_field_*.inc"
	@echo "    - src/include/generated/output_schema_writer.inc"
	@echo ""
	@echo "  Module metadata (models/<model>/modules/*/module_info.yaml):"
	@echo "    - src/module_system/generated/module_init.c"
	@echo "    - tests/generated/module_sources.txt"

# Show build configuration and detected libraries
info:
	@echo "Mimic Build Configuration"
	@echo "========================="
	@echo ""
	@echo "Compiler: $(CC) ($$($(CC) --version 2>/dev/null | head -1))"
	@echo "Model set: $(MODEL) ($(MODEL_ROOT))"
	@echo "Simulation: $(SIMULATION) ($(SIMULATION_ROOT))"
	@echo "Build flags: $(CFLAGS)"
	@echo "Link flags: $(LDFLAGS)"
	@echo ""
	@echo "Library Detection:"
	@echo "------------------"
	@echo "YAML library: $(if $(filter yes,$(YAML_FOUND)),✓ Found,✗ Not found)"
ifeq ($(USE-HDF5),yes)
	@echo "HDF5 support: $(if $(filter yes,$(HDF5_FOUND)),✓ Enabled and found,✗ Enabled but not found)"
else
	@echo "HDF5 support: ✗ Disabled (set USE-HDF5=yes to enable)"
endif
ifdef USE-MPI
	@echo "MPI support: ✓ Enabled (using $(CC))"
else
	@if command -v mpicc >/dev/null 2>&1; then \
		echo "MPI support: ✗ Disabled (mpicc available, use USE-MPI=yes to enable)"; \
	else \
		echo "MPI support: ✗ Disabled (mpicc not installed)"; \
	fi
endif
	@echo ""
	@echo "Detection methods used:"
	@if pkg-config --exists yaml-0.1 2>/dev/null; then \
		echo "  YAML: pkg-config ($(shell pkg-config --modversion yaml-0.1 2>/dev/null))"; \
	elif command -v brew >/dev/null 2>&1 && brew --prefix libyaml >/dev/null 2>&1; then \
		echo "  YAML: Homebrew at $(shell brew --prefix libyaml)"; \
	else \
		echo "  YAML: System paths"; \
	fi
ifeq ($(USE-HDF5),yes)
	@if pkg-config --exists hdf5 2>/dev/null; then \
		echo "  HDF5: pkg-config ($(shell pkg-config --modversion hdf5 2>/dev/null))"; \
	elif command -v brew >/dev/null 2>&1 && brew --prefix hdf5 >/dev/null 2>&1; then \
		echo "  HDF5: Homebrew at $(shell brew --prefix hdf5)"; \
	else \
		echo "  HDF5: System paths"; \
	fi
endif
	@echo ""
	@echo "Python Environment:"
	@echo "-------------------"
	@$(PYTHON) scripts/report_python_env.py || echo "Python environment report unavailable"
	@echo "Module count: $(words $(MODULE_YAML))"
	@echo "Source files: $(words $(SOURCES))"
	@echo "Object files: $(words $(OBJECTS))"
	@echo ""

# -----------------------------------------------------------------------------
# Code Generation & Validation Targets
# -----------------------------------------------------------------------------

# Code generation from metadata (smart - only regenerates what changed)
generate:
	@$(PYTHON) scripts/generate_properties.py
	@$(PYTHON) scripts/generate_module_registry.py
	@$(PYTHON) scripts/generate_test_inputs.py

generate-modules:
	@$(PYTHON) scripts/generate_module_registry.py

generate-test-inputs:
	@$(PYTHON) scripts/generate_test_inputs.py

validate-modules:
	@echo "Validating module metadata..."
	@$(PYTHON) scripts/validate_modules.py

lint-parameters:
	@echo "Linting parameter usage..."
	@echo ""
	@$(PYTHON) scripts/lint_parameter_usage.py

check-generated:
	@$(PYTHON) scripts/check_generated.py

check-docs:
	@$(PYTHON) scripts/check_docs.py

check-format:
	@echo "Checking C formatting..."
	@find . \( -path ./build -o -path ./mimic_venv -o -path ./sage-code -o -path ./archive \
	    -o -path ./output -o -name "generated" \) -prune \
	    -o \( -name "*.c" -o -name "*.h" \) -print \
	    | xargs $(CLANG_FORMAT) --dry-run --Werror
	@echo "Checking Python formatting..."
	@$(PYTHON) -c 'import black, isort' 2>/dev/null || { \
	    echo "ERROR: black/isort not importable by $(PYTHON)."; \
	    echo "  Install the pinned versions: ./scripts/first_run.sh, or"; \
	    echo "  mimic_venv/bin/pip install -r requirements.txt"; \
	    exit 1; }
	@$(PYTHON) -m black --check .
	@$(PYTHON) -m isort --check-only .
	@echo "Format checks passed"

# Test registry generation (auto-discovers core, selected-simulation, and selected-model tests)
generate-test-registry:
	@$(PYTHON) scripts/generate_test_registry.py
	@$(PYTHON) scripts/generate_test_inputs.py

# -----------------------------------------------------------------------------
# Test Targets
# -----------------------------------------------------------------------------

# Colour: source scripts/lib/colors.sh per shell invocation, print via printf
# (echo's \033 handling is shell-dependent; printf's is portable).

define RUN_PYTHON_TEST_REGISTRY
	@. scripts/lib/colors.sh; . scripts/lib/test_tally.sh; \
	export MODEL='$(MODEL)' SIMULATION='$(SIMULATION)'; \
	FAILED=0; \
	FAILED_TESTS=""; \
	if [ "$(TEST_SUMMARY)" != "1" ]; then \
		echo "Running $(1) tests from registry..."; \
	fi; \
	for test in $$(grep -v '^#' build/generated/$(2)_tests.txt | grep -v '^$$'); do \
		if [ "$(TEST_SUMMARY)" != "1" ]; then \
			echo ""; \
			printf "$${BLUE}Running: %s$${NC}\n" "$$test"; \
		fi; \
		if ! run_tallied $(PYTHON) $$test; then \
			FAILED=1; \
			FAILED_TESTS="$$FAILED_TESTS $$test"; \
		fi; \
	done; \
	$(MAKE) MODEL=$(MODEL) SIMULATION=$(SIMULATION) generate >/dev/null 2>&1 || true; \
	if [ "$(TEST_SUMMARY)" != "1" ]; then \
		echo ""; \
	fi; \
	print_tally_line $(3); \
	if [ $$FAILED -eq 1 ]; then \
		mkdir -p build; \
		for test in $$FAILED_TESTS; do \
			failure="$(2): $$test"; \
			grep -qxF "$$failure" build/.test_failures 2>/dev/null || echo "$$failure" >> build/.test_failures; \
		done; \
		printf "$${RED}=== TLDR: $(3) TESTS FAILED ===$${NC}\n"; \
		printf "$${RED}Failed tests:$${NC}\n"; \
		for test in $$FAILED_TESTS; do \
			echo "  - $$test"; \
		done; \
		echo ""; \
		exit 1; \
	else \
		printf "$${GREEN}=== TLDR: ALL $(3) TESTS PASSED ===$${NC}\n"; \
		echo ""; \
	fi
endef

# For infrastructure steps (build, generate, validate): silence on success,
# show full output on failure so the developer can diagnose.
define RUN_SUMMARY_AWARE
	@if [ "$(TEST_SUMMARY)" = "1" ]; then \
		output_file=$$(mktemp "$${TMPDIR:-/tmp}/mimic-make.XXXXXX") || exit 1; \
		if $(1) > "$$output_file" 2>&1; then \
			rm -f "$$output_file"; \
		else \
			rc=$$?; \
			cat "$$output_file"; \
			rm -f "$$output_file"; \
			exit $$rc; \
		fi; \
	else \
		$(1); \
	fi
endef

# For infrastructure steps that should not abort the top-level aggregate target:
# silence successful runs, show failed command output under a heading naming the check
# (before the captured output in summary mode, after the streamed output otherwise),
# then record the suite label.
define RUN_SUMMARY_AWARE_RECORD
	@. scripts/lib/colors.sh; \
	if [ "$(TEST_SUMMARY)" = "1" ]; then \
		output_file=$$(mktemp "$${TMPDIR:-/tmp}/mimic-make.XXXXXX") || exit 1; \
		if $(1) > "$$output_file" 2>&1; then \
			rm -f "$$output_file"; \
		else \
			printf "$${RED}=== CHECK FAILED: $(2) ===$${NC}\n"; \
			cat "$$output_file"; \
			rm -f "$$output_file"; \
			echo ""; \
			grep -qxF "$(2)" build/.test_failures 2>/dev/null || echo "$(2)" >> build/.test_failures; \
		fi; \
	else \
		if ! $(1); then \
			printf "$${RED}=== CHECK FAILED: $(2) ===$${NC}\n"; \
			grep -qxF "$(2)" build/.test_failures 2>/dev/null || echo "$(2)" >> build/.test_failures; \
		fi; \
	fi
endef

tests:
	@echo "Cleaning and building once for the test tiers..."
	@. scripts/lib/colors.sh; \
	output_file=$$(mktemp "$${TMPDIR:-/tmp}/mimic-make.XXXXXX") || exit 1; \
	if ! { $(MAKE) clean && $(MAKE) MODEL=$(MODEL) SIMULATION=$(SIMULATION) generate-test-registry; } > "$$output_file" 2>&1; then \
		cat "$$output_file"; \
		rm -f "$$output_file"; \
		printf "$${RED}ERROR: test preamble (clean / generate-test-registry) failed — output above$${NC}\n"; \
		exit 1; \
	fi; \
	rm -f "$$output_file"
	$(call RUN_SUMMARY_AWARE,$(MAKE) MODEL=$(MODEL) SIMULATION=$(SIMULATION) USE-HDF5=yes,build)
	@mkdir -p build
	@rm -f build/.test_failures
	@echo ""
	$(call RUN_SUMMARY_AWARE_RECORD,$(MAKE) MODEL=$(MODEL) SIMULATION=$(SIMULATION) check-docs,docs)
	@if [ "$(TEST_SUMMARY)" != "1" ]; then echo ""; fi
	$(call RUN_SUMMARY_AWARE_RECORD,$(MAKE) MODEL=$(MODEL) SIMULATION=$(SIMULATION) validate-modules,validate-modules)
	@if [ "$(TEST_SUMMARY)" != "1" ]; then echo ""; fi
	@$(MAKE) MODEL=$(MODEL) SIMULATION=$(SIMULATION) tests-unit || { grep -q '^unit:' build/.test_failures 2>/dev/null || grep -qx unit build/.test_failures 2>/dev/null || echo "unit" >> build/.test_failures; true; }
	@$(MAKE) MODEL=$(MODEL) SIMULATION=$(SIMULATION) tests-integration || { grep -q '^integration:' build/.test_failures 2>/dev/null || grep -qx integration build/.test_failures 2>/dev/null || echo "integration" >> build/.test_failures; true; }
	@$(MAKE) MODEL=$(MODEL) SIMULATION=$(SIMULATION) tests-scientific || { grep -q '^scientific:' build/.test_failures 2>/dev/null || grep -qx scientific build/.test_failures 2>/dev/null || echo "scientific" >> build/.test_failures; true; }
	@if [ "$(TEST_SUMMARY)" = "1" ]; then echo ""; else echo ""; echo ""; fi
	@. scripts/lib/colors.sh; \
	if [ -f build/.test_failures ]; then \
		printf "$${RED}############################################################$${NC}\n"; \
		printf "$${RED}=== TLDR: FAILED TESTS/SUITES ===$${NC}\n"; \
		while IFS= read -r failure; do \
			echo "  - $$failure"; \
		done < build/.test_failures; \
		printf "$${RED}############################################################$${NC}\n"; \
	else \
		printf "$${GREEN}############################################################$${NC}\n"; \
		printf "$${GREEN}=== TLDR: ALL TESTS AND CHECKS PASSED ===$${NC}\n"; \
		printf "$${GREEN}############################################################$${NC}\n"; \
	fi
	@echo ""
	@if [ -f build/.test_failures ]; then \
		rm -f build/.test_failures; \
		exit 1; \
	fi

# Converter self-tests: stdlib-unittest suite for convert/mimic-convert/ (the
# external merger-tree converters). Independent of MODEL/SIMULATION and of the C
# build. Manual: `make tests` does not run it; CI does (when to run it: the Testing
# section of docs/DEVELOPER-GUIDE.md). It needs the venv stack (pandas, h5py), which
# $(PYTHON) finds in mimic_venv when no virtualenv is activated.
tests-converter:
	@. scripts/lib/colors.sh; \
	printf "$${BLUE}============================================================$${NC}\n"; \
	printf "$${BLUE}RUNNING CONVERTER TESTS$${NC}\n"; \
	printf "$${BLUE}============================================================$${NC}\n"
	@. scripts/lib/colors.sh; . scripts/lib/test_tally.sh; \
	run_tallied env PYTHONPATH=tests $(PYTHON) -m framework.unittest_runner \
	    convert/mimic-convert/tests; \
	rc=$$?; \
	print_tally_line Converter; \
	if [ $$rc -ne 0 ]; then \
		mkdir -p build; \
		failed_modules=$$(printf '%s\n' $$TALLY_FAIL_NAMES \
		    | sed 's/^unittest\.loader\._FailedTest\.//; s/\..*//' | sort -u); \
		for module in $$failed_modules; do \
			failure="converter: convert/mimic-convert/tests/$$module.py"; \
			grep -qxF "$$failure" build/.test_failures 2>/dev/null || echo "$$failure" >> build/.test_failures; \
		done; \
		printf "$${RED}=== TLDR: CONVERTER TESTS FAILED ===$${NC}\n"; \
		printf "$${RED}Failed tests:$${NC}\n"; \
		for module in $$failed_modules; do \
			echo "  - convert/mimic-convert/tests/$$module.py"; \
		done; \
		echo ""; \
		exit 1; \
	else \
		printf "$${GREEN}=== TLDR: ALL CONVERTER TESTS PASSED ===$${NC}\n"; \
		echo ""; \
	fi

# Bench self-tests: stdlib-unittest suite for bench/mimic-bench/ (calibrating a model package
# against observations through Mimic's run-file interface). Independent of MODEL/SIMULATION.
# Manual, about 7 minutes: `make tests` does not run it; CI does. Like the converter suite it
# needs the venv stack (numpy, scipy, h5py, PyYAML, matplotlib, scikit-learn). The three test
# classes that run ./mimic need it built for sage16 on mini-millennium, with the mini-millennium
# trees, and skip with a stated reason without them.
tests-bench:
	@. scripts/lib/colors.sh; \
	printf "$${BLUE}============================================================$${NC}\n"; \
	printf "$${BLUE}RUNNING BENCH TESTS$${NC}\n"; \
	printf "$${BLUE}============================================================$${NC}\n"
	@. scripts/lib/colors.sh; . scripts/lib/test_tally.sh; \
	run_tallied env PYTHONPATH=tests $(PYTHON) -m framework.unittest_runner \
	    bench/mimic-bench/tests; \
	rc=$$?; \
	print_tally_line Bench; \
	if [ $$rc -ne 0 ]; then \
		mkdir -p build; \
		failed_modules=$$(printf '%s\n' $$TALLY_FAIL_NAMES \
		    | sed 's/^unittest\.loader\._FailedTest\.//; s/\..*//' | sort -u); \
		for module in $$failed_modules; do \
			failure="bench: bench/mimic-bench/tests/$$module.py"; \
			grep -qxF "$$failure" build/.test_failures 2>/dev/null || echo "$$failure" >> build/.test_failures; \
		done; \
		printf "$${RED}=== TLDR: BENCH TESTS FAILED ===$${NC}\n"; \
		printf "$${RED}Failed tests:$${NC}\n"; \
		for module in $$failed_modules; do \
			echo "  - bench/mimic-bench/tests/$$module.py"; \
		done; \
		echo ""; \
		exit 1; \
	else \
		printf "$${GREEN}=== TLDR: ALL BENCH TESTS PASSED ===$${NC}\n"; \
		echo ""; \
	fi

# Lab-ladder self-tests: stdlib-unittest suite for experiments/lab-ladder/ (the run files, driver,
# checks, reducer and plotter of the ladder). Independent of MODEL/SIMULATION. Manual, about 3
# minutes: `make tests` does not run it; CI does. It needs no Mimic build and no merger-tree data
# (its driver tests use a stand-in repository and a stand-in Mimic), only git, make and the venv
# stack (PyYAML, numpy, h5py, matplotlib).
tests-ladder:
	@. scripts/lib/colors.sh; \
	printf "$${BLUE}============================================================$${NC}\n"; \
	printf "$${BLUE}RUNNING LADDER TESTS$${NC}\n"; \
	printf "$${BLUE}============================================================$${NC}\n"
	@. scripts/lib/colors.sh; . scripts/lib/test_tally.sh; \
	run_tallied env PYTHONPATH=tests $(PYTHON) -m framework.unittest_runner \
	    experiments/lab-ladder/tests; \
	rc=$$?; \
	print_tally_line Ladder; \
	if [ $$rc -ne 0 ]; then \
		mkdir -p build; \
		failed_modules=$$(printf '%s\n' $$TALLY_FAIL_NAMES \
		    | sed 's/^unittest\.loader\._FailedTest\.//; s/\..*//' | sort -u); \
		for module in $$failed_modules; do \
			failure="ladder: experiments/lab-ladder/tests/$$module.py"; \
			grep -qxF "$$failure" build/.test_failures 2>/dev/null || echo "$$failure" >> build/.test_failures; \
		done; \
		printf "$${RED}=== TLDR: LADDER TESTS FAILED ===$${NC}\n"; \
		printf "$${RED}Failed tests:$${NC}\n"; \
		for module in $$failed_modules; do \
			echo "  - experiments/lab-ladder/tests/$$module.py"; \
		done; \
		echo ""; \
		exit 1; \
	else \
		printf "$${GREEN}=== TLDR: ALL LADDER TESTS PASSED ===$${NC}\n"; \
		echo ""; \
	fi

tests-unit:
	@. scripts/lib/colors.sh; \
	printf "$${BLUE}============================================================$${NC}\n"; \
	printf "$${BLUE}RUNNING UNIT TESTS$${NC}\n"; \
	printf "$${BLUE}============================================================$${NC}\n"
	$(call RUN_SUMMARY_AWARE,MIMIC_TEST_BUILD=1 MODEL='$(MODEL)' SIMULATION='$(SIMULATION)' $(PYTHON) scripts/generate_test_registry.py --strict,generate-test-registry)
	$(call RUN_SUMMARY_AWARE,MODEL='$(MODEL)' SIMULATION='$(SIMULATION)' $(PYTHON) scripts/generate_test_inputs.py,generate-test-inputs)
	@cd tests/unit && MIMIC_RECORD_TEST_FAILURES=1 ./run_tests.sh

# The tiers run the TEST_BUILD executable, so their registries are generated with
# MIMIC_TEST_BUILD=1: that is what admits the framework fixtures' own tests under
# src/module_system/test_*/_tests (tests/unit/run_tests.sh sets it for the unit tier itself).
# One canned recipe for the Python test tiers: $(1) registry name (also the
# TLDR label uppercased via $(3)), $(2) banner text.
define RUN_PYTHON_TIER
	$(call RUN_SUMMARY_AWARE,$(MAKE) MODEL=$(MODEL) SIMULATION=$(SIMULATION) TEST_BUILD=yes generate validate-build $(EXEC),build $(1) test executable)
	@if [ "$(TEST_SUMMARY)" != "1" ]; then echo ""; fi
	@. scripts/lib/colors.sh; \
	printf "$${BLUE}============================================================$${NC}\n"; \
	printf "$${BLUE}RUNNING $(2) TESTS$${NC}\n"; \
	printf "$${BLUE}============================================================$${NC}\n"
	$(call RUN_SUMMARY_AWARE,MIMIC_TEST_BUILD=1 MODEL='$(MODEL)' SIMULATION='$(SIMULATION)' $(PYTHON) scripts/generate_test_registry.py --strict,generate-test-registry)
	$(call RUN_SUMMARY_AWARE,MODEL='$(MODEL)' SIMULATION='$(SIMULATION)' $(PYTHON) scripts/generate_test_inputs.py,generate-test-inputs)
	@if [ "$(TEST_SUMMARY)" != "1" ]; then echo ""; fi
	$(call RUN_PYTHON_TEST_REGISTRY,$(1),$(1),$(3))
endef

tests-integration:
	$(call RUN_PYTHON_TIER,integration,INTEGRATION,INTEGRATION)

tests-scientific:
	$(call RUN_PYTHON_TIER,scientific,SCIENTIFIC VALIDATION,SCIENTIFIC)

# Version 3 horizontal fixture battery. These tests only run under
# SIMULATION=mini-millennium-horizontal (they do not apply under the default pair), so
# this target builds that pair itself, runs exactly the fixture-backed C and
# Python tests, and fails on any non-zero exit or any unexpected
# `MIMIC_RESULT: SKIP` or `MIMIC_RESULT: NA` (every case here is meant to apply,
# so an NA means a guard is wrong). test_int_link_package_rejects_v3 is the one
# allowlisted NA: it does not apply under this package (the compiled package
# stores links as long long). Needs no real dataset. Keep it narrow: the whole
# integration tier also runs under this pair on committed fixtures, but its
# vertical-only tests are legitimately NA there, which this target's gate would
# reject. The generated code is regenerated for the caller's MODEL/SIMULATION on
# every path, including a failed build, so the tree is never left bound to the
# horizontal pair; rebuild the executable with `make`. run_tests.sh refreshes
# the test registry and inputs itself.
HV3_MODEL := halos-only
HV3_SIMULATION := mini-millennium-horizontal
HV3_LOG := build/horizontal_v3_tests.log
HV3_UNIT_TESTS := test_horizontal_v3_reader test_horizontal_retention_budget test_unit_horizontal_retention test_unit_horizontal_identity
HV3_PY_TESTS := simulations/$(HV3_SIMULATION)/_tests/integration/test_gap_retention.py simulations/$(HV3_SIMULATION)/_tests/integration/test_schema_conformance.py simulations/$(HV3_SIMULATION)/_tests/integration/test_chunked_sweep.py

tests-horizontal-v3:
	$(MAKE) MODEL=$(HV3_MODEL) SIMULATION=$(HV3_SIMULATION) TEST_BUILD=yes generate validate-build $(EXEC) \
		|| { $(MAKE) MODEL=$(MODEL) SIMULATION=$(SIMULATION) generate; exit 1; }
	@mkdir -p build; : > $(HV3_LOG); rc=0; \
	(cd tests/unit && MODEL='$(HV3_MODEL)' SIMULATION='$(HV3_SIMULATION)' ./run_tests.sh $(HV3_UNIT_TESTS)) >> $(HV3_LOG) 2>&1 || rc=1; \
	for test in $(HV3_PY_TESTS); do \
		MODEL='$(HV3_MODEL)' SIMULATION='$(HV3_SIMULATION)' $(PYTHON) $$test >> $(HV3_LOG) 2>&1 || rc=1; \
	done; \
	skips=$$(grep -E '^MIMIC_RESULT: (SKIP|NA) ' $(HV3_LOG) \
		| grep -v -E '^MIMIC_RESULT: NA test_int_link_package_rejects_v3 '); \
	if [ -n "$$skips" ]; then \
		echo "Unexpected skips or not-applicable cases:"; echo "$$skips"; rc=1; \
	fi; \
	if [ $$rc -ne 0 ]; then echo "FAIL: tests-horizontal-v3 (see $(HV3_LOG))"; \
	else echo "PASS: tests-horizontal-v3 ($(words $(HV3_UNIT_TESTS)) C tests," \
		"$(words $(HV3_PY_TESTS)) Python tests, no unexpected skips or N/A)"; fi; \
	echo $$rc > build/.horizontal_v3_status
	$(MAKE) MODEL=$(MODEL) SIMULATION=$(SIMULATION) generate
	@echo "Generated code restored for MODEL=$(MODEL) SIMULATION=$(SIMULATION); rebuild the executable with 'make'."
	@test "$$(cat build/.horizontal_v3_status)" = 0

# Snapshot-global fixture battery (tests/manual/run_snapshot_global_battery.py has the steps,
# the marker policy and the restore of the caller's generated code; rebuild with `make` after).
# The -sham and -hod targets run only the sham and hod_populate groups. Needs no real
# dataset.
SG_RUNNER := MODEL='$(MODEL)' SIMULATION='$(SIMULATION)' $(PYTHON) tests/manual/run_snapshot_global_battery.py

tests-snapshot-global:
	@$(SG_RUNNER)

tests-snapshot-global-sham:
	@$(SG_RUNNER) --only sham

tests-snapshot-global-hod:
	@$(SG_RUNNER) --only hod

# Distributed identity gate (tests/manual/test_distributed_identity.py has the steps): the MPI
# control test of the snapshot collectives and sham's completeness-floor test, then halos-only, sage16, sage26, sham and hod on the
# committed forest_blocks fixture, serial against USE-MPI=yes at -np 1, 2, 3, 4 and 8, the
# chunked legs (input.forest_chunks 2, 3, 8 serial and -np 2 x 2, -np 3 x 3 for halos-only,
# sage16, sage26 and the hod variant without its audit; sham and the shipped hod run file refused),
# and the array-fixture leg (a halos-only test build whose per-snapshot array TestFixtureHistory and
# created records get the same rank-count and chunked legs and a rule check of the array).
# Needs mpicc/mpirun; MPIRUN (environment, default mpirun) is the launcher,
# e.g. MPIRUN="mpirun --oversubscribe" on a machine with fewer than 8 cores. Writes
# build/distributed_tests.log, restores the caller's generated code; rebuild with `make` after.
.PHONY: tests-distributed
tests-distributed:
	@MODEL='$(MODEL)' SIMULATION='$(SIMULATION)' $(PYTHON) tests/manual/test_distributed_identity.py

# Manual disabled-mode identity against the pinned pre-feature reference commit
# (REFERENCE_COMMIT=<hash> overrides it); writes build/snapshot_global_identity.log itself.
tests-snapshot-global-identity:
	@$(PYTHON) tests/manual/test_snapshot_disabled_identity.py

# Manual byte identity of HEAD against a required ancestor commit (REFERENCE_COMMIT=<hash>) on the
# real mini-Millennium data, both drivers, halos-only, sage16 and sage26, fixed and dynamic timestepping; writes
# build/reference_identity.log itself.
tests-reference-identity:
	@$(PYTHON) tests/manual/test_reference_identity.py

# Rate battery (tests/manual/run_rate_battery.py has the legs): the rate fixtures and test_rate_jump
# on halos-only, built as test builds. Cross-driver identity on the committed mini-Millennium tree
# file and its conversion (explicit fixed and dynamic, implicit fixed, and explicit with the rate
# coefficients scaled by 1e3), the horizontal run in three orders of the rate modules, the shipped
# run files of sage16rate and sage26rate under both drivers on the same data, then on the
# committed forest_blocks fixture: serial against USE-MPI=yes at -np 1, 2, 3, 4 and 8 and against
# input.forest_chunks 2, 3 and 8, every order of the four rate modules under both schemes, and
# record creation across task counts. CI runs it whole; RATE_BATTERY_ARGS="--only <leg>" is a
# development aid whose run is not the gate. Needs mpicc/mpirun; MPIRUN (environment, default
# mpirun) is the launcher. Writes build/rate_tests.log, restores the caller's generated code;
# rebuild with `make` after. The integrator cost driver is not part of it: python3
# tests/manual/run_rate_cost.py (standard library only, needs a built tree).
tests-rate:
	@MODEL='$(MODEL)' SIMULATION='$(SIMULATION)' $(PYTHON) tests/manual/run_rate_battery.py $(RATE_BATTERY_ARGS)

# Reference source-dump harness: read-only, loads forests through the selected
# vertical reader and dumps their literal link fields and core payload for the
# converter's generalisation acceptance comparator. Not part of `make tests`;
# build on demand. See tests/unit/tools/dump_ctrees_topology.c.
dump-ctrees-topology-tool:
	@MODEL=$(MODEL) SIMULATION=$(SIMULATION) tests/unit/tools/build_topology_dump.sh

test-clean:
	@echo "Cleaning test artifacts..."
	@rm -rf tests/unit/build
	@rm -rf tests/unit/tools/build
	@rm -rf tests/data/output/binary/*
	@rm -rf tests/data/output/hdf5/*
	@mkdir -p tests/data/output/binary
	@mkdir -p tests/data/output/hdf5
	@find tests -name __pycache__ -type d -prune -exec rm -rf {} +
	@find tests -name '*.pyc' -delete
	@echo "Test artifacts cleaned"
