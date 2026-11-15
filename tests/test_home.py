def test_home_renders_and_onboarding(client, workspace, members):
    resp = client.get(f"/workspace/{workspace.slug}/home")
    assert resp.status_code == 200
    assert "Início" in resp.text
    assert "Ranking da Equipe" in resp.text
    assert "Desempenho por Equipe" in resp.text
    assert "Visão Geral de Demandas" in resp.text

def test_home_workspace_inexistente(client):
    resp = client.get("/workspace/nope/home")
    assert resp.status_code == 200
    assert "não encontrado" in resp.text.lower()

def test_home_redirects_senha(client, workspace_with_password):
    resp = client.get(f"/workspace/{workspace_with_password.slug}/home", follow_redirects=False)
    assert resp.status_code == 302
    assert "/login" in resp.headers["location"]