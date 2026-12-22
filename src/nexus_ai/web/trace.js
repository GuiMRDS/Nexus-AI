// Página de trace (/trace?id=<interacao_id>): estágios, tempos e ferramentas de uma interação.
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const fmtMs = (v) =>
    v == null ? "—" : v.toLocaleString("pt-BR", { maximumFractionDigits: v < 10 ? 1 : 0 });
  const fmtNum = (v) => (v == null ? "—" : v.toLocaleString("pt-BR"));
  const fmtUsd = (v) =>
    v == null
      ? "—"
      : "US$ " + v.toLocaleString("pt-BR", { minimumFractionDigits: 6, maximumFractionDigits: 6 });

  function esc(text) {
    const div = document.createElement("div");
    div.textContent = String(text);
    return div.innerHTML;
  }

  function attrsText(attrs) {
    return Object.entries(attrs || {})
      .map(([k, v]) => {
        if (typeof v !== "number") return `${k}: ${v}`;
        return `${k}: ${k.startsWith("custo") ? fmtUsd(v) : fmtMs(v)}`;
      })
      .join("\n");
  }

  /** Ordena os spans em árvore (pai antes dos filhos, irmãos pelo início) e calcula a profundidade. */
  function tree(spans) {
    const children = new Map();
    for (const span of spans) {
      const key = span.pai || "";
      if (!children.has(key)) children.set(key, []);
      children.get(key).push(span);
    }
    const out = [];
    const visit = (key, depth) => {
      const list = (children.get(key) || []).sort((a, b) => a.inicio_ms - b.inicio_ms);
      for (const span of list) {
        out.push({ span, depth });
        visit(span.id, depth + 1);
      }
    };
    visit("", 0);
    return out;
  }

  function renderTiles(data) {
    const trace = data.trace || {};
    const tiles = [
      ["Modo", trace.modo || "—"],
      ["Latência", `${fmtMs(data.latencia_ms)} ms`],
      ["Chamadas ao LLM", fmtNum(data.chamadas_llm)],
      ["Tentativas", fmtNum(trace.tentativas_llm)],
      ["Tokens", `${fmtNum(data.tokens_entrada)} / ${fmtNum(data.tokens_saida)}`],
      ["Custo", fmtUsd(data.custo_usd)],
      ["Resultado", data.encontrou_resposta ? "respondeu" : data.motivo_fallback || "fallback"],
    ];
    $("tiles").innerHTML = tiles
      .map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`)
      .join("");
  }

  function renderWaterfall(rows) {
    const total = Math.max(1, ...rows.map(({ span }) => span.inicio_ms + (span.duracao_ms || 0)));
    $("waterfall").innerHTML = rows
      .map(({ span, depth }, i) => {
        const left = (Math.max(0, span.inicio_ms) / total) * 100;
        const width = ((span.duracao_ms || 0) / total) * 100;
        const kind = span.atributos?.erro ? "error" : depth === 0 ? "root" : "";
        return `<div class="row" tabindex="0" data-i="${i}">
          <span class="row-name" style="padding-left:${depth * 14}px">${esc(span.nome)}</span>
          <span class="track"><span class="bar ${kind}" style="left:${left}%;width:${width}%"></span></span>
          <span class="row-ms">${fmtMs(span.duracao_ms)} ms</span>
        </div>`;
      })
      .join("");

    const tip = $("tooltip");
    const show = (el, x, y) => {
      const { span } = rows[Number(el.dataset.i)];
      tip.textContent = `${span.nome} · ${fmtMs(span.duracao_ms)} ms\n${attrsText(span.atributos)}`;
      tip.hidden = false;
      tip.style.left = `${Math.min(x + 14, window.innerWidth - tip.offsetWidth - 8)}px`;
      tip.style.top = `${y + 14}px`;
    };
    for (const el of $("waterfall").querySelectorAll(".row")) {
      el.addEventListener("mousemove", (e) => show(el, e.clientX, e.clientY));
      el.addEventListener("focus", () => {
        const r = el.getBoundingClientRect();
        show(el, r.left + 240, r.bottom);
      });
      el.addEventListener("mouseleave", () => (tip.hidden = true));
      el.addEventListener("blur", () => (tip.hidden = true));
    }
  }

  function renderTools(tools) {
    if (!tools || !tools.length) {
      $("tools").innerHTML =
        '<p class="empty">Nenhuma ferramenta usada (cadeia fixa ou resposta direta).</p>';
      return;
    }
    $("tools").innerHTML = `<table class="table">
      <thead><tr><th scope="col">#</th><th scope="col">Ferramenta</th><th scope="col">Argumentos</th>
      <th scope="col" class="num">ms</th><th scope="col">Resultado</th></tr></thead>
      <tbody>${tools
        .map(
          (t, i) => `<tr><td>${i + 1}</td><td>${esc(t.nome)}</td>
          <td class="attrs">${esc(JSON.stringify(t.argumentos))}</td>
          <td class="num">${fmtMs(t.ms)}</td><td class="attrs">${esc(t.resultado)}</td></tr>`,
        )
        .join("")}</tbody></table>`;
  }

  function renderTable(rows) {
    $("spans").innerHTML = rows
      .map(
        ({ span, depth }) => `<tr>
        <td style="padding-left:${8 + depth * 14}px">${esc(span.nome)}</td>
        <td class="num">${fmtMs(span.inicio_ms)}</td>
        <td class="num">${fmtMs(span.duracao_ms)}</td>
        <td class="attrs">${esc(attrsText(span.atributos)).replace(/\n/g, "<br>")}</td>
      </tr>`,
      )
      .join("");
  }

  async function load(id) {
    $("content").hidden = true;
    $("message").textContent = "Carregando…";
    let data;
    try {
      const res = await fetch(`/api/v1/interacoes/${encodeURIComponent(id)}/trace`);
      if (res.status === 404) throw new Error("Interação não encontrada.");
      if (!res.ok) throw new Error(`Erro ${res.status} ao carregar o trace.`);
      data = await res.json();
    } catch (err) {
      $("message").textContent = err.message;
      return;
    }
    const spans = data.trace?.spans || [];
    $("message").textContent = spans.length
      ? `trace_id ${data.trace_id} · ${new Date(data.criado_em).toLocaleString("pt-BR")}`
      : "Esta interação foi registrada sem trace (anterior à fase 3 ou com erro).";
    $("question").textContent = data.pergunta;
    renderTiles(data);
    const rows = tree(spans);
    renderWaterfall(rows);
    renderTools(data.trace?.ferramentas);
    renderTable(rows);
    $("content").hidden = false;
  }

  const params = new URLSearchParams(location.search);
  $("lookup").addEventListener("submit", (e) => {
    e.preventDefault();
    const id = $("id-input").value.trim();
    if (!id) return;
    history.replaceState(null, "", `?id=${encodeURIComponent(id)}`);
    load(id);
  });
  if (params.get("id")) {
    $("id-input").value = params.get("id");
    load(params.get("id"));
  }
})();
