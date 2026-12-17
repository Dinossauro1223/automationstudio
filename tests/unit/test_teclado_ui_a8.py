"""A janela do teclado e o comando novo no ar (25.9, T3b, emenda A8): o COMPORTAMENTO dos métodos reais de `TecladoDaJanela` que a emenda acrescentou,
com uma janela de mentira e um relógio do Qt de mentira. Ficha: md/FICHA_TECLADO_T3B_25_9.md.

O comando novo do Insert mora, DESATIVADO, no mapa ao vivo até ser confirmado. Duas coisas da janela do teclado cuidam disso:

- o REGISTRO das remoções adiadas. Chamada de dentro de um aviso do Qt (a seleção mudou, o foco saiu), `remover_novo` não pode tirar o provisório na hora (o
  clique que mudou a seleção ainda está sendo tratado pela tabela): agenda a remoção para o laço de eventos (A4). Até lá o provisório AINDA ESTÁ no mapa, e
  quem fosse gravar o mapa o levaria junto. Por isso a remoção fica registrada, com uma ficha que não se repete, e `cancelar_o_novo` (que a janela principal
  chama antes de gravar, guardar no histórico ou trocar de mapa) a leva a termo NA HORA; o adiamento esquecido, ao rodar, não acha ficha e não faz nada (um id
  reaproveitado tiraria, depois, o provisório de uma criação NOVA);
- o FILTRO de teclas da tabela, que retém Ctrl/Alt + tecla enquanto há criação no ar (Ctrl+V colaria os comandos da área de transferência ao lado do
  provisório, Ctrl+X o recortaria), menos Ctrl+Z e Ctrl+Y (esses seguem, para a janela cancelar a criação).

Os métodos são os de verdade, ligados a uma janela de mentira (`types.MethodType`) e ao `QTimer` de mentira que guarda os adiamentos e os roda quando o teste
manda, como o laço de eventos faria. O que o Qt entrega (a ordem real dos avisos, o foco, o clique) está em tests/gui/test_teclado_inserir_ponta_a_ponta.py.
"""
import types

import pytest

from automationstudio import teclado_ui
from automationstudio.teclado_edicao import Tecla
from automationstudio.teclado_ui import TecladoDaJanela


class _Relogio:
    """O `QTimer` de mentira: `singleShot` guarda a chamada; `rodar` a executa (e as que ela agendar na hora) como o laço de eventos faria."""

    def __init__(self):
        self.adiados = []

    def singleShot(self, milissegundos, chamada):
        self.adiados.append((milissegundos, chamada))

    def rodar(self):
        fila, self.adiados = self.adiados, []
        for _ms, chamada in fila:
            chamada()


class _Ligacao:
    """A ligação de mentira que `TecladoDaJanela` consulta: guarda cada chamada, na ordem."""

    def __init__(self, cancela=False, reter=False, consome=False, ao_cancelar=None, levanta=None):
        self.chamadas = []
        self._cancela, self._reter, self._consome, self._ao_cancelar, self._levanta = cancela, reter, consome, ao_cancelar, levanta

    def capturando(self):
        return False

    def cancelar_o_novo(self):
        self.chamadas.append("cancelar_o_novo")
        if self._levanta is not None:
            raise self._levanta
        if self._ao_cancelar is not None:
            self._ao_cancelar()
        return self._cancela

    def combinacao_chegou(self, tecla):
        self.chamadas.append(("combinacao_chegou", tecla.nome))

    def reter_combinacao(self, tecla):
        self.chamadas.append(("reter_combinacao", tecla.nome))
        return self._reter

    def tecla_pressionada(self, tecla, repeticao):
        self.chamadas.append(("tecla_pressionada", tecla.nome, repeticao))
        return self._consome


METODOS = ("remover_novo", "_tirar_o_adiado", "_tirar_os_adiados", "cancelar_o_novo", "_tecla_apertada")


def _janela(ligacao=None, ativo=True, provisorio=None, antes=(), notificando=False, tabela=None, editor=None, traduzir=None):
    """Uma janela do teclado de mentira com os métodos de verdade ligados. `tiradas` guarda cada `(provisório, seleção de antes)` que a janela tirou do mapa."""
    janela = types.SimpleNamespace(
        _ativo=ativo, _ligacao=ligacao, _provisorio=provisorio, _selecao_antes=list(antes), _notificando=notificando, _adiados={}, _proximo_adiado=0, tiradas=[],
        _tabela=types.SimpleNamespace(table=tabela), _editor=editor, _tradutor=types.SimpleNamespace(traduzir=traduzir or (lambda _evento, captura: Tecla(nome="A"))))
    janela._tirar_o_provisorio = lambda provisorio, antes: janela.tiradas.append((provisorio, antes))
    for nome in METODOS:
        setattr(janela, nome, types.MethodType(vars(TecladoDaJanela)[nome], janela))
    return janela


# Sem fixtures deste arquivo: o executor mínimo (tests/testsupport/run_minimal.py) só conhece as do conftest. Cada teste pede o que precisa.
def _relogio(monkeypatch):
    falso = _Relogio()
    monkeypatch.setattr(teclado_ui, "QTimer", falso)
    return falso


def _registros(monkeypatch):
    """O log de execução de mentira: `(onde, tipo do erro)` de cada erro que a janela do teclado engoliu."""
    lista = []
    monkeypatch.setattr(teclado_ui, "_registrar", lambda onde, erro: lista.append((onde, type(erro).__name__)))
    return lista


def _sem_foco(monkeypatch):
    """Sem janela ativa o `QApplication.focusWidget()` é None, que o filtro trata como "o foco é desta tabela"."""
    monkeypatch.setattr(teclado_ui, "QApplication", types.SimpleNamespace(focusWidget=lambda: None))


# ---- remover_novo: na hora, ou adiado e registrado
def test_sem_provisorio_remover_nao_faz_nada_e_diz_que_nao_havia(monkeypatch):
    relogio = _relogio(monkeypatch)
    janela = _janela()
    assert janela.remover_novo() is False
    assert janela.tiradas == [] and relogio.adiados == [] and janela._adiados == {}


def test_fora_de_um_aviso_do_qt_o_provisorio_sai_na_hora(monkeypatch):
    relogio = _relogio(monkeypatch)
    janela = _janela(provisorio="P", antes=["a", "b"])
    assert janela.remover_novo() is True
    assert janela.tiradas == [("P", ["a", "b"])]
    assert relogio.adiados == [] and janela._adiados == {}
    assert janela._provisorio is None and janela._selecao_antes == []


def test_dentro_de_um_aviso_do_qt_a_remocao_espera_o_laco_de_eventos_e_fica_registrada(monkeypatch):
    relogio = _relogio(monkeypatch)
    janela = _janela(provisorio="P", antes=["a"], notificando=True)
    assert janela.remover_novo() is True
    assert janela.tiradas == [], "a tabela ainda está tratando o clique: o provisório não pode sair antes do laço de eventos"
    assert janela._provisorio is None and janela._selecao_antes == []   # a janela já "não tem" a criação: o que sobra é o registro
    assert list(janela._adiados.values()) == [("P", ["a"])]
    assert [milissegundos for milissegundos, _chamada in relogio.adiados] == [0]
    relogio.rodar()
    assert janela.tiradas == [("P", ["a"])]
    assert janela._adiados == {}


def test_cada_remocao_adiada_ganha_uma_ficha_que_nao_se_repete(monkeypatch):
    relogio = _relogio(monkeypatch)
    janela = _janela(provisorio="P1", notificando=True)
    janela.remover_novo()
    janela._provisorio = "P2"
    janela.remover_novo()
    assert len(janela._adiados) == 2
    assert sorted(janela._adiados.values()) == [("P1", []), ("P2", [])]
    relogio.rodar()
    assert sorted(provisorio for provisorio, _antes in janela.tiradas) == ["P1", "P2"] and janela._adiados == {}


# ---- cancelar_o_novo: leva a termo na hora o que o Qt ainda não deixou fazer
def test_cancelar_leva_a_termo_na_hora_a_remocao_adiada(monkeypatch):
    relogio = _relogio(monkeypatch)
    janela = _janela(ligacao=_Ligacao(cancela=False), provisorio="P", antes=["a"], notificando=True)
    janela.remover_novo()
    assert janela.tiradas == []
    assert janela.cancelar_o_novo() is True, "havia uma remoção pendente: a janela principal precisa saber que a criação foi cancelada"
    assert janela.tiradas == [("P", ["a"])], "o provisório tem de sair do mapa ANTES de a janela principal gravar"
    assert janela._adiados == {}


def test_o_adiamento_esquecido_nao_tira_de_novo_nem_tira_a_criacao_seguinte(monkeypatch):
    """O timer do adiamento ainda vai rodar, depois de a remoção já ter sido levada a termo; entre uma coisa e outra o dono começou OUTRA criação. O timer
    esquecido não acha ficha e não faz nada: nem tira o provisório de novo, nem tira o da criação nova."""
    relogio = _relogio(monkeypatch)
    janela = _janela(ligacao=_Ligacao(), provisorio="P1", notificando=True)
    janela.remover_novo()
    janela.cancelar_o_novo()
    janela._provisorio, janela._selecao_antes, janela._notificando = "P2", ["x"], False   # a criação seguinte, já no mapa
    relogio.rodar()                                                                       # o timer esquecido roda agora
    assert janela.tiradas == [("P1", [])], "o timer esquecido mexeu no mapa"
    assert janela._provisorio == "P2" and janela._selecao_antes == ["x"], "o timer esquecido tirou a criação seguinte"


def test_sem_remocao_adiada_nem_criacao_cancelar_devolve_falso(monkeypatch):
    relogio = _relogio(monkeypatch)
    janela = _janela(ligacao=_Ligacao(cancela=False))
    assert janela.cancelar_o_novo() is False
    assert janela.tiradas == []


def test_cancelar_devolve_o_que_a_ligacao_diz_se_nao_ha_remocao_adiada(monkeypatch):
    relogio = _relogio(monkeypatch)
    assert _janela(ligacao=_Ligacao(cancela=True)).cancelar_o_novo() is True
    assert _janela(ligacao=_Ligacao(cancela=False)).cancelar_o_novo() is False


def test_cancelar_pede_a_ligacao_uma_vez_so(monkeypatch):
    relogio = _relogio(monkeypatch)
    ligacao = _Ligacao(cancela=True)
    _janela(ligacao=ligacao).cancelar_o_novo()
    assert ligacao.chamadas == ["cancelar_o_novo"]


def test_a_remocao_que_a_propria_ligacao_pede_dentro_de_um_aviso_tambem_sai_na_hora(monkeypatch):
    """O Esc do cancelamento faz a ligação chamar `remover_novo`; se a janela principal pede o cancelamento dentro de um aviso do Qt, essa remoção é adiada e
    registrada, e `cancelar_o_novo` a leva a termo ainda DEPOIS da ligação, na mesma chamada: a ordem (ligação primeiro, registro depois) é o que garante."""
    relogio = _relogio(monkeypatch)
    janela = _janela(provisorio="P", antes=["a"], notificando=True)
    janela._ligacao = _Ligacao(cancela=True, ao_cancelar=janela.remover_novo)
    assert janela.cancelar_o_novo() is True
    assert janela.tiradas == [("P", ["a"])]
    assert janela._adiados == {}
    relogio.rodar()
    assert janela.tiradas == [("P", ["a"])], "o timer rodou depois e tirou de novo"


def test_janela_inativa_ou_sem_ligacao_cancelar_nao_faz_nada(monkeypatch):
    relogio = _relogio(monkeypatch)
    ligacao = _Ligacao(cancela=True)
    inativa = _janela(ligacao=ligacao, ativo=False, provisorio="P", notificando=True)
    inativa.remover_novo()
    assert inativa.cancelar_o_novo() is False
    assert ligacao.chamadas == [] and inativa.tiradas == []
    assert _janela(ligacao=None).cancelar_o_novo() is False


def test_um_erro_do_teclado_nao_escapa_para_a_janela_principal(monkeypatch):
    """`cancelar_o_novo` roda no meio do gravar/desfazer da janela principal: o erro vai para o log e a resposta é "nada cancelado"."""
    relogio = _relogio(monkeypatch)
    registros = _registros(monkeypatch)
    janela = _janela(ligacao=_Ligacao(levanta=RuntimeError("quebrou")))
    assert janela.cancelar_o_novo() is False
    assert registros == [("cancelar_o_novo", "RuntimeError")]


def test_um_erro_na_remocao_adiada_nao_escapa_do_timer(monkeypatch):
    relogio = _relogio(monkeypatch)
    registros = _registros(monkeypatch)
    janela = _janela(provisorio="P", notificando=True)
    janela._tirar_o_provisorio = lambda *_args: (_ for _ in ()).throw(RuntimeError("quebrou"))
    janela.remover_novo()
    relogio.rodar()   # um erro que escapasse aqui derrubaria o teste
    assert registros == [("_tirar_o_adiado", "RuntimeError")]


# ---- o filtro de teclas da tabela
class _Evento:
    def __init__(self, repeticao=False):
        self._repeticao = repeticao

    def isAutoRepeat(self):
        return self._repeticao


TABELA, EDITOR, OUTRO = object(), object(), object()


def _com_tecla(ligacao, tecla, objeto=TABELA):
    janela = _janela(ligacao=ligacao, tabela=TABELA, editor=EDITOR, traduzir=lambda _evento, captura: tecla)
    return janela, janela._tecla_apertada(objeto, _Evento())


def test_o_filtro_retem_a_combinacao_na_tabela_com_a_criacao_no_ar_sem_consultar_as_teclas_comuns(monkeypatch):
    _sem_foco(monkeypatch)
    ligacao = _Ligacao(reter=True, consome=False)
    _janela_, retida = _com_tecla(ligacao, Tecla(nome="V", ctrl=True))
    assert retida is True
    assert ligacao.chamadas == [("combinacao_chegou", "V"), ("reter_combinacao", "V")], "a combinação retida não pode passar pelo `tecla_pressionada`, mas é contada (A8c)"


def test_o_filtro_deixa_seguir_a_combinacao_que_a_ligacao_nao_retem(monkeypatch):
    _sem_foco(monkeypatch)
    ligacao = _Ligacao(reter=False, consome=False)
    _janela_, retida = _com_tecla(ligacao, Tecla(nome="Z", ctrl=True))
    assert retida is False
    assert ligacao.chamadas == [("combinacao_chegou", "Z"), ("reter_combinacao", "Z"), ("tecla_pressionada", "Z", False)]


def test_o_filtro_entrega_a_tecla_comum_a_ligacao_depois_de_perguntar_se_retem(monkeypatch):
    _sem_foco(monkeypatch)
    ligacao = _Ligacao(reter=False, consome=True)
    _janela_, retida = _com_tecla(ligacao, Tecla(nome="ENTER"))
    assert retida is True
    assert ligacao.chamadas == [("combinacao_chegou", "ENTER"), ("reter_combinacao", "ENTER"), ("tecla_pressionada", "ENTER", False)]


# ---- (A8c) o filtro conta a tecla da tabela à ligação, antes de qualquer outra pergunta
TECLAS_DA_TABELA = [Tecla(nome="V", ctrl=True), Tecla(nome="C", ctrl=True), Tecla(nome="Z", alt=True), Tecla(nome="Q", ctrl=True, alt=True), Tecla(nome="V"),
                    Tecla(nome="V", shift=True), Tecla(nome="ENTER"), Tecla(nome="CTRL"), Tecla(nome="ALT"), Tecla(nome="SHIFT"), Tecla(nome="F", ctrl=True, shift=True)]
IDS_DA_TABELA = ["ctrl+v", "ctrl+c", "alt+z", "ctrl+alt+q", "v", "shift+v", "enter", "ctrl", "alt", "shift", "ctrl+shift+f"]


@pytest.mark.parametrize("consome", [False, True])
@pytest.mark.parametrize("reter", [False, True])
@pytest.mark.parametrize("tecla", TECLAS_DA_TABELA, ids=IDS_DA_TABELA)
def test_o_filtro_conta_toda_tecla_da_tabela_a_ligacao_antes_de_perguntar_se_a_retem_e_a_resposta_segue_sendo_dela(tecla, reter, consome, monkeypatch):
    """A janela não decide o que é combinação (quem decide é a ligação): conta TODA tecla da tabela, e a conta é a primeira chamada, antes da pergunta da retenção
    (a combinação retida nunca chegaria a `tecla_pressionada`). Contar não muda o destino da tecla: continua sendo o da retenção e, depois, o da ligação."""
    _sem_foco(monkeypatch)
    ligacao = _Ligacao(reter=reter, consome=consome)
    _janela_, retida = _com_tecla(ligacao, tecla)
    esperado = [("combinacao_chegou", tecla.nome), ("reter_combinacao", tecla.nome)] + ([] if reter else [("tecla_pressionada", tecla.nome, False)])
    assert ligacao.chamadas == esperado
    assert retida is (True if reter else consome)


def test_o_filtro_conta_a_tecla_depois_de_traduzi_la_com_a_mesma_tecla_que_pergunta_e_entrega(monkeypatch):
    """Uma só tradução por aperto: a ligação conta, pergunta e recebe a MESMA tecla (o Qt não a traduz de novo a cada pergunta)."""
    _sem_foco(monkeypatch)
    traducoes, vistas = [], []

    def traduzir(_evento, captura):
        traducoes.append(captura)
        return Tecla(nome="C", ctrl=True)

    class _Espia(_Ligacao):
        def combinacao_chegou(self, tecla):
            vistas.append(tecla)

        def reter_combinacao(self, tecla):
            vistas.append(tecla)
            return False

        def tecla_pressionada(self, tecla, repeticao):
            vistas.append(tecla)
            return False

    janela = _janela(ligacao=_Espia(), tabela=TABELA, editor=EDITOR, traduzir=traduzir)
    assert janela._tecla_apertada(TABELA, _Evento()) is False
    assert traducoes == [False], "traduziu uma vez só (a ligação de mentira não está capturando)"
    assert len(vistas) == 3 and vistas[0] is vistas[1] is vistas[2]


def test_o_filtro_nao_retem_nada_no_editor_de_texto_em_linha(monkeypatch):
    """O editor de texto em linha cola e recorta o próprio texto: o Ctrl+V dele não é da lista de comandos."""
    _sem_foco(monkeypatch)
    ligacao = _Ligacao(reter=True, consome=False)
    _janela_, retida = _com_tecla(ligacao, Tecla(nome="V", ctrl=True), objeto=EDITOR)
    assert retida is False
    assert ligacao.chamadas == [("tecla_pressionada", "V", False)]


def test_o_filtro_ignora_o_que_nao_e_a_tabela_nem_o_editor(monkeypatch):
    _sem_foco(monkeypatch)
    ligacao = _Ligacao(reter=True, consome=True)
    _janela_, retida = _com_tecla(ligacao, Tecla(nome="V", ctrl=True), objeto=OUTRO)
    assert retida is False and ligacao.chamadas == []
