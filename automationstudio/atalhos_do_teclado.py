"""A lista de atalhos do teclado (F1), a dica "texto (tecla)" dos botões e o som de confirmação (25.9, T4b). Lógica pura: sem Qt e sem relógio.

Ficha: md/FICHA_TECLADO_T4B_25_9.md. Testes: tests/unit/test_atalhos_do_teclado.py (o texto da lista linha por linha, a cobertura do controlador, a
leitura na hora das fontes) e tests/unit/test_atalhos_provas.py (a prova de que cada linha é verdade). A parte com widgets (o diálogo, o filtro de
eventos, os balões e a caixa de seleção do som) é de atalhos_ui.py.

A lista é UMA tabela de linhas (`secoes`), cada uma com as teclas e o que elas fazem, e nada nela é copiado de outro módulo:

- as teclas que o controlador da edição trata (`TECLAS_DO_ESTADO`) aparecem com os rótulos de lá (`ROTULOS`); cada par (estado, tecla) está em
  `Linha.cobre` de UMA linha, e um teste exige isso: tecla nova no controlador sem linha aqui reprova;
- o que a lista diz da edição de cada campo é a MESMA frase que a barra de status mostra naquele estado (`dica_do_estado`), com os "·" trocados por ";";
- as letras do Insert vêm do seletor (`teclado_novo`), as teclas das guias do foco (`teclado_foco`), o tempo do Enter duplo do controlador;
- as teclas globais são as que o PLANO DE ATIVAÇÃO registrou (`teclas_de_controle`): uma tecla de controle vazia, inválida ou repetida não é
  prometida, e sem o gerenciador de teclas globais a seção diz que está indisponível;
- as três teclas de janela que o Qt trata sozinho (Ctrl+Z, Ctrl+Y, Ctrl+,) estão em `ATALHOS_DE_JANELA`, e um teste estático as confere com os
  `setShortcut` da janela.

Cada módulo de onde o texto vem é lido na hora (`_edicao.ROTULOS`, não uma cópia feita na importação): trocar a fonte troca a lista.
"""
from __future__ import annotations

import html
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from . import ativacao as _ativacao
from . import teclado_edicao as _edicao
from . import teclado_foco as _foco
from . import teclado_novo as _novo
from .teclado_edicao import Estado, Tecla

TECLA_DA_LISTA = "F1"           # a tecla que abre a lista (e que, dentro dela, a fecha)
CHAVE_DO_SOM = "confirm_sound"  # a chave do "Som de confirmação" nas opções visuais gravadas (AppSettings.visual_settings)
SEM_TECLA = "(sem tecla)"

# As três teclas de janela que o Qt trata sozinho (QAction.setShortcut na barra do alto). Fonte única: a lista as mostra, e um teste estático as
# confere com o código da janela.
ATALHOS_DE_JANELA = {"janela.config": "Ctrl+,", "janela.desfazer": "Ctrl+Z", "janela.refazer": "Ctrl+Y"}

# Os rótulos das teclas que `teclado_edicao.ROTULOS` não tem (e que a lista usa); os de lá valem mais.
_ROTULOS_DA_LISTA = {"*": "qualquer tecla", "HOME": "Home", "END": "End", "UP": "↑", "DOWN": "↓", "PAGEUP": "Page Up", "PAGEDOWN": "Page Down"}

NOTA_DAS_GLOBAIS = "Valem também com o programa em segundo plano. Para mudar uma tecla: Configurações → Controles."
NOTA_SEM_GLOBAIS = "Indisponíveis neste computador: a leitura global do teclado (pynput) não está funcionando."


@dataclass(frozen=True)
class Linha:
    """Uma linha da lista: `chave` ("lista.enter"), as `teclas` como se leem, o que elas `faz`em e as teclas do controlador que a linha descreve."""
    chave: str
    teclas: str
    faz: str
    cobre: tuple[tuple[Estado, str], ...] = ()


@dataclass(frozen=True)
class Secao:
    chave: str
    titulo: str
    linhas: tuple[Linha, ...]
    nota: str = ""


# ------------------------------------------------------------------------------------------------ pedaços de texto
def rotulo_da_tecla(chave: str) -> str:
    """Como a tecla se lê na lista: o rótulo do controlador (`ROTULOS`), senão o da lista, senão o próprio nome."""
    return _edicao.ROTULOS.get(chave) or _ROTULOS_DA_LISTA.get(chave) or chave


def _teclas_de(cobre: tuple[tuple[Estado, str], ...]) -> str:
    return " ".join(rotulo_da_tecla(chave) for _estado, chave in cobre)


def _com_minuscula(frase: str) -> str:
    return frase[:1].lower() + frase[1:]


def _segundos(valor: float) -> str:
    return f"{valor:g}".replace(".", ",")


def _dica_da_edicao(estado: Estado) -> str:
    """A frase que a barra de status mostra no estado, como uma oração só (os "·" viram ";")."""
    return _com_minuscula(_edicao.dica_do_estado(estado).replace("  ·  ", "; "))


def _opcoes_do_insert() -> str:
    opcoes = [f"{t.letra} {t.rotulo}" for t in _novo.TIPOS] + [f"{_novo.LETRA_DA_BARRA_LATERAL} {_novo.ROTULO_DA_BARRA_LATERAL}", "Esc cancela"]
    return "  ·  ".join(opcoes)  # a mesma lista que o seletor escreve na barra de status (`teclado_novo.frase_do_seletor`)


def _do_controlador(chave: str, cobre: tuple[tuple[Estado, str], ...], faz: str) -> Linha:
    return Linha(chave, _teclas_de(cobre), faz, cobre)


def _do_estado(estado: Estado, teclas: tuple[str, ...]) -> tuple[tuple[Estado, str], ...]:
    return tuple((estado, tecla) for tecla in teclas)


# ------------------------------------------------------------------------------------------------ as seções
def _da_janela() -> tuple[Linha, ...]:
    atalhos = ATALHOS_DE_JANELA
    return (
        Linha("janela.f1", TECLA_DA_LISTA, f"mostra esta lista ({TECLA_DA_LISTA}, Esc ou Enter a fecham)"),
        Linha("janela.config", atalhos["janela.config"], "abre as Configurações"),
        Linha("janela.desfazer", atalhos["janela.desfazer"], "desfaz a última alteração do mapa"),
        Linha("janela.refazer", atalhos["janela.refazer"], "refaz a alteração desfeita"),
        Linha("janela.esc", "Esc", "fecha a barra lateral aberta ou volta à tela anterior; numa edição pelo teclado, cancela a edição"),
        Linha("janela.tab", "Tab e Shift+Tab", "vão ao controle seguinte e ao anterior (o foco aparece como uma borda destacada)"),
        Linha("janela.botao", "Espaço ou Enter", "acionam o botão que está com o foco"),
    )


def _da_lista() -> tuple[Linha, ...]:
    navegando = Estado.NAVEGANDO
    return (
        Linha("lista.setas", "↑ ↓ ← →", "↑ ↓ mudam de comando; ← → mudam de célula (a que o F2 edita)"),
        _do_controlador("lista.enter", ((navegando, "ENTER"),), "edita o conteúdo do comando (a tecla, o texto, o aplicativo ou o botão do mouse)"),
        _do_controlador("lista.shift_enter", ((navegando, "SHIFT+ENTER"),), "abre os detalhes do comando na barra lateral"),
        _do_controlador("lista.f2", ((navegando, "F2"),), "edita a célula atual"),
        _do_controlador("lista.apostrofo", ((navegando, "'"),), "edita a espera antes do comando"),
        Linha("lista.insert", "Insert", f"cria um comando novo depois do selecionado; em seguida: {_opcoes_do_insert()}"),
        Linha("lista.delete", "Delete", "exclui os comandos selecionados"),
        Linha("lista.ctrl_a", "Ctrl+A", "seleciona todos os comandos"),
        Linha("lista.ctrl_c", "Ctrl+C", "copia os comandos selecionados"),
        Linha("lista.ctrl_x", "Ctrl+X", "recorta os comandos selecionados"),
        Linha("lista.ctrl_v", "Ctrl+V", "cola os comandos copiados depois do selecionado"),
        Linha("lista.tab", "Tab e Shift+Tab", "saem da lista para o controle seguinte e o anterior (a célula atual não muda)"),
    )


def _da_edicao() -> tuple[Linha, ...]:
    enter = rotulo_da_tecla("ENTER")
    tecla = ((Estado.TECLA, "*"),)
    return (
        _do_controlador("edicao.tecla", tecla,
                        "ao editar a tecla: a tecla apertada vira a proposta; apertá-la de novo confirma, outra tecla troca a proposta e Esc cancela "
                        "(para gravar o próprio Esc, aperte Shift+Esc)"),
        _do_controlador("edicao.texto", _do_estado(Estado.TEXTO, ("ENTER", "ESC")), f"ao editar o texto: {_dica_da_edicao(Estado.TEXTO)}"),
        _do_controlador("edicao.botao", _do_estado(Estado.BOTAO, ("LEFT", "RIGHT", "ENTER", "ESC")),
                        f"ao editar o botão do mouse: {_dica_da_edicao(Estado.BOTAO)}"),
        _do_controlador("edicao.tempo", _do_estado(Estado.TEMPO, ("LEFT", "RIGHT", "ENTER", "ESC", "'")),
                        f"ao editar o tempo apertado: {_dica_da_edicao(Estado.TEMPO)}"),
        _do_controlador("edicao.espera", _do_estado(Estado.ESPERA, ("LEFT", "RIGHT", "ENTER", "ESC")),
                        f"ao editar a espera: {_dica_da_edicao(Estado.ESPERA)}"),
        Linha("edicao.enter_duplo", f"{enter}, {enter}",
              f"ao editar a tecla ou o botão do mouse: dois {enter} seguidos (em até {_segundos(_edicao.JANELA_ENTER_DUPLO)} s) "
              "abrem o tempo apertado do comando"),
    )


def _das_configuracoes() -> tuple[Linha, ...]:
    guias = (_foco.TECLA_ANTERIOR, _foco.TECLA_SEGUINTE, _foco.TECLA_PRIMEIRA, _foco.TECLA_ULTIMA)
    return (
        Linha("config.guias", " ".join(rotulo_da_tecla(chave) for chave in guias), "trocam de guia (com o foco na faixa de guias)"),
        Linha("config.entrar", rotulo_da_tecla(_foco.TECLA_ENTRAR), "entra na página da guia"),
        Linha("config.tab", "Tab e Shift+Tab", "percorrem a faixa de guias, os campos da página e os botões do rodapé, na ordem em que aparecem"),
    )


def _tecla_registrada(globais: Mapping[str, object], chave: str) -> str:
    valor = globais.get(chave)
    texto = valor.strip() if isinstance(valor, str) else ""
    return texto or SEM_TECLA


def _das_globais(globais: Mapping[str, object] | None) -> Secao:
    if globais is None:
        return Secao("globais", "Teclas globais", (), NOTA_SEM_GLOBAIS)
    linhas = [Linha(f"globais.{chave}", _tecla_registrada(globais, chave), _com_minuscula(_ativacao.ROTULOS_CONTROLE[chave]))
              for chave in _ativacao.ORDEM_CONTROLE]
    linhas.append(Linha("globais.automacao", "a tecla de cada automação",
                        "inicia a automação, se ela estiver ativada; a mesma tecla a para (a de cada automação está em “Tecla para iniciar/parar”)"))
    return Secao("globais", "Teclas globais", tuple(linhas), NOTA_DAS_GLOBAIS)


def secoes(globais: Mapping[str, object] | None) -> tuple[Secao, ...]:
    """A lista inteira. `globais`: as teclas de controle que o plano de ativação registrou ({"pause": "F9", ...}, ver `teclas_de_controle`), ou None
    quando o gerenciador de teclas globais não está disponível (a seção diz isso e não promete tecla nenhuma)."""
    return (
        Secao("janela", "Em qualquer lugar da janela", _da_janela()),
        Secao("lista", "Lista de comandos (com o foco nela)", _da_lista()),
        Secao("edicao", "Editando pelo teclado", _da_edicao()),
        Secao("config", "Configurações", _das_configuracoes()),
        _das_globais(globais),
    )


def teclas_de_controle(registros: Iterable) -> dict[str, str]:
    """As teclas de controle que o plano de ativação REGISTROU ({chave de controle: tecla}, como `ativacao.Plano.registros` as traz). A que ficou
    sem tecla (vazia, inválida ou repetida) não aparece: a lista e os balões não prometem uma tecla que não dispara."""
    por_acao = {registro.acao: registro.tecla for registro in registros if not registro.e_mapa}
    return {chave: por_acao[acao] for chave, acao in _ativacao.ACAO_DO_CONTROLE.items() if acao in por_acao}


# ------------------------------------------------------------------------------------------------ o HTML da lista
def _escapado(texto: str) -> str:
    return html.escape(texto, quote=False)


def html_da_lista(lista: Iterable[Secao]) -> str:
    """A lista em HTML para o QTextBrowser: só marcas do subconjunto do Qt, sem cor nem estilo (valem as do tema), e TUDO escapado (o que o
    usuário escreveu numa tecla de controle nunca vira marca)."""
    partes: list[str] = []
    for secao in lista:
        partes.append(f"<h3>{_escapado(secao.titulo)}</h3>")
        if secao.nota:
            partes.append(f"<p>{_escapado(secao.nota)}</p>")
        if secao.linhas:
            partes.append('<table cellspacing="0" cellpadding="4">')
            partes.extend(f"<tr><td><b>{_escapado(linha.teclas)}</b></td><td>{_escapado(linha.faz)}</td></tr>" for linha in secao.linhas)
            partes.append("</table>")
    return "\n".join(partes)


# ------------------------------------------------------------------------------------------------ a dica dos botões
def dica_do_botao(texto: str, tecla: str | None) -> str:
    """O balão de um botão que tem tecla: "texto (tecla)". Sem tecla (vazia ou só espaços), o texto de sempre."""
    tecla = tecla.strip() if isinstance(tecla, str) else ""
    return f"{texto} ({tecla})" if tecla else texto


def dica_do_tutorial(texto: str) -> str:
    """O balão do botão do tutorial, que não tem tecla própria: avisa onde ficam os atalhos."""
    return dica_do_botao(texto, f"{TECLA_DA_LISTA} mostra os atalhos do teclado")


# ------------------------------------------------------------------------------------------------ o F1
def f1_abre_a_lista(tecla: Tecla | None, repeticao: bool, da_janela: bool, editando: bool) -> bool:
    """Quando o F1 abre a lista: o F1 sozinho (nenhum modificador), uma vez só (não é a repetição de quem segura), de um widget da janela
    principal (dentro do diálogo da própria lista ou de outro diálogo ele não abre uma segunda) e fora de uma edição pelo teclado."""
    if tecla is None or tecla.nome != TECLA_DA_LISTA or tecla.ctrl or tecla.shift or tecla.alt:
        return False
    return bool(da_janela) and not repeticao and not editando


# ------------------------------------------------------------------------------------------------ o som de confirmação
def som_ligado(opcoes: Mapping[str, object] | None) -> bool:
    """O "Som de confirmação": ligado de fábrica. Só o valor exatamente falso o desliga; qualquer outra coisa (a chave ausente, um texto, um número,
    um arquivo de configuração mexido à mão) conta como ligado, para um erro de digitação nunca calar o aviso em silêncio."""
    if not isinstance(opcoes, Mapping):
        return True
    return opcoes.get(CHAVE_DO_SOM, True) is not False
