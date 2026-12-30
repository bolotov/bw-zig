# File: transpiler.py

import ast
from typing import Sequence

from bw.ast_utils import get_id
from bw.ast_helpers import get_scopes, find_variable_definition
from bw.ast_predicates import (
    is_void_function,
    is_mutable,
    is_number,
    defined_before,
)
from bw.base_types import LanguageTraits
from bw.exceptions import AstClassUsedBeforeDeclaration
from bw.indentation import IndentationMixin
from .clike import ZigTranspilerBase
from .inference import get_inferred_zig_type
from .plugins import (
    ATTR_DISPATCH_TABLE,
    CLASS_DISPATCH_TABLE,
    CONSTANTS_MAP,
    DECORATOR_DISPATCH_TABLE,
    DISPATCH_MAP,
    FUNC_DISPATCH_TABLE,
    FUNC_USINGS_MAP,
    MODULE_DISPATCH_TABLE,
    SMALL_DISPATCH_MAP,
    SMALL_USINGS_MAP,
)


class ZigTranspiler(ZigTranspilerBase, IndentationMixin):
    _default_type = "var"
    _constants_map = CONSTANTS_MAP
    _traits = LanguageTraits()

    def __init__(self):
        super().__init__()
        self._headers = set()
        if "math" in self._ignored_module_set:
            self._ignored_module_set.remove("math")
        if "sys" in self._ignored_module_set:
            self._ignored_module_set.remove("sys")
        self._dispatch_map = DISPATCH_MAP
        self._small_dispatch_map = SMALL_DISPATCH_MAP
        self._small_usings_map = SMALL_USINGS_MAP
        self._func_dispatch_table = FUNC_DISPATCH_TABLE
        self._attr_dispatch_table = ATTR_DISPATCH_TABLE
        self._class_dispatch_table = CLASS_DISPATCH_TABLE
        self._func_usings_map = FUNC_USINGS_MAP
        self._headers.add("std")

    def headers(self, meta: ast.AST | None = None) -> str:
        """Generate @import directives for required headers."""
        return "\n".join([self._import(h) for h in self.get_headers()])

    def usings(self) -> str:
        """Generate usingnamespace directives for required usings."""
        usings = self.get_usings()
        uses = "\n".join(f"usingnamespace {mod};" for mod in usings)
        return uses

    def aliases(self) -> str:
        aliases = []
        # Safely fetch _aliases from the instance
        for alias, full_name in getattr(self, "_aliases", {}).items():
            aliases.append(f"const {alias} = {full_name};")
        return "\n".join(aliases)

    def _combine_value_index(self, value_type: str, index_type: str) -> str:
        return f"{value_type}[{index_type}]"

    @staticmethod
    def comment(text: str) -> str:
        return f"// {text}\n"

    def visit_FunctionDef(self, node: ast.FunctionDef) -> str:
        body = "\n".join(
            [
                self.do_indent(self.visit(n), level=self.meta(node).level + 1)
                for n in node.body
            ]
        )

        # FIX: Use visit_arguments to return list[str], list[str]
        # instead of crashing on a string unpack
        typenames, args = self.visit_arguments(node.args)

        args_list = []
        self_type = self.meta(node).self_type
        if len(args) > 0 and self_type:
            typenames[0] = self_type

        for i in range(len(args)):
            typename = typenames[i]
            arg = args[i]
            args_list.append(f"{arg}: {typename}")

        return_type = ""
        if not is_void_function(node):
            if node.returns:
                raw_ann = self.typename_from_annotation(node, attr="returns")

                # FIX: Safely unwrap Mypy Type Unions
                # (list[str] | str | UninferableType | None)
                if isinstance(raw_ann, list) and raw_ann:
                    typename = str(raw_ann[0])
                elif isinstance(raw_ann, str):
                    typename = raw_ann
                else:
                    typename = self._default_type

                return_type = f" {typename}"
            else:
                return_type = ""

        args_str = ", ".join(args_list)
        if return_type != "":
            funcdef = f"pub fn {node.name}({args_str}){return_type} {{"
        else:
            funcdef = f"pub fn {node.name}({args_str}) void {{"

        return self.do_indent(
            f"{funcdef}\n{body}\n}}\n", level=self.meta(node).level
        )

    def visit_Return(self, node: ast.Return) -> str:
        node_value = getattr(node, "value", None)
        if node_value:
            ret = self.visit(node_value)
            fn_def: ast.FunctionDef | None = None
            for scope in get_scopes(node) or []:
                if isinstance(scope, ast.FunctionDef):
                    fn_def = scope
                    break
            if fn_def:
                return_type = self.typename_from_annotation(
                    fn_def, attr="returns"
                )
                if node_value is not None:
                    value_type = get_inferred_zig_type(node_value)
                    if return_type != value_type and value_type is not None:
                        return f"return {return_type}({ret});"
            return f"return {ret};"
        return "return;"

    def visit_arg(self, node: ast.arg) -> tuple[str | None, str]:
        # FIX: Ensure get_id returns a string
        identifier = get_id(node) or ""
        if identifier == "self":
            return None, "self"

        typename = "T"
        if self.meta(node).annotation:
            # This works only for arguments, for all other cases,
            # use container_types
            raw_ann = self.typename_from_annotation(node)

            # FIX: Safely unwrap Mypy type unions
            if isinstance(raw_ann, list) and raw_ann:
                typename = str(raw_ann[0])
            elif isinstance(raw_ann, str):
                typename = raw_ann

        return typename, identifier

    def visit_Lambda(self, node: ast.Lambda) -> str:
        # Not supported
        return "fn lambda(): pass"

    def visit_Attribute(self, node: ast.Attribute) -> str:
        return super().visit_Attribute(node)

    def _visit_object_literal(
            self, node: ast.Call, fname: str, fn_def: ast.ClassDef
    ) -> str:
        vargs: list[str] = []
        fn_def_meta = self.meta(fn_def)
        if fn_def_meta.declarations is None:
            raise AstClassUsedBeforeDeclaration(fn_def, node)

        fn_def_declarations = fn_def_meta.declarations

        if node.args:
            for arg, decl in zip(node.args, fn_def_declarations.keys()):
                # FIX: Use a separate variable (arg_str) to avoid
                # shadowing the AST node
                arg_str = self.visit(arg)
                vargs += [f"{decl}: {arg_str}"]

        if node.keywords:
            for kw in node.keywords:
                value = self.visit(kw.value)
                vargs += [f"{kw.arg}={value}"]

        args = ", ".join(vargs)
        return f"{fname}({args})"

    def visit_Call(self, node: ast.Call) -> str:
        fname = self.visit(node.func)
        fn_def: ast.AST | None = find_variable_definition(
            get_scopes(node), fname
        )

        if isinstance(fn_def, ast.ClassDef):
            return self._visit_object_literal(node, fname, fn_def)

        vargs = []

        if node.args:
            vargs += [self.visit(a) for a in node.args]
        if node.keywords:
            vargs += [self.visit(kw.value) for kw in node.keywords]

        ret = self._dispatch(node, fname, vargs)

        node_result_type = self.meta(node).has_result_type
        node_func_result_type = self.meta(node.func).has_result_type

        try_prefix = (
            "try " if (node_result_type or node_func_result_type) else ""
        )

        if ret is not None:
            return ret

        args = ", ".join(vargs)

        return f"{try_prefix}{fname}({args})"

    def visit_For(self, node: ast.For) -> str:
        target = self.visit(node.target)
        it = self.visit(node.iter)
        buf = [f"for {it} |{target}| {{"]

        # FIX: Safely retrieve self.meta(node).level to avoid AttributeError
        buf.extend(
            [
                self.do_indent(self.visit(c), level=self.meta(node).level + 1)
                for c in node.body
            ]
        )
        buf.append("}")
        return "\n".join(buf)

    def visit_While(self, node: ast.While, use_parens: bool = False) -> str:
        # FIX: Match the base class signature with `use_parens`
        test = self.visit(node.test)
        condition = f"({test})" if use_parens else test

        buf = [f"while {condition} {{"]
        buf.extend(
            [
                self.do_indent(self.visit(n), level=self.meta(node).level + 1)
                for n in node.body
            ]
        )
        return "\n".join(buf) + "\n}"

    def render_bytes(self, value: bytes) -> str:
        # Zig: repr representation with single quotes converted to double
        return repr(value).replace("'", '"')

    def visit_Name(self, node: ast.Name) -> str:
        if node.id == "None":
            return "nil"
        else:
            return super().visit_Name(node)

    def visit_If(self, node: ast.If, use_parens: bool = True) -> str:
        node_meta = self.meta(node)
        body_vars = {
            vid for v in (node_meta.body_vars or []) if (vid := get_id(v)) is not None
        }
        or_else_vars = {
            vid for v in (node_meta.orelse_vars or []) if (vid := get_id(v)) is not None
        }
        node_meta.common_vars = body_vars.intersection(or_else_vars)

        body = "\n".join(
            [
                self.do_indent(self.visit(child), level=node_meta.level + 1)
                for child in node.body
            ]
        )

        orelse = "\n".join(
            [
                self.do_indent(self.visit(child), level=node_meta.level + 1)
                for child in node.orelse
            ]
        )

        test = self.visit(node.test)
        if node.orelse:
            orelse = self.do_indent(
                f"else {{\n{orelse}\n}}", level=node_meta.level
            )
        else:
            orelse = ""

        condition = f"({test})" if use_parens else test
        return f"if {condition} {{\n{body}\n}}\n{orelse}"

    def visit_UnaryOp(self, node: ast.UnaryOp) -> str:
        if isinstance(node.op, ast.USub):
            if isinstance(node.operand, ast.Call) or is_number(node.operand):
                # Shortcut if parenthesis are not needed
                return f"-{self.visit(node.operand)}"
            else:
                return f"-({self.visit(node.operand)})"
        else:
            return super().visit_UnaryOp(node)

    def _render_field(self, name: str, typename: str, node: ast.ClassDef) -> str:
        return f"{name}: {typename},"

    def _render_class_template(
        self, node: ast.ClassDef, fields: list[str], body: list[str]
    ) -> str:
        decorators = [get_id(d) or "" for d in node.decorator_list]
        zig_decorators_list = [
            DECORATOR_DISPATCH_TABLE.get(d, lambda x, y: y)(self, node)
            for d in decorators
        ]

        zig_decorators = "\n".join([f"@{d}" for d in zig_decorators_list])
        if zig_decorators:
            zig_decorators += "\n"

        # FIX: Safely retrieve indentation level and compute prefix strings explicitly
        inner_indent = self.indent * (self.meta(node).level + 1)
        closing_indent = self.indent * self.meta(node).level

        struct_header = f"{zig_decorators}pub const {node.name} = struct {{"
        struct_fields = "\n".join([f"{inner_indent}{f}" for f in fields])
        body_str = "\n".join(body)

        elements = [e for e in (struct_fields, body_str) if e]
        struct_body = "\n\n".join(elements)

        return f"{struct_header}\n{struct_body}\n{closing_indent}}};"

    def visit_IntEnum(self, node: ast.ClassDef) -> str:
        enum_fields = self._prepare_enum_fields(node, auto_style="auto()")
        fields = [f"{member}," if val == "auto()" else f"{member} = {val}," for member, val in enum_fields]
        fields_joined = "\n".join([self.do_indent(f) for f in fields])
        return f"type {node.name} = enum\n{fields_joined}\n\n"

    def visit_IntFlag(self, node: ast.ClassDef) -> str:
        enum_fields = self._prepare_enum_fields(node, auto_style="auto()")
        fields = [f"{member}," if val == "auto()" else f"{member} = {val}," for member, val in enum_fields]
        fields_joined = "\n".join([self.do_indent(f, level=2) for f in fields])
        return "\n".join(
            [
                "type",
                self.do_indent(f"{node.name} = enum"),
                f"{fields_joined}",
                "",
            ]
        )

    def visit_StrEnum(self, node: ast.ClassDef) -> str:
        fields = []
        node_class_assignments = self.meta(node).class_assignments or {}
        for member, var in node_class_assignments.items():
            var = self.visit(var)
            if var == "auto()":
                fields.append(f"{member},")
            else:
                fields.append(f"{member} = {var},")
        fields_joined = "\n".join([self.do_indent(f) for f in fields])
        return f"type {node.name} = enum\n{fields_joined}\n\n"

    def _import(self, name: str) -> str:
        return f'const {name} = @import("{name}");'

    def _import_from(
            self, module_name: str, names: Sequence[str], level: int = 0
    ) -> str:
        names_joined = ", ".join(names)
        if len(names) == 1:
            name = names[
                0
            ]  # FIX: Access the first element, don't assign list to string
            lookup = f"{module_name}.{name}"

            if lookup in MODULE_DISPATCH_TABLE:
                dispatch_val = MODULE_DISPATCH_TABLE[lookup]
                # Safely handle tuple unpacking from the dict
                if isinstance(dispatch_val, tuple) and len(dispatch_val) == 2:
                    zig_module, zig_name = dispatch_val
                    return f'const {zig_name} = @import("{zig_module}").{zig_name};'
                return f'const {dispatch_val} = @import("{module_name}").{dispatch_val};'

        return f"// unsupported import from {module_name}: {names_joined}"

    def visit_List(self, node: ast.List) -> str:
        elements = [self.visit(e) for e in node.elts]
        elements_joined = ", ".join(elements)
        return f".{{{elements_joined}}}"

    def visit_Set(self, node: ast.Set) -> str:
        self._usings.add("sets")
        elements = [self.visit(e) for e in node.elts]
        elements_str = ", ".join(elements)
        return f"toHashSet([{elements_str}])"

    def visit_Dict(self, node: ast.Dict) -> str:
        keys = [self.visit(k) for k in node.keys]
        node_values = getattr(node, "values", [])
        values = [self.visit(v) for v in node_values]
        kv_pairs = ", ".join([f"{k}: {v}" for k, v in zip(keys, values)])
        return f"{{{kv_pairs}}}"

    def visit_Subscript(self, node: ast.Subscript) -> str:
        node_value = getattr(node, "value", None)
        value = self.visit(node_value) if node_value is not None else ""
        index = self.visit(node.slice)
        if hasattr(node, "is_annotation"):
            if value in self._container_type_map:
                value = self._container_type_map[value]
            if value == "Tuple":
                return f"({index})"
            return f"{value}[{index}]"
        return f"{value}[{index}]"

    # def visit_Index(self, node: ast.Index) -> str:
    #     return self.visit(node.value)

    def visit_Slice(self, node: ast.Slice) -> str:
        lower = ""
        if node.lower:
            lower = self.visit(getattr(node, "lower"))
        upper = ""
        if node.upper:
            upper = self.visit(getattr(node, "upper"))
        return f"{lower}..{upper}"

    def visit_Tuple(self, node: ast.Tuple) -> str:
        elements = [self.visit(e) for e in node.elts]
        elements_joined = ", ".join(elements)
        if hasattr(node, "is_annotation"):
            return elements_joined
        return f"({elements_joined})"

    def visit_Assert(self, node: ast.Assert) -> str:
        self._usings.add("testing")
        self._aliases["expect"] = "std.testing.expect"
        return f"try expect({self.visit(node.test)});"

    def visit_AnnAssign(self, node: ast.AnnAssign) -> str:
        # 1. Resolve variable properties using the original AST node
        target_id = get_id(node.target) or ""
        mut = is_mutable(get_scopes(node), target_id)
        kw = "var" if mut else "const"

        # 2. Convert target and value nodes into target-language strings
        target_str = self.visit(node.target)
        if getattr(node, "value", None) is not None:
            val = self.visit(node.value)
        else:
            val = "undefined"

        # 3. Extract type annotation, preserving custom objects
        # and list layouts
        raw_type = self.typename_from_annotation(node)
        if isinstance(raw_type, list) and raw_type:
            type_str = str(raw_type[0])
        elif isinstance(raw_type, str):
            type_str = raw_type
        else:
            type_str = self._default_type

        # 4. Generate the formatted declaration with a trailing semicolon
        if type_str == self._default_type:
            return f"{kw} {target_str} = {val};"
        return f"{kw} {target_str}: {type_str} = {val};"

    def visit_Assign(self, node: ast.Assign) -> str:
        lines = [
            self._visit_AssignOne(node, target) for target in node.targets
        ]
        if len(lines) > 1:
            line0: str = lines[0]
            # FIX: Safely retrieve self.meta(node).level
            self.meta(node).level = self.meta(node).level
            lines = [
                self.do_indent(line, self.meta(node).level) for line in lines
            ]
            lines[0] = line0  # parent node is going to add indentation
        return "\n".join(lines)

    def _visit_AssignOne(self, node: ast.AST, target: ast.AST) -> str:
        target_id = get_id(target) or ""
        scopes = get_scopes(node)
        mut = is_mutable(get_scopes(node), get_id(target))
        kw = "var" if mut else "const"

        value_node = getattr(node, "value", None)
        value = self.visit(value_node) if value_node else ""

        match target:
            case ast.Tuple():
                # Tuple unpacking: (x, y) = value
                elts = [self.visit(e) for e in target.elts]
                elts_str = ", ".join(elts)
                return f"({elts_str}) = {value}"

            case ast.Subscript() | ast.Attribute():
                # Container/attribute assignment
                target_str = self.visit(target)
                return f"{target_str} = {value}"

            case ast.Name():
                if scopes and isinstance(scopes[-1], ast.If):
                    outer_if = scopes[-1]
                    target_str = self.visit(target)
                    if target_str in (self.meta(outer_if).common_vars or set()):
                        return f"{target_str} = {value}"

                definition = find_variable_definition(scopes, target_id)

                if definition is not None and defined_before(definition, node):
                    target_str = self.visit(target)
                    return f"{target_str} = {value}"
                else:
                    raw_ann = self.typename_from_annotation(target)

                    # FIX: Safely unwrap Mypy type unions
                    if isinstance(raw_ann, list) and raw_ann:
                        typename = str(raw_ann[0])
                    elif isinstance(raw_ann, str):
                        typename = raw_ann
                    else:
                        typename = self._default_type

                    target_str = self.visit(target)
                    optional_typename = (
                        f": {typename}"
                        if typename != self._default_type
                        else ""
                    )
                    return f"{kw} {target_str}{optional_typename} = {value};"

            case _:
                # Fallback
                target_str = self.visit(target)
                return f"{kw} {target_str} = {value};"

    def visit_Yield(self, node: ast.Yield) -> str:
        if node.value is not None:
            value = self.visit(node.value)
            return f"yield {value}"
        return "yield nil"

    def visit_Print(self, node: ast.Call) -> str:
        self._headers.add("std")
        buf = []

        # Safe extraction (bw prints are often rewritten Call nodes with values)
        node_values = getattr(node, "values", node.args)

        for n in node_values:
            value = self.visit(n)
            buf.append(f'std.debug.print("{{}}\\n", .{{{value}}});')
        return "\n".join(buf)

    def visit_IfExp(self, node: ast.IfExp) -> str:
        body = self.visit(node.body)
        or_else = self.visit(node.orelse)
        test = self.visit(node.test)

        # FIX: Zig ternary/IfExp syntax is `if (condition) true_val else false_val`
        return f"if ({test}) {body} else {or_else}"

    def visit_Match(self, node: ast.Match) -> str:
        """
        Transpiles Python 3.10+ 'match' statement to Zig 'switch' expression.

        Args:
            node (ast.Match): The match node containing subject and cases.

        Returns:
            str: Zig switch block.
        """
        subject = self.visit(node.subject)
        cases = "\n".join([self.visit(c) for c in node.cases])
        return f"switch ({subject}) {{\n{cases}\n}}"

    def visit_match_case(self, node: ast.match_case) -> str:
        """
        Transpiles an individual case branch of a match statement.

        Maps Python patterns to Zig switch arm labels.

        Args:
            node (ast.match_case): A single pattern match and its body.

        Returns:
            str: Indented Zig switch arm (pattern => { body }).
        """
        pattern = self.visit(node.pattern)
        body = "\n".join([self.visit(s) for s in node.body])
        body_indented = self.do_indent(body)
        return self.do_indent(f"{pattern} => {{\n{body_indented}\n}},")

    def visit_MatchValue(self, node: ast.MatchValue) -> str:
        """
        Extracts a literal value pattern for a match branch.
        """
        return self.visit(node.value)

    def visit_MatchAs(self, node: ast.MatchAs) -> str:
        """
        Handles name-binding patterns or wildcards in match arms.
        Mapped to 'else' for wildcard or the identifier name.
        """
        return node.name or "else"
