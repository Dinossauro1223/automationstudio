"""A lista de atalhos do teclado (F1), a dica "texto (tecla)" dos botões e o som de confirmação (automationstudio/atalhos_do_teclado.py): lógica
pura, sem Qt e sem relógio.

Ficha: md/FICHA_TECLADO_T4B_25_9.md (decisões T4b-1 a T4b-9 e a tabela da seção 4). Aqui se prova, sem janela:

- quais linhas a lista tem e o que cada uma diz: a tabela `ESPERADO` é, palavra por palavra, o que o usuário lê ao apertar F1;
- que cada tecla que o controlador da edição trata (`TECLAS_DO_ESTADO`) está numa linha da lista, e só numa (uma tecla nova no controlador sem
  linha aqui reprova este arquivo);
- que o que vem de outro módulo (os rótulos das teclas, as letras do Insert, as teclas das guias, a frase de cada estado da edição, as teclas de
  controle e a ordem delas) é LIDO de lá na hora e não copiado: mudar a fonte muda a lista;
- que a tecla de controle mostrada é a que o plano de ativação REGISTROU (uma vazia, inválida ou repetida não é prometida);
- o HTML da lista (tudo o que o usuário digitou sai escapado), a dica "texto (tecla)", a regra de quando o F1 abre a lista e a opção do som.

O que depende do Qt (o diálogo, o filtro de eventos, o balão que o Qt mostra, a caixa de seleção) é provado em tests/gui/test_atalhos_janela.py,
só no Actions; a prova de que cada linha é verdade, em tests/unit/test_atalhos_provas.py.
"""
from __future__ import annotations

import ast
import dataclasses
import itertools
import pathlib
import types
from html.parser import HTMLParser

import pytest

from automationstudio import ativacao, teclado_edicao, teclado_foco, teclado_novo
from automationstudio import atalhos_do_teclado as ad
from automationstudio.ativacao import montar_plano
from automationstudio.core import InputType
from automationstudio.teclado_edicao import Estado, Tecla, dica_do_estado
from automationstudio.teclado_novo import frase_do_seletor

PADRAO = {"emergency": "F12", "pause": "F9", "resume": "F10", "record_toggle": "F8", "record_cancel": "F11"}  # as teclas de controle de fábrica

# O texto da lista, linha por linha: (chave, teclas, o que faz). É a tabela que o dono lê e aprova.
ESPERADO = [
    # ---- Em qualquer lugar da janela
    ("janela.f1", "F1", "mostra esta lista (F1, Esc ou Enter a fecham)"),
    ("janela.config", "Ctrl+,", "abre as Configurações"),
    ("janela.desfazer", "Ctrl+Z", "desfaz a última alteração do mapa"),
    ("janela.refazer", "Ctrl+Y", "refaz a alteração desfeita"),
    ("janela.esc", "Esc", "fecha a barra lateral aberta ou volta à tela anterior; numa edição pelo teclado, cancela a edição"),
    ("janela.tab", "Tab e Shift+Tab", "vão ao controle seguinte e ao anterior (o foco aparece como uma borda destacada)"),
    ("janela.botao", "Espaço ou Enter", "acionam o botão que está com o foco"),
    # ---- Lista de comandos (com o foco nela)
    ("lista.setas", "↑ ↓ ← →", "↑ ↓ mudam de comando; ← → mudam de célula (a que o F2 edita)"),
    ("lista.enter", "Enter", "edita o conteúdo do comando (a tecla, o texto, o aplicativo ou o botão do mouse)"),
    ("lista.shift_enter", "Shift+Enter", "abre os detalhes do comando na barra lateral"),
    ("lista.f2", "F2", "edita a célula atual"),
    ("lista.apostrofo", "'", "edita a espera antes do comando"),
    ("lista.insert", "Insert",
     "cria um comando novo depois do selecionado; em seguida: T tecla  ·  M mouse (clique)  ·  E escrever texto  ·  A aplicativo  ·  "
     "B barra lateral (mover, rolar, esperar)  ·  Esc cancela"),
    ("lista.delete", "Delete", "exclui os comandos selecionados"),
    ("lista.ctrl_a", "Ctrl+A", "seleciona todos os comandos"),
    ("lista.ctrl_c", "Ctrl+C", "copia os comandos selecionados"),
    ("lista.ctrl_x", "Ctrl+X", "recorta os comandos selecionados"),
    ("lista.ctrl_v", "Ctrl+V", "cola os comandos copiados depois do selecionado"),
    ("lista.tab", "Tab e Shift+Tab", "saem da lista para o controle seguinte e o anterior (a célula atual não muda)"),
    # ---- Editando pelo teclado
    ("edicao.tecla", "qualquer tecla",
     "ao editar a tecla: a tecla apertada vira a proposta; apertá-la de novo confirma, outra tecla troca a proposta e Esc cancela "
     "(para gravar o próprio Esc, aperte Shift+Esc)"),
    ("edicao.texto", "Enter Esc", "ao editar o texto: digite o texto; Enter confirma; Esc cancela"),
    ("edicao.botao", "← → Enter Esc", "ao editar o botão do mouse: ← → trocam o botão; Enter confirma; Esc cancela"),
    ("edicao.tempo", "← → Enter Esc '",
     "ao editar o tempo apertado: ← → mudam o tempo apertado (segure para acelerar); Enter aceita; Esc descarta; ' vai para a espera"),
    ("edicao.espera", "← → Enter Esc",
     "ao editar a espera: ← → mudam a espera antes deste comando (segure para acelerar); Enter aceita; Esc descarta"),
    ("edicao.enter_duplo", "Enter, Enter",
     "ao editar a tecla ou o botão do mouse: dois Enter seguidos (em até 0,4 s) abrem o tempo apertado do comando"),
    # ---- Configurações
    ("config.guias", "← → Home End", "trocam de guia (com o foco na faixa de guias)"),
    ("config.entrar", "↓", "entra na página da guia"),
    ("config.tab", "Tab e Shift+Tab", "percorrem a faixa de guias, os campos da página e os botões do rodapé, na ordem em que aparecem"),
    # ---- Teclas globais (as de fábrica)
    ("globais.emergency", "F12", "parar tudo agora"),
    ("globais.pause", "F9", "pausar automação"),
    ("globais.resume", "F10", "continuar automação"),
    ("globais.record_toggle", "F8", "iniciar/finalizar gravação"),
    ("globais.record_cancel", "F11", "cancelar gravação"),
    ("globais.automacao", "a tecla de cada automação",
     "inicia a automação, se ela estiver ativada; a mesma tecla a para (a de cada automação está em “Tecla para iniciar/parar”)"),
]
IDS = [chave for chave, _teclas, _faz in ESPERADO]
NOTA_DAS_GLOBAIS = "Valem também com o programa em segundo plano. Para mudar uma tecla: Configurações → Controles."
NOTA_SEM_GLOBAIS = "Indisponíveis neste computador: a leitura global do teclado (pynput) não está funcionando."
TITULOS = [("janela", "Em qualquer lugar da janela"), ("lista", "Lista de comandos (com o foco nela)"), ("edicao", "Editando pelo teclado"),
           ("config", "Configurações"), ("globais", "Teclas globais")]


def _linhas(secoes) -> dict[str, ad.Linha]:
    return {linha.chave: linha for secao in secoes for linha in secao.linhas}


def _globais(secoes) -> list[ad.Linha]:
    return [linha for secao in secoes for linha in secao.linhas if linha.chave.startswith("globais.")]


# ================================================================================================ o texto da lista
def test_a_tabela_esperada_tem_34_linhas_de_chaves_distintas():
    assert len(ESPERADO) == 34 and len(set(IDS)) == 34


def test_as_cinco_secoes_na_ordem():
    assert [(s.chave, s.titulo) for s in ad.secoes(PADRAO)] == TITULOS


def test_as_linhas_na_ordem_e_com_o_texto_da_tabela():
    assert [(l.chave, l.teclas, l.faz) for s in ad.secoes(PADRAO) for l in s.linhas] == ESPERADO


@pytest.mark.parametrize("chave, teclas, faz", ESPERADO, ids=IDS)
def test_cada_linha_diz_o_que_a_tabela_espera(chave, teclas, faz):
    linha = _linhas(ad.secoes(PADRAO))[chave]
    assert (linha.teclas, linha.faz) == (teclas, faz)


def test_a_chave_de_cada_linha_comeca_pela_chave_da_secao():
    for secao in ad.secoes(PADRAO):
        assert secao.linhas, secao.chave
        assert all(linha.chave.startswith(secao.chave + ".") for linha in secao.linhas), secao.chave


def test_nenhum_texto_e_vazio_nem_tem_espaco_nas_pontas_nem_quebra_de_linha():
    for secao in ad.secoes(PADRAO):
        for texto in (secao.titulo, secao.nota, *(t for l in secao.linhas for t in (l.teclas, l.faz))):
            assert texto == texto.strip() and "\n" not in texto, (secao.chave, texto)
        assert secao.titulo and all(l.teclas and l.faz for l in secao.linhas), secao.chave


def test_so_as_teclas_globais_tem_nota_e_e_a_que_diz_que_valem_em_segundo_plano():
    notas = {s.chave: s.nota for s in ad.secoes(PADRAO)}
    assert notas == {"janela": "", "lista": "", "edicao": "", "config": "", "globais": NOTA_DAS_GLOBAIS}


def test_secoes_e_linhas_sao_imutaveis_e_a_chamada_nao_mexe_no_argumento():
    antes = dict(PADRAO)
    secoes = ad.secoes(PADRAO)
    assert PADRAO == antes
    assert isinstance(secoes, tuple) and all(isinstance(s.linhas, tuple) for s in secoes)
    with pytest.raises(dataclasses.FrozenInstanceError):
        secoes[0].titulo = "outro"
    with pytest.raises(dataclasses.FrozenInstanceError):
        secoes[0].linhas[0].teclas = "outra"
    assert ad.secoes(dict(PADRAO)) == secoes  # pura: o mesmo argumento, a mesma lista


# ================================================================================================ as teclas globais
def test_sem_o_gerenciador_de_teclas_globais_a_secao_fica_sem_linhas_e_diz_por_que():
    secoes = ad.secoes(None)
    globais = secoes[-1]
    assert (globais.chave, globais.linhas, globais.nota) == ("globais", (), NOTA_SEM_GLOBAIS)
    assert [(l.chave, l.teclas, l.faz) for s in secoes[:-1] for l in s.linhas] == [e for e in ESPERADO if not e[0].startswith("globais.")]


def test_com_o_gerenciador_e_sem_nenhuma_tecla_registrada_as_cinco_dizem_sem_tecla():
    globais = {l.chave: l.teclas for l in _globais(ad.secoes({}))}
    assert globais == {"globais.emergency": ad.SEM_TECLA, "globais.pause": ad.SEM_TECLA, "globais.resume": ad.SEM_TECLA,
                       "globais.record_toggle": ad.SEM_TECLA, "globais.record_cancel": ad.SEM_TECLA,
                       "globais.automacao": "a tecla de cada automação"}
    assert ad.SEM_TECLA == "(sem tecla)"


def test_so_a_tecla_que_falta_diz_sem_tecla_e_as_outras_seguem_como_registradas():
    teclas = {l.chave: l.teclas for l in _globais(ad.secoes({"emergency": "Ctrl+Shift+Alt+1", "record_toggle": "F8"}))}
    assert teclas["globais.emergency"] == "Ctrl+Shift+Alt+1" and teclas["globais.record_toggle"] == "F8"
    assert teclas["globais.pause"] == teclas["globais.resume"] == teclas["globais.record_cancel"] == ad.SEM_TECLA


@pytest.mark.parametrize("valor", ["", "   ", None, 12, ["F9"]], ids=["vazia", "so-espacos", "none", "numero", "lista"])
def test_valor_que_nao_e_uma_tecla_escrita_conta_como_sem_tecla(valor):
    linhas = _linhas(ad.secoes({**PADRAO, "pause": valor}))
    assert linhas["globais.pause"].teclas == ad.SEM_TECLA
    assert linhas["globais.emergency"].teclas == "F12"


def test_a_tecla_registrada_aparece_do_jeito_que_foi_escrita_sem_os_espacos_das_pontas():
    linhas = _linhas(ad.secoes({**PADRAO, "pause": "  ctrl+shift+P  "}))
    assert linhas["globais.pause"].teclas == "ctrl+shift+P"


def test_a_automacao_nao_depende_de_nenhuma_tecla_de_controle():
    com, sem = _linhas(ad.secoes(PADRAO))["globais.automacao"], _linhas(ad.secoes({}))["globais.automacao"]
    assert com == sem


def test_as_teclas_globais_seguem_a_ordem_e_os_rotulos_da_ativacao_lidos_na_hora(monkeypatch):
    monkeypatch.setattr(ativacao, "ORDEM_CONTROLE", ("pause", "emergency"))
    monkeypatch.setitem(ativacao.ROTULOS_CONTROLE, "pause", "Pausa já")
    globais = _globais(ad.secoes(PADRAO))
    assert [(l.chave, l.teclas, l.faz) for l in globais[:2]] == [("globais.pause", "F9", "pausa já"), ("globais.emergency", "F12", "parar tudo agora")]
    assert [l.chave for l in globais] == ["globais.pause", "globais.emergency", "globais.automacao"]


# ================================================================================================ as teclas de controle que o plano registrou
def _registradas(controles, mapas=None, estados=None):
    return ad.teclas_de_controle(montar_plano(mapas or {}, estados or {}, controles).registros)


def test_as_teclas_de_controle_de_fabrica_estao_todas_registradas():
    assert _registradas(PADRAO) == PADRAO


def test_a_tecla_registrada_e_a_que_o_usuario_escreveu_sem_os_espacos_das_pontas():
    assert _registradas({**PADRAO, "pause": "  Ctrl+Shift+Alt+1 "})["pause"] == "Ctrl+Shift+Alt+1"


SEM_A_PAUSA = {chave: tecla for chave, tecla in PADRAO.items() if chave != "pause"}


@pytest.mark.parametrize("controles, esperado", [({}, {}), ({**PADRAO, "pause": ""}, SEM_A_PAUSA), ({**PADRAO, "pause": "   "}, SEM_A_PAUSA),
                                                 ({**PADRAO, "pause": "+"}, SEM_A_PAUSA)], ids=["nenhuma", "vazia", "so-espacos", "invalida"])
def test_a_tecla_vazia_ou_invalida_nao_aparece_como_registrada(controles, esperado):
    assert _registradas(controles) == esperado


def test_a_tecla_repetida_fica_so_com_quem_chegou_primeiro_na_ordem_dos_controles():
    registradas = _registradas({**PADRAO, "emergency": "F9", "pause": "F9"})
    assert registradas["emergency"] == "F9" and "pause" not in registradas  # a parada de emergência vem primeiro: ninguém a engole


def test_a_tecla_de_automacao_nunca_entra_nem_tira_a_do_controle():
    registradas = _registradas(PADRAO, {"Mapa": "F5", "Outro": "F9"}, {"Mapa": "sempre", "Outro": "sempre"})
    assert registradas == PADRAO  # F5 é de um mapa; F9 também, mas o controle tem prioridade (e o mapa fica sem ela)


def test_so_as_teclas_de_controle_conhecidas_voltam_e_na_chave_de_configuracao():
    registradas = _registradas(PADRAO)
    assert set(registradas) == set(ativacao.ORDEM_CONTROLE)
    assert ad.teclas_de_controle([]) == {}


def test_a_lista_usa_so_o_que_o_plano_registrou():
    registradas = _registradas({**PADRAO, "pause": "+"})
    linhas = _linhas(ad.secoes(registradas))
    assert linhas["globais.pause"].teclas == ad.SEM_TECLA and linhas["globais.emergency"].teclas == "F12"


# ================================================================================================ cada tecla do controlador, numa linha só
def _pares_do_controlador() -> set[tuple[Estado, str]]:
    return {(estado, chave) for estado, chaves in teclado_edicao.TECLAS_DO_ESTADO.items() for chave in chaves}


def test_cada_tecla_do_controlador_esta_numa_linha_da_lista_e_so_numa():
    cobertas = [par for secao in ad.secoes(PADRAO) for linha in secao.linhas for par in linha.cobre]
    assert len(cobertas) == len(set(cobertas)), "uma tecla do controlador está em duas linhas"
    assert set(cobertas) == _pares_do_controlador()


def test_a_tabela_do_controlador_ainda_e_a_que_a_lista_descreve():
    # Se o controlador ganhar uma tecla num estado, o teste acima exige uma linha; este fixa o que a lista descreve hoje.
    assert teclado_edicao.TECLAS_DO_ESTADO == {
        Estado.NAVEGANDO: ("ENTER", "SHIFT+ENTER", "F2", "'"), Estado.TECLA: ("*",), Estado.TEXTO: ("ENTER", "ESC"), Estado.APLICATIVO: (),
        Estado.BOTAO: ("LEFT", "RIGHT", "ENTER", "ESC"), Estado.TEMPO: ("LEFT", "RIGHT", "ENTER", "ESC", "'"),
        Estado.ESPERA: ("LEFT", "RIGHT", "ENTER", "ESC"),
    }


def test_so_as_linhas_do_controlador_tem_teclas_cobertas_e_cada_uma_na_secao_certa():
    por_linha = {l.chave: l.cobre for s in ad.secoes(PADRAO) for l in s.linhas if l.cobre}
    assert por_linha == {
        "lista.enter": ((Estado.NAVEGANDO, "ENTER"),), "lista.shift_enter": ((Estado.NAVEGANDO, "SHIFT+ENTER"),),
        "lista.f2": ((Estado.NAVEGANDO, "F2"),), "lista.apostrofo": ((Estado.NAVEGANDO, "'"),),
        "edicao.tecla": ((Estado.TECLA, "*"),),
        "edicao.texto": ((Estado.TEXTO, "ENTER"), (Estado.TEXTO, "ESC")),
        "edicao.botao": tuple((Estado.BOTAO, c) for c in ("LEFT", "RIGHT", "ENTER", "ESC")),
        "edicao.tempo": tuple((Estado.TEMPO, c) for c in ("LEFT", "RIGHT", "ENTER", "ESC", "'")),
        "edicao.espera": tuple((Estado.ESPERA, c) for c in ("LEFT", "RIGHT", "ENTER", "ESC")),
    }


def test_as_teclas_de_cada_linha_do_controlador_sao_os_rotulos_das_teclas_que_ela_cobre():
    for secao in ad.secoes(PADRAO):
        for linha in secao.linhas:
            if linha.cobre:
                assert linha.teclas == " ".join(ad.rotulo_da_tecla(chave) for _estado, chave in linha.cobre), linha.chave


# ================================================================================================ o que vem de outro módulo é lido na hora
def test_os_rotulos_das_teclas_vem_do_controlador_na_hora(monkeypatch):
    monkeypatch.setitem(teclado_edicao.ROTULOS, "ENTER", "Return")
    monkeypatch.setitem(teclado_edicao.ROTULOS, "LEFT", "Esq")
    monkeypatch.setitem(teclado_edicao.ROTULOS, "SHIFT+ENTER", "Shift+Return")
    monkeypatch.setitem(teclado_edicao.ROTULOS, "F2", "Função 2")
    monkeypatch.setitem(teclado_edicao.ROTULOS, "'", "apóstrofo")
    linhas = _linhas(ad.secoes(PADRAO))
    assert linhas["lista.enter"].teclas == "Return" and linhas["lista.shift_enter"].teclas == "Shift+Return"
    assert linhas["lista.f2"].teclas == "Função 2" and linhas["lista.apostrofo"].teclas == "apóstrofo"
    assert linhas["edicao.texto"].teclas == "Return Esc"
    assert linhas["edicao.botao"].teclas == "Esq → Return Esc"
    assert linhas["edicao.tempo"].teclas == "Esq → Return Esc apóstrofo"
    assert linhas["edicao.espera"].teclas == "Esq → Return Esc"
    assert linhas["edicao.enter_duplo"].teclas == "Return, Return"


@pytest.mark.parametrize("chave, rotulo", [("*", "qualquer tecla"), ("HOME", "Home"), ("END", "End"), ("UP", "↑"), ("DOWN", "↓"),
                                           ("PAGEUP", "Page Up"), ("PAGEDOWN", "Page Down"), ("ENTER", "Enter"), ("ESC", "Esc"),
                                           ("LEFT", "←"), ("RIGHT", "→"), ("SHIFT+ENTER", "Shift+Enter"), ("F2", "F2"), ("'", "'"),
                                           ("INSERT", "INSERT")],
                         ids=["qualquer", "home", "end", "up", "down", "pageup", "pagedown", "enter", "esc", "left", "right", "shift-enter", "f2", "apostrofo",
                              "sem-rotulo-fica-o-nome"])
def test_o_rotulo_de_cada_tecla(chave, rotulo):
    assert ad.rotulo_da_tecla(chave) == rotulo


def test_o_rotulo_do_controlador_vale_mais_que_o_da_lista(monkeypatch):
    monkeypatch.setitem(teclado_edicao.ROTULOS, "HOME", "Início")
    assert ad.rotulo_da_tecla("HOME") == "Início"


def test_as_letras_do_insert_vem_do_seletor_na_hora(monkeypatch):
    novo = teclado_novo.TipoDoNovo("Z", InputType.WAIT, "esperar um pouco")
    monkeypatch.setattr(teclado_novo, "TIPOS", teclado_novo.TIPOS + (novo,))
    monkeypatch.setattr(teclado_novo, "LETRA_DA_BARRA_LATERAL", "Q")
    monkeypatch.setattr(teclado_novo, "ROTULO_DA_BARRA_LATERAL", "painel do lado")
    faz = _linhas(ad.secoes(PADRAO))["lista.insert"].faz
    assert "A aplicativo  ·  Z esperar um pouco  ·  Q painel do lado  ·  Esc cancela" in faz
    assert "B barra lateral" not in faz


def test_o_insert_diz_as_mesmas_opcoes_que_o_seletor_escreve_na_barra_de_status():
    opcoes = frase_do_seletor(1).split(":  ", 1)[1]
    assert _linhas(ad.secoes(PADRAO))["lista.insert"].faz.endswith(opcoes)


@pytest.mark.parametrize("janela, texto", [(0.4, "0,4"), (1.0, "1"), (0.75, "0,75"), (2, "2")], ids=["quatro-decimos", "um", "tres-quartos", "dois"])
def test_a_janela_do_enter_duplo_e_lida_do_controlador_na_hora(monkeypatch, janela, texto):
    monkeypatch.setattr(teclado_edicao, "JANELA_ENTER_DUPLO", janela)
    assert f"(em até {texto} s)" in _linhas(ad.secoes(PADRAO))["edicao.enter_duplo"].faz


@pytest.mark.parametrize("chave, estado, campo", [("edicao.texto", Estado.TEXTO, "o texto"), ("edicao.botao", Estado.BOTAO, "o botão do mouse"),
                                                  ("edicao.tempo", Estado.TEMPO, "o tempo apertado"), ("edicao.espera", Estado.ESPERA, "a espera")],
                         ids=["texto", "botao", "tempo", "espera"])
def test_o_que_a_lista_diz_na_edicao_e_a_dica_da_barra_de_status_do_mesmo_estado(chave, estado, campo):
    dica = dica_do_estado(estado).replace("  ·  ", "; ")
    assert _linhas(ad.secoes(PADRAO))[chave].faz == f"ao editar {campo}: {dica[0].lower()}{dica[1:]}"


def test_a_frase_de_cada_estado_e_lida_do_controlador_na_hora(monkeypatch):
    monkeypatch.setattr(teclado_edicao, "dica_do_estado", lambda estado, *a, **k: "Frase nova  ·  outra parte")
    linhas = _linhas(ad.secoes(PADRAO))
    for chave, campo in (("edicao.texto", "o texto"), ("edicao.botao", "o botão do mouse"), ("edicao.tempo", "o tempo apertado"), ("edicao.espera", "a espera")):
        assert linhas[chave].faz == f"ao editar {campo}: frase nova; outra parte"


def test_as_teclas_das_guias_vem_do_modulo_do_foco_na_hora(monkeypatch):
    monkeypatch.setattr(teclado_foco, "TECLA_PRIMEIRA", "PAGEUP")
    monkeypatch.setattr(teclado_foco, "TECLA_ENTRAR", "UP")
    linhas = _linhas(ad.secoes(PADRAO))
    assert linhas["config.guias"].teclas == "← → Page Up End" and linhas["config.entrar"].teclas == "↑"


def test_as_teclas_de_janela_vem_da_tabela_unica(monkeypatch):
    assert dict(ad.ATALHOS_DE_JANELA) == {"janela.config": "Ctrl+,", "janela.desfazer": "Ctrl+Z", "janela.refazer": "Ctrl+Y"}
    monkeypatch.setattr(ad, "ATALHOS_DE_JANELA", {"janela.config": "Ctrl+.", "janela.desfazer": "Ctrl+Shift+Z", "janela.refazer": "Ctrl+Shift+Y"})
    linhas = _linhas(ad.secoes(PADRAO))
    assert (linhas["janela.desfazer"].teclas, linhas["janela.config"].teclas, linhas["janela.refazer"].teclas) == ("Ctrl+Shift+Z", "Ctrl+.", "Ctrl+Shift+Y")


def test_a_tecla_da_lista_e_uma_so_na_linha_no_tutorial_e_na_regra_do_f1(monkeypatch):
    monkeypatch.setattr(ad, "TECLA_DA_LISTA", "F10")
    assert _linhas(ad.secoes(PADRAO))["janela.f1"].teclas == "F10"
    assert _linhas(ad.secoes(PADRAO))["janela.f1"].faz == "mostra esta lista (F10, Esc ou Enter a fecham)"
    assert ad.dica_do_tutorial("❔ Tutorial") == "❔ Tutorial (F10 mostra os atalhos do teclado)"
    assert ad.f1_abre_a_lista(Tecla("F10"), False, True, False) is True and ad.f1_abre_a_lista(Tecla("F1"), False, True, False) is False


# ================================================================================================ o HTML da lista
class _Leitor(HTMLParser):
    """Lê o HTML da lista de volta: (título, nota, [(teclas, faz)]) de cada seção, e todas as marcas que apareceram."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.secoes: list[tuple[str, str, list[tuple[str, str]]]] = []
        self.tags: set[str] = set()
        self._em: str | None = None
        self._texto: list[str] = []
        self._celulas: list[str] = []

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag)
        if tag in ("h3", "p", "td"):
            self._em, self._texto = tag, []
        elif tag == "tr":
            self._celulas = []

    def handle_data(self, data):
        if self._em:
            self._texto.append(data)

    def handle_endtag(self, tag):
        texto = "".join(self._texto)
        if tag == "h3":
            self.secoes.append((texto, "", []))
            self._em = None
        elif tag == "p":
            titulo, _nota, linhas = self.secoes[-1]
            self.secoes[-1] = (titulo, texto, linhas)
            self._em = None
        elif tag == "td":
            self._celulas.append(texto)
            self._em = None
        elif tag == "tr":
            assert len(self._celulas) == 2, self._celulas
            self.secoes[-1][2].append((self._celulas[0], self._celulas[1]))


def _ler(html: str) -> _Leitor:
    leitor = _Leitor()
    leitor.feed(html)
    leitor.close()
    return leitor


def test_o_html_traz_cada_secao_com_titulo_nota_e_linhas_na_ordem():
    secoes = ad.secoes(PADRAO)
    html = ad.html_da_lista(secoes)
    assert _ler(html).secoes == [(s.titulo, s.nota, [(l.teclas, l.faz) for l in s.linhas]) for s in secoes]
    # a nota e a tabela só existem onde há o que mostrar (o leitor acima não distingue uma nota vazia nem uma tabela sem linhas)
    assert html.count("<p>") == sum(1 for s in secoes if s.nota) and html.count("<table") == sum(1 for s in secoes if s.linhas)


def test_o_html_da_secao_sem_linhas_so_tem_titulo_e_nota():
    secoes = ad.secoes(None)
    html = ad.html_da_lista(secoes)
    assert _ler(html).secoes[-1] == ("Teclas globais", NOTA_SEM_GLOBAIS, [])
    assert html.count("<table") == 4 and html.rstrip().endswith(f"<p>{NOTA_SEM_GLOBAIS}</p>")  # a seção sem linhas fica sem tabela


def test_o_html_sem_secoes_e_vazio_e_nao_quebra():
    assert _ler(ad.html_da_lista(())).secoes == []


@pytest.mark.parametrize("perigosa", ['<script>alert("x")</script>', "Ctrl+<b>&amp;</b>", "a & b", "'\"<>", "&lt;i&gt;"],
                         ids=["script", "negrito-e-entidade", "e-comercial", "aspas-e-sinais", "entidade-ja-escrita"])
def test_o_html_escapa_o_que_o_usuario_digitou_na_tecla_de_controle(perigosa):
    html = ad.html_da_lista(ad.secoes({**PADRAO, "pause": perigosa}))
    lido = _ler(html)
    assert (perigosa, "pausar automação") in lido.secoes[-1][2]  # o que o usuário digitou volta idêntico: nada virou marca
    assert lido.tags <= {"h3", "p", "table", "tr", "td", "b"}, lido.tags
    assert perigosa not in html  # e no HTML ele está escrito com as entidades (todo exemplo aqui tem um "<" ou um "&")


def test_o_html_escapa_titulo_nota_teclas_e_o_que_ela_faz():
    hostil = ad.Secao("x", "<b>título</b> & Cia", (ad.Linha("x.a", "<i>tecla</i> &", "faz <u>isto</u> & aquilo"),), "nota <s>riscada</s> &amp; mais")
    lido = _ler(ad.html_da_lista([hostil]))
    assert lido.secoes == [("<b>título</b> & Cia", "nota <s>riscada</s> &amp; mais", [("<i>tecla</i> &", "faz <u>isto</u> & aquilo")])]
    assert lido.tags <= {"h3", "p", "table", "tr", "td", "b"}, lido.tags


def test_o_html_escapa_tambem_o_que_vem_da_frase_do_controlador(monkeypatch):
    monkeypatch.setattr(teclado_edicao, "dica_do_estado", lambda estado, *a, **k: "Veja <i>isto</i> & aquilo")
    lido = _ler(ad.html_da_lista(ad.secoes(PADRAO)))
    fazeres = [faz for _titulo, _nota, linhas in lido.secoes for _teclas, faz in linhas if faz.startswith("ao editar o texto")]
    assert fazeres == ["ao editar o texto: veja <i>isto</i> & aquilo"] and "i" not in lido.tags


def test_o_html_so_usa_marcas_que_o_qt_entende_e_nenhuma_cor_fixa():
    html = ad.html_da_lista(ad.secoes(PADRAO))
    lido = _ler(html)
    assert lido.tags <= {"h3", "p", "table", "tr", "td", "b"}, lido.tags
    assert "color" not in html and "style" not in html and "<font" not in html  # as cores são as do tema (claro ou escuro)


def test_o_html_nao_acrescenta_espaco_nem_quebra_de_linha_dentro_das_celulas():
    for _titulo, _nota, linhas in _ler(ad.html_da_lista(ad.secoes(PADRAO))).secoes:
        for teclas, faz in linhas:
            assert teclas == teclas.strip() and faz == faz.strip() and "\n" not in teclas + faz


# ================================================================================================ a dica "texto (tecla)"
DICAS = [
    ("↶ Desfazer", "Ctrl+Z", "↶ Desfazer (Ctrl+Z)"),
    ("↷ Refazer", "Ctrl+Y", "↷ Refazer (Ctrl+Y)"),
    ("↶ Desfazer: Editar espera", "Ctrl+Z", "↶ Desfazer: Editar espera (Ctrl+Z)"),
    ("Iniciar gravação", "F8", "Iniciar gravação (F8)"),
    ("Parar tudo", " F12 ", "Parar tudo (F12)"),
    ("Configurações", "Ctrl+,", "Configurações (Ctrl+,)"),
    ("Cancelar gravação", "", "Cancelar gravação"),
    ("Cancelar gravação", "   ", "Cancelar gravação"),
    ("Cancelar gravação", None, "Cancelar gravação"),
]
IDS_DAS_DICAS = ["desfazer", "refazer", "desfazer-com-o-que-desfaz", "gravar", "tecla-com-espacos", "configuracoes", "sem-tecla-vazia", "sem-tecla-espacos",
                 "sem-tecla-none"]


@pytest.mark.parametrize("texto, tecla, esperado", DICAS, ids=IDS_DAS_DICAS)
def test_a_dica_do_botao_e_o_texto_com_a_tecla_entre_parenteses(texto, tecla, esperado):
    assert ad.dica_do_botao(texto, tecla) == esperado


def test_a_dica_do_tutorial_diz_que_o_f1_mostra_os_atalhos():
    assert ad.dica_do_tutorial("❔ Tutorial") == "❔ Tutorial (F1 mostra os atalhos do teclado)"
    assert ad.TECLA_DA_LISTA == "F1"


# ================================================================================================ quando o F1 abre a lista
F1 = Tecla("F1")
CONTEXTOS = list(itertools.product((False, True), repeat=3))
IDS_DOS_CONTEXTOS = [f"repeticao-{int(r)}-da-janela-{int(j)}-editando-{int(e)}" for r, j, e in CONTEXTOS]


@pytest.mark.parametrize("repeticao, da_janela, editando", CONTEXTOS, ids=IDS_DOS_CONTEXTOS)
def test_o_f1_so_abre_a_lista_sem_repeticao_num_widget_da_janela_e_fora_de_uma_edicao(repeticao, da_janela, editando):
    assert ad.f1_abre_a_lista(F1, repeticao, da_janela, editando) is ((not repeticao) and da_janela and (not editando))


@pytest.mark.parametrize("da_janela, abre", [(object(), True), ("janela", True), (1, True), (None, False), (0, False), ("", False)],
                         ids=["objeto", "texto", "um", "none", "zero", "vazio"])
def test_a_regra_do_f1_sempre_devolve_um_bool_mesmo_quando_quem_pergunta_passa_um_objeto(da_janela, abre):
    assert ad.f1_abre_a_lista(F1, False, da_janela, False) is abre


OUTRAS_TECLAS = [Tecla("F2"), Tecla("F11"), Tecla("F12"), Tecla("F"), Tecla("ESC"), Tecla("ENTER"), Tecla(""), Tecla("F1", ctrl=True),
                 Tecla("F1", shift=True), Tecla("F1", alt=True), Tecla("F1", ctrl=True, shift=True, alt=True), Tecla("F1", ctrl=True, alt=True), None]
IDS_DAS_OUTRAS = ["f2", "f11", "f12", "f", "esc", "enter", "sem-nome", "ctrl-f1", "shift-f1", "alt-f1", "ctrl-shift-alt-f1", "ctrl-alt-f1", "nenhuma"]


@pytest.mark.parametrize("tecla", OUTRAS_TECLAS, ids=IDS_DAS_OUTRAS)
def test_so_o_f1_sozinho_abre_a_lista_nunca_outra_tecla_nem_o_f1_com_modificador(tecla):
    assert ad.f1_abre_a_lista(tecla, False, True, False) is False


# ================================================================================================ o som de confirmação
CASOS_DO_SOM = [
    (None, True), ({}, True), ({"confirm_sound": True}, True), ({"confirm_sound": False}, False), ({"confirm_sound": False, "outra": True}, False),
    ({"outra": False}, True), ({"confirm_sound": None}, True), ({"confirm_sound": 0}, True), ({"confirm_sound": 1}, True),
    ({"confirm_sound": "false"}, True), ([], True), ("confirm_sound", True),
]
IDS_DO_SOM = ["sem-opcoes", "vazias", "ligado", "desligado", "desligado-com-outras", "outra-chave-desligada", "none", "zero", "um", "texto-false",
              "lista", "texto"]


@pytest.mark.parametrize("opcoes, ligado", CASOS_DO_SOM, ids=IDS_DO_SOM)
def test_o_som_so_fica_desligado_quando_a_opcao_e_exatamente_falso(opcoes, ligado):
    assert ad.som_ligado(opcoes) is ligado


def test_qualquer_mapeamento_vale_como_as_opcoes_do_som_e_nao_so_o_dict():
    assert ad.som_ligado(types.MappingProxyType({"confirm_sound": False})) is False
    assert ad.som_ligado(types.MappingProxyType({"confirm_sound": True})) is True
    assert ad.som_ligado(types.MappingProxyType({})) is True


def test_a_chave_do_som_e_a_que_fica_no_arquivo_de_configuracao():
    assert ad.CHAVE_DO_SOM == "confirm_sound"


# ================================================================================================ o módulo é puro
def test_o_modulo_e_puro_sem_qt_sem_relogio_sem_threads():
    arvore = ast.parse(pathlib.Path(ad.__file__).read_text(encoding="utf-8"))
    proibidos = {"PySide6", "PyQt5", "PyQt6", "shiboken6", "time", "threading", "datetime", "random", "os", "subprocess", "asyncio"}
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            nomes = {alias.name.split(".")[0] for alias in no.names}
        elif isinstance(no, ast.ImportFrom) and no.level == 0:
            nomes = {(no.module or "").split(".")[0]}
        else:
            continue
        assert not (nomes & proibidos), f"atalhos_do_teclado.py importa {sorted(nomes & proibidos)}"
