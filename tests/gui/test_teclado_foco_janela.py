"""O Tab e o foco (25.9, T4a) PONTA A PONTA na janela principal, com o PySide6 REAL: da tecla apertada no widget que tem o foco até o widget que passa a ter, a faixa
que rola, o botão que é acionado e o foco que volta à lista.

Ficha: md/FICHA_TECLADO_T4_25_9.md (decisões T4a-1 a T4a-9, hipóteses H1 a H9). A camada 1 (`tests/unit/test_teclado_foco.py`) prova a regra pura das guias; a 2a
(`tests/unit/test_foco_na_folha_de_estilo.py`) lê a folha de estilo e prova que o foco muda a borda dos botões; a 2b (`tests/static/test_ligacao_foco.py`) confere a ligação
no código. ESTA é a camada 3, a única que aperta a tecla de verdade e por isso a única que responde às hipóteses da ficha. Como os da T3a e T3b, foi escrita ANTES da
implementação e sem poder rodar o Qt no ambiente de desenvolvimento (roda no Actions): usa só nomes conferidos no código e, se algum teste falhar, a mensagem mostra o estado
real (quem tem o foco, o caminho que o Tab fez, a política de foco de cada botão). NÃO roda com os dublês: cada teste é pulado pela fixture `gui_real`.

Dois tipos de teste, de propósito. Os VERMELHOS (a maioria) descrevem o comportamento novo e falham com o código de hoje. Os de CONTROLE (o docstring diz "Controle") já
passam hoje e ficam aí para a implementação não os quebrar: o Espaço aciona o botão em foco; o Tab dentro do editor de uma célula continua confirmando e andando; o Enter
não age em campo de texto nem em caixa de marcar; a janela de fora segue as regras dela; o Enter no "Salvar configurações" (o Qt já o aciona, UMA vez: o filtro do Enter
não pode dobrar); o clique do mouse numa guia lhe dá o foco; o Tab da barra de comando chega a Cancelar e a Adicionar e segue a ordem em que os campos aparecem; o
Shift+Tab sai do campo de texto da barra de comando; e fechar uma barra lateral não rouba o foco que está fora dela. (A rodada vermelha de 2026-12-10, no Linux e no
Windows do Actions, confirmou: dos 68 testes que o arquivo tinha então, 55 falharam e estes 13 passaram; a ficha, seção 10, registra o que cada um mostrou.)

O que SÓ estes testes provam: que os 15 botões da barra do alto são parada de Tab (e as áreas roláveis não), na ordem em que aparecem, e que a barra rola até o botão que
recebe o foco; que o Enter aciona UMA vez o botão em foco (o da barra, os da janela e os dos rodapés das barras laterais) e só sem modificador e sem repetição; que o Tab e o
Shift+Tab saem da lista sem mudar a célula atual e que nenhum dos dois prende o teclado; que as Configurações abrem com o foco na guia atual (pelo código, pelo botão e
pelo atalho), que só a guia atual é parada de Tab, que as setas, o Home, o End e o ↓ andam pelas guias e entram na página, que o Tab percorre os campos de cada página na
ordem em que aparecem até os botões do rodapé, e que o Shift+Tab volta à guia; que a barra de comando abre com o foco no primeiro campo (pelo botão ＋, pelo Insert+B e pelo
Shift+Enter); que as duas barras, ao fechar de qualquer jeito (Esc, ×, Cancelar, Salvar/Adicionar, fechamento imediato), devolvem o foco à lista; e que o foco aparece na
imagem de cada tipo de botão (as fotos só provam que o foco MUDA a imagem, e que não muda o tamanho do botão).

O que NENHUM teste daqui prova, porque exige o Windows de verdade (está na conferência da rodada): se o anel do foco é bonito e legível em cada tema e em cada cor de
acento; o Tab com um leitor de tela; os teclados que mandam o Shift+Tab como `Key_Tab` com o Shift em vez de `Key_Backtab` (aqui vai `Key_Backtab`, como o Windows e o X11
mandam); o Enter do teclado numérico em todos os teclados (aqui, `Key_Enter` com `KeypadModifier`, como o Qt entrega); a sensação de percorrer a janela só pelo teclado.

Duas coisas que NÃO fazem parte da conferência e que o arquivo diz onde aparecem: o "Salvar configurações" vai pelo caminho de verdade (o botão do rodapé, o sinal `saved`,
a mensagem e o fechamento), mas com o `apply()` do painel trocado por um vazio (`_nao_gravar_as_configuracoes`: o que ele grava não é assunto de foco e nenhum teste o
percorre ainda); e duas DESCOBERTAS que a ficha não previa, achadas ao ler o código para escrever estes testes: o campo "Texto:" da barra de comando (um `QTextEdit`)
prende o Tab para a frente (o Tab digita uma tabulação), e a ordem do Tab da barra de comando depende da ordem de criação dos campos (a rodada mostrou que hoje ela já
vai de cima para baixo; o teste ficou como vigia).

Um fato do ambiente que os testes contornam sem esconder: na rodada do Actions a barra do alto mostrou só 8 dos botões ativos (os de "Mostrar teclado" e "Mostrar mouse"
ficaram escondidos pelo `QToolBar`, que manda para o menu "»" o que não cabe na largura que tem; nada no código define essa largura, a função `size_toolbar` de
`_build_toolbar` nunca é chamada). Por isso a ordem do Tab da barra é medida sobre os botões que estão ATIVOS E À VISTA (`_ativos_em_ordem_visual`), sem supor quais são, e o
caso "botão marcado" das fotos alarga a barra antes de fotografar (`_garantir_a_vista`).

Marcador `isolado`: cada teste deste arquivo roda num PROCESSO PRÓPRIO, com tempo limite (ver test_main_window_smoke.py).
"""
import pytest

pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit, QPushButton, QWidget  # noqa: E402

from automationstudio.command_editor import ScrollableTabWidget  # noqa: E402
from automationstudio.core import AutomationMap, InputType, map_from_json  # noqa: E402
from automationstudio.project import ProjectManager  # noqa: E402
from testsupport.gui_helpers import processar_eventos  # noqa: E402

pytestmark = [pytest.mark.gui, pytest.mark.isolado]

_PASTA = "dados_reais"
LINHA = 3                       # a linha do "Click genshin" em que o dono está nos outros testes do teclado
LIMITE_DE_TABS = 90             # a janela tem ~30 paradas: sobra para dar a volta inteira e ainda pegar um defeito
ESCOLHER_PASTA = "Escolher pasta…"
SALVAR_CONFIGURACOES = "Salvar configurações"
CANCELAR = "Cancelar"
ADICIONAR = "Adicionar"
GUIAS = ("Aparência", "Teclado e mouse virtuais", "Gravação", "Mapas", "Controles", "Execução")
# Os campos de cada página das Configurações na ORDEM EM QUE APARECEM (a do layout, não a da criação: na página "Aparência" a caixa do tema escuro vem antes da do claro,
# mas o acento claro foi criado logo depois do escuro). Conferida no código (`AppSettingsDialog.__init__`); o botão sem atributo vai pelo texto.
CAMPOS_DAS_PAGINAS = (
    ("theme_mode", "accent_dark", "virtual_surface_dark", "virtual_text_dark", "accent_light", "light_surface", "light_contrast",
     "virtual_surface_light", "virtual_text_light", "virtual_accent"),
    ("mode", "kt", "mt", "ko", "mo", "show_min", "show_keyboard", "show_mouse", "click", "top"),
    ("rk", "rb", "rm", "rs", "rd", "rmerge", "rj", "rsamp", "ik", "im"),
    ("maps_path", ESCOLHER_PASTA),
    ("pause", "resume", "emergency", "record_toggle", "record_cancel", "undo_ram", "confirm_sound"),   # a caixa do som entrou por último no 25.9 (T4b)
    ("text_interval", "app_stable", "app_after", "app_wait_timeout", "app_learning"),
)
_POLITICAS = {0: "NoFocus", 1: "TabFocus", 2: "ClickFocus", 11: "StrongFocus", 15: "WheelFocus"}


def _qtest():
    """O módulo `QTest`, importado só na hora de usar (nenhum dos dublês o tem; ver test_teclado_janela.py)."""
    from PySide6.QtTest import QTest
    return QTest


# ------------------------------------------------------------------------------------------------ montagem
def _pasta(tmp_path):
    return tmp_path / _PASTA


def _real(legacy_maps, prefixo: str) -> AutomationMap:
    """O mapa real que começa por `prefixo`."""
    return map_from_json(legacy_maps[next(nome for nome in legacy_maps if nome.startswith(prefixo))])


def _ativar(janela) -> None:
    janela.show()
    janela.raise_()
    janela.activateWindow()
    processar_eventos(80)


def _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """A janela com o mapa real "Click genshin" aberto no editor, mostrada e ATIVA (sem janela ativa o Qt não dá foco a ninguém), com o bip mudo."""
    mapa = _real(legacy_maps, "Click")
    ProjectManager(_pasta(tmp_path)).save_map(mapa)
    janela = abrir_janela(pasta=_pasta(tmp_path))
    janela.show()
    processar_eventos(60)
    janela._select_map_by_name(mapa.name)
    processar_eventos(120)
    assert janela._current_map is not None and janela._current_map.name == mapa.name, "o mapa não abriu no editor"
    assert janela.command_table._automation_map is janela._current_map, "a tabela não mostra o mapa aberto"
    monkeypatch.setattr(QApplication, "beep", staticmethod(lambda: None))   # nunca toca de verdade
    _ativar(janela)
    return janela


# ------------------------------------------------------------------------------------------------ o que o teste lê
def _foco():
    return QApplication.focusWidget()


def _numero_da_politica(widget) -> int:
    """A política de foco como número, qualquer que seja a forma do enum (`IntEnum`, `Enum` ou o antigo): TabFocus=1, ClickFocus=2, StrongFocus=11, WheelFocus=15."""
    politica = widget.focusPolicy()
    return int(getattr(politica, "value", politica))


def _parada_de_tab(widget) -> bool:
    """O Tab alcança o widget (o bit TabFocus da política). Não compara com `StrongFocus`: o Qt mexe sozinho no bit nos botões de um grupo exclusivo (as guias)."""
    return bool(_numero_da_politica(widget) & 1)


def _politica(widget) -> str:
    valor = _numero_da_politica(widget)
    return _POLITICAS.get(valor, str(valor))


def _quem(widget) -> str:
    """Um nome curto para a mensagem de falha: a classe e o texto (ou o nome do objeto)."""
    if widget is None:
        return "(nenhum)"
    try:
        classe = widget.metaObject().className()
        texto = widget.text() if callable(getattr(widget, "text", None)) else ""
        rotulo = str(texto)[:28] or widget.objectName()
    except RuntimeError:
        return "(destruído)"
    return f"{classe}({rotulo})" if rotulo else classe


def _caminho(widgets) -> str:
    return " → ".join(_quem(w) for w in widgets) or "(nenhum passo)"


def _onde(janela) -> str:
    return (f"foco={_quem(_foco())} janela_ativa={janela.isActiveWindow()} plataforma={QGuiApplication.platformName()!r} "
            f"barra_lateral={janela._command_sidebar_mode!r} página={janela.pages.currentIndex()}")


def _esperar(condicao, limite: float = 5.0) -> bool:
    import time
    fim = time.monotonic() + limite
    while time.monotonic() < fim:
        processar_eventos(20)
        if condicao():
            return True
    return False


def _botoes_da_barra(janela) -> list:
    """Os botões da barra do alto, na ordem em que as ações foram postas (os separadores não têm botão)."""
    barra = janela.main_toolbar
    achados = []
    for acao in barra.actions():
        if acao.isSeparator():
            continue
        botao = barra.widgetForAction(acao)
        if botao is not None:
            achados.append(botao)
    return achados


def _ativos_em_ordem_visual(janela) -> list:
    """Os botões da barra que o Tab pode alcançar (ativos e mostrados), da esquerda para a direita."""
    return sorted((b for b in _botoes_da_barra(janela) if b.isEnabled() and b.isVisible()), key=lambda b: b.x())


def _botao_da_barra(janela, trecho: str):
    achados = [b for b in _botoes_da_barra(janela) if trecho in b.text()]
    assert len(achados) == 1, f"esperava UM botão da barra com {trecho!r} e achei {len(achados)} entre: " + ", ".join(_quem(b) for b in _botoes_da_barra(janela))
    return achados[0]


def _na_vista(janela, botao) -> bool:
    """O botão inteiro está dentro da parte que se vê da faixa rolável da barra do alto."""
    area = janela.toolbar_scroll.viewport()
    canto = botao.mapTo(area, QPoint(0, 0))
    return canto.x() >= 0 and canto.x() + botao.width() <= area.width()


def _medida_na_vista(janela, botao) -> str:
    """Onde o botão está na faixa rolável da barra do alto, em números (para a mensagem de falha: o que `_na_vista` calcula e a posição da rolagem)."""
    area = janela.toolbar_scroll.viewport()
    rolagem = janela.toolbar_scroll.horizontalScrollBar()
    canto = botao.mapTo(area, QPoint(0, 0))
    return f"x={canto.x()} largura={botao.width()} vista={area.width()} rolagem={rolagem.value()}/{rolagem.maximum()}"


def _botao_do_rodape(janela, texto: str):
    botoes = janela.command_sidebar_footer.findChildren(QPushButton)
    achados = [b for b in botoes if b.text() == texto]
    assert len(achados) == 1, f"o rodapé da barra lateral deveria ter UM botão {texto!r}; achei {len(achados)} entre: " + ", ".join(_quem(b) for b in botoes)
    return achados[0]


def _rodape_em_ordem_visual(janela) -> list:
    """Os botões do rodapé da barra lateral, da esquerda para a direita (a ordem muda com a plataforma: o `QDialogButtonBox` a escolhe)."""
    botoes = [b for b in janela.command_sidebar_footer.findChildren(QPushButton) if b.isVisible()]
    return sorted(botoes, key=lambda b: b.mapTo(janela, QPoint(0, 0)).x())


def _faixa(painel):
    faixa = painel.findChild(ScrollableTabWidget)
    assert faixa is not None, "as configurações não têm a faixa de guias"
    return faixa


def _guias(painel) -> list:
    """Os botões das guias, na ordem. `botoes()` é a leitura pública que a ficha pede (T4a-7); enquanto não existe, a lista interna da faixa."""
    faixa = _faixa(painel)
    leitura = getattr(faixa, "botoes", None)
    if callable(leitura):
        return list(leitura())
    camada = faixa._bar_layout
    return [camada.itemAt(i).widget() for i in range(camada.count()) if camada.itemAt(i).widget() is not None]


def _campo(painel, nome: str):
    """O widget do campo `nome` das Configurações: o atributo do painel ou, para o botão que não tem atributo, o botão de texto igual."""
    if nome == ESCOLHER_PASTA:
        achados = [b for b in painel.findChildren(QPushButton) if b.text() == nome]
        assert len(achados) == 1, f"esperava UM botão {nome!r} nas configurações e achei {len(achados)}"
        return achados[0]
    campo = getattr(painel, nome, None)
    assert campo is not None, f"as configurações não têm o campo {nome!r}"
    return campo


def _campos_da_pagina(painel, pagina: int) -> dict:
    return {nome: _campo(painel, nome) for nome in CAMPOS_DAS_PAGINAS[pagina]}


def _dono_do_foco(candidatos: dict, foco):
    """O nome do campo (de `candidatos`: nome → widget) que tem o foco, contando o editor de dentro (a caixa numérica foca o QLineEdit dela). None: é outro widget."""
    if foco is None:
        return None
    for nome, widget in candidatos.items():
        if widget is foco or widget.hasFocus() or widget.isAncestorOf(foco):
            return nome
    return None


def _nomes(candidatos: dict, widgets) -> list:
    saida = []
    for widget in widgets:
        nome = _dono_do_foco(candidatos, widget)
        saida.append(nome if nome is not None else _quem(widget))
    return saida


# ------------------------------------------------------------------------------------------------ o que o teste faz
def _focar_a_lista(janela, linha: int = LINHA, coluna: int = 0):
    """Seleciona a célula e dá o foco à lista com a janela ATIVA, como o usuário que clica nela."""
    tabela = janela.command_table.table
    _ativar(janela)
    tabela.clearFocus()
    tabela.selectRow(linha)
    tabela.setCurrentCell(linha, coluna)
    tabela.setFocus(Qt.OtherFocusReason)
    processar_eventos(40)
    assert (tabela.currentRow(), tabela.currentColumn()) == (linha, coluna), f"a célula ({linha}, {coluna}) não ficou atual: " + _onde(janela)
    assert tabela.hasFocus(), "a lista não ficou com o foco: " + _onde(janela)
    return tabela


def _tecla(tecla, modificadores=Qt.NoModifier) -> None:
    """Aperta e solta `tecla` no widget que tem o FOCO (é para onde a tecla de verdade vai) e deixa o laço de eventos andar."""
    alvo = QApplication.focusWidget()
    assert alvo is not None, "nenhum widget tem o foco para receber a tecla"
    _qtest().keyClick(alvo, tecla, modificadores)
    processar_eventos(0)


def _tab() -> None:
    _tecla(Qt.Key_Tab)


def _shift_tab() -> None:
    """O Shift+Tab como o teclado de verdade o entrega (Windows e X11): `Key_Backtab` com o Shift."""
    _tecla(Qt.Key_Backtab, Qt.ShiftModifier)


def _andar(passo, limite: int = LIMITE_DE_TABS, parar_quando=None) -> list:
    """Aperta `passo` (`_tab` ou `_shift_tab`) até `limite` vezes e devolve quem ficou com o foco a cada vez (o ponto de partida não entra). Para ao chegar num widget
    que `parar_quando` aceita (ele entra na lista) e quando o foco NÃO muda ou some (o Tab foi engolido: o último da lista é o widget onde ficou parado)."""
    vistos = []
    atual = _foco()
    for _ in range(limite):
        passo()
        novo = _foco()
        vistos.append(novo)
        if novo is None or novo is atual:
            break
        if parar_quando is not None and parar_quando(novo):
            break
        atual = novo
    return vistos


def _abrir_as_configuracoes(janela):
    janela._open_settings()
    assert _esperar(lambda: janela._command_sidebar_mode == "settings" and janela._command_sidebar_dialog is not None), "as configurações não abriram. " + _onde(janela)
    processar_eventos(450)   # a animação da barra lateral dura 180 ms
    return janela._command_sidebar_dialog


def _nao_gravar_as_configuracoes(painel, monkeypatch) -> None:
    """Troca por um vazio o `apply()` do painel: o botão "Salvar configurações" continua indo pelo caminho de verdade (o botão do rodapé, `_embedded_save`, o sinal `saved`,
    a mensagem e o fechamento da barra), mas o que o `apply()` grava (tema, pasta dos mapas, atalhos globais) não é assunto destes testes de foco e nenhum outro teste o
    percorre: um defeito dele, ou do ambiente do Actions, viraria uma falha que nada tem a ver com o Tab."""
    monkeypatch.setattr(painel, "apply", lambda: None)


def _guia_na_vista(faixa, guia) -> bool:
    """A guia inteira está dentro da parte que se vê da faixa de guias."""
    area = faixa._bar_scroll.viewport()
    canto = guia.mapTo(area, QPoint(0, 0))
    return canto.x() >= 0 and canto.x() + guia.width() <= area.width()


def _abrir_a_barra_de_comando(janela):
    """A barra lateral de adicionar comando, pelo mesmo caminho do botão ＋ (o clique no botão da lista)."""
    janela.command_table.btn_add.click()
    assert _esperar(lambda: janela._command_sidebar_mode == "add" and janela._command_sidebar_dialog is not None), "a barra de comando não abriu. " + _onde(janela)
    processar_eventos(450)
    return janela._command_sidebar_dialog


def _esperar_o_fechamento(janela) -> bool:
    return _esperar(lambda: janela._command_sidebar_dialog is None and not janela.command_sidebar.isVisible())


def _enviar_enter_repetido(widget) -> None:
    """Um Enter de repetição automática (a tecla segurada): o `autorep` do evento é verdadeiro. Vai pelo `sendEvent`, que passa pelos filtros do aplicativo."""
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent
    evento = QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier, "\r", True, 1)
    QApplication.sendEvent(widget, evento)
    processar_eventos(0)


# ================================================================================================ A. a barra do alto
def test_os_15_botoes_da_barra_do_alto_sao_paradas_de_tab(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """H1 (confirmada na rodada vermelha: os 15 nascem NoFocus). O `QToolBar` cria cada botão sem foco; T4a-2 os faz TabFocus (o Tab chega, e o clique do mouse não rouba
    o foco da lista: ver o teste do clique)."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    botoes = _botoes_da_barra(janela)
    assert len(botoes) == 15, f"a barra do alto tem 15 botões (e 2 separadores); achei {len(botoes)}: " + ", ".join(_quem(b) for b in botoes)
    sem_tab = {_quem(b): _politica(b) for b in botoes if _politica(b) != "TabFocus"}
    assert not sem_tab, f"botões da barra que NÃO são parada de Tab (botão: política de foco de hoje): {sem_tab}"


def test_as_areas_rolaveis_da_janela_principal_ficam_sem_foco(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """H2. Um `QScrollArea` nasce com foco forte: a faixa da barra do alto e a do painel lateral seriam paradas de Tab vazias, e (visto na rodada vermelha) o clique num
    botão da barra, que não aceita foco, SOBE até a área rolável e lhe dá o foco, tirando-o da lista. T4a-3: as duas ficam NoFocus."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    areas = (("barra do alto", janela.toolbar_scroll), ("painel lateral", janela.command_sidebar_scroll))
    com_foco = {nome: _politica(area) for nome, area in areas if _politica(area) != "NoFocus"}
    assert not com_foco, f"áreas roláveis que seguram o Tab sem ter o que fazer com o foco (área: política de hoje): {com_foco}"


def test_a_faixa_de_guias_das_configuracoes_fica_sem_foco(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """H2, a terceira área: a `DragScrollArea` que rola a faixa das guias das Configurações (T4a-3)."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    painel = _abrir_as_configuracoes(janela)
    area = _faixa(painel)._bar_scroll
    assert _politica(area) == "NoFocus", f"a área rolável da faixa de guias segura o Tab sem ter o que fazer com o foco (política de hoje: {_politica(area)})"


def test_o_tab_percorre_a_barra_do_alto_na_ordem_visual(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """T4a-2: de botão em botão, da esquerda para a direita, só pelos ativos (o Qt pula o que está desativado)."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    ativos = _ativos_em_ordem_visual(janela)
    assert len(ativos) >= 8, "poucos botões ativos na barra para provar a ordem: " + _caminho(ativos)
    ativos[0].setFocus(Qt.TabFocusReason)
    processar_eventos(40)
    assert ativos[0].hasFocus(), "o primeiro botão da barra não recebeu o foco por código. " + _onde(janela)
    visto = _andar(_tab, limite=len(ativos) - 1)
    assert [_quem(w) for w in visto] == [_quem(b) for b in ativos[1:]], (
        "o Tab não andou pela barra do alto de botão em botão, na ordem em que aparecem.\n"
        f"esperado: {_caminho(ativos[1:])}\n     veio: {_caminho(visto)}")


def test_o_shift_tab_percorre_a_barra_do_alto_no_sentido_inverso(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    ativos = _ativos_em_ordem_visual(janela)
    assert len(ativos) >= 8, "poucos botões ativos na barra para provar a ordem: " + _caminho(ativos)
    ativos[-1].setFocus(Qt.BacktabFocusReason)
    processar_eventos(40)
    assert ativos[-1].hasFocus(), "o último botão da barra não recebeu o foco por código. " + _onde(janela)
    visto = _andar(_shift_tab, limite=len(ativos) - 1)
    esperado = list(reversed(ativos[:-1]))
    assert [_quem(w) for w in visto] == [_quem(b) for b in esperado], (
        "o Shift+Tab não andou pela barra do alto de botão em botão, no sentido inverso.\n"
        f"esperado: {_caminho(esperado)}\n     veio: {_caminho(visto)}")


def test_o_foco_que_chega_a_um_botao_fora_da_vista_rola_a_barra_ate_ele(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """H5, o caminho de FORA: o foco que o Tab traz da lista (ou do código) a um botão escondido não passa pela área rolável, e o Qt só rola quando o Tab nasce DENTRO
    dela. Com a janela estreita a barra do alto rola; o primeiro e o último botão, com a faixa rolada para o lado oposto, têm de aparecer.

    O foco PARTE da lista a cada volta: o Actions (2026-12-13) mostrou que a janela abre com o foco no primeiro botão da barra (é a primeira parada da corrente de
    foco, e o Qt a escolhe ao ativar a janela), e dar o foco a quem já o tem não é uma chegada: o Qt não manda o `FocusIn`, e nada rola. Sem esta partida, o teste
    media "o foco que já estava lá" e acusava o primeiro botão, que não tinha o que provar."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    janela.resize(640, 600)
    _ativar(janela)
    rolagem = janela.toolbar_scroll.horizontalScrollBar()
    assert rolagem.maximum() > 200, f"a janela não ficou estreita o bastante para a barra do alto rolar (largura {janela.width()}, rolagem máxima {rolagem.maximum()})"
    ativos = _ativos_em_ordem_visual(janela)
    fora = []
    for botao, lado in ((ativos[0], rolagem.maximum()), (ativos[-1], 0)):
        _focar_a_lista(janela)   # a partida: o foco está fora da barra, e o botão ainda não o tem
        assert not botao.hasFocus(), f"preparo: {_quem(botao)} ainda tem o foco com a lista focada. " + _onde(janela)
        rolagem.setValue(lado)   # o lado oposto ao do botão: ele fica escondido
        processar_eventos(40)
        assert not _na_vista(janela, botao), f"preparo: {_quem(botao)} deveria estar fora da vista com a faixa em {lado} ({_medida_na_vista(janela, botao)})"
        botao.setFocus(Qt.TabFocusReason)
        processar_eventos(60)
        if not (botao.hasFocus() and _na_vista(janela, botao)):
            fora.append(f"{_quem(botao)} (com foco: {botao.hasFocus()}; {_medida_na_vista(janela, botao)})")
    assert not fora, "o botão recebeu o foco e a barra não rolou até ele: " + ", ".join(fora)


@pytest.mark.parametrize("sentido", ["tab", "shift_tab"], ids=["tab", "shift_tab"])
def test_o_tab_dentro_da_barra_estreita_traz_cada_botao_para_a_vista(sentido, sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """H5, o caminho de DENTRO: o Tab que nasce num botão da barra passa pela área rolável, que o Qt manda mostrar o novo foco. Com a janela estreita, cada parada
    do Tab, do primeiro ao último botão (e o inverso no Shift+Tab), tem de estar inteira à vista."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    janela.resize(640, 600)
    _ativar(janela)
    rolagem = janela.toolbar_scroll.horizontalScrollBar()
    assert rolagem.maximum() > 200, f"a janela não ficou estreita o bastante para a barra do alto rolar (largura {janela.width()}, rolagem máxima {rolagem.maximum()})"
    ativos = _ativos_em_ordem_visual(janela)
    ordem = ativos if sentido == "tab" else list(reversed(ativos))
    passo = _tab if sentido == "tab" else _shift_tab
    rolagem.setValue(0 if sentido == "tab" else rolagem.maximum())
    processar_eventos(40)
    ordem[0].setFocus(Qt.TabFocusReason)
    processar_eventos(60)
    assert ordem[0].hasFocus() and _na_vista(janela, ordem[0]), f"o botão de partida {_quem(ordem[0])} não ficou com o foco e à vista. " + _onde(janela)
    problemas = []
    for esperado in ordem[1:]:
        passo()
        if not esperado.hasFocus():
            problemas.append(f"o foco não foi para {_quem(esperado)} (foi para {_quem(_foco())})")
            break
        if not _na_vista(janela, esperado):
            problemas.append(f"{_quem(esperado)} recebeu o foco FORA da vista")
    assert not problemas, "; ".join(problemas)


def test_o_clique_do_mouse_nos_botoes_da_barra_nao_tira_o_foco_da_lista(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """T4a-2 e T4a-3. Descoberta da rodada vermelha: HOJE o clique do mouse num botão da barra TIRA o foco da lista (o botão não aceita foco, o Qt sobe até o primeiro pai
    que aceita e dá o foco à área rolável da barra, que é StrongFocus): quem edita a lista e clica em "💾 Salvar" precisa clicar na lista de novo. Com os botões TabFocus
    (o clique não lhes dá foco) e a área NoFocus, o foco fica onde estava. Se a implementação usasse StrongFocus nos botões, este teste cairia do mesmo jeito."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    tabela = _focar_a_lista(janela)
    botao = _botao_da_barra(janela, "Salvar")
    janela.status_bar.clearMessage()
    _qtest().mouseClick(botao, Qt.LeftButton)
    processar_eventos(40)
    assert janela.status_bar.currentMessage() == f"Mapa '{janela._current_map.name}' salvo.", "o clique não acionou o botão Salvar: " + _onde(janela)
    assert tabela.hasFocus(), "o clique do mouse no botão da barra tirou o foco da lista: " + _onde(janela)


def test_o_espaco_aciona_o_botao_da_barra_em_foco(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """Controle (H3). O Espaço sempre acionou o botão em foco, `QToolButton` inclusive: o que falta à barra é o Enter, não o Espaço."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    botao = _botao_da_barra(janela, "Salvar")
    botao.setFocus(Qt.TabFocusReason)
    processar_eventos(40)
    assert botao.hasFocus(), "o botão Salvar não recebeu o foco por código. " + _onde(janela)
    janela.status_bar.clearMessage()
    _tecla(Qt.Key_Space)
    assert janela.status_bar.currentMessage() == f"Mapa '{janela._current_map.name}' salvo.", "o Espaço não acionou o botão em foco: " + _onde(janela)


def test_o_enter_aciona_uma_vez_o_botao_da_barra_em_foco_e_so_sem_modificador_e_sem_repeticao(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """T4a-4 (H3: o `QToolButton` ignora o Enter). O Enter e o Enter do teclado numérico (o Qt o entrega com `KeypadModifier`, e o próprio `QDialog` o trata como Enter)
    acionam o botão em foco UMA vez cada; com Ctrl, Shift ou Alt não, para não roubar as combinações; e a repetição automática da tecla segurada não repete a ação."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    botao = _botao_da_barra(janela, "Salvar")
    acoes = []
    botao.defaultAction().triggered.connect(lambda *_: acoes.append(1))
    botao.setFocus(Qt.TabFocusReason)
    processar_eventos(40)
    assert botao.hasFocus(), "o botão Salvar não recebeu o foco por código. " + _onde(janela)
    mensagem = f"Mapa '{janela._current_map.name}' salvo."
    janela.status_bar.clearMessage()
    _tecla(Qt.Key_Return)
    assert len(acoes) == 1 and janela.status_bar.currentMessage() == mensagem, f"o Enter deveria acionar o botão UMA vez (acionou {len(acoes)}). " + _onde(janela)
    janela.status_bar.clearMessage()
    _tecla(Qt.Key_Enter, Qt.KeypadModifier)
    assert len(acoes) == 2 and janela.status_bar.currentMessage() == mensagem, f"o Enter do teclado numérico deveria acionar o botão (ações: {len(acoes)}). " + _onde(janela)
    for modificador in (Qt.ControlModifier, Qt.ShiftModifier, Qt.AltModifier):
        _tecla(Qt.Key_Return, modificador)
    assert len(acoes) == 2, f"o Enter com Ctrl, Shift ou Alt não pode acionar o botão (ações: {len(acoes)})"
    _enviar_enter_repetido(botao)
    assert len(acoes) == 2, f"o Enter de repetição automática não pode acionar o botão de novo (ações: {len(acoes)})"


# ================================================================================================ B. o Enter fora da barra do alto
def test_o_enter_aciona_os_botoes_comuns_da_janela(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """T4a-4. Um `QPushButton` fora de um diálogo só responde ao Espaço (não é `autoDefault`): o "▣ Abrir Timeline" é um deles. O dono quer o Enter."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    assert janela.pages.currentIndex() == 2, "preparo: o editor deveria estar na página 2. " + _onde(janela)
    botao = janela.btn_timeline
    botao.setFocus(Qt.TabFocusReason)
    processar_eventos(40)
    assert botao.hasFocus(), "o botão da timeline não recebeu o foco por código. " + _onde(janela)
    _tecla(Qt.Key_Return)
    assert _esperar(lambda: janela.pages.currentIndex() == 3, 3.0), "o Enter no botão ▣ Abrir Timeline não abriu a timeline. " + _onde(janela)


def test_o_enter_em_outra_janela_segue_as_regras_dela(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """Controle (T4a-4). O filtro do Enter vale só para a janela principal: num diálogo de fora o botão é `autoDefault` e o Qt já o aciona UMA vez (o filtro não pode
    dobrar nem tirar isso); numa janela comum de fora o Enter continua sem fazer nada."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    assert janela.isVisible(), "preparo: a janela principal deveria estar à vista"
    cliques = {"dialogo": 0, "janela": 0}
    dialogo = QDialog()
    do_dialogo = QPushButton("Ok", dialogo)
    do_dialogo.clicked.connect(lambda *_: cliques.__setitem__("dialogo", cliques["dialogo"] + 1))
    comum = QWidget()
    da_janela = QPushButton("Ok", comum)
    da_janela.clicked.connect(lambda *_: cliques.__setitem__("janela", cliques["janela"] + 1))
    try:
        _qtest().keyClick(do_dialogo, Qt.Key_Return)
        _qtest().keyClick(da_janela, Qt.Key_Return)
        processar_eventos(0)
        assert cliques == {"dialogo": 1, "janela": 0}, f"o Enter de fora da janela principal mudou (cliques: {cliques}); o do diálogo aciona UMA vez e o da janela comum, nenhuma"
    finally:
        dialogo.deleteLater()
        comum.deleteLater()


def test_o_enter_nao_age_em_caixa_de_marcar_nem_em_campo_de_texto(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """Controle (T4a-4). O filtro só vale para botões de apertar: a caixa de marcar continua só com o Espaço, e o Enter num campo de texto chega ao campo
    (`returnPressed`) em vez de ser tomado."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    painel = _abrir_as_configuracoes(janela)
    faixa = _faixa(painel)
    faixa.setCurrentIndex(1)
    processar_eventos(60)
    caixa = _campo(painel, "show_min")
    antes = caixa.isChecked()
    caixa.setFocus(Qt.TabFocusReason)
    processar_eventos(40)
    assert caixa.hasFocus(), "a caixa de marcar não recebeu o foco por código. " + _onde(janela)
    _tecla(Qt.Key_Return)
    assert caixa.isChecked() == antes, "o Enter marcou ou desmarcou a caixa (só o Espaço faz isso)"
    assert janela._command_sidebar_mode == "settings" and janela.command_sidebar.isVisible(), "o Enter na caixa fechou ou trocou o painel das configurações"
    _tecla(Qt.Key_Space)
    assert caixa.isChecked() != antes, "o Espaço deixou de marcar ou desmarcar a caixa"
    faixa.setCurrentIndex(3)
    processar_eventos(60)
    campo = _campo(painel, "maps_path")
    chegou = []
    campo.returnPressed.connect(lambda: chegou.append(1))
    campo.setFocus(Qt.TabFocusReason)
    processar_eventos(40)
    assert campo.hasFocus(), "o campo de texto não recebeu o foco por código. " + _onde(janela)
    _tecla(Qt.Key_Return)
    assert chegou == [1], f"o Enter não chegou ao campo de texto (returnPressed: {len(chegou)} vez): o filtro de Enter não pode tomá-lo"
    assert janela._command_sidebar_mode == "settings" and janela.command_sidebar.isVisible(), "o Enter no campo de texto fechou ou trocou o painel das configurações"


@pytest.mark.parametrize("botao", ["cancelar", "salvar"], ids=["cancelar", "salvar"])
def test_o_enter_aciona_cancelar_e_salvar_no_rodape_das_configuracoes(botao, sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """T4a-4 (H4). Os dois botões do rodapé moram no corpo da janela principal, fora do diálogo: o "Cancelar" não é `autoDefault` e o Enter não o aciona; o "Salvar
    configurações" é o padrão do rodapé e o Qt pode já acioná-lo. Os dois têm de acionar, UMA vez, e a barra fecha."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    _focar_a_lista(janela)
    painel = _abrir_as_configuracoes(janela)
    _nao_gravar_as_configuracoes(painel, monkeypatch)
    texto = CANCELAR if botao == "cancelar" else SALVAR_CONFIGURACOES
    alvo = _botao_do_rodape(janela, texto)
    cliques = []
    alvo.clicked.connect(lambda *_: cliques.append(1))
    janela.status_bar.clearMessage()
    alvo.setFocus(Qt.TabFocusReason)
    processar_eventos(40)
    assert alvo.hasFocus(), f"o botão {texto!r} não recebeu o foco por código. " + _onde(janela)
    _tecla(Qt.Key_Return)
    assert _esperar_o_fechamento(janela), f"o Enter no botão {texto!r} do rodapé não fechou a barra lateral (cliques: {len(cliques)}). " + _onde(janela)
    assert len(cliques) == 1, f"o Enter deveria acionar o botão {texto!r} UMA vez (acionou {len(cliques)})"
    if botao == "salvar":
        assert janela.status_bar.currentMessage() == "Configurações salvas.", "o Enter no Salvar configurações não salvou: " + janela.status_bar.currentMessage()


@pytest.mark.parametrize("botao", ["cancelar", "adicionar"], ids=["cancelar", "adicionar"])
def test_o_enter_aciona_cancelar_e_adicionar_no_rodape_da_barra_de_comando(botao, sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """T4a-4. Os botões do rodapé da barra de comando são `QPushButton` comuns, fora do diálogo: só o Espaço os acionava. Cancelar fecha sem criar nada; Adicionar cria UM
    comando (com a tecla Q, para o formulário passar na conferência)."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    _focar_a_lista(janela)
    total = len(janela._current_map.commands)
    painel = _abrir_a_barra_de_comando(janela)
    painel.target_combo.setCurrentText("Q")
    texto = CANCELAR if botao == "cancelar" else ADICIONAR
    alvo = _botao_do_rodape(janela, texto)
    alvo.setFocus(Qt.TabFocusReason)
    processar_eventos(40)
    assert alvo.hasFocus(), f"o botão {texto!r} não recebeu o foco por código. " + _onde(janela)
    _tecla(Qt.Key_Return)
    assert _esperar_o_fechamento(janela), f"o Enter no botão {texto!r} do rodapé não fechou a barra lateral. " + _onde(janela)
    esperado = total if botao == "cancelar" else total + 1
    assert len(janela._current_map.commands) == esperado, f"depois do Enter em {texto!r} o mapa tem {len(janela._current_map.commands)} comandos; esperava {esperado}"


# ================================================================================================ C. a lista de comandos
@pytest.mark.parametrize("tecla", ["tab", "shift_tab"], ids=["tab", "shift_tab"])
def test_tab_e_shift_tab_tiram_o_foco_da_lista_sem_mudar_a_celula_atual(tecla, sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """T4a-1 (H6). Hoje o filtro da lista trata o Tab como "uma célula para a direita" e o Shift+Tab cai na navegação por célula do próprio Qt (`tabKeyNavigation`): o
    foco fica preso na lista. A planilha não é lugar de Tab para quem não edita: ele sai da lista, e a célula atual fica onde estava."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    tabela = _focar_a_lista(janela, LINHA, 2)
    (_tab if tecla == "tab" else _shift_tab)()
    atual = (tabela.currentRow(), tabela.currentColumn())
    assert not tabela.hasFocus(), f"o {tecla} não tirou o foco da lista (célula atual {atual}; foco em {_quem(_foco())})"
    assert atual == (LINHA, 2), f"o {tecla} mudou a célula atual de ({LINHA}, 2) para {atual}"


def test_a_edicao_de_celula_continua_confirmando_e_andando_no_tab(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """Controle (T4a-1). O Tab DENTRO do editor de uma célula é do delegado de edição e continua como numa planilha: confirma e vai para a coluna seguinte. Só o Tab
    da lista, sem editar, saiu."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    tabela = _focar_a_lista(janela, LINHA, 4)
    assert janela.command_table.editar_celula_atual(), "preparo: a coluna 4 (início) deveria se editar"
    processar_eventos(60)
    editor = _foco()
    assert isinstance(editor, QLineEdit) and tabela.viewport().isAncestorOf(editor), "o editor da célula não abriu com o foco: " + _onde(janela)
    _tab()
    assert (tabela.currentRow(), tabela.currentColumn()) == (LINHA, 5), f"o Tab no editor deveria ir para a coluna 5 (foi para {(tabela.currentRow(), tabela.currentColumn())})"
    assert tabela.hasFocus(), "depois de confirmar, o foco deveria voltar à lista: " + _onde(janela)


@pytest.mark.parametrize("sentido", ["tab", "shift_tab"], ids=["tab", "shift_tab"])
def test_o_tab_nao_prende_o_teclado_para_frente_nem_para_tras(sentido, sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """T4a-1 e T4a-2: dando a volta pela janela inteira, só com o Tab (ou só com o Shift+Tab), o foco passa por todos os botões ativos da barra do alto e VOLTA à lista, sem
    parar em lugar nenhum. Nenhuma parada pode engolir a tecla."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    tabela = _focar_a_lista(janela)
    passo = _tab if sentido == "tab" else _shift_tab
    visto = _andar(passo, parar_quando=lambda w: tabela.hasFocus())
    assert visto and not (len(visto) == 1 and tabela.hasFocus()), f"o {sentido} não tirou o foco da lista: " + _onde(janela)
    assert tabela.hasFocus() and len(visto) < LIMITE_DE_TABS, f"o {sentido} não voltou à lista em {len(visto)} passos; ficou parado em {_quem(_foco())}. Caminho: {_caminho(visto)}"
    passou_por = {_quem(w) for w in visto}
    faltam = [_quem(b) for b in _ativos_em_ordem_visual(janela) if _quem(b) not in passou_por]
    assert not faltam, f"o {sentido} deu a volta sem passar por estes botões da barra: {faltam}. Caminho: {_caminho(visto)}"


# ================================================================================================ D. as Configurações
@pytest.mark.parametrize("como", ["codigo", "botao", "atalho"], ids=["codigo", "botao", "atalho"])
def test_abrir_as_configuracoes_leva_o_foco_para_a_guia_atual(como, sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """T4a-8. Abrir a barra lateral deixava o foco onde estava (na lista, atrás do painel): o usuário que abre as Configurações pelo teclado teria de achar o painel com
    o Tab. Agora o foco vai para a guia atual, por qualquer um dos três caminhos: o código, o botão ⚙ da barra e o atalho Ctrl+,."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    _focar_a_lista(janela)
    if como == "codigo":
        janela._open_settings()
    elif como == "botao":
        janela.main_toolbar.widgetForAction(janela.btn_settings).click()
    else:
        _tecla(Qt.Key_Comma, Qt.ControlModifier)
    assert _esperar(lambda: janela._command_sidebar_mode == "settings" and janela._command_sidebar_dialog is not None), "as configurações não abriram. " + _onde(janela)
    painel = janela._command_sidebar_dialog
    atual = _guias(painel)[_faixa(painel).currentIndex()]
    assert _esperar(lambda: atual.hasFocus()), f"a guia atual ({_quem(atual)}) não recebeu o foco ao abrir pelo {como}. " + _onde(janela)


def test_so_a_guia_atual_e_parada_de_tab_e_a_parada_acompanha_a_guia_atual(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """T4a-6, o "roving tabindex": numa faixa de abas o Tab para UMA vez, na guia atual, e as setas andam entre as guias. Com seis guias paradas de Tab o usuário gastaria
    seis Tabs para atravessar a faixa."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    painel = _abrir_as_configuracoes(janela)
    faixa = _faixa(painel)
    guias = _guias(painel)
    assert [g.text() for g in guias] == list(GUIAS), f"as guias das configurações mudaram: {[g.text() for g in guias]}"

    def paradas() -> list:
        return [i for i, guia in enumerate(guias) if _parada_de_tab(guia)]

    assert paradas() == [0], f"ao abrir só a guia atual (0) deveria ser parada de Tab; são paradas {paradas()} (políticas: {[_politica(g) for g in guias]})"
    for indice in (3, 5, 1):
        faixa.setCurrentIndex(indice)
        processar_eventos(40)
        assert paradas() == [indice], f"com a guia {indice} atual, só ela deveria ser parada de Tab; são paradas {paradas()}"


def test_as_setas_trocam_de_guia_sem_dar_a_volta(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """T4a-6 (H8). → e ← passam à guia vizinha e a tornam atual (o foco anda junto); nos extremos a tecla é CONSUMIDA: não dá a volta e não vaza para a faixa, que
    rolaria. O Qt já faz isso nas guias, só que sem a regra do extremo e pelo clique."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    painel = _abrir_as_configuracoes(janela)
    faixa = _faixa(painel)
    guias = _guias(painel)
    rolagem = faixa._bar_scroll.horizontalScrollBar()
    guias[0].setFocus(Qt.TabFocusReason)
    processar_eventos(40)
    assert guias[0].hasFocus(), "a primeira guia não recebeu o foco por código. " + _onde(janela)
    passos = [(Qt.Key_Right, 1), (Qt.Key_Right, 2), (Qt.Key_Right, 3), (Qt.Key_Right, 4), (Qt.Key_Right, 5), (Qt.Key_Right, 5),
              (Qt.Key_Left, 4), (Qt.Key_Left, 3), (Qt.Key_Left, 2), (Qt.Key_Left, 1), (Qt.Key_Left, 0), (Qt.Key_Left, 0), (Qt.Key_Right, 1)]
    for tecla, indice in passos:
        antes = (faixa.currentIndex(), rolagem.value())
        _tecla(tecla)
        no_extremo = indice == antes[0]
        assert faixa.currentIndex() == indice and guias[indice].hasFocus(), (
            f"a tecla {'→' if tecla == Qt.Key_Right else '←'} na guia {antes[0]} deveria levar à guia {indice} (atual: {faixa.currentIndex()}, foco: {_quem(_foco())})")
        assert _guia_na_vista(faixa, guias[indice]), f"a guia {indice} recebeu o foco FORA da vista da faixa de guias (rolagem {rolagem.value()}): a faixa tem de acompanhar o foco"
        if no_extremo:
            assert rolagem.value() == antes[1], f"no extremo a tecla vazou e rolou a faixa de guias ({antes[1]} → {rolagem.value()})"


def test_home_e_end_vao_a_primeira_e_a_ultima_guia(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """T4a-6 (H8): o Qt não trata o Home e o End nos botões."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    painel = _abrir_as_configuracoes(janela)
    faixa = _faixa(painel)
    guias = _guias(painel)
    guias[2].click()
    processar_eventos(40)
    guias[2].setFocus(Qt.TabFocusReason)
    processar_eventos(40)
    assert faixa.currentIndex() == 2 and guias[2].hasFocus(), "preparo: a guia 2 deveria ser a atual e ter o foco. " + _onde(janela)
    _tecla(Qt.Key_End)
    assert faixa.currentIndex() == 5 and guias[5].hasFocus(), f"o End deveria levar à última guia (atual: {faixa.currentIndex()}, foco: {_quem(_foco())})"
    _tecla(Qt.Key_Home)
    assert faixa.currentIndex() == 0 and guias[0].hasFocus(), f"o Home deveria levar à primeira guia (atual: {faixa.currentIndex()}, foco: {_quem(_foco())})"


@pytest.mark.parametrize("pagina", [0, 1, 2, 3, 4, 5], ids=["aparencia", "teclado_e_mouse", "gravacao", "mapas", "controles", "execucao"])
def test_a_seta_para_baixo_entra_no_primeiro_campo_da_pagina(pagina, sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """T4a-6: o ↓ na guia leva ao primeiro campo da página dela (o que o Tab também faz)."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    painel = _abrir_as_configuracoes(janela)
    faixa = _faixa(painel)
    guias = _guias(painel)
    faixa.setCurrentIndex(pagina)
    processar_eventos(40)
    guias[pagina].setFocus(Qt.TabFocusReason)
    processar_eventos(40)
    assert guias[pagina].hasFocus(), "preparo: a guia não recebeu o foco. " + _onde(janela)
    _tecla(Qt.Key_Down)
    campos = _campos_da_pagina(painel, pagina)
    primeiro = CAMPOS_DAS_PAGINAS[pagina][0]
    dono = _dono_do_foco(campos, _foco())
    assert dono == primeiro, f"o ↓ na guia {GUIAS[pagina]!r} deveria levar ao primeiro campo ({primeiro}); o foco está em {dono or _quem(_foco())}"


@pytest.mark.parametrize("pagina", [0, 1, 2, 3, 4, 5], ids=["aparencia", "teclado_e_mouse", "gravacao", "mapas", "controles", "execucao"])
def test_o_tab_da_guia_percorre_os_campos_da_pagina_na_ordem_visual_ate_os_botoes_do_rodape(pagina, sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """T4a-7 (H7). A ordem do Tab das Configurações é a da CRIAÇÃO dos widgets, e na página "Aparência" ela não é a que se vê (o acento claro nasce logo depois do
    escuro). O Tab a partir da guia atual percorre os campos da página na ordem em que aparecem e termina nos dois botões do rodapé, na ordem em que aparecem (a
    plataforma a escolhe)."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    painel = _abrir_as_configuracoes(janela)
    faixa = _faixa(painel)
    guias = _guias(painel)
    faixa.setCurrentIndex(pagina)
    processar_eventos(40)
    guias[pagina].setFocus(Qt.TabFocusReason)
    processar_eventos(40)
    assert guias[pagina].hasFocus(), "preparo: a guia não recebeu o foco. " + _onde(janela)
    campos = _campos_da_pagina(painel, pagina)
    rodape = _rodape_em_ordem_visual(janela)
    assert {b.text() for b in rodape} == {SALVAR_CONFIGURACOES, CANCELAR}, "o rodapé das configurações mudou: " + _caminho(rodape)
    candidatos = {**campos, **{b.text(): b for b in rodape}}
    esperado = list(CAMPOS_DAS_PAGINAS[pagina]) + [b.text() for b in rodape]
    visto = _andar(_tab, limite=len(esperado))
    obtido = _nomes(candidatos, visto)
    assert obtido == esperado, f"o Tab a partir da guia {GUIAS[pagina]!r} não seguiu a ordem em que os campos aparecem.\nesperado: {' → '.join(esperado)}\n     veio: {' → '.join(obtido)}"


def test_shift_tab_do_primeiro_campo_volta_para_a_guia_atual(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """T4a-7: o caminho de volta do primeiro campo da página é a guia atual (e não a faixa, nem a guia vizinha)."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    painel = _abrir_as_configuracoes(janela)
    faixa = _faixa(painel)
    guias = _guias(painel)
    faixa.setCurrentIndex(2)
    processar_eventos(40)
    guias[2].setFocus(Qt.TabFocusReason)
    processar_eventos(40)
    assert guias[2].hasFocus(), "preparo: a guia não recebeu o foco. " + _onde(janela)
    _tab()
    campos = _campos_da_pagina(painel, 2)
    assert _dono_do_foco(campos, _foco()) == CAMPOS_DAS_PAGINAS[2][0], "o Tab da guia não foi ao primeiro campo da página. " + _onde(janela)
    _shift_tab()
    assert guias[2].hasFocus(), f"o Shift+Tab do primeiro campo deveria voltar à guia atual; o foco está em {_quem(_foco())}"


def test_o_clique_do_mouse_numa_guia_da_o_foco_a_ela_e_move_a_parada(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """Controle (T4a-6, H8c). Clicar numa guia continua lhe dando o foco (as setas seguem dali), e a parada de Tab passa para ela. O Qt já faz as duas coisas sozinho
    (ao receber o foco, o botão de um grupo exclusivo ganha o bit do Tab e os outros o perdem); a implementação não pode desfazê-las."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    painel = _abrir_as_configuracoes(janela)
    faixa = _faixa(painel)
    guias = _guias(painel)
    _qtest().mouseClick(guias[3], Qt.LeftButton)
    processar_eventos(60)
    assert faixa.currentIndex() == 3, f"o clique na guia 3 não a tornou atual (atual: {faixa.currentIndex()})"
    assert guias[3].hasFocus(), f"o clique na guia 3 não lhe deu o foco (foco em {_quem(_foco())})"
    paradas = [i for i, guia in enumerate(guias) if _parada_de_tab(guia)]
    assert paradas == [3], f"depois do clique só a guia 3 deveria ser parada de Tab; são paradas {paradas}"


@pytest.mark.parametrize("como", ["esc", "x", "imediato", "cancelar", "salvar"], ids=["esc", "x", "imediato", "cancelar", "salvar"])
def test_fechar_as_configuracoes_devolve_o_foco_a_lista(como, sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """T4a-8, os cinco caminhos de fechar (o Esc, o ×, o fechamento imediato do código, o Cancelar e o Salvar configurações). O foco estava DENTRO da barra e, sem a
    devolução, o Qt o põe onde calhar quando ela some."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    tabela = _focar_a_lista(janela)
    painel = _abrir_as_configuracoes(janela)
    _nao_gravar_as_configuracoes(painel, monkeypatch)
    guia = _guias(painel)[0]
    guia.setFocus(Qt.TabFocusReason)
    processar_eventos(40)
    assert guia.hasFocus(), "preparo: o foco deveria estar dentro da barra. " + _onde(janela)
    if como == "esc":
        _tecla(Qt.Key_Escape)
    elif como == "x":
        janela.command_sidebar_close.click()
    elif como == "imediato":
        janela._close_command_sidebar(immediate=True)
    else:
        _botao_do_rodape(janela, CANCELAR if como == "cancelar" else SALVAR_CONFIGURACOES).click()
    assert _esperar_o_fechamento(janela), f"a barra das configurações não fechou pelo caminho {como!r}. " + _onde(janela)
    assert _esperar(lambda: tabela.hasFocus(), 3.0), f"fechar as configurações pelo caminho {como!r} não devolveu o foco à lista. " + _onde(janela)


def test_fechar_as_configuracoes_nao_rouba_o_foco_de_fora_da_barra(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """Controle (T4a-8). A devolução só vale se o foco estava DENTRO da barra que fecha (ou perdido): quem foi para outro lugar e fecha a barra pelo código fica onde
    estava."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    _focar_a_lista(janela)
    _abrir_as_configuracoes(janela)
    de_fora = _botao_da_barra(janela, "Salvar")
    de_fora.setFocus(Qt.TabFocusReason)
    processar_eventos(40)
    assert de_fora.hasFocus(), "preparo: o foco deveria estar num botão da barra do alto. " + _onde(janela)
    janela._close_command_sidebar()
    assert _esperar_o_fechamento(janela), "a barra das configurações não fechou. " + _onde(janela)
    processar_eventos(100)
    assert de_fora.hasFocus(), f"fechar a barra roubou o foco que estava fora dela (agora em {_quem(_foco())})"


# ================================================================================================ E. a barra de comando
@pytest.mark.parametrize("como", ["botao", "insert_b", "shift_enter"], ids=["botao_mais", "insert_b", "shift_enter"])
def test_abrir_a_barra_de_comando_leva_o_foco_ao_primeiro_campo(como, sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """T4a-8. O primeiro campo do formulário é o da ação ("Ação:"). Pelo botão ＋ ADICIONAR COMANDO (a barra de adicionar), pelo Insert e o B (o mesmo, vindo do teclado)
    e pelo Shift+Enter (a barra de editar a linha atual)."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    _focar_a_lista(janela)
    if como == "botao":
        janela.command_table.btn_add.click()
        modo = "add"
    elif como == "insert_b":
        _tecla(Qt.Key_Insert)
        _tecla(Qt.Key_B)
        modo = "add"
    else:
        _tecla(Qt.Key_Return, Qt.ShiftModifier)
        modo = "edit"
    assert _esperar(lambda: janela._command_sidebar_mode == modo and janela._command_sidebar_dialog is not None), f"a barra de comando ({modo}) não abriu pelo caminho {como!r}. " + _onde(janela)
    painel = janela._command_sidebar_dialog
    assert _esperar(lambda: painel.type_combo.hasFocus()), f"a barra de comando abriu pelo caminho {como!r} e o foco não foi para o primeiro campo (Ação). " + _onde(janela)


def test_o_tab_da_barra_de_comando_chega_a_cancelar_e_a_adicionar(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """Controle (T4a-8): do primeiro campo, só com o Tab, o usuário chega aos dois botões do rodapé."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    _focar_a_lista(janela)
    painel = _abrir_a_barra_de_comando(janela)
    cancelar = _botao_do_rodape(janela, CANCELAR)
    adicionar = _botao_do_rodape(janela, ADICIONAR)
    painel.type_combo.setFocus(Qt.TabFocusReason)
    processar_eventos(40)
    assert painel.type_combo.hasFocus(), "preparo: o primeiro campo não recebeu o foco por código. " + _onde(janela)
    alcancou = {"cancelar": False, "adicionar": False}
    atual = _foco()
    passos = []
    for _ in range(LIMITE_DE_TABS):
        _tab()
        novo = _foco()
        passos.append(novo)
        if novo is None or novo is atual:
            break
        atual = novo
        alcancou["cancelar"] = alcancou["cancelar"] or cancelar.hasFocus()
        alcancou["adicionar"] = alcancou["adicionar"] or adicionar.hasFocus()
        if all(alcancou.values()):
            break
    assert all(alcancou.values()), f"o Tab não chegou a todos os botões do rodapé ({alcancou}). Caminho: {_caminho(passos)}"


def test_o_tab_da_barra_de_comando_segue_a_ordem_em_que_os_campos_aparecem(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """Descoberta (fora da ficha do T4a, que só trata as Configurações). O formulário do comando é montado aos pedaços e o Qt ordena o Tab pela ordem em que os widgets
    entram na janela: se essa ordem não for a de cima para baixo, o usuário que preenche o comando só pelo teclado pula de um campo para outro sem lógica. O teste mede
    sem supor: cada parada do Tab até o botão Cancelar não pode estar mais acima que a anterior (com 6 pixels de folga para campos da mesma linha)."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    _focar_a_lista(janela)
    painel = _abrir_a_barra_de_comando(janela)
    cancelar = _botao_do_rodape(janela, CANCELAR)
    painel.type_combo.setFocus(Qt.TabFocusReason)
    processar_eventos(40)
    assert painel.type_combo.hasFocus(), "preparo: o primeiro campo não recebeu o foco por código. " + _onde(janela)
    paradas = [painel.type_combo]
    for _ in range(LIMITE_DE_TABS):
        _tab()
        novo = _foco()
        if novo is None or cancelar.hasFocus() or not painel.isAncestorOf(novo):
            break
        paradas.append(novo)
    alturas = [w.mapTo(painel, QPoint(0, 0)).y() for w in paradas]
    para_cima = [f"{_quem(paradas[i])} (y={alturas[i]}) depois de {_quem(paradas[i - 1])} (y={alturas[i - 1]})" for i in range(1, len(paradas)) if alturas[i] < alturas[i - 1] - 6]
    assert len(paradas) >= 4, "o Tab andou por poucos campos do formulário: " + _caminho(paradas)
    assert not para_cima, "o Tab da barra de comando voltou para cima: " + "; ".join(para_cima) + ". Caminho: " + _caminho(paradas)


@pytest.mark.parametrize("sentido", ["tab", "shift_tab"], ids=["tab", "shift_tab"])
def test_o_tab_sai_do_campo_de_texto_da_barra_de_comando(sentido, sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """Descoberta (fora da ficha, no espírito do T4a-1: nenhuma parada pode prender o teclado; decisão T4a-11, vetável). O campo "Texto:" do tipo "Digitar um texto" é um
    `QTextEdit`, e nele o Tab INSERE um caractere de tabulação em vez de sair: quem preenche a barra só pelo teclado não consegue passar do campo para os botões do
    rodapé (o único jeito seria dar a volta pelo Shift+Tab). A rodada vermelha confirmou: o Tab digita a tabulação (vermelho); o Shift+Tab já sai hoje, porque o campo
    ignora a tecla e o widget de cima move o foco (controle). Com `setTabChangesFocus(True)` o Tab sai também; o preço é que a tabulação deixa de poder ser DIGITADA
    nesse campo (o Ctrl+Tab também não a digita, visto na rodada; pode-se colá-la, e a ação de apertar a tecla Tab cobre o uso comum)."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    _focar_a_lista(janela)
    painel = _abrir_a_barra_de_comando(janela)
    painel.type_combo.setCurrentIndex(painel.type_combo.findData(InputType.TEXT))
    processar_eventos(80)
    campo = painel.text_edit
    campo.setFocus(Qt.TabFocusReason)
    processar_eventos(40)
    assert campo.hasFocus(), "preparo: o campo de texto não recebeu o foco (o tipo 'Digitar um texto' não o mostrou?). " + _onde(janela)
    (_tab if sentido == "tab" else _shift_tab)()
    assert campo.toPlainText() == "", f"o {sentido} INSERIU uma tabulação no texto ({campo.toPlainText()!r}) em vez de sair do campo"
    assert not campo.hasFocus(), f"o {sentido} não tirou o foco do campo de texto (foco em {_quem(_foco())}): o teclado ficou preso nele"


@pytest.mark.parametrize("como", ["esc", "x", "imediato", "cancelar", "adicionar"], ids=["esc", "x", "imediato", "cancelar", "adicionar"])
def test_fechar_a_barra_de_comando_devolve_o_foco_a_lista(como, sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """T4a-8, os cinco caminhos de fechar a barra de comando, o do Adicionar inclusive (o comando entra e a barra fecha pelo mesmo caminho do Cancelar)."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    tabela = _focar_a_lista(janela)
    painel = _abrir_a_barra_de_comando(janela)
    painel.target_combo.setCurrentText("Q")
    painel.type_combo.setFocus(Qt.TabFocusReason)
    processar_eventos(40)
    assert painel.type_combo.hasFocus(), "preparo: o foco deveria estar dentro da barra. " + _onde(janela)
    if como == "esc":
        _tecla(Qt.Key_Escape)
    elif como == "x":
        janela.command_sidebar_close.click()
    elif como == "imediato":
        janela._close_command_sidebar(immediate=True)
    else:
        _botao_do_rodape(janela, CANCELAR if como == "cancelar" else ADICIONAR).click()
    assert _esperar_o_fechamento(janela), f"a barra de comando não fechou pelo caminho {como!r}. " + _onde(janela)
    assert _esperar(lambda: tabela.hasFocus(), 3.0), f"fechar a barra de comando pelo caminho {como!r} não devolveu o foco à lista. " + _onde(janela)


def test_fechar_a_barra_de_comando_nao_rouba_o_foco_de_fora_da_barra(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """Controle (T4a-8): o mesmo da barra das configurações, na barra de comando."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    _focar_a_lista(janela)
    _abrir_a_barra_de_comando(janela)
    de_fora = _botao_da_barra(janela, "Salvar")
    de_fora.setFocus(Qt.TabFocusReason)
    processar_eventos(40)
    assert de_fora.hasFocus(), "preparo: o foco deveria estar num botão da barra do alto. " + _onde(janela)
    janela._close_command_sidebar()
    assert _esperar_o_fechamento(janela), "a barra de comando não fechou. " + _onde(janela)
    processar_eventos(100)
    assert de_fora.hasFocus(), f"fechar a barra roubou o foco que estava fora dela (agora em {_quem(_foco())})"


# ================================================================================================ F. o foco se vê
CASOS_VISUAIS = ["barra_comum", "barra_primario", "barra_perigo", "barra_marcado", "guia", "rodape_padrao", "rodape_comum"]


def _estado_da_barra(janela) -> str:
    """Uma linha por botão da barra do alto (ativo? à vista? onde?), para a mensagem de falha."""
    barra = janela.main_toolbar
    linhas = [f"barra: largura={barra.width()} dica={barra.sizeHint().width()} vista={janela.toolbar_scroll.viewport().width()}"]
    for botao in _botoes_da_barra(janela):
        linhas.append(f"{_quem(botao)}: ativo={botao.isEnabled()} à_vista={botao.isVisible()} x={botao.x()} largura={botao.width()}")
    return "; ".join(linhas)


def _garantir_a_vista(janela, botao) -> None:
    """O `QToolBar` esconde (no menu "»") o botão que não cabe na largura que tem, e nada no programa define essa largura: na rodada vermelha do Actions os botões de
    "Mostrar teclado" e "Mostrar mouse" ficaram escondidos (nos dois sistemas). Para fotografar o botão marcado, alarga a barra o bastante para ele caber."""
    if botao.isVisible():
        return
    barra = janela.main_toolbar
    barra.setFixedWidth(barra.width() + 600)
    processar_eventos(120)
    assert botao.isVisible() and botao.isEnabled(), f"preparo: nem alargando a barra o botão {_quem(botao)} apareceu. " + _estado_da_barra(janela)


def _alvo_visual(janela, caso: str):
    if caso == "barra_comum":
        return _botao_da_barra(janela, "Salvar")
    if caso == "barra_primario":
        return janela.main_toolbar.widgetForAction(janela.btn_run)
    if caso == "barra_perigo":
        return _botao_da_barra(janela, "Parar tudo")
    if caso == "barra_marcado":
        botao = janela.main_toolbar.widgetForAction(janela.btn_toggle_keyboard)
        _garantir_a_vista(janela, botao)
        janela.btn_toggle_keyboard.setChecked(True)
        processar_eventos(40)
        return botao
    painel = _abrir_as_configuracoes(janela)
    if caso == "guia":
        return _guias(painel)[0]
    return _botao_do_rodape(janela, SALVAR_CONFIGURACOES if caso == "rodape_padrao" else CANCELAR)


@pytest.mark.parametrize("caso", CASOS_VISUAIS, ids=CASOS_VISUAIS)
def test_o_foco_do_teclado_muda_a_imagem_do_botao_sem_mudar_o_tamanho(caso, sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """T4a-5 (H9). Duas fotos (`grab`) do MESMO botão, com o foco do teclado e sem ele: têm de diferir (senão o usuário não vê onde o Tab parou), e o tamanho tem de ser o
    mesmo (senão a barra pula a cada Tab). Um caso por tipo de botão que a folha de estilo trata de um jeito (comum, de destaque, de perigo, marcado, a guia das
    Configurações, o botão padrão do rodapé e o comum do rodapé). Que o anel seja BONITO e legível em cada tema é conferência da rodada do Windows."""
    janela = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    alvo = _alvo_visual(janela, caso)
    assert alvo.isEnabled() and alvo.isVisible(), f"preparo: o botão do caso {caso} deveria estar ativo e à vista ({_quem(alvo)})"
    alvo.setFocus(Qt.TabFocusReason)
    processar_eventos(80)
    assert alvo.hasFocus(), f"o botão do caso {caso} não recebeu o foco. " + _onde(janela)
    com = alvo.grab().toImage()
    janela.command_table.table.setFocus(Qt.OtherFocusReason)
    processar_eventos(80)
    assert not alvo.hasFocus() and janela.command_table.table.hasFocus(), "preparo: o foco deveria ter ido para a lista. " + _onde(janela)
    sem = alvo.grab().toImage()
    assert com.size() == sem.size(), f"o foco mudou o TAMANHO do botão do caso {caso} ({com.size()} → {sem.size()}): a faixa pularia a cada Tab"
    assert com != sem, f"o botão do caso {caso} com o foco do teclado é IDÊNTICO ao sem foco: o usuário não vê onde o Tab parou"
