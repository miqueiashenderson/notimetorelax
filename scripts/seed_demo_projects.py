#!/usr/bin/env python
"""Cria (de forma idempotente) o workspace de demonstração com a suíte de projetos.

Uso local, sem tocar em produção:

    DATABASE_URL=sqlite:///./data/horariolivre.db \
        venv/bin/python scripts/seed_demo_projects.py

O script pode ser executado quantas vezes quiser: só cria o que ainda não existe.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy.orm import Session

from database import (
    Member,
    Project,  # noqa: F401  (garante import dos modelos)
    ScheduleEntry,
    Team,
    add_member,
    add_schedule_entry,
    add_team_member,
    create_team,
    create_workspace,
    get_engine,
    get_members,
    get_or_create_user,
    get_teams,
    get_workspace,
    init_db,
)
from models_projects import Label, Project as Proj, Task
import projects_db


MEMBROS = [
    ("Ana Souza", "Engenharia de Software", [[0, 1], [2, 3]]),
    ("Bruno Lima", "Ciência da Computação", [[1, 2], [4, 5]]),
    ("Carla Mendes", "Engenharia de Produção", [[0, 2], [3, 4]]),
    ("Diego Rocha", "Design", [[2, 4]]),
]

EQUIPES = ["Fuselagem", "Aviônica", "Documentação"]

TAREFAS = [
    # (título, descrição, prioridade, coluna, responsável, sprint, prazo)
    (
        "Definir escopo do MVP",
        "Alinhar **entregáveis** da primeira versão e critérios de aceite.",
        "alta", 0, ("member", 0), True, "2026-11-20",
    ),
    (
        "Modelar banco da suíte",
        "Tabelas de projetos, tarefas, sprints e vínculo com a escala.\n\n- `tasks`\n- `sprints`\n- `task_links`",
        "urgente", 1, ("team", 0), True, "2026-11-18",
    ),
    (
        "Tela de backlog priorizável",
        "Arrastar para reordenar e trocar sprint sem perder o contexto.",
        "media", 1, ("member", 1), True, "2026-11-25",
    ),
    (
        "Comentários com Markdown",
        "Sanitizar **no servidor** antes de renderizar. `html.escape` primeiro.",
        "media", 2, ("team", 1), True, "2026-11-22",
    ),
    (
        "Métricas de throughput e burndown",
        "Derivar de `activity_events` e tarefas concluídas.",
        "baixa", 2, ("member", 2), False, None,
    ),
    (
        "Documentar pausa do Supabase",
        "Runbook do free tier: reativação manual após 1 semana de inatividade.",
        "baixa", 0, ("team", 2), False, None,
    ),
    (
        "Vincular bloco da escala à tarefa",
        "Cada bloco de aula pode apontar para uma tarefa do projeto.",
        "alta", 3, ("team", 0), True, "2026-11-16",
    ),
]


def _workspace_demo():
    ws = get_workspace("demo")
    if ws:
        return ws
    user = get_or_create_user(
        "demo-owner", "demo@notimetorelax.local", "Demo Owner"
    )
    ws = create_workspace("Demo", owner_id=user.id)
    print(f"workspace criado: {ws.slug}")
    return ws


def _membros(ws):
    atuais = get_members(ws.id)
    if atuais:
        return atuais
    criados = []
    for nome, curso, busy in MEMBROS:
        membro, erro = add_member(ws.id, nome, curso, busy)
        if erro:
            raise SystemExit(f"falha ao criar membro {nome}: {erro}")
        criados.append(membro)
    print(f"{len(criados)} membros criados")
    return criados


def _equipes(ws, membros):
    atuais = get_teams(ws.id)
    if atuais:
        return atuais
    criadas = []
    for indice, nome in enumerate(EQUIPES):
        time = create_team(ws.id, nome)
        add_team_member(time.id, membros[indice % len(membros)].id, is_leader=True)
        if len(membros) > 1:
            add_team_member(time.id, membros[(indice + 1) % len(membros)].id)
        criadas.append(time)
    print(f"{len(criadas)} equipes criadas")
    return criadas


def _escala(ws, equipes):
    with Session(get_engine()) as sess:
        existentes = sess.query(ScheduleEntry).filter_by(workspace_id=ws.id).count()
    if existentes:
        return
    blocos = [
        (0, 0, 1, "Aula de projeto"),
        (0, 2, 3, "Revisão de escopo"),
        (1, 1, 2, "Integração"),
        (1, 3, 4, "Testes"),
        (2, 4, 5, "Entrega parcial"),
    ]
    for time, dia, slot, texto in blocos:
        add_schedule_entry(ws.id, equipes[time].id, dia, slot, texto)
    print(f"{len(blocos)} blocos criados na escala")


def _espacos(ws):
    atuais = projects_db.list_spaces(ws.id)
    if atuais:
        return atuais
    espacos = [
        ("Engenharia & Fuselagem", "Projetos estruturais e aerodinâmicos.", "#3ddbd9", "🚀"),
        ("Aviônica & Sistemas", "Telemetria, sensores e firmware embarcado.", "#ee5396", "⚡"),
        ("Gestão & Operações", "Planejamento, comunicação e suprimentos.", "#42be65", "📊"),
    ]
    criados = []
    for nome, desc, cor, icone in espacos:
        sp = projects_db.create_space(ws.id, nome, desc, color=cor, icon=icone)
        criados.append(sp)
    print(f"{len(criados)} setores/espaços criados")
    return criados


def _projeto(ws, espacos):
    with Session(get_engine()) as sess:
        existente = (
            sess.query(Proj).filter_by(workspace_id=ws.id, name="Suite de Produto").first()
        )
        if existente:
            if not existente.space_id and espacos:
                existente.space_id = espacos[0]["id"]
                sess.commit()
            return existente.to_dict()
    space_id = espacos[0]["id"] if espacos else None
    projeto = projects_db.create_project(
        ws.id,
        "Suite de Produto",
        "Kanban, backlog, sprints, comentários e links.",
        space_id=space_id,
    )
    print(f"projeto criado: {projeto['name']}")
    return projeto



def _labels(ws):
    with Session(get_engine()) as sess:
        existentes = {
            label.name for label in sess.query(Label).filter_by(workspace_id=ws.id).all()
        }
    desejadas = [("bug", "#ff6b6b"), ("melhoria", "#3ddbd9"), ("docs", "#d2a106")]
    for nome, cor in desejadas:
        if nome not in existentes:
            projects_db.create_label(ws.id, nome, cor)
    return projects_db.list_labels(ws.id)


def _tarefas(ws, membros, equipes, projeto, labels):
    with Session(get_engine()) as sess:
        total = sess.query(Task).filter_by(project_id=projeto["id"]).count()
    if total:
        print(f"projeto já tem {total} tarefas; nada a criar")
        return

    colunas = projects_db.list_columns(projeto["id"])
    sprint = None
    sprints = projects_db.list_sprints(projeto["id"], ws.id)
    if sprints:
        sprint = sprints[0]
    else:
        sprint = projects_db.create_sprint(
            projeto["id"], ws.id,
            "Sprint 1 — Fundação",
            "Fechar a base da suíte e validar o fluxo completo.",
            starts_on="2026-11-10",
            ends_on="2026-11-24",
        )
        sprint = projects_db.start_sprint(sprint["id"], projeto["id"], ws.id)
        print("sprint criada e iniciada")

    tarefas = []
    for indice, (titulo, descricao, prioridade, coluna, responsavel, na_sprint, prazo) in enumerate(TAREFAS):
        tipo, pos = responsavel
        payload = {
            "title": titulo,
            "description": descricao,
            "priority": prioridade,
            "column_id": colunas[coluna]["id"],
            "sprint_id": sprint["id"] if na_sprint else None,
            "due_date": prazo,
        }
        if tipo == "member":
            payload["assignee_member_id"] = membros[pos].id
        else:
            payload["assignee_team_id"] = equipes[pos].id
        tarefa, erro = projects_db.create_task(
            projeto["id"], ws.id, payload, actor_user_id=None
        )
        if erro:
            raise SystemExit(f"falha ao criar tarefa {titulo}: {erro}")
        tarefas.append(tarefa)
        if indice % 2 == 0 and labels:
            projects_db.set_task_labels(
                tarefa["id"], ws.id, [labels[indice % len(labels)]["id"]]
            )

    # Comentários, checklist, links e vínculo com a escala para o primeiro card.
    primeira = tarefas[0]
    projects_db.add_comment(
        primeira["id"], ws.id,
        "Priorizei esta tarefa na sprint. **Prazo:** sexta-feira.",
    )
    projects_db.add_checklist_item(primeira["id"], ws.id, "Levantar requisitos")
    projects_db.add_checklist_item(primeira["id"], ws.id, "Validar com a equipe")
    projects_db.add_task_link(
        primeira["id"], ws.id, "Guia do produto", "https://example.com/guia-produto"
    )
    projects_db.add_task_link(
        tarefas[1]["id"], ws.id, "Referência de Kanban", "https://example.com/kanban"
    )

    print(f"{len(tarefas)} tarefas criadas com comentários, checklist e links")


def main():
    init_db()
    ws = _workspace_demo()
    membros = _membros(ws)
    equipes = _equipes(ws, membros)
    _escala(ws, equipes)
    espacos = _espacos(ws)
    projeto = _projeto(ws, espacos)
    labels = _labels(ws)
    _tarefas(ws, membros, equipes, projeto, labels)
    print()
    print("Pronto. Abra:")
    print(f"  /workspace/{ws.slug}/projetos")

    print(f"  /workspace/{ws.slug}/escala")
    print(f"  /workspace/{ws.slug}")


if __name__ == "__main__":
    main()
