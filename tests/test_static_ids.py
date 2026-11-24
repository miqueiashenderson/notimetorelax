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
                     "btnCreateFirstProject", "newDepTask", "tParent", "timerDescription", "timerLive",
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
