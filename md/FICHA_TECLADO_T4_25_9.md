# Ficha do ponto T4 do teclado (25.9): Tab, foco e o resto do "só pelo teclado"

Escrita **antes** do código, como combinado na seção 6 de `md/ESPEC_TECLADO_25_9.md`. O T4 é grande, então se divide como o T3 se dividiu:

| Parte | O que é | Ficha |
|---|---|---|
| **T4a** | **Tab e foco** (TEC-07): Tab sai da lista, os botões da barra do alto viram paradas de Tab, as guias das Configurações viram uma parada com ← →, o foco entra e sai das barras laterais, e o foco **aparece** na tela. | **esta ficha** |
| T4b | `F1` com a lista de atalhos, dicas dos botões com a tecla, a opção "Som de confirmação", a decisão do limite A8c (o Ctrl sozinho na captura) e o catálogo de funções a partir do **F53** (TEC-09). | ficha própria, antes de construir |
| T4c | O roteiro de aceitação **sem mouse** (TEC-10): a parte que o Qt de verdade prova e a que fica para o Windows (T6). | ficha própria, antes de construir |

Ramo: `funcoes/teclado-foco`, **empilhado** sobre `funcoes/teclado-inserir` (o T3b, `da63186`), porque o pull request do T3b ainda não foi integrado (a `main` segue em `788b41b`) e o T4a mexe nos mesmos arquivos compartilhados. A junção por merge commit (a que o repositório usa) não atrapalha: depois que o T3b entrar, o pull request do T4a só mostra os commits do T4a. Como o T3a e o T3b, o commit da interface será `Versão: 25.9 (nova)`; os testes, a ficha e as peças sem janela, `Versão: 25.8 (em aberto)`.

## 1. O que o T4a entrega e o que não entrega

**Entrega**, com o programa em primeiro plano:

- **Tab sai da lista de comandos** (hoje ele anda para a coluna ao lado). Dentro da edição de célula (F2 ou duplo clique) o Tab continua confirmando e indo para a coluna seguinte, como numa planilha.
- **Os 15 botões da barra do alto** (＋ Nova automação … 🖱 Mostrar mouse) **viram paradas de Tab**, da esquerda para a direita; **Espaço** e **Enter** acionam o botão com o foco. O clique do mouse **não** dá foco a eles (nada muda para quem usa o mouse).
- **Nas Configurações, a barra de guias é uma parada só**: ← → trocam de guia (Home e End vão à primeira e à última), **↓ ou Tab entram na página**, Shift+Tab volta para as guias.
- **O foco vai para onde o teclado precisa**: ao abrir as Configurações, para a guia atual; ao abrir a barra lateral de um comando, para o primeiro campo; ao fechar qualquer uma (Esc, ×, Salvar, Cancelar, Adicionar), **de volta para a lista de comandos**.
- **O foco aparece**: botão da barra e guia das Configurações com o foco desenham uma borda (hoje a folha de estilo não tem a regra `:focus` desses dois, e o foco ficaria invisível).
- **Enter também aciona** qualquer botão (`QPushButton` ou `QToolButton`) em foco **na janela principal**, inclusive os de baixo das barras laterais (Salvar, Cancelar, Adicionar), que hoje só respondem ao Espaço.

**Não entrega** (registrado para não se passar por pronto):

- `F1`, dicas com a tecla, "Som de confirmação", catálogo F53+ e a decisão do A8c: **T4b**. Roteiro de aceitação sem mouse: **T4c**. Botões do mouse como disparadores: **T5**. A rodada no Windows: **T6**.
- **F6** (pular entre a barra do alto, a lista e a barra lateral): **não entra**. Com Tab e Shift+Tab já se chega em tudo; se a rodada do Windows mostrar Tabs demais entre a lista e a barra do alto, o F6 é o remédio, e quem decide é o dono.
- A **ordem de Tab do resto da janela** (a faixa de botões acima da lista, a linha do tempo, a barra de status): o T4a só garante o que está nesta lista e que **nada prende o teclado** (a seção 5 mede isso).
- Até o T4c, "o programa se usa só pelo teclado" **ainda não vale**.

## 2. O que o código de hoje diz (conferido na leitura)

1. **A barra do alto** (`MainWindow._build_toolbar`, `main_window.py:441-520`): um `QToolBar('Principal')` com **15 ações** e 2 separadores (`:462-485`), dentro de um `QScrollArea` de 31 px de altura (`:487-500`), que vai a um contêiner com o rótulo "AS" e é instalado por `setMenuWidget` (`:520`). **Nenhuma linha define a política de foco** dos botões nem da área rolável. Três ações já nascem desligadas (Cancelar gravação, Parar, Pré-visualizar gravação); Iniciar gravação só vale se o monitor de entrada existe; Desfazer e Refazer seguem o histórico. Botão desligado não recebe Tab.
2. **A lista de comandos** (`CommandTableWidget.eventFilter`, `command_editor.py:2630-2672`): com o foco na tabela, `Key_Tab` anda **uma coluna à direita** e consome a tecla (`:2666-2671`); Shift+Tab (`Key_Backtab`) não é tratado ali. O projeto nunca chama `setTabKeyNavigation`, mas o `QTableView` liga o Tab entre células por padrão (seção 10). Na edição de célula, `ExcelLikeDelegate.eventFilter` (`:1407-1417`) confirma e navega no Tab; isso **não muda**.
3. **O controlador do teclado não trata o Tab** na navegação (`TECLAS_DO_ESTADO`); a captura da tecla o aceita como tecla a gravar, e o seletor do `Insert` o segura (teste `test_teclado_inserir_ponta_a_ponta.py:351`). Esses dois **continuam segurando o Tab**.
4. **As Configurações não são uma janela**: `_show_settings_sidebar` (`main_window.py:1607-1630`) cria `AppSettingsDialog(embedded=True)` dentro de `command_sidebar_host` e move o `QDialogButtonBox` (Salvar configurações, Cancelar) para o rodapé da barra lateral. A barra lateral **anima** a largura (`_animate_command_sidebar`, `:775-833`) e, ao fechar, apaga o painel com `deleteLater` (`:817-831`). **Ninguém define o foco ao abrir nem ao fechar**: não há `setFocus` em `command_editor.py`, e em `main_window.py` só o painel de tempos de execução (`:1642`, `:1649`) e o tutorial (`:1026-1043`) o chamam (o `teclado_ui.py` o usa só para a lista e os editores do T3). O Esc que fecha a barra está em `MainWindow.eventFilter` (`:364-377`).
5. **As guias** (`ScrollableTabWidget`, `command_editor.py:1001-1036`): **6 guias** (Aparência, Teclado e mouse virtuais, Gravação, Mapas, Controles, Execução; `:1117-1215`), cada uma um `QPushButton` marcável (`:1021`) com estilo próprio **sem regra de foco** (`:1022`: `border: 0`), numa faixa `DragScrollArea` (um `QScrollArea`). A ordem de foco dos botões das guias em relação aos campos das páginas é a ordem em que cada widget entrou na janela (a pilha de páginas é criada antes da faixa, as páginas entram em `addTab` e o botão depois), então **não é a visual**; só o Qt de verdade mostra qual é (a seção 5 a registra).
6. **A barra lateral de comando** (`_show_command_sidebar`, `main_window.py:697-749`): o `CommandDialog` entra como widget, e os botões **Cancelar** e **Adicionar/Salvar** são `QPushButton` comuns no rodapé (`:721-723`), fora de qualquer `QDialog`: o Qt só liga o Enter ao botão "padrão" de um diálogo, então **nesses botões o Enter não faz nada hoje** (o Espaço faz).
7. **A folha de estilo** (`core.py:1569-1640`) tem `QPushButton:focus { border-color: @accent@; }` (`:1597`) e a regra `:focus` dos campos (`:1620`), **mas nenhuma para `QToolBar QToolButton`** (`:1606-1616`); no botão primário (▶ Executar) a borda já é a cor do fundo, então uma regra de foco igual à do `QPushButton` **não apareceria**. O teste do tema (`tests/unit/test_tema_visual.py`) só deixa passar propriedades de uma lista fechada (`border` e `border-color` estão nela), exige que cada `@token@` exista nos temas, que as chaves fechem e que os tamanhos de sempre (paddings, barras) não mudem.
8. **O Qt de verdade só roda no Actions** (este ambiente não tem PySide6; PyPI bloqueado). Os testes de janela que já existem seguem o molde `janela.show(); raise_(); activateWindow(); processar_eventos(80)` e depois `setFocus`; com ele `hasFocus()` valeu nos dois sistemas nas 164 execuções do T3b.
9. **Hipóteses sobre o Qt que esta ficha NÃO dá como fatos** (o primeiro teste vermelho do Actions as confere): (H1) os botões que o `QToolBar` cria nascem `Qt::NoFocus`; (H2) um `QScrollArea` nasce com foco forte e viraria uma parada vazia; (H3) um `QToolButton` aciona só com o Espaço; (H4) o Enter não aciona os botões do rodapé; (H5) o Tab dentro de uma `QScrollArea` rola o widget focado para a vista; (H6) sem o ramo do Tab, a tabela entrega o foco ao widget seguinte; (H7) a ordem real de Tab nas Configurações é a de criação, não a visual. A seção 10 registra o que a leitura do código-fonte do Qt já mostrou (H1, H3 e H4 conferidas na leitura; H6 refinada; H8 e a nova regra do Tab na lista); o Actions confirma todas.

## 3. Decisões do T4a (vetáveis)

| # | Decisão | Por quê |
|---|---|---|
| T4a-1 | **Tab sai da lista**: o ramo `Key_Tab` da tabela (`:2666-2671`) é **removido** e a tabela passa a chamar `setTabKeyNavigation(False)` (o `QTableView` liga o Tab entre células por padrão: seção 10); o Qt leva o foco ao widget seguinte (Shift+Tab, ao anterior). Setas ←→ já escolhem a coluna. A edição de célula, a captura da tecla e o seletor do `Insert` não mudam. | D2 da especificação (vetável desde a proposta). |
| T4a-2 | **Os botões da barra são `Qt::TabFocus`** (nem `StrongFocus`, nem `ClickFocus`), um a um, logo depois de a barra ser montada. Botão desligado fica de fora por conta do Qt. | D9: Tab chega, o clique do mouse não rouba o foco da lista. |
| T4a-3 | **As duas áreas roláveis (barra do alto e faixa das guias) ficam `NoFocus`.** Quando o Tab chega a um botão fora da vista, a área rola até ele (H5, conferido pelo teste com a janela estreita). | Sem isso, haveria uma parada vazia a cada volta. |
| T4a-4 | **Enter aciona o botão em foco** (`QPushButton` e `QToolButton`, não caixas de marcar), **só** com Enter ou Return **sem modificador**, **sem repetição automática**, e só nos botões cuja janela é a **principal** (os diálogos de verdade seguem as regras deles). É **um** filtro de eventos do aplicativo, num objeto à parte, instalado como o filtro do Esc da janela (`main_window.py:633`). | O Enter é a tecla central do pedido do dono; hoje o rodapé das barras laterais responde só ao Espaço. **Nova, não estava na especificação.** |
| T4a-5 | **O foco aparece**: duas regras na folha de estilo, só com `@tokens@` e sem mudar tamanho: `QToolBar QToolButton:focus { border-color: @accent@; }` e, para o botão primário, `QToolBar QToolButton[primary="true"]:focus { border-color: @text@; }`; e uma regra `:focus` no estilo próprio das guias (borda `palette(highlight)` em volta, mantendo o sublinhado de "atual"). A frente visual pode redesenhar: o teste só exige que **haja diferença**. | Teclado sem foco visível não se usa. É o único pedaço de **desenho** do T4a: a divisão do trabalho (seção 4 de `md/DIVISAO_DE_TRABALHO.md`) diz que cor e tamanho são da frente visual; eu uso só tokens e peço que ela revise. |
| T4a-6 | **As guias são uma parada só** (roving): só o botão da guia atual tem foco por Tab (`StrongFocus`); os outros 5 ficam `ClickFocus` (seção 10). Na guia atual: **←** anterior, **→** seguinte (**sem dar a volta**; a tecla é consumida mesmo no extremo), **Home** primeira, **End** última, **↓** entra na página; o filtro **consome** as cinco teclas (o Qt também anda por ← e → nesses botões: seção 10). Trocar de guia **pelo teclado** leva o foco ao botão da nova guia e a faixa rola para mostrá-lo; trocar pelo mouse ou pelo código só move a parada. | D9. A regra de qual guia vem depois de qual tecla é pura (`teclado_foco.acao_da_guia`) e testável sem Qt. |
| T4a-7 | **A ordem de Tab das Configurações é refeita uma vez**, no fim de `AppSettingsDialog.__init__`, com `setTabOrder`: as 6 guias, depois os campos da página 1, da 2, … da 6, cada página na ordem visual. Assim, da guia atual o Tab vai ao **primeiro campo da página atual** e o Shift+Tab desse campo volta à guia atual (as páginas escondidas e as guias `NoFocus` são puladas pelo Qt). Depois do último campo vêm os botões do rodapé. | A ordem de criação (item 5 da seção 2) não é a visual. |
| T4a-8 | **Foco inicial e devolução.** Abrir Configurações: foco na guia atual. Abrir a barra de comando: foco no primeiro campo. Fechar qualquer uma, **se não há outra pendente**: foco na tabela de comandos, **se ela está visível e habilitada**. A chamada de abrir roda em `QTimer.singleShot(0, ...)` (a barra anima, e o `done()` não roda quando ela já está aberta); a de fechar, no `done()` do fechamento e no fechamento imediato. | O teclado precisa começar a digitar ao abrir e continuar navegando ao fechar; hoje o foco cai onde o Qt quiser. |
| T4a-9 | **Tudo o que é Qt do T4a mora em um módulo novo, `teclado_foco_ui.py`**, e as regras puras em `teclado_foco.py`. Os arquivos compartilhados recebem só chamadas de uma linha (a seção 7 lista). | O mesmo molde do T3a e do T3b: pouco conflito com a frente visual. |
| T4a-10 | **O teste com o Qt de verdade vem primeiro e é vermelho de propósito**: confere as hipóteses H1 a H7 contra o código **de hoje** antes de qualquer mudança (a especificação já pedia isso), e o Actions o roda assim, no ramo, antes da implementação. | Reproduzir, ver falhar, corrigir, ver passar: é a regra do projeto, e é o único jeito de saber o que o Qt faz aqui. |

## 4. Desenho

**`teclado_foco.py`** (sem Qt): `acao_da_guia(tecla, atual, total)` devolve `TrocarDeGuia(n)` (a guia `n` fica atual; `n` pode ser igual à atual, no extremo, e a tecla é consumida), `EntrarNaPagina()` (↓: entrar na página) ou `None` (a tecla não é da barra de guias); os dois resultados são valores imutáveis (`dataclass(frozen=True)`). As teclas chegam como `Tecla`, pelos nomes do Studio (`LEFT`, `RIGHT`, `HOME`, `END`, `DOWN`, os mesmos de `teclado_teclas.py`), e só valem **sem Ctrl, Shift nem Alt**. Com `total <= 0` devolve `None` (nem o ↓ vale: não há página para entrar); `atual` fora da faixa é tratado como o extremo mais próximo.

**`teclado_foco_ui.py`** (Qt; só roda com o Qt de verdade, como o `teclado_ui.py`):

- `preparar_barra_do_alto(janela)`: política `TabFocus` em cada botão de ação da barra e `NoFocus` na área rolável (T4a-2, T4a-3).
- `FiltroDeEnter(QObject)` e `instalar_enter_nos_botoes(janela)`: o filtro de T4a-4, instalado no aplicativo (o Qt o desfaz quando o objeto morre) e com o cuidado dos outros (nenhuma exceção sai do filtro; nenhum laço de eventos aninhado).
- `preparar_guias(guias)`: a política de uma parada só, as teclas de T4a-6 e a ordem de T4a-7; ouve `currentChanged`.
- `foco_inicial(painel)` e `devolver_o_foco(janela)`: T4a-8. O primeiro widget com foco de Tab de um painel é o primeiro da cadeia de foco **dentro** do painel (habilitado, visível, sem `focusProxy`).

**Chamadas nos arquivos compartilhados** (uma linha cada): `_build_toolbar` (depois de `setMenuWidget`), `MainWindow.__init__` (o filtro de Enter), `_show_settings_sidebar` e `_show_command_sidebar` (o foco inicial, adiado), o fechamento em `_animate_command_sidebar.done()` e em `_close_command_sidebar(immediate=True)` (a devolução), `AppSettingsDialog.__init__` (`preparar_guias`). Em `command_editor.py`, o ramo do Tab da tabela sai; `ScrollableTabWidget` ganha as duas leituras públicas de que o módulo precisa (`botoes()` e `paginas()`), a faixa `NoFocus` e a regra `:focus` do estilo das guias. Em `core.py`, as duas regras de T4a-5.

## 5. Como se prova

**Camada 1: regras puras (sem Qt, roda aqui).** `tests/unit/test_teclado_foco.py`: para cada tecla (←, →, Home, End, ↓) e para as posições primeira, do meio e última, o resultado; as teclas que **não** são da barra (letras, Tab, ↑, Enter, Esc, F1, com modificador ou sem) dão `None`; `total` 0 e 1; `atual` fora da faixa. Defeitos plantados novos (`TKF`) no catálogo `tests/testsupport/mutacoes.py`.

**Camada 2: o texto da folha de estilo e a fiação (sem Qt, roda aqui).** (a) a folha montada com os temas escuro e claro tem a regra `:focus` da barra e a do botão primário, e continua passando nas vigias do tema; (b) um teste estático confere que `main_window.py` e `command_editor.py` chamam o módulo novo nos pontos da seção 4, que o ramo do Tab da tabela **não existe mais**, e que `teclado_foco_ui.py` não usa `exec`/`exec_`. Camada 2 também fica vermelha antes da implementação.

**Camada 3: janela com o Qt de verdade (só no Actions), um processo por teste (`isolado`).** `tests/gui/test_teclado_foco_janela.py`, escrito **antes** da implementação:

- *Barra do alto*: cada botão ligado é `TabFocus`; o Tab, a partir do primeiro botão, passa **só** por botões da barra, na ordem visual, até o último; o Shift+Tab faz o caminho inverso; Espaço e Enter acionam (usa ▶ Salvar e confere a mensagem "Mapa 'X' salvo."); o clique do mouse **não** tira o foco da lista; com a janela estreita, o último botão fica **dentro da vista** da área rolável depois dos Tabs.
- *A lista*: Tab (e Shift+Tab) tira o foco da tabela e **não** muda a coluna atual; a edição de célula continua confirmando e andando no Tab; o seletor do `Insert` e a captura continuam segurando o Tab.
- *Sem armadilha de teclado*: a partir da lista, Tab repetido percorre **todos** os botões ligados da barra e volta à lista em um número limitado de passos; o mesmo para trás.
- *Configurações*: ao abrir (por `Ctrl+,` e pelo botão), o foco está na guia atual; só a guia atual é parada; → e ← (com os extremos), Home e End; a guia nova recebe o foco; ↓ e Tab levam ao **primeiro campo da página atual**; Shift+Tab desse campo volta à guia; o Tab chega a Salvar e Cancelar e o Enter em **Salvar configurações** salva e fecha, devolvendo o foco à lista; Esc fecha e devolve; trocar de guia com o mouse não rouba o foco.
- *Barra de comando* (por `Insert` e `B`, por Shift+Enter e pelo botão ＋): o foco vai ao primeiro campo; Tab chega a Cancelar e a Adicionar/Salvar; Esc e os botões fecham e devolvem o foco à lista.
- *O foco aparece*: com a janela ativa, a imagem (`grab()`) de um botão da barra **com** foco difere da **sem** foco (para o botão comum, o primário e o de perigo) e o mesmo para a guia atual das Configurações.
- *Registro da ordem real*: um teste anota a cadeia de Tab da janela (H7) na mensagem de falha se algo sair do esperado.

**Camada 4: regressão.** As duas suítes locais (executor mínimo e pytest, com os dois dublês, as quatro combinações de sempre) e o Actions nos dois sistemas; o número de testes de janela sobe de 164 e o de pulados **não** pode subir.

## 6. O que o T4a não prova (vai para o roteiro do T6)

- Como o foco **parece** em cada tema e acento (escuro, claro, os acentos do tema): o teste só prova que há diferença.
- O Tab com o teclado de verdade e um método de entrada (IME) ativo, o Alt+Tab no meio de uma edição e o AltGr.
- A sensação de "Tabs demais" entre a lista e a barra do alto (a razão de um eventual F6).
- Leitores de tela (não fazem parte do pedido).

## 7. Arquivos compartilhados que o T4a toca (e como)

- `main_window.py`: o `import` do módulo novo e **6 chamadas de uma linha** (a seção 4). Nada reformatado nem movido.
- `command_editor.py`: **−6 linhas** (o ramo do Tab da tabela), `ScrollableTabWidget` +~12 linhas (leituras, `NoFocus`, regra de foco do estilo), `AppSettingsDialog.__init__` +1 linha.
- `core.py`: **+2 linhas** na folha de estilo (T4a-5).
- Novos: `teclado_foco.py`, `teclado_foco_ui.py`, os testes das camadas 1 a 3 e os defeitos plantados `TKF`.

## 8. Ordem de construção (um commit por camada)

1. `Docs:` esta ficha (publicada antes do código, para o dono vetar).
2. `Testes:` camada 1 (regras puras, vistas falhar sem o módulo) e o módulo `teclado_foco.py` com os defeitos plantados `TKF`.
3. `Testes:` camadas 2 e 3 **vermelhas de propósito** (a folha, a fiação e a janela com o Qt de verdade). Publicar, rodar o Actions e **registrar o que falhou e as mensagens** (H1 a H7).
4. `Função:` a implementação (T4a-1 a T4a-8), medida nas quatro combinações; publicar e rodar o Actions de novo até ficar verde.
5. `Docs:` o registro de entrega (`md/ENTREGA_TECLADO_T4A_25_9.md`), com o texto do changelog.

## 9. Riscos que esta ficha assume, e o que os cobre

| Risco | O que o cobre |
|---|---|
| Uma das hipóteses H1 a H7 estar errada | O primeiro teste vermelho do Actions a confere antes de qualquer mudança (T4a-10). |
| O Enter global atrapalhar um diálogo ou um campo | O filtro só age em `QPushButton`/`QToolButton` da janela principal, sem modificador; teste com um campo de texto e com a caixa "Não perguntar novamente" (o Enter nela não pode mudar nada). |
| Devolver o foco à lista roubar o foco de quem acabou de clicar em outro campo | Só devolve se o foco estava dentro da barra que fechou ou se perdeu; teste com um campo de fora. |
| A ordem de foco refeita nas Configurações deixar um campo fora do Tab | O teste de "sem armadilha" percorre todos os campos de cada uma das 6 páginas. |
| A regra de foco da folha de estilo conflitar com o que a frente visual está desenhando | São 2 linhas com tokens; o conflito, se houver, é de texto, e o teste só exige diferença. Aviso no pull request. |
| Muitos ciclos de Actions (cada um leva cerca de 10 minutos) | A ordem da seção 8 já separa o vermelho do verde; o que o Qt mostrar vira ajuste na ficha (seção 10), como no T3b. |

## 10. Ajustes feitos na construção (com o motivo)

**Camada 1 (a regra pura das guias: `automationstudio/teclado_foco.py`, `tests/unit/test_teclado_foco.py`).**

1. **`acao_da_guia` devolve valores, não tuplas**: `TrocarDeGuia(n)` e `EntrarNaPagina()` (`dataclass(frozen=True)`, no molde dos efeitos de `teclado_novo.py`) no lugar de `("guia", n)` e `("pagina",)`. O nome diz o que a janela faz, e o teste compara com `==` sem decorar a posição de um campo. A seção 4 já está corrigida.
2. **Dois pontos que a seção 4 só dizia pela metade ficaram escritos e testados**: Ctrl, Shift e Alt tiram a tecla da faixa (Ctrl+← e companhia são de quem estiver com o foco), e sem guias (`total <= 0`) nem o ↓ vale (não há página para entrar).
3. **Os testes vieram antes e foram vistos falhar**: sem o módulo a coleta falha com `ImportError`; com um esqueleto só de assinaturas (as duas classes, as constantes e um `acao_da_guia` que levanta `NotImplementedError`), 76 dos 81 casos falham, e os 5 que passam conferem só o que o esqueleto já tinha (a tabela de casos, o tamanho do universo de teclas, a tupla das cinco teclas, a imutabilidade dos resultados e a pureza do módulo).
4. **32 defeitos plantados** (`TKF01` a `TKF32`; o catálogo foi de 965 para 997), rodados contra a suíte inteira numa cópia da árvore (menos a documentação): **32 mortos, nenhum sobrevivente, nenhum inválido** (9,9 minutos, duas cópias por vez). `teclado_foco` entrou no grupo "teclado" da catraca de cobertura.

**Fatos do Qt conferidos na leitura do código-fonte e da documentação do Qt, antes de escrever os testes de janela.** É leitura, não execução: o Actions ainda confirma cada um com o Qt de verdade, e o que o teste vermelho mostrar de diferente prevalece. Eles corrigem os itens 2 e 5 da seção 2 e as decisões T4a-1 e T4a-6.

- **A lista tem duas armadilhas de Tab, não uma (H6 refinada).** Além do ramo `Key_Tab` do projeto, o `QTableView` liga a navegação por Tab por padrão: a documentação do `QTableView` diz "Because QTableView enables tabKeyNavigation by default, you can also hit Tab and Backtab to move from cell to cell" (a base, `QAbstractItemView`, nasce com `tabKeyNavigation(false)`; quem a liga é o `QTableView`). Só tirar o ramo trocaria a armadilha do projeto pela do Qt. Por isso o Shift+Tab, que o ramo nunca tratou, deve andar hoje uma célula para trás (a conferir no Actions). **O T4a-1 passa a ter duas partes: tirar o ramo e chamar `setTabKeyNavigation(False)` na tabela.**
- **As guias das Configurações já andam com as setas, pelo Qt (H8, nova).** Cada guia é um `QPushButton` marcável e exclusivo. Num botão assim o Qt trata ←, →, ↑ e ↓ (`QAbstractButton::keyPressEvent`, que chama `moveFocus`): escolhe o vizinho **na direção da tecla, pela posição, sem dar a volta**; se o botão em foco está marcado, **clica** no vizinho (a guia muda) e passa o foco a ele; se não há vizinho, devolve a tecla (`e->ignore()`), que sobe para os widgets de cima (a área rolável da faixa pode rolá-la). Em grupo exclusivo o Qt **não** olha a política de foco do vizinho (um `NoFocus` continua candidato), e ao dar o foco a um botão do grupo tira o `TabFocus` dos outros (`fixFocusPolicy`), que é o roving que a decisão pede. Consequências para o T4a-6: (a) o filtro das guias **consome** ←, →, Home, End e ↓, senão a lógica do Qt e a nossa se somam e, nos extremos, a tecla vaza e rola a faixa; (b) numa faixa de uma linha o ↑ e o ↓ não têm vizinho, então o ↑ segue sem efeito e o ↓ só tem o nosso (entrar na página); (c) a guia atual fica `StrongFocus` e as outras 5 ficam **`ClickFocus`** (e não `NoFocus`), que é o estado que o próprio Qt deixa: o clique do mouse numa guia ainda lhe dá o foco, e as setas seguem dali. Não dá para contar com o Qt rolando a faixa quando o foco muda por código (o Tab rola, `QScrollArea::focusNextPrevChild`, mas isso não conferi na leitura), então o filtro chama `ensureWidgetVisible` na guia nova, o que não faz mal se ela já está à vista.
- **Os 15 botões da barra nascem `NoFocus` (H1, conferida na leitura).** `QToolBarLayout::createItem` cria cada um com `setAutoRaise(true)` e `setFocusPolicy(Qt::NoFocus)`. Um `QToolButton` solto nasce `Qt::TabFocus` (`QToolButtonPrivate::init`), que é o que o T4a-2 põe.
- **O Enter em botões (H3 e H4, conferidas em parte).** `QPushButton::keyPressEvent` clica no Enter e no Return só se `autoDefault()` ou botão-padrão; `autoDefault()` só é verdadeiro quando há um `QDialog` entre o botão e a janela (`dialogParent()` sobe até a primeira janela e testa cada pai). Os dois botões do rodapé estão no corpo da janela principal: o Enter não os aciona, como a seção 2 diz. Já os botões **dentro** do painel embutido (um `QDialog` com `Qt.Widget`, que não é janela) **são** auto-padrão e já clicam no Enter. O filtro do T4a-4 por isso **consome** o Enter ao acionar o botão (para não clicar duas vezes), e o teste confere os dois casos. **Não conferi na leitura** o que o `QToolButton` faz no Enter (a página veio cortada) nem o caminho exato do Tab dentro do `QAbstractItemView`: ficam para a rodada vermelha.

Fontes: a [documentação do `QTableView`](https://doc.qt.io/qt-6/qtableview.html) (seção "Navigation"); o código do [`QAbstractButton`](https://contribute.qt-project.org/doc/d3/d88/qabstractbutton_8cpp_source.html) (listagem da linha de desenvolvimento do Qt 6, que pode ser mais nova que o PySide6 do Actions); o de [`QToolBarLayout`](https://code.qt.io/cgit/qt/qtbase.git/tree/src/widgets/widgets/qtoolbarlayout.cpp?h=6.4) (6.4); o de [`QPushButton`](https://code.qt.io/cgit/qt/qtbase.git/tree/src/widgets/widgets/qpushbutton.cpp?h=5.14) (5.14); o de [`QToolButton`](https://codebrowser.dev/qt6/qtbase/src/widgets/widgets/qtoolbutton.cpp.html).
