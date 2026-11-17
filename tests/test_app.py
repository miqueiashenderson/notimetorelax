import pytest
from fastapi.testclient import TestClient

from database import get_or_create_user, add_member, get_member, get_workspace, Workspace


def _login(client, sub, email, name=""):
    import main as mm
    user = get_or_create_user(sub, email, name)
    client.cookies.set("user_session", mm._make_user_session_token(user.id))
    return user


def _auth_workspace(client, slug):
    import main as mm
    client.cookies.set(f"ws_{slug}", mm._make_session_token(slug))


class TestLanding:
    def test_landing_page(self, client):
        resp = client.get("/")
        assert resp.status_code == 200
        assert "text/html" in resp.headers["content-type"]

    def test_landing_contains_expected_text(self, client):
        resp = client.get("/")
        assert "NoTimeToRelax" in resp.text

    def test_landing_tem_link_editavel_e_tela_de_sucesso(self, client):
        resp = client.get("/")
        assert 'id="createSlug"' in resp.text
        assert 'id="createPasswordConfirm"' in resp.text
        assert 'id="createSuccess"' in resp.text
        assert 'id="successOpen"' in resp.text


class TestCreateWorkspaceAPI:
    def test_create_without_password(self, client):
        resp = client.post("/api/workspace", data={"name": "Meu Workspace"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["name"] == "Meu Workspace"
        assert data["slug"] == "meu-workspace"
        assert data["has_password"] is False

    def test_create_with_password(self, client):
        resp = client.post("/api/workspace", data={"name": "Secreto", "password": "12345678"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["has_password"] is True
        assert f"ws_{data['slug']}" in resp.cookies

    def test_create_with_short_password(self, client):
        resp = client.post("/api/workspace", data={"name": "Curto", "password": "123"})
        assert resp.status_code == 400
        assert "8 caracteres" in resp.json()["erro"]

    def test_create_with_custom_slug(self, client):
        resp = client.post(
            "/api/workspace", data={"name": "Ciência", "slug": "minha_equipe"},
        )
        assert resp.status_code == 200
        assert resp.json()["slug"] == "minha-equipe"

    def test_create_with_reserved_slug(self, client):
        resp = client.post("/api/workspace", data={"name": "API", "slug": "api"})
        assert resp.status_code == 400
        assert "reservado" in resp.json()["erro"]

    def test_create_with_too_long_name(self, client):
        resp = client.post("/api/workspace", data={"name": "x" * 81})
        assert resp.status_code == 400
        assert "80 caracteres" in resp.json()["erro"]

    def test_create_with_empty_name(self, client):
        resp = client.post("/api/workspace", data={"name": ""})
        assert resp.status_code == 400
        assert "obrigatório" in resp.json()["erro"]

    def test_create_with_blank_name(self, client):
        resp = client.post("/api/workspace", data={"name": "   "})
        assert resp.status_code == 400

    def test_create_duplicate_slug(self, client):
        client.post("/api/workspace", data={"name": "Computacao"})
        resp = client.post("/api/workspace", data={"name": "Computacao"})
        assert resp.status_code == 409
        assert "link" in resp.json()["erro"].lower()

    def test_create_with_nome_sem_letras_ou_numeros(self, client):
        resp = client.post("/api/workspace", data={"name": "!!!"})
        assert resp.status_code == 400
        assert "letra" in resp.json()["erro"]


class TestWorkspaceExistsAPI:
    def test_exists_nao_expoe_nome_nem_senha(self, client, workspace):
        resp = client.get(f"/api/workspace/{workspace.slug}/exists")
        assert resp.status_code == 200
        assert resp.json() == {"exists": True}

    def test_exists_falso(self, client):
        resp = client.get("/api/workspace/nao-existe/exists")
        assert resp.status_code == 200
        assert resp.json() == {"exists": False}


class TestWorkspaceSettingsAPI:
    def test_owner_define_senha(self, client):
        _login(client, "sub-ana", "ana@x.com", "Ana")
        slug = client.post("/api/workspace", data={"name": "Privado"}).json()["slug"]
        resp = client.patch(
            f"/api/workspace/{slug}/settings", json={"password": "segredo123"},
        )
        assert resp.status_code == 200
        assert resp.json() == {"ok": True, "has_password": True}
        assert f"ws_{slug}" in resp.cookies
        assert get_workspace(slug).password_hash is not None

    def test_owner_remove_senha(self, client):
        _login(client, "sub-ana", "ana@x.com", "Ana")
        resp = client.post(
            "/api/workspace", data={"name": "Privado", "password": "segredo123"},
        )
        slug = resp.json()["slug"]
        resp = client.patch(
            f"/api/workspace/{slug}/settings", json={"remove_password": True},
        )
        assert resp.status_code == 200
        assert resp.json() == {"ok": True, "has_password": False}
        assert get_workspace(slug).password_hash is None

    def test_senha_curta(self, client):
        _login(client, "sub-ana", "ana@x.com", "Ana")
        slug = client.post("/api/workspace", data={"name": "Privado"}).json()["slug"]
        resp = client.patch(
            f"/api/workspace/{slug}/settings", json={"password": "123"},
        )
        assert resp.status_code == 400
        assert "8 caracteres" in resp.json()["erro"]

    def test_nao_owner_recebe_403(self, client):
        _login(client, "sub-ana", "ana@x.com", "Ana")
        slug = client.post("/api/workspace", data={"name": "Da Ana"}).json()["slug"]
        _login(client, "sub-bob", "bob@x.com", "Bob")
        resp = client.patch(
            f"/api/workspace/{slug}/settings", json={"password": "segredo123"},
        )
        assert resp.status_code == 403

    def test_sem_login_recebe_403(self, client, workspace):
        resp = client.patch(
            f"/api/workspace/{workspace.slug}/settings",
            json={"password": "segredo123"},
        )
        assert resp.status_code == 403


class TestDashboardPage:
    def test_dashboard_exists(self, client, workspace):
        resp = client.get(f"/workspace/{workspace.slug}")
        assert resp.status_code == 200
        assert workspace.name in resp.text

    def test_dashboard_nonexistent(self, client):
        resp = client.get("/workspace/nao-existe")
        assert resp.status_code == 200
        assert "não encontrado" in resp.text.lower()

    def test_dashboard_with_password_redirects(self, client, workspace_with_password):
        resp = client.get(f"/workspace/{workspace_with_password.slug}", follow_redirects=False)
        assert resp.status_code == 302
        assert "/login" in resp.headers["location"]

    def test_dashboard_shows_delete_button_for_owner(self, client):
        _login(client, "sub-ana", "ana@x.com", "Ana")
        slug = client.post("/api/workspace", data={"name": "Turma Ana"}).json()["slug"]
        resp = client.get(f"/workspace/{slug}")
        assert resp.status_code == 200
        assert 'id="btnDeleteWorkspace"' in resp.text
        assert 'id="deleteWorkspacePanel"' in resp.text
        assert 'hidden' not in resp.text.split('id="deleteWorkspacePanel"')[1].split(">")[0]

    def test_dashboard_hides_delete_button_for_non_owner(self, client, workspace, session):
        ana = get_or_create_user("sub-ana", "ana@x.com", "Ana")
        workspace.owner_id = ana.id
        session.commit()
        _login(client, "sub-bob", "bob@x.com", "Bob")
        resp = client.get(f"/workspace/{workspace.slug}")
        assert resp.status_code == 200
        panel_attrs = resp.text.split('id="deleteWorkspacePanel"')[1].split(">")[0]
        assert "hidden" in panel_attrs

    def test_dashboard_mostra_privacidade_para_owner(self, client):
        _login(client, "sub-ana", "ana@x.com", "Ana")
        slug = client.post("/api/workspace", data={"name": "Privacidade"}).json()["slug"]
        resp = client.get(f"/workspace/{slug}")
        assert resp.status_code == 200
        assert 'id="privacyPanel"' in resp.text
        assert 'id="btnSavePrivacy"' in resp.text

    def test_dashboard_nao_mostra_privacidade_para_nao_owner(self, client, workspace, session):
        ana = get_or_create_user("sub-ana", "ana@x.com", "Ana")
        workspace.owner_id = ana.id
        session.commit()
        _login(client, "sub-bob", "bob@x.com", "Bob")
        resp = client.get(f"/workspace/{workspace.slug}")
        assert resp.status_code == 200
        assert 'id="privacyPanel"' not in resp.text


class TestLoginPage:
    def test_login_page_renders(self, client, workspace_with_password):
        resp = client.get(f"/workspace/{workspace_with_password.slug}/login")
        assert resp.status_code == 200
        assert "Senha" in resp.text

    def test_login_redirects_if_no_password(self, client, workspace):
        resp = client.get(f"/workspace/{workspace.slug}/login", follow_redirects=False)
        assert resp.status_code == 302

    def test_login_nonexistent_workspace(self, client):
        resp = client.get("/workspace/nope/login")
        assert resp.status_code == 200
        assert "não encontrado" in resp.text.lower()


class TestAuthAPI:
    def test_auth_with_correct_password(self, client, workspace_with_password):
        resp = client.post(
            f"/api/workspace/{workspace_with_password.slug}/auth",
            json={"password": "minha-senha"},
        )
        assert resp.status_code == 200
        assert resp.json()["ok"] is True
        assert f"ws_{workspace_with_password.slug}" in resp.cookies

    def test_auth_with_wrong_password(self, client, workspace_with_password):
        resp = client.post(
            f"/api/workspace/{workspace_with_password.slug}/auth",
            json={"password": "errada"},
        )
        assert resp.status_code == 401
        assert "incorreta" in resp.json()["erro"]

    def test_auth_nonexistent_workspace(self, client):
        resp = client.post(
            "/api/workspace/nope/auth",
            json={"password": "x"},
        )
        assert resp.status_code == 404


class TestUploadPage:
    def test_upload_page_accessible(self, client, workspace):
        resp = client.get(f"/workspace/{workspace.slug}/upload")
        assert resp.status_code == 200
        assert "form" in resp.text.lower()

    def test_upload_page_redirects_if_not_authed(self, client, workspace_with_password):
        resp = client.get(
            f"/workspace/{workspace_with_password.slug}/upload",
            follow_redirects=False,
        )
        assert resp.status_code == 302


class TestMembersAPI:
    def test_get_members(self, client, workspace, members):
        resp = client.get(f"/api/workspace/{workspace.slug}/members")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 2

    def test_get_members_requires_auth(self, client, workspace_with_password):
        resp = client.get(f"/api/workspace/{workspace_with_password.slug}/members")
        assert resp.status_code == 403

    def test_delete_member(self, client, workspace, members):
        resp = client.delete(f"/api/workspace/{workspace.slug}/members/{members[0].id}")
        assert resp.status_code == 200
        assert resp.json()["ok"] is True

    def test_delete_nonexistent_member(self, client, workspace):
        resp = client.delete(f"/api/workspace/{workspace.slug}/members/9999")
        assert resp.status_code == 404

    def test_delete_cannot_remove_member_of_another_workspace(self, client, session, workspace):
        outro = Workspace(slug="outro", name="Outro")
        session.add(outro)
        session.commit()
        session.refresh(outro)
        m, erro = add_member(outro.id, "Vítima", "CC", [])
        assert erro is None
        resp = client.delete(f"/api/workspace/{workspace.slug}/members/{m.id}")
        assert resp.status_code == 404
        assert resp.json()["erro"] == "Membro não encontrado."
        assert get_member(m.id) is not None

    def test_delete_requires_auth(self, client, workspace_with_password, members):
        resp = client.delete(
            f"/api/workspace/{workspace_with_password.slug}/members/{members[0].id}"
        )
        assert resp.status_code == 403

    def test_add_member_manual(self, client, workspace):
        resp = client.post(
            f"/api/workspace/{workspace.slug}/members",
            json={"nome": "Carlos", "curso": "Física", "busy": [[0, 0]]},
        )
        assert resp.status_code == 200
        assert resp.json()["name"] == "Carlos"

    def test_add_member_duplicate(self, client, workspace, members):
        resp = client.post(
            f"/api/workspace/{workspace.slug}/members",
            json={"nome": "Alice", "busy": []},
        )
        assert resp.status_code == 409
        assert resp.json()["nome_existente"] is True

    def test_add_member_normalizes_typed_name(self, client, workspace):
        resp = client.post(
            f"/api/workspace/{workspace.slug}/members",
            json={"nome": "  carlos silva ", "curso": "Física", "busy": [[0, 0]]},
        )
        assert resp.status_code == 200
        assert resp.json()["name"] == "Carlos Silva"

    def test_add_member_rejects_invalid_busy(self, client, workspace):
        resp = client.post(
            f"/api/workspace/{workspace.slug}/members",
            json={"nome": "Carlos", "busy": [[0, 99]]},
        )
        assert resp.status_code == 400
        assert "inválido" in resp.json()["erro"]

    def test_add_member_rejects_dict_busy(self, client, workspace):
        resp = client.post(
            f"/api/workspace/{workspace.slug}/members",
            json={"nome": "Carlos", "busy": {"0": 1}},
        )
        assert resp.status_code == 400

    def test_add_member_sanitizes_html_in_name(self, client, workspace):
        resp = client.post(
            f"/api/workspace/{workspace.slug}/members",
            json={"nome": "<script>alert(1)</script>Maria", "busy": []},
        )
        assert resp.status_code == 200
        assert "<" not in resp.json()["name"]
        assert ">" not in resp.json()["name"]
        assert "maria" in resp.json()["name"].lower()


class TestDeleteWorkspaceAPI:
    def test_owner_can_delete_workspace(self, client):
        from database import Session, get_engine, get_workspace
        user = _login(client, "sub-ana", "ana@x.com", "Ana")
        resp = client.post("/api/workspace", data={"name": "Pra Deletar"})
        assert resp.status_code == 200
        slug = resp.json()["slug"]
        assert get_workspace(slug).owner_id == user.id
        resp = client.delete(f"/api/workspace/{slug}")
        assert resp.status_code == 200
        assert resp.json()["ok"] is True
        assert get_workspace(slug) is None

    def test_owner_delete_removes_members(self, client, workspace, session):
        from database import get_workspace
        user = _login(client, "sub-ana", "ana@x.com", "Ana")
        workspace.owner_id = user.id
        session.commit()
        m, _ = add_member(workspace.id, "Alice", "CC", [[0, 0]])
        resp = client.delete(f"/api/workspace/{workspace.slug}")
        assert resp.status_code == 200
        assert get_workspace(workspace.slug) is None
        assert get_member(m.id) is None

    def test_non_owner_cannot_delete(self, client, workspace, session):
        from database import get_or_create_user as gcu
        ana = _login(client, "sub-ana", "ana@x.com", "Ana")
        _login(client, "sub-bob", "bob@x.com", "Bob")
        workspace.owner_id = ana.id
        session.commit()
        resp = client.delete(f"/api/workspace/{workspace.slug}")
        assert resp.status_code == 403
        assert "criador" in resp.json()["erro"]

    def test_workspace_without_owner_cannot_be_deleted(self, client, workspace, session):
        _login(client, "sub-ana", "ana@x.com", "Ana")
        resp = client.delete(f"/api/workspace/{workspace.slug}")
        assert resp.status_code == 403

    def test_delete_nonexistent_workspace(self, client):
        _login(client, "sub-ana", "ana@x.com", "Ana")
        resp = client.delete("/api/workspace/nope")
        assert resp.status_code == 404

    def test_delete_requires_google(self, client, workspace, session, monkeypatch):
        import main as mm
        monkeypatch.setattr(mm, "GOOGLE_CLIENT_ID", "fake-id")
        from database import get_or_create_user as gcu
        owner = gcu("sub-ana", "ana@x.com", "Ana")
        workspace.owner_id = owner.id
        session.commit()
        resp = client.delete(f"/api/workspace/{workspace.slug}")
        assert resp.status_code == 401


class TestClaimWorkspaceAPI:
    def test_claim_sets_owner(self, client, workspace_with_password, session):
        from database import get_workspace
        user = _login(client, "sub-ana", "ana@x.com", "Ana")
        _auth_workspace(client, workspace_with_password.slug)
        resp = client.post(f"/api/workspace/{workspace_with_password.slug}/claim")
        assert resp.status_code == 200
        assert resp.json()["owner_id"] == user.id
        assert get_workspace(workspace_with_password.slug).owner_id == user.id

    def test_claim_already_owned(self, client, workspace_with_password, session):
        ana = _login(client, "sub-ana", "ana@x.com", "Ana")
        workspace_with_password.owner_id = ana.id
        session.commit()
        _login(client, "sub-bob", "bob@x.com", "Bob")
        _auth_workspace(client, workspace_with_password.slug)
        resp = client.post(f"/api/workspace/{workspace_with_password.slug}/claim")
        assert resp.status_code == 409
        assert "já tem um criador" in resp.json()["erro"]

    def test_claim_nonexistent_workspace(self, client):
        _login(client, "sub-ana", "ana@x.com", "Ana")
        resp = client.post("/api/workspace/nope/claim")
        assert resp.status_code == 404

    def test_claim_requires_workspace_password(self, client, workspace_with_password):
        _login(client, "sub-ana", "ana@x.com", "Ana")
        resp = client.post(f"/api/workspace/{workspace_with_password.slug}/claim")
        assert resp.status_code == 403

    def test_claim_recusa_workspace_sem_senha(self, client, workspace):
        _login(client, "sub-ana", "ana@x.com", "Ana")
        resp = client.post(f"/api/workspace/{workspace.slug}/claim")
        assert resp.status_code == 403
        assert "senha" in resp.json()["erro"].lower()

    def test_claim_requires_google(self, client, workspace, monkeypatch):
        import main as mm
        monkeypatch.setattr(mm, "GOOGLE_CLIENT_ID", "fake-id")
        resp = client.post(f"/api/workspace/{workspace.slug}/claim")
        assert resp.status_code == 401

    def test_owner_can_delete_after_claim(self, client, workspace_with_password, session):
        from database import get_workspace
        user = _login(client, "sub-ana", "ana@x.com", "Ana")
        _auth_workspace(client, workspace_with_password.slug)
        client.post(f"/api/workspace/{workspace_with_password.slug}/claim")
        assert get_workspace(workspace_with_password.slug).owner_id == user.id
        resp = client.delete(f"/api/workspace/{workspace_with_password.slug}")
        assert resp.status_code == 200
        assert get_workspace(workspace_with_password.slug) is None


class TestExportCSV:
    def test_export_csv(self, client, workspace, members):
        resp = client.get(f"/api/workspace/{workspace.slug}/export.csv")
        assert resp.status_code == 200
        assert "text/csv" in resp.headers["content-type"]
        text = resp.text
        assert "Horário" in text
        assert "Seg" in text
        assert "livres" in text

    def test_export_csv_requires_auth(self, client, workspace_with_password):
        resp = client.get(f"/api/workspace/{workspace_with_password.slug}/export.csv")
        assert resp.status_code == 403

    def test_export_csv_nonexistent_workspace(self, client):
        resp = client.get("/api/workspace/nope/export.csv")
        assert resp.status_code == 404


class TestUploadAPI:
    def test_upload_non_pdf(self, client, workspace):
        resp = client.post(
            f"/api/workspace/{workspace.slug}/upload",
            files={"file": ("test.txt", b"not a pdf", "text/plain")},
        )
        assert resp.status_code == 400
        assert "PDF" in resp.json()["erro"]

    def test_upload_requires_auth(self, client, workspace_with_password):
        resp = client.post(
            f"/api/workspace/{workspace_with_password.slug}/upload",
            files={"file": ("test.pdf", b"%PDF-", "application/pdf")},
        )
        assert resp.status_code == 403

    def test_upload_nonexistent_workspace(self, client):
        resp = client.post(
            "/api/workspace/nope/upload",
            files={"file": ("test.pdf", b"%PDF-", "application/pdf")},
        )
        assert resp.status_code == 404


class TestErrorHandling:
    def test_middleware_catches_db_errors(self, client):
        pass


class TestGoogleGate:
    def test_landing_shows_google_login_when_configured(self, client, monkeypatch):
        import main as mm
        monkeypatch.setattr(mm, "GOOGLE_CLIENT_ID", "fake-id")
        resp = client.get("/")
        assert resp.status_code == 200
        assert "Entrar com Google" in resp.text
        assert "Criar workspace" not in resp.text

    def test_landing_hides_google_login_when_logged(self, client, monkeypatch):
        import main as mm
        monkeypatch.setattr(mm, "GOOGLE_CLIENT_ID", "fake-id")
        _login(client, "sub-1", "ana@x.com", "Ana")
        resp = client.get("/")
        assert "Entrar com Google" not in resp.text
        assert "Criar workspace" in resp.text
        assert "Ana" in resp.text

    def test_landing_works_without_google_configured(self, client):
        resp = client.get("/")
        assert resp.status_code == 200
        assert "Criar workspace" in resp.text

    def test_dashboard_redirects_to_google_when_not_logged(self, client, workspace, monkeypatch):
        import main as mm
        monkeypatch.setattr(mm, "GOOGLE_CLIENT_ID", "fake-id")
        resp = client.get(f"/workspace/{workspace.slug}", follow_redirects=False)
        assert resp.status_code == 302
        assert "/auth/google/login" in resp.headers["location"]

    def test_google_login_route_builds_redirect(self, client, monkeypatch):
        import main as mm
        monkeypatch.setattr(mm, "GOOGLE_CLIENT_ID", "fake-id")
        resp = client.get("/auth/google/login", follow_redirects=False)
        assert resp.status_code == 302
        assert "accounts.google.com" in resp.headers["location"]
        assert "oauth_state" in resp.cookies

    def test_create_workspace_requires_google(self, client, monkeypatch):
        import main as mm
        monkeypatch.setattr(mm, "GOOGLE_CLIENT_ID", "fake-id")
        resp = client.post("/api/workspace", data={"name": "X"})
        assert resp.status_code == 401

    def test_members_api_requires_google(self, client, workspace, monkeypatch):
        import main as mm
        monkeypatch.setattr(mm, "GOOGLE_CLIENT_ID", "fake-id")
        resp = client.get(f"/api/workspace/{workspace.slug}/members")
        assert resp.status_code == 401


class TestExtraBusyAPI:
    def test_update_extra_busy_as_owner(self, client, workspace):
        user = _login(client, "sub-ana", "ana@x.com", "Ana")
        member, _ = add_member(workspace.id, "Ana", "CC", [[0, 0]], user_id=user.id)
        resp = client.patch(
            f"/api/workspace/{workspace.slug}/members/{member.id}/extra-busy",
            json={"extra_busy": [[2, 3], [4, 5]]},
        )
        assert resp.status_code == 200
        assert resp.json()["extra_busy"] == [[2, 3], [4, 5]]

    def test_update_extra_busy_filters_invalid_slots(self, client, workspace):
        user = _login(client, "sub-ana", "ana@x.com", "Ana")
        member, _ = add_member(workspace.id, "Ana", "CC", [], user_id=user.id)
        resp = client.patch(
            f"/api/workspace/{workspace.slug}/members/{member.id}/extra-busy",
            json={"extra_busy": [[0, 0], "x", [1, "a"]]},
        )
        assert resp.status_code == 200
        assert resp.json()["extra_busy"] == [[0, 0]]

    def test_update_extra_busy_not_owner(self, client, workspace):
        user = _login(client, "sub-ana", "ana@x.com", "Ana")
        member, _ = add_member(workspace.id, "Ana", "CC", [], user_id=user.id)
        _login(client, "sub-bob", "bob@x.com", "Bob")
        resp = client.patch(
            f"/api/workspace/{workspace.slug}/members/{member.id}/extra-busy",
            json={"extra_busy": [[0, 0]]},
        )
        assert resp.status_code == 403

    def test_update_extra_busy_unclaimed(self, client, workspace, members):
        _login(client, "sub-ana", "ana@x.com", "Ana")
        resp = client.patch(
            f"/api/workspace/{workspace.slug}/members/{members[0].id}/extra-busy",
            json={"extra_busy": [[0, 0]]},
        )
        assert resp.status_code == 403

    def test_update_extra_busy_requires_login(self, client, workspace, members):
        resp = client.patch(
            f"/api/workspace/{workspace.slug}/members/{members[0].id}/extra-busy",
            json={"extra_busy": [[0, 0]]},
        )
        assert resp.status_code == 401

    def test_update_extra_busy_invalid_payload(self, client, workspace):
        user = _login(client, "sub-ana", "ana@x.com", "Ana")
        member, _ = add_member(workspace.id, "Ana", "CC", [], user_id=user.id)
        resp = client.patch(
            f"/api/workspace/{workspace.slug}/members/{member.id}/extra-busy",
            json={"extra_busy": "x"},
        )
        assert resp.status_code == 400

    def test_update_extra_busy_nonexistent_member(self, client, workspace):
        _login(client, "sub-ana", "ana@x.com", "Ana")
        resp = client.patch(
            f"/api/workspace/{workspace.slug}/members/9999/extra-busy",
            json={"extra_busy": []},
        )
        assert resp.status_code == 404

    def test_add_member_via_api_binds_user(self, client, workspace):
        _login(client, "sub-ana", "ana@x.com", "Ana")
        resp = client.post(
            f"/api/workspace/{workspace.slug}/members",
            json={"nome": "Ana", "curso": "CC", "busy": [[0, 0]], "force": True},
        )
        assert resp.status_code == 200
        assert resp.json()["user_id"] is not None


class TestBusyAPI:
    def test_update_busy_removes_class(self, client, workspace):
        user = _login(client, "sub-ana", "ana@x.com", "Ana")
        member, _ = add_member(
            workspace.id, "Ana", "CC", [[0, 1], [2, 3]], user_id=user.id
        )
        resp = client.patch(
            f"/api/workspace/{workspace.slug}/members/{member.id}/busy",
            json={"removed_busy": [[0, 1]], "extra_busy": []},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["busy"] == [[2, 3]]
        assert data["removed_busy"] == [[0, 1]]
        assert data["extra_busy"] == []

    def test_update_busy_filters_invalid_slots(self, client, workspace):
        user = _login(client, "sub-ana", "ana@x.com", "Ana")
        member, _ = add_member(workspace.id, "Ana", "CC", [[0, 0]], user_id=user.id)
        resp = client.patch(
            f"/api/workspace/{workspace.slug}/members/{member.id}/busy",
            json={"removed_busy": [[0, 0], "x", [1, "a"], [9, 0]], "extra_busy": [[1, 1]]},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["removed_busy"] == [[0, 0]]
        assert data["extra_busy"] == [[1, 1]]
        assert data["busy"] == []

    def test_update_busy_parcial_mantem_outro_campo(self, client, workspace):
        user = _login(client, "sub-ana", "ana@x.com", "Ana")
        member, _ = add_member(workspace.id, "Ana", "CC", [[0, 0]], user_id=user.id)
        client.patch(
            f"/api/workspace/{workspace.slug}/members/{member.id}/busy",
            json={"extra_busy": [[5, 5]]},
        )
        resp = client.patch(
            f"/api/workspace/{workspace.slug}/members/{member.id}/busy",
            json={"removed_busy": [[0, 0]]},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["extra_busy"] == [[5, 5]]
        assert data["removed_busy"] == [[0, 0]]
        assert data["busy"] == []

    def test_update_busy_not_owner(self, client, workspace):
        user = _login(client, "sub-ana", "ana@x.com", "Ana")
        member, _ = add_member(workspace.id, "Ana", "CC", [], user_id=user.id)
        _login(client, "sub-bob", "bob@x.com", "Bob")
        resp = client.patch(
            f"/api/workspace/{workspace.slug}/members/{member.id}/busy",
            json={"removed_busy": [[0, 0]]},
        )
        assert resp.status_code == 403

    def test_update_busy_requires_login(self, client, workspace, members):
        resp = client.patch(
            f"/api/workspace/{workspace.slug}/members/{members[0].id}/busy",
            json={"removed_busy": [[0, 0]]},
        )
        assert resp.status_code == 401

    def test_update_busy_invalid_payload(self, client, workspace):
        user = _login(client, "sub-ana", "ana@x.com", "Ana")
        member, _ = add_member(workspace.id, "Ana", "CC", [], user_id=user.id)
        resp = client.patch(
            f"/api/workspace/{workspace.slug}/members/{member.id}/busy",
            json={"removed_busy": "x"},
        )
        assert resp.status_code == 400

    def test_update_busy_empty_payload(self, client, workspace):
        user = _login(client, "sub-ana", "ana@x.com", "Ana")
        member, _ = add_member(workspace.id, "Ana", "CC", [], user_id=user.id)
        resp = client.patch(
            f"/api/workspace/{workspace.slug}/members/{member.id}/busy",
            json={},
        )
        assert resp.status_code == 400

    def test_update_busy_nonexistent_member(self, client, workspace):
        _login(client, "sub-ana", "ana@x.com", "Ana")
        resp = client.patch(
            f"/api/workspace/{workspace.slug}/members/9999/busy",
            json={"removed_busy": []},
        )
        assert resp.status_code == 404
