"""A ligação do Tab e do foco com a janela principal, a lista de comandos e as Configurações, conferida no código-fonte (25.9, T4a; ficha T4a-1 a T4a-9).

Os testes de janela (tests/gui/test_teclado_foco_janela.py) provam o COMPORTAMENTO, mas só rodam com o PySide6 de verdade (no Actions). Este
arquivo roda em qualquer lugar e protege a ligação em si: se numa fusão de ramos ou numa refatoração uma chamada sumir ou mudar de lugar, o teste
diz qual. Quase tudo aqui é "uma linha no lugar certo", e o lugar importa:

- `teclado_foco_ui.py` existe com as peças da ficha (preparar a barra do alto, o filtro de Enter e quem o instala, preparar as guias, o foco inicial
  e a devolução do foco), usa a regra pura `acao_da_guia` e NUNCA abre um laço de eventos aninhado (`exec`), que reentraria num filtro;
- a barra do alto é preparada DEPOIS de montada (`setMenuWidget`), e o filtro de Enter nasce com a janela;
- a área rolável do painel lateral fica sem foco (senão seria uma parada de Tab vazia);
- abrir qualquer das duas barras laterais pede o foco inicial ADIADO (`QTimer.singleShot(0, ...)`: a barra anima, e o fim da animação não roda
  quando ela já está aberta);
- fechar devolve o foco à lista nos DOIS caminhos de fechamento, e no animado só quando NÃO há outra barra pendente (a troca de editar para
  adicionar fecha e abre de novo: devolver o foco no meio roubaria o foco do editor que vai abrir); e a pergunta "o foco estava na barra?" é feita ANTES
  do `hide()`, nos dois caminhos (depois dele o Qt já levou o foco para outro widget e a pergunta perde a resposta);
- as Configurações preparam as guias no FIM do `__init__` (depois do rodapé existir, para a ordem de Tab incluí-lo), passando o rodapé (`depois=(self.buttons,)`),
  e a faixa oferece as leituras públicas `botoes()` e `paginas()`;
- a lista de comandos não navega por Tab entre células (`setTabKeyNavigation(False)`) e o ramo do Tab do filtro da tabela sumiu, enquanto o do
  delegado de edição (a edição de célula confirma e anda no Tab, como numa planilha) continua;
- o campo "Texto:" da barra de comando deixa o Tab sair (`setTabChangesFocus(True)`: T4a-11, a descoberta da rodada vermelha de 2026-12-10, em que o Tab
  digitava uma tabulação e prendia o teclado no campo).

O verificador (as funções `_...` abaixo) é testado à parte com trechos sintéticos (controles negativo e positivo): sem eles um teste "falharia"
por qualquer motivo, inclusive por o verificador não achar o método.
"""
import ast
import functools
import os
import pathlib

ROOT = pathlib.Path(os.environ.get("AS_ROOT") or pathlib.Path(__file__).resolve().parents[2])
PACOTE = ROOT / "automationstudio"
JANELA = PACOTE / "main_window.py"
EDITOR = PACOTE / "command_editor.py"
FOCO_UI = PACOTE / "teclado_foco_ui.py"
PECAS_DO_MODULO = ("preparar_barra_do_alto", "instalar_enter_nos_botoes", "preparar_guias", "foco_inicial", "devolver_o_foco")
PECAS_USADAS_PELA_JANELA = ("preparar_barra_do_alto", "instalar_enter_nos_botoes", "foco_inicial", "devolver_o_foco")


# ------------------------------------------------------------------------------------------------ o verificador
@functools.lru_cache(maxsize=None)
def _arvore(fonte: str):
    return ast.parse(fonte)


def _ler(caminho: pathlib.Path) -> str:
    return caminho.read_text(encoding="utf-8")


def _classe(fonte: str, nome: str):
    return next((no for no in ast.walk(_arvore(fonte)) if isinstance(no, ast.ClassDef) and no.name == nome), None)


def _funcao(raiz, nome: str):
    """A primeira função (def) de nome `nome` dentro de `raiz` (uma classe, outra função ou o módulo), em qualquer profundidade."""
    return next((no for no in ast.walk(raiz) if isinstance(no, ast.FunctionDef) and no.name == nome), None) if raiz is not None else None


def _metodo(fonte: str, classe: str, nome: str):
    alvo = _classe(fonte, classe)
    return next((item for item in (alvo.body if alvo is not None else ()) if isinstance(item, ast.FunctionDef) and item.name == nome), None)


def _metodos(fonte: str, classe: str) -> set[str]:
    alvo = _classe(fonte, classe)
    return {item.name for item in (alvo.body if alvo is not None else ()) if isinstance(item, ast.FunctionDef)}


def _funcoes_do_modulo(fonte: str) -> set[str]:
    return {item.name for item in _arvore(fonte).body if isinstance(item, ast.FunctionDef)}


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


def _linhas_da_chamada(raiz, nome: str) -> list[int]:
    """As linhas em que `raiz` chama `nome` (nome pontuado inteiro: "self.setMenuWidget", "preparar_barra_do_alto")."""
    return sorted(no.lineno for no in ast.walk(raiz) if _nome_da_chamada(no) == nome) if raiz is not None else []


def _cita(raiz, nome: str) -> bool:
    """`raiz` fala de `nome` (como nome solto ou como último atributo): vale para a chamada direta e para quem a embrulha em lambda."""
    return any((isinstance(no, ast.Name) and no.id == nome) or (isinstance(no, ast.Attribute) and no.attr == nome) for no in ast.walk(raiz))


def _importa(fonte: str, modulo: str, nome: str) -> bool:
    """`from .<modulo> import <nome>` (import relativo do pacote)."""
    return any(isinstance(no, ast.ImportFrom) and no.level == 1 and no.module == modulo and any(a.name == nome for a in no.names)
               for no in ast.walk(_arvore(fonte)))


def _chama_exec(fonte: str) -> list[str]:
    """As chamadas `.exec(...)`/`.exec_(...)` do módulo: um laço de eventos aninhado."""
    return sorted({nome for no in ast.walk(_arvore(fonte)) if (nome := _nome_da_chamada(no)) is not None and nome.rsplit(".", 1)[-1] in ("exec", "exec_")})


def _usa_atributo(raiz, nome: str) -> bool:
    """`raiz` acessa o atributo `nome` (por exemplo `Qt.Key_Tab`)."""
    return raiz is not None and any(isinstance(no, ast.Attribute) and no.attr == nome for no in ast.walk(raiz))


def chama_adiado_em_zero(metodo, alvo: str) -> bool:
    """`QTimer.singleShot(0, <algo que cita alvo>)` dentro do método: o foco só pode ser pedido depois que a barra animou o primeiro quadro."""
    for no in ast.walk(metodo) if metodo is not None else ():
        if (_nome_da_chamada(no) == "QTimer.singleShot" and len(no.args) >= 2 and isinstance(no.args[0], ast.Constant)
                and no.args[0].value == 0 and any(_cita(arg, alvo) for arg in no.args[1:])):
            return True
    return False


def devolve_so_sem_pendencia(animar) -> bool:
    """Em `done()` de `_animate_command_sidebar`: o `else` do `if pending:` devolve o foco (com outra barra pendente, o foco é dela)."""
    feito = _funcao(animar, "done")
    for no in ast.walk(feito) if feito is not None else ():
        if isinstance(no, ast.If) and isinstance(no.test, ast.Name) and no.test.id == "pending":
            return any(_linhas_da_chamada(item, "devolver_o_foco") for item in no.orelse)
    return False


def devolve_no_fechamento_imediato(fechar) -> bool:
    """Em `_close_command_sidebar`: o ramo `if immediate:` devolve o foco."""
    for no in ast.walk(fechar) if fechar is not None else ():
        if isinstance(no, ast.If) and isinstance(no.test, ast.Name) and no.test.id == "immediate":
            return any(_linhas_da_chamada(item, "devolver_o_foco") for item in no.body)
    return False


def pergunta_antes_do_hide(animar) -> bool:
    """Em `done()` de `_animate_command_sidebar`: `foco_na_barra(self)` vem ANTES de `self.command_sidebar.hide()` (depois do hide o Qt já levou o foco para outro widget)."""
    feito = _funcao(animar, "done")
    perguntas = _linhas_da_chamada(feito, "foco_na_barra")
    escondidas = _linhas_da_chamada(feito, "self.command_sidebar.hide")
    return bool(perguntas and escondidas and perguntas[0] < escondidas[0])


def devolve_antes_do_hide(fechar) -> bool:
    """Em `_close_command_sidebar`, no ramo `if immediate:`: `devolver_o_foco(...)` vem ANTES de `self.command_sidebar.hide()` (com a barra à vista a pergunta tem resposta)."""
    for no in ast.walk(fechar) if fechar is not None else ():
        if isinstance(no, ast.If) and isinstance(no.test, ast.Name) and no.test.id == "immediate":
            devolve = [linha for item in no.body for linha in _linhas_da_chamada(item, "devolver_o_foco")]
            escondem = [linha for item in no.body for linha in _linhas_da_chamada(item, "self.command_sidebar.hide")]
            return bool(devolve and escondem and devolve[0] < escondem[0])
    return False


def passa_o_rodape(metodo) -> bool:
    """`preparar_guias(..., depois=(self.buttons,))` dentro do método: os botões do rodapé entram na ordem do Tab, depois dos campos da última página."""
    for no in ast.walk(metodo) if metodo is not None else ():
        if _nome_da_chamada(no) == "preparar_guias":
            return any(chave.arg == "depois" and _cita(chave.value, "buttons") for chave in no.keywords)
    return False


def desliga_o_tab_entre_celulas(inicio) -> bool:
    """`self.table.setTabKeyNavigation(False)` no `__init__` da lista."""
    return any(_nome_da_chamada(no) == "self.table.setTabKeyNavigation" and len(no.args) == 1 and isinstance(no.args[0], ast.Constant) and no.args[0].value is False
               for no in ast.walk(inicio)) if inicio is not None else False


def tab_muda_o_foco_do_campo(metodo, alvo: str) -> bool:
    """`<alvo>.setTabChangesFocus(True)` dentro do método (o `QTextEdit` insere a tabulação em vez de sair do campo: T4a-11)."""
    return any(_nome_da_chamada(no) == f"{alvo}.setTabChangesFocus" and len(no.args) == 1 and isinstance(no.args[0], ast.Constant) and no.args[0].value is True
               for no in ast.walk(metodo)) if metodo is not None else False


def sem_foco_na_area_rolavel(metodo, alvo: str) -> bool:
    """`<alvo>.setFocusPolicy(Qt.NoFocus)` dentro do método."""
    return any(_nome_da_chamada(no) == f"{alvo}.setFocusPolicy" and len(no.args) == 1 and _nome_pontuado(no.args[0]) == "Qt.NoFocus"
               for no in ast.walk(metodo)) if metodo is not None else False


# ------------------------------------------------------------------------------------------------ controles do verificador
_JANELA_SINTETICA = '''
from .teclado_foco_ui import preparar_barra_do_alto, foco_inicial
class MainWindow:
    def __init__(self):
        self._build_toolbar()
        instalar_enter_nos_botoes(self)
    def _build_body(self):
        self.command_sidebar_scroll.setFocusPolicy(Qt.NoFocus)
    def _build_toolbar(self):
        self.setMenuWidget(w)
        preparar_barra_do_alto(self)
    def _show_command_sidebar(self):
        QTimer.singleShot(0, lambda: foco_inicial(editor))
    def _show_settings_sidebar(self):
        QTimer.singleShot(0, lambda e=panel: foco_inicial(e))
    def _animate_command_sidebar(self, opening):
        def done():
            if opening:
                pass
            else:
                estava = foco_na_barra(self)
                self.command_sidebar.hide()
                pending = None
                if pending:
                    QTimer.singleShot(20, self._show_settings_sidebar)
                else:
                    devolver_o_foco(self)
    def _close_command_sidebar(self, immediate=False):
        if immediate:
            devolver_o_foco(self)
            self.command_sidebar.hide(); return
class AppSettingsDialog:
    def __init__(self):
        self.buttons = 1
        preparar_guias(tabs, depois=(self.buttons,))
class CommandTableWidget:
    def __init__(self):
        self.table.setTabKeyNavigation(False)
    def eventFilter(self, obj, event):
        return False
class ExcelLikeDelegate:
    def eventFilter(self, obj, event):
        if event.key() == Qt.Key_Tab:
            return True
class CommandDialog:
    def __init__(self):
        self.text_edit.setTabChangesFocus(True)
'''


def _sintetico(de: str = "", para: str = "") -> str:
    """O trecho sintético com UMA troca de texto (o defeito plantado do controle); a troca precisa existir, senão o controle não controlaria nada."""
    if de:
        assert de in _JANELA_SINTETICA, de
    return _JANELA_SINTETICA.replace(de, para) if de else _JANELA_SINTETICA


def test_o_verificador_acha_as_chamadas_adiadas_e_recusa_a_chamada_na_hora_ou_no_tempo_errado():
    for classe_metodo in ("_show_command_sidebar", "_show_settings_sidebar"):
        assert chama_adiado_em_zero(_metodo(_sintetico(), "MainWindow", classe_metodo), "foco_inicial"), classe_metodo
    sem_adiar = _sintetico("QTimer.singleShot(0, lambda: foco_inicial(editor))", "foco_inicial(editor)")
    assert not chama_adiado_em_zero(_metodo(sem_adiar, "MainWindow", "_show_command_sidebar"), "foco_inicial")
    com_atraso = _sintetico("QTimer.singleShot(0, lambda: foco_inicial(editor))", "QTimer.singleShot(50, lambda: foco_inicial(editor))")
    assert not chama_adiado_em_zero(_metodo(com_atraso, "MainWindow", "_show_command_sidebar"), "foco_inicial")
    outro_alvo = _sintetico("foco_inicial(editor))", "editor.setFocus())")
    assert not chama_adiado_em_zero(_metodo(outro_alvo, "MainWindow", "_show_command_sidebar"), "foco_inicial")


def test_o_verificador_ve_a_ordem_das_chamadas_e_o_import_relativo():
    montada = _metodo(_sintetico(), "MainWindow", "_build_toolbar")
    assert _linhas_da_chamada(montada, "self.setMenuWidget")[0] < _linhas_da_chamada(montada, "preparar_barra_do_alto")[0]
    antes = _metodo(_sintetico("self.setMenuWidget(w)\n        preparar_barra_do_alto(self)", "preparar_barra_do_alto(self)\n        self.setMenuWidget(w)"), "MainWindow", "_build_toolbar")
    assert _linhas_da_chamada(antes, "preparar_barra_do_alto")[0] < _linhas_da_chamada(antes, "self.setMenuWidget")[0]
    assert _linhas_da_chamada(_metodo(_sintetico(), "MainWindow", "_show_command_sidebar"), "preparar_barra_do_alto") == []
    assert _importa(_sintetico(), "teclado_foco_ui", "foco_inicial") and not _importa(_sintetico(), "teclado_foco_ui", "devolver_o_foco")
    assert not _importa("from teclado_foco_ui import foco_inicial\n", "teclado_foco_ui", "foco_inicial"), "import absoluto não é o import relativo do pacote"


def test_o_verificador_exige_a_devolucao_no_ramo_sem_pendencia_e_no_fechamento_imediato():
    janela = _sintetico()
    assert devolve_so_sem_pendencia(_metodo(janela, "MainWindow", "_animate_command_sidebar"))
    assert devolve_no_fechamento_imediato(_metodo(janela, "MainWindow", "_close_command_sidebar"))
    fora_do_else = _sintetico("                else:\n                    devolver_o_foco(self)", "                devolver_o_foco(self)")
    assert not devolve_so_sem_pendencia(_metodo(fora_do_else, "MainWindow", "_animate_command_sidebar")), "devolver sempre roubaria o foco do editor que vai abrir"
    no_ramo_certo_mas_sem_chamada = _sintetico("                    devolver_o_foco(self)", "                    pass")
    assert not devolve_so_sem_pendencia(_metodo(no_ramo_certo_mas_sem_chamada, "MainWindow", "_animate_command_sidebar"))
    sem_imediato = _sintetico("devolver_o_foco(self)\n            self.command_sidebar.hide(); return", "self.command_sidebar.hide(); return")
    assert not devolve_no_fechamento_imediato(_metodo(sem_imediato, "MainWindow", "_close_command_sidebar"))


def test_o_verificador_exige_que_o_foco_se_decida_antes_do_hide_nos_dois_caminhos_de_fechamento():
    janela = _sintetico()
    assert pergunta_antes_do_hide(_metodo(janela, "MainWindow", "_animate_command_sidebar"))
    assert devolve_antes_do_hide(_metodo(janela, "MainWindow", "_close_command_sidebar"))
    pergunta_depois = _sintetico("estava = foco_na_barra(self)\n                self.command_sidebar.hide()", "self.command_sidebar.hide()\n                estava = foco_na_barra(self)")
    assert not pergunta_antes_do_hide(_metodo(pergunta_depois, "MainWindow", "_animate_command_sidebar")), "depois do hide o Qt já levou o foco para outro widget"
    sem_pergunta = _sintetico("estava = foco_na_barra(self)", "estava = None")
    assert not pergunta_antes_do_hide(_metodo(sem_pergunta, "MainWindow", "_animate_command_sidebar"))
    sem_hide = _sintetico("self.command_sidebar.hide()\n                pending = None", "pending = None")
    assert not pergunta_antes_do_hide(_metodo(sem_hide, "MainWindow", "_animate_command_sidebar")), "sem o hide() não há o que comparar: o teste recusa, e quem muda o hide troca o teste junto"
    devolve_depois = _sintetico("devolver_o_foco(self)\n            self.command_sidebar.hide(); return", "self.command_sidebar.hide()\n            devolver_o_foco(self); return")
    assert not devolve_antes_do_hide(_metodo(devolve_depois, "MainWindow", "_close_command_sidebar"))
    sem_devolucao = _sintetico("devolver_o_foco(self)\n            self.command_sidebar.hide(); return", "self.command_sidebar.hide(); return")
    assert not devolve_antes_do_hide(_metodo(sem_devolucao, "MainWindow", "_close_command_sidebar"))
    assert not pergunta_antes_do_hide(None) and not devolve_antes_do_hide(None)


def test_o_verificador_ve_se_o_rodape_e_passado_as_guias():
    inicio = _metodo(_sintetico(), "AppSettingsDialog", "__init__")
    assert passa_o_rodape(inicio)
    for de, para in (("depois=(self.buttons,)", "depois=()"), ("depois=(self.buttons,)", "rodape=(self.buttons,)"), ("depois=(self.buttons,)", "(self.buttons,)"),
                     (", depois=(self.buttons,)", ""), ("preparar_guias(tabs, depois=(self.buttons,))", "pass")):
        assert not passa_o_rodape(_metodo(_sintetico(de, para), "AppSettingsDialog", "__init__")), (de, para)
    assert not passa_o_rodape(None)


def test_o_verificador_acha_o_tab_da_tabela_e_o_do_delegado_e_o_tab_entre_celulas_desligado():
    janela = _sintetico()
    assert not _usa_atributo(_metodo(janela, "CommandTableWidget", "eventFilter"), "Key_Tab")
    assert _usa_atributo(_metodo(janela, "ExcelLikeDelegate", "eventFilter"), "Key_Tab")
    com_o_ramo = _sintetico("    def eventFilter(self, obj, event):\n        return False", "    def eventFilter(self, obj, event):\n        return event.key() == Qt.Key_Tab")
    assert _usa_atributo(_metodo(com_o_ramo, "CommandTableWidget", "eventFilter"), "Key_Tab")
    assert desliga_o_tab_entre_celulas(_metodo(janela, "CommandTableWidget", "__init__"))
    ligado = _sintetico("setTabKeyNavigation(False)", "setTabKeyNavigation(True)")
    assert not desliga_o_tab_entre_celulas(_metodo(ligado, "CommandTableWidget", "__init__"))
    assert sem_foco_na_area_rolavel(_metodo(janela, "MainWindow", "_build_body"), "self.command_sidebar_scroll")
    forte = _sintetico("Qt.NoFocus", "Qt.StrongFocus")
    assert not sem_foco_na_area_rolavel(_metodo(forte, "MainWindow", "_build_body"), "self.command_sidebar_scroll")


def test_o_verificador_acha_o_tab_que_muda_o_foco_do_campo_de_texto_e_recusa_o_que_nao_e_isso():
    fonte = _sintetico()
    assert tab_muda_o_foco_do_campo(_metodo(fonte, "CommandDialog", "__init__"), "self.text_edit")
    for de, para in (("setTabChangesFocus(True)", "setTabChangesFocus(False)"), ("setTabChangesFocus(True)", "setTabChangesFocus()"),
                     ("self.text_edit.setTabChangesFocus(True)", "self.outro.setTabChangesFocus(True)"), ("self.text_edit.setTabChangesFocus(True)", "pass")):
        assert not tab_muda_o_foco_do_campo(_metodo(_sintetico(de, para), "CommandDialog", "__init__"), "self.text_edit"), (de, para)
    assert not tab_muda_o_foco_do_campo(None, "self.text_edit")


def test_o_verificador_acha_exec_e_as_pecas_do_modulo_pelo_nome():
    assert _chama_exec("def f(d):\n    d.exec()\n") == ["d.exec"]
    assert _chama_exec("def f(d):\n    d.exec_()\n    self.dialog.exec()\n") == ["d.exec_", "self.dialog.exec"]
    assert _chama_exec("def f(d):\n    d.execucao()\n    d.open()\n") == [], "só `exec` e `exec_`: uma palavra que apenas começa por exec não é laço aninhado"
    modulo = "def preparar_guias(g): ...\nclass FiltroDeEnter:\n    def eventFilter(self, o, e): ...\n"
    assert _funcoes_do_modulo(modulo) == {"preparar_guias"} and _metodos(modulo, "FiltroDeEnter") == {"eventFilter"} and _metodos(modulo, "NaoExiste") == set()


# ================================================================================================ a ligação de verdade
def test_o_modulo_de_foco_da_interface_existe_com_as_pecas_da_ficha():
    assert FOCO_UI.is_file(), "falta automationstudio/teclado_foco_ui.py (T4a-9: tudo o que é Qt do T4a mora nele)"
    fonte = _ler(FOCO_UI)
    faltam = sorted(set(PECAS_DO_MODULO) - _funcoes_do_modulo(fonte))
    assert not faltam, f"teclado_foco_ui.py não define: {faltam}"
    assert "eventFilter" in _metodos(fonte, "FiltroDeEnter"), "FiltroDeEnter precisa do método eventFilter (T4a-4)"


def test_o_modulo_de_foco_da_interface_usa_a_regra_pura_e_nunca_abre_laco_de_eventos():
    assert FOCO_UI.is_file(), "falta automationstudio/teclado_foco_ui.py"
    fonte = _ler(FOCO_UI)
    for nome in ("acao_da_guia", "TrocarDeGuia", "EntrarNaPagina"):
        assert _importa(fonte, "teclado_foco", nome), f"teclado_foco_ui.py devia importar {nome} de .teclado_foco (a regra das guias é uma só, e pura)"
    assert _linhas_da_chamada(_arvore(fonte), "acao_da_guia"), "teclado_foco_ui.py não chama acao_da_guia"
    assert _chama_exec(fonte) == [], "um laço de eventos aninhado dentro de um filtro reentraria nele (a janela do teclado também é `open()`)"


def test_a_janela_importa_as_pecas_do_modulo_de_foco_pelo_nome():
    for nome in PECAS_USADAS_PELA_JANELA:
        assert _importa(_ler(JANELA), "teclado_foco_ui", nome), f"main_window.py devia fazer `from .teclado_foco_ui import {nome}`"
    assert _importa(_ler(EDITOR), "teclado_foco_ui", "preparar_guias"), "command_editor.py devia fazer `from .teclado_foco_ui import preparar_guias`"


def test_a_barra_do_alto_e_preparada_depois_de_montada():
    metodo = _metodo(_ler(JANELA), "MainWindow", "_build_toolbar")
    preparar = _linhas_da_chamada(metodo, "preparar_barra_do_alto")
    montar = _linhas_da_chamada(metodo, "self.setMenuWidget")
    assert preparar, "_build_toolbar não chama preparar_barra_do_alto(self) (T4a-2: os botões da barra viram paradas de Tab)"
    assert montar and preparar[0] > montar[-1], "preparar_barra_do_alto precisa vir DEPOIS de setMenuWidget: antes, a barra ainda não está montada"


def test_o_filtro_de_enter_nasce_com_a_janela():
    inicio = _metodo(_ler(JANELA), "MainWindow", "__init__")
    assert _linhas_da_chamada(inicio, "instalar_enter_nos_botoes"), "MainWindow.__init__ não chama instalar_enter_nos_botoes(self) (T4a-4)"
    assert _linhas_da_chamada(inicio, "instalar_enter_nos_botoes")[0] > _linhas_da_chamada(inicio, "self._build_body")[0], "o filtro vem depois de a janela estar montada"


def test_a_barra_lateral_que_rola_o_painel_fica_sem_foco():
    assert sem_foco_na_area_rolavel(_metodo(_ler(JANELA), "MainWindow", "_build_body"), "self.command_sidebar_scroll"), (
        "_build_body devia chamar self.command_sidebar_scroll.setFocusPolicy(Qt.NoFocus): um QScrollArea nasce com foco forte e seria uma parada de Tab vazia")


def test_abrir_as_duas_barras_laterais_chama_o_foco_inicial_adiado():
    fonte = _ler(JANELA)
    for nome in ("_show_command_sidebar", "_show_settings_sidebar"):
        assert chama_adiado_em_zero(_metodo(fonte, "MainWindow", nome), "foco_inicial"), (
            f"{nome} devia chamar QTimer.singleShot(0, ... foco_inicial ...) (T4a-8: adiado, porque a barra anima e o fim da animação não roda quando ela já está aberta)")


def test_fechar_as_barras_laterais_devolve_o_foco_a_lista_nos_dois_caminhos():
    fonte = _ler(JANELA)
    assert devolve_so_sem_pendencia(_metodo(fonte, "MainWindow", "_animate_command_sidebar")), (
        "o done() do fechamento animado devia chamar devolver_o_foco(self) no `else` do `if pending:` (só quando não há outra barra pendente)")
    assert devolve_no_fechamento_imediato(_metodo(fonte, "MainWindow", "_close_command_sidebar")), (
        "_close_command_sidebar(immediate=True) devia chamar devolver_o_foco(self)")


def test_o_foco_se_decide_antes_do_hide_nos_dois_caminhos_de_fechamento():
    fonte = _ler(JANELA)
    assert pergunta_antes_do_hide(_metodo(fonte, "MainWindow", "_animate_command_sidebar")), (
        "o done() do fechamento animado devia chamar foco_na_barra(self) ANTES de self.command_sidebar.hide(): o hide() joga o foco para um widget qualquer e a pergunta "
        "\"o foco estava na barra?\" deixa de ter resposta (T4a-8)")
    assert devolve_antes_do_hide(_metodo(fonte, "MainWindow", "_close_command_sidebar")), (
        "_close_command_sidebar(immediate=True) devia chamar devolver_o_foco(...) ANTES de self.command_sidebar.hide(), com a barra e o foco ainda onde estavam (T4a-8)")


def test_as_configuracoes_preparam_as_guias_e_a_faixa_oferece_as_leituras_publicas():
    fonte = _ler(EDITOR)
    inicio = _metodo(fonte, "AppSettingsDialog", "__init__")
    preparar = _linhas_da_chamada(inicio, "preparar_guias")
    assert preparar, "AppSettingsDialog.__init__ não chama preparar_guias (T4a-6 e T4a-7)"
    assert passa_o_rodape(inicio), "preparar_guias devia receber `depois=(self.buttons,)`: sem isso o Tab não chega aos botões do rodapé (T4a-7)"
    rodape = [no.lineno for no in ast.walk(inicio) if isinstance(no, ast.Assign) and any(_nome_pontuado(alvo) == "self.buttons" for alvo in no.targets)]
    assert rodape and preparar[-1] > rodape[0], "preparar_guias precisa vir DEPOIS de self.buttons existir: a ordem de Tab das Configurações inclui os botões do rodapé"
    faltam = sorted({"botoes", "paginas"} - _metodos(fonte, "ScrollableTabWidget"))
    assert not faltam, f"ScrollableTabWidget devia oferecer {faltam} (as leituras públicas de que teclado_foco_ui precisa, sem mexer em atributos privados)"
    assert sem_foco_na_area_rolavel(_metodo(fonte, "ScrollableTabWidget", "__init__"), "self._bar_scroll"), (
        "ScrollableTabWidget.__init__ devia chamar self._bar_scroll.setFocusPolicy(Qt.NoFocus): a faixa rolável das guias não pode ser uma parada de Tab")


def test_o_campo_de_texto_da_barra_de_comando_deixa_o_tab_sair():
    assert tab_muda_o_foco_do_campo(_metodo(_ler(EDITOR), "CommandDialog", "__init__"), "self.text_edit"), (
        "CommandDialog.__init__ devia chamar self.text_edit.setTabChangesFocus(True): o QTextEdit insere uma tabulação no Tab e prende o teclado no campo (T4a-11)")


def test_a_lista_nao_navega_por_tab_entre_celulas():
    assert desliga_o_tab_entre_celulas(_metodo(_ler(EDITOR), "CommandTableWidget", "__init__")), (
        "CommandTableWidget.__init__ devia chamar self.table.setTabKeyNavigation(False): o QTableView liga o Tab entre células por padrão (T4a-1)")


def test_o_ramo_do_tab_da_lista_saiu_e_o_do_delegado_de_edicao_continua():
    fonte = _ler(EDITOR)
    assert not _usa_atributo(_metodo(fonte, "CommandTableWidget", "eventFilter"), "Key_Tab"), (
        "CommandTableWidget.eventFilter ainda trata Key_Tab: o Tab devia sair da lista e ir ao widget seguinte (T4a-1)")
    assert _usa_atributo(_metodo(fonte, "ExcelLikeDelegate", "eventFilter"), "Key_Tab"), (
        "ExcelLikeDelegate.eventFilter perdeu o Key_Tab: dentro da edição de célula o Tab continua confirmando e indo para a coluna seguinte")
