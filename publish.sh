#!/usr/bin/env bash
# Secret-gated GitHub publisher for Omni Suite (macOS / Linux).
# 1. Runs scripts/audit_public_release.py (aborts on any finding).
# 2. Runs pytest in an isolated temp OMNI_HOME (aborts on any failure).
# 3. With --dry-run, prints planned gh/git commands and exits 0 without gh auth.
# 4. In live mode, checks gh auth status, creates repo, pushes main + tag, and creates release.

set -euo pipefail

REPO_NAME="omni-suite"
VISIBILITY="public"
VERSION=""
DESCRIPTION="Universal MCP Gateway, Token Optimizer, Harness & Multi-Agent Collaborator"
DRY_RUN=0

usage() {
  cat <<'EOF'
Usage: ./publish.sh [options]

Options:
  --repo-name <name>           GitHub repository name (default: omni-suite)
  --visibility <public|private> Repository visibility (default: public)
  --version <tag>              Release version tag (default: from pyproject.toml, e.g. v1.1.0)
  --description <text>         GitHub repository description
  --dry-run                    Run audit + tests and print planned commands without gh auth
  -h, --help                   Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --repo-name)
      REPO_NAME="${2:?Missing value for --repo-name}"
      shift 2
      ;;
    --visibility)
      VISIBILITY="${2:?Missing value for --visibility}"
      if [[ "$VISIBILITY" != "public" && "$VISIBILITY" != "private" ]]; then
        echo "[publish] --visibility must be 'public' or 'private'" >&2
        exit 2
      fi
      shift 2
      ;;
    --version)
      VERSION="${2:?Missing value for --version}"
      shift 2
      ;;
    --description)
      DESCRIPTION="${2:?Missing value for --description}"
      shift 2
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
      echo "[publish] Unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_BIN="${PYTHON_BIN:-python3}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  PYTHON_BIN="python"
fi

if [[ -z "$VERSION" ]]; then
  if [[ -f "$REPO_ROOT/pyproject.toml" ]]; then
    PARSED_VER="$(sed -n 's/^[[:space:]]*version[[:space:]]*=[[:space:]]*"\([^"]*\)".*/\1/p' "$REPO_ROOT/pyproject.toml" | head -n 1)"
    if [[ -n "$PARSED_VER" ]]; then
      VERSION="v$PARSED_VER"
    fi
  fi
  if [[ -z "$VERSION" ]]; then
    VERSION="v1.1.0"
  fi
fi

echo "[publish] Step 1/4: Running zero-tolerance privacy & secret audit..."
"$PYTHON_BIN" "$REPO_ROOT/scripts/audit_public_release.py"

echo "[publish] Step 2/4: Running standalone pytest suite (isolated temp state)..."
TMP_DIR="$(mktemp -d)"
cleanup() { rm -rf "$TMP_DIR"; }
trap cleanup EXIT

PYTHONPATH="$REPO_ROOT/src${PYTHONPATH:+:$PYTHONPATH}" \
OMNI_HOME="$TMP_DIR/omni_home" \
OMNI_TOKEN_TELEMETRY_DB="$TMP_DIR/telemetry.sqlite3" \
OMNI_CMD_LOG_DIR="$TMP_DIR/cmd_logs" \
  "$PYTHON_BIN" -m pytest -q "$REPO_ROOT/tests"

if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "[publish] Step 3/4: DRY RUN passed (audit clean + pytest green). Planned GitHub commands:"
  echo "  gh repo create \"$REPO_NAME\" --$VISIBILITY --source \"$REPO_ROOT\" --remote origin --description \"$DESCRIPTION\" --push"
  echo "  git -C \"$REPO_ROOT\" push -u origin main"
  echo "  git -C \"$REPO_ROOT\" tag -f \"$VERSION\""
  echo "  git -C \"$REPO_ROOT\" push origin \"$VERSION\""
  echo "  gh release create \"$VERSION\" --title \"Omni Suite $VERSION\" --generate-notes"
  exit 0
fi

echo "[publish] Step 4/4: Checking GitHub CLI authentication..."
if ! command -v gh >/dev/null 2>&1; then
  echo "[publish] GitHub CLI ('gh') not found. Install it from https://cli.github.com/ and run 'gh auth login'." >&2
  exit 1
fi

if ! gh auth status >/dev/null 2>&1; then
  echo "[publish] GitHub CLI is not authenticated."
  echo "Run the following command to authenticate, then re-run ./publish.sh:"
  echo "  gh auth login --web --git-protocol https"
  exit 1
fi

cd "$REPO_ROOT"
if [[ ! -d .git ]]; then
  echo "[publish] $REPO_ROOT is not a git repository. Run 'git init -b main' and commit first." >&2
  exit 1
fi
if [[ -n "$(git status --porcelain)" ]]; then
  echo "[publish] Working tree has uncommitted changes. Commit or stash before publishing." >&2
  exit 1
fi

if ! git remote get-url origin >/dev/null 2>&1; then
  echo "[publish] Creating GitHub repository '$REPO_NAME' ($VISIBILITY)..."
  gh repo create "$REPO_NAME" "--$VISIBILITY" --source "$REPO_ROOT" --remote origin --description "$DESCRIPTION" --push
else
  echo "[publish] Pushing main branch to origin..."
  git push -u origin main
fi

if ! git rev-parse -q --verify "refs/tags/$VERSION" >/dev/null 2>&1; then
  git tag "$VERSION"
fi

echo "[publish] Pushing tag $VERSION..."
git push origin "$VERSION"

echo "[publish] Creating GitHub Release $VERSION..."
gh release create "$VERSION" --title "Omni Suite $VERSION" --generate-notes

echo "[publish] Successfully published $REPO_NAME ($VERSION)."
