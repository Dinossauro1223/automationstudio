# Ficha do ponto T3b do teclado (25.9): `Insert`, o seletor de tipo e `Ctrl+,`

Escrita **antes** do código, como combinado na seção 6 de `md/ESPEC_TECLADO_25_9.md`. É a segunda metade do T3 (a primeira, o T3a, está na `main`: `md/ENTREGA_TECLADO_T3A_25_9.md`). Ramo: `funcoes/teclado-inserir`, a partir da `main` (788b41b). Como o T3a, é o que o usuário **vê**: o commit da interface será `Versão: 25.9 (nova)`; as peças sem janela que vêm antes, `Versão: 25.8 (em aberto)`.

## 1. O que o T3b entrega e o que não entrega

**Entrega**, com a lista de comandos em foco e a janela em primeiro plano:

- **`Insert`** abre um **seletor de tipo de uma tecla só**, escrito na barra de status (sem janela): **T** tecla, **M** clique do mouse, **E** escrever texto, **A** aplicativo, **B** barra lateral (os outros tipos: mover, rolar e esperar), **Esc** cancela.
- Escolhido o tipo, o comando novo aparece **logo abaixo da linha atual** (o mesmo lugar do botão "＋ Adicionar comando"), já marcado, e a edição abre sozinha pelas regras do T3a: tecla (apertar e apertar de novo), texto (editor na própria linha), aplicativo (a janela de escolher o programa) ou botão do mouse (← →).
- **Confirmar cria; Esc cancela e não deixa nada.** O comando só passa a existir de verdade na confirmação, como **um** passo do histórico ("Adicionar comando") que o Ctrl+Z desfaz.
- **`Ctrl+,`** abre as configurações, de qualquer lugar da janela (o mesmo que o botão ⚙ Configurações).

**Não entrega** (registrado para não se passar por pronto):

- Criar pelo teclado, sem a barra lateral, um comando de **mover o mouse, rolar ou esperar**: esses três precisam de posição, direção ou condição. O `B` abre a barra lateral de "Adicionar comando" no mesmo lugar; usá-la sem mouse depende do **Tab** (T4).
- `F1` com a lista de atalhos, Tab entre guias, dicas dos botões com a tecla, opção "Som de confirmação", entradas no catálogo `FUNCOES_DO_USUARIO` (a partir do F53) e o roteiro de aceitação sem mouse: **T4**. Botões do mouse como disparadores: **T5**. A rodada no Windows: **T6**.
- Até o T4, "o programa se usa só pelo teclado" **ainda não vale**: falta sair da lista (Tab) e operar a barra lateral.

## 2. O que o código de hoje diz (conferido na leitura)

1. **O botão "＋ Adicionar comando" decide onde o comando entra** (`CommandTableWidget._add_command`, `command_editor.py:2746-2757`): depois da **última linha selecionada**; sem seleção, depois da última seleção válida (`_selection_anchor_row`); sem isso, depois da linha atual; sem isso, no fim (índice -1). Só emite o pedido (`command_editor_requested(None, índice)`); quem cria é a janela principal.
2. **A barra lateral cria assim** (`_show_command_sidebar`, `main_window.py:696-745`): o comando novo entra na lista com `insert_command(novo, índice)`; o `start` é o **fim do comando anterior** (`commands[i-1].effective_end`; 0,0 na primeira posição ou no mapa vazio) e **nenhum seguinte é empurrado**; depois `refresh()` e `_on_map_edited()` **sem rótulo**, que no histórico vira "Alteração".
3. **O que ela grava** (`CommandDialog.result_command`, `command_editor.py:753-787`, sobre um `Command()` novo, `:155`): tecla em maiúsculas, ação "apertar e soltar", duração **0,1** (a caixa nasce com 0,1: `:166`); botão do mouse em minúsculas e duração 0,1; texto com `duração = calculate_text_duration(texto)` e `delay_suggested = delay`; aplicativo com duração 0 e **processo esperado vazio**: a caixa "Aplicativo" da espera nasce em "Nenhum aplicativo selecionado" (`:177`), `result_command` grava o valor dela (`:758`) e escolher o programa na lista do alvo **não a preenche** (nada liga uma à outra; só o "Procurar executável…" o faz, `:685`); com o processo vazio o motor espera o do **próprio programa** (`build_timeline`, `core.py:1342`: `wait_process or target`). Por isso a fábrica deixa o aplicativo novo sem processo esperado, igual ao da barra lateral com o programa escolhido na lista. Em todos: `delay` 0, `wait_timeout` 0, `wait_min_ram_mb` 0, `wait_stable_ms = core.APP_STABLE_DEFAULT_MS` e `wait_after_open = core.APP_AFTER_OPEN_DEFAULT` (**lidos na hora**, são configuráveis: `:181-182`), sem condições, sem grupo. `enabled` não é tocado: o comando novo nasce ativado.
4. **`_on_map_edited(rótulo)`** (`main_window.py:1374`) valida o mapa inteiro e, **se houver erro fatal, mostra aviso e não salva nem registra histórico**, mas o modelo em memória já mudou. Sem erro: salva, atualiza a linha do tempo e faz **um** `history.commit(mapa, rótulo)`. O T3a nunca chama com um mapa que ganhou erro; o T3b também não pode.
5. **`Command.validate()` (`core.py:448`) não olha `enabled`**: um comando desativado com texto vazio ou tecla vazia **também** é erro. O comando provisório (decisão T3b-4) tem de ser **válido desde o nascimento**.
6. **Comandos desativados (F49)** ficam na lista; **a execução os ignora** (`build_timeline`, `core.py:1291-1302`), a linha do tempo os desenha apagados (`timeline.py:252`) e a tabela escreve "(desativado)" na coluna Tipo e apaga o texto (`command_editor.py:50-51`, `:2714-2737`); a linha continua selecionável. `latest_end()` também os deixa de fora (`core.py:859`). É o que o comando provisório usa para **não poder ser executado** durante a edição.
7. **As configurações** abrem por `MainWindow._open_settings` (`main_window.py:1569`), ligada ao botão ⚙ (`self.btn_settings`, `:480`). Já existem atalhos de janela no mesmo estilo: `self.act_undo.setShortcut(QKeySequence('Ctrl+Z'))` e o Ctrl+Y (`:478-479`). Nenhum outro atalho do programa usa `Ctrl+,`.
8. **O T3a deixou prontas** (conferidas no código): a `Porta` de 21 métodos (`teclado_ligacao.py:72-101`); o tratamento dos 17 efeitos do controlador, com `Desmarcar` (confirmou) e `Cancelar` (desistiu) em `_fim_da_edicao` (`:275`); o controlador abre o conteúdo pelo tipo em `_abrir_conteudo` (`teclado_edicao.py:413`) e **não grava quando o valor é igual ao da linha** (`_aplicar_alvo`, `:597`; o texto, `:468`); o Enter duplo se arma com o Enter que abriu a edição (`_enter_duplo`, `:446`); a tabela é refeita por `_refazer_a_tabela` (`teclado_ui.py:354`) e as gravações passam por `_gravar` (`:339`), que **emite** `map_changed` (salvar e histórico).
9. **Este ambiente não tem Qt** (PyPI bloqueado, erro 403, como no T3a). O que fala com o Qt de verdade roda **só no Actions**.

## 3. Decisões do T3b (vetáveis)

| # | Decisão | Por quê |
|---|---|---|
| T3b-1 | **`Insert` age** só com a lista em foco, sem editor de célula aberto, **sem Ctrl, Alt nem Shift**, e só com a navegação (não no meio de uma edição: lá o `Insert` é uma tecla a capturar). Sem mapa aberto, não é consumida. **Não depende de seleção**: com zero, uma ou várias linhas selecionadas ele age. | O mesmo portão do T3a (TEC-08, não atrapalhar). Inserir numa lista vazia ou sem seleção é o caso mais comum de quem começa uma automação. |
| T3b-2 | **O lugar é o do botão ＋.** A regra do item 1 da seção 2 vira o método público `CommandTableWidget.indice_de_insercao()` (extraído, comportamento igual) e **o botão e o `Insert` chamam o mesmo**. | Uma regra só: se um dia mudar, muda nos dois. |
| T3b-3 | **O seletor é a barra de status**, sem janela: `Comando novo (será o #N):  T tecla  ·  M mouse (clique)  ·  E escrever texto  ·  A aplicativo  ·  B barra lateral (mover, rolar, esperar)  ·  Esc cancela`. Letras maiúsculas ou minúsculas (e com Shift). Outra tecla: a mesma frase com "Essa tecla não escolhe um tipo." na frente (separada por dois espaços), e o seletor continua aberto. `Ctrl`/`Alt` voltam para a janela (como no T3a), e **Shift, Ctrl, Alt e Caps Lock sozinhos** também, sem aviso: são o primeiro toque de uma letra maiúscula ou de um atalho. Setas, Tab, Enter e as demais teclas são **consumidas** com o aviso (se seguissem para a tabela, a linha atual mudaria com o seletor aberto). Só o Esc sozinho cancela (o Shift+Esc é outra tecla, como em todo o T3a). O `#N` é o número da coluna "#" da tabela (de 1 em diante). | Uma tecla, sem foco que mudar e sem laço aninhado; as letras são as iniciais das palavras. |
| T3b-4 | **O comando novo é provisório até a confirmação.** Ao escolher o tipo, a janela o cria **no mapa, desativado (F49) e válido** (padrões da seção 5), na posição do item T3b-2, seleciona a linha e a edição abre. **Nada é salvo nem entra no histórico até confirmar.** Confirmar: o comando é **ativado** e a janela emite `map_changed("Adicionar comando")` **uma vez**. Cancelar, descartar ou errar: o comando é **removido** e o mapa fica idêntico ao de antes (`to_dict()` igual, sem salvar, sem histórico). | Esc tem de deixar o mapa como estava, e um comando "apertar A" de verdade, esquecido na lista depois de um Esc, seria uma armadilha (executaria). Desativado, a execução o ignora mesmo que alguém aperte ▶ no meio da edição, e válido, porque outra rota que salve o mapa (`_on_map_edited` valida tudo) não pode dar erro por causa dele. |
| T3b-5 | **Sai igual ao da barra lateral.** Uma só fábrica sem Qt (`novo_comando`) monta o comando com os mesmos campos do item 3 da seção 2, e o `start` do item 2. Um teste com a barra lateral de verdade (`CommandDialog`) compara os dois campo por campo (menos o `id`), com os padrões do núcleo **trocados** para provar que são lidos na hora. | O T3a-6 vale aqui: não pode haver duas verdades sobre "o que é um comando novo de tecla". |
| T3b-6 | **O valor igual ao padrão também cria.** Se a tecla apertada é o próprio padrão do provisório (`A`), ou se se aceita o botão esquerdo, o controlador não pede gravação (regra do T2) e a confirmação cria o comando assim mesmo: quem manda é o **`Desmarcar`**, não a gravação. **O texto vazio continua recusado** (o editor abre vazio: ver seção 4) e a tecla sem nome também. | Sem isso, apertar `A` duas vezes para criar "apertar A" cancelaria sozinho. |
| T3b-7 | **Gravação recusada no meio: nada é criado.** Se uma gravação da edição devolve recusa (por exemplo "O comando mudou enquanto você editava"), o `Desmarcar` que vem depois **remove** o provisório em vez de confirmar, e a recusa aparece na barra de status. | Confirmar um comando sem o conteúdo que o dono escolheu seria pior do que não criar. |
| T3b-8 | **O Enter duplo fica desligado** para o comando novo (não houve Enter que o armasse); o Enter logo depois da letra é **a tecla Enter** na captura. O tempo se ajusta depois, como em qualquer comando. As dicas do estado trocam "grava" por "cria" e dizem **"Esc cancela e não cria nada"**. | O Enter duplo é "Enter, Enter"; aqui o primeiro toque foi uma letra. Dizer o que o Esc faz evita o medo de sobrar um comando. |
| T3b-9 | **O que descarta** é o mesmo do T3a-8 (seleção que mudou, foco que saiu, janela desativada, erro) e agora também fecha o seletor. Ao remover o provisório a janela **reaponta a seleção pelo comando, não pelo número da linha**: se o dono clicou em outro comando, é ele que continua selecionado (o número muda em um); se nada mais está selecionado, volta o comando de antes do novo. Rolagem preservada. | O descarte por clique é o caso real; perder o clique do dono seria um defeito novo. |
| T3b-10 | **`B` abre a barra lateral de adicionar** no mesmo lugar (`command_editor_requested.emit(None, indice_de_insercao())`), **sem criar provisório**. | É o botão ＋ por tecla. Mover, rolar e esperar continuam só pela barra lateral; ficam como lacuna registrada. |
| T3b-11 | **`Ctrl+,` é um atalho de janela** da ação `btn_settings` (`setShortcut(QKeySequence('Ctrl+,'))`, uma linha, o estilo do Ctrl+Z). Funciona com qualquer coisa em foco; durante uma edição pelo teclado ele passa (Ctrl/Alt voltam para a janela) e a edição cai se a lista perder o foco. | TEC-06. |
| T3b-12 | **Erro dentro da criação** (T3a-13 estendido): registra no log, descarta, **remove o provisório se ainda existir**, tira a marca, avisa "Algo deu errado na edição pelo teclado; nada foi gravado." | Uma exceção nunca pode deixar um comando desativado esquecido na lista. |
| T3b-13 | **Mensagens depois** (6 s): criado, "Comando novo criado no #N: tecla Q. Ctrl+Z desfaz."; cancelado, "Cancelado: nenhum comando foi criado."; `B`, "Barra lateral aberta para um comando novo." | TEC-09. |
| T3b-14 | **O contrato do provisório: só conteúdo.** Entre criar e confirmar só se grava a tecla, o botão, o texto ou o programa (`aplicar_alvo`, `aplicar_texto`). A espera empurra os comandos seguintes (`aplicar_espera`) e o Esc só sabe desfazer o que está no próprio provisório; por isso o controlador **não leva** um comando novo ao tempo nem à espera (o Enter duplo está desligado, T3b-8) e um teste da ligação prova que nenhuma sequência de teclas chega lá. As funções puras também recusam o que não é do provisório: `criar_provisorio` só aceita posição de 0 a `len(comandos)` (o "-1 é o fim" é de quem chama), `confirmar_provisorio` recusa um comando que já está ativado e `remover_provisorio` só remove o que ainda está desativado, **no lugar e sem compactar o tempo**. | Sem esse contrato, "o mapa fica idêntico" deixaria de ser verdade. |

## 4. Desenho

```
Insert ─► LigacaoDoTeclado ─► SeletorDeTipo (novo, sem Qt) ── letra ──► PedirNovo(tipo)
              │                                                              │
              │   Porta.criar_novo(tipo) ◄───────────────────────────────────┘
              │      └─► teclado_aplicar.criar_provisorio (mapa: insere, desativado)
              │
              └─► EdicaoPorTeclado.abrir_novo(linha) ─► Marcar · IniciarCaptura|AbrirTexto|AbrirAplicativo|MostrarValor · Dica(novo)
                         │
          Aplicar* (gravam NO provisório, sem salvar) · Desmarcar ──► Porta.confirmar_novo  (ativa + map_changed("Adicionar comando"))
                         └──────────────── Cancelar / descarte / erro ──► Porta.remover_novo (tira do mapa, reaponta a seleção)
```

Peças (nenhuma tem Qt, exceto a última):

- **`teclado_aplicar.py`** (mais cinco funções): `novo_comando(tipo, inicio, programa)` (a fábrica; não toca o mapa), `criar_provisorio(mapa, indice, tipo, programa)` (insere desativado e devolve a `Marca`; posição de 0 a `len(comandos)`, fora disso é `IndexError`), `confirmar_provisorio(mapa, marca)` (confere índice, id e tipo, valida o comando, ativa; **tudo ou nada**), `remover_provisorio(mapa, marca)` (procura pelo **id**, só remove se ainda estiver desativado e for do tipo da marca; remove no lugar e **não compacta** o tempo) e `resumo_do_comando(comando)` (a frase da barra de status; só lê). As **sete** que escrevem (as quatro `aplicar_*` do T3a e estas três do provisório) são as únicas que mexem no mapa.
- **`teclado_novo.py`** (novo): a tabela dos quatro tipos (letra, tipo, rótulo), o `SeletorDeTipo` (uma máquina de dois estados, fechado e aberto, que devolve efeitos: `Dica`, `PedirNovo(tipo)`, `PedirBarraLateral`, `FecharSeletor(por_esc)`: `por_esc` diz se foi o dono que desistiu, com a frase "Cancelado: nenhum comando foi criado.", ou o descarte, sem frase), os textos do seletor e `linha_do_novo` (a ficha que o controlador vê; no texto, `texto=""`: o editor abre vazio e o Enter vazio é recusado, mesmo com o provisório tendo um texto-padrão válido).
- **`teclado_edicao.py`** (T2): um método novo, `abrir_novo(agora, linha)` (abre o conteúdo como o Enter e liga a marca "é novo": sem Enter duplo, com as dicas da seção 5). O resto do controlador **não muda**.
- **`teclado_ligacao.py`**: a `Porta` ganha **5 métodos** (de 21 para 26): `posicao_do_novo() -> int | None` (o número da linha que o novo teria; None sem mapa), `criar_novo(tipo) -> LinhaInfo`, `confirmar_novo(rotulo) -> Resultado`, `remover_novo()`, `abrir_barra_de_novo()`. A ligação guarda se há um comando novo pendente, trata o `Insert` e as teclas do seletor, e decide no `Desmarcar` e no `Cancelar` entre confirmar e remover. O tratamento dos 17 efeitos do T2 não muda.
- **`teclado_ui.py`** (a única com Qt): implementa os cinco métodos; `_gravar` **não emite** `map_changed` quando a linha é a do provisório; `remover_novo` reaponta a seleção pelos ids (e, chamada de dentro de um aviso do Qt, **espera o laço de eventos**: seção 11, A4).
- **`command_editor.py`**: `indice_de_insercao()` extraído de `_add_command` (o botão chama o método), com a conta numa função pura, `indice_depois_da_selecao` (seção 11, A3). **`main_window.py`**: o atalho `Ctrl+,` (uma linha).

## 5. Os padrões do provisório e as dicas (texto exato)

| Tipo | Letra | Padrão válido do provisório | Edição que abre |
|---|---|---|---|
| Tecla | T | `KEY`, alvo `A`, apertar e soltar, duração 0,1 | captura com bip (T3a) |
| Mouse (clique) | M | `MOUSE_BUTTON`, alvo `left`, apertar e soltar, duração 0,1 | ← → entre os cinco botões |
| Texto | E | `TEXT`, texto `(novo texto)`, duração calculada | editor na linha, **vazio** |
| Aplicativo | A | `APP_OPEN`, o primeiro programa conhecido (o chamador passa), duração 0, processo esperado vazio | janela de escolher o programa |

- Todos: `start` = fim do comando anterior (0,0 no começo ou no mapa vazio), `delay` 0, `wait_timeout` 0, `wait_stable_ms` e `wait_after_open` dos padrões do núcleo **na hora**, sem condições, sem grupo; **`enabled=False` até a confirmação.**
- Dicas **do comando novo** (as do T3a, trocadas): tecla, "Aperte a tecla do comando novo  ·  Esc cancela e não cria nada (para gravar a própria Esc, aperte Shift+Esc)"; com proposta, "{p} é a proposta: aperte {p} de novo para criar o comando, outra tecla para trocar ou Esc para cancelar"; texto, "Digite o texto do comando novo  ·  Enter cria  ·  Esc cancela e não cria nada"; aplicativo, "Escolha o programa na janela que abriu  ·  Esc cancela e não cria nada"; botão, "← → trocam o botão  ·  Enter cria o comando  ·  Esc cancela e não cria nada".
- A dica da navegação ganha o `Insert`: "Enter edita este comando  ·  Insert cria um comando  ·  ' edita a espera antes dele  ·  F2 edita a célula  ·  Shift+Enter abre os detalhes".

## 6. Como se prova

**Aqui, sem Qt** (com porta falsa **apoiada num mapa de verdade**, relógio falso e os 3 mapas reais como acessório fixo):

- `tests/unit/test_teclado_aplicar.py` (mais): a fábrica dos quatro tipos (campo por campo, `validate()` sem erro), o `start` (meio, começo, fim, mapa vazio, mapa com comandos desativados), o provisório desativado e **fora** de `latest_end`, `confirmar` (ativa; recusa se o comando mudou; recusa se o conteúdo não valida), `remover` (devolve o mapa **idêntico**, por `to_dict()`; não remove um comando que já foi ativado; acha pelo id depois de a lista mudar), e o mesmo nos três mapas reais em cada posição possível.
- `tests/unit/test_teclado_edicao.py` (mais): `abrir_novo` nos quatro tipos (efeitos e dicas), sem Enter duplo, o mesmo `Desmarcar`/`Cancelar` do T2 e o estado no fim.
- `tests/unit/test_teclado_novo.py` (novo): o seletor (cada letra, maiúscula e minúscula, tecla errada, Esc, a frase com o número), a tabela de tipos contra o `InputType` (os quatro mais o `B`) e contra a lista de tipos da barra lateral.
- `tests/unit/test_teclado_ligacao.py` (mais): os fluxos de ponta a ponta com a porta falsa (criar tecla, botão, texto e aplicativo; confirmar com valor igual ao padrão; recusa no meio; Esc; descarte pelos caminhos do T3a e por erro; `B`; `Insert` sem seleção, com uma e com várias), a ordem dos efeitos, e uma **varredura de sequências**: depois de qualquer sequência de teclas e descartes, sem edição em curso, **o mapa não tem comando provisório sobrando** e é o de antes ou o de antes mais um comando confirmado.
- `tests/static/test_ligacao_teclado.py` (mais): a porta de 26 métodos oferecida inteira; `Ctrl+,` ligado à ação das configurações; o botão e o `Insert` usam `indice_de_insercao`; nenhuma saída da ligação esquece de remover o provisório (cada tratamento de `Cancelar` e de erro o chama).

**No Actions, com Qt de verdade**: `tests/gui/test_teclado_inserir_janela.py` (`QTest.keyClick`; `gui` e `isolado`): Insert abre o seletor na barra de status; T, a tecla e a mesma de novo criam **um** comando e um passo "Adicionar comando" que o Ctrl+Z desfaz; Esc no meio deixa o mapa idêntico e **o arquivo e o histórico intocados**; M, E e A (janela do programa); texto vazio recusado; o Enter logo depois do T é a tecla Enter; o clique do mouse em outra linha no meio da criação a descarta e **mantém selecionada a linha clicada**; Insert com a lista vazia, sem seleção e com várias linhas; `B` abre a barra lateral; `Ctrl+,` abre as configurações (e com a lista em foco durante uma edição); apertar ▶ no meio da edição não executa o provisório; os 3 mapas reais. `tests/gui/test_teclado_novo_simetria.py`: o comando de cada um dos quatro tipos **igual** ao da barra lateral, com os padrões do núcleo trocados.

**Defeitos plantados** (`tests/testsupport/mutacoes.py`): uma família nova (`TKN`) para o seletor, a fábrica, o provisório e a ligação, rodada inteira na árvore final como no T3a.

## 7. O que o T3b não prova (vai para o roteiro do T6)

A **aparência** da linha provisória (cinza, "(desativado)") com o tema e a escala do Windows; a **sensação** de criar uma sequência de comandos seguidos; o foco ao voltar de outra janela com o seletor aberto; o **`Ctrl+,`** em teclados de verdade (a vírgula principal de um ABNT2; o teclado numérico não conta).

## 8. Arquivos compartilhados que o T3b toca (e como)

- `command_editor.py`: **extrai** `indice_de_insercao()` de `_add_command` (o botão passa a chamá-lo, comportamento igual).
- `main_window.py`: **uma linha**, o atalho `Ctrl+,` do botão ⚙.
- Os arquivos do T3a (`teclado_aplicar.py`, `teclado_edicao.py`, `teclado_ligacao.py`, `teclado_ui.py`) são **meus**; a frente visual não mexe neles.

## 9. Ordem de construção (um commit por camada, cada um medido nas quatro combinações de suíte)

1. Esta ficha (`Docs:`).
2. `teclado_aplicar` (a fábrica e as operações do provisório) e seus testes, **vistos falhar antes** (`Função:`).
3. `teclado_edicao.abrir_novo` e as dicas (`Função:`).
4. `teclado_novo` (`Função:`).
5. **5a**, o lado da janela e a porta de 26 métodos: `indice_de_insercao`, os cinco métodos de `teclado_ui.py`, a `Porta` e a porta falsa, e os testes com Qt de verdade da janela; **5b**, a ligação (o `Insert`, o seletor, a decisão entre confirmar e remover) com os testes de fluxo (`Função:` os dois; ver a seção 11, A1, de por que a camada foi partida em duas).
6. Os defeitos plantados `TKN` e a rodada (`Testes:`).
7. O `Ctrl+,`, os testes de simetria e os de ponta a ponta com o Qt de verdade (`Função:`, **25.9, nova**).
8. O registro de entrega (`Docs:`), o Actions e o relato.

## 10. Riscos que esta ficha assume, e o que os cobre

| Risco | O que cobre |
|---|---|
| Sobrar um comando provisório no mapa depois de uma saída que ninguém previu | A varredura de sequências da ligação (seção 6), o teste estático de que todo `Cancelar` e todo erro chamam `remover_novo`, e o provisório **desativado**: mesmo que sobre, não executa |
| Esc ou clique em outra linha perder a seleção do dono, ou a seleção cair na linha vizinha da clicada | Os testes com Qt de verdade da seção 6 e de `test_teclado_inserir_janela.py` (a seleção é reapontada pelo comando; o clique que descarta o provisório cai na linha clicada, não na vizinha) |
| O comando criado pelo teclado diferir do da barra lateral | A simetria com a barra lateral de verdade, padrões do núcleo trocados |
| O botão ＋ mudar de comportamento ao extrair a regra | Teste com Qt de verdade: para cada estado de seleção, o índice que o botão emite é o de `indice_de_insercao()`; e os testes que já existem do botão |
| A remoção adiada (A4) deixar o provisório, desativado, no mapa por uma volta do laço de eventos | Só acontece depois de um aviso do Qt que já terminou a edição; o provisório é desativado e válido (o mesmo argumento da linha abaixo), e `remover_novo` é seguro chamado de novo |
| O provisório ser salvo por outra rota enquanto existe | Ele é válido e desativado (itens 5 e 6 da seção 2): salvar não dá erro e a execução o ignora; no pior caso ele fica na lista, apagado, como qualquer comando desativado, e o dono o remove ou o ativa |

## 11. Ajustes feitos na construção (com o motivo)

Decisões tomadas durante a construção, depois de ler o código com mais cuidado. Nenhuma muda o que o dono vê da seção 3; são o COMO.

- **A1. A camada 5 foi partida em 5a (janela) e 5b (ligação).** O teste estático `test_o_teclado_da_janela_oferece_toda_a_porta` exige que a janela ofereça todos os métodos da `Porta` no mesmo commit em que a `Porta` cresce, e a catraca de nomes sem referência não deixa a janela vir antes da ligação sem a `Porta`. Então o commit da `Porta` de 26 métodos leva junto os cinco métodos da janela e os testes dela (5a); a ligação, que os chama, vem em seguida (5b). Os dois ficam verdes nas quatro combinações. O `Ctrl+,` e o `Versão: 25.9 (nova)` continuam na camada 7: até lá o `Insert` ainda não faz nada para o dono.
- **A2. Dois começos possíveis para o comando novo.** A barra lateral começa no FIM DO COMANDO ANTERIOR quando a posição é de 0 ao tamanho da lista e no FIM DO MAPA (`latest_end()`, que não é o fim do último da lista quando um comando do meio termina depois) quando não há posição escolhida (-1) ou ela passa do tamanho. `criar_provisorio` ganhou o parâmetro `inicio` (o 0 vale como início) e a função pura `lugar_do_novo(mapa, bruto)` traduz o índice da tabela em (posição, início), do jeito da barra. Provado em `test_teclado_aplicar.py` com a regra da barra escrita no próprio teste (lida em `_show_command_sidebar` e no `save` dela) e, com a barra lateral DE VERDADE, na simetria da camada 7 (`test_teclado_novo_simetria.py`).
- **A3. A regra do botão ＋ é uma função pura.** `indice_depois_da_selecao(linhas, ancora, linha_atual)` (em `command_editor.py`) faz a conta (depois da maior linha selecionada; sem seleção, depois da âncora; sem âncora, depois da linha atual; senão -1); `CommandTableWidget.indice_de_insercao()` só lê a tabela e chama a função, e o botão e o `Insert` usam o método. `tests/unit/test_indice_de_insercao.py` copia o corpo ANTIGO do botão (25.8) e o compara com a função em todas as combinações: o comportamento do botão fica preservado por teste, e não só por inspeção.
- **A4. A remoção do provisório espera o laço de eventos quando vem de um aviso do Qt.** Lendo `CommandTableWidget._select_clicked_row` (chamada no soltar do mouse): ela limpa a seleção (o aviso que descarta a edição) e DEPOIS seleciona a linha clicada pelo NÚMERO dela. Se `remover_novo` rebaixasse a tabela dentro do aviso, as linhas de baixo subiriam um número e a seleção cairia na vizinha da clicada, o defeito que a decisão T3b-9 quer evitar. Por isso `_selecao_mudou` e `_foco_mudou` marcam que estão dentro de um aviso (`_numa_notificacao`) e, nesse caso, `remover_novo` agenda o trabalho (`QTimer.singleShot(0, ...)`); fora de um aviso (o Esc, uma recusa, um erro) ele roda na hora. O trabalho também acerta a âncora da tabela (`_selection_anchor_row`, um número de linha): a que apontava para depois do provisório desce um número, e a que apontava para ele deixa de apontar. Provado com o Qt em `test_teclado_inserir_janela.py` e, sem Qt, pelos testes estáticos de que os dois avisos marcam a notificação e de que `remover_novo` adia.
- **A5. A janela guarda o provisório assim que ele entra no mapa.** `criar_novo` atribui `_provisorio` logo depois de `criar_provisorio` e antes de refazer a tabela: se a tabela falhar, `remover_novo` ainda o encontra. `remover_novo` é idempotente (sem provisório não faz nada) e `confirmar_novo` zera o estado ANTES de avisar a janela, então um aviso do Qt que chegue no meio da confirmação não remove o comando recém-criado (e `remover_provisorio` só remove comando desativado).
