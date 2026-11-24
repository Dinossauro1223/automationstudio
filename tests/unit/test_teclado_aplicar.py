"""Gravar no mapa o que a edição pelo teclado decidiu (25.9, T3a): `automationstudio/teclado_aplicar.py`.

Ficha: md/FICHA_TECLADO_T3_25_9.md (decisões T3-6 e T3-13). O controlador (`teclado_edicao.py`) decide *o que* mudar e devolve um efeito
(`AplicarAlvo`, `AplicarTexto`, `AplicarTempo`, `AplicarEspera`); este módulo é o único que toca o mapa. As regras, todas provadas aqui:

- **as mesmas da barra lateral** (tecla em maiúsculas, texto com a duração recalculada...): não pode haver duas verdades sobre "o que é
  editar uma tecla". A simetria com a barra de verdade está em tests/gui/test_teclado_aplicar_simetria.py;
- **tudo ou nada**: o que é recusado deixa o mapa EXATAMENTE como estava (provado comparando `to_dict()` de todos os comandos);
- **só muda o que foi pedido**: o resto do comando e os outros comandos ficam como estavam (a barra lateral reescreve o comando inteiro;
  a edição pelo teclado, não);
- **antes de gravar, confere** que o comando ainda é o mesmo da hora em que a linha foi marcada (índice, id e tipo): se a lista mudou por
  outro caminho no meio da edição, não grava no comando errado.

A segunda metade do arquivo é do T3b (md/FICHA_TECLADO_T3B_25_9.md): o COMANDO NOVO. A fábrica (`novo_comando`) monta o comando com os
campos que a barra lateral grava; o provisório (`criar_provisorio`) o põe no mapa DESATIVADO, para a execução o ignorar até a confirmação;
`confirmar_provisorio` o ativa e `remover_provisorio` devolve o mapa IDÊNTICO ao de antes. A simetria com a barra lateral de verdade está
em tests/gui/test_teclado_novo_simetria.py.

Lógica pura, sem Qt: roda aqui com os três mapas reais do dono como acessório fixo.
"""
from __future__ import annotations

import copy
import random

import pytest

from automationstudio import core
from automationstudio.core import (MOUSE_BUTTON_NAMES, ActionType, AutomationMap, Command, InputType, build_timeline, calculate_text_duration,
                                   map_from_json)
from automationstudio.teclado_aplicar import (BOTAO_PADRAO, DURACAO_PADRAO, MENSAGEM_MUDOU, TECLA_PADRAO, TEXTO_PADRAO, TIPOS_DO_NOVO, Marca,
                                              Resultado, aplicar_alvo, aplicar_espera, aplicar_tempo, aplicar_texto, confirmar_provisorio,
                                              criar_provisorio, lugar_do_novo, marcar, nome_do_processo, novo_comando, remover_provisorio,
                                              resumo_do_comando, resumo_do_conteudo)
from automationstudio.teclado_edicao import TETO, formatar_segundos, linha_info_de

MAPAS = ["Click genshin", "Exemplo — Primeira automação", "Flins combo"]
IDS_MAPAS = ["click-genshin", "exemplo", "flins-combo"]

K, B, T, A, M, W = InputType.KEY, InputType.MOUSE_BUTTON, InputType.TEXT, InputType.APP_OPEN, InputType.MOUSE_MOVE, InputType.WAIT
# Os índices do mapa de teste (`_misto`): um comando de cada tipo, mais as duas formas de tecla que não têm tempo apertado.
TECLA, BOTAO, TEXTO, APLICATIVO, MOVER, ESPERAR, SO_APERTA, SO_SOLTA = range(8)


def _misto() -> AutomationMap:
    """Um de cada: tecla E (0–0,2), botão (0,5), texto (1,0), Bloco de Notas com sincronização própria (1,5), movimento (3,0), espera (3,5), e
    uma tecla só apertada e uma só solta. Os campos que a edição NÃO pode tocar (descrição, grupo, sincronização...) estão preenchidos."""
    return AutomationMap(name="Misto", commands=[
        Command(id="t1", type=K, target="E", start=0.0, duration=0.2, delay=0.05, delay_suggested=0.05, description="primeira", group="G", group_id="g1"),
        Command(id="b1", type=B, target="left", start=0.5, duration=0.1, description="clique"),
        Command(id="x1", type=T, text="olá", start=1.0, duration=0.0, delay=0.1, delay_suggested=0.1),
        Command(id="a1", type=A, target="notepad.exe", wait_process="notepad.exe", wait_timeout=5.0, wait_stable_ms=700,
                wait_after_open=0.4, start=1.5, description="abre"),
        Command(id="m1", type=M, x=10, y=20, start=3.0),
        Command(id="w1", type=W, start=3.5),
        Command(id="t2", type=K, target="Q", action=ActionType.PRESS, start=4.0),
        Command(id="t3", type=K, target="Q", action=ActionType.RELEASE, start=4.5),
    ])


def _foto(mapa: AutomationMap) -> list[dict]:
    """O estado completo de todos os comandos, para comparar antes e depois."""
    return copy.deepcopy([c.to_dict() for c in mapa.commands])


def _mudou(antes: list[dict], depois: list[dict]) -> dict:
    """{(índice, campo): (antes, depois)} só do que difere. Vazio = nada mudou."""
    assert len(antes) == len(depois), "o número de comandos mudou"
    achados = {}
    for i, (a, d) in enumerate(zip(antes, depois)):
        for campo in a:
            if a[campo] != d[campo]:
                achados[(i, campo)] = (a[campo], d[campo])
    return achados


def _recusa(mapa: AutomationMap, antes: list[dict], resultado: Resultado) -> None:
    """O que toda recusa tem: ok falso, uma frase para a barra de status, nenhum aviso de sucesso, e o mapa EXATAMENTE como estava."""
    assert isinstance(resultado, Resultado)
    assert resultado.ok is False
    assert resultado.mensagem.strip(), "a recusa precisa dizer por quê (a barra de status mostra esta frase)"
    assert resultado.aviso == ""
    assert _foto(mapa) == antes, "uma gravação recusada não pode mudar nada"


def _sucesso(resultado: Resultado) -> None:
    assert isinstance(resultado, Resultado)
    assert resultado.ok is True
    assert resultado.mensagem == ""


# ------------------------------------------------------------------------------------------------ a marca da linha
def test_marcar_guarda_o_indice_o_id_e_o_tipo_do_comando():
    mapa = _misto()
    assert marcar(mapa, TEXTO) == Marca(indice=TEXTO, id="x1", tipo=T)
    assert marcar(mapa, BOTAO) == Marca(indice=BOTAO, id="b1", tipo=B)


@pytest.mark.parametrize("indice", [-1, 8, 99], ids=["negativo", "logo-depois-do-fim", "longe"])
def test_marcar_recusa_indice_fora_do_mapa(indice):
    """O índice negativo do Python (-1 = o último) valeria em silêncio: aqui é erro, como em `gap_before`."""
    with pytest.raises(IndexError):
        marcar(_misto(), indice)


def test_marcar_num_mapa_vazio_recusa():
    with pytest.raises(IndexError):
        marcar(AutomationMap(name="Vazio", commands=[]), 0)


# ------------------------------------------------------------------------------------------------ a conferência antes de gravar
CHAMADAS = {
    "alvo": (TECLA, lambda mapa, marca: aplicar_alvo(mapa, marca, "Z")),
    "texto": (TEXTO, lambda mapa, marca: aplicar_texto(mapa, marca, "novo")),
    "tempo": (TECLA, lambda mapa, marca: aplicar_tempo(mapa, marca, 0.5)),
    "espera": (BOTAO, lambda mapa, marca: aplicar_espera(mapa, marca, 1.0)),
}
QUATRO = sorted(CHAMADAS)


@pytest.mark.parametrize("quem", QUATRO)
def test_as_quatro_gravacoes_funcionam_quando_a_marca_confere(quem):
    """A linha de base dos testes de conferência: sem mudança nenhuma no mapa, a mesma chamada grava."""
    indice, chamar = CHAMADAS[quem]
    mapa = _misto()
    antes = _foto(mapa)
    _sucesso(chamar(mapa, marcar(mapa, indice)))
    assert _foto(mapa) != antes


@pytest.mark.parametrize("quem", QUATRO)
def test_a_lista_encolheu_e_a_linha_marcada_nao_existe_mais(quem):
    """A linha 7 foi marcada quando o mapa tinha oito comandos; agora tem três (apagaram, ou desfizeram) e o índice não existe."""
    _indice, chamar = CHAMADAS[quem]
    mapa = _misto()
    marca = marcar(mapa, SO_SOLTA)
    del mapa.commands[3:]
    antes = _foto(mapa)
    resultado = chamar(mapa, marca)
    _recusa(mapa, antes, resultado)
    assert resultado.mensagem == MENSAGEM_MUDOU


@pytest.mark.parametrize("quem", QUATRO)
def test_indice_negativo_nao_vale_mesmo_que_o_ultimo_comando_combine(quem):
    """`commands[-1]` existe e pode até ter o mesmo id e tipo: ainda assim a marca é inválida."""
    _indice, chamar = CHAMADAS[quem]
    mapa = _misto()
    ultimo = mapa.commands[-1]
    antes = _foto(mapa)
    resultado = chamar(mapa, Marca(indice=-1, id=ultimo.id, tipo=ultimo.type))
    _recusa(mapa, antes, resultado)
    assert resultado.mensagem == MENSAGEM_MUDOU


@pytest.mark.parametrize("quem", QUATRO)
def test_outro_comando_ocupa_a_linha_marcada(quem):
    """A lista mudou por outro caminho (apagar, mover, desfazer) e agora a linha é de outro comando: não grava nele."""
    indice, chamar = CHAMADAS[quem]
    mapa = _misto()
    marca = marcar(mapa, indice)
    mapa.commands[indice].id = "outro"  # o mesmo tipo, mas já não é o comando que foi marcado
    antes = _foto(mapa)
    resultado = chamar(mapa, marca)
    _recusa(mapa, antes, resultado)
    assert resultado.mensagem == MENSAGEM_MUDOU


@pytest.mark.parametrize("quem", QUATRO)
def test_o_comando_marcado_mudou_de_tipo(quem):
    indice, chamar = CHAMADAS[quem]
    mapa = _misto()
    marca = marcar(mapa, indice)
    mapa.commands[indice].type = M if mapa.commands[indice].type != M else K
    antes = _foto(mapa)
    resultado = chamar(mapa, marca)
    _recusa(mapa, antes, resultado)
    assert resultado.mensagem == MENSAGEM_MUDOU


# ------------------------------------------------------------------------------------------------ tecla
@pytest.mark.parametrize("valor, esperado", [("q", "Q"), ("Q", "Q"), (" q ", "Q"), ("ç", "Ç"), ("f13", "F13"), ("numenter", "NUMENTER"),
                                             ("pageup", "PAGEUP"), ("7", "7")],
                         ids=["minuscula", "maiuscula", "com-espacos", "cedilha", "f13", "numenter", "pageup", "digito"])
def test_a_tecla_vai_em_maiusculas_como_na_barra_lateral(valor, esperado):
    mapa = _misto()
    antes = _foto(mapa)
    _sucesso(aplicar_alvo(mapa, marcar(mapa, TECLA), valor))
    assert mapa.commands[TECLA].target == esperado
    assert _mudou(antes, _foto(mapa)) == ({(TECLA, "target"): ("E", esperado)} if esperado != "E" else {})


@pytest.mark.parametrize("indice", [TECLA, SO_APERTA, SO_SOLTA], ids=["apertar-e-soltar", "so-aperta", "so-solta"])
def test_so_a_tecla_muda_em_qualquer_forma_de_tecla(indice):
    """O comportamento (apertar, soltar, os dois), o tempo, a descrição, o grupo: nada disso é tocado."""
    mapa = _misto()
    antes = _foto(mapa)
    _sucesso(aplicar_alvo(mapa, marcar(mapa, indice), "Z"))
    assert _mudou(antes, _foto(mapa)) == {(indice, "target"): (antes[indice]["target"], "Z")}


def test_a_mesma_tecla_e_aceita_e_nada_muda():
    mapa = _misto()
    antes = _foto(mapa)
    _sucesso(aplicar_alvo(mapa, marcar(mapa, TECLA), "E"))
    assert _foto(mapa) == antes


@pytest.mark.parametrize("valor", ["", "   ", "\t\n", None], ids=["vazia", "espacos", "tabulacao", "nada"])
def test_tecla_vazia_e_recusada(valor):
    mapa = _misto()
    antes = _foto(mapa)
    _recusa(mapa, antes, aplicar_alvo(mapa, marcar(mapa, TECLA), valor))


# ------------------------------------------------------------------------------------------------ botão do mouse
@pytest.mark.parametrize("nome", list(MOUSE_BUTTON_NAMES))
def test_cada_botao_que_o_modelo_conhece_e_gravado(nome):
    mapa = _misto()
    antes = _foto(mapa)
    _sucesso(aplicar_alvo(mapa, marcar(mapa, BOTAO), nome))
    assert mapa.commands[BOTAO].target == nome
    assert [e for e in mapa.validate() if "botão do mouse" in e] == []
    assert set(_mudou(antes, _foto(mapa))) <= {(BOTAO, "target")}


@pytest.mark.parametrize("valor, esperado", [("X1", "x1"), (" Right ", "right"), ("MIDDLE", "middle")], ids=["maiuscula", "com-espacos", "tudo-maiusculo"])
def test_o_botao_vai_em_minusculas_como_o_motor_compara(valor, esperado):
    mapa = _misto()
    _sucesso(aplicar_alvo(mapa, marcar(mapa, BOTAO), valor))
    assert mapa.commands[BOTAO].target == esperado


@pytest.mark.parametrize("valor", ["", "x3", "esquerdo", "left;right", "middle2", None], ids=["vazio", "x3", "portugues", "dois", "sufixo", "nada"])
def test_botao_que_nao_existe_e_recusado(valor):
    mapa = _misto()
    antes = _foto(mapa)
    _recusa(mapa, antes, aplicar_alvo(mapa, marcar(mapa, BOTAO), valor))


# ------------------------------------------------------------------------------------------------ programa
def test_o_programa_e_gravado_sem_aspas_nem_espacos_nas_pontas():
    mapa = _misto()
    _sucesso(aplicar_alvo(mapa, marcar(mapa, APLICATIVO), '  "C:\\Programas\\Foo\\foo.exe"  '))
    assert mapa.commands[APLICATIVO].target == "C:\\Programas\\Foo\\foo.exe"


def test_o_processo_esperado_acompanha_quando_era_o_do_programa_antigo():
    """Trocar só o alvo deixaria a automação esperando o Bloco de Notas, que nunca abriria, até o tempo limite."""
    mapa = _misto()
    antes = _foto(mapa)
    resultado = aplicar_alvo(mapa, marcar(mapa, APLICATIVO), "msedge.exe")
    _sucesso(resultado)
    assert resultado.aviso == ""
    assert (mapa.commands[APLICATIVO].target, mapa.commands[APLICATIVO].wait_process) == ("msedge.exe", "msedge.exe")
    assert set(_mudou(antes, _foto(mapa))) == {(APLICATIVO, "target"), (APLICATIVO, "wait_process")}


def test_acompanha_sem_diferenciar_maiusculas_e_pelo_nome_do_arquivo():
    mapa = _misto()
    mapa.commands[APLICATIVO].target = "C:\\Windows\\System32\\NOTEPAD.EXE"
    mapa.commands[APLICATIVO].wait_process = "notepad.exe"
    _sucesso(aplicar_alvo(mapa, marcar(mapa, APLICATIVO), "C:\\Apps\\Foo\\foo.exe"))
    assert mapa.commands[APLICATIVO].wait_process == "foo.exe"


def test_as_aspas_do_programa_antigo_nao_enganam_a_comparacao():
    mapa = _misto()
    mapa.commands[APLICATIVO].target = '  "C:\\Apps\\Foo\\foo.exe" '
    mapa.commands[APLICATIVO].wait_process = "FOO.EXE"
    _sucesso(aplicar_alvo(mapa, marcar(mapa, APLICATIVO), "bar.exe"))
    assert mapa.commands[APLICATIVO].wait_process == "bar.exe"


def test_o_preset_da_calculadora_tem_dois_nomes_e_acompanha_inteiro():
    """O preset "Calculadora" é `CalculatorApp.exe;calc.exe` (o mesmo texto no alvo e no processo): trocá-lo leva o processo junto."""
    mapa = _misto()
    mapa.commands[APLICATIVO].target = "CalculatorApp.exe;calc.exe"
    mapa.commands[APLICATIVO].wait_process = "CalculatorApp.exe;calc.exe"
    _sucesso(aplicar_alvo(mapa, marcar(mapa, APLICATIVO), "notepad.exe"))
    assert mapa.commands[APLICATIVO].wait_process == "notepad.exe"


def test_sem_processo_esperado_continua_sem():
    """Nunca criar uma espera que o dono não tinha."""
    mapa = _misto()
    mapa.commands[APLICATIVO].wait_process = ""
    resultado = aplicar_alvo(mapa, marcar(mapa, APLICATIVO), "msedge.exe")
    _sucesso(resultado)
    assert mapa.commands[APLICATIVO].wait_process == ""
    assert resultado.aviso == ""


def test_um_processo_esperado_diferente_continua_e_o_aviso_diz_qual():
    mapa = _misto()
    mapa.commands[APLICATIVO].wait_process = "chrome.exe"
    resultado = aplicar_alvo(mapa, marcar(mapa, APLICATIVO), "msedge.exe")
    _sucesso(resultado)
    assert mapa.commands[APLICATIVO].target == "msedge.exe"
    assert mapa.commands[APLICATIVO].wait_process == "chrome.exe", "o dono escolheu esse processo: não é do teclado trocá-lo"
    assert "chrome.exe" in resultado.aviso and "Shift+Enter" in resultado.aviso


def test_o_resto_da_sincronizacao_nao_muda():
    mapa = _misto()
    antes = _foto(mapa)
    _sucesso(aplicar_alvo(mapa, marcar(mapa, APLICATIVO), "msedge.exe"))
    comando = mapa.commands[APLICATIVO]
    assert (comando.wait_timeout, comando.wait_stable_ms, comando.wait_after_open, comando.description) == (5.0, 700, 0.4, "abre")
    assert set(_mudou(antes, _foto(mapa))) == {(APLICATIVO, "target"), (APLICATIVO, "wait_process")}


@pytest.mark.parametrize("valor", ["", "   ", '""', None], ids=["vazio", "espacos", "so-aspas", "nada"])
def test_programa_vazio_e_recusado(valor):
    mapa = _misto()
    antes = _foto(mapa)
    _recusa(mapa, antes, aplicar_alvo(mapa, marcar(mapa, APLICATIVO), valor))


@pytest.mark.parametrize("valor", ["C:\\", ".", "\\"], ids=["raiz-do-disco", "ponto", "barra"])
def test_programa_sem_nome_de_arquivo_e_recusado(valor):
    """Se o nome fosse vazio o processo esperado ficaria vazio (a sincronização sumiria em silêncio) ou o antigo (esperando para sempre)."""
    mapa = _misto()
    antes = _foto(mapa)
    _recusa(mapa, antes, aplicar_alvo(mapa, marcar(mapa, APLICATIVO), valor))


@pytest.mark.parametrize("alvo, esperado", [
    ("notepad.exe", "notepad.exe"),
    ("C:\\Windows\\System32\\notepad.exe", "notepad.exe"),
    ('"C:\\Program Files\\Foo\\foo.exe"', "foo.exe"),
    ("  msedge.exe  ", "msedge.exe"),
    ("C:/Apps/bar.exe", "bar.exe"),
    ("C:\\Apps\\Pasta\\\\", "Pasta"),
    ("CalculatorApp.exe;calc.exe", "CalculatorApp.exe;calc.exe"),
    ("", ""), (None, ""), ("C:\\", ""),
], ids=["simples", "caminho", "aspas", "espacos", "barra-normal", "barra-no-fim", "dois-nomes", "vazio", "nada", "raiz"])
def test_nome_do_processo_e_o_nome_do_arquivo_do_programa(alvo, esperado):
    assert nome_do_processo(alvo) == esperado


# ------------------------------------------------------------------------------------------------ o alvo só vale onde há alvo
@pytest.mark.parametrize("indice", [TEXTO, MOVER, ESPERAR], ids=["texto", "mover", "esperar"])
def test_tipo_sem_tecla_botao_ou_programa_e_recusado(indice):
    mapa = _misto()
    antes = _foto(mapa)
    resultado = aplicar_alvo(mapa, marcar(mapa, indice), "Z")
    _recusa(mapa, antes, resultado)
    assert "tecla" in resultado.mensagem and "programa" in resultado.mensagem


# ------------------------------------------------------------------------------------------------ texto
def test_o_texto_e_gravado_com_a_duracao_recalculada():
    """Como a barra lateral: `duração = calculate_text_duration(texto)`. O intervalo por caractere é fixado para o número ser conferível à mão."""
    core.set_runtime_defaults(text_char_interval=0.05)
    mapa = _misto()
    _sucesso(aplicar_texto(mapa, marcar(mapa, TEXTO), "abcd"))
    comando = mapa.commands[TEXTO]
    assert comando.text == "abcd"
    assert comando.duration == pytest.approx(0.2)
    assert comando.duration == calculate_text_duration("abcd")


def test_so_o_texto_e_a_duracao_mudam():
    core.set_runtime_defaults(text_char_interval=0.02)  # com intervalo 0 (o padrão dos testes) a duração calculada seria 0 e não mudaria
    mapa = _misto()
    antes = _foto(mapa)
    _sucesso(aplicar_texto(mapa, marcar(mapa, TEXTO), "um texto bem mais comprido do que o de antes"))
    assert set(_mudou(antes, _foto(mapa))) == {(TEXTO, "text"), (TEXTO, "duration")}, "o atraso, o início, a descrição e os outros comandos ficam"


def test_o_texto_nao_e_aparado_nem_mexido():
    """A barra lateral grava o texto como veio: espaços, acentos e o que mais houver."""
    mapa = _misto()
    _sucesso(aplicar_texto(mapa, marcar(mapa, TEXTO), "  Olá,  mundo ção ✓ "))
    assert mapa.commands[TEXTO].text == "  Olá,  mundo ção ✓ "


def test_o_mesmo_texto_e_aceito_e_so_corrige_a_duracao_se_estava_errada():
    """O mapa real "Exemplo" guarda a duração 0 num comando de texto (o modelo calcula pelo texto): gravar o mesmo texto a acerta, como a barra lateral."""
    core.set_runtime_defaults(text_char_interval=0.05)
    mapa = _misto()
    assert mapa.commands[TEXTO].duration == 0.0
    _sucesso(aplicar_texto(mapa, marcar(mapa, TEXTO), "olá"))
    assert mapa.commands[TEXTO].text == "olá"
    assert mapa.commands[TEXTO].duration == pytest.approx(0.15)


def test_texto_vazio_e_recusado():
    mapa = _misto()
    antes = _foto(mapa)
    _recusa(mapa, antes, aplicar_texto(mapa, marcar(mapa, TEXTO), ""))
    _recusa(mapa, antes, aplicar_texto(mapa, marcar(mapa, TEXTO), None))


@pytest.mark.parametrize("indice", [TECLA, BOTAO, APLICATIVO, MOVER, ESPERAR], ids=["tecla", "botao", "aplicativo", "mover", "esperar"])
def test_texto_num_comando_que_nao_e_de_texto_e_recusado(indice):
    mapa = _misto()
    antes = _foto(mapa)
    _recusa(mapa, antes, aplicar_texto(mapa, marcar(mapa, indice), "novo"))


# ------------------------------------------------------------------------------------------------ tempo apertado
@pytest.mark.parametrize("indice", [TECLA, BOTAO], ids=["tecla", "botao"])
def test_o_tempo_apertado_vai_direto_na_duracao_sem_empurrar_ninguem(indice):
    """D4: como a célula "Duração" da tabela, o tempo de um comando não muda o início dos seguintes."""
    mapa = _misto()
    antes = _foto(mapa)
    _sucesso(aplicar_tempo(mapa, marcar(mapa, indice), 0.75))
    assert mapa.commands[indice].duration == 0.75
    assert _mudou(antes, _foto(mapa)) == {(indice, "duration"): (antes[indice]["duration"], 0.75)}


@pytest.mark.parametrize("valor, esperado", [(0.30000000000000004, 0.3), (0.1234, 0.123), (0.0996, 0.1), (3600.0, 3600.0), (0.001, 0.001)],
                         ids=["ruido-de-float", "quarta-casa", "arredonda-para-cima", "o-teto", "o-menor-do-milissegundo"])
def test_o_tempo_e_arredondado_ao_milissegundo(valor, esperado):
    mapa = _misto()
    _sucesso(aplicar_tempo(mapa, marcar(mapa, TECLA), valor))
    assert mapa.commands[TECLA].duration == esperado


@pytest.mark.parametrize("valor", [0.0, -1.0, 0.0004, float("nan"), float("inf"), float("-inf"), 3600.001, TETO + 1, None, "abc"],
                         ids=["zero", "negativo", "abaixo-do-milissegundo", "nan", "infinito", "menos-infinito", "acima-do-teto", "bem-acima", "nada", "texto"])
def test_tempo_invalido_e_recusado(valor):
    """Duração 0 num "apertar e soltar" é erro do modelo (a tecla ficaria presa): a barra lateral também a recusa."""
    mapa = _misto()
    antes = _foto(mapa)
    _recusa(mapa, antes, aplicar_tempo(mapa, marcar(mapa, TECLA), valor))


@pytest.mark.parametrize("indice", [SO_APERTA, SO_SOLTA, TEXTO, APLICATIVO, MOVER, ESPERAR], ids=["so-aperta", "so-solta", "texto", "aplicativo", "mover", "esperar"])
def test_comando_sem_tempo_apertado_e_recusado_com_o_motivo_do_controlador(indice):
    """O motivo é o mesmo que `linha_info_de` dá ao controlador: uma fonte só."""
    mapa = _misto()
    antes = _foto(mapa)
    resultado = aplicar_tempo(mapa, marcar(mapa, indice), 0.5)
    _recusa(mapa, antes, resultado)
    assert resultado.mensagem == linha_info_de(mapa, indice).tempo_motivo != ""


# ------------------------------------------------------------------------------------------------ espera
def _tres() -> AutomationMap:
    """A 0–1,0; B começa em 1,5 (0,5 depois do fim de A); C em 2,2 (0,2 depois do fim de B)."""
    def tecla(id_, inicio, duracao):
        return Command(id=id_, type=K, target="E", start=inicio, duration=duracao)
    return AutomationMap(name="T", commands=[tecla("A", 0.0, 1.0), tecla("B", 1.5, 0.5), tecla("C", 2.2, 0.2)])


def test_mais_espera_empurra_o_comando_e_todos_os_seguintes():
    mapa = _tres()
    _sucesso(aplicar_espera(mapa, marcar(mapa, 1), 1.0))
    assert [c.start for c in mapa.commands] == pytest.approx([0.0, 2.0, 2.7])
    assert mapa.gap_before(1) == pytest.approx(1.0)


def test_menos_espera_puxa_o_comando_e_os_seguintes():
    mapa = _tres()
    _sucesso(aplicar_espera(mapa, marcar(mapa, 1), 0.1))
    assert [c.start for c in mapa.commands] == pytest.approx([0.0, 1.1, 1.8])


def test_a_espera_so_mexe_nos_inicios():
    mapa = _tres()
    antes = _foto(mapa)
    _sucesso(aplicar_espera(mapa, marcar(mapa, 1), 1.0))
    assert {campo for (_i, campo) in _mudou(antes, _foto(mapa))} == {"start"}


def test_a_espera_do_primeiro_comando_e_o_proprio_inicio():
    mapa = _tres()
    _sucesso(aplicar_espera(mapa, marcar(mapa, 0), 0.4))
    assert [c.start for c in mapa.commands] == pytest.approx([0.4, 1.9, 2.6])


@pytest.mark.parametrize("indice", [TEXTO, MOVER, ESPERAR, APLICATIVO], ids=["texto", "mover", "esperar", "aplicativo"])
def test_a_espera_vale_para_qualquer_tipo_de_comando(indice):
    mapa = _misto()
    atual = mapa.gap_before(indice)
    _sucesso(aplicar_espera(mapa, marcar(mapa, indice), atual + 0.25))
    assert mapa.gap_before(indice) == pytest.approx(atual + 0.25)


def test_espera_abaixo_do_minimo_e_recusada_e_a_mensagem_diz_o_minimo():
    mapa = _tres()
    antes = _foto(mapa)
    minimo = mapa.min_gap_before(1)
    resultado = aplicar_espera(mapa, marcar(mapa, 1), minimo - 0.5)
    _recusa(mapa, antes, resultado)
    assert formatar_segundos(minimo) in resultado.mensagem
    assert "instante 0" in resultado.mensagem


def test_a_espera_no_minimo_exato_e_aceita():
    mapa = _tres()
    minimo = mapa.min_gap_before(1)
    _sucesso(aplicar_espera(mapa, marcar(mapa, 1), minimo))
    assert min(c.start for c in mapa.commands[1:]) == pytest.approx(0.0, abs=1e-9)


@pytest.mark.parametrize("valor", [float("nan"), float("inf"), float("-inf"), None, "abc"], ids=["nan", "infinito", "menos-infinito", "nada", "texto"])
def test_espera_que_nao_e_numero_finito_e_recusada(valor):
    mapa = _tres()
    antes = _foto(mapa)
    _recusa(mapa, antes, aplicar_espera(mapa, marcar(mapa, 1), valor))


@pytest.mark.parametrize("valor", [float("nan"), float("inf"), float("-inf"), "nan", "inf", "-inf", "Infinity", None, "abc", ""],
                         ids=["nan", "infinito", "menos-infinito", "texto-nan", "texto-inf", "texto-menos-inf", "texto-infinity", "nada", "texto", "vazio"])
def test_a_recusa_da_espera_que_nao_e_numero_diz_que_precisa_ser_um_numero(valor):
    """O texto "nan" e "inf" PASSAM pelo `float()` do Python, então a conferência do número finito é desta função. O modelo (`set_gap_before`)
    também recusa o que não é finito, mas com a frase do mínimo ("um comando começaria antes do instante 0"), que seria uma mentira aqui:
    a espera de um valor que nem é número não tem um "mínimo" que ela tenha ficado abaixo."""
    mapa = _tres()
    antes = _foto(mapa)
    resultado = aplicar_espera(mapa, marcar(mapa, 1), valor)
    _recusa(mapa, antes, resultado)
    assert resultado.mensagem == "A espera precisa ser um número. Nada foi gravado."
    assert "instante 0" not in resultado.mensagem and "mínima" not in resultado.mensagem


@pytest.mark.parametrize("valor", [float("nan"), float("inf"), float("-inf"), "nan", "inf", None, "abc", ""],
                         ids=["nan", "infinito", "menos-infinito", "texto-nan", "texto-inf", "nada", "texto", "vazio"])
def test_a_recusa_do_tempo_que_nao_e_numero_diz_a_faixa_valida(valor):
    mapa = _misto()
    antes = _foto(mapa)
    resultado = aplicar_tempo(mapa, marcar(mapa, TECLA), valor)
    _recusa(mapa, antes, resultado)
    assert resultado.mensagem == f"O tempo apertado vai de 0,001 s a {TETO:g} s. Nada foi gravado."


# ------------------------------------------------------------------------------------------------ os mapas reais
@pytest.mark.parametrize("nome", MAPAS, ids=IDS_MAPAS)
def test_nos_mapas_reais_toda_gravacao_natural_funciona_e_o_mapa_continua_valido(legacy_maps, nome):
    """Para cada comando do mapa do dono, a edição que o teclado faria naquele tipo (tecla, botão, texto, programa, tempo e espera), uma
    depois da outra no MESMO mapa. Todas têm de gravar, e o mapa tem de continuar sem nenhum erro de validação (hoje os três não têm)."""
    mapa = map_from_json(legacy_maps[nome])
    assert mapa.validate() == []
    total = len(mapa.commands)
    for i in range(total):
        marca = marcar(mapa, i)
        tipo = mapa.commands[i].type
        if tipo == K:
            _sucesso(aplicar_alvo(mapa, marca, "z"))
        elif tipo == B:
            _sucesso(aplicar_alvo(mapa, marca, "x2"))
        elif tipo == T:
            _sucesso(aplicar_texto(mapa, marca, "outro texto"))
        elif tipo == A:
            _sucesso(aplicar_alvo(mapa, marca, "calc.exe"))
        if linha_info_de(mapa, i).tempo_editavel:
            _sucesso(aplicar_tempo(mapa, marca, 0.25))
        _sucesso(aplicar_espera(mapa, marca, mapa.gap_before(i) + 0.1))
    assert mapa.validate() == []
    assert len(mapa.commands) == total


def test_exemplo_o_programa_novo_leva_o_processo_esperado_junto(legacy_maps):
    """No mapa "Exemplo" o Bloco de Notas espera o processo `notepad.exe`: é o caso que o acompanhamento existe para proteger."""
    mapa = map_from_json(legacy_maps["Exemplo — Primeira automação"])
    indice = next(i for i, c in enumerate(mapa.commands) if c.type == A)
    assert (mapa.commands[indice].target, mapa.commands[indice].wait_process) == ("notepad.exe", "notepad.exe")
    _sucesso(aplicar_alvo(mapa, marcar(mapa, indice), "msedge.exe"))
    assert (mapa.commands[indice].target, mapa.commands[indice].wait_process) == ("msedge.exe", "msedge.exe")
    assert mapa.validate() == []


def test_flins_a_espera_de_um_comando_do_meio_empurra_exatamente_os_seguintes(legacy_maps):
    mapa = map_from_json(legacy_maps["Flins combo"])
    antes = [c.start for c in mapa.commands]
    atual = mapa.gap_before(400)
    _sucesso(aplicar_espera(mapa, marcar(mapa, 400), atual + 0.25))
    depois = [c.start for c in mapa.commands]
    assert depois[:400] == antes[:400]
    assert depois[400:] == pytest.approx([x + 0.25 for x in antes[400:]])


# ------------------------------------------------------------------------------------------------ comandos desativados (F49)
@pytest.mark.parametrize("quem", QUATRO)
def test_um_comando_desativado_se_edita_como_qualquer_outro_e_continua_desativado(quem):
    """O F49 deixa o comando desativado na lista, no mesmo lugar e com o mesmo horário. A gravação pelo teclado não olha `enabled`: grava o que
    foi pedido e não reativa o comando (nem mexe no estado de nenhum outro)."""
    indice, chamar = CHAMADAS[quem]
    mapa = _misto()
    mapa.set_commands_enabled({mapa.commands[indice].id}, False)
    antes = _foto(mapa)
    assert antes[indice]["enabled"] is False
    _sucesso(chamar(mapa, marcar(mapa, indice)))
    depois = _foto(mapa)
    assert [c["enabled"] for c in depois] == [c["enabled"] for c in antes]
    assert depois != antes, "a gravação aconteceu (senão o teste de cima não provaria nada)"


def test_a_espera_conta_a_partir_do_anterior_da_lista_mesmo_desativado_e_empurra_tambem_o_desativado_que_vem_depois():
    """O T2 deixou esta decisão para depois do F49 entrar na `main`: os horários são absolutos e o desativado fica no lugar, então a espera de
    um comando é a lacuna até o fim programado do anterior da LISTA, ativado ou não. Mexer nela empurra todos os seguintes, desativados também,
    e nenhum muda de estado."""
    mapa = _tres()                                   # A 0–1,0 · B 1,5–2,0 · C 2,2–2,4
    mapa.set_commands_enabled({"A", "C"}, False)     # A (o anterior de B) e C (o seguinte) desativados
    assert [c.enabled for c in mapa.commands] == [False, True, False]
    assert mapa.gap_before(1) == pytest.approx(0.5), "B espera a partir do fim de A, que está desativado"
    assert mapa.gap_before(2) == pytest.approx(0.2)
    _sucesso(aplicar_espera(mapa, marcar(mapa, 1), 0.75))
    assert [c.start for c in mapa.commands] == pytest.approx([0.0, 1.75, 2.45])
    assert [c.enabled for c in mapa.commands] == [False, True, False]
    assert mapa.validate() == []


# ================================================================================================ T3b: o comando novo
# Ficha: md/FICHA_TECLADO_T3B_25_9.md (decisões T3b-4 a T3b-7 e T3b-12). Três peças, todas sem Qt: a FÁBRICA (`novo_comando`), o PROVISÓRIO
# (`criar_provisorio`: no mapa, desativado e válido) e as duas saídas (`confirmar_provisorio` ativa; `remover_provisorio` devolve o mapa idêntico).
NOVOS = [K, B, T, A]
IDS_NOVOS = ["tecla", "botao", "texto", "aplicativo"]
PROGRAMA = "notepad.exe"


def _especifico(tipo) -> dict:
    """O que a barra lateral grava num comando novo de cada tipo (ficha do T3b, seção 2, item 3), escrito aqui por extenso e NÃO importado do
    módulo: se alguém mudar um padrão de lá sem querer, o teste enxerga. A duração do texto é função do intervalo por caractere, que o conftest
    zera em todo teste (nenhum teste dorme digitando): quem a confere fixa o intervalo antes (`core.set_runtime_defaults`)."""
    return {
        K: dict(target="A", text="", duration=0.1),
        B: dict(target="left", text="", duration=0.1),
        T: dict(target="", text="(novo texto)", duration=calculate_text_duration("(novo texto)")),
        A: dict(target=PROGRAMA, text="", duration=0.0),
    }[tipo]


def _novo(tipo, inicio=0.0) -> Command:
    return novo_comando(tipo, inicio, PROGRAMA if tipo == A else "")


def _provisorio(mapa: AutomationMap, indice: int, tipo) -> Marca:
    return criar_provisorio(mapa, indice, tipo, PROGRAMA if tipo == A else "")


def _ids(mapa: AutomationMap) -> list[str]:
    return [c.id for c in mapa.commands]


def _sem_id(comando: Command) -> dict:
    return {campo: valor for campo, valor in comando.to_dict().items() if campo != "id"}


def _intruso() -> Command:
    """Um comando que entra na lista por outro caminho no meio da criação (o editor da tabela, o desfazer...)."""
    return Command(id="intruso", type=K, target="Z", start=0.0)


# ------------------------------------------------------------------------------------------------ a fábrica
@pytest.mark.parametrize("tipo", NOVOS, ids=IDS_NOVOS)
def test_a_fabrica_monta_o_comando_novo_com_todos_os_campos_que_a_barra_lateral_grava(tipo):
    """Campo por campo, o que `CommandDialog.result_command` grava num comando novo. Tudo o que não está em `_especifico` fica no
    padrão do modelo (descrição, grupo, condições, posição, rolagem...): a comparação é do `to_dict()` inteiro."""
    core.set_runtime_defaults(text_char_interval=0.01)
    novo = _novo(tipo, 2.5)
    esperado = Command(id=novo.id, type=tipo, action=ActionType.PRESS_AND_RELEASE, start=2.5, delay=0.0, delay_suggested=0.0,
                       wait_stable_ms=core.APP_STABLE_DEFAULT_MS, wait_after_open=core.APP_AFTER_OPEN_DEFAULT, **_especifico(tipo))
    assert novo.to_dict() == esperado.to_dict()
    if tipo == T:
        assert novo.duration == pytest.approx(0.12), "12 caracteres de \"(novo texto)\" a 0,01 s cada: a duração é calculada, como na barra lateral"
    assert novo.type is tipo
    assert novo.enabled is True, "a fábrica monta o comando FINAL; quem o deixa provisório é `criar_provisorio`"
    assert novo.validate() == []


def test_os_padroes_do_comando_novo_sao_os_da_ficha():
    assert (TECLA_PADRAO, BOTAO_PADRAO, TEXTO_PADRAO, DURACAO_PADRAO) == ("A", "left", "(novo texto)", 0.1)
    assert BOTAO_PADRAO in MOUSE_BUTTON_NAMES
    assert TIPOS_DO_NOVO == (K, B, T, A)


@pytest.mark.parametrize("tipo", NOVOS, ids=IDS_NOVOS)
def test_a_fabrica_le_os_padroes_do_nucleo_na_hora_e_nao_na_importacao(monkeypatch, tipo):
    """A barra lateral lê `core.APP_STABLE_DEFAULT_MS` e `core.APP_AFTER_OPEN_DEFAULT` cada vez que abre (o dono os configura em
    Configurações). Um valor copiado quando o módulo é importado daria sempre o de fábrica."""
    monkeypatch.setattr(core, "APP_STABLE_DEFAULT_MS", 1750)
    monkeypatch.setattr(core, "APP_AFTER_OPEN_DEFAULT", 0.65)
    novo = _novo(tipo)
    assert (novo.wait_stable_ms, novo.wait_after_open) == (1750, 0.65)
    monkeypatch.setattr(core, "APP_STABLE_DEFAULT_MS", 400)
    assert _novo(tipo).wait_stable_ms == 400


@pytest.mark.parametrize("tipo", NOVOS, ids=IDS_NOVOS)
def test_o_inicio_do_comando_novo_e_o_que_o_chamador_passou(tipo):
    assert _novo(tipo, 3.25).start == 3.25
    assert _novo(tipo).start == 0.0


@pytest.mark.parametrize("inicio", [-0.5, float("nan"), float("inf"), float("-inf"), None, "abc"],
                         ids=["negativo", "nan", "infinito", "menos-infinito", "nada", "texto"])
def test_inicio_que_nao_e_um_instante_valido_e_erro(inicio):
    """O `Command.validate()` recusa o início negativo, e um NaN passaria por toda comparação da linha do tempo sem ninguém ver."""
    with pytest.raises(ValueError):
        novo_comando(K, inicio)


@pytest.mark.parametrize("tipo", [M, InputType.MOUSE_SCROLL, W], ids=["mover", "rolar", "esperar"])
def test_a_fabrica_so_faz_os_quatro_tipos_de_uma_tecla(tipo):
    """Mover, rolar e esperar precisam de posição, direção ou condição: ficam na barra lateral (decisão T3b-10)."""
    with pytest.raises(ValueError):
        novo_comando(tipo, 0.0, PROGRAMA)


def test_o_programa_do_aplicativo_novo_vai_sem_aspas_nem_espacos_nas_pontas():
    assert novo_comando(A, 0.0, '  "C:\\Program Files\\App\\app.exe"  ').target == "C:\\Program Files\\App\\app.exe"


@pytest.mark.parametrize("programa", ["", "   ", '""', None, "C:\\", "."], ids=["vazio", "espacos", "so-aspas", "nada", "raiz-do-disco", "ponto"])
def test_aplicativo_novo_sem_programa_ou_sem_nome_de_arquivo_e_erro(programa):
    """A mesma regra da troca de programa (`aplicar_alvo`): o comando de abrir aplicativo só existe com um programa de verdade."""
    with pytest.raises(ValueError):
        novo_comando(A, 0.0, programa)


@pytest.mark.parametrize("tipo", [K, B, T], ids=["tecla", "botao", "texto"])
def test_o_programa_so_vale_no_aplicativo(tipo):
    assert _sem_id(novo_comando(tipo, 0.0, "calc.exe")) == _sem_id(novo_comando(tipo, 0.0))


def test_o_aplicativo_novo_nasce_sem_processo_esperado_e_o_motor_espera_o_proprio_programa():
    """A barra lateral deixa o processo esperado vazio quando o programa é escolhido na lista, e o motor, nesse caso, espera o processo do
    PRÓPRIO programa (`build_timeline`: `wait_process or target`). Por isso o comando novo também sai vazio: criar uma espera que a barra
    não cria seria uma segunda verdade sobre "o que é um aplicativo novo"."""
    mapa = AutomationMap(name="Um", commands=[])
    marca = criar_provisorio(mapa, 0, A, "C:\\Windows\\notepad.exe")
    assert mapa.commands[0].wait_process == ""
    _sucesso(confirmar_provisorio(mapa, marca))
    abertura = [e for e in build_timeline(mapa) if e.kind == core.EventKind.APP_OPEN]
    assert [e.wait_process for e in abertura] == ["C:\\Windows\\notepad.exe"]


def test_cada_comando_novo_tem_um_id_proprio():
    assert len({_novo(K).id for _ in range(50)}) == 50


# ------------------------------------------------------------------------------------------------ o provisório
@pytest.mark.parametrize("tipo", NOVOS, ids=IDS_NOVOS)
@pytest.mark.parametrize("indice", list(range(9)))
def test_o_provisorio_entra_na_posicao_pedida_e_os_outros_comandos_nao_se_mexem(tipo, indice):
    mapa = _misto()
    antes = _foto(mapa)
    marca = _provisorio(mapa, indice, tipo)
    assert marca == Marca(indice=indice, id=mapa.commands[indice].id, tipo=tipo)
    assert marca == marcar(mapa, indice)
    assert marca.id not in [c["id"] for c in antes]
    assert len(mapa.commands) == len(antes) + 1
    depois = _foto(mapa)
    assert depois[:indice] == antes[:indice]
    assert depois[indice + 1:] == antes[indice:], "ninguém é empurrado nem alterado (a barra lateral também não empurra)"


@pytest.mark.parametrize("tipo", NOVOS, ids=IDS_NOVOS)
def test_o_provisorio_nasce_desativado_e_valido_e_o_mapa_nao_ganha_erro(tipo):
    mapa = _misto()
    erros = mapa.validate()
    marca = _provisorio(mapa, 3, tipo)
    novo = mapa.commands[marca.indice]
    assert novo.enabled is False
    assert novo.validate() == [], "o `Command.validate()` não olha `enabled`: um provisório inválido derrubaria qualquer outro salvamento"
    assert mapa.validate() == erros


@pytest.mark.parametrize("tipo", NOVOS, ids=IDS_NOVOS)
@pytest.mark.parametrize("indice", [0, 3, 8], ids=["comeco", "meio", "fim"])
def test_o_provisorio_nao_entra_na_execucao_nem_no_fim_do_mapa(tipo, indice):
    """O ponto de ser desativado (F49): mesmo que alguém aperte ▶ no meio da edição, a execução não vê o comando."""
    mapa = _misto()
    eventos, fim, total = build_timeline(mapa), mapa.latest_end(), mapa.total_duration()
    marca = _provisorio(mapa, indice, tipo)
    assert build_timeline(mapa) == eventos
    assert all(e.command_id != marca.id for e in build_timeline(mapa))
    assert (mapa.latest_end(), mapa.total_duration()) == (fim, total)


@pytest.mark.parametrize("indice, esperado", [(0, 0.0), (1, 0.2), (2, 0.6), (3, 1.03), (4, 2.6), (5, 3.0), (6, 3.5), (7, 4.0), (8, 4.5)],
                         ids=["comeco", "depois-da-tecla", "depois-do-botao", "depois-do-texto", "depois-do-aplicativo", "depois-do-mover",
                              "depois-da-espera", "depois-da-tecla-so-aperta", "fim"])
@pytest.mark.parametrize("tipo", NOVOS, ids=IDS_NOVOS)
def test_o_inicio_do_provisorio_e_o_fim_do_comando_anterior_como_na_barra_lateral(tipo, indice, esperado):
    """`commands[i-1].effective_end` (a barra lateral: `_show_command_sidebar`, em main_window.py). É o FIM do anterior (a tecla E termina em
    0,2), e não o fim mais o atraso (0,25): o atraso é só uma sugestão do editor e não move o início. O primeiro lugar começa em 0."""
    core.set_runtime_defaults(text_char_interval=0.01)     # o texto "olá" termina 0,03 s depois de começar
    mapa = _misto()
    marca = _provisorio(mapa, indice, tipo)
    assert mapa.commands[marca.indice].start == pytest.approx(esperado)


def test_o_inicio_vale_mesmo_com_o_anterior_desativado():
    """O horário de um desativado continua o dele (F49): o provisório vem depois dele na lista, então começa onde ele termina."""
    mapa = _misto()
    mapa.set_commands_enabled({"b1"}, False)
    marca = _provisorio(mapa, 2, K)
    assert mapa.commands[marca.indice].start == pytest.approx(0.6)


def test_o_provisorio_e_a_confirmacao_nao_mudam_o_estado_dos_vizinhos_desativados():
    mapa = _misto()
    mapa.set_commands_enabled({"b1", "x1"}, False)
    antes = [c.enabled for c in mapa.commands]
    marca = _provisorio(mapa, 2, T)                       # entre os dois desativados
    assert [c.enabled for c in mapa.commands] == antes[:2] + [False] + antes[2:]
    _sucesso(confirmar_provisorio(mapa, marca))
    assert [c.enabled for c in mapa.commands] == antes[:2] + [True] + antes[2:]


def test_num_mapa_vazio_o_provisorio_e_o_primeiro_e_comeca_em_zero():
    mapa = AutomationMap(name="Vazio", commands=[])
    marca = _provisorio(mapa, 0, K)
    assert marca.indice == 0 and len(mapa.commands) == 1
    assert mapa.commands[0].start == 0.0
    assert mapa.latest_end() == 0.0


@pytest.mark.parametrize("indice", [-1, 9, 99], ids=["negativo", "depois-do-fim", "longe"])
def test_indice_fora_do_mapa_e_erro_e_nada_muda(indice):
    """O -1 de "no fim" é do chamador (a janela o resolve para o tamanho da lista); aqui o índice negativo do Python não vale em silêncio."""
    mapa = _misto()
    antes = _foto(mapa)
    with pytest.raises(IndexError):
        _provisorio(mapa, indice, K)
    assert _foto(mapa) == antes


@pytest.mark.parametrize("tipo, programa", [(M, ""), (InputType.MOUSE_SCROLL, ""), (W, ""), (A, ""), (A, "C:\\")],
                         ids=["mover", "rolar", "esperar", "aplicativo-sem-programa", "aplicativo-sem-arquivo"])
def test_tipo_invalido_ou_aplicativo_sem_programa_e_erro_antes_de_tocar_o_mapa(tipo, programa):
    mapa = _misto()
    antes = _foto(mapa)
    with pytest.raises(ValueError):
        criar_provisorio(mapa, 2, tipo, programa)
    assert _foto(mapa) == antes


# ------------------------------------------------------------------------------------------------ o início que o chamador escolhe
# `criar_provisorio` aceita um início escolhido pelo chamador (inclusive o 0) no lugar da regra do fim do anterior. A janela de hoje não o usa: a
# barra lateral começa o comando novo SEMPRE no fim do anterior, também sem posição escolhida (o `save` dela, em main_window.py; ficha do T3b,
# seção 11, A2 corrigida). O parâmetro continua provado porque faz parte da função.
def _provisorio_com_inicio(mapa: AutomationMap, indice: int, tipo, inicio) -> Marca:
    return criar_provisorio(mapa, indice, tipo, PROGRAMA if tipo == A else "", inicio=inicio)


def _mapa_com_o_fim_no_meio() -> AutomationMap:
    """O comando do MEIO termina (em 9,0) depois do último da lista (que termina em 3,0): `latest_end()` e o fim do último não coincidem."""
    return AutomationMap(name="Fim no meio", commands=[
        Command(id="c1", type=K, target="A", start=0.0, duration=0.1),
        Command(id="c2", type=K, target="B", start=1.0, duration=8.0),
        Command(id="c3", type=K, target="C", start=2.9, duration=0.1),
    ])


@pytest.mark.parametrize("tipo", NOVOS, ids=IDS_NOVOS)
@pytest.mark.parametrize("indice", [0, 3, 8], ids=["comeco", "meio", "fim"])
def test_o_inicio_escolhido_vale_no_lugar_do_fim_do_anterior(tipo, indice):
    mapa = _misto()
    antes = _foto(mapa)
    marca = _provisorio_com_inicio(mapa, indice, tipo, 7.25)
    assert mapa.commands[marca.indice].start == 7.25
    depois = _foto(mapa)
    assert depois[:indice] == antes[:indice] and depois[indice + 1:] == antes[indice:], "só o início do provisório muda: ninguém é empurrado"
    assert marca == marcar(mapa, indice)


@pytest.mark.parametrize("tipo", NOVOS, ids=IDS_NOVOS)
def test_o_inicio_zero_escolhido_e_um_inicio_e_nao_um_pedido_da_regra_do_anterior(tipo):
    """O zero é falso para o Python: um `if inicio:` no lugar de `if inicio is not None:` trocaria o 0 pedido pelo fim do anterior."""
    mapa = _misto()
    marca = _provisorio_com_inicio(mapa, 3, tipo, 0.0)
    assert mapa.commands[marca.indice].start == 0.0


@pytest.mark.parametrize("tipo", NOVOS, ids=IDS_NOVOS)
def test_sem_inicio_escolhido_vale_a_regra_do_anterior_como_sempre(tipo):
    core.set_runtime_defaults(text_char_interval=0.01)
    a, b = _misto(), _misto()
    ma = criar_provisorio(a, 3, tipo, PROGRAMA if tipo == A else "")
    mb = criar_provisorio(b, 3, tipo, PROGRAMA if tipo == A else "", inicio=None)
    assert _sem_id(a.commands[ma.indice]) == _sem_id(b.commands[mb.indice])
    assert a.commands[ma.indice].start == pytest.approx(1.03)


@pytest.mark.parametrize("tipo", NOVOS, ids=IDS_NOVOS)
def test_o_inicio_escolhido_pode_ser_o_fim_do_mapa_que_nao_e_o_fim_do_ultimo(tipo):
    """O início do chamador vale mesmo quando é um instante que a regra do anterior não daria (aqui, o fim do mapa, 9,0, e não o fim do último, 3,0)."""
    mapa = _mapa_com_o_fim_no_meio()
    assert mapa.latest_end() == pytest.approx(9.0) and mapa.commands[-1].effective_end == pytest.approx(3.0)
    marca = _provisorio_com_inicio(mapa, len(mapa.commands), tipo, mapa.latest_end())
    assert mapa.commands[marca.indice].start == pytest.approx(9.0)
    assert marca.indice == 3


@pytest.mark.parametrize("inicio", [-0.5, float("nan"), float("inf"), float("-inf"), "abc"],
                         ids=["negativo", "nan", "infinito", "menos-infinito", "texto"])
@pytest.mark.parametrize("tipo", NOVOS, ids=IDS_NOVOS)
def test_inicio_escolhido_que_nao_e_um_instante_e_erro_e_o_mapa_nao_muda(tipo, inicio):
    mapa = _misto()
    antes = _foto(mapa)
    with pytest.raises(ValueError):
        _provisorio_com_inicio(mapa, 2, tipo, inicio)
    assert _foto(mapa) == antes


@pytest.mark.parametrize("indice", [-1, 9], ids=["negativo", "depois-do-fim"])
def test_com_inicio_escolhido_a_posicao_fora_do_mapa_continua_sendo_erro(indice):
    mapa = _misto()
    antes = _foto(mapa)
    with pytest.raises(IndexError):
        _provisorio_com_inicio(mapa, indice, K, 1.0)
    assert _foto(mapa) == antes


@pytest.mark.parametrize("tipo", NOVOS, ids=IDS_NOVOS)
def test_o_provisorio_com_inicio_escolhido_continua_desativado_valido_e_fora_da_execucao(tipo):
    """Mesmo começando muito depois do fim do mapa: desativado (a execução e o fim do mapa não o veem) e válido (nenhum erro novo)."""
    mapa = _misto()
    erros, eventos, fim, total = mapa.validate(), build_timeline(mapa), mapa.latest_end(), mapa.total_duration()
    marca = _provisorio_com_inicio(mapa, 2, tipo, 500.0)
    novo = mapa.commands[marca.indice]
    assert novo.enabled is False and novo.validate() == []
    assert mapa.validate() == erros
    assert build_timeline(mapa) == eventos
    assert (mapa.latest_end(), mapa.total_duration()) == (fim, total)


@pytest.mark.parametrize("tipo", NOVOS, ids=IDS_NOVOS)
def test_remover_o_provisorio_com_inicio_escolhido_devolve_o_mapa_identico(tipo):
    mapa = _misto()
    antes = _foto(mapa)
    marca = _provisorio_com_inicio(mapa, 5, tipo, 12.5)
    assert remover_provisorio(mapa, marca) is True
    assert _foto(mapa) == antes


@pytest.mark.parametrize("tipo", NOVOS, ids=IDS_NOVOS)
def test_confirmar_o_provisorio_com_inicio_escolhido_cria_o_comando_nesse_instante(tipo):
    mapa = _mapa_com_o_fim_no_meio()
    marca = _provisorio_com_inicio(mapa, 3, tipo, mapa.latest_end())
    _sucesso(confirmar_provisorio(mapa, marca))
    novo = mapa.commands[3]
    assert novo.enabled is True and novo.start == pytest.approx(9.0)
    assert mapa.latest_end() == pytest.approx(novo.effective_end) and mapa.latest_end() >= 9.0


# ------------------------------------------------------------------------------------------------ o lugar do comando novo
# O botão ＋ (e o Insert) dão à janela um índice de `CommandTableWidget.indice_de_insercao()`: de 0 ao tamanho da lista, o -1 de "sem posição
# escolhida" ou, com a pré-visualização de uma gravação na tabela, um número além do tamanho. `lugar_do_novo` o traduz do jeito que a barra
# lateral o traduz ao SALVAR (o `save` de `_show_command_sidebar`, em main_window.py): o -1 e o que passa do tamanho viram o tamanho da lista
# e, em toda posição, o início é o fim do comando que ficou antes (`effective_end`, ativado ou não), e 0 na primeira. O valor que a caixa "Começa
# em" mostra ao abrir (`latest_end()` quando não há posição) é sobrescrito por esse `save` e não vale: a ficha do T3b (A2) o tomou por regra, e a
# leitura do `save`, ao escrever a simetria com a barra lateral de verdade, mostrou o engano.
def _inicio_do_save_da_barra(mapa: AutomationMap, bruto: int) -> tuple[int, float]:
    """A conta do `save` da barra lateral (modo "add"), escrita como ela a escreve: devolve (posição, início) do comando que ela salvaria."""
    total = len(mapa.commands)
    ativo = total if bruto < 0 else bruto
    posicao = max(0, min(int(ativo), total))
    return posicao, (mapa.commands[posicao - 1].effective_end if posicao > 0 else 0.0)


@pytest.mark.parametrize("bruto", list(range(9)))
def test_o_lugar_dentro_da_lista_e_o_pedido_e_o_inicio_fica_com_a_regra_do_anterior(bruto):
    mapa = _misto()
    assert lugar_do_novo(mapa, bruto) == (bruto, None)


@pytest.mark.parametrize("bruto", [-1, 4, 5, 500], ids=["sem-posicao", "uma-alem", "duas-alem", "longe"])
def test_o_lugar_fora_da_lista_e_o_fim_da_lista_e_o_inicio_fica_com_a_regra_do_anterior(bruto):
    """O defeito que a leitura do `save` da barra lateral mostrou (T3b, A2 corrigida): sem posição escolhida a barra começa o comando no fim do
    ÚLTIMO da lista (3,0 aqui) e não no fim do mapa (9,0, o `latest_end()` que a caixa mostrava e que o `save` troca)."""
    mapa = _mapa_com_o_fim_no_meio()
    assert mapa.latest_end() == pytest.approx(9.0) and mapa.commands[-1].effective_end == pytest.approx(3.0), "o mapa de teste: os dois fins não coincidem"
    assert lugar_do_novo(mapa, bruto) == (3, None)
    indice, inicio = lugar_do_novo(mapa, bruto)
    marca = criar_provisorio(mapa, indice, K, inicio=inicio)
    assert marca.indice == 3 and mapa.commands[marca.indice].start == pytest.approx(3.0)


def test_a_posicao_logo_depois_do_ultimo_usa_o_fim_do_ultimo_como_a_barra_lateral():
    """O `index == len` também é a regra do anterior (e o -1 e o que passa do tamanho viram esta mesma posição)."""
    mapa = _mapa_com_o_fim_no_meio()
    assert lugar_do_novo(mapa, 3) == (3, None)


@pytest.mark.parametrize("bruto", [-1, 0, 1, 7])
def test_numa_lista_vazia_o_lugar_e_o_primeiro_e_o_inicio_e_zero(bruto):
    mapa = AutomationMap(name="Vazio", commands=[])
    assert lugar_do_novo(mapa, bruto) == (0, None)
    indice, inicio = lugar_do_novo(mapa, bruto)
    marca = criar_provisorio(mapa, indice, K, inicio=inicio)
    assert marca.indice == 0 and mapa.commands[0].start == 0.0


@pytest.mark.parametrize("desativados", [{"c3"}, {"c2"}, {"c1", "c2", "c3"}], ids=["o-ultimo", "o-do-meio", "todos"])
def test_sem_posicao_o_inicio_e_o_fim_do_ultimo_mesmo_desativado_como_a_barra_lateral(desativados):
    """`latest_end()` não conta os desativados; o `save` da barra lateral usa `commands[-1].effective_end`, ativado ou não: o comando novo começa
    onde o último da LISTA termina, e desativar comandos não muda isso. Nos casos "o-ultimo" (o fim do mapa vira 9,0) e "todos" (vira 0,0) a regra
    do fim do mapa daria outro instante; no "o-do-meio" os dois coincidem (3,0) e o caso fica para provar que a regra certa não o estragou."""
    mapa = _mapa_com_o_fim_no_meio()
    mapa.set_commands_enabled(desativados, False)
    indice, inicio = lugar_do_novo(mapa, -1)
    marca = criar_provisorio(mapa, indice, K, inicio=inicio)
    assert marca.indice == 3 and mapa.commands[3].start == pytest.approx(3.0)


def test_o_lugar_so_le_o_mapa():
    mapa = _misto()
    antes = _foto(mapa)
    for bruto in (-1, 0, 4, 8, 99):
        lugar_do_novo(mapa, bruto)
    assert _foto(mapa) == antes


@pytest.mark.parametrize("tipo", NOVOS, ids=IDS_NOVOS)
@pytest.mark.parametrize("bruto", [-1, 0, 2, 3, 99], ids=["sem-posicao", "comeco", "meio", "fim", "longe"])
def test_criar_o_provisorio_no_lugar_pedido_entra_onde_a_barra_lateral_poria(tipo, bruto):
    """As duas peças juntas, como a janela as usa: o provisório fica na posição e começa no instante que a barra lateral usaria ao salvar (a conta
    do `save`, em `_inicio_do_save_da_barra`)."""
    mapa = _mapa_com_o_fim_no_meio()
    antes = _foto(mapa)
    posicao_da_barra, inicio_da_barra = _inicio_do_save_da_barra(mapa, bruto)
    indice, inicio = lugar_do_novo(mapa, bruto)
    marca = _provisorio_com_inicio(mapa, indice, tipo, inicio)
    assert marca.indice == posicao_da_barra
    assert mapa.commands[marca.indice].start == pytest.approx(inicio_da_barra)
    assert [c.id for c in mapa.commands if c.id != marca.id] == [d["id"] for d in antes]


# ------------------------------------------------------------------------------------------------ confirmar
@pytest.mark.parametrize("tipo", NOVOS, ids=IDS_NOVOS)
@pytest.mark.parametrize("indice", [0, 4, 8], ids=["comeco", "meio", "fim"])
def test_confirmar_ativa_o_comando_e_mais_nada_muda(tipo, indice):
    mapa = _misto()
    erros = mapa.validate()
    marca = _provisorio(mapa, indice, tipo)
    antes = _foto(mapa)
    _sucesso(confirmar_provisorio(mapa, marca))
    assert _mudou(antes, _foto(mapa)) == {(indice, "enabled"): (False, True)}
    assert mapa.validate() == erros


def test_depois_de_confirmado_o_comando_entra_na_execucao_e_no_fim_do_mapa():
    mapa = _misto()
    marca = _provisorio(mapa, 8, K)
    fim = mapa.latest_end()
    assert all(e.command_id != marca.id for e in build_timeline(mapa))
    _sucesso(confirmar_provisorio(mapa, marca))
    assert any(e.command_id == marca.id for e in build_timeline(mapa))
    assert mapa.latest_end() == pytest.approx(4.6), "a tecla nova começa onde a última termina (4,5) e fica 0,1 s apertada"
    assert mapa.latest_end() > fim


def test_confirmar_recusa_quando_a_lista_mudou_e_o_provisorio_continua_desativado():
    mapa = _misto()
    marca = _provisorio(mapa, 2, K)
    mapa.insert_command(_intruso(), 0)
    antes = _foto(mapa)
    resultado = confirmar_provisorio(mapa, marca)
    _recusa(mapa, antes, resultado)
    assert resultado.mensagem == MENSAGEM_MUDOU
    assert [c.enabled for c in mapa.commands].count(False) == 1


def test_confirmar_recusa_o_comando_de_outro_tipo():
    mapa = _misto()
    marca = _provisorio(mapa, 2, K)
    antes = _foto(mapa)
    resultado = confirmar_provisorio(mapa, Marca(indice=marca.indice, id=marca.id, tipo=B))
    _recusa(mapa, antes, resultado)
    assert resultado.mensagem == MENSAGEM_MUDOU


def test_confirmar_recusa_a_linha_que_nao_existe_mais():
    mapa = _misto()
    marca = _provisorio(mapa, 8, K)
    mapa.commands.pop()                                    # outro caminho apagou o último
    antes = _foto(mapa)
    _recusa(mapa, antes, confirmar_provisorio(mapa, marca))


def test_confirmar_nao_aceita_indice_negativo_mesmo_que_o_provisorio_seja_o_ultimo():
    mapa = _misto()
    marca = _provisorio(mapa, 8, K)
    antes = _foto(mapa)
    _recusa(mapa, antes, confirmar_provisorio(mapa, Marca(indice=-1, id=marca.id, tipo=K)))


def test_confirmar_duas_vezes_a_segunda_e_recusada_e_nada_muda():
    mapa = _misto()
    marca = _provisorio(mapa, 3, T)
    _sucesso(confirmar_provisorio(mapa, marca))
    antes = _foto(mapa)
    resultado = confirmar_provisorio(mapa, marca)
    _recusa(mapa, antes, resultado)
    assert resultado.mensagem == MENSAGEM_MUDOU, "um comando já ativado não é mais o provisório"


@pytest.mark.parametrize("tipo, estragar, trecho", [
    (K, lambda c: setattr(c, "target", ""), "sem tecla"),
    (B, lambda c: setattr(c, "target", "x9"), "desconhecido"),
    (T, lambda c: setattr(c, "text", ""), "sem conteúdo"),
    (A, lambda c: setattr(c, "target", ""), "sem o programa"),
], ids=IDS_NOVOS)
def test_confirmar_recusa_conteudo_invalido_diz_por_que_e_nada_muda(tipo, estragar, trecho):
    """Não acontece pelo caminho normal (as gravações já recusam o vazio), mas é a rede de segurança do "tudo ou nada": o comando que a
    validação do modelo recusaria nunca é ativado. A frase leva o motivo do modelo, sem o `[id]` que não diz nada a quem usa o teclado."""
    mapa = _misto()
    marca = _provisorio(mapa, 3, tipo)
    estragar(mapa.commands[marca.indice])
    antes = _foto(mapa)
    resultado = confirmar_provisorio(mapa, marca)
    _recusa(mapa, antes, resultado)
    assert trecho in resultado.mensagem
    assert "Nada foi criado" in resultado.mensagem
    assert "[" not in resultado.mensagem and "cmd_" not in resultado.mensagem


# ------------------------------------------------------------------------------------------------ remover
@pytest.mark.parametrize("tipo", NOVOS, ids=IDS_NOVOS)
@pytest.mark.parametrize("indice", list(range(9)))
def test_criar_e_remover_devolve_o_mapa_identico(tipo, indice):
    """É o Esc: nada do que o provisório fez fica, nem o horário dos outros. `remove_commands` com o padrão `compact=True` puxaria os
    comandos seguintes para trás, e a comparação do `to_dict()` de todos os comandos enxerga isso."""
    mapa = _misto()
    antes = _foto(mapa)
    marca = _provisorio(mapa, indice, tipo)
    assert remover_provisorio(mapa, marca) is True
    assert _foto(mapa) == antes


@pytest.mark.parametrize("tipo", NOVOS, ids=IDS_NOVOS)
def test_remover_depois_de_editar_o_provisorio_tambem_devolve_o_mapa_identico(tipo):
    mapa = _misto()
    antes = _foto(mapa)
    marca = _provisorio(mapa, 3, tipo)
    if tipo == T:
        _sucesso(aplicar_texto(mapa, marca, "um texto bem maior do que o padrão"))
    else:
        _sucesso(aplicar_alvo(mapa, marca, {K: "q", B: "right", A: "calc.exe"}[tipo]))
    assert _foto(mapa) != antes
    assert remover_provisorio(mapa, marca) is True
    assert _foto(mapa) == antes


def test_remover_acha_o_provisorio_pelo_id_quando_a_lista_mudou():
    mapa = _misto()
    marca = _provisorio(mapa, 5, K)
    mapa.insert_command(_intruso(), 0)
    assert mapa.commands[marca.indice].id != marca.id, "o índice da marca ficou velho"
    assert remover_provisorio(mapa, marca) is True
    assert _ids(mapa) == ["intruso", "t1", "b1", "x1", "a1", "m1", "w1", "t2", "t3"]


def test_remover_so_remove_o_que_ainda_e_o_provisorio():
    mapa = _misto()
    marca = _provisorio(mapa, 2, K)
    antes = _foto(mapa)
    assert remover_provisorio(mapa, Marca(indice=marca.indice, id=marca.id, tipo=B)) is False, "o tipo não confere"
    assert remover_provisorio(mapa, Marca(indice=marca.indice, id="nao-existe", tipo=K)) is False
    assert _foto(mapa) == antes
    _sucesso(confirmar_provisorio(mapa, marca))
    confirmado = _foto(mapa)
    assert remover_provisorio(mapa, marca) is False, "depois de confirmado o comando é de verdade: o Esc que chegar tarde não o apaga"
    assert _foto(mapa) == confirmado


def test_remover_duas_vezes_a_segunda_nao_faz_nada():
    mapa = _misto()
    antes = _foto(mapa)
    marca = _provisorio(mapa, 4, T)
    assert remover_provisorio(mapa, marca) is True
    assert remover_provisorio(mapa, marca) is False
    assert _foto(mapa) == antes


# ------------------------------------------------------------------------------------------------ o fluxo inteiro com as gravações do T3a
@pytest.mark.parametrize("tipo, valor, alvo", [(K, "q", "Q"), (B, "right", "right"), (A, "calc.exe", "calc.exe")], ids=["tecla", "botao", "aplicativo"])
def test_editar_o_provisorio_e_confirmar_cria_o_comando_editado(tipo, valor, alvo):
    mapa = _misto()
    marca = _provisorio(mapa, 3, tipo)
    _sucesso(aplicar_alvo(mapa, marca, valor))
    assert mapa.commands[3].enabled is False, "editar não confirma"
    _sucesso(confirmar_provisorio(mapa, marca))
    final = mapa.commands[3]
    esperado = Command(id=final.id, type=tipo, action=ActionType.PRESS_AND_RELEASE, start=final.start, delay=0.0, delay_suggested=0.0,
                       wait_stable_ms=core.APP_STABLE_DEFAULT_MS, wait_after_open=core.APP_AFTER_OPEN_DEFAULT, **{**_especifico(tipo), "target": alvo})
    assert final.to_dict() == esperado.to_dict()


def test_editar_o_texto_do_provisorio_recalcula_a_duracao_e_confirmar_cria():
    core.set_runtime_defaults(text_char_interval=0.05)
    mapa = _misto()
    marca = _provisorio(mapa, 3, T)
    _sucesso(aplicar_texto(mapa, marca, "olá, mundo"))
    _sucesso(confirmar_provisorio(mapa, marca))
    final = mapa.commands[3]
    assert (final.text, final.enabled) == ("olá, mundo", True)
    assert final.duration == pytest.approx(0.5), "10 caracteres a 0,05 s"


# ------------------------------------------------------------------------------------------------ o resumo da barra de status
@pytest.mark.parametrize("comando, frase", [
    (Command(type=K, target="Q"), "tecla Q"),
    (Command(type=B, target="left"), "clique do botão esquerdo"),
    (Command(type=B, target="right"), "clique do botão direito"),
    (Command(type=B, target="middle"), "clique do botão do meio"),
    (Command(type=B, target="x1"), "clique do botão lateral X1"),
    (Command(type=B, target="x2"), "clique do botão lateral X2"),
    (Command(type=T, text="olá"), "texto «olá»"),
    (Command(type=A, target="C:\\Windows\\System32\\notepad.exe"), "abrir notepad.exe"),
    (Command(type=A, target='"C:\\Program Files\\App\\app.exe"'), "abrir app.exe"),
    (Command(type=A, target="calc"), "abrir calc"),
], ids=["tecla", "botao-esquerdo", "botao-direito", "botao-do-meio", "lateral-1", "lateral-2", "texto", "aplicativo-com-caminho",
        "aplicativo-com-aspas", "aplicativo-so-o-nome"])
def test_o_resumo_do_comando_e_a_frase_da_barra_de_status(comando, frase):
    assert resumo_do_comando(comando) == frase


def test_o_resumo_do_texto_longo_e_cortado_e_o_de_varias_linhas_vira_uma_so():
    assert resumo_do_comando(Command(type=T, text="x" * 30)) == "texto «" + "x" * 30 + "»"
    assert resumo_do_comando(Command(type=T, text="x" * 31)) == "texto «" + "x" * 30 + "…»"
    assert resumo_do_comando(Command(type=T, text="linha 1\nlinha 2\t fim")) == "texto «linha 1 linha 2 fim»"


def test_o_resumo_de_um_tipo_fora_dos_quatro_e_generico_e_o_resumo_so_le():
    espera = Command(type=W)
    antes = espera.to_dict()
    assert resumo_do_comando(espera) == "comando"
    assert espera.to_dict() == antes


# O resumo do CONTEÚDO (tipo, alvo, texto) é o que a ligação usa para dizer "Comando novo criado no #2: tecla Q": ela guarda o que o dono escolheu
# e não lê o comando de volta do mapa. As duas formas têm de dizer sempre o mesmo, senão a frase da barra de status contraria a tabela.
@pytest.mark.parametrize("tipo, alvo, texto, frase", [
    (K, "Q", "", "tecla Q"),
    (B, "right", "", "clique do botão direito"),
    (B, "x2", "", "clique do botão lateral X2"),
    (T, "", "olá", "texto «olá»"),
    (T, "", "linha 1\nlinha 2\t fim", "texto «linha 1 linha 2 fim»"),
    (T, "", "x" * 31, "texto «" + "x" * 30 + "…»"),
    (A, "C:\\Windows\\System32\\notepad.exe", "", "abrir notepad.exe"),
    (A, '"C:\\Program Files\\App\\app.exe"', "", "abrir app.exe"),
    (A, "calc", "", "abrir calc"),
    (M, "", "", "comando"),
    (W, "", "", "comando"),
], ids=["tecla", "botao-direito", "lateral-2", "texto", "texto-de-varias-linhas", "texto-longo", "aplicativo-com-caminho", "aplicativo-com-aspas",
        "aplicativo-so-o-nome", "mover", "esperar"])
def test_o_resumo_do_conteudo_diz_a_frase_do_comando_que_tem_esse_conteudo(tipo, alvo, texto, frase):
    assert resumo_do_conteudo(tipo, alvo, texto) == frase
    assert resumo_do_conteudo(tipo, alvo, texto) == resumo_do_comando(Command(type=tipo, target=alvo, text=texto))


def test_o_resumo_do_conteudo_tem_alvo_e_texto_opcionais():
    assert resumo_do_conteudo(K, "Q") == "tecla Q"
    assert resumo_do_conteudo(T, texto="oi") == "texto «oi»"


@pytest.mark.parametrize("nome", MAPAS, ids=IDS_MAPAS)
def test_nos_mapas_reais_o_resumo_do_conteudo_e_o_do_comando_em_todos_os_comandos(legacy_maps, nome):
    mapa = map_from_json(legacy_maps[nome])
    for comando in mapa.commands:
        assert resumo_do_conteudo(comando.type, comando.target, comando.text) == resumo_do_comando(comando), comando.id


# ------------------------------------------------------------------------------------------------ os mapas reais e a varredura
@pytest.mark.parametrize("nome", MAPAS, ids=IDS_MAPAS)
def test_nos_mapas_reais_o_provisorio_em_cada_posicao_nao_executa_nada_e_removido_deixa_o_mapa_identico(legacy_maps, nome):
    mapa = map_from_json(legacy_maps[nome])
    assert mapa.validate() == []
    total = len(mapa.commands)
    posicoes = list(range(total + 1)) if total <= 60 else sorted({0, 1, 2, total // 4, total // 2, 3 * total // 4, total - 2, total - 1, total})
    antes, fim, eventos = _foto(mapa), mapa.latest_end(), build_timeline(mapa)
    for indice in posicoes:
        for tipo in NOVOS:
            marca = _provisorio(mapa, indice, tipo)
            assert mapa.commands[indice].enabled is False
            assert mapa.validate() == []
            assert mapa.latest_end() == fim
            assert build_timeline(mapa) == eventos
            assert remover_provisorio(mapa, marca) is True
            assert _foto(mapa) == antes


@pytest.mark.parametrize("nome", MAPAS, ids=IDS_MAPAS)
def test_nos_mapas_reais_confirmar_cria_um_comando_valido_no_lugar_certo(legacy_maps, nome):
    mapa = map_from_json(legacy_maps[nome])
    total = len(mapa.commands)
    posicoes = list(range(total + 1)) if total <= 60 else sorted({0, 1, total // 2, total - 1, total})
    antes = _foto(mapa)
    for indice in posicoes:
        for tipo in NOVOS:
            marca = _provisorio(mapa, indice, tipo)
            _sucesso(confirmar_provisorio(mapa, marca))
            novo = mapa.commands[indice]
            assert novo.enabled is True and novo.id == marca.id
            assert novo.start == (mapa.commands[indice - 1].effective_end if indice else 0.0)
            assert mapa.validate() == []
            assert len(mapa.commands) == total + 1
            assert mapa.remove_command(marca.id) is True    # o que o Ctrl+Z faz: tirar o comando e nada mais
            assert _foto(mapa) == antes


def test_varredura_de_sequencias_o_mapa_e_o_de_antes_ou_o_de_antes_mais_o_confirmado():
    """O contrato do provisório numa sequência longa e embaralhada (semente fixa): criar numa posição qualquer, editar o conteúdo com valores
    bons e ruins, e terminar de um de três jeitos (confirmar, remover, ou a lista mudar no meio). Em todos, o mapa não ganha erro, **nenhum
    provisório sobra** e o resultado é o de antes, ou o de antes mais o comando confirmado no lugar certo."""
    rng = random.Random(20251119)
    mapa = _misto()
    erros = mapa.validate()
    for _passo in range(400):
        antes = _foto(mapa)
        tipo = rng.choice(NOVOS)
        indice = rng.randint(0, len(mapa.commands))
        marca = _provisorio(mapa, indice, tipo)
        for _ in range(rng.randint(0, 3)):
            if tipo == K:
                aplicar_alvo(mapa, marca, rng.choice(["q", "", "  ", "f5", "ç"]))
            elif tipo == B:
                aplicar_alvo(mapa, marca, rng.choice(["right", "x9", "middle", ""]))
            elif tipo == T:
                aplicar_texto(mapa, marca, rng.choice(["olá", "", "x" * 50]))
            else:
                aplicar_alvo(mapa, marca, rng.choice(["calc.exe", "", "C:\\", '"C:\\a b\\c.exe"']))
        desfecho = rng.choice(["confirma", "remove", "lista-mudou"])
        if desfecho == "confirma":
            _sucesso(confirmar_provisorio(mapa, marca))
            depois = _foto(mapa)
            assert depois[:indice] == antes[:indice] and depois[indice + 1:] == antes[indice:]
            assert mapa.commands[indice].enabled is True
            if len(mapa.commands) > 14:                    # mantém o mapa pequeno: desfaz o que acabou de criar
                assert mapa.remove_command(marca.id) is True
                assert _foto(mapa) == antes
        elif desfecho == "remove":
            assert remover_provisorio(mapa, marca) is True
            assert _foto(mapa) == antes
        else:
            mapa.insert_command(_intruso(), 0)
            recusa = confirmar_provisorio(mapa, marca)
            assert recusa.ok is False and recusa.mensagem == MENSAGEM_MUDOU
            assert remover_provisorio(mapa, marca) is True
            assert mapa.remove_command("intruso") is True
            assert _foto(mapa) == antes
        assert all(c.enabled for c in mapa.commands), "nenhum provisório sobra"
        assert mapa.validate() == erros
