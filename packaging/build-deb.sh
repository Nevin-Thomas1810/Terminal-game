#!/bin/sh
# Build terminal-chess_<version>_all.deb for apt installation.
#
#   sudo apt install ./dist/terminal-chess_1.0.0_all.deb
#
# The .deb depends on python3-blessed and stockfish (both in the Ubuntu /
# Debian archives, installed automatically by apt).  python-chess is not
# packaged in the archives, so this script vendors the pure-Python wheel
# into the package — end users install nothing by hand.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

VERSION=$(python3 -c "
import tomllib
with open('pyproject.toml', 'rb') as f:
    print(tomllib.load(f)['project']['version'])
")
ARCH=all
PKG="terminal-chess_${VERSION}_${ARCH}"
STAGE="build/deb-root/$PKG"
OUT="dist/$PKG.deb"

echo ">> building $PKG"
rm -rf "$STAGE"
mkdir -p "$STAGE/usr/lib/python3/dist-packages" \
         "$STAGE/usr/bin" \
         "$STAGE/usr/share/doc/terminal-chess" \
         "$STAGE/usr/share/man/man1" \
         "$STAGE/DEBIAN"

# the game itself
cp -r terminal_chess "$STAGE/usr/lib/python3/dist-packages/"
find "$STAGE/usr/lib/python3/dist-packages/terminal_chess" -name __pycache__ -type d -exec rm -rf {} + 2>/dev/null || true

# vendor python-chess (pure Python; not in the Debian archive).
# NOTE: "python-chess 1.999" on PyPI is an empty placeholder wheel, so the
# spec excludes it explicitly (matching pyproject.toml).
TMP=$(mktemp -d)
CHESS_DIR=""
if python3 -m pip install --quiet --no-cache-dir --no-deps \
        --target "$TMP/site" "python-chess>=1.0,!=1.999" 2>/dev/null \
   && [ -f "$TMP/site/chess/__init__.py" ]; then
    CHESS_DIR="$TMP/site/chess"
fi
if [ -z "$CHESS_DIR" ]; then
    # fall back to a project venv that already has it installed
    for candidate in "$ROOT"/.venv/lib/python*/site-packages/chess; do
        [ -f "$candidate/__init__.py" ] && CHESS_DIR="$candidate" && break
    done
fi
if [ -z "$CHESS_DIR" ] && python3 -c "import chess" 2>/dev/null; then
    CHESS_DIR=$(python3 -c "import chess, os; print(os.path.dirname(chess.__file__))")
fi
if [ -n "$CHESS_DIR" ]; then
    cp -r "$CHESS_DIR" "$STAGE/usr/lib/python3/dist-packages/"
    echo ">> vendored python-chess from $CHESS_DIR"
else
    echo "warning: could not vendor python-chess; the .deb will rely on" >&2
    echo "         'pip install python-chess' at runtime instead." >&2
fi
rm -rf "$TMP"

# launcher
cat > "$STAGE/usr/bin/terminal-chess" <<'EOF'
#!/bin/sh
exec python3 -m terminal_chess "$@"
EOF
chmod 755 "$STAGE/usr/bin/terminal-chess"

# docs + man page (gzip to stdout so the source file is never consumed)
cp README.md LICENSE "$STAGE/usr/share/doc/terminal-chess/"
gzip -9n -c packaging/deb/terminal-chess.1 > "$STAGE/usr/share/man/man1/terminal-chess.1.gz"

# control metadata
sed "s/__VERSION__/$VERSION/" packaging/deb/control > "$STAGE/DEBIAN/control"

mkdir -p dist
dpkg-deb --build --root-owner-group "$STAGE" "$OUT"
echo ">> built $OUT"
echo ">> install with:  sudo apt install ./$OUT"
