# Versão única do projeto: o pyproject.toml (dynamic) e a API leem daqui.
# Releases marcadas com tags vX.Y.Z (ver CHANGELOG.md).
__version__ = "0.6.0"


def main() -> None:
    from agents.agent import main as run_agent

    run_agent()


if __name__ == "__main__":
    main()
