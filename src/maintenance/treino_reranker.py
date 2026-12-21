"""Dados de treino do reranker ajustado (fase 2, item 4; decisões em docs/adr/).

Etapa 1 (`gerar`): um LLM lê cada seção dos documentos indexáveis e escreve perguntas
sintéticas com a resposta curta copiada literalmente do texto. O gerador nunca vê o
conjunto de avaliação; perguntas quase idênticas a ele (cosseno >= 0,85) são
descartadas para não vazar. As etapas seguintes (positivo no chunking adotado,
negativos difíceis, divisão por trecho) ficam em `montar_pares`.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from processing.lexical import normalizar

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PASTA = PROJECT_ROOT / "data" / "treino_reranker"
PROMPT_GERADOR = Path(__file__).resolve().parent / "prompts" / "gerar_perguntas_v1.md"
LIMIAR_VAZAMENTO = 0.85
# Unidade de geração: a seção inteira (até 2000 caracteres), independente do chunking.
MAX_CHARS_SECAO = 2000


class PerguntaGerada(BaseModel):
    pergunta: str = Field(description="Pergunta que um usuário faria.")
    resposta_curta: str = Field(description="Trecho literal do texto que responde à pergunta.")


class PerguntasGeradas(BaseModel):
    perguntas: list[PerguntaGerada] = Field(default_factory=list)


@dataclass(slots=True)
class Secao:
    id: str
    arquivo: str
    secao: str | None
    texto: str


@dataclass(slots=True)
class PerguntaSintetica:
    id: str
    secao_id: str
    arquivo: str
    secao: str | None
    pergunta: str
    resposta_curta: str


def secoes(documentos: Path) -> list[Secao]:
    """Seções dos arquivos indexáveis, com o mesmo pipeline de extração e limpeza."""
    from processing.pipeline import processar_documento
    from processing.store.indexing import arquivos_indexaveis

    resultado = []
    for path in arquivos_indexaveis(documentos):
        chunks = processar_documento(
            path, enable_ocr=False, max_chars=MAX_CHARS_SECAO, overlap_chars=0
        )
        for n, chunk in enumerate(chunks):
            secao = chunk.metadata.get("section_title") or None
            chave = f"{path.name}|{n}|{chunk.text}"
            resultado.append(
                Secao(
                    id=hashlib.sha256(chave.encode("utf-8")).hexdigest()[:12],
                    arquivo=path.name,
                    secao=secao,
                    texto=chunk.text,
                )
            )
    return resultado


def versao_prompt(path: Path = PROMPT_GERADOR) -> dict[str, str]:
    return {"arquivo": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()[:12]}


def montar_prompt(secao: Secao, quantidade: int = 5, path: Path = PROMPT_GERADOR) -> str:
    return path.read_text(encoding="utf-8").format(
        quantidade=quantidade, arquivo=secao.arquivo, secao=secao.secao or "—", texto=secao.texto
    )


def literal(resposta: str, texto: str) -> bool:
    """A resposta curta aparece no texto (sem caixa, acento nem pontuação)?"""
    alvo = normalizar(resposta)
    return bool(alvo) and alvo in normalizar(texto)


def filtrar(
    brutas: Iterable[tuple[Secao, PerguntaGerada]],
    perguntas_avaliacao: list[str],
    similaridade: Callable[[list[str], list[str]], list[list[float]]],
    limiar: float = LIMIAR_VAZAMENTO,
) -> tuple[list[PerguntaSintetica], dict[str, Any]]:
    """Aplica os filtros e devolve as perguntas aceitas e a contagem de cada descarte.

    `similaridade(a, b)` devolve a matriz de cosseno entre as listas `a` e `b`.
    """
    contagem = {"geradas": 0, "sem_resposta_literal": 0, "duplicadas": 0, "vazamento": 0}
    candidatas: list[tuple[Secao, PerguntaGerada]] = []
    vistas: set[str] = set()
    for secao, gerada in brutas:
        contagem["geradas"] += 1
        if not literal(gerada.resposta_curta, secao.texto):
            contagem["sem_resposta_literal"] += 1
            continue
        chave = normalizar(gerada.pergunta)
        if chave in vistas:
            contagem["duplicadas"] += 1
            continue
        vistas.add(chave)
        candidatas.append((secao, gerada))

    descartadas: list[dict[str, Any]] = []
    aceitas: list[PerguntaSintetica] = []
    matriz = (
        similaridade([g.pergunta for _, g in candidatas], perguntas_avaliacao)
        if candidatas and perguntas_avaliacao
        else [[] for _ in candidatas]
    )
    for (secao, gerada), linha in zip(candidatas, matriz, strict=True):
        maior = max(linha, default=0.0)
        if maior >= limiar:
            contagem["vazamento"] += 1
            descartadas.append(
                {
                    "pergunta": gerada.pergunta,
                    "parecida_com": perguntas_avaliacao[linha.index(maior)],
                    "cosseno": round(maior, 3),
                }
            )
            continue
        aceitas.append(
            PerguntaSintetica(
                id=f"sin-{len(aceitas) + 1:04d}",
                secao_id=secao.id,
                arquivo=secao.arquivo,
                secao=secao.secao,
                pergunta=gerada.pergunta.strip(),
                resposta_curta=gerada.resposta_curta.strip(),
            )
        )
    contagem["aceitas"] = len(aceitas)
    contagem["exemplos_vazamento"] = descartadas
    return aceitas, contagem


def ler_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(linha) for linha in path.read_text(encoding="utf-8").splitlines() if linha]


def gravar_jsonl(path: Path, itens: Iterable[Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    linhas = [
        json.dumps(asdict(i) if hasattr(i, "__dataclass_fields__") else i, ensure_ascii=False)
        for i in itens
    ]
    path.write_text("\n".join(linhas) + ("\n" if linhas else ""), encoding="utf-8")


# ------------------------------------------------- pares: positivo, negativos, divisão


def id_trecho(metadata: dict[str, Any]) -> str:
    """Identificador estável de um trecho indexado: `arquivo#chunk_index`."""
    return f"{metadata.get('source_file')}#{metadata.get('chunk_index')}"


@dataclass(slots=True)
class Par:
    id: str
    split: str
    pergunta: str
    resposta_curta: str
    arquivo: str
    secao: str | None
    positivo: dict[str, Any]
    negativos: list[dict[str, Any]]


def mapear_positivo(
    pergunta: PerguntaSintetica, trechos: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """Trecho do mesmo arquivo que contém a resposta curta, preferindo a mesma seção."""
    candidatos = [
        t
        for t in trechos
        if t["arquivo"] == pergunta.arquivo and literal(pergunta.resposta_curta, t["texto"])
    ]
    mesma_secao = [t for t in candidatos if t.get("secao") == pergunta.secao]
    escolhidos = mesma_secao or candidatos
    return escolhidos[0] if escolhidos else None


def negativos_dificeis(
    candidatos: list[dict[str, Any]],
    positivo_id: str,
    resposta: str,
    maximo: int = 4,
    topo: int = 10,
) -> list[dict[str, Any]]:
    """Os mais bem colocados do pipeline atual que não são o positivo nem contêm a resposta.

    Tirar quem contém a resposta evita falsos negativos: o preço do Pro, por exemplo,
    está no FAQ, na base, no CSV e nos termos, e todos esses trechos são corretos.
    """
    return [
        c for c in candidatos[:topo] if c["id"] != positivo_id and not literal(resposta, c["texto"])
    ][:maximo]


def dividir(
    grupos: dict[str, str],
    proporcoes: tuple[float, float, float] = (0.7, 0.15, 0.15),
    semente: int = 42,
) -> dict[str, str]:
    """Divide grupos (trechos positivos) em treino/validacao/teste, estratificado por arquivo.

    `grupos` mapeia o id do trecho para o arquivo. Todas as perguntas de um trecho
    caem no mesmo lado, para o teste medir trechos que o modelo nunca viu.
    """
    import random

    por_arquivo: dict[str, list[str]] = {}
    for grupo, arquivo in sorted(grupos.items()):
        por_arquivo.setdefault(arquivo, []).append(grupo)
    gerador = random.Random(semente)
    divisao: dict[str, str] = {}
    for arquivo in sorted(por_arquivo):
        ids = por_arquivo[arquivo]
        gerador.shuffle(ids)
        n_val = round(len(ids) * proporcoes[1])
        n_teste = round(len(ids) * proporcoes[2])
        for posicao, grupo in enumerate(ids):
            if posicao < n_teste:
                divisao[grupo] = "teste"
            elif posicao < n_teste + n_val:
                divisao[grupo] = "validacao"
            else:
                divisao[grupo] = "treino"
    return divisao


def montar_pares(
    perguntas: list[PerguntaSintetica],
    trechos: list[dict[str, Any]],
    candidatos_de: Callable[[str], list[dict[str, Any]]],
    semente: int = 42,
) -> tuple[list[Par], dict[str, Any]]:
    """Positivo no chunking do índice, negativos difíceis e divisão por trecho."""
    contagem = {"perguntas": len(perguntas), "sem_positivo": 0, "sem_negativos": 0}
    mapeadas = []
    for pergunta in perguntas:
        positivo = mapear_positivo(pergunta, trechos)
        if positivo is None:
            contagem["sem_positivo"] += 1
            continue
        mapeadas.append((pergunta, positivo))

    divisao = dividir({pos["id"]: pos["arquivo"] for _, pos in mapeadas}, semente=semente)
    pares = []
    for pergunta, positivo in mapeadas:
        negativos = negativos_dificeis(
            candidatos_de(pergunta.pergunta), positivo["id"], pergunta.resposta_curta
        )
        if not negativos:
            contagem["sem_negativos"] += 1
            continue
        pares.append(
            Par(
                id=pergunta.id,
                split=divisao[positivo["id"]],
                pergunta=pergunta.pergunta,
                resposta_curta=pergunta.resposta_curta,
                arquivo=pergunta.arquivo,
                secao=pergunta.secao,
                positivo=positivo,
                negativos=negativos,
            )
        )
    for split in ("treino", "validacao", "teste"):
        contagem[f"pares_{split}"] = sum(p.split == split for p in pares)
        contagem[f"trechos_{split}"] = len({p.positivo["id"] for p in pares if p.split == split})
    return pares, contagem


# ------------------------------------------------------------------------- treino


def mrr_pares(pontuar: Callable[[list[tuple[str, str]]], list[float]], pares: list[Par]) -> float:
    """MRR do positivo entre ele e os seus negativos difíceis (a tarefa do reranker)."""
    if not pares:
        return 0.0
    total = 0.0
    for par in pares:
        textos = [par.positivo["texto"], *(n["texto"] for n in par.negativos)]
        scores = pontuar([(par.pergunta, t) for t in textos])
        posicao = 1 + sum(s > scores[0] for s in scores[1:])
        total += 1 / posicao
    return total / len(pares)


def exemplos_bce(pares: list[Par]) -> list[tuple[str, str, float]]:
    """(pergunta, trecho, rótulo): 1 para o positivo, 0 para cada negativo."""
    exemplos = []
    for par in pares:
        exemplos.append((par.pergunta, par.positivo["texto"], 1.0))
        exemplos.extend((par.pergunta, n["texto"], 0.0) for n in par.negativos)
    return exemplos


def treinar(
    modelo_base: str,
    treino: list[Par],
    validacao: list[Par],
    destino: Path,
    *,
    epocas: int = 2,
    taxa: float = 2e-5,
    lote: int = 16,
    semente: int = 42,
) -> list[dict[str, Any]]:
    """Ajuste fino do cross-encoder com BCE num laço de PyTorch.

    O modelo é carregado, pontuado e salvo pelo `CrossEncoder` do sentence-transformers;
    a otimização é um laço explícito porque o `CrossEncoderTrainer` depende do pacote
    `datasets`, que importa o pandas, cuja DLL o Smart App Control bloqueia nesta máquina
    (docs/adr/0004). Guarda o checkpoint com o maior MRR na validação; a época 0 é o
    modelo original, então o resultado nunca é pior que ele na validação.
    """
    import random

    import torch
    from sentence_transformers import CrossEncoder

    random.seed(semente)
    torch.manual_seed(semente)
    modelo = CrossEncoder(modelo_base)
    rede, tokenizer = modelo.model, modelo.tokenizer

    def pontuar(pares_texto: list[tuple[str, str]]) -> list[float]:
        return [float(s) for s in modelo.predict(pares_texto, show_progress_bar=False)]

    exemplos = exemplos_bce(treino)
    passos = epocas * ((len(exemplos) + lote - 1) // lote)
    otimizador = torch.optim.AdamW(rede.parameters(), lr=taxa, weight_decay=0.01)
    aquecimento = max(1, round(passos * 0.1))
    agenda = torch.optim.lr_scheduler.LambdaLR(
        otimizador,
        lambda passo: min(
            (passo + 1) / aquecimento, max(0.0, (passos - passo) / (passos - aquecimento))
        ),
    )
    perda = torch.nn.BCEWithLogitsLoss()

    historico = [{"epoca": 0, "perda": None, "mrr_validacao": mrr_pares(pontuar, validacao)}]
    melhor = historico[0]["mrr_validacao"]
    modelo.save(str(destino))
    for epoca in range(1, epocas + 1):
        random.shuffle(exemplos)
        rede.train()
        perdas = []
        for inicio in range(0, len(exemplos), lote):
            bloco = exemplos[inicio : inicio + lote]
            entrada = tokenizer(
                [q for q, _, _ in bloco],
                [t for _, t, _ in bloco],
                padding=True,
                truncation=True,
                max_length=512,
                return_tensors="pt",
            )
            logits = rede(**entrada).logits.view(-1)
            valor = perda(logits, torch.tensor([r for _, _, r in bloco]))
            valor.backward()
            otimizador.step()
            agenda.step()
            otimizador.zero_grad()
            perdas.append(valor.item())
        rede.eval()
        mrr = mrr_pares(pontuar, validacao)
        historico.append(
            {"epoca": epoca, "perda": round(sum(perdas) / len(perdas), 4), "mrr_validacao": mrr}
        )
        if mrr > melhor:
            melhor = mrr
            modelo.save(str(destino))
    for item in historico:
        item["escolhida"] = item["mrr_validacao"] == melhor and all(
            h["mrr_validacao"] < melhor for h in historico if h["epoca"] < item["epoca"]
        )
    return historico
