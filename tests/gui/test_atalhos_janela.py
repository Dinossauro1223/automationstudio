"""A lista de atalhos do F1, os balões dos botões e o "Som de confirmação" (25.9, T4b) PONTA A PONTA na janela principal, com o PySide6 REAL.

Ficha: md/FICHA_TECLADO_T4B_25_9.md (decisões T4b-1 a T4b-10). As camadas de baixo provam o que se prova sem o Qt: a regra pura da lista (`tests/unit/test_atalhos_do_teclado.py`),
as regras do módulo da interface com dublês (`tests/unit/test_atalhos_ui_regras.py`), a ligação no código (`tests/static/test_ligacao_atalhos.py`) e a tabela que liga cada atalho
da lista a um teste que o prova (`tests/unit/test_atalhos_provas.py`). ESTA é a camada com o Qt de verdade, e a única que aperta a tecla: do F1 no widget que tem o foco até o
diálogo que abre, o foco que cai nele e o que volta, o balão que o mouse vê em cada botão e o bip que cala. Como os da T3a, T3b e T4a, foi escrita ANTES da implementação e sem
poder rodar o Qt no ambiente de desenvolvimento (roda no Actions): usa só nomes conferidos no código e, se algum teste falhar, a mensagem mostra o estado real (quem tem o foco, a
janela ativa, a barra lateral, a página). NÃO roda com os dublês: cada teste é pulado pela fixture `gui_real`.

O que SÓ estes testes provam: que o F1 sozinho abre a lista "Atalhos do teclado" (filha da janela principal, modal só para ela, com o foco no texto) de onde estiver o foco da
janela (a lista de comandos, um botão da barra do alto, um campo da barra lateral), e que com Ctrl, Shift ou Alt, segurado ou no meio de uma edição pelo teclado ele não abre;
que o F1, o Esc, o Enter (o da letra e o do teclado numérico) e o botão Fechar a fecham e devolvem o foco a quem o tinha; que o Esc do aplicativo (que volta de página e fecha
a barra lateral) CEDE enquanto a lista está aberta; que o balão de cada botão mostra a tecla que de fato o aciona (a do Qt, ou a de controle que o plano de ativação registrou, e
nenhuma quando o gerenciador de teclas globais não existe) e acompanha o texto que muda; que a caixa "Som de confirmação" das Configurações vai ao arquivo e cala o bip; e as
provas que faltavam para os atalhos que a lista promete (↑ ↓ ← →, Delete, Ctrl+A, Ctrl+C e as teclas de gravar e de cancelar a gravação).

Uma MEDIDA, não uma regra: o que o Qt faz com o texto digitado num editor de célula quando o F1 abre a lista (`test_o_f1_com_o_editor_de_celula_aberto...`). O teste só exige
que o texto não se perca (ou foi para a célula, ou continua no editor); o que de fato acontece vai para o registro da entrega e fica fixado num teste de caracterização à parte
(`test_medida_o_f1_no_editor_de_celula...`), que só cai se uma versão nova do Qt mudar isso.

Uma diferença da plataforma de teste: quando o diálogo some, o Windows reativa a janela principal sozinho, e a plataforma "offscreen" do Qt não (sem janela ativa, nenhum widget
tem o foco). Por isso `_fechada` reativa a janela, como o sistema faria; ver o comentário dela.

O que NENHUM teste daqui prova, porque exige o Windows de verdade (está na conferência da rodada, md/ENTREGA_TECLADO_T4B_25_9.md): o som do bip; a aparência da lista nos temas
claro e escuro e em cada escala de tela; o F1 no teclado físico (portáteis em que o F1 pede a tecla Fn; teclados que mandam outra coisa no F1); o foco com um leitor de tela;
e que o monitor global de teclas, que roda fora do Qt, não toma o F1 de ninguém.

Marcador `isolado`: cada teste deste arquivo roda num PROCESSO PRÓPRIO, com tempo limite (ver test_main_window_smoke.py).
"""
import importlib

import pytest

pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QEvent, QItemSelectionModel, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QKeyEvent, QTextDocument  # noqa: E402
from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QLabel, QLineEdit, QPushButton, QTextBrowser  # noqa: E402

from automationstudio import atalhos_do_teclado as ad  # noqa: E402
from automationstudio.core import map_from_json, parse_combo  # noqa: E402
from automationstudio.project import AppSettings, ProjectManager  # noqa: E402
from automationstudio.teclado_edicao import DICA_NAVEGANDO  # noqa: E402
from testsupport.fake_clock import FakeClock  # noqa: E402
from testsupport.gui_helpers import processar_eventos  # noqa: E402

pytestmark = [pytest.mark.gui, pytest.mark.isolado]


def _importar_o_modulo_da_interface():
    """`automationstudio.atalhos_ui`, importado JÁ NA COLETA: a fixture `runtime_log` (automática) troca `_append_runtime_log` só nos módulos que já estão carregados quando ela
    roda, e a conferência `sem_erro_do_teclado` lê o que ela junta; o módulo que nascesse depois, dentro da janela, escreveria no log de verdade. Antes de o módulo existir (a
    rodada vermelha) devolve None, e só a falta DELE é perdoada: um erro dentro dele estoura na coleta."""
    try:
        return importlib.import_module("automationstudio.atalhos_ui")
    except ModuleNotFoundError as erro:
        if erro.name != "automationstudio.atalhos_ui":
            raise
        return None


atalhos_ui = _importar_o_modulo_da_interface()
FALTA_O_MODULO = "falta automationstudio/atalhos_ui.py (T4b: tudo o que é Qt do T4b mora nele)"

_PASTA = "dados_reais"
LINHA = 3                       # a linha do "Click genshin" em que o dono está nos outros testes do teclado
TITULO = "Atalhos do teclado"
NOME_DO_DIALOGO, NOME_DO_TEXTO, NOME_DO_BOTAO = "dialogoDosAtalhos", "textoDosAtalhos", "fecharOsAtalhos"
SALVAR_CONFIGURACOES = "Salvar configurações"
TEXTO_DA_CAIXA_DO_SOM = "Som de confirmação ao editar pelo teclado"
FRASE_DO_TUTORIAL = "F1 mostra os atalhos do teclado"
# As teclas de controle de fábrica (AppSettings.get_control_hotkeys): as que a lista e os balões mostram com o gerenciador de teclas globais disponível.
TECLAS_DE_FABRICA = {"emergency": "F12", "pause": "F9", "resume": "F10", "record_toggle": "F8", "record_cancel": "F11"}


def _qtest():
    """O módulo `QTest`, importado só na hora de usar (nenhum dos dublês o tem; ver test_teclado_janela.py)."""
    from PySide6.QtTest import QTest
    return QTest


# ------------------------------------------------------------------------------------------------ montagem
def _pasta(tmp_path):
    return tmp_path / _PASTA


def _real(legacy_maps, prefixo: str):
    """O mapa real que começa por `prefixo`."""
    return map_from_json(legacy_maps[next(nome for nome in legacy_maps if nome.startswith(prefixo))])


def _ativar(janela) -> None:
    janela.show()
    janela.raise_()
    janela.activateWindow()
    processar_eventos(80)


def _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, prefixo: str = "Click"):
    """A janela com o mapa real que começa por `prefixo` aberto no editor, mostrada e ATIVA (sem janela ativa o Qt não dá foco a ninguém), com os relógios virtuais ligados
    (o do teclado e o do gerenciador de atalhos, o MESMO) e o bip contado, nunca tocado. Devolve (janela, relogio, bips)."""
    bips: list[int] = []
    monkeypatch.setattr(QApplication, "beep", staticmethod(lambda: bips.append(1)))
    mapa = _real(legacy_maps, prefixo)
    ProjectManager(_pasta(tmp_path)).save_map(mapa)
    janela = abrir_janela(pasta=_pasta(tmp_path))
    janela.show()
    processar_eventos(60)
    janela._select_map_by_name(mapa.name)
    processar_eventos(120)
    assert janela._current_map is not None and janela._current_map.name == mapa.name, "o mapa real não abriu no editor"
    assert janela.command_table._automation_map is janela._current_map, "a tabela não mostra o mapa aberto"
    relogio = FakeClock(1000.0)
    janela.teclado._ligacao._relogio = relogio
    janela.hotkey_manager._relogio = relogio
    _ativar(janela)
    return janela, relogio, bips


def _gerenciador(janela, monkeypatch, disponivel: bool) -> None:
    """Faz o gerenciador de teclas globais responder `disponivel` (a resposta de verdade depende de o pynput funcionar na máquina: no Linux do Actions não funciona) e refaz os
    atalhos, que é o que a janela faz ao abrir e a cada mudança de tecla. Com `disponivel` verdadeiro os atalhos de controle ficam registrados de fato no gerenciador."""
    monkeypatch.setattr(type(janela.hotkey_manager), "available", property(lambda self: disponivel))
    janela._register_all_hotkeys()
    processar_eventos(40)


# ------------------------------------------------------------------------------------------------ o que o teste lê da janela
def _foco():
    return QApplication.focusWidget()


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


def _visivel(widget) -> bool:
    """`isVisible()` de um widget que pode já ter sido destruído (o `deleteLater` só roda no laço de eventos): destruído ou ausente = não visível."""
    if widget is None:
        return False
    try:
        return bool(widget.isVisible())
    except RuntimeError:
        return False


def _listas_abertas(janela) -> list:
    return [dialogo for dialogo in janela.findChildren(QDialog, NOME_DO_DIALOGO) if _visivel(dialogo)]


def _dialogo(janela):
    """A lista de atalhos, se está aberta (visível); None se não."""
    abertas = _listas_abertas(janela)
    assert len(abertas) <= 1, f"a lista de atalhos é uma só, e há {len(abertas)} abertas"
    return abertas[0] if abertas else None


def _onde(janela) -> str:
    return (f"foco={_quem(_foco())} janela_ativa={janela.isActiveWindow()} plataforma={QGuiApplication.platformName()!r} "
            f"barra_lateral={janela._command_sidebar_mode!r} página={janela.pages.currentIndex()} lista_aberta={_dialogo(janela) is not None}")


def _rotulo(janela, nome: str):
    rotulo = janela.findChild(QLabel, nome)
    assert rotulo is not None, f"a barra de status não tem o rótulo {nome}"
    return rotulo


def _dica(janela) -> str:
    return _rotulo(janela, "dicaDoTeclado").text()


def _valor(janela) -> str:
    """O valor em edição da barra de status; vazio se o rótulo está escondido (o que o teclado faz ao terminar)."""
    rotulo = _rotulo(janela, "valorDoTeclado")
    return "" if rotulo.isHidden() else rotulo.text()


def _esperar(condicao, limite: float = 5.0) -> bool:
    import time
    fim = time.monotonic() + limite
    while time.monotonic() < fim:
        processar_eventos(20)
        if condicao():
            return True
    return False


def _foco_na_lista(dialogo) -> bool:
    """O foco está dentro da lista (no texto, ou no botão Fechar se alguém passou o Tab)."""
    foco = _foco()
    return foco is not None and (foco is dialogo or dialogo.isAncestorOf(foco))


def _texto_da_lista(dialogo) -> str:
    texto = dialogo.findChild(QTextBrowser, NOME_DO_TEXTO)
    assert texto is not None, f"a lista não tem o leitor de texto {NOME_DO_TEXTO!r}"
    return texto.toPlainText()


def _como_texto(html: str) -> str:
    """O que o Qt mostra como texto simples de um HTML: a conta que a lista faz por dentro, feita aqui por fora, para comparar com o que ela mostra."""
    documento = QTextDocument()
    documento.setHtml(html)
    return documento.toPlainText()


def _balao(janela, nome: str) -> str:
    """O balão (`toolTip`) do botão da barra do alto que a ação `janela.<nome>` tem: o que o mouse vê, não o da ação em si."""
    acao = getattr(janela, nome, None)
    assert acao is not None, f"a janela não tem a ação {nome!r}"
    botao = janela.main_toolbar.widgetForAction(acao)
    assert botao is not None, f"a barra do alto não tem botão para a ação {nome!r}"
    return botao.toolTip()


def _botoes_da_barra(janela) -> list:
    barra = janela.main_toolbar
    achados = []
    for acao in barra.actions():
        if acao.isSeparator():
            continue
        botao = barra.widgetForAction(acao)
        if botao is not None:
            achados.append(botao)
    return achados


def _botao_da_barra(janela, trecho: str):
    achados = [b for b in _botoes_da_barra(janela) if trecho in b.text()]
    assert len(achados) == 1, f"esperava UM botão da barra com {trecho!r} e achei {len(achados)} entre: " + ", ".join(_quem(b) for b in _botoes_da_barra(janela))
    return achados[0]


# ------------------------------------------------------------------------------------------------ o que o teste faz na janela
def _focar(janela, linha: int, coluna: int = 0):
    """Seleciona a linha e dá o foco à tabela com a janela ATIVA, como o usuário que clica nela: `focusChanged` dispara de verdade."""
    tabela = janela.command_table.table
    _ativar(janela)
    tabela.clearFocus()
    tabela.selectRow(linha)
    tabela.setCurrentCell(linha, coluna)
    tabela.setFocus(Qt.OtherFocusReason)
    processar_eventos(40)
    assert (tabela.currentRow(), tabela.currentColumn()) == (linha, coluna), f"a célula ({linha}, {coluna}) não ficou atual: " + _onde(janela)
    assert janela.teclado.quantas_linhas_selecionadas() == 1, f"a linha {linha} não é a única selecionada"
    assert tabela.hasFocus(), "a tabela não ficou com o foco: " + _onde(janela)
    return tabela


def _tecla(tecla, modificadores=Qt.NoModifier) -> None:
    """Aperta e solta `tecla` no widget que tem o FOCO (é para onde a tecla de verdade vai) e deixa o laço de eventos andar."""
    alvo = QApplication.focusWidget()
    assert alvo is not None, "nenhum widget tem o foco para receber a tecla"
    _qtest().keyClick(alvo, tecla, modificadores)
    processar_eventos(0)


def _apertar(janela, tecla, modificadores=Qt.NoModifier, alvo=None) -> None:
    """Aperta e solta `tecla` em `alvo` (a tabela, se não vier). O QtTest manda o modificador antes da tecla."""
    _qtest().keyClick(alvo if alvo is not None else janela.command_table.table, tecla, modificadores)
    processar_eventos(0)


def _repeticao(widget, tecla) -> None:
    """Uma repetição automática de `tecla` (a tecla segurada): o `autorep` do evento é verdadeiro. Vai pelo `sendEvent`, que passa pelos filtros do aplicativo."""
    QApplication.sendEvent(widget, QKeyEvent(QEvent.KeyPress, tecla, Qt.NoModifier, "", True))
    processar_eventos(0)


def _esperar_a_lista(janela):
    """Espera a lista abrir (ela abre sem laço aninhado: já está visível quando o F1 volta, mas o foco e a janela ativa dependem do laço de eventos)."""
    assert _esperar(lambda: _dialogo(janela) is not None, 3.0), "o F1 não abriu a lista de atalhos. " + _onde(janela)
    dialogo = _dialogo(janela)
    processar_eventos(60)
    return dialogo


def _fechada(janela) -> bool:
    """A lista fechou? Se fechou, faz o que o sistema de janelas faz quando um diálogo some: ativa de novo a janela principal. O Windows faz isso sozinho; a plataforma
    "offscreen" do Qt NÃO: a rodada do Actions de 22/12 mostrou, nos 10 testes que conferem o foco depois de fechar, `janela_ativa=False` e `foco=(nenhum)` (sem janela ativa
    nenhum widget tem o foco, e `hasFocus()` é falso para todos). Sem esta reativação o teste mediria a plataforma de teste, e não o aplicativo. O que o aplicativo faz continua
    medido: a reativação só dá o foco ao widget que o APLICATIVO marcou ao fechar a lista (`_devolver_o_foco`), e um widget errado ou nenhum reprova do mesmo jeito. Se o
    Windows de verdade reativa a janela sem ajuda é uma conferência manual da rodada (md/ENTREGA_TECLADO_T4B_25_9.md)."""
    fechou = _esperar(lambda: _dialogo(janela) is None, 3.0)
    if fechou and not janela.isActiveWindow():
        janela.activateWindow()
        processar_eventos(80)
    return fechou


def _abrir_pelo_f1(janela):
    """O F1 apertado onde está o foco, e a lista que abriu (com o foco dentro dela)."""
    _tecla(Qt.Key_F1)
    dialogo = _esperar_a_lista(janela)
    assert _esperar(lambda: _foco_na_lista(dialogo), 3.0), "a lista abriu, mas o foco não foi para ela. " + _onde(janela)
    return dialogo


def _abrir_as_configuracoes(janela):
    janela._open_settings()
    assert _esperar(lambda: janela._command_sidebar_mode == "settings" and janela._command_sidebar_dialog is not None), "as configurações não abriram. " + _onde(janela)
    processar_eventos(450)   # a animação da barra lateral dura 180 ms
    return janela._command_sidebar_dialog


def _esperar_o_fechamento(janela) -> bool:
    return _esperar(lambda: janela._command_sidebar_dialog is None and not janela.command_sidebar.isVisible())


def _botao_do_rodape(janela, texto: str):
    botoes = janela.command_sidebar_footer.findChildren(QPushButton)
    achados = [b for b in botoes if b.text() == texto]
    assert len(achados) == 1, f"o rodapé da barra lateral deveria ter UM botão {texto!r}; achei {len(achados)} entre: " + ", ".join(_quem(b) for b in botoes)
    return achados[0]


def _campo(painel, nome: str):
    campo = getattr(painel, nome, None)
    assert campo is not None, f"as configurações não têm o campo {nome!r}"
    return campo


def _selecionar(janela, *linhas: int) -> None:
    """Deixa selecionadas SÓ as `linhas` (a primeira fica atual), como o usuário que clica e depois Ctrl+clica. A linha atual vai PRIMEIRO: num QTableWidget de seleção
    estendida o `setCurrentCell` limpa a seleção e seleciona só a linha atual (a rodada vermelha do Actions mostrou: pedir as linhas 2 e 3 deixava só a 2)."""
    tabela = janela.command_table.table
    modelo, selecao = tabela.model(), tabela.selectionModel()
    tabela.clearSelection()
    tabela.setCurrentCell(linhas[0], 0)
    for linha in linhas:
        selecao.select(modelo.index(linha, 0), QItemSelectionModel.Select | QItemSelectionModel.Rows)
    processar_eventos(0)
    assert janela.command_table._selected_rows() == sorted(linhas), f"a seleção ficou {janela.command_table._selected_rows()} e não {sorted(linhas)}"


# ================================================================================================ o F1 abre a lista
def test_o_f1_na_lista_abre_os_atalhos_com_o_foco_no_texto_e_nao_mexe_na_lista_de_comandos(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    tabela = _focar(janela, LINHA, coluna=1)
    assert _dica(janela) == DICA_NAVEGANDO and DICA_NAVEGANDO.startswith("F1 atalhos"), "a dica da navegação ensina o F1 primeiro"
    antes = [comando.to_dict() for comando in janela._current_map.commands]
    _tecla(Qt.Key_F1)
    dialogo = _esperar_a_lista(janela)
    assert dialogo.windowTitle() == TITULO, dialogo.windowTitle()
    assert dialogo.parent() is janela, "a lista é filha da janela principal"
    assert dialogo.windowModality() == Qt.WindowModal, "modal só para a janela principal (não para o aplicativo todo)"
    texto = dialogo.findChild(QTextBrowser, NOME_DO_TEXTO)
    assert texto is not None and dialogo.findChild(QPushButton, NOME_DO_BOTAO) is not None, "a lista tem o leitor de texto e o botão Fechar"
    assert _esperar(lambda: _foco_na_lista(dialogo), 3.0), "o foco não foi para a lista. " + _onde(janela)
    assert _foco() is texto, "o foco inicial da lista é o texto (as setas e o PgDn rolam): " + _onde(janela)
    assert not janela.teclado.editando(), "o F1 não abre edição nenhuma"
    assert [comando.to_dict() for comando in janela._current_map.commands] == antes, "o F1 não mexe no mapa"
    assert (tabela.currentRow(), tabela.currentColumn()) == (LINHA, 1) and not bips


def test_a_lista_traz_as_teclas_globais_de_hoje_quando_o_gerenciador_esta_disponivel(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    _gerenciador(janela, monkeypatch, True)
    _focar(janela, LINHA)
    dialogo = _abrir_pelo_f1(janela)
    texto = _texto_da_lista(dialogo)
    assert texto == _como_texto(ad.html_da_lista(ad.secoes(TECLAS_DE_FABRICA))), "a lista mostra o texto do módulo puro com as teclas de controle de fábrica"
    for tecla in TECLAS_DE_FABRICA.values():
        assert tecla in texto, f"a lista devia citar a tecla global {tecla}"
    assert ad.NOTA_SEM_GLOBAIS not in texto


def test_a_lista_diz_que_as_teclas_globais_nao_estao_disponiveis_quando_o_gerenciador_nao_esta(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    _gerenciador(janela, monkeypatch, False)
    _focar(janela, LINHA)
    dialogo = _abrir_pelo_f1(janela)
    texto = _texto_da_lista(dialogo)
    assert texto == _como_texto(ad.html_da_lista(ad.secoes(None))), "sem o gerenciador a lista diz que as teclas globais não estão disponíveis, em vez de prometê-las"
    assert ad.NOTA_SEM_GLOBAIS in texto and "F12" not in texto and "F9" not in texto


@pytest.mark.parametrize("como", ["f1", "esc", "enter", "enter-do-numerico", "botao"], ids=["f1", "esc", "enter", "enter-do-numerico", "botao"])
def test_f1_esc_enter_e_o_botao_fechar_fecham_a_lista_e_devolvem_o_foco_a_lista_de_comandos(como, sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    tabela = _focar(janela, LINHA, coluna=1)
    dialogo = _abrir_pelo_f1(janela)
    if como == "f1":
        _tecla(Qt.Key_F1)
    elif como == "esc":
        _tecla(Qt.Key_Escape)
    elif como == "enter":
        _tecla(Qt.Key_Return)
    elif como == "enter-do-numerico":
        _tecla(Qt.Key_Enter, Qt.KeypadModifier)   # o Qt entrega o Enter do teclado numérico assim
    else:
        botao = dialogo.findChild(QPushButton, NOME_DO_BOTAO)
        assert botao is not None and botao.text() == "Fechar"
        botao.click()
    assert _fechada(janela), f"a lista não fechou pelo caminho {como!r}. " + _onde(janela)
    assert _esperar(lambda: tabela.hasFocus(), 3.0), f"fechar a lista pelo caminho {como!r} não devolveu o foco à lista de comandos. " + _onde(janela)
    assert (tabela.currentRow(), tabela.currentColumn()) == (LINHA, 1), "a célula atual não muda"
    assert janela.pages.currentIndex() == 2, f"o {como!r} era da lista: o aplicativo não voltou de página. " + _onde(janela)
    assert not janela.teclado.editando() and not bips
    assert _esperar(lambda: _dica(janela) == DICA_NAVEGANDO, 3.0), "com o foco de volta na lista a dica da navegação volta: " + _dica(janela)


def test_o_foco_volta_ao_botao_da_barra_que_o_tinha(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    _focar(janela, LINHA)
    botao = _botao_da_barra(janela, "Tutorial")
    botao.setFocus(Qt.TabFocusReason)
    processar_eventos(40)
    assert botao.hasFocus(), "preparo: o foco devia estar no botão da barra. " + _onde(janela)
    _abrir_pelo_f1(janela)
    _tecla(Qt.Key_Escape)
    assert _fechada(janela), _onde(janela)
    assert _esperar(lambda: botao.hasFocus(), 3.0), f"o foco devia voltar ao botão {_quem(botao)} e está em {_quem(_foco())}"


# ------------------------------------------------------------------------------------------------ o que NÃO abre a lista
@pytest.mark.parametrize("modificador", [Qt.ControlModifier, Qt.ShiftModifier, Qt.AltModifier], ids=["ctrl", "shift", "alt"])
def test_f1_com_ctrl_shift_ou_alt_nao_abre_a_lista(modificador, sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    _focar(janela, LINHA)
    _apertar(janela, Qt.Key_F1, modificador)
    processar_eventos(120)
    assert _dialogo(janela) is None, "só o F1 sozinho abre a lista (com modificador é outra combinação, que ninguém usa hoje). " + _onde(janela)
    assert not janela.teclado.editando() and not bips


def test_o_f1_segurado_abre_a_lista_uma_vez_e_a_repeticao_nao_abre_outra_nem_a_fecha(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    tabela = _focar(janela, LINHA)
    _qtest().keyPress(tabela, Qt.Key_F1)   # o aperto de verdade, sem soltar
    processar_eventos(0)
    dialogo = _esperar_a_lista(janela)
    for _ in range(3):   # o sistema repete a tecla para quem tem o foco: agora, a lista
        assert _foco() is not None
        _repeticao(_foco(), Qt.Key_F1)
    _repeticao(tabela, Qt.Key_F1)   # e, por garantia, uma que chegasse ao widget da janela principal
    processar_eventos(120)
    assert _dialogo(janela) is dialogo and len(_listas_abertas(janela)) == 1, "a repetição do F1 segurado não abre outra lista nem fecha a que abriu. " + _onde(janela)
    _qtest().keyRelease(_foco(), Qt.Key_F1)
    processar_eventos(60)
    assert _dialogo(janela) is dialogo, "soltar o F1 também não a fecha"


def test_o_f1_na_captura_de_tecla_e_a_tecla_proposta_e_nao_abre_a_lista(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    _focar(janela, 0)
    _apertar(janela, Qt.Key_Return)
    assert janela.teclado.editando(), "preparo: a captura da tecla devia estar aberta. " + _onde(janela)
    _apertar(janela, Qt.Key_F1)
    processar_eventos(120)
    assert _dialogo(janela) is None, "dentro de uma edição pelo teclado o F1 é uma tecla como as outras. " + _onde(janela)
    assert janela.teclado.editando() and _valor(janela) == "Tecla proposta: F1", f"o F1 devia virar a tecla proposta: dica={_dica(janela)!r} valor={_valor(janela)!r}"
    _apertar(janela, Qt.Key_Escape)
    assert not janela.teclado.editando() and janela._current_map.commands[0].target == "F", "o Esc cancela e nada foi gravado"


# ------------------------------------------------------------------------------------------------ o Esc do aplicativo cede
def test_o_esc_fecha_so_a_lista_e_o_esc_seguinte_volta_a_ser_o_do_aplicativo(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    tabela = _focar(janela, LINHA)
    assert janela.pages.currentIndex() == 2
    _abrir_pelo_f1(janela)
    _tecla(Qt.Key_Escape)
    assert _fechada(janela), "o Esc devia fechar a lista. " + _onde(janela)
    assert janela.pages.currentIndex() == 2, "o Esc era da lista: o do aplicativo (voltar de página) cede enquanto ela está aberta. " + _onde(janela)
    assert _esperar(lambda: tabela.hasFocus(), 3.0), _onde(janela)
    _tecla(Qt.Key_Escape)
    assert janela.pages.currentIndex() != 2, "fechada a lista, o Esc volta a ser o do aplicativo. " + _onde(janela)


def test_o_f1_na_barra_lateral_abre_a_lista_o_esc_a_fecha_sozinho_e_o_foco_volta_ao_campo(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    _focar(janela, LINHA)
    painel = _abrir_as_configuracoes(janela)
    campo = _foco()
    assert campo is not None and painel.isAncestorOf(campo), "preparo: as configurações abrem com o foco dentro delas. " + _onde(janela)
    _abrir_pelo_f1(janela)
    assert janela._command_sidebar_mode == "settings" and janela.command_sidebar.isVisible(), "abrir a lista não fecha a barra lateral. " + _onde(janela)
    _tecla(Qt.Key_Escape)
    assert _fechada(janela), "o Esc devia fechar a lista. " + _onde(janela)
    processar_eventos(300)
    assert janela._command_sidebar_mode == "settings" and janela.command_sidebar.isVisible(), (
        "o primeiro Esc era da lista: a barra lateral das configurações continua aberta. " + _onde(janela))
    assert _esperar(lambda: campo.hasFocus(), 3.0), f"o foco devia voltar ao campo da barra ({_quem(campo)}) e está em {_quem(_foco())}"
    _tecla(Qt.Key_Escape)
    assert _esperar_o_fechamento(janela), "o Esc seguinte devia fechar a barra lateral, como sempre. " + _onde(janela)


def _f1_no_editor_da_celula(janela):
    """Abre o editor da célula (1, 1) pelo F2, digita "xyz" nele e aperta o F1 DENTRO do editor. Devolve (a tabela, o editor, o texto da célula de antes, o texto da célula agora,
    o texto do editor agora, ou None se ele fechou), com a lista já aberta."""
    tabela = _focar(janela, 1, coluna=1)
    original = tabela.item(1, 1).text()
    _apertar(janela, Qt.Key_F2)
    editores = [e for e in tabela.viewport().findChildren(QLineEdit) if e.objectName() != "editorDeTextoEmLinha" and _visivel(e)]
    assert editores, "o editor da célula não abriu. " + _onde(janela)
    editor = editores[0]
    _qtest().keyClicks(editor, "xyz")
    assert editor.text().endswith("xyz")
    _qtest().keyClick(editor, Qt.Key_F1)
    processar_eventos(0)
    _esperar_a_lista(janela)
    return tabela, editor, original, tabela.item(1, 1).text(), (editor.text() if _visivel(editor) else None)


def test_o_f1_com_o_editor_de_celula_aberto_abre_a_lista_e_trata_o_texto_digitado_como_o_clique_fora(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """A MEDIDA da ficha (T4b-1): o editor de uma célula (aberto pelo F2 ou pelo duplo clique) não é uma edição "do teclado" da lista; o F1 nele abre a lista e o Qt tira o
    foco do editor como faz com um clique fora (o delegado grava o texto e fecha o editor). O que o teste EXIGE é só que o texto digitado não se perca: ou está na célula, ou
    continua no editor. O que de fato acontece neste Qt é o que a entrega registra."""
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    tabela, editor, original, na_celula, no_editor = _f1_no_editor_da_celula(janela)
    assert na_celula.endswith("xyz") or (no_editor is not None and no_editor.endswith("xyz")), (
        f"o texto digitado se perdeu: célula={na_celula!r} (era {original!r}) editor={no_editor!r}. " + _onde(janela))
    _tecla(Qt.Key_Escape)
    assert _fechada(janela), _onde(janela)
    assert _esperar(lambda: tabela.hasFocus() or (_visivel(editor) and editor.hasFocus()), 3.0), (
        "fechada a lista, o foco devia estar na lista de comandos ou no editor que ficou aberto. " + _onde(janela))


def test_medida_o_f1_no_editor_de_celula_grava_o_texto_na_celula_e_fecha_o_editor(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """A MEDIDA, fixada (teste de caracterização, T4b-1): o que o Qt faz com o editor de célula quando o F1 abre a lista. O delegado do Qt trata a perda de foco como o clique
    fora (`commitData` e `closeEditor`): o texto digitado vai para a célula e o editor fecha. É o Qt que decide, não o aplicativo: se uma versão nova do Qt mudar isso, este teste
    cai com os dois valores na mensagem, e o que se atualiza é o REGISTRO da entrega (md/ENTREGA_TECLADO_T4B_25_9.md), não o aplicativo. O teste de cima, que é a regra, segue
    exigindo só que o texto digitado não se perca."""
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    _tabela, _editor, original, na_celula, no_editor = _f1_no_editor_da_celula(janela)
    assert na_celula.endswith("xyz") and no_editor is None, (
        f"A MEDIDA MUDOU: célula={na_celula!r} (era {original!r}), editor={no_editor!r} (None = fechou). Atualize o registro da entrega. " + _onde(janela))


def test_a_lista_e_uma_so_e_a_proxima_abertura_traz_as_teclas_que_mudaram(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    assert atalhos_ui is not None, FALTA_O_MODULO
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    _gerenciador(janela, monkeypatch, True)
    tabela = _focar(janela, LINHA)
    primeira = _abrir_pelo_f1(janela)
    assert atalhos_ui.abrir_a_lista(janela) is primeira, "pedir a lista com ela aberta só a traz para a frente"
    assert len(_listas_abertas(janela)) == 1 and atalhos_ui.lista_aberta(janela) is True
    assert "F12" in _texto_da_lista(primeira)
    _tecla(Qt.Key_Escape)
    assert _fechada(janela) and atalhos_ui.lista_aberta(janela) is False
    janela.settings.set_control_hotkeys({**TECLAS_DE_FABRICA, "emergency": "F7"})
    janela._register_all_hotkeys()
    processar_eventos(40)
    assert _esperar(lambda: tabela.hasFocus(), 3.0), _onde(janela)
    segunda = _abrir_pelo_f1(janela)
    assert segunda is not primeira, "cada abertura monta a lista de novo"
    texto = _texto_da_lista(segunda)
    assert "F7" in texto and "F12" not in texto, "a segunda abertura mostra a tecla de parar tudo de agora, não a de antes"


# ================================================================================================ os balões dos botões
def test_os_botoes_com_atalho_do_qt_mostram_a_tecla_no_balao_e_o_texto_novo_do_desfazer_leva_o_balao_junto(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    for nome, tecla in (("act_undo", "Ctrl+Z"), ("act_redo", "Ctrl+Y"), ("btn_settings", "Ctrl+,")):
        acao = getattr(janela, nome)
        assert acao.shortcut().toString() == tecla, f"preparo: {nome} devia ter o atalho {tecla}"
        assert _balao(janela, nome) == f"{acao.text()} ({tecla})", f"o balão de {nome} devia dizer a tecla. " + repr(_balao(janela, nome))
    _focar(janela, 0)
    _apertar(janela, Qt.Key_Return)
    _apertar(janela, Qt.Key_G)
    _apertar(janela, Qt.Key_G)
    assert janela.act_undo.text() == "↶ Desfazer: Editar tecla", "preparo: a edição pelo teclado entrou no histórico"
    assert _balao(janela, "act_undo") == "↶ Desfazer: Editar tecla (Ctrl+Z)", "o texto do desfazer mudou e o balão o acompanhou: " + repr(_balao(janela, "act_undo"))


def test_os_botoes_de_controle_mostram_a_tecla_que_o_plano_registrou(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    _gerenciador(janela, monkeypatch, True)
    for nome, chave in (("btn_record", "record_toggle"), ("btn_cancel_record", "record_cancel"), ("btn_emergency", "emergency")):
        assert _balao(janela, nome) == f"{getattr(janela, nome).text()} ({TECLAS_DE_FABRICA[chave]})", f"{nome}: " + repr(_balao(janela, nome))
    janela.btn_record.setText("✓ Finalizar gravação")   # o que o botão de gravar faz ao começar a gravar
    assert _balao(janela, "btn_record") == "✓ Finalizar gravação (F8)", "o texto de gravar alterna e o balão o acompanha: " + repr(_balao(janela, "btn_record"))


def test_sem_o_gerenciador_de_teclas_globais_os_botoes_de_controle_ficam_sem_tecla_no_balao(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    _gerenciador(janela, monkeypatch, True)
    assert "(F8)" in _balao(janela, "btn_record"), "preparo: com o gerenciador o balão tem a tecla"
    _gerenciador(janela, monkeypatch, False)
    for nome in ("btn_record", "btn_cancel_record", "btn_emergency"):
        assert _balao(janela, nome) == getattr(janela, nome).text(), f"sem o gerenciador nenhuma tecla global dispara: o balão de {nome} fica sem tecla. " + repr(_balao(janela, nome))
    assert _balao(janela, "act_undo").endswith("(Ctrl+Z)"), "as teclas do Qt não dependem do gerenciador"


def test_mudar_a_tecla_de_controle_nas_configuracoes_troca_o_balao(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    _gerenciador(janela, monkeypatch, True)
    painel = _abrir_as_configuracoes(janela)
    _campo(painel, "emergency").setText("F7")
    painel.apply()
    processar_eventos(40)
    assert _balao(janela, "btn_emergency") == f"{janela.btn_emergency.text()} (F7)", "a tecla nova vale já: " + repr(_balao(janela, "btn_emergency"))
    assert _balao(janela, "btn_record").endswith("(F8)"), "as outras não mudam"


def test_o_botao_do_tutorial_avisa_onde_ficam_os_atalhos(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    assert "Tutorial" in janela.btn_tutorial.text()
    assert _balao(janela, "btn_tutorial") == f"{janela.btn_tutorial.text()} ({FRASE_DO_TUTORIAL})", repr(_balao(janela, "btn_tutorial"))


# ================================================================================================ o som de confirmação
def test_a_caixa_do_som_vem_ligada_e_reflete_o_valor_guardado(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    _focar(janela, LINHA)
    painel = _abrir_as_configuracoes(janela)
    caixa = _campo(painel, "confirm_sound")
    assert isinstance(caixa, QCheckBox) and caixa.text() == TEXTO_DA_CAIXA_DO_SOM, _quem(caixa)
    assert caixa.isChecked(), "de fábrica o som de confirmação está ligado"
    janela._close_command_sidebar(immediate=True)
    assert _esperar_o_fechamento(janela), _onde(janela)
    janela.visual_settings["confirm_sound"] = False
    painel = _abrir_as_configuracoes(janela)
    assert not _campo(painel, "confirm_sound").isChecked(), "a caixa mostra o valor guardado"


def test_salvar_as_configuracoes_grava_o_som_na_janela_e_no_arquivo_e_o_bip_obedece(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, relogio, bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    _focar(janela, 0)
    _apertar(janela, Qt.Key_Return)
    _apertar(janela, Qt.Key_G)
    assert len(bips) == 1, "preparo: com o som ligado (de fábrica) a proposta apita. " + _onde(janela)
    _apertar(janela, Qt.Key_Escape)
    relogio.advance(1.0)
    painel = _abrir_as_configuracoes(janela)
    _campo(painel, "confirm_sound").setChecked(False)
    _botao_do_rodape(janela, SALVAR_CONFIGURACOES).click()
    assert _esperar_o_fechamento(janela), "as configurações não fecharam ao salvar. " + _onde(janela)
    assert janela.visual_settings.get("confirm_sound") is False, "a janela guarda a opção que foi salva"
    assert AppSettings(_pasta(tmp_path)).get_visual_settings().get("confirm_sound") is False, "e o arquivo de configurações também (lido por outro objeto)"
    _focar(janela, 0)
    _apertar(janela, Qt.Key_Return)
    _apertar(janela, Qt.Key_G)
    assert _valor(janela) == "Tecla proposta: G", f"preparo: a proposta devia estar aberta. dica={_dica(janela)!r} valor={_valor(janela)!r}"
    assert len(bips) == 1, "com o som desligado a proposta não apita de novo"
    _apertar(janela, Qt.Key_Escape)


# ================================================================================================ as provas que faltavam para a lista
def test_as_quatro_setas_mudam_de_comando_e_de_celula(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    tabela = _focar(janela, LINHA, coluna=2)
    _apertar(janela, Qt.Key_Up)
    assert (tabela.currentRow(), tabela.currentColumn()) == (LINHA - 1, 2), "↑ muda de comando"
    _apertar(janela, Qt.Key_Down)
    assert (tabela.currentRow(), tabela.currentColumn()) == (LINHA, 2), "↓ muda de comando"
    _apertar(janela, Qt.Key_Right)
    assert (tabela.currentRow(), tabela.currentColumn()) == (LINHA, 3), "→ muda de célula"
    _apertar(janela, Qt.Key_Left)
    _apertar(janela, Qt.Key_Left)
    assert (tabela.currentRow(), tabela.currentColumn()) == (LINHA, 1), "← muda de célula"
    assert not janela.teclado.editando() and janela.teclado.quantas_linhas_selecionadas() == 1


def test_delete_exclui_os_comandos_selecionados_e_o_ctrl_z_os_traz_de_volta(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    mapa = janela._current_map
    mapa.confirm_delete_commands = False   # a pergunta de confirmação é um `QMessageBox.exec()`, que o isolamento dos testes proíbe
    tabela = _focar(janela, 2)
    _selecionar(janela, 2, 3)
    antes = [comando.id for comando in mapa.commands]
    _apertar(janela, Qt.Key_Delete)
    processar_eventos(60)
    assert [comando.id for comando in mapa.commands] == [i for i in antes if i not in (antes[2], antes[3])], "o Delete exclui exatamente os comandos selecionados"
    assert tabela.rowCount() == len(antes) - 2, "a tabela também"
    assert janela.act_undo.text() == "↶ Desfazer: Excluir comandos"
    janela.act_undo.trigger()
    processar_eventos(60)
    assert [comando.id for comando in janela._current_map.commands] == antes, "o Ctrl+Z traz de volta o que o Delete excluiu"


def test_ctrl_a_seleciona_todos_os_comandos(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    _focar(janela, 1)
    total = len(janela._current_map.commands)
    assert total > 2 and janela.command_table._selected_rows() == [1]
    _apertar(janela, Qt.Key_A, Qt.ControlModifier)
    assert janela.command_table._selected_rows() == list(range(total)), f"o Ctrl+A devia selecionar os {total} comandos"


def test_ctrl_c_copia_os_comandos_selecionados_sem_mexer_no_mapa(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    mapa = janela._current_map
    _focar(janela, 1)
    _selecionar(janela, 1, 2)
    antes = [comando.to_dict() for comando in mapa.commands]
    ids = [mapa.commands[1].id, mapa.commands[2].id]
    janela.command_table._clipboard_commands = []
    _apertar(janela, Qt.Key_C, Qt.ControlModifier)
    copiados = janela.command_table._clipboard_commands
    assert [comando.id for comando in copiados] == ids, "o Ctrl+C copia os comandos selecionados"
    assert copiados[0].start == 0.0, "e os põe no instante zero (a cola os leva para onde for colada)"
    assert [comando.to_dict() for comando in mapa.commands] == antes, "copiar não mexe no mapa"
    assert QApplication.clipboard().text().startswith("["), "o texto da área de transferência é a lista dos comandos"


def test_as_teclas_de_gravacao_chegam_ao_comando_de_gravar_e_ao_de_cancelar(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    chamadas: list[str] = []
    monkeypatch.setattr(janela, "_toggle_recording", lambda: chamadas.append("gravar"))
    monkeypatch.setattr(janela, "_cancel_recording", lambda: chamadas.append("cancelar"))
    janela._on_hotkey_triggered("record:toggle")
    janela._on_hotkey_triggered("record:cancel")
    assert chamadas == ["gravar", "cancelar"], "a ação de cada tecla de gravação chega ao comando certo da janela"
    chamadas.clear()
    _gerenciador(janela, monkeypatch, True)   # agora pelo caminho de ponta a ponta: o callback que o gerenciador chama ao apertar a tecla
    janela.hotkey_manager._bindings[parse_combo("F8")][1]()
    processar_eventos(60)
    janela.hotkey_manager._bindings[parse_combo("F11")][1]()
    processar_eventos(60)
    assert chamadas == ["gravar", "cancelar"], "F8 inicia e finaliza a gravação e F11 a cancela, pelo gerenciador de atalhos de verdade"


# ================================================================================================ controle da barra
def test_a_barra_do_alto_tem_um_botao_para_cada_acao_que_ganha_tecla_no_balao(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """Controle: as sete ações que ganham tecla no balão estão na barra do alto, cada uma com um botão (o balão é do botão, que o mouse vê), e a de parar tudo tem um nome."""
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch)
    for nome in ("act_undo", "act_redo", "btn_settings", "btn_record", "btn_cancel_record", "btn_emergency", "btn_tutorial"):
        acao = getattr(janela, nome, None)
        assert acao is not None, f"a janela não guarda a ação {nome!r}"
        assert janela.main_toolbar.widgetForAction(acao) is not None, f"a barra do alto não tem botão para {nome!r}"
