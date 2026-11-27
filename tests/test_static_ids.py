import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_projetos_js_ids_exist_in_template():
    js = (ROOT / "static" / "projetos.js").read_text()
    html = (ROOT / "templates" / "projetos.html").read_text()
    base_html = (ROOT / "templates" / "base.html").read_text()
    ids = set(re.findall(r'id="([^"]+)"', html))
    ids.update(re.findall(r'id="([^"]+)"', base_html))
    refs = set(re.findall(r"\$\('([^']+)'\)", js))
    dinamicos = {"tTitle", "tDescription", "newCheck", "newComment", "newLinkTitle",
                 "newLinkUrl", "tAssigneeType", "tColumn", "tDue", "tMember",
                     "tPriority", "tSprint", "tTeam", "wrapMember", "wrapTeam", "spaceIcon",
                     "btnCreateFirstProject", "newDepTask", "tParent",
                     "btnTaskManageLabels", "taskLabelsPick"}
    faltando = sorted(refs - ids - dinamicos)
    assert not faltando, f"IDs referenciados em projetos.js ausentes no template: {faltando}"


def test_painel_de_metricas_renderiza_todos_os_graficos():
    js = (ROOT / "static" / "projetos.js").read_text()
    painel = re.search(r"function painelMetricasProjeto\(dados\) \{(.*?)\n\}", js, re.S)
    assert painel, "painelMetricasProjeto() não encontrada"

    corpo = painel.group(1)
    for chave in (
        "throughput", "burndown", "by_column", "by_priority",
        "workload", "velocity", "cycle_time_days", "deadlines", "wip",
        "aging", "dependencies", "punctuality", "forecast", "effort",
        "by_label", "deliveries_by_weekday",
    ):
        assert "dados." + chave in corpo, f"gráfico não usa {chave}"

    for funcao in (
        "graficoThroughput", "graficoBurndown", "graficoPrioridades",
        "barrasHorizontais", "cartaoPrazos", "cartaoWip",
        "cartaoPontualidade", "chipsEtiquetas", "cartaoEsforco",
    ):
        assert "function " + funcao in js, f"falta o renderizador {funcao}"
    assert "<svg" in js, "os gráficos de linha e rosca devem usar SVG puro"


def test_timesheet_exibe_duracao_em_horas_minutos_segundos():
    js = (ROOT / "static" / "projetos.js").read_text()
    assert "function horasTimesheet(" in js
    assert "+ 'h '" in js
    assert "+ 'm '" in js
    assert "+ 's'" in js
    assert "horas.toFixed(2)" not in js


def test_timesheet_tem_layout_de_resumo_e_tabela_cartao():
    html = (ROOT / "templates" / "projetos.html").read_text()
    js = (ROOT / "static" / "projetos.js").read_text()
    assert 'id="timesheetSummary"' in html
    assert 'class="modal modal-timesheet"' in html
    assert ".ts-table" in html
    assert ".timesheet-summary" in html
    assert "ts-stat" in js
    assert 'data-label="Horas"' in js


def test_areas_do_sidebar_comecam_recolhidas():
    js = (ROOT / "static" / "projetos.js").read_text()
    assert "const ESPACOS_EXPANDIDOS = new Set();" in js
    assert "ESPACOS_RECOLHIDOS" not in js
    assert "const recolhido = !ESPACOS_EXPANDIDOS.has(chave);" in js
    assert "const recolhido = !ESPACOS_EXPANDIDOS.has('geral');" in js


def test_labels_do_projeto_seguem_a_area():
    js = (ROOT / "static" / "projetos.js").read_text()
    html = (ROOT / "templates" / "projetos.html").read_text()

    assert "function espacoLabelsAtual()" in js
    assert "'/labels/permissoes'" in js
    assert "carregarLabelsArea()," in js
    assert "PODE_GERENCIAR_LABELS" in js
    assert 'id="labelsModalTitle"' in html
    assert 'id="labelsModalDescricao"' in html
    assert "Gerenciar etiquetas" in html
    assert "Labels do workspace" not in html


def test_gerenciar_labels_tem_um_unico_gatilho_no_painel_de_filtros():
    html = (ROOT / "templates" / "projetos.html").read_text()
    js = (ROOT / "static" / "projetos.js").read_text()
    painel = html.split('id="filterPanel"', 1)[1].split('id="activeFilterChips"', 1)[0]
    assert 'id="btnManageLabels"' in html
    assert "btnManageLabelsFromFilter" not in html
    assert ">Gerenciar<" not in painel
    assert "btnManageLabelsFromFilter" not in js


def test_painel_de_metricas_agrupa_graficos_por_tema():
    js = (ROOT / "static" / "projetos.js").read_text()
    html = (ROOT / "templates" / "projetos.html").read_text()

    assert "function cabecalhoSecaoMetricas(" in js
    assert 'class="metrics-group"' in js
    for titulo in (
        "Visão geral",
        "Fluxo e prazos",
        "Distribuição e qualidade",
        "Pessoas e esforço",
    ):
        assert titulo in js, f"seção de métricas ausente: {titulo}"
    assert ".metrics-section-head" in html
    assert ".metrics-group" in html
