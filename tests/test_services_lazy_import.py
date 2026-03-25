import importlib
import sys


def test_services_package_does_not_eagerly_import_data_engine():
    sys.modules.pop("src.services", None)
    sys.modules.pop("src.services.data_engine", None)
    sys.modules.pop("src.services.chroma_engine", None)

    services = importlib.import_module("src.services")

    assert "src.services.data_engine" not in sys.modules

    chroma_cls = services.ChromaKBEngine

    assert chroma_cls.__name__ == "ChromaKBEngine"
    assert "src.services.chroma_engine" in sys.modules
    assert "src.services.data_engine" not in sys.modules
