"""As regras do módulo Qt da lista de atalhos (automationstudio/atalhos_ui.py), conferidas SEM o Qt, com dublês (25.9, T4b; ficha md/FICHA_TECLADO_T4B_25_9.md).

O que depende do Qt de verdade (o diálogo na tela, o foco, o balão do botão) é provado em tests/gui/test_atalhos_janela.py. Aqui ficam as DECISÕES, que dão para
conferir com objetos de mentira, como no módulo do foco (tests/unit/test_teclado_foco_ui_regras.py):

- `tratar_o_f1`: o filtro do aplicativo vê TODO evento de TODO objeto; só o F1 sozinho, apertado (não repetido), num widget da janela principal e fora de uma edição pelo teclado
  abre a lista, e só então consome o evento. O resto passa adiante sem nem traduzir a tecla;
- `abrir_a_lista` e `_ao_fechar`: um diálogo só, reconstruído com as teclas de hoje; ao fechar o foco volta ao widget que o tinha (se ainda existe e aceita foco),
  senão à lista de comandos, e o diálogo é descartado;
- `lista_aberta`: o que o Esc do aplicativo pergunta para ceder;
- `atualizar_as_dicas` e `ligar_as_dicas`: o balão de cada botão com a tecla DE VERDADE (a da ação no Qt, ou a de controle que o plano de ativação registrou), sem prometer
  uma tecla que não dispara, e só mexendo no balão quando ele muda (mexer emite `changed`, que refaz o balão);
- `TecladoDaJanela.bip`: respeita a opção "Som de confirmação" na hora de tocar.

Todo erro de uma dessas peças vai ao log com a marca `TECLADO_ATALHOS erro=` e a interface segue: o filtro de eventos de um aplicativo nunca pode levantar exceção."""
import enum
import importlib
from types import SimpleNamespace

import pytest

from automationstudio import atalhos_do_teclado as ad
from automationstudio import teclado_ui as tui
from automationstudio.ativacao import Registro
from automationstudio.teclado_edicao import Tecla


class _ModuloAusente:
    """O lugar de `atalhos_ui` enquanto ele não existe (a rodada vermelha): cada acesso falha COM A CAUSA. Importar direto derrubaria a coleta (o pytest aborta a sessão inteira
    com um erro de coleta) e esconderia o resto da suíte; assim cada teste daqui falha sozinho, dizendo o que falta."""

    def __getattr__(self, nome):
        raise AssertionError(f"falta automationstudio/atalhos_ui.py (T4b: tudo o que é Qt do T4b mora nele); o teste precisou de {nome!r}")


def _importar_o_modulo_da_interface():
    try:
        return importlib.import_module("automationstudio.atalhos_ui")
    except ModuleNotFoundError as erro:
        if erro.name != "automationstudio.atalhos_ui":   # só a falta DELE é perdoada: um erro dentro dele estoura na coleta
            raise
        return _ModuloAusente()


aui = _importar_o_modulo_da_interface()

KEY_PRESS, KEY_RELEASE, MOUSE_MOVE = 6, 7, 5
CTRL, SHIFT, ALT, META, KEYPAD = 1 << 26, 1 << 25, 1 << 27, 1 << 28, 1 << 29
ENTER_DA_LETRA, ENTER_DO_NUMERICO, ESPACO, ESC, LETRA_A = 100, 101, 102, 103, 104
_QT = SimpleNamespace(ControlModifier=CTRL, ShiftModifier=SHIFT, AltModifier=ALT, MetaModifier=META, KeypadModifier=KEYPAD, OtherFocusReason="outra-razao",
                      Key_Return=ENTER_DA_LETRA, Key_Enter=ENTER_DO_NUMERICO, Key_Space=ESPACO, Key_Escape=ESC, WindowContextHelpButtonHint="botao-de-ajuda")
_QEVENT = SimpleNamespace(KeyPress=KEY_PRESS, KeyRelease=KEY_RELEASE, MouseMove=MOUSE_MOVE)
_QKEYSEQUENCE = SimpleNamespace(PortableText="portavel")

TECLAS_DE_FABRICA = {"emergency": "F12", "pause": "F9", "resume": "F10", "record_toggle": "F8", "record_cancel": "F11"}
ACAO_DO_REGISTRO = {"emergency": "control:emergency", "pause": "control:pause", "resume": "control:resume", "record_toggle": "record:toggle", "record_cancel": "record:cancel"}


# ------------------------------------------------------------------------------------------------ os dublês
class _Evento:
    """Um QKeyEvent de mentira: a `tecla` é o que o tradutor (também de mentira) devolve para ele."""

    def __init__(self, tecla=None, tipo=KEY_PRESS, repeticao=False, modificadores=0, codigo=0):
        self.tecla = Tecla("F1") if tecla is None else tecla
        self._tipo, self._repeticao, self._modificadores, self._codigo = tipo, repeticao, modificadores, codigo
        self.aceitos = 0

    def accept(self):
        self.aceitos += 1

    def type(self):
        return self._tipo

    def isAutoRepeat(self):
        return self._repeticao

    def modifiers(self):
        return self._modificadores

    def key(self):
        return self._codigo


class _Tradutor:
    def __init__(self):
        self.chamadas = []

    def traduzir(self, evento, captura=False):
        self.chamadas.append(evento)
        return evento.tecla


class _Widget:
    """O dublê de QWidget: `isinstance(x, QWidget)` do módulo vale para ele (o teste troca `aui.QWidget` por esta classe)."""

    def __init__(self, janela=None, *, vivo=True, visivel=True, habilitado=True):
        self._janela, self.vivo, self.visivel, self.habilitado = janela, vivo, visivel, habilitado
        self.focos = []

    def window(self):
        return self._janela

    def objectName(self):
        if not self.vivo:
            raise RuntimeError("Internal C++ object (_Widget) already deleted.")
        return "w"

    def isVisible(self):
        return self.visivel

    def isEnabled(self):
        return self.habilitado

    def setFocus(self, razao=None):
        self.focos.append(razao)


class _Sinal:
    def __init__(self):
        self.ligados = []

    def connect(self, funcao):
        self.ligados.append(funcao)

    def emit(self, *args):
        for funcao in list(self.ligados):
            funcao(*args)


class _Dialogo(_Widget):
    """O dublê do `DialogoDosAtalhos`: guarda com que foi montado e o que lhe pediram."""
    criados = []

    def __init__(self, janela, conteudo):
        super().__init__(janela)
        self.conteudo = conteudo
        self.finished = _Sinal()
        self.aberto = 0
        self.destacado = 0
        self.apagado = 0
        self.visivel = False
        _Dialogo.criados.append(self)

    def open(self):
        self.aberto += 1
        self.visivel = True

    def raise_(self):
        self.destacado += 1

    def activateWindow(self):
        self.destacado += 1

    def deleteLater(self):
        self.apagado += 1


class _Sequencia:
    def __init__(self, texto, formatos):
        self._texto, self._formatos = texto, formatos

    def toString(self, formato):
        self._formatos.append(formato)
        return self._texto


class _Gerenciador:
    """O `GlobalHotkeyManager` de mentira: `available` é uma propriedade de classe no de verdade e aqui lê o estado do teste na hora de perguntar."""

    def __init__(self, estado):
        self._estado = estado

    @property
    def available(self):
        return self._estado.disponivel


class _Acao:
    """Uma QAction de mentira: `toolTip()` devolve o texto enquanto ninguém pôs um balão (como o Qt) e `setToolTip` emite `changed` se o balão guardado muda."""

    def __init__(self, texto, atalho=""):
        self._texto, self._atalho, self._dica = texto, atalho, None
        self.changed = _Sinal()
        self.dicas_postas = []
        self.formatos = []

    def text(self):
        return self._texto

    def setText(self, texto):
        self._texto = texto
        self.changed.emit()

    def shortcut(self):
        return _Sequencia(self._atalho, self.formatos)

    def toolTip(self):
        return self._texto if self._dica is None else self._dica

    def setToolTip(self, texto):
        self.dicas_postas.append(texto)
        if self._dica != texto:
            self._dica = texto
            self.changed.emit()


def _janela(editando=False, disponivel=True, registros=(), tabela=None):
    """A janela principal de mentira: só o que o módulo lê. `editando`, `disponivel` e `registros` podem ser trocados depois (são atributos de `janela.estado`)."""
    estado = SimpleNamespace(editando=editando, disponivel=disponivel, registros=list(registros), planos=0)
    janela = SimpleNamespace(estado=estado)
    janela._teclado_editando = lambda: estado.editando
    janela.hotkey_manager = _Gerenciador(estado)

    def plano():
        estado.planos += 1
        return SimpleNamespace(registros=list(estado.registros))

    janela.ativacao = SimpleNamespace(plano=plano)
    janela.command_table = SimpleNamespace(table=tabela if tabela is not None else _Widget(janela))
    return janela


def _registros(**teclas):
    """Os registros de controle do plano: `_registros(pause="F9")`; um mapa de automação também entra, para ver que ele não vira tecla de controle."""
    itens = [Registro(tecla=tecla, acao=ACAO_DO_REGISTRO[chave], nome=chave, e_mapa=False) for chave, tecla in teclas.items()]
    itens.append(Registro(tecla="Ctrl+Shift+Alt+1", acao="map:Click", nome="Click", e_mapa=True))
    return itens


def _preparar(monkeypatch, abre=True):
    """Instala os dublês do Qt, um tradutor que devolve a tecla do evento e uma `abrir_a_lista` que só conta. Devolve (log, aberturas, tradutor)."""
    monkeypatch.setattr(aui, "Qt", _QT)
    monkeypatch.setattr(aui, "QEvent", _QEVENT)
    monkeypatch.setattr(aui, "QWidget", _Widget)
    monkeypatch.setattr(aui, "QKeySequence", _QKEYSEQUENCE)
    log = []
    monkeypatch.setattr(aui, "_append_runtime_log", log.append)
    tradutor = _Tradutor()
    monkeypatch.setattr(aui, "_tradutor", lambda: tradutor)
    aberturas = []
    monkeypatch.setattr(aui, "abrir_a_lista", lambda janela: aberturas.append(janela) or (object() if abre else None))
    return log, aberturas, tradutor


# ================================================================================================ tratar_o_f1: a tabela da decisão
def test_o_f1_puro_num_widget_da_janela_abre_a_lista_uma_vez_e_consome_o_evento(monkeypatch):
    log, aberturas, tradutor = _preparar(monkeypatch)
    janela = _janela()
    evento = _Evento()
    assert aui.tratar_o_f1(janela, _Widget(janela), evento) is True
    assert aberturas == [janela] and tradutor.chamadas == [evento] and log == []


CASOS_QUE_NAO_ABREM = [
    ("ctrl", dict(tecla=Tecla("F1", ctrl=True)), "janela", False),
    ("shift", dict(tecla=Tecla("F1", shift=True)), "janela", False),
    ("alt", dict(tecla=Tecla("F1", alt=True)), "janela", False),
    ("meta", dict(modificadores=META), "janela", False),
    ("repeticao-de-quem-segura", dict(repeticao=True), "janela", False),
    ("outra-tecla", dict(tecla=Tecla("F2")), "janela", False),
    ("tecla-sem-nome", dict(tecla=Tecla("")), "janela", False),
    ("letra-f", dict(tecla=Tecla("F", texto="f")), "janela", False),
    ("widget-de-outra-janela", {}, "outra-janela", False),
    ("widget-sem-janela", {}, "sem-janela", False),
    ("objeto-que-nao-e-widget", {}, "nao-widget", False),
    ("editando-pelo-teclado", {}, "janela", True),
    ("solta-o-f1", dict(tipo=KEY_RELEASE), "janela", False),
    ("mouse-passando", dict(tipo=MOUSE_MOVE), "janela", False),
]


@pytest.mark.parametrize("evento, onde, editando", [(c[1], c[2], c[3]) for c in CASOS_QUE_NAO_ABREM], ids=[c[0] for c in CASOS_QUE_NAO_ABREM])
def test_o_que_nao_e_o_f1_puro_e_unico_numa_janela_livre_passa_adiante_sem_abrir(evento, onde, editando, monkeypatch):
    log, aberturas, _tradutor = _preparar(monkeypatch)
    janela = _janela(editando=editando)
    objeto = {"janela": _Widget(janela), "outra-janela": _Widget(_janela()), "sem-janela": _Widget(None), "nao-widget": object()}[onde]
    assert aui.tratar_o_f1(janela, objeto, _Evento(**evento)) is False
    assert aberturas == [] and log == []


@pytest.mark.parametrize("evento, onde", [(dict(tipo=KEY_RELEASE), "janela"), (dict(tipo=MOUSE_MOVE), "janela"), ({}, "nao-widget")], ids=["solta", "mouse", "nao-widget"])
def test_so_o_aperto_de_tecla_de_um_widget_chega_a_ser_traduzido(evento, onde, monkeypatch):
    """O filtro do aplicativo vê todo evento (cada movimento do mouse): o que não é o aperto de uma tecla de um widget nem gasta a tradução."""
    _log, _aberturas, tradutor = _preparar(monkeypatch)
    janela = _janela()
    objeto = _Widget(janela) if onde == "janela" else object()
    assert aui.tratar_o_f1(janela, objeto, _Evento(**evento)) is False
    assert tradutor.chamadas == []


def test_se_a_lista_nao_chegou_a_abrir_o_f1_nao_e_consumido(monkeypatch):
    """`abrir_a_lista` devolve None quando falhou (e registrou o erro): consumir a tecla sem mostrar nada deixaria a pessoa sem saber por que o F1 não fez nada."""
    _log, aberturas, _tradutor = _preparar(monkeypatch, abre=False)
    janela = _janela()
    assert aui.tratar_o_f1(janela, _Widget(janela), _Evento()) is False
    assert aberturas == [janela], "tentou abrir (a regra mandou), só não consumiu"


def test_o_f1_numa_edicao_pelo_teclado_e_a_tecla_proposta_e_nao_abre_a_lista(monkeypatch):
    _log, aberturas, _tradutor = _preparar(monkeypatch)
    janela = _janela(editando=True)
    assert aui.tratar_o_f1(janela, _Widget(janela), _Evento()) is False and aberturas == []
    janela.estado.editando = False
    assert aui.tratar_o_f1(janela, _Widget(janela), _Evento()) is True and aberturas == [janela], "a pergunta é refeita a cada tecla (não fica guardada)"


def test_um_erro_na_decisao_vai_ao_log_com_a_marca_e_o_evento_segue_para_o_widget(monkeypatch):
    log, aberturas, _tradutor = _preparar(monkeypatch)
    janela = _janela()

    def quebrada():
        raise RuntimeError("boom")

    janela._teclado_editando = quebrada
    assert aui.tratar_o_f1(janela, _Widget(janela), _Evento()) is False
    assert aberturas == [] and len(log) == 1
    assert log[0].startswith("TECLADO_ATALHOS erro=RuntimeError: boom") and "tratar_o_f1" in log[0], log


def test_o_tradutor_de_teclas_e_um_so_e_so_nasce_quando_alguem_precisa(monkeypatch):
    nascidos = []

    class _Fabrica:
        def __init__(self, qt):
            nascidos.append(qt)

    monkeypatch.setattr(aui, "Qt", _QT)
    monkeypatch.setattr(aui, "TradutorDeTeclas", _Fabrica)
    monkeypatch.setattr(aui, "_TRADUTOR", None)
    assert nascidos == [], "importar o módulo não cria o tradutor (ele lê todos os Key_* do Qt)"
    primeiro = aui._tradutor()
    assert aui._tradutor() is primeiro and nascidos == [_QT], "uma instância só, criada com o `Qt` do módulo"


# ================================================================================================ lista_aberta (o que o Esc do aplicativo pergunta)
@pytest.mark.parametrize("como, esperado", [("sem-atributo", False), ("nenhum", False), ("apagado", False), ("escondido", False), ("visivel", True)],
                         ids=["sem-atributo", "nenhum", "apagado", "escondido", "visivel"])
def test_a_lista_so_esta_aberta_com_um_dialogo_vivo_e_visivel(como, esperado, monkeypatch):
    _preparar(monkeypatch)
    janela = _janela()
    if como != "sem-atributo":
        janela._dialogo_dos_atalhos = {"nenhum": None, "apagado": _Widget(vivo=False), "escondido": _Widget(visivel=False), "visivel": _Widget()}[como]
    assert aui.lista_aberta(janela) is esperado


def test_um_erro_ao_perguntar_se_a_lista_esta_aberta_conta_como_fechada_e_vai_ao_log(monkeypatch):
    log, _aberturas, _tradutor = _preparar(monkeypatch)
    janela = _janela()

    class _Quebrado(_Widget):
        def isVisible(self):
            raise RuntimeError("boom")

    janela._dialogo_dos_atalhos = _Quebrado()
    assert aui.lista_aberta(janela) is False and len(log) == 1 and "lista_aberta" in log[0]


# ================================================================================================ teclas_globais
def test_sem_o_gerenciador_de_teclas_globais_nao_ha_teclas_globais_e_o_plano_nem_e_lido(monkeypatch):
    _preparar(monkeypatch)
    janela = _janela(disponivel=False, registros=_registros(pause="F9"))
    assert aui.teclas_globais(janela) is None and janela.estado.planos == 0


def test_com_o_gerenciador_as_teclas_globais_sao_as_de_controle_que_o_plano_registrou(monkeypatch):
    _preparar(monkeypatch)
    janela = _janela(registros=_registros(**TECLAS_DE_FABRICA))
    assert aui.teclas_globais(janela) == TECLAS_DE_FABRICA and janela.estado.planos == 1


def test_a_tecla_de_controle_que_o_plano_nao_registrou_nao_aparece(monkeypatch):
    """Repetida, vazia ou inválida o plano não a registra: a lista e os balões não prometem uma tecla que não dispara."""
    _preparar(monkeypatch)
    janela = _janela(registros=_registros(emergency="F12", pause="F9", record_toggle="F8"))
    assert aui.teclas_globais(janela) == {"emergency": "F12", "pause": "F9", "record_toggle": "F8"}


# ================================================================================================ abrir_a_lista
def _preparar_a_abertura(monkeypatch, focado=None):
    """Como `_preparar`, mas com a `abrir_a_lista` VERDADEIRA, o diálogo de mentira e um `QApplication.focusWidget()` que devolve `focado`."""
    monkeypatch.setattr(aui, "Qt", _QT)
    monkeypatch.setattr(aui, "QEvent", _QEVENT)
    monkeypatch.setattr(aui, "QWidget", _Widget)
    monkeypatch.setattr(aui, "QKeySequence", _QKEYSEQUENCE)
    log = []
    monkeypatch.setattr(aui, "_append_runtime_log", log.append)
    _Dialogo.criados = []
    monkeypatch.setattr(aui, "DialogoDosAtalhos", _Dialogo)
    monkeypatch.setattr(aui, "QApplication", SimpleNamespace(focusWidget=lambda: focado))
    return log


def _conteudo_esperado(globais):
    return ad.html_da_lista(ad.secoes(globais))


def test_abrir_a_lista_monta_o_texto_com_as_teclas_de_hoje_guarda_o_dialogo_e_o_abre_sem_laco_aninhado(monkeypatch):
    log = _preparar_a_abertura(monkeypatch)
    janela = _janela(registros=_registros(**TECLAS_DE_FABRICA))
    dialogo = aui.abrir_a_lista(janela)
    assert dialogo is _Dialogo.criados[0] and len(_Dialogo.criados) == 1 and janela._dialogo_dos_atalhos is dialogo
    assert dialogo.conteudo == _conteudo_esperado(TECLAS_DE_FABRICA) and dialogo._janela is janela, "filho da janela principal, com o texto da lista de hoje"
    assert dialogo.aberto == 1 and len(dialogo.finished.ligados) == 1 and log == []


def test_sem_o_gerenciador_a_lista_diz_que_as_teclas_globais_nao_estao_disponiveis(monkeypatch):
    _preparar_a_abertura(monkeypatch)
    janela = _janela(disponivel=False, registros=_registros(**TECLAS_DE_FABRICA))
    dialogo = aui.abrir_a_lista(janela)
    assert dialogo.conteudo == _conteudo_esperado(None) and dialogo.conteudo != _conteudo_esperado(TECLAS_DE_FABRICA)


def test_abrir_de_novo_com_a_lista_aberta_so_a_traz_para_a_frente(monkeypatch):
    _preparar_a_abertura(monkeypatch)
    janela = _janela(registros=_registros(**TECLAS_DE_FABRICA))
    primeiro = aui.abrir_a_lista(janela)
    assert aui.abrir_a_lista(janela) is primeiro and len(_Dialogo.criados) == 1 and primeiro.aberto == 1 and primeiro.destacado == 2


def test_fechada_a_lista_a_proxima_abertura_e_nova_e_leva_as_teclas_que_mudaram(monkeypatch):
    _preparar_a_abertura(monkeypatch)
    janela = _janela(registros=_registros(**TECLAS_DE_FABRICA))
    primeiro = aui.abrir_a_lista(janela)
    primeiro.finished.emit(0)
    assert janela._dialogo_dos_atalhos is None and primeiro.apagado == 1
    janela.estado.registros = _registros(**{**TECLAS_DE_FABRICA, "emergency": "F4"})
    segundo = aui.abrir_a_lista(janela)
    assert segundo is not primeiro and len(_Dialogo.criados) == 2
    assert segundo.conteudo == _conteudo_esperado({**TECLAS_DE_FABRICA, "emergency": "F4"}) and segundo.conteudo != primeiro.conteudo


def test_um_dialogo_apagado_pelo_qt_ou_escondido_nao_segura_a_proxima_abertura(monkeypatch):
    _preparar_a_abertura(monkeypatch)
    janela = _janela(registros=_registros(**TECLAS_DE_FABRICA))
    janela._dialogo_dos_atalhos = _Widget(vivo=False)
    novo = aui.abrir_a_lista(janela)
    assert novo is _Dialogo.criados[0] and janela._dialogo_dos_atalhos is novo
    janela._dialogo_dos_atalhos = _Widget(visivel=False)
    outro = aui.abrir_a_lista(janela)
    assert outro is _Dialogo.criados[1] and janela._dialogo_dos_atalhos is outro


def test_a_lista_lembra_quem_tinha_o_foco_ao_abrir_e_o_devolve_ao_fechar(monkeypatch):
    janela = _janela(registros=_registros(**TECLAS_DE_FABRICA))
    campo = _Widget(janela)
    _preparar_a_abertura(monkeypatch, focado=campo)
    dialogo = aui.abrir_a_lista(janela)
    assert campo.focos == []
    dialogo.finished.emit(1)
    assert campo.focos == [_QT.OtherFocusReason] and janela.command_table.table.focos == []


def test_um_erro_ao_montar_a_lista_vai_ao_log_e_nada_fica_guardado(monkeypatch):
    log = _preparar_a_abertura(monkeypatch)
    janela = _janela(registros=_registros(**TECLAS_DE_FABRICA))

    def quebrado(*_):
        raise RuntimeError("sem memória")

    monkeypatch.setattr(aui, "DialogoDosAtalhos", quebrado)
    assert aui.abrir_a_lista(janela) is None
    assert getattr(janela, "_dialogo_dos_atalhos", None) is None and len(log) == 1 and "TECLADO_ATALHOS erro=RuntimeError: sem memória" in log[0]


# ================================================================================================ o fechamento: devolver o foco e descartar o diálogo
def _fechar(janela, dialogo, anterior):
    aui._ao_fechar(janela, dialogo, anterior)


@pytest.mark.parametrize("anterior, quem_recebe", [("vivo", "anterior"), ("apagado", "tabela"), ("escondido", "tabela"), ("desabilitado", "tabela"), ("nenhum", "tabela")],
                         ids=["vivo", "apagado", "escondido", "desabilitado", "nenhum"])
def test_o_foco_volta_a_quem_o_tinha_e_se_ele_nao_aceita_vai_para_a_lista_de_comandos(anterior, quem_recebe, monkeypatch):
    _preparar(monkeypatch)
    janela = _janela()
    antes = {"vivo": _Widget(janela), "apagado": _Widget(janela, vivo=False), "escondido": _Widget(janela, visivel=False),
             "desabilitado": _Widget(janela, habilitado=False), "nenhum": None}[anterior]
    dialogo = _Dialogo(janela, "")
    janela._dialogo_dos_atalhos = dialogo
    _fechar(janela, dialogo, antes)
    tabela = janela.command_table.table
    assert (antes.focos if quem_recebe == "anterior" else tabela.focos) == [_QT.OtherFocusReason]
    if quem_recebe == "tabela" and antes is not None:
        assert antes.focos == [], "quem não aceita foco não o recebe"
    elif quem_recebe == "anterior":
        assert tabela.focos == []
    assert janela._dialogo_dos_atalhos is None and dialogo.apagado == 1


def test_se_nem_a_lista_de_comandos_aceita_foco_ninguem_o_recebe_e_nada_quebra(monkeypatch):
    log, _aberturas, _tradutor = _preparar(monkeypatch)
    janela = _janela(tabela=_Widget(visivel=False))
    dialogo = _Dialogo(janela, "")
    janela._dialogo_dos_atalhos = dialogo
    _fechar(janela, dialogo, None)
    assert janela.command_table.table.focos == [] and dialogo.apagado == 1 and log == []


def test_fechar_um_dialogo_velho_nao_apaga_a_referencia_ao_dialogo_novo(monkeypatch):
    _preparar(monkeypatch)
    janela = _janela()
    velho, novo = _Dialogo(janela, ""), _Dialogo(janela, "")
    janela._dialogo_dos_atalhos = novo
    _fechar(janela, velho, None)
    assert janela._dialogo_dos_atalhos is novo and velho.apagado == 1 and novo.apagado == 0


def test_o_dialogo_e_descartado_mesmo_quando_devolver_o_foco_falha_e_o_erro_vai_ao_log(monkeypatch):
    log, _aberturas, _tradutor = _preparar(monkeypatch)
    janela = _janela()

    class _Teimoso(_Widget):
        def setFocus(self, razao=None):
            raise RuntimeError("não aceitou")

    dialogo = _Dialogo(janela, "")
    janela._dialogo_dos_atalhos = dialogo
    _fechar(janela, dialogo, _Teimoso(janela))
    assert dialogo.apagado == 1 and janela._dialogo_dos_atalhos is None
    assert len(log) == 1 and "TECLADO_ATALHOS erro=RuntimeError: não aceitou" in log[0] and "_ao_fechar" in log[0]


# ================================================================================================ o que fecha a lista por dentro
def _fecha(monkeypatch, **evento):
    _log, _aberturas, _tradutor = _preparar(monkeypatch)
    return aui._fecha_a_lista_com(_Evento(**evento))


@pytest.mark.parametrize("codigo", [ENTER_DA_LETRA, ENTER_DO_NUMERICO], ids=["enter-da-letra", "enter-do-numerico"])
def test_o_enter_sozinho_fecha_a_lista(codigo, monkeypatch):
    assert _fecha(monkeypatch, codigo=codigo, tecla=Tecla("ENTER")) is True
    assert _fecha(monkeypatch, codigo=codigo, tecla=Tecla("ENTER"), modificadores=KEYPAD) is True, "o Enter do teclado numérico chega com o bit do teclado numérico"


@pytest.mark.parametrize("modificador", [CTRL, SHIFT, ALT, META], ids=["ctrl", "shift", "alt", "meta"])
@pytest.mark.parametrize("codigo", [ENTER_DA_LETRA, ENTER_DO_NUMERICO], ids=["enter-da-letra", "enter-do-numerico"])
def test_o_enter_com_modificador_nao_fecha_a_lista(codigo, modificador, monkeypatch):
    assert _fecha(monkeypatch, codigo=codigo, tecla=Tecla("ENTER"), modificadores=modificador) is False


def test_o_f1_sozinho_fecha_a_lista_pela_mesma_regra_pura(monkeypatch):
    assert _fecha(monkeypatch, tecla=Tecla("F1"), codigo=ESPACO) is True


@pytest.mark.parametrize("evento", [dict(tecla=Tecla("F1", ctrl=True)), dict(tecla=Tecla("F1", shift=True)), dict(tecla=Tecla("F1", alt=True)),
                                    dict(tecla=Tecla("F1"), modificadores=META), dict(tecla=Tecla("F1"), repeticao=True), dict(tecla=Tecla("F2")),
                                    dict(tecla=Tecla("ESC"), codigo=ESC), dict(tecla=Tecla("SPACE"), codigo=ESPACO), dict(tecla=Tecla("A", texto="a"), codigo=LETRA_A)],
                         ids=["ctrl+f1", "shift+f1", "alt+f1", "meta+f1", "f1-segurado", "f2", "esc-fica-com-o-qt", "espaco-rola-o-texto", "letra"])
def test_o_resto_das_teclas_nao_fecha_a_lista_por_aqui(evento, monkeypatch):
    """A repetição do F1 segurado (a mesma que abriu a lista) não pode fechá-la logo depois de aberta; o Esc é do Qt (QDialog.reject)."""
    assert _fecha(monkeypatch, **evento) is False


def test_um_erro_ao_decidir_se_a_tecla_fecha_a_lista_nao_a_fecha_e_vai_ao_log(monkeypatch):
    log, _aberturas, _tradutor = _preparar(monkeypatch)

    class _Quebrado(_Evento):
        def key(self):
            raise RuntimeError("boom")

    assert aui._fecha_a_lista_com(_Quebrado()) is False and len(log) == 1 and "_fecha_a_lista_com" in log[0]


# ================================================================================================ as dicas dos botões
NOMES_DAS_ACOES = ("act_undo", "act_redo", "btn_settings", "btn_record", "btn_cancel_record", "btn_emergency", "btn_tutorial")


def _barra(**atalhos):
    """As sete ações da barra, com os textos e os atalhos de verdade da janela."""
    textos = {"act_undo": "↶ Desfazer", "act_redo": "↷ Refazer", "btn_settings": "⚙ Configurações", "btn_record": "● Iniciar gravação",
              "btn_cancel_record": "✕ Cancelar gravação", "btn_emergency": "🛑 Parar tudo", "btn_tutorial": "❔ Tutorial"}
    atalhos = {"act_undo": "Ctrl+Z", "act_redo": "Ctrl+Y", "btn_settings": "Ctrl+,", **atalhos}
    return {nome: _Acao(texto, atalhos.get(nome, "")) for nome, texto in textos.items()}


def _janela_da_barra(acoes, **opcoes):
    janela = _janela(**opcoes)
    for nome, acao in acoes.items():
        setattr(janela, nome, acao)
    return janela


def _dicas(acoes):
    return {nome: acao.toolTip() for nome, acao in acoes.items()}


DICAS_COM_O_GERENCIADOR = {
    "act_undo": "↶ Desfazer (Ctrl+Z)", "act_redo": "↷ Refazer (Ctrl+Y)", "btn_settings": "⚙ Configurações (Ctrl+,)", "btn_record": "● Iniciar gravação (F8)",
    "btn_cancel_record": "✕ Cancelar gravação (F11)", "btn_emergency": "🛑 Parar tudo (F12)", "btn_tutorial": "❔ Tutorial (F1 mostra os atalhos do teclado)"}


def test_cada_botao_mostra_a_tecla_que_dispara_com_o_gerenciador_disponivel(monkeypatch):
    _preparar(monkeypatch)
    acoes = _barra()
    janela = _janela_da_barra(acoes, registros=_registros(**TECLAS_DE_FABRICA))
    aui.atualizar_as_dicas(janela)
    assert _dicas(acoes) == DICAS_COM_O_GERENCIADOR
    assert all(formatos == ["portavel"] for formatos in (acoes[n].formatos for n in ("act_undo", "act_redo", "btn_settings"))), (
        "a tecla das ações do Qt é pedida no formato PORTÁTIL (o do código-fonte), não no do sistema")


def test_sem_o_gerenciador_os_botoes_de_controle_ficam_sem_tecla_e_os_do_qt_a_mantem(monkeypatch):
    _preparar(monkeypatch)
    acoes = _barra()
    janela = _janela_da_barra(acoes, disponivel=False, registros=_registros(**TECLAS_DE_FABRICA))
    aui.atualizar_as_dicas(janela)
    assert _dicas(acoes) == {**DICAS_COM_O_GERENCIADOR, "btn_record": "● Iniciar gravação", "btn_cancel_record": "✕ Cancelar gravação", "btn_emergency": "🛑 Parar tudo"}
    assert acoes["btn_record"].dicas_postas == [] and acoes["btn_emergency"].dicas_postas == [], "o balão que já é o texto não é mexido"


def test_a_tecla_de_controle_que_o_plano_nao_registrou_deixa_o_botao_sem_tecla(monkeypatch):
    _preparar(monkeypatch)
    acoes = _barra()
    janela = _janela_da_barra(acoes, registros=_registros(emergency="F12", pause="F9", record_toggle="F8"))
    aui.atualizar_as_dicas(janela)
    assert acoes["btn_cancel_record"].toolTip() == "✕ Cancelar gravação" and acoes["btn_record"].toolTip() == "● Iniciar gravação (F8)"


def test_uma_acao_sem_atalho_no_qt_fica_so_com_o_texto(monkeypatch):
    _preparar(monkeypatch)
    acoes = _barra(act_undo="", btn_settings="   ")
    janela = _janela_da_barra(acoes, registros=_registros(**TECLAS_DE_FABRICA))
    aui.atualizar_as_dicas(janela)
    assert acoes["act_undo"].toolTip() == "↶ Desfazer" and acoes["btn_settings"].toolTip() == "⚙ Configurações"


def test_so_mexe_no_balao_quando_ele_muda(monkeypatch):
    _preparar(monkeypatch)
    acoes = _barra()
    janela = _janela_da_barra(acoes, registros=_registros(**TECLAS_DE_FABRICA))
    aui.atualizar_as_dicas(janela)
    postas = {nome: list(acao.dicas_postas) for nome, acao in acoes.items()}
    assert all(len(v) == 1 for v in postas.values()), postas
    aui.atualizar_as_dicas(janela)
    assert {nome: list(acao.dicas_postas) for nome, acao in acoes.items()} == postas, "refazer sem mudança não toca em nada (cada `setToolTip` emitiria `changed`)"


def test_a_tecla_nova_de_um_controle_troca_o_balao_e_a_que_sumiu_o_devolve_ao_texto(monkeypatch):
    _preparar(monkeypatch)
    acoes = _barra()
    janela = _janela_da_barra(acoes, registros=_registros(**TECLAS_DE_FABRICA))
    aui.atualizar_as_dicas(janela)
    janela.estado.registros = _registros(**{**TECLAS_DE_FABRICA, "record_toggle": "F7", "emergency": "Ctrl+F12"})
    aui.atualizar_as_dicas(janela)
    assert acoes["btn_record"].toolTip() == "● Iniciar gravação (F7)" and acoes["btn_emergency"].toolTip() == "🛑 Parar tudo (Ctrl+F12)"
    janela.estado.registros = _registros(pause="F9")
    aui.atualizar_as_dicas(janela)
    assert acoes["btn_record"].toolTip() == "● Iniciar gravação" and acoes["btn_emergency"].toolTip() == "🛑 Parar tudo", "sem tecla registrada, volta ao texto"


def test_o_texto_que_muda_leva_o_balao_junto_quando_a_acao_avisa(monkeypatch):
    """O texto de gravar alterna ("● Iniciar gravação" ↔ "✓ Finalizar gravação") e o do desfazer leva o nome da última alteração: o balão acompanha por `changed`."""
    _preparar(monkeypatch)
    acoes = _barra()
    janela = _janela_da_barra(acoes, registros=_registros(**TECLAS_DE_FABRICA))
    aui.ligar_as_dicas(janela)
    acoes["btn_record"].setText("✓ Finalizar gravação")
    acoes["act_undo"].setText("↶ Desfazer: Editar espera")
    assert acoes["btn_record"].toolTip() == "✓ Finalizar gravação (F8)" and acoes["act_undo"].toolTip() == "↶ Desfazer: Editar espera (Ctrl+Z)"


def test_um_balao_que_ja_estava_certo_nao_e_refeito_a_cada_aviso_da_acao(monkeypatch):
    """Cada `setToolTip` emite `changed`, que chama o refresco de novo: com o balão já certo o segundo refresco não pode pôr outro (o laço pararia só no estouro da pilha)."""
    _preparar(monkeypatch)
    acoes = _barra()
    janela = _janela_da_barra(acoes, registros=_registros(**TECLAS_DE_FABRICA))
    aui.ligar_as_dicas(janela)
    assert {nome: len(acao.dicas_postas) for nome, acao in acoes.items()} == {nome: 1 for nome in NOMES_DAS_ACOES}
    acoes["btn_record"].setText("✓ Finalizar gravação")
    assert len(acoes["btn_record"].dicas_postas) == 2, "um balão novo para o texto novo, e só"
    for _ in range(3):
        acoes["btn_record"].changed.emit()
    assert len(acoes["btn_record"].dicas_postas) == 2


def test_ligar_as_dicas_liga_o_aviso_de_cada_acao_uma_vez_e_ja_refaz_os_baloes(monkeypatch):
    _preparar(monkeypatch)
    acoes = _barra()
    janela = _janela_da_barra(acoes, registros=_registros(**TECLAS_DE_FABRICA))
    aui.ligar_as_dicas(janela)
    assert all(len(acao.changed.ligados) == 1 for acao in acoes.values()) and _dicas(acoes) == DICAS_COM_O_GERENCIADOR


def test_o_aviso_de_uma_acao_de_atalho_do_qt_nao_le_o_plano_de_ativacao(monkeypatch):
    """O desfazer muda de texto a cada edição do mapa: refazer o balão dele não pode custar a montagem do plano de ativação."""
    _preparar(monkeypatch)
    acoes = _barra()
    janela = _janela_da_barra(acoes, registros=_registros(**TECLAS_DE_FABRICA))
    aui.ligar_as_dicas(janela)
    planos = janela.estado.planos
    acoes["act_undo"].setText("↶ Desfazer: Excluir comandos")
    assert janela.estado.planos == planos
    acoes["btn_emergency"].setText("🛑 Parar tudo agora")
    assert janela.estado.planos > planos and acoes["btn_emergency"].toolTip() == "🛑 Parar tudo agora (F12)"


def test_acao_que_a_janela_nao_tem_e_pulada_sem_erro(monkeypatch):
    log, _aberturas, _tradutor = _preparar(monkeypatch)
    acoes = _barra()
    del acoes["btn_emergency"]
    janela = _janela_da_barra(acoes, registros=_registros(**TECLAS_DE_FABRICA))
    aui.ligar_as_dicas(janela)
    assert log == [] and _dicas(acoes) == {n: d for n, d in DICAS_COM_O_GERENCIADOR.items() if n != "btn_emergency"}


@pytest.mark.parametrize("tipo_do_erro", [RuntimeError, ValueError, AttributeError], ids=["runtime", "value", "attribute"])
def test_uma_acao_que_falha_nao_impede_as_outras_e_o_erro_vai_ao_log(tipo_do_erro, monkeypatch):
    """Qualquer exceção (e não só o RuntimeError de um objeto de C++ apagado) fica na ação que falhou."""
    log, _aberturas, _tradutor = _preparar(monkeypatch)
    acoes = _barra()

    def quebrada(texto):
        raise tipo_do_erro("balão recusado")

    acoes["btn_record"].setToolTip = quebrada
    janela = _janela_da_barra(acoes, registros=_registros(**TECLAS_DE_FABRICA))
    aui.atualizar_as_dicas(janela)
    assert acoes["btn_record"].toolTip() == "● Iniciar gravação"
    assert {n: acoes[n].toolTip() for n in NOMES_DAS_ACOES if n != "btn_record"} == {n: d for n, d in DICAS_COM_O_GERENCIADOR.items() if n != "btn_record"}
    assert len(log) == 1 and f"TECLADO_ATALHOS erro={tipo_do_erro.__name__}: balão recusado" in log[0] and "onde=_aplicar:btn_record" in log[0]


def test_se_o_plano_falha_os_botoes_de_controle_ficam_sem_tecla_e_os_outros_seguem(monkeypatch):
    log, _aberturas, _tradutor = _preparar(monkeypatch)
    acoes = _barra()
    janela = _janela_da_barra(acoes, registros=_registros(**TECLAS_DE_FABRICA))

    def plano_quebrado():
        raise RuntimeError("plano")

    janela.ativacao.plano = plano_quebrado
    aui.atualizar_as_dicas(janela)
    assert _dicas(acoes) == {**DICAS_COM_O_GERENCIADOR, "btn_record": "● Iniciar gravação", "btn_cancel_record": "✕ Cancelar gravação", "btn_emergency": "🛑 Parar tudo"}
    assert len(log) == 1 and "TECLADO_ATALHOS erro=RuntimeError: plano" in log[0]


# ================================================================================================ o bip e a opção do som
def _bipar(monkeypatch, janela):
    bips = []
    monkeypatch.setattr(tui, "QApplication", SimpleNamespace(beep=lambda: bips.append(1)))
    tui.TecladoDaJanela.bip(SimpleNamespace(_janela=janela))
    return len(bips)


@pytest.mark.parametrize("opcoes, toca", [
    (SimpleNamespace(), True), (SimpleNamespace(visual_settings=None), True), (SimpleNamespace(visual_settings={}), True),
    (SimpleNamespace(visual_settings={"confirm_sound": True}), True), (SimpleNamespace(visual_settings={"confirm_sound": False}), False),
    (SimpleNamespace(visual_settings={"confirm_sound": "não"}), True), (SimpleNamespace(visual_settings={"confirm_sound": 0}), True),
    (SimpleNamespace(visual_settings={"confirm_sound": None}), True), (SimpleNamespace(visual_settings={"theme_mode": "dark"}), True)],
    ids=["sem-opcoes", "opcoes-none", "vazio", "ligado", "desligado", "texto", "zero", "none", "so-outra-chave"])
def test_o_bip_so_cala_com_a_opcao_exatamente_desligada(opcoes, toca, monkeypatch):
    assert _bipar(monkeypatch, opcoes) == (1 if toca else 0)


def test_o_bip_le_a_opcao_na_hora_de_tocar_e_nao_guarda_a_resposta(monkeypatch):
    janela = SimpleNamespace(visual_settings={"confirm_sound": True})
    assert _bipar(monkeypatch, janela) == 1
    janela.visual_settings = {"confirm_sound": False}  # o `apply()` das Configurações troca o dicionário inteiro
    assert _bipar(monkeypatch, janela) == 0
    janela.visual_settings["confirm_sound"] = True
    assert _bipar(monkeypatch, janela) == 1


def test_a_regra_do_som_e_a_do_modulo_puro(monkeypatch):
    """Qualquer mapeamento vale (o que a janela guarda é um dict, mas a regra é `som_ligado`); o teste liga as duas pontas."""
    assert ad.som_ligado({"confirm_sound": False}) is False and ad.CHAVE_DO_SOM == "confirm_sound"
    assert _bipar(monkeypatch, SimpleNamespace(visual_settings={ad.CHAVE_DO_SOM: False})) == 0


# ================================================================================================ o resto do módulo: o log e as perguntas pequenas
def test_o_decorador_seguro_devolve_o_padrao_e_registra_com_o_nome_da_funcao(monkeypatch):
    registros = []
    monkeypatch.setattr(aui, "_registrar", lambda onde, erro: registros.append((onde, type(erro).__name__)))

    @aui._seguro("padrao")
    def quebra():
        raise KeyError("x")

    @aui._seguro(None)
    def funciona():
        return 7

    assert quebra() == "padrao" and funciona() == 7
    assert registros == [("quebra", "KeyError")] and quebra.__name__ == "quebra"


def test_o_registro_do_erro_tem_a_marca_que_a_conferencia_dos_testes_procura(monkeypatch):
    linhas = []
    monkeypatch.setattr(aui, "_append_runtime_log", linhas.append)
    aui._registrar("onde_foi", RuntimeError("deu ruim"))
    assert linhas == ["TECLADO_ATALHOS erro=RuntimeError: deu ruim onde=onde_foi"]


def test_vivo_diz_se_o_widget_existe_e_se_o_objeto_de_c_mais_mais_ainda_existe():
    assert aui._vivo(None) is False and aui._vivo(_Widget()) is True and aui._vivo(_Widget(vivo=False)) is False


def test_os_nomes_que_a_janela_de_teste_e_o_log_conhecem_sao_os_do_modulo():
    assert (aui.TITULO, aui.NOME_DO_DIALOGO, aui.NOME_DO_TEXTO, aui.NOME_DO_BOTAO) == ("Atalhos do teclado", "dialogoDosAtalhos", "textoDosAtalhos", "fecharOsAtalhos")


# ================================================================================================ o código da tecla, enum ou inteiro
class _Chave(enum.Enum):
    """Uma enum que NÃO é inteira (como o PySide6 antigo entrega as `Qt.Key_*`): só tem `.value`; `int()` direto nela estoura."""
    RETURN = ENTER_DA_LETRA
    ENTER = ENTER_DO_NUMERICO


@pytest.mark.parametrize("como", ["enum-dos-dois-lados", "enum-so-no-qt", "enum-so-no-evento"])
def test_o_codigo_da_tecla_e_comparado_como_numero_seja_enum_ou_inteiro(como, monkeypatch):
    log, _aberturas, _tradutor = _preparar(monkeypatch)
    qt = SimpleNamespace(**vars(_QT))
    if como != "enum-so-no-evento":
        qt.Key_Return, qt.Key_Enter = _Chave.RETURN, _Chave.ENTER
    monkeypatch.setattr(aui, "Qt", qt)
    codigo = ENTER_DA_LETRA if como == "enum-so-no-qt" else _Chave.RETURN
    assert aui._fecha_a_lista_com(_Evento(codigo=codigo, tecla=Tecla("ENTER"))) is True and log == [], log


# ================================================================================================ o que ainda não pode escapar para o Qt
def test_um_erro_fora_do_laco_das_acoes_tambem_nao_sai_de_atualizar_as_dicas(monkeypatch):
    log, _aberturas, _tradutor = _preparar(monkeypatch)

    def quebra(*args):
        raise RuntimeError("fora do laço")

    monkeypatch.setattr(aui, "_aplicar", quebra)
    assert aui.atualizar_as_dicas(_janela()) is None
    assert len(log) == 1 and "TECLADO_ATALHOS erro=RuntimeError: fora do laço" in log[0] and "onde=atualizar_as_dicas" in log[0]


def test_um_erro_ao_refazer_um_balao_nao_sai_do_aviso_da_acao(monkeypatch):
    log, _aberturas, _tradutor = _preparar(monkeypatch)

    def quebra(*args):
        raise RuntimeError("balão")

    monkeypatch.setattr(aui, "_aplicar", quebra)
    assert aui._ao_mudar_a_acao(_janela(), "btn_record") is None
    assert len(log) == 1 and "TECLADO_ATALHOS erro=RuntimeError: balão" in log[0] and "onde=_ao_mudar_a_acao" in log[0]


def test_um_erro_ao_ligar_as_dicas_nao_sai_para_a_montagem_da_janela(monkeypatch):
    log, _aberturas, _tradutor = _preparar(monkeypatch)

    def quebra(*args):
        raise RuntimeError("ligar")

    monkeypatch.setattr(aui, "atualizar_as_dicas", quebra)
    assert aui.ligar_as_dicas(_janela()) is None
    assert len(log) == 1 and "TECLADO_ATALHOS erro=RuntimeError: ligar" in log[0] and "onde=ligar_as_dicas" in log[0]


# ================================================================================================ o diálogo de verdade, com as peças do Qt de mentira
class _Gravador:
    """Uma peça do Qt de mentira (texto, botão, layout) que GRAVA o que lhe pedem em vez de fazer: `criado_com` são os argumentos da criação, `pedidos(nome)` os argumentos de cada
    chamada a `nome`. O teste confere o que o diálogo pede ao Qt; o que o Qt faz com o pedido é o que os testes de janela, com o Qt de verdade, provam."""

    def __init__(self, *args, **kwargs):
        self.criado_com = args
        self.chamadas = []
        self.clicked = _Sinal()

    def __getattr__(self, nome):
        if nome.startswith("_"):
            raise AttributeError(nome)

        def pedido(*args, **kwargs):
            self.chamadas.append((nome, args))

        return pedido

    def pedidos(self, nome):
        return [args for n, args in self.chamadas if n == nome]


def _montar_o_dialogo(monkeypatch, janela=None, conteudo="<b>lista</b>"):
    """O `DialogoDosAtalhos` DE VERDADE (a classe do módulo), com o texto, o botão e os layouts trocados por gravadores e os métodos do QDialog que ele usa gravando em
    `pedidos` (na ordem). O que o QDialog devolve a `eventFilter` quando o diálogo não trata a tecla é "do-qt". Devolve (dialogo, pedidos, log)."""
    log, _aberturas, _tradutor = _preparar(monkeypatch)
    for nome in ("QTextBrowser", "QPushButton", "QVBoxLayout", "QHBoxLayout"):
        monkeypatch.setattr(aui, nome, _Gravador)
    pedidos = []
    classe = aui.DialogoDosAtalhos
    base = classe.__mro__[1]
    monkeypatch.setattr(base, "__init__", lambda self, *args, **kwargs: pedidos.append(("__init__", args)))
    monkeypatch.setattr(base, "keyPressEvent", lambda self, evento: pedidos.append(("super.keyPressEvent", (evento,))), raising=False)
    monkeypatch.setattr(base, "eventFilter", lambda self, objeto, evento: pedidos.append(("super.eventFilter", (objeto, evento))) or "do-qt", raising=False)
    for nome in ("setObjectName", "setWindowTitle", "setWindowFlag", "resize", "accept"):
        monkeypatch.setattr(classe, nome, (lambda n: lambda self, *args: pedidos.append((n, args)))(nome), raising=False)
    janela = janela if janela is not None else _janela()
    return classe(janela, conteudo), pedidos, log


def test_o_dialogo_e_filho_da_janela_principal_com_titulo_nome_e_sem_o_botao_de_ajuda(monkeypatch):
    janela = _janela()
    _dialogo, pedidos, _log = _montar_o_dialogo(monkeypatch, janela)
    assert ("__init__", (janela,)) in pedidos, "a lista é filha da janela principal (é por isso que ela só bloqueia a janela principal)"
    assert ("setObjectName", ("dialogoDosAtalhos",)) in pedidos
    assert ("setWindowTitle", ("Atalhos do teclado",)) in pedidos
    assert ("setWindowFlag", ("botao-de-ajuda", False)) in pedidos, "sem o \"?\" da barra de título (o Windows o poria ao lado do fechar)"
    assert [p for p in pedidos if p[0] == "resize"] == [("resize", (aui.LARGURA_DA_LISTA, aui.ALTURA_DA_LISTA))]


def test_o_texto_da_lista_e_um_leitor_de_html_que_nao_abre_links_com_o_filtro_de_teclas_e_o_foco(monkeypatch):
    dialogo, _pedidos, _log = _montar_o_dialogo(monkeypatch, conteudo="<h3>Atalhos</h3><p>F1</p>")
    texto = dialogo.texto
    assert texto.criado_com == (dialogo,)
    assert texto.pedidos("setObjectName") == [("textoDosAtalhos",)]
    assert texto.pedidos("setOpenLinks") == [(False,)]
    assert texto.pedidos("setHtml") == [("<h3>Atalhos</h3><p>F1</p>",)] and texto.pedidos("setPlainText") == [], "a lista é HTML: como texto simples apareceriam as marcas"
    assert texto.pedidos("installEventFilter") == [(dialogo,)], "o texto somente leitura consome o Enter com texto selecionado: o filtro é o que deixa o Enter fechar a lista"
    assert texto.pedidos("setFocus") == [()], "a lista abre com o foco no texto (as setas e o Page Down o rolam)"


def test_o_botao_fechar_fecha_a_lista_e_e_o_padrao_do_dialogo(monkeypatch):
    dialogo, _pedidos, _log = _montar_o_dialogo(monkeypatch)
    botao = dialogo.fechar
    assert botao.criado_com == ("Fechar", dialogo)
    assert botao.pedidos("setObjectName") == [("fecharOsAtalhos",)]
    assert botao.pedidos("setDefault") == [(True,)]
    assert botao.clicked.ligados == [dialogo.accept], "o clique no botão aceita (fecha) o diálogo"


def _enter(**mais):
    return _Evento(tecla=Tecla("ENTER"), codigo=ENTER_DA_LETRA, **mais)


def test_o_enter_no_texto_fecha_a_lista_e_a_tecla_e_consumida(monkeypatch):
    dialogo, pedidos, log = _montar_o_dialogo(monkeypatch)
    evento = _enter()
    assert dialogo.eventFilter(dialogo.texto, evento) is True
    assert pedidos.count(("accept", ())) == 1 and ("super.eventFilter", (dialogo.texto, evento)) not in pedidos and log == []


@pytest.mark.parametrize("quem, evento", [
    ("texto", _enter(tipo=KEY_RELEASE)), ("outro", _enter()), ("texto", _Evento(tecla=Tecla("A", texto="a"), codigo=LETRA_A)),
    ("texto", _enter(modificadores=CTRL)), ("texto", _Evento(tipo=MOUSE_MOVE))],
    ids=["soltura-do-enter", "enter-em-outro-objeto", "outra-tecla", "ctrl-enter", "mouse"])
def test_o_que_nao_fecha_a_lista_passa_ao_qt_sem_fechar(quem, evento, monkeypatch):
    dialogo, pedidos, log = _montar_o_dialogo(monkeypatch)
    objeto = dialogo.texto if quem == "texto" else object()
    assert dialogo.eventFilter(objeto, evento) == "do-qt"
    assert ("accept", ()) not in pedidos and ("super.eventFilter", (objeto, evento)) in pedidos and log == []


def test_um_erro_no_filtro_de_teclas_do_dialogo_nao_consome_a_tecla_e_vai_ao_log(monkeypatch):
    dialogo, _pedidos, log = _montar_o_dialogo(monkeypatch)

    def recusa(*args):
        raise RuntimeError("não fechou")

    monkeypatch.setattr(type(dialogo), "accept", recusa)
    assert dialogo.eventFilter(dialogo.texto, _enter()) is False
    assert len(log) == 1 and "TECLADO_ATALHOS erro=RuntimeError: não fechou" in log[0] and "onde=eventFilter" in log[0]


def test_o_enter_e_o_f1_no_dialogo_aceitam_a_tecla_e_fecham_a_lista(monkeypatch):
    for evento in (_enter(), _Evento(tecla=Tecla("F1"), codigo=ESPACO)):
        dialogo, pedidos, log = _montar_o_dialogo(monkeypatch)
        dialogo.keyPressEvent(evento)
        assert evento.aceitos == 1 and pedidos.count(("accept", ())) == 1 and not [p for p in pedidos if p[0] == "super.keyPressEvent"] and log == []


def test_as_outras_teclas_no_dialogo_vao_para_o_qt_que_faz_o_esc_fechar_a_lista(monkeypatch):
    dialogo, pedidos, log = _montar_o_dialogo(monkeypatch)
    for evento in (_Evento(tecla=Tecla("ESC"), codigo=ESC), _enter(modificadores=CTRL), _Evento(tecla=Tecla("F1"), repeticao=True, codigo=ESPACO)):
        dialogo.keyPressEvent(evento)
        assert ("super.keyPressEvent", (evento,)) in pedidos and evento.aceitos == 0
    assert ("accept", ()) not in pedidos and log == []


def test_um_erro_no_aperto_de_tecla_do_dialogo_nao_sai_para_o_qt_e_vai_ao_log(monkeypatch):
    dialogo, _pedidos, log = _montar_o_dialogo(monkeypatch)

    def recusa(*args):
        raise RuntimeError("não fechou")

    monkeypatch.setattr(type(dialogo), "accept", recusa)
    assert dialogo.keyPressEvent(_enter()) is None
    assert len(log) == 1 and "TECLADO_ATALHOS erro=RuntimeError: não fechou" in log[0] and "onde=keyPressEvent" in log[0]
