#!/usr/bin/env bash
#
# setup.sh — initialize a local development environment.
#
# Usage:
#   ./setup.sh
#
# This script creates a Python virtual environment in .venv, installs
# dependencies from requirements.txt, and scaffolds config.yaml from
# the example template. Run from the repository root.

set -euo pipefail

# Color helpers (no-ops if not a TTY)
if [ -t 1 ]; then
    BOLD=$(tput bold)
    GREEN=$(tput setaf 2)
    YELLOW=$(tput setaf 3)
    RESET=$(tput sgr0)
else
    BOLD=""; GREEN=""; YELLOW=""; RESET=""
fi

# Verify Python 3.10+
if ! command -v python3 &> /dev/null; then
    echo "${YELLOW}ERROR:${RESET} python3 not found on PATH."
    exit 1
fi

PYTHON_VERSION=$(python3 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")
echo "${BOLD}Found Python ${PYTHON_VERSION}${RESET}"

if ! python3 -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)"; then
    echo "${YELLOW}ERROR:${RESET} Python 3.10+ required. Found ${PYTHON_VERSION}."
    exit 1
fi

# Create venv
if [ ! -d .venv ]; then
    echo "${BOLD}Creating virtual environment in .venv...${RESET}"
    python3 -m venv .venv
else
    echo "${BOLD}Reusing existing .venv${RESET}"
fi

# Activate and install
echo "${BOLD}Installing dependencies...${RESET}"
# shellcheck disable=SC1091
source .venv/bin/activate
pip install --quiet --upgrade pip
pip install --quiet -r requirements.txt

# Scaffold config.yaml if missing
if [ ! -f config.yaml ]; then
    echo "${BOLD}Creating config.yaml from config.example.yaml...${RESET}"
    cp config.example.yaml config.yaml
    CONFIG_CREATED=1
else
    echo "${BOLD}config.yaml already exists — leaving as-is${RESET}"
    CONFIG_CREATED=0
fi

echo ""
echo "${GREEN}${BOLD}Setup complete.${RESET}"
echo ""
echo "Next steps:"
echo "  1. Source the venv:           source .venv/bin/activate"
echo "  2. Export your IBM token:     export IBM_QUANTUM_TOKEN='<your-key>'"
if [ "$CONFIG_CREATED" -eq 1 ]; then
    echo "  3. Edit config.yaml:          \$EDITOR config.yaml"
    echo "                                (set real backends and ping_url)"
fi
echo "  4. Run the test suite:        python test_pipeline.py"
echo "  5. Verify IBM connectivity:   python collector.py --dry-run"
echo "  6. First real poll:           python collector.py"
echo ""
echo "For production deployment to a systemd host, see README.md"
echo "section 'Production deployment'."
