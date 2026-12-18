#!/bin/bash

# Mimic First Run Setup Script
# This script sets up Mimic from a fresh GitHub clone by:
# 1. Creating necessary directories
# 2. Downloading mini-Millennium simulation trees
# 3. Setting up Python plotting environment
# 4. Validating shipped run and simulation configuration

set -e  # Exit on any error

echo "=========================================="
echo "Mimic First Run Setup Script"
echo "=========================================="
echo ""
echo "Welcome to Mimic - a physics-agnostic galaxy evolution framework!"
echo "This script will set up Mimic from a fresh GitHub clone."
echo ""
echo "For the latest updates, visit: https://github.com/darrencroton/mimic"
echo ""

# Ensure we're in the correct directory
# Script is in scripts/ subdirectory, so get parent directory (repo root)
SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" &> /dev/null && pwd )"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"
RUN_FILE="models/sage16/input/sage16_mini-millennium.yaml"
SIM_CONFIG_FILE="simulations/mini-millennium/simulation_info.yaml"
cd "$REPO_ROOT"

if [[ ! -f "README.md" ]] || [[ ! -f "Makefile" ]] || [[ ! -d "src" ]]; then
    echo "ERROR: Mimic repository root not found at: $REPO_ROOT"
    echo "Expected README.md, Makefile, and src/ to exist there."
    echo "Please run this script from within the Mimic repository: ./scripts/first_run.sh"
    exit 1
fi

echo "✓ Confirmed we're in the Mimic root directory: $REPO_ROOT"
echo ""

# Step 1: Create directory structure
echo "Step 1: Creating directory structure..."
echo "----------------------------------------"

echo "Creating ./simulations/mini-millennium/snapshots directory..."
mkdir -p simulations/mini-millennium/snapshots
echo "✓ Created simulations/mini-millennium/snapshots"

echo ""

# Step 2: Download mini-Millennium simulation trees
echo "Step 2: Downloading mini-Millennium simulation trees..."
echo "--------------------------------------------------------"

cd simulations/mini-millennium/snapshots

if [[ -f "trees_063.7" ]]; then
    echo "✓ mini-Millennium trees already present. Skipping download."
else
    echo "Checking for download tools (wget or curl)..."
    
    DOWNLOAD_CMD=""
    if command -v wget &> /dev/null; then
        echo "✓ Using wget for download"
        DOWNLOAD_CMD="wget"
    elif command -v curl &> /dev/null; then
        echo "✓ Using curl for download"
        DOWNLOAD_CMD="curl -L -O"
    else
        echo "ERROR: Neither wget nor curl are available."
        echo "Please install wget or curl to download the simulation trees."
        exit 1
    fi
    
    echo "Downloading mini-Millennium tree files..."
    if [[ "$DOWNLOAD_CMD" == "wget" ]]; then
        wget "https://www.dropbox.com/s/l5ukpo7ar3rgxo4/mini-millennium-treefiles.tar?dl=0" -O "mini-millennium-treefiles.tar"
    else
        curl -L -o "mini-millennium-treefiles.tar" "https://www.dropbox.com/s/l5ukpo7ar3rgxo4/mini-millennium-treefiles.tar?dl=0"
    fi
    
    if [[ $? -ne 0 ]]; then
        echo "ERROR: Failed to download tree files."
        echo "Please check your internet connection and try again."
        echo "If the problem persists, please open an issue at:"
        echo "https://github.com/darrencroton/mimic/issues"
        exit 1
    fi
    
    echo "✓ Downloaded tree files successfully"
    echo "Extracting tree files..."
    
    tar -xf mini-millennium-treefiles.tar
    if [[ $? -ne 0 ]]; then
        echo "ERROR: Failed to extract tree files."
        echo "The downloaded file may be corrupted. Please try again."
        exit 1
    fi
    
    rm -f mini-millennium-treefiles.tar
    echo "✓ Extracted and cleaned up tree files"
fi

echo "✓ mini-Millennium trees are ready in: $(pwd)"
echo ""

# Step 3: Set up Python plotting environment
echo "Step 3: Setting up Python plotting environment..."
echo "--------------------------------------------------"

cd "$REPO_ROOT"

# Find Python. Mimic is developed and tested on one version, the one named in
# .python-version (CI reads the same file), and mimic_venv is built on it.
REQUIRED_PYTHON="$(tr -d '[:space:]' < .python-version)"
python_minor() { "$1" -c 'import sys; print("%d.%d" % sys.version_info[:2])'; }

# Each candidate is run, not only found by name: a version-manager shim or wrapper may run
# another Python, or none. PYTHON_MINOR is the version the chosen interpreter reports.
if PYTHON_MINOR="$(python_minor "python${REQUIRED_PYTHON}" 2> /dev/null)" \
    && [[ "$PYTHON_MINOR" == "$REQUIRED_PYTHON" ]]; then
    PYTHON_CMD="python${REQUIRED_PYTHON}"
elif [[ "${MIMIC_ALLOW_UNTESTED_PYTHON:-}" == "1" ]] \
    && PYTHON_MINOR="$(python_minor python3 2> /dev/null)" \
    && [[ "$PYTHON_MINOR" =~ ^3\.[0-9]+$ ]]; then
    PYTHON_CMD="python3"
    echo "⚠ WARNING: python${REQUIRED_PYTHON} not found; MIMIC_ALLOW_UNTESTED_PYTHON=1, so using"
    echo "  python3 (Python ${PYTHON_MINOR}), which Mimic is not tested on."
else
    echo "ERROR: no working python${REQUIRED_PYTHON} found on PATH."
    echo "Mimic is developed and tested on Python ${REQUIRED_PYTHON} only (.python-version). Install it:"
    echo "  any platform: uv python install ${REQUIRED_PYTHON}"
    echo "  macOS:        brew install python@${REQUIRED_PYTHON}"
    echo "  Linux:        your package manager's python${REQUIRED_PYTHON} and its venv package"
    echo "To use another Python 3 anyway, rerun with MIMIC_ALLOW_UNTESTED_PYTHON=1."
    exit 1
fi

echo "✓ Found Python: $($PYTHON_CMD --version)"

# Check for libyaml (required for YAML parameter files)
echo ""
echo "Checking for libyaml library..."
if pkg-config --exists yaml-0.1 2>/dev/null; then
    echo "✓ Found libyaml: $(pkg-config --modversion yaml-0.1)"
elif [[ -f "/usr/include/yaml.h" ]] || [[ -f "/usr/local/include/yaml.h" ]]; then
    echo "✓ Found libyaml (header detected)"
else
    echo "⚠ libyaml not found - required for YAML parameter files"
    echo ""
    echo "To install libyaml:"
    if [[ "$OSTYPE" == "darwin"* ]]; then
        echo "  macOS: brew install libyaml"
    elif [[ -f "/etc/debian_version" ]]; then
        echo "  Debian/Ubuntu: sudo apt-get install libyaml-dev"
    elif [[ -f "/etc/redhat-release" ]]; then
        echo "  RedHat/CentOS: sudo yum install libyaml-devel"
    else
        echo "  See: https://pyyaml.org/wiki/LibYAML"
    fi
    echo ""
    echo "Installation will continue, but you'll need libyaml to compile Mimic."
fi

# Set up Python virtual environment and install packages
echo "Setting up Python virtual environment for mimic-plot..."

# Check if requirements.txt exists
if [[ ! -f "requirements.txt" ]]; then
    echo "ERROR: requirements.txt file not found."
    exit 1
fi

VENV_DIR="mimic_venv"

# An existing environment is reused only if it was built on the same Python.
if [[ -d "$VENV_DIR" ]]; then
    VENV_PYTHON="$(python_minor "$VENV_DIR/bin/python" 2> /dev/null || echo unknown)"
    if [[ "$VENV_PYTHON" != "$PYTHON_MINOR" ]]; then
        echo "ERROR: '$VENV_DIR' was built on Python $VENV_PYTHON, not $PYTHON_MINOR."
        echo "Move it aside and rerun this script, for example:"
        echo "  mkdir -p archive && mv $VENV_DIR archive/$VENV_DIR-$VENV_PYTHON"
        exit 1
    fi
    echo "✓ Virtual environment '$VENV_DIR' already exists (Python $VENV_PYTHON)"
else
    echo "Creating virtual environment '$VENV_DIR'..."
    if ! $PYTHON_CMD -m venv "$VENV_DIR"; then
        echo "ERROR: Failed to create virtual environment."
        echo "Please ensure the venv module for $PYTHON_CMD is installed"
        echo "  (Debian/Ubuntu: the python${REQUIRED_PYTHON}-venv package)."
        exit 1
    fi
    echo "✓ Created virtual environment '$VENV_DIR'"
fi

# Activate the virtual environment
echo "Activating virtual environment..."
# The venv does not exist until this script creates it.
# shellcheck disable=SC1091
source "$VENV_DIR/bin/activate"

# Update pip in the virtual environment
echo "Updating pip in virtual environment..."
pip install --upgrade pip &> /dev/null

# Install the pinned packages every time, so an existing environment whose
# versions have drifted from requirements.txt is brought back to the pins.
echo "Installing the packages pinned in requirements.txt (quick when already installed)..."
if ! pip install -r requirements.txt; then
    echo "ERROR: Failed to install packages in virtual environment."
    echo "Please try installing manually:"
    echo "  source $VENV_DIR/bin/activate"
    echo "  pip install -r requirements.txt"
    exit 1
fi

echo "Verifying package installation in virtual environment..."
REQUIRED_PACKAGES=("numpy" "matplotlib" "tqdm" "h5py" "yaml" "pandas" "scipy" "sklearn" "joblib" "threadpoolctl")
for package in "${REQUIRED_PACKAGES[@]}"; do
    if ! python -c "import $package" &> /dev/null; then
        echo "✗ $package is not importable"
        exit 1
    fi
done
echo "✓ All required packages are installed and importable"

# Deactivate virtual environment for now
deactivate

echo ""

# Step 4: Validate run and simulation configuration
echo "Step 4: Validating run configuration..."
echo "--------------------------------------"

cd "$REPO_ROOT"

if [[ ! -f "$RUN_FILE" ]]; then
    echo "ERROR: Run configuration $RUN_FILE not found."
    exit 1
fi

if [[ ! -f "$SIM_CONFIG_FILE" ]]; then
    echo "ERROR: Simulation configuration $SIM_CONFIG_FILE not found."
    exit 1
fi

echo "✓ Run configuration found: $RUN_FILE"
echo "✓ Simulation configuration found: $SIM_CONFIG_FILE"
echo ""

# Step 5: Final validation
echo "Step 5: Validating setup..."
echo "---------------------------"

VALIDATION_ERRORS=()

# Check if tree files exist
if [[ ! -f "simulations/mini-millennium/snapshots/trees_063.0" ]]; then
    VALIDATION_ERRORS+=("Tree files not found in simulations/mini-millennium/snapshots/")
fi

# Check if a_list file exists
if [[ ! -f "simulations/mini-millennium/mini-millennium.a_list" ]]; then
    VALIDATION_ERRORS+=("simulation snapshot list not found")
fi

# Check if Mimic binary exists (optional)
if [[ -f "mimic" ]]; then
    echo "✓ Mimic binary found"
else
    echo "ℹ Mimic binary not found - you'll need to compile it with 'make'"
fi

if [[ ${#VALIDATION_ERRORS[@]} -eq 0 ]]; then
    echo "✓ All validation checks passed"
else
    echo "⚠ Validation warnings:"
    for error in "${VALIDATION_ERRORS[@]}"; do
        echo "  - $error"
    done
fi

echo ""
echo "=========================================="
echo "Mimic Setup Complete!"
echo "=========================================="
echo ""
echo "Next steps:"
echo "1. Compile Mimic:"
echo "   make"
echo ""
echo "2. Run Mimic:"
echo "   ./mimic $RUN_FILE"
echo ""
echo "3. Generate plots (using the virtual environment):"
echo "   source mimic_venv/bin/activate"
echo "   cd plot/mimic-plot"
echo "   python mimic-plot.py --param-file=../../$RUN_FILE"
echo "   deactivate  # when done with plotting"
echo ""
echo "Virtual Environment Info:"
echo "- Python packages are installed in: mimic_venv/"
echo "- Activate with: source mimic_venv/bin/activate"
echo "- Deactivate with: deactivate"
echo "- Always activate before running plotting scripts"
echo ""
echo "For more information, see the README.md file."
echo "If you encounter any issues, please visit:"
echo "https://github.com/darrencroton/mimic/issues"
echo ""
echo "Happy halo tracking!"
