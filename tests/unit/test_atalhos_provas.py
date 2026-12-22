"""Cada atalho que a lista do F1 promete tem uma PROVA: um teste, que existe, que aperta a tecla (25.9, T4b; ficha md/FICHA_TECLADO_T4B_25_9.md, §6).

A lista é um texto que o dono lê para saber o que o teclado faz. Texto que promete uma tecla que não faz o que diz é pior do que não ter lista. Por isso cada linha dela
(`automationstudio/atalhos_do_teclado.py`, `secoes`) aponta aqui para o(s) teste(s) de janela, com o Qt de verdade, que a provam, e este arquivo confere as três coisas que
ninguém conferiria à mão:

1. a tabela cobre EXATAMENTE as linhas da lista (linha nova sem prova reprova; prova de uma linha que saiu também);
2. cada endereço `arquivo::função` aponta para um teste que EXISTE (renomear ou apagar o teste de uma tecla reprova aqui, não em silêncio);
3. nenhuma linha fica com a lista de provas vazia.

A conferência é pelo código-fonte (AST), sem importar os testes de janela: roda com os dublês do Qt e no executor mínimo. Que o teste apontado de fato passa, quem diz é a rodada
do Actions (o conjunto "janela principal, um processo por teste"); que ele aperta A tecla da linha, quem diz é a leitura da ficha e da entrega (o endereço está escolhido a mão).
"""
import ast
from pathlib import Path

import pytest

from automationstudio import atalhos_do_teclado as ad

RAIZ = Path(__file__).resolve().parents[2]
ESTE_ARQUIVO = "tests/unit/test_atalhos_provas.py"
# As teclas globais, para a seção "globais" da lista trazer as suas seis linhas (sem elas a lista só tem a nota de que não estão disponíveis).
TECLAS_GLOBAIS = {"emergency": "F12", "pause": "F9", "resume": "F10", "record_toggle": "F8", "record_cancel": "F11"}

ATALHOS = "tests/gui/test_atalhos_janela.py"
TECLADO = "tests/gui/test_teclado_janela.py"
INSERIR = "tests/gui/test_teclado_inserir_ponta_a_ponta.py"
FOCO = "tests/gui/test_teclado_foco_janela.py"
ATIVACAO = "tests/gui/test_ativacao_janela.py"
CONTROLE = "tests/gui/test_controle_janela.py"

PROVAS: dict[str, tuple[tuple[str, str], ...]] = {
    # ---- a janela
    "janela.f1": (
        (ATALHOS, "test_o_f1_na_lista_abre_os_atalhos_com_o_foco_no_texto_e_nao_mexe_na_lista_de_comandos"),
        (ATALHOS, "test_f1_esc_enter_e_o_botao_fechar_fecham_a_lista_e_devolvem_o_foco_a_lista_de_comandos"),
    ),
    "janela.config": ((INSERIR, "test_ctrl_virgula_abre_as_configuracoes_com_a_lista_em_foco_e_com_o_foco_noutro_campo"),),
    "janela.desfazer": (
        (TECLADO, "test_desfazer_e_refazer_pelos_comandos_da_janela_levam_a_tecla_e_trazem_de_volta"),
        (INSERIR, "test_ctrl_z_no_meio_da_criacao_cancela_so_a_criacao_e_o_ctrl_z_seguinte_desfaz_o_passo_anterior"),
    ),
    "janela.refazer": (
        (TECLADO, "test_desfazer_e_refazer_pelos_comandos_da_janela_levam_a_tecla_e_trazem_de_volta"),
        (INSERIR, "test_ctrl_y_no_meio_da_criacao_cancela_so_a_criacao_e_o_refazer_continua_la"),
    ),
    "janela.esc": (
        (TECLADO, "test_esc_cancela_a_captura_sem_mudar_de_pagina_e_o_segundo_esc_volta_uma_pagina"),
        (FOCO, "test_fechar_as_configuracoes_devolve_o_foco_a_lista"),
        (ATALHOS, "test_o_esc_fecha_so_a_lista_e_o_esc_seguinte_volta_a_ser_o_do_aplicativo"),
    ),
    "janela.tab": (
        (FOCO, "test_o_tab_percorre_a_barra_do_alto_na_ordem_visual"),
        (FOCO, "test_o_shift_tab_percorre_a_barra_do_alto_no_sentido_inverso"),
    ),
    "janela.botao": (
        (FOCO, "test_o_espaco_aciona_o_botao_da_barra_em_foco"),
        (FOCO, "test_o_enter_aciona_uma_vez_o_botao_da_barra_em_foco_e_so_sem_modificador_e_sem_repeticao"),
    ),
    # ---- a lista de comandos
    "lista.setas": (
        (TECLADO, "test_na_navegacao_as_setas_seguem_para_a_tabela_e_segurar_a_seta_continua_rolando"),
        (ATALHOS, "test_as_quatro_setas_mudam_de_comando_e_de_celula"),
    ),
    "lista.enter": (
        (TECLADO, "test_enter_na_linha_de_tecla_abre_a_captura_com_a_marca_a_dica_e_os_atalhos_calados"),
        (TECLADO, "test_o_texto_se_edita_no_editor_em_linha_e_enter_grava_com_a_duracao_nova"),
        (TECLADO, "test_o_programa_abre_a_janela_sem_bloquear_e_enter_troca_o_programa_e_o_processo_esperado"),
        (TECLADO, "test_o_botao_do_mouse_troca_com_as_setas_e_enter_grava"),
    ),
    "lista.shift_enter": ((TECLADO, "test_shift_enter_pede_a_barra_lateral_do_comando_como_o_duplo_clique"),),
    "lista.f2": ((TECLADO, "test_f2_edita_a_celula_atual_e_numa_coluna_fixa_diz_o_que_fazer"),),
    "lista.apostrofo": ((TECLADO, "test_o_apostrofo_abre_a_espera_e_o_comando_e_os_seguintes_andam_juntos"),),
    "lista.insert": (
        (INSERIR, "test_insert_abre_o_seletor_na_barra_de_status_com_o_numero_da_linha_e_nao_cria_nada"),
        (INSERIR, "test_insert_t_e_a_mesma_tecla_duas_vezes_criam_um_comando_no_mapa_no_arquivo_e_num_passo_do_historico"),
        (INSERIR, "test_m_escolhe_o_botao_com_as_setas_e_enter_cria_o_comando_de_clique"),
        (INSERIR, "test_e_digita_o_texto_e_enter_cria_o_comando_com_a_duracao_do_texto"),
        (INSERIR, "test_a_abre_a_janela_do_programa_e_enter_cria_o_comando_de_abrir_aplicativo"),
        (INSERIR, "test_b_abre_a_barra_lateral_no_lugar_do_botao_mais_sem_criar_nada_e_o_adicionar_cai_na_mesma_linha"),
        (INSERIR, "test_esc_no_seletor_fecha_diz_que_nenhum_comando_foi_criado_e_o_esc_do_aplicativo_cede"),
    ),
    "lista.delete": ((ATALHOS, "test_delete_exclui_os_comandos_selecionados_e_o_ctrl_z_os_traz_de_volta"),),
    "lista.ctrl_a": ((ATALHOS, "test_ctrl_a_seleciona_todos_os_comandos"),),
    "lista.ctrl_c": ((ATALHOS, "test_ctrl_c_copia_os_comandos_selecionados_sem_mexer_no_mapa"),),
    "lista.ctrl_x": ((INSERIR, "test_sem_criacao_no_ar_o_ctrl_v_cola_e_o_ctrl_x_recorta_como_sempre"),),
    "lista.ctrl_v": ((INSERIR, "test_sem_criacao_no_ar_o_ctrl_v_cola_e_o_ctrl_x_recorta_como_sempre"),),
    "lista.tab": ((FOCO, "test_tab_e_shift_tab_tiram_o_foco_da_lista_sem_mudar_a_celula_atual"),),
    # ---- a edição de um comando pelo teclado
    "edicao.tecla": (
        (TECLADO, "test_apertar_a_mesma_tecla_duas_vezes_grava_com_um_bip_a_mensagem_o_historico_e_o_arquivo"),
        (TECLADO, "test_tecla_que_o_studio_nao_conhece_diz_que_nao_pode_ser_usada_e_a_captura_continua"),
        (TECLADO, "test_esc_cancela_a_captura_sem_mudar_de_pagina_e_o_segundo_esc_volta_uma_pagina"),
    ),
    "edicao.texto": (
        (TECLADO, "test_o_texto_se_edita_no_editor_em_linha_e_enter_grava_com_a_duracao_nova"),
        (TECLADO, "test_esc_no_editor_de_texto_cancela_sem_mudar_o_texto_nem_a_pagina"),
    ),
    "edicao.botao": ((TECLADO, "test_o_botao_do_mouse_troca_com_as_setas_e_enter_grava"),),
    "edicao.tempo": (
        (TECLADO, "test_enter_duplo_abre_o_tempo_apertado_e_uma_seta_muda_so_a_duracao"),
        (TECLADO, "test_a_seta_segurada_anda_pelo_relogio_e_a_repeticao_do_sistema_nao_conta"),
    ),
    "edicao.espera": ((TECLADO, "test_o_apostrofo_abre_a_espera_e_o_comando_e_os_seguintes_andam_juntos"),),
    "edicao.enter_duplo": ((TECLADO, "test_enter_duplo_abre_o_tempo_apertado_e_uma_seta_muda_so_a_duracao"),),
    # ---- as configurações
    "config.guias": (
        (FOCO, "test_as_setas_trocam_de_guia_sem_dar_a_volta"),
        (FOCO, "test_home_e_end_vao_a_primeira_e_a_ultima_guia"),
    ),
    "config.entrar": ((FOCO, "test_a_seta_para_baixo_entra_no_primeiro_campo_da_pagina"),),
    "config.tab": ((FOCO, "test_o_tab_da_guia_percorre_os_campos_da_pagina_na_ordem_visual_ate_os_botoes_do_rodape"),),
    # ---- as teclas globais (valem com o Studio em segundo plano)
    "globais.emergency": ((ATIVACAO, "test_a_parada_de_emergencia_continua_com_a_tecla_mesmo_que_um_mapa_use_a_mesma"),),
    "globais.pause": ((CONTROLE, "test_o_callback_do_atalho_registrado_para_f9_e_f10_pausa_e_continua"),),
    "globais.resume": ((CONTROLE, "test_o_callback_do_atalho_registrado_para_f9_e_f10_pausa_e_continua"),),
    "globais.record_toggle": ((ATALHOS, "test_as_teclas_de_gravacao_chegam_ao_comando_de_gravar_e_ao_de_cancelar"),),
    "globais.record_cancel": ((ATALHOS, "test_as_teclas_de_gravacao_chegam_ao_comando_de_gravar_e_ao_de_cancelar"),),
    "globais.automacao": (
        (ATIVACAO, "test_mapa_desativado_nao_executa_pela_tecla_mas_o_botao_executar_continua_funcionando"),
        (ATIVACAO, "test_os_tres_mapas_reais_abrem_sempre_ativos_e_registram_os_mesmos_atalhos"),
        (CONTROLE, "test_com_a_automacao_pausada_a_parada_continua_valendo_e_nada_fica_apertado"),
    ),
}


def _chaves_da_lista() -> list[str]:
    return [linha.chave for secao in ad.secoes(TECLAS_GLOBAIS) for linha in secao.linhas]


def _funcoes_de_teste(arquivo: str) -> set[str]:
    """Os nomes das funções definidas no nível do módulo do arquivo `arquivo` (relativo à raiz do repositório), lidas do código-fonte: nada é importado."""
    caminho = RAIZ / arquivo
    assert caminho.is_file(), f"o arquivo da prova não existe: {arquivo}"
    arvore = ast.parse(caminho.read_text(encoding="utf-8"), filename=arquivo)
    return {no.name for no in arvore.body if isinstance(no, ast.FunctionDef)}


CASOS = [(chave, arquivo, funcao) for chave, provas in PROVAS.items() for arquivo, funcao in provas]


def test_a_tabela_de_provas_cobre_exatamente_as_linhas_da_lista():
    chaves = _chaves_da_lista()
    assert len(chaves) == len(set(chaves)), "a lista tem duas linhas com a mesma chave"
    sem_prova = sorted(set(chaves) - set(PROVAS))
    sobrando = sorted(set(PROVAS) - set(chaves))
    assert not sem_prova, f"linhas da lista SEM prova na tabela (escreva o teste que aperta a tecla e aponte para ele): {sem_prova}"
    assert not sobrando, f"provas de linhas que a lista não tem mais (apague da tabela): {sobrando}"


def test_nenhuma_linha_fica_com_a_lista_de_provas_vazia_nem_com_endereco_repetido():
    for chave, provas in PROVAS.items():
        assert provas, f"{chave}: a lista de provas está vazia"
        assert len(provas) == len(set(provas)), f"{chave}: endereço repetido"


@pytest.mark.parametrize("chave, arquivo, funcao", CASOS, ids=[f"{chave}::{funcao}" for chave, _arquivo, funcao in CASOS])
def test_cada_prova_aponta_para_um_teste_que_existe(chave, arquivo, funcao):
    assert arquivo != ESTE_ARQUIVO, f"{chave}: uma prova não pode ser este arquivo (ele só confere a tabela)"
    assert arquivo.startswith("tests/") and arquivo.rsplit("/", 1)[-1].startswith("test_"), f"{chave}: {arquivo} não é um arquivo de teste"
    assert funcao.startswith("test_"), f"{chave}: {funcao} não é um teste"
    existentes = _funcoes_de_teste(arquivo)
    assert funcao in existentes, f"{chave}: o teste {funcao} não existe em {arquivo} (foi renomeado ou apagado? aponte a tabela para o novo nome)"


def test_as_linhas_de_teclado_global_citam_uma_prova_de_ativacao_ou_de_gravacao():
    """As seis linhas globais têm provas que passam por `hotkey_manager` ou por `_on_hotkey_triggered`: nenhuma é só de texto."""
    arquivos_aceitos = {ATIVACAO, CONTROLE, ATALHOS}
    for chave in ("globais.emergency", "globais.pause", "globais.resume", "globais.record_toggle", "globais.record_cancel", "globais.automacao"):
        assert {arquivo for arquivo, _funcao in PROVAS[chave]} <= arquivos_aceitos, f"{chave}: prova fora dos testes de ativação, de controle e de atalhos"
