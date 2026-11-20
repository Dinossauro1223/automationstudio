"""O seletor de tipo do comando novo e a ficha dele (automationstudio/teclado_novo.py): lógica pura, sem Qt e sem relógio.

Ficha: md/FICHA_TECLADO_T3B_25_9.md (T3b-3: o seletor; T3b-8 e T3b-14 no que ele entrega ao controlador). O seletor é uma máquina de dois
estados, fechado e aberto. Quem o abre é a ligação (o `Insert`, T3b-1); aberto, a letra escolhe o tipo, o B pede a barra lateral e o Esc fecha, e
o resto da janela não o conhece. Aqui se prova o que ele decide, tecla por tecla, nas duas pontas (cada tecla que ele trata está escrita na frase,
e a frase não promete nenhuma que ele não trate), e que as três peças do comando novo encaixam: a letra vira um comando provisório de verdade
(`teclado_aplicar`) e o controlador (`teclado_edicao`) abre a edição certa para ele, nos três mapas reais do dono.
"""
from __future__ import annotations

import dataclasses
import pathlib
import random
import re

import pytest

from automationstudio import teclado_novo as tn
from automationstudio.core import AutomationMap, Command, InputType, map_from_json
from automationstudio.teclado_aplicar import (TEXTO_PADRAO, TIPOS_DO_NOVO, aplicar_alvo, aplicar_texto, confirmar_provisorio, criar_provisorio,
                                              remover_provisorio)
from automationstudio.teclado_edicao import (AbrirAplicativo, AbrirTexto, AplicarAlvo, AplicarTexto, Cancelar, Desmarcar, Dica, EdicaoPorTeclado,
                                             Estado, IniciarCaptura, Marcar, MostrarValor, Resposta, Tecla, chave_da_tecla, dica_do_estado,
                                             linha_info_de)
from automationstudio.teclado_novo import (ERRO_DA_TECLA, LETRA_DA_BARRA_LATERAL, ROTULO_DA_BARRA_LATERAL, TIPOS, FecharSeletor, PedirBarraLateral,
                                           PedirNovo, SeletorDeTipo, TipoDoNovo, frase_do_seletor, linha_do_novo)
from automationstudio.teclado_teclas import NOMES_DA_CAPTURA

K, B, T, A = InputType.KEY, InputType.MOUSE_BUTTON, InputType.TEXT, InputType.APP_OPEN
OUTROS_TIPOS = (InputType.MOUSE_MOVE, InputType.MOUSE_SCROLL, InputType.WAIT)  # os que só a barra lateral cria (o B)
T0 = 100.0
NADA = Resposta(False, ())
MAPAS = ["Click genshin", "Exemplo — Primeira automação", "Flins combo"]
IDS_MAPAS = ["click-genshin", "exemplo", "flins-combo"]

FRASE_7 = ("Comando novo (será o #7):  T tecla  ·  M mouse (clique)  ·  E escrever texto  ·  A aplicativo  ·  "
           "B barra lateral (mover, rolar, esperar)  ·  Esc cancela")
# As teclas que não são do seletor mas também não são "erro": modificadores sozinhos (o primeiro toque de Shift+T ou de Ctrl+Z).
SO_MODIFICADORES = ("SHIFT", "CTRL", "ALT", "ALTGR", "CAPSLOCK")
UNIVERSO = ([Tecla(nome) for nome in NOMES_DA_CAPTURA] + [Tecla(nome, shift=True) for nome in NOMES_DA_CAPTURA]
            + [Tecla(""), Tecla("", "'"), Tecla("", "´"), Tecla("", "\\"), Tecla("", "ç")])


def _aberto(numero: int = 7) -> SeletorDeTipo:
    seletor = SeletorDeTipo()
    seletor.abrir(numero)
    return seletor


def _erro(numero: int = 7) -> Resposta:
    return Resposta(True, (Dica(f"Essa tecla não escolhe um tipo.  {frase_do_seletor(numero)}"),))


def _classe(resposta: Resposta) -> str:
    """Como o seletor tratou a tecla: 'age' (um pedido ou o fechamento), 'erro' (a frase com o aviso), 'ignora' (nada, a tecla segue para a janela)."""
    if not resposta.efeitos:
        return "ignora"
    if any(isinstance(e, (PedirNovo, PedirBarraLateral, FecharSeletor)) for e in resposta.efeitos):
        return "age"
    assert len(resposta.efeitos) == 1 and isinstance(resposta.efeitos[0], Dica) and resposta.efeitos[0].texto.startswith(ERRO_DA_TECLA)
    return "erro"


# ------------------------------------------------------------------------------------------------ a tabela dos tipos
def test_a_tabela_dos_tipos_e_exatamente_esta():
    assert [(t.letra, t.tipo, t.rotulo) for t in TIPOS] == [("T", K, "tecla"), ("M", B, "mouse (clique)"), ("E", T, "escrever texto"),
                                                           ("A", A, "aplicativo")]
    assert all(isinstance(t, TipoDoNovo) for t in TIPOS)
    assert LETRA_DA_BARRA_LATERAL == "B"
    assert ROTULO_DA_BARRA_LATERAL == "barra lateral (mover, rolar, esperar)"


def test_os_tipos_do_seletor_sao_os_do_provisorio_e_na_mesma_ordem():
    assert tuple(t.tipo for t in TIPOS) == TIPOS_DO_NOVO


def test_cada_letra_e_a_inicial_da_palavra_que_a_nomeia():
    for t in TIPOS:
        assert t.rotulo[0].upper() == t.letra, t
    assert ROTULO_DA_BARRA_LATERAL[0].upper() == LETRA_DA_BARRA_LATERAL


def test_as_letras_do_seletor_sao_todas_diferentes_e_nenhuma_e_o_esc():
    letras = [t.letra for t in TIPOS] + [LETRA_DA_BARRA_LATERAL]
    assert len(set(letras)) == len(letras) == 5
    assert all(len(letra) == 1 and letra.isalpha() and letra.isupper() for letra in letras)


def test_o_rotulo_do_B_cita_os_tres_tipos_que_so_a_barra_lateral_cria():
    for palavra in ("mover", "rolar", "esperar"):
        assert palavra in ROTULO_DA_BARRA_LATERAL


def test_os_quatro_tipos_mais_o_B_cobrem_todos_os_tipos_de_comando():
    escolhidos = {t.tipo for t in TIPOS}
    assert escolhidos.isdisjoint(OUTROS_TIPOS)
    assert escolhidos | set(OUTROS_TIPOS) == set(InputType)


def test_a_lista_de_tipos_da_barra_lateral_de_verdade_e_a_que_o_seletor_cobre():
    """Se alguém puser um tipo novo na barra lateral, o seletor e a frase dele precisam ser revistos: este teste lê a lista do código."""
    fonte = (pathlib.Path(tn.__file__).parent / "command_editor.py").read_text(encoding="utf-8")
    achados = re.findall(r"type_combo\.addItem\([^()]*?,\s*InputType\.(\w+)\)", fonte)
    assert len(achados) == len(set(achados)) == len(InputType)
    assert {InputType[nome] for nome in achados} == {t.tipo for t in TIPOS} | set(OUTROS_TIPOS)


# ------------------------------------------------------------------------------------------------ a frase
def test_a_frase_do_seletor_e_exatamente_esta():
    assert frase_do_seletor(7) == FRASE_7


@pytest.mark.parametrize("numero", [1, 2, 10, 99, 1234])
def test_a_frase_leva_o_numero_da_linha_que_o_comando_novo_teria(numero):
    assert frase_do_seletor(numero) == FRASE_7.replace("#7", f"#{numero}")


@pytest.mark.parametrize("numero", [0, -1, -50])
def test_numero_de_linha_menor_que_1_e_erro(numero):
    with pytest.raises(ValueError):
        frase_do_seletor(numero)


def test_a_frase_escreve_cada_tecla_que_o_seletor_trata():
    frase = frase_do_seletor(3)
    for t in TIPOS:
        assert f"{t.letra} {t.rotulo}" in frase
    assert f"{LETRA_DA_BARRA_LATERAL} {ROTULO_DA_BARRA_LATERAL}" in frase
    assert frase.endswith("Esc cancela")


# ------------------------------------------------------------------------------------------------ fechado
def test_um_seletor_novo_esta_fechado_e_sem_numero():
    seletor = SeletorDeTipo()
    assert seletor.aberto is False
    assert seletor.numero is None


def test_fechado_o_seletor_nao_responde_a_nenhuma_tecla_e_continua_fechado():
    for tecla in UNIVERSO:
        seletor = SeletorDeTipo()
        assert seletor.pressionar(tecla) == NADA, tecla
        assert seletor.aberto is False and seletor.numero is None


def test_descartar_com_o_seletor_fechado_nao_faz_nada():
    seletor = SeletorDeTipo()
    assert seletor.descartar() == NADA
    assert seletor.aberto is False


# ------------------------------------------------------------------------------------------------ abrir
def test_abrir_mostra_a_frase_com_o_numero_e_consome():
    seletor = SeletorDeTipo()
    assert seletor.abrir(7) == Resposta(True, (Dica(FRASE_7),))
    assert seletor.aberto is True
    assert seletor.numero == 7


@pytest.mark.parametrize("numero", [0, -3])
def test_abrir_com_numero_invalido_e_erro_e_o_seletor_continua_fechado(numero):
    seletor = SeletorDeTipo()
    with pytest.raises(ValueError):
        seletor.abrir(numero)
    assert seletor.aberto is False and seletor.numero is None


def test_abrir_com_o_seletor_ja_aberto_e_erro_e_ele_continua_como_estava():
    seletor = _aberto(7)
    with pytest.raises(ValueError):
        seletor.abrir(9)
    assert seletor.aberto is True and seletor.numero == 7
    assert seletor.pressionar(Tecla("X")) == _erro(7)


def test_o_seletor_pode_ser_aberto_de_novo_depois_de_fechar_e_o_numero_e_o_novo():
    seletor = _aberto(3)
    assert seletor.pressionar(Tecla("T")).efeitos == (PedirNovo(K),)
    assert seletor.aberto is False and seletor.numero is None
    assert seletor.abrir(4) == Resposta(True, (Dica(frase_do_seletor(4)),))
    assert seletor.numero == 4
    assert seletor.pressionar(Tecla("X")) == _erro(4)


# ------------------------------------------------------------------------------------------------ escolher o tipo
@pytest.mark.parametrize("letra, tipo", [("T", K), ("M", B), ("E", T), ("A", A)])
def test_a_letra_escolhe_o_tipo_e_fecha_o_seletor(letra, tipo):
    seletor = _aberto()
    assert seletor.pressionar(Tecla(letra, letra.lower())) == Resposta(True, (PedirNovo(tipo),))
    assert seletor.aberto is False and seletor.numero is None


@pytest.mark.parametrize("letra, tipo", [("T", K), ("M", B), ("E", T), ("A", A)])
def test_a_letra_vale_minuscula_maiuscula_e_com_shift(letra, tipo):
    """O nome da tecla do Studio vem em maiúsculas; o seletor também aceita o que chegar em minúsculas e a letra apertada com Shift."""
    for tecla in (Tecla(letra), Tecla(letra.lower()), Tecla(letra, letra.upper(), shift=True), Tecla(letra, letra.lower())):
        seletor = _aberto()
        assert seletor.pressionar(tecla) == Resposta(True, (PedirNovo(tipo),)), tecla
        assert seletor.aberto is False


def test_o_B_pede_a_barra_lateral_e_fecha_o_seletor():
    for tecla in (Tecla("B", "b"), Tecla("b"), Tecla("B", "B", shift=True)):
        seletor = _aberto()
        assert seletor.pressionar(tecla) == Resposta(True, (PedirBarraLateral(),)), tecla
        assert seletor.aberto is False and seletor.numero is None


def test_o_pedido_de_um_tipo_leva_o_tipo_e_nada_mais():
    seletor = _aberto()
    pedido = seletor.pressionar(Tecla("E")).efeitos[0]
    assert pedido == PedirNovo(InputType.TEXT) and pedido.tipo is InputType.TEXT
    assert PedirNovo(K) != PedirNovo(B)


# ------------------------------------------------------------------------------------------------ o Esc
def test_o_esc_fecha_o_seletor_e_diz_que_foi_o_dono_que_desistiu():
    seletor = _aberto()
    assert seletor.pressionar(Tecla("ESC")) == Resposta(True, (FecharSeletor(por_esc=True),))
    assert seletor.aberto is False and seletor.numero is None


def test_o_esc_com_shift_nao_fecha_e_vale_como_outra_tecla():
    """Como em todo o T3a, só o Esc sozinho é o Esc (o Shift+Esc é uma tecla a gravar na captura)."""
    seletor = _aberto()
    assert seletor.pressionar(Tecla("ESC", shift=True)) == _erro()
    assert seletor.aberto is True


def test_o_fechamento_por_esc_e_o_por_descarte_sao_efeitos_diferentes():
    assert FecharSeletor(por_esc=True) != FecharSeletor(por_esc=False)
    assert FecharSeletor(True) == FecharSeletor(por_esc=True)


# ------------------------------------------------------------------------------------------------ outras teclas
def test_outra_tecla_mostra_o_aviso_na_frente_da_frase_e_o_seletor_continua_aberto():
    seletor = _aberto(7)
    resposta = seletor.pressionar(Tecla("X"))
    assert resposta == Resposta(True, (Dica("Essa tecla não escolhe um tipo.  " + FRASE_7),))
    assert seletor.aberto is True and seletor.numero == 7
    assert ERRO_DA_TECLA == "Essa tecla não escolhe um tipo."


def test_o_aviso_nao_se_acumula_e_depois_dele_a_letra_certa_ainda_vale():
    seletor = _aberto(7)
    primeira = seletor.pressionar(Tecla("X"))
    segunda = seletor.pressionar(Tecla("ENTER"))
    assert primeira == segunda == _erro(7)
    assert seletor.pressionar(Tecla("INSERT")) == _erro(7)
    assert seletor.pressionar(Tecla("A")) == Resposta(True, (PedirNovo(A),))


def test_tecla_sem_nome_no_studio_tambem_recebe_o_aviso():
    for tecla in (Tecla(""), Tecla("", "'"), Tecla("", "´")):
        seletor = _aberto()
        assert seletor.pressionar(tecla) == _erro(), tecla
        assert seletor.aberto is True


@pytest.mark.parametrize("nome", ["ENTER", "SPACE", "TAB", "BACKSPACE", "DELETE", "INSERT", "UP", "DOWN", "LEFT", "RIGHT", "HOME", "END",
                                  "PAGEUP", "PAGEDOWN", "F1", "F2", "F12", "1", "0", "Q", "Z", "Ç", "NUM5", "NUMENTER"])
def test_as_teclas_que_poderiam_ser_confundidas_recebem_o_aviso_e_nao_mexem_na_tabela(nome):
    """Setas, Tab, Enter, Home... também são consumidas: se seguissem para a tabela, a linha atual mudaria com o seletor aberto."""
    seletor = _aberto()
    assert seletor.pressionar(Tecla(nome)) == _erro()
    assert seletor.pressionar(Tecla(nome, shift=True)) == _erro()
    assert seletor.aberto is True


# ------------------------------------------------------------------------------------------------ o que volta para a janela
@pytest.mark.parametrize("nome", ["T", "M", "E", "A", "B", "ESC", "X", "ENTER", "Z", "F5", "INSERT"])
def test_ctrl_e_alt_voltam_inteiros_para_a_janela_e_o_seletor_nao_muda(nome):
    for tecla in (Tecla(nome, ctrl=True), Tecla(nome, alt=True), Tecla(nome, ctrl=True, alt=True), Tecla(nome, ctrl=True, shift=True)):
        seletor = _aberto(7)
        assert seletor.pressionar(tecla) == NADA, tecla
        assert seletor.aberto is True and seletor.numero == 7
        assert seletor.pressionar(Tecla("M")) == Resposta(True, (PedirNovo(B),))


@pytest.mark.parametrize("nome", SO_MODIFICADORES)
def test_modificador_sozinho_nao_recebe_aviso_e_segue_para_a_janela(nome):
    """Shift (ou Caps Lock) é o primeiro toque de uma letra maiúscula; Ctrl e Alt, o de um atalho: nenhum deles é "tecla errada"."""
    for tecla in (Tecla(nome), Tecla(nome, shift=True)):
        seletor = _aberto(7)
        assert seletor.pressionar(tecla) == NADA, tecla
        assert seletor.aberto is True and seletor.numero == 7
    seletor = _aberto(7)
    seletor.pressionar(Tecla(nome))
    assert seletor.pressionar(Tecla("T", "T", shift=nome == "SHIFT")) == Resposta(True, (PedirNovo(K),))


# ------------------------------------------------------------------------------------------------ as duas pontas, em todas as teclas
def test_o_que_o_seletor_faz_e_exatamente_o_que_a_frase_diz():
    """Nenhuma tecla a mais e nenhuma a menos: cada tecla do universo é classificada pelo que o seletor FAZ e o conjunto bate com a frase."""
    agem, erram, ignoram = set(), set(), set()
    for tecla in UNIVERSO:
        classe = _classe(_aberto().pressionar(tecla))
        {"age": agem, "erro": erram, "ignora": ignoram}[classe].add((tecla.nome, tecla.shift))
    letras = {t.letra for t in TIPOS} | {LETRA_DA_BARRA_LATERAL}
    assert agem == {(letra, False) for letra in letras} | {(letra, True) for letra in letras} | {("ESC", False)}
    assert ignoram == {(nome, False) for nome in SO_MODIFICADORES} | {(nome, True) for nome in SO_MODIFICADORES}
    assert len(erram) + len(agem) + len(ignoram) == len({(t.nome, t.shift) for t in UNIVERSO})
    frase = frase_do_seletor(5)
    for letra in letras:
        assert f"{letra} " in frase
    assert "Esc cancela" in frase


def test_so_o_esc_sozinho_e_as_letras_do_seletor_fecham_ele():
    fecham = []
    for tecla in UNIVERSO:
        seletor = _aberto()
        seletor.pressionar(tecla)
        if not seletor.aberto:
            fecham.append(chave_da_tecla(tecla))
    letras = [t.letra for t in TIPOS] + [LETRA_DA_BARRA_LATERAL]
    assert sorted(fecham) == sorted(letras + [f"SHIFT+{letra}" for letra in letras] + ["ESC"])


def test_cada_tecla_responde_o_mesmo_com_o_seletor_novo_ou_depois_de_outras_teclas_com_aviso():
    """O aviso não deixa resto no seletor: a resposta de uma tecla não depende das teclas erradas que vieram antes."""
    rng = random.Random(20251120)
    for tecla in UNIVERSO:
        sozinha = _aberto(9).pressionar(tecla)
        seletor = _aberto(9)
        for _ in range(rng.randint(1, 4)):
            assert seletor.pressionar(Tecla("X")) == _erro(9)
        assert seletor.pressionar(tecla) == sozinha, tecla


def test_varredura_de_sequencias_o_seletor_nunca_fica_preso_nem_pede_duas_vezes():
    rng = random.Random(20251121)
    pedidos_vistos = set()
    for _ in range(800):
        numero = rng.randint(1, 60)
        seletor = _aberto(numero)
        terminou = False
        for _passo in range(rng.randint(1, 9)):
            tecla = rng.choice(UNIVERSO)
            resposta = seletor.pressionar(tecla)
            if terminou:
                assert resposta == NADA and not seletor.aberto  # depois de fechado, o seletor não pede mais nada
                continue
            classe = _classe(resposta)
            if classe == "age":
                terminou = True
                assert len(resposta.efeitos) == 1 and resposta.consumida is True
                assert not seletor.aberto and seletor.numero is None
                pedidos_vistos.add(type(resposta.efeitos[0]))
            else:
                assert seletor.aberto and seletor.numero == numero
                if classe == "erro":
                    assert resposta == _erro(numero)
                else:
                    assert resposta == NADA
    assert pedidos_vistos == {PedirNovo, PedirBarraLateral, FecharSeletor}


# ------------------------------------------------------------------------------------------------ descartar
def test_descartar_com_o_seletor_aberto_fecha_sem_dizer_que_foi_o_dono_e_nao_consome():
    seletor = _aberto(7)
    assert seletor.descartar() == Resposta(False, (FecharSeletor(por_esc=False),))
    assert seletor.aberto is False and seletor.numero is None
    assert seletor.pressionar(Tecla("T")) == NADA  # a letra, depois de descartado, já não escolhe nada
    assert seletor.descartar() == NADA


def test_depois_de_descartar_o_seletor_abre_de_novo_do_zero():
    seletor = _aberto(7)
    seletor.pressionar(Tecla("X"))
    seletor.descartar()
    assert seletor.abrir(2) == Resposta(True, (Dica(frase_do_seletor(2)),))
    assert seletor.numero == 2


# ------------------------------------------------------------------------------------------------ a ficha do comando novo
def _mapa_com(*comandos: Command) -> AutomationMap:
    return AutomationMap(name="Teste", commands=list(comandos))


def _tecla(id_: str, inicio: float, alvo: str = "Q") -> Command:
    return Command(id=id_, type=K, target=alvo, start=inicio, duration=0.1)


@pytest.mark.parametrize("tipo", TIPOS_DO_NOVO)
def test_a_ficha_do_novo_e_a_ficha_comum_do_provisorio(tipo):
    mapa = _mapa_com(_tecla("a", 0.0), _tecla("b", 0.5))
    criar_provisorio(mapa, 1, tipo, "notepad.exe")
    ficha = linha_do_novo(mapa, 1)
    comum = linha_info_de(mapa, 1)
    if tipo == T:
        assert ficha.texto == "" and comum.texto == TEXTO_PADRAO
        assert ficha == dataclasses.replace(comum, texto="")
    else:
        assert ficha == comum
    assert ficha.indice == 1 and ficha.tipo == tipo


@pytest.mark.parametrize("tipo, alvo", [(K, "A"), (B, "left"), (A, "notepad.exe")])
def test_a_ficha_traz_o_alvo_padrao_do_provisorio(tipo, alvo):
    mapa = _mapa_com(_tecla("a", 0.0))
    criar_provisorio(mapa, 1, tipo, "notepad.exe")
    assert linha_do_novo(mapa, 1).alvo == alvo


def test_a_ficha_do_texto_vem_vazia_mas_o_mapa_guarda_o_texto_padrao_ate_o_dono_digitar():
    mapa = _mapa_com(_tecla("a", 0.0))
    criar_provisorio(mapa, 1, T)
    assert linha_do_novo(mapa, 1).texto == ""
    assert mapa.commands[1].text == TEXTO_PADRAO


def test_a_ficha_so_le_o_mapa():
    mapa = _mapa_com(_tecla("a", 0.0), _tecla("b", 0.5))
    for tipo in TIPOS_DO_NOVO:
        criar_provisorio(mapa, 1, tipo, "notepad.exe")
        antes = [c.to_dict() for c in mapa.commands]
        linha_do_novo(mapa, 1)
        assert [c.to_dict() for c in mapa.commands] == antes
        mapa.commands.pop(1)


def test_a_ficha_de_uma_linha_que_nao_existe_e_erro_de_indice():
    mapa = _mapa_com(_tecla("a", 0.0))
    with pytest.raises(IndexError):
        linha_do_novo(mapa, 3)


# ------------------------------------------------------------------------------------------------ as três peças juntas
def _escolher(letra: str, mapa: AutomationMap, indice: int, programa: str = "notepad.exe"):
    """O que a ligação fará, passo a passo: o seletor aberto, a letra, o provisório no mapa e a edição aberta no controlador."""
    seletor = _aberto(indice + 1)
    resposta = seletor.pressionar(Tecla(letra))
    assert len(resposta.efeitos) == 1 and isinstance(resposta.efeitos[0], PedirNovo), resposta
    marca = criar_provisorio(mapa, indice, resposta.efeitos[0].tipo, programa)
    controlador = EdicaoPorTeclado()
    abertura = controlador.abrir_novo(T0, linha_do_novo(mapa, indice))
    return controlador, marca, abertura


def _foto(mapa: AutomationMap) -> list[dict]:
    return [c.to_dict() for c in mapa.commands]


def test_t_leva_o_controlador_a_capturar_a_tecla_do_comando_novo():
    mapa = _mapa_com(_tecla("a", 0.0), _tecla("b", 0.5))
    controlador, _marca, abertura = _escolher("T", mapa, 1)
    assert controlador.estado == Estado.TECLA and controlador.novo is True and controlador.linha == 1
    assert abertura == Resposta(True, (Marcar(1), IniciarCaptura(1, "A"), Dica(dica_do_estado(Estado.TECLA, novo=True))))


def test_m_leva_o_controlador_ao_botao_esquerdo():
    mapa = _mapa_com(_tecla("a", 0.0), _tecla("b", 0.5))
    controlador, _marca, abertura = _escolher("M", mapa, 2)
    assert controlador.estado == Estado.BOTAO and controlador.botao == "left"
    assert MostrarValor("Botão do mouse: esquerdo (left)") in abertura.efeitos


def test_e_abre_o_editor_de_texto_vazio_e_o_enter_vazio_e_recusado():
    mapa = _mapa_com(_tecla("a", 0.0))
    controlador, _marca, abertura = _escolher("E", mapa, 1)
    assert controlador.estado == Estado.TEXTO and AbrirTexto(1, "") in abertura.efeitos
    recusa = controlador.pressionar(Tecla("ENTER"), T0 + 5.0, None, "")
    assert recusa.efeitos[0].texto.startswith("O texto não pode ficar vazio") and controlador.estado == Estado.TEXTO


def test_a_abre_a_janela_do_programa_com_o_programa_que_o_chamador_deu():
    mapa = _mapa_com(_tecla("a", 0.0))
    controlador, _marca, abertura = _escolher("A", mapa, 0, programa="calc.exe")
    assert controlador.estado == Estado.APLICATIVO and AbrirAplicativo(0, "calc.exe") in abertura.efeitos


def test_o_enter_logo_depois_da_letra_nunca_leva_ao_tempo_nem_a_espera():
    """T3b-8 e T3b-14: o "Enter, Enter" não existe para o comando novo, em nenhum dos quatro tipos e em nenhum intervalo."""
    for letra in "TMEA":
        for intervalo in (0.0, 0.05, 0.3, 0.4):
            mapa = _mapa_com(_tecla("a", 0.0))
            controlador, _marca, _abertura = _escolher(letra, mapa, 1)
            controlador.pressionar(Tecla("ENTER"), T0 + intervalo, None, "x")
            assert controlador.estado not in (Estado.TEMPO, Estado.ESPERA), (letra, intervalo)


def test_tecla_a_padrao_apertada_duas_vezes_cria_o_comando_e_so_ele():
    mapa = _mapa_com(_tecla("a", 0.0), _tecla("b", 0.5))
    antes = _foto(mapa)
    controlador, marca, _abertura = _escolher("T", mapa, 1)
    assert controlador.pressionar(Tecla("A"), T0 + 1.0).consumida is True
    fim = controlador.pressionar(Tecla("A"), T0 + 1.5)
    assert fim == Resposta(True, (Desmarcar(),))  # a tecla é a própria padrão: nada a gravar; quem manda é o Desmarcar (T3b-6)
    assert confirmar_provisorio(mapa, marca).ok
    assert [c.target for c in mapa.commands] == ["Q", "A", "Q"] and all(c.enabled for c in mapa.commands)
    assert [c.id for i, c in enumerate(mapa.commands) if i != 1] == [d["id"] for d in antes]  # os dois de antes continuam, nos mesmos lugares


def test_tecla_trocada_grava_no_provisorio_e_a_confirmacao_o_ativa():
    mapa = _mapa_com(_tecla("a", 0.0))
    controlador, marca, _abertura = _escolher("T", mapa, 1)
    controlador.pressionar(Tecla("F7"), T0 + 1.0)
    fim = controlador.pressionar(Tecla("F7"), T0 + 1.2)
    assert fim == Resposta(True, (AplicarAlvo(1, "F7"), Desmarcar()))
    assert aplicar_alvo(mapa, marca, "F7").ok and confirmar_provisorio(mapa, marca).ok
    assert mapa.commands[1].target == "F7" and mapa.commands[1].enabled is True


def test_botao_trocado_grava_no_provisorio_e_a_confirmacao_o_ativa():
    mapa = _mapa_com(_tecla("a", 0.0))
    controlador, marca, _abertura = _escolher("M", mapa, 1)
    controlador.pressionar(Tecla("RIGHT"), T0 + 1.0)
    fim = controlador.pressionar(Tecla("ENTER"), T0 + 2.0)
    assert fim == Resposta(True, (AplicarAlvo(1, "right"), Desmarcar()))
    assert aplicar_alvo(mapa, marca, "right").ok and confirmar_provisorio(mapa, marca).ok
    assert mapa.commands[1].type == B and mapa.commands[1].target == "right" and mapa.commands[1].enabled is True


def test_texto_digitado_grava_no_provisorio_e_a_confirmacao_o_ativa():
    mapa = _mapa_com(_tecla("a", 0.0))
    controlador, marca, _abertura = _escolher("E", mapa, 1)
    fim = controlador.pressionar(Tecla("ENTER"), T0 + 5.0, None, "olá mundo")
    assert fim == Resposta(True, (AplicarTexto(1, "olá mundo"), Desmarcar()))
    assert aplicar_texto(mapa, marca, "olá mundo").ok and confirmar_provisorio(mapa, marca).ok
    assert mapa.commands[1].text == "olá mundo" and mapa.commands[1].enabled is True


def test_programa_escolhido_grava_no_provisorio_e_a_confirmacao_o_ativa():
    mapa = _mapa_com(_tecla("a", 0.0))
    controlador, marca, _abertura = _escolher("A", mapa, 1)
    fim = controlador.conteudo_resolvido("calc.exe")
    assert fim == Resposta(True, (AplicarAlvo(1, "calc.exe"), Desmarcar()))
    assert aplicar_alvo(mapa, marca, "calc.exe").ok and confirmar_provisorio(mapa, marca).ok
    assert mapa.commands[1].type == A and mapa.commands[1].target.lower().endswith("calc.exe") and mapa.commands[1].enabled is True


@pytest.mark.parametrize("letra", list("TMEA"))
def test_esc_no_meio_cancela_e_o_mapa_volta_identico(letra):
    mapa = _mapa_com(_tecla("a", 0.0), _tecla("b", 0.5))
    antes = _foto(mapa)
    controlador, marca, _abertura = _escolher(letra, mapa, 1)
    if letra == "A":
        resposta = controlador.conteudo_resolvido(None)  # fechar a janela do programa sem escolher
    else:
        resposta = controlador.pressionar(Tecla("ESC"), T0 + 1.0)
    assert resposta.efeitos == (Cancelar(),) and controlador.estado == Estado.NAVEGANDO and controlador.novo is False
    assert remover_provisorio(mapa, marca) is True
    assert _foto(mapa) == antes


@pytest.mark.parametrize("nome", MAPAS, ids=IDS_MAPAS)
def test_nos_mapas_reais_cada_letra_em_cada_lugar_cria_e_cancela_sem_deixar_rastro(legacy_maps, nome):
    original = map_from_json(legacy_maps[nome])
    total = len(original.commands)
    lugares = sorted({0, 1, total // 2, total - 1, total})
    for letra in "TMEA":
        for indice in lugares:
            mapa = map_from_json(legacy_maps[nome])
            antes = _foto(mapa)
            controlador, marca, abertura = _escolher(letra, mapa, indice)
            assert abertura.consumida is True and controlador.linha == indice and controlador.novo is True
            assert mapa.commands[indice].enabled is False and len(mapa.commands) == total + 1
            controlador.descartar()
            assert remover_provisorio(mapa, marca) is True
            assert _foto(mapa) == antes, (nome, letra, indice)


@pytest.mark.parametrize("nome", MAPAS, ids=IDS_MAPAS)
def test_nos_mapas_reais_o_comando_criado_pela_tecla_padrao_fica_valido_e_ativo(legacy_maps, nome):
    for indice in (0, 3):
        mapa = map_from_json(legacy_maps[nome])
        if indice >= len(mapa.commands):
            continue
        erros_antes = [e for c in mapa.commands for e in c.validate()]
        controlador, marca, _abertura = _escolher("T", mapa, indice)
        controlador.pressionar(Tecla("A"), T0 + 1.0)
        assert controlador.pressionar(Tecla("A"), T0 + 1.2).efeitos == (Desmarcar(),)
        assert confirmar_provisorio(mapa, marca).ok
        assert mapa.commands[indice].enabled is True and mapa.commands[indice].target == "A"
        assert [e for c in mapa.commands for e in c.validate()] == erros_antes
