from datetime import date
from pathlib import Path

from app.core.date_format import formatar_data_br, formatar_data_hora_br

ROOT = Path(__file__).resolve().parents[1]


def test_formatar_data_br():
    assert formatar_data_br("2026-11-24") == "24/11/2026"
    assert formatar_data_br("2026-11-24T18:30:00+00:00") == "24/11/2026"
    assert formatar_data_br(None) == ""
    assert formatar_data_br("invalida") == ""


def test_formatar_data_hora_br():
    assert formatar_data_hora_br("2026-11-24T18:30:00+00:00") == "24/11/2026 18:30"
    assert formatar_data_hora_br("2026-11-24") == "24/11/2026"


def test_filtro_jinja_registrado():
    import main

    filtro = main.templates.env.filters["data"]
    assert filtro("2026-11-24") == "24/11/2026"


def test_datas_exibidas_no_home_estao_em_dia_mes_ano(client, workspace, members):
    html = client.get(f"/workspace/{workspace.slug}/home").text
    assert date.today().strftime("%d/%m/%Y") in html


def test_frontend_sem_formatos_de_data_divergentes():
    js = (ROOT / "static" / "projetos.js").read_text()
    comum = (ROOT / "static" / "common.js").read_text()
    template = (ROOT / "templates" / "home.html").read_text()

    assert "function fmtData(" in comum
    assert "function fmtDataHora(" in comum
    assert "function mascaraDataBr(" in comum
    assert "function brToIsoData(" in comum
    assert "function normalizarCamposData(" in comum
    assert 'DD/MM/AAAA' in comum
    assert "normalizarCamposData($('taskBody'))" in js
    assert "fmtDateTime" not in js
    assert "metricaDataCurta" not in js
    assert "toLocaleDateString" not in js
    assert "toLocaleString(" not in js
    assert "slice(5)" not in js
    assert "[5:]" not in template
    assert "| data" in template


def test_mensagem_de_prazo_vencido_usa_dia_mes_ano():
    codigo = (ROOT / "projects_db.py").read_text()
    assert "formatar_data_br(vencimento)" in codigo
    assert "str(_data_iso(vencimento))" not in codigo
