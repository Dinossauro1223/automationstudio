"""A lista de atalhos do F1, os balões dos botões e o bip (25.9, T4b): a parte do T4b que usa o Qt.

Ficha: md/FICHA_TECLADO_T4B_25_9.md. As regras (qual tecla abre a lista, o que a lista diz, o balão "texto (tecla)", a opção do som) são puras e moram em
`atalhos_do_teclado.py`; aqui ficam as peças que precisam do Qt:

- `tratar_o_f1`: o F1 é tratado NO FILTRO DE EVENTOS da janela principal (`MainWindow.eventFilter`, que vê a tecla de todo widget do aplicativo), e NÃO num atalho
  do Qt (`QShortcut`, `setShortcut`): o atalho do Qt tomaria a tecla antes do teclado da lista, e ninguém mais poderia pôr o F1 num comando (T4b-1). A decisão (só o F1
  sozinho, apertado e não repetido, num widget da janela principal e fora de uma edição pelo teclado) é a regra pura `f1_abre_a_lista`;
- `abrir_a_lista` e `DialogoDosAtalhos`: um diálogo só, filho da janela principal, `open()` (modal só para ela e SEM laço de eventos aninhado: o F1 chega por dentro de um
  filtro de eventos, e um `exec()` ali reentraria nele). Cada abertura monta o texto de novo, com as teclas de controle de HOJE; o foco inicial é o texto (as setas e o Page
  Down o rolam); F1, Enter e Esc (e o botão Fechar) o fecham, e o foco volta a quem o tinha;
- `lista_aberta`: o que o Esc do aplicativo pergunta para ceder. O Esc de `MainWindow.eventFilter` vale para QUALQUER widget do aplicativo: sem ceder, com a lista aberta ele
  fecharia a barra lateral (ou voltaria de tela) em vez de fechar a lista;
- `atualizar_as_dicas` e `ligar_as_dicas`: o balão de cada botão da barra do alto mostra a tecla que de fato o aciona. As três ações com atalho do Qt (desfazer, refazer,
  configurações) mostram a que o Qt tem; as de controle (gravar, cancelar a gravação, parar tudo) mostram a que o PLANO DE ATIVAÇÃO registrou (e nenhuma se o gerenciador de
  teclas globais não existe: nenhuma tecla dispara); o Tutorial avisa onde está a lista. O balão só é mexido quando muda: cada `setToolTip` emite `changed`, que refaz o balão.

O que o Qt dá e este módulo não prova sozinho (só o Actions e a rodada do Windows provam; os testes são tests/gui/test_atalhos_janela.py): o filtro do aplicativo vê a tecla
antes do widget; o `QTextBrowser` somente leitura ignora Enter, Esc e F1 (que sobem para o diálogo), menos o Enter com texto selecionado (que ele consome para abrir um
link: por isso o diálogo também filtra as teclas do texto); o editor de uma célula perde o foco quando a lista abre, como num clique fora; o `QToolButton` copia o balão da
ação a cada mudança dela, e o Qt NÃO acrescenta a tecla ao balão sozinho.

Regras que valem para o arquivo todo:

- nada daqui abre um laço de eventos aninhado (`exec`): tests/static/test_ligacao_atalhos.py cobra isso;
- nada que o Qt chama (filtro, sinais) nem que a janela chama na montagem deixa uma exceção escapar: ela vai para o log de execução (linha `TECLADO_ATALHOS erro=...`, que a
  conferência `sem_erro_do_teclado` dos testes reprova) e a janela continua;
- a janela é lida NA HORA (`janela.ativacao`, `janela.command_table`, os botões da barra): uma referência guardada na criação ficaria velha.
"""
from __future__ import annotations

import functools

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication, QDialog, QHBoxLayout, QPushButton, QTextBrowser, QVBoxLayout, QWidget

from .atalhos_do_teclado import dica_do_botao, dica_do_tutorial, f1_abre_a_lista, html_da_lista, secoes, teclas_de_controle
from .core import _append_runtime_log
from .teclado_teclas import TradutorDeTeclas

TITULO = "Atalhos do teclado"
NOME_DO_DIALOGO = "dialogoDosAtalhos"
NOME_DO_TEXTO = "textoDosAtalhos"
NOME_DO_BOTAO = "fecharOsAtalhos"
LARGURA_DA_LISTA = 640   # px: o tamanho com que a lista abre (o diálogo é redimensionável)
ALTURA_DA_LISTA = 560

_TRADUTOR = None   # um só para o aplicativo, criado na primeira tecla que precisa dele (ele lê todos os `Key_*` do Qt)

# As ações da barra do alto que ganham a tecla no balão, por QUEM dá a tecla: o Qt (setShortcut), o plano de ativação (controles) ou nenhuma (o Tutorial só avisa da lista).
_ACOES_DO_QT = ("act_undo", "act_redo", "btn_settings")
_ACOES_DE_CONTROLE = (("btn_record", "record_toggle"), ("btn_cancel_record", "record_cancel"), ("btn_emergency", "emergency"))
_TUTORIAL = "btn_tutorial"
_CHAVE_DO_CONTROLE = dict(_ACOES_DE_CONTROLE)
_TODAS_AS_ACOES = (*_ACOES_DO_QT, _TUTORIAL, *_CHAVE_DO_CONTROLE)


def _registrar(onde: str, erro: BaseException) -> None:
    _append_runtime_log(f"TECLADO_ATALHOS erro={type(erro).__name__}: {erro} onde={onde}")


def _seguro(padrao=None):
    """Decorador do que o Qt (filtro, sinais) ou a janela (montagem, registro de atalhos) chama: nenhuma exceção sai. `padrao` é o que sai no lugar."""
    def decorador(funcao):
        @functools.wraps(funcao)
        def embrulho(*args, **kwargs):
            try:
                return funcao(*args, **kwargs)
            except Exception as erro:  # noqa: BLE001 - um slot ou filtro do Qt que levanta pode derrubar o aplicativo inteiro
                _registrar(funcao.__name__, erro)
                return padrao
        return embrulho
    return decorador


def _vivo(widget) -> bool:
    """O widget existe (não é None) e o objeto de C++ dele ainda não foi destruído: a lista pode fechar (e ser apagada) antes de um pedido adiado rodar."""
    if widget is None:
        return False
    try:
        widget.objectName()
    except RuntimeError:
        return False
    return True


def _tradutor() -> TradutorDeTeclas:
    global _TRADUTOR
    if _TRADUTOR is None:
        _TRADUTOR = TradutorDeTeclas(Qt)
    return _TRADUTOR


def _codigo(valor) -> int:
    """O código de tecla como inteiro: o PySide6 novo entrega `Qt.Key_Return` como enum (que tem `.value`), o antigo e os testes, como inteiro."""
    return int(getattr(valor, "value", valor))


# ------------------------------------------------------------------------------------------------ as teclas de controle de hoje
def teclas_globais(janela):
    """As teclas de controle que valem AGORA ({chave de controle: tecla}, as que o plano de ativação registrou), ou None se o gerenciador de teclas globais não existe neste
    computador (então nenhuma dispara, e a lista e os balões não prometem nenhuma). Sem o gerenciador o plano nem é lido."""
    if not janela.hotkey_manager.available:
        return None
    return teclas_de_controle(janela.ativacao.plano().registros)


# ------------------------------------------------------------------------------------------------ a lista
@_seguro(False)
def lista_aberta(janela) -> bool:
    """A lista de atalhos está aberta (existe, o objeto de C++ vive e está visível)? É o que o Esc do aplicativo pergunta para ceder."""
    dialogo = getattr(janela, "_dialogo_dos_atalhos", None)
    return _vivo(dialogo) and bool(dialogo.isVisible())


@_seguro(False)
def tratar_o_f1(janela, objeto, evento) -> bool:
    """O filtro do aplicativo (`MainWindow.eventFilter`) pergunta a TODO evento de TODO objeto; só o F1 sozinho, apertado (não repetido), num widget da janela principal e fora de
    uma edição pelo teclado abre a lista, e só então o evento é consumido (True). O resto passa adiante: o que não é o aperto de uma tecla de um widget nem chega a ser traduzido.
    Se a lista não abriu (erro, já no log), o F1 não é consumido: a pessoa não fica sem saber por que ele não fez nada."""
    if evento.type() != QEvent.KeyPress or not isinstance(objeto, QWidget):
        return False
    if evento.modifiers() & Qt.MetaModifier:   # a tradução não conhece o Meta (a tecla do Windows): Win+F1 não é o F1
        return False
    tecla = _tradutor().traduzir(evento)
    if not f1_abre_a_lista(tecla, evento.isAutoRepeat(), objeto.window() is janela, janela._teclado_editando()):
        return False
    return abrir_a_lista(janela) is not None


@_seguro(None)
def abrir_a_lista(janela):
    """Abre a lista de atalhos e a devolve; None se não abriu (erro, já no log). Aberta, só a traz para a frente; fechada, a próxima abertura monta tudo de novo (as teclas de
    controle podem ter mudado nas Configurações)."""
    existente = getattr(janela, "_dialogo_dos_atalhos", None)
    if _vivo(existente) and existente.isVisible():
        existente.raise_()
        existente.activateWindow()
        return existente
    anterior = QApplication.focusWidget()
    dialogo = DialogoDosAtalhos(janela, html_da_lista(secoes(teclas_globais(janela))))
    janela._dialogo_dos_atalhos = dialogo
    dialogo.finished.connect(lambda *_: _ao_fechar(janela, dialogo, anterior))
    dialogo.open()
    return dialogo


def _aceita_foco(widget) -> bool:
    return _vivo(widget) and bool(widget.isVisible()) and bool(widget.isEnabled())


def _devolver_o_foco(janela, anterior) -> None:
    """O foco volta a quem o tinha ao abrir a lista (se ainda existe, está visível e habilitado); senão, à lista de comandos; senão, a ninguém. Um erro aqui SOBE (quem
    chama é `_ao_fechar`, que o registra e ainda assim descarta o diálogo)."""
    alvo = anterior if _aceita_foco(anterior) else janela.command_table.table
    if _aceita_foco(alvo):
        alvo.setFocus(Qt.OtherFocusReason)


@_seguro(None)
def _ao_fechar(janela, dialogo, anterior) -> None:
    """A lista fechou (Esc, F1, Enter, Fechar): esquece o diálogo (se ainda é ESTE: um velho não apaga a referência ao novo), devolve o foco e o descarta."""
    try:
        if getattr(janela, "_dialogo_dos_atalhos", None) is dialogo:
            janela._dialogo_dos_atalhos = None
        _devolver_o_foco(janela, anterior)
    finally:
        dialogo.deleteLater()


@_seguro(False)
def _fecha_a_lista_com(evento) -> bool:
    """Esta tecla, apertada com a lista aberta, a fecha? O Enter (o da letra e o do teclado numérico) sozinho, e o F1 sozinho e não repetido (pela MESMA regra pura que o abre: a
    repetição do F1 segurado, que abriu a lista, não pode fechá-la logo depois). O Esc é do Qt (`QDialog.reject`) e o resto rola o texto."""
    if evento.modifiers() & Qt.MetaModifier:
        return False
    if _codigo(evento.key()) in (_codigo(Qt.Key_Return), _codigo(Qt.Key_Enter)):
        return not evento.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier | Qt.AltModifier | Qt.MetaModifier)   # o bit do teclado numérico não conta
    return f1_abre_a_lista(_tradutor().traduzir(evento), evento.isAutoRepeat(), True, False)


class DialogoDosAtalhos(QDialog):
    """A lista de atalhos: um texto rolável e o botão Fechar, filha da janela principal."""

    def __init__(self, janela, conteudo: str) -> None:
        super().__init__(janela)
        self.setObjectName(NOME_DO_DIALOGO)
        self.setWindowTitle(TITULO)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.resize(LARGURA_DA_LISTA, ALTURA_DA_LISTA)
        self.texto = QTextBrowser(self)
        self.texto.setObjectName(NOME_DO_TEXTO)
        self.texto.setOpenLinks(False)
        self.texto.setHtml(conteudo)
        self.fechar = QPushButton("Fechar", self)
        self.fechar.setObjectName(NOME_DO_BOTAO)
        self.fechar.setDefault(True)
        self.fechar.clicked.connect(self.accept)
        rodape = QHBoxLayout()
        rodape.addStretch(1)
        rodape.addWidget(self.fechar)
        corpo = QVBoxLayout(self)
        corpo.addWidget(self.texto, 1)
        corpo.addLayout(rodape)
        self.texto.installEventFilter(self)   # o texto somente leitura consome o Enter com texto selecionado: sem o filtro ele não fecharia a lista
        self.texto.setFocus()

    @_seguro(False)
    def eventFilter(self, objeto, evento) -> bool:  # noqa: N802 - nome do Qt
        if objeto is self.texto and evento.type() == QEvent.KeyPress and _fecha_a_lista_com(evento):
            self.accept()
            return True
        return super().eventFilter(objeto, evento)

    @_seguro(None)
    def keyPressEvent(self, evento) -> None:  # noqa: N802 - nome do Qt
        if _fecha_a_lista_com(evento):
            evento.accept()
            self.accept()
            return
        super().keyPressEvent(evento)


# ------------------------------------------------------------------------------------------------ os balões dos botões
def _desejada(acao, nome: str, globais) -> str:
    """O balão que a ação `nome` deve ter agora."""
    texto = acao.text()
    if nome in _ACOES_DO_QT:
        return dica_do_botao(texto, acao.shortcut().toString(QKeySequence.PortableText))
    if nome == _TUTORIAL:
        return dica_do_tutorial(texto)
    return dica_do_botao(texto, (globais or {}).get(_CHAVE_DO_CONTROLE[nome]))


def _globais(janela):
    """`teclas_globais`, sem deixar o erro sair: se o plano não pôde ser lido, uma linha no log e os botões de controle ficam sem tecla (None)."""
    try:
        return teclas_globais(janela)
    except Exception as erro:  # noqa: BLE001 - os balões são um acabamento: não derrubam a montagem da janela nem o registro dos atalhos
        _registrar("teclas_globais", erro)
        return None


def _aplicar(janela, nome: str, globais) -> None:
    """Põe na ação `janela.<nome>` o balão que ela deve ter, SÓ se ele mudou (cada `setToolTip` emite `changed`, que chama o refresco de novo). Um erro numa ação vai ao log e
    não impede as outras; a ação que a janela não tem é pulada."""
    acao = getattr(janela, nome, None)
    if acao is None:
        return
    try:
        desejada = _desejada(acao, nome, globais)
        if acao.toolTip() != desejada:
            acao.setToolTip(desejada)
    except Exception as erro:  # noqa: BLE001
        _registrar(f"_aplicar:{nome}", erro)


@_seguro(None)
def atualizar_as_dicas(janela) -> None:
    """Refaz o balão de TODOS os botões da barra do alto. Roda ao montar a barra e a cada registro de atalhos (`MainWindow._register_all_hotkeys`, que o `apply()` das
    Configurações chama depois de gravar as teclas de controle)."""
    globais = _globais(janela)
    for nome in _TODAS_AS_ACOES:
        _aplicar(janela, nome, globais)


@_seguro(None)
def _ao_mudar_a_acao(janela, nome: str) -> None:
    """A ação mudou (o texto de gravar alterna, o do desfazer leva o nome da última alteração): refaz o balão DELA. O plano de ativação só é lido para um botão de controle: o
    desfazer muda a cada edição, e refazer o balão dele não pode custar a montagem do plano."""
    _aplicar(janela, nome, _globais(janela) if nome in _CHAVE_DO_CONTROLE else None)


@_seguro(None)
def ligar_as_dicas(janela) -> None:
    """Faz os balões acompanharem o texto das ações (o aviso `changed` de cada uma) e já os refaz. Chamada uma vez, na montagem da barra, depois da última ação."""
    atualizar_as_dicas(janela)
    for nome in _TODAS_AS_ACOES:
        acao = getattr(janela, nome, None)
        if acao is not None:
            acao.changed.connect(functools.partial(_ao_mudar_a_acao, janela, nome))
