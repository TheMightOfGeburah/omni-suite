#!/usr/bin/env bash
# One-command macOS / Linux installer for Omni Suite.
# Installs into $HOME/.local/share/omni-suite/.venv using uv (if available)
# or python3 -m venv + pip, symlinks CLI entrypoints into $HOME/.local/bin
# without duplicates or self-loops, and runs omni-doctor.

set -euo pipefail

REPO_URL="${OMNI_REPO_URL:-}"
REF="${OMNI_REPO_REF:-}"
INSTALL_DIR="${OMNI_INSTALL_DIR:-$HOME/.local/share/omni-suite}"
BIN_DIR="${OMNI_BIN_DIR:-$HOME/.local/bin}"
DEV_INSTALL=0
DRY_RUN=0

usage() {
  cat <<'EOF'
Usage: ./install.sh [options]

Options:
  --repo-url <url>     Install from a remote git URL instead of local checkout
  --ref <branch|tag>   Git ref to install when using --repo-url
  --install-dir <dir>  Base install directory (default: $HOME/.local/share/omni-suite)
  --bin-dir <dir>      Directory for CLI symlinks (default: $HOME/.local/bin)
  --dev                Install optional dev dependencies (pytest)
  --dry-run            Print planned commands without modifying disk or PATH
  -h, --help           Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --repo-url)
      REPO_URL="${2:?Missing value for --repo-url}"
      shift 2
      ;;
    --ref)
      REF="${2:?Missing value for --ref}"
      shift 2
      ;;
    --install-dir)
      INSTALL_DIR="${2:?Missing value for --install-dir}"
      shift 2
      ;;
    --bin-dir)
      BIN_DIR="${2:?Missing value for --bin-dir}"
      shift 2
      ;;
    --dev)
      DEV_INSTALL=1
      shift
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "[omni-install] Unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="$INSTALL_DIR/.venv"
VENV_BIN="$VENV_DIR/bin"
VENV_PYTHON="$VENV_BIN/python"

if [[ -z "$REPO_URL" ]]; then
  if [[ -f "$SCRIPT_DIR/pyproject.toml" ]]; then
    IS_LOCAL=1
    INSTALL_SOURCE="$SCRIPT_DIR"
  else
    echo "[omni-install] No local pyproject.toml at $SCRIPT_DIR. Pass --repo-url or set OMNI_REPO_URL." >&2
    exit 1
  fi
else
  IS_LOCAL=0
  INSTALL_SOURCE="git+${REPO_URL}"
  if [[ -n "$REF" ]]; then
    INSTALL_SOURCE="${INSTALL_SOURCE}@${REF}"
  fi
fi

if [[ "$IS_LOCAL" -eq 1 ]]; then
  if [[ "$DEV_INSTALL" -eq 1 ]]; then
    PACKAGE_TARGET="${INSTALL_SOURCE}[dev]"
  else
    PACKAGE_TARGET="${INSTALL_SOURCE}"
  fi
else
  if [[ "$DEV_INSTALL" -eq 1 ]]; then
    PACKAGE_TARGET="omni-suite[dev] @ ${INSTALL_SOURCE}"
  else
    PACKAGE_TARGET="${INSTALL_SOURCE}"
  fi
fi

USE_UV=0
if command -v uv >/dev/null 2>&1; then
  USE_UV=1
elif ! command -v python3 >/dev/null 2>&1; then
  echo "[omni-install] Neither 'uv' nor 'python3' found on PATH. Install Python 3.10+ or uv first." >&2
  exit 1
fi

ENTRYPOINTS=(
  omni-setup
  omni-doctor
  omni-mcp-profile
  omni-gateway
  omni-run
  omni-tokens
  omni-harness
  omni-collab
)

echo "[omni-install] Source : $PACKAGE_TARGET"
echo "[omni-install] Venv   : $VENV_DIR"
echo "[omni-install] Bin    : $BIN_DIR"
if [[ "$USE_UV" -eq 1 ]]; then
  echo "[omni-install] Engine : uv"
else
  echo "[omni-install] Engine : python3 -m venv + pip"
fi

if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "[omni-install] DRY RUN — no files or shell profiles will be modified."
  if [[ "$USE_UV" -eq 1 ]]; then
    echo "  1. uv venv \"$VENV_DIR\""
    echo "  2. uv pip install --python \"$VENV_PYTHON\" --upgrade \"$PACKAGE_TARGET\""
    echo "  3. Symlink omni-* CLIs from \"$VENV_BIN\" into \"$BIN_DIR\" (guarding against self-loops)"
    echo "  4. Ensure \"$BIN_DIR\" is on PATH in shell profile (idempotent)"
    echo "  5. \"$VENV_BIN/omni-doctor\""
  else
    echo "  1. python3 -m venv \"$VENV_DIR\""
    echo "  2. \"$VENV_PYTHON\" -m pip install --upgrade pip"
    echo "  3. \"$VENV_PYTHON\" -m pip install --upgrade \"$PACKAGE_TARGET\""
    echo "  4. Symlink omni-* CLIs from \"$VENV_BIN\" into \"$BIN_DIR\" (guarding against self-loops)"
    echo "  5. Ensure \"$BIN_DIR\" is on PATH in shell profile (idempotent)"
    echo "  6. \"$VENV_BIN/omni-doctor\""
  fi
  exit 0
fi

mkdir -p "$INSTALL_DIR" "$BIN_DIR"

if [[ "$USE_UV" -eq 1 ]]; then
  uv venv "$VENV_DIR"
  uv pip install --python "$VENV_PYTHON" --upgrade "$PACKAGE_TARGET"
else
  python3 -m venv "$VENV_DIR"
  "$VENV_PYTHON" -m pip install --upgrade pip
  "$VENV_PYTHON" -m pip install --upgrade "$PACKAGE_TARGET"
fi

for cli in "${ENTRYPOINTS[@]}"; do
  src="$VENV_BIN/$cli"
  dst="$BIN_DIR/$cli"
  if [[ -x "$src" ]]; then
    if [[ "$src" == "$dst" ]]; then
      echo "[omni-install] Skipping self-loop link for $cli" >&2
      continue
    fi
    ln -sfn "$src" "$dst"
  fi
done

ensure_path_line() {
  local profile="$1"
  local marker="# omni-suite PATH"
  local export_line="export PATH=\"\$HOME/.local/bin:\$PATH\" $marker"
  if [[ "$BIN_DIR" != "$HOME/.local/bin" ]]; then
    export_line="export PATH=\"$BIN_DIR:\$PATH\" $marker"
  fi
  if [[ -f "$profile" ]] && grep -Fq "$marker" "$profile"; then
    return 0
  fi
  printf '\n%s\n' "$export_line" >> "$profile"
}

case ":${PATH}:" in
  *":${BIN_DIR}:"*)
    echo "[omni-install] $BIN_DIR is already on PATH."
    ;;
  *)
    export PATH="${BIN_DIR}:${PATH}"
    SHELL_NAME="$(basename "${SHELL:-bash}")"
    if [[ "$SHELL_NAME" == "zsh" ]]; then
      ensure_path_line "$HOME/.zshrc"
      echo "[omni-install] Added $BIN_DIR to $HOME/.zshrc"
    else
      ensure_path_line "$HOME/.bashrc"
      echo "[omni-install] Added $BIN_DIR to $HOME/.bashrc"
    fi
    ;;
esac

echo "[omni-install] Running omni-doctor..."
"$VENV_BIN/omni-doctor"
echo "[omni-install] Done. Run 'omni-setup --dry-run' to preview client configuration."
