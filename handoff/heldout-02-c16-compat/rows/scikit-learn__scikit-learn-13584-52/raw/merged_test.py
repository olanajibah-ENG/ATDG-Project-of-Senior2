# Merged by tgeval_lite/merge_unit_tests.py — do not edit
# arm: raw | row: scikit-learn__scikit-learn-13584-52 | units: 3 | planned: 3

# ─────────────────────────────────────────────
# unit: sklearn/utils/_pprint.py::KeyValTuple.__repr__  (0000_00.py)
import pytest
from sklearn.utils._pprint import KeyValTuple


from sklearn.utils._pprint import _EstimatorPrettyPrinter
def test_KeyValTuple___repr____unit_1():
    # no documented rule: traced from code
    # KeyValTuple extends tuple, __repr__ calls super().__repr__() which is tuple.__repr__()
    # For empty tuple, tuple.__repr__() returns "()"
    t = KeyValTuple()
    result = t.__repr__()
    assert result == "()"


def test_KeyValTuple___repr____unit_2():
    # no documented rule: traced from code
    # KeyValTuple extends tuple, __repr__ calls super().__repr__() which is tuple.__repr__()
    # For tuple (1, 2, 3), tuple.__repr__() returns "(1, 2, 3)"
    t = KeyValTuple([1, 2, 3])
    result = t.__repr__()
    assert result == "(1, 2, 3)"


def test_KeyValTuple___repr____unit_3():
    # no documented rule: traced from code
    # KeyValTuple extends tuple, __repr__ calls super().__repr__() which is tuple.__repr__()
    # For tuple with mixed types, tuple.__repr__() returns standard representation
    t = KeyValTuple([1, "hello", 3.14])
    result = t.__repr__()
    assert result == "(1, 'hello', 3.14)"

# ─────────────────────────────────────────────
# unit: sklearn/utils/_pprint.py::_EstimatorPrettyPrinter.__init__  (0000_01.py)

def test__EstimatorPrettyPrinter___init____unit_1():
    obj = _EstimatorPrettyPrinter()
    assert obj._indent_at_name is True
    assert obj._indent_per_level == 1
    assert obj.n_max_elements_to_show is None

def test__EstimatorPrettyPrinter___init____unit_2():
    obj = _EstimatorPrettyPrinter(indent_at_name=False)
    assert obj._indent_at_name is False
    with pytest.raises(AttributeError):
        _ = obj._indent_per_level

def test__EstimatorPrettyPrinter___init____unit_3():
    obj = _EstimatorPrettyPrinter(n_max_elements_to_show=42)
    assert obj.n_max_elements_to_show == 42

def test__EstimatorPrettyPrinter___init____unit_4():
    obj = _EstimatorPrettyPrinter(indent=4, width=120)
    assert obj._indent_at_name is True
    assert obj.n_max_elements_to_show is None

# ─────────────────────────────────────────────
# unit: sklearn/utils/_pprint.py::_EstimatorPrettyPrinter.format  (0000_02.py)
def test__EstimatorPrettyPrinter_format__unit_1(tmp_path):
    # no documented rule: traced from code
    # The format method calls _safe_repr with object, context, maxlevels, level,
    # and changed_only from self._changed_only attribute.
    # Using a simple string object and default constructor parameters.
    from sklearn.utils._pprint import _EstimatorPrettyPrinter
    
    printer = _EstimatorPrettyPrinter()
    result = printer.format("hello world", None, None, 0)
    # The method returns the result of _safe_repr call
    assert isinstance(result, str)


def test__EstimatorPrettyPrinter_format__unit_2(tmp_path):
    # no documented rule: traced from code
    # Test with maxlevels parameter set to limit recursion depth.
    # When maxlevels is specified, _safe_repr should respect it.
    from sklearn.utils._pprint import _EstimatorPrettyPrinter
    
    printer = _EstimatorPrettyPrinter()
    result = printer.format([1, 2, 3], None, 1, 0)
    assert isinstance(result, str)


def test__EstimatorPrettyPrinter_format__unit_3(tmp_path):
    # no documented rule: traced from code
    # Test that level parameter affects the formatting output.
    # Different level values should produce different representation depths.
    from sklearn.utils._pprint import _EstimatorPrettyPrinter
    
    printer = _EstimatorPrettyPrinter()
    result_level0 = printer.format("test", None, None, 0)
    result_level1 = printer.format("test", None, None, 1)
    # Both should be strings, level may affect the output format
    assert isinstance(result_level0, str)
    assert isinstance(result_level1, str)

