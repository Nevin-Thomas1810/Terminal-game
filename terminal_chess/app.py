"""Terminal Chess — a chess game for the Linux terminal.

Play as White against the Stockfish engine, or locally with a friend
(``--no-ai``).  The board adapts to the size of your terminal, and you
can play with the mouse, the arrow keys, or by typing moves (``e2e4``).

This module is Linux-only by design (see :func:`main`); it is packaged
for Debian/Ubuntu as an ``apt`` install.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
import threading
import time

import chess
import chess.engine
from blessed import Terminal

__all__ = ["Game", "main", "find_stockfish", "choose_layout", "fmt_clock", "VERSION"]

VERSION = "1.0.0"

# ── constants ────────────────────────────────────────────────────────────────

ENGINE_CANDIDATES = (
    "/usr/games/stockfish",
    "/usr/bin/stockfish",
    "/usr/local/bin/stockfish",
    "/opt/stockfish/stockfish",
)

# Unicode chess glyphs: outline glyphs for White, filled for Black.
GLYPHS = {
    (chess.WHITE, chess.PAWN): "♙",
    (chess.WHITE, chess.KNIGHT): "♘",
    (chess.WHITE, chess.BISHOP): "♗",
    (chess.WHITE, chess.ROOK): "♖",
    (chess.WHITE, chess.QUEEN): "♕",
    (chess.WHITE, chess.KING): "♔",
    (chess.BLACK, chess.PAWN): "♟",
    (chess.BLACK, chess.KNIGHT): "♞",
    (chess.BLACK, chess.BISHOP): "♝",
    (chess.BLACK, chess.ROOK): "♜",
    (chess.BLACK, chess.QUEEN): "♛",
    (chess.BLACK, chess.KING): "♚",
}

INITIAL_COUNTS = {
    chess.PAWN: 8,
    chess.KNIGHT: 2,
    chess.BISHOP: 2,
    chess.ROOK: 2,
    chess.QUEEN: 1,
}
MATERIAL_VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3,
                   chess.ROOK: 5, chess.QUEEN: 9}
CAPTURE_ORDER = (chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT, chess.PAWN)

# difficulty presets: (Stockfish "Skill Level" 0-20, seconds per move)
LEVELS = {
    "easy": (5, 0.3),
    "normal": (12, 1.0),
    "hard": (20, 2.0),
}

PROMOTION_KEYS = {
    "q": chess.QUEEN,
    "r": chess.ROOK,
    "b": chess.BISHOP,
    "n": chess.KNIGHT,
}

HELP_TEXT = "mouse / arrows+Enter / type e2e4 · u undo · r restart · q quit"

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


# ── helpers ──────────────────────────────────────────────────────────────────

def fmt_clock(seconds):
    """Format a remaining-time value as ``MM:SS`` (``∞`` when unlimited)."""
    if seconds is None:
        return "∞"
    seconds = max(0, int(seconds))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def find_stockfish(explicit=None):
    """Locate a Stockfish binary. ``explicit`` (from ``--stockfish``) wins;
    otherwise search ``PATH`` then the usual Linux install locations."""
    if explicit:
        if os.path.isfile(explicit) and os.access(explicit, os.X_OK):
            return explicit
        return None
    on_path = shutil.which("stockfish")
    if on_path:
        return on_path
    for candidate in ENGINE_CANDIDATES:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


class Layout:
    """Board geometry, in terminal cells.  Render and mouse handling both
    derive square positions from the same numbers, so they always agree."""

    def __init__(self, content_w, rows, sidebar):
        self.content_w = content_w          # printable width inside a square
        self.rows = rows                    # printed lines per square
        self.sidebar = sidebar              # move-list panel on the right?
        self.board_left = 2                 # x of the first square column
        self.board_top = 2                  # y of the first square row

    @property
    def square_w(self):
        return self.content_w + 2           # content + one padding space each side

    @property
    def board_width(self):
        return 8 * self.square_w

    @property
    def sidebar_x(self):
        return self.board_left + self.board_width + 3

    @property
    def total_lines(self):
        base = 2 + 8 * self.rows + 3        # title, labels, board, labels, status, help
        return base if self.sidebar else base + 2

    def fits(self, term_width, term_height):
        if self.sidebar:
            return (self.sidebar_x + 28 <= term_width
                    and self.total_lines <= term_height)
        return (self.board_left + self.board_width + 2 <= term_width
                and self.total_lines <= term_height)


def choose_layout(term_width, term_height):
    """Pick the largest board that fits the terminal, or ``None`` if the
    terminal is too small."""
    candidates = [(13, 7), (11, 5), (9, 5), (7, 3), (5, 2), (3, 1)]
    for content_w, rows in candidates:
        with_sidebar = Layout(content_w, rows, sidebar=True)
        if with_sidebar.fits(term_width, term_height):
            return with_sidebar
        without = Layout(content_w, rows, sidebar=False)
        if without.fits(term_width, term_height):
            return without
    return None


# ── the game ─────────────────────────────────────────────────────────────────

class Game:
    """One game of Terminal Chess.  Rendering produces plain lists of
    strings (see :meth:`render_lines`) so it is easy to test headlessly."""

    def __init__(self, term, *, ai=True, minutes=5.0, level="normal",
                 engine_time=None, engine_path=None):
        self.term = term
        self.board = chess.Board()
        self.level = level
        self.skill, default_engine_time = LEVELS.get(level, LEVELS["normal"])
        self.engine_time = default_engine_time if engine_time is None else engine_time
        self.minutes = minutes

        # AI setup — silently degrade to local 2-player if no engine exists.
        self.engine = None
        self.engine_note = None
        self.ai_mode = False
        if ai:
            resolved = find_stockfish(engine_path)
            if resolved:
                try:
                    self.engine = chess.engine.SimpleEngine.popen_uci(resolved)
                    try:
                        self.engine.configure({"Skill Level": self.skill})
                    except Exception:
                        pass  # skill level is a nicety, not a requirement
                    self.ai_mode = True
                except Exception:
                    self.engine = None
                    self.engine_note = "Stockfish failed to start — local 2-player mode."
            else:
                self.engine_note = ("Stockfish not found — local 2-player mode. "
                                    "Install it with: sudo apt install stockfish")

        # palette
        self._light_bg = getattr(term, "on_gray", None) or term.on_white
        self._dark_bg = term.on_black
        self._black_on_dark = getattr(term, "gray", None) or term.color(8)

        self.reset_state()

    # -- state ---------------------------------------------------------------

    def reset_state(self):
        self.board.reset()
        self.selected = None
        self.cursor = chess.E2
        self.last_move = None
        self.sans = []
        self.pending_promotion = None     # (from_square, to_square) awaiting a piece choice
        self.type_buf = ""
        self.timeout_result = None        # (winner_or_None, timed_out_side)
        self.note = self.engine_note      # status override w/ precedence below result
        self._ai_thread = None
        self._ai_move = None
        self._ai_error = None
        start = None if (self.minutes is None or self.minutes <= 0) else float(self.minutes) * 60
        self.clocks = {chess.WHITE: start, chess.BLACK: start}
        self.last_tick = time.monotonic()
        self._shown_second = None

    def shutdown(self):
        if self.engine is not None:
            try:
                self.engine.quit()
            except Exception:
                pass
            self.engine = None

    # -- derived state ---------------------------------------------------------

    @property
    def thinking(self):
        return self._ai_thread is not None and self._ai_thread.is_alive()

    def outcome(self):
        """(winner, reason_text) if the game has ended, else ``None``.

        Uses only the long-standing ``is_*`` predicates so any
        python-chess >= 1.0 works (``Board.outcome()`` is newer).
        """
        if self.timeout_result is not None:
            winner, timed_out = self.timeout_result
            who = "White" if timed_out == chess.WHITE else "Black"
            if winner is None:
                return None, "Time out — draw (no mating material for the opponent)"
            wname = "White" if winner == chess.WHITE else "Black"
            return winner, f"{who} ran out of time — {wname} wins"
        board = self.board
        if board.is_checkmate():
            winner = not board.turn          # the side to move is mated
            wname = "White" if winner == chess.WHITE else "Black"
            return winner, f"{wname} wins by checkmate"
        if board.is_stalemate():
            return None, "Draw — stalemate"
        if board.is_insufficient_material():
            return None, "Draw — insufficient material"
        if board.is_seventyfive_moves():
            return None, "Draw — seventyfive-move rule"
        if board.is_fivefold_repetition():
            return None, "Draw — fivefold repetition"
        return None

    def game_over(self):
        return self.outcome() is not None

    @staticmethod
    def _has_mating_material(board, color):
        return any(
            p and p.color == color and p.piece_type in
            (chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)
            for p in (board.piece_at(sq) for sq in chess.SQUARES)
        )

    def captured_by(self, color):
        """Glyphs of the enemy pieces ``color`` has captured, strongest first."""
        enemy = not color
        glyphs = []
        for piece_type in CAPTURE_ORDER:
            missing = INITIAL_COUNTS[piece_type] - len(
                [sq for sq in chess.SQUARES
                 if (p := self.board.piece_at(sq)) is not None
                 and p.color == enemy and p.piece_type == piece_type])
            # promotions can make counts negative; clamp for display
            glyphs.extend([GLYPHS[(enemy, piece_type)]] * max(0, missing))
        return glyphs

    def material_diff(self):
        """White-minus-Black material in pawn units (promotions counted)."""
        score = 0
        for sq in chess.SQUARES:
            piece = self.board.piece_at(sq)
            if piece and piece.piece_type in MATERIAL_VALUES:
                value = MATERIAL_VALUES[piece.piece_type]
                score += value if piece.color == chess.WHITE else -value
        return score

    # -- clocks ----------------------------------------------------------------

    def tick_clocks(self):
        now = time.monotonic()
        elapsed = now - self.last_tick
        self.last_tick = now
        if self.game_over() or self.timeout_result is not None:
            return
        side = self.board.turn
        if self.clocks[side] is not None:
            self.clocks[side] = max(0.0, self.clocks[side] - elapsed)
            if self.clocks[side] <= 0:
                opponent = not side
                winner = opponent if self._has_mating_material(self.board, opponent) else None
                self.timeout_result = (winner, side)

    # -- move handling -----------------------------------------------------------

    def push_move(self, move):
        san = self.board.san(move)
        self.board.push(move)
        self.sans.append(san)
        self.last_move = move
        self.selected = None
        self.pending_promotion = None
        self.type_buf = ""
        self.note = None
        self.maybe_start_ai()

    def maybe_start_ai(self):
        if (not self.ai_mode or self.engine is None or self.thinking
                or self.board.is_game_over() or self.timeout_result is not None):
            return
        if self.board.turn != chess.BLACK:
            return
        self._ai_move = None
        self._ai_error = None
        limit = chess.engine.Limit(time=self.engine_time)
        board_copy = self.board.copy()

        def worker():
            try:
                result = self.engine.play(board_copy, limit)
                self._ai_move = result.move
            except Exception as exc:  # engine died mid-game
                self._ai_error = exc

        self._ai_thread = threading.Thread(target=worker, daemon=True)
        self._ai_thread.start()

    def poll_ai(self):
        """Return True when the AI finished (and its move was applied)."""
        if not self.thinking and self._ai_thread is not None:
            self._ai_thread.join(timeout=0)
            self._ai_thread = None
            if self._ai_error is not None:
                self.ai_mode = False
                self.note = "Stockfish stopped responding — local 2-player mode."
                self._ai_error = None
                return True
            if self._ai_move is not None and self.timeout_result is None \
                    and not self.board.is_game_over():
                move, self._ai_move = self._ai_move, None
                # apply without re-triggering maybe_start_ai (it's White now)
                san = self.board.san(move)
                self.board.push(move)
                self.sans.append(san)
                self.last_move = move
                self.selected = None
                return True
            self._ai_move = None
        return False

    def undo(self):
        if self.thinking or not self.board.move_stack:
            return False
        pops = 1
        if self.ai_mode and self.board.turn == chess.WHITE and len(self.board.move_stack) >= 2:
            pops = 2                      # take back the AI's move and yours
        for _ in range(pops):
            if self.board.move_stack:
                self.board.pop()
                if self.sans:
                    self.sans.pop()
        # If a clock had already flagged, grant a 30-second grace period
        # so rewinding the game doesn't instantly re-flag the same side.
        for color in (chess.WHITE, chess.BLACK):
            if self.clocks[color] is not None and self.clocks[color] <= 0:
                self.clocks[color] = 30.0
        self.timeout_result = None
        self.selected = None
        self.pending_promotion = None
        self.type_buf = ""
        self.note = None
        self.last_move = self.board.peek() if self.board.move_stack else None
        self.resume_tick()
        return True

    def resume_tick(self):
        self.last_tick = time.monotonic()

    def restart(self):
        # Never let two engine threads fight over one process: wait for a
        # running search to finish (bounded by the move time limit), then
        # throw its result away with the reset.
        if self._ai_thread is not None and self._ai_thread.is_alive():
            self._ai_thread.join()
        self.reset_state()

    # -- interaction -------------------------------------------------------------

    def square_at(self, x, y, layout):
        """Map terminal cells to a chess square (same maths as the renderer)."""
        if x < layout.board_left or y < layout.board_top:
            return None
        file = (x - layout.board_left) // layout.square_w
        row = (y - layout.board_top) // layout.rows
        if not (0 <= file <= 7 and 0 <= row <= 7):
            return None
        return chess.square(file, 7 - row)

    def activate(self, sq):
        """Select / move at ``sq`` — shared by mouse, cursor+Enter and typing."""
        if sq is None:
            self.selected = None
            return
        self.cursor = sq
        if self.game_over() or self.thinking:
            return
        if self.pending_promotion:
            self.pending_promotion = None   # clicking while choosing cancels the choice
            self.selected = None
            return
        human_turn = (not self.ai_mode) or self.board.turn == chess.WHITE
        if not human_turn:
            return

        if self.selected is None:
            piece = self.board.piece_at(sq)
            if piece and piece.color == self.board.turn:
                self.selected = sq
            return

        if sq == self.selected:
            self.selected = None
            return

        legal = [m for m in self.board.legal_moves
                 if m.from_square == self.selected and m.to_square == sq]
        if not legal:
            piece = self.board.piece_at(sq)
            if piece and piece.color == self.board.turn:
                self.selected = sq          # re-select a different own piece
            else:
                self.selected = None
            return

        if len(legal) > 1:                  # pawn promotion — ask which piece
            self.pending_promotion = (self.selected, sq)
            return

        self.push_move(legal[0])

    def complete_promotion(self, key):
        if not self.pending_promotion:
            return False
        piece_type = PROMOTION_KEYS.get(key.lower())
        if piece_type is None:
            return False
        from_sq, to_sq = self.pending_promotion
        move = chess.Move(from_sq, to_sq, promotion=piece_type)
        if move in self.board.legal_moves:
            self.push_move(move)
            return True
        return False

    def type_square_char(self, ch):
        """Handle one typed character of an algebraic square like ``e4``."""
        if ch in "abcdefgh" and len(self.type_buf) == 0:
            self.type_buf = ch
            return True
        if ch in "12345678" and len(self.type_buf) == 1:
            name = self.type_buf + ch
            self.type_buf = ""
            try:
                self.activate(chess.parse_square(name))
            except ValueError:
                pass
            return True
        if ch in "abcdefgh":                # start a new square over the old letter
            self.type_buf = ch
            return True
        return False

    # -- rendering -----------------------------------------------------------------

    def _piece_fg(self, color, dark_bg):
        if color == chess.WHITE:
            return self.term.bold + self.term.white
        fg = self._black_on_dark if dark_bg else self.term.black
        return self.term.bold + fg

    def _legal_targets(self):
        if self.selected is None:
            return set()
        return {m.to_square for m in self.board.legal_moves
                if m.from_square == self.selected}

    def render_lines(self, layout):
        term = self.term
        lines = []

        mode = f"vs Stockfish ({self.level})" if self.ai_mode else "local 2 players"
        lines.append(term.bold_cyan("♞ TERMINAL CHESS") + term.normal +
                     term.dim(f"   {mode}"))

        def file_labels():
            s = " " * layout.board_left
            for f in range(8):
                s += f"{chr(ord('a') + f):^{layout.square_w}}"
            return s

        lines.append(file_labels())

        targets = self._legal_targets()
        checked_king = self.board.king(self.board.turn) if self.board.is_check() else None
        mid_row = layout.rows // 2

        for rank in range(7, -1, -1):
            for row in range(layout.rows):
                is_mid = row == mid_row
                prefix = f" {rank + 1}" if is_mid else "  "
                line = prefix.ljust(layout.board_left)
                for file in range(8):
                    sq = chess.square(file, rank)
                    piece = self.board.piece_at(sq)
                    dark = (rank + file) % 2 == 0

                    # background priority: check > selected > legal > last move > square
                    bg = self._light_bg if not dark else self._dark_bg
                    dark_bg = dark
                    if self.last_move and sq in (self.last_move.from_square,
                                                 self.last_move.to_square):
                        bg, dark_bg = term.on_blue, True
                    if sq in targets:
                        bg, dark_bg = term.on_green, False
                    if sq == self.selected:
                        bg, dark_bg = term.on_yellow, False
                    if sq == checked_king:
                        bg, dark_bg = term.on_red, False

                    glyph = ""
                    if piece is not None:
                        glyph = GLYPHS[(piece.color, piece.piece_type)]
                        fg = self._piece_fg(piece.color, dark_bg)
                    elif sq in targets:
                        glyph = "•"
                        fg = (term.bold + term.white) if dark_bg else (term.bold + term.black)
                    else:
                        fg = ""

                    content = f"{glyph:^{layout.content_w}}" if is_mid else " " * layout.content_w
                    cell = bg + fg + " " + content + " "
                    if sq == self.cursor:
                        cell = term.reverse + cell
                    line += cell + term.normal

                if is_mid:
                    line += f" {rank + 1}"
                lines.append(line)

        lines.append(file_labels())
        lines.append(self._status_line())
        if not layout.sidebar:
            lines.append(self._compact_info_line())
            lines.append(self._compact_moves_line())
        lines.append(self._help_line(layout))

        # Keep every board-side line inside the layout budget so nothing
        # wraps (a wrap would desync the mouse mapping below it).
        budget = (layout.sidebar_x if layout.sidebar
                  else layout.board_left + layout.board_width + 2)
        lines = [self._truncate(line, budget) for line in lines]

        if layout.sidebar:
            lines = self._merge_sidebar(lines, layout)
        return lines

    def _truncate(self, line, limit):
        """Truncate ``line`` to ``limit`` visible cells, preserving escapes."""
        if limit <= 0 or self.term.length(line) <= limit:
            return line
        out = []
        visible = 0
        pos = 0
        for match in _ANSI_RE.finditer(line):
            chunk = line[pos:match.start()]
            if visible + len(chunk) > limit:
                out.append(chunk[:max(0, limit - visible)])
                break
            out.append(chunk)
            visible += len(chunk)
            out.append(match.group(0))
            pos = match.end()
        else:
            out.append(line[pos:pos + max(0, limit - visible)])
        out.append(self.term.normal)
        return "".join(out)

    def _status_line(self):
        term = self.term
        oc = self.outcome()
        if oc is not None:
            winner, text = oc
            if winner is None:
                return term.bold_yellow(text)
            style = term.bold_green if winner == chess.WHITE else term.bold_red
            return style(text) + term.normal + \
                   term.dim("  —  press r for a new game, q to quit")
        if self.pending_promotion:
            return term.bold_yellow(
                "Promote pawn to:  Q queen · R rook · B bishop · N knight   (Esc to cancel)")
        if self.thinking:
            dots = "." * (1 + int(time.monotonic() * 2) % 3)
            return term.bold_yellow(f"Stockfish is thinking{dots}")
        if self.board.is_check():
            side = "White" if self.board.turn == chess.WHITE else "Black"
            return term.bold_red(f"Check! {side} to move — defend the king")
        if self.note:
            return term.bold_yellow(self.note)
        if self.selected is not None:
            piece = self.board.piece_at(self.selected)
            name = chess.piece_name(piece.piece_type) if piece else "piece"
            return (f"{name.capitalize()} on {chess.square_name(self.selected)} selected — "
                    "choose a highlighted square, or pick another piece")
        side = "White" if self.board.turn == chess.WHITE else "Black"
        text = f"{side} to move"
        if self.type_buf:
            text += f"   (typing: {self.type_buf}…)"
        return text

    def _clock_text(self, color):
        marker = "▶" if self.board.turn == color and not self.game_over() else " "
        glyph = GLYPHS[(color, chess.KING)]
        name = "White" if color == chess.WHITE else "Black"
        remaining = self.clocks[color]
        low = remaining is not None and remaining < 30 and not self.game_over()
        label = f"{marker} {glyph} {name:<6} {fmt_clock(remaining)}"
        if low:
            return self.term.bold_red(label)
        if self.board.turn == color and not self.game_over():
            return self.term.bold(label)
        return label

    def _compact_info_line(self):
        w_cap = "".join(self.captured_by(chess.WHITE)) or "—"
        b_cap = "".join(self.captured_by(chess.BLACK)) or "—"
        return (f"{self._clock_text(chess.WHITE)}   {self._clock_text(chess.BLACK)}"
                f"   captured ♔:{w_cap}  ♚:{b_cap}")

    def _moves_pairs(self):
        pairs = []
        for i in range(0, len(self.sans), 2):
            white = self.sans[i]
            black = self.sans[i + 1] if i + 1 < len(self.sans) else ""
            pairs.append((i // 2 + 1, white, black))
        return pairs

    def _compact_moves_line(self):
        pairs = self._moves_pairs()[-6:]
        if not pairs:
            return "Moves: —"
        return "Moves: " + "  ".join(f"{n}.{w} {b}".strip() for n, w, b in pairs)

    def _help_line(self, layout):
        text = HELP_TEXT
        cursor = f"cursor {chess.square_name(self.cursor)}"
        width = layout.board_left + layout.board_width + 2
        if len(text) + 4 + len(cursor) <= width:
            text = text + " " * (width - len(text) - len(cursor)) + cursor
        return self.term.dim(text[:layout.board_left + layout.board_width + 2])

    def _sidebar_lines(self, count):
        term = self.term
        total = self.material_diff()
        mat = ""
        if total > 0:
            mat = f"   White +{total}"
        elif total < 0:
            mat = f"   Black +{-total}"

        head = [
            term.bold_cyan("─ GAME ─"),
            f"Mode    " + ("Stockfish" if self.ai_mode else "2 players"),
            f"Level   {self.level}" if self.ai_mode else "Clock   " + fmt_clock(self.clocks[chess.WHITE]),
            "",
            self._clock_text(chess.WHITE),
            self._clock_text(chess.BLACK),
            "",
            "Captured by White:",
            "  " + ("".join(self.captured_by(chess.WHITE)) or "—"),
            "Captured by Black:",
            "  " + ("".join(self.captured_by(chess.BLACK)) or "—"),
            mat if mat else "Material  level",
            "",
            term.bold_cyan("─ MOVES ─"),
        ]
        pairs = self._moves_pairs()
        room = max(0, count - len(head))
        shown = pairs[-room:] if room else []
        move_lines = [f"{n:>3}. {w:<7} {b}" for n, w, b in shown]
        if not shown and not pairs:
            move_lines = ["  (no moves yet)"]
        return (head + move_lines)[:count]

    def _merge_sidebar(self, lines, layout):
        term = self.term
        sidebar = self._sidebar_lines(len(lines))
        # pad to full height: zip() would otherwise silently drop every
        # board line below the end of a short sidebar
        sidebar += [""] * (len(lines) - len(sidebar))
        merged = []
        for line, side in zip(lines, sidebar):
            pad = layout.sidebar_x - term.length(line)
            merged.append(line + " " * max(0, pad) + side)
        return merged

    def draw(self, layout):
        out = self.term.home
        body = ("\r\n").join(line + self.term.clear_eol for line in self.render_lines(layout))
        sys.stdout.write(out + body + self.term.clear_eos)
        sys.stdout.flush()

    # -- main loop -------------------------------------------------------------------

    def run(self):
        term = self.term
        layout = None
        last_dims = None
        last_spinner = 0.0
        self.resume_tick()
        self.maybe_start_ai()   # in case Black ever starts (defensive; White moves first)

        while True:
            dims = (term.width, term.height)
            current_layout = choose_layout(*dims)
            if current_layout is None:
                if dims != last_dims:
                    sys.stdout.write(term.home + term.clear + term.bold_red(
                        f"Terminal too small ({dims[0]}×{dims[1]}). "
                        "Please resize to at least 80×24 — or press q to quit."))
                    sys.stdout.flush()
                    last_dims = dims
                layout = None
                val = term.inkey(timeout=0.2)
                if val in ("q", "Q", "\x03", "\x04"):
                    break
                continue

            if layout is None or dims != last_dims:
                layout = current_layout
                last_dims = dims
                self.draw(layout)
                self._shown_second = int(time.monotonic())
                last_spinner = time.monotonic()

            self.tick_clocks()
            ai_finished = self.poll_ai()

            val = term.inkey(timeout=0.05)
            changed = ai_finished
            now = time.monotonic()
            quit_requested = False

            if val.is_sequence and val.name and val.name.startswith("MOUSE_"):
                # ── mouse click ──
                name = val.name
                if not any(tag in name for tag in ("RELEASE", "DRAG", "MOTION", "WHEEL")):
                    try:
                        mx, my = val.mouse_xy
                    except Exception:
                        mx = my = None
                    if mx is not None:
                        sq = self.square_at(mx, my, layout)
                        if sq is not None:
                            self.cursor = sq
                            before = (self.selected, self.pending_promotion,
                                      len(self.board.move_stack))
                            self.activate(sq)
                            after = (self.selected, self.pending_promotion,
                                     len(self.board.move_stack))
                            changed = changed or before != after
                        elif self.selected is not None:
                            self.selected = None
                            changed = True

            elif val.is_sequence:
                # ── keyboard: arrows / enter / esc / backspace ──
                name = val.name or ""
                file = chess.square_file(self.cursor)
                rank = chess.square_rank(self.cursor)
                if name == "KEY_UP":
                    self.cursor = chess.square(file, min(7, rank + 1))
                    changed = True
                elif name == "KEY_DOWN":
                    self.cursor = chess.square(file, max(0, rank - 1))
                    changed = True
                elif name == "KEY_LEFT":
                    self.cursor = chess.square(max(0, file - 1), rank)
                    changed = True
                elif name == "KEY_RIGHT":
                    self.cursor = chess.square(min(7, file + 1), rank)
                    changed = True
                elif "ENTER" in name:
                    self.activate(self.cursor)
                    changed = True
                elif name == "KEY_ESCAPE":
                    self.pending_promotion = None
                    self.selected = None
                    self.type_buf = ""
                    changed = True
                elif name == "KEY_BACKSPACE":
                    self.type_buf = ""
                    self.selected = None
                    changed = True

            elif val:  # plain character key
                if val in ("\x03", "\x04"):       # Ctrl+C / Ctrl+D (cbreak mode)
                    quit_requested = True
                elif val in (" ", "\n", "\r"):    # Space / Enter: act on cursor
                    self.activate(self.cursor)
                    changed = True
                else:
                    low = val.lower()
                    if self.pending_promotion and low in PROMOTION_KEYS:
                        changed = self.complete_promotion(low) or changed
                    elif low == "q":
                        # 'q' means "queen" while a promotion is pending,
                        # otherwise it quits.
                        if self.pending_promotion:
                            changed = self.complete_promotion("q") or changed
                        else:
                            quit_requested = True
                    elif low == "u":
                        changed = self.undo() or changed
                    elif low == "r":
                        self.restart()
                        changed = True
                    elif self.type_square_char(low):
                        changed = True

            if quit_requested:
                break

            # clock face / spinner refresh
            if int(now) != self._shown_second:
                self._shown_second = int(now)
                changed = True
            if self.thinking and now - last_spinner >= 0.3:
                changed = True

            if changed:
                self.draw(layout)
                last_spinner = now


# ── entry point ────────────────────────────────────────────────────────────────

def build_parser():
    parser = argparse.ArgumentParser(
        prog="terminal-chess",
        description="Chess in your Linux terminal — play White against Stockfish "
                    "(or a friend, with --no-ai).")
    parser.add_argument("--no-ai", action="store_true",
                        help="local 2-player mode (no Stockfish)")
    parser.add_argument("--level", choices=sorted(LEVELS), default="normal",
                        help="Stockfish strength (default: normal)")
    parser.add_argument("--minutes", type=float, default=5.0, metavar="N",
                        help="minutes per player; 0 = unlimited (default: 5)")
    parser.add_argument("--engine-time", type=float, default=None, metavar="SEC",
                        help="seconds Stockfish may think per move (overrides --level)")
    parser.add_argument("--stockfish", metavar="PATH",
                        help="path to the stockfish binary")
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    return parser


def main(argv=None):
    if not sys.platform.startswith("linux"):
        print("terminal-chess is for Linux only.  "
              "Grab the Windows/macOS build of your favourite chess app instead.",
              file=sys.stderr)
        return 1

    args = build_parser().parse_args(argv)
    term = Terminal()

    if not args.no_ai and args.stockfish and not find_stockfish(args.stockfish):
        print(f"warning: --stockfish {args.stockfish!r} is not executable; "
              "falling back to a PATH search.", file=sys.stderr)

    game = Game(term, ai=not args.no_ai, minutes=args.minutes, level=args.level,
                engine_time=args.engine_time,
                engine_path=args.stockfish if os.path.isfile(args.stockfish or "") else None)
    if game.engine_note and not args.no_ai:
        print(f"note: {game.engine_note}", file=sys.stderr)

    try:
        with term.cbreak(), term.hidden_cursor(), term.mouse_enabled():
            game.run()
    except KeyboardInterrupt:
        pass
    finally:
        game.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
