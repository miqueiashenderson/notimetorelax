import re
from pathlib import Path

import projects_db
from database import Workspace

ROOT = Path(__file__).resolve().parents[1]


def _initial_id(html):
    match = re.search(r'"initial_project_id":\s*(null|\d+)', html)
    assert match, "initial_project_id não foi injetado no template"
    return match.group(1)


def _pagina(client, workspace, projeto=None):
    url = f"/workspace/{workspace.slug}/projetos"
    if projeto is not None:
        url += f"?projeto={projeto}"
    resposta = client.get(url)
    assert resposta.status_code == 200
    return resposta.text


def test_sem_parametro_mostra_escolha_de_area(client, workspace, members):
    html = _pagina(client, workspace)

    assert _initial_id(html) == "null"
    assert 'id="view-escolha-area"' in html
    assert 'id="areaPicker"' in html
    assert "Escolha uma área para começar" in html
    assert 'id="btnVerProjetos"' in html
    assert 'id="view-escolha-projeto"' in html
    assert 'id="projectPicker"' in html
    assert "hidden" in re.search(r'<button[^>]*id="btnVerProjetos"[^>]*>', html).group(0)


def test_parametro_valido_abre_projeto(client, workspace, members):
    projeto = projects_db.create_project(workspace.id, "Telemetria")

    html = _pagina(client, workspace, projeto["id"])

    assert _initial_id(html) == str(projeto["id"])


def test_parametro_de_outro_workspace_e_ignorado(client, workspace, session, members):
    outro = Workspace(slug="outro", name="Outro workspace")
    session.add(outro)
    session.commit()
    session.refresh(outro)
    projeto = projects_db.create_project(outro.id, "Projeto alheio")

    html = _pagina(client, workspace, projeto["id"])

    assert _initial_id(html) == "null"


def test_parametro_invalido_e_ignorado(client, workspace, members):
    html = _pagina(client, workspace, "nao-e-numero")

    assert _initial_id(html) == "null"


def test_projeto_arquivado_e_ignorado(client, workspace, members):
    projeto = projects_db.create_project(workspace.id, "Antigo")
    projects_db.update_project(projeto["id"], workspace.id, {"archived": True})

    html = _pagina(client, workspace, projeto["id"])

    assert _initial_id(html) == "null"


def test_selecao_e_apenas_navegacao_sem_vinculo_de_membro():
    js = (ROOT / "static" / "projetos.js").read_text()

    funcao = re.search(r"function selecionarProjeto\(id\) \{(.*?)\n\}", js, re.S)
    assert funcao, "selecionarProjeto() não encontrada"
    corpo = funcao.group(1)
    assert "salvarPreferenciaProjeto(id)" in corpo
    assert "atualizarUrlProjeto(id)" in corpo
    assert "mostrarSecoesProjeto();" in corpo
    assert "/members" not in corpo

    secoes = re.search(r"function mostrarSecoesProjeto\(\) \{(.*?)\n\}", js, re.S)
    assert secoes, "mostrarSecoesProjeto() não encontrada"
    assert "$('view-escolha-area')" in secoes.group(1)
    assert "$('view-escolha-projeto')" in secoes.group(1)
    assert "secao.hidden = (v !== VIEW)" in secoes.group(1)

    assert "PROJECTS[0]" not in js
    assert "function renderTelaEscolhaArea()" in js
    assert "function renderTelaEscolhaProjetos(espaco)" in js
    assert "function telaInicial()" in js
    assert "function areaAtual()" in js
    assert "ver.hidden = !areaAtual();" in js
    assert "telaInicial();" in re.search(r"function init\(\) \{(.*?)\n\}", js, re.S).group(1)
    assert "parahysas:projeto:" in js


def test_tela_de_escolha_no_mobile():
    js = (ROOT / "static" / "projetos.js").read_text()
    html = (ROOT / "templates" / "projetos.html").read_text()

    assert "@media (max-width:768px){.area-picker{grid-template-columns:1fr;}}" in html
    assert ".main-app.sem-projeto .tabs" in html
    assert "app.classList.add('sem-projeto')" in js

    # O hambúrguer continua disponível no mobile para abrir a árvore de áreas.
    assert ".mobile-menu-btn{display:inline-flex;}" in html
    assert "sem-projeto .mobile-menu-btn" not in html
