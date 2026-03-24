import matplotlib


def test_matplotlib_uses_headless_agg_backend():
    backend = matplotlib.get_backend().lower()
    assert "agg" in backend
