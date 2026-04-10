"""Core math solver engine — executes SymPy code safely and returns results."""

import io
import contextlib
import traceback
from typing import Any

import sympy
from sympy import (
    symbols, Symbol, Function,
    sin, cos, tan, cot, asin, acos, atan,
    exp, log, ln, sqrt, Abs, sign,
    pi, E, I, oo,
    Rational, Integer, Float,
    Matrix, det, eye, zeros, ones,
    diff, integrate, limit, summation, product,
    solve, solveset, linsolve, nonlinsolve,
    dsolve, series, simplify, expand, factor, collect,
    apart, together, cancel, trigsimp, powsimp, radsimp,
    Eq, Ne, Lt, Le, Gt, Ge,
    Derivative, Integral, Limit, Sum, Product,
    factorial, binomial, fibonacci,
    gcd, lcm, isprime, nextprime, factorint, divisors,
    latex,
    plot, plot_implicit, plot_parametric,
    Piecewise, Heaviside, DiracDelta,
)
from sympy.stats import (
    Normal, Exponential, Poisson, Binomial, Uniform,
    E as Expectation, variance, density, P, cdf,
)
from sympy.combinatorics import Permutation, PermutationGroup
from sympy.logic.boolalg import And, Or, Not, Implies, Equivalent
from sympy.sets import Interval, FiniteSet, Union, Intersection


# Safe namespace for code execution
SAFE_NAMESPACE: dict[str, Any] = {
    # SymPy core
    "sympy": sympy,
    "symbols": symbols,
    "Symbol": Symbol,
    "Function": Function,
    # Trig
    "sin": sin, "cos": cos, "tan": tan, "cot": cot,
    "asin": asin, "acos": acos, "atan": atan,
    # Elementary
    "exp": exp, "log": log, "ln": ln, "sqrt": sqrt,
    "Abs": Abs, "sign": sign,
    # Constants
    "pi": pi, "E": E, "I": I, "oo": oo,
    # Numbers
    "Rational": Rational, "Integer": Integer, "Float": Float,
    # Linear algebra
    "Matrix": Matrix, "det": det, "eye": eye,
    "zeros": zeros, "ones": ones,
    # Calculus
    "diff": diff, "integrate": integrate, "limit": limit,
    "summation": summation, "product": product,
    "Derivative": Derivative, "Integral": Integral,
    "Limit": Limit, "Sum": Sum, "Product": Product,
    "series": series,
    # Solvers
    "solve": solve, "solveset": solveset,
    "linsolve": linsolve, "nonlinsolve": nonlinsolve,
    "dsolve": dsolve,
    # Simplification
    "simplify": simplify, "expand": expand, "factor": factor,
    "collect": collect, "apart": apart, "together": together,
    "cancel": cancel, "trigsimp": trigsimp,
    "powsimp": powsimp, "radsimp": radsimp,
    # Relations
    "Eq": Eq, "Ne": Ne, "Lt": Lt, "Le": Le, "Gt": Gt, "Ge": Ge,
    # Combinatorics / number theory
    "factorial": factorial, "binomial": binomial, "fibonacci": fibonacci,
    "gcd": gcd, "lcm": lcm, "isprime": isprime,
    "nextprime": nextprime, "factorint": factorint, "divisors": divisors,
    # Statistics
    "Normal": Normal, "Exponential": Exponential,
    "Poisson": Poisson, "Binomial": Binomial, "Uniform": Uniform,
    "Expectation": Expectation, "variance": variance,
    "density": density, "P": P, "cdf": cdf,
    # Logic
    "And": And, "Or": Or, "Not": Not,
    "Implies": Implies, "Equivalent": Equivalent,
    # Sets
    "Interval": Interval, "FiniteSet": FiniteSet,
    "Union": Union, "Intersection": Intersection,
    # Special functions
    "Piecewise": Piecewise, "Heaviside": Heaviside,
    "DiracDelta": DiracDelta,
    # Permutations
    "Permutation": Permutation,
    "PermutationGroup": PermutationGroup,
    # LaTeX
    "latex": latex,
    # Plotting (references only — actual plotting done in rendering module)
    "plot": plot,
    "plot_implicit": plot_implicit,
    "plot_parametric": plot_parametric,
    # Python builtins (safe subset)
    "abs": abs, "round": round, "min": min, "max": max,
    "sum": sum, "len": len, "range": range,
    "list": list, "tuple": tuple, "dict": dict, "set": set,
    "int": int, "float": float, "str": str, "bool": bool,
    "enumerate": enumerate, "zip": zip, "map": map,
    "print": print, "isinstance": isinstance, "type": type,
    "True": True, "False": False, "None": None,
}

# Whitelisted modules that LLM-generated code is allowed to import
_ALLOWED_MODULES = {
    "sympy", "sympy.stats", "sympy.combinatorics",
    "sympy.logic", "sympy.logic.boolalg", "sympy.sets",
    "sympy.matrices", "sympy.calculus", "sympy.ntheory",
    "sympy.functions", "sympy.series", "sympy.integrals",
    "sympy.solvers", "sympy.simplify", "sympy.polys",
    "sympy.geometry", "sympy.plotting",
    "math",
}


def _safe_import(name: str, globals=None, locals=None, fromlist=(), level=0):
    """Restricted __import__ that only allows whitelisted modules."""
    if name in _ALLOWED_MODULES or any(
        name.startswith(m + ".") for m in _ALLOWED_MODULES
    ):
        return __import__(name, globals, locals, fromlist, level)
    raise ImportError(f"Import of '{name}' is not allowed")


class ExecutionResult:
    """Result of executing SymPy code."""

    def __init__(
        self,
        success: bool,
        result: Any = None,
        stdout: str = "",
        error: str = "",
        latex_result: str = "",
        variables: dict[str, Any] | None = None,
    ):
        self.success = success
        self.result = result
        self.stdout = stdout
        self.error = error
        self.latex_result = latex_result
        self.variables = variables or {}

    def __repr__(self) -> str:
        if self.success:
            return f"ExecutionResult(success=True, result={self.result!r})"
        return f"ExecutionResult(success=False, error={self.error!r})"


def execute_sympy_code(code: str) -> ExecutionResult:
    """Execute SymPy code in a restricted namespace and return the result.

    The code can define variables, compute expressions, and print output.
    The last expression value (or variable named ``result``) is captured
    as the main result.
    """
    namespace = dict(SAFE_NAMESPACE)
    stdout_capture = io.StringIO()

    safe_builtins = {
        "__import__": _safe_import,
        "abs": abs, "round": round, "min": min, "max": max,
        "sum": sum, "len": len, "range": range,
        "list": list, "tuple": tuple, "dict": dict, "set": set,
        "int": int, "float": float, "str": str, "bool": bool,
        "enumerate": enumerate, "zip": zip, "map": map,
        "print": print, "isinstance": isinstance, "type": type,
        "True": True, "False": False, "None": None,
    }

    try:
        with contextlib.redirect_stdout(stdout_capture):
            exec(code, {"__builtins__": safe_builtins}, namespace)  # noqa: S102
    except Exception:
        return ExecutionResult(
            success=False,
            stdout=stdout_capture.getvalue(),
            error=traceback.format_exc(),
        )

    # Determine the result value
    result_value = namespace.get("result")

    # Also collect user-defined variables for context
    user_vars = {
        k: v
        for k, v in namespace.items()
        if k not in SAFE_NAMESPACE and not k.startswith("_")
    }

    # Try to get LaTeX representation
    latex_str = ""
    if result_value is not None:
        try:
            latex_str = latex(result_value)
        except Exception:
            latex_str = str(result_value)

    return ExecutionResult(
        success=True,
        result=result_value,
        stdout=stdout_capture.getvalue(),
        latex_result=latex_str,
        variables=user_vars,
    )
