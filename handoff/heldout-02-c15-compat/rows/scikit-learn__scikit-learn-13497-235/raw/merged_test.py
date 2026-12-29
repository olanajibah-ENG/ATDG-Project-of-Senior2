# Merged by tgeval_lite/merge_unit_tests.py — do not edit
# arm: raw | row: scikit-learn__scikit-learn-13497-235 | units: 2 | planned: 2

# ─────────────────────────────────────────────
# unit: sklearn/feature_selection/mutual_info_.py::mutual_info_regression  (0000_00.py)
import numpy as np
from sklearn.feature_selection.mutual_info_ import mutual_info_regression


def test_mutual_info_regression__unit_1():
    """Test basic functionality with simple 2D data; output shape matches n_features."""
    X = np.array([[1, 2], [3, 4], [5, 6]], dtype=float)
    y = np.array([1, 2, 3], dtype=float)
    mi = mutual_info_regression(X, y)
    # contract: "mi : ndarray, shape (n_features,)"
    # contract: "Estimated mutual information between each feature and the target."
    assert mi.shape == (2,), f"Expected shape (2,), got {mi.shape}"


def test_mutual_info_regression__unit_2():
    """Test that mutual information estimates are non-negative."""
    X = np.array([[1, 2], [3, 4], [5, 6]], dtype=float)
    y = np.array([1, 2, 3], dtype=float)
    mi = mutual_info_regression(X, y)
    # contract: "True mutual information can't be negative. If its estimate turns out to be negative, it is replaced by zero."
    assert np.all(mi >= 0), f"Found negative mutual information values: {mi[mi < 0]}"


def test_mutual_info_regression__unit_3():
    """Test that n_neighbors parameter is accepted and used."""
    X = np.array([[1, 2], [3, 4], [5, 6]], dtype=float)
    y = np.array([1, 2, 3], dtype=float)
    mi_default = mutual_info_regression(X, y, n_neighbors=3)
    mi_custom = mutual_info_regression(X, y, n_neighbors=5)
    # Different n_neighbors typically yields different estimates;
    # at minimum both must return arrays of the correct shape.
    assert mi_default.shape == (2,)
    assert mi_custom.shape == (2,)


def test_mutual_info_regression__unit_4():
    """Test discrete_features parameter acceptance."""
    X = np.array([[1, 2], [3, 4], [5, 6]], dtype=float)
    y = np.array([1, 2, 3], dtype=float)
    # contract: "discrete_features : {'auto', bool, array_like}, default 'auto'"
    mi_auto = mutual_info_regression(X, y, discrete_features='auto')
    mi_false = mutual_info_regression(X, y, discrete_features=False)
    assert mi_auto.shape == mi_false.shape

# ─────────────────────────────────────────────
# unit: sklearn/feature_selection/mutual_info_.py::mutual_info_classif  (0000_01.py)
from sklearn.feature_selection.mutual_info_ import mutual_info_classif

def test_mutual_info_classif__unit_1():
    X = np.array([[1, 2], [3, 4], [5, 6]])
    y = np.array([0, 1, 0])
    mi = mutual_info_classif(X, y)
    assert mi.shape == (2,), f'Expected shape (2,), got {mi.shape}'

def test_mutual_info_classif__unit_2():
    X = np.array([[1, 2], [3, 4], [5, 6]])
    y = np.array([0, 1, 0])
    mi = mutual_info_classif(X, y)
    assert np.all(mi >= 0), f'Found negative MI values: {mi}'

def test_mutual_info_classif__unit_3():
    X = np.array([[1, 2], [3, 4], [5, 6]])
    y = np.array([0, 1, 0])
    mi_auto = mutual_info_classif(X, y, discrete_features='auto')
    mi_true = mutual_info_classif(X, y, discrete_features=True)
    assert mi_auto.shape == (2,) and mi_true.shape == (2,)

def test_mutual_info_classif__unit_4():
    X = np.array([[1, 2], [3, 4], [5, 6]])
    y = np.array([0, 1, 0])
    mi_default = mutual_info_classif(X, y)
    mi_5 = mutual_info_classif(X, y, n_neighbors=5)
    assert mi_default.shape == (2,) and mi_5.shape == (2,)

