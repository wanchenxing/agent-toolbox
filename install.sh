#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
TARGET_DIR="${1:-$HOME/.local/bin}"

mkdir -p "$TARGET_DIR"

for tool in sess peek vkit dkit; do
  chmod +x "$REPO_DIR/bin/$tool"
  ln -sf "$REPO_DIR/bin/$tool" "$TARGET_DIR/$tool"
  echo "Linked $TARGET_DIR/$tool -> $REPO_DIR/bin/$tool"
done

echo ""
echo "Checking runtime environment:"
if command -v python3 >/dev/null 2>&1; then
  PY_VER="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
  echo "  python3: $PY_VER ($(command -v python3))"
  python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' || \
    echo "  [WARN] Python 3.10+ is required. Ensure a newer python3 comes earlier in PATH."
else
  echo "  [WARN] python3 not found in PATH"
fi

for dep in ffmpeg ffprobe pdftotext pdftoppm pdfinfo pandoc; do
  if command -v "$dep" >/dev/null 2>&1; then
    echo "  $dep: ok"
  else
    echo "  $dep: missing (optional, needed by peek/vkit)"
  fi
done

case ":$PATH:" in
  *":$TARGET_DIR:"*) ;;
  *) echo ""; echo "Tip: add $TARGET_DIR to your PATH (e.g. export PATH=\"$TARGET_DIR:\$PATH\")." ;;
esac
