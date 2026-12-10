"""
ui.py — Interfaz gráfica (pygame-ce) del Ajedrez Evolutivo.

Estilo inspirado en las webs de ajedrez modernas: tablero marrón claro/oscuro,
panel lateral oscuro, puntos translúcidos para las jugadas y colores propios
para las habilidades. Todo se dibuja en un lienzo lógico de 1240×800 que se
escala a la ventana (redimensionable), así funciona igual en cualquier pantalla.

Pantallas: MENÚ → DRAFT → PARTIDA.
La IA calcula en un hilo aparte para que la interfaz nunca se congele.
"""
from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

import pygame

from ai import CONFIG, AIPlayer, Difficulty
from board import (
    ABILITY_STEP, CASTLE_K, CASTLE_Q, PROMOTION, RANGED, SHIELD_BREAK,
    STATIONARY_FLAGS, Board, GameStatus, Move, sq_name,
)
from pieces import (
    ABILITIES, BISHOP, BLACK, COLOR_NAME, DRAFT_OPTIONS, KING, KNIGHT, MAX_LEVEL,
    PAWN, QUEEN, RANGED_COOLDOWN_PLIES, ROOK, SPANISH_NAME, WHITE, Piece,
    xp_for_next_level,
)

# ---------------------------------------------------------------------------
# Diseño
# ---------------------------------------------------------------------------
W, H = 1240, 800
SQ = 88
BOARD_X, BOARD_Y = 40, 40
BOARD_PX = SQ * 8
PANEL_X, PANEL_W = 784, 420

BG = (38, 36, 33)
PANEL = (48, 46, 43)
CARD = (58, 56, 52)
CARD_HI = (72, 69, 64)
BORDER = (80, 77, 72)
TEXT = (235, 233, 228)
MUTED = (160, 156, 150)
FAINT = (115, 112, 107)
ACCENT = (129, 182, 76)          # verde de botón principal
ACCENT_DARK = (98, 146, 56)
LIGHT_SQ = (240, 217, 181)
DARK_SQ = (181, 136, 99)

HL_SELECTED = (20, 85, 30, 130)
HL_LAST = (155, 199, 0, 105)
HINT_MOVE = (20, 85, 30, 95)
HINT_ABILITY = (142, 68, 173, 190)
HINT_RANGED = (226, 72, 52, 220)
HINT_SHIELD = (36, 170, 210, 220)

LEVEL_COLOR = {1: (125, 122, 117), 2: (52, 152, 219), 3: (243, 156, 18)}
SHIELD_COLOR = (64, 196, 230)
EVENT_LEVEL = (243, 186, 72)
EVENT_SHIELD = (110, 205, 235)

GLYPH_FILLED = {KING: "♚", QUEEN: "♛", ROOK: "♜",
                BISHOP: "♝", KNIGHT: "♞", PAWN: "♟"}
GLYPH_HOLLOW = {KING: "♔", QUEEN: "♕", ROOK: "♖",
                BISHOP: "♗", KNIGHT: "♘", PAWN: "♙"}

ANIM_TIME = 0.16
AI_MIN_THINK = 0.35


# ---------------------------------------------------------------------------
# Utilidades de dibujo
# ---------------------------------------------------------------------------
class Fonts:
    """Caché de fuentes y de textos renderizados (evita re-renderizar cada frame)."""

    def __init__(self) -> None:
        self._fonts: dict[tuple[int, bool], pygame.font.Font] = {}
        self._cache: dict[tuple, pygame.Surface] = {}
        self.symbol_path = pygame.font.match_font(
            ["segoeuisymbol", "dejavusans", "notosanssymbols2", "freeserif", "arialunicodems"])

    def get(self, size: int, bold: bool = False) -> pygame.font.Font:
        key = (size, bold)
        if key not in self._fonts:
            self._fonts[key] = pygame.font.SysFont("segoeui,helveticaneue,arial", size, bold=bold)
        return self._fonts[key]

    def render(self, text: str, size: int, color, bold: bool = False) -> pygame.Surface:
        key = (text, size, color, bold)
        surf = self._cache.get(key)
        if surf is None:
            if len(self._cache) > 3000:
                self._cache.clear()
            surf = self.get(size, bold).render(text, True, color)
            self._cache[key] = surf
        return surf


def draw_text(dst, fonts: Fonts, text: str, pos, size=16, color=TEXT, bold=False, anchor="topleft"):
    surf = fonts.render(text, size, color, bold)
    rect = surf.get_rect(**{anchor: pos})
    dst.blit(surf, rect)
    return rect


def wrap_text(fonts: Fonts, text: str, size: int, width: int, bold=False) -> list[str]:
    font = fonts.get(size, bold)
    words, lines, line = text.split(), [], ""
    for w in words:
        test = f"{line} {w}".strip()
        if font.size(test)[0] <= width:
            line = test
        else:
            if line:
                lines.append(line)
            line = w
    if line:
        lines.append(line)
    return lines


def alpha_rect(dst, color, rect, radius=0):
    s = pygame.Surface((rect[2], rect[3]), pygame.SRCALPHA)
    pygame.draw.rect(s, color, s.get_rect(), border_radius=radius)
    dst.blit(s, (rect[0], rect[1]))


def shield_icon(dst, center, size, color=SHIELD_COLOR):
    cx, cy = center
    w, h = size, size * 1.15
    pts = [(cx - w / 2, cy - h / 2), (cx + w / 2, cy - h / 2), (cx + w / 2, cy),
           (cx, cy + h / 2), (cx - w / 2, cy)]
    pygame.draw.polygon(dst, color, pts)
    pygame.draw.polygon(dst, (255, 255, 255), pts, 2)


class PieceArt:
    """Pre-renderiza las piezas a partir de glifos Unicode (sin ficheros de imagen)."""

    def __init__(self, fonts: Fonts, size: int) -> None:
        self.size = size
        self.path = fonts.symbol_path
        self.fonts = fonts
        self.cache: dict[tuple[str, int, int], pygame.Surface] = {}
        self._glyph_fonts: dict[int, pygame.font.Font] = {}

    def _font(self, size: int) -> pygame.font.Font:
        if size not in self._glyph_fonts:
            self._glyph_fonts[size] = pygame.font.Font(self.path, int(size * 0.82))
        return self._glyph_fonts[size]

    def get(self, kind: str, color: int, size: int | None = None) -> pygame.Surface:
        size = size or self.size
        key = (kind, color, size)
        if key not in self.cache:
            self.cache[key] = self._build(kind, color, size)
        return self.cache[key]

    def _crop(self, surf: pygame.Surface) -> pygame.Surface:
        return surf.subsurface(surf.get_bounding_rect()).copy()

    def _build(self, kind: str, color: int, size: int) -> pygame.Surface:
        out = pygame.Surface((size, size), pygame.SRCALPHA)
        if self.path is None:                         # sin fuente de símbolos: disco + letra
            fill = (248, 248, 248) if color == WHITE else (40, 40, 40)
            pygame.draw.circle(out, fill, (size // 2, size // 2), int(size * 0.36))
            pygame.draw.circle(out, (30, 30, 30), (size // 2, size // 2), int(size * 0.36), 3)
            letter = self.fonts.get(int(size * 0.42), True).render(
                SPANISH_NAME[kind][0], True, (30, 30, 30) if color == WHITE else (240, 240, 240))
            out.blit(letter, letter.get_rect(center=(size // 2, size // 2)))
            return out
        font = self._font(size)
        glyph = GLYPH_FILLED[kind]
        if color == WHITE:
            fill, rim = (250, 250, 248), (35, 35, 35)
        else:
            fill, rim = (38, 37, 36), (236, 234, 230)
        body = self._crop(font.render(glyph, True, fill))
        edge = self._crop(font.render(glyph, True, rim))
        shadow = self._crop(font.render(glyph, True, (0, 0, 0)))
        shadow.set_alpha(60)
        r = body.get_rect(center=(size // 2, size // 2 + 1))
        out.blit(shadow, r.move(2, 3))
        k = max(1, size // 40)
        for dx in (-k, 0, k):
            for dy in (-k, 0, k):
                if dx or dy:
                    out.blit(edge, r.move(dx, dy))
        out.blit(body, r)
        if color == WHITE:                            # detalles interiores del contorno
            detail = self._crop(font.render(GLYPH_HOLLOW[kind], True, rim))
            out.blit(detail, detail.get_rect(center=r.center))
        return out


@dataclass
class Button:
    rect: pygame.Rect
    label: str
    on_click: Callable[[], None]
    primary: bool = False
    selected: bool = False
    enabled: bool = True
    sublabel: str = ""

    def draw(self, dst, fonts: Fonts, mouse) -> None:
        hover = self.enabled and self.rect.collidepoint(mouse)
        if self.primary:
            base = ACCENT if self.enabled else (90, 100, 80)
            col = tuple(min(255, c + 18) for c in base) if hover else base
            pygame.draw.rect(dst, ACCENT_DARK, self.rect.move(0, 3), border_radius=8)
        elif self.selected:
            col = (82, 110, 60) if not hover else (92, 122, 68)
        else:
            col = CARD_HI if hover else CARD
        pygame.draw.rect(dst, col, self.rect, border_radius=8)
        if self.selected and not self.primary:
            pygame.draw.rect(dst, ACCENT, self.rect, 2, border_radius=8)
        tc = TEXT if self.enabled else FAINT
        if self.sublabel:
            draw_text(dst, fonts, self.label, (self.rect.centerx, self.rect.y + 10), 17, tc, True, "midtop")
            draw_text(dst, fonts, self.sublabel, (self.rect.centerx, self.rect.bottom - 10), 13, MUTED, False, "midbottom")
        else:
            draw_text(dst, fonts, self.label, self.rect.center, 16, tc, True, "center")

    def handle(self, pos) -> bool:
        if self.enabled and self.rect.collidepoint(pos):
            self.on_click()
            return True
        return False


@dataclass
class Anim:
    surf: pygame.Surface
    start_xy: tuple[float, float]
    end_xy: tuple[float, float]
    hide_sq: int
    t0: float = field(default_factory=time.perf_counter)

    def pos(self) -> tuple[float, float] | None:
        k = (time.perf_counter() - self.t0) / ANIM_TIME
        if k >= 1:
            return None
        k = 1 - (1 - k) ** 3                          # ease-out cúbico
        return (self.start_xy[0] + (self.end_xy[0] - self.start_xy[0]) * k,
                self.start_xy[1] + (self.end_xy[1] - self.start_xy[1]) * k)


@dataclass
class Flash:
    sq: int
    color: tuple[int, int, int]
    t0: float = field(default_factory=time.perf_counter)
    dur: float = 0.45


# ---------------------------------------------------------------------------
# Aplicación
# ---------------------------------------------------------------------------
class App:
    def __init__(self) -> None:
        _enable_dpi_awareness()
        pygame.init()
        pygame.display.set_caption("Ajedrez Evolutivo")
        dw, dh = pygame.display.get_desktop_sizes()[0]
        scale = min(1.25, 0.94 * dw / W, 0.88 * dh / H)
        self.window = pygame.display.set_mode((int(W * scale), int(H * scale)), pygame.RESIZABLE)
        self.canvas = pygame.Surface((W, H))
        self.clock = pygame.time.Clock()
        self.fonts = Fonts()
        self.art = PieceArt(self.fonts, SQ)
        self._fit()

        # Ajustes del menú
        self.mode = "ai"                     # "pvp" | "ai"
        self.difficulty = Difficulty.MEDIUM
        self.human_color = WHITE
        self.screen = "menu"
        self.running = True
        self._reset_game_state()

    # -- escalado de la ventana ----------------------------------------------
    def _fit(self) -> None:
        ww, wh = self.window.get_size()
        self.scale = min(ww / W, wh / H)
        self.offset = ((ww - W * self.scale) / 2, (wh - H * self.scale) / 2)

    def _to_canvas(self, pos) -> tuple[int, int]:
        return (int((pos[0] - self.offset[0]) / self.scale), int((pos[1] - self.offset[1]) / self.scale))

    # -- estado ---------------------------------------------------------------
    def _reset_game_state(self) -> None:
        self.board = Board()
        self.bottom_color = WHITE
        self.auto_rotate = True
        self.selected: int | None = None
        self.sel_moves: list[Move] = []
        self.legal_cache: list[Move] | None = None
        self.choice: tuple[int, list[Move]] | None = None   # popup de elección
        self.anim: Anim | None = None
        self.flashes: list[Flash] = []
        self.status = GameStatus(False, "", None)
        self.show_result = True
        self.ai: AIPlayer | None = None
        self.ai_thread: threading.Thread | None = None
        self.ai_result: Move | None = None
        self.ai_started = 0.0
        self.ai_summary = ""
        self.history_scroll = 0
        self.pending_flip = False
        # Draft
        self.draft_queue: list[int] = []
        self.draft_color = WHITE
        self.draft_option = "B"
        self.draft_files: set[int] = {2, 3, 4, 5}
        self.draft_notes: list[str] = []

    # =======================================================================
    # Bucle principal
    # =======================================================================
    def run(self) -> None:
        while self.running:
            mouse = self._to_canvas(pygame.mouse.get_pos())
            for ev in pygame.event.get():
                self._handle_event(ev)
            self._update()
            self.canvas.fill(BG)
            buttons = self._draw(mouse)
            self._buttons = buttons
            self._present()
            self.clock.tick(60)
        pygame.quit()

    def _present(self) -> None:
        self.window.fill((20, 19, 18))
        size = (int(W * self.scale), int(H * self.scale))
        if size == (W, H):
            self.window.blit(self.canvas, self.offset)
        else:
            self.window.blit(pygame.transform.smoothscale(self.canvas, size), self.offset)
        pygame.display.flip()

    def _handle_event(self, ev) -> None:
        if ev.type == pygame.QUIT:
            self.running = False
        elif ev.type == pygame.VIDEORESIZE:
            self.window = pygame.display.set_mode((max(620, ev.w), max(400, ev.h)), pygame.RESIZABLE)
            self._fit()
        elif ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
            pos = self._to_canvas(ev.pos)
            if self.choice is not None:
                self._click_choice(pos)
                return
            for b in getattr(self, "_buttons", []):
                if b.handle(pos):
                    return
            if self.screen == "game":
                self._click_board(pos)
            elif self.screen == "draft":
                self._click_draft_board(pos)
        elif ev.type == pygame.MOUSEWHEEL and self.screen == "game":
            self.history_scroll = max(0, self.history_scroll - ev.y)
        elif ev.type == pygame.KEYDOWN:
            if ev.key == pygame.K_ESCAPE:
                if self.choice:
                    self.choice = None
                else:
                    self.selected, self.sel_moves = None, []
            elif ev.key == pygame.K_f and self.screen == "game":
                self.bottom_color ^= 1

    # =======================================================================
    # Lógica por frame
    # =======================================================================
    def _update(self) -> None:
        if self.screen != "game":
            return
        if self.anim is not None and self.anim.pos() is None:
            self.anim = None
            if self.pending_flip:
                self.pending_flip = False
                self.bottom_color = self.board.side
        self.flashes = [f for f in self.flashes if time.perf_counter() - f.t0 < f.dur]
        if self.status.over or self.anim is not None:
            return
        if self.ai is not None and self.board.side == self.ai.color:
            if self.ai_thread is None:
                self.ai_result = None
                self.ai_started = time.perf_counter()
                self.ai_thread = threading.Thread(target=self._ai_worker, daemon=True)
                self.ai_thread.start()
            elif not self.ai_thread.is_alive() and time.perf_counter() - self.ai_started >= AI_MIN_THINK:
                self.ai_thread = None
                if self.ai_result is not None:
                    self.ai_summary = self.ai.stats.summary()
                    self._play(self.ai_result)

    def _ai_worker(self) -> None:
        self.ai_result = self.ai.choose_move(self.board)

    def _legal(self) -> list[Move]:
        if self.legal_cache is None:
            self.legal_cache = self.board.legal_moves()
        return self.legal_cache

    def _play(self, move: Move) -> None:
        """Aplica una jugada real con animación y efectos."""
        mover = self.board.squares[move.frm]
        surf = self.art.get(mover.kind, mover.color)
        if move.flag in STATIONARY_FLAGS:
            color = HINT_SHIELD[:3] if move.flag == SHIELD_BREAK else HINT_RANGED[:3]
            self.flashes.append(Flash(move.to, color))
        else:
            self.anim = Anim(surf, self._sq_xy(move.frm), self._sq_xy(move.to), move.to)
        self.board.push(move)
        self.legal_cache = None
        self.selected, self.sel_moves = None, []
        self.status = self.board.status()
        self.show_result = True
        self.history_scroll = 0
        if self.mode == "pvp" and self.auto_rotate and not self.status.over:
            if self.anim is None:
                self.bottom_color = self.board.side
            else:
                self.pending_flip = True

    # =======================================================================
    # Coordenadas del tablero
    # =======================================================================
    def _sq_xy(self, sq: int) -> tuple[int, int]:
        f, r = sq & 7, sq >> 3
        col, row = (f, 7 - r) if self.bottom_color == WHITE else (7 - f, r)
        return BOARD_X + col * SQ, BOARD_Y + row * SQ

    def _xy_sq(self, pos) -> int | None:
        x, y = pos[0] - BOARD_X, pos[1] - BOARD_Y
        if not (0 <= x < BOARD_PX and 0 <= y < BOARD_PX):
            return None
        col, row = x // SQ, y // SQ
        f, r = (col, 7 - row) if self.bottom_color == WHITE else (7 - col, row)
        return r * 8 + f

    # =======================================================================
    # Clicks
    # =======================================================================
    def _human_turn(self) -> bool:
        return (not self.status.over and self.anim is None and self.ai_thread is None
                and (self.ai is None or self.board.side != self.ai.color))

    def _click_board(self, pos) -> None:
        sq = self._xy_sq(pos)
        if sq is None or not self._human_turn():
            return
        if self.selected is not None:
            options = [m for m in self.sel_moves if m.to == sq]
            if options:
                if len(options) == 1:
                    self._play(options[0])
                else:
                    self.choice = (sq, options)
                return
        p = self.board.squares[sq]
        if p is not None and p.color == self.board.side and sq != self.selected:
            self.selected = sq
            self.sel_moves = [m for m in self._legal() if m.frm == sq]
        else:
            self.selected, self.sel_moves = None, []

    def _click_choice(self, pos) -> None:
        _, options = self.choice
        for rect, move in self._choice_layout(options):
            if rect.collidepoint(pos):
                self.choice = None
                self._play(move)
                return
        self.choice = None

    @staticmethod
    def move_label(board: Board, m: Move) -> str:
        if m.flag == PROMOTION:
            return f"Coronar en {SPANISH_NAME[m.promo]}"
        if m.flag == RANGED:
            return f"{m.ability}: eliminar sin moverse"
        if m.flag == SHIELD_BREAK:
            return f"{m.ability}: romper escudo" if m.ability else "Romper escudo"
        if m.ability:
            return m.ability
        return "Mover y capturar" if board.capture_square(m) is not None else "Mover"

    # =======================================================================
    # Acciones de botones
    # =======================================================================
    def _start_draft(self) -> None:
        self._reset_game_state()
        if self.mode == "ai":
            ai_color = self.human_color ^ 1
            self.ai = AIPlayer(self.difficulty, ai_color)
            option, files = self.ai.choose_draft()
            self.board.apply_draft(ai_color, option, files)
            self.draft_notes = [f"La IA ({COLOR_NAME[ai_color]}) ha elegido: {DRAFT_OPTIONS[option].title}"]
            self.draft_queue = [self.human_color]
        else:
            self.draft_queue = [WHITE, BLACK]
        self._next_draft()
        self.screen = "draft"

    def _next_draft(self) -> None:
        self.draft_color = self.draft_queue.pop(0)
        self.bottom_color = self.draft_color
        self.draft_option = "B"
        self.draft_files = {2, 3, 4, 5}

    def _confirm_draft(self) -> None:
        files = tuple(sorted(self.draft_files)) if self.draft_option == "A" else ()
        self.board.apply_draft(self.draft_color, self.draft_option, files)
        self.draft_notes.append(f"{COLOR_NAME[self.draft_color]}: {DRAFT_OPTIONS[self.draft_option].title}")
        if self.draft_queue:
            self._next_draft()
        else:
            self.screen = "game"
            self.bottom_color = self.human_color if self.mode == "ai" else WHITE
            self.status = self.board.status()

    def _undo(self) -> None:
        if self.ai_thread is not None or self.anim is not None or not self.board.history:
            return
        plies = 1
        if self.ai is not None:
            # Volver al turno del humano (deshace la respuesta de la IA y la propia).
            plies = 2 if self.board.side != self.ai.color else 1
            if self.board.side == self.ai.color and self.status.over:
                plies = 1
        for _ in range(min(plies, len(self.board.history))):
            self.board.pop()
        self.legal_cache = None
        self.selected, self.sel_moves = None, []
        self.status = self.board.status()
        self.ai_summary = ""
        if self.mode == "pvp" and self.auto_rotate:
            self.bottom_color = self.board.side

    def _to_menu(self) -> None:
        self._reset_game_state()
        self.screen = "menu"

    # =======================================================================
    # Dibujo
    # =======================================================================
    def _draw(self, mouse) -> list[Button]:
        if self.screen == "menu":
            return self._draw_menu(mouse)
        if self.screen == "draft":
            return self._draw_draft(mouse)
        return self._draw_game(mouse)

    # -- tablero ---------------------------------------------------------------
    def _draw_board(self, highlights: dict[int, tuple] | None = None,
                    badges: bool = True, glow: set[int] | None = None) -> None:
        c = self.canvas
        pygame.draw.rect(c, (30, 29, 27), (BOARD_X - 6, BOARD_Y - 6, BOARD_PX + 12, BOARD_PX + 12), border_radius=6)
        for sq in range(64):
            x, y = self._sq_xy(sq)
            light = ((sq & 7) + (sq >> 3)) % 2 == 1
            pygame.draw.rect(c, LIGHT_SQ if light else DARK_SQ, (x, y, SQ, SQ))
        # Coordenadas al estilo de las webs de ajedrez
        for i in range(8):
            fsq = i if self.bottom_color == WHITE else 7 - i
            x, y = BOARD_X + i * SQ, BOARD_Y + BOARD_PX
            col = DARK_SQ if i % 2 == 1 else LIGHT_SQ
            draw_text(c, self.fonts, "abcdefgh"[fsq], (x + SQ - 4, y - 2), 14, col, True, "bottomright")
            rank = 8 - i if self.bottom_color == WHITE else i + 1
            draw_text(c, self.fonts, str(rank), (BOARD_X + 4, BOARD_Y + i * SQ + 2), 14,
                      DARK_SQ if i % 2 == 0 else LIGHT_SQ, True)
        for sq, col in (highlights or {}).items():
            x, y = self._sq_xy(sq)
            alpha_rect(c, col, (x, y, SQ, SQ))
        for sq in glow or ():
            x, y = self._sq_xy(sq)
            pygame.draw.rect(c, LEVEL_COLOR[3], (x + 3, y + 3, SQ - 6, SQ - 6), 3, border_radius=8)

    def _draw_check(self) -> None:
        if not self.board.in_check():
            return
        x, y = self._sq_xy(self.board.king_sq[self.board.side])
        s = pygame.Surface((SQ, SQ), pygame.SRCALPHA)
        for i in range(10, 0, -1):
            pygame.draw.circle(s, (230, 40, 30, int(170 * (1 - i / 10) + 30)), (SQ // 2, SQ // 2), int(SQ * 0.06 * i))
        self.canvas.blit(s, (x, y))

    def _draw_pieces(self, badges: bool = True) -> None:
        hide = self.anim.hide_sq if self.anim else None
        for sq, p in enumerate(self.board.squares):
            if p is None or sq == hide:
                continue
            x, y = self._sq_xy(sq)
            self.canvas.blit(self.art.get(p.kind, p.color), (x, y))
            if badges and p.evolvable:
                self._draw_badges(p, x, y)
        if self.anim:
            pos = self.anim.pos()
            if pos:
                self.canvas.blit(self.anim.surf, pos)

    def _draw_badges(self, p: Piece, x: int, y: int) -> None:
        """Indicadores de nivel, experiencia, escudo y recarga sobre la pieza."""
        c, col = self.canvas, LEVEL_COLOR[p.level]
        pill = pygame.Rect(x + 4, y + SQ - 24, 30, 19)
        pygame.draw.rect(c, col, pill, border_radius=9)
        pygame.draw.rect(c, (255, 255, 255), pill, 1, border_radius=9)
        draw_text(c, self.fonts, f"N{p.level}", pill.center, 12, (255, 255, 255), True, "center")
        nxt = xp_for_next_level(p.kind, p.level)
        if nxt is not None:
            bar = pygame.Rect(x + 38, y + SQ - 15, SQ - 46, 6)
            alpha_rect(c, (0, 0, 0, 110), bar, 3)
            frac = min(1.0, p.xp / nxt)
            if frac > 0:
                pygame.draw.rect(c, LEVEL_COLOR[min(3, p.level + 1)], (bar.x, bar.y, int(bar.w * frac), bar.h), border_radius=3)
        if p.shield:
            shield_icon(c, (x + SQ - 14, y + 15), 15)
        if p.level >= 3 and p.kind in (KNIGHT, BISHOP, ROOK):
            center = (x + 14, y + 14)
            if p.ranged_ready(self.board.ply):
                pygame.draw.circle(c, HINT_RANGED[:3], center, 9)
                pygame.draw.circle(c, (255, 255, 255), center, 9, 2)
                pygame.draw.line(c, (255, 255, 255), (center[0] - 4, center[1]), (center[0] + 4, center[1]), 2)
                pygame.draw.line(c, (255, 255, 255), (center[0], center[1] - 4), (center[0], center[1] + 4), 2)
            else:
                turns = math.ceil((p.ready_ply - self.board.ply) / 2)
                pygame.draw.circle(c, (90, 90, 90), center, 9)
                draw_text(c, self.fonts, str(turns), center, 12, (255, 255, 255), True, "center")

    def _draw_hints(self) -> None:
        c = self.canvas
        by_sq: dict[int, list[Move]] = {}
        for m in self.sel_moves:
            by_sq.setdefault(m.to, []).append(m)
        for sq, moves in by_sq.items():
            x, y = self._sq_xy(sq)
            s = pygame.Surface((SQ, SQ), pygame.SRCALPHA)
            ctr = (SQ // 2, SQ // 2)
            occupied = self.board.squares[sq] is not None
            for m in moves:
                if m.flag == RANGED:
                    pygame.draw.circle(s, HINT_RANGED, ctr, int(SQ * 0.30), 4)
                    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        pygame.draw.line(s, HINT_RANGED, (ctr[0] + dx * SQ * 0.18, ctr[1] + dy * SQ * 0.18),
                                         (ctr[0] + dx * SQ * 0.42, ctr[1] + dy * SQ * 0.42), 4)
                elif m.flag == SHIELD_BREAK:
                    pygame.draw.circle(s, HINT_SHIELD, ctr, int(SQ * 0.44), 6)
                elif m.flag in (ABILITY_STEP,) or (m.ability and not occupied):
                    pygame.draw.circle(s, HINT_ABILITY, ctr, int(SQ * 0.17))
                    pygame.draw.circle(s, (255, 255, 255, 160), ctr, int(SQ * 0.17), 2)
                elif occupied or self.board.capture_square(m) is not None:
                    pygame.draw.circle(s, HINT_MOVE, ctr, int(SQ * 0.47), 7)
                else:
                    pygame.draw.circle(s, HINT_MOVE, ctr, int(SQ * 0.16))
            c.blit(s, (x, y))

    def _draw_flashes(self) -> None:
        now = time.perf_counter()
        for f in self.flashes:
            k = (now - f.t0) / f.dur
            x, y = self._sq_xy(f.sq)
            s = pygame.Surface((SQ, SQ), pygame.SRCALPHA)
            pygame.draw.circle(s, (*f.color, int(220 * (1 - k))), (SQ // 2, SQ // 2), int(SQ * (0.2 + 0.35 * k)), 8)
            self.canvas.blit(s, (x, y))

    def _draw_legend(self) -> None:
        c, y = self.canvas, BOARD_Y + BOARD_PX + 16
        items = [(HINT_MOVE, "Movimiento", "dot"), (HINT_MOVE, "Captura", "ring"),
                 (HINT_ABILITY, "Habilidad", "dot"), (HINT_RANGED, "Ataque a distancia", "cross"),
                 (HINT_SHIELD, "Romper escudo", "ring")]
        x = BOARD_X
        for col, label, shape in items:
            ctr = (x + 9, y + 9)
            solid = (col[0], col[1], col[2])
            if shape == "dot":
                pygame.draw.circle(c, solid, ctr, 6)
            elif shape == "ring":
                pygame.draw.circle(c, solid, ctr, 8, 3)
            else:
                pygame.draw.circle(c, solid, ctr, 7, 2)
                pygame.draw.line(c, solid, (ctr[0] - 9, ctr[1]), (ctr[0] + 9, ctr[1]), 2)
                pygame.draw.line(c, solid, (ctr[0], ctr[1] - 9), (ctr[0], ctr[1] + 9), 2)
            r = draw_text(c, self.fonts, label, (x + 22, y + 9), 13, MUTED, anchor="midleft")
            x = r.right + 18

    # -- menú --------------------------------------------------------------------
    def _draw_menu(self, mouse) -> list[Button]:
        c = self.canvas
        self._draw_board()
        self._draw_pieces(badges=False)
        alpha_rect(c, (20, 19, 18, 120), (BOARD_X, BOARD_Y, BOARD_PX, BOARD_PX))
        draw_text(c, self.fonts, "Ajedrez", (BOARD_X + BOARD_PX // 2, BOARD_Y + 270), 64, (255, 255, 255), True, "center")
        draw_text(c, self.fonts, "Evolutivo", (BOARD_X + BOARD_PX // 2, BOARD_Y + 340), 64, LEVEL_COLOR[3], True, "center")
        draw_text(c, self.fonts, "Captura, sube de nivel y desbloquea habilidades. El jaque mate sigue mandando.",
                  (BOARD_X + BOARD_PX // 2, BOARD_Y + 400), 16, (235, 235, 235), anchor="center")

        pygame.draw.rect(c, PANEL, (PANEL_X, BOARD_Y - 6, PANEL_W, BOARD_PX + 12), border_radius=10)
        x0, y = PANEL_X + 24, BOARD_Y + 18
        bw = PANEL_W - 48
        buttons: list[Button] = []
        draw_text(c, self.fonts, "Nueva partida", (x0, y), 26, TEXT, True)
        y += 52
        draw_text(c, self.fonts, "MODO DE JUEGO", (x0, y), 13, MUTED, True)
        y += 24
        half = (bw - 12) // 2
        buttons.append(Button(pygame.Rect(x0, y, half, 46), "Jugador vs Jugador",
                              lambda: setattr(self, "mode", "pvp"), selected=self.mode == "pvp"))
        buttons.append(Button(pygame.Rect(x0 + half + 12, y, half, 46), "Jugador vs IA",
                              lambda: setattr(self, "mode", "ai"), selected=self.mode == "ai"))
        y += 70
        if self.mode == "ai":
            draw_text(c, self.fonts, "DIFICULTAD", (x0, y), 13, MUTED, True)
            y += 24
            third = (bw - 24) // 3
            subs = {Difficulty.EASY: "Voraz", Difficulty.MEDIUM: "Backtracking", Difficulty.HARD: "Ramif. y poda"}
            for i, d in enumerate(Difficulty):
                buttons.append(Button(pygame.Rect(x0 + i * (third + 12), y, third, 58), d.value,
                                      (lambda d=d: setattr(self, "difficulty", d)),
                                      selected=self.difficulty == d, sublabel=subs[d]))
            y += 70
            cfg = CONFIG[self.difficulty]
            desc = {
                Difficulty.EASY: "Mira solo su propia jugada y elige la mejor según la heurística (con ruido). Coste O(b).",
                Difficulty.MEDIUM: "Explora todo el árbol de estados hasta 2 semijugadas, avanzando y retrocediendo. Coste O(b²).",
                Difficulty.HARD: "Explora 4 semijugadas (5 en finales) descartando ramas con cotas; abre primero las más prometedoras (heap).",
            }[self.difficulty]
            for line in wrap_text(self.fonts, desc, 14, bw):
                draw_text(c, self.fonts, line, (x0, y), 14, MUTED)
                y += 20
            y += 14
            draw_text(c, self.fonts, "TU COLOR", (x0, y), 13, MUTED, True)
            y += 24
            buttons.append(Button(pygame.Rect(x0, y, half, 42), "Blancas",
                                  lambda: setattr(self, "human_color", WHITE), selected=self.human_color == WHITE))
            buttons.append(Button(pygame.Rect(x0 + half + 12, y, half, 42), "Negras",
                                  lambda: setattr(self, "human_color", BLACK), selected=self.human_color == BLACK))
            y += 64
        else:
            for line in wrap_text(self.fonts, "Partida local para dos jugadores. El tablero gira automáticamente "
                                  "tras cada turno (puedes desactivarlo durante la partida).", 14, bw):
                draw_text(c, self.fonts, line, (x0, y), 14, MUTED)
                y += 20
            y += 20

        draw_text(c, self.fonts, "CÓMO SE JUEGA", (x0, y), 13, MUTED, True)
        y += 24
        rules = ["Antes de empezar, cada jugador elige un grupo evolutivo: 4 peones, 2 caballos, 2 torres o 2 alfiles.",
                 "Cada captura da experiencia. Nivel 2 y 3 desbloquean movilidad extra, escudos y ataques a distancia.",
                 "Gana quien dé jaque mate. Las habilidades nunca pueden atacar al rey."]
        for rule in rules:
            lines = wrap_text(self.fonts, rule, 14, bw - 18)
            pygame.draw.circle(c, ACCENT, (x0 + 5, y + 10), 3)
            for line in lines:
                draw_text(c, self.fonts, line, (x0 + 18, y), 14, TEXT)
                y += 20
            y += 6
        buttons.append(Button(pygame.Rect(x0, BOARD_Y + BOARD_PX - 64, bw, 54), "Elegir grupo evolutivo  →",
                              self._start_draft, primary=True))
        for b in buttons:
            b.draw(c, self.fonts, mouse)
        return buttons

    # -- draft -------------------------------------------------------------------
    def _draft_preview_squares(self) -> set[int]:
        opt = DRAFT_OPTIONS[self.draft_option]
        out = set()
        for sq, p in enumerate(self.board.squares):
            if p and p.color == self.draft_color and p.kind == opt.kind:
                if opt.kind != PAWN or (sq & 7) in self.draft_files:
                    out.add(sq)
        return out

    def _click_draft_board(self, pos) -> None:
        if self.draft_option != "A":
            return
        sq = self._xy_sq(pos)
        if sq is None:
            return
        p = self.board.squares[sq]
        if p and p.kind == PAWN and p.color == self.draft_color:
            f = sq & 7
            if f in self.draft_files:
                self.draft_files.discard(f)
            elif len(self.draft_files) < 4:
                self.draft_files.add(f)

    def _draw_draft(self, mouse) -> list[Button]:
        c = self.canvas
        glow = self._draft_preview_squares()
        self._draw_board(glow=glow)
        self._draw_pieces()
        pygame.draw.rect(c, PANEL, (PANEL_X, BOARD_Y - 6, PANEL_W, BOARD_PX + 12), border_radius=10)
        x0, y, bw = PANEL_X + 24, BOARD_Y + 16, PANEL_W - 48
        buttons: list[Button] = []
        draw_text(c, self.fonts, "Fase de selección", (x0, y), 24, TEXT, True)
        y += 38
        dot = (250, 250, 248) if self.draft_color == WHITE else (30, 30, 30)
        pygame.draw.circle(c, dot, (x0 + 8, y + 11), 8)
        pygame.draw.circle(c, MUTED, (x0 + 8, y + 11), 8, 1)
        draw_text(c, self.fonts, f"{COLOR_NAME[self.draft_color]}: elige tu grupo evolutivo", (x0 + 24, y), 17, TEXT)
        y += 34
        for note in self.draft_notes:
            draw_text(c, self.fonts, note, (x0, y), 14, EVENT_LEVEL)
            y += 22
        y += 4
        for key, opt in DRAFT_OPTIONS.items():
            rect = pygame.Rect(x0, y, bw, 86)
            sel = key == self.draft_option
            hover = rect.collidepoint(mouse)
            pygame.draw.rect(c, CARD_HI if (hover or sel) else CARD, rect, border_radius=10)
            if sel:
                pygame.draw.rect(c, ACCENT, rect, 2, border_radius=10)
            c.blit(self.art.get(opt.kind, self.draft_color, 54), (rect.x + 6, rect.y + 14))
            draw_text(c, self.fonts, f"{key} · {opt.title}", (rect.x + 66, rect.y + 8), 17, TEXT, True)
            draw_text(c, self.fonts, f"sube con {'1 y 2' if opt.kind == PAWN else '1 y 3'} capturas",
                      (rect.right - 12, rect.y + 12), 12, MUTED, anchor="topright")
            ly = rect.y + 36
            for lvl in (2, 3):
                names = " + ".join(a.name for a in ABILITIES[(opt.kind, lvl)])
                pygame.draw.rect(c, LEVEL_COLOR[lvl], (rect.x + 66, ly + 2, 26, 16), border_radius=8)
                draw_text(c, self.fonts, f"N{lvl}", (rect.x + 79, ly + 10), 11, (255, 255, 255), True, "center")
                draw_text(c, self.fonts, names, (rect.x + 100, ly), 14, TEXT)
                ly += 22
            buttons.append(Button(rect, "", (lambda k=key: setattr(self, "draft_option", k))))
            y += 94
        valid = self.draft_option != "A" or len(self.draft_files) == 4
        if self.draft_option == "A":
            draw_text(c, self.fonts, f"Haz clic en los peones del tablero para elegir 4 ({len(self.draft_files)}/4).",
                      (x0, y + 2), 14, EVENT_LEVEL if not valid else MUTED)
        else:
            draw_text(c, self.fonts, "Las piezas marcadas en el tablero serán evolucionables.", (x0, y + 2), 14, MUTED)
        # Detalle de la opción elegida
        y += 28
        opt = DRAFT_OPTIONS[self.draft_option]
        for lvl in (2, 3):
            for a in ABILITIES[(opt.kind, lvl)]:
                for line in wrap_text(self.fonts, f"N{lvl} · {a.name}: {a.description}", 12, bw):
                    draw_text(c, self.fonts, line, (x0, y), 12, MUTED)
                    y += 16
        confirm = Button(pygame.Rect(x0, BOARD_Y + BOARD_PX - 60, bw, 52), "Confirmar y jugar  →",
                         self._confirm_draft, primary=True, enabled=valid)
        # Las tarjetas se dibujan a mano; solo se pinta el botón de confirmar.
        confirm.draw(c, self.fonts, mouse)
        return [confirm] + buttons

    # -- partida -----------------------------------------------------------------
    def _draw_game(self, mouse) -> list[Button]:
        c = self.canvas
        highlights: dict[int, tuple] = {}
        if self.board.history:
            last = self.board.history[-1].move
            highlights[last.frm] = HL_LAST
            highlights[last.to] = HL_LAST
        if self.selected is not None:
            highlights[self.selected] = HL_SELECTED
        self._draw_board(highlights)
        self._draw_check()
        self._draw_pieces()
        self._draw_hints()
        self._draw_flashes()
        self._draw_legend()
        buttons = self._draw_panel(mouse)
        if self.choice is not None:
            self._draw_choice(mouse)
        elif self.status.over and self.show_result and self.anim is None:
            buttons = self._draw_result(mouse) + buttons
        return buttons

    def _draw_panel(self, mouse) -> list[Button]:
        c = self.canvas
        pygame.draw.rect(c, PANEL, (PANEL_X, BOARD_Y - 6, PANEL_W, BOARD_PX + 12), border_radius=10)
        x0, bw = PANEL_X + 18, PANEL_W - 36
        y = BOARD_Y + 10
        mode = "Jugador vs Jugador" if self.ai is None else \
            f"vs IA {self.ai.difficulty.value} · {CONFIG[self.ai.difficulty].algorithm}"
        draw_text(c, self.fonts, "Ajedrez Evolutivo", (x0, y), 20, TEXT, True)
        draw_text(c, self.fonts, mode, (x0 + bw, y + 5), 13, MUTED, anchor="topright")
        y += 36

        # Estado
        card = pygame.Rect(x0, y, bw, 64)
        pygame.draw.rect(c, CARD, card, border_radius=10)
        side = self.board.side
        dot = (250, 250, 248) if side == WHITE else (30, 30, 30)
        pygame.draw.circle(c, dot, (card.x + 22, card.y + 22), 10)
        pygame.draw.circle(c, MUTED, (card.x + 22, card.y + 22), 10, 1)
        if self.status.over:
            msg = (f"{self.status.reason.capitalize()} · Ganan las {COLOR_NAME[self.status.winner]}"
                   if self.status.winner is not None else f"Tablas por {self.status.reason}")
            col = EVENT_LEVEL
        elif self.ai_thread is not None:
            dots = "." * (1 + int(time.perf_counter() * 3) % 3)
            msg, col = f"La IA está pensando{dots}", TEXT
        else:
            who = "tu turno" if (self.ai is not None and side != self.ai.color) else f"turno de las {COLOR_NAME[side]}"
            msg = who[0].upper() + who[1:]
            col = TEXT
            if self.board.in_check():
                msg += " · ¡Jaque!"
                col = (240, 110, 90)
        draw_text(c, self.fonts, msg, (card.x + 42, card.y + 12), 17, col, True)
        sub = self.ai_summary or f"Jugada {self.board.ply // 2 + 1}"
        draw_text(c, self.fonts, sub, (card.x + 42, card.y + 38), 12, MUTED)
        y += 74

        # Seguimiento de evolución
        draw_text(c, self.fonts, "EVOLUCIÓN", (x0, y), 12, MUTED, True)
        y += 20
        colw = (bw - 10) // 2
        for i, color in enumerate((WHITE, BLACK)):
            box = pygame.Rect(x0 + i * (colw + 10), y, colw, 142)
            pygame.draw.rect(c, CARD, box, border_radius=10)
            opt = self.board.drafts.get(color, ("?", ()))[0]
            title = f"{COLOR_NAME[color]} · {DRAFT_OPTIONS[opt].title}" if opt in DRAFT_OPTIONS else COLOR_NAME[color]
            draw_text(c, self.fonts, title, (box.x + 10, box.y + 8), 13, TEXT, True)
            ry = box.y + 32
            pieces = self.board.evolvable_pieces(color)
            if not pieces:
                draw_text(c, self.fonts, "Sin piezas evolutivas", (box.x + 10, ry), 12, FAINT)
            for sq, p in pieces[:4]:
                self._mini_piece(p.kind, p.color, 24, (box.x + 7, ry - 2))
                draw_text(c, self.fonts, sq_name(sq), (box.x + 34, ry + 2), 12, TEXT)
                pill = pygame.Rect(box.x + 60, ry + 2, 24, 16)
                pygame.draw.rect(c, LEVEL_COLOR[p.level], pill, border_radius=8)
                draw_text(c, self.fonts, f"N{p.level}", pill.center, 10, (255, 255, 255), True, "center")
                nxt = xp_for_next_level(p.kind, p.level)
                bar = pygame.Rect(box.x + 90, ry + 7, colw - 128, 6)
                pygame.draw.rect(c, (40, 39, 37), bar, border_radius=3)
                frac = 1.0 if nxt is None else p.xp / nxt
                pygame.draw.rect(c, LEVEL_COLOR[min(3, p.level + (0 if nxt is None else 1))],
                                 (bar.x, bar.y, int(bar.w * frac), bar.h), border_radius=3)
                if p.shield:
                    shield_icon(c, (box.right - 26, ry + 10), 10)
                if p.level >= 3 and p.kind in (KNIGHT, BISHOP, ROOK):
                    ready = p.ranged_ready(self.board.ply)
                    pygame.draw.circle(c, HINT_RANGED[:3] if ready else (90, 90, 90), (box.right - 11, ry + 10), 5)
                ry += 27
        y += 152

        # Inspector de la pieza seleccionada
        insp = pygame.Rect(x0, y, bw, 92)
        pygame.draw.rect(c, CARD, insp, border_radius=10)
        p = self.board.squares[self.selected] if self.selected is not None else None
        if p is None:
            draw_text(c, self.fonts, "Selecciona una pieza para ver sus habilidades.", (insp.x + 12, insp.y + 12), 13, FAINT)
            draw_text(c, self.fonts, "F: girar tablero · Esc: cancelar · Rueda: historial", (insp.x + 12, insp.y + 36), 12, FAINT)
        else:
            self._mini_piece(p.kind, p.color, 38, (insp.x + 8, insp.y + 8))
            head = f"{p.name} en {sq_name(self.selected)}"
            if p.evolvable:
                nxt = xp_for_next_level(p.kind, p.level)
                head += f" · Nivel {p.level}" + (f" · XP {p.xp}/{nxt}" if nxt else " (máx.)")
            draw_text(c, self.fonts, head, (insp.x + 54, insp.y + 10), 14, TEXT, True)
            ly = insp.y + 34
            if not p.evolvable:
                draw_text(c, self.fonts, "Pieza normal (no pertenece al grupo evolutivo).", (insp.x + 54, ly), 13, MUTED)
            else:
                lines = [(a.name, TEXT) for a in p.unlocked_abilities()]
                lines += [(f"N{l}: {a.name}", FAINT) for l, a in p.locked_abilities()]
                if not lines:
                    lines = [("Sin habilidades", FAINT)]
                text = "  ·  ".join(t for t, _ in lines)
                for i, line in enumerate(wrap_text(self.fonts, text, 13, bw - 66)[:3]):
                    draw_text(c, self.fonts, line, (insp.x + 54, ly), 13, MUTED if i else TEXT)
                    ly += 18
        y += 102

        # Historial
        draw_text(c, self.fonts, "HISTORIAL", (x0, y), 12, MUTED, True)
        y += 20
        hist = pygame.Rect(x0, y, bw, BOARD_Y + BOARD_PX - 62 - y)
        pygame.draw.rect(c, CARD, hist, border_radius=10)
        self._draw_history(hist)

        # Botones
        by = BOARD_Y + BOARD_PX - 50
        buttons: list[Button] = []
        labels: list[tuple[str, Callable[[], None]]] = [("Girar", lambda: setattr(self, "bottom_color", self.bottom_color ^ 1))]
        if self.mode == "pvp":
            labels.append((f"Auto-giro: {'Sí' if self.auto_rotate else 'No'}",
                           lambda: setattr(self, "auto_rotate", not self.auto_rotate)))
        labels += [("Deshacer", self._undo), ("Menú", self._to_menu)]
        gap = 8
        w = (bw - gap * (len(labels) - 1)) // len(labels)
        for i, (label, fn) in enumerate(labels):
            buttons.append(Button(pygame.Rect(x0 + i * (w + gap), by, w, 44), label, fn,
                                  enabled=not (label == "Deshacer" and (self.ai_thread or not self.board.history))))
        for b in buttons:
            b.draw(c, self.fonts, mouse)
        return buttons

    def _mini_piece(self, kind: str, color: int, size: int, pos: tuple[int, int]) -> None:
        """Miniatura sobre una casilla clara (legible en el panel oscuro)."""
        pygame.draw.rect(self.canvas, LIGHT_SQ, (pos[0], pos[1], size, size), border_radius=5)
        self.canvas.blit(self.art.get(kind, color, size), pos)

    def _draw_history(self, rect: pygame.Rect) -> None:
        c = self.canvas
        rows: list[tuple[str, str, str, tuple]] = []   # (número, blancas, negras) o evento
        hist = self.board.history
        i = 0
        while i < len(hist):
            num = f"{i // 2 + 1}."
            w = hist[i].text if hist[i].color == WHITE else "…"
            b = ""
            evs = list(hist[i].events)
            if hist[i].color == WHITE and i + 1 < len(hist):
                b = hist[i + 1].text
                evs += hist[i + 1].events
                i += 2
            elif hist[i].color == BLACK:
                b = hist[i].text
                i += 1
            else:
                i += 1
            rows.append(("move", num, w, b))
            for e in evs:
                rows.append(("event", e, "", ""))
        line_h = 21
        visible = (rect.h - 12) // line_h
        self.history_scroll = min(self.history_scroll, max(0, len(rows) - visible))
        start = max(0, len(rows) - visible - self.history_scroll)
        y = rect.y + 6
        clip = c.get_clip()
        c.set_clip(rect)
        for kind, a, b, d in rows[start:start + visible]:
            if kind == "move":
                draw_text(c, self.fonts, a, (rect.x + 10, y), 13, FAINT)
                draw_text(c, self.fonts, b, (rect.x + 46, y), 13, TEXT)
                draw_text(c, self.fonts, d, (rect.x + 46 + (rect.w - 56) // 2, y), 13, TEXT)
            else:
                col = EVENT_SHIELD if a.startswith("Escudo") else EVENT_LEVEL
                if a.startswith("Escudo"):
                    shield_icon(c, (rect.x + 54, y + 10), 9, EVENT_SHIELD)
                else:
                    pygame.draw.polygon(c, col, [(rect.x + 54, y + 4), (rect.x + 60, y + 14), (rect.x + 48, y + 14)])
                draw_text(c, self.fonts, a, (rect.x + 68, y + 1), 12, col)
            y += line_h
        c.set_clip(clip)
        if not rows:
            draw_text(c, self.fonts, "Aún no hay jugadas.", (rect.x + 12, rect.y + 10), 13, FAINT)

    # -- ventanas modales --------------------------------------------------------
    def _choice_layout(self, options: list[Move]) -> list[tuple[pygame.Rect, Move]]:
        w, h = 300, 46
        total = len(options) * (h + 8) + 60
        x = BOARD_X + (BOARD_PX - w) // 2
        y = BOARD_Y + (BOARD_PX - total) // 2 + 50
        return [(pygame.Rect(x, y + i * (h + 8), w, h), m) for i, m in enumerate(options)]

    def _draw_choice(self, mouse) -> None:
        c = self.canvas
        sq, options = self.choice
        alpha_rect(c, (0, 0, 0, 140), (BOARD_X, BOARD_Y, BOARD_PX, BOARD_PX))
        layout = self._choice_layout(options)
        top = layout[0][0].y - 50
        panel = pygame.Rect(layout[0][0].x - 20, top, layout[0][0].w + 40, len(options) * 54 + 66)
        pygame.draw.rect(c, PANEL, panel, border_radius=12)
        draw_text(c, self.fonts, f"¿Qué quieres hacer en {sq_name(sq)}?", (panel.centerx, top + 16), 17, TEXT, True, "midtop")
        for rect, m in layout:
            hover = rect.collidepoint(mouse)
            pygame.draw.rect(c, CARD_HI if hover else CARD, rect, border_radius=8)
            col = (HINT_RANGED[:3] if m.flag == RANGED else HINT_SHIELD[:3] if m.flag == SHIELD_BREAK
                   else HINT_ABILITY[:3] if m.ability else ACCENT)
            pygame.draw.rect(c, col, (rect.x, rect.y, 6, rect.h), border_radius=3)
            if m.promo:
                c.blit(self.art.get(m.promo, self.board.side, 40), (rect.x + 12, rect.y + 3))
            draw_text(c, self.fonts, self.move_label(self.board, m), (rect.x + 60 if m.promo else rect.x + 20, rect.centery),
                      15, TEXT, True, "midleft")

    def _draw_result(self, mouse) -> list[Button]:
        c = self.canvas
        alpha_rect(c, (0, 0, 0, 150), (BOARD_X, BOARD_Y, BOARD_PX, BOARD_PX))
        panel = pygame.Rect(BOARD_X + BOARD_PX // 2 - 190, BOARD_Y + BOARD_PX // 2 - 110, 380, 220)
        pygame.draw.rect(c, PANEL, panel, border_radius=14)
        st = self.status
        if st.winner is None:
            title = "Tablas"
        elif self.ai is not None:
            title = "¡Has ganado!" if st.winner != self.ai.color else "Ha ganado la IA"
        else:
            title = f"Ganan las {COLOR_NAME[st.winner]}"
        draw_text(c, self.fonts, title, (panel.centerx, panel.y + 28), 30, TEXT, True, "midtop")
        draw_text(c, self.fonts, st.reason.capitalize(), (panel.centerx, panel.y + 78), 16, MUTED, anchor="midtop")
        b1 = Button(pygame.Rect(panel.x + 24, panel.bottom - 72, 160, 48), "Nueva partida", self._to_menu, primary=True)
        b2 = Button(pygame.Rect(panel.right - 184, panel.bottom - 72, 160, 48), "Ver tablero",
                    lambda: setattr(self, "show_result", False))
        for b in (b1, b2):
            b.draw(c, self.fonts, mouse)
        return [b1, b2]


def _enable_dpi_awareness() -> None:
    """En Windows, evita que el sistema escale la ventana (texto borroso)."""
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
