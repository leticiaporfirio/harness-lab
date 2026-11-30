"""M4: registro de decisões de negócio."""

import copy

from tools.decisoes import carregar, limiar, validar


def test_registro_atual_valido():
    decs = carregar()
    assert [d["id"] for d in decs] == ["DEC-001"]
    assert validar(decs) == []
    assert limiar(decs[0]) is None
    assert decs[0]["dado_da_acao"] is False


def test_validador_pega_erros():
    d = copy.deepcopy(carregar()[0])
    ruim = copy.deepcopy(d)
    del ruim["dono"]
    ruim["id"] = "X1"
    ruim["premissa"]["limiar_minimo"] = "baixo"
    ruim["dado_da_acao"] = "não"
    erros = validar([ruim, d, d])
    texto = " | ".join(erros)
    assert "dono: campo obrigatório ausente" in texto
    assert "padrão" in texto and "limiar_minimo: tipo esperado number" in texto
    assert "dado_da_acao: tipo esperado bool" in texto
    assert "id repetido: DEC-001" in texto
    ok = copy.deepcopy(d)
    ok["premissa"]["limiar_minimo"] = -0.03
    assert validar([ok]) == [] and limiar(ok) == -0.03
