import ast
import functools
from typing import Any, Callable

from bw.base_types import DispatchTable


class ZigTranspilerPlugins:
    _aliases: dict[str, str]

    def __init__(self):
        self._aliases = {}

    @staticmethod
    def visit_cast(_node, vargs: list[str], cast_to: str) -> str:
        if not vargs:
            if cast_to == "Float64":
                return "0.0"
        return f"{cast_to}({vargs[0]})"

    def visit_print(self, node: ast.AST, vargs: list[str]) -> str:
        placeholders: list[str] = []
        node_args = getattr(node, "args", [])
        for n in node_args:
            typename = self.generic_typename_from_annotation(n)
            if typename == "str":
                placeholders.append("{s}")
            else:
                placeholders.append("{}")
        self._aliases["print"] = "std.debug.print"
        
        placeholders_str = " ".join(placeholders)
        vargs_str = ", ".join(vargs)
        return f'print("{placeholders_str}\\n", .{{{vargs_str}}});'

    @staticmethod
    def visit_range(node: ast.AST, vargs: list[str]) -> str:
        node_args = getattr(node, "args", [])
        if len(node_args) == 1:
            return f"(0..{vargs[0]})"
        elif len(node_args) == 2:
            return f"({vargs[0]}..{vargs[1]})"
        elif len(node_args) == 3:
            return f"range({vargs[0]}, {vargs[1]}, {vargs[2]})"

        raise Exception(
            f"encountered range() call with unknown parameters: "
            f"range({vargs})"
        )


# small one-liners are inlined here as lambdas
SMALL_DISPATCH_MAP: DispatchTable = {
    "str": lambda n, vargs: f"$({vargs[0]})" if vargs else '""',
    "bool": lambda n, vargs: f"bool({vargs[0]})" if vargs else "False",
    "int": lambda n, vargs: f"int({vargs[0]})" if vargs else "0",
    "floor": lambda n, vargs: f"int(floor({vargs[0]}))",
    "float": functools.partial(
        ZigTranspilerPlugins.visit_cast, cast_to="Float64"
    ),
}

SMALL_USINGS_MAP: dict[str, str] = {}

DISPATCH_MAP: DispatchTable = {
    "print": ZigTranspilerPlugins.visit_print,
    "range": ZigTranspilerPlugins.visit_range,
}

MODULE_DISPATCH_TABLE: dict[str, str] = {}

DECORATOR_DISPATCH_TABLE: DispatchTable = {
    "dataclass": lambda n, vargs: "value"
}

CLASS_DISPATCH_TABLE: dict[Any, Callable[..., Any]] = {}
ATTR_DISPATCH_TABLE: DispatchTable = {
    "sys.argv": lambda self, node, value, attr: (
        self._usings.add("os"),
        "(@[getAppFilename()] & commandLineParams())",
    )[1],
}

CONSTANTS_MAP = {
    None: "nil",
}

FuncType = Callable[..., Any] | str

FUNC_DISPATCH_TABLE: dict[FuncType, tuple[FuncType, bool]] = {}

FUNC_USINGS_MAP: dict[Any, str] = {
    "time.time": "pylib",
    "random.seed": "pylib",
    "random.random": "pylib",
}
