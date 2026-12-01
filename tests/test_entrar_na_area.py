import re
from pathlib import Path

from database import Member, Workspace, get_or_create_user
from models_projects import ProjectMember, SpaceMember
import main as mm
import projects_db

ROOT = Path(__file__).resolve().parents[1]


def _login(client, user):
    client.cookies.set("user_session", mm._make_user_session_token(user.id))


def _membro_do_usuario(session, workspace, user, nome="Membro Atual"):
    user_id = user.id if user else None
    membro = Member(
        workspace_id=workspace.id,
        name=nome,
        course="CC",
        schedule="[]",
        color="#3ddbd9",
        user_id=user_id,
    )
    session.add(membro)
    session.commit()
    session.refresh(membro)
    return membro


def test_usuario_entra_na_area_como_membro(client, workspace, session):
    espaco = projects_db.create_space(workspace.id, "Aero")
    user = get_or_create_user("sub-entrar-1", "entrar1@example.com", "Membro Atual")
    membro = _membro_do_usuario(session, workspace, user)
    _login(client, user)

    resp = client.post(f"/api/workspace/{workspace.slug}/spaces/{espaco['id']}/members/eu")

    assert resp.status_code == 200
    assert resp.json()["member_id"] == membro.id
    assert resp.json()["role"] == "member"
    assert resp.json()["ja_era_membro"] is False
    vinculos = session.query(SpaceMember).filter_by(space_id=espaco["id"]).all()
    assert len(vinculos) == 1
    assert vinculos[0].member_id == membro.id
    assert vinculos[0].role == "member"


def test_entrar_na_area_e_idempotente_e_nao_rebaixa_gestor(client, workspace, session):
    espaco = projects_db.create_space(workspace.id, "Aero")
    user = get_or_create_user("sub-entrar-2", "entrar2@example.com", "Gestor")
    membro = _membro_do_usuario(session, workspace, user)
    projects_db.add_space_member(espaco["id"], workspace.id, membro.id, role="manager")
    _login(client, user)

    primeira = client.post(f"/api/workspace/{workspace.slug}/spaces/{espaco['id']}/members/eu")
    segunda = client.post(f"/api/workspace/{workspace.slug}/spaces/{espaco['id']}/members/eu")

    assert primeira.status_code == 200
    assert segunda.status_code == 200
    assert primeira.json()["ja_era_membro"] is True
    assert segunda.json()["role"] == "manager"
    vinculos = session.query(SpaceMember).filter_by(space_id=espaco["id"]).all()
    assert len(vinculos) == 1
    assert vinculos[0].role == "manager"


def test_corpo_da_requisicao_nao_escolhe_membro_nem_papel(client, workspace, session):
    espaco = projects_db.create_space(workspace.id, "Aero")
    user = get_or_create_user("sub-entrar-3", "entrar3@example.com", "Eu")
    membro = _membro_do_usuario(session, workspace, user)
    outro = _membro_do_usuario(session, workspace, user=None, nome="Outro")
    _login(client, user)

    resp = client.post(
        f"/api/workspace/{workspace.slug}/spaces/{espaco['id']}/members/eu",
        json={"member_id": outro.id, "role": "manager", "is_lead": True},
    )

    assert resp.status_code == 200
    assert resp.json()["member_id"] == membro.id
    assert resp.json()["role"] == "member"
    vinculos = session.query(SpaceMember).filter_by(space_id=espaco["id"]).all()
    assert [v.member_id for v in vinculos] == [membro.id]


def test_usuario_sem_membro_no_workspace_recebe_erro(client, workspace, session):
    espaco = projects_db.create_space(workspace.id, "Aero")
    user = get_or_create_user("sub-entrar-4", "entrar4@example.com", "Sem membro")
    _login(client, user)

    resp = client.post(f"/api/workspace/{workspace.slug}/spaces/{espaco['id']}/members/eu")

    assert resp.status_code == 400
    assert "membro" in resp.json()["erro"].lower()
    assert session.query(SpaceMember).filter_by(space_id=espaco["id"]).count() == 0


def test_sem_login_nao_entra_na_area(client, workspace):
    espaco = projects_db.create_space(workspace.id, "Aero")

    resp = client.post(f"/api/workspace/{workspace.slug}/spaces/{espaco['id']}/members/eu")

    assert resp.status_code == 401
    assert "login" in resp.json()["erro"].lower()


def test_area_de_outro_workspace_e_recusada(client, workspace, session):
    espaco = projects_db.create_space(workspace.id, "Aero")
    user = get_or_create_user("sub-entrar-5", "entrar5@example.com", "Eu")
    _membro_do_usuario(session, workspace, user)
    outro_ws = Workspace(slug="outro-entrar", name="Outro workspace")
    session.add(outro_ws)
    session.commit()
    session.refresh(outro_ws)
    espaco_alheio = projects_db.create_space(outro_ws.id, "Alheia")
    _login(client, user)

    resp = client.post(f"/api/workspace/{workspace.slug}/spaces/{espaco_alheio['id']}/members/eu")

    assert resp.status_code == 400
    assert resp.json()["erro"] == "Área não encontrada."
    assert session.query(SpaceMember).filter_by(space_id=espaco["id"]).count() == 0


def test_usuario_so_pode_se_cadastrar_em_uma_area(client, workspace, session):
    primeira = projects_db.create_space(workspace.id, "Primeira")
    segunda = projects_db.create_space(workspace.id, "Segunda")
    user = get_or_create_user("sub-entrar-8", "entrar8@example.com", "Eu")
    membro = _membro_do_usuario(session, workspace, user)
    _login(client, user)

    autorizada = client.post(f"/api/workspace/{workspace.slug}/spaces/{primeira['id']}/members/eu")
    recusada = client.post(f"/api/workspace/{workspace.slug}/spaces/{segunda['id']}/members/eu")

    assert autorizada.status_code == 200
    assert recusada.status_code == 400
    assert "Primeira" in recusada.json()["erro"]
    vinculos = session.query(SpaceMember).filter_by(member_id=membro.id).all()
    assert [v.space_id for v in vinculos] == [primeira["id"]]


def test_continua_na_mesma_area_sem_erro(client, workspace, session):
    espaco = projects_db.create_space(workspace.id, "Unica")
    user = get_or_create_user("sub-entrar-9", "entrar9@example.com", "Eu")
    _membro_do_usuario(session, workspace, user)
    _login(client, user)
    client.post(f"/api/workspace/{workspace.slug}/spaces/{espaco['id']}/members/eu")

    resp = client.post(f"/api/workspace/{workspace.slug}/spaces/{espaco['id']}/members/eu")

    assert resp.status_code == 200
    assert resp.json()["ja_era_membro"] is True


def test_area_arquivada_nao_aceita_cadastro(client, workspace, session):
    espaco = projects_db.create_space(workspace.id, "Antiga")
    projects_db.update_space(espaco["id"], workspace.id, {"archived": True})
    user = get_or_create_user("sub-entrar-7", "entrar7@example.com", "Eu")
    _membro_do_usuario(session, workspace, user)
    _login(client, user)

    resp = client.post(f"/api/workspace/{workspace.slug}/spaces/{espaco['id']}/members/eu")

    assert resp.status_code == 400
    assert resp.json()["erro"] == "Área não encontrada."
    assert session.query(SpaceMember).filter_by(space_id=espaco["id"]).count() == 0


def test_entrar_na_area_vincula_projetos_existentes(client, workspace, session):
    espaco = projects_db.create_space(workspace.id, "Aero")
    projeto = projects_db.create_project(workspace.id, "Teste", space_id=espaco["id"])
    user = get_or_create_user("sub-entrar-6", "entrar6@example.com", "Eu")
    membro = _membro_do_usuario(session, workspace, user)
    _login(client, user)

    resp = client.post(f"/api/workspace/{workspace.slug}/spaces/{espaco['id']}/members/eu")

    assert resp.status_code == 200
    projeto_membro = session.query(ProjectMember).filter_by(
        project_id=projeto["id"], member_id=membro.id
    ).first()
    assert projeto_membro is not None
    assert projeto_membro.role == "member"


def test_botao_de_entrar_na_area_usa_apenas_o_usuario_atual():
    js = (ROOT / "static" / "projetos.js").read_text()
    html = (ROOT / "templates" / "projetos.html").read_text()

    assert "data-entrar-area=" in js
    assert "/members/eu" in js
    assert "function souMembroDaArea(espaco)" in js
    assert "function areaDoUsuario()" in js
    assert "espaco.id && !areaDoUsuario()" in js
    assert "function entrarNaArea(spaceId)" in js
    assert '<span class="area-picker-ja">' in js
    assert "Você já está nesta área" in js
    assert "Você está em outra área" in js
    assert ".area-picker-join" in html
    assert ".area-picker-ja" in html

    chamada = re.search(r"api\(base\(\) \+ '/spaces/' \+ spaceId \+ '/members/eu', \{(.*?)\}\)", js, re.S)
    assert chamada
    assert "body:" not in chamada.group(1)

    assert "projetos.length === 1" in js
    assert "selecionarProjeto(projetos[0].id)" in js
    assert "renderTelaEscolhaProjetos(espaco)" in js
