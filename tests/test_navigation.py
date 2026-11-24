import re
from pathlib import Path

import pytest

from database import get_or_create_user

ROOT = Path(__file__).resolve().parents[1]

PAGINAS = ["", "/home", "/escala", "/projetos", "/upload"]


def _get(client, workspace, path):
    return client.get(f"/workspace/{workspace.slug}{path}")


def _login(client, sub, email, name=""):
    import main as mm

    user = get_or_create_user(sub, email, name)
    client.cookies.set("user_session", mm._make_user_session_token(user.id))
    return user


def test_sidebar_present_and_active_disponibilidade(client, workspace, members):
    r = _get(client, workspace, "")
    assert r.status_code == 200
    assert 'aria-current="page"' in r.text
    assert "Disponibilidade" in r.text


def test_sidebar_active_home(client, workspace, members):
    r = _get(client, workspace, "/home")
    assert r.status_code == 200
    assert 'aria-current="page"' in r.text


def test_sidebar_active_projetos(client, workspace, members):
    r = _get(client, workspace, "/projetos")
    assert r.status_code == 200
    assert 'aria-current="page"' in r.text


def test_sidebar_active_escala(client, workspace, members):
    r = _get(client, workspace, "/escala")
    assert r.status_code == 200
    assert 'aria-current="page"' in r.text


def test_sidebar_active_upload(client, workspace, members):
    r = _get(client, workspace, "/upload")
    assert r.status_code == 200
    assert 'aria-current="page"' in r.text


@pytest.mark.parametrize("path", PAGINAS)
def test_todas_as_paginas_usam_layout_base(client, workspace, members, path):
    r = _get(client, workspace, path)
    assert r.status_code == 200
    assert 'class="layout"' in r.text
    assert 'class="sidebar"' in r.text
    assert 'class="bottombar"' in r.text
    assert "/static/base.css" in r.text
    assert workspace.name in r.text


@pytest.mark.parametrize("path", PAGINAS)
def test_todas_as_paginas_sem_scripts_inline(client, workspace, members, path):
    r = _get(client, workspace, path)
    assert r.status_code == 200
    assert "<script>" not in r.text
    assert not re.search(r"\son(click|submit|change|error|load)=", r.text)


def test_sidebar_mobile_toggle_em_projetos(client, workspace, members):
    r = _get(client, workspace, "/projetos")
    assert r.status_code == 200
    assert 'id="sidebarToggle"' in r.text


def test_botao_3_barras_existe_apenas_no_mobile():
    """No desktop o painel já tem #btnCollapseSidebar; o hambúrguer só abre o drawer mobile."""
    js = (ROOT / "static" / "projetos.js").read_text()
    html = (ROOT / "templates" / "projetos.html").read_text()

    m = re.search(r"function alternarSidebar\(\)\s*\{(.*?)\n\}", js, re.S)
    assert m, "alternarSidebar() não encontrada em static/projetos.js"
    corpo = m.group(1)
    assert "classList.toggle('open')" in corpo, "abre/fecha o drawer mobile"
    assert "sidebar-collapsed" not in corpo, (
        "não deve duplicar a função de recolher do #btnCollapseSidebar"
    )

    regra = re.search(r"\.mobile-menu-btn\{([^}]*)\}", html)
    assert regra, "CSS .mobile-menu-btn não encontrado"
    assert "display:none" in regra.group(1), "deve ficar oculto no desktop"

    mobile = re.findall(r"@media \(max-width:768px\)\{(.*?)\n  \}", html, re.S)
    assert mobile, "media query mobile não encontrada"
    assert any(".mobile-menu-btn{display:inline-flex;}" in bloco for bloco in mobile), (
        "deve aparecer apenas no mobile"
    )
    assert any(".sidebar.open{display:flex !important;" in bloco for bloco in mobile), (
        "base.css esconde .sidebar com display:none !important no mobile; "
        "sem o !important aqui o clique no hambúrguer não abre o drawer"
    )


def test_board_rola_com_dedo_e_drag_e_apenas_desktop():
    """No celular o dedo deve rolar o board; arrastar cartões é coisa de desktop."""
    js = (ROOT / "static" / "projetos.js").read_text()
    html = (ROOT / "templates" / "projetos.html").read_text()

    assert "bindDragToque" not in js, "o drag por toque deve ter sido removido"
    assert "pointerdown" not in js and "pointermove" not in js, (
        "handlers de pointer que bloqueavam o scroll devem ter sido removidos"
    )
    assert "cartaoArrastavel()" in js, "draggable deve ser desligado no touch"
    assert "(hover:none)" in js, "a detecção de touch deve usar hover:none"

    regras_cartao = re.findall(r"\.card\{([^}]*)\}", html)
    assert regras_cartao, "CSS .card não encontrado"
    assert any("touch-action:pan-x pan-y" in regra for regra in regras_cartao), (
        "touch-action:none impedia o scroll horizontal do board"
    )

    toque = re.search(r"@media \(hover:none\)\{(.*?)\n  \}", html, re.S)
    assert toque, "bloco @media (hover:none) não encontrado"
    assert "scroll-snap-type:none" in toque.group(1), "snap atrapalha o gesto de rolar"
    assert ".card-grip,.drag-handle{display:none;}" in toque.group(1)


def test_projetos_cta_novo_projeto_para_admin(client, workspace, members, session):
    user = _login(client, "owner-sub", "owner@example.com", "Owner")
    workspace.owner_id = user.id
    session.add(workspace)
    session.commit()

    r = _get(client, workspace, "/projetos")
    assert r.status_code == 200
    assert 'id="btnNewProject"' in r.text
    assert "Criar primeiro projeto" in (ROOT / "static" / "projetos.js").read_text()


def test_projetos_cta_novo_projeto_oculto_para_nao_admin(client, workspace, members):
    _login(client, "member-sub", "member@example.com", "Member")
    r = _get(client, workspace, "/projetos")
    assert r.status_code == 200
    assert 'id="btnNewProject"' not in r.text


def test_upload_volta_para_inicio(client, workspace, members):
    r = _get(client, workspace, "/upload")
    assert r.status_code == 200
    assert f"/workspace/{workspace.slug}/home" in r.text
    assert "Voltar ao início" in r.text


def test_escala_sem_navegacao_duplicada(client, workspace, members):
    r = _get(client, workspace, "/escala")
    assert r.status_code == 200
    assert "Ver disponibilidade" not in r.text
    header = r.text.split("<header>", 1)[-1].split("</header>", 1)[0]
    assert "<a " not in header


def test_landing_redireciona_para_home_apos_criar_ou_acessar():
    js = (ROOT / "static" / "landing.js").read_text()
    assert '"/workspace/" + data.slug + "/home"' in js
    assert '"/workspace/" + slug + "/home"' in js


def test_grade_disponibilidade_tem_cabecalho_fixo_e_legenda():
    html = (ROOT / "templates" / "dashboard.html").read_text()
    js = (ROOT / "static" / "disponibilidade.js").read_text()
    assert "position:sticky" in html
    assert "th.time-col" in html
    assert "weekend-cell" in html
    assert "legend-label" in html
    assert "weekend-cell" in js


def test_dashboard_sem_alert_confirm_nativo():
    js = (ROOT / "static" / "disponibilidade.js").read_text()
    assert "alert(" not in js
    assert "confirm(" not in js
    assert "confirmarAcao(" in js
    assert "showMessage(" in js


def test_common_js_exporta_utilitarios():
    js = (ROOT / "static" / "common.js").read_text()
    for nome in ("function esc(", "function fetchJSON(", "function confirmarAcao(", "function slugify("):
        assert nome in js


def test_home_tem_cards_de_modulos(client, workspace, members):
    r = _get(client, workspace, "/home")
    assert r.status_code == 200
    assert r.text.count('class="module-card"') == 4
    for label in ("Disponibilidade", "Escala", "Projetos", "Meu comprovante"):
        assert label in r.text
