"""A guarda do comando novo na janela principal (25.9, T3b, emenda A8): o COMPORTAMENTO dos métodos reais do `MainWindow`, com uma janela de mentira.

O comando novo do Insert mora, DESATIVADO, no mapa ao vivo até o dono confirmá-lo. Quem grava o mapa, guarda uma foto dele no histórico (o Ctrl+Z e o
Ctrl+Y incluídos) ou o troca no meio da criação o levaria junto: o `MapHistory` põe o mapa ao vivo na pilha oposta ao desfazer, e um Ctrl+Y depois traria
de volta, e gravaria no arquivo, um comando que o dono nunca confirmou. Por isso toda função da janela que faz uma dessas coisas chama ANTES
`self._cancelar_comando_novo()` (ficha md/FICHA_TECLADO_T3B_25_9.md, emenda A8).

Os testes estáticos (tests/static/test_ligacao_teclado.py) cobram a FORMA: toda função que grava, guarda ou troca de mapa começa pela guarda, inclusive as
funções futuras. Estes cobram o que a forma não mostra: a guarda é mesmo a PRIMEIRA coisa que cada função faz (nada é gravado antes dela), o desfazer e o
refazer com a criação no ar cancelam e SÓ isso (o seguinte desfaz o passo anterior) e a guarda aguenta a janela sem teclado (`self.teclado` nasce no meio do
`__init__` e some se ligar o teclado falhar).

Os métodos são os de verdade, chamados com uma janela de mentira (como em test_executar_a_partir_daqui.py): o que o código tocar além do que a janela de
mentira oferece levanta AttributeError e o teste mostra o quê. O que acontece na janela com o Qt real (a tabela, o provisório, o arquivo) está em
tests/gui/test_teclado_inserir_ponta_a_ponta.py.
"""
import types

import pytest


class _Parou(Exception):
    """Levantada pela guarda de mentira: interrompe a função logo depois da guarda, antes de ela tocar em qualquer coisa (inclusive em diálogos do Qt)."""


class _Historico:
    def __init__(self, eventos, resultado=True):
        self._eventos, self.resultado = eventos, resultado

    def undo(self, mapa):
        self._eventos.append(("desfazer", mapa))
        return self.resultado

    def redo(self, mapa):
        self._eventos.append(("refazer", mapa))
        return self.resultado


class _Barra:
    def __init__(self, eventos):
        self._eventos = eventos

    def showMessage(self, texto, *_resto):
        self._eventos.append(("status", texto))


class _Janela:
    """O mínimo que a guarda e o desfazer/refazer usam de `self`; tudo o que acontece fica em `eventos`, na ordem."""

    def __init__(self, cancela=False, levantar=False):
        self.eventos = []
        self._cancela, self._levantar = cancela, levantar
        self._current_map = object()
        self.history = _Historico(self.eventos)
        self.status_bar = _Barra(self.eventos)
        self.recorder = types.SimpleNamespace(is_recording=True)

    def _cancelar_comando_novo(self):
        self.eventos.append("cancelar")
        if self._levantar:
            raise _Parou()
        return self._cancela

    def _restore_history_view(self):
        self.eventos.append("restaurar")


def _janela_real():
    from automationstudio.main_window import MainWindow
    return MainWindow


# Toda função da janela que grava o mapa, guarda uma foto dele no histórico ou troca o mapa atual, com os argumentos de uma chamada qualquer. Se uma
# função nova entrar nessa situação, os testes estáticos reprovam até ela ter a guarda; aqui entra o que ela deve fazer.
COM_GUARDA = [
    ("_on_chain_requested", ("B",)),
    ("_delete_current_map", ()),
    ("_on_map_selected", (None, None)),
    ("_on_map_edited", ("Editar comando",)),
    ("_on_timeline_edited", ()),
    ("_configure_current_map", ()),
    ("_save_current_map", ()),
    ("_finalize_recording", ()),
    ("_cancel_recording", ()),
    ("_finish_tutorial_demo", ()),
]
IDS = [nome.lstrip("_") for nome, _args in COM_GUARDA]


def _ate_a_guarda(nome, argumentos):
    """Chama o método real com a guarda levantando e devolve a janela de mentira. Se a função mexer em qualquer outra coisa ANTES da guarda (a janela de
    mentira não tem `project_manager`, `history.commit`, diálogos...), ou não chamar a guarda, o teste diz isso em vez de mostrar um erro solto."""
    janela = _Janela(levantar=True)
    try:
        getattr(_janela_real(), nome)(janela, *argumentos)
    except _Parou:
        return janela
    except AttributeError as erro:
        pytest.fail(f"`{nome}` mexeu em algo antes de cancelar o comando novo ({erro}); eventos até então: {janela.eventos}")
    pytest.fail(f"`{nome}` terminou sem chamar `self._cancelar_comando_novo()`; eventos: {janela.eventos}")


@pytest.mark.parametrize("nome, argumentos", COM_GUARDA, ids=IDS)
def test_a_guarda_e_a_primeira_coisa_que_a_funcao_faz(nome, argumentos):
    """Nada é gravado, guardado ou trocado antes da guarda: com ela levantando, a função nem chega ao resto."""
    assert _ate_a_guarda(nome, argumentos).eventos == ["cancelar"]


@pytest.mark.parametrize("nome, argumentos", COM_GUARDA, ids=IDS)
def test_a_guarda_chama_a_janela_uma_vez_so(nome, argumentos):
    """Uma chamada só: cancelar duas vezes mostraria a frase de cancelamento duas vezes e atrapalharia quem vem logo depois."""
    assert _ate_a_guarda(nome, argumentos).eventos.count("cancelar") == 1


def test_a_lista_do_teste_so_tem_metodos_que_existem():
    """`vars` (e não `getattr`): o dublê do Qt devolve um objeto qualquer para um nome que a classe não tem."""
    assert [nome for nome, _args in COM_GUARDA if not callable(vars(_janela_real()).get(nome))] == []


# ---- o desfazer e o refazer: com a criação no ar, cancelar É a resposta
DESFAZER_E_REFAZER = [("_undo_map", "desfazer", "Alteração desfeita."), ("_redo_map", "refazer", "Alteração refeita.")]
IDS_DE_HISTORIA = ["desfazer", "refazer"]


@pytest.mark.parametrize("nome, passo, mensagem", DESFAZER_E_REFAZER, ids=IDS_DE_HISTORIA)
def test_com_a_criacao_no_ar_o_desfazer_e_o_refazer_cancelam_e_so_isso(nome, passo, mensagem):
    """O Ctrl+Z no meio da criação cancela o comando novo e NÃO desfaz o passo anterior (o seguinte desfaz). O histórico não é tocado: se fosse, o `_pop`
    poria o mapa ao vivo, com o provisório, na pilha oposta."""
    janela = _Janela(cancela=True)
    resultado = getattr(_janela_real(), nome)(janela)
    assert resultado is None
    assert janela.eventos == ["cancelar"]


@pytest.mark.parametrize("nome, passo, mensagem", DESFAZER_E_REFAZER, ids=IDS_DE_HISTORIA)
def test_sem_criacao_no_ar_o_desfazer_e_o_refazer_fazem_o_de_sempre(nome, passo, mensagem):
    janela = _Janela(cancela=False)
    getattr(_janela_real(), nome)(janela)
    assert janela.eventos == ["cancelar", (passo, janela._current_map), "restaurar", ("status", mensagem)]


@pytest.mark.parametrize("nome, passo, mensagem", DESFAZER_E_REFAZER, ids=IDS_DE_HISTORIA)
def test_sem_nada_a_desfazer_ou_refazer_a_tela_nao_e_restaurada_nem_avisada(nome, passo, mensagem):
    janela = _Janela(cancela=False)
    janela.history.resultado = False
    getattr(_janela_real(), nome)(janela)
    assert janela.eventos == ["cancelar", (passo, janela._current_map)]


@pytest.mark.parametrize("nome, passo, mensagem", DESFAZER_E_REFAZER, ids=IDS_DE_HISTORIA)
def test_sem_mapa_aberto_o_desfazer_e_o_refazer_nao_tocam_no_historico(nome, passo, mensagem):
    janela = _Janela(cancela=False)
    janela._current_map = None
    getattr(_janela_real(), nome)(janela)
    assert janela.eventos == ["cancelar"]


# ---- a guarda em si
class _TecladoDeMentira:
    def __init__(self, resposta):
        self.resposta, self.chamadas = resposta, 0

    def cancelar_o_novo(self):
        self.chamadas += 1
        return self.resposta


def test_a_guarda_funciona_sem_o_teclado():
    """`self.teclado` nasce no meio do `__init__` (a guarda pode rodar antes) e some se ligar o teclado falhar: sem ele não há o que cancelar."""
    guarda = _janela_real()._cancelar_comando_novo
    assert guarda(types.SimpleNamespace()) is False
    assert guarda(types.SimpleNamespace(teclado=None)) is False


@pytest.mark.parametrize("resposta", [True, False])
def test_a_guarda_devolve_o_que_o_teclado_diz(resposta):
    teclado = _TecladoDeMentira(resposta)
    assert _janela_real()._cancelar_comando_novo(types.SimpleNamespace(teclado=teclado)) is resposta
    assert teclado.chamadas == 1


def test_a_guarda_devolve_sempre_um_bool():
    """O desfazer decide por ela (`if self._cancelar_comando_novo(): return`): um objeto qualquer que o teclado devolva vira True ou False."""
    teclado = _TecladoDeMentira(["algo"])
    assert _janela_real()._cancelar_comando_novo(types.SimpleNamespace(teclado=teclado)) is True
    teclado = _TecladoDeMentira(None)
    assert _janela_real()._cancelar_comando_novo(types.SimpleNamespace(teclado=teclado)) is False
