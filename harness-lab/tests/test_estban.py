"""Testes das tools da ESTBAN com arquivos montados no formato real (sem rede)."""

import zipfile

import pandas as pd

from tools.estban import (
    build_municipio_mes,
    detect_closures,
    flag_nonreport,
    read_agencia,
    short_name,
)

CABECALHO = (
    "#DATA_BASE;UF;CODMUN;MUNICIPIO;CNPJ;NOME_INSTITUICAO;AGENCIA;"
    "VERBETE_160_OPERACOES_DE_CREDITO;"
    "VERBETE_401_SERVICOS_PUBLICOS + VERBETE_419_SLD_CRED_CTAS_EMPR_FINANC_OUTR;"
    "VERBETE_420_DEPOSITOS_DE_POUPANCA;VERBETE_432_DEPOSITOS_A_PRAZO;CODMUN_IBGE"
)


def _arquivo(tmp_path, ref, linhas):
    texto = "ESTBAN (Documento 4500) por agencia\nData de geracao dos dados: 2026-11-03\n"
    texto += CABECALHO + "\n" + "\n".join(linhas) + "\n"
    path = tmp_path / f"{ref}_ESTBAN_AG.csv.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(f"{ref}_ESTBAN_AG.CSV", texto.encode("latin-1"))
    return path


def _ler(tmp_path, ref, linhas):
    df, _ = read_agencia(_arquivo(tmp_path, ref, linhas))
    return df


def test_short_name():
    assert short_name("VERBETE_160_OPERACOES_DE_CREDITO") == "v160"
    assert short_name("VERBETE_401_A + VERBETE_419_B") == "v401_419"
    assert short_name("#DATA_BASE") == "DATA_BASE"


def test_leitura_formato_real(tmp_path):
    df = _ler(tmp_path, "202608", [
        "202608;AC;50830;ACRELANDIA;00000000;BCO DO BRASIL S.A.;'00000000517569;100;10;5;1;1200013",
    ])
    assert df.loc[0, "AGENCIA"] == "00000000517569"
    assert df.loc[0, "CNPJ"] == "00000000"
    assert df.loc[0, "v160"] == 100
    assert df.loc[0, "periodo"] == pd.Timestamp("2026-08-01")


def test_nao_reporte_nao_vira_fechamento(tmp_path):
    jul = _ler(tmp_path, "202607", [
        "202607;PE;1;CIDADE_A;11111111;BANCO X;'1;100;0;0;0;2600001",
        "202607;PE;1;CIDADE_A;22222222;BANCO Y;'2;50;0;0;0;2600001",
    ])
    # BANCO X aparece com tudo zero em agosto (não reportou); BANCO Y some de verdade
    ago = _ler(tmp_path, "202608", [
        "202608;PE;1;CIDADE_A;11111111;BANCO X;'1;0;0;0;0;2600001",
    ])
    df = flag_nonreport(pd.concat([jul, ago], ignore_index=True))
    fech = detect_closures(df)
    assert list(fech["CNPJ"]) == ["22222222"]


def test_municipio_mes_conta_agencias(tmp_path):
    df = _ler(tmp_path, "202608", [
        "202608;PE;1;CIDADE_A;11111111;BANCO X;'1;100;10;0;0;2600001",
        "202608;PE;1;CIDADE_A;11111111;BANCO X;'2;50;5;0;0;2600001",
        "202608;PE;2;CIDADE_B;22222222;BANCO Y;'3;30;0;0;0;2600002",
    ])
    mm = build_municipio_mes(flag_nonreport(df)).set_index("CODMUN_IBGE")
    assert mm.loc["2600001", "n_agencias"] == 2
    assert mm.loc["2600001", "credito"] == 150
    assert mm.loc["2600002", "n_instituicoes"] == 1
