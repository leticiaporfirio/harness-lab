"""Estimação Callaway & Sant'Anna (pacote `differences`), event study, teste conjunto das
pré-tendências, robustez e nível de conclusão por regra.

Escolha de método (registrada em docs/decisoes.md): tratamento escalonado e absorvente, com
efeitos possivelmente heterogêneos por coorte → TWFE comum é enviesado; CS com comparação
ainda-não-tratada é o estimando da ficha.

API verificada em differences 0.3.0:
- `ATTgt(data, cohort_column, base_period="universal")`, `.fit(formula, control_group="not_yet_treated")`
- `.aggregate("event")` devolve ATT por tempo relativo; as funções de influência por unidade
  ficam em `_result_dict["full_sample"]["aggregate_inst"].event` (campo `influence_func`).
- `ATTgt.wald_pre_test` está quebrado nessa versão (chama `results(sample_name=...)`), por isso o
  teste conjunto é calculado aqui a partir das funções de influência do event study.
- Var(b) = IF'IF / n² (mesma escala de `get_std_errors_from_if` do pacote).
"""

from __future__ import annotations

import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

NIVEIS = ("causal_candidata", "associacao", "inconclusivo")

# Capitais por UF (nome como aparece na ESTBAN, sem acento). Usado só na robustez
# "exclusão das capitais"; se a capital da UF não for encontrada no painel, a etapa avisa.
CAPITAIS = {
    "AC": "RIO BRANCO", "AL": "MACEIO", "AM": "MANAUS", "AP": "MACAPA", "BA": "SALVADOR",
    "CE": "FORTALEZA", "DF": "BRASILIA", "ES": "VITORIA", "GO": "GOIANIA", "MA": "SAO LUIS",
    "MG": "BELO HORIZONTE", "MS": "CAMPO GRANDE", "MT": "CUIABA", "PA": "BELEM",
    "PB": "JOAO PESSOA", "PE": "RECIFE", "PI": "TERESINA", "PR": "CURITIBA",
    "RJ": "RIO DE JANEIRO", "RN": "NATAL", "RO": "PORTO VELHO", "RR": "BOA VISTA",
    "RS": "PORTO ALEGRE", "SC": "FLORIANOPOLIS", "SE": "ARACAJU", "SP": "SAO PAULO",
    "TO": "PALMAS",
}


def indice_mes(datas: pd.Series) -> pd.Series:
    """Mês de calendário como inteiro (ano*12 + mês). Mantém o buraco de mês sem arquivo."""
    d = pd.to_datetime(datas)
    return d.dt.year * 12 + d.dt.month - 1


def indice_periodo(datas: pd.Series, passo: int = 1) -> pd.Series:
    """Período como inteiro consecutivo: mês (passo 1) ou trimestre (passo 3)."""
    return indice_mes(datas) // passo


def config_estimacao(ficha: dict) -> dict:
    """Parâmetros de estimação da ficha, com a janela convertida em períodos do painel."""
    from tools.causal_panel import passo_meses

    dec = ficha["decisoes"]
    passo = passo_meses(ficha)
    est = dec.get("estimando", {})
    teste = dec.get("teste_pre_tendencias", {})
    return {
        "passo": passo,
        "antes": int(dec["janela"]["meses_antes"]) // passo,
        "depois": int(dec["janela"]["meses_depois"]) // passo,
        "curta": int(ficha.get("robustez", {}).get("janela_curta_meses", 12)) // passo,
        "alpha": float(dec["criterio_de_parada"].get("alpha", 0.05)),
        "covariaveis": list(est.get("covariaveis_na_estimacao") or []),
        "est_method": est.get("est_method", "reg"),
        "teste": teste.get("tipo", "assintotico"),
        "n_placebos": int(teste.get("n_placebos", 0)),
        "seed": int(teste.get("seed", 20261129)),
    }


def preparar_dados(painel: pd.DataFrame, resultado: str,
                   excluir_unidades: set[str] | None = None, passo: int = 1,
                   covariaveis: list[str] | None = None) -> pd.DataFrame:
    """Recorta elegíveis e monta o formato do `differences`: índice (unit_id, t), coorte em t.

    Covariáveis ausentes no início da série (janela móvel ainda incompleta) são preenchidas com o
    valor mais próximo da própria unidade; o `differences` usa só o valor do período base (g-1),
    que é sempre posterior a essas linhas.
    """
    el = painel[painel["eligible"] == 1].copy()
    if excluir_unidades:
        el = el[~el["unit_id"].isin(excluir_unidades)]
    el["t"] = indice_periodo(el["period"], passo).astype(int)
    el["cohort"] = indice_periodo(el["first_treat"], passo).astype(float)  # NaN = nunca tratado
    cols = ["unit_id", "t", "cohort", resultado, *(covariaveis or [])]
    el = el[cols].sort_values(["unit_id", "t"])
    if covariaveis:
        el[covariaveis] = el.groupby("unit_id")[covariaveis].transform(lambda s: s.bfill().ffill())
        el[covariaveis] = el[covariaveis].fillna(el[covariaveis].median())
    return el.set_index(["unit_id", "t"]).sort_index()


def ajustar_cs(dados: pd.DataFrame, resultado: str, alpha: float = 0.05,
               covariaveis: list[str] | None = None, est_method: str = "reg"):
    """Ajusta ATT(g,t) com comparação ainda-não-tratada e período base universal (g-1).

    Com covariáveis, usa o valor delas no período base (`base_delta="base"`).
    """
    from differences import ATTgt

    formula = resultado + (" ~ " + " + ".join(covariaveis) if covariaveis else "")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        att = ATTgt(data=dados, cohort_column="cohort", base_period="universal")
        extra = {"base_delta": "base"} if covariaveis else {}
        att.fit(formula=formula, control_group="not_yet_treated", est_method=est_method,
                alpha=alpha, progress_bar=False, **extra)
        att.aggregate("event", alpha=alpha)
    return att


def _event_ntl(att) -> list:
    return att._result_dict["full_sample"]["aggregate_inst"].event


def resumir(att, antes: int, depois: int, alpha: float = 0.05) -> dict:
    """Event study na janela, ATT agregado (média de e = 0..depois) e teste conjunto pré.

    Teste conjunto: Wald nos coeficientes e = -antes..-2 (e = -1 é a referência, zero por
    construção), com correção de amostra pequena de Hotelling (F com q e n-q graus de liberdade).
    """
    z = stats.norm.ppf(1 - alpha / 2)
    ev = [e for e in _event_ntl(att) if not np.isnan(e.ATT)]
    linhas = [{"rel_time": int(e.relative_period), "att": float(e.ATT),
               "se": float(e.std_error) if e.std_error is not None else np.nan}
              for e in ev if -antes <= e.relative_period <= depois]
    tabela = pd.DataFrame(linhas).sort_values("rel_time").reset_index(drop=True)
    tabela["ic_inf"] = tabela["att"] - z * tabela["se"]
    tabela["ic_sup"] = tabela["att"] + z * tabela["se"]

    def _if(lista):
        return np.column_stack([np.asarray(e.influence_func, dtype=float).ravel() for e in lista])

    pos = [e for e in ev if 0 <= e.relative_period <= depois]
    pre = [e for e in ev if -antes <= e.relative_period <= -2]
    if not pos:
        raise ValueError("Nenhum coeficiente pós-tratamento estimado na janela.")
    psi_pos = _if(pos)
    n = psi_pos.shape[0]
    efeito = float(np.mean([e.ATT for e in pos]))
    psi_media = psi_pos.mean(axis=1)
    se = float(np.sqrt((psi_media @ psi_media) / n**2))

    pre_teste = {"q": 0, "n": n, "W": None, "F": None, "p_valor": None}
    if pre:
        b = np.array([e.ATT for e in pre])
        psi = _if(pre)
        vcv = psi.T @ psi / n**2
        q = len(b)
        w = float(b @ np.linalg.pinv(vcv) @ b)
        if n - q > 0:
            f = w * (n - q) / (q * (n - 1))
            p = float(1 - stats.f.cdf(f, q, n - q))
        else:
            f, p = None, float(1 - stats.chi2.cdf(w, q))
        pre_teste = {"q": q, "n": n, "W": w, "F": f, "p_valor": p}

    return {
        "efeito": efeito, "se": se, "ic_inf": efeito - z * se, "ic_sup": efeito + z * se,
        "event_study": tabela, "pre_teste": pre_teste,
        "janela": {"antes": antes, "depois": depois},
    }


def estimar(painel: pd.DataFrame, resultado: str, antes: int, depois: int,
            alpha: float = 0.05, excluir_unidades: set[str] | None = None, passo: int = 1,
            covariaveis: list[str] | None = None, est_method: str = "reg") -> dict:
    """Prepara, ajusta e resume. `antes`/`depois` em períodos do painel."""
    dados = preparar_dados(painel, resultado, excluir_unidades, passo, covariaveis)
    att = ajustar_cs(dados, resultado, alpha, covariaveis, est_method)
    res = resumir(att, antes, depois, alpha)
    coortes = dados["cohort"].groupby(level="unit_id").first()
    res.update({"resultado": resultado, "n_unidades": int(coortes.size),
                "n_tratados": int(coortes.notna().sum()),
                "n_coortes": int(coortes.dropna().nunique()), "_att": att, "passo": passo,
                "est_method": est_method, "covariaveis": list(covariaveis or []),
                "_tamanho_coorte": coortes.dropna().value_counts()})
    return res


def estimar_ficha(painel: pd.DataFrame, resultado: str, ficha: dict,
                  excluir_unidades: set[str] | None = None) -> dict:
    """`estimar` com todos os parâmetros vindos da ficha."""
    c = config_estimacao(ficha)
    return estimar(painel, resultado, c["antes"], c["depois"], c["alpha"], excluir_unidades,
                   c["passo"], c["covariaveis"], c["est_method"])


# ---------------------------------------------------------------------------
# Teste de pré-tendências calibrado por placebo (M2)
# ---------------------------------------------------------------------------

def estatistica_pre(res: dict) -> float | None:
    """Estatística do teste conjunto usada na calibração (F de Hotelling; W se n <= q)."""
    pt = res["pre_teste"]
    return pt["F"] if pt.get("F") is not None else pt.get("W")


def painel_placebo(painel: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    """Só elegíveis nunca tratados; datas de tratamento sorteadas preservando o número de
    municípios por coorte do dado real (se faltar município, a proporção é mantida)."""
    from tools.causal_panel import meses_entre

    el = painel[painel["eligible"] == 1]
    ft = el.groupby("unit_id")["first_treat"].first()
    nunca = np.array(sorted(ft[ft.isna()].index))
    tamanhos = ft.dropna().value_counts().sort_index()
    total = int(tamanhos.sum())
    if total >= len(nunca):
        fator = (len(nunca) // 2) / total
        tamanhos = (tamanhos * fator).round().clip(lower=1).astype(int)
    sorteados = rng.permutation(nunca)
    nova, i = {}, 0
    for data, n in tamanhos.items():
        for u in sorteados[i:i + int(n)]:
            nova[u] = data
        i += int(n)
    p = el[el["unit_id"].isin(set(nunca))].copy()
    p["first_treat"] = pd.to_datetime(p["unit_id"].map(nova))
    p["treated"] = (p["first_treat"].notna() & (p["period"] >= p["first_treat"])).astype(int)
    p["rel_time"] = meses_entre(p["period"], p["first_treat"]).where(p["first_treat"].notna()).astype("Int64")
    return p.reset_index(drop=True)


def distribuicao_placebo(painel: pd.DataFrame, ficha: dict, n_placebos: int, seed: int,
                         resultado: str | None = None, estimador=None) -> dict:
    """Estatística do teste conjunto em `n_placebos` painéis placebo.

    `estimador(painel, resultado, ficha) -> dict com "pre_teste"`; padrão: o mesmo da ficha.
    """
    import time

    estimador = estimador or estimar_ficha
    resultado = resultado or ficha["decisoes"]["resultado_principal"]["valor"]
    rng = np.random.default_rng(seed)
    stats_, falhas = [], 0
    t0 = time.perf_counter()
    for _ in range(n_placebos):
        try:
            s = estatistica_pre(estimador(painel_placebo(painel, rng), resultado, ficha))
        except Exception:  # noqa: BLE001 - placebo que não estima conta como falha registrada
            s = None
        if s is None or not np.isfinite(s):
            falhas += 1
        else:
            stats_.append(float(s))
    return {"estatisticas": stats_, "n_placebos": n_placebos, "falhas": falhas, "seed": seed,
            "segundos": round(time.perf_counter() - t0, 1)}


def p_calibrado(estatistica: float | None, referencia: list[float]) -> float | None:
    """Proporção de placebos com estatística >= a observada."""
    if estatistica is None or not referencia:
        return None
    return float(np.mean(np.asarray(referencia) >= estatistica))


def calibracao_holdout(referencia: list[float], alpha: float = 0.05) -> float | None:
    """Taxa de rejeição dos placebos da 2a metade contra a distribuição da 1a metade.

    Mede se a distribuição de referência é estável (alvo: entre 2% e 10% a 5%)."""
    if len(referencia) < 20:
        return None
    a = np.asarray(referencia)
    ref, teste = a[: len(a) // 2], a[len(a) // 2:]
    return float(np.mean([np.mean(ref >= x) < alpha for x in teste]))


def pretrend_test_calibrado(painel: pd.DataFrame, ficha: dict, n_placebos: int = 200,
                            seed: int = 20261129, resultado: str | None = None,
                            observado: dict | None = None, referencia: dict | None = None,
                            estimador=None) -> dict:
    """Teste conjunto das pré-tendências com p-valor calibrado por placebo.

    1. estatística do teste conjunto no dado real (ou em `observado`, se já estimado);
    2. a mesma estatística em placebos (datas sorteadas entre não tratados, mesmo número de
       municípios por coorte), ou numa `referencia` já calculada;
    3. p-valor = proporção de placebos com estatística >= observada.
    """
    resultado = resultado or ficha["decisoes"]["resultado_principal"]["valor"]
    obs = observado or (estimador or estimar_ficha)(painel, resultado, ficha)
    ref = referencia or distribuicao_placebo(painel, ficha, n_placebos, seed, resultado, estimador)
    s = estatistica_pre(obs)
    return {"estatistica": s, "p_calibrado": p_calibrado(s, ref["estatisticas"]),
            "p_assintotico": obs["pre_teste"]["p_valor"], "n_placebos_validos": len(ref["estatisticas"]),
            "falhas": ref["falhas"], "calibracao_holdout": calibracao_holdout(ref["estatisticas"]),
            "segundos_placebos": ref.get("segundos"), "_referencia": ref}


def _if_denso(f) -> np.ndarray:
    """Função de influência como vetor denso (o pacote usa matriz esparsa nas células g,t)."""
    if hasattr(f, "toarray"):
        f = f.toarray()
    return np.asarray(f, dtype=float).ravel()


def efeito_janela_recente(resultado: dict, ultimo_mes: str, trimestres: int = 4,
                          min_pos_trimestres: int = 2, min_municipios: int = 5,
                          alpha: float = 0.05) -> dict:
    """ATT agregado só das coortes tratadas nos últimos `trimestres` trimestres publicados que já
    têm pelo menos `min_pos_trimestres` trimestres pós (M5).

    Usa os ATT(g,t) do ajuste principal (`resultado["_att"]`), ponderados pelo tamanho da coorte,
    com erro-padrão pela combinação das funções de influência. Com menos de `min_municipios`
    municípios nessas coortes, devolve `sem_poder`.
    """
    passo = int(resultado.get("passo", 1))
    meses_por_trim = 3
    ultimo = int(indice_periodo(pd.Series([pd.Timestamp(ultimo_mes + "-01")]), passo).iloc[0])
    janela = trimestres * meses_por_trim // passo
    min_pos = min_pos_trimestres * meses_por_trim // passo
    ntl = [e for e in resultado["_att"]._result_dict["full_sample"]["ATTgt_ntl"] if not np.isnan(e.ATT)]
    tamanhos = resultado.get("_tamanho_coorte")
    if tamanhos is None:
        dados = resultado["_att"].data if hasattr(resultado["_att"], "data") else None
        coorte = dados["cohort"].groupby(level=0).first() if dados is not None else pd.Series(dtype=float)
        tamanhos = coorte.dropna().value_counts()
    coortes = sorted({e.cohort for e in ntl
                      if ultimo - janela < e.cohort <= ultimo and ultimo - e.cohort + 1 >= min_pos})
    n_mun = int(sum(int(tamanhos.get(g, 0)) for g in coortes))
    base = {"coortes": [int(g) for g in coortes], "n_municipios": n_mun, "ultimo_periodo": ultimo,
            "janela_trimestres": trimestres}
    if n_mun < min_municipios:
        return base | {"sem_poder": True, "efeito": None, "ic_inf": None, "ic_sup": None,
                       "motivo": f"{n_mun} municípios nas coortes recentes (mínimo {min_municipios})"}
    celulas = [e for e in ntl if e.cohort in set(coortes) and e.time >= e.cohort]
    w = np.array([float(tamanhos.get(e.cohort, 0)) for e in celulas])
    w = w / w.sum()
    att = np.array([e.ATT for e in celulas])
    psi = np.column_stack([_if_denso(e.influence_func) for e in celulas]) @ w
    n = len(psi)
    efeito = float(w @ att)
    se = float(np.sqrt(psi @ psi / n**2))
    z = stats.norm.ppf(1 - alpha / 2)
    return base | {"sem_poder": False, "efeito": efeito, "se": se, "ic_inf": efeito - z * se,
                   "ic_sup": efeito + z * se, "celulas": len(celulas)}


def capitais_no_painel(painel: pd.DataFrame) -> set[str]:
    """unit_id das capitais das UFs presentes no painel (pelo nome do município)."""
    if "MUNICIPIO" not in painel.columns or "UF" not in painel.columns:
        return set()
    u = painel[["unit_id", "UF", "MUNICIPIO"]].drop_duplicates("unit_id")
    alvo = u.apply(lambda r: CAPITAIS.get(str(r["UF"])) == str(r["MUNICIPIO"]).upper(), axis=1)
    return set(u.loc[alvo, "unit_id"])


def robustez(painel: pd.DataFrame, principal: dict, ficha: dict, alpha: float = 0.05) -> dict:
    """Janela curta (reagrega o mesmo ajuste) e exclusão das capitais (novo ajuste)."""
    rb = ficha.get("robustez", {})
    c = config_estimacao(ficha)
    meses_curta = int(rb.get("janela_curta_meses", 12))
    saida = {}
    r = resumir(principal["_att"], c["curta"], c["curta"], alpha)
    saida[f"janela_{meses_curta}m"] = _resumo_curto(r)
    if rb.get("excluir_capitais", True):
        base = painel[painel["eligible"] == 1] if "eligible" in painel.columns else painel
        caps = capitais_no_painel(base)
        if caps:
            r = estimar_ficha(painel, principal["resultado"], ficha, excluir_unidades=caps)
            saida["sem_capitais"] = _resumo_curto(r) | {"excluidas": sorted(caps)}
        else:
            saida["sem_capitais"] = {"efeito": None, "nota": "capital não encontrada entre os elegíveis"}
    return saida


def _resumo_curto(r: dict) -> dict:
    return {"efeito": r["efeito"], "ic_inf": r["ic_inf"], "ic_sup": r["ic_sup"],
            "p_pre": r["pre_teste"]["p_valor"], "n_tratados": r.get("n_tratados")}


def nivel_conclusao(gate_ok: bool, semissintetica_ok: bool, coortes_ok: bool,
                    p_pre: float | None, efeito: float | None, efeitos_robustez: list,
                    alpha: float = 0.05) -> tuple[str, list[str]]:
    """Regra da Tarefa 10. Devolve (nível, motivos)."""
    motivos = []
    if not gate_ok:
        motivos.append("gate de contrato falhou")
    if not semissintetica_ok:
        motivos.append("validação semi-sintética falhou: o pipeline não recuperou o efeito plantado")
    if not coortes_ok:
        motivos.append("coortes ou tratados insuficientes")
    if efeito is None or (isinstance(efeito, float) and np.isnan(efeito)):
        motivos.append("efeito não estimado")
    if motivos:
        return "inconclusivo", motivos
    if p_pre is None:
        return "inconclusivo", ["teste conjunto de pré-tendências não calculado"]
    if p_pre < alpha:
        return "associacao", [f"pré-tendências conjuntamente diferentes de zero (p = {p_pre:.4f} < {alpha})"]
    validos = [e for e in efeitos_robustez if e is not None and not np.isnan(e)]
    trocou = [e for e in validos if np.sign(e) != np.sign(efeito)]
    if not validos or trocou:
        return "associacao", ["o sinal do efeito não se mantém na robustez"
                              if trocou else "robustez não calculada"]
    return "causal_candidata", [f"gate, validação semi-sintética e pré-tendências (p = {p_pre:.4f}) "
                                "passaram; sinal mantido na robustez"]


def grafico_event_study(tabela: pd.DataFrame, caminho: Path, titulo: str,
                        nivel: str | None = None) -> Path:
    """Salva o gráfico do event study (coeficientes e IC 95%)."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(9, 4.2), dpi=110)
    pre = tabela["rel_time"] < 0
    for mask, cor, rot in [(pre, "#5d6778", "antes do fechamento"), (~pre, "#2f5bd3", "depois do fechamento")]:
        t = tabela[mask]
        ax.errorbar(t["rel_time"], t["att"], yerr=[t["att"] - t["ic_inf"], t["ic_sup"] - t["att"]],
                    fmt="o", ms=3.5, lw=1, capsize=0, color=cor, label=rot)
    ax.axhline(0, color="#999", lw=0.8)
    ax.axvline(-0.5, color="#999", lw=0.8, ls="--")
    ax.set_xlabel("meses em relação ao primeiro mês sem a agência")
    ax.set_ylabel("efeito em log(1 + saldo)")
    ax.set_title(titulo + (f"  ·  nível: {nivel}" if nivel else ""), fontsize=10)
    ax.legend(fontsize=8, frameon=False)
    ax.grid(alpha=0.25)
    fig.tight_layout()
    Path(caminho).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(caminho)
    plt.close(fig)
    return Path(caminho)
