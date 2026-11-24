"""Gravar no mapa o que a edição pelo teclado decidiu (25.9, T3a e T3b). Lógica pura, sem Qt.

Ficha: md/FICHA_TECLADO_T3_25_9.md (T3-6 e T3-13) e md/FICHA_TECLADO_T3B_25_9.md (T3b-4 a T3b-7 e T3b-12). Testes:
tests/unit/test_teclado_aplicar.py e, contra a barra lateral de verdade, tests/gui/test_teclado_aplicar_simetria.py e
tests/gui/test_teclado_novo_simetria.py.

O controlador (`teclado_edicao.py`) decide *o que* mudar e devolve um efeito (`AplicarAlvo`, `AplicarTexto`, `AplicarTempo`,
`AplicarEspera`); a janela marca a linha com `marcar` quando a edição começa e chama `aplicar_alvo`, `aplicar_texto`, `aplicar_tempo` ou
`aplicar_espera` quando ela termina. Estas quatro, mais as três do comando novo (abaixo), são as únicas que mexem no mapa. Regras:

- **as da barra lateral** (`CommandDialog.result_command`): a tecla em maiúsculas, o botão em minúsculas (como o motor o compara), o texto
  com a duração recalculada por `calculate_text_duration`. A barra reescreve o comando inteiro; aqui só muda o campo editado;
- **tudo ou nada**: o que é recusado devolve `Resultado(ok=False, mensagem=...)` e deixa o mapa exatamente como estava; nada é gravado pela
  metade (cada gravação é uma só atribuição de campos já validados);
- **antes de gravar, conferir** que o comando da linha é o que foi marcado (índice, id e tipo): se a lista mudou por outro caminho no meio da
  edição (apagar, mover, desfazer), não se grava no comando errado;
- **o processo esperado de um programa** (`wait_process`) acompanha o programa só quando era o dele: ver `aplicar_alvo`.

`Resultado.mensagem` é a frase de uma recusa (vai para a barra de status); `Resultado.aviso` é um complemento de uma gravação que deu certo.

**O comando novo (T3b).** `novo_comando` é a fábrica: monta o comando com os campos que a barra lateral grava, sem tocar o mapa (uma só
verdade sobre "o que é um comando novo de tecla"). `criar_provisorio` o põe no mapa **desativado** (F49: a execução o ignora) e **válido**
(`Command.validate()` não olha `enabled`, então um provisório inválido derrubaria qualquer outro salvamento); `confirmar_provisorio` o
ativa; `remover_provisorio` o tira e deixa o mapa IDÊNTICO ao de antes (Esc, descarte, erro). O contrato entre criar e confirmar: só se
grava o conteúdo (`aplicar_alvo`, `aplicar_texto`). A espera e o tempo mexeriam nos outros comandos, e o Esc não os desfaria.
`resumo_do_comando` (só lê) é a frase que a barra de status mostra quando o comando é criado: "tecla Q", "abrir notepad.exe".
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import PureWindowsPath

from . import core
from .core import MOUSE_BUTTON_NAMES, ActionType, AutomationMap, Command, InputType, calculate_text_duration, normalized_app_target
from .teclado_edicao import TETO, formatar_segundos, linha_info_de, rotulo_do_botao

MENSAGEM_MUDOU = "O comando mudou enquanto você editava: nada foi gravado."
_SEM_ALVO = "Este comando não tem tecla, botão nem programa para trocar aqui. Nada foi gravado."
_TECLA_VAZIA = "Escolha uma tecla. Nada foi gravado."
_BOTAO_DESCONHECIDO = "Esse botão do mouse não existe. Nada foi gravado."
_PROGRAMA_VAZIO = "Escolha um programa. Nada foi gravado."
_PROGRAMA_SEM_NOME = "Esse programa não tem nome de arquivo: escolha o executável. Nada foi gravado."
_NAO_E_TEXTO = "Este comando não é de texto. Nada foi gravado."
_TEXTO_VAZIO = "O texto não pode ficar vazio. Nada foi gravado."
_TEMPO_INVALIDO = f"O tempo apertado vai de 0,001 s a {TETO:g} s. Nada foi gravado."
_ESPERA_INVALIDA = "A espera precisa ser um número. Nada foi gravado."
_CASAS = 3  # o tempo apertado é sempre em milissegundos (teclado_edicao.RESOLUCAO)
_NOVO_INVALIDO = "O comando novo não ficou válido ({motivo}). Nada foi criado."
_ID_DO_COMANDO = re.compile(r"^\[[^\]]*\]\s*")  # o "[cmd_000012] " que abre as mensagens do `Command.validate()`
_RESUMO_MAX = 30

# Os padrões do comando novo, os mesmos da barra lateral (ficha do T3b, seção 5). O que muda de um comando provisório para o definitivo
# é só o conteúdo que o dono escolhe: a tecla, o botão, o texto e o programa são trocados pelas gravações abaixo.
TECLA_PADRAO = "A"
BOTAO_PADRAO = "left"
TEXTO_PADRAO = "(novo texto)"  # o editor do texto abre VAZIO; este texto só existe para o provisório ser válido
DURACAO_PADRAO = 0.1           # o tempo apertado: a caixa "Duração" da barra lateral nasce com 0,1
TIPOS_DO_NOVO = (InputType.KEY, InputType.MOUSE_BUTTON, InputType.TEXT, InputType.APP_OPEN)


@dataclass(frozen=True)
class Marca:
    """A linha que está sendo editada, como era quando foi marcada: índice, id do comando e tipo."""
    indice: int
    id: str
    tipo: InputType


@dataclass(frozen=True)
class Resultado:
    """O desfecho de uma gravação. `ok` falso: `mensagem` diz por quê e o mapa não mudou. `ok` verdadeiro: `aviso` (se houver) é um
    complemento para a barra de status, por exemplo que o processo esperado de um programa continua o antigo."""
    ok: bool
    mensagem: str = ""
    aviso: str = ""


_OK = Resultado(True)


def _recusar(mensagem: str) -> Resultado:
    return Resultado(False, mensagem)


def marcar(mapa: AutomationMap, indice: int) -> Marca:
    """Guarda quem é o comando da linha `indice` agora. Índice fora do mapa (inclusive o negativo do Python) é erro (IndexError)."""
    if not 0 <= indice < len(mapa.commands):
        raise IndexError(f"comando {indice} fora do mapa (ele tem {len(mapa.commands)})")
    comando = mapa.commands[indice]
    return Marca(indice=indice, id=comando.id, tipo=comando.type)


def _conferir(mapa: AutomationMap, marca: Marca) -> Resultado | None:
    """None se a marca ainda confere com o mapa; senão a recusa. O índice negativo nunca confere: `commands[-1]` existiria."""
    if not 0 <= marca.indice < len(mapa.commands):
        return _recusar(MENSAGEM_MUDOU)
    comando = mapa.commands[marca.indice]
    if comando.id != marca.id or comando.type != marca.tipo:
        return _recusar(MENSAGEM_MUDOU)
    return None


def _numero(valor) -> float | None:
    """O valor como número finito, ou None (texto que não é número, None, NaN e infinitos)."""
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return None
    return numero if math.isfinite(numero) else None


def nome_do_processo(alvo) -> str:
    """O nome do arquivo do programa que um comando de abrir aplicativo abre, que é como o "processo esperado" se escreve ("notepad.exe").
    Vem do alvo já normalizado (sem aspas e sem espaços nas pontas); caminho com `\\` ou `/` fica só com o último pedaço. Vazio se não há."""
    return PureWindowsPath(normalized_app_target(alvo).strip()).name


def aplicar_alvo(mapa: AutomationMap, marca: Marca, valor) -> Resultado:
    """Troca a tecla, o botão do mouse ou o programa do comando marcado.

    Tecla: em maiúsculas. Botão: em minúsculas e um dos que o modelo conhece (`MOUSE_BUTTON_NAMES`). Programa: normalizado (sem aspas nem
    espaços nas pontas) e com nome de arquivo. O processo que a automação espera depois de abrir o programa (`wait_process`) é tratado
    assim, para o comando não ficar esperando o programa antigo até o tempo limite:

    - estava vazio: continua vazio (nunca se cria uma espera que o dono não tinha);
    - era o nome do arquivo do programa antigo (sem diferenciar maiúsculas): passa a ser o do novo;
    - era outro: continua, e `aviso` diz qual é (a decisão de trocá-lo é do dono, na barra lateral).
    """
    recusa = _conferir(mapa, marca)
    if recusa is not None:
        return recusa
    comando = mapa.commands[marca.indice]
    texto = "" if valor is None else str(valor)
    if comando.type == InputType.KEY:
        tecla = texto.strip().upper()
        if not tecla:
            return _recusar(_TECLA_VAZIA)
        comando.target = tecla
        return _OK
    if comando.type == InputType.MOUSE_BUTTON:
        botao = texto.strip().lower()
        if botao not in MOUSE_BUTTON_NAMES:
            return _recusar(_BOTAO_DESCONHECIDO)
        comando.target = botao
        return _OK
    if comando.type == InputType.APP_OPEN:
        return _aplicar_programa(comando, texto)
    return _recusar(_SEM_ALVO)


def _aplicar_programa(comando, texto: str) -> Resultado:
    programa = normalized_app_target(texto).strip()
    if not programa:
        return _recusar(_PROGRAMA_VAZIO)
    nome_novo = nome_do_processo(programa)
    if not nome_novo:
        return _recusar(_PROGRAMA_SEM_NOME)
    esperado = str(comando.wait_process or "").strip()
    nome_antigo = nome_do_processo(comando.target)
    acompanha = bool(esperado) and esperado.casefold() == nome_antigo.casefold()
    aviso = ""
    if esperado and not acompanha:
        aviso = f"A automação continua esperando o processo «{esperado}»: se ele mudou com o programa, troque na barra lateral (Shift+Enter)."
    comando.target = programa
    if acompanha:
        comando.wait_process = nome_novo
    return Resultado(True, aviso=aviso)


def aplicar_texto(mapa: AutomationMap, marca: Marca, texto) -> Resultado:
    """Troca o texto do comando marcado e recalcula a duração (`calculate_text_duration`), como a barra lateral. O texto vai como veio, sem aparar."""
    recusa = _conferir(mapa, marca)
    if recusa is not None:
        return recusa
    comando = mapa.commands[marca.indice]
    if comando.type != InputType.TEXT:
        return _recusar(_NAO_E_TEXTO)
    novo = "" if texto is None else str(texto)
    if not novo:
        return _recusar(_TEXTO_VAZIO)
    comando.text = novo
    comando.duration = calculate_text_duration(novo)
    return _OK


def aplicar_tempo(mapa: AutomationMap, marca: Marca, valor) -> Resultado:
    """Grava o tempo apertado (a duração) de uma tecla ou botão de "apertar e soltar", arredondado ao milissegundo, de 0,001 s até `TETO`.

    Não empurra os seguintes (D4), como a célula "Duração" da tabela. Nos comandos sem tempo apertado a recusa traz o mesmo motivo que
    o controlador mostra (`linha_info_de`)."""
    recusa = _conferir(mapa, marca)
    if recusa is not None:
        return recusa
    info = linha_info_de(mapa, marca.indice)
    if not info.tempo_editavel:
        return _recusar(info.tempo_motivo)
    numero = _numero(valor)
    if numero is None:
        return _recusar(_TEMPO_INVALIDO)
    tempo = round(numero, _CASAS)
    if not 0.0 < tempo <= TETO:
        return _recusar(_TEMPO_INVALIDO)
    mapa.commands[marca.indice].duration = tempo
    return _OK


def aplicar_espera(mapa: AutomationMap, marca: Marca, valor) -> Resultado:
    """Grava a espera antes do comando marcado: `AutomationMap.set_gap_before` (o comando e os seguintes andam juntos). O valor NÃO é
    arredondado: o controlador pode entregar exatamente o mínimo, e arredondá-lo o deixaria abaixo dele."""
    recusa = _conferir(mapa, marca)
    if recusa is not None:
        return recusa
    numero = _numero(valor)
    if numero is None:
        return _recusar(_ESPERA_INVALIDA)
    minimo = mapa.min_gap_before(marca.indice)
    try:
        mapa.set_gap_before(marca.indice, numero)
    except ValueError:  # o modelo recusa antes de mudar qualquer coisa
        return _recusar(f"A espera mínima aqui é {formatar_segundos(minimo)}: abaixo disso um comando começaria antes do instante 0. Nada foi gravado.")
    return _OK


# ------------------------------------------------------------------------------------------------ o comando novo (T3b)
def novo_comando(tipo: InputType, inicio: float = 0.0, programa: str = "") -> Command:
    """O comando novo de um dos quatro tipos de uma tecla (`TIPOS_DO_NOVO`), ATIVADO, com os campos que a barra lateral grava
    (`CommandDialog.result_command` sobre um `Command()` novo). Não toca em mapa nenhum.

    Os padrões de sincronização (`wait_stable_ms`, `wait_after_open`) são lidos de `core` NA HORA: o dono os configura, e a barra lateral
    também os lê cada vez que abre. O aplicativo nasce sem processo esperado, como o da barra lateral quando se escolhe o programa na lista
    (o motor, então, espera o processo do próprio programa: `build_timeline`).

    ValueError: tipo fora dos quatro (mover, rolar e esperar precisam de posição, direção ou condição e ficam na barra lateral), início que
    não é um instante (negativo, NaN, infinito) e aplicativo sem programa ou sem nome de arquivo."""
    if tipo not in TIPOS_DO_NOVO:
        raise ValueError(f"o teclado não cria comando do tipo {tipo!r}")
    instante = _numero(inicio)
    if instante is None or instante < 0:
        raise ValueError(f"início inválido para um comando novo: {inicio!r}")
    comando = Command(type=tipo, action=ActionType.PRESS_AND_RELEASE, start=instante, delay=0.0, delay_suggested=0.0,
                      wait_stable_ms=core.APP_STABLE_DEFAULT_MS, wait_after_open=core.APP_AFTER_OPEN_DEFAULT)
    if tipo == InputType.KEY:
        comando.target, comando.duration = TECLA_PADRAO, DURACAO_PADRAO
    elif tipo == InputType.MOUSE_BUTTON:
        comando.target, comando.duration = BOTAO_PADRAO, DURACAO_PADRAO
    elif tipo == InputType.TEXT:
        comando.text = TEXTO_PADRAO
        comando.duration = calculate_text_duration(TEXTO_PADRAO)
    else:
        alvo = normalized_app_target(programa).strip()
        if not nome_do_processo(alvo):
            raise ValueError("o comando de abrir aplicativo precisa de um programa com nome de arquivo")
        comando.target = alvo
    return comando


def lugar_do_novo(mapa: AutomationMap, bruto: int) -> tuple[int, float | None]:
    """Em que posição da lista o comando novo entra, dado o índice `bruto` que a tabela calcula (o do botão ＋:
    `CommandTableWidget.indice_de_insercao`). Devolve (posição, início) para `criar_provisorio`, do jeito que a barra lateral decide ao SALVAR
    (o `save` de `_show_command_sidebar`, em main_window.py):

    - de 0 ao tamanho da lista: entra aí;
    - o -1 ("sem posição escolhida") e o que passa do tamanho da lista (a pré-visualização de uma gravação conta linhas além dela): entra no
      FIM da lista;
    - lista vazia: a primeira posição.

    O início é, em todos os casos, o da regra do anterior (o fim do comando que ficou antes, `effective_end`, ativado ou não, e 0 na primeira
    posição), e por isso o segundo valor é sempre `None`: o `criar_provisorio` o calcula. A ficha do T3b (A2) tinha tomado o `latest_end()` por
    início do "sem posição escolhida" porque é o que a caixa "Começa em" mostra ao abrir; o `save` da barra o troca pelo fim do anterior, e
    é o `save` que decide o que fica no mapa (corrigido ao escrever a simetria com a barra lateral de verdade). O segundo valor ficou no retorno
    para a janela e o `criar_provisorio` não mudarem de forma; pode sair numa limpeza.

    Só lê o mapa."""
    total = len(mapa.commands)
    if 0 <= bruto <= total:
        return bruto, None
    return total, None


def criar_provisorio(mapa: AutomationMap, indice: int, tipo: InputType, programa: str = "", inicio: float | None = None) -> Marca:
    """Põe no mapa, na posição `indice` (de 0 a `len(mapa.commands)`; o "no fim" é o tamanho da lista), o comando novo DESATIVADO, e devolve a
    marca dele. Desativado (F49), a execução, o teste e a pré-visualização o ignoram; válido, `mapa.validate()` não ganha erro por causa dele.

    O início é o fim do comando anterior da lista (`effective_end`, ativado ou não), e 0 na primeira posição: a regra da barra lateral
    (o `save` de `_show_command_sidebar`, em main_window.py). Quando o chamador passa `inicio` (inclusive o 0), ele vale no lugar dessa regra
    (a janela de hoje não o usa: a barra lateral começa o comando novo sempre no fim do anterior). Ninguém é empurrado. IndexError: posição
    fora do mapa (o negativo do Python não vale); ValueError: as da fábrica, o `inicio` que não é um instante entre elas. Nos dois casos o
    mapa não é tocado."""
    total = len(mapa.commands)
    if not 0 <= indice <= total:
        raise IndexError(f"posição {indice} fora do mapa (de 0 a {total})")
    if inicio is None:
        inicio = mapa.commands[indice - 1].effective_end if indice > 0 else 0.0
    comando = novo_comando(tipo, inicio, programa)       # recusa antes de tocar o mapa
    comando.enabled = False
    mapa.insert_command(comando, indice)
    return marcar(mapa, indice)                           # a marca é o que o mapa diz do comando que acabou de entrar


def confirmar_provisorio(mapa: AutomationMap, marca: Marca) -> Resultado:
    """Ativa o comando provisório: é o momento em que ele passa a existir de verdade. Tudo ou nada, como as gravações: confere a marca
    (índice, id e tipo), recusa o comando que já está ativado (não é mais o provisório) e o que o modelo não valida, e só então o ativa.
    A recusa deixa o comando desativado e o mapa como estava; quem chamou o remove (`remover_provisorio`)."""
    recusa = _conferir(mapa, marca)
    if recusa is not None:
        return recusa
    comando = mapa.commands[marca.indice]
    if comando.enabled:
        return _recusar(MENSAGEM_MUDOU)
    erros = comando.validate()
    if erros:
        motivo = _ID_DO_COMANDO.sub("", str(erros[0])).strip().rstrip(".")
        return _recusar(_NOVO_INVALIDO.format(motivo=motivo))
    comando.enabled = True
    return _OK


def remover_provisorio(mapa: AutomationMap, marca: Marca) -> bool:
    """Tira do mapa o comando provisório e devolve True; False se não há o que tirar. Procura pelo ID, não pelo índice (a lista pode ter
    mudado depois da marca), e só remove o que ainda está desativado e é do tipo da marca: o comando já confirmado é de verdade, e um Esc
    que chegue tarde não pode apagá-lo. Remove só ele e não compacta o tempo (`remove_commands` puxaria os seguintes para trás): o mapa
    volta idêntico ao de antes de `criar_provisorio`."""
    for posicao, comando in enumerate(mapa.commands):
        if comando.id == marca.id and comando.type == marca.tipo and not comando.enabled:
            del mapa.commands[posicao]
            return True
    return False


def _curto(texto) -> str:
    linha = " ".join(str(texto or "").split())
    return linha if len(linha) <= _RESUMO_MAX else linha[:_RESUMO_MAX] + "…"


def resumo_do_conteudo(tipo: InputType, alvo: str = "", texto: str = "") -> str:
    """A frase curta de um comando para a barra de status ("tecla Q", "clique do botão direito", "texto «olá»", "abrir notepad.exe"), dada só pelo
    CONTEÚDO dele: o tipo, o alvo (a tecla, o botão ou o programa) e o texto. É o que a ligação tem do comando novo (a ficha que a janela devolveu, com o
    que foi gravado depois), sem precisar ler o comando do mapa. Só lê. O texto vira uma linha só (espaços e quebras juntados) e passa de 30 caracteres
    com "…"; os tipos sem conteúdo simples dizem só "comando"."""
    if tipo == InputType.KEY:
        return f"tecla {alvo}"
    if tipo == InputType.MOUSE_BUTTON:
        return f"clique do botão {rotulo_do_botao(alvo)}"
    if tipo == InputType.TEXT:
        return f"texto «{_curto(texto)}»"
    if tipo == InputType.APP_OPEN:
        return f"abrir {nome_do_processo(alvo) or normalized_app_target(alvo)}"
    return "comando"


def resumo_do_comando(comando: Command) -> str:
    """A frase curta de um comando do mapa: a de `resumo_do_conteudo` com o tipo, o alvo e o texto dele. Só lê."""
    return resumo_do_conteudo(comando.type, comando.target, comando.text)
