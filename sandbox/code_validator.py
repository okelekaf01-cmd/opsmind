import ast
from typing import Optional

# Exact module names allowed
IMPORT_WHITELIST = {
    "pandas", "numpy", "matplotlib", "seaborn", "plotly",
    "scipy", "sklearn", "statsmodels", "json", "math",
    "datetime", "collections", "re", "itertools", "functools",
    "os.path", "warnings", "typing",
}

# Packages whose submodules are all allowed (e.g. matplotlib.pyplot)
WHITELIST_PREFIXES = {
    "pandas", "numpy", "matplotlib", "seaborn", "plotly",
    "scipy", "sklearn", "statsmodels", "datetime", "collections",
}

# Direct function calls that are forbidden
FORBIDDEN_CALLS = {
    "eval", "exec", "compile", "__import__", "open",
}

# Attribute calls that are forbidden: (object_name, method_name)
FORBIDDEN_ATTR_CALLS = {
    ("os", "system"), ("os", "popen"), ("os", "listdir"),
    ("os", "getcwd"), ("os", "remove"), ("os", "rmdir"),
    ("subprocess", "run"), ("subprocess", "call"),
    ("subprocess", "Popen"), ("subprocess", "check_output"),
    ("subprocess", "check_call"),
    ("socket", "socket"), ("socket", "create_connection"),
    ("urllib", "request"), ("urllib", "urlopen"),
    ("requests", "get"), ("requests", "post"),
    ("requests", "put"), ("requests", "delete"),
    ("requests", "session"), ("requests", "Session"),
}


def validate_code(code: str) -> Optional[str]:
    """Return None if valid, or an error message if invalid."""
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return f"SyntaxError: {e}"

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if not _is_allowed_import(alias.name):
                    return f"Forbidden import: {alias.name}"

        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if not _is_allowed_import(module):
                return f"Forbidden import: {module}"

        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                if node.func.id in FORBIDDEN_CALLS:
                    return f"Forbidden call: {node.func.id}()"

            elif isinstance(node.func, ast.Attribute):
                if isinstance(node.func.value, ast.Name):
                    pair = (node.func.value.id, node.func.attr)
                    if pair in FORBIDDEN_ATTR_CALLS:
                        return f"Forbidden call: {node.func.value.id}.{node.func.attr}()"

    return None


def _is_allowed_import(module: str) -> bool:
    if module in IMPORT_WHITELIST:
        return True
    for prefix in WHITELIST_PREFIXES:
        if module.startswith(prefix + "."):
            return True
    return False
