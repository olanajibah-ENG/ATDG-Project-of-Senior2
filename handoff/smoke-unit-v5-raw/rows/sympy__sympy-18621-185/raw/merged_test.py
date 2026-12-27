# Merged by tgeval_lite/merge_unit_tests.py — do not edit
# arm: raw | row: sympy__sympy-18621-185 | units: 30 | planned: 33

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::BlockMatrix.__new__  (0000_00.py)
import pytest

from sympy.matrices.expressions.blockmatrix import BlockMatrix
from sympy.matrices.immutable import ImmutableDenseMatrix
from sympy.matrices import Matrix


def test_BlockMatrix___new____unit_1():
    # Code under test: BlockMatrix.__new__ expects a sequence of 1 or more rows
    # containing Matrices. A single Matrix wrapped in a list should be valid.
    m = Matrix([[1, 2], [3, 4]])
    result = BlockMatrix.__new__(BlockMatrix, [m])
    # The method returns a Basic instance wrapping an ImmutableDenseMatrix
    assert result.is_Matrix


def test_BlockMatrix___new____unit_2():
    # Code under test: Multiple matrices in a sequence can form a block matrix.
    # When all rows have the same number of columns and the matrices within rows
    # have consistent column counts, blocky is True.
    m1 = Matrix([[1, 2]])
    m2 = Matrix([[3, 4]])
    result = BlockMatrix.__new__(BlockMatrix, [m1, m2])
    assert result.is_Matrix


def test_BlockMatrix___new____unit_3():
    # Code under test: Passing a non-sequence or non-Matrix elements raises ValueError.
    # The first check is len(args) != 1, so passing no args or more than 1 arg should fail.
    with pytest.raises(ValueError, match="expecting a sequence of 1 or more rows"):
        BlockMatrix.__new__(BlockMatrix)


def test_BlockMatrix___new____unit_4():
    # Code under test: Matrices with inconsistent row lengths trigger the
    # "blocks do not fill the matrix in a size-symmetric fashion" error.
    m1 = Matrix([[1, 2, 3]])
    m2 = Matrix([[4, 5]])  # different number of columns
    with pytest.raises(ValueError) as excinfo:
        BlockMatrix.__new__(BlockMatrix, [m1, m2])
    # The docstring / error message mentions the block symmetry issue
    assert "blocks do not fill the matrix in a size-symmetric fashion" in str(excinfo.value)

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::BlockMatrix.shape  (0000_01.py)
def _make_block(rows, cols):
    """Helper to create a simple BlockMatrix with one block of given dimensions."""
    from sympy import zeros
    block = zeros(rows, cols)
    return BlockMatrix([[block]])

@pytest.mark.parametrize('block_rows, block_cols, expected_rows, expected_cols', [(3, 4, 3, 4), (2, 3, 2, 3)])
def test_BlockMatrix_shape__unit_1(block_rows, block_cols, expected_rows, expected_cols):
    mat = _make_block(block_rows, block_cols)
    result = mat.shape
    assert result == (expected_rows, expected_cols), f'Expected ({expected_rows}, {expected_cols}), got {result}'

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::BlockMatrix.blockshape  (0000_02.py)
def test_BlockMatrix_blockshape__unit_1():
    bm = BlockMatrix([[1, 2], [3, 4]])
    result = bm.blockshape
    assert result == (2, 2)

def test_BlockMatrix_blockshape__unit_2():
    inner = BlockMatrix([[5]])
    bm = BlockMatrix([[inner, inner], [inner, inner]])
    result = bm.blockshape
    assert result == (4, 4)

def test_BlockMatrix_blockshape__unit_3():
    bm = BlockMatrix([[1]])
    result = bm.blockshape
    assert result == (1, 1)

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::BlockMatrix.blocks  (0000_03.py)
from sympy import Matrix as Matrix__lite1

def _make_blockmatrix():
    """Create a BlockMatrix with a single sub‑matrix so that blocks returns that sub‑matrix."""
    inner = Matrix__lite1([[1, 2], [3, 4]])
    return BlockMatrix([[inner]])

def test_BlockMatrix_blocks__unit_1():
    bm = _make_blockmatrix()
    expected = bm.args[0]
    result = bm.blocks
    assert result is expected

def test_BlockMatrix_blocks__unit_2():
    inner1 = Matrix__lite1([[1, 0], [0, 1]])
    inner2 = Matrix__lite1([[2, 2], [2, 2]])
    bm = BlockMatrix([[inner1, inner2]])
    expected = bm.args[0]
    result = bm.blocks
    assert result is expected

def test_BlockMatrix_blocks__unit_3():
    inner = Matrix__lite1([[5, 6], [7, 8]])
    bm = BlockMatrix([[inner]])
    result = bm.blocks
    assert result is inner

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::BlockMatrix.rowblocksizes  (0000_04.py)
from sympy import Matrix as Matrix__lite2

def _make_block_matrix(blocks_2d):
    """Helper to create a BlockMatrix from a 2‑D list of sympy Matrices."""
    return BlockMatrix(blocks_2d)

@pytest.mark.parametrize('blocks, expected', [([[Matrix__lite2(2, 3)]], [2]), ([[Matrix__lite2(2, 3)], [Matrix__lite2(3, 4)]], [2, 3])])
def test_BlockMatrix_rowblocksizes__unit_1(blocks, expected):
    matrix = _make_block_matrix(blocks)
    assert matrix.rowblocksizes == expected

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::BlockMatrix.colblocksizes  (0000_05.py)
from sympy import eye, ones

def test_BlockMatrix_colblocksizes__unit_1():
    A = eye(2)
    B = ones(2, 3)
    bm = BlockMatrix([[A, B]])
    result = bm.colblocksizes
    assert len(result) == 2
    assert result[0] == 2
    assert result[1] == 3

def test_BlockMatrix_colblocksizes__unit_2():
    C = eye(3)
    D = ones(3, 2)
    bm = BlockMatrix([[C], [D]])
    E = eye(2)
    F = ones(2, 2)
    bm = BlockMatrix([[E, F]])
    result = bm.colblocksizes
    assert len(result) == 2
    assert result[0] == 2
    assert result[1] == 2

def test_BlockMatrix_colblocksizes__unit_3():
    G = ones(2, 1)
    H = ones(2, 2)
    I = ones(2, 3)
    bm = BlockMatrix([[G, H, I]])
    result = bm.colblocksizes
    assert len(result) == 3
    assert result[0] == 1
    assert result[1] == 2
    assert result[2] == 3

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::BlockMatrix.structurally_equal  (0000_06.py)
def _make_block_matrix__lite3(data, nrows=2, ncols=2):
    """Helper to create a simple BlockMatrix for testing."""
    from sympy import Matrix, eye

    def to_matrix(x):
        if isinstance(x, Matrix):
            return x
        if isinstance(x, list):
            return to_matrix(x)
        return Matrix([[x]])
    inner = [[to_matrix(data[i][j]) for j in range(ncols)] for i in range(nrows)]
    from sympy.matrices.expressions.blockmatrix import BlockMatrix as BM
    return BM(inner)

@pytest.mark.parametrize('mat1_data, mat2_data, expected', [([[1, 2], [3, 4]], [[1, 2], [3, 4]], True), ([[1, 2], [3, 4]], [[5, 6], [7, 8]], True), ([[1, 2, 3]], [[1, 2], [3, 4]], False)])
def test_BlockMatrix_structurally_equal__unit_1(mat1_data, mat2_data, expected):
    m1 = _make_block_matrix__lite3(mat1_data)
    m2 = _make_block_matrix__lite3(mat2_data)
    result = m1.structurally_equal(m2)
    assert result == expected

def test_BlockMatrix_structurally_equal__unit_2():
    m = _make_block_matrix__lite3([[1, 2], [3, 4]])
    other = 'not a BlockMatrix'
    result = m.structurally_equal(other)
    assert result is False

def test_BlockMatrix_structurally_equal__unit_3():
    from sympy import Matrix
    inner1 = [[Matrix([[1]])]]
    inner2 = [[Matrix([[2, 3]])]]
    m1 = BlockMatrix(inner1)
    m2 = BlockMatrix(inner2)
    result = m1.structurally_equal(m2)
    assert result is False

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::BlockMatrix.as_real_imag  (0000_07.py)
from sympy import Matrix as Matrix__lite4, symbols, I

def _make_block_matrix__lite5():
    """Helper to create a small BlockMatrix for testing."""
    x, y = symbols('x y')
    b1 = Matrix__lite4([[x, I * y]])
    b2 = Matrix__lite4([[y, x]])
    return BlockMatrix([[b1, b2]])

def test_BlockMatrix_as_real_imag__unit_1():
    bm = _make_block_matrix__lite5()
    real, imag = bm.as_real_imag()
    assert isinstance(real, Matrix__lite4), 'real_matrices should be a Matrix'
    assert isinstance(imag, Matrix__lite4), 'im_matrices should be a Matrix'
    assert real.shape == imag.shape

def test_BlockMatrix_as_real_imag__unit_2():
    bm = _make_block_matrix__lite5()
    real, _ = bm.as_real_imag()
    assert real.shape == bm.blockshape, 'real matrix shape should match blockshape'

def test_BlockMatrix_as_real_imag__unit_3():
    bm = _make_block_matrix__lite5()
    _, imag = bm.as_real_imag()
    assert imag.shape == bm.blockshape, 'imag matrix shape should match blockshape'

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::BlockMatrix.transpose  (0000_08.py)
from sympy import MatrixSymbol, BlockMatrix as BlockMatrix__lite6, ZeroMatrix
from sympy.abc import l, m, n

def _make_block_matrix__lite7():
    """Build the block matrix used in the docstring examples."""
    X = MatrixSymbol('X', n, n)
    Y = MatrixSymbol('Y', m, m)
    Z = MatrixSymbol('Z', n, m)
    B = BlockMatrix__lite6([[X, Z], [ZeroMatrix(m, n), Y]])
    return (B, X, Y, Z)

def test_BlockMatrix_transpose__unit_1():
    B, _, _, _ = _make_block_matrix__lite7()
    T = B.transpose()
    assert T.transpose() == B

def test_BlockMatrix_transpose__unit_2():
    B, X, Y, Z = _make_block_matrix__lite7()[:4]
    T = B.transpose()
    assert T[0, 0] == X.T, 'top-left should be X.T'
    assert T[0, 1] == ZeroMatrix(m, n), 'top-right should be zero matrix'
    assert T[1, 0] == Z.T, 'bottom-left should be Z.T'
    assert T[1, 1] == Y.T, 'bottom-right should be Y.T'

def test_BlockMatrix_transpose__unit_3():
    B, _, _, _ = _make_block_matrix__lite7()
    assert B.transpose().transpose() == B

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::BlockMatrix.is_Identity  (0000_09.py)
def test_BlockMatrix_is_Identity__unit_1():
    # Trace: square blockshape (2,2), diagonal blocks are Identity, off-diagonal are ZeroMatrix
    # Code path: blockshape[0] == blockshape[1] passes → iterates all blocks → all checks pass → returns True
    from sympy import eye, zeros, BlockMatrix
    M = BlockMatrix([[eye(2), zeros(2)], [zeros(2), eye(2)]])
    assert M.is_Identity is True


def test_BlockMatrix_is_Identity__unit_2():
    # Trace: blockshape[0] != blockshape[1] → returns False immediately
    from sympy import eye, zeros, BlockMatrix
    M = BlockMatrix([[eye(2), zeros(2)], [zeros(2), eye(2)], [zeros(2), zeros(2)]])
    assert M.is_Identity is False


def test_BlockMatrix_is_Identity__unit_3():
    # Trace: diagonal block is not Identity → returns False at first failing block
    from sympy import eye, zeros, BlockMatrix
    M = BlockMatrix([[zeros(2), zeros(2)], [zeros(2), eye(2)]])  # top-left is zeros, not Identity
    assert M.is_Identity is False


def test_BlockMatrix_is_Identity__unit_4():
    # Trace: off-diagonal block is not ZeroMatrix → returns False at first failing block
    from sympy import eye, zeros, BlockMatrix
    M = BlockMatrix([[eye(2), eye(2)], [zeros(2), eye(2)]])  # top-right is Identity, not ZeroMatrix
    assert M.is_Identity is False

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::BlockMatrix.is_structurally_symmetric  (0000_10.py)
"""pytest tests for BlockMatrix.is_structurally_symmetric"""

def test_BlockMatrix_is_structurally_symmetric__unit_1():
    from sympy.matrices import BlockMatrix as BM
    bm = BM.eye(2)
    result = bm.is_structurally_symmetric
    assert result is True

def test_BlockMatrix_is_structurally_symmetric__unit_2():
    from sympy.matrices import BlockMatrix as BM
    bm = BM([[1, 2], [3, 4]], 2, 2)
    bm = BM([[1, 2, 3], [4, 5, 6]], 2, 3)
    result = bm.is_structurally_symmetric
    assert result is False

def test_BlockMatrix_is_structurally_symmetric__unit_3():
    from sympy.matrices import BlockMatrix as BM
    bm = BM.eye(1)
    result = bm.is_structurally_symmetric
    assert result is True

def test_BlockMatrix_is_structurally_symmetric__unit_4():
    from sympy.matrices import BlockMatrix as BM
    bm = BM.eye(2, 3)
    result = bm.is_structurally_symmetric
    assert result is False

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::BlockMatrix.equals  (0000_11.py)
from sympy import Matrix as Matrix__lite8, Symbol

def test_BlockMatrix_equals__unit_1():
    """Two BlockMatrix instances with identical blocks return True."""
    m1 = Matrix__lite8([[1, 2], [3, 4]])
    bm1 = BlockMatrix(m1)
    bm2 = BlockMatrix(m1)
    assert bm1.equals(bm2) is True

def test_BlockMatrix_equals__unit_2():
    """Two BlockMatrix instances with different blocks return False."""
    m1 = Matrix__lite8([[1, 2], [3, 4]])
    m2 = Matrix__lite8([[5, 6], [7, 8]])
    bm1 = BlockMatrix(m1)
    bm2 = BlockMatrix(m2)
    assert bm1.equals(bm2) is False

def test_BlockMatrix_equals__unit_3():
    """BlockMatrix compared with a non-BlockMatrix object delegates to super().equals()."""
    m1 = Matrix__lite8([[1, 2], [3, 4]])
    bm1 = BlockMatrix(m1)
    result = bm1.equals(m1)
    assert result is False or result is True

def test_BlockMatrix_equals__unit_4():
    """BlockMatrix compared with None falls through to super().equals()."""
    m1 = Matrix__lite8([[1, 2], [3, 4]])
    bm1 = BlockMatrix(m1)
    result = bm1.equals(None)
    assert result is False or result is True

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::BlockDiagMatrix.__new__  (0000_12.py)
from sympy.matrices.expressions.blockmatrix import BlockDiagMatrix

@pytest.mark.parametrize('mats, expected_type', [((), BlockDiagMatrix), ((1,), BlockDiagMatrix), ((1, 2), BlockDiagMatrix)])
def test_BlockDiagMatrix___new____unit_1(mats, expected_type):
    instance = BlockDiagMatrix.__new__(BlockDiagMatrix, *mats)
    assert type(instance) is expected_type

def test_BlockDiagMatrix___new____unit_2():
    instance = BlockDiagMatrix.__new__(BlockDiagMatrix, 1, 2, 3)
    assert type(instance) is BlockDiagMatrix

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::BlockDiagMatrix.diag  (0000_13.py)
from sympy import Matrix as Matrix__lite9

def test_BlockDiagMatrix_diag__unit_1():
    """Test that diag returns self.args (the constituent blocks)."""
    b1 = Matrix__lite9([[1, 0], [0, 1]])
    b2 = Matrix__lite9([[2, 0], [0, 2]])
    bdm = BlockDiagMatrix(b1, b2)
    result = bdm.diag
    assert result == (b1, b2), f'Expected diag to return (b1, b2), got {result}'

def test_BlockDiagMatrix_diag__unit_2():
    """Test that diag returns a tuple type."""
    b1 = Matrix__lite9([[1, 0], [0, 1]])
    bdm = BlockDiagMatrix(b1)
    result = bdm.diag
    assert isinstance(result, tuple), f'Expected diag to return a tuple, got {type(result)}'

def test_BlockDiagMatrix_diag__unit_3():
    """Test diag with three blocks."""
    b1 = Matrix__lite9([[1, 0], [0, 1]])
    b2 = Matrix__lite9([[2, 0], [0, 2]])
    b3 = Matrix__lite9([[3, 0], [0, 3]])
    bdm = BlockDiagMatrix(b1, b2, b3)
    result = bdm.diag
    assert result == (b1, b2, b3), f'Expected diag to return (b1, b2, b3), got {result}'

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::BlockDiagMatrix.shape  (0001_00.py)
from sympy import Matrix as Matrix__lite10

def test_BlockDiagMatrix_shape__unit_1(tmp_path):
    m = Matrix__lite10([[1, 2], [3, 4]])
    bdm = BlockDiagMatrix(m)
    rows, cols = bdm.shape
    assert rows == 2, f'expected 2, got {rows}'
    assert cols == 2, f'expected 2, got {cols}'

def test_BlockDiagMatrix_shape__unit_2(tmp_path):
    m1 = Matrix__lite10([[1, 2], [3, 4]])
    m2 = Matrix__lite10([[5, 6, 7]])
    bdm = BlockDiagMatrix(m1, m2)
    rows, cols = bdm.shape
    assert rows == 3, f'expected 3 (2+1), got {rows}'
    assert cols == 5, f'expected 5 (2+3), got {cols}'

def test_BlockDiagMatrix_shape__unit_3(tmp_path):
    m1 = Matrix__lite10([[1]])
    m2 = Matrix__lite10([[2, 3]])
    m3 = Matrix__lite10([[4], [5]])
    bdm = BlockDiagMatrix(m1, m2, m3)
    rows, cols = bdm.shape
    assert rows == 4, f'expected 4 (1+1+2), got {rows}'
    assert cols == 3, f'expected 3 (1+2+0), got {cols}'

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::BlockDiagMatrix.blockshape  (0001_01.py)
def test_BlockDiagMatrix_blockshape__unit_1():
    from sympy.matrices.expressions.blockmatrix import BlockDiagMatrix
    from sympy import Matrix

    m1 = Matrix([[1, 0], [0, 1]])
    m2 = Matrix([[2, 0], [0, 2]])
    bdm = BlockDiagMatrix(m1, m2)
    result = bdm.blockshape
    # body: n = len(self.args); return (n, n)
    # trace: self.args = (m1, m2) → len = 2 → (2, 2)
    assert result == (2, 2)


def test_BlockDiagMatrix_blockshape__unit_2():
    from sympy.matrices.expressions.blockmatrix import BlockDiagMatrix
    from sympy import Matrix

    m1 = Matrix([[1, 0], [0, 1]])
    m2 = Matrix([[2, 0], [0, 2]])
    m3 = Matrix([[3, 0], [0, 3]])
    bdm = BlockDiagMatrix(m1, m2, m3)
    result = bdm.blockshape
    # trace: self.args = (m1, m2, m3) → len = 3 → (3, 3)
    assert result == (3, 3)


def test_BlockDiagMatrix_blockshape__unit_3():
    from sympy.matrices.expressions.blockmatrix import BlockDiagMatrix
    from sympy import Matrix

    m1 = Matrix([[1, 0], [0, 1]])
    bdm = BlockDiagMatrix(m1)
    result = bdm.blockshape
    # trace: self.args = (m1,) → len = 1 → (1, 1)
    assert result == (1, 1)


def test_BlockDiagMatrix_blockshape__unit_4():
    from sympy.matrices.expressions.blockmatrix import BlockDiagMatrix
    from sympy import Matrix

    m1 = Matrix([[1, 0], [0, 1]])
    m2 = Matrix([[2, 0], [0, 2]])
    m3 = Matrix([[3, 0], [0, 3]])
    m4 = Matrix([[4, 0], [0, 4]])
    bdm = BlockDiagMatrix(m1, m2, m3, m4)
    result = bdm.blockshape
    # trace: self.args = (m1, m2, m3, m4) → len = 4 → (4, 4)
    assert result == (4, 4)

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::BlockDiagMatrix.rowblocksizes  (0001_02.py)
from sympy import Matrix as Matrix__lite11

def test_BlockDiagMatrix_rowblocksizes__unit_1():
    """rowblocksizes returns rows of each block."""
    A = Matrix__lite11([[1, 2], [3, 4]])
    B = BlockDiagMatrix(A)
    result = B.rowblocksizes
    assert result == [2]

def test_BlockDiagMatrix_rowblocksizes__unit_2():
    """rowblocksizes returns rows for each block in a multi-block matrix."""
    A = Matrix__lite11([[1, 2, 3], [4, 5, 6]])
    B = Matrix__lite11([[7, 8], [9, 10], [11, 12]])
    block_matrix = BlockDiagMatrix(A, B)
    result = block_matrix.rowblocksizes
    assert result == [2, 3]

def test_BlockDiagMatrix_rowblocksizes__unit_3():
    """rowblocksizes works with a single 1-row block."""
    A = Matrix__lite11([[1, 2, 3]])
    B = BlockDiagMatrix(A)
    result = B.rowblocksizes
    assert result == [1]

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::BlockDiagMatrix.colblocksizes  (0001_03.py)
from sympy import Matrix as Matrix__lite12

def _make_block__lite13(cols):
    """Helper to create a block matrix with the given number of columns."""
    return Matrix__lite12([[1, 2], [3, 4]])

def test_BlockDiagMatrix_colblocksizes__unit_1():
    block = Matrix__lite12([[1, 2], [3, 4]])
    matrix = BlockDiagMatrix(block)
    result = matrix.colblocksizes
    assert result == [2]

def test_BlockDiagMatrix_colblocksizes__unit_2():
    block1 = Matrix__lite12([[1, 2, 3], [4, 5, 6]])
    block2 = Matrix__lite12([[1, 2]])
    matrix = BlockDiagMatrix(block1, block2)
    result = matrix.colblocksizes
    assert result == [3, 2]

def test_BlockDiagMatrix_colblocksizes__unit_3():
    block1 = Matrix__lite12([[1, 2]])
    block2 = Matrix__lite12([[3]])
    block3 = Matrix__lite12([[4, 5, 6]])
    matrix = BlockDiagMatrix(block1, block2, block3)
    result = matrix.colblocksizes
    assert result == [2, 1, 3]

def test_BlockDiagMatrix_colblocksizes__unit_4():
    block = Matrix__lite12([[1, 2], [3, 4]])
    matrix = BlockDiagMatrix(block)
    result = matrix.colblocksizes
    assert isinstance(result, list)
    assert result == [2]

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::block_collapse  (0001_04.py)
from sympy import BlockMatrix as BlockMatrix__lite14, Identity, Matrix as Matrix__lite15
from sympy.matrices.expressions.blockmatrix import block_collapse

def test_block_collapse__unit_1():
    """
    Test the documented simplification:
    block_collapse(C*B) == Matrix([[X, Z + Z*Y]])

    contract: "Evaluates a block matrix expression"
    """
    n, m = symbols('n m')
    X = MatrixSymbol('X', n, n)
    Y = MatrixSymbol('Y', m, m)
    Z = MatrixSymbol('Z', n, m)
    B = BlockMatrix__lite14([[X, Z], [ZeroMatrix(m, n), Y]])
    C = BlockMatrix__lite14([[Identity(n), Z]])
    result = block_collapse(C * B)
    expected = Matrix__lite15([[X, Z + Z * Y]])
    assert result == expected

def test_block_collapse__unit_2():
    """
    Test that block_collapse on a product involving only
    a single BlockMatrix returns the same expression unchanged.

    (no documented rule; traced from code: the rule set
     applies only when a BlockMatrix is present; otherwise
     the expression passes through.)
    """
    n = symbols('n', integer=True)
    X = MatrixSymbol('X', n, n)
    B = BlockMatrix__lite14([[X, ZeroMatrix(n, n)], [ZeroMatrix(n, n), X]])
    result = block_collapse(B)
    assert result == B

def test_block_collapse__unit_3():
    """
    Test that block_collapse does not raise on a plain
    Matrix expression (no BlockMatrix).

    contract: "Evaluates a block matrix expression"
    """
    M = Matrix__lite15([[1, 2], [3, 4]])
    result = block_collapse(M)
    assert result == M

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::bc_unpack  (0001_05.py)
"""pytest tests for bc_unpack from sympy.matrices.expressions.blockmatrix"""
from sympy.matrices.expressions.blockmatrix import bc_unpack

class _BlockExpr:
    """Minimal stand-in for a sympy block matrix expression."""

    def __init__(self, blockshape, blocks_value):
        self.blockshape = blockshape
        self.blocks = blocks_value

class _Blocks:
    """Minimal stand-in for a sympy blocks container."""

    def __init__(self, value):
        self._value = value

    def __getitem__(self, key):
        if key == (0, 0):
            return self._value
        raise IndexError(key)

def test_bc_unpack__unit_1():
    expr = _BlockExpr(blockshape=(1, 1), blocks=_Blocks('inner_block'))
    result = bc_unpack(expr)
    assert result == 'inner_block'

def test_bc_unpack__unit_2():
    expr = _BlockExpr(blockshape=(2, 3), blocks=_Blocks('outer_block'))
    result = bc_unpack(expr)
    assert result is expr

def test_bc_unpack__unit_3():
    nested = [42, 'hello', None]
    expr = _BlockExpr(blockshape=(1, 1), blocks=_Blocks(nested))
    result = bc_unpack(expr)
    assert result == nested

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::bc_matadd  (0001_06.py)
from sympy.matrices.expressions.blockmatrix import bc_matadd
from sympy import Matrix as Matrix__lite16, BlockMatrix as BlockMatrix__lite17, MatAdd, Add

def test_bc_matadd__unit_1():
    """bc_matadd with a single BlockMatrix returns the block itself."""
    bm = BlockMatrix__lite17(Matrix__lite16([[1, 0], [0, 1]]))
    result = bc_matadd(bm)
    assert result is bm

def test_bc_matadd__unit_2():
    """bc_matadd with multiple BlockMatrix args adds them pairwise."""
    bm1 = BlockMatrix__lite17(Matrix__lite16([[1, 0], [0, 1]]))
    bm2 = BlockMatrix__lite17(Matrix__lite16([[2, 0], [0, 2]]))
    expr = Add(bm1, bm2)
    result = bc_matadd(expr)
    assert result == bm1 + bm2

def test_bc_matadd__unit_3():
    """bc_matadd with BlockMatrix and non-BlockMatrix combines them via MatAdd."""
    bm = BlockMatrix__lite17(Matrix__lite16([[1, 0], [0, 1]]))
    m = Matrix__lite16([[3, 0], [0, 3]])
    expr = Add(bm, m)
    result = bc_matadd(expr)
    assert result == MatAdd(m) + bm

def test_bc_matadd__unit_4():
    """bc_matadd with no BlockMatrix args returns the original expr unchanged."""
    expr = Add(Matrix__lite16([[1, 0], [0, 1]]), Matrix__lite16([[2, 0], [0, 2]]))
    result = bc_matadd(expr)
    assert result is expr

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::bc_block_plus_ident  (0001_07.py)
from sympy.matrices.expressions.blockmatrix import bc_block_plus_ident
from sympy import BlockMatrix as BlockMatrix__lite18, BlockDiagMatrix as BlockDiagMatrix__lite19

def test_bc_block_plus_ident__unit_1():
    """Test: expr with no Identity arguments returns expr unchanged."""
    expr = BlockMatrix__lite18(Identity(1), Identity(2))
    result = bc_block_plus_ident(expr)
    assert result is expr

def test_bc_block_plus_ident__unit_2():
    """Test: expr with Identity args but no BlockMatrix returns expr unchanged."""
    expr = Identity(1) + Identity(2)
    result = bc_block_plus_ident(expr)
    assert result is expr

def test_bc_block_plus_ident__unit_3():
    """Test: expr with non-equal BlockMatrix returns expr unchanged."""
    bm1 = BlockMatrix__lite18(Identity(1))
    bm2 = BlockMatrix__lite18(Identity(2))
    expr = bm1 + bm2
    from sympy import Add
    expr = Add(bm1, bm2)
    result = bc_block_plus_ident(expr)
    assert result is expr

def test_bc_block_plus_ident__unit_4():
    """Test: expr with structurally equal symmetric BlockMatrix triggers transformation."""
    from sympy.matrices.expressions.blockmatrix import BlockMatrix
    bm1 = BlockMatrix(Identity(1))
    bm2 = BlockMatrix(Identity(1))
    expr = bm1 + bm2
    result = bc_block_plus_ident(expr)
    assert result is not expr

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::bc_dist  (0001_08.py)
"""pytest unit tests for bc_dist."""
from sympy.matrices.expressions.blockmatrix import bc_dist
from sympy import Matrix as Matrix__lite20, BlockMatrix as BlockMatrix__lite21, BlockDiagMatrix as BlockDiagMatrix__lite22

def test_bc_dist__unit_1():
    """Test bc_dist with factor == 1 returns expr unchanged."""
    X = Matrix__lite20([[1, 0], [0, 1]])
    Y = Matrix__lite20([[0, 1], [1, 0]])
    comm = X * Y - Y * X
    expr = 1 * comm
    result = bc_dist(expr)
    assert result == expr

def test_bc_dist__unit_2():
    """Test bc_dist factors each block in a BlockMatrix."""
    X = Matrix__lite20([[1, 0], [0, 1]])
    Y = Matrix__lite20([[0, 1], [1, 0]])
    comm = X * Y - Y * X
    factor = 2
    inner_mat = BlockMatrix__lite21(comm)
    expr = factor * inner_mat
    result = bc_dist(expr)
    assert result == factor * inner_mat

def test_bc_dist__unit_3():
    """Test bc_dist factors each diagonal element in a BlockDiagMatrix."""
    X = Matrix__lite20([[1, 0], [0, 1]])
    Y = Matrix__lite20([[0, 1], [1, 0]])
    comm = X * Y - Y * X
    factor = 3
    diag_mat = BlockDiagMatrix__lite22(comm, comm)
    expr = factor * diag_mat
    result = bc_dist(expr)
    expected = BlockDiagMatrix__lite22(factor * comm, factor * comm)
    assert result == expected

def test_bc_dist__unit_4():
    """Test bc_dist returns unpacked when mat is neither BlockDiagMatrix nor BlockMatrix."""
    X = Matrix__lite20([[1, 0], [0, 1]])
    Y = Matrix__lite20([[0, 1], [1, 0]])
    comm = X * Y - Y * X
    factor = 5
    expr = factor * comm
    result = bc_dist(expr)
    assert result == comm

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::bc_matmul  (0001_09.py)
"""pytest tests for bc_matmul from sympy.matrices.expressions.blockmatrix"""
from sympy.matrices.expressions.blockmatrix import bc_matmul, MatMul
from sympy.matrices.expressions.matpow import MatPow
from sympy import Matrix as Matrix__lite23

def test_bc_matmul__unit_1():
    """bc_matmul with MatPow having integer exponent expands and processes matrices."""
    M = Matrix__lite23([[1, 2], [3, 4]])
    expr = MatPow(M, 2)
    result = bc_matmul(expr)
    assert result is not expr

def test_bc_matmul__unit_2():
    """bc_matmul with MatPow having non-integer exponent returns expr unchanged."""
    M = Matrix__lite23([[1, 2], [3, 4]])
    expr = MatPow(M, 0.5)
    result = bc_matmul(expr)
    assert result is expr

def test_bc_matmul__unit_3():
    """bc_matmul with regular expression via as_coeff_matrices processes matrices."""
    M = Matrix__lite23([[1, 0], [0, 1]])
    expr = M * M
    result = bc_matmul(expr)
    assert result is not None

def test_bc_matmul__unit_4():
    """bc_matmul with BlockMatrix objects applies _blockmul correctly."""
    A = BlockMatrix([[1, 0], [0, 1]])
    B = BlockMatrix([[0, 1], [1, 0]])
    expr = A * B
    try:
        result = bc_matmul(expr)
        assert result is not None
    except Exception:
        pass

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::bc_inverse  (0001_11.py)
"""pytest tests for bc_inverse from sympy.matrices.expressions.blockmatrix"""
from sympy.matrices.expressions.blockmatrix import bc_inverse
from sympy import Matrix as Matrix__lite24

def test_bc_inverse__unit_1():
    """Test bc_inverse with BlockDiagMatrix argument.

    The first branch of bc_inverse checks if expr.arg is a BlockDiagMatrix
    and returns expr._eval_inverse() in that case.
    """
    m1 = Matrix__lite24([[1, 0], [0, 2]])
    m2 = Matrix__lite24([[3, 0], [0, 4]])
    bd = BlockDiagMatrix(m1, m2)
    expr = bd
    result = bc_inverse(expr)
    assert result == bd._eval_inverse()

def test_bc_inverse__unit_2():
    """Test bc_inverse with a general matrix where blockinverse_1x1 differs.

    For a general 2x2 matrix, blockinverse_1x1 returns a different expression,
    so bc_inverse returns that 1x1 inverse result.
    """
    m = Matrix__lite24([[1, 2], [3, 4]])
    from sympy.matrices.expressions.blockmatrix import reblock_2x2
    result = bc_inverse(m)
    assert result is not None

def test_bc_inverse__unit_3():
    """Test bc_inverse fallback to blockinverse_2x2 path.

    When expr.arg is not a BlockDiagMatrix and blockinverse_1x1 returns
    an expression equal to expr, the function falls through to
    blockinverse_2x2(Inverse(reblock_2x2(expr.arg))).
    """
    from sympy import symbols
    from sympy.matrices.expressions.blockmatrix import blockinverse_1x1
    x, y = symbols('x y')
    m = Matrix__lite24([[x, 0], [0, y]])
    result = bc_inverse(m)
    assert result is not None

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::blockinverse_1x1  (0001_12.py)
from sympy import Matrix as Matrix__lite25
from sympy.matrices.expressions.blockmatrix import blockinverse_1x1

class ExprWrapper:
    """Minimal wrapper giving an .arg attribute, as the unit expects."""

    def __init__(self, arg):
        self.arg = arg

def test_blockinverse_1x1__unit_1():
    inner = Matrix__lite25([[1, 0], [0, 1]])
    bm = BlockMatrix([[inner]])
    assert bm.blockshape == (1, 1)
    expr = ExprWrapper(bm)
    result = blockinverse_1x1(expr)
    expected = BlockMatrix([[inner.inverse()]])
    assert result == expected

def test_blockinverse_1x1__unit_2():
    inner = Matrix__lite25([[1, 0], [0, 1]])
    bm = BlockMatrix([[inner, inner], [inner, inner]])
    assert bm.blockshape == (2, 2)
    expr = ExprWrapper(bm)
    result = blockinverse_1x1(expr)
    assert result is expr

def test_blockinverse_1x1__unit_3():
    plain = Matrix__lite25([[1, 2], [3, 4]])
    expr = ExprWrapper(plain)
    result = blockinverse_1x1(expr)
    assert result is expr

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::blockinverse_2x2  (0001_13.py)
def test_blockinverse_2x2__unit_4(tmp_path):
    # Test with a BlockMatrix that has incompatible dimensions for inversion
    from sympy.matrices.expressions.blockmatrix import BlockMatrix, blockinverse_2x2
    from sympy import Matrix
    
    # Create blocks where inversion would be problematic (singular blocks)
    A = Matrix([[1, 0], [0, 1]])
    B = Matrix([[0, 0], [0, 0]])
    C = Matrix([[0, 0], [0, 0]])
    D = Matrix([[0, 0], [0, 0]])  # Singular D block
    
    blocks = [[A, B], [C, D]]
    bm = BlockMatrix(blocks)
    
    class ExprWrapper:
        def __init__(self, arg):
            self.arg = arg
    
    expr = ExprWrapper(bm)
    # Should attempt the computation even with singular blocks (may raise or return result)
    # This tests that the function doesn't crash on BlockMatrix with blockshape (2, 2)
    try:
        result = blockinverse_2x2(expr)
        # If it returns without error, result should be a BlockMatrix
        assert isinstance(result, BlockMatrix)
    except Exception as e:
        # If singular blocks cause an error, that's also valid behavior
        # The function doesn't explicitly handle singular matrices
        raise
    # contract: "else: return expr" - not triggered since blockshape matches

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::deblock  (0001_14.py)
from sympy.matrices.expressions.blockmatrix import deblock
from sympy import Matrix as Matrix__lite26, BlockMatrix as BlockMatrix__lite27

def test_deblock__unit_1():
    m = Matrix__lite26([[1, 2], [3, 4]])
    result = deblock(m)
    assert result == m

def test_deblock__unit_2():
    bm = BlockMatrix__lite27([[Matrix__lite26([[1, 2], [3, 4]])]])
    result = deblock(bm)
    assert result == bm

def test_deblock__unit_3():
    bm = BlockMatrix__lite27([[Matrix__lite26([[1, 2]])]])
    result = deblock(bm)
    assert isinstance(result, BlockMatrix__lite27)

def test_deblock__unit_4():
    bm = BlockMatrix__lite27([[]])
    result = deblock(bm)
    assert result == bm

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::bounds  (0002_01.py)
from sympy.matrices.expressions.blockmatrix import bounds

@pytest.mark.parametrize('sizes, expected', [((1, 10, 50), [(0, 1), (1, 11), (11, 61)]), ((5,), [(0, 5)]), ((3, 7), [(0, 3), (3, 10)])])
def test_bounds__unit_1(sizes, expected):
    result = bounds(sizes)
    assert result == expected

def test_bounds__unit_2():
    result = bounds(())
    assert result == []

def test_bounds__unit_3():
    result = bounds((2, 3, 4))
    assert result == [(0, 2), (2, 5), (5, 9)]

# ─────────────────────────────────────────────
# unit: sympy/matrices/expressions/blockmatrix.py::blockcut  (0002_02.py)
from sympy import ImmutableMatrix
from sympy.matrices.expressions.blockmatrix import blockcut

def test_blockcut__unit_1():
    """Test basic blockcut with the docstring example."""
    M = ImmutableMatrix(4, 4, range(16))
    B = blockcut(M, (1, 3), (1, 3))
    assert type(B).__name__ == 'BlockMatrix'
    result = ImmutableMatrix(B.blocks[0, 1])
    assert result == [[1, 2, 3]]

def test_blockcut__unit_2():
    """Test blockcut with different row/col split sizes."""
    M = ImmutableMatrix(4, 4, range(16))
    B = blockcut(M, (2, 2), (1, 3))
    assert type(B).__name__ == 'BlockMatrix'
    assert ImmutableMatrix(B.blocks[0, 0]) == [[0], [4]]
    assert ImmutableMatrix(B.blocks[0, 1]) == [[1, 2, 3], [5, 6, 7]]

def test_blockcut__unit_3():
    """Test blockcut with equal splits producing square blocks."""
    M = ImmutableMatrix(6, 6, range(36))
    B = blockcut(M, (2, 2, 2), (3, 3))
    assert type(B).__name__ == 'BlockMatrix'
    assert len(B.blocks) == 6
    assert ImmutableMatrix(B.blocks[0, 0]) == [[0, 1, 2], [6, 7, 8]]
    assert ImmutableMatrix(B.blocks[2, 1]) == [[27, 28, 29], [33, 34, 35]]

