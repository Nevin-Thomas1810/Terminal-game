# ♞ Terminal Chess

A chess game that lives entirely in your **Linux terminal** — play as White
against the Stockfish engine, or grab a friend for a local two-player game.
Built with [`blessed`](https://github.com/jquast/blessed) and
[`python-chess`](https://github.com/niklasf/python-chess).

- The board **resizes to your terminal** (big squares on big screens,
  compact on small ones) — no more scrolling off the edge.
- Live sidebar with **clocks, captured pieces, material balance and the
  move list** in SAN notation.
- Highlights for the selected piece, legal moves, last move, and a king
  in check. The AI thinks in the background while the clocks keep ticking.
- Play three ways: **mouse**, **arrow keys + Enter**, or by **typing**
  moves like `e2e4`. Undo with `u`, restart with `r`, quit with `q`.

![terminal-chess](https://img.shields.io/badge/platform-Linux-111111) ![python](https://img.shields.io/badge/python-3.9%2B-blue)

## Install

Dependencies are handled for you — pick whichever fits:

### apt (Debian / Ubuntu) — recommended

Download the `.deb` from the
[latest release](https://github.com/Nevin-Thomas1810/Terminal-game/releases)
and install it; `apt` pulls in the system dependencies automatically:

```bash
sudo apt install ./terminal-chess_1.0.0_all.deb
```

Uninstall with `sudo apt remove terminal-chess`.

### pipx / pip (from PyPI)

```bash
pipx install terminal-chess     # or: pip install terminal-chess
terminal-chess
```

Or straight from GitHub, no PyPI needed:

```bash
pipx install git+https://github.com/Nevin-Thomas1810/Terminal-game
```

### From source

```bash
git clone https://github.com/Nevin-Thomas1810/Terminal-game
cd Terminal-game
pipx install .
terminal-chess
```

> **AI opponent:** Stockfish is only needed for the vs-computer mode.
> Install it with `sudo apt install stockfish` (the `.deb` does this for
> you). Without it, the game quietly falls back to local two-player mode.

## Usage

```bash
terminal-chess                       # 5 min clocks vs Stockfish (normal)
terminal-chess --level hard          # stronger engine, thinks 2 s/move
terminal-chess --level easy --minutes 10
terminal-chess --no-ai               # two players, one keyboard
terminal-chess --minutes 0           # unlimited time
terminal-chess --stockfish /usr/games/stockfish
```

### Controls

| Input | Action |
| --- | --- |
| Mouse click | Select a piece, then click a highlighted square to move |
| Arrow keys + `Enter` / `Space` | Move the cursor square, select / move |
| Type `e2` then `e4` | Select / move by algebraic square |
| `q` `r` `b` `n` (at promotion) | Promote to queen / rook / bishop / knight |
| `Esc` | Cancel selection or promotion choice |
| `u` | Undo (takes back your move *and* the computer's) |
| `r` | New game |
| `q` / `Ctrl+C` | Quit |

## Development

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest                              # headless tests (no TTY needed)
python3 -m terminal_chess --help
python3 main.py                     # same thing, for the old hands
```

Build the Debian package yourself:

```bash
sh packaging/build-deb.sh           # → dist/terminal-chess_1.0.0_all.deb
```

**Releasing:** push a tag such as `v1.0.0` — GitHub Actions
([`.github/workflows/release.yml`](.github/workflows/release.yml))
publishes the package to PyPI and attaches the `.deb` to a GitHub
Release automatically (needs a `PYPI_API_TOKEN` repo secret).

## License

MIT — see [LICENSE](LICENSE). Stockfish is GPLv3; this game merely
launches it as a separate process and doesn't redistribute it.
