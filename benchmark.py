"""
benchmark.py — Análisis EMPÍRICO de los algoritmos de la IA.

Compara, a la misma profundidad y sin ruido, Backtracking exhaustivo frente a
Ramificación y Poda:
  * nodos visitados y tiempo (crecimiento ~ b^d frente a ~ b^(d/2));
  * que ambos devuelven el MISMO valor en la raíz (la poda no pierde la óptima).

Uso:  python main.py --benchmark     (o  python benchmark.py)
"""
from __future__ import annotations

import time

from ai import AIPlayer, Difficulty, DifficultyConfig
from board import Board
from pieces import BLACK, WHITE

POSITIONS = {
    "Inicial (draft B vs A)": None,
    "Medio juego": "r1bq1rk1/pp2bppp/2n1pn2/2pp4/3P4/2PBPN2/PP1N1PPP/R2QK2R w KQ - 0 1",
    "Kiwipete (táctica)": "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
}


def _board(fen: str | None) -> Board:
    if fen is None:
        b = Board()
        b.apply_draft(WHITE, "B")
        b.apply_draft(BLACK, "A", (2, 3, 4, 5))
        return b
    return Board.from_fen(fen)


def _run(fen: str | None, difficulty: Difficulty, depth: int) -> tuple[float, int, int, float]:
    b = _board(fen)
    ai = AIPlayer(difficulty, b.side, seed=0)
    name = "Backtracking" if difficulty == Difficulty.MEDIUM else "Ramificación y poda"
    ai.config = DifficultyConfig(name, depth, 0.0, time_budget=1e9)
    t = time.perf_counter()
    ai.choose_move(b)
    return ai.stats.best_score, ai.stats.nodes, ai.stats.prunings, time.perf_counter() - t


def run_benchmark(max_depth: int = 3) -> None:
    print(f"{'Posición':<24}{'d':>2} | {'Backtracking':>22} | {'Ramificación y poda':>30} | {'ahorro':>7} | valor")
    print("-" * 104)
    for name, fen in POSITIONS.items():
        for d in range(1, max_depth + 1):
            v1, n1, _, t1 = _run(fen, Difficulty.MEDIUM, d)
            v2, n2, p2, t2 = _run(fen, Difficulty.HARD, d)
            same = "igual" if abs(v1 - v2) < 1e-9 else f"DISTINTO {v1} vs {v2}"
            print(f"{name:<24}{d:>2} | {n1:>9,} nodos {t1:>6.2f} s | {n2:>9,} nodos {p2:>6,} podas {t2:>5.2f} s"
                  f" | {100 * (1 - n2 / n1):>6.1f}% | {same}")
        print()
    # B&B a profundidad 4 (la de la dificultad Difícil); backtracking sería demasiado lento.
    for name, fen in POSITIONS.items():
        _, n, p, t = _run(fen, Difficulty.HARD, 4)
        print(f"B&B prof. 4 · {name:<24}: {n:>8,} nodos · {p:>6,} podas · {t:.2f} s")


if __name__ == "__main__":
    run_benchmark()
