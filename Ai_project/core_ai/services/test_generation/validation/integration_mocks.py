"""Restrict generated integration patches to the planned external targets."""

import ast


def _literal_string(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _qualified(node, imports):
    if isinstance(node, ast.Name):
        return imports.get(node.id, node.id)
    if isinstance(node, ast.Attribute):
        prefix = _qualified(node.value, imports)
        if prefix:
            return f"{prefix}.{node.attr}"
    return None


def invalid_patch(tree, context):
    allowed = {item["patch_target"] for item in (context or {}).get("mock_targets", ())}
    imports = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                imports[alias.asname or root] = alias.name if alias.asname else root
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                imports[alias.asname or alias.name] = f"{node.module}.{alias.name}"

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        function = _qualified(node.func, imports) or ""
        method = function.rsplit(".", 1)[-1]
        if method in {"patch", "setattr", "delattr"}:
            arguments = node.args
            target = _literal_string(arguments[0]) if arguments else None
            if target is None and method != "patch" and len(arguments) >= 2:
                owner = _qualified(arguments[0], imports)
                name = _literal_string(arguments[1])
                if owner and name:
                    target = f"{owner}.{name}"
        elif function.endswith(".patch.object"):
            owner = _qualified(node.args[0], imports) if node.args else None
            name = _literal_string(node.args[1]) if len(node.args) >= 2 else None
            target = f"{owner}.{name}" if owner and name else None
        else:
            continue
        if target not in allowed:
            return f"integration patch target is not a planned external dependency: {target or 'unresolved'}"
    return None
