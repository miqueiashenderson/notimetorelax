import json

import pytest

import projects_db
from database import add_member, add_team_member, create_team, get_or_create_user


def _login(client, sub, email, name=""):
    import main as mm
    user = get_or_create_user(sub, email, name)
    client.cookies.set("user_session", mm._make_user_session_token(user.id))
    return user


def _projeto(client, slug, nome="Projeto teste"):
    resp = client.post(
        f"/api/workspace/{slug}/projects", json={"name": nome, "description": "desc"}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _colunas(client, slug, project_id):
    resp = client.get(f"/api/workspace/{slug}/projects/{project_id}")
    assert resp.status_code == 200
    return resp.json()["columns"]


def _criar_tarefa(client, slug, project_id, **kwargs):
    payload = {"title": "Tarefa"}
    payload.update(kwargs)
    resp = client.post(
        f"/api/workspace/{slug}/projects/{project_id}/tasks", json=payload
    )
    return resp


class TestProjetosPage:
    def test_page_renders_sem_login_no_modo_demo(self, client, workspace, members):
        resp = client.get(f"/workspace/{workspace.slug}/projetos")
        assert resp.status_code == 200
        assert "Projetos" in resp.text
        assert "projetos-data" in resp.text
        assert "/static/projetos.js" in resp.text

    def test_page_workspace_inexistente(self, client):
        resp = client.get("/workspace/nope/projetos")
        assert resp.status_code == 200
        assert "não encontrado" in resp.text.lower()

    def test_page_redireciona_com_senha(self, client, workspace_with_password):
        resp = client.get(
            f"/workspace/{workspace_with_password.slug}/projetos", follow_redirects=False
        )
        assert resp.status_code == 302
        assert "/login" in resp.headers["location"]

    def test_dashboard_e_escala_tem_link_projetos(self, client, workspace, members):
        for url in (f"/workspace/{workspace.slug}", f"/workspace/{workspace.slug}/escala"):
            resp = client.get(url)
            assert resp.status_code == 200
            assert f"/workspace/{workspace.slug}/projetos" in resp.text


class TestProjetosCRUD:
    def test_cria_projeto_com_colunas_padrao(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        assert projeto["name"] == "Projeto teste"
        nomes = [c["name"] for c in projeto["columns"]]
        assert nomes == ["A fazer", "Em andamento", "Revisão", "Concluído"]
        assert projeto["columns"][-1]["is_done"] is True

    def test_lista_projetos_com_contagens(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        colunas = _colunas(client, workspace.slug, projeto["id"])
        _criar_tarefa(client, workspace.slug, projeto["id"], title="A", column_id=colunas[0]["id"])
        _criar_tarefa(client, workspace.slug, projeto["id"], title="B", column_id=colunas[-1]["id"])
        resp = client.get(f"/api/workspace/{workspace.slug}/projects")
        assert resp.status_code == 200
        dados = resp.json()
        assert len(dados) == 1
        assert dados[0]["task_count"] == 2
        assert dados[0]["done_count"] == 1
        assert dados[0]["open_count"] == 1

    def test_atualiza_e_arquiva_projeto(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        resp = client.patch(
            f"/api/workspace/{workspace.slug}/projects/{projeto['id']}",
            json={"name": "Renomeado", "archived": True},
        )
        assert resp.status_code == 200
        assert resp.json()["name"] == "Renomeado"
        assert resp.json()["archived_at"]
        lista = client.get(f"/api/workspace/{workspace.slug}/projects").json()
        assert lista == []

    def test_apaga_projeto_em_cascata(self, client, workspace, members, session):
        projeto = _projeto(client, workspace.slug)
        colunas = _colunas(client, workspace.slug, projeto["id"])
        tarefa = _criar_tarefa(
            client, workspace.slug, projeto["id"], title="Some", column_id=colunas[0]["id"]
        ).json()
        client.post(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/comments",
            json={"body": "oi"},
        )
        resp = client.delete(f"/api/workspace/{workspace.slug}/projects/{projeto['id']}")
        assert resp.status_code == 200
        assert client.get(f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}").status_code == 404

    def test_projeto_inexistente_404(self, client, workspace):
        resp = client.get(f"/api/workspace/{workspace.slug}/projects/9999")
        assert resp.status_code == 404


class TestTarefas:
    def test_cria_tarefa_no_board_e_no_backlog(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        colunas = _colunas(client, workspace.slug, projeto["id"])
        no_board = _criar_tarefa(
            client, workspace.slug, projeto["id"], title="Board", column_id=colunas[0]["id"]
        )
        no_backlog = _criar_tarefa(client, workspace.slug, projeto["id"], title="Backlog")
        assert no_board.status_code == 200
        assert no_board.json()["column_id"] == colunas[0]["id"]
        assert no_backlog.json()["column_id"] is None

        board = client.get(
            f"/api/workspace/{workspace.slug}/projects/{projeto['id']}/board"
        ).json()
        assert [t["title"] for c in board["columns"] for t in c["tasks"]] == ["Board"]
        backlog = client.get(
            f"/api/workspace/{workspace.slug}/projects/{projeto['id']}/backlog"
        ).json()
        assert [t["title"] for t in backlog["tasks"]] == ["Backlog"]

    def test_titulo_obrigatorio(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        resp = _criar_tarefa(client, workspace.slug, projeto["id"], title="   ")
        assert resp.status_code == 400

    def test_responsavel_xor(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        time = create_team(workspace.id, "Equipe A")
        resp = _criar_tarefa(
            client, workspace.slug, projeto["id"],
            assignee_member_id=members[0].id, assignee_team_id=time.id,
        )
        assert resp.status_code == 400
        assert "pessoa ou uma equipe" in resp.json()["erro"]

    def test_responsavel_pessoa_ou_equipe(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        time = create_team(workspace.id, "Equipe A")
        add_team_member(time.id, members[0].id)
        pessoa = _criar_tarefa(
            client, workspace.slug, projeto["id"], assignee_member_id=members[0].id
        ).json()
        equipe = _criar_tarefa(
            client, workspace.slug, projeto["id"], assignee_team_id=time.id
        ).json()
        assert pessoa["assignee"]["type"] == "member"
        assert equipe["assignee"]["type"] == "team"

    def test_multiplos_responsaveis_criacao(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        resp = _criar_tarefa(
            client, workspace.slug, projeto["id"],
            title="Tarefa compartilhada",
            assignee_member_ids=[members[0].id, members[1].id],
        )
        assert resp.status_code == 200, resp.text
        dados = resp.json()
        assert set(dados["assignee_member_ids"]) == {members[0].id, members[1].id}
        assert [a["name"] for a in dados["assignees"]] == ["Alice", "Bob"]
        assert dados["assignee"]["name"] == "Alice"
        assert dados["assignee_member_id"] == members[0].id
        assert dados["assignee_team_id"] is None

    def test_multiplos_responsaveis_atualizacao(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        tarefa = _criar_tarefa(
            client, workspace.slug, projeto["id"],
            assignee_member_id=members[0].id,
        ).json()
        atualizada = client.patch(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}",
            json={
                "title": tarefa["title"],
                "assignee_member_ids": [members[1].id, members[0].id],
                "version": tarefa["version"],
            },
        )
        assert atualizada.status_code == 200, atualizada.text
        dados = atualizada.json()
        assert set(dados["assignee_member_ids"]) == {members[0].id, members[1].id}
        assert dados["assignee_member_id"] == members[1].id

        limpa = client.patch(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}",
            json={
                "title": dados["title"],
                "assignee_member_ids": [],
                "version": dados["version"],
            },
        )
        assert limpa.status_code == 200, limpa.text
        assert limpa.json()["assignees"] == []
        assert limpa.json()["assignee"] is None

    def test_multiplos_responsaveis_filtro(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        _criar_tarefa(
            client, workspace.slug, projeto["id"],
            title="Ambos",
            assignee_member_ids=[members[0].id, members[1].id],
        )
        _criar_tarefa(
            client, workspace.slug, projeto["id"],
            title="Só Alice",
            assignee_member_id=members[0].id,
        )
        _criar_tarefa(client, workspace.slug, projeto["id"], title="Sem responsável")

        base = f"/api/workspace/{workspace.slug}/projects/{projeto['id']}/backlog"
        por_bob = client.get(
            base, params={"assignee_type": "member", "assignee_id": members[1].id}
        ).json()
        assert [t["title"] for t in por_bob["tasks"]] == ["Ambos"]

        por_alice = client.get(
            base, params={"assignee_type": "member", "assignee_id": members[0].id}
        ).json()
        assert sorted(t["title"] for t in por_alice["tasks"]) == ["Ambos", "Só Alice"]

        sem_responsavel = client.get(
            base, params={"assignee_type": "none"}
        ).json()
        assert [t["title"] for t in sem_responsavel["tasks"]] == ["Sem responsável"]

    def test_multiplos_responsaveis_invalidos(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        resp = _criar_tarefa(
            client, workspace.slug, projeto["id"],
            assignee_member_ids=[members[0].id, 999999],
        )
        assert resp.status_code == 400
        assert "não encontrado" in resp.json()["erro"].lower()

        resp = _criar_tarefa(
            client, workspace.slug, projeto["id"],
            assignee_member_ids="Alice",
        )
        assert resp.status_code == 400

    def test_payload_legado_continua_com_um_responsavel(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        tarefa = _criar_tarefa(
            client, workspace.slug, projeto["id"],
            assignee_member_id=members[0].id,
        ).json()
        assert tarefa["assignee_member_ids"] == [members[0].id]
        assert [a["name"] for a in tarefa["assignees"]] == ["Alice"]

    def test_move_card_e_conclui_na_coluna_final(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        colunas = _colunas(client, workspace.slug, projeto["id"])
        tarefa = _criar_tarefa(
            client, workspace.slug, projeto["id"], title="Mover", column_id=colunas[0]["id"]
        ).json()
        resp = client.post(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/move",
            json={"column_id": colunas[-1]["id"]},
        )
        assert resp.status_code == 200
        assert resp.json()["column_id"] == colunas[-1]["id"]
        assert resp.json()["completed_at"]

    def test_move_para_backlog(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        colunas = _colunas(client, workspace.slug, projeto["id"])
        tarefa = _criar_tarefa(
            client, workspace.slug, projeto["id"], column_id=colunas[0]["id"]
        ).json()
        resp = client.post(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/move",
            json={"column_id": None},
        )
        assert resp.status_code == 200
        assert resp.json()["column_id"] is None

    def test_reordena_com_before_id(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        colunas = _colunas(client, workspace.slug, projeto["id"])
        primeira = _criar_tarefa(
            client, workspace.slug, projeto["id"], title="1", column_id=colunas[0]["id"]
        ).json()
        segunda = _criar_tarefa(
            client, workspace.slug, projeto["id"], title="2", column_id=colunas[0]["id"]
        ).json()
        resp = client.post(
            f"/api/workspace/{workspace.slug}/tasks/{segunda['id']}/move",
            json={"column_id": colunas[0]["id"], "before_id": primeira["id"]},
        )
        assert resp.status_code == 200
        board = client.get(
            f"/api/workspace/{workspace.slug}/projects/{projeto['id']}/board"
        ).json()
        titulos = [t["title"] for t in board["columns"][0]["tasks"]]
        assert titulos == ["2", "1"]

    def test_version_conflitante(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        tarefa = _criar_tarefa(client, workspace.slug, projeto["id"]).json()
        resp = client.patch(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}",
            json={"title": "Nova", "version": 999},
        )
        assert resp.status_code == 409
        assert resp.json()["conflict"] is True

    def test_subtarefa_aparece_no_detalhe_e_nao_permite_ciclo(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        pai = _criar_tarefa(client, workspace.slug, projeto["id"], title="Tarefa principal").json()
        filha = _criar_tarefa(
            client, workspace.slug, projeto["id"], title="Subtarefa", parent_task_id=pai["id"]
        ).json()
        assert filha["parent_task_id"] == pai["id"]

        detalhe = client.get(
            f"/api/workspace/{workspace.slug}/tasks/{pai['id']}"
        ).json()
        assert detalhe["subtasks_total"] == 1
        assert detalhe["subtasks"][0]["id"] == filha["id"]

        ciclo = client.patch(
            f"/api/workspace/{workspace.slug}/tasks/{pai['id']}",
            json={"parent_task_id": filha["id"], "version": pai["version"]},
        )
        assert ciclo.status_code == 400
        assert "ciclo" in ciclo.json()["erro"]

    def test_atualiza_tarefas_em_lote(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        colunas = _colunas(client, workspace.slug, projeto["id"])
        primeira = _criar_tarefa(
            client, workspace.slug, projeto["id"], title="Uma", column_id=colunas[0]["id"]
        ).json()
        segunda = _criar_tarefa(
            client, workspace.slug, projeto["id"], title="Duas", column_id=colunas[0]["id"]
        ).json()
        resposta = client.post(
            f"/api/workspace/{workspace.slug}/tasks/bulk-update",
            json={
                "task_ids": [primeira["id"], segunda["id"]],
                "changes": {"priority": "alta", "column_id": colunas[1]["id"]},
            },
        )
        assert resposta.status_code == 200
        assert resposta.json()["updated"] == [primeira["id"], segunda["id"]]
        for tarefa in (primeira, segunda):
            atual = client.get(
                f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}"
            ).json()
            assert atual["priority"] == "alta"
            assert atual["column_id"] == colunas[1]["id"]

    def test_inicia_lista_e_para_tempo_da_tarefa(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        usuario = _login(client, "sub-time", "time@example.com", "Tempo")
        tarefa = _criar_tarefa(client, workspace.slug, projeto["id"], title="Cronometrar").json()
        inicio = client.post(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/time/start",
            json={"description": "Implementação"},
        )
        assert inicio.status_code == 200
        assert inicio.json()["user_id"] == usuario.id
        ativo = client.get(f"/api/workspace/{workspace.slug}/time/active")
        assert ativo.status_code == 200
        assert ativo.json()["task_id"] == tarefa["id"]
        duplicado = client.post(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/time/start",
            json={},
        )
        assert duplicado.status_code == 400
        fim = client.post(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/time/stop"
        )
        assert fim.status_code == 200
        assert fim.json()["ended_at"]
        registros = client.get(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/time"
        )
        assert registros.status_code == 200
        assert registros.json()[0]["description"] == "Implementação"

    def test_mencao_em_comentario_gera_notificacao(self, client, workspace, members, session):
        from database import get_or_create_user

        usuario = get_or_create_user("sub-mention", "alice@example.com", "Alice")
        members[0].user_id = usuario.id
        session.commit()
        projeto = _projeto(client, workspace.slug)
        tarefa = _criar_tarefa(client, workspace.slug, projeto["id"], title="Decisão").json()
        comentario = client.post(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/comments",
            json={"body": "@alice, pode revisar?"},
        )
        assert comentario.status_code == 200
        _login(client, "sub-mention", "alice@example.com", "Alice")
        notificacoes = client.get(f"/api/workspace/{workspace.slug}/notifications")
        assert notificacoes.status_code == 200
        assert any(item["type"] == "comment" for item in notificacoes.json())

    def test_apaga_tarefa_limpa_vinculo_da_escala(
        self, client, workspace, members, session
    ):
        from database import add_schedule_entry

        projeto = _projeto(client, workspace.slug)
        tarefa = _criar_tarefa(client, workspace.slug, projeto["id"]).json()
        time = create_team(workspace.id, "Equipe A")
        entrada = add_schedule_entry(workspace.id, time.id, 0, 0, "bloco", task_id=tarefa["id"])
        assert entrada.task_id == tarefa["id"]

        resp = client.delete(f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}")
        assert resp.status_code == 200
        session.expire_all()
        from database import get_schedule_entry
        assert get_schedule_entry(entrada.id).task_id is None


class TestComentariosLinksEChecklist:
    def test_comentario_markdown_sanitizado(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        tarefa = _criar_tarefa(client, workspace.slug, projeto["id"]).json()
        corpo = "**negrito** <script>alert(1)</script> [ok](https://exemplo.com)"
        resp = client.post(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/comments",
            json={"body": corpo},
        )
        assert resp.status_code == 200
        html = resp.json()["body_html"]
        assert "<strong>negrito</strong>" in html
        assert "<script>" not in html
        assert "&lt;script&gt;" in html
        assert 'rel="noopener noreferrer"' in html

    def test_comentario_vazio_rejeitado(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        tarefa = _criar_tarefa(client, workspace.slug, projeto["id"]).json()
        resp = client.post(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/comments",
            json={"body": "   "},
        )
        assert resp.status_code == 400

    def test_link_invalido_rejeitado(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        tarefa = _criar_tarefa(client, workspace.slug, projeto["id"]).json()
        for url in ("javascript:alert(1)", "ftp://x.com", "exemplo.com", "https://"):
            resp = client.post(
                f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/links",
                json={"title": "x", "url": url},
            )
            assert resp.status_code == 400, url

    def test_link_https_aceito_e_listado(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        tarefa = _criar_tarefa(client, workspace.slug, projeto["id"]).json()
        resp = client.post(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/links",
            json={"title": "Docs", "url": "https://exemplo.com/doc"},
        )
        assert resp.status_code == 200
        detalhe = client.get(f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}").json()
        assert detalhe["links"][0]["url"] == "https://exemplo.com/doc"
        assert detalhe["link_count"] == 1

    def test_checklist_cria_marca_e_remove(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        tarefa = _criar_tarefa(client, workspace.slug, projeto["id"]).json()
        item = client.post(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/checklist",
            json={"text": "Passo 1"},
        ).json()
        resp = client.patch(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/checklist/{item['id']}",
            json={"done": True},
        )
        assert resp.json()["done"] is True
        detalhe = client.get(f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}").json()
        assert detalhe["checklist_done"] == 1
        assert detalhe["checklist_total"] == 1
        assert client.delete(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/checklist/{item['id']}"
        ).status_code == 200

    def test_labels_por_tarefa(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        tarefa = _criar_tarefa(client, workspace.slug, projeto["id"]).json()
        label = client.post(
            f"/api/workspace/{workspace.slug}/labels",
            json={"name": "bug", "color": "#ff0000"},
        ).json()
        resp = client.put(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/labels",
            json={"label_ids": [label["id"]]},
        )
        assert resp.status_code == 200
        assert [l["name"] for l in resp.json()["labels"]] == ["bug"]


class TestSprints:
    def test_cria_inicia_e_encerra_sprint(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        sprint = client.post(
            f"/api/workspace/{workspace.slug}/projects/{projeto['id']}/sprints",
            json={"name": "Sprint 1", "goal": "Entregar", "starts_on": "2026-01-01", "ends_on": "2026-01-14"},
        )
        assert sprint.status_code == 200
        sprint_id = sprint.json()["id"]

        tarefa = _criar_tarefa(
            client, workspace.slug, projeto["id"], title="No sprint", sprint_id=sprint_id
        ).json()
        assert tarefa["sprint_id"] == sprint_id

        assert client.post(
            f"/api/workspace/{workspace.slug}/projects/{projeto['id']}/sprints/{sprint_id}/start"
        ).json()["status"] == "active"

        resp = client.post(
            f"/api/workspace/{workspace.slug}/projects/{projeto['id']}/sprints/{sprint_id}/close",
            json={},
        )
        assert resp.status_code == 200
        assert resp.json()["moved_tasks"] == 1
        backlog = client.get(
            f"/api/workspace/{workspace.slug}/projects/{projeto['id']}/backlog"
        ).json()
        assert backlog["tasks"][0]["sprint_id"] is None

    def test_sprint_com_data_invalida(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        resp = client.post(
            f"/api/workspace/{workspace.slug}/projects/{projeto['id']}/sprints",
            json={"name": "Sprint X", "starts_on": "31/12/2026"},
        )
        assert resp.status_code == 400

    def test_board_filtra_por_sprint(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        colunas = _colunas(client, workspace.slug, projeto["id"])
        sprint = client.post(
            f"/api/workspace/{workspace.slug}/projects/{projeto['id']}/sprints",
            json={"name": "S1"},
        ).json()
        _criar_tarefa(
            client, workspace.slug, projeto["id"], title="S1", column_id=colunas[0]["id"],
            sprint_id=sprint["id"],
        )
        _criar_tarefa(
            client, workspace.slug, projeto["id"], title="Fora", column_id=colunas[0]["id"]
        )
        board = client.get(
            f"/api/workspace/{workspace.slug}/projects/{projeto['id']}/board?sprint_id={sprint['id']}"
        ).json()
        assert [t["title"] for t in board["columns"][0]["tasks"]] == ["S1"]


class TestEscalaEMetricas:
    @pytest.fixture(autouse=True)
    def _dono(self, client, workspace, session):
        owner = _login(client, "sub-dono-escala", "dono-escala@x.com", "Dono")
        workspace.owner_id = owner.id
        session.commit()
        return owner

    def test_vincula_bloco_existente_da_escala(self, client, workspace, members):
        from database import add_schedule_entry

        projeto = _projeto(client, workspace.slug)
        tarefa = _criar_tarefa(client, workspace.slug, projeto["id"], title="Aula prática").json()
        time = create_team(workspace.id, "Equipe A")
        entrada = add_schedule_entry(workspace.id, time.id, 1, 3, "bloco")

        resp = client.post(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/schedule",
            json={"entry_id": entrada.id},
        )
        assert resp.status_code == 200
        detalhe = client.get(f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}").json()
        assert detalhe["schedule_entries"][0]["id"] == entrada.id
        assert detalhe["schedule_entries"][0]["team_name"] == "Equipe A"

        assert client.delete(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/schedule/{entrada.id}"
        ).status_code == 200

    def test_cria_bloco_na_escala_pelo_modal(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        tarefa = _criar_tarefa(client, workspace.slug, projeto["id"], title="Estudar").json()
        time = create_team(workspace.id, "Equipe A")
        resp = client.post(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/schedule",
            json={"team_id": time.id, "day": 2, "slot": 5},
        )
        assert resp.status_code == 200
        assert resp.json()["day"] == 2

    def test_bloco_duplicado_rejeitado(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        tarefa = _criar_tarefa(client, workspace.slug, projeto["id"]).json()
        time = create_team(workspace.id, "Equipe A")
        payload = {"team_id": time.id, "day": 2, "slot": 5}
        assert client.post(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/schedule", json=payload
        ).status_code == 200
        assert client.post(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/schedule", json=payload
        ).status_code == 400

    def test_metricas_do_projeto(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        colunas = _colunas(client, workspace.slug, projeto["id"])
        _criar_tarefa(client, workspace.slug, projeto["id"], title="A", column_id=colunas[0]["id"])
        feito = _criar_tarefa(
            client, workspace.slug, projeto["id"], title="B", column_id=colunas[-1]["id"]
        ).json()
        resp = client.get(
            f"/api/workspace/{workspace.slug}/projects/{projeto['id']}/metrics"
        )
        assert resp.status_code == 200
        dados = resp.json()
        assert dados["totals"]["total"] == 2
        assert dados["totals"]["done"] == 1
        assert feito["completed_at"]
        assert len(dados["throughput"]) == 14
        assert dados["by_column"]
        assert len(dados["by_priority"]) == 4
        assert isinstance(dados["cycle_time_days"], (int, float))
        assert len(dados["wip"]) >= 1
        assert "aging" in dados
        assert "deadlines" in dados
        assert "punctuality" in dados
        assert "forecast" in dados
        assert "effort" in dados
        assert "by_label" in dados
        assert "deliveries_by_weekday" in dados
        assert "dependencies" in dados

    def test_atividade_registrada(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        _criar_tarefa(client, workspace.slug, projeto["id"], title="Com histórico")
        resp = client.get(
            f"/api/workspace/{workspace.slug}/projects/{projeto['id']}/activity"
        )
        assert resp.status_code == 200
        acoes = [e["action"] for e in resp.json()]
        assert "project.created" in acoes
        assert "task.created" in acoes


class TestEscalaAutorizacao:
    def _preparar(self, client, workspace, session):
        owner = _login(client, "sub-dono-autz", "dono-autz@x.com", "Dono")
        workspace.owner_id = owner.id
        session.commit()
        time = create_team(workspace.id, "Equipe A")
        projeto = _projeto(client, workspace.slug)
        tarefa = _criar_tarefa(client, workspace.slug, projeto["id"], title="Tarefa").json()
        return time, tarefa

    def test_membro_comum_nao_cria_bloco_pelo_modal(self, client, workspace, session):
        time, tarefa = self._preparar(client, workspace, session)
        comum = _login(client, "sub-comum-autz", "comum-autz@x.com", "Comum")
        add_member(workspace.id, "Comum", "CC", [], user_id=comum.id)
        resp = client.post(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/schedule",
            json={"team_id": time.id, "day": 1, "slot": 1},
        )
        assert resp.status_code == 403

    def test_membro_comum_nao_vincula_bloco_existente(self, client, workspace, session):
        from database import add_schedule_entry

        time, tarefa = self._preparar(client, workspace, session)
        entrada = add_schedule_entry(workspace.id, time.id, 2, 2, "bloco")
        comum = _login(client, "sub-comum-autz", "comum-autz@x.com", "Comum")
        add_member(workspace.id, "Comum", "CC", [], user_id=comum.id)
        resp = client.post(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/schedule",
            json={"entry_id": entrada.id},
        )
        assert resp.status_code == 403

    def test_membro_comum_nao_desvincula_bloco_existente(self, client, workspace, session):
        from database import add_schedule_entry

        time, tarefa = self._preparar(client, workspace, session)
        entrada = add_schedule_entry(
            workspace.id, time.id, 3, 3, "bloco", task_id=tarefa["id"]
        )
        comum = _login(client, "sub-comum-autz", "comum-autz@x.com", "Comum")
        add_member(workspace.id, "Comum", "CC", [], user_id=comum.id)
        resp = client.delete(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/schedule/{entrada.id}"
        )
        assert resp.status_code == 403

    def test_lider_da_equipe_pode_criar_bloco_pelo_modal(self, client, workspace, session):
        time, tarefa = self._preparar(client, workspace, session)
        lider = _login(client, "sub-lider-autz", "lider-autz@x.com", "Líder")
        membro = add_member(workspace.id, "Líder", "CC", [], user_id=lider.id)[0]
        add_team_member(time.id, membro.id, is_leader=True)
        resp = client.post(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/schedule",
            json={"team_id": time.id, "day": 4, "slot": 4},
        )
        assert resp.status_code == 200


class TestFiltrosENotificacoes:
    def test_salva_lista_e_apaga_filtro_do_usuario(self, client, workspace, members):
        _login(client, "sub-filter", "filtro@exemplo.com", "Filtro")
        base_url = f"/api/workspace/{workspace.slug}/filters"
        criado = client.post(
            base_url,
            json={
                "name": "Minhas urgentes",
                "query": {"priority": "urgente", "search": "motor"},
            },
        )
        assert criado.status_code == 200
        filtro = criado.json()
        assert filtro["name"] == "Minhas urgentes"
        assert filtro["query"]["priority"] == "urgente"

        lista = client.get(base_url)
        assert lista.status_code == 200
        assert [item["name"] for item in lista.json()] == ["Minhas urgentes"]

        apagado = client.delete(f"{base_url}/{filtro['id']}")
        assert apagado.status_code == 200
        assert client.get(base_url).json() == []

    def test_filtro_nao_pode_ser_apagado_por_outro_usuario(self, client, workspace, members):
        _login(client, "sub-filter-owner", "owner-filter@exemplo.com", "Dono")
        base_url = f"/api/workspace/{workspace.slug}/filters"
        filtro = client.post(base_url, json={"name": "Privado", "query": {}}).json()
        _login(client, "sub-filter-other", "other-filter@exemplo.com", "Outro")
        resposta = client.delete(f"{base_url}/{filtro['id']}")
        assert resposta.status_code == 404

    def test_notificacoes_sao_privadas_e_podem_ser_marcadas(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        usuario = _login(client, "sub-notification", "notification@exemplo.com", "Notificação")
        tarefa = _criar_tarefa(client, workspace.slug, projeto["id"], title="Aviso").json()
        tarefa_id = tarefa["id"]
        from database import get_engine
        from models_projects import Notification
        from sqlalchemy.orm import Session as Sess

        with Sess(get_engine()) as sess:
            sess.add(Notification(
                workspace_id=workspace.id,
                user_id=usuario.id,
                type="info",
                payload=json.dumps({"task_id": tarefa_id, "message": "Veja esta tarefa."}),
            ))
            sess.commit()

        notificacoes = client.get(f"/api/workspace/{workspace.slug}/notifications")
        assert notificacoes.status_code == 200
        item = notificacoes.json()[0]
        assert item["payload"]["task_id"] == tarefa_id
        marcada = client.post(
            f"/api/workspace/{workspace.slug}/notifications/{item['id']}/read"
        )
        assert marcada.status_code == 200
        assert client.get(f"/api/workspace/{workspace.slug}/notifications").json()[0]["read"] is True
        limpa = client.delete(f"/api/workspace/{workspace.slug}/notifications")
        assert limpa.status_code == 200
        assert client.get(f"/api/workspace/{workspace.slug}/notifications").json() == []

    def test_envia_email_ao_designar_pessoa(self, client, workspace, members, session, monkeypatch):
        from database import get_or_create_user

        usuario = get_or_create_user("sub-assignee-email", "alice@example.com", "Alice")
        members[0].user_id = usuario.id
        session.commit()
        projeto = _projeto(client, workspace.slug)
        enviados = []

        def registrar(recipientes, titulo, descricao, projeto_nome, workspace_url):
            enviados.append((recipientes, titulo, projeto_nome))
            return True

        monkeypatch.setattr(projects_db, "notify_task_assigned", registrar)
        resposta = _criar_tarefa(
            client,
            workspace.slug,
            projeto["id"],
            title="Enviar relatório",
            assignee_member_id=members[0].id,
        )
        assert resposta.status_code == 200
        assert enviados == [(["alice@example.com"], "Enviar relatório", "Projeto teste")]


class TestPermissoes:
    def test_nao_admin_nao_cria_projeto(self, client, workspace, members):
        _login(client, "sub-1", "comum@exemplo.com", "Comum")
        resp = client.post(
            f"/api/workspace/{workspace.slug}/projects", json={"name": "Nope"}
        )
        assert resp.status_code == 403

    def test_owner_cria_projeto(self, client, workspace, members):
        from database import Workspace, get_engine
        from sqlalchemy.orm import Session as Sess

        owner = _login(client, "sub-owner", "owner@exemplo.com", "Owner")
        with Sess(get_engine()) as sess:
            sess.query(Workspace).filter_by(id=workspace.id).update({"owner_id": owner.id})
            sess.commit()
        resp = client.post(
            f"/api/workspace/{workspace.slug}/projects", json={"name": "Permitido"}
        )
        assert resp.status_code == 200

    def test_membro_comum_cria_tarefa(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        _login(client, "sub-2", "membro@exemplo.com", "Membro")
        resp = _criar_tarefa(client, workspace.slug, projeto["id"], title="Permitida")
        assert resp.status_code == 200


class TestSpacesCRUD:
    def test_cria_e_lista_espacos(self, client, workspace, members):
        resp = client.post(
            f"/api/workspace/{workspace.slug}/spaces",
            json={"name": "Fuselagem", "description": "Estrutura", "color": "#3ddbd9", "icon": "🚀"},
        )
        assert resp.status_code == 200
        dados = resp.json()
        assert dados["name"] == "Fuselagem"
        assert dados["icon"] == "🚀"

        lista = client.get(f"/api/workspace/{workspace.slug}/spaces").json()
        assert len(lista) == 1
        assert lista[0]["name"] == "Fuselagem"
        assert lista[0]["project_count"] == 0

    def test_projeto_associado_a_espaco_e_desassociado_no_delete(self, client, workspace, members):
        sp = client.post(
            f"/api/workspace/{workspace.slug}/spaces",
            json={"name": "Aviônica", "icon": "⚡"},
        ).json()

        proj = client.post(
            f"/api/workspace/{workspace.slug}/projects",
            json={"name": "Telemetria", "space_id": sp["id"]},
        ).json()
        assert proj["space_id"] == sp["id"]

        # Filtro por space_id
        filtrados = client.get(f"/api/workspace/{workspace.slug}/projects?space_id={sp['id']}").json()
        assert len(filtrados) == 1
        assert filtrados[0]["name"] == "Telemetria"

        # Ao deletar o espaço, o projeto permanece, com space_id = None
        del_sp = client.delete(f"/api/workspace/{workspace.slug}/spaces/{sp['id']}")
        assert del_sp.status_code == 200

        proj_apos = client.get(f"/api/workspace/{workspace.slug}/projects/{proj['id']}").json()
        assert proj_apos["space_id"] is None

    def test_nao_admin_nao_cria_nem_edita_espaco(self, client, workspace, members):
        _login(client, "sub-regular", "regular@exemplo.com", "Regular")
        resp = client.post(
            f"/api/workspace/{workspace.slug}/spaces",
            json={"name": "Proibido"},
        )
        assert resp.status_code == 403

    def test_tarefa_com_prazo_final(self, client, workspace, members):
        projeto = _projeto(client, workspace.slug)
        resp = _criar_tarefa(client, workspace.slug, projeto["id"], title="Entrega", due_date="2026-12-31")
        assert resp.status_code == 200
        assert resp.json()["due_date"] == "2026-12-31"

    def test_nao_aceita_equipe_de_outro_workspace_no_setor(self, client, workspace, members):
        espaco = client.post(
            f"/api/workspace/{workspace.slug}/spaces", json={"name": "Setor"}
        ).json()
        outro = client.post("/api/workspace", data={"name": "Outro Workspace"}).json()
        equipe_outra = create_team(outro["id"], "Equipe de fora")
        url = f"/api/workspace/{workspace.slug}/spaces/{espaco['id']}"
        recusado = client.patch(url, json={"team_id": equipe_outra.id})
        assert recusado.status_code == 400
        equipe_local = create_team(workspace.id, "Equipe local")
        aceito = client.patch(url, json={"team_id": equipe_local.id})
        assert aceito.status_code == 200
        assert aceito.json()["team_id"] == equipe_local.id



def test_delete_workspace_nao_deixa_orfaos_de_projetos(client, workspace, members, session):
    from database import delete_workspace
    from models_projects import ActivityEvent, Project, ProjectColumn, Space, Task

    espaco = client.post(
        f"/api/workspace/{workspace.slug}/spaces", json={"name": "Setor"}
    ).json()
    projeto = client.post(
        f"/api/workspace/{workspace.slug}/projects",
        json={"name": "Projeto", "space_id": espaco["id"]},
    ).json()
    colunas = _colunas(client, workspace.slug, projeto["id"])
    assert _criar_tarefa(
        client, workspace.slug, projeto["id"], title="Tarefa", column_id=colunas[0]["id"]
    ).status_code == 200

    assert delete_workspace(workspace.slug) is True

    assert session.query(Space).filter_by(workspace_id=workspace.id).count() == 0
    assert session.query(Project).filter_by(workspace_id=workspace.id).count() == 0
    assert session.query(ProjectColumn).filter_by(project_id=projeto["id"]).count() == 0
    assert session.query(Task).filter_by(project_id=projeto["id"]).count() == 0
    assert session.query(ActivityEvent).filter_by(workspace_id=workspace.id).count() == 0
