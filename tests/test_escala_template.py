"""Regressão do template da escala (templates/escala.html + static/escala.js).

O painel de co-donos ficava sempre vazio porque `renderAll()` não chamava
`renderAdmins()`; com isso o dropdown de candidatos (`#adminPick`) nunca era
populado e o usuário não via quem poderia promover. Não há testes de JS neste
projeto, então verificamos a fiação diretamente no template e no script
externo (`static/escala.js`).
"""
import os
import re

BASE_DIR = os.path.join(os.path.dirname(__file__), "..")
TEMPLATE_PATH = os.path.join(BASE_DIR, "templates", "escala.html")
SCRIPT_PATH = os.path.join(BASE_DIR, "static", "escala.js")


def _template() -> str:
    with open(TEMPLATE_PATH, encoding="utf-8") as f:
        return f.read()


def _script() -> str:
    with open(SCRIPT_PATH, encoding="utf-8") as f:
        return f.read()


def test_render_all_chama_render_admins():
    js = _script()
    m = re.search(r"function renderAll\(\)\s*\{([^}]*)\}", js)
    assert m, "renderAll() não encontrada em static/escala.js"
    assert "renderAdmins()" in m.group(1), (
        "renderAll() deve chamar renderAdmins(); caso contrário o painel de "
        "co-donos nunca é renderizado na carga da página."
    )


def test_painel_de_admins_e_dropdown_existem():
    html = _template()
    for elem in ('id="adminsBox"', 'id="adminsAdd"', 'id="adminPick"', 'id="btnAddAdmin"'):
        assert elem in html, f"elemento ausente no template: {elem}"


def test_modal_permite_selecionar_varias_equipes():
    """O modal de criação deve permitir mais de uma equipe no mesmo bloco."""
    html = _template()
    js = _script()
    for elem in ('id="mTeamsBox"', 'id="mTeamsField"', 'id="mTeamField"'):
        assert elem in html, f"elemento ausente no template: {elem}"
    assert "team_ids" in js, (
        "a criação de bloco deve enviar team_ids para o backend aceitar "
        "várias equipes no mesmo horário"
    )
    assert "selectedTeamIds()" in js, (
        "o modal deve coletar todas as equipes marcadas antes de salvar"
    )


def test_template_injeta_dados_e_carrega_script_externo():
    """O JS foi extraído; o template deve injetar os dados e apontar para ele."""
    html = _template()
    assert 'id="escala-data"' in html, (
        "o template deve injetar os dados da escala em #escala-data"
    )
    assert "/static/escala.js" in html, (
        "o template deve carregar o script externo /static/escala.js"
    )
    js = _script()
    assert "DADOS_ESCALA" in js, (
        "o script externo deve ler os dados injetados pelo template"
    )


def test_escala_destaca_equipes_do_usuario():
    """A escala deve deixar claro quais equipes incluem o usuário logado."""
    html = _template()
    js = _script()

    for elem in ('id="btnMyTeams"', 'Minhas equipes', 'Sua equipe'):
        assert elem in html, f"marcador ausente no template: {elem}"

    for trecho in (
        "computeMyTeams",
        "isMyTeam",
        "MY_TEAMS",
        "my-team-badge",
        "my-team-filter",
        "my-team-pill",
        "my-team-chip-tag",
        "btnMyTeams",
    ):
        assert trecho in js, f"marcador ausente no script: {trecho}"

    assert "chip.classList.add('my-team')" in js, (
        "os blocos da grade devem receber classe quando a equipe é do usuário"
    )
    assert "card.classList.add('my-team')" in js, (
        "os cards de equipe devem receber classe quando incluem o usuário"
    )


def test_nome_da_equipe_nao_quebra_em_linhas():
    """Nomes como `Estr\\nutur\\na` devem virar `Estrutura` em uma linha só."""
    html = _template()
    js = _script()

    m = re.search(r"function textoNomeEquipe\(valor\)\s*\{([^}]*)\}", js)
    assert m, "textoNomeEquipe() não encontrada em static/escala.js"
    corpo = m.group(1)
    assert r"/(\\r)?\\n/g" in corpo, "a função deve remover '\\n' literais do nome"
    assert "'\\n'" not in corpo and "'\\r'" not in corpo, (
        "a função não deve converter '\\n' em quebra de linha real"
    )
    assert "textoNomeEquipe(t.name)" in js
    assert "textoNomeEquipe(team.name)" in js

    bloco = re.search(r"\.team-name\s*\{([^}]*)\}", html)
    assert bloco, "CSS .team-name não encontrado no template"
    css = bloco.group(1)
    assert "white-space:nowrap" in css
    assert "text-overflow:ellipsis" in css
    assert "pre-line" not in css
    assert "overflow-wrap:anywhere" not in css


def test_escala_template_tem_ajustes_mobile():
    html = _template()
    assert "max-height:calc(100dvh - 40px)" in html
    assert "@media (max-width:640px)" in html
    assert "grid-template-columns:1fr;" in html
    assert 'style="min-width:0;flex:1 1 220px;"' in html
    assert "var(--bottombar-h" in html
