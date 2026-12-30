import ast

from bw.inference import (
    InferTypesTransformer,
    LanguageInferenceBase,
    get_type_info,
)
from bw.transpiler_base import TranspilerBase
from .type_maps import CONTAINER_TYPE_MAP, TYPE_MAP, WIDTH_RANK


class ZigInference(LanguageInferenceBase):
    TYPE_MAP = TYPE_MAP
    CONTAINER_TYPE_MAP = CONTAINER_TYPE_MAP
    WIDTH_RANK = WIDTH_RANK


def get_inferred_zig_type(node):
    return ZigInference.get_inferred_language_type(node)


class InferZigTypesTransformer(InferTypesTransformer):
    """Implements zig type inference logic as opposed to python type
    inference logic
    """

    def handle_overflow(
        self, op: ast.operator, left_id: str, right_id: str
    ) -> str:
        widened = super().handle_overflow(op, left_id, right_id)
        return ZigInference.map_type(widened)

    def visit_BinOp(self, node: ast.BinOp):
        self.generic_visit(node)

        left, _ = get_type_info(node.left)
        right, _ = get_type_info(node.right)

        if left is None and right is not None:
            self.meta(node).result_type = ZigInference.map_type(right)
            return node

        if right is None and left is not None:
            self.meta(node).result_type = ZigInference.map_type(left)
            return node

        if right is None and left is None:
            return node

        # Both operands are annotated. Now we have interesting cases
        assert left is not None and right is not None
        ret = self.handle_overflow(node.op, left, right)
        self.meta(node).result_type = ret
        return node


def infer_zig_types(
    node: ast.AST, transpiler: TranspilerBase | None = None
) -> ast.AST:
    visitor = InferZigTypesTransformer(transpiler)
    visitor.visit(node)
    return node
