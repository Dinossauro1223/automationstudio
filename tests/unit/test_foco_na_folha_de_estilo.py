"""O foco dos botões na folha de estilo global (core._APP_QSS), sem Qt (25.9, T4a-5).

Ficha: md/FICHA_TECLADO_T4_25_9.md. Quem usa o programa só pelo teclado precisa VER onde está o foco. A folha de estilo tem a regra `:focus` do
botão comum (`QPushButton:focus`) e a dos campos, mas NENHUMA para os botões da barra do alto (`QToolBar QToolButton`) e nenhuma que apareça nos
botões de acento (o primário e o padrão do diálogo, que já têm a borda da cor do fundo, e o botão marcado da barra, cuja borda já é o acento): com
o foco neles a tela fica igual, e o Tab "anda" sem que se veja para onde.

O Qt só diz o que desenha com a janela de verdade (a conferência por imagem está em tests/gui/test_teclado_foco_janela.py, que só roda no Actions).
Aqui se lê a folha COMO O QT A LÊ e se pergunta, botão a botão: com o foco, a borda muda? Com o mouse em cima e o foco, o foco ainda aparece? A cor
tem contraste? A leitura segue a regra de conflito do Qt (QCss::StyleSelector::matchRule): o peso de uma regra é a ORDEM dela na folha mais a
ESPECIFICIDADE do seletor vezes 0x100, e valem as declarações das regras cujas pseudoclasses estão todas ligadas no botão, da de menor peso para a de maior
(a última de cada propriedade vence). A especificidade conta 1 por nome de tipo (o antepassado conta), 0x10 por atributo `[x="y"]` e 0x10 por
pseudoclasse; `border: 1px solid <cor>` também define a cor da borda; regra de subcontrole (`::item`, `::handle`) não cascateia para o próprio botão.
Os testes "de controle" abaixo conferem o próprio leitor contra o que a folha de HOJE já mostra no texto, e passam antes e depois do T4a.

O que SÓ estes testes provam: que cada botão que o Tab alcança muda de borda com o foco, que o foco ganha do mouse em cima, que a cor do foco contrasta
(3:1, a régua da WCAG para componentes de interface) com o fundo do botão nos dois temas de fábrica, e que a do foco nos botões de acento se vê em
qualquer acento e tema do teste; que as regras novas só declaram a cor da borda (tamanho nenhum muda) com um token que existe.

O que NENHUM teste daqui prova: que o Qt desenha a borda como a leitura diz (isso é a imagem do teste de janela e, por fim, o olho do dono na rodada do
Windows); como o foco PARECE em cada tema e acento (nos botões de acento a borda tem contraste com o fundo do botão, mas pode ficar fundida com a cor da
janela em volta: quem decide o desenho é a frente visual; o teste só exige que haja diferença visível); o foco no botão das guias das Configurações, que
tem estilo próprio no widget (o teste de janela mostra se ele aparece).
"""
import dataclasses
import re

import pytest

from automationstudio import core

HEX = re.compile(r"^#[0-9a-f]{6}$")
ACENTOS = ["#ffc53d", "#2f6fed", "#d62828", "#2ea043", "#8957e5", "#e67e22", "#00bcd4", "#111111", "#ffffff"]
SUPERFICIES_CLARAS = [("#ffffff", "#2f343b"), ("#fff8e7", "#2f343b"), ("#f2f4f7", "#1b1f24")]
TEMAS_DE_FABRICA = [("escuro", True, "#ffc53d"), ("claro", False, "#2f6fed")]   # o acento de cada tema quando o usuário não escolhe nenhum (core._resolve_theme_mode; a folha o recebe em minúsculas, de QColor.name())
LIMITE_DE_CONTRASTE = 3.0                                                       # WCAG 1.4.11: componentes de interface e estados (o foco entre eles)
ESTILOS_DE_BORDA = frozenset({"none", "hidden", "dotted", "dashed", "solid", "double", "groove", "ridge", "inset", "outset"})
SUPERCLASSES = {
    "QPushButton": ("QPushButton", "QAbstractButton", "QWidget"),
    "QToolButton": ("QToolButton", "QAbstractButton", "QWidget"),
    "QToolBar": ("QToolBar", "QWidget"),
    "QLineEdit": ("QLineEdit", "QWidget"),
}
# As regras que o T4a acrescenta: o texto do seletor e nada mais (o token da cor é do desenho; o teste só exige que exista e seja de verdade).
REGRAS_NOVAS = [
    'QToolBar QToolButton:focus',
    'QToolBar QToolButton:checked:focus',
    'QToolBar QToolButton[primary="true"]:focus',
    'QPushButton:default:focus',
    'QPushButton[primary="true"]:focus',
]


# ------------------------------------------------------------------------------------------------ o leitor da cascata
@dataclasses.dataclass(frozen=True)
class Composto:
    """Um pedaço de seletor sem espaço: tipo, [atributos], :pseudoclasses (ligadas e negadas) e ::subcontrole."""
    tipo: str
    atributos: tuple
    pseudos: frozenset
    negados: frozenset
    subcontrole: str


@dataclasses.dataclass(frozen=True)
class Regra:
    """Um seletor da folha (a vírgula separa seletores do mesmo bloco) com as declarações do bloco e a posição do bloco na folha."""
    texto: str
    cadeia: tuple
    declaracoes: tuple
    ordem: int

    def especificidade(self) -> int:
        """A conta do Qt (QCss::Selector::specificity): 1 por nome de tipo, 0x10 por atributo e por pseudoclasse (a folha não usa id)."""
        return sum((1 if c.tipo not in ("", "*") else 0) + 0x10 * len(c.atributos) + 0x10 * (len(c.pseudos) + len(c.negados)) for c in self.cadeia)

    def e_de_subcontrole(self) -> bool:
        return any(c.subcontrole for c in self.cadeia)


_PEDACO = re.compile(r'\[(?P<nome>[A-Za-z_]+)="(?P<valor>[^"]*)"\]|(?P<marca>::?)(?P<nega>!?)(?P<pseudo>[A-Za-z-]+)')


def _ler_composto(texto: str) -> Composto:
    achado = re.match(r"\*|[A-Za-z_][A-Za-z0-9_]*", texto)
    tipo = achado.group(0) if achado else ""
    resto = texto[len(tipo):]
    atributos, pseudos, negados, subcontrole, posicao = [], set(), set(), "", 0
    for pedaco in _PEDACO.finditer(resto):
        if pedaco.start() != posicao:
            break
        posicao = pedaco.end()
        if pedaco.group("nome"):
            atributos.append((pedaco.group("nome"), pedaco.group("valor")))
        elif pedaco.group("marca") == "::":
            subcontrole = pedaco.group("pseudo")
        elif pedaco.group("nega"):
            negados.add(pedaco.group("pseudo"))
        else:
            pseudos.add(pedaco.group("pseudo"))
    if posicao != len(resto):
        raise ValueError(f"o leitor da cascata não entende o seletor {texto!r}: ensine-o aqui antes de usar a forma nova na folha")
    return Composto(tipo, tuple(atributos), frozenset(pseudos), frozenset(negados), subcontrole)


def _ler_cadeia(texto: str) -> tuple:
    partes = " ".join(texto.split()).split(" ")
    if any(parte in (">", "+", "~") for parte in partes):
        raise ValueError(f"o leitor da cascata só entende o descendente (espaço): {texto!r}")
    return tuple(_ler_composto(parte) for parte in partes)


def ler_a_folha(qss: str) -> list[Regra]:
    """Cada seletor de cada bloco `a, b { x: y; }` da folha, na ordem em que aparecem."""
    regras = []
    for ordem, (cabeca, corpo) in enumerate(re.findall(r"([^{}]+)\{([^{}]*)\}", qss)):
        declaracoes = tuple((nome, " ".join(valor.split())) for nome, valor in re.findall(r"([a-z-]+)\s*:\s*([^;]+);", corpo))
        for texto in cabeca.split(","):
            texto = " ".join(texto.split())
            regras.append(Regra(texto, _ler_cadeia(texto), declaracoes, ordem))
    return regras


@dataclasses.dataclass(frozen=True)
class Botao:
    """O botão como o Qt o vê para a folha: o tipo, as propriedades dinâmicas (`primary`, `danger`), os antepassados (do mais próximo ao mais
    distante) e os estados que ele já tem sem foco nem mouse (marcado, padrão)."""
    tipo: str
    propriedades: tuple = ()
    ancestrais: tuple = ()
    estados: frozenset = frozenset()


def _casa_o_tipo(composto: Composto, tipo: str) -> bool:
    return composto.tipo in ("", "*") or composto.tipo in SUPERCLASSES.get(tipo, (tipo, "QWidget"))


def _casa_a_cadeia(regra: Regra, botao: Botao) -> bool:
    ultimo = regra.cadeia[-1]
    propriedades = dict(botao.propriedades)
    if not _casa_o_tipo(ultimo, botao.tipo) or any(propriedades.get(nome) != valor for nome, valor in ultimo.atributos):
        return False
    faltam = list(regra.cadeia[:-1])
    for ancestral in botao.ancestrais:   # a cada antepassado, do mais próximo ao mais distante, cumpre-se o seletor mais à direita que falta
        if faltam and not faltam[-1].atributos and _casa_o_tipo(faltam[-1], ancestral):
            faltam.pop()
    return not faltam


def regras_que_valem(regras: list[Regra], botao: Botao, estados: frozenset) -> list[Regra]:
    """As regras que valem para `botao` com `estados` ligados, da de menor peso para a de maior (peso = ordem + especificidade × 0x100)."""
    valem = []
    for regra in regras:
        ultimo = regra.cadeia[-1]
        if regra.e_de_subcontrole() or not _casa_a_cadeia(regra, botao):
            continue
        if ultimo.pseudos <= estados and not (ultimo.negados & estados):
            valem.append(regra)
    return sorted(valem, key=lambda regra: (regra.especificidade(), regra.ordem))


def _cor_do_atalho_border(valor: str):
    """A cor em `border: 1px solid <cor>` (None se o atalho não traz cor: `border: 0`)."""
    for pedaco in valor.split():
        if pedaco not in ESTILOS_DE_BORDA and not re.fullmatch(r"\d+(px)?", pedaco):
            return pedaco
    return None


def propriedades_finais(regras: list[Regra], botao: Botao, estados: frozenset) -> dict:
    """{"borda": (cor, seletor que a deu), "fundo": (...), "texto": (...)}: o que sobra depois de aplicar as regras na ordem do Qt."""
    final = {}
    for regra in regras_que_valem(regras, botao, estados):
        for nome, valor in regra.declaracoes:
            if nome == "border":
                cor = _cor_do_atalho_border(valor)
                if cor is not None:
                    final["borda"] = (cor, regra.texto)
            elif nome == "border-color":
                final["borda"] = (valor, regra.texto)
            elif nome in ("background", "background-color"):
                final["fundo"] = (valor, regra.texto)
            elif nome == "color":
                final["texto"] = (valor, regra.texto)
    return final


# ------------------------------------------------------------------------------------------------ os botões que o Tab alcança
BARRA = ("QToolBar",)
BOTOES = {
    "barra-comum": Botao("QToolButton", ancestrais=BARRA),
    "barra-perigo": Botao("QToolButton", (("danger", "true"),), BARRA),
    "barra-marcado": Botao("QToolButton", ancestrais=BARRA, estados=frozenset({"checked"})),
    "barra-primario": Botao("QToolButton", (("primary", "true"),), BARRA),
    "padrao": Botao("QPushButton", estados=frozenset({"default"})),
    "primario": Botao("QPushButton", (("primary", "true"),)),
    "comum": Botao("QPushButton"),
}
QUE_O_TAB_ALCANCA = ["barra-comum", "barra-perigo", "barra-marcado", "barra-primario", "padrao", "primario"]
DE_ACENTO = ["barra-marcado", "barra-primario", "padrao", "primario"]
COM_CONTRASTE_NOS_TEMAS_DE_FABRICA = ["barra-comum", "barra-perigo", "barra-primario", "padrao", "primario"]
FOCO, MOUSE = frozenset({"focus"}), frozenset({"hover"})


def _lum(cor: str) -> float:
    def canal(v: int) -> float:
        v = v / 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = core._hex_rgb(cor)
    return 0.2126 * canal(r) + 0.7152 * canal(g) + 0.0722 * canal(b)


def _contraste(a: str, b: str) -> float:
    claro, escuro = sorted((_lum(a), _lum(b)), reverse=True)
    return (claro + 0.05) / (escuro + 0.05)


def _temas(so_os_de_fabrica: bool = False):
    """(nome, tokens) de cada tema: os dois de fábrica, ou todos (cada acento no escuro e em cada superfície clara)."""
    if so_os_de_fabrica:
        for nome, escuro, acento in TEMAS_DE_FABRICA:
            yield nome, core._theme_tokens(escuro, acento)
        return
    for acento in ACENTOS:
        yield f"escuro/{acento}", core._theme_tokens(True, acento)
        for superficie, contraste in SUPERFICIES_CLARAS:
            yield f"claro/{acento}/{superficie}", core._theme_tokens(False, acento, superficie, contraste)


def _folha(tokens: dict) -> list[Regra]:
    return ler_a_folha(core._build_app_stylesheet(tokens))


def _final(regras: list[Regra], nome: str, extras: frozenset = frozenset()) -> dict:
    botao = BOTOES[nome]
    return propriedades_finais(regras, botao, botao.estados | extras)


def _borda(regras: list[Regra], nome: str, extras: frozenset = frozenset()):
    """(cor, seletor que a deu) da borda do botão `nome` com `extras` ligados; (None, None) se nenhuma regra define a borda."""
    return _final(regras, nome, extras).get("borda", (None, None))


def _fundo_que_se_ve(regras: list[Regra], nome: str, extras: frozenset, tokens: dict) -> str:
    """O fundo do botão com `extras`; o botão transparente mostra o que está atrás dele (a barra e a janela têm a mesma cor: `window`)."""
    cor = _final(regras, nome, extras).get("fundo", (tokens["window"], None))[0]
    return tokens["window"] if cor == "transparent" else cor


# ================================================================================================ controles: o leitor confere com a folha de hoje
def _regra_solta(texto: str) -> Regra:
    return ler_a_folha(texto + " { color: #000000; }")[0]


def test_a_especificidade_segue_a_conta_do_qt():
    for texto, esperado in (("QPushButton", 1), ("QPushButton:focus", 0x11), ("QPushButton:default:focus", 0x21), ('QPushButton[primary="true"]', 0x11),
                            ('QPushButton[primary="true"]:hover', 0x21), ("QToolBar QToolButton", 2), ("QToolBar QToolButton:focus", 0x12),
                            ("QToolBar QToolButton:checked:focus", 0x22), ('QToolBar QToolButton[primary="true"]:hover', 0x22), ("QPushButton:!disabled", 0x11)):
        assert _regra_solta(texto).especificidade() == esperado, texto


def test_a_folha_tem_menos_de_256_regras_porque_o_peso_do_qt_soma_a_ordem_a_especificidade():
    # peso = ordem + especificidade × 0x100: com 256 blocos ou mais a ordem de um deles passaria a valer como especificidade, e esta leitura (e o Qt) trocariam as regras de lugar.
    assert len(re.findall(r"\{", core._APP_QSS)) < 256


def test_o_leitor_separa_os_seletores_de_um_bloco_e_marca_os_de_subcontrole():
    regras = ler_a_folha(core._build_app_stylesheet(core._theme_tokens(True, "#ffc53d")))
    assert len(regras) > 60
    padrao = [r for r in regras if r.texto in ("QPushButton:default", 'QPushButton[primary="true"]')]
    assert len(padrao) == 2 and padrao[0].ordem == padrao[1].ordem and padrao[0].declaracoes == padrao[1].declaracoes
    assert {"QTabBar::tab", "QScrollBar::add-line", "QToolBar::separator"} <= {r.texto for r in regras if r.e_de_subcontrole()}
    assert not any(r.e_de_subcontrole() for r in regras if r.texto in ("QPushButton", "QToolBar QToolButton"))


def test_o_leitor_confere_com_o_que_a_folha_de_hoje_mostra_no_texto():
    t = core._theme_tokens(True, "#ffc53d")
    regras = _folha(t)

    def acha(nome, extras=frozenset()):
        dados = _final(regras, nome, extras)
        return {chave: dados[chave][0] for chave in dados}
    assert acha("comum") == {"borda": t["border_strong"], "fundo": t["button"], "texto": t["text"]}, "QPushButton: o atalho `border:` dá a cor da borda"
    assert acha("comum", MOUSE)["borda"] == t["muted"] and acha("comum", MOUSE)["fundo"] == t["hover"]
    assert acha("primario")["fundo"] == t["accent"] and acha("primario")["texto"] == t["on_accent"], "[primary] é mais específico que QPushButton"
    assert acha("padrao")["fundo"] == t["accent"] and acha("padrao", MOUSE)["borda"] == t["accent_hover"], ":default:hover vem depois de :hover e é mais específico"
    assert acha("barra-comum") == {"borda": "transparent", "fundo": "transparent", "texto": t["text"]}
    assert acha("barra-comum", MOUSE)["borda"] == t["border"] and acha("barra-comum", MOUSE)["fundo"] == t["hover"]
    assert acha("barra-marcado")["fundo"] == t["accent_soft"] and acha("barra-marcado")["borda"] == t["accent"]
    assert acha("barra-primario")["fundo"] == t["accent"] and acha("barra-primario", MOUSE)["fundo"] == t["accent_hover"]
    assert acha("barra-perigo")["texto"] == t["danger"] and acha("barra-perigo")["borda"] == "transparent"


def test_o_seletor_com_antepassado_so_vale_dentro_da_barra_e_o_atributo_so_com_a_propriedade():
    regras = _folha(core._theme_tokens(True, "#ffc53d"))
    solto = Botao("QToolButton")
    assert "borda" not in propriedades_finais(regras, solto, frozenset()), "um QToolButton fora da barra só tem a regra do QWidget: sem borda"
    assert "borda" in propriedades_finais(regras, Botao("QToolButton", ancestrais=("QFrame", "QToolBar", "QWidget")), frozenset())
    sem_a_propriedade = Botao("QPushButton", (("primary", "false"),))
    assert propriedades_finais(regras, sem_a_propriedade, frozenset())["fundo"][0] == core._theme_tokens(True, "#ffc53d")["button"]


def test_o_foco_do_botao_comum_ja_aparece_e_ja_vence_o_mouse():
    # O que a folha de hoje já faz pelo QPushButton comum (a regra da linha `QPushButton:focus`): o T4a leva o mesmo aos demais botões.
    for nome, tokens in _temas(so_os_de_fabrica=True):
        regras = _folha(tokens)
        sem, com, so_mouse, os_dois = (_borda(regras, "comum", extras)[0] for extras in (frozenset(), FOCO, MOUSE, FOCO | MOUSE))
        assert com == tokens["accent"] and com != sem, nome
        assert os_dois == com and com != so_mouse, nome


def test_o_foco_dos_campos_de_texto_ja_aparece():
    for nome, tokens in _temas(so_os_de_fabrica=True):
        campo = Botao("QLineEdit")
        regras = _folha(tokens)
        sem = propriedades_finais(regras, campo, frozenset())["borda"][0]
        com = propriedades_finais(regras, campo, FOCO)["borda"][0]
        assert sem == tokens["border_strong"] and com == tokens["accent"], nome


# ================================================================================================ T4a-5: o foco aparece
@pytest.mark.parametrize("nome", QUE_O_TAB_ALCANCA, ids=QUE_O_TAB_ALCANCA)
def test_o_foco_muda_a_borda_de_cada_botao_que_o_tab_alcanca(nome):
    for tema, tokens in _temas(so_os_de_fabrica=True):
        regras = _folha(tokens)
        sem, vinda_sem = _borda(regras, nome)
        com, vinda_com = _borda(regras, nome, FOCO)
        assert sem is not None, f"{nome}/{tema}: nenhuma regra dá borda ao botão (o leitor não o conhece?)"
        assert com != sem, (f"{nome}/{tema}: o botão com o foco tem a MESMA borda do botão sem foco ({com}); "
                            f"sem foco ela vem de `{vinda_sem}` e com foco de `{vinda_com}`: com o Tab o foco não aparece")


@pytest.mark.parametrize("nome", QUE_O_TAB_ALCANCA, ids=QUE_O_TAB_ALCANCA)
def test_o_foco_vence_o_mouse_em_cima_do_botao(nome):
    # Quem passa o mouse por cima do botão que tem o foco não pode apagar o foco: a regra de foco vem DEPOIS das de mouse e é tão específica quanto elas.
    for tema, tokens in _temas(so_os_de_fabrica=True):
        regras = _folha(tokens)
        so_foco, vinda_do_foco = _borda(regras, nome, FOCO)
        so_mouse, vinda_do_mouse = _borda(regras, nome, MOUSE)
        os_dois, vinda_dos_dois = _borda(regras, nome, FOCO | MOUSE)
        assert os_dois == so_foco, (f"{nome}/{tema}: com o foco e o mouse a borda é {os_dois} (de `{vinda_dos_dois}`); "
                                    f"só com o foco seria {so_foco} (de `{vinda_do_foco}`): o mouse apaga o foco")
        assert so_foco != so_mouse, f"{nome}/{tema}: o foco ({so_foco}) tem a mesma borda do mouse em cima ({vinda_do_mouse}): não se distingue"


def test_cada_regra_de_foco_nova_existe_e_so_declara_a_cor_da_borda():
    # "Só a cor da borda" = o tamanho do botão não muda (a regra de ouro da folha). A forma `border-color: @token@`, com um token que o tema define.
    regras = ler_a_folha(core._APP_QSS)
    tokens = set(core._theme_tokens(True, "#ffc53d"))
    problemas = []
    for texto in REGRAS_NOVAS:
        cadeia = _ler_cadeia(texto)
        achadas = [r for r in regras if r.cadeia == cadeia]
        if len(achadas) != 1:
            problemas.append(f"`{texto}`: {len(achadas)} regras (devia haver uma)")
            continue
        declaracoes = achadas[0].declaracoes
        if len(declaracoes) != 1 or declaracoes[0][0] != "border-color" or not re.fullmatch(r"@([a-z_]+)@", declaracoes[0][1]):
            problemas.append(f"`{texto}`: declara {declaracoes} (devia ser só `border-color: @token@`)")
        elif declaracoes[0][1].strip("@") not in tokens:
            problemas.append(f"`{texto}`: o token {declaracoes[0][1]} não existe no tema")
    assert not problemas, "regras de foco que faltam ou estão fora da forma:\n" + "\n".join(problemas)


@pytest.mark.parametrize("nome", COM_CONTRASTE_NOS_TEMAS_DE_FABRICA, ids=COM_CONTRASTE_NOS_TEMAS_DE_FABRICA)
def test_o_foco_tem_contraste_de_3_para_1_com_o_fundo_do_botao_nos_temas_padrao(nome):
    for tema, tokens in _temas(so_os_de_fabrica=True):
        regras = _folha(tokens)
        cor, vinda = _borda(regras, nome, FOCO)
        fundo = _fundo_que_se_ve(regras, nome, FOCO, tokens)
        assert cor is not None and HEX.match(cor), f"{nome}/{tema}: a borda com o foco é {cor!r} (de `{vinda}`): não é uma cor que se veja"
        assert _contraste(cor, fundo) >= LIMITE_DE_CONTRASTE, (
            f"{nome}/{tema}: a borda do foco {cor} (de `{vinda}`) tem contraste {_contraste(cor, fundo):.2f}:1 com o fundo {fundo}; o mínimo é {LIMITE_DE_CONTRASTE}:1")


@pytest.mark.parametrize("nome", DE_ACENTO, ids=DE_ACENTO)
def test_o_foco_dos_botoes_de_acento_se_ve_em_qualquer_acento_e_tema(nome):
    # O botão marcado, o primário e o padrão têm a cor do acento no fundo ou na borda; o foco não pode sumir quando o usuário escolhe outro acento ou superfície.
    for tema, tokens in _temas():
        regras = _folha(tokens)
        sem, _vinda_sem = _borda(regras, nome)
        com, vinda = _borda(regras, nome, FOCO)
        fundo = _fundo_que_se_ve(regras, nome, FOCO, tokens)
        assert com != sem, f"{nome}/{tema}: com o foco a borda segue {com} (de `{vinda}`), igual à de sem foco"
        assert com is not None and HEX.match(com) and _contraste(com, fundo) >= LIMITE_DE_CONTRASTE, (
            f"{nome}/{tema}: a borda do foco {com!r} (de `{vinda}`) não contrasta {LIMITE_DE_CONTRASTE}:1 com o fundo {fundo}")


def test_a_folha_montada_traz_as_regras_de_foco_com_as_cores_do_tema():
    for tema, tokens in _temas(so_os_de_fabrica=True):
        montada = ler_a_folha(core._build_app_stylesheet(tokens))
        molde = {r.cadeia: r for r in ler_a_folha(core._APP_QSS)}
        for texto in REGRAS_NOVAS:
            cadeia = _ler_cadeia(texto)
            assert cadeia in molde, f"{tema}: `{texto}` não está na folha"
            token = molde[cadeia].declaracoes[0][1].strip("@")
            esperada = tokens[token]
            achadas = [r for r in montada if r.cadeia == cadeia]
            assert len(achadas) == 1 and achadas[0].declaracoes == (("border-color", esperada),), (
                f"{tema}: `{texto}` devia declarar border-color: {esperada} (o token {token}) e declara {[a.declaracoes for a in achadas]}")
            assert HEX.match(esperada), f"{tema}: o token {token} não é uma cor"
