"""O comando novo do Insert (25.9, T3b) na janela principal, com o PySide6 REAL: os cinco métodos da `Porta` que `TecladoDaJanela` oferece à ligação
(`posicao_do_novo`, `criar_novo`, `confirmar_novo`, `remover_novo` e `abrir_barra_de_novo`) contra a tabela, o mapa, o arquivo e o histórico de verdade.

Ficha: md/FICHA_TECLADO_T3B_25_9.md (decisões T3b-2, T3b-4, T3b-9 e T3b-10). Estes testes chamam os métodos DIRETAMENTE na janela (não passam pelo Insert nem
pelo seletor): provam o que a janela garante sozinha, e o que a ligação decide em cima disso está em tests/unit/test_teclado_ligacao.py (com uma porta
falsa que modela as mesmas garantias). Como os de test_teclado_janela.py, foram escritos sem poder rodar o Qt no ambiente de desenvolvimento: usam só nomes
conferidos no código, e se algum falhar a mensagem diz o estado real.

O que SÓ estes testes provam:

- a posição do comando novo é a que o botão ＋ usa, em cada situação da seleção (uma linha, várias, só a âncora do último clique, só a linha atual, nada);
- criar o provisório põe um comando DESATIVADO na posição certa, seleciona a linha e NÃO salva, NÃO avisa a janela (`map_changed`) e NÃO entra no histórico;
- gravar o alvo no provisório também não avisa ninguém; só `confirmar_novo` o faz, UMA vez, com arquivo e histórico (e o Ctrl+Z o desfaz);
- `remover_novo` devolve o mapa idêntico, a seleção (pelo comando, não pelo número da linha) e a rolagem, e é seguro chamá-lo à toa ou depois da confirmação;
- chamada de dentro de um aviso do Qt (seleção mudou, foco saiu) a remoção espera o laço de eventos, para o clique do dono, que a tabela ainda está tratando,
  cair na linha que ele clicou e não na vizinha;
- a âncora da tabela (um número de linha) acompanha a saída da linha do provisório.

Marcador `isolado`: cada teste deste arquivo roda num PROCESSO PRÓPRIO, com tempo limite (ver test_main_window_smoke.py).
"""
import pytest

pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QItemSelectionModel, Qt  # noqa: E402

from automationstudio.command_editor import programas_conhecidos  # noqa: E402
from automationstudio.core import InputType, map_from_json  # noqa: E402
from automationstudio.project import ProjectManager  # noqa: E402
from automationstudio.teclado_aplicar import MENSAGEM_MUDOU  # noqa: E402
from testsupport.gui_helpers import processar_eventos  # noqa: E402

pytestmark = [pytest.mark.gui, pytest.mark.isolado]

_PASTA = "dados_reais"
ROTULO = "Adicionar comando"
TIPOS = [InputType.KEY, InputType.MOUSE_BUTTON, InputType.TEXT, InputType.APP_OPEN]
IDS_DOS_TIPOS = ["tecla", "botao-do-mouse", "texto", "aplicativo"]


# ------------------------------------------------------------------------------------------------ montagem
def _pasta(tmp_path):
    return tmp_path / _PASTA


def _abrir(abrir_janela, legacy_maps, tmp_path, prefixo: str):
    """A janela principal, mostrada, com SÓ o mapa real que começa por `prefixo` na pasta de dados, aberto no editor."""
    nome = next(n for n in legacy_maps if n.startswith(prefixo))
    ProjectManager(_pasta(tmp_path)).save_map(map_from_json(legacy_maps[nome]))
    janela = abrir_janela(pasta=_pasta(tmp_path))
    janela.show()
    processar_eventos(60)
    janela._select_map_by_name(nome)
    processar_eventos(120)
    assert janela._current_map is not None and janela._current_map.name == nome, "o mapa real não abriu no editor"
    assert janela.command_table._automation_map is janela._current_map, "a tabela não mostra o mapa aberto"
    return janela


def _focar(janela, linha: int, coluna: int = 0):
    """Seleciona a linha e dá o foco à tabela com a janela ATIVA, como o usuário que clica nela."""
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
    return tabela


def _foto(mapa) -> list[dict]:
    return [comando.to_dict() for comando in mapa.commands]


def _gravado(tmp_path, nome: str):
    """O mapa como está no ARQUIVO, lido por um gerenciador novo."""
    gerente = ProjectManager(_pasta(tmp_path))
    gerente.load_all()
    return gerente.maps[nome]


def _ids_selecionados(janela) -> list[str]:
    tabela = janela.command_table
    return [janela._current_map.commands[linha].id for linha in tabela._selected_rows()]


def _espiar(janela) -> list[str]:
    """Os `map_changed` que a tabela emite daqui em diante (cada um é um "o mapa mudou" para o arquivo e o histórico)."""
    emissoes: list[str] = []
    janela.command_table.map_changed.connect(lambda rotulo: emissoes.append(rotulo))
    return emissoes


def _nada_foi_avisado_nem_salvo(janela, tmp_path, nome, arquivo_antes, rotulo_do_desfazer, emissoes):
    """O que não pode mudar enquanto o comando novo é só provisório: nenhum `map_changed`, o histórico (o texto do desfazer) e o ARQUIVO."""
    assert emissoes == [], f"a janela foi avisada (arquivo e histórico) de um comando que ainda não existe: {emissoes}"
    assert janela.act_undo.text() == rotulo_do_desfazer, "o histórico ganhou um passo por causa do comando novo"
    assert _foto(_gravado(tmp_path, nome)) == arquivo_antes, "o arquivo mudou antes da confirmação"


# ================================================================================================ a posição
def test_a_posicao_do_comando_novo_e_a_do_botao_mais_em_cada_situacao_da_selecao(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path):
    janela = _abrir(abrir_janela, legacy_maps, tmp_path, "Click")
    tabela, mapa = janela.command_table, janela._current_map
    total = len(mapa.commands)
    assert total == 8, "o mapa real 'Click genshin' tem 8 comandos"
    pedidos: list[tuple] = []
    tabela.command_editor_requested.disconnect()      # sem a janela abrindo a barra lateral de verdade: só o que o botão pede
    tabela.command_editor_requested.connect(lambda comando, indice: pedidos.append((comando, indice)))

    def conferir(situacao: str, indice: int):
        pedidos.clear()
        tabela._add_command()   # o botão ＋
        assert pedidos == [(None, indice)], f"{situacao}: o botão pediu {pedidos}, e a regra manda {indice}"
        assert tabela.indice_de_insercao() == indice, situacao
        numero = (indice if 0 <= indice <= total else total) + 1
        assert janela.teclado.posicao_do_novo() == numero, f"{situacao}: o Insert abriria o seletor com o #{janela.teclado.posicao_do_novo()}, e o certo é #{numero}"

    _focar(janela, 3)
    conferir("uma linha selecionada (a 3)", 4)
    tabela._select_ids({mapa.commands[2].id, mapa.commands[5].id})
    conferir("duas linhas (a 2 e a 5): depois da MAIOR", 6)
    tabela.table.clearSelection()
    tabela._selection_anchor_row = 6
    conferir("sem seleção, com a âncora do último clique (a 6)", 7)
    tabela._selection_anchor_row = None
    tabela.table.selectionModel().setCurrentIndex(tabela.table.model().index(2, 0), QItemSelectionModel.NoUpdate)
    conferir("sem seleção nem âncora, com a linha atual (a 2)", 3)
    tabela.table.clearSelection()
    tabela.table.setCurrentItem(None)
    conferir("nada", -1)


def test_sem_mapa_aberto_o_insert_nao_age_e_a_porta_do_comando_novo_recusa(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela = _abrir(abrir_janela, legacy_maps, tmp_path, "Click")
    teclado = janela.teclado
    monkeypatch.setattr(teclado, "_mapa", lambda: None)
    assert teclado.posicao_do_novo() is None, "sem mapa o Insert não pode abrir o seletor (a tecla segue o caminho dela)"
    for chamada in (lambda: teclado.criar_novo(InputType.KEY), lambda: teclado.abrir_barra_de_novo(), lambda: teclado.confirmar_novo(ROTULO)):
        with pytest.raises(RuntimeError):
            chamada()
    teclado.remover_novo()   # à toa: não faz nada e não estoura


# ================================================================================================ criar o provisório
@pytest.mark.parametrize("tipo", TIPOS, ids=IDS_DOS_TIPOS)
def test_criar_novo_poe_o_provisorio_desativado_no_lugar_do_botao_sem_salvar_nem_avisar_nem_entrar_no_historico(
        tipo, sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path):
    janela = _abrir(abrir_janela, legacy_maps, tmp_path, "Click")
    mapa, tabela = janela._current_map, janela.command_table
    nome, antes = mapa.name, _foto(mapa)
    arquivo_antes, rotulo = _foto(_gravado(tmp_path, nome)), janela.act_undo.text()
    emissoes = _espiar(janela)
    _focar(janela, 3)
    ficha = janela.teclado.criar_novo(tipo)
    processar_eventos(40)
    assert ficha.indice == 4 and ficha.tipo == tipo, f"a ficha do provisório: {ficha}"
    novo = mapa.commands[4]
    assert novo.type == tipo and novo.enabled is False, "o provisório fica DESATIVADO até a confirmação"
    assert len(mapa.commands) == len(antes) + 1 and tabela.table.rowCount() == len(mapa.commands), "o mapa e a tabela ganharam uma linha"
    assert _foto(mapa)[:4] == antes[:4] and _foto(mapa)[5:] == antes[4:], "os outros comandos continuam como estavam, cada um no seu lugar"
    assert tabela.table.currentRow() == 4 and janela.teclado.quantas_linhas_selecionadas() == 1, "a linha nova fica selecionada e atual"
    assert novo.start == pytest.approx(mapa.commands[3].effective_end), "começa onde o anterior termina (a regra da barra lateral)"
    if tipo == InputType.TEXT:
        assert ficha.texto == "", "o editor do comando de texto abre vazio (o texto-padrão do provisório não vale como resposta)"
    if tipo == InputType.APP_OPEN:
        assert ficha.alvo == programas_conhecidos()[0][1], "o aplicativo-padrão é o primeiro da lista de programas conhecidos"
    _nada_foi_avisado_nem_salvo(janela, tmp_path, nome, arquivo_antes, rotulo, emissoes)


def _sem_posicao_escolhida(tabela) -> None:
    """Deixa a tabela sem seleção, sem linha atual e sem âncora: o `indice_de_insercao()` dá -1."""
    tabela.table.clearSelection()
    tabela.table.setCurrentItem(None)
    tabela._selection_anchor_row = None


def test_criar_novo_com_nada_selecionado_entra_no_fim_e_comeca_onde_o_ultimo_termina(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path):
    janela = _abrir(abrir_janela, legacy_maps, tmp_path, "Click")
    mapa, tabela = janela._current_map, janela.command_table
    total, fim_do_ultimo = len(mapa.commands), mapa.commands[-1].effective_end
    _sem_posicao_escolhida(tabela)
    ficha = janela.teclado.criar_novo(InputType.KEY)
    assert ficha.indice == total, f"sem posição escolhida o comando novo entra no fim da lista (#{total + 1}): {ficha}"
    assert mapa.commands[total].start == pytest.approx(fim_do_ultimo), "e começa onde o ÚLTIMO da lista termina, como o `save` da barra lateral faz"


def test_criar_novo_com_nada_selecionado_comeca_onde_o_ultimo_termina_mesmo_desativado(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path):
    """O caso que separa a regra certa (o fim do ÚLTIMO da lista, o `save` da barra lateral) da errada que a ficha trazia (o fim do MAPA,
    `latest_end()`, que não conta os desativados): com o último comando desativado os dois instantes diferem (0,864 e 0,755 no 'Click genshin')."""
    janela = _abrir(abrir_janela, legacy_maps, tmp_path, "Click")
    mapa, tabela = janela._current_map, janela.command_table
    ultimo = mapa.commands[-1]
    mapa.set_commands_enabled({ultimo.id}, False)
    total, fim_do_ultimo, fim_do_mapa = len(mapa.commands), ultimo.effective_end, mapa.latest_end()
    assert fim_do_mapa < fim_do_ultimo - 0.01, "o mapa de teste: sem o último, o fim do mapa vem antes do fim dele"
    tabela.refresh()
    _sem_posicao_escolhida(tabela)
    ficha = janela.teclado.criar_novo(InputType.KEY)
    assert ficha.indice == total
    assert mapa.commands[total].start == pytest.approx(fim_do_ultimo), "o comando novo começa depois do último da lista, desativado ou não"


def test_criar_novo_duas_vezes_e_erro_e_o_primeiro_continua_la(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path):
    janela = _abrir(abrir_janela, legacy_maps, tmp_path, "Click")
    mapa = janela._current_map
    _focar(janela, 3)
    janela.teclado.criar_novo(InputType.KEY)
    with pytest.raises(RuntimeError):
        janela.teclado.criar_novo(InputType.TEXT)
    assert len(mapa.commands) == 9 and sum(1 for c in mapa.commands if not c.enabled) == 1, "ficou UM provisório, o primeiro"
    assert mapa.commands[4].type == InputType.KEY


# ================================================================================================ gravar no provisório e confirmar
def test_gravar_o_alvo_no_provisorio_nao_avisa_ninguem(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path):
    janela = _abrir(abrir_janela, legacy_maps, tmp_path, "Click")
    mapa = janela._current_map
    nome, arquivo_antes, rotulo = mapa.name, _foto(_gravado(tmp_path, mapa.name)), janela.act_undo.text()
    emissoes = _espiar(janela)
    _focar(janela, 3)
    ficha = janela.teclado.criar_novo(InputType.KEY)
    janela.teclado.marcar(ficha.indice)
    resultado = janela.teclado.aplicar_alvo(ficha.indice, "Q", ROTULO)
    processar_eventos(40)
    janela.teclado.desmarcar()
    assert resultado.ok, resultado
    assert mapa.commands[4].target == "Q" and mapa.commands[4].enabled is False, "a tecla entrou no provisório, que continua desativado"
    _nada_foi_avisado_nem_salvo(janela, tmp_path, nome, arquivo_antes, rotulo, emissoes)


def test_gravar_num_comando_de_verdade_continua_avisando_a_janela_como_no_t3a(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path):
    """O contraponto: a guarda do provisório não pode ter calado também as gravações de sempre."""
    janela = _abrir(abrir_janela, legacy_maps, tmp_path, "Click")
    emissoes = _espiar(janela)
    _focar(janela, 0)
    janela.teclado.marcar(0)
    resultado = janela.teclado.aplicar_alvo(0, "G", "Editar tecla")
    processar_eventos(40)
    janela.teclado.desmarcar()
    assert resultado.ok and emissoes == ["Editar tecla"] and janela._current_map.commands[0].target == "G"
    assert janela.act_undo.text() == "↶ Desfazer: Editar tecla"


def test_confirmar_novo_ativa_avisa_uma_vez_grava_o_arquivo_e_o_ctrl_z_desfaz(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path):
    janela = _abrir(abrir_janela, legacy_maps, tmp_path, "Click")
    mapa = janela._current_map
    nome, antes = mapa.name, _foto(mapa)
    emissoes = _espiar(janela)
    _focar(janela, 3)
    ficha = janela.teclado.criar_novo(InputType.KEY)
    janela.teclado.marcar(ficha.indice)
    assert janela.teclado.aplicar_alvo(ficha.indice, "Q", ROTULO).ok
    janela.teclado.desmarcar()
    resultado = janela.teclado.confirmar_novo(ROTULO)
    processar_eventos(60)
    assert resultado.ok, resultado
    assert emissoes == [ROTULO], f"a confirmação avisa a janela UMA vez: {emissoes}"
    atual = janela._current_map
    assert len(atual.commands) == 9 and atual.commands[4].enabled is True and atual.commands[4].target == "Q" and atual.commands[4].type == InputType.KEY
    assert janela.act_undo.text() == f"↶ Desfazer: {ROTULO}"
    gravado = _gravado(tmp_path, nome)
    assert len(gravado.commands) == 9 and gravado.commands[4].enabled is True and gravado.commands[4].target == "Q", "o comando novo chegou ao arquivo"
    assert janela.command_table.table.currentRow() == 4 and janela.teclado.quantas_linhas_selecionadas() == 1, "o comando novo continua selecionado"
    janela.act_undo.trigger()
    processar_eventos(60)
    assert _foto(janela._current_map) == antes, "o Ctrl+Z leva o comando novo embora e devolve o mapa de antes"


def test_a_confirmacao_recusada_nao_avisa_e_o_provisorio_fica_para_o_remover(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path):
    janela = _abrir(abrir_janela, legacy_maps, tmp_path, "Click")
    mapa = janela._current_map
    antes = _foto(mapa)
    emissoes = _espiar(janela)
    _focar(janela, 3)
    janela.teclado.criar_novo(InputType.KEY)
    mapa.commands[4].target = ""   # o que o modelo não valida: uma tecla vazia
    resultado = janela.teclado.confirmar_novo(ROTULO)
    assert not resultado.ok and resultado.mensagem, "o modelo recusa o comando inválido"
    assert emissoes == [] and mapa.commands[4].enabled is False, "recusado: nada avisado e o provisório continua desativado"
    janela.teclado.remover_novo()
    processar_eventos(40)
    assert _foto(janela._current_map) == antes, "quem recebeu a recusa remove o provisório e o mapa volta idêntico"


def test_confirmar_com_o_mapa_trocado_e_recusado_com_a_frase_de_que_a_lista_mudou(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path, monkeypatch):
    janela = _abrir(abrir_janela, legacy_maps, tmp_path, "Click")
    _focar(janela, 3)
    janela.teclado.criar_novo(InputType.KEY)
    monkeypatch.setattr(janela.teclado, "_mapa", lambda: None)
    resultado = janela.teclado.confirmar_novo(ROTULO)
    assert not resultado.ok and resultado.mensagem == MENSAGEM_MUDOU


def test_remover_depois_de_confirmar_nao_apaga_o_comando_confirmado(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path):
    janela = _abrir(abrir_janela, legacy_maps, tmp_path, "Click")
    _focar(janela, 3)
    janela.teclado.criar_novo(InputType.KEY)
    assert janela.teclado.confirmar_novo(ROTULO).ok
    processar_eventos(40)
    janela.teclado.remover_novo()   # um Esc que chega tarde
    processar_eventos(40)
    assert len(janela._current_map.commands) == 9 and janela._current_map.commands[4].enabled is True


def test_confirmar_sem_comando_novo_e_erro(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path):
    janela = _abrir(abrir_janela, legacy_maps, tmp_path, "Click")
    with pytest.raises(RuntimeError):
        janela.teclado.confirmar_novo(ROTULO)


# ================================================================================================ remover o provisório
@pytest.mark.parametrize("selecao", ["uma", "duas", "nenhuma"])
def test_remover_novo_devolve_o_mapa_a_tabela_e_a_selecao_como_estavam(selecao, sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path):
    janela = _abrir(abrir_janela, legacy_maps, tmp_path, "Click")
    mapa, tabela = janela._current_map, janela.command_table
    nome = mapa.name
    if selecao == "uma":
        _focar(janela, 3)
    elif selecao == "duas":
        _focar(janela, 2)
        tabela._select_ids({mapa.commands[2].id, mapa.commands[5].id})
    else:
        tabela.table.clearSelection()
        tabela.table.setCurrentItem(None)
        tabela._selection_anchor_row = None
    antes, ids_antes = _foto(mapa), sorted(_ids_selecionados(janela))
    arquivo_antes, rotulo = _foto(_gravado(tmp_path, nome)), janela.act_undo.text()
    emissoes = _espiar(janela)
    janela.teclado.criar_novo(InputType.TEXT)
    assert len(mapa.commands) == len(antes) + 1
    janela.teclado.remover_novo()
    processar_eventos(60)
    assert _foto(janela._current_map) == antes, "o mapa volta IDÊNTICO ao de antes do comando novo"
    assert tabela.table.rowCount() == len(antes), "a tabela também"
    assert sorted(_ids_selecionados(janela)) == ids_antes, f"a seleção volta aos mesmos comandos ({selecao}): {ids_antes}"
    _nada_foi_avisado_nem_salvo(janela, tmp_path, nome, arquivo_antes, rotulo, emissoes)
    janela.teclado.remover_novo()   # à toa, de novo
    assert _foto(janela._current_map) == antes


def test_remover_novo_preserva_a_rolagem_da_tabela_grande_e_a_linha_selecionada(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path):
    janela = _abrir(abrir_janela, legacy_maps, tmp_path, "Flins")
    mapa = janela._current_map
    assert len(mapa.commands) > 900
    tabela = _focar(janela, 600)
    barra = tabela.verticalScrollBar()
    assert barra.value() > 0, "a linha escolhida precisa estar longe do topo para o teste valer"
    antes, id_antes = barra.value(), mapa.commands[600].id
    janela.teclado.criar_novo(InputType.KEY)
    processar_eventos(40)
    janela.teclado.remover_novo()
    processar_eventos(60)
    assert abs(barra.value() - antes) <= tabela.rowHeight(600), f"a rolagem não voltou: antes={antes} depois={barra.value()}"
    assert _ids_selecionados(janela) == [id_antes], "a seleção voltou ao mesmo comando"
    assert len(janela._current_map.commands) == 933


def test_remover_novo_dentro_de_um_aviso_do_qt_espera_o_laco_de_eventos(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path):
    janela = _abrir(abrir_janela, legacy_maps, tmp_path, "Click")
    mapa = janela._current_map
    antes = _foto(mapa)
    _focar(janela, 3)
    janela.teclado.criar_novo(InputType.KEY)
    with janela.teclado._numa_notificacao():
        janela.teclado.remover_novo()
        assert len(mapa.commands) == 9 and mapa.commands[4].enabled is False, "dentro do aviso nada foi removido ainda"
        assert janela.command_table.table.rowCount() == 9
    processar_eventos(60)
    assert _foto(janela._current_map) == antes and janela.command_table.table.rowCount() == 8, "depois do aviso, no laço de eventos, a remoção acontece"


def test_o_clique_em_outra_linha_que_descarta_o_provisorio_cai_na_linha_clicada_e_nao_na_vizinha(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path):
    """O caso real do dono: com o comando novo em edição ele clica em OUTRA linha. A tabela trata o clique (`_select_clicked_row`): limpa a seleção (o aviso
    que descarta a edição e pede a remoção do provisório) e DEPOIS seleciona a linha clicada pelo número dela. Se a remoção acontecesse dentro do aviso, as
    linhas de baixo subiriam um número e a seleção cairia na vizinha da clicada."""
    janela = _abrir(abrir_janela, legacy_maps, tmp_path, "Click")
    mapa, tabela = janela._current_map, janela.command_table
    antes = _foto(mapa)
    id_clicado = mapa.commands[6].id          # o comando que o dono vai clicar; com o provisório na 4 ele passa a ser a linha 7
    _focar(janela, 3)
    janela.teclado.criar_novo(InputType.KEY)
    assert mapa.commands[7].id == id_clicado, "o provisório empurrou o comando clicado para a linha 7"
    pedidas = []

    def descartar_ao_limpar_a_selecao(*_):
        if janela.teclado._provisorio is not None and not pedidas:
            pedidas.append(True)
            with janela.teclado._numa_notificacao():   # o que o `selecao_mudou` da ligação faz quando o Cancelar chega
                janela.teclado.remover_novo()

    tabela.table.itemSelectionChanged.connect(descartar_ao_limpar_a_selecao)
    tabela._select_clicked_row(7, Qt.NoModifier)
    processar_eventos(60)
    assert pedidas, "o teste não provocou o descarte"
    assert _foto(janela._current_map) == antes, "o provisório saiu e o mapa voltou idêntico"
    assert _ids_selecionados(janela) == [id_clicado], f"a seleção caiu em {_ids_selecionados(janela)} e o dono clicou em {id_clicado}"
    assert tabela.table.currentRow() == 6 and tabela._selection_anchor_row == 6, "a linha atual e a âncora acompanham o comando clicado (agora na 6)"


@pytest.mark.parametrize("ancora, esperada", [(2, 2), (4, None), (7, 6)], ids=["antes-do-provisorio", "na-linha-dele", "depois-dele"])
def test_a_ancora_da_tabela_acompanha_a_saida_da_linha_do_provisorio(ancora, esperada, sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path):
    janela = _abrir(abrir_janela, legacy_maps, tmp_path, "Click")
    tabela = janela.command_table
    _focar(janela, 3)
    janela.teclado.criar_novo(InputType.KEY)
    tabela._selection_anchor_row = ancora
    janela.teclado.remover_novo()
    processar_eventos(40)
    assert tabela._selection_anchor_row == esperada, f"âncora {ancora} antes da remoção: ficou {tabela._selection_anchor_row}, o certo é {esperada}"


# ================================================================================================ a barra lateral
def test_abrir_barra_de_novo_pede_o_mesmo_lugar_do_botao_mais_e_nao_cria_nada(sem_erro_do_teclado, abrir_janela, legacy_maps, tmp_path):
    janela = _abrir(abrir_janela, legacy_maps, tmp_path, "Click")
    mapa, tabela = janela._current_map, janela.command_table
    antes = _foto(mapa)
    pedidos: list[tuple] = []
    tabela.command_editor_requested.disconnect()      # sem a janela abrindo a barra lateral de verdade: só o que é pedido
    tabela.command_editor_requested.connect(lambda comando, indice: pedidos.append((comando, indice)))
    _focar(janela, 5)
    janela.teclado.abrir_barra_de_novo()
    tabela._add_command()
    assert pedidos == [(None, 6), (None, 6)], f"a barra lateral do B e a do botão ＋ pedem o mesmo lugar: {pedidos}"
    assert _foto(janela._current_map) == antes and janela.teclado._provisorio is None, "abrir a barra lateral não cria nenhum comando"
