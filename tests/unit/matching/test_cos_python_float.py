import numpy as np

from app.matching.drivers import _cos


def test_cos_returns_python_float_for_numpy_vectors():
    """numpy float32 leaked into DecisionRecord and broke JSON serialisation (no_rerank arm, error-code dense scores)."""
    v = _cos(np.array([1, 2, 3], dtype=np.float32), np.array([3, 2, 1], dtype=np.float32))
    assert type(v) is float
