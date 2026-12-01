"""O comando novo pelo teclado (25.9, T3b): o seletor de tipo do Insert e a ficha do comando recém-criado. Lógica pura: este módulo NÃO importa o Qt.

Ficha: md/FICHA_TECLADO_T3B_25_9.md (T3b-3 e, no que ele entrega ao controlador, T3b-8 e T3b-14). Testes: tests/unit/test_teclado_novo.py.

O `Insert` abre o seletor (quem decide é a ligação, T3b-1: só com a navegação, sem Ctrl, Alt nem Shift) e o seletor escreve na barra de status, sem
janela e sem foco que mudar: "Comando novo (será o #N):  T tecla  ·  M mouse (clique)  ·  E escrever texto  ·  A aplicativo  ·  B barra lateral
(mover, rolar, esperar)  ·  Esc cancela". `SeletorDeTipo` é uma máquina de dois estados, fechado e aberto: `abrir` o abre e `pressionar` recebe as teclas
(como o `EdicaoPorTeclado.pressionar`, `Tecla` entra e `Resposta` sai, com os efeitos desta peça: `Dica`, `PedirNovo`, `PedirBarraLateral` e
`FecharSeletor`). Aberto, ele manda:

- a letra de um tipo (T, M, E ou A; minúscula, maiúscula ou com Shift) fecha o seletor e pede o comando novo desse tipo (`PedirNovo`);
- o B fecha e pede a barra lateral (`PedirBarraLateral`): mover o mouse, rolar e esperar precisam de posição, direção ou condição;
- o Esc sozinho fecha e diz que foi o dono quem desistiu (`FecharSeletor(por_esc=True)`); o `descartar` fecha em silêncio (a seleção mudou, o
  foco saiu, a janela foi desativada: T3b-9) e diz o mesmo com `por_esc=False`;
- Ctrl e Alt voltam inteiros para a janela (o Ctrl+Z, com o seletor aberto, só o cancela: o desfazer da janela cancela a criação em andamento em vez de
  desfazer um passo do histórico, emenda A8) e um modificador sozinho (Shift, Caps Lock...) também: é o primeiro toque de uma letra maiúscula ou de um
  atalho, e não uma tecla errada;
- QUALQUER outra tecla é consumida e a frase volta com o aviso "Essa tecla não escolhe um tipo." na frente, e o seletor continua aberto. Consumir
  também as setas, o Tab e o Enter é de propósito: se seguissem para a tabela, a linha atual mudaria com o seletor aberto.

`linha_do_novo` é a ficha que o controlador vê do comando provisório que a janela acabou de criar (`teclado_aplicar.criar_provisorio`): a ficha comum
(`linha_info_de`), mas com o texto VAZIO, para o editor do comando de texto abrir vazio e o Enter vazio ser recusado, mesmo com o provisório tendo um
texto-padrão válido (T3b-4). O que liga o seletor, a fábrica e o controlador é a ligação (`teclado_ligacao.py`).
"""
from __future__ import annotations

from dataclasses import dataclass, replace

from .core import AutomationMap, InputType
from .teclado_edicao import Dica, LinhaInfo, Resposta, Tecla, linha_info_de


@dataclass(frozen=True)
class TipoDoNovo:
    """Um tipo que o seletor cria com uma tecla: a letra, o tipo de comando e a palavra que a frase escreve ao lado da letra."""
    letra: str
    tipo: InputType
    rotulo: str


# Os mesmos quatro tipos de `teclado_aplicar.TIPOS_DO_NOVO` e na mesma ordem (um teste confere). A letra é a inicial da palavra que a nomeia.
TIPOS: tuple[TipoDoNovo, ...] = (
    TipoDoNovo("T", InputType.KEY, "tecla"),
    TipoDoNovo("M", InputType.MOUSE_BUTTON, "mouse (clique)"),
    TipoDoNovo("E", InputType.TEXT, "escrever texto"),
    TipoDoNovo("A", InputType.APP_OPEN, "aplicativo"),
)
LETRA_DA_BARRA_LATERAL = "B"
ROTULO_DA_BARRA_LATERAL = "barra lateral (mover, rolar, esperar)"
ERRO_DA_TECLA = "Essa tecla não escolhe um tipo."

_POR_LETRA: dict[str, InputType] = {t.letra: t.tipo for t in TIPOS}
_SO_MODIFICADORES = frozenset({"SHIFT", "CTRL", "ALT", "ALTGR", "CAPSLOCK"})  # o primeiro toque de uma letra maiúscula ou de um atalho
_NADA = Resposta(False, ())


# ------------------------------------------------------------------------------------------------ saída: os efeitos do seletor
@dataclass(frozen=True)
class PedirNovo:
    """O dono escolheu um tipo: a janela cria o comando provisório desse tipo e o controlador abre a edição dele."""
    tipo: InputType


@dataclass(frozen=True)
class PedirBarraLateral:
    """O dono escolheu o B: a janela abre a barra lateral de adicionar comando no lugar do botão ＋, sem criar nada."""


@dataclass(frozen=True)
class FecharSeletor:
    """O seletor fechou sem escolher tipo. `por_esc` diz se foi o dono que desistiu (o Esc: "Cancelado: nenhum comando foi criado.") ou o
    descarte (a seleção mudou, o foco saiu...: sem frase)."""
    por_esc: bool


def frase_do_seletor(numero: int) -> str:
    """O que o seletor escreve na barra de status. `numero` é o da linha que o comando novo teria na tabela (a coluna "#", de 1 em diante)."""
    if numero < 1:
        raise ValueError(f"o número da linha começa em 1, não em {numero}")
    opcoes = [f"{t.letra} {t.rotulo}" for t in TIPOS] + [f"{LETRA_DA_BARRA_LATERAL} {ROTULO_DA_BARRA_LATERAL}", "Esc cancela"]
    return f"Comando novo (será o #{numero}):  " + "  ·  ".join(opcoes)


class SeletorDeTipo:
    """O seletor de tipo do comando novo. Uma instância por janela; ver a docstring do módulo."""

    def __init__(self) -> None:
        self._numero: int | None = None  # o número da linha enquanto está aberto; None é fechado

    @property
    def aberto(self) -> bool:
        return self._numero is not None

    @property
    def numero(self) -> int | None:
        """O número da linha que o comando novo teria (o da frase), ou None se o seletor está fechado."""
        return self._numero

    def abrir(self, numero: int) -> Resposta:
        """O `Insert` foi apertado: abre e escreve a frase. Abrir um seletor já aberto é erro (a ligação manda as teclas para ele enquanto aberto)
        e número menor que 1 também; nos dois casos o seletor fica como estava."""
        if self.aberto:
            raise ValueError("o seletor de tipo já está aberto")
        frase = frase_do_seletor(numero)
        self._numero = numero
        return Resposta(True, (Dica(frase),))

    def pressionar(self, tecla: Tecla) -> Resposta:
        """Uma tecla foi apertada. Fechado, o seletor não responde a nada (a tecla segue o caminho dela)."""
        if self._numero is None or tecla.ctrl or tecla.alt:
            return _NADA
        nome = tecla.nome.upper()
        if nome in _SO_MODIFICADORES:
            return _NADA
        if nome == "ESC" and not tecla.shift:
            self._numero = None
            return Resposta(True, (FecharSeletor(por_esc=True),))
        if nome in _POR_LETRA:
            self._numero = None
            return Resposta(True, (PedirNovo(_POR_LETRA[nome]),))
        if nome == LETRA_DA_BARRA_LATERAL:
            self._numero = None
            return Resposta(True, (PedirBarraLateral(),))
        return Resposta(True, (Dica(f"{ERRO_DA_TECLA}  {frase_do_seletor(self._numero)}"),))

    def descartar(self) -> Resposta:
        """A seleção mudou, o foco saiu ou a janela foi desativada: o seletor aberto fecha, sem consumir nada e sem a frase do Esc."""
        if self._numero is None:
            return _NADA
        self._numero = None
        return Resposta(False, (FecharSeletor(por_esc=False),))


def linha_do_novo(mapa: AutomationMap, indice: int) -> LinhaInfo:
    """A ficha do comando provisório da linha `indice`, para o controlador abrir a edição dele (`EdicaoPorTeclado.abrir_novo`). Só lê o mapa."""
    ficha = linha_info_de(mapa, indice)
    return replace(ficha, texto="") if ficha.tipo == InputType.TEXT else ficha
