"""Fixtures compartilhadas: arquivos ESTBAN montados no formato real, sem rede."""

import zipfile

import pandas as pd
import pytest

CABECALHO = (
    "#DATA_BASE;UF;CODMUN;MUNICIPIO;CNPJ;NOME_INSTITUICAO;AGENCIA;"
    "VERBETE_160_OPERACOES_DE_CREDITO;"
    "VERBETE_401_SERVICOS_PUBLICOS + VERBETE_419_SLD_CRED_CTAS_EMPR_FINANC_OUTR;"
    "VERBETE_420_DEPOSITOS_DE_POUPANCA;VERBETE_432_DEPOSITOS_A_PRAZO;CODMUN_IBGE"
)


def escrever_zip(pasta, ref, linhas):
    """Grava um zip no formato do BCB com as `linhas` de dados (pode ser vazia)."""
    texto = "ESTBAN (Documento 4500) por agencia\nData de geracao dos dados: 2026-11-03\n"
    texto += CABECALHO + "\n" + "".join(linha + "\n" for linha in linhas)
    path = pasta / f"{ref}_ESTBAN_AG.csv.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(f"{ref}_ESTBAN_AG.CSV", texto.encode("latin-1"))
    return path


@pytest.fixture
def fonte_falsa(tmp_path, monkeypatch):
    """Substitui list_files/download do estban por uma fonte local com 3 meses (um vazio).

    Município 2600001: agências 1 e 2 em 2026-05; agência 2 some em 2026-07 (fechamento).
    2026-06 é publicado sem linhas. Banco Z (CNPJ 33333333) não reporta em 2026-07.
    """
    from tools import estban

    def linha(ref, cnpj, ag, cred, mun="2600001", uf="PE", outras=1):
        return f"{ref};{uf};1;CIDADE_A;{cnpj};BANCO;'{ag};{cred};{outras};{outras};{outras};{mun}"

    arquivos = {
        "202605": [linha("202605", "11111111", 1, 100), linha("202605", "11111111", 2, 50),
                   linha("202605", "33333333", 9, 10, mun="2600002"),
                   linha("202605", "44444444", 7, 70, mun="3500001", uf="SP")],
        "202606": [],
        "202607": [linha("202607", "11111111", 1, 110), linha("202607", "33333333", 9, 0, mun="2600002", outras=0),
                   linha("202607", "44444444", 7, 70, mun="3500001", uf="SP")],
    }
    paths = {ref: escrever_zip(tmp_path, ref, linhas) for ref, linhas in arquivos.items()}
    lista = pd.DataFrame({"ref": list(paths), "url": [str(p) for p in paths.values()],
                          "Tamanho": [p.stat().st_size for p in paths.values()],
                          "DataPublicacao": ["2026-11-01T00:00:00Z"] * 3})
    monkeypatch.setattr(estban, "list_files", lambda level="agencia": lista.copy())

    def download(ref, level="agencia", lista=None, cache_dir=None, force=False):
        if ref not in paths:
            raise FileNotFoundError(ref)
        return paths[ref]

    monkeypatch.setattr(estban, "download", download)
    return {"lista": lista, "paths": paths}
