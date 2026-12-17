"""A ligação da edição pelo teclado com a janela principal e com a tabela, conferida no código-fonte (25.9, T3a; ficha T3-2, T3-5, T3-9, T3-11).

Os testes de janela (tests/gui/test_teclado_janela.py) provam o COMPORTAMENTO, mas só rodam com o PySide6 de verdade (no Actions). Este arquivo
roda em qualquer lugar e protege a ligação em si: se numa fusão de ramos ou numa refatoração alguma peça sumir, o teste diz qual. O que ele
cobra:

- `MainWindow.__init__` cria `self.teclado = TecladoDaJanela(self)` DEPOIS de a tabela e a barra de status existirem (a janela do teclado
  escreve na barra e filtra a tabela);
- o Esc do aplicativo (`MainWindow.eventFilter`, que roda antes de qualquer filtro de widget) CEDE enquanto há uma edição: sem isso, cancelar
  uma edição com Esc também voltaria de página (T3-9);
- `CommandTableWidget.editar_celula_atual` existe e o Enter antigo da tabela passa por ela (a F2 e o Enter são o mesmo caminho: T3-11);
- `TecladoDaJanela` oferece TODOS os métodos da `Porta` que a ligação (`teclado_ligacao.py`) chama: uma porta incompleta só falharia na hora de
  uma tecla, com o Qt de verdade;
- o filtro de eventos é instalado na tabela (T3-2) e a janela do teclado NUNCA abre um laço aninhado (`exec`): a janela do programa é
  `open()` não bloqueante (T3-5), porque um laço dentro do filtro reentraria no controlador.

O verificador (as funções `_...` abaixo) é testado à parte com trechos sintéticos (controles negativo e positivo): sem eles um teste "falharia"
por qualquer motivo, inclusive por o verificador não achar o método.
"""
import ast
import os
import pathlib

ROOT = pathlib.Path(os.environ.get("AS_ROOT") or pathlib.Path(__file__).resolve().parents[2])
PACOTE = ROOT / "automationstudio"
JANELA = PACOTE / "main_window.py"
TABELA = PACOTE / "command_editor.py"
TECLADO_UI = PACOTE / "teclado_ui.py"
LIGACAO = PACOTE / "teclado_ligacao.py"


# ------------------------------------------------------------------------------------------------ o verificador
def _classe(fonte: str, nome: str):
    return next((no for no in ast.walk(ast.parse(fonte)) if isinstance(no, ast.ClassDef) and no.name == nome), None)


def _metodo(fonte: str, classe: str, nome: str):
    alvo = _classe(fonte, classe)
    return next((item for item in (alvo.body if alvo is not None else ()) if isinstance(item, ast.FunctionDef) and item.name == nome), None)


def _metodos(fonte: str, classe: str) -> set[str]:
    """Os nomes dos métodos definidos no corpo da classe (vazio se a classe não existe)."""
    alvo = _classe(fonte, classe)
    return {item.name for item in (alvo.body if alvo is not None else ()) if isinstance(item, ast.FunctionDef)}


def _nome_pontuado(no) -> str | None:
    """"self.teclado.editando" para o acesso `self.teclado.editando`; None se `no` não é uma cadeia de atributos que parte de um nome."""
    partes = []
    while isinstance(no, ast.Attribute):
        partes.append(no.attr)
        no = no.value
    if not isinstance(no, ast.Name):
        return None
    return ".".join([no.id, *reversed(partes)])


def _nome_da_chamada(no) -> str | None:
    return _nome_pontuado(no.func) if isinstance(no, ast.Call) else None


def _chamadas(no) -> set[str]:
    return {nome for sub in ast.walk(no) if (nome := _nome_da_chamada(sub)) is not None}


def _linha_da_criacao(fonte: str, atributo: str, classe: str) -> int | None:
    """A linha de `self.<atributo> = <classe>(self)` em `MainWindow.__init__`, ou None."""
    metodo = _metodo(fonte, "MainWindow", "__init__")
    for no in ast.walk(metodo) if metodo is not None else ():
        if (isinstance(no, ast.Assign) and isinstance(no.value, ast.Call) and isinstance(no.value.func, ast.Name)
                and no.value.func.id == classe and len(no.targets) == 1 and _nome_pontuado(no.targets[0]) == f"self.{atributo}"):
            return no.lineno
    return None


def _linha_da_chamada(fonte: str, nome: str) -> int | None:
    """A primeira linha, em `MainWindow.__init__`, que chama `nome` (como "self._build_status_bar"), ou None."""
    metodo = _metodo(fonte, "MainWindow", "__init__")
    linhas = [no.lineno for no in ast.walk(metodo) if _nome_da_chamada(no) == nome] if metodo is not None else []
    return min(linhas) if linhas else None


def _ramo_do_esc(fonte: str):
    """O primeiro `if` de `MainWindow.eventFilter` cujo teste fala da tecla `Key_Escape`; None se não há."""
    metodo = _metodo(fonte, "MainWindow", "eventFilter")
    for no in ast.walk(metodo) if metodo is not None else ():
        if isinstance(no, ast.If) and any(isinstance(sub, ast.Attribute) and sub.attr == "Key_Escape" for sub in ast.walk(no.test)):
            return no
    return None


_PERGUNTAS_DE_EDICAO = ("editando", "_teclado_editando")


def esc_cede_a_edicao(fonte: str) -> bool:
    """O ramo do Esc só vale quando NÃO há edição: o teste do `if` tem um `not` sobre uma chamada de `editando`/`_teclado_editando`."""
    ramo = _ramo_do_esc(fonte)
    if ramo is None:
        return False
    for no in ast.walk(ramo.test):
        if isinstance(no, ast.UnaryOp) and isinstance(no.op, ast.Not):
            if any(nome.rsplit(".", 1)[-1] in _PERGUNTAS_DE_EDICAO for nome in _chamadas(no.operand)):
                return True
    return False


def _instalacoes_do_filtro(fonte: str, classe: str) -> set[str]:
    """Os receptores de `.installEventFilter(...)` dentro da classe ("self._tabela.table"). Um apelido simples (`tabela = self._tabela.table`) é
    trocado pelo que ele guarda, senão o teste dependeria de o código escrever a cadeia inteira na hora de instalar."""
    alvo = _classe(fonte, classe)
    apelidos = {}
    for no in ast.walk(alvo) if alvo is not None else ():
        if isinstance(no, ast.Assign) and len(no.targets) == 1 and isinstance(no.targets[0], ast.Name):
            valor = _nome_pontuado(no.value)
            if valor is not None:
                apelidos[no.targets[0].id] = valor
    achados = set()
    for no in ast.walk(alvo) if alvo is not None else ():
        nome = _nome_da_chamada(no)
        if nome is not None and nome.endswith(".installEventFilter"):
            receptor = nome[: -len(".installEventFilter")]
            achados.add(apelidos.get(receptor, receptor))
    return achados


def _chama_exec(fonte: str) -> list[str]:
    """As chamadas `.exec(...)`/`.exec_(...)` do módulo: um laço de eventos aninhado."""
    return sorted({nome for no in ast.walk(ast.parse(fonte)) if (nome := _nome_da_chamada(no)) is not None and nome.rsplit(".", 1)[-1] in ("exec", "exec_")})


def _importa(fonte: str, modulo: str, nome: str) -> bool:
    """`from .<modulo> import <nome>` (import relativo do pacote)."""
    return any(isinstance(no, ast.ImportFrom) and no.level == 1 and no.module == modulo and any(a.name == nome for a in no.names)
               for no in ast.walk(ast.parse(fonte)))


# ------------------------------------------------------------------------------------------------ controles do verificador
_JANELA_SINTETICA = '''
from .teclado_ui import TecladoDaJanela

class MainWindow:
    def __init__(self):
        self._build_body()
        self._build_status_bar()
        self.teclado = TecladoDaJanela(self)

    def _teclado_editando(self):
        teclado = getattr(self, 'teclado', None)
        return teclado is not None and teclado.editando()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Resize:
            return False
        if event.type() == QEvent.KeyPress and event.key() == Qt.Key_Escape and {condicao}:
            self._voltar()
        return False
'''
_CEDE = "not self._teclado_editando()"


def test_o_verificador_acha_a_criacao_e_a_ordem_no_init():
    fonte = _JANELA_SINTETICA.format(condicao=_CEDE)
    assert _linha_da_criacao(fonte, "teclado", "TecladoDaJanela") == 8
    assert _linha_da_chamada(fonte, "self._build_body") == 6
    assert _linha_da_chamada(fonte, "self._build_status_bar") == 7
    assert _linha_da_criacao(fonte.replace("TecladoDaJanela(self)", "Outra(self)"), "teclado", "TecladoDaJanela") is None
    assert _linha_da_criacao(fonte.replace("self.teclado =", "self.outro ="), "teclado", "TecladoDaJanela") is None
    assert _linha_da_chamada(fonte.replace("self._build_body()", "pass"), "self._build_body") is None
    assert _linha_da_criacao("class Outra:\n    pass\n", "teclado", "TecladoDaJanela") is None


def test_o_verificador_ve_o_esc_ceder_e_nao_ceder():
    assert esc_cede_a_edicao(_JANELA_SINTETICA.format(condicao=_CEDE))
    assert esc_cede_a_edicao(_JANELA_SINTETICA.format(condicao="not self.teclado.editando()"))
    assert not esc_cede_a_edicao(_JANELA_SINTETICA.format(condicao="True")), "sem pergunta nenhuma o Esc não cede"
    assert not esc_cede_a_edicao(_JANELA_SINTETICA.format(condicao="self._teclado_editando()")), "sem o `not` o Esc só valeria durante a edição: o contrário"
    assert not esc_cede_a_edicao(_JANELA_SINTETICA.format(condicao="not self._outra_coisa()")), "um `not` sobre outra pergunta não conta"
    assert not esc_cede_a_edicao("class MainWindow:\n    def eventFilter(self, w, e):\n        return False\n"), "sem ramo do Esc"
    assert not esc_cede_a_edicao("class Outra:\n    pass\n")


def test_o_verificador_acha_os_metodos_os_filtros_e_os_exec():
    fonte = "class A:\n    def a(self): ...\n    def b(self):\n        self.t.table.installEventFilter(self)\n        x.exec()\n    c = 1\n"
    assert _metodos(fonte, "A") == {"a", "b"}
    assert _metodos(fonte, "B") == set()
    assert _instalacoes_do_filtro(fonte, "A") == {"self.t.table"}
    assert _instalacoes_do_filtro(fonte, "B") == set()
    com_apelido = "class A:\n    def a(self):\n        t = self.janela.table\n        t.installEventFilter(self)\n        e = Editor()\n        e.installEventFilter(self)\n"
    assert _instalacoes_do_filtro(com_apelido, "A") == {"self.janela.table", "e"}, "o apelido da tabela vale pelo que guarda; o de uma chamada fica como está"
    assert _chama_exec(fonte) == ["x.exec"]
    assert _chama_exec("a.b()\nc.execute()\n") == [], "`execute` não é `exec`"
    assert _chama_exec("d.exec_()\n") == ["d.exec_"]
    assert _importa(_JANELA_SINTETICA.format(condicao=_CEDE), "teclado_ui", "TecladoDaJanela")
    assert not _importa("import os\n", "teclado_ui", "TecladoDaJanela")
    assert not _importa("from teclado_ui import TecladoDaJanela\n", "teclado_ui", "TecladoDaJanela"), "o pacote usa import relativo"
    assert not _importa("from .outro import TecladoDaJanela\n", "teclado_ui", "TecladoDaJanela")
    assert not _importa("from .teclado_ui import Outra\n", "teclado_ui", "TecladoDaJanela")


# ------------------------------------------------------------------------------------------------ o código real
def _janela() -> str:
    return JANELA.read_text(encoding="utf-8")


def test_no_codigo_real_o_verificador_enxerga_o_ramo_do_esc_e_o_init():
    """Controle positivo contra o arquivo de verdade: se `eventFilter` ou `__init__` mudassem de forma e o verificador deixasse de achá-los, os
    testes abaixo passariam a falhar (ou, pior, a passar por não achar nada para conferir)."""
    assert _ramo_do_esc(_janela()) is not None, "MainWindow.eventFilter não tem o ramo do Esc"
    assert _linha_da_chamada(_janela(), "self._build_status_bar") is not None
    assert _linha_da_chamada(_janela(), "self._build_body") is not None


def test_a_janela_importa_a_janela_do_teclado_pelo_nome():
    assert _importa(_janela(), "teclado_ui", "TecladoDaJanela"), "main_window.py não faz `from .teclado_ui import TecladoDaJanela`"


def test_a_janela_cria_o_teclado_depois_da_tabela_e_da_barra_de_status():                                                # T3-2
    criacao = _linha_da_criacao(_janela(), "teclado", "TecladoDaJanela")
    assert criacao is not None, "MainWindow.__init__ não cria `self.teclado = TecladoDaJanela(self)`"
    corpo, barra = _linha_da_chamada(_janela(), "self._build_body"), _linha_da_chamada(_janela(), "self._build_status_bar")
    assert corpo is not None and corpo < criacao, "`self.teclado` é criado antes de a tabela existir (`_build_body`): não teria o que filtrar"
    assert barra is not None and barra < criacao, "`self.teclado` é criado antes de a barra de status existir: não teria onde escrever"


def test_o_esc_do_aplicativo_cede_enquanto_ha_edicao_pelo_teclado():                                                      # T3-9
    assert esc_cede_a_edicao(_janela()), "o ramo do Esc de MainWindow.eventFilter não tem `and not self._teclado_editando()`: cancelar uma edição voltaria de página"


def test_a_pergunta_da_janela_chega_ao_teclado():                                                                         # T3-9
    metodo = _metodo(_janela(), "MainWindow", "_teclado_editando")
    assert metodo is not None, "MainWindow não tem `_teclado_editando`"
    assert any(nome.rsplit(".", 1)[-1] == "editando" for nome in _chamadas(metodo)), "`_teclado_editando` não pergunta ao `teclado.editando()`"


def test_a_tabela_tem_editar_celula_atual_e_o_enter_antigo_passa_por_ela():                                                # T3-2 / T3-11
    fonte = TABELA.read_text(encoding="utf-8")
    assert _metodo(fonte, "CommandTableWidget", "editar_celula_atual") is not None, "CommandTableWidget não tem `editar_celula_atual`"
    filtro = _metodo(fonte, "CommandTableWidget", "eventFilter")
    assert filtro is not None and "self.editar_celula_atual" in _chamadas(filtro), "o Enter antigo da tabela não chama `editar_celula_atual`: F2 e Enter teriam dois caminhos"


def test_o_teclado_da_janela_oferece_toda_a_porta():
    """A `Porta` (a lista do que a ligação chama) lida do código-fonte, sem importar nada: um método a menos só falharia numa tecla, com o Qt."""
    porta = _metodos(LIGACAO.read_text(encoding="utf-8"), "Porta")
    assert porta >= {"marcar", "desmarcar", "dica", "aplicar_alvo", "suspender_atalhos", "ligar_relogio"}, f"o verificador não leu a Porta: {sorted(porta)}"
    assert TECLADO_UI.exists(), "automationstudio/teclado_ui.py não existe"
    oferece = _metodos(TECLADO_UI.read_text(encoding="utf-8"), "TecladoDaJanela")
    assert sorted(porta - oferece) == [], f"TecladoDaJanela não oferece o que a ligação chama: {sorted(porta - oferece)}"
    assert "editando" in oferece, "TecladoDaJanela não oferece `editando()` (a janela pergunta por ele)"


def test_o_filtro_de_eventos_e_instalado_na_tabela():                                                                      # T3-2
    instalacoes = _instalacoes_do_filtro(TECLADO_UI.read_text(encoding="utf-8"), "TecladoDaJanela")
    assert any(receptor.endswith(".table") for receptor in instalacoes), f"nenhum filtro na tabela de comandos: {sorted(instalacoes)}"


def test_o_teclado_da_janela_nunca_abre_um_laco_aninhado():                                                                 # T3-5
    achados = _chama_exec(TECLADO_UI.read_text(encoding="utf-8"))
    assert achados == [], f"teclado_ui.py chama {achados}: um laço aninhado dentro do filtro reentraria no controlador (use `open()`)"


def test_o_teclado_da_janela_registra_os_erros_no_log_de_execucao():                                                       # T3-13
    assert _importa(TECLADO_UI.read_text(encoding="utf-8"), "core", "_append_runtime_log"), "teclado_ui.py não importa `_append_runtime_log` (erro de Qt sem rastro)"


# ================================================================================================ T3b: o comando novo do Insert
# Ficha: md/FICHA_TECLADO_T3B_25_9.md (seções 4 e 10). O comportamento é provado com o Qt de verdade em tests/gui/test_teclado_inserir_janela.py;
# aqui ficam as ligações que um refatorador poderia desfazer sem nenhum teste de lógica perceber.
def _chamadas_da(no) -> list[str]:
    """TODAS as chamadas dentro de `no` (com repetição: `_chamadas` devolve um conjunto), "self._tabela.map_changed.emit" e afins."""
    return [nome for sub in ast.walk(no) if (nome := _nome_da_chamada(sub)) is not None]


def _avisos_da_janela(metodo) -> int:
    """Quantas chamadas `....map_changed.emit(...)` o método tem: cada uma é um "o mapa mudou" para o arquivo e o histórico."""
    return sum(1 for nome in _chamadas_da(metodo) if nome.endswith("map_changed.emit"))


def _avisa_so_se(metodo, condicao: str) -> bool:
    """TODA chamada `map_changed.emit` do método está no corpo de um `if` cujo teste cita `condicao`, e há pelo menos uma."""
    protegidas = set()
    for no in ast.walk(metodo):
        if isinstance(no, ast.If) and condicao in ast.unparse(no.test):
            for item in no.body:
                protegidas.update(id(sub) for sub in ast.walk(item) if (_nome_da_chamada(sub) or "").endswith("map_changed.emit"))
    todas = [id(sub) for sub in ast.walk(metodo) if (_nome_da_chamada(sub) or "").endswith("map_changed.emit")]
    return bool(todas) and all(i in protegidas for i in todas)


def _tem_o_with(metodo, contexto: str) -> bool:
    """O método tem um `with <contexto>:` (o contexto escrito como no código, "self._numa_notificacao()")."""
    return any(isinstance(no, ast.With) and any(ast.unparse(item.context_expr) == contexto for item in no.items) for no in ast.walk(metodo))


_METODOS_SINTETICOS = '''
class Janela:
    def grava(self, marca):
        if self._provisorio is None or self._provisorio.id != marca.id:
            self._tabela.map_changed.emit("x")
        self._tabela.refresh()

    def avisa_sempre(self):
        self._tabela.map_changed.emit("x")

    def avisa_fora_do_if(self, marca):
        if self._provisorio is None:
            self._tabela.map_changed.emit("x")
        self.outra.map_changed.emit("y")

    def avisa_no_else(self, marca):
        if self._provisorio is None:
            pass
        else:
            self._tabela.map_changed.emit("x")

    def avisa_duas_vezes(self):
        self._tabela.map_changed.emit("x")
        self._tabela.map_changed.emit("y")

    def nao_avisa(self):
        with self._numa_notificacao():
            self._ligacao.selecao_mudou()
        with self._outro():
            pass
'''


def test_o_verificador_conta_os_avisos_e_ve_quando_so_o_provisorio_se_cala():
    metodo = lambda nome: _metodo(_METODOS_SINTETICOS, "Janela", nome)  # noqa: E731
    assert _avisos_da_janela(metodo("grava")) == 1 and _avisos_da_janela(metodo("avisa_duas_vezes")) == 2
    assert _avisos_da_janela(metodo("nao_avisa")) == 0 and _avisos_da_janela(metodo("avisa_fora_do_if")) == 2
    assert _avisa_so_se(metodo("grava"), "_provisorio")
    assert not _avisa_so_se(metodo("grava"), "_outra_coisa"), "o `if` precisa falar da condição pedida"
    assert not _avisa_so_se(metodo("avisa_sempre"), "_provisorio"), "um aviso sem `if` não está protegido"
    assert not _avisa_so_se(metodo("avisa_fora_do_if"), "_provisorio"), "UM aviso desprotegido já basta para reprovar"
    assert not _avisa_so_se(metodo("avisa_no_else"), "_provisorio"), "o `else` é o contrário da condição: não conta"
    assert not _avisa_so_se(metodo("nao_avisa"), "_provisorio"), "sem nenhum aviso não há o que proteger: reprova, para o teste não passar no vazio"


def test_o_verificador_ve_o_with():
    metodo = _metodo(_METODOS_SINTETICOS, "Janela", "nao_avisa")
    assert _tem_o_with(metodo, "self._numa_notificacao()") and _tem_o_with(metodo, "self._outro()")
    assert not _tem_o_with(metodo, "self._numa_notificacao")   # o contexto é a CHAMADA
    assert not _tem_o_with(_metodo(_METODOS_SINTETICOS, "Janela", "grava"), "self._numa_notificacao()")


def test_a_porta_tem_os_cinco_metodos_do_comando_novo():                                                                      # T3b §4
    porta = _metodos(LIGACAO.read_text(encoding="utf-8"), "Porta")
    novos = {"posicao_do_novo", "criar_novo", "confirmar_novo", "remover_novo", "abrir_barra_de_novo"}
    assert novos <= porta, f"a Porta não tem {sorted(novos - porta)}"
    assert len(porta) == 26, f"a Porta tem {len(porta)} métodos, e a ficha do T3b fala em 26 (21 do T3a + 5): {sorted(porta)}"
    assert novos <= _metodos(TECLADO_UI.read_text(encoding="utf-8"), "TecladoDaJanela"), "a janela do teclado não oferece os cinco métodos do comando novo"


def test_so_a_confirmacao_do_comando_novo_avisa_a_janela():                                                                  # T3b-4
    """Criar, gravar no provisório e remover não podem salvar nem entrar no histórico: só o `confirmar_novo` emite `map_changed`, e UMA vez."""
    fonte = TECLADO_UI.read_text(encoding="utf-8")
    confirmar = _metodo(fonte, "TecladoDaJanela", "confirmar_novo")
    assert confirmar is not None and _avisos_da_janela(confirmar) == 1, "`confirmar_novo` tem de avisar a janela exatamente uma vez"
    for nome in ("criar_novo", "remover_novo", "_tirar_o_provisorio", "posicao_do_novo", "abrir_barra_de_novo", "_refazer_a_tabela_selecionando"):
        metodo = _metodo(fonte, "TecladoDaJanela", nome)
        assert metodo is not None, f"TecladoDaJanela não tem `{nome}`"
        assert _avisos_da_janela(metodo) == 0, f"`{nome}` avisa a janela (arquivo e histórico) antes da confirmação"


def test_gravar_no_provisorio_nao_avisa_a_janela():                                                                           # T3b-4
    gravar = _metodo(TECLADO_UI.read_text(encoding="utf-8"), "TecladoDaJanela", "_gravar")
    assert gravar is not None, "TecladoDaJanela não tem `_gravar`"
    assert _avisa_so_se(gravar, "_provisorio"), "`_gravar` avisa a janela também quando grava no provisório (um comando desativado iria para o arquivo e o histórico)"


def test_o_botao_e_o_insert_usam_a_mesma_regra_de_posicao():                                                                  # T3b-2
    tabela = TABELA.read_text(encoding="utf-8")
    adicionar = _metodo(tabela, "CommandTableWidget", "_add_command")
    assert adicionar is not None and "self.indice_de_insercao" in _chamadas(adicionar), "o botão ＋ não calcula a posição por `indice_de_insercao`"
    regra = _metodo(tabela, "CommandTableWidget", "indice_de_insercao")
    assert regra is not None and "indice_depois_da_selecao" in _chamadas(regra), "`indice_de_insercao` não usa a regra `indice_depois_da_selecao`"
    janela = TECLADO_UI.read_text(encoding="utf-8")
    for nome in ("_lugar_do_novo", "abrir_barra_de_novo"):
        metodo = _metodo(janela, "TecladoDaJanela", nome)
        assert metodo is not None and "self._tabela.indice_de_insercao" in _chamadas(metodo), f"`{nome}` não usa a posição do botão ＋ (`indice_de_insercao`)"
    for nome in ("posicao_do_novo", "criar_novo"):
        assert "self._lugar_do_novo" in _chamadas(_metodo(janela, "TecladoDaJanela", nome)), f"`{nome}` não passa por `_lugar_do_novo`"


def test_a_remocao_vinda_de_um_aviso_do_qt_e_adiada():                                                                        # T3b-9
    """O clique que muda a seleção ainda está sendo tratado pela tabela (que depois seleciona a linha pelo NÚMERO): tirar uma linha de cima no meio
    disso faria a seleção cair na vizinha. Por isso a remoção chamada de dentro de `selecao_mudou`/`perdeu_foco` espera o laço de eventos."""
    fonte = TECLADO_UI.read_text(encoding="utf-8")
    remover = _metodo(fonte, "TecladoDaJanela", "remover_novo")
    assert remover is not None and "QTimer.singleShot" in _chamadas(remover), "`remover_novo` não adia a remoção para o laço de eventos"
    chamadas = _chamadas(remover)
    assert "partial" in chamadas and "self._tirar_o_provisorio" in chamadas, "`remover_novo` tem de chamar `_tirar_o_provisorio` agora (fora de um aviso) e adiá-lo (dentro de um)"
    assert _metodo(fonte, "TecladoDaJanela", "_numa_notificacao") is not None, "TecladoDaJanela não tem `_numa_notificacao`"
    for nome in ("_selecao_mudou", "_foco_mudou"):
        metodo = _metodo(fonte, "TecladoDaJanela", nome)
        assert metodo is not None and _tem_o_with(metodo, "self._numa_notificacao()"), f"`{nome}` não marca que está dentro de um aviso do Qt (`with self._numa_notificacao():`)"


# ================================================================================================ T3b, camada 5b: a ligação do Insert
# Ficha: md/FICHA_TECLADO_T3B_25_9.md (T3b-4, T3b-7, T3b-12 e a seção 11, A6). O comportamento é provado sem Qt em tests/unit/test_teclado_ligacao.py (a
# porta falsa, o controlador de verdade e uma varredura de sequências); aqui ficam as ligações de CÓDIGO que um refatorador poderia desfazer e que a
# varredura só pegaria por sorte: quem confirma, quem remove, e o que o erro pode (e não pode) chamar.
def _tabela_de_tratamento(fonte: str, nome: str) -> dict[str, str]:
    """O dicionário de módulo `nome` (`{Efeito: "metodo"}`) lido do código: o nome da classe do efeito -> o do método que o trata."""
    for no in ast.parse(fonte).body:
        if isinstance(no, ast.AnnAssign):
            alvo, valor = no.target, no.value
        elif isinstance(no, ast.Assign) and len(no.targets) == 1:
            alvo, valor = no.targets[0], no.value
        else:
            continue
        if isinstance(alvo, ast.Name) and alvo.id == nome and isinstance(valor, ast.Dict):
            return {chave.id: v.value for chave, v in zip(valor.keys, valor.values) if isinstance(chave, ast.Name) and isinstance(v, ast.Constant)}
    return {}


def _alcanca(fonte: str, classe: str, inicio: str, alvo: str) -> bool:
    """O método `inicio` da classe chama `alvo` (escrito como no código, "self._porta.remover_novo"), direto ou por outro método da MESMA classe
    (`self.<metodo>(...)`, em qualquer profundidade). Um método auxiliar não esconde a chamada."""
    metodos = _metodos(fonte, classe)
    vistos, fila = set(), [inicio]
    while fila:
        nome = fila.pop()
        if nome in vistos:
            continue
        vistos.add(nome)
        metodo = _metodo(fonte, classe, nome)
        if metodo is None:
            continue
        chamadas = _chamadas(metodo)
        if alvo in chamadas:
            return True
        fila.extend(c[len("self."):] for c in chamadas if c.startswith("self.") and c.count(".") == 1 and c[len("self."):] in metodos)
    return False


def _chamadores(fonte: str, classe: str, alvo: str) -> list[str]:
    """Os métodos da classe que chamam `alvo` DIRETAMENTE, em ordem alfabética."""
    return sorted(nome for nome in _metodos(fonte, classe) if alvo in _chamadas(_metodo(fonte, classe, nome)))


def _chamadas_da_porta_sem_guarda(metodo) -> list[str]:
    """As chamadas `self._porta.*` do método que não estão dentro de um `lambda` (que `_tentar` roda protegido) nem do corpo de um `try`: se uma
    delas levantar, a exceção escapa para o Qt."""
    achados: list[str] = []

    def visitar(no, protegido: bool) -> None:
        nome = _nome_da_chamada(no)
        if nome is not None and nome.startswith("self._porta.") and not protegido:
            achados.append(nome)
        if isinstance(no, ast.Try):
            for filho in no.body:
                visitar(filho, True)
            for filho in (*no.handlers, *no.orelse, *no.finalbody):
                visitar(filho, protegido)
            return
        for filho in ast.iter_child_nodes(no):
            visitar(filho, protegido or isinstance(no, ast.Lambda))

    visitar(metodo, False)
    return achados


def _emite_no_finally(metodo) -> bool:
    """O método tem uma chamada `....map_changed.emit(...)` dentro do `finally` de um `try`."""
    return any(isinstance(no, ast.Try) and any((_nome_da_chamada(sub) or "").endswith("map_changed.emit") for item in no.finalbody for sub in ast.walk(item))
               for no in ast.walk(metodo))


_FONTE_SINTETICA_DA_LIGACAO = '''
_TRATAMENTO = {Marcar: "_marcar", Desmarcar: "_fim", Cancelar: "_fim"}
_OUTRA: dict[type, str] = {Dica: "_dica"}


class Ligacao:
    def _fim(self):
        self._acabar()

    def _acabar(self):
        self._porta.remover_novo()

    def _sem_o_remover(self):
        self._porta.desmarcar()

    def _por_dois_saltos(self):
        self._ajuda()

    def _ajuda(self):
        self._acabar()

    def _protegida(self):
        self._tentar("x", lambda: self._porta.bip())
        try:
            self._porta.dica("a")
        except Exception:
            self._porta.limpar_dica()
        finally:
            self._porta.desmarcar()

    def _solta(self):
        self._porta.bip()
        self._porta.dica("b")
        for x in (1, 2):
            self._porta.marcar(x)

    def _confirma(self):
        self._porta.confirmar_novo("x")
        self._tentar("y", lambda: self._porta.confirmar_novo("z"))
'''

_FONTE_SINTETICA_DA_JANELA = '''
class Janela:
    def com_finally(self):
        try:
            self._refazer()
        finally:
            self._tabela.map_changed.emit("x")

    def sem_finally(self):
        self._refazer()
        self._tabela.map_changed.emit("x")

    def no_try_mas_nao_no_finally(self):
        try:
            self._tabela.map_changed.emit("x")
        finally:
            self._refazer()

    def so_no_except(self):
        try:
            self._refazer()
        except Exception:
            self._tabela.map_changed.emit("x")
'''


def test_o_verificador_le_a_tabela_de_tratamento_e_segue_os_metodos_auxiliares():
    assert _tabela_de_tratamento(_FONTE_SINTETICA_DA_LIGACAO, "_TRATAMENTO") == {"Marcar": "_marcar", "Desmarcar": "_fim", "Cancelar": "_fim"}
    assert _tabela_de_tratamento(_FONTE_SINTETICA_DA_LIGACAO, "_OUTRA") == {"Dica": "_dica"}, "a tabela anotada (`x: dict[...] = {...}`) também se lê"
    assert _tabela_de_tratamento(_FONTE_SINTETICA_DA_LIGACAO, "_NAO_EXISTE") == {}
    alcanca = lambda inicio: _alcanca(_FONTE_SINTETICA_DA_LIGACAO, "Ligacao", inicio, "self._porta.remover_novo")  # noqa: E731
    assert alcanca("_acabar") and alcanca("_fim"), "direto e por um método auxiliar"
    assert alcanca("_por_dois_saltos"), "por dois saltos"
    assert not alcanca("_sem_o_remover"), "um método que não chega à chamada reprova"
    assert not alcanca("_nao_existe"), "um método que não existe reprova (o teste não passa no vazio)"
    assert _chamadores(_FONTE_SINTETICA_DA_LIGACAO, "Ligacao", "self._porta.remover_novo") == ["_acabar"]
    assert _chamadores(_FONTE_SINTETICA_DA_LIGACAO, "Ligacao", "self._acabar") == ["_ajuda", "_fim"]
    assert _chamadores(_FONTE_SINTETICA_DA_LIGACAO, "Ligacao", "self._porta.confirmar_novo") == ["_confirma"], "um método só, mesmo com duas chamadas"


def test_o_verificador_ve_a_chamada_da_porta_sem_guarda():
    metodo = lambda nome: _metodo(_FONTE_SINTETICA_DA_LIGACAO, "Ligacao", nome)  # noqa: E731
    assert _chamadas_da_porta_sem_guarda(metodo("_solta")) == ["self._porta.bip", "self._porta.dica", "self._porta.marcar"]
    assert _chamadas_da_porta_sem_guarda(metodo("_confirma")) == ["self._porta.confirmar_novo"], "a do `lambda` é protegida, a direta não"
    assert _chamadas_da_porta_sem_guarda(metodo("_protegida")) == ["self._porta.limpar_dica", "self._porta.desmarcar"], (
        "só o corpo do `try` e o `lambda` protegem: o `except` e o `finally` são desprotegidos")
    assert _chamadas_da_porta_sem_guarda(metodo("_sem_o_remover")) == ["self._porta.desmarcar"]
    assert _chamadas_da_porta_sem_guarda(metodo("_fim")) == []


def test_o_verificador_ve_o_aviso_no_finally():
    metodo = lambda nome: _metodo(_FONTE_SINTETICA_DA_JANELA, "Janela", nome)  # noqa: E731
    assert _emite_no_finally(metodo("com_finally"))
    assert not _emite_no_finally(metodo("sem_finally"))
    assert not _emite_no_finally(metodo("no_try_mas_nao_no_finally")), "o aviso no corpo do `try` não é o do `finally`"
    assert not _emite_no_finally(metodo("so_no_except"))


def test_so_o_fim_da_edicao_confirma_o_comando_novo():                                                                       # T3b-4, T3b-7
    """UM método confirma (`_acabar_o_novo`) e só dois caminhos chegam a ele (o fim da edição e o descarte na criação): nenhum tratamento de efeito, de
    erro ou de tecla cria um comando por conta própria."""
    fonte = LIGACAO.read_text(encoding="utf-8")
    assert _chamadores(fonte, "LigacaoDoTeclado", "self._porta.confirmar_novo") == ["_acabar_o_novo"], "quem confirma o comando novo"
    assert _chamadores(fonte, "LigacaoDoTeclado", "self._acabar_o_novo") == ["_descartando", "_fim_da_edicao"], "quem encerra o comando novo"


def test_toda_saida_do_comando_novo_que_nao_confirma_remove_o_provisorio():                                                  # T3b-4, T3b-12
    fonte = LIGACAO.read_text(encoding="utf-8")
    tratamento = _tabela_de_tratamento(fonte, "_TRATAMENTO")
    assert tratamento.get("Cancelar") == "_fim_da_edicao" and tratamento.get("Desmarcar") == "_fim_da_edicao", (
        f"o Desmarcar e o Cancelar do controlador não vão os dois para `_fim_da_edicao`: {tratamento}")
    assert _alcanca(fonte, "LigacaoDoTeclado", "_acabar_o_novo", "self._porta.confirmar_novo"), "`_acabar_o_novo` não confirma"
    for saida in ("_acabar_o_novo", "_fim_da_edicao", "_descartando", "_falhou"):
        assert _alcanca(fonte, "LigacaoDoTeclado", saida, "self._porta.remover_novo"), (
            f"`{saida}` não chega a `Porta.remover_novo`: sobraria um comando provisório (desativado) no mapa")


def test_o_fim_da_edicao_e_o_descarte_passam_pelo_encerramento_do_comando_novo():                                            # T3b-4
    fonte = LIGACAO.read_text(encoding="utf-8")
    for saida in ("_fim_da_edicao", "_descartando"):
        assert "self._acabar_o_novo" in _chamadas(_metodo(fonte, "LigacaoDoTeclado", saida)), f"`{saida}` não chama `_acabar_o_novo`"


def test_a_limpeza_do_erro_nao_deixa_a_porta_levantar_de_novo():                                                             # T3-13, T3b-12
    """O `_falhou` é o último recurso: uma chamada à porta sem guarda ali, e uma exceção escaparia para o filtro de eventos do Qt."""
    falhou = _metodo(LIGACAO.read_text(encoding="utf-8"), "LigacaoDoTeclado", "_falhou")
    assert falhou is not None, "LigacaoDoTeclado não tem `_falhou`"
    assert _chamadas_da_porta_sem_guarda(falhou) == [], "`_falhou` chama a porta sem `_tentar` nem `try`"


def test_remover_novo_diz_se_havia_um_provisorio_na_porta_e_na_janela():                                                   # A6
    """A ligação conclui "a mudança foi gravada" quando a confirmação estoura e `remover_novo` responde que não havia provisório: o `bool` é parte do contrato."""
    ligacao = _metodo(LIGACAO.read_text(encoding="utf-8"), "Porta", "remover_novo")
    assert ligacao is not None and ligacao.returns is not None and ast.unparse(ligacao.returns) == "bool", "`Porta.remover_novo` não devolve `bool`"
    janela = _metodo(TECLADO_UI.read_text(encoding="utf-8"), "TecladoDaJanela", "remover_novo")
    assert janela is not None and janela.returns is not None and ast.unparse(janela.returns) == "bool", "`TecladoDaJanela.remover_novo` não devolve `bool`"
    devolvidos = {ast.unparse(no.value) for no in ast.walk(janela) if isinstance(no, ast.Return) and no.value is not None}
    assert {"True", "False"} <= devolvidos, f"`remover_novo` da janela tem de devolver True (havia) e False (não havia): {sorted(devolvidos)}"


def test_a_confirmacao_da_janela_avisa_o_mapa_mesmo_se_a_tabela_falhar():                                                  # A6
    """Depois que o comando foi ativado, o `map_changed` (arquivo e histórico) sai num `finally`: se refazer a tabela estourar, o comando existe e
    a ligação diz "gravada"; sem o aviso ele existiria sem estar no arquivo nem no histórico."""
    confirmar = _metodo(TECLADO_UI.read_text(encoding="utf-8"), "TecladoDaJanela", "confirmar_novo")
    assert confirmar is not None and _avisos_da_janela(confirmar) == 1, "`confirmar_novo` tem de avisar a janela exatamente uma vez"
    assert _emite_no_finally(confirmar), "o `map_changed.emit` de `confirmar_novo` não está num `finally`"


# ================================================================================================ T3b, camada 7: o Ctrl+, da janela
# Ficha: md/FICHA_TECLADO_T3B_25_9.md (T3b-11). O comportamento (abrir as configurações de qualquer lugar da janela, com a lista em foco e no meio de uma
# edição pelo teclado) é provado com o Qt de verdade em tests/gui/test_teclado_inserir_ponta_a_ponta.py; aqui ficam as ligações de CÓDIGO que um
# refatorador poderia desfazer sem que nenhum teste de lógica notasse.
def _atalhos_das_acoes(fonte: str) -> dict[str, list[str]]:
    """`{"self.btn_settings": ["Ctrl+,"], ...}`: o texto de cada `<ação>.setShortcut(QKeySequence("..."))` do módulo, por ação, na ordem em que aparece. Só
    vale a forma que o código usa (um texto literal dentro de `QKeySequence`); um atalho montado de outro jeito não entra aqui, e é o teste de unicidade
    (`_sequencias_de_atalho`, que olha todo `QKeySequence("...")` do pacote) quem o veria."""
    achados: list[tuple[int, int, str, str]] = []
    for no in ast.walk(ast.parse(fonte)):
        if not (isinstance(no, ast.Call) and isinstance(no.func, ast.Attribute) and no.func.attr == "setShortcut" and len(no.args) == 1):
            continue
        sequencia = no.args[0]
        nome = _nome_da_chamada(sequencia)
        if (nome is not None and nome.rsplit(".", 1)[-1] == "QKeySequence" and len(sequencia.args) == 1
                and isinstance(sequencia.args[0], ast.Constant) and isinstance(sequencia.args[0].value, str)):
            achados.append((no.lineno, no.col_offset, _nome_pontuado(no.func.value) or "?", sequencia.args[0].value))
    resultado: dict[str, list[str]] = {}
    for _linha, _coluna, acao, texto in sorted(achados):
        resultado.setdefault(acao, []).append(texto)
    return resultado


def _sequencias_de_atalho(fonte: str) -> list[str]:
    """O texto de cada `QKeySequence("...")` do módulo, em minúsculas e sem espaços ("ctrl+,"): as combinações que o código registra, seja qual for a
    chamada que as recebe (`setShortcut`, `QShortcut`...)."""
    achadas = []
    for no in ast.walk(ast.parse(fonte)):
        nome = _nome_da_chamada(no)
        if nome is not None and nome.rsplit(".", 1)[-1] == "QKeySequence" and len(no.args) == 1 and isinstance(no.args[0], ast.Constant) \
                and isinstance(no.args[0].value, str):
            achadas.append(no.args[0].value.replace(" ", "").lower())
    return achadas


def _ligacoes_do_sinal(fonte: str, sinal: str) -> list[str]:
    """O argumento de cada `<sinal>(...)` do módulo, escrito como no código: `("self.btn_settings.triggered.connect")` -> `["self._open_settings"]`."""
    return [ast.unparse(no.args[0]) for no in ast.walk(ast.parse(fonte)) if _nome_da_chamada(no) == sinal and len(no.args) == 1]


_ATALHOS_SINTETICOS = '''
class Janela:
    def montar(self, barra):
        self.a = barra.addAction("A"); self.a.setShortcut(QKeySequence("Ctrl+,")); self.a.triggered.connect(self.abrir)
        self.b = barra.addAction("B"); self.b.setShortcut(QKeySequence('Ctrl+Z')); self.b.setShortcut(QtGui.QKeySequence("Ctrl+Y"))
        self.c = barra.addAction("C"); self.c.setShortcut(QKeySequence(outro)); self.c.setShortcut(QKeySequence(Qt.CTRL | Qt.Key_Comma))
        self.d = QShortcut(QKeySequence(" CTRL + , "), self)
'''


def test_o_verificador_le_os_atalhos_das_acoes_e_as_sequencias_do_codigo():
    assert _atalhos_das_acoes(_ATALHOS_SINTETICOS) == {"self.a": ["Ctrl+,"], "self.b": ["Ctrl+Z", "Ctrl+Y"]}, "só os textos literais dentro de QKeySequence entram"
    assert _atalhos_das_acoes("x = 1\n") == {}
    assert sorted(_sequencias_de_atalho(_ATALHOS_SINTETICOS)) == ["ctrl+,", "ctrl+,", "ctrl+y", "ctrl+z"], "a conta olha toda `QKeySequence(\"...\")`, também a do `QShortcut`"
    assert _ligacoes_do_sinal(_ATALHOS_SINTETICOS, "self.a.triggered.connect") == ["self.abrir"]
    assert _ligacoes_do_sinal(_ATALHOS_SINTETICOS, "self.b.triggered.connect") == []


def test_ctrl_virgula_e_o_atalho_da_acao_das_configuracoes():                                                                # T3b-11
    atalhos = _atalhos_das_acoes(_janela())
    assert atalhos.get("self.btn_settings") == ["Ctrl+,"], f"a ação ⚙ Configurações não tem o atalho Ctrl+, (e só ele): {atalhos}"
    assert atalhos.get("self.act_undo") == ["Ctrl+Z"] and atalhos.get("self.act_redo") == ["Ctrl+Y"], f"os atalhos que já existiam mudaram: {atalhos}"


def test_o_atalho_das_configuracoes_faz_o_mesmo_que_o_botao():                                                             # T3b-11
    """Atalho e botão são a MESMA ação: o `triggered` dela vai para `_open_settings`, e ela mora na barra de ferramentas (um atalho de ação só vale numa
    ação que está em algum widget da janela)."""
    janela = _janela()
    assert _ligacoes_do_sinal(janela, "self.btn_settings.triggered.connect") == ["self._open_settings"], "a ação das configurações não chama `_open_settings`"
    criacoes = [ast.unparse(no.value) for no in ast.walk(ast.parse(janela))
                if isinstance(no, ast.Assign) and len(no.targets) == 1 and _nome_pontuado(no.targets[0]) == "self.btn_settings"]
    assert len(criacoes) == 1 and criacoes[0].startswith("toolbar.addAction("), f"`self.btn_settings` não nasce da barra de ferramentas: {criacoes}"
    assert _metodo(janela, "MainWindow", "_open_settings") is not None, "MainWindow não tem `_open_settings`"


def test_nenhum_outro_atalho_do_programa_usa_ctrl_virgula():                                                               # T3b-11
    contagem = {arquivo.relative_to(PACOTE).as_posix(): _sequencias_de_atalho(arquivo.read_text(encoding="utf-8")).count("ctrl+,")
                for arquivo in sorted(PACOTE.rglob("*.py"))}
    achados = {nome: vezes for nome, vezes in contagem.items() if vezes}
    assert achados == {"main_window.py": 1}, f"o Ctrl+, tem de estar numa só ação, a das configurações: {achados}"


# ================================================================================================ T3b, camada 7, A8: o provisório nunca vai para o arquivo nem para o histórico
# Ficha: md/FICHA_TECLADO_T3B_25_9.md (emenda A8). O comando provisório mora, DESATIVADO, no mapa ao vivo. O histórico (Ctrl+Z / Ctrl+Y) guarda o mapa ao vivo na
# pilha oposta quando se desfaz ou refaz, e salvar grava o mapa ao vivo: quem faz uma dessas coisas, ou troca de mapa, no meio da criação leva o provisório junto
# (um Ctrl+Y depois traria de volta, e gravaria no arquivo, um comando que o dono nunca confirmou). Por isso cada função da janela que faz uma delas cancela a
# criação ANTES. O comportamento está provado sem Qt em tests/unit/test_teclado_ligacao.py (`cancelar_o_novo`) e com o Qt em
# tests/gui/test_teclado_inserir_ponta_a_ponta.py; aqui ficam as regras de CÓDIGO que um refatorador (ou o T4) poderia desfazer sem que nenhum teste de lógica
# notasse, e a que vale para o código FUTURO: uma função nova que grave ou troque de mapa chama a guarda ou entra, com o motivo, na lista de isentas.
_GUARDA = "self._cancelar_comando_novo"
_USOS_QUE_LEVAM_O_MAPA = ("self.project_manager.save_map", "self.history.commit", "self.history.undo", "self.history.redo", "self.history.prime")


def _usos_do_mapa(no) -> list[int]:
    """As linhas, dentro de `no`, em que se grava um mapa, se guarda uma foto dele no histórico (ou se desfaz/refaz) ou se troca o mapa atual
    (`self._current_map = ...`)."""
    linhas = []
    for sub in ast.walk(no):
        if _nome_da_chamada(sub) in _USOS_QUE_LEVAM_O_MAPA:
            linhas.append(sub.lineno)
        elif isinstance(sub, (ast.Assign, ast.AnnAssign)):
            alvos = sub.targets if isinstance(sub, ast.Assign) else [sub.target]
            if any(_nome_pontuado(alvo) == "self._current_map" for alvo in alvos):
                linhas.append(sub.lineno)
    return sorted(linhas)


def _e_a_guarda(no) -> bool:
    return isinstance(no, ast.Call) and _nome_da_chamada(no) == _GUARDA and not no.args and not no.keywords


def _posicao_da_guarda(metodo) -> int | None:
    """A posição, no CORPO do método, do primeiro comando que é a guarda: `self._cancelar_comando_novo()` sozinha, ou `if self._cancelar_comando_novo(): ...`.
    Dentro de outro `if`, de um `try` ou de um laço não vale: ela tem de rodar SEMPRE."""
    for posicao, no in enumerate(metodo.body):
        if isinstance(no, ast.Expr) and _e_a_guarda(no.value):
            return posicao
        if isinstance(no, ast.If) and _e_a_guarda(no.test):
            return posicao
    return None


def _cancela_antes_de_usar_o_mapa(metodo) -> bool:
    """O método tem a guarda no corpo e ela vem ANTES do primeiro comando do corpo que grava, guarda no histórico ou troca o mapa (e há um)."""
    guarda = _posicao_da_guarda(metodo)
    usos = [posicao for posicao, no in enumerate(metodo.body) if _usos_do_mapa(no)]
    return guarda is not None and bool(usos) and guarda < usos[0]


def _sai_se_cancelou(metodo) -> bool:
    """O primeiro comando do corpo (depois do docstring) é `if self._cancelar_comando_novo(): return` (um `return` sem valor, sem `else`): cancelar É a
    resposta ao desfazer/refazer, e o histórico não é tocado."""
    corpo = [no for no in metodo.body if not (isinstance(no, ast.Expr) and isinstance(no.value, ast.Constant) and isinstance(no.value.value, str))]
    primeiro = corpo[0] if corpo else None
    return (isinstance(primeiro, ast.If) and _e_a_guarda(primeiro.test) and not primeiro.orelse and len(primeiro.body) == 1
            and isinstance(primeiro.body[0], ast.Return) and primeiro.body[0].value is None)


def _retem_combinacoes_da_tabela(metodo) -> bool:
    """`_tecla_apertada` devolve True (retém) quando a tecla é da TABELA E `self._ligacao.reter_combinacao(...)` diz que sim, e isso vem ANTES de
    `self._ligacao.tecla_pressionada`. A conjunção importa: com `or`, o Ctrl+V do editor de texto em linha também seria retido."""
    linhas = []
    for no in ast.walk(metodo):
        if (isinstance(no, ast.If) and isinstance(no.test, ast.BoolOp) and isinstance(no.test.op, ast.And) and not no.orelse
                and [ast.unparse(item) for item in no.body] == ["return True"]):
            operandos = [ast.unparse(valor) for valor in no.test.values]
            if len(operandos) == 2 and "na_tabela" in operandos and any(o.startswith("self._ligacao.reter_combinacao(") for o in operandos):
                linhas.append(no.lineno)
    ligacao = [no.lineno for no in ast.walk(metodo) if _nome_da_chamada(no) == "self._ligacao.tecla_pressionada"]
    return bool(linhas) and bool(ligacao) and min(linhas) < min(ligacao)


def _conta_a_combinacao_da_tabela(metodo) -> bool:
    """(A8c) `_tecla_apertada` conta a tecla à ligação com `if na_tabela: self._ligacao.combinacao_chegou(tecla)` (um `if` só desse comando, sem `else`), DEPOIS de a
    tecla ser traduzida e ANTES de perguntar `reter_combinacao`: a combinação retida volta à janela sem passar por `tecla_pressionada`, e é ela que a captura de uma
    tecla precisa contar. Só da TABELA: quem captura uma tecla é a tabela (o editor de texto em linha tem o próprio texto)."""
    contas = [no.lineno for no in ast.walk(metodo)
              if isinstance(no, ast.If) and ast.unparse(no.test) == "na_tabela" and not no.orelse
              and [ast.unparse(item) for item in no.body] == ["self._ligacao.combinacao_chegou(tecla)"]]
    traducoes = [no.lineno for no in ast.walk(metodo) if isinstance(no, ast.Assign) and any(_nome_pontuado(alvo) == "tecla" for alvo in no.targets)]
    retencoes = [no.lineno for no in ast.walk(metodo) if _nome_da_chamada(no) == "self._ligacao.reter_combinacao"]
    return bool(contas) and bool(traducoes) and bool(retencoes) and min(traducoes) < min(contas) < min(retencoes)


def _decoradores(metodo) -> list[str]:
    return [ast.unparse(item) for item in metodo.decorator_list]


def _alvos_planos(atribuicao) -> list:
    """Os alvos de um `ast.Assign`, com as tuplas abertas: `adiados, self._adiados = self._adiados, {}` tem dois."""
    achados, fila = [], list(atribuicao.targets)
    while fila:
        alvo = fila.pop()
        if isinstance(alvo, (ast.Tuple, ast.List)):
            fila.extend(alvo.elts)
        else:
            achados.append(alvo)
    return achados


_JANELA_DO_A8 = '''
class MainWindow:
    def __init__(self):
        self._current_map = None

    def certa(self):
        self._cancelar_comando_novo()
        self.project_manager.save_map(self._current_map)

    def certa_que_sai(self):
        """Cancela e sai."""
        if self._cancelar_comando_novo():
            return
        self.history.undo(self._current_map)

    def troca_de_mapa_com_guarda(self, mapa):
        self._cancelar_comando_novo()
        self._current_map = mapa

    def sem_guarda(self):
        self.project_manager.save_map(self._current_map)

    def guarda_tarde(self):
        self.history.commit(self._current_map, "x")
        self._cancelar_comando_novo()

    def guarda_condicional(self, x):
        if x:
            self._cancelar_comando_novo()
        self.project_manager.save_map(self._current_map)

    def guarda_no_try(self):
        try:
            self._cancelar_comando_novo()
        except Exception:
            pass
        self.project_manager.save_map(self._current_map)

    def guarda_com_argumento(self):
        self._cancelar_comando_novo(1)
        self.project_manager.save_map(self._current_map)

    def troca_de_mapa(self, mapa):
        self._current_map = mapa

    def anotada(self, mapa):
        self._current_map: object = mapa

    def so_le(self):
        return self._current_map

    def sai_mas_nao_sai(self):
        if self._cancelar_comando_novo():
            pass
        self.history.undo(self._current_map)

    def sai_com_valor(self):
        if self._cancelar_comando_novo():
            return 1
        self.history.undo(self._current_map)

    def sai_com_else(self):
        if self._cancelar_comando_novo():
            return
        else:
            self.history.undo(self._current_map)

    def sai_depois_de_outra_coisa(self):
        self.x = 1
        if self._cancelar_comando_novo():
            return
        self.history.undo(self._current_map)

    def sai_com_o_teste_trocado(self):
        if not self._cancelar_comando_novo():
            return
        self.history.undo(self._current_map)

    def chama_a_restauracao(self):
        self._restore_history_view()
'''


def test_o_verificador_da_guarda_ve_o_uso_do_mapa_e_a_guarda():
    metodo = lambda nome: _metodo(_JANELA_DO_A8, "MainWindow", nome)  # noqa: E731
    for nome in ("certa", "certa_que_sai", "troca_de_mapa_com_guarda"):
        assert _cancela_antes_de_usar_o_mapa(metodo(nome)), nome
    for nome in ("sem_guarda", "guarda_tarde", "guarda_condicional", "guarda_no_try", "guarda_com_argumento", "troca_de_mapa", "anotada", "so_le"):
        assert not _cancela_antes_de_usar_o_mapa(metodo(nome)), f"{nome}: a guarda tem de estar no corpo, sem argumento, antes do primeiro uso"
    assert [bool(_usos_do_mapa(metodo(nome))) for nome in ("troca_de_mapa", "anotada", "sem_guarda", "so_le", "chama_a_restauracao")] == [True, True, True, False, False]
    assert len(_usos_do_mapa(_metodo(_JANELA_DO_A8, "MainWindow", "__init__"))) == 1, "o `self._current_map = None` do `__init__` conta como troca (a regra o isenta pelo nome)"


def test_o_verificador_da_saida_ve_o_if_que_sai():
    metodo = lambda nome: _metodo(_JANELA_DO_A8, "MainWindow", nome)  # noqa: E731
    assert _sai_se_cancelou(metodo("certa_que_sai")), "o docstring antes do `if` não atrapalha"
    for nome in ("certa", "sai_mas_nao_sai", "sai_com_valor", "sai_com_else", "sai_depois_de_outra_coisa", "sai_com_o_teste_trocado", "sem_guarda"):
        assert not _sai_se_cancelou(metodo(nome)), nome


_FILTRO_SINTETICO = '''
class Janela:
    def certo(self, objeto, evento):
        na_tabela = objeto is self._tabela.table
        tecla = self._tradutor.traduzir(evento)
        if na_tabela and self._ligacao.reter_combinacao(tecla):
            return True
        return bool(self._ligacao.tecla_pressionada(tecla, False))

    def certo_com_a_ordem_trocada(self, objeto, evento):
        if self._ligacao.reter_combinacao(tecla) and na_tabela:
            return True
        return bool(self._ligacao.tecla_pressionada(tecla, False))

    def com_ou(self, objeto, evento):
        if na_tabela or self._ligacao.reter_combinacao(tecla):
            return True
        return bool(self._ligacao.tecla_pressionada(tecla, False))

    def sem_a_tabela(self, objeto, evento):
        if self._ligacao.reter_combinacao(tecla):
            return True
        return bool(self._ligacao.tecla_pressionada(tecla, False))

    def depois_da_ligacao(self, objeto, evento):
        resposta = self._ligacao.tecla_pressionada(tecla, False)
        if na_tabela and self._ligacao.reter_combinacao(tecla):
            return True
        return bool(resposta)

    def devolve_falso(self, objeto, evento):
        if na_tabela and self._ligacao.reter_combinacao(tecla):
            return False
        return bool(self._ligacao.tecla_pressionada(tecla, False))

    def com_else(self, objeto, evento):
        if na_tabela and self._ligacao.reter_combinacao(tecla):
            return True
        else:
            pass
        return bool(self._ligacao.tecla_pressionada(tecla, False))

    def outra_pergunta(self, objeto, evento):
        if na_tabela and self._ligacao.criando_novo():
            return True
        return bool(self._ligacao.tecla_pressionada(tecla, False))
'''


def test_o_verificador_do_filtro_ve_a_retencao_so_da_tabela_e_antes_da_ligacao():
    metodo = lambda nome: _metodo(_FILTRO_SINTETICO, "Janela", nome)  # noqa: E731
    assert _retem_combinacoes_da_tabela(metodo("certo")) and _retem_combinacoes_da_tabela(metodo("certo_com_a_ordem_trocada"))
    for nome in ("com_ou", "sem_a_tabela", "depois_da_ligacao", "devolve_falso", "com_else", "outra_pergunta"):
        assert not _retem_combinacoes_da_tabela(metodo(nome)), nome


_CONTA_SINTETICA = '''
class Janela:
    def certo(self, objeto, evento):
        na_tabela = objeto is self._tabela.table
        tecla = self._tradutor.traduzir(evento)
        if na_tabela:
            self._ligacao.combinacao_chegou(tecla)
        if na_tabela and self._ligacao.reter_combinacao(tecla):
            return True
        return bool(self._ligacao.tecla_pressionada(tecla, False))

    def depois_da_retencao(self, objeto, evento):
        na_tabela = objeto is self._tabela.table
        tecla = self._tradutor.traduzir(evento)
        if na_tabela and self._ligacao.reter_combinacao(tecla):
            return True
        if na_tabela:
            self._ligacao.combinacao_chegou(tecla)
        return bool(self._ligacao.tecla_pressionada(tecla, False))

    def sem_a_tabela(self, objeto, evento):
        na_tabela = objeto is self._tabela.table
        tecla = self._tradutor.traduzir(evento)
        self._ligacao.combinacao_chegou(tecla)
        if na_tabela and self._ligacao.reter_combinacao(tecla):
            return True
        return bool(self._ligacao.tecla_pressionada(tecla, False))

    def fora_da_tabela(self, objeto, evento):
        na_tabela = objeto is self._tabela.table
        tecla = self._tradutor.traduzir(evento)
        if not na_tabela:
            self._ligacao.combinacao_chegou(tecla)
        if na_tabela and self._ligacao.reter_combinacao(tecla):
            return True
        return bool(self._ligacao.tecla_pressionada(tecla, False))

    def so_na_retencao(self, objeto, evento):
        na_tabela = objeto is self._tabela.table
        tecla = self._tradutor.traduzir(evento)
        if na_tabela and self._ligacao.reter_combinacao(tecla):
            self._ligacao.combinacao_chegou(tecla)
            return True
        return bool(self._ligacao.tecla_pressionada(tecla, False))

    def com_else(self, objeto, evento):
        na_tabela = objeto is self._tabela.table
        tecla = self._tradutor.traduzir(evento)
        if na_tabela:
            self._ligacao.combinacao_chegou(tecla)
        else:
            pass
        if na_tabela and self._ligacao.reter_combinacao(tecla):
            return True
        return bool(self._ligacao.tecla_pressionada(tecla, False))

    def com_outra_tecla(self, objeto, evento):
        na_tabela = objeto is self._tabela.table
        tecla = self._tradutor.traduzir(evento)
        if na_tabela:
            self._ligacao.combinacao_chegou(evento)
        if na_tabela and self._ligacao.reter_combinacao(tecla):
            return True
        return bool(self._ligacao.tecla_pressionada(tecla, False))

    def antes_da_traducao(self, objeto, evento):
        na_tabela = objeto is self._tabela.table
        if na_tabela:
            self._ligacao.combinacao_chegou(tecla)
        tecla = self._tradutor.traduzir(evento)
        if na_tabela and self._ligacao.reter_combinacao(tecla):
            return True
        return bool(self._ligacao.tecla_pressionada(tecla, False))

    def com_outro_comando_junto(self, objeto, evento):
        na_tabela = objeto is self._tabela.table
        tecla = self._tradutor.traduzir(evento)
        if na_tabela:
            self._ligacao.combinacao_chegou(tecla)
            self._ligacao.ganhou_foco()
        if na_tabela and self._ligacao.reter_combinacao(tecla):
            return True
        return bool(self._ligacao.tecla_pressionada(tecla, False))

    def sem_a_retencao(self, objeto, evento):
        na_tabela = objeto is self._tabela.table
        tecla = self._tradutor.traduzir(evento)
        if na_tabela:
            self._ligacao.combinacao_chegou(tecla)
        return bool(self._ligacao.tecla_pressionada(tecla, False))
'''


def test_o_verificador_da_conta_da_combinacao_ve_o_if_da_tabela_depois_da_traducao_e_antes_da_retencao():     # A8c
    metodo = lambda nome: _metodo(_CONTA_SINTETICA, "Janela", nome)  # noqa: E731
    assert _conta_a_combinacao_da_tabela(metodo("certo"))
    for nome in ("depois_da_retencao", "sem_a_tabela", "fora_da_tabela", "so_na_retencao", "com_else", "com_outra_tecla", "antes_da_traducao",
                 "com_outro_comando_junto", "sem_a_retencao"):
        assert not _conta_a_combinacao_da_tabela(metodo(nome)), nome


# ---- o código real
_ISENTAS_DO_A8 = {
    "_ensure_demo_automation_for_tutorial": "só roda sem nenhuma automação (`if self.project_manager.maps: return`): não há mapa em que criar comandos; grava a "
                                            "demonstração recém-criada e a seleciona por `_select_map_by_name` (que passa por `_on_map_selected`)",
    "_new_map": "grava o mapa que acabou de criar (outro, não o que a tabela mostra); a troca para ele passa por `_on_map_selected`, que cancela",
    "_import_external_from_chooser": "grava o mapa importado (outro); a troca para ele passa por `_on_map_selected`, que cancela",
    "_import_map": "grava o mapa importado (outro); a troca para ele passa por `_on_map_selected`, que cancela",
    "_restore_history_view": "só roda depois de `_undo_map`/`_redo_map`, que já cancelaram a criação e saíram (outro chamador reprova: teste abaixo)",
}


def test_toda_funcao_da_janela_que_grava_guarda_historico_ou_troca_de_mapa_cancela_a_criacao_antes():           # A8
    """A regra do código futuro: o `MainWindow` tem uma lista fechada de funções que gravam o mapa, guardam uma foto dele no histórico ou trocam o mapa
    atual. Uma função NOVA nessa situação reprova aqui até chamar `self._cancelar_comando_novo()` antes do primeiro uso (ou ser isentada, com o motivo,
    em `_ISENTAS_DO_A8`)."""
    janela = _classe(_janela(), "MainWindow")
    assert janela is not None
    com_uso = {item.name: item for item in janela.body if isinstance(item, ast.FunctionDef) and item.name != "__init__" and _usos_do_mapa(item)}
    assert len(com_uso) >= 15, f"o verificador deixou de achar as funções que gravam/trocam de mapa: {sorted(com_uso)}"
    sem_guarda = sorted(nome for nome, item in com_uso.items() if nome not in _ISENTAS_DO_A8 and not _cancela_antes_de_usar_o_mapa(item))
    assert sem_guarda == [], (f"estas funções gravam, guardam no histórico ou trocam o mapa sem cancelar antes o comando novo do teclado "
                              f"(`if self._cancelar_comando_novo(): return` no desfazer/refazer; a chamada simples nas demais): {sem_guarda}")
    obsoletas = sorted(nome for nome in _ISENTAS_DO_A8 if nome not in com_uso)
    assert obsoletas == [], f"isenções de funções que já não gravam nem trocam de mapa (ou que sumiram): tire da lista {obsoletas}"


def test_as_isencoes_tem_motivo_e_so_o_desfazer_e_o_refazer_restauram_a_historia():                                         # A8
    assert all(len(motivo) > 40 for motivo in _ISENTAS_DO_A8.values()), "toda isenção diz por que é segura"
    chamadores = _chamadores(_janela(), "MainWindow", "self._restore_history_view")
    assert chamadores == ["_redo_map", "_undo_map"], f"`_restore_history_view` está isenta porque só roda depois de `_undo_map`/`_redo_map`: {chamadores}"


def test_o_desfazer_e_o_refazer_cancelam_a_criacao_em_vez_de_mexer_no_historico():                                           # A8
    """O Ctrl+Z no meio da criação cancela a criação (nada foi criado: o que se desfaz é o que o dono ainda não confirmou) e NÃO desfaz o passo anterior;
    o Ctrl+Z seguinte desfaz. O que não pode acontecer é o histórico ver o mapa com o provisório: o `_pop` o põe na pilha oposta."""
    for nome in ("_undo_map", "_redo_map"):
        metodo = _metodo(_janela(), "MainWindow", nome)
        assert metodo is not None, f"MainWindow não tem `{nome}`"
        assert _sai_se_cancelou(metodo), f"`{nome}` não começa com `if self._cancelar_comando_novo(): return`"
        assert _cancela_antes_de_usar_o_mapa(metodo)


def test_a_guarda_da_janela_pergunta_ao_teclado_sem_exigir_que_ele_exista():                                                # A8
    """`self.teclado` nasce no meio do `__init__` e some se ligar o teclado falhar: a guarda roda mesmo assim (e nada cancela)."""
    metodo = _metodo(_janela(), "MainWindow", "_cancelar_comando_novo")
    assert metodo is not None, "MainWindow não tem `_cancelar_comando_novo`"
    assert metodo.returns is not None and ast.unparse(metodo.returns) == "bool", "`_cancelar_comando_novo` devolve bool (o desfazer/refazer decide por ele)"
    corpo = ast.unparse(metodo)
    assert 'getattr(self, "teclado", None)' in corpo.replace("'", '"'), "a guarda tem de ler `self.teclado` com `getattr(..., None)`: ele pode não existir"
    assert any(nome.endswith(".cancelar_o_novo") for nome in _chamadas(metodo)), "a guarda não chama `teclado.cancelar_o_novo()`"


def test_o_teclado_da_janela_cancela_pela_ligacao_e_leva_a_termo_as_remocoes_adiadas():                                     # A8
    fonte = TECLADO_UI.read_text(encoding="utf-8")
    cancelar = _metodo(fonte, "TecladoDaJanela", "cancelar_o_novo")
    assert cancelar is not None, "TecladoDaJanela não tem `cancelar_o_novo`"
    assert {"self._ligacao.cancelar_o_novo", "self._tirar_os_adiados"} <= _chamadas(cancelar), "`cancelar_o_novo` tem de cancelar pela ligação E levar a termo as remoções adiadas"
    assert "_seguro(False)" in _decoradores(cancelar), "a guarda roda dentro de gravar/desfazer da janela: um erro do teclado não pode escapar para lá (devolve False)"
    assert cancelar.returns is not None and ast.unparse(cancelar.returns) == "bool"


def test_a_remocao_adiada_fica_registrada_e_a_que_ja_foi_tirada_nao_tira_de_novo():                                         # A4, A8
    """A remoção que o Qt não deixou fazer (dentro do aviso de seleção/foco) espera o laço de eventos; até lá o provisório ainda está no mapa e ninguém, a não
    ser a janela, sabe. Por isso ela a registra: quem vai gravar ou trocar de mapa a leva a termo antes. A ficha do registro (um número que não se repete)
    evita que o adiamento esquecido tire, depois, o provisório de uma criação NOVA que reaproveitou o mesmo id."""
    fonte = TECLADO_UI.read_text(encoding="utf-8")
    iniciar = _metodo(fonte, "TecladoDaJanela", "__init__")
    atribuicoes = {_nome_pontuado(alvo) for no in ast.walk(iniciar) if isinstance(no, (ast.Assign, ast.AnnAssign))
                   for alvo in (no.targets if isinstance(no, ast.Assign) else [no.target])}
    assert {"self._adiados", "self._proximo_adiado"} <= atribuicoes, "o `__init__` não cria o registro das remoções adiadas"
    remover = _metodo(fonte, "TecladoDaJanela", "remover_novo")
    guardados = [ast.unparse(alvo) for no in ast.walk(remover) if isinstance(no, ast.Assign) for alvo in no.targets if isinstance(alvo, ast.Subscript)]
    assert any(item.startswith("self._adiados[") for item in guardados), "`remover_novo` não registra a remoção adiada em `self._adiados[...]`"
    assert any(_nome_da_chamada(no) == "partial" and ast.unparse(no.args[0]) == "self._tirar_o_adiado" for no in ast.walk(remover) if isinstance(no, ast.Call) and no.args), (
        "o adiamento tem de chamar `_tirar_o_adiado` (que confere o registro), não `_tirar_o_provisorio` direto")
    adiado = _metodo(fonte, "TecladoDaJanela", "_tirar_o_adiado")
    assert adiado is not None and {"self._adiados.pop", "self._tirar_o_provisorio"} <= _chamadas(adiado), "`_tirar_o_adiado` não tira do registro e depois remove"
    assert "_seguro()" in _decoradores(adiado), "`_tirar_o_adiado` roda pelo timer do Qt: nenhuma exceção sai dele"
    todos = _metodo(fonte, "TecladoDaJanela", "_tirar_os_adiados")
    assert todos is not None and "self._tirar_o_provisorio" in _chamadas(todos), "`_tirar_os_adiados` não remove os registrados"
    assert "self._adiados" in {_nome_pontuado(alvo) for no in ast.walk(todos) if isinstance(no, ast.Assign) for alvo in _alvos_planos(no)}, (
        "`_tirar_os_adiados` tem de ZERAR o registro (o adiamento esquecido, ao rodar, não acha ficha e não faz nada)")


def test_o_filtro_da_tabela_retem_as_combinacoes_com_a_criacao_no_ar():                                                     # A8
    """Ctrl+V colaria ao lado do provisório, Ctrl+X o recortaria: a tabela não pode ver Ctrl/Alt + tecla com a criação no ar. Só as da TABELA (o editor de
    texto em linha cola e recorta o próprio texto) e antes de a ligação ser consultada."""
    metodo = _metodo(TECLADO_UI.read_text(encoding="utf-8"), "TecladoDaJanela", "_tecla_apertada")
    assert metodo is not None
    assert _retem_combinacoes_da_tabela(metodo), "`_tecla_apertada` não tem `if na_tabela and self._ligacao.reter_combinacao(tecla): return True` antes de `tecla_pressionada`"


def test_o_filtro_da_tabela_conta_a_combinacao_a_ligacao_antes_de_perguntar_se_a_retem():                                   # A8c
    """O Ctrl+C no meio da captura de uma tecla (a tabela o copia) e o Ctrl+V com um comando novo no ar (a janela o retém) são teclas da TABELA com Ctrl: a ligação
    precisa saber de cada uma para retirar a proposta do modificador que a antecedeu. A retenção do A8 devolve a tecla antes de ela chegar a `tecla_pressionada`, então
    a conta vem ANTES da pergunta da retenção; e só da tabela."""
    metodo = _metodo(TECLADO_UI.read_text(encoding="utf-8"), "TecladoDaJanela", "_tecla_apertada")
    assert metodo is not None
    assert _conta_a_combinacao_da_tabela(metodo), ("`_tecla_apertada` não tem `if na_tabela: self._ligacao.combinacao_chegou(tecla)` depois de traduzir a tecla e antes de "
                                                   "perguntar `reter_combinacao`")


def test_a_ligacao_oferece_a_combinacao_chegou_pelo_guardado_e_a_retencao_continua_so_respondendo():                       # A8c
    fonte = LIGACAO.read_text(encoding="utf-8")
    assert "combinacao_chegou" in _metodos(fonte, "LigacaoDoTeclado"), "a ligação não tem `combinacao_chegou`"
    assert "combinacao_chegou" not in _metodos(fonte, "Porta"), "é da LIGAÇÃO (o que a janela chama), não da Porta (o que a ligação chama)"
    conta = _metodo(fonte, "LigacaoDoTeclado", "combinacao_chegou")
    assert {"self._guardado", "self._entregar", "self._controlador.combinacao_chegou"} <= _chamadas(conta), (
        "`combinacao_chegou` tem de passar por `_guardado` (T3-13: nenhuma exceção escapa para a janela) e entregar a resposta do controlador à porta")
    reter = _metodo(fonte, "LigacaoDoTeclado", "reter_combinacao")
    assert not {"self.combinacao_chegou", "self._entregar", "self._guardado", "self._controlador.combinacao_chegou"} & _chamadas(reter), (
        "`reter_combinacao` só responde (não toca na porta): quem retira a proposta é `combinacao_chegou`")


def test_a_ligacao_oferece_as_perguntas_do_a8_e_cancelar_passa_pelo_guardado():                                             # A8
    fonte = LIGACAO.read_text(encoding="utf-8")
    metodos = _metodos(fonte, "LigacaoDoTeclado")
    assert {"criando_novo", "cancelar_o_novo", "reter_combinacao"} <= metodos, f"a ligação não tem as três do A8: {sorted(metodos)}"
    assert not {"criando_novo", "cancelar_o_novo", "reter_combinacao"} & _metodos(fonte, "Porta"), "são da LIGAÇÃO (o que a janela chama), não da Porta (o que a ligação chama)"
    cancelar = _metodo(fonte, "LigacaoDoTeclado", "cancelar_o_novo")
    assert "self._guardado" in _chamadas(cancelar), "`cancelar_o_novo` tem de passar por `_guardado` (T3-13: nenhuma exceção escapa para a janela)"
    assert "self.criando_novo" in _chamadas(cancelar), "`cancelar_o_novo` sem criação no ar não pode fazer nada"
    reter = _metodo(fonte, "LigacaoDoTeclado", "reter_combinacao")
    assert "self.criando_novo" in _chamadas(reter), "`reter_combinacao` só retém com a criação no ar"
