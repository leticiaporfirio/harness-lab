"""Gera o painel.html a partir do modelo orquestrador.html e do log da última execução.

O modelo NÃO é editado: o conteúdo de `const DEMO_LOGS = [...]` é trocado pelo log real e um
bloco extra (cabeçalho de versões, resultado, event study e histórico com carta de controle) é
injetado na cópia. Todo número mostrado vem do log ou do historico_efeitos.csv.

Uso:
    uv run python -m tools.build_dashboard runs/<run_id>/log.jsonl
    uv run python -m tools.build_dashboard            # usa a execução mais recente em runs/
"""

from __future__ import annotations

import argparse
import base64
import csv
import json
import re
from datetime import datetime
from pathlib import Path

MODELO = Path("orquestrador.html")
SAIDA = Path("painel.html")
HISTORICO = Path("runs/historico_efeitos.csv")
RUNS_DIR = Path("runs")

_RE_DEMO = re.compile(r"^const DEMO_LOGS = \[.*\];[ \t]*$", re.MULTILINE)

# Campos que nunca vão para o painel (logs antigos ainda podem tê-los; runs/<run_id>/ é imutável)
CAMPOS_PRIVADOS = {"usuario"}

CAMPOS_VERSAO = ["run_id", "ultimo_mes_dados", "hash_dados", "ficha_versao", "pipeline_versao",
                 "contract_version", "git_commit", "gerado_em"]


def ler_log(caminho: Path) -> list[dict]:
    """Lê um log.jsonl (ignora linhas vazias)."""
    texto = Path(caminho).read_text(encoding="utf-8")
    return [json.loads(linha) for linha in texto.splitlines() if linha.strip()]


def sanitizar_log(texto: str) -> str:
    """Remove do log os campos de CAMPOS_PRIVADOS antes de embutir no painel."""
    linhas = []
    for linha in texto.splitlines():
        if not linha.strip():
            continue
        ev = json.loads(linha)
        for campo in CAMPOS_PRIVADOS:
            ev.pop(campo, None)
        linhas.append(json.dumps(ev, ensure_ascii=False))
    return "\n".join(linhas) + "\n"


def extrair_versoes(eventos: list[dict]) -> dict:
    """Junta as versões do run_inicio e do run_fim (o run_fim prevalece)."""
    versoes: dict = {}
    for ev in eventos:
        if ev.get("evento") == "run_inicio":
            versoes["run_id"] = ev.get("run_id")
            versoes["git_commit"] = ev.get("git_commit")
            versoes.update(ev.get("versoes") or {})
        if ev.get("evento") == "run_fim":
            versoes.update(ev.get("versoes") or {})
    return versoes


def extrair_resultado(eventos: list[dict]) -> dict | None:
    """Resultado causal registrado no run_fim (nível, efeito, intervalo, mensagem)."""
    for ev in eventos:
        if ev.get("evento") == "run_fim" and ev.get("resultado"):
            return ev["resultado"]
    return None


def ler_historico(caminho: Path) -> list[dict]:
    """Linhas do historico_efeitos.csv (lista vazia se ainda não existe)."""
    if not Path(caminho).exists():
        return []
    with Path(caminho).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _imagem_base64(caminho: Path) -> str | None:
    if not Path(caminho).exists():
        return None
    return "data:image/png;base64," + base64.b64encode(Path(caminho).read_bytes()).decode("ascii")


def _json_script(obj) -> str:
    """JSON seguro para embutir dentro de <script>."""
    return json.dumps(obj, ensure_ascii=False, default=str).replace("</", "<\\/")


_ESTILO = """
<style>
  .n-badge { display:inline-block; padding:3px 11px; border-radius:999px; font-weight:700; font-size:13px; }
  .n-causal_candidata { color: var(--ok); background: var(--ok-bg); }
  .n-associacao { color: var(--aviso); background: var(--aviso-bg); }
  .n-inconclusivo { color: var(--parar); background: var(--parar-bg); }
  .c-ok { color: var(--ok); } .c-atencao { color: var(--aviso); } .c-alerta { color: var(--erro); } .c-dado { color: var(--stub); }
  .versoes .v { font-family: var(--mono); font-size: 12.5px; }
  .es-img { max-width: 100%; border: 1px solid var(--line); border-radius: 8px; background: #fff; }
  .hist-wrap { overflow-x: auto; }
  table.hist { border-collapse: collapse; font-size: 12.5px; width: 100%; }
  table.hist th { text-align: left; color: var(--muted); font-weight: 500; border-bottom: 1px solid var(--line); padding: 5px 8px; white-space: nowrap; }
  table.hist td { border-bottom: 1px solid var(--line); padding: 5px 8px; white-space: nowrap; font-variant-numeric: tabular-nums; }
  .carta svg { width: 100%; height: auto; max-height: 300px; }
</style>
"""

_SCRIPT_EXTRA = """
<script>
(function () {
  const P = PAINEL_EXTRA;
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const num = (v, d = 3) => (v === null || v === undefined || v === "" || isNaN(+v)) ? "—" : (+v).toLocaleString("pt-BR", { minimumFractionDigits: d, maximumFractionDigits: d });
  const NIVEL = { causal_candidata: "Causal candidata", associacao: "Associação", inconclusivo: "Inconclusivo" };
  const v = P.versoes || {};
  const rotulos = { run_id: "run_id", ultimo_mes_dados: "Último mês de dados", hash_dados: "hash_dados",
    ficha_versao: "ficha_versao", pipeline_versao: "pipeline_versao", contract_version: "contract_version",
    git_commit: "git_commit", gerado_em: "Gerado em" };
  let html = `<section class="card versoes"><h2>Versões desta vista</h2><div class="grid">` +
    P.campos.map(k => `<div class="kv"><div class="k">${esc(rotulos[k] || k)}</div><div class="v" title="${esc(v[k])}">${esc(k === "hash_dados" && v[k] ? String(v[k]).slice(0, 16) + "…" : (v[k] ?? "—"))}</div></div>`).join("") +
    `</div><p class="sub" style="color:var(--muted);font-size:12px;margin:10px 0 0">Este painel é uma vista, sobrescrita a cada execução. O registro fica em runs/&lt;run_id&gt;/, em runs/historico_efeitos.csv e nas tags git run-&lt;run_id&gt;.</p></section>`;

  const r = P.resultado;
  if (r) {
    const efeito = (r.efeito === null || r.efeito === undefined) ? "não estimado"
      : `${num(r.efeito)} (IC 95%: ${num(r.ic_inf)} a ${num(r.ic_sup)})`;
    html += `<section class="card"><h2>Resultado da última execução</h2>
      <div class="row" style="gap:14px"><span class="n-badge n-${esc(r.nivel)}">${esc(NIVEL[r.nivel] || r.nivel)}</span>
      <span><b>Efeito estimado em ${esc(r.resultado || "log(1 + crédito)")}:</b> <span class="mono">${esc(efeito)}</span></span></div>
      ${r.mensagem ? `<p style="margin:10px 0 0">${esc(r.mensagem)}</p>` : ""}
      ${(r.motivos || []).length ? `<ul class="pend" style="margin-top:8px">${r.motivos.map(m => `<li>${esc(m)}</li>`).join("")}</ul>` : ""}
      ${P.event_study ? `<div class="sec"><div class="t">Event study (dado real)</div><img class="es-img" alt="Event study" src="${P.event_study}"></div>` : ""}
    </section>`;
  }

  const H = P.historico || [];
  html += `<section class="card"><h2>Histórico de efeitos (${H.length} execuç${H.length === 1 ? "ão" : "ões"})</h2>`;
  if (!H.length) {
    html += `<p class="empty">Ainda não há linhas em runs/historico_efeitos.csv.</p>`;
  } else {
    html += `<div class="carta">${carta(H)}</div><div class="hist-wrap"><table class="hist"><thead><tr>${P.colunas_historico.map(c => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>` +
      H.map(l => `<tr>${P.colunas_historico.map(c => {
        let val = l[c] ?? "";
        if (["efeito", "ic_inf", "ic_sup"].includes(c)) val = num(val);
        if (c === "hash_dados") val = String(val).slice(0, 12) + "…";
        if (c === "status_carta") return `<td class="c-${esc(val)}"><b>${esc(val)}</b></td>`;
        if (c === "nivel") return `<td><span class="n-badge n-${esc(val)}" style="font-size:11px;padding:1px 8px">${esc(NIVEL[val] || val)}</span></td>`;
        return `<td>${esc(val)}</td>`;
      }).join("")}</tr>`).join("") + `</tbody></table></div>`;
  }
  html += `</section>`;
  document.getElementById("painelExtra").innerHTML = html;

  function carta(H) {
    const pts = H.map((l, i) => ({ i, e: +l.efeito, lo: +l.ic_inf, hi: +l.ic_sup, s: l.status_carta, run: l.run_id, mes: l.ultimo_mes_dados, nivel: l.nivel }))
      .filter(p => !isNaN(p.e));
    if (!pts.length) return `<p class="empty">Nenhuma execução com efeito estimado.</p>`;
    const base = H.find(l => l.nivel === "causal_candidata" && l.efeito !== "");
    const vals = pts.flatMap(p => [p.e, p.lo, p.hi]).concat(base ? [+base.ic_inf, +base.ic_sup] : []).concat([0]).filter(x => !isNaN(x));
    let mn = Math.min(...vals), mx = Math.max(...vals); const pad = (mx - mn) * 0.12 || 0.05; mn -= pad; mx += pad;
    const W = 760, Hh = 260, L = 64, R = 16, T = 16, B = 46;
    const x = i => L + (H.length === 1 ? (W - L - R) / 2 : i * (W - L - R) / (H.length - 1));
    const y = val => T + (mx - val) / (mx - mn) * (Hh - T - B);
    const cor = { ok: "var(--ok)", atencao: "var(--aviso)", alerta: "var(--erro)", dado: "var(--stub)" };
    let s = `<svg viewBox="0 0 ${W} ${Hh}" role="img" aria-label="Carta de controle do efeito">`;
    if (base) s += `<rect x="${L}" width="${W - L - R}" y="${y(+base.ic_sup)}" height="${Math.max(1, y(+base.ic_inf) - y(+base.ic_sup))}" fill="var(--ok-bg)" />
      <line x1="${L}" x2="${W - R}" y1="${y(+base.efeito)}" y2="${y(+base.efeito)}" stroke="var(--ok)" stroke-dasharray="5 4" />
      <text x="${W - R}" y="${y(+base.ic_sup) - 4}" text-anchor="end" font-size="11" fill="var(--muted)">baseline ${esc(base.run_id)} (IC)</text>`;
    s += `<line x1="${L}" x2="${W - R}" y1="${y(0)}" y2="${y(0)}" stroke="var(--line)" />`;
    for (let k = 0; k <= 4; k++) { const val = mn + (mx - mn) * k / 4; s += `<text x="${L - 8}" y="${y(val) + 4}" text-anchor="end" font-size="11" fill="var(--muted)">${num(val, 2)}</text>`; }
    pts.forEach(p => {
      const c = cor[p.s] || "var(--ink)";
      s += `<g><title>${esc(p.run)} · dados até ${esc(p.mes)} · ${esc(p.nivel)} · ${num(p.e)} [${num(p.lo)}; ${num(p.hi)}] · ${esc(p.s)}</title>
        <line x1="${x(p.i)}" x2="${x(p.i)}" y1="${y(p.hi)}" y2="${y(p.lo)}" stroke="${c}" stroke-width="2" />
        <circle cx="${x(p.i)}" cy="${y(p.e)}" r="5" fill="${c}" />
        <text x="${x(p.i)}" y="${Hh - B + 18}" text-anchor="middle" font-size="11" fill="var(--muted)">${esc(p.mes)}</text></g>`;
    });
    s += `<text x="${L}" y="${Hh - 6}" font-size="11" fill="var(--muted)">último mês de dados de cada execução · cor = status_carta (verde ok, âmbar atenção, vermelho alerta, azul dado)</text></svg>`;
    return s;
  }
})();
</script>
"""


def build_dashboard(log_path: Path, modelo: Path = MODELO, saida: Path = SAIDA,
                  historico: Path = HISTORICO) -> Path:
    """Gera `saida` a partir do `modelo` com o log real, sem alterar o modelo."""
    log_path = Path(log_path)
    texto_modelo = Path(modelo).read_text(encoding="utf-8")
    if len(_RE_DEMO.findall(texto_modelo)) != 1:
        raise ValueError("Modelo sem uma linha única 'const DEMO_LOGS = [...];'")
    for ancora in ('<div id="app"></div>', "</body>"):
        if texto_modelo.count(ancora) != 1:
            raise ValueError(f"Âncora ausente ou repetida no modelo: {ancora}")

    texto_log = sanitizar_log(log_path.read_text(encoding="utf-8"))
    eventos = ler_log(log_path)
    versoes = extrair_versoes(eventos)
    versoes["gerado_em"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    linhas_hist = ler_historico(historico)
    colunas = list(linhas_hist[0].keys()) if linhas_hist else []
    extra = {
        "campos": CAMPOS_VERSAO,
        "versoes": versoes,
        "resultado": extrair_resultado(eventos),
        "event_study": _imagem_base64(log_path.parent / "event_study.png"),
        "historico": linhas_hist,
        "colunas_historico": colunas,
    }

    html = _RE_DEMO.sub(lambda _: "const DEMO_LOGS = [" + _json_script(texto_log) + "];", texto_modelo)
    html = html.replace("<title>Orquestrador de estudos — harness-lab</title>",
                        "<title>Painel de execução — harness-lab</title>")
    html = html.replace("Exemplos de demonstração já estão carregados.",
                        "A última execução real já está carregada.")
    html = html.replace("</head>", _ESTILO + "</head>", 1)
    html = html.replace('<div id="app"></div>', '<div id="painelExtra"></div>\n  <div id="app"></div>')
    html = html.replace("</body>", "<script>const PAINEL_EXTRA = " + _json_script(extra)
                        + ";</script>" + _SCRIPT_EXTRA + "</body>")
    Path(saida).write_text(html, encoding="utf-8")
    return Path(saida)


def ultimo_log(runs_dir: Path = RUNS_DIR) -> Path:
    """log.jsonl da execução mais recente (run_id começa com data e hora)."""
    logs = sorted(Path(runs_dir).glob("*/log.jsonl"), key=lambda p: p.parent.name)
    if not logs:
        raise FileNotFoundError(f"Nenhum log em {runs_dir}/")
    return logs[-1]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Gera painel.html a partir de um log.jsonl.")
    ap.add_argument("log", nargs="?", default=None, help="runs/<run_id>/log.jsonl")
    a = ap.parse_args()
    caminho = build_dashboard(Path(a.log) if a.log else ultimo_log())
    print(f"Painel gravado em: {caminho}")
