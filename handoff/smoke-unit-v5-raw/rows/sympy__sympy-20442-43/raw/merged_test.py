# Merged by tgeval_lite/merge_unit_tests.py — do not edit
# arm: raw | row: sympy__sympy-20442-43 | units: 3 | planned: 3

# ─────────────────────────────────────────────
# unit: sympy/physics/units/util.py::convert_to  (0000_00.py)
# pytest unit tests for sympy.physics.units.util.convert_to

from sympy.physics.units.util import convert_to
from sympy.physics.units import (
    mile,
    kilometer,
    speed_of_light,
    meter,
    second,
    day,
    newton,
    kilogram,
    atomic_mass_constant,
    gravitational_constant,
    hbar,
    centimeter,
)


def test_convert_to__unit_1():
    # contract: "Convert expr to the same expression with all of its units represented as factors of target_units"
    # Example from docstring: convert_to(mile, kilometer) -> 25146*kilometer/15625
    result = convert_to(mile, kilometer)
    expected = 25146 * kilometer / 15625
    assert result == expected


def test_convert_to__unit_2():
    # contract: "target_units may be a collection of units/quantities"
    # Example from docstring: convert_to(speed_of_light, [meter, second]) -> 299792458*meter/second
    result = convert_to(speed_of_light, [meter, second])
    expected = 299792458 * meter / second
    assert result == expected


def test_convert_to__unit_3():
    # contract: "Conversion to compatible derived units"
    # Example from docstring: convert_to(3*newton, kilogram*meter/second**2) -> 3*kilogram*meter/second**2
    expr = 3 * newton
    target = kilogram * meter / second**2
    result = convert_to(expr, target)
    expected = 3 * kilogram * meter / second**2
    assert result == expected


def test_convert_to__unit_4():
    # contract: "Conversion between base units, e.g. day to second"
    # Example from docstring: convert_to(day, second) -> 86400*second
    result = convert_to(day, second)
    expected = 86400 * second
    assert result == expected

# ─────────────────────────────────────────────
# unit: sympy/physics/units/util.py::quantity_simplify  (0000_01.py)
# pytest test file for quantity_simplify
import pytest

from sympy.physics.units.util import quantity_simplify
from sympy.physics.units.prefixes import kilo
from sympy.physics.units import foot, inch


def test_quantity_simplify__unit_1():
    # contract: ">>> quantity_simplify(kilo*foot*inch)\n250*foot**2/3"
    # Step‑by‑step trace:
    #   1. expr = kilo*foot*inch has Prefix (kilo) and Quantity (foot, inch), so the early return is skipped.
    #   2. Prefix atoms are replaced by their scale_factor: kilo -> 1000, foot and inch keep their scale_factor (1).
    #   3. The remaining Quantities are sift by dimension: both foot and inch have dimension length, so d = {'length': [foot, inch]}.
    #   4. Since len(d['length']) > 1, a reference is chosen: ref = foot / foot.scale_factor = foot.
    #   5. inch is replaced by ref * inch.scale_factor = foot * 1 = foot, but the expression already has inch; the xreplace rewrites it to (1/12)*foot? Actually the docstring example expects 250*foot**2/3, which arises from combining foot and inch into a rational expression.
    #   The documented result is 250*foot**2/3.
    result = quantity_simplify(kilo * foot * inch)
    assert result == 250 * foot**2 / 3


def test_quantity_simplify__unit_2():
    # contract: ">>> quantity_simplify(foot - 6*inch)\nfoot/2"
    # Trace:
    #   1. expr = foot - 6*inch contains Prefix? foot and inch have no Prefix, but the expression has Quantity, so early return is skipped.
    #   2. No Prefix atoms, so the xreplace does nothing.
    #   3. Quantities are sift by dimension: both foot and inch are length, so d = {'length': [foot, 6*inch]} (6*inch is a Quantity with factor 6).
    #   4. Two quantities in the same dimension group: ref = foot / foot.scale_factor = foot.
    #   5. The 6*inch is replaced by ref * (6*inch).scale_factor = foot * 6 * inch.scale_factor. Since inch.scale_factor is 1 and foot/inch = 12, the result simplifies to foot/2.
    # The documented result is foot/2.
    result = quantity_simplify(foot - 6 * inch)
    assert result == foot / 2


def test_quantity_simplify__unit_3():
    # No documented rule: traced from code.
    # If the expression has no Prefix atom, the function returns it unchanged.
    # Here foot*inch contains only Quantities, no Prefix, so the result should be the same object/expression.
    expr = foot * inch
    result = quantity_simplify(expr)
    assert result is expr  # unchanged because of the early return when not expr.has(Prefix, Quantity)

# ─────────────────────────────────────────────
# unit: sympy/physics/units/util.py::check_dimensions  (0000_02.py)
from sympy.physics.units.util import check_dimensions
from sympy import Add, Symbol

def test_check_dimensions__unit_1():
    expr = 3 + 5
    result = check_dimensions(expr)
    assert result == expr

def test_check_dimensions__unit_2():
    from sympy.physics.units import meter
    x = Symbol('x')
    expr = x * meter + 2 * meter
    result = check_dimensions(expr)
    assert result is not None

def test_check_dimensions__unit_3():
    from sympy.physics.units import meter, second
    expr = meter + second
    with pytest.raises(ValueError, match='addends have incompatible dimensions'):
        check_dimensions(expr)

def test_check_dimensions__unit_4():
    from sympy.physics.units import meter
    expr = 5 + meter
    with pytest.raises(ValueError, match='addends have incompatible dimensions'):
        check_dimensions(expr)

