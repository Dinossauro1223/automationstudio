"""O comando NOVO do teclado sai igual ao da barra lateral (25.9, T3b; ficha md/FICHA_TECLADO_T3B_25_9.md, decisão T3b-5).

Não pode haver duas verdades sobre "o que é um comando novo de tecla" (T3a-6, de novo): o que `teclado_aplicar` cria (a fábrica `novo_comando`, via
`criar_provisorio` e `confirmar_provisorio`, com o conteúdo gravado por `aplicar_alvo` e `aplicar_texto`) tem de ser, campo por campo, o que o
`CommandDialog` (a barra lateral de "Adicionar comando") devolve em `result_command()` para o mesmo tipo e o mesmo conteúdo. As saídas completas
(`Command.to_dict()`, menos o `id`, que é sorteado) são comparadas.

Os padrões do núcleo (`core.TEXT_CHAR_INTERVAL`, `APP_STABLE_DEFAULT_MS`, `APP_AFTER_OPEN_DEFAULT`) são TROCADOS antes de cada comparação, por valores que
nenhum padrão tem: a barra lateral os lê cada vez que abre e a fábrica os lê na hora; se alguma das duas guardasse uma cópia do valor antigo, a comparação
(e a conferência de que o valor trocado chegou ao comando) reprovaria. (`runtime_log`, em conftest, devolve os padrões ao fim de cada teste.)

A única diferença de propósito (T3b ficha, seção 2, item 3): o início. A barra lateral mostra no "Começa em" o que o `save` da janela depois TROCA pelo
fim do comando que ficou antes; a comparação aqui põe o mesmo início nos dois lados. O início que a janela de verdade grava, e a posição, são provados
com a barra lateral e o teclado na janela principal em tests/gui/test_teclado_inserir_ponta_a_ponta.py.

Roda com o PySide6 real e, no desenvolvimento (sem Qt), contra o dublê funcional parcial (AS_TEST_QT_STUB=widgets).
"""
import pytest

pytest.importorskip("PySide6.QtWidgets")

from automationstudio import core  # noqa: E402
from automationstudio.command_editor import CommandDialog, programas_conhecidos  # noqa: E402
from automationstudio.core import AutomationMap, Command, InputType  # noqa: E402
from automationstudio.teclado_aplicar import aplicar_alvo, aplicar_texto, confirmar_provisorio, criar_provisorio  # noqa: E402

pytestmark = pytest.mark.gui

K, B, T, A = InputType.KEY, InputType.MOUSE_BUTTON, InputType.TEXT, InputType.APP_OPEN
INTERVALO, ESTAVEL_MS, DEPOIS_DE_ABRIR = 0.02, 1250, 0.45   # nenhum é o padrão do núcleo
PROGRAMA_PADRAO = programas_conhecidos()[0][1]                  # o primeiro da lista: o que o comando novo de aplicativo traz
OUTRO_PROGRAMA = programas_conhecidos()[1][1]                   # outro da lista: o caso em que o dono ESCOLHE um programa
assert OUTRO_PROGRAMA != PROGRAMA_PADRAO


def _mapa() -> AutomationMap:
    """Um comando antes (a posição do novo é a 1), terminando num instante na grade do milissegundo, que é como a barra lateral guarda os tempos."""
    return AutomationMap(name="Simetria do novo", commands=[Command(id="antes", type=K, target="Z", start=0.5, duration=0.25)])


def _sem_id(comando: dict) -> dict:
    return {campo: valor for campo, valor in comando.items() if campo != "id"}


def _trocar_os_padroes() -> None:
    core.set_runtime_defaults(text_char_interval=INTERVALO, app_stable_ms=ESTAVEL_MS, app_after_open=DEPOIS_DE_ABRIR)


def _pela_barra(tipo, inicio: float, preencher) -> dict:
    """O comando novo como a barra lateral o devolve: um `CommandDialog` sem comando, o tipo escolhido, o conteúdo e o início preenchidos."""
    dialogo = CommandDialog()
    dialogo.type_combo.setCurrentIndex(dialogo.type_combo.findData(tipo))
    preencher(dialogo)
    dialogo.start.setValue(inicio)
    return _sem_id(dialogo.result_command().to_dict())


def _pelo_teclado(tipo, programa: str, gravar) -> dict:
    """O comando novo como o teclado o cria: provisório na posição 1 (desativado), o conteúdo gravado nele (se `gravar`) e a confirmação."""
    mapa = _mapa()
    marca = criar_provisorio(mapa, 1, tipo, programa)
    assert mapa.commands[1].enabled is False, "o provisório nasce desativado"
    if gravar is not None:
        resultado = gravar(mapa, marca)
        assert resultado.ok, resultado.mensagem
    resultado = confirmar_provisorio(mapa, marca)
    assert resultado.ok, resultado.mensagem
    assert mapa.commands[1].enabled is True, "confirmar ativa"
    return _sem_id(mapa.commands[1].to_dict())


def _botao(dialogo, nome: str) -> None:
    dialogo.target_combo.setCurrentIndex(dialogo.target_combo.findData(nome))


def _programa(dialogo, exe: str) -> None:
    dialogo.target_combo.setCurrentIndex(dialogo.target_combo.findData(exe))


# (nome, tipo, programa da fábrica, o que a barra preenche, o que o teclado grava no provisório; None = nada: o valor é o padrão)
CASOS = [
    ("tecla-q", K, "", lambda d: d.target_combo.setCurrentText("Q"), lambda m, k: aplicar_alvo(m, k, "Q")),
    ("tecla-padrao", K, "", lambda d: d.target_combo.setCurrentText("A"), None),
    ("botao-esquerdo-padrao", B, "", lambda d: _botao(d, "left"), None),
    ("botao-direito", B, "", lambda d: _botao(d, "right"), lambda m, k: aplicar_alvo(m, k, "right")),
    ("texto", T, "", lambda d: d.text_edit.setPlainText("texto novo com acentuação"), lambda m, k: aplicar_texto(m, k, "texto novo com acentuação")),
    ("aplicativo-padrao", A, PROGRAMA_PADRAO, lambda d: _programa(d, PROGRAMA_PADRAO), None),
    ("aplicativo-outro", A, PROGRAMA_PADRAO, lambda d: _programa(d, OUTRO_PROGRAMA), lambda m, k: aplicar_alvo(m, k, OUTRO_PROGRAMA)),
]
IDS = [caso[0] for caso in CASOS]


@pytest.mark.parametrize("nome, tipo, programa, preencher, gravar", CASOS, ids=IDS)
def test_o_comando_novo_sai_igual_pela_barra_lateral_e_pelo_teclado(gui, nome, tipo, programa, preencher, gravar):
    _trocar_os_padroes()
    inicio = _mapa().commands[0].effective_end
    pelo_teclado = _pelo_teclado(tipo, programa, gravar)
    pela_barra = _pela_barra(tipo, inicio, preencher)
    assert pelo_teclado == pela_barra
    assert pelo_teclado["start"] == pytest.approx(inicio), "o início do comando novo é o fim do que ficou antes"


def test_os_padroes_trocados_do_nucleo_chegam_aos_dois_comandos(gui):
    """A conferência que dá sentido à comparação acima: com os padrões trocados, o comando de aplicativo e o de texto trazem os valores NOVOS (e não os de
    antes), tanto pela barra lateral quanto pelo teclado."""
    _trocar_os_padroes()
    inicio = _mapa().commands[0].effective_end
    for tipo, programa, preencher, gravar in (
            (A, PROGRAMA_PADRAO, lambda d: _programa(d, PROGRAMA_PADRAO), None),
            (T, "", lambda d: d.text_edit.setPlainText("abc"), lambda m, k: aplicar_texto(m, k, "abc"))):
        for lado, comando in (("teclado", _pelo_teclado(tipo, programa, gravar)), ("barra lateral", _pela_barra(tipo, inicio, preencher))):
            assert comando["wait_stable_ms"] == ESTAVEL_MS, f"{lado}: a espera de estabilizar não é a configurada agora"
            assert comando["wait_after_open"] == pytest.approx(DEPOIS_DE_ABRIR), f"{lado}: a espera depois de abrir não é a configurada agora"
    texto = _pelo_teclado(T, "", lambda m, k: aplicar_texto(m, k, "abc"))
    assert texto["duration"] == pytest.approx(core.calculate_text_duration("abc")) and texto["duration"] > 0, "a duração do texto usa o intervalo de agora"


def test_o_aplicativo_novo_nasce_sem_processo_esperado_como_o_da_barra_lateral(gui):
    """O ponto em que a barra lateral e a fábrica podiam divergir sem ninguém ver: o programa escolhido na lista NÃO preenche o processo esperado (ficha, seção
    2, item 3); o motor então espera o do próprio programa. Os dois devolvem o campo vazio."""
    _trocar_os_padroes()
    inicio = _mapa().commands[0].effective_end
    assert _pelo_teclado(A, PROGRAMA_PADRAO, None)["wait_process"] == ""
    assert _pela_barra(A, inicio, lambda d: _programa(d, PROGRAMA_PADRAO))["wait_process"] == ""
