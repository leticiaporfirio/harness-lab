"""Validação semi-sintética sobre a base real.

Cenário A: placebo. Só municípios elegíveis que nunca tiveram fechamento (e nunca ficaram sem
agência); datas de tratamento sorteadas (seed fixa) a partir das datas reais de primeiro
fechamento; efeito plantado de -5% no crédito (crédito * exp(-0.05)) a partir do tempo zero.
Passa quando o IC contém -0,05 e o nível é `causal_candidata`.

Cenário B: igual ao A, mais uma tendência pré-tratamento diferente nos tratados (crédito em
queda antes do tempo zero). Passa quando o nível é `associacao`.

O mesmo estimador e a mesma regra de nível do dado real são usados (tools/estimate.py).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from tools import estimate
from tools.validate_causal_panel import validar

SEED = 20261129
EFEITO_PLANTADO = -0.05
TENDENCIA_PRE_B = 0.005  # queda de 0,5% ao mês no crédito dos tratados antes do tempo zero


def base_placebo(painel: pd.DataFrame, fracao_tratada: float, seed: int = SEED) -> pd.DataFrame:
    """Painel só com elegíveis sem nenhum fechamento real, com datas de tratamento sorteadas."""
    el = painel[painel["eligible"] == 1]
    por_unidade = el.groupby("unit_id").agg(
        ft=("first_treat", "first"), antes=("qa_fechamento_antes_tratamento", "max"),
        zero=("qa_zero_construcao", "max"))
    limpos = por_unidade[por_unidade["ft"].isna() & (por_unidade["antes"] == 0)
                         & (por_unidade["zero"] == 0)].index
    datas_reais = por_unidade["ft"].dropna().to_numpy()
    if len(limpos) < 4 or len(datas_reais) == 0:
        raise ValueError("Unidades limpas ou datas reais insuficientes para o placebo.")
    rng = np.random.default_rng(seed)
    n_trat = max(2, int(round(fracao_tratada * len(limpos))))
    sorteados = rng.choice(np.array(sorted(limpos)), size=n_trat, replace=False)
    datas = rng.choice(datas_reais, size=n_trat, replace=True)
    nova = dict(zip(sorteados, datas))

    p = el[el["unit_id"].isin(set(limpos))].copy()
    p["first_treat"] = pd.to_datetime(p["unit_id"].map(nova))
    p["treated"] = (p["first_treat"].notna() & (p["period"] >= p["first_treat"])).astype(int)
    from tools.causal_panel import meses_entre

    rel = meses_entre(p["period"], p["first_treat"])
    p["rel_time"] = rel.where(p["first_treat"].notna()).astype("Int64")
    return p.reset_index(drop=True)


def plantar(p: pd.DataFrame, efeito: float, tendencia_pre: float = 0.0,
            coluna: str = "credito", resultado: str = "y_log_credito") -> pd.DataFrame:
    """Multiplica o crédito por exp(efeito) depois do tempo zero e, opcionalmente, por
    exp(-tendencia_pre * rel_time) antes (tratados mais altos no passado, em queda até o evento)."""
    q = p.copy()
    rel = q["rel_time"].astype(float)
    fator = np.ones(len(q))
    fator = np.where(q["treated"] == 1, fator * np.exp(efeito), fator)
    if tendencia_pre:
        pre = (rel < 0).to_numpy()
        fator = np.where(pre, fator * np.exp(-tendencia_pre * rel.fillna(0).to_numpy()), fator)
    q[coluna] = q[coluna].astype(float) * fator
    q[resultado] = np.log1p(q[coluna].clip(lower=0))
    return q


def rodar_cenario(p: pd.DataFrame, ficha: dict, nome: str, referencia: list[float] | None = None,
                  com_psm: bool = False) -> dict:
    """Gate + estimação + robustez + nível, com a regra do dado real.

    `referencia`: estatísticas de placebo do teste calibrado (ficha v2); sem ela, usa o p-valor
    assintótico. `com_psm`: roda também o pareamento por coorte no cenário.
    """
    dec = ficha["decisoes"]
    alpha = float(dec["criterio_de_parada"].get("alpha", 0.05))
    resultado = dec["resultado_principal"]["valor"]
    gate = validar(p, ficha)
    est = estimate.estimar_ficha(p, resultado, ficha)
    p_pre = est["pre_teste"]["p_valor"]
    if referencia:
        p_pre = estimate.p_calibrado(estimate.estatistica_pre(est), referencia)
    rob = estimate.robustez(p, est, ficha, alpha)
    suf = ficha.get("suficiencia", {})
    coortes_ok = est["n_tratados"] >= int(suf.get("min_tratados", 1)) and \
        est["n_coortes"] >= int(suf.get("min_coortes", 1))
    nivel, motivos = estimate.nivel_conclusao(
        gate["ok"], True, coortes_ok, p_pre, est["efeito"],
        [r.get("efeito") for r in rob.values()], alpha)
    saida = {"cenario": nome, "efeito": est["efeito"], "ic_inf": est["ic_inf"], "ic_sup": est["ic_sup"],
             "p_pre": p_pre, "nivel": nivel, "motivos": motivos,
             "gate_ok": gate["ok"], "n_tratados": est["n_tratados"], "n_coortes": est["n_coortes"],
             "n_unidades": est["n_unidades"]}
    if com_psm:
        from tools import matching

        try:
            r = matching.psm(p, ficha, resultado)
            e = r["estimativa"]
            saida["psm"] = {"balanceou": r["gate"]["ok"], "efeito": e["efeito"] if e else None,
                            "ic_inf": e["ic_inf"] if e else None, "ic_sup": e["ic_sup"] if e else None}
        except Exception as exc:  # noqa: BLE001 - PSM que não roda no cenário fica registrado
            saida["psm"] = {"balanceou": False, "efeito": None, "erro": f"{type(exc).__name__}: {exc}"}
    return saida


def validacao_semissintetica(painel: pd.DataFrame, ficha: dict, seed: int = SEED,
                             referencia: list[float] | None = None, com_psm: bool = False) -> dict:
    """Roda os cenários A e B para uma semente. `ok` = A e B passaram."""
    el = painel[painel["eligible"] == 1].groupby("unit_id")["first_treat"].first()
    fracao = float(el.notna().mean()) if len(el) else 0.3
    base = base_placebo(painel, fracao, seed)
    a = rodar_cenario(plantar(base, EFEITO_PLANTADO), ficha, "A", referencia, com_psm)
    a["passou"] = bool(a["ic_inf"] <= EFEITO_PLANTADO <= a["ic_sup"] and a["nivel"] == "causal_candidata")
    if com_psm:
        ps = a["psm"]
        a["psm_passou"] = bool(ps.get("balanceou") and ps.get("efeito") is not None
                               and ps["ic_inf"] <= EFEITO_PLANTADO <= ps["ic_sup"])
    b = rodar_cenario(plantar(base, EFEITO_PLANTADO, TENDENCIA_PRE_B), ficha, "B", referencia)
    b["passou"] = b["nivel"] == "associacao"
    return {"ok": a["passou"] and b["passou"], "seed": seed, "efeito_plantado": EFEITO_PLANTADO,
            "tendencia_pre_b": TENDENCIA_PRE_B, "fracao_tratada": fracao, "A": a, "B": b}


def validacao_multissemente(painel: pd.DataFrame, ficha: dict, referencia: list[float] | None = None,
                            com_psm: bool = False) -> dict:
    """Validação da ficha v2: N sementes; passa se A e B passam em pelo menos `taxa_minima`.

    O PSM é avaliado à parte (`psm_taxa`): balanceou e o IC contém o efeito plantado no cenário A.
    """
    cfg = ficha["decisoes"].get("validacao_semissintetica", {})
    n = int(cfg.get("sementes", 1))
    minimo = float(cfg.get("taxa_minima", 1.0))
    por_semente = []
    for s in range(1, n + 1):
        r = validacao_semissintetica(painel, ficha, s, referencia, com_psm)
        linha = {"seed": s, "A_passou": r["A"]["passou"], "B_passou": r["B"]["passou"],
                 "A_efeito": float(r["A"]["efeito"]), "A_ic_inf": float(r["A"]["ic_inf"]),
                 "A_ic_sup": float(r["A"]["ic_sup"]), "A_p_pre": r["A"]["p_pre"], "A_nivel": r["A"]["nivel"],
                 "B_p_pre": r["B"]["p_pre"], "B_nivel": r["B"]["nivel"]}
        if com_psm:
            linha |= {"psm_passou": r["A"].get("psm_passou", False),
                      "psm_balanceou": r["A"]["psm"].get("balanceou", False),
                      "psm_efeito": r["A"]["psm"].get("efeito")}
        por_semente.append(linha)
    taxa_a = sum(x["A_passou"] for x in por_semente) / n
    taxa_b = sum(x["B_passou"] for x in por_semente) / n
    alpha = float(ficha["decisoes"]["criterio_de_parada"].get("alpha", 0.05))
    saida = {"ok": taxa_a >= minimo and taxa_b >= minimo, "sementes": n, "taxa_minima": minimo,
             "taxa_A": taxa_a, "taxa_B": taxa_b,
             "A_rejeita_pre": sum((x["A_p_pre"] is not None and x["A_p_pre"] < alpha) for x in por_semente),
             "A_ic_contem_plantado": sum(x["A_ic_inf"] <= EFEITO_PLANTADO <= x["A_ic_sup"] for x in por_semente),
             "efeito_plantado": EFEITO_PLANTADO, "tendencia_pre_b": TENDENCIA_PRE_B,
             "por_semente": por_semente}
    if com_psm:
        saida["psm_taxa"] = sum(x["psm_passou"] for x in por_semente) / n
        saida["psm_balanceou"] = sum(x["psm_balanceou"] for x in por_semente)
        saida["psm_ok"] = saida["psm_taxa"] >= minimo
    return saida


def sensibilidade_seeds(painel: pd.DataFrame, ficha: dict, seeds: list[int]) -> dict:
    """Roda a validação semi-sintética para várias seeds (análise informativa, fora do pipeline).

    Mede quão dependente da seed é o "aprovado": taxa de aprovação de A, de B e de ambos, e quantas
    vezes o teste de pré-tendências rejeita no cenário A (placebo sem tendência plantada).
    """
    linhas = []
    for s in seeds:
        r = validacao_semissintetica(painel, ficha, seed=s)
        a, b = r["A"], r["B"]
        linhas.append({"seed": s, "ok": bool(r["ok"]), "A_passou": bool(a["passou"]),
                       "A_nivel": a["nivel"], "A_efeito": float(a["efeito"]),
                       "A_ic_inf": float(a["ic_inf"]), "A_ic_sup": float(a["ic_sup"]),
                       "A_p_pre": float(a["p_pre"]), "B_passou": bool(b["passou"]),
                       "B_p_pre": float(b["p_pre"])})
    n = len(linhas)
    alpha = float(ficha["decisoes"]["criterio_de_parada"].get("alpha", 0.05))
    return {
        "seeds": list(seeds), "n": n, "alpha": alpha,
        "aprovadas": sum(x["ok"] for x in linhas),
        "A_passou": sum(x["A_passou"] for x in linhas),
        "B_passou": sum(x["B_passou"] for x in linhas),
        "A_ic_contem_plantado": sum(x["A_ic_inf"] <= EFEITO_PLANTADO <= x["A_ic_sup"] for x in linhas),
        "A_ic_contem_zero": sum(x["A_ic_inf"] <= 0 <= x["A_ic_sup"] for x in linhas),
        "A_rejeita_pre": sum(x["A_p_pre"] < alpha for x in linhas),
        "por_seed": linhas,
    }


if __name__ == "__main__":
    import argparse
    import json
    from pathlib import Path

    from tools.causal_panel import build_causal_panel, carregar_ficha

    ap = argparse.ArgumentParser(description="Sensibilidade da validação semi-sintética à seed.")
    ap.add_argument("--seeds", default="1-20", help="intervalo, ex.: 1-20")
    ap.add_argument("--uf", default="pe")
    ap.add_argument("--ficha", default="docs/fichas/agencias_credito_v1.yaml")
    ap.add_argument("--saida", default="runs/sensibilidade_semissintetica.json")
    a = ap.parse_args()
    ini, fim = (int(x) for x in a.seeds.split("-"))
    dt = {"CODMUN_IBGE": str, "CNPJ": str, "AGENCIA": str}
    mm = pd.read_csv(f"data/processed/dp_estban_municipio_mes_{a.uf}.csv.gz", dtype=dt, parse_dates=["periodo"])
    fe = pd.read_csv(f"data/processed/fechamentos_{a.uf}.csv", dtype=dt, parse_dates=["periodo"])
    f = carregar_ficha(a.ficha)
    res = sensibilidade_seeds(build_causal_panel(mm, fe, f), f, list(range(ini, fim + 1)))
    Path(a.saida).parent.mkdir(parents=True, exist_ok=True)
    Path(a.saida).write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k != "por_seed"}, ensure_ascii=False))
