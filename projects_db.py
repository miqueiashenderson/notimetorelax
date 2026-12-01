"""Camada de dados da suíte de projetos.

Concentra consultas e regras que não dependem de HTTP. As rotas em ``main.py``
apenas validam permissões/dados de entrada e chamam estas funções.
"""

import json
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlparse

from sqlalchemy import Integer, case, exists, func, or_
from sqlalchemy.orm import Session

from database import CORES, Member, ScheduleEntry, Team, TeamMember, User, get_engine
from app.core.date_format import formatar_data_br
from app.services.email import notify_task_assigned
from markdown_util import plain_summary, render_markdown
from models_projects import (
    ActivityEvent,
    AutomationRule,
    ChecklistItem,
    Comment,
    Label,
    Notification,
    NotificationPreference,
    Project,
    ProjectColumn,
    ProjectMember,
    SavedFilter,
    Space,
    SpaceMember,
    Sprint,
    Task,
    TaskDependency,
    TaskLabel,
    TaskAssignee,
    TaskLink,
    TimeEntry,
    Watcher,
)


PRIORITIES = ("baixa", "media", "alta", "urgente")
SPRINT_STATUSES = ("planned", "active", "closed")
AUTOMATION_TRIGGERS = ("task.created",)
AUTOMATION_ACTIONS = ("set_priority", "add_label")
DEFAULT_COLUMNS = (
    ("A fazer", False),
    ("Em andamento", False),
    ("Revisão", False),
    ("Concluído", True),
)
POSITION_STEP = 1024
MAX_TITLE = 180
MAX_DESCRIPTION = 20000
MAX_COMMENT = 10000
MAX_URL = 2048


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat()


def _texto(valor, limite: int = MAX_TITLE) -> str:
    if valor is None:
        return ""
    texto = str(valor).strip()
    texto = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", texto)
    return texto[:limite]


def _texto_longo(valor, limite: int = MAX_DESCRIPTION) -> str:
    if valor is None:
        return ""
    texto = str(valor).replace("\r\n", "\n").replace("\r", "\n").strip()
    texto = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", texto)
    return texto[:limite]


def _data(valor):
    """Valida uma data YYYY-MM-DD. Retorna None para vazio e False para inválida."""
    if valor in (None, ""):
        return None
    try:
        return date.fromisoformat(str(valor)).isoformat()
    except ValueError:
        return False


def _numero(valor):
    if valor in (None, ""):
        return None
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return False
    import math
    if not math.isfinite(numero):
        return False
    return numero if numero >= 0 else False


def url_segura(valor: str) -> bool:
    if not isinstance(valor, str) or len(valor) > MAX_URL:
        return False
    if re.search(r"[\s\x00-\x1f]", valor):
        return False
    try:
        partes = urlparse(valor)
    except ValueError:
        return False
    return partes.scheme in {"http", "https"} and bool(partes.netloc)


def _cor_por_indice(indice: int) -> str:
    return CORES[indice % len(CORES)]


def _registrar_atividade(
    sess,
    workspace_id: int,
    project_id,
    actor_user_id,
    entity_type: str,
    entity_id,
    action: str,
    payload=None,
):
    sess.add(
        ActivityEvent(
            workspace_id=workspace_id,
            project_id=project_id,
            actor_user_id=actor_user_id,
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            payload=json.dumps(payload or {}, ensure_ascii=False),
        )
    )


CANAIS_NOTIFICACAO = ("inapp", "email", "ambos", "off")


def _preferencia_canal(sess, workspace_id: int, user_id, tipo: str) -> str:
    resultado = "ambos" if tipo == "assignment" else "inapp"
    especifica = (
        sess.query(NotificationPreference)
        .filter_by(workspace_id=workspace_id, user_id=user_id, tipo=tipo)
        .first()
    )
    if especifica and especifica.canal in CANAIS_NOTIFICACAO:
        resultado = especifica.canal
    else:
        geral = (
            sess.query(NotificationPreference)
            .filter_by(workspace_id=workspace_id, user_id=user_id, tipo="*")
            .first()
        )
        if geral and geral.canal in CANAIS_NOTIFICACAO:
            resultado = geral.canal
    return resultado


def _canal_permitido(sess, workspace_id: int, user_id, tipo: str, canal: str) -> bool:
    preferencia = _preferencia_canal(sess, workspace_id, user_id, tipo)
    return preferencia == "ambos" or preferencia == canal


def _notificar(sess, workspace_id: int, user_id, tipo: str, payload, dedupe_key=None):
    """Cria a notificação respeitando a preferência de canal do destinatário."""
    if user_id and _canal_permitido(sess, workspace_id, user_id, tipo, "inapp"):
        duplicada = False
        if dedupe_key:
            duplicada = (
                sess.query(Notification.id)
                .filter_by(
                    workspace_id=workspace_id,
                    user_id=user_id,
                    dedupe_key=dedupe_key,
                )
                .first()
                is not None
            )
        if not duplicada:
            sess.add(
                Notification(
                    workspace_id=workspace_id,
                    user_id=user_id,
                    type=tipo,
                    payload=json.dumps(payload or {}, ensure_ascii=False),
                    dedupe_key=dedupe_key,
                )
            )


def _membros_do_time(sess, team_id: int):
    return (
        sess.query(Member.user_id)
        .join(TeamMember, TeamMember.member_id == Member.id)
        .filter(TeamMember.team_id == team_id, Member.user_id.isnot(None))
        .all()
    )


def _normalizar_mencao(valor: str) -> str:
    texto = unicodedata.normalize("NFKD", valor).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9._@-]", "", texto.lower()).lstrip("@")


def _usuarios_mencionados(sess, workspace_id: int, texto: str) -> set[int]:
    mencionados = set()
    tokens = re.findall(r"@[\w.+-]+(?:@[\w.-]+)?", texto or "", flags=re.UNICODE)
    if tokens:
        membros = (
            sess.query(Member, User)
            .join(User, Member.user_id == User.id)
            .filter(Member.workspace_id == workspace_id)
            .all()
        )
        por_chave = {}
        for membro, usuario in membros:
            email = _normalizar_mencao(usuario.google_email)
            nome = _normalizar_mencao(membro.name).replace(" ", "")
            por_chave[email] = usuario.id
            if nome:
                por_chave[nome] = usuario.id
        for token in tokens:
            chave = _normalizar_mencao(token)
            if chave in por_chave:
                mencionados.add(por_chave[chave])
    return mencionados


def delete_workspace_data(workspace_id: int, sess=None):
    """Remove todos os dados do módulo de projetos de um workspace.

    Usado por ``database.delete_workspace``. Funciona mesmo em bancos SQLite
    antigos, nos quais as cascatas podem não estar ativas.
    """
    if sess is None:
        with Session(get_engine()) as propria:
            delete_workspace_data(workspace_id, sess=propria)
            propria.commit()
        return

    projeto_ids = [
        row[0]
        for row in sess.query(Project.id).filter_by(workspace_id=workspace_id).all()
    ]
    tarefa_ids = []
    if projeto_ids:
        tarefa_ids = [
            row[0]
            for row in sess.query(Task.id)
            .filter(Task.project_id.in_(projeto_ids))
            .all()
        ]
    if tarefa_ids:
        for modelo in (Comment, TaskLink, ChecklistItem, TaskLabel, TaskAssignee, Watcher, TimeEntry):
            sess.query(modelo).filter(modelo.task_id.in_(tarefa_ids)).delete(
                synchronize_session=False
            )
        sess.query(TaskDependency).filter(
            or_(
                TaskDependency.task_id.in_(tarefa_ids),
                TaskDependency.depends_on_task_id.in_(tarefa_ids),
            )
        ).delete(synchronize_session=False)
        sess.query(ScheduleEntry).filter(
            ScheduleEntry.task_id.in_(tarefa_ids)
        ).update({ScheduleEntry.task_id: None}, synchronize_session=False)
        sess.query(Task).filter(Task.id.in_(tarefa_ids)).delete(
            synchronize_session=False
        )
    if projeto_ids:
        sess.query(ActivityEvent).filter(
            ActivityEvent.project_id.in_(projeto_ids)
        ).delete(synchronize_session=False)
        sess.query(AutomationRule).filter(
            AutomationRule.project_id.in_(projeto_ids)
        ).delete(synchronize_session=False)
        sess.query(Sprint).filter(Sprint.project_id.in_(projeto_ids)).delete(
            synchronize_session=False
        )
        sess.query(ProjectColumn).filter(
            ProjectColumn.project_id.in_(projeto_ids)
        ).delete(synchronize_session=False)
        sess.query(Project).filter(Project.id.in_(projeto_ids)).delete(
            synchronize_session=False
        )
    sess.query(Notification).filter_by(workspace_id=workspace_id).delete(
        synchronize_session=False
    )
    sess.query(ActivityEvent).filter_by(workspace_id=workspace_id).delete(
        synchronize_session=False
    )
    sess.query(SavedFilter).filter_by(workspace_id=workspace_id).delete(
        synchronize_session=False
    )
    sess.query(SpaceMember).filter(
        SpaceMember.space_id.in_(
            sess.query(Space.id).filter_by(workspace_id=workspace_id)
        )
    ).delete(synchronize_session=False)
    sess.query(Space).filter_by(workspace_id=workspace_id).delete(
        synchronize_session=False
    )
    sess.query(Label).filter_by(workspace_id=workspace_id).delete(
        synchronize_session=False
    )


def remove_member_references(member_id: int, sess=None):
    """Limpa vínculos de um integrante removido (áreas, watchers, tarefas)."""
    if sess is None:
        with Session(get_engine()) as propria:
            remove_member_references(member_id, sess=propria)
            propria.commit()
        return
    sess.query(SpaceMember).filter_by(member_id=member_id).delete(
        synchronize_session=False
    )
    sess.query(Task).filter_by(assignee_member_id=member_id).update(
        {Task.assignee_member_id: None}, synchronize_session=False
    )
    sess.query(TaskAssignee).filter_by(member_id=member_id).delete(
        synchronize_session=False
    )


# ─── Áreas (Spaces) ──────────────────────────────────────────────────────────


def list_spaces(workspace_id: int, incluir_arquivados: bool = False):
    with Session(get_engine()) as sess:
        query = sess.query(Space).filter_by(workspace_id=workspace_id)
        if not incluir_arquivados:
            query = query.filter(Space.archived_at.is_(None))
        espacos = query.order_by(func.lower(Space.name)).all()

        linhas = (
            sess.query(
                Project.space_id,
                func.count(Project.id),
            )
            .filter(
                Project.workspace_id == workspace_id,
                Project.archived_at.is_(None),
                Project.space_id.isnot(None),
            )
            .group_by(Project.space_id)
            .all()
        )
        total_por_espaco = {linha[0]: int(linha[1] or 0) for linha in linhas}

        space_ids = [s.id for s in espacos]
        membros_por_espaco: dict[int, list] = {}
        if space_ids:
            sm_rows = (
                sess.query(SpaceMember, Member)
                .join(Member, Member.id == SpaceMember.member_id)
                .filter(SpaceMember.space_id.in_(space_ids))
                .all()
            )
            for sm, m in sm_rows:
                role = _space_role(sm)
                membros_por_espaco.setdefault(sm.space_id, []).append({
                    "id": m.id,
                    "name": m.name,
                    "color": m.color,
                    "is_lead": role == "manager",
                    "role": role,
                })
            for sid in membros_por_espaco:
                membros_por_espaco[sid].sort(key=lambda x: (0 if x["role"] == "manager" else 1, (x["name"] or "").lower()))

        saida = []
        for espaco in espacos:
            dados = espaco.to_dict()
            dados["project_count"] = total_por_espaco.get(espaco.id, 0)
            dados["members"] = membros_por_espaco.get(espaco.id, [])
            dados["members_count"] = len(dados["members"])
            saida.append(dados)
        return saida


def get_space(space_id: int, workspace_id: int):
    if not isinstance(space_id, int):
        return None
    with Session(get_engine()) as sess:
        espaco = (
            sess.query(Space)
            .filter_by(id=space_id, workspace_id=workspace_id)
            .first()
        )
        if not espaco:
            return None
        dados = espaco.to_dict()
        dados["project_count"] = (
            sess.query(Project)
            .filter_by(space_id=espaco.id, workspace_id=workspace_id, archived_at=None)
            .count()
        )
        dados["members"] = list_space_members(space_id, workspace_id)
        dados["members_count"] = len(dados["members"])
        return dados


def create_space(
    workspace_id: int,
    name: str,
    description: str = "",
    color: str | None = None,
    icon: str = "folder",
    team_id: int | None = None,
    members: list | None = None,
    actor_user_id=None,
):
    nome = _texto(name, 80)
    if not nome:
        return None
    with Session(get_engine()) as sess:
        total = sess.query(Space).filter_by(workspace_id=workspace_id).count()
        espaco = Space(
            workspace_id=workspace_id,
            name=nome,
            description=_texto_longo(description, 1000),
            color=color or _cor_por_indice(total),
            icon=_texto(icon, 20) or "folder",
            team_id=team_id if isinstance(team_id, int) else None,
        )
        sess.add(espaco)
        sess.flush()
        # Se associou equipe, adiciona membros da equipe à área automaticamente
        if espaco.team_id:
            team_members = sess.query(TeamMember).filter_by(team_id=espaco.team_id).all()
            for tm in team_members:
                papel = "manager" if tm.is_leader else "member"
                sess.add(SpaceMember(space_id=espaco.id, member_id=tm.member_id, is_lead=papel == "manager", role=papel))
        if isinstance(members, list):
            existentes = {
                sm.member_id for sm in sess.query(SpaceMember).filter_by(space_id=espaco.id).all()
            }
            for item in members:
                if not isinstance(item, dict):
                    continue
                mid = item.get("member_id")
                if not isinstance(mid, int) or mid in existentes:
                    continue
                membro = sess.query(Member).filter_by(id=mid, workspace_id=workspace_id).first()
                if not membro:
                    continue
                papel = item.get("role")
                if papel not in ("manager", "member"):
                    papel = "manager" if bool(item.get("is_lead")) else "member"
                sess.add(SpaceMember(space_id=espaco.id, member_id=mid, is_lead=papel == "manager", role=papel))
                existentes.add(mid)
        _registrar_atividade(
            sess, workspace_id, None, actor_user_id, "space", espaco.id,
            "space.created", {"name": espaco.name},
        )
        sess.commit()
        sess.refresh(espaco)
        dados = espaco.to_dict()
        dados["project_count"] = 0
        dados["members"] = list_space_members(espaco.id, workspace_id)
        dados["members_count"] = len(dados["members"])
        return dados


def update_space(space_id: int, workspace_id: int, data: dict, actor_user_id=None):
    if not isinstance(space_id, int):
        return None
    with Session(get_engine()) as sess:
        espaco = (
            sess.query(Space)
            .filter_by(id=space_id, workspace_id=workspace_id)
            .first()
        )
        if not espaco:
            return None
        alterados = {}
        if "name" in data:
            nome = _texto(data.get("name"), 80)
            if nome:
                espaco.name = nome
                alterados["name"] = nome
        if "description" in data:
            espaco.description = _texto_longo(data.get("description"), 1000)
            alterados["description"] = espaco.description
        if "color" in data and data.get("color"):
            espaco.color = str(data["color"])[:20]
            alterados["color"] = espaco.color
        if "icon" in data and data.get("icon"):
            espaco.icon = _texto(data["icon"], 20)
            alterados["icon"] = espaco.icon
        if "team_id" in data:
            t_id = data.get("team_id")
            equipe = None
            if t_id:
                if isinstance(t_id, int) and not isinstance(t_id, bool):
                    equipe = (
                        sess.query(Team)
                        .filter_by(id=t_id, workspace_id=workspace_id)
                        .first()
                    )
                if equipe is None:
                    return None
            if equipe is not None:
                espaco.team_id = equipe.id
            else:
                espaco.team_id = None
            alterados["team_id"] = espaco.team_id
        if "archived" in data:
            arquivado = bool(data["archived"])
            espaco.archived_at = _agora() if arquivado else None
            alterados["archived"] = arquivado
        espaco.updated_at = _agora()
        _registrar_atividade(
            sess, workspace_id, None, actor_user_id, "space", espaco.id,
            "space.updated", alterados,
        )
        sess.commit()
        sess.refresh(espaco)
        dados = espaco.to_dict()
        dados["project_count"] = (
            sess.query(Project)
            .filter_by(space_id=espaco.id, workspace_id=workspace_id, archived_at=None)
            .count()
        )
        dados["members"] = list_space_members(space_id, workspace_id)
        dados["members_count"] = len(dados["members"])
        return dados


def delete_space(space_id: int, workspace_id: int, actor_user_id=None) -> bool:
    if not isinstance(space_id, int):
        return False
    with Session(get_engine()) as sess:
        espaco = (
            sess.query(Space)
            .filter_by(id=space_id, workspace_id=workspace_id)
            .first()
        )
        if not espaco:
            return False
        # Desassocia projetos e etiquetas deste espaço para não perdê-los.
        sess.query(Project).filter_by(space_id=space_id, workspace_id=workspace_id).update(
            {"space_id": None}
        )
        sess.query(Label).filter_by(space_id=space_id, workspace_id=workspace_id).update(
            {"space_id": None}
        )
        sess.query(SpaceMember).filter_by(space_id=space_id).delete(
            synchronize_session=False
        )
        _registrar_atividade(
            sess, workspace_id, None, actor_user_id, "space", space_id,
            "space.deleted", {"name": espaco.name},
        )
        sess.delete(espaco)
        sess.commit()
        return True


def _space_role(sm) -> str:
    role = getattr(sm, "role", None) or ("manager" if getattr(sm, "is_lead", False) else "member")
    if role not in ("manager", "member"):
        role = "member"
    return role


def is_space_lead(space_id: int, user_id: int, workspace_id: int) -> bool:
    """Verifica se o usuário é gerente da área informada."""
    if not user_id or not space_id:
        return False
    with Session(get_engine()) as sess:
        row = (
            sess.query(SpaceMember.id)
            .join(Member, SpaceMember.member_id == Member.id)
            .filter(
                SpaceMember.space_id == space_id,
                Member.user_id == user_id,
                Member.workspace_id == workspace_id,
            )
            .filter(
                (SpaceMember.role == "manager") | (SpaceMember.is_lead.is_(True))
            )
            .first()
        )
        return row is not None


def list_space_members(space_id: int, workspace_id: int):
    if not isinstance(space_id, int):
        return []
    with Session(get_engine()) as sess:
        espaco = sess.query(Space).filter_by(id=space_id, workspace_id=workspace_id).first()
        if not espaco:
            return []
        rows = (
            sess.query(SpaceMember, Member)
            .join(Member, Member.id == SpaceMember.member_id)
            .filter(SpaceMember.space_id == space_id)
            .all()
        )
        saida = []
        for sm, m in rows:
            role = _space_role(sm)
            saida.append({
                "id": sm.id,
                "space_id": sm.space_id,
                "member_id": m.id,
                "name": m.name,
                "course": m.course,
                "color": m.color,
                "is_lead": role == "manager",
                "role": role,
                "created_at": sm.created_at,
            })
        saida.sort(key=lambda x: (0 if x["role"] == "manager" else 1, (x["name"] or "").lower()))
        return saida


def add_space_member(
    space_id: int,
    workspace_id: int,
    member_id: int,
    is_lead: bool = False,
    role: str | None = None,
    actor_user_id=None,
):
    if not isinstance(space_id, int) or not isinstance(member_id, int):
        return None, "ID inválido."
    papel = role if role in ("manager", "member") else ("manager" if is_lead else "member")
    with Session(get_engine()) as sess:
        espaco = sess.query(Space).filter_by(id=space_id, workspace_id=workspace_id).first()
        if not espaco:
            return None, "Área não encontrada."
        membro = sess.query(Member).filter_by(id=member_id, workspace_id=workspace_id).first()
        if not membro:
            return None, "Membro não encontrado neste workspace."
        existente = sess.query(SpaceMember).filter_by(space_id=space_id, member_id=member_id).first()
        projetos_area = sess.query(Project.id).filter_by(space_id=space_id, workspace_id=workspace_id).all()
        projeto_ids = [p.id for p in projetos_area]
        if existente:
            existente.role = papel
            existente.is_lead = papel == "manager"
            if projeto_ids:
                pms = sess.query(ProjectMember).filter(
                    ProjectMember.project_id.in_(projeto_ids),
                    ProjectMember.member_id == member_id,
                ).all()
                for pm in pms:
                    pm.role = papel
            sess.commit()
            sess.refresh(existente)
            return {
                "id": existente.id,
                "space_id": space_id,
                "member_id": membro.id,
                "name": membro.name,
                "color": membro.color,
                "is_lead": existente.is_lead,
                "role": _space_role(existente),
            }, None
        sm = SpaceMember(space_id=space_id, member_id=member_id, is_lead=papel == "manager", role=papel)
        sess.add(sm)
        for pid in projeto_ids:
            ja = sess.query(ProjectMember).filter_by(project_id=pid, member_id=member_id).first()
            if not ja:
                sess.add(ProjectMember(project_id=pid, member_id=member_id, role=papel, is_relevant=True))
        _registrar_atividade(
            sess, workspace_id, None, actor_user_id, "space", space_id,
            "space.member_added", {"member_id": member_id, "name": membro.name, "role": papel},
        )
        sess.commit()
        sess.refresh(sm)
        return {
            "id": sm.id,
            "space_id": space_id,
            "member_id": membro.id,
            "name": membro.name,
            "color": membro.color,
            "is_lead": sm.is_lead,
            "role": _space_role(sm),
        }, None


def entrar_espaco(space_id: int, workspace_id: int, user_id: int, actor_user_id=None):
    """
    Vincula o próprio usuário à área como membro comum.

    O membro é resolvido pelo usuário autenticado: o cliente não informa nem
    member_id nem papel. Um vínculo existente é devolvido sem alteração de papel.
    """
    if not isinstance(space_id, int) or not isinstance(user_id, int):
        return None, "ID inválido."
    with Session(get_engine()) as sess:
        espaco = sess.query(Space).filter_by(
            id=space_id, workspace_id=workspace_id, archived_at=None
        ).first()
        if not espaco:
            return None, "Área não encontrada."
        membro = sess.query(Member).filter_by(workspace_id=workspace_id, user_id=user_id).first()
        if not membro:
            return None, "Seu usuário ainda não está cadastrado como membro neste workspace."
        existente = sess.query(SpaceMember).filter_by(space_id=space_id, member_id=membro.id).first()
        if existente:
            return {
                "id": existente.id,
                "space_id": space_id,
                "member_id": membro.id,
                "name": membro.name,
                "color": membro.color,
                "is_lead": existente.is_lead,
                "role": _space_role(existente),
                "ja_era_membro": True,
            }, None
        outra_area = (
            sess.query(Space)
            .join(SpaceMember, SpaceMember.space_id == Space.id)
            .filter(
                SpaceMember.member_id == membro.id,
                Space.workspace_id == workspace_id,
                Space.archived_at.is_(None),
                Space.id != space_id,
            )
            .first()
        )
        if outra_area:
            return None, "Você já está cadastrado na área " + (outra_area.name or "") + "."
        projeto_ids = [
            p.id for p in sess.query(Project.id)
            .filter_by(space_id=space_id, workspace_id=workspace_id)
            .all()
        ]
        vinculo = SpaceMember(space_id=space_id, member_id=membro.id, is_lead=False, role="member")
        sess.add(vinculo)
        for pid in projeto_ids:
            ja = sess.query(ProjectMember).filter_by(project_id=pid, member_id=membro.id).first()
            if not ja:
                sess.add(ProjectMember(project_id=pid, member_id=membro.id, role="member", is_relevant=True))
        _registrar_atividade(
            sess, workspace_id, None, actor_user_id, "space", space_id,
            "space.self_joined", {"member_id": membro.id, "name": membro.name},
        )
        sess.commit()
        sess.refresh(vinculo)
        return {
            "id": vinculo.id,
            "space_id": space_id,
            "member_id": membro.id,
            "name": membro.name,
            "color": membro.color,
            "is_lead": vinculo.is_lead,
            "role": _space_role(vinculo),
            "ja_era_membro": False,
        }, None


def get_space_member_emails(space_id: int, workspace_id: int) -> list[str]:
    """
    Retorna lista de google_email dos membros da área que possuem conta vinculada (User).
    Usado para notificações por e-mail.
    """
    if not isinstance(space_id, int):
        return []
    from database import User  # import local para evitar ciclo
    with Session(get_engine()) as sess:
        rows = (
            sess.query(User.google_email)
            .join(Member, Member.user_id == User.id)
            .join(SpaceMember, SpaceMember.member_id == Member.id)
            .filter(
                SpaceMember.space_id == space_id,
                Member.workspace_id == workspace_id,
                User.google_email.isnot(None),
            )
            .all()
        )
        return [r.google_email for r in rows if r.google_email]


def remove_space_member(space_id: int, workspace_id: int, member_id: int, actor_user_id=None) -> bool:
    if not isinstance(space_id, int) or not isinstance(member_id, int):
        return False
    with Session(get_engine()) as sess:
        espaco = sess.query(Space).filter_by(id=space_id, workspace_id=workspace_id).first()
        if not espaco:
            return False
        sm = sess.query(SpaceMember).filter_by(space_id=space_id, member_id=member_id).first()
        if not sm:
            return False
        membro = sess.query(Member).filter_by(id=member_id).first()
        nome = membro.name if membro else f"Membro {member_id}"
        projeto_ids = [p.id for p in sess.query(Project.id).filter_by(space_id=space_id, workspace_id=workspace_id).all()]
        if projeto_ids:
            sess.query(ProjectMember).filter(
                ProjectMember.project_id.in_(projeto_ids),
                ProjectMember.member_id == member_id,
            ).delete(synchronize_session=False)
        sess.delete(sm)
        _registrar_atividade(
            sess, workspace_id, None, actor_user_id, "space", space_id,
            "space.member_removed", {"member_id": member_id, "name": nome},
        )
        sess.commit()
        return True


def list_project_members(project_id: int, workspace_id: int):
    if not isinstance(project_id, int):
        return []
    with Session(get_engine()) as sess:
        projeto = _projeto_do_workspace(sess, project_id, workspace_id)
        if not projeto:
            return []
        rows = (
            sess.query(ProjectMember, Member)
            .join(Member, Member.id == ProjectMember.member_id)
            .filter(ProjectMember.project_id == project_id)
            .all()
        )
        saida = []
        for pm, m in rows:
            role = pm.role if pm.role in ("manager", "member") else "member"
            saida.append({
                "id": pm.id,
                "project_id": project_id,
                "member_id": m.id,
                "name": m.name,
                "color": m.color,
                "role": role,
                "is_lead": role == "manager",
                "is_relevant": bool(pm.is_relevant),
            })
        saida.sort(key=lambda x: (0 if x["role"] == "manager" else 1, 0 if x["is_relevant"] else 1, (x["name"] or "").lower()))
        return saida


def set_project_member_relevance(project_id: int, workspace_id: int, member_id: int, is_relevant: bool, actor_user_id=None):
    if not isinstance(project_id, int) or not isinstance(member_id, int):
        return None, "ID inválido."
    with Session(get_engine()) as sess:
        projeto = _projeto_do_workspace(sess, project_id, workspace_id)
        if not projeto:
            return None, "Projeto não encontrado."
        pm = sess.query(ProjectMember).filter_by(project_id=project_id, member_id=member_id).first()
        if not pm:
            return None, "Pessoa não encontrada no projeto."
        pm.is_relevant = bool(is_relevant)
        sess.commit()
        sess.refresh(pm)
        return {"ok": True, "is_relevant": bool(pm.is_relevant)}, None


def ensure_project_members_from_space(project_id: int, workspace_id: int):
    with Session(get_engine()) as sess:
        projeto = _projeto_do_workspace(sess, project_id, workspace_id)
        if not projeto or not projeto.space_id:
            return 0
        membros_area = sess.query(SpaceMember).filter_by(space_id=projeto.space_id).all()
        existentes = {
            r.member_id for r in sess.query(ProjectMember).filter_by(project_id=project_id).all()
        }
        criados = 0
        for sm in membros_area:
            if sm.member_id in existentes:
                continue
            papel = _space_role(sm)
            sess.add(ProjectMember(project_id=project_id, member_id=sm.member_id, role=papel, is_relevant=True))
            criados += 1
        if criados:
            sess.commit()
        return criados


def get_space_board(space_id: int, workspace_id: int, filtros=None):
    with Session(get_engine()) as sess:
        espaco = sess.query(Space).filter_by(id=space_id, workspace_id=workspace_id).first()
        if not espaco:
            return None
        projetos = (
            sess.query(Project)
            .filter_by(space_id=space_id, workspace_id=workspace_id, archived_at=None)
            .all()
        )
        proj_ids = [p.id for p in projetos]
        proj_map = {p.id: p for p in projetos}
        membros, times, labels = _contexto(sess, workspace_id)
        space_members = list_space_members(space_id, workspace_id)

        colunas_unificadas = [
            {"id": "c_todo", "name": "A fazer", "is_done": False, "tasks": []},
            {"id": "c_doing", "name": "Em andamento", "is_done": False, "tasks": []},
            {"id": "c_review", "name": "Revisão", "is_done": False, "tasks": []},
            {"id": "c_done", "name": "Concluído", "is_done": True, "tasks": []},
        ]
        col_dest_map = {
            "a fazer": colunas_unificadas[0],
            "em andamento": colunas_unificadas[1],
            "revisão": colunas_unificadas[2],
            "revisao": colunas_unificadas[2],
            "concluído": colunas_unificadas[3],
            "concluido": colunas_unificadas[3],
        }

        if proj_ids:
            colunas_db = (
                sess.query(ProjectColumn)
                .filter(ProjectColumn.project_id.in_(proj_ids))
                .all()
            )
            col_map = {c.id: c for c in colunas_db}
            query = sess.query(Task).filter(
                Task.project_id.in_(proj_ids),
                Task.column_id.isnot(None),
                Task.archived_at.is_(None),
            )
            query = _aplicar_filtros(sess, query, workspace_id, filtros)
            tarefas = query.order_by(Task.position, Task.id).all()
            tarefas_dict = tarefas_payload(sess, tarefas, membros, times, labels)
            for t_dict in tarefas_dict:
                p = proj_map.get(t_dict.get("project_id"))
                if p:
                    t_dict["project_name"] = p.name
                    t_dict["project_color"] = p.color
                c = col_map.get(t_dict.get("column_id"))
                c_name = c.name.lower().strip() if c else "a fazer"
                dest = col_dest_map.get(c_name)
                if not dest:
                    dest = colunas_unificadas[3] if (c and c.is_done) else colunas_unificadas[0]
                dest["tasks"].append(t_dict)

        return {
            "space": espaco.to_dict(),
            "projects": [p.to_dict() for p in projetos],
            "space_members": space_members,
            "columns": colunas_unificadas,
            "labels": list(labels.values()),
            "members": list(membros.values()),
            "teams": list(times.values()),
        }


def get_space_backlog(space_id: int, workspace_id: int, filtros=None):
    with Session(get_engine()) as sess:
        espaco = sess.query(Space).filter_by(id=space_id, workspace_id=workspace_id).first()
        if not espaco:
            return []
        projetos = (
            sess.query(Project)
            .filter_by(space_id=space_id, workspace_id=workspace_id, archived_at=None)
            .all()
        )
        proj_ids = [p.id for p in projetos]
        if not proj_ids:
            return []
        proj_map = {p.id: p for p in projetos}
        membros, times, labels = _contexto(sess, workspace_id)
        query = sess.query(Task).filter(
            Task.project_id.in_(proj_ids),
            Task.column_id.is_(None),
            Task.archived_at.is_(None),
        )
        query = _aplicar_filtros(sess, query, workspace_id, filtros)
        tarefas = query.order_by(Task.position, Task.id).all()
        tarefas_dict = tarefas_payload(sess, tarefas, membros, times, labels)
        for t_dict in tarefas_dict:
            p = proj_map.get(t_dict.get("project_id"))
            if p:
                t_dict["project_name"] = p.name
                t_dict["project_color"] = p.color
        return tarefas_dict



# ─── Projetos ───────────────────────────────────────────────────────────────


def _projeto_do_workspace(sess, project_id, workspace_id):
    if not isinstance(project_id, int):
        return None
    return (
        sess.query(Project)
        .filter_by(id=project_id, workspace_id=workspace_id)
        .first()
    )


def get_project(project_id: int, workspace_id: int):
    with Session(get_engine()) as sess:
        projeto = _projeto_do_workspace(sess, project_id, workspace_id)
        return projeto.to_dict() if projeto else None


def list_projects(workspace_id: int, space_id: int | None = None, incluir_arquivados: bool = False):
    with Session(get_engine()) as sess:
        query = sess.query(Project).filter_by(workspace_id=workspace_id)
        if space_id is not None:
            query = query.filter(Project.space_id == space_id)
        if not incluir_arquivados:
            query = query.filter(Project.archived_at.is_(None))
        projetos = query.order_by(func.lower(Project.name)).all()

        # Contagens em uma única consulta (evita N+1).
        linhas = (
            sess.query(
                Task.project_id,
                func.count(Task.id),
                func.sum(case((Task.completed_at.isnot(None), 1), else_=0)),
            )
            .filter(Task.project_id.in_([p.id for p in projetos]))
            .group_by(Task.project_id)
            .all()
        ) if projetos else []
        total_por_projeto = {linha[0]: int(linha[1] or 0) for linha in linhas}
        done_por_projeto = {linha[0]: int(linha[2] or 0) for linha in linhas}

        saida = []
        for projeto in projetos:
            dados = projeto.to_dict()
            dados["task_count"] = total_por_projeto.get(projeto.id, 0)
            dados["done_count"] = done_por_projeto.get(projeto.id, 0)
            dados["open_count"] = dados["task_count"] - dados["done_count"]
            saida.append(dados)
        return saida


def create_project(
    workspace_id: int,
    name: str,
    description: str = "",
    space_id: int | None = None,
    actor_user_id=None,
):
    nome = _texto(name, 120)
    if not nome:
        return None
    with Session(get_engine()) as sess:
        total = sess.query(Project).filter_by(workspace_id=workspace_id).count()
        valid_space_id = None
        if space_id:
            sp = sess.query(Space).filter_by(id=space_id, workspace_id=workspace_id).first()
            if sp:
                valid_space_id = sp.id
        projeto = Project(
            workspace_id=workspace_id,
            space_id=valid_space_id,
            name=nome,
            description=_texto_longo(description, 5000),
            color=_cor_por_indice(total),
        )
        sess.add(projeto)
        sess.flush()
        for indice, (nome_coluna, is_done) in enumerate(DEFAULT_COLUMNS):
            sess.add(
                ProjectColumn(
                    project_id=projeto.id,
                    name=nome_coluna,
                    position=(indice + 1) * POSITION_STEP,
                    is_done=is_done,
                )
            )
        if valid_space_id:
            membros_area = sess.query(SpaceMember).filter_by(space_id=valid_space_id).all()
            for sm in membros_area:
                papel = _space_role(sm)
                sess.add(ProjectMember(
                    project_id=projeto.id,
                    member_id=sm.member_id,
                    role=papel,
                    is_relevant=True,
                ))
        _registrar_atividade(
            sess, workspace_id, projeto.id, actor_user_id, "project", projeto.id,
            "project.created", {"name": projeto.name},
        )
        sess.commit()
        sess.refresh(projeto)
        dados = projeto.to_dict()
        dados["columns"] = [
            c.to_dict()
            for c in sess.query(ProjectColumn)
            .filter_by(project_id=projeto.id)
            .order_by(ProjectColumn.position)
            .all()
        ]
        return dados


def update_project(project_id: int, workspace_id: int, data: dict, actor_user_id=None):
    with Session(get_engine()) as sess:
        projeto = _projeto_do_workspace(sess, project_id, workspace_id)
        if not projeto:
            return None
        alterados = {}
        if "name" in data:
            nome = _texto(data.get("name"), 120)
            if nome:
                projeto.name = nome
                alterados["name"] = nome
        if "space_id" in data:
            novo_space = data.get("space_id")
            if novo_space is None:
                projeto.space_id = None
                alterados["space_id"] = None
            else:
                sp = sess.query(Space).filter_by(id=novo_space, workspace_id=workspace_id).first()
                if sp:
                    projeto.space_id = sp.id
                    alterados["space_id"] = sp.id
        if "description" in data:
            projeto.description = _texto_longo(data.get("description"), 5000)
            alterados["description"] = "atualizada"
        if "color" in data and isinstance(data.get("color"), str) and re.match(
            r"^#[0-9a-fA-F]{6}$", data["color"]
        ):
            projeto.color = data["color"]
            alterados["color"] = projeto.color
        if "archived" in data:
            projeto.archived_at = _agora() if data.get("archived") else None
            alterados["archived"] = bool(data.get("archived"))
        projeto.updated_at = _agora()
        _registrar_atividade(
            sess, workspace_id, projeto.id, actor_user_id, "project", projeto.id,
            "project.updated", alterados,
        )
        sess.commit()
        sess.refresh(projeto)
        return projeto.to_dict()



def delete_project(project_id: int, workspace_id: int, actor_user_id=None):
    with Session(get_engine()) as sess:
        projeto = _projeto_do_workspace(sess, project_id, workspace_id)
        if not projeto:
            return False
        tarefas = [t.id for t in sess.query(Task.id).filter_by(project_id=project_id).all()]
        if tarefas:
            for modelo in (Comment, TaskLink, ChecklistItem, TaskLabel, TaskAssignee, Watcher):
                sess.query(modelo).filter(modelo.task_id.in_(tarefas)).delete(
                    synchronize_session=False
                )
            sess.query(TaskDependency).filter(
                or_(
                    TaskDependency.task_id.in_(tarefas),
                    TaskDependency.depends_on_task_id.in_(tarefas),
                )
            ).delete(synchronize_session=False)
            sess.query(ScheduleEntry).filter(ScheduleEntry.task_id.in_(tarefas)).update(
                {ScheduleEntry.task_id: None}, synchronize_session=False
            )
            sess.query(Task).filter(Task.id.in_(tarefas)).delete(synchronize_session=False)
        sess.query(ActivityEvent).filter_by(project_id=project_id).delete(
            synchronize_session=False
        )
        sess.query(AutomationRule).filter_by(project_id=project_id).delete(
            synchronize_session=False
        )
        sess.query(Sprint).filter_by(project_id=project_id).delete(synchronize_session=False)
        sess.query(ProjectColumn).filter_by(project_id=project_id).delete(
            synchronize_session=False
        )
        sess.delete(projeto)
        sess.commit()
        return True


# ─── Colunas ────────────────────────────────────────────────────────────────


def list_columns(project_id: int):
    with Session(get_engine()) as sess:
        return [
            c.to_dict()
            for c in sess.query(ProjectColumn)
            .filter_by(project_id=project_id)
            .order_by(ProjectColumn.position, ProjectColumn.id)
            .all()
        ]


def create_column(
    project_id: int, workspace_id: int, name: str, wip_limit=None, is_done=False,
    actor_user_id=None,
):
    with Session(get_engine()) as sess:
        projeto = _projeto_do_workspace(sess, project_id, workspace_id)
        if not projeto:
            return None
        nome = _texto(name, 60)
        if not nome:
            return None
        ultima = (
            sess.query(func.max(ProjectColumn.position))
            .filter_by(project_id=project_id)
            .scalar()
        ) or 0
        coluna = ProjectColumn(
            project_id=project_id,
            name=nome,
            position=ultima + POSITION_STEP,
            wip_limit=int(wip_limit) if isinstance(wip_limit, int) and wip_limit > 0 else None,
            is_done=bool(is_done),
        )
        sess.add(coluna)
        sess.flush()
        _registrar_atividade(
            sess, workspace_id, project_id, actor_user_id, "column", coluna.id,
            "column.created", {"name": nome},
        )
        sess.commit()
        sess.refresh(coluna)
        return coluna.to_dict()


def update_column(column_id: int, project_id: int, workspace_id: int, data: dict, actor_user_id=None):
    with Session(get_engine()) as sess:
        projeto = _projeto_do_workspace(sess, project_id, workspace_id)
        if not projeto:
            return None
        coluna = sess.query(ProjectColumn).filter_by(id=column_id, project_id=project_id).first()
        if not coluna:
            return None
        if "name" in data:
            nome = _texto(data.get("name"), 60)
            if nome:
                coluna.name = nome
        if "wip_limit" in data:
            valor = data.get("wip_limit")
            coluna.wip_limit = int(valor) if isinstance(valor, int) and valor > 0 else None
        if "is_done" in data:
            coluna.is_done = bool(data.get("is_done"))
            if coluna.is_done:
                agora = _agora()
                sess.query(Task).filter(
                    Task.column_id == coluna.id, Task.completed_at.is_(None)
                ).update({Task.completed_at: agora}, synchronize_session=False)
            else:
                sess.query(Task).filter(Task.column_id == coluna.id).update(
                    {Task.completed_at: None}, synchronize_session=False
                )
        coluna.updated_at = _agora()
        _registrar_atividade(
            sess, workspace_id, project_id, actor_user_id, "column", coluna.id,
            "column.updated", {"name": coluna.name},
        )
        sess.commit()
        sess.refresh(coluna)
        return coluna.to_dict()


def delete_column(column_id: int, project_id: int, workspace_id: int, actor_user_id=None):
    with Session(get_engine()) as sess:
        projeto = _projeto_do_workspace(sess, project_id, workspace_id)
        if not projeto:
            return False
        coluna = sess.query(ProjectColumn).filter_by(id=column_id, project_id=project_id).first()
        if not coluna:
            return False
        # Tarefas da coluna voltam ao backlog; nenhuma tarefa é apagada.
        sess.query(Task).filter(Task.column_id == column_id).update(
            {Task.column_id: None, Task.completed_at: None}, synchronize_session=False
        )
        _registrar_atividade(
            sess, workspace_id, project_id, actor_user_id, "column", column_id,
            "column.deleted", {"name": coluna.name},
        )
        sess.delete(coluna)
        sess.commit()
        return True


# ─── Labels ─────────────────────────────────────────────────────────────────


def _espaco_label_valido(sess, workspace_id: int, space_id) -> bool:
    """None representa a etiqueta "Geral"; áreas precisam existir no workspace."""
    if space_id is None:
        return True
    if not isinstance(space_id, int) or isinstance(space_id, bool):
        return False
    return (
        sess.query(Space).filter_by(id=space_id, workspace_id=workspace_id).first()
        is not None
    )


def list_labels(workspace_id: int, space_id=None):
    """Etiquetas gerais (legado) mais as da área informada.

    Projetos sem área recebem ``space_id=None`` e veem apenas as gerais.
    """
    with Session(get_engine()) as sess:
        return [
            label.to_dict()
            for label in sess.query(Label)
            .filter(
                Label.workspace_id == workspace_id,
                or_(Label.space_id == space_id, Label.space_id.is_(None)),
            )
            .order_by(func.lower(Label.name))
            .all()
        ]


def get_label(label_id: int, workspace_id: int):
    with Session(get_engine()) as sess:
        label = sess.query(Label).filter_by(id=label_id, workspace_id=workspace_id).first()
        return label.to_dict() if label else None


def create_label(
    workspace_id: int, name: str, color: str | None = None,
    space_id=None, actor_user_id=None,
):
    nome = _texto(name, 40)
    if not nome:
        return None
    with Session(get_engine()) as sess:
        if not _espaco_label_valido(sess, workspace_id, space_id):
            return None
        existente = (
            sess.query(Label)
            .filter_by(workspace_id=workspace_id, space_id=space_id, name=nome)
            .first()
        )
        if existente:
            return None
        total = (
            sess.query(Label)
            .filter_by(workspace_id=workspace_id, space_id=space_id)
            .count()
        )
        label = Label(
            workspace_id=workspace_id,
            space_id=space_id,
            name=nome,
            color=color if (isinstance(color, str) and re.match(r"^#[0-9a-fA-F]{6}$", color)) else _cor_por_indice(total + 2),
        )
        sess.add(label)
        sess.commit()
        sess.refresh(label)
        return label.to_dict()


def update_label(label_id: int, workspace_id: int, data: dict, actor_user_id=None):
    with Session(get_engine()) as sess:
        label = sess.query(Label).filter_by(id=label_id, workspace_id=workspace_id).first()
        if not label:
            return None
        if "name" in data:
            nome = _texto(data.get("name"), 40)
            if nome and nome != label.name:
                conflito = (
                    sess.query(Label)
                    .filter(
                        Label.workspace_id == workspace_id,
                        Label.space_id == label.space_id,
                        Label.name == nome,
                        Label.id != label_id,
                    )
                    .first()
                )
                if conflito:
                    return None
                label.name = nome
        if "color" in data and isinstance(data.get("color"), str) and re.match(
            r"^#[0-9a-fA-F]{6}$", data["color"]
        ):
            label.color = data["color"]
        sess.commit()
        sess.refresh(label)
        return label.to_dict()


def delete_label(label_id: int, workspace_id: int):
    with Session(get_engine()) as sess:
        label = sess.query(Label).filter_by(id=label_id, workspace_id=workspace_id).first()
        if not label:
            return False
        sess.query(TaskLabel).filter_by(label_id=label_id).delete(synchronize_session=False)
        sess.delete(label)
        sess.commit()
        return True


# ─── Sprints ────────────────────────────────────────────────────────────────


def list_sprints(project_id: int, workspace_id: int):
    with Session(get_engine()) as sess:
        projeto = _projeto_do_workspace(sess, project_id, workspace_id)
        if not projeto:
            return []
        sprints = (
            sess.query(Sprint)
            .filter_by(project_id=project_id)
            .order_by(Sprint.created_at.desc())
            .all()
        )
        contagens = {
            linha[0]: (int(linha[1] or 0), int(linha[2] or 0))
            for linha in sess.query(
                Task.sprint_id,
                func.count(Task.id),
                func.sum(case((Task.completed_at.isnot(None), 1), else_=0)),
            )
            .filter(Task.project_id == project_id, Task.sprint_id.isnot(None))
            .group_by(Task.sprint_id)
            .all()
        }
        saida = []
        for sprint in sprints:
            dados = sprint.to_dict()
            total, concluidas = contagens.get(sprint.id, (0, 0))
            dados["task_count"] = total
            dados["done_count"] = concluidas
            saida.append(dados)
        return saida


def create_sprint(
    project_id: int, workspace_id: int, name: str, goal: str = "",
    starts_on=None, ends_on=None, actor_user_id=None,
):
    nome = _texto(name, 100)
    if not nome:
        return None
    inicio = _data(starts_on)
    fim = _data(ends_on)
    if inicio is False or fim is False:
        return None
    if inicio and fim and fim < inicio:
        return None
    with Session(get_engine()) as sess:
        if not _projeto_do_workspace(sess, project_id, workspace_id):
            return None
        sprint = Sprint(
            project_id=project_id,
            name=nome,
            goal=_texto_longo(goal, 2000),
            starts_on=inicio,
            ends_on=fim,
        )
        sess.add(sprint)
        sess.flush()
        _registrar_atividade(
            sess, workspace_id, project_id, actor_user_id, "sprint", sprint.id,
            "sprint.created", {"name": nome},
        )
        sess.commit()
        sess.refresh(sprint)
        return sprint.to_dict()


def update_sprint(sprint_id: int, project_id: int, workspace_id: int, data: dict, actor_user_id=None):
    with Session(get_engine()) as sess:
        if not _projeto_do_workspace(sess, project_id, workspace_id):
            return None
        sprint = sess.query(Sprint).filter_by(id=sprint_id, project_id=project_id).first()
        if not sprint:
            return None
        if "name" in data:
            nome = _texto(data.get("name"), 100)
            if nome:
                sprint.name = nome
        if "goal" in data:
            sprint.goal = _texto_longo(data.get("goal"), 2000)
        if "starts_on" in data:
            valor = _data(data.get("starts_on"))
            if valor is False:
                return None
            sprint.starts_on = valor
        if "ends_on" in data:
            valor = _data(data.get("ends_on"))
            if valor is False:
                return None
            sprint.ends_on = valor
        if "status" in data and data.get("status") in SPRINT_STATUSES:
            sprint.status = data["status"]
        if sprint.starts_on and sprint.ends_on and sprint.ends_on < sprint.starts_on:
            return None
        sprint.updated_at = _agora()
        _registrar_atividade(
            sess, workspace_id, project_id, actor_user_id, "sprint", sprint.id,
            "sprint.updated", {"name": sprint.name, "status": sprint.status},
        )
        sess.commit()
        sess.refresh(sprint)
        return sprint.to_dict()


def start_sprint(sprint_id: int, project_id: int, workspace_id: int, actor_user_id=None):
    with Session(get_engine()) as sess:
        if not _projeto_do_workspace(sess, project_id, workspace_id):
            return None
        sprint = sess.query(Sprint).filter_by(id=sprint_id, project_id=project_id).first()
        if not sprint or sprint.status == "closed":
            return None
        sprint.status = "active"
        sprint.updated_at = _agora()
        _registrar_atividade(
            sess, workspace_id, project_id, actor_user_id, "sprint", sprint.id,
            "sprint.started", {"name": sprint.name},
        )
        sess.commit()
        sess.refresh(sprint)
        return sprint.to_dict()


def close_sprint(
    sprint_id: int, project_id: int, workspace_id: int,
    move_to_sprint_id=None, actor_user_id=None,
):
    with Session(get_engine()) as sess:
        if not _projeto_do_workspace(sess, project_id, workspace_id):
            return None
        sprint = sess.query(Sprint).filter_by(id=sprint_id, project_id=project_id).first()
        if not sprint or sprint.status == "closed":
            return None
        destino = None
        if move_to_sprint_id is not None:
            outro = sess.query(Sprint).filter_by(
                id=move_to_sprint_id, project_id=project_id
            ).first()
            if outro:
                destino = outro.id
        pendentes = (
            sess.query(Task)
            .filter(Task.sprint_id == sprint_id, Task.completed_at.is_(None))
            .all()
        )
        for tarefa in pendentes:
            tarefa.sprint_id = destino
            tarefa.updated_at = _agora()
        sprint.status = "closed"
        sprint.updated_at = _agora()
        _registrar_atividade(
            sess, workspace_id, project_id, actor_user_id, "sprint", sprint.id,
            "sprint.closed",
            {"name": sprint.name, "moved_tasks": len(pendentes), "moved_to": destino},
        )
        sess.commit()
        sess.refresh(sprint)
        dados = sprint.to_dict()
        dados["moved_tasks"] = len(pendentes)
        dados["moved_to"] = destino
        return dados


# ─── Tarefas: payloads ──────────────────────────────────────────────────────


def _contexto(sess, workspace_id: int):
    membros = {
        m.id: {"id": m.id, "name": m.name, "color": m.color, "user_id": m.user_id}
        for m in sess.query(Member).filter_by(workspace_id=workspace_id).all()
    }
    times = {
        t.id: {"id": t.id, "name": t.name, "color": t.color}
        for t in sess.query(Team).filter_by(workspace_id=workspace_id).all()
    }
    labels = {
        lab.id: lab.to_dict()
        for lab in sess.query(Label).filter_by(workspace_id=workspace_id).all()
    }
    return membros, times, labels


def _registros_tarefas(sess, tarefas):
    ids = [t.id for t in tarefas]
    if not ids:
        return {}, {}, {}, {}, {}, {}
    labels_por_tarefa: dict[int, list] = {}
    for vinculo in (
        sess.query(TaskLabel).filter(TaskLabel.task_id.in_(ids)).all()
    ):
        labels_por_tarefa.setdefault(vinculo.task_id, []).append(vinculo.label_id)
    assignees_por_tarefa: dict[int, list[int]] = {}
    for vinculo in (
        sess.query(TaskAssignee)
        .filter(TaskAssignee.task_id.in_(ids))
        .order_by(TaskAssignee.id)
        .all()
    ):
        assignees_por_tarefa.setdefault(vinculo.task_id, []).append(vinculo.member_id)
    checklist = {
        linha[0]: (int(linha[1] or 0), int(linha[2] or 0))
        for linha in sess.query(
            ChecklistItem.task_id,
            func.count(ChecklistItem.id),
            func.sum(func.cast(ChecklistItem.done, Integer)),
        )
        .filter(ChecklistItem.task_id.in_(ids))
        .group_by(ChecklistItem.task_id)
        .all()
    }
    comentarios = {
        linha[0]: int(linha[1] or 0)
        for linha in sess.query(Comment.task_id, func.count(Comment.id))
        .filter(Comment.task_id.in_(ids))
        .group_by(Comment.task_id)
        .all()
    }
    links = {
        linha[0]: int(linha[1] or 0)
        for linha in sess.query(TaskLink.task_id, func.count(TaskLink.id))
        .filter(TaskLink.task_id.in_(ids))
        .group_by(TaskLink.task_id)
        .all()
    }
    blocos = {
        linha[0]: int(linha[1] or 0)
        for linha in sess.query(ScheduleEntry.task_id, func.count(ScheduleEntry.id))
        .filter(ScheduleEntry.task_id.in_(ids))
        .group_by(ScheduleEntry.task_id)
        .all()
    }
    return labels_por_tarefa, assignees_por_tarefa, checklist, comentarios, links, blocos


def _ids_responsaveis_tarefa(tarefa, assignees_por_tarefa):
    ids = list(dict.fromkeys(assignees_por_tarefa.get(tarefa.id, [])))
    if not ids and tarefa.assignee_member_id:
        ids = [tarefa.assignee_member_id]
    return [mid for mid in ids if isinstance(mid, int)]


def tarefas_payload(sess, tarefas, membros, times, labels):
    labels_por_tarefa, assignees_por_tarefa, checklist, comentarios, links, blocos = _registros_tarefas(sess, tarefas)
    saida = []
    for tarefa in tarefas:
        dados = tarefa.to_dict()
        dados["labels"] = [
            labels[lid] for lid in labels_por_tarefa.get(tarefa.id, []) if lid in labels
        ]
        ids_membros = _ids_responsaveis_tarefa(tarefa, assignees_por_tarefa)
        dados["assignees"] = [
            {"type": "member", **membros[mid]} for mid in ids_membros if mid in membros
        ]
        dados["assignee_member_ids"] = [a["id"] for a in dados["assignees"]]
        dados["assignee"] = None
        if dados["assignees"]:
            dados["assignee"] = dados["assignees"][0]
        elif tarefa.assignee_team_id and tarefa.assignee_team_id in times:
            dados["assignee"] = {"type": "team", **times[tarefa.assignee_team_id]}
        # compat: mantém assignee_member_id como primeiro responsável
        dados["assignee_member_id"] = dados["assignee_member_ids"][0] if dados["assignee_member_ids"] else None
        total_check, done_check = checklist.get(tarefa.id, (0, 0))
        dados["checklist_total"] = total_check
        dados["checklist_done"] = done_check
        dados["comment_count"] = comentarios.get(tarefa.id, 0)
        dados["link_count"] = links.get(tarefa.id, 0)
        dados["schedule_count"] = blocos.get(tarefa.id, 0)
        dados["overdue"] = bool(
            tarefa.due_date
            and not tarefa.completed_at
            and tarefa.due_date < date.today().isoformat()
        )
        saida.append(dados)
    return saida


def _validar_coluna(sess, project_id, column_id):
    if column_id is None:
        return None
    if not isinstance(column_id, int):
        return False
    coluna = sess.query(ProjectColumn).filter_by(id=column_id, project_id=project_id).first()
    return coluna if coluna else False


def _validar_sprint(sess, project_id, sprint_id):
    if sprint_id is None:
        return None
    if not isinstance(sprint_id, int):
        return False
    sprint = sess.query(Sprint).filter_by(id=sprint_id, project_id=project_id).first()
    return sprint if sprint else False


def _validar_tarefa_pai(sess, project_id: int, task_id, parent_task_id):
    """Valida a tarefa pai e impede referências cíclicas."""
    resultado = None
    if parent_task_id is not None:
        if not isinstance(parent_task_id, int):
            resultado = False
        elif task_id is not None and parent_task_id == task_id:
            resultado = False
        else:
            pai = sess.query(Task).filter_by(
                id=parent_task_id, project_id=project_id
            ).first()
            if not pai:
                resultado = False
            else:
                resultado = pai
                visitados = {parent_task_id}
                atual = pai
                while (
                    resultado is not False
                    and atual.parent_task_id is not None
                    and atual.parent_task_id not in visitados
                ):
                    visitados.add(atual.parent_task_id)
                    atual = sess.query(Task).filter_by(
                        id=atual.parent_task_id, project_id=project_id
                    ).first()
                    if not atual:
                        resultado = False
                    elif task_id is not None and atual.id == task_id:
                        resultado = False
    return resultado


def _validar_responsavel(sess, workspace_id, member_id, team_id):
    """Retorna (membro, time, erro). No máximo um dos dois é aceito."""
    if member_id is not None and team_id is not None:
        return None, None, "Escolha uma pessoa ou uma equipe, não as duas."
    membro = time = None
    if member_id is not None:
        if not isinstance(member_id, int):
            return None, None, "Responsável inválido."
        membro = sess.query(Member).filter_by(id=member_id, workspace_id=workspace_id).first()
        if not membro:
            return None, None, "Responsável não encontrado."
    if team_id is not None:
        if not isinstance(team_id, int):
            return None, None, "Equipe inválida."
        time = sess.query(Team).filter_by(id=team_id, workspace_id=workspace_id).first()
        if not time:
            return None, None, "Equipe não encontrada."
    return membro, time, None


def _validar_responsaveis_multi(sess, workspace_id, member_ids):
    """Valida uma lista de responsáveis. Retorna (membros, erro)."""
    if member_ids is None:
        return [], None
    if not isinstance(member_ids, list):
        return [], "Responsáveis inválidos."
    ids = []
    for member_id in member_ids:
        if not isinstance(member_id, int) or isinstance(member_id, bool):
            return [], "Responsável inválido."
        if member_id not in ids:
            ids.append(member_id)
    if not ids:
        return [], None
    encontrados = (
        sess.query(Member)
        .filter(Member.workspace_id == workspace_id, Member.id.in_(ids))
        .all()
    )
    if len(encontrados) != len(ids):
        return [], "Responsável não encontrado."
    por_id = {m.id: m for m in encontrados}
    return [por_id[member_id] for member_id in ids], None


def _sincronizar_responsaveis(sess, task_id: int, membros):
    sess.query(TaskAssignee).filter_by(task_id=task_id).delete(
        synchronize_session=False
    )
    for membro in membros:
        sess.add(TaskAssignee(task_id=task_id, member_id=membro.id))


def _ids_membros_responsaveis(sess, tarefa):
    ids = [
        row[0]
        for row in sess.query(TaskAssignee.member_id)
        .filter(TaskAssignee.task_id == tarefa.id)
        .order_by(TaskAssignee.id)
        .all()
    ]
    if not ids and tarefa.assignee_member_id:
        ids = [tarefa.assignee_member_id]
    return ids


def _proxima_posicao(sess, project_id: int, column_id):
    filtro = Task.column_id.is_(None) if column_id is None else Task.column_id == column_id
    ultima = (
        sess.query(func.max(Task.position))
        .filter(Task.project_id == project_id)
        .filter(filtro)
        .scalar()
    )
    return (ultima or 0) + POSITION_STEP


def _payload_notificacao(sess, tarefa, titulo, actor_user_id=None):
    payload = {
        "task_id": tarefa.id,
        "title": tarefa.title,
        "message": titulo,
    }
    projeto = sess.query(Project).filter_by(id=tarefa.project_id).first()
    if projeto:
        payload["project_id"] = projeto.id
        payload["project_title"] = projeto.name
    if actor_user_id:
        ator = sess.query(User).filter_by(id=actor_user_id).first()
        if ator:
            payload["actor"] = ator.google_name or ator.google_email or "Alguém"
    return payload


def _notificar_responsavel(
    sess, workspace_id, tarefa, titulo, tipo, membros=None, actor_user_id=None
):
    payload = _payload_notificacao(sess, tarefa, titulo, actor_user_id)
    if membros is None:
        ids = _ids_membros_responsaveis(sess, tarefa)
        membros = (
            sess.query(Member).filter(Member.id.in_(ids)).all() if ids else []
        )
    if membros:
        for membro in membros:
            if membro.user_id:
                _notificar(sess, workspace_id, membro.user_id, tipo, payload)
    elif tarefa.assignee_team_id:
        for (user_id,) in _membros_do_time(sess, tarefa.assignee_team_id):
            if user_id:
                _notificar(sess, workspace_id, user_id, tipo, payload)


def _usuarios_do_responsavel(sess, tarefa) -> set[int]:
    """Ids de usuário dos responsáveis individuais ou da equipe da tarefa."""
    usuarios = set()
    ids = _ids_membros_responsaveis(sess, tarefa)
    if ids:
        rows = (
            sess.query(Member.user_id)
            .filter(Member.id.in_(ids), Member.user_id.isnot(None))
            .all()
        )
        for (user_id,) in rows:
            usuarios.add(user_id)
    elif tarefa.assignee_team_id:
        for (user_id,) in _membros_do_time(sess, tarefa.assignee_team_id):
            usuarios.add(user_id)
    return usuarios


def _emails_do_responsavel(sess, tarefa, user_ids=None) -> list[str]:
    """Obtém os e-mails dos responsáveis, opcionalmente filtrados por usuário."""
    emails = []
    ids = _ids_membros_responsaveis(sess, tarefa)
    if ids:
        consulta = (
            sess.query(User.google_email)
            .join(Member, Member.user_id == User.id)
            .filter(Member.id.in_(ids), User.google_email.isnot(None))
        )
        if user_ids is not None:
            consulta = consulta.filter(Member.user_id.in_(user_ids))
        emails = [row[0] for row in consulta.all() if row[0]]
    elif tarefa.assignee_team_id:
        consulta = (
            sess.query(User.google_email)
            .join(Member, Member.user_id == User.id)
            .join(TeamMember, TeamMember.member_id == Member.id)
            .filter(
                TeamMember.team_id == tarefa.assignee_team_id,
                User.google_email.isnot(None),
            )
        )
        if user_ids is not None:
            consulta = consulta.filter(Member.user_id.in_(user_ids))
        emails = [row[0] for row in consulta.all() if row[0]]
    return list(dict.fromkeys(emails))


def _notificar_email_atribuicao(sess, tarefa, workspace_url: str = ""):
    projeto = sess.query(Project).filter_by(id=tarefa.project_id).first()
    permitidos = set()
    if projeto:
        for user_id in _usuarios_do_responsavel(sess, tarefa):
            if _canal_permitido(
                sess, projeto.workspace_id, user_id, "assignment", "email"
            ):
                permitidos.add(user_id)
    emails = _emails_do_responsavel(sess, tarefa, user_ids=permitidos)
    if emails and projeto:
        notify_task_assigned(
            emails,
            tarefa.title,
            tarefa.description or "",
            projeto.name,
            workspace_url,
        )


def _aplicar_automacoes(sess, workspace_id, tarefa):
    """Motor mínimo: gatilho ``task.created`` com ações declarativas."""
    regras = (
        sess.query(AutomationRule)
        .filter_by(project_id=tarefa.project_id, trigger="task.created", enabled=True)
        .all()
    )
    for regra in regras:
        try:
            condicoes = json.loads(regra.conditions or "{}")
            acoes = json.loads(regra.actions or "[]")
        except (TypeError, ValueError):
            continue
        if condicoes.get("priority") and condicoes["priority"] != tarefa.priority:
            continue
        for acao in acoes if isinstance(acoes, list) else []:
            tipo = acao.get("type")
            if tipo == "set_priority" and acao.get("value") in PRIORITIES:
                tarefa.priority = acao["value"]
            elif tipo == "add_label" and isinstance(acao.get("label_id"), int):
                existe = sess.query(TaskLabel).filter_by(
                    task_id=tarefa.id, label_id=acao["label_id"]
                ).first()
                if not existe:
                    sess.add(TaskLabel(task_id=tarefa.id, label_id=acao["label_id"]))
        _registrar_atividade(
            sess, workspace_id, tarefa.project_id, None, "task", tarefa.id,
            "automation.applied", {"rule": regra.name},
        )


def create_task(project_id: int, workspace_id: int, data: dict, actor_user_id=None):
    with Session(get_engine()) as sess:
        projeto = _projeto_do_workspace(sess, project_id, workspace_id)
        if not projeto:
            return None, "Projeto não encontrado."
        titulo = _texto(data.get("title"), MAX_TITLE)
        if not titulo:
            return None, "Título é obrigatório."

        coluna = _validar_coluna(sess, project_id, data.get("column_id"))
        if coluna is False:
            return None, "Coluna inválida."
        sprint = _validar_sprint(sess, project_id, data.get("sprint_id"))
        if sprint is False:
            return None, "Sprint inválida."
        parent_task_id = data.get("parent_task_id")
        pai = _validar_tarefa_pai(sess, project_id, None, parent_task_id)
        if pai is False:
            return None, "Tarefa pai inválida."
        membros_multi = []
        usar_multi = "assignee_member_ids" in data
        membro = time = None
        if usar_multi:
            membros_multi, erro = _validar_responsaveis_multi(
                sess, workspace_id, data.get("assignee_member_ids")
            )
            if erro:
                return None, erro
        else:
            membro, time, erro = _validar_responsavel(
                sess, workspace_id, data.get("assignee_member_id"), data.get("assignee_team_id")
            )
            if erro:
                return None, erro

        prioridade = data.get("priority", "media")
        if prioridade not in PRIORITIES:
            prioridade = "media"
        vencimento = _data(data.get("due_date"))
        inicio = _data(data.get("start_date"))
        if vencimento is False or inicio is False:
            return None, "Data inválida (use AAAA-MM-DD)."
        estimativa = _numero(data.get("estimate"))
        if estimativa is False:
            return None, "Estimativa inválida."

        tarefa = Task(
            project_id=project_id,
            column_id=coluna.id if coluna else None,
            sprint_id=sprint.id if sprint else None,
            parent_task_id=pai.id if pai else None,
            title=titulo,
            description=_texto_longo(data.get("description")),
            priority=prioridade,
            assignee_member_id=None if usar_multi else (membro.id if membro else None),
            assignee_team_id=None if usar_multi else (time.id if time else None),
            due_date=vencimento,
            start_date=inicio,
            estimate=estimativa,
            position=_proxima_posicao(sess, project_id, coluna.id if coluna else None),
            created_by_user_id=actor_user_id,
            completed_at=_agora() if (coluna and coluna.is_done) else None,
        )
        sess.add(tarefa)
        sess.flush()
        if usar_multi:
            _sincronizar_responsaveis(sess, tarefa.id, membros_multi)
            sess.flush()
        _aplicar_automacoes(sess, workspace_id, tarefa)
        _registrar_atividade(
            sess, workspace_id, project_id, actor_user_id, "task", tarefa.id,
            "task.created", {"title": tarefa.title},
        )
        _notificar_responsavel(
            sess, workspace_id, tarefa, f"Você recebeu a tarefa “{tarefa.title}”.", "assignment",
            membros=membros_multi if usar_multi else None,
            actor_user_id=actor_user_id,
        )
        sess.commit()
        sess.refresh(tarefa)
        _notificar_email_atribuicao(sess, tarefa)
        return _tarefa_por_id(sess, tarefa.id, workspace_id), None


def _tarefa_por_id(sess, task_id: int, workspace_id: int):
    tarefa = (
        sess.query(Task)
        .join(Project, Task.project_id == Project.id)
        .filter(Task.id == task_id, Project.workspace_id == workspace_id)
        .first()
    )
    if not tarefa:
        return None
    membros, times, labels = _contexto(sess, workspace_id)
    return tarefas_payload(sess, [tarefa], membros, times, labels)[0]


def get_task(task_id: int, workspace_id: int):
    with Session(get_engine()) as sess:
        return _tarefa_por_id(sess, task_id, workspace_id)


def _usuario_nome(sess, user_id):
    if not user_id:
        return "Sistema"
    usuario = sess.query(User).filter_by(id=user_id).first()
    if usuario:
        return usuario.google_name or usuario.google_email or f"Usuário {user_id}"
    return f"Usuário {user_id}"


def _comentario_payload(sess, comentario):
    return {
        "id": comentario.id,
        "task_id": comentario.task_id,
        "author": _usuario_nome(sess, comentario.author_user_id),
        "author_user_id": comentario.author_user_id,
        "body": comentario.body,
        "body_html": render_markdown(comentario.body),
        "created_at": comentario.created_at,
    }


def get_task_detail(task_id: int, workspace_id: int):
    with Session(get_engine()) as sess:
        tarefa = (
            sess.query(Task)
            .join(Project, Task.project_id == Project.id)
            .filter(Task.id == task_id, Project.workspace_id == workspace_id)
            .first()
        )
        if not tarefa:
            return None
        membros, times, labels = _contexto(sess, workspace_id)
        dados = tarefas_payload(sess, [tarefa], membros, times, labels)[0]
        dados["description_html"] = render_markdown(tarefa.description)

        dados["checklist"] = [
            item.to_dict()
            for item in sess.query(ChecklistItem)
            .filter_by(task_id=task_id)
            .order_by(ChecklistItem.position, ChecklistItem.id)
            .all()
        ]
        dados["links"] = [
            link.to_dict()
            for link in sess.query(TaskLink)
            .filter_by(task_id=task_id)
            .order_by(TaskLink.id)
            .all()
        ]
        dados["comments"] = [
            _comentario_payload(sess, c)
            for c in sess.query(Comment)
            .filter_by(task_id=task_id)
            .order_by(Comment.created_at)
            .all()
        ]
        bloqueada_por = (
            sess.query(Task.id, Task.title)
            .join(TaskDependency, TaskDependency.depends_on_task_id == Task.id)
            .filter(TaskDependency.task_id == task_id)
            .all()
        )
        bloqueia = (
            sess.query(Task.id, Task.title)
            .join(TaskDependency, TaskDependency.task_id == Task.id)
            .filter(TaskDependency.depends_on_task_id == task_id)
            .all()
        )
        dados["blocked_by"] = [{"id": r[0], "title": r[1]} for r in bloqueada_por]
        dados["blocks"] = [{"id": r[0], "title": r[1]} for r in bloqueia]
        subtarefas = (
            sess.query(Task)
            .filter_by(parent_task_id=task_id, project_id=tarefa.project_id)
            .order_by(Task.position, Task.id)
            .all()
        )
        subtarefa_payloads = tarefas_payload(sess, subtarefas, membros, times, labels)
        dados["subtasks"] = subtarefa_payloads
        dados["subtasks_total"] = len(subtarefas)
        dados["subtasks_done"] = sum(1 for item in subtarefas if item.completed_at)
        dados["schedule_entries"] = []
        for entrada in (
            sess.query(ScheduleEntry)
            .filter_by(task_id=task_id)
            .order_by(ScheduleEntry.day, ScheduleEntry.slot)
            .all()
        ):
            time = times.get(entrada.team_id)
            dados["schedule_entries"].append({
                "id": entrada.id,
                "day": entrada.day,
                "slot": entrada.slot,
                "team_id": entrada.team_id,
                "team_name": time["name"] if time else "?",
                "status": entrada.status,
                "text": entrada.task,
            })
        dados["time_entries"] = list_time_entries(task_id, workspace_id)
        dados["activity"] = list_activity(
            workspace_id, project_id=tarefa.project_id, limit=30, task_id=task_id,
            _sess=sess,
        )
        return dados


# ─── Tarefas: board, backlog e movimentação ─────────────────────────────────


def _aplicar_filtros(sess, query, workspace_id, filtros):
    if not filtros:
        return query
    if filtros.get("assignee_type") == "member" and isinstance(filtros.get("assignee_id"), int):
        member_id = filtros["assignee_id"]
        query = query.filter(
            or_(
                Task.assignee_member_id == member_id,
                exists().where(
                    (TaskAssignee.task_id == Task.id)
                    & (TaskAssignee.member_id == member_id)
                ),
            )
        )
    elif filtros.get("assignee_type") == "team" and isinstance(filtros.get("assignee_id"), int):
        query = query.filter(Task.assignee_team_id == filtros["assignee_id"])
    elif filtros.get("assignee_type") == "none":
        query = query.filter(
            Task.assignee_member_id.is_(None),
            Task.assignee_team_id.is_(None),
            ~exists().where(TaskAssignee.task_id == Task.id),
        )
    if isinstance(filtros.get("label_id"), int):
        query = query.join(TaskLabel, TaskLabel.task_id == Task.id).filter(
            TaskLabel.label_id == filtros["label_id"]
        )
    if filtros.get("sprint_id") == "none":
        query = query.filter(Task.sprint_id.is_(None))
    elif isinstance(filtros.get("sprint_id"), int):
        query = query.filter(Task.sprint_id == filtros["sprint_id"])
    if filtros.get("priority") in PRIORITIES:
        query = query.filter(Task.priority == filtros["priority"])
    busca = _texto(filtros.get("search"), 100)
    if busca:
        termo = f"%{busca}%"
        query = query.filter(or_(Task.title.ilike(termo), Task.description.ilike(termo)))
    return query


def get_board(project_id: int, workspace_id: int, filtros=None):
    with Session(get_engine()) as sess:
        projeto = _projeto_do_workspace(sess, project_id, workspace_id)
        if not projeto:
            return None
        membros, times, labels = _contexto(sess, workspace_id)
        colunas = (
            sess.query(ProjectColumn)
            .filter_by(project_id=project_id)
            .order_by(ProjectColumn.position, ProjectColumn.id)
            .all()
        )
        query = sess.query(Task).filter(
            Task.project_id == project_id,
            Task.column_id.isnot(None),
            Task.archived_at.is_(None),
        )
        query = _aplicar_filtros(sess, query, workspace_id, filtros)
        tarefas = query.order_by(Task.position, Task.id).all()
        por_coluna: dict[int, list] = {}
        for tarefa in tarefas:
            por_coluna.setdefault(tarefa.column_id, []).append(tarefa)
        payloads = {
            item["id"]: item
            for item in tarefas_payload(sess, tarefas, membros, times, labels)
        }
        saida_colunas = []
        for coluna in colunas:
            dados = coluna.to_dict()
            dados["tasks"] = [
                payloads[tarefa.id]
                for tarefa in por_coluna.get(coluna.id, [])
                if tarefa.id in payloads
            ]
            saida_colunas.append(dados)
        return {
            "project": projeto.to_dict(),
            "columns": saida_colunas,
            "labels": list(labels.values()),
            "sprints": list_sprints_sess(sess, project_id),
            "members": list(membros.values()),
            "teams": list(times.values()),
        }


def list_sprints_sess(sess, project_id):
    sprints = (
        sess.query(Sprint)
        .filter_by(project_id=project_id)
        .order_by(Sprint.created_at.desc())
        .all()
    )
    contagens = {
        linha[0]: (int(linha[1] or 0), int(linha[2] or 0))
        for linha in sess.query(
            Task.sprint_id,
            func.count(Task.id),
            func.sum(func.cast(Task.completed_at.isnot(None), Integer)),
        )
        .filter(Task.project_id == project_id, Task.sprint_id.isnot(None))
        .group_by(Task.sprint_id)
        .all()
    }
    saida = []
    for sprint in sprints:
        dados = sprint.to_dict()
        total, concluidas = contagens.get(sprint.id, (0, 0))
        dados["task_count"] = total
        dados["done_count"] = concluidas
        saida.append(dados)
    return saida


def get_backlog(project_id: int, workspace_id: int, filtros=None):
    with Session(get_engine()) as sess:
        projeto = _projeto_do_workspace(sess, project_id, workspace_id)
        if not projeto:
            return None
        membros, times, labels = _contexto(sess, workspace_id)
        query = sess.query(Task).filter(
            Task.project_id == project_id,
            Task.column_id.is_(None),
            Task.archived_at.is_(None),
        )
        query = _aplicar_filtros(sess, query, workspace_id, filtros)
        tarefas = query.order_by(Task.position, Task.id).all()
        return {
            "project": projeto.to_dict(),
            "tasks": tarefas_payload(sess, tarefas, membros, times, labels),
            "sprints": list_sprints_sess(sess, project_id),
            "labels": list(labels.values()),
            "members": list(membros.values()),
            "teams": list(times.values()),
        }


def move_task(
    task_id: int, workspace_id: int, data: dict, actor_user_id=None,
):
    """Move/reordena a tarefa no servidor.

    Aceita ``column_id`` (None = backlog), ``sprint_id`` opcional e os vizinhos
    ``before_id``/``after_id``. A posição é recalculada e toda a coluna de
    destino é renumerada em múltiplos de 1024, o que evita lacunas esgotadas.
    """
    with Session(get_engine()) as sess:
        tarefa = (
            sess.query(Task)
            .join(Project, Task.project_id == Project.id)
            .filter(Task.id == task_id, Project.workspace_id == workspace_id)
            .first()
        )
        if not tarefa:
            return None, "Tarefa não encontrada."
        if "version" in data and isinstance(data.get("version"), int):
            if data["version"] != tarefa.version:
                return None, "conflict"
        projeto = sess.query(Project).filter_by(id=tarefa.project_id).first()

        coluna_anterior = tarefa.column_id
        sprint_anterior = tarefa.sprint_id

        if "column_id" not in data:
            return None, "Informe a coluna de destino (null para backlog)."
        coluna = _validar_coluna(sess, tarefa.project_id, data.get("column_id"))
        if coluna is False:
            return None, "Coluna inválida."

        if "sprint_id" in data:
            sprint = _validar_sprint(sess, tarefa.project_id, data.get("sprint_id"))
            if sprint is False:
                return None, "Sprint inválida."
            tarefa.sprint_id = sprint.id if sprint else None

        destino = coluna.id if coluna else None
        if "before_id" in data or "after_id" in data:
            filtro = Task.column_id.is_(None) if destino is None else Task.column_id == destino
            vizinhas = (
                sess.query(Task)
                .filter(Task.project_id == tarefa.project_id, Task.id != tarefa.id)
                .filter(filtro)
                .filter(Task.archived_at.is_(None))
                .order_by(Task.position, Task.id)
                .all()
            )
            ids = [t.id for t in vizinhas]
            indice = len(vizinhas)
            before_id = data.get("before_id")
            after_id = data.get("after_id")
            if isinstance(before_id, int) and before_id in ids:
                indice = ids.index(before_id)
            elif isinstance(after_id, int) and after_id in ids:
                indice = ids.index(after_id) + 1
            tarefa.column_id = destino
            vizinhas.insert(indice, tarefa)
        else:
            tarefa.column_id = destino
            filtro = Task.column_id.is_(None) if destino is None else Task.column_id == destino
            vizinhas = (
                sess.query(Task)
                .filter(Task.project_id == tarefa.project_id, Task.id != tarefa.id)
                .filter(filtro)
                .filter(Task.archived_at.is_(None))
                .order_by(Task.position, Task.id)
                .all()
            )
            vizinhas.append(tarefa)

        for indice, item in enumerate(vizinhas):
            item.position = (indice + 1) * POSITION_STEP

        if coluna is not None and coluna.is_done:
            if tarefa.completed_at is None:
                tarefa.completed_at = _agora()
        else:
            tarefa.completed_at = None

        tarefa.version += 1
        tarefa.updated_at = _agora()
        _registrar_atividade(
            sess, workspace_id, projeto.id, actor_user_id, "task", tarefa.id,
            "task.moved",
            {
                "title": tarefa.title,
                "from_column": coluna_anterior,
                "to_column": destino,
                "from_sprint": sprint_anterior,
                "to_sprint": tarefa.sprint_id,
            },
        )
        sess.commit()
        sess.refresh(tarefa)
        return _tarefa_por_id(sess, tarefa.id, workspace_id), None


def update_task(task_id: int, workspace_id: int, data: dict, actor_user_id=None):
    with Session(get_engine()) as sess:
        tarefa = (
            sess.query(Task)
            .join(Project, Task.project_id == Project.id)
            .filter(Task.id == task_id, Project.workspace_id == workspace_id)
            .first()
        )
        if not tarefa:
            return None, "Tarefa não encontrada."
        if "version" in data and isinstance(data.get("version"), int):
            if data["version"] != tarefa.version:
                return None, "conflict"

        alterados = {}
        if "title" in data:
            titulo = _texto(data.get("title"), MAX_TITLE)
            if not titulo:
                return None, "Título é obrigatório."
            tarefa.title = titulo
            alterados["title"] = titulo
        if "description" in data:
            tarefa.description = _texto_longo(data.get("description"))
            alterados["description"] = "atualizada"
        if "priority" in data and data.get("priority") in PRIORITIES:
            tarefa.priority = data["priority"]
            alterados["priority"] = tarefa.priority
        if "due_date" in data:
            vencimento = _data(data.get("due_date"))
            if vencimento is False:
                return None, "Data inválida (use AAAA-MM-DD)."
            tarefa.due_date = vencimento
            alterados["due_date"] = vencimento
        if "start_date" in data:
            inicio = _data(data.get("start_date"))
            if inicio is False:
                return None, "Data inválida (use AAAA-MM-DD)."
            tarefa.start_date = inicio
            alterados["start_date"] = inicio
        if "estimate" in data:
            estimativa = _numero(data.get("estimate"))
            if estimativa is False:
                return None, "Estimativa inválida."
            tarefa.estimate = estimativa
            alterados["estimate"] = estimativa

        if "column_id" in data:
            coluna = _validar_coluna(sess, tarefa.project_id, data.get("column_id"))
            if coluna is False:
                return None, "Coluna inválida."
            novo_destino = coluna.id if coluna else None
            if novo_destino != tarefa.column_id:
                tarefa.column_id = novo_destino
                tarefa.position = _proxima_posicao(sess, tarefa.project_id, novo_destino)
                alterados["column_id"] = novo_destino
                if coluna is not None and coluna.is_done:
                    tarefa.completed_at = _agora()
                else:
                    tarefa.completed_at = None

        if "sprint_id" in data:
            sprint = _validar_sprint(sess, tarefa.project_id, data.get("sprint_id"))
            if sprint is False:
                return None, "Sprint inválida."
            tarefa.sprint_id = sprint.id if sprint else None
            alterados["sprint_id"] = tarefa.sprint_id

        if "parent_task_id" in data:
            pai = _validar_tarefa_pai(
                sess, tarefa.project_id, tarefa.id, data.get("parent_task_id")
            )
            if pai is False:
                return None, "Tarefa pai inválida ou criaria um ciclo."
            tarefa.parent_task_id = pai.id if pai else None
            alterados["parent_task_id"] = tarefa.parent_task_id

        atribuido_antes = (
            tuple(_ids_membros_responsaveis(sess, tarefa)),
            tarefa.assignee_team_id,
        )
        enviar_email_atribuicao = False
        if "assignee_member_ids" in data:
            membros_multi, erro = _validar_responsaveis_multi(
                sess, workspace_id, data.get("assignee_member_ids")
            )
            if erro:
                return None, erro
            tarefa.assignee_member_id = None
            tarefa.assignee_team_id = None
            _sincronizar_responsaveis(sess, tarefa.id, membros_multi)
            sess.flush()
            alterados["assignee"] = ", ".join(m.name for m in membros_multi) or None
            _notificar_responsavel(
                sess, workspace_id, tarefa,
                f"A tarefa “{tarefa.title}” foi atribuída a você.", "assignment",
                membros=membros_multi, actor_user_id=actor_user_id,
            )
            atribuido_depois = (tuple(m.id for m in membros_multi), None)
            enviar_email_atribuicao = atribuido_depois != atribuido_antes
        elif "assignee_member_id" in data or "assignee_team_id" in data:
            membro, time, erro = _validar_responsavel(
                sess, workspace_id,
                data.get("assignee_member_id") if "assignee_member_id" in data else None,
                data.get("assignee_team_id") if "assignee_team_id" in data else None,
            )
            if erro:
                return None, erro
            tarefa.assignee_member_id = membro.id if membro else None
            tarefa.assignee_team_id = time.id if time else None
            _sincronizar_responsaveis(sess, tarefa.id, [])
            sess.flush()
            alterados["assignee"] = membro.name if membro else (time.name if time else None)
            _notificar_responsavel(
                sess, workspace_id, tarefa,
                f"A tarefa “{tarefa.title}” foi atribuída a você.", "assignment",
                actor_user_id=actor_user_id,
            )
            atribuido_depois = (tuple(_ids_membros_responsaveis(sess, tarefa)), tarefa.assignee_team_id)
            enviar_email_atribuicao = atribuido_depois != atribuido_antes

        if "archived" in data:
            tarefa.archived_at = _agora() if data.get("archived") else None
            alterados["archived"] = bool(data.get("archived"))

        tarefa.version += 1
        tarefa.updated_at = _agora()
        _registrar_atividade(
            sess, workspace_id, tarefa.project_id, actor_user_id, "task", tarefa.id,
            "task.updated", {"title": tarefa.title, "fields": alterados},
        )
        sess.commit()
        sess.refresh(tarefa)
        if enviar_email_atribuicao:
            _notificar_email_atribuicao(sess, tarefa)
        return _tarefa_por_id(sess, tarefa.id, workspace_id), None


def bulk_update_tasks(task_ids: list[int], workspace_id: int, data: dict, actor_user_id=None):
    """Atualiza em lote campos operacionais de tarefas do workspace."""
    atualizadas = []
    erro = None
    ids = list(dict.fromkeys(item for item in task_ids if isinstance(item, int)))
    with Session(get_engine()) as sess:
        tarefas = (
            sess.query(Task)
            .join(Project, Task.project_id == Project.id)
            .filter(Task.id.in_(ids), Project.workspace_id == workspace_id)
            .all()
            if ids else []
        )
        if len(tarefas) != len(ids):
            erro = "Uma ou mais tarefas não pertencem a este workspace."
        else:
            for tarefa in tarefas:
                if "priority" in data:
                    if data.get("priority") not in PRIORITIES:
                        erro = "Prioridade inválida."
                    else:
                        tarefa.priority = data["priority"]
                if erro is None and "due_date" in data:
                    vencimento = _data(data.get("due_date"))
                    if vencimento is False:
                        erro = "Data inválida (use AAAA-MM-DD)."
                    else:
                        tarefa.due_date = vencimento
                if erro is None and "column_id" in data:
                    coluna = _validar_coluna(sess, tarefa.project_id, data.get("column_id"))
                    if coluna is False:
                        erro = "Coluna inválida para uma das tarefas."
                    else:
                        tarefa.column_id = coluna.id if coluna else None
                        tarefa.completed_at = _agora() if coluna and coluna.is_done else None
                if erro is None and "sprint_id" in data:
                    sprint = _validar_sprint(sess, tarefa.project_id, data.get("sprint_id"))
                    if sprint is False:
                        erro = "Sprint inválida para uma das tarefas."
                    else:
                        tarefa.sprint_id = sprint.id if sprint else None
                if erro is None and "assignee_member_ids" in data:
                    membros_multi, validacao = _validar_responsaveis_multi(
                        sess, workspace_id, data.get("assignee_member_ids")
                    )
                    if validacao:
                        erro = validacao
                    else:
                        tarefa.assignee_member_id = None
                        tarefa.assignee_team_id = None
                        _sincronizar_responsaveis(sess, tarefa.id, membros_multi)
                elif erro is None and ("assignee_member_id" in data or "assignee_team_id" in data):
                    membro, time, validacao = _validar_responsavel(
                        sess,
                        workspace_id,
                        data.get("assignee_member_id"),
                        data.get("assignee_team_id"),
                    )
                    if validacao:
                        erro = validacao
                    else:
                        tarefa.assignee_member_id = membro.id if membro else None
                        tarefa.assignee_team_id = time.id if time else None
                        _sincronizar_responsaveis(sess, tarefa.id, [])
                if erro is None:
                    tarefa.version += 1
                    tarefa.updated_at = _agora()
                    _registrar_atividade(
                        sess,
                        workspace_id,
                        tarefa.project_id,
                        actor_user_id,
                        "task",
                        tarefa.id,
                        "task.bulk_updated",
                        {"fields": list(data.keys())},
                    )
                    atualizadas.append(tarefa.id)
            if erro is None:
                sess.commit()
    if erro:
        atualizadas = []
    return atualizadas, erro


def delete_task(task_id: int, workspace_id: int, actor_user_id=None):
    with Session(get_engine()) as sess:
        tarefa = (
            sess.query(Task)
            .join(Project, Task.project_id == Project.id)
            .filter(Task.id == task_id, Project.workspace_id == workspace_id)
            .first()
        )
        if not tarefa:
            return False
        for modelo in (Comment, TaskLink, ChecklistItem, TaskLabel, TaskAssignee, Watcher, TimeEntry):
            sess.query(modelo).filter(modelo.task_id == task_id).delete(
                synchronize_session=False
            )
        sess.query(TaskDependency).filter(
            or_(
                TaskDependency.task_id == task_id,
                TaskDependency.depends_on_task_id == task_id,
            )
        ).delete(synchronize_session=False)
        sess.query(ScheduleEntry).filter(ScheduleEntry.task_id == task_id).update(
            {ScheduleEntry.task_id: None}, synchronize_session=False
        )
        _registrar_atividade(
            sess, workspace_id, tarefa.project_id, actor_user_id, "task", task_id,
            "task.deleted", {"title": tarefa.title},
        )
        sess.delete(tarefa)
        sess.commit()
        return True


# ─── Comentários, links, checklist e labels da tarefa ───────────────────────


def add_comment(task_id: int, workspace_id: int, body: str, actor_user_id=None):
    texto = _texto_longo(body, MAX_COMMENT)
    if not texto:
        return None, "Comentário vazio."
    with Session(get_engine()) as sess:
        tarefa = (
            sess.query(Task)
            .join(Project, Task.project_id == Project.id)
            .filter(Task.id == task_id, Project.workspace_id == workspace_id)
            .first()
        )
        if not tarefa:
            return None, "Tarefa não encontrada."
        comentario = Comment(
            task_id=task_id,
            author_user_id=actor_user_id,
            body=texto,
        )
        sess.add(comentario)
        sess.flush()
        if actor_user_id:
            existe = sess.query(Watcher).filter_by(task_id=task_id, user_id=actor_user_id).first()
            if not existe:
                sess.add(Watcher(task_id=task_id, user_id=actor_user_id))
        _registrar_atividade(
            sess, workspace_id, tarefa.project_id, actor_user_id, "comment", comentario.id,
            "comment.created",
            {"task_id": task_id, "task_title": tarefa.title, "preview": plain_summary(texto, 90)},
        )
        destinatarios = set()
        if tarefa.assignee_member_id:
            membro = sess.query(Member).filter_by(id=tarefa.assignee_member_id).first()
            if membro and membro.user_id:
                destinatarios.add(membro.user_id)
        elif tarefa.assignee_team_id:
            for (uid,) in _membros_do_time(sess, tarefa.assignee_team_id):
                if uid:
                    destinatarios.add(uid)
        for (uid,) in sess.query(Watcher.user_id).filter_by(task_id=task_id).all():
            destinatarios.add(uid)
        destinatarios.update(_usuarios_mencionados(sess, workspace_id, texto))
        destinatarios.discard(actor_user_id)
        payload_comentario = _payload_notificacao(
            sess, tarefa, f"Novo comentário em “{tarefa.title}”.", actor_user_id
        )
        for uid in destinatarios:
            _notificar(sess, workspace_id, uid, "comment", payload_comentario)
        sess.commit()
        sess.refresh(comentario)
        return _comentario_payload(sess, comentario), None


def delete_comment(comment_id: int, task_id: int, workspace_id: int, actor_user_id=None):
    with Session(get_engine()) as sess:
        comentario = (
            sess.query(Comment)
            .join(Task, Comment.task_id == Task.id)
            .join(Project, Task.project_id == Project.id)
            .filter(
                Comment.id == comment_id,
                Comment.task_id == task_id,
                Project.workspace_id == workspace_id,
            )
            .first()
        )
        if not comentario:
            return False
        sess.delete(comentario)
        sess.commit()
        return True


def add_task_link(
    task_id: int, workspace_id: int, title: str, url: str, actor_user_id=None,
):
    if not url_segura(url):
        return None, "Informe um link http:// ou https:// válido."
    with Session(get_engine()) as sess:
        tarefa = (
            sess.query(Task)
            .join(Project, Task.project_id == Project.id)
            .filter(Task.id == task_id, Project.workspace_id == workspace_id)
            .first()
        )
        if not tarefa:
            return None, "Tarefa não encontrada."
        link = TaskLink(
            task_id=task_id,
            title=_texto(title, 120) or url[:120],
            url=url[:MAX_URL],
            created_by_user_id=actor_user_id,
        )
        sess.add(link)
        sess.flush()
        _registrar_atividade(
            sess, workspace_id, tarefa.project_id, actor_user_id, "task", task_id,
            "link.added", {"title": link.title, "url": link.url},
        )
        sess.commit()
        sess.refresh(link)
        return link.to_dict(), None


def delete_task_link(link_id: int, task_id: int, workspace_id: int):
    with Session(get_engine()) as sess:
        link = (
            sess.query(TaskLink)
            .join(Task, TaskLink.task_id == Task.id)
            .join(Project, Task.project_id == Project.id)
            .filter(
                TaskLink.id == link_id,
                TaskLink.task_id == task_id,
                Project.workspace_id == workspace_id,
            )
            .first()
        )
        if not link:
            return False
        sess.delete(link)
        sess.commit()
        return True


def add_checklist_item(task_id: int, workspace_id: int, text: str, actor_user_id=None):
    texto = _texto(text, 200)
    if not texto:
        return None
    with Session(get_engine()) as sess:
        tarefa = (
            sess.query(Task)
            .join(Project, Task.project_id == Project.id)
            .filter(Task.id == task_id, Project.workspace_id == workspace_id)
            .first()
        )
        if not tarefa:
            return None
        ultimo = (
            sess.query(func.max(ChecklistItem.position)).filter_by(task_id=task_id).scalar()
        ) or 0
        item = ChecklistItem(task_id=task_id, text=texto, position=ultimo + POSITION_STEP)
        sess.add(item)
        sess.commit()
        sess.refresh(item)
        return item.to_dict()


def update_checklist_item(item_id: int, task_id: int, workspace_id: int, data: dict):
    with Session(get_engine()) as sess:
        item = (
            sess.query(ChecklistItem)
            .join(Task, ChecklistItem.task_id == Task.id)
            .join(Project, Task.project_id == Project.id)
            .filter(
                ChecklistItem.id == item_id,
                ChecklistItem.task_id == task_id,
                Project.workspace_id == workspace_id,
            )
            .first()
        )
        if not item:
            return None
        if "text" in data:
            texto = _texto(data.get("text"), 200)
            if texto:
                item.text = texto
        if "done" in data:
            item.done = bool(data.get("done"))
        sess.commit()
        sess.refresh(item)
        return item.to_dict()


def delete_checklist_item(item_id: int, task_id: int, workspace_id: int):
    with Session(get_engine()) as sess:
        item = (
            sess.query(ChecklistItem)
            .join(Task, ChecklistItem.task_id == Task.id)
            .join(Project, Task.project_id == Project.id)
            .filter(
                ChecklistItem.id == item_id,
                ChecklistItem.task_id == task_id,
                Project.workspace_id == workspace_id,
            )
            .first()
        )
        if not item:
            return False
        sess.delete(item)
        sess.commit()
        return True


def set_task_labels(task_id: int, workspace_id: int, label_ids, actor_user_id=None):
    ids = []
    for raw in label_ids if isinstance(label_ids, list) else []:
        if isinstance(raw, int) and raw not in ids:
            ids.append(raw)
    with Session(get_engine()) as sess:
        tarefa = (
            sess.query(Task)
            .join(Project, Task.project_id == Project.id)
            .filter(Task.id == task_id, Project.workspace_id == workspace_id)
            .first()
        )
        if not tarefa:
            return None, "Tarefa não encontrada."
        projeto = (
            sess.query(Project)
            .filter_by(id=tarefa.project_id, workspace_id=workspace_id)
            .first()
        )
        espaco_id = projeto.space_id if projeto else None
        validos = {
            row[0]
            for row in sess.query(Label.id)
            .filter(
                Label.workspace_id == workspace_id,
                or_(Label.space_id == espaco_id, Label.space_id.is_(None)),
                Label.id.in_(ids),
            )
            .all()
        }
        if len(validos) != len(ids):
            return None, "Etiqueta inválida para esta área."
        sess.query(TaskLabel).filter_by(task_id=task_id).delete(synchronize_session=False)
        for label_id in ids:
            sess.add(TaskLabel(task_id=task_id, label_id=label_id))
        _registrar_atividade(
            sess, workspace_id, tarefa.project_id, actor_user_id, "task", task_id,
            "labels.updated", {"labels": sorted(validos)},
        )
        sess.commit()
        membros, times, labels = _contexto(sess, workspace_id)
        sess.refresh(tarefa)
        return tarefas_payload(sess, [tarefa], membros, times, labels)[0], None


# ─── Dependências ───────────────────────────────────────────────────────────


def add_dependency(task_id: int, depends_on_task_id: int, workspace_id: int, actor_user_id=None):
    with Session(get_engine()) as sess:
        tarefa = (
            sess.query(Task)
            .join(Project, Task.project_id == Project.id)
            .filter(Task.id == task_id, Project.workspace_id == workspace_id)
            .first()
        )
        outra = (
            sess.query(Task)
            .join(Project, Task.project_id == Project.id)
            .filter(Task.id == depends_on_task_id, Project.workspace_id == workspace_id)
            .first()
        )
        if not tarefa or not outra:
            return None, "Tarefa não encontrada."
        if tarefa.id == outra.id:
            return None, "Uma tarefa não pode depender de si mesma."
        if tarefa.project_id != outra.project_id:
            return None, "As tarefas precisam ser do mesmo projeto."
        existente = sess.query(TaskDependency).filter_by(
            task_id=task_id, depends_on_task_id=depends_on_task_id
        ).first()
        if existente:
            return None, "Dependência já existe."
        # Evita ciclo direto/indireto com uma busca em profundidade simples.
        visitados = set()
        pilha = [depends_on_task_id]
        ciclo = False
        while pilha and not ciclo:
            atual = pilha.pop()
            if atual == task_id:
                ciclo = True
            elif atual not in visitados:
                visitados.add(atual)
                for (proximo,) in sess.query(TaskDependency.depends_on_task_id).filter_by(
                    task_id=atual
                ).all():
                    pilha.append(proximo)
        if ciclo:
            return None, "Essa dependência criaria um ciclo."
        sess.add(TaskDependency(task_id=task_id, depends_on_task_id=depends_on_task_id))
        _registrar_atividade(
            sess, workspace_id, tarefa.project_id, actor_user_id, "task", task_id,
            "dependency.added", {"depends_on": depends_on_task_id},
        )
        sess.commit()
        return {"task_id": task_id, "depends_on_task_id": depends_on_task_id}, None


def remove_dependency(task_id: int, depends_on_task_id: int, workspace_id: int):
    with Session(get_engine()) as sess:
        tarefa = (
            sess.query(Task)
            .join(Project, Task.project_id == Project.id)
            .filter(Task.id == task_id, Project.workspace_id == workspace_id)
            .first()
        )
        if not tarefa:
            return False
        n = sess.query(TaskDependency).filter_by(
            task_id=task_id, depends_on_task_id=depends_on_task_id
        ).delete()
        sess.commit()
        return bool(n)


# ─── Escala ─────────────────────────────────────────────────────────────────


def create_schedule_for_task(
    task_id: int, workspace_id: int, team_id, day, slot, actor_user_id=None,
):
    """Cria um bloco na escala já vinculado à tarefa (usado pelo modal)."""
    if not isinstance(team_id, int) or not isinstance(day, int) or not isinstance(slot, int):
        return None, "Equipe, dia ou horário inválido."
    if not (0 <= day <= 6 and 0 <= slot <= 13):
        return None, "Dia ou horário inválido."
    with Session(get_engine()) as sess:
        tarefa = (
            sess.query(Task)
            .join(Project, Task.project_id == Project.id)
            .filter(Task.id == task_id, Project.workspace_id == workspace_id)
            .first()
        )
        if not tarefa:
            return None, "Tarefa não encontrada."
        time = sess.query(Team).filter_by(id=team_id, workspace_id=workspace_id).first()
        if not time:
            return None, "Equipe não encontrada."
        duplicado = sess.query(ScheduleEntry).filter_by(
            workspace_id=workspace_id, team_id=team_id, day=day, slot=slot
        ).first()
        if duplicado:
            return None, "Esta equipe já tem um bloco nesse horário."
        entrada = ScheduleEntry(
            workspace_id=workspace_id,
            team_id=team_id,
            day=day,
            slot=slot,
            task=_texto(tarefa.title, 200),
            task_id=tarefa.id,
            created_by_user_id=actor_user_id,
        )
        sess.add(entrada)
        sess.flush()
        _registrar_atividade(
            sess, workspace_id, tarefa.project_id, actor_user_id, "task", task_id,
            "schedule.created", {"entry_id": entrada.id, "team": time.name, "day": day, "slot": slot},
        )
        sess.commit()
        sess.refresh(entrada)
        return {
            "id": entrada.id,
            "day": entrada.day,
            "slot": entrada.slot,
            "team_id": entrada.team_id,
            "team_name": time.name,
            "status": entrada.status,
            "text": entrada.task,
        }, None


def link_schedule_entry(task_id: int, entry_id: int, workspace_id: int, actor_user_id=None):
    with Session(get_engine()) as sess:
        tarefa = (
            sess.query(Task)
            .join(Project, Task.project_id == Project.id)
            .filter(Task.id == task_id, Project.workspace_id == workspace_id)
            .first()
        )
        if not tarefa:
            return None, "Tarefa não encontrada."
        entrada = sess.query(ScheduleEntry).filter_by(id=entry_id, workspace_id=workspace_id).first()
        if not entrada:
            return None, "Bloco da escala não encontrado."
        entrada.task_id = task_id
        if not entrada.task:
            entrada.task = tarefa.title
        entrada.updated_at = _agora()
        _registrar_atividade(
            sess, workspace_id, tarefa.project_id, actor_user_id, "task", task_id,
            "schedule.linked", {"entry_id": entry_id},
        )
        sess.commit()
        return {"entry_id": entry_id, "task_id": task_id}, None


def unlink_schedule_entry(task_id: int, entry_id: int, workspace_id: int):
    with Session(get_engine()) as sess:
        entrada = sess.query(ScheduleEntry).filter_by(
            id=entry_id, workspace_id=workspace_id, task_id=task_id
        ).first()
        if not entrada:
            return False
        entrada.task_id = None
        entrada.updated_at = _agora()
        sess.commit()
        return True


# ─── Atividade e notificações ───────────────────────────────────────────────


def list_activity(workspace_id: int, project_id=None, limit: int = 50, task_id=None, _sess=None):
    def _query(sess):
        query = sess.query(ActivityEvent).filter_by(workspace_id=workspace_id)
        if project_id is not None:
            query = query.filter_by(project_id=project_id)
        if task_id is not None:
            query = query.filter(
                ActivityEvent.entity_type == "task", ActivityEvent.entity_id == task_id
            )
        eventos = query.order_by(ActivityEvent.created_at.desc(), ActivityEvent.id.desc()).limit(
            max(1, min(int(limit or 50), 200))
        ).all()
        atores = {
            row[0]: (row[1] or row[2] or f"Usuário {row[0]}")
            for row in sess.query(User.id, User.google_name, User.google_email)
            .filter(User.id.in_({e.actor_user_id for e in eventos if e.actor_user_id}))
            .all()
        }
        saida = []
        for evento in eventos:
            try:
                payload = json.loads(evento.payload or "{}")
            except ValueError:
                payload = {}
            if evento.actor_user_id:
                ator = atores.get(evento.actor_user_id, f"Usuário {evento.actor_user_id}")
            else:
                ator = "Sistema"
            saida.append({
                "id": evento.id,
                "project_id": evento.project_id,
                "actor": ator,
                "entity_type": evento.entity_type,
                "entity_id": evento.entity_id,
                "action": evento.action,
                "payload": payload,
                "created_at": evento.created_at,
            })
        return saida

    if _sess is not None:
        return _query(_sess)
    with Session(get_engine()) as sess:
        return _query(sess)


def list_notifications(workspace_id: int, user_id, limit: int = 30, unread_only=False):
    if not user_id:
        return []
    with Session(get_engine()) as sess:
        consulta = sess.query(Notification).filter_by(
            workspace_id=workspace_id, user_id=user_id
        )
        if unread_only:
            consulta = consulta.filter(Notification.read_at.is_(None))
        linhas = (
            consulta.order_by(Notification.created_at.desc(), Notification.id.desc())
            .limit(max(1, min(int(limit or 30), 100)))
            .all()
        )
        saida = []
        for item in linhas:
            try:
                payload = json.loads(item.payload or "{}")
            except ValueError:
                payload = {}
            saida.append({
                "id": item.id,
                "type": item.type,
                "payload": payload,
                "read": bool(item.read_at),
                "created_at": item.created_at,
            })
        return saida


def mark_all_notifications_read(workspace_id: int, user_id) -> int:
    total = 0
    if user_id:
        with Session(get_engine()) as sess:
            agora = _agora()
            linhas = (
                sess.query(Notification)
                .filter_by(workspace_id=workspace_id, user_id=user_id, read_at=None)
                .all()
            )
            for item in linhas:
                item.read_at = agora
            total = len(linhas)
            if total:
                sess.commit()
    return int(total)


def delete_notification(notification_id: int, workspace_id: int, user_id) -> bool:
    removido = False
    if user_id:
        with Session(get_engine()) as sess:
            item = sess.query(Notification).filter_by(
                id=notification_id, workspace_id=workspace_id, user_id=user_id
            ).first()
            if item:
                sess.delete(item)
                sess.commit()
                removido = True
    return removido


def get_notification_preferences(workspace_id: int, user_id) -> dict:
    resultado = {"default": "inapp", "types": {}, "last_deadline_check": None}
    if user_id:
        with Session(get_engine()) as sess:
            linhas = (
                sess.query(NotificationPreference)
                .filter_by(workspace_id=workspace_id, user_id=user_id)
                .all()
            )
            for linha in linhas:
                if linha.tipo == "*":
                    if linha.canal in CANAIS_NOTIFICACAO:
                        resultado["default"] = linha.canal
                    resultado["last_deadline_check"] = linha.last_deadline_check
                elif linha.canal in CANAIS_NOTIFICACAO:
                    resultado["types"][linha.tipo] = linha.canal
    return resultado


def save_notification_preferences(workspace_id: int, user_id, data: dict) -> dict:
    if user_id:
        with Session(get_engine()) as sess:
            padrao = data.get("default")
            if padrao in CANAIS_NOTIFICACAO:
                linha = (
                    sess.query(NotificationPreference)
                    .filter_by(workspace_id=workspace_id, user_id=user_id, tipo="*")
                    .first()
                )
                if not linha:
                    sess.add(NotificationPreference(
                        workspace_id=workspace_id, user_id=user_id,
                        tipo="*", canal=padrao,
                    ))
                else:
                    linha.canal = padrao
            tipos = data.get("types")
            if isinstance(tipos, dict):
                for tipo, canal in tipos.items():
                    valido = (
                        isinstance(tipo, str) and bool(tipo)
                        and len(tipo) <= 40 and canal in CANAIS_NOTIFICACAO
                    )
                    if valido:
                        linha = (
                            sess.query(NotificationPreference)
                            .filter_by(
                                workspace_id=workspace_id, user_id=user_id, tipo=tipo
                            )
                            .first()
                        )
                        if not linha:
                            sess.add(NotificationPreference(
                                workspace_id=workspace_id, user_id=user_id,
                                tipo=tipo, canal=canal,
                            ))
                        else:
                            linha.canal = canal
            sess.commit()
    return get_notification_preferences(workspace_id, user_id)


def checar_prazos(workspace_id: int, user_id):
    """Cria alertas de prazo no máximo uma vez por dia, sem job em memória."""
    if user_id:
        with Session(get_engine()) as sess:
            hoje = datetime.now(timezone.utc).date()
            geral = (
                sess.query(NotificationPreference)
                .filter_by(workspace_id=workspace_id, user_id=user_id, tipo="*")
                .first()
            )
            if not geral:
                geral = NotificationPreference(
                    workspace_id=workspace_id, user_id=user_id, tipo="*", canal=None
                )
                sess.add(geral)
            ultima = geral.last_deadline_check
            ja_verificado = bool(
                ultima and len(ultima) >= 10 and ultima[:10] == hoje.isoformat()
            )
            if not ja_verificado:
                membros = [
                    row[0]
                    for row in sess.query(Member.id).filter(
                        Member.workspace_id == workspace_id, Member.user_id == user_id
                    ).all()
                ]
                equipes = [
                    row[0]
                    for row in sess.query(TeamMember.team_id)
                    .join(Member, TeamMember.member_id == Member.id)
                    .filter(
                        Member.workspace_id == workspace_id, Member.user_id == user_id
                    )
                    .all()
                ]
                amanha = (hoje + timedelta(days=1)).isoformat()
                tarefas = (
                    sess.query(Task, Project)
                    .join(Project, Task.project_id == Project.id)
                    .filter(
                        Project.workspace_id == workspace_id,
                        Task.archived_at.is_(None),
                        Task.completed_at.is_(None),
                        Task.due_date.isnot(None),
                        Task.due_date <= amanha,
                    )
                    .all()
                )
                for tarefa, projeto in tarefas:
                    responsaveis = set(_ids_membros_responsaveis(sess, tarefa))
                    eh_responsavel = bool(responsaveis.intersection(membros))
                    if not eh_responsavel and tarefa.assignee_team_id in equipes:
                        eh_responsavel = True
                    if eh_responsavel:
                        vencimento = tarefa.due_date[:10]
                        tipo = "deadline_tomorrow"
                        mensagem = f"A tarefa “{tarefa.title}” vence amanhã."
                        if vencimento < hoje.isoformat():
                            tipo = "deadline_overdue"
                            mensagem = (
                                f"A tarefa “{tarefa.title}” venceu em "
                                + formatar_data_br(vencimento) + "."
                            )
                        payload = {
                            "task_id": tarefa.id,
                            "project_id": projeto.id,
                            "project_title": projeto.name,
                            "title": tarefa.title,
                            "due_date": vencimento,
                            "message": mensagem,
                        }
                        _notificar(
                            sess, workspace_id, user_id, tipo, payload,
                            dedupe_key=(
                                "prazo:" + str(tarefa.id) + ":" + tipo + ":"
                                + vencimento
                            ),
                        )
                geral.last_deadline_check = hoje.isoformat()
                sess.commit()


def mark_notification_read(notification_id: int, workspace_id: int, user_id):
    if not user_id:
        return False
    with Session(get_engine()) as sess:
        item = sess.query(Notification).filter_by(
            id=notification_id, workspace_id=workspace_id, user_id=user_id
        ).first()
        if not item:
            return False
        item.read_at = _agora()
        sess.commit()
        return True


# ─── Métricas ───────────────────────────────────────────────────────────────


def _data_iso(valor):
    resultado = None
    if isinstance(valor, str) and len(valor) >= 10:
        try:
            resultado = date.fromisoformat(valor[:10])
        except ValueError:
            resultado = None
    return resultado


def _idade_em_dias(tarefa, hoje):
    dias = 0
    inicio = _data_iso(tarefa.created_at)
    if inicio is not None:
        dias = max(0, (hoje - inicio).days)
    return dias


def _entregas_por_dia(tarefas_concluidas, dias=14):
    hoje = date.today()
    serie = {}
    for offset in range(dias - 1, -1, -1):
        serie[(hoje - timedelta(days=offset)).isoformat()] = 0
    for tarefa in tarefas_concluidas:
        dia = (tarefa.completed_at or "")[:10]
        if dia in serie:
            serie[dia] += 1
    return [{"date": dia, "completed": serie[dia]} for dia in sorted(serie)]


def _resumo_prazos(tarefas, projeto_nomes=None, limite=5):
    hoje = date.today()
    prazo = hoje + timedelta(days=7)
    iminentes = []
    sem_prazo = 0
    for tarefa in tarefas:
        vencimento = _data_iso(tarefa.due_date)
        if vencimento is None:
            sem_prazo += 1
        elif vencimento >= hoje and vencimento <= prazo:
            nome_projeto = ""
            if projeto_nomes is not None:
                nome_projeto = projeto_nomes.get(tarefa.project_id, "")
            iminentes.append({
                "id": tarefa.id,
                "title": tarefa.title,
                "due_date": tarefa.due_date[:10],
                "priority": tarefa.priority,
                "project_name": nome_projeto,
            })
    iminentes.sort(key=lambda item: (item["due_date"], item["title"].lower()))
    return {
        "soon": len(iminentes),
        "without_due": sem_prazo,
        "upcoming": iminentes[:limite],
    }


def _resumo_etiquetas(sess, tarefas, workspace_id):
    contador = {}
    ids = [tarefa.id for tarefa in tarefas]
    if ids:
        etiquetas = {
            etiqueta.id: etiqueta
            for etiqueta in sess.query(Label).filter_by(workspace_id=workspace_id).all()
        }
        vinculos = sess.query(TaskLabel).filter(TaskLabel.task_id.in_(ids)).all()
        for vinculo in vinculos:
            etiqueta = etiquetas.get(vinculo.label_id)
            if etiqueta is not None:
                item = contador.setdefault(
                    etiqueta.name,
                    {"name": etiqueta.name, "color": etiqueta.color, "count": 0},
                )
                item["count"] += 1
    return sorted(contador.values(), key=lambda item: (-item["count"], item["name"].lower()))


def _resumo_esforco(sess, tarefas, membros_map):
    ids = [tarefa.id for tarefa in tarefas]
    total_segundos = 0
    com_tempo = 0
    por_membro = {}
    por_usuario = {}
    for info in membros_map.values():
        if info.get("user_id"):
            por_usuario[info["user_id"]] = info
    if ids:
        entradas = sess.query(TimeEntry).filter(TimeEntry.task_id.in_(ids)).all()
        tarefas_com_tempo = set()
        for entrada in entradas:
            segundos = max(0, int(entrada.duration_seconds or 0))
            total_segundos += segundos
            tarefas_com_tempo.add(entrada.task_id)
            info = por_usuario.get(entrada.user_id)
            nome = info["name"] if info is not None else "Sem membro"
            cor = info["color"] if info is not None else "#9a9aa4"
            registro = por_membro.setdefault(
                nome, {"name": nome, "color": cor, "seconds": 0}
            )
            registro["seconds"] += segundos
        com_tempo = len(tarefas_com_tempo)
    return {
        "tracked_hours": round(total_segundos / 3600, 1),
        "estimated_points": round(sum(float(t.estimate or 0) for t in tarefas), 1),
        "tasks_with_time": com_tempo,
        "by_member": [
            {
                "name": item["name"],
                "color": item["color"],
                "hours": round(item["seconds"] / 3600, 1),
            }
            for item in sorted(por_membro.values(), key=lambda item: -item["seconds"])
        ],
    }


def get_project_metrics(project_id: int, workspace_id: int, days: int = 14):
    with Session(get_engine()) as sess:
        projeto = _projeto_do_workspace(sess, project_id, workspace_id)
        if not projeto:
            return None
        tarefas = sess.query(Task).filter_by(project_id=project_id).all()
        hoje = date.today()
        concluidas = [t for t in tarefas if t.completed_at]
        abertas = [t for t in tarefas if not t.completed_at and not t.archived_at]
        atrasadas = [
            t for t in abertas
            if t.due_date and t.due_date < hoje.isoformat()
        ]

        por_coluna = []
        for coluna in (
            sess.query(ProjectColumn)
            .filter_by(project_id=project_id)
            .order_by(ProjectColumn.position)
            .all()
        ):
            por_coluna.append({
                "id": coluna.id,
                "name": coluna.name,
                "count": sum(1 for t in tarefas if t.column_id == coluna.id),
            })
        sem_coluna = sum(1 for t in tarefas if t.column_id is None)
        por_coluna.append({"id": None, "name": "Backlog", "count": sem_coluna})

        por_prioridade = []
        for prioridade in PRIORITIES:
            por_prioridade.append({
                "priority": prioridade,
                "count": sum(1 for t in tarefas if t.priority == prioridade),
            })

        throughput = {}
        for offset in range(days - 1, -1, -1):
            dia = (hoje - timedelta(days=offset)).isoformat()
            throughput[dia] = 0
        for tarefa in concluidas:
            dia = (tarefa.completed_at or "")[:10]
            if dia in throughput:
                throughput[dia] += 1

        ciclo = []
        for tarefa in concluidas:
            try:
                inicio = datetime.fromisoformat(tarefa.created_at)
                fim = datetime.fromisoformat(tarefa.completed_at)
                ciclo.append((fim - inicio).total_seconds() / 86400)
            except (TypeError, ValueError):
                continue

        sprint_ativo = (
            sess.query(Sprint)
            .filter_by(project_id=project_id, status="active")
            .order_by(Sprint.created_at.desc())
            .first()
        )
        burndown = []
        if sprint_ativo:
            tarefas_sprint = [t for t in tarefas if t.sprint_id == sprint_ativo.id]
            total = len(tarefas_sprint)
            inicio = sprint_ativo.starts_on or hoje.isoformat()
            fim = sprint_ativo.ends_on or hoje.isoformat()
            try:
                data_inicio = date.fromisoformat(inicio)
                data_fim = date.fromisoformat(fim)
            except ValueError:
                data_inicio = data_fim = hoje
            if data_fim < data_inicio:
                data_fim = data_inicio
            cursor = data_inicio
            while cursor <= data_fim and len(burndown) < 90:
                feitas = sum(
                    1 for t in tarefas_sprint
                    if t.completed_at and t.completed_at[:10] <= cursor.isoformat()
                )
                burndown.append({"date": cursor.isoformat(), "remaining": total - feitas})
                cursor += timedelta(days=1)

        velocity = []
        for sprint in (
            sess.query(Sprint)
            .filter_by(project_id=project_id, status="closed")
            .order_by(Sprint.created_at)
            .all()
        ):
            velocity.append({
                "id": sprint.id,
                "name": sprint.name,
                "done": sum(1 for t in tarefas if t.sprint_id == sprint.id and t.completed_at),
            })

        carga = {}
        for tarefa in abertas:
            chaves = [("member", mid) for mid in _ids_membros_responsaveis(sess, tarefa)]
            if not chaves and tarefa.assignee_team_id:
                chaves = [("team", tarefa.assignee_team_id)]
            for chave in chaves:
                dados = carga.setdefault(chave, {"count": 0, "estimate": 0.0})
                dados["count"] += 1
                dados["estimate"] += float(tarefa.estimate or 0)
        membros, times, _ = _contexto(sess, workspace_id)
        carga_lista = []
        for (tipo, ident), dados in carga.items():
            nome = None
            cor = None
            if tipo == "member" and ident in membros:
                nome, cor = membros[ident]["name"], membros[ident]["color"]
            elif tipo == "team" and ident in times:
                nome, cor = times[ident]["name"], times[ident]["color"]
            carga_lista.append({
                "type": tipo, "id": ident, "name": nome or "?",
                "color": cor, "count": dados["count"], "estimate": round(dados["estimate"], 1),
            })
        carga_lista.sort(key=lambda item: (-item["estimate"], -item["count"]))

        wip = []
        for coluna in por_coluna:
            na_coluna = [t for t in abertas if t.column_id == coluna["id"]]
            idades = [_idade_em_dias(t, hoje) for t in na_coluna]
            mais_antiga = 0
            if idades:
                mais_antiga = max(idades)
            wip.append({
                "id": coluna["id"],
                "name": coluna["name"],
                "open": len(na_coluna),
                "oldest_days": mais_antiga,
            })

        idades_abertas = [_idade_em_dias(t, hoje) for t in abertas]
        mais_antiga = 0
        if idades_abertas:
            mais_antiga = max(idades_abertas)
        aging = {
            "over_7_days": sum(1 for dias in idades_abertas if dias > 7),
            "over_30_days": sum(1 for dias in idades_abertas if dias > 30),
            "oldest_days": mais_antiga,
        }

        pontualidade = {"on_time": 0, "late": 0, "without_due": 0}
        for tarefa in concluidas:
            if not tarefa.due_date:
                pontualidade["without_due"] += 1
            elif (tarefa.completed_at or "")[:10] <= tarefa.due_date[:10]:
                pontualidade["on_time"] += 1
            else:
                pontualidade["late"] += 1

        restante = 0
        if burndown:
            restante = burndown[-1]["remaining"]
        media_diaria = 0.0
        if throughput:
            media_diaria = sum(throughput.values()) / len(throughput)
        dias_estimados = 0
        if media_diaria > 0:
            dias_estimados = int(-(-restante // media_diaria))
        previsao = None
        if restante > 0 and dias_estimados > 0:
            previsao = (hoje + timedelta(days=dias_estimados)).isoformat()
        forecast = {
            "remaining": restante,
            "average_per_day": round(media_diaria, 2),
            "days": dias_estimados,
            "eta": previsao,
        }

        nomes_dias = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]
        entregas_semana = [{"day": nome, "count": 0} for nome in nomes_dias]
        for tarefa in concluidas:
            dia_conclusao = _data_iso(tarefa.completed_at)
            if dia_conclusao is not None:
                entregas_semana[dia_conclusao.weekday()]["count"] += 1

        ids_abertas = {t.id for t in abertas}
        bloqueadas = 0
        if ids_abertas:
            dependencias = (
                sess.query(TaskDependency)
                .filter(TaskDependency.task_id.in_(ids_abertas))
                .all()
            )
            for dependencia in dependencias:
                anterior = sess.query(Task).filter_by(id=dependencia.depends_on_task_id).first()
                if anterior is not None and not anterior.completed_at:
                    bloqueadas += 1

        return {
            "totals": {
                "total": len(tarefas),
                "done": len(concluidas),
                "open": len(abertas),
                "overdue": len(atrasadas),
            },
            "by_column": por_coluna,
            "by_priority": por_prioridade,
            "throughput": [{"date": d, "completed": n} for d, n in throughput.items()],
            "burndown": burndown,
            "active_sprint": sprint_ativo.to_dict() if sprint_ativo else None,
            "velocity": velocity,
            "cycle_time_days": round(sum(ciclo) / len(ciclo), 1) if ciclo else None,
            "workload": carga_lista,
            "wip": wip,
            "aging": aging,
            "deadlines": _resumo_prazos(abertas),
            "punctuality": pontualidade,
            "forecast": forecast,
            "effort": _resumo_esforco(sess, tarefas, membros),
            "by_label": _resumo_etiquetas(sess, tarefas, workspace_id),
            "deliveries_by_weekday": entregas_semana,
            "dependencies": {
                "blocked": bloqueadas,
                "with_parent": sum(1 for t in abertas if t.parent_task_id),
            },
        }


def get_workspace_dashboard_metrics(workspace_id: int):
    """Calcula métricas consolidadas de projetos, pessoas, equipes e ranking de produtividade."""
    with Session(get_engine()) as sess:
        projetos = sess.query(Project).filter_by(workspace_id=workspace_id).all()
        projeto_ids = [p.id for p in projetos if not p.archived_at]
        if not projeto_ids:
            tarefas = []
        else:
            tarefas = (
                sess.query(Task)
                .filter(Task.project_id.in_(projeto_ids), Task.archived_at.is_(None))
                .all()
            )

        hoje = date.today().isoformat()
        total_tasks = len(tarefas)
        concluidas = [t for t in tarefas if t.completed_at]
        abertas = [t for t in tarefas if not t.completed_at]
        atrasadas = [t for t in abertas if t.due_date and t.due_date < hoje]
        com_prazo = [t for t in tarefas if t.due_date]

        total_estimate = sum(float(t.estimate or 0) for t in tarefas)
        done_estimate = sum(float(t.estimate or 0) for t in concluidas)

        # Contexto de membros e equipes do workspace
        membros_map, times_map, _ = _contexto(sess, workspace_id)

        # ─── Estatísticas e Ranking por Pessoa ─────────────────────────────
        # Inicializa todos os membros do workspace para garantir presença no ranking
        member_stats = {}
        for m_id, m_info in membros_map.items():
            member_stats[m_id] = {
                "id": m_id,
                "name": m_info["name"],
                "color": m_info["color"],
                "total": 0,
                "done": 0,
                "open": 0,
                "overdue": 0,
                "on_time": 0,
                "estimate_done": 0.0,
                "points": 0,
            }

        # ─── Estatísticas por Área ─────────────────────────────────────────
        espacos = {
            s.id: s
            for s in sess.query(Space).filter_by(workspace_id=workspace_id).all()
        }
        projeto_espaco = {p.id: p.space_id for p in projetos}
        area_stats = {}
        for s_id, s in espacos.items():
            if s.archived_at:
                continue
            area_stats[s_id] = {
                "id": s_id,
                "name": s.name,
                "color": s.color,
                "total": 0,
                "done": 0,
                "open": 0,
                "overdue": 0,
                "estimate_done": 0.0,
                "points": 0,
            }

        # Processamento das tarefas
        for t in tarefas:
            ids_membros = _ids_membros_responsaveis(sess, t)
            est = float(t.estimate or 0)
            is_done = bool(t.completed_at)
            is_overdue = not is_done and bool(t.due_date and t.due_date < hoje)
            done_on_time = is_done and (not t.due_date or (t.completed_at[:10] <= t.due_date))

            # Por membro (uma tarefa pode ter vários responsáveis)
            for m_id in ids_membros:
                if m_id not in member_stats:
                    continue
                st = member_stats[m_id]
                st["total"] += 1
                if is_done:
                    st["done"] += 1
                    st["estimate_done"] += est
                    if done_on_time:
                        st["on_time"] += 1
                        st["points"] += 70 + int(est * 10)  # 50 base + 20 bônus pontualidade + 10/pt
                    else:
                        st["points"] += 40 + int(est * 10)  # entregue com atraso
                else:
                    st["open"] += 1
                    if is_overdue:
                        st["overdue"] += 1
                        st["points"] = max(0, st["points"] - 15)

            # Por área
            s_id = projeto_espaco.get(t.project_id)
            if s_id and s_id in area_stats:
                st = area_stats[s_id]
                st["total"] += 1
                if is_done:
                    st["done"] += 1
                    st["estimate_done"] += est
                    st["points"] += 50 + int(est * 10)
                else:
                    st["open"] += 1
                    if is_overdue:
                        st["overdue"] += 1
                        st["points"] = max(0, st["points"] - 10)

        # Monta lista de ranking de membros
        ranking = list(member_stats.values())
        for r in ranking:
            r["estimate_done"] = round(r["estimate_done"], 1)
            r["rate"] = round((r["done"] / r["total"] * 100), 1) if r["total"] > 0 else 0.0
            r["on_time_rate"] = round((r["on_time"] / r["done"] * 100), 1) if r["done"] > 0 else 100.0

        ranking.sort(key=lambda x: (-x["points"], -x["done"], -x["estimate_done"], x["name"].lower()))
        for idx, item in enumerate(ranking):
            item["rank"] = idx + 1

        # Monta lista de áreas
        areas_list = list(area_stats.values())
        for ar in areas_list:
            ar["estimate_done"] = round(ar["estimate_done"], 1)
            ar["rate"] = round((ar["done"] / ar["total"] * 100), 1) if ar["total"] > 0 else 0.0
        areas_list.sort(key=lambda x: (-x["done"], -x["total"], x["name"].lower()))

        # Projetos resumo
        projects_summary = []
        for p in projetos:
            if p.archived_at:
                continue
            p_tasks = [t for t in tarefas if t.project_id == p.id]
            p_done = sum(1 for t in p_tasks if t.completed_at)
            p_total = len(p_tasks)
            projects_summary.append({
                "id": p.id,
                "name": p.name,
                "color": p.color,
                "total": p_total,
                "done": p_done,
                "open": p_total - p_done,
                "rate": round((p_done / p_total * 100), 1) if p_total > 0 else 0.0,
            })
        projects_summary.sort(key=lambda x: (-x["total"], x["name"].lower()))

        completion_rate = round((len(concluidas) / total_tasks * 100), 1) if total_tasks > 0 else 0.0

        nomes_projetos = {p.id: p.name for p in projetos}
        prioridades = []
        for prioridade in PRIORITIES:
            prioridades.append({
                "priority": prioridade,
                "count": sum(1 for t in tarefas if t.priority == prioridade),
            })

        pontualidade = {"on_time": 0, "late": 0, "without_due": 0}
        for tarefa in concluidas:
            if not tarefa.due_date:
                pontualidade["without_due"] += 1
            elif (tarefa.completed_at or "")[:10] <= tarefa.due_date[:10]:
                pontualidade["on_time"] += 1
            else:
                pontualidade["late"] += 1

        for resumo in projects_summary:
            resumo["overdue"] = sum(
                1 for t in abertas
                if t.project_id == resumo["id"] and t.due_date and t.due_date < hoje
            )

        return {
            "totals": {
                "total_projects": len(projeto_ids),
                "total_tasks": total_tasks,
                "done": len(concluidas),
                "open": len(abertas),
                "overdue": len(atrasadas),
                "completion_rate": completion_rate,
                "total_estimate": round(total_estimate, 1),
                "done_estimate": round(done_estimate, 1),
            },
            "ranking": ranking,
            "areas": areas_list,
            "teams": areas_list,
            "projects": projects_summary,
            "throughput": _entregas_por_dia(concluidas),
            "deadlines": _resumo_prazos(abertas, nomes_projetos),
            "by_priority": prioridades,
            "punctuality": pontualidade,
        }


# ─── Automações e filtros salvos ────────────────────────────────────────────


def list_automation_rules(project_id: int, workspace_id: int):
    with Session(get_engine()) as sess:
        if not _projeto_do_workspace(sess, project_id, workspace_id):
            return []
        return [
            regra.to_dict()
            for regra in sess.query(AutomationRule)
            .filter_by(project_id=project_id)
            .order_by(AutomationRule.id)
            .all()
        ]


def validate_automation_payload(workspace_id: int, data: dict, partial: bool = False):
    """Valida gatilho, condições e ações de uma automação.

    Retorna uma mensagem de erro ou None. ``partial=True`` valida apenas os
    campos presentes (usado no PATCH).
    """
    erro = None
    if not isinstance(data, dict):
        erro = "Dados da automação inválidos."
    else:
        if "trigger" in data or not partial:
            gatilho = _texto(data.get("trigger"), 60) or "task.created"
            if gatilho not in AUTOMATION_TRIGGERS:
                erro = "Gatilho de automação não suportado."
        if erro is None and ("conditions" in data or not partial):
            condicoes = data.get("conditions") or {}
            if not isinstance(condicoes, dict):
                erro = "conditions deve ser um objeto."
            elif condicoes.get("priority") not in (None, *PRIORITIES):
                erro = "Prioridade da condição inválida."
        if erro is None and ("actions" in data or not partial):
            acoes = data.get("actions") or []
            if not isinstance(acoes, list):
                erro = "actions deve ser uma lista."
            else:
                with Session(get_engine()) as sess:
                    for acao in acoes:
                        if erro is not None:
                            continue
                        if not isinstance(acao, dict):
                            erro = "Ação de automação inválida."
                        elif acao.get("type") not in AUTOMATION_ACTIONS:
                            erro = "Tipo de ação de automação não suportado."
                        elif acao.get("type") == "set_priority":
                            if acao.get("value") not in PRIORITIES:
                                erro = "Prioridade da ação inválida."
                        elif acao.get("type") == "add_label":
                            label_id = acao.get("label_id")
                            if not isinstance(label_id, int):
                                erro = "label_id inválido."
                            else:
                                existe = sess.query(Label.id).filter_by(
                                    id=label_id, workspace_id=workspace_id
                                ).first()
                                if not existe:
                                    erro = "Label não pertence a este workspace."
    return erro


def create_automation_rule(project_id: int, workspace_id: int, data: dict):
    nome = _texto(data.get("name"), 100)
    if not nome:
        return None
    if validate_automation_payload(workspace_id, data):
        return None
    with Session(get_engine()) as sess:
        if not _projeto_do_workspace(sess, project_id, workspace_id):
            return None
        regra = AutomationRule(
            project_id=project_id,
            name=nome,
            trigger=_texto(data.get("trigger"), 60) or "task.created",
            conditions=json.dumps(data.get("conditions") or {}, ensure_ascii=False),
            actions=json.dumps(data.get("actions") or [], ensure_ascii=False),
            enabled=bool(data.get("enabled", True)),
        )
        sess.add(regra)
        sess.commit()
        sess.refresh(regra)
        return regra.to_dict()


def update_automation_rule(rule_id: int, project_id: int, workspace_id: int, data: dict):
    if validate_automation_payload(workspace_id, data, partial=True):
        return None
    with Session(get_engine()) as sess:
        if not _projeto_do_workspace(sess, project_id, workspace_id):
            return None
        regra = sess.query(AutomationRule).filter_by(id=rule_id, project_id=project_id).first()
        if not regra:
            return None
        if "name" in data:
            nome = _texto(data.get("name"), 100)
            if nome:
                regra.name = nome
        if "trigger" in data:
            regra.trigger = _texto(data.get("trigger"), 60) or regra.trigger
        if "conditions" in data:
            regra.conditions = json.dumps(data.get("conditions") or {}, ensure_ascii=False)
        if "actions" in data:
            regra.actions = json.dumps(data.get("actions") or [], ensure_ascii=False)
        if "enabled" in data:
            regra.enabled = bool(data.get("enabled"))
        sess.commit()
        sess.refresh(regra)
        return regra.to_dict()


def delete_automation_rule(rule_id: int, project_id: int, workspace_id: int):
    with Session(get_engine()) as sess:
        if not _projeto_do_workspace(sess, project_id, workspace_id):
            return False
        n = sess.query(AutomationRule).filter_by(id=rule_id, project_id=project_id).delete()
        sess.commit()
        return bool(n)


def list_saved_filters(workspace_id: int, user_id):
    if not user_id:
        return []
    with Session(get_engine()) as sess:
        filtros = sess.query(SavedFilter).filter_by(
            workspace_id=workspace_id, user_id=user_id
        ).order_by(SavedFilter.name).all()
        saida = []
        for filtro in filtros:
            try:
                query = json.loads(filtro.query or "{}")
            except ValueError:
                query = {}
            saida.append({
                "id": filtro.id, "name": filtro.name, "query": query,
            })
        return saida


def save_filter(workspace_id: int, user_id, name: str, query: dict):
    if not user_id:
        return None
    nome = _texto(name, 80)
    if not nome:
        return None
    with Session(get_engine()) as sess:
        existente = sess.query(SavedFilter).filter_by(
            workspace_id=workspace_id, user_id=user_id, name=nome
        ).first()
        if existente:
            existente.query = json.dumps(query or {}, ensure_ascii=False)
            sess.commit()
            sess.refresh(existente)
            return {"id": existente.id, "name": existente.name, "query": query}
        filtro = SavedFilter(
            workspace_id=workspace_id, user_id=user_id, name=nome,
            query=json.dumps(query or {}, ensure_ascii=False),
        )
        sess.add(filtro)
        sess.commit()
        sess.refresh(filtro)
        return {"id": filtro.id, "name": filtro.name, "query": query}


def delete_saved_filter(filter_id: int, workspace_id: int, user_id) -> bool:
    """Exclui um filtro salvo pertencente ao usuário e workspace informados."""
    resultado = False
    if user_id:
        with Session(get_engine()) as sess:
            filtro = sess.query(SavedFilter).filter_by(
                id=filter_id, workspace_id=workspace_id, user_id=user_id
            ).first()
            if filtro:
                sess.delete(filtro)
                sess.commit()
                resultado = True
    return resultado


def _tarefa_com_usuario(sess, task_id: int, workspace_id: int):
    return (
        sess.query(Task)
        .join(Project, Task.project_id == Project.id)
        .filter(Task.id == task_id, Project.workspace_id == workspace_id)
        .first()
    )


def list_time_entries(task_id: int, workspace_id: int):
    with Session(get_engine()) as sess:
        tarefa = _tarefa_com_usuario(sess, task_id, workspace_id)
        resultado = []
        if tarefa:
            rows = (
                sess.query(TimeEntry, User)
                .join(User, User.id == TimeEntry.user_id)
                .filter(TimeEntry.task_id == task_id)
                .order_by(TimeEntry.started_at.desc(), TimeEntry.id.desc())
                .all()
            )
            for entry, user in rows:
                dados = entry.to_dict()
                dados["user_name"] = user.google_name or user.google_email
                resultado.append(dados)
        return resultado


def start_time_entry(task_id: int, workspace_id: int, user_id, description: str = ""):
    resultado = None
    erro = None
    if not user_id:
        erro = "Faça login com Google para registrar tempo."
    else:
        with Session(get_engine()) as sess:
            tarefa = _tarefa_com_usuario(sess, task_id, workspace_id)
            if not tarefa:
                erro = "Tarefa não encontrada."
            else:
                ativo = (
                    sess.query(TimeEntry)
                    .join(Task, TimeEntry.task_id == Task.id)
                    .join(Project, Task.project_id == Project.id)
                    .filter(
                        TimeEntry.user_id == user_id,
                        TimeEntry.ended_at.is_(None),
                        Project.workspace_id == workspace_id,
                    )
                    .first()
                )
                if ativo:
                    erro = "Você já tem um cronômetro ativo neste workspace."
                else:
                    agora = _agora()
                    entry = TimeEntry(
                        task_id=task_id,
                        user_id=user_id,
                        description=_texto(description, 300),
                        status="running",
                        accumulated_seconds=0,
                        resumed_at=agora,
                        idle_seconds=0,
                        source="timer",
                    )
                    sess.add(entry)
                    sess.commit()
                    sess.refresh(entry)
                    resultado = entry.to_dict()
    return resultado, erro


def get_active_time_entry(workspace_id: int, user_id):
    resultado = None
    if user_id:
        with Session(get_engine()) as sess:
            row = (
                sess.query(TimeEntry, Task)
                .join(Task, TimeEntry.task_id == Task.id)
                .join(Project, Task.project_id == Project.id)
                .filter(
                    TimeEntry.user_id == user_id,
                    TimeEntry.ended_at.is_(None),
                    Project.workspace_id == workspace_id,
                )
                .order_by(TimeEntry.started_at.desc(), TimeEntry.id.desc())
                .first()
            )
            if row:
                entry, task = row
                resultado = entry.to_dict()
                resultado["task_title"] = task.title
    return resultado


def _segundos_entre(inicio, fim) -> int:
    total = 0
    if inicio and fim:
        try:
            total = max(
                0,
                int(
                    (
                        datetime.fromisoformat(fim) - datetime.fromisoformat(inicio)
                    ).total_seconds()
                ),
            )
        except ValueError:
            total = 0
    return total


def _total_segundos_entry(entry, agora=None) -> int:
    fim = agora or _agora()
    total = int(entry.accumulated_seconds or 0)
    if (entry.status or "running") == "running" and entry.resumed_at:
        total += _segundos_entre(entry.resumed_at, fim)
    return max(0, total - int(entry.idle_seconds or 0))


def _time_entry_ativa(sess, workspace_id: int, user_id):
    return (
        sess.query(TimeEntry)
        .join(Task, TimeEntry.task_id == Task.id)
        .join(Project, Task.project_id == Project.id)
        .filter(
            TimeEntry.user_id == user_id,
            TimeEntry.ended_at.is_(None),
            Project.workspace_id == workspace_id,
        )
        .order_by(TimeEntry.started_at.desc(), TimeEntry.id.desc())
        .first()
    )


def _time_entry_owned(sess, entry_id: int, workspace_id: int, user_id):
    return (
        sess.query(TimeEntry, Task)
        .join(Task, TimeEntry.task_id == Task.id)
        .join(Project, Task.project_id == Project.id)
        .filter(
            TimeEntry.id == entry_id,
            TimeEntry.user_id == user_id,
            Project.workspace_id == workspace_id,
        )
        .first()
    )


def _payload_time_entry(sess, entry):
    dados = entry.to_dict()
    titulo = sess.query(Task.title).filter_by(id=entry.task_id).scalar()
    dados["task_title"] = titulo or ""
    return dados


def pause_time_entry(workspace_id: int, user_id):
    resultado = None
    erro = None
    if not user_id:
        erro = "Faça login com Google para registrar tempo."
    else:
        with Session(get_engine()) as sess:
            entry = _time_entry_ativa(sess, workspace_id, user_id)
            if not entry:
                erro = "Não há cronômetro ativo neste workspace."
            else:
                agora = _agora()
                if (entry.status or "running") == "running":
                    acumulado = int(entry.accumulated_seconds or 0)
                    acumulado += _segundos_entre(
                        entry.resumed_at or entry.started_at, agora
                    )
                    entry.accumulated_seconds = acumulado
                    entry.status = "paused"
                    entry.resumed_at = None
                sess.commit()
                sess.refresh(entry)
                resultado = _payload_time_entry(sess, entry)
    return resultado, erro


def resume_time_entry(workspace_id: int, user_id):
    resultado = None
    erro = None
    if not user_id:
        erro = "Faça login com Google para registrar tempo."
    else:
        with Session(get_engine()) as sess:
            entry = _time_entry_ativa(sess, workspace_id, user_id)
            if not entry:
                erro = "Não há cronômetro pausado neste workspace."
            else:
                if (entry.status or "running") == "paused":
                    entry.status = "running"
                    entry.resumed_at = _agora()
                sess.commit()
                sess.refresh(entry)
                resultado = _payload_time_entry(sess, entry)
    return resultado, erro


def register_idle_time(workspace_id: int, user_id, seconds):
    resultado = None
    erro = None
    if not user_id:
        erro = "Faça login com Google para registrar tempo."
    else:
        valor = _numero(seconds)
        if valor is False or valor is None or valor < 0:
            erro = "Tempo ocioso inválido."
        else:
            with Session(get_engine()) as sess:
                entry = _time_entry_ativa(sess, workspace_id, user_id)
                if not entry:
                    erro = "Não há cronômetro ativo neste workspace."
                else:
                    limite = _total_segundos_entry(entry) + int(entry.idle_seconds or 0)
                    entry.idle_seconds = min(int(valor), limite)
                    sess.commit()
                    sess.refresh(entry)
                    resultado = _payload_time_entry(sess, entry)
    return resultado, erro


def _dados_lancamento(data):
    validado = {"erro": None}
    dia = _data(data.get("date"))
    if dia is False:
        validado["erro"] = "Data inválida (use AAAA-MM-DD)."
    else:
        if not dia:
            dia = datetime.now(timezone.utc).date().isoformat()
        minutos = _numero(data.get("duration_minutes"))
        if minutos is False or minutos is None or minutos <= 0 or minutos > 1440:
            validado["erro"] = "Duração inválida (informe de 1 a 1440 minutos)."
        else:
            segundos = int(round(minutos * 60))
            inicio = datetime.fromisoformat(dia + "T00:00:00+00:00")
            validado = {
                "erro": None,
                "started_at": inicio.isoformat(),
                "ended_at": (inicio + timedelta(seconds=segundos)).isoformat(),
                "duration_seconds": segundos,
                "description": _texto(data.get("description", ""), 300),
            }
    return validado


def create_manual_time_entry(task_id: int, workspace_id: int, user_id, data):
    resultado = None
    erro = None
    if not user_id:
        erro = "Faça login com Google para registrar tempo."
    else:
        lancamento = _dados_lancamento(data or {})
        if lancamento["erro"]:
            erro = lancamento["erro"]
        else:
            with Session(get_engine()) as sess:
                tarefa = _tarefa_com_usuario(sess, task_id, workspace_id)
                if not tarefa:
                    erro = "Tarefa não encontrada."
                else:
                    entry = TimeEntry(
                        task_id=task_id,
                        user_id=user_id,
                        started_at=lancamento["started_at"],
                        ended_at=lancamento["ended_at"],
                        duration_seconds=lancamento["duration_seconds"],
                        description=lancamento["description"],
                        status="stopped",
                        accumulated_seconds=lancamento["duration_seconds"],
                        resumed_at=None,
                        idle_seconds=0,
                        source="manual",
                    )
                    sess.add(entry)
                    sess.flush()
                    _registrar_atividade(
                        sess, workspace_id, tarefa.project_id, user_id, "time",
                        entry.id, "time.created",
                        {"task_id": task_id, "seconds": entry.duration_seconds},
                    )
                    sess.commit()
                    sess.refresh(entry)
                    resultado = entry.to_dict()
    return resultado, erro


def update_time_entry(entry_id: int, workspace_id: int, user_id, data):
    resultado = None
    erro = None
    if not user_id:
        erro = "Faça login com Google para registrar tempo."
    else:
        with Session(get_engine()) as sess:
            linha = _time_entry_owned(sess, entry_id, workspace_id, user_id)
            if not linha:
                erro = "Apontamento não encontrado."
            else:
                entry, tarefa = linha
                if entry.ended_at is None:
                    erro = "Pare o cronômetro antes de editar o apontamento."
                else:
                    if "description" in data:
                        entry.description = _texto(data.get("description", ""), 300)
                    if "date" in data or "duration_minutes" in data:
                        minutos = (
                            int(entry.duration_seconds or 0) / 60
                            if "duration_minutes" not in data
                            else data.get("duration_minutes")
                        )
                        lancamento = _dados_lancamento({
                            "date": data.get("date") or entry.started_at[:10],
                            "duration_minutes": minutos,
                            "description": entry.description,
                        })
                        if lancamento["erro"]:
                            erro = lancamento["erro"]
                        else:
                            entry.started_at = lancamento["started_at"]
                            entry.ended_at = lancamento["ended_at"]
                            entry.duration_seconds = lancamento["duration_seconds"]
                            entry.accumulated_seconds = lancamento["duration_seconds"]
                    if not erro:
                        _registrar_atividade(
                            sess, workspace_id, tarefa.project_id, user_id, "time",
                            entry.id, "time.updated",
                            {"task_id": tarefa.id, "seconds": entry.duration_seconds},
                        )
                        sess.commit()
                        sess.refresh(entry)
                        resultado = entry.to_dict()
    return resultado, erro


def delete_time_entry(entry_id: int, workspace_id: int, user_id) -> bool:
    removido = False
    if user_id:
        with Session(get_engine()) as sess:
            linha = _time_entry_owned(sess, entry_id, workspace_id, user_id)
            if linha:
                entry, tarefa = linha
                _registrar_atividade(
                    sess, workspace_id, tarefa.project_id, user_id, "time",
                    entry.id, "time.deleted",
                    {"task_id": tarefa.id, "seconds": entry.duration_seconds},
                )
                sess.delete(entry)
                sess.commit()
                removido = True
    return removido


def list_timesheet(workspace_id: int, user_id, start, end, target_user_id=None):
    hoje = datetime.now(timezone.utc).date()
    inicio = _data(start)
    fim = _data(end)
    if inicio is False or inicio is None:
        inicio = (hoje - timedelta(days=hoje.weekday())).isoformat()
    if fim is False or fim is None:
        fim = (date.fromisoformat(inicio) + timedelta(days=6)).isoformat()
    resultado = []
    with Session(get_engine()) as sess:
        consulta = (
            sess.query(TimeEntry, Task, Project, User)
            .join(Task, TimeEntry.task_id == Task.id)
            .join(Project, Task.project_id == Project.id)
            .join(User, TimeEntry.user_id == User.id)
            .filter(
                Project.workspace_id == workspace_id,
                TimeEntry.started_at >= inicio + "T00:00:00",
                TimeEntry.started_at <= fim + "T23:59:59",
            )
        )
        if target_user_id:
            consulta = consulta.filter(TimeEntry.user_id == target_user_id)
        linhas = (
            consulta.order_by(TimeEntry.started_at.desc(), TimeEntry.id.desc()).all()
        )
        for entry, tarefa, projeto, usuario in linhas:
            segundos = (
                _total_segundos_entry(entry)
                if entry.ended_at is None
                else int(entry.duration_seconds or 0)
            )
            resultado.append({
                "id": entry.id,
                "date": entry.started_at[:10],
                "user_id": entry.user_id,
                "user_name": usuario.google_name or usuario.google_email,
                "project_id": projeto.id,
                "project_title": projeto.name,
                "task_id": tarefa.id,
                "task_title": tarefa.title,
                "duration_seconds": segundos,
                "description": entry.description or "",
                "source": entry.source or "timer",
            })
    return resultado


def clear_notifications(workspace_id: int, user_id) -> int:
    total = 0
    if user_id:
        with Session(get_engine()) as sess:
            total = sess.query(Notification).filter_by(
                workspace_id=workspace_id, user_id=user_id
            ).delete(synchronize_session=False)
            sess.commit()
    return int(total or 0)


def stop_time_entry(task_id: int, workspace_id: int, user_id):
    resultado = None
    erro = None
    if not user_id:
        erro = "Faça login com Google para registrar tempo."
    else:
        with Session(get_engine()) as sess:
            tarefa = _tarefa_com_usuario(sess, task_id, workspace_id)
            entry = sess.query(TimeEntry).filter_by(
                task_id=task_id, user_id=user_id, ended_at=None
            ).first()
            if not tarefa:
                erro = "Tarefa não encontrada."
            elif not entry:
                erro = "Não há cronômetro ativo nesta tarefa."
            else:
                ended_at = _agora()
                entry.ended_at = ended_at
                entry.duration_seconds = _total_segundos_entry(entry, ended_at)
                entry.accumulated_seconds = entry.duration_seconds
                entry.status = "stopped"
                entry.resumed_at = None
                sess.commit()
                sess.refresh(entry)
                resultado = entry.to_dict()
    return resultado, erro
