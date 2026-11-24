"""Onde o comando novo entra na lista (25.9, T3b; ficha md/FICHA_TECLADO_T3B_25_9.md, decisão T3b-2): uma regra só, do botão ＋ e do Insert.

Até a 25.8 a regra morava dentro do `_add_command` do botão. O Insert cria o comando novo no MESMO lugar em que o botão abriria a barra lateral
(se um dia a regra mudar, muda para os dois), então ela foi extraída para `indice_depois_da_selecao` (a conta, sem Qt: é o que se prova aqui) e
`CommandTableWidget.indice_de_insercao()` (que só lê a seleção, a âncora e a linha atual da tabela: é o que o teste com Qt de verdade prova, em
tests/gui/test_teclado_inserir_janela.py).

A regra é a de sempre, e a primeira prova abaixo a repete como estava ESCRITA no botão, linha por linha, para o comportamento antigo ficar como
referência permanente: depois da MAIOR linha selecionada; sem seleção, depois da âncora (a última seleção válida, que o clique no botão não
apaga); sem âncora, depois da linha atual; sem nada disso, -1 ("no fim": a barra lateral, ao salvar, põe o comando no fim da lista, começando
onde o último termina).
"""
from __future__ import annotations

import itertools
import random

import pytest

from automationstudio.command_editor import indice_depois_da_selecao


def _como_o_botao_calculava_na_25_8(rows: list[int], anchor_row: int | None, current_row: int) -> int:
    """O corpo do `_add_command` da 25.8, copiado: `rows` é `self._selected_rows()`, `anchor_row` é `self._selection_anchor_row` e
    `current_row` é `self.table.currentRow()`."""
    anchor = max(rows) if rows else anchor_row
    if anchor is None:
        current = current_row
        anchor = current if current >= 0 else None
    return (int(anchor) + 1) if anchor is not None else -1


LINHAS = [[], [0], [3], [2, 5], [5, 2], [0, 1, 2, 3], [7, 7], [4, 0, 9]]
ANCORAS = [None, 0, 1, 4]
ATUAIS = [-1, 0, 2, 9]


@pytest.mark.parametrize("linhas, ancora, atual", list(itertools.product(LINHAS, ANCORAS, ATUAIS)))
def test_a_regra_extraida_da_o_mesmo_que_o_botao_da_25_8_em_todas_as_combinacoes(linhas, ancora, atual):
    assert indice_depois_da_selecao(linhas, ancora, atual) == _como_o_botao_calculava_na_25_8(linhas, ancora, atual)


@pytest.mark.parametrize("linhas, ancora, atual, esperado", [
    ([2, 5], 1, 3, 6),         # a maior linha selecionada manda sobre a âncora e a linha atual
    ([5, 2], 1, 3, 6),         # a ordem das linhas não importa
    ([7, 7], None, -1, 8),     # nem a repetição
    ([0], 4, 9, 1),            # o 0 é uma linha de verdade: a primeira
    ([], 4, 0, 5),             # sem seleção, a âncora manda sobre a linha atual
    ([], 0, 9, 1),             # âncora 0 é âncora (um `if ancora:` a trataria como "não há")
    ([], None, 3, 4),          # sem âncora, a linha atual
    ([], None, 0, 1),          # linha atual 0 é linha atual
    ([], None, -1, -1),        # nada disso: no fim
    ([], None, -5, -1),        # qualquer número negativo é "sem linha atual"
], ids=["maior-selecionada", "ordem-nao-importa", "repetida", "selecionada-zero", "ancora-sobre-atual", "ancora-zero",
        "so-a-atual", "atual-zero", "nada", "atual-negativa"])
def test_a_regra_em_casos_escolhidos(linhas, ancora, atual, esperado):
    assert indice_depois_da_selecao(linhas, ancora, atual) == esperado


def test_a_regra_nao_mexe_na_lista_que_recebeu():
    linhas = [5, 2, 9]
    indice_depois_da_selecao(linhas, 1, 3)
    assert linhas == [5, 2, 9]


def test_so_o_menos_um_significa_no_fim_e_o_resto_e_sempre_uma_posicao_de_1_em_diante():
    """O -1 é a única saída que não é "depois de uma linha": quem lê (a barra lateral, o Insert) o trata à parte."""
    gerador = random.Random(20251121)
    for _ in range(3000):
        linhas = [gerador.randrange(0, 30) for _ in range(gerador.choice([0, 0, 1, 2, 5]))]
        ancora = gerador.choice([None, gerador.randrange(0, 30)])
        atual = gerador.randrange(-3, 30)
        indice = indice_depois_da_selecao(linhas, ancora, atual)
        assert indice == _como_o_botao_calculava_na_25_8(linhas, ancora, atual)
        sem_nada = not linhas and ancora is None and atual < 0
        assert (indice == -1) == sem_nada
        assert sem_nada or indice >= 1
