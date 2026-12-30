import os
from bw.config import Config
from bw.language import LanguageSettings
from bw.rewriters import (
    ComplexDestructuringRewriter,
    DocStringToCommentRewriter,
    FStringJoinRewriter,
    ComprehensionRewriter, GeneratorRewriter,
    IgnoredAssignRewriter,
    InferredAnnAssignRewriter,
    LoopElseRewriter,
    PrintBoolRewriter,
    PythonMainRewriter,
    UnpackScopeRewriter,
    WithToBlockTransformer,
)
from typing import Mapping, Optional

from .inference import infer_zig_types
from .rewriters import ZigImplicitConstructor, ZigInferMoveSemantics
from .transpiler import ZigTranspiler


def settings(
        config: Optional[Config] = None,
        env: Mapping[str, str] = os.environ,
) -> LanguageSettings:
    # Build transpiler first to access its properties
    transpiler = ZigTranspiler()

    # -------------------------------------------------------------------------
    # MARK: REWRITERS (Declarative Pipeline)
    # -------------------------------------------------------------------------

    # 1. Standard structural rewriters (pre-inference)
    rewriters = (
        ComplexDestructuringRewriter(transpiler),
        ComprehensionRewriter(transpiler), GeneratorRewriter(transpiler),
        PythonMainRewriter(transpiler),
        FStringJoinRewriter(transpiler),
        DocStringToCommentRewriter(transpiler),
        WithToBlockTransformer(transpiler),
        IgnoredAssignRewriter(transpiler),
        ZigInferMoveSemantics(transpiler),
    )

    # 2. Finalization rewriters (post-inference)
    post_rewriters = (
        PrintBoolRewriter(transpiler),
        # Zig doesn't need StrStrRewriter
        UnpackScopeRewriter(transpiler),
        LoopElseRewriter(transpiler),
        InferredAnnAssignRewriter(transpiler),
        ZigImplicitConstructor(),
    )

    return LanguageSettings(
        transpiler=transpiler,
        ext=".zig",
        display_name="Zig",
        formatter=(
            "zig",
            "fmt",
        ),
        rewriters=rewriters,
        transformers=(infer_zig_types,),
        post_rewriters=post_rewriters,
        indent="  ",
    )
