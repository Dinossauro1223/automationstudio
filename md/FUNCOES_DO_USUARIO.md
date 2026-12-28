# Funções do usuário

Gerado de `tests/testsupport/funcoes_do_usuario.py`; não edite aqui. Para regenerar: `python tests/testsupport/funcoes_do_usuario.py > md/FUNCOES_DO_USUARIO.md`.

Este é o catálogo do que o programa faz. O **ID não muda** (nem quando o botão muda de lugar ou de nome) e é o mesmo no app Android: cada função daqui precisa existir lá, com o mesmo nome. `tests/gui/test_funcoes_acessiveis.py` abre a janela e confere que toda função tem pelo menos um endereço; quem muda um controle muda a linha da função no mesmo commit (regras em `md/PLANO_VISUAL.md`).

## Automações

| ID | Função | Onde está hoje | Atalho | Android |
|---|---|---|---|---|
| F01 | Criar uma automação nova | Barra (em todas as telas): ＋ Nova automação<br>Botão (tela da lista): ＋ CRIAR NOVA AUTOMAÇÃO | — | a definir |
| F02 | Abrir ou importar um mapa externo (.json ou banco) | Botão (tela da lista): 📂 ABRIR / IMPORTAR MAPA EXTERNO | — | a definir |
| F03 | Abrir a automação selecionada no editor | Botão (tela da lista): ABRIR AUTOMAÇÃO SELECIONADA | — | a definir |
| F04 | Salvar a automação | Barra (em todas as telas): 💾 Salvar | — | a definir |
| F05 | Escolher outra automação (voltar à lista) | Botão (tela do editor): ← Escolher outra automação | — | a definir |
| F06 | Ajustar a automação (nome, tecla, repetição, velocidade) | Botão (tela do editor): ⚙ Configurações da automação | — | a definir |
| F07 | Desfazer a última alteração | Barra (em todas as telas): ↶ Desfazer | Ctrl+Z | a definir |
| F08 | Refazer a alteração desfeita | Barra (em todas as telas): ↷ Refazer | Ctrl+Y | a definir |
| F09 | Escolher como a automação é ativada (sempre ativa, só nesta sessão, desativada) | Painel (tela do editor): PainelAtivacao | — | a definir |

## Execução

| ID | Função | Onde está hoje | Atalho | Android |
|---|---|---|---|---|
| F10 | Executar a automação | Barra (em todas as telas): ▶ Executar | — | a definir |
| F52 | Executar a automação passo a passo (um comando por vez, a partir do primeiro ou de um comando escolhido) | Menu ou diálogo (command_editor.py): Executar passo a passo | — | a definir |
| F11 | Parar a execução | Barra (em todas as telas): ■ Parar | — | a definir |
| F12 | Parar tudo (emergência) | Barra (em todas as telas): 🛑 Parar tudo | tecla de parada | a definir |
| F51 | Ver o aviso de janela de administrador durante a execução | Menu ou diálogo (elevacao.py): Janela de administrador | — | a definir |
| F13 | Ver o monitor de execução | Barra (em todas as telas): ▣ Monitor de execução | — | a definir |
| F14 | Voltar ao editor (da timeline ou do monitor) | Botão (tela da timeline): ← Voltar ao editor | — | a definir |
| F15 | Parar tudo pela tecla, mesmo que um mapa use a mesma tecla | Tecla (teste: test_a_parada_de_emergencia_continua_com_a_tecla_mesmo_que_um_mapa_use_a_mesma) | tecla de parada | a definir |
| F16 | Executar uma automação pela tecla dela (só se estiver ativa) | Tecla (teste: test_mapa_desativado_nao_executa_pela_tecla_mas_o_botao_executar_continua_funcionando) | tecla do mapa | a definir |
| F47 | Pausar a automação que está executando | Tecla (teste: test_f9_pausa_a_automacao_executando_e_f10_termina_o_que_faltava) | tecla de pausa | a definir |
| F48 | Continuar a automação pausada, do ponto onde parou | Tecla (teste: test_o_callback_do_atalho_registrado_para_f9_e_f10_pausa_e_continua) | tecla de continuar | a definir |

## Gravação

| ID | Função | Onde está hoje | Atalho | Android |
|---|---|---|---|---|
| F17 | Iniciar a gravação | Barra (em todas as telas): ● Iniciar gravação | tecla de gravação | a definir |
| F18 | Cancelar a gravação | Barra (em todas as telas): ✕ Cancelar gravação | — | a definir |
| F19 | Pré-visualizar a gravação | Barra (em todas as telas): ▶ Pré-visualizar gravação | — | a definir |

## Comandos

| ID | Função | Onde está hoje | Atalho | Android |
|---|---|---|---|---|
| F20 | Adicionar um comando | Botão (tela do editor): ＋ ADICIONAR COMANDO<br>Botão (tela da timeline): ＋ Adicionar comando | — | a definir |
| F21 | Editar um comando | Botão (tela do editor): Editar comando | — | a definir |
| F22 | Excluir os comandos selecionados | Botão (tela do editor): Excluir selecionados | Delete | a definir |
| F23 | Mover um comando para cima | Botão (tela do editor): ▲ Subir | — | a definir |
| F24 | Mover um comando para baixo | Botão (tela do editor): ▼ Descer | — | a definir |
| F25 | Agrupar comandos e gerenciar grupos | Botão (tela do editor): ● Grupos | — | a definir |
| F50 | Executar a partir de um comando (dali até o fim da lista) | Menu ou diálogo (command_editor.py): Executar a partir daqui | — | a definir |
| F26 | Outras ações sobre os comandos (menu "Mais…") | Botão (tela do editor): Mais… | — | a definir |
| F49 | Desativar ou ativar comandos (o desativado fica na lista, mas não é executado) | Menu ou diálogo (command_editor.py): Desativar selecionados | — | a definir |

## Timeline

| ID | Função | Onde está hoje | Atalho | Android |
|---|---|---|---|---|
| F27 | Abrir a timeline da automação | Botão (tela do editor): ▣ Abrir Timeline | — | a definir |
| F28 | Ver a timeline no modo simples | Botão (tela da timeline): Simples | — | a definir |
| F46 | Ver a timeline no modo avançado | Botão (tela da timeline): Avançada | — | a definir |
| F29 | Ajustar a timeline à janela | Botão (tela da timeline): Ajustar | — | a definir |
| F44 | Aproximar a timeline (zoom +) | Botão (tela da timeline): + | — | a definir |
| F45 | Afastar a timeline (zoom −) | Botão (tela da timeline): − | — | a definir |
| F30 | Ligar ou desligar o encaixe (Snap) | Botão (tela da timeline): Snap | — | a definir |
| F31 | Editar as linhas mescladas | Menu ou diálogo (timeline.py): ✎ Editar linhas mescladas | — | a definir |
| F32 | Criar um grupo pela timeline | Menu ou diálogo (timeline.py): ＋ Criar novo grupo | — | a definir |

## Programa

| ID | Função | Onde está hoje | Atalho | Android |
|---|---|---|---|---|
| F33 | Abrir as configurações do programa | Barra (em todas as telas): ⚙ Configurações | — | a definir |
| F34 | Abrir o tutorial | Barra (em todas as telas): ❔ Tutorial | — | a definir |
| F35 | Mostrar ou ocultar o teclado virtual | Barra (em todas as telas): ⌨ Mostrar teclado | — | a definir |
| F36 | Mostrar ou ocultar o mouse virtual | Barra (em todas as telas): 🖱 Mostrar mouse | — | a definir |

## Configurações do programa

| ID | Função | Onde está hoje | Atalho | Android |
|---|---|---|---|---|
| F38 | Aparência (tema e cores) | Menu ou diálogo (command_editor.py): Aparência | — | a definir |
| F39 | Teclado e mouse virtuais | Menu ou diálogo (command_editor.py): Teclado e mouse virtuais | — | a definir |
| F40 | Gravação | Menu ou diálogo (command_editor.py): Gravação | — | a definir |
| F41 | Pasta das automações | Menu ou diálogo (command_editor.py): Mapas | — | a definir |
| F42 | Teclas de controle | Menu ou diálogo (command_editor.py): Controles | — | a definir |
| F43 | Execução | Menu ou diálogo (command_editor.py): Execução | — | a definir |

## Teclado

| ID | Função | Onde está hoje | Atalho | Android |
|---|---|---|---|---|
| F53 | Escolher um comando da lista pelo teclado e editá-lo (Enter: tecla, texto, programa ou botão do mouse) | Tecla (teste: test_as_quatro_setas_mudam_de_comando_e_de_celula)<br>Tecla (teste: test_enter_na_linha_de_tecla_abre_a_captura_com_a_marca_a_dica_e_os_atalhos_calados)<br>Tecla (teste: test_o_texto_se_edita_no_editor_em_linha_e_enter_grava_com_a_duracao_nova)<br>Tecla (teste: test_o_programa_abre_a_janela_sem_bloquear_e_enter_troca_o_programa_e_o_processo_esperado)<br>Tecla (teste: test_o_botao_do_mouse_troca_com_as_setas_e_enter_grava) | ↑ ↓ ← →, Enter | a definir |
| F54 | Editar pelo teclado o tempo apertado e a espera antes do comando | Tecla (teste: test_enter_duplo_abre_o_tempo_apertado_e_uma_seta_muda_so_a_duracao)<br>Tecla (teste: test_o_apostrofo_abre_a_espera_e_o_comando_e_os_seguintes_andam_juntos)<br>Tecla (teste: test_a_seta_segurada_anda_pelo_relogio_e_a_repeticao_do_sistema_nao_conta) | Enter Enter, ' | a definir |
| F55 | Abrir os detalhes do comando (Shift+Enter) e editar a célula (F2) pelo teclado | Tecla (teste: test_shift_enter_pede_a_barra_lateral_do_comando_como_o_duplo_clique)<br>Tecla (teste: test_f2_edita_a_celula_atual_e_numa_coluna_fixa_diz_o_que_fazer) | Shift+Enter, F2 | a definir |
| F56 | Criar um comando novo pelo teclado (Insert e a letra do tipo: T tecla, M botão do mouse, E texto, A aplicativo, B barra lateral) | Tecla (teste: test_insert_t_e_a_mesma_tecla_duas_vezes_criam_um_comando_no_mapa_no_arquivo_e_num_passo_do_historico)<br>Tecla (teste: test_m_escolhe_o_botao_com_as_setas_e_enter_cria_o_comando_de_clique)<br>Tecla (teste: test_e_digita_o_texto_e_enter_cria_o_comando_com_a_duracao_do_texto)<br>Tecla (teste: test_a_abre_a_janela_do_programa_e_enter_cria_o_comando_de_abrir_aplicativo)<br>Tecla (teste: test_b_abre_a_barra_lateral_no_lugar_do_botao_mais_sem_criar_nada_e_o_adicionar_cai_na_mesma_linha) | Insert | a definir |
| F57 | Abrir as Configurações pelo teclado | Tecla (teste: test_ctrl_virgula_abre_as_configuracoes_com_a_lista_em_foco_e_com_o_foco_noutro_campo) | Ctrl+, | a definir |
| F58 | Percorrer a barra do alto com Tab e acionar o botão com Espaço ou Enter | Tecla (teste: test_o_tab_percorre_a_barra_do_alto_na_ordem_visual)<br>Tecla (teste: test_o_espaco_aciona_o_botao_da_barra_em_foco)<br>Tecla (teste: test_o_enter_aciona_uma_vez_o_botao_da_barra_em_foco_e_so_sem_modificador_e_sem_repeticao) | Tab, Shift+Tab, Espaço, Enter | a definir |
| F59 | Trocar de guia das Configurações com as setas e entrar na página com ↓ | Tecla (teste: test_as_setas_trocam_de_guia_sem_dar_a_volta)<br>Tecla (teste: test_home_e_end_vao_a_primeira_e_a_ultima_guia)<br>Tecla (teste: test_a_seta_para_baixo_entra_no_primeiro_campo_da_pagina) | ← →, Home, End, ↓ | a definir |
| F60 | Ver a lista de atalhos do teclado | Tecla (teste: test_o_f1_na_lista_abre_os_atalhos_com_o_foco_no_texto_e_nao_mexe_na_lista_de_comandos) | F1 | a definir |
| F61 | Ligar e desligar o som de confirmação da edição pelo teclado | Menu ou diálogo (command_editor.py): Som de confirmação ao editar pelo teclado<br>Tecla (teste: test_salvar_as_configuracoes_grava_o_som_na_janela_e_no_arquivo_e_o_bip_obedece) | — | a definir |
