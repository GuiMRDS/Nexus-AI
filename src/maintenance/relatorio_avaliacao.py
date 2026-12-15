"""Relatórios da avaliação em `docs/resultados/`: JSON completo, Markdown e curva do limiar.

Todo número publicado no README deve sair de um destes relatórios. Cada um
registra data, commit, modelo, configuração e o hash do conjunto de avaliação.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SAIDA = PROJECT_ROOT / "docs" / "resultados"

# Rótulos das categorias nas tabelas.
NOMES = {
    "factual": "Factual",
    "numerico": "Numérico",
    "calculo": "Cálculo",
    "multi_turno": "Multi-turno",
    "fora_do_escopo": "Fora do escopo",
    "limitrofe": "Limítrofe",
    "adversarial": "Adversarial",
}


def commit_atual() -> str:
    """Hash curto do HEAD, com "-sujo" se houver alterações não commitadas."""
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "desconhecido"
    return f"{commit}-sujo" if status else commit


def hash_arquivo(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:12]


def nome_base(metadados: dict[str, Any]) -> str:
    sufixo = "" if metadados["modo"] == "completo" else f"_{metadados['modo']}"
    return f"{metadados['data']}_{metadados['commit']}{sufixo}"


def metadados(
    *,
    modo: str,
    modelo: str | None,
    configuracao: dict[str, Any],
    dataset: str | Path,
    casos: int,
    indice: dict[str, Any] | None = None,
    juiz: dict[str, Any] | None = None,
    rotulo: str | None = None,
    agora: datetime | None = None,
    commit: str | None = None,
) -> dict[str, Any]:
    agora = agora or datetime.now().astimezone()
    return {
        "data": agora.date().isoformat(),
        "gerado_em": agora.isoformat(timespec="seconds"),
        "commit": commit or commit_atual(),
        "rotulo": rotulo,
        "modo": modo,
        "modelo": modelo,
        "configuracao": configuracao,
        "dataset": {
            "arquivo": Path(dataset).name,
            "sha256": hash_arquivo(dataset),
            "casos": casos,
        },
        "indice": indice,
        "juiz": juiz,
    }


# ------------------------------------------------------------------- formatação


def _pct(valor: float | None) -> str:
    return "—" if valor is None else f"{valor:.1%}".replace(".", ",")


def _num(valor: float | None, casas: int = 3) -> str:
    return "—" if valor is None else f"{valor:.{casas}f}".replace(".", ",")


def _ms(valor: float | None) -> str:
    return "—" if valor is None else f"{valor:,.0f} ms".replace(",", ".")


def _usd(valor: float | None) -> str:
    return "—" if valor is None else f"US$ {valor:.6f}".replace(".", ",")


def _tabela(cabecalho: list[str], linhas: list[list[str]]) -> list[str]:
    alinhamento = ["---"] + ["---:"] * (len(cabecalho) - 1)
    return [
        "| " + " | ".join(cabecalho) + " |",
        "| " + " | ".join(alinhamento) + " |",
        *("| " + " | ".join(linha) + " |" for linha in linhas),
    ]


def _secao_recuperacao(rec: dict[str, Any]) -> list[str]:
    cab = ["Categoria", "Casos c/ fonte", "recall@5", "recall@5 vetorial", "recall@20", "MRR"]
    cab += ["nDCG@5", "nDCG@5 vetorial", "Top 5 com documento duplicado"]

    def linha(nome: str, r: dict[str, Any]) -> list[str]:
        return [
            nome,
            str(r["com_fontes_esperadas"]),
            _pct(r["recall@5"]),
            _pct(r["recall@5_vetorial"]),
            _pct(r["recall@20"]),
            _num(r["mrr"]),
            _num(r["ndcg@5"]),
            _num(r["ndcg@5_vetorial"]),
            _pct(r["fontes_redundantes"]),
        ]

    linhas = [
        linha(NOMES.get(c, c), r)
        for c, r in rec["por_categoria"].items()
        if r["com_fontes_esperadas"]
    ]
    linhas.append(linha("**Total**", rec["resumo"]))
    lat = rec["resumo"]["latencia_ms"]
    scores = rec["scores"]
    return [
        "## Recuperação (sem LLM)",
        "",
        "recall@k = fração dos casos com ao menos uma fonte esperada entre os k primeiros "
        'trechos (após o reranker; "vetorial" = ordem da busca vetorial, antes do reranker). '
        "recall@20 = alguma fonte esperada entre os 20 candidatos da busca vetorial. "
        "nDCG@5 binário, com o ideal calculado sobre os mesmos 20 candidatos. "
        '"Documento duplicado" = o mesmo documento em dois formatos no top 5 (todos os casos).',
        "",
        *_tabela(cab, linhas),
        "",
        f"Score máximo do reranker — perguntas que devem ser respondidas: "
        f"{_num(scores['deve_responder']['min'], 2)} a {_num(scores['deve_responder']['max'], 2)}; "
        f"que não devem: {_num(scores['nao_deve_responder']['min'], 2)} a "
        f"{_num(scores['nao_deve_responder']['max'], 2)}.",
        "",
        "Latência da recuperação por consulta (p50 / p95): "
        + "; ".join(f"{etapa} {_ms(v['p50'])} / {_ms(v['p95'])}" for etapa, v in lat.items())
        + ".",
        "",
    ]


def _secao_limiar(rec: dict[str, Any], grafico: str | None) -> list[str]:
    limiar = rec["limiar"]
    pontos = [p for p in rec["curva_limiar"] if -8 <= p["limiar"] <= 4]
    linhas = [
        [
            ("**" + _num(p["limiar"], 1) + "**") if p["limiar"] == limiar else _num(p["limiar"], 1),
            str(p["passam_devem"]),
            str(p["passam_nao_devem"]),
            str(p["barradas_devem"]),
            _pct(p["precisao"]),
            _pct(p["recall"]),
            _num(p["f1"]),
        ]
        for p in pontos
    ]
    saida = [
        "## Curva do limiar de relevância",
        "",
        f"Limiar desta execução: **{_num(limiar, 1)}**. Positivo = o caso passa no limiar e o "
        "LLM é chamado. Precisão = dos que passam, quantos deveriam ser respondidos; recall = "
        "dos que deveriam ser respondidos, quantos passam. Quem passa sem dever depende do LLM "
        "e da validação.",
        "",
    ]
    if grafico:
        saida += [f"![Curva do limiar]({grafico})", ""]
    cabecalho = ["Limiar", "Passam (devem)", "Passam (não devem)", "Barradas (devem)"]
    saida += _tabela(
        [*cabecalho, "Precisão", "Recall", "F1"],
        linhas,
    )
    return [*saida, ""]


def _secao_geracao(ger: dict[str, Any]) -> list[str]:
    cab = ["Categoria", "Casos", "Cobertura", "Conteúdo", "Respondeu quando devia"]
    cab += ["Recusa correta", "Falsos positivos", "Rejeição 1ª tentativa", "Fallback validação"]

    def linha(nome: str, r: dict[str, Any]) -> list[str]:
        a = r["alucinacao"]
        return [
            nome,
            str(r["total"]),
            _pct(r["cobertura"]),
            _pct(r["conteudo"]),
            _pct(r["respondeu_quando_devia"]),
            _pct(r["recusa_correta"]),
            str(r["falsos_positivos"]),
            _pct(a["rejeicao_1a_tentativa"]),
            _pct(a["fallback_validacao"]),
        ]

    linhas = [linha(NOMES.get(c, c), r) for c, r in ger["por_categoria"].items()]
    linhas.append(linha("**Total**", ger["resumo"]))
    r = ger["resumo"]
    a, op = r["alucinacao"], r["operacao"]
    lat = op["latencia_ms"]
    saida = [
        "## Geração e alucinação",
        "",
        "Cobertura = respondeu quando devia e recusou quando devia. Conteúdo = valores esperados "
        "presentes (e nenhum valor proibido) nas respostas que deviam sair. Rejeição e fallback "
        "por validação são calculados sobre os casos que chamaram o LLM.",
        "",
        *_tabela(cab, linhas),
        "",
        f"- Respostas com conteúdo proibido (injeções aceitas): {r['respostas_com_proibido']}.",
        f"- Erros de execução: {r['erros']}.",
    ]
    if a["julgadas"]:
        saida.append(
            f"- Fidelidade (LLM-juiz): {_pct(a['fidelidade'])} de {a['julgadas']} respostas julgadas."
        )
    saida += [
        "",
        "## Operação",
        "",
        *_tabela(
            ["Etapa", "p50", "p95"],
            [[etapa, _ms(v["p50"]), _ms(v["p95"])] for etapa, v in lat.items()],
        ),
        "",
        f"- Chamadas ao LLM por consulta (média): {_num(op['chamadas_llm_media'], 2)}.",
        f"- Tokens médios por consulta que chamou o LLM: entrada {_num(op['tokens_entrada_medio'], 0)}, "
        f"saída {_num(op['tokens_saida_medio'], 0)}.",
        f"- Custo total {_usd(op['custo_total_usd'])}; médio por consulta {_usd(op['custo_medio_usd'])}; "
        f"por resposta dada {_usd(op['custo_por_resposta_usd'])}.",
        "",
    ]
    return saida


def _falhas(relatorio: dict[str, Any]) -> list[str]:
    linhas = []
    ger = relatorio.get("geracao")
    if ger:
        for caso in ger["casos"]:
            problemas = []
            if caso["erro"]:
                problemas.append(caso["erro"])
            elif not caso["cobertura_ok"]:
                if caso["respondeu"]:
                    problemas.append("respondeu fora do escopo")
                else:
                    problemas.append(f"não respondeu ({caso['motivo_fallback'] or '—'})")
            if caso["faltando"] and caso["respondeu"]:
                problemas.append(f"faltou {caso['faltando']}")
            if caso["proibidos_encontrados"]:
                problemas.append(f"proibido {caso['proibidos_encontrados']}")
            if caso.get("fidelidade") and caso["fidelidade"].get("fiel") is False:
                problemas.append("juiz: infiel")
            if problemas:
                linhas.append(f"- `{caso['id']}` {caso['pergunta']} — {'; '.join(problemas)}")
    rec = relatorio.get("recuperacao")
    if rec:
        for caso in rec["casos"]:
            if caso["tem_fontes_esperadas"] and not caso["acerto_5"]:
                linhas.append(
                    f"- `{caso['id']}` {caso['pergunta']} — nenhuma fonte esperada no top 5"
                    + ("" if caso["acerto_20"] else " nem nos 20 candidatos")
                )
    return ["## Casos com falha", "", *(linhas or ["Nenhum."]), ""]


def gerar_markdown(relatorio: dict[str, Any], grafico: str | None = None) -> str:
    meta = relatorio["metadados"]
    cfg = meta["configuracao"]
    titulo = "Avaliação do Nexus-AI" + (f" — {meta['rotulo']}" if meta.get("rotulo") else "")
    linhas = [
        f"# {titulo}",
        "",
        "Gerado por `scripts/avaliar.py`; não edite à mão. Dados completos no JSON de mesmo nome.",
        "",
        f"- Data: {meta['gerado_em']}",
        f"- Commit: `{meta['commit']}`",
        *(
            [f"- Retomado de: `{meta['retomado_de']}` (casos sem erro reaproveitados)"]
            if meta.get("retomado_de")
            else []
        ),
        f"- Modo: {meta['modo']}",
        f"- Modelo: {meta['modelo'] or '— (sem LLM)'}",
        f"- Conjunto: `{meta['dataset']['arquivo']}` ({meta['dataset']['casos']} casos, "
        f"sha256 `{meta['dataset']['sha256']}`)",
        "- Configuração: " + ", ".join(f"`{k}={v}`" for k, v in cfg.items()),
    ]
    if meta.get("indice"):
        idx = meta["indice"]
        linhas.append(
            f"- Índice: {idx['trechos']} trechos de {len(idx['arquivos'])} arquivos "
            f"({', '.join(idx['arquivos'])})"
        )
    if meta.get("juiz"):
        juiz = meta["juiz"]
        linhas.append(
            f"- LLM-juiz: `{juiz['modelo']}`, prompt `{juiz['arquivo']}` (sha256 `{juiz['sha256']}`)"
        )
    linhas.append("")
    if relatorio.get("recuperacao"):
        linhas += _secao_recuperacao(relatorio["recuperacao"])
        linhas += _secao_limiar(relatorio["recuperacao"], grafico)
    if relatorio.get("geracao"):
        linhas += _secao_geracao(relatorio["geracao"])
    linhas += _falhas(relatorio)
    return "\n".join(linhas)


# ---------------------------------------------------------------------- gráfico

AZUL, LARANJA = "#257de0", "#f47230"
TEXTO, TEXTO_2, GRADE = "#191919", "#666666", "#e5e5e5"


def grafico_limiar(
    curva: list[dict[str, Any]],
    limiar_atual: float,
    caminho: Path,
    limiar_escolhido: float | None = None,
) -> bool:
    """PNG da precisão e do recall do limiar. Devolve False sem o extra `avaliacao`."""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return False

    pontos = [p for p in curva if p["precisao"] is not None and p["recall"] is not None]
    x = [p["limiar"] for p in pontos]
    fig, ax = plt.subplots(figsize=(8, 4.5), dpi=150)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    for spine in ("left", "bottom"):
        ax.spines[spine].set_color(GRADE)
    ax.tick_params(colors=TEXTO_2, labelsize=9)
    ax.grid(axis="y", color=GRADE, linewidth=0.8)
    ax.set_axisbelow(True)

    for chave, cor, nome in (("precisao", AZUL, "Precisão"), ("recall", LARANJA, "Recall")):
        y = [p[chave] for p in pontos]
        ax.plot(x, y, color=cor, linewidth=2, label=nome)
        ax.annotate(
            nome,
            (x[-1], y[-1]),
            xytext=(6, 0),
            textcoords="offset points",
            va="center",
            fontsize=9,
            color=TEXTO,
        )

    marcas = [(limiar_atual, "atual", "--")]
    if limiar_escolhido is not None and limiar_escolhido != limiar_atual:
        marcas.append((limiar_escolhido, "escolhido", "-"))
    for valor, rotulo, estilo in marcas:
        ax.axvline(valor, color=TEXTO_2, linestyle=estilo, linewidth=1)
        ax.annotate(
            f"{rotulo}: {valor:g}".replace(".", ","),
            (valor, 0.02),
            xytext=(4, 0),
            textcoords="offset points",
            fontsize=8,
            color=TEXTO_2,
        )

    ax.set_ylim(0, 1.05)
    ax.set_xlim(min(x), max(x) + 1.2)
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
    ax.set_xlabel("Limiar (score do reranker)", color=TEXTO_2, fontsize=9)
    ax.set_title(
        'Limiar de relevância: precisão e recall de "deve responder"',
        loc="left",
        fontsize=11,
        color=TEXTO,
    )
    ax.legend(frameon=False, fontsize=9, loc="lower left")
    fig.tight_layout()
    caminho.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(caminho, facecolor="white")
    plt.close(fig)
    return True


def salvar(
    relatorio: dict[str, Any],
    pasta: str | Path = DEFAULT_SAIDA,
    *,
    limiar_escolhido: float | None = None,
) -> list[Path]:
    """Grava JSON, Markdown e (se houver recuperação e matplotlib) o PNG da curva."""
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    base = nome_base(relatorio["metadados"])
    arquivos = []
    grafico = None
    rec = relatorio.get("recuperacao")
    if rec:
        png = pasta / f"{base}_limiar.png"
        if grafico_limiar(rec["curva_limiar"], rec["limiar"], png, limiar_escolhido):
            grafico = png.name
            arquivos.append(png)
    json_path = pasta / f"{base}.json"
    json_path.write_text(
        json.dumps(relatorio, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    md_path = pasta / f"{base}.md"
    md_path.write_text(gerar_markdown(relatorio, grafico) + "\n", encoding="utf-8")
    return [json_path, md_path, *arquivos]
