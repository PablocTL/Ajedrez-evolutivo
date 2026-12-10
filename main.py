"""
main.py — Punto de entrada del Ajedrez Evolutivo.

Uso:
    python main.py              # abre el juego
    python main.py --benchmark  # compara empíricamente los algoritmos de la IA
"""
from __future__ import annotations

import sys


def main() -> None:
    if "--benchmark" in sys.argv:
        from benchmark import run_benchmark
        run_benchmark()
        return
    from ui import App
    App().run()


if __name__ == "__main__":
    main()
