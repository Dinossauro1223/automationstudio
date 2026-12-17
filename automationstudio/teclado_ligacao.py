"""A ligação do controlador da edição pelo teclado com a janela (25.9, T3a). Lógica pura: este módulo NÃO importa o Qt.

Ficha: md/FICHA_TECLADO_T3_25_9.md (T3-1, T3-3, T3-4, T3-7, T3-8, T3-12, T3-13, T3-14) e, no que é do comando novo, md/FICHA_TECLADO_T3B_25_9.md
(T3b-1, T3b-3, T3b-4, T3b-6 a T3b-10, T3b-12 a T3b-14 e a seção 11). Testes: tests/unit/test_teclado_ligacao.py.

O controlador (`teclado_edicao.py`, T2) decide o que cada tecla faz e devolve EFEITOS; `teclado_ui.py`, a única peça com Qt, é a janela de
verdade. Entre os dois está esta ligação. A janela lhe entrega o que acontece (tecla apertada, tecla solta, o tique do relógio, a seleção que
mudou, o foco que saiu) e ela:

- decide se a tecla é consumida (a janela a retém) ou segue para o Qt;
- executa os efeitos do controlador, na ordem, chamando a PORTA (o que a janela de verdade oferece; `Porta`);
- depois de CADA chamada ao controlador compara o estado de antes com o de agora e acerta dois interruptores: os atalhos de automação ficam
  suspensos enquanto o estado é a captura de tecla (T3-7), e o relógio de ~30 Hz fica ligado enquanto é tempo ou espera (T3-3). Quem manda é o
  ESTADO, não o efeito: toda saída da captura (confirmar, Esc, Enter duplo, descartar) retoma os atalhos, inclusive as que ninguém previu;
- diz o que aconteceu na barra de status (a dica do estado, o valor em edição, a frase do que mudou mais "Ctrl+Z desfaz", ou a recusa);
- segura qualquer erro (T3-13): uma exceção num filtro de eventos não pode escapar para o Qt nem deixar a tabela presa numa edição.

O que a janela de verdade chama, e só isto: do filtro de eventos, `tecla_pressionada(tecla, repeticao)` e `tecla_solta(nome)`; do relógio,
`tique()`; da janela do programa, `aplicativo_resolvido(valor)`; da tabela, `selecao_mudou()`, `perdeu_foco()` e `ganhou_foco()`; de tudo o mais
que invalide a edição (a janela desativada, o mapa trocado), `descartar()`. E o que ela pergunta: `editando()` (o Esc do aplicativo cede enquanto
houver edição) e `capturando()` (só a captura distingue o teclado numérico). Com o comando novo (T3b, emenda A8) ela também pergunta `criando_novo()`, pede
`cancelar_o_novo()` antes de gravar o mapa, guardá-lo no histórico, desfazer/refazer ou trocá-lo, e consulta `reter_combinacao(tecla)` no filtro da tabela. E a A8c
(T4b-8): a cada tecla com Ctrl e/ou Alt que chega à tabela ela conta `combinacao_chegou(tecla)`, antes de perguntar `reter_combinacao`, para a captura de uma tecla
não ficar com o toque do Ctrl (ou do Alt) que antecedeu a letra como proposta.

As regras sobre quais teclas a ligação consome:

- Ctrl e Alt voltam inteiros para a janela, em qualquer estado, e nem chegam a `pressionar` do controlador (Ctrl+Z desfaz mesmo no meio de uma edição, e
  isso a descarta: T3-8). A única coisa que a combinação faz ao controlador é retirar a proposta de um modificador sozinho (`combinacao_chegou`, A8c);
- navegando, só quatro teclas são dela (Enter, Shift+Enter, F2 e o apóstrofo: `TECLAS_DO_ESTADO`), e só elas consultam a porta. Sem linha
  selecionada seguem o caminho antigo; com duas ou mais, são consumidas com uma dica (T3-4);
- a REPETIÇÃO do sistema (tecla segurada) nunca chega ao controlador e é consumida SE o aperto que a originou foi consumido; senão segue para o
  Qt. É um refinamento do T3-3, no mesmo espírito, que cobre todos os estados com uma regra só: segurar ↓ continua rolando as linhas, segurar a
  tecla que confirmou não vira busca por letra na tabela, e segurar o Esc que cancelou não chega ao Esc do aplicativo (T3-9). Quem decide é
  sempre o último aperto da tecla; a soltura apenas encerra o consumo.

O COMANDO NOVO (T3b). Navegando, o `Insert` sozinho (sem Shift: Shift+Insert cola) abre o seletor de tipo (`teclado_novo.SeletorDeTipo`), que fala na
barra de status; enquanto ele está aberto recebe as teclas no lugar do controlador. A letra de um tipo pede à janela o comando PROVISÓRIO
(`Porta.criar_novo`: desativado, válido, no lugar do botão ＋) e o controlador abre a edição dele (`abrir_novo`). A vida do comando novo acaba em UM só
lugar (`_acabar_o_novo`), por um de dois caminhos: o `Desmarcar` do controlador o CONFIRMA (`Porta.confirmar_novo`: ativa o comando e avisa a janela uma
vez, o que dá o arquivo e um passo do Ctrl+Z); o `Cancelar`, o descarte, a recusa de uma gravação ou da confirmação e o erro o REMOVEM
(`Porta.remover_novo`: o mapa volta idêntico). Quem manda é o `Desmarcar`, não a gravação: apertar a tecla que já era a padrão não grava nada e mesmo assim
cria. As gravações no provisório são só de conteúdo (tecla, botão, texto, programa); o tempo e a espera num comando novo são um erro (T3b-14).
"""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import replace
from typing import Protocol, runtime_checkable

from .core import InputType, _append_runtime_log
from .teclado_aplicar import Resultado, nome_do_processo, resumo_do_conteudo
from .teclado_edicao import (DICA_NAVEGANDO, TECLAS_DO_ESTADO, AbrirAplicativo, AbrirBarraLateral, AbrirTexto, AplicarAlvo, AplicarEspera, AplicarTempo,
                             AplicarTexto, Bip, Cancelar, Desmarcar, Dica, EdicaoPorTeclado, EditarCelula, Estado, FecharEditor, IniciarCaptura, LinhaInfo,
                             Marcar, MostrarValor, ProporTecla, Resposta, Tecla, chave_da_tecla, formatar_segundos, rotulo_do_botao)
from .teclado_novo import FecharSeletor, PedirBarraLateral, PedirNovo, SeletorDeTipo

SEGUNDOS_DA_MENSAGEM = 6.0  # quanto tempo a frase de "o que mudou" fica na barra de status (T3-12)
MENSAGEM_DO_ERRO = "Algo deu errado na edição pelo teclado; nada foi gravado."
MENSAGEM_DO_ERRO_GRAVADO = "Algo deu errado na edição pelo teclado, mas a mudança foi gravada: confira (Ctrl+Z desfaz)."
_NADA_GRAVADO = "Nada foi gravado."
TECLA_DO_NOVO = "INSERT"                      # a `chave_da_tecla` que abre o seletor: o Insert SOZINHO (T3b-1)
ROTULO_DO_NOVO = "Adicionar comando"          # o passo do histórico do comando novo (a barra lateral grava "Alteração"; o teclado dá nome ao passo de propósito: T3b-4)
MENSAGEM_DO_CANCELAMENTO = "Cancelado: nenhum comando foi criado."
MENSAGEM_DA_BARRA = "Barra lateral aberta para um comando novo."
_NADA_CRIADO = "Nada foi criado."

_NAVEGACAO = frozenset(TECLAS_DO_ESTADO[Estado.NAVEGANDO])
_DESFAZER_E_REFAZER = frozenset({"Z", "Y"})  # com Ctrl, a tabela e a janela os tratam como desfazer e refazer: seguem, para a janela cancelar a criação (A8)
_AJUSTES = frozenset({Estado.TEMPO, Estado.ESPERA})  # os estados em que o relógio roda

# Os rótulos do histórico (T3-14) e a frase de cada gravação de tecla, botão e programa: quem os distingue é o ESTADO de onde a gravação veio.
_ALVO_POR_ESTADO: dict[Estado, tuple[str, Callable[[str], str]]] = {
    Estado.TECLA: ("Editar tecla", lambda valor: f"Tecla trocada para {valor}"),
    Estado.BOTAO: ("Editar botão", lambda valor: f"Botão do mouse trocado para {rotulo_do_botao(valor)}"),
    Estado.APLICATIVO: ("Editar programa", lambda valor: f"Programa trocado para {nome_do_processo(valor) or valor}"),
}
ROTULO_TEXTO, ROTULO_TEMPO, ROTULO_ESPERA = "Editar texto", "Editar tempo apertado", "Editar espera"

# Cada efeito do controlador tem UM tratamento (o nome do método). Um teste confere que são exatamente as 17 classes do T2.
_TRATAMENTO: dict[type, str] = {
    Marcar: "_marcar", Desmarcar: "_fim_da_edicao", Cancelar: "_fim_da_edicao", FecharEditor: "_fechar_editor", IniciarCaptura: "_iniciar_captura",
    ProporTecla: "_propor_tecla", Bip: "_bip", AbrirTexto: "_abrir_texto", AbrirAplicativo: "_abrir_aplicativo", AplicarAlvo: "_aplicar_alvo",
    AplicarTexto: "_aplicar_texto", AplicarTempo: "_aplicar_tempo", AplicarEspera: "_aplicar_espera", Dica: "_dica", MostrarValor: "_mostrar_valor",
    AbrirBarraLateral: "_abrir_barra_lateral", EditarCelula: "_editar_celula",
}
EFEITOS_TRATADOS: tuple[type, ...] = tuple(_TRATAMENTO)

# Os efeitos do seletor de tipo (`teclado_novo.py`): o `Dica` é o mesmo do controlador, e os outros três são dele. Um teste confere que são exatamente estes.
_TRATAMENTO_DO_SELETOR: dict[type, str] = {Dica: "_dica", PedirNovo: "_pedir_novo", PedirBarraLateral: "_pedir_barra_lateral", FecharSeletor: "_fechar_seletor"}
EFEITOS_DO_SELETOR_TRATADOS: tuple[type, ...] = tuple(_TRATAMENTO_DO_SELETOR)


@runtime_checkable
class Porta(Protocol):
    """O que a janela de verdade (`teclado_ui.py`) oferece à ligação. Os testes usam uma porta falsa que cumpre a mesma lista.

    As quatro `aplicar_*` gravam no mapa pelas regras da barra lateral (`teclado_aplicar.py`), conferindo antes que o comando ainda é o que foi
    marcado, e devolvem o `Resultado`; `rotulo` é o nome do passo no histórico (o que o Ctrl+Z desfaz). `dica(texto, segundos)` com `segundos`
    igual a 0 é a dica que fica até ser trocada; com mais que 0 é uma mensagem passageira, e a dica que ficou volta depois."""

    # ---- leitura
    def quantas_linhas_selecionadas(self) -> int: ...
    def linha_atual(self) -> LinhaInfo | None: ...        # a ficha do comando da única linha selecionada
    def texto_do_editor(self) -> str: ...                  # o que está no editor de texto em linha agora
    # ---- ação
    def marcar(self, linha: int) -> None: ...              # destaca a linha em edição (e guarda o que a conferência da gravação precisa)
    def desmarcar(self) -> None: ...                       # fim da edição: fecha o que estiver aberto, tira a marca e o valor mostrado
    def fechar_editor(self) -> None: ...                   # fecha o editor de texto sem aplicar, a linha segue marcada
    def abrir_texto(self, linha: int, atual: str) -> None: ...
    def abrir_aplicativo(self, linha: int, atual: str) -> None: ...  # janela NÃO bloqueante: o resultado volta por `aplicativo_resolvido`
    def propor_tecla(self, nome: str) -> None: ...
    def bip(self) -> None: ...
    def aplicar_alvo(self, linha: int, valor: str, rotulo: str) -> Resultado: ...
    def aplicar_texto(self, linha: int, texto: str, rotulo: str) -> Resultado: ...
    def aplicar_tempo(self, linha: int, valor: float, rotulo: str) -> Resultado: ...
    def aplicar_espera(self, linha: int, valor: float, rotulo: str) -> Resultado: ...
    def dica(self, texto: str, segundos: float = 0.0) -> None: ...
    def mostrar_valor(self, texto: str) -> None: ...
    def limpar_dica(self) -> None: ...                     # a barra de status só é limpa se a mensagem ainda for a nossa
    def abrir_barra_lateral(self, linha: int) -> None: ...
    def editar_celula(self, linha: int) -> None: ...
    def suspender_atalhos(self, suspender: bool) -> None: ...
    def ligar_relogio(self, ligar: bool) -> None: ...
    # ---- o comando novo (T3b, Insert): a janela cria o provisório no mapa e a ligação decide se ele fica ou sai
    def posicao_do_novo(self) -> int | None: ...           # o número (coluna "#") da linha que o comando novo teria; None se não há mapa aberto
    def criar_novo(self, tipo: InputType) -> LinhaInfo: ...  # põe o provisório DESATIVADO no mapa, seleciona a linha e devolve a ficha dele
    def confirmar_novo(self, rotulo: str) -> Resultado: ...  # ativa o provisório e avisa a janela UMA vez (arquivo e histórico); recusa deixa-o como estava
    def remover_novo(self) -> bool: ...                    # tira o provisório (mapa e seleção como antes dele); True se havia um pendente, False se não
    def abrir_barra_de_novo(self) -> None: ...             # a barra lateral de adicionar comando, no lugar do botão ＋, sem criar nada


class LigacaoDoTeclado:
    """Uma por janela. Ver a docstring do módulo; os métodos públicos são o que a janela de verdade chama."""

    def __init__(self, porta: Porta, relogio: Callable[[], float] = time.monotonic, controlador: EdicaoPorTeclado | None = None) -> None:
        self._porta = porta
        self._relogio = relogio
        self._controlador = controlador if controlador is not None else EdicaoPorTeclado()
        self._estado = self._controlador.estado   # o estado para o qual os interruptores já foram acertados
        self._seguradas: set[str] = set()         # as teclas cujo último aperto foi consumido
        self._pendente = ""                       # a frase de "o que mudou", à espera do fim da edição para aparecer depois da dica da navegação
        self._gravou = False                      # alguma gravação deu certo na chamada em curso (o aviso de erro precisa saber)
        self._fundo = 0                           # a profundidade das chamadas aninhadas (o Qt pode nos chamar de volta no meio de um efeito)
        self._geracao = 0                         # sobe a cada edição descartada: o que sobrou dos efeitos dela já não vale
        self._seletor = SeletorDeTipo()           # o seletor de tipo do Insert (T3b-1): aberto, é ele quem recebe as teclas
        self._novo = False                        # há um comando novo no ar: o provisório pode estar no mapa, desativado (T3b-4)
        self._criando = False                     # ... e a edição dele ainda não abriu (entre `criar_novo` e `abrir_novo`: T3b, A6)
        self._ficha: LinhaInfo | None = None      # o conteúdo do comando novo (a ficha da janela e o que foi gravado depois): dele sai a frase "criado"
        self._recusa: str | None = None           # a recusa de uma gravação do comando novo: o `Desmarcar` seguinte o remove e diz isto (T3b-7)
        self._confirmando = False                 # dentro de `Porta.confirmar_novo`: se estourar, o erro precisa saber se a janela já ativou o comando

    # ---- o que a janela pergunta -----------------------------------------------------------------------------------------
    def editando(self) -> bool:
        """Há uma edição em curso, ou o seletor de tipo aberto? (o Esc do aplicativo cede enquanto houver: T3-9)"""
        return self._seletor.aberto or self._controlador.estado != Estado.NAVEGANDO

    def capturando(self) -> bool:
        """O estado é a captura de tecla? É quando o teclado numérico tem nomes próprios (NUM5, NUMENTER...)."""
        return self._controlador.estado == Estado.TECLA

    def criando_novo(self) -> bool:
        """Há um comando novo sendo criado? O seletor de tipo aberto, o comando novo em edição (o provisório está no mapa, desativado) ou o Qt nos chamando de
        volta de dentro de `criar_novo`. É o que a janela pergunta antes de gravar, guardar no histórico ou trocar de mapa (A8). Uma edição comum, de um
        comando que já existe, não conta: ela não põe nada no mapa."""
        return bool(self._seletor.aberto or self._novo or self._criando)

    def reter_combinacao(self, tecla: Tecla) -> bool:
        """O filtro da tabela deve RETER esta tecla com Ctrl e/ou Alt? Sim, enquanto há um comando novo no ar: Ctrl+V colaria os comandos da área de
        transferência ao lado do provisório e Ctrl+X o recortaria. Ctrl+Z e Ctrl+Y não: quem os trata é a janela (`_undo_map`, `_redo_map`), que cancela a
        criação em vez de mexer no histórico, e o filtro tem de deixá-los chegar lá (o Ctrl+Z do atalho do Qt nem passa pelo filtro, mas com o desfazer sem
        nada para desfazer a ação está desativada e a tecla vem à tabela). Só responde: as teclas comuns são da `tecla_pressionada`."""
        if not (tecla.ctrl or tecla.alt):
            return False
        if tecla.ctrl and tecla.nome.upper() in _DESFAZER_E_REFAZER:
            return False
        return self.criando_novo()

    # ---- o que a janela conta --------------------------------------------------------------------------------------------
    def tecla_pressionada(self, tecla: Tecla, repeticao: bool = False) -> bool:
        """Uma tecla foi apertada. Devolve se a janela deve RETÊ-LA (verdadeiro) ou deixá-la seguir para o Qt (falso)."""
        if tecla.ctrl or tecla.alt:
            return False
        identidade = tecla.nome.upper() or tecla.texto or "?"
        if repeticao:
            return identidade in self._seguradas
        consumida = self._guardado(lambda: self._processar(tecla))
        if consumida:
            self._seguradas.add(identidade)
        else:
            self._seguradas.discard(identidade)
        return consumida

    def combinacao_chegou(self, tecla: Tecla) -> None:
        """A janela conta que uma tecla com Ctrl e/ou Alt chegou à tabela, retida ou não (A8c, T4b-8): a proposta da captura que era só o modificador que a antecedeu
        sai (`EdicaoPorTeclado.combinacao_chegou` decide e explica). A janela chama ANTES de perguntar `reter_combinacao`, que continua só respondendo: as duas olham
        a mesma tecla, e esta é a que mexe. Não devolve nada porque não decide o destino da tecla (`tecla_pressionada` continua deixando Ctrl/Alt para o Qt). Uma tecla
        sem Ctrl e sem Alt não é combinação: nem chega ao controlador, e a porta não é tocada."""
        if not (tecla.ctrl or tecla.alt):
            return
        self._guardado(lambda: self._entregar(self._controlador.combinacao_chegou(tecla)))

    def tecla_solta(self, nome: str) -> bool:
        """Uma tecla foi solta: a seta que estava contando fixa o valor do instante."""
        self._seguradas.discard(nome.upper())
        return self._guardado(lambda: self._entregar(self._controlador.soltar(nome, self._relogio())))

    def tique(self) -> None:
        """O relógio de ~30 Hz (ligado só em tempo e espera): a rampa da seta segurada anda pelo relógio, não pela repetição de tecla do sistema."""
        self._guardado(lambda: self._entregar(self._controlador.tique(self._relogio())))

    def aplicativo_resolvido(self, valor: str | None) -> None:
        """A janela do programa fechou: o programa escolhido, ou None se foi cancelada."""
        self._guardado(lambda: self._entregar(self._controlador.conteudo_resolvido(valor)))

    def descartar(self) -> None:
        """O que estava em edição já não vale (T3-8): a janela foi desativada, o mapa mudou por baixo, o editor perdeu o foco..."""
        self._guardado(self._descartando)

    def cancelar_o_novo(self) -> bool:
        """A janela vai gravar o mapa, guardar uma foto dele no histórico (desfazer e refazer incluídos) ou trocá-lo: o comando novo que ainda está no ar não
        pode ir junto, porque o provisório mora, desativado, no mapa ao vivo (A8). Cancela a criação como o Esc: o seletor fecha ou o provisório sai (mapa e
        seleção como antes), a dica da navegação volta e a frase diz que nenhum comando foi criado. Devolve se havia criação no ar; sem ela não faz nada
        (a edição comum de um comando que já existe segue). Chamada de dentro da confirmação, é um nada: ali o comando já é de verdade."""
        if not self.criando_novo():
            return False
        self._guardado(self._cancelando_o_novo)
        return True

    def selecao_mudou(self) -> None:
        """A seleção da tabela mudou (inclui o `refresh` de um desfazer e a linha do tempo selecionando): descarta."""
        self.descartar()

    def perdeu_foco(self) -> None:
        """A tabela perdeu o foco (a janela só chama quando não foi para o editor de texto nem para a janela do programa): descarta e limpa a dica."""
        self.descartar()
        self._tentar("limpar a dica", self._porta.limpar_dica)

    def ganhou_foco(self) -> None:
        """A tabela ganhou o foco: a dica da navegação, se não há edição em curso."""
        if not self.editando():
            self._tentar("mostrar a dica", lambda: self._porta.dica(DICA_NAVEGANDO, 0.0))

    # ---- o miolo ----------------------------------------------------------------------------------------------------------
    def _guardado(self, trabalho: Callable[[], bool]) -> bool:
        """Roda `trabalho` e acerta os interruptores. Qualquer exceção, de qualquer peça, vira o caminho do T3-13 e a tecla é consumida."""
        if self._fundo == 0:
            self._gravou = False
        self._fundo += 1
        try:
            consumida = trabalho()
            self._sincronizar()
        except Exception as erro:  # noqa: BLE001 - tudo o que sair de um efeito, da porta ou do controlador
            self._falhou(erro)
            consumida = True
        finally:
            self._fundo -= 1
        return consumida

    def _processar(self, tecla: Tecla) -> bool:
        if self._seletor.aberto:
            return self._entregar(self._seletor.pressionar(tecla))  # o seletor só abre navegando: o controlador não vê nada enquanto ele está aberto
        estado = self._controlador.estado
        linha: LinhaInfo | None = None
        texto: str | None = None
        if estado == Estado.NAVEGANDO:
            chave = chave_da_tecla(tecla)
            if chave == TECLA_DO_NOVO:
                return self._abrir_o_seletor()
            if chave not in _NAVEGACAO:
                return False  # a digitação comum não custa uma consulta à janela
            selecionadas = self._porta.quantas_linhas_selecionadas()
            if selecionadas == 0:
                return False
            if selecionadas > 1:
                self._porta.dica(f"Escolha um só comando para editar com o teclado (há {selecionadas} selecionados)", SEGUNDOS_DA_MENSAGEM)
                return True
            linha = self._porta.linha_atual()
            if linha is None:
                return False
        elif estado == Estado.TEXTO and tecla.nome.upper() == "ENTER":
            texto = self._porta.texto_do_editor()  # só o Enter confirma: as outras teclas são do editor
        return self._entregar(self._controlador.pressionar(tecla, self._relogio(), linha, texto))

    def _abrir_o_seletor(self) -> bool:
        """O Insert sozinho, navegando (T3b-1): abre o seletor com o número da linha que o comando novo teria. Não depende da seleção (o botão ＋ também
        não) e, sem mapa aberto, a tecla segue o caminho dela."""
        numero = self._porta.posicao_do_novo()
        if numero is None:
            return False
        return self._entregar(self._seletor.abrir(numero))

    def _entregar(self, resposta: Resposta) -> bool:
        self._executar(resposta.efeitos)
        return resposta.consumida

    def _descartando(self) -> bool:
        if self._criando:
            # O provisório já está no mapa e a edição dele ainda não abriu (o Qt nos chamou de volta DENTRO de `criar_novo`): só a ligação sabe disso.
            # Cancela a criação, e o `_pedir_novo`, quando a janela devolver o controle, vê a geração mudada e não abre nada.
            self._geracao += 1
            self._acabar_o_novo(confirmar=False)
            self._porta.dica(DICA_NAVEGANDO, 0.0)
            self._mostrar_pendente()
            return False
        resposta = self._seletor.descartar()                    # o seletor aberto fecha, em silêncio (T3b-9)
        if not resposta.efeitos:
            resposta = self._controlador.descartar()            # a edição em curso, se há (e, se era de um comando novo, o provisório sai com ela)
        if resposta.efeitos:
            self._geracao += 1  # havia uma edição: se este descarte veio no meio dos efeitos de outra chamada, o resto deles já não vale
        return self._entregar(resposta)

    def _cancelando_o_novo(self) -> bool:
        """O trabalho de `cancelar_o_novo`: o descarte de sempre, mais a frase com o seletor aberto. O descarte que vem do Qt fecha o seletor em silêncio
        (T3b-9: o dono mudou de linha, de foco...), mas aqui a janela cancelou o que o dono estava fazendo por causa de um Ctrl+Z, de um salvar...: ele
        merece ouvir, como no Esc, que nenhum comando foi criado. Com o comando novo em edição a frase já vem do `Cancelar` do controlador."""
        no_seletor = self._seletor.aberto
        consumida = self._descartando()
        if no_seletor:
            self._pendente = MENSAGEM_DO_CANCELAMENTO
            self._mostrar_pendente()
        return consumida

    def _executar(self, efeitos: tuple) -> None:
        geracao = self._geracao
        for efeito in efeitos:
            if self._geracao != geracao:
                break  # a edição foi descartada no meio (um evento do Qt causado pelo próprio efeito): não abrir editor para uma edição que acabou
            tratamento = _TRATAMENTO.get(type(efeito)) or _TRATAMENTO_DO_SELETOR.get(type(efeito))
            if tratamento is None:
                raise TypeError(f"efeito sem tratamento: {type(efeito).__name__}")
            getattr(self, tratamento)(efeito)
        self._mostrar_pendente()

    def _sincronizar(self, protegido: bool = False) -> None:
        """Acerta os dois interruptores pelo estado do controlador, comparando com o último estado acertado (T3-7 e T3-3)."""
        antes, agora = self._estado, self._controlador.estado
        self._estado = agora  # antes de chamar a porta: uma porta que falha não faz o mesmo pedido de novo na limpeza
        fazer = self._tentar if protegido else (lambda _o_que, chamada: chamada())
        if (antes == Estado.TECLA) != (agora == Estado.TECLA):
            fazer("acertar a suspensão dos atalhos", lambda: self._porta.suspender_atalhos(agora == Estado.TECLA))
        if (antes in _AJUSTES) != (agora in _AJUSTES):
            fazer("acertar o relógio", lambda: self._porta.ligar_relogio(agora in _AJUSTES))

    def _falhou(self, erro: BaseException) -> None:
        """T3-13 e T3b-12: registra, fecha o seletor, descarta a edição, tira a marca, REMOVE o comando novo se havia um no ar, avisa e acerta os
        interruptores. Nada aqui pode levantar de novo. "A mudança foi gravada" só se alguma gravação deu certo ou se o comando novo chegou a ser
        confirmado (a confirmação estourou DEPOIS de a janela o ativar: `remover_novo` responde que já não havia provisório)."""
        _append_runtime_log(f"TECLADO_EDICAO erro={type(erro).__name__}: {erro} estado={self._estado.value}")
        gravou, self._pendente = self._gravou, ""
        no_ar, confirmando = self._novo, self._confirmando
        self._novo = self._criando = self._confirmando = False   # antes das chamadas à porta: o que vier de volta do Qt já não encontra comando novo
        self._ficha = self._recusa = None
        self._tentar("fechar o seletor", self._seletor.descartar)
        self._tentar("descartar a edição", self._controlador.descartar)
        self._tentar("tirar a marca", self._porta.desmarcar)
        if no_ar or confirmando:
            havia = self._tirar_o_novo()
            gravou = gravou or (confirmando and not havia)
        self._tentar("mostrar a dica da navegação", lambda: self._porta.dica(DICA_NAVEGANDO, 0.0))
        self._tentar("avisar o erro", lambda: self._porta.dica(MENSAGEM_DO_ERRO_GRAVADO if gravou else MENSAGEM_DO_ERRO, SEGUNDOS_DA_MENSAGEM))
        self._tentar("acertar os interruptores", lambda: self._sincronizar(protegido=True))

    @staticmethod
    def _tentar(o_que: str, chamada: Callable[[], object]) -> None:
        try:
            chamada()
        except Exception as erro:  # noqa: BLE001 - a limpeza de um erro não pode ter erro que escape
            _append_runtime_log(f"TECLADO_EDICAO falha ao {o_que}: {type(erro).__name__}: {erro}")

    def _tirar_o_novo(self) -> bool:
        """`Porta.remover_novo` como limpeza de erro, sem deixar nada escapar. True se havia um provisório pendente (tirado) e False se a porta diz que
        não havia. Se a própria porta estoura, vale True: o provisório pode ter ficado (desativado e válido: o dono o apaga) e nada indica que foi criado."""
        try:
            return bool(self._porta.remover_novo())
        except Exception as erro:  # noqa: BLE001 - a limpeza de um erro não pode ter erro que escape
            _append_runtime_log(f"TECLADO_EDICAO falha ao remover o comando novo: {type(erro).__name__}: {erro}")
            return True

    def _mostrar_pendente(self) -> None:
        if self._pendente:
            frase, self._pendente = self._pendente, ""
            self._porta.dica(frase, SEGUNDOS_DA_MENSAGEM)

    def _gravado(self, descricao: str, resultado: Resultado) -> None:
        """A frase do que aconteceu fica pendente até o fim da edição, para aparecer DEPOIS da dica da navegação (senão a dica a cobriria)."""
        if resultado.ok:
            self._gravou = True
            aviso = f" {resultado.aviso}" if resultado.aviso else ""
            self._pendente = f"{descricao}.{aviso} Ctrl+Z desfaz."
        else:
            self._pendente = resultado.mensagem or _NADA_GRAVADO

    # ---- um tratamento por efeito ---------------------------------------------------------------------------------------
    def _marcar(self, efeito: Marcar) -> None:
        self._porta.marcar(efeito.linha)

    def _fim_da_edicao(self, efeito: Desmarcar | Cancelar) -> None:
        self._porta.desmarcar()
        if self._novo:
            self._acabar_o_novo(confirmar=isinstance(efeito, Desmarcar))  # o Desmarcar confirma; o Cancelar remove
        self._porta.dica(DICA_NAVEGANDO, 0.0)
        self._mostrar_pendente()

    def _fechar_editor(self, _efeito: FecharEditor) -> None:
        self._porta.fechar_editor()

    def _iniciar_captura(self, _efeito: IniciarCaptura) -> None:
        """A captura não tem campo: é a tabela mesma que recebe a tecla (T3-5). Quem a acompanha é a suspensão dos atalhos, decidida pelo estado."""

    def _propor_tecla(self, efeito: ProporTecla) -> None:
        self._porta.propor_tecla(efeito.nome)

    def _bip(self, _efeito: Bip) -> None:
        self._porta.bip()

    def _abrir_texto(self, efeito: AbrirTexto) -> None:
        self._porta.abrir_texto(efeito.linha, efeito.atual)

    def _abrir_aplicativo(self, efeito: AbrirAplicativo) -> None:
        self._porta.abrir_aplicativo(efeito.linha, efeito.atual)

    def _aplicar_alvo(self, efeito: AplicarAlvo) -> None:
        if self._estado not in _ALVO_POR_ESTADO:
            raise RuntimeError(f"AplicarAlvo vindo do estado {self._estado.value}: só a captura, o botão e o programa gravam um alvo")
        rotulo, frase = _ALVO_POR_ESTADO[self._estado]
        if self._novo:
            self._gravado_do_novo(self._porta.aplicar_alvo(efeito.linha, efeito.valor, ROTULO_DO_NOVO), alvo=efeito.valor)
            return
        self._gravado(frase(efeito.valor), self._porta.aplicar_alvo(efeito.linha, efeito.valor, rotulo))

    def _aplicar_texto(self, efeito: AplicarTexto) -> None:
        if self._novo:
            self._gravado_do_novo(self._porta.aplicar_texto(efeito.linha, efeito.texto, ROTULO_DO_NOVO), texto=efeito.texto)
            return
        self._gravado("Texto trocado", self._porta.aplicar_texto(efeito.linha, efeito.texto, ROTULO_TEXTO))

    def _aplicar_tempo(self, efeito: AplicarTempo) -> None:
        self._sem_tempo_no_novo("AplicarTempo")
        self._gravado(f"Tempo apertado: {formatar_segundos(efeito.valor)}", self._porta.aplicar_tempo(efeito.linha, efeito.valor, ROTULO_TEMPO))

    def _aplicar_espera(self, efeito: AplicarEspera) -> None:
        self._sem_tempo_no_novo("AplicarEspera")
        numero = formatar_segundos(efeito.valor)
        descricao = f"Começa em {numero}" if efeito.linha == 0 else f"Espera antes do comando: {numero}"
        self._gravado(descricao, self._porta.aplicar_espera(efeito.linha, efeito.valor, ROTULO_ESPERA))

    def _dica(self, efeito: Dica) -> None:
        self._porta.dica(efeito.texto, 0.0)

    def _mostrar_valor(self, efeito: MostrarValor) -> None:
        self._porta.mostrar_valor(efeito.texto)

    def _abrir_barra_lateral(self, efeito: AbrirBarraLateral) -> None:
        self._porta.abrir_barra_lateral(efeito.linha)

    def _editar_celula(self, efeito: EditarCelula) -> None:
        self._porta.editar_celula(efeito.linha)

    # ---- o comando novo (T3b) -------------------------------------------------------------------------------------------
    def _fechar_seletor(self, efeito: FecharSeletor) -> None:
        """O seletor fechou: a dica da navegação volta. Pelo Esc diz que nada foi criado; por descarte (seleção, foco, janela) fecha em silêncio."""
        self._porta.dica(DICA_NAVEGANDO, 0.0)
        if efeito.por_esc:
            self._pendente = MENSAGEM_DO_CANCELAMENTO

    def _pedir_barra_lateral(self, _efeito: PedirBarraLateral) -> None:
        """B no seletor: o botão do mouse é o do formulário da barra lateral, no lugar em que o ＋ o poria (T3b-2). A dica da navegação sai ANTES de a
        barra abrir: se o foco for para ela, a barra de status limpa a dica, e a mensagem vem por último."""
        self._porta.dica(DICA_NAVEGANDO, 0.0)
        self._porta.abrir_barra_de_novo()
        self._pendente = MENSAGEM_DA_BARRA

    def _pedir_novo(self, efeito: PedirNovo) -> None:
        """O dono escolheu o tipo: a janela põe o provisório no mapa e o controlador abre a edição dele (T3b-4). Entre as duas coisas a ligação está
        "criando": um descarte que o Qt provoque aí (o provisório já está no mapa, a edição ainda não abriu) cancela a criação em vez de ser ignorado."""
        geracao = self._geracao
        self._novo, self._criando, self._ficha, self._recusa = True, True, None, None
        ficha = self._porta.criar_novo(efeito.tipo)
        if self._geracao != geracao:
            return  # descartado no meio da criação: o descarte já removeu o provisório e a edição não deve abrir
        self._ficha = ficha
        resposta = self._controlador.abrir_novo(self._relogio(), ficha)
        self._criando = False   # daqui em diante é o controlador que sabe se há edição: o descarte passa por ele
        self._entregar(resposta)

    def _gravado_do_novo(self, resultado: Resultado, **campos: str) -> None:
        """A gravação do conteúdo no provisório (só conteúdo: T3b-14). Se deu certo, a ficha acompanha (é dela que sai a frase "criado"); se foi
        recusada, o `Desmarcar` que vem a seguir REMOVE em vez de confirmar, e a recusa é a frase (T3b-7). Aqui nada fica pendente e o `_gravou` não
        sobe: antes da confirmação não existe "mudança gravada"."""
        if not resultado.ok:
            self._recusa = resultado.mensagem or _NADA_CRIADO
        elif self._ficha is not None:
            self._ficha = replace(self._ficha, **campos)

    def _sem_tempo_no_novo(self, efeito: str) -> None:
        if self._novo:
            raise RuntimeError(f"{efeito} num comando novo: o provisório só recebe conteúdo; o tempo e a espera se ajustam depois, no comando criado (T3b-14)")

    def _acabar_o_novo(self, confirmar: bool) -> None:
        """O fim da vida do comando novo, num lugar só: CONFIRMA (o `Desmarcar` do controlador, sem nenhuma gravação recusada) ou REMOVE (o `Cancelar`,
        o descarte, a recusa de uma gravação ou da confirmação). Deixa a frase do desfecho pendente: quem chama a mostra depois da dica da navegação.

        O estado do comando novo é zerado ANTES de qualquer chamada à porta: o Qt pode nos chamar de volta dentro dela (a tabela refeita avisa que a
        seleção mudou) e ali já não há comando novo para cancelar; e uma porta que estoura não deixa a ligação achando que a edição seguinte é nova.
        A frase só é escolhida DEPOIS da chamada, para um descarte aninhado não mostrá-la antes da dica da navegação."""
        ficha, recusa = self._ficha, self._recusa
        self._novo = self._criando = False
        self._ficha = self._recusa = None
        if confirmar and recusa is None and ficha is not None:
            self._confirmando = True
            resultado = self._porta.confirmar_novo(ROTULO_DO_NOVO)
            self._confirmando = False
            if resultado.ok:
                self._gravou = True
                resumo = resumo_do_conteudo(ficha.tipo, ficha.alvo, ficha.texto)
                self._pendente = f"Comando novo criado no #{ficha.indice + 1}: {resumo}. Ctrl+Z desfaz."
                return
            recusa = resultado.mensagem or _NADA_CRIADO
        self._porta.remover_novo()
        self._pendente = MENSAGEM_DO_CANCELAMENTO if recusa is None else recusa
