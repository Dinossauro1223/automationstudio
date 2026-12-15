"""O Tab e o foco da janela principal (25.9, T4a): a parte do T4a que usa o Qt.

Ficha: md/FICHA_TECLADO_T4_25_9.md. A regra das guias (o que ←, →, Home, End e ↓ fazem na faixa de guias das Configurações) é pura e mora em
`teclado_foco.py` (`acao_da_guia`); aqui ficam as peças que precisam do Qt:

- `preparar_barra_do_alto`: os botões da barra do alto passam a ser paradas de Tab, e SÓ de Tab (o clique do mouse não lhes dá foco: dá-lo tirava a lista de
  onde estava), e a faixa rolável que os guarda deixa de ser uma parada vazia. O botão que ganha o foco é trazido para a vista (T4a-2 e T4a-3);
- `FiltroDeEnter` e `instalar_enter_nos_botoes`: o Enter aciona o botão em foco da janela principal, UMA vez, como o Espaço já faz. O Qt só o faz nos botões
  de um diálogo (T4a-4);
- `preparar_guias`: as guias das Configurações viram UMA parada de Tab (a guia atual: foco rolante), ←, →, Home, End e ↓ as percorrem pela regra pura, e o Tab
  anda na ordem que se vê: guias, campos de cada página na ordem do layout e botões do rodapé (T4a-6, T4a-7);
- `foco_inicial`: o foco vai para o primeiro campo da barra lateral que acabou de abrir (T4a-8);
- `foco_na_barra` e `devolver_o_foco`: ao fechar a barra o foco volta para a lista de comandos, mas só se estava na barra (ou perdido): quem foi clicar
  noutro lugar fica onde está (T4a-8).

O que o Qt dá e este módulo não prova sozinho (só o Actions e a rodada do Windows provam; os testes são tests/gui/test_teclado_foco_janela.py): o filtro do
aplicativo vê a tecla antes do botão; o `QScrollArea` não rola sozinho quando o foco é dado por código; a corrente de foco de um widget muda de lugar quando
ele troca de janela de topo (o painel das Configurações nasce como diálogo e vira painel) e NÃO muda quando ele só troca de pai dentro da mesma janela (o
rodapé das Configurações muda de pai depois); o `setTabOrder` ignora, sem avisar, o widget sem foco, e num widget composto (a caixa numérica) leva só o campo
de dentro, deixando a entrada do próprio composto onde estava; a caixa numérica é uma parada de Tab (o foco cai no campo de dentro).

Regras que valem para o arquivo todo:

- nada daqui abre um laço de eventos aninhado (`exec`): o filtro de Enter chama `click()` de dentro do tratamento da tecla, e um laço dentro dele reentraria
  no próprio filtro (tests/static/test_ligacao_foco.py cobra isso);
- nada que o Qt chama (filtro, sinais) nem que a janela chama no meio de uma abertura ou de um fechamento deixa uma exceção escapar: ela vai para o log de
  execução (linha `TECLADO_FOCO erro=...`, que a conferência `sem_erro_do_teclado` dos testes reprova) e a janela continua;
- a janela é lida NA HORA (`janela.command_table`, `janela.command_sidebar`...), como em teclado_ui: uma referência guardada na criação ficaria velha. As
  exceções são os botões e as páginas das guias, que moram tanto quanto a faixa e são lidos uma vez, na preparação.
"""
from __future__ import annotations

import functools

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QApplication, QPushButton, QScrollArea, QToolButton, QWidget

from .core import _append_runtime_log
from .teclado_foco import EntrarNaPagina, TrocarDeGuia, acao_da_guia
from .teclado_teclas import TradutorDeTeclas

MARGEM_DA_BARRA = 12   # px de folga ao trazer um botão da barra do alto (ou uma guia) para a vista
_MAX_PASSOS_DA_CORRENTE = 5000   # a corrente de foco é um círculo; o limite só impede um laço infinito se ela vier quebrada


def _registrar(onde: str, erro: BaseException) -> None:
    _append_runtime_log(f"TECLADO_FOCO erro={type(erro).__name__}: {erro} onde={onde}")


def _seguro(padrao=None):
    """Decorador do que o Qt (filtro, sinais) ou a janela (abrir e fechar barras) chama: nenhuma exceção sai. `padrao` é o que sai no lugar."""
    def decorador(funcao):
        @functools.wraps(funcao)
        def embrulho(*args, **kwargs):
            try:
                return funcao(*args, **kwargs)
            except Exception as erro:  # noqa: BLE001 - um slot do Qt que levanta pode derrubar o aplicativo inteiro
                _registrar(funcao.__name__, erro)
                return padrao
        return embrulho
    return decorador


def _vivo(widget) -> bool:
    """O widget existe (não é None) e o objeto de C++ dele ainda não foi destruído: a barra pode fechar antes de um pedido adiado rodar."""
    if widget is None:
        return False
    try:
        widget.objectName()
    except RuntimeError:
        return False
    return True


# ------------------------------------------------------------------------------------------------ o que se pergunta ao widget
def _numero_da_politica(widget) -> int:
    """A política de foco como número, qualquer que seja a forma do enum: TabFocus=1, ClickFocus=2, StrongFocus=11, WheelFocus=15 (NoFocus=0)."""
    politica = widget.focusPolicy()
    return int(getattr(politica, "value", politica))


def _tem_foco(widget) -> bool:
    """Tem alguma política de foco (o `setTabOrder` ignora, sem encadear, o que não tem nenhuma)."""
    return _numero_da_politica(widget) != 0


def _procurador_mais_fundo(widget):
    """O widget que de fato recebe o foco no lugar de `widget` (None se ele recebe o seu próprio): o campo de texto de dentro de uma caixa numérica, a área
    rolável no lugar da janela de rolagem dela. O Qt não deixa o encadeamento de procuradores fechar um círculo, então o laço termina."""
    procurador = widget.focusProxy()
    while procurador is not None and procurador.focusProxy() is not None:
        procurador = procurador.focusProxy()
    return procurador


def _e_parada_de_tab(widget, dentro_de=None) -> bool:
    """O Tab pode parar em `widget`: habilitado, visível e com o bit do Tab na política de QUEM RECEBE o foco por ele.

    Quem recebe o foco por ele é o próprio widget ou, se outro faz o foco por ele, esse outro: a caixa numérica entrega o foco ao campo de texto de
    dentro dela e É uma parada (o Tab chega nela e o foco cai no campo; é o primeiro campo da página "Execução"). O que o Qt pula, indo para a frente, é o
    widget cujo substituto é um ANCESTRAL dele (a janela de rolagem de uma área: quem para é a área); aqui também não conta.

    Com `dentro_de`, "visível" é "visível para ele": o que ainda não foi mostrado, mas não foi escondido de propósito, conta."""
    if widget is None or not widget.isEnabled():
        return False
    procurador = _procurador_mais_fundo(widget)
    if not _numero_da_politica(widget if procurador is None else procurador) & int(getattr(Qt.TabFocus, "value", Qt.TabFocus)):
        return False
    if procurador is not None and procurador.isAncestorOf(widget):
        return False
    return widget.isVisibleTo(dentro_de) if dentro_de is not None else widget.isVisible()


def _campos_em_ordem(raiz) -> list:
    """Os widgets de `raiz` (e ela mesma, se for um) que podem ter foco, na ordem em que o layout os mostra: o que é uma coluna do layout vem antes do que
    está depois, e um contêiner (caixa de grupo, linha de campos) dá os dele na posição em que está. A ordem de criação NÃO serve: o Qt ordena o Tab
    por ela e o formulário é montado aos pedaços."""
    achados: list = []

    def do_widget(widget) -> None:
        if _tem_foco(widget):
            achados.append(widget)
        layout = widget.layout()
        if layout is not None:
            do_layout(layout)

    def do_layout(layout) -> None:
        for indice in range(layout.count()):
            item = layout.itemAt(indice)
            filho = item.widget() if item is not None else None
            if filho is not None:
                do_widget(filho)
            elif item is not None and item.layout() is not None:
                do_layout(item.layout())

    do_widget(raiz)
    return achados


def _primeira_parada(painel):
    """O primeiro widget DENTRO de `painel` em que o Tab para, na ordem da corrente de foco (a ordem em que o Tab anda). None se não há."""
    visto = painel.nextInFocusChain()
    for _ in range(_MAX_PASSOS_DA_CORRENTE):
        if visto is None or visto is painel:
            return None
        if painel.isAncestorOf(visto) and _e_parada_de_tab(visto, painel):
            return visto
        visto = visto.nextInFocusChain()
    return None


def _area_que_rola(widget):
    """A área rolável mais próxima que guarda `widget` (None se não há)."""
    pai = widget.parentWidget()
    while pai is not None and not isinstance(pai, QScrollArea):
        pai = pai.parentWidget()
    return pai


def _trazer_para_a_vista(widget) -> None:
    """Rola a área que guarda `widget` até ele aparecer inteiro. Só na horizontal: a faixa de guias e a barra do alto têm uma linha."""
    area = _area_que_rola(widget)
    if area is not None:
        area.ensureWidgetVisible(widget, MARGEM_DA_BARRA, 0)


# ------------------------------------------------------------------------------------------------ a barra do alto
class _TrazerAoFocar(QObject):
    """O Qt não rola a barra do alto quando o foco é dado por código nem quando ele chega ao botão por fora da barra: este filtro traz o botão que
    ganhou o foco para a vista, de onde quer que o foco tenha vindo."""

    @_seguro(False)
    def eventFilter(self, objeto, evento) -> bool:  # noqa: N802 - nome do Qt
        if evento.type() == QEvent.FocusIn:
            _trazer_para_a_vista(objeto)
        return False


@_seguro(None)
def preparar_barra_do_alto(janela) -> None:
    """Os botões da barra do alto (`janela.main_toolbar`) viram paradas de Tab e só de Tab, e a faixa que os guarda (`janela.toolbar_scroll`) perde o foco.

    Só de Tab porque o clique do mouse num botão com foco de clique lhe daria o foco e o tiraria da lista: o clique continua acionando o botão sem mexer no
    foco, como sempre foi. A faixa perde o foco porque senão seria uma parada de Tab vazia, e um clique entre os botões lhe daria o foco."""
    barra, faixa = janela.main_toolbar, janela.toolbar_scroll
    faixa.setFocusPolicy(Qt.NoFocus)
    trazer = _TrazerAoFocar(faixa)
    for acao in barra.actions():
        botao = barra.widgetForAction(acao)
        if isinstance(botao, QToolButton):
            botao.setFocusPolicy(Qt.TabFocus)
            botao.installEventFilter(trazer)


# ------------------------------------------------------------------------------------------------ o Enter nos botões
class FiltroDeEnter(QObject):
    """Filtro do APLICATIVO: o Enter (o da letra e o do teclado numérico) aciona o botão em foco da janela principal, uma vez, como o Espaço.

    Só age em `QPushButton` e `QToolButton` (a caixa de marcar e o campo de texto seguem as regras deles) cuja janela é a principal (os diálogos e as
    janelas soltas seguem as regras delas: o botão de um diálogo já clica com o Enter, e clicar por aqui também o clicaria duas vezes). Sem Ctrl, Shift,
    Alt nem Meta: essas combinações são de outros comandos. A repetição da tecla (Enter segurado) é consumida sem clicar: segurar a tecla não pode repetir
    a ação. Ao clicar, CONSOME a tecla: o botão de um diálogo embutido (as Configurações) clicaria sozinho de novo."""

    def __init__(self, janela) -> None:
        super().__init__(janela)
        self._janela = janela

    @_seguro(False)
    def eventFilter(self, objeto, evento) -> bool:  # noqa: N802 - nome do Qt
        if evento.type() != QEvent.KeyPress or evento.key() not in (Qt.Key_Return, Qt.Key_Enter):
            return False
        if not isinstance(objeto, (QPushButton, QToolButton)):
            return False
        if evento.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier | Qt.AltModifier | Qt.MetaModifier):
            return False
        if objeto.window() is not self._janela:
            return False
        if evento.isAutoRepeat():
            return True
        objeto.click()
        return True


@_seguro(None)
def instalar_enter_nos_botoes(janela):
    """Instala o `FiltroDeEnter` no aplicativo (ele nasce filho da janela e some com ela) e o devolve."""
    filtro = FiltroDeEnter(janela)
    QApplication.instance().installEventFilter(filtro)
    janela._filtro_de_enter = filtro
    return filtro


# ------------------------------------------------------------------------------------------------ as guias das Configurações
class _TeclasDasGuias(QObject):
    """O filtro de teclas dos botões da faixa de guias: ←, →, Home, End e ↓ pela regra pura `acao_da_guia`. A tecla que a regra não conhece (↑, as
    letras, qualquer combinação com Ctrl, Shift ou Alt) segue para o Qt."""

    def __init__(self, guias, botoes) -> None:
        super().__init__(guias)
        self._guias = guias
        self._botoes = list(botoes)
        self._tradutor = TradutorDeTeclas(Qt)

    @_seguro(False)
    def eventFilter(self, objeto, evento) -> bool:  # noqa: N802 - nome do Qt
        if evento.type() != QEvent.KeyPress or not any(objeto is botao for botao in self._botoes):
            return False
        acao = acao_da_guia(self._tradutor.traduzir(evento), self._guias.currentIndex(), len(self._botoes))
        if isinstance(acao, TrocarDeGuia):
            self._trocar(acao.indice)
            return True
        if isinstance(acao, EntrarNaPagina):
            self._entrar()
            return True
        return False

    def _trocar(self, indice: int) -> None:
        """A guia `indice` vira a atual e leva o foco; a faixa só rola quando a guia mudou (no extremo a tecla é consumida e nada se mexe)."""
        mudou = indice != self._guias.currentIndex()
        self._guias.setCurrentIndex(indice)
        botao = self._botoes[indice]
        botao.setFocus(Qt.TabFocusReason)
        if mudou:
            _trazer_para_a_vista(botao)

    def _entrar(self) -> None:
        """↓: o foco vai para o primeiro campo da página atual em que o Tab para. Página sem campo (nenhuma é assim hoje): a tecla é consumida e nada muda."""
        pagina = self._guias.paginas()[self._guias.currentIndex()]
        for campo in _campos_em_ordem(pagina):
            if _e_parada_de_tab(campo):
                campo.setFocus(Qt.TabFocusReason)
                return


def _foco_rolante(guias, botoes) -> None:
    """Só a guia atual é parada de Tab (as outras só aceitam clique) e a parada acompanha a guia atual, qualquer que seja a causa da troca."""
    @_seguro(None)
    def acertar(*_ignorados) -> None:
        atual = guias.currentIndex()
        for indice, botao in enumerate(botoes):
            botao.setFocusPolicy(Qt.StrongFocus if indice == atual else Qt.ClickFocus)

    guias.currentChanged.connect(acertar)
    acertar()


def _tem_procurador(widget) -> bool:
    """Outro widget faz o foco por ele (a caixa numérica entrega o foco ao campo de texto de dentro): é um widget COMPOSTO."""
    return widget.focusProxy() is not None


def _ordenar_o_tab(botoes, paginas, depois) -> None:
    """Põe cada guia logo ANTES dos campos da página dela, e o que vier em `depois` (o rodapé) logo depois dos campos da última página.

    Na corrente de foco cada guia nasce DEPOIS da própria página (o `ScrollableTabWidget` acrescenta a página e depois a guia), e o Tab que sai da guia
    cairia na página seguinte. A guia `k` vai para depois do último campo da página `k - 1`; a primeira fica onde nasceu e os campos da página 0 vêm
    depois dela. Só a guia atual é parada de Tab (foco rolante) e só a página atual está à vista: o Tab da guia atual cai no primeiro campo da página dela,
    o Shift+Tab desse campo volta a ela, e depois do rodapé o Tab recomeça na guia atual.

    Os campos de uma página só são reordenados quando NENHUM deles é um widget composto (uma caixa numérica, por exemplo): o `setTabOrder` leva o campo
    de dentro do composto e deixa a entrada do próprio composto onde estava, e essa entrada solta continua sendo uma parada (o Qt a trata como o campo de
    dentro) no lugar errado: o Tab pularia campos. Nas páginas com compostos a ordem em que os campos entraram na janela, que é a do layout (os testes de
    GUI conferem), fica como está; um composto só entra como PRIMEIRO argumento do `setTabOrder`, onde o Qt o troca pelo último campo de dentro dele.

    O `setTabOrder` ignora, sem avisar, o widget sem foco: por isso só entram os que têm alguma política de foco, inclusive os que hoje não são parada de
    Tab (as guias que só aceitam clique): quando a guia atual mudar, a nova já está no lugar certo."""
    anterior = None   # o último widget com foco já posto na ordem
    for botao, pagina in zip(botoes, paginas):
        campos = [campo for campo in _campos_em_ordem(pagina) if _tem_foco(campo)]
        if anterior is not None:
            QWidget.setTabOrder(anterior, botao)
        if campos and not any(_tem_procurador(campo) for campo in campos):
            for antes, seguinte in zip([botao, *campos], campos):
                QWidget.setTabOrder(antes, seguinte)
        anterior = campos[-1] if campos else botao
    for extra in depois:
        for campo in (item for item in _campos_em_ordem(extra) if _tem_foco(item)):
            if anterior is not None:
                QWidget.setTabOrder(anterior, campo)
            anterior = campo


@_seguro(None)
def preparar_guias(guias, depois=()) -> None:
    """A faixa de guias das Configurações (`ScrollableTabWidget`) pelo teclado: foco rolante, ←, →, Home, End e ↓, e a ordem do Tab.

    `depois` são os widgets que vêm DEPOIS dos campos das páginas na ordem do Tab (o rodapé: a caixa de botões, de onde saem os botões na ordem em que o
    layout dela os mostra). Chame-a por último no `__init__` do diálogo, com as páginas e o rodapé já montados."""
    botoes = list(guias.botoes())
    if not botoes:
        return
    _foco_rolante(guias, botoes)
    teclas = _TeclasDasGuias(guias, botoes)
    for botao in botoes:
        botao.installEventFilter(teclas)
    _ordenar_o_tab(botoes, list(guias.paginas()), depois)


# ------------------------------------------------------------------------------------------------ abrir e fechar as barras laterais
@_seguro(False)
def foco_inicial(painel) -> bool:
    """O foco vai para o primeiro widget de `painel` em que o Tab para (a guia atual nas Configurações; o campo "Ação" na barra de comando).

    Pedido ADIADO pela janela (`QTimer.singleShot(0, ...)`): a barra anima, e o painel pode já ter fechado quando o pedido roda, o que não é erro. Não
    toma o foco de quem já o tem lá dentro. Devolve se pôs o foco."""
    if not _vivo(painel) or not painel.isVisible():
        return False
    foco = QApplication.focusWidget()
    if foco is not None and painel.isAncestorOf(foco):
        return False
    alvo = _primeira_parada(painel)
    if alvo is None:
        return False
    alvo.setFocus(Qt.TabFocusReason)
    return True


@_seguro(True)
def foco_na_barra(janela) -> bool:
    """O foco está dentro da barra lateral (`janela.command_sidebar`) ou perdido (nenhum widget o tem)? Pergunte ANTES de a barra se esconder: depois do
    `hide()` o Qt já levou o foco para outro widget, e a pergunta não tem mais resposta. Barra escondida: não há de onde devolver o foco, e a resposta é não
    (o fechamento imediato é chamado também quando não há barra aberta). Em erro, `True`: devolver o foco à lista é o lado seguro."""
    barra = janela.command_sidebar
    if not barra.isVisible():
        return False
    foco = QApplication.focusWidget()
    return foco is None or foco is barra or bool(barra.isAncestorOf(foco))


@_seguro(False)
def devolver_o_foco(janela, estava_na_barra=None) -> bool:
    """Fechou a barra lateral: o foco volta para a lista de comandos, se estava na barra (ou perdido) e a lista pode recebê-lo. Devolve se o devolveu.

    `estava_na_barra` é a resposta de `foco_na_barra`, dada antes do `hide()`; sem ela a pergunta é feita agora, o que só serve com a barra ainda à vista.
    Quem tinha o foco noutro lugar (um botão da barra do alto, um diálogo) o mantém."""
    if estava_na_barra is None:
        estava_na_barra = foco_na_barra(janela)
    if not estava_na_barra:
        return False
    tabela = janela.command_table.table
    if not (tabela.isVisible() and tabela.isEnabled()):
        return False
    tabela.setFocus(Qt.OtherFocusReason)
    return True
