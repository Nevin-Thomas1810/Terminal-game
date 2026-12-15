#!/usr/bin/env python3
"""Terminal Chess launcher — kept so ``python3 main.py`` keeps working.

The game now lives in the :mod:`terminal_chess` package; install it (and
its dependencies) with ``pipx install terminal-chess`` or the ``.deb``
from the GitHub release, then run ``terminal-chess`` anywhere.
"""

from terminal_chess.app import main

if __name__ == "__main__":
    raise SystemExit(main())
