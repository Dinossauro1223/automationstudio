"""A ligação da lista de atalhos (F1), das dicas com a tecla e do "Som de confirmação" com a janela principal, conferida no código-fonte (25.9, T4b; ficha
md/FICHA_TECLADO_T4B_25_9.md, decisões T4b-1 a T4b-7).

Os testes de janela (tests/gui/test_atalhos_janela.py) provam o COMPORTAMENTO, mas só rodam com o PySide6 de verdade (no Actions). Este arquivo roda em qualquer
lugar e protege a ligação em si: se numa fusão de ramos ou numa refatoração uma chamada sumir ou mudar de lugar, o teste diz qual. Quase tudo aqui é "uma linha no
lugar certo", e o lugar importa:

- `atalhos_ui.py` existe com as peças da ficha (o diálogo, abrir a lista, o tratamento do F1, as dicas, as teclas globais), usa a regra pura
  `f1_abre_a_lista` e NUNCA abre um laço de eventos aninhado (`exec`): o F1 é tratado dentro de um filtro de eventos, e a lista é `open()`, como a janela do programa;
- o F1 NÃO é um atalho do Qt (T4b-1): nem `QShortcut` nem `setShortcut` em lugar nenhum do módulo, e no pacote inteiro só existem OS TRÊS `setShortcut` de sempre
  (Ctrl+Z, Ctrl+Y e Ctrl+, nas ações da barra do alto), nos mesmos atributos e com as mesmas teclas de `ATALHOS_DE_JANELA`, a fonte do que a lista diz;
- `MainWindow.eventFilter` chama `tratar_o_f1(self, watched, event)` ANTES do ramo do Esc, devolve `True` quando o F1 abriu a lista, e o ramo do Esc CEDE enquanto a
  lista está aberta (o Esc do aplicativo vale para qualquer widget: com a barra lateral aberta ele fecharia a barra e a lista ficaria, e sem barra voltaria de tela);
- as dicas dos botões se refazem em TODO `_register_all_hotkeys` (que roda a cada mudança de atalhos), inclusive sem o gerenciador de teclas globais (o método não sai
  mais cedo), e se ligam às ações na montagem da barra (`ligar_as_dicas`, depois da última ação), que também guarda `self.btn_emergency`;
- o bip só toca se o "Som de confirmação" estiver ligado (`bip` pergunta a `som_ligado` ANTES de `QApplication.beep`), e esse bip é a ÚNICA chamada de som do pacote
  (outra, sem a pergunta, deixaria a opção calar só uma parte dos sons);
- a opção do som é uma caixa de seleção no FIM da guia Controles das Configurações, com a chave `CHAVE_DO_SOM`, e o `apply()` a grava.

O verificador (as funções `_...` abaixo) é testado à parte com trechos sintéticos (controles negativo e positivo): sem eles um teste "falharia" por qualquer motivo,
inclusive por o verificador não achar o método.
"""
import ast
import functools
import os
import pathlib

from automationstudio.atalhos_do_teclado import ATALHOS_DE_JANELA, CHAVE_DO_SOM

ROOT = pathlib.Path(os.environ.get("AS_ROOT") or pathlib.Path(__file__).resolve().parents[2])
PACOTE = ROOT / "automationstudio"
JANELA = PACOTE / "main_window.py"
EDITOR = PACOTE / "command_editor.py"
TECLADO_UI = PACOTE / "teclado_ui.py"
ATALHOS_UI = PACOTE / "atalhos_ui.py"
FUNCOES_DO_MODULO = ("tratar_o_f1", "abrir_a_lista", "lista_aberta", "teclas_globais", "atualizar_as_dicas", "ligar_as_dicas", "_fecha_a_lista_com")
USADAS_PELA_JANELA = ("atualizar_as_dicas", "lista_aberta", "ligar_as_dicas", "tratar_o_f1")
ATRIBUTO_DE_CADA_ATALHO = {"janela.desfazer": "self.act_undo", "janela.refazer": "self.act_redo", "janela.config": "self.btn_settings"}
OUTROS_SONS = ("winsound", "QSound", "QSoundEffect", "QMediaPlayer", "QAudioOutput")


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
    """As linhas em que `raiz` chama `nome` (nome pontuado inteiro: "self.setMenuWidget", "ligar_as_dicas")."""
    return sorted(no.lineno for no in ast.walk(raiz) if _nome_da_chamada(no) == nome) if raiz is not None else []


def _cita(raiz, nome: str) -> bool:
    """`raiz` fala de `nome` (como nome solto ou como último atributo): vale para a chamada direta e para quem a embrulha em lambda."""
    return raiz is not None and any((isinstance(no, ast.Name) and no.id == nome) or (isinstance(no, ast.Attribute) and no.attr == nome) for no in ast.walk(raiz))


def _importa(fonte: str, modulo: str, nome: str) -> bool:
    """`from .<modulo> import <nome>` (import relativo do pacote)."""
    return any(isinstance(no, ast.ImportFrom) and no.level == 1 and no.module == modulo and any(a.name == nome for a in no.names)
               for no in ast.walk(_arvore(fonte)))


def _chama_exec(fonte: str) -> list[str]:
    """As chamadas `.exec(...)`/`.exec_(...)` do módulo: um laço de eventos aninhado."""
    return sorted({nome for no in ast.walk(_arvore(fonte)) if (nome := _nome_da_chamada(no)) is not None and nome.rsplit(".", 1)[-1] in ("exec", "exec_")})


def _atribui(raiz, alvo: str) -> list[int]:
    """As linhas em que `raiz` atribui a `alvo` (nome pontuado: "self.btn_emergency")."""
    return sorted(no.lineno for no in ast.walk(raiz) if isinstance(no, ast.Assign) and any(_nome_pontuado(t) == alvo for t in no.targets)) if raiz is not None else []


def atalhos_de_qt(fonte: str) -> list[tuple[str, str | None]]:
    """Cada `<alvo>.setShortcut(QKeySequence("<teclas>"))` do módulo, como (alvo, teclas); `teclas` é None se o argumento não é um `QKeySequence("texto")`."""
    achados = []
    for no in ast.walk(_arvore(fonte)):
        nome = _nome_da_chamada(no)
        if nome is None or nome.rsplit(".", 1)[-1] != "setShortcut":
            continue
        alvo = nome.rsplit(".", 1)[0] if "." in nome else ""
        teclas = None
        if no.args and _nome_da_chamada(no.args[0]) == "QKeySequence" and no.args[0].args and isinstance(no.args[0].args[0], ast.Constant):
            teclas = no.args[0].args[0].value
        achados.append((alvo, teclas))
    return achados


def usa_atalho_de_qt_alem_do_set_shortcut(fonte: str) -> list[str]:
    """Os nomes de `QShortcut` e de `setShortcuts` que o módulo cita (importa, chama ou acessa): outros caminhos para um atalho do Qt tomar uma tecla."""
    achados = set()
    for no in ast.walk(_arvore(fonte)):
        if isinstance(no, ast.Name) and no.id in ("QShortcut", "setShortcuts"):
            achados.add(no.id)
        elif isinstance(no, ast.Attribute) and no.attr in ("QShortcut", "setShortcuts"):
            achados.add(no.attr)
        elif isinstance(no, ast.ImportFrom) and any(alias.name == "QShortcut" for alias in no.names):
            achados.add("QShortcut")
    return sorted(achados)


def chamadas_de_som(fonte: str) -> list[str]:
    """Tudo o que toca som no módulo: `*.beep(...)` e qualquer citação de outras APIs de som (`OUTROS_SONS`)."""
    achados = []
    for no in ast.walk(_arvore(fonte)):
        nome = _nome_da_chamada(no)
        if nome is not None and nome.rsplit(".", 1)[-1] == "beep":
            achados.append(nome)
        if isinstance(no, ast.Name) and no.id in OUTROS_SONS:
            achados.append(no.id)
        elif isinstance(no, ast.Attribute) and no.attr in OUTROS_SONS:
            achados.append(no.attr)
        elif isinstance(no, ast.Import) and any(alias.name.split(".")[0] in OUTROS_SONS for alias in no.names):
            achados.append("import " + ", ".join(alias.name for alias in no.names))
    return sorted(achados)


def _se_do_corpo(metodo) -> list:
    """Os `if` que são instruções DIRETAS do corpo do método (não os aninhados em outra estrutura)."""
    return [item for item in metodo.body if isinstance(item, ast.If)] if metodo is not None else []


def chama_o_f1_antes_do_esc(metodo) -> bool:
    """No `eventFilter`: um `if tratar_o_f1(self, watched, event):` que devolve `True`, instrução direta do corpo, ANTES do `if` do `Key_Escape`."""
    f1 = None
    for item in _se_do_corpo(metodo):
        teste = item.test
        if (_nome_da_chamada(teste) == "tratar_o_f1" and [_nome_pontuado(arg) for arg in teste.args] == ["self", "watched", "event"] and not teste.keywords
                and any(isinstance(no, ast.Return) and isinstance(no.value, ast.Constant) and no.value.value is True for corpo in item.body for no in ast.walk(corpo))):
            f1 = item
            break
    if f1 is None:
        return False
    esc = [item.lineno for item in _se_do_corpo(metodo) if _cita(item.test, "Key_Escape")]
    return bool(esc) and f1.lineno < esc[0]


def esc_cede_a_lista(metodo) -> bool:
    """O `if` do `Key_Escape` é um `e` (`and`) de condições, e DUAS delas, diretas, são as negações que fazem o Esc ceder: `not lista_aberta(self)` e `not self._teclado_editando()`.
    "Direta" importa: com um `ou` (a precedência trocada) o ramo rodaria em TODA tecla enquanto a lista estivesse fechada, e uma negação metida dentro de um `ou` não cede de verdade."""
    for item in _se_do_corpo(metodo):
        if _cita(item.test, "Key_Escape"):
            teste = item.test
            if not (isinstance(teste, ast.BoolOp) and isinstance(teste.op, ast.And)):
                return False
            negadas = [(_nome_da_chamada(v.operand), [_nome_pontuado(a) for a in v.operand.args]) for v in teste.values
                       if isinstance(v, ast.UnaryOp) and isinstance(v.op, ast.Not) and isinstance(v.operand, ast.Call)]
            return ("lista_aberta", ["self"]) in negadas and ("self._teclado_editando", []) in negadas
    return False


def refaz_as_dicas_sempre(metodo) -> bool:
    """`_register_all_hotkeys`: `atualizar_as_dicas(self)` é instrução direta do corpo, depois do `self.ativacao.registrar()`, e o método não tem `return` (sair cedo, sem o
    gerenciador de teclas globais, deixaria os balões como estavam)."""
    if metodo is None or any(isinstance(no, ast.Return) for no in ast.walk(metodo)):
        return False
    diretas = [item.lineno for item in metodo.body if isinstance(item, ast.Expr) and _nome_da_chamada(item.value) == "atualizar_as_dicas"
               and [_nome_pontuado(arg) for arg in item.value.args] == ["self"]]
    registro = _linhas_da_chamada(metodo, "self.ativacao.registrar")
    return bool(diretas and registro and diretas[0] > registro[0])


def registra_so_com_o_gerenciador(metodo) -> bool:
    """`self.ativacao.registrar()` está dentro de um `if` que cita `available` (o registro de verdade continua dependendo do gerenciador)."""
    for item in _se_do_corpo(metodo):
        if _cita(item.test, "available") and any(_nome_da_chamada(no) == "self.ativacao.registrar" for corpo in item.body for no in ast.walk(corpo)):
            return True
    return False


def liga_as_dicas_depois_da_ultima_acao(metodo) -> bool:
    """`_build_toolbar`: `ligar_as_dicas(self)` depois de a última ação da barra (`self.btn_toggle_mouse`) existir."""
    ligar = _linhas_da_chamada(metodo, "ligar_as_dicas")
    ultima = _atribui(metodo, "self.btn_toggle_mouse")
    return bool(ligar and ultima and ligar[0] > ultima[-1])


def pergunta_pelo_som_antes_do_bip(metodo) -> bool:
    """`bip`: `QApplication.beep()` mora DENTRO de um `if som_ligado(...)` e não há outro `beep` no método."""
    if metodo is None:
        return False
    toques = _linhas_da_chamada(metodo, "QApplication.beep")
    for item in _se_do_corpo(metodo):
        if any(_nome_da_chamada(no) == "som_ligado" for no in ast.walk(item.test)):
            dentro = [no.lineno for corpo in item.body for no in ast.walk(corpo) if _nome_da_chamada(no) == "QApplication.beep"]
            return len(toques) == 1 and dentro == toques and not item.orelse
    return False


def caixa_do_som_no_fim_dos_controles(metodo) -> bool:
    """`AppSettingsDialog.__init__`: `self.confirm_sound = QCheckBox(...)` criada, `.setChecked(som_ligado(main_window.visual_settings))` (marcada pelo que está gravado nas opções
    visuais, e não por um valor fixo nem por outro objeto, que não é um mapeamento e daria sempre "ligado") e `cf.addRow(self.confirm_sound)` DEPOIS da linha do `undo_ram`."""
    if metodo is None:
        return False
    criada = [no.lineno for no in ast.walk(metodo) if isinstance(no, ast.Assign) and any(_nome_pontuado(t) == "self.confirm_sound" for t in no.targets)
              and _nome_da_chamada(no.value) == "QCheckBox"]
    marcada = [no.lineno for no in ast.walk(metodo) if _nome_da_chamada(no) == "self.confirm_sound.setChecked"
               and any(_nome_da_chamada(a) == "som_ligado" and [_nome_pontuado(x) for x in a.args] == ["main_window.visual_settings"] for a in no.args)]
    linhas_do_formulario = [no for no in ast.walk(metodo) if _nome_da_chamada(no) == "cf.addRow"]
    do_undo = [no.lineno for no in linhas_do_formulario if any(_nome_pontuado(a) == "self.undo_ram" for a in no.args)]
    da_caixa = [no.lineno for no in linhas_do_formulario if [_nome_pontuado(a) for a in no.args] == ["self.confirm_sound"]]
    ultima_do_formulario = max((no.lineno for no in linhas_do_formulario), default=0)
    return bool(criada and marcada and do_undo and da_caixa and da_caixa[0] > do_undo[0] and da_caixa[0] == ultima_do_formulario)


def grava_o_som(metodo) -> bool:
    """`apply`: um dicionário com a chave do som (o nome `CHAVE_DO_SOM` ou o texto "confirm_sound") e o valor `self.confirm_sound.isChecked()`."""
    for no in ast.walk(metodo) if metodo is not None else ():
        if not isinstance(no, ast.Dict):
            continue
        for chave, valor in zip(no.keys, no.values):
            e_a_chave = (isinstance(chave, ast.Name) and chave.id == "CHAVE_DO_SOM") or (isinstance(chave, ast.Constant) and chave.value == CHAVE_DO_SOM)
            if e_a_chave and _nome_da_chamada(valor) == "self.confirm_sound.isChecked" and not valor.args:
                return True
    return False


# ------------------------------------------------------------------------------------------------ controles do verificador
_JANELA_SINTETICA = '''
from .atalhos_ui import atualizar_as_dicas, lista_aberta, ligar_as_dicas, tratar_o_f1
from .atalhos_do_teclado import CHAVE_DO_SOM, som_ligado
class MainWindow:
    def _build_toolbar(self):
        self.btn_emergency = emergency
        self.act_undo.setShortcut(QKeySequence('Ctrl+Z'))
        self.act_redo.setShortcut(QKeySequence('Ctrl+Y'))
        self.btn_settings.setShortcut(QKeySequence('Ctrl+,'))
        self.btn_toggle_mouse = toolbar.addAction('Mostrar mouse')
        ligar_as_dicas(self)
    def eventFilter(self, watched, event):
        if watched is x and event.type() == QEvent.Resize:
            pass
        if tratar_o_f1(self, watched, event):
            return True
        if event.type() == QEvent.KeyPress and event.key() == Qt.Key_Escape and not self._teclado_editando() and not lista_aberta(self):
            return True
        return super().eventFilter(watched, event)
    def _register_all_hotkeys(self):
        """Reconstrói."""
        if self.hotkey_manager.available:
            self.ativacao.registrar()
        atualizar_as_dicas(self)
class TecladoDaJanela:
    def bip(self):
        if som_ligado(getattr(self._janela, "visual_settings", None)):
            QApplication.beep()
class AppSettingsDialog:
    def __init__(self):
        self.undo_ram = QSpinBox()
        cf.addRow("Memória RAM para Undo/Redo:", self.undo_ram)
        self.confirm_sound = QCheckBox("Som de confirmação ao editar pelo teclado")
        self.confirm_sound.setChecked(som_ligado(main_window.visual_settings))
        cf.addRow(self.confirm_sound)
    def apply(self):
        visual.update({"theme_mode": 1, CHAVE_DO_SOM: self.confirm_sound.isChecked()})
'''


def _sintetico(de: str = "", para: str = "") -> str:
    """O trecho sintético com UMA troca de texto (o defeito plantado do controle); a troca precisa existir, senão o controle não controlaria nada."""
    if de:
        assert de in _JANELA_SINTETICA, de
    return _JANELA_SINTETICA.replace(de, para) if de else _JANELA_SINTETICA


def test_o_verificador_acha_os_set_shortcut_e_recusa_o_que_nao_e_um_atalho_de_texto():
    assert atalhos_de_qt(_sintetico()) == [("self.act_undo", "Ctrl+Z"), ("self.act_redo", "Ctrl+Y"), ("self.btn_settings", "Ctrl+,")]
    assert atalhos_de_qt("def f(a):\n    a.setShortcut(QKeySequence.Undo)\n    setShortcut(1)\n") == [("a", None), ("", None)], "só o texto fixo vale como sequência"
    assert atalhos_de_qt("def f(a):\n    a.setShortcuts([1])\n    a.setShortcutContext(1)\n") == [], "outros métodos de nome parecido não contam"
    assert usa_atalho_de_qt_alem_do_set_shortcut("from PySide6.QtGui import QShortcut\n") == ["QShortcut"]
    assert usa_atalho_de_qt_alem_do_set_shortcut("def f(a, q):\n    q.QShortcut(a)\n    a.setShortcuts([1])\n") == ["QShortcut", "setShortcuts"], (
        "`QShortcut` como atributo (`q.QShortcut`) e `setShortcuts` como método (`a.setShortcuts`) também contam")
    assert usa_atalho_de_qt_alem_do_set_shortcut("def f(a):\n    a.setShortcuts([1])\n") == ["setShortcuts"]
    assert usa_atalho_de_qt_alem_do_set_shortcut("def f(a):\n    return QShortcut(a)\n") == ["QShortcut"]
    assert usa_atalho_de_qt_alem_do_set_shortcut("def f(a):\n    a.setShortcut(1)\n    a.setShortcutContext(2)\n") == [], "o `setShortcut` (singular) é o contado à parte, não aqui"
    assert usa_atalho_de_qt_alem_do_set_shortcut(_sintetico()) == []


def test_o_verificador_ve_o_f1_antes_do_esc_o_retorno_verdadeiro_e_a_chamada_exata():
    janela = _sintetico()
    assert chama_o_f1_antes_do_esc(_metodo(janela, "MainWindow", "eventFilter"))
    depois = _sintetico("        if tratar_o_f1(self, watched, event):\n            return True\n", "")
    assert not chama_o_f1_antes_do_esc(_metodo(depois, "MainWindow", "eventFilter")), "sem a chamada não há F1"
    for de, para in (("tratar_o_f1(self, watched, event)", "tratar_o_f1(self, event)"), ("tratar_o_f1(self, watched, event)", "tratar_o_f1(watched, event, self)"),
                     ("tratar_o_f1(self, watched, event)", "tratar_o_f1(self, watched, event, 1)".replace(", 1)", ")")),
                     ("            return True\n        if event.type() == QEvent.KeyPress", "            return False\n        if event.type() == QEvent.KeyPress"),
                     ("            return True\n        if event.type() == QEvent.KeyPress", "            pass\n        if event.type() == QEvent.KeyPress")):
        if de == para:
            continue
        assert not chama_o_f1_antes_do_esc(_metodo(_sintetico(de, para), "MainWindow", "eventFilter")), (de, para)
    trocados = _sintetico("""        if tratar_o_f1(self, watched, event):
            return True
        if event.type() == QEvent.KeyPress and event.key() == Qt.Key_Escape and not self._teclado_editando() and not lista_aberta(self):
            return True
""", """        if event.type() == QEvent.KeyPress and event.key() == Qt.Key_Escape and not self._teclado_editando() and not lista_aberta(self):
            return True
        if tratar_o_f1(self, watched, event):
            return True
""")
    assert not chama_o_f1_antes_do_esc(_metodo(trocados, "MainWindow", "eventFilter")), "depois do Esc o F1 ainda funcionaria, mas o teste cobra a ordem da ficha"
    aninhado = _sintetico("        if tratar_o_f1(self, watched, event):\n            return True\n", "        if x:\n            if tratar_o_f1(self, watched, event):\n                return True\n")
    assert not chama_o_f1_antes_do_esc(_metodo(aninhado, "MainWindow", "eventFilter")), "dentro de outro `if` o F1 só valeria às vezes"
    assert not chama_o_f1_antes_do_esc(None)


def test_o_verificador_exige_que_o_esc_ceda_a_lista_negada_e_a_edicao():
    assert esc_cede_a_lista(_metodo(_sintetico(), "MainWindow", "eventFilter"))
    for de, para in ((" and not lista_aberta(self)", ""), ("not lista_aberta(self)", "lista_aberta(self)"), (" and not self._teclado_editando()", ""),
                     ("not lista_aberta(self)", "not lista_aberta(outra)"), ("not lista_aberta(self)", "not lista_aberta()"),
                     # a precedência trocada: o `ou` faz o ramo valer para TODA tecla com a lista fechada (e o Esc deixa de ser o único a cair nele)
                     (" and not self._teclado_editando() and not lista_aberta(self)", " and not self._teclado_editando() or not lista_aberta(self)"),
                     (" and not self._teclado_editando()", " or not self._teclado_editando()")):
        assert not esc_cede_a_lista(_metodo(_sintetico(de, para), "MainWindow", "eventFilter")), (de, para)
    trocadas = _sintetico(" and not self._teclado_editando() and not lista_aberta(self)", " and not lista_aberta(self) and not self._teclado_editando()")
    assert esc_cede_a_lista(_metodo(trocadas, "MainWindow", "eventFilter")), "a ordem das duas negações não importa"
    assert not esc_cede_a_lista(None)
    sem_esc = _sintetico("Qt.Key_Escape", "Qt.Key_Tab")
    assert not esc_cede_a_lista(_metodo(sem_esc, "MainWindow", "eventFilter")), "sem o ramo do Esc não há o que ceder"


def test_o_verificador_exige_o_refresco_das_dicas_fora_de_qualquer_if_e_sem_return():
    metodo = _metodo(_sintetico(), "MainWindow", "_register_all_hotkeys")
    assert refaz_as_dicas_sempre(metodo) and registra_so_com_o_gerenciador(metodo)
    dentro = _sintetico("        atualizar_as_dicas(self)\n", "            atualizar_as_dicas(self)\n")
    assert not refaz_as_dicas_sempre(_metodo(dentro, "MainWindow", "_register_all_hotkeys")), "dentro do `if` ele não rodaria sem o gerenciador"
    com_return = _sintetico("        if self.hotkey_manager.available:\n            self.ativacao.registrar()\n",
                            "        if not self.hotkey_manager.available:\n            return\n        self.ativacao.registrar()\n")
    assert not refaz_as_dicas_sempre(_metodo(com_return, "MainWindow", "_register_all_hotkeys")), "o `return` cedo é o que a ficha tirou"
    antes = _sintetico("        if self.hotkey_manager.available:\n            self.ativacao.registrar()\n        atualizar_as_dicas(self)\n",
                       "        atualizar_as_dicas(self)\n        if self.hotkey_manager.available:\n            self.ativacao.registrar()\n")
    assert not refaz_as_dicas_sempre(_metodo(antes, "MainWindow", "_register_all_hotkeys")), "as dicas leem o plano DEPOIS de o registro o refazer"
    sem_chamada = _sintetico("        atualizar_as_dicas(self)\n", "")
    assert not refaz_as_dicas_sempre(_metodo(sem_chamada, "MainWindow", "_register_all_hotkeys"))
    sem_registro = _sintetico("            self.ativacao.registrar()\n", "            pass\n")
    assert not refaz_as_dicas_sempre(_metodo(sem_registro, "MainWindow", "_register_all_hotkeys")) and not registra_so_com_o_gerenciador(_metodo(sem_registro, "MainWindow", "_register_all_hotkeys"))
    sem_condicao = _sintetico("        if self.hotkey_manager.available:\n            self.ativacao.registrar()\n", "        self.ativacao.registrar()\n")
    assert not registra_so_com_o_gerenciador(_metodo(sem_condicao, "MainWindow", "_register_all_hotkeys")), "o registro de verdade continua dependendo do gerenciador"
    assert not refaz_as_dicas_sempre(None) and not registra_so_com_o_gerenciador(None)


def test_o_verificador_ve_a_ligacao_das_dicas_depois_da_ultima_acao_e_o_botao_de_parar_tudo():
    metodo = _metodo(_sintetico(), "MainWindow", "_build_toolbar")
    assert liga_as_dicas_depois_da_ultima_acao(metodo) and _atribui(metodo, "self.btn_emergency")
    antes = _sintetico("        ligar_as_dicas(self)\n", "").replace("        self.btn_emergency = emergency\n", "        self.btn_emergency = emergency\n        ligar_as_dicas(self)\n")
    assert not liga_as_dicas_depois_da_ultima_acao(_metodo(antes, "MainWindow", "_build_toolbar")), "antes da última ação a barra ainda não está montada"
    sem = _sintetico("        ligar_as_dicas(self)\n", "")
    assert not liga_as_dicas_depois_da_ultima_acao(_metodo(sem, "MainWindow", "_build_toolbar"))
    sem_botao = _sintetico("        self.btn_emergency = emergency\n", "")
    assert not _atribui(_metodo(sem_botao, "MainWindow", "_build_toolbar"), "self.btn_emergency")
    assert not liga_as_dicas_depois_da_ultima_acao(None) and _atribui(None, "x") == []


def test_o_verificador_exige_o_bip_dentro_do_if_do_som_e_sozinho():
    assert pergunta_pelo_som_antes_do_bip(_metodo(_sintetico(), "TecladoDaJanela", "bip"))
    for de, para in (("        if som_ligado(getattr(self._janela, \"visual_settings\", None)):\n            QApplication.beep()\n", "        QApplication.beep()\n"),
                     ("        if som_ligado(getattr(self._janela, \"visual_settings\", None)):\n            QApplication.beep()\n",
                      "        QApplication.beep()\n        if som_ligado(getattr(self._janela, \"visual_settings\", None)):\n            pass\n"),
                     ("        if som_ligado(getattr(self._janela, \"visual_settings\", None)):\n            QApplication.beep()\n",
                      "        if som_ligado(getattr(self._janela, \"visual_settings\", None)):\n            QApplication.beep()\n        QApplication.beep()\n"),
                     ("        if som_ligado(getattr(self._janela, \"visual_settings\", None)):\n            QApplication.beep()\n",
                      "        if outra(getattr(self._janela, \"visual_settings\", None)):\n            QApplication.beep()\n"),
                     ("        if som_ligado(getattr(self._janela, \"visual_settings\", None)):\n            QApplication.beep()\n",
                      "        if som_ligado(1):\n            QApplication.beep()\n        else:\n            QApplication.beep()\n")):
        assert not pergunta_pelo_som_antes_do_bip(_metodo(_sintetico(de, para), "TecladoDaJanela", "bip")), para
    assert not pergunta_pelo_som_antes_do_bip(None)
    assert chamadas_de_som(_sintetico()) == ["QApplication.beep"]
    assert chamadas_de_som("import winsound\nwinsound.Beep(1, 1)\nx = QSoundEffect()\n") == ["QSoundEffect", "import winsound", "winsound"], "ordenadas: o ast.walk anda por largura"
    assert chamadas_de_som("def f():\n    return 1\n") == []


def test_o_verificador_acha_a_caixa_do_som_no_fim_do_formulario_e_a_gravacao_no_apply():
    inicio = _metodo(_sintetico(), "AppSettingsDialog", "__init__")
    assert caixa_do_som_no_fim_dos_controles(inicio)
    for de, para in (("        self.confirm_sound = QCheckBox(\"Som de confirmação ao editar pelo teclado\")\n", "        self.confirm_sound = QLineEdit()\n"),
                     ("        self.confirm_sound.setChecked(som_ligado(main_window.visual_settings))\n", "        self.confirm_sound.setChecked(True)\n"),
                     # marcada por OUTRA coisa que não o que está gravado nas opções visuais: `None`, o objeto das configurações do programa (não é um mapeamento: sempre "ligado"), nada
                     ("        self.confirm_sound.setChecked(som_ligado(main_window.visual_settings))\n", "        self.confirm_sound.setChecked(som_ligado(None))\n"),
                     ("        self.confirm_sound.setChecked(som_ligado(main_window.visual_settings))\n", "        self.confirm_sound.setChecked(som_ligado(main_window.settings))\n"),
                     ("        self.confirm_sound.setChecked(som_ligado(main_window.visual_settings))\n", "        self.confirm_sound.setChecked(som_ligado())\n"),
                     ("        cf.addRow(self.confirm_sound)\n", ""),
                     ("        cf.addRow(self.confirm_sound)\n", "        cf.addRow(\"Som:\", self.confirm_sound)\n"),
                     ("        cf.addRow(\"Memória RAM para Undo/Redo:\", self.undo_ram)\n        self.confirm_sound = QCheckBox(\"Som de confirmação ao editar pelo teclado\")\n"
                      "        self.confirm_sound.setChecked(som_ligado(main_window.visual_settings))\n        cf.addRow(self.confirm_sound)\n",
                      "        self.confirm_sound = QCheckBox(\"Som de confirmação ao editar pelo teclado\")\n"
                      "        self.confirm_sound.setChecked(som_ligado(main_window.visual_settings))\n        cf.addRow(self.confirm_sound)\n"
                      "        cf.addRow(\"Memória RAM para Undo/Redo:\", self.undo_ram)\n"),
                     ("        cf.addRow(self.confirm_sound)\n", "        cf.addRow(self.confirm_sound)\n        cf.addRow(\"Depois:\", self.outro)\n")):
        assert not caixa_do_som_no_fim_dos_controles(_metodo(_sintetico(de, para), "AppSettingsDialog", "__init__")), (de, para)
    assert not caixa_do_som_no_fim_dos_controles(None)
    aplicar = _metodo(_sintetico(), "AppSettingsDialog", "apply")
    assert grava_o_som(aplicar)
    com_texto = _sintetico("CHAVE_DO_SOM: self.confirm_sound.isChecked()", f'"{CHAVE_DO_SOM}": self.confirm_sound.isChecked()')
    assert grava_o_som(_metodo(com_texto, "AppSettingsDialog", "apply")), "o texto da chave também vale"
    for de, para in (("CHAVE_DO_SOM: self.confirm_sound.isChecked()", "CHAVE_DO_SOM: True"), ("CHAVE_DO_SOM: self.confirm_sound.isChecked()", "CHAVE_DO_SOM: self.confirm_sound.text()"),
                     ("CHAVE_DO_SOM: self.confirm_sound.isChecked()", "\"confirm_beep\": self.confirm_sound.isChecked()"), ("CHAVE_DO_SOM: self.confirm_sound.isChecked()", "CHAVE: self.confirm_sound.isChecked()"),
                     ("CHAVE_DO_SOM: self.confirm_sound.isChecked()", "CHAVE_DO_SOM: self.outra.isChecked()"), (", CHAVE_DO_SOM: self.confirm_sound.isChecked()", "")):
        assert not grava_o_som(_metodo(_sintetico(de, para), "AppSettingsDialog", "apply")), (de, para)
    assert not grava_o_som(None)


def test_o_verificador_acha_exec_a_importacao_relativa_e_os_nomes_do_modulo():
    assert _chama_exec("def f(d):\n    d.exec()\n") == ["d.exec"]
    assert _chama_exec("def f(d):\n    d.exec_()\n    self.dialog.exec()\n") == ["d.exec_", "self.dialog.exec"]
    assert _chama_exec("def f(d):\n    d.execucao()\n    d.open()\n") == [], "só `exec` e `exec_`: uma palavra que apenas começa por exec não é laço aninhado"
    assert _importa(_sintetico(), "atalhos_ui", "tratar_o_f1") and not _importa(_sintetico(), "atalhos_ui", "abrir_a_lista")
    assert not _importa("from atalhos_ui import tratar_o_f1\n", "atalhos_ui", "tratar_o_f1"), "import absoluto não é o import relativo do pacote"
    modulo = "def tratar_o_f1(j, o, e): ...\nclass DialogoDosAtalhos:\n    def keyPressEvent(self, e): ...\n"
    assert _funcoes_do_modulo(modulo) == {"tratar_o_f1"} and _metodos(modulo, "DialogoDosAtalhos") == {"keyPressEvent"} and _metodos(modulo, "NaoExiste") == set()


# ================================================================================================ o módulo da interface
def test_o_modulo_da_interface_existe_com_as_pecas_da_ficha():
    assert ATALHOS_UI.is_file(), "falta automationstudio/atalhos_ui.py (T4b: tudo o que é Qt do T4b mora nele)"
    fonte = _ler(ATALHOS_UI)
    faltam = sorted(set(FUNCOES_DO_MODULO) - _funcoes_do_modulo(fonte))
    assert not faltam, f"atalhos_ui.py não define: {faltam}"
    assert {"keyPressEvent"} <= _metodos(fonte, "DialogoDosAtalhos"), "o diálogo precisa tratar o F1 e o Enter na própria tecla (keyPressEvent)"


def test_o_modulo_da_interface_usa_a_regra_pura_do_f1_e_o_tradutor_de_teclas():
    assert ATALHOS_UI.is_file(), "falta automationstudio/atalhos_ui.py"
    fonte = _ler(ATALHOS_UI)
    for modulo, nome in (("atalhos_do_teclado", "f1_abre_a_lista"), ("atalhos_do_teclado", "html_da_lista"), ("atalhos_do_teclado", "secoes"),
                         ("atalhos_do_teclado", "teclas_de_controle"), ("atalhos_do_teclado", "dica_do_botao"), ("atalhos_do_teclado", "dica_do_tutorial"),
                         ("teclado_teclas", "TradutorDeTeclas")):
        assert _importa(fonte, modulo, nome), f"atalhos_ui.py devia importar {nome} de .{modulo} (a regra é uma só, e pura)"
    assert _linhas_da_chamada(_funcao(_arvore(fonte), "tratar_o_f1"), "f1_abre_a_lista"), "tratar_o_f1 devia decidir pela regra pura `f1_abre_a_lista`"
    assert _linhas_da_chamada(_funcao(_arvore(fonte), "_fecha_a_lista_com"), "f1_abre_a_lista"), (
        "`_fecha_a_lista_com` devia decidir se o F1 fecha a lista pela MESMA regra pura (a repetição do F1 segurado não pode fechá-la logo depois de aberta)")
    assert _linhas_da_chamada(_metodo(fonte, "DialogoDosAtalhos", "keyPressEvent"), "_fecha_a_lista_com"), (
        "o `keyPressEvent` do diálogo devia perguntar a `_fecha_a_lista_com`: a decisão fica fora do Qt, onde os testes unitários a veem")


def test_o_modulo_da_interface_nunca_abre_laco_de_eventos_e_abre_a_lista_com_open():
    assert ATALHOS_UI.is_file(), "falta automationstudio/atalhos_ui.py"
    fonte = _ler(ATALHOS_UI)
    assert _chama_exec(fonte) == [], "um laço de eventos aninhado dentro de um filtro reentraria nele (a janela do programa também é `open()`)"
    abrir = _funcao(_arvore(fonte), "abrir_a_lista")
    assert any(nome.endswith(".open") for nome in (_nome_da_chamada(no) for no in ast.walk(abrir) if abrir is not None) if nome), "abrir_a_lista devia abrir o diálogo com `.open()` (T4b-3)"


def test_o_modulo_da_interface_nao_cria_atalho_do_qt_e_registra_o_erro_com_a_marca_que_a_conferencia_procura():
    assert ATALHOS_UI.is_file(), "falta automationstudio/atalhos_ui.py"
    fonte = _ler(ATALHOS_UI)
    assert usa_atalho_de_qt_alem_do_set_shortcut(fonte) == [] and atalhos_de_qt(fonte) == [], (
        "o F1 é tratado no filtro de eventos (T4b-1): um atalho do Qt tomaria a tecla ANTES do teclado da lista e ninguém mais poderia pôr F1 num comando")
    assert "TECLADO_ATALHOS erro=" in fonte, "o erro vai ao log de execução com a marca `TECLADO_ATALHOS erro=` (a conferência `sem_erro_do_teclado` dos testes a procura)"


def test_a_janela_importa_as_pecas_do_modulo_da_interface_pelo_nome():
    for nome in USADAS_PELA_JANELA:
        assert _importa(_ler(JANELA), "atalhos_ui", nome), f"main_window.py devia fazer `from .atalhos_ui import {nome}`"


# ================================================================================================ as teclas de janela do Qt
def test_so_existem_tres_atalhos_de_qt_no_pacote_e_sao_os_que_a_lista_diz():
    achados = {}
    for arquivo in sorted(PACOTE.glob("*.py")):
        for alvo, teclas in atalhos_de_qt(_ler(arquivo)):
            achados.setdefault(arquivo.name, []).append((alvo, teclas))
    esperado = sorted((ATRIBUTO_DE_CADA_ATALHO[chave], teclas) for chave, teclas in ATALHOS_DE_JANELA.items())
    assert set(achados) == {"main_window.py"}, f"os atalhos de janela do Qt moram em main_window.py (_build_toolbar), e só lá: {sorted(achados)}"
    assert sorted(achados["main_window.py"], key=str) == sorted(esperado, key=str), (
        "os `setShortcut` do pacote devem ser exatamente os de `ATALHOS_DE_JANELA` (a fonte do que a lista de F1 diz): "
        f"achei {sorted(achados['main_window.py'], key=str)}, a lista diz {sorted(esperado, key=str)}")
    assert set(ATALHOS_DE_JANELA) == set(ATRIBUTO_DE_CADA_ATALHO), "uma tecla de janela nova na lista precisa de um atributo conhecido aqui (e um `setShortcut` na janela)"


def test_o_pacote_inteiro_nao_usa_qshortcut_nem_set_shortcuts():
    usados = {arquivo.name: achados for arquivo in sorted(PACOTE.glob("*.py")) if (achados := usa_atalho_de_qt_alem_do_set_shortcut(_ler(arquivo)))}
    assert not usados, ("um atalho do Qt (QShortcut, setShortcuts) toma a tecla antes do filtro do teclado e os três de janela já estão na lista de F1; um quarto "
                        f"precisa entrar em ATALHOS_DE_JANELA e neste teste de propósito: {usados}")


# ================================================================================================ a janela principal
def test_o_filtro_da_janela_trata_o_f1_antes_do_esc():
    metodo = _metodo(_ler(JANELA), "MainWindow", "eventFilter")
    assert chama_o_f1_antes_do_esc(metodo), (
        "MainWindow.eventFilter devia ter, como instrução direta e ANTES do ramo do Esc, `if tratar_o_f1(self, watched, event): return True` (T4b-1)")


def test_o_esc_do_aplicativo_cede_enquanto_a_lista_esta_aberta():
    metodo = _metodo(_ler(JANELA), "MainWindow", "eventFilter")
    assert esc_cede_a_lista(metodo), (
        "o ramo do Esc de MainWindow.eventFilter devia dizer `... and not self._teclado_editando() and not lista_aberta(self)`: o Esc do aplicativo vale para qualquer widget, "
        "e sem ceder ele fecharia a barra lateral (ou voltaria de tela) em vez de fechar a lista de atalhos")


def test_as_dicas_dos_botoes_se_refazem_em_todo_registro_de_atalhos_mesmo_sem_o_gerenciador():
    metodo = _metodo(_ler(JANELA), "MainWindow", "_register_all_hotkeys")
    assert refaz_as_dicas_sempre(metodo), (
        "_register_all_hotkeys devia chamar `atualizar_as_dicas(self)` como instrução direta, DEPOIS de `self.ativacao.registrar()`, e não ter `return` (T4b-5): "
        "sem o gerenciador de teclas globais as dicas ainda precisam se refazer")
    assert registra_so_com_o_gerenciador(metodo), "o registro de verdade (`self.ativacao.registrar()`) continua dentro de `if self.hotkey_manager.available`"


def test_as_dicas_se_ligam_na_montagem_da_barra_e_o_parar_tudo_ganha_um_atributo():
    metodo = _metodo(_ler(JANELA), "MainWindow", "_build_toolbar")
    assert _atribui(metodo, "self.btn_emergency"), "_build_toolbar devia guardar a ação de parar tudo em `self.btn_emergency` (a dica dela mostra a tecla de controle)"
    assert liga_as_dicas_depois_da_ultima_acao(metodo), "_build_toolbar devia chamar `ligar_as_dicas(self)` depois de criar a última ação da barra (T4b-5)"


def test_a_janela_nao_perdeu_os_tres_atalhos_de_qt_da_barra():
    metodo = _metodo(_ler(JANELA), "MainWindow", "_build_toolbar")
    achados = sorted((alvo, teclas) for alvo, teclas in atalhos_de_qt(_ler(JANELA)))
    assert achados == sorted((ATRIBUTO_DE_CADA_ATALHO[chave], teclas) for chave, teclas in ATALHOS_DE_JANELA.items())
    assert _linhas_da_chamada(metodo, "self.act_undo.setShortcut") and _linhas_da_chamada(metodo, "self.act_redo.setShortcut") and _linhas_da_chamada(metodo, "self.btn_settings.setShortcut")


# ================================================================================================ o som
def test_o_bip_so_toca_com_o_som_ligado_e_e_o_unico_som_do_pacote():
    assert _importa(_ler(TECLADO_UI), "atalhos_do_teclado", "som_ligado"), "teclado_ui.py devia fazer `from .atalhos_do_teclado import som_ligado` (a regra do som é uma só, e pura)"
    assert pergunta_pelo_som_antes_do_bip(_metodo(_ler(TECLADO_UI), "TecladoDaJanela", "bip")), (
        "TecladoDaJanela.bip devia ser `if som_ligado(getattr(self._janela, \"visual_settings\", None)): QApplication.beep()` (T4b-7): a opção vale na hora de tocar")
    sons = {arquivo.name: achados for arquivo in sorted(PACOTE.glob("*.py")) if (achados := chamadas_de_som(_ler(arquivo)))}
    assert sons == {"teclado_ui.py": ["QApplication.beep"]}, (
        f"o bip de teclado_ui.py é a única chamada de som do pacote; outra, sem a pergunta do som, deixaria a opção calar só uma parte dos sons: {sons}")


def test_as_configuracoes_tem_a_caixa_do_som_no_fim_dos_controles_e_o_apply_a_grava():
    fonte = _ler(EDITOR)
    assert _importa(fonte, "atalhos_do_teclado", "som_ligado") and _importa(fonte, "atalhos_do_teclado", "CHAVE_DO_SOM"), (
        "command_editor.py devia importar `som_ligado` e `CHAVE_DO_SOM` de .atalhos_do_teclado (a chave e o padrão são os do módulo puro)")
    assert caixa_do_som_no_fim_dos_controles(_metodo(fonte, "AppSettingsDialog", "__init__")), (
        "AppSettingsDialog.__init__ devia criar `self.confirm_sound = QCheckBox(...)`, marcá-la com `som_ligado(...)` e pô-la com `cf.addRow(self.confirm_sound)` como ÚLTIMA linha do "
        "formulário da guia Controles, depois da memória do desfazer (T4b-7: assim a ordem de Tab segue a que se vê)")
    assert grava_o_som(_metodo(fonte, "AppSettingsDialog", "apply")), "AppSettingsDialog.apply devia gravar `CHAVE_DO_SOM: self.confirm_sound.isChecked()` nas opções visuais"
