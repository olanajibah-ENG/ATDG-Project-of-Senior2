# Merged by tgeval_lite/merge_unit_tests.py — do not edit
# arm: raw | row: sympy__sympy-22005-21 | units: 3 | planned: 4

from sympy.polys import Options, Poly
from sympy.abc import x, y
from sympy.solvers.polysys import solve_biquadratic, SolveFailed
from sympy.solvers.polysys import solve_generic

# ─────────────────────────────────────────────
# unit: sympy/solvers/polysys.py::solve_biquadratic  (0000_01.py)
def test_solve_biquadratic__unit_1():
    NewOption = Options((x, y), {'domain': 'ZZ'})
    a = Poly(y ** 2 - 4 + x, y, x, domain='ZZ')
    b = Poly(y * 2 + 3 * x - 7, y, x, domain='ZZ')
    result = solve_biquadratic(a, b, NewOption)
    assert result == [(1 / 3, 3), (41 / 27, 11 / 9)]

def test_solve_biquadratic__unit_2():
    NewOption = Options((x, y), {'domain': 'ZZ'})
    a = Poly(y + x ** 2 - 3, y, x, domain='ZZ')
    b = Poly(-y + x - 4, y, x, domain='ZZ')
    result = solve_biquadratic(a, b, NewOption)
    assert len(result) == 2
    for sol in result:
        assert abs(sol[0] ** 2 + sol[1] - 3) < 1e-15
        assert abs(-sol[1] + sol[0] - 4) < 1e-15

def test_solve_biquadratic__unit_3():
    NewOption = Options((x, y), {'domain': 'ZZ'})
    a = Poly(x, y, x, domain='ZZ')
    b = Poly(y, y, x, domain='ZZ')
    result = solve_biquadratic(a, b, NewOption)
    assert result is None

def test_solve_biquadratic__unit_4():
    NewOption = Options((x, y), {'domain': 'ZZ'})
    a = Poly(x ** 2 + y ** 2 - 1, y, x, domain='ZZ')
    b = Poly(x + y, y, x, domain='ZZ')
    try:
        solve_biquadratic(a, b, NewOption)
        assert False, 'Expected SolveFailed'
    except SolveFailed:
        pass

# ─────────────────────────────────────────────
# unit: sympy/solvers/polysys.py::solve_generic  (0000_02.py)
def test_solve_generic__unit_1():
    NewOption = Options((x, y), {'domain': 'ZZ'})
    a = Poly(x - y + 5, x, y, domain='ZZ')
    b = Poly(x + y - 3, x, y, domain='ZZ')
    result = solve_generic([a, b], NewOption)
    assert result == [(-1, 4)]

def test_solve_generic__unit_2():
    NewOption = Options((x, y), {'domain': 'ZZ'})
    a = Poly(x - 2 * y + 5, x, y, domain='ZZ')
    b = Poly(2 * x - y - 3, x, y, domain='ZZ')
    result = solve_generic([a, b], NewOption)
    assert result == [(11 / 3, 13 / 3)]

def test_solve_generic__unit_3():
    NewOption = Options((x, y), {'domain': 'ZZ'})
    a = Poly(x ** 2 + y, x, y, domain='ZZ')
    b = Poly(x + y * 4, x, y, domain='ZZ')
    result = solve_generic([a, b], NewOption)
    assert result == [(0, 0), (1 / 4, -1 / 16)]

# ─────────────────────────────────────────────
# unit: sympy/solvers/polysys.py::solve_triangulated  (0000_03.py)
def test_solve_triangulated__unit_1():
    """Test the example from the docstring."""
    from sympy.solvers.polysys import solve_triangulated
    from sympy.abc import x, y, z
    F = [x ** 2 + y + z - 1, x + y ** 2 + z - 1, x + y + z ** 2 - 1]
    result = solve_triangulated(F, x, y, z)
    assert result == [(0, 0, 1), (0, 1, 0), (1, 0, 0)]

def test_solve_triangulated__unit_2():
    """Test with the domain keyword argument."""
    from sympy.solvers.polysys import solve_triangulated
    from sympy.abc import x, y, z
    F = [x ** 2 + y + z - 1, x + y ** 2 + z - 1, x + y + z ** 2 - 1]
    result = solve_triangulated(F, x, y, z, domain='GF(7)')
    assert isinstance(result, list)
    for sol in result:
        assert len(sol) == 3

def test_solve_triangulated__unit_3():
    """Test with a simpler 2-variable system."""
    from sympy.solvers.polysys import solve_triangulated
    from sympy.abc import x, y
    F = [x + y - 1, x - y]
    result = solve_triangulated(F, x, y)
    assert isinstance(result, list)
    for sol in result:
        assert len(sol) == 2
        assert sol[0] + sol[1] - 1 == 0
        assert sol[0] - sol[1] == 0

