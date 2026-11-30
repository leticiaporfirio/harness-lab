"""Grupo comparável por propensity score, por coorte (M2b).

Desenho empilhado (stacked): para cada coorte g, tratados em g são pareados com municípios ainda
não tratados até o fim da janela pós de g; as coortes pareadas são empilhadas com a coluna
`coorte_pareamento`, e a estimação usa efeitos fixos de município × coorte e período × coorte,
para nunca comparar tratados com controles de outra coorte.

Covariáveis: valor das `x_*` móveis no período anterior à coorte (janela de 12 meses que termina
antes do início da coorte). Nunca usa meses posteriores à coorte.
"""

from __future__ import annotations

import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

COVARIAVEIS_PSM = ["x_log_credito_pre", "x_tend_credito_pre", "x_log_dep_vista_pre",
                   "x_n_agencias_pre", "x_n_instituicoes_pre", "x_razao_cred_dep_pre"]


def config_psm(ficha: dict) -> dict:
    """Parâmetros do PSM e do gate de balanceamento na ficha (com padrões do brief)."""
    from tools.causal_panel import passo_meses

    comp = ficha["decisoes"].get("comparabilidade", {})
    psm = comp.get("psm", {})
    gate = comp.get("gate_balanceamento", {})
    passo = passo_meses(ficha)
    jan = ficha["decisoes"]["janela"]
    return {"k": int(psm.get("k", 2)), "caliper": float(psm.get("caliper_dp_logit", 0.2)),
            "passo": passo, "antes": int(jan["meses_antes"]) // passo,
            "depois": int(jan["meses_depois"]) // passo,
            "smd_max": float(gate.get("smd_max", 0.1)), "razao_var_min": float(gate.get("razao_var_min", 0.5)),
            "razao_var_max": float(gate.get("razao_var_max", 2.0)), "descarte_max": float(gate.get("descarte_max", 0.2)),
            "ess_min_razao": float(gate.get("ess_min_razao", 1.5)),
            "alpha": float(ficha["decisoes"]["criterio_de_parada"].get("alpha", 0.05)),
            "covariaveis": [c for c in COVARIAVEIS_PSM if c in ficha.get("covariaveis", {}).get("lista", {})]
            or COVARIAVEIS_PSM}


def covariaveis_coorte(painel: pd.DataFrame, g: pd.Timestamp, covariaveis: list[str],
                       passo: int) -> pd.DataFrame:
    """Covariáveis de cada unidade no período anterior à coorte g (índice unit_id)."""
    base = pd.Timestamp(g) - pd.DateOffset(months=passo)
    x = painel[painel["period"] == base].set_index("unit_id")[covariaveis + ["qa_x_ultimo_mes"]]
    return x


def candidatos_controle(painel: pd.DataFrame, g: pd.Timestamp, depois: int, passo: int) -> list[str]:
    """Elegíveis nunca tratados ou tratados só depois do fim da janela pós de g."""
    el = painel[painel["eligible"] == 1]
    ft = el.groupby("unit_id")["first_treat"].first()
    fim_pos = pd.Timestamp(g) + pd.DateOffset(months=depois * passo)
    return sorted(ft[ft.isna() | (ft > fim_pos)].index)


def parear_coorte(painel: pd.DataFrame, g: pd.Timestamp, cfg: dict) -> dict:
    """Propensity score (logística), suporte comum e pareamento 1:k com reposição e caliper."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler

    el = painel[painel["eligible"] == 1]
    ft = el.groupby("unit_id")["first_treat"].first()
    tratados = sorted(ft[ft == g].index)
    controles = candidatos_controle(painel, g, cfg["depois"], cfg["passo"])
    covs = cfg["covariaveis"]
    x = covariaveis_coorte(painel, g, covs, cfg["passo"])
    x = x.loc[[u for u in tratados + controles if u in x.index]].dropna(subset=covs)
    tr = [u for u in tratados if u in x.index]
    co = [u for u in controles if u in x.index]
    saida = {"coorte": pd.Timestamp(g), "tratados": tratados, "tratados_pareados": [], "pesos_controle": {},
             "descartados_suporte": 0, "descartados_caliper": 0, "sem_covariavel": len(tratados) - len(tr),
             "candidatos": len(co), "x": x, "ps": None}
    if not tr or len(co) < 2:
        saida["descartados_suporte"] = len(tr)
        return saida
    xs = StandardScaler().fit_transform(x.loc[tr + co, covs].to_numpy(dtype=float))
    yv = np.r_[np.ones(len(tr)), np.zeros(len(co))]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        modelo = LogisticRegression(C=1.0, max_iter=2000).fit(xs, yv)
    ps = pd.Series(np.clip(modelo.predict_proba(xs)[:, 1], 1e-6, 1 - 1e-6), index=tr + co)
    logit = np.log(ps / (1 - ps))
    saida["ps"] = ps
    caliper = cfg["caliper"] * float(logit.std(ddof=1)) if len(logit) > 1 else np.inf
    lo, hi = ps[co].min(), ps[co].max()
    suporte = [u for u in tr if lo <= ps[u] <= hi]
    saida["descartados_suporte"] = len(tr) - len(suporte)
    pesos: dict[str, float] = {}
    for u in suporte:
        d = (logit[co] - logit[u]).abs().sort_values(kind="stable")
        viz = d[d <= caliper].index[: cfg["k"]]
        if len(viz) == 0:
            saida["descartados_caliper"] += 1
            continue
        saida["tratados_pareados"].append(u)
        for c in viz:
            pesos[c] = pesos.get(c, 0.0) + 1.0 / len(viz)
    saida["pesos_controle"] = pesos
    return saida


def _smd(xt: np.ndarray, xc: np.ndarray, wc: np.ndarray | None, sd_ref: float) -> float:
    mc = np.average(xc, weights=wc) if wc is not None else xc.mean()
    return float((xt.mean() - mc) / sd_ref) if sd_ref > 0 else 0.0


def _var_w(x: np.ndarray, w: np.ndarray | None) -> float:
    if w is None:
        return float(np.var(x, ddof=1)) if len(x) > 1 else 0.0
    m = np.average(x, weights=w)
    return float(np.average((x - m) ** 2, weights=w))


def balanceamento(pareamentos: list[dict], covariaveis: list[str]) -> pd.DataFrame:
    """SMD e razão de variâncias antes (todos os candidatos) e depois (pareados, ponderados),
    empilhando as coortes. O desvio-padrão de referência é o de antes do pareamento."""
    t_ant, c_ant, t_dep, c_dep, w_dep = [], [], [], [], []
    for p in pareamentos:
        x = p["x"]
        if p["ps"] is None:
            continue
        tr = [u for u in p["tratados"] if u in p["ps"].index]
        co = [u for u in p["ps"].index if u not in set(p["tratados"])]
        t_ant.append(x.loc[tr, covariaveis])
        c_ant.append(x.loc[co, covariaveis])
        if p["tratados_pareados"]:
            t_dep.append(x.loc[p["tratados_pareados"], covariaveis])
            cs = list(p["pesos_controle"])
            c_dep.append(x.loc[cs, covariaveis])
            w_dep.append(np.array([p["pesos_controle"][c] for c in cs]))
    linhas = []
    if not t_ant:
        return pd.DataFrame(columns=["covariavel", "smd_antes", "smd_depois", "razao_var_depois"])
    ta, ca = pd.concat(t_ant), pd.concat(c_ant)
    td = pd.concat(t_dep) if t_dep else None
    cd = pd.concat(c_dep) if c_dep else None
    wd = np.concatenate(w_dep) if w_dep else None
    for c in covariaveis:
        sd = float(np.sqrt((_var_w(ta[c].to_numpy(float), None) + _var_w(ca[c].to_numpy(float), None)) / 2))
        antes = _smd(ta[c].to_numpy(float), ca[c].to_numpy(float), None, sd)
        if td is not None and len(td):
            depois = _smd(td[c].to_numpy(float), cd[c].to_numpy(float), wd, sd)
            vc = _var_w(cd[c].to_numpy(float), wd)
            rv = _var_w(td[c].to_numpy(float), None) / vc if vc > 0 else np.inf
        else:
            depois, rv = np.nan, np.nan
        linhas.append({"covariavel": c, "smd_antes": antes, "smd_depois": depois, "razao_var_depois": rv})
    return pd.DataFrame(linhas)


def tamanho_efetivo(pareamentos: list[dict]) -> float:
    """Tamanho efetivo da comparação (Kish) somando os pesos de controle de todas as coortes."""
    w = np.array([v for p in pareamentos for v in p["pesos_controle"].values()])
    return float(w.sum() ** 2 / (w ** 2).sum()) if len(w) else 0.0


def validate_balance(tabela: pd.DataFrame, pareamentos: list[dict], cfg: dict) -> dict:
    """Gate de balanceamento. Devolve {"ok", "checagens", "falhas", ...}."""
    n_trat = sum(len(p["tratados"]) for p in pareamentos)
    n_par = sum(len(p["tratados_pareados"]) for p in pareamentos)
    descart = (n_trat - n_par) / n_trat if n_trat else 1.0
    ess = tamanho_efetivo(pareamentos)
    smd_max = float(tabela["smd_depois"].abs().max()) if len(tabela) else np.inf
    rv = tabela["razao_var_depois"] if len(tabela) else pd.Series([np.inf])
    chec = [
        {"checagem": "smd", "ok": bool(smd_max < cfg["smd_max"]),
         "detalhe": f"|SMD| máximo depois do pareamento = {smd_max:.3f} (limite {cfg['smd_max']})"},
        {"checagem": "razao_variancias", "ok": bool(((rv >= cfg["razao_var_min"]) & (rv <= cfg["razao_var_max"])).all()),
         "detalhe": f"razão de variâncias entre {rv.min():.2f} e {rv.max():.2f} (aceito {cfg['razao_var_min']}–{cfg['razao_var_max']})"},
        {"checagem": "descartados", "ok": bool(descart <= cfg["descarte_max"]),
         "detalhe": f"{n_trat - n_par} de {n_trat} tratados descartados ({descart:.0%}; limite {cfg['descarte_max']:.0%})"},
        {"checagem": "tamanho_efetivo", "ok": bool(n_par > 0 and ess >= cfg["ess_min_razao"] * n_par),
         "detalhe": f"tamanho efetivo da comparação {ess:.1f} para {n_par} tratados pareados (mínimo {cfg['ess_min_razao']}×)"},
    ]
    return {"ok": all(c["ok"] for c in chec), "checagens": chec, "falhas": [c for c in chec if not c["ok"]],
            "n_tratados": n_trat, "n_pareados": n_par, "descartados_frac": descart, "ess": ess,
            "smd_max_depois": smd_max,
            "smd_max_antes": float(tabela["smd_antes"].abs().max()) if len(tabela) else np.nan}


def empilhar(painel: pd.DataFrame, pareamentos: list[dict], cfg: dict) -> pd.DataFrame:
    """painel_pareado: tratados pareados e controles de cada coorte, na janela da coorte."""
    from tools.estimate import indice_periodo

    partes = []
    for p in pareamentos:
        if not p["tratados_pareados"]:
            continue
        g = p["coorte"]
        gi = int(indice_periodo(pd.Series([g]), cfg["passo"]).iloc[0])
        unidades = {u: 1.0 for u in p["tratados_pareados"]} | dict(p["pesos_controle"])
        d = painel[painel["unit_id"].isin(set(unidades))].copy()
        d["t"] = indice_periodo(d["period"], cfg["passo"]).astype(int)
        d["rel"] = d["t"] - gi
        d = d[(d["rel"] >= -cfg["antes"]) & (d["rel"] <= cfg["depois"])]
        d["tratado_g"] = d["unit_id"].isin(set(p["tratados_pareados"])).astype(int)
        d["peso"] = d["unit_id"].map(unidades)
        d["coorte_pareamento"] = g.strftime("%Y-%m")
        partes.append(d)
    if not partes:
        return pd.DataFrame()
    out = pd.concat(partes, ignore_index=True)
    out["unidade_coorte"] = out["unit_id"] + "_" + out["coorte_pareamento"]
    out["periodo_coorte"] = out["t"].astype(str) + "_" + out["coorte_pareamento"]
    return out


def estimar_empilhado(pp: pd.DataFrame, resultado: str, antes: int, depois: int,
                      alpha: float = 0.05) -> dict:
    """Event study ponderado no painel pareado (pyfixest): EF de município × coorte e período ×
    coorte, erros agrupados por município. ATT = média dos coeficientes de 0 a `depois`."""
    import pyfixest as pf

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        m = pf.feols(f"{resultado} ~ i(rel, tratado_g, ref=-1) | unidade_coorte + periodo_coorte",
                     data=pp, weights="peso", vcov={"CRV1": "unit_id"})
    coef = m.coef()
    vcov = pd.DataFrame(m._vcov, index=coef.index, columns=coef.index)
    rel = pd.Series({n: int(n.split("::")[1].split(":")[0]) for n in coef.index})
    z = stats.norm.ppf(1 - alpha / 2)
    se = np.sqrt(np.diag(vcov))
    tabela = pd.DataFrame({"rel_time": rel.values, "att": coef.values, "se": se})
    tabela = pd.concat([tabela, pd.DataFrame([{"rel_time": -1, "att": 0.0, "se": 0.0}])]) \
        .sort_values("rel_time").reset_index(drop=True)
    tabela["ic_inf"] = tabela["att"] - z * tabela["se"]
    tabela["ic_sup"] = tabela["att"] + z * tabela["se"]
    pos = rel[(rel >= 0) & (rel <= depois)].index
    a = np.zeros(len(coef))
    a[[coef.index.get_loc(n) for n in pos]] = 1.0 / len(pos)
    efeito = float(a @ coef.values)
    se_ef = float(np.sqrt(a @ vcov.values @ a))
    pre = rel[(rel >= -antes) & (rel <= -2)].index
    pre_teste = {"q": 0, "n": int(pp["unit_id"].nunique()), "W": None, "F": None, "p_valor": None}
    if len(pre):
        b = coef[pre].values
        v = vcov.loc[pre, pre].values
        w = float(b @ np.linalg.pinv(v) @ b)
        q = len(b)
        pre_teste.update({"q": q, "W": w, "F": w / q, "p_valor": float(1 - stats.chi2.cdf(w, q))})
    return {"efeito": efeito, "se": se_ef, "ic_inf": efeito - z * se_ef, "ic_sup": efeito + z * se_ef,
            "event_study": tabela, "pre_teste": pre_teste, "resultado": resultado,
            "n_tratados": int(pp.loc[pp["tratado_g"] == 1, "unit_id"].nunique()),
            "n_coortes": int(pp["coorte_pareamento"].nunique()), "janela": {"antes": antes, "depois": depois}}


def psm(painel: pd.DataFrame, ficha: dict, resultado: str | None = None) -> dict:
    """Pareamento por coorte, balanceamento, gate e estimação empilhada."""
    cfg = config_psm(ficha)
    resultado = resultado or ficha["decisoes"]["resultado_principal"]["valor"]
    el = painel[painel["eligible"] == 1]
    coortes = sorted(el.groupby("unit_id")["first_treat"].first().dropna().unique())
    pares = [parear_coorte(painel, pd.Timestamp(g), cfg) for g in coortes]
    tabela = balanceamento(pares, cfg["covariaveis"])
    gate = validate_balance(tabela, pares, cfg)
    pp = empilhar(painel, pares, cfg)
    est = estimar_empilhado(pp, resultado, cfg["antes"], cfg["depois"], cfg["alpha"]) if len(pp) else None
    por_coorte = [{"coorte": p["coorte"].strftime("%Y-%m"), "tratados": len(p["tratados"]),
                   "pareados": len(p["tratados_pareados"]), "candidatos": p["candidatos"],
                   "descartados_suporte": p["descartados_suporte"], "descartados_caliper": p["descartados_caliper"],
                   "controles_usados": len(p["pesos_controle"])} for p in pares]
    return {"gate": gate, "balanceamento": tabela, "estimativa": est, "painel_pareado": pp,
            "por_coorte": por_coorte, "cfg": cfg}


def estimador_psm(painel: pd.DataFrame, resultado: str, ficha: dict) -> dict:
    """Interface de estimador (para o teste calibrado): devolve a estimativa empilhada."""
    r = psm(painel, ficha, resultado)
    if r["estimativa"] is None:
        raise ValueError("PSM sem tratados pareados")
    return r["estimativa"]


def grafico_balanceamento(tabela: pd.DataFrame, caminho: Path, limite: float = 0.1) -> Path:
    """Gráfico de |SMD| antes e depois do pareamento."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    t = tabela.iloc[::-1]
    fig, ax = plt.subplots(figsize=(7.5, 0.5 * len(t) + 1.4), dpi=110)
    y = np.arange(len(t))
    ax.scatter(t["smd_antes"].abs(), y, color="#8a93a3", label="antes do pareamento", zorder=3)
    ax.scatter(t["smd_depois"].abs(), y, color="#2f5bd3", label="depois do pareamento", zorder=3)
    for i, (a, d) in enumerate(zip(t["smd_antes"].abs(), t["smd_depois"].abs(), strict=True)):
        ax.plot([a, d], [i, i], color="#c9ced6", lw=1, zorder=2)
    ax.axvline(limite, color="#b4441b", ls="--", lw=1, label=f"limite {limite}")
    ax.set_yticks(y, t["covariavel"])
    ax.set_xlabel("|diferença padronizada (SMD)|")
    ax.legend(fontsize=8, frameon=False, loc="lower right")
    ax.grid(alpha=0.25, axis="x")
    fig.tight_layout()
    Path(caminho).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(caminho)
    plt.close(fig)
    return Path(caminho)
