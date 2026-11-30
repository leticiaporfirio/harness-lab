"""Compara as respostas da triagem com o gabarito.

Uso:
    uv run python -m tools.triage_eval
    uv run python -m tools.triage_eval --respostas evals/triage_respostas.yaml --gabarito evals/triage_gabarito.yaml
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml

RESPOSTAS = Path("evals/triage_respostas.yaml")
GABARITO = Path("evals/triage_gabarito.yaml")
CAMPOS = ("caminho", "agente_lider")


def carregar(caminho: Path, chave: str) -> dict[int, dict]:
    """Lê um YAML com lista em `chave` e indexa por `id`."""
    dados = yaml.safe_load(Path(caminho).read_text(encoding="utf-8")) or {}
    return {int(item["id"]): item for item in dados.get(chave, [])}


def avaliar(respostas: dict[int, dict], gabarito: dict[int, dict]) -> dict:
    """Taxa de acerto de `caminho` e `agente_lider` e lista de erros com o motivo esperado.

    Pergunta do gabarito sem resposta conta como erro nos dois campos.
    """
    erros, acertos = [], {c: 0 for c in CAMPOS}
    for id_, esperado in sorted(gabarito.items()):
        resp = respostas.get(id_, {})
        for campo in CAMPOS:
            if resp.get(campo) == esperado.get(campo):
                acertos[campo] += 1
            else:
                erros.append({"id": id_, "campo": campo, "respondido": resp.get(campo),
                              "esperado": esperado.get(campo),
                              "motivo_esperado": esperado.get("motivo", ""),
                              "motivo_respondido": resp.get("motivo", "")})
    n = len(gabarito)
    return {
        "n": n,
        "acerto_caminho": acertos["caminho"] / n if n else 0.0,
        "acerto_agente_lider": acertos["agente_lider"] / n if n else 0.0,
        "acertos": acertos,
        "erros": erros,
        "sem_resposta": sorted(set(gabarito) - set(respostas)),
    }


def imprimir(res: dict) -> None:
    print(f"Perguntas: {res['n']}")
    print(f"Acerto de caminho:      {res['acertos']['caminho']}/{res['n']} ({res['acerto_caminho']:.0%})")
    print(f"Acerto de agente_lider: {res['acertos']['agente_lider']}/{res['n']} "
          f"({res['acerto_agente_lider']:.0%})")
    if res["sem_resposta"]:
        print(f"Sem resposta: {res['sem_resposta']}")
    for e in res["erros"]:
        print(f"\n- Pergunta {e['id']} [{e['campo']}]: respondido '{e['respondido']}', "
              f"esperado '{e['esperado']}'")
        print(f"  motivo esperado:   {e['motivo_esperado']}")
        print(f"  motivo respondido: {e['motivo_respondido']}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Avalia a triagem contra o gabarito.")
    ap.add_argument("--respostas", default=str(RESPOSTAS))
    ap.add_argument("--gabarito", default=str(GABARITO))
    ap.add_argument("--json", action="store_true", help="imprime o resultado em JSON")
    a = ap.parse_args()
    resultado = avaliar(carregar(Path(a.respostas), "respostas"), carregar(Path(a.gabarito), "casos"))
    if a.json:
        print(json.dumps(resultado, ensure_ascii=False, indent=2))
    else:
        imprimir(resultado)
