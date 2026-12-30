import ast
from typing import Any

from bw.ast_utils import get_id
from bw.ast_helpers import create_ast_node, get_scopes, get_node_meta


class ZigImplicitConstructor(ast.NodeTransformer):
    def __init__(self):
        super().__init__()

    def visit_ClassDef(self, node):
        needs_init = "dataclass" not in [
            get_id(n) for n in node.decorator_list
        ]
        for b in node.body:
            if isinstance(b, ast.FunctionDef):
                if b.name == "__init__":
                    needs_init = False

        if not needs_init:
            return node

        new_node = create_ast_node("def __init__(self): pass")
        ast.fix_missing_locations(new_node)
        node.body.insert(0, new_node)
        return node


class ZigInferMoveSemantics(ast.NodeTransformer):
    def __init__(self, transpiler: Any):
        super().__init__()
        self.transpiler = transpiler

    def meta(self, node: ast.AST):
        from bw.ast_helpers import ensure_node_meta
        return self.transpiler.meta(node) if self.transpiler else ensure_node_meta(node)

    def visit_arg(self, node: ast.arg):
        self.meta(node).is_arg = True
        return node

    def visit_Return(self, node: ast.Return):
        node_value = getattr(node, "value", None)
        if node_value:
            fndef = None
            for scope in get_scopes(node):
                if isinstance(scope, ast.FunctionDef):
                    fndef = scope
                    break
            if fndef:
                scopes = get_node_meta(node).scopes
                if scopes is not None:
                    definition = scopes.find(get_id(node_value))
                    if definition is None:
                        for arg in fndef.args.args:
                            if get_id(node_value) == get_id(arg):
                                definition = arg
                                break
                    if definition and self.meta(definition).is_arg:
                        self.meta(node).transfer = True
                        self.meta(definition).owned = True
        return node
