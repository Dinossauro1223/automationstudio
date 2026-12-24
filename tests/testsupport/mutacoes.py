"""Verificador de mutações: prova que a suíte de testes PEGA defeitos de verdade.

Uma suíte verde só diz que o código atual passa. Não diz que os testes enxergariam um defeito. Este verificador planta,
um de cada vez e numa CÓPIA do projeto, defeitos parecidos com os que já apareceram (ou que poderiam aparecer) e roda a
suíte inteira contra cada cópia. Um defeito que a suíte pega é "morto"; um que passa despercebido "sobreviveu", e aí o
buraco está nos testes: é preciso escrever o teste que o mataria (ou documentar por que o defeito é inofensivo).

    py tests/testsupport/mutacoes.py --validar         # só confere que cada defeito ainda se aplica ao código (rápido)
    py tests/testsupport/mutacoes.py --listar          # lista os defeitos
    py tests/testsupport/mutacoes.py                   # roda todos (alguns minutos) e grava logs/mutacoes_last_run.txt
    py tests/testsupport/mutacoes.py --so MOT01,GRV08  # só alguns
    py tests/testsupport/mutacoes.py --area gravador   # só uma área
    py tests/testsupport/mutacoes.py --tabela          # tabela em Markdown (para a documentação)
    py tests/testsupport/mutacoes.py --retomar         # continua de onde uma rodada interrompida parou (ver abaixo)

Como funciona e por que dá para confiar:
  * a cópia do projeto é descartável: o código original nunca é tocado;
  * cada defeito é um trecho de texto que precisa aparecer EXATAMENTE o número esperado de vezes: se o código mudar e o
    trecho sumir (ou ficar ambíguo), o defeito é recusado em vez de plantado no lugar errado;
  * o defeito precisa compilar e o pacote precisa importar; senão ele é "inválido" e não conta como morto;
  * "morto" significa: algum teste que PASSAVA na cópia sem defeito passou a FALHAR (compara-se com uma rodada de referência);
  * nunca envia entrada de verdade: AS_ALLOW_REAL_INPUT e AS_ATUALIZAR_GOLDEN são removidos do ambiente das rodadas;
  * a rodada inteira leva cerca de 55 minutos e cada resultado é gravado assim que sai (logs/mutacoes_progresso.jsonl). Se
    ela for interrompida (Ctrl+C, queda de energia, o computador dormiu), `--retomar` continua dali. O progresso só vale
    para o MESMO projeto: ele guarda uma impressão digital de tudo o que as cópias enxergam, e se o código ou os testes
    mudaram desde então a retomada é recusada (misturar resultados de suítes diferentes enganaria).
Defeitos de interface (editor de comandos) rodam com o dublê de widgets. Com AS_MUTACOES_QT_REAL=1 e o PySide6 instalado rodam
com o PySide6 de verdade; não é o padrão porque os testes da janela principal podem travar no Qt de verdade e este verificador
não os isola um por processo (o lançador `Rodar_Testes.bat` isola).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import dataclasses
import datetime
import fnmatch
import hashlib
import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import warnings
from typing import Callable

RAIZ_PADRAO = pathlib.Path(__file__).resolve().parents[2]
LOGICA, INTERFACE = "logica", "interface"
LIMITE_POR_RODADA_S = 900  # uma rodada que passa disso é considerada travada (o defeito travou o motor)
IGNORAR_NA_COPIA = ("__pycache__", "logs", ".git", ".pytest_cache", "*.pyc", "*.zip", "*.db", "*.db-wal", "*.db-shm")


class ErroDeMutante(Exception):
    """O defeito não pode ser plantado (trecho não encontrado, ambíguo, igual ao original ou código que não compila)."""


@dataclasses.dataclass(frozen=True)
class Mutante:
    id: str
    area: str
    descricao: str            # o defeito plantado
    protege: str              # o que a suíte deveria garantir (achado, decisão ou comportamento)
    arquivo: str              # relativo à raiz do projeto
    antes: str = ""           # trecho exato a trocar...
    depois: str = ""          # ...por este
    ocorrencia: int = 1       # qual ocorrência trocar (1 = a primeira)
    total: int = 1            # quantas vezes `antes` aparece no arquivo (confere-se: protege contra trecho ambíguo)
    acrescentar: str = ""     # alternativa: texto acrescentado ao fim do arquivo
    funcao: Callable | None = None  # alternativa: função texto -> texto (ou bytes -> bytes se `binario`)
    binario: bool = False
    novos_arquivos: tuple = ()  # ((caminho relativo, conteúdo), ...) criados na cópia
    apagar: bool = False      # alternativa: o arquivo é apagado da cópia
    modo: str = LOGICA        # LOGICA (Qt de mentira, só lógica) ou INTERFACE (editor de comandos)


# ------------------------------------------------------------------------------------------------ aplicar um defeito
def _ler(caminho: pathlib.Path) -> tuple[str, str]:
    bruto = caminho.read_bytes().decode("utf-8")
    fim_de_linha = "\r\n" if "\r\n" in bruto else "\n"
    return bruto.replace("\r\n", "\n"), fim_de_linha


def _escrever(caminho: pathlib.Path, texto: str, fim_de_linha: str) -> None:
    caminho.write_bytes(texto.replace("\n", fim_de_linha).encode("utf-8"))


def aplicar_no_texto(texto: str, m: Mutante) -> str:
    """O texto do arquivo com o defeito plantado. Levanta ErroDeMutante se o defeito não pode ser plantado com segurança."""
    if m.funcao is not None:
        novo = m.funcao(texto)
    elif m.acrescentar:
        novo = texto.rstrip("\n") + "\n\n" + m.acrescentar.strip("\n") + "\n"
    else:
        if not m.antes:
            raise ErroDeMutante(f"{m.id}: defeito sem trecho, função nem texto a acrescentar")
        achados = texto.count(m.antes)
        if achados != m.total:
            raise ErroDeMutante(f"{m.id}: o trecho aparece {achados} vez(es) em {m.arquivo}, esperava {m.total}; o código mudou?")
        if not 1 <= m.ocorrencia <= achados:
            raise ErroDeMutante(f"{m.id}: ocorrência {m.ocorrencia} não existe ({achados} no arquivo)")
        posicao = -len(m.antes)
        for _ in range(m.ocorrencia):
            posicao = texto.find(m.antes, posicao + len(m.antes))
        novo = texto[:posicao] + m.depois + texto[posicao + len(m.antes):]
    if novo == texto:
        raise ErroDeMutante(f"{m.id}: o defeito não muda nada no arquivo")
    return novo


def aplicar(raiz: pathlib.Path, m: Mutante) -> None:
    """Planta o defeito na árvore `raiz` (uma cópia!). Confere que o resultado ainda compila."""
    for caminho, conteudo in m.novos_arquivos:
        destino = raiz / caminho
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(conteudo, encoding="utf-8")
    alvo = raiz / m.arquivo
    if m.apagar:
        if not alvo.exists():
            raise ErroDeMutante(f"{m.id}: {m.arquivo} não existe")
        alvo.unlink()
        return
    if m.novos_arquivos and not (m.antes or m.acrescentar or m.funcao):
        return
    if not alvo.exists():
        raise ErroDeMutante(f"{m.id}: {m.arquivo} não existe")
    if m.binario:
        bruto = alvo.read_bytes()
        novo = m.funcao(bruto)
        if novo == bruto:
            raise ErroDeMutante(f"{m.id}: o defeito não muda nada no arquivo")
        alvo.write_bytes(novo)
        return
    texto, fim_de_linha = _ler(alvo)
    novo = aplicar_no_texto(texto, m)
    if alvo.suffix == ".py":
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")  # o defeito EST10 planta de propósito um escape inválido
                compile(novo, str(alvo), "exec")
        except SyntaxError as exc:
            raise ErroDeMutante(f"{m.id}: o código com o defeito não compila: {exc}") from exc
    _escrever(alvo, novo, fim_de_linha)


def validar(raiz: pathlib.Path, catalogo: list[Mutante]) -> list[str]:
    """Problemas do catálogo contra o código em `raiz`, sem rodar nenhum teste. Lista vazia = todo defeito se aplica."""
    problemas, ids = [], set()
    for m in catalogo:
        if m.id in ids:
            problemas.append(f"{m.id}: id repetido")
        ids.add(m.id)
        if m.modo not in (LOGICA, INTERFACE):
            problemas.append(f"{m.id}: modo desconhecido {m.modo!r}")
        with tempfile.TemporaryDirectory(prefix="as_mutval_") as pasta:
            area = pathlib.Path(pasta)
            alvo = raiz / m.arquivo
            if m.apagar or m.novos_arquivos and not (m.antes or m.acrescentar or m.funcao):
                if m.apagar and not alvo.exists():
                    problemas.append(f"{m.id}: {m.arquivo} não existe")
                continue
            if not alvo.exists():
                problemas.append(f"{m.id}: {m.arquivo} não existe")
                continue
            copia = area / alvo.name
            shutil.copy2(alvo, copia)
            try:
                aplicar(area, dataclasses.replace(m, arquivo=alvo.name, novos_arquivos=()))
            except ErroDeMutante as exc:
                problemas.append(str(exc))
    return problemas


# ------------------------------------------------------------------------------------------------ rodar a suíte
def modo_da_interface() -> str:
    """"widgets" (o dublê funcional do editor de comandos) ou "" (o PySide6 de verdade).

    O padrão é o dublê. A rodada de 18/10/2026 no Windows mostrou que um teste da janela principal pode travar no Qt de verdade,
    e este verificador roda a suíte inteira, num processo só e sem o isolamento um-teste-por-processo do lançador, uma vez por
    defeito: o travamento de um teste que nada tem a ver com o defeito faria o defeito parecer "morto". Nenhum defeito do
    catálogo depende da janela principal. Para usar o Qt de verdade: AS_MUTACOES_QT_REAL=1, com o PySide6 instalado."""
    if os.environ.get("AS_MUTACOES_QT_REAL") == "1" and importlib.util.find_spec("PySide6") is not None:
        return ""
    return "widgets"


def ambiente_da_rodada(copia: pathlib.Path, modo: str) -> dict:
    env = dict(os.environ)
    for nome in ("AS_ALLOW_REAL_INPUT", "AS_ATUALIZAR_GOLDEN", "AS_TEST_QT_STUB", "AS_ROOT"):
        env.pop(nome, None)  # nunca enviar entrada de verdade nem regravar referências a partir de uma rodada de defeito
    stub = "1" if modo == LOGICA else modo_da_interface()
    if stub:
        env["AS_TEST_QT_STUB"] = stub
    env.update(AS_ROOT=str(copia), AS_FORCE_MINIMAL_RUNNER="1", AS_MUTACAO_EM_CURSO="1", PYTHONDONTWRITEBYTECODE="1")
    return env


def analisar_saida(saida: str) -> tuple[set[str], dict | None]:
    """(testes que falharam, contagens do RESUMO ou None se a rodada não chegou ao fim) a partir da saída do executor."""
    falhas = {linha[len("FALHOU"):].strip() for linha in saida.splitlines() if linha.startswith("FALHOU ")}
    resumo = re.search(r"RESUMO: (\d+) passou, (\d+) falhou, (\d+) pulado, (\d+) xfail", saida)
    contagens = None
    if resumo:
        contagens = dict(zip(("passou", "falhou", "pulado", "xfail"), map(int, resumo.groups())))
    return falhas, contagens


def importa_sem_erro(copia: pathlib.Path, modo: str) -> str:
    """"" se todos os módulos do pacote ainda importam na cópia com o defeito; senão a mensagem de erro."""
    codigo = (
        "import importlib, os, pathlib, sys\n"
        "raiz = pathlib.Path(sys.argv[1]); modo = sys.argv[2]\n"
        "sys.path[:0] = [str(raiz), str(raiz / 'tests')]\n"
        "if modo == '1': sys.path.insert(0, str(raiz / 'tests' / 'testsupport' / 'qt_stub'))\n"
        "elif modo == 'widgets': sys.path.insert(0, str(raiz / 'tests' / 'testsupport' / 'qt_double'))\n"
        "os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')\n"
        "for arquivo in sorted((raiz / 'automationstudio').glob('*.py')):\n"
        "    if arquivo.stem != '__init__':\n"
        "        importlib.import_module('automationstudio.' + arquivo.stem)\n"
    )
    env = ambiente_da_rodada(copia, modo)
    modo_stub = env.get("AS_TEST_QT_STUB", "")
    try:
        r = subprocess.run([sys.executable, "-c", codigo, str(copia), modo_stub], cwd=copia, env=env,
                           capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        return "a importação do pacote travou"
    return "" if r.returncode == 0 else (r.stderr.strip().splitlines() or ["erro desconhecido"])[-1]


def rodar_suite(copia: pathlib.Path, modo: str) -> tuple[set[str], dict | None, bool, str]:
    """(falhas, contagens, travou, final da saída) de uma rodada completa da suíte na cópia."""
    comando = [sys.executable, str(copia / "tests" / "testsupport" / "run_minimal.py"), "-q"]
    try:
        r = subprocess.run(comando, cwd=copia, env=ambiente_da_rodada(copia, modo), capture_output=True, text=True,
                           timeout=LIMITE_POR_RODADA_S, errors="replace")
    except subprocess.TimeoutExpired as exc:
        parcial = (exc.stdout or b"")
        parcial = parcial.decode("utf-8", "replace") if isinstance(parcial, bytes) else parcial
        return set(), None, True, parcial[-400:]
    falhas, contagens = analisar_saida(r.stdout)
    return falhas, contagens, False, (r.stdout + r.stderr)[-400:]


def classificar(falhas: set[str], referencia: set[str], contagens: dict | None, travou: bool) -> tuple[str, list[str]]:
    """("morto" | "sobreviveu" | "invalido", testes que passaram a falhar)."""
    if travou:
        return "morto", ["(a suíte travou: tempo esgotado)"]
    if contagens is None:
        return "invalido", []
    novas = sorted(falhas - referencia)
    return ("morto" if novas else "sobreviveu"), novas


@dataclasses.dataclass
class Resultado:
    mutante: Mutante
    status: str
    mortos_por: list[str]
    detalhe: str = ""
    segundos: float = 0.0


def executar_um(raiz: pathlib.Path, m: Mutante, referencias: dict, manter: bool = False) -> Resultado:
    inicio = time.monotonic()
    pasta = pathlib.Path(tempfile.mkdtemp(prefix=f"as_mut_{m.id}_"))
    copia = pasta / "projeto"
    try:
        shutil.copytree(raiz, copia, ignore=shutil.ignore_patterns(*IGNORAR_NA_COPIA))
        try:
            aplicar(copia, m)
        except ErroDeMutante as exc:
            return Resultado(m, "invalido", [], str(exc), time.monotonic() - inicio)
        erro = importa_sem_erro(copia, m.modo)
        if erro:
            return Resultado(m, "invalido", [], f"o pacote não importa com o defeito: {erro}", time.monotonic() - inicio)
        falhas, contagens, travou, final = rodar_suite(copia, m.modo)
        status, mortos = classificar(falhas, referencias[m.modo]["falhas"], contagens, travou)
        detalhe = final.strip().splitlines()[-1] if status == "invalido" and final.strip() else ""
        return Resultado(m, status, mortos, detalhe, time.monotonic() - inicio)
    finally:
        if manter:
            print(f"  (cópia mantida em {copia})")
        else:
            shutil.rmtree(pasta, ignore_errors=True)


def rodada_de_referencia(raiz: pathlib.Path, modos: set[str]) -> dict:
    """Roda a suíte SEM defeito em cada modo usado: o que já falha ali não conta como defeito detectado."""
    referencias = {}
    for modo in sorted(modos):
        pasta = pathlib.Path(tempfile.mkdtemp(prefix="as_mut_ref_"))
        try:
            copia = pasta / "projeto"
            shutil.copytree(raiz, copia, ignore=shutil.ignore_patterns(*IGNORAR_NA_COPIA))
            falhas, contagens, travou, final = rodar_suite(copia, modo)
            if contagens is None or travou:
                raise SystemExit(f"A rodada de referência ({modo}) não terminou: a suíte sem defeito já está quebrada.\n{final}")
            referencias[modo] = {"falhas": falhas, "contagens": contagens}
        finally:
            shutil.rmtree(pasta, ignore_errors=True)
    return referencias


# ------------------------------------------------------------------------------------------------ progresso (retomada)
class ProgressoDeOutroEstado(Exception):
    """O progresso gravado é de um projeto diferente do atual (código ou testes mudaram)."""


def _ignorado(nome: str) -> bool:
    return any(fnmatch.fnmatch(nome, padrao) for padrao in IGNORAR_NA_COPIA)


def impressao_digital(raiz: pathlib.Path) -> str:
    """Resumo de TUDO o que as cópias enxergam (o mesmo filtro da cópia: sem logs, caches nem bancos).

    Se o código ou os testes mudarem, resultados guardados de uma rodada anterior deixam de valer.
    """
    resumo = hashlib.sha256()
    for pasta, subpastas, arquivos in os.walk(raiz):
        subpastas[:] = sorted(d for d in subpastas if not _ignorado(d))
        for nome in sorted(arquivos):
            if _ignorado(nome):
                continue
            caminho = pathlib.Path(pasta) / nome
            resumo.update(caminho.relative_to(raiz).as_posix().encode("utf-8") + b"\0")
            resumo.update(caminho.read_bytes() + b"\0")
    return resumo.hexdigest()[:16]


def _linha(dados: dict) -> str:
    return json.dumps(dados, ensure_ascii=False, sort_keys=True) + "\n"


def iniciar_progresso(caminho: pathlib.Path, impressao: str, versao: str) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(_linha({"tipo": "cabecalho", "impressao": impressao, "versao": versao}), encoding="utf-8")


def gravar_no_progresso(caminho: pathlib.Path, dados: dict) -> None:
    with open(caminho, "a", encoding="utf-8") as arquivo:
        arquivo.write(_linha(dados))
        arquivo.flush()
        os.fsync(arquivo.fileno())


def dados_do_resultado(r: Resultado) -> dict:
    return {"tipo": "resultado", "id": r.mutante.id, "status": r.status, "mortos_por": list(r.mortos_por),
            "detalhe": r.detalhe, "segundos": r.segundos}


def dados_da_referencia(modo: str, referencia: dict) -> dict:
    return {"tipo": "referencia", "modo": modo, "falhas": sorted(referencia["falhas"]), "contagens": referencia["contagens"]}


def ler_progresso(caminho: pathlib.Path, impressao: str, por_id: dict[str, Mutante]) -> tuple[list[Resultado], dict]:
    """(resultados, referências) gravados para ESTE projeto. Levanta ProgressoDeOutroEstado se o projeto mudou.

    Uma linha cortada no fim (a rodada foi morta no meio da gravação) é ignorada; um defeito que saiu do catálogo também.
    """
    resultados: dict[str, Resultado] = {}
    referencias: dict[str, dict] = {}
    cabecalho = None
    for texto in caminho.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            dados = json.loads(texto)
        except ValueError:
            continue
        if not isinstance(dados, dict):
            continue
        if dados.get("tipo") == "cabecalho":
            cabecalho = dados
        elif dados.get("tipo") == "referencia":
            referencias[dados["modo"]] = {"falhas": set(dados["falhas"]), "contagens": dados["contagens"]}
        elif dados.get("tipo") == "resultado" and dados.get("id") in por_id and dados.get("status") in ("morto", "sobreviveu", "invalido"):
            resultados[dados["id"]] = Resultado(por_id[dados["id"]], dados["status"], list(dados.get("mortos_por", [])),
                                                dados.get("detalhe", ""), float(dados.get("segundos", 0.0)))
    if cabecalho is None or cabecalho.get("impressao") != impressao:
        raise ProgressoDeOutroEstado(f"o progresso em {caminho} é de outro estado do projeto (o código ou os testes mudaram)")
    return list(resultados.values()), referencias


# ------------------------------------------------------------------------------------------------ relatório
def relatorio(resultados: list[Resultado], referencias: dict, segundos: float, versao: str, retomados: int = 0) -> str:
    linhas = [f"VERIFICADOR DE MUTAÇÕES — Automation Studio {versao}",
              f"Data: {datetime.datetime.now().isoformat(timespec='seconds')}   Python: {sys.version.split()[0]}   "
              f"Interface: {'PySide6 de verdade' if modo_da_interface() == '' else 'dublê de widgets'}",
              ""]
    for modo, dados in sorted(referencias.items()):
        c = dados["contagens"]
        linhas.append(f"Referência ({modo}): {c['passou']} passou, {c['falhou']} falhou, {c['pulado']} pulado, {c['xfail']} xfail"
                      + (f"  — já falhavam: {sorted(dados['falhas'])}" if dados["falhas"] else ""))
    if retomados:
        linhas.append(f"Retomada: {retomados} dos {len(resultados)} resultados vieram do progresso gravado (mesmo projeto).")
    linhas.append("")
    ordem = {"sobreviveu": 0, "invalido": 1, "morto": 2}
    for r in sorted(resultados, key=lambda r: (ordem[r.status], r.mutante.id)):
        marca = {"morto": "MORTO     ", "sobreviveu": "SOBREVIVEU ", "invalido": "INVÁLIDO  "}[r.status]
        linhas.append(f"{marca}{r.mutante.id:<8} [{r.mutante.area}] {r.mutante.descricao}  ({r.segundos:.0f}s)")
        if r.status == "morto":
            mostrados = ", ".join(r.mortos_por[:3]) + (f" (+{len(r.mortos_por) - 3})" if len(r.mortos_por) > 3 else "")
            linhas.append(f"            morto por {len(r.mortos_por)} teste(s): {mostrados}")
        elif r.status == "sobreviveu":
            linhas.append(f"            BURACO NA SUÍTE: nenhum teste falhou. Deveria proteger: {r.mutante.protege}")
        else:
            linhas.append(f"            {r.detalhe}")
    mortos = sum(r.status == "morto" for r in resultados)
    vivos = [r for r in resultados if r.status == "sobreviveu"]
    invalidos = [r for r in resultados if r.status == "invalido"]
    validos = mortos + len(vivos)
    linhas += ["", f"RESUMO: {mortos} mortos, {len(vivos)} sobreviveram, {len(invalidos)} inválidos (de {len(resultados)}) "
                   f"— pontuação {100 * mortos / validos:.1f}% dos defeitos válidos pegos em {segundos / 60:.1f} min" if validos else "RESUMO: nada rodou"]
    if vivos:
        linhas.append("SOBREVIVENTES: " + ", ".join(r.mutante.id for r in vivos))
    if invalidos:
        linhas.append("INVÁLIDOS (o catálogo precisa de conserto): " + ", ".join(r.mutante.id for r in invalidos))
    return "\n".join(linhas) + "\n"


def tabela_markdown(catalogo: list[Mutante]) -> str:
    linhas = ["| Id | Área | Defeito plantado | O que a suíte deve garantir |", "|---|---|---|---|"]
    for m in catalogo:
        linhas.append(f"| {m.id} | {m.area} | {m.descricao} | {m.protege} |")
    return "\n".join(linhas) + "\n"


# ------------------------------------------------------------------------------------------------ catálogo
def L(*linhas: str) -> str:
    """Junta linhas com \\n (deixa os trechos de várias linhas legíveis)."""
    return "\n".join(linhas)


def _m(id: str, area: str, descricao: str, protege: str, arquivo: str, antes: str = "", depois: str = "", **resto) -> Mutante:
    return Mutante(id=id, area=area, descricao=descricao, protege=protege, arquivo=arquivo, antes=antes, depois=depois, **resto)


IS = "automationstudio/input_system.py"
CORE = "automationstudio/core.py"
PRJ = "automationstudio/project.py"
EDI = "automationstudio/command_editor.py"
ATV = "automationstudio/ativacao.py"
ATU = "automationstudio/ativacao_ui.py"
JAN = "automationstudio/main_window.py"
CTL = "automationstudio/controle_ui.py"
GOLD = "tests/data/golden/"


def _sem_tecla_padrao(texto: str) -> str:
    """Tira as duas camadas que dão a tecla "=" a um mapa sem tecla (a leitura e o __init__ do mapa)."""
    leitura, construtor = 'hotkey=data.get("hotkey") or "=",', "        if not self.hotkey:"
    assert leitura in texto and construtor in texto, "as duas camadas da tecla padrão mudaram: atualize o defeito MOD66"
    return texto.replace(leitura, 'hotkey=data.get("hotkey"),', 1).replace(construtor, "        if False:", 1)


def _motor_guardado(texto: str) -> str:
    """O controlador guarda `janela.engine` ao ser criado e passa a usar a cópia (uma referência que ficaria velha)."""
    guardado = texto.replace("        self.janela = janela\n", "        self.janela = janela\n        self._motor = janela.engine\n", 1)
    return guardado.replace("self.janela.engine.", "self._motor.")


def _controle_depois_dos_atalhos(texto: str) -> str:
    """Tira `self.controle = ...` de onde está e o põe logo depois do primeiro `self._register_all_hotkeys()` (o de `__init__`)."""
    criacao = "        self.controle = ControladorDeExecucao(self)\n"
    sem = texto.replace(criacao, "", 1)
    alvo = "        self._register_all_hotkeys()\n"
    i = sem.find(alvo)
    return sem if i < 0 else sem[: i + len(alvo)] + criacao + sem[i + len(alvo):]


def _estado_guardado_depois_da_porta(texto: str) -> str:
    """`_sincronizar` guarda o estado acertado só DEPOIS de chamar a porta: uma porta que falha deixa o estado velho e a limpeza repete o pedido."""
    linha = "        self._estado = agora  # antes de chamar a porta: uma porta que falha não faz o mesmo pedido de novo na limpeza\n"
    ultimo = '            fazer("acertar o relógio", lambda: self._porta.ligar_relogio(agora in _AJUSTES))\n'
    assert texto.count(linha) == 1 and texto.count(ultimo) == 1, "o `_sincronizar` mudou: atualize o defeito TKL25"
    return texto.replace(linha, "", 1).replace(ultimo, ultimo + "        self._estado = agora\n", 1)


def _enter_antes_do_corpo(texto: str) -> str:
    """`instalar_enter_nos_botoes(self)` sai de depois da montagem da janela e vai para antes de `self._build_body()` (a janela ainda não está montada)."""
    chamada, corpo = "        instalar_enter_nos_botoes(self)", "        self._build_body()\n"
    assert texto.count(chamada) == 1 and texto.count(corpo) == 1, "o `__init__` da janela mudou: atualize o defeito TFJ02"
    inicio = texto.index(chamada)
    fim = texto.index("\n", inicio) + 1
    linha = texto[inicio:fim]
    return (texto[:inicio] + texto[fim:]).replace(corpo, linha + corpo, 1)


def _guias_antes_do_rodape(texto: str) -> str:
    """`preparar_guias(...)` sai do fim do `__init__` das Configurações e vai para antes de o rodapé (`self.buttons`) existir."""
    chamada = "        preparar_guias(tabs, depois=(self.buttons,))\n"
    rodape = "        buttons=QDialogButtonBox(QDialogButtonBox.Cancel|QDialogButtonBox.Ok)\n        self.buttons = buttons\n"
    assert texto.count(chamada) == 1 and texto.count(rodape) == 1, "o `__init__` das Configurações mudou: atualize o defeito TFJ18"
    return texto.replace(chamada, "", 1).replace(rodape, chamada + rodape, 1)


def _conta_da_combinacao_depois_da_retencao(texto: str) -> str:
    """A janela conta a combinação à ligação DEPOIS de perguntar se a retém: a combinação retida (o Ctrl+V com um comando novo no ar) nunca é contada."""
    conta = "        if na_tabela:\n            self._ligacao.combinacao_chegou(tecla)"
    retencao = "        if na_tabela and self._ligacao.reter_combinacao(tecla):\n"
    assert texto.count(conta) == 1 and texto.count(retencao) == 1, "o `_tecla_apertada` mudou: atualize o defeito TAC32"
    inicio = texto.index(conta)
    fim = texto.index("\n", texto.index("\n", inicio) + 1) + 1          # as duas linhas do `if`, com o comentário da segunda
    bloco = texto[inicio:fim]
    sem = texto[:inicio] + texto[fim:]
    i = sem.index(retencao)
    j = sem.index("\n", sem.index("\n", i) + 1) + 1                      # o `return True` da retenção
    return sem[:j] + bloco + sem[j:]


def _copiado_na_importacao(antes_de: str, copia: str, uso: str, uso_novo: str):
    """O defeito "a fonte é copiada na importação": a linha `copia` entra no módulo antes de `antes_de` e `uso` passa a ler a cópia (`uso_novo`).
    Trocar a fonte depois (como os testes fazem) deixa de mudar o que o módulo mostra."""
    def plantar(texto: str) -> str:
        assert texto.count(antes_de) == 1 and texto.count(uso) == 1, f"o trecho mudou, atualize o defeito da cópia na importação: {uso!r}"
        return texto.replace(uso, uso_novo, 1).replace(antes_de, copia + "\n\n\n" + antes_de, 1)
    return plantar


def catalogo() -> list[Mutante]:
    c: list[Mutante] = []
    add = c.append

    # ---------------------------------------------------------------------------------------------- motor de execução
    add(_m("MOT01", "motor", "a parada não solta o que a thread do motor enviou depois do stop()", "achado 2.01: parada no meio do envio deixava tecla presa",
           IS, L("            if self._stop_requested.is_set():", "                try:", "                    self._release_all()"),
           L("            if False:", "                try:", "                    self._release_all()")))
    add(_m("MOT02", "motor", "a pausa não congela o relógio da timeline", "pausa/retomada continua do ponto em que parou",
           IS, "engine_start += (self._clock.monotonic() - pause_started)", "engine_start += 0.0"))
    add(_m("MOT03", "motor", "a velocidade do mapa é ignorada", "velocidade escala todos os tempos",
           IS, "target_elapsed = event.time / speed", "target_elapsed = event.time"))
    add(_m("MOT04", "motor", "o tempo gasto numa barreira não desloca a timeline", "barreira mantém duração e lacunas planejadas",
           IS, "            engine_start += self._barrier_elapsed\n", "            engine_start += 0.0\n"))
    add(_m("MOT05", "motor", "a parada não é consultada entre os caracteres do texto", "parada no meio do texto interrompe a digitação",
           IS, L("                if self._stop_requested.is_set():", "                    break", "                self._backend.type_text(char)"),
           "                self._backend.type_text(char)"))
    add(_m("MOT06", "motor", "o texto é enviado de uma vez só, não um caractere por vez", "texto sai um caractere por vez",
           IS, L('            for char in str(event.text or ""):', "                if self._stop_requested.is_set():", "                    break",
                 "                self._backend.type_text(char)"), '            self._backend.type_text(str(event.text or ""))'))
    add(_m("MOT07", "motor", "soltar uma tecla não a tira do registro de teclas presas", "fim de execução não solta de novo o que já foi solto",
           IS, "            self._pressed_keys.discard(event.target)\n", "            pass\n"))
    add(_m("MOT08", "motor", "tecla pressionada não é registrada (parada não a soltaria)", "parada solta teclas seguradas",
           IS, L("            self._backend.key_down(event.target)", "            self._pressed_keys.add(event.target)"),
           "            self._backend.key_down(event.target)"))
    add(_m("MOT09", "motor", "botão do mouse pressionado não é registrado (parada não o soltaria)", "parada solta botões segurados",
           IS, L("            self._backend.mouse_down(event.target)", "            self._pressed_buttons.add(event.target)"),
           "            self._backend.mouse_down(event.target)"))
    add(_m("MOT10", "motor", "botão do mouse solto não sai do registro", "fim de execução não solta de novo o que já foi solto",
           IS, "            self._pressed_buttons.discard(event.target)\n", "            pass\n"))
    add(_m("MOT11", "motor", "o padrão de release_all esquece os botões do mouse", "parada solta botões segurados",
           IS, "                self.mouse_up(button)", "                pass"))
    add(_m("MOT12", "motor", "o padrão de release_all esquece as teclas", "parada solta teclas seguradas",
           IS, "                self.key_up(key)", "                pass"))
    add(_m("MOT13", "motor", "repetição roda uma passada a mais (>= vira >)", "contagem de repetições exata",
           IS, "self._current_repeat >= automation_map.repeat_count", "self._current_repeat > automation_map.repeat_count"))
    add(_m("MOT14", "motor", "o intervalo entre repetições é ignorado", "intervalo entre as passadas",
           IS, "                if automation_map.repeat_interval > 0:", "                if False:"))
    add(_m("MOT15", "motor", "parar com o motor pausado não o acorda (a thread nunca vê a parada)", "parada com o motor pausado",
           IS, "        self._pause_event.set()  # libera thread caso esteja pausada, para ela poder checar o stop", "        pass"))
    add(_m("MOT16", "motor", "erro de execução não solta o que estava pressionado", "erro do backend solta o que estava pressionado",
           IS, L("            self._release_all()", "            self._transition_if_possible(State.ERROR)  # a parada de outra thread pode ter terminado antes: o erro ainda é avisado"),
           "            self._transition_if_possible(State.ERROR)  # a parada de outra thread pode ter terminado antes: o erro ainda é avisado"))
    add(_m("MOT17", "motor", "comando que espera processo só espera quando é abrir-aplicativo", "barreira de processo antes do input",
           IS, "        elif event.wait_process:", "        elif False:"))
    add(_m("MOT18", "motor", "o PID do aplicativo recém-aberto não é repassado à espera", "abrir aplicativo + barreira",
           IS, "self._wait_for_process(event, expected_pid=pid)", "self._wait_for_process(event)"))
    add(_m("MOT19", "motor", "condição de atraso não espera", "condição de atraso desloca a timeline",
           IS, "                if seconds and not self._sleep_interruptible(seconds):", "                if False:"))
    add(_m("MOT20", "motor", "a espera de imagem não enxerga o pedido de parada do motor", "parada durante a espera de imagem",
           IS, "stop_event=self._stop_requested,", "stop_event=None,"))
    add(_m("MOT21", "motor", "imagem não encontrada deixa de ser erro", "imagem não encontrada gera erro e nenhum input",
           IS, "                if not result.found:", "                if False:"))
    # (A guarda de `_apply_wait_conditions` que devolve False quando a parada chega durante a espera de imagem é
    # REDUNDANTE com a do `except ProcessReadinessError` do laço: tirar só uma das duas não muda nada que se possa
    # observar, então o defeito plantado é na que protege de verdade, a do laço, que cobre as duas esperas.)
    add(_m("MOT22", "motor", "parar durante a espera por aplicativo vira erro de execução", "parada durante uma espera de prontidão não é erro",
           IS, L("            if self._stop_requested.is_set():", "                self.state.force_to_idle()", "                return"),
           L("            if False:", "                self.state.force_to_idle()", "                return")))
    add(_m("MOT23", "motor", "pausa feita durante uma barreira não segura o input", "pausa durante a espera não envia input",
           IS, "        released = self._apply_wait_conditions(event) and self._checkpoint()", "        released = self._apply_wait_conditions(event)"))
    add(_m("MOT24", "motor", "uma nova execução não para a anterior", "execução exclusiva",
           IS, L("            self.stop(wait=True)", "        self._wait_previous_thread()"), L("            pass", "        self._wait_previous_thread()")))
    add(_m("MOT25", "motor", "mapa inválido é executado", "mapa inválido levanta e não muda o estado",
           IS, L("        errors = automation_map.validate()", "        if errors:"), L("        errors = automation_map.validate()", "        if False:")))
    add(_m("MOT26", "motor", "mapa sem comandos inicia uma execução", "mapa sem comandos não inicia nada",
           IS, L("        if not automation_map.commands:", "            return"), L("        if False:", "            return")))
    add(_m("MOT27", "motor", "o progresso informa o tempo total errado", "progresso informa tempo do evento e total",
           IS, "                    cb(event.time, total_time)", "                    cb(event.time, event.time)"))
    add(_m("MOT28", "motor", "erro num observador de progresso derruba a execução", "observadores com erro não derrubam a execução",
           IS, L("            for cb in list(self.on_progress):", "                try:", "                    cb(event.time, total_time)", "                except Exception:", "                    pass"),
           L("            for cb in list(self.on_progress):", "                cb(event.time, total_time)")))
    add(_m("MOT29", "motor", "o fim natural não solta o que ficou pressionado", "tecla presa em comando 'manter pressionado' é solta no fim",
           IS, L("    def _finish(self, natural_end: bool) -> None:", "        self._release_all()"), L("    def _finish(self, natural_end: bool) -> None:", "        pass")))
    add(_m("MOT30", "motor", "stop() não devolve o motor a IDLE", "estados depois de parar",
           IS, L("        self._release_all()", "        if self.state.state == State.STOPPING:", "            self._transition_if_possible(State.IDLE)"), "        self._release_all()"))
    add(_m("MOT31", "motor", "stop() com o motor ocioso tenta mudar de estado", "parar com o motor ocioso não faz nada",
           IS, L("        if self.state.state in (State.IDLE,):", "            return"), L("        if False:", "            return")))
    add(_m("MOT32", "motor", "pausar fora de execução levanta transição inválida", "pausa e retomada fora de execução são ignoradas",
           IS, L("        if self.state.state != State.RUNNING:", "            return False", "        try:", "            self.state.transition_to(State.PAUSED)",
                 "        except core.InvalidStateTransition:", "            return False", "        self._pause_event.clear()"),
           L("        self.state.transition_to(State.PAUSED)", "        self._pause_event.clear()")))
    add(_m("MOT33", "motor", "o sono interrompível ignora o pedido de parada", "parada durante uma espera por atraso",
           IS, L("        while self._clock.monotonic() < end:", "            if self._stop_requested.is_set():", "                return False"), "        while self._clock.monotonic() < end:"))

    # ---------------------------------------------------------------------------------------------- backend Win32
    add(_m("W3201", "win32", "a roda vertical envia 12 em vez de 120 por entalhe", "WHEEL_DELTA = 120",
           IS, "self._mouse(self.MOUSEEVENTF_WHEEL, int(dy) * 120)", "self._mouse(self.MOUSEEVENTF_WHEEL, int(dy) * 12)"))
    add(_m("W3202", "win32", "a roda horizontal é enviada como vertical", "rolagem horizontal",
           IS, "self._mouse(self.MOUSEEVENTF_HWHEEL, int(dx) * 120)", "self._mouse(self.MOUSEEVENTF_WHEEL, int(dx) * 120)"))
    add(_m("W3203", "win32", "os botões laterais X1 e X2 trocam de lugar no SendInput", "X1 = XBUTTON1, X2 = XBUTTON2",
           IS, '{"x1": self.XBUTTON1, "x2": self.XBUTTON2}', '{"x1": self.XBUTTON2, "x2": self.XBUTTON1}'))
    add(_m("W3204", "win32", "constante KEYEVENTF_UNICODE errada", "caminho Unicode do texto",
           IS, "self.KEYEVENTF_UNICODE = 0x0004", "self.KEYEVENTF_UNICODE = 0x0008"))
    add(_m("W3205", "win32", "SendInput que não enviou nada deixa de ser erro", "falha do SendInput vira exceção",
           IS, "        if sent != 1:", "        if sent < 0:"))
    add(_m("W3206", "win32", "envio parcial em lote deixa de ser erro", "falha do SendInput em lote vira exceção",
           IS, "        if sent != len(items):", "        if sent < 0:"))
    add(_m("W3207", "win32", "key_up de seta não leva a flag de tecla estendida", "teclas estendidas (setas, Delete...) soltas como estendidas",
           IS, "flags = self.KEYEVENTF_KEYUP | (self.KEYEVENTF_EXTENDEDKEY if vk in {0x21,0x22,0x23,0x24,0x25,0x26,0x27,0x28,0x2D,0x2E,0x5B,0x5C,0x5D,0x6F,0xA5} else 0)",
           "flags = self.KEYEVENTF_KEYUP | (self.KEYEVENTF_EXTENDEDKEY if vk in {0x21,0x22,0x23,0x24,0x26,0x27,0x28,0x2D,0x2E,0x5B,0x5C,0x5D,0x6F,0xA5} else 0)"))
    add(_m("W3208", "win32", "key_down de Delete não leva a flag de tecla estendida", "teclas estendidas pressionadas como estendidas",
           IS, "        flags = self.KEYEVENTF_EXTENDEDKEY if vk in {0x21,0x22,0x23,0x24,0x25,0x26,0x27,0x28,0x2D,0x2E,0x5B,0x5C,0x5D,0x6F,0xA5} else 0",
           "        flags = self.KEYEVENTF_EXTENDEDKEY if vk in {0x21,0x22,0x23,0x24,0x25,0x26,0x27,0x28,0x2D,0x5B,0x5C,0x5D,0x6F,0xA5} else 0"))
    add(_m("W3209", "win32", "movimento relativo troca os eixos", "movimento relativo vai para o lado certo",
           IS, "self._mouse(self.MOUSEEVENTF_MOVE, 0, int(x), int(y))", "self._mouse(self.MOUSEEVENTF_MOVE, 0, int(y), int(x))"))
    add(_m("W3210", "win32", "movimento absoluto troca os eixos", "SetCursorPos exato",
           IS, "self.user32.SetCursorPos(int(x), int(y))", "self.user32.SetCursorPos(int(y), int(x))"))
    add(_m("W3211", "win32", "soltar o botão esquerdo envia 'pressionar'", "mouse_up envia a flag UP",
           IS, '"left":self.MOUSEEVENTF_LEFTUP,', '"left":self.MOUSEEVENTF_LEFTDOWN,'))
    add(_m("W3212", "win32", "soltar botão lateral envia 'pressionar'", "mouse_up lateral",
           IS, "self._mouse(self.MOUSEEVENTF_XUP, self._xbutton[b]); return", "self._mouse(self.MOUSEEVENTF_XDOWN, self._xbutton[b]); return"))
    add(_m("W3213", "win32", "texto sem caminho Unicode: caractere fora do layout é descartado", "caractere fora do layout chega pelo caminho Unicode",
           IS, "                self._send_unicode_character(ch)", "                pass"))
    add(_m("W3214", "win32", "caractere fora do plano básico perde a segunda metade (surrogate)", "emoji e símbolos raros chegam inteiros",
           IS, "        for i in range(0, len(units), 2):", "        for i in range(0, min(len(units), 2), 2):"))
    add(_m("W3215", "win32", "SHIFT do layout é enviado como CTRL", "maiúsculas e símbolos usam SHIFT",
           IS, "            modifier_vks.append(0x10)  # SHIFT", "            modifier_vks.append(0x11)  # SHIFT"))
    add(_m("W3216", "win32", "CTRL do layout (ALTGR no ABNT2) é ignorado", "símbolos que o ABNT2 faz com AltGr",
           IS, "        if shift_state & 2:", "        if False:"))
    add(_m("W3221", "win32", "ALT do layout é ignorado", "símbolos que o layout faz com ALT",
           IS, "        if shift_state & 4:", "        if False:"))
    add(_m("W3217", "win32", "til morto vira circunflexo", "ã e õ pela tecla morta do layout brasileiro",
           IS, "'\\u0303': '~',  # tilde", "'\\u0303': '^',  # tilde"))
    add(_m("W3218", "win32", "teclas F deslocadas em um", "tabela de teclas virtuais",
           IS, 'self._vk.update({f"F{i}":0x6F+i for i in range(1,25)})', 'self._vk.update({f"F{i}":0x70+i for i in range(1,25)})'))
    add(_m("W3223", "win32", "a tabela do Win32 volta a ter só F1 a F12: F13 a F24 gravadas não são reproduzidas",
           "25.9: as 24 teclas de função que o monitor grava são as que o SendInput envia", IS,
           'self._vk.update({f"F{i}":0x6F+i for i in range(1,25)})', 'self._vk.update({f"F{i}":0x6F+i for i in range(1,13)})'))
    add(_m("W3219", "win32", "SHIFT mapeado para o VK do CTRL", "tabela de teclas virtuais",
           IS, '"BACKSPACE":0x08,"TAB":0x09,"ENTER":0x0D,"SHIFT":0x10,', '"BACKSPACE":0x08,"TAB":0x09,"ENTER":0x0D,"SHIFT":0x11,'))
    add(_m("W3220", "win32", "o intervalo entre caracteres do Win32 não é respeitado", "intervalo de digitação (a constante do core)",
           IS, L("            if core.TEXT_CHAR_INTERVAL > 0:", "                time.sleep(core.TEXT_CHAR_INTERVAL)"),
           L("            if False:", "                time.sleep(core.TEXT_CHAR_INTERVAL)"), ocorrencia=2, total=2))

    # ---------------------------------------------------------------------------------------------- backend pynput
    add(_m("PYN01", "pynput", "os nomes PRINTSCREEN/SCROLLLOCK/NUMLOCK do editor não têm tradução", "achado 2.06: teclas do editor que o pynput escreve com sublinhado",
           IS, '    "PRINTSCREEN": "print_screen", "SCROLLLOCK": "scroll_lock", "NUMLOCK": "num_lock",\n', ""))
    add(_m("PYN02", "pynput", "botão de mouse desconhecido vira clique esquerdo", "botão desconhecido é erro, nunca clique esquerdo",
           IS, '    raise ValueError(f"Botão de mouse não suportado pelo backend pynput: {name}")', '    return getattr(Button, "left", None)'))
    add(_m("PYN03", "pynput", "tecla desconhecida vira 'nada' em vez de erro", "nome desconhecido é erro, nunca outra tecla",
           IS, '    raise ValueError(f"Tecla não suportada pelo backend pynput: {name}")', "    return None"))
    add(_m("PYN04", "pynput", "rolagem horizontal do pynput no Windows usa o código da vertical", "rolagem horizontal",
           IS, "mouse_event(0x01000, 0, 0, int(dx) * 120, 0)", "mouse_event(0x0800, 0, 0, int(dx) * 120, 0)"))

    # ---------------------------------------------------------------------------------------------- atalhos globais
    cond = "                if combo <= self._pressed and combo not in self._fired:"
    add(_m("ATL01", "atalhos", "o atalho de teclado dispara de novo a cada auto-repetição da tecla", "um atalho dispara uma vez por apertada",
           IS, cond, "                if combo <= self._pressed:", ocorrencia=1, total=2))
    add(_m("ATL02", "atalhos", "o atalho de botão do mouse dispara de novo enquanto segurado", "um atalho dispara uma vez por apertada",
           IS, cond, "                if combo <= self._pressed:", ocorrencia=2, total=2))
    add(_m("ATL03", "atalhos", "soltar uma tecla não rearma o atalho de teclado", "atalho dispara de novo depois de soltar",
           IS, "            self._fired = {c for c in self._fired if name not in c}", "            self._fired = set(self._fired)"))
    add(_m("ATL04", "atalhos", "soltar um botão do mouse não rearma o atalho", "atalho de botão dispara de novo depois de soltar",
           IS, "            self._fired = {c for c in self._fired if token not in c}", "            self._fired = set(self._fired)"))
    add(_m("ATL05", "atalhos", "apertar UMA tecla da combinação já dispara o atalho", "a combinação só dispara com todas as teclas",
           IS, cond, "                if (combo & self._pressed) and combo not in self._fired:", ocorrencia=1, total=2))
    add(_m("ATL06", "atalhos", "dois atalhos iguais para ações diferentes são aceitos", "conflito de atalho levanta HotkeyConflictError",
           IS, "        if existing is not None and existing[1] is not callback:", "        if False:"))
    add(_m("ATL07", "atalhos", "registrar de novo o MESMO callback passa a ser conflito", "registro repetido do mesmo atalho é idempotente",
           IS, "        if existing is not None and existing[1] is not callback:", "        if existing is not None:"))
    add(_m("ATL08", "atalhos", "atalho de botão lateral troca X1 e X2", "decisão D1: nome cru do sistema",
           IS, '"x1": "MOUSE_X1", "x2": "MOUSE_X2",', '"x1": "MOUSE_X2", "x2": "MOUSE_X1",'))
    add(_m("ATL09", "atalhos", "o apelido X1 aponta para o botão lateral 2", "apelidos de atalho do mouse",
           CORE, '"MOUSE_X1": "MOUSE_X1", "X1": "MOUSE_X1", "LATERAL1": "MOUSE_X1",', '"MOUSE_X1": "MOUSE_X1", "X1": "MOUSE_X2", "LATERAL1": "MOUSE_X1",'))
    add(_m("ATL10", "atalhos", "parar o gerente de atalhos não remove o ouvinte de teclado", "stop() desliga o gerente",
           IS, "            self.monitor.on_key.remove(self._key_cb)", "            pass"))
    add(_m("ATL11", "atalhos", "atalho vazio é aceito", "atalho vazio é erro",
           CORE, L("    if not parts:", '        raise ValueError("Atalho vazio.")'), L("    if False:", '        raise ValueError("Atalho vazio.")')))

    # ---- a suspensão dos atalhos de automação durante a captura de tecla (25.9, T3a: T3-7). Os que parecem de outra peça mas são desta:
    # o gerenciador é quem decide se uma combinação dispara; a ligação (TKL) só liga e desliga a suspensão pelo estado da edição.
    suspender = "        self._suspenso = True\n"
    cont_teclado = L("                    self._fired.add(combo)", "                    if self._retido(combo):", "                        continue")
    cont_teclado_antes = L("                    if self._retido(combo):", "                        continue", "                    self._fired.add(combo)")
    parar_antes = L("                    if self._retido(combo):", "                        continue")
    parar_depois = L("                    if self._retido(combo):", "                        break")
    add(_m("SUS01", "atalhos", "suspender() não suspende nada", "T3-7: suspenso, o atalho de automação não dispara",
           IS, suspender, "        self._suspenso = False\n"))
    add(_m("SUS02", "atalhos", "retomar() não devolve os atalhos (continuam suspensos)", "T3-7: retomar devolve o disparo",
           IS, L("        self._suspenso = False", "        self._retoma_em = self._relogio() + max(0.0, float(graca))"),
           L("        self._suspenso = True", "        self._retoma_em = self._relogio() + max(0.0, float(graca))")))
    add(_m("SUS03", "atalhos", "a graça da retomada é ignorada (a automação parte na tecla que confirmou)", "T3-7: a graça cobre o Qt tratar a tecla antes do monitor",
           IS, "        self._retoma_em = self._relogio() + max(0.0, float(graca))", "        self._retoma_em = self._relogio()"))
    add(_m("SUS04", "atalhos", "a graça da retomada vale a metade do pedido", "T3-7: a graça dura o que foi pedido",
           IS, "        self._retoma_em = self._relogio() + max(0.0, float(graca))", "        self._retoma_em = self._relogio() + max(0.0, float(graca)) / 2"))
    add(_m("SUS05", "atalhos", "a graça da retomada vale o dobro do pedido", "T3-7: a graça dura o que foi pedido",
           IS, "        self._retoma_em = self._relogio() + max(0.0, float(graca))", "        self._retoma_em = self._relogio() + max(0.0, float(graca)) * 2"))
    add(_m("SUS06", "atalhos", "a suspensão da graça só termina um instante depois do combinado (<= no lugar de <)", "T3-7: a graça vai até o instante, exclusive",
           IS, "        return self._suspenso or self._relogio() < self._retoma_em", "        return self._suspenso or self._relogio() <= self._retoma_em"))
    add(_m("SUS07", "atalhos", "`suspenso` ignora a graça", "T3-7: depois de retomar, a graça ainda conta como suspenso",
           IS, "        return self._suspenso or self._relogio() < self._retoma_em", "        return self._suspenso"))
    add(_m("SUS08", "atalhos", "`suspenso` só vale dentro da graça (o ou virou e)", "T3-7: suspender() suspende até o retomar()",
           IS, "        return self._suspenso or self._relogio() < self._retoma_em", "        return self._suspenso and self._relogio() < self._retoma_em"))
    add(_m("SUS09", "atalhos", "o atalho sem a marca também é retido na suspensão", "T3-7: só os de automação calam; os de controle seguem valendo",
           IS, "        return combo in self._suspensiveis and self.suspenso", "        return self.suspenso"))
    add(_m("SUS10", "atalhos", "a tecla que se completa suspensa não conta como disparada (dispara ao retomar, ainda apertada)", "T3-7: nunca parte na tecla da confirmação",
           IS, cont_teclado, cont_teclado_antes, ocorrencia=1, total=2))
    add(_m("SUS11", "atalhos", "o botão do mouse que se completa suspenso não conta como disparado", "T3-7: nunca parte no botão da confirmação",
           IS, cont_teclado, cont_teclado_antes, ocorrencia=2, total=2))
    add(_m("SUS12", "atalhos", "um atalho retido na suspensão impede os outros da mesma apertada de teclado", "T3-7: o que está suspenso não atrapalha o resto",
           IS, parar_antes, parar_depois, ocorrencia=1, total=2))
    add(_m("SUS13", "atalhos", "um atalho retido na suspensão impede os outros do mesmo botão do mouse", "T3-7: o que está suspenso não atrapalha o resto",
           IS, parar_antes, parar_depois, ocorrencia=2, total=2))
    add(_m("SUS14", "atalhos", "registrar com a marca não marca o atalho como suspensível", "T3-7: o atalho de automação marcado cala na captura",
           IS, L("        if suspensivel:", "            self._suspensiveis.add(combo)"), L("        if suspensivel:", "            pass")))
    add(_m("SUS15", "atalhos", "registrar de novo sem a marca não tira a marca de antes", "T3-7: a marca acompanha o último registro",
           IS, L("        else:", "            self._suspensiveis.discard(combo)"), L("        else:", "            pass")))
    add(_m("SUS16", "atalhos", "limpar os atalhos acaba com a suspensão em curso", "T3-7: refazer os atalhos no meio da captura não a solta",
           IS, L("        self._suspensiveis.clear()", "        self._pressed.clear()"),
           L("        self._suspensiveis.clear()", "        self._suspenso = False", "        self._pressed.clear()")))
    add(_m("SUS17", "atalhos", "parar o gerenciador acaba com a suspensão em curso", "T3-7: parar e suspender são coisas separadas",
           IS, L("        self._fired.clear()", "", "    # ---- Callback (roda na thread do listener do pynput) ----------------"),
           L("        self._fired.clear()", "        self._suspenso = False", "", "    # ---- Callback (roda na thread do listener do pynput) ----------------")))
    add(_m("SUS18", "atalhos", "retomar() sem argumento deixa uma graça de 0,25 s", "T3-7: sem graça, a retomada vale na hora",
           IS, "    def retomar(self, graca: float = 0.0) -> None:", "    def retomar(self, graca: float = 0.25) -> None:"))
    add(_m("SUS19", "atalhos", "o relógio padrão da graça é o de parede e não o monotônico", "T3-7: o relógio da graça não anda para trás com o relógio do Windows",
           IS, "relogio: Callable[[], float] = time.monotonic) -> None:", "relogio: Callable[[], float] = time.time) -> None:"))
    add(_m("SUS20", "atalhos", "o plano não marca os atalhos de mapa como suspensíveis (as automações disparam durante a captura)", "T3-7: só as automações calam",
           ATV, "suspensivel=registro.e_mapa", "suspensivel=False"))
    add(_m("SUS21", "atalhos", "o plano marca todos os atalhos como suspensíveis (a parada de emergência cala na captura)", "T3-7: pausar, continuar e emergência seguem valendo",
           ATV, "suspensivel=registro.e_mapa", "suspensivel=True"))
    add(_m("SUS22", "atalhos", "o gerenciador já nasce suspenso", "T3-7: sem suspender(), tudo dispara como sempre",
           IS, L("        self._suspenso = False", "        self._retoma_em = 0.0"), L("        self._suspenso = True", "        self._retoma_em = 0.0")))

    # ---------------------------------------------------------------------------------------------- ativação por mapa (25.8)
    # A lógica (ativacao.py) e o controlador (ativacao_ui.py) rodam no modo LÓGICA; a faixa e a lista, que são widgets, no dublê.
    # As ligações com a janela principal (main_window.py) não têm teste de comportamento fora do Qt de verdade: quem as protege
    # aqui é tests/static/test_ligacao_ativacao.py.
    add(_m("ATV01", "ativacao", "os atalhos de controle deixam de ter prioridade: um mapa pode engolir a parada de emergência",
           "ATV-01: os atalhos de controle entram no plano antes dos mapas", ATV,
           L("    for chave in ORDEM_CONTROLE:",
             "        _ocupar(plano, controles.get(chave), ROTULOS_CONTROLE[chave], ACAO_DO_CONTROLE[chave], False)",
             "    for nome in sorted(mapas, key=ordem_dos_nomes):",
             "        if estados.get(nome) in (ESTADO_SESSAO, ESTADO_SEMPRE):",
             '            _ocupar(plano, mapas[nome], nome, f"map:{nome}", True)'),
           L("    for nome in sorted(mapas, key=ordem_dos_nomes):",
             "        if estados.get(nome) in (ESTADO_SESSAO, ESTADO_SEMPRE):",
             '            _ocupar(plano, mapas[nome], nome, f"map:{nome}", True)',
             "    for chave in ORDEM_CONTROLE:",
             "        _ocupar(plano, controles.get(chave), ROTULOS_CONTROLE[chave], ACAO_DO_CONTROLE[chave], False)")))
    add(_m("ATV02", "ativacao", "a parada de emergência deixa de vir primeiro entre os atalhos de controle",
           "a ordem de prioridade dos atalhos de controle", ATV,
           'ORDEM_CONTROLE = ("emergency", "pause", "resume", "record_toggle", "record_cancel")',
           'ORDEM_CONTROLE = ("pause", "resume", "record_toggle", "record_cancel", "emergency")'))
    add(_m("ATV03", "ativacao", "um mapa desativado ocupa a tecla e causa conflito", "só mapas ativos ocupam teclas", ATV,
           "        if estados.get(nome) in (ESTADO_SESSAO, ESTADO_SEMPRE):", "        if True:"))
    add(_m("ATV04", "ativacao", "a ordem dos mapas vira a alfabética comum (maiúsculas antes das minúsculas)",
           "a ordem dos nomes é a do banco (COLLATE NOCASE): decide quem fica com a tecla repetida de dados antigos", ATV,
           "    return nome.translate(_MINUSCULAS_ASCII), nome", "    return nome, nome"))
    add(_m("ATV05", "ativacao", "a ordem dos mapas passa a igualar também as letras acentuadas (o SQLite só iguala A-Z)",
           "a ordem dos nomes é a do banco, não a do Python", ATV,
           "    return nome.translate(_MINUSCULAS_ASCII), nome", "    return nome.casefold(), nome"))
    add(_m("ATV06", "ativacao", "quem chega depois rouba a tecla de quem já a usa (se o nome dele vem antes na ordem)",
           "HK-01: quem já usa a tecla nunca a perde para quem chega depois", ATV,
           L("        outros = {n: t for n, t in mapas.items() if n != nome}",
             "        dono = montar_plano(outros, self.estados(outros), controles).dono(tecla)"),
           L("        todos = dict(mapas)",
             "        todos[nome] = tecla",
             "        dono = montar_plano(todos, {**self.estados(todos), nome: ESTADO_SESSAO}, controles).dono(tecla)",
             "        if dono is not None and dono.nome == nome:",
             "            dono = None")))
    add(_m("ATV07", "ativacao", "a migração da primeira abertura deixa os mapas existentes desativados",
           "MAP-04: os mapas que já existiam continuam respondendo à tecla", ATV,
           "                self._prefs.setdefault(nome, ESTADO_SEMPRE)", "                self._prefs.setdefault(nome, ESTADO_DESATIVADO)"))
    add(_m("ATV08", "ativacao", "a migração nunca é dada como feita: todo mapa novo seria tratado como antigo",
           "MAP-02: o mapa criado depois da migração nasce só nesta sessão", ATV,
           "            self._migrado = True", "            self._migrado = False"))
    add(_m("ATV09", "ativacao", "o mapa novo é gravado como 'sempre ativo' em vez de desativado",
           "MAP-02: o mapa novo só vale na sessão (o que se grava é desativado)", ATV,
           L("            self._prefs[nome] = ESTADO_DESATIVADO",
             "            conflito = self.verificar_tecla(nome, mapas[nome], mapas, controles)"),
           L("            self._prefs[nome] = ESTADO_SEMPRE",
             "            conflito = self.verificar_tecla(nome, mapas[nome], mapas, controles)")))
    add(_m("ATV10", "ativacao", "o mapa novo com a tecla ocupada nasce ativo do mesmo jeito",
           "HK-01: mapa novo com tecla ocupada nasce desativado", ATV,
           L("            if conflito is None:", "                self._sessao.add(nome)"),
           L("            if True:", "                self._sessao.add(nome)")))
    add(_m("ATV11", "ativacao", "o mapa novo que nasce desativado por conflito não avisa o motivo",
           "HK-01: o motivo de o mapa ter nascido desativado é dito", ATV,
           '                avisos.append(f"{conflito.mensagem} Por isso “{nome}” começou desativada.")', "                pass"))
    add(_m("ATV12", "ativacao", "o estado 'só nesta sessão' vaza para o banco de configurações",
           "só 'sempre' e 'desativado' são gravados", ATV,
           L("            self._prefs[nome] = ESTADO_DESATIVADO", "            self._sessao.add(nome)"),
           L("            self._prefs[nome] = ESTADO_SESSAO", "            self._sessao.add(nome)")))
    add(_m("ATV13", "ativacao", "passar de 'sempre' para 'só nesta sessão' não avisa que na próxima abertura fica desativada",
           "MAP-01: o aviso da mudança de 'sempre' para 'sessão'", ATV,
           "                aviso = AVISO_DE_SEMPRE_PARA_SESSAO", '                aviso = ""'))
    add(_m("ATV14", "ativacao", "ativar um mapa sobre uma tecla ocupada é aceito",
           "HK-01: a ativação sobre tecla ocupada é recusada", ATV,
           L("            if conflito is not None:", "                return Resultado(False, recusa_de_ativacao(conflito))"),
           L("            if False:", "                return Resultado(False, recusa_de_ativacao(conflito))")))
    add(_m("ATV15", "ativacao", "a mensagem de conflito não diz qual automação ativa usa a tecla",
           "HK-01: a mensagem nomeia quem está com a tecla", ATV,
           '        return f"A tecla “{tecla}” de “{perdedor}” já é usada pela automação ativa “{vencedor}”."',
           '        return f"A tecla “{tecla}” de “{perdedor}” já é usada por outra automação."'))
    add(_m("ATV16", "ativacao", "um estado desconhecido gravado no banco passa a ser aceito como preferência",
           "ATV-04: o leitor ignora o que não é 'sempre' nem 'desativado'", ATV,
           "if isinstance(nome, str) and nome and valor in PREFERENCIAS:", "if isinstance(nome, str) and nome and valor in ESTADOS:"))
    add(_m("ATV17", "ativacao", "dados de ativação corrompidos derrubam a abertura",
           "ATV-04: o programa abre mesmo com a ativação ilegível", ATV,
           "        if isinstance(dados, Mapping):", "        if True:"))
    add(_m("ATV18", "ativacao", "sincronizar apaga a preferência de um mapa que não veio na lista (não carregou)",
           "a preferência só some quando o mapa é excluído, não quando ele falha ao carregar", ATV,
           "        for nome in sorted((n for n in mapas if n not in self._prefs), key=ordem_dos_nomes):",
           L("        self._prefs = {n: v for n, v in self._prefs.items() if n in mapas}",
             "        for nome in sorted((n for n in mapas if n not in self._prefs), key=ordem_dos_nomes):")))
    add(_m("ATV19", "ativacao", "excluir um mapa não apaga a preferência dele", "ATV-03: a preferência some com o mapa", ATV,
           L("        self._prefs.pop(nome, None)", "        self._sessao.discard(nome)", "        return havia"),
           L("        self._sessao.discard(nome)", "        return havia")))
    add(_m("ATV20", "ativacao", "a mesma combinação escrita em outra ordem (CTRL+F6 / F6+CTRL) deixa de contar como a mesma tecla",
           "o conflito compara combinações, não o texto", ATV,
           "        combinacao = parse_combo(texto)", L("        parse_combo(texto)", "        combinacao = texto.upper()")))
    add(_m("ATV21", "ativacao", "refazer os atalhos não limpa os antigos: o de um mapa desativado continua valendo",
           "MAP-03: o mapa desativado não responde à tecla", ATV,
           L("    gerente.clear()", "    erros: list[str] = []"), "    erros: list[str] = []"))
    add(_m("ATV22", "ativacao", "uma tecla inválida levanta erro ao montar o plano em vez de ser apontada",
           "uma tecla que não existe não derruba a janela", ATV,
           L("    except ValueError:", "        plano.invalidos.append(Invalido(nome, texto, e_mapa, _mensagem_de_invalido(nome, texto, e_mapa)))"),
           L("    except KeyError:", "        plano.invalidos.append(Invalido(nome, texto, e_mapa, _mensagem_de_invalido(nome, texto, e_mapa)))")))
    add(_m("ATV23", "ativacao", "o mapa que perdeu a tecla para outro é descrito como se a tecla funcionasse",
           "HK-01: a situação do conflito aparece na tela", ATV,
           L("        conflito = plano.conflito_do_mapa(nome)", "        if conflito is not None:"),
           L("        conflito = plano.conflito_do_mapa(nome)", "        if False:")))
    add(_m("ATV24", "ativacao", "o dono de uma tecla é procurado pelo texto, não pela combinação",
           "a conferência de conflito aceita a tecla escrita de qualquer jeito equivalente", ATV,
           "        return self._donos.get(parse_combo(tecla.strip()))", "        return self._donos.get(tecla)"))

    # controlador (ativacao_ui.py)
    add(_m("ATV25", "ativacao", "o disparo de um mapa desativado que já estava na fila ainda o executa",
           "MAP-03: a guarda de `_on_hotkey_triggered` ignora mapa desativado", ATU,
           '        return self._estado().esta_ativo(acao[len("map:"):])', "        return True"))
    add(_m("ATV26", "ativacao", "registrar os atalhos não alinha antes o estado dos mapas (o mapa novo ficaria sem tecla)",
           "MAP-02: `registrar` é autossuficiente", ATU,
           L("        self.sincronizar()", "        plano = self.plano()"), "        plano = self.plano()"))
    add(_m("ATV27", "ativacao", "o mesmo conflito é avisado a cada registro de atalhos",
           "HK-01: cada conflito é avisado uma vez", ATU,
           "        novos = [mensagem for mensagem in atuais if mensagem not in self._avisados]", "        novos = list(atuais)"))
    add(_m("ATV28", "ativacao", "um conflito que sumiu e voltou não é avisado de novo",
           "HK-01: o aviso volta se o conflito reaparece", ATU,
           "        self._avisados = set(atuais)", "        self._avisados |= set(atuais)"))
    add(_m("ATV29", "ativacao", "mudar o estado de uma automação não refaz os atalhos globais",
           "MAP-03: a tecla do mapa desativado deixa de valer na hora", ATU,
           L("        self._gravar()", "        self.janela._register_all_hotkeys()"), "        self._gravar()"))
    add(_m("ATV30", "ativacao", "mudar o estado de uma automação não grava a preferência no banco",
           "MAP-01: o estado escolhido vale na próxima abertura", ATU,
           L("        self._gravar()", "        self.janela._register_all_hotkeys()"), "        self.janela._register_all_hotkeys()"))
    add(_m("ATV31", "ativacao", "mudar o estado não atualiza o rótulo e a faixa do editor",
           "o editor mostra o estado verdadeiro", ATU,
           "        self.janela._refresh_map_config_labels()", "        pass"))
    add(_m("ATV32", "ativacao", "o aviso de 'sempre' para 'só nesta sessão' não vai para a barra de status",
           "MAP-01: o aviso aparece", ATU,
           L("        if resultado.mensagem:", "            self.janela.status_bar.showMessage(resultado.mensagem, 8000)"),
           L("        if False:", "            self.janela.status_bar.showMessage(resultado.mensagem, 8000)")))
    add(_m("ATV33", "ativacao", "uma tecla que não existe é aceita ao mudar a tecla da automação",
           "HK-01: a tecla inválida é recusada", ATU,
           L("        if not tecla_valida(tecla):", "            return recusa_de_tecla_invalida(tecla, nome, atual)"),
           L("        if False:", "            return recusa_de_tecla_invalida(tecla, nome, atual)")))
    add(_m("ATV34", "ativacao", "mudar a tecla de uma automação desativada para uma tecla ocupada passa a ser recusado",
           "um mapa desativado não conflita: o conflito é conferido ao ativar", ATU,
           "        if logica.esta_ativo(nome):", "        if True:"))
    add(_m("ATV35", "ativacao", "mudar a tecla de uma automação ativa para uma tecla ocupada é aceito",
           "HK-01: a mudança de tecla para uma tecla ocupada é recusada", ATU,
           L("            if conflito is not None:", "                return recusa_de_tecla(conflito, atual)"),
           L("            if False:", "                return recusa_de_tecla(conflito, atual)")))
    add(_m("ATV36", "ativacao", "o controlador continua com as configurações antigas depois que a pasta de dados muda",
           "o estado é o do banco da pasta de dados atual", ATU,
           "        if self._logica is None or ajustes is not self._ajustes:", "        if self._logica is None:"))
    add(_m("ATV37", "ativacao", "excluir uma automação não apaga a preferência dela no banco",
           "ATV-03: a preferência é apagada junto", ATU,
           L("        if self._estado().esquecer(nome):", "            self._gravar()"),
           L("        if self._estado().esquecer(nome):", "            pass")))
    add(_m("ATV38", "ativacao", "a migração da primeira abertura não é gravada",
           "MAP-04: os mapas de antes ficam 'sempre ativos' também na abertura seguinte", ATU,
           L("        if resultado.mudou:", "            self._gravar()"), L("        if False:", "            self._gravar()")))
    add(_m("ATV39", "ativacao", "o aviso de que um mapa novo nasceu desativado por conflito não é mostrado",
           "HK-01: o usuário é avisado", ATU, "        if resultado.avisos:", "        if False:"))
    add(_m("ATV40", "ativacao", "o rótulo da tecla no editor deixa de dizer que a automação está desativada",
           "o editor mostra que a tecla não inicia a automação", ATU, '            aviso = " (desativada)"', '            aviso = ""'))
    add(_m("ATV41", "ativacao", "o rótulo da tecla no editor deixa de dizer que a tecla está em conflito",
           "o editor mostra que a tecla perdeu o conflito", ATU, '            aviso = " (em conflito)"', '            aviso = ""'))

    # a lista e a faixa (widgets: rodam no dublê)
    add(_m("ATV42", "ativacao", "a lista de automações não recebe o estado de cada item",
           "contrato com a frente visual: papel de dados 257", ATU,
           "            item.setData(PAPEL_ESTADO, descricao.estado)", "            pass", modo=INTERFACE))
    add(_m("ATV43", "ativacao", "a lista de automações não recebe o texto do conflito de cada item",
           "contrato com a frente visual: papel de dados 258", ATU,
           '            item.setData(PAPEL_CONFLITO, descricao.conflito.mensagem if descricao.conflito is not None else "")',
           "            pass", modo=INTERFACE))
    add(_m("ATV44", "ativacao", "a dica de cada item da lista perde a frase de abrir a automação",
           "a dica diz o que o clique faz e a situação da ativação", ATU,
           L("        if dica is not None:", "            self._dica = dica"), L("        if False:", "            self._dica = dica"), modo=INTERFACE))
    add(_m("ATV45", "ativacao", "mostrar a automação na faixa passa a contar como uma escolha do usuário",
           "só o usuário muda o estado: mostrar não mexe em nada", ATU,
           "        self._ajustando = True", "        self._ajustando = False", modo=INTERFACE))
    add(_m("ATV46", "ativacao", "depois de uma escolha recusada a faixa continua mostrando a escolha, não o estado verdadeiro",
           "ATV-05: a faixa nunca mente sobre o estado", ATU,
           "        self.mostrar(self._nome)", "        pass", modo=INTERFACE))
    add(_m("ATV47", "ativacao", "a faixa é encaixada ACIMA da âncora em vez de logo abaixo",
           "a faixa fica logo abaixo da instrução do editor", ATU,
           "            layout.insertWidget(posicao + 1 if posicao >= 0 else layout.count(), painel)",
           "            layout.insertWidget(posicao if posicao >= 0 else layout.count(), painel)", modo=INTERFACE))
    add(_m("ATV48", "ativacao", "uma falha ao encaixar a faixa deixa de ser contida e derruba a abertura da janela",
           "a faixa é um acréscimo: nunca impede o programa de abrir", ATU,
           "        except Exception as exc:  # noqa: BLE001", "        except ZeroDivisionError as exc:  # noqa: BLE001", modo=INTERFACE))

    # ligações com a janela principal e com o banco (protegidas por tests/static/test_ligacao_ativacao.py e pelos testes de persistência)
    add(_m("ATV49", "ativacao", "a janela deixa de consultar a ativação ao receber o atalho de um mapa",
           "MAP-03: a guarda está ligada", JAN, "            if not self.ativacao.acao_permitida(action_id):", "            if False:"))
    add(_m("ATV50", "ativacao", "refazer os atalhos volta a registrar tudo sem passar pela ativação",
           "MAP-03 e ATV-01: quem decide o que é registrado é a ativação", JAN, "        self.ativacao.registrar()", "        pass"))
    add(_m("ATV51", "ativacao", "a lista de automações deixa de receber o estado e a dica",
           "contrato com a frente visual: a lista é decorada a cada recarga", JAN,
           "        self.ativacao.decorar_lista('Abrir esta automação para editar, visualizar a timeline ou executar.')", "        pass"))
    add(_m("ATV52", "ativacao", "recarregar a lista não alinha a ativação: mapa novo ficaria sem estado",
           "MAP-02: a ativação é sincronizada a cada recarga", JAN, "        self.ativacao.sincronizar()", "        pass"))
    add(_m("ATV53", "ativacao", "excluir a automação não esquece a preferência dela",
           "ATV-03: a janela avisa o controlador da exclusão", JAN, "            self.ativacao.esquecer(self._current_map.name)", "            pass"))
    add(_m("ATV54", "ativacao", "a configuração da automação grava a tecla direto no mapa, sem passar pela validação",
           "HK-01: a janela entrega a tecla ao controlador (`mudar_tecla`), que valida", JAN,
           "        self.ativacao.mudar_tecla(m, new_hotkey)", "        m.hotkey = new_hotkey"))
    add(_m("ATV55", "ativacao", "a tecla recusada é gravada no mapa do mesmo jeito",
           "HK-01: a tecla anterior permanece quando a nova é recusada", ATU,
           L("        if motivo:", '            self._mostrar("Tecla não alterada", motivo)', "            return False"),
           L("        if motivo:", '            self._mostrar("Tecla não alterada", motivo)')))
    add(_m("ATV61", "ativacao", "a tecla recusada não é avisada: a pessoa não sabe por que nada mudou",
           "HK-01: o motivo da recusa é mostrado", ATU,
           '            self._mostrar("Tecla não alterada", motivo)', "            pass"))
    add(_m("ATV62", "ativacao", "a tecla aceita não é gravada no mapa",
           "HK-01: a tecla livre é aplicada", ATU, "        mapa.hotkey = tecla", "        pass"))
    add(_m("ATV56", "ativacao", "a janela não monta a faixa de ativação no editor",
           "ATV-05: o seletor de estado existe no editor", JAN, "        self.ativacao.montar_painel(self.map_instruction)", "        pass"))
    add(_m("ATV57", "ativacao", "o rótulo da tecla no editor volta a não mostrar a situação da ativação",
           "o editor mostra que a tecla está desativada ou em conflito", JAN,
           "        self.hotkey_label.setText(self.ativacao.rotulo_da_tecla(m))",
           "        self.hotkey_label.setText(f\"Tecla para iniciar/parar: {m.hotkey or '—'}\")"))
    add(_m("ATV58", "ativacao", "a faixa não é atualizada quando a automação aberta muda",
           "ATV-05: a faixa acompanha a automação aberta", JAN, "        self.ativacao.atualizar_painel()", "        pass"))
    add(_m("ATV59", "ativacao", "gravar a preferência de ativação não chega ao arquivo de configurações",
           "ATV-03: a preferência de ativação persiste", PRJ,
           "        self._data['map_activation'] = copy.deepcopy(values); self.save()",
           "        self._data['map_activation'] = copy.deepcopy(values)"))
    add(_m("ATV60", "ativacao", "ler a preferência de ativação devolve o dicionário interno, não uma cópia",
           "quem altera o resultado não altera a configuração", PRJ,
           "        return copy.deepcopy(saved) if isinstance(saved, dict) else {}", "        return saved if isinstance(saved, dict) else {}"))


    # ---------------------------------------------------------------------------------------------- teclas de automação (25.9, T1)
    # As regras (atalhos_reservados.py) e os nomes de tecla do monitor. Cada regra tem o defeito que a desliga; os testes são
    # tests/unit/test_atalhos_reservados.py e tests/engine/test_monitor.py.
    RES = "automationstudio/atalhos_reservados.py"
    add(_m("TEC01", "teclas", "o catálogo de atalhos do Windows e dos navegadores deixa de ser consultado",
           "TEC-11: Ctrl+T, Alt+F4 e os demais atalhos conhecidos são recusados com o que fazem", RES,
           "    motivo = _CATALOGO_POR_COMBO.get(frozenset(principais | efetivos))", "    motivo = None"))
    add(_m("TEC02", "teclas", "o catálogo recusa tudo o que CONTÉM um atalho conhecido (Ctrl+Shift+Alt+T seria recusada por conter Ctrl+T)",
           "TEC-11: o catálogo compara combinações inteiras, e as três teclas modificadoras continuam livres", RES,
           "    motivo = _CATALOGO_POR_COMBO.get(frozenset(principais | efetivos))",
           "    motivo = next((m for c, m in _CATALOGO_POR_COMBO.items() if c <= frozenset(principais | efetivos)), None)"))
    add(_m("TEC03", "teclas", "qualquer combinação com a tecla Windows passa a ser aceita",
           "TEC-11: a tecla Windows é recusada (o Windows usa para os atalhos dele)", RES,
           '    if "WIN" in efetivos:', "    if False:"))
    add(_m("TEC04", "teclas", "o AltGr deixa de valer como Ctrl+Alt (Ctrl+Alt+Delete escrita com AltGr passaria)",
           "TEC-11: o AltGr que o monitor informa é Ctrl+Alt para as regras", RES,
           '    efetivos = (modificadores - {"ALTGR"}) | ({"CTRL", "ALT"} if "ALTGR" in modificadores else set())',
           "    efetivos = set(modificadores)"))
    add(_m("TEC05", "teclas", "só teclas modificadoras (Ctrl+Shift) passam a ser aceitas",
           "TEC-11: uma combinação sem tecla é recusada", RES, "    if not principais:", "    if False:"))
    add(_m("TEC06", "teclas", "letra, número, Espaço e Enter sozinhos passam a ser aceitos como tecla de automação",
           "TEC-11: tecla de digitar ou navegar, sozinha, é recusada", RES,
           '        if "digitar" in classes.values():', "        if False:"))
    add(_m("TEC07", "teclas", "F1 a F12 sem modificador passam a ser aceitas",
           "TEC-11: F1 a F12 têm função própria nos programas e são recusadas sozinhas", RES,
           '        if "f_baixa" in classes.values():', "        if False:"))
    add(_m("TEC08", "teclas", "F13 a F24 deixam de ser teclas livres",
           "TEC-11: F13 a F24 são as teclas seguras para uma automação", RES,
           '    if "f_alta" in classes.values():', "    if False:"))
    add(_m("TEC09", "teclas", "os botões esquerdo, direito e do meio do mouse passam a ser aceitos sozinhos",
           "TEC-11: o botão principal do mouse é recusado (a automação começaria a cada clique, até nos dela)", RES,
           '        if "mouse" in classes.values():', "        if False:"))
    add(_m("TEC10", "teclas", "Ctrl ou Alt com uma só tecla (Ctrl+Q) passam a ser aceitos",
           "TEC-11: um modificador só quase sempre colide com um atalho do programa", RES,
           "        if len(efetivos) == 1:  # só Ctrl ou só Alt (só Shift já foi decidido acima)", "        if False:"))
    add(_m("TEC11", "teclas", "Ctrl+Alt com letra ou número (o AltGr do ABNT2) passa a valer só com aviso",
           "TEC-11: Ctrl+Alt+letra digita caracteres em vários teclados e é recusada", RES,
           '            if efetivos == {"CTRL", "ALT"} and any(_digita_caractere(t) for t in teclas):', "            if False:"))
    add(_m("TEC12", "teclas", "Ctrl+Shift+Alt com uma tecla passa a ser só um aviso",
           "TEC-11: três modificadores são a combinação livre (padrão: Ctrl+Shift+Alt+1)", RES,
           L('        return Avaliacao(NIVEL_LIVRE, "livre")', "    # Só botões laterais do mouse."),
           L('        return Avaliacao(NIVEL_AVISO, "dois_modificadores", "x")', "    # Só botões laterais do mouse.")))
    add(_m("TEC13", "teclas", "o botão lateral do mouse sozinho deixa de ter aviso",
           "TEC-11: o lateral sozinho vale, mas com o aviso de que os navegadores o usam como Voltar e Avançar", RES,
           "    if not efetivos:", "    if False:"))
    add(_m("TEC14", "teclas", "um símbolo ou um nome que o monitor não produz (\"=\", CRTL) passa a ser aceito",
           "TEC-11 e achado A1: tecla que nunca dispara é recusada", RES, "    if desconhecidas:", "    if False:"))
    add(_m("TEC15", "teclas", "texto que não é uma combinação (\"+\") faz a avaliação levantar erro em vez de recusar",
           "TEC-11: avaliar nunca levanta", RES,
           L("    except ValueError:", '        return _recusa("invalida", "não é uma combinação de teclas", usadas)'),
           L("    except KeyError:", '        return _recusa("invalida", "não é uma combinação de teclas", usadas)')))
    add(_m("TEC16", "teclas", "Print Screen, Menu, Caps Lock e Num Lock sozinhos passam a ser aceitos",
           "TEC-11: teclas com efeito próprio no sistema são recusadas sozinhas", RES,
           "            if nivel == NIVEL_RECUSADA:", "            if False:"))
    add(_m("TEC17", "teclas", "Pause e Scroll Lock sozinhos passam a valer sem aviso",
           "TEC-11: valem, com o aviso de que alguns programas e jogos os usam", RES,
           '            return Avaliacao(NIVEL_AVISO, "isolada", _ISOLADAS[token][1])', '            return Avaliacao(NIVEL_LIVRE, "isolada")'))
    add(_m("TEC18", "teclas", "a sugestão pula o Ctrl+Shift+Alt+1 e começa no 2",
           "TEC-12: a primeira automação usa Ctrl+Shift+Alt+1", RES,
           '    ["CTRL+SHIFT+ALT+" + t for t in "1234567890"]', '    ["CTRL+SHIFT+ALT+" + t for t in "234567890"]'))
    add(_m("TEC19", "teclas", "a sugestão ignora as teclas em uso e oferece sempre a mesma",
           "TEC-12: a sugestão é a primeira combinação livre", RES,
           "        if not any(usada <= combo or combo <= usada for usada in em_uso):", "        if True:"))
    add(_m("TEC20", "teclas", "a sugestão só pula a combinação IGUAL à em uso, não as que a contêm ou estão contidas",
           "achado A5: o gerente de atalhos dispara por subconjunto, e a sugestão não pode colidir assim", RES,
           "        if not any(usada <= combo or combo <= usada for usada in em_uso):",
           "        if not any(usada == combo for usada in em_uso):"))
    add(_m("TEC21", "teclas", "a série da sugestão perde as letras (acaba na 22ª em vez de na 48ª)",
           "TEC-12: a série tem 48 combinações (1 a 9 e 0, F1 a F12, A a Z) antes de acabar", RES,
           L('    + [f"CTRL+SHIFT+ALT+F{n}" for n in range(1, 13)]', '    + ["CTRL+SHIFT+ALT+" + t for t in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"])'),
           L('    + [f"CTRL+SHIFT+ALT+F{n}" for n in range(1, 13)])', "")))
    add(_m("TEC22", "teclas", "a recusa não traz a sugestão da próxima combinação livre",
           "TEC-12: toda recusa vem com uma sugestão", RES,
           "    return Avaliacao(NIVEL_RECUSADA, regra, motivo, sugerir(usadas))", '    return Avaliacao(NIVEL_RECUSADA, regra, motivo, "")'))
    add(_m("TEC23", "teclas", "o símbolo que o monitor não entrega é explicado como erro de escrita",
           "TEC-11: o motivo diz que símbolos e pontuação ainda não funcionam, não que a pessoa escreveu errado", RES,
           "    if len(token) == 1 and not token.isalnum():", "    if False:"))
    add(_m("TEC24", "teclas", "uma tecla que chega sem caractere útil (Ctrl+A, Shift+1) deixa de ser reconhecida pelo código virtual",
           "TEC-10: o gravador registra a tecla física quando o caractere é de controle ou símbolo", CORE,
           '    return _name_from_vk(getattr(key, "vk", None))', '    return ""'))
    add(_m("TEC25", "teclas", "o monitor deixa de dar nome a F13 a F24",
           "TEC-10: as teclas F13 a F24 são gravadas e usadas como atalho", CORE,
           '**{f"f{i}": f"F{i}" for i in range(1, 25)},', '**{f"f{i}": f"F{i}" for i in range(1, 13)},'))
    add(_m("TEC26", "teclas", "o nome pelo código virtual é deslocado em um (F1 vira F0)",
           "TEC-10: o código virtual 0x70 é F1", CORE, '        return f"F{vk - 0x6F}"', '        return f"F{vk - 0x70}"'))
    add(_m("TEC27", "teclas", "o código virtual de F13 a F24 deixa de ser reconhecido",
           "TEC-10: F13 a F24 chegam só com o código virtual no Windows", CORE,
           "    if 0x70 <= vk <= 0x87:", "    if 0x70 <= vk <= 0x7B:"))
    add(_m("TEC28", "teclas", "o código virtual do número 0 deixa de ser reconhecido",
           "TEC-10: 0x30 a 0x39 são os números de 0 a 9", CORE,
           "    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:", "    if 0x31 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:"))
    add(_m("TEC29", "teclas", "um código virtual que não é número inteiro derruba o monitor em vez de ser ignorado",
           "TEC-10: o que o monitor não entende é ignorado, nunca levanta", CORE,
           "    if isinstance(vk, bool) or not isinstance(vk, int):", "    if False:"))

    # ---- a espera entre comandos no modelo (25.9, T2): AutomationMap.gap_before, min_gap_before e set_gap_before.
    # O teste é tests/unit/test_espera_entre_comandos.py (os três mapas reais, linha por linha).
    add(_m("ESP01", "espera", "a espera do primeiro comando deixa de ser o início dele (passa a ser sempre 0)",
           "T2: a espera do primeiro comando é o próprio início (Flins combo começa em 0,7014 s)", CORE,
           L("        if index == 0:", "            return max(0.0, float(cmd.start))"), L("        if index == 0:", "            return 0.0")))
    add(_m("ESP02", "espera", "o atraso do comando anterior sai do fim programado (a espera passa a contar só a duração)",
           "T2: a espera é a mesma lacuna que reflow_timeline preserva (fim programado = duração + atraso)", CORE,
           "        return float(cmd.start) - (float(previous.start) + float(previous.computed_delay_after))",
           "        return float(cmd.start) - (float(previous.start) + float(previous.duration))"))
    add(_m("ESP03", "espera", "a espera sai com o sinal trocado (a sobreposição viraria espera positiva)",
           "T2: a espera tem sinal: negativa é sobreposição (444 das 933 esperas do Flins combo)", CORE,
           "        return float(cmd.start) - (float(previous.start) + float(previous.computed_delay_after))",
           "        return (float(previous.start) + float(previous.computed_delay_after)) - float(cmd.start)"))
    add(_m("ESP04", "espera", "o piso da espera só olha o próprio comando, não os seguintes que começam antes dele",
           "T2: puxar a espera não pode jogar um seguinte para antes do instante 0", CORE,
           "        earliest = min(float(c.start) for c in self.commands[index:])", "        earliest = float(self.commands[index].start)"))
    add(_m("ESP05", "espera", "o piso da espera passa a olhar também os comandos ANTERIORES (que não andam)",
           "T2: só o comando e os seguintes andam; o piso vem deles", CORE,
           "        earliest = min(float(c.start) for c in self.commands[index:])", "        earliest = min(float(c.start) for c in self.commands)"))
    add(_m("ESP06", "espera", "o piso da espera deixa de existir (é sempre a espera de hoje: não dá para puxar)",
           "T2: a espera pode ir até onde o comando chega ao instante 0", CORE,
           "        return current - max(0.0, earliest)", "        return current"))
    add(_m("ESP07", "espera", "num mapa com início negativo o piso passa a EXIGIR subir a espera",
           "T2: o piso nunca fica acima da espera de hoje", CORE,
           "        return current - max(0.0, earliest)", "        return current - earliest"))
    add(_m("ESP08", "espera", "a mudança de espera abaixo do piso passa a ser aceita (o início seria cortado em silêncio no 0)",
           "T2: valor abaixo do piso é recusado e nada muda", CORE,
           "        if number < minimum - _TIME_EPSILON:", "        if False:"))
    add(_m("ESP09", "espera", "o próprio piso passa a ser recusado (a comparação deixa de ser inclusiva)",
           "T2: no piso exato o comando começa em 0 e vale", CORE,
           "        if number < minimum - _TIME_EPSILON:", "        if number <= minimum:"))
    add(_m("ESP10", "espera", "NaN e infinito passam a ser aceitos como espera",
           "T2: espera inválida é recusada sem mudar nada", CORE,
           "        if not math.isfinite(number):", "        if False:"))
    add(_m("ESP11", "espera", "mudar a espera move só o comando, não os seguintes",
           "T2: o comando e todos os seguintes andam juntos", CORE,
           L("        gaps[id(self.commands[index])] = number", "        self._retime(self.commands, gaps)"),
           "        self.commands[index].start = max(0.0, float(self.commands[index].start) + number - self.gap_before(index))"))
    add(_m("ESP12", "espera", "a nova espera vai para o comando ANTERIOR ao pedido",
           "T2: a espera mudada é a do comando pedido", CORE,
           "        gaps[id(self.commands[index])] = number", "        gaps[id(self.commands[max(0, index - 1)])] = number"))
    add(_m("ESP13", "espera", "um índice negativo passa a ser aceito (o Python o contaria de trás para frente)",
           "T2: índice fora do mapa é IndexError, inclusive o negativo", CORE,
           "        if not 0 <= index < len(self.commands):", "        if not -len(self.commands) <= index < len(self.commands):"))

    # ---- a edição pelo teclado (25.9, T2): automationstudio/teclado_edicao.py. Os testes são tests/unit/test_teclado_edicao.py
    # (o controlador, a ficha da linha, a dica) e tests/unit/test_teclado_curva.py (a seta segurada).
    TKE = "automationstudio/teclado_edicao.py"
    # a curva
    add(_m("TKE01", "teclado", "o toque (um passo) passa a valer o dobro", "T2/D5: um toque muda 0,01 s", TKE,
           "PASSO_TOQUE = 0.01", "PASSO_TOQUE = 0.02"))
    add(_m("TKE02", "teclado", "a seta vira rampa já no primeiro instante (o limite do toque cai para 0)",
           "T2/D5: até 0,3 s apertada a seta é só um toque", TKE, "LIMITE_TOQUE = 0.3", "LIMITE_TOQUE = 0.0"))
    add(_m("TKE03", "teclado", "os 3 primeiros segundos passam a ser mais rápidos (velocidade inicial dobrada)",
           "T2/D5: 0,1 s de valor por segundo de seta nos 3 primeiros segundos", TKE, "VELOCIDADE_INICIAL = 0.1", "VELOCIDADE_INICIAL = 0.2"))
    add(_m("TKE04", "teclado", "a fase lenta cai de 3 para 1 segundo", "T2/D5: os 3 primeiros segundos são lentos", TKE,
           "SEGUNDOS_LENTOS = 3.0", "SEGUNDOS_LENTOS = 1.0"))
    add(_m("TKE05", "teclado", "a velocidade passa a dobrar a cada segundo (e não a cada 2)", "T2/D5: dobra a cada 2 s", TKE,
           "DOBRA_A_CADA = 2.0", "DOBRA_A_CADA = 1.0"))
    add(_m("TKE06", "teclado", "o teto da velocidade passa de 60 para 600 s por segundo", "T2/D5: o teto é 1 minuto por segundo", TKE,
           "VELOCIDADE_MAXIMA = 60.0", "VELOCIDADE_MAXIMA = 600.0"))
    add(_m("TKE07", "teclado", "o valor passa a ser arredondado ao centésimo e não ao milissegundo", "T2/D5: resolução de 1 ms", TKE,
           "_CASAS = 3", "_CASAS = 2"))
    add(_m("TKE08", "teclado", "a rampa esquece a fase lenta: a distância depois dos 3 s não soma os 0,3 s já andados",
           "T2/D5: a curva é a integral da velocidade, com a fase lenta incluída", TKE,
           "    return VELOCIDADE_INICIAL * SEGUNDOS_LENTOS + VELOCIDADE_INICIAL / _K * (", "    return VELOCIDADE_INICIAL / _K * ("))
    add(_m("TKE09", "teclado", "a fase de dobrar usa o fator errado (multiplica em vez de dividir por k)",
           "T2/D5: a integral da exponencial", TKE, "VELOCIDADE_INICIAL / _K * (", "VELOCIDADE_INICIAL * _K * ("))
    add(_m("TKE10", "teclado", "a mudança acumulada deixa de contar o toque de 0,01 s", "T2/D5: o toque aplicado ao apertar já conta", TKE,
           "    return PASSO_TOQUE + _distancia(t) - _distancia(LIMITE_TOQUE)", "    return _distancia(t) - _distancia(LIMITE_TOQUE)"))
    add(_m("TKE11", "teclado", "depois do teto a distância deixa de crescer em linha reta (some o termo 60 s por s)",
           "T2/D5: no teto a velocidade fica em 60 s por segundo", TKE,
           "        return _distancia(_SEGUNDOS_DO_TETO) + VELOCIDADE_MAXIMA * (t - _SEGUNDOS_DO_TETO)", "        return _distancia(_SEGUNDOS_DO_TETO)"))
    add(_m("TKE12", "teclado", "a velocidade deixa de parar no teto (continua dobrando)", "T2/D5: teto de velocidade", TKE,
           L("    if t >= _SEGUNDOS_DO_TETO:", "        return VELOCIDADE_MAXIMA"), L("    if False:", "        return VELOCIDADE_MAXIMA")))
    add(_m("TKE13", "teclado", "o valor deixa de ser arredondado", "T2/D5: o valor é em milissegundos", TKE,
           "min(maximo, max(minimo, round(bruto, _CASAS)))", "min(maximo, max(minimo, bruto))"))
    add(_m("TKE14", "teclado", "o valor pode ficar abaixo do mínimo", "T2: o valor nunca passa do mínimo", TKE,
           "min(maximo, max(minimo, round(bruto, _CASAS)))", "min(maximo, round(bruto, _CASAS))"))
    add(_m("TKE15", "teclado", "o valor pode passar do teto de uma hora", "T2: o valor nunca passa do teto", TKE,
           "min(maximo, max(minimo, round(bruto, _CASAS)))", "max(minimo, round(bruto, _CASAS))"))
    add(_m("TKE16", "teclado", "a seta esquerda aumenta e a direita diminui", "T2: ← diminui, → aumenta", TKE,
           "(1 if sentido >= 0 else -1)", "(-1 if sentido >= 0 else 1)"))
    add(_m("TKE17", "teclado", "os segundos aparecem com ponto decimal em vez de vírgula", "T2: o texto do valor é em português", TKE,
           '.replace(".", ",") + " s"', '.replace(",", ".") + " s"'))
    add(_m("TKE18", "teclado", "os segundos aparecem com os zeros sobrando (0,500 s)", "T2: o texto do valor, sem zeros sobrando", TKE,
           '    texto = f"{valor:.{_CASAS}f}".rstrip("0").rstrip(".")', '    texto = f"{valor:.{_CASAS}f}".rstrip(".")'))
    add(_m("TKE19", "teclado", "um valor inteiro aparece com o ponto sobrando (1000, s)", "T2: o texto do valor, sem ponto sobrando", TKE,
           '    texto = f"{valor:.{_CASAS}f}".rstrip("0").rstrip(".")', '    texto = f"{valor:.{_CASAS}f}".rstrip("0")'))
    add(_m("TKE20", "teclado", "um valor que arredonda para zero negativo aparece como -0 s", "T2: o texto do valor nunca mostra -0", TKE,
           '    if texto in ("", "-0"):', '    if texto in ("",):'))
    # o Enter duplo
    add(_m("TKE21", "teclado", "a janela do Enter duplo cai para zero", "T2-3/D1: dois Enter em até 0,4 s abrem o tempo", TKE,
           "JANELA_ENTER_DUPLO = 0.4", "JANELA_ENTER_DUPLO = 0.0"))
    add(_m("TKE22", "teclado", "a janela do Enter duplo vira 4 segundos", "T2-3: depois de 0,4 s o Enter é do conteúdo", TKE,
           "JANELA_ENTER_DUPLO = 0.4", "JANELA_ENTER_DUPLO = 4.0"))
    add(_m("TKE23", "teclado", "no limite exato de 0,4 s o Enter deixa de ser duplo", "T2-3: o limite da janela é inclusivo", TKE,
           "        return not self._novo and not self._outra and agora <= self._t_enter + JANELA_ENTER_DUPLO",
           "        return not self._novo and not self._outra and agora < self._t_enter + JANELA_ENTER_DUPLO"))
    add(_m("TKE24", "teclado", "o Enter depois de outra tecla ainda conta como duplo", "T2-3: sem outra tecla no meio",
           TKE, "        return not self._novo and not self._outra and agora <= self._t_enter + JANELA_ENTER_DUPLO",
           "        return not self._novo and agora <= self._t_enter + JANELA_ENTER_DUPLO"))
    add(_m("TKE25", "teclado", "o instante do primeiro Enter não é guardado (a janela fica sempre no zero)",
           "T2-3: a janela conta a partir do Enter que abriu ESTA edição", TKE,
           "        self._estado, self._linha, self._t_enter, self._novo = estado, linha, agora, novo",
           "        self._estado, self._linha, self._t_enter, self._novo = estado, linha, 0.0, novo"))
    add(_m("TKE26", "teclado", "uma edição nova herda o 'houve outra tecla' da anterior", "T2: cada edição começa limpa", TKE,
           "        self._outra = False     # houve outra tecla", "        pass                    # houve outra tecla"))
    add(_m("TKE27", "teclado", "uma edição nova herda a proposta da anterior", "T2: cada edição começa limpa", TKE,
           '        self._proposta = ""\n        self._botao = ""', "        self._botao = \"\""))
    # navegando
    add(_m("TKE28", "teclado", "sem comando na linha o Enter quebra (a navegação não confere a linha)", "T2: sem comando, a tecla volta para a janela", TKE,
           "        if linha is None or tecla.ctrl or tecla.alt:", "        if tecla.ctrl or tecla.alt:"))
    add(_m("TKE29", "teclado", "Ctrl+Enter, Ctrl+F2 e Ctrl+' passam a ser atalhos da edição", "T2/TEC-08: Ctrl e Alt são dos atalhos da janela", TKE,
           "        if linha is None or tecla.ctrl or tecla.alt:", "        if linha is None:"))
    add(_m("TKE30", "teclado", "o Shift+Enter deixa de abrir a barra lateral (vira Enter comum)", "T2: Shift+Enter abre os detalhes", TKE,
           "            if tecla.shift:\n                return Resposta(True, (AbrirBarraLateral(linha.indice),))",
           "            if False:\n                return Resposta(True, (AbrirBarraLateral(linha.indice),))"))
    add(_m("TKE31", "teclado", "o Shift+F2 também edita a célula", "T2: só o F2 sem modificador", TKE,
           '        if nome == "F2" and not tecla.shift:', '        if nome == "F2":'))
    add(_m("TKE32", "teclado", "o apóstrofo passa a ser reconhecido pelo nome da tecla e não pelo caractere digitado",
           "T2-1/D3: o apóstrofo vale pelo caractere, em qualquer layout", TKE,
           '        if tecla.texto == "\'":\n            return self._abrir_espera(linha)', '        if tecla.nome == "\'":\n            return self._abrir_espera(linha)'))
    add(_m("TKE33", "teclado", "o Enter numa linha de tecla não marca a linha", "T2-2: o Enter marca a linha que está sendo editada", TKE,
           "(Marcar(i), IniciarCaptura(i, linha.alvo), Dica(", "(IniciarCaptura(i, linha.alvo), Dica("))
    add(_m("TKE34", "teclado", "um botão com nome desconhecido deixa a edição num botão que não existe",
           "T2-2: botão que o modelo não conhece começa no esquerdo", TKE,
           "            self._botao = atual if atual in MOUSE_BUTTON_NAMES else MOUSE_BUTTON_NAMES[0]", "            self._botao = atual"))
    add(_m("TKE35", "teclado", "o Enter em mover, rolar e esperar volta para a janela em vez de apontar a barra lateral",
           "T2-2: sem conteúdo simples, o Enter explica e manda para a barra lateral", TKE,
           "        return Resposta(True, (Dica(DICA_SEM_CONTEUDO),))", "        return _NADA"))
    # captura
    add(_m("TKE36", "teclado", "o Shift+Esc deixa de gravar a tecla Esc (qualquer Esc cancela)", "T2: Esc cancela; Shift+Esc grava a tecla Esc", TKE,
           L("        linha = self._linha", '        if nome == "ESC" and simples:', "            return self._cancelar()",
             '        if nome == "ENTER" and simples and self._enter_duplo(agora):'),
           L("        linha = self._linha", '        if nome == "ESC":', "            return self._cancelar()",
             '        if nome == "ENTER" and simples and self._enter_duplo(agora):')))
    add(_m("TKE37", "teclado", "a tecla confirma na primeira vez (sem proposta)", "T2/D6: a MESMA tecla de novo confirma", TKE,
           "        if nome == self._proposta:", "        if True:"))
    add(_m("TKE38", "teclado", "qualquer segunda tecla confirma a proposta", "T2/D6: só a mesma tecla confirma", TKE,
           "        if nome == self._proposta:", "        if self._proposta:"))
    add(_m("TKE39", "teclado", "a proposta não toca o bip", "T2/D6: o bit de confirmação", TKE,
           "(ProporTecla(nome), Bip(), Dica(", "(ProporTecla(nome), Dica("))
    add(_m("TKE40", "teclado", "confirmar a tecla que o comando já tem grava mesmo assim", "T2-6: sem mudança, nada é gravado", TKE,
           "            return self._aplicar_alvo(nome, igual=nome == linha.alvo.upper())", "            return self._aplicar_alvo(nome, igual=False)"))
    add(_m("TKE41", "teclado", "a tecla sem nome vira proposta", "T2: tecla sem nome no Studio não é capturada", TKE,
           L("        if not nome:", "            return Resposta(True, (Dica(DICA_TECLA_DESCONHECIDA),))"),
           L("        if False:", "            return Resposta(True, (Dica(DICA_TECLA_DESCONHECIDA),))")))
    # tempo apertado (o Enter duplo)
    add(_m("TKE42", "teclado", "o Enter duplo abre o tempo mesmo onde ele não vale (texto, só aperta, só solta)",
           "T2-4: o tempo só é editável em tecla e botão de apertar e soltar", TKE,
           "        if not linha.tempo_editavel:", "        if False:"))
    add(_m("TKE43", "teclado", "o tempo apertado pode ir a zero (o piso cai de 0,01 para 0)", "T2-4: o modelo recusa duração 0 em tecla e botão", TKE,
           "self._entrar_ajuste(Estado.TEMPO, linha.tempo, TEMPO_MINIMO, max(TETO, linha.tempo))",
           "self._entrar_ajuste(Estado.TEMPO, linha.tempo, 0.0, max(TETO, linha.tempo))"))
    add(_m("TKE44", "teclado", "o tempo apertado não passa do valor de hoje (o teto some)", "T2: o valor sobe até uma hora", TKE,
           "self._entrar_ajuste(Estado.TEMPO, linha.tempo, TEMPO_MINIMO, max(TETO, linha.tempo))",
           "self._entrar_ajuste(Estado.TEMPO, linha.tempo, TEMPO_MINIMO, linha.tempo)"))
    # texto
    add(_m("TKE45", "teclado", "o texto vazio passa a ser aplicado", "T2: o texto não pode ficar vazio (o modelo recusa)", TKE,
           '            if atual == "":', "            if False:"))
    add(_m("TKE46", "teclado", "o texto igual ao de hoje é gravado mesmo assim", "T2-6: sem mudança, nada é gravado", TKE,
           "            efeitos = (Desmarcar(),) if atual == linha.texto else (AplicarTexto(linha.indice, atual), Desmarcar())",
           "            efeitos = (AplicarTexto(linha.indice, atual), Desmarcar())"))
    add(_m("TKE47", "teclado", "sem o texto do editor, o Enter confirma o texto de hoje", "T2: texto desconhecido não é confirmação", TKE,
           '            atual = "" if texto is None else texto', "            atual = linha.texto if texto is None else texto"))
    add(_m("TKE48", "teclado", "no texto, as teclas que se digitam são consumidas e o editor não as recebe", "T2/TEC-08: não atrapalhar quem digita", TKE,
           "        self._outra = True  # o que se digita é do editor; mas depois dele o próximo Enter confirma, não é \"duplo\"\n        return _NADA",
           "        self._outra = True  # o que se digita é do editor; mas depois dele o próximo Enter confirma, não é \"duplo\"\n        return Resposta(True, ())"))
    add(_m("TKE49", "teclado", "digitar no texto não conta como 'outra tecla' (o Enter logo depois vira duplo)", "T2-3: sem outra tecla no meio", TKE,
           "        self._outra = True  # o que se digita é do editor; mas depois dele o próximo Enter confirma, não é \"duplo\"\n        return _NADA",
           "        return _NADA"))
    # aplicativo
    add(_m("TKE50", "teclado", "com o seletor de programa aberto as teclas são consumidas", "T2: o seletor é modal, as teclas são dele", TKE,
           "        if self._estado == Estado.APLICATIVO:\n            return _NADA", "        if self._estado == Estado.APLICATIVO:\n            return Resposta(True, ())"))
    add(_m("TKE51", "teclado", "um programa vazio escolhido no seletor é aplicado", "T2: sem programa escolhido, a edição é cancelada", TKE,
           "        if valor is None or not normalized_app_target(valor):", "        if valor is None:"))
    add(_m("TKE52", "teclado", "a resposta atrasada do seletor é aplicada mesmo fora do estado", "T2: só vale a resposta do seletor que está aberto", TKE,
           L("        if self._estado != Estado.APLICATIVO:", "            return _NADA", "        if valor is None"),
           L("        if False:", "            return _NADA", "        if valor is None")))
    # botão
    add(_m("TKE53", "teclado", "os botões do mouse dão a volta (em vez de parar nas pontas)", "T2-2: ← → param nas pontas da lista", TKE,
           "MOUSE_BUTTON_NAMES[max(0, min(len(MOUSE_BUTTON_NAMES) - 1, posicao))]", "MOUSE_BUTTON_NAMES[posicao % len(MOUSE_BUTTON_NAMES)]"))
    add(_m("TKE54", "teclado", "→ volta para o botão anterior e ← avança", "T2-2: → avança, ← volta", TKE,
           '(1 if nome == "RIGHT" else -1)', '(-1 if nome == "RIGHT" else 1)'))
    add(_m("TKE55", "teclado", "confirmar o mesmo botão (escrito Left no mapa) grava mesmo assim", "T2-6: a comparação do botão é sem maiúsculas", TKE,
           "igual=self._botao == linha.alvo.lower())", "igual=self._botao == linha.alvo)"))
    # ajuste com as setas
    add(_m("TKE56", "teclado", "dentro de um ajuste Ctrl e Alt também são engolidos", "T2/TEC-08: Ctrl e Alt seguem para os atalhos da janela", TKE,
           "        return _NADA if (tecla.ctrl or tecla.alt) else Resposta(True, ())", "        return Resposta(True, ())"))
    add(_m("TKE57", "teclado", "dentro de um ajuste nada é engolido (a tabela mudaria a linha atual a cada letra ou seta)", "T2-9: o ajuste engole o resto", TKE,
           "        return _NADA if (tecla.ctrl or tecla.alt) else Resposta(True, ())", "        return _NADA"))
    add(_m("TKE58", "teclado", "a repetição do sistema da mesma seta reinicia a contagem", "T2-7: a rampa usa o relógio, não a repetição de tecla", TKE,
           "        if nome == self._seta:\n            return Resposta(True, ())", "        if False:\n            return Resposta(True, ())"))
    add(_m("TKE59", "teclado", "trocar de seta perde o que a primeira já andou", "T2-8: a outra seta troca a direção e soma o já andado", TKE,
           "        self._atualizar(agora)  # trocar de direção com a outra apertada: antes, o que a primeira já andou", "        pass"))
    add(_m("TKE60", "teclado", "o toque não é aplicado na hora de apertar", "T2-7: o toque (0,01 s) vale ao apertar", TKE,
           "        self._valor = valor_apos(self._base, -1 if nome == \"LEFT\" else 1, 0.0, self._minimo, self._maximo)  # o toque, na hora de apertar",
           "        pass  # o toque, na hora de apertar"))
    add(_m("TKE61", "teclado", "o tempo da seta é contado desde o relógio zero e não desde o aperto", "T2-7: a rampa conta a partir do aperto", TKE,
           "max(0.0, agora - self._t_seta)", "max(0.0, agora)"))
    add(_m("TKE62", "teclado", "a rampa troca os sentidos (a esquerda aumenta depois do toque)", "T2: ← diminui, → aumenta", TKE,
           '        sentido = -1 if self._seta == "LEFT" else 1', '        sentido = 1 if self._seta == "LEFT" else -1'))
    add(_m("TKE63", "teclado", "os tiques deixam de andar o valor", "T2-7: a janela chama tique ~30 vezes por segundo", TKE,
           "        if self._estado in (Estado.TEMPO, Estado.ESPERA) and self._atualizar(agora):", "        if self._estado in (Estado.TEMPO, Estado.ESPERA) and False:"))
    add(_m("TKE64", "teclado", "soltar a seta não leva o valor ao instante da soltura", "T2-7: o valor final é o da curva no instante da soltura", TKE,
           "        mudou = self._atualizar(agora)\n        self._seta = \"\"", "        mudou = False\n        self._seta = \"\""))
    add(_m("TKE65", "teclado", "depois de soltar a seta os tiques continuam andando o valor", "T2: soltar encerra a contagem", TKE,
           "        mudou = self._atualizar(agora)\n        self._seta = \"\"", "        mudou = self._atualizar(agora)"))
    add(_m("TKE66", "teclado", "soltar uma seta que não é a ativa encerra a ativa", "T2-8: só a seta que está contando importa", TKE,
           "        if self._estado not in (Estado.TEMPO, Estado.ESPERA) or nome.upper() != self._seta:", "        if self._estado not in (Estado.TEMPO, Estado.ESPERA):"))
    add(_m("TKE67", "teclado", "o Enter com a seta apertada ignora o que ela andou desde o último tique", "T2: o Enter aceita o valor do instante", TKE,
           "        self._atualizar(agora)  # com a seta ainda apertada, vale o valor do instante do Enter", "        pass"))
    add(_m("TKE68", "teclado", "o Enter sem mudança grava o valor mesmo assim", "T2-6: sem mudança, nada é gravado", TKE,
           "        if self._mudou():\n            aplicar", "        if True:\n            aplicar"))
    add(_m("TKE69", "teclado", "ir e voltar ao valor do início grava um arredondamento", "T2-6: voltar ao valor do início vale como não mudar", TKE,
           "        return self._valor != self._inicial and self._valor != round(self._inicial, _CASAS)", "        return self._valor != self._inicial"))
    add(_m("TKE70", "teclado", "o tempo é gravado como espera e a espera como tempo", "T2: cada ajuste grava no campo certo", TKE,
           "            aplicar = AplicarTempo if self._estado == Estado.TEMPO else AplicarEspera",
           "            aplicar = AplicarEspera if self._estado == Estado.TEMPO else AplicarTempo"))
    add(_m("TKE71", "teclado", "o apóstrofo no tempo já alterado passa para a espera e descarta o que mudou", "T2-1: nunca perder nem gravar sem o Enter", TKE,
           "        if self._seta or self._mudou():\n            return Resposta(True, (Dica(DICA_ACEITE_ANTES),))",
           "        if False:\n            return Resposta(True, (Dica(DICA_ACEITE_ANTES),))"))
    add(_m("TKE72", "teclado", "o apóstrofo com a seta apertada (e valor igual) passa para a espera", "T2-1: com a seta apertada a troca é recusada", TKE,
           "        if self._seta or self._mudou():\n            return Resposta(True, (Dica(DICA_ACEITE_ANTES),))",
           "        if self._mudou():\n            return Resposta(True, (Dica(DICA_ACEITE_ANTES),))"))
    add(_m("TKE73", "teclado", "na espera o apóstrofo recomeça a edição em vez de ser engolido", "T2: o apóstrofo só vale na navegação e no tempo", TKE,
           '        if tecla.texto == "\'" and not (tecla.ctrl or tecla.alt) and self._estado == Estado.TEMPO:',
           '        if tecla.texto == "\'" and not (tecla.ctrl or tecla.alt):'))
    add(_m("TKE74", "teclado", "a espera abre com o tempo apertado no lugar do valor da espera", "T2-5: a espera abre no valor de hoje", TKE,
           "self._entrar_ajuste(Estado.ESPERA, linha.espera, linha.espera_minima, max(TETO, linha.espera))\n        return Resposta(True, (Marcar(",
           "self._entrar_ajuste(Estado.ESPERA, linha.tempo, linha.espera_minima, max(TETO, linha.espera))\n        return Resposta(True, (Marcar("))
    add(_m("TKE75", "teclado", "o piso da espera some (ela pára em 0 e não na sobreposição)", "T2-5: a espera pode ser negativa até o piso do modelo", TKE,
           "self._entrar_ajuste(Estado.ESPERA, linha.espera, linha.espera_minima, max(TETO, linha.espera))\n        return Resposta(True, (Marcar(",
           "self._entrar_ajuste(Estado.ESPERA, linha.espera, 0.0, max(TETO, linha.espera))\n        return Resposta(True, (Marcar("))
    add(_m("TKE76", "teclado", "o texto do valor deixa de avisar que chegou ao mínimo", "T2: a dica mostra os limites", TKE,
           '" (mínimo)" if valor <= self._minimo', '"" if valor <= self._minimo'))
    add(_m("TKE77", "teclado", "o texto do valor deixa de avisar que chegou ao máximo", "T2: a dica mostra os limites", TKE,
           '" (máximo)" if valor >= self._maximo', '"" if valor >= self._maximo'))
    add(_m("TKE78", "teclado", "a espera negativa não diz que o comando começa antes do fim do anterior", "T2-5: a dica explica a sobreposição", TKE,
           '        if valor < 0:\n            return f"Espera antes deste comando: {numero} (começa', '        if False:\n            return f"Espera antes deste comando: {numero} (começa'))
    add(_m("TKE79", "teclado", "descartar não limpa a edição", "T2-6: o foco que sai, a linha ou o mapa que mudam descartam", TKE,
           "        em_edicao = self._estado != Estado.NAVEGANDO\n        self._limpar()", "        em_edicao = self._estado != Estado.NAVEGANDO"))
    add(_m("TKE80", "teclado", "descartar sem nada em edição pede um Cancelar à janela", "T2: descartar navegando não faz nada", TKE,
           "        return Resposta(False, (Cancelar(),) if em_edicao else ())", "        return Resposta(False, (Cancelar(),))"))
    # a ficha da linha e a dica
    add(_m("TKE81", "teclado", "a tecla que só aperta passa a ter tempo apertado editável", "T2-4: só 'apertar e soltar' tem tempo apertado", TKE,
           "    editavel = cmd.type in (InputType.KEY, InputType.MOUSE_BUTTON) and cmd.action == ActionType.PRESS_AND_RELEASE",
           "    editavel = cmd.type in (InputType.KEY, InputType.MOUSE_BUTTON) and cmd.action != ActionType.RELEASE"))
    add(_m("TKE82", "teclado", "o texto passa a ter tempo apertado editável", "T2-4: o tempo do texto é calculado", TKE,
           "    editavel = cmd.type in (InputType.KEY, InputType.MOUSE_BUTTON) and cmd.action == ActionType.PRESS_AND_RELEASE",
           "    editavel = cmd.type in (InputType.KEY, InputType.MOUSE_BUTTON, InputType.TEXT) and cmd.action == ActionType.PRESS_AND_RELEASE"))
    add(_m("TKE83", "teclado", "a ficha traz a espera do comando anterior", "T2: a ficha é do comando da linha", TKE,
           "espera=mapa.gap_before(indice), espera_minima=mapa.min_gap_before(indice))", "espera=mapa.gap_before(max(0, indice - 1)), espera_minima=mapa.min_gap_before(indice))"))
    add(_m("TKE84", "teclado", "a ficha traz o piso no lugar da espera", "T2: a ficha é do comando da linha", TKE,
           "espera=mapa.gap_before(indice), espera_minima=mapa.min_gap_before(indice))", "espera=mapa.min_gap_before(indice), espera_minima=mapa.min_gap_before(indice))"))
    add(_m("TKE85", "teclado", "a dica da captura deixa de ensinar o Shift+Esc", "T2/TEC-09: a dica diz como gravar a tecla Esc", TKE,
           "Aperte a nova tecla  ·  Esc cancela (para gravar a própria Esc, aperte Shift+Esc)", "Aperte a nova tecla  ·  Esc cancela"))
    add(_m("TKE86", "teclado", "a dica do tempo deixa de dizer que o apóstrofo vai para a espera", "T2/TEC-09: toda tecla tratada está na dica", TKE,
           "  ·  ' vai para a espera\"", "\""))
    add(_m("TKE87", "teclado", "a dica da espera deixa de dizer que Esc descarta", "T2/TEC-09: toda tecla tratada está na dica", TKE,
           'Enter aceita  ·  Esc descarta"\n\n\n_ROTULO_DO_BOTAO', 'Enter aceita"\n\n\n_ROTULO_DO_BOTAO'))
    add(_m("TKE88", "teclado", "a tabela de teclas do estado do tempo esquece o apóstrofo", "T2/TEC-09: a tabela é exatamente o que o estado faz", TKE,
           '    Estado.TEMPO: ("LEFT", "RIGHT", "ENTER", "ESC", "\'"),', '    Estado.TEMPO: ("LEFT", "RIGHT", "ENTER", "ESC"),'))
    add(_m("TKE89", "teclado", "a chave de uma tecla põe o Shift antes do Ctrl", "T2: ordem Ctrl, Alt, Shift", TKE,
           '    prefixo = ("CTRL+" if tecla.ctrl else "") + ("ALT+" if tecla.alt else "") + ("SHIFT+" if tecla.shift else "")',
           '    prefixo = ("SHIFT+" if tecla.shift else "") + ("CTRL+" if tecla.ctrl else "") + ("ALT+" if tecla.alt else "")'))
    # o comando novo (25.9, T3b): `abrir_novo` e as dicas do comando novo
    add(_m("TKE90", "teclado", "o Enter duplo vale também para um comando novo", "T3b-8: o Enter duplo fica desligado para o comando novo", TKE,
           "        return not self._novo and not self._outra and agora <= self._t_enter + JANELA_ENTER_DUPLO", "        return not self._outra and agora <= self._t_enter + JANELA_ENTER_DUPLO"))
    add(_m("TKE91", "teclado", "abrir um comando novo no meio de uma edição não é erro", "T3b-4: o comando novo só se abre navegando", TKE,
           L("        if self._estado != Estado.NAVEGANDO:", "            raise ValueError(f\"não se abre"), L("        if False:", "            raise ValueError(f\"não se abre")))
    add(_m("TKE92", "teclado", "abrir_novo aceita um tipo que o teclado não cria", "T3b-10: mover, rolar e esperar ficam na barra lateral", TKE,
           L("        if linha.tipo not in (InputType.KEY, InputType.MOUSE_BUTTON, InputType.TEXT, InputType.APP_OPEN):", "            raise"), L("        if False:", "            raise")))
    add(_m("TKE93", "teclado", "abrir_novo abre como uma edição comum", "T3b-8: a edição do comando novo é a do comando novo", TKE,
           "        return self._abrir_conteudo(agora, linha, novo=True)", "        return self._abrir_conteudo(agora, linha, novo=False)"))
    add(_m("TKE94", "teclado", "a edição não guarda que é a de um comando novo", "T3b-8: a edição guarda que é nova até o fim", TKE,
           "        self._estado, self._linha, self._t_enter, self._novo = estado, linha, agora, novo", "        self._estado, self._linha, self._t_enter, self._novo = estado, linha, agora, False"))
    add(_m("TKE95", "teclado", "a dica do texto novo diz \"Enter confirma\"", "T3b-8: as dicas do comando novo dizem \"cria\" e o que o Esc faz", TKE,
           "Enter cria  ·  Esc cancela e não cria nada\"", "Enter confirma  ·  Esc cancela e não cria nada\""))
    add(_m("TKE96", "teclado", "a dica da proposta de tecla nova diz \"confirmar\" em vez de \"criar o comando\"", "T3b-8: as dicas do comando novo dizem \"cria\" e o que o Esc faz", TKE,
           "de novo para criar o comando, outra tecla", "de novo para confirmar, outra tecla"))
    add(_m("TKE97", "teclado", "a dica da tecla nova não diz que o Esc não cria nada", "T3b-8: as dicas do comando novo dizem \"cria\" e o que o Esc faz", TKE,
           "Aperte a tecla do comando novo  ·  Esc cancela e não cria nada (para", "Aperte a tecla do comando novo  ·  Esc cancela (para"))
    add(_m("TKE98", "teclado", "a dica de um comando novo é a da edição comum", "T3b-8: as dicas do comando novo dizem \"cria\" e o que o Esc faz", TKE,
           L("    if novo:", "        dica = _dica_do_novo(estado, proposta)"), L("    if False:", "        dica = _dica_do_novo(estado, proposta)")))
    add(_m("TKE99", "teclado", "a dica da proposta de tecla de um comando novo é a da edição comum", "T3b-8: as dicas do comando novo dizem \"cria\" e o que o Esc faz", TKE,
           "Dica(dica_do_estado(Estado.TECLA, linha, proposta=nome, novo=self._novo))", "Dica(dica_do_estado(Estado.TECLA, linha, proposta=nome))"))
    add(_m("TKE100", "teclado", "o fim de uma edição não esquece que ela era a de um comando novo", "T3b-8: a edição seguinte, de um comando comum, tem Enter duplo e as dicas comuns", TKE,
           "        self._novo = False      # a edição é a de um comando novo", "        pass      # a edição é a de um comando novo"))
    add(_m("TKE101", "teclado", "a dica do texto de um comando novo é a da edição comum", "T3b-8: as dicas do comando novo dizem \"cria\" e o que o Esc faz", TKE,
           "Dica(dica_do_estado(Estado.TEXTO, linha, novo=novo))", "Dica(dica_do_estado(Estado.TEXTO, linha))"))
    add(_m("TKE102", "teclado", "a dica do aplicativo de um comando novo é a da edição comum", "T3b-8: as dicas do comando novo dizem \"cria\" e o que o Esc faz", TKE,
           "Dica(dica_do_estado(Estado.APLICATIVO, linha, novo=novo))", "Dica(dica_do_estado(Estado.APLICATIVO, linha))"))
    add(_m("TKE103", "teclado", "a dica do botão de um comando novo é a da edição comum", "T3b-8: as dicas do comando novo dizem \"cria\" e o que o Esc faz", TKE,
           "Dica(dica_do_estado(Estado.BOTAO, linha, novo=novo))", "Dica(dica_do_estado(Estado.BOTAO, linha))"))
    add(_m("TKE104", "teclado", "a dica da captura de um comando novo é a da edição comum", "T3b-8: as dicas do comando novo dizem \"cria\" e o que o Esc faz", TKE,
           "Dica(dica_do_estado(Estado.TECLA, linha, novo=novo))", "Dica(dica_do_estado(Estado.TECLA, linha))"))
    add(_m("TKE105", "teclado", "a dica do botão novo não diz que o Esc não cria nada", "T3b-8: as dicas do comando novo dizem \"cria\" e o que o Esc faz", TKE,
           "        return \"← → trocam o botão  ·  Enter cria o comando  ·  Esc cancela e não cria nada\"", "        return \"← → trocam o botão  ·  Enter cria o comando  ·  Esc cancela\""))
    add(_m("TKE106", "teclado", "a dica do aplicativo novo não diz que o Esc não cria nada", "T3b-8: as dicas do comando novo dizem \"cria\" e o que o Esc faz", TKE,
           "        return \"Escolha o programa na janela que abriu  ·  Esc cancela e não cria nada\"", "        return \"Escolha o programa na janela que abriu  ·  Esc cancela\""))
    add(_m("TKE107", "teclado", "a dica do texto novo não diz que o Esc não cria nada", "T3b-8: as dicas do comando novo dizem \"cria\" e o que o Esc faz", TKE,
           "        return \"Digite o texto do comando novo  ·  Enter cria  ·  Esc cancela e não cria nada\"", "        return \"Digite o texto do comando novo  ·  Enter cria  ·  Esc cancela\""))
    add(_m("TKE108", "teclado", "o controlador nunca diz que a edição é a de um comando novo", "T3b-4: a ligação sabe se a edição é a de um comando novo", TKE,
           L("    def novo(self) -> bool:", "        \"\"\"A edição em andamento é a de um comando NOVO, aberta por `abrir_novo`? Fora de uma edição é False.\"\"\"", "        return self._novo"), L("    def novo(self) -> bool:", "        \"\"\"A edição em andamento é a de um comando NOVO, aberta por `abrir_novo`? Fora de uma edição é False.\"\"\"", "        return False")))
    add(_m("TKE109", "teclado", "a dica da navegação não ensina o Insert", "T3b-1: a dica da navegação ensina o Insert", TKE,
           "Enter edita este comando  ·  Insert cria um comando  ·  ' edita", "Enter edita este comando  ·  ' edita"))

    # ---- a ligação da edição pelo teclado com a janela (25.9, T3a): teclado_ligacao.py (o que a janela conta e o que se faz com os efeitos), teclado_aplicar.py
    # (o que se grava no mapa) e teclado_teclas.py (de evento do Qt para a tecla do Studio). Os testes são tests/unit/test_teclado_ligacao.py,
    # test_teclado_aplicar.py, test_teclado_teclas.py e test_teclado_varredura.py. teclado_ui.py (a única peça com Qt) quase NÃO tem defeitos aqui: este
    # verificador roda com o dublê de widgets, que não a exercita; quem a cobre são os testes de janela com o Qt real (tests/gui/test_teclado_janela.py
    # e, no comando novo, tests/gui/test_teclado_inserir_janela.py e test_teclado_inserir_ponta_a_ponta.py). A exceção é a emenda A8 (família TKU, no
    # fim do bloco da camada 7): o registro das remoções adiadas, o `cancelar_o_novo` e o filtro das combinações são lógica que se prova com a janela de
    # mentira de tests/unit/test_teclado_ui_a8.py.
    # O comando novo (25.9, T3b) continua as famílias do arquivo: TKL54 em diante (a ligação do Insert), TKA37 em diante (a fábrica e o provisório) e
    # TKE90 em diante (`abrir_novo` e as dicas), mais as duas famílias novas: TKN (o seletor de tipo, teclado_novo.py, com tests/unit/test_teclado_novo.py)
    # e TKI (a regra de onde o comando novo entra, command_editor.py, com tests/unit/test_indice_de_insercao.py). Cinco defeitos da T3a mudaram de
    # âncora com o código novo (TKL10, TKL17, TKL33, TKL51 e TKL53).
    TKL = "automationstudio/teclado_ligacao.py"
    TKA = "automationstudio/teclado_aplicar.py"
    TKT = "automationstudio/teclado_teclas.py"
    TKN = "automationstudio/teclado_novo.py"
    TKU = "automationstudio/teclado_ui.py"
    # T4a (25.9): a família TKF, as guias das Configurações pelo teclado (teclado_foco.py, a regra pura, com tests/unit/test_teclado_foco.py), e a TFU, a parte
    # com Qt (teclado_foco_ui.py: a parada de Tab, o foco que acompanha a guia, a ordem dos campos, o Enter nos botões, o foco ao abrir e ao fechar as barras).
    # A TFU roda sem o Qt de verdade: tests/unit/test_teclado_foco_ui_regras.py chama cada peça como função solta, com widgets de mentira, e confere o que ela
    # pede ao Qt (política de foco, ordem do Tab, rolagem, quem recebe o foco e com que razão). O que só o Qt de verdade mostra (a corrente de foco real, o anel de
    # foco, a rolagem de fato) continua nos testes de janela (tests/gui/test_teclado_foco_janela.py, no Actions) e não tem defeito plantado. A TFJ é a ligação
    # dessas peças em main_window.py e command_editor.py, protegida pelo teste estático tests/static/test_ligacao_foco.py.
    TKF = "automationstudio/teclado_foco.py"
    TFU = "automationstudio/teclado_foco_ui.py"
    # T4b (25.9): a família TAT, a lista de atalhos do F1, a dica "texto (tecla)", a regra do F1 e o som de confirmação (atalhos_do_teclado.py, a regra pura,
    # com tests/unit/test_atalhos_do_teclado.py).
    ATD = "automationstudio/atalhos_do_teclado.py"
    # a ligação: que teclas ela consome
    add(_m("TKL01", "teclado", "Ctrl e Alt chegam ao controlador (a ligação não os devolve à janela)", "T3-8: Ctrl+Z desfaz mesmo no meio de uma edição", TKL,
           L("        if tecla.ctrl or tecla.alt:", "            return False", "        identidade"), "        identidade"))
    add(_m("TKL02", "teclado", "só o Ctrl volta à janela (o Alt chega ao controlador)", "T3-8: Ctrl e Alt voltam inteiros", TKL,
           "        if tecla.ctrl or tecla.alt:", "        if tecla.ctrl:"))
    add(_m("TKL03", "teclado", "a repetição do sistema chega ao controlador", "T3-3: a tecla segurada nunca chega ao controlador", TKL,
           L("        if repeticao:", "            return identidade in self._seguradas", ""), ""))
    add(_m("TKL04", "teclado", "toda repetição é consumida (segurar ↓ deixa de rolar a tabela)", "T3-3: a repetição segue o aperto que a originou", TKL,
           "            return identidade in self._seguradas", "            return True"))
    add(_m("TKL05", "teclado", "nenhuma repetição é consumida (a tecla que confirmou vira busca por letra)", "T3-3: a repetição segue o aperto que a originou", TKL,
           "            return identidade in self._seguradas", "            return False"))
    add(_m("TKL06", "teclado", "um aperto consumido não é lembrado", "T3-3: a repetição de uma tecla consumida é consumida", TKL,
           L("        if consumida:", "            self._seguradas.add(identidade)"), L("        if consumida:", "            pass")))
    add(_m("TKL07", "teclado", "soltar a tecla não encerra o consumo da repetição", "T3-3: a soltura encerra o consumo", TKL,
           "        self._seguradas.discard(nome.upper())\n", ""))
    add(_m("TKL08", "teclado", "um aperto que segue para o Qt não apaga o consumo do aperto anterior", "T3-3: quem decide é o último aperto da tecla", TKL,
           L("        else:", "            self._seguradas.discard(identidade)"), L("        else:", "            pass")))
    add(_m("TKL09", "teclado", "a ligação nunca consome nada (devolve sempre falso)", "a tecla da edição é retida pela janela", TKL,
           L("            self._seguradas.discard(identidade)", "        return consumida"), L("            self._seguradas.discard(identidade)", "        return False")))
    add(_m("TKL10", "teclado", "navegando, qualquer tecla consulta a janela (a digitação comum passa a custar uma consulta e pode ser consumida)",
           "T3-4: só as quatro teclas da navegação consultam a porta", TKL,
           L("            if chave not in _NAVEGACAO:", "                return False  # a digitação comum não custa uma consulta à janela"),
           L("            if False:", "                return False")))
    add(_m("TKL11", "teclado", "sem linha selecionada a tecla da navegação é consumida", "T3-4: sem linha selecionada segue o caminho antigo", TKL,
           L("            if selecionadas == 0:", "                return False"), L("            if selecionadas == 0:", "                return True")))
    add(_m("TKL12", "teclado", "com várias linhas selecionadas a tecla segue para a tabela", "T3-4: com duas ou mais, a tecla é consumida com uma dica", TKL,
           "SEGUNDOS_DA_MENSAGEM)\n                return True", "SEGUNDOS_DA_MENSAGEM)\n                return False"))
    add(_m("TKL13", "teclado", "a dica das várias linhas conta uma a menos", "T3-4: a dica diz quantos estão selecionados", TKL,
           "(há {selecionadas} selecionados)", "(há {selecionadas - 1} selecionados)"))
    add(_m("TKL14", "teclado", "duas linhas selecionadas passam por uma", "T3-4: duas ou mais linhas não se editam", TKL,
           "            if selecionadas > 1:", "            if selecionadas > 2:"))
    add(_m("TKL15", "teclado", "no texto, qualquer tecla lê o texto do editor", "T3-1: só o Enter consulta o texto do editor", TKL,
           '        elif estado == Estado.TEXTO and tecla.nome.upper() == "ENTER":', "        elif estado == Estado.TEXTO:"))
    add(_m("TKL16", "teclado", "o Enter do texto entrega um texto vazio ao controlador", "T3-1: o Enter confirma o texto digitado", TKL,
           "            texto = self._porta.texto_do_editor()  # só o Enter confirma: as outras teclas são do editor",
           '            texto = ""  # só o Enter confirma: as outras teclas são do editor'))
    # a ligação: o que faz com os efeitos
    add(_m("TKL17", "teclado", "descartar uma edição não sobe a geração (o resto dos efeitos dela ainda roda)", "T3-13: uma edição descartada no meio não abre editor", TKL,
           L("        if resposta.efeitos:", "            self._geracao += 1  # havia uma edição: se este descarte veio no meio dos efeitos de outra chamada, o resto deles já não vale"),
           L("        if resposta.efeitos:", "            pass  # havia uma edição: se este descarte veio no meio dos efeitos de outra chamada, o resto deles já não vale")))
    add(_m("TKL18", "teclado", "os efeitos ignoram a geração (rodam mesmo depois do descarte)", "T3-13: uma edição descartada no meio não abre editor", TKL,
           "            if self._geracao != geracao:", "            if False:"))
    add(_m("TKL19", "teclado", "um efeito sem tratamento é pulado em silêncio", "T3-13: efeito desconhecido é erro, nunca silêncio", TKL,
           '            raise TypeError(f"efeito sem tratamento: {type(efeito).__name__}")', "            continue"))
    add(_m("TKL20", "teclado", "entrar na captura não suspende os atalhos de automação", "T3-7: na captura os atalhos de automação calam", TKL,
           "        if (antes == Estado.TECLA) != (agora == Estado.TECLA):", "        if False:"))
    add(_m("TKL21", "teclado", "sair da captura não retoma os atalhos de automação", "T3-7: toda saída da captura retoma os atalhos", TKL,
           "self._porta.suspender_atalhos(agora == Estado.TECLA)", "self._porta.suspender_atalhos(True)"))
    add(_m("TKL22", "teclado", "o relógio de 30 Hz nunca liga (a seta segurada não anda)", "T3-3: o relógio roda em tempo e espera", TKL,
           "        if (antes in _AJUSTES) != (agora in _AJUSTES):", "        if False:"))
    add(_m("TKL23", "teclado", "o relógio de 30 Hz nunca desliga", "T3-3: o relógio só roda em tempo e espera", TKL,
           "self._porta.ligar_relogio(agora in _AJUSTES)", "self._porta.ligar_relogio(True)"))
    add(_m("TKL24", "teclado", "o relógio também roda na captura de tecla", "T3-3: o relógio só roda em tempo e espera", TKL,
           "_AJUSTES = frozenset({Estado.TEMPO, Estado.ESPERA})", "_AJUSTES = frozenset({Estado.TEMPO, Estado.ESPERA, Estado.TECLA})"))
    add(_m("TKL25", "teclado", "o último estado acertado só é guardado depois de chamar a porta (uma porta que falha repete o pedido na limpeza)",
           "T3-13: uma porta que falha não faz o mesmo pedido de novo", TKL,
           funcao=lambda t: _estado_guardado_depois_da_porta(t)))
    # a ligação: os erros (T3-13)
    add(_m("TKL26", "teclado", "um erro na edição não é registrado no log de execução", "T3-13: todo erro vai para o log", TKL,
           '        _append_runtime_log(f"TECLADO_EDICAO erro={type(erro).__name__}: {erro} estado={self._estado.value}")\n', ""))
    add(_m("TKL27", "teclado", "um erro não descarta a edição em curso", "T3-13: depois de um erro a tabela fica livre", TKL,
           '        self._tentar("descartar a edição", self._controlador.descartar)\n', ""))
    add(_m("TKL28", "teclado", "um erro não tira a marca da linha", "T3-13: depois de um erro a linha não fica marcada", TKL,
           '        self._tentar("tirar a marca", self._porta.desmarcar)\n', ""))
    add(_m("TKL29", "teclado", "um erro depois de gravar diz que nada foi gravado", "T3-13: o aviso de erro diz se a mudança foi gravada", TKL,
           "MENSAGEM_DO_ERRO_GRAVADO if gravou else MENSAGEM_DO_ERRO,", "MENSAGEM_DO_ERRO,"))
    add(_m("TKL30", "teclado", "um erro não reacerta os interruptores (os atalhos ficam suspensos)", "T3-13: depois de um erro os atalhos voltam", TKL,
           '        self._tentar("acertar os interruptores", lambda: self._sincronizar(protegido=True))\n', ""))
    add(_m("TKL31", "teclado", "a marca de 'já gravou' não é zerada a cada chamada de fora", "T3-13: o aviso de erro não herda a gravação de outra chamada", TKL,
           L("        if self._fundo == 0:", "            self._gravou = False"), L("        if self._fundo == 0:", "            pass")))
    add(_m("TKL32", "teclado", "um erro deixa a tecla seguir para o Qt", "T3-13: a tecla do erro é consumida", TKL,
           L("            self._falhou(erro)", "            consumida = True"), L("            self._falhou(erro)", "            consumida = False")))
    add(_m("TKL33", "teclado", "um erro na limpeza de um erro escapa", "T3-13: a limpeza de um erro não levanta de novo", TKL,
           L("            chamada()", "        except Exception as erro:  # noqa: BLE001 - a limpeza de um erro não pode ter erro que escape"),
           L("            chamada()", "        except ZeroDivisionError as erro:  # noqa: BLE001 - a limpeza de um erro não pode ter erro que escape")))
    # a ligação: o que diz na barra de status
    add(_m("TKL34", "teclado", "a frase do que mudou aparece antes da dica da navegação (e a dica a cobre)", "T3-12: a frase aparece depois da dica da navegação", TKL,
           '            self._pendente = f"{descricao}.{aviso} Ctrl+Z desfaz."',
           L('            self._pendente = f"{descricao}.{aviso} Ctrl+Z desfaz."', "            self._mostrar_pendente()")))
    add(_m("TKL35", "teclado", "a frase do que mudou deixa de lembrar o Ctrl+Z", "T3-12: a frase diz que Ctrl+Z desfaz", TKL,
           '{aviso} Ctrl+Z desfaz."', '{aviso}"'))
    add(_m("TKL36", "teclado", "o aviso de uma gravação não chega à frase", "T3-6: o aviso do processo esperado aparece", TKL,
           '            aviso = f" {resultado.aviso}" if resultado.aviso else ""', '            aviso = ""'))
    add(_m("TKL37", "teclado", "uma recusa sem mensagem fica sem frase", "T3-12: toda recusa diz que nada foi gravado", TKL,
           "resultado.mensagem or _NADA_GRAVADO", "resultado.mensagem"))
    add(_m("TKL38", "teclado", "um AplicarAlvo vindo de um estado que não grava alvo não é recusado", "T3-13: só captura, botão e programa gravam um alvo", TKL,
           "        if self._estado not in _ALVO_POR_ESTADO:", "        if False:"))
    add(_m("TKL39", "teclado", "o passo do histórico da tecla ganha outro nome", "T3-14: o rótulo é 'Editar tecla'", TKL,
           'Estado.TECLA: ("Editar tecla",', 'Estado.TECLA: ("Editar teclas",'))
    add(_m("TKL40", "teclado", "a frase do botão mostra o nome técnico e não o rótulo", "T3-12: a frase usa o rótulo do botão", TKL,
           'f"Botão do mouse trocado para {rotulo_do_botao(valor)}"', 'f"Botão do mouse trocado para {valor}"'))
    add(_m("TKL41", "teclado", "a frase do programa mostra o caminho inteiro", "T3-12: a frase usa o nome do arquivo", TKL,
           'f"Programa trocado para {nome_do_processo(valor) or valor}"', 'f"Programa trocado para {valor}"'))
    add(_m("TKL42", "teclado", "os rótulos do tempo apertado e da espera trocam de lugar", "T3-14: cada edição tem o seu rótulo no histórico", TKL,
           'ROTULO_TEXTO, ROTULO_TEMPO, ROTULO_ESPERA = "Editar texto", "Editar tempo apertado", "Editar espera"',
           'ROTULO_TEXTO, ROTULO_TEMPO, ROTULO_ESPERA = "Editar texto", "Editar espera", "Editar tempo apertado"'))
    add(_m("TKL43", "teclado", "a espera da linha 0 diz 'antes do comando' e a da linha 1 diz 'começa em'", "T3-12: a linha 0 começa a partir do início", TKL,
           'if efeito.linha == 0 else f"Espera antes do comando: {numero}"', 'if efeito.linha == 1 else f"Espera antes do comando: {numero}"'))
    add(_m("TKL44", "teclado", "ganhar o foco no meio de uma edição troca a dica dela pela da navegação", "T3-9: com edição em curso a dica é a dela", TKL,
           L("        if not self.editando():", '            self._tentar("mostrar a dica", lambda: self._porta.dica(DICA_NAVEGANDO, 0.0))'),
           L("        if True:", '            self._tentar("mostrar a dica", lambda: self._porta.dica(DICA_NAVEGANDO, 0.0))')))
    add(_m("TKL45", "teclado", "perder o foco não limpa a dica", "T3-9: sem o foco da tabela a dica some", TKL,
           '        self._tentar("limpar a dica", self._porta.limpar_dica)\n', ""))
    add(_m("TKL46", "teclado", "perder o foco não descarta a edição", "T3-8: sem o foco a edição não vale", TKL,
           L("        self.descartar()", '        self._tentar("limpar a dica", self._porta.limpar_dica)'),
           L("        pass", '        self._tentar("limpar a dica", self._porta.limpar_dica)')))
    add(_m("TKL47", "teclado", "mudar a seleção não descarta a edição", "T3-8: outra linha selecionada invalida a edição", TKL,
           L('        """A seleção da tabela mudou (inclui o `refresh` de um desfazer e a linha do tempo selecionando): descarta."""', "        self.descartar()"),
           L('        """A seleção da tabela mudou (inclui o `refresh` de um desfazer e a linha do tempo selecionando): descarta."""', "        pass")))
    add(_m("TKL48", "teclado", "soltar a seta entrega o instante zero ao controlador", "T3-3: a soltura fixa o valor do instante", TKL,
           "self._entregar(self._controlador.soltar(nome, self._relogio()))", "self._entregar(self._controlador.soltar(nome, 0.0))"))
    add(_m("TKL49", "teclado", "o tique do relógio entrega o instante zero ao controlador", "T3-3: a rampa anda pelo relógio", TKL,
           "self._entregar(self._controlador.tique(self._relogio()))", "self._entregar(self._controlador.tique(0.0))"))
    add(_m("TKL50", "teclado", "'capturando' vale para qualquer edição", "T3-10: só a captura distingue o teclado numérico", TKL,
           "        return self._controlador.estado == Estado.TECLA", "        return self._controlador.estado != Estado.NAVEGANDO"))
    add(_m("TKL51", "teclado", "'editando' vale só na captura de tecla", "T3-9: o Esc do aplicativo cede em qualquer edição", TKL,
           "        return self._seletor.aberto or self._controlador.estado != Estado.NAVEGANDO",
           "        return self._seletor.aberto or self._controlador.estado == Estado.TECLA"))
    add(_m("TKL52", "teclado", "'descartar' não faz nada", "T3-8: descartar acaba com a edição em curso", TKL,
           "        self._guardado(self._descartando)", "        pass"))
    add(_m("TKL53", "teclado", "o fim da edição não mostra a dica da navegação", "T3-9: ao terminar volta a dica da navegação", TKL,
           L("        self._porta.dica(DICA_NAVEGANDO, 0.0)", "        self._mostrar_pendente()"), "        self._mostrar_pendente()"))
    # a ligação do Insert (T3b): o seletor, o comando provisório e o que o termina (confirmar ou remover)
    add(_m("TKL54", "teclado", "com o seletor aberto as teclas vão para o controlador, não para ele", "T3b-3: aberto, o seletor recebe as teclas no lugar do controlador", TKL,
           L("        if self._seletor.aberto:", "            return self._entregar(self._seletor.pressionar(tecla))"), L("        if False:", "            return self._entregar(self._seletor.pressionar(tecla))")))
    add(_m("TKL55", "teclado", "com o seletor aberto toda tecla é consumida (o Shift sozinho, que o seletor devolve, também)", "T3b-3: um modificador sozinho volta para a janela", TKL,
           "            return self._entregar(self._seletor.pressionar(tecla))", L("            self._entregar(self._seletor.pressionar(tecla))", "            return True")))
    add(_m("TKL56", "teclado", "o seletor aberto não conta como edição (o Esc do aplicativo não cede)", "T3b-3: o Esc do aplicativo cede enquanto o seletor está aberto", TKL,
           "        return self._seletor.aberto or self._controlador.estado != Estado.NAVEGANDO", "        return self._controlador.estado != Estado.NAVEGANDO"))
    add(_m("TKL57", "teclado", "o Shift+Insert (colar) também abre o seletor", "T3b-1: o Insert age sem Ctrl, Alt nem Shift", TKL,
           "            if chave == TECLA_DO_NOVO:", "            if chave.endswith(TECLA_DO_NOVO):"))
    add(_m("TKL58", "teclado", "o seletor abre com a tecla Delete (a que apaga comandos)", "T3b-1: o Insert abre o seletor", TKL,
           "TECLA_DO_NOVO = \"INSERT\"", "TECLA_DO_NOVO = \"DELETE\""))
    add(_m("TKL59", "teclado", "sem mapa aberto o Insert tenta abrir o seletor assim mesmo", "T3b-1: sem mapa aberto o Insert não é consumido", TKL,
           L("        numero = self._porta.posicao_do_novo()", "        if numero is None:", "            return False", "        return self._entregar(self._seletor.abrir(numero))"), L("        numero = self._porta.posicao_do_novo()", "        return self._entregar(self._seletor.abrir(numero))")))
    add(_m("TKL60", "teclado", "sem mapa aberto o Insert é consumido", "T3b-1: sem mapa aberto o Insert não é consumido", TKL,
           L("        if numero is None:", "            return False", "        return self._entregar(self._seletor.abrir(numero))"), L("        if numero is None:", "            return True", "        return self._entregar(self._seletor.abrir(numero))")))
    add(_m("TKL61", "teclado", "o Insert só abre o seletor com uma linha selecionada", "T3b-1: o Insert não depende de seleção", TKL,
           L("        numero = self._porta.posicao_do_novo()", "        if numero is None:"), L("        if self._porta.quantas_linhas_selecionadas() == 0:", "            return False", "        numero = self._porta.posicao_do_novo()", "        if numero is None:")))
    add(_m("TKL62", "teclado", "o seletor diz o número seguinte ao da linha que o comando novo teria", "T3b-3: o #N é o da coluna \"#\" que o comando novo teria", TKL,
           "self._seletor.abrir(numero))", "self._seletor.abrir(numero + 1))"))
    add(_m("TKL63", "teclado", "um descarte entre criar o provisório e abrir a edição é ignorado", "T3b-9: o descarte fecha o seletor e cancela a criação", TKL,
           "        if self._criando:", "        if False:"))
    add(_m("TKL64", "teclado", "o descarte da criação não sobe a geração (a edição abre depois de cancelada)", "T3b-9: o descarte fecha o seletor e cancela a criação", TKL,
           L("            self._geracao += 1", "            self._acabar_o_novo(confirmar=False)"), "            self._acabar_o_novo(confirmar=False)"))
    add(_m("TKL65", "teclado", "o descarte da criação confirma o comando em vez de removê-lo", "T3b-9: o descarte fecha o seletor e cancela a criação", TKL,
           L("self._acabar_o_novo(confirmar=False)", "            self._porta.dica(DICA_NAVEGANDO, 0.0)"), L("self._acabar_o_novo(confirmar=True)", "            self._porta.dica(DICA_NAVEGANDO, 0.0)")))
    add(_m("TKL66", "teclado", "o descarte da criação não devolve a dica da navegação", "T3b-9: o descarte fecha o seletor e cancela a criação", TKL,
           L("            self._acabar_o_novo(confirmar=False)", "            self._porta.dica(DICA_NAVEGANDO, 0.0)", "            self._mostrar_pendente()", "            return False"), L("            self._acabar_o_novo(confirmar=False)", "            self._mostrar_pendente()", "            return False")))
    add(_m("TKL67", "teclado", "o descarte da criação não diz que nada foi criado", "T3b-13: as mensagens da barra de status", TKL,
           L("            self._acabar_o_novo(confirmar=False)", "            self._porta.dica(DICA_NAVEGANDO, 0.0)", "            self._mostrar_pendente()", "            return False"), L("            self._acabar_o_novo(confirmar=False)", "            self._porta.dica(DICA_NAVEGANDO, 0.0)", "            return False")))
    add(_m("TKL68", "teclado", "o descarte não fecha o seletor aberto", "T3b-9: a seleção que muda, o foco que sai e a janela desativada fecham o seletor", TKL,
           "        resposta = self._seletor.descartar()", "        resposta = self._controlador.descartar()"))
    add(_m("TKL69", "teclado", "o descarte do seletor perde o efeito (a dica da navegação não volta)", "T3b-9: fechar o seletor devolve a dica da navegação", TKL,
           L("        if not resposta.efeitos:", "            resposta = self._controlador.descartar()"), L("        if True:", "            resposta = self._controlador.descartar()")))
    add(_m("TKL70", "teclado", "os efeitos do seletor não têm tratamento", "T3b-3: a ligação trata os quatro efeitos do seletor", TKL,
           "            tratamento = _TRATAMENTO.get(type(efeito)) or _TRATAMENTO_DO_SELETOR.get(type(efeito))", "            tratamento = _TRATAMENTO.get(type(efeito))"))
    add(_m("TKL71", "teclado", "o erro não fecha o seletor", "T3b-12: o erro dentro da criação remove o provisório e diz a verdade", TKL,
           L("        self._tentar(\"fechar o seletor\", self._seletor.descartar)", ""), ""))
    add(_m("TKL72", "teclado", "o erro deixa o provisório no mapa", "T3b-12: o erro dentro da criação remove o provisório e diz a verdade", TKL,
           L("        if no_ar or confirmando:", "            havia = self._tirar_o_novo()"), L("        if False:", "            havia = self._tirar_o_novo()")))
    add(_m("TKL73", "teclado", "o erro durante a confirmação diz \"nada foi gravado\" mesmo com o comando já ativado", "T3b-12: o erro dentro da criação remove o provisório e diz a verdade", TKL,
           "            gravou = gravou or (confirmando and not havia)", "            gravou = gravou"))
    add(_m("TKL74", "teclado", "o erro dentro da criação sempre diz que a mudança foi gravada", "T3b-12: o erro dentro da criação remove o provisório e diz a verdade", TKL,
           "            gravou = gravou or (confirmando and not havia)", "            gravou = True"))
    add(_m("TKL75", "teclado", "o erro não zera o \"há comando novo\" (a edição seguinte parece nova)", "T3b-12: o erro dentro da criação remove o provisório e diz a verdade", TKL,
           "        self._novo = self._criando = self._confirmando = False", "        self._criando = self._confirmando = False"))
    add(_m("TKL76", "teclado", "se a própria remoção estoura, o erro conclui que o comando foi criado", "T3b-12: o erro dentro da criação remove o provisório e diz a verdade", TKL,
           L("falha ao remover o comando novo: {type(erro).__name__}: {erro}\")", "            return True"), L("falha ao remover o comando novo: {type(erro).__name__}: {erro}\")", "            return False")))
    add(_m("TKL77", "teclado", "o erro ignora o que a janela diz sobre o provisório (havia ou não)", "T3b-12: o erro dentro da criação remove o provisório e diz a verdade", TKL,
           "            return bool(self._porta.remover_novo())", "            return True"))
    add(_m("TKL78", "teclado", "o Cancelar também confirma o comando novo", "T3b-4: o Desmarcar confirma o comando novo; o Cancelar, o descarte, a recusa e o erro o removem", TKL,
           "            self._acabar_o_novo(confirmar=isinstance(efeito, Desmarcar))", "            self._acabar_o_novo(confirmar=True)"))
    add(_m("TKL79", "teclado", "o Desmarcar remove o comando novo em vez de confirmá-lo", "T3b-4: o Desmarcar confirma o comando novo; o Cancelar, o descarte, a recusa e o erro o removem", TKL,
           "            self._acabar_o_novo(confirmar=isinstance(efeito, Desmarcar))", "            self._acabar_o_novo(confirmar=False)"))
    add(_m("TKL80", "teclado", "o fim da edição não encerra o comando novo (o provisório fica no mapa, desativado)", "T3b-4: o Desmarcar confirma o comando novo; o Cancelar, o descarte, a recusa e o erro o removem", TKL,
           L("        if self._novo:", "            self._acabar_o_novo(confirmar=isinstance"), L("        if False:", "            self._acabar_o_novo(confirmar=isinstance")))
    add(_m("TKL81", "teclado", "todo fechamento do seletor diz \"Cancelado: nenhum comando foi criado.\"", "T3b-9: só o Esc diz que cancelou; o descarte fecha em silêncio", TKL,
           "        if efeito.por_esc:", "        if True:"))
    add(_m("TKL82", "teclado", "o Esc do seletor não diz que nada foi criado", "T3b-13: o Esc diz \"Cancelado: nenhum comando foi criado.\"", TKL,
           "        if efeito.por_esc:", "        if False:"))
    add(_m("TKL83", "teclado", "fechar o seletor não devolve a dica da navegação", "T3b-3: ao fechar o seletor volta a dica da navegação", TKL,
           L("        self._porta.dica(DICA_NAVEGANDO, 0.0)", "        if efeito.por_esc:"), "        if efeito.por_esc:"))
    add(_m("TKL84", "teclado", "o B não abre a barra lateral", "T3b-10: o B abre a barra lateral, sem criar nada", TKL,
           L("        self._porta.abrir_barra_de_novo()", ""), ""))
    add(_m("TKL85", "teclado", "o B abre a barra lateral e só depois devolve a dica (a barra de status a limparia)", "T3b-10: a dica da navegação sai antes de a barra abrir", TKL,
           L("        self._porta.dica(DICA_NAVEGANDO, 0.0)", "        self._porta.abrir_barra_de_novo()"), L("        self._porta.abrir_barra_de_novo()", "        self._porta.dica(DICA_NAVEGANDO, 0.0)")))
    add(_m("TKL86", "teclado", "o B não diz que abriu a barra lateral", "T3b-13: as mensagens da barra de status", TKL,
           "        self._pendente = MENSAGEM_DA_BARRA", "        pass"))
    add(_m("TKL87", "teclado", "o B deixa a ligação achando que há um comando novo no ar", "T3b-10: o B abre a barra lateral, sem criar nada", TKL,
           "        self._pendente = MENSAGEM_DA_BARRA", L("        self._pendente = MENSAGEM_DA_BARRA", "        self._novo = True")))
    add(_m("TKL88", "teclado", "a ligação não sabe que está criando (o descarte no meio é ignorado)", "T3b-9: o descarte fecha o seletor e cancela a criação", TKL,
           "        self._novo, self._criando, self._ficha, self._recusa = True, True, None, None", "        self._novo, self._criando, self._ficha, self._recusa = True, False, None, None"))
    add(_m("TKL89", "teclado", "a edição abre mesmo depois de a criação ser descartada no meio", "T3b-9: o descarte fecha o seletor e cancela a criação", TKL,
           L("        if self._geracao != geracao:", "            return  # descartado no meio da criação"), L("        if False:", "            return  # descartado no meio da criação")))
    add(_m("TKL90", "teclado", "a ligação não guarda o conteúdo do comando novo (nunca confirma)", "T3b-4: o Desmarcar confirma o comando novo; o Cancelar, o descarte, a recusa e o erro o removem", TKL,
           L("        self._ficha = ficha", "        resposta = self._controlador.abrir_novo"), "        resposta = self._controlador.abrir_novo"))
    add(_m("TKL91", "teclado", "a ligação continua \"criando\" depois de a edição abrir (o descarte cancela a criação em vez de passar pelo controlador)", "T3b-9: o descarte fecha o seletor e cancela a criação", TKL,
           "        self._criando = False   # daqui em diante", "        pass   # daqui em diante"))
    add(_m("TKL92", "teclado", "a edição do comando novo nunca abre", "T3b-4: ao escolher o tipo a edição do comando abre", TKL,
           L("        self._entregar(resposta)", "", "    def _gravado_do_novo"), L("        pass", "", "    def _gravado_do_novo")))
    add(_m("TKL93", "teclado", "a recusa de uma gravação no provisório é esquecida (o comando é criado assim mesmo)", "T3b-7: gravação recusada no meio, nada é criado", TKL,
           L("        if not resultado.ok:", "            self._recusa = resultado.mensagem or _NADA_CRIADO"), L("        if False:", "            self._recusa = resultado.mensagem or _NADA_CRIADO")))
    add(_m("TKL94", "teclado", "a frase \"criado\" não acompanha o que o dono escolheu (diz o padrão)", "T3b-13: as mensagens da barra de status", TKL,
           L("        elif self._ficha is not None:", "            self._ficha = replace(self._ficha, **campos)"), L("        elif False:", "            self._ficha = replace(self._ficha, **campos)")))
    add(_m("TKL95", "teclado", "a frase da recusa de uma gravação no provisório perde a mensagem do modelo", "T3b-7: a recusa aparece na barra de status", TKL,
           "            self._recusa = resultado.mensagem or _NADA_CRIADO", "            self._recusa = _NADA_CRIADO"))
    add(_m("TKL96", "teclado", "o tempo e a espera num comando novo não são erro", "T3b-14: o provisório só recebe conteúdo", TKL,
           L("        if self._novo:", "            raise RuntimeError(f\"{efeito} num comando novo"), L("        if False:", "            raise RuntimeError(f\"{efeito} num comando novo")))
    add(_m("TKL97", "teclado", "a gravação do alvo no provisório é tratada como edição comum (mensagem de gravado)", "T3b-14: o provisório só recebe conteúdo", TKL,
           L("        if self._novo:", "            self._gravado_do_novo(self._porta.aplicar_alvo("), L("        if False:", "            self._gravado_do_novo(self._porta.aplicar_alvo(")))
    add(_m("TKL98", "teclado", "a gravação do texto no provisório é tratada como edição comum (mensagem de gravado)", "T3b-14: o provisório só recebe conteúdo", TKL,
           L("        if self._novo:", "            self._gravado_do_novo(self._porta.aplicar_texto("), L("        if False:", "            self._gravado_do_novo(self._porta.aplicar_texto(")))
    add(_m("TKL99", "teclado", "o alvo do provisório é gravado com o rótulo da edição comum", "T3b-4: o passo do histórico do comando novo é \"Adicionar comando\"", TKL,
           "self._porta.aplicar_alvo(efeito.linha, efeito.valor, ROTULO_DO_NOVO), alvo=efeito.valor)", "self._porta.aplicar_alvo(efeito.linha, efeito.valor, rotulo), alvo=efeito.valor)"))
    add(_m("TKL100", "teclado", "o texto do provisório é gravado com o rótulo da edição comum", "T3b-4: o passo do histórico do comando novo é \"Adicionar comando\"", TKL,
           "ROTULO_DO_NOVO), texto=efeito.texto)", "ROTULO_TEXTO), texto=efeito.texto)"))
    add(_m("TKL101", "teclado", "a ficha guarda o alvo escolhido como texto", "T3b-13: as mensagens da barra de status", TKL,
           "ROTULO_DO_NOVO), alvo=efeito.valor)", "ROTULO_DO_NOVO), texto=efeito.valor)"))
    add(_m("TKL102", "teclado", "a ficha guarda o texto escolhido como alvo", "T3b-13: as mensagens da barra de status", TKL,
           "ROTULO_DO_NOVO), texto=efeito.texto)", "ROTULO_DO_NOVO), alvo=efeito.texto)"))
    add(_m("TKL103", "teclado", "o fim do comando novo não zera \"há comando novo\" antes de chamar a janela", "T3b-4: o estado do comando novo é zerado antes de qualquer chamada à porta", TKL,
           L("        self._novo = self._criando = False", "        self._ficha = self._recusa = None", "        if confirmar"), L("        self._ficha = self._recusa = None", "        if confirmar")))
    add(_m("TKL104", "teclado", "o comando novo é confirmado mesmo com uma gravação recusada", "T3b-7: gravação recusada no meio, nada é criado", TKL,
           "        if confirmar and recusa is None and ficha is not None:", "        if confirmar and ficha is not None:"))
    add(_m("TKL105", "teclado", "o erro dentro da confirmação não sabe que estava confirmando", "T3b-12: o erro dentro da criação remove o provisório e diz a verdade", TKL,
           L("            self._confirmando = True", ""), ""))
    add(_m("TKL106", "teclado", "a ligação continua \"confirmando\" depois de a confirmação acabar", "T3b-12: o erro dentro da criação remove o provisório e diz a verdade", TKL,
           L("            self._confirmando = False", "            if resultado.ok:"), "            if resultado.ok:"))
    add(_m("TKL107", "teclado", "a confirmação não conta como mudança gravada (o erro depois dela diz \"nada foi gravado\")", "T3b-12: o erro dentro da criação remove o provisório e diz a verdade", TKL,
           L("                self._gravou = True", "                resumo ="), "                resumo ="))
    add(_m("TKL108", "teclado", "a frase \"criado\" diz o número da linha anterior", "T3b-13: \"Comando novo criado no #N\" com o N da coluna \"#\"", TKL,
           "{ficha.indice + 1}: {resumo}", "{ficha.indice}: {resumo}"))
    add(_m("TKL109", "teclado", "a frase \"criado\" não lembra o Ctrl+Z", "T3b-13: as mensagens da barra de status", TKL,
           "{resumo}. Ctrl+Z desfaz.\"", "{resumo}.\""))
    add(_m("TKL110", "teclado", "a frase da recusa da confirmação perde a mensagem do modelo", "T3b-7: a recusa aparece na barra de status", TKL,
           L("            recusa = resultado.mensagem or _NADA_CRIADO", "        self._porta.remover_novo()"), L("            recusa = _NADA_CRIADO", "        self._porta.remover_novo()")))
    add(_m("TKL111", "teclado", "quem não confirma não remove o provisório", "T3b-4: o Desmarcar confirma o comando novo; o Cancelar, o descarte, a recusa e o erro o removem", TKL,
           L("        self._porta.remover_novo()", "        self._pendente = MENSAGEM_DO_CANCELAMENTO if recusa is None else recusa"), "        self._pendente = MENSAGEM_DO_CANCELAMENTO if recusa is None else recusa"))
    add(_m("TKL112", "teclado", "a recusa de uma gravação aparece como \"Cancelado\" (a mensagem do modelo se perde)", "T3b-7: a recusa aparece na barra de status", TKL,
           "        self._pendente = MENSAGEM_DO_CANCELAMENTO if recusa is None else recusa", "        self._pendente = MENSAGEM_DO_CANCELAMENTO"))
    add(_m("TKL113", "teclado", "o cancelamento do comando novo não diz nada", "T3b-13: as mensagens da barra de status", TKL,
           "        self._pendente = MENSAGEM_DO_CANCELAMENTO if recusa is None else recusa", "        self._pendente = recusa or \"\""))
    add(_m("TKL114", "teclado", "depois de confirmar a ligação ainda remove o provisório e troca a frase por \"Nada foi criado\"", "T3b-4: o Desmarcar confirma o comando novo; o Cancelar, o descarte, a recusa e o erro o removem", TKL,
           L("Ctrl+Z desfaz.\"", "                return", ""), L("Ctrl+Z desfaz.\"", "")))
    add(_m("TKL115", "teclado", "o passo do histórico do comando novo tem outro nome", "T3b-4: o passo do histórico do comando novo se chama \"Adicionar comando\" (a barra lateral grava \"Alteração\": o teclado dá nome ao passo de propósito)", TKL,
           "ROTULO_DO_NOVO = \"Adicionar comando\"", "ROTULO_DO_NOVO = \"Adicionar\""))
    add(_m("TKL116", "teclado", "a frase do cancelamento muda", "T3b-13: as mensagens da barra de status", TKL,
           "MENSAGEM_DO_CANCELAMENTO = \"Cancelado: nenhum comando foi criado.\"", "MENSAGEM_DO_CANCELAMENTO = \"Cancelado.\""))
    add(_m("TKL117", "teclado", "a frase do B muda", "T3b-13: as mensagens da barra de status", TKL,
           "MENSAGEM_DA_BARRA = \"Barra lateral aberta para um comando novo.\"", "MENSAGEM_DA_BARRA = \"Barra lateral aberta.\""))
    # o que se grava no mapa (teclado_aplicar.py)
    add(_m("TKA01", "teclado", "marcar aceita o índice negativo (o último comando)", "T3-6: índice fora do mapa é erro", TKA,
           "    if not 0 <= indice < len(mapa.commands):", "    if not indice < len(mapa.commands):"))
    add(_m("TKA02", "teclado", "a marca guarda sempre o tipo 'tecla'", "T3-6: a marca é o comando como era", TKA,
           "    return Marca(indice=indice, id=comando.id, tipo=comando.type)", "    return Marca(indice=indice, id=comando.id, tipo=InputType.KEY)"))
    add(_m("TKA03", "teclado", "a conferência aceita a marca de índice negativo", "T3-6: o índice negativo nunca confere", TKA,
           "    if not 0 <= marca.indice < len(mapa.commands):", "    if not marca.indice < len(mapa.commands):"))
    add(_m("TKA04", "teclado", "a conferência ignora o id do comando", "T3-6: um comando trocado por outro do mesmo tipo não se grava", TKA,
           "    if comando.id != marca.id or comando.type != marca.tipo:", "    if comando.type != marca.tipo:"))
    add(_m("TKA05", "teclado", "a conferência ignora o tipo do comando", "T3-6: um comando trocado por outro de outro tipo não se grava", TKA,
           "    if comando.id != marca.id or comando.type != marca.tipo:", "    if comando.id != marca.id:"))
    add(_m("TKA06", "teclado", "a tecla gravada não vai em maiúsculas", "T3-6: a tecla em maiúsculas, como a barra lateral", TKA,
           "        tecla = texto.strip().upper()", "        tecla = texto.strip()"))
    add(_m("TKA07", "teclado", "a tecla gravada não é aparada", "T3-6: espaços nas pontas não entram na tecla", TKA,
           "        tecla = texto.strip().upper()", "        tecla = texto.upper()"))
    add(_m("TKA08", "teclado", "o botão gravado não vai em minúsculas", "T3-6: o botão em minúsculas, como o motor o compara", TKA,
           "        botao = texto.strip().lower()", "        botao = texto.strip()"))
    add(_m("TKA09", "teclado", "um botão que o modelo não conhece é gravado", "T3-6: botão desconhecido é recusado", TKA,
           "        if botao not in MOUSE_BUTTON_NAMES:", "        if False:"))
    add(_m("TKA10", "teclado", "uma tecla vazia é gravada", "T3-6: tecla vazia é recusada", TKA,
           "        if not tecla:", "        if False:"))
    add(_m("TKA11", "teclado", "o processo esperado sempre acompanha o programa (cria uma espera que o dono não tinha)", "T3-6: vazio continua vazio", TKA,
           "    acompanha = bool(esperado) and esperado.casefold() == nome_antigo.casefold()", "    acompanha = True"))
    add(_m("TKA12", "teclado", "o processo esperado diferencia maiúsculas do nome do programa antigo", "T3-6: a comparação ignora maiúsculas", TKA,
           "esperado.casefold() == nome_antigo.casefold()", "esperado == nome_antigo"))
    add(_m("TKA13", "teclado", "o processo esperado nunca acompanha o programa", "T3-6: o processo do programa antigo passa a ser o do novo", TKA,
           "    acompanha = bool(esperado) and esperado.casefold() == nome_antigo.casefold()", "    acompanha = False"))
    add(_m("TKA14", "teclado", "o aviso de um processo esperado diferente nunca aparece", "T3-6: o dono é avisado de que o processo continua o antigo", TKA,
           "    if esperado and not acompanha:", "    if False:"))
    add(_m("TKA15", "teclado", "o aviso cita o nome novo e não o processo que continua esperado", "T3-6: o aviso diz qual processo continua esperado", TKA,
           "continua esperando o processo «{esperado}»", "continua esperando o processo «{nome_novo}»"))
    add(_m("TKA16", "teclado", "um programa sem nome de arquivo é gravado", "T3-6: programa sem nome de arquivo é recusado", TKA,
           "    if not nome_novo:", "    if False:"))
    add(_m("TKA17", "teclado", "o programa não é normalizado (aspas ficam)", "T3-6: o programa é normalizado como na barra lateral", TKA,
           "    programa = normalized_app_target(texto).strip()", "    programa = texto.strip()"))
    add(_m("TKA18", "teclado", "o nome do processo vira o caminho inteiro", "T3-6: o processo esperado é o nome do arquivo", TKA,
           "    return PureWindowsPath(normalized_app_target(alvo).strip()).name", "    return str(PureWindowsPath(normalized_app_target(alvo).strip()))"))
    add(_m("TKA19", "teclado", "o texto gravado é aparado", "T3-6: o texto vai como veio, sem aparar", TKA,
           '    novo = "" if texto is None else str(texto)', '    novo = "" if texto is None else str(texto).strip()'))
    add(_m("TKA20", "teclado", "o texto gravado não recalcula a duração", "T3-6: a duração do texto é recalculada como na barra lateral", TKA,
           "    comando.duration = calculate_text_duration(novo)", "    pass"))
    add(_m("TKA21", "teclado", "um texto vazio é gravado", "T3-6: texto vazio é recusado", TKA,
           "    if not novo:", "    if False:"))
    add(_m("TKA22", "teclado", "um texto é gravado num comando que não é de texto", "T3-6: só o comando de texto recebe texto", TKA,
           "    if comando.type != InputType.TEXT:", "    if False:"))
    add(_m("TKA23", "teclado", "o tempo apertado não é arredondado ao milissegundo", "T3-6/D5: a resolução é 1 ms", TKA,
           "    tempo = round(numero, _CASAS)", "    tempo = numero"))
    add(_m("TKA24", "teclado", "um tempo apertado zero é gravado", "T3-6: o tempo apertado vai de 0,001 s a 3600 s", TKA,
           "    if not 0.0 < tempo <= TETO:", "    if not 0.0 <= tempo <= TETO:"))
    add(_m("TKA25", "teclado", "um tempo apertado acima do teto é gravado", "T3-6: o tempo apertado vai de 0,001 s a 3600 s", TKA,
           "    if not 0.0 < tempo <= TETO:", "    if not 0.0 < tempo:"))
    add(_m("TKA26", "teclado", "um tempo apertado é gravado num comando que não o tem", "T3-6/T2-4: só 'apertar e soltar' tem tempo apertado", TKA,
           "    if not info.tempo_editavel:", "    if False:"))
    add(_m("TKA27", "teclado", "um número infinito ou NaN é aceito como tempo", "T3-6: só número finito", TKA,
           "    return numero if math.isfinite(numero) else None", "    return numero"))
    add(_m("TKA28", "teclado", "um texto que não é número estoura em vez de ser recusado", "T3-6: valor que não é número é recusado", TKA,
           "    except (TypeError, ValueError):", "    except TypeError:"))
    add(_m("TKA29", "teclado", "a espera gravada é arredondada (o mínimo exato cai abaixo dele)", "T3-6: a espera não é arredondada", TKA,
           "        mapa.set_gap_before(marca.indice, numero)", "        mapa.set_gap_before(marca.indice, round(numero, _CASAS))"))
    add(_m("TKA30", "teclado", "a recusa da espera cita o valor pedido e não o mínimo", "T3-6: a frase diz qual é a espera mínima", TKA,
           "{formatar_segundos(minimo)}", "{formatar_segundos(numero)}"))
    add(_m("TKA31", "teclado", "a troca de tecla, botão ou programa não confere a marca", "T3-6: antes de gravar, conferir o comando marcado", TKA,
           L("    recusa = _conferir(mapa, marca)", "    if recusa is not None:", "        return recusa", "    comando = mapa.commands[marca.indice]",
             '    texto = "" if valor is None else str(valor)'),
           L("    comando = mapa.commands[marca.indice]", '    texto = "" if valor is None else str(valor)')))
    add(_m("TKA32", "teclado", "a troca de texto não confere a marca", "T3-6: antes de gravar, conferir o comando marcado", TKA,
           L("    recusa = _conferir(mapa, marca)", "    if recusa is not None:", "        return recusa", "    comando = mapa.commands[marca.indice]",
             "    if comando.type != InputType.TEXT:"),
           L("    comando = mapa.commands[marca.indice]", "    if comando.type != InputType.TEXT:")))
    add(_m("TKA33", "teclado", "a troca do tempo apertado não confere a marca", "T3-6: antes de gravar, conferir o comando marcado", TKA,
           L("    recusa = _conferir(mapa, marca)", "    if recusa is not None:", "        return recusa", "    info = linha_info_de(mapa, marca.indice)"),
           "    info = linha_info_de(mapa, marca.indice)"))
    add(_m("TKA34", "teclado", "a troca da espera não confere a marca", "T3-6: antes de gravar, conferir o comando marcado", TKA,
           L("    recusa = _conferir(mapa, marca)", "    if recusa is not None:", "        return recusa", "    numero = _numero(valor)", "    if numero is None:",
             "        return _recusar(_ESPERA_INVALIDA)"),
           L("    numero = _numero(valor)", "    if numero is None:", "        return _recusar(_ESPERA_INVALIDA)")))
    add(_m("TKA35", "teclado", "gravar o texto de um comando desativado o reativa", "F49: a gravação pelo teclado não mexe no estado ativado", TKA,
           L("    comando.duration = calculate_text_duration(novo)", "    return _OK"),
           L("    comando.duration = calculate_text_duration(novo)", "    comando.enabled = True", "    return _OK")))
    add(_m("TKA36", "teclado", "mexer na espera reativa os comandos desativados", "F49: a gravação pelo teclado não mexe no estado ativado", TKA,
           "        mapa.set_gap_before(marca.indice, numero)",
           L("        mapa.set_gap_before(marca.indice, numero)", "        for outro in mapa.commands:", "            outro.enabled = True")))
    # o comando novo (T3b): a fábrica, o lugar dele na lista, o provisório (criar, confirmar, remover) e a frase do que foi criado
    add(_m("TKA37", "teclado", "o comando de tecla novo nasce com a tecla B", "T3b-5: o comando novo sai igual ao da barra lateral (a tecla A)", TKA,
           "TECLA_PADRAO = \"A\"", "TECLA_PADRAO = \"B\""))
    add(_m("TKA38", "teclado", "o comando novo nasce com 0,2 s de tempo apertado", "T3b-5: o comando novo sai igual ao da barra lateral (0,1 s)", TKA,
           "DURACAO_PADRAO = 0.1 ", "DURACAO_PADRAO = 0.2 "))
    add(_m("TKA39", "teclado", "o comando de mouse novo nasce no botão direito", "T3b-5: o comando novo sai igual ao da barra lateral (o botão esquerdo)", TKA,
           "BOTAO_PADRAO = \"left\"", "BOTAO_PADRAO = \"right\""))
    add(_m("TKA40", "teclado", "o comando de texto novo nasce com outro texto", "T3b-5: o comando novo sai igual ao da barra lateral (o texto-padrão)", TKA,
           "TEXTO_PADRAO = \"(novo texto)\"", "TEXTO_PADRAO = \"(texto)\""))
    add(_m("TKA41", "teclado", "a estabilidade do aplicativo novo é fixa em vez de lida do núcleo na hora", "T3b-5: os padrões do núcleo são lidos na hora", TKA,
           "wait_stable_ms=core.APP_STABLE_DEFAULT_MS", "wait_stable_ms=1000"))
    add(_m("TKA42", "teclado", "a espera depois de abrir do aplicativo novo é fixa em vez de lida do núcleo na hora", "T3b-5: os padrões do núcleo são lidos na hora", TKA,
           "wait_after_open=core.APP_AFTER_OPEN_DEFAULT", "wait_after_open=0.3"))
    add(_m("TKA43", "teclado", "um início negativo é aceito", "T3b-14: o início de um comando novo é um instante (não negativo)", TKA,
           "    if instante is None or instante < 0:", "    if instante is None:"))
    add(_m("TKA44", "teclado", "a fábrica aceita um tipo fora dos quatro (mover, rolar, esperar)", "T3b-10: mover, rolar e esperar ficam na barra lateral", TKA,
           L("    if tipo not in TIPOS_DO_NOVO:", "        raise ValueError(f\"o teclado não cria"), L("    if False:", "        raise ValueError(f\"o teclado não cria")))
    add(_m("TKA45", "teclado", "um aplicativo sem nome de arquivo (só uma pasta) é aceito", "T3b-4: o aplicativo novo precisa de um programa com nome de arquivo", TKA,
           L("        if not nome_do_processo(alvo):", "            raise ValueError(\"o comando de abrir"), L("        if not alvo:", "            raise ValueError(\"o comando de abrir")))
    add(_m("TKA46", "teclado", "o início do comando novo é o do comando anterior, não o fim dele", "T3b-5: o início é o fim do comando anterior (como na barra lateral)", TKA,
           "        inicio = mapa.commands[indice - 1].effective_end if indice > 0 else 0.0", "        inicio = mapa.commands[indice - 1].effective_start if indice > 0 else 0.0"))
    add(_m("TKA47", "teclado", "o início do comando novo é o fim do mapa, não o do comando anterior", "T3b-5: dentro da lista o início é o fim do comando anterior", TKA,
           "        inicio = mapa.commands[indice - 1].effective_end if indice > 0 else 0.0", "        inicio = mapa.latest_end() if indice > 0 else 0.0"))
    add(_m("TKA48", "teclado", "o provisório nasce ativado", "T3b-4: o provisório é desativado até a confirmação", TKA,
           L("    comando.enabled = False", "    mapa.insert_command"), L("    comando.enabled = True", "    mapa.insert_command")))
    add(_m("TKA49", "teclado", "a posição -1 vale como posição (o negativo do Python)", "T3b-14: a posição vai de 0 a o tamanho da lista", TKA,
           L("    if not 0 <= indice <= total:", "        raise IndexError(f\"posição"), L("    if not -1 <= indice <= total:", "        raise IndexError(f\"posição")))
    add(_m("TKA50", "teclado", "não dá para criar no fim da lista", "T3b-14: a posição do fim é o tamanho da lista", TKA,
           L("    if not 0 <= indice <= total:", "        raise IndexError(f\"posição"), L("    if not 0 <= indice < total:", "        raise IndexError(f\"posição")))
    add(_m("TKA51", "teclado", "confirmar aceita um comando que já está ativado", "T3b-14: a confirmação recusa o que já está ativado", TKA,
           L("    comando = mapa.commands[marca.indice]", "    if comando.enabled:", "        return _recusar(MENSAGEM_MUDOU)", "    erros"), L("    comando = mapa.commands[marca.indice]", "    erros")))
    add(_m("TKA52", "teclado", "a confirmação não valida o comando", "T3b-4: a confirmação recusa o que o modelo não valida", TKA,
           L("    erros = comando.validate()", "    if erros:"), L("    erros = []", "    if erros:")))
    add(_m("TKA53", "teclado", "a confirmação diz que deu certo mas não ativa o comando", "T3b-4: confirmar ativa o comando", TKA,
           L("    comando.enabled = True", "    return _OK"), "    return _OK"))
    add(_m("TKA54", "teclado", "a confirmação não confere a marca (índice, id e tipo)", "T3b-4: a confirmação confere o comando marcado", TKA,
           L("    recusa = _conferir(mapa, marca)", "    if recusa is not None:", "        return recusa", "    comando = mapa.commands[marca.indice]", "    if comando.enabled:"), L("    comando = mapa.commands[marca.indice]", "    if comando.enabled:")))
    add(_m("TKA55", "teclado", "remover apaga também um comando que já foi ativado", "T3b-14: remover só tira o que ainda está desativado", TKA,
           "comando.type == marca.tipo and not comando.enabled:", "comando.type == marca.tipo:"))
    add(_m("TKA56", "teclado", "remover procura pelo índice da marca em vez de pelo id", "T3b-14: remover acha o comando pelo id depois de a lista mudar", TKA,
           "if comando.id == marca.id and comando.type == marca.tipo and not comando.enabled:", "if posicao == marca.indice and comando.type == marca.tipo and not comando.enabled:"))
    add(_m("TKA57", "teclado", "remover compacta o tempo dos comandos seguintes", "T3b-4: remover deixa o mapa idêntico ao de antes (sem compactar o tempo)", TKA,
           L("            del mapa.commands[posicao]", "            return True"), L("            mapa.remove_commands([comando.id])", "            return True")))
    add(_m("TKA58", "teclado", "o resumo do mouse diz o nome interno do botão", "T3b-13: a frase diz o botão como o dono o conhece", TKA,
           "f\"clique do botão {rotulo_do_botao(alvo)}\"", "f\"clique do botão {alvo}\""))
    add(_m("TKA59", "teclado", "o resumo de um texto de exatamente 30 caracteres é cortado", "T3b-13: o texto passa de 30 caracteres com \"…\"", TKA,
           "return linha if len(linha) <= _RESUMO_MAX else", "return linha if len(linha) < _RESUMO_MAX else"))
    add(_m("TKA60", "teclado", "o resumo corta o texto em 20 caracteres", "T3b-13: o texto passa de 30 caracteres com \"…\"", TKA,
           "_RESUMO_MAX = 30", "_RESUMO_MAX = 20"))
    add(_m("TKA61", "teclado", "a recusa da confirmação mostra o id interno do comando", "T3b-7: a frase da recusa é legível", TKA,
           "motivo = _ID_DO_COMANDO.sub(\"\", str(erros[0])).strip().rstrip(\".\")", "motivo = str(erros[0])"))
    add(_m("TKA62", "teclado", "o resumo do aplicativo diz o caminho inteiro", "T3b-13: a frase diz o nome do programa", TKA,
           "        return f\"abrir {nome_do_processo(alvo) or normalized_app_target(alvo)}\"", "        return f\"abrir {normalized_app_target(alvo)}\""))
    add(_m("TKA63", "teclado", "o lugar pedido dentro da lista é ignorado e o comando vai sempre para o fim", "T3b-2: dentro da lista o comando entra onde o botão ＋ mandou", TKA,
           L("    if 0 <= bruto <= total:", "        return bruto, None"), L("    if 0 <= bruto <= total:", "        return total, None")))
    add(_m("TKA64", "teclado", "o -1 (sem posição escolhida) é tratado como posição", "T3b-2: o -1 entra no fim da lista", TKA,
           L("    if 0 <= bruto <= total:", "        return bruto, None"), L("    if -1 <= bruto <= total:", "        return bruto, None")))
    add(_m("TKA65", "teclado", "sem posição escolhida o início é o fim do mapa, não o do último da lista", "T3b-2 (A2 corrigida): sem posição escolhida o início é o fim do último da lista, como o `save` da barra lateral", TKA,
           "    return total, None", "    return total, (mapa.latest_end() if total else None)"))
    add(_m("TKA66", "teclado", "o índice além da lista não vai para o fim", "T3b-2: o que passa do tamanho da lista entra no fim", TKA,
           "    return total, None", "    return bruto, None"))
    add(_m("TKA67", "teclado", "o início 0 passado pelo chamador vale como \"sem início\"", "T3b-2: o 0 é um início válido", TKA,
           L("    if inicio is None:", "        inicio = mapa.commands[indice - 1]"), L("    if not inicio:", "        inicio = mapa.commands[indice - 1]")))
    add(_m("TKA68", "teclado", "o início passado pelo chamador é ignorado", "T3b-2: o início do chamador vale no lugar da regra do anterior", TKA,
           L("    if inicio is None:", "        inicio = mapa.commands[indice - 1]"), L("    if True:", "        inicio = mapa.commands[indice - 1]")))
    add(_m("TKA69", "teclado", "a marca devolvida é a do comando anterior ao provisório", "T3b-4: a marca é o que o mapa diz do comando que entrou", TKA,
           "    return marcar(mapa, indice)                           # a marca", "    return marcar(mapa, max(0, indice - 1))               # a marca"))
    add(_m("TKA70", "teclado", "o provisório entra sempre no fim da lista", "T3b-2: o provisório entra na posição pedida", TKA,
           L("    mapa.insert_command(comando, indice)", ""), L("    mapa.commands.append(comando)", "")))
    add(_m("TKA71", "teclado", "o provisório de aplicativo esquece o programa", "T3b-4: o aplicativo novo é o programa escolhido", TKA,
           "    comando = novo_comando(tipo, inicio, programa)       # recusa", "    comando = novo_comando(tipo, inicio, \"\")       # recusa"))
    add(_m("TKA72", "teclado", "o programa do aplicativo novo não é normalizado (as aspas ficam)", "T3b-5: o programa é normalizado como na barra lateral", TKA,
           "        alvo = normalized_app_target(programa).strip()", "        alvo = programa"))
    add(_m("TKA73", "teclado", "a duração do texto novo não é calculada", "T3b-5: a duração do texto é a calculada, como na barra lateral", TKA,
           "        comando.duration = calculate_text_duration(TEXTO_PADRAO)", "        comando.duration = DURACAO_PADRAO"))
    add(_m("TKA74", "teclado", "o início pedido é ignorado e o comando começa em 0", "T3b-5: o comando novo começa no instante pedido", TKA,
           "    comando = Command(type=tipo, action=ActionType.PRESS_AND_RELEASE, start=instante,", "    comando = Command(type=tipo, action=ActionType.PRESS_AND_RELEASE, start=0.0,"))
    add(_m("TKA75", "teclado", "o resumo da tecla não diz que é uma tecla", "T3b-13: \"tecla Q\"", TKA,
           "        return f\"tecla {alvo}\"", "        return f\"{alvo}\""))
    add(_m("TKA76", "teclado", "o resumo do texto não é encurtado nem em uma linha só", "T3b-13: o texto vira uma linha só e passa de 30 caracteres com \"…\"", TKA,
           "        return f\"texto «{_curto(texto)}»\"", "        return f\"texto «{texto}»\""))
    add(_m("TKA77", "teclado", "o resumo de um comando do mapa esquece o texto", "T3b-13: o resumo do comando é o do conteúdo dele", TKA,
           "    return resumo_do_conteudo(comando.type, comando.target, comando.text)", "    return resumo_do_conteudo(comando.type, comando.target)"))
    add(_m("TKA78", "teclado", "o início de quem entra no fim da lista é o fim do mapa, não o do último", "T3b-2 (A2 corrigida): o início é sempre o fim do anterior, como o `save` da barra lateral", TKA,
           "        inicio = mapa.commands[indice - 1].effective_end if indice > 0 else 0.0",
           "        inicio = (mapa.latest_end() if indice == total else mapa.commands[indice - 1].effective_end) if indice > 0 else 0.0"))
    # de evento do Qt para a tecla do Studio (teclado_teclas.py)
    add(_m("TKT01", "teclado", "fora da captura o teclado numérico também tem nomes próprios", "T3-10: o teclado numérico só vale na captura", TKT,
           "        if captura:", "        if True:"))
    add(_m("TKT02", "teclado", "na captura o Enter do numérico não é reconhecido pelo código", "T3-10: Key_Enter é NUMENTER na captura", TKT,
           "            if codigo == self._enter_do_numerico:", "            if False:"))
    add(_m("TKT03", "teclado", "na captura os dígitos da fileira de cima viram dígitos do numérico", "T3-10: o numérico só vale com o modificador aceso", TKT,
           "            elif modificadores & self._modificador_numerico:", "            elif True:"))
    add(_m("TKT04", "teclado", "o dígito 0 pelo código virtual do Windows não é reconhecido", "T3-10: Shift ou AltGr + dígito pelo código virtual", TKT,
           "if 0x30 <= codigo <= 0x39 else", "if 0x31 <= codigo <= 0x39 else"))
    add(_m("TKT05", "teclado", "o dígito 9 pelo código virtual do Windows não é reconhecido", "T3-10: Shift ou AltGr + dígito pelo código virtual", TKT,
           "if 0x30 <= codigo <= 0x39 else", "if 0x30 <= codigo <= 0x38 else"))
    add(_m("TKT06", "teclado", "apertar Ctrl sozinho vira 'Ctrl+CTRL'", "T3-10: o modificador da própria tecla não conta", TKT,
           L('        if nome == "CTRL":', "            ctrl = False"), L("        if False:", "            ctrl = False")))
    add(_m("TKT07", "teclado", "apertar Shift sozinho vira 'Shift+SHIFT'", "T3-10: o modificador da própria tecla não conta", TKT,
           '        elif nome == "SHIFT":', "        elif False:"))
    add(_m("TKT08", "teclado", "apertar Alt sozinho vira 'Alt+ALT'", "T3-10: o modificador da própria tecla não conta", TKT,
           '        elif nome == "ALT":', "        elif False:"))
    add(_m("TKT09", "teclado", "o AltGr chega como Alt (o Ctrl que o Windows põe junto some, o Alt fica)", "T3-10: no Windows o AltGr chega como Ctrl + Alt", TKT,
           "            ctrl = alt = False", "            ctrl = False"))
    add(_m("TKT10", "teclado", "um texto de vários caracteres é aceito como a tecla digitada", "T3-10: Tecla.texto é um só caractere", TKT,
           "        if len(texto) != 1 or not texto.isprintable():", "        if not texto.isprintable():"))
    add(_m("TKT11", "teclado", "um caractere de controle é aceito como a tecla digitada", "T3-10: Tecla.texto é imprimível", TKT,
           "        if len(texto) != 1 or not texto.isprintable():", "        if len(texto) != 1:"))
    add(_m("TKT12", "teclado", "a tabela perde o F24", "T3-10: F1 a F24 valem sempre", TKT,
           "for i in range(1, 25))", "for i in range(1, 24))"))
    add(_m("TKT13", "teclado", "Shift+Tab (Key_Backtab) deixa de ser Tab", "T3-10: tabela da ficha, seção 5", TKT,
           '("Key_Backtab", "TAB"), ', ""))
    add(_m("TKT14", "teclado", "o Ç deixa de ser reconhecido", "T3-10: letras e Ç valem sempre", TKT,
           ' + (("Key_Ccedilla", "Ç"),)', ""))
    add(_m("TKT15", "teclado", "a lista de nomes da captura esquece o NUMENTER", "T3-10: NOMES_DA_CAPTURA tem os 103 nomes", TKT,
           "*_NUMERICO, _ENTER_DO_NUMERICO))", "*_NUMERICO))"))
    add(_m("TKT16", "teclado", "a vírgula do numérico deixa de ser o ponto decimal", "T3-10: a vírgula é o ponto decimal em layouts brasileiros", TKT,
           '("Key_Comma", "NUM."),', ""))
    add(_m("TKT17", "teclado", "a tecla do Windows (Meta) deixa de ser reconhecida", "T3-10: tabela da ficha, seção 5", TKT,
           '("Key_Meta", "WIN"), ', ""))
    add(_m("TKT18", "teclado", "o AltGr deixa de ser reconhecido", "T3-10: tabela da ficha, seção 5", TKT,
           '("Key_AltGr", "ALTGR"), ', ""))
    add(_m("TKT19", "teclado", "fora da captura o Enter do numérico deixa de ser Enter", "T3-10: fora da captura o Enter do numérico é Enter", TKT,
           ' ("Key_Enter", "ENTER"),', ""))
    # o seletor de tipo do Insert (T3b): teclado_novo.py, e a regra de onde o comando novo entra (command_editor.py)
    add(_m("TKN01", "teclado", "a letra do comando de tecla passa a ser M (a mesma do mouse)", "T3b-3: as letras são as iniciais (T tecla, M mouse, E texto, A aplicativo)", TKN,
           "TipoDoNovo(\"T\", InputType.KEY, \"tecla\")", "TipoDoNovo(\"M\", InputType.KEY, \"tecla\")"))
    add(_m("TKN02", "teclado", "a letra E cria um comando de tecla em vez de um de texto", "T3b-3: cada letra cria o tipo que a frase diz", TKN,
           "TipoDoNovo(\"E\", InputType.TEXT, \"escrever texto\")", "TipoDoNovo(\"E\", InputType.KEY, \"escrever texto\")"))
    add(_m("TKN03", "teclado", "a letra A cria um comando de texto em vez de um de abrir aplicativo", "T3b-3: cada letra cria o tipo que a frase diz", TKN,
           "TipoDoNovo(\"A\", InputType.APP_OPEN, \"aplicativo\")", "TipoDoNovo(\"A\", InputType.TEXT, \"aplicativo\")"))
    add(_m("TKN04", "teclado", "o mouse perde o \"(clique)\" na frase", "T3b-3: a frase do seletor é exatamente a da ficha", TKN,
           "TipoDoNovo(\"M\", InputType.MOUSE_BUTTON, \"mouse (clique)\")", "TipoDoNovo(\"M\", InputType.MOUSE_BUTTON, \"mouse\")"))
    add(_m("TKN05", "teclado", "a letra da barra lateral passa a ser C", "T3b-3 e T3b-10: o B abre a barra lateral", TKN,
           "LETRA_DA_BARRA_LATERAL = \"B\"", "LETRA_DA_BARRA_LATERAL = \"C\""))
    add(_m("TKN06", "teclado", "a frase não diz o que só a barra lateral faz (mover, rolar, esperar)", "T3b-3: a frase do seletor é exatamente a da ficha", TKN,
           "ROTULO_DA_BARRA_LATERAL = \"barra lateral (mover, rolar, esperar)\"", "ROTULO_DA_BARRA_LATERAL = \"barra lateral\""))
    add(_m("TKN07", "teclado", "o aviso de tecla errada muda de texto", "T3b-3: o aviso é \"Essa tecla não escolhe um tipo.\"", TKN,
           "ERRO_DA_TECLA = \"Essa tecla não escolhe um tipo.\"", "ERRO_DA_TECLA = \"Tecla inválida.\""))
    add(_m("TKN08", "teclado", "a frase aceita o número 0", "T3b-3: o número da linha começa em 1", TKN,
           L("    if numero < 1:", "        raise ValueError(f\"o número da linha começa"), L("    if numero < 0:", "        raise ValueError(f\"o número da linha começa")))
    add(_m("TKN09", "teclado", "a frase não confere o número da linha (aceita 0 e negativo)", "T3b-3: o número da linha começa em 1", TKN,
           L("    if numero < 1:", "        raise ValueError(f\"o número da linha começa"), L("    if False:", "        raise ValueError(f\"o número da linha começa")))
    add(_m("TKN10", "teclado", "as opções da frase se separam por um espaço só em vez de dois", "T3b-3: a frase do seletor é exatamente a da ficha", TKN,
           "f\"Comando novo (será o #{numero}):  \" + \"  ·  \".join(opcoes)", "f\"Comando novo (será o #{numero}):  \" + \" · \".join(opcoes)"))
    add(_m("TKN11", "teclado", "a frase tem um espaço só depois dos dois-pontos", "T3b-3: a frase do seletor é exatamente a da ficha", TKN,
           "f\"Comando novo (será o #{numero}):  \" + \"  ·  \".join(opcoes)", "f\"Comando novo (será o #{numero}): \" + \"  ·  \".join(opcoes)"))
    add(_m("TKN12", "teclado", "a frase diz o número seguinte ao da linha", "T3b-3: o #N é o da coluna \"#\" que o comando novo teria", TKN,
           "f\"Comando novo (será o #{numero}):  \" + \"  ·  \".join(opcoes)", "f\"Comando novo (será o #{numero + 1}):  \" + \"  ·  \".join(opcoes)"))
    add(_m("TKN13", "teclado", "a frase não lembra o Esc", "T3b-3: a frase termina com \"Esc cancela\"", TKN,
           "[f\"{LETRA_DA_BARRA_LATERAL} {ROTULO_DA_BARRA_LATERAL}\", \"Esc cancela\"]", "[f\"{LETRA_DA_BARRA_LATERAL} {ROTULO_DA_BARRA_LATERAL}\"]"))
    add(_m("TKN14", "teclado", "a frase só lista três dos quatro tipos", "T3b-3: a frase do seletor é exatamente a da ficha", TKN,
           "[f\"{t.letra} {t.rotulo}\" for t in TIPOS] + [", "[f\"{t.letra} {t.rotulo}\" for t in TIPOS[:3]] + ["))
    add(_m("TKN15", "teclado", "o Shift sozinho deixa de passar (vira tecla errada)", "T3b-3: Shift sozinho é o primeiro toque de uma letra maiúscula", TKN,
           "frozenset({\"SHIFT\", \"CTRL\", \"ALT\", \"ALTGR\", \"CAPSLOCK\"})", "frozenset({\"CTRL\", \"ALT\", \"ALTGR\", \"CAPSLOCK\"})"))
    add(_m("TKN16", "teclado", "o AltGr sozinho deixa de passar (vira tecla errada)", "T3b-3: um modificador sozinho passa sem aviso", TKN,
           "frozenset({\"SHIFT\", \"CTRL\", \"ALT\", \"ALTGR\", \"CAPSLOCK\"})", "frozenset({\"SHIFT\", \"CTRL\", \"ALT\", \"CAPSLOCK\"})"))
    add(_m("TKN17", "teclado", "o Caps Lock sozinho deixa de passar (vira tecla errada)", "T3b-3: um modificador sozinho passa sem aviso", TKN,
           "frozenset({\"SHIFT\", \"CTRL\", \"ALT\", \"ALTGR\", \"CAPSLOCK\"})", "frozenset({\"SHIFT\", \"CTRL\", \"ALT\", \"ALTGR\"})"))
    add(_m("TKN18", "teclado", "o Ctrl sozinho deixa de passar (vira tecla errada)", "T3b-3: um modificador sozinho passa sem aviso", TKN,
           "frozenset({\"SHIFT\", \"CTRL\", \"ALT\", \"ALTGR\", \"CAPSLOCK\"})", "frozenset({\"SHIFT\", \"ALT\", \"ALTGR\", \"CAPSLOCK\"})"))
    add(_m("TKN19", "teclado", "o seletor nasce aberto", "T3b-1: o seletor só abre com o Insert", TKN,
           "        self._numero: int | None = None  # o número", "        self._numero: int | None = 0  # o número"))
    add(_m("TKN20", "teclado", "abrir um seletor que já está aberto não é erro", "T3b-3: abrir o que já está aberto é erro, e o seletor fica como estava", TKN,
           L("        if self.aberto:", "            raise ValueError(\"o seletor de tipo já está aberto\")"), L("        if False:", "            raise ValueError(\"o seletor de tipo já está aberto\")")))
    add(_m("TKN21", "teclado", "o seletor guarda um número diferente do que mostrou", "T3b-3: o número do seletor é o da frase", TKN,
           L("        self._numero = numero", "        return Resposta(True, (Dica(frase),))"), L("        self._numero = numero + 1", "        return Resposta(True, (Dica(frase),))")))
    add(_m("TKN22", "teclado", "abrir não consome o Insert (a tecla seguiria para a tabela)", "T3b-1: o Insert que abre o seletor é consumido", TKN,
           L("        self._numero = numero", "        return Resposta(True, (Dica(frase),))"), L("        self._numero = numero", "        return Resposta(False, (Dica(frase),))")))
    add(_m("TKN23", "teclado", "um número inválido deixa o seletor preso aberto (ele guarda o número antes de conferir)", "T3b-3: um número inválido deixa o seletor como estava", TKN,
           L("        frase = frase_do_seletor(numero)", "        self._numero = numero"), L("        self._numero = numero", "        frase = frase_do_seletor(numero)")))
    add(_m("TKN24", "teclado", "o Alt chega ao seletor (é tratado como tecla errada)", "T3b-3: Ctrl e Alt voltam inteiros para a janela", TKN,
           "        if self._numero is None or tecla.ctrl or tecla.alt:", "        if self._numero is None or tecla.ctrl:"))
    add(_m("TKN25", "teclado", "o Ctrl chega ao seletor (é tratado como tecla errada)", "T3b-3: Ctrl e Alt voltam inteiros para a janela (o Ctrl+Z desfaz mesmo com o seletor aberto)", TKN,
           "        if self._numero is None or tecla.ctrl or tecla.alt:", "        if self._numero is None or tecla.alt:"))
    add(_m("TKN26", "teclado", "fechado, o seletor responde às teclas", "T3b-3: fechado, o seletor não responde a nada", TKN,
           "        if self._numero is None or tecla.ctrl or tecla.alt:", "        if tecla.ctrl or tecla.alt:"))
    add(_m("TKN27", "teclado", "o nome da tecla não é posto em maiúsculas (a letra minúscula não escolhe nada)", "T3b-3: maiúsculas ou minúsculas", TKN,
           L("        nome = tecla.nome.upper()", "        if nome in _SO_MODIFICADORES:"), L("        nome = tecla.nome", "        if nome in _SO_MODIFICADORES:")))
    add(_m("TKN28", "teclado", "um modificador sozinho é tratado como tecla errada", "T3b-3: um modificador sozinho passa sem aviso", TKN,
           L("        if nome in _SO_MODIFICADORES:", "            return _NADA"), L("        if False:", "            return _NADA")))
    add(_m("TKN29", "teclado", "um modificador sozinho é consumido", "T3b-3: um modificador sozinho volta para a janela (o Shift+letra precisa dele)", TKN,
           L("        if nome in _SO_MODIFICADORES:", "            return _NADA"), L("        if nome in _SO_MODIFICADORES:", "            return Resposta(True, ())")))
    add(_m("TKN30", "teclado", "o Shift+Esc também cancela", "T3b-3: só o Esc sozinho cancela", TKN,
           "        if nome == \"ESC\" and not tecla.shift:", "        if nome == \"ESC\":"))
    add(_m("TKN31", "teclado", "só o Shift+Esc cancela", "T3b-3: só o Esc sozinho cancela", TKN,
           "        if nome == \"ESC\" and not tecla.shift:", "        if nome == \"ESC\" and tecla.shift:"))
    add(_m("TKN32", "teclado", "o Esc fecha como se fosse um descarte (sem a frase de cancelado)", "T3b-13: cancelar diz \"Cancelado: nenhum comando foi criado.\"", TKN,
           "            return Resposta(True, (FecharSeletor(por_esc=True),))", "            return Resposta(True, (FecharSeletor(por_esc=False),))"))
    add(_m("TKN33", "teclado", "o Esc não é consumido (chega ao Esc do aplicativo)", "T3b-9: o Esc do seletor é consumido", TKN,
           "            return Resposta(True, (FecharSeletor(por_esc=True),))", "            return Resposta(False, (FecharSeletor(por_esc=True),))"))
    add(_m("TKN34", "teclado", "o Esc diz que fechou mas o seletor continua aberto", "T3b-3: o Esc fecha o seletor", TKN,
           L("            self._numero = None", "            return Resposta(True, (FecharSeletor(por_esc=True),))"), "            return Resposta(True, (FecharSeletor(por_esc=True),))"))
    add(_m("TKN35", "teclado", "a letra de um tipo pede o comando mas o seletor continua aberto", "T3b-3: a letra de um tipo fecha o seletor", TKN,
           L("            self._numero = None", "            return Resposta(True, (PedirNovo(_POR_LETRA[nome]),))"), "            return Resposta(True, (PedirNovo(_POR_LETRA[nome]),))"))
    add(_m("TKN36", "teclado", "a letra de qualquer tipo pede um comando de tecla", "T3b-3: cada letra pede o tipo dela", TKN,
           "            return Resposta(True, (PedirNovo(_POR_LETRA[nome]),))", "            return Resposta(True, (PedirNovo(InputType.KEY),))"))
    add(_m("TKN37", "teclado", "a letra de um tipo não é consumida (viraria busca por letra na tabela)", "T3b-3: a letra do tipo é consumida", TKN,
           "            return Resposta(True, (PedirNovo(_POR_LETRA[nome]),))", "            return Resposta(False, (PedirNovo(_POR_LETRA[nome]),))"))
    add(_m("TKN38", "teclado", "a letra com Shift não escolhe o tipo", "T3b-3: maiúsculas ou minúsculas (e com Shift)", TKN,
           "        if nome in _POR_LETRA:", "        if nome in _POR_LETRA and not tecla.shift:"))
    add(_m("TKN39", "teclado", "o B pede a barra lateral mas o seletor continua aberto", "T3b-10: o B fecha o seletor e abre a barra lateral", TKN,
           L("            self._numero = None", "            return Resposta(True, (PedirBarraLateral(),))"), "            return Resposta(True, (PedirBarraLateral(),))"))
    add(_m("TKN40", "teclado", "o B não é consumido", "T3b-10: o B é consumido", TKN,
           "            return Resposta(True, (PedirBarraLateral(),))", "            return Resposta(False, (PedirBarraLateral(),))"))
    add(_m("TKN41", "teclado", "o B com Shift não abre a barra lateral", "T3b-3: maiúsculas ou minúsculas (e com Shift)", TKN,
           "        if nome == LETRA_DA_BARRA_LATERAL:", "        if nome == LETRA_DA_BARRA_LATERAL and not tecla.shift:"))
    add(_m("TKN42", "teclado", "a tecla errada não avisa (só repete a frase)", "T3b-3: a tecla errada traz \"Essa tecla não escolhe um tipo.\" na frente", TKN,
           "        return Resposta(True, (Dica(f\"{ERRO_DA_TECLA}  {frase_do_seletor(self._numero)}\"),))", "        return Resposta(True, (Dica(f\"{frase_do_seletor(self._numero)}\"),))"))
    add(_m("TKN43", "teclado", "a tecla errada só avisa (não repete a frase do seletor)", "T3b-3: a tecla errada repete a frase do seletor", TKN,
           "        return Resposta(True, (Dica(f\"{ERRO_DA_TECLA}  {frase_do_seletor(self._numero)}\"),))", "        return Resposta(True, (Dica(f\"{ERRO_DA_TECLA}\"),))"))
    add(_m("TKN44", "teclado", "o aviso e a frase se separam por um espaço só", "T3b-3: o aviso vai separado da frase por dois espaços", TKN,
           "        return Resposta(True, (Dica(f\"{ERRO_DA_TECLA}  {frase_do_seletor(self._numero)}\"),))", "        return Resposta(True, (Dica(f\"{ERRO_DA_TECLA} {frase_do_seletor(self._numero)}\"),))"))
    add(_m("TKN45", "teclado", "a tecla errada avisa mas não é consumida (seguiria para a tabela)", "T3b-3: as demais teclas são consumidas (a linha atual não muda)", TKN,
           "        return Resposta(True, (Dica(f\"{ERRO_DA_TECLA}  {frase_do_seletor(self._numero)}\"),))", "        return Resposta(False, (Dica(f\"{ERRO_DA_TECLA}  {frase_do_seletor(self._numero)}\"),))"))
    add(_m("TKN46", "teclado", "a tecla errada fecha o seletor", "T3b-3: a tecla errada deixa o seletor aberto", TKN,
           "        return Resposta(True, (Dica(f\"{ERRO_DA_TECLA}  {frase_do_seletor(self._numero)}\"),))", L("        numero, self._numero = self._numero, None", "        return Resposta(True, (Dica(f\"{ERRO_DA_TECLA}  {frase_do_seletor(numero)}\"),))")))
    add(_m("TKN47", "teclado", "a tecla errada não é consumida e não avisa (segue para a tabela)", "T3b-3: as demais teclas são consumidas com o aviso", TKN,
           "        return Resposta(True, (Dica(f\"{ERRO_DA_TECLA}  {frase_do_seletor(self._numero)}\"),))", "        return _NADA"))
    add(_m("TKN48", "teclado", "descartar um seletor fechado devolve um efeito de fechar", "T3b-9: descartar o que está fechado não faz nada", TKN,
           L("        if self._numero is None:", "            return _NADA", "        self._numero = None", "        return Resposta(False,"), L("        if False:", "            return _NADA", "        self._numero = None", "        return Resposta(False,")))
    add(_m("TKN49", "teclado", "o descarte diz que foi o Esc (e a frase de cancelado aparece)", "T3b-9: o descarte fecha em silêncio", TKN,
           "        return Resposta(False, (FecharSeletor(por_esc=False),))", "        return Resposta(False, (FecharSeletor(por_esc=True),))"))
    add(_m("TKN50", "teclado", "o descarte consome a tecla que o causou", "T3b-9: o descarte não consome nada", TKN,
           "        return Resposta(False, (FecharSeletor(por_esc=False),))", "        return Resposta(True, (FecharSeletor(por_esc=False),))"))
    add(_m("TKN51", "teclado", "o descarte diz que fechou mas o seletor continua aberto", "T3b-9: o descarte fecha o seletor", TKN,
           L("        self._numero = None", "        return Resposta(False, (FecharSeletor(por_esc=False),))"), "        return Resposta(False, (FecharSeletor(por_esc=False),))"))
    add(_m("TKN52", "teclado", "a ficha do comando de texto novo mantém o texto-padrão (o editor não abre vazio)", "T3b-4: o editor do texto abre vazio e o Enter vazio é recusado", TKN,
           "    return replace(ficha, texto=\"\") if ficha.tipo == InputType.TEXT else ficha", "    return ficha"))
    add(_m("TKN53", "teclado", "a ficha esvazia o texto do tipo errado", "T3b-4: só o comando de texto abre vazio", TKN,
           "    return replace(ficha, texto=\"\") if ficha.tipo == InputType.TEXT else ficha", "    return replace(ficha, texto=\"\") if ficha.tipo == InputType.KEY else ficha"))
    add(_m("TKN54", "teclado", "a ficha é a da linha anterior ao comando novo", "T3b-4: a ficha é a do comando provisório", TKN,
           L("    ficha = linha_info_de(mapa, indice)", ""), L("    ficha = linha_info_de(mapa, max(0, indice - 1))", "")))
    add(_m("TKN55", "teclado", "o número do seletor é sempre 1", "T3b-3: o número é o da linha que o comando novo teria", TKN,
           L("        \"\"\"O número da linha que o comando novo teria (o da frase), ou None se o seletor está fechado.\"\"\"", "        return self._numero"), L("        \"\"\"O número da linha que o comando novo teria (o da frase), ou None se o seletor está fechado.\"\"\"", "        return 1")))
    add(_m("TKI01", "teclado", "o comando novo entra depois da MENOR linha selecionada", "T3b-2: a regra é a do botão ＋: depois da maior linha selecionada", EDI,
           "    base = max(linhas) if linhas else ancora", "    base = min(linhas) if linhas else ancora"))
    add(_m("TKI02", "teclado", "sem seleção a âncora (a última seleção válida) é esquecida", "T3b-2: a regra é a do botão ＋: sem seleção, depois da âncora", EDI,
           "    base = max(linhas) if linhas else ancora", "    base = max(linhas) if linhas else None"))
    add(_m("TKI03", "teclado", "a linha atual 0 não vale (o comando novo cai no fim)", "T3b-2: a regra é a do botão ＋: sem âncora, depois da linha atual (a primeira também)", EDI,
           "    if base is None and linha_atual >= 0:", "    if base is None and linha_atual > 0:"))
    add(_m("TKI04", "teclado", "sem nada a conta usa o -1 da linha atual (o comando novo entra no começo)", "T3b-2: a regra é a do botão ＋: sem nada, o -1 (\"no fim\")", EDI,
           "    if base is None and linha_atual >= 0:", "    if base is None:"))
    add(_m("TKI05", "teclado", "o comando novo entra ANTES da linha selecionada", "T3b-2: a regra é a do botão ＋: depois da linha, não antes", EDI,
           "    return (int(base) + 1) if base is not None else -1", "    return int(base) if base is not None else -1"))
    add(_m("TKI06", "teclado", "sem nada o comando novo entra no começo da lista", "T3b-2: a regra é a do botão ＋: sem nada, o -1 (\"no fim\")", EDI,
           "    return (int(base) + 1) if base is not None else -1", "    return (int(base) + 1) if base is not None else 0"))

    # ---- T3b, camada 7: o Ctrl+, da janela (main_window.py) e o botão ＋ que o Insert repete (command_editor.py). Os dois são protegidos pelos
    # testes estáticos (tests/static/test_ligacao_teclado.py); o comportamento de verdade só roda com o Qt real, no Actions.
    add(_m("TKJ01", "teclado", "a ação das configurações perde o atalho Ctrl+,", "T3b-11: o Ctrl+, abre as configurações de qualquer lugar da janela", JAN,
           "self.btn_settings.setShortcut(QKeySequence('Ctrl+,')); ", ""))
    add(_m("TKJ02", "teclado", "o atalho das configurações vira Ctrl+. (a tecla do ponto)", "T3b-11: a combinação é Ctrl+,", JAN,
           "self.btn_settings.setShortcut(QKeySequence('Ctrl+,'))", "self.btn_settings.setShortcut(QKeySequence('Ctrl+.'))"))
    add(_m("TKJ03", "teclado", "o atalho Ctrl+, vai para a ação do monitor de execução em vez da das configurações", "T3b-11: o Ctrl+, é o botão ⚙ Configurações", JAN,
           L("self.btn_settings.setShortcut(QKeySequence('Ctrl+,')); self.btn_settings.triggered.connect(self._open_settings)",
             "        self.btn_monitor=toolbar.addAction('▣ Monitor de execução'); self.btn_monitor.triggered.connect(self._open_execution_monitor)"),
           L("self.btn_settings.triggered.connect(self._open_settings)",
             "        self.btn_monitor=toolbar.addAction('▣ Monitor de execução'); self.btn_monitor.setShortcut(QKeySequence('Ctrl+,')); self.btn_monitor.triggered.connect(self._open_execution_monitor)")))
    add(_m("TKJ04", "teclado", "a ação das configurações abre o monitor de execução", "T3b-11: o atalho e o botão fazem o mesmo, `_open_settings`", JAN,
           "self.btn_settings.triggered.connect(self._open_settings)", "self.btn_settings.triggered.connect(self._open_execution_monitor)"))
    add(_m("TKJ05", "teclado", "o Ctrl+, passa a ser também o atalho de Refazer (no lugar do Ctrl+Y)", "T3b-11: nenhum outro atalho do programa usa o Ctrl+,", JAN,
           "self.act_redo.setShortcut(QKeySequence('Ctrl+Y'))", "self.act_redo.setShortcut(QKeySequence('Ctrl+,'))"))
    add(_m("TKJ06", "teclado", "o botão ＋ pede sempre o fim da lista, sem a regra que o Insert também usa", "T3b-2: o botão e o Insert usam o mesmo `indice_de_insercao`", EDI,
           "        self.command_editor_requested.emit(None, self.indice_de_insercao())", "        self.command_editor_requested.emit(None, -1)"))
    add(_m("TKJ07", "teclado", "`indice_de_insercao` deixa de usar a regra pura e devolve sempre o fim", "T3b-2: a regra do botão ＋ é uma só, `indice_depois_da_selecao`", EDI,
           "        return indice_depois_da_selecao(self._selected_rows(), self._selection_anchor_row, self.table.currentRow())", "        return -1"))

    # ---- T3b, camada 7, emenda A8: o comando novo no ar não pode ser gravado, guardado no histórico nem trocado de mapa. Quatro peças: a ligação (TKL118 em
    # diante, tests/unit/test_teclado_ligacao.py), a janela do teclado (TKU, tests/unit/test_teclado_ui_a8.py), as guardas da janela principal (TKJ08 em diante,
    # tests/unit/test_janela_guarda_do_novo.py e a "catraca" estática de tests/static/test_ligacao_teclado.py) e o que o Qt de verdade mostra (Actions).
    add(_m("TKL118", "teclado", "o seletor de tipo aberto não conta como criação no ar", "A8: o seletor aberto é criação (a janela cancela antes de gravar)", TKL,
           "        return bool(self._seletor.aberto or self._novo or self._criando)", "        return bool(self._novo or self._criando)"))
    add(_m("TKL119", "teclado", "o comando novo em edição não conta como criação no ar", "A8: o comando novo em edição (com o provisório no mapa) é criação", TKL,
           "        return bool(self._seletor.aberto or self._novo or self._criando)", "        return bool(self._seletor.aberto or self._criando)"))
    # O TKL120 (tirar o `_criando` de `criando_novo`) NÃO existe: é equivalente. `_criando` só é verdadeiro junto com `_novo` (o `_pedir_novo` acende os dois de
    # uma vez e só o `_criando` apaga antes), então a conta sem ele dá sempre a mesma resposta. Ele fica na expressão por clareza e como defesa; o comportamento
    # que importa (há criação no ar dentro de `criar_novo`) é provado por `test_criando_novo_e_verdadeiro_dentro_de_criar_novo`. O número fica vago de propósito.
    add(_m("TKL121", "teclado", "toda edição em andamento (a de um comando que já existe) conta como criação no ar", "A8: a edição comum não conta: ela não põe nada no mapa", TKL,
           "        return bool(self._seletor.aberto or self._novo or self._criando)",
           "        return bool(self._seletor.aberto or self._novo or self._criando or self._controlador.estado != Estado.NAVEGANDO)"))
    add(_m("TKL122", "teclado", "a ligação retém também as teclas SEM Ctrl nem Alt durante a criação", "A8: só Ctrl/Alt + tecla são retidos (o resto é digitar)", TKL,
           L("        if not (tecla.ctrl or tecla.alt):", "            return False", "        if tecla.ctrl and tecla.nome.upper() in _DESFAZER_E_REFAZER:"),
           L("        if False:", "            return False", "        if tecla.ctrl and tecla.nome.upper() in _DESFAZER_E_REFAZER:")))
    # (T4b) o `if not (tecla.ctrl or tecla.alt):` também abre o `combinacao_chegou`, que devolve sem valor: as duas linhas (com o `return False`) ancoram o de `reter_combinacao`
    add(_m("TKL123", "teclado", "a combinação com Alt deixa de ser retida na criação", "A8: Alt + tecla também é retida", TKL,
           L("        if not (tecla.ctrl or tecla.alt):", "            return False"), L("        if not tecla.ctrl:", "            return False")))
    add(_m("TKL124", "teclado", "a combinação com Ctrl deixa de ser retida na criação (Ctrl+V colaria ao lado do provisório)", "A8: Ctrl + tecla é retida (Ctrl+V e Ctrl+X)", TKL,
           L("        if not (tecla.ctrl or tecla.alt):", "            return False"), L("        if not tecla.alt:", "            return False")))
    add(_m("TKL125", "teclado", "o Ctrl+Z e o Ctrl+Y também são retidos (a janela não os vê e a criação não é cancelada)", "A8: Ctrl+Z e Ctrl+Y seguem para a janela cancelar a criação", TKL,
           "        if tecla.ctrl and tecla.nome.upper() in _DESFAZER_E_REFAZER:", "        if False:"))
    add(_m("TKL126", "teclado", "só o Ctrl+Z segue; o Ctrl+Y é retido", "A8: Ctrl+Y também segue", TKL,
           "_DESFAZER_E_REFAZER = frozenset({\"Z\", \"Y\"})", "_DESFAZER_E_REFAZER = frozenset({\"Z\"})"))
    add(_m("TKL127", "teclado", "só o Ctrl+Y segue; o Ctrl+Z é retido", "A8: Ctrl+Z também segue", TKL,
           "_DESFAZER_E_REFAZER = frozenset({\"Z\", \"Y\"})", "_DESFAZER_E_REFAZER = frozenset({\"Y\"})"))
    add(_m("TKL128", "teclado", "Alt+Z e Alt+Y seguem como se fossem desfazer/refazer", "A8: só COM Ctrl o Z e o Y seguem; Alt+Z é uma combinação como as outras", TKL,
           "        if tecla.ctrl and tecla.nome.upper() in _DESFAZER_E_REFAZER:", "        if tecla.nome.upper() in _DESFAZER_E_REFAZER:"))
    add(_m("TKL129", "teclado", "a ligação nunca retém combinação nenhuma", "A8: Ctrl+V e Ctrl+X ficam retidos enquanto há criação", TKL,
           "        return self.criando_novo()\n\n    # ---- o que a janela conta", "        return False\n\n    # ---- o que a janela conta"))
    add(_m("TKL130", "teclado", "a ligação retém toda combinação com Ctrl/Alt, haja ou não criação no ar (Ctrl+C deixaria de copiar)", "A8: sem criação no ar nada é retido", TKL,
           "        return self.criando_novo()\n\n    # ---- o que a janela conta", "        return True\n\n    # ---- o que a janela conta"))
    add(_m("TKL131", "teclado", "`cancelar_o_novo` cancela mesmo sem criação no ar (e diz que cancelou)", "A8: sem criação no ar `cancelar_o_novo` não faz nada e devolve falso", TKL,
           L("        if not self.criando_novo():", "            return False", "        self._guardado(self._cancelando_o_novo)"),
           L("        if False:", "            return False", "        self._guardado(self._cancelando_o_novo)")))
    add(_m("TKL132", "teclado", "`cancelar_o_novo` chama o trabalho sem o `_guardado` (um erro do teclado escapa para a janela)", "T3-13/A8: nenhuma exceção escapa da ligação", TKL,
           "        self._guardado(self._cancelando_o_novo)", "        self._cancelando_o_novo()"))
    add(_m("TKL133", "teclado", "`cancelar_o_novo` cancela mas devolve falso (o Ctrl+Z desfaz o passo anterior também)", "A8: devolve verdadeiro quando havia criação", TKL,
           L("        self._guardado(self._cancelando_o_novo)", "        return True"), L("        self._guardado(self._cancelando_o_novo)", "        return False")))
    add(_m("TKL134", "teclado", "cancelar com o seletor aberto não diz que nenhum comando foi criado", "A8: o dono que ouve o cancelamento do seletor lê a frase", TKL,
           "        if no_seletor:", "        if False:"))
    add(_m("TKL135", "teclado", "a ligação olha o seletor DEPOIS de descartar (já está fechado) e não diz nada", "A8: a frase depende de o seletor estar aberto ANTES do descarte", TKL,
           L("        no_seletor = self._seletor.aberto", "        consumida = self._descartando()"), L("        consumida = self._descartando()", "        no_seletor = self._seletor.aberto")))
    add(_m("TKL136", "teclado", "a frase do cancelamento do seletor sai errada", "A8: a frase é a do cancelamento (a mesma do Esc)", TKL,
           L("        if no_seletor:", "            self._pendente = MENSAGEM_DO_CANCELAMENTO"), L("        if no_seletor:", "            self._pendente = MENSAGEM_DA_BARRA")))
    add(_m("TKL137", "teclado", "a frase do cancelamento do seletor só aparece na próxima ação (não é mostrada na hora)", "A8: a frase aparece logo", TKL,
           L("            self._pendente = MENSAGEM_DO_CANCELAMENTO", "            self._mostrar_pendente()", "        return consumida"),
           L("            self._pendente = MENSAGEM_DO_CANCELAMENTO", "            pass", "        return consumida")))

    # ---- a janela do teclado (teclado_ui.py): o registro das remoções adiadas, o `cancelar_o_novo` e o filtro das combinações
    add(_m("TKU01", "teclado", "a remoção adiada não fica registrada (o `cancelar_o_novo` não a vê)", "A8: o registro leva a termo a remoção adiada antes de gravar", TKU,
           "            self._adiados[ficha] = (provisorio, antes)", "            pass"))
    add(_m("TKU02", "teclado", "a ficha do registro se repete (a segunda remoção adiada apaga a primeira)", "A8: uma ficha por remoção adiada, que não se repete", TKU,
           "            self._proximo_adiado += 1", "            self._proximo_adiado += 0"))
    add(_m("TKU03", "teclado", "o adiamento chama `_tirar_o_provisorio` direto, sem conferir o registro (o timer esquecido tira de novo)", "A4/A8: o timer esquecido não faz nada", TKU,
           "            QTimer.singleShot(0, partial(self._tirar_o_adiado, ficha))", "            QTimer.singleShot(0, partial(self._tirar_o_provisorio, provisorio, antes))"))
    add(_m("TKU04", "teclado", "o adiamento lê a ficha sem tirá-la do registro (o registro nunca esvazia)", "A8: a ficha sai do registro quando a remoção roda", TKU,
           "        adiado = self._adiados.pop(ficha, None)", "        adiado = self._adiados.get(ficha)"))
    add(_m("TKU05", "teclado", "levar as remoções a termo não zera o registro (o timer esquecido tira de novo)", "A8: o registro é zerado, o timer esquecido não acha ficha", TKU,
           "        adiados, self._adiados = self._adiados, {}", "        adiados = dict(self._adiados)"))
    add(_m("TKU06", "teclado", "levar as remoções a termo diz que não havia nenhuma", "A8: `_tirar_os_adiados` devolve se havia remoção pendente", TKU,
           "        return bool(adiados)", "        return False"))
    add(_m("TKU07", "teclado", "`cancelar_o_novo` não leva a termo a remoção adiada (o provisório vai junto ao salvar)", "A8: o cancelamento tira o provisório do mapa na hora", TKU,
           "        return self._tirar_os_adiados() or cancelou", "        return cancelou"))
    add(_m("TKU08", "teclado", "`cancelar_o_novo` leva as remoções a termo ANTES de pedir à ligação (a que ela adia fica no mapa)", "A8: ligação primeiro, registro depois", TKU,
           L("        cancelou = self._ligacao.cancelar_o_novo()", "        return self._tirar_os_adiados() or cancelou"),
           L("        cancelou = self._tirar_os_adiados()", "        return self._ligacao.cancelar_o_novo() or cancelou")))
    add(_m("TKU09", "teclado", "`cancelar_o_novo` age com a janela do teclado desativada", "A8: desativada, a janela do teclado não cancela nada", TKU,
           "        if not self._ativo or self._ligacao is None:", "        if self._ligacao is None:"))
    add(_m("TKU10", "teclado", "um erro do teclado no `cancelar_o_novo` devolve None em vez de falso", "A8: o erro vai para o log e a resposta é falso", TKU,
           "    @_seguro(False)\n    def cancelar_o_novo(self) -> bool:", "    @_seguro()\n    def cancelar_o_novo(self) -> bool:"))
    add(_m("TKU11", "teclado", "o filtro retém as combinações também no editor de texto em linha (o Ctrl+V dele pararia)", "A8: só a TABELA retém combinações", TKU,
           "        if na_tabela and self._ligacao.reter_combinacao(tecla):", "        if self._ligacao.reter_combinacao(tecla):"))
    add(_m("TKU12", "teclado", "o filtro pergunta se retém mas deixa a combinação seguir", "A8: a combinação retida não chega à tabela", TKU,
           "            return True   # (A8)", "            return False   # (A8)"))
    add(_m("TKU13", "teclado", "o filtro não pergunta nunca se retém a combinação", "A8: Ctrl+V e Ctrl+X não chegam à tabela com a criação no ar", TKU,
           "        if na_tabela and self._ligacao.reter_combinacao(tecla):", "        if False:"))
    add(_m("TKU14", "teclado", "a remoção vinda de um aviso do Qt já não espera o laço de eventos", "A4: dentro do aviso a remoção é adiada (o clique do dono cairia na vizinha)", TKU,
           "        if self._notificando:\n            self._proximo_adiado += 1", "        if False:\n            self._proximo_adiado += 1"))
    add(_m("TKU15", "teclado", "`remover_novo` diz que não havia provisório depois de tirá-lo", "A6: devolve verdadeiro se havia provisório (tirado ou adiado)", TKU,
           L("            self._tirar_o_provisorio(provisorio, antes)", "        return True"), L("            self._tirar_o_provisorio(provisorio, antes)", "        return False")))
    add(_m("TKU16", "teclado", "o adiamento perde o `_seguro`: um erro ao tirar o provisório escapa do timer do Qt", "T3-13: nada que o Qt chama deixa uma exceção escapar", TKU,
           "    @_seguro()\n    def _tirar_o_adiado(self, ficha: int) -> None:", "    def _tirar_o_adiado(self, ficha: int) -> None:"))
    add(_m("TKU17", "teclado", "`remover_novo` esquece a seleção de antes (a próxima criação herda a antiga)", "T3b-9: a janela zera provisório e seleção de antes juntos", TKU,
           "        self._provisorio, self._selecao_antes = None, []\n        if provisorio is None:", "        self._provisorio = None\n        if provisorio is None:"))

    # ---- as guardas da janela principal (main_window.py): uma por função que grava, guarda no histórico ou troca o mapa
    add(_m("TKJ08", "teclado", "o desfazer não cancela a criação (o `_pop` põe o mapa com o provisório na pilha do refazer)", "A8: o Ctrl+Z com a criação no ar cancela", JAN,
           "    def _undo_map(self) -> None:\n        if self._cancelar_comando_novo():\n            return", "    def _undo_map(self) -> None:\n        if False:\n            return"))
    add(_m("TKJ09", "teclado", "o refazer não cancela a criação", "A8: o Ctrl+Y com a criação no ar cancela", JAN,
           "    def _redo_map(self) -> None:\n        if self._cancelar_comando_novo():\n            return", "    def _redo_map(self) -> None:\n        if False:\n            return"))
    add(_m("TKJ10", "teclado", "o desfazer cancela a criação e DESFAZ também o passo anterior", "A8: com a criação no ar o Ctrl+Z só cancela; o seguinte desfaz", JAN,
           "    def _undo_map(self) -> None:\n        if self._cancelar_comando_novo():\n            return", "    def _undo_map(self) -> None:\n        if self._cancelar_comando_novo():\n            pass"))
    add(_m("TKJ11", "teclado", "o refazer cancela a criação e REFAZ também o passo seguinte", "A8: com a criação no ar o Ctrl+Y só cancela", JAN,
           "    def _redo_map(self) -> None:\n        if self._cancelar_comando_novo():\n            return", "    def _redo_map(self) -> None:\n        if self._cancelar_comando_novo():\n            pass"))
    add(_m("TKJ12", "teclado", "editar o mapa (e guardar no histórico) com a criação no ar não a cancela", "A8: `_on_map_edited` cancela antes de gravar e guardar", JAN,
           "        self._cancelar_comando_novo()\n        # Comandos mudaram na tabela", "        pass\n        # Comandos mudaram na tabela"))
    add(_m("TKJ13", "teclado", "editar pela linha do tempo com a criação no ar não a cancela", "A8: `_on_timeline_edited` cancela antes de gravar", JAN,
           "    def _on_timeline_edited(self) -> None:\n        self._cancelar_comando_novo()", "    def _on_timeline_edited(self) -> None:\n        pass"))
    add(_m("TKJ14", "teclado", "trocar de automação com a criação no ar não a cancela (o provisório fica no mapa que saiu)", "A8b: `_on_map_selected` cancela antes de trocar o mapa", JAN,
           "    def _on_map_selected(self,current,_previous) -> None:\n        self._cancelar_comando_novo()", "    def _on_map_selected(self,current,_previous) -> None:\n        pass"))
    add(_m("TKJ15", "teclado", "a cadeia de automações troca de mapa sem cancelar a criação", "A8: `_on_chain_requested` cancela antes", JAN,
           "        self._cancelar_comando_novo()  # 25.9 (A8): trocar de mapa no meio da criação de um comando pelo teclado a cancela antes\n", "        pass\n"))
    add(_m("TKJ16", "teclado", "apagar a automação com a criação no ar não a cancela", "A8: `_delete_current_map` cancela antes", JAN,
           "    def _delete_current_map(self) -> None:\n        self._cancelar_comando_novo()", "    def _delete_current_map(self) -> None:\n        pass"))
    add(_m("TKJ17", "teclado", "configurar a automação (grava o mapa) com a criação no ar não a cancela", "A8: `_configure_current_map` cancela antes", JAN,
           "    def _configure_current_map(self) -> None:\n        self._cancelar_comando_novo()", "    def _configure_current_map(self) -> None:\n        pass"))
    add(_m("TKJ18", "teclado", "salvar com a criação no ar grava o provisório no arquivo", "A8: `_save_current_map` cancela antes de gravar", JAN,
           "    def _save_current_map(self) -> None:\n        self._cancelar_comando_novo()", "    def _save_current_map(self) -> None:\n        pass"))
    add(_m("TKJ19", "teclado", "terminar a gravação (grava o mapa) com a criação no ar não a cancela", "A8: `_finalize_recording` cancela antes", JAN,
           "        self._cancelar_comando_novo()  # 25.9 (A8): o mapa da gravação pode ser o que tem um comando novo do teclado no ar\n", "        pass\n"))
    add(_m("TKJ20", "teclado", "cancelar a gravação com a criação no ar não a cancela", "A8: `_cancel_recording` cancela antes", JAN,
           "        self._cancelar_comando_novo()  # 25.9 (A8)\n        self.recorder.cancel()", "        pass\n        self.recorder.cancel()"))
    add(_m("TKJ21", "teclado", "terminar a demonstração do tutorial (grava o mapa) com a criação no ar não a cancela", "A8: `_finish_tutorial_demo` cancela antes", JAN,
           "    def _finish_tutorial_demo(self) -> None:\n        self._cancelar_comando_novo()", "    def _finish_tutorial_demo(self) -> None:\n        pass"))
    add(_m("TKJ22", "teclado", "a troca de automação só cancela a criação depois de checar o caso sem automação", "A8: a guarda é a PRIMEIRA coisa de `_on_map_selected`", JAN,
           L("        self._cancelar_comando_novo()  # 25.9 (A8): o comando novo do teclado mora no mapa que está saindo; cancelar ANTES de trocar o mapa atual",
             "        if current is None:", "            self._current_map=None", "            return"),
           L("        if current is None:", "            self._current_map=None", "            return", "        self._cancelar_comando_novo()")))
    add(_m("TKJ23", "teclado", "a troca de automação cancela a criação só DEPOIS de apontar o mapa novo (a guarda acharia o provisório no mapa errado)", "A8b: cancelar antes de `self._current_map` mudar", JAN,
           L("        self._cancelar_comando_novo()  # 25.9 (A8): o comando novo do teclado mora no mapa que está saindo; cancelar ANTES de trocar o mapa atual",
             "        if current is None:", "            self._current_map=None", "            return",
             "        self._current_map=self.project_manager.maps.get(current.text())"),
           L("        if current is None:", "            self._current_map=None", "            return",
             "        self._current_map=self.project_manager.maps.get(current.text())", "        self._cancelar_comando_novo()")))
    add(_m("TKJ24", "teclado", "a guarda cancela mas responde sempre que não havia nada (o desfazer segue e desfaz o passo anterior)", "A8: a guarda devolve o que o teclado diz", JAN,
           "        return bool(teclado is not None and teclado.cancelar_o_novo())", "        return bool(teclado is not None and teclado.cancelar_o_novo() and False)"))
    add(_m("TKJ25", "teclado", "a guarda exige que o teclado exista (falha na janela sem teclado ou no meio do `__init__`)", "A8: a guarda funciona sem `self.teclado`", JAN,
           "        teclado = getattr(self, \"teclado\", None)", "        teclado = self.teclado"))
    add(_m("TKJ26", "teclado", "a guarda pede ao teclado que REMOVA o comando novo em vez de cancelar a criação", "A8: a guarda chama `cancelar_o_novo` (a ligação limpa o estado e a dica)", JAN,
           "        return bool(teclado is not None and teclado.cancelar_o_novo())", "        return bool(teclado is not None and teclado.remover_novo())"))
    add(_m("TKJ27", "teclado", "a guarda devolve o contrário do que o teclado diz", "A8: verdadeiro = havia criação no ar", JAN,
           "        return bool(teclado is not None and teclado.cancelar_o_novo())", "        return not bool(teclado is not None and teclado.cancelar_o_novo())"))

    # ---- T4a: as guias das Configurações pelo teclado (teclado_foco.py, tests/unit/test_teclado_foco.py). A faixa de guias é uma parada só de Tab: ← e → andam
    # para a anterior e a seguinte (sem dar a volta), Home e End vão aos extremos, ↓ entra na página, e só valem sem Ctrl, Shift nem Alt.
    add(_m("TKF01", "teclado", "← vai para a guia seguinte em vez da anterior", "T4a-6: ← anda para a guia anterior", TKF,
           "        return TrocarDeGuia(max(atual - 1, 0))", "        return TrocarDeGuia(min(atual + 1, total - 1))"))
    add(_m("TKF02", "teclado", "→ vai para a guia anterior em vez da seguinte", "T4a-6: → anda para a guia seguinte", TKF,
           "        return TrocarDeGuia(min(atual + 1, total - 1))", "        return TrocarDeGuia(max(atual - 1, 0))"))
    add(_m("TKF03", "teclado", "← dá a volta: da primeira guia vai para a última", "T4a-6: ← não dá a volta (a primeira guia fica na primeira)", TKF,
           "        return TrocarDeGuia(max(atual - 1, 0))", "        return TrocarDeGuia((atual - 1) % total)"))
    add(_m("TKF04", "teclado", "→ dá a volta: da última guia vai para a primeira", "T4a-6: → não dá a volta (a última guia fica na última)", TKF,
           "        return TrocarDeGuia(min(atual + 1, total - 1))", "        return TrocarDeGuia((atual + 1) % total)"))
    add(_m("TKF05", "teclado", "← anda duas guias de uma vez", "T4a-6: ← anda uma guia por toque", TKF,
           "        return TrocarDeGuia(max(atual - 1, 0))", "        return TrocarDeGuia(max(atual - 2, 0))"))
    add(_m("TKF06", "teclado", "→ anda duas guias de uma vez", "T4a-6: → anda uma guia por toque", TKF,
           "        return TrocarDeGuia(min(atual + 1, total - 1))", "        return TrocarDeGuia(min(atual + 2, total - 1))"))
    add(_m("TKF07", "teclado", "← no extremo não é consumida (a tecla vaza e rola a página)", "T4a-6: no extremo a tecla é consumida e a guia fica onde está", TKF,
           "        return TrocarDeGuia(max(atual - 1, 0))", "        return TrocarDeGuia(atual - 1) if atual > 0 else None"))
    add(_m("TKF08", "teclado", "→ no extremo não é consumida (a tecla vaza e rola a página)", "T4a-6: no extremo a tecla é consumida e a guia fica onde está", TKF,
           "        return TrocarDeGuia(min(atual + 1, total - 1))", "        return TrocarDeGuia(atual + 1) if atual < total - 1 else None"))
    add(_m("TKF09", "teclado", "Home vai para a segunda guia", "T4a-6: Home vai para a primeira guia", TKF,
           "        return TrocarDeGuia(0)", "        return TrocarDeGuia(1)"))
    add(_m("TKF10", "teclado", "Home não sai da guia atual", "T4a-6: Home vai para a primeira guia, de qualquer posição", TKF,
           "        return TrocarDeGuia(0)", "        return TrocarDeGuia(atual)"))
    add(_m("TKF11", "teclado", "End vai para a penúltima guia", "T4a-6: End vai para a última guia", TKF,
           "    return TrocarDeGuia(total - 1)", "    return TrocarDeGuia(total - 2)"))
    add(_m("TKF12", "teclado", "End passa do fim (o índice é o total de guias)", "T4a-6: o índice nunca sai da faixa", TKF,
           "    return TrocarDeGuia(total - 1)", "    return TrocarDeGuia(total)"))
    add(_m("TKF13", "teclado", "End vai para a primeira guia", "T4a-6: End vai para a última guia", TKF,
           "    return TrocarDeGuia(total - 1)", "    return TrocarDeGuia(0)"))
    add(_m("TKF14", "teclado", "o ↓ não entra na página (cai no ramo do End e vai para a última guia)", "T4a-6: ↓ entra na página", TKF,
           L("    if nome == TECLA_ENTRAR:", "        return EntrarNaPagina()", "    atual = min(max(atual, 0), total - 1)"), "    atual = min(max(atual, 0), total - 1)"))
    add(_m("TKF15", "teclado", "o ↓ não é da faixa (a tecla segue para a janela)", "T4a-6: ↓ entra na página e é consumido", TKF,
           "        return EntrarNaPagina()", "        return None"))
    add(_m("TKF16", "teclado", "o ↓ só entra na página quando há mais de uma guia", "T4a-6: ↓ entra na página, com qualquer número de guias", TKF,
           "    if nome == TECLA_ENTRAR:", "    if nome == TECLA_ENTRAR and total > 1:"))
    add(_m("TKF17", "teclado", "o Ctrl não é conferido (Ctrl+← e companhia trocam de guia)", "T4a-6: com modificador a tecla não é da faixa", TKF,
           "    if total <= 0 or tecla.ctrl or tecla.shift or tecla.alt:", "    if total <= 0 or tecla.shift or tecla.alt:"))
    add(_m("TKF18", "teclado", "o Shift não é conferido (Shift+End e companhia trocam de guia)", "T4a-6: com modificador a tecla não é da faixa", TKF,
           "    if total <= 0 or tecla.ctrl or tecla.shift or tecla.alt:", "    if total <= 0 or tecla.ctrl or tecla.alt:"))
    add(_m("TKF19", "teclado", "o Alt não é conferido (Alt+← e companhia trocam de guia)", "T4a-6: com modificador a tecla não é da faixa", TKF,
           "    if total <= 0 or tecla.ctrl or tecla.shift or tecla.alt:", "    if total <= 0 or tecla.ctrl or tecla.shift:"))
    add(_m("TKF20", "teclado", "sem guias o total não é conferido (o ↓ entra numa página que não existe)", "T4a-6: sem guias nenhuma tecla age", TKF,
           "    if total <= 0 or tecla.ctrl or tecla.shift or tecla.alt:", "    if tecla.ctrl or tecla.shift or tecla.alt:"))
    add(_m("TKF21", "teclado", "com zero guias a tecla ainda age (o limite vira total < 0)", "T4a-6: sem guias (total 0) nenhuma tecla age", TKF,
           "    if total <= 0 or tecla.ctrl or tecla.shift or tecla.alt:", "    if total < 0 or tecla.ctrl or tecla.shift or tecla.alt:"))
    add(_m("TKF22", "teclado", "uma posição atual fora da faixa não é corrigida", "T4a-6: a posição atual fora da faixa conta como o extremo mais próximo", TKF,
           L("    atual = min(max(atual, 0), total - 1)", "    if nome == TECLA_ANTERIOR:"), "    if nome == TECLA_ANTERIOR:"))
    add(_m("TKF23", "teclado", "uma posição atual além da última não é corrigida", "T4a-6: a posição atual fora da faixa conta como o extremo mais próximo", TKF,
           "    atual = min(max(atual, 0), total - 1)", "    atual = max(atual, 0)"))
    add(_m("TKF24", "teclado", "uma posição atual negativa não é corrigida", "T4a-6: a posição atual fora da faixa conta como o extremo mais próximo", TKF,
           "    atual = min(max(atual, 0), total - 1)", "    atual = min(atual, total - 1)"))
    add(_m("TKF25", "teclado", "uma tecla que não é da faixa age como o End (a lista de teclas não é conferida)", "T4a-6: só as cinco teclas da faixa agem; as demais seguem para a janela", TKF,
           L("    if nome not in TECLAS_DA_FAIXA:", "        return None", "    if nome == TECLA_ENTRAR:"), "    if nome == TECLA_ENTRAR:"))
    add(_m("TKF26", "teclado", "a lista de teclas da faixa perde o Home", "T4a-6: as teclas da faixa são ←, →, Home, End e ↓", TKF,
           "TECLAS_DA_FAIXA = (TECLA_ANTERIOR, TECLA_SEGUINTE, TECLA_PRIMEIRA, TECLA_ULTIMA, TECLA_ENTRAR)", "TECLAS_DA_FAIXA = (TECLA_ANTERIOR, TECLA_SEGUINTE, TECLA_ULTIMA, TECLA_ENTRAR)"))
    add(_m("TKF27", "teclado", "a lista de teclas da faixa ganha o ↑ (que cairia no ramo do End)", "T4a-6: as teclas da faixa são ←, →, Home, End e ↓ (o ↑ segue para a janela)", TKF,
           "TECLAS_DA_FAIXA = (TECLA_ANTERIOR, TECLA_SEGUINTE, TECLA_PRIMEIRA, TECLA_ULTIMA, TECLA_ENTRAR)", "TECLAS_DA_FAIXA = (TECLA_ANTERIOR, TECLA_SEGUINTE, TECLA_PRIMEIRA, TECLA_ULTIMA, TECLA_ENTRAR, \"UP\")"))
    add(_m("TKF28", "teclado", "a faixa usa o Tab no lugar do ↓ para entrar na página", "T4a-6: ↓ entra na página; o Tab segue a ordem de foco do Qt", TKF,
           "= \"LEFT\", \"RIGHT\", \"HOME\", \"END\", \"DOWN\"", "= \"LEFT\", \"RIGHT\", \"HOME\", \"END\", \"TAB\""))
    add(_m("TKF29", "teclado", "a faixa usa Page Up e Page Down no lugar das setas ← e →", "T4a-6: ← e → andam entre as guias", TKF,
           "= \"LEFT\", \"RIGHT\", \"HOME\", \"END\", \"DOWN\"", "= \"PAGEUP\", \"PAGEDOWN\", \"HOME\", \"END\", \"DOWN\""))
    add(_m("TKF30", "teclado", "a troca de guia deixa de ser um valor imutável", "T4a-6: o resultado é um valor imutável e comparável", TKF,
           L("@dataclasses.dataclass(frozen=True)", "class TrocarDeGuia:"), L("@dataclasses.dataclass", "class TrocarDeGuia:")))
    add(_m("TKF31", "teclado", "a entrada na página deixa de ser um valor imutável (e deixa de caber num conjunto)", "T4a-6: o resultado é um valor imutável e comparável", TKF,
           L("@dataclasses.dataclass(frozen=True)", "class EntrarNaPagina:"), L("@dataclasses.dataclass", "class EntrarNaPagina:")))
    add(_m("TKF32", "teclado", "o módulo passa a importar o Qt (a regra deixa de rodar sem o PySide6)", "T4a-9: a regra pura não depende do Qt", TKF,
           "import dataclasses\n", "import dataclasses\n\nfrom PySide6 import QtCore  # noqa: F401\n"))

    # ---- T4a (25.9): a parte com Qt do Tab e do foco (teclado_foco_ui.py), provada sem o Qt de verdade por tests/unit/test_teclado_foco_ui_regras.py (os
    # widgets são de mentira e o módulo é chamado como função solta), e a ligação dela na janela principal e nas Configurações (tests/static/test_ligacao_foco.py).
    # ---- o que nunca deixa uma exceção sair do Qt (_registrar, _seguro) e as perguntas ao widget (_vivo, a política de foco, o procurador)
    add(_m("TFU01", "teclado", "a linha de erro do log perde o marcador `erro=` (a conferência dos testes de janela não a reconheceria mais)",
           "T4a-9: toda exceção vai para o log de execução como `TECLADO_FOCO erro=<tipo>: <mensagem> onde=<função>`", TFU,
           'f"TECLADO_FOCO erro={type(erro).__name__}: {erro} onde={onde}"', 'f"TECLADO_FOCO falha={type(erro).__name__}: {erro} onde={onde}"'))
    add(_m("TFU02", "teclado", "a exceção de um slot ou filtro some sem ir para o log", "T4a-9: o erro de um slot do Qt é registrado, nunca engolido calado", TFU,
           L("                _registrar(funcao.__name__, erro)", ""), ""))
    add(_m("TFU03", "teclado", "o valor que sai no lugar da exceção deixa de ser o do decorador (sempre None)", "T4a-9: cada peça devolve o seu valor seguro quando falha (o filtro, False; a pergunta do foco, True)", TFU,
           "                return padrao", "                return None"))
    add(_m("TFU04", "teclado", "o decorador só segura o RuntimeError (qualquer outro erro escapa para o Qt)", "T4a-9: nenhuma exceção sai de um slot ou filtro do Qt", TFU,
           "            except Exception as erro:", "            except RuntimeError as erro:"))
    add(_m("TFU05", "teclado", "o log diz sempre `embrulho` no lugar do nome da função que falhou", "T4a-9: o log diz ONDE falhou", TFU,
           "                _registrar(funcao.__name__, erro)", '                _registrar("embrulho", erro)'))
    add(_m("TFU06", "teclado", "um widget None conta como vivo", "T4a-8: o pedido adiado confere que o painel ainda existe", TFU,
           L("    if widget is None:", "        return False"), L("    if widget is None:", "        return True")))
    add(_m("TFU07", "teclado", "um widget já destruído (RuntimeError ao perguntar o nome) conta como vivo", "T4a-8: a barra pode fechar antes de o pedido adiado rodar", TFU,
           L("    except RuntimeError:", "        return False"), L("    except RuntimeError:", "        return True")))
    add(_m("TFU08", "teclado", "o RuntimeError de um widget destruído deixa de ser tratado (escapa)", "T4a-8: a barra pode fechar antes de o pedido adiado rodar", TFU,
           "    except RuntimeError:", "    except ValueError:"))
    add(_m("TFU09", "teclado", "a pergunta ao objeto de C++ some (um widget destruído nunca é notado)", "T4a-8: a barra pode fechar antes de o pedido adiado rodar", TFU,
           "        widget.objectName()", "        pass"))
    add(_m("TFU10", "teclado", "a política de foco é lida com int() direto (um enum do PySide6 novo que não é inteiro estoura)", "T4a-7: a política de foco como número, qualquer que seja a forma do enum", TFU,
           '    return int(getattr(politica, "value", politica))', "    return int(politica)"))
    add(_m("TFU11", "teclado", "a política de foco é lida só por `.value` (um número simples estoura)", "T4a-7: a política de foco como número, qualquer que seja a forma do enum", TFU,
           '    return int(getattr(politica, "value", politica))', "    return int(politica.value)"))
    add(_m("TFU12", "teclado", "a política só de Tab (1) deixa de contar como foco", "T4a-2 e T4a-7: o que só aceita o Tab também é uma parada", TFU,
           "    return _numero_da_politica(widget) != 0", "    return _numero_da_politica(widget) > 1"))
    add(_m("TFU13", "teclado", "o procurador de foco só é seguido um passo (o laço vira um `if`)", "T4a-7: o procurador MAIS FUNDO é quem recebe o foco", TFU,
           "    while procurador is not None and procurador.focusProxy() is not None:", "    if procurador is not None and procurador.focusProxy() is not None:"))
    add(_m("TFU14", "teclado", "o widget sem procurador passa a ter a si mesmo como procurador (o Qt diz que ele é ancestral de si)", "T4a-7: só o widget com procurador de verdade entra na regra do composto", TFU,
           L("        procurador = procurador.focusProxy()", "    return procurador"),
           L("        procurador = procurador.focusProxy()", "    return procurador if procurador is not None else widget")))
    # ---- a parada de Tab
    add(_m("TFU15", "teclado", "o widget desabilitado passa a ser parada de Tab", "T4a-7: o Tab pula o que está desabilitado", TFU,
           "    if widget is None or not widget.isEnabled():", "    if widget is None:"))
    add(_m("TFU16", "teclado", "o widget None deixa de ser tratado (estoura em vez de dizer que não é parada)", "T4a-7: um widget ausente nunca é parada", TFU,
           "    if widget is None or not widget.isEnabled():", "    if not widget.isEnabled():"))
    add(_m("TFU17", "teclado", "a política lida é a do próprio widget, mesmo quando outro recebe o foco por ele (a caixa numérica deixa de ser parada)", "T4a-7: quem recebe o foco é o procurador, e a caixa numérica É uma parada", TFU,
           '    if not _numero_da_politica(widget if procurador is None else procurador) & int(getattr(Qt.TabFocus, "value", Qt.TabFocus)):',
           '    if not _numero_da_politica(widget) & int(getattr(Qt.TabFocus, "value", Qt.TabFocus)):'))
    add(_m("TFU18", "teclado", "qualquer política de foco passa a ser parada de Tab (as guias que só aceitam clique também)", "T4a-6: só a guia atual é parada de Tab; as outras só aceitam clique", TFU,
           '    if not _numero_da_politica(widget if procurador is None else procurador) & int(getattr(Qt.TabFocus, "value", Qt.TabFocus)):',
           "    if not _numero_da_politica(widget if procurador is None else procurador):"))
    add(_m("TFU19", "teclado", "a parada de Tab confere o bit do clique no lugar do bit do Tab (o botão só de Tab deixa de ser parada)", "T4a-2: o botão da barra do alto é parada de Tab e só de Tab", TFU,
           '    if not _numero_da_politica(widget if procurador is None else procurador) & int(getattr(Qt.TabFocus, "value", Qt.TabFocus)):',
           '    if not _numero_da_politica(widget if procurador is None else procurador) & int(getattr(Qt.ClickFocus, "value", Qt.ClickFocus)):'))
    add(_m("TFU20", "teclado", "a janela de rolagem cujo procurador é a área (um ancestral dela) passa a ser parada, e a área também", "T4a-7: o que o Qt pula, indo para a frente, também não conta aqui", TFU,
           L("    if procurador is not None and procurador.isAncestorOf(widget):", "        return False", ""), ""))
    add(_m("TFU21", "teclado", "a regra do procurador ancestral olha o lado errado (o composto é que passa a ser pulado)", "T4a-7: a caixa numérica é parada; só o widget cujo substituto é um ancestral dele não é", TFU,
           "    if procurador is not None and procurador.isAncestorOf(widget):", "    if procurador is not None and widget.isAncestorOf(procurador):"))
    add(_m("TFU22", "teclado", "com `dentro_de`, a visibilidade volta a ser a plena (o painel ainda não mostrado não tem paradas)", "T4a-8: o que ainda não foi mostrado, mas não foi escondido de propósito, conta", TFU,
           "    return widget.isVisibleTo(dentro_de) if dentro_de is not None else widget.isVisible()", "    return widget.isVisible()"))
    add(_m("TFU23", "teclado", "a visibilidade deixa de ser conferida (o widget escondido é parada de Tab)", "T4a-7: o Tab pula o que está escondido", TFU,
           "    return widget.isVisibleTo(dentro_de) if dentro_de is not None else widget.isVisible()", "    return True"))
    # ---- os campos de uma página na ordem do layout
    add(_m("TFU24", "teclado", "os layouts aninhados deixam de ser percorridos", "T4a-7: a ordem é a do layout (linhas dentro de colunas)", TFU,
           L("            elif item is not None and item.layout() is not None:", "                do_layout(item.layout())"),
           L("            elif False:", "                do_layout(item.layout())")))
    add(_m("TFU25", "teclado", "o layout próprio de um contêiner (a caixa de grupo) deixa de ser percorrido", "T4a-7: um contêiner dá os campos dele na posição em que está", TFU,
           L("        layout = widget.layout()", "        if layout is not None:", "            do_layout(layout)"), L("        layout = widget.layout()", "        if False:", "            do_layout(layout)")))
    add(_m("TFU26", "teclado", "a própria raiz, quando tem foco, deixa de entrar na lista", "T4a-7: os widgets de `raiz` e ela mesma, se for um", TFU,
           L("        if _tem_foco(widget):", "            achados.append(widget)"), L("        if _tem_foco(widget) and widget is not raiz:", "            achados.append(widget)")))
    add(_m("TFU27", "teclado", "os campos saem na ordem inversa", "T4a-7: a ordem em que o layout os mostra", TFU,
           "            achados.append(widget)", "            achados.insert(0, widget)"))
    add(_m("TFU28", "teclado", "os widgets sem foco (rótulos) também entram na lista", "T4a-7: só os que podem ter foco", TFU,
           L("        if _tem_foco(widget):", "            achados.append(widget)"), L("        if True:", "            achados.append(widget)")))
    add(_m("TFU29", "teclado", "o último item de cada layout é esquecido", "T4a-7: todos os campos da página", TFU,
           "        for indice in range(layout.count()):", "        for indice in range(layout.count() - 1):"))
    add(_m("TFU30", "teclado", "um item de layout ausente (itemAt devolve None) estoura em vez de ser pulado", "T4a-9: nenhuma exceção sai de um slot do Qt", TFU,
           "            filho = item.widget() if item is not None else None", "            filho = item.widget()"))
    add(_m("TFU31", "teclado", "o contêiner que tem foco vem depois dos campos de dentro dele", "T4a-7: um contêiner dá os dele na posição em que está (ele primeiro)", TFU,
           L("        if _tem_foco(widget):", "            achados.append(widget)", "        layout = widget.layout()", "        if layout is not None:", "            do_layout(layout)"),
           L("        layout = widget.layout()", "        if layout is not None:", "            do_layout(layout)", "        if _tem_foco(widget):", "            achados.append(widget)")))
    # ---- a primeira parada de um painel
    add(_m("TFU32", "teclado", "a primeira parada deixa de ter de estar DENTRO do painel (o foco inicial cairia na barra do alto)", "T4a-8: o foco inicial é o primeiro da corrente de foco dentro do painel", TFU,
           "        if painel.isAncestorOf(visto) and _e_parada_de_tab(visto, painel):", "        if _e_parada_de_tab(visto, painel):"))
    add(_m("TFU33", "teclado", "a primeira parada deixa de ser conferida como parada de Tab (qualquer widget do painel serve)", "T4a-8: o primeiro widget em que o Tab para", TFU,
           "        if painel.isAncestorOf(visto) and _e_parada_de_tab(visto, painel):", "        if painel.isAncestorOf(visto):"))
    add(_m("TFU34", "teclado", "a busca começa no próprio painel em vez de no seguinte da corrente", "T4a-8: o primeiro widget DENTRO do painel, na ordem da corrente", TFU,
           "    visto = painel.nextInFocusChain()", "    visto = painel"))
    add(_m("TFU35", "teclado", "o limite de passos da corrente cai para 3 (o painel com mais de 3 widgets antes da parada fica sem foco inicial)", "T4a-8: a busca anda quanto a corrente pedir", TFU,
           "_MAX_PASSOS_DA_CORRENTE = 5000", "_MAX_PASSOS_DA_CORRENTE = 3"))
    # ---- a barra do alto: trazer o botão para a vista
    add(_m("TFU36", "teclado", "a área rolável da própria área conta (a área do widget é ele mesmo)", "T4a-2: a área rolável MAIS PRÓXIMA que guarda o widget (acima dele)", TFU,
           "    pai = widget.parentWidget()", "    pai = widget"))
    add(_m("TFU37", "teclado", "a área rolável é sempre o pai direto (não se sobe até achar uma)", "T4a-2: a área rolável mais próxima, em qualquer profundidade", TFU,
           "    while pai is not None and not isinstance(pai, QScrollArea):", "    while False:"))
    add(_m("TFU38", "teclado", "a rolagem usa as folgas padrão do Qt (50 px nos dois eixos) no lugar das da barra", "T4a-2: o botão que ganha o foco é trazido para a vista, só na horizontal, com 12 px de folga", TFU,
           "        area.ensureWidgetVisible(widget, MARGEM_DA_BARRA, 0)", "        area.ensureWidgetVisible(widget)"))
    add(_m("TFU39", "teclado", "a folga da barra cai para 0 px (o botão fica colado na borda)", "T4a-2: 12 px de folga", TFU,
           "MARGEM_DA_BARRA = 12", "MARGEM_DA_BARRA = 0"))
    add(_m("TFU40", "teclado", "o widget que tem área rolável não rola nada (a conferência está invertida)", "T4a-2: o botão que ganha o foco é trazido para a vista", TFU,
           L("    if area is not None:", "        area.ensureWidgetVisible(widget, MARGEM_DA_BARRA, 0)"), L("    if area is None:", "        area.ensureWidgetVisible(widget, MARGEM_DA_BARRA, 0)")))
    add(_m("TFU41", "teclado", "o filtro da barra rola quando o botão PERDE o foco, e não quando ganha", "T4a-2: o botão que ganha o foco vem para a vista, de onde o foco tenha vindo", TFU,
           "        if evento.type() == QEvent.FocusIn:", "        if evento.type() == QEvent.FocusOut:"))
    add(_m("TFU42", "teclado", "o filtro da barra consome o evento de foco (o botão nunca o recebe)", "T4a-2: o filtro só observa, nunca consome o evento", TFU,
           L("            _trazer_para_a_vista(objeto)", "        return False"), L("            _trazer_para_a_vista(objeto)", "        return True")))
    add(_m("TFU43", "teclado", "um erro no filtro da barra consome o evento de foco", "T4a-9: o erro de um filtro nunca engole o evento", TFU,
           L("    @_seguro(False)", "    def eventFilter(self, objeto, evento) -> bool:  # noqa: N802 - nome do Qt", "        if evento.type() == QEvent.FocusIn:"),
           L("    @_seguro(True)", "    def eventFilter(self, objeto, evento) -> bool:  # noqa: N802 - nome do Qt", "        if evento.type() == QEvent.FocusIn:")))
    add(_m("TFU44", "teclado", "a faixa rolável da barra do alto continua com foco (uma parada de Tab vazia)", "T4a-2 e T4a-3: a faixa que guarda os botões perde o foco", TFU,
           "    faixa.setFocusPolicy(Qt.NoFocus)", "    pass"))
    add(_m("TFU45", "teclado", "o botão da barra do alto passa a ter foco também por clique (o clique tira o foco da lista)", "T4a-2: o botão é parada de Tab e SÓ de Tab", TFU,
           "            botao.setFocusPolicy(Qt.TabFocus)", "            botao.setFocusPolicy(Qt.StrongFocus)"))
    add(_m("TFU46", "teclado", "o filtro que traz o botão para a vista não é instalado", "T4a-2: o botão que ganha o foco é trazido para a vista", TFU,
           "            botao.installEventFilter(trazer)", "            pass"))
    add(_m("TFU47", "teclado", "tudo o que a barra guarda (os separadores também) vira parada de Tab", "T4a-2: só os botões da barra são paradas", TFU,
           "        if isinstance(botao, QToolButton):", "        if botao is not None:"))
    add(_m("TFU48", "teclado", "o filtro da barra nasce sem pai (o Python o apaga ao sair da função e ele deixa de filtrar)", "T4a-2: o filtro mora com a faixa", TFU,
           "    trazer = _TrazerAoFocar(faixa)", "    trazer = _TrazerAoFocar()"))
    add(_m("TFU49", "teclado", "só o primeiro botão da barra é preparado", "T4a-2: todos os botões da barra do alto", TFU,
           "    for acao in barra.actions():", "    for acao in barra.actions()[:1]:"))
    # ---- o Enter nos botões
    add(_m("TFU50", "teclado", "o Enter age ao SOLTAR a tecla, e não ao apertar", "T4a-4: o Enter aciona o botão ao apertar, uma vez", TFU,
           "        if evento.type() != QEvent.KeyPress or evento.key() not in (Qt.Key_Return, Qt.Key_Enter):", "        if evento.type() != QEvent.KeyRelease or evento.key() not in (Qt.Key_Return, Qt.Key_Enter):"))
    add(_m("TFU51", "teclado", "o Enter do teclado numérico deixa de acionar o botão", "T4a-4: o Enter da letra e o do teclado numérico", TFU,
           "not in (Qt.Key_Return, Qt.Key_Enter):", "not in (Qt.Key_Return,):"))
    add(_m("TFU52", "teclado", "o Enter da letra deixa de acionar o botão", "T4a-4: o Enter da letra e o do teclado numérico", TFU,
           "not in (Qt.Key_Return, Qt.Key_Enter):", "not in (Qt.Key_Enter,):"))
    add(_m("TFU53", "teclado", "o botão de ferramentas (a barra do alto) deixa de ser acionado pelo Enter", "T4a-4: o Enter aciona o QPushButton e o QToolButton", TFU,
           "        if not isinstance(objeto, (QPushButton, QToolButton)):", "        if not isinstance(objeto, QPushButton):"))
    add(_m("TFU54", "teclado", "o botão comum deixa de ser acionado pelo Enter", "T4a-4: o Enter aciona o QPushButton e o QToolButton", TFU,
           "        if not isinstance(objeto, (QPushButton, QToolButton)):", "        if not isinstance(objeto, QToolButton):"))
    add(_m("TFU55", "teclado", "o Enter passa a acionar qualquer widget que tenha `click` (a caixa de marcar também)", "T4a-4: a caixa de marcar e o campo de texto seguem as regras deles", TFU,
           "        if not isinstance(objeto, (QPushButton, QToolButton)):", "        if False:"))
    add(_m("TFU56", "teclado", "Ctrl+Enter deixa de ficar fora do filtro (aciona o botão)", "T4a-4: Ctrl, Shift, Alt e Meta com o Enter são de outros comandos", TFU,
           "(Qt.ControlModifier | Qt.ShiftModifier | Qt.AltModifier | Qt.MetaModifier)", "(Qt.ShiftModifier | Qt.AltModifier | Qt.MetaModifier)"))
    add(_m("TFU57", "teclado", "Shift+Enter deixa de ficar fora do filtro (aciona o botão)", "T4a-4: Ctrl, Shift, Alt e Meta com o Enter são de outros comandos", TFU,
           "(Qt.ControlModifier | Qt.ShiftModifier | Qt.AltModifier | Qt.MetaModifier)", "(Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier)"))
    add(_m("TFU58", "teclado", "Alt+Enter deixa de ficar fora do filtro (aciona o botão)", "T4a-4: Ctrl, Shift, Alt e Meta com o Enter são de outros comandos", TFU,
           "(Qt.ControlModifier | Qt.ShiftModifier | Qt.AltModifier | Qt.MetaModifier)", "(Qt.ControlModifier | Qt.ShiftModifier | Qt.MetaModifier)"))
    add(_m("TFU59", "teclado", "Meta+Enter deixa de ficar fora do filtro (aciona o botão)", "T4a-4: Ctrl, Shift, Alt e Meta com o Enter são de outros comandos", TFU,
           "(Qt.ControlModifier | Qt.ShiftModifier | Qt.AltModifier | Qt.MetaModifier)", "(Qt.ControlModifier | Qt.ShiftModifier | Qt.AltModifier)"))
    add(_m("TFU60", "teclado", "o botão de qualquer outra janela (um diálogo) também é acionado pelo filtro (clicaria duas vezes)", "T4a-4: só a janela principal; o botão de um diálogo já clica com o Enter", TFU,
           "        if objeto.window() is not self._janela:", "        if False:"))
    add(_m("TFU61", "teclado", "a repetição do Enter segurado passa para o Qt (o filtro não a consome)", "T4a-4: o Enter segurado é consumido sem clicar", TFU,
           L("        if evento.isAutoRepeat():", "            return True"), L("        if evento.isAutoRepeat():", "            return False")))
    add(_m("TFU62", "teclado", "o Enter segurado clica a cada repetição", "T4a-4: segurar a tecla não repete a ação", TFU,
           L("        if evento.isAutoRepeat():", "            return True", ""), ""))
    add(_m("TFU63", "teclado", "o filtro clica mas NÃO consome o Enter (o botão do diálogo embutido clicaria de novo)", "T4a-4: ao clicar, consome a tecla", TFU,
           L("        objeto.click()", "        return True"), L("        objeto.click()", "        return False")))
    add(_m("TFU64", "teclado", "o filtro clica duas vezes", "T4a-4: o Enter aciona o botão UMA vez", TFU,
           L("        objeto.click()", ""), L("        objeto.click()", "        objeto.click()", "")))
    add(_m("TFU65", "teclado", "um erro no filtro de Enter consome a tecla (o aplicativo inteiro deixaria de receber o Enter)", "T4a-9: o erro de um filtro nunca engole a tecla", TFU,
           L("    @_seguro(False)", "    def eventFilter(self, objeto, evento) -> bool:  # noqa: N802 - nome do Qt", "        if evento.type() != QEvent.KeyPress or evento.key() not in"),
           L("    @_seguro(True)", "    def eventFilter(self, objeto, evento) -> bool:  # noqa: N802 - nome do Qt", "        if evento.type() != QEvent.KeyPress or evento.key() not in")))
    add(_m("TFU66", "teclado", "o filtro de Enter abre um laço de eventos aninhado depois de clicar", "T4a-9: nada daqui abre um laço aninhado (`exec`), que reentraria no filtro", TFU,
           L("        objeto.click()", ""), L("        objeto.click()", "        QApplication.exec()", "")))
    add(_m("TFU67", "teclado", "o filtro de Enter é instalado na janela, e não no aplicativo (não vê a tecla dos botões)", "T4a-4: o filtro é do APLICATIVO", TFU,
           "    QApplication.instance().installEventFilter(filtro)", "    janela.installEventFilter(filtro)"))
    add(_m("TFU68", "teclado", "a janela deixa de guardar o filtro de Enter (os testes não o alcançam)", "T4a-4: o filtro fica guardado em `janela._filtro_de_enter`", TFU,
           "    janela._filtro_de_enter = filtro", "    pass"))
    add(_m("TFU69", "teclado", "a instalação do filtro de Enter não devolve o filtro", "T4a-4: `instalar_enter_nos_botoes` devolve o filtro", TFU,
           L("    janela._filtro_de_enter = filtro", "    return filtro"), L("    janela._filtro_de_enter = filtro", "    return None")))
    add(_m("TFU70", "teclado", "a instalação sem aplicativo devolve False no lugar de None", "T4a-9: a peça que falha devolve o valor dela (None)", TFU,
           L("@_seguro(None)", "def instalar_enter_nos_botoes(janela):"), L("@_seguro(False)", "def instalar_enter_nos_botoes(janela):")))
    # ---- as guias das Configurações
    add(_m("TFU71", "teclado", "o filtro das guias age em qualquer objeto, não só nos botões da faixa", "T4a-6: as setas valem só nos botões da faixa de guias", TFU,
           "        if evento.type() != QEvent.KeyPress or not any(objeto is botao for botao in self._botoes):", "        if evento.type() != QEvent.KeyPress:"))
    add(_m("TFU72", "teclado", "o filtro das guias trata também o soltar da tecla (a guia andaria duas vezes)", "T4a-6: a seta age ao apertar, uma vez", TFU,
           "        if evento.type() != QEvent.KeyPress or not any(objeto is botao for botao in self._botoes):", "        if not any(objeto is botao for botao in self._botoes):"))
    add(_m("TFU73", "teclado", "a regra das guias recebe sempre a guia 0 como atual", "T4a-6: ← e → andam a partir da guia atual", TFU,
           "acao_da_guia(self._tradutor.traduzir(evento), self._guias.currentIndex(), len(self._botoes))", "acao_da_guia(self._tradutor.traduzir(evento), 0, len(self._botoes))"))
    add(_m("TFU74", "teclado", "a regra das guias recebe uma guia a menos no total (o End e o → não chegam à última)", "T4a-6: o total é o das guias da faixa", TFU,
           "acao_da_guia(self._tradutor.traduzir(evento), self._guias.currentIndex(), len(self._botoes))", "acao_da_guia(self._tradutor.traduzir(evento), self._guias.currentIndex(), len(self._botoes) - 1)"))
    add(_m("TFU75", "teclado", "trocar de guia deixa de consumir a tecla (a seta ainda correria para o Qt)", "T4a-6: ←, →, Home e End são consumidas", TFU,
           L("            self._trocar(acao.indice)", "            return True"), L("            self._trocar(acao.indice)", "            return False")))
    add(_m("TFU76", "teclado", "entrar na página deixa de consumir a tecla (o ↓ ainda correria para o Qt)", "T4a-6: o ↓ é consumido", TFU,
           L("            self._entrar()", "            return True"), L("            self._entrar()", "            return False")))
    add(_m("TFU77", "teclado", "a tecla que a regra não conhece passa a ser consumida (o ↑ e as letras sumiriam da faixa)", "T4a-6: a tecla que a regra não conhece segue para o Qt", TFU,
           L("            self._entrar()", "            return True", "        return False"), L("            self._entrar()", "            return True", "        return True")))
    add(_m("TFU78", "teclado", "um erro no filtro das guias consome a tecla", "T4a-9: o erro de um filtro nunca engole a tecla", TFU,
           L("    @_seguro(False)", "    def eventFilter(self, objeto, evento) -> bool:  # noqa: N802 - nome do Qt", "        if evento.type() != QEvent.KeyPress or not any("),
           L("    @_seguro(True)", "    def eventFilter(self, objeto, evento) -> bool:  # noqa: N802 - nome do Qt", "        if evento.type() != QEvent.KeyPress or not any(")))
    add(_m("TFU79", "teclado", "a faixa de guias rola mesmo quando a guia não mudou (a tecla no extremo)", "T4a-6: a faixa só rola quando a guia mudou", TFU,
           "        mudou = indice != self._guias.currentIndex()", "        mudou = True"))
    add(_m("TFU80", "teclado", "\"a guia mudou?\" é perguntado DEPOIS da troca (nunca mudou: a faixa nunca rola)", "T4a-6: a faixa rola até a guia nova", TFU,
           L("        mudou = indice != self._guias.currentIndex()", "        self._guias.setCurrentIndex(indice)"), L("        self._guias.setCurrentIndex(indice)", "        mudou = indice != self._guias.currentIndex()")))
    add(_m("TFU81", "teclado", "a faixa de guias nunca rola até a guia nova", "T4a-6: a faixa rola até a guia nova", TFU,
           "        if mudou:", "        if False:"))
    add(_m("TFU82", "teclado", "a seta não troca a página (só o foco anda)", "T4a-6: a guia nova vira a atual", TFU,
           "        self._guias.setCurrentIndex(indice)", "        pass"))
    add(_m("TFU83", "teclado", "a guia nova não recebe o foco", "T4a-6: a guia nova leva o foco", TFU,
           L("        botao.setFocus(Qt.TabFocusReason)", "        if mudou:"), L("        if mudou:")))
    add(_m("TFU84", "teclado", "o foco da guia nova é dado com outra razão (sem o anel de foco do teclado)", "T4a-6: o foco vem por teclado (TabFocusReason)", TFU,
           L("        botao.setFocus(Qt.TabFocusReason)", "        if mudou:"), L("        botao.setFocus(Qt.OtherFocusReason)", "        if mudou:")))
    add(_m("TFU85", "teclado", "o ↓ entra sempre na página 0", "T4a-6: o ↓ entra na página da guia atual", TFU,
           "        pagina = self._guias.paginas()[self._guias.currentIndex()]", "        pagina = self._guias.paginas()[0]"))
    add(_m("TFU86", "teclado", "o ↓ foca o primeiro campo da página mesmo quando o Tab não para nele", "T4a-6: o primeiro campo em que o Tab para", TFU,
           "            if _e_parada_de_tab(campo):", "            if True:"))
    add(_m("TFU87", "teclado", "o ↓ não para no primeiro campo (o foco vai parar no último)", "T4a-6: o ↓ foca UM campo, o primeiro", TFU,
           L("                campo.setFocus(Qt.TabFocusReason)", "                return"), L("                campo.setFocus(Qt.TabFocusReason)")))
    add(_m("TFU88", "teclado", "o ↓ entra pelo ÚLTIMO campo da página", "T4a-6: o ↓ entra pelo primeiro campo", TFU,
           "        for campo in _campos_em_ordem(pagina):", "        for campo in reversed(_campos_em_ordem(pagina)):"))
    add(_m("TFU89", "teclado", "o foco do ↓ é dado com outra razão (sem o anel de foco do teclado)", "T4a-6: o foco vem por teclado (TabFocusReason)", TFU,
           "                campo.setFocus(Qt.TabFocusReason)", "                campo.setFocus(Qt.OtherFocusReason)"))
    # ---- o foco rolante e a ordem do Tab das Configurações
    add(_m("TFU90", "teclado", "todas as guias viram parada de Tab (o Tab andaria por elas todas)", "T4a-6: só a guia atual é parada de Tab", TFU,
           "            botao.setFocusPolicy(Qt.StrongFocus if indice == atual else Qt.ClickFocus)", "            botao.setFocusPolicy(Qt.StrongFocus)"))
    add(_m("TFU91", "teclado", "as guias que não são a atual deixam de aceitar até o clique", "T4a-6: as outras guias só aceitam clique", TFU,
           "            botao.setFocusPolicy(Qt.StrongFocus if indice == atual else Qt.ClickFocus)", "            botao.setFocusPolicy(Qt.StrongFocus if indice == atual else Qt.NoFocus)"))
    add(_m("TFU92", "teclado", "a guia atual passa a ser só de Tab (o clique nela deixa de lhe dar o foco)", "T4a-6: a guia atual é parada de Tab e aceita o clique", TFU,
           "            botao.setFocusPolicy(Qt.StrongFocus if indice == atual else Qt.ClickFocus)", "            botao.setFocusPolicy(Qt.TabFocus if indice == atual else Qt.ClickFocus)"))
    add(_m("TFU93", "teclado", "o foco rolante não acompanha a guia atual quando ela muda", "T4a-6: a parada acompanha a guia atual, qualquer que seja a causa da troca", TFU,
           "    guias.currentChanged.connect(acertar)", "    pass"))
    add(_m("TFU94", "teclado", "o foco rolante não é aplicado na criação (a guia 0 começa sem a política certa)", "T4a-6: a parada já vale na primeira vez que a janela abre", TFU,
           L("    guias.currentChanged.connect(acertar)", "    acertar()"), L("    guias.currentChanged.connect(acertar)")))
    add(_m("TFU95", "teclado", "o slot do foco rolante perde a proteção (uma exceção dele escapa para o Qt)", "T4a-9: nenhuma exceção sai de um slot do Qt", TFU,
           L("    @_seguro(None)", "    def acertar(*_ignorados) -> None:"), L("    def acertar(*_ignorados) -> None:")))
    add(_m("TFU96", "teclado", "um widget com procurador de foco deixa de ser visto como composto", "T4a-7: a caixa numérica é um widget composto", TFU,
           "    return widget.focusProxy() is not None", "    return widget.focusProxy() is None"))
    add(_m("TFU97", "teclado", "a guia não é posta antes da página dela (nasce depois e o Tab cai na página seguinte)", "T4a-7: cada guia vem logo antes dos campos da página dela", TFU,
           L("        if anterior is not None:", "            QWidget.setTabOrder(anterior, botao)"), L("        if False:", "            QWidget.setTabOrder(anterior, botao)")))
    add(_m("TFU98", "teclado", "a guia é posta ANTES do último campo da página anterior (o par vem ao contrário)", "T4a-7: a guia k vem depois do último campo da página k - 1", TFU,
           "            QWidget.setTabOrder(anterior, botao)", "            QWidget.setTabOrder(botao, anterior)"))
    add(_m("TFU99", "teclado", "os campos de uma página são reordenados mesmo com um widget composto (a entrada solta do composto vira parada no lugar errado)", "T4a-7: página com caixa numérica fica na ordem em que os campos entraram", TFU,
           "        if campos and not any(_tem_procurador(campo) for campo in campos):", "        if campos:"))
    add(_m("TFU100", "teclado", "os campos de nenhuma página são reordenados", "T4a-7: o Tab anda na ordem em que o layout mostra os campos", TFU,
           "        if campos and not any(_tem_procurador(campo) for campo in campos):", "        if False:"))
    add(_m("TFU101", "teclado", "cada par de campos é posto ao contrário na ordem do Tab", "T4a-7: o Tab anda na ordem do layout", TFU,
           "                QWidget.setTabOrder(antes, seguinte)", "                QWidget.setTabOrder(seguinte, antes)"))
    add(_m("TFU102", "teclado", "a guia deixa de ser ligada ao primeiro campo da página dela", "T4a-7: o Tab da guia atual cai no primeiro campo da página", TFU,
           "            for antes, seguinte in zip([botao, *campos], campos):", "            for antes, seguinte in zip(campos, campos[1:]):"))
    add(_m("TFU103", "teclado", "a guia seguinte é ligada à guia anterior, e não ao último campo da página anterior", "T4a-7: a guia k vem depois do último campo da página k - 1", TFU,
           "        anterior = campos[-1] if campos else botao", "        anterior = botao"))
    add(_m("TFU104", "teclado", "a guia seguinte é ligada ao PRIMEIRO campo da página anterior", "T4a-7: a guia k vem depois do último campo da página k - 1", TFU,
           "        anterior = campos[-1] if campos else botao", "        anterior = campos[0] if campos else botao"))
    add(_m("TFU105", "teclado", "o rodapé deixa de entrar na ordem do Tab", "T4a-7: depois dos campos da última página vêm os botões do rodapé", TFU,
           "    for extra in depois:", "    for extra in ():"))
    add(_m("TFU106", "teclado", "o primeiro botão do rodapé não é ligado ao último campo da última página", "T4a-7: o Tab segue dos campos para o rodapé", TFU,
           L("            if anterior is not None:", "                QWidget.setTabOrder(anterior, campo)"), L("            if False:", "                QWidget.setTabOrder(anterior, campo)")))
    add(_m("TFU107", "teclado", "os botões do rodapé são todos ligados ao mesmo campo (a ordem deles se inverte)", "T4a-7: os botões do rodapé na ordem em que o layout os mostra", TFU,
           L("            anterior = campo", ""), L("            pass", "")))
    # ---- preparar as guias
    add(_m("TFU108", "teclado", "uma faixa sem guias também é preparada (o sinal é ligado e a ordem do Tab refeita à toa)", "T4a-6: sem guias, nada é preparado", TFU,
           L("    botoes = list(guias.botoes())", "    if not botoes:", "        return", "    _foco_rolante(guias, botoes)"), L("    botoes = list(guias.botoes())", "    _foco_rolante(guias, botoes)")))
    add(_m("TFU109", "teclado", "as guias não ganham o foco rolante", "T4a-6: só a guia atual é parada de Tab", TFU,
           "    _foco_rolante(guias, botoes)", "    pass"))
    add(_m("TFU110", "teclado", "os botões das guias não recebem o filtro de teclas (←, →, Home, End e ↓ não fazem nada)", "T4a-6: ←, →, Home, End e ↓ pelas guias", TFU,
           "        botao.installEventFilter(teclas)", "        pass"))
    add(_m("TFU111", "teclado", "o rodapé não é repassado à ordem do Tab", "T4a-7: o rodapé entra na ordem do Tab", TFU,
           "    _ordenar_o_tab(botoes, list(guias.paginas()), depois)", "    _ordenar_o_tab(botoes, list(guias.paginas()), ())"))
    add(_m("TFU112", "teclado", "a ordem do Tab das Configurações não é refeita", "T4a-7: o Tab anda na ordem que se vê", TFU,
           "    _ordenar_o_tab(botoes, list(guias.paginas()), depois)", "    pass"))
    # ---- abrir e fechar as barras laterais
    add(_m("TFU113", "teclado", "o foco inicial não confere se o painel está à vista (toma o foco de um painel escondido)", "T4a-8: o pedido adiado confere que o painel ainda está à vista", TFU,
           "    if not _vivo(painel) or not painel.isVisible():", "    if not _vivo(painel):"))
    add(_m("TFU114", "teclado", "o foco inicial não confere se o painel ainda existe (um painel destruído vira erro no log)", "T4a-8: a barra pode fechar antes de o pedido adiado rodar, e isso não é erro", TFU,
           "    if not _vivo(painel) or not painel.isVisible():", "    if not painel.isVisible():"))
    add(_m("TFU115", "teclado", "o foco inicial toma o foco de quem já o tem dentro do painel", "T4a-8: não toma o foco de quem já o tem lá dentro", TFU,
           L("    if foco is not None and painel.isAncestorOf(foco):", "        return False", ""), ""))
    add(_m("TFU116", "teclado", "o foco inicial é dado com outra razão (sem o anel de foco do teclado)", "T4a-8: o foco vem por teclado (TabFocusReason)", TFU,
           "    alvo.setFocus(Qt.TabFocusReason)", "    alvo.setFocus(Qt.OtherFocusReason)"))
    add(_m("TFU117", "teclado", "o foco inicial põe o foco mas diz que não pôs", "T4a-8: devolve se pôs o foco", TFU,
           L("    alvo.setFocus(Qt.TabFocusReason)", "    return True"), L("    alvo.setFocus(Qt.TabFocusReason)", "    return False")))
    add(_m("TFU118", "teclado", "o foco inicial diz que pôs o foco quando não achou onde pôr", "T4a-8: devolve se pôs o foco", TFU,
           L("    if alvo is None:", "        return False"), L("    if alvo is None:", "        return True")))
    add(_m("TFU119", "teclado", "um erro no foco inicial diz que pôs o foco", "T4a-9: a peça que falha devolve o valor dela (False)", TFU,
           L("@_seguro(False)", "def foco_inicial(painel) -> bool:"), L("@_seguro(True)", "def foco_inicial(painel) -> bool:")))
    add(_m("TFU120", "teclado", "uma barra escondida conta como \"o foco estava nela\"", "T4a-8: barra escondida, não há de onde devolver o foco", TFU,
           L("    if not barra.isVisible():", "        return False"), L("    if not barra.isVisible():", "        return True")))
    add(_m("TFU121", "teclado", "o foco perdido (nenhum widget o tem) deixa de contar como \"na barra\"", "T4a-8: o foco perdido também volta para a lista", TFU,
           "    return foco is None or foco is barra or bool(barra.isAncestorOf(foco))", "    return foco is not None and (foco is barra or bool(barra.isAncestorOf(foco)))"))
    add(_m("TFU122", "teclado", "o foco na própria barra (e não num widget dela) deixa de contar", "T4a-8: o foco dentro da barra, ela mesma ou um widget dela", TFU,
           "    return foco is None or foco is barra or bool(barra.isAncestorOf(foco))", "    return foco is None or bool(barra.isAncestorOf(foco))"))
    add(_m("TFU123", "teclado", "o foco num widget de dentro da barra deixa de contar", "T4a-8: o foco dentro da barra", TFU,
           "    return foco is None or foco is barra or bool(barra.isAncestorOf(foco))", "    return foco is None or foco is barra"))
    add(_m("TFU124", "teclado", "um erro ao perguntar onde está o foco diz que ele NÃO estava na barra", "T4a-8: em erro, True (devolver o foco à lista é o lado seguro)", TFU,
           L("@_seguro(True)", "def foco_na_barra(janela) -> bool:"), L("@_seguro(False)", "def foco_na_barra(janela) -> bool:")))
    add(_m("TFU125", "teclado", "o foco é devolvido à lista mesmo quando quem fechou a barra passou \"não estava nela\" (a pergunta é refeita depois do hide)", "T4a-8: a resposta dada ANTES do hide() vale", TFU,
           "    if estava_na_barra is None:", "    if not estava_na_barra:"))
    add(_m("TFU126", "teclado", "o foco é devolvido à lista sem que o foco estivesse na barra", "T4a-8: quem foi clicar noutro lugar fica onde está", TFU,
           L("    if not estava_na_barra:", "        return False", ""), ""))
    add(_m("TFU127", "teclado", "a resposta dada por quem fechou a barra é ignorada (a pergunta é sempre refeita)", "T4a-8: a resposta dada ANTES do hide() vale", TFU,
           "    if estava_na_barra is None:", "    if True:"))
    add(_m("TFU128", "teclado", "sem a resposta de quem fechou, a pergunta nunca é feita (assume que não estava na barra)", "T4a-8: sem a resposta dada antes, a pergunta é feita agora", TFU,
           "        estava_na_barra = foco_na_barra(janela)", "        estava_na_barra = False"))
    add(_m("TFU129", "teclado", "o foco vai para uma lista desabilitada (a visibilidade basta)", "T4a-8: a lista pode receber o foco (visível E habilitada)", TFU,
           "    if not (tabela.isVisible() and tabela.isEnabled()):", "    if not tabela.isVisible():"))
    add(_m("TFU130", "teclado", "o foco vai para uma lista escondida (estar habilitada basta)", "T4a-8: a lista pode receber o foco (visível E habilitada)", TFU,
           "    if not (tabela.isVisible() and tabela.isEnabled()):", "    if not tabela.isEnabled():"))
    add(_m("TFU131", "teclado", "o foco volta à lista com a razão do Tab (a lista passaria a selecionar a primeira linha)", "T4a-8: devolver o foco não muda a linha atual (OtherFocusReason)", TFU,
           "    tabela.setFocus(Qt.OtherFocusReason)", "    tabela.setFocus(Qt.TabFocusReason)"))
    add(_m("TFU132", "teclado", "o foco volta à lista mas a função diz que não devolveu", "T4a-8: devolve se o devolveu", TFU,
           L("    tabela.setFocus(Qt.OtherFocusReason)", "    return True"), L("    tabela.setFocus(Qt.OtherFocusReason)", "    return False")))
    add(_m("TFU133", "teclado", "o foco volta ao contêiner da lista, e não à tabela de dentro dele", "T4a-8: o foco volta para a lista de comandos (a tabela)", TFU,
           "    tabela = janela.command_table.table", "    tabela = janela.command_table"))
    add(_m("TFU134", "teclado", "um erro ao devolver o foco diz que o devolveu", "T4a-9: a peça que falha devolve o valor dela (False)", TFU,
           L("@_seguro(False)", "def devolver_o_foco(janela, estava_na_barra=None) -> bool:"), L("@_seguro(True)", "def devolver_o_foco(janela, estava_na_barra=None) -> bool:")))

    # ---- a ligação do T4a na janela principal e no editor (main_window.py, command_editor.py): uma linha no lugar certo, conferida por tests/static/test_ligacao_foco.py
    add(_m("TFJ01", "teclado", "a janela principal deixa de instalar o filtro de Enter", "T4a-4: o Enter aciona o botão em foco da janela principal", JAN,
           "        instalar_enter_nos_botoes(self)", "        pass"))
    add(_m("TFJ02", "teclado", "o filtro de Enter é instalado ANTES de a janela estar montada", "T4a-4: o filtro nasce com a janela, depois do corpo montado", JAN,
           funcao=_enter_antes_do_corpo))
    add(_m("TFJ03", "teclado", "a barra do alto deixa de ser preparada (os botões não viram paradas de Tab)", "T4a-2: os botões da barra do alto são paradas de Tab", JAN,
           "        preparar_barra_do_alto(self)", "        pass"))
    add(_m("TFJ04", "teclado", "a barra do alto é preparada ANTES de montada (ainda sem botões)", "T4a-2: preparar a barra depois de montada (setMenuWidget)", JAN,
           L("        self.setMenuWidget(container)", "        preparar_barra_do_alto(self)"), L("        preparar_barra_do_alto(self)", "        self.setMenuWidget(container)")))
    add(_m("TFJ05", "teclado", "a área rolável da barra lateral volta a ter foco (uma parada de Tab vazia)", "T4a-3: as três áreas roláveis não são paradas de Tab", JAN,
           "        self.command_sidebar_scroll.setFocusPolicy(Qt.NoFocus)", "        pass"))
    add(_m("TFJ06", "teclado", "o foco inicial da barra de comando é pedido NA HORA, e não adiado", "T4a-8: o pedido é adiado (a barra anima e acaba de ser montada)", JAN,
           "        QTimer.singleShot(0, lambda e=editor: foco_inicial(e))", "        foco_inicial(editor)"))
    add(_m("TFJ07", "teclado", "o foco inicial das Configurações é pedido NA HORA, e não adiado", "T4a-8: o pedido é adiado (a barra anima e acaba de ser montada)", JAN,
           "        QTimer.singleShot(0, lambda p=panel: foco_inicial(p))", "        foco_inicial(panel)"))
    add(_m("TFJ08", "teclado", "o fechamento animado devolve o foco à lista mesmo com outra barra na fila (rouba o foco do editor que vai abrir)", "T4a-8: só devolve quando não há outra barra pendente", JAN,
           L("                else:", "                    # Sem outra barra na fila: o foco volta para a tabela, de onde o teclado saiu (só se estava na barra).", "                    devolver_o_foco(self, estava_na_barra)"),
           L("                # Sem outra barra na fila: o foco volta para a tabela, de onde o teclado saiu (só se estava na barra).", "                devolver_o_foco(self, estava_na_barra)")))
    add(_m("TFJ09", "teclado", "o fechamento animado deixa de devolver o foco à lista", "T4a-8: fechar a barra devolve o foco à lista", JAN,
           "                    devolver_o_foco(self, estava_na_barra)", "                    pass"))
    add(_m("TFJ10", "teclado", "o fechamento animado pergunta onde está o foco DEPOIS do hide() (o Qt já o levou para outro lugar)", "T4a-8: \"o foco estava na barra?\" se decide ANTES do hide()", JAN,
           L("                estava_na_barra = foco_na_barra(self)", "                self.command_sidebar.hide()"), L("                self.command_sidebar.hide()", "                estava_na_barra = foco_na_barra(self)")))
    add(_m("TFJ11", "teclado", "o fechamento imediato deixa de devolver o foco à lista", "T4a-8: fechar a barra devolve o foco à lista, nos dois caminhos", JAN,
           "            devolver_o_foco(self, foco_na_barra(self))", "            pass"))
    add(_m("TFJ12", "teclado", "o fechamento imediato devolve o foco DEPOIS do hide() (a pergunta já não tem resposta)", "T4a-8: o foco se devolve antes do hide()", JAN,
           L("            devolver_o_foco(self, foco_na_barra(self))", "            if self._command_sidebar_animation: self._command_sidebar_animation.stop()",
             "            self.command_sidebar.hide(); self._set_sidebar_width(0); self.command_sidebar.setMinimumWidth(0); self.command_sidebar.setMaximumWidth(1000)"),
           L("            if self._command_sidebar_animation: self._command_sidebar_animation.stop()",
             "            self.command_sidebar.hide(); self._set_sidebar_width(0); self.command_sidebar.setMinimumWidth(0); self.command_sidebar.setMaximumWidth(1000)",
             "            devolver_o_foco(self, foco_na_barra(self))")))
    add(_m("TFJ13", "teclado", "a lista volta a correr o Tab entre as células (o foco nunca sai dela)", "T4a-1: o Tab sai da lista (`setTabKeyNavigation(False)`)", EDI,
           "        self.table.setTabKeyNavigation(False)", "        self.table.setTabKeyNavigation(True)"))
    add(_m("TFJ14", "teclado", "o campo \"Texto:\" volta a digitar a tabulação (o Tab prende o teclado no campo)", "T4a-11: o Tab sai do campo de texto", EDI,
           "        self.text_edit.setTabChangesFocus(True)", "        pass"))
    add(_m("TFJ15", "teclado", "a faixa que rola as guias das Configurações volta a ter foco (uma parada de Tab vazia)", "T4a-3: as três áreas roláveis não são paradas de Tab", EDI,
           "        self._bar_scroll.setFocusPolicy(Qt.NoFocus)", "        pass"))
    add(_m("TFJ16", "teclado", "as Configurações deixam de preparar as guias", "T4a-6 e T4a-7: as guias pelo teclado e o Tab em ordem", EDI,
           "        preparar_guias(tabs, depois=(self.buttons,))", "        pass"))
    add(_m("TFJ17", "teclado", "as Configurações preparam as guias sem passar o rodapé (o Tab não chega aos botões)", "T4a-7: o rodapé entra na ordem do Tab", EDI,
           "        preparar_guias(tabs, depois=(self.buttons,))", "        preparar_guias(tabs)"))
    add(_m("TFJ18", "teclado", "as Configurações preparam as guias ANTES de o rodapé existir", "T4a-7: preparar_guias vem depois de `self.buttons` existir", EDI,
           funcao=_guias_antes_do_rodape))
    add(_m("TFJ19", "teclado", "a lista volta a tratar o Tab (consome-o: o foco não sai dela)", "T4a-1: o ramo do Tab da lista saiu", EDI,
           "            # 25.9 (T4a): o ramo do Tab saiu daqui. Com a tabela parada, o Tab passa ao próximo controle da janela",
           L("            if key == Qt.Key_Tab:", "                return True", "            # 25.9 (T4a): o ramo do Tab saiu daqui. Com a tabela parada, o Tab passa ao próximo controle da janela")))
    add(_m("TFJ20", "teclado", "o delegado de edição deixa de tratar o Tab (a edição de célula não anda mais para a coluna seguinte)", "T4a-1: dentro da edição de célula o Tab confirma e anda", EDI,
           "            if event.key()==Qt.Key_Tab:", "            if event.key()==Qt.Key_Backtab:"))
    add(_m("TFJ21", "teclado", "a janela principal deixa de importar `devolver_o_foco`", "T4a-9: a janela usa as peças do módulo pelo nome", JAN,
           "from .teclado_foco_ui import devolver_o_foco, foco_inicial, foco_na_barra, instalar_enter_nos_botoes, preparar_barra_do_alto",
           "from .teclado_foco_ui import foco_inicial, foco_na_barra, instalar_enter_nos_botoes, preparar_barra_do_alto"))
    add(_m("TFJ22", "teclado", "o editor deixa de importar `preparar_guias`", "T4a-9: o editor usa as peças do módulo pelo nome", EDI,
           L("from .teclado_foco_ui import preparar_guias", ""), ""))
    add(_m("TFJ23", "teclado", "a faixa de guias deixa de oferecer a leitura pública das páginas", "T4a-9: as leituras públicas `botoes()` e `paginas()`", EDI,
           "    def paginas(self):", "    def _paginas(self):"))
    add(_m("TFJ24", "teclado", "a faixa de guias deixa de oferecer a leitura pública dos botões", "T4a-9: as leituras públicas `botoes()` e `paginas()`", EDI,
           "    def botoes(self):", "    def _botoes(self):"))

    # ---- (T4b, A8c) o Ctrl, o Alt ou o AltGr sozinho que antecede uma combinação deixa de ser a tecla proposta: o controlador (TKE), a ligação (TKL) e a janela (TKU).
    # Não há defeito para a saída antecipada de `combinacao_chegou` na ligação (`if not (tecla.ctrl or tecla.alt): return`): sem ela o controlador devolve `_NADA` e a
    # ligação entrega uma resposta sem efeitos, que não toca a porta. Seria um defeito equivalente, que nenhum teste pode (nem deve) pegar.
    _COND = "        if not (tecla.ctrl or tecla.alt) or self._proposta not in PROPOSTAS_DE_MODIFICADOR:"
    _SAIDA = '        return Resposta(False, (MostrarValor(""), Dica(dica_do_estado(Estado.TECLA, None, novo=self._novo))))'
    add(_m("TAC01", "teclado", "a proposta do modificador só sai com Ctrl E Alt juntos (o Ctrl+C não a retira)", "A8c: Ctrl + tecla retira a proposta do modificador", TKE,
           _COND, "        if not (tecla.ctrl and tecla.alt) or self._proposta not in PROPOSTAS_DE_MODIFICADOR:"))
    add(_m("TAC02", "teclado", "a combinação com Alt não retira a proposta do modificador", "A8c: Alt + tecla retira a proposta do modificador", TKE,
           _COND, "        if not tecla.ctrl or self._proposta not in PROPOSTAS_DE_MODIFICADOR:"))
    add(_m("TAC03", "teclado", "a combinação com Ctrl não retira a proposta do modificador", "A8c: Ctrl + tecla retira a proposta do modificador", TKE,
           _COND, "        if not tecla.alt or self._proposta not in PROPOSTAS_DE_MODIFICADOR:"))
    add(_m("TAC04", "teclado", "qualquer tecla, mesmo sem Ctrl nem Alt, retira a proposta do modificador", "A8c: só uma tecla com Ctrl e/ou Alt é combinação", TKE,
           _COND, "        if self._proposta not in PROPOSTAS_DE_MODIFICADOR:"))
    add(_m("TAC05", "teclado", "a combinação retira qualquer proposta (F, 1, Espaço, seta...), e não só a de modificador", "A8c: as outras propostas ficam", TKE,
           _COND, "        if not (tecla.ctrl or tecla.alt):"))
    add(_m("TAC06", "teclado", "a retirada vale ao contrário: só sai a proposta que NÃO é de modificador", "A8c: só a proposta de modificador sai", TKE,
           _COND, "        if not (tecla.ctrl or tecla.alt) or self._proposta in PROPOSTAS_DE_MODIFICADOR:"))
    add(_m("TAC07", "teclado", "a proposta do modificador continua guardada (só a tela muda): o próximo Ctrl a confirma", "A8c: o Ctrl da combinação seguinte não confirma um CTRL que ninguém pediu", TKE,
           L('        self._proposta = ""', _SAIDA), _SAIDA))
    add(_m("TAC08", "teclado", "a retirada deixa o valor da proposta na tela", "A8c: o valor some", TKE,
           _SAIDA, '        return Resposta(False, (Dica(dica_do_estado(Estado.TECLA, None, novo=self._novo)),))'))
    add(_m("TAC09", "teclado", "a retirada deixa a dica da proposta na tela", "A8c: a dica volta a pedir a tecla", TKE,
           _SAIDA, '        return Resposta(False, (MostrarValor(""),))'))
    add(_m("TAC10", "teclado", "a dica da retirada esquece que o comando é NOVO (volta a frase de editar)", "A8c: a dica da retirada segue o estado (novo ou existente)", TKE,
           _SAIDA, '        return Resposta(False, (MostrarValor(""), Dica(dica_do_estado(Estado.TECLA, None, novo=False))))'))
    add(_m("TAC11", "teclado", "a dica da retirada continua dizendo que CTRL é a proposta", "A8c: a dica da retirada não oferece o Enter duplo nem a tecla retirada", TKE,
           _SAIDA, '        return Resposta(False, (MostrarValor(""), Dica(dica_do_estado(Estado.TECLA, None, proposta="CTRL", novo=self._novo))))'))
    add(_m("TAC12", "teclado", "a retirada consome a tecla (a combinação nunca chega ao Qt)", "A8c: a resposta nunca consome a tecla", TKE,
           _SAIDA, '        return Resposta(True, (MostrarValor(""), Dica(dica_do_estado(Estado.TECLA, None, novo=self._novo))))'))
    add(_m("TAC13", "teclado", "o AltGr deixa de ser proposta de modificador (a combinação não o retira)", "A8c: Ctrl, Alt e AltGr sozinhos saem", TKE,
           'PROPOSTAS_DE_MODIFICADOR = frozenset({"CTRL", "ALT", "ALTGR"})', 'PROPOSTAS_DE_MODIFICADOR = frozenset({"CTRL", "ALT"})'))
    add(_m("TAC14", "teclado", "o Alt deixa de ser proposta de modificador", "A8c: Ctrl, Alt e AltGr sozinhos saem", TKE,
           'PROPOSTAS_DE_MODIFICADOR = frozenset({"CTRL", "ALT", "ALTGR"})', 'PROPOSTAS_DE_MODIFICADOR = frozenset({"CTRL", "ALTGR"})'))
    add(_m("TAC15", "teclado", "o Ctrl deixa de ser proposta de modificador", "A8c: Ctrl, Alt e AltGr sozinhos saem", TKE,
           'PROPOSTAS_DE_MODIFICADOR = frozenset({"CTRL", "ALT", "ALTGR"})', 'PROPOSTAS_DE_MODIFICADOR = frozenset({"ALT", "ALTGR"})'))
    add(_m("TAC16", "teclado", "o Shift também é retirado como proposta de modificador", "A8c: o Shift sozinho continua sendo uma tecla proposta", TKE,
           'PROPOSTAS_DE_MODIFICADOR = frozenset({"CTRL", "ALT", "ALTGR"})', 'PROPOSTAS_DE_MODIFICADOR = frozenset({"CTRL", "ALT", "ALTGR", "SHIFT"})'))
    _ENTREGA = "        self._guardado(lambda: self._entregar(self._controlador.combinacao_chegou(tecla)))"
    add(_m("TAC20", "teclado", "a ligação só olha as teclas SEM Ctrl nem Alt (a combinação não chega ao controlador)", "A8c: a ligação leva a combinação ao controlador", TKL,
           L("        if not (tecla.ctrl or tecla.alt):", "            return", _ENTREGA), L("        if tecla.ctrl or tecla.alt:", "            return", _ENTREGA)))
    add(_m("TAC21", "teclado", "a retirada não passa pelo `_guardado` (um erro da porta escapa para a janela)", "A8c/T3-13: nenhuma exceção da porta escapa", TKL,
           _ENTREGA, "        self._entregar(self._controlador.combinacao_chegou(tecla))"))
    add(_m("TAC22", "teclado", "a ligação pergunta ao controlador e não entrega os efeitos à porta", "A8c: a ligação entrega à porta o que o controlador mandou", TKL,
           _ENTREGA, "        self._guardado(lambda: self._controlador.combinacao_chegou(tecla))"))
    add(_m("TAC30", "teclado", "a janela deixa de contar a tecla da tabela à ligação", "A8c: toda tecla da tabela é contada à ligação", TKU,
           "            self._ligacao.combinacao_chegou(tecla)", "            pass"))
    add(_m("TAC31", "teclado", "a janela conta também as teclas do editor de texto em linha", "A8c: só a tabela captura a tecla de um comando", TKU,
           L("        if na_tabela:", "            self._ligacao.combinacao_chegou(tecla)"), L("        if True:", "            self._ligacao.combinacao_chegou(tecla)")))
    add(_m("TAC32", "teclado", "a janela conta a combinação DEPOIS de perguntar se a retém (a retida nunca é contada)", "A8c: a conta vem antes da pergunta da retenção", TKU,
           funcao=_conta_da_combinacao_depois_da_retencao))
    add(_m("TAC33", "teclado", "a janela conta à ligação o evento do Qt, e não a tecla traduzida", "A8c: a ligação recebe a mesma tecla que a retenção e o resto", TKU,
           "            self._ligacao.combinacao_chegou(tecla)", "            self._ligacao.combinacao_chegou(evento)"))

    # ---- (T4b) a lista de atalhos do F1, a dica "texto (tecla)", a regra do F1 e o som de confirmação: a regra pura (atalhos_do_teclado.py).
    # A TAT é só da parte pura. O diálogo, o filtro do F1, os balões e a caixa do som são da TAU (atalhos_ui.py) e da TAJ (a ligação na janela).
    # Ficam de fora, por serem equivalentes: tirar o `not registro.e_mapa` de `teclas_de_controle` (a ação de um mapa nunca é uma das de `ACAO_DO_CONTROLE`, e a
    # tabela já a ignora), percorrer `por_acao` em vez de `ACAO_DO_CONTROLE`, juntar o HTML com "" em vez de "\n" e escapar com `quote=True` (o QTextBrowser lê igual).
    # as constantes e os rótulos
    add(_m("TAT01", "teclado", "a lista se anuncia (e o F1 a abre) com a tecla F2, que é a da edição de célula",
           "T4b: o F1 é a tecla da lista, e a linha da janela, a dica do tutorial e a regra dizem a mesma tecla", ATD,
           'TECLA_DA_LISTA = "F1"', 'TECLA_DA_LISTA = "F2"'))
    add(_m("TAT02", "teclado", "a chave do som de confirmação muda de nome (a opção que o usuário já gravou deixaria de valer)",
           "T4b: a chave do som é a mesma que a caixa e o arquivo de configuração usam", ATD,
           'CHAVE_DO_SOM = "confirm_sound"', 'CHAVE_DO_SOM = "confirmation_sound"'))
    add(_m("TAT03", "teclado", "a tecla que o plano não registrou aparece em branco, sem dizer que falta",
           'T4b: o que não tem tecla diz "(sem tecla)"', ATD,
           'SEM_TECLA = "(sem tecla)"', 'SEM_TECLA = ""'))
    add(_m("TAT04", "teclado", "a lista diz que o Ctrl+Y desfaz e o Ctrl+Z refaz",
           "T4b: as teclas de janela da lista são as que a janela liga", ATD,
           '"janela.desfazer": "Ctrl+Z", "janela.refazer": "Ctrl+Y"', '"janela.desfazer": "Ctrl+Y", "janela.refazer": "Ctrl+Z"'))
    add(_m("TAT05", "teclado", "a lista manda abrir as Configurações com Ctrl+. em vez de Ctrl+,",
           "T4b: as teclas de janela da lista são as que a janela liga", ATD,
           '"janela.config": "Ctrl+,"', '"janela.config": "Ctrl+."'))
    add(_m("TAT06", "teclado", "Home e End trocam de rótulo na lista", "T4b: cada tecla se lê pelo próprio rótulo", ATD,
           '"HOME": "Home", "END": "End"', '"HOME": "End", "END": "Home"'))
    add(_m("TAT07", "teclado", "↑ e ↓ trocam de rótulo na lista", "T4b: cada tecla se lê pelo próprio rótulo", ATD,
           '"UP": "↑", "DOWN": "↓"', '"UP": "↓", "DOWN": "↑"'))
    add(_m("TAT08", "teclado", "a linha de editar a tecla mostra \"*\" em vez de \"qualquer tecla\"", "T4b: cada tecla se lê pelo próprio rótulo", ATD,
           '"*": "qualquer tecla"', '"*": "*"'))
    add(_m("TAT09", "teclado", "Page Up e Page Down trocam de rótulo na lista", "T4b: cada tecla se lê pelo próprio rótulo", ATD,
           '"PAGEUP": "Page Up", "PAGEDOWN": "Page Down"', '"PAGEUP": "Page Down", "PAGEDOWN": "Page Up"'))
    add(_m("TAT10", "teclado", "o rótulo da lista vale mais que o do controlador da edição", "T4b: o rótulo do controlador vale mais que o da lista", ATD,
           "    return _edicao.ROTULOS.get(chave) or _ROTULOS_DA_LISTA.get(chave) or chave", "    return _ROTULOS_DA_LISTA.get(chave) or _edicao.ROTULOS.get(chave) or chave"))
    add(_m("TAT11", "teclado", "a tecla sem rótulo conhecido some da lista em vez de aparecer pelo nome", "T4b: sem rótulo, a tecla aparece pelo nome", ATD,
           "_ROTULOS_DA_LISTA.get(chave) or chave", '_ROTULOS_DA_LISTA.get(chave) or ""'))
    add(_m("TAT12", "teclado", "os rótulos do controlador são copiados na importação (trocar a fonte depois não muda a lista)", "T4b: a lista lê os rótulos na hora", ATD,
           funcao=_copiado_na_importacao("def rotulo_da_tecla(chave: str) -> str:", "_COPIA = dict(_edicao.ROTULOS)", "_edicao.ROTULOS.get(chave)", "_COPIA.get(chave)")))
    # os pedaços de texto
    add(_m("TAT13", "teclado", "as teclas de uma linha do controlador saem coladas, sem espaço entre elas", "T4b: as teclas de uma linha se leem separadas por espaço", ATD,
           '    return " ".join(rotulo_da_tecla(chave) for _estado, chave in cobre)', '    return "".join(rotulo_da_tecla(chave) for _estado, chave in cobre)'))
    add(_m("TAT14", "teclado", "a frase da edição entra na lista com a inicial maiúscula", "T4b: o que a lista diz da edição é uma oração só, em minúscula", ATD,
           "    return frase[:1].lower() + frase[1:]", "    return frase"))
    add(_m("TAT15", "teclado", "a frase da edição entra na lista toda em minúscula (Enter e Esc viram enter e esc)", "T4b: só a inicial da frase vai para a minúscula", ATD,
           "    return frase[:1].lower() + frase[1:]", "    return frase.lower()"))
    add(_m("TAT16", "teclado", "a janela do Enter duplo aparece com ponto em vez de vírgula (0.4 s)", "T4b: os segundos se leem com vírgula", ATD,
           '    return f"{valor:g}".replace(".", ",")', '    return f"{valor:g}"'))
    add(_m("TAT17", "teclado", "os segundos aparecem sempre com uma casa (1,0 e 0,8 em vez de 1 e 0,75)", "T4b: os segundos aparecem como são, sem casa a mais nem a menos", ATD,
           '    return f"{valor:g}".replace(".", ",")', '    return f"{valor:.1f}".replace(".", ",")'))
    add(_m("TAT18", "teclado", "a frase da edição mantém os \"·\" da barra de status", "T4b: a frase da lista troca os \"·\" por \";\"", ATD,
           '.replace("  ·  ", "; ")', ""))
    add(_m("TAT19", "teclado", "a frase da edição separa as partes por vírgula em vez de ponto e vírgula", "T4b: a frase da lista troca os \"·\" por \";\"", ATD,
           '.replace("  ·  ", "; ")', '.replace("  ·  ", ", ")'))
    add(_m("TAT20", "teclado", "a frase da edição não passa pela minúscula (\"ao editar o texto: Digite…\")", "T4b: o que a lista diz da edição é uma oração só, em minúscula", ATD,
           '    return _com_minuscula(_edicao.dica_do_estado(estado).replace("  ·  ", "; "))', '    return _edicao.dica_do_estado(estado).replace("  ·  ", "; ")'))
    add(_m("TAT21", "teclado", "a função que escreve a dica de cada estado é copiada na importação (trocar a fonte depois não muda a lista)", "T4b: a frase da edição é lida na hora", ATD,
           funcao=_copiado_na_importacao("def _dica_da_edicao(estado: Estado) -> str:", "_DICA = _edicao.dica_do_estado", "_edicao.dica_do_estado(estado)", "_DICA(estado)")))
    add(_m("TAT22", "teclado", "as opções do Insert esquecem o \"Esc cancela\"", "T4b: o Insert diz as mesmas opções que o seletor escreve na barra de status", ATD,
           ', "Esc cancela"]', "]"))
    add(_m("TAT23", "teclado", "as opções do Insert esquecem a barra lateral (mover, rolar, esperar)", "T4b: o Insert diz as mesmas opções que o seletor escreve na barra de status", ATD,
           '+ [f"{_novo.LETRA_DA_BARRA_LATERAL} {_novo.ROTULO_DA_BARRA_LATERAL}", "Esc cancela"]', '+ ["Esc cancela"]'))
    add(_m("TAT24", "teclado", "as opções do Insert se separam por \" · \" (um espaço de cada lado) e não por dois", "T4b: o Insert diz as mesmas opções que o seletor escreve na barra de status", ATD,
           '    return "  ·  ".join(opcoes)', '    return " · ".join(opcoes)'))
    add(_m("TAT25", "teclado", "as opções do Insert saem na ordem inversa à do seletor", "T4b: o Insert diz as mesmas opções que o seletor escreve na barra de status", ATD,
           "for t in _novo.TIPOS]", "for t in reversed(_novo.TIPOS)]"))
    add(_m("TAT26", "teclado", "cada opção do Insert diz o rótulo e depois a letra (\"tecla T\")", "T4b: o Insert diz as mesmas opções que o seletor escreve na barra de status", ATD,
           'f"{t.letra} {t.rotulo}"', 'f"{t.rotulo} {t.letra}"'))
    add(_m("TAT27", "teclado", "os tipos do seletor são copiados na importação (trocar a fonte depois não muda a lista)", "T4b: as letras do Insert são lidas do seletor na hora", ATD,
           funcao=_copiado_na_importacao("def _opcoes_do_insert() -> str:", "_TIPOS = tuple(_novo.TIPOS)", "for t in _novo.TIPOS]", "for t in _TIPOS]")))
    add(_m("TAT28", "teclado", "a linha do controlador não guarda as teclas que cobre (a cobertura passa a não ver nada)", "T4b: cada tecla do controlador está em uma linha da lista, e só uma", ATD,
           "    return Linha(chave, _teclas_de(cobre), faz, cobre)", "    return Linha(chave, _teclas_de(cobre), faz)"))
    add(_m("TAT29", "teclado", "a linha do controlador troca as teclas pelo texto do que elas fazem", "T4b: cada linha tem as teclas na primeira coluna e o que fazem na segunda", ATD,
           "    return Linha(chave, _teclas_de(cobre), faz, cobre)", "    return Linha(chave, faz, _teclas_de(cobre), cobre)"))
    add(_m("TAT30", "teclado", "as teclas de um campo são atribuídas ao estado de navegação", "T4b: cada tecla do controlador é coberta no estado a que pertence", ATD,
           "    return tuple((estado, tecla) for tecla in teclas)", "    return tuple((Estado.NAVEGANDO, tecla) for tecla in teclas)"))
    # em qualquer lugar da janela
    add(_m("TAT31", "teclado", "a linha do F1 traz a tecla escrita à mão (trocar a tecla da lista não a muda)", "T4b: a tecla da lista é uma só, na linha, no tutorial e na regra do F1", ATD,
           'Linha("janela.f1", TECLA_DA_LISTA, ', 'Linha("janela.f1", "F1", '))
    add(_m("TAT32", "teclado", "a frase do F1 traz a tecla escrita à mão (trocar a tecla da lista não a muda)", "T4b: a tecla da lista é uma só, na linha, no tutorial e na regra do F1", ATD,
           'f"mostra esta lista ({TECLA_DA_LISTA}, Esc ou Enter a fecham)"', '"mostra esta lista (F1, Esc ou Enter a fecham)"'))
    add(_m("TAT33", "teclado", "a linha das Configurações traz o Ctrl+, escrito à mão (a tabela única deixa de valer)", "T4b: as teclas de janela vêm da tabela única, que o teste estático confere com a janela", ATD,
           'Linha("janela.config", atalhos["janela.config"],', 'Linha("janela.config", "Ctrl+,",'))
    add(_m("TAT34", "teclado", "a linha do desfazer mostra a tecla do refazer", "T4b: as teclas de janela vêm da tabela única, que o teste estático confere com a janela", ATD,
           'Linha("janela.desfazer", atalhos["janela.desfazer"],', 'Linha("janela.desfazer", atalhos["janela.refazer"],'))
    add(_m("TAT35", "teclado", "a linha do refazer mostra a tecla do desfazer", "T4b: as teclas de janela vêm da tabela única, que o teste estático confere com a janela", ATD,
           'Linha("janela.refazer", atalhos["janela.refazer"],', 'Linha("janela.refazer", atalhos["janela.desfazer"],'))
    add(_m("TAT36", "teclado", "a tabela das teclas de janela é copiada na importação (trocar a tabela depois não muda a lista)", "T4b: as teclas de janela vêm da tabela única", ATD,
           funcao=_copiado_na_importacao("def _da_janela() -> tuple[Linha, ...]:", "_JANELAS = dict(ATALHOS_DE_JANELA)", "    atalhos = ATALHOS_DE_JANELA", "    atalhos = _JANELAS")))
    add(_m("TAT37", "teclado", "a linha do Esc esquece de dizer que ele cancela uma edição pelo teclado", "T4b: o texto de cada linha é o da tabela esperada", ATD,
           "volta à tela anterior; numa edição pelo teclado, cancela a edição", "volta à tela anterior"))
    add(_m("TAT38", "teclado", "a linha do botão diz só Espaço (o Enter também aciona o botão em foco)", "T4b: o texto de cada linha é o da tabela esperada", ATD,
           'Linha("janela.botao", "Espaço ou Enter",', 'Linha("janela.botao", "Espaço",'))
    # a lista de comandos
    add(_m("TAT39", "teclado", "a linha do Enter cobre o F2 (e o Enter fica sem linha)", "T4b: cada tecla do controlador está em uma linha da lista, e só uma", ATD,
           '_do_controlador("lista.enter", ((navegando, "ENTER"),),', '_do_controlador("lista.enter", ((navegando, "F2"),),'))
    add(_m("TAT40", "teclado", "a linha do Shift+Enter cobre o Enter", "T4b: cada tecla do controlador está em uma linha da lista, e só uma", ATD,
           '"lista.shift_enter", ((navegando, "SHIFT+ENTER"),)', '"lista.shift_enter", ((navegando, "ENTER"),)'))
    add(_m("TAT41", "teclado", "a linha do apóstrofo cobre o apóstrofo do tempo apertado, e não o da lista", "T4b: cada tecla do controlador é coberta no estado a que pertence", ATD,
           '"lista.apostrofo", ((navegando,', '"lista.apostrofo", ((Estado.TEMPO,'))
    add(_m("TAT42", "teclado", "a lista esquece a linha do F2", "T4b: cada tecla do controlador está em uma linha da lista, e só uma", ATD,
           L('        _do_controlador("lista.f2", ((navegando, "F2"),), "edita a célula atual"),', ""), ""))
    add(_m("TAT43", "teclado", "a linha das setas esquece as setas para os lados", "T4b: o texto de cada linha é o da tabela esperada", ATD,
           'Linha("lista.setas", "↑ ↓ ← →",', 'Linha("lista.setas", "↑ ↓",'))
    add(_m("TAT44", "teclado", "a linha do Insert esquece de dizer o que vem depois dele (as letras do tipo)", "T4b: o Insert diz as mesmas opções que o seletor escreve na barra de status", ATD,
           'f"cria um comando novo depois do selecionado; em seguida: {_opcoes_do_insert()}"', '"cria um comando novo depois do selecionado"'))
    # editando pelo teclado
    add(_m("TAT45", "teclado", "a linha do Enter duplo traz \"Enter\" escrito à mão (o rótulo do controlador deixa de valer)", "T4b: os rótulos vêm do controlador, lidos na hora", ATD,
           '    enter = rotulo_da_tecla("ENTER")', '    enter = "Enter"'))
    add(_m("TAT46", "teclado", "a janela do Enter duplo vem escrita à mão (0,4 s)", "T4b: a janela do Enter duplo é lida do controlador na hora", ATD,
           "(em até {_segundos(_edicao.JANELA_ENTER_DUPLO)} s)", "(em até 0,4 s)"))
    add(_m("TAT47", "teclado", "a janela do Enter duplo é copiada na importação (trocar a fonte depois não muda a lista)", "T4b: a janela do Enter duplo é lida do controlador na hora", ATD,
           funcao=_copiado_na_importacao("def _da_edicao() -> tuple[Linha, ...]:", "_JANELA = _edicao.JANELA_ENTER_DUPLO", "_segundos(_edicao.JANELA_ENTER_DUPLO)", "_segundos(_JANELA)")))
    add(_m("TAT48", "teclado", "a linha do texto não cobre o Esc do campo de texto", "T4b: cada tecla do controlador está em uma linha da lista, e só uma", ATD,
           '_do_estado(Estado.TEXTO, ("ENTER", "ESC"))', '_do_estado(Estado.TEXTO, ("ENTER",))'))
    add(_m("TAT49", "teclado", "a linha do botão do mouse diz a frase da espera", "T4b: o que a lista diz da edição é a frase da barra de status do mesmo estado", ATD,
           'f"ao editar o botão do mouse: {_dica_da_edicao(Estado.BOTAO)}"', 'f"ao editar o botão do mouse: {_dica_da_edicao(Estado.ESPERA)}"'))
    add(_m("TAT50", "teclado", "a linha do tempo apertado cobre as teclas do estado da espera", "T4b: cada tecla do controlador é coberta no estado a que pertence", ATD,
           '_do_estado(Estado.TEMPO, ("LEFT"', '_do_estado(Estado.ESPERA, ("LEFT"'))
    add(_m("TAT51", "teclado", "a linha do tempo apertado esquece o apóstrofo", "T4b: cada tecla do controlador está em uma linha da lista, e só uma", ATD,
           '("LEFT", "RIGHT", "ENTER", "ESC", "\'")', '("LEFT", "RIGHT", "ENTER", "ESC")'))
    add(_m("TAT52", "teclado", "a linha da espera esquece a seta para a direita", "T4b: cada tecla do controlador está em uma linha da lista, e só uma", ATD,
           '_do_estado(Estado.ESPERA, ("LEFT", "RIGHT", "ENTER", "ESC"))', '_do_estado(Estado.ESPERA, ("LEFT", "ENTER", "ESC"))'))
    add(_m("TAT53", "teclado", "a linha de editar a tecla cobre o Esc, e não \"qualquer tecla\"", "T4b: cada tecla do controlador está em uma linha da lista, e só uma", ATD,
           '    tecla = ((Estado.TECLA, "*"),)', '    tecla = ((Estado.TECLA, "ESC"),)'))
    add(_m("TAT54", "teclado", "o Enter duplo se lê \"Enter Enter\", sem a vírgula", "T4b: o texto de cada linha é o da tabela esperada", ATD,
           'Linha("edicao.enter_duplo", f"{enter}, {enter}",', 'Linha("edicao.enter_duplo", f"{enter} {enter}",'))
    add(_m("TAT55", "teclado", "a linha do tempo apertado diz a frase da espera", "T4b: o que a lista diz da edição é a frase da barra de status do mesmo estado", ATD,
           'f"ao editar o tempo apertado: {_dica_da_edicao(Estado.TEMPO)}"', 'f"ao editar o tempo apertado: {_dica_da_edicao(Estado.ESPERA)}"'))
    add(_m("TAT56", "teclado", "a linha da espera diz a frase do tempo apertado", "T4b: o que a lista diz da edição é a frase da barra de status do mesmo estado", ATD,
           'f"ao editar a espera: {_dica_da_edicao(Estado.ESPERA)}"', 'f"ao editar a espera: {_dica_da_edicao(Estado.TEMPO)}"'))
    add(_m("TAT57", "teclado", "a linha do texto diz a frase do botão do mouse", "T4b: o que a lista diz da edição é a frase da barra de status do mesmo estado", ATD,
           'f"ao editar o texto: {_dica_da_edicao(Estado.TEXTO)}"', 'f"ao editar o texto: {_dica_da_edicao(Estado.BOTAO)}"'))
    # as Configurações
    add(_m("TAT58", "teclado", "as guias esquecem o End (a última guia)", "T4b: as teclas das guias vêm do módulo do foco, na hora", ATD,
           "_foco.TECLA_PRIMEIRA, _foco.TECLA_ULTIMA)", "_foco.TECLA_PRIMEIRA)"))
    add(_m("TAT59", "teclado", "as guias dizem → ← (a seguinte antes da anterior)", "T4b: as teclas das guias vêm do módulo do foco, na hora", ATD,
           "(_foco.TECLA_ANTERIOR, _foco.TECLA_SEGUINTE,", "(_foco.TECLA_SEGUINTE, _foco.TECLA_ANTERIOR,"))
    add(_m("TAT60", "teclado", "a linha que entra na página da guia traz a seta escrita à mão", "T4b: as teclas das guias vêm do módulo do foco, na hora", ATD,
           'Linha("config.entrar", rotulo_da_tecla(_foco.TECLA_ENTRAR),', 'Linha("config.entrar", "↓",'))
    add(_m("TAT61", "teclado", "as teclas das guias saem coladas, sem espaço entre elas", "T4b: as teclas de uma linha se leem separadas por espaço", ATD,
           '" ".join(rotulo_da_tecla(chave) for chave in guias)', '"".join(rotulo_da_tecla(chave) for chave in guias)'))
    add(_m("TAT62", "teclado", "as teclas das guias são copiadas na importação (trocar a fonte depois não muda a lista)", "T4b: as teclas das guias vêm do módulo do foco, na hora", ATD,
           funcao=_copiado_na_importacao("def _das_configuracoes() -> tuple[Linha, ...]:", "_GUIAS = (_foco.TECLA_ANTERIOR, _foco.TECLA_SEGUINTE, _foco.TECLA_PRIMEIRA, _foco.TECLA_ULTIMA)",
                                         "    guias = (_foco.TECLA_ANTERIOR, _foco.TECLA_SEGUINTE, _foco.TECLA_PRIMEIRA, _foco.TECLA_ULTIMA)", "    guias = _GUIAS")))
    # as teclas globais
    add(_m("TAT63", "teclado", "a tecla registrada aparece com os espaços das pontas", "T4b: a tecla aparece como o usuário a escreveu, sem os espaços das pontas", ATD,
           '    texto = valor.strip() if isinstance(valor, str) else ""', '    texto = valor if isinstance(valor, str) else ""'))
    add(_m("TAT64", "teclado", "a tecla em branco aparece em branco, sem dizer \"(sem tecla)\"", 'T4b: o que não tem tecla diz "(sem tecla)"', ATD,
           "    return texto or SEM_TECLA", "    return texto"))
    add(_m("TAT65", "teclado", "um valor que não é texto (número, lista) aparece como se fosse a tecla", 'T4b: o que não é uma tecla escrita diz "(sem tecla)"', ATD,
           '    texto = valor.strip() if isinstance(valor, str) else ""', '    texto = str(valor).strip() if valor else ""'))
    add(_m("TAT66", "teclado", "a tecla que falta no mapeamento derruba a lista (KeyError)", 'T4b: só a tecla que falta diz "(sem tecla)", as outras seguem', ATD,
           "    valor = globais.get(chave)", "    valor = globais[chave]"))
    add(_m("TAT67", "teclado", "montar a lista tira as teclas do mapeamento que o chamador passou", "T4b: a chamada não mexe no argumento", ATD,
           "    valor = globais.get(chave)", "    valor = globais.pop(chave, None)"))
    add(_m("TAT68", "teclado", "um mapeamento vazio (nenhuma tecla registrada) é tratado como \"sem gerenciador de teclas globais\"", "T4b: sem teclas registradas as cinco dizem (sem tecla); só sem o gerenciador a seção some", ATD,
           "    if globais is None:", "    if not globais:"))
    add(_m("TAT69", "teclado", "as teclas globais seguem os rótulos da ativação, e não a ordem dela", "T4b: as teclas globais seguem a ordem da ativação, lida na hora", ATD,
           "for chave in _ativacao.ORDEM_CONTROLE]", "for chave in _ativacao.ROTULOS_CONTROLE]"))
    add(_m("TAT70", "teclado", "a ordem das teclas globais é copiada na importação (trocar a fonte depois não muda a lista)", "T4b: as teclas globais seguem a ordem da ativação, lida na hora", ATD,
           funcao=_copiado_na_importacao("def _tecla_registrada(globais: Mapping[str, object], chave: str) -> str:", "_ORDEM = tuple(_ativacao.ORDEM_CONTROLE)",
                                         "for chave in _ativacao.ORDEM_CONTROLE]", "for chave in _ORDEM]")))
    add(_m("TAT71", "teclado", "os rótulos dos controles entram na lista com a inicial maiúscula", "T4b: o que cada tecla global faz é o rótulo da ativação, em minúscula", ATD,
           "_com_minuscula(_ativacao.ROTULOS_CONTROLE[chave])", "_ativacao.ROTULOS_CONTROLE[chave]"))
    add(_m("TAT72", "teclado", "os rótulos dos controles são copiados na importação (trocar a fonte depois não muda a lista)", "T4b: os rótulos das teclas globais são lidos da ativação na hora", ATD,
           funcao=_copiado_na_importacao("def _tecla_registrada(globais: Mapping[str, object], chave: str) -> str:", "_ROTULOS = dict(_ativacao.ROTULOS_CONTROLE)",
                                         "_ativacao.ROTULOS_CONTROLE[chave]", "_ROTULOS[chave]")))
    add(_m("TAT73", "teclado", "sem o gerenciador de teclas globais a seção diz que as teclas valem em segundo plano", "T4b: sem o gerenciador a seção diz que está indisponível", ATD,
           'return Secao("globais", "Teclas globais", (), NOTA_SEM_GLOBAIS)', 'return Secao("globais", "Teclas globais", (), NOTA_DAS_GLOBAIS)'))
    add(_m("TAT74", "teclado", "com o gerenciador a seção diz que as teclas estão indisponíveis", "T4b: com o gerenciador a seção diz que valem em segundo plano", ATD,
           'tuple(linhas), NOTA_DAS_GLOBAIS)', 'tuple(linhas), NOTA_SEM_GLOBAIS)'))
    add(_m("TAT75", "teclado", "a lista esquece a linha da tecla de cada automação", "T4b: a seção das teclas globais traz a linha da automação", ATD,
           '    linhas.append(Linha("globais.automacao",', '    (Linha("globais.automacao",'))
    # as seções
    add(_m("TAT76", "teclado", "a seção da lista de comandos vem antes da seção da janela", "T4b: as cinco seções na ordem", ATD,
           L('        Secao("janela", "Em qualquer lugar da janela", _da_janela()),', '        Secao("lista", "Lista de comandos (com o foco nela)", _da_lista()),'),
           L('        Secao("lista", "Lista de comandos (com o foco nela)", _da_lista()),', '        Secao("janela", "Em qualquer lugar da janela", _da_janela()),')))
    add(_m("TAT77", "teclado", "a lista esquece a seção das teclas globais", "T4b: as cinco seções na ordem", ATD,
           L("        _das_globais(globais),", "    )"), "    )"))
    # as teclas de controle que o plano registrou
    add(_m("TAT78", "teclado", "as teclas de controle vêm só das ações de mapa (nenhuma tecla de controle é registrada)", "T4b: a lista usa as teclas de controle que o plano registrou", ATD,
           "for registro in registros if not registro.e_mapa}", "for registro in registros if registro.e_mapa}"))
    add(_m("TAT79", "teclado", "a tecla de controle registrada vira o nome do controle (\"Parar tudo agora\")", "T4b: a lista usa a tecla que o plano registrou", ATD,
           "{registro.acao: registro.tecla for", "{registro.acao: registro.nome for"))
    add(_m("TAT80", "teclado", "o controle que ficou sem tecla no plano derruba a lista (KeyError)", "T4b: a tecla vazia, inválida ou repetida não aparece", ATD,
           "ACAO_DO_CONTROLE.items() if acao in por_acao}", "ACAO_DO_CONTROLE.items()}"))
    add(_m("TAT81", "teclado", "as teclas de controle voltam com o nome da ação (\"control:pause\") em vez da chave de configuração", "T4b: as teclas voltam na chave de configuração (\"pause\")", ATD,
           "return {chave: por_acao[acao] for", "return {acao: por_acao[acao] for"))
    # o HTML
    add(_m("TAT82", "teclado", "o HTML não escapa nada (o que o usuário escreveu numa tecla vira marca)", "T4b: tudo vai escapado no HTML", ATD,
           "    return html.escape(texto, quote=False)", "    return texto"))
    add(_m("TAT83", "teclado", "o HTML não escapa as teclas de uma linha", "T4b: tudo vai escapado no HTML", ATD,
           "<td><b>{_escapado(linha.teclas)}</b></td>", "<td><b>{linha.teclas}</b></td>"))
    add(_m("TAT84", "teclado", "o HTML não escapa o que a linha faz", "T4b: tudo vai escapado no HTML", ATD,
           "<td>{_escapado(linha.faz)}</td>", "<td>{linha.faz}</td>"))
    add(_m("TAT85", "teclado", "o HTML não escapa o título da seção", "T4b: tudo vai escapado no HTML", ATD,
           "<h3>{_escapado(secao.titulo)}</h3>", "<h3>{secao.titulo}</h3>"))
    add(_m("TAT86", "teclado", "o HTML não escapa a nota da seção", "T4b: tudo vai escapado no HTML", ATD,
           "<p>{_escapado(secao.nota)}</p>", "<p>{secao.nota}</p>"))
    add(_m("TAT87", "teclado", "toda seção ganha um parágrafo de nota, mesmo sem nota", "T4b: só a seção que tem nota ganha o parágrafo", ATD,
           "        if secao.nota:", "        if True:"))
    add(_m("TAT88", "teclado", "toda seção ganha uma tabela, mesmo sem linhas", "T4b: só a seção que tem linhas ganha a tabela", ATD,
           "        if secao.linhas:", "        if True:"))
    add(_m("TAT89", "teclado", "a tabela do HTML põe o que a linha faz na primeira coluna e as teclas na segunda", "T4b: as teclas na primeira coluna, em negrito, e o que fazem na segunda", ATD,
           "<td><b>{_escapado(linha.teclas)}</b></td><td>{_escapado(linha.faz)}</td>", "<td><b>{_escapado(linha.faz)}</b></td><td>{_escapado(linha.teclas)}</td>"))
    add(_m("TAT90", "teclado", "a tabela do HTML ganha uma cor de fundo fixa (ilegível no tema escuro)", "T4b: o HTML não fixa cor nem estilo, valem as do tema", ATD,
           '<table cellspacing="0" cellpadding="4">', '<table cellspacing="0" cellpadding="4" bgcolor="#ffffff">'))
    # a dica dos botões
    add(_m("TAT91", "teclado", "a dica do botão mantém os espaços das pontas da tecla", "T4b: a dica é \"texto (tecla)\", com a tecla sem os espaços das pontas", ATD,
           '    tecla = tecla.strip() if isinstance(tecla, str) else ""', '    tecla = tecla if isinstance(tecla, str) else ""'))
    add(_m("TAT92", "teclado", "o botão sem tecla ganha parênteses vazios", "T4b: sem tecla, a dica é o texto de sempre", ATD,
           '    return f"{texto} ({tecla})" if tecla else texto', '    return f"{texto} ({tecla})"'))
    add(_m("TAT93", "teclado", "a tecla da dica vem entre colchetes em vez de parênteses", "T4b: a dica é \"texto (tecla)\"", ATD,
           'f"{texto} ({tecla})" if tecla', 'f"{texto} [{tecla}]" if tecla'))
    add(_m("TAT94", "teclado", "a tecla da dica vem colada ao texto, sem espaço antes do parêntese", "T4b: a dica é \"texto (tecla)\"", ATD,
           'f"{texto} ({tecla})" if tecla', 'f"{texto}({tecla})" if tecla'))
    add(_m("TAT95", "teclado", "a dica do tutorial traz o F1 escrito à mão (trocar a tecla da lista não a muda)", "T4b: a tecla da lista é uma só, na linha, no tutorial e na regra do F1", ATD,
           'f"{TECLA_DA_LISTA} mostra os atalhos do teclado"', '"F1 mostra os atalhos do teclado"'))
    add(_m("TAT96", "teclado", "a dica do tutorial diz que o F1 abre a ajuda, e não a lista de atalhos", "T4b: a dica do tutorial diz que o F1 mostra os atalhos do teclado", ATD,
           "mostra os atalhos do teclado", "abre a ajuda"))
    # quando o F1 abre a lista
    add(_m("TAT97", "teclado", "o F1 sem tecla (None) derruba o filtro de eventos", "T4b: só o F1 sozinho abre a lista e a regra nunca quebra", ATD,
           "    if tecla is None or tecla.nome != TECLA_DA_LISTA or", "    if tecla.nome != TECLA_DA_LISTA or"))
    add(_m("TAT98", "teclado", "a lista abre com qualquer tecla que NÃO seja o F1", "T4b: só o F1 sozinho abre a lista", ATD,
           "tecla.nome != TECLA_DA_LISTA", "tecla.nome == TECLA_DA_LISTA"))
    add(_m("TAT99", "teclado", "Ctrl+F1 também abre a lista", "T4b: o F1 com modificador não abre a lista", ATD,
           "or tecla.ctrl or tecla.shift or tecla.alt:", "or tecla.shift or tecla.alt:"))
    add(_m("TAT100", "teclado", "Shift+F1 também abre a lista", "T4b: o F1 com modificador não abre a lista", ATD,
           "or tecla.ctrl or tecla.shift or tecla.alt:", "or tecla.ctrl or tecla.alt:"))
    add(_m("TAT101", "teclado", "Alt+F1 também abre a lista", "T4b: o F1 com modificador não abre a lista", ATD,
           "or tecla.ctrl or tecla.shift or tecla.alt:", "or tecla.ctrl or tecla.shift:"))
    add(_m("TAT102", "teclado", "o F1 abre a lista também a partir de um diálogo (abriria uma segunda sobre a primeira)", "T4b: o F1 só abre a lista de um widget da janela principal", ATD,
           "    return bool(da_janela) and not repeticao and not editando", "    return not repeticao and not editando"))
    add(_m("TAT103", "teclado", "segurar o F1 abre a lista de novo a cada repetição", "T4b: o F1 segurado abre a lista uma vez só", ATD,
           "    return bool(da_janela) and not repeticao and not editando", "    return bool(da_janela) and not editando"))
    add(_m("TAT104", "teclado", "o F1 abre a lista no meio de uma edição pelo teclado", "T4b: o F1 não abre a lista no meio de uma edição", ATD,
           "    return bool(da_janela) and not repeticao and not editando", "    return bool(da_janela) and not repeticao"))
    add(_m("TAT105", "teclado", "basta uma das três condições (janela, sem repetição ou fora de edição) para o F1 abrir a lista", "T4b: o F1 só abre quando as três condições valem juntas", ATD,
           "    return bool(da_janela) and not repeticao and not editando", "    return bool(da_janela) or (not repeticao and not editando)"))
    add(_m("TAT106", "teclado", "a regra devolve o próprio objeto que veio em `da_janela`, e não um verdadeiro ou falso", "T4b: a regra sempre devolve um bool", ATD,
           "    return bool(da_janela) and not repeticao and not editando", "    return da_janela and not repeticao and not editando"))
    # o som de confirmação
    add(_m("TAT107", "teclado", "sem opções (None) o som derruba o aviso (AttributeError)", "T4b: opções ausentes ou de outro tipo deixam o som ligado", ATD,
           L("    if not isinstance(opcoes, Mapping):", "        return True", "    return opcoes.get(CHAVE_DO_SOM, True) is not False"),
           "    return opcoes.get(CHAVE_DO_SOM, True) is not False"))
    add(_m("TAT108", "teclado", "o zero conta como som desligado", "T4b: só o falso exato desliga o som", ATD,
           "opcoes.get(CHAVE_DO_SOM, True) is not False", "opcoes.get(CHAVE_DO_SOM, True) != False  # noqa: E712"))
    add(_m("TAT109", "teclado", "qualquer valor falso (zero, texto vazio, lista vazia) desliga o som", "T4b: só o falso exato desliga o som", ATD,
           "    return opcoes.get(CHAVE_DO_SOM, True) is not False", "    return bool(opcoes.get(CHAVE_DO_SOM, True))"))
    add(_m("TAT110", "teclado", "sem a chave nas opções o som fica desligado", "T4b: o som é ligado de fábrica", ATD,
           "opcoes.get(CHAVE_DO_SOM, True) is not False", "opcoes.get(CHAVE_DO_SOM, False) is not False"))
    add(_m("TAT111", "teclado", "opções de outro tipo (lista, texto) deixam o som desligado", "T4b: opções ausentes ou de outro tipo deixam o som ligado", ATD,
           L("    if not isinstance(opcoes, Mapping):", "        return True"), L("    if not isinstance(opcoes, Mapping):", "        return False")))
    add(_m("TAT112", "teclado", "só um dict (e não outro mapeamento) vale como opções do som", "T4b: qualquer mapeamento de opções vale", ATD,
           "isinstance(opcoes, Mapping)", "isinstance(opcoes, dict)"))
    # os dados da lista são imutáveis
    add(_m("TAT113", "teclado", "a linha da lista deixa de ser imutável", "T4b: linhas e seções são imutáveis", ATD,
           L("@dataclass(frozen=True)", "class Linha:"), L("@dataclass", "class Linha:")))
    add(_m("TAT114", "teclado", "a seção da lista deixa de ser imutável", "T4b: linhas e seções são imutáveis", ATD,
           L("@dataclass(frozen=True)", "class Secao:"), L("@dataclass", "class Secao:")))

    # ---- (T4b) a parte do T4b que usa o Qt (atalhos_ui.py): o F1, a lista, o foco que volta, o Esc que cede, os balões e o bip. Provada sem o Qt de verdade por
    # tests/unit/test_atalhos_ui_regras.py (os widgets são de mentira e o módulo é chamado como função solta), por tests/static/test_ligacao_atalhos.py (o código-fonte) e por
    # tests/unit/test_atalhos_provas.py. Os testes de janela (tests/gui/test_atalhos_janela.py) só o Actions roda: o que só eles pegariam NÃO entra aqui.
    AUI = "automationstudio/atalhos_ui.py"
    # as constantes: os nomes que os testes de janela e o aplicativo usam, e quais ações da barra ganham a tecla no balão
    add(_m("TAU01", "teclado", "a janela da lista passa a se chamar só \"Atalhos\"", "T4b-1: a lista se chama \"Atalhos do teclado\"", AUI,
           'TITULO = "Atalhos do teclado"', 'TITULO = "Atalhos"'))
    add(_m("TAU02", "teclado", "o nome do objeto do diálogo muda (quem procura a lista por ele não a acha)", "T4b: o diálogo se acha por `dialogoDosAtalhos`", AUI,
           'NOME_DO_DIALOGO = "dialogoDosAtalhos"', 'NOME_DO_DIALOGO = "dialogoDeAtalhos"'))
    add(_m("TAU03", "teclado", "o nome do objeto do leitor de texto muda", "T4b: o texto se acha por `textoDosAtalhos`", AUI,
           'NOME_DO_TEXTO = "textoDosAtalhos"', 'NOME_DO_TEXTO = "textoDeAtalhos"'))
    add(_m("TAU04", "teclado", "o nome do objeto do botão Fechar muda", "T4b: o botão se acha por `fecharOsAtalhos`", AUI,
           'NOME_DO_BOTAO = "fecharOsAtalhos"', 'NOME_DO_BOTAO = "fecharAtalhos"'))
    add(_m("TAU05", "teclado", "as Configurações deixam de mostrar a tecla (Ctrl+,) no balão", "T4b-5: o balão mostra a tecla que de fato aciona o botão", AUI,
           '_ACOES_DO_QT = ("act_undo", "act_redo", "btn_settings")', '_ACOES_DO_QT = ("act_undo", "act_redo")'))
    add(_m("TAU06", "teclado", "o Refazer deixa de mostrar a tecla (Ctrl+Y) no balão", "T4b-5: o balão mostra a tecla que de fato aciona o botão", AUI,
           '_ACOES_DO_QT = ("act_undo", "act_redo", "btn_settings")', '_ACOES_DO_QT = ("act_undo", "btn_settings")'))
    add(_m("TAU07", "teclado", "o botão de gravar mostra a tecla de cancelar a gravação, e o de cancelar, a de gravar", "T4b-5: o balão de cada botão mostra a tecla DELE", AUI,
           '(("btn_record", "record_toggle"), ("btn_cancel_record", "record_cancel"),', '(("btn_record", "record_cancel"), ("btn_cancel_record", "record_toggle"),'))
    add(_m("TAU08", "teclado", "o Parar tudo mostra a tecla de pausar", "T4b-5: o balão de cada botão mostra a tecla DELE", AUI,
           '("btn_emergency", "emergency"))', '("btn_emergency", "pause"))'))
    add(_m("TAU09", "teclado", "o nome da ação do Tutorial muda (o aviso do F1 não chega a botão nenhum)", "T4b-6: o balão do Tutorial diz onde está a lista", AUI,
           '_TUTORIAL = "btn_tutorial"', '_TUTORIAL = "btn_ajuda"'))
    add(_m("TAU10", "teclado", "o Tutorial sai da lista das ações que ganham balão", "T4b-6: o balão do Tutorial diz onde está a lista", AUI,
           "_TODAS_AS_ACOES = (*_ACOES_DO_QT, _TUTORIAL, *_CHAVE_DO_CONTROLE)", "_TODAS_AS_ACOES = (*_ACOES_DO_QT, *_CHAVE_DO_CONTROLE)"))
    add(_m("TAU11", "teclado", "os botões de controle saem da lista das ações que ganham balão", "T4b-5: gravar, cancelar a gravação e Parar tudo mostram a tecla do plano", AUI,
           "_TODAS_AS_ACOES = (*_ACOES_DO_QT, _TUTORIAL, *_CHAVE_DO_CONTROLE)", "_TODAS_AS_ACOES = (*_ACOES_DO_QT, _TUTORIAL)"))
    # o que vai para o log e o decorador que segura o que o Qt chama
    add(_m("TAU12", "teclado", "a linha de erro do log perde o marcador `erro=` (a conferência dos testes de janela não a reconheceria mais)",
           "T4b: toda exceção vai ao log como `TECLADO_ATALHOS erro=<tipo>: <mensagem> onde=<função>`", AUI,
           'f"TECLADO_ATALHOS erro={type(erro).__name__}: {erro} onde={onde}"', 'f"TECLADO_ATALHOS falha={type(erro).__name__}: {erro} onde={onde}"'))
    add(_m("TAU13", "teclado", "a linha de erro do log perde o nome do tipo da exceção", "T4b: o log diz o tipo do erro", AUI,
           'erro={type(erro).__name__}: {erro} onde={onde}"', 'erro={erro} onde={onde}"'))
    add(_m("TAU14", "teclado", "a linha de erro do log perde o lugar onde falhou", "T4b: o log diz ONDE falhou", AUI,
           ' onde={onde}")', '")'))
    add(_m("TAU15", "teclado", "o marcador do módulo no log muda (a conferência `sem_erro_do_teclado` procura `TECLADO_ATALHOS`)", "T4b: a marca do log é `TECLADO_ATALHOS`", AUI,
           'f"TECLADO_ATALHOS erro=', 'f"TECLADO_ATALHO erro='))
    add(_m("TAU16", "teclado", "o decorador só segura o RuntimeError (qualquer outro erro escapa para o Qt)", "T4b: nenhuma exceção sai de um filtro ou slot do Qt", AUI,
           "            except Exception as erro:  # noqa: BLE001 - um slot ou filtro do Qt que levanta pode derrubar o aplicativo inteiro",
           "            except RuntimeError as erro:  # noqa: BLE001 - um slot ou filtro do Qt que levanta pode derrubar o aplicativo inteiro"))
    add(_m("TAU17", "teclado", "a exceção de um filtro ou slot some sem ir para o log", "T4b: o erro é registrado, nunca engolido calado", AUI,
           L("                _registrar(funcao.__name__, erro)", "                return padrao"), "                return padrao"))
    add(_m("TAU18", "teclado", "o valor que sai no lugar da exceção deixa de ser o do decorador (sempre None)", "T4b: cada peça devolve o seu valor seguro quando falha (o filtro, False)", AUI,
           L("                return padrao", "        return embrulho"), L("                return None", "        return embrulho")))
    add(_m("TAU19", "teclado", "o log diz sempre `embrulho` no lugar do nome da função que falhou", "T4b: o log diz ONDE falhou", AUI,
           "                _registrar(funcao.__name__, erro)", '                _registrar("embrulho", erro)'))
    # a pergunta "o widget ainda existe?"
    add(_m("TAU20", "teclado", "um widget None conta como vivo", "T4b: o pedido adiado confere que o widget ainda existe", AUI,
           L("    if widget is None:", "        return False"), L("    if widget is None:", "        return True")))
    add(_m("TAU21", "teclado", "um widget já destruído (RuntimeError ao perguntar o nome) conta como vivo", "T4b: a lista pode fechar (e ser apagada) antes de um pedido adiado rodar", AUI,
           L("    except RuntimeError:", "        return False"), L("    except RuntimeError:", "        return True")))
    add(_m("TAU22", "teclado", "o RuntimeError de um widget destruído deixa de ser tratado (escapa)", "T4b: a lista pode fechar (e ser apagada) antes de um pedido adiado rodar", AUI,
           "    except RuntimeError:", "    except ValueError:"))
    add(_m("TAU23", "teclado", "a pergunta ao objeto de C++ some (um widget destruído nunca é notado)", "T4b: a lista pode fechar (e ser apagada) antes de um pedido adiado rodar", AUI,
           "        widget.objectName()", "        pass"))
    # o tradutor de teclas e o código da tecla
    add(_m("TAU24", "teclado", "o tradutor de teclas é refeito a cada tecla (ele lê todos os `Key_*` do Qt)", "T4b: um tradutor só para o aplicativo, criado na primeira tecla", AUI,
           L("    if _TRADUTOR is None:", "        _TRADUTOR = TradutorDeTeclas(Qt)"), L("    if True:", "        _TRADUTOR = TradutorDeTeclas(Qt)")))
    add(_m("TAU25", "teclado", "o tradutor é criado com o módulo errado do Qt (as teclas não são achadas)", "T4b: o tradutor lê os `Key_*` do `Qt`", AUI,
           "_TRADUTOR = TradutorDeTeclas(Qt)", "_TRADUTOR = TradutorDeTeclas(QEvent)"))
    add(_m("TAU26", "teclado", "o código da tecla é lido com int() direto (um enum do PySide6 novo que não é inteiro estoura)", "T4b: o código da tecla como número, qualquer que seja a forma do enum", AUI,
           '    return int(getattr(valor, "value", valor))', "    return int(valor)"))
    add(_m("TAU27", "teclado", "o código da tecla é lido só por `.value` (um número simples estoura)", "T4b: o código da tecla como número, qualquer que seja a forma do enum", AUI,
           '    return int(getattr(valor, "value", valor))', "    return int(valor.value)"))
    # as teclas de controle de hoje
    add(_m("TAU28", "teclado", "com o gerenciador de teclas globais disponível a lista diz que não há teclas globais (e sem ele, lê o plano)", "T4b-3: só quem registrou a tecla a promete", AUI,
           "    if not janela.hotkey_manager.available:", "    if janela.hotkey_manager.available:"))
    add(_m("TAU29", "teclado", "sem o gerenciador as teclas globais viram um dicionário vazio (e a lista, uma seção vazia, no lugar do aviso)", "T4b-3: sem o gerenciador nenhuma tecla de controle é prometida e a lista diz isso", AUI,
           L("    if not janela.hotkey_manager.available:", "        return None"), L("    if not janela.hotkey_manager.available:", "        return {}")))
    add(_m("TAU30", "teclado", "o plano de ativação é lido mesmo sem o gerenciador de teclas globais", "T4b-3: sem o gerenciador o plano nem é lido", AUI,
           L("    if not janela.hotkey_manager.available:", "        return None", "    return teclas_de_controle("), "    return teclas_de_controle("))
    add(_m("TAU31", "teclado", "as teclas de controle ignoram o plano (a lista e os balões mostram só as de fábrica de um plano vazio)", "T4b-3: a lista traz as teclas que o plano registrou HOJE", AUI,
           "    return teclas_de_controle(janela.ativacao.plano().registros)", "    return teclas_de_controle([])"))
    # a pergunta que o Esc do aplicativo faz
    add(_m("TAU32", "teclado", "se a pergunta da lista aberta falha, ela responde que a lista está aberta (o Esc cederia para sempre)", "T4b: o erro vale como lista fechada", AUI,
           L("@_seguro(False)", "def lista_aberta(janela) -> bool:"), L("@_seguro(True)", "def lista_aberta(janela) -> bool:")))
    add(_m("TAU33", "teclado", "a lista escondida (já fechando, ainda não apagada) conta como aberta", "T4b: o Esc só cede enquanto a lista está VISÍVEL", AUI,
           "    return _vivo(dialogo) and bool(dialogo.isVisible())", "    return _vivo(dialogo)"))
    add(_m("TAU34", "teclado", "sem lista nenhuma a pergunta erra (None não tem `isVisible`) e o erro vai para o log", "T4b: sem lista a resposta é não, e sem barulho no log", AUI,
           "    return _vivo(dialogo) and bool(dialogo.isVisible())", "    return bool(dialogo.isVisible())"))
    add(_m("TAU35", "teclado", "a pergunta olha outro atributo da janela (nunca acha a lista)", "T4b: a janela guarda a lista em `_dialogo_dos_atalhos`", AUI,
           L('    dialogo = getattr(janela, "_dialogo_dos_atalhos", None)', "    return _vivo(dialogo)"), L('    dialogo = getattr(janela, "_dialogo_atalhos", None)', "    return _vivo(dialogo)")))
    # o F1 no filtro de eventos
    add(_m("TAU36", "teclado", "um erro no tratamento do F1 consome a tecla (devolve True no lugar de False)", "T4b: se a lista não abriu, o F1 não é consumido", AUI,
           L("@_seguro(False)", "def tratar_o_f1(janela, objeto, evento) -> bool:"), L("@_seguro(True)", "def tratar_o_f1(janela, objeto, evento) -> bool:")))
    add(_m("TAU37", "teclado", "o F1 é tratado na SOLTURA da tecla, e não no aperto", "T4b-1: a lista abre no aperto do F1", AUI,
           "    if evento.type() != QEvent.KeyPress or not isinstance(objeto, QWidget):", "    if evento.type() != QEvent.KeyRelease or not isinstance(objeto, QWidget):"))
    add(_m("TAU38", "teclado", "qualquer objeto (não só um widget) entra na regra do F1", "T4b-1: o filtro só olha o que é widget", AUI,
           "    if evento.type() != QEvent.KeyPress or not isinstance(objeto, QWidget):", "    if evento.type() != QEvent.KeyPress:"))
    add(_m("TAU39", "teclado", "todo evento (não só o aperto de tecla) é traduzido como se fosse uma tecla", "T4b-1: o que não é o aperto de uma tecla passa adiante sem tradução", AUI,
           "    if evento.type() != QEvent.KeyPress or not isinstance(objeto, QWidget):", "    if not isinstance(objeto, QWidget):"))
    add(_m("TAU40", "teclado", "Win+F1 (a tecla do Windows) abre a lista", "T4b-1: só o F1 sozinho abre a lista", AUI,
           L("    if evento.modifiers() & Qt.MetaModifier:   # a tradução não conhece o Meta (a tecla do Windows): Win+F1 não é o F1", "        return False", "    tecla = _tradutor().traduzir(evento)"),
           "    tecla = _tradutor().traduzir(evento)"))
    add(_m("TAU41", "teclado", "a guarda do Win+F1 olha o Ctrl no lugar da tecla do Windows", "T4b-1: só o F1 sozinho abre a lista", AUI,
           "    if evento.modifiers() & Qt.MetaModifier:   # a tradução", "    if evento.modifiers() & Qt.ControlModifier:   # a tradução"))
    add(_m("TAU42", "teclado", "a repetição da tecla segurada nunca é avisada à regra (o F1 segurado abre a lista de novo)", "T4b-1: segurar o F1 abre a lista uma vez só", AUI,
           "f1_abre_a_lista(tecla, evento.isAutoRepeat(), objeto.window() is janela, janela._teclado_editando())", "f1_abre_a_lista(tecla, False, objeto.window() is janela, janela._teclado_editando())"))
    add(_m("TAU43", "teclado", "o F1 abre a lista de qualquer janela do aplicativo (os diálogos também)", "T4b-1: só um widget da janela principal abre a lista", AUI,
           "f1_abre_a_lista(tecla, evento.isAutoRepeat(), objeto.window() is janela, janela._teclado_editando())", "f1_abre_a_lista(tecla, evento.isAutoRepeat(), True, janela._teclado_editando())"))
    add(_m("TAU44", "teclado", "só a própria janela principal (e não os widgets dentro dela) abre a lista", "T4b-1: o F1 abre a lista de qualquer widget da janela principal", AUI,
           "objeto.window() is janela, janela._teclado_editando())", "objeto is janela, janela._teclado_editando())"))
    add(_m("TAU45", "teclado", "o F1 abre a lista no meio de uma edição pelo teclado", "T4b-1: dentro de uma edição pelo teclado o F1 é uma tecla como as outras", AUI,
           "objeto.window() is janela, janela._teclado_editando())", "objeto.window() is janela, False)"))
    add(_m("TAU46", "teclado", "o F1 é consumido mesmo quando a lista não abriu", "T4b-1: se a lista não abriu, o F1 não é consumido", AUI,
           "    return abrir_a_lista(janela) is not None", "    return True"))
    add(_m("TAU47", "teclado", "o F1 só é consumido quando a lista FALHOU em abrir", "T4b-1: o F1 que abre a lista é consumido", AUI,
           "    return abrir_a_lista(janela) is not None", "    return abrir_a_lista(janela) is None"))
    add(_m("TAU48", "teclado", "qualquer tecla de qualquer widget da janela abre a lista (a regra do F1 deixa de ser consultada)", "T4b-1: só o F1 abre a lista", AUI,
           "    if not f1_abre_a_lista(tecla, evento.isAutoRepeat(), objeto.window() is janela, janela._teclado_editando()):", "    if False:"))
    add(_m("TAU49", "teclado", "a tecla traduzida some (a regra do F1 nunca recebe uma tecla)", "T4b-1: o F1 abre a lista", AUI,
           "    tecla = _tradutor().traduzir(evento)\n    if not f1_abre_a_lista", "    tecla = None\n    if not f1_abre_a_lista"))
    # abrir a lista
    add(_m("TAU50", "teclado", "um erro ao abrir a lista devolve False no lugar de None (o F1 seria consumido sem a lista ter aberto)", "T4b-1: abrir_a_lista devolve None se não abriu", AUI,
           L("@_seguro(None)", "def abrir_a_lista(janela):"), L("@_seguro(False)", "def abrir_a_lista(janela):")))
    add(_m("TAU51", "teclado", "a lista escondida (já fechando) é reaproveitada no lugar de abrir outra", "T4b-1: só a lista VISÍVEL é reaproveitada", AUI,
           "    if _vivo(existente) and existente.isVisible():", "    if _vivo(existente):"))
    add(_m("TAU52", "teclado", "com a lista aberta, o F1 não a traz para a frente", "T4b-1: com a lista aberta o F1 só a traz para a frente", AUI,
           "        existente.raise_()\n", "        pass\n"))
    add(_m("TAU53", "teclado", "com a lista aberta, o F1 não a ativa", "T4b-1: com a lista aberta o F1 só a traz para a frente", AUI,
           "        existente.activateWindow()\n", "        pass\n"))
    add(_m("TAU54", "teclado", "com a lista aberta, o F1 abre outra por cima (o reaproveitamento não devolve a existente)", "T4b-1: a lista é uma só", AUI,
           L("        existente.activateWindow()", "        return existente"), "        existente.activateWindow()"))
    add(_m("TAU55", "teclado", "o foco de antes da lista não é guardado (ele nunca volta a quem o tinha)", "T4b-1: o foco volta a quem o tinha", AUI,
           "    anterior = QApplication.focusWidget()", "    anterior = None"))
    add(_m("TAU56", "teclado", "a lista é montada sem as teclas de controle de hoje", "T4b-3: cada abertura monta o texto de novo, com as teclas de hoje", AUI,
           "html_da_lista(secoes(teclas_globais(janela)))", "html_da_lista(secoes(None))"))
    add(_m("TAU57", "teclado", "a janela não guarda a lista (não há como saber que ela está aberta, e o F1 abre outra)", "T4b-1: a janela guarda a lista aberta", AUI,
           "    janela._dialogo_dos_atalhos = dialogo\n", ""))
    add(_m("TAU58", "teclado", "o fechamento da lista não é ligado (o foco não volta e o diálogo não é descartado)", "T4b-1: ao fechar a lista o foco volta e o diálogo é descartado", AUI,
           "    dialogo.finished.connect(lambda *_: _ao_fechar(janela, dialogo, anterior))\n", ""))
    add(_m("TAU59", "teclado", "a lista abre com exec() (um laço de eventos aninhado dentro do filtro do F1)", "T4b: nada aqui abre um laço aninhado (o F1 chega por dentro de um filtro)", AUI,
           "    dialogo.open()", "    dialogo.exec()"))
    add(_m("TAU60", "teclado", "a lista abre com show() (não é modal para a janela principal)", "T4b-1: a lista é modal só para a janela principal (open)", AUI,
           "    dialogo.open()", "    dialogo.show()"))
    add(_m("TAU61", "teclado", "abrir a lista não devolve o diálogo (None): o F1 nunca é consumido", "T4b-1: abrir_a_lista devolve o diálogo que abriu", AUI,
           L("    dialogo.open()", "    return dialogo"), L("    dialogo.open()", "    return None")))
    add(_m("TAU62", "teclado", "a lista nasce sem pai (não é filha da janela principal)", "T4b-1: a lista é filha da janela principal", AUI,
           "DialogoDosAtalhos(janela, html_da_lista(", "DialogoDosAtalhos(None, html_da_lista("))
    add(_m("TAU63", "teclado", "o fechamento recebe nenhum widget de antes (em vez do que tinha o foco)", "T4b-1: o foco volta a quem o tinha", AUI,
           "_ao_fechar(janela, dialogo, anterior))", "_ao_fechar(janela, dialogo, None))"))
    # devolver o foco
    add(_m("TAU64", "teclado", "um widget destruído (ou None) conta como apto a receber o foco", "T4b-1: só o widget que ainda existe recebe o foco de volta", AUI,
           "    return _vivo(widget) and bool(widget.isVisible()) and bool(widget.isEnabled())", "    return bool(widget.isVisible()) and bool(widget.isEnabled())"))
    add(_m("TAU65", "teclado", "um widget escondido conta como apto a receber o foco", "T4b-1: o widget escondido não recebe o foco de volta", AUI,
           "    return _vivo(widget) and bool(widget.isVisible()) and bool(widget.isEnabled())", "    return _vivo(widget) and bool(widget.isEnabled())"))
    add(_m("TAU66", "teclado", "um widget desabilitado conta como apto a receber o foco", "T4b-1: o widget desabilitado não recebe o foco de volta", AUI,
           "    return _vivo(widget) and bool(widget.isVisible()) and bool(widget.isEnabled())", "    return _vivo(widget) and bool(widget.isVisible())"))
    add(_m("TAU67", "teclado", "basta estar visível OU habilitado para receber o foco", "T4b-1: o widget precisa estar visível E habilitado", AUI,
           "bool(widget.isVisible()) and bool(widget.isEnabled())", "bool(widget.isVisible()) or bool(widget.isEnabled())"))
    add(_m("TAU68", "teclado", "sem o widget de antes o foco não volta a ninguém (a lista de comandos deixa de ser o destino)", "T4b-1: sem o widget de antes o foco vai para a lista de comandos", AUI,
           "    alvo = anterior if _aceita_foco(anterior) else janela.command_table.table", "    alvo = anterior"))
    add(_m("TAU69", "teclado", "o destino de reserva é o painel da lista de comandos, e não a tabela", "T4b-1: o destino de reserva é a tabela de comandos", AUI,
           "else janela.command_table.table", "else janela.command_table"))
    add(_m("TAU70", "teclado", "o foco volta sempre à tabela, mesmo quando estava num botão da barra ou num campo da barra lateral", "T4b-1: o foco volta a quem o tinha", AUI,
           "    alvo = anterior if _aceita_foco(anterior) else janela.command_table.table", "    alvo = janela.command_table.table"))
    add(_m("TAU71", "teclado", "o foco é dado a um alvo escondido ou desabilitado (a conferência some)", "T4b-1: o foco só volta a um widget apto", AUI,
           "    if _aceita_foco(alvo):\n        alvo.setFocus(Qt.OtherFocusReason)", "    if alvo is not None:\n        alvo.setFocus(Qt.OtherFocusReason)"))
    add(_m("TAU72", "teclado", "o foco volta com a razão do Tab (e o botão mostra o aro de foco como se a pessoa tivesse apertado Tab)", "T4b-1: o foco volta com a razão `OtherFocusReason`", AUI,
           "alvo.setFocus(Qt.OtherFocusReason)", "alvo.setFocus(Qt.TabFocusReason)"))
    # o que acontece quando a lista fecha
    add(_m("TAU73", "teclado", "um erro ao fechar a lista escapa para o Qt (o fechamento perde o decorador)", "T4b: nenhuma exceção sai de um sinal do Qt", AUI,
           L("@_seguro(None)", "def _ao_fechar(janela, dialogo, anterior) -> None:"), "def _ao_fechar(janela, dialogo, anterior) -> None:"))
    add(_m("TAU74", "teclado", "uma lista velha que fecha apaga a referência à lista nova", "T4b-1: o fechamento de uma lista velha não apaga a referência à nova", AUI,
           '        if getattr(janela, "_dialogo_dos_atalhos", None) is dialogo:', "        if True:"))
    add(_m("TAU75", "teclado", "a lista que fecha só apaga a referência se NÃO for a dela", "T4b-1: o fechamento apaga a referência à própria lista", AUI,
           'getattr(janela, "_dialogo_dos_atalhos", None) is dialogo:', 'getattr(janela, "_dialogo_dos_atalhos", None) is not dialogo:'))
    add(_m("TAU76", "teclado", "a referência à lista fechada fica na janela", "T4b-1: a janela esquece a lista fechada", AUI,
           "            janela._dialogo_dos_atalhos = None\n", "            pass\n"))
    add(_m("TAU77", "teclado", "fechar a lista não devolve o foco", "T4b-1: ao fechar a lista o foco volta a quem o tinha", AUI,
           "        _devolver_o_foco(janela, anterior)\n", "        pass\n"))
    add(_m("TAU78", "teclado", "o diálogo fechado não é descartado (fica pendurado na janela)", "T4b-1: o diálogo fechado é descartado", AUI,
           L("    finally:", "        dialogo.deleteLater()"), L("    finally:", "        pass")))
    add(_m("TAU79", "teclado", "se devolver o foco falha, o diálogo não é descartado (o descarte sai do `finally`)", "T4b-1: o diálogo é descartado mesmo se devolver o foco falhar", AUI,
           L("        _devolver_o_foco(janela, anterior)", "    finally:", "        dialogo.deleteLater()"), L("        _devolver_o_foco(janela, anterior)", "        dialogo.deleteLater()", "    finally:", "        pass")))
    # as teclas que fecham a lista
    add(_m("TAU80", "teclado", "um erro ao decidir se a tecla fecha a lista fecha a lista", "T4b: o erro vale como não fechar", AUI,
           L("@_seguro(False)", "def _fecha_a_lista_com(evento) -> bool:"), L("@_seguro(True)", "def _fecha_a_lista_com(evento) -> bool:")))
    add(_m("TAU81", "teclado", "Win+Enter e Win+F1 fecham a lista", "T4b-1: só o Enter e o F1 sozinhos fecham a lista", AUI,
           L("    if evento.modifiers() & Qt.MetaModifier:", "        return False", "    if _codigo(evento.key()) in"), "    if _codigo(evento.key()) in"))
    add(_m("TAU82", "teclado", "o Enter do teclado numérico não fecha a lista", "T4b-1: o Enter (o da letra e o do teclado numérico) fecha a lista", AUI,
           "in (_codigo(Qt.Key_Return), _codigo(Qt.Key_Enter)):", "in (_codigo(Qt.Key_Return),):"))
    add(_m("TAU83", "teclado", "o Enter da letra (Return) não fecha a lista", "T4b-1: o Enter (o da letra e o do teclado numérico) fecha a lista", AUI,
           "in (_codigo(Qt.Key_Return), _codigo(Qt.Key_Enter)):", "in (_codigo(Qt.Key_Enter),):"))
    add(_m("TAU84", "teclado", "Ctrl+Enter fecha a lista", "T4b-1: o Enter só fecha a lista sozinho", AUI,
           "(Qt.ControlModifier | Qt.ShiftModifier | Qt.AltModifier | Qt.MetaModifier)", "(Qt.ShiftModifier | Qt.AltModifier | Qt.MetaModifier)"))
    add(_m("TAU85", "teclado", "Shift+Enter fecha a lista", "T4b-1: o Enter só fecha a lista sozinho", AUI,
           "(Qt.ControlModifier | Qt.ShiftModifier | Qt.AltModifier | Qt.MetaModifier)", "(Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier)"))
    add(_m("TAU86", "teclado", "Alt+Enter fecha a lista", "T4b-1: o Enter só fecha a lista sozinho", AUI,
           "(Qt.ControlModifier | Qt.ShiftModifier | Qt.AltModifier | Qt.MetaModifier)", "(Qt.ControlModifier | Qt.ShiftModifier | Qt.MetaModifier)"))
    add(_m("TAU87", "teclado", "o bit do teclado numérico passa a contar como modificador (o Enter do numérico não fecha mais)", "T4b-1: o Enter do teclado numérico fecha a lista", AUI,
           "(Qt.ControlModifier | Qt.ShiftModifier | Qt.AltModifier | Qt.MetaModifier)", "(Qt.ControlModifier | Qt.ShiftModifier | Qt.AltModifier | Qt.MetaModifier | Qt.KeypadModifier)"))
    add(_m("TAU88", "teclado", "o Enter fecha a lista só COM modificador (a conta do modificador sai sem o `not`)", "T4b-1: o Enter só fecha a lista sozinho", AUI,
           "        return not evento.modifiers() & (", "        return evento.modifiers() & ("))
    add(_m("TAU89", "teclado", "o F1 não fecha a lista (a regra pura recebe `da_janela` falso)", "T4b-1: o F1 abre e fecha a lista", AUI,
           "return f1_abre_a_lista(_tradutor().traduzir(evento), evento.isAutoRepeat(), True, False)", "return f1_abre_a_lista(_tradutor().traduzir(evento), evento.isAutoRepeat(), False, False)"))
    add(_m("TAU90", "teclado", "a repetição do F1 segurado fecha a lista logo depois de abri-la", "T4b-1: a repetição do F1 segurado não fecha a lista", AUI,
           "return f1_abre_a_lista(_tradutor().traduzir(evento), evento.isAutoRepeat(), True, False)", "return f1_abre_a_lista(_tradutor().traduzir(evento), False, True, False)"))
    add(_m("TAU91", "teclado", "o F1 não fecha a lista porque a regra acha que há uma edição em curso", "T4b-1: o F1 abre e fecha a lista", AUI,
           "return f1_abre_a_lista(_tradutor().traduzir(evento), evento.isAutoRepeat(), True, False)", "return f1_abre_a_lista(_tradutor().traduzir(evento), evento.isAutoRepeat(), True, True)"))
    # o diálogo
    add(_m("TAU92", "teclado", "o diálogo nasce sem pai", "T4b-1: a lista é filha da janela principal", AUI,
           "        super().__init__(janela)\n", "        super().__init__()\n"))
    add(_m("TAU93", "teclado", "o diálogo perde o nome de objeto", "T4b: o diálogo se acha por `dialogoDosAtalhos`", AUI,
           "        self.setObjectName(NOME_DO_DIALOGO)\n", ""))
    add(_m("TAU94", "teclado", "o diálogo perde o título", "T4b-1: a lista se chama \"Atalhos do teclado\"", AUI,
           "        self.setWindowTitle(TITULO)\n", ""))
    add(_m("TAU95", "teclado", "o diálogo volta a ter o botão \"?\" na barra de título", "T4b-1: sem o botão de ajuda de contexto na barra de título", AUI,
           "        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)\n", ""))
    add(_m("TAU96", "teclado", "o leitor de texto perde o nome de objeto", "T4b: o texto se acha por `textoDosAtalhos`", AUI,
           "        self.texto.setObjectName(NOME_DO_TEXTO)\n", ""))
    add(_m("TAU97", "teclado", "o leitor de texto volta a abrir os links (a lista não tem links)", "T4b-1: o leitor não abre nada", AUI,
           "        self.texto.setOpenLinks(False)\n", ""))
    add(_m("TAU98", "teclado", "a lista aparece como texto simples (mostra o HTML como código)", "T4b-1: a lista é um HTML", AUI,
           "        self.texto.setHtml(conteudo)", "        self.texto.setPlainText(conteudo)"))
    add(_m("TAU99", "teclado", "o botão se chama OK no lugar de Fechar", "T4b-1: o botão se chama Fechar", AUI,
           'QPushButton("Fechar", self)', 'QPushButton("OK", self)'))
    add(_m("TAU100", "teclado", "o botão Fechar perde o nome de objeto", "T4b: o botão se acha por `fecharOsAtalhos`", AUI,
           "        self.fechar.setObjectName(NOME_DO_BOTAO)\n", ""))
    add(_m("TAU101", "teclado", "o botão Fechar deixa de ser o padrão do diálogo", "T4b-1: o Enter no botão fecha a lista", AUI,
           "        self.fechar.setDefault(True)\n", ""))
    add(_m("TAU102", "teclado", "o botão Fechar não fecha nada", "T4b-1: o botão Fechar fecha a lista", AUI,
           "        self.fechar.clicked.connect(self.accept)\n", ""))
    add(_m("TAU103", "teclado", "o filtro de teclas do leitor de texto não é instalado (o Enter com texto selecionado não fecha a lista)", "T4b-1: o Enter fecha a lista mesmo com texto selecionado", AUI,
           "        self.texto.installEventFilter(self)", "        pass"))
    add(_m("TAU104", "teclado", "o foco inicial da lista não vai para o texto", "T4b-1: a lista abre com o foco no texto (as setas rolam)", AUI,
           "        self.texto.setFocus()\n", ""))
    add(_m("TAU105", "teclado", "o filtro de teclas do diálogo age no aperto e na soltura trocados (fecha na soltura)", "T4b-1: a lista fecha no aperto da tecla", AUI,
           "and evento.type() == QEvent.KeyPress and _fecha_a_lista_com(evento):", "and evento.type() == QEvent.KeyRelease and _fecha_a_lista_com(evento):"))
    add(_m("TAU106", "teclado", "o filtro de teclas do diálogo consome a tecla sem fechar a lista", "T4b-1: o Enter com texto selecionado fecha a lista", AUI,
           L("            self.accept()", "            return True", "        return super().eventFilter(objeto, evento)"), L("            return True", "        return super().eventFilter(objeto, evento)")))
    add(_m("TAU107", "teclado", "o filtro de teclas do diálogo fecha a lista mas deixa a tecla seguir adiante", "T4b-1: a tecla que fecha a lista é consumida", AUI,
           L("            self.accept()", "            return True", "        return super().eventFilter(objeto, evento)"), L("            self.accept()", "            return False", "        return super().eventFilter(objeto, evento)")))
    add(_m("TAU108", "teclado", "o filtro de teclas do diálogo não segura os erros (o erro escapa para o Qt)", "T4b: nenhuma exceção sai de um filtro do Qt", AUI,
           L("    @_seguro(False)", "    def eventFilter(self, objeto, evento) -> bool:  # noqa: N802 - nome do Qt"), "    def eventFilter(self, objeto, evento) -> bool:  # noqa: N802 - nome do Qt"))
    add(_m("TAU109", "teclado", "um erro no filtro de teclas do diálogo consome a tecla", "T4b: o erro vale como não consumir", AUI,
           L("    @_seguro(False)", "    def eventFilter(self, objeto, evento) -> bool:  # noqa: N802 - nome do Qt"), L("    @_seguro(True)", "    def eventFilter(self, objeto, evento) -> bool:  # noqa: N802 - nome do Qt")))
    add(_m("TAU110", "teclado", "a tecla que fecha a lista não é marcada como aceita", "T4b-1: a tecla que fecha a lista é aceita", AUI,
           "            evento.accept()\n", ""))
    add(_m("TAU111", "teclado", "a tecla que deveria fechar a lista só é aceita (a lista não fecha)", "T4b-1: o F1, o Enter e o botão fecham a lista", AUI,
           L("            evento.accept()", "            self.accept()", "            return"), L("            evento.accept()", "            return")))
    add(_m("TAU112", "teclado", "as outras teclas não chegam ao QDialog (o Esc deixa de fechar a lista)", "T4b-1: o Esc fecha a lista (é do QDialog)", AUI,
           "        super().keyPressEvent(evento)", "        pass"))
    add(_m("TAU113", "teclado", "o diálogo não segura os erros do aperto de tecla", "T4b: nenhuma exceção sai de um evento do Qt", AUI,
           L("    @_seguro(None)", "    def keyPressEvent(self, evento) -> None:  # noqa: N802 - nome do Qt"), "    def keyPressEvent(self, evento) -> None:  # noqa: N802 - nome do Qt"))
    add(_m("TAU114", "teclado", "a decisão de fechar a lista vale ao contrário no aperto de tecla do diálogo", "T4b-1: o F1, o Enter e o botão fecham a lista", AUI,
           "        if _fecha_a_lista_com(evento):\n            evento.accept()", "        if not _fecha_a_lista_com(evento):\n            evento.accept()"))
    # o balão de cada botão
    add(_m("TAU115", "teclado", "a tecla do Qt é lida no formato nativo (no Mac, símbolos no lugar de `Ctrl+Z`)", "T4b-5: o balão mostra a tecla em texto portátil (`Ctrl+Z`)", AUI,
           "toString(QKeySequence.PortableText)", "toString(QKeySequence.NativeText)"))
    add(_m("TAU116", "teclado", "as ações do Qt mostram o balão como se fossem de controle (a tecla vem do plano, que não as tem)", "T4b-5: desfazer, refazer e configurações mostram a tecla do Qt", AUI,
           "    if nome in _ACOES_DO_QT:", "    if nome not in _ACOES_DO_QT:"))
    add(_m("TAU117", "teclado", "o Tutorial ganha o balão de um botão comum, sem o aviso do F1", "T4b-6: o balão do Tutorial diz onde está a lista", AUI,
           "        return dica_do_tutorial(texto)", "        return dica_do_botao(texto, None)"))
    add(_m("TAU118", "teclado", "sem o gerenciador (teclas None) o balão de controle erra em vez de sair sem tecla", "T4b-5: sem o gerenciador o botão de controle fica sem tecla no balão", AUI,
           "(globais or {}).get(_CHAVE_DO_CONTROLE[nome])", "globais.get(_CHAVE_DO_CONTROLE[nome])"))
    add(_m("TAU119", "teclado", "o balão de controle procura a tecla pelo nome da ação, e não pela chave de controle (nenhum botão acha a dele)", "T4b-5: gravar, cancelar a gravação e Parar tudo mostram a tecla do plano", AUI,
           "(globais or {}).get(_CHAVE_DO_CONTROLE[nome])", "(globais or {}).get(nome)"))
    add(_m("TAU120", "teclado", "o balão parte do balão de antes, e não do texto da ação (a tecla se acumula a cada refresco)", "T4b-5: o balão é o texto da ação mais a tecla, sempre o mesmo", AUI,
           "    texto = acao.text()", "    texto = acao.toolTip()"))
    # os balões de TODOS os botões, e a leitura do plano
    add(_m("TAU121", "teclado", "um erro ao ler o plano de ativação escapa (nenhum balão é refeito)", "T4b-5: o erro ao ler o plano só deixa os botões de controle sem tecla", AUI,
           "    except Exception as erro:  # noqa: BLE001 - os balões são um acabamento", "    except KeyError as erro:  # noqa: BLE001 - os balões são um acabamento"))
    add(_m("TAU122", "teclado", "o erro ao ler o plano de ativação não vai para o log", "T4b: o erro vai ao log", AUI,
           '        _registrar("teclas_globais", erro)\n', "        pass\n"))
    add(_m("TAU123", "teclado", "uma ação que a janela não tem não é pulada (vira erro no log)", "T4b-5: a ação que a janela não tem é pulada sem barulho", AUI,
           L("    if acao is None:", "        return", "    try:"), "    try:"))
    add(_m("TAU124", "teclado", "uma ação que a janela não tem estoura fora do try (as outras ficam sem balão)", "T4b-5: a ação que falta não impede as outras", AUI,
           "    acao = getattr(janela, nome, None)\n    if acao is None:", "    acao = getattr(janela, nome)\n    if acao is None:"))
    add(_m("TAU125", "teclado", "o balão é regravado mesmo quando não mudou (cada `setToolTip` emite `changed`, que refaz o balão)", "T4b-5: o balão só é mexido quando muda", AUI,
           L("        if acao.toolTip() != desejada:", "            acao.setToolTip(desejada)"), L("        if True:", "            acao.setToolTip(desejada)")))
    add(_m("TAU126", "teclado", "o balão só é gravado quando JÁ é o desejado (a comparação sai invertida)", "T4b-5: o balão novo é gravado", AUI,
           "        if acao.toolTip() != desejada:", "        if acao.toolTip() == desejada:"))
    add(_m("TAU127", "teclado", "o erro de uma ação escapa e as outras ficam sem balão (só o RuntimeError é segurado)", "T4b-5: uma ação que falha não impede as outras", AUI,
           L("    except Exception as erro:  # noqa: BLE001", '        _registrar(f"_aplicar:{nome}", erro)'), L("    except RuntimeError as erro:  # noqa: BLE001", '        _registrar(f"_aplicar:{nome}", erro)')))
    add(_m("TAU128", "teclado", "o erro de uma ação não vai para o log", "T4b: o erro vai ao log", AUI,
           '        _registrar(f"_aplicar:{nome}", erro)\n', "        pass\n"))
    add(_m("TAU129", "teclado", "um erro ao refazer os balões escapa para quem chamou (a montagem da janela)", "T4b: nenhuma exceção sai dos balões", AUI,
           L("@_seguro(None)", "def atualizar_as_dicas(janela) -> None:"), "def atualizar_as_dicas(janela) -> None:"))
    add(_m("TAU130", "teclado", "só as ações do Qt são refeitas (os botões de controle e o Tutorial ficam como estão)", "T4b-5: todo botão da barra do alto ganha o balão certo", AUI,
           L("    globais = _globais(janela)", "    for nome in _TODAS_AS_ACOES:", "        _aplicar(janela, nome, globais)"), L("    globais = _globais(janela)", "    for nome in _ACOES_DO_QT:", "        _aplicar(janela, nome, globais)")))
    add(_m("TAU131", "teclado", "o plano é lido de novo para cada ação (monta o plano seis vezes por refresco)", "T4b-5: o plano é lido UMA vez por refresco", AUI,
           L("    globais = _globais(janela)", "    for nome in _TODAS_AS_ACOES:", "        _aplicar(janela, nome, globais)"), L("    for nome in _TODAS_AS_ACOES:", "        _aplicar(janela, nome, _globais(janela))")))
    add(_m("TAU132", "teclado", "os balões de controle nunca recebem as teclas (o refresco passa `None`)", "T4b-5: gravar, cancelar a gravação e Parar tudo mostram a tecla do plano", AUI,
           L("    for nome in _TODAS_AS_ACOES:", "        _aplicar(janela, nome, globais)"), L("    for nome in _TODAS_AS_ACOES:", "        _aplicar(janela, nome, None)")))
    # os balões acompanham o texto que muda
    add(_m("TAU133", "teclado", "quando o texto de um botão muda, o refresco lê o plano para QUALQUER botão (o desfazer, que muda a cada edição, monta o plano)", "T4b-5: o plano só é lido para o botão de controle", AUI,
           "_globais(janela) if nome in _CHAVE_DO_CONTROLE else None)", "_globais(janela))"))
    add(_m("TAU134", "teclado", "quando o texto do botão de controle muda (gravar alterna), o balão perde a tecla", "T4b-5: o balão de controle acompanha o texto e mantém a tecla", AUI,
           "_globais(janela) if nome in _CHAVE_DO_CONTROLE else None)", "None)"))
    add(_m("TAU135", "teclado", "o plano é lido só para os botões que NÃO são de controle", "T4b-5: o plano só é lido para o botão de controle", AUI,
           "if nome in _CHAVE_DO_CONTROLE else None)", "if nome not in _CHAVE_DO_CONTROLE else None)"))
    add(_m("TAU136", "teclado", "um erro ao refazer UM balão (aviso `changed`) escapa para o Qt", "T4b: nenhuma exceção sai de um sinal do Qt", AUI,
           L("@_seguro(None)", "def _ao_mudar_a_acao(janela, nome: str) -> None:"), "def _ao_mudar_a_acao(janela, nome: str) -> None:"))
    add(_m("TAU137", "teclado", "os balões não são feitos ao ligar (ficam com o texto de antes até algum texto mudar)", "T4b-5: ao montar a barra, os balões já mostram a tecla", AUI,
           L("    atualizar_as_dicas(janela)", "    for nome in _TODAS_AS_ACOES:", "        acao = getattr(janela, nome, None)"), L("    for nome in _TODAS_AS_ACOES:", "        acao = getattr(janela, nome, None)")))
    add(_m("TAU138", "teclado", "os balões não acompanham o texto que muda (o aviso `changed` não é ligado)", "T4b-5: o balão acompanha o texto da ação", AUI,
           "            acao.changed.connect(functools.partial(_ao_mudar_a_acao, janela, nome))", "            pass"))
    add(_m("TAU139", "teclado", "todo aviso `changed` refaz o balão do ÚLTIMO botão (a variável do laço é lida tarde)", "T4b-5: cada ação refaz o balão DELA", AUI,
           "acao.changed.connect(functools.partial(_ao_mudar_a_acao, janela, nome))", "acao.changed.connect(lambda *_: _ao_mudar_a_acao(janela, nome))"))
    add(_m("TAU140", "teclado", "todo aviso `changed` refaz o balão do Desfazer", "T4b-5: cada ação refaz o balão DELA", AUI,
           "functools.partial(_ao_mudar_a_acao, janela, nome)", 'functools.partial(_ao_mudar_a_acao, janela, "act_undo")'))
    add(_m("TAU141", "teclado", "uma ação que a janela não tem aborta a ligação das que vêm depois", "T4b-5: a ação que falta não impede as outras", AUI,
           L("        acao = getattr(janela, nome, None)", "        if acao is not None:", "            acao.changed.connect("), L("        acao = getattr(janela, nome, None)", "        if True:", "            acao.changed.connect(")))
    add(_m("TAU142", "teclado", "só as ações do Qt acompanham o texto que muda (gravar, que alterna, perde o balão certo)", "T4b-5: os botões de controle acompanham o texto que muda", AUI,
           L("    atualizar_as_dicas(janela)", "    for nome in _TODAS_AS_ACOES:", "        acao = getattr(janela, nome, None)"), L("    atualizar_as_dicas(janela)", "    for nome in _ACOES_DO_QT:", "        acao = getattr(janela, nome, None)")))
    add(_m("TAU143", "teclado", "um erro ao ligar os balões escapa para a montagem da janela", "T4b: nenhuma exceção sai da montagem", AUI,
           L("@_seguro(None)", "def ligar_as_dicas(janela) -> None:"), "def ligar_as_dicas(janela) -> None:"))

    # ---- (T4b) a ligação com a janela principal, com as Configurações e com o teclado: o F1 no filtro da janela, o Esc que cede à lista, os balões dos botões, a dica da navegação,
    # o bip e a caixa do som (a opção, a gravação e a volta na abertura seguinte). Provada sem o Qt de verdade por tests/static/test_ligacao_atalhos.py (o código-fonte lido como
    # árvore), tests/unit/test_atalhos_ui_regras.py (o bip, chamado como função solta), tests/unit/test_teclado_edicao.py (a dica) e tests/persistence/test_app_settings.py (a opção
    # volta como foi gravada). Os testes de janela (tests/gui/test_atalhos_janela.py) só o Actions roda: o que só eles pegariam NÃO entra aqui.
    _j_f1 = "        if tratar_o_f1(self, watched, event):  # 25.9 (T4b): o F1 abre a lista de atalhos de qualquer widget da janela; antes do Esc, que enquanto ela está aberta é dela"
    _j_esc = " and not self._teclado_editando() and not lista_aberta(self):"
    _j_emerg = "        self.btn_emergency=emergency  # 25.9 (T4b): o balão do botão mostra a tecla de controle dele (atalhos_ui.ligar_as_dicas)"
    _j_ligar = "        ligar_as_dicas(self)  # 25.9 (T4b): o balão de cada botão mostra a tecla que o aciona e acompanha o texto que muda; depois da última ação da barra"
    _j_mouse = ("        self.btn_toggle_mouse=toolbar.addAction('🖱 Mostrar mouse'); self.btn_toggle_mouse.setCheckable(True); "
                "self.btn_toggle_mouse.triggered.connect(self._toggle_mouse_overlay)")
    _j_dicas = ("        atualizar_as_dicas(self)  # 25.9 (T4b): os balões leem o plano DEPOIS de o registro o refazer; sem o gerenciador também se refazem "
                "(os de controle ficam sem tecla)")
    _j_registro = L("        if self.hotkey_manager.available:", "            self.ativacao.registrar()")
    _j_importa = "from .atalhos_ui import atualizar_as_dicas, lista_aberta, ligar_as_dicas, tratar_o_f1"
    _j_undo = ('        self.undo_ram.setToolTip("Limite aproximado de memória reservado ao histórico de Undo/Redo."); '
               'cf.addRow("Memória RAM para Undo/Redo:",self.undo_ram)')
    _j_coment = "        # 25.9 (T4b): o bip que confirma a edição pelo teclado pode ser desligado. É a ÚLTIMA linha da guia: a ordem de Tab segue a que se vê."
    _j_caixa = L('        self.confirm_sound=QCheckBox("Som de confirmação ao editar pelo teclado")',
                 "        self.confirm_sound.setChecked(som_ligado(main_window.visual_settings))", "        cf.addRow(self.confirm_sound)")
    _j_grava = "            CHAVE_DO_SOM:self.confirm_sound.isChecked()"
    _j_se_som = '        if som_ligado(getattr(self._janela, "visual_settings", None)):'
    _j_dica = ("Enter edita este comando  ·  Insert cria um comando  ·  ' edita a espera antes dele  ·  F2 edita a célula  ·  Shift+Enter abre os detalhes")
    # as peças do módulo da interface que a janela importa
    add(_m("TAJ01", "teclado", "a janela deixa de importar `tratar_o_f1` (o F1 estoura ao ser apertado)", "T4b-1: a janela importa as peças do módulo da interface pelo nome", JAN,
           _j_importa, "from .atalhos_ui import atualizar_as_dicas, lista_aberta, ligar_as_dicas"))
    add(_m("TAJ02", "teclado", "a janela deixa de importar `lista_aberta` (o Esc estoura)", "T4b-1: a janela importa as peças do módulo da interface pelo nome", JAN,
           _j_importa, "from .atalhos_ui import atualizar_as_dicas, ligar_as_dicas, tratar_o_f1"))
    add(_m("TAJ03", "teclado", "a janela deixa de importar `ligar_as_dicas` (a barra não monta)", "T4b-5: a janela importa as peças do módulo da interface pelo nome", JAN,
           _j_importa, "from .atalhos_ui import atualizar_as_dicas, lista_aberta, tratar_o_f1"))
    add(_m("TAJ04", "teclado", "a janela deixa de importar `atualizar_as_dicas` (o registro dos atalhos estoura)", "T4b-5: a janela importa as peças do módulo da interface pelo nome", JAN,
           _j_importa, "from .atalhos_ui import lista_aberta, ligar_as_dicas, tratar_o_f1"))
    # o F1 no filtro de eventos da janela
    add(_m("TAJ05", "teclado", "o F1 nunca chega ao tratamento (a ligação do filtro está morta)", "T4b-1: o F1 é tratado no filtro da janela, antes do Esc", JAN,
           "        if tratar_o_f1(self, watched, event):", "        if False and tratar_o_f1(self, watched, event):"))
    add(_m("TAJ06", "teclado", "o F1 abre a lista mas o filtro devolve False (o widget com o foco ainda recebe o F1)", "T4b-1: o F1 que abriu a lista é consumido", JAN,
           L(_j_f1, "            return True"), L(_j_f1, "            return False")))
    add(_m("TAJ07", "teclado", "o F1 abre a lista e o filtro segue adiante (cai no Esc e no resto do filtro)", "T4b-1: o F1 que abriu a lista é consumido", JAN,
           L(_j_f1, "            return True"), L(_j_f1, "            pass")))
    add(_m("TAJ08", "teclado", "o filtro passa o evento e o objeto trocados para o tratamento do F1", "T4b-1: o F1 é tratado com (janela, objeto, evento)", JAN,
           "        if tratar_o_f1(self, watched, event):", "        if tratar_o_f1(self, event, watched):"))
    add(_m("TAJ09", "teclado", "o filtro esquece de passar o evento para o tratamento do F1", "T4b-1: o F1 é tratado com (janela, objeto, evento)", JAN,
           "        if tratar_o_f1(self, watched, event):", "        if tratar_o_f1(self, watched):"))
    add(_m("TAJ10", "teclado", "o F1 só vale quando o objeto observado é a própria janela (a tabela, a barra lateral e os campos não o recebem)", "T4b-1: o F1 abre a lista de qualquer widget da janela", JAN,
           "        if tratar_o_f1(self, watched, event):", "        if watched is self and tratar_o_f1(self, watched, event):"))
    # o Esc cede à lista (e à edição pelo teclado)
    add(_m("TAJ11", "teclado", "o Esc do aplicativo não cede mais à lista aberta (fecha a barra lateral ou volta de tela em vez de fechar a lista)", "T4b-1: o Esc do aplicativo cede à lista de atalhos", JAN,
           _j_esc, " and not self._teclado_editando():"))
    add(_m("TAJ12", "teclado", "o Esc do aplicativo só vale com a lista ABERTA (a negação some)", "T4b-1: o Esc do aplicativo cede à lista de atalhos", JAN,
           "and not lista_aberta(self):", "and lista_aberta(self):"))
    add(_m("TAJ13", "teclado", "o Esc pergunta da lista a `None` (nunca a vê aberta e nunca cede)", "T4b-1: o Esc do aplicativo cede à lista de atalhos", JAN,
           "and not lista_aberta(self):", "and not lista_aberta(None):"))
    add(_m("TAJ14", "teclado", "o Esc do aplicativo não cede mais à edição pelo teclado (cancela a edição e ainda age sobre a tela)", "T4b: o Esc cede à edição pelo teclado e à lista", JAN,
           _j_esc, " and not lista_aberta(self):"))
    add(_m("TAJ15", "teclado", "a cessão ao Esc vira `ou` (precedência: o ramo roda em TODA tecla com a lista fechada)", "T4b: o Esc cede à edição pelo teclado e à lista", JAN,
           _j_esc, " and not self._teclado_editando() or not lista_aberta(self):"))
    # a barra do alto: o botão Parar tudo e a ligação dos balões
    add(_m("TAJ16", "teclado", "a barra deixa de guardar o botão Parar tudo em `self.btn_emergency` (o balão dele fica sem a tecla)", "T4b-5: a barra guarda o botão Parar tudo", JAN,
           L(_j_emerg, ""), ""))
    add(_m("TAJ17", "teclado", "a barra nunca liga os balões às ações (nenhum botão mostra a tecla)", "T4b-5: os balões se ligam depois da última ação da barra", JAN,
           L(_j_ligar, ""), ""))
    add(_m("TAJ18", "teclado", "os balões se ligam ANTES de a última ação da barra existir (o botão Mostrar mouse fica de fora)", "T4b-5: os balões se ligam depois da última ação da barra", JAN,
           L(_j_mouse, _j_ligar), L(_j_ligar, _j_mouse)))
    add(_m("TAJ19", "teclado", "a barra só refaz os balões uma vez, não os liga ao texto que muda (o Gravar, que alterna, fica com a tecla velha)", "T4b-5: os balões se ligam depois da última ação da barra", JAN,
           _j_ligar, _j_ligar.replace("ligar_as_dicas(self)", "atualizar_as_dicas(self)", 1)))
    # o registro dos atalhos refaz os balões
    add(_m("TAJ20", "teclado", "o registro dos atalhos deixa de refazer os balões (a tecla nova não aparece no botão)", "T4b-5: os balões se refazem a cada registro dos atalhos", JAN,
           L(_j_dicas, ""), ""))
    add(_m("TAJ21", "teclado", "os balões só se refazem quando existe o gerenciador de teclas globais (sem ele ficam como estavam)", "T4b-5: os balões se refazem mesmo sem o gerenciador", JAN,
           L(_j_registro, _j_dicas), L(_j_registro, "    " + _j_dicas)))
    add(_m("TAJ22", "teclado", "o registro dos atalhos sai cedo sem o gerenciador (os balões não se refazem)", "T4b-5: os balões se refazem mesmo sem o gerenciador", JAN,
           _j_registro, L("        if not self.hotkey_manager.available:", "            return", "        self.ativacao.registrar()")))
    add(_m("TAJ23", "teclado", "os balões se refazem ANTES de o registro refazer o plano (mostram a tecla de antes)", "T4b-5: os balões leem o plano depois do registro", JAN,
           L(_j_registro, "        atualizar_as_dicas(self)"), L("        atualizar_as_dicas(self)", "        if self.hotkey_manager.available:", "            self.ativacao.registrar()")))
    add(_m("TAJ24", "teclado", "o registro de verdade deixa de depender do gerenciador de teclas globais", "T4b-5: só o registro depende do gerenciador, os balões não", JAN,
           _j_registro, "        self.ativacao.registrar()"))
    add(_m("TAJ25", "teclado", "o registro dos atalhos refaz os balões de `None` (nunca acha os botões)", "T4b-5: os balões se refazem a cada registro dos atalhos", JAN,
           "        atualizar_as_dicas(self)  # 25.9", "        atualizar_as_dicas(None)  # 25.9"))
    # as teclas de janela do Qt: o F1 NÃO é uma delas
    add(_m("TAJ26", "teclado", "o F1 vira atalho do Qt no botão do Tutorial (toma a tecla antes do teclado da lista e ninguém mais a usa num comando)", "T4b-1: o F1 não é um atalho do Qt", JAN,
           "self.btn_tutorial.triggered.connect(self._open_tutorial)", "self.btn_tutorial.triggered.connect(self._open_tutorial); self.btn_tutorial.setShortcut(QKeySequence('F1'))"))
    add(_m("TAJ27", "teclado", "o atalho das Configurações passa de Ctrl+, para Ctrl+. (a lista de F1 continuaria dizendo Ctrl+,)", "T4b: as teclas de janela do Qt são as que a lista diz", JAN,
           "self.btn_settings.setShortcut(QKeySequence('Ctrl+,'))", "self.btn_settings.setShortcut(QKeySequence('Ctrl+.'))"))
    add(_m("TAJ28", "teclado", "a barra perde o atalho Ctrl+Y do Refazer (a lista de F1 continuaria dizendo que ele existe)", "T4b: as teclas de janela do Qt são as que a lista diz", JAN,
           " self.act_redo.setShortcut(QKeySequence('Ctrl+Y'));", ""))
    add(_m("TAJ29", "teclado", "o Desfazer passa de Ctrl+Z para Ctrl+Shift+Z (a lista de F1 continuaria dizendo Ctrl+Z)", "T4b: as teclas de janela do Qt são as que a lista diz", JAN,
           "self.act_undo.setShortcut(QKeySequence('Ctrl+Z'))", "self.act_undo.setShortcut(QKeySequence('Ctrl+Shift+Z'))"))
    # as Configurações: a caixa do som
    add(_m("TAJ30", "teclado", "as Configurações deixam de importar `CHAVE_DO_SOM` (abrir a janela estoura)", "T4b-7: as Configurações usam a chave e o padrão do módulo puro", EDI,
           "from .atalhos_do_teclado import CHAVE_DO_SOM, som_ligado", "from .atalhos_do_teclado import som_ligado"))
    add(_m("TAJ31", "teclado", "as Configurações deixam de importar `som_ligado` (abrir a janela estoura)", "T4b-7: as Configurações usam a chave e o padrão do módulo puro", EDI,
           "from .atalhos_do_teclado import CHAVE_DO_SOM, som_ligado", "from .atalhos_do_teclado import CHAVE_DO_SOM"))
    add(_m("TAJ32", "teclado", "a opção do som deixa de ser uma caixa de seleção", "T4b-7: o som de confirmação é uma caixa de seleção nos Controles", EDI,
           'self.confirm_sound=QCheckBox("Som de confirmação ao editar pelo teclado")', 'self.confirm_sound=QLineEdit("Som de confirmação ao editar pelo teclado")'))
    add(_m("TAJ33", "teclado", "a caixa nasce sempre marcada (o som desligado não volta desligado na abertura seguinte)", "T4b-7: a caixa mostra o que está gravado", EDI,
           "self.confirm_sound.setChecked(som_ligado(main_window.visual_settings))", "self.confirm_sound.setChecked(True)"))
    add(_m("TAJ34", "teclado", "a caixa nasce sempre desmarcada (quem nunca mexeu no som o vê desligado)", "T4b-7: o som é ligado de fábrica", EDI,
           "self.confirm_sound.setChecked(som_ligado(main_window.visual_settings))", "self.confirm_sound.setChecked(False)"))
    add(_m("TAJ35", "teclado", "a caixa pergunta o som a `None` (sempre ligado)", "T4b-7: a caixa mostra o que está gravado", EDI,
           "self.confirm_sound.setChecked(som_ligado(main_window.visual_settings))", "self.confirm_sound.setChecked(som_ligado(None))"))
    add(_m("TAJ36", "teclado", "a caixa pergunta o som ao objeto das configurações do programa em vez das opções visuais (que não é um mapeamento: sempre ligado)", "T4b-7: a caixa mostra o que está gravado", EDI,
           "self.confirm_sound.setChecked(som_ligado(main_window.visual_settings))", "self.confirm_sound.setChecked(som_ligado(main_window.settings))"))
    add(_m("TAJ37", "teclado", "a caixa do som some do formulário", "T4b-7: a caixa é a última linha da guia Controles", EDI,
           "        cf.addRow(self.confirm_sound)\n", ""))
    add(_m("TAJ38", "teclado", "a caixa do som sobe para antes da memória do desfazer (a ordem de Tab deixa de seguir a que se vê)", "T4b-7: a caixa é a última linha da guia Controles", EDI,
           L(_j_undo, _j_coment, _j_caixa), L(_j_caixa, _j_undo)))
    add(_m("TAJ39", "teclado", "a caixa do som ganha um rótulo à esquerda (vira uma linha de duas colunas)", "T4b-7: a caixa é a última linha da guia Controles", EDI,
           "        cf.addRow(self.confirm_sound)", '        cf.addRow("Som:", self.confirm_sound)'))
    add(_m("TAJ40", "teclado", "uma linha nova aparece depois da caixa do som (ela deixa de ser a última da guia)", "T4b-7: a caixa é a última linha da guia Controles", EDI,
           "        cf.addRow(self.confirm_sound)\n", '        cf.addRow(self.confirm_sound)\n        cf.addRow("", QLabel("O bip não toca com a caixa desmarcada."))\n'))
    add(_m("TAJ41", "teclado", "salvar as Configurações deixa de gravar o som", "T4b-7: o `apply` grava o som nas opções visuais", EDI,
           L(_j_grava, ""), ""))
    add(_m("TAJ42", "teclado", "salvar as Configurações grava sempre o som ligado", "T4b-7: o `apply` grava o que a caixa mostra", EDI,
           _j_grava, "            CHAVE_DO_SOM:True"))
    add(_m("TAJ43", "teclado", "salvar as Configurações grava o som ao contrário", "T4b-7: o `apply` grava o que a caixa mostra", EDI,
           _j_grava, "            CHAVE_DO_SOM:not self.confirm_sound.isChecked()"))
    add(_m("TAJ44", "teclado", "salvar as Configurações grava o som numa chave que ninguém lê", "T4b-7: o `apply` grava na chave `confirm_sound`", EDI,
           _j_grava, '            "confirm_beep":self.confirm_sound.isChecked()'))
    add(_m("TAJ45", "teclado", "salvar as Configurações grava o MÉTODO `isChecked` (sem os parênteses) em vez do valor", "T4b-7: o `apply` grava o que a caixa mostra", EDI,
           _j_grava, "            CHAVE_DO_SOM:self.confirm_sound.isChecked"))
    # o bip
    add(_m("TAJ46", "teclado", "o bip toca sempre (a opção do som não cala nada)", "T4b-7: o bip só toca com o som ligado", "automationstudio/teclado_ui.py",
           L(_j_se_som, "            QApplication.beep()"), "        QApplication.beep()"))
    add(_m("TAJ47", "teclado", "o bip pergunta o som a `None` (a opção nunca cala)", "T4b-7: o bip só toca com o som ligado", "automationstudio/teclado_ui.py",
           _j_se_som, "        if som_ligado(None):"))
    add(_m("TAJ48", "teclado", "o bip procura a opção num atributo que a janela não tem (a opção nunca cala)", "T4b-7: o bip só toca com o som ligado", "automationstudio/teclado_ui.py",
           _j_se_som, '        if som_ligado(getattr(self._janela, "visual", None)):'))
    add(_m("TAJ49", "teclado", "o bip toca só com o som DESLIGADO", "T4b-7: o bip só toca com o som ligado", "automationstudio/teclado_ui.py",
           _j_se_som, '        if not som_ligado(getattr(self._janela, "visual_settings", None)):'))
    add(_m("TAJ50", "teclado", "o bip procura a opção no objeto do teclado em vez de na janela (a opção nunca cala)", "T4b-7: o bip só toca com o som ligado", "automationstudio/teclado_ui.py",
           _j_se_som, '        if som_ligado(getattr(self, "visual_settings", None)):'))
    add(_m("TAJ51", "teclado", "o bip pergunta a opção e não toca (o `beep` some)", "T4b-7: o bip toca com o som ligado", "automationstudio/teclado_ui.py",
           L(_j_se_som, "            QApplication.beep()"), L(_j_se_som, "            pass")))
    # a dica da navegação ensina o F1 primeiro
    add(_m("TAJ52", "teclado", "a dica da navegação deixa de falar do F1", "T4b-9: a dica da navegação ensina o F1 primeiro", TKE,
           'DICA_NAVEGANDO = "F1 atalhos  ·  Enter edita', 'DICA_NAVEGANDO = "Enter edita'))
    add(_m("TAJ53", "teclado", "a dica da navegação põe o F1 por último (cortado numa barra estreita)", "T4b-9: a dica da navegação ensina o F1 primeiro", TKE,
           'DICA_NAVEGANDO = "F1 atalhos  ·  ' + _j_dica + '"', 'DICA_NAVEGANDO = "' + _j_dica + '  ·  F1 atalhos"'))
    add(_m("TAJ54", "teclado", "a dica da navegação chama o F1 de \"ajuda\" (a lista se chama atalhos)", "T4b-9: a dica da navegação ensina o F1 primeiro", TKE,
           'DICA_NAVEGANDO = "F1 atalhos  ·  ', 'DICA_NAVEGANDO = "F1 ajuda  ·  '))
    # a opção volta na abertura seguinte
    add(_m("TAJ55", "teclado", "as opções visuais gravadas que o padrão não conhece são descartadas na leitura (o som de confirmação nunca volta desligado)", "T4b-7: a opção do som persiste no arquivo de configurações", PRJ,
           L("        if isinstance(saved,dict):", "            defaults.update(saved)"), L("        if isinstance(saved,dict):", "            defaults.update({k: v for k, v in saved.items() if k in defaults})")))

    # ---- as regras ligadas à ativação (ativacao.py, ativacao_ui.py) e à janela (main_window.py, protegida pelo teste estático)
    add(_m("ATV63", "ativacao", "a tecla que o mapa JÁ TEM passa a ser recusada se for reservada (mapas antigos deixariam de salvar)",
           "D12: manter a tecla que o mapa já tinha nunca é recusado, o que já funciona continua funcionando", ATV,
           "    if avaliacao.nivel != NIVEL_RECUSADA or _mesma_tecla(tecla, atual):", "    if avaliacao.nivel != NIVEL_RECUSADA:"))
    add(_m("ATV64", "ativacao", "salvar de novo a tecla que o mapa já tem repete o aviso toda vez",
           "D12: o aviso só aparece quando a tecla muda", ATV,
           "    if avaliacao.nivel != NIVEL_AVISO or _mesma_tecla(tecla, atual):", "    if avaliacao.nivel != NIVEL_AVISO:"))
    add(_m("ATV65", "ativacao", "a mesma tecla escrita de outro jeito (ctrl+t / CTRL+T) deixa de contar como a mesma",
           "D12: a comparação é de combinação, não de texto", ATV,
           "    return tecla_valida(a) and tecla_valida(b) and parse_combo(a.strip()) == parse_combo(b.strip())",
           "    return tecla_valida(a) and tecla_valida(b) and a.strip() == b.strip()"))
    add(_m("ATV66", "ativacao", "a recusa por tecla reservada não diz qual tecla a automação continua usando",
           "HK-01 e TEC-11: a recusa diz o motivo e a tecla que fica", ATV,
           '            f"{_continua(nome, atual)}{_sugestao_de(avaliacao)}")', '            f"{_sugestao_de(avaliacao)}")'))
    add(_m("ATV67", "ativacao", "a recusa por tecla reservada não sugere a próxima combinação livre",
           "TEC-12: a recusa traz a sugestão", ATV,
           '    return f" Sugestão: {avaliacao.sugestao}." if avaliacao.sugestao else ""', '    return ""'))
    add(_m("ATV68", "ativacao", "toda tecla recusada (Ctrl+T, F6...) passa a ganhar o alerta permanente na descrição do mapa",
           "D12b: só a tecla que NUNCA dispara tem alerta permanente; as demais funcionam", ATV,
           '    if avaliacao.regra != "desconhecida":', "    if avaliacao.nivel != NIVEL_RECUSADA:"))
    add(_m("ATV69", "ativacao", "a tecla que nunca dispara (o \"=\" dos mapas antigos) não ganha alerta nenhum",
           "A1: o mapa com a tecla que não funciona diz isso e sugere outra", ATV,
           '    if avaliacao.regra != "desconhecida":', "    if True:"))
    add(_m("ATV70", "ativacao", "a descrição do mapa com a tecla que nunca dispara volta a dizer só que a tecla inicia e para a automação",
           "A1: a faixa do mapa mostra o alerta e lembra que o botão Executar funciona", ATV,
           "            if alerta:  # registrada, mas o monitor nunca a entrega: continua como estava, com o que fazer", "            if False:"))
    add(_m("ATV71", "ativacao", "a sugestão ignora as teclas dos atalhos de controle (pausar, continuar, parada de emergência)",
           "TEC-12: a sugestão não colide com F9, F10 e a parada de emergência", ATV,
           "    valores = list(mapas.values()) + list((controles or {}).values())", "    valores = list(mapas.values())"))
    add(_m("ATV72", "ativacao", "a sugestão ignora as teclas das outras automações",
           "TEC-12: a sugestão é a primeira combinação que nenhuma automação usa", ATV,
           "    valores = list(mapas.values()) + list((controles or {}).values())", "    valores = list((controles or {}).values())"))
    add(_m("ATV73", "ativacao", "a sugestão considera só as automações ativas: a tecla de uma desativada seria oferecida de novo",
           "TEC-12: a tecla de um mapa desativado volta quando ele é ativado, então não se oferece", ATV,
           "        return sugerir(usadas_de(mapas, controles))",
           "        return sugerir(usadas_de({n: t for n, t in mapas.items() if self.esta_ativo(n)}, controles))"))
    add(_m("ATV74", "ativacao", "uma tecla reservada só é recusada em automação ativa (a desativada aceitaria Ctrl+T)",
           "TEC-11: a recusa vale em qualquer estado, o conflito de tecla ocupada é que só vale ativo", ATU,
           "        return recusa_de_reservada(tecla, nome, atual, usadas_de(self.mapas(), self.controles()))",
           '        return recusa_de_reservada(tecla, nome, atual, usadas_de(self.mapas(), self.controles())) if logica.esta_ativo(nome) else ""'))
    add(_m("ATV75", "ativacao", "a tecla reservada é conferida antes da ocupada: a pessoa não sabe quem já usa a tecla",
           "TEC-11: a ordem das recusas é inválida, ocupada, reservada (a que já existia desde a 25.8 vem primeiro)", ATU,
           L("        logica = self._estado()", "        if logica.esta_ativo(nome):"),
           L("        logica = self._estado()",
             "        reservada = recusa_de_reservada(tecla, nome, atual, usadas_de(self.mapas(), self.controles()))",
             "        if reservada:", "            return reservada", "        if logica.esta_ativo(nome):")))
    add(_m("ATV76", "ativacao", "a tecla reservada nunca é recusada ao mudar a tecla da automação",
           "TEC-11: Ctrl+T, A, o botão esquerdo do mouse... são recusados com o motivo", ATU,
           "        return recusa_de_reservada(tecla, nome, atual, usadas_de(self.mapas(), self.controles()))", '        return ""'))
    add(_m("ATV77", "ativacao", "o aviso de uma tecla que pode atrapalhar (botão lateral sozinho) não vai para a barra de status",
           "TEC-11: a tecla vale e o cuidado é dito", ATU,
           L("        if aviso:", "            self.janela.status_bar.showMessage(aviso, 12000)"),
           L("        if False:", "            self.janela.status_bar.showMessage(aviso, 12000)")))
    add(_m("ATV78", "ativacao", "o aviso é calculado depois de gravar a tecla: a tecla nova já é a atual e nunca avisa",
           "TEC-11: o aviso compara a tecla pedida com a que o mapa tinha ANTES", ATU,
           L("        aviso = aviso_de_reservada(tecla, mapa.hotkey, usadas_de(self.mapas(), self.controles()))", "        mapa.hotkey = tecla"),
           L("        mapa.hotkey = tecla", "        aviso = aviso_de_reservada(tecla, mapa.hotkey, usadas_de(self.mapas(), self.controles()))")))
    add(_m("ATV79", "ativacao", "o rótulo da tecla no editor deixa de dizer que a tecla está registrada mas não dispara",
           "A1: o editor mostra o aviso na linha da tecla", ATU, '            aviso = " (com aviso)"', '            aviso = ""'))
    add(_m("ATV80", "ativacao", "a sugestão do controlador ignora os atalhos de controle",
           "TEC-12: a tecla oferecida a uma automação nova não colide com F9, F10 e a parada de emergência", ATU,
           "        return self._estado().sugerir_tecla(self.mapas(), self.controles())", "        return self._estado().sugerir_tecla(self.mapas(), {})"))
    add(_m("ATV81", "ativacao", "a automação nova volta a nascer com a tecla \"=\", que nunca dispara",
           "TEC-12: a automação nova nasce em Ctrl+Shift+Alt+1 (ou na próxima livre)", JAN,
           '        new_map = AutomationMap(name=name.strip(), hotkey=self.ativacao.sugerir_tecla() or "=", repeat_count=-1)',
           '        new_map = AutomationMap(name=name.strip(), hotkey="=", repeat_count=-1)'))
    add(_m("ATV82", "ativacao", "a automação de demonstração volta a nascer com a tecla \"=\"",
           "TEC-12: a demonstração do primeiro uso nasce em Ctrl+Shift+Alt+1", JAN,
           'hotkey=self.ativacao.sugerir_tecla() or "=", repeat_count=1)', 'hotkey="=", repeat_count=1)'))
    add(_m("ATV83", "ativacao", "a tecla escolhida no fim da demonstração é gravada sem passar pela validação",
           "TEC-11: a demonstração aceita as mesmas teclas das Configurações", JAN,
           "self.ativacao.mudar_tecla(demo,hotkey.strip().upper())", "demo.hotkey=hotkey.strip().upper()"))
    add(_m("ATV84", "ativacao", "a pergunta da tecla nas Configurações volta a oferecer o \"=\" quando o mapa não tem tecla",
           "TEC-12: a pergunta já vem preenchida com a próxima combinação livre", JAN,
           'text=m.hotkey if m.hotkey and not m.hotkey.upper().startswith("MOUSE_") else self.ativacao.sugerir_tecla()',
           'text=m.hotkey if m.hotkey and not m.hotkey.upper().startswith("MOUSE_") else "="'))

    # ---------------------------------------------------------------------------------------------- pausar e continuar pelas teclas (achado 2.11)
    add(_m("PAU01", "motor", "pausar com sucesso diz que não pausou", "PAU-01: `pause()` devolve True quando pausou (a janela só avisa o usuário se mudou)",
           IS, L("        self._pause_event.clear()", "        return True"), L("        self._pause_event.clear()", "        return False")))
    add(_m("PAU02", "motor", "continuar sem pausa troca o estado de parado para executando (e não há thread)", "PAU-03: `resume()` só age em PAUSADO",
           IS, L("        if self.state.state != State.PAUSED:", "            return False", "        try:", "            self.state.transition_to(State.RUNNING)"),
           L("        try:", "            self.state.transition_to(State.RUNNING)")))
    add(_m("PAU03", "motor", "pausar no instante em que a execução termina levanta transição inválida", "PAU-04: a tecla vem de outra thread e perde a corrida sem erro",
           IS, L("            self.state.transition_to(State.PAUSED)", "        except core.InvalidStateTransition:"),
           L("            self.state.transition_to(State.PAUSED)", "        except KeyError:")))
    add(_m("PAU04", "motor", "continuar no instante em que a execução é parada levanta transição inválida", "PAU-04",
           IS, L("            self.state.transition_to(State.RUNNING)", "        except core.InvalidStateTransition:"),
           L("            self.state.transition_to(State.RUNNING)", "        except KeyError:")))
    add(_m("PAU05", "motor", "a pausa que perdeu a corrida diz que pausou", "PAU-04: `pause()` devolve False quando a execução já tinha acabado",
           IS, L("        except core.InvalidStateTransition:", "            return False", "        self._pause_event.clear()"),
           L("        except core.InvalidStateTransition:", "            return True", "        self._pause_event.clear()")))
    add(_m("PAU06", "motor", "continuar muda o estado mas não acorda a thread do motor", "PAU-02: a retomada segue do ponto onde parou",
           IS, L("        self._pause_event.set()", "        return True"), L("        pass", "        return True")))
    add(_m("PAU07", "motor", "pausar muda o estado mas não para a thread do motor", "PAU-01: nenhuma entrada nova durante a pausa",
           IS, L("        self._pause_event.clear()", "        return True"), L("        pass", "        return True")))
    add(_m("PAU08", "motor", "pausar solta as teclas que estavam apertadas", "o que NÃO muda: a pausa mantém o que estava apertado (md/ESPEC_PAUSA_TECLAS.md)",
           IS, L("        self._pause_event.clear()", "        return True"), L("        self._pause_event.clear()", "        self._release_all()", "        return True")))

    add(_m("PAU09", "controle", "F9 diz que pausou mesmo quando não havia nada para pausar", "PAU-03: sem execução, sem mensagem",
           CTL, L("        if not self.janela.engine.pause():", "            return False"), "        self.janela.engine.pause()"))
    add(_m("PAU10", "controle", "F10 diz que continuou mesmo quando não havia pausa", "PAU-03: sem pausa, sem mensagem",
           CTL, L("        if not self.janela.engine.resume():", "            return False"), "        self.janela.engine.resume()"))
    add(_m("PAU11", "controle", "a mensagem de pausa cita sempre F10", "PAU-01: cita a tecla de continuar que está configurada",
           CTL, '            texto = f"Automação pausada. Aperte {tecla} para continuar."', '            texto = "Automação pausada. Aperte F10 para continuar."'))
    add(_m("PAU12", "controle", "a mensagem manda apertar uma tecla de continuar que não está ativa", "PAU-01: tecla inválida ou repetida não é citada",
           CTL, "        if tecla:", "        if True:"))
    add(_m("PAU13", "controle", "a mensagem cita a tecla de pausar, não a de continuar", "PAU-01",
           CTL, 'ACAO_DE_CONTINUAR = "control:resume"', 'ACAO_DE_CONTINUAR = "control:pause"'))
    add(_m("PAU14", "controle", "a mensagem de pausa fica na barra para sempre (prazo 0)", "a mensagem não sobra depois de a automação ser parada",
           CTL, "PRAZO_DA_MENSAGEM_PAUSADA = 8000", "PRAZO_DA_MENSAGEM_PAUSADA = 0"))
    add(_m("PAU15", "controle", "pausar devolve False mesmo tendo pausado", "PAU-01: o retorno diz se mudou",
           CTL, L("        self.janela.status_bar.showMessage(texto, PRAZO_DA_MENSAGEM_PAUSADA)", "        return True"),
           L("        self.janela.status_bar.showMessage(texto, PRAZO_DA_MENSAGEM_PAUSADA)", "        return False")))
    add(_m("PAU16", "controle", "continuar não diz que continuou", "PAU-02: a mensagem de retomada",
           CTL, '        self.janela.status_bar.showMessage("Automação retomada.", PRAZO_DA_MENSAGEM_RETOMADA)', "        pass"))
    add(_m("PAU17", "controle", "a tecla de continuar é lida direto da configuração, sem conferir se está ativa", "PAU-01: o plano de atalhos é quem diz o que está ativo",
           CTL, L("        registro = next((r for r in self.janela.ativacao.plano().registros if r.acao == ACAO_DE_CONTINUAR), None)",
                  '        return registro.tecla if registro is not None else ""'),
           '        return self.janela.settings.get_control_hotkeys().get("resume", "")'))
    add(_m("PAU18", "controle", "o controlador usa o motor que a janela tinha ao ser criado, não o de agora", "o controlador lê o motor na hora, como o da ativação lê as configurações",
           CTL, funcao=_motor_guardado))

    add(_m("PAU19", "controle", "F9 chama continuar e não pausar", "PAU-05: cada tecla chama o seu método do controlador",
           JAN, "            self.controle.pausar()  # F9", "            self.controle.retomar()  # F9"))
    add(_m("PAU20", "controle", "a janela perde o ramo da tecla de pausar (a tecla chega e some)", "PAU-05: toda ação de controle registrada tem ramo",
           JAN, '        elif action_id == "control:pause":\n', '        elif action_id == "control:pausar":\n'))
    add(_m("PAU21", "controle", "a janela perde o ramo da tecla de continuar (a tecla chega e some)", "PAU-05",
           JAN, '        elif action_id == "control:resume":\n', '        elif action_id == "control:retomar":\n'))
    add(_m("PAU22", "controle", "a janela não cria o controlador de execução", "PAU-05: `self.controle` existe antes dos atalhos",
           JAN, "        self.controle = ControladorDeExecucao(self)", "        self.controle = None"))
    add(_m("PAU23", "controle", "o controlador é criado depois de os atalhos serem registrados", "PAU-05: um disparo cedo demais acharia a janela sem controlador",
           JAN, funcao=_controle_depois_dos_atalhos))

    # ---------------------------------------------------------------------------------------------- botões laterais (D1)
    add(_m("BTN01", "botoes", "o monitor volta a trocar X1 e X2 (a troca em dobro do 25.3)", "decisão D1: só o mouse virtual troca os nomes",
           IS, '        name = str(getattr(button, "name", str(button))).lower()', '        name = display_mouse_button_name(str(getattr(button, "name", str(button))).lower())'))
    add(_m("BTN02", "botoes", "o gravador volta a trocar X1 e X2", "decisão D1",
           IS, L("        name = str(name).lower()", "        if name in self.filters.ignored_mouse_buttons:"),
           L("        name = display_mouse_button_name(str(name).lower())", "        if name in self.filters.ignored_mouse_buttons:")))
    add(_m("BTN03", "botoes", "os atalhos voltam a trocar X1 e X2", "decisão D1",
           IS, L("        normalized = str(name).lower()", "        token_map = {"), L("        normalized = display_mouse_button_name(str(name).lower())", "        token_map = {")))
    add(_m("BTN04", "botoes", "o mouse virtual deixa de trocar os nomes para desenhar", "decisão D1: a troca visual existe",
           "automationstudio/main_window.py", "self.mouse_button_changed.emit(display_mouse_button_name(name), pressed)", "self.mouse_button_changed.emit(name, pressed)"))
    add(_m("BTN05", "botoes", "a constante da troca visual é desligada", "decisão D1: constante = True até a conferência no hardware",
           CORE, "DISPLAY_SWAPS_SIDE_BUTTONS = True", "DISPLAY_SWAPS_SIDE_BUTTONS = False"))
    add(_m("BTN06", "botoes", "a exibição troca qualquer botão, não só os laterais", "esquerdo, direito e meio nunca mudam de nome",
           CORE, '    if DISPLAY_SWAPS_SIDE_BUTTONS and raw in ("x1", "x2"):', "    if DISPLAY_SWAPS_SIDE_BUTTONS:"))

    # ---------------------------------------------------------------------------------------------- gravador
    add(_m("GRV01", "gravador", "a auto-repetição do sistema reinicia o início da tecla", "só o primeiro KEYDOWN conta como início",
           IS, "            self._open_presses.setdefault(key, _OpenPress(start=t))", "            self._open_presses[key] = _OpenPress(start=t)"))
    add(_m("GRV02", "gravador", "soltar algo que não foi pressionado durante a gravação quebra o gravador", "soltar sem pressão capturada é ignorado",
           IS, "        if open_press is None:", "        if False:"))
    add(_m("GRV03", "gravador", "a pausa descarta as teclas seguradas em vez de fechá-las", "pausa fecha as pressões abertas",
           IS, L("            now = self._elapsed()", "            for (input_type, target), open_press in list(self._open_presses.items()):",
                 "                self._append_command(input_type, target, open_press.start, now)", "            self._open_presses.clear()"),
           "            self._open_presses.clear()"))
    add(_m("GRV04", "gravador", "parar a gravação descarta as teclas ainda seguradas", "tecla pendurada é fechada no instante da parada",
           IS, L("        self._finalize_mouse_move(now)", "        for (input_type, target), open_press in list(self._open_presses.items()):",
                 "            self._append_command(input_type, target, open_press.start, now)"), "        self._finalize_mouse_move(now)"))
    add(_m("GRV05", "gravador", "a duração das teclas é sempre gravada, mesmo com o filtro desligado", "filtro 'gravar duração'",
           IS, "        if not self.filters.record_key_duration:", "        if False:"))
    add(_m("GRV06", "gravador", "o trajeto do mouse não é fechado em t = 1", "trajeto normalizado termina em 1",
           IS, '        if path[-1]["t"] < 1.0:', "        if False:"))
    add(_m("GRV07", "gravador", "o tremor do mouse (abaixo do limite de pixels) é gravado", "filtro de tremor",
           IS, "        if math.hypot(dx, dy) < min_px:", "        if False:"))
    add(_m("GRV08", "gravador", "a última amostra descartada pelo intervalo se perde (o cursor para antes de onde parou)", "achado 2.0x: última amostra do trajeto",
           IS, '            seg["pending"] = (t, int(x), int(y))\n', ""))
    add(_m("GRV09", "gravador", "a fotografia da gravação ignora a amostra pendente", "snapshot inclui a última amostra",
           IS, 'self._simplify_mouse_path(self._points_with_pending(seg), float(self.filters.mouse_jitter_px))',
           'self._simplify_mouse_path(list(seg["points"]), float(self.filters.mouse_jitter_px))'))
    add(_m("GRV10", "gravador", "fechar o movimento ignora a amostra pendente", "o movimento termina onde o cursor parou",
           IS, L("        points = self._points_with_pending(seg)", "        if not points:"), L('        points = list(seg.get("points", []))', "        if not points:")))
    add(_m("GRV11", "gravador", "o intervalo mínimo de amostragem do mouse é ignorado", "intervalo de amostragem",
           IS, "        if dt < min_dt:", "        if False:"))
    add(_m("GRV12", "gravador", "comandos que apenas se tocam passam a formar um grupo", "agrupamento só por sobreposição de verdade",
           IS, "                if cmd.effective_start < end:", "                if cmd.effective_start <= end:"))
    add(_m("GRV13", "gravador", "gravar é permitido com o motor executando", "execução exclusiva: gravar só a partir de IDLE",
           IS, L("        if self.state.state != State.IDLE:", "            raise RecorderError("), L("        if False:", "            raise RecorderError(")))
    add(_m("GRV14", "gravador", "parar a gravação não remove os ouvintes do monitor", "o gravador solta o monitor ao parar",
           IS, L("            if cb in lst:", "                lst.remove(cb)"), L("            if cb in lst:", "                pass")))
    add(_m("GRV15", "gravador", "cancelar a gravação não devolve o estado a IDLE", "cancelar volta a IDLE",
           IS, L("        self._active_mouse_move = None", "        if self.state.state == State.RECORDING:", "            self.state.transition_to(State.IDLE)"),
           "        self._active_mouse_move = None"))
    add(_m("GRV16", "gravador", "as teclas ignoradas pelo filtro são gravadas", "o atalho de gravar/parar não entra no mapa",
           IS, "        if name in self.filters.ignored_keys:", "        if False:"))
    add(_m("GRV17", "gravador", "retomar a gravação não desconta o tempo parado", "pausa não conta no tempo gravado",
           IS, L("        with self._lock:", "            self._paused_total += max(0.0, self._clock() - self._pause_started)"),
           L("        with self._lock:", "            self._paused_total += 0.0")))

    # ---------------------------------------------------------------------------------------------- modelo (core, conditions)
    add(_m("MOD01", "modelo", "o trajeto do mouse se perde ao salvar", "mapa salvo e relido é idêntico",
           CORE, '"mouse_path": copy.deepcopy(self.mouse_path),', '"mouse_path": [],'))
    add(_m("MOD02", "modelo", "a migração do padrão antigo (250 ms) também altera valores personalizados", "só o par exato 250 ms + 0,375 s é migrado",
           CORE, "        if _stable_value == 250 and abs(_after_value - 0.375) < 1e-9:", "        if _stable_value == 250:"))
    add(_m("MOD03", "modelo", "repeat_count = 0 de mapa antigo continua 0 (inválido)", "mapas antigos com repeat_count 0 viram 1",
           CORE, '(lambda n: 1 if n == 0 else n)(int(data.get("repeat_count", -1)))', 'int(data.get("repeat_count", -1))'))
    add(_m("MOD04", "modelo", "a velocidade do mapa não é lida do arquivo", "velocidade persiste",
           CORE, 'speed=float(data.get("speed", 1.0)),', "speed=1.0,"))
    add(_m("MOD05", "modelo", "a duração calculada do texto conta um caractere a mais", "duração do texto = caracteres x intervalo",
           CORE, '    return max(0.0, len(str(text or "")) * max(0.0, value))', '    return max(0.0, (len(str(text or "")) + 1) * max(0.0, value))'))
    add(_m("MOD06", "modelo", "abrir aplicativo termina no mesmo instante em que começa (sem a barreira planejada)", "a timeline representa a barreira de abertura",
           CORE, "            return self.effective_start + self.computed_delay_after", "            return self.effective_start"))
    add(_m("MOD07", "modelo", "o arquivo de mapa grava a versão de formato 0", "format_version",
           CORE, '"format_version": FORMAT_VERSION,', '"format_version": 0,'))
    add(_m("MOD08", "modelo", "mapa sem envelope (JSON editado à mão) não é lido", "leitor tolerante: aceita o mapa cru",
           CORE, '    map_data = payload["map"] if "map" in payload else payload', '    map_data = payload["map"]'))
    add(_m("MOD09", "modelo", "IDLE passa a poder ir direto para PAUSED", "máquina de estados: transições permitidas",
           CORE, "State.IDLE: {State.RECORDING, State.RUNNING},", "State.IDLE: {State.RECORDING, State.RUNNING, State.PAUSED},"))
    add(_m("MOD10", "modelo", "o instante dos pontos do trajeto não é proporcional à duração", "movimento mesclado: um evento por ponto em tempo proporcional",
           CORE, "time=start + cmd.duration*frac", "time=start + frac"))
    add(_m("MOD11", "modelo", "as condições são anexadas a TODOS os eventos do comando", "condições valem só antes do primeiro evento",
           CORE, L('    if events and getattr(cmd, "conditions", None):', "        events[0].wait_conditions = copy.deepcopy(cmd.conditions)"),
           L('    if events and getattr(cmd, "conditions", None):', "        for _ev in events:", "            _ev.wait_conditions = copy.deepcopy(cmd.conditions)")))
    add(_m("MOD12", "modelo", "tecla/botão com duração 0 passa a ser válido", "duração 0 deixaria a tecla presa: é erro",
           CORE, "self.duration == 0 and self.type in (InputType.KEY, InputType.MOUSE_BUTTON)", "self.duration < 0 and self.type in (InputType.KEY, InputType.MOUSE_BUTTON)"))
    add(_m("MOD13", "modelo", "mover o mouse com duração 0 passa a ser inválido", "só teclas e botões têm tempo pressionado",
           CORE, "self.duration == 0 and self.type in (InputType.KEY, InputType.MOUSE_BUTTON)", "self.duration == 0 and self.type in (InputType.KEY, InputType.MOUSE_BUTTON, InputType.MOUSE_MOVE)"))
    add(_m("MOD14", "modelo", "velocidade 0 passa a ser válida", "speed deve ser maior que 0",
           CORE, "        if self.speed <= 0:", "        if self.speed < 0:"))
    add(_m("MOD15", "modelo", "IDs duplicados não são reparados", "mapas antigos com IDs repetidos são consertados",
           CORE, "            if not cid or cid in seen:", "            if not cid:"))
    add(_m("MOD16", "modelo", "movimento com só um dos eixos definido passa a ser válido", "movimento do mouse sem posição completa é erro",
           CORE, "            elif self.x is None or self.y is None:", "            elif self.x is None and self.y is None:"))
    add(_m("MOD17", "modelo", "o estado RUNNING deixa de poder ir para STOPPING", "máquina de estados: transições permitidas",
           CORE, "State.RUNNING: {State.PAUSED, State.STOPPING, State.ERROR},", "State.RUNNING: {State.PAUSED, State.ERROR},"))
    add(_m("MOD18", "modelo", "movimento mesclado perde a marca merged_move ao carregar", "mapa salvo e relido é idêntico",
           CORE, 'merged_move=bool(data.get("merged_move", False)),', "merged_move=False,"))
    add(_m("MOD19", "modelo", "comando desativado volta ativado ao carregar", "mapa salvo e relido é idêntico",
           CORE, 'enabled=bool(data.get("enabled", True)),', "enabled=True,"))
    add(_m("MOD20", "modelo", "as condições do comando não são lidas do arquivo", "mapa salvo e relido é idêntico",
           CORE, 'conditions=[c for raw in data.get("conditions", []) if (c := WaitCondition.from_dict(raw)) is not None],', "conditions=[],"))
    add(_m("MOD21", "modelo", "o mapa seguinte (encadeamento) não é lido", "mapa salvo e relido é idêntico",
           CORE, 'next_map=data.get("next_map") or None,', "next_map=None,"))
    add(_m("MOD22", "modelo", "a estabilidade de uma condição não é lida", "mapa salvo e relido é idêntico",
           "automationstudio/conditions.py", 'stable_ms=int(data.get("stable_ms", 1000)),', "stable_ms=1000,"))
    add(_m("MOD23", "modelo", "o atraso posterior de uma condição não é gravado", "mapa salvo e relido é idêntico",
           "automationstudio/conditions.py", '            "after": self.after,', '            "after": 0.0,'))
    add(_m("MOD24", "modelo", "a constante de execução do core não muda quando o usuário a muda", "set_runtime_defaults é o único ponto que altera as constantes",
           CORE, "        TEXT_CHAR_INTERVAL = float(text_char_interval)", "        pass"))

    # ---- achados 2.09 e 2.10 (a pré-visualização alterava o mapa; mover/reordenar cortava as sobreposições em zero) e operações de edição
    COND = "automationstudio/conditions.py"
    add(_m("MOD25", "modelo", "a pré-visualização volta a reencadear (e alterar) os inícios do mapa", "achado 2.09: timeline_rows só lê o mapa",
           CORE, "        return [{'id':c.id,'start':round(float(c.effective_start),6)",
           "        self.reflow_timeline(False)\n        return [{'id':c.id,'start':round(float(c.effective_start),6)"))
    add(_m("MOD26", "modelo", "a distância entre comandos sobrepostos volta a ser cortada em zero", "achado 2.10: a sobreposição (lacuna negativa) é preservada",
           CORE, "                gaps[id(cmd)] = float(cmd.start) - (float(previous.start) + float(previous.computed_delay_after))",
           "                gaps[id(cmd)] = max(0.0, float(cmd.start) - (float(previous.start) + float(previous.computed_delay_after)))"))
    add(_m("MOD27", "modelo", "o primeiro comando pode ficar com início negativo depois de mover", "nenhum início fica negativo",
           CORE, "                new_start = max(0.0, gap)", "                new_start = gap"))
    add(_m("MOD28", "modelo", "um comando do meio pode ficar com início negativo depois de mover", "nenhum início fica negativo",
           CORE, "                new_start = max(0.0, float(previous.start) + float(previous.computed_delay_after) + gap)",
           "                new_start = float(previous.start) + float(previous.computed_delay_after) + gap"))
    add(_m("MOD29", "modelo", "reordenar aceita uma lista de IDs que não é a do mapa", "reorder_to_ids recusa o que não é uma permutação dos comandos",
           CORE, L("        if set(ordered_ids) != set(by_id):", "            return False"), L("        if False:", "            return False")))
    add(_m("MOD30", "modelo", "mover devolve a faixa final com um comando a mais", "move_commands devolve (primeiro, último) da faixa movida",
           CORE, "        return target_index, target_index + len(moving) - 1", "        return target_index, target_index + len(moving)"))
    add(_m("MOD31", "modelo", "mover para o mesmo lugar sobe o comando uma posição", "mover para a posição em que o comando já está não muda nada",
           CORE, "        before_target = sum(1 for i, c in enumerate(original) if c.id in ids and i < target_index)",
           "        before_target = sum(1 for i, c in enumerate(original) if c.id in ids and i <= target_index)"))
    add(_m("MOD32", "modelo", "copiar mantém o início absoluto em vez do relativo à seleção", "copiar guarda os inícios relativos à seleção",
           CORE, "            c.start = max(0.0, float(original.start) - base)", "            c.start = float(original.start)"))
    add(_m("MOD33", "modelo", "colar não encosta o bloco no fim do comando anterior", "colar ancora o bloco no fim do comando anterior",
           CORE, "        base = self.commands[index - 1].effective_end if anchor_to_previous and index > 0 else 0.0", "        base = 0.0"))
    add(_m("MOD34", "modelo", "exportar leva todos os grupos do mapa, não só os usados", "o pacote exportado só leva os grupos usados",
           CORE, "        gids={c.group_id for c in selected if c.group_id}", "        gids=set(self.groups)"))
    add(_m("MOD35", "modelo", "importar aceita um arquivo que não é um pacote de comandos", "importar recusa arquivo incompatível",
           CORE, "            raise ValueError('Arquivo de comandos incompatível.')", "            pass"))
    add(_m("MOD36", "modelo", "excluir compactando soma dois trechos removidos que se sobrepõem", "excluir compactando une os trechos sobrepostos",
           CORE, "                if not merged or a > merged[-1][1]:", "                if True:"))
    add(_m("MOD37", "modelo", "excluir compactando desloca também quem começa dentro do trecho removido", "só desloca quem começa depois do trecho removido",
           CORE, "                shift = sum(max(0.0, b - a) for a, b in merged if b <= c.start)", "                shift = sum(max(0.0, b - a) for a, b in merged if a <= c.start)"))
    add(_m("MOD38", "modelo", "o contador de IDs pode recuar", "o contador de IDs só avança",
           CORE, "            if value >= self._next:", "            if True:"))
    add(_m("MOD39", "modelo", "um observador de estado com defeito derruba a transição", "o estado muda mesmo que um observador falhe",
           CORE, L("                listener(previous, target)", "            except Exception:"), L("                listener(previous, target)", "            except ZeroDivisionError:")))
    add(_m("MOD40", "modelo", "um observador de estado com defeito derruba a parada de emergência", "a parada de emergência volta a IDLE mesmo que um observador falhe",
           CORE, L("                listener(previous, State.IDLE)", "            except Exception:"), L("                listener(previous, State.IDLE)", "            except ZeroDivisionError:")))
    add(_m("MOD41", "modelo", "o teclado ABNT2 embutido muda de tamanho", "o substituto do layout do teclado é o ABNT2 de 75 teclas",
           CORE, '        return {"ref_w":900,"ref_h":290,"keys":keys}', '        return {"ref_w":901,"ref_h":290,"keys":keys}'))
    add(_m("MOD42", "modelo", "a pasta de dados gravada no registro é ignorada", "a pasta de dados escolhida pelo usuário vale",
           CORE, "                if raw:", "                if False:"))
    add(_m("MOD43", "modelo", "escolher a pasta de dados não grava nada no registro", "a pasta de dados escolhida é gravada",
           CORE, "                winreg.SetValueEx(key, 'DataDir', 0, winreg.REG_SZ, str(folder.resolve()))", "                pass"))
    add(_m("MOD44", "modelo", "os nomes de teclas em minúsculas deixam de ser reconhecidos", "resolve_key_labels ignora maiúsculas e minúsculas",
           CORE, "    upper = raw.upper()", "    upper = raw"))
    add(_m("MOD45", "modelo", "repeat_count igual a 0 passa na validação do mapa", "o mapa recusa repeat_count 0",
           CORE, "        if self.repeat_count == 0:", "        if False:"))
    add(_m("MOD46", "modelo", "precisão da imagem fora de 0–1 passa na validação", "a condição de imagem recusa precisão fora de 0–1",
           COND, "            if not 0.0 <= confidence <= 1.0:", "            if False:"))
    add(_m("MOD47", "modelo", "uma condição lida de algo que não é objeto vira condição vazia em vez de ser descartada", "WaitCondition.from_dict devolve None para o que não é objeto",
           COND, "        if not isinstance(data, dict):", "        if False:"))
    add(_m("MOD48", "modelo", "o tipo do comando recebido como texto não é normalizado", "Command aceita o tipo escrito como texto",
           CORE, "        if not isinstance(self.type, InputType):", "        if False:"))
    add(_m("MOD49", "modelo", "um ponto ilegível do trajeto derruba a montagem da timeline", "a timeline ignora pontos ilegíveis do trajeto",
           CORE, L('                    px=int(point.get("x",cmd.x or 0)); py=int(point.get("y",cmd.y or 0))', "                except Exception:", "                    continue"),
           L('                    px=int(point.get("x",cmd.x or 0)); py=int(point.get("y",cmd.y or 0))', "                except ZeroDivisionError:", "                    continue")))
    add(_m("MOD50", "modelo", "o log de execução levanta exceção quando não consegue gravar", "o log de execução nunca derruba o programa",
           CORE, L("            f.write(f\"[{datetime.now().isoformat(timespec='seconds')}] {message}\\n\")", "    except Exception:"),
           L("            f.write(f\"[{datetime.now().isoformat(timespec='seconds')}] {message}\\n\")", "    except ZeroDivisionError:")))

    # ---------------------------------------------------------------------------------------------- validação do que o executor exige (F2, 25.9)
    add(_m("MOD51", "modelo", "um botão de mouse desconhecido passa na validação do comando", "F2: o mapa com um botão que o backend recusaria nem começa",
           CORE, "        elif self.type == InputType.MOUSE_BUTTON and str(self.target).lower() not in MOUSE_BUTTON_NAMES:", "        elif False:"))
    add(_m("MOD52", "modelo", "a validação do botão do mouse diferencia maiúsculas de minúsculas", "F2: \"Left\" executa (os backends comparam em minúsculas), então a validação não o recusa",
           CORE, "str(self.target).lower() not in MOUSE_BUTTON_NAMES", "str(self.target) not in MOUSE_BUTTON_NAMES"))
    add(_m("MOD53", "modelo", "abrir aplicativo sem alvo passa na validação do comando", "F2: o executor recusa o alvo vazio; a validação também",
           CORE, "        if self.type == InputType.APP_OPEN and not normalized_app_target(self.target):", "        if False:"))
    add(_m("MOD54", "modelo", "a normalização do alvo de abrir aplicativo não tira espaços nem aspas", "F2: alvo só com espaços ou aspas conta como vazio",
           CORE, '    return str(target or "").strip().strip(\'"\')', '    return str(target or "")'))
    add(_m("MOD55", "modelo", "repeat_count menor que -1 passa na validação do mapa", "F2: só -1 (infinito) e os positivos fazem sentido",
           CORE, "        elif self.repeat_count < -1:", "        elif False:"))
    add(_m("MOD56", "modelo", "repeat_count -1 (infinito) passa a ser recusado pela validação do mapa", "F2: -1 continua válido (2 dos 3 mapas reais o usam)",
           CORE, "        elif self.repeat_count < -1:", "        elif self.repeat_count <= -1:"))
    # ---------------------------------------------------------------------------------------------- condições de espera por imagem: a validação nunca lança (25.9)
    _EXC = "except (TypeError, ValueError, OverflowError):"   # aparece 3 vezes em conditions.py: precisão, intervalo e região, nessa ordem
    add(_m("MOD57", "modelo", "uma precisão ilegível (\"0,9\") volta a lançar exceção na validação em vez de virar mensagem", "a validação devolve o erro que aponta o valor, nunca lança",
           COND, _EXC, "except ZeroDivisionError:", ocorrencia=1, total=3))
    add(_m("MOD58", "modelo", "um intervalo ilegível volta a lançar exceção na validação", "a validação devolve o erro que aponta o valor, nunca lança",
           COND, _EXC, "except ZeroDivisionError:", ocorrencia=2, total=3))
    add(_m("MOD59", "modelo", "um valor ilegível da região volta a passar (ou a lançar) na validação", "a validação recusa o que vision.capture_region não converte (int)",
           COND, _EXC, "except ZeroDivisionError:", ocorrencia=3, total=3))
    add(_m("MOD60", "modelo", "a região é validada com float() em vez de int(), como o executor não faz", "paridade com vision.capture_region: \"10.5\" (texto) não converte com int()",
           COND, "                        value = int(region.get(key, 0))", "                        value = int(float(region.get(key, 0)))"))
    add(_m("MOD61", "modelo", "a mensagem da vírgula decimal deixa de dizer para usar ponto", "o erro de digitação mais provável (0,9) vem com a dica",
           COND, 'if isinstance(value, str) and "," in value else ""', 'if False else ""'))
    add(_m("MOD62", "modelo", "o valor ilegível aparece inteiro na mensagem (400 dígitos)", "a mensagem mostra o valor cortado em 40 caracteres",
           COND, '    return text if len(text) <= 40 else text[:37] + "..."', "    return text"))
    add(_m("MOD63", "modelo", "x e y negativos da região passam a ser recusados", "monitor à esquerda ou acima da tela principal tem coordenada negativa",
           COND, '                    if key in ("w", "h") and value < 0:', "                    if value < 0:"))
    add(_m("MOD64", "modelo", "largura ou altura negativa da região passa na validação", "a região negativa é recusada com a mensagem de antes",
           COND, '                    if key in ("w", "h") and value < 0:', "                    if False:"))
    # ---------------------------------------------------------------------------------------------- lacunas do modelo apontadas pela cobertura (25.9)
    add(_m("MOD65", "modelo", "o mapa criado sem tecla fica sem tecla", "mapa antigo salvo sem tecla ganha \"=\" ao abrir",
           CORE, L("        if not self.hotkey:", '            self.hotkey = "="'), L("        if False:", '            self.hotkey = "="')))
    add(_m("MOD66", "modelo", "o mapa lido sem tecla fica sem tecla (as duas camadas da tecla padrão)", "mapa antigo salvo sem tecla ganha \"=\" ao abrir",
           CORE, funcao=_sem_tecla_padrao))
    add(_m("MOD67", "modelo", "a duração total de um mapa vazio deixa de ser zero", "mapa sem comandos dura 0 s",
           CORE, L("        if not self.commands:", "            return 0.0"), L("        if not self.commands:", "            return 1.0")))
    add(_m("MOD68", "modelo", "a duração total de um mapa só com comandos desativados deixa de ser zero", "comando desativado não conta na duração",
           CORE, "        return max((c.effective_end for c in self.commands if c.enabled), default=0.0)",
           "        return max((c.effective_end for c in self.commands if c.enabled), default=1.0)"))
    add(_m("MOD69", "modelo", "o reparo de IDs aceita um ID novo que já está em uso", "dois comandos nunca ficam com o mesmo ID",
           CORE, "                while new_id in seen:", "                while False:"))
    add(_m("MOT34", "motor", "o executor abre o alvo sem tirar as aspas externas (conta diferente da validação)", "F2: executor e validação usam a mesma normalização do alvo",
           IS, "        exe = normalized_app_target(target)", '        exe = str(target or "").strip()'))
    add(_m("MOT35", "motor", "o executor deixa de recusar o alvo vazio de abrir aplicativo", "F2: sem programa a abrir, o executor recusa",
           IS, L("        if not exe:", '            raise RuntimeError("Nenhum aplicativo foi definido para abrir.")'),
           L("        if False:", '            raise RuntimeError("Nenhum aplicativo foi definido para abrir.")')))
    add(_m("W3222", "win32", "o backend Win32 aceita um terceiro botão lateral que a lista oficial não tem", "F2: validação e backend concordam nos nomes de botão",
           IS, '{"x1": self.XBUTTON1, "x2": self.XBUTTON2}', '{"x1": self.XBUTTON1, "x2": self.XBUTTON2, "x3": self.XBUTTON2}'))
    add(_m("MOT36", "motor", "executar logo depois de parar sem esperar não espera a thread antiga sair", "a thread da execução anterior sai antes de a nova começar (botão Parar + Executar)",
           IS, L("            self.stop(wait=True)", "        self._wait_previous_thread()"), "            self.stop(wait=True)", ocorrencia=1, total=1))
    add(_m("MOT37", "motor", "executar de dentro da thread do motor espera por si mesmo", "o encadeamento (run() chamado pela própria thread do motor) não se espera",
           IS, "        if previous is None or previous is threading.current_thread() or not previous.is_alive():", "        if previous is None or not previous.is_alive():"))
    add(_m("MOT38", "motor", "a espera pela thread antiga não tem prazo", "uma thread presa no backend não trava o run() para sempre",
           IS, "        previous.join(timeout=timeout)", "        previous.join()"))
    add(_m("MOT39", "motor", "o prazo da espera pela thread antiga é zero", "a thread da execução anterior sai antes de a nova começar (botão Parar + Executar)",
           IS, "    def _wait_previous_thread(self, timeout: float = 1.0) -> None:", "    def _wait_previous_thread(self, timeout: float = 0.0) -> None:"))
    add(_m("MOT40", "motor", "parar no instante em que a execução termina sozinha levanta transição inválida", "a parada que perde a corrida para o fim natural não levanta (nem a de emergência)",
           IS, L("        if self.state.state in (State.RUNNING, State.PAUSED):", "            self._transition_if_possible(State.STOPPING)"),
           L("        if self.state.state in (State.RUNNING, State.PAUSED):", "            self.state.transition_to(State.STOPPING)")))
    add(_m("MOT41", "motor", "duas paradas ao mesmo tempo: a que chega ao ocioso depois levanta transição inválida", "a troca final de `stop()` aceita que o estado já seja ocioso",
           IS, L("        if self.state.state == State.STOPPING:", "            self._transition_if_possible(State.IDLE)"),
           L("        if self.state.state == State.STOPPING:", "            self.state.transition_to(State.IDLE)")))
    add(_m("MOT42", "motor", "o fim natural que perde a corrida para a parada levanta na troca para parando (a thread do motor morre)", "`_finish` não levanta se uma parada mudou o estado",
           IS, L("            if self.state.state != State.STOPPING:", "                self._transition_if_possible(State.STOPPING)"),
           L("            if self.state.state != State.STOPPING:", "                self.state.transition_to(State.STOPPING)")))
    add(_m("MOT43", "motor", "o fim natural que perde a corrida para a parada levanta na troca para ocioso (a thread do motor morre)", "`_finish` não levanta se uma parada já deixou o estado ocioso",
           IS, L("                self._transition_if_possible(State.STOPPING)", "            self._transition_if_possible(State.IDLE)"),
           L("                self._transition_if_possible(State.STOPPING)", "            self.state.transition_to(State.IDLE)")))
    add(_m("MOT44", "motor", "o mapa seguinte começa mesmo com uma parada pedida no instante do fim", "parada pedida no instante do fim cancela o encadeamento",
           IS, "        if natural_end and not self._stop_requested.is_set() and self._current_map is not None and self._current_map.next_map:",
           "        if natural_end and self._current_map is not None and self._current_map.next_map:"))
    add(_m("MOT45", "motor", "a troca de estado tolerante a corrida deixa de ser tolerante", "uma troca que perdeu a corrida não levanta",
           IS, L("            self.state.transition_to(target)", "        except core.InvalidStateTransition:", "            return False"),
           L("            self.state.transition_to(target)", "        except core.InvalidStateTransition:", "            raise")))
    add(_m("MOT46", "motor", "erro de execução no instante da parada: a troca para ERROR levanta e a thread do motor morre sem avisar o erro", "o tratador de erro da execução aceita que a parada já deixou o estado ocioso",
           IS, "            self._transition_if_possible(State.ERROR)  # a parada de outra thread pode ter terminado antes: o erro ainda é avisado",
           "            self.state.transition_to(State.ERROR)  # a parada de outra thread pode ter terminado antes: o erro ainda é avisado"))
    add(_m("MOT47", "motor", "espera por aplicativo que falha no instante da parada: a troca para ERROR levanta e a thread do motor morre", "o tratador da espera por aplicativo aceita que a parada já deixou o estado ocioso",
           IS, "            self._transition_if_possible(State.ERROR)  # uma parada que terminou agora já deixou o estado ocioso",
           "            self.state.transition_to(State.ERROR)  # uma parada que terminou agora já deixou o estado ocioso"))

    # ---------------------------------------------------------------------------------------------- persistência
    add(_m("PER01", "persistencia", "excluir um mapa que não existe diz que excluiu", "delete_map devolve se algo foi excluído",
           PRJ, "        return cur.rowcount > 0", "        return True"))
    add(_m("PER02", "persistencia", "mapa ilegível some em silêncio (não entra em load_errors)", "mapa que não pôde ser lido fica visível",
           PRJ, '                self.load_errors.append(f"{name}: {reason}")', "                pass"))
    add(_m("PER03", "persistencia", "salvar não repara IDs duplicados", "IDs duplicados são reparados antes de gravar",
           PRJ, "        automation_map.repair_duplicate_command_ids()", "        pass", ocorrencia=1, total=2))
    add(_m("PER04", "persistencia", "salvar um mapa que já existe não atualiza o conteúdo", "salvar duas vezes grava a versão mais nova",
           PRJ, "ON CONFLICT(name) DO UPDATE SET payload=excluded.payload, updated_at=CURRENT_TIMESTAMP", "ON CONFLICT(name) DO NOTHING"))
    add(_m("PER05", "persistencia", "a conexão com o banco não é fechada", "nenhuma conexão SQLite vaza (trava de arquivo no Windows)",
           PRJ, L("        finally:", "            con.close()"), L("        finally:", "            pass"), ocorrencia=1, total=2))
    add(_m("PER06", "persistencia", "a migração dos JSON antigos roda de novo com o banco já preenchido", "migração só na primeira vez",
           PRJ, L("        if count:", "            return"), L("        if False:", "            return")))
    add(_m("PER07", "persistencia", "a migração do padrão antigo ignora o atraso pós-abertura", "só o par exato é migrado",
           PRJ, "            if saved.get('app_stable_ms') == 250 and abs(float(saved.get('app_after_open', -1)) - 0.375) < 1e-9:",
           "            if saved.get('app_stable_ms') == 250:"))
    add(_m("PER08", "persistencia", "as configurações visuais não são gravadas no banco", "configurações persistem",
           PRJ, "        self._data['visual']=dict(values); self.save()", "        self._data['visual']=dict(values)"))
    add(_m("PER09", "persistencia", "atalho de controle vazio é gravado", "atalhos de controle vazios não são gravados",
           PRJ, "{k:v for k,v in hotkeys.items() if v}", "dict(hotkeys)"))
    add(_m("PER10", "persistencia", "carregar um mapa pelo nome sempre tenta ler como arquivo JSON", "load_map lê do banco pelo nome",
           PRJ, "        if p.suffix.lower() == '.json':", "        if True:"))
    add(_m("PER11", "persistencia", "importar um mapa não o salva no banco", "import_map grava o mapa",
           PRJ, L("        automation_map = map_from_json(Path(source).read_text(encoding='utf-8'))", "        self.save_map(automation_map)"),
           "        automation_map = map_from_json(Path(source).read_text(encoding='utf-8'))"))
    add(_m("PER12", "persistencia", "salvar uma alteração do mapa limpa o 'refazer' só às vezes", "uma alteração nova descarta o 'refazer'",
           PRJ, "            self._redo.setdefault(m.name, []).clear()", "            pass"))
    add(_m("PER13", "persistencia", "o limite de memória do histórico não é limitado ao intervalo permitido", "limite de RAM do histórico",
           PRJ, "        self.ram_mb = max(self.MIN_RAM_MB, min(self.MAX_RAM_MB, int(ram_mb)))\n        self._undo", "        self.ram_mb = int(ram_mb)\n        self._undo"))
    add(_m("PER14", "persistencia", "desfazer não restaura os comandos", "desfazer devolve o mapa ao estado anterior",
           PRJ, "            m.commands=restored.commands; m.groups=restored.groups; m.repeat_count=restored.repeat_count",
           "            m.groups=restored.groups; m.repeat_count=restored.repeat_count"))
    add(_m("PER15", "persistencia", "desfazer não guarda o estado para 'refazer'", "refazer depois de desfazer",
           PRJ, 'dst.setdefault(m.name, []).append((current,self._size(current), label or "Alteração"))', "pass"))
    add(_m("PER16", "persistencia", "as configurações antigas (settings.json) migradas não são renomeadas", "migração de settings.json acontece uma vez",
           PRJ, "                legacy.rename(legacy.with_suffix('.json.migrado'))", "                pass"))
    add(_m("PER17", "persistencia", "uma configuração que não é JSON é descartada na leitura (em vez de ficar como texto)", "caminho gravado sem aspas por versão antiga continua valendo",
           PRJ, "            except Exception: self._data[key] = value", "            except Exception: pass"))
    add(_m("PER18", "persistencia", "a migração do padrão antigo derruba a leitura quando não consegue regravar", "ler as configurações nunca falha por causa da regravação",
           PRJ, L("                    self.save()", "                except Exception:"), L("                    self.save()", "                except ZeroDivisionError:")))
    add(_m("PER19", "persistencia", "o tamanho de um snapshot que não serializa deixa de contar 4096 bytes", "o histórico não quebra com um snapshot que não serializa",
           PRJ, "            return 4096", "            return 0"))

    # ---------------------------------------------------------------------------------------------- editor de comandos (2.07)
    i = INTERFACE
    add(_m("EDI01", "editor", "abrir um comando de texto e salvar apaga o texto", "achado 2.07: o editor carrega o texto",
           EDI, "        self.text_edit.setPlainText(str(getattr(c, 'text', '') or ''))\n", "", modo=i))
    add(_m("EDI02", "editor", "abrir e salvar apaga a descrição", "achado 2.07: o editor carrega a descrição",
           EDI, "        self.description.setText(str(getattr(c, 'description', '') or ''))\n", "", modo=i))
    add(_m("EDI03", "editor", "abrir e salvar zera o início do comando", "achado 2.07: o editor carrega o início",
           EDI, "        self._load_number(self.start, float(c.start))\n", "", modo=i))
    add(_m("EDI04", "editor", "abrir e salvar zera o atraso", "achado 2.07: o editor carrega o atraso",
           EDI, "        self._load_number(self.delay, float(c.delay))\n", "", modo=i))
    add(_m("EDI05", "editor", "abrir e salvar troca a duração por 0,1 s", "achado 2.07: o editor carrega a duração",
           EDI, "        self._load_number(self.duration, float(c.duration or .1))\n", "", modo=i))
    add(_m("EDI06", "editor", "abrir e salvar troca a direção e a quantidade da rolagem", "achado 2.07: o editor carrega a rolagem",
           EDI, "        self._load_scroll_widgets()\n", "", modo=i))
    add(_m("EDI07", "editor", "abrir e salvar apaga o grupo do comando", "achado 2.07: o editor carrega o grupo",
           EDI, "        self._select_group()\n", "", modo=i))
    add(_m("EDI08", "editor", "abrir e salvar apaga o processo a esperar", "achado 2.07: o editor carrega o processo",
           EDI, "        self._show_wait_process(getattr(c, 'wait_process', ''))\n", "", modo=i))
    add(_m("EDI09", "editor", "abrir e salvar zera o tempo limite da espera", "achado 2.07: o editor carrega o tempo limite",
           EDI, "        self._load_number(self.wait_timeout, float(getattr(c, 'wait_timeout', 0.0)))\n", "", modo=i))
    add(_m("EDI10", "editor", "abrir e salvar volta a estabilidade ao padrão", "achado 2.07: o editor carrega a estabilidade",
           EDI, "        self._load_number(self.wait_stable, int(getattr(c, 'wait_stable_ms', core.APP_STABLE_DEFAULT_MS)))\n", "", modo=i))
    add(_m("EDI11", "editor", "abrir e salvar volta o atraso pós-abertura ao padrão", "achado 2.07: o editor carrega o atraso pós-abertura",
           EDI, "        self._load_number(self.wait_after, float(getattr(c, 'wait_after_open', core.APP_AFTER_OPEN_DEFAULT)))\n", "", modo=i))
    add(_m("EDI12", "editor", "abrir e salvar apaga as condições do comando", "achado 2.07: o editor carrega as condições",
           EDI, L("        for existing in getattr(c, 'conditions', []) or []:", "            self._append_condition_item(existing)\n"), "", modo=i))
    add(_m("EDI13", "editor", "trocar de comando acumula as condições do anterior", "trocar de comando com o painel aberto recarrega tudo",
           EDI, "        self.condition_list.clear()\n", "", modo=i))
    add(_m("EDI14", "editor", "abrir um movimento e salvar perde a posição", "achado 2.07: o editor carrega a posição",
           EDI, "        self._move_pos = QPoint(int(c.x), int(c.y)) if c.x is not None and c.y is not None else None\n", "        self._move_pos = None\n", modo=i))
    add(_m("EDI15", "editor", "um valor maior que o limite da caixa é cortado ao abrir", "valor já salvo não é cortado no limite da caixa",
           EDI, L("        if value > spin.maximum():", "            spin.setMaximum(value)\n"), "", modo=i))
    add(_m("EDI16", "editor", "'manter pressionado' vira 'pressionar e soltar' ao abrir", "achado 2.07: o editor carrega o comportamento da tecla",
           EDI, "        action = c.action if c.type == InputType.KEY else ActionType.PRESS_AND_RELEASE\n", "        action = ActionType.PRESS_AND_RELEASE\n", modo=i))
    add(_m("EDI17", "editor", "o item-guia 'Nenhum aplicativo selecionado' é gravado como processo", "achado 2.07: o texto-guia nunca é um valor",
           EDI, "                return str(combo.itemData(i) or '')", "                return text", modo=i))
    add(_m("EDI18", "editor", "editar um comando desativado o reativa", "editar não reativa um comando desativado",
           EDI, "c.description=self.description.text().strip()\n", "c.description=self.description.text().strip(); c.enabled=True\n", modo=i))
    add(_m("EDI19", "editor", "editar um movimento mesclado zera a duração do trajeto", "achado 2.07: o trajeto gravado mantém o tempo",
           EDI, "            if not (c.merged_move and c.mouse_path): c.duration=0\n", "            c.duration=0\n", modo=i))
    add(_m("EDI20", "editor", "uma tecla que a lista não tem (ex.: ';') vira 'A' ao abrir", "achado 2.07: tecla fora da lista entra como item extra",
           EDI, "            if wanted and wanted not in vals: vals.append(wanted)\n", "", modo=i))
    add(_m("EDI21", "editor", "um aplicativo fora da lista vira o texto-guia ao abrir", "achado 2.07: executável fora da lista entra como item extra",
           EDI, "            if current and idx < 0:", "            if False:", modo=i))
    add(_m("EDI22", "editor", "o grupo que só o comando conhece perde o nome ao salvar", "achado 2.07: grupo fora da lista é preservado",
           EDI, "c.group=self.group_combo.currentText() if (c.group_id or self.group_combo.currentIndex() > 0) else ''",
           "c.group=self.group_combo.currentText() if c.group_id else ''", modo=i))
    add(_m("EDI23", "editor", "o alvo de um botão do mouse vira 'tecla' ao trocar o tipo", "alvo só é tecla quando o comando é do tipo tecla",
           EDI, "wanted=str(self._command.target or '').strip().upper() if self._command.type == InputType.KEY else ''",
           "wanted=str(self._command.target or '').strip().upper()", modo=i))
    add(_m("EDI24", "editor", "o alvo de uma tecla vira aplicativo ao trocar o tipo", "alvo só é aplicativo quando o comando abre aplicativo",
           EDI, "current=str(self._command.target or '') if self._command.type == InputType.APP_OPEN else ''", "current=str(self._command.target or '')", modo=i))
    add(_m("EDI25", "editor", "abrir aplicativo sem escolha grava o texto-guia como aplicativo", "achado 2.07: o texto-guia nunca é um valor",
           EDI, "c.target=self.target_combo.currentData() or ''; c.text=''; c.action=ActionType.PRESS_AND_RELEASE",
           "c.target=self.target_combo.currentData() or self.target_combo.currentText().strip(); c.text=''; c.action=ActionType.PRESS_AND_RELEASE", modo=i))
    add(_m("EDI26", "editor", "o rótulo da posição troca X e Y", "o rótulo mostra a posição certa",
           EDI, "f'Posição definida: X={self._move_pos.x()}, Y={self._move_pos.y()}'", "f'Posição definida: X={self._move_pos.y()}, Y={self._move_pos.x()}'", modo=i))
    add(_m("EDI27", "editor", "o editor aberto pela primeira vez não carrega os campos do comando", "achado 2.07: abrir e salvar sem mexer não altera o comando",
           EDI, "lay.addStretch(1); self._reload_from_command()", "lay.addStretch(1); self._set_type_from_command(); self._update_form()", modo=i))
    add(_m("EDI28", "editor", "load_command não recarrega os campos (só tipo e alvo)", "achado 2.07: trocar de comando recarrega todos os campos",
           EDI, L("        self._command = copy.deepcopy(command)", "        self._reload_from_command()"),
           L("        self._command = copy.deepcopy(command)", "        self._set_type_from_command(); self._update_form()"), modo=i))
    add(_m("EDI29", "editor", "a direção da rolagem para cima e para baixo é trocada ao abrir", "achado 2.07: o editor carrega a direção",
           EDI, "        direction = 0 if dy > 0 else 1 if dy < 0 else 2 if dx < 0 else 3 if dx > 0 else 0\n",
           "        direction = 1 if dy > 0 else 0 if dy < 0 else 2 if dx < 0 else 3 if dx > 0 else 0\n", modo=i))
    add(_m("EDI30", "editor", "a rolagem para cima é salva com o sinal trocado", "o comando de rolagem sai do editor com o sinal certo",
           EDI, "c.scroll_dy=(lines if direction=='up' else -lines if direction=='down' else 0)", "c.scroll_dy=(-lines if direction=='up' else lines if direction=='down' else 0)", modo=i))
    add(_m("EDI31", "editor", "o editor oferece um botão do mouse que a validação recusa", "F2: a lista de botões do editor é a mesma da validação (core.MOUSE_BUTTON_NAMES)",
           EDI, "('Botão lateral 2','x2')]", "('Botão lateral 2','x2'),('Botão lateral 3','x3')]", modo=i))
    # ---------------------------------------------------------------------------------------------- editor: condição de imagem com valor ilegível (25.9)
    _EXC_EDI = "except (TypeError, ValueError, OverflowError):"   # aparece 2 vezes em command_editor.py: _numero_ou_padrao e o rótulo da condição, nessa ordem
    add(_m("EDI32", "editor", "o rótulo da condição de imagem volta a lançar exceção com uma precisão ilegível (o comando não abre)", "um JSON editado à mão com \"0,9\" não impede de abrir o comando para corrigir",
           EDI, _EXC_EDI, "except ZeroDivisionError:", ocorrencia=2, total=2, modo=i))
    add(_m("EDI33", "editor", "editar uma condição de imagem com valor ilegível volta a lançar exceção", "o botão Editar carrega o padrão no campo que não dá para ler",
           EDI, _EXC_EDI, "except ZeroDivisionError:", ocorrencia=1, total=2, modo=i))
    add(_m("EDI34", "editor", "o rótulo mostra a precisão sem a regra do executor (nulo e zero valem 95%)", "o rótulo diz a precisão que vai valer de fato",
           EDI, "precision = f'{float(confidence or 0.95):.0%}'", "precision = f'{float(confidence):.0%}'", modo=i))
    add(_m("EDI35", "editor", "editar uma condição cuja região não é um objeto lança exceção", "região de outro tipo vira zeros no formulário",
           EDI, "        if not isinstance(region, dict):\n            region={}", "        if False:\n            region={}", modo=i))
    add(_m("EDI36", "editor", "editar uma condição de valor ilegível carrega 0 em vez do padrão", "o formulário abre com o padrão (95% e 0,5 s)",
           EDI, "        return tipo(padrao)", "        return tipo(0)", modo=i))
    add(_m("EDI37", "editor", "o rótulo de uma precisão ilegível não mostra o valor", "o rótulo mostra o que está gravado, para o usuário achar o erro",
           EDI, "precision = f'ilegível ({_valor_curto(confidence)})'", "precision = 'ilegível'", modo=i))
    add(_m("EDI38", "editor", "o valor ilegível aparece inteiro no rótulo da lista (centenas de caracteres)", "o rótulo mostra o valor cortado em 20 caracteres",
           EDI, '    return texto if len(texto) <= limite else texto[:limite - 3] + "..."', "    return texto", modo=i))
    # ---------------------------------------------------------------------------------------------- editor: o comando NOVO e os tempos globais (A9 do T3b)
    add(_m("EDI39", "editor", "o comando novo da barra lateral volta a nascer com 1000 ms / 0,3 s de fábrica, não com os tempos globais das Configurações",
           "A9: o editor abre o comando NOVO com os tempos globais configurados (Estabilidade e Atraso), lidos a cada abertura",
           EDI, "        self._command=command or Command(wait_stable_ms=core.APP_STABLE_DEFAULT_MS, wait_after_open=core.APP_AFTER_OPEN_DEFAULT); self._move_pos=None",
           "        self._command=command or Command(); self._move_pos=None", modo=i))
    add(_m("EDI40", "editor", "só a estabilidade do comando novo segue os tempos globais (o atraso volta ao de fábrica)",
           "A9: os DOIS tempos globais valem para o comando novo",
           EDI, "Command(wait_stable_ms=core.APP_STABLE_DEFAULT_MS, wait_after_open=core.APP_AFTER_OPEN_DEFAULT); self._move_pos=None",
           "Command(wait_stable_ms=core.APP_STABLE_DEFAULT_MS); self._move_pos=None", modo=i))
    add(_m("EDI41", "editor", "só o atraso do comando novo segue os tempos globais (a estabilidade volta à de fábrica)",
           "A9: os DOIS tempos globais valem para o comando novo",
           EDI, "Command(wait_stable_ms=core.APP_STABLE_DEFAULT_MS, wait_after_open=core.APP_AFTER_OPEN_DEFAULT); self._move_pos=None",
           "Command(wait_after_open=core.APP_AFTER_OPEN_DEFAULT); self._move_pos=None", modo=i))
    add(_m("EDI42", "editor", "o editor de um comando que JÁ existe passa a usar os tempos globais no lugar dos que o comando tem",
           "A9: os tempos globais valem só para o comando novo; abrir e salvar um comando existente o mantém (achado 2.07)",
           EDI, "        self._command=command or Command(wait_stable_ms=core.APP_STABLE_DEFAULT_MS, wait_after_open=core.APP_AFTER_OPEN_DEFAULT); self._move_pos=None",
           L("        self._command=command or Command(); self._move_pos=None",
             "        if command is not None:",
             "            self._command.wait_stable_ms, self._command.wait_after_open = core.APP_STABLE_DEFAULT_MS, core.APP_AFTER_OPEN_DEFAULT"), modo=i))
    add(_m("EDI43", "editor", "trocar de comando com o painel aberto (load_command) passa a usar os tempos globais no lugar dos do comando carregado",
           "A9: os tempos globais valem só para o comando novo, nunca para o que se carrega no painel aberto",
           EDI, L("        self._command = copy.deepcopy(command)", "        self._reload_from_command()"),
           L("        self._command = copy.deepcopy(command)",
             "        self._command.wait_stable_ms, self._command.wait_after_open = core.APP_STABLE_DEFAULT_MS, core.APP_AFTER_OPEN_DEFAULT",
             "        self._reload_from_command()"), modo=i))

    # ---------------------------------------------------------------------------------------------- redes de segurança dos testes
    add(_m("NET01", "redes", "a rede que bloqueia abrir aplicativo de verdade nos testes é desligada", "nenhum teste abre um aplicativo na máquina de quem roda a suíte",
           "tests/conftest.py", "    copia.Popen = bloqueado\n", "    copia.Popen = subprocess.Popen\n"))
    add(_m("NET02", "redes", "um arquivo de referência (golden) é adulterado: um evento muda de tipo", "os cenários comparam com o golden, evento a evento",
           GOLD + "abrir_aplicativo_esperar_digitar_e_salvar.json", '[3.6, "key_down", "S"]', '[3.6, "key_up", "S"]'))
    add(_m("NET03", "redes", "um arquivo de referência (golden) sem cenário que o use", "golden órfão é lixo que parece garantia",
           "tests/data/golden/orfao_sem_cenario.json", novos_arquivos=(("tests/data/golden/orfao_sem_cenario.json", "{}\n"),),
           antes="", depois="", funcao=None))
    add(_m("NET04", "redes", "um golden é editado à mão e sai do formato que o programa grava", "golden no formato que `serializar` produz",
           GOLD + "abrir_aplicativo_esperar_digitar_e_salvar.json", '"eventos": [', '"eventos":   ['))
    add(_m("NET05", "redes", "um golden é apagado", "todo cenário tem o seu golden",
           GOLD + "mapa_real_click_genshin.json", apagar=True))
    add(_m("NET06", "redes", "um teste de janela deixa de pedir o isolamento de GUI", "todo teste de janela usa a fixture gui",
           "tests/gui/test_command_dialog.py", "def test_comando_novo_nasce_ativado(gui):", "def test_comando_novo_nasce_ativado():"))
    add(_m("NET07", "redes", "um teste dorme 2 s em tempo real", "nenhum teste dorme mais de meio segundo de verdade",
           "tests/engine/test_engine_timing.py", acrescentar=L("def test_dorme_de_verdade():", "    import time", "    time.sleep(2)")))
    add(_m("NET08", "redes", "um arquivo de teste repete o nome de uma função de teste", "a segunda definição apagaria o primeiro teste",
           "tests/engine/test_engine_timing.py",
           funcao=lambda t: t + "\n\ndef test_comando_desativado_nao_chega_ao_backend():\n    assert True\n"))
    add(_m("NET09", "redes", "dois arquivos de teste com o mesmo nome", "nomes de arquivo de teste únicos no projeto",
           "tests/persistence/test_fake_clock.py", novos_arquivos=(("tests/persistence/test_fake_clock.py", "def test_x():\n    assert True\n"),)))
    add(_m("NET10", "redes", "o script .bat passa a ter só LF no fim das linhas", "scripts .bat com CRLF",
           "Iniciar.bat", binario=True, funcao=lambda b: b.replace(b"\r\n", b"\n")))
    add(_m("NET11", "redes", "o script de início volta a escolher 'py -3'", "o Python vem de python_version.txt",
           "Iniciar.bat", binario=True, funcao=lambda b: b.replace(b'py.exe -%AS_PY% -c "import PySide6', b'py.exe -3 -c "import PySide6', 1)))
    add(_m("NET12", "redes", "a versão do pacote diverge do README e do CHANGELOG", "uma versão só em código, README e CHANGELOG",
           "automationstudio/__init__.py", '__version__ = "25.6"', '__version__ = "25.5"'))
    add(_m("NET13", "redes", "o instalador deixa de instalar o pynput", "o instalador instala tudo o que o requirements.txt pede",
           "Instalar_Dependencias_Global.bat", binario=True, funcao=lambda b: b.replace(b"pynput", b"pynputx")))
    add(_m("NET14", "redes", "o título da janela ganha a versão escrita à mão", "a versão vem de um lugar só",
           "automationstudio/main_window.py", acrescentar='_TITULO_ANTIGO = "Automation Studio AS 25.5"'))
    add(_m("NET15", "redes", "o e2e do Windows chama um método que o ambiente não tem (erro de digitação em código cego)", "toda chamada do e2e existe na superfície do ambiente",
           "tests/testsupport/verificacoes_e2e.py", "            backend.key_down(nome)\n", "            backend.key_downn(nome)\n"))
    add(_m("NET16", "redes", "o e2e do Windows clica sem conferir que a janela de teste está na frente", "nenhum envio de entrada de verdade sem a conferência de primeiro plano",
           "tests/testsupport/verificacoes_e2e.py",
           L('        _ir_para(amb, janela, backend, "botao")', '        for botao in ("left", "middle", "right"):'),
           L("        backend.mouse_move(*janela.centro(\"botao\"))", '        for botao in ("left", "middle", "right"):')))

    # ---- a catraca de cobertura e o modo `cobertura` do atalho de testes
    CAT = "tests/testsupport/catraca_cobertura.py"
    add(_m("NET17", "redes", "a catraca aceita uma cobertura que caiu (comparação invertida)", "a cobertura de cada parte não pode cair",
           CAT, 'elif agora["percentual"] < antigo["percentual"] - tolerancia:', 'elif agora["percentual"] > antigo["percentual"] - tolerancia:'))
    add(_m("NET18", "redes", "a catraca ignora uma parte que sumiu da medição", "uma parte que some da medição é problema",
           CAT, '            problemas.append(f"{grupo}: sumiu da medição (o baseline tinha {antigo[\'percentual\']:.1f}%)")', "            pass"))
    add(_m("NET19", "redes", "a catraca esquece os ramos na porcentagem", "a porcentagem é a do coverage.py (linhas e ramos)",
           CAT, ' + int(resumo.get("covered_branches", 0) or 0)', ""))
    add(_m("NET20", "redes", "a primeira rodada não grava o baseline", "o baseline é gravado na primeira rodada",
           CAT, "    if args.gravar or baseline is None:", "    if args.gravar:"))
    add(_m("NET21", "redes", "uma queda regrava o baseline e apaga a prova", "uma queda nunca regrava o baseline sozinha",
           CAT, '        saida("\\nA COBERTURA CAIU (o baseline não foi alterado):")',
           '        gravar_baseline(args.baseline, atual, versao)\n        saida("\\nA COBERTURA CAIU (o baseline não foi alterado):")'))
    add(_m("NET22", "redes", "uma queda de cobertura sai com código 0", "uma queda de cobertura reprova (código 1)",
           CAT, '--gravar")\n        return 1\n', '--gravar")\n        return 0\n'))
    add(_m("NET23", "redes", "um módulo novo do pacote que nenhum grupo da catraca conhece", "todo módulo do pacote pertence a um grupo da catraca",
           "automationstudio/modulo_sem_grupo.py", novos_arquivos=(("automationstudio/modulo_sem_grupo.py", "VALOR = 1\n"),)))
    add(_m("NET24", "redes", "o modo cobertura não chama a catraca", "o modo cobertura confere a catraca",
           "tests/testsupport/rodar_testes.py", '"catraca_cobertura.py"', '"catraca_cobertura_inexistente.py"'))
    add(_m("NET25", "redes", "a catraca roda mesmo com uma medição parcial (argumentos extras)", "medição parcial não passa pela catraca",
           "tests/testsupport/rodar_testes.py", "            if extras:\n                plano.avisos.append", "            if False:\n                plano.avisos.append"))

    # ---- o lançador de testes: isolamento da janela principal, retomada depois de um travamento, resumo (25.6)
    RT = "tests/testsupport/rodar_testes.py"
    add(_m("NET26", "redes", "o `-m` que o usuário passou é descartado e só o do lançador vale",
           "um marcador do usuário é combinado com o do lançador, e não substituído (com dois `-m` só o último vale)",
           RT, '            saida += ["-m", f"({extras[i + 1]}) and ({expressao})"]', '            saida += ["-m", expressao]'))
    add(_m("NET27", "redes", "a coleta dos testes isolados pede justamente os que NÃO são isolados",
           "o passo isolado coleta só os testes marcados `isolado`",
           RT, '+ combinar_marcador(extras, "isolado")', '+ combinar_marcador(extras, "not isolado")'))
    add(_m("NET28", "redes", "o passo comum deixa de excluir os testes isolados",
           "a janela principal não roda também dentro do processo comum",
           RT, '        selecionados = combinar_marcador(extras, "not isolado") if isolar else extras', "        selecionados = extras"))
    add(_m("NET29", "redes", "o tempo do pytest-timeout de um teste isolado passa do tempo do lançador",
           "ordem dos tempos: vigia < pytest-timeout < lançador",
           RT, "timeout_s=LIMITE_ISOLADO_S - 30)", "timeout_s=LIMITE_ISOLADO_S + 30)"))
    add(_m("NET30", "redes", "um teste isolado que estourou o tempo não é dado como travado",
           "estourar o tempo é TRAVOU",
           RT, "    if estourou or deixou_relatorio or codigo == diag.CODIGO_DE_TRAVAMENTO:", "    if deixou_relatorio or codigo == diag.CODIGO_DE_TRAVAMENTO:"))
    add(_m("NET31", "redes", "a saída com o código do vigia (86) não é dada como travamento",
           "o código 86 é TRAVOU",
           RT, "    if estourou or deixou_relatorio or codigo == diag.CODIGO_DE_TRAVAMENTO:", "    if estourou or deixou_relatorio:"))
    add(_m("NET32", "redes", "um teste isolado que só foi PULADO é contado como OK",
           "um teste pulado aparece como PULADO no resumo",
           RT, '        return "PULADO" if resumo and "skipped" in resumo and "passed" not in resumo else "OK"', '        return "OK"'))
    add(_m("NET33", "redes", "o processo que morreu por queda do Qt é chamado de falha de teste",
           "uma queda do Qt (código estranho) é QUEDA, e não FALHOU",
           RT, L('        return "FALHOU"', '    return "QUEDA"'), L('        return "FALHOU"', '    return "FALHOU"')))
    add(_m("NET34", "redes", "depois de um travamento o passo comum não roda de novo",
           "um travamento não esconde os testes que viriam depois dele",
           RT, L('        if not nodeid or "pytest" not in comando or tentativa == TENTATIVAS_DE_RETOMADA:', "            break"),
           L("        if True:", "            break")))
    add(_m("NET35", "redes", "a rodada que travou, mas em que o resto passou, sai com código 0",
           "houve travamento: a rodada não está limpa",
           RT, "    if travados and codigo == 0:", "    if False and codigo == 0:"))
    add(_m("NET36", "redes", "a nova rodada não deixa de fora o teste que travou",
           "a retomada roda SEM o teste que travou (`--deselect`)",
           RT, '        adicionais += ["--deselect", nodeid]', "        adicionais += []"))
    add(_m("NET37", "redes", "os relatórios de travamento da rodada anterior não são apagados antes de começar",
           "um relatório velho não pode acusar um teste da rodada nova",
           RT, "                caminho.unlink()", "                pass"))
    add(_m("NET38", "redes", "o texto do relatório de travamento é lido desde o começo do arquivo",
           "só o texto NOVO do relatório pertence ao teste que acabou de rodar",
           RT, "        entrada.seek(tamanho_antes)", "        entrada.seek(0)"))
    add(_m("NET39", "redes", "o relatório do alarme nativo é anexado mas não apagado",
           "o arquivo do alarme nativo não sobra para o teste seguinte",
           RT, "            nativo.unlink()", "            pass"))
    add(_m("NET40", "redes", "nenhum teste rodou em lugar nenhum e a rodada sai com código 0",
           "nada rodar é falha (código 5)",
           RT, "            codigo = 5   # nada rodou em lugar nenhum", "            codigo = 0   # nada rodou em lugar nenhum"))
    add(_m("NET41", "redes", "o passo comum vazio (código 5) reprova a rodada mesmo com o passo isolado rodando",
           "o passo comum pode ficar vazio quando o `-k` só casa com testes isolados",
           RT, L("                if vazio:", "                    codigo_do_passo = 0"), L("                if False:", "                    codigo_do_passo = 0")))
    add(_m("NET42", "redes", "o passo isolado com uma falha sai com código 0",
           "a falha de um teste isolado reprova a rodada",
           RT, '    return (diag.CODIGO_DE_TRAVAMENTO if so_travamentos else 1), registros', "    return 0, registros"))
    add(_m("NET43", "redes", "o resumo não manda enviar o relatório de travamento",
           "o resumo diz qual arquivo enviar quando algum teste travou",
           RT, '    if any(r.estado == "TRAVOU" for r in resultados):', "    if False:"))
    add(_m("NET44", "redes", "o teste isolado que passa do tempo não é encerrado à força",
           "o lançador mata o processo que passa do tempo e segue para o próximo teste",
           RT, "                    processo.kill()", "                    pass"))
    add(_m("NET45", "redes", "o teste isolado roda sem tempo limite",
           "cada teste isolado tem tempo limite",
           RT, "_rodar(passo.comando + [nodeid], raiz, env, arquivo, passo.limite_s)", "_rodar(passo.comando + [nodeid], raiz, env, arquivo)"))
    add(_m("NET46", "redes", "o relatório de travamento deixado pelo teste não conta como travamento",
           "o relatório do vigia ou do alarme nativo classifica o teste como TRAVOU, mesmo com código de saída 1",
           RT, "        deixou_relatorio = bool(_recolher_relatorios(raiz, antes))", "        deixou_relatorio = False"))
    add(_m("NET47", "redes", "uma coleta que falha é tratada como 'nenhum teste isolado'",
           "uma coleta que falha reprova a rodada",
           RT, "        if codigo not in (0, 5) or estourou:", "        if False:"))
    add(_m("NET48", "redes", "os relatórios de travamento velhos deixam de ser apagados pelo plano",
           "o plano manda apagar os relatórios de travamento antes de começar",
           RT, '        plano.apagar_antes = [f"logs/{diag.ARQUIVO_DO_RELATORIO}", f"logs/{diag.ARQUIVO_DO_ALARME_NATIVO}"]', "        plano.apagar_antes = []"))
    add(_m("NET49", "redes", "o ambiente das rodadas deixa de forçar o modo UTF-8 do Python",
           "o log com acento (pasta de usuário acentuada) sai legível",
           RT, '    env.setdefault("PYTHONUTF8", "1")', "    pass"))
    add(_m("NET50", "redes", "a cobertura deixa de apagar os dados da rodada anterior",
           "dados velhos de cobertura não entram no relatório novo",
           RT, '            plano.apagar_antes += ["logs/.coverage*", "logs/coverage.json"]', "            pass"))
    add(_m("NET51", "redes", "a cobertura roda sem `-p`: cada processo apaga os dados do anterior",
           "cada processo grava o seu arquivo de dados de cobertura",
           RT, '"run", "-p", "--branch"', '"run", "--branch"'))
    add(_m("NET52", "redes", "a cobertura não junta os dados dos vários processos",
           "os dados de todos os processos são combinados antes do relatório",
           RT, '[[sys.executable, "-m", "coverage", "combine"], [sys.executable, "-m", "coverage", "report", "-m"]]',
           '[[sys.executable, "-m", "coverage", "report", "-m"]]'))

    # ---- o diagnóstico de travamento (25.6)
    DQ = "tests/testsupport/diagnostico_qt.py"
    add(_m("NET53", "redes", "o diagnóstico troca BLOQUEIO por LAÇO DE EVENTOS",
           "o diagnóstico diz se o Qt está bloqueado (nenhum evento) ou em laço (eventos sem parar)",
           DQ, "    if silencio >= silencio_minimo_s:", "    if silencio < silencio_minimo_s:"))
    add(_m("NET54", "redes", "o vigia encerra o processo com um código que o lançador não reconhece",
           "o vigia sai com o código 86",
           DQ, "        self._sair(CODIGO_DE_TRAVAMENTO)", "        self._sair(1)"))
    add(_m("NET55", "redes", "o vigia dispara mesmo depois de o teste ter terminado",
           "um teste que terminou a tempo não é encerrado pelo vigia",
           DQ, L("        if self._parar.is_set():", "            return                                   # o teste terminou neste instante"),
           L("        if False:", "            return                                   # o teste terminou neste instante")))
    add(_m("NET56", "redes", "o travamento é atribuído ao PRIMEIRO teste citado no relatório",
           "o relatório vale para o último teste citado",
           DQ, "    ultimo = achados[-1]", "    ultimo = achados[0]"))
    add(_m("NET57", "redes", "o arquivo do alarme nativo sobra quando o teste termina a tempo",
           "o arquivo do alarme nativo só existe se o alarme disparou",
           DQ, "            self.arquivo_nativo.unlink()", "            pass"))
    add(_m("NET58", "redes", "o alarme nativo dispara junto com o vigia, e não depois dele",
           "o alarme nativo é a rede de segurança: dispara DEPOIS do vigia",
           DQ, "faulthandler.dump_traceback_later(self.limite_s + FOLGA_DO_ALARME_NATIVO_S, exit=True,",
           "faulthandler.dump_traceback_later(self.limite_s, exit=True,"))
    add(_m("NET59", "redes", "o alarme nativo despeja as pilhas mas não encerra o processo",
           "o alarme nativo encerra o processo travado",
           DQ, "FOLGA_DO_ALARME_NATIVO_S, exit=True, file=", "FOLGA_DO_ALARME_NATIVO_S, exit=False, file="))
    add(_m("NET60", "redes", "o filtro de eventos CONSOME os eventos",
           "o filtro só observa: nunca consome um evento",
           DQ, L("            return False", "", "    filtro = FiltroDeEventos()"), L("            return True", "", "    filtro = FiltroDeEventos()")))
    add(_m("NET61", "redes", "as mensagens do Qt deixam de ser impressas no console",
           "o tratador de mensagens anota E continua imprimindo",
           DQ, "                print(mensagem, file=sys.__stderr__, flush=True)", "                pass"))
    add(_m("NET62", "redes", "o tratador de mensagens anterior do Qt não é restaurado",
           "ao encerrar, o tratador de mensagens do Qt volta ao anterior",
           DQ, "        qtcore.qInstallMessageHandler(anterior)", "        qtcore.qInstallMessageHandler(None)"))
    add(_m("NET63", "redes", "um limite de tempo zero ou negativo no ambiente é aceito",
           "o limite do ambiente só vale se for um número positivo",
           DQ, "    return valor if valor > 0 else padrao", "    return valor"))
    add(_m("NET64", "redes", "o cabeçalho do relatório de travamento perde a marca que o lançador lê",
           "o lançador lê do relatório QUAL teste travou",
           DQ, '              f"{MARCA_DO_TESTE}{nome}",', '              f"{nome}",'))
    add(_m("NET65", "redes", "o vigia ignora a fase atual do teste que o pytest informa",
           "o relatório diz em que fase (setup, call, teardown) o teste travou",
           DQ, '        return os.environ.get("PYTEST_CURRENT_TEST") or self.nome', "        return self.nome"))
    add(_m("NET66", "redes", "o alarme consulta o Qt (versões e plataforma) na thread do vigia",
           "a thread do vigia só lê estruturas do Python: o ambiente é descrito antes, na thread da interface",
           DQ, "mensagens=self.mensagens, pilhas=pilhas_das_threads(), ambiente=self.ambiente, agora=agora,",
           "mensagens=self.mensagens, pilhas=pilhas_das_threads(), ambiente=descrever_ambiente(), agora=agora,"))
    add(_m("NET67", "redes", "encerrar o vigia deixa o filtro de eventos instalado na aplicação",
           "ao encerrar, o filtro de eventos é removido",
           DQ, "            self._desfazer.append(remover)", "            pass"))
    add(_m("NET68", "redes", "o executor mínimo não informa qual é o teste atual",
           "o vigia sabe qual teste travou também sem o pytest",
           "tests/testsupport/run_minimal.py",
           '        os.environ["PYTEST_CURRENT_TEST"] = f"{nodeid} (call)"  # como o pytest: o vigia de testes de janela o lê', "        pass"))

    # ---- a higiene das janelas e o relato das falhas (25.6)
    GH = "tests/testsupport/gui_helpers.py"
    add(_m("NET69", "redes", "processar os eventos faz uma passada só quando o tempo é zero",
           "uma passada só deixa o layout de uma janela nova pela metade: no mínimo duas",
           GH, "        if passadas >= passadas_minimas and relogio() >= fim:", "        if relogio() >= fim:"))
    add(_m("NET70", "redes", "esvaziar a fila não manda executar os `deleteLater` pendentes",
           "o `processEvents` fora de um laço de eventos não executa os `deleteLater`: é preciso enviá-los",
           GH, L("    try:", "        enviar_exclusoes()"), L("    try:", "        pass")))
    add(_m("NET71", "redes", "esvaziar a fila não processa os eventos que a exclusão deixou",
           "depois das exclusões a fila é processada de novo",
           GH, L("        pass", "    processar_eventos(0, app=app, relogio=relogio, dormir=dormir)"), "        pass"))
    add(_m("NET72", "redes", "descartar as janelas não manda destruí-las",
           "as janelas de um teste não ficam vivas no teste seguinte",
           GH, "        janela.deleteLater()", "        pass"))
    add(_m("NET73", "redes", "descartar as janelas não para o motor",
           "o motor de uma janela descartada não continua rodando",
           GH, "        janela.engine.emergency_stop()", "        pass"))
    add(_m("NET74", "redes", "descartar as janelas não para o relógio da interface",
           "o relógio da interface de uma janela descartada não continua disparando",
           GH, "        janela._ui_refresh_timer.stop()", "        pass"))
    add(_m("NET75", "redes", "descartar as janelas não esvazia a fila de eventos",
           "nada de um teste sobra na fila do seguinte",
           GH, "    esvaziar_fila(app, **opcoes)", "    pass"))
    add(_m("NET76", "redes", "descartar as janelas não deixa o coletor de lixo do Python soltar os ciclos",
           "as janelas formam ciclos de referência: o coletor roda ao fim do teste",
           GH, L("    esvaziar_fila(app, **opcoes)", "    coletar()"), "    esvaziar_fila(app, **opcoes)"))
    add(_m("NET77", "redes", "uma falha de teste não é impressa na hora",
           "a falha aparece no console quando acontece, não só no fim da rodada",
           "tests/conftest.py", '        print("\\n".join(partes), flush=True)', "        pass"))
    add(_m("NET78", "redes", "um teste que passou também é impresso como falha",
           "só o que falhou é impresso na hora",
           "tests/conftest.py", L('    if not getattr(report, "failed", False):', "        return"), L("    if False:", "        return")))
    add(_m("NET79", "redes", "a fixture `gui` não liga o vigia de travamento",
           "todo teste de janela tem o vigia ligado",
           "tests/conftest.py", '    diagnostico_qt.iniciar(os.environ.get("PYTEST_CURRENT_TEST", "teste de janela"), ROOT / "logs")', "    pass", modo=i))
    add(_m("NET80", "redes", "a fixture `gui` deixa o vigia armado depois do teste",
           "um vigia que sobra mataria o processo no meio de outro teste",
           "tests/conftest.py", "    diagnostico_qt.encerrar_atual()", "    pass", modo=i))
    add(_m("NET81", "redes", "o teste da janela principal deixa de ser isolado (marcador `isolado` removido)",
           "todo teste que abre a janela principal roda um por processo",
           "tests/gui/test_main_window_smoke.py", "pytestmark = [pytest.mark.gui, pytest.mark.isolado]", "pytestmark = [pytest.mark.gui]"))
    add(_m("NET82", "redes", "o marcador `isolado` deixa de ser declarado no pytest.ini",
           "todo marcador usado nos testes está declarado (o pytest estrito recusaria)",
           "pytest.ini", "\n    isolado: o Rodar_Testes.bat roda cada um num processo próprio, com tempo limite (janela principal)", ""))

    # ---- os .bat e a pasta de usuário com acento (25.6)
    add(_m("NET83", "redes", "o script de início volta a copiar o caminho do Python com `for /f`",
           "nenhum .bat copia texto do Python para uma variável (o cmd entende errado um caminho com acento)",
           "Iniciar.bat", binario=True,
           funcao=lambda b: b.replace(b'set "PYTHONUTF8="\r\n',
                                      b'for /f "delims=" %%P in (\'py.exe -%AS_PY% -c "import sys; print(sys.executable)"\') do set "PYTHONW=%%P"\r\nset "PYTHONUTF8="\r\n', 1)))
    add(_m("NET84", "redes", "o script de início ganha uma letra acentuada",
           "os .bat só têm ASCII (o cmd lê o arquivo na página de código do console)",
           "Iniciar.bat", binario=True,
           funcao=lambda b: b.replace(b"rem O programa abre pelo pyw.exe", "rem O programa abre pelo pyw.exe, não".encode("utf-8"), 1)))
    add(_m("NET85", "redes", "o script de início grava o log do Python sem o modo UTF-8",
           "o Python que escreve no log roda em modo UTF-8",
           "Iniciar.bat", binario=True, funcao=lambda b: b.replace(b'set "PYTHONUTF8=1"', b'set "PYTHONUTF8="', 1)))
    # --- o passo isolado desiste depois de travamentos SEGUIDOS (poupa o tempo de quem tem uma rodada de 22 travamentos)
    add(_m("NET86", "redes", "o passo isolado não desiste depois de vários travamentos seguidos",
           "depois de 3 travamentos seguidos os testes que faltam não rodam e a rodada diz quantos foram",
           RT, '        if seguidos >= LIMITE_DE_TRAVAMENTOS_SEGUIDOS and numero < len(ids):', "        if False:"))
    add(_m("NET87", "redes", "um teste que passa não zera a contagem de travamentos seguidos",
           "só travamentos SEGUIDOS interrompem o passo isolado",
           RT, '        seguidos = seguidos + 1 if estado == "TRAVOU" else 0', '        seguidos = seguidos + 1 if estado == "TRAVOU" else seguidos'))
    add(_m("NET88", "redes", "o passo isolado desiste no primeiro travamento",
           "o limite de travamentos seguidos é 3",
           RT, "LIMITE_DE_TRAVAMENTOS_SEGUIDOS = 3 ", "LIMITE_DE_TRAVAMENTOS_SEGUIDOS = 1 "))
    add(_m("NET89", "redes", "os testes que não rodaram somem do registro do passo isolado",
           "cada teste que não rodou aparece como NAO_RODOU",
           RT, '            registros += [{"nodeid": restante, "estado": "NAO_RODOU", "segundos": 0.0, "codigo": None} for restante in restantes]',
           "            registros += []"))
    add(_m("NET90", "redes", "o código do passo isolado é o do primeiro teste ruim (um travamento esconde uma falha que veio depois)",
           "uma falha de teste vale mais que um travamento no código de saída do passo isolado",
           RT, '    return (diag.CODIGO_DE_TRAVAMENTO if so_travamentos else 1), registros',
           '    return (diag.CODIGO_DE_TRAVAMENTO if ruins[0]["estado"] == "TRAVOU" else 1), registros'))
    add(_m("NET91", "redes", "um travamento esconde a falha de outro teste no código de saída do passo isolado",
           "uma falha de teste vale mais que um travamento no código de saída do passo isolado",
           RT, '    so_travamentos = all(r["estado"] in ("TRAVOU", "NAO_RODOU") for r in ruins)',
           '    so_travamentos = any(r["estado"] in ("TRAVOU", "NAO_RODOU") for r in ruins)'))
    add(_m("NET92", "redes", "os testes que não rodaram contam como falha no código de saída do passo isolado",
           "depois de 3 travamentos seguidos o código de saída continua sendo o do travamento (86)",
           RT, '    so_travamentos = all(r["estado"] in ("TRAVOU", "NAO_RODOU") for r in ruins)',
           '    so_travamentos = all(r["estado"] in ("TRAVOU",) for r in ruins)'))
    add(_m("NET93", "redes", "encerrar um teste de janela não esvazia a fila de eventos",
           "o que o teste deixou na fila (e as exclusões pendentes) não sobra para o teste seguinte",
           GH, "        esvaziar_fila(app=app, **opcoes)", "        pass"))
    add(_m("NET94", "redes", "encerrar um teste de janela não deixa o coletor de lixo do Python soltar o que sobrou",
           "o lixo de um teste de janela é solto ao fim dele, e não no meio de um teste posterior (abort do Windows de 01/11/2026)",
           GH, L("    finally:", "        coletar()"), L("    finally:", "        pass")))
    add(_m("NET95", "redes", "a fixture `gui` não chama o encerramento do teste de janela",
           "todo teste de janela solta o seu lixo ao terminar",
           "tests/conftest.py", "        gui_helpers.encerrar_teste_de_janela()   # o lixo do teste é solto AGORA, e não no meio de um teste posterior",
           "        pass"))

    # ---------------------------------------------------------------------------------------------- checagens estáticas
    add(_m("EST01", "estatico", "nome inexistente numa função pouco usada (KeyCode digitado errado)", "achado 1.04: nome global inexistente",
           IS, "        return KeyCode.from_char(text)", "        return KeyCodeX.from_char(text)"))
    add(_m("EST02", "estatico", "um método é definido duas vezes na mesma classe", "achado 1.0x: a segunda definição apaga a primeira",
           IS, L("    def is_running(self) -> bool:", "        return self.state.state in (State.RUNNING, State.PAUSED)"),
           L("    def is_running(self) -> bool:", "        return self.state.state in (State.RUNNING, State.PAUSED)", "",
              "    def is_running(self) -> bool:", "        return False")))
    add(_m("EST03", "estatico", "chamada a um método privado que não existe, numa tela que nenhum teste de lógica executa", "chamada self._metodo() sem definição",
           "automationstudio/overlays.py", "scale,ox,oy=self._transform(); px=", "scale,ox,oy=self._transformx(); px="))
    add(_m("EST04", "estatico", "um sinal da ponte do motor perde o connect", "todo sinal das pontes tem connect",
           "automationstudio/main_window.py", "        self.bridge.chain_requested.connect(self._on_chain_requested)\n", ""))
    add(_m("EST05", "estatico", "uma constante de execução é copiada por valor fora do core", "constantes de execução têm fonte única no core",
           PRJ, "class MapHistory:", "_COPIA_DO_PADRAO = APP_STABLE_DEFAULT_MS\n\n\nclass MapHistory:"))
    add(_m("EST06", "estatico", "uma string com \\n literal (barra + n) em vez de quebra de linha", "nenhuma string do pacote tem \\n literal",
           "automationstudio/vision.py", acrescentar="_TEXTO_COM_BARRA_N = 'linha1\\\\nlinha2'"))
    add(_m("EST07", "estatico", "um novo `import *`", "catraca: import * só diminui",
           "automationstudio/vision.py", acrescentar="from .core import *"))
    add(_m("EST08", "estatico", "um método novo que ninguém referencia", "catraca: código sem referência só diminui",
           CORE, acrescentar=L("class _ClasseDeTeste:", "    def metodo_novo_que_ninguem_usa(self):", "        return 1")))
    add(_m("EST09", "estatico", "import de um módulo removido do Python 3.13 (telnetlib)", "o pacote roda no Python 3.14",
           "automationstudio/vision.py", acrescentar=L("def _nunca_chamada():", "    import telnetlib", "    return telnetlib")))
    add(_m("EST10", "estatico", "escape inválido numa string (aviso de sintaxe no Python 3.14)", "o pacote compila sem avisos",
           "automationstudio/vision.py", acrescentar="_PADRAO_COM_ESCAPE_INVALIDO = '\\d+'"))
    add(_m("EST11", "estatico", "caminho de usuário escrito no código", "nenhum caminho de usuário no código",
           "automationstudio/vision.py", acrescentar="_CAMINHO = 'C:\\\\Users\\\\Yuri\\\\x'"))
    add(_m("EST12", "estatico", "um return dentro de um bloco finally (aviso de sintaxe no Python 3.14, que o ambiente de desenvolvimento não tem)",
           "o pacote não sai de um bloco finally",
           "automationstudio/vision.py", acrescentar=L("def _finally_com_retorno():", "    try:", "        return 1", "    finally:", "        return 2")))
    add(_m("EST13", "estatico", "a parada de emergência perde o ramo em `_on_hotkey_triggered` (a tecla chega e some)",
           "o verificador de ligação (static/test_ligacao_controle.py) enxerga os ramos que existem (senão os testes dele falhariam, ou passariam, por qualquer motivo)",
           JAN, '        elif action_id == "control:emergency":\n', '        elif action_id == "control:emergencia":\n'))
    return c


# ------------------------------------------------------------------------------------------------ linha de comando
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--raiz", default=str(RAIZ_PADRAO), help="raiz do projeto (padrão: a deste arquivo)")
    ap.add_argument("--listar", action="store_true", help="lista os defeitos e sai")
    ap.add_argument("--tabela", action="store_true", help="imprime a tabela dos defeitos em Markdown e sai")
    ap.add_argument("--validar", action="store_true", help="só confere que cada defeito se aplica ao código, sem rodar testes")
    ap.add_argument("--so", default="", help="ids separados por vírgula")
    ap.add_argument("--area", default="", help="só uma área (motor, win32, pynput, atalhos, botoes, gravador, modelo, persistencia, editor, redes, estatico, ativacao, controle)")
    ap.add_argument("--paralelo", type=int, default=min(2, os.cpu_count() or 1), help="rodadas simultâneas (padrão: 2)")
    ap.add_argument("--relatorio", default="", help="arquivo do relatório (padrão: logs/mutacoes_last_run.txt)")
    ap.add_argument("--manter", action="store_true", help="não apaga as cópias (para investigar um defeito)")
    ap.add_argument("--retomar", action="store_true", help="continua de onde uma rodada interrompida parou (só se o projeto não mudou)")
    ap.add_argument("--progresso", default="", help="arquivo do progresso (padrão: logs/mutacoes_progresso.jsonl)")
    args = ap.parse_args(argv)

    raiz = pathlib.Path(args.raiz).resolve()
    todos = catalogo()
    escolhidos = [m for m in todos if (not args.so or m.id in {s.strip() for s in args.so.split(",")}) and (not args.area or m.area == args.area)]
    if args.tabela:
        print(tabela_markdown(escolhidos))
        return 0
    if args.listar:
        for m in escolhidos:
            print(f"{m.id:<8} {m.area:<13} {m.descricao}")
        print(f"\n{len(escolhidos)} defeitos")
        return 0
    problemas = validar(raiz, escolhidos)
    if problemas:
        print("O catálogo de defeitos não se aplica ao código atual:")
        for p in problemas:
            print("  -", p)
        return 2
    if args.validar:
        print(f"OK: os {len(escolhidos)} defeitos se aplicam ao código em {raiz}")
        return 0
    if not escolhidos:
        print("nenhum defeito selecionado")
        return 2

    versao = re.search(r'__version__ = "([^"]+)"', (raiz / "automationstudio" / "__init__.py").read_text(encoding="utf-8"))
    versao = versao.group(1) if versao else "?"
    inicio = time.monotonic()
    impressao = impressao_digital(raiz)
    progresso = pathlib.Path(args.progresso) if args.progresso else raiz / "logs" / "mutacoes_progresso.jsonl"
    resultados: list[Resultado] = []
    referencias: dict = {}
    if args.retomar and progresso.exists():
        try:
            guardados, referencias = ler_progresso(progresso, impressao, {m.id: m for m in todos})
        except ProgressoDeOutroEstado as exc:
            print(f"Não dá para retomar: {exc}.\nApague {progresso} (ou rode sem --retomar) para começar de novo.")
            return 2
        pedidos = {m.id for m in escolhidos}
        resultados = [r for r in guardados if r.mutante.id in pedidos]
        print(f"Retomando: {len(resultados)} defeitos já tinham resultado gravado ({progresso}).", flush=True)
    else:
        if args.retomar:
            print("Nada a retomar: não há progresso gravado. Começando do zero.", flush=True)
        iniciar_progresso(progresso, impressao, versao)
    retomados = len(resultados)
    feitos = {r.mutante.id for r in resultados}
    pendentes = [m for m in escolhidos if m.id not in feitos]

    faltam = {m.modo for m in pendentes} - set(referencias)
    if faltam:
        print("Rodada de referência (sem defeito)...", flush=True)
        for modo, dados in rodada_de_referencia(raiz, faltam).items():
            referencias[modo] = dados
            gravar_no_progresso(progresso, dados_da_referencia(modo, dados))
    if pendentes:
        print(f"Rodando {len(pendentes)} defeitos, {args.paralelo} por vez...", flush=True)
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.paralelo))
        try:
            futuros = {pool.submit(executar_um, raiz, m, referencias, args.manter): m for m in pendentes}
            for futuro in concurrent.futures.as_completed(futuros):
                r = futuro.result()
                resultados.append(r)
                gravar_no_progresso(progresso, dados_do_resultado(r))
                print(f"  [{len(resultados):>3}/{len(escolhidos)}] {r.status.upper():<10} {r.mutante.id}  {r.mutante.descricao[:70]}", flush=True)
        except KeyboardInterrupt:
            pool.shutdown(wait=False, cancel_futures=True)
            print(f"\nInterrompido. {len(resultados)} de {len(escolhidos)} resultados ficaram gravados em {progresso}.\n"
                  f"Para continuar de onde parou: py tests/testsupport/mutacoes.py --retomar")
            return 130
        finally:
            pool.shutdown(wait=True)
    texto = relatorio(resultados, referencias, time.monotonic() - inicio, versao, retomados)
    destino = pathlib.Path(args.relatorio) if args.relatorio else raiz / "logs" / "mutacoes_last_run.txt"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(texto, encoding="utf-8")
    print("\n" + texto)
    print(f"Relatório gravado em {destino}")
    return 0 if all(r.status == "morto" for r in resultados) else 1


if __name__ == "__main__":
    sys.exit(main())
