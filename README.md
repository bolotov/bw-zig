# Zig Transpiler for [band-wagon](https://github.com/bolotov/band-wagon)

Transpiles Python AST to Zig code.

## Entry-Point & Script Strategy
- **Pattern B (Explicit Entry)**: Executables emitted with `pub fn main()`.

## LanguageTraits Configuration
- `static_separator`: `"."`
- `import_separator`: `"."`
- `list_methods`: `{"append": "append"}`

## Build & Tooling
- Compiler: `zig build` / `zig run`
- Formatter: `zig fmt`
