"""Testes das melhorias de cronômetro: pausa, lançamento manual e timesheet."""

from datetime import datetime, timedelta, timezone

import main as mm
from database import get_engine, get_or_create_user
from models_projects import TimeEntry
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


def _tarefa(client, slug, project_id, titulo="Tarefa"):
    resposta = client.post(
        f"/api/workspace/{slug}/projects/{project_id}/tasks", json={"title": titulo}
    )
    assert resposta.status_code == 200, resposta.text
    return resposta.json()


def _donos(session, workspace, usuario):
    workspace.owner_id = usuario.id
    session.commit()


def _voltar_resumed_at(entry_id, minutos):
    with Sess(get_engine()) as sess:
        entry = sess.query(TimeEntry).filter_by(id=entry_id).first()
        entry.resumed_at = (
            datetime.now(timezone.utc) - timedelta(minutes=minutos)
        ).isoformat()
        sess.commit()


class TestCronometroMelhorias:
    def test_pausa_e_retomada_preservam_o_total(self, client, workspace, session):
        usuario = _login(client, "sub-pausa", "pausa@exemplo.com", "Pausa")
        _donos(session, workspace, usuario)
        projeto = _projeto(client, workspace.slug)
        tarefa = _tarefa(client, workspace.slug, projeto["id"])
        base = f"/api/workspace/{workspace.slug}"
        inicio = client.post(
            base + "/tasks/" + str(tarefa["id"]) + "/time/start", json={}
        )
        assert inicio.status_code == 200
        entry_id = inicio.json()["id"]
        _voltar_resumed_at(entry_id, 10)

        pausa = client.post(base + "/time/pause")
        assert pausa.status_code == 200
        assert pausa.json()["status"] == "paused"
        assert 590 <= pausa.json()["accumulated_seconds"] <= 610

        retomada = client.post(base + "/time/resume")
        assert retomada.status_code == 200
        assert retomada.json()["status"] == "running"
        _voltar_resumed_at(entry_id, 5)

        fim = client.post(base + "/tasks/" + str(tarefa["id"]) + "/time/stop")
        assert fim.status_code == 200
        assert 890 <= fim.json()["duration_seconds"] <= 910

    def test_tempo_ocioso_nao_e_contabilizado(self, client, workspace, session):
        usuario = _login(client, "sub-ocioso", "ocioso@exemplo.com", "Ocioso")
        _donos(session, workspace, usuario)
        projeto = _projeto(client, workspace.slug)
        tarefa = _tarefa(client, workspace.slug, projeto["id"])
        base = f"/api/workspace/{workspace.slug}"
        inicio = client.post(
            base + "/tasks/" + str(tarefa["id"]) + "/time/start", json={}
        )
        entry_id = inicio.json()["id"]
        _voltar_resumed_at(entry_id, 10)
        ocioso = client.post(base + "/time/idle", json={"seconds": 300})
        assert ocioso.status_code == 200
        assert ocioso.json()["idle_seconds"] == 300

        fim = client.post(base + "/tasks/" + str(tarefa["id"]) + "/time/stop")
        assert 290 <= fim.json()["duration_seconds"] <= 310

    def test_lancamento_manual_valida_duracao(self, client, workspace, session):
        usuario = _login(client, "sub-manual", "manual@exemplo.com", "Manual")
        _donos(session, workspace, usuario)
        projeto = _projeto(client, workspace.slug)
        tarefa = _tarefa(client, workspace.slug, projeto["id"])
        url = (
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/time/manual"
        )
        hoje = datetime.now(timezone.utc).date().isoformat()
        invalido = client.post(
            url, json={"date": hoje, "duration_minutes": -30}
        )
        assert invalido.status_code == 400

        valido = client.post(
            url,
            json={
                "date": hoje,
                "duration_minutes": 90,
                "description": "Revisão manual",
            },
        )
        assert valido.status_code == 200
        assert valido.json()["duration_seconds"] == 5400
        assert valido.json()["source"] == "manual"
        registros = client.get(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/time"
        ).json()
        assert len(registros) == 1

    def test_editar_e_apagar_respeitam_o_dono(self, client, workspace, session):
        dono = _login(client, "sub-dono-time", "dono-time@exemplo.com", "Dono")
        _donos(session, workspace, dono)
        projeto = _projeto(client, workspace.slug)
        tarefa = _tarefa(client, workspace.slug, projeto["id"])
        base = f"/api/workspace/{workspace.slug}"
        lancamento = client.post(
            base + "/tasks/" + str(tarefa["id"]) + "/time/manual",
            json={"duration_minutes": 60},
        ).json()

        outro = _login(client, "sub-outro-time", "outro-time@exemplo.com", "Outro")
        url_edicao = base + "/time/" + str(lancamento["id"])
        negado = client.patch(url_edicao, json={"duration_minutes": 120})
        assert negado.status_code == 400
        assert client.delete(url_edicao).status_code == 404

        _login(client, "sub-dono-time", "dono-time@exemplo.com", "Dono")
        editado = client.patch(url_edicao, json={"duration_minutes": 120})
        assert editado.status_code == 200
        assert editado.json()["duration_seconds"] == 7200
        assert client.delete(url_edicao).status_code == 200

    def test_timesheet_e_csv_sem_formula_injetavel(self, client, workspace, session):
        usuario = _login(client, "sub-csv", "csv@exemplo.com", "CSV")
        _donos(session, workspace, usuario)
        projeto = _projeto(client, workspace.slug, "Projeto CSV")
        tarefa = _tarefa(client, workspace.slug, projeto["id"], "Tarefa CSV")
        hoje = datetime.now(timezone.utc).date().isoformat()
        lancamento = client.post(
            f"/api/workspace/{workspace.slug}/tasks/{tarefa['id']}/time/manual",
            json={
                "date": hoje,
                "duration_minutes": 45,
                "description": "=SUM(1+1)",
            },
        )
        assert lancamento.status_code == 200
        base = f"/api/workspace/{workspace.slug}/time/timesheet"
        linhas = client.get(base + "?start=" + hoje + "&end=" + hoje).json()
        assert len(linhas) == 1
        assert linhas[0]["task_title"] == "Tarefa CSV"
        assert linhas[0]["duration_seconds"] == 2700

        csv_resposta = client.get(
            base + ".csv?start=" + hoje + "&end=" + hoje
        )
        assert csv_resposta.status_code == 200
        conteudo = csv_resposta.text
        assert "Horas (decimal)" in conteudo
        assert "'=SUM(1+1)" in conteudo
        assert ";=SUM(1+1)" not in conteudo

    def test_timesheet_de_outra_pessoa_exige_admin(self, client, workspace, session):
        dono = _login(client, "sub-admin-ts", "admin-ts@exemplo.com", "Admin")
        _donos(session, workspace, dono)
        outro = get_or_create_user("sub-comum-ts", "comum-ts@exemplo.com", "Comum")
        resposta = client.get(
            f"/api/workspace/{workspace.slug}/time/timesheet?user_id=" + str(dono.id)
        )
        assert resposta.status_code == 200

        _login(client, "sub-comum-ts", "comum-ts@exemplo.com", "Comum")
        negado = client.get(
            f"/api/workspace/{workspace.slug}/time/timesheet?user_id=" + str(dono.id)
        )
        assert negado.status_code == 403
        permitido = client.get(
            f"/api/workspace/{workspace.slug}/time/timesheet?user_id=" + str(outro.id)
        )
        assert permitido.status_code == 200
