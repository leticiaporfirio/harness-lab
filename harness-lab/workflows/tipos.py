"""Tipos do orquestrador: decisão, resultado de etapa e etapa."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

# Tipos de decisão: separam fato, hipótese, recomendação e decisão pendente.
TIPOS_DECISAO = {"fato", "hipotese", "recomendacao", "pendente"}
# Status de etapa:
#   ok     -> concluída sem ressalvas
#   aviso  -> concluída com ressalvas registradas
#   parar  -> critério de parada atingido; o workflow é interrompido
#   stub   -> componente ainda não implementado
#   (erro é atribuído pelo runner quando a etapa lança exceção)
STATUS_ETAPA = {"ok", "aviso", "parar", "stub"}


@dataclass
class Decisao:
    tipo: str
    texto: str

    def __post_init__(self) -> None:
        if self.tipo not in TIPOS_DECISAO:
            raise ValueError(f"tipo de decisão inválido: {self.tipo}")


@dataclass
class ResultadoEtapa:
    status: str
    resumo: str = ""
    saidas: dict = field(default_factory=dict)
    metricas: dict = field(default_factory=dict)
    decisoes: list[Decisao] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.status not in STATUS_ETAPA:
            raise ValueError(f"status de etapa inválido: {self.status}")


@dataclass
class Etapa:
    id: str
    nome: str
    tipo: str  # skill | tool | gate | humano | agente
    componente: str
    versao: str
    fn: Callable[[dict], ResultadoEtapa]
    entradas: list[str] = field(default_factory=list)
