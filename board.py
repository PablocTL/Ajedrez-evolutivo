"""
board.py — Tablero, reglas y generación de movimientos del Ajedrez Evolutivo.

Representación
--------------
* El tablero es un ARRAY de 64 posiciones (lista de Python), índice
  ``casilla = fila * 8 + columna`` (a1 = 0, h1 = 7, a8 = 56, h8 = 63).
  Acceso a una casilla: O(1). Espacio: O(64) = O(1).
* El tablero se interpreta como un GRAFO implícito: cada casilla es un nodo y
  los movimientos posibles de una pieza son aristas. Las listas de adyacencia
  (saltos de caballo, rey y "rayos" de las piezas de largo alcance) se
  precalculan una sola vez al importar el módulo.
* Cada jugada se aplica con ``make`` y se revierte con ``unmake`` usando una
  PILA de deshacer (LIFO). Es exactamente el mecanismo "avanzar / retroceder"
  del Backtracking: la IA explora el árbol de estados sin copiar el tablero.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, NamedTuple

from pieces import (
    ABILITY_CHARGE, ABILITY_GALLOP, ABILITY_SHADOW, ABILITY_SIDESTEP,
    BISHOP, BLACK, COLOR_NAME, DRAFT_OPTIONS, KING, KNIGHT, PAWN, QUEEN,
    RANGED_ABILITY, RANGED_COOLDOWN_PLIES, RANGED_TARGETS, ROOK,
    SPANISH_LETTER, WHITE, Piece, PieceSnapshot,
)

# ---------------------------------------------------------------------------
# Utilidades de coordenadas
# ---------------------------------------------------------------------------
FILES = "abcdefgh"


def sq_name(sq: int) -> str:
    return f"{FILES[sq & 7]}{(sq >> 3) + 1}"


def parse_sq(name: str) -> int:
    return (int(name[1]) - 1) * 8 + FILES.index(name[0])


def _on_board(f: int, r: int) -> bool:
    return 0 <= f < 8 and 0 <= r < 8


# ---------------------------------------------------------------------------
# Listas de adyacencia precalculadas (grafo implícito del tablero)
# ---------------------------------------------------------------------------
ORTHO_DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))
DIAG_DIRS = ((1, 1), (1, -1), (-1, 1), (-1, -1))
KNIGHT_DELTAS = ((1, 2), (2, 1), (2, -1), (1, -2), (-1, -2), (-2, -1), (-2, 1), (-1, 2))
GALLOP_DELTAS = ((2, 2), (2, -2), (-2, 2), (-2, -2))


def _leaps(deltas: Iterable[tuple[int, int]]) -> list[tuple[int, ...]]:
    table = []
    for sq in range(64):
        f, r = sq & 7, sq >> 3
        table.append(tuple((r + dr) * 8 + f + df for df, dr in deltas if _on_board(f + df, r + dr)))
    return table


def _rays(dirs: Iterable[tuple[int, int]]) -> list[tuple[tuple[int, ...], ...]]:
    table = []
    for sq in range(64):
        f, r = sq & 7, sq >> 3
        per_dir = []
        for df, dr in dirs:
            ray, nf, nr = [], f + df, r + dr
            while _on_board(nf, nr):
                ray.append(nr * 8 + nf)
                nf += df
                nr += dr
            per_dir.append(tuple(ray))
        table.append(tuple(per_dir))
    return table


KNIGHT_T = _leaps(KNIGHT_DELTAS)
KING_T = _leaps(ORTHO_DIRS + DIAG_DIRS)
GALLOP_T = _leaps(GALLOP_DELTAS)
ORTHO_STEP_T = _leaps(ORTHO_DIRS)
ORTHO_RAYS = _rays(ORTHO_DIRS)
DIAG_RAYS = _rays(DIAG_DIRS)

# Casillas que ataca un peón de cada color, y desde dónde se ataca una casilla.
PAWN_CAPTURES = [_leaps(((-1, 1), (1, 1))), _leaps(((-1, -1), (1, -1)))]
PAWN_ATTACKERS = [_leaps(((-1, -1), (1, -1))), _leaps(((-1, 1), (1, 1)))]

# Derechos de enroque como bits: blancas corto/largo, negras corto/largo.
WK, WQ, BK, BQ = 1, 2, 4, 8
CASTLE_MASK = [15] * 64
CASTLE_MASK[4] &= ~(WK | WQ)
CASTLE_MASK[0] &= ~WQ
CASTLE_MASK[7] &= ~WK
CASTLE_MASK[60] &= ~(BK | BQ)
CASTLE_MASK[56] &= ~BQ
CASTLE_MASK[63] &= ~BK

# ---------------------------------------------------------------------------
# Movimientos
# ---------------------------------------------------------------------------
NORMAL, DOUBLE, EN_PASSANT, CASTLE_K, CASTLE_Q, PROMOTION = 0, 1, 2, 3, 4, 5
ABILITY_STEP = 6    # movimiento especial sin captura (paso lateral, galope, paso de sombra)
RANGED = 7          # captura a distancia SIN moverse (coz, rayo, cañonazo)
SHIELD_BREAK = 8    # el ataque choca contra un escudo: lo rompe y el atacante no se mueve

# Flags en los que la pieza NO cambia de casilla.
STATIONARY_FLAGS = frozenset({RANGED, SHIELD_BREAK})


@dataclass(frozen=True, slots=True)
class Move:
    """Una jugada. Inmutable y hashable (puede usarse en conjuntos/diccionarios)."""
    frm: int
    to: int
    flag: int = NORMAL
    promo: str | None = None
    ability: str | None = None

    @property
    def is_special(self) -> bool:
        """¿Es una habilidad de evolución? (la UI las ilumina de otro color)."""
        return self.ability is not None

    def __str__(self) -> str:
        extra = f"={self.promo}" if self.promo else ""
        tag = f" [{self.ability}]" if self.ability else ""
        return f"{sq_name(self.frm)}{sq_name(self.to)}{extra}{tag}"


class MoveRecord(NamedTuple):
    """Entrada del historial de la partida (para la interfaz)."""
    move: Move
    color: int
    text: str
    events: tuple[str, ...]


class GameStatus(NamedTuple):
    over: bool
    reason: str          # "" | "jaque mate" | "ahogado" | "triple repetición" | ...
    winner: int | None   # WHITE / BLACK / None (tablas)


# Registro de la pila de deshacer.
@dataclass(slots=True)
class _Undo:
    move: Move
    mover_snap: PieceSnapshot
    captured: Piece | None
    captured_sq: int
    castling: int
    ep: int | None
    halfmove: int
    target_shield: bool = False


# ---------------------------------------------------------------------------
# El tablero
# ---------------------------------------------------------------------------
class Board:
    """Estado completo de una partida de Ajedrez Evolutivo."""

    def __init__(self, empty: bool = False) -> None:
        self.squares: list[Piece | None] = [None] * 64
        self.side: int = WHITE
        self.castling: int = WK | WQ | BK | BQ
        self.ep: int | None = None          # casilla de captura al paso
        self.halfmove: int = 0              # regla de las 50 jugadas
        self.ply: int = 0                   # semijugadas desde el inicio
        self.king_sq: list[int] = [4, 60]
        self.drafts: dict[int, tuple[str, tuple[int, ...]]] = {}
        self._undo: list[_Undo] = []        # PILA de deshacer (backtracking)
        self.history: list[MoveRecord] = []
        self.repetitions: dict[tuple, int] = {}   # TABLA HASH posición -> veces
        self._next_uid = 0
        if empty:
            self.castling = 0
        else:
            self._setup_initial()
            self.repetitions[self.position_key()] = 1

    # -- construcción -------------------------------------------------------
    def _new_piece(self, kind: str, color: int) -> Piece:
        self._next_uid += 1
        return Piece(kind, color, self._next_uid)

    def place(self, kind: str, color: int, square: str, **attrs) -> Piece:
        """Coloca una pieza (útil para tests y posiciones de ejemplo)."""
        p = self._new_piece(kind, color)
        for k, v in attrs.items():
            setattr(p, k, v)
        sq = parse_sq(square)
        self.squares[sq] = p
        if kind == KING:
            self.king_sq[color] = sq
        return p

    def _setup_initial(self) -> None:
        back = (ROOK, KNIGHT, BISHOP, QUEEN, KING, BISHOP, KNIGHT, ROOK)
        for f, kind in enumerate(back):
            self.squares[f] = self._new_piece(kind, WHITE)
            self.squares[56 + f] = self._new_piece(kind, BLACK)
            self.squares[8 + f] = self._new_piece(PAWN, WHITE)
            self.squares[48 + f] = self._new_piece(PAWN, BLACK)

    @classmethod
    def from_fen(cls, fen: str) -> "Board":
        """Carga una posición FEN estándar (sin piezas evolucionadas). Para tests."""
        b = cls(empty=True)
        parts = fen.split()
        placement, side = parts[0], parts[1]
        letters = {"p": PAWN, "n": KNIGHT, "b": BISHOP, "r": ROOK, "q": QUEEN, "k": KING}
        for row_idx, row in enumerate(placement.split("/")):
            rank, f = 7 - row_idx, 0
            for ch in row:
                if ch.isdigit():
                    f += int(ch)
                    continue
                color = WHITE if ch.isupper() else BLACK
                b.place(letters[ch.lower()], color, f"{FILES[f]}{rank + 1}")
                f += 1
        b.side = WHITE if side == "w" else BLACK
        rights = parts[2] if len(parts) > 2 else "-"
        b.castling = sum(bit for ch, bit in (("K", WK), ("Q", WQ), ("k", BK), ("q", BQ)) if ch in rights)
        if len(parts) > 3 and parts[3] != "-":
            b.ep = parse_sq(parts[3])
        b.repetitions = {b.position_key(): 1}
        return b

    def apply_draft(self, color: int, option: str, pawn_files: Iterable[int] = ()) -> None:
        """Marca como evolucionables las piezas del grupo elegido en el draft."""
        opt = DRAFT_OPTIONS[option]
        files = tuple(sorted(pawn_files))
        if opt.kind == PAWN and len(files) != 4:
            raise ValueError("La opción A exige elegir exactamente 4 peones")
        for sq, p in enumerate(self.squares):
            if p is None or p.color != color or p.kind != opt.kind:
                continue
            if opt.kind == PAWN and (sq & 7) not in files:
                continue
            p.evolvable = True
        self.drafts[color] = (option, files)
        self.repetitions = {self.position_key(): 1}

    def copy(self) -> "Board":
        """Copia independiente (la IA busca sobre una copia en otro hilo)."""
        b = Board(empty=True)
        b.squares = [p.copy() if p else None for p in self.squares]
        b.side, b.castling, b.ep = self.side, self.castling, self.ep
        b.halfmove, b.ply = self.halfmove, self.ply
        b.king_sq = list(self.king_sq)
        b.drafts = dict(self.drafts)
        b._next_uid = self._next_uid
        return b

    # -- consultas ----------------------------------------------------------
    def piece_at(self, sq: int) -> Piece | None:
        return self.squares[sq]

    def is_attacked(self, sq: int, by: int) -> bool:
        """¿Ataca el color `by` la casilla `sq`? (solo ataques de ajedrez clásico).

        Recorre las listas de adyacencia "al revés" desde la casilla: como
        mucho 8 rayos de longitud ≤ 7 → O(1) acotado (≤ 27 + 8 + 8 + 2 casillas).
        Las habilidades a distancia nunca pueden apuntar al rey, por eso no
        intervienen en el jaque.
        """
        s = self.squares
        for t in PAWN_ATTACKERS[by][sq]:
            p = s[t]
            if p is not None and p.color == by and p.kind == PAWN:
                return True
        for t in KNIGHT_T[sq]:
            p = s[t]
            if p is not None and p.color == by and p.kind == KNIGHT:
                return True
        for t in KING_T[sq]:
            p = s[t]
            if p is not None and p.color == by and p.kind == KING:
                return True
        for ray in ORTHO_RAYS[sq]:
            for t in ray:
                p = s[t]
                if p is not None:
                    if p.color == by and (p.kind == ROOK or p.kind == QUEEN):
                        return True
                    break
        for ray in DIAG_RAYS[sq]:
            for t in ray:
                p = s[t]
                if p is not None:
                    if p.color == by and (p.kind == BISHOP or p.kind == QUEEN):
                        return True
                    break
        return False

    def in_check(self, color: int | None = None) -> bool:
        color = self.side if color is None else color
        return self.is_attacked(self.king_sq[color], color ^ 1)

    # -- generación de movimientos -----------------------------------------
    def pseudo_legal_moves(self) -> list[Move]:
        """Todas las jugadas del bando al turno SIN comprobar si dejan al rey en jaque.

        Coste: O(n·k) con n = piezas propias (≤ 16) y k = destinos por pieza
        (≤ 27): constante acotada en un tablero 8×8; en la práctica b ≈ 35.
        """
        side, s = self.side, self.squares
        moves: list[Move] = []
        add = moves.append

        def capture(frm: int, to: int, target: Piece, flag: int = NORMAL) -> None:
            add(Move(frm, to, SHIELD_BREAK) if target.shield else Move(frm, to, flag))

        for sq in range(64):
            p = s[sq]
            if p is None or p.color != side:
                continue
            kind = p.kind
            evolved = p.evolvable and p.level >= 2

            if kind == PAWN:
                self._pawn_moves(sq, p, moves)
            elif kind == KNIGHT:
                for t in KNIGHT_T[sq]:
                    q = s[t]
                    if q is None:
                        add(Move(sq, t))
                    elif q.color != side:
                        capture(sq, t, q)
                if evolved:
                    for t in GALLOP_T[sq]:
                        if s[t] is None:
                            add(Move(sq, t, ABILITY_STEP, ability=ABILITY_GALLOP))
                    if p.ranged_ready(self.ply):
                        for t in KNIGHT_T[sq]:
                            self._ranged(sq, t, p, moves)
            elif kind == KING:
                for t in KING_T[sq]:
                    q = s[t]
                    if q is None:
                        add(Move(sq, t))
                    elif q.color != side:
                        capture(sq, t, q)
                self._castling_moves(sq, moves)
            else:
                ortho = kind == ROOK or kind == QUEEN
                diag = kind == BISHOP or kind == QUEEN
                rays = (ORTHO_RAYS[sq] if ortho else ()) + (DIAG_RAYS[sq] if diag else ())
                for ray in rays:
                    for t in ray:
                        q = s[t]
                        if q is None:
                            add(Move(sq, t))
                        else:
                            if q.color != side:
                                capture(sq, t, q)
                            break
                if evolved and kind == BISHOP:
                    for t in ORTHO_STEP_T[sq]:
                        if s[t] is None:
                            add(Move(sq, t, ABILITY_STEP, ability=ABILITY_SHADOW))
                if p.ranged_ready(self.ply):
                    for ray in (DIAG_RAYS[sq] if kind == BISHOP else ORTHO_RAYS[sq]):
                        for t in ray[:2]:              # distancia ≤ 2
                            if s[t] is not None:
                                self._ranged(sq, t, p, moves)
                                break
        return moves

    def _ranged(self, frm: int, to: int, p: Piece, moves: list[Move]) -> None:
        q = self.squares[to]
        if q is None or q.color == p.color or q.kind not in RANGED_TARGETS[p.kind]:
            return
        name = RANGED_ABILITY[p.kind]
        moves.append(Move(frm, to, SHIELD_BREAK if q.shield else RANGED, ability=name))

    def _pawn_moves(self, sq: int, p: Piece, moves: list[Move]) -> None:
        s, side, add = self.squares, p.color, moves.append
        step = 8 if side == WHITE else -8
        start_rank, promo_rank = (1, 7) if side == WHITE else (6, 0)
        rank = sq >> 3
        one = sq + step
        if s[one] is None:
            if one >> 3 == promo_rank:
                for pr in (QUEEN, ROOK, BISHOP, KNIGHT):
                    add(Move(sq, one, PROMOTION, pr))
            else:
                add(Move(sq, one))
                two = one + step
                if 0 <= two < 64 and s[two] is None:
                    if rank == start_rank:
                        add(Move(sq, two, DOUBLE))
                    elif p.evolvable and p.level >= 3 and two >> 3 != promo_rank:
                        add(Move(sq, two, DOUBLE, ability=ABILITY_CHARGE))
        for t in PAWN_CAPTURES[side][sq]:
            q = s[t]
            if q is not None and q.color != side:
                if q.shield:
                    add(Move(sq, t, SHIELD_BREAK))
                elif t >> 3 == promo_rank:
                    for pr in (QUEEN, ROOK, BISHOP, KNIGHT):
                        add(Move(sq, t, PROMOTION, pr))
                else:
                    add(Move(sq, t))
            elif t == self.ep:
                victim_sq = t - step
                victim = s[victim_sq]
                if victim is not None and victim.shield:
                    add(Move(sq, victim_sq, SHIELD_BREAK))
                else:
                    add(Move(sq, t, EN_PASSANT))
        if p.evolvable and p.level >= 2:               # Paso lateral
            f = sq & 7
            for df in (-1, 1):
                if 0 <= f + df < 8 and s[sq + df] is None:
                    add(Move(sq, sq + df, ABILITY_STEP, ability=ABILITY_SIDESTEP))

    def _castling_moves(self, king_sq: int, moves: list[Move]) -> None:
        side, s = self.side, self.squares
        base = 0 if side == WHITE else 56
        if king_sq != base + 4:
            return
        k_right, q_right = (WK, WQ) if side == WHITE else (BK, BQ)
        enemy = side ^ 1
        if not self.castling & (k_right | q_right) or self.is_attacked(king_sq, enemy):
            return
        rook_k, rook_q = s[base + 7], s[base]
        if (self.castling & k_right and rook_k is not None and rook_k.kind == ROOK
                and rook_k.color == side and s[base + 5] is None and s[base + 6] is None
                and not self.is_attacked(base + 5, enemy) and not self.is_attacked(base + 6, enemy)):
            moves.append(Move(king_sq, base + 6, CASTLE_K))
        if (self.castling & q_right and rook_q is not None and rook_q.kind == ROOK
                and rook_q.color == side and s[base + 1] is None and s[base + 2] is None
                and s[base + 3] is None and not self.is_attacked(base + 3, enemy)
                and not self.is_attacked(base + 2, enemy)):
            moves.append(Move(king_sq, base + 2, CASTLE_Q))

    def legal_moves(self) -> list[Move]:
        """Filtra las pseudo-legales: poda por FACTIBILIDAD (no dejar el rey en jaque)."""
        legal = []
        mover = self.side
        for m in self.pseudo_legal_moves():
            self.make(m)
            if not self.is_attacked(self.king_sq[mover], mover ^ 1):
                legal.append(m)
            self.unmake()
        return legal

    def legal_moves_from(self, sq: int) -> list[Move]:
        return [m for m in self.legal_moves() if m.frm == sq]

    # -- hacer / deshacer (avanzar / retroceder) ----------------------------
    def capture_square(self, m: Move) -> int | None:
        """Casilla de la pieza que se eliminaría con la jugada (o None)."""
        if m.flag == EN_PASSANT:
            return m.to - 8 if self.side == WHITE else m.to + 8
        if m.flag == SHIELD_BREAK:
            return None
        if self.squares[m.to] is not None and m.flag not in (CASTLE_K, CASTLE_Q):
            return m.to
        return None

    def make(self, m: Move) -> None:
        """Aplica una jugada en O(1) y apila lo necesario para deshacerla."""
        s = self.squares
        p = s[m.frm]
        assert p is not None, f"No hay pieza en {sq_name(m.frm)}"
        rec = _Undo(m, p.snapshot(), None, -1, self.castling, self.ep, self.halfmove)
        self.ep = None
        flag = m.flag

        if flag == SHIELD_BREAK:
            target = s[m.to]
            rec.target_shield = target.shield
            target.shield = False
            if m.ability:
                p.ready_ply = self.ply + RANGED_COOLDOWN_PLIES
            self.halfmove += 1
        elif flag == RANGED:
            rec.captured, rec.captured_sq = s[m.to], m.to
            s[m.to] = None
            p.ready_ply = self.ply + RANGED_COOLDOWN_PLIES
            self.castling &= CASTLE_MASK[m.to]
            self.halfmove = 0
            p.gain_xp()
        else:
            cap_sq = m.to
            if flag == EN_PASSANT:
                cap_sq = m.to - 8 if p.color == WHITE else m.to + 8
            captured = s[cap_sq]
            if captured is not None:
                s[cap_sq] = None
                rec.captured, rec.captured_sq = captured, cap_sq
            s[m.to] = p
            s[m.frm] = None
            p.has_moved = True
            if p.kind == KING:
                self.king_sq[p.color] = m.to
                if flag == CASTLE_K:
                    rook = s[m.to + 1]
                    s[m.to - 1], s[m.to + 1] = rook, None
                    rook.has_moved = True
                elif flag == CASTLE_Q:
                    rook = s[m.to - 2]
                    s[m.to + 1], s[m.to - 2] = rook, None
                    rook.has_moved = True
            self.castling &= CASTLE_MASK[m.frm] & CASTLE_MASK[m.to]
            if flag == DOUBLE:
                self.ep = (m.frm + m.to) // 2
            if captured is not None:
                p.gain_xp()
            if flag == PROMOTION:
                # La pieza coronada deja de ser evolucionable: la dama ya es la recompensa.
                p.kind, p.evolvable, p.level, p.xp, p.shield = m.promo, False, 1, 0, False
            self.halfmove = 0 if (captured is not None or p.kind == PAWN or flag == PROMOTION) else self.halfmove + 1

        self.side ^= 1
        self.ply += 1
        self._undo.append(rec)

    def unmake(self) -> None:
        """Deshace la última jugada en O(1) (retroceso del backtracking)."""
        rec = self._undo.pop()
        m, s = rec.move, self.squares
        self.side ^= 1
        self.ply -= 1
        flag = m.flag

        if flag in STATIONARY_FLAGS:
            p = s[m.frm]
            p.restore(rec.mover_snap)
            if flag == SHIELD_BREAK:
                s[m.to].shield = rec.target_shield
            else:
                s[rec.captured_sq] = rec.captured
        else:
            p = s[m.to]
            s[m.frm], s[m.to] = p, None
            p.restore(rec.mover_snap)
            if p.kind == KING:
                self.king_sq[p.color] = m.frm
                if flag == CASTLE_K:
                    rook = s[m.to - 1]
                    s[m.to + 1], s[m.to - 1] = rook, None
                    rook.has_moved = False
                elif flag == CASTLE_Q:
                    rook = s[m.to + 1]
                    s[m.to - 2], s[m.to + 1] = rook, None
                    rook.has_moved = False
            if rec.captured is not None:
                s[rec.captured_sq] = rec.captured

        self.castling, self.ep, self.halfmove = rec.castling, rec.ep, rec.halfmove

    # -- nivel de partida (historial, notación, final) ------------------------
    def position_key(self) -> tuple:
        """Clave hashable de la posición (para la tabla de repeticiones)."""
        cells = tuple((p.kind, p.color, p.level, p.shield) if p else None for p in self.squares)
        return cells, self.side, self.castling, self.ep

    def notation(self, m: Move) -> str:
        """Notación algebraica larga en español (R, D, T, A, C)."""
        p = self.squares[m.frm]
        if m.flag == CASTLE_K:
            return "O-O"
        if m.flag == CASTLE_Q:
            return "O-O-O"
        letter = SPANISH_LETTER[p.kind]
        frm, to = sq_name(m.frm), sq_name(m.to)
        if m.flag == RANGED:
            return f"{letter}{frm}»{to} ({m.ability})"
        if m.flag == SHIELD_BREAK:
            how = m.ability or "ataque"
            return f"{letter}{frm}»{to} ({how}: escudo roto)"
        sep = "x" if self.capture_square(m) is not None else "-"
        text = f"{letter}{frm}{sep}{to}"
        if m.promo:
            text += f"={SPANISH_LETTER[m.promo]}"
        if m.ability:
            text += f" ({m.ability})"
        return text

    def push(self, m: Move) -> MoveRecord:
        """Aplica una jugada REAL de la partida: historial, eventos y repeticiones."""
        p = self.squares[m.frm]
        color, level_before = p.color, p.level
        target = self.squares[m.to]
        text = self.notation(m)
        self.make(m)

        events: list[str] = []
        if m.flag == SHIELD_BREAK and target is not None:
            events.append(f"Escudo roto: {target.name} de {COLOR_NAME[target.color]} en {sq_name(m.to)}")
        if p.level > level_before:
            msg = f"{p.name} de {COLOR_NAME[color]} ({sq_name(m.frm if m.flag in STATIONARY_FLAGS else m.to)}) sube a Nivel {p.level}"
            if p.shield:
                msg += " · obtiene Escudo"
            events.append(msg)

        if self.in_check():
            text += "#" if not self.legal_moves() else "+"
        key = self.position_key()
        self.repetitions[key] = self.repetitions.get(key, 0) + 1
        rec = MoveRecord(m, color, text, tuple(events))
        self.history.append(rec)
        return rec

    def pop(self) -> MoveRecord | None:
        """Deshace la última jugada real (botón «Deshacer» de la interfaz)."""
        if not self.history:
            return None
        key = self.position_key()
        self.repetitions[key] -= 1
        if self.repetitions[key] <= 0:
            del self.repetitions[key]
        self.unmake()
        return self.history.pop()

    def insufficient_material(self) -> bool:
        minors, others = 0, 0
        for p in self.squares:
            if p is None or p.kind == KING:
                continue
            if p.kind in (BISHOP, KNIGHT):
                minors += 1
            else:
                others += 1
        return others == 0 and minors <= 1

    def status(self) -> GameStatus:
        if not self.legal_moves():
            if self.in_check():
                return GameStatus(True, "jaque mate", self.side ^ 1)
            return GameStatus(True, "rey ahogado", None)
        if self.halfmove >= 100:
            return GameStatus(True, "regla de las 50 jugadas", None)
        if self.repetitions.get(self.position_key(), 0) >= 3:
            return GameStatus(True, "triple repetición", None)
        if self.insufficient_material():
            return GameStatus(True, "material insuficiente", None)
        return GameStatus(False, "", None)

    def evolvable_pieces(self, color: int) -> list[tuple[int, Piece]]:
        return [(sq, p) for sq, p in enumerate(self.squares)
                if p is not None and p.color == color and p.evolvable]

    def perft(self, depth: int) -> int:
        """Cuenta nodos del árbol de jugadas hasta `depth` (validación de reglas)."""
        if depth == 0:
            return 1
        total = 0
        for m in self.legal_moves():
            self.make(m)
            total += self.perft(depth - 1)
            self.unmake()
        return total
