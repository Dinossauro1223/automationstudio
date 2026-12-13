"""O foco do teclado da janela principal (25.9, T4a) SEM o Qt de verdade: as REGRAS de automationstudio/teclado_foco_ui.py, com widgets de mentira.

Ficha: md/FICHA_TECLADO_T4_25_9.md. O que o Qt entrega (a tecla que passa pelo filtro do aplicativo, o foco que de fato cai, a barra que rola, o anel do foco) só o
Qt de verdade prova, em tests/gui/test_teclado_foco_janela.py (Actions). Aqui se provam as decisões que o módulo toma por conta própria, antes de gastar uma rodada lá:

- QUEM É PARADA DE TAB (`_e_parada_de_tab`). Nasceu de um achado da revisão, antes da primeira rodada do Actions: a regra "o Qt pula quem tem outro widget fazendo o foco
  por ele" deixava de fora a caixa numérica (o campo de texto de dentro faz o foco por ela), que é o primeiro campo da página "Execução": a seta ↓ da guia pularia para
  o campo seguinte. A caixa numérica É uma parada (o foco cai no campo de dentro); o que o Qt pula, indo para a frente, é a janela de rolagem de uma área;
- A ORDEM DO TAB DAS GUIAS (`_ordenar_o_tab`), medida contra um modelo da corrente de foco do Qt com as DUAS regras de percurso que o Qt já teve (a antiga pula o widget
  que tem procurador de foco; a atual o trata como o do procurador) para que a ordem não dependa de qual delas vale: cada guia logo antes dos campos da página dela, o rodapé
  depois, a guia atual outra vez depois do rodapé, e NENHUM widget composto movido (o `setTabOrder` leva o campo de dentro e deixaria a entrada do composto solta);
- a ESCOLHA DO FOCO (`_primeira_parada`, `foco_inicial`, `_entrar` da faixa de guias, `foco_na_barra`, `devolver_o_foco`) e o FILTRO DE ENTER (`FiltroDeEnter`).

O modelo da corrente de foco (`_Cadeia`) reproduz o que o `QWidget::setTabOrder` e o percurso do Tab fazem segundo o código-fonte do Qt; é uma suposição escrita, não
uma prova do Qt: quem a confirma é o teste de GUI da ordem do Tab das seis páginas.
"""
import types

import pytest

from automationstudio import teclado_foco_ui as tfu

# ------------------------------------------------------------------------------------------------ o Qt de mentira que o módulo consulta
_QT = types.SimpleNamespace(
    NoFocus=0, TabFocus=1, ClickFocus=2, StrongFocus=11, WheelFocus=15,
    TabFocusReason="tab", OtherFocusReason="outro",
    Key_Return=0x01000004, Key_Enter=0x01000005, Key_Space=0x20,
    ControlModifier=0x04000000, ShiftModifier=0x02000000, AltModifier=0x08000000, MetaModifier=0x10000000, KeypadModifier=0x20000000,
)
_EVENTO = types.SimpleNamespace(KeyPress=6, KeyRelease=7, FocusIn=8)
NENHUM, TAB, CLIQUE, FORTE, RODA = 0, 1, 2, 11, 15


class W:
    """Um widget de mentira: nome, política de foco, pai (a visibilidade e o "ancestral de" andam por ele), procurador de foco e layout."""

    def __init__(self, nome, politica=FORTE, pai=None, visivel=True, habilitado=True):
        self.nome = nome
        self._politica = politica
        self._pai = pai
        self._proxy = None
        self._visivel = visivel
        self._habilitado = habilitado
        self._layout = None
        self.filhos = []
        self.focos_pedidos = []
        self._cadeia = None
        if pai is not None:
            pai.filhos.append(self)

    def __repr__(self):
        return self.nome

    def objectName(self):
        return self.nome

    def focusPolicy(self):
        return self._politica

    def focusProxy(self):
        return self._proxy

    def isEnabled(self):
        return self._habilitado

    def isVisibleTo(self, ancestral):
        w = self
        while w is not None and w is not ancestral:
            if not w._visivel:
                return False
            w = w._pai
        return True

    def isVisible(self):
        return self.isVisibleTo(None)

    def isAncestorOf(self, outro):
        w = outro._pai
        while w is not None:
            if w is self:
                return True
            w = w._pai
        return False

    def layout(self):
        return self._layout

    def setFocus(self, motivo):
        self.focos_pedidos.append(motivo)

    def nextInFocusChain(self):
        lista = self._cadeia.lista
        return lista[(lista.index(self) + 1) % len(lista)]


class _Item:
    def __init__(self, conteudo):
        self._conteudo = conteudo

    def widget(self):
        return self._conteudo if isinstance(self._conteudo, W) else None

    def layout(self):
        return self._conteudo if isinstance(self._conteudo, L) else None


class L:
    """Um layout de mentira: os itens são widgets ou outros layouts, na ordem em que o layout os mostra."""

    def __init__(self, *itens):
        self._itens = [_Item(item) for item in itens]

    def count(self):
        return len(self._itens)

    def itemAt(self, indice):
        return self._itens[indice] if 0 <= indice < len(self._itens) else None


def caixa_numerica(nome, pai):
    """A caixa numérica: a caixa (política de roda, procurador = o campo) e o campo de texto de dentro, que é quem de fato recebe o foco."""
    caixa = W(f"{nome} (caixa)", RODA, pai)
    campo = W(nome, FORTE, caixa)
    caixa._proxy = campo
    return caixa, campo


# ------------------------------------------------------------------------------------------------ a corrente de foco de mentira
def _descendentes(widget):
    achados = []
    for filho in widget.filhos:
        achados.append(filho)
        achados.extend(_descendentes(filho))
    return achados


class _Cadeia:
    """A corrente de foco (a lista circular do Qt) e o que o Qt faz com ela: `setTabOrder` e o percurso do Tab, nas duas regras que o Qt já teve."""

    def __init__(self, lista):
        self.lista = list(lista)
        self.chamadas = []   # cada (primeiro, segundo) pedido ao setTabOrder, como chegou
        for widget in self.lista:
            widget._cadeia = self

    def set_tab_order(self, primeiro, segundo):
        """O `QWidget::setTabOrder`: ignora o widget sem foco; no `primeiro` composto usa o último campo de dentro dele; no `segundo` composto usa o campo de dentro;
        tira o `segundo` de onde estava e o põe logo depois do `primeiro`."""
        self.chamadas.append((primeiro, segundo))
        if primeiro.focusPolicy() == NENHUM or segundo.focusPolicy() == NENHUM:
            return
        if primeiro.focusProxy() is not None:
            procurador = primeiro.focusProxy()
            for filho in reversed(_descendentes(primeiro)):
                procurador = filho
                if filho.focusPolicy() != NENHUM:
                    break
            primeiro = procurador
        if segundo.focusProxy() is not None:
            segundo = segundo.focusProxy()
        self.lista.remove(segundo)
        self.lista.insert(self.lista.index(primeiro) + 1, segundo)

    @staticmethod
    def _mais_fundo(widget):
        procurador = widget.focusProxy()
        while procurador is not None and procurador.focusProxy() is not None:
            procurador = procurador.focusProxy()
        return procurador

    def _vale(self, teste, modelo, raiz, adiante):
        if not (teste.isVisibleTo(raiz) and teste.isEnabled()):
            return False
        if modelo == "antigo":   # Qt 4: quem tem procurador de foco não é parada; o procurador é
            return bool(teste.focusPolicy() & TAB) and teste.focusProxy() is None
        procurador = self._mais_fundo(teste)
        if not (procurador if procurador is not None else teste).focusPolicy() & TAB:
            return False
        if procurador is not None:   # Qt atual: o composto é parada, menos no sentido em que o procurador é descendente dele ou ele do procurador
            return not (procurador.isAncestorOf(teste) if adiante else teste.isAncestorOf(procurador))
        return True

    def andar(self, atual, adiante, modelo, raiz):
        """Um Tab (ou Shift+Tab) a partir de `atual`: o widget que fica com o foco (o campo de dentro, se a parada é uma caixa numérica)."""
        total = len(self.lista)
        inicio = self.lista.index(atual)
        for passo in range(1, total):
            teste = self.lista[(inicio + passo) % total if adiante else (inicio - passo) % total]
            if self._vale(teste, modelo, raiz, adiante):
                procurador = self._mais_fundo(teste)
                return procurador if procurador is not None else teste
        return atual

    def sequencia(self, atual, passos, adiante, modelo, raiz):
        vistos = []
        for _ in range(passos):
            atual = self.andar(atual, adiante, modelo, raiz)
            vistos.append(atual)
        return vistos


# ------------------------------------------------------------------------------------------------ as Configurações de mentira
PAGINAS = ("aparencia", "virtual", "gravacao", "controles", "execucao")


def _configuracoes(atual: int, ordem_de_criacao_da_primeira=None):
    """Uma janela de Configurações do tamanho e da forma das de verdade, com a corrente de foco na ORDEM EM QUE O `ScrollableTabWidget` a monta (cada página, depois a
    guia dela) e o rodapé por último. As páginas mostram os casos que importam: a primeira com grupos e linhas aninhados (e a corrente fora da ordem do layout); a segunda com
    caixas numéricas no meio; a terceira só de campos simples; a quarta terminando numa caixa numérica; a quinta COMEÇANDO por uma (a de "Execução"). O rodapé nasce na ordem
    contrária à que o layout o mostra (a plataforma escolhe a ordem)."""
    dialogo = W("dialogo", NENHUM)
    titulo = W("titulo", NENHUM, dialogo)
    abas = W("abas", NENHUM, dialogo)
    guias = [W(f"guia {i}", CLIQUE, abas) for i in range(len(PAGINAS))]
    paginas = [W(f"pagina {nome}", NENHUM, abas, visivel=(i == atual)) for i, nome in enumerate(PAGINAS)]
    campos_por_pagina = {}
    entradas = {}

    def rotulo(pai):
        return W("rotulo", NENHUM, pai)

    # 0. aparência: dois grupos com linhas (rótulo + campo); a corrente nasce fora da ordem do layout
    caixa_a, caixa_b = W("grupo a", NENHUM, paginas[0]), W("grupo b", NENHUM, paginas[0])
    a1, a2 = W("a1", FORTE, caixa_a), W("a2", FORTE, caixa_a)
    b1, b2 = W("b1", FORTE, caixa_b), W("b2", FORTE, caixa_b)
    caixa_a._layout = L(L(rotulo(caixa_a), a1), L(rotulo(caixa_a), a2))
    caixa_b._layout = L(L(rotulo(caixa_b), b1), L(rotulo(caixa_b), b2))
    paginas[0]._layout = L(caixa_a, caixa_b)
    campos_por_pagina[0] = ["a1", "a2", "b1", "b2"]
    entradas[0] = [b2, a2, b1, a1] if ordem_de_criacao_da_primeira is None else [{"a1": a1, "a2": a2, "b1": b1, "b2": b2}[n] for n in ordem_de_criacao_da_primeira]

    # 1. teclado e mouse virtuais: um combo, duas caixas numéricas e uma caixa de marcar, já na ordem do layout
    modo = W("modo", FORTE, paginas[1])
    kt_caixa, kt = caixa_numerica("kt", paginas[1])
    mt_caixa, mt = caixa_numerica("mt", paginas[1])
    marcar = W("marcar", FORTE, paginas[1])
    paginas[1]._layout = L(L(rotulo(paginas[1]), modo), L(rotulo(paginas[1]), kt_caixa), L(rotulo(paginas[1]), mt_caixa), marcar)
    campos_por_pagina[1] = ["modo", "kt", "mt", "marcar"]
    entradas[1] = [modo, kt_caixa, kt, mt_caixa, mt, marcar]

    # 2. gravação: só campos simples
    rk, rb = W("rk", FORTE, paginas[2]), W("rb", FORTE, paginas[2])
    paginas[2]._layout = L(rk, rb)
    campos_por_pagina[2] = ["rk", "rb"]
    entradas[2] = [rk, rb]

    # 3. controles: termina numa caixa numérica
    pausa = W("pausa", FORTE, paginas[3])
    memoria_caixa, memoria = caixa_numerica("memoria", paginas[3])
    paginas[3]._layout = L(L(rotulo(paginas[3]), pausa), L(rotulo(paginas[3]), memoria_caixa))
    campos_por_pagina[3] = ["pausa", "memoria"]
    entradas[3] = [pausa, memoria_caixa, memoria]

    # 4. execução: COMEÇA numa caixa numérica
    intervalo_caixa, intervalo = caixa_numerica("intervalo", paginas[4])
    aprender = W("aprender", FORTE, paginas[4])
    paginas[4]._layout = L(L(rotulo(paginas[4]), intervalo_caixa), aprender)
    campos_por_pagina[4] = ["intervalo", "aprender"]
    entradas[4] = [intervalo_caixa, intervalo, aprender]

    # o rodapé: a ordem de criação (salvar, cancelar) é a contrária à do layout (cancelar, salvar)
    caixa_de_botoes = W("caixa de botoes", NENHUM, dialogo)
    salvar, cancelar = W("salvar", FORTE, caixa_de_botoes), W("cancelar", FORTE, caixa_de_botoes)
    caixa_de_botoes._layout = L(cancelar, salvar)

    lista = [dialogo, titulo, abas]
    for i in range(len(PAGINAS)):
        lista.append(paginas[i])
        lista.extend(entradas[i])
        lista.append(guias[i])
    lista.extend([caixa_de_botoes, salvar, cancelar])
    # a guia atual é a única parada de Tab (o foco rolante)
    for i, guia in enumerate(guias):
        guia._politica = FORTE if i == atual else CLIQUE
    cadeia = _Cadeia(lista)
    return types.SimpleNamespace(
        dialogo=dialogo, guias=guias, paginas=paginas, caixa_de_botoes=caixa_de_botoes, cadeia=cadeia, atual=atual,
        campos=campos_por_pagina, rodape=["cancelar", "salvar"],
    )


def _qt(monkeypatch):
    """Põe o `Qt` de mentira no módulo (o corredor mínimo do projeto só lê fixtures do conftest.py, por isso isto é uma função e cada teste a chama)."""
    monkeypatch.setattr(tfu, "Qt", _QT)


def _ordenar(janela, monkeypatch, depois=True):
    monkeypatch.setattr(tfu, "QWidget", types.SimpleNamespace(setTabOrder=janela.cadeia.set_tab_order))
    tfu._ordenar_o_tab(janela.guias, janela.paginas, (janela.caixa_de_botoes,) if depois else ())


def _nomes(widgets):
    return [w.nome for w in widgets]


MODELOS = ["novo", "antigo"]


# ================================================================================================ quem é parada de Tab
def test_o_widget_comum_com_foco_de_tab_e_parada(monkeypatch):
    _qt(monkeypatch)
    assert tfu._e_parada_de_tab(W("campo", FORTE)) is True
    assert tfu._e_parada_de_tab(W("so_tab", TAB)) is True


@pytest.mark.parametrize("politica", [NENHUM, CLIQUE], ids=["sem_foco", "so_clique"])
def test_sem_o_bit_do_tab_nao_e_parada(politica, monkeypatch):
    _qt(monkeypatch)
    assert tfu._e_parada_de_tab(W("campo", politica)) is False


def test_desabilitado_ou_escondido_nao_e_parada(monkeypatch):
    _qt(monkeypatch)
    assert tfu._e_parada_de_tab(W("desabilitado", FORTE, habilitado=False)) is False
    assert tfu._e_parada_de_tab(W("escondido", FORTE, visivel=False)) is False
    assert tfu._e_parada_de_tab(None) is False


def test_dentro_de_visivel_para_o_painel_conta_mesmo_com_a_janela_ainda_escondida(monkeypatch):
    """Na abertura de uma barra lateral o painel já foi mostrado, mas a janela de cima pode ainda não ter sido: "visível para o painel" basta, e o escondido de propósito não."""
    _qt(monkeypatch)
    janela = W("janela", NENHUM, visivel=False)
    painel = W("painel", NENHUM, janela)
    campo = W("campo", FORTE, painel)
    escondido = W("escondido", FORTE, painel, visivel=False)
    assert tfu._e_parada_de_tab(campo) is False
    assert tfu._e_parada_de_tab(campo, painel) is True
    assert tfu._e_parada_de_tab(escondido, painel) is False


def test_a_caixa_numerica_e_parada_de_tab_e_o_campo_de_dentro_tambem(monkeypatch):
    """O achado da revisão: a caixa numérica tem o campo de dentro como procurador de foco e, antes da correção, não era parada, e a seta ↓ da guia "Execução" a pulava."""
    _qt(monkeypatch)
    caixa, campo = caixa_numerica("intervalo", W("pagina", NENHUM))
    assert tfu._e_parada_de_tab(caixa) is True
    assert tfu._e_parada_de_tab(campo) is True


def test_a_caixa_numerica_com_o_campo_de_dentro_sem_tab_nao_e_parada(monkeypatch):
    """Quem vale é a política de QUEM RECEBE o foco: com o campo de dentro só de clique, a caixa também só aceita clique."""
    _qt(monkeypatch)
    caixa, campo = caixa_numerica("somente_clique", W("pagina", NENHUM))
    campo._politica = CLIQUE
    assert tfu._e_parada_de_tab(caixa) is False


def test_a_janela_de_rolagem_de_uma_area_nao_e_parada_mas_a_area_e(monkeypatch):
    """O Qt pula, indo para a frente, o widget cujo procurador é um ANCESTRAL dele: a área rolável faz o foco da janela de rolagem dela, e quem para é a área."""
    _qt(monkeypatch)
    area = W("area", FORTE)
    janela_de_rolagem = W("janela de rolagem", FORTE, area)
    janela_de_rolagem._proxy = area
    assert tfu._e_parada_de_tab(area) is True
    assert tfu._e_parada_de_tab(janela_de_rolagem) is False


def test_o_procurador_mais_fundo_segue_a_cadeia_inteira(monkeypatch):
    _qt(monkeypatch)
    a, b, c = W("a", FORTE), W("b", FORTE), W("c", FORTE)
    a._proxy, b._proxy = b, c
    assert tfu._procurador_mais_fundo(a) is c
    assert tfu._procurador_mais_fundo(b) is c
    assert tfu._procurador_mais_fundo(c) is None


def test_a_politica_do_procurador_mais_fundo_decide(monkeypatch):
    _qt(monkeypatch)
    a, b = W("a", FORTE), W("b", CLIQUE)
    a._proxy = b
    assert tfu._e_parada_de_tab(a) is False


# ================================================================================================ os campos na ordem do layout
def test_os_campos_vem_na_ordem_do_layout_e_nao_na_da_corrente(monkeypatch):
    _qt(monkeypatch)
    janela = _configuracoes(0)
    assert _nomes(tfu._campos_em_ordem(janela.paginas[0])) == ["a1", "a2", "b1", "b2"]
    assert _nomes(w for w in janela.cadeia.lista if w.nome in ("a1", "a2", "b1", "b2")) == ["b2", "a2", "b1", "a1"]   # a corrente nasce fora da ordem


def test_o_conteiner_sem_foco_nao_entra_mas_os_campos_de_dentro_dele_entram(monkeypatch):
    _qt(monkeypatch)
    janela = _configuracoes(1)
    nomes = _nomes(tfu._campos_em_ordem(janela.paginas[1]))
    assert nomes == ["modo", "kt (caixa)", "mt (caixa)", "marcar"]   # a caixa numérica entra pela caixa, que é quem está no layout
    assert "rotulo" not in nomes and not any(n.startswith("pagina") for n in nomes)


def test_o_widget_raiz_com_foco_vem_antes_dos_de_dentro(monkeypatch):
    _qt(monkeypatch)
    raiz = W("raiz", FORTE)
    filho = W("filho", FORTE, raiz)
    raiz._layout = L(filho)
    assert _nomes(tfu._campos_em_ordem(raiz)) == ["raiz", "filho"]


# ================================================================================================ a ordem do Tab das guias
def _esperado(janela):
    return janela.campos[janela.atual] + janela.rodape


@pytest.mark.parametrize("modelo", MODELOS)
@pytest.mark.parametrize("atual", range(len(PAGINAS)), ids=PAGINAS)
def test_o_tab_da_guia_atual_percorre_os_campos_da_pagina_e_o_rodape(atual, modelo, monkeypatch):
    _qt(monkeypatch)
    janela = _configuracoes(atual)
    _ordenar(janela, monkeypatch)
    vistos = janela.cadeia.sequencia(janela.guias[atual], len(_esperado(janela)), True, modelo, janela.dialogo)
    assert _nomes(vistos) == _esperado(janela)


@pytest.mark.parametrize("modelo", MODELOS)
@pytest.mark.parametrize("atual", range(len(PAGINAS)), ids=PAGINAS)
def test_o_shift_tab_volta_do_rodape_pelos_campos_ate_a_guia_atual(atual, modelo, monkeypatch):
    _qt(monkeypatch)
    janela = _configuracoes(atual)
    _ordenar(janela, monkeypatch)
    ultimo = next(w for w in janela.cadeia.lista if w.nome == "salvar")
    esperado = list(reversed(_esperado(janela)[:-1])) + [janela.guias[atual].nome]
    vistos = janela.cadeia.sequencia(ultimo, len(esperado), False, modelo, janela.dialogo)
    assert _nomes(vistos) == esperado


@pytest.mark.parametrize("modelo", MODELOS)
@pytest.mark.parametrize("atual", range(len(PAGINAS)), ids=PAGINAS)
def test_depois_do_rodape_o_tab_recomeca_na_guia_atual(atual, modelo, monkeypatch):
    """Sem a caixa numérica solta no meio do caminho: depois do último botão o Tab não cai num campo do meio da página."""
    _qt(monkeypatch)
    janela = _configuracoes(atual)
    _ordenar(janela, monkeypatch)
    ultimo = next(w for w in janela.cadeia.lista if w.nome == "salvar")
    assert janela.cadeia.andar(ultimo, True, modelo, janela.dialogo) is janela.guias[atual]


@pytest.mark.parametrize("modelo", MODELOS)
def test_uma_guia_trocada_depois_tambem_esta_no_lugar(modelo, monkeypatch):
    """O foco rolante muda a guia que é parada; a corrente já a tem no lugar: com a página 2 atual, o Tab da guia 2 vai ao primeiro campo da página 2."""
    _qt(monkeypatch)
    janela = _configuracoes(0)
    _ordenar(janela, monkeypatch)
    for i, guia in enumerate(janela.guias):
        guia._politica = FORTE if i == 2 else CLIQUE
        janela.paginas[i]._visivel = i == 2
    vistos = janela.cadeia.sequencia(janela.guias[2], 3, True, modelo, janela.dialogo)
    assert _nomes(vistos) == ["rk", "rb", "cancelar"]


def test_nenhum_widget_composto_e_movido_pelo_set_tab_order(monkeypatch):
    """O `setTabOrder` leva o campo de dentro do composto e deixa a entrada do próprio composto onde estava: uma entrada solta que o Qt ainda trata como parada. A ordem
    de Tab só pode pedir a mudança de lugar (o SEGUNDO argumento) de widgets sem procurador de foco; o composto só aparece como PRIMEIRO."""
    _qt(monkeypatch)
    janela = _configuracoes(1)
    _ordenar(janela, monkeypatch)
    segundos_compostos = [segundo for _primeiro, segundo in janela.cadeia.chamadas if segundo.focusProxy() is not None]
    assert segundos_compostos == []
    primeiros_compostos = [primeiro for primeiro, _segundo in janela.cadeia.chamadas if primeiro.focusProxy() is not None]
    assert primeiros_compostos, "o último campo da página 3 é uma caixa numérica e a guia 4 vem depois dela: ela tem de aparecer como primeiro"


def test_a_pagina_sem_composto_tem_os_campos_reordenados_e_a_com_composto_fica_como_esta(monkeypatch):
    _qt(monkeypatch)
    janela = _configuracoes(0)
    antes = _nomes(w for w in janela.cadeia.lista if w.nome in ("modo", "kt", "mt", "marcar"))
    _ordenar(janela, monkeypatch)
    assert _nomes(w for w in janela.cadeia.lista if w.nome in ("a1", "a2", "b1", "b2")) == ["a1", "a2", "b1", "b2"]
    assert _nomes(w for w in janela.cadeia.lista if w.nome in ("modo", "kt", "mt", "marcar")) == antes


def test_a_pagina_sem_campo_nao_quebra_a_ordem_das_outras(monkeypatch):
    _qt(monkeypatch)
    janela = _configuracoes(2)
    janela.paginas[1]._layout = L()   # a página virtual sem nenhum campo no layout
    _ordenar(janela, monkeypatch)
    assert _nomes(janela.cadeia.sequencia(janela.guias[2], 3, True, "novo", janela.dialogo)) == ["rk", "rb", "cancelar"]


def test_sem_rodape_a_ordem_das_guias_e_das_paginas_vale(monkeypatch):
    _qt(monkeypatch)
    janela = _configuracoes(2)
    _ordenar(janela, monkeypatch, depois=False)
    assert _nomes(janela.cadeia.sequencia(janela.guias[2], 2, True, "novo", janela.dialogo)) == ["rk", "rb"]


def test_a_ordem_de_criacao_da_primeira_pagina_qualquer_que_seja_acaba_na_do_layout(monkeypatch):
    _qt(monkeypatch)
    for criacao in (["a1", "a2", "b1", "b2"], ["b2", "b1", "a2", "a1"], ["a2", "b2", "a1", "b1"]):
        janela = _configuracoes(0, ordem_de_criacao_da_primeira=criacao)
        _ordenar(janela, monkeypatch)
        assert _nomes(janela.cadeia.sequencia(janela.guias[0], 4, True, "novo", janela.dialogo)) == ["a1", "a2", "b1", "b2"], criacao


# ================================================================================================ a escolha do foco
@pytest.mark.parametrize("atual", range(len(PAGINAS)), ids=PAGINAS)
def test_a_primeira_parada_do_painel_e_a_guia_atual(atual, monkeypatch):
    """O foco inicial das Configurações é a guia atual (a guia 0 ao abrir), e não o campo de uma página escondida nem a guia que só aceita clique."""
    _qt(monkeypatch)
    janela = _configuracoes(atual)
    _ordenar(janela, monkeypatch)
    assert tfu._primeira_parada(janela.dialogo) is janela.guias[atual]


def test_a_primeira_parada_de_um_painel_sem_parada_e_nenhuma(monkeypatch):
    _qt(monkeypatch)
    vazio = W("vazio", NENHUM)
    vazio_filho = W("rotulo", NENHUM, vazio)
    _Cadeia([vazio, vazio_filho])
    assert tfu._primeira_parada(vazio) is None


def test_foco_inicial_poe_o_foco_na_primeira_parada(monkeypatch):
    _qt(monkeypatch)
    janela = _configuracoes(0)
    _ordenar(janela, monkeypatch)
    monkeypatch.setattr(tfu, "QApplication", types.SimpleNamespace(focusWidget=lambda: None))
    assert tfu.foco_inicial(janela.dialogo) is True
    assert janela.guias[0].focos_pedidos == [_QT.TabFocusReason]


def test_foco_inicial_nao_toma_o_foco_de_quem_ja_o_tem_dentro_do_painel(monkeypatch):
    _qt(monkeypatch)
    janela = _configuracoes(0)
    _ordenar(janela, monkeypatch)
    dentro = next(w for w in janela.cadeia.lista if w.nome == "a1")
    monkeypatch.setattr(tfu, "QApplication", types.SimpleNamespace(focusWidget=lambda: dentro))
    assert tfu.foco_inicial(janela.dialogo) is False
    assert all(not w.focos_pedidos for w in janela.cadeia.lista)


def test_foco_inicial_com_o_painel_escondido_ou_destruido_nao_faz_nada_nem_registra_erro(monkeypatch):
    _qt(monkeypatch)
    registros = []
    monkeypatch.setattr(tfu, "_registrar", lambda onde, erro: registros.append((onde, type(erro).__name__)))
    monkeypatch.setattr(tfu, "QApplication", types.SimpleNamespace(focusWidget=lambda: None))
    janela = _configuracoes(0)
    janela.dialogo._visivel = False
    assert tfu.foco_inicial(janela.dialogo) is False
    assert tfu.foco_inicial(None) is False

    class Destruido(W):
        def objectName(self):
            raise RuntimeError("Internal C++ object already deleted.")

    assert tfu.foco_inicial(Destruido("destruido", NENHUM)) is False
    assert registros == []


@pytest.mark.parametrize("atual", range(len(PAGINAS)), ids=PAGINAS)
def test_a_seta_para_baixo_entra_no_primeiro_campo_da_pagina_inclusive_na_caixa_numerica(atual, monkeypatch):
    """A regressão do achado: na página "Execução" o primeiro campo é uma caixa numérica, e o ↓ tem de cair NELA (o foco vai ao campo de dentro), não no campo seguinte."""
    _qt(monkeypatch)
    janela = _configuracoes(atual)
    faixa = types.SimpleNamespace(currentIndex=lambda: atual, paginas=lambda: janela.paginas)
    teclas = types.SimpleNamespace(_guias=faixa, _botoes=janela.guias)
    tfu._TeclasDasGuias._entrar(teclas)
    pedidos = [w for w in janela.cadeia.lista if w.focos_pedidos]
    assert len(pedidos) == 1 and pedidos[0].focos_pedidos == [_QT.TabFocusReason]
    primeiro = janela.campos[atual][0]
    assert pedidos[0].nome in (primeiro, f"{primeiro} (caixa)")


def test_a_seta_para_baixo_numa_pagina_sem_campo_nao_faz_nada(monkeypatch):
    _qt(monkeypatch)
    janela = _configuracoes(2)
    janela.paginas[2]._layout = L()
    faixa = types.SimpleNamespace(currentIndex=lambda: 2, paginas=lambda: janela.paginas)
    tfu._TeclasDasGuias._entrar(types.SimpleNamespace(_guias=faixa, _botoes=janela.guias))
    assert all(not w.focos_pedidos for w in janela.cadeia.lista)


# ================================================================================================ o foco ao fechar a barra lateral
def _janela_da_barra(foco, tabela_visivel=True, tabela_habilitada=True, barra_visivel=True):
    barra = W("barra", NENHUM, visivel=barra_visivel)
    dentro = W("campo da barra", FORTE, barra)
    fora = W("botao do alto", FORTE)
    tabela = W("tabela", FORTE, visivel=tabela_visivel, habilitado=tabela_habilitada)
    escolhido = {"nenhum": None, "barra": barra, "dentro": dentro, "fora": fora}[foco]
    janela = types.SimpleNamespace(command_sidebar=barra, command_table=types.SimpleNamespace(table=tabela))
    return janela, tabela, escolhido


@pytest.mark.parametrize("foco, esperado", [("nenhum", True), ("barra", True), ("dentro", True), ("fora", False)], ids=["perdido", "a_propria_barra", "dentro", "fora"])
def test_o_foco_na_barra_vale_para_o_perdido_a_barra_e_o_de_dentro(foco, esperado, monkeypatch):
    _qt(monkeypatch)
    janela, _tabela, escolhido = _janela_da_barra(foco)
    monkeypatch.setattr(tfu, "QApplication", types.SimpleNamespace(focusWidget=lambda: escolhido))
    assert tfu.foco_na_barra(janela) is esperado


@pytest.mark.parametrize("foco", ["nenhum", "dentro", "fora"], ids=["perdido", "dentro", "fora"])
def test_com_a_barra_escondida_nao_ha_de_onde_devolver_o_foco(foco, monkeypatch):
    """O fechamento imediato também é chamado quando não há barra aberta (as transições do tutorial): nesse caso o foco não é tocado, nem o perdido."""
    _qt(monkeypatch)
    janela, tabela, escolhido = _janela_da_barra(foco, barra_visivel=False)
    monkeypatch.setattr(tfu, "QApplication", types.SimpleNamespace(focusWidget=lambda: escolhido))
    assert tfu.foco_na_barra(janela) is False
    assert tfu.devolver_o_foco(janela) is False
    assert tabela.focos_pedidos == []


def test_o_foco_na_barra_em_caso_de_erro_e_verdadeiro_e_registra(monkeypatch):
    _qt(monkeypatch)
    registros = []
    monkeypatch.setattr(tfu, "_registrar", lambda onde, erro: registros.append((onde, type(erro).__name__)))
    monkeypatch.setattr(tfu, "QApplication", types.SimpleNamespace(focusWidget=lambda: W("x")))
    assert tfu.foco_na_barra(types.SimpleNamespace()) is True   # a janela sem barra: AttributeError
    assert registros == [("foco_na_barra", "AttributeError")]


@pytest.mark.parametrize("estava, tabela_visivel, tabela_habilitada, devolve", [
    (True, True, True, True), (False, True, True, False), (True, False, True, False), (True, True, False, False),
], ids=["estava_na_barra", "estava_fora", "tabela_escondida", "tabela_desabilitada"])
def test_devolver_o_foco_so_devolve_quem_estava_na_barra_e_a_tabela_pode_receber(estava, tabela_visivel, tabela_habilitada, devolve, monkeypatch):
    _qt(monkeypatch)
    janela, tabela, _foco = _janela_da_barra("fora", tabela_visivel, tabela_habilitada)
    assert tfu.devolver_o_foco(janela, estava) is devolve
    assert tabela.focos_pedidos == ([_QT.OtherFocusReason] if devolve else [])


@pytest.mark.parametrize("foco, devolve", [("dentro", True), ("fora", False)], ids=["dentro", "fora"])
def test_devolver_o_foco_sem_a_resposta_pergunta_na_hora(foco, devolve, monkeypatch):
    _qt(monkeypatch)
    janela, tabela, escolhido = _janela_da_barra(foco)
    monkeypatch.setattr(tfu, "QApplication", types.SimpleNamespace(focusWidget=lambda: escolhido))
    assert tfu.devolver_o_foco(janela) is devolve
    assert bool(tabela.focos_pedidos) is devolve


def test_devolver_o_foco_com_erro_registra_e_nao_deixa_a_excecao_sair(monkeypatch):
    _qt(monkeypatch)
    registros = []
    monkeypatch.setattr(tfu, "_registrar", lambda onde, erro: registros.append((onde, type(erro).__name__)))
    assert tfu.devolver_o_foco(types.SimpleNamespace(), True) is False   # sem `command_table`
    assert registros == [("devolver_o_foco", "AttributeError")]


# ================================================================================================ o filtro de Enter
class _PushDeMentira:
    pass


class _ToolDeMentira:
    pass


class _Botao(_PushDeMentira):
    def __init__(self, janela, levanta=None):
        self._janela, self.cliques, self._levanta = janela, 0, levanta

    def window(self):
        return self._janela

    def click(self):
        self.cliques += 1
        if self._levanta is not None:
            raise self._levanta


class _BotaoDeFerramentas(_ToolDeMentira):
    def __init__(self, janela):
        self._janela, self.cliques = janela, 0

    def window(self):
        return self._janela

    def click(self):
        self.cliques += 1


class _CampoDeTexto:
    def __init__(self, janela):
        self._janela, self.cliques = janela, 0

    def window(self):
        return self._janela

    def click(self):
        self.cliques += 1


class _Tecla:
    def __init__(self, tecla, modificadores=0, repeticao=False, tipo=6):
        self._tecla, self._modificadores, self._repeticao, self._tipo = tecla, modificadores, repeticao, tipo

    def type(self):
        return self._tipo

    def key(self):
        return self._tecla

    def modifiers(self):
        return self._modificadores

    def isAutoRepeat(self):
        return self._repeticao


def _filtro(monkeypatch):
    """O filtro de Enter pronto para ser chamado: o `Qt`, o `QEvent` e as classes de botão de mentira no módulo e uma janela principal de mentira."""
    monkeypatch.setattr(tfu, "Qt", _QT)
    monkeypatch.setattr(tfu, "QEvent", _EVENTO)
    monkeypatch.setattr(tfu, "QPushButton", _PushDeMentira)
    monkeypatch.setattr(tfu, "QToolButton", _ToolDeMentira)
    janela = object()
    eu = types.SimpleNamespace(_janela=janela)
    return types.SimpleNamespace(janela=janela, chamar=lambda objeto, evento: tfu.FiltroDeEnter.eventFilter(eu, objeto, evento))


@pytest.mark.parametrize("tecla", [_QT.Key_Return, _QT.Key_Enter], ids=["return", "enter"])
def test_o_enter_clica_uma_vez_no_botao_da_janela_e_consome_a_tecla(tecla, monkeypatch):
    filtro = _filtro(monkeypatch)
    botao = _Botao(filtro.janela)
    assert filtro.chamar(botao, _Tecla(tecla)) is True
    assert botao.cliques == 1


def test_o_enter_do_teclado_numerico_clica(monkeypatch):
    filtro = _filtro(monkeypatch)
    botao = _Botao(filtro.janela)
    assert filtro.chamar(botao, _Tecla(_QT.Key_Enter, _QT.KeypadModifier)) is True
    assert botao.cliques == 1


def test_o_enter_clica_tambem_no_botao_de_ferramentas(monkeypatch):
    filtro = _filtro(monkeypatch)
    botao = _BotaoDeFerramentas(filtro.janela)
    assert filtro.chamar(botao, _Tecla(_QT.Key_Return)) is True
    assert botao.cliques == 1


def test_o_enter_segurado_e_consumido_sem_clicar(monkeypatch):
    filtro = _filtro(monkeypatch)
    botao = _Botao(filtro.janela)
    assert filtro.chamar(botao, _Tecla(_QT.Key_Return, repeticao=True)) is True
    assert botao.cliques == 0


@pytest.mark.parametrize("modificador", [_QT.ControlModifier, _QT.ShiftModifier, _QT.AltModifier, _QT.MetaModifier], ids=["ctrl", "shift", "alt", "meta"])
def test_o_enter_com_modificador_segue_para_quem_for(modificador, monkeypatch):
    filtro = _filtro(monkeypatch)
    botao = _Botao(filtro.janela)
    assert filtro.chamar(botao, _Tecla(_QT.Key_Return, modificador)) is False
    assert botao.cliques == 0


def test_o_enter_so_age_nos_botoes_e_so_nos_da_janela_principal(monkeypatch):
    filtro = _filtro(monkeypatch)
    campo = _CampoDeTexto(filtro.janela)
    de_fora = _Botao(object())
    assert filtro.chamar(campo, _Tecla(_QT.Key_Return)) is False and campo.cliques == 0
    assert filtro.chamar(de_fora, _Tecla(_QT.Key_Return)) is False and de_fora.cliques == 0


def test_outra_tecla_ou_o_soltar_da_tecla_nao_clica(monkeypatch):
    filtro = _filtro(monkeypatch)
    botao = _Botao(filtro.janela)
    assert filtro.chamar(botao, _Tecla(_QT.Key_Space)) is False
    assert filtro.chamar(botao, _Tecla(_QT.Key_Return, tipo=7)) is False
    assert botao.cliques == 0


def test_o_clique_que_levanta_erro_vai_para_o_log_e_a_tecla_segue(monkeypatch):
    filtro = _filtro(monkeypatch)
    registros = []
    monkeypatch.setattr(tfu, "_registrar", lambda onde, erro: registros.append((onde, type(erro).__name__)))
    botao = _Botao(filtro.janela, levanta=ValueError("falhou"))
    assert filtro.chamar(botao, _Tecla(_QT.Key_Return)) is False
    assert registros == [("eventFilter", "ValueError")]


# ================================================================================================ o resto do módulo
def test_o_decorador_seguro_devolve_o_padrao_e_registra(monkeypatch):
    registros = []
    monkeypatch.setattr(tfu, "_registrar", lambda onde, erro: registros.append((onde, type(erro).__name__)))

    @tfu._seguro("padrao")
    def quebra():
        raise KeyError("x")

    @tfu._seguro(None)
    def funciona():
        return 7

    assert quebra() == "padrao" and funciona() == 7
    assert registros == [("quebra", "KeyError")]
    assert quebra.__name__ == "quebra"


def test_o_registro_do_erro_tem_o_prefixo_que_a_conferencia_dos_testes_procura(monkeypatch):
    linhas = []
    monkeypatch.setattr(tfu, "_append_runtime_log", linhas.append)
    tfu._registrar("onde_foi", RuntimeError("deu ruim"))
    assert linhas == ["TECLADO_FOCO erro=RuntimeError: deu ruim onde=onde_foi"]
