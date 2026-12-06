"""As guias das Configurações pelo teclado (automationstudio/teclado_foco.py): lógica pura, sem Qt e sem relógio.

Ficha: md/FICHA_TECLADO_T4_25_9.md (T4a-6 e a seção 4). A faixa de guias das Configurações é uma parada só de Tab: na guia atual, ← e → andam
para a anterior e a seguinte (sem dar a volta), Home e End vão à primeira e à última, e ↓ entra na página. Aqui se prova, tecla por tecla e
posição por posição, qual guia fica atual (ou se a tecla entra na página, ou se nem é da faixa); o que depende do Qt de verdade (a parada de Tab,
o foco que acompanha a guia, a ordem de Tab dos campos) é provado em tests/gui/test_teclado_foco_janela.py, só no Actions.

As teclas chegam pelos nomes do Studio ("LEFT", "RIGHT", "HOME", "END", "DOWN"), os mesmos de teclado_teclas.py, dentro de uma `Tecla`.
"""
from __future__ import annotations

import dataclasses
import pathlib

import pytest

from automationstudio import teclado_foco as tf
from automationstudio.teclado_edicao import Tecla
from automationstudio.teclado_foco import TECLAS_DA_FAIXA, EntrarNaPagina, TrocarDeGuia, acao_da_guia
from automationstudio.teclado_teclas import NOMES_DA_CAPTURA

SEIS = 6  # as guias das Configurações hoje: Aparência, Teclado e mouse virtuais, Gravação, Mapas, Controles, Execução
POSICOES = {"primeira": 0, "do-meio": 3, "ultima": SEIS - 1}

# (tecla, posição atual) -> o que acontece, com seis guias.
CASOS = [
    ("LEFT", 0, TrocarDeGuia(0)), ("LEFT", 3, TrocarDeGuia(2)), ("LEFT", 5, TrocarDeGuia(4)),
    ("RIGHT", 0, TrocarDeGuia(1)), ("RIGHT", 3, TrocarDeGuia(4)), ("RIGHT", 5, TrocarDeGuia(5)),
    ("HOME", 0, TrocarDeGuia(0)), ("HOME", 3, TrocarDeGuia(0)), ("HOME", 5, TrocarDeGuia(0)),
    ("END", 0, TrocarDeGuia(5)), ("END", 3, TrocarDeGuia(5)), ("END", 5, TrocarDeGuia(5)),
    ("DOWN", 0, EntrarNaPagina()), ("DOWN", 3, EntrarNaPagina()), ("DOWN", 5, EntrarNaPagina()),
]
IDS_DOS_CASOS = [f"{nome.lower()}-{posicao}" for nome, posicao in (("LEFT", "primeira"), ("LEFT", "do-meio"), ("LEFT", "ultima"),
                                                                    ("RIGHT", "primeira"), ("RIGHT", "do-meio"), ("RIGHT", "ultima"),
                                                                    ("HOME", "primeira"), ("HOME", "do-meio"), ("HOME", "ultima"),
                                                                    ("END", "primeira"), ("END", "do-meio"), ("END", "ultima"),
                                                                    ("DOWN", "primeira"), ("DOWN", "do-meio"), ("DOWN", "ultima"))]
OUTRAS_TECLAS = [nome for nome in NOMES_DA_CAPTURA if nome not in TECLAS_DA_FAIXA]


def _tecla(nome: str, **modificadores) -> Tecla:
    return Tecla(nome, **modificadores)


# ------------------------------------------------------------------------------------------------ cada tecla, cada posição
def test_a_tabela_do_caso_tem_um_id_por_linha():
    assert len(CASOS) == len(IDS_DOS_CASOS) == 15 and len(set(IDS_DOS_CASOS)) == 15


@pytest.mark.parametrize("nome, atual, esperado", CASOS, ids=IDS_DOS_CASOS)
def test_cada_tecla_da_faixa_age_em_cada_posicao(nome, atual, esperado):
    assert acao_da_guia(_tecla(nome), atual, SEIS) == esperado


def test_esquerda_e_direita_nao_dao_a_volta_no_extremo_mas_consomem_a_tecla():
    # No extremo a tecla ainda é da faixa (o resultado não é None): senão ela vazaria para a área rolável e a rolaria.
    assert acao_da_guia(_tecla("LEFT"), 0, SEIS) == TrocarDeGuia(0)
    assert acao_da_guia(_tecla("RIGHT"), SEIS - 1, SEIS) == TrocarDeGuia(SEIS - 1)


@pytest.mark.parametrize("nome", ["LEFT", "RIGHT", "HOME", "END"])
def test_com_uma_guia_so_a_troca_fica_na_mesma_guia(nome):
    assert acao_da_guia(_tecla(nome), 0, 1) == TrocarDeGuia(0)


def test_com_uma_guia_so_o_baixo_entra_na_pagina():
    assert acao_da_guia(_tecla("DOWN"), 0, 1) == EntrarNaPagina()


@pytest.mark.parametrize("total", [0, -1, -50])
@pytest.mark.parametrize("nome", TECLAS_DA_FAIXA)
def test_sem_guias_nenhuma_tecla_age(nome, total):
    # Sem guia não há página para entrar nem guia para trocar: nem o ↓ vale.
    assert acao_da_guia(_tecla(nome), 0, total) is None


@pytest.mark.parametrize("atual, nome, esperado", [(-3, "LEFT", 0), (-3, "RIGHT", 1), (99, "LEFT", SEIS - 2), (99, "RIGHT", SEIS - 1)],
                         ids=["abaixo-esquerda", "abaixo-direita", "acima-esquerda", "acima-direita"])
def test_posicao_fora_da_faixa_e_tratada_como_o_extremo_mais_proximo(atual, nome, esperado):
    assert acao_da_guia(_tecla(nome), atual, SEIS) == TrocarDeGuia(esperado)


# ------------------------------------------------------------------------------------------------ o que não é da faixa
@pytest.mark.parametrize("modificador", ["ctrl", "shift", "alt"])
@pytest.mark.parametrize("nome", TECLAS_DA_FAIXA)
def test_com_modificador_a_tecla_nao_e_da_faixa(nome, modificador):
    # Ctrl+← e companhia são de quem estiver com o foco (um campo de texto, por exemplo): a faixa não os toma.
    assert acao_da_guia(_tecla(nome, **{modificador: True}), 3, SEIS) is None


def test_o_universo_das_outras_teclas_tem_o_tamanho_esperado():
    # Se a captura ganhar uma tecla, este número muda de propósito e o teste seguinte já a cobre; se perder uma, também.
    assert len(NOMES_DA_CAPTURA) == 103 and len(OUTRAS_TECLAS) == 103 - 5


@pytest.mark.parametrize("atual", [0, 3, SEIS - 1])
def test_as_outras_teclas_nao_sao_da_faixa(atual):
    for nome in OUTRAS_TECLAS:
        assert acao_da_guia(_tecla(nome), atual, SEIS) is None, nome
        assert acao_da_guia(_tecla(nome, shift=True), atual, SEIS) is None, f"Shift+{nome}"


@pytest.mark.parametrize("nome", ["TAB", "UP", "ENTER", "ESC", "SPACE", "PAGEUP", "PAGEDOWN", "F1", "A"])
def test_as_vizinhas_mais_provaveis_nao_sao_da_faixa(nome):
    # O Tab entra na página pela ordem de foco do Qt (não por esta função); o ↑ não faz nada na faixa; Enter e Espaço são do botão da guia.
    assert acao_da_guia(_tecla(nome), 2, SEIS) is None


@pytest.mark.parametrize("tecla", [Tecla(""), Tecla("", "'"), Tecla("", "ç"), Tecla("", "´")], ids=["sem-nome", "apostrofo", "cedilha", "acento"])
def test_tecla_que_o_studio_nao_conhece_nao_e_da_faixa(tecla):
    assert acao_da_guia(tecla, 2, SEIS) is None


# ------------------------------------------------------------------------------------------------ propriedades
def test_o_indice_nunca_sai_da_faixa_em_nenhuma_combinacao():
    for total in range(1, 9):
        for atual in range(-3, 12):
            for nome in TECLAS_DA_FAIXA:
                acao = acao_da_guia(_tecla(nome), atual, total)
                if isinstance(acao, TrocarDeGuia):
                    assert 0 <= acao.indice <= total - 1, (nome, atual, total, acao)
                else:
                    assert acao == EntrarNaPagina() and nome == "DOWN", (nome, atual, total, acao)


def test_a_cada_passo_a_guia_muda_no_maximo_uma_posicao_nas_setas():
    for total in range(1, 9):
        for atual in range(total):
            for nome in ("LEFT", "RIGHT"):
                assert abs(acao_da_guia(_tecla(nome), atual, total).indice - atual) <= 1, (nome, atual, total)


def test_direita_ate_o_fim_e_esquerda_ate_o_comeco_percorrem_todas_as_guias_sem_pular():
    atual, visitadas = 0, [0]
    for _ in range(SEIS + 3):  # passos a mais: no fim a guia fica
        atual = acao_da_guia(_tecla("RIGHT"), atual, SEIS).indice
        visitadas.append(atual)
    assert visitadas == [0, 1, 2, 3, 4, 5, 5, 5, 5, 5]
    visitadas = [atual]
    for _ in range(SEIS + 3):
        atual = acao_da_guia(_tecla("LEFT"), atual, SEIS).indice
        visitadas.append(atual)
    assert visitadas == [5, 4, 3, 2, 1, 0, 0, 0, 0, 0]


def test_home_e_end_levam_aos_extremos_de_qualquer_posicao_e_com_qualquer_total():
    for total in range(1, 12):
        for atual in range(total):
            assert acao_da_guia(_tecla("HOME"), atual, total) == TrocarDeGuia(0)
            assert acao_da_guia(_tecla("END"), atual, total) == TrocarDeGuia(total - 1)


# ------------------------------------------------------------------------------------------------ o contrato do módulo
def test_as_teclas_da_faixa_sao_as_cinco_e_a_captura_sabe_produzir_cada_uma():
    assert TECLAS_DA_FAIXA == ("LEFT", "RIGHT", "HOME", "END", "DOWN")
    assert len(set(TECLAS_DA_FAIXA)) == 5
    assert set(TECLAS_DA_FAIXA) <= set(NOMES_DA_CAPTURA), "o tradutor de teclas não produz algum dos nomes da faixa"


def test_as_acoes_sao_valores_imutaveis_e_comparaveis():
    assert TrocarDeGuia(2) == TrocarDeGuia(2) and TrocarDeGuia(2) != TrocarDeGuia(3)
    assert EntrarNaPagina() == EntrarNaPagina() and TrocarDeGuia(0) != EntrarNaPagina()
    with pytest.raises(dataclasses.FrozenInstanceError):
        TrocarDeGuia(1).indice = 4  # type: ignore[misc]
    assert hash(TrocarDeGuia(1)) == hash(TrocarDeGuia(1)) and {EntrarNaPagina(), EntrarNaPagina()} == {EntrarNaPagina()}


def test_o_modulo_e_puro_nao_importa_o_qt():
    # É o que deixa a regra rodar (e ser vigiada pelos defeitos plantados) em qualquer ambiente, sem o PySide6.
    fonte = pathlib.Path(tf.__file__).read_text(encoding="utf-8")
    assert "PySide6" not in fonte and "QtCore" not in fonte and "QtWidgets" not in fonte


def test_a_funcao_nao_guarda_estado_entre_chamadas():
    primeira = acao_da_guia(_tecla("RIGHT"), 2, SEIS)
    for _ in range(5):
        assert acao_da_guia(_tecla("RIGHT"), 2, SEIS) == primeira == TrocarDeGuia(3)
