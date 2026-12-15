@AGENTS.md

## Claude Code

- Ambiente de desenvolvimento: Windows; o shell padrão é PowerShell 5.1 (sem `&&`). Use `uv run ...` para tudo que precisa do ambiente virtual.
- Aqui `uv run pytest` falha com "uv trampoline failed to canonicalize script path"; use `uv run python -m pytest`.
- A API real não consegue chamar o LLM nesta máquina enquanto o `ormsgpack` estiver bloqueado pelo Smart App Control; para validar de ponta a ponta, use WSL ou Docker, ou diga que a verificação ficou só nos testes.
