@AGENTS.md

## Claude Code

- Ambiente de desenvolvimento: Windows; o shell padrão é PowerShell 5.1 (sem `&&`). Use `uv run ...` para tudo que precisa do ambiente virtual.
- Aqui `uv run pytest` falha com "uv trampoline failed to canonicalize script path"; use `uv run python -m pytest`.
- O `ormsgpack` (LangGraph) chegou a ser bloqueado pelo Smart App Control nesta máquina; desde 2026-12-15 importa normalmente. Se voltar a falhar com `DLL load failed`, valide de ponta a ponta no WSL ou diga que a verificação ficou só nos testes.
- A chave da Groq fica só no `.env` local: a avaliação com LLM (`scripts/avaliar.py`) roda aqui, nunca no GitHub Actions.
