"""Headless tests for terminal_chess — no real terminal required."""
import io
import re
import sys

import chess
from blessed import Terminal

from terminal_chess.app import Game, build_parser, choose_layout, find_stockfish, fmt_clock

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def make_term():
    # Layout sizes are passed explicitly in the tests, so the terminal's
    # own reported size doesn't matter here.
    return Terminal(stream=io.StringIO(), force_styling=True)


def plain(text):
    return ANSI.sub("", text)


# ── helpers ──────────────────────────────────────────────────────────────────

def test_fmt_clock():
    assert fmt_clock(300) == "05:00"
    assert fmt_clock(61) == "01:01"
    assert fmt_clock(0) == "00:00"
    assert fmt_clock(-5) == "00:00"
    assert fmt_clock(None) == "∞"


def test_find_stockfish_explicit():
    assert find_stockfish("/definitely/not/a/real/binary") is None
    assert find_stockfish(sys.executable) == sys.executable


def test_choose_layout():
    big = choose_layout(220, 70)
    assert big is not None and big.sidebar and big.content_w == 13
    small = choose_layout(80, 24)
    assert small is not None and not small.sidebar
    assert choose_layout(40, 10) is None


def test_parser_defaults():
    args = build_parser().parse_args([])
    assert args.level == "normal" and args.minutes == 5.0 and not args.no_ai
    args = build_parser().parse_args(["--no-ai", "--level", "easy", "--minutes", "3"])
    assert args.no_ai and args.level == "easy" and args.minutes == 3.0


# ── rendering ────────────────────────────────────────────────────────────────

def test_render_shows_board_clocks_and_labels():
    game = Game(make_term(), ai=False)
    layout = choose_layout(160, 50)
    text = plain("\n".join(game.render_lines(layout)))
    assert "TERMINAL CHESS" in text
    assert "♔" in text and "♚" in text           # both kings rendered
    assert "05:00" in text                        # clocks
    assert "White" in text and "Black" in text
    for letter in "abcdefgh":                     # file labels
        assert letter in text
    assert game.captured_by(chess.WHITE) == []    # nothing captured yet


def test_sidebar_render_is_complete():
    # regression: a short sidebar must not truncate the lower board rows
    game = Game(make_term(), ai=False)
    layout = choose_layout(160, 50)
    assert layout.sidebar
    lines = game.render_lines(layout)
    assert len(lines) == layout.total_lines
    text = plain("\n".join(lines))
    assert "White to move" in text
    assert "♖" in text                      # rank-1 pieces present


def test_render_after_move_shows_san():
    game = Game(make_term(), ai=False)
    game.activate(chess.E2)
    game.activate(chess.E4)
    layout = choose_layout(160, 50)
    text = plain("\n".join(game.render_lines(layout)))
    assert "1. e4" in text


# ── move logic ───────────────────────────────────────────────────────────────

def test_select_and_move():
    game = Game(make_term(), ai=False)
    game.activate(chess.E2)
    assert game.selected == chess.E2
    game.activate(chess.E4)
    assert game.board.turn == chess.BLACK
    assert game.sans == ["e4"]
    assert game.last_move == chess.Move(chess.E2, chess.E4)
    assert game.selected is None


def test_illegal_move_rejected_and_reselects():
    game = Game(make_term(), ai=False)
    game.activate(chess.E2)
    game.activate(chess.E5)                       # too far — not legal
    assert game.selected is None
    assert len(game.board.move_stack) == 0
    game.activate(chess.E2)
    game.activate(chess.D2)                       # own pawn — reselect
    assert game.selected == chess.D2


def test_typed_squares():
    game = Game(make_term(), ai=False)
    for ch in "e2e4":
        assert game.type_square_char(ch)
    assert game.sans == ["e4"]


def test_promotion_flow():
    game = Game(make_term(), ai=False)
    game.board.set_fen("8/P7/8/8/8/8/k6K/8 w - - 0 1")
    game.activate(chess.A7)
    game.activate(chess.A8)
    assert game.pending_promotion == (chess.A7, chess.A8)
    assert game.complete_promotion("q")
    piece = game.board.piece_at(chess.A8)
    assert piece is not None and piece.piece_type == chess.QUEEN
    assert piece.color == chess.WHITE


def test_undo():
    game = Game(make_term(), ai=False)
    game.activate(chess.E2)
    game.activate(chess.E4)
    game.activate(chess.E7)
    game.activate(chess.E5)
    assert game.undo()
    assert game.board.turn == chess.BLACK   # one ply taken back (e5)
    assert game.sans == ["e4"]
    assert game.last_move == chess.Move(chess.E2, chess.E4)


def test_square_at_matches_renderer():
    layout = choose_layout(160, 50)
    game = Game(make_term(), ai=False)
    for sq in (chess.A1, chess.E4, chess.H8, chess.C6):
        x = layout.board_left + chess.square_file(sq) * layout.square_w + 2
        y = layout.board_top + (7 - chess.square_rank(sq)) * layout.rows + 1
        assert game.square_at(x, y, layout) == sq
    assert game.square_at(0, 0, layout) is None
    assert game.square_at(10_000, 10_000, layout) is None


def test_missing_engine_falls_back_to_local():
    game = Game(make_term(), ai=True, engine_path="/no/such/stockfish")
    assert game.engine is None
    assert game.ai_mode is False
    assert "stockfish" in (game.engine_note or "").lower()
