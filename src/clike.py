import ast

from bw.clike import CommonTranspiler
from bw.uninferable import resolve_type_str
from .type_maps import CONTAINER_TYPE_MAP, TYPE_MAP, WIDTH_RANK
from .keywords import KEYWORDS
from .symbols import SYMBOLS


class ZigTranspilerBase(CommonTranspiler):
    # Override class-level type maps for Zig
    _type_map = TYPE_MAP
    _container_type_map = CONTAINER_TYPE_MAP
    _symbols = SYMBOLS

    def __init__(self):
        super().__init__()
        self._statement_separator = ";"

    def visit_BinOp(self, node) -> str:
        if isinstance(node.op, ast.Pow):
            left = self.visit(node.left)
            right = self.visit(node.right)
            return f"{left}**{right}"

        left = self.visit(node.left)
        op = self.visit(node.op)
        right = self.visit(node.right)

        left_type = self.typename_from_annotation(node.left)
        right_type = self.typename_from_annotation(node.right)

        left_rank = WIDTH_RANK.get(resolve_type_str(left_type), -1)
        right_rank = WIDTH_RANK.get(resolve_type_str(right_type), -1)

        if left_rank > right_rank:
            right = f"{left_type}({right})"
        elif right_rank > left_rank:
            left = f"{right_type}({left})"

        return f"({left} {op} {right})"

    def visit_Name(self, node) -> str:
        if node.id in KEYWORDS:
            return node.id + "_"
        if node.id.startswith("_"):
            return "_"
        return super().visit_Name(node)

    def visit_In_comparison(self, node: ast.Compare) -> str:
        left = self.visit(node.left)
        right = self.visit(node.comparators[0])
        left_type = self.typename_from_annotation(node.left)
        if left_type == "string":
            self._usings.add("strutils")
        return f"{left} in {right}"
