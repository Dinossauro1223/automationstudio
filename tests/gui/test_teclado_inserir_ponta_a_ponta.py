"""O Insert do teclado (25.9, T3b) PONTA A PONTA na janela principal, com o PySide6 REAL: da tecla apertada na tabela até o comando novo no mapa, no arquivo e
no histórico (ou até o cancelamento, que não deixa nada), mais o `Ctrl+,` das configurações e as emendas A8 (desfazer, refazer, salvar e trocar de mapa no
meio da criação) e A9 (os tempos globais).

Ficha: md/FICHA_TECLADO_T3B_25_9.md (decisões T3b-1 a T3b-14, emendas A1 a A9). `test_teclado_inserir_janela.py` chama os cinco métodos da porta direto na janela e
`tests/unit/test_teclado_ligacao.py` passa as teclas pela ligação com uma porta falsa. Estes são os PRIMEIROS a apertar a tecla de verdade: `QTest.keyClick` na
tabela, pelo filtro de teclas, a ligação, o seletor de tipo e a janela, até o arquivo. Como os da T3a, foram escritos sem poder rodar o Qt no ambiente de
desenvolvimento (rodam no Actions): usam só nomes conferidos no código e, se algum falhar, a mensagem mostra o estado real (dica, valor, mensagem, página,
foco). NÃO rodam com os dublês: cada teste é pulado pela fixture `gui_real`.

O que SÓ estes testes provam: que o Insert, o seletor e a letra do tipo funcionam com a tabela de verdade em foco (e que o seletor aberto segura as setas, o Enter e
o Tab, que mudariam a linha atual); que cada um dos quatro tipos cria UM comando no lugar certo, com arquivo e UM passo "Adicionar comando" no histórico; que o Esc, a
mudança de seleção, o clique REAL do mouse e a perda do foco cancelam sem deixar nada (mapa, tabela, arquivo e histórico como estavam), e que o clique deixa
selecionada a linha clicada e não a vizinha; que o `B` abre a barra lateral no lugar do botão ＋; que o `Ctrl+,` abre as configurações; que o ▶ no meio da criação
não executa o provisório; que o comando novo do teclado e o da barra lateral, na janela de verdade, saem iguais (inclusive o início) com os padrões do núcleo
trocados; e que o Ctrl+Z, o Ctrl+Y, o salvar, a edição na linha do tempo e a troca de mapa no meio da criação a CANCELAM em vez de levar o provisório para o
histórico, o arquivo ou o outro mapa, e que o Ctrl+V e o Ctrl+X, com a criação no ar, são retidos (e agem como sempre sem ela) (A8). Três testes são da A8c, que o T4b
corrigiu (md/FICHA_TECLADO_T4B_25_9.md, T4b-8; até o T3b ela era um limite conhecido, descrito por um teste `test_limite_conhecido_*`): o toque do Ctrl sozinho que
antecede a letra de uma combinação não fica como proposta da tecla CTRL na captura (na criação, onde a letra é retida, e na edição da tecla de um comando que já
existe, onde o Ctrl+C vai à tabela), e o Ctrl apertado duas vezes sem letra no meio continua sendo a tecla do comando.

O que NENHUM teste daqui prova, porque exige o Windows de verdade (está na conferência da rodada, md/ENTREGA_TECLADO_T3B_25_9.md): o som do bip; a aparência da linha
provisória e da marca; a sensação de criar vários comandos em sequência; se abrir a barra lateral ou as configurações tira o foco da lista (os testes aceitam os
dois resultados e só exigem que não sobre comando nenhum); o `Ctrl+,` com a vírgula principal de um teclado ABNT2; as letras T, M, E, A e B em layouts que não são
latinos; e as combinações com AltGr no meio da criação.

Marcador `isolado`: cada teste deste arquivo roda num PROCESSO PRÓPRIO, com tempo limite (ver test_main_window_smoke.py).
"""
import pytest

pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QFrame, QLabel, QLineEdit, QListWidget  # noqa: E402

from automationstudio import core  # noqa: E402
from automationstudio.command_editor import programas_conhecidos  # noqa: E402
from automationstudio.core import AutomationMap, Command, InputType, calculate_text_duration, map_from_json  # noqa: E402
from automationstudio.project import ProjectManager  # noqa: E402
from automationstudio.teclado_aplicar import nome_do_processo  # noqa: E402
from automationstudio.teclado_edicao import DICA_NAVEGANDO, DICA_TEXTO_VAZIO, Estado, dica_do_estado  # noqa: E402
from automationstudio.teclado_ligacao import MENSAGEM_DA_BARRA, MENSAGEM_DO_CANCELAMENTO, ROTULO_DO_NOVO  # noqa: E402
from automationstudio.teclado_novo import ERRO_DA_TECLA, frase_do_seletor  # noqa: E402
from testsupport.fake_clock import FakeClock  # noqa: E402
from testsupport.gui_helpers import processar_eventos  # noqa: E402
from testsupport.helpers import events_of, join_engine  # noqa: E402

pytestmark = [pytest.mark.gui, pytest.mark.isolado]

K, B, T, A = InputType.KEY, InputType.MOUSE_BUTTON, InputType.TEXT, InputType.APP_OPEN
_PASTA = "dados_reais"
LINHA = 3                      # a linha em que o dono está no "Click genshin": o comando novo entra DEPOIS dela, no índice 4
NOVA = LINHA + 1               # o índice do comando novo
NUMERO = LINHA + 2             # e o número dele na coluna "#": é o "#5" que o seletor diz e que a frase "criado" repete
PROGRAMA_PADRAO = programas_conhecidos()[0][1]   # o que o comando novo de aplicativo traz
OUTRO_PROGRAMA = programas_conhecidos()[1][1]    # outro da lista: o caso em que o dono ESCOLHE um programa
assert OUTRO_PROGRAMA != PROGRAMA_PADRAO
DESFAZER_DO_NOVO = f"↶ Desfazer: {ROTULO_DO_NOVO}"
REFAZER_DO_NOVO = f"↷ Refazer: {ROTULO_DO_NOVO}"


def _qtest():
    """O módulo `QTest`, importado só na hora de usar (nenhum dos dublês o tem; ver test_teclado_janela.py)."""
    from PySide6.QtTest import QTest
    return QTest


# ------------------------------------------------------------------------------------------------ montagem
def _pasta(tmp_path):
    return tmp_path / _PASTA


def _abrir_mapa(abrir_janela, mapa, tmp_path, *outros):
    """A janela principal, mostrada, com `mapa` (e os `outros`, se vierem) gravados na pasta de dados e o primeiro aberto no editor."""
    gerente = ProjectManager(_pasta(tmp_path))
    for gravar in (mapa, *outros):
        gerente.save_map(gravar)
    janela = abrir_janela(pasta=_pasta(tmp_path))
    janela.show()
    processar_eventos(60)
    janela._select_map_by_name(mapa.name)
    processar_eventos(120)
    assert janela._current_map is not None and janela._current_map.name == mapa.name, "o mapa não abriu no editor"
    assert janela.command_table._automation_map is janela._current_map, "a tabela não mostra o mapa aberto"
    return janela


def _real(legacy_maps, prefixo: str) -> AutomationMap:
    """O mapa real que começa por `prefixo` (o "Exemplo — Primeira automação" tem travessão: procura pelo começo)."""
    return map_from_json(legacy_maps[next(nome for nome in legacy_maps if nome.startswith(prefixo))])


def _equipar(janela, monkeypatch):
    """Liga os relógios virtuais (o do teclado e o do gerenciador de atalhos, o MESMO) e conta o bip em vez de tocá-lo. Devolve (relogio, bips)."""
    bips: list[int] = []
    monkeypatch.setattr(QApplication, "beep", staticmethod(lambda: bips.append(1)))   # nunca toca de verdade
    relogio = FakeClock(1000.0)
    janela.teclado._ligacao._relogio = relogio
    janela.hotkey_manager._relogio = relogio
    return relogio, bips


def _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, prefixo: str, *outros: str):
    """A janela com o mapa real de `prefixo` aberto (e os de `outros` gravados ao lado), os relógios virtuais e o bip contado. Devolve (janela, relogio, bips)."""
    janela = _abrir_mapa(abrir_janela, _real(legacy_maps, prefixo), tmp_path, *[_real(legacy_maps, p) for p in outros])
    relogio, bips = _equipar(janela, monkeypatch)
    return janela, relogio, bips


# ------------------------------------------------------------------------------------------------ o que o teste lê da janela
def _visivel(widget) -> bool:
    """`isVisible()` de um widget que pode já ter sido destruído (o `deleteLater` só roda no laço de eventos): destruído ou ausente = não visível."""
    if widget is None:
        return False
    try:
        return bool(widget.isVisible())
    except RuntimeError:
        return False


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


def _mensagem(janela) -> str:
    return janela.status_bar.currentMessage()


def _moldura(janela):
    return janela.command_table.table.viewport().findChild(QFrame, "marcaDeEdicao")


def _editor_de_texto(janela):
    """O editor de texto em linha, se está aberto (visível); None se não."""
    for editor in janela.command_table.table.viewport().findChildren(QLineEdit, "editorDeTextoEmLinha"):
        if _visivel(editor):
            return editor
    return None


def _janela_do_programa(janela):
    return janela.findChild(QDialog, "seletorDePrograma")


def _estado(janela) -> str:
    """Uma linha com o que o teclado mostra agora: vai na mensagem das conferências que falham."""
    try:
        return (f"editando={janela.teclado.editando()} dica={_dica(janela)!r} valor={_valor(janela)!r} mensagem={_mensagem(janela)!r} "
                f"página={janela.pages.currentIndex()} comandos={len(janela._current_map.commands) if janela._current_map else None}")
    except AssertionError as erro:
        return f"(sem rótulos do teclado: {erro})"


def _diagnostico_de_foco(janela) -> str:
    return (f"plataforma={QGuiApplication.platformName()!r} janela_ativa={janela.isActiveWindow()} "
            f"janela_ativa_do_app={QApplication.activeWindow()!r} widget_com_foco={QApplication.focusWidget()!r}")


def _esperar(condicao, limite: float = 5.0) -> bool:
    import time
    fim = time.monotonic() + limite
    while time.monotonic() < fim:
        processar_eventos(20)
        if condicao():
            return True
    return False


def _foto(mapa) -> list[dict]:
    return [comando.to_dict() for comando in mapa.commands]


def _sem_id(comando: dict) -> dict:
    return {campo: valor for campo, valor in comando.items() if campo != "id"}


def _gravado(tmp_path, nome: str):
    """O mapa como está no ARQUIVO, lido por um gerenciador novo."""
    gerente = ProjectManager(_pasta(tmp_path))
    gerente.load_all()
    return gerente.maps[nome]


def _tudo(janela, tmp_path) -> dict:
    """Tudo o que um comando novo CANCELADO não pode mexer, de uma vez: o mapa vivo, as linhas da tabela, o ARQUIVO e o histórico (os dois rótulos e as pilhas)."""
    mapa = janela._current_map
    return {"mapa": _foto(mapa), "linhas": janela.command_table.table.rowCount(), "arquivo": _foto(_gravado(tmp_path, mapa.name)),
            "desfazer": janela.act_undo.text(), "refazer": janela.act_redo.text(), "pilhas": janela.history.depth(mapa)}


def _ids_selecionados(janela) -> list[str]:
    return [janela._current_map.commands[linha].id for linha in janela.command_table._selected_rows()]


def _espiar(janela) -> list[str]:
    """Os `map_changed` que a tabela emite daqui em diante (cada um é um "o mapa mudou" para o arquivo e o histórico)."""
    emissoes: list[str] = []
    janela.command_table.map_changed.connect(lambda rotulo: emissoes.append(rotulo))
    return emissoes


# ------------------------------------------------------------------------------------------------ o que o teste faz na janela
def _focar(janela, linha: int, coluna: int = 0):
    """Seleciona a linha e dá o foco à tabela com a janela ATIVA, como o usuário que clica nela: `focusChanged` dispara de verdade."""
    tabela = janela.command_table.table
    janela.show()
    janela.raise_()
    janela.activateWindow()
    processar_eventos(80)
    tabela.clearFocus()
    tabela.selectRow(linha)
    tabela.setCurrentCell(linha, coluna)
    tabela.setFocus(Qt.OtherFocusReason)
    processar_eventos(40)
    assert tabela.currentRow() == linha, f"a linha {linha} não ficou atual (atual={tabela.currentRow()})"
    assert janela.teclado.quantas_linhas_selecionadas() == 1, f"a linha {linha} não é a única selecionada"
    assert tabela.hasFocus(), "a tabela não ficou com o foco: " + _diagnostico_de_foco(janela)
    return tabela


def _sem_posicao_escolhida(janela):
    """A tabela com o foco e NENHUMA posição escolhida (sem seleção, sem linha atual e sem âncora): o `indice_de_insercao()` dá -1."""
    tabela = _focar(janela, 0)
    tabela.clearSelection()
    tabela.setCurrentCell(-1, -1)
    janela.command_table._selection_anchor_row = None
    processar_eventos(0)
    assert janela.teclado.quantas_linhas_selecionadas() == 0 and janela.command_table.indice_de_insercao() == -1, _estado(janela)
    assert tabela.hasFocus(), "a tabela perdeu o foco: " + _diagnostico_de_foco(janela)
    return tabela


def _focar_a_tabela_vazia(janela):
    """A tabela de um mapa SEM comandos, com o foco e a janela ativa (não há linha para selecionar)."""
    tabela = janela.command_table.table
    janela.show()
    janela.raise_()
    janela.activateWindow()
    processar_eventos(80)
    tabela.clearFocus()
    tabela.setFocus(Qt.OtherFocusReason)
    processar_eventos(40)
    assert tabela.rowCount() == 0 and tabela.hasFocus(), "a tabela vazia não ficou com o foco: " + _diagnostico_de_foco(janela)
    return tabela


def _tirar_o_foco(janela):
    """Leva o foco para um campo de texto QUALQUER de fora da tabela (o usuário que clica noutro lugar da janela)."""
    outro = QLineEdit(janela)
    outro.setObjectName("focoDeTeste")
    outro.move(0, 0)
    outro.show()
    outro.setFocus(Qt.OtherFocusReason)
    processar_eventos(40)
    assert outro.hasFocus(), "o campo de teste não ficou com o foco: " + _diagnostico_de_foco(janela)
    return outro


def _apertar(janela, tecla, modificadores=Qt.NoModifier, alvo=None):
    """Aperta e solta `tecla` (um `Qt.Key_*`) em `alvo` (a tabela, se não vier). O QtTest manda o modificador antes da tecla."""
    _qtest().keyClick(alvo if alvo is not None else janela.command_table.table, tecla, modificadores)
    processar_eventos(0)


def _clicar_na_linha(janela, linha: int, coluna: int = 0) -> None:
    """Um clique ESQUERDO de verdade (aperta e solta: `QTest.mouseClick`) no meio da célula, no viewport da tabela. É o caminho do filtro do mouse da tabela, que
    seleciona a linha ao SOLTAR o botão."""
    grade = janela.command_table.table
    x = grade.columnViewportPosition(coluna) + grade.columnWidth(coluna) // 2
    y = grade.rowViewportPosition(linha) + grade.rowHeight(linha) // 2
    _qtest().mouseClick(grade.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(x, y))
    processar_eventos(0)


def _abrir_o_seletor(janela) -> None:
    _apertar(janela, Qt.Key_Insert)
    assert janela.teclado.editando() and _dica(janela).startswith("Comando novo (será o #"), "o seletor não abriu. " + _estado(janela)


def _criar_tecla(janela, tecla) -> None:
    """Insert, T e a tecla duas vezes: o caminho mais curto até um comando novo de tecla."""
    _apertar(janela, Qt.Key_Insert)
    _apertar(janela, Qt.Key_T)
    _apertar(janela, tecla)
    _apertar(janela, tecla)


def _escolher_o_programa(janela, executavel: str):
    """Com a janela do programa aberta, escolhe `executavel` na lista e aperta Enter. Devolve a janela (já fechada)."""
    dialogo = _janela_do_programa(janela)
    assert dialogo is not None and _visivel(dialogo), "a janela do programa não abriu. " + _estado(janela)
    lista = dialogo.findChild(QListWidget, "listaDeProgramas")
    assert lista is not None
    lista.setCurrentRow(next(i for i in range(lista.count()) if lista.item(i).data(Qt.UserRole) == executavel))
    _qtest().keyClick(lista, Qt.Key_Return)
    processar_eventos(40)
    assert not _visivel(dialogo), "o Enter fecha a janela do programa"
    return dialogo


def _conferir_criado(janela, tmp_path, antes: list[dict], tipo, mensagem: str, indice: int = NOVA):
    """O que TODO comando novo confirmado tem em comum. `antes` é a `_foto` do mapa antes da criação. Devolve o comando novo."""
    mapa = janela._current_map
    assert not janela.teclado.editando(), "a edição não acabou. " + _estado(janela)
    assert len(mapa.commands) == len(antes) + 1, "o mapa devia ter UM comando a mais. " + _estado(janela)
    novo = mapa.commands[indice]
    assert novo.type == tipo and novo.enabled is True, f"o comando novo é {novo.type} (enabled={novo.enabled}) e devia ser {tipo} ativado"
    assert _foto(mapa)[:indice] == antes[:indice] and _foto(mapa)[indice + 1:] == antes[indice:], "os outros comandos continuam como estavam, cada um no seu lugar"
    assert novo.start == pytest.approx(mapa.commands[indice - 1].effective_end if indice else 0.0), "começa onde o comando anterior termina"
    assert _mensagem(janela) == mensagem, _estado(janela)
    assert _dica(janela) == DICA_NAVEGANDO and _valor(janela) == "" and not _visivel(_moldura(janela)), _estado(janela)
    assert janela.act_undo.text() == DESFAZER_DO_NOVO and janela.history.depth(mapa) == (1, 0), "a criação é UM passo do histórico, com o nome de propósito"
    gravado = _gravado(tmp_path, mapa.name)
    assert len(gravado.commands) == len(mapa.commands) and gravado.commands[indice].type == tipo and gravado.commands[indice].enabled is True, "o comando novo chegou ao arquivo"
    assert _ids_selecionados(janela) == [novo.id], "o comando novo fica selecionado"
    return novo


# ================================================================================================ o seletor de tipo
def test_insert_abre_o_seletor_na_barra_de_status_com_o_numero_da_linha_e_nao_cria_nada(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    _focar(janela, LINHA)
    antes = _tudo(janela, tmp_path)
    _apertar(janela, Qt.Key_Insert)
    assert janela.teclado.editando(), "o seletor aberto conta como edição: o Esc do aplicativo cede. " + _estado(janela)
    assert _dica(janela) == frase_do_seletor(NUMERO), _estado(janela)
    assert _tudo(janela, tmp_path) == antes, "abrir o seletor não mexe no mapa, na tabela, no arquivo nem no histórico"
    assert not bips and not janela.hotkey_manager.suspenso, "o seletor não captura tecla: as teclas de ativação das automações seguem valendo"
    assert janela.command_table.table.currentRow() == LINHA and janela.teclado.quantas_linhas_selecionadas() == 1


def test_com_o_seletor_aberto_as_setas_o_enter_o_tab_e_as_outras_teclas_nao_chegam_a_tabela(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """O seletor consome tudo o que não é a letra de um tipo, o `B` ou o Esc, de propósito: se a seta, o Enter ou o Tab seguissem para a tabela, a linha atual
    mudaria (ou uma célula abriria para edição) com o seletor aberto, e o número da frase ficaria errado."""
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    tabela = _focar(janela, LINHA)
    _abrir_o_seletor(janela)
    antes = _tudo(janela, tmp_path)
    erro = f"{ERRO_DA_TECLA}  {frase_do_seletor(NUMERO)}"
    for nome, tecla in (("seta para baixo", Qt.Key_Down), ("seta para cima", Qt.Key_Up), ("Enter", Qt.Key_Return), ("Tab", Qt.Key_Tab),
                        ("Insert", Qt.Key_Insert), ("a letra X", Qt.Key_X)):
        _apertar(janela, tecla)
        assert janela.teclado.editando() and _dica(janela) == erro, f"{nome}: o seletor devia seguir aberto, com o aviso. " + _estado(janela)
        assert tabela.currentRow() == LINHA, f"{nome}: a linha atual mudou com o seletor aberto (agora {tabela.currentRow()})"
        assert janela.command_table._editing_cell is False, f"{nome}: uma célula abriu para edição com o seletor aberto"
        assert _tudo(janela, tmp_path) == antes, nome
    _apertar(janela, Qt.Key_Escape)
    assert not janela.teclado.editando(), _estado(janela)


def test_esc_no_seletor_fecha_diz_que_nenhum_comando_foi_criado_e_o_esc_do_aplicativo_cede(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    _focar(janela, LINHA)
    antes, id_da_linha = _tudo(janela, tmp_path), janela._current_map.commands[LINHA].id
    assert janela.pages.currentIndex() == 2
    _abrir_o_seletor(janela)
    _apertar(janela, Qt.Key_Escape)
    assert not janela.teclado.editando(), _estado(janela)
    assert janela.pages.currentIndex() == 2, "o Esc era do seletor: o Esc do aplicativo cede e a página não volta"
    assert _dica(janela) == DICA_NAVEGANDO and _mensagem(janela) == MENSAGEM_DO_CANCELAMENTO, _estado(janela)
    assert _tudo(janela, tmp_path) == antes and _ids_selecionados(janela) == [id_da_linha]


# ================================================================================================ criar: tecla
def test_insert_t_e_a_mesma_tecla_duas_vezes_criam_um_comando_no_mapa_no_arquivo_e_num_passo_do_historico(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, relogio, bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    tabela = _focar(janela, LINHA)
    antes_foto, antes = _foto(janela._current_map), _tudo(janela, tmp_path)
    nome = janela._current_map.name
    _abrir_o_seletor(janela)
    assert _dica(janela) == frase_do_seletor(NUMERO), _estado(janela)
    _apertar(janela, Qt.Key_T)
    assert janela.teclado.editando() and janela.hotkey_manager.suspenso, "a captura da tecla cala as teclas de ativação. " + _estado(janela)
    assert _dica(janela) == dica_do_estado(Estado.TECLA, novo=True), _estado(janela)
    provisorio = janela._current_map.commands[NOVA]
    assert provisorio.type == K and provisorio.enabled is False and len(janela._current_map.commands) == len(antes_foto) + 1, "o provisório já está no mapa, desativado"
    moldura = _moldura(janela)
    assert _visivel(moldura) and moldura.geometry().top() == tabela.rowViewportPosition(NOVA), "a marca cai sobre a linha do provisório"
    assert _foto(_gravado(tmp_path, nome)) == antes["arquivo"] and janela.act_undo.text() == antes["desfazer"], "o provisório não vai para o arquivo nem para o histórico"
    _apertar(janela, Qt.Key_Q)
    assert _valor(janela) == "Tecla proposta: Q" and len(bips) == 1, "a proposta apita uma vez. " + _estado(janela)
    assert _dica(janela) == dica_do_estado(Estado.TECLA, proposta="Q", novo=True), _estado(janela)
    assert _foto(_gravado(tmp_path, nome)) == antes["arquivo"] and janela.act_undo.text() == antes["desfazer"], "só proposta: nada chega ao arquivo nem ao histórico"
    _apertar(janela, Qt.Key_Q)
    assert len(bips) == 1, "a criação não apita"
    novo = _conferir_criado(janela, tmp_path, antes_foto, K, f"Comando novo criado no #{NUMERO}: tecla Q. Ctrl+Z desfaz.")
    assert novo.target == "Q"
    relogio.advance(1.0)
    assert not janela.hotkey_manager.suspenso, "criado o comando, as teclas de ativação voltam (depois da graça)"
    # UM passo no histórico: o desfazer leva o comando embora (mapa e arquivo como estavam) e o refazer o traz de volta
    janela.act_undo.trigger()
    processar_eventos(60)
    assert _foto(janela._current_map) == antes_foto and _foto(_gravado(tmp_path, nome)) == antes["arquivo"], "o Ctrl+Z desfaz a criação inteira"
    assert not janela.act_undo.isEnabled() and janela.act_redo.text() == REFAZER_DO_NOVO, "e não havia outro passo"
    janela.act_redo.trigger()
    processar_eventos(60)
    refeito = janela._current_map.commands[NOVA]
    assert len(janela._current_map.commands) == len(antes_foto) + 1 and refeito.target == "Q" and refeito.enabled is True, "o refazer traz o comando CONFIRMADO"
    assert _gravado(tmp_path, nome).commands[NOVA].target == "Q"


def test_esc_no_meio_da_captura_cancela_e_deixa_mapa_tabela_arquivo_historico_e_selecao_como_estavam(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, relogio, bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    _focar(janela, LINHA)
    antes, id_da_linha = _tudo(janela, tmp_path), janela._current_map.commands[LINHA].id
    _apertar(janela, Qt.Key_Insert)
    _apertar(janela, Qt.Key_T)
    assert len(janela._current_map.commands) == len(antes["mapa"]) + 1 and janela.teclado.editando(), "o provisório devia estar no mapa. " + _estado(janela)
    _apertar(janela, Qt.Key_Escape)
    processar_eventos(40)
    assert not janela.teclado.editando(), _estado(janela)
    assert janela.pages.currentIndex() == 2, "o Esc era da criação: o Esc do aplicativo cede"
    assert _tudo(janela, tmp_path) == antes, "o mapa, a tabela, o arquivo e o histórico voltam idênticos"
    assert _ids_selecionados(janela) == [id_da_linha], "a seleção volta para a linha em que o dono estava"
    assert _mensagem(janela) == MENSAGEM_DO_CANCELAMENTO and _dica(janela) == DICA_NAVEGANDO and _valor(janela) == "", _estado(janela)
    assert not _visivel(_moldura(janela)) and not bips
    relogio.advance(1.0)
    assert not janela.hotkey_manager.suspenso


def test_enter_logo_depois_do_t_e_a_tecla_enter_e_nao_o_enter_duplo_do_tempo_apertado(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """No comando novo o primeiro toque foi a letra do seletor, não um Enter: o Enter que vem a seguir é uma tecla como outra qualquer (proposta, e confirmada pela
    mesma de novo), e nenhum Enter, Enter abre o tempo apertado (T3b-8)."""
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    _focar(janela, LINHA)
    antes_foto = _foto(janela._current_map)
    _apertar(janela, Qt.Key_Insert)
    _apertar(janela, Qt.Key_T)
    _apertar(janela, Qt.Key_Return)
    assert janela.teclado.editando() and _valor(janela) == "Tecla proposta: ENTER", _estado(janela)
    assert janela.command_table._editing_cell is False, "o Enter não pode abrir uma célula da tabela"
    _apertar(janela, Qt.Key_Return)
    novo = _conferir_criado(janela, tmp_path, antes_foto, K, f"Comando novo criado no #{NUMERO}: tecla ENTER. Ctrl+Z desfaz.")
    assert novo.target == "ENTER"


def test_na_captura_de_uma_tecla_o_insert_e_uma_tecla_como_as_outras(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """O Insert abre o seletor só NAVEGANDO: quem está capturando a tecla de um comando pode querer gravar a própria Insert."""
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    _focar(janela, 0)
    antes = _tudo(janela, tmp_path)
    _apertar(janela, Qt.Key_Return)
    _apertar(janela, Qt.Key_Insert)
    assert janela.teclado.editando() and _valor(janela) == "Tecla proposta: INSERT", _estado(janela)
    assert not _dica(janela).startswith("Comando novo"), "o seletor não abre no meio de uma edição. " + _estado(janela)
    assert _tudo(janela, tmp_path) == antes, "só proposta: nenhum comando foi criado"
    _apertar(janela, Qt.Key_Escape)
    assert not janela.teclado.editando()


def test_insert_fora_da_tabela_nao_abre_o_seletor(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """Quem digita noutro campo da janela não é interrompido pelo Insert (o pedido do dono: as teclas não atrapalham o que se digita)."""
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    _focar(janela, LINHA)
    outro = _tirar_o_foco(janela)
    antes = _tudo(janela, tmp_path)
    _apertar(janela, Qt.Key_Insert, alvo=outro)
    assert not janela.teclado.editando() and not _dica(janela).startswith("Comando novo"), _estado(janela)
    assert _tudo(janela, tmp_path) == antes


# ================================================================================================ criar: botão do mouse, texto e aplicativo
def test_m_escolhe_o_botao_com_as_setas_e_enter_cria_o_comando_de_clique(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    _focar(janela, LINHA)
    antes_foto = _foto(janela._current_map)
    _apertar(janela, Qt.Key_Insert)
    _apertar(janela, Qt.Key_M)
    assert janela.teclado.editando() and _valor(janela) == "Botão do mouse: esquerdo (left)", _estado(janela)
    assert _dica(janela) == dica_do_estado(Estado.BOTAO, novo=True), _estado(janela)
    provisorio = janela._current_map.commands[NOVA]
    assert provisorio.type == B and provisorio.enabled is False, "o provisório já está no mapa, desativado"
    _apertar(janela, Qt.Key_Right)
    assert _valor(janela) == "Botão do mouse: direito (right)", _estado(janela)
    _apertar(janela, Qt.Key_Return)
    novo = _conferir_criado(janela, tmp_path, antes_foto, B, f"Comando novo criado no #{NUMERO}: clique do botão direito. Ctrl+Z desfaz.")
    assert novo.target == "right" and not bips


def test_e_digita_o_texto_e_enter_cria_o_comando_com_a_duracao_do_texto(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    _focar(janela, LINHA)
    antes_foto = _foto(janela._current_map)
    _apertar(janela, Qt.Key_Insert)
    _apertar(janela, Qt.Key_E)
    editor = _editor_de_texto(janela)
    assert editor is not None, "o editor de texto em linha não abriu. " + _estado(janela)
    assert editor.text() == "", "o editor do comando novo abre VAZIO (o texto-padrão do provisório não vale como resposta)"
    assert _dica(janela) == dica_do_estado(Estado.TEXTO, novo=True), _estado(janela)
    assert editor.hasFocus(), "o editor não ficou com o foco: " + _diagnostico_de_foco(janela)
    _qtest().keyClicks(editor, "abc")
    assert editor.text() == "abc" and janela.teclado.editando(), "digitar é do editor: o teclado não consome as letras (nem as de T, M, E, A e B)"
    _apertar(janela, Qt.Key_Return, alvo=editor)
    novo = _conferir_criado(janela, tmp_path, antes_foto, T, f"Comando novo criado no #{NUMERO}: texto «abc». Ctrl+Z desfaz.")
    assert novo.text == "abc" and novo.duration == pytest.approx(calculate_text_duration("abc")) and _editor_de_texto(janela) is None and not bips


def test_e_com_o_texto_vazio_nao_cria_e_o_esc_cancela_sem_deixar_nada(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    _focar(janela, LINHA)
    antes = _tudo(janela, tmp_path)
    _apertar(janela, Qt.Key_Insert)
    _apertar(janela, Qt.Key_E)
    editor = _editor_de_texto(janela)
    assert editor is not None, _estado(janela)
    _apertar(janela, Qt.Key_Return, alvo=editor)
    assert janela.teclado.editando() and _dica(janela) == DICA_TEXTO_VAZIO and _editor_de_texto(janela) is not None, "o texto vazio não cria: " + _estado(janela)
    assert len(janela._current_map.commands) == len(antes["mapa"]) + 1 and janela._current_map.commands[NOVA].enabled is False, "o provisório segue desativado"
    _apertar(janela, Qt.Key_Escape, alvo=editor)
    processar_eventos(40)
    assert not janela.teclado.editando() and _editor_de_texto(janela) is None, _estado(janela)
    assert janela.pages.currentIndex() == 2, "o Esc era do editor"
    assert _tudo(janela, tmp_path) == antes and _mensagem(janela) == MENSAGEM_DO_CANCELAMENTO, _estado(janela)


@pytest.mark.parametrize("escolha", [None, OUTRO_PROGRAMA], ids=["programa-padrao", "outro-programa"])
def test_a_abre_a_janela_do_programa_e_enter_cria_o_comando_de_abrir_aplicativo(escolha, sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    _focar(janela, LINHA)
    antes_foto = _foto(janela._current_map)
    _apertar(janela, Qt.Key_Insert)
    _apertar(janela, Qt.Key_A)
    dialogo = _janela_do_programa(janela)
    assert dialogo is not None and _visivel(dialogo), "a janela do programa não abriu. " + _estado(janela)
    assert janela.teclado.editando(), "a criação sobrevive a o foco ir para a janela do programa. " + _estado(janela)
    assert _dica(janela) == dica_do_estado(Estado.APLICATIVO, novo=True), _estado(janela)
    lista = dialogo.findChild(QListWidget, "listaDeProgramas")
    assert lista is not None and lista.currentItem().data(Qt.UserRole) == PROGRAMA_PADRAO, "abre com o programa-padrão do comando novo escolhido"
    escolhido = escolha or PROGRAMA_PADRAO
    _escolher_o_programa(janela, escolhido)
    novo = _conferir_criado(janela, tmp_path, antes_foto, A, f"Comando novo criado no #{NUMERO}: abrir {nome_do_processo(escolhido)}. Ctrl+Z desfaz.")
    assert novo.target == escolhido and novo.wait_process == "", "o processo esperado fica vazio, como na barra lateral (o motor espera o do próprio programa)"
    assert not bips


def test_esc_na_janela_do_programa_cancela_a_criacao_sem_deixar_nada(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    _focar(janela, LINHA)
    antes = _tudo(janela, tmp_path)
    _apertar(janela, Qt.Key_Insert)
    _apertar(janela, Qt.Key_A)
    dialogo = _janela_do_programa(janela)
    assert dialogo is not None and _visivel(dialogo), _estado(janela)
    _qtest().keyClick(dialogo, Qt.Key_Escape)
    processar_eventos(40)
    assert not _visivel(dialogo) and not janela.teclado.editando(), _estado(janela)
    assert janela.pages.currentIndex() == 2, "o Esc era da janela do programa"
    assert _tudo(janela, tmp_path) == antes and _mensagem(janela) == MENSAGEM_DO_CANCELAMENTO, _estado(janela)
    assert _dica(janela) == DICA_NAVEGANDO


# ================================================================================================ a posição: cada situação da seleção
def test_insert_com_varias_linhas_selecionadas_cria_depois_da_maior_como_o_botao_mais(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    mapa = janela._current_map
    _focar(janela, 2)
    janela.command_table._select_ids({mapa.commands[2].id, mapa.commands[5].id})
    processar_eventos(0)
    assert janela.teclado.quantas_linhas_selecionadas() == 2
    antes_foto = _foto(mapa)
    _apertar(janela, Qt.Key_Insert)
    assert _dica(janela) == frase_do_seletor(7), "duas linhas (a 2 e a 5): o comando novo entra DEPOIS da maior, no #7. " + _estado(janela)
    _apertar(janela, Qt.Key_T)
    _apertar(janela, Qt.Key_Q)
    _apertar(janela, Qt.Key_Q)
    novo = _conferir_criado(janela, tmp_path, antes_foto, K, "Comando novo criado no #7: tecla Q. Ctrl+Z desfaz.", indice=6)
    assert novo.target == "Q"


def test_insert_sem_selecao_cria_no_fim_da_lista_e_comeca_onde_o_ultimo_termina(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    total = len(janela._current_map.commands)
    _sem_posicao_escolhida(janela)
    antes_foto = _foto(janela._current_map)
    _apertar(janela, Qt.Key_Insert)
    assert _dica(janela) == frase_do_seletor(total + 1), "sem posição escolhida o comando novo entra no FIM da lista. " + _estado(janela)
    _apertar(janela, Qt.Key_T)
    _apertar(janela, Qt.Key_Q)
    _apertar(janela, Qt.Key_Q)
    _conferir_criado(janela, tmp_path, antes_foto, K, f"Comando novo criado no #{total + 1}: tecla Q. Ctrl+Z desfaz.", indice=total)


def test_insert_sem_selecao_com_o_ultimo_comando_desativado_comeca_onde_ele_termina(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """O caso que separa a regra certa (o fim do ÚLTIMO da lista, como o `save` da barra lateral) da errada (o fim do MAPA, `latest_end()`, que não conta os
    desativados): com o último comando desativado os dois instantes diferem. O mapa já vem assim da pasta de dados, e entra no histórico desse jeito."""
    mapa = _real(legacy_maps, "Click")
    ultimo = mapa.commands[-1]
    mapa.set_commands_enabled({ultimo.id}, False)
    assert mapa.latest_end() < ultimo.effective_end - 0.01, "o mapa de teste: sem o último, o fim do mapa vem antes do fim dele"
    janela = _abrir_mapa(abrir_janela, mapa, tmp_path)
    _equipar(janela, monkeypatch)
    total = len(janela._current_map.commands)
    assert janela._current_map.commands[-1].enabled is False
    _sem_posicao_escolhida(janela)
    _apertar(janela, Qt.Key_Insert)
    _apertar(janela, Qt.Key_T)
    _apertar(janela, Qt.Key_Q)
    _apertar(janela, Qt.Key_Q)
    atual = janela._current_map
    assert len(atual.commands) == total + 1 and atual.commands[total].target == "Q" and atual.commands[total].enabled is True, _estado(janela)
    assert atual.commands[total].start == pytest.approx(atual.commands[total - 1].effective_end), "começa depois do último da lista, desativado ou não"
    assert _gravado(tmp_path, atual.name).commands[total].start == pytest.approx(atual.commands[total - 1].effective_end)


def test_insert_com_a_lista_vazia_cria_o_primeiro_comando_no_instante_zero(sem_erro_do_teclado, abrir_janela, tmp_path, monkeypatch):
    mapa = AutomationMap(name="Lista vazia", repeat_count=1)
    janela = _abrir_mapa(abrir_janela, mapa, tmp_path)
    _equipar(janela, monkeypatch)
    _focar_a_tabela_vazia(janela)
    _apertar(janela, Qt.Key_Insert)
    assert _dica(janela) == frase_do_seletor(1), "lista vazia: o comando novo será o #1. " + _estado(janela)
    _apertar(janela, Qt.Key_T)
    _apertar(janela, Qt.Key_Q)
    _apertar(janela, Qt.Key_Q)
    atual = janela._current_map
    assert not janela.teclado.editando() and len(atual.commands) == 1, _estado(janela)
    assert atual.commands[0].type == K and atual.commands[0].target == "Q" and atual.commands[0].enabled is True and atual.commands[0].start == 0.0
    assert _mensagem(janela) == "Comando novo criado no #1: tecla Q. Ctrl+Z desfaz."
    assert len(_gravado(tmp_path, "Lista vazia").commands) == 1, "o primeiro comando chegou ao arquivo"
    janela.act_undo.trigger()
    processar_eventos(60)
    assert janela._current_map.commands == [] and len(_gravado(tmp_path, "Lista vazia").commands) == 0, "o Ctrl+Z devolve a lista vazia"


def test_insert_no_exemplo_cria_o_comando_de_texto_depois_do_ultimo(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Exemplo")
    assert len(janela._current_map.commands) == 2
    _focar(janela, 1)
    antes_foto = _foto(janela._current_map)
    _apertar(janela, Qt.Key_Insert)
    assert _dica(janela) == frase_do_seletor(3), _estado(janela)
    _apertar(janela, Qt.Key_E)
    editor = _editor_de_texto(janela)
    assert editor is not None, _estado(janela)
    _qtest().keyClicks(editor, "xyz")
    _apertar(janela, Qt.Key_Return, alvo=editor)
    novo = _conferir_criado(janela, tmp_path, antes_foto, T, "Comando novo criado no #3: texto «xyz». Ctrl+Z desfaz.", indice=2)
    assert novo.text == "xyz"


def test_insert_numa_tabela_grande_cria_no_lugar_e_a_rolagem_e_a_selecao_ficam_no_comando_novo(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Flins")
    mapa = janela._current_map
    assert len(mapa.commands) == 933
    antes_foto = _foto(mapa)
    tabela = _focar(janela, 600)
    barra = tabela.verticalScrollBar()
    assert barra.value() > 0, "a linha escolhida precisa estar longe do topo para o teste valer"
    antes_rolagem = barra.value()
    _apertar(janela, Qt.Key_Insert)
    assert _dica(janela) == frase_do_seletor(602), _estado(janela)
    _apertar(janela, Qt.Key_T)
    moldura = _moldura(janela)
    assert _visivel(moldura) and 0 <= moldura.geometry().top() < tabela.viewport().height(), "a marca do provisório está fora da área visível da tabela"
    _apertar(janela, Qt.Key_Q)
    _apertar(janela, Qt.Key_Q)
    atual = janela._current_map
    assert not janela.teclado.editando() and len(atual.commands) == 934, _estado(janela)
    assert atual.commands[601].target == "Q" and atual.commands[601].enabled is True and _foto(atual)[:601] == antes_foto[:601] and _foto(atual)[602:] == antes_foto[601:]
    assert abs(barra.value() - antes_rolagem) <= 2 * tabela.rowHeight(600), f"a rolagem não ficou onde estava: antes={antes_rolagem} depois={barra.value()}"
    assert tabela.currentRow() == 601 and janela.teclado.quantas_linhas_selecionadas() == 1
    assert len(_gravado(tmp_path, atual.name).commands) == 934
    janela.act_undo.trigger()
    processar_eventos(60)
    assert _foto(janela._current_map) == antes_foto, "o Ctrl+Z devolve os 933 comandos de antes"


# ================================================================================================ B e Ctrl+,
def test_b_abre_a_barra_lateral_no_lugar_do_botao_mais_sem_criar_nada_e_o_adicionar_cai_na_mesma_linha(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    tabela = _focar(janela, LINHA)
    antes = _tudo(janela, tmp_path)
    _abrir_o_seletor(janela)
    _qtest().keyClick(tabela, Qt.Key_B)   # sem processar eventos: a frase é conferida no instante em que o teclado a põe (a barra lateral pode tirar o foco depois)
    assert _mensagem(janela) == MENSAGEM_DA_BARRA, _estado(janela)
    processar_eventos(60)
    painel = janela._command_sidebar_dialog
    assert painel is not None and janela._command_sidebar_mode == "add", "a barra lateral de adicionar comando não abriu. " + _estado(janela)
    assert painel._command_index == NOVA, "a barra pede o mesmo lugar do botão ＋ (depois da linha 3)"
    assert not janela.teclado.editando() and _tudo(janela, tmp_path) == antes, "o B não cria nada: " + _estado(janela)
    painel.target_combo.setCurrentText("Q")
    painel._accept()   # é o que o botão "Adicionar" do rodapé faz
    janela._close_command_sidebar(immediate=True)
    processar_eventos(40)
    novo = janela._current_map.commands[NOVA]
    assert len(janela._current_map.commands) == len(antes["mapa"]) + 1 and novo.target == "Q" and novo.start == pytest.approx(janela._current_map.commands[LINHA].effective_end)


def test_ctrl_virgula_abre_as_configuracoes_com_a_lista_em_foco_e_com_o_foco_noutro_campo(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    assert janela.btn_settings.shortcut().toString() == "Ctrl+,", "o atalho do botão ⚙ Configurações"
    _focar(janela, LINHA)
    _apertar(janela, Qt.Key_Comma, Qt.ControlModifier)
    assert _esperar(lambda: janela._command_sidebar_mode == "settings"), "o Ctrl+, não abriu as configurações com a lista em foco. " + _diagnostico_de_foco(janela)
    assert janela.command_sidebar_title.text() == "Configurações" and janela._command_sidebar_dialog is not None and janela.pages.currentIndex() == 2
    janela._close_command_sidebar(immediate=True)
    assert janela._command_sidebar_mode is None
    outro = _tirar_o_foco(janela)
    _apertar(janela, Qt.Key_Comma, Qt.ControlModifier, alvo=outro)
    assert _esperar(lambda: janela._command_sidebar_mode == "settings"), "o Ctrl+, funciona com qualquer coisa em foco. " + _diagnostico_de_foco(janela)


@pytest.mark.parametrize("ate_onde", ["seletor", "captura"], ids=["com-o-seletor-aberto", "com-a-captura-aberta"])
def test_ctrl_virgula_no_meio_da_criacao_abre_as_configuracoes_e_nao_deixa_comando_sobrando(ate_onde, sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """T3b-11: o Ctrl+, passa por cima da edição; ela só cai se a lista perder o foco, e a janela decide isso (os testes aceitam os dois desfechos). O que é
    exigido nos dois: as configurações abriram e, ao fim da criação, o mapa, a tabela, o arquivo e o histórico estão como estavam (nenhum provisório sobrou)."""
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    _focar(janela, LINHA)
    antes = _tudo(janela, tmp_path)
    _apertar(janela, Qt.Key_Insert)
    if ate_onde == "captura":
        _apertar(janela, Qt.Key_T)
        assert len(janela._current_map.commands) == len(antes["mapa"]) + 1, _estado(janela)
    _apertar(janela, Qt.Key_Comma, Qt.ControlModifier)
    assert _esperar(lambda: janela._command_sidebar_mode == "settings"), "o Ctrl+, não abriu as configurações no meio da criação. " + _diagnostico_de_foco(janela)
    processar_eventos(60)
    if janela.teclado.editando():   # a lista ficou com o foco: a criação segue de pé e o Esc a cancela
        _apertar(janela, Qt.Key_Escape)
        processar_eventos(60)
    assert not janela.teclado.editando(), _estado(janela)
    assert _tudo(janela, tmp_path) == antes, "nenhum comando provisório pode sobrar: " + _estado(janela)


def test_apertar_executar_no_meio_da_criacao_nao_executa_o_comando_provisorio(sem_erro_do_teclado, abrir_janela, tmp_path, monkeypatch):
    mapa = AutomationMap(name="Executar com o novo no ar", repeat_count=1, commands=[Command(id="primeiro", type=K, target="F", start=0.0, duration=0.05)])
    janela = _abrir_mapa(abrir_janela, mapa, tmp_path)
    _equipar(janela, monkeypatch)
    _focar(janela, 0)
    _apertar(janela, Qt.Key_Insert)
    _apertar(janela, Qt.Key_T)
    provisorio = janela._current_map.commands[1]
    assert provisorio.type == K and provisorio.enabled is False and provisorio.target == "A", "o provisório de tecla traz a tecla A, que não é a do outro comando: " + _estado(janela)
    janela.btn_run.trigger()
    join_engine(janela.engine, timeout=10.0)
    processar_eventos(60)
    assert [(acao, alvo) for _t, acao, alvo in events_of(janela.engine._backend)] == [("key_down", "F"), ("key_up", "F")], "o ▶ executa o comando de verdade e NÃO o provisório (A)"
    if janela.teclado.editando():   # o motor não tirou o foco da lista: a criação segue de pé e o Esc a cancela
        _apertar(janela, Qt.Key_Escape)
        processar_eventos(60)
    assert not janela.teclado.editando(), _estado(janela)
    assert [comando.target for comando in janela._current_map.commands] == ["F"] and [comando.target for comando in _gravado(tmp_path, mapa.name).commands] == ["F"]


# ================================================================================================ seleção, mouse e foco no meio da criação
def test_o_clique_real_do_mouse_em_outra_linha_no_meio_da_criacao_a_cancela_e_a_linha_clicada_fica_selecionada(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """O caso real do dono: com o comando novo em edição ele clica em OUTRA linha. Com o provisório na linha 4, o comando que era a 6 está na 7; o clique cai nele
    e, quando o provisório sai, ele passa a ser a 6 e CONTINUA selecionado (e não a vizinha: T3b-9)."""
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    mapa = janela._current_map
    _focar(janela, LINHA)
    antes, id_clicado = _tudo(janela, tmp_path), mapa.commands[6].id
    _apertar(janela, Qt.Key_Insert)
    _apertar(janela, Qt.Key_T)
    assert mapa.commands[7].id == id_clicado, "o provisório empurrou o comando clicado para a linha 7. " + _estado(janela)
    _clicar_na_linha(janela, 7)
    processar_eventos(60)
    assert not janela.teclado.editando(), "o clique em outra linha descarta a criação. " + _estado(janela)
    assert _tudo(janela, tmp_path) == antes, "o provisório saiu e o mapa, a tabela, o arquivo e o histórico voltaram como estavam"
    assert _ids_selecionados(janela) == [id_clicado], f"a seleção caiu em {_ids_selecionados(janela)} e o dono clicou em {id_clicado}"
    assert janela.command_table.table.currentRow() == 6 and janela._current_map.commands[6].id == id_clicado
    assert _mensagem(janela) == MENSAGEM_DO_CANCELAMENTO and _dica(janela) == DICA_NAVEGANDO, _estado(janela)


def test_mudar_a_selecao_com_o_seletor_aberto_fecha_o_seletor_em_silencio(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    tabela = _focar(janela, LINHA)
    antes = _tudo(janela, tmp_path)
    _abrir_o_seletor(janela)
    tabela.selectRow(5)
    processar_eventos(40)
    assert not janela.teclado.editando(), "outra linha foi selecionada: o seletor não vale mais. " + _estado(janela)
    assert _dica(janela) == DICA_NAVEGANDO and _mensagem(janela) != MENSAGEM_DO_CANCELAMENTO, "o descarte é em silêncio (só o Esc diz que cancelou): " + _estado(janela)
    assert _tudo(janela, tmp_path) == antes and _ids_selecionados(janela) == [janela._current_map.commands[5].id]


def test_perder_o_foco_no_meio_da_criacao_remove_o_provisorio_limpa_a_dica_e_devolve_os_atalhos(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    _focar(janela, LINHA)
    antes = _tudo(janela, tmp_path)
    _apertar(janela, Qt.Key_Insert)
    _apertar(janela, Qt.Key_T)
    _apertar(janela, Qt.Key_Q)
    assert janela.teclado.editando() and _valor(janela) == "Tecla proposta: Q", _estado(janela)
    _tirar_o_foco(janela)
    assert not janela.teclado.editando(), "o foco saiu da tabela: a criação não vale. " + _estado(janela)
    assert _dica(janela) == "" and _valor(janela) == "" and not _visivel(_moldura(janela)), _estado(janela)
    assert _tudo(janela, tmp_path) == antes, "o provisório saiu, e o que só estava proposto não foi para lugar nenhum"
    relogio.advance(1.0)
    assert not janela.hotkey_manager.suspenso


# ================================================================================================ A8: desfazer, refazer, colar, excluir, salvar e trocar de mapa
def _uma_edicao_no_historico(janela) -> None:
    """Um passo de histórico "Editar tecla" (a tecla da linha 0 vira G), feito como o dono faz: Enter, G, G."""
    _focar(janela, 0)
    _apertar(janela, Qt.Key_Return)
    _apertar(janela, Qt.Key_G)
    _apertar(janela, Qt.Key_G)
    assert janela._current_map.commands[0].target == "G" and janela.history.depth(janela._current_map) == (1, 0), _estado(janela)


def test_ctrl_z_no_meio_da_criacao_cancela_so_a_criacao_e_o_ctrl_z_seguinte_desfaz_o_passo_anterior(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """A8: o desfazer do histórico poria o mapa AO VIVO (com o provisório dentro) na pilha do refazer, e um Ctrl+Y traria de volta e gravaria um comando que o
    dono nunca confirmou. Por isso o Ctrl+Z no meio da criação só a cancela."""
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    _uma_edicao_no_historico(janela)
    nome = janela._current_map.name
    _focar(janela, LINHA)
    antes = _tudo(janela, tmp_path)
    _apertar(janela, Qt.Key_Insert)
    _apertar(janela, Qt.Key_T)
    assert len(janela._current_map.commands) == len(antes["mapa"]) + 1, _estado(janela)
    _apertar(janela, Qt.Key_Z, Qt.ControlModifier)
    processar_eventos(60)
    assert not janela.teclado.editando(), _estado(janela)
    assert _tudo(janela, tmp_path) == antes, "o Ctrl+Z cancelou a criação e SÓ isso: o passo anterior (G) continua valendo, o arquivo é o de antes, o refazer segue vazio"
    assert janela._current_map.commands[0].target == "G" and not janela.act_redo.isEnabled()
    assert _mensagem(janela) == MENSAGEM_DO_CANCELAMENTO, _estado(janela)
    _apertar(janela, Qt.Key_Z, Qt.ControlModifier)   # sem criação no ar: o Ctrl+Z de sempre
    processar_eventos(60)
    assert janela._current_map.commands[0].target == "F" and janela.act_redo.text() == "↷ Refazer: Editar tecla", "o segundo Ctrl+Z desfaz o passo anterior"
    _apertar(janela, Qt.Key_Y, Qt.ControlModifier)
    processar_eventos(60)
    atual = janela._current_map
    assert atual.commands[0].target == "G" and len(atual.commands) == len(antes["mapa"]) and all(comando.enabled for comando in atual.commands), "o refazer não traz comando fantasma"
    assert len(_gravado(tmp_path, nome).commands) == len(antes["mapa"]) and all(comando.enabled for comando in _gravado(tmp_path, nome).commands)


def test_ctrl_z_com_o_seletor_aberto_cancela_so_o_seletor(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    _uma_edicao_no_historico(janela)
    _focar(janela, LINHA)
    antes = _tudo(janela, tmp_path)
    _abrir_o_seletor(janela)
    _apertar(janela, Qt.Key_Z, Qt.ControlModifier)
    processar_eventos(60)
    assert not janela.teclado.editando(), "o Ctrl+Z fecha o seletor. " + _estado(janela)
    assert _tudo(janela, tmp_path) == antes and janela._current_map.commands[0].target == "G", "e não desfaz o passo anterior"
    assert _mensagem(janela) == MENSAGEM_DO_CANCELAMENTO and _dica(janela) == DICA_NAVEGANDO, _estado(janela)


def test_ctrl_z_sem_nada_para_desfazer_chega_a_tabela_e_cancela_a_criacao_do_mesmo_jeito(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """Sem histórico o desfazer da janela está DESATIVADO e o atalho não dispara: a tecla segue para a tabela, que a entrega à janela pelo próprio filtro dela."""
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    _focar(janela, LINHA)
    antes = _tudo(janela, tmp_path)
    assert not janela.act_undo.isEnabled()
    _apertar(janela, Qt.Key_Insert)
    _apertar(janela, Qt.Key_T)
    assert len(janela._current_map.commands) == len(antes["mapa"]) + 1, _estado(janela)
    _apertar(janela, Qt.Key_Z, Qt.ControlModifier)
    processar_eventos(60)
    assert not janela.teclado.editando(), _estado(janela)
    assert _tudo(janela, tmp_path) == antes and _mensagem(janela) == MENSAGEM_DO_CANCELAMENTO, _estado(janela)


def test_ctrl_y_no_meio_da_criacao_cancela_so_a_criacao_e_o_refazer_continua_la(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    _uma_edicao_no_historico(janela)
    janela.act_undo.trigger()
    processar_eventos(60)
    assert janela._current_map.commands[0].target == "F" and janela.history.depth(janela._current_map) == (0, 1)
    _focar(janela, LINHA)
    antes = _tudo(janela, tmp_path)
    _apertar(janela, Qt.Key_Insert)
    _apertar(janela, Qt.Key_T)
    _apertar(janela, Qt.Key_Y, Qt.ControlModifier)
    processar_eventos(60)
    assert not janela.teclado.editando(), _estado(janela)
    assert _tudo(janela, tmp_path) == antes, "o Ctrl+Y cancelou a criação e SÓ isso: o refazer continua lá (0, 1) e a tecla da linha 0 segue F"
    _apertar(janela, Qt.Key_Y, Qt.ControlModifier)
    processar_eventos(60)
    assert janela._current_map.commands[0].target == "G" and len(janela._current_map.commands) == len(antes["mapa"]), "o Ctrl+Y seguinte refaz o passo, sem comando fantasma"


COMBINACOES_DA_TABELA = {"Ctrl+V": Qt.Key_V, "Ctrl+X": Qt.Key_X}


@pytest.mark.parametrize("combinacao", ["Ctrl+V", "Ctrl+X"], ids=["ctrl-v", "ctrl-x"])
def test_colar_e_recortar_no_meio_da_criacao_sao_retidos_e_o_esc_deixa_tudo_como_estava(combinacao, sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """A8: o Ctrl+V colaria os comandos copiados AO LADO do provisório, e o Ctrl+X recortaria o provisório. Com criação no ar a tabela não recebe essas teclas.

    Cada combinação parte de uma criação NOVA (Insert, T) e não de uma depois da outra: era o jeito de não esbarrar no limite A8c (o Ctrl sozinho de uma combinação
    ficava proposto e o da seguinte o confirmava), que o T4b corrigiu; o teste `test_o_ctrl_sozinho_que_antecede_a_combinacao_e_retirado_...`, dois abaixo, faz
    três combinações seguidas na MESMA criação. O contraponto, sem criação no ar, é o teste seguinte."""
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    _focar(janela, 1)
    janela.command_table._copy_selected()   # a área de transferência da tabela: o comando da linha 1
    _focar(janela, LINHA)
    antes = _tudo(janela, tmp_path)
    emissoes = _espiar(janela)
    _apertar(janela, Qt.Key_Insert)
    _apertar(janela, Qt.Key_T)
    _apertar(janela, COMBINACOES_DA_TABELA[combinacao], Qt.ControlModifier)
    processar_eventos(40)
    assert janela.teclado.editando() and emissoes == [], f"{combinacao} com a criação no ar não pode mexer na lista: {emissoes} " + _estado(janela)
    assert len(janela._current_map.commands) == len(antes["mapa"]) + 1 and janela._current_map.commands[NOVA].enabled is False, f"{combinacao}: " + _estado(janela)
    _apertar(janela, Qt.Key_Escape)
    processar_eventos(40)
    assert not janela.teclado.editando() and _tudo(janela, tmp_path) == antes, _estado(janela)
    assert emissoes == [], "nem o Ctrl+V/Ctrl+X nem o Esc avisaram o arquivo ou o histórico"


@pytest.mark.parametrize("combinacao", ["Ctrl+V", "Ctrl+X"], ids=["ctrl-v", "ctrl-x"])
def test_sem_criacao_no_ar_o_ctrl_v_cola_e_o_ctrl_x_recorta_como_sempre(combinacao, sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """O contraponto do teste acima: a retenção é da criação. Sem ela, o mesmo Ctrl+V cola o comando copiado depois da linha 3 e o mesmo Ctrl+X recorta a linha
    selecionada, como sempre (arquivo e histórico recebem UMA alteração)."""
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    assert janela._current_map.confirm_delete_commands is False, "o mapa real não pergunta antes de excluir (senão o Ctrl+X abriria uma janela de confirmação e travaria o teste)"
    _focar(janela, 1)
    janela.command_table._copy_selected()
    _focar(janela, LINHA)
    antes = _tudo(janela, tmp_path)
    emissoes = _espiar(janela)
    _apertar(janela, COMBINACOES_DA_TABELA[combinacao], Qt.ControlModifier)
    processar_eventos(60)
    if combinacao == "Ctrl+V":
        rotulo, quantos = "Colar comandos", len(antes["mapa"]) + 1
    else:
        rotulo, quantos = "Excluir comandos", len(antes["mapa"]) - 1
    assert emissoes == [rotulo], f"sem criação no ar o {combinacao} age na lista, como sempre. " + _estado(janela)
    assert len(janela._current_map.commands) == quantos and all(comando.enabled for comando in janela._current_map.commands), _estado(janela)
    assert len(_gravado(tmp_path, janela._current_map.name).commands) == quantos, "e chegou ao arquivo"


def test_o_ctrl_sozinho_que_antecede_a_combinacao_e_retirado_e_o_da_combinacao_seguinte_nao_o_confirma(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """A8c CORRIGIDA (T4b-8). Antes era o limite conhecido `test_limite_conhecido_...`, que descrevia o contrário: o teclado de verdade (e o QtTest) manda o toque do
    Ctrl SOZINHO antes da letra de uma combinação, a captura de uma tecla o propõe como a tecla do comando (T2: Ctrl, Shift e Alt são teclas válidas de um comando) e,
    como a letra com Ctrl é retida (A8) e nunca chega à captura, a proposta ficava, e o toque de Ctrl da combinação SEGUINTE a confirmava (o dono via um comando CTRL
    que não pediu). Agora a janela conta à ligação que a letra com Ctrl chegou e a proposta sai: o valor some, a dica volta a pedir a tecla, e a segunda combinação só
    propõe de novo. Nada é criado. Quem quer a tecla Ctrl a aperta duas vezes sem letra no meio (teste seguinte)."""
    janela, _relogio, bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    _focar(janela, LINHA)
    antes_foto, antes = _foto(janela._current_map), _tudo(janela, tmp_path)
    emissoes = _espiar(janela)
    _apertar(janela, Qt.Key_Insert)
    _apertar(janela, Qt.Key_T)
    pedindo_a_tecla = dica_do_estado(Estado.TECLA, novo=True)
    assert _dica(janela) == pedindo_a_tecla and _valor(janela) == "", _estado(janela)
    for numero, letra in ((1, Qt.Key_V), (2, Qt.Key_X), (3, Qt.Key_V)):
        _apertar(janela, letra, Qt.ControlModifier)   # o Ctrl sozinho vira proposta (e apita); a letra com Ctrl é retida e retira a proposta
        processar_eventos(40)
        assert janela.teclado.editando() and _valor(janela) == "" and len(bips) == numero, f"a combinação nº {numero}: " + _estado(janela)
        assert _dica(janela) == pedindo_a_tecla, f"a combinação nº {numero}: a dica volta a pedir a tecla. " + _estado(janela)
        assert len(janela._current_map.commands) == len(antes_foto) + 1 and janela._current_map.commands[NOVA].enabled is False, "a letra foi retida: a lista não mudou"
        assert emissoes == [], "nada foi confirmado nem avisou o arquivo e o histórico"
    _apertar(janela, Qt.Key_Escape)
    processar_eventos(40)
    assert not janela.teclado.editando() and _foto(janela._current_map) == antes_foto, "o Esc cancela e não sobra nenhum comando CTRL. " + _estado(janela)
    assert _tudo(janela, tmp_path) == antes and emissoes == [] and len(bips) == 3


def test_o_ctrl_apertado_duas_vezes_sem_letra_no_meio_continua_sendo_a_tecla_do_comando(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """A regra que a A8c NÃO mudou: quem quer o Ctrl como a tecla do comando o aperta duas vezes, sem combinação no meio (o primeiro toque propõe e apita, o segundo cria)."""
    janela, _relogio, bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    _focar(janela, LINHA)
    antes_foto, antes = _foto(janela._current_map), _tudo(janela, tmp_path)
    _apertar(janela, Qt.Key_Insert)
    _apertar(janela, Qt.Key_T)
    _apertar(janela, Qt.Key_Control)
    processar_eventos(40)
    assert janela.teclado.editando() and _valor(janela) == "Tecla proposta: CTRL" and len(bips) == 1, _estado(janela)
    _apertar(janela, Qt.Key_Control)
    novo = _conferir_criado(janela, tmp_path, antes_foto, K, f"Comando novo criado no #{NUMERO}: tecla CTRL. Ctrl+Z desfaz.")
    assert novo.target == "CTRL" and len(bips) == 1, "a confirmação não apita"
    janela.act_undo.trigger()
    processar_eventos(60)
    assert _foto(janela._current_map) == antes_foto and _foto(_gravado(tmp_path, janela._current_map.name)) == antes["arquivo"], "o Ctrl+Z desfaz o comando CTRL"


def test_na_edicao_da_tecla_de_um_comando_que_ja_existe_o_ctrl_do_ctrl_c_tambem_e_retirado(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """O mesmo defeito, pelo outro caminho: a captura da tecla de um comando que já existe (Enter na linha 0, a tecla F) NÃO retém as combinações, o Ctrl+C vai à tabela
    (copia), e ainda assim o Ctrl sozinho que o antecedeu tem de sair da proposta, senão o Ctrl da combinação seguinte trocaria a tecla F por CTRL."""
    janela, _relogio, bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    assert janela._current_map.commands[0].type == K and janela._current_map.commands[0].target == "F"
    _focar(janela, 0)
    antes = _tudo(janela, tmp_path)
    emissoes = _espiar(janela)
    _apertar(janela, Qt.Key_Return)
    assert janela.teclado.editando() and _valor(janela) == "", _estado(janela)
    for numero in (1, 2):
        _apertar(janela, Qt.Key_C, Qt.ControlModifier)   # o Ctrl sozinho propõe e apita; o Ctrl+C segue para a tabela (copia) e retira a proposta
        processar_eventos(40)
        assert janela.teclado.editando() and _valor(janela) == "" and len(bips) == numero, f"a combinação nº {numero}: " + _estado(janela)
        assert _dica(janela) == dica_do_estado(Estado.TECLA), f"a combinação nº {numero}: a dica volta a pedir a tecla, sem o Enter duplo que já não vale. " + _estado(janela)
        assert janela._current_map.commands[0].target == "F" and emissoes == [], "a tecla do comando não mudou"
    _apertar(janela, Qt.Key_Escape)
    processar_eventos(40)
    assert not janela.teclado.editando() and _tudo(janela, tmp_path) == antes and emissoes == [], _estado(janela)


def test_a_tecla_delete_no_botao_do_mouse_do_comando_novo_nao_exclui_o_provisorio(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """No estado do botão (e do tempo e da espera) o controlador engole as teclas que não são dele: o Delete não chega ao `_remove_selected` da tabela, que
    apagaria o provisório (selecionado) com o teclado ainda apontando para ele."""
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    _focar(janela, LINHA)
    antes = _tudo(janela, tmp_path)
    emissoes = _espiar(janela)
    _apertar(janela, Qt.Key_Insert)
    _apertar(janela, Qt.Key_M)
    _apertar(janela, Qt.Key_Delete)
    processar_eventos(40)
    assert janela.teclado.editando() and _valor(janela) == "Botão do mouse: esquerdo (left)", _estado(janela)
    assert len(janela._current_map.commands) == len(antes["mapa"]) + 1 and janela._current_map.commands[NOVA].enabled is False and emissoes == [], _estado(janela)
    _apertar(janela, Qt.Key_Escape)
    processar_eventos(40)
    assert _tudo(janela, tmp_path) == antes


@pytest.mark.parametrize("como", ["salvar", "linha-do-tempo"], ids=["botao-salvar", "edicao-na-linha-do-tempo"])
def test_salvar_ou_editar_na_linha_do_tempo_no_meio_da_criacao_a_cancela_e_o_arquivo_nao_leva_o_provisorio(como, sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    _focar(janela, LINHA)
    antes = _tudo(janela, tmp_path)
    _apertar(janela, Qt.Key_Insert)
    _apertar(janela, Qt.Key_T)
    assert len(janela._current_map.commands) == len(antes["mapa"]) + 1, _estado(janela)
    if como == "salvar":
        janela._save_current_map()
    else:
        janela._on_timeline_edited()
    processar_eventos(60)
    assert not janela.teclado.editando(), "gravar o mapa cancela a criação. " + _estado(janela)
    assert _tudo(janela, tmp_path) == antes, "o provisório não foi para o arquivo nem para o histórico"
    # A mensagem que SOBRA na barra de status: o cancelamento escreve "Cancelado: nenhum comando foi criado." e o salvar, logo depois, escreve a confirmação
    # POR CIMA (as duas vão para a mesma barra, e o salvar é a segunda). A edição na linha do tempo não escreve nada, e o aviso do cancelamento fica.
    esperada = f"Mapa '{janela._current_map.name}' salvo." if como == "salvar" else MENSAGEM_DO_CANCELAMENTO
    assert _mensagem(janela) == esperada, _estado(janela)


def test_trocar_de_mapa_no_meio_da_criacao_a_cancela_e_o_mapa_que_saiu_nao_leva_o_provisorio(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click", "Exemplo")
    mapa_click = janela._current_map
    nome_click = mapa_click.name
    nome_exemplo = next(nome for nome in legacy_maps if nome.startswith("Exemplo"))
    _focar(janela, LINHA)
    antes = _tudo(janela, tmp_path)
    _apertar(janela, Qt.Key_Insert)
    _apertar(janela, Qt.Key_T)
    assert len(mapa_click.commands) == len(antes["mapa"]) + 1, _estado(janela)
    janela._select_map_by_name(nome_exemplo)
    processar_eventos(120)
    assert janela._current_map.name == nome_exemplo and not janela.teclado.editando(), _estado(janela)
    assert _foto(mapa_click) == antes["mapa"] and all(comando.enabled for comando in mapa_click.commands), "o mapa que saiu ficou com os comandos de antes, nenhum desativado sobrando"
    assert _foto(_gravado(tmp_path, nome_click)) == antes["arquivo"], "o arquivo do mapa que saiu não mudou"
    assert janela.command_table.table.rowCount() == len(janela._current_map.commands) == 2, "a tabela mostra o mapa novo"
    janela._select_map_by_name(nome_click)
    processar_eventos(120)
    assert janela._current_map.name == nome_click and janela.command_table.table.rowCount() == len(antes["mapa"]), "ao voltar, o mapa tem os comandos de antes"


def test_uma_remocao_adiada_pelo_qt_e_levada_a_termo_antes_de_gravar_outra_edicao(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """O que o clique em outra linha deixa para o laço de eventos (o provisório já está desfeito para o teclado, mas ainda no mapa): uma edição que gravasse o
    mapa nessa janela de tempo o levaria para o arquivo. A guarda do A8 leva a remoção a termo ANTES de gravar."""
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    _focar(janela, LINHA)
    antes = _tudo(janela, tmp_path)
    _apertar(janela, Qt.Key_Insert)
    _apertar(janela, Qt.Key_T)
    assert len(janela._current_map.commands) == len(antes["mapa"]) + 1, _estado(janela)
    with janela.teclado._numa_notificacao():
        assert janela.teclado.remover_novo() is True
    assert len(janela._current_map.commands) == len(antes["mapa"]) + 1, "a remoção foi adiada: o provisório ainda está no mapa"
    janela.command_table.table.item(2, 1).setText("anotação do dono")   # grava o mapa (itemChanged -> map_changed) ANTES de o laço de eventos rodar a remoção
    processar_eventos(60)
    atual = janela._current_map
    assert len(atual.commands) == len(antes["mapa"]) and atual.commands[2].description == "anotação do dono", "só a anotação mudou"
    gravado = _gravado(tmp_path, atual.name)
    assert len(gravado.commands) == len(antes["mapa"]) and gravado.commands[2].description == "anotação do dono", "o arquivo tem a anotação e NÃO tem o provisório"
    assert all(comando.enabled for comando in gravado.commands)


# ================================================================================================ o comando novo igual ao da barra lateral, na janela de verdade
def _trocar_os_padroes() -> None:
    """Padrões do núcleo que nenhum padrão de fábrica tem (a barra lateral os lê a cada abertura; a fábrica do teclado, na hora). Depois de a janela abrir: ela os
    aplica ao ligar. (`runtime_log`, em conftest, devolve os padrões ao fim de cada teste.)"""
    core.set_runtime_defaults(text_char_interval=0.02, app_stable_ms=1250, app_after_open=0.45)


def _tecla_q_no_teclado(janela) -> None:
    _apertar(janela, Qt.Key_Q)
    _apertar(janela, Qt.Key_Q)


def _botao_direito_no_teclado(janela) -> None:
    _apertar(janela, Qt.Key_Right)
    _apertar(janela, Qt.Key_Return)


def _texto_no_teclado(janela) -> None:
    editor = _editor_de_texto(janela)
    assert editor is not None, "o editor de texto em linha não abriu. " + _estado(janela)
    _qtest().keyClicks(editor, "texto novo")
    _apertar(janela, Qt.Key_Return, alvo=editor)


def _programa_no_teclado(janela) -> None:
    _escolher_o_programa(janela, OUTRO_PROGRAMA)


def _escolher_na_barra(painel, dado: str) -> None:
    painel.target_combo.setCurrentIndex(painel.target_combo.findData(dado))


# (nome, tipo, a letra do seletor, o que a barra lateral preenche, o que o teclado digita depois da letra)
CASOS_DA_SIMETRIA = [
    ("tecla-q", K, Qt.Key_T, lambda painel: painel.target_combo.setCurrentText("Q"), _tecla_q_no_teclado),
    ("botao-direito", B, Qt.Key_M, lambda painel: _escolher_na_barra(painel, "right"), _botao_direito_no_teclado),
    ("texto", T, Qt.Key_E, lambda painel: painel.text_edit.setPlainText("texto novo"), _texto_no_teclado),
    ("aplicativo-outro", A, Qt.Key_A, lambda painel: _escolher_na_barra(painel, OUTRO_PROGRAMA), _programa_no_teclado),
]


def _pela_barra_na_janela(janela, tipo, preencher) -> None:
    """O comando novo como o dono o faz com o mouse: o botão ＋ (a tabela pede a barra lateral no lugar certo), o formulário preenchido e o "Adicionar"."""
    janela.command_table._add_command()
    painel = janela._command_sidebar_dialog
    assert painel is not None and janela._command_sidebar_mode == "add", "a barra lateral de adicionar comando não abriu. " + _estado(janela)
    painel.type_combo.setCurrentIndex(painel.type_combo.findData(tipo))
    preencher(painel)
    painel._accept()
    janela._close_command_sidebar(immediate=True)
    processar_eventos(60)


@pytest.mark.parametrize("nome, tipo, letra, preencher, digitar", CASOS_DA_SIMETRIA, ids=[caso[0] for caso in CASOS_DA_SIMETRIA])
def test_o_comando_novo_do_teclado_sai_igual_ao_da_barra_lateral_na_janela_de_verdade(
        nome, tipo, letra, preencher, digitar, sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    """Campo por campo (`to_dict`, menos o `id` sorteado), inclusive o INÍCIO e a posição: os dois caminhos na MESMA janela, no mesmo lugar (depois da linha 3),
    com os padrões do núcleo trocados. A barra lateral entra pelo botão ＋ e termina no `save` da janela; o teclado, pelo Insert."""
    janela, _relogio, _bips = _preparar(abrir_janela, legacy_maps, tmp_path, monkeypatch, "Click")
    _trocar_os_padroes()
    _focar(janela, LINHA)
    total = len(janela._current_map.commands)
    _pela_barra_na_janela(janela, tipo, preencher)
    assert len(janela._current_map.commands) == total + 1 and janela._current_map.commands[NOVA].enabled is True, "a barra lateral não adicionou: " + _estado(janela)
    pela_barra = _sem_id(janela._current_map.commands[NOVA].to_dict())
    janela.act_undo.trigger()
    processar_eventos(60)
    assert len(janela._current_map.commands) == total, "o desfazer devolve o mapa de antes"
    _focar(janela, LINHA)
    _apertar(janela, Qt.Key_Insert)
    _apertar(janela, letra)
    digitar(janela)
    assert not janela.teclado.editando() and len(janela._current_map.commands) == total + 1, "o teclado não criou: " + _estado(janela)
    pelo_teclado = _sem_id(janela._current_map.commands[NOVA].to_dict())
    assert pelo_teclado == pela_barra
    assert pelo_teclado["start"] == pytest.approx(janela._current_map.commands[LINHA].effective_end), "começa onde o comando anterior termina"
    if tipo == A:
        assert pelo_teclado["wait_stable_ms"] == 1250 and pelo_teclado["wait_after_open"] == pytest.approx(0.45), "os tempos configurados agora chegaram ao comando (A9)"


def test_sem_posicao_escolhida_os_dois_caminhos_criam_no_fim_e_comecam_onde_o_ultimo_termina_mesmo_desativado(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    mapa = _real(legacy_maps, "Click")
    ultimo = mapa.commands[-1]
    mapa.set_commands_enabled({ultimo.id}, False)
    assert mapa.latest_end() < ultimo.effective_end - 0.01
    janela = _abrir_mapa(abrir_janela, mapa, tmp_path)
    _equipar(janela, monkeypatch)
    total = len(janela._current_map.commands)
    _sem_posicao_escolhida(janela)
    _pela_barra_na_janela(janela, K, lambda painel: painel.target_combo.setCurrentText("Q"))
    assert len(janela._current_map.commands) == total + 1, _estado(janela)
    pela_barra = _sem_id(janela._current_map.commands[total].to_dict())
    janela.act_undo.trigger()
    processar_eventos(60)
    assert len(janela._current_map.commands) == total and janela._current_map.commands[-1].enabled is False
    _sem_posicao_escolhida(janela)
    _apertar(janela, Qt.Key_Insert)
    _apertar(janela, Qt.Key_T)
    _tecla_q_no_teclado(janela)
    assert len(janela._current_map.commands) == total + 1, "o teclado não criou: " + _estado(janela)
    pelo_teclado = _sem_id(janela._current_map.commands[total].to_dict())
    assert pelo_teclado == pela_barra
    assert pelo_teclado["start"] == pytest.approx(janela._current_map.commands[total - 1].effective_end), "começa depois do último da lista, desativado ou não"
