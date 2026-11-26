"""Modelos da suíte de gestão de trabalho (projetos, tarefas e sprints).

As tabelas são declaradas em um módulo separado e importadas no fim de
``database.py`` para que ``Base.metadata.create_all()`` as crie. O módulo usa
ForeignKeys textuais para ``workspaces``, ``users``, ``members`` e ``teams``,
que continuam declarados em ``database.py``.
"""

from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from db_base import Base


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat()


class Space(Base):
    """Espaço / Setor de uma equipe dentro do workspace.

    Donos e co-donos criam e administram os espaços (ex.: Fuselagem,
    Aviônica, Comercial, etc.). Projetos são organizados dentro de um espaço.
    """
    __tablename__ = "spaces"
    __table_args__ = (
        Index("ix_spaces_workspace", "workspace_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(nullable=False)
    description: Mapped[str] = mapped_column(default="")
    color: Mapped[str] = mapped_column(default="#3ddbd9")
    icon: Mapped[str] = mapped_column(default="folder")
    team_id: Mapped[int] = mapped_column(
        ForeignKey("teams.id", ondelete="SET NULL"), nullable=True, index=True
    )
    archived_at: Mapped[str] = mapped_column(nullable=True)
    created_at: Mapped[str] = mapped_column(default=_agora)
    updated_at: Mapped[str] = mapped_column(default=_agora)

    def to_dict(self):
        return {
            "id": self.id,
            "workspace_id": self.workspace_id,
            "name": self.name,
            "description": self.description,
            "color": self.color,
            "icon": self.icon,
            "team_id": self.team_id,
            "archived_at": self.archived_at,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class SpaceMember(Base):
    """Integrantes alocados a um espaço/setor da equipe."""
    __tablename__ = "space_members"
    __table_args__ = (
        UniqueConstraint("space_id", "member_id", name="uq_space_member"),
        Index("ix_space_members_space", "space_id"),
        Index("ix_space_members_member", "member_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    space_id: Mapped[int] = mapped_column(
        ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False
    )
    member_id: Mapped[int] = mapped_column(
        ForeignKey("members.id", ondelete="CASCADE"), nullable=False
    )
    is_lead: Mapped[bool] = mapped_column(default=False)
    role: Mapped[str] = mapped_column(default="member")
    created_at: Mapped[str] = mapped_column(default=_agora)

    def to_dict(self):
        role = self.role or ("manager" if self.is_lead else "member")
        return {
            "id": self.id,
            "space_id": self.space_id,
            "member_id": self.member_id,
            "is_lead": bool(self.is_lead) or role == "manager",
            "role": role,
            "created_at": self.created_at,
        }



class ProjectMember(Base):
    """Pessoas vinculadas a um projeto (herdadas da área, ajustáveis por projeto)."""
    __tablename__ = "project_members"
    __table_args__ = (
        UniqueConstraint("project_id", "member_id", name="uq_project_member"),
        Index("ix_project_members_project", "project_id"),
        Index("ix_project_members_member", "member_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    member_id: Mapped[int] = mapped_column(
        ForeignKey("members.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(default="member")
    is_relevant: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[str] = mapped_column(default=_agora)

    def to_dict(self):
        role = self.role if self.role in ("manager", "member") else "member"
        return {
            "id": self.id,
            "project_id": self.project_id,
            "member_id": self.member_id,
            "role": role,
            "is_relevant": bool(self.is_relevant),
            "created_at": self.created_at,
        }


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False
    )
    space_id: Mapped[int] = mapped_column(
        ForeignKey("spaces.id", ondelete="SET NULL"), index=True, nullable=True
    )
    name: Mapped[str] = mapped_column(nullable=False)
    description: Mapped[str] = mapped_column(default="")
    color: Mapped[str] = mapped_column(default="#3ddbd9")
    archived_at: Mapped[str] = mapped_column(nullable=True)
    created_at: Mapped[str] = mapped_column(default=_agora)
    updated_at: Mapped[str] = mapped_column(default=_agora)

    def to_dict(self):
        return {
            "id": self.id,
            "workspace_id": self.workspace_id,
            "space_id": self.space_id,
            "name": self.name,
            "description": self.description,
            "color": self.color,
            "archived_at": self.archived_at,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }



class ProjectColumn(Base):
    __tablename__ = "project_columns"
    __table_args__ = (
        Index("ix_project_columns_project_position", "project_id", "position"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(nullable=False)
    position: Mapped[int] = mapped_column(default=1024)
    wip_limit: Mapped[int] = mapped_column(nullable=True)
    is_done: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[str] = mapped_column(default=_agora)
    updated_at: Mapped[str] = mapped_column(default=_agora)

    def to_dict(self):
        return {
            "id": self.id,
            "project_id": self.project_id,
            "name": self.name,
            "position": self.position,
            "wip_limit": self.wip_limit,
            "is_done": bool(self.is_done),
        }


class Sprint(Base):
    __tablename__ = "sprints"
    __table_args__ = (
        Index("ix_sprints_project_status", "project_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(nullable=False)
    goal: Mapped[str] = mapped_column(default="")
    starts_on: Mapped[str] = mapped_column(nullable=True)
    ends_on: Mapped[str] = mapped_column(nullable=True)
    status: Mapped[str] = mapped_column(default="planned")  # planned|active|closed
    created_at: Mapped[str] = mapped_column(default=_agora)
    updated_at: Mapped[str] = mapped_column(default=_agora)

    def to_dict(self):
        return {
            "id": self.id,
            "project_id": self.project_id,
            "name": self.name,
            "goal": self.goal,
            "starts_on": self.starts_on,
            "ends_on": self.ends_on,
            "status": self.status,
        }


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        CheckConstraint(
            "(assignee_member_id IS NULL) OR (assignee_team_id IS NULL)",
            name="ck_tasks_assignee_xor",
        ),
        Index("ix_tasks_project_column_position", "project_id", "column_id", "position"),
        Index("ix_tasks_project_sprint", "project_id", "sprint_id"),
        Index("ix_tasks_assignee_member", "assignee_member_id"),
        Index("ix_tasks_assignee_team", "assignee_team_id"),
        Index("ix_tasks_due_date", "due_date"),
        Index("ix_tasks_completed_at", "completed_at"),
        Index("ix_tasks_parent", "parent_task_id"),
        CheckConstraint(
            "parent_task_id IS NULL OR parent_task_id <> id",
            name="ck_tasks_parent_not_self",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # column_id NULL => tarefa no backlog (fora do board).
    column_id: Mapped[int] = mapped_column(
        ForeignKey("project_columns.id", ondelete="SET NULL"), nullable=True, index=True
    )
    sprint_id: Mapped[int] = mapped_column(
        ForeignKey("sprints.id", ondelete="SET NULL"), nullable=True, index=True
    )
    parent_task_id: Mapped[int] = mapped_column(
        ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(nullable=False)
    description: Mapped[str] = mapped_column(default="")
    priority: Mapped[str] = mapped_column(default="media")
    assignee_member_id: Mapped[int] = mapped_column(
        ForeignKey("members.id", ondelete="SET NULL"), nullable=True
    )
    assignee_team_id: Mapped[int] = mapped_column(
        ForeignKey("teams.id", ondelete="SET NULL"), nullable=True
    )
    due_date: Mapped[str] = mapped_column(nullable=True)
    start_date: Mapped[str] = mapped_column(nullable=True)
    estimate: Mapped[float] = mapped_column(nullable=True)
    position: Mapped[int] = mapped_column(default=1024)
    version: Mapped[int] = mapped_column(default=1)
    created_by_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    completed_at: Mapped[str] = mapped_column(nullable=True)
    archived_at: Mapped[str] = mapped_column(nullable=True)
    created_at: Mapped[str] = mapped_column(default=_agora)
    updated_at: Mapped[str] = mapped_column(default=_agora)

    def to_dict(self):
        return {
            "id": self.id,
            "project_id": self.project_id,
            "column_id": self.column_id,
            "sprint_id": self.sprint_id,
            "parent_task_id": self.parent_task_id,
            "title": self.title,
            "description": self.description,
            "priority": self.priority,
            "assignee_member_id": self.assignee_member_id,
            "assignee_team_id": self.assignee_team_id,
            "due_date": self.due_date,
            "start_date": self.start_date,
            "estimate": self.estimate,
            "position": self.position,
            "version": self.version,
            "completed_at": self.completed_at,
            "archived_at": self.archived_at,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class Label(Base):
    __tablename__ = "labels"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "space_id", "name", name="uq_labels_workspace_space_name"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False
    )
    space_id: Mapped[int] = mapped_column(
        ForeignKey("spaces.id", ondelete="SET NULL"), index=True, nullable=True
    )
    name: Mapped[str] = mapped_column(nullable=False)
    color: Mapped[str] = mapped_column(default="#3ddbd9")
    created_at: Mapped[str] = mapped_column(default=_agora)

    def to_dict(self):
        return {
            "id": self.id,
            "workspace_id": self.workspace_id,
            "space_id": self.space_id,
            "name": self.name,
            "color": self.color,
        }


class TaskLabel(Base):
    __tablename__ = "task_labels"
    __table_args__ = (
        UniqueConstraint("task_id", "label_id", name="uq_task_labels_task_label"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), index=True, nullable=False
    )
    label_id: Mapped[int] = mapped_column(
        ForeignKey("labels.id", ondelete="CASCADE"), index=True, nullable=False
    )


class TaskAssignee(Base):
    __tablename__ = "task_assignees"
    __table_args__ = (
        UniqueConstraint("task_id", "member_id", name="uq_task_assignees_task_member"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), index=True, nullable=False
    )
    member_id: Mapped[int] = mapped_column(
        ForeignKey("members.id", ondelete="CASCADE"), index=True, nullable=False
    )


class ChecklistItem(Base):
    __tablename__ = "checklist_items"
    __table_args__ = (
        Index("ix_checklist_items_task_position", "task_id", "position"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), index=True, nullable=False
    )
    text: Mapped[str] = mapped_column(nullable=False)
    done: Mapped[bool] = mapped_column(default=False)
    position: Mapped[int] = mapped_column(default=1024)
    created_at: Mapped[str] = mapped_column(default=_agora)

    def to_dict(self):
        return {
            "id": self.id,
            "task_id": self.task_id,
            "text": self.text,
            "done": bool(self.done),
            "position": self.position,
        }


class TaskDependency(Base):
    __tablename__ = "task_dependencies"
    __table_args__ = (
        UniqueConstraint("task_id", "depends_on_task_id", name="uq_task_dependencies"),
        CheckConstraint("task_id <> depends_on_task_id", name="ck_task_dependencies_self"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), index=True, nullable=False
    )
    depends_on_task_id: Mapped[int] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), index=True, nullable=False
    )


class Comment(Base):
    __tablename__ = "comments"
    __table_args__ = (
        Index("ix_comments_task_created", "task_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), index=True, nullable=False
    )
    author_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    body: Mapped[str] = mapped_column(default="")
    created_at: Mapped[str] = mapped_column(default=_agora)
    updated_at: Mapped[str] = mapped_column(default=_agora)


class TaskLink(Base):
    __tablename__ = "task_links"
    __table_args__ = (
        Index("ix_task_links_task", "task_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), index=True, nullable=False
    )
    title: Mapped[str] = mapped_column(default="")
    url: Mapped[str] = mapped_column(nullable=False)
    created_by_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[str] = mapped_column(default=_agora)

    def to_dict(self):
        return {
            "id": self.id,
            "task_id": self.task_id,
            "title": self.title,
            "url": self.url,
            "created_at": self.created_at,
        }


class ActivityEvent(Base):
    __tablename__ = "activity_events"
    __table_args__ = (
        Index("ix_activity_workspace_created", "workspace_id", "created_at"),
        Index("ix_activity_project_created", "project_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False
    )
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    actor_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    entity_type: Mapped[str] = mapped_column(default="task")
    entity_id: Mapped[int] = mapped_column(nullable=True)
    action: Mapped[str] = mapped_column(default="")
    payload: Mapped[str] = mapped_column(default="{}")
    created_at: Mapped[str] = mapped_column(default=_agora)


class Watcher(Base):
    __tablename__ = "watchers"
    __table_args__ = (
        UniqueConstraint("task_id", "user_id", name="uq_watchers_task_user"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    created_at: Mapped[str] = mapped_column(default=_agora)


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notifications_user_created", "user_id", "created_at"),
        Index("ix_notifications_user_read", "user_id", "read_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    type: Mapped[str] = mapped_column(default="info")
    payload: Mapped[str] = mapped_column(default="{}")
    read_at: Mapped[str] = mapped_column(nullable=True)
    dedupe_key: Mapped[str] = mapped_column(nullable=True, index=True)
    created_at: Mapped[str] = mapped_column(default=_agora)


class NotificationPreference(Base):
    """Preferência de canal por tipo de notificação.

    ``tipo == '*'`` guarda o padrão do workspace para o usuário. ``canal``
    nulo nessa linha significa "sem sobrescrita" (usado apenas para registrar
    a última verificação de prazos).
    """

    __tablename__ = "notification_preferences"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "user_id", "tipo",
            name="uq_notification_pref_ws_user_tipo",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    tipo: Mapped[str] = mapped_column(default="*", nullable=False)
    canal: Mapped[str] = mapped_column(nullable=True, default="inapp")
    last_deadline_check: Mapped[str] = mapped_column(nullable=True)


class AutomationRule(Base):
    __tablename__ = "automation_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(nullable=False)
    trigger: Mapped[str] = mapped_column(default="task.created")
    conditions: Mapped[str] = mapped_column(default="{}")
    actions: Mapped[str] = mapped_column(default="[]")
    enabled: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[str] = mapped_column(default=_agora)

    def to_dict(self):
        return {
            "id": self.id,
            "project_id": self.project_id,
            "name": self.name,
            "trigger": self.trigger,
            "conditions": self.conditions,
            "actions": self.actions,
            "enabled": bool(self.enabled),
        }


class SavedFilter(Base):
    __tablename__ = "saved_filters"
    __table_args__ = (
        UniqueConstraint("workspace_id", "user_id", "name", name="uq_saved_filters"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(nullable=False)
    query: Mapped[str] = mapped_column(default="{}")
    created_at: Mapped[str] = mapped_column(default=_agora)


class TimeEntry(Base):
    """Registro de tempo trabalhado por usuário em uma tarefa."""
    __tablename__ = "time_entries"
    __table_args__ = (
        Index("ix_time_entries_task_started", "task_id", "started_at"),
        Index("ix_time_entries_user_started", "user_id", "started_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    started_at: Mapped[str] = mapped_column(default=_agora)
    ended_at: Mapped[str] = mapped_column(nullable=True)
    duration_seconds: Mapped[int] = mapped_column(default=0)
    description: Mapped[str] = mapped_column(default="")
    status: Mapped[str] = mapped_column(default="running")  # running|paused|stopped
    accumulated_seconds: Mapped[int] = mapped_column(default=0)
    resumed_at: Mapped[str] = mapped_column(nullable=True)
    idle_seconds: Mapped[int] = mapped_column(default=0)
    source: Mapped[str] = mapped_column(default="timer")  # timer|manual

    def to_dict(self):
        return {
            "id": self.id,
            "task_id": self.task_id,
            "user_id": self.user_id,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "duration_seconds": self.duration_seconds,
            "description": self.description,
            "status": self.status or "running",
            "accumulated_seconds": int(self.accumulated_seconds or 0),
            "resumed_at": self.resumed_at,
            "idle_seconds": int(self.idle_seconds or 0),
            "source": self.source or "timer",
        }
