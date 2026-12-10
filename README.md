# Ajedrez Evolutivo ♞

Ajedrez con progresión de piezas (Chess RPG): antes de la partida cada jugador elige un **grupo evolutivo**; esas piezas ganan experiencia al capturar, suben hasta el **Nivel 3** y desbloquean habilidades. El **jaque mate** sigue siendo el objetivo.

Práctica de *Estructura de Datos y Algoritmos* (2.º Ingeniería Matemática). La lógica del juego y la IA usan **solo técnicas del temario**: arrays, grafos con listas de adyacencia, pilas, tablas hash, heaps, voraces, backtracking y ramificación y poda.

## Instalación y ejecución

Requiere Python 3.10 o superior.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    ·    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

> Se usa **pygame-ce** (la versión mantenida de pygame, con soporte para Python 3.13+). Si ya tienes `pygame` instalado, desinstálalo antes (`pip uninstall pygame`), porque los dos paquetes ocupan el mismo nombre de módulo.

Otros comandos:

```bash
python -m unittest -v        # tests de reglas, habilidades e IA
python main.py --benchmark   # análisis empírico: backtracking vs. ramificación y poda
```

## Cómo se juega

1. **Menú**: Jugador vs Jugador (local) o Jugador vs IA (Fácil / Medio / Difícil) y tu color.
2. **Draft**: cada jugador elige un grupo evolutivo. En la opción A haces clic en los 4 peones que quieras.
3. **Partida**: clic en una pieza y clic en el destino. Si hay varias acciones posibles en la misma casilla (por ejemplo, *capturar moviéndose* o *Coz sin moverse*), aparece un menú para elegir.

| Atajo | Acción |
|---|---|
| `F` | Girar el tablero |
| `Esc` | Cancelar la selección o el menú |
| Rueda del ratón | Desplazar el historial |

En PvP el tablero gira solo tras cada turno; lo puedes desactivar con el botón **Auto-giro**.

### Grupos evolutivos y habilidades

| Opción | Sube de nivel con | Nivel 2 | Nivel 3 |
|---|---|---|---|
| **A · 4 Peones** | 1 y 2 capturas | **Paso lateral**: 1 casilla a izquierda o derecha, sin capturar | **Carga**: avance doble desde cualquier fila + **Escudo** |
| **B · 2 Caballos** | 1 y 3 capturas | **Galope**: salto (2,2) en diagonal, sin capturar | **Coz**: elimina sin moverse un P/C/A a salto de caballo (recarga 3 turnos) + **Escudo** |
| **C · 2 Torres** | 1 y 3 capturas | **Bastión**: Escudo | **Cañonazo**: elimina sin moverse un P/C/A/T en línea a distancia ≤ 2 (recarga 3 turnos) |
| **D · 2 Alfiles** | 1 y 3 capturas | **Paso de sombra**: 1 paso ortogonal (cambia de color), sin capturar | **Rayo**: elimina sin moverse un P/C/A en diagonal a distancia ≤ 2 (recarga 3 turnos) + **Escudo** |

**Escudo**: bloquea una captura una sola vez; el atacante no se mueve y pierde el turno. **Reglas de equilibrio**: ninguna habilidad puede atacar al rey ni a la dama; las habilidades de movilidad no capturan; un peón que corona pasa a ser una pieza normal.

### Indicadores visuales

* Etiqueta **N1/N2/N3** (gris, azul, dorado) y barra de experiencia en cada pieza evolutiva.
* Icono de escudo arriba a la derecha; mira roja (ataque listo) o número de turnos de recarga arriba a la izquierda.
* Casillas válidas: punto verde = movimiento · anillo verde = captura · punto morado = habilidad · mira roja = ataque a distancia · anillo azul = romper escudo.

## La IA

| Dificultad | Algoritmo (temario) | Profundidad | Coste en tiempo |
|---|---|---|---|
| Fácil | Voraz con ruido | 1 semijugada | O(b) |
| Medio | Backtracking exhaustivo | 2 semijugadas | O(b²) |
| Difícil | Ramificación y poda + orden con heap | 4 semijugadas (5 en finales) | peor caso O(b⁴); típico ≈ O(b²) |

*b ≈ 35 jugadas por posición.* La heurística valora el material, la posición y el **progreso de evolución** (nivel, experiencia, escudo, ataque listo), así que la IA busca capturas con sus piezas evolutivas y usa sus habilidades. La IA piensa en un hilo aparte, así que la interfaz no se congela.

## Estructura del proyecto

```
ajedrez-evolutivo/
├── main.py            # punto de entrada (juego o --benchmark)
├── pieces.py          # piezas, niveles, habilidades y tablas de balanceo
├── board.py           # tablero (array 64), generación de jugadas, hacer/deshacer, reglas
├── ai.py              # heurística + voraz / backtracking / ramificación y poda
├── ui.py              # interfaz pygame-ce: menú, draft, partida
├── benchmark.py       # análisis empírico de los algoritmos
├── tests/test_rules.py
├── docs/
│   ├── ANALISIS_ALGORITMICO.md   # mapeo mecánica → técnica del temario → complejidad
│   └── MEMORIA_BORRADOR.md       # borrador de la memoria técnica y guion de la defensa
├── requirements.txt
└── README.md
```

## Validación

* **Perft**: sin piezas evolucionadas el juego es ajedrez estándar. El generador reproduce los conteos de referencia (posición inicial 20 / 400 / 8.902; *Kiwipete* 48 / 2.039 / 97.862), lo que valida enroques, captura al paso y coronación.
* **Hacer/deshacer**: los tests comprueban que `make` + `unmake` deja el estado idéntico con todas las habilidades activas.
* **IA**: los tres niveles encuentran un mate en 1, y la ramificación y poda devuelve el mismo valor que el backtracking exhaustivo (ver `benchmark.py`).
