"""Registro de decisões de negócio: leitura e validação contra o schema.

Uso:
    uv run python -m tools.decisoes            # valida docs/decisoes_negocio.yaml
"""

from __future__ import annotations

import re
import sys
from datetime import date
from pathlib import Path

import yaml

REGISTRO = Path("docs/decisoes_negocio.yaml")
SCHEMA = Path("data_products/decisoes_negocio.schema.yaml")


def carregar(caminho: Path = REGISTRO) -> list[dict]:
    """Lista de decisões do registro."""
    return (yaml.safe_load(Path(caminho).read_text(encoding="utf-8")) or {}).get("decisoes", [])


def _tipo_ok(valor, tipo: str) -> bool:
    return {
        "string": isinstance(valor, str),
        "number": isinstance(valor, (int, float)) and not isinstance(valor, bool),
        "bool": isinstance(valor, bool),
        "date": isinstance(valor, date) or (isinstance(valor, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", valor)),
        "objeto": isinstance(valor, dict),
    }.get(tipo, True)


def _validar_campos(obj: dict, campos: dict, prefixo: str) -> list[str]:
    erros = []
    for nome, regra in campos.items():
        caminho = f"{prefixo}.{nome}"
        if nome not in obj:
            if regra.get("obrigatorio"):
                erros.append(f"{caminho}: campo obrigatório ausente")
            continue
        valor = obj[nome]
        if valor is None:
            if not regra.get("nulo"):
                erros.append(f"{caminho}: não pode ser nulo")
            continue
        if not _tipo_ok(valor, regra.get("tipo", "string")):
            erros.append(f"{caminho}: tipo esperado {regra.get('tipo')}")
            continue
        if "valores" in regra and valor not in regra["valores"]:
            erros.append(f"{caminho}: valor '{valor}' fora de {regra['valores']}")
        if "padrao" in regra and not re.fullmatch(regra["padrao"], str(valor)):
            erros.append(f"{caminho}: '{valor}' não segue o padrão {regra['padrao']}")
        if regra.get("tipo") == "objeto":
            erros += _validar_campos(valor, regra.get("campos", {}), caminho)
    return erros


def validar(decisoes: list[dict], schema_path: Path = SCHEMA) -> list[str]:
    """Lista de erros (vazia = válido)."""
    schema = yaml.safe_load(Path(schema_path).read_text(encoding="utf-8"))
    erros = []
    ids = [d.get("id") for d in decisoes]
    for dup in sorted({i for i in ids if ids.count(i) > 1 and i is not None}):
        erros.append(f"id repetido: {dup}")
    for i, d in enumerate(decisoes):
        erros += _validar_campos(d, schema["campos"], f"decisoes[{i}]({d.get('id', '?')})")
    return erros


def limiar(decisao: dict) -> float | None:
    """Limiar mínimo da premissa (None = não definido pelo negócio)."""
    v = (decisao.get("premissa") or {}).get("limiar_minimo")
    return None if v is None else float(v)


if __name__ == "__main__":
    erros = validar(carregar())
    for e in erros:
        print("ERRO:", e)
    print("registro válido" if not erros else f"{len(erros)} erro(s)")
    sys.exit(1 if erros else 0)
