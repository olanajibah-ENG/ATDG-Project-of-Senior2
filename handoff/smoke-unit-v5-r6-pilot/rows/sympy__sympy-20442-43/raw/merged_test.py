# Merged by tgeval_lite/merge_unit_tests.py — do not edit
# arm: raw | row: sympy__sympy-20442-43 | units: 3 | planned: 3

from sympy.physics.units.util import convert_to
from sympy.physics.units import mile, kilometer, speed_of_light, meter, second, day, newton, kilogram, atomic_mass_constant, gravitational_constant, hbar, centimeter
from sympy.physics.units.util import quantity_simplify
from sympy.physics.units.prefixes import kilo
from sympy.physics.units import foot, inch
from sympy.physics.units.util import check_dimensions
from sympy import Add, Symbol
import unittest as _r3_unittest
_r3_case = _r3_unittest.TestCase()

# ─────────────────────────────────────────────
# unit: sympy/physics/units/util.py::convert_to  (0000_00.py)
def test_convert_to__unit_1():
    result = convert_to(mile, kilometer)
    expected = 25146 * kilometer / 15625
    assert result == expected

def test_convert_to__unit_2():
    result = convert_to(speed_of_light, [meter, second])
    expected = 299792458 * meter / second
    assert result == expected

def test_convert_to__unit_3():
    expr = 3 * newton
    target = kilogram * meter / second ** 2
    result = convert_to(expr, target)
    expected = 3 * kilogram * meter / second ** 2
    assert result == expected

def test_convert_to__unit_4():
    result = convert_to(day, second)
    expected = 86400 * second
    assert result == expected

# ─────────────────────────────────────────────
# unit: sympy/physics/units/util.py::quantity_simplify  (0000_01.py)
def test_quantity_simplify__unit_1():
    result = quantity_simplify(kilo * foot * inch)
    assert result == 250 * foot ** 2 / 3

def test_quantity_simplify__unit_2():
    result = quantity_simplify(foot - 6 * inch)
    assert result == foot / 2

def test_quantity_simplify__unit_3():
    expr = foot * inch
    result = quantity_simplify(expr)
    assert result == foot**2 / 12

# ─────────────────────────────────────────────
# unit: sympy/physics/units/util.py::check_dimensions  (0000_02.py)
def test_check_dimensions__unit_1():
    expr = Add(3, 5)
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
    with _r3_case.assertRaisesRegex(ValueError, 'addends have incompatible dimensions'):
        check_dimensions(expr)

def test_check_dimensions__unit_4():
    from sympy.physics.units import meter
    expr = 5 + meter
    with _r3_case.assertRaisesRegex(ValueError, 'addends have incompatible dimensions'):
        check_dimensions(expr)

