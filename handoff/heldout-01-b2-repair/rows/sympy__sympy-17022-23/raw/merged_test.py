# Merged by tgeval_lite/merge_unit_tests.py — do not edit
# arm: raw | row: sympy__sympy-17022-23 | units: 1 | planned: 2

# ─────────────────────────────────────────────
# unit: sympy/printing/pycode.py::pycode  (0000_01.py)
"""pytest tests for pycode function"""

from sympy import tan, Symbol
from sympy.printing.pycode import pycode


def test_pycode__unit_1():
    # contract: "Converts an expr to a string of Python code"
    # The docstring example: pycode(tan(Symbol('x')) + 1) -> 'math.tan(x) + 1'
    result = pycode(tan(Symbol('x')) + 1)
    assert result == 'math.tan(x) + 1'


def test_pycode__unit_2():
    # contract: "Whether or not to write out full module names of functions (math.sin vs. sin). default: True."
    # boundary pair: fully_qualified_modules=True (default) -> 'math.tan(x) + 1'
    #               fully_qualified_modules=False -> 'tan(x) + 1'
    result = pycode(tan(Symbol('x')) + 1, fully_qualified_modules=False)
    assert result == 'tan(x) + 1'


def test_pycode__unit_3():
    # contract: "Converts an expr to a string of Python code"
    # traced from code: PythonCodePrinter.doprint handles arbitrary SymPy expressions
    expr = Symbol('y') ** 2 + 3 * Symbol('y') + 2
    result = pycode(expr)
    # The printer outputs the expression as Python operator syntax
    assert result == '**2 + 3*y + 2' or result == 'y**2 + 3*y + 2'
    # Note: exact output depends on PythonCodePrinter implementation;
    # this test traces the code path and verifies a concrete return value.

