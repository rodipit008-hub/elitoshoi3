"""Graph generation module — executes matplotlib code and returns PNG images."""

import io
import logging
import traceback

import matplotlib
import matplotlib.pyplot as plt
import numpy as np

matplotlib.use("Agg")
logger = logging.getLogger(__name__)

# Style constants
DARK_BG = "#1E1E2E"
GRID_COLOR = "#45475A"
TEXT_COLOR = "#CDD6F4"
COLORS = ["#89B4FA", "#F38BA8", "#A6E3A1", "#FF9800", "#CBA6F7", "#F9E2AF"]


def apply_dark_style() -> None:
    """Apply dark theme to matplotlib."""
    plt.rcParams.update({
        "figure.facecolor": DARK_BG,
        "axes.facecolor": DARK_BG,
        "axes.edgecolor": GRID_COLOR,
        "axes.labelcolor": TEXT_COLOR,
        "text.color": TEXT_COLOR,
        "xtick.color": TEXT_COLOR,
        "ytick.color": TEXT_COLOR,
        "grid.color": GRID_COLOR,
        "grid.alpha": 0.3,
        "legend.facecolor": DARK_BG,
        "legend.edgecolor": GRID_COLOR,
        "legend.labelcolor": TEXT_COLOR,
        "font.size": 12,
    })


def execute_graph_code(code: str) -> bytes | None:
    """Execute matplotlib code and return the generated figure as PNG bytes.

    The code should create a figure and store it in variable ``fig``.
    If no ``fig`` variable is set, the current figure is captured.
    Returns None if graph generation fails.
    """
    apply_dark_style()
    plt.close("all")

    namespace = {
        "plt": plt,
        "np": np,
        "matplotlib": matplotlib,
        "COLORS": COLORS,
        "io": io,
    }

    # Add safe sympy imports for lambdify etc.
    try:
        import sympy
        from sympy import lambdify, symbols, Symbol
        namespace.update({
            "sympy": sympy,
            "lambdify": lambdify,
            "symbols": symbols,
            "Symbol": Symbol,
        })
    except ImportError:
        pass

    # Allow importing only safe modules for graph code
    _graph_allowed = {
        "numpy", "np", "matplotlib", "matplotlib.pyplot",
        "matplotlib.patches", "matplotlib.lines",
        "sympy", "math",
    }

    def _graph_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name in _graph_allowed or any(
            name.startswith(m + ".") for m in _graph_allowed
        ):
            return __import__(name, globals, locals, fromlist, level)
        raise ImportError(f"Import of '{name}' is not allowed in graph code")

    try:
        exec(code, {"__builtins__": {  # noqa: S102
            "__import__": _graph_import,
            "range": range, "len": len, "list": list,
            "float": float, "int": int, "str": str,
            "abs": abs, "min": min, "max": max,
            "round": round, "enumerate": enumerate,
            "zip": zip, "map": map, "sum": sum,
            "True": True, "False": False, "None": None,
            "print": print, "isinstance": isinstance,
            "tuple": tuple, "dict": dict, "set": set,
            "type": type, "bool": bool,
        }}, namespace)
    except Exception:
        logger.error("Graph code execution failed:\n%s", traceback.format_exc())
        return None

    fig = namespace.get("fig")
    if fig is None:
        fig = plt.gcf()

    if not fig.get_axes():
        plt.close(fig)
        return None

    # Apply grid to all axes
    for ax in fig.get_axes():
        ax.grid(True, alpha=0.3, color=GRID_COLOR)
        ax.set_facecolor(DARK_BG)

    buf = io.BytesIO()
    fig.savefig(
        buf, format="png", dpi=200,
        facecolor=fig.get_facecolor(),
        bbox_inches="tight", pad_inches=0.3,
    )
    plt.close(fig)
    buf.seek(0)
    return buf.getvalue()
