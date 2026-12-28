# Testes do Automation Studio

Infraestrutura permanente de testes (Ponto 2 da auditoria, versão 25.5; revisada na 25.6 depois da primeira rodada no Windows). Este guia diz **como rodar**, **o que cada pasta protege**, **como escrever um teste novo** e **o que a suíte não prova**.

## Em um minuto

| Quero… | Faço… | Leva |
|---|---|---|
| Saber se algo quebrou | duplo clique em `Rodar_Testes.bat` (ou `Rodar_Testes.bat completo`) | cerca de 25 s sem o PySide6; com ele, alguns minutos (a janela principal roda um processo por teste) |
| Só a lógica, sem janelas | `Rodar_Testes.bat rapido` | cerca de 20 s |
| Instalar o que falta para testar | `Rodar_Testes.bat instalar` (precisa de internet) | cerca de 1 min |
| Achar teste instável | `Rodar_Testes.bat repetir 20` | cerca de 10 min |
| Testar o Windows de verdade | `Rodar_Testes.bat windows` (digite `SIM`; **não toque no teclado nem no mouse**) | cerca de 15 s |
| Ver a cobertura | `Rodar_Testes.bat cobertura` | 1 a 3 min |
| Provar que os testes pegam defeitos | `Rodar_Testes.bat mutacoes` | cerca de 55 min |

(Os tempos foram medidos no ambiente de desenvolvimento, que não tem o PySide6 de verdade: o passo de um processo por teste, abaixo, não pôde ser medido. Na sua máquina variam.)

O resultado fica em `logs\`. **Se algo falhar, me envie `logs\tests_last_run.txt`** (no modo `windows`, `logs\tests_windows_last_run.txt`). Ele tem o nome do teste, a diferença esperada × obtida e a linha do código; cada falha é impressa **na hora**, não só no fim. **Se algum teste travar, envie também `logs\travamento_qt.txt`** (o RESUMO do fim da rodada avisa; veja "Se um teste travar").

Código de saída: `0` é tudo certo; qualquer outro valor é falha (o `.bat` mostra o número). O número é o do **primeiro passo** que não terminou limpo: `1` se algum teste falhou nele, **`86` se algum teste travou e nenhum falhou** nele, e `5` se nenhum teste rodou em lugar nenhum. O atalho devolve `2` quando o modo nem chega a rodar (modo desconhecido, falta o `coverage`, confirmação do modo `windows` recusada). A rodada nunca conta como limpa se houve travamento; o RESUMO lista tudo o que aconteceu, qualquer que seja o número.

## Os modos do `Rodar_Testes.bat`

O `.bat` só escolhe o Python (o de `python_version.txt`) e chama `tests\testsupport\rodar_testes.py`; o mesmo script roda em qualquer sistema: `py tests/testsupport/rodar_testes.py <modo>`.

| Modo | O que faz |
|---|---|
| `completo` (padrão) | A suíte inteira. Com o PySide6 de verdade instalado, os testes de interface rodam de verdade (sem janela visível: `QT_QPA_PLATFORM=offscreen`) e a rodada tem **dois passos**: os testes comuns (`-m "not isolado"`) e os da janela principal, **um por processo, com tempo limite** (`isolado`, abaixo). Sem o PySide6, usa o dublê de widgets e avisa. |
| `rapido` | Só a lógica (modelo, motor, gravador, atalhos, persistência, contratos dos backends, cenários, checagens estáticas). Os testes de interface são pulados. Não precisa do PySide6. |
| `windows` | Os testes de `tests/e2e_windows` **com entrada de verdade** (SendInput). É o único modo que liga `AS_ALLOW_REAL_INPUT`. Só no Windows e só depois de você digitar `SIM`. |
| `repetir [N]` | Roda o `completo` (com os dois passos) N vezes seguidas (padrão 10) e para na primeira falha. Serve para achar teste que passa e falha sem motivo. |
| `cobertura` | `coverage run -p` com ramos (os dois passos, inclusive cada processo isolado, gravam os seus dados), `coverage combine`, relatório por arquivo e a **catraca de cobertura** (abaixo). Precisa do `coverage`. Com argumentos extras a medição é parcial e a catraca não roda. |
| `mutacoes` | O verificador de defeitos plantados (abaixo). Usa o dublê de widgets, mesmo com o PySide6 instalado (o Qt de verdade só com `AS_MUTACOES_QT_REAL=1`). |
| `instalar` | `pip install -r requirements-dev.txt` (pytest, pytest-timeout e coverage). |
| `ajuda` | Mostra a ajuda. |

Tudo o que vem depois do modo vai para o executor de testes: `Rodar_Testes.bat completo -k atalho -x` roda só os testes com "atalho" no nome e para na primeira falha.

**Executor.** Com o pytest instalado o atalho usa `pytest` (com `--timeout=180` se o `pytest-timeout` estiver instalado, `--tb=line` e grava também `logs\tests_last_run.xml`, em formato JUnit; o detalhe de cada falha já foi impresso na hora pelo `conftest.py`). Sem o pytest ele usa o executor mínimo do projeto (`tests/testsupport/run_minimal.py`), que entende só o subconjunto portátil descrito abaixo; ele **não** isola testes um por processo (o passo isolado só roda com o pytest e o PySide6). Os dois dão o mesmo resultado, teste a teste.

**Resumo.** A rodada termina com um quadro `RESUMO DA RODADA`: uma linha por passo (OK, FALHOU, TRAVOU ou VAZIO), os testes que falharam ou travaram, o código de saída e quais arquivos enviar. O passo isolado mostra `[n/total]` e o resultado de cada teste (`OK`, `PULADO`, `FALHOU`, `TRAVOU` ou `QUEDA`) assim que ele termina; os testes que ele nem chegou a rodar aparecem como `NÃO RODOU` (próxima seção).

## Se um teste travar (o marcador `isolado`)

Na primeira rodada no Windows (18/10/2026), o 22º teste da janela principal ficou 180 s parado dentro do Qt (`QApplication.processEvents()`), o pytest-timeout encerrou o processo e a rodada acabou sem resumo. A causa **ainda não é conhecida** (`md/PONTO2_REVISAO_25_6.md`, R3). Por isso:

- **Marcador `isolado`.** Todo teste que abre a janela principal (`abrir_janela`) leva o marcador; uma verificação estática reprova a ausência. Com o PySide6 e o pytest, o `Rodar_Testes.bat` roda esses testes **um por processo**, cada um com tempo limite: um travamento ou uma queda do Qt reprova só aquele teste. Os demais rodam juntos (`-m "not isolado"`). Um `-m` que você passar é combinado com o do lançador (`(o seu) and (o do lançador)`), não substituído.
- **Três tempos**, cada um a reserva do anterior: o **vigia** do teste (60 s; mude com `AS_LIMITE_TESTE_JANELA`), o pytest-timeout do processo isolado (90 s) e o lançador, que mata o processo aos 120 s. No passo comum o limite é o do pytest-timeout (180 s).
- **O vigia** grava `logs\travamento_qt.txt` e encerra o processo com o código 86. O relatório tem: o teste e a fase; o **DIAGNÓSTICO** (`BLOQUEIO`: o Qt não entrega nenhum evento há mais de 3 s, parado numa chamada nativa; ou `LAÇO DE EVENTOS`: o Qt continua entregando eventos e algo se reativa); os 60 últimos eventos do Qt (receptor, tipo, nome) e os mais frequentes; as mensagens que o próprio Qt imprimiu; a pilha do Python de todas as threads; e o ambiente (versões e plataforma). A thread do vigia **nunca chama o Qt**. Se ela não conseguir rodar (GIL preso numa chamada nativa), um alarme **nativo** (`faulthandler`) dispara 15 s depois e grava `logs\travamento_qt_nativo.txt`; o lançador o anexa ao relatório.
- **Quando um teste trava no passo comum**, o lançador roda o passo de novo **sem ele** (até 3 vezes), para que um travamento não esconda os testes seguintes, e sai com **86** (se o que sobrou também falhar, o código é o da falha).
- **Quando 3 testes isolados travam em sequência**, o passo isolado **para**: três travamentos seguidos indicam um problema do ambiente, e esperar o tempo limite de cada um dos que faltam (cerca de 1 minuto por teste) só repetiria o mesmo relatório. O RESUMO diz quantos testes `NÃO RODOU`, e a rodada não conta como limpa (código 86, ou 1 se algum teste também falhou). Um teste que passa zera a contagem. Para rodar um dos que faltam: `Rodar_Testes.bat completo -k <parte do nome>`.
- **Estados do RESUMO**: `OK`; `PULADO`; `FALHOU` (o teste falhou: código 1); `TRAVOU` (passou do tempo, saiu com 86 ou deixou relatório); `QUEDA` (o processo morreu sem falha de teste: o Qt derrubou o Python); `NÃO RODOU` (o passo isolado parou depois de 3 travamentos seguidos).
- **Higiene.** No fim de cada teste de janela, a janela é fechada e destruída e a fila de eventos é esvaziada (`descartar_janelas`, em `testsupport/gui_helpers.py`). Todo teste que usa a fixture `gui` termina com `encerrar_teste_de_janela` (do mesmo arquivo): esvazia a fila e coleta o lixo NA HORA. Sem isso o lixo do teste esperava o coletor automático do Python, que o destruía num momento qualquer de um teste posterior, e no Windows o Qt abortava o processo nessa hora (função virtual pura no Qt6Core; o objeto exato não foi identificado; `md/ENTREGA_PAUSA_TECLAS.md`, seção 10). Nos testes, `processar_eventos(ms)` (do mesmo arquivo) substitui o `QApplication.processEvents()` solto: termina por tempo (e por um mínimo de passadas) e anota cada passada no diagnóstico. Limite conhecido: se algo se reagendar sem parar, o teste termina por tempo em vez de travar.

Para olhar um teste só: `Rodar_Testes.bat completo -k timeline_abre` (ele roda isolado). Para tirar da conta o filtro de eventos e o tratador de mensagens do Qt (o vigia continua): `set AS_DIAGNOSTICO_QT=0`. Para outra plataforma do Qt: `set QT_QPA_PLATFORM=minimal` (o padrão dos testes é `offscreen`; um valor que você definir tem prioridade).

## O que há em `tests/`

| Pasta | O que protege |
|---|---|
| `unit/` | Modelo (`core`, `conditions`, `vision`): validação, linha do tempo, operações de edição (mover, reordenar, copiar, colar, excluir, exportar, importar), máquina de estados, relógio virtual, leitor de mapas antigos, a ativação por mapa (25.8: a lógica de `ativacao.py` e o controlador de `ativacao_ui.py`, com uma janela de mentira em `testsupport/janela_falsa.py`), as regras das teclas de automação (25.9: `atalhos_reservados.py`, o catálogo de atalhos do Windows e dos navegadores, a sugestão `Ctrl+Shift+Alt+N`), o controlador de pausar e continuar pelas teclas F9 e F10 (`controle_ui.py`, com o motor de verdade e a mesma janela de mentira), e as próprias ferramentas de teste (atalho, verificador de mutações, catraca de cobertura). |
| `engine/` | Motor de execução (comandos, tempo, pausa, parada, barreiras de espera), gravador, atalhos globais, monitor de entrada, botões laterais do mouse. Tudo com relógio virtual: um mapa de 1 min roda em milissegundos. |
| `contract/` | O mesmo contrato rodado em cada backend de entrada (Mock, pynput falso, Win32 com `user32` falso): nomes de teclas e botões, soltar tudo, rolagem, texto com acento. |
| `persistence/` | Banco SQLite de mapas e configurações, histórico de desfazer, leitor tolerante do formato v1, importação de JSON antigo, vários acessos ao mesmo banco. |
| `regression/` | **Um teste por defeito já corrigido.** `test_ponto1_reproducao.py` (itens 1.01 a 1.17 da 25.3) e `test_ponto2_achados.py` (2.09 e 2.10). |
| `scenarios/` | Fluxos inteiros (mapa → linha do tempo → motor → backend) comparados com arquivos de referência em `data/golden/`. Inclui os 3 mapas reais que você enviou e a **varredura do motor** (`test_varredura_motor_mapas_reais.py`: para, pausa e retoma o motor depois de cada evento dos mapas reais; ver `AS_VARREDURA_COMPLETA`). |
| `gui/` | Editor de comandos, janela principal, a faixa de ativação por mapa e as teclas de pausar e continuar na janela. Roda com o PySide6 de verdade; sem ele, o editor e a faixa rodam no dublê de widgets e a janela principal é pulada. Os testes da janela principal são `isolado` (acima). |
| `static/` | Invariantes do código-fonte (nome inexistente, método duplicado, sinal sem `connect`, `\n` literal, módulo removido do Python, saída de `finally`, versão única, `.bat` com CRLF, instalador × `requirements.txt`, a ligação da ativação por mapa e a das teclas de controle (F9, F10...) com a janela principal...) e as **catracas** (abaixo). Cada invariante tem um controle negativo (um defeito plantado que ela TEM de acusar). |
| `e2e_windows/` | O que só o Windows de verdade responde. Rodam sempre em modo **simulado**; em modo **real** só com `Rodar_Testes.bat windows`. |
| `data/` | `legacy_maps.json.gz` (os 3 mapas reais) e `golden/` (8 resultados de referência). |
| `testsupport/` | Ferramentas: relógio virtual, fakes, helpers, dublês do Qt, diagnóstico de travamento (`diagnostico_qt.py`), verificador de mutações, atalho de execução, catraca de cobertura. Não são testes. |

## Os dois "Qt de mentira"

O ambiente onde esta infraestrutura foi construída não tem PySide6. Para validar a lógica mesmo assim existem dois dublês, ligados por `AS_TEST_QT_STUB` (nunca por padrão: uma checagem garante que o dublê só existe quando foi pedido).

| `AS_TEST_QT_STUB` | O que é | Os testes de interface |
|---|---|---|
| (vazio) | PySide6 de verdade | rodam |
| `widgets` | `testsupport/qt_double`: executa a lógica Python do **editor de comandos** sem o Qt | o editor roda; a janela principal é pulada |
| `1` | `testsupport/qt_stub`: só deixa os módulos importarem | todos pulados |

O dublê não prova nada sobre o Qt. O que só o Qt de verdade confirma está em `gui/test_qt_semantics.py` (por exemplo, que `QPoint` não é indexável e que o índice de um combo editável não acompanha o texto digitado).

## Variáveis de ambiente

| Variável | Efeito |
|---|---|
| `AS_TEST_QT_STUB` | `1` ou `widgets`: ver acima. |
| `AS_ALLOW_REAL_INPUT=1` | Libera os testes que enviam teclado e mouse de verdade. **Só o modo `windows` a define**; os demais modos a removem do ambiente. |
| `AS_ATUALIZAR_GOLDEN=1` | Regrava os arquivos de referência dos cenários (ver "Golden"). |
| `AS_ROOT=<pasta>` | Roda os testes contra OUTRA cópia do pacote (por exemplo, a versão anterior, para provar que um teste de regressão falha nela). Defina e chame `py -3.14 -m pytest` direto: o atalho a remove do ambiente. |
| `AS_FORCE_MINIMAL_RUNNER=1` | Faz o `run_minimal.py` usar o próprio executor mesmo com o pytest instalado (o verificador de mutações depende disso). |
| `AS_MUTACAO_EM_CURSO` | Definida pelo verificador de mutações nas cópias que ele testa. Não defina. |
| `AS_VARREDURA_COMPLETA=1` | `scenarios/test_varredura_motor_mapas_reais.py` visita TODOS os eventos dos mapas reais (6297 execuções do motor, 1 a 2 minutos) em vez da amostra (cerca de 2 s). Rode-a antes de mexer na parada, na pausa ou na divisão do motor. |
| `AS_LIMITE_TESTE_JANELA` | Segundos que o vigia espera num teste de janela antes de gravar `logs\travamento_qt.txt` e encerrar o processo (padrão 60; valor menor ou igual a zero é ignorado). |
| `AS_DIAGNOSTICO_QT=0` | Não instala o filtro de eventos nem o tratador de mensagens do Qt nos testes da janela principal (o vigia e as pilhas continuam). |
| `AS_MUTACOES_QT_REAL=1` | O verificador de defeitos usa o PySide6 de verdade (se instalado) em vez do dublê de widgets. Ele não isola testes um por processo: um teste de janela que travar segura o defeito até o tempo limite. |
| `PYTHONUTF8`, `PYTHONIOENCODING` | O atalho os define (`1` e `utf-8`) para os testes e os arquivos de log, independentemente da página de código do Windows. |
| `QT_QPA_PLATFORM` | O `conftest.py` define `offscreen` se você não tiver definido outra. |

## Como escrever um teste novo

**O ciclo (regra do projeto):** reproduzir → o teste falha → corrigir → o teste passa → ele fica para sempre na regressão. Para provar a primeira parte, rode o teste contra a versão antiga:

```
set AS_ROOT=C:\caminho\da\versao_antiga
py -3.14 -m pytest tests\regression\test_meu_achado.py
```

Em `tests/regression/` cada teste leva um rótulo no comentário da linha `def`: `[VERMELHO]` falha na versão anterior e passa na atual; `[VERDE]` já passava e protege o comportamento que a correção não pode quebrar.

**Onde fica:** na pasta do assunto, em `test_*.py`. O nome do arquivo e o nome de cada função de teste são únicos no projeto (uma checagem estática reclama de repetição).

**Ferramentas prontas** (`tests/conftest.py`):

| Fixture | Para quê |
|---|---|
| `fake_clock` | Relógio virtual. `sleep()` só avança o tempo. Nunca use `time.sleep` real acima de 0,5 s (uma checagem estática reprova). |
| `mock_backend`, `hook_backend` | Backend que só registra os eventos; o `hook_backend` chama um gancho depois do N-ésimo evento (para parar ou pausar o motor num ponto exato). |
| `make_engine` | `make_engine(backend=None, state=None)` devolve `(motor, backend)` já com o relógio virtual. |
| `gravar` | `gravar(filtros=None)` devolve `(gravador, monitor_falso, estado)`. |
| `legacy_maps` | Os 3 mapas reais, em texto. |
| `gui`, `gui_real`, `abrir_janela` | Isolamento da interface: registro do Windows, hooks globais, input real e diálogos bloqueados. Um diálogo inesperado reprova o teste em vez de travá-lo. `gui` liga o vigia de travamento; `abrir_janela` liga o diagnóstico de eventos do Qt e, **ao fim do teste, fecha e destrói as janelas e esvazia a fila de eventos**. |
| `ambiente_simulado`, `ambiente_real` | Ambiente dos testes e2e do Windows. |
| `tmp_path`, `monkeypatch` | Os do pytest. |

Já são automáticos em todo teste: o log de execução não escreve em disco, as constantes de execução voltam ao valor original, nenhum aplicativo de verdade é aberto, e uma exceção dentro de um slot do Qt reprova o teste.

Funções úteis em `testsupport/helpers.py`: `key`, `make_map`, `run_to_end`, `events_of`, `pressed_balance`. Em `testsupport/gui_helpers.py`: `processar_eventos(ms)` (use no lugar de `QApplication.processEvents()`), `esvaziar_fila`, `descartar_janelas`, `encerrar_teste_de_janela`, `differences`, `write_png`.

**Subconjunto portátil do pytest.** Os testes do projeto só usam o que o pytest e o executor mínimo entendem igual: fixtures **somente** em `conftest.py` (escopo de função ou de sessão, sem `request`), `tmp_path`, `monkeypatch`, `pytest.raises`, `pytest.approx`, `pytest.skip`, `pytest.importorskip`, os marcadores `skip`, `skipif`, `xfail`, `parametrize` e os declarados no `pytest.ini` (`slow`, `gui`, `windows_only`, `hardware`, `isolado`). Em `parametrize`, **sempre `ids=`**. Não use `capsys`, `pytest.param` nem fixtures dentro do arquivo de teste. Uma checagem estática reprova o que fugir disso, e o `--strict-markers` do `pytest.ini` reprova marcador não declarado.

## Golden (resultados de referência)

Os cenários em `scenarios/` congelam o que o programa produz (cada evento, tempo e alvo) em `data/golden/<nome>.json`. Se qualquer coisa mudar, o teste falha e mostra a **primeira diferença**.

Atualizar um golden é uma decisão, não um conserto: só quando a mudança de comportamento é intencional. Rode `set AS_ATUALIZAR_GOLDEN=1` e `py -3.14 tests\testsupport\run_minimal.py tests\scenarios`, **leia o diff** dos `.json` e rode de novo sem a variável. A rodada de atualização grava os arquivos mas reprova cada cenário de propósito, para que ela nunca conte como verificação.

## Testes no Windows de verdade (`Rodar_Testes.bat windows`)

Respondem à pergunta que nenhum teste sem o Windows consegue responder: o Windows aceita o que o programa envia? Cada verificação declara a premissa que confirma:

| | Premissa |
|---|---|
| P1 | `GetAsyncKeyState` enxerga o que o `SendInput` injeta (teclado e botões do mouse, inclusive os laterais). |
| P2 | `SetCursorPos` é exato; um movimento relativo vai para o lado certo (a aceleração do ponteiro pode ampliá-lo). |
| P3 | O texto digitado pelo backend chega inteiro à janela em primeiro plano (teclas reais, teclas mortas do layout e, para o que o layout não tem, o caminho Unicode). |
| P4 | Clique esquerdo, do meio e direito e a roda chegam à janela sob o cursor, com o sinal e o tamanho certos. |
| P5 | O motor inteiro (mapa → linha do tempo → backend → Windows) produz o efeito esperado na janela. |
| P6 | O monitor global do pynput enxerga a entrada enviada pelo próprio programa e o atalho global dispara. |
| P7 | A leitura da lista de processos (Toolhelp32 + psapi, via ctypes) funciona neste Python de 64 bits. |

Regras de segurança (valem para qualquer teste novo desse tipo): nada é enviado ao mouse sem confirmar que a janela de teste está em primeiro plano **e** sob o cursor; nada é enviado ao teclado sem a janela de teste em primeiro plano (exceto SHIFT e CTRL sozinhos); se o ambiente não permite (sem Tk, foco roubado), o teste é **pulado** e nada é enviado; tudo o que o teste pressiona é solto no `finally` e no encerramento do ambiente.

**Uma falha aqui é informação, não defeito do teste.** Me envie `logs\tests_windows_last_run.txt`: a premissa que falhou diz o que o programa assumia errado. As mesmas verificações rodam sempre em modo simulado (`e2e_windows/test_e2e_simulado.py`), o que impede que o código do e2e apodreça entre uma rodada real e outra.

## Defeitos plantados (verificador de mutações)

Uma suíte verde só diz que o código atual passa; não diz que os testes enxergariam um defeito. O verificador planta, **um de cada vez e numa cópia descartável do projeto**, defeitos parecidos com os que já apareceram (ou que poderiam aparecer) e roda a suíte inteira contra cada cópia.

- **morto**: algum teste que passava na cópia sem defeito passou a falhar. É o resultado esperado.
- **sobreviveu**: nenhum teste notou. O buraco está nos testes: escreva o teste que o mataria ou documente por que o defeito é inofensivo (é o caso da guarda de parada dentro de `_apply_wait_conditions`: ela repete a do laço de execução e tirar só uma das duas não muda nada observável; por isso o defeito plantado `MOT22` mira a que protege de verdade).
- **inválido**: o defeito não compila, o pacote não importa ou o trecho a trocar sumiu do código (o código mudou: atualize o defeito).

```
py tests\testsupport\mutacoes.py --validar        só confere que cada defeito ainda se aplica (rápido)
py tests\testsupport\mutacoes.py --listar         lista os defeitos
py tests\testsupport\mutacoes.py --so MOT01,GRV08 só alguns
py tests\testsupport\mutacoes.py --area motor     só uma área
py tests\testsupport\mutacoes.py --tabela         tabela em Markdown
py tests\testsupport\mutacoes.py --retomar        continua uma rodada interrompida
```

A rodada inteira (1490 defeitos) leva horas hoje, e não mais perto de uma hora: a suíte cresceu, e o último lote (o do T4b, 335 defeitos) levou cerca de 1 hora e 58 minutos, quase três por minuto, com três cópias testadas ao mesmo tempo numa máquina de dois processadores (o lote do T4a, 158 defeitos em cerca de 44 minutos, deu 3,6 por minuto, e o de 191 defeitos, antes dele, quatro por minuto; a conta de 1490 por esses ritmos, de seis a nove horas, é estimativa, não medida). Foi refeita inteira ao fim da robustez do modelo (a validação das condições de espera por imagem nunca lançar exceção, o editor de comandos abrir o comando com valor ilegível e os testes das lacunas que a cobertura de linhas apontou), com o código e os testes dela: os 407 do catálogo daquele momento (292 da base, 62 da ativação por mapa, o `EST13`, 23 da pausa, `NET93` a `NET95`, da limpeza do fim de cada teste de janela, 10 da validação do mapa: `MOD51` a `MOD56`, `MOT34`, `MOT35`, `W3222` e `EDI31`, e 16 da robustez: `MOD57` a `MOD69` e `PER17` a `PER19`) foram todos mortos, sem sobrevivente nem defeito inválido. Os 7 do editor (`EDI32` a `EDI38`), que dependem do último commit do ramo, foram rodados junto com a área inteira do editor (38 defeitos) numa cópia da árvore final: todos mortos. A rodada completa foi retomada três vezes depois de o ambiente interrompê-la (`--retomar`). Com a robustez do motor (04 a 06/11/2026) o catálogo foi de 414 para 426 (`MOT36` a `MOT47`: a espera do `run()` pela thread anterior e as trocas de estado que aceitam perder a corrida para a parada) e foram refeitos, contra a suíte inteira e o código final, os 70 de motor e pausa (`MOT01` a `MOT47`, `PAU01` a `PAU23`); a rodada inteira dos 426 ainda não foi refeita. Com o ponto T1 do teclado (07 e 08/11/2026) o catálogo foi de 426 para 478: `TEC01` a `TEC29` (área nova `teclas`: cada regra das teclas de automação e os nomes F13 a F24 e pelo código virtual), `ATV63` a `ATV84` (a ligação das regras na ativação, no controlador e na janela), `W3223` (a tabela do Win32 até F24) e três que mudaram de forma com o código novo (`W3218`, `ATV34`, `ATV35`). Esses 55 foram rodados contra a suíte inteira e o código final, e todos foram mortos, sem sobrevivente nem defeito inválido; um deles (`TEC19`, a sugestão que repete sempre a mesma) prendia um teste num laço sem fim e só era "morto" pelo tempo limite: o laço ganhou um limite e ele agora cai em menos de um minuto. Com o ponto T2 do teclado (09 e 10/11/2026) o catálogo foi de 478 para 580: `ESP01` a `ESP13` (área nova `espera`: a espera entre comandos no modelo, `gap_before`, `min_gap_before` e `set_gap_before`) e `TKE01` a `TKE89` (área nova `teclado`: a curva da seta segurada e o controlador da edição pelo teclado). Os 102 foram rodados contra a suíte inteira numa cópia da árvore (interrompida uma vez pelo ambiente e retomada com `--retomar`) e todos foram mortos, sem sobrevivente nem defeito inválido; a varredura com teclas ao acaso (`tests/unit/test_teclado_varredura.py`) entrou depois dessa rodada, só acrescenta testes, e sozinha pegou 4 de 4 defeitos feitos à mão. Com o ponto T3a do teclado (11 a 18/11/2026) o catálogo foi de 580 para 710: `TKL01` a `TKL53` (a ligação do controlador a uma porta, sem Qt), `TKA01` a `TKA36` (a gravação no mapa, com a regra dos comandos desativados), `TKT01` a `TKT19` (a tradução do evento do Qt para a tecla) e `SUS01` a `SUS22` (a suspensão dos atalhos de automação: o gerenciador e o plano). Os 130 novos foram rodados contra a suíte inteira, numa cópia da árvore, em dois lotes: os 106 de `TKL01` a `TKL53`, `TKA01` a `TKA34` e `TKT01` a `TKT19` (o ambiente interrompeu o lote duas vezes e ele foi retomado com `--retomar`) e, numa segunda cópia, que já tinha os testes escritos depois do primeiro lote, os 22 de `SUS01` a `SUS22` e os dois que cobram o F49 (`TKA35` e `TKA36`). **Todos os 130 foram mortos, sem sobrevivente nem defeito inválido.** Antes disso, uma triagem rápida deixou sobreviver sete (`TKL25`, `TKL31`, `TKL38`, `TKA27`, `SUS04`, `SUS12` e `SUS13`), e cada um apontava um buraco de teste de verdade, fechado antes da rodada oficial: uma porta que falha no meio da passagem da captura ao tempo, a marca de "já gravou" herdada de outra edição, a gravação de tecla vinda de um estado que não grava, a mensagem de recusa de um tempo ou de uma espera que não é um número finito, a graça da retomada pela metade e o atalho calado que impedia os outros da mesma apertada (no teclado e no botão do mouse). `teclado_ui.py` e a parte da tradução que fala com o Qt de verdade não têm defeito plantado: o modo LÓGICA roda com o Qt de mentira, e essa camada só roda no Actions (`tests/gui/test_teclado_janela.py`, `test_teclado_seletor.py` e `test_teclado_teclas_qt.py`). Com o ponto T3b do teclado (19 a 23/11/2026) o catálogo foi de 710 para 897: `TKE90` a `TKE109` (o controlador abre a edição de um comando novo: o Enter duplo desligado e as dicas "cria" e "Esc cancela e não cria nada"), `TKL54` a `TKL117` (a ligação do Insert: o seletor, o comando provisório, a confirmação e a remoção em cada saída), `TKA37` a `TKA78` (os padrões do comando novo, o lugar dele e as operações do provisório), `TKN01` a `TKN55` (o seletor de tipo de uma tecla) e `TKI01` a `TKI06` (a regra de posição que o botão ＋ e o Insert dividem). Os 186 novos e os cinco que mudaram de forma com o código novo (`TKL10`, `TKL17`, `TKL33`, `TKL51` e `TKL53`) foram rodados contra a suíte inteira, numa cópia da árvore final: **os 191 foram mortos, sem sobrevivente nem defeito inválido** (o ambiente interrompeu a rodada uma vez, em 132 de 191, e ela foi retomada com `--retomar`). Depois, ao corrigir o começo do comando novo sem posição escolhida (a nota A2 da ficha: o `save` da barra lateral o faz começar no fim do último da lista, e não no fim do mapa), `TKA65` e `TKA66` ganharam a forma da regra certa, o `TKA78` entrou e o `TKA63` foi trocado (com a regra certa o limite que ele mexia deixou de aparecer, porque os dois caminhos devolvem o tamanho da lista, e o defeito ficou equivalente e sobreviveu; o novo `TKA63` faz o lugar pedido dentro da lista ser ignorado). Os 48 defeitos que o código ou os testes alterados enxergam (`TKA37` a `TKA78` e `TKI01` a `TKI06`) foram rodados contra a suíte inteira, numa cópia da árvore final: **todos mortos** (47 na primeira rodada, e o `TKA63` novo na segunda). Antes disso, uma triagem rápida (só os testes da área) deixou sobreviver seis (`TKL65`, `TKL67`, `TKL76`, `TKL87`, `TKL106` e `TKL110`). Dois eram equivalentes em todo caminho que a ligação alcança (a fase em que o provisório já está no mapa e a edição dele ainda não abriu só existe por dentro de `criar_novo`, e hoje há um teste que monta essa fase à mão); os outros quatro eram buracos de teste de verdade, fechados antes da rodada oficial: o B deixava a ligação achando que havia um comando novo no ar, a remoção que também estoura fazia o erro concluir que o comando fora criado, a ligação continuava "confirmando" depois de a confirmação acabar, e a frase da recusa da confirmação perdia a mensagem do modelo sem ninguém notar (só se conferia o começo dela). A triagem dos 197 defeitos antigos do teclado, contra a árvore e os testes novos, terminou com todos mortos. `teclado_ui.py` continua sem defeito plantado, salvo as peças da emenda A8 (adiante): o resto só roda com o Qt de verdade, no Actions (`tests/gui/test_teclado_inserir_janela.py`). Depois, a emenda A9 (o editor de comandos da barra lateral abria o comando NOVO com os 1000 ms e os 0,3 s de fábrica, e não com os "Tempos globais de execução" das Configurações; o teste de simetria do teclado o achou) pôs `EDI39` a `EDI43` (o catálogo foi de 897 para 902): o comando novo nascer com os dois tempos configurados, cada um por si, e os comandos que já existem, no painel aberto ou carregados nele, não trocarem os tempos deles pelos configurados. Os 5 foram rodados contra a suíte inteira, numa cópia da árvore do commit: todos mortos. Com a camada 7 do T3b (o `Ctrl+,` e a guarda do comando novo, emenda A8: o comando novo do Insert mora, desativado, no mapa ao vivo, e o Ctrl+Z, salvar ou trocar de mapa não podem levá-lo junto) o catálogo foi de 902 para 965: `TKJ01` a `TKJ07` (o atalho `Ctrl+,` das configurações e a regra de posição que o botão ＋ e o Insert dividem), `TKJ08` a `TKJ27` (a janela principal cancela o comando novo antes de gravar, guardar no histórico ou trocar de mapa, e o Ctrl+Z e o Ctrl+Y só o cancelam), `TKL118` a `TKL137` (a ligação: `criando_novo`, `reter_combinacao` e `cancelar_o_novo`; o `TKL120`, tirar o `_criando` de `criando_novo`, não existe: é equivalente, porque `_criando` só é verdadeiro junto com `_novo`) e `TKU01` a `TKU17` (a janela do teclado: o registro das remoções adiadas e o filtro que retém as combinações). Os 63 foram rodados contra a suíte inteira, numa cópia da árvore final (a rodada foi dividida em três fatias e retomada duas vezes com `--retomar`): **todos mortos, sem sobrevivente nem defeito inválido**. Os testes com o Qt de verdade da camada (`tests/gui/test_teclado_inserir_ponta_a_ponta.py`, 43) e a simetria com a barra lateral (`tests/gui/test_teclado_novo_simetria.py`, 9; esta roda também com o dublê de widgets) não têm defeito plantado: os 43 só rodam no Actions. Com a camada 1 do T4a (as guias das Configurações pelo teclado: `teclado_foco.py`, a regra pura de ←, →, Home, End e ↓ na faixa de guias, sem Qt) o catálogo foi de 965 para 997: `TKF01` a `TKF32` (cada tecla em cada posição, o extremo que consome a tecla sem dar a volta, os modificadores que tiram a tecla da faixa, o total zero, a posição fora da faixa, a lista das cinco teclas, os resultados imutáveis e o módulo sem Qt). Os 32 foram rodados contra a suíte inteira, numa cópia da árvore do commit (menos esta documentação e a ficha do T4): **todos mortos, sem sobrevivente nem defeito inválido** (9,9 minutos, com duas cópias por vez). Com a parte com Qt do T4a (`teclado_foco_ui.py`: a parada de Tab, o foco que acompanha a guia, a ordem dos campos, o Enter nos botões, o foco ao abrir e ao fechar as barras) e a ligação dela na janela principal e nas Configurações, o catálogo foi de 997 para 1155: `TFU01` a `TFU134` (esta família roda sem o Qt de verdade: `tests/unit/test_teclado_foco_ui_regras.py` chama cada peça como função solta, com widgets de mentira, e confere o que ela pede ao Qt: a política de foco, a ordem do Tab, a rolagem, quem recebe o foco e com que razão) e `TFJ01` a `TFJ24` (a ligação em `main_window.py` e `command_editor.py`, uma linha no lugar certo, conferida por `tests/static/test_ligacao_foco.py`). O `TFU122` (a conferência explícita de que o foco na própria barra conta) pode ser equivalente no Qt de verdade, cujo `isAncestorOf` talvez já aceite o próprio widget; fica porque o widget de mentira dos testes não o aceita e a cláusula está escrita no código. Ao montá-los, a triagem só com os testes da área achou 8 defeitos que nenhum teste pegava (a cadeia de procuradores de foco com mais de três elos, o item de layout ausente no meio, a parada de fora do painel que vem na corrente logo depois dele, o ↓ que cai num primeiro campo em que o Tab não para, o foco inicial sem parada e com erro, a resposta dada antes do `hide()` contra a refeita depois e, no teste estático, a ordem da pergunta do foco e o rodapé passado às guias) e um defeito que travava um teste por culpa do widget de mentira; os buracos foram fechados antes da rodada oficial. Os 158 foram rodados contra a suíte inteira, numa cópia da árvore dos commits (menos esta documentação e a ficha do T4), em cinco fatias com `--retomar` (cerca de 44 minutos, com duas cópias por vez): **todos mortos, sem sobrevivente nem defeito inválido**. 86 morrem por um único teste (as peças isoladas que um teste direto cobre) e o resto por dois ou mais (o que mais testes pegam é a leitura da política de foco como número, o `TFU11`: 70); os 24 da ligação, mais o `TFU66` (o laço de eventos aninhado), têm o teste estático entre os que os matam. O que só o Qt de verdade mostra (a corrente de foco real, o anel de foco, a rolagem de fato) continua nos 233 testes de janela do Actions, sem defeito plantado. Com o T4b (o limite A8c do Ctrl sozinho na captura, a lista de atalhos do `F1`, os balões dos botões com a tecla e o "Som de confirmação") o catálogo foi de 1155 para 1490: `TAC01` a `TAC33` (23 defeitos, a A8c: o Ctrl, o Alt ou o AltGr sozinhos que antecedem uma combinação deixam de ficar como a tecla proposta, no controlador, na ligação e na janela), `TAT01` a `TAT114` (`atalhos_do_teclado.py`, a parte pura: a lista, as teclas de janela, a dica de cada botão, a opção do som e a regra do `F1`; roda sem Qt), `TAU01` a `TAU143` (`atalhos_ui.py`, o módulo com Qt: o filtro do `F1`, a janela da lista, a devolução do foco e os balões; roda sem o Qt de verdade, chamando cada peça como função solta e montando a classe da janela da lista com widgets de mentira que gravam o que ela pede) e `TAJ01` a `TAJ55` (a ligação nos arquivos compartilhados: `main_window.py`, `command_editor.py`, `teclado_ui.py`, `teclado_edicao.py` e `project.py`, conferida pelo teste estático `tests/static/test_ligacao_atalhos.py`, pelos testes das peças e pelo de persistência). A triagem só com os testes da área, antes da rodada oficial, achou 34 defeitos que nenhum teste pegava, e os buracos foram fechados antes dela: 2 da parte pura (a regra do `F1` devolvia o objeto recebido em vez de um booleano, o `TAT106`; só um `dict` valia como opções do som, o `TAT112`), 28 do módulo Qt (a classe da janela da lista nunca era montada pelos testes sem Qt, 23 defeitos; o código da tecla como enum e não como inteiro; o erro de uma ação que não é `RuntimeError`; três decoradores que seguram o erro sem teste) e 4 da ligação (o teste estático aceitava um `ou` no lugar do `e` na condição do Esc e a caixa do som marcada por outro objeto que não as opções visuais, e nenhum teste local provava que a opção do som volta do arquivo: descartar as chaves visuais que o padrão não conhece faria o som desligado voltar a tocar). Os 335 foram rodados contra a suíte inteira, numa cópia da árvore do commit `96e382a` (menos esta documentação, o catálogo de funções e o registro de entrega), em 14 fatias com `--retomar` (cerca de 1 hora e 58 minutos, com três cópias por vez numa máquina de dois processadores; referência sem defeito: 5422 passaram, 0 falharam): **todos mortos, sem sobrevivente nem defeito inválido**. O que só o Qt de verdade mostra (a janela da lista abrindo e fechando, o foco que volta, os balões exatos, a caixa do som nas Configurações) continua nos 26 testes de janela de `tests/gui/test_atalhos_janela.py`, sem defeito plantado. A rodada inteira dos 1490 ainda não foi refeita. Por padrão usa o dublê de widgets, também onde o PySide6 está instalado (veja `AS_MUTACOES_QT_REAL`). Cada resultado é gravado assim que sai (`logs\mutacoes_progresso.jsonl`); se o computador dormir ou você interromper, `--retomar` continua dali. O progresso só vale para o **mesmo** projeto (guarda uma impressão digital do código e dos testes): se algo mudou desde então, a retomada é recusada em vez de misturar resultados de suítes diferentes.

**Para acrescentar um defeito**, edite `catalogo()` em `tests/testsupport/mutacoes.py`: `add(_m(ID, área, "o defeito", "o que a suíte deveria garantir", "arquivo", "trecho exato", "trecho trocado"))`. O trecho tem de aparecer exatamente o número de vezes esperado (senão o defeito é recusado em vez de plantado no lugar errado). Rode `--validar` e depois `--so ID`. Todo defeito novo que sobrevive vira um teste novo.

## Catracas (o que só pode melhorar)

| Catraca | Onde | Regra |
|---|---|---|
| `import *` | `static/test_static_invariants.py` (`BASE_IMPORT_ESTRELA`) | o número não pode aumentar |
| Métodos sem referência | idem (`BASE_METODOS_SEM_REFERENCIA`) | o número não pode aumentar |
| Cobertura | `testsupport/catraca_cobertura.py` | a cobertura de cada parte do pacote não pode cair mais de 1 ponto em relação a `tests/coverage_baseline.json` |

Ao melhorar um número, baixe a constante na mesma alteração.

**Catraca de cobertura.** `Rodar_Testes.bat cobertura` mede linhas e ramos com o `coverage.py`, agrupa por parte (`core`, `conditions`, `project`, `input_system`, `vision`, `ativacao`, `controle`, `interface`) e compara com `tests/coverage_baseline.json`. **Esse arquivo não vem no pacote:** o baseline precisa ser medido na sua máquina, com o PySide6 de verdade; a primeira rodada o grava e as seguintes comparam. Uma queda reprova (código 1) e **não** regrava o baseline; para subir a catraca depois de uma melhora, ou para aceitar uma queda de propósito, rode `py tests\testsupport\catraca_cobertura.py --gravar`. Um baseline gravado com o dublê de widgets não serve de régua para o Qt de verdade (a interface cobre muito mais com ele): grave de novo se mudar de ambiente.

## Defeitos conhecidos (2 testes `xfail` estritos)

São comportamentos desejados que o código ainda **não** tem. Quando um deles for corrigido o teste passa, o pytest reclama (`strict`) e o marcador sai.

| Teste | O que falta | Quando |
|---|---|---|
| `persistence/test_project_manager.py::test_json_legado_nao_ressuscita_mapa_apagado` | A migração dos JSON antigos roda sempre que o banco está vazio: apagar o último mapa e reabrir traz de volta os arquivos antigos da pasta (achado 2.03). | Ponto 3 |
| `persistence/test_project_manager.py::test_carregar_por_nome_com_ponto_no_nome` | `load_map("Mapa v1.2")` perde o que vem depois do último ponto (achado 2.04; a interface não usa essa rota). | Ponto 3 |

*Com o Qt de verdade (GitHub Actions) aparece um terceiro `xfail` estrito, que os dublês pulam por exigir o Qt real e que esta tabela nunca listou: `unit/test_vision_comportamento.py::test_vision_elemento_pequeno_ausente_nao_deveria_contar_como_encontrado`, a lacuna F4 do roadmap (fase 7.A: a comparação de imagem é uma média, então um elemento de 4% da região que falta na tela ainda conta como encontrado). Por isso o Actions mostra 3 `xfail` onde os dublês mostram 2.*

*Dos seis testes que esta lista já teve, quatro foram corrigidos. O das teclas F9 e F10 (achado 2.11): o teste saiu daqui e virou o guarda permanente `static/test_ligacao_controle.py` (`md/ESPEC_PAUSA_TECLAS.md`). E as três lacunas de validação (botão do mouse desconhecido, "abrir aplicativo" sem alvo e `repeat_count` menor que -1), fechadas na F2 (versão 25.9): os marcadores saíram e os testes ficam em `unit/test_validation_gaps.py` como regressão, junto com os que fixam os limites de cada regra (`md/ENTREGA_VALIDACAO_25_9.md`).*

## O que a suíte não prova

- **Qt de verdade.** O ambiente de desenvolvimento não tem PySide6. Os testes de interface foram validados contra o dublê; contra o Qt de verdade só rodam na sua máquina. A rodada de 18/10/2026 confirmou no Qt de verdade as 193 verificações do editor de comandos e 20 dos 22 testes da janela principal; um dos 22 falhou por erro do próprio teste (corrigido na 25.6) e outro travou, com causa ainda desconhecida (`md/PONTO2_REVISAO_25_6.md`).
- **O diagnóstico de travamento no Qt de verdade.** O filtro de eventos, o tratador de mensagens, a limpeza das janelas e o vigia foram testados com o Qt falso e relógio falso; como o PySide6 de verdade os trata só se confirma na sua máquina (toda chamada ao Qt do diagnóstico é protegida: o pior caso é um relatório incompleto, nunca um teste derrubado por ele).
- **Windows de verdade.** `SendInput`, instância única, os `.bat` (nenhum rodou no `cmd.exe` aqui, nem o `pyw.exe -3.14` do `Iniciar.bat`) e o AltGr no ABNT2 só se confirmam em `Rodar_Testes.bat windows`, nos `.bat` e no roteiro manual do relatório do Ponto 2.
- **Python 3.14.** O ambiente de desenvolvimento tem o 3.13. O que muda no 3.14 e dá para checar sem rodá-lo está nas checagens estáticas (módulos removidos, avisos de sintaxe, `return`/`break`/`continue` dentro de `finally`).
- **Espera de aplicativo no Windows** (`WindowsProcessReadiness`): o laço de espera real não tem teste (Ponto 5).
- **Visão** (`vision.py`): captura de tela e comparação de imagens não têm teste (Ponto 6; os achados sobre a espera por imagem de hoje estão em `md/ROADMAP.md`, F1 a F9).
- **Cobertura medida pelo `coverage.py`:** os números do relatório do Ponto 2 foram medidos com uma ferramenta do próprio ambiente (indicativos). O `coverage.py` na sua máquina vai dar números um pouco diferentes; por isso o baseline é gravado lá.
- **Tempo do agendador.** O relógio virtual modela o tempo, não o agendador do sistema; por isso poucos testes (`slow`) usam relógio real.
