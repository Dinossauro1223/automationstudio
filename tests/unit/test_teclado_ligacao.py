"""A ligação do controlador da edição pelo teclado com a janela (25.9, T3a): `automationstudio/teclado_ligacao.py`.

Ficha: md/FICHA_TECLADO_T3_25_9.md (T3-3, T3-4, T3-7, T3-8, T3-9, T3-12, T3-13, T3-14). O controlador (`teclado_edicao.py`, T2) decide; a
ligação é quem o entrega à janela: traduz o que ele manda (17 efeitos) em chamadas a uma PORTA (a janela de verdade, no `teclado_ui.py`),
decide o que a janela NÃO deve deixar passar ao Qt, e mantém dois interruptores atrelados ao ESTADO do controlador: os atalhos de automação
suspensos enquanto se captura a tecla, e o relógio de 30 Hz ligado enquanto se ajusta um valor.

Aqui a porta é FALSA (`PortaFalsa`): registra cada chamada, e as gravações de verdade (`teclado_aplicar`) acontecem num mapa de verdade, então os
fluxos do pedido do dono são provados de ponta a ponta sem Qt: o controlador real, a ligação, as gravações reais e o relógio (falso: o tempo é
avançado à mão, então "Enter, Enter em 0,2 s" e "segurar a seta por 3 s" são provados com números).

Uma regra refina a do T3-3 e está provada aqui: a repetição do sistema (tecla segurada) é consumida SE o aperto que a originou foi consumido
(o mesmo princípio para todos os estados), e segue para o Qt se aquele aperto seguiu. Assim segurar o Esc que cancelou uma edição não chega ao
Esc do aplicativo, segurar a tecla que confirmou não vira busca por letra na tabela, e segurar ↓ continua rolando as linhas.
"""
from __future__ import annotations

import ast
import pathlib
import random

import pytest

from automationstudio import teclado_edicao as te
from automationstudio import teclado_ligacao as tl
from automationstudio import teclado_novo as tn
from automationstudio.command_editor import indice_depois_da_selecao, programas_conhecidos
from automationstudio.core import ActionType, AutomationMap, Command, InputType, map_from_json
from automationstudio.teclado_aplicar import (MENSAGEM_MUDOU, aplicar_alvo, aplicar_espera, aplicar_tempo, aplicar_texto, confirmar_provisorio,
                                              criar_provisorio, lugar_do_novo, nome_do_processo, remover_provisorio)
from automationstudio.teclado_aplicar import marcar as marcar_o_comando
from automationstudio.teclado_edicao import (DICA_NAVEGANDO, DICA_TECLA_DESCONHECIDA, DICA_TEXTO_VAZIO, Estado, Resposta, Tecla, dica_do_estado,
                                             formatar_segundos, linha_info_de, valor_apos)
from automationstudio.teclado_ligacao import LigacaoDoTeclado, Porta
from automationstudio.teclado_novo import ERRO_DA_TECLA, frase_do_seletor, linha_do_novo
from testsupport.fake_clock import FakeClock

K, B, T, A, M = InputType.KEY, InputType.MOUSE_BUTTON, InputType.TEXT, InputType.APP_OPEN, InputType.MOUSE_MOVE
TECLA, TEXTO, PROGRAMA, BOTAO, SO_APERTA, MOVER = range(6)  # o índice de cada comando do mapa de teste
ENTER, ESC, ESQ, DIR, F2, CIMA, BAIXO = (Tecla("ENTER"), Tecla("ESC"), Tecla("LEFT"), Tecla("RIGHT"), Tecla("F2"), Tecla("UP"), Tecla("DOWN"))
APOSTROFO = Tecla("", "'")
SHIFT_ENTER = Tecla("ENTER", shift=True)
MENSAGEM_DO_ERRO = "Algo deu errado na edição pelo teclado; nada foi gravado."


def _mapa() -> AutomationMap:
    """Um comando de cada tipo que a edição pelo teclado trata, mais um só-aperta e um movimento (sem conteúdo simples)."""
    return AutomationMap(name="Ligação", commands=[
        Command(id="c0", type=K, target="E", start=0.0, duration=0.2),
        Command(id="c1", type=T, text="olá", start=1.0),
        Command(id="c2", type=A, target="notepad.exe", wait_process="notepad.exe", start=2.0),
        Command(id="c3", type=B, target="left", start=3.0, duration=0.1),
        Command(id="c4", type=K, target="Q", action=ActionType.PRESS, start=4.0),
        Command(id="c5", type=M, x=10, y=20, start=5.0),
    ])


class PortaFalsa:
    """O que a janela de verdade faz, em miniatura: registra cada pedido em `chamadas` (na ordem) e as gravações vão ao mapa de verdade."""

    def __init__(self, mapa: AutomationMap, selecionadas=(0,)):
        self.mapa, self.selecionadas = mapa, list(selecionadas)
        self.chamadas: list[tuple] = []
        self.leituras: list[str] = []
        self.editor = ""             # o que está no editor de texto: o teste "digita" aqui
        self.falhar_em: dict[str, Exception] = {}
        self.ao_marcar = None        # ganchos que simulam o Qt chamando a ligação de volta, no meio de um efeito
        self.ao_aplicar = None
        self.ao_criar = None         # (T3b) depois de o provisório entrar no mapa e na seleção, antes de `criar_novo` devolver
        self.ao_confirmar = None     # (T3b) depois de a confirmação dar certo
        self.ao_remover = None       # (T3b) depois de o provisório sair
        self.falhar_depois_de: dict[str, Exception] = {}   # (T3b) falha DEPOIS de o pedido ter mexido no mapa: o pior caso da janela de verdade
        self.atalhos_suspensos = False
        self.relogio_ligado = False
        self._marca = None
        # ---- o comando novo (T3b): o que a janela de verdade guarda e lê da tabela
        self.ancora, self.atual = None, -1   # a âncora do último clique e a linha atual da tabela (a regra do botão ＋ lê os dois além da seleção)
        self.sem_mapa = False                # a janela sem mapa aberto: `posicao_do_novo` devolve None
        self.provisorio = None               # a marca do comando novo que foi criado e ainda não foi confirmado nem removido
        self.antes_do_novo: list[str] = []   # os ids selecionados antes de criar: o que o Esc devolve à seleção
        self.emissoes: list[str] = []        # os `map_changed` que a janela emitiria: um por gravação de verdade e UM ao confirmar o comando novo
        self.barras: list[int] = []          # o índice com que a barra lateral de adicionar foi pedida

    def _pedido(self, nome, *argumentos):
        self.chamadas.append((nome, *argumentos))
        if nome in self.falhar_em:
            raise self.falhar_em[nome]

    # ---- leitura
    def quantas_linhas_selecionadas(self) -> int:
        self.leituras.append("quantas_linhas_selecionadas")
        return len(self.selecionadas)

    def linha_atual(self):
        self.leituras.append("linha_atual")
        return linha_info_de(self.mapa, self.selecionadas[0]) if len(self.selecionadas) == 1 else None

    def texto_do_editor(self) -> str:
        self.leituras.append("texto_do_editor")
        return self.editor

    # ---- ação
    def marcar(self, linha):
        self._pedido("marcar", linha)
        self._marca = marcar_o_comando(self.mapa, linha)
        if self.ao_marcar is not None:
            self.ao_marcar()

    def desmarcar(self):
        self._pedido("desmarcar")
        self._marca = None

    def fechar_editor(self):
        self._pedido("fechar_editor")

    def abrir_texto(self, linha, atual):
        self._pedido("abrir_texto", linha, atual)
        self.editor = atual

    def abrir_aplicativo(self, linha, atual):
        self._pedido("abrir_aplicativo", linha, atual)

    def propor_tecla(self, nome):
        self._pedido("propor_tecla", nome)

    def bip(self):
        self._pedido("bip")

    def aplicar_alvo(self, linha, valor, rotulo):
        self._pedido("aplicar_alvo", linha, valor, rotulo)
        return self._gravar(rotulo, lambda: aplicar_alvo(self.mapa, self._marca, valor))

    def aplicar_texto(self, linha, texto, rotulo):
        self._pedido("aplicar_texto", linha, texto, rotulo)
        return self._gravar(rotulo, lambda: aplicar_texto(self.mapa, self._marca, texto))

    def aplicar_tempo(self, linha, valor, rotulo):
        self._pedido("aplicar_tempo", linha, valor, rotulo)
        return self._gravar(rotulo, lambda: aplicar_tempo(self.mapa, self._marca, valor))

    def aplicar_espera(self, linha, valor, rotulo):
        self._pedido("aplicar_espera", linha, valor, rotulo)
        return self._gravar(rotulo, lambda: aplicar_espera(self.mapa, self._marca, valor))

    def _gravar(self, rotulo, gravar):
        resultado = gravar()
        if resultado.ok:
            if self.provisorio is None or self._marca.id != self.provisorio.id:
                self.emissoes.append(rotulo)   # a gravação num comando de verdade avisa a janela (arquivo e histórico); a do provisório NÃO
            if self.ao_aplicar is not None:
                self.ao_aplicar()  # a janela de verdade refaz a tabela e a seleção aqui, e o Qt avisa que a seleção mudou
        return resultado

    def dica(self, texto, segundos=0.0):
        self._pedido("dica", texto, segundos)

    def mostrar_valor(self, texto):
        self._pedido("mostrar_valor", texto)

    def limpar_dica(self):
        self._pedido("limpar_dica")

    def abrir_barra_lateral(self, linha):
        self._pedido("abrir_barra_lateral", linha)

    def editar_celula(self, linha):
        self._pedido("editar_celula", linha)

    def suspender_atalhos(self, suspender):
        self._pedido("suspender_atalhos", suspender)
        self.atalhos_suspensos = suspender

    def ligar_relogio(self, ligar):
        self._pedido("ligar_relogio", ligar)
        self.relogio_ligado = ligar

    # ---- o comando novo (T3b): o mesmo que a janela de verdade faz com o mapa e a seleção (provado com o Qt em tests/gui/test_teclado_inserir_janela.py)
    def _bruto(self) -> int:
        return indice_depois_da_selecao(self.selecionadas, self.ancora, self.atual)

    def posicao_do_novo(self):
        self.leituras.append("posicao_do_novo")
        if self.sem_mapa:
            return None
        return lugar_do_novo(self.mapa, self._bruto())[0] + 1

    def criar_novo(self, tipo):
        self._pedido("criar_novo", tipo)
        if self.provisorio is not None:
            raise RuntimeError("já há um comando novo sendo criado")
        indice, inicio = lugar_do_novo(self.mapa, self._bruto())
        self.antes_do_novo = [self.mapa.commands[linha].id for linha in self.selecionadas if 0 <= linha < len(self.mapa.commands)]
        self.provisorio = criar_provisorio(self.mapa, indice, tipo, programas_conhecidos()[0][1] if tipo == InputType.APP_OPEN else "", inicio)
        self.selecionadas = [indice]
        if "criar_novo" in self.falhar_depois_de:
            raise self.falhar_depois_de["criar_novo"]
        if self.ao_criar is not None:
            self.ao_criar()
        return linha_do_novo(self.mapa, indice)

    def confirmar_novo(self, rotulo):
        self._pedido("confirmar_novo", rotulo)
        if self.provisorio is None:
            raise RuntimeError("não há comando novo para confirmar")
        resultado = confirmar_provisorio(self.mapa, self.provisorio)
        if resultado.ok:
            self.provisorio, self.antes_do_novo = None, []
            self.emissoes.append(rotulo)
            if "confirmar_novo" in self.falhar_depois_de:
                raise self.falhar_depois_de["confirmar_novo"]
            if self.ao_confirmar is not None:
                self.ao_confirmar()
        return resultado

    def remover_novo(self) -> bool:
        """True se havia um provisório pendente para tirar (a remoção foi feita, ou é inútil porque o mapa já o perdeu); False se não havia."""
        self._pedido("remover_novo")
        provisorio, antes = self.provisorio, self.antes_do_novo
        self.provisorio, self.antes_do_novo = None, []
        if provisorio is None:
            return False
        agora = [self.mapa.commands[linha].id for linha in self.selecionadas if 0 <= linha < len(self.mapa.commands)]
        if remover_provisorio(self.mapa, provisorio):
            manter = [i for i in agora if i != provisorio.id] or antes   # reaponta a seleção pelo comando, não pelo número da linha (T3b-9)
            self.selecionadas = [linha for linha, comando in enumerate(self.mapa.commands) if comando.id in manter]
            if self.ao_remover is not None:
                self.ao_remover()
        return True

    def abrir_barra_de_novo(self):
        self._pedido("abrir_barra_de_novo")
        self.barras.append(self._bruto())

    # ---- consulta dos testes
    def nomes(self) -> list[str]:
        return [chamada[0] for chamada in self.chamadas]

    def de(self, nome) -> list[tuple]:
        return [chamada[1:] for chamada in self.chamadas if chamada[0] == nome]

    def esquecer(self) -> None:
        self.chamadas.clear()
        self.leituras.clear()

    def ultima_dica(self, temporaria=None):
        dicas = [c for c in self.chamadas if c[0] == "dica" and (temporaria is None or (c[2] > 0) == temporaria)]
        return dicas[-1][1] if dicas else None


def _nova(mapa=None, selecionadas=(0,)):
    """(ligação, porta, relógio): o controlador de verdade, a porta falsa e o tempo na mão."""
    mapa = mapa if mapa is not None else _mapa()
    porta, relogio = PortaFalsa(mapa, selecionadas), FakeClock(100.0)
    return LigacaoDoTeclado(porta, relogio=relogio.monotonic), porta, relogio


def _apertar(ligacao, tecla, repeticao=False):
    return ligacao.tecla_pressionada(tecla, repeticao)


def _digitar(ligacao, *teclas):
    for tecla in teclas:
        _apertar(ligacao, tecla)


def _foto(porta, ligacao):
    """O que uma tecla pode mudar: as chamadas à porta, o estado do controlador e o mapa."""
    return list(porta.chamadas), ligacao._controlador.estado, [c.to_dict() for c in porta.mapa.commands]


# Cada estado, o comando do mapa de teste em que ele se testa e o caminho do usuário até ele (um número é "passou esse tempo").
ONDE = {"tecla": TECLA, "texto": TEXTO, "programa": PROGRAMA, "botao": BOTAO, "tempo": TECLA, "espera": TEXTO}
CAMINHO = {"tecla": (ENTER,), "texto": (ENTER,), "programa": (ENTER,), "botao": (ENTER,), "tempo": (ENTER, 0.1, ENTER), "espera": (APOSTROFO,)}
ESTADO_DE = {"tecla": Estado.TECLA, "texto": Estado.TEXTO, "programa": Estado.APLICATIVO, "botao": Estado.BOTAO, "tempo": Estado.TEMPO,
             "espera": Estado.ESPERA}


def _levar_ao_estado(ligacao, relogio, estado):
    for passo in CAMINHO[estado]:
        if isinstance(passo, float):
            relogio.advance(passo)
        else:
            _apertar(ligacao, passo)
    assert ligacao._controlador.estado == ESTADO_DE[estado], estado


# ================================================================================================ a construção e a porta
def test_a_porta_falsa_cumpre_a_porta():
    """`Porta` é um Protocol: o que a janela de verdade tem de oferecer. A falsa dos testes e a de verdade cumprem a mesma lista."""
    assert isinstance(PortaFalsa(_mapa()), Porta)


def test_uma_porta_que_falta_um_metodo_nao_cumpre_a_porta():
    class Incompleta(PortaFalsa):
        bip = None
    assert not isinstance(Incompleta(_mapa()), Porta)


def test_uma_ligacao_nova_nao_pede_nada_a_porta_e_nao_esta_editando():
    ligacao, porta, _ = _nova()
    assert ligacao.editando() is False and ligacao.capturando() is False
    assert porta.chamadas == [] and porta.leituras == []


def test_o_relogio_padrao_e_o_monotonico():
    import time
    assert LigacaoDoTeclado(PortaFalsa(_mapa()))._relogio is time.monotonic


def test_capturando_so_no_estado_da_captura_de_tecla():
    """É o que a janela pergunta para traduzir o teclado numérico (só a captura distingue NUM5 de 5)."""
    for estado, esperado in (("tecla", True), ("texto", False), ("programa", False), ("botao", False), ("tempo", False), ("espera", False)):
        ligacao, porta, relogio = _nova(selecionadas=(ONDE[estado],))
        assert ligacao.capturando() is False
        _levar_ao_estado(ligacao, relogio, estado)
        assert ligacao.capturando() is esperado, estado
        assert ligacao.editando() is True, estado


# ================================================================================================ a navegação: só as quatro teclas são da ligação
@pytest.mark.parametrize("tecla", [Tecla("A", "a"), CIMA, BAIXO, Tecla("HOME"), Tecla("TAB"), ESC, Tecla("DELETE"), Tecla("F3"), Tecla("SPACE", " ")],
                         ids=["letra", "cima", "baixo", "home", "tab", "esc", "delete", "f3", "espaco"])
def test_navegando_toda_outra_tecla_segue_para_o_qt_e_a_porta_nem_e_consultada(tecla):
    """Digitar numa tabela cheia não pode custar uma consulta à janela por tecla: só as quatro teclas da ligação a consultam."""
    ligacao, porta, _ = _nova()
    assert _apertar(ligacao, tecla) is False
    assert porta.chamadas == [] and porta.leituras == []


@pytest.mark.parametrize("tecla", [ENTER, SHIFT_ENTER, F2, APOSTROFO], ids=["enter", "shift+enter", "f2", "apostrofo"])
def test_sem_linha_selecionada_as_quatro_teclas_seguem_o_caminho_antigo(tecla):
    """T3-4: com zero linhas a ligação não age e o Enter da tabela de sempre continua valendo."""
    ligacao, porta, _ = _nova(selecionadas=())
    assert _apertar(ligacao, tecla) is False
    assert porta.chamadas == []


@pytest.mark.parametrize("tecla", [ENTER, SHIFT_ENTER, F2, APOSTROFO], ids=["enter", "shift+enter", "f2", "apostrofo"])
def test_com_varias_linhas_selecionadas_as_quatro_teclas_sao_consumidas_com_a_dica(tecla):
    """T3-4: editar o conteúdo de vários comandos de uma vez não tem sentido, e o silêncio seria o pior jeito de dizer isso."""
    ligacao, porta, _ = _nova(selecionadas=(0, 2, 3))
    assert _apertar(ligacao, tecla) is True
    assert porta.nomes() == ["dica"]
    texto, segundos = porta.de("dica")[0]
    assert texto == "Escolha um só comando para editar com o teclado (há 3 selecionados)"
    assert segundos == tl.SEGUNDOS_DA_MENSAGEM > 0
    assert ligacao.editando() is False


def test_com_varias_linhas_selecionadas_a_dica_conta_as_linhas():
    ligacao, porta, _ = _nova(selecionadas=(0, 1))
    _apertar(ligacao, ENTER)
    assert porta.de("dica")[0][0].endswith("(há 2 selecionados)")


def test_linha_que_a_porta_nao_sabe_dizer_nao_e_editada():
    ligacao, porta, _ = _nova()
    porta.linha_atual = lambda: None
    assert _apertar(ligacao, ENTER) is False
    assert porta.chamadas == []


def test_ctrl_e_alt_voltam_inteiros_para_a_janela_em_qualquer_estado_e_nao_tocam_o_controlador():
    """Ctrl+Z desfaz mesmo no meio de uma edição (e isso a descarta); Ctrl+A, Alt+F4, os atalhos do Windows: nada disso é do teclado da tabela."""
    for preparar in (lambda lig: None, lambda lig: _apertar(lig, ENTER)):  # navegando; capturando a tecla
        ligacao, porta, _ = _nova()
        preparar(ligacao)
        estado = ligacao._controlador.estado
        porta.esquecer()
        for tecla in (Tecla("Z", "z", ctrl=True), Tecla("A", ctrl=True), Tecla("F4", alt=True), Tecla("ENTER", ctrl=True), Tecla("ESC", alt=True)):
            assert _apertar(ligacao, tecla) is False
        assert porta.chamadas == [] and porta.leituras == []
        assert ligacao._controlador.estado == estado


# ================================================================================================ fluxo: tecla
def test_o_fluxo_da_tecla_enter_depois_a_tecla_depois_a_mesma_de_novo():
    """O pedido do dono: aperta Enter, aperta a tecla (um bip), aperta a mesma de novo e vale. Tudo no mapa de verdade, na ordem dos pedidos."""
    ligacao, porta, _ = _nova()
    linha = linha_info_de(porta.mapa, TECLA)

    assert _apertar(ligacao, ENTER) is True
    assert porta.chamadas == [("marcar", 0), ("dica", dica_do_estado(Estado.TECLA, linha), 0.0), ("suspender_atalhos", True)]
    assert ligacao.editando() is True and porta.atalhos_suspensos is True

    porta.esquecer()
    assert _apertar(ligacao, Tecla("Q", "q")) is True
    assert porta.chamadas == [("propor_tecla", "Q"), ("bip",), ("dica", dica_do_estado(Estado.TECLA, linha, proposta="Q"), 0.0)]
    assert porta.mapa.commands[TECLA].target == "E", "a proposta ainda não vale nada"

    porta.esquecer()
    assert _apertar(ligacao, Tecla("Q", "q")) is True
    assert porta.chamadas == [
        ("aplicar_alvo", 0, "Q", "Editar tecla"),
        ("desmarcar",),
        ("dica", DICA_NAVEGANDO, 0.0),
        ("dica", "Tecla trocada para Q. Ctrl+Z desfaz.", tl.SEGUNDOS_DA_MENSAGEM),
        ("suspender_atalhos", False),
    ]
    assert porta.mapa.commands[TECLA].target == "Q"
    assert ligacao.editando() is False and porta.atalhos_suspensos is False


def test_outra_tecla_na_captura_troca_a_proposta_e_so_a_igual_confirma():
    ligacao, porta, _ = _nova()
    _digitar(ligacao, ENTER, Tecla("Q"), Tecla("W"))
    assert porta.de("propor_tecla") == [("Q",), ("W",)] and porta.de("bip") == [(), ()]
    assert porta.de("aplicar_alvo") == []
    _digitar(ligacao, Tecla("W"))
    assert porta.de("aplicar_alvo") == [(0, "W", "Editar tecla")]


def test_esc_na_captura_cancela_sem_gravar_e_a_dica_da_navegacao_volta():
    ligacao, porta, _ = _nova()
    _digitar(ligacao, ENTER, Tecla("Q"))
    porta.esquecer()
    assert _apertar(ligacao, ESC) is True
    assert porta.chamadas == [("desmarcar",), ("dica", DICA_NAVEGANDO, 0.0), ("suspender_atalhos", False)]
    assert porta.mapa.commands[TECLA].target == "E"
    assert ligacao.editando() is False


def test_a_tecla_sem_nome_na_captura_so_avisa_e_a_captura_continua():
    ligacao, porta, _ = _nova()
    _digitar(ligacao, ENTER)
    porta.esquecer()
    assert _apertar(ligacao, Tecla("", ";")) is True
    assert porta.chamadas == [("dica", DICA_TECLA_DESCONHECIDA, 0.0)]
    assert ligacao.editando() is True


def test_a_mesma_tecla_de_antes_nao_grava_nada():
    """Propor a tecla que o comando já tem e confirmar não muda o mapa, não faz passo no histórico e não diz que trocou."""
    ligacao, porta, _ = _nova()
    _digitar(ligacao, ENTER, Tecla("E"), Tecla("E"))
    assert porta.de("aplicar_alvo") == []
    assert ligacao.editando() is False
    assert all("trocada" not in (c[1] or "") for c in porta.chamadas if c[0] == "dica")


# ================================================================================================ fluxo: texto
def test_o_fluxo_do_texto_o_editor_abre_enter_confirma():
    ligacao, porta, relogio = _nova(selecionadas=(TEXTO,))
    assert _apertar(ligacao, ENTER) is True
    assert porta.nomes() == ["marcar", "abrir_texto", "dica"]
    assert porta.de("abrir_texto") == [(1, "olá")]
    assert ligacao.editando() is True
    assert porta.nomes().count("suspender_atalhos") == 0, "digitar texto não é gravar tecla: os atalhos seguem valendo"

    porta.editor = "outro texto"  # a pessoa digitou no editor da linha
    relogio.advance(2.0)
    porta.esquecer()
    assert _apertar(ligacao, ENTER) is True
    assert porta.chamadas == [
        ("aplicar_texto", 1, "outro texto", "Editar texto"),
        ("desmarcar",),
        ("dica", DICA_NAVEGANDO, 0.0),
        ("dica", "Texto trocado. Ctrl+Z desfaz.", tl.SEGUNDOS_DA_MENSAGEM),
    ]
    assert porta.mapa.commands[TEXTO].text == "outro texto"
    assert ligacao.editando() is False


def test_as_letras_digitadas_no_editor_de_texto_passam_para_ele_e_ate_repetidas():
    ligacao, porta, _ = _nova(selecionadas=(TEXTO,))
    _digitar(ligacao, ENTER)
    porta.esquecer()
    assert _apertar(ligacao, Tecla("A", "a")) is False
    assert _apertar(ligacao, Tecla("A", "a"), repeticao=True) is False, "segurar uma letra no editor digita a letra repetida"
    assert _apertar(ligacao, Tecla("LEFT")) is False
    assert porta.chamadas == []


def test_texto_vazio_nao_grava_e_a_edicao_continua():
    ligacao, porta, relogio = _nova(selecionadas=(TEXTO,))
    _digitar(ligacao, ENTER)
    porta.editor = ""
    relogio.advance(2.0)
    porta.esquecer()
    assert _apertar(ligacao, ENTER) is True
    assert porta.chamadas == [("dica", DICA_TEXTO_VAZIO, 0.0)]
    assert ligacao.editando() is True


def test_o_mesmo_texto_nao_grava_nada():
    ligacao, porta, relogio = _nova(selecionadas=(TEXTO,))
    _digitar(ligacao, ENTER)  # o editor abre com "olá"
    relogio.advance(2.0)
    _digitar(ligacao, ENTER)
    assert porta.de("aplicar_texto") == []
    assert ligacao.editando() is False


def test_esc_no_editor_de_texto_cancela():
    ligacao, porta, _ = _nova(selecionadas=(TEXTO,))
    _digitar(ligacao, ENTER)
    porta.editor = "meio digitado"
    porta.esquecer()
    assert _apertar(ligacao, ESC) is True
    assert porta.chamadas == [("desmarcar",), ("dica", DICA_NAVEGANDO, 0.0)]
    assert porta.mapa.commands[TEXTO].text == "olá"


def test_o_texto_do_editor_so_e_lido_quando_o_enter_pode_confirmar_no_estado_de_texto():
    ligacao, porta, relogio = _nova(selecionadas=(TEXTO,))
    _digitar(ligacao, ENTER)
    porta.leituras.clear()
    _apertar(ligacao, Tecla("A", "a"))
    _apertar(ligacao, Tecla("B", "b"))
    assert "texto_do_editor" not in porta.leituras, "letra digitada no editor é do editor: a ligação não precisa do texto"
    relogio.advance(2.0)
    _apertar(ligacao, ENTER)
    assert porta.leituras.count("texto_do_editor") == 1
    ligacao2, porta2, _ = _nova()
    _digitar(ligacao2, ENTER)
    porta2.leituras.clear()
    _digitar(ligacao2, Tecla("Q"), Tecla("Q"))
    assert "texto_do_editor" not in porta2.leituras, "fora do estado de texto o editor nem existe"


# ================================================================================================ fluxo: programa
def test_o_fluxo_do_programa_a_janela_abre_e_a_escolha_grava_levando_o_processo_junto():
    ligacao, porta, _ = _nova(selecionadas=(PROGRAMA,))
    assert _apertar(ligacao, ENTER) is True
    assert porta.nomes() == ["marcar", "abrir_aplicativo", "dica"]
    assert porta.de("abrir_aplicativo") == [(2, "notepad.exe")]
    assert ligacao.editando() is True

    porta.esquecer()
    ligacao.aplicativo_resolvido("msedge.exe")
    assert porta.chamadas == [
        ("aplicar_alvo", 2, "msedge.exe", "Editar programa"),
        ("desmarcar",),
        ("dica", DICA_NAVEGANDO, 0.0),
        ("dica", "Programa trocado para msedge.exe. Ctrl+Z desfaz.", tl.SEGUNDOS_DA_MENSAGEM),
    ]
    comando = porta.mapa.commands[PROGRAMA]
    assert (comando.target, comando.wait_process) == ("msedge.exe", "msedge.exe")
    assert ligacao.editando() is False


def test_o_programa_escolhido_por_caminho_aparece_so_com_o_nome_do_arquivo_na_frase():
    ligacao, porta, _ = _nova(selecionadas=(PROGRAMA,))
    _digitar(ligacao, ENTER)
    ligacao.aplicativo_resolvido("C:\\Programas\\Foo\\foo.exe")
    assert porta.ultima_dica(temporaria=True) == "Programa trocado para foo.exe. Ctrl+Z desfaz."
    assert porta.mapa.commands[PROGRAMA].target == "C:\\Programas\\Foo\\foo.exe"


def test_o_aviso_do_processo_esperado_diferente_vai_na_frase_antes_do_ctrl_z():
    ligacao, porta, _ = _nova(selecionadas=(PROGRAMA,))
    porta.mapa.commands[PROGRAMA].wait_process = "chrome.exe"
    _digitar(ligacao, ENTER)
    ligacao.aplicativo_resolvido("msedge.exe")
    frase = porta.ultima_dica(temporaria=True)
    assert frase.startswith("Programa trocado para msedge.exe. A automação continua esperando o processo «chrome.exe»")
    assert frase.endswith(" Ctrl+Z desfaz.")


def test_cancelar_a_janela_do_programa_nao_grava_nada():
    ligacao, porta, _ = _nova(selecionadas=(PROGRAMA,))
    _digitar(ligacao, ENTER)
    porta.esquecer()
    ligacao.aplicativo_resolvido(None)
    assert porta.chamadas == [("desmarcar",), ("dica", DICA_NAVEGANDO, 0.0)]
    assert porta.mapa.commands[PROGRAMA].target == "notepad.exe"
    assert ligacao.editando() is False


def test_o_mesmo_programa_nao_grava_nada():
    ligacao, porta, _ = _nova(selecionadas=(PROGRAMA,))
    _digitar(ligacao, ENTER)
    ligacao.aplicativo_resolvido("notepad.exe")
    assert porta.de("aplicar_alvo") == []


def test_aplicativo_resolvido_fora_do_estado_do_programa_e_ignorado():
    ligacao, porta, _ = _nova()
    ligacao.aplicativo_resolvido("msedge.exe")
    assert porta.chamadas == []
    _digitar(ligacao, ENTER)
    porta.esquecer()
    ligacao.aplicativo_resolvido("msedge.exe")
    assert porta.chamadas == []
    assert porta.mapa.commands[TECLA].target == "E"


def test_as_teclas_com_a_janela_do_programa_aberta_sao_da_janela_dela():
    ligacao, porta, _ = _nova(selecionadas=(PROGRAMA,))
    _digitar(ligacao, ENTER)
    porta.esquecer()
    assert _apertar(ligacao, ENTER) is False
    assert _apertar(ligacao, ESC) is False
    assert porta.chamadas == []
    assert ligacao.editando() is True, "quem fecha a edição é o resultado da janela, não uma tecla da tabela"


# ================================================================================================ fluxo: botão do mouse
def test_o_fluxo_do_botao_setas_trocam_e_enter_grava():
    ligacao, porta, _ = _nova(selecionadas=(BOTAO,))
    assert _apertar(ligacao, ENTER) is True
    assert porta.nomes() == ["marcar", "mostrar_valor", "dica"]
    assert ligacao.editando() is True
    porta.esquecer()
    assert _apertar(ligacao, DIR) is True
    assert porta.nomes() == ["mostrar_valor"]
    assert "right" in porta.de("mostrar_valor")[0][0]
    porta.esquecer()
    assert _apertar(ligacao, ENTER) is True
    assert porta.chamadas == [
        ("aplicar_alvo", 3, "right", "Editar botão"),
        ("desmarcar",),
        ("dica", DICA_NAVEGANDO, 0.0),
        ("dica", "Botão do mouse trocado para direito. Ctrl+Z desfaz.", tl.SEGUNDOS_DA_MENSAGEM),
    ]
    assert porta.mapa.commands[BOTAO].target == "right"


def test_o_botao_se_diz_em_portugues_na_frase_e_o_nome_desconhecido_volta_como_veio():
    assert [te.rotulo_do_botao(b) for b in ("left", "right", "middle", "x1", "x2")] == ["esquerdo", "direito", "do meio", "lateral X1", "lateral X2"]
    assert te.rotulo_do_botao("x9") == "x9"


def test_com_o_botao_aberto_toda_outra_tecla_e_engolida_para_a_tabela_nao_andar():
    ligacao, porta, _ = _nova(selecionadas=(BOTAO,))
    _digitar(ligacao, ENTER)
    porta.esquecer()
    for tecla in (CIMA, BAIXO, Tecla("A", "a"), Tecla("HOME"), Tecla("SPACE", " ")):
        assert _apertar(ligacao, tecla) is True
    assert porta.chamadas == []


# ================================================================================================ fluxo: tempo apertado, a seta segurada e o relógio
def _abrir_o_tempo(ligacao, relogio, porta):
    """Enter, e Enter de novo logo em seguida: o Enter duplo leva da captura ao tempo apertado."""
    _apertar(ligacao, ENTER)
    relogio.advance(0.2)
    _apertar(ligacao, ENTER)
    assert ligacao._controlador.estado == Estado.TEMPO


def test_enter_duplo_vai_da_captura_ao_tempo_fecha_a_captura_solta_os_atalhos_e_liga_o_relogio():
    ligacao, porta, relogio = _nova()
    _apertar(ligacao, ENTER)
    porta.esquecer()
    relogio.advance(0.2)
    assert _apertar(ligacao, ENTER) is True
    assert porta.nomes() == ["fechar_editor", "mostrar_valor", "dica", "suspender_atalhos", "ligar_relogio"]
    assert porta.de("suspender_atalhos") == [(False,)], "saiu da captura: os atalhos voltam"
    assert porta.de("ligar_relogio") == [(True,)]
    assert "0,2 s" in porta.de("mostrar_valor")[0][0]
    assert ligacao.editando() is True and porta.relogio_ligado is True and porta.atalhos_suspensos is False


def test_enter_depois_do_prazo_do_enter_duplo_e_uma_tecla_proposta_e_nao_o_tempo():
    ligacao, porta, relogio = _nova()
    _apertar(ligacao, ENTER)
    relogio.advance(te.JANELA_ENTER_DUPLO + 0.1)
    _apertar(ligacao, ENTER)
    assert ligacao._controlador.estado == Estado.TECLA
    assert porta.de("propor_tecla") == [("ENTER",)]


def test_a_seta_segurada_anda_pelo_relogio_e_a_repeticao_do_sistema_nao_muda_nada():
    """O toque vale na hora de apertar; segurando, o valor sobe pela curva do T2 (3 s bem lentos) lendo o relógio a cada tique de 33 ms, e as
    repetições de tecla do sistema (que variam de máquina para máquina) são consumidas sem efeito."""
    ligacao, porta, relogio = _nova()
    _abrir_o_tempo(ligacao, relogio, porta)
    base = 0.2
    assert _apertar(ligacao, DIR) is True
    instante_do_aperto = relogio.monotonic()
    assert porta.de("mostrar_valor")[-1][0].startswith("Tempo apertado: " + formatar_segundos(valor_apos(base, 1, 0.0, te.TEMPO_MINIMO, te.TETO)))
    while relogio.monotonic() - instante_do_aperto < 3.3:
        relogio.advance(0.033)
        assert _apertar(ligacao, DIR, repeticao=True) is True
        ligacao.tique()
    esperado = valor_apos(base, 1, relogio.monotonic() - instante_do_aperto, te.TEMPO_MINIMO, te.TETO)
    assert esperado > base + 0.3, "depois de 3,3 s a rampa já passou dos 3 s lentos"
    assert porta.de("mostrar_valor")[-1][0] == f"Tempo apertado: {formatar_segundos(esperado)}"
    assert ligacao._controlador.valor == esperado


def test_nos_tres_primeiros_segundos_o_valor_anda_devagar_e_depois_acelera():
    """O pedido do dono: "os 3 primeiros segundos bem lentos". Provado pelo que a ligação leva ao controlador a cada tique."""
    ligacao, porta, relogio = _nova()
    _abrir_o_tempo(ligacao, relogio, porta)
    _apertar(ligacao, DIR)
    inicio = relogio.monotonic()
    vistos = {}
    for segundos in (0.5, 1.0, 2.0, 3.0, 5.0, 8.0):
        relogio.advance(inicio + segundos - relogio.monotonic())
        ligacao.tique()
        vistos[segundos] = ligacao._controlador.valor
        decorrido = relogio.monotonic() - inicio
        assert vistos[segundos] == valor_apos(0.2, 1, decorrido, te.TEMPO_MINIMO, te.TETO), segundos
    assert vistos[3.0] - 0.2 < 0.35, "os 3 primeiros segundos andam menos de 0,35 s no total"
    assert vistos[8.0] - vistos[3.0] > 0.35, "nos 5 segundos seguintes anda mais do que andou nos 3 primeiros"


def test_soltar_a_seta_fixa_o_valor_do_instante_e_enter_grava_como_um_passo_do_historico():
    ligacao, porta, relogio = _nova()
    _abrir_o_tempo(ligacao, relogio, porta)
    _apertar(ligacao, DIR)
    relogio.advance(1.0)
    assert ligacao.tecla_solta("RIGHT") is True
    valor = valor_apos(0.2, 1, 1.0, te.TEMPO_MINIMO, te.TETO)
    assert "Tempo apertado: " + formatar_segundos(valor) in porta.de("mostrar_valor")[-1][0]
    porta.esquecer()
    relogio.advance(5.0)
    ligacao.tique()  # solta: o tempo que passa não muda mais o valor
    assert porta.de("mostrar_valor") == []
    assert _apertar(ligacao, ENTER) is True
    assert porta.chamadas == [
        ("aplicar_tempo", 0, valor, "Editar tempo apertado"),
        ("desmarcar",),
        ("dica", DICA_NAVEGANDO, 0.0),
        ("dica", f"Tempo apertado: {formatar_segundos(valor)}. Ctrl+Z desfaz.", tl.SEGUNDOS_DA_MENSAGEM),
        ("ligar_relogio", False),
    ]
    assert porta.mapa.commands[TECLA].duration == valor
    assert [c.start for c in porta.mapa.commands] == [0.0, 1.0, 2.0, 3.0, 4.0, 5.0], "o tempo apertado não empurra os seguintes (D4)"
    assert porta.relogio_ligado is False


def test_esc_no_tempo_descarta_e_desliga_o_relogio():
    ligacao, porta, relogio = _nova()
    _abrir_o_tempo(ligacao, relogio, porta)
    _apertar(ligacao, DIR)
    porta.esquecer()
    assert _apertar(ligacao, ESC) is True
    assert porta.de("ligar_relogio") == [(False,)] and porta.de("aplicar_tempo") == []
    assert porta.mapa.commands[TECLA].duration == 0.2


def test_o_relogio_so_e_ligado_uma_vez_e_o_tique_sem_seta_nao_faz_nada():
    ligacao, porta, relogio = _nova()
    _abrir_o_tempo(ligacao, relogio, porta)
    porta.esquecer()
    for _ in range(10):
        relogio.advance(0.033)
        ligacao.tique()
    assert porta.chamadas == []


def test_o_tique_fora_dos_estados_de_ajuste_nao_faz_nada():
    ligacao, porta, relogio = _nova()
    ligacao.tique()
    _apertar(ligacao, ENTER)
    porta.esquecer()
    relogio.advance(1.0)
    ligacao.tique()
    assert porta.chamadas == []


def test_soltar_uma_tecla_qualquer_nao_faz_nada():
    ligacao, porta, _ = _nova()
    assert ligacao.tecla_solta("A") is False
    _apertar(ligacao, ENTER)
    porta.esquecer()
    assert ligacao.tecla_solta("Q") is False and porta.chamadas == []


# ================================================================================================ fluxo: espera
def test_o_apostrofo_abre_a_espera_e_enter_grava_empurrando_os_seguintes():
    ligacao, porta, relogio = _nova(selecionadas=(TEXTO,))
    assert _apertar(ligacao, APOSTROFO) is True
    assert porta.nomes() == ["marcar", "mostrar_valor", "dica", "ligar_relogio"]
    assert ligacao._controlador.estado == Estado.ESPERA
    porta.esquecer()
    _apertar(ligacao, DIR)
    relogio.advance(0.5)
    ligacao.tique()
    ligacao.tecla_solta("RIGHT")
    antes = porta.mapa.gap_before(TEXTO)
    valor = valor_apos(antes, 1, 0.5, porta.mapa.min_gap_before(TEXTO), te.TETO)
    assert valor > antes
    porta.esquecer()
    _apertar(ligacao, ENTER)
    assert porta.de("aplicar_espera") == [(TEXTO, valor, "Editar espera")]
    assert porta.ultima_dica(temporaria=True) == f"Espera antes do comando: {formatar_segundos(valor)}. Ctrl+Z desfaz."
    assert porta.mapa.gap_before(TEXTO) == pytest.approx(valor)
    atraso = valor - antes
    assert [c.start for c in porta.mapa.commands] == pytest.approx([0.0] + [c + atraso for c in (1.0, 2.0, 3.0, 4.0, 5.0)], abs=1e-6)


def test_a_espera_do_primeiro_comando_diz_que_e_quando_a_automacao_comeca():
    ligacao, porta, _ = _nova(selecionadas=(TECLA,))
    _apertar(ligacao, APOSTROFO)
    _apertar(ligacao, DIR)
    ligacao.tecla_solta("RIGHT")
    _apertar(ligacao, ENTER)
    assert porta.ultima_dica(temporaria=True) == "Começa em 0,01 s. Ctrl+Z desfaz."
    assert porta.mapa.commands[TECLA].start == pytest.approx(0.01)


def test_do_tempo_para_a_espera_com_o_apostrofo_o_relogio_segue_ligado_sem_religar():
    ligacao, porta, relogio = _nova()
    _abrir_o_tempo(ligacao, relogio, porta)
    porta.esquecer()
    _apertar(ligacao, APOSTROFO)
    assert ligacao._controlador.estado == Estado.ESPERA
    assert porta.de("ligar_relogio") == [], "TEMPO e ESPERA são os dois estados do relógio: ele não é desligado e ligado de novo"
    assert porta.relogio_ligado is True


# ================================================================================================ a repetição do sistema (tecla segurada)
@pytest.mark.parametrize("tecla", [ENTER, SHIFT_ENTER, F2, APOSTROFO], ids=["enter", "shift+enter", "f2", "apostrofo"])
def test_segurar_uma_das_quatro_teclas_da_navegacao_so_age_no_primeiro_aperto(tecla):
    ligacao, porta, _ = _nova()
    assert _apertar(ligacao, tecla) is True
    depois = _foto(porta, ligacao)
    for _ in range(6):
        assert _apertar(ligacao, tecla, repeticao=True) is True
    assert _foto(porta, ligacao) == depois, "segurar Enter não abre a edição nem a reabre"


@pytest.mark.parametrize("tecla", [CIMA, BAIXO, Tecla("PAGEDOWN"), Tecla("A", "a")], ids=["cima", "baixo", "pagedown", "letra"])
def test_segurar_as_demais_teclas_da_navegacao_deixa_as_repeticoes_seguirem_para_o_qt(tecla):
    """Segurar ↓ rola as linhas: a repetição é do Qt."""
    ligacao, porta, _ = _nova()
    assert _apertar(ligacao, tecla) is False
    assert [_apertar(ligacao, tecla, repeticao=True) for _ in range(5)] == [False] * 5
    assert porta.chamadas == []


def test_sem_linha_selecionada_segurar_o_enter_segue_o_caminho_antigo():
    ligacao, porta, _ = _nova(selecionadas=())
    assert _apertar(ligacao, ENTER) is False
    assert [_apertar(ligacao, ENTER, repeticao=True) for _ in range(3)] == [False] * 3


def test_com_varias_linhas_segurar_o_enter_mostra_a_dica_uma_vez_so():
    ligacao, porta, _ = _nova(selecionadas=(0, 1))
    assert _apertar(ligacao, ENTER) is True
    assert [_apertar(ligacao, ENTER, repeticao=True) for _ in range(4)] == [True] * 4
    assert len(porta.de("dica")) == 1


def test_a_repeticao_nunca_chega_ao_controlador():
    """No estado da captura, segurar a tecla proposta NÃO a confirma: a segunda leitura seria a repetição do sistema."""
    ligacao, porta, _ = _nova()
    _digitar(ligacao, ENTER, Tecla("Q"))
    porta.esquecer()
    for _ in range(5):
        assert _apertar(ligacao, Tecla("Q"), repeticao=True) is True
    assert porta.chamadas == [] and porta.mapa.commands[TECLA].target == "E"
    assert ligacao.editando() is True


def test_segurar_a_tecla_que_confirmou_nao_vaza_para_a_busca_por_letra_da_tabela():
    """O aperto que confirma foi consumido; as repetições dele (a pessoa segurou um instante) também, mesmo com a edição já encerrada."""
    ligacao, porta, _ = _nova()
    _digitar(ligacao, ENTER, Tecla("Q"), Tecla("Q"))
    assert ligacao.editando() is False
    depois = _foto(porta, ligacao)
    assert [_apertar(ligacao, Tecla("Q"), repeticao=True) for _ in range(5)] == [True] * 5
    assert _foto(porta, ligacao) == depois


def test_segurar_o_esc_que_cancelou_nao_chega_ao_esc_do_aplicativo():
    """T3-9: o Esc cede ao aplicativo só fora da edição. Sem esta regra, segurar o Esc que cancelou voltaria de página na repetição."""
    ligacao, porta, _ = _nova()
    _digitar(ligacao, ENTER)
    assert _apertar(ligacao, ESC) is True and ligacao.editando() is False
    assert [_apertar(ligacao, ESC, repeticao=True) for _ in range(5)] == [True] * 5
    ligacao.tecla_solta("ESC")
    assert _apertar(ligacao, ESC) is False, "um Esc novo, fora da edição, é do aplicativo como sempre foi"
    assert _apertar(ligacao, ESC, repeticao=True) is False


def test_soltar_a_tecla_encerra_o_consumo_das_repeticoes_dela():
    ligacao, porta, _ = _nova()
    _digitar(ligacao, ENTER, Tecla("Q"))
    assert _apertar(ligacao, Tecla("Q"), repeticao=True) is True
    ligacao.tecla_solta("q")
    assert _apertar(ligacao, Tecla("Q"), repeticao=True) is False


def test_um_aperto_novo_decide_de_novo_mesmo_sem_a_soltura_ter_chegado():
    """A soltura pode se perder (o foco sai da janela com a tecla apertada). Quem decide é sempre o ÚLTIMO aperto da tecla."""
    ligacao, porta, _ = _nova()
    assert _apertar(ligacao, ENTER) is True                      # consumido: a edição abre
    ligacao.descartar()
    porta.selecionadas = []                                       # sem soltura; agora não há linha selecionada
    assert _apertar(ligacao, ENTER) is False                     # o aperto novo segue o caminho antigo...
    assert _apertar(ligacao, ENTER, repeticao=True) is False     # ...e as repetições dele também


def test_teclas_sem_nome_e_sem_texto_dividem_um_lugar_so():
    ligacao, porta, _ = _nova()
    _digitar(ligacao, ENTER)
    assert _apertar(ligacao, Tecla("")) is True, "a captura consome a tecla sem nome (e avisa)"
    assert _apertar(ligacao, Tecla(""), repeticao=True) is True


@pytest.mark.parametrize("estado", ["tecla", "botao", "tempo", "espera"])
@pytest.mark.parametrize("tecla", [ENTER, ESC, DIR, CIMA, Tecla("A", "a")], ids=["enter", "esc", "direita", "cima", "letra"])
def test_nos_estados_de_captura_e_de_ajuste_so_o_primeiro_aperto_age(estado, tecla):
    """Todas as teclas sem Ctrl/Alt são do controlador nestes estados (age ou é engolida); a repetição não muda nada."""
    ligacao, porta, relogio = _nova(selecionadas=(ONDE[estado],))
    _levar_ao_estado(ligacao, relogio, estado)
    relogio.advance(1.0)  # fora do prazo do Enter duplo
    assert _apertar(ligacao, tecla) is True
    depois = _foto(porta, ligacao)
    for _ in range(5):
        assert _apertar(ligacao, tecla, repeticao=True) is True
    assert _foto(porta, ligacao) == depois


@pytest.mark.parametrize("tecla", [ENTER, ESC], ids=["enter", "esc"])
def test_no_editor_de_texto_a_repeticao_de_enter_e_esc_e_consumida(tecla):
    ligacao, porta, relogio = _nova(selecionadas=(TEXTO,))
    _digitar(ligacao, ENTER)
    relogio.advance(1.0)
    assert _apertar(ligacao, tecla) is True and ligacao.editando() is False
    depois = _foto(porta, ligacao)
    assert [_apertar(ligacao, tecla, repeticao=True) for _ in range(5)] == [True] * 5
    assert _foto(porta, ligacao) == depois


def test_a_repeticao_de_ctrl_ou_alt_tambem_volta_inteira_para_a_janela():
    ligacao, porta, _ = _nova()
    _digitar(ligacao, ENTER)
    porta.esquecer()
    assert _apertar(ligacao, Tecla("Z", ctrl=True), repeticao=True) is False
    assert _apertar(ligacao, Tecla("F4", alt=True), repeticao=True) is False
    assert porta.chamadas == []


# ================================================================================================ descartar
@pytest.mark.parametrize("quem", ["selecao_mudou", "perdeu_foco", "descartar"])
@pytest.mark.parametrize("estado", sorted(ONDE))
def test_cada_caminho_que_descarta_acaba_com_a_edicao_sem_gravar_nada_e_sem_deixar_interruptor_ligado(estado, quem):
    """T3-8: a seleção muda, o foco sai, a janela é desativada, o mapa muda por baixo (desfazer): a edição já não vale. Em TODOS os estados."""
    ligacao, porta, relogio = _nova(selecionadas=(ONDE[estado],))
    mapa_antes = [c.to_dict() for c in porta.mapa.commands]
    _levar_ao_estado(ligacao, relogio, estado)
    assert ligacao.editando() is True
    porta.esquecer()
    getattr(ligacao, quem)()
    assert ligacao.editando() is False
    assert ligacao._controlador.estado == Estado.NAVEGANDO
    assert "desmarcar" in porta.nomes(), "a marca sai da linha"
    assert not any(nome.startswith("aplicar_") for nome in porta.nomes())
    assert [c.to_dict() for c in porta.mapa.commands] == mapa_antes
    assert porta.atalhos_suspensos is False and porta.relogio_ligado is False
    if estado == "tecla":
        assert porta.de("suspender_atalhos") == [(False,)], "descartar a captura devolve os atalhos de automação"
    if estado in ("tempo", "espera"):
        assert porta.de("ligar_relogio") == [(False,)], "descartar o ajuste desliga o relógio"
    if quem == "perdeu_foco":
        assert porta.nomes()[-1] == "limpar_dica", "sem foco a barra de status não fica com a dica da tabela"
    else:
        assert ("dica", DICA_NAVEGANDO, 0.0) in porta.chamadas


@pytest.mark.parametrize("quem", ["selecao_mudou", "perdeu_foco", "descartar"])
def test_descartar_sem_edicao_nao_toca_a_porta_exceto_limpar_a_dica_ao_perder_o_foco(quem):
    ligacao, porta, _ = _nova()
    getattr(ligacao, quem)()
    assert porta.nomes() == (["limpar_dica"] if quem == "perdeu_foco" else [])


def test_a_edicao_descartada_nao_deixa_o_controlador_com_a_linha_marcada():
    ligacao, porta, _ = _nova()
    _digitar(ligacao, ENTER)
    ligacao.descartar()
    assert ligacao._controlador.linha is None


def test_depois_de_descartar_uma_edicao_nova_comeca_do_zero():
    ligacao, porta, _ = _nova()
    _digitar(ligacao, ENTER, Tecla("Q"))
    ligacao.descartar()
    porta.esquecer()
    _digitar(ligacao, ENTER)
    assert porta.nomes() == ["marcar", "dica", "suspender_atalhos"]
    assert porta.de("suspender_atalhos") == [(True,)], "a captura nova suspende os atalhos de novo"
    _digitar(ligacao, Tecla("Q"))
    assert porta.de("aplicar_alvo") == [], "a proposta Q da edição descartada não vale na nova"


def test_ganhar_o_foco_mostra_a_dica_da_navegacao_so_se_nao_ha_edicao():
    ligacao, porta, _ = _nova()
    ligacao.ganhou_foco()
    assert porta.chamadas == [("dica", DICA_NAVEGANDO, 0.0)]
    _digitar(ligacao, ENTER)
    porta.esquecer()
    ligacao.ganhou_foco()
    assert porta.chamadas == [], "voltar o foco para a tabela no meio de uma edição não apaga a dica dela"


def test_descartar_no_meio_dos_efeitos_interrompe_o_resto_e_nao_deixa_editor_sobrando():
    """Um evento do Qt causado pelo próprio efeito `marcar` descarta a edição: o `abrir_texto` que viria depois NÃO pode abrir um editor para uma
    edição que já não existe (ficaria um campo de texto órfão na tabela)."""
    ligacao, porta, _ = _nova(selecionadas=(TEXTO,))
    porta.ao_marcar = ligacao.selecao_mudou
    assert _apertar(ligacao, ENTER) is True
    assert ligacao.editando() is False
    assert porta.nomes() == ["marcar", "desmarcar", "dica"]
    assert porta.atalhos_suspensos is False and porta.relogio_ligado is False


def test_descartar_no_meio_dos_efeitos_da_captura_nao_deixa_os_atalhos_suspensos():
    ligacao, porta, _ = _nova()
    porta.ao_marcar = ligacao.selecao_mudou
    assert _apertar(ligacao, ENTER) is True
    assert ligacao.editando() is False
    assert porta.de("suspender_atalhos") == [] and porta.atalhos_suspensos is False


# ================================================================================================ suspensão e relógio: quem manda é o estado
def test_os_atalhos_so_ficam_suspensos_no_estado_da_captura_de_tecla():
    """T3-7: a ligação suspende ao ENTRAR no estado TECLA e retoma ao SAIR dele por qualquer caminho. Em nenhum outro estado."""
    for estado in ("texto", "programa", "botao", "espera", "tempo"):
        ligacao, porta, relogio = _nova(selecionadas=(ONDE[estado],))
        _levar_ao_estado(ligacao, relogio, estado)
        suspensoes = porta.de("suspender_atalhos")
        assert porta.atalhos_suspensos is False, estado
        if estado == "tempo":  # passa pela captura (Enter duplo) e a solta
            assert suspensoes == [(True,), (False,)], estado
        else:
            assert suspensoes == [], f"no estado {estado} apertar uma tecla de automação deve disparar a automação"


def test_so_um_pedido_de_suspender_por_captura_e_um_so_de_retomar():
    ligacao, porta, _ = _nova()
    _digitar(ligacao, ENTER, Tecla("Q"), Tecla("W"), Tecla("Z"), Tecla("Z"))
    assert porta.de("suspender_atalhos") == [(True,), (False,)]


def test_a_confirmacao_a_saida_pelo_enter_duplo_e_o_descarte_retomam_igual():
    caminhos = {
        "confirmar": lambda lig, rel: _digitar(lig, Tecla("Q"), Tecla("Q")),
        "esc": lambda lig, rel: _digitar(lig, ESC),
        "enter-duplo": lambda lig, rel: (rel.advance(0.1), _digitar(lig, ENTER)),
        "descartar": lambda lig, rel: lig.descartar(),
        "selecao": lambda lig, rel: lig.selecao_mudou(),
        "foco": lambda lig, rel: lig.perdeu_foco(),
    }
    for nome, sair in caminhos.items():
        ligacao, porta, relogio = _nova()
        _apertar(ligacao, ENTER)
        assert porta.atalhos_suspensos is True, nome
        sair(ligacao, relogio)
        assert porta.de("suspender_atalhos") == [(True,), (False,)], nome
        assert porta.atalhos_suspensos is False, nome


# ================================================================================================ erro dentro de um efeito (T3-13)
# (o método da porta que falha, o comando selecionado, as teclas que levam ao ponto certo, a tecla que dispara o efeito)
CENARIOS_DE_ERRO = [
    ("marcar", TECLA, (), ENTER),
    ("dica", TECLA, (), ENTER),
    ("abrir_texto", TEXTO, (), ENTER),
    ("abrir_aplicativo", PROGRAMA, (), ENTER),
    ("mostrar_valor", BOTAO, (), ENTER),
    ("propor_tecla", TECLA, (ENTER,), Tecla("Q")),
    ("bip", TECLA, (ENTER,), Tecla("Q")),
    ("aplicar_alvo", TECLA, (ENTER, Tecla("Q")), Tecla("Q")),
    ("desmarcar", TECLA, (ENTER,), ESC),
    ("suspender_atalhos", TECLA, (), ENTER),
]


@pytest.mark.parametrize("metodo, linha, antes, tecla", CENARIOS_DE_ERRO, ids=[c[0] for c in CENARIOS_DE_ERRO])
def test_erro_num_efeito_descarta_a_edicao_avisa_e_consome_a_tecla(metodo, linha, antes, tecla, runtime_log):
    """T3-13: uma exceção num filtro de eventos não pode deixar a tabela presa num estado de edição nem escapar para o Qt."""
    ligacao, porta, _ = _nova(selecionadas=(linha,))
    _digitar(ligacao, *antes)
    mapa_antes = [c.to_dict() for c in porta.mapa.commands]
    porta.falhar_em[metodo] = RuntimeError(f"falhou {metodo} de propósito")
    assert _apertar(ligacao, tecla) is True
    assert ligacao.editando() is False
    assert ligacao._controlador.estado == Estado.NAVEGANDO
    assert [c.to_dict() for c in porta.mapa.commands] == mapa_antes, "nada foi gravado"
    assert porta.ultima_dica() == MENSAGEM_DO_ERRO
    assert any(f"falhou {metodo} de propósito" in linha for linha in runtime_log), "o erro vai para o log do Studio"
    assert porta.relogio_ligado is False
    if metodo != "suspender_atalhos":
        assert porta.atalhos_suspensos is False, "mesmo com erro, os atalhos de automação voltam"


def test_erro_na_gravacao_nada_foi_gravado_e_o_dono_e_avisado(runtime_log):
    ligacao, porta, _ = _nova()
    _digitar(ligacao, ENTER, Tecla("Q"))
    porta.falhar_em["aplicar_alvo"] = RuntimeError("o modelo recusou")
    antes = porta.mapa.commands[TECLA].to_dict()
    assert _apertar(ligacao, Tecla("Q")) is True
    assert porta.mapa.commands[TECLA].to_dict() == antes
    assert porta.ultima_dica(temporaria=True) == MENSAGEM_DO_ERRO
    assert ligacao.editando() is False
    assert porta.de("suspender_atalhos")[-1] == (False,), "mesmo com erro, os atalhos de automação voltam"
    assert "desmarcar" in porta.nomes()
    assert any("o modelo recusou" in linha for linha in runtime_log)


def test_erro_depois_de_gravar_diz_que_a_mudanca_foi_gravada(runtime_log):
    """O T3-13 não pode mentir: se a gravação deu certo e foi a tela que falhou depois, "nada foi gravado" seria falso."""
    ligacao, porta, _ = _nova()
    _digitar(ligacao, ENTER, Tecla("Q"))
    porta.falhar_em["desmarcar"] = RuntimeError("a marca travou")
    assert _apertar(ligacao, Tecla("Q")) is True
    assert porta.mapa.commands[TECLA].target == "Q"
    assert porta.ultima_dica(temporaria=True) == tl.MENSAGEM_DO_ERRO_GRAVADO
    assert ligacao.editando() is False and porta.atalhos_suspensos is False


def test_erro_no_tempo_desliga_o_relogio_mesmo_assim(runtime_log):
    ligacao, porta, relogio = _nova()
    _abrir_o_tempo(ligacao, relogio, porta)
    _apertar(ligacao, DIR)
    porta.falhar_em["aplicar_tempo"] = RuntimeError("falhou")
    assert _apertar(ligacao, ENTER) is True
    assert porta.de("ligar_relogio")[-1] == (False,) and porta.relogio_ligado is False
    assert ligacao.editando() is False


def test_erro_no_tique_descarta_a_edicao_e_avisa(runtime_log):
    ligacao, porta, relogio = _nova()
    _abrir_o_tempo(ligacao, relogio, porta)
    _apertar(ligacao, DIR)
    relogio.advance(0.5)
    porta.falhar_em["mostrar_valor"] = RuntimeError("barra de status quebrou")
    ligacao.tique()  # não pode levantar: o tique vem de um QTimer
    assert ligacao.editando() is False and porta.relogio_ligado is False
    assert porta.ultima_dica(temporaria=True) == MENSAGEM_DO_ERRO


def test_erro_ao_confirmar_pela_janela_do_programa_tambem_e_tratado(runtime_log):
    ligacao, porta, _ = _nova(selecionadas=(PROGRAMA,))
    _digitar(ligacao, ENTER)
    porta.falhar_em["aplicar_alvo"] = RuntimeError("falhou")
    ligacao.aplicativo_resolvido("msedge.exe")  # não pode levantar: vem de um sinal do Qt
    assert ligacao.editando() is False and porta.ultima_dica(temporaria=True) == MENSAGEM_DO_ERRO
    assert porta.mapa.commands[PROGRAMA].target == "notepad.exe"


def test_se_ate_a_limpeza_falhar_a_excecao_nao_escapa(runtime_log):
    """O `desmarcar` da limpeza também levantar: não pode haver exceção saindo da ligação para o filtro do Qt."""
    ligacao, porta, _ = _nova()
    porta.falhar_em["marcar"] = RuntimeError("primeira")
    porta.falhar_em["desmarcar"] = RuntimeError("segunda")
    porta.falhar_em["dica"] = RuntimeError("terceira")
    assert _apertar(ligacao, ENTER) is True
    assert ligacao.editando() is False
    for palavra in ("primeira", "segunda", "terceira"):
        assert any(palavra in linha for linha in runtime_log), palavra


def test_se_nao_da_para_suspender_os_atalhos_a_captura_nao_fica_aberta(runtime_log):
    """Capturar uma tecla com os atalhos de automação ligados poderia disparar uma automação: sem a suspensão, a edição não começa."""
    ligacao, porta, _ = _nova()
    porta.falhar_em["suspender_atalhos"] = RuntimeError("sem gerenciador")
    assert _apertar(ligacao, ENTER) is True
    assert ligacao.editando() is False
    assert porta.ultima_dica(temporaria=True) == MENSAGEM_DO_ERRO
    assert any("sem gerenciador" in linha for linha in runtime_log)


def test_depois_de_um_erro_a_ligacao_segue_funcionando(runtime_log):
    ligacao, porta, _ = _nova()
    porta.falhar_em["marcar"] = RuntimeError("uma vez só")
    _apertar(ligacao, ENTER)
    del porta.falhar_em["marcar"]
    porta.esquecer()
    _digitar(ligacao, ENTER, Tecla("Q"), Tecla("Q"))
    assert porta.mapa.commands[TECLA].target == "Q"


def test_o_erro_diz_o_que_aconteceu_no_log_com_o_tipo_da_excecao(runtime_log):
    ligacao, porta, _ = _nova()
    porta.falhar_em["marcar"] = KeyError("sem a chave")
    _apertar(ligacao, ENTER)
    assert any(linha.startswith("TECLADO_EDICAO ") and "KeyError" in linha and "sem a chave" in linha for linha in runtime_log)


def test_se_o_relogio_nao_liga_na_passagem_da_captura_ao_tempo_cada_interruptor_e_acertado_uma_vez_so(runtime_log):
    """Da captura ao tempo os DOIS interruptores mudam no mesmo passo: os atalhos voltam (sai da captura) e o relógio liga (entra no tempo). Se
    o relógio falha, a suspensão já foi desfeita: a limpeza do erro não pode pedir `suspender_atalhos(False)` de novo, e tem de desligar o relógio,
    que pode ter ficado meio ligado. Quem guarda o "último estado acertado" ANTES de chamar a porta é quem garante as duas coisas."""
    ligacao, porta, relogio = _nova()
    _apertar(ligacao, ENTER)
    relogio.advance(0.2)
    porta.falhar_em["ligar_relogio"] = RuntimeError("o QTimer não ligou")
    assert _apertar(ligacao, ENTER) is True
    assert ligacao.editando() is False
    assert porta.de("suspender_atalhos") == [(True,), (False,)], "cada pedido de suspensão feito uma vez só, sem repetir na limpeza"
    assert porta.de("ligar_relogio") == [(True,), (False,)], "o relógio que falhou ao ligar é desligado na limpeza do erro"
    assert porta.atalhos_suspensos is False
    assert porta.ultima_dica(temporaria=True) == MENSAGEM_DO_ERRO
    assert any("o QTimer não ligou" in linha for linha in runtime_log)
    assert any("falha ao acertar o relógio" in linha for linha in runtime_log), "o relógio que também falhou ao desligar vai para o log, sem escapar"


def test_o_aviso_de_erro_nao_herda_a_gravacao_de_uma_edicao_anterior(runtime_log):
    """"A mudança foi gravada" só vale para a edição em curso: depois de uma edição que gravou, o erro de uma edição seguinte, sem gravação
    nenhuma, tem de dizer "nada foi gravado" (T3-13). Dizer o contrário faria o dono procurar uma mudança que não existe."""
    ligacao, porta, _ = _nova()
    _digitar(ligacao, ENTER, Tecla("Q"), Tecla("Q"))
    assert porta.mapa.commands[TECLA].target == "Q", "a primeira edição gravou"
    assert porta.ultima_dica(temporaria=True) == "Tecla trocada para Q. Ctrl+Z desfaz."
    porta.esquecer()
    antes = [c.to_dict() for c in porta.mapa.commands]
    porta.falhar_em["marcar"] = RuntimeError("segunda edição")
    assert _apertar(ligacao, ENTER) is True
    assert [c.to_dict() for c in porta.mapa.commands] == antes, "a segunda edição não gravou nada"
    assert porta.ultima_dica(temporaria=True) == MENSAGEM_DO_ERRO
    assert tl.MENSAGEM_DO_ERRO_GRAVADO not in [c[1] for c in porta.chamadas if c[0] == "dica"]


# ================================================================================================ cada efeito do controlador tem tratamento
EFEITOS = ["Marcar", "Desmarcar", "Cancelar", "FecharEditor", "IniciarCaptura", "ProporTecla", "Bip", "AbrirTexto", "AbrirAplicativo", "AplicarAlvo",
           "AplicarTexto", "AplicarTempo", "AplicarEspera", "Dica", "MostrarValor", "AbrirBarraLateral", "EditarCelula"]


def test_sao_exatamente_17_os_efeitos_do_controlador():
    """Se um efeito novo nascer no controlador, este teste falha e obriga a ligação a tratá-lo."""
    achados = sorted(nome for nome, objeto in vars(te).items()
                     if isinstance(objeto, type) and objeto.__module__ == te.__name__
                     and nome not in ("Estado", "Tecla", "LinhaInfo", "Resposta", "EdicaoPorTeclado"))
    assert achados == sorted(EFEITOS)
    assert sorted(cls.__name__ for cls in tl.EFEITOS_TRATADOS) == sorted(EFEITOS), "a ligação declara tratar exatamente os 17"


class ControladorDeMentira:
    """Entrega à ligação o efeito que o teste quiser, para provar o tratamento de CADA classe sem montar o fluxo que a produz."""

    def __init__(self, efeito, estado=Estado.NAVEGANDO):
        self.efeito, self.estado, self.linha = efeito, estado, None

    def pressionar(self, tecla, agora, linha=None, texto=None):
        return Resposta(True, (self.efeito,))

    def soltar(self, nome, agora):
        return Resposta(False, ())

    def tique(self, agora):
        return Resposta(False, ())

    def conteudo_resolvido(self, valor):
        return Resposta(False, ())

    def descartar(self):
        return Resposta(False, ())


def _com_mentira(efeito, estado=Estado.NAVEGANDO, linha=0):
    porta = PortaFalsa(_mapa(), selecionadas=(linha,))
    ligacao = LigacaoDoTeclado(porta, relogio=FakeClock(0.0).monotonic, controlador=ControladorDeMentira(efeito, estado))
    return ligacao, porta


# efeito -> o que a porta recebe, na ordem
TRATAMENTO = {
    "Marcar": (te.Marcar(2), [("marcar", 2)]),
    "Desmarcar": (te.Desmarcar(), [("desmarcar",), ("dica", DICA_NAVEGANDO, 0.0)]),
    "Cancelar": (te.Cancelar(), [("desmarcar",), ("dica", DICA_NAVEGANDO, 0.0)]),
    "FecharEditor": (te.FecharEditor(), [("fechar_editor",)]),
    "IniciarCaptura": (te.IniciarCaptura(0, "E"), []),  # a captura não tem campo: é a tabela que recebe a tecla (T3-5)
    "ProporTecla": (te.ProporTecla("Q"), [("propor_tecla", "Q")]),
    "Bip": (te.Bip(), [("bip",)]),
    "AbrirTexto": (te.AbrirTexto(1, "olá"), [("abrir_texto", 1, "olá")]),
    "AbrirAplicativo": (te.AbrirAplicativo(2, "notepad.exe"), [("abrir_aplicativo", 2, "notepad.exe")]),
    "Dica": (te.Dica("uma dica"), [("dica", "uma dica", 0.0)]),
    "MostrarValor": (te.MostrarValor("0,5 s"), [("mostrar_valor", "0,5 s")]),
    "AbrirBarraLateral": (te.AbrirBarraLateral(3), [("abrir_barra_lateral", 3)]),
    "EditarCelula": (te.EditarCelula(3), [("editar_celula", 3)]),
}


@pytest.mark.parametrize("nome", sorted(TRATAMENTO))
def test_cada_efeito_vira_o_pedido_certo_a_porta(nome):
    efeito, esperado = TRATAMENTO[nome]
    ligacao, porta = _com_mentira(efeito)
    assert ligacao.tecla_pressionada(ENTER) is True
    assert porta.chamadas == esperado


APLICAR = [
    ("AplicarAlvo", te.AplicarAlvo(TECLA, "Q"), Estado.TECLA, ("aplicar_alvo", 0, "Q", "Editar tecla")),
    ("AplicarAlvo", te.AplicarAlvo(BOTAO, "right"), Estado.BOTAO, ("aplicar_alvo", 3, "right", "Editar botão")),
    ("AplicarAlvo", te.AplicarAlvo(PROGRAMA, "msedge.exe"), Estado.APLICATIVO, ("aplicar_alvo", 2, "msedge.exe", "Editar programa")),
    ("AplicarTexto", te.AplicarTexto(TEXTO, "novo"), Estado.TEXTO, ("aplicar_texto", 1, "novo", "Editar texto")),
    ("AplicarTempo", te.AplicarTempo(TECLA, 0.5), Estado.TEMPO, ("aplicar_tempo", 0, 0.5, "Editar tempo apertado")),
    ("AplicarEspera", te.AplicarEspera(TEXTO, 0.9), Estado.ESPERA, ("aplicar_espera", 1, 0.9, "Editar espera")),
]


@pytest.mark.parametrize("nome, efeito, estado, chamada", APLICAR, ids=[f"{a[0]}-{a[2].value}" for a in APLICAR])
def test_os_efeitos_de_gravar_chamam_a_porta_com_o_rotulo_do_historico_do_estado_de_onde_vieram(nome, efeito, estado, chamada):
    """Tecla, botão e programa são o mesmo efeito (`AplicarAlvo`) com três rótulos de histórico: quem distingue é o estado em que a edição estava (T3-14)."""
    ligacao, porta = _com_mentira(efeito, estado, linha=efeito.linha)
    porta.marcar(efeito.linha)
    porta.esquecer()
    assert ligacao.tecla_pressionada(ENTER) is True
    assert porta.chamadas[0] == chamada


def test_os_17_efeitos_estao_cobertos_pelos_testes_acima():
    assert sorted(set(TRATAMENTO) | {a[0] for a in APLICAR}) == sorted(EFEITOS)
    assert len(TRATAMENTO) == 13 and len({a[0] for a in APLICAR}) == 4


def test_efeito_que_a_ligacao_nao_conhece_e_um_erro_tratado_como_qualquer_outro(runtime_log):
    class EfeitoNovo:
        pass
    ligacao, porta = _com_mentira(EfeitoNovo())
    assert ligacao.tecla_pressionada(ENTER) is True
    assert porta.ultima_dica() == MENSAGEM_DO_ERRO
    assert any("EfeitoNovo" in linha for linha in runtime_log)


@pytest.mark.parametrize("estado", [Estado.NAVEGANDO, Estado.TEXTO, Estado.TEMPO, Estado.ESPERA], ids=["navegando", "texto", "tempo", "espera"])
def test_gravar_alvo_num_estado_que_nao_grava_alvo_e_um_erro_com_a_frase_certa_no_log(estado, runtime_log):
    """O estado de onde a edição veio é quem dá o rótulo do passo do histórico (T3-14): só a captura, o botão e o programa gravam um alvo. Um
    `AplicarAlvo` vindo de outro estado não grava com um rótulo qualquer (desfazer teria o nome errado): é um erro, e o log tem de dizer
    exatamente isso, não um `KeyError` de dicionário que não diria nada a quem lê o log."""
    ligacao, porta = _com_mentira(te.AplicarAlvo(TECLA, "G"), estado)
    assert ligacao.tecla_pressionada(ENTER) is True
    assert "aplicar_alvo" not in porta.nomes(), "nada é gravado com um rótulo que não existe"
    assert porta.mapa.commands[TECLA].target == "E"
    assert porta.ultima_dica(temporaria=True) == MENSAGEM_DO_ERRO
    linhas = [linha for linha in runtime_log if linha.startswith("TECLADO_EDICAO erro=")]
    assert len(linhas) == 1, linhas
    assert "RuntimeError" in linhas[0] and f"AplicarAlvo vindo do estado {estado.value}" in linhas[0], linhas[0]


def test_a_ordem_dos_efeitos_e_a_que_o_controlador_mandou():
    """Os efeitos do Enter duplo vêm na ordem fechar, valor, dica: a ligação não os reordena."""
    ligacao, porta, relogio = _nova()
    _apertar(ligacao, ENTER)
    porta.esquecer()
    relogio.advance(0.1)
    _apertar(ligacao, ENTER)
    nomes = porta.nomes()
    assert nomes.index("fechar_editor") < nomes.index("mostrar_valor") < nomes.index("dica")


# ================================================================================================ o resultado da gravação: sucesso, aviso e recusa
def test_gravacao_recusada_mostra_a_mensagem_da_recusa_sem_o_ctrl_z_e_termina_a_edicao():
    ligacao, porta, _ = _nova()
    _digitar(ligacao, ENTER, Tecla("Q"))
    porta.mapa.commands[TECLA].id = "outro"  # a lista mudou por outro caminho durante a edição
    antes = [c.to_dict() for c in porta.mapa.commands]
    porta.esquecer()
    assert _apertar(ligacao, Tecla("Q")) is True
    assert porta.ultima_dica(temporaria=True) == MENSAGEM_MUDOU
    assert "Ctrl+Z" not in porta.ultima_dica(temporaria=True)
    assert [c.to_dict() for c in porta.mapa.commands] == antes
    assert ligacao.editando() is False
    assert porta.de("suspender_atalhos") == [(False,)]
    assert porta.nomes().index("desmarcar") < len(porta.nomes()), "a marca sai mesmo com a gravação recusada"


def test_gravacao_recusada_sem_mensagem_ainda_diz_que_nada_foi_gravado():
    ligacao, porta, _ = _nova()
    _digitar(ligacao, ENTER, Tecla("Q"))
    porta.aplicar_alvo = lambda linha, valor, rotulo: tl.Resultado(False)
    _apertar(ligacao, Tecla("Q"))
    assert porta.ultima_dica(temporaria=True) == "Nada foi gravado."


def test_a_mensagem_dura_o_mesmo_tempo_em_todas_as_gravacoes():
    assert tl.SEGUNDOS_DA_MENSAGEM == 6.0


# ================================================================================================ reentrância: o Qt chama a ligação de volta
def test_o_refresh_da_tabela_depois_de_gravar_pode_chamar_a_ligacao_de_volta_sem_estragar_nada():
    """Gravar faz a janela refazer a tabela e a seleção; isso dispara `selecao_mudou` DENTRO do efeito de gravar. A janela guarda contra isso,
    mas se escapar, a ligação tem de aguentar: a edição já terminou no controlador, então é um descarte sem nada a descartar."""
    ligacao, porta, _ = _nova()
    porta.ao_aplicar = ligacao.selecao_mudou
    _digitar(ligacao, ENTER, Tecla("Q"), Tecla("Q"))
    assert porta.mapa.commands[TECLA].target == "Q"
    assert ligacao.editando() is False
    assert porta.ultima_dica(temporaria=True) == "Tecla trocada para Q. Ctrl+Z desfaz."
    assert porta.de("suspender_atalhos") == [(True,), (False,)]


# ================================================================================================ os três mapas reais
NOMES_DOS_MAPAS = ["Click genshin", "Exemplo — Primeira automação", "Flins combo"]
IDS_DOS_MAPAS = ["click-genshin", "exemplo", "flins-combo"]


def _editar_pelo_teclado(ligacao, porta, relogio, mapa, indice):
    """Edita o conteúdo do comando `indice` pelo caminho do usuário (o que o pedido descreve, tipo por tipo) e devolve o que o mapa deve ter depois."""
    comando = mapa.commands[indice]
    if comando.type == K:
        nova = "Z" if comando.target.upper() != "Z" else "Y"
        _digitar(ligacao, ENTER, Tecla(nova), Tecla(nova))
        return {"target": nova}
    if comando.type == B:
        sentido, esperado = (DIR, "right") if comando.target != "right" else (ESQ, "left")
        _digitar(ligacao, ENTER, sentido, ENTER)
        return {"target": esperado}
    if comando.type == T:
        _apertar(ligacao, ENTER)
        porta.editor = comando.text + " (editado pelo teclado)"
        relogio.advance(1.0)
        _apertar(ligacao, ENTER)
        return {"text": porta.editor}
    assert comando.type == A, comando.type
    _apertar(ligacao, ENTER)
    ligacao.aplicativo_resolvido("msedge.exe")
    return {"target": "msedge.exe"}


@pytest.mark.parametrize("nome", NOMES_DOS_MAPAS, ids=IDS_DOS_MAPAS)
def test_nos_mapas_reais_a_edicao_de_cada_tipo_de_conteudo_pelo_teclado_funciona_e_o_mapa_continua_valido(legacy_maps, nome):
    """Os 3 mapas reais juntos têm os quatro tipos com conteúdo: tecla e botão (Click genshin), programa e texto (Exemplo), tecla e movimento (Flins)."""
    mapa = map_from_json(legacy_maps[nome])
    tipos = [t for t in (K, B, T, A) if any(c.type == t for c in mapa.commands)]
    assert tipos, nome
    for tipo in tipos:
        indice = next(i for i, c in enumerate(mapa.commands) if c.type == tipo)
        ligacao, porta, relogio = _nova(mapa=mapa, selecionadas=(indice,))
        esperado = _editar_pelo_teclado(ligacao, porta, relogio, mapa, indice)
        for campo, valor in esperado.items():
            assert getattr(mapa.commands[indice], campo) == valor, (nome, tipo, campo)
        assert ligacao.editando() is False
        assert mapa.validate() == [], (nome, tipo)
        assert porta.ultima_dica(temporaria=True).endswith("Ctrl+Z desfaz."), (nome, tipo)


def test_os_tres_mapas_reais_juntos_cobrem_os_quatro_tipos_com_conteudo(legacy_maps):
    tipos = {c.type for nome in NOMES_DOS_MAPAS for c in map_from_json(legacy_maps[nome]).commands}
    assert {K, B, T, A} <= tipos


@pytest.mark.parametrize("nome", NOMES_DOS_MAPAS, ids=IDS_DOS_MAPAS)
def test_nos_mapas_reais_a_espera_do_comando_do_meio_empurra_os_seguintes_e_o_mapa_continua_valido(legacy_maps, nome):
    mapa = map_from_json(legacy_maps[nome])
    indice = len(mapa.commands) // 2
    ligacao, porta, relogio = _nova(mapa=mapa, selecionadas=(indice,))
    antes = [c.start for c in mapa.commands]
    atual = mapa.gap_before(indice)
    valor = valor_apos(atual, 1, 0.0, mapa.min_gap_before(indice), te.TETO)  # o toque, que o controlador leva ao milissegundo
    _apertar(ligacao, APOSTROFO)
    _apertar(ligacao, DIR)
    ligacao.tecla_solta("RIGHT")
    _apertar(ligacao, ENTER)
    assert mapa.gap_before(indice) == pytest.approx(valor, abs=1e-6)
    depois, atraso = [c.start for c in mapa.commands], valor - atual
    assert depois[:indice] == antes[:indice], "os anteriores não se mexem"
    assert depois[indice:] == pytest.approx([x + atraso for x in antes[indice:]], abs=1e-6)
    assert mapa.validate() == []


@pytest.mark.parametrize("nome", ["Click genshin", "Flins combo"], ids=["click-genshin", "flins-combo"])  # o Exemplo só tem programa e texto
def test_nos_mapas_reais_o_tempo_apertado_do_primeiro_comando_de_tecla_ou_botao_funciona(legacy_maps, nome):
    mapa = map_from_json(legacy_maps[nome])
    indice = next(i for i, c in enumerate(mapa.commands) if c.type in (K, B) and c.action == ActionType.PRESS_AND_RELEASE)
    ligacao, porta, relogio = _nova(mapa=mapa, selecionadas=(indice,))
    antes, duracao = [c.start for c in mapa.commands], mapa.commands[indice].duration
    _apertar(ligacao, ENTER)
    relogio.advance(0.2)
    _apertar(ligacao, ENTER)  # Enter, Enter
    _apertar(ligacao, DIR)
    ligacao.tecla_solta("RIGHT")
    _apertar(ligacao, ENTER)
    assert mapa.commands[indice].duration == pytest.approx(round(duracao, 3) + 0.01, abs=1e-6)
    assert [c.start for c in mapa.commands] == antes, "o tempo apertado não empurra os seguintes"
    assert mapa.validate() == []


# ================================================================================================ a ligação não importa o Qt
def test_o_modulo_nao_importa_o_qt():
    """Só `teclado_ui.py` tem Qt (ficha, T3-1): a ligação roda e é provada em qualquer lugar."""
    importados = set()
    for no in ast.walk(ast.parse(pathlib.Path(tl.__file__).read_text(encoding="utf-8"))):
        if isinstance(no, ast.Import):
            importados |= {alias.name.split(".")[0] for alias in no.names}
        elif isinstance(no, ast.ImportFrom) and no.level == 0 and no.module:
            importados.add(no.module.split(".")[0])
    assert not {"PySide6", "PyQt5", "PyQt6", "shiboken6"} & importados


# ================================================================================================ a porta falsa do comando novo (T3b)
# A porta falsa modela, para os testes de fluxo da ligação, o que a janela de verdade garante sobre o comando novo (provado com o Qt em
# tests/gui/test_teclado_inserir_janela.py). Estes testes provam que ELA cumpre essas garantias: sem eles um defeito na falsa faria os testes de fluxo
# passarem, ou falharem, por nada.
def _foto_do_mapa(porta):
    return [comando.to_dict() for comando in porta.mapa.commands]


def test_a_porta_falsa_cria_o_provisorio_desativado_na_posicao_do_botao_e_seleciona_a_linha():
    porta = PortaFalsa(_mapa(), selecionadas=(2,))
    assert porta.posicao_do_novo() == 4, "a linha 2 está selecionada: o novo seria a #4 (a quarta)"
    ficha = porta.criar_novo(K)
    assert ficha.indice == 3 and ficha.tipo == K
    assert len(porta.mapa.commands) == 7 and porta.mapa.commands[3].enabled is False and porta.mapa.commands[3].type == K
    assert porta.selecionadas == [3] and porta.antes_do_novo == ["c2"], "a linha nova fica selecionada e a seleção de antes é guardada (por id)"
    assert porta.emissoes == [], "criar o provisório não avisa a janela"
    assert porta.chamadas == [("criar_novo", K)] and porta.leituras == ["posicao_do_novo"]


@pytest.mark.parametrize("tipo, texto", [(K, ""), (B, ""), (T, ""), (A, "")], ids=["tecla", "botao", "texto", "aplicativo"])
def test_a_ficha_do_comando_novo_vem_do_provisorio_e_o_texto_vem_vazio(tipo, texto):
    porta = PortaFalsa(_mapa(), selecionadas=(0,))
    ficha = porta.criar_novo(tipo)
    assert ficha == linha_do_novo(porta.mapa, 1)
    assert ficha.texto == texto, "o editor do comando de texto abre vazio, mesmo com o provisório tendo um texto-padrão"
    if tipo == A:
        assert ficha.alvo == programas_conhecidos()[0][1]


def test_a_porta_falsa_confirma_com_um_aviso_so_e_zera_o_estado():
    porta = PortaFalsa(_mapa(), selecionadas=(0,))
    porta.criar_novo(K)
    resultado = porta.confirmar_novo("Adicionar comando")
    assert resultado.ok and porta.mapa.commands[1].enabled is True and len(porta.mapa.commands) == 7
    assert porta.emissoes == ["Adicionar comando"] and porta.provisorio is None and porta.antes_do_novo == []
    porta.remover_novo()   # um Esc que chega tarde não apaga o comando que já é de verdade
    assert len(porta.mapa.commands) == 7 and porta.mapa.commands[1].enabled is True


def test_a_porta_falsa_recusa_a_confirmacao_do_conteudo_invalido_sem_avisar_e_guarda_o_provisorio():
    porta = PortaFalsa(_mapa(), selecionadas=(0,))
    porta.criar_novo(K)
    porta.mapa.commands[1].target = ""
    resultado = porta.confirmar_novo("Adicionar comando")
    assert not resultado.ok and porta.emissoes == [] and porta.provisorio is not None and porta.mapa.commands[1].enabled is False
    porta.remover_novo()
    assert len(porta.mapa.commands) == 6


@pytest.mark.parametrize("selecionadas", [(0,), (1, 4), ()], ids=["uma", "duas", "nenhuma"])
def test_a_porta_falsa_remove_e_devolve_o_mapa_e_a_selecao_de_antes(selecionadas):
    porta = PortaFalsa(_mapa(), selecionadas=selecionadas)
    antes, selecao = _foto_do_mapa(porta), list(porta.selecionadas)
    porta.criar_novo(T)
    assert len(porta.mapa.commands) == 7
    porta.remover_novo()
    assert _foto_do_mapa(porta) == antes, "o mapa volta IDÊNTICO"
    assert porta.selecionadas == selecao and porta.provisorio is None and porta.emissoes == []
    porta.remover_novo()   # à toa
    assert _foto_do_mapa(porta) == antes


def test_a_porta_falsa_reaponta_a_selecao_pelo_comando_quando_o_dono_clicou_em_outro():
    porta = PortaFalsa(_mapa(), selecionadas=(1,))
    porta.criar_novo(K)                       # entra na 2; o antigo c4 passa a ser a linha 5
    assert porta.mapa.commands[5].id == "c4"
    porta.selecionadas = [5]                  # o dono clicou no c4
    porta.remover_novo()
    assert porta.selecionadas == [4] and porta.mapa.commands[4].id == "c4", "continua selecionado o comando clicado, agora na linha 4"


def test_as_gravacoes_do_provisorio_nao_avisam_e_as_de_um_comando_de_verdade_avisam():
    porta = PortaFalsa(_mapa(), selecionadas=(0,))
    ficha = porta.criar_novo(K)
    porta.marcar(ficha.indice)
    assert porta.aplicar_alvo(ficha.indice, "Z", "Adicionar comando").ok
    porta.desmarcar()
    assert porta.emissoes == [] and porta.mapa.commands[1].target == "Z"
    assert porta.confirmar_novo("Adicionar comando").ok
    porta.marcar(0)
    assert porta.aplicar_alvo(0, "W", "Editar tecla").ok
    assert porta.emissoes == ["Adicionar comando", "Editar tecla"]


@pytest.mark.parametrize("selecionadas, ancora, atual, numero", [
    ((2,), None, -1, 4),          # depois da linha selecionada
    ((1, 4), 0, 0, 6),            # depois da MAIOR
    ((), 3, 0, 5),                # sem seleção: a âncora
    ((), None, 2, 4),             # sem âncora: a linha atual
    ((), None, -1, 7),            # nada: no fim (6 comandos: o novo seria a #7)
], ids=["uma", "maior", "ancora", "atual", "nada"])
def test_a_posicao_do_novo_da_porta_falsa_segue_a_regra_do_botao(selecionadas, ancora, atual, numero):
    porta = PortaFalsa(_mapa(), selecionadas=selecionadas)
    porta.ancora, porta.atual = ancora, atual
    assert porta.posicao_do_novo() == numero
    assert porta.criar_novo(K).indice + 1 == numero, "o comando criado cai na posição que o seletor anunciou"


def test_a_porta_falsa_sem_mapa_nao_tem_posicao_e_recusa_criar_duas_vezes():
    porta = PortaFalsa(_mapa())
    porta.sem_mapa = True
    assert porta.posicao_do_novo() is None
    porta.sem_mapa = False
    porta.criar_novo(K)
    with pytest.raises(RuntimeError):
        porta.criar_novo(K)
    assert len(porta.mapa.commands) == 7


def test_a_porta_falsa_pede_a_barra_lateral_no_lugar_do_botao_e_nao_cria_nada():
    porta = PortaFalsa(_mapa(), selecionadas=(2,))
    antes = _foto_do_mapa(porta)
    porta.abrir_barra_de_novo()
    assert porta.barras == [3] and _foto_do_mapa(porta) == antes and porta.provisorio is None


def test_a_porta_falsa_pode_falhar_depois_de_mexer_no_mapa_e_o_remover_limpa():
    """O pior caso da janela de verdade: o provisório já está no mapa quando a chamada estoura."""
    porta = PortaFalsa(_mapa(), selecionadas=(0,))
    porta.falhar_depois_de["criar_novo"] = RuntimeError("a tabela falhou")
    antes = _foto_do_mapa(porta)
    with pytest.raises(RuntimeError):
        porta.criar_novo(K)
    assert len(porta.mapa.commands) == 7 and porta.provisorio is not None, "o provisório ficou no mapa"
    porta.remover_novo()
    assert _foto_do_mapa(porta) == antes


def test_os_ganchos_da_porta_falsa_rodam_depois_de_cada_passo():
    porta = PortaFalsa(_mapa(), selecionadas=(0,))
    vistos: list[tuple] = []
    porta.ao_criar = lambda: vistos.append(("criar", len(porta.mapa.commands), list(porta.selecionadas)))
    porta.ao_confirmar = lambda: vistos.append(("confirmar", porta.emissoes[:]))
    porta.ao_remover = lambda: vistos.append(("remover", len(porta.mapa.commands)))
    porta.criar_novo(K)
    porta.confirmar_novo("Adicionar comando")
    porta.criar_novo(K)
    porta.remover_novo()
    assert vistos == [("criar", 7, [1]), ("confirmar", ["Adicionar comando"]), ("criar", 8, [2]), ("remover", 7)]


def test_o_remover_novo_da_porta_falsa_diz_se_havia_um_provisorio_para_tirar():
    """A ligação precisa dessa resposta para o aviso de erro dizer a verdade (ficha, A6): se a confirmação estourou e já não há provisório para
    tirar, ela chegou a criar o comando."""
    porta = PortaFalsa(_mapa(), selecionadas=(0,))
    assert porta.remover_novo() is False, "sem provisório não há o que tirar"
    porta.criar_novo(K)
    assert porta.remover_novo() is True
    assert porta.remover_novo() is False, "a segunda vez, à toa"
    porta.criar_novo(K)
    porta.confirmar_novo("Adicionar comando")
    assert porta.remover_novo() is False, "o comando confirmado já é de verdade: não há provisório"
    assert len(porta.mapa.commands) == 7


# ================================================================================================ o comando novo pelo teclado (T3b, Insert)
# Ficha: md/FICHA_TECLADO_T3B_25_9.md (T3b-1 a T3b-14 e A1 a A6). O Insert abre o seletor de tipo (`teclado_novo.py`); a letra do tipo pede à janela o
# comando PROVISÓRIO (desativado, mas válido) e o controlador abre a edição dele; o `Desmarcar` do fim da edição o CONFIRMA (um aviso só à janela) e o
# Cancelar, o descarte, a recusa e o erro o REMOVEM. Estes fluxos rodam o controlador de verdade, o seletor de verdade, a ligação e as gravações
# reais, com a porta falsa: o que o Qt de verdade faz com a janela é provado em tests/gui/test_teclado_inserir_janela.py.
INSERT = Tecla("INSERT")
LETRA = {"T": Tecla("T", "t"), "M": Tecla("M", "m"), "E": Tecla("E", "e"), "A": Tecla("A", "a"), "B": Tecla("B", "b")}
TECLA_Q = Tecla("Q", "q")
ROTULO_NOVO = "Adicionar comando"
CANCELADO = "Cancelado: nenhum comando foi criado."
BARRA_ABERTA = "Barra lateral aberta para um comando novo."
NADA_CRIADO = "Nada foi criado."
TIPO_DA_LETRA = {"T": K, "M": B, "E": T, "A": A}
ESTADO_DO_TIPO = {K: Estado.TECLA, B: Estado.BOTAO, T: Estado.TEXTO, A: Estado.APLICATIVO}


def _criado(numero: int, resumo: str) -> str:
    return f"Comando novo criado no #{numero}: {resumo}. Ctrl+Z desfaz."


def _no_seletor(selecionadas=(0,), mapa=None):
    """Insert apertado: o seletor está aberto e a porta, esquecida do que veio antes."""
    ligacao, porta, relogio = _nova(mapa, selecionadas)
    assert _apertar(ligacao, INSERT) is True
    porta.esquecer()
    return ligacao, porta, relogio


def _no_novo(letra, selecionadas=(0,), mapa=None):
    """Insert e a letra do tipo: o provisório já está no mapa e a edição dele está aberta."""
    ligacao, porta, relogio = _no_seletor(selecionadas, mapa)
    assert _apertar(ligacao, LETRA[letra]) is True
    porta.esquecer()
    return ligacao, porta, relogio


def _ids(porta) -> list[str]:
    return [comando.id for comando in porta.mapa.commands]


# ---------------------------------------------------------------------------------------------- o Insert e o seletor
def test_o_insert_abre_o_seletor_com_o_numero_que_o_comando_novo_teria_e_a_tecla_e_consumida():
    ligacao, porta, _ = _nova(selecionadas=(2,))
    antes = _foto_do_mapa(porta)
    assert _apertar(ligacao, INSERT) is True
    assert porta.chamadas == [("dica", frase_do_seletor(4), 0.0)]
    assert porta.leituras == ["posicao_do_novo"], "só o Insert consulta a janela, e só pelo número da linha"
    assert ligacao.editando() is True and ligacao.capturando() is False
    assert _foto_do_mapa(porta) == antes and porta.provisorio is None and porta.emissoes == [], "abrir o seletor não cria nada"


SELECOES = [
    ((2,), None, -1, 4, "uma"), ((1, 4), 0, 0, 6, "varias"), ((), 3, 0, 5, "ancora"), ((), None, 2, 4, "atual"), ((), None, -1, 7, "nada"),
    ((5,), None, -1, 7, "a-ultima"),
]


@pytest.mark.parametrize("selecionadas, ancora, atual, numero", [s[:4] for s in SELECOES], ids=[s[4] for s in SELECOES])
def test_o_comando_novo_cai_na_linha_que_o_seletor_anunciou_e_a_frase_diz_o_mesmo_numero(selecionadas, ancora, atual, numero, sem_erro_do_teclado):
    ligacao, porta, _ = _nova(selecionadas=selecionadas)
    porta.ancora, porta.atual = ancora, atual
    originais = _ids(porta)
    _apertar(ligacao, INSERT)
    assert porta.ultima_dica() == frase_do_seletor(numero)
    _digitar(ligacao, LETRA["T"], TECLA_Q, TECLA_Q)
    novo = porta.mapa.commands[numero - 1]
    assert novo.id not in originais and novo.enabled is True and (novo.type, novo.target) == (K, "Q")
    assert [i for i in _ids(porta) if i in originais] == originais, "os que já havia continuam, na mesma ordem"
    assert porta.ultima_dica(temporaria=True) == _criado(numero, "tecla Q")


def test_num_mapa_vazio_o_insert_cria_o_primeiro_comando(sem_erro_do_teclado):
    ligacao, porta, _ = _nova(mapa=AutomationMap(name="Vazio", commands=[]), selecionadas=())
    _apertar(ligacao, INSERT)
    assert porta.ultima_dica() == frase_do_seletor(1)
    _digitar(ligacao, LETRA["T"], TECLA_Q, TECLA_Q)
    assert [(c.type, c.target, c.enabled, c.start) for c in porta.mapa.commands] == [(K, "Q", True, 0.0)]
    assert porta.ultima_dica(temporaria=True) == _criado(1, "tecla Q") and porta.emissoes == [ROTULO_NOVO]


def test_sem_mapa_aberto_o_insert_nao_e_consumido_nem_a_sua_repeticao():
    ligacao, porta, _ = _nova()
    porta.sem_mapa = True
    assert _apertar(ligacao, INSERT) is False
    assert porta.chamadas == [] and porta.leituras == ["posicao_do_novo"] and ligacao.editando() is False
    assert _apertar(ligacao, INSERT, repeticao=True) is False, "a tecla que seguiu para o Qt tem a repetição seguindo também"


@pytest.mark.parametrize("tecla", [Tecla("INSERT", shift=True), Tecla("INSERT", ctrl=True), Tecla("INSERT", alt=True),
                                   Tecla("INSERT", ctrl=True, shift=True)], ids=["shift", "ctrl", "alt", "ctrl+shift"])
def test_insert_com_shift_ctrl_ou_alt_segue_para_o_qt_e_a_janela_nem_e_consultada(tecla):
    """Shift+Insert cola e Ctrl+Insert copia, em todo programa do Windows: o Insert só vale sozinho (T3b-1)."""
    ligacao, porta, _ = _nova()
    assert _apertar(ligacao, tecla) is False
    assert porta.chamadas == [] and porta.leituras == [] and ligacao.editando() is False


def test_segurar_o_insert_abre_o_seletor_uma_vez_so_e_as_repeticoes_sao_consumidas():
    ligacao, porta, _ = _nova()
    _apertar(ligacao, INSERT)
    porta.esquecer()
    for _ in range(6):
        assert _apertar(ligacao, INSERT, repeticao=True) is True
    assert porta.chamadas == [] and porta.leituras == [], "a repetição não chega ao seletor (que a trataria como outra tecla) nem à janela"
    ligacao.tecla_solta("INSERT")
    assert ligacao.editando() is True, "soltar o Insert não fecha o seletor: ele espera a letra"
    assert porta.chamadas == []


def test_o_insert_repetido_depois_que_o_seletor_cancelou_continua_consumido():
    """Segurar o Insert e o Esc fechar o seletor: a repetição do Insert que ainda vem não abre de novo (o `Insert` é uma tecla só)."""
    ligacao, porta, _ = _nova()
    _apertar(ligacao, INSERT)
    _apertar(ligacao, ESC)
    porta.esquecer()
    assert _apertar(ligacao, INSERT, repeticao=True) is True
    assert porta.chamadas == [] and porta.leituras == [] and ligacao.editando() is False


OUTRAS_DO_SELETOR = [CIMA, BAIXO, Tecla("PAGEDOWN"), Tecla("HOME"), Tecla("TAB"), ENTER, SHIFT_ENTER, F2, APOSTROFO, Tecla("SPACE", " "),
                     Tecla("X", "x"), Tecla("1", "1"), INSERT, Tecla("ESC", shift=True), ESQ, DIR]


@pytest.mark.parametrize("tecla", OUTRAS_DO_SELETOR, ids=["cima", "baixo", "pagedown", "home", "tab", "enter", "shift+enter", "f2", "apostrofo",
                                                           "espaco", "x", "1", "insert", "shift+esc", "esquerda", "direita"])
def test_no_seletor_toda_outra_tecla_e_consumida_com_o_aviso_e_a_lista_nao_se_mexe(tecla):
    """Enter, setas e Tab seguindo para a tabela mudariam a linha com o seletor aberto, e o Enter abriria a edição de outro comando (T3b-3)."""
    ligacao, porta, _ = _no_seletor(selecionadas=(2,))
    antes = _foto_do_mapa(porta)
    assert _apertar(ligacao, tecla) is True
    assert porta.chamadas == [("dica", f"{ERRO_DA_TECLA}  {frase_do_seletor(4)}", 0.0)]
    assert porta.leituras == [], "o Enter e as setas do seletor não consultam a lista: não há comando para editar enquanto ele está aberto"
    assert ligacao.editando() is True and _foto_do_mapa(porta) == antes and porta.selecionadas == [2]


@pytest.mark.parametrize("nome", ["SHIFT", "CTRL", "ALT", "ALTGR", "CAPSLOCK"])
def test_no_seletor_um_modificador_sozinho_nao_e_consumido_e_nao_avisa(nome):
    ligacao, porta, _ = _no_seletor()
    assert _apertar(ligacao, Tecla(nome)) is False
    assert porta.chamadas == [] and ligacao.editando() is True


@pytest.mark.parametrize("tecla", [Tecla("Z", "z", ctrl=True), Tecla("T", "t", ctrl=True), Tecla("A", "a", alt=True), Tecla("INSERT", ctrl=True)],
                         ids=["ctrl+z", "ctrl+t", "alt+a", "ctrl+insert"])
def test_no_seletor_ctrl_e_alt_voltam_inteiros_para_a_janela(tecla):
    """Ctrl+Z desfaz mesmo com o seletor aberto (e o desfazer muda a seleção, o que o fecha pelo descarte)."""
    ligacao, porta, _ = _no_seletor()
    assert _apertar(ligacao, tecla) is False
    assert porta.chamadas == [] and ligacao.editando() is True and porta.provisorio is None


@pytest.mark.parametrize("variante", ["minuscula", "maiuscula-com-shift", "maiuscula-sem-shift"])
@pytest.mark.parametrize("letra", ["T", "M", "E", "A"])
def test_a_letra_do_tipo_cria_o_comando_novo_dele_seja_como_for_digitada(letra, variante):
    tecla = {"minuscula": Tecla(letra, letra.lower()), "maiuscula-com-shift": Tecla(letra, letra, shift=True),
             "maiuscula-sem-shift": Tecla(letra, letra)}[variante]
    ligacao, porta, _ = _no_seletor(selecionadas=(0,))
    assert _apertar(ligacao, tecla) is True
    tipo = TIPO_DA_LETRA[letra]
    assert porta.de("criar_novo") == [(tipo,)]
    assert len(porta.mapa.commands) == 7 and porta.mapa.commands[1].type == tipo and porta.mapa.commands[1].enabled is False
    assert ligacao._controlador.estado == ESTADO_DO_TIPO[tipo] and ligacao._controlador.novo is True


@pytest.mark.parametrize("quem", ["selecao_mudou", "perdeu_foco", "descartar"])
def test_descartar_com_o_seletor_aberto_fecha_sem_a_frase_do_esc(quem):
    """A seleção mudou, o foco saiu, a janela foi desativada (T3b-9): o seletor fecha e a dica da navegação volta, sem "Cancelado"."""
    ligacao, porta, _ = _no_seletor(selecionadas=(2,))
    getattr(ligacao, quem)()
    assert porta.chamadas == [("dica", DICA_NAVEGANDO, 0.0)] + ([("limpar_dica",)] if quem == "perdeu_foco" else [])
    assert ligacao.editando() is False and porta.provisorio is None and porta.emissoes == []
    porta.esquecer()
    assert _apertar(ligacao, LETRA["T"]) is False, "o seletor já não responde: a letra segue o caminho dela"
    assert porta.chamadas == [] and porta.leituras == [] and len(porta.mapa.commands) == 6


def test_esc_no_seletor_cancela_diz_que_nenhum_comando_foi_criado_e_a_repeticao_do_esc_e_consumida():
    ligacao, porta, _ = _no_seletor(selecionadas=(2,))
    antes = _foto_do_mapa(porta)
    assert _apertar(ligacao, ESC) is True
    assert porta.chamadas == [("dica", DICA_NAVEGANDO, 0.0), ("dica", CANCELADO, 6.0)]
    assert ligacao.editando() is False and _foto_do_mapa(porta) == antes and porta.emissoes == []
    assert _apertar(ligacao, ESC, repeticao=True) is True, "segurar o Esc que cancelou não chega ao Esc do aplicativo (T3-9)"


def test_b_no_seletor_abre_a_barra_lateral_no_lugar_do_botao_sem_criar_nada():
    ligacao, porta, _ = _no_seletor(selecionadas=(2,))
    antes = _foto_do_mapa(porta)
    assert _apertar(ligacao, LETRA["B"]) is True
    assert porta.chamadas == [("dica", DICA_NAVEGANDO, 0.0), ("abrir_barra_de_novo",), ("dica", BARRA_ABERTA, 6.0)], (
        "a dica do seletor sai ANTES de a barra abrir (se o foco for para ela, a barra de status limpa a dica; a mensagem vem por último)")
    assert porta.barras == [3] and _foto_do_mapa(porta) == antes and porta.provisorio is None
    assert ligacao.editando() is False


def test_depois_do_b_a_edicao_de_um_comando_de_verdade_continua_sendo_comum(sem_erro_do_teclado):
    """O B abre a barra lateral e não cria nada: a ligação não pode ficar achando que há um comando novo no ar. Se ficasse, a próxima edição, de um comando de
    verdade, seria gravada como a de um provisório (sem a frase, com o passo do histórico errado) e acabaria REMOVIDA em vez de acabada."""
    ligacao, porta, _ = _no_seletor(selecionadas=(0,))
    _apertar(ligacao, LETRA["B"])
    assert ligacao._novo is False
    porta.esquecer()
    _digitar(ligacao, ENTER, Tecla("W", "w"), Tecla("W", "w"))
    assert porta.emissoes == ["Editar tecla"] and porta.ultima_dica(temporaria=True) == "Tecla trocada para W. Ctrl+Z desfaz."
    assert not {"criar_novo", "confirmar_novo", "remover_novo"} & set(porta.nomes())


def test_ganhar_o_foco_com_o_seletor_aberto_nao_cobre_a_frase_dele_com_a_dica_da_navegacao():
    ligacao, porta, _ = _no_seletor()
    ligacao.ganhou_foco()
    assert porta.chamadas == []


@pytest.mark.parametrize("estado", list(ONDE), ids=list(ONDE))
def test_insert_no_meio_de_uma_edicao_nao_abre_o_seletor_e_segue_o_destino_dele_no_controlador(estado):
    """O seletor só abre navegando (T3b-1). Na captura de tecla o Insert é uma tecla como as outras; nos outros estados o controlador o trata."""
    ligacao, porta, relogio = _nova(selecionadas=(ONDE[estado],))
    _levar_ao_estado(ligacao, relogio, estado)
    porta.esquecer()
    _apertar(ligacao, INSERT)
    assert "posicao_do_novo" not in porta.leituras and "criar_novo" not in porta.nomes()
    assert ligacao._seletor.aberto is False and len(porta.mapa.commands) == 6 and ligacao._controlador.estado is not None
    if estado == "tecla":
        assert porta.chamadas[0] == ("propor_tecla", "INSERT"), "na captura, o Insert é a tecla a gravar"


def test_a_ligacao_trata_os_quatro_efeitos_do_seletor_e_so_eles():
    """Se um efeito novo nascer no seletor, este teste falha e obriga a ligação a tratá-lo (como o dos 17 do controlador)."""
    do_modulo = sorted(nome for nome, objeto in vars(tn).items()
                       if isinstance(objeto, type) and objeto.__module__ == tn.__name__ and nome not in ("TipoDoNovo", "SeletorDeTipo"))
    assert do_modulo == ["FecharSeletor", "PedirBarraLateral", "PedirNovo"]
    assert sorted(cls.__name__ for cls in tl.EFEITOS_DO_SELETOR_TRATADOS) == ["Dica", "FecharSeletor", "PedirBarraLateral", "PedirNovo"]


# ---------------------------------------------------------------------------------------------- os quatro fluxos de criação
def test_o_fluxo_da_tecla_nova_insert_t_a_tecla_e_a_mesma_de_novo_cria_um_comando_e_um_passo_so(sem_erro_do_teclado):
    ligacao, porta, _ = _nova(selecionadas=(0,))
    antes = _foto_do_mapa(porta)
    _apertar(ligacao, INSERT)
    porta.esquecer()
    assert _apertar(ligacao, LETRA["T"]) is True
    assert porta.chamadas == [("criar_novo", K), ("marcar", 1), ("dica", dica_do_estado(Estado.TECLA, novo=True), 0.0), ("suspender_atalhos", True)]
    assert porta.mapa.commands[1].enabled is False and porta.emissoes == [] and ligacao.capturando() is True
    porta.esquecer()
    assert _apertar(ligacao, TECLA_Q) is True
    assert porta.chamadas == [("propor_tecla", "Q"), ("bip",), ("dica", dica_do_estado(Estado.TECLA, proposta="Q", novo=True), 0.0)]
    porta.esquecer()
    assert _apertar(ligacao, TECLA_Q) is True
    assert porta.chamadas == [("aplicar_alvo", 1, "Q", ROTULO_NOVO), ("desmarcar",), ("confirmar_novo", ROTULO_NOVO), ("dica", DICA_NAVEGANDO, 0.0),
                              ("dica", _criado(2, "tecla Q"), 6.0), ("suspender_atalhos", False)]
    comando = porta.mapa.commands[1]
    assert (comando.type, comando.target, comando.enabled) == (K, "Q", True)
    assert len(porta.mapa.commands) == 7 and porta.mapa.validate() == []
    assert porta.emissoes == [ROTULO_NOVO], "UM aviso à janela: arquivo e histórico (um passo só, que o Ctrl+Z desfaz)"
    assert [c.to_dict() for c in porta.mapa.commands if c.id != comando.id] == antes, "os outros comandos não foram tocados"
    assert ligacao.editando() is False and porta.atalhos_suspensos is False


def test_apertar_a_tecla_padrao_duas_vezes_tambem_cria_o_comando_sem_gravar_nada_no_alvo(sem_erro_do_teclado):
    """T3b-6: quem manda é o `Desmarcar`. A tecla igual à que o provisório já tem não gera `AplicarAlvo`, e mesmo assim o comando é criado."""
    ligacao, porta, _ = _no_novo("T")
    assert porta.mapa.commands[1].target == "A", "a tecla-padrão do comando novo"
    _apertar(ligacao, LETRA["A"])
    porta.esquecer()
    _apertar(ligacao, LETRA["A"])
    assert porta.chamadas == [("desmarcar",), ("confirmar_novo", ROTULO_NOVO), ("dica", DICA_NAVEGANDO, 0.0), ("dica", _criado(2, "tecla A"), 6.0),
                              ("suspender_atalhos", False)]
    assert porta.mapa.commands[1].enabled is True and porta.emissoes == [ROTULO_NOVO]


def test_o_enter_logo_depois_da_letra_e_a_tecla_enter_e_nao_o_enter_duplo(sem_erro_do_teclado):
    """T3b-8: o Enter duplo (que abriria o tempo) não existe para o comando novo; o Enter é a tecla a capturar, como qualquer outra."""
    ligacao, porta, relogio = _no_novo("T")
    relogio.advance(0.05)   # bem dentro dos 0,4 s do Enter duplo
    assert _apertar(ligacao, ENTER) is True
    assert porta.chamadas == [("propor_tecla", "ENTER"), ("bip",), ("dica", dica_do_estado(Estado.TECLA, proposta="ENTER", novo=True), 0.0)]
    assert ligacao._controlador.estado == Estado.TECLA and porta.relogio_ligado is False
    _apertar(ligacao, ENTER)
    assert (porta.mapa.commands[1].target, porta.mapa.commands[1].enabled) == ("ENTER", True)
    assert porta.de("ligar_relogio") == [], "o relógio do tempo nunca ligou"


def test_o_fluxo_do_botao_novo_insert_m_setas_e_enter(sem_erro_do_teclado):
    ligacao, porta, _ = _nova(selecionadas=(0,))
    _apertar(ligacao, INSERT)
    porta.esquecer()
    assert _apertar(ligacao, LETRA["M"]) is True
    assert porta.chamadas == [("criar_novo", B), ("marcar", 1), ("mostrar_valor", "Botão do mouse: esquerdo (left)"),
                              ("dica", dica_do_estado(Estado.BOTAO, novo=True), 0.0)]
    porta.esquecer()
    _apertar(ligacao, DIR)
    assert porta.chamadas == [("mostrar_valor", "Botão do mouse: direito (right)")]
    porta.esquecer()
    assert _apertar(ligacao, ENTER) is True
    assert porta.chamadas == [("aplicar_alvo", 1, "right", ROTULO_NOVO), ("desmarcar",), ("confirmar_novo", ROTULO_NOVO), ("dica", DICA_NAVEGANDO, 0.0),
                              ("dica", _criado(2, "clique do botão direito"), 6.0)]
    comando = porta.mapa.commands[1]
    assert (comando.type, comando.target, comando.enabled) == (B, "right", True) and porta.emissoes == [ROTULO_NOVO]


def test_o_botao_novo_aceito_sem_mexer_nas_setas_e_o_esquerdo(sem_erro_do_teclado):
    ligacao, porta, _ = _no_novo("M")
    assert _apertar(ligacao, ENTER) is True
    assert porta.chamadas == [("desmarcar",), ("confirmar_novo", ROTULO_NOVO), ("dica", DICA_NAVEGANDO, 0.0),
                              ("dica", _criado(2, "clique do botão esquerdo"), 6.0)]
    assert (porta.mapa.commands[1].target, porta.mapa.commands[1].enabled) == ("left", True)


def test_o_fluxo_do_texto_novo_o_editor_abre_vazio_o_enter_vazio_e_recusado_e_o_texto_cria(sem_erro_do_teclado):
    ligacao, porta, _ = _nova(selecionadas=(0,))
    _apertar(ligacao, INSERT)
    porta.esquecer()
    assert _apertar(ligacao, LETRA["E"]) is True
    assert porta.chamadas == [("criar_novo", T), ("marcar", 1), ("abrir_texto", 1, ""), ("dica", dica_do_estado(Estado.TEXTO, novo=True), 0.0)]
    assert porta.editor == "" and porta.mapa.commands[1].enabled is False
    porta.esquecer()
    assert _apertar(ligacao, ENTER) is True, "o Enter com o editor vazio é consumido: o comando de texto sem texto não existe"
    assert porta.chamadas == [("dica", DICA_TEXTO_VAZIO, 0.0)] and ligacao._controlador.estado == Estado.TEXTO
    assert porta.mapa.commands[1].enabled is False and porta.emissoes == []
    porta.editor = "olá mundo"
    porta.esquecer()
    assert _apertar(ligacao, ENTER) is True
    assert porta.chamadas == [("aplicar_texto", 1, "olá mundo", ROTULO_NOVO), ("desmarcar",), ("confirmar_novo", ROTULO_NOVO), ("dica", DICA_NAVEGANDO, 0.0),
                              ("dica", _criado(2, "texto «olá mundo»"), 6.0)]
    comando = porta.mapa.commands[1]
    assert (comando.type, comando.text, comando.enabled) == (T, "olá mundo", True) and porta.emissoes == [ROTULO_NOVO]


def test_o_enter_logo_depois_da_letra_do_texto_nao_vira_enter_duplo_nem_abre_o_tempo(sem_erro_do_teclado):
    ligacao, porta, _ = _no_novo("E")
    assert _apertar(ligacao, ENTER) is True
    assert porta.chamadas == [("dica", DICA_TEXTO_VAZIO, 0.0)] and ligacao._controlador.estado == Estado.TEXTO and porta.relogio_ligado is False


def test_o_fluxo_do_aplicativo_novo_a_janela_do_programa_abre_e_a_escolha_cria(sem_erro_do_teclado):
    ligacao, porta, _ = _nova(selecionadas=(0,))
    _apertar(ligacao, INSERT)
    porta.esquecer()
    assert _apertar(ligacao, LETRA["A"]) is True
    assert porta.chamadas == [("criar_novo", A), ("marcar", 1), ("abrir_aplicativo", 1, programas_conhecidos()[0][1]),
                              ("dica", dica_do_estado(Estado.APLICATIVO, novo=True), 0.0)]
    porta.esquecer()
    padrao = programas_conhecidos()[0][1]
    outro = "notepad.exe" if padrao != "notepad.exe" else "calc.exe"   # um programa que NÃO é o já proposto: aí a escolha grava o alvo
    ligacao.aplicativo_resolvido(outro)
    assert porta.chamadas == [("aplicar_alvo", 1, outro, ROTULO_NOVO), ("desmarcar",), ("confirmar_novo", ROTULO_NOVO),
                              ("dica", DICA_NAVEGANDO, 0.0), ("dica", _criado(2, f"abrir {outro}"), 6.0)]
    comando = porta.mapa.commands[1]
    assert (comando.type, comando.target, comando.enabled) == (A, outro, True) and porta.emissoes == [ROTULO_NOVO]


def test_o_aplicativo_novo_com_o_programa_que_ja_estava_proposto_tambem_cria(sem_erro_do_teclado):
    ligacao, porta, _ = _no_novo("A")
    padrao = programas_conhecidos()[0][1]
    ligacao.aplicativo_resolvido(padrao)
    assert porta.chamadas == [("desmarcar",), ("confirmar_novo", ROTULO_NOVO), ("dica", DICA_NAVEGANDO, 0.0),
                              ("dica", _criado(2, f"abrir {nome_do_processo(padrao) or padrao}"), 6.0)]
    assert porta.mapa.commands[1].enabled is True


# ---------------------------------------------------------------------------------------------- cancelar, recusar, descartar
def _cancelar_com_esc(ligacao):
    _apertar(ligacao, ESC)


def _cancelar_a_janela_do_programa(ligacao):
    ligacao.aplicativo_resolvido(None)


# tipo -> (a letra do seletor, como o dono cancela a edição dele): o Esc na tecla, no botão e no texto; a janela do programa fechada no aplicativo
CANCELAMENTOS = {"tecla": ("T", _cancelar_com_esc), "botao": ("M", _cancelar_com_esc), "texto": ("E", _cancelar_com_esc),
                 "aplicativo": ("A", _cancelar_a_janela_do_programa)}
CANCELAR_POR_LETRA = {letra: cancelar for letra, cancelar in CANCELAMENTOS.values()}


@pytest.mark.parametrize("tipo", list(CANCELAMENTOS), ids=list(CANCELAMENTOS))
def test_cancelar_a_edicao_do_comando_novo_remove_o_provisorio_e_diz_que_nada_foi_criado(tipo, sem_erro_do_teclado):
    letra, cancelar = CANCELAMENTOS[tipo]
    ligacao, porta, _ = _nova(selecionadas=(0,))
    antes = _foto_do_mapa(porta)
    _digitar(ligacao, INSERT, LETRA[letra])
    assert len(porta.mapa.commands) == 7
    porta.esquecer()
    cancelar(ligacao)
    esperado = [("desmarcar",), ("remover_novo",), ("dica", DICA_NAVEGANDO, 0.0), ("dica", CANCELADO, 6.0)] + ([("suspender_atalhos", False)] if tipo == "tecla" else [])
    assert porta.chamadas == esperado
    assert _foto_do_mapa(porta) == antes and porta.selecionadas == [0] and porta.provisorio is None and porta.emissoes == []
    assert ligacao.editando() is False and porta.atalhos_suspensos is False


@pytest.mark.parametrize("quem", ["selecao_mudou", "perdeu_foco", "descartar"])
@pytest.mark.parametrize("letra", ["T", "M", "E", "A"])
def test_cada_caminho_de_descarte_remove_o_provisorio_e_deixa_o_mapa_como_estava(letra, quem, sem_erro_do_teclado):
    ligacao, porta, _ = _nova(selecionadas=(0,))
    antes = _foto_do_mapa(porta)
    _digitar(ligacao, INSERT, LETRA[letra])
    assert len(porta.mapa.commands) == 7
    porta.esquecer()
    getattr(ligacao, quem)()
    assert ("desmarcar",) in porta.chamadas and ("remover_novo",) in porta.chamadas
    assert porta.ultima_dica(temporaria=True) == CANCELADO
    assert _foto_do_mapa(porta) == antes and porta.selecionadas == [0] and porta.provisorio is None and porta.emissoes == []
    assert ligacao.editando() is False and porta.atalhos_suspensos is False and porta.relogio_ligado is False
    if quem == "perdeu_foco":
        assert porta.chamadas[-1] == ("limpar_dica",)


def test_o_clique_em_outra_linha_no_meio_da_criacao_a_descarta_e_a_linha_clicada_continua_selecionada(sem_erro_do_teclado):
    ligacao, porta, _ = _nova(selecionadas=(1,))
    _digitar(ligacao, INSERT, LETRA["T"])         # entra na #3 (índice 2): o c2 passa para a linha 3
    assert porta.mapa.commands[3].id == "c2"
    porta.selecionadas = [3]                      # o dono clicou no c2
    ligacao.selecao_mudou()
    assert _ids(porta) == ["c0", "c1", "c2", "c3", "c4", "c5"]
    assert [porta.mapa.commands[i].id for i in porta.selecionadas] == ["c2"], "continua selecionado o comando que o dono clicou, agora na linha 2"
    assert porta.provisorio is None and porta.emissoes == []


def test_o_undo_no_meio_da_criacao_descarta_como_qualquer_outro_descarte(sem_erro_do_teclado):
    """Ctrl+Z volta inteiro para a janela (Ctrl não chega à ligação); se o desfazer chegar a trocar o mapa, a tabela é refeita, a seleção muda e vem o
    descarte de sempre. Desde a emenda A8 a janela cancela a criação ANTES do desfazer e não desfaz nada (o provisório não vai parar na pilha do refazer):
    isso está provado abaixo (`cancelar_o_novo`) e em tests/static/test_ligacao_teclado.py; este teste é a rede de segurança do caminho antigo."""
    ligacao, porta, _ = _no_novo("E")
    assert _apertar(ligacao, Tecla("Z", "z", ctrl=True)) is False
    assert ligacao.editando() is True, "enquanto a janela não avisa que a seleção mudou, a edição segue"
    ligacao.selecao_mudou()
    assert ligacao.editando() is False and len(porta.mapa.commands) == 6 and porta.provisorio is None


def test_o_provisorio_some_por_um_desfazer_e_o_cancelar_depois_nao_estraga_nada(sem_erro_do_teclado):
    """O desfazer troca o mapa por uma foto de antes do comando novo: o provisório já não está lá. `remover_novo` não acha nada e tudo bem."""
    ligacao, porta, _ = _no_novo("T")
    porta.mapa.commands.pop(1)          # o que o desfazer faria ao mapa
    _apertar(ligacao, ESC)
    assert len(porta.mapa.commands) == 6 and ligacao.editando() is False and porta.provisorio is None
    assert porta.ultima_dica(temporaria=True) == CANCELADO


def test_gravacao_recusada_no_meio_remove_o_comando_novo_e_mostra_a_recusa(sem_erro_do_teclado):
    """T3b-7: a gravação do conteúdo foi recusada. O `Desmarcar` que vem a seguir NÃO confirma: remove, e a barra de status mostra a recusa."""
    ligacao, porta, _ = _nova(selecionadas=(0,))
    antes = _foto_do_mapa(porta)
    _digitar(ligacao, INSERT, LETRA["T"], TECLA_Q)

    def recusar(linha, valor, rotulo):
        porta._pedido("aplicar_alvo", linha, valor, rotulo)
        return tl.Resultado(False, "Recusado de propósito.")
    porta.aplicar_alvo = recusar
    porta.esquecer()
    assert _apertar(ligacao, TECLA_Q) is True
    assert porta.chamadas == [("aplicar_alvo", 1, "Q", ROTULO_NOVO), ("desmarcar",), ("remover_novo",), ("dica", DICA_NAVEGANDO, 0.0),
                              ("dica", "Recusado de propósito.", 6.0), ("suspender_atalhos", False)]
    assert "confirmar_novo" not in porta.nomes()
    assert _foto_do_mapa(porta) == antes and porta.emissoes == [] and porta.selecionadas == [0]


def test_gravacao_recusada_sem_mensagem_diz_que_nada_foi_criado(sem_erro_do_teclado):
    ligacao, porta, _ = _no_novo("E")
    porta.aplicar_texto = lambda linha, texto, rotulo: tl.Resultado(False)
    porta.editor = "algo"
    _apertar(ligacao, ENTER)
    assert porta.ultima_dica(temporaria=True) == NADA_CRIADO and len(porta.mapa.commands) == 6


def test_a_gravacao_recusada_do_comando_novo_nao_vaza_para_a_edicao_seguinte(sem_erro_do_teclado):
    """A recusa só vale para a criação que a recebeu: o comando novo seguinte confirma normalmente, e a edição de um comando de verdade
    também (a ficha do provisório e o "recusado" não ficam para trás)."""
    ligacao, porta, _ = _no_novo("T")
    original = porta.aplicar_alvo
    porta.aplicar_alvo = lambda linha, valor, rotulo: (porta._pedido("aplicar_alvo", linha, valor, rotulo), tl.Resultado(False, "Recusado."))[1]
    _digitar(ligacao, TECLA_Q, TECLA_Q)
    assert len(porta.mapa.commands) == 6
    porta.aplicar_alvo = original
    _digitar(ligacao, INSERT, LETRA["T"], TECLA_Q, TECLA_Q)
    assert len(porta.mapa.commands) == 7 and porta.mapa.commands[1].enabled is True and porta.ultima_dica(temporaria=True) == _criado(2, "tecla Q")
    porta.selecionadas = [0]
    porta.esquecer()
    _digitar(ligacao, ENTER, Tecla("W", "w"), Tecla("W", "w"))
    assert porta.emissoes == [ROTULO_NOVO, "Editar tecla"] and porta.ultima_dica(temporaria=True) == "Tecla trocada para W. Ctrl+Z desfaz."


def test_confirmacao_recusada_remove_o_provisorio_e_diz_por_que(sem_erro_do_teclado):
    """O comando ficou inválido por outro caminho entre a última gravação e a confirmação: `confirmar_novo` recusa e a ligação o remove."""
    ligacao, porta, _ = _nova(selecionadas=(0,))
    antes = _foto_do_mapa(porta)
    _digitar(ligacao, INSERT, LETRA["T"], LETRA["A"])        # a proposta é a tecla-padrão A: o próximo A não grava nada
    porta.mapa.commands[1].target = ""
    porta.esquecer()
    _apertar(ligacao, LETRA["A"])
    assert porta.chamadas[:3] == [("desmarcar",), ("confirmar_novo", ROTULO_NOVO), ("remover_novo",)]
    dica = porta.ultima_dica(temporaria=True)
    assert dica.startswith("O comando novo não ficou válido (") and dica.endswith("). Nada foi criado."), "a frase é a do modelo, com o motivo, e não a genérica"
    assert _foto_do_mapa(porta) == antes and porta.emissoes == [] and porta.selecionadas == [0] and ligacao.editando() is False


def test_confirmacao_recusada_sem_mensagem_diz_que_nada_foi_criado(sem_erro_do_teclado):
    ligacao, porta, _ = _no_novo("M")
    porta.confirmar_novo = lambda rotulo: (porta._pedido("confirmar_novo", rotulo), tl.Resultado(False))[1]
    _apertar(ligacao, ENTER)
    assert porta.ultima_dica(temporaria=True) == NADA_CRIADO and ("remover_novo",) in porta.chamadas and len(porta.mapa.commands) == 6


# ---------------------------------------------------------------------------------------------- o Qt chamando a ligação de volta no meio
def test_descartar_no_meio_de_criar_novo_remove_o_provisorio_e_nao_abre_a_edicao(sem_erro_do_teclado):
    """O Qt avisa que a seleção mudou POR CAUSA da criação (a janela guarda contra isso, mas se escapar): o provisório já está no mapa e a edição
    ainda não abriu. A ligação o tira e não abre editor para uma edição que acabou."""
    ligacao, porta, _ = _no_seletor(selecionadas=(0,))
    antes = _foto_do_mapa(porta)
    porta.ao_criar = ligacao.selecao_mudou
    assert _apertar(ligacao, LETRA["T"]) is True
    assert porta.chamadas == [("criar_novo", K), ("remover_novo",), ("dica", DICA_NAVEGANDO, 0.0), ("dica", CANCELADO, 6.0)]
    assert _foto_do_mapa(porta) == antes and porta.provisorio is None and ligacao.editando() is False and porta.atalhos_suspensos is False


def test_o_descarte_da_fase_de_criacao_remove_volta_a_dica_diz_que_cancelou_e_nunca_confirma(sem_erro_do_teclado):
    """Prova, com o estado posto à mão, o que o `_descartando` da fase de criação faz SOZINHO, sem depender do que as outras peças garantem hoje: o provisório
    sai, a dica da navegação volta, a frase do cancelamento aparece na própria chamada, e a ligação NÃO confirma nem com a ficha do comando já guardada
    (T3b-9: um descarte nunca confirma). Hoje só o Qt, de dentro de `criar_novo`, chega a essa fase, e ali a ficha ainda é None e o descarte vem de dentro de
    um efeito, que mostra a frase pendente no fim: sem este teste, a confirmação indevida e a frase esquecida seriam defeitos invisíveis."""
    ligacao, porta, _ = _nova(selecionadas=(0,))
    antes = _foto_do_mapa(porta)
    ficha = porta.criar_novo(K)                       # o provisório entra no mapa, como a janela de verdade faria
    ligacao._novo, ligacao._criando, ligacao._ficha = True, True, ficha
    porta.esquecer()
    ligacao.descartar()
    assert porta.chamadas == [("remover_novo",), ("dica", DICA_NAVEGANDO, 0.0), ("dica", CANCELADO, 6.0)]
    assert "confirmar_novo" not in porta.nomes() and porta.provisorio is None and porta.emissoes == [] and _foto_do_mapa(porta) == antes
    assert ligacao._novo is False and ligacao._criando is False and ligacao.editando() is False


def test_descartar_no_meio_do_marcar_do_comando_novo_cancela_a_criacao(sem_erro_do_teclado):
    ligacao, porta, _ = _no_seletor(selecionadas=(0,))
    antes = _foto_do_mapa(porta)
    porta.ao_marcar = ligacao.selecao_mudou
    assert _apertar(ligacao, LETRA["T"]) is True
    assert porta.chamadas == [("criar_novo", K), ("marcar", 1), ("desmarcar",), ("remover_novo",), ("dica", DICA_NAVEGANDO, 0.0), ("dica", CANCELADO, 6.0)]
    assert _foto_do_mapa(porta) == antes and porta.provisorio is None and ligacao.editando() is False and porta.atalhos_suspensos is False


@pytest.mark.parametrize("gancho", ["ao_aplicar", "ao_confirmar"])
def test_o_refresh_depois_de_gravar_ou_confirmar_pode_chamar_a_ligacao_de_volta_sem_estragar_o_comando_novo(gancho, sem_erro_do_teclado):
    """Como na T3a: a edição já terminou no controlador, então o descarte que o refresh provoca não tem o que descartar e a criação segue até o fim.
    (O aviso, aninhado, já acerta os interruptores: a retomada dos atalhos acontece nele, no meio, e não de novo no fim.)"""
    ligacao, porta, _ = _no_novo("T")
    _apertar(ligacao, TECLA_Q)
    setattr(porta, gancho, ligacao.selecao_mudou)
    porta.esquecer()
    _apertar(ligacao, TECLA_Q)
    assert [c for c in porta.chamadas if c[0] != "suspender_atalhos"] == [
        ("aplicar_alvo", 1, "Q", ROTULO_NOVO), ("desmarcar",), ("confirmar_novo", ROTULO_NOVO), ("dica", DICA_NAVEGANDO, 0.0),
        ("dica", _criado(2, "tecla Q"), 6.0)]
    assert porta.de("suspender_atalhos") == [(False,)]
    assert porta.mapa.commands[1].enabled is True and porta.emissoes == [ROTULO_NOVO]
    assert ligacao.editando() is False and porta.atalhos_suspensos is False


def test_o_refresh_depois_de_remover_pode_chamar_a_ligacao_de_volta(sem_erro_do_teclado):
    ligacao, porta, _ = _no_novo("T")
    originais = [i for i in _ids(porta) if i != porta.provisorio.id]
    porta.ao_remover = ligacao.selecao_mudou
    porta.esquecer()
    _apertar(ligacao, ESC)
    assert [c for c in porta.chamadas if c[0] != "suspender_atalhos"] == [("desmarcar",), ("remover_novo",), ("dica", DICA_NAVEGANDO, 0.0),
                                                                          ("dica", CANCELADO, 6.0)]
    assert porta.de("suspender_atalhos") == [(False,)]
    assert _ids(porta) == originais and ligacao.editando() is False and porta.provisorio is None


# ---------------------------------------------------------------------------------------------- erro no meio (T3b-12)
ERROS_NA_ABERTURA = [
    # (método que falha, letra do tipo, antes de pedir o tipo ou depois de abrir a edição?)
    ("criar_novo", "T"), ("marcar", "T"), ("marcar", "M"), ("marcar", "E"), ("marcar", "A"), ("dica", "T"), ("dica", "M"), ("abrir_texto", "E"),
    ("abrir_aplicativo", "A"), ("mostrar_valor", "M"), ("suspender_atalhos", "T"),
]


@pytest.mark.parametrize("metodo, letra", ERROS_NA_ABERTURA, ids=[f"{m}-{ln}" for m, ln in ERROS_NA_ABERTURA])
def test_erro_na_abertura_da_edicao_do_comando_novo_remove_o_provisorio_e_avisa(metodo, letra, runtime_log):
    ligacao, porta, _ = _no_seletor(selecionadas=(0,))
    antes = _foto_do_mapa(porta)
    porta.falhar_em[metodo] = RuntimeError(f"falhou {metodo} de propósito")
    assert _apertar(ligacao, LETRA[letra]) is True
    assert ligacao.editando() is False and ligacao._controlador.estado == Estado.NAVEGANDO
    assert _foto_do_mapa(porta) == antes and porta.provisorio is None and porta.emissoes == [], "nada foi criado e nada ficou no mapa"
    assert porta.ultima_dica(temporaria=True) == MENSAGEM_DO_ERRO
    assert any(f"falhou {metodo} de propósito" in linha for linha in runtime_log)
    assert porta.relogio_ligado is False
    if metodo != "suspender_atalhos":
        assert porta.atalhos_suspensos is False
    del porta.falhar_em[metodo]
    porta.esquecer()
    _digitar(ligacao, INSERT, LETRA["T"], TECLA_Q, TECLA_Q)
    assert len(porta.mapa.commands) == 7 and porta.mapa.commands[1].enabled is True, "depois do erro o Insert segue funcionando"


def test_erro_depois_de_o_provisorio_entrar_no_mapa_remove_o_provisorio(runtime_log):
    """O pior caso da janela de verdade: `criar_novo` estoura DEPOIS de o provisório estar no mapa (a tabela falhou ao refazer)."""
    ligacao, porta, _ = _no_seletor(selecionadas=(0,))
    antes = _foto_do_mapa(porta)
    porta.falhar_depois_de["criar_novo"] = RuntimeError("a tabela falhou")
    assert _apertar(ligacao, LETRA["T"]) is True
    assert _foto_do_mapa(porta) == antes and porta.provisorio is None and porta.emissoes == []
    assert ("remover_novo",) in porta.chamadas and porta.ultima_dica(temporaria=True) == MENSAGEM_DO_ERRO
    assert ligacao.editando() is False and any("a tabela falhou" in linha for linha in runtime_log)


def test_erro_no_primeiro_passo_do_insert_fecha_o_seletor(runtime_log):
    ligacao, porta, _ = _nova()
    porta.falhar_em["dica"] = RuntimeError("a barra de status falhou")
    assert _apertar(ligacao, INSERT) is True
    assert ligacao.editando() is False, "o seletor que nasceu quebrado não fica aberto engolindo as teclas"
    del porta.falhar_em["dica"]
    porta.esquecer()
    assert _apertar(ligacao, LETRA["T"]) is False and porta.chamadas == []


ERROS_NO_FIM = [
    # (método que falha, letra, teclas até a véspera do fim, tecla do fim)
    ("aplicar_alvo", "T", (TECLA_Q,), TECLA_Q),
    ("desmarcar", "T", (TECLA_Q,), TECLA_Q),
    ("aplicar_texto", "E", (), ENTER),
    ("confirmar_novo", "T", (TECLA_Q,), TECLA_Q),
    ("confirmar_novo", "M", (), ENTER),
]


@pytest.mark.parametrize("metodo, letra, ate_a_vespera, fim", ERROS_NO_FIM, ids=[f"{c[0]}-{c[1]}" for c in ERROS_NO_FIM])
def test_erro_no_fim_da_edicao_do_comando_novo_antes_de_ele_existir_nada_foi_criado(metodo, letra, ate_a_vespera, fim, runtime_log):
    ligacao, porta, _ = _no_seletor(selecionadas=(0,))
    antes_do_insert = _foto_do_mapa(porta)
    _apertar(ligacao, LETRA[letra])
    assert len(porta.mapa.commands) == 7
    _digitar(ligacao, *ate_a_vespera)
    if letra == "E":
        porta.editor = "texto"
    porta.falhar_em[metodo] = RuntimeError(f"falhou {metodo} de propósito")
    assert _apertar(ligacao, fim) is True
    assert _foto_do_mapa(porta) == antes_do_insert, "o mapa voltou ao que era antes do Insert (nada foi criado, nada ficou desativado)"
    assert porta.provisorio is None and porta.emissoes == [] and ligacao.editando() is False and porta.selecionadas == [0]
    assert porta.ultima_dica(temporaria=True) == MENSAGEM_DO_ERRO
    assert porta.atalhos_suspensos is False and any(f"falhou {metodo} de propósito" in linha for linha in runtime_log)


def test_erro_depois_de_o_comando_ter_sido_criado_diz_que_a_mudanca_foi_gravada(runtime_log):
    """A confirmação deu certo e foi a barra de status que falhou depois: "nada foi criado" seria falso (T3-13 vale para o comando novo)."""
    ligacao, porta, _ = _no_novo("T")
    _apertar(ligacao, TECLA_Q)
    porta.falhar_em["dica"] = RuntimeError("a barra de status falhou")
    assert _apertar(ligacao, TECLA_Q) is True
    assert len(porta.mapa.commands) == 7 and porta.mapa.commands[1].enabled is True and porta.emissoes == [ROTULO_NOVO]
    assert porta.ultima_dica(temporaria=True) == tl.MENSAGEM_DO_ERRO_GRAVADO
    assert ligacao.editando() is False and porta.atalhos_suspensos is False


def test_confirmacao_que_estoura_depois_de_criar_o_comando_diz_que_a_mudanca_foi_gravada(runtime_log):
    """A6: a confirmação ativou o comando e avisou a janela, e só então a tabela falhou. O `remover_novo` da limpeza responde que não havia
    provisório (já foi confirmado), e a ligação conclui que a mudança foi gravada."""
    ligacao, porta, _ = _no_novo("T")
    _apertar(ligacao, TECLA_Q)
    porta.falhar_depois_de["confirmar_novo"] = RuntimeError("a tabela falhou depois")
    assert _apertar(ligacao, TECLA_Q) is True
    assert len(porta.mapa.commands) == 7 and porta.mapa.commands[1].enabled is True and porta.emissoes == [ROTULO_NOVO]
    assert porta.provisorio is None and ligacao.editando() is False
    assert porta.ultima_dica(temporaria=True) == tl.MENSAGEM_DO_ERRO_GRAVADO


def test_remover_que_estoura_no_cancelar_nao_escapa_e_nao_deixa_a_ligacao_achando_que_o_proximo_e_novo(runtime_log):
    """Se até a remoção falhar o provisório pode ficar (desativado, válido: o dono o apaga), mas a ligação não pode seguir tratando como "novo"
    a edição de um comando de verdade."""
    ligacao, porta, _ = _no_novo("T")
    porta.falhar_em["remover_novo"] = RuntimeError("a tabela travou")
    assert _apertar(ligacao, ESC) is True
    assert ligacao.editando() is False and ligacao._novo is False and any("a tabela travou" in linha for linha in runtime_log)
    del porta.falhar_em["remover_novo"]
    porta.provisorio = None            # (a porta falsa não tem como ficar com o provisório sem o `remover_novo` o ter pedido)
    porta.mapa.commands.pop(1)
    porta.selecionadas = [0]
    porta.esquecer()
    _digitar(ligacao, ENTER, Tecla("W", "w"), Tecla("W", "w"))
    assert porta.emissoes == ["Editar tecla"] and "confirmar_novo" not in porta.nomes() and "remover_novo" not in porta.nomes()
    assert porta.ultima_dica(temporaria=True) == "Tecla trocada para W. Ctrl+Z desfaz."


def test_o_aviso_de_erro_da_criacao_nao_herda_o_erro_de_uma_edicao_anterior(runtime_log):
    ligacao, porta, _ = _no_novo("T")
    porta.falhar_depois_de["confirmar_novo"] = RuntimeError("a tabela falhou depois")
    _digitar(ligacao, TECLA_Q, TECLA_Q)
    assert porta.ultima_dica(temporaria=True) == tl.MENSAGEM_DO_ERRO_GRAVADO
    del porta.falhar_depois_de["confirmar_novo"]
    porta.falhar_em["marcar"] = RuntimeError("na outra criação")
    porta.esquecer()
    _digitar(ligacao, INSERT, LETRA["T"])
    assert porta.ultima_dica(temporaria=True) == MENSAGEM_DO_ERRO, "a segunda criação não gravou nada: o aviso não pode herdar o 'gravada'"


def test_erro_na_criacao_com_a_remocao_tambem_falhando_nao_escapa_e_avisa(runtime_log):
    """A limpeza do erro é o último recurso: se até `remover_novo` estourar ali, nada escapa para o Qt, o log tem os dois e o dono é avisado."""
    ligacao, porta, _ = _no_seletor(selecionadas=(0,))
    porta.falhar_em["marcar"] = RuntimeError("falhou o marcar")
    porta.falhar_em["remover_novo"] = RuntimeError("falhou o remover")
    assert _apertar(ligacao, LETRA["T"]) is True
    assert ligacao.editando() is False and ligacao._novo is False and ligacao._controlador.estado == Estado.NAVEGANDO
    assert porta.ultima_dica(temporaria=True) == MENSAGEM_DO_ERRO
    assert any("falhou o marcar" in linha for linha in runtime_log) and any("falhou o remover" in linha for linha in runtime_log)
    assert len(porta.mapa.commands) == 7 and porta.provisorio is not None, "o provisório ficou (a remoção falhou), desativado e válido: o dono o apaga"
    del porta.falhar_em["marcar"], porta.falhar_em["remover_novo"]
    porta.provisorio = None            # (o dono o apagou)
    porta.mapa.commands.pop(1)
    porta.selecionadas = [0]
    porta.esquecer()
    _digitar(ligacao, INSERT, LETRA["T"], TECLA_Q, TECLA_Q)
    assert len(porta.mapa.commands) == 7 and porta.mapa.commands[1].enabled is True, "depois do erro duplo o Insert segue funcionando"


def test_erro_antes_de_ativar_o_comando_com_a_remocao_tambem_falhando_nao_diz_que_a_mudanca_foi_gravada(runtime_log):
    """A confirmação estoura ANTES de a janela ativar o comando e a remoção do provisório estoura também. Não há como saber o que ficou, mas nada indica que o
    comando foi criado (se ficou, está desativado e válido, e o dono o apaga): o aviso é o de "nada foi gravado", nunca o de "gravada"."""
    ligacao, porta, _ = _no_novo("T")
    porta.falhar_em["confirmar_novo"] = RuntimeError("a confirmação travou")
    porta.falhar_em["remover_novo"] = RuntimeError("a remoção travou")
    _digitar(ligacao, TECLA_Q, TECLA_Q)
    assert porta.ultima_dica(temporaria=True) == MENSAGEM_DO_ERRO
    assert any("a confirmação travou" in linha for linha in runtime_log) and any("a remoção travou" in linha for linha in runtime_log)
    assert ligacao.editando() is False and ligacao._novo is False and porta.emissoes == []
    assert len(porta.mapa.commands) == 7 and porta.mapa.commands[1].enabled is False, "o provisório ficou, desativado: nada foi criado"


def test_depois_de_confirmar_um_comando_novo_um_erro_qualquer_nao_e_tratado_como_erro_de_confirmacao(runtime_log):
    """A ligação só está "confirmando" durante a chamada de `confirmar_novo`. Se o estado sobrasse depois dela, o próximo erro, de qualquer edição, tentaria
    tirar um provisório que não existe e diria que a mudança foi gravada."""
    ligacao, porta, _ = _no_novo("T")
    _digitar(ligacao, TECLA_Q, TECLA_Q)
    assert porta.mapa.commands[1].enabled is True and porta.emissoes == [ROTULO_NOVO] and ligacao._confirmando is False
    porta.falhar_em["marcar"] = RuntimeError("falhou numa edição comum")
    porta.esquecer()
    assert _apertar(ligacao, ENTER) is True
    assert porta.ultima_dica(temporaria=True) == MENSAGEM_DO_ERRO
    assert "remover_novo" not in porta.nomes(), "não havia comando novo no ar: nada para remover"


# ---------------------------------------------------------------------------------------------- T3b-14: o comando novo nunca tem tempo nem espera
class ControladorQueAbreOEfeito(ControladorDeMentira):
    """Abre qualquer comando novo entregando à ligação o efeito que o teste quiser: prova que ela recusa o que o provisório não pode receber."""
    novo = False

    def abrir_novo(self, agora, linha):
        self.novo = True
        return Resposta(True, (self.efeito,))


@pytest.mark.parametrize("efeito", [te.AplicarTempo(1, 0.5), te.AplicarEspera(1, 0.5)], ids=["tempo", "espera"])
def test_tempo_e_espera_num_comando_novo_sao_um_erro_e_o_provisorio_sai(efeito, runtime_log):
    porta = PortaFalsa(_mapa(), selecionadas=(0,))
    ligacao = LigacaoDoTeclado(porta, relogio=FakeClock(0.0).monotonic, controlador=ControladorQueAbreOEfeito(efeito))
    antes = _foto_do_mapa(porta)
    _apertar(ligacao, INSERT)
    assert _apertar(ligacao, LETRA["T"]) is True
    assert _foto_do_mapa(porta) == antes and porta.provisorio is None and porta.emissoes == []
    assert not [c for c in porta.chamadas if c[0] in ("aplicar_tempo", "aplicar_espera")], "nenhuma gravação de tempo chegou à janela"
    assert porta.ultima_dica(temporaria=True) == MENSAGEM_DO_ERRO
    assert any("comando novo" in linha for linha in runtime_log), "o log diz por que"


@pytest.mark.parametrize("tipo", list(CANCELAMENTOS), ids=list(CANCELAMENTOS))
def test_nenhuma_tecla_leva_o_comando_novo_ao_tempo_nem_a_espera(tipo, sem_erro_do_teclado):
    """O tempo apertado e a espera se ajustam depois, no comando de verdade (T3b-14): Enter duplo, apóstrofo e setas, em qualquer ritmo, não os abrem."""
    letra, _ = CANCELAMENTOS[tipo]
    for ritmo in (0.0, 0.05, 0.2, 0.39, 0.5, 4.0):
        ligacao, porta, relogio = _no_novo(letra)
        for tecla in (ENTER, APOSTROFO, DIR, ESQ, CIMA, BAIXO, ENTER, ENTER, APOSTROFO):
            if not ligacao.editando():
                break   # o comando já foi criado (o botão, no primeiro Enter): dali em diante as teclas são as de um comando de verdade
            if tecla == APOSTROFO and ligacao._controlador.estado == Estado.TEXTO:
                continue   # o apóstrofo no editor de texto é texto, e o Qt o digita: a ligação nem o recebe
            relogio.advance(ritmo)
            _apertar(ligacao, tecla)
            assert ligacao._controlador.estado not in (Estado.TEMPO, Estado.ESPERA), (tipo, ritmo, tecla)
            if ligacao.editando():
                assert ligacao._controlador.novo is True, (tipo, ritmo, tecla)
        assert not [c for c in porta.chamadas if c[0] in ("aplicar_tempo", "aplicar_espera", "ligar_relogio")], (tipo, ritmo)
        criou = porta.emissoes == [ROTULO_NOVO]
        ligacao.descartar()
        assert ligacao.editando() is False and len(porta.mapa.commands) == (7 if criou else 6), (tipo, ritmo)
        assert criou == (tipo in ("tecla", "botao")), "o botão se cria no primeiro Enter (aceita o esquerdo) e a tecla no segundo Enter (o 7º e o 8º da fila); o texto e o programa esperam"


# ---------------------------------------------------------------------------------------------- nos mapas reais
POSICOES_NOS_MAPAS = ("primeira", "meio", "ultima", "nenhuma")


def _selecao_do_mapa(mapa, posicao):
    total = len(mapa.commands)
    return {"primeira": (0,), "meio": (total // 2,), "ultima": (total - 1,), "nenhuma": ()}[posicao]


@pytest.mark.parametrize("nome", NOMES_DOS_MAPAS, ids=IDS_DOS_MAPAS)
def test_nos_mapas_reais_criar_cada_tipo_pelo_teclado_acrescenta_um_comando_valido_onde_o_seletor_disse(legacy_maps, nome, sem_erro_do_teclado):
    for posicao in POSICOES_NOS_MAPAS:
        for letra in ("T", "M", "E", "A"):
            mapa = map_from_json(legacy_maps[nome])
            ligacao, porta, _ = _nova(mapa, _selecao_do_mapa(mapa, posicao))
            originais = _ids(porta)
            antes = _foto_do_mapa(porta)
            _apertar(ligacao, INSERT)
            numero = ligacao._seletor.numero
            assert porta.ultima_dica() == frase_do_seletor(numero), (nome, posicao)
            _apertar(ligacao, LETRA[letra])
            if letra == "T":
                _digitar(ligacao, TECLA_Q, TECLA_Q)
            elif letra == "M":
                _apertar(ligacao, ENTER)
            elif letra == "E":
                porta.editor = "oi"
                _apertar(ligacao, ENTER)
            else:
                ligacao.aplicativo_resolvido("calc")
            assert len(porta.mapa.commands) == len(originais) + 1, (nome, posicao, letra)
            novo = porta.mapa.commands[numero - 1]
            assert novo.id not in originais and novo.enabled is True and novo.type == TIPO_DA_LETRA[letra], (nome, posicao, letra)
            assert [i for i in _ids(porta) if i in originais] == originais, (nome, posicao, letra)
            assert [c.to_dict() for c in porta.mapa.commands if c.id in originais] == antes, "os comandos de antes não foram tocados"
            assert porta.mapa.validate() == [] and porta.emissoes == [ROTULO_NOVO] and ligacao.editando() is False


@pytest.mark.parametrize("nome", NOMES_DOS_MAPAS, ids=IDS_DOS_MAPAS)
def test_nos_mapas_reais_cancelar_a_criacao_deixa_o_mapa_identico(legacy_maps, nome, sem_erro_do_teclado):
    for posicao in POSICOES_NOS_MAPAS:
        for letra in ("T", "M", "E", "A"):
            mapa = map_from_json(legacy_maps[nome])
            ligacao, porta, _ = _nova(mapa, _selecao_do_mapa(mapa, posicao))
            antes, selecao = _foto_do_mapa(porta), list(porta.selecionadas)
            _digitar(ligacao, INSERT, LETRA[letra])
            assert len(porta.mapa.commands) == len(antes) + 1
            CANCELAR_POR_LETRA[letra](ligacao)
            assert _foto_do_mapa(porta) == antes, (nome, posicao, letra)
            assert porta.emissoes == [] and porta.provisorio is None and ligacao.editando() is False
            assert porta.selecionadas == selecao, "a seleção volta para onde estava"


# ---------------------------------------------------------------------------------------------- A8: gravar, desfazer ou trocar de mapa no meio da criação
# O provisório mora no mapa AO VIVO, desativado (T3b-4). Quem grava o mapa, guarda uma foto dele no histórico ou o troca no meio da criação o levaria
# junto: ao desfazer, o `MapHistory` põe o mapa ao vivo (com o provisório) na pilha do "refazer", e um Ctrl+Y depois traria de volta, e gravaria no
# arquivo, um comando fantasma. Por isso a janela cancela a criação ANTES de qualquer desses atos (ficha, emenda A8). A ligação oferece três coisas a
# ela: `criando_novo` (há criação no ar?), `cancelar_o_novo` (cancela, e só isso) e `reter_combinacao` (o filtro da tabela não deixa Ctrl+V, Ctrl+X...
# mexerem na lista com o provisório nela). A fiação na janela é provada em tests/static/test_ligacao_teclado.py e, com o Qt, em
# tests/gui/test_teclado_inserir_ponta_a_ponta.py.
CTRL_Z, CTRL_Y = Tecla("Z", "z", ctrl=True), Tecla("Y", "y", ctrl=True)
COMBINACOES_RETIDAS = [Tecla("V", "v", ctrl=True), Tecla("X", "x", ctrl=True), Tecla("C", "c", ctrl=True), Tecla("A", "a", ctrl=True),
                       Tecla("INSERT", ctrl=True), Tecla("DELETE", ctrl=True), Tecla("F4", alt=True), Tecla("Z", "z", alt=True),
                       Tecla("V", "v", ctrl=True, shift=True)]
# O que a tabela trata como desfazer/refazer é "Z/Y com Ctrl, com ou sem Shift e Alt" (command_editor.py): essas seguem, para a janela cancelar a criação.
COMBINACOES_QUE_SEGUEM = [CTRL_Z, CTRL_Y, Tecla("Z", "z", ctrl=True, shift=True), Tecla("Y", "y", ctrl=True, alt=True)]
NO_AR = ["seletor", "T", "M", "E", "A"]
IDS_NO_AR = ["seletor", "tecla", "botao", "texto", "aplicativo"]


def _com_a_criacao_no_ar(como, mapa=None, selecionadas=(0,)):
    """(ligação, porta) com a criação no ar de um jeito: o seletor aberto, ou o comando novo de um tipo (T, M, E, A) em edição."""
    if como == "seletor":
        ligacao, porta, _ = _no_seletor(selecionadas, mapa)
    else:
        ligacao, porta, _ = _no_novo(como, selecionadas, mapa)
    return ligacao, porta


def _nome_da_combinacao(tecla):
    return te.chave_da_tecla(tecla)


# ---- `criando_novo`: do seletor aberto até o fim da criação
@pytest.mark.parametrize("como", NO_AR, ids=IDS_NO_AR)
def test_criando_novo_e_verdadeiro_com_o_seletor_aberto_e_com_o_comando_novo_em_edicao(como, sem_erro_do_teclado):
    ligacao, _ = _com_a_criacao_no_ar(como)
    assert ligacao.criando_novo() is True


def test_criando_novo_e_falso_navegando_e_numa_edicao_de_comando_que_ja_existe(sem_erro_do_teclado):
    ligacao, porta, _ = _nova(selecionadas=(TECLA,))
    assert ligacao.criando_novo() is False
    _apertar(ligacao, ENTER)
    assert ligacao.editando() is True and ligacao.capturando() is True, "a edição da tecla de um comando que já existe está aberta"
    assert ligacao.criando_novo() is False, "o provisório só existe na criação: editar um comando de verdade não é criar"
    assert porta.provisorio is None


# como a criação acaba: (id, onde ela estava, o ato que a termina)
FINS_DA_CRIACAO = [
    ("confirma", "T", lambda ligacao, porta: _digitar(ligacao, TECLA_Q, TECLA_Q)),
    ("esc_na_edicao", "E", lambda ligacao, porta: _apertar(ligacao, ESC)),
    ("descarte_da_edicao", "M", lambda ligacao, porta: ligacao.selecao_mudou()),
    ("janela_do_programa_fechada", "A", lambda ligacao, porta: ligacao.aplicativo_resolvido(None)),
    ("esc_no_seletor", "seletor", lambda ligacao, porta: _apertar(ligacao, ESC)),
    ("b_no_seletor", "seletor", lambda ligacao, porta: _apertar(ligacao, LETRA["B"])),
    ("foco_perdido_no_seletor", "seletor", lambda ligacao, porta: ligacao.perdeu_foco()),
]


@pytest.mark.parametrize("onde, acabar", [(f[1], f[2]) for f in FINS_DA_CRIACAO], ids=[f[0] for f in FINS_DA_CRIACAO])
def test_criando_novo_volta_a_ser_falso_quando_a_criacao_acaba_de_qualquer_jeito(onde, acabar, sem_erro_do_teclado):
    ligacao, porta = _com_a_criacao_no_ar(onde)
    assert ligacao.criando_novo() is True
    acabar(ligacao, porta)
    assert ligacao.criando_novo() is False and ligacao.editando() is False and porta.provisorio is None


def test_criando_novo_volta_a_ser_falso_depois_de_um_erro_no_meio_da_criacao(runtime_log):
    ligacao, porta = _com_a_criacao_no_ar("T")
    porta.falhar_em["aplicar_alvo"] = RuntimeError("a gravação estourou")
    _digitar(ligacao, TECLA_Q, TECLA_Q)
    assert any("a gravação estourou" in linha for linha in runtime_log)
    assert ligacao.criando_novo() is False and ligacao.editando() is False


def test_criando_novo_e_verdadeiro_dentro_de_criar_novo(sem_erro_do_teclado):
    """O Qt pode nos chamar de volta de dentro de `criar_novo` (o provisório já está no mapa e a edição ainda não abriu): ali também há criação."""
    ligacao, porta, _ = _no_seletor()
    vistos = []
    porta.ao_criar = lambda: vistos.append(ligacao.criando_novo())
    _apertar(ligacao, LETRA["T"])
    assert vistos == [True] and ligacao.criando_novo() is True


# ---- `cancelar_o_novo`
def test_cancelar_o_novo_sem_criacao_nao_faz_nada_e_diz_que_nao_havia(sem_erro_do_teclado):
    ligacao, porta, _ = _nova(selecionadas=(0,))
    antes = _foto(porta, ligacao)
    assert ligacao.cancelar_o_novo() is False
    assert _foto(porta, ligacao) == antes and porta.leituras == [] and porta.emissoes == []


def test_cancelar_o_novo_deixa_em_paz_a_edicao_de_um_comando_que_ja_existe(sem_erro_do_teclado):
    """Só o comando NOVO é provisório: a edição da tecla de um comando de verdade segue (e o desfazer da janela age como sempre, descartando-a)."""
    ligacao, porta, _ = _nova(selecionadas=(TECLA,))
    _apertar(ligacao, ENTER)
    antes = _foto(porta, ligacao)
    assert ligacao.cancelar_o_novo() is False
    assert _foto(porta, ligacao) == antes and ligacao.editando() is True and porta.atalhos_suspensos is True


def test_cancelar_o_novo_com_o_seletor_aberto_faz_o_mesmo_que_o_esc(sem_erro_do_teclado):
    ligacao, porta, _ = _no_seletor(selecionadas=(2,))
    antes = _foto_do_mapa(porta)
    assert ligacao.cancelar_o_novo() is True
    assert porta.chamadas == [("dica", DICA_NAVEGANDO, 0.0), ("dica", CANCELADO, 6.0)], "como o Esc: a dica da navegação volta e a frase diz que nada foi criado"
    assert ligacao.editando() is False and ligacao.criando_novo() is False
    assert _foto_do_mapa(porta) == antes and porta.provisorio is None and porta.emissoes == [] and porta.selecionadas == [2]
    porta.esquecer()
    assert _apertar(ligacao, LETRA["T"]) is False, "o seletor fechou: a letra segue o caminho dela"
    assert porta.chamadas == [] and porta.leituras == []


@pytest.mark.parametrize("letra", ["T", "M", "E", "A"])
def test_cancelar_o_novo_em_edicao_faz_o_mesmo_que_o_cancelamento_do_dono(letra, sem_erro_do_teclado):
    """A mesma criação, cancelada de dois jeitos: pelo dono (Esc, ou fechar a janela do programa) e por `cancelar_o_novo`. As chamadas à janela são as
    mesmas, na mesma ordem: a marca sai, o provisório sai, a dica da navegação volta e a frase diz que nada foi criado (uma vez só)."""
    pelo_dono, porta_do_dono, _ = _nova(selecionadas=(0,))
    _digitar(pelo_dono, INSERT, LETRA[letra])
    porta_do_dono.esquecer()
    CANCELAR_POR_LETRA[letra](pelo_dono)
    esperado = list(porta_do_dono.chamadas)
    assert ("remover_novo",) in esperado and ("dica", CANCELADO, 6.0) in esperado, "(o que o dono faz é o que se compara)"
    ligacao, porta, _ = _nova(selecionadas=(0,))
    antes = _foto_do_mapa(porta)
    _digitar(ligacao, INSERT, LETRA[letra])
    assert len(porta.mapa.commands) == 7
    porta.esquecer()
    assert ligacao.cancelar_o_novo() is True
    assert porta.chamadas == esperado
    assert [c for c in porta.chamadas if c[0] == "dica" and c[2] > 0] == [("dica", CANCELADO, 6.0)], "a frase aparece uma vez só"
    assert _foto_do_mapa(porta) == antes and porta.selecionadas == [0] and porta.provisorio is None and porta.emissoes == []
    assert ligacao.editando() is False and ligacao.criando_novo() is False
    assert porta.atalhos_suspensos is False and porta.relogio_ligado is False


def test_cancelar_o_novo_uma_segunda_vez_diz_que_nao_havia_mais(sem_erro_do_teclado):
    ligacao, porta = _com_a_criacao_no_ar("E")
    assert ligacao.cancelar_o_novo() is True
    porta.esquecer()
    assert ligacao.cancelar_o_novo() is False and porta.chamadas == []


def test_depois_de_cancelar_o_novo_a_edicao_de_um_comando_de_verdade_continua_sendo_comum(sem_erro_do_teclado):
    """Como depois do B e do Esc: a ligação não pode ficar achando que há comando novo no ar. Se ficasse, a próxima edição, de um comando de verdade,
    seria gravada como a de um provisório (sem a frase, com o passo do histórico errado) e acabaria REMOVIDA em vez de acabada."""
    ligacao, porta = _com_a_criacao_no_ar("T")
    ligacao.cancelar_o_novo()
    porta.esquecer()
    _digitar(ligacao, ENTER, Tecla("W", "w"), Tecla("W", "w"))
    assert porta.emissoes == ["Editar tecla"] and porta.ultima_dica(temporaria=True) == "Tecla trocada para W. Ctrl+Z desfaz."
    assert not {"criar_novo", "confirmar_novo", "remover_novo"} & set(porta.nomes())


def test_depois_de_cancelar_o_novo_um_comando_novo_pode_ser_criado_de_novo(sem_erro_do_teclado):
    ligacao, porta = _com_a_criacao_no_ar("seletor")
    ligacao.cancelar_o_novo()
    porta.esquecer()
    _digitar(ligacao, INSERT, LETRA["T"], TECLA_Q, TECLA_Q)
    assert porta.emissoes == [ROTULO_NOVO] and porta.mapa.commands[1].enabled is True and porta.provisorio is None
    assert porta.ultima_dica(temporaria=True) == _criado(2, "tecla Q")


def test_cancelar_o_novo_dentro_de_criar_novo_remove_o_provisorio_e_a_edicao_nao_abre(sem_erro_do_teclado):
    ligacao, porta, _ = _no_seletor(selecionadas=(0,))
    antes = _foto_do_mapa(porta)
    respostas = []
    porta.ao_criar = lambda: respostas.append(ligacao.cancelar_o_novo())
    assert _apertar(ligacao, LETRA["T"]) is True
    assert respostas == [True]
    assert porta.chamadas == [("criar_novo", K), ("remover_novo",), ("dica", DICA_NAVEGANDO, 0.0), ("dica", CANCELADO, 6.0)]
    assert _foto_do_mapa(porta) == antes and porta.provisorio is None and ligacao.editando() is False and porta.atalhos_suspensos is False


def test_cancelar_o_novo_durante_a_confirmacao_e_um_nada(sem_erro_do_teclado):
    """A confirmação AVISA a janela (`map_changed`), e a janela cancela a criação antes de gravar: nesse instante o comando já é de verdade. Cancelar tem
    de ser um nada: se removesse o provisório, a confirmação apagaria o próprio comando que está criando."""
    ligacao, porta = _com_a_criacao_no_ar("T")
    _apertar(ligacao, TECLA_Q)
    respostas = []
    porta.ao_confirmar = lambda: respostas.append(ligacao.cancelar_o_novo())
    _apertar(ligacao, TECLA_Q)
    assert respostas == [False]
    assert porta.mapa.commands[1].enabled is True and porta.emissoes == [ROTULO_NOVO] and porta.provisorio is None
    assert "remover_novo" not in porta.nomes()
    assert porta.ultima_dica(temporaria=True) == _criado(2, "tecla Q")


def test_cancelar_o_novo_durante_a_gravacao_de_um_comando_que_ja_existe_e_um_nada(sem_erro_do_teclado):
    """A gravação de uma edição comum também AVISA a janela, que cancela a criação antes de gravar: não há criação, e a edição termina normalmente."""
    ligacao, porta, _ = _nova(selecionadas=(TECLA,))
    respostas = []
    porta.ao_aplicar = lambda: respostas.append(ligacao.cancelar_o_novo())
    _digitar(ligacao, ENTER, Tecla("W", "w"), Tecla("W", "w"))
    assert respostas == [False] and porta.emissoes == ["Editar tecla"]
    assert porta.ultima_dica(temporaria=True) == "Tecla trocada para W. Ctrl+Z desfaz."


def test_cancelar_o_novo_com_a_remocao_estourando_nao_deixa_a_excecao_escapar(runtime_log):
    ligacao, porta = _com_a_criacao_no_ar("T")
    porta.falhar_em["remover_novo"] = RuntimeError("a tabela travou")
    assert ligacao.cancelar_o_novo() is True, "havia criação: foi cancelada, mesmo que a limpeza tenha falhado"
    assert ligacao.editando() is False and ligacao.criando_novo() is False and any("a tabela travou" in linha for linha in runtime_log)
    assert porta.ultima_dica(temporaria=True) == MENSAGEM_DO_ERRO


@pytest.mark.parametrize("nome", NOMES_DOS_MAPAS, ids=IDS_DOS_MAPAS)
def test_nos_mapas_reais_cancelar_o_novo_deixa_o_mapa_identico(legacy_maps, nome, sem_erro_do_teclado):
    for posicao in POSICOES_NOS_MAPAS:
        for como in NO_AR:
            mapa = map_from_json(legacy_maps[nome])
            antes = [comando.to_dict() for comando in mapa.commands]
            ligacao, porta = _com_a_criacao_no_ar(como, mapa, _selecao_do_mapa(mapa, posicao))
            assert (len(mapa.commands) == len(antes)) == (como == "seletor"), "o seletor não cria nada; os outros já puseram o provisório"
            assert ligacao.cancelar_o_novo() is True, (nome, posicao, como)
            assert _foto_do_mapa(porta) == antes, (nome, posicao, como)
            assert porta.emissoes == [] and porta.provisorio is None and ligacao.editando() is False and ligacao.criando_novo() is False
            assert porta.mapa.validate() == []


# ---- `reter_combinacao`: o filtro da tabela não deixa Ctrl/Alt + tecla mexerem na lista com o provisório nela
@pytest.mark.parametrize("como", NO_AR, ids=IDS_NO_AR)
@pytest.mark.parametrize("tecla", COMBINACOES_RETIDAS, ids=[_nome_da_combinacao(t) for t in COMBINACOES_RETIDAS])
def test_com_a_criacao_no_ar_as_combinacoes_de_ctrl_e_alt_sao_retidas(como, tecla, sem_erro_do_teclado):
    """Ctrl+V colaria os comandos da área de transferência ao lado do provisório e Ctrl+X o recortaria: a tabela não pode ver essas teclas enquanto a
    criação está no ar. (O texto do editor em linha não passa por aqui: o foco dele é do editor, não da tabela.)"""
    ligacao, porta = _com_a_criacao_no_ar(como)
    porta.esquecer()
    assert ligacao.reter_combinacao(tecla) is True
    assert porta.chamadas == [] and porta.leituras == [], "perguntar não mexe em nada"


@pytest.mark.parametrize("como", NO_AR, ids=IDS_NO_AR)
@pytest.mark.parametrize("tecla", COMBINACOES_QUE_SEGUEM, ids=[_nome_da_combinacao(t) for t in COMBINACOES_QUE_SEGUEM])
def test_ctrl_z_e_ctrl_y_nao_sao_retidos_porque_quem_os_trata_e_a_janela(como, tecla, sem_erro_do_teclado):
    """Desfazer e refazer chegam à janela (`_undo_map`, `_redo_map`), que cancela a criação em vez de mexer no histórico. Com o desfazer SEM nada para
    desfazer (o botão desativado: o atalho não dispara) a tecla vem à tabela, e o filtro tem de deixá-la seguir, senão o Ctrl+Z cancelaria só às vezes."""
    ligacao, _ = _com_a_criacao_no_ar(como)
    assert ligacao.reter_combinacao(tecla) is False


def test_sem_criacao_no_ar_nenhuma_combinacao_e_retida(sem_erro_do_teclado):
    ligacao, porta, _ = _nova(selecionadas=(0,))
    for tecla in COMBINACOES_RETIDAS + COMBINACOES_QUE_SEGUEM:
        assert ligacao.reter_combinacao(tecla) is False, _nome_da_combinacao(tecla)
    _apertar(ligacao, ENTER)   # a edição de um comando que já existe também não conta
    for tecla in COMBINACOES_RETIDAS:
        assert ligacao.reter_combinacao(tecla) is False, _nome_da_combinacao(tecla)


@pytest.mark.parametrize("como", NO_AR, ids=IDS_NO_AR)
def test_a_tecla_sem_ctrl_nem_alt_nunca_e_retida_por_reter_combinacao(como, sem_erro_do_teclado):
    """As teclas comuns são da `tecla_pressionada` (que decide por estado); `reter_combinacao` só fala das combinações."""
    ligacao, _ = _com_a_criacao_no_ar(como)
    for tecla in (LETRA["T"], ENTER, ESC, Tecla("V", "v"), Tecla("DELETE"), Tecla("V", "V", shift=True), INSERT, Tecla("INSERT", shift=True), Tecla("SPACE", " ")):
        assert ligacao.reter_combinacao(tecla) is False, te.chave_da_tecla(tecla)


def test_reter_combinacao_nao_muda_o_efeito_de_tecla_pressionada_nas_combinacoes(sem_erro_do_teclado):
    """Quem retém é o filtro da janela; `tecla_pressionada` segue deixando Ctrl/Alt + tecla para o Qt (regra da T3a, provada acima em outros testes)."""
    for como in NO_AR:
        ligacao, porta = _com_a_criacao_no_ar(como)
        for tecla in COMBINACOES_RETIDAS + COMBINACOES_QUE_SEGUEM:
            porta.esquecer()
            assert _apertar(ligacao, tecla) is False and porta.chamadas == [], (como, _nome_da_combinacao(tecla))
        assert ligacao.criando_novo() is True


# ---- A8c (T4b-8): o toque do Ctrl (ou do Alt) sozinho, que antecede a letra de uma combinação, NÃO fica como proposta na captura de uma tecla
# Até o T3b isto era um LIMITE CONHECIDO, descrito (e não corrigido) por testes `test_limite_conhecido_*`: o teclado de verdade manda o toque do Ctrl sozinho antes da letra
# de uma combinação (o `Tecla` do próprio Ctrl vem com `ctrl=False`: teclado_teclas.py), a captura de uma tecla o propunha como a tecla CTRL (T2: Ctrl, Alt e Shift são
# teclas válidas de um comando) e o toque do Ctrl da combinação SEGUINTE, "a mesma tecla de novo", o CONFIRMAVA. Agora a janela conta à ligação, com `combinacao_chegou`,
# que a letra com Ctrl e/ou Alt chegou (antes de perguntar `reter_combinacao`, que continua só respondendo), e a proposta que era só o modificador é retirada. Quem quer o
# Ctrl como a tecla do comando o aperta duas vezes, sem combinação no meio.
CTRL_C = Tecla("C", "c", ctrl=True)
MODIFICADORES_E_COMBINACOES = [("CTRL", Tecla("V", "v", ctrl=True)), ("ALT", Tecla("Z", "z", alt=True)), ("ALTGR", Tecla("Q", "q", ctrl=True, alt=True))]
IDS_DOS_MODIFICADORES = ["ctrl", "alt", "altgr"]


@pytest.mark.parametrize("modificador, combinacao", MODIFICADORES_E_COMBINACOES, ids=IDS_DOS_MODIFICADORES)
def test_o_modificador_que_antecede_a_combinacao_e_retirado_e_o_da_combinacao_seguinte_nao_o_confirma(modificador, combinacao, sem_erro_do_teclado):
    ligacao, porta, _ = _nova(selecionadas=(0,))
    antes = _foto_do_mapa(porta)
    _digitar(ligacao, INSERT, LETRA["T"])   # a criação de uma tecla no ar, o provisório no mapa
    sozinho = Tecla(modificador)
    for numero in (1, 2, 3):
        porta.esquecer()
        assert _apertar(ligacao, sozinho) is True, f"a combinação nº {numero}: o modificador sozinho é uma tecla da captura"
        assert porta.chamadas == [("propor_tecla", modificador), ("bip",), ("dica", dica_do_estado(Estado.TECLA, proposta=modificador, novo=True), 0.0)]
        porta.esquecer()
        ligacao.combinacao_chegou(combinacao)
        assert porta.chamadas == [("mostrar_valor", ""), ("dica", dica_do_estado(Estado.TECLA, novo=True), 0.0)], "a proposta sai: o valor some e a dica volta a pedir a tecla"
        porta.esquecer()
        assert ligacao.reter_combinacao(combinacao) is True and ligacao.criando_novo() is True, "a letra com o modificador segue retida (A8)"
        assert porta.chamadas == [] and porta.leituras == [], "perguntar não mexe em nada"
    assert ligacao._controlador.estado == Estado.TECLA and ligacao._controlador.proposta == ""
    assert porta.de("aplicar_alvo") == [] and porta.de("confirmar_novo") == [] and porta.emissoes == [], "nada foi confirmado"
    assert ligacao.criando_novo() is True and ligacao.editando() is True, "a captura segue aberta, esperando a tecla do comando novo"
    _apertar(ligacao, ESC)
    assert ligacao.criando_novo() is False and _foto_do_mapa(porta) == antes, "o Esc cancela e não sobra nada"


@pytest.mark.parametrize("modificador, combinacao", MODIFICADORES_E_COMBINACOES, ids=IDS_DOS_MODIFICADORES)
def test_depois_da_retirada_a_captura_aceita_outra_tecla_e_a_cria(modificador, combinacao, sem_erro_do_teclado):
    ligacao, porta, _ = _nova(selecionadas=(0,))
    _digitar(ligacao, INSERT, LETRA["T"], Tecla(modificador))
    ligacao.combinacao_chegou(combinacao)
    porta.esquecer()
    _digitar(ligacao, TECLA_Q, TECLA_Q)
    comando = porta.mapa.commands[1]
    assert (comando.type, comando.target, comando.enabled) == (K, "Q", True) and porta.emissoes == [ROTULO_NOVO]
    assert porta.chamadas[-2:] == [("dica", _criado(2, "tecla Q"), 6.0), ("suspender_atalhos", False)]


@pytest.mark.parametrize("modificador", ["CTRL", "ALT"])
def test_o_modificador_apertado_duas_vezes_sem_combinacao_continua_sendo_a_tecla_do_comando(modificador, sem_erro_do_teclado):
    """A regra que NÃO mudou: quem quer o Ctrl (ou o Alt) como a tecla do comando o aperta duas vezes, sem nenhuma combinação no meio."""
    ligacao, porta, _ = _nova(selecionadas=(0,))
    antes = _foto_do_mapa(porta)
    _digitar(ligacao, INSERT, LETRA["T"])
    porta.esquecer()
    assert _apertar(ligacao, Tecla(modificador)) is True
    assert [chamada[0] for chamada in porta.chamadas] == ["propor_tecla", "bip", "dica"]
    porta.esquecer()
    assert _apertar(ligacao, Tecla(modificador)) is True
    assert porta.chamadas == [("aplicar_alvo", 1, modificador, ROTULO_NOVO), ("desmarcar",), ("confirmar_novo", ROTULO_NOVO), ("dica", DICA_NAVEGANDO, 0.0),
                              ("dica", _criado(2, f"tecla {modificador}"), 6.0), ("suspender_atalhos", False)]
    comando = porta.mapa.commands[1]
    assert (comando.type, comando.target, comando.enabled) == (K, modificador, True) and porta.emissoes == [ROTULO_NOVO]
    assert porta.mapa.validate() == [], "o comando CTRL/ALT é válido no modelo"
    assert [c.to_dict() for c in porta.mapa.commands if c.id != comando.id] == antes, "os outros comandos não foram tocados"


def test_na_edicao_da_tecla_de_um_comando_que_ja_existe_o_ctrl_da_combinacao_tambem_e_retirado(sem_erro_do_teclado):
    """A captura de uma tecla é a mesma desde o T2/T3a, com ou sem comando novo: Ctrl+C (que a tabela trata como copiar) deixava o Ctrl proposto, e o Ctrl da próxima
    combinação trocava a tecla do comando, de E para CTRL. Agora a proposta sai a cada combinação e o comando segue com a tecla E."""
    ligacao, porta, _ = _nova(selecionadas=(0,))
    assert porta.mapa.commands[0].type == K and porta.mapa.commands[0].target == "E"
    antes = _foto_do_mapa(porta)
    _digitar(ligacao, ENTER)
    assert ligacao._controlador.estado == Estado.TECLA
    for numero in (1, 2):
        porta.esquecer()
        assert _apertar(ligacao, Tecla("CTRL")) is True, f"a combinação nº {numero}: o toque do Ctrl é uma proposta"
        assert [chamada[0] for chamada in porta.chamadas] == ["propor_tecla", "bip", "dica"]
        porta.esquecer()
        ligacao.combinacao_chegou(CTRL_C)
        assert porta.chamadas == [("mostrar_valor", ""), ("dica", dica_do_estado(Estado.TECLA), 0.0)]
        assert ligacao.reter_combinacao(CTRL_C) is False, "sem criação no ar a combinação segue para a tabela"
        assert _apertar(ligacao, CTRL_C) is False, "e o Ctrl+C é da janela, como sempre"
    assert porta.de("aplicar_alvo") == [] and porta.emissoes == [] and _foto_do_mapa(porta) == antes
    _apertar(ligacao, ESC)
    assert ligacao.editando() is False and _foto_do_mapa(porta) == antes


def test_o_modificador_de_uma_combinacao_que_nao_chegou_a_ser_digitada_ainda_confirma_se_vier_de_novo(sem_erro_do_teclado):
    """Só a combinação que CHEGA retira a proposta. Um Ctrl, um Ctrl: o dono quis o Ctrl (nenhuma letra veio no meio)."""
    ligacao, porta, _ = _nova(selecionadas=(0,))
    _digitar(ligacao, ENTER, Tecla("CTRL"), Tecla("CTRL"))
    assert porta.mapa.commands[0].target == "CTRL" and ligacao.editando() is False


def _no_estado(nome):
    """(ligação, porta) em cada situação em que `combinacao_chegou` não tem nada a retirar."""
    caminhos = {"parado": (0, ()), "seletor": (0, (INSERT,)), "captura": (0, (ENTER,)), "captura com F": (0, (ENTER, Tecla("F"))),
                "captura com Shift": (0, (ENTER, Tecla("SHIFT"))), "texto": (TEXTO, (ENTER,)), "botao": (BOTAO, (ENTER,)), "programa": (PROGRAMA, (ENTER,)),
                "tempo": (TECLA, (ENTER, ENTER)), "espera": (TECLA, (APOSTROFO,))}
    linha, teclas = caminhos[nome]
    ligacao, porta, _ = _nova(selecionadas=(linha,))
    _digitar(ligacao, *teclas)
    porta.esquecer()
    return ligacao, porta


SITUACOES_SEM_MODIFICADOR = ["parado", "seletor", "captura", "captura com F", "captura com Shift", "texto", "botao", "programa", "tempo", "espera"]


@pytest.mark.parametrize("situacao", SITUACOES_SEM_MODIFICADOR)
def test_sem_modificador_proposto_a_combinacao_nao_toca_em_nada(situacao, sem_erro_do_teclado):
    ligacao, porta = _no_estado(situacao)
    antes = _foto(porta, ligacao)
    for tecla in (CTRL_C, Tecla("V", "v", ctrl=True), Tecla("Z", "z", alt=True), Tecla("Q", "q", ctrl=True, alt=True), Tecla("T", "T", ctrl=True, shift=True)):
        ligacao.combinacao_chegou(tecla)
        assert porta.chamadas == [] and porta.leituras == [], (situacao, te.chave_da_tecla(tecla))
    assert _foto(porta, ligacao) == antes


@pytest.mark.parametrize("tecla", [Tecla("V", "v"), Tecla("V", "V", shift=True), ENTER, ESC, Tecla("CTRL"), Tecla("ALT"), Tecla("SHIFT"), Tecla("", ",")],
                         ids=["v", "shift+v", "enter", "esc", "ctrl", "alt", "shift", "virgula"])
def test_uma_tecla_sem_ctrl_nem_alt_nao_e_combinacao_mesmo_com_o_ctrl_proposto(tecla, sem_erro_do_teclado):
    ligacao, porta, _ = _nova(selecionadas=(0,))
    _digitar(ligacao, ENTER, Tecla("CTRL"))
    porta.esquecer()
    ligacao.combinacao_chegou(tecla)
    assert porta.chamadas == [] and porta.leituras == [] and ligacao._controlador.proposta == "CTRL"


@pytest.mark.parametrize("metodo", ["mostrar_valor", "dica"])
def test_erro_ao_retirar_a_proposta_descarta_a_edicao_e_avisa_como_qualquer_outro(metodo, runtime_log):
    """T3-13: a retirada é mais um efeito da porta; se ela falha a edição não fica presa e a exceção não sai (nada foi gravado, a tabela volta ao normal)."""
    ligacao, porta, _ = _nova(selecionadas=(0,))
    _digitar(ligacao, ENTER, Tecla("CTRL"))
    antes = _foto_do_mapa(porta)
    porta.falhar_em[metodo] = RuntimeError(f"falhou {metodo} de propósito")
    ligacao.combinacao_chegou(CTRL_C)
    assert ligacao.editando() is False and ligacao._controlador.estado == Estado.NAVEGANDO and ligacao._controlador.proposta == ""
    assert _foto_do_mapa(porta) == antes, "nada foi gravado"
    assert porta.ultima_dica() == MENSAGEM_DO_ERRO
    assert any(f"falhou {metodo} de propósito" in linha for linha in runtime_log), "o erro vai para o log do Studio"
    assert porta.relogio_ligado is False and porta.atalhos_suspensos is False, "mesmo com erro, os atalhos de automação voltam"


# ---------------------------------------------------------------------------------------------- a varredura
TECLAS_DA_VARREDURA = [INSERT, INSERT, INSERT, LETRA["T"], LETRA["M"], LETRA["E"], LETRA["A"], LETRA["B"], TECLA_Q, Tecla("Z", "z"),
                       ENTER, ENTER, ESC, ESC, ESQ, DIR, CIMA, BAIXO, APOSTROFO, F2, SHIFT_ENTER, Tecla("TAB"), Tecla("SHIFT"),
                       Tecla("T", "T", shift=True), Tecla("Z", "z", ctrl=True), Tecla("INSERT", shift=True), Tecla("SPACE", " ")]
# (A8c, T4b-8) o que a varredura com combinações junta ao sorteio: os modificadores sozinhos (que a captura propõe) e as teclas que a janela conta com `combinacao_chegou`,
# umas com Ctrl e/ou Alt (retiram a proposta do modificador) e outras sem (não são combinação e não podem retirar nada)
MODIFICADORES_DA_VARREDURA = [Tecla("CTRL"), Tecla("ALT"), Tecla("ALTGR")]
COMBINACOES_DA_VARREDURA = [CTRL_C, Tecla("V", "v", ctrl=True), Tecla("Z", "z", alt=True), Tecla("Q", "q", ctrl=True, alt=True), Tecla("SHIFT", ctrl=True),
                            Tecla("T", "T", ctrl=True, shift=True), Tecla("V", "v"), Tecla("V", "V", shift=True), ENTER, Tecla("CTRL")]
METODOS_QUE_FALHAM = ["dica", "marcar", "desmarcar", "abrir_texto", "abrir_aplicativo", "mostrar_valor", "propor_tecla", "bip", "aplicar_alvo",
                      "aplicar_texto", "aplicar_tempo", "aplicar_espera", "criar_novo", "confirmar_novo", "abrir_barra_de_novo",
                      "abrir_barra_lateral", "editar_celula", "fechar_editor"]
ROTULOS_POSSIVEIS = {ROTULO_NOVO, "Editar tecla", "Editar botão", "Editar programa", "Editar texto", "Editar tempo apertado", "Editar espera"}


def _varrer(seed: int, passos: int, com_falhas: bool, com_cancelamento: bool = False, com_combinacoes: bool = False) -> int:
    """`com_cancelamento` (A8) junta ao sorteio o `cancelar_o_novo` e confere, depois de cada passo, o que a janela precisa dele. `com_combinacoes` (A8c) junta os
    toques do Ctrl, do Alt e do AltGr sozinhos e o `combinacao_chegou`, e confere que ele retira a proposta do modificador quando a tecla é uma combinação e que
    não toca na porta quando não há o que retirar. Desligados, o sorteio é o de sempre (as sequências das varreduras que já existiam não mudam). Devolve quantas
    vezes o `combinacao_chegou` retirou uma proposta."""
    azar = random.Random(seed)
    ligacao, porta, relogio = _nova(selecionadas=(0,))
    originais = _ids(porta)
    retiradas = 0

    def combinacao(tecla) -> int:
        """Conta à ligação que `tecla` chegou e confere o que a A8c promete; devolve 1 se havia uma proposta de modificador para retirar."""
        tinha, chamadas = ligacao._controlador.proposta, len(porta.chamadas)
        ligacao.combinacao_chegou(tecla)
        if tinha in ("CTRL", "ALT", "ALTGR") and (tecla.ctrl or tecla.alt):
            assert ligacao._controlador.proposta == "", f"a combinação {te.chave_da_tecla(tecla)} não retirou a proposta {tinha}"
            return 1
        assert len(porta.chamadas) == chamadas, "sem modificador proposto (ou sem combinação) a tecla não toca na porta"
        return 0

    for _ in range(passos):
        antes_das_chamadas = len(porta.chamadas)
        era_novo = ligacao._novo or ligacao._controlador.novo or ligacao._seletor.aberto
        sorte = azar.random()
        if com_falhas and azar.random() < 0.05:
            if azar.random() < 0.15:
                porta.falhar_depois_de[azar.choice(["criar_novo", "confirmar_novo"])] = RuntimeError("depois")
            else:
                porta.falhar_em[azar.choice(METODOS_QUE_FALHAM)] = RuntimeError("antes")
        if sorte < 0.55:
            if com_combinacoes and azar.random() < 0.2:   # o par do teclado de verdade: o modificador sozinho e, logo depois, a tecla que o usa
                if ligacao._controlador.estado != Estado.TECLA and azar.random() < 0.7:   # a retirada só acontece na captura de uma tecla, e o sorteio quase nunca
                    porta.selecionadas, porta.ancora, porta.atual = [0], None, -1         # está nela (medido: 1 par em 10): abre a captura da tecla da linha 0
                    ligacao.selecao_mudou()
                    ligacao.tecla_pressionada(ENTER)
                ligacao.tecla_pressionada(azar.choice(MODIFICADORES_DA_VARREDURA))
                retiradas += combinacao(azar.choice(COMBINACOES_DA_VARREDURA))
            else:
                ligacao.tecla_pressionada(azar.choice(TECLAS_DA_VARREDURA + (MODIFICADORES_DA_VARREDURA if com_combinacoes else [])), repeticao=azar.random() < 0.1)
        elif sorte < 0.60:
            ligacao.tecla_solta(azar.choice(["LEFT", "RIGHT", "INSERT", "T", "ENTER"]))
        elif sorte < 0.65:
            ligacao.tique()
        elif sorte < 0.71:
            ligacao.aplicativo_resolvido(azar.choice([None, "msedge.exe", "", "notepad.exe"]))
        elif sorte < 0.78:
            metodo = azar.choice(["selecao_mudou", "perdeu_foco", "descartar", "ganhou_foco"] + (["cancelar_o_novo"] if com_cancelamento else [])
                                 + (["combinacao_chegou"] * 3 if com_combinacoes else []))
            if metodo == "combinacao_chegou":
                retiradas += combinacao(azar.choice(COMBINACOES_DA_VARREDURA))
            elif metodo == "cancelar_o_novo":
                no_ar = ligacao.criando_novo()
                chamadas = len(porta.chamadas)
                assert ligacao.cancelar_o_novo() is no_ar, "devolve se havia criação no ar"
                if no_ar:
                    assert not ligacao.criando_novo() and not ligacao.editando() and porta.provisorio is None or com_falhas
                else:
                    assert len(porta.chamadas) == chamadas, "sem criação no ar, cancelar não faz nada"
            else:
                getattr(ligacao, metodo)()
        elif sorte < 0.84:
            relogio.advance(azar.choice([0.0, 0.05, 0.2, 0.5, 4.0]))
        elif sorte < 0.90:
            porta.editor = azar.choice(["", "abc", "olá mundo"])
        else:
            total = len(porta.mapa.commands)
            porta.selecionadas = sorted(azar.sample(range(total), k=min(total, azar.choice([0, 1, 1, 1, 2]))))
            porta.ancora, porta.atual = azar.choice([None, 0, 3]), azar.choice([-1, 0, 2])
            ligacao.selecao_mudou()
        porta.falhar_em.clear()
        porta.falhar_depois_de.clear()
        # ---- o que vale depois de CADA passo
        assert (not ligacao._controlador.novo) or ligacao._controlador.estado in (Estado.TECLA, Estado.TEXTO, Estado.APLICATIVO, Estado.BOTAO)
        novas = [c[0] for c in porta.chamadas[antes_das_chamadas:]]
        if era_novo:
            assert "aplicar_tempo" not in novas and "aplicar_espera" not in novas, "T3b-14: o comando novo não recebe tempo nem espera"
    # ---- o fim: descartar o que sobrou e conferir que nada ficou para trás
    ligacao.descartar()
    assert ligacao.editando() is False and ligacao._novo is False and ligacao._controlador.estado == Estado.NAVEGANDO
    assert porta.provisorio is None, "nenhum comando provisório sobra"
    assert all(comando.enabled for comando in porta.mapa.commands), "nenhum comando desativado sobra: o provisório só existe durante a edição"
    criados = porta.emissoes.count(ROTULO_NOVO)
    assert len(porta.mapa.commands) == len(originais) + criados
    assert [i for i in _ids(porta) if i in originais] == originais, "os comandos que já havia continuam, na mesma ordem"
    assert porta.mapa.validate() == []
    assert set(porta.emissoes) <= ROTULOS_POSSIVEIS
    assert porta.atalhos_suspensos is False and porta.relogio_ligado is False
    # ---- e a ligação segue viva: um comando novo ainda se cria
    porta.selecionadas, porta.ancora, porta.atual = [0], None, -1
    _digitar(ligacao, INSERT, LETRA["T"], TECLA_Q, TECLA_Q)
    assert len(porta.mapa.commands) == len(originais) + criados + 1 and porta.provisorio is None
    return retiradas


@pytest.mark.parametrize("seed", range(6))
def test_varredura_de_teclas_e_descartes_sem_falhas_nao_deixa_nada_para_tras(seed, sem_erro_do_teclado):
    _varrer(seed, 400, com_falhas=False)


@pytest.mark.parametrize("seed", range(6))
def test_varredura_de_teclas_descartes_e_falhas_nao_deixa_nada_para_tras_nem_deixa_a_excecao_escapar(seed, runtime_log):
    _varrer(1000 + seed, 400, com_falhas=True)


@pytest.mark.parametrize("seed", range(6))
def test_varredura_com_cancelamentos_da_criacao_nao_deixa_nada_para_tras(seed, sem_erro_do_teclado):
    """A8: o `cancelar_o_novo` sorteado no meio das teclas, dos descartes e do relógio devolve se havia criação, deixa tudo limpo quando havia e não faz
    nada quando não havia."""
    _varrer(2000 + seed, 400, com_falhas=False, com_cancelamento=True)


@pytest.mark.parametrize("seed", range(6))
def test_varredura_com_cancelamentos_e_falhas_nao_deixa_nada_para_tras_nem_deixa_a_excecao_escapar(seed, runtime_log):
    _varrer(3000 + seed, 400, com_falhas=True, com_cancelamento=True)


@pytest.mark.parametrize("seed", range(6))
def test_varredura_com_combinacoes_retira_so_o_modificador_proposto_e_nao_deixa_nada_para_tras(seed, sem_erro_do_teclado):
    """A8c: o `combinacao_chegou` sorteado no meio das teclas, dos modificadores sozinhos, dos descartes e do relógio retira a proposta do Ctrl/Alt/AltGr quando a
    tecla é uma combinação e não toca na porta nos outros casos. A conta de retiradas garante que o sorteio chega ao caso (uma varredura que nunca o encontra não
    prova nada)."""
    assert _varrer(4000 + seed, 400, com_falhas=False, com_combinacoes=True) >= 1


@pytest.mark.parametrize("seed", range(6))
def test_varredura_com_combinacoes_e_falhas_nao_deixa_nada_para_tras_nem_deixa_a_excecao_escapar(seed, runtime_log):
    assert _varrer(5000 + seed, 400, com_falhas=True, com_combinacoes=True) >= 1, "a varredura com falhas também precisa chegar à retirada"
