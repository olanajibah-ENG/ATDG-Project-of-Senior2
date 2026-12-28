# Merged by tgeval_lite/merge_unit_tests.py — do not edit
# arm: raw | row: sympy__sympy-15345-164 | units: 1 | planned: 2

# ─────────────────────────────────────────────
# unit: sympy/printing/mathematica.py::mathematica_code  (0000_01.py)
import pytest
from sympy import symbols, sin
from sympy.printing.mathematica import mathematica_code


def test_mathematica_code__unit_1():
    # no documented rule: traced from docstring example
    # contract: "Converts an expr to a string of the Wolfram Mathematica code"
    x = symbols('x')
    expr = sin(x).series(x).removeO()
    expected = '(1/120)*x^5 - 1/6*x^3 + x'
    result = mathematica_code(expr)
    assert result == expected


def test_mathematica_code__unit_2():
    # no documented rule: traced from code structure
    # body: "return MCodePrinter(settings).doprint(expr)"
    x = symbols('x')
    expr = x**2 + 2*x + 1
    result = mathematica_code(expr)
    # Expected Mathematica polynomial string representation
    assert result == '(2*x + 1)*x + 1'


def test_mathematica_code__unit_3():
    # no documented rule: traced from code structure with settings
    # signature: "mathematica_code(expr, **settings)"
    from sympy import symbols
    x = symbols('x')
    expr = sin(x)
    # Test with custom settings (dictionary passed as **settings)
    result = mathematica_code(expr, settings={})
    assert isinstance(result, str)
    assert len(result) > 0

