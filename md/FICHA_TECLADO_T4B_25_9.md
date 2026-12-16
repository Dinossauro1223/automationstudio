# Ficha do T4b — a lista de atalhos (`F1`), as dicas com a tecla, o "Som de confirmação" e o limite A8c (25.9)

> Escrita em 16/12/2026, **antes** de qualquer linha de produção do T4b. Ramo `funcoes/teclado-atalhos`, empilhado sobre `funcoes/teclado-foco` (T4a,
> `219b24e`), que está sobre `funcoes/teclado-inserir` (T3b). Especificação-mãe: `md/ESPEC_TECLADO_25_9.md` (TEC-09, D6, D8). Ficha-mãe do T4:
> `md/FICHA_TECLADO_T4_25_9.md` (a lista de `F1` precisa das teclas do T4a, por isso o T4b vem depois dele). O que o dono pode vetar está no fim (seção 10).
>
> **Regra desta ficha:** o que está na seção 2 foi lido no código de `219b24e`; o que o Qt faz e eu não medi está marcado "deduzido". Nenhuma frase aqui
> promete uma função que o programa ainda não tem.

## 1. O que o T4b entrega — e o que não entrega

**Entrega**

1. **`F1` abre a lista de atalhos.** Uma janela "Atalhos do teclado" com as teclas do programa por situação (a janela, a lista de comandos, a edição pelo
   teclado, as Configurações, as teclas globais). `F1`, `Esc` ou `Enter` a fecham e o foco volta para onde estava. As teclas globais aparecem como o usuário
   as configurou.
2. **As dicas dos botões mostram a tecla** dos botões que têm uma: `↶ Desfazer (Ctrl+Z)`, `↷ Refazer (Ctrl+Y)`, `⚙ Configurações (Ctrl+,)`,
   `● Iniciar gravação (F8)`, `✕ Cancelar gravação (F11)`, `🛑 Parar tudo (F12)`. As teclas de controle acompanham a configuração. O botão `❔ Tutorial` avisa
   que o `F1` mostra os atalhos.
3. **"Som de confirmação"**: uma opção na guia Controles das Configurações, **ligada por padrão** (hoje o bip já toca sempre: quem não mexe não nota nada).
   Desligada, a proposta de tecla continua escrita na barra de status; só o som cala.
4. **A8c (limite conhecido do T3b).** O `Ctrl` (ou o `Alt`) sozinho que antecede uma combinação (`Ctrl+V`...) deixa de ficar como proposta "CTRL" na captura de
   uma tecla. Quem aperta o `Ctrl` sem combinação continua propondo CTRL, e apertá-lo de novo confirma.
5. **A dica da navegação** (a frase da barra de status com a lista em foco) passa a começar por "F1 atalhos".
6. **O catálogo de funções do usuário** (`tests/testsupport/funcoes_do_usuario.py`) ganha o teclado inteiro (T3a a T4b), de F53 em diante, e o documento
   `md/FUNCOES_DO_USUARIO.md` é regenerado.

**Não entrega** (e a barra do alto continua com os mesmos 15 botões)

- Nenhum botão novo: o `F1` não tem botão. Mexer na estrutura da barra é do T4c.
- O foco inicial na lista de comandos (C6 do registro do T4a), a ordem de Tab do resto da janela e o roteiro de aceitação sem mouse (TEC-10): T4c.
- O mouse como gatilho de automação e a identificação dos botões do mouse: T5.
- Tudo o que só o Windows de verdade prova (seção 7): T6.

**Até o T4c o programa NÃO se usa só pelo teclado.** O T4b não muda essa frase.

## 2. O que o código de hoje diz (lido em `219b24e`)

| # | Fato | Onde |
|---|---|---|
| 1 | O `F1` não é usado por nada: a única ocorrência é a lista de nomes de teclas de `core.py`. Nenhum atalho de janela o usa. | `core.py:1432` |
| 2 | A janela tem **3** atalhos de janela, todos de ações da barra: `Ctrl+Z`, `Ctrl+Y`, `Ctrl+,`. Qualquer outra tecla é do filtro do teclado, da tabela ou do Qt. | `main_window.py:480-483` |
| 3 | O `Esc` do aplicativo mora em `MainWindow.eventFilter`, instalado no aplicativo inteiro, e **cede** enquanto há edição pelo teclado (`_teclado_editando`). É o modelo do `F1`. | `main_window.py:350`, `355`, `637` |
| 4 | O filtro do aplicativo é chamado **duas vezes** por toque de tecla (uma para a janela do sistema, outra para o widget com o foco): deduzido do Qt, a medir. | — |
| 5 | Nenhuma ação da barra tem `setToolTip`: o balão é o texto da ação. O botão de gravação troca de texto em **5** lugares (`● Iniciar gravação` ↔ `✓ Finalizar gravação`). | `main_window.py:467`, `2026`, `2070`, `2097`, `2332`, `2334` |
| 6 | As teclas de controle são **globais** (valem com o programa em segundo plano), vêm de `AppSettings.get_control_hotkeys()` (padrões `F9` pausa, `F10` continua, `F12` parar tudo, `F8` gravar, `F11` cancelar gravação) e só funcionam com o gerenciador de atalhos disponível. | `project.py:203-207`, `ativacao.py:55-64`, `main_window.py:1587` |
| 7 | O bip é a **única** chamada de som do pacote: `QApplication.beep()`, sem consultar nenhuma opção. O controlador o pede (`Bip()`) quando uma tecla é proposta na captura. | `teclado_ui.py:563-564`, `teclado_edicao.py:488` |
| 8 | As opções visuais do programa vivem em `AppSettings.get_visual_settings()` (padrões + o salvo); a janela guarda a cópia em `self.visual_settings` e o painel de Configurações a **substitui** ao aplicar. | `project.py:222-232`, `main_window.py:204`, `command_editor.py:1356-1374` |
| 9 | A guia "Controles" tem as cinco teclas e a memória do desfazer. | `command_editor.py:1199-1205` |
| 10 | O controlador diz, por estado, as teclas que trata (`TECLAS_DO_ESTADO`) e a dica de cada estado; o teste de T2 prova as duas pontas. O `Insert` não é do controlador, mas a dica da navegação o cita. | `teclado_edicao.py:289-301` |
| 11 | O seletor do `Insert` tem a sua tabela de tipos e letras (`teclado_novo.TIPOS`) e a frase do seletor sai dela. | `teclado_novo.py` |
| 12 | A8c: o toque do `Ctrl` sozinho chega ao controlador (o tradutor deixa `ctrl=False` na tecla que é o próprio modificador) e vira proposta `CTRL`; as combinações com `Ctrl`/`Alt` voltam à janela e **nunca chegam ao controlador**; a proposta fica. **Três funções de teste** (duas unitárias, uma delas com as variantes Ctrl e Alt, e uma de janela) **descrevem** esse limite com o nome `test_limite_conhecido_*` e mudam de propósito quando a regra mudar. | `teclado_teclas.py:93-101`, `teclado_ligacao.py:167-190`, `tests/unit/test_teclado_ligacao.py:2742` e `:2768`, `tests/gui/test_teclado_inserir_ponta_a_ponta.py:937` |
| 13 | O catálogo de funções vai até **F52**; um botão ou ação novo na janela principal sem entrada nele reprova `test_nenhum_controle_da_janela_esta_fora_do_catalogo`. Endereço `("teste", "caminho::nome")` serve para função que só se aciona por tecla, e o teste de contrato confere que a função de teste existe. | `tests/testsupport/funcoes_do_usuario.py`, `tests/unit/test_funcoes_do_usuario_catalogo.py` |
| 14 | A dica da navegação está escrita por extenso em **um** teste (`tests/unit/test_teclado_edicao.py`) e num defeito plantado (`mutacoes.py`, linha da dica); mudar a frase muda os dois. | `teclado_edicao.py:301` |

## 3. Decisões do T4b (vetáveis; tomei as que mudam menos)

**T4b-1 — O `F1` é tratado no filtro do aplicativo, não por um atalho do Qt (`QAction`/`QShortcut`).** O `F1` é uma tecla válida para um comando (a captura de
tecla propõe qualquer tecla com nome); um atalho do Qt a tomaria **antes** de o teclado da lista vê-la e ninguém mais poderia pôr `F1` num comando. O `Esc`
já funciona assim (fato 3). *Descartado:* `QShortcut` com `ShortcutOverride` aceito durante a captura — mais peças para o mesmo efeito.

**T4b-2 — Quando o `F1` abre a lista:** só se (a) a tecla é `F1` **sem modificador**, (b) não é repetição de tecla segurada, (c) o evento é de um widget da **janela
principal** (não de um diálogo, da janelinha do teclado/mouse virtual nem de outra janela) e (d) **não há edição pelo teclado em curso** (na captura o `F1` é a
tecla proposta; no texto, no tempo, na espera e no seletor do `Insert` é do estado). Com a lista aberta, `F1` de novo a fecha (isso é da própria janela da lista).
Num campo de texto qualquer (barra lateral, editor de célula) o `F1` abre a lista, como em qualquer programa; o que o Qt faz com um editor de célula aberto
quando a janela perde a ativação é **medido** por teste de janela (não assumido) e o resultado vai ao registro de entrega.

**T4b-3 — A janela da lista:** `QDialog` "Atalhos do teclado", filha da janela principal, aberta com `open()` (**sem laço de eventos aninhado**, como o T4a),
com um leitor de texto rolável (`↑` `↓` `PgUp` `PgDn` `Home` `End`) e o botão "Fechar". `Esc`, `F1` e `Enter` fecham. No fechamento o foco volta ao widget que
o tinha ao abrir (explicitamente, sem depender da reativação da janela). Só uma aberta por vez; abrir de novo reconstrói com as teclas de hoje.

**T4b-4 — O conteúdo é de um módulo puro** (`atalhos_do_teclado.py`, sem Qt): seções e linhas. As teclas que o controlador trata vêm de `TECLAS_DO_ESTADO` e
`ROTULOS` (uma tecla nova no controlador sem linha na lista reprova um teste); as letras do `Insert` vêm de `teclado_novo.TIPOS`; as teclas de janela
(`Ctrl+Z`, `Ctrl+Y`, `Ctrl+,`) são conferidas contra os `setShortcut` de `main_window.py` por um teste estático; as teclas globais são as da configuração. Cada
linha escrita à mão tem um **teste que a aperta** (tabela de provas, seção 6): uma linha sem prova reprova.

**T4b-5 — Dicas com a tecla:** formato `<texto da ação> (<tecla>)`, **só** nos botões que têm tecla (o resto continua com o balão de hoje). A tecla de `Desfazer`,
`Refazer` e `Configurações` é a da própria ação (`QAction.shortcut()`, em texto portátil); a de gravação, cancelar gravação e parar tudo é a da configuração, **só
com o gerenciador de atalhos disponível** (sem ele a tecla global não existe e o balão não pode prometê-la). A dica se refaz (a) na montagem da barra, (b) em cada
`_register_all_hotkeys` (que roda a cada mudança de atalhos) e (c) quando o texto da ação de gravação muda (sinal `changed`), com a guarda "só troca se mudou"
(trocar a dica dispara `changed` outra vez). *Descartado:* refazer a dica na hora do balão (filtro do evento `ToolTip`): mais difícil de provar.

**T4b-6 — O balão do `❔ Tutorial`:** `❔ Tutorial  (F1 mostra os atalhos do teclado)`. Acrescento por ser o único lugar visível do `F1` para quem usa o mouse. Se o dono
preferir, sai sem mexer em mais nada.

**T4b-7 — "Som de confirmação":** a chave `confirm_sound` das opções visuais, **padrão ligado**, na guia Controles (uma caixa de seleção "Som de confirmação ao editar pelo
teclado", com balão explicando). O `bip()` lê a opção **na hora de tocar** (vale sem reiniciar, porque o painel substitui `visual_settings` ao aplicar). Um valor
que não seja verdadeiro/falso (arquivo de configuração editado à mão) conta como ligado. A proposta de tecla escrita na barra de status **não depende do som**.

**T4b-8 — A8c: retirar a proposta, não adiar o bip.** Quando uma tecla com `Ctrl` e/ou `Alt` chega à tabela (retida ou não) e a proposta pendente da captura é só
`CTRL`, `ALT` ou `ALTGR`, a proposta é **retirada**: a dica volta a "Aperte a nova tecla…", o valor some, a captura segue (o bip do toque do modificador já tocou:
só a proposta sai, o som não se desfaz). Uma segunda combinação em seguida
começa por outro toque do `Ctrl`, que **propõe** de novo (não confirma) e é retirado de novo: nenhuma sequência de combinações confirma um `CTRL` sem querer.
Fica de fora, de propósito: `Shift` (a letra com `Shift` é a tecla que se quer propor), e as combinações cuja letra o **Qt toma antes do filtro** (`Ctrl+Z`, `Ctrl+Y` e
`Ctrl+,` com a ação habilitada), porque elas já terminam a captura: desfazer leva a edição junto (T3a, provado em teste de janela) e abrir as Configurações tira o foco
da lista, o que a descarta (deduzido do T4a-8; o teste de janela da A8c mede os dois). *Descartado:* propor o
modificador só ao **soltá-lo** sem outra tecla no meio — exige acompanhar o soltar e muda o tempo do bip que o T2 já provou.

**T4b-9 — A dica da navegação** vira `F1 atalhos  ·  Enter edita este comando  ·  Insert cria um comando  ·  ' edita a espera antes dele  ·  F2 edita a célula  ·  Shift+Enter abre os detalhes`.
O `F1` entra **primeiro**: a barra de status corta o fim das frases compridas e é o que o usuário precisa achar. Como o `Insert`, o `F1` não é do controlador (não entra
em `TECLAS_DO_ESTADO`); só a frase o cita.

**T4b-10 — Catálogo F53 em diante**, grupo novo "Teclado" no fim: uma função por coisa que o usuário faz pelo teclado (seção 5). Nenhum controle novo na janela, então
`test_nenhum_controle_da_janela_esta_fora_do_catalogo` não muda.

## 4. O conteúdo da lista de `F1` (34 linhas, 5 seções)

A coluna "Prova" diz de onde sai a garantia de que a tecla faz o que a linha diz; as marcadas "a achar" são o primeiro trabalho do T4b-2 (se não houver teste que
aperte a tecla, escrevo um ou **tiro a linha**).

| Seção / linha | Teclas | O que faz | Fonte do texto | Prova |
|---|---|---|---|---|
| **Em qualquer lugar da janela** | | | | |
| `janela.f1` | `F1` | mostra esta lista (de novo, `Esc` ou `Enter` a fecha) | à mão | nova (T4b) |
| `janela.config` | `Ctrl+,` | abre as Configurações | `setShortcut` (teste estático) | a achar |
| `janela.desfazer` / `janela.refazer` | `Ctrl+Z` / `Ctrl+Y` | desfaz / refaz a última alteração | `setShortcut` (teste estático) | a achar |
| `janela.esc` | `Esc` | fecha a barra lateral aberta ou volta uma tela; numa edição pelo teclado, cancela a edição | à mão | a achar |
| `janela.tab` | `Tab` e `Shift+Tab` | vão ao controle seguinte e ao anterior (o foco aparece como uma borda) | à mão | T4a |
| `janela.botao` | `Espaço` ou `Enter` | acionam o botão que tem o foco | à mão | T4a |
| **Lista de comandos (com o foco nela)** | | | | |
| `lista.setas` | `↑` `↓` `←` `→` | mudam de linha e de coluna | à mão (Qt) | a achar |
| `lista.enter` | `Enter` | edita o conteúdo do comando (tecla, texto, programa ou botão do mouse) | `TECLAS_DO_ESTADO` | T3a |
| `lista.shift_enter` | `Shift+Enter` | abre os detalhes do comando na barra lateral | `TECLAS_DO_ESTADO` | T3a |
| `lista.f2` | `F2` | edita a célula atual | `TECLAS_DO_ESTADO` | T3a |
| `lista.apostrofo` | `'` | edita a espera antes do comando (com uma linha só selecionada) | `TECLAS_DO_ESTADO` | T3a |
| `lista.insert` | `Insert` | cria um comando novo; depois `T` tecla, `M` botão do mouse, `E` texto, `A` aplicativo, `B` barra lateral; `Esc` cancela | `teclado_novo.TIPOS` | T3b |
| `lista.delete` | `Delete` | exclui os comandos selecionados | à mão | a achar |
| `lista.ctrl_a` / `ctrl_c` / `ctrl_x` / `ctrl_v` | `Ctrl+A` `Ctrl+C` `Ctrl+X` `Ctrl+V` | seleciona tudo, copia, recorta, cola | à mão | a achar |
| `lista.tab` | `Tab` | sai da lista para os botões da barra do alto | à mão | T4a |
| **Editando pelo teclado** | | | | |
| `edicao.tecla` | qualquer tecla | vira a proposta (com som, se ligado); a mesma de novo confirma; `Esc` cancela; `Shift+Esc` grava o próprio `Esc` | `dica_do_estado` | T3a |
| `edicao.texto` | `Enter` / `Esc` | confirma / cancela o texto | `TECLAS_DO_ESTADO` | T3a |
| `edicao.botao` | `←` `→` `Enter` `Esc` | trocam o botão do mouse / confirmam / cancelam | `TECLAS_DO_ESTADO` | T3a |
| `edicao.tempo` | `←` `→` `Enter` `Esc` `'` | mudam o tempo apertado (segurar acelera) / aceitam / descartam / passam à espera | `TECLAS_DO_ESTADO` | T3a |
| `edicao.espera` | `←` `→` `Enter` `Esc` | mudam a espera antes do comando (segurar acelera) / aceitam / descartam | `TECLAS_DO_ESTADO` | T3a |
| `edicao.enter_duplo` | `Enter`, `Enter` (até 0,4 s) | abre o tempo apertado | `dica_do_estado` | T3a |
| **Configurações** | | | | |
| `config.guias` | `←` `→` `Home` `End` | trocam de guia | `teclado_foco.TECLAS_DA_FAIXA` | T4a |
| `config.entrar` | `↓` | entra na página da guia | `teclado_foco.TECLA_ENTRAR` | T4a |
| `config.tab` | `Tab` e `Shift+Tab` | percorrem guias, campos e botões do rodapé na ordem que se vê | à mão | T4a |
| **Teclas globais** (valem com o programa em segundo plano; mudam em Configurações → Controles) | | | | |
| `globais.gravar` / `cancelar` | tecla configurada (padrão `F8` / `F11`) | inicia ou finaliza / cancela a gravação | configuração | a achar |
| `globais.pausar` / `continuar` | tecla configurada (padrão `F9` / `F10`) | pausa / continua a automação | configuração | `test_controle_janela` |
| `globais.parar` | tecla configurada (padrão `F12`) | para tudo agora | configuração | `test_ativacao_janela` |
| `globais.automacao` | a tecla de cada automação | inicia (e para) aquela automação | à mão | `test_ativacao_janela` |

*A coluna "Prova" é o plano; os endereços exatos entram no teste de contrato (`tests/unit/test_atalhos_provas.py`) e são conferidos lá: arquivo e função têm que existir.*

## 5. As funções do catálogo (F53 em diante)

Grupo novo "Teclado", endereço `("teste", ...)` (funções que só se aciona por tecla) — a lista final sai do que as provas da seção 4 mostrarem:

| ID | Função | Versão em que nasceu |
|---|---|---|
| F53 | Escolher um comando da lista pelo teclado e editá-lo (`Enter`: tecla, texto, programa, botão do mouse) | T3a |
| F54 | Editar pelo teclado o tempo apertado e a espera antes do comando | T3a |
| F55 | Abrir os detalhes do comando (`Shift+Enter`) e editar a célula (`F2`) pelo teclado | T3a |
| F56 | Criar um comando novo pelo teclado (`Insert` e a letra do tipo) | T3b |
| F57 | Abrir as Configurações pelo teclado (`Ctrl+,`) | T3b |
| F58 | Percorrer a barra do alto com `Tab` e acionar o botão com `Espaço` ou `Enter` | T4a |
| F59 | Trocar de guia das Configurações com as setas e entrar na página com `↓` | T4a |
| F60 | Ver a lista de atalhos do teclado (`F1`) | T4b |
| F61 | Ligar e desligar o som de confirmação da edição pelo teclado | T4b |

*(F62 e seguintes ficam livres para o T4c e o T5.)*

## 6. Como se prova

Três camadas, como no T4a; **nenhum teste de produção é escrito antes de eu o ver falhar** (para o código novo, falhar por não existir; para a A8c, falhar com a regra
nova contra o código velho).

| Camada | O que cobre | Arquivo | Roda com |
|---|---|---|---|
| 1. Regras puras | a lista (seções, linhas, texto, HTML escapado, fontes únicas), `dica_do_botao`, `f1_abre_a_lista`, `som_ligado`; a A8c no controlador e na ligação | `tests/unit/test_atalhos_do_teclado.py`, `tests/unit/test_teclado_edicao.py` (+), `tests/unit/test_teclado_ligacao.py` (+; as 2 funções unitárias `test_limite_conhecido_*` viram testes da regra nova; a de janela, em `test_teclado_inserir_ponta_a_ponta.py`, também) | tudo (Qt ausente, dublês, Qt real) |
| 1b. Contrato das provas | cada linha da lista tem uma prova que existe; as teclas de janela batem com o código | `tests/unit/test_atalhos_provas.py`, `tests/static/test_ligacao_atalhos.py` | tudo |
| 2. Fiação e regras do módulo Qt | o filtro de `F1`, as dicas, a caixa do som, a leitura da opção; "nada de `exec`" e "nenhuma exceção escapa" | `tests/unit/test_atalhos_ui_regras.py`, `tests/static/test_ligacao_atalhos.py` | dublês e Qt real |
| 3. Qt de verdade | `F1` abre, fecha, devolve o foco; cede na captura e na edição; os balões **exatos** (inclui a prova de que o Qt não acrescenta a tecla sozinho); a opção do som; a A8c com o `QtTest` | `tests/gui/test_atalhos_janela.py` | só o Actions (e a máquina do dono) |

**Defeitos plantados** (o verificador `tests/testsupport/mutacoes.py`, catálogo hoje com 1155): um conjunto novo por módulo — `TAT` (módulo puro), `TAU` (módulo Qt),
`TAJ` (as linhas novas nos arquivos compartilhados) e `TAC` (a A8c). **Meta: todos mortos pela suíte inteira**; os que sobreviverem entram no registro, um a um, com o motivo.

**Regressão:** as duas suítes locais nas 4 combinações (dublê permissivo e dublê de widgets × pytest e executor mínimo) numa árvore congelada, como no T4a, e o
Actions com o Qt de verdade em Linux e Windows (informativo), antes de publicar.

## 7. O que o T4b não prova (vai para a rodada do Windows, T6)

O som do bip de verdade (e se o "Som de confirmação" desligado cala); o `F1` no teclado físico e no layout do dono; a aparência da janela da lista nos dois temas e
na escala de tela dele; o balão aparecendo depois do tempo de espera do Windows; o `Ctrl+V` de verdade na captura (a A8c com a tecla que o sistema entrega); e o
foco voltando depois de a janela da lista fechar com outra janela por cima. Cada item vai como linha de conferência no registro de entrega.

## 8. Ordem de construção (um ponto por vez; cada passo commitado e publicado)

1. Esta ficha (`Docs:`).
2. **A8c**, pelo ciclo completo: a regra nova escrita nos testes (as 3 funções `test_limite_conhecido_*` reescritas + as novas), vista **falhar**, implementada no
   controlador e na ligação, vista passar; a chamada na janela e o teste de janela do `QtTest`; defeitos `TAC`.
3. **O módulo puro** `atalhos_do_teclado.py`: testes vistos falhar, implementação, defeitos `TAT`, tabela de provas.
4. **O módulo Qt** `atalhos_ui.py` e a fiação (`main_window.py`, `command_editor.py`, `project.py`, `teclado_ui.py`): testes de fiação e de janela escritos primeiro (e
   rodados no Actions, **vermelhos**, como no T4a), depois a implementação; defeitos `TAU`/`TAJ`.
5. O catálogo F53 em diante e o documento regenerado.
6. Regressão completa nas 4 combinações, Actions verde, registro de entrega (`md/ENTREGA_TECLADO_T4B_25_9.md`), relato.

Os commits de teste/documento/preparação levam `Versão: 25.8 (em aberto)`; os que mudam o que o usuário vê levam `Versão: 25.9 (nova)`. `APP_VERSION` fica em "25.6".

## 9. Riscos e como cada um é medido

| Risco | Medida |
|---|---|
| O Qt acrescentar a tecla ao balão sozinho e a dica sair `(Ctrl+Z) (Ctrl+Z)` | o teste de janela compara o balão do botão **inteiro** com o texto esperado. Se falhar, a dica se simplifica e o resultado vai ao registro. |
| `F1` com um editor de célula aberto confirmar ou perder o que se digitava | teste de janela (digitar, `F1`, fechar, ler o editor). Se o Qt confirmar o texto, é o que `Tab`/`Enter` já fazem; se perder, o `F1` passa a ceder também ali. |
| O filtro do aplicativo ser chamado duas vezes e a lista abrir duas | o filtro só trata o evento do **widget** da janela (não o da janela do sistema) e a abertura é idempotente (já aberta: não abre outra). Teste de janela conta as janelas. |
| A caixa nova mudar a ordem de Tab da guia Controles | ela entra no fim da guia; os testes do T4a comparam a ordem de Tab com a ordem do layout, então a ordem segue a que se vê. |
| A8c mudar o que o T2 e o T3 provaram | só o que o limite descrevia muda (as 3 funções de teste `test_limite_conhecido_*`, reescritas de propósito); todos os outros testes seguem como estão, e a suíte inteira roda nas 4 combinações antes de publicar. |
| A frase da dica da navegação ficar comprida demais | o rótulo da barra de status ignora o tamanho do texto e o balão mostra a frase inteira (T3a); o `F1` vai primeiro. |

## 10. O que o dono pode vetar

- **T4b-1:** `F1` pelo filtro do aplicativo (e, por consequência, `F1` continua uma tecla que se pode pôr num comando).
- **T4b-5/6:** as dicas com a tecla, inclusive a frase do `❔ Tutorial` sobre o `F1`.
- **T4b-7:** o "Som de confirmação" ligado por padrão.
- **T4b-8 (A8c):** retirar a proposta do `Ctrl`/`Alt` sozinho quando uma combinação chega — a decisão que o T3b deixou para o dono.
- **T4b-9:** o `F1` primeiro na frase da dica da navegação.
