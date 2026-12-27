#!/usr/bin/env bash
set -euo pipefail

# ---------------------------------------------------------------------------
# Automation-Tools one-line installer
#
# Usage:
#   bash install.sh                       # Full install (.[all])
#   bash install.sh --minimal             # Core CLI only (.)
#   bash install.sh --extras=tui,ai,pdf   # Selected extras only
# ---------------------------------------------------------------------------

REPO_URL="https://github.com/kahz12/Automation-Tools.git"
INSTALL_DIR="${AUTOMATION_TOOLS_DIR:-$HOME/Automation-Tools}"
PYTHON_BIN="python3"
INSTALL_EXTRAS="all"

# ANSI colors
readonly C_GREEN='\033[0;32m'
readonly C_YELLOW='\033[0;33m'
readonly C_RED='\033[0;31m'
readonly C_RESET='\033[0m'

info()  { printf "${C_GREEN}[+]${C_RESET} %s\n" "$*"; }
warn()  { printf "${C_YELLOW}[!]${C_RESET} %s\n" "$*"; }
error() { printf "${C_RED}[x]${C_RESET} %s\n" "$*" >&2; exit 1; }

usage() {
    cat <<'EOF'
Usage: install.sh [OPTIONS]

Options:
  --minimal            Install only the lightweight core CLI (no optional extras)
  --extras=LIST        Comma-separated extras (tui,ai,images,pdf,web,media,crypto,all)
  -h, --help           Show this help message
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --minimal)
            INSTALL_EXTRAS=""
            shift
            ;;
        --extras=*)
            INSTALL_EXTRAS="${1#--extras=}"
            shift
            ;;
        --extras)
            [ $# -ge 2 ] || error "--extras requires a comma-separated list"
            INSTALL_EXTRAS="$2"
            shift 2
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            error "Unknown option: $1 (use --help for usage)"
            ;;
    esac
done

# ---------------------------------------------------------------------------
# Environment detection: Termux vs regular Linux
# ---------------------------------------------------------------------------
IS_TERMUX=0
if [ -n "${TERMUX_VERSION:-}" ]; then
    IS_TERMUX=1
    LAUNCHER_DIR="${PREFIX}/bin"
else
    LAUNCHER_DIR="${HOME}/.local/bin"
fi
LAUNCHER_PATH="${LAUNCHER_DIR}/automation-tools"
ATOOLS_LAUNCHER_PATH="${LAUNCHER_DIR}/atools"

# ---------------------------------------------------------------------------
# Package manager detection (for user-facing install hints only)
# ---------------------------------------------------------------------------
detect_pkg_hint() {
    local pkg="$1"
    if [ "$IS_TERMUX" -eq 1 ]; then
        printf "pkg install %s" "$pkg"
    elif command -v apt-get >/dev/null 2>&1; then
        printf "sudo apt-get install %s" "$pkg"
    elif command -v pacman >/dev/null 2>&1; then
        printf "sudo pacman -S %s" "$pkg"
    elif command -v dnf >/dev/null 2>&1; then
        printf "sudo dnf install %s" "$pkg"
    else
        printf "install %s with your system package manager" "$pkg"
    fi
}

# ---------------------------------------------------------------------------
# System dependency checks
# ---------------------------------------------------------------------------
info "Checking system dependencies..."

if ! command -v git >/dev/null 2>&1; then
    error "git is required. Install it with: $(detect_pkg_hint git)"
fi

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
    error "python3 is required. Install it with: $(detect_pkg_hint python)"
fi

if ! "$PYTHON_BIN" -c "import venv" >/dev/null 2>&1; then
    if [ "$IS_TERMUX" -eq 1 ]; then
        hint="pkg install python"
    elif command -v apt-get >/dev/null 2>&1; then
        hint="sudo apt-get install python3-venv"
    elif command -v pacman >/dev/null 2>&1; then
        hint="sudo pacman -S python"
    elif command -v dnf >/dev/null 2>&1; then
        hint="sudo dnf install python3-virtualenv"
    else
        hint="install the Python venv module with your system package manager"
    fi
    error "Python venv module is missing. Install it with: ${hint}"
fi

info "All required system dependencies are present."

if [ "$IS_TERMUX" -eq 1 ]; then
    info "Termux detected: reusing system site-packages when available so native wheels (Pillow, cryptography) avoid long builds."
    if ! "$PYTHON_BIN" -c "import PIL" >/dev/null 2>&1 || ! "$PYTHON_BIN" -c "import cryptography" >/dev/null 2>&1; then
        info "Tip (Termux): installing prebuilt native packages speeds up setup: pkg install python-pillow python-cryptography"
    fi
fi

# Optional system enhancements
if ! command -v libreoffice >/dev/null 2>&1 && ! command -v soffice >/dev/null 2>&1; then
    if [ "$IS_TERMUX" -eq 1 ]; then
        lo_hint="not available on Termux, so office files convert as text only"
    else
        lo_hint="for full-layout conversion install it with: $(detect_pkg_hint libreoffice)"
    fi
    info "LibreOffice not detected. The PDF Builder still works: ${lo_hint}"
fi

if ! command -v ffmpeg >/dev/null 2>&1; then
    info "ffmpeg not detected. FLAC Authenticity needs it to analyse audio: $(detect_pkg_hint ffmpeg)"
fi

if ! command -v pdftoppm >/dev/null 2>&1 && ! command -v pdftocairo >/dev/null 2>&1; then
    info "Poppler not detected. PDF-to-image conversion needs it: $(detect_pkg_hint poppler-utils)"
fi

# ---------------------------------------------------------------------------
# Clone or update the repository (safe on local edits / detached HEAD)
# ---------------------------------------------------------------------------
if [ -d "${INSTALL_DIR}/.git" ]; then
    if [ -n "$(git -C "$INSTALL_DIR" status --porcelain 2>/dev/null || true)" ]; then
        warn "Repository at ${INSTALL_DIR} has local changes; skipping git pull and installing current checkout."
    elif ! git -C "$INSTALL_DIR" symbolic-ref -q HEAD >/dev/null 2>&1; then
        warn "Repository at ${INSTALL_DIR} is on a detached HEAD; skipping git pull."
    else
        info "Repository already present at ${INSTALL_DIR}. Pulling latest changes..."
        git -C "$INSTALL_DIR" pull --ff-only || warn "Fast-forward pull skipped; installing current checkout."
    fi
else
    info "Cloning repository into ${INSTALL_DIR}..."
    git clone --depth=1 "$REPO_URL" "$INSTALL_DIR"
fi

# ---------------------------------------------------------------------------
# Python virtual environment setup
# ---------------------------------------------------------------------------
VENV_DIR="${INSTALL_DIR}/venv"

if [ ! -d "$VENV_DIR" ]; then
    info "Creating Python virtual environment..."
    if [ "$IS_TERMUX" -eq 1 ]; then
        "$PYTHON_BIN" -m venv --system-site-packages "$VENV_DIR"
    else
        "$PYTHON_BIN" -m venv "$VENV_DIR"
    fi
else
    info "Virtual environment already exists, reusing it."
fi

if [ -n "$INSTALL_EXTRAS" ]; then
    PIP_TARGET="${INSTALL_DIR}[${INSTALL_EXTRAS}]"
    info "Installing Automation-Tools with extras [${INSTALL_EXTRAS}]..."
else
    PIP_TARGET="${INSTALL_DIR}"
    info "Installing Automation-Tools (minimal core CLI)..."
fi

# shellcheck disable=SC1091
source "${VENV_DIR}/bin/activate"
pip install --upgrade pip
pip install -e "${PIP_TARGET}"
deactivate

# ---------------------------------------------------------------------------
# Global launcher scripts
# ---------------------------------------------------------------------------
info "Installing global launchers in ${LAUNCHER_DIR}..."
mkdir -p "$LAUNCHER_DIR"

cat > "$LAUNCHER_PATH" <<EOF
#!/usr/bin/env bash
# Automation-Tools launcher (auto-generated by install.sh)
set -e
exec "${VENV_DIR}/bin/automation-tools" "\$@"
EOF

chmod 755 "$LAUNCHER_PATH"

cat > "$ATOOLS_LAUNCHER_PATH" <<EOF
#!/usr/bin/env bash
# Scriptable Automation-Tools dispatcher (auto-generated by install.sh)
set -e
exec "${VENV_DIR}/bin/atools" "\$@"
EOF

chmod 755 "$ATOOLS_LAUNCHER_PATH"

# ---------------------------------------------------------------------------
# PATH check
# ---------------------------------------------------------------------------
case ":${PATH}:" in
    *":${LAUNCHER_DIR}:"*)
        PATH_OK=1
        ;;
    *)
        PATH_OK=0
        ;;
esac

# ---------------------------------------------------------------------------
# Final message
# ---------------------------------------------------------------------------
echo
info "Automation-Tools installed successfully!"
echo

if [ "$PATH_OK" -eq 0 ]; then
    warn "${LAUNCHER_DIR} is not in your PATH."
    echo "    Add it by appending this line to your ~/.bashrc or ~/.zshrc:"
    echo
    echo "        export PATH=\"${LAUNCHER_DIR}:\$PATH\""
    echo
    echo "    Then reload your shell: source ~/.bashrc   (or ~/.zshrc)"
    echo
fi

echo "Run the interactive menu with:"
echo
echo "    automation-tools"
echo
echo "Or call any utility from scripts with:"
echo
echo "    atools --list"
echo "    atools <tool> --help"
echo
