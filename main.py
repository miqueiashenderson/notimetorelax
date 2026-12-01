import os, re, time, hashlib, hmac, secrets, urllib.parse, unicodedata, csv, io, logging, threading, asyncio
import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, Request, UploadFile, File, Form, Query
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

load_dotenv()

logger = logging.getLogger("notimetorelax")

from database import (
    init_db, create_workspace, get_workspace, get_members, get_member, slugify,
    validar_slug, set_workspace_password_hash,
    add_member, remove_member, delete_workspace, claim_workspace,
    check_password, hash_password, get_or_create_user, get_user,
    update_extra_busy, update_own_extra_busy, update_own_busy,
    get_teams, get_team, create_team, update_team, delete_team,
    get_team_members, get_workspace_team_members, add_team_member,
    remove_team_member, set_team_leader, is_team_leader, get_leading_team_ids,
    get_schedule_entries, get_schedule_entries_por_equipe, get_schedule_entry, add_schedule_entry,
    add_schedule_entries_bulk, add_schedule_entries_bulk_times,
    update_schedule_entry, delete_schedule_entry,
    delete_schedule_entries_bulk, SCHEDULE_STATUSES,
    carregar_snapshot_workspace,
    get_workspace_admin_user_ids, is_workspace_admin, add_workspace_admin,
    remove_workspace_admin,
)
from extractor import extrair_de_pdf_bytes, title_case, SLOTS
from app.core.date_format import formatar_data_br, formatar_data_hora_br
import projects_db
from projects_db import PRIORITIES

ALL_DAYS = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]

STATUS_LABELS = {
    "planejado": "Planejado",
    "em_andamento": "Em andamento",
    "concluido": "Concluído",
}

SESSION_TTL = 86400 * 30

DEBUG = os.environ.get("DEBUG", "").strip().lower() in {"1", "true", "yes"}

_cfg_secret = os.environ.get("SESSION_SECRET", "").strip()
if _cfg_secret:
    SESSION_SECRET = _cfg_secret
elif DEBUG:
    SESSION_SECRET = secrets.token_hex(32)
else:
    raise RuntimeError(
        "SESSION_SECRET não configurada. Defina a variável de ambiente "
        "SESSION_SECRET (ou rode com DEBUG=1 apenas em desenvolvimento)."
    )

GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
GOOGLE_REDIRECT_URI = os.environ.get("GOOGLE_REDIRECT_URI", "").strip()
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"

TRUST_PROXY = os.environ.get("TRUST_PROXY", "").strip().lower() in {"1", "true", "yes"}
PDF_PARSE_TIMEOUT = 12.0
MAX_METRICS_DAYS = 365

if not DEBUG:
    _faltando = [
        nome
        for nome, valor in (
            ("GOOGLE_CLIENT_ID", GOOGLE_CLIENT_ID),
            ("GOOGLE_CLIENT_SECRET", GOOGLE_CLIENT_SECRET),
        )
        if not valor
    ]
    if _faltando:
        raise RuntimeError(
            "Configuração de produção incompleta: defina "
            + ", ".join(_faltando)
            + ". Para desenvolvimento local, rode com DEBUG=1."
        )

_db_ready = False


def _ensure_db():
    global _db_ready
    if _db_ready:
        return
    # Garante que TODO o schema exista (tabelas novas e colunas/índices de
    # migração), não apenas a tabela "workspaces". init_db() é idempotente:
    # create_all() só cria tabelas ausentes e _migrate() só adiciona colunas e
    # índices faltantes. Verificar apenas "workspaces" pulava a criação de
    # tabelas novas (ex.: workspace_admins), quebrando a rota da escala em
    # bancos já existentes. Executa uma vez por processo.
    init_db()
    _db_ready = True


def _hmac_sig(payload: str) -> str:
    return hmac.new(SESSION_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()


# ── Rate limiting simples em memória (sem dependência externa) ──────────────
_RL: dict[str, list[float]] = {}
_RL_LOCK = threading.Lock()


def _rate_limit(key: str, limit: int, window: float) -> bool:
    """True se a requisição passa; False se estourou o limite de tentativas."""
    now = time.time()
    with _RL_LOCK:
        hits = _RL.setdefault(key, [])
        hits[:] = [t for t in hits if now - t < window]
        if len(hits) >= limit:
            return False
        hits.append(now)
        if len(_RL) > 10_000:
            for k in [k for k, v in list(_RL.items()) if not v or v[-1] < now - 600]:
                del _RL[k]
        return True


def _client_ip(request: Request) -> str:
    if TRUST_PROXY:
        xff = request.headers.get("x-forwarded-for")
        if xff:
            return xff.split(",")[0].strip()
    return request.client.host if request.client else "?"


def _is_same_origin(request: Request) -> bool:
    origin = request.headers.get("origin")
    if not origin:
        return True
    o = urllib.parse.urlparse(origin)
    b = urllib.parse.urlparse(str(request.base_url))
    return (o.scheme, o.netloc) == (b.scheme, b.netloc)


def _csv_safe(texto: str) -> str:
    """Neutraliza fórmulas de planilha (CSV injection)."""
    if not texto:
        return texto
    return "'" + texto if texto[0] in "=+-@\t\r" else texto


def _make_session_token(slug: str) -> str:
    payload = f"{slug}:{int(time.time()) + SESSION_TTL}"
    sig = _hmac_sig(payload)
    return f"{payload}.{sig}"


def _check_session(request: Request, slug: str) -> bool:
    cookie = request.cookies.get(f"ws_{slug}")
    if not cookie:
        return False
    try:
        payload, sig = cookie.rsplit(".", 1)
        expected = _hmac_sig(payload)
        if not hmac.compare_digest(sig, expected):
            return False
        data_slug, expiry = payload.rsplit(":", 1)
        return data_slug == slug and time.time() < float(expiry)
    except Exception:
        return False


def _require_auth(request: Request, ws) -> bool:
    return not ws.password_hash or _check_session(request, ws.slug)


def _make_user_session_token(user_id: int) -> str:
    payload = f"{user_id}:{int(time.time()) + SESSION_TTL}"
    sig = _hmac_sig(payload)
    return f"{payload}.{sig}"


def _get_current_user(request: Request):
    cookie = request.cookies.get("user_session")
    if not cookie:
        return None
    try:
        payload, sig = cookie.rsplit(".", 1)
        expected = _hmac_sig(payload)
        if not hmac.compare_digest(sig, expected):
            return None
        user_id, expiry = payload.rsplit(":", 1)
        if time.time() >= float(expiry):
            return None
        return get_user(int(user_id))
    except Exception:
        return None


def _require_google(request: Request) -> bool:
    if not GOOGLE_CLIENT_ID:
        return DEBUG
    return _current_user_id(request) is not None


def _current_user_id(request: Request):
    """Valida o cookie de sessão sem consultar o banco (identidade assinada por HMAC)."""
    cookie = request.cookies.get("user_session")
    if not cookie:
        return None
    try:
        payload, sig = cookie.rsplit(".", 1)
        expected = _hmac_sig(payload)
        if not hmac.compare_digest(sig, expected):
            return None
        user_id, expiry = payload.rsplit(":", 1)
        if time.time() >= float(expiry):
            return None
        return int(user_id)
    except Exception:
        return None


def _google_redirect_uri(request: Request) -> str:
    if GOOGLE_REDIRECT_URI:
        return GOOGLE_REDIRECT_URI
    base = str(request.base_url).rstrip("/")
    return f"{base}/auth/google/callback"


def _redirect_url(path: str, erro: str = "") -> str:
    if not erro:
        return path
    sep = "&" if "?" in path else "?"
    return f"{path}{sep}erro={erro}"


# ── Equipes e escala: helpers de serialização e permissão ────────────────────

_VALID_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def _teams_payload(ws, snapshot=None) -> list:
    """Equipes do workspace com seus integrantes (e marcação de líder)."""
    if snapshot is None:
        members_dict, team_members_list, teams_list, _ = carregar_snapshot_workspace(ws.id)
    else:
        members_dict, team_members_list, teams_list, _ = snapshot
    by_team: dict[int, list] = {}
    for tm in team_members_list:
        if tm.member_id in members_dict:
            by_team.setdefault(tm.team_id, []).append(tm)
    out = []
    for t in teams_list:
        tms = []
        for tm in by_team.get(t.id, []):
            m = members_dict[tm.member_id]
            tms.append({
                "member_id": m.id,
                "name": m.name,
                "color": m.color,
                "user_id": m.user_id,
                "is_leader": bool(tm.is_leader),
            })
        tms.sort(key=lambda x: (not x["is_leader"], x["name"].lower()))
        d = t.to_dict()
        d["members"] = tms
        out.append(d)
    return out


def _schedule_payload(ws, snapshot=None, busy=None) -> list:
    """Entradas da escala com os conflitos (integrantes ocupados) de cada uma."""
    if snapshot is None:
        members_dict, team_members_list, _, schedule_entries_list = carregar_snapshot_workspace(ws.id)
    else:
        members_dict, team_members_list, _, schedule_entries_list = snapshot
    if busy is None:
        busy = _busy_por_membro(members_dict)
    team_members: dict[int, list] = {}
    for tm in team_members_list:
        team_members.setdefault(tm.team_id, []).append(tm.member_id)
    out = []
    for e in schedule_entries_list:
        conflitos = []
        for mid in team_members.get(e.team_id, []):
            m = members_dict.get(mid)
            if m and (e.day, e.slot) in busy.get(mid, set()):
                conflitos.append({"id": m.id, "name": m.name})
        d = e.to_dict()
        d["conflicts"] = conflitos
        out.append(d)
    return out


def _is_admin(ws, user_id) -> bool:
    """True se o usuário é criador do workspace ou um co-dono."""
    if not user_id:
        return False
    if ws.owner_id == user_id:
        return True
    return is_workspace_admin(ws.id, user_id)


def _admins_payload(ws) -> dict:
    """Criador + co-donos, com os dados do integrante correspondente (para a UI)."""
    members = get_members(ws.id)
    by_user: dict[int, object] = {}
    for m in members:
        if m.user_id and m.user_id not in by_user:
            by_user[m.user_id] = m

    def _entrada(uid):
        m = by_user.get(uid)
        if m:
            return {
                "user_id": uid,
                "member_id": m.id,
                "name": m.name,
                "color": m.color,
            }
        u = get_user(uid)
        nome = (u.google_name or u.google_email) if u else f"Usuário {uid}"
        return {
            "user_id": uid,
            "member_id": None,
            "name": nome,
            "color": None,
        }

    co = [_entrada(uid) for uid in get_workspace_admin_user_ids(ws.id)]
    return {
        "owner_id": ws.owner_id,
        "owner": _entrada(ws.owner_id) if ws.owner_id else None,
        "admins": co,
    }


def _can_manage_team(ws, team, user_id) -> bool:
    if not user_id or team is None or team.workspace_id != ws.id:
        return False
    if _is_admin(ws, user_id):
        return True
    return is_team_leader(team.id, user_id, ws.id)


def _coerce_int(value):
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _can_delete_member(ws, member, user_id) -> bool:
    """Admin pode remover qualquer integrante; usuário comum só o próprio vínculo."""
    pode = False
    if member is not None and member.workspace_id == ws.id:
        if _is_admin(ws, user_id):
            pode = True
        elif user_id is not None and member.user_id == user_id:
            pode = True
        elif DEBUG and not GOOGLE_CLIENT_ID and user_id is None:
            pode = True
    return pode


def _load_authed_ws(request: Request, slug: str):
    """Retorna (workspace, None) quando autenticado, ou (None, JSONResponse) de erro."""
    ws = get_workspace(slug)
    if not ws:
        return None, JSONResponse({"erro": "Workspace não encontrado."}, status_code=404)
    if not _require_google(request):
        return None, JSONResponse({"erro": "Faça login com Google."}, status_code=401)
    if not _require_auth(request, ws):
        return None, JSONResponse({"erro": "Acesso negado."}, status_code=403)
    return ws, None


def _busy_por_membro(members_dict) -> dict:
    """Calcula o conjunto de horários ocupados (busy) de cada membro uma única vez.
    Retorna {member_id: set((dia, slot))}."""
    return {
        mid: {(b[0], b[1]) for b in m.get_all_busy()}
        for mid, m in members_dict.items()
    }


def _conflitos_para_equipes(ws, team_ids, cells, busy=None, members=None) -> dict:
    """Conflitos de várias equipes em várias células, em uma só leitura.

    Retorna {(team_id, dia, slot): [{"id", "name"}, ...]}. Apenas integrantes
    das equipes informadas são avaliados.
    """
    resultado: dict = {}
    cells = list(cells)
    team_ids = list(team_ids)
    if cells and team_ids:
        if members is None:
            members = {m.id: m for m in get_members(ws.id)}
        if busy is None:
            busy = _busy_por_membro(members)
        for team_id in team_ids:
            integrantes = get_team_members(team_id)
            for (dia, slot) in cells:
                conflitos = []
                for tm in integrantes:
                    membro = members.get(tm.member_id)
                    if membro and (dia, slot) in busy.get(tm.member_id, set()):
                        conflitos.append({"id": membro.id, "name": membro.name})
                resultado[(team_id, dia, slot)] = conflitos
    return resultado


def _conflicts_for_cells(ws, team_id: int, cells, busy=None) -> dict:
    """Conflitos de VÁRIAS células de uma equipe em uma só passada ao banco.

    Busca apenas os integrantes da equipe (filtro por team_id) e avalia todas as
    células em memória. Retorna {(dia, slot): [{"id", "name"}, ...]}.
    """
    cells = list(cells)
    conflitos_por_equipe = _conflitos_para_equipes(ws, [team_id], cells, busy=busy)
    out: dict = {}
    for (d, s) in cells:
        out[(d, s)] = conflitos_por_equipe.get((team_id, d, s), [])
    return out


def _conflicts_for(ws, team_id: int, day: int, slot: int) -> list:
    """Integrantes da equipe ocupados (aula/outro) no dia/slot informado."""
    return _conflicts_for_cells(ws, team_id, [(day, slot)]).get((day, slot), [])


def _schedule_duplicado(ws, team_id: int, day: int, slot: int, ignore_entry_id=None) -> bool:
    """True se a equipe já tem outra entrada no mesmo dia/slot."""
    duplicado = False
    for entrada in get_schedule_entries_por_equipe(ws.id, team_id):
        if entrada.day == day and entrada.slot == slot and entrada.id != ignore_entry_id:
            duplicado = True
    return duplicado


def _normalizar_slots(raw) -> list | None:
    """Valida uma lista de pares [dia, slot] (0..6 / 0..13), descartando
    entradas inválidas. Retorna None se o valor não for uma lista."""
    if not isinstance(raw, list):
        return None
    return [
        [item[0], item[1]]
        for item in raw
        if isinstance(item, list) and len(item) == 2
        and isinstance(item[0], int) and isinstance(item[1], int)
        and not isinstance(item[0], bool) and not isinstance(item[1], bool)
        and 0 <= item[0] <= 6 and 0 <= item[1] <= 13
    ]


app = FastAPI(title="NoTimeToRelax")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
templates = Jinja2Templates(directory=os.path.join(BASE_DIR, "templates"))
templates.env.filters["data"] = formatar_data_br
templates.env.filters["data_hora"] = formatar_data_hora_br
templates.env.auto_reload = DEBUG
if DEBUG:
    templates.env.cache_size = 0
STATIC_DIR = os.path.join(BASE_DIR, "static")
if os.path.isdir(STATIC_DIR):
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


_ERRO_GENERICO_PAGE = (
    "<!doctype html><html lang='pt-BR'><meta charset='utf-8'>"
    "<title>NoTimeToRelax</title>"
    "<body style='font-family:sans-serif;max-width:640px;margin:60px auto;padding:0 20px'>"
    "<h2>Erro interno</h2>"
    "<p>Algo deu errado. Tente novamente em instantes.</p>"
    "</body></html>"
)


import contextvars

_query_count_var = contextvars.ContextVar("query_count", default=None)
_perf_log_installed = False


def _habilitar_perf_log():
    global _perf_log_installed
    if _perf_log_installed:
        return
    try:
        from sqlalchemy import event
        from database import get_engine
        eng = get_engine()

        @event.listens_for(eng, "before_cursor_execute")
        def _contar(conn, cursor, statement, params, context, executemany):
            cnt = _query_count_var.get()
            if cnt is not None:
                cnt[0] += 1

        _perf_log_installed = True
    except Exception as e:
        logger.warning(f"Não foi possível instalar contador de queries: {e}")


@app.middleware("http")
async def perf_logging_middleware(request: Request, call_next):
    if os.environ.get("PERF_LOG", "").strip().lower() not in {"1", "true", "yes"}:
        return await call_next(request)
    _habilitar_perf_log()
    counter = [0]
    token = _query_count_var.set(counter)
    t0 = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        dur_ms = (time.perf_counter() - t0) * 1000
        queries = counter[0]
        _query_count_var.reset(token)
        logger.info(
            f"[PERF] {request.method} {request.url.path} -> {status_code} ({dur_ms:.1f}ms, {queries} queries)"
        )


@app.middleware("http")
async def ensure_db(request: Request, call_next):
    try:
        _ensure_db()
    except Exception:
        logger.exception("Falha ao inicializar o banco de dados")
        if request.url.path.startswith("/api"):
            return JSONResponse({"erro": "Banco de dados indisponível."}, status_code=500)
        return HTMLResponse(_ERRO_GENERICO_PAGE, status_code=500)
    if (
        request.method in ("POST", "PATCH", "DELETE", "PUT")
        and request.url.path.startswith("/api")
        and not _is_same_origin(request)
    ):
        return JSONResponse({"erro": "Acesso negado."}, status_code=403)
    try:
        response = await call_next(request)
    except Exception:
        logger.exception("Erro interno na aplicação")
        if request.url.path.startswith("/api"):
            return JSONResponse({"erro": "Erro interno."}, status_code=500)
        return HTMLResponse(_ERRO_GENERICO_PAGE, status_code=500)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; script-src 'self'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com data:; "
        "img-src 'self' data: https:; connect-src 'self'",
    )
    if not DEBUG:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response


@app.get("/", response_class=HTMLResponse)
async def landing(request: Request, erro: str = ""):
    user = _get_current_user(request)
    return templates.TemplateResponse(
        request=request,
        name="landing.html",
        context={
            "user": user.to_dict() if user else None,
            "google_login": bool(GOOGLE_CLIENT_ID),
            "erro": erro,
        },
    )


# ─── Frontend ────────────────────────────────────────────────────────────────


# (home route defined below)


# ─── Google OAuth ────────────────────────────────────────────────────────────


@app.get("/auth/google/login")
def google_login(request: Request, next: str = Query("/")):
    if not GOOGLE_CLIENT_ID:
        return RedirectResponse(url="/", status_code=302)
    next_path = next if next.startswith("/") and not next.startswith("//") else "/"
    state = secrets.token_urlsafe(16)
    params = {
        "client_id": GOOGLE_CLIENT_ID,
        "redirect_uri": _google_redirect_uri(request),
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "prompt": "select_account",
    }
    url = GOOGLE_AUTH_URL + "?" + urllib.parse.urlencode(params)
    resp = RedirectResponse(url=url, status_code=302)
    resp.set_cookie(key="oauth_state", value=state, httponly=True, max_age=600, path="/", samesite="lax", secure=not DEBUG)
    resp.set_cookie(key="oauth_next", value=next_path, httponly=True, max_age=600, path="/", samesite="lax", secure=not DEBUG)
    return resp


@app.get("/auth/google/callback")
def google_callback(request: Request):
    if request.query_params.get("error"):
        return RedirectResponse(url=_redirect_url("/", "login_cancelado"), status_code=302)

    code = request.query_params.get("code", "")
    state = request.query_params.get("state", "")
    if not code or not state or not hmac.compare_digest(state, request.cookies.get("oauth_state", "")):
        return RedirectResponse(url=_redirect_url("/", "falha_na_autenticacao"), status_code=302)

    try:
        token_resp = httpx.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": GOOGLE_CLIENT_ID,
                "client_secret": GOOGLE_CLIENT_SECRET,
                "redirect_uri": _google_redirect_uri(request),
                "grant_type": "authorization_code",
            },
            timeout=20,
        )
        token_resp.raise_for_status()
        token = token_resp.json()
    except Exception:
        return RedirectResponse(url=_redirect_url("/", "falha_na_autenticacao"), status_code=302)

    access_token = token.get("access_token")
    if not access_token:
        return RedirectResponse(url=_redirect_url("/", "falha_na_autenticacao"), status_code=302)

    try:
        userinfo_resp = httpx.get(
            GOOGLE_USERINFO_URL,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=20,
        )
        userinfo_resp.raise_for_status()
        info = userinfo_resp.json()
    except Exception:
        return RedirectResponse(url=_redirect_url("/", "falha_na_autenticacao"), status_code=302)

    sub = info.get("sub")
    if not sub:
        return RedirectResponse(url=_redirect_url("/", "perfil_invalido"), status_code=302)

    user = get_or_create_user(
        sub, info.get("email", ""), info.get("name", ""), info.get("picture", "")
    )

    next_path = request.cookies.get("oauth_next") or "/"
    if not next_path.startswith("/") or next_path.startswith("//"):
        next_path = "/"

    resp = RedirectResponse(url=next_path, status_code=302)
    resp.set_cookie(
        key="user_session", value=_make_user_session_token(user.id),
        httponly=True, max_age=SESSION_TTL, path="/", samesite="lax", secure=not DEBUG,
    )
    resp.delete_cookie(key="oauth_state", path="/")
    resp.delete_cookie(key="oauth_next", path="/")
    return resp


@app.get("/auth/logout")
def auth_logout():
    resp = RedirectResponse(url="/", status_code=302)
    resp.delete_cookie(key="user_session", path="/")
    return resp


@app.get("/workspace/{slug}", response_class=HTMLResponse)
async def dashboard(request: Request, slug: str):
    ws = get_workspace(slug)
    if not ws:
        return templates.TemplateResponse(
            request=request, name="landing.html", context={"erro": "Workspace não encontrado."}
        )
    if not _require_google(request):
        return RedirectResponse(url=f"/auth/google/login?next={urllib.parse.quote(f'/workspace/{slug}')}", status_code=302)
    if not _require_auth(request, ws):
        return RedirectResponse(url=f"/workspace/{slug}/login", status_code=302)
    members = get_members(ws.id)
    user = _get_current_user(request)
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={
            "workspace": ws.to_dict(),
            "members": [m.to_dict() for m in members],
            "user": user.to_dict() if user else None,
            "slots": SLOTS,
            "active": "disponibilidade",
        },
    )


@app.get("/workspace/{slug}/login", response_class=HTMLResponse)
async def workspace_login(request: Request, slug: str):
    ws = get_workspace(slug)
    if not ws:
        return templates.TemplateResponse(
            request=request, name="landing.html", context={"erro": "Workspace não encontrado."}
        )
    if not _require_google(request):
        return RedirectResponse(url=f"/auth/google/login?next={urllib.parse.quote(f'/workspace/{slug}/login')}", status_code=302)
    if not ws.password_hash:
        return RedirectResponse(url=f"/workspace/{slug}", status_code=302)
    return templates.TemplateResponse(
        request=request,
        name="workspace-login.html",
        context={"workspace": ws.to_dict()},
    )


@app.get("/workspace/{slug}/home", response_class=HTMLResponse)
async def home_page(request: Request, slug: str):
    ws = get_workspace(slug)
    if not ws:
        return templates.TemplateResponse(
            request=request, name="landing.html", context={"erro": "Workspace não encontrado."}
        )
    if not _require_google(request):
        return RedirectResponse(url=f"/auth/google/login?next={urllib.parse.quote(f'/workspace/{slug}/home')}", status_code=302)
    if not _require_auth(request, ws):
        return RedirectResponse(url=f"/workspace/{slug}/login", status_code=302)
    members = get_members(ws.id)
    user = _get_current_user(request)
    linked = user is not None and any(m.user_id == user.id for m in members)
    first_name = ""
    if user is not None and user.google_name:
        partes = user.google_name.strip().split()
        if partes:
            first_name = partes[0]
    dashboard_metrics = projects_db.get_workspace_dashboard_metrics(ws.id)
    return templates.TemplateResponse(
        request=request,
        name="home.html",
        context={
            "workspace": ws.to_dict(),
            "user": user.to_dict() if user else None,
            "members": [m.to_dict() for m in members],
            "member_count": len(members),
            "linked": linked,
            "first_name": first_name,
            "metrics": dashboard_metrics,
            "active": "home",
        },
    )
@app.get("/workspace/{slug}/upload", response_class=HTMLResponse)
async def upload_page(request: Request, slug: str):
    ws = get_workspace(slug)
    if not ws:
        return templates.TemplateResponse(
            request=request, name="landing.html", context={"erro": "Workspace não encontrado."}
        )
    if not _require_google(request):
        return RedirectResponse(url=f"/auth/google/login?next={urllib.parse.quote(f'/workspace/{slug}/upload')}", status_code=302)
    if not _require_auth(request, ws):
        return RedirectResponse(url=f"/workspace/{slug}/login", status_code=302)
    user = _get_current_user(request)
    return templates.TemplateResponse(
        request=request, name="upload.html", context={
            "workspace": ws.to_dict(),
            "user": user.to_dict() if user else None,
            "user_name": user.google_name if user else "",
            "active": "upload",
        }
    )


@app.get("/workspace/{slug}/escala", response_class=HTMLResponse)
async def escala_page(request: Request, slug: str):
    ws = get_workspace(slug)
    if not ws:
        return templates.TemplateResponse(
            request=request, name="landing.html", context={"erro": "Workspace não encontrado."}
        )
    if not _require_google(request):
        return RedirectResponse(
            url=f"/auth/google/login?next={urllib.parse.quote(f'/workspace/{slug}/escala')}",
            status_code=302,
        )
    if not _require_auth(request, ws):
        return RedirectResponse(url=f"/workspace/{slug}/login", status_code=302)
    user = _get_current_user(request)
    uid = user.id if user else None
    snapshot = carregar_snapshot_workspace(ws.id)
    members_dict = snapshot[0]
    response = templates.TemplateResponse(
        request=request,
        name="escala.html",
        context={
            "workspace": ws.to_dict(),
            "members": [m.to_dict() for m in members_dict.values()],
            "teams": _teams_payload(ws, snapshot),
            "schedule": _schedule_payload(ws, snapshot),
            "status_labels": STATUS_LABELS,
            "user": user.to_dict() if user else None,
            "is_owner": bool(uid and ws.owner_id == uid),
            "is_admin": bool(uid and _is_admin(ws, uid)),
            "admins": _admins_payload(ws),
            "leading_team_ids": sorted(get_leading_team_ids(ws.id, uid)) if uid else [],
            "slots": SLOTS,
            "active": "escala",
        },
    )
    # Evita que o navegador sirva uma versão antiga da página (JS/CSS) após
    # atualizações; a escala depende de JS e o cache causava botões "mortos".
    response.headers["Cache-Control"] = "no-store, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    return response


# ─── API ─────────────────────────────────────────────────────────────────────


@app.post("/api/workspace")
async def api_create_workspace(
    request: Request,
    name: str = Form(""),
    password: str = Form(""),
    slug: str = Form(""),
):
    if not _require_google(request):
        return JSONResponse({"erro": "Faça login com Google."}, status_code=401)
    if not name or not name.strip():
        return JSONResponse({"erro": "Nome é obrigatório."}, status_code=400)
    nome = name.strip()
    if len(nome) > 80:
        return JSONResponse({"erro": "O nome deve ter no máximo 80 caracteres."}, status_code=400)
    slug_desejado = slugify(slug if slug.strip() else nome)
    erro_slug = validar_slug(slug_desejado)
    if erro_slug:
        return JSONResponse({"erro": erro_slug}, status_code=400)
    user_id = _current_user_id(request)
    if not _rate_limit(f"create:{user_id or _client_ip(request)}", limit=5, window=3600):
        return JSONResponse(
            {"erro": "Muitos workspaces criados. Tente novamente mais tarde."},
            status_code=429,
        )
    pw = password.strip() if password else ""
    if pw and len(pw) < 8:
        return JSONResponse({"erro": "A senha deve ter ao menos 8 caracteres."}, status_code=400)
    ws = create_workspace(
        nome, pw if pw else None, owner_id=user_id, slug=slug_desejado,
    )
    if not ws:
        return JSONResponse(
            {"erro": "Este link já está em uso. Escolha outro."}, status_code=409,
        )
    resp = JSONResponse(ws.to_dict())
    if pw:
        token = _make_session_token(ws.slug)
        resp.set_cookie(
            key=f"ws_{ws.slug}", value=token,
            httponly=True, max_age=SESSION_TTL, path="/", samesite="lax", secure=not DEBUG,
        )
    return resp


@app.get("/api/workspace/{slug}/exists")
async def api_workspace_exists(slug: str, request: Request):
    if not _rate_limit(f"exists:{_client_ip(request)}", limit=60, window=60):
        return JSONResponse({"erro": "Muitas requisições."}, status_code=429)
    ws = get_workspace(slug)
    if not ws:
        return JSONResponse({"exists": False})
    return JSONResponse({"exists": True})


@app.get("/api/workspace/{slug}/members")
async def api_get_members(request: Request, slug: str):
    ws = get_workspace(slug)
    if not ws:
        return JSONResponse({"erro": "Workspace não encontrado."}, status_code=404)
    if not _require_google(request):
        return JSONResponse({"erro": "Faça login com Google."}, status_code=401)
    if not _require_auth(request, ws):
        return JSONResponse({"erro": "Acesso negado."}, status_code=403)
    members = get_members(ws.id)
    return JSONResponse([m.to_dict() for m in members])


@app.get("/api/workspace/{slug}/export.csv")
async def api_export_csv(request: Request, slug: str):
    ws = get_workspace(slug)
    if not ws:
        return JSONResponse({"erro": "Workspace não encontrado."}, status_code=404)
    if not _require_google(request):
        return JSONResponse({"erro": "Faça login com Google."}, status_code=401)
    if not _require_auth(request, ws):
        return JSONResponse({"erro": "Acesso negado."}, status_code=403)

    membros = [m.to_dict() for m in get_members(ws.id)]
    tem_fim_de_semana = any(
        any(b[0] in (5, 6) for b in (mb["busy"] + mb["extra_busy"]))
        for mb in membros
    )
    dias = ALL_DAYS if tem_fim_de_semana else ALL_DAYS[:5]

    def _livre(mb: dict, d: int, s: int) -> bool:
        return not any(b[0] == d and b[1] == s for b in (mb["busy"] + mb["extra_busy"]))

    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\n")
    writer.writerow(["Horário"] + dias)
    for s, slot in enumerate(SLOTS):
        linha = [slot]
        for d in range(len(dias)):
            livres = [_csv_safe(mb["name"]) for mb in membros if _livre(mb, d, s)]
            linha.append(f"{len(livres)} livres: " + ", ".join(livres) if livres else "0 livres")
        writer.writerow(linha)

    conteudo = "\ufeff" + out.getvalue()
    return Response(
        content=conteudo,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="disponibilidade-{slug}.csv"'
        },
    )


@app.post("/api/workspace/{slug}/upload")
async def api_upload(
    request: Request,
    slug: str,
    file: UploadFile = File(...),
    force: bool = Query(False),
    preview: bool = Query(False),
):
    ws = get_workspace(slug)
    if not ws:
        return JSONResponse({"erro": "Workspace não encontrado."}, status_code=404)
    if not _require_google(request):
        return JSONResponse({"erro": "Faça login com Google."}, status_code=401)
    if not _require_auth(request, ws):
        return JSONResponse({"erro": "Acesso negado."}, status_code=403)

    if not file.filename or not file.filename.lower().endswith(".pdf"):
        return JSONResponse({"erro": "Apenas arquivos PDF são aceitos."}, status_code=400)

    if file.size and file.size > 10 * 1024 * 1024:
        return JSONResponse({"erro": "Arquivo muito grande. Máximo 10 MB."}, status_code=400)

    try:
        content = await file.read()
        if len(content) > 10 * 1024 * 1024:
            return JSONResponse({"erro": "Arquivo muito grande. Máximo 10 MB."}, status_code=400)

        dados = await asyncio.wait_for(
            asyncio.to_thread(extrair_de_pdf_bytes, content),
            timeout=PDF_PARSE_TIMEOUT,
        )

        if dados is None:
            return JSONResponse(
                {"erro": "Não foi possível extrair dados deste PDF. Pode ser um documento escaneado (sem texto) ou inválido."},
                status_code=400,
            )

        if preview:
            return JSONResponse(dados)

        user = _get_current_user(request)
        member, erro = add_member(ws.id, dados["nome"], dados["curso"], dados["busy"], force=force, user_id=(user.id if user else None))

        if erro:
            return JSONResponse(
                {"erro": erro, "preview": dados, "nome_existente": True}, status_code=409
            )

        return JSONResponse(member.to_dict())

    except asyncio.TimeoutError:
        logger.warning("Timeout ao extrair PDF")
        return JSONResponse(
            {"erro": "O PDF demorou demais para ser processado. Tente um arquivo menor."},
            status_code=408,
        )
    except Exception:
        logger.exception("Falha no upload do PDF")
        return JSONResponse({"erro": "Erro interno ao processar o arquivo."}, status_code=500)


@app.post("/api/workspace/{slug}/auth")
async def api_auth(slug: str, request: Request):
    ws = get_workspace(slug)
    if not ws:
        return JSONResponse({"erro": "Workspace não encontrado."}, status_code=404)
    if not _require_google(request):
        return JSONResponse({"erro": "Faça login com Google."}, status_code=401)
    if not ws.password_hash:
        return JSONResponse({"erro": "Workspace não possui senha."}, status_code=400)
    if not _rate_limit(f"auth:{slug}:{_client_ip(request)}", limit=10, window=60):
        return JSONResponse({"erro": "Muitas tentativas. Tente novamente em instantes."}, status_code=429)
    body = await request.json()
    password = body.get("password", "")
    if not check_password(password, ws.password_hash):
        return JSONResponse({"erro": "Senha incorreta."}, status_code=401)
    token = _make_session_token(ws.slug)
    resp = JSONResponse({"ok": True})
    resp.set_cookie(
        key=f"ws_{ws.slug}", value=token,
        httponly=True, max_age=SESSION_TTL, path="/", samesite="lax", secure=not DEBUG,
    )
    return resp


@app.post("/api/workspace/{slug}/members")
async def api_add_member(slug: str, request: Request):
    ws = get_workspace(slug)
    if not ws:
        return JSONResponse({"erro": "Workspace não encontrado."}, status_code=404)
    if not _require_google(request):
        return JSONResponse({"erro": "Faça login com Google."}, status_code=401)
    if not _require_auth(request, ws):
        return JSONResponse({"erro": "Acesso negado."}, status_code=403)
    body = await request.json()
    nome_raw = body.get("nome", "")
    curso = body.get("curso", "")
    busy = body.get("busy", [])
    force = body.get("force", False)
    if not isinstance(nome_raw, str) or not nome_raw.strip():
        return JSONResponse({"erro": "Nome é obrigatório."}, status_code=400)
    if not isinstance(curso, str):
        curso = ""
    if not isinstance(busy, list):
        return JSONResponse({"erro": "busy deve ser uma lista de horários."}, status_code=400)
    for item in busy:
        if (
            not isinstance(item, list) or len(item) != 2
            or not all(isinstance(x, int) and not isinstance(x, bool) for x in item)
            or not (0 <= item[0] <= 6 and 0 <= item[1] <= 13)
        ):
            return JSONResponse({"erro": "busy contém horários inválidos."}, status_code=400)
    nome_norm = title_case(unicodedata.normalize("NFC", nome_raw.lower().strip()))
    user = _get_current_user(request)
    member, erro = add_member(ws.id, nome_norm, curso, busy, force=force, user_id=(user.id if user else None))
    if erro:
        return JSONResponse({"erro": erro, "nome_existente": True}, status_code=409)
    return JSONResponse(member.to_dict())


@app.patch("/api/workspace/{slug}/members/{member_id}/extra-busy")
async def api_update_extra_busy(slug: str, member_id: int, request: Request):
    ws = get_workspace(slug)
    if not ws:
        return JSONResponse({"erro": "Workspace não encontrado."}, status_code=404)
    if not _require_google(request):
        return JSONResponse({"erro": "Faça login com Google."}, status_code=401)
    if not _require_auth(request, ws):
        return JSONResponse({"erro": "Acesso negado."}, status_code=403)
    body = await request.json()
    extra_busy = body.get("extra_busy")
    normalizados = _normalizar_slots(extra_busy)
    if normalizados is None:
        return JSONResponse({"erro": "extra_busy deve ser uma lista."}, status_code=400)
    user_id = _current_user_id(request)
    if not user_id:
        return JSONResponse({"erro": "Faça login com Google."}, status_code=401)
    res = update_own_extra_busy(member_id, normalizados, workspace_id=ws.id, owner_user_id=user_id)
    if res is None:
        return JSONResponse({"erro": "Membro não encontrado."}, status_code=404)
    if res is False:
        return JSONResponse({"erro": "Você não pode editar os horários deste membro."}, status_code=403)
    return JSONResponse(res)


@app.patch("/api/workspace/{slug}/members/{member_id}/busy")
async def api_update_busy(slug: str, member_id: int, request: Request):
    """Edita os horários do próprio membro: aulas apagadas (removed_busy) e
    compromissos extras (extra_busy). Ambos os campos são opcionais; quando
    omitidos, o valor atual é mantido."""
    ws = get_workspace(slug)
    if not ws:
        return JSONResponse({"erro": "Workspace não encontrado."}, status_code=404)
    if not _require_google(request):
        return JSONResponse({"erro": "Faça login com Google."}, status_code=401)
    if not _require_auth(request, ws):
        return JSONResponse({"erro": "Acesso negado."}, status_code=403)
    body = await request.json()
    if "extra_busy" not in body and "removed_busy" not in body:
        return JSONResponse(
            {"erro": "Informe extra_busy e/ou removed_busy."}, status_code=400
        )
    extra_busy = removed_busy = None
    if "extra_busy" in body:
        extra_busy = _normalizar_slots(body.get("extra_busy"))
        if extra_busy is None:
            return JSONResponse({"erro": "extra_busy deve ser uma lista."}, status_code=400)
    if "removed_busy" in body:
        removed_busy = _normalizar_slots(body.get("removed_busy"))
        if removed_busy is None:
            return JSONResponse({"erro": "removed_busy deve ser uma lista."}, status_code=400)
    user_id = _current_user_id(request)
    if not user_id:
        return JSONResponse({"erro": "Faça login com Google."}, status_code=401)
    res = update_own_busy(
        member_id,
        removed_busy,
        extra_busy,
        workspace_id=ws.id,
        owner_user_id=user_id,
    )
    if res is None:
        return JSONResponse({"erro": "Membro não encontrado."}, status_code=404)
    if res is False:
        return JSONResponse({"erro": "Você não pode editar os horários deste membro."}, status_code=403)
    return JSONResponse(res)


@app.delete("/api/workspace/{slug}/members/{member_id}")
async def api_remove_member(request: Request, slug: str, member_id: int):
    ws = get_workspace(slug)
    if not ws:
        return JSONResponse({"erro": "Workspace não encontrado."}, status_code=404)
    if not _require_google(request):
        return JSONResponse({"erro": "Faça login com Google."}, status_code=401)
    if not _require_auth(request, ws):
        return JSONResponse({"erro": "Acesso negado."}, status_code=403)
    user_id = _current_user_id(request)
    member = get_member(member_id)
    if member is None or member.workspace_id != ws.id:
        return JSONResponse({"erro": "Membro não encontrado."}, status_code=404)
    if not _can_delete_member(ws, member, user_id):
        return JSONResponse({"erro": "Acesso negado."}, status_code=403)
    ok = remove_member(member_id, ws.id)
    if not ok:
        return JSONResponse({"erro": "Membro não encontrado."}, status_code=404)
    return JSONResponse({"ok": True})


# ─── API: Equipes e escala de trabalho ───────────────────────────────────────


@app.get("/api/workspace/{slug}/teams")
async def api_get_teams(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    return JSONResponse(_teams_payload(ws))


# ─── API: co-donos (administradores do workspace) ────────────────────────────
# Só o criador nomeia/remove co-donos. Co-donos têm os mesmos poderes do
# criador, exceto apagar o workspace e administrar a própria lista de co-donos.


@app.get("/api/workspace/{slug}/admins")
async def api_get_admins(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    return JSONResponse(_admins_payload(ws))


@app.post("/api/workspace/{slug}/admins")
async def api_add_admin(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    if ws.owner_id is None or ws.owner_id != user_id:
        return JSONResponse(
            {"erro": "Apenas o criador do workspace pode nomear co-donos."},
            status_code=403,
        )
    body = await request.json()
    member_id = _coerce_int(body.get("member_id"))
    member = get_member(member_id) if member_id is not None else None
    if not member or member.workspace_id != ws.id:
        return JSONResponse({"erro": "Membro não encontrado."}, status_code=404)
    if not member.user_id:
        return JSONResponse(
            {"erro": "Esse integrante ainda não tem uma conta vinculada."},
            status_code=400,
        )
    if ws.owner_id == member.user_id:
        return JSONResponse(
            {"erro": "O criador já administra o workspace."}, status_code=400
        )
    add_workspace_admin(ws.id, member.user_id)
    return JSONResponse(_admins_payload(ws))


@app.delete("/api/workspace/{slug}/admins/{member_id}")
async def api_remove_admin(request: Request, slug: str, member_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    if ws.owner_id is None or ws.owner_id != user_id:
        return JSONResponse(
            {"erro": "Apenas o criador do workspace pode remover co-donos."},
            status_code=403,
        )
    member = get_member(member_id)
    if not member or member.workspace_id != ws.id:
        return JSONResponse({"erro": "Membro não encontrado."}, status_code=404)
    if member.user_id:
        remove_workspace_admin(ws.id, member.user_id)
    return JSONResponse(_admins_payload(ws))


@app.post("/api/workspace/{slug}/teams")
async def api_create_team(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    if not _is_admin(ws, user_id):
        return JSONResponse(
            {"erro": "Apenas administradores podem criar equipes."}, status_code=403
        )
    body = await request.json()
    name = body.get("name", "")
    if not isinstance(name, str) or not name.strip():
        return JSONResponse({"erro": "Nome da equipe é obrigatório."}, status_code=400)
    color = body.get("color")
    if not (isinstance(color, str) and _VALID_COLOR.match(color)):
        color = None
    team = create_team(ws.id, name.strip(), color)
    payload = next((t for t in _teams_payload(ws) if t["id"] == team.id), team.to_dict())
    return JSONResponse(payload)


@app.patch("/api/workspace/{slug}/teams/{team_id}")
async def api_update_team(request: Request, slug: str, team_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    if not _is_admin(ws, user_id):
        return JSONResponse(
            {"erro": "Apenas administradores podem editar equipes."}, status_code=403
        )
    team = get_team(team_id)
    if not team or team.workspace_id != ws.id:
        return JSONResponse({"erro": "Equipe não encontrada."}, status_code=404)
    body = await request.json()
    name = body.get("name")
    if name is not None and (not isinstance(name, str) or not name.strip()):
        return JSONResponse({"erro": "Nome inválido."}, status_code=400)
    color = body.get("color")
    if not (isinstance(color, str) and _VALID_COLOR.match(color)):
        color = None
    update_team(team_id, ws.id, name=name if isinstance(name, str) else None, color=color)
    payload = next((t for t in _teams_payload(ws) if t["id"] == team_id), None)
    return JSONResponse(payload)


@app.delete("/api/workspace/{slug}/teams/{team_id}")
async def api_delete_team(request: Request, slug: str, team_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    if not _is_admin(ws, user_id):
        return JSONResponse(
            {"erro": "Apenas administradores podem apagar equipes."}, status_code=403
        )
    if not delete_team(team_id, ws.id):
        return JSONResponse({"erro": "Equipe não encontrada."}, status_code=404)
    return JSONResponse({"ok": True})


@app.post("/api/workspace/{slug}/teams/{team_id}/members")
async def api_add_team_member(request: Request, slug: str, team_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    team = get_team(team_id)
    if not team or team.workspace_id != ws.id:
        return JSONResponse({"erro": "Equipe não encontrada."}, status_code=404)
    if not _can_manage_team(ws, team, user_id):
        return JSONResponse({"erro": "Você não pode editar esta equipe."}, status_code=403)
    body = await request.json()
    member_id = _coerce_int(body.get("member_id"))
    if member_id is None:
        return JSONResponse({"erro": "Membro inválido."}, status_code=400)
    member = get_member(member_id)
    if not member or member.workspace_id != ws.id:
        return JSONResponse({"erro": "Membro não encontrado."}, status_code=404)
    is_leader = bool(body.get("is_leader", False))
    if is_leader and not _is_admin(ws, user_id):
        is_leader = False
    add_team_member(team_id, member_id, is_leader=is_leader)
    payload = next((t for t in _teams_payload(ws) if t["id"] == team_id), None)
    return JSONResponse(payload)


@app.delete("/api/workspace/{slug}/teams/{team_id}/members/{member_id}")
async def api_remove_team_member(request: Request, slug: str, team_id: int, member_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    team = get_team(team_id)
    if not team or team.workspace_id != ws.id:
        return JSONResponse({"erro": "Equipe não encontrada."}, status_code=404)
    if not _can_manage_team(ws, team, user_id):
        return JSONResponse({"erro": "Você não pode editar esta equipe."}, status_code=403)
    if not remove_team_member(team_id, member_id):
        return JSONResponse({"erro": "Integrante não encontrado."}, status_code=404)
    return JSONResponse({"ok": True})


@app.patch("/api/workspace/{slug}/teams/{team_id}/leaders/{member_id}")
async def api_set_team_leader(request: Request, slug: str, team_id: int, member_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    if not _is_admin(ws, user_id):
        return JSONResponse(
            {"erro": "Apenas administradores podem definir líderes."}, status_code=403
        )
    team = get_team(team_id)
    if not team or team.workspace_id != ws.id:
        return JSONResponse({"erro": "Equipe não encontrada."}, status_code=404)
    body = await request.json()
    tm = set_team_leader(team_id, member_id, bool(body.get("is_leader", True)))
    if tm is None:
        return JSONResponse({"erro": "Integrante não encontrado na equipe."}, status_code=404)
    payload = next((t for t in _teams_payload(ws) if t["id"] == team_id), None)
    return JSONResponse(payload)


@app.get("/api/workspace/{slug}/schedule")
async def api_get_schedule(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    return JSONResponse(_schedule_payload(ws))


@app.post("/api/workspace/{slug}/schedule")
async def api_add_schedule_entry(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    body = await request.json()
    team_id = _coerce_int(body.get("team_id"))
    team = get_team(team_id) if team_id is not None else None
    if not team or team.workspace_id != ws.id:
        return JSONResponse({"erro": "Equipe não encontrada."}, status_code=404)
    if not _can_manage_team(ws, team, user_id):
        return JSONResponse({"erro": "Você não pode editar esta equipe."}, status_code=403)
    day = _coerce_int(body.get("day"))
    slot = _coerce_int(body.get("slot"))
    if day is None or not (0 <= day <= 6) or slot is None or not (0 <= slot <= len(SLOTS) - 1):
        return JSONResponse({"erro": "Dia ou horário inválido."}, status_code=400)
    status = body.get("status", "planejado")
    if status not in SCHEDULE_STATUSES:
        return JSONResponse({"erro": "Status inválido."}, status_code=400)
    task = body.get("task", "")
    if not isinstance(task, str):
        task = ""
    if _schedule_duplicado(ws, team_id, day, slot):
        return JSONResponse(
            {"erro": "Esta equipe já está escalada neste horário."},
            status_code=409,
        )
    conflicts = _conflicts_for(ws, team_id, day, slot)
    if conflicts and not bool(body.get("force")):
        return JSONResponse(
            {"erro": "Há integrantes ocupados nesse horário.", "conflicts": conflicts, "needs_confirm": True},
            status_code=409,
        )
    entry = add_schedule_entry(
        ws.id, team_id, day, slot, task=task, status=status, created_by_user_id=user_id
    )
    d = entry.to_dict()
    d["conflicts"] = conflicts
    return JSONResponse(d)


@app.post("/api/workspace/{slug}/schedule/bulk")
async def api_add_schedule_bulk(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    body = await request.json()

    # Aceita tanto `team_id` (contrato antigo) quanto `team_ids` (várias equipes
    # no mesmo bloco de horário). A ordem é preservada e duplicatas são removidas.
    team_ids: list[int] = []
    team_ids_raw = body.get("team_ids")
    if isinstance(team_ids_raw, list):
        for raw in team_ids_raw:
            tid = _coerce_int(raw)
            if tid is not None and tid not in team_ids:
                team_ids.append(tid)
    if not team_ids:
        tid = _coerce_int(body.get("team_id"))
        if tid is not None:
            team_ids.append(tid)
    if not team_ids:
        return JSONResponse({"erro": "Equipe não encontrada."}, status_code=404)

    teams = []
    for tid in team_ids:
        team = get_team(tid)
        if not team or team.workspace_id != ws.id:
            return JSONResponse({"erro": "Equipe não encontrada."}, status_code=404)
        if not _can_manage_team(ws, team, user_id):
            return JSONResponse(
                {"erro": f"Você não pode editar a equipe {team.name}."},
                status_code=403,
            )
        teams.append(team)

    status = body.get("status", "planejado")
    if status not in SCHEDULE_STATUSES:
        return JSONResponse({"erro": "Status inválido."}, status_code=400)
    task = body.get("task", "")
    if not isinstance(task, str):
        task = ""

    cells_raw = body.get("cells")
    if not isinstance(cells_raw, list) or not cells_raw:
        return JSONResponse({"erro": "Nenhum horário selecionado."}, status_code=400)
    cells, seen = [], set()
    for c in cells_raw:
        if not isinstance(c, list) or len(c) != 2:
            continue
        d, s = _coerce_int(c[0]), _coerce_int(c[1])
        if d is None or s is None or not (0 <= d <= 6 and 0 <= s <= len(SLOTS) - 1):
            continue
        if (d, s) in seen:
            continue
        seen.add((d, s))
        cells.append((d, s))
    if not cells:
        return JSONResponse({"erro": "Horários inválidos."}, status_code=400)

    # Duplicatas são avaliadas por equipe: a mesma célula pode ter equipes
    # diferentes, mas a mesma equipe não é inserida duas vezes no mesmo horário.
    novas_por_equipe: dict[int, list] = {}
    total_pedidos = 0
    for tid in team_ids:
        existing = {
            (e.day, e.slot) for e in get_schedule_entries_por_equipe(ws.id, tid)
        }
        novas = sorted(c for c in cells if c not in existing)
        novas_por_equipe[tid] = novas
        total_pedidos += len(cells)

    # Calcula busy uma vez e reutiliza para todas as equipes/células.
    members_dict = {m.id: m for m in get_members(ws.id)}
    busy = _busy_por_membro(members_dict)
    conflict_map: dict = {}
    for team in teams:
        conflitos_equipe = _conflitos_para_equipes(
            ws, [team.id], novas_por_equipe.get(team.id, []),
            busy=busy, members=members_dict,
        )
        conflict_map.update(conflitos_equipe)
    conflicts_map: dict[int, dict] = {}
    for conflitos in conflict_map.values():
        for c in conflitos:
            conflicts_map[c["id"]] = c
    conflicts = list(conflicts_map.values())
    if conflicts and not bool(body.get("force")):
        return JSONResponse(
            {
                "erro": "Há integrantes ocupados em horários selecionados.",
                "conflicts": conflicts,
                "needs_confirm": True,
                "cells": len(cells),
            },
            status_code=409,
        )

    # INSERT único para todas as equipes/células: se qualquer entrada falhar,
    # nenhuma é gravada (atomicidade entre as equipes do mesmo bloco).
    entradas = [
        (team.id, day, slot)
        for team in teams
        for (day, slot) in novas_por_equipe.get(team.id, [])
    ]
    criadas = add_schedule_entries_bulk_times(
        ws.id, entradas, task=task, status=status,
        created_by_user_id=user_id,
    )
    created = []
    for entry in criadas:
        entry["conflicts"] = conflict_map.get(
            (entry["team_id"], entry["day"], entry["slot"]), []
        )
        created.append(entry)
    return JSONResponse(
        {
            "created": len(created),
            "skipped": total_pedidos - len(created),
            "conflicts": conflicts,
            "entries": created,
        }
    )


@app.patch("/api/workspace/{slug}/schedule/{entry_id}")
async def api_update_schedule_entry(request: Request, slug: str, entry_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    entry = get_schedule_entry(entry_id)
    if not entry or entry.workspace_id != ws.id:
        return JSONResponse({"erro": "Entrada não encontrada."}, status_code=404)
    team = get_team(entry.team_id)
    if not _can_manage_team(ws, team, user_id):
        return JSONResponse({"erro": "Você não pode editar esta equipe."}, status_code=403)
    body = await request.json()

    team_id = entry.team_id
    if body.get("team_id") is not None:
        ntid = _coerce_int(body.get("team_id"))
        nteam = get_team(ntid) if ntid is not None else None
        if not nteam or nteam.workspace_id != ws.id:
            return JSONResponse({"erro": "Equipe não encontrada."}, status_code=404)
        if not _can_manage_team(ws, nteam, user_id):
            return JSONResponse({"erro": "Você não pode editar esta equipe."}, status_code=403)
        team_id = ntid

    day = entry.day
    if body.get("day") is not None:
        day = _coerce_int(body.get("day"))
        if day is None or not (0 <= day <= 6):
            return JSONResponse({"erro": "Dia inválido."}, status_code=400)
    slot = entry.slot
    if body.get("slot") is not None:
        slot = _coerce_int(body.get("slot"))
        if slot is None or not (0 <= slot <= len(SLOTS) - 1):
            return JSONResponse({"erro": "Horário inválido."}, status_code=400)

    status = entry.status
    if body.get("status") is not None:
        if body.get("status") not in SCHEDULE_STATUSES:
            return JSONResponse({"erro": "Status inválido."}, status_code=400)
        status = body.get("status")

    task = body.get("task") if isinstance(body.get("task"), str) else None

    if _schedule_duplicado(ws, team_id, day, slot, ignore_entry_id=entry_id):
        return JSONResponse(
            {"erro": "Esta equipe já está escalada neste horário."},
            status_code=409,
        )
    conflicts = _conflicts_for(ws, team_id, day, slot)
    if conflicts and not bool(body.get("force")):
        return JSONResponse(
            {"erro": "Há integrantes ocupados nesse horário.", "conflicts": conflicts, "needs_confirm": True},
            status_code=409,
        )
    e = update_schedule_entry(
        entry_id, ws.id, task=task, status=status, team_id=team_id, day=day, slot=slot
    )
    d = e.to_dict()
    d["conflicts"] = conflicts
    return JSONResponse(d)


@app.delete("/api/workspace/{slug}/schedule/{entry_id}")
async def api_delete_schedule_entry(request: Request, slug: str, entry_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    entry = get_schedule_entry(entry_id)
    if not entry or entry.workspace_id != ws.id:
        return JSONResponse({"erro": "Entrada não encontrada."}, status_code=404)
    team = get_team(entry.team_id)
    if not _can_manage_team(ws, team, user_id):
        return JSONResponse({"erro": "Você não pode editar esta equipe."}, status_code=403)
    delete_schedule_entry(entry_id, ws.id)
    return JSONResponse({"ok": True})


@app.post("/api/workspace/{slug}/schedule/bulk-delete")
async def api_delete_schedule_bulk(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    body = await request.json()
    ids_raw = body.get("ids")
    if not isinstance(ids_raw, list) or not ids_raw:
        return JSONResponse({"erro": "Nenhuma entrada selecionada."}, status_code=400)

    entries = {e.id: e for e in get_schedule_entries(ws.id)}
    # Permissão resolvida uma vez: admin pode tudo; líder só as equipes que lidera.
    if user_id and _is_admin(ws, user_id):
        manageable = None  # None => qualquer equipe do workspace
    else:
        manageable = set(get_leading_team_ids(ws.id, user_id)) if user_id else set()

    to_delete, seen, skipped = [], set(), 0
    for raw in ids_raw:
        entry_id = _coerce_int(raw)
        if entry_id is None or entry_id in seen:
            skipped += 1
            continue
        seen.add(entry_id)
        entry = entries.get(entry_id)
        if not entry or (manageable is not None and entry.team_id not in manageable):
            skipped += 1
            continue
        to_delete.append(entry_id)

    # DELETE em lote: uma query para apagar todas as entradas.
    deleted = delete_schedule_entries_bulk(to_delete, ws.id)
    skipped += len(to_delete) - deleted
    return JSONResponse({"deleted": deleted, "skipped": skipped})


@app.get("/api/workspace/{slug}/schedule.csv")
async def api_export_schedule_csv(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    teams = {t.id: t for t in get_teams(ws.id)}
    entries = get_schedule_entries(ws.id)
    grid: dict[tuple, list] = {}
    for e in entries:
        grid.setdefault((e.slot, e.day), []).append(e)
    tem_fim_de_semana = any(e.day in (5, 6) for e in entries)
    dias = ALL_DAYS if tem_fim_de_semana else ALL_DAYS[:5]

    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\n")
    writer.writerow(["Horário"] + dias)
    for s, slot in enumerate(SLOTS):
        linha = [slot]
        for d in range(len(dias)):
            partes = []
            for e in grid.get((s, d), []):
                t = teams.get(e.team_id)
                nome = t.name if t else "?"
                txt = nome
                if e.task:
                    txt += f" — {e.task}"
                txt += f" [{STATUS_LABELS.get(e.status, e.status)}]"
                partes.append(_csv_safe(txt))
            linha.append(" | ".join(partes))
        writer.writerow(linha)

    conteudo = "\ufeff" + out.getvalue()
    return Response(
        content=conteudo,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="escala-{slug}.csv"'
        },
    )


@app.delete("/api/workspace/{slug}")
async def api_delete_workspace(request: Request, slug: str):
    ws = get_workspace(slug)
    if not ws:
        return JSONResponse({"erro": "Workspace não encontrado."}, status_code=404)
    if not _require_google(request):
        return JSONResponse({"erro": "Faça login com Google."}, status_code=401)
    user_id = _current_user_id(request)
    if ws.owner_id is None:
        return JSONResponse(
            {"erro": "Este workspace não tem criador vinculado."}, status_code=403
        )
    if ws.owner_id != user_id:
        return JSONResponse(
            {"erro": "Apenas o criador do workspace pode deletá-lo."}, status_code=403
        )
    if not _require_auth(request, ws):
        return JSONResponse({"erro": "Acesso negado."}, status_code=403)
    delete_workspace(slug)
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(f"ws_{slug}")
    return resp


@app.post("/api/workspace/{slug}/claim")
async def api_claim_workspace(request: Request, slug: str):
    ws = get_workspace(slug)
    if not ws:
        return JSONResponse({"erro": "Workspace não encontrado."}, status_code=404)
    if not _require_google(request):
        return JSONResponse({"erro": "Faça login com Google."}, status_code=401)
    if not _require_auth(request, ws):
        return JSONResponse({"erro": "Acesso negado."}, status_code=403)
    if not ws.password_hash:
        return JSONResponse(
            {"erro": "Só é possível vincular criador em workspace protegido por senha."},
            status_code=403,
        )
    ws = claim_workspace(slug, _current_user_id(request))
    if ws is None:
        return JSONResponse({"erro": "Workspace não encontrado."}, status_code=404)
    if ws is False:
        return JSONResponse(
            {"erro": "Este workspace já tem um criador."}, status_code=409
        )
    return JSONResponse(ws.to_dict())


@app.patch("/api/workspace/{slug}/settings")
async def api_workspace_settings(request: Request, slug: str):
    ws = get_workspace(slug)
    if not ws:
        return JSONResponse({"erro": "Workspace não encontrado."}, status_code=404)
    if not _require_google(request):
        return JSONResponse({"erro": "Faça login com Google."}, status_code=401)
    if not _require_auth(request, ws):
        return JSONResponse({"erro": "Acesso negado."}, status_code=403)
    user_id = _current_user_id(request)
    if not user_id or ws.owner_id != user_id:
        return JSONResponse(
            {"erro": "Apenas o criador pode alterar a privacidade do workspace."},
            status_code=403,
        )
    body = await request.json()
    if body.get("remove_password") is True:
        set_workspace_password_hash(slug, None)
        resp = JSONResponse({"ok": True, "has_password": False})
        resp.delete_cookie(key=f"ws_{slug}", path="/")
    else:
        nova_senha = body.get("password")
        if not isinstance(nova_senha, str) or len(nova_senha.strip()) < 8:
            return JSONResponse(
                {"erro": "A senha deve ter ao menos 8 caracteres."}, status_code=400,
            )
        set_workspace_password_hash(slug, hash_password(nova_senha.strip()))
        resp = JSONResponse({"ok": True, "has_password": True})
        resp.set_cookie(
            key=f"ws_{slug}", value=_make_session_token(slug),
            httponly=True, max_age=SESSION_TTL, path="/", samesite="lax", secure=not DEBUG,
        )
    return resp


# ─── Projetos: página e API ──────────────────────────────────────────────────


def _projetos_admin_ok(ws, user_id) -> bool:
    """Admin do workspace; o modo demo só vale com DEBUG=1 explícito."""
    return _is_admin(ws, user_id) or (DEBUG and not GOOGLE_CLIENT_ID and user_id is None)


def _can_manage_space(ws, user_id, space_id: int) -> bool:
    """Verifica se o usuário é Admin Global ou Gerente desta Área."""
    if _projetos_admin_ok(ws, user_id):
        return True
    return bool(user_id and projects_db.is_space_lead(space_id, user_id, ws.id))


def _can_manage_labels(ws, user_id, space_id) -> bool:
    """Gerencia etiquetas da área; "Geral" fica só com administradores."""
    resultado = _projetos_admin_ok(ws, user_id)
    if not resultado and space_id is not None:
        resultado = _can_manage_space(ws, user_id, space_id)
    return resultado


def _label_space_id(ws, valor):
    """Normaliza o espaço da etiqueta; None representa a etiqueta "Geral"."""
    space_id = None
    valido = True
    if valor is not None and valor != "":
        try:
            space_id = int(valor)
        except (TypeError, ValueError):
            valido = False
        if valido and projects_db.get_space(space_id, ws.id) is None:
            valido = False
    return space_id, valido


def _can_manage_project(ws, user_id, project_id: int) -> bool:
    """Admin global ou gerente da área do projeto."""
    if _projetos_admin_ok(ws, user_id):
        return True
    if not user_id or not isinstance(project_id, int):
        return False
    projeto = projects_db.get_project(project_id, ws.id)
    if not projeto or not projeto.get("space_id"):
        return False
    return bool(projects_db.is_space_lead(projeto["space_id"], user_id, ws.id))


def _projetos_filtros(request: Request) -> dict:
    params = request.query_params
    sprint = params.get("sprint")
    sprint_id = None
    if sprint == "none":
        sprint_id = "none"
    else:
        sprint_id = _coerce_int(params.get("sprint_id"))
    return {
        "assignee_type": params.get("assignee_type") or None,
        "assignee_id": _coerce_int(params.get("assignee_id")),
        "label_id": _coerce_int(params.get("label_id")),
        "sprint_id": sprint_id,
        "priority": params.get("priority") or None,
        "search": params.get("search") or "",
    }


@app.get("/workspace/{slug}/projetos", response_class=HTMLResponse)
async def projetos_page(request: Request, slug: str):
    ws = get_workspace(slug)
    if not ws:
        return templates.TemplateResponse(
            request=request, name="landing.html", context={"erro": "Workspace não encontrado."}
        )
    if not _require_google(request):
        return RedirectResponse(
            url=f"/auth/google/login?next={urllib.parse.quote(f'/workspace/{slug}/projetos')}",
            status_code=302,
        )
    if not _require_auth(request, ws):
        return RedirectResponse(url=f"/workspace/{slug}/login", status_code=302)
    user = _get_current_user(request)
    uid = user.id if user else None
    snapshot = carregar_snapshot_workspace(ws.id)
    members_dict = snapshot[0]
    projetos_workspace = projects_db.list_projects(ws.id)
    projeto_parametro = _coerce_int(request.query_params.get("projeto"))
    initial_project_id = None
    if projeto_parametro is not None:
        for projeto in projetos_workspace:
            if projeto.get("id") == projeto_parametro:
                initial_project_id = projeto_parametro
    response = templates.TemplateResponse(
        request=request,
        name="projetos.html",
        context={
            "workspace": ws.to_dict(),
            "user": user.to_dict() if user else None,
            "is_admin": _projetos_admin_ok(ws, uid),
            "spaces": projects_db.list_spaces(ws.id),
            "projects": projetos_workspace,
            "initial_project_id": initial_project_id,
            "labels": projects_db.list_labels(ws.id),
            "pode_gerenciar_labels": _can_manage_labels(ws, uid, None),
            "members": [m.to_dict() for m in members_dict.values()],
            "teams": _teams_payload(ws, snapshot),
            "slots": SLOTS,
            "debug": DEBUG,
            "active": "projetos",
        },
    )
    response.headers["Cache-Control"] = "no-store, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    return response


# ─── Áreas (Spaces) API ──────────────────────────────────────────────────────


@app.get("/api/workspace/{slug}/spaces")
async def api_list_spaces(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    incluir = request.query_params.get("archived") == "1"
    return JSONResponse(projects_db.list_spaces(ws.id, incluir_arquivados=incluir))


@app.post("/api/workspace/{slug}/spaces")
async def api_create_space(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    if not _projetos_admin_ok(ws, user_id):
        return JSONResponse({"erro": "Apenas o criador e co-donos podem criar áreas."}, status_code=403)
    body = await request.json()
    espaco = projects_db.create_space(
        ws.id,
        name=body.get("name", ""),
        description=body.get("description", ""),
        color=body.get("color"),
        icon=body.get("icon", "📂"),
        members=body.get("members"),
        actor_user_id=user_id,
    )
    if not espaco:
        return JSONResponse({"erro": "Nome da área é obrigatório."}, status_code=400)
    return JSONResponse(espaco)


@app.get("/api/workspace/{slug}/spaces/{space_id}")
async def api_get_space(request: Request, slug: str, space_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    espaco = projects_db.get_space(space_id, ws.id)
    if not espaco:
        return JSONResponse({"erro": "Área não encontrada."}, status_code=404)
    return JSONResponse(espaco)


@app.patch("/api/workspace/{slug}/spaces/{space_id}")
async def api_update_space(request: Request, slug: str, space_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    if not _can_manage_space(ws, user_id, space_id):
        return JSONResponse({"erro": "Apenas administradores ou o gerente desta área podem editá-la."}, status_code=403)
    body = await request.json()
    if "team_id" in body:
        t_id = body.get("team_id")
        if t_id:
            equipe = None
            if isinstance(t_id, int) and not isinstance(t_id, bool):
                equipe = get_team(t_id)
            if not equipe or equipe.workspace_id != ws.id:
                return JSONResponse({"erro": "Equipe não encontrada."}, status_code=400)
    espaco = projects_db.update_space(space_id, ws.id, body, actor_user_id=user_id)
    if not espaco:
        return JSONResponse({"erro": "Área não encontrada."}, status_code=404)
    return JSONResponse(espaco)


@app.delete("/api/workspace/{slug}/spaces/{space_id}")
async def api_delete_space(request: Request, slug: str, space_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    if not _projetos_admin_ok(ws, user_id):
        return JSONResponse({"erro": "Apenas o criador e co-donos podem apagar áreas."}, status_code=403)
    if not projects_db.delete_space(space_id, ws.id, actor_user_id=user_id):
        return JSONResponse({"erro": "Área não encontrada."}, status_code=404)
    return JSONResponse({"ok": True})


@app.get("/api/workspace/{slug}/spaces/{space_id}/members")
async def api_list_space_members(request: Request, slug: str, space_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    return JSONResponse(projects_db.list_space_members(space_id, ws.id))


@app.post("/api/workspace/{slug}/spaces/{space_id}/members")
async def api_add_space_member(request: Request, slug: str, space_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    if not _can_manage_space(ws, user_id, space_id):
        return JSONResponse({"erro": "Apenas administradores ou gerentes da área podem gerenciar as pessoas."}, status_code=403)
    body = await request.json()
    member_id = _coerce_int(body.get("member_id"))
    if not member_id:
        return JSONResponse({"erro": "ID do membro é obrigatório."}, status_code=400)
    role = body.get("role")
    if role not in ("manager", "member"):
        role = "manager" if bool(body.get("is_lead", False)) else "member"
    res, erro = projects_db.add_space_member(space_id, ws.id, member_id, role=role, actor_user_id=user_id)
    if erro:
        return JSONResponse({"erro": erro}, status_code=400)
    return JSONResponse(res)


@app.post("/api/workspace/{slug}/spaces/{space_id}/members/eu")
async def api_entrar_espaco(request: Request, slug: str, space_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    if not user_id:
        return JSONResponse({"erro": "Faça login com Google para entrar na área."}, status_code=401)
    res, erro = projects_db.entrar_espaco(space_id, ws.id, user_id, actor_user_id=user_id)
    if erro:
        return JSONResponse({"erro": erro}, status_code=400)
    return JSONResponse(res)


@app.delete("/api/workspace/{slug}/spaces/{space_id}/members/{member_id}")
async def api_remove_space_member(request: Request, slug: str, space_id: int, member_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    if not _can_manage_space(ws, user_id, space_id):
        return JSONResponse({"erro": "Apenas administradores ou o gerente desta área podem gerenciar as pessoas."}, status_code=403)
    if not projects_db.remove_space_member(space_id, ws.id, member_id, actor_user_id=user_id):
        return JSONResponse({"erro": "Membro não encontrado nesta área."}, status_code=404)
    return JSONResponse({"ok": True})


@app.get("/api/workspace/{slug}/spaces/{space_id}/board")
async def api_get_space_board(request: Request, slug: str, space_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    board = projects_db.get_space_board(space_id, ws.id, filtros=_projetos_filtros(request))
    if not board:
        return JSONResponse({"erro": "Área não encontrada."}, status_code=404)
    return JSONResponse(board)


@app.get("/api/workspace/{slug}/spaces/{space_id}/backlog")
async def api_get_space_backlog(request: Request, slug: str, space_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    backlog = projects_db.get_space_backlog(space_id, ws.id, filtros=_projetos_filtros(request))
    return JSONResponse(backlog)


# ─── Projetos API ────────────────────────────────────────────────────────────



@app.get("/api/workspace/{slug}/projects")
async def api_list_projects(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    incluir = request.query_params.get("archived") == "1"
    space_id = _coerce_int(request.query_params.get("space_id"))
    return JSONResponse(projects_db.list_projects(ws.id, space_id=space_id, incluir_arquivados=incluir))


@app.post("/api/workspace/{slug}/projects")
async def api_create_project(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    body = await request.json()
    space_id = _coerce_int(body.get("space_id"))
    if not _projetos_admin_ok(ws, user_id):
        if not (space_id and _can_manage_space(ws, user_id, space_id)):
            return JSONResponse({"erro": "Apenas administradores ou gerentes da área podem criar projetos."}, status_code=403)
    projeto = projects_db.create_project(
        ws.id,
        body.get("name", ""),
        body.get("description", ""),
        space_id=space_id,
        actor_user_id=user_id,
    )
    if not projeto:
        return JSONResponse({"erro": "Nome do projeto é obrigatório."}, status_code=400)
    return JSONResponse(projeto)



@app.get("/api/workspace/{slug}/projects/{project_id}")
async def api_get_project(request: Request, slug: str, project_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    projeto = projects_db.get_project(project_id, ws.id)
    if not projeto:
        return JSONResponse({"erro": "Projeto não encontrado."}, status_code=404)
    projeto["columns"] = projects_db.list_columns(project_id)
    projeto["labels"] = projects_db.list_labels(ws.id, projeto.get("space_id"))
    projeto["sprints"] = projects_db.list_sprints(project_id, ws.id)
    return JSONResponse(projeto)


@app.get("/api/workspace/{slug}/projects/{project_id}/members")
async def api_list_project_members(request: Request, slug: str, project_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    projects_db.ensure_project_members_from_space(project_id, ws.id)
    return JSONResponse(projects_db.list_project_members(project_id, ws.id))


@app.patch("/api/workspace/{slug}/projects/{project_id}/members/{member_id}")
async def api_update_project_member(request: Request, slug: str, project_id: int, member_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    if not _can_manage_project(ws, user_id, project_id):
        return JSONResponse({"erro": "Apenas administradores ou gerentes da área podem gerenciar pessoas do projeto."}, status_code=403)
    body = await request.json()
    is_relevant = bool(body.get("is_relevant", True))
    res, erro = projects_db.set_project_member_relevance(project_id, ws.id, member_id, is_relevant, actor_user_id=user_id)
    if erro:
        status = 404 if "não encontrad" in erro.lower() else 400
        return JSONResponse({"erro": erro}, status_code=status)
    return JSONResponse(res)


@app.patch("/api/workspace/{slug}/projects/{project_id}")
async def api_update_project(request: Request, slug: str, project_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    if not _can_manage_project(ws, user_id, project_id):
        return JSONResponse({"erro": "Apenas administradores ou gerentes da área podem editar projetos."}, status_code=403)
    body = await request.json()
    projeto = projects_db.update_project(project_id, ws.id, body, actor_user_id=user_id)
    if not projeto:
        return JSONResponse({"erro": "Projeto não encontrado."}, status_code=404)
    return JSONResponse(projeto)


@app.delete("/api/workspace/{slug}/projects/{project_id}")
async def api_delete_project(request: Request, slug: str, project_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    if not _can_manage_project(ws, user_id, project_id):
        return JSONResponse({"erro": "Apenas administradores ou gerentes da área podem apagar projetos."}, status_code=403)
    if not projects_db.delete_project(project_id, ws.id, actor_user_id=user_id):
        return JSONResponse({"erro": "Projeto não encontrado."}, status_code=404)
    return JSONResponse({"ok": True})


@app.get("/api/workspace/{slug}/projects/{project_id}/board")
async def api_project_board(request: Request, slug: str, project_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    dados = projects_db.get_board(project_id, ws.id, _projetos_filtros(request))
    if dados is None:
        return JSONResponse({"erro": "Projeto não encontrado."}, status_code=404)
    return JSONResponse(dados)


@app.get("/api/workspace/{slug}/projects/{project_id}/backlog")
async def api_project_backlog(request: Request, slug: str, project_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    dados = projects_db.get_backlog(project_id, ws.id, _projetos_filtros(request))
    if dados is None:
        return JSONResponse({"erro": "Projeto não encontrado."}, status_code=404)
    return JSONResponse(dados)


@app.get("/api/workspace/{slug}/projects/{project_id}/metrics")
async def api_project_metrics(request: Request, slug: str, project_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    dias = _coerce_int(request.query_params.get("days"))
    if dias is None:
        dias = 14
    if dias < 1 or dias > MAX_METRICS_DAYS:
        return JSONResponse(
            {"erro": f"O parâmetro days deve estar entre 1 e {MAX_METRICS_DAYS}."},
            status_code=400,
        )
    dados = projects_db.get_project_metrics(project_id, ws.id, days=dias)
    if dados is None:
        return JSONResponse({"erro": "Projeto não encontrado."}, status_code=404)
    return JSONResponse(dados)


@app.get("/api/workspace/{slug}/projects/{project_id}/activity")
async def api_project_activity(request: Request, slug: str, project_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    if not projects_db.get_project(project_id, ws.id):
        return JSONResponse({"erro": "Projeto não encontrado."}, status_code=404)
    limite = _coerce_int(request.query_params.get("limit")) or 50
    return JSONResponse(projects_db.list_activity(ws.id, project_id=project_id, limit=limite))


# ─── Colunas ────────────────────────────────────────────────────────────────


@app.post("/api/workspace/{slug}/projects/{project_id}/columns")
async def api_create_column(request: Request, slug: str, project_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    if not _can_manage_project(ws, user_id, project_id):
        return JSONResponse({"erro": "Apenas administradores ou gerentes da área podem criar colunas."}, status_code=403)
    body = await request.json()
    coluna = projects_db.create_column(
        project_id, ws.id, body.get("name", ""),
        wip_limit=body.get("wip_limit"), is_done=bool(body.get("is_done")),
        actor_user_id=user_id,
    )
    if not coluna:
        return JSONResponse({"erro": "Nome da coluna é obrigatório."}, status_code=400)
    return JSONResponse(coluna)


@app.patch("/api/workspace/{slug}/projects/{project_id}/columns/{column_id}")
async def api_update_column(request: Request, slug: str, project_id: int, column_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    if not _can_manage_project(ws, user_id, project_id):
        return JSONResponse({"erro": "Apenas administradores ou gerentes da área podem editar colunas."}, status_code=403)
    body = await request.json()
    coluna = projects_db.update_column(column_id, project_id, ws.id, body, actor_user_id=user_id)
    if not coluna:
        return JSONResponse({"erro": "Coluna não encontrada."}, status_code=404)
    return JSONResponse(coluna)


@app.delete("/api/workspace/{slug}/projects/{project_id}/columns/{column_id}")
async def api_delete_column(request: Request, slug: str, project_id: int, column_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    if not _can_manage_project(ws, user_id, project_id):
        return JSONResponse({"erro": "Apenas administradores ou gerentes da área podem apagar colunas."}, status_code=403)
    if not projects_db.delete_column(column_id, project_id, ws.id, actor_user_id=user_id):
        return JSONResponse({"erro": "Coluna não encontrada."}, status_code=404)
    return JSONResponse({"ok": True})


# ─── Labels ─────────────────────────────────────────────────────────────────


@app.get("/api/workspace/{slug}/labels")
async def api_list_labels(request: Request, slug: str, space_id: str | None = None):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    espaco_id, valido = _label_space_id(ws, space_id)
    if not valido:
        return JSONResponse({"erro": "Área não encontrada."}, status_code=400)
    return JSONResponse(projects_db.list_labels(ws.id, espaco_id))


@app.get("/api/workspace/{slug}/labels/permissoes")
async def api_permissoes_labels(request: Request, slug: str, space_id: str | None = None):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    espaco_id, valido = _label_space_id(ws, space_id)
    if not valido:
        return JSONResponse({"erro": "Área não encontrada."}, status_code=400)
    user_id = _current_user_id(request)
    return JSONResponse({"pode_gerenciar": _can_manage_labels(ws, user_id, espaco_id)})


@app.post("/api/workspace/{slug}/labels")
async def api_create_label(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    body = await request.json()
    espaco_id, valido = _label_space_id(ws, body.get("space_id"))
    if not valido:
        return JSONResponse({"erro": "Área não encontrada."}, status_code=400)
    if not _can_manage_labels(ws, user_id, espaco_id):
        return JSONResponse({"erro": "Apenas administradores e gerentes da área podem criar etiquetas."}, status_code=403)
    label = projects_db.create_label(
        ws.id, body.get("name", ""), body.get("color"),
        space_id=espaco_id, actor_user_id=user_id,
    )
    if not label:
        return JSONResponse({"erro": "Nome inválido ou etiqueta já existe."}, status_code=400)
    return JSONResponse(label)


@app.patch("/api/workspace/{slug}/labels/{label_id}")
async def api_update_label(request: Request, slug: str, label_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    atual = projects_db.get_label(label_id, ws.id)
    if not atual:
        return JSONResponse({"erro": "Etiqueta não encontrada."}, status_code=404)
    if not _can_manage_labels(ws, user_id, atual.get("space_id")):
        return JSONResponse({"erro": "Apenas administradores e gerentes da área podem editar etiquetas."}, status_code=403)
    body = await request.json()
    label = projects_db.update_label(label_id, ws.id, body, actor_user_id=user_id)
    if not label:
        return JSONResponse({"erro": "Nome inválido ou etiqueta já existe."}, status_code=400)
    return JSONResponse(label)


@app.delete("/api/workspace/{slug}/labels/{label_id}")
async def api_delete_label(request: Request, slug: str, label_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    atual = projects_db.get_label(label_id, ws.id)
    if not atual:
        return JSONResponse({"erro": "Etiqueta não encontrada."}, status_code=404)
    if not _can_manage_labels(ws, user_id, atual.get("space_id")):
        return JSONResponse({"erro": "Apenas administradores e gerentes da área podem apagar etiquetas."}, status_code=403)
    if not projects_db.delete_label(label_id, ws.id):
        return JSONResponse({"erro": "Etiqueta não encontrada."}, status_code=404)
    return JSONResponse({"ok": True})


# ─── Sprints ────────────────────────────────────────────────────────────────


@app.get("/api/workspace/{slug}/projects/{project_id}/sprints")
async def api_list_sprints(request: Request, slug: str, project_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    return JSONResponse(projects_db.list_sprints(project_id, ws.id))


@app.post("/api/workspace/{slug}/projects/{project_id}/sprints")
async def api_create_sprint(request: Request, slug: str, project_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    if not _can_manage_project(ws, user_id, project_id):
        return JSONResponse({"erro": "Apenas administradores ou gerentes da área podem criar sprints."}, status_code=403)
    body = await request.json()
    sprint = projects_db.create_sprint(
        project_id, ws.id, body.get("name", ""), body.get("goal", ""),
        starts_on=body.get("starts_on"), ends_on=body.get("ends_on"),
        actor_user_id=user_id,
    )
    if not sprint:
        return JSONResponse({"erro": "Dados da sprint inválidos."}, status_code=400)
    return JSONResponse(sprint)


@app.patch("/api/workspace/{slug}/projects/{project_id}/sprints/{sprint_id}")
async def api_update_sprint(request: Request, slug: str, project_id: int, sprint_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    if not _can_manage_project(ws, user_id, project_id):
        return JSONResponse({"erro": "Apenas administradores ou gerentes da área podem editar sprints."}, status_code=403)
    body = await request.json()
    sprint = projects_db.update_sprint(sprint_id, project_id, ws.id, body, actor_user_id=user_id)
    if not sprint:
        return JSONResponse({"erro": "Sprint não encontrada ou dados inválidos."}, status_code=404)
    return JSONResponse(sprint)


@app.post("/api/workspace/{slug}/projects/{project_id}/sprints/{sprint_id}/start")
async def api_start_sprint(request: Request, slug: str, project_id: int, sprint_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    if not _can_manage_project(ws, user_id, project_id):
        return JSONResponse({"erro": "Apenas administradores ou gerentes da área podem iniciar sprints."}, status_code=403)
    sprint = projects_db.start_sprint(sprint_id, project_id, ws.id, actor_user_id=user_id)
    if not sprint:
        return JSONResponse({"erro": "Sprint não encontrada ou já encerrada."}, status_code=404)
    return JSONResponse(sprint)


@app.post("/api/workspace/{slug}/projects/{project_id}/sprints/{sprint_id}/close")
async def api_close_sprint(request: Request, slug: str, project_id: int, sprint_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    if not _can_manage_project(ws, user_id, project_id):
        return JSONResponse({"erro": "Apenas administradores ou gerentes da área podem encerrar sprints."}, status_code=403)
    try:
        body = await request.json()
    except Exception:
        body = {}
    destino = _coerce_int(body.get("move_to_sprint_id"))
    sprint = projects_db.close_sprint(
        sprint_id, project_id, ws.id, move_to_sprint_id=destino, actor_user_id=user_id
    )
    if not sprint:
        return JSONResponse({"erro": "Sprint não encontrada ou já encerrada."}, status_code=404)
    return JSONResponse(sprint)


# ─── Tarefas ────────────────────────────────────────────────────────────────


@app.post("/api/workspace/{slug}/projects/{project_id}/tasks")
async def api_create_task(request: Request, slug: str, project_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    body = await request.json()
    tarefa, erro = projects_db.create_task(project_id, ws.id, body, actor_user_id=user_id)
    if erro:
        return JSONResponse({"erro": erro}, status_code=400)
    return JSONResponse(tarefa)


@app.get("/api/workspace/{slug}/tasks/{task_id}")
async def api_get_task(request: Request, slug: str, task_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    tarefa = projects_db.get_task_detail(task_id, ws.id)
    if not tarefa:
        return JSONResponse({"erro": "Tarefa não encontrada."}, status_code=404)
    return JSONResponse(tarefa)


@app.patch("/api/workspace/{slug}/tasks/{task_id}")
async def api_update_task(request: Request, slug: str, task_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    body = await request.json()
    tarefa, erro = projects_db.update_task(task_id, ws.id, body, actor_user_id=user_id)
    if erro == "conflict":
        return JSONResponse(
            {"erro": "A tarefa foi alterada por outra pessoa. Recarregue e tente de novo.", "conflict": True},
            status_code=409,
        )
    if erro:
        status = 404 if erro == "Tarefa não encontrada." else 400
        return JSONResponse({"erro": erro}, status_code=status)
    return JSONResponse(tarefa)


@app.delete("/api/workspace/{slug}/tasks/{task_id}")
async def api_delete_task(request: Request, slug: str, task_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    tarefa = projects_db.get_task(task_id, ws.id)
    if not tarefa:
        return JSONResponse({"erro": "Tarefa não encontrada."}, status_code=404)
    if not _can_manage_project(ws, user_id, tarefa.get("project_id")):
        return JSONResponse({"erro": "Apenas administradores ou gerentes da área podem apagar tarefas."}, status_code=403)
    if not projects_db.delete_task(task_id, ws.id, actor_user_id=user_id):
        return JSONResponse({"erro": "Tarefa não encontrada."}, status_code=404)
    return JSONResponse({"ok": True})


@app.post("/api/workspace/{slug}/tasks/{task_id}/move")
async def api_move_task(request: Request, slug: str, task_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    body = await request.json()
    tarefa, erro = projects_db.move_task(task_id, ws.id, body, actor_user_id=user_id)
    if erro == "conflict":
        return JSONResponse(
            {"erro": "A tarefa foi alterada por outra pessoa. Recarregue e tente de novo.", "conflict": True},
            status_code=409,
        )
    if erro:
        status = 404 if erro == "Tarefa não encontrada." else 400
        return JSONResponse({"erro": erro}, status_code=status)
    return JSONResponse(tarefa)


@app.post("/api/workspace/{slug}/tasks/bulk-update")
async def api_bulk_update_tasks(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    resposta = err
    if not resposta:
        body = await request.json()
        task_ids = body.get("task_ids", [])
        changes = body.get("changes", {})
        if not isinstance(task_ids, list) or not isinstance(changes, dict) or not task_ids:
            resposta = JSONResponse({"erro": "Informe tarefas e alterações válidas."}, status_code=400)
        else:
            atualizadas, erro = projects_db.bulk_update_tasks(
                task_ids,
                ws.id,
                changes,
                actor_user_id=_current_user_id(request),
            )
            if erro:
                resposta = JSONResponse({"erro": erro}, status_code=400)
            else:
                resposta = JSONResponse({"updated": atualizadas})
    return resposta


@app.post("/api/workspace/{slug}/tasks/{task_id}/comments")
async def api_add_comment(request: Request, slug: str, task_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    body = await request.json()
    comentario, erro = projects_db.add_comment(
        task_id, ws.id, body.get("body", ""), actor_user_id=user_id
    )
    if erro:
        status = 404 if erro == "Tarefa não encontrada." else 400
        return JSONResponse({"erro": erro}, status_code=status)
    return JSONResponse(comentario)


@app.post("/api/workspace/{slug}/tasks/{task_id}/links")
async def api_add_task_link(request: Request, slug: str, task_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    body = await request.json()
    link, erro = projects_db.add_task_link(
        task_id, ws.id, body.get("title", ""), body.get("url", ""), actor_user_id=user_id
    )
    if erro:
        status = 404 if erro == "Tarefa não encontrada." else 400
        return JSONResponse({"erro": erro}, status_code=status)
    return JSONResponse(link)


@app.delete("/api/workspace/{slug}/tasks/{task_id}/links/{link_id}")
async def api_delete_task_link(request: Request, slug: str, task_id: int, link_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    if not projects_db.delete_task_link(link_id, task_id, ws.id):
        return JSONResponse({"erro": "Link não encontrado."}, status_code=404)
    return JSONResponse({"ok": True})


@app.post("/api/workspace/{slug}/tasks/{task_id}/checklist")
async def api_add_checklist(request: Request, slug: str, task_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    body = await request.json()
    item = projects_db.add_checklist_item(
        task_id, ws.id, body.get("text", ""), actor_user_id=user_id
    )
    if not item:
        return JSONResponse({"erro": "Texto é obrigatório ou tarefa não encontrada."}, status_code=400)
    return JSONResponse(item)


@app.patch("/api/workspace/{slug}/tasks/{task_id}/checklist/{item_id}")
async def api_update_checklist(request: Request, slug: str, task_id: int, item_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    body = await request.json()
    item = projects_db.update_checklist_item(item_id, task_id, ws.id, body)
    if not item:
        return JSONResponse({"erro": "Item não encontrado."}, status_code=404)
    return JSONResponse(item)


@app.delete("/api/workspace/{slug}/tasks/{task_id}/checklist/{item_id}")
async def api_delete_checklist(request: Request, slug: str, task_id: int, item_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    if not projects_db.delete_checklist_item(item_id, task_id, ws.id):
        return JSONResponse({"erro": "Item não encontrado."}, status_code=404)
    return JSONResponse({"ok": True})


@app.put("/api/workspace/{slug}/tasks/{task_id}/labels")
async def api_set_task_labels(request: Request, slug: str, task_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    body = await request.json()
    tarefa, erro = projects_db.set_task_labels(
        task_id, ws.id, body.get("label_ids", []), actor_user_id=user_id
    )
    if erro:
        status = 404 if erro == "Tarefa não encontrada." else 400
        return JSONResponse({"erro": erro}, status_code=status)
    return JSONResponse(tarefa)


@app.post("/api/workspace/{slug}/tasks/{task_id}/dependencies")
async def api_add_dependency(request: Request, slug: str, task_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    body = await request.json()
    depends_on = _coerce_int(body.get("depends_on_task_id"))
    if depends_on is None:
        return JSONResponse({"erro": "Tarefa de dependência inválida."}, status_code=400)
    dados, erro = projects_db.add_dependency(task_id, depends_on, ws.id, actor_user_id=user_id)
    if erro:
        status = 404 if erro == "Tarefa não encontrada." else 400
        return JSONResponse({"erro": erro}, status_code=status)
    return JSONResponse(dados)


@app.delete("/api/workspace/{slug}/tasks/{task_id}/dependencies/{depends_on}")
async def api_remove_dependency(request: Request, slug: str, task_id: int, depends_on: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    if not projects_db.remove_dependency(task_id, depends_on, ws.id):
        return JSONResponse({"erro": "Dependência não encontrada."}, status_code=404)
    return JSONResponse({"ok": True})


@app.post("/api/workspace/{slug}/tasks/{task_id}/schedule")
async def api_link_task_schedule(request: Request, slug: str, task_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    body = await request.json()
    entry_id = _coerce_int(body.get("entry_id"))
    if entry_id is not None:
        entry = get_schedule_entry(entry_id)
        if not entry or entry.workspace_id != ws.id:
            return JSONResponse({"erro": "Bloco da escala não encontrado."}, status_code=404)
        team = get_team(entry.team_id)
        if not _can_manage_team(ws, team, user_id):
            return JSONResponse({"erro": "Você não pode editar esta equipe."}, status_code=403)
        dados, erro = projects_db.link_schedule_entry(
            task_id, entry_id, ws.id, actor_user_id=user_id
        )
    else:
        team_id = _coerce_int(body.get("team_id"))
        team = None
        if team_id is not None:
            team = get_team(team_id)
        if not team or team.workspace_id != ws.id:
            return JSONResponse({"erro": "Equipe não encontrada."}, status_code=404)
        if not _can_manage_team(ws, team, user_id):
            return JSONResponse({"erro": "Você não pode editar esta equipe."}, status_code=403)
        dados, erro = projects_db.create_schedule_for_task(
            task_id, ws.id, team_id,
            _coerce_int(body.get("day")), _coerce_int(body.get("slot")),
            actor_user_id=user_id,
        )
    if erro:
        status = 400
        if "não encontrad" in erro:
            status = 404
        return JSONResponse({"erro": erro}, status_code=status)
    return JSONResponse(dados)


@app.delete("/api/workspace/{slug}/tasks/{task_id}/schedule/{entry_id}")
async def api_unlink_task_schedule(request: Request, slug: str, task_id: int, entry_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    entry = get_schedule_entry(entry_id)
    if not entry or entry.workspace_id != ws.id:
        return JSONResponse({"erro": "Bloco não encontrado."}, status_code=404)
    team = get_team(entry.team_id)
    if not _can_manage_team(ws, team, user_id):
        return JSONResponse({"erro": "Você não pode editar esta equipe."}, status_code=403)
    if not projects_db.unlink_schedule_entry(task_id, entry_id, ws.id):
        return JSONResponse({"erro": "Bloco não encontrado."}, status_code=404)
    return JSONResponse({"ok": True})


@app.get("/api/workspace/{slug}/tasks/{task_id}/time")
async def api_list_task_time(request: Request, slug: str, task_id: int):
    ws, err = _load_authed_ws(request, slug)
    resposta = err
    if not resposta:
        resposta = JSONResponse(projects_db.list_time_entries(task_id, ws.id))
    return resposta


@app.post("/api/workspace/{slug}/tasks/{task_id}/time/start")
async def api_start_task_time(request: Request, slug: str, task_id: int):
    ws, err = _load_authed_ws(request, slug)
    resposta = err
    if not resposta:
        try:
            body = await request.json()
        except Exception:
            body = {}
        entry, erro = projects_db.start_time_entry(
            task_id,
            ws.id,
            _current_user_id(request),
            body.get("description", ""),
        )
        if erro:
            resposta = JSONResponse({"erro": erro}, status_code=400)
        else:
            resposta = JSONResponse(entry)
    return resposta


@app.post("/api/workspace/{slug}/tasks/{task_id}/time/stop")
async def api_stop_task_time(request: Request, slug: str, task_id: int):
    ws, err = _load_authed_ws(request, slug)
    resposta = err
    if not resposta:
        entry, erro = projects_db.stop_time_entry(
            task_id, ws.id, _current_user_id(request)
        )
        if erro:
            resposta = JSONResponse({"erro": erro}, status_code=400)
        else:
            resposta = JSONResponse(entry)
    return resposta


@app.get("/api/workspace/{slug}/time/active")
async def api_active_time(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    resposta = err
    if not resposta:
        resposta = JSONResponse(
            projects_db.get_active_time_entry(ws.id, _current_user_id(request)) or {}
        )
    return resposta


def _parametros_timesheet(request: Request, ws, user_id):
    params = request.query_params
    inicio = params.get("start")
    fim = params.get("end")
    alvo_bruto = params.get("user_id")
    alvo = None
    permitido = True
    if alvo_bruto:
        try:
            alvo = int(alvo_bruto)
        except (TypeError, ValueError):
            permitido = False
        if permitido and alvo != user_id and not _is_admin(ws, user_id):
            permitido = False
    return inicio, fim, alvo, permitido


@app.get("/api/workspace/{slug}/time/timesheet")
async def api_timesheet(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    resposta = err
    if not resposta:
        inicio, fim, alvo, permitido = _parametros_timesheet(
            request, ws, _current_user_id(request)
        )
        if not permitido:
            resposta = JSONResponse(
                {"erro": "Você não pode ver o timesheet de outra pessoa."},
                status_code=403,
            )
        else:
            resposta = JSONResponse(
                projects_db.list_timesheet(ws.id, _current_user_id(request), inicio, fim, alvo)
            )
    return resposta


@app.get("/api/workspace/{slug}/time/timesheet.csv")
async def api_timesheet_csv(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    resposta = err
    if not resposta:
        inicio, fim, alvo, permitido = _parametros_timesheet(
            request, ws, _current_user_id(request)
        )
        if not permitido:
            resposta = JSONResponse(
                {"erro": "Você não pode ver o timesheet de outra pessoa."},
                status_code=403,
            )
        else:
            linhas = projects_db.list_timesheet(
                ws.id, _current_user_id(request), inicio, fim, alvo
            )
            buffer = io.StringIO()
            escritor = csv.writer(buffer, delimiter=";", lineterminator="\n")
            escritor.writerow([
                "Data", "Pessoa", "Projeto", "Tarefa", "Descrição", "Horas (decimal)", "Origem"
            ])
            for item in linhas:
                horas = ("%.2f" % (item["duration_seconds"] / 3600)).replace(".", ",")
                escritor.writerow([
                    _csv_safe(formatar_data_br(item["date"])),
                    _csv_safe(item["user_name"]),
                    _csv_safe(item["project_title"]),
                    _csv_safe(item["task_title"]),
                    _csv_safe(item["description"]),
                    horas,
                    _csv_safe(item["source"]),
                ])
            resposta = Response(
                buffer.getvalue(),
                media_type="text/csv; charset=utf-8",
                headers={
                    "Content-Disposition": 'attachment; filename="timesheet.csv"'
                },
            )
    return resposta


@app.post("/api/workspace/{slug}/time/pause")
async def api_pause_time(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    resposta = err
    if not resposta:
        entry, erro = projects_db.pause_time_entry(ws.id, _current_user_id(request))
        if erro:
            resposta = JSONResponse({"erro": erro}, status_code=400)
        else:
            resposta = JSONResponse(entry)
    return resposta


@app.post("/api/workspace/{slug}/time/resume")
async def api_resume_time(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    resposta = err
    if not resposta:
        entry, erro = projects_db.resume_time_entry(ws.id, _current_user_id(request))
        if erro:
            resposta = JSONResponse({"erro": erro}, status_code=400)
        else:
            resposta = JSONResponse(entry)
    return resposta


@app.post("/api/workspace/{slug}/time/idle")
async def api_idle_time(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    resposta = err
    if not resposta:
        try:
            body = await request.json()
        except Exception:
            body = {}
        segundos = body.get("seconds", 0) if isinstance(body, dict) else 0
        entry, erro = projects_db.register_idle_time(
            ws.id, _current_user_id(request), segundos
        )
        if erro:
            resposta = JSONResponse({"erro": erro}, status_code=400)
        else:
            resposta = JSONResponse(entry)
    return resposta


@app.post("/api/workspace/{slug}/tasks/{task_id}/time/manual")
async def api_manual_time(request: Request, slug: str, task_id: int):
    ws, err = _load_authed_ws(request, slug)
    resposta = err
    if not resposta:
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        entry, erro = projects_db.create_manual_time_entry(
            task_id, ws.id, _current_user_id(request), body
        )
        if erro:
            resposta = JSONResponse({"erro": erro}, status_code=400)
        else:
            resposta = JSONResponse(entry)
    return resposta


@app.patch("/api/workspace/{slug}/time/{entry_id}")
async def api_update_time(request: Request, slug: str, entry_id: int):
    ws, err = _load_authed_ws(request, slug)
    resposta = err
    if not resposta:
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        entry, erro = projects_db.update_time_entry(
            entry_id, ws.id, _current_user_id(request), body
        )
        if erro:
            resposta = JSONResponse({"erro": erro}, status_code=400)
        else:
            resposta = JSONResponse(entry)
    return resposta


@app.delete("/api/workspace/{slug}/time/{entry_id}")
async def api_delete_time(request: Request, slug: str, entry_id: int):
    ws, err = _load_authed_ws(request, slug)
    resposta = err
    if not resposta:
        removido = projects_db.delete_time_entry(
            entry_id, ws.id, _current_user_id(request)
        )
        if not removido:
            resposta = JSONResponse(
                {"erro": "Apontamento não encontrado."}, status_code=404
            )
        else:
            resposta = JSONResponse({"ok": True})
    return resposta


# ─── Notificações, automações e filtros salvos ──────────────────────────────


@app.get("/api/workspace/{slug}/notifications")
async def api_list_notifications(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    unread_only = str(request.query_params.get("unread_only", "")).lower() in (
        "1", "true", "yes",
    )
    if user_id:
        projects_db.checar_prazos(ws.id, user_id)
    return JSONResponse(
        projects_db.list_notifications(ws.id, user_id, unread_only=unread_only)
    )


@app.get("/api/workspace/{slug}/notifications/preferences")
async def api_get_notification_preferences(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    resposta = err
    if not resposta:
        resposta = JSONResponse(
            projects_db.get_notification_preferences(ws.id, _current_user_id(request))
        )
    return resposta


@app.put("/api/workspace/{slug}/notifications/preferences")
async def api_save_notification_preferences(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    resposta = err
    if not resposta:
        user_id = _current_user_id(request)
        if not user_id:
            resposta = JSONResponse(
                {"erro": "Faça login para ajustar suas preferências."}, status_code=400
            )
        else:
            try:
                body = await request.json()
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            resposta = JSONResponse(
                projects_db.save_notification_preferences(ws.id, user_id, body)
            )
    return resposta


@app.post("/api/workspace/{slug}/notifications/read-all")
async def api_read_all_notifications(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    resposta = err
    if not resposta:
        total = projects_db.mark_all_notifications_read(
            ws.id, _current_user_id(request)
        )
        resposta = JSONResponse({"ok": True, "updated": total})
    return resposta


@app.post("/api/workspace/{slug}/notifications/{notification_id}/read")
async def api_read_notification(request: Request, slug: str, notification_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    if not projects_db.mark_notification_read(notification_id, ws.id, _current_user_id(request)):
        return JSONResponse({"erro": "Notificação não encontrada."}, status_code=404)
    return JSONResponse({"ok": True})


@app.delete("/api/workspace/{slug}/notifications")
async def api_clear_notifications(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    resposta = err
    if not resposta:
        total = projects_db.clear_notifications(ws.id, _current_user_id(request))
        resposta = JSONResponse({"ok": True, "deleted": total})
    return resposta


@app.delete("/api/workspace/{slug}/notifications/{notification_id}")
async def api_delete_notification(request: Request, slug: str, notification_id: int):
    ws, err = _load_authed_ws(request, slug)
    resposta = err
    if not resposta:
        removido = projects_db.delete_notification(
            notification_id, ws.id, _current_user_id(request)
        )
        if not removido:
            resposta = JSONResponse(
                {"erro": "Notificação não encontrada."}, status_code=404
            )
        else:
            resposta = JSONResponse({"ok": True})
    return resposta


@app.get("/api/workspace/{slug}/projects/{project_id}/automations")
async def api_list_automations(request: Request, slug: str, project_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    return JSONResponse(projects_db.list_automation_rules(project_id, ws.id))


@app.post("/api/workspace/{slug}/projects/{project_id}/automations")
async def api_create_automation(request: Request, slug: str, project_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    if not _can_manage_project(ws, user_id, project_id):
        return JSONResponse({"erro": "Apenas administradores ou gerentes da área podem criar automações."}, status_code=403)
    body = await request.json()
    erro_validacao = projects_db.validate_automation_payload(ws.id, body)
    if erro_validacao:
        return JSONResponse({"erro": erro_validacao}, status_code=400)
    regra = projects_db.create_automation_rule(project_id, ws.id, body)
    if not regra:
        return JSONResponse({"erro": "Dados da automação inválidos."}, status_code=400)
    return JSONResponse(regra)


@app.patch("/api/workspace/{slug}/projects/{project_id}/automations/{rule_id}")
async def api_update_automation(request: Request, slug: str, project_id: int, rule_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    if not _can_manage_project(ws, user_id, project_id):
        return JSONResponse({"erro": "Apenas administradores ou gerentes da área podem editar automações."}, status_code=403)
    body = await request.json()
    erro_validacao = projects_db.validate_automation_payload(ws.id, body, partial=True)
    if erro_validacao:
        return JSONResponse({"erro": erro_validacao}, status_code=400)
    regra = projects_db.update_automation_rule(rule_id, project_id, ws.id, body)
    if not regra:
        return JSONResponse({"erro": "Automação não encontrada."}, status_code=404)
    return JSONResponse(regra)


@app.delete("/api/workspace/{slug}/projects/{project_id}/automations/{rule_id}")
async def api_delete_automation(request: Request, slug: str, project_id: int, rule_id: int):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    user_id = _current_user_id(request)
    if not _can_manage_project(ws, user_id, project_id):
        return JSONResponse({"erro": "Apenas administradores ou gerentes da área podem apagar automações."}, status_code=403)
    if not projects_db.delete_automation_rule(rule_id, project_id, ws.id):
        return JSONResponse({"erro": "Automação não encontrada."}, status_code=404)
    return JSONResponse({"ok": True})


@app.get("/api/workspace/{slug}/filters")
async def api_list_filters(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    return JSONResponse(projects_db.list_saved_filters(ws.id, _current_user_id(request)))


@app.post("/api/workspace/{slug}/filters")
async def api_save_filter(request: Request, slug: str):
    ws, err = _load_authed_ws(request, slug)
    if err:
        return err
    body = await request.json()
    filtro = projects_db.save_filter(
        ws.id, _current_user_id(request), body.get("name", ""), body.get("query") or {}
    )
    if not filtro:
        return JSONResponse({"erro": "Informe um nome e faça login para salvar filtros."}, status_code=400)
    return JSONResponse(filtro)


@app.delete("/api/workspace/{slug}/filters/{filter_id}")
async def api_delete_filter(request: Request, slug: str, filter_id: int):
    ws, err = _load_authed_ws(request, slug)
    resposta = err
    if not resposta:
        user_id = _current_user_id(request)
        apagado = projects_db.delete_saved_filter(filter_id, ws.id, user_id)
        if not apagado:
            resposta = JSONResponse({"erro": "Filtro não encontrado."}, status_code=404)
        else:
            resposta = JSONResponse({"ok": True})
    return resposta
