"""Etiquetas por área: escopo, herança "Geral" e permissões."""

from sqlalchemy import create_engine, text

import database
import projects_db
from database import Member, get_or_create_user
from models_projects import SpaceMember


def _login(client, sub, email, nome=""):
    import main as mm
    user = get_or_create_user(sub, email, nome)
    client.cookies.set("user_session", mm._make_user_session_token(user.id))
    return user


def _espaco(client, slug, nome):
    resp = client.post(f"/api/workspace/{slug}/spaces", json={"name": nome})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _etiqueta(client, slug, nome, space_id=None):
    corpo = {"name": nome}
    if space_id is not None:
        corpo["space_id"] = space_id
    return client.post(f"/api/workspace/{slug}/labels", json=corpo)


def _projeto(client, slug, nome, space_id=None):
    corpo = {"name": nome}
    if space_id is not None:
        corpo["space_id"] = space_id
    resp = client.post(f"/api/workspace/{slug}/projects", json=corpo)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _tarefa(client, slug, project_id):
    resp = client.post(
        f"/api/workspace/{slug}/projects/{project_id}/tasks", json={"title": "Tarefa"}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


class TestEscopoPorArea:
    def test_etiquetas_de_area_nao_vazam_para_outra(self, client, workspace, members):
        area_a = _espaco(client, workspace.slug, "Aviônica")
        area_b = _espaco(client, workspace.slug, "Estruturas")
        assert _etiqueta(client, workspace.slug, "Revisão A", area_a["id"]).status_code == 200
        assert _etiqueta(client, workspace.slug, "Revisão B", area_b["id"]).status_code == 200
        assert _etiqueta(client, workspace.slug, "Legado").status_code == 200

        da_a = client.get(
            f"/api/workspace/{workspace.slug}/labels?space_id={area_a['id']}"
        ).json()
        da_b = client.get(
            f"/api/workspace/{workspace.slug}/labels?space_id={area_b['id']}"
        ).json()
        geral = client.get(f"/api/workspace/{workspace.slug}/labels").json()

        assert {l["name"] for l in da_a} == {"Revisão A", "Legado"}
        assert {l["name"] for l in da_b} == {"Revisão B", "Legado"}
        assert {l["name"] for l in geral} == {"Legado"}

    def test_mesmo_nome_em_areas_diferentes(self, client, workspace, members):
        area_a = _espaco(client, workspace.slug, "Aviônica")
        area_b = _espaco(client, workspace.slug, "Estruturas")
        primeira = _etiqueta(client, workspace.slug, "BUG", area_a["id"])
        segunda = _etiqueta(client, workspace.slug, "BUG", area_b["id"])
        repetida = _etiqueta(client, workspace.slug, "BUG", area_a["id"])
        assert primeira.status_code == 200
        assert segunda.status_code == 200
        assert repetida.status_code == 400

    def test_projeto_somente_ve_etiquetas_da_sua_area_e_gerais(self, client, workspace, members):
        area_a = _espaco(client, workspace.slug, "Aviônica")
        area_b = _espaco(client, workspace.slug, "Estruturas")
        _etiqueta(client, workspace.slug, "Só A", area_a["id"])
        _etiqueta(client, workspace.slug, "Só B", area_b["id"])
        _etiqueta(client, workspace.slug, "Geral antiga")
        projeto_a = _projeto(client, workspace.slug, "P A", area_a["id"])
        projeto_b = _projeto(client, workspace.slug, "P B", area_b["id"])
        projeto_geral = _projeto(client, workspace.slug, "P Geral")

        nomes_a = {
            l["name"] for l in client.get(
                f"/api/workspace/{workspace.slug}/projects/{projeto_a['id']}"
            ).json()["labels"]
        }
        nomes_b = {
            l["name"] for l in client.get(
                f"/api/workspace/{workspace.slug}/projects/{projeto_b['id']}"
            ).json()["labels"]
        }
        nomes_geral = {
            l["name"] for l in client.get(
                f"/api/workspace/{workspace.slug}/projects/{projeto_geral['id']}"
            ).json()["labels"]
        }

        assert nomes_a == {"Só A", "Geral antiga"}
        assert nomes_b == {"Só B", "Geral antiga"}
        assert nomes_geral == {"Geral antiga"}

    def test_tarefa_rejeita_etiqueta_de_outra_area(self, client, workspace, members):
        area_a = _espaco(client, workspace.slug, "Aviônica")
        area_b = _espaco(client, workspace.slug, "Estruturas")
        etiqueta_a = _etiqueta(client, workspace.slug, "Da A", area_a["id"]).json()
        etiqueta_b = _etiqueta(client, workspace.slug, "Da B", area_b["id"]).json()
        tarefa = _tarefa(client, workspace.slug, _projeto(client, workspace.slug, "P", area_a["id"])["id"])

        recusado = client.put(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/labels",
            json={"label_ids": [etiqueta_b["id"]]},
        )
        assert recusado.status_code == 400
        aceito = client.put(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/labels",
            json={"label_ids": [etiqueta_a["id"]]},
        )
        assert aceito.status_code == 200
        assert [l["id"] for l in aceito.json()["labels"]] == [etiqueta_a["id"]]

    def test_apagar_area_desassocia_etiquetas_sem_perder_vinculos(self, client, workspace, members):
        area = _espaco(client, workspace.slug, "Aviônica")
        etiqueta = _etiqueta(client, workspace.slug, "Da área", area["id"]).json()
        projeto = _projeto(client, workspace.slug, "P", area["id"])
        tarefa = _tarefa(client, workspace.slug, projeto["id"])
        client.put(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/labels",
            json={"label_ids": [etiqueta["id"]]},
        )

        assert client.delete(f"/api/workspace/{workspace.slug}/spaces/{area['id']}").status_code == 200
        assert projects_db.get_label(etiqueta["id"], workspace.id)["space_id"] is None
        detalhe = client.get(f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}").json()
        assert [l["id"] for l in detalhe["labels"]] == [etiqueta["id"]]


class TestPermissaoPorArea:
    def _preparar(self, client, workspace, session, papel):
        espaco = _espaco(client, workspace.slug, "Aviônica")
        membro = session.query(Member).filter_by(workspace_id=workspace.id, name="Alice").first()
        user = _login(client, f"sub-{papel}", f"{papel}@exemplo.com", papel.title())
        membro.user_id = user.id
        session.add(SpaceMember(
            space_id=espaco["id"], member_id=membro.id,
            role=papel, is_lead=papel == "manager",
        ))
        session.commit()
        return espaco

    def test_gerente_da_area_gerencia_etiquetas(self, client, workspace, members, session):
        espaco = self._preparar(client, workspace, session, "manager")
        permissao = client.get(
            f"/api/workspace/{workspace.slug}/labels/permissoes?space_id={espaco['id']}"
        ).json()
        assert permissao["pode_gerenciar"] is True

        criada = _etiqueta(client, workspace.slug, "Pela gerente", espaco["id"])
        assert criada.status_code == 200
        etiqueta = criada.json()
        assert client.patch(
            f"/api/workspace/{workspace.slug}/labels/{etiqueta['id']}",
            json={"name": "Renomeada"},
        ).status_code == 200
        assert client.delete(
            f"/api/workspace/{workspace.slug}/labels/{etiqueta['id']}"
        ).status_code == 200

    def test_membro_comum_nao_gerencia_etiquetas(self, client, workspace, members, session):
        espaco = self._preparar(client, workspace, session, "member")
        permissao = client.get(
            f"/api/workspace/{workspace.slug}/labels/permissoes?space_id={espaco['id']}"
        ).json()
        assert permissao["pode_gerenciar"] is False
        assert _etiqueta(client, workspace.slug, "Proibida", espaco["id"]).status_code == 403

    def test_gerente_nao_gerencia_etiqueta_de_outra_area(self, client, workspace, members, session):
        self._preparar(client, workspace, session, "manager")
        # A outra área e sua etiqueta são criadas antes do login, como administrador.
        client.cookies.clear()
        outra_area = _espaco(client, workspace.slug, "Estruturas")
        etiqueta = _etiqueta(client, workspace.slug, "De outra área", outra_area["id"]).json()
        _login(client, "sub-manager", "manager@exemplo.com", "Manager")

        assert client.patch(
            f"/api/workspace/{workspace.slug}/labels/{etiqueta['id']}",
            json={"name": "Invasão"},
        ).status_code == 403
        assert client.delete(
            f"/api/workspace/{workspace.slug}/labels/{etiqueta['id']}"
        ).status_code == 403


def test_migracao_antiga_preserva_vinculos_e_vira_geral(tmp_path):
    url = f"sqlite:///{tmp_path / 'labels_legadas.db'}"
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE workspaces (id INTEGER PRIMARY KEY, name VARCHAR NOT NULL)"))
        conn.execute(text("CREATE TABLE spaces (id INTEGER PRIMARY KEY, workspace_id INTEGER NOT NULL)"))
        conn.execute(text("CREATE TABLE labels ("
                          "id INTEGER PRIMARY KEY, workspace_id INTEGER NOT NULL, "
                          "name VARCHAR NOT NULL, color VARCHAR NOT NULL, created_at VARCHAR NOT NULL, "
                          "CONSTRAINT uq_labels_workspace_name UNIQUE (workspace_id, name))"))
        conn.execute(text("CREATE TABLE task_labels ("
                          "id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL, label_id INTEGER NOT NULL)"))
        conn.execute(text("INSERT INTO workspaces VALUES (1, 'ws')"))
        conn.execute(text("INSERT INTO labels VALUES (7, 1, 'Bug', '#ff0000', '2026-01-01')"))
        conn.execute(text("INSERT INTO task_labels VALUES (3, 9, 7)"))

    database._migrar_labels_por_area(engine)

    with engine.connect() as conn:
        colunas = [r[1] for r in conn.execute(text("PRAGMA table_info(labels)"))]
        label = dict(conn.execute(text("SELECT * FROM labels")).mappings().one())
        vinculo = conn.execute(text("SELECT task_id, label_id FROM task_labels")).one()
    assert "space_id" in colunas
    assert label["space_id"] is None
    assert tuple(vinculo) == (9, 7)

    database._migrar_labels_por_area(engine)
