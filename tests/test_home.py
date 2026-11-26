def test_home_graficos_usam_dados_das_metricas(client, workspace, members):
    import projects_db

    area = projects_db.create_space(workspace.id, "Área Alpha")
    projeto = projects_db.create_project(workspace.id, "Projeto Beta", space_id=area["id"])
    colunas = client.get(
        f"/api/workspace/{workspace.slug}/projects/{projeto['id']}"
    ).json()["columns"]
    base = f"/api/workspace/{workspace.slug}/projects/{projeto['id']}/tasks"
    client.post(base, json={
        "title": "Entregue", "column_id": colunas[-1]["id"],
        "estimate": 3, "assignee_member_id": members[0].id,
    })
    client.post(base, json={
        "title": "Aberta", "estimate": 2, "assignee_member_id": members[0].id,
    })

    html = client.get(f"/workspace/{workspace.slug}/home").text
    assert 'class="overview-grid"' in html
    assert 'stroke-dasharray="157.1 314.2"' in html
    assert 'class="stack-bar"' in html
    assert 'class="rank-bar"' in html
    assert 'class="area-stack"' in html
    assert 'class="project-bars"' in html
    assert "Progresso por projeto" in html
    assert 'class="insights-grid"' in html
    assert 'class="trend-bars"' in html
    assert "Prazos e atenção" in html
    assert "Pontualidade" in html
    assert "Prioridades" in html
    assert "Etiquetas em uso" not in html
    assert 'class="priority-composition"' in html
    assert 'class="priority-rows"' in html
    assert "alta prioridade ou urgente" in html

    metricas = projects_db.get_workspace_dashboard_metrics(workspace.id)
    assert len(metricas["throughput"]) == 14
    assert "deadlines" in metricas
    assert "by_priority" in metricas
    assert "by_label" not in metricas
    assert "punctuality" in metricas
    assert "overdue" in metricas["projects"][0]


def test_home_dashboard_tem_hierarquia_visual(client, workspace, members):
    html = client.get(f"/workspace/{workspace.slug}/home").text
    assert 'class="section-heading"' in html
    assert 'class="section-icon"' in html
    assert 'class="module-icon"' in html
    assert 'class="chart-card hero"' in html
    assert html.count('class="chart-card card-wide"') == 2


def test_home_renders_and_onboarding(client, workspace, members):
    resp = client.get(f"/workspace/{workspace.slug}/home")
    assert resp.status_code == 200
    assert "Início" in resp.text
    assert "Ranking da Equipe" in resp.text
    assert "Desempenho por Área" in resp.text
    assert "Visão Geral de Demandas" in resp.text

def test_home_workspace_inexistente(client):
    resp = client.get("/workspace/nope/home")
    assert resp.status_code == 200
    assert "não encontrado" in resp.text.lower()

def test_home_redirects_senha(client, workspace_with_password):
    resp = client.get(f"/workspace/{workspace_with_password.slug}/home", follow_redirects=False)
    assert resp.status_code == 302
    assert "/login" in resp.headers["location"]