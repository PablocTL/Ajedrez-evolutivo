"""
ai.py — Inteligencia artificial del Ajedrez Evolutivo.

Solo se usan técnicas del temario de la asignatura:

* FÁCIL   → Algoritmo VORAZ (greedy): mira 1 semijugada y elige la de mejor
            heurística inmediata (con algo de ruido para cometer errores).
* MEDIO   → BACKTRACKING sobre el árbol de estados: recorrido en profundidad
            (recursión) con avanzar (`make`) / retroceder (`unmake`), explorando
            TODAS las ramas hasta profundidad 2 (mi jugada + respuesta rival).
* DIFÍCIL → RAMIFICACIÓN Y PODA (Branch and Bound) hasta profundidad 3:
            mantiene dos COTAS ([cota_inferior, cota_superior]) y descarta las
            ramas que ya no pueden mejorar la mejor solución conocida. Las ramas
            se abren en orden "más prometedora primero" usando un HEAP (heapq),
            igual que el best-first de la diapositiva de B&B: así la buena
            solución aparece pronto y se poda más.

Particularidad del ajedrez: el árbol tiene DOS decisores que se alternan. En
los nodos de la IA se toma el máximo de la heurística; en los del rival, el
mínimo (se supone que el rival también elige su mejor opción). Con esa regla,
las cotas de B&B funcionan en ambos sentidos: la inferior la impone la IA y la
superior el rival.
"""
from __future__ import annotations

import heapq
import random
import time
from dataclasses import dataclass, field
from enum import Enum

from board import RANGED, SHIELD_BREAK, Board, Move
from pieces import (
    BISHOP, BLACK, KING, KNIGHT, PAWN, PIECE_VALUES, QUEEN, ROOK, WHITE, Piece,
)

MATE_SCORE = 100_000
INF = float("inf")


class Difficulty(Enum):
    EASY = "Fácil"
    MEDIUM = "Medio"
    HARD = "Difícil"


@dataclass(frozen=True)
class DifficultyConfig:
    algorithm: str      # nombre que se muestra en la interfaz
    depth: int          # profundidad del árbol (semijugadas)
    noise: float        # ruido aleatorio sobre la heurística (centipeones)
    time_budget: float = 8.0   # segundos; red de seguridad para ordenadores lentos


CONFIG: dict[Difficulty, DifficultyConfig] = {
    Difficulty.EASY: DifficultyConfig("Voraz", 1, 60.0),
    Difficulty.MEDIUM: DifficultyConfig("Backtracking", 2, 6.0),
    Difficulty.HARD: DifficultyConfig("Ramificación y poda", 4, 0.0),
}
ENDGAME_PIECES = 10     # con ≤ 10 piezas, B&B baja un nivel más (árbol más estrecho)

# ---------------------------------------------------------------------------
# Heurística de evaluación
# ---------------------------------------------------------------------------
# Tablas de posición (centipeones) desde el punto de vista de las blancas.
# Se escriben con la fila 8 arriba (como se ve el tablero) y se invierten.
_PST_RAW = {
    PAWN: [
        0, 0, 0, 0, 0, 0, 0, 0,
        50, 50, 50, 50, 50, 50, 50, 50,
        10, 10, 20, 30, 30, 20, 10, 10,
        5, 5, 10, 25, 25, 10, 5, 5,
        0, 0, 0, 20, 20, 0, 0, 0,
        5, -5, -10, 0, 0, -10, -5, 5,
        5, 10, 10, -20, -20, 10, 10, 5,
        0, 0, 0, 0, 0, 0, 0, 0],
    KNIGHT: [
        -50, -40, -30, -30, -30, -30, -40, -50,
        -40, -20, 0, 0, 0, 0, -20, -40,
        -30, 0, 10, 15, 15, 10, 0, -30,
        -30, 5, 15, 20, 20, 15, 5, -30,
        -30, 0, 15, 20, 20, 15, 0, -30,
        -30, 5, 10, 15, 15, 10, 5, -30,
        -40, -20, 0, 5, 5, 0, -20, -40,
        -50, -40, -30, -30, -30, -30, -40, -50],
    BISHOP: [
        -20, -10, -10, -10, -10, -10, -10, -20,
        -10, 0, 0, 0, 0, 0, 0, -10,
        -10, 0, 5, 10, 10, 5, 0, -10,
        -10, 5, 5, 10, 10, 5, 5, -10,
        -10, 0, 10, 10, 10, 10, 0, -10,
        -10, 10, 10, 10, 10, 10, 10, -10,
        -10, 5, 0, 0, 0, 0, 5, -10,
        -20, -10, -10, -10, -10, -10, -10, -20],
    ROOK: [
        0, 0, 0, 0, 0, 0, 0, 0,
        5, 10, 10, 10, 10, 10, 10, 5,
        -5, 0, 0, 0, 0, 0, 0, -5,
        -5, 0, 0, 0, 0, 0, 0, -5,
        -5, 0, 0, 0, 0, 0, 0, -5,
        -5, 0, 0, 0, 0, 0, 0, -5,
        -5, 0, 0, 0, 0, 0, 0, -5,
        0, 0, 0, 5, 5, 0, 0, 0],
    QUEEN: [
        -20, -10, -10, -5, -5, -10, -10, -20,
        -10, 0, 0, 0, 0, 0, 0, -10,
        -10, 0, 5, 5, 5, 5, 0, -10,
        -5, 0, 5, 5, 5, 5, 0, -5,
        0, 0, 5, 5, 5, 5, 0, -5,
        -10, 5, 5, 5, 5, 5, 0, -10,
        -10, 0, 5, 0, 0, 0, 0, -10,
        -20, -10, -10, -5, -5, -10, -10, -20],
    KING: [
        -30, -40, -40, -50, -50, -40, -40, -30,
        -30, -40, -40, -50, -50, -40, -40, -30,
        -30, -40, -40, -50, -50, -40, -40, -30,
        -30, -40, -40, -50, -50, -40, -40, -30,
        -20, -30, -30, -40, -40, -30, -30, -20,
        -10, -20, -20, -20, -20, -20, -20, -10,
        20, 20, 0, 0, 0, 0, 20, 20,
        20, 30, 10, 0, 0, 10, 30, 20],
}
PST: dict[str, list[int]] = {
    k: [v for row in range(7, -1, -1) for v in raw[row * 8:(row + 1) * 8]]
    for k, raw in _PST_RAW.items()
}

# Valor de la evolución: lo bastante alto como para que la IA busque capturas
# con sus piezas evolucionables, pero muy por debajo de una pieza (el mate y el
# material siguen mandando).
LEVEL_BONUS: dict[str, tuple[int, int, int]] = {
    PAWN: (0, 35, 90), KNIGHT: (0, 45, 120), BISHOP: (0, 45, 120), ROOK: (0, 60, 140),
}
EVOLVABLE_BASE = 15      # una pieza evolucionable vale algo más que una normal
XP_PROGRESS = 20         # por cada captura acumulada hacia el siguiente nivel
SHIELD_BONUS = 45
RANGED_READY_BONUS = 15
BISHOP_PAIR = 30


def evolution_bonus(p: Piece, ply: int) -> int:
    """Progreso de evolución de una pieza (centipeones)."""
    bonus = EVOLVABLE_BASE + LEVEL_BONUS[p.kind][p.level - 1]
    if p.level < 3:
        bonus += XP_PROGRESS * p.xp
    if p.shield:
        bonus += SHIELD_BONUS
    if p.ranged_ready(ply):
        bonus += RANGED_READY_BONUS
    return bonus


def evaluate(board: Board) -> int:
    """Heurística estática desde el punto de vista de las BLANCAS. O(64)."""
    score = 0
    bishops = [0, 0]
    ply = board.ply
    for sq, p in enumerate(board.squares):
        if p is None:
            continue
        kind = p.kind
        idx = sq if p.color == WHITE else sq ^ 56     # espejo vertical para negras
        v = PIECE_VALUES[kind] + PST[kind][idx]
        if p.evolvable:
            v += evolution_bonus(p, ply)
        if kind == BISHOP:
            bishops[p.color] += 1
        score += v if p.color == WHITE else -v
    if bishops[WHITE] >= 2:
        score += BISHOP_PAIR
    if bishops[BLACK] >= 2:
        score -= BISHOP_PAIR
    return score


# ---------------------------------------------------------------------------
# Ordenación voraz de ramas (MVV-LVA + bonificaciones de evolución)
# ---------------------------------------------------------------------------
def order_score(board: Board, m: Move) -> int:
    """Lo prometedora que parece una rama ANTES de explorarla (criterio voraz)."""
    s = board.squares
    p = s[m.frm]
    if m.flag == RANGED:                      # captura sin riesgo: la pieza no se mueve
        return 10 * PIECE_VALUES[s[m.to].kind] + 150
    if m.flag == SHIELD_BREAK:
        return 60
    score = 0
    cap = board.capture_square(m)
    if cap is not None:
        victim = s[cap]
        # Most Valuable Victim - Least Valuable Attacker
        score += 10 * PIECE_VALUES[victim.kind] - PIECE_VALUES[p.kind] // 10 + 100
        if p.evolvable:
            score += 60                       # además da experiencia
    if m.promo:
        score += PIECE_VALUES[m.promo]
    if m.ability:
        score += 5
    return score


def ordered_moves(board: Board, moves: list[Move]):
    """Devuelve las ramas de la más a la menos prometedora usando un HEAP.

    heapify es O(b) y cada extracción O(log b): en total O(b log b), que es
    HeapSort. heapq es de mínimos, así que se apila la puntuación negada.
    """
    heap = [(-order_score(board, m), i, m) for i, m in enumerate(moves)]
    heapq.heapify(heap)
    while heap:
        yield heapq.heappop(heap)[2]


# ---------------------------------------------------------------------------
# Jugador IA
# ---------------------------------------------------------------------------
@dataclass
class SearchStats:
    algorithm: str = ""
    depth: int = 0
    nodes: int = 0          # nodos del árbol visitados
    prunings: int = 0       # ramas descartadas por cota (solo B&B)
    elapsed: float = 0.0
    best_score: float = 0.0
    candidates: int = 0

    def summary(self) -> str:
        s = f"{self.algorithm} · prof. {self.depth} · {self.nodes:,} nodos".replace(",", ".")
        if self.prunings:
            s += f" · {self.prunings:,} podas".replace(",", ".")
        return s + f" · {self.elapsed:.2f} s"


@dataclass
class AIPlayer:
    difficulty: Difficulty
    color: int
    seed: int | None = None
    stats: SearchStats = field(default_factory=SearchStats)

    def __post_init__(self) -> None:
        self.rng = random.Random(self.seed)
        self.config = CONFIG[self.difficulty]

    # -- draft ----------------------------------------------------------------
    def choose_draft(self) -> tuple[str, tuple[int, ...]]:
        """Elige el grupo evolutivo. Devuelve (opción, columnas de peones)."""
        center_pawns = (2, 3, 4, 5)           # columnas c, d, e, f
        if self.difficulty == Difficulty.EASY:
            option = self.rng.choice("ABCD")
        elif self.difficulty == Difficulty.MEDIUM:
            option = "A"                      # los peones suben rápido (umbral 1/2)
        else:
            option = "B"                      # los caballos capturan pronto y su Coz es muy útil
        return option, center_pawns if option == "A" else ()

    # -- utilidades -----------------------------------------------------------
    def _score(self, board: Board) -> float:
        """Heurística desde el punto de vista de la IA."""
        v = evaluate(board)
        return v if self.color == WHITE else -v

    def _terminal_score(self, board: Board, depth_left: int) -> float:
        """Valor de un nodo sin jugadas: mate (antes = mejor) o ahogado (0)."""
        if board.in_check():
            mate = MATE_SCORE + depth_left
            return -mate if board.side == self.color else mate
        return 0.0

    # -- punto de entrada ----------------------------------------------------
    def choose_move(self, board: Board) -> Move | None:
        """Calcula la jugada sobre una COPIA del tablero (no toca el original)."""
        b = board.copy()
        self.stats = SearchStats(self.config.algorithm, self.config.depth)
        start = time.perf_counter()
        if self.difficulty == Difficulty.EASY:
            move = self._greedy(b)
        elif self.difficulty == Difficulty.MEDIUM:
            move = self._backtracking_root(b)
        else:
            move = self._branch_and_bound_root(b)
        self.stats.elapsed = time.perf_counter() - start
        return move

    # =======================================================================
    # FÁCIL — Algoritmo voraz
    # =======================================================================
    def _greedy(self, b: Board) -> Move | None:
        """Para cada jugada legal: aplicarla, medir la heurística, deshacerla.

        Elige el óptimo LOCAL (no mira la respuesta del rival).
        Tiempo O(b · c) con b = jugadas legales y c = coste de evaluar
        (generar las jugadas del rival para detectar mate); espacio O(b).
        """
        best_move, best_val = None, -INF
        moves = b.legal_moves()
        self.stats.candidates = len(moves)
        for m in moves:
            b.make(m)
            self.stats.nodes += 1
            if not b.legal_moves():                       # ¿mate o ahogado inmediato?
                val = self._terminal_score(b, 0)
            else:
                val = self._score(b)
            b.unmake()
            val += self.rng.uniform(-self.config.noise, self.config.noise)
            if val > best_val:
                best_move, best_val = m, val
        self.stats.best_score = best_val
        return best_move

    # =======================================================================
    # MEDIO — Backtracking exhaustivo con profundidad limitada
    # =======================================================================
    def _backtracking_root(self, b: Board) -> Move | None:
        best_move, best_val = None, -INF
        moves = b.legal_moves()
        self.stats.candidates = len(moves)
        for m in moves:
            b.make(m)                                       # avanzar
            val = self._backtracking(b, self.config.depth - 1, ai_turn=False)
            b.unmake()                                      # retroceder
            val += self.rng.uniform(-self.config.noise, self.config.noise)
            if val > best_val:
                best_move, best_val = m, val
        self.stats.best_score = best_val
        return best_move

    def _backtracking(self, b: Board, depth: int, ai_turn: bool) -> float:
        """Recorrido en profundidad del árbol de decisiones.

        * Cada nodo es una solución parcial (una posición tras k jugadas).
        * Poda por FACTIBILIDAD: solo se generan ramas legales.
        * Al llegar a la profundidad máxima se evalúa la hoja con la heurística.
        Tiempo O(b^d); espacio O(d) de pila de recursión + O(b·d) de listas.
        """
        self.stats.nodes += 1
        if depth == 0:
            return self._score(b)
        moves = b.legal_moves()
        if not moves:
            return self._terminal_score(b, depth)
        best = -INF if ai_turn else INF
        for m in moves:
            b.make(m)
            val = self._backtracking(b, depth - 1, not ai_turn)
            b.unmake()
            best = max(best, val) if ai_turn else min(best, val)
        return best

    # =======================================================================
    # DIFÍCIL — Ramificación y poda (Branch and Bound)
    # =======================================================================
    def _branch_and_bound_root(self, b: Board) -> Move | None:
        depth = self.config.depth
        # Ajuste de profundidad: con poco material el árbol es más estrecho,
        # así que se puede bajar un nivel más en el mismo tiempo.
        if sum(1 for p in b.squares if p is not None) <= ENDGAME_PIECES:
            depth += 1
            self.stats.depth = depth
        best_move, cota_inf = None, -INF
        moves = b.legal_moves()
        self.stats.candidates = len(moves)
        deadline = time.perf_counter() + self.config.time_budget
        for m in ordered_moves(b, moves):
            # Red de seguridad: si se agota el tiempo, se devuelve la mejor rama
            # encontrada hasta ahora (las más prometedoras ya se han explorado).
            if best_move is not None and time.perf_counter() > deadline:
                break
            b.make(m)
            val = self._branch_and_bound(b, depth - 1, cota_inf, INF, ai_turn=False)
            b.unmake()
            if val > cota_inf or best_move is None:
                best_move, cota_inf = m, val
        self.stats.best_score = cota_inf
        return best_move

    def _branch_and_bound(self, b: Board, depth: int, cota_inf: float,
                          cota_sup: float, ai_turn: bool) -> float:
        """Exploración con cotas.

        cota_inf: lo mínimo que la IA ya tiene garantizado en otra rama.
        cota_sup: lo máximo que el rival ya le permite en otra rama.
        Si en un nodo cota_inf >= cota_sup, ninguna rama restante puede cambiar
        la decisión de los antepasados → se PODA (no se exploran).

        Peor caso O(b^d) (igual que backtracking); con ramas bien ordenadas el
        coste efectivo se acerca a O(b^(d/2)). Espacio O(b·d).
        """
        self.stats.nodes += 1
        if depth == 0:
            return self._score(b)
        mover = b.side
        any_legal = False
        if ai_turn:
            best = -INF
            for m in ordered_moves(b, b.pseudo_legal_moves()):
                b.make(m)
                if b.in_check(mover):                 # poda por factibilidad
                    b.unmake()
                    continue
                any_legal = True
                val = self._branch_and_bound(b, depth - 1, cota_inf, cota_sup, False)
                b.unmake()
                if val > best:
                    best = val
                if best > cota_inf:
                    cota_inf = best
                if cota_inf >= cota_sup:              # poda por cota
                    self.stats.prunings += 1
                    break
        else:
            best = INF
            for m in ordered_moves(b, b.pseudo_legal_moves()):
                b.make(m)
                if b.in_check(mover):
                    b.unmake()
                    continue
                any_legal = True
                val = self._branch_and_bound(b, depth - 1, cota_inf, cota_sup, True)
                b.unmake()
                if val < best:
                    best = val
                if best < cota_sup:
                    cota_sup = best
                if cota_inf >= cota_sup:
                    self.stats.prunings += 1
                    break
        if not any_legal:
            return self._terminal_score(b, depth)
        return best
