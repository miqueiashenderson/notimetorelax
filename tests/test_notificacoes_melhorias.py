"""Testes das melhorias de notificações (marcar lidas, preferências, prazos)."""

from datetime import datetime, timedelta, timezone

import main as mm
import projects_db
from database import get_engine, get_or_create_user
from models_projects import Notification
from sqlalchemy.orm import Session as Sess


def _login(client, sub, email, name=""):
    usuario = get_or_create_user(sub, email, name)
    client.cookies.set("user_session", mm._make_user_session_token(usuario.id))
    return usuario


def _projeto(client, slug, nome="Projeto teste"):
    resposta = client.post(
        f"/api/workspace/{slug}/projects", json={"name": nome, "description": "desc"}
    )
    assert resposta.status_code == 200, resposta.text
    return resposta.json()


def _tarefa(client, slug, project_id, **kwargs):
    dados = {"title": "Tarefa"}
    dados.update(kwargs)
    return client.post(
        f"/api/workspace/{slug}/projects/{project_id}/tasks", json=dados
    )


def _donos(session, workspace, usuario, membro=None):
    workspace.owner_id = usuario.id
    if membro is not None:
        membro.user_id = usuario.id
    session.commit()


class TestNotificacoesMelhorias:
    def test_marcar_todas_como_lidas_e_filtro_nao_lidas(self, client, workspace, session):
        usuario = _login(client, "sub-leitura", "leitura@exemplo.com", "Leitura")
        outro = get_or_create_user("sub-outro", "outro@exemplo.com", "Outro")
        with Sess(get_engine()) as sess:
            sess.add_all([
                Notification(workspace_id=workspace.id, user_id=usuario.id, type="info", payload="{}"),
                Notification(workspace_id=workspace.id, user_id=usuario.id, type="comment", payload="{}"),
                Notification(workspace_id=workspace.id, user_id=outro.id, type="info", payload="{}"),
            ])
            sess.commit()

        marcadas = client.post(f"/api/workspace/{workspace.slug}/notifications/read-all")
        assert marcadas.status_code == 200
        assert marcadas.json()["updated"] == 2
        lista = client.get(f"/api/workspace/{workspace.slug}/notifications")
        assert len(lista.json()) == 2
        assert all(item["read"] for item in lista.json())
        nao_lidas = client.get(
            f"/api/workspace/{workspace.slug}/notifications?unread_only=1"
        )
        assert nao_lidas.json() == []

        with Sess(get_engine()) as sess:
            alheias = (
                sess.query(Notification)
                .filter_by(workspace_id=workspace.id, user_id=outro.id)
                .all()
            )
            assert len(alheias) == 1
            assert alheias[0].read_at is None

    def test_preferencia_off_suprime_inapp_e_email(
        self, client, workspace, members, session, monkeypatch
    ):
        usuario = _login(client, "sub-pref", "pref@exemplo.com", "Preferência")
        _donos(session, workspace, usuario, members[0])
        enviados = []

        def registrar(destinatarios, titulo, descricao, projeto_nome, workspace_url):
            enviados.append(destinatarios)
            return True

        monkeypatch.setattr(projects_db, "notify_task_assigned", registrar)
        url_pref = f"/api/workspace/{workspace.slug}/notifications/preferences"
        assert client.put(url_pref, json={"default": "off"}).status_code == 200

        projeto = _projeto(client, workspace.slug)
        primeira = _tarefa(
            client, workspace.slug, projeto["id"],
            title="Sem aviso", assignee_member_id=members[0].id,
        )
        assert primeira.status_code == 200
        assert enviados == []
        assert client.get(f"/api/workspace/{workspace.slug}/notifications").json() == []

        resposta = client.put(
            url_pref, json={"types": {"assignment": "ambos"}}
        )
        assert resposta.status_code == 200
        assert resposta.json()["types"]["assignment"] == "ambos"
        segunda = _tarefa(
            client, workspace.slug, projeto["id"],
            title="Com aviso", assignee_member_id=members[0].id,
        )
        assert segunda.status_code == 200
        assert enviados == [["pref@exemplo.com"]]
        tipos = [
            item["type"]
            for item in client.get(f"/api/workspace/{workspace.slug}/notifications").json()
        ]
        assert "assignment" in tipos

    def test_notificacao_de_atribuicao_tem_projeto_e_ator(
        self, client, workspace, members, session
    ):
        ator = _login(client, "sub-ator", "ator@exemplo.com", "Ator")
        _donos(session, workspace, ator)
        destinatario = get_or_create_user(
            "sub-dest", "dest@exemplo.com", "Destinatário"
        )
        members[0].user_id = destinatario.id
        session.commit()
        projeto = _projeto(client, workspace.slug, "Projeto rico")
        tarefa = _tarefa(
            client, workspace.slug, projeto["id"],
            title="Tarefa rica", assignee_member_id=members[0].id,
        )
        assert tarefa.status_code == 200

        _login(client, "sub-dest", "dest@exemplo.com", "Destinatário")
        itens = client.get(f"/api/workspace/{workspace.slug}/notifications").json()
        atribuicoes = [item for item in itens if item["type"] == "assignment"]
        assert len(atribuicoes) == 1
        payload = atribuicoes[0]["payload"]
        assert payload["task_id"] == tarefa.json()["id"]
        assert payload["project_id"] == projeto["id"]
        assert payload["project_title"] == "Projeto rico"
        assert payload["actor"] == "Ator"

    def test_alertas_de_prazo_nao_duplicam(self, client, workspace, members, session):
        usuario = _login(client, "sub-prazo", "prazo@exemplo.com", "Prazo")
        _donos(session, workspace, usuario, members[0])
        projeto = _projeto(client, workspace.slug)
        hoje = datetime.now(timezone.utc).date()
        amanha = (hoje + timedelta(days=1)).isoformat()
        ontem = (hoje - timedelta(days=1)).isoformat()
        assert _tarefa(
            client, workspace.slug, projeto["id"], title="Vence amanhã",
            due_date=amanha, assignee_member_id=members[0].id,
        ).status_code == 200
        assert _tarefa(
            client, workspace.slug, projeto["id"], title="Venceu",
            due_date=ontem, assignee_member_id=members[0].id,
        ).status_code == 200

        primeira = client.get(f"/api/workspace/{workspace.slug}/notifications").json()
        tipos = [item["type"] for item in primeira]
        assert tipos.count("deadline_tomorrow") == 1
        assert tipos.count("deadline_overdue") == 1
        vencida = [item for item in primeira if item["type"] == "deadline_overdue"][0]
        assert (hoje - timedelta(days=1)).strftime("%d/%m/%Y") in vencida["payload"]["message"]

        segunda = client.get(f"/api/workspace/{workspace.slug}/notifications").json()
        assert len(segunda) == len(primeira)

    def test_apagar_notificacao_e_escoped_por_usuario(self, client, workspace, session):
        usuario = _login(client, "sub-apagar", "apagar@exemplo.com", "Apagar")
        outro = get_or_create_user("sub-alheio", "alheio@exemplo.com", "Alheio")
        with Sess(get_engine()) as sess:
            sess.add_all([
                Notification(workspace_id=workspace.id, user_id=usuario.id, type="info", payload="{}"),
                Notification(workspace_id=workspace.id, user_id=outro.id, type="info", payload="{}"),
            ])
            sess.commit()
            ids = [
                item.id
                for item in sess.query(Notification).order_by(Notification.id).all()
            ]

        url = f"/api/workspace/{workspace.slug}/notifications"
        apagada = client.delete(url + "/" + str(ids[0]))
        assert apagada.status_code == 200
        assert client.delete(url + "/" + str(ids[0])).status_code == 404
        assert client.delete(url + "/" + str(ids[1])).status_code == 404
