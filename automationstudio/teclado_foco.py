"""As guias das Configurações pelo teclado (25.9, T4a). Lógica pura: este módulo NÃO importa o Qt.

Ficha: md/FICHA_TECLADO_T4_25_9.md (T4a-6). Testes: tests/unit/test_teclado_foco.py (a regra, sem Qt) e tests/gui/test_teclado_foco_janela.py (a parada
de Tab, o foco e a ordem dos campos, com o Qt de verdade, no Actions).

A faixa de guias das Configurações é **uma parada só** de Tab: só o botão da guia atual recebe o foco por Tab. Na guia atual, as setas ← e →
andam para a anterior e a seguinte (sem dar a volta), Home e End vão à primeira e à última, e ↓ entra na página. `acao_da_guia` diz, para uma
tecla, a guia atual e o total de guias, o que a faixa faz; quem põe o foco e troca a página de verdade é `teclado_foco_ui.py`.

As teclas chegam como `Tecla` (a mesma do controlador da edição), pelos nomes do Studio. Só valem **sem modificador**: Ctrl+←, Shift+End e
companhia são de quem estiver com o foco.
"""
from __future__ import annotations

import dataclasses

from .teclado_edicao import Tecla

TECLA_ANTERIOR, TECLA_SEGUINTE, TECLA_PRIMEIRA, TECLA_ULTIMA, TECLA_ENTRAR = "LEFT", "RIGHT", "HOME", "END", "DOWN"
TECLAS_DA_FAIXA = (TECLA_ANTERIOR, TECLA_SEGUINTE, TECLA_PRIMEIRA, TECLA_ULTIMA, TECLA_ENTRAR)


@dataclasses.dataclass(frozen=True)
class TrocarDeGuia:
    """A guia `indice` passa a ser a atual (e a parada de Tab). Pode ser a mesma de antes: no extremo a tecla é consumida, não vaza."""
    indice: int


@dataclasses.dataclass(frozen=True)
class EntrarNaPagina:
    """O foco sai da guia e vai para o primeiro campo da página atual."""


AcaoDaGuia = TrocarDeGuia | EntrarNaPagina


def acao_da_guia(tecla: Tecla, atual: int, total: int) -> AcaoDaGuia | None:
    """O que a faixa de guias faz com `tecla`, estando a guia `atual` de `total`; `None` se a tecla não é da faixa (ela segue para a janela).

    Sem guias (`total <= 0`) nada vale, nem o ↓: não há página para entrar. Uma `atual` fora da faixa conta como o extremo mais próximo.
    """
    if total <= 0 or tecla.ctrl or tecla.shift or tecla.alt:
        return None
    nome = tecla.nome
    if nome not in TECLAS_DA_FAIXA:
        return None
    if nome == TECLA_ENTRAR:
        return EntrarNaPagina()
    atual = min(max(atual, 0), total - 1)
    if nome == TECLA_ANTERIOR:
        return TrocarDeGuia(max(atual - 1, 0))
    if nome == TECLA_SEGUINTE:
        return TrocarDeGuia(min(atual + 1, total - 1))
    if nome == TECLA_PRIMEIRA:
        return TrocarDeGuia(0)
    return TrocarDeGuia(total - 1)
