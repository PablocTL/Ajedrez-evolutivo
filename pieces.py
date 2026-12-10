"""
pieces.py — Piezas, niveles y habilidades del Ajedrez Evolutivo.

Este módulo NO contiene lógica de tablero: solo define los datos de cada pieza
(tipo, color, experiencia, nivel, escudo...) y las tablas de balanceo
(umbrales de experiencia, habilidades por nivel, valores de material).

Todas las consultas son O(1): diccionarios (tablas hash) indexados por tipo.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple

# ---------------------------------------------------------------------------
# Colores y tipos de pieza
# ---------------------------------------------------------------------------
WHITE: int = 0
BLACK: int = 1
COLOR_NAME: dict[int, str] = {WHITE: "Blancas", BLACK: "Negras"}

PAWN, KNIGHT, BISHOP, ROOK, QUEEN, KING = "P", "N", "B", "R", "Q", "K"
ALL_KINDS: tuple[str, ...] = (PAWN, KNIGHT, BISHOP, ROOK, QUEEN, KING)

# Valor material en centipeones (heurística clásica).
PIECE_VALUES: dict[str, int] = {
    PAWN: 100, KNIGHT: 320, BISHOP: 330, ROOK: 500, QUEEN: 900, KING: 0,
}

# Notación española: R = Rey, D = Dama, T = Torre, A = Alfil, C = Caballo.
SPANISH_LETTER: dict[str, str] = {
    PAWN: "", KNIGHT: "C", BISHOP: "A", ROOK: "T", QUEEN: "D", KING: "R",
}
SPANISH_NAME: dict[str, str] = {
    PAWN: "Peón", KNIGHT: "Caballo", BISHOP: "Alfil",
    ROOK: "Torre", QUEEN: "Dama", KING: "Rey",
}

# ---------------------------------------------------------------------------
# Sistema de niveles
# ---------------------------------------------------------------------------
MAX_LEVEL: int = 3

# Experiencia (capturas) acumulada necesaria para alcanzar el nivel 2 y el 3.
# Los peones suben antes porque capturan con menos frecuencia y valen menos.
LEVEL_THRESHOLDS: dict[str, tuple[int, int]] = {
    PAWN: (1, 2),
    KNIGHT: (1, 3),
    BISHOP: (1, 3),
    ROOK: (1, 3),
}

# Nivel en el que la pieza recibe su escudo de un solo uso.
SHIELD_LEVEL: dict[str, int] = {PAWN: 3, KNIGHT: 3, BISHOP: 3, ROOK: 2}

# Recarga de los ataques a distancia: 6 semijugadas = 3 turnos propios.
RANGED_COOLDOWN_PLIES: int = 6

# Qué tipos de pieza puede eliminar cada ataque a distancia (nunca el rey,
# nunca la dama): así el ataque es útil pero no "imparable".
RANGED_TARGETS: dict[str, frozenset[str]] = {
    KNIGHT: frozenset({PAWN, KNIGHT, BISHOP}),
    BISHOP: frozenset({PAWN, KNIGHT, BISHOP}),
    ROOK: frozenset({PAWN, KNIGHT, BISHOP, ROOK}),
}

# Nombres de las habilidades (se usan en Move.ability y en el historial).
ABILITY_SIDESTEP = "Paso lateral"
ABILITY_CHARGE = "Carga"
ABILITY_GALLOP = "Galope"
ABILITY_KICK = "Coz"
ABILITY_SHADOW = "Paso de sombra"
ABILITY_RAY = "Rayo"
ABILITY_CANNON = "Cañonazo"

RANGED_ABILITY: dict[str, str] = {
    KNIGHT: ABILITY_KICK, BISHOP: ABILITY_RAY, ROOK: ABILITY_CANNON,
}


class AbilityInfo(NamedTuple):
    """Descripción de una habilidad para la interfaz y la memoria."""
    name: str
    description: str


# Habilidades desbloqueadas por (tipo, nivel). Son acumulativas.
ABILITIES: dict[tuple[str, int], tuple[AbilityInfo, ...]] = {
    (PAWN, 2): (AbilityInfo(ABILITY_SIDESTEP,
                            "Se mueve 1 casilla a izquierda o derecha (casilla vacía, sin capturar)."),),
    (PAWN, 3): (AbilityInfo(ABILITY_CHARGE,
                            "Avance doble desde cualquier fila si el camino está libre."),
                AbilityInfo("Escudo", "Bloquea una captura una sola vez.")),
    (KNIGHT, 2): (AbilityInfo(ABILITY_GALLOP,
                              "Salta 2 casillas en diagonal a una casilla vacía (sin capturar)."),),
    (KNIGHT, 3): (AbilityInfo(ABILITY_KICK,
                              "Elimina SIN MOVERSE un peón, caballo o alfil a salto de caballo. Recarga: 3 turnos."),
                  AbilityInfo("Escudo", "Bloquea una captura una sola vez.")),
    (BISHOP, 2): (AbilityInfo(ABILITY_SHADOW,
                              "Se mueve 1 casilla en ortogonal (cambia de color, sin capturar)."),),
    (BISHOP, 3): (AbilityInfo(ABILITY_RAY,
                              "Elimina SIN MOVERSE un peón, caballo o alfil en diagonal a distancia ≤ 2. Recarga: 3 turnos."),
                  AbilityInfo("Escudo", "Bloquea una captura una sola vez.")),
    (ROOK, 2): (AbilityInfo("Bastión (Escudo)", "Bloquea una captura una sola vez."),),
    (ROOK, 3): (AbilityInfo(ABILITY_CANNON,
                            "Elimina SIN MOVERSE una pieza (no dama ni rey) en línea recta a distancia ≤ 2. Recarga: 3 turnos."),),
}


class DraftOption(NamedTuple):
    """Una de las cuatro opciones de la fase de selección (draft)."""
    key: str
    title: str
    kind: str
    count: int


DRAFT_OPTIONS: dict[str, DraftOption] = {
    "A": DraftOption("A", "4 Peones", PAWN, 4),
    "B": DraftOption("B", "2 Caballos", KNIGHT, 2),
    "C": DraftOption("C", "2 Torres", ROOK, 2),
    "D": DraftOption("D", "2 Alfiles", BISHOP, 2),
}


def level_for_xp(kind: str, xp: int) -> int:
    """Nivel correspondiente a una cantidad de experiencia. O(1)."""
    t2, t3 = LEVEL_THRESHOLDS[kind]
    if xp >= t3:
        return 3
    if xp >= t2:
        return 2
    return 1


def xp_for_next_level(kind: str, level: int) -> int | None:
    """Experiencia total necesaria para el siguiente nivel (None si es el máximo)."""
    if level >= MAX_LEVEL:
        return None
    return LEVEL_THRESHOLDS[kind][level - 1]


# ---------------------------------------------------------------------------
# La pieza
# ---------------------------------------------------------------------------
# Snapshot = tupla inmutable con el estado mutable de la pieza. Se guarda en la
# pila de deshacer para poder RETROCEDER (backtracking) en O(1).
PieceSnapshot = tuple[str, bool, int, int, bool, int, bool]


@dataclass(slots=True)
class Piece:
    """Una pieza del tablero. `slots=True` reduce memoria y acelera el acceso."""
    kind: str
    color: int
    uid: int                      # identificador estable (para la UI y los paneles)
    evolvable: bool = False       # ¿pertenece al grupo elegido en el draft?
    xp: int = 0                   # capturas acumuladas
    level: int = 1
    shield: bool = False          # escudo de un solo uso
    ready_ply: int = 0            # semijugada desde la que su ataque a distancia está listo
    has_moved: bool = False

    # -- persistencia para hacer/deshacer -------------------------------------
    def snapshot(self) -> PieceSnapshot:
        return (self.kind, self.evolvable, self.xp, self.level,
                self.shield, self.ready_ply, self.has_moved)

    def restore(self, snap: PieceSnapshot) -> None:
        (self.kind, self.evolvable, self.xp, self.level,
         self.shield, self.ready_ply, self.has_moved) = snap

    # -- progresión -----------------------------------------------------------
    def gain_xp(self) -> bool:
        """Suma una captura. Devuelve True si la pieza sube de nivel."""
        if not self.evolvable or self.level >= MAX_LEVEL:
            return False
        self.xp += 1
        new_level = level_for_xp(self.kind, self.xp)
        if new_level == self.level:
            return False
        self.level = new_level
        if new_level == SHIELD_LEVEL.get(self.kind):
            self.shield = True
        return True

    def ranged_ready(self, ply: int) -> bool:
        """¿Puede usar su ataque a distancia en esta semijugada?"""
        return (self.evolvable and self.level >= 3
                and self.kind in RANGED_TARGETS and ply >= self.ready_ply)

    def unlocked_abilities(self) -> list[AbilityInfo]:
        out: list[AbilityInfo] = []
        for lvl in range(2, self.level + 1):
            out.extend(ABILITIES.get((self.kind, lvl), ()))
        return out

    def locked_abilities(self) -> list[tuple[int, AbilityInfo]]:
        out: list[tuple[int, AbilityInfo]] = []
        for lvl in range(self.level + 1, MAX_LEVEL + 1):
            out.extend((lvl, a) for a in ABILITIES.get((self.kind, lvl), ()))
        return out

    @property
    def value(self) -> int:
        return PIECE_VALUES[self.kind]

    @property
    def name(self) -> str:
        return SPANISH_NAME[self.kind]

    def copy(self) -> "Piece":
        return Piece(self.kind, self.color, self.uid, self.evolvable, self.xp,
                     self.level, self.shield, self.ready_ply, self.has_moved)
