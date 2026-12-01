'use strict';

// Dados injetados pelo template em <script id="projetos-data">.
const DADOS = JSON.parse(document.getElementById('projetos-data').textContent);
const WS = DADOS.workspace.slug;
const SLOTS = DADOS.slots || [];
const ALL_DAYS = ['Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb', 'Dom'];
const PRIORITY_META = {
  baixa: { label: 'Baixa', color: '#42be65' },
  media: { label: 'Média', color: '#4589ff' },
  alta: { label: 'Alta', color: '#d2a106' },
  urgente: { label: 'Urgente', color: '#ff6b6b' },
};
const SPRINT_LABEL = { planned: 'Planejada', active: 'Ativa', closed: 'Encerrada' };
const ACTION_LABEL = {
  'space.created': 'criou a área',
  'space.updated': 'atualizou a área',
  'space.deleted': 'removeu a área',
  'project.created': 'criou o projeto',
  'project.updated': 'atualizou o projeto',
  'task.created': 'criou a tarefa',
  'task.updated': 'atualizou a tarefa',
  'task.moved': 'moveu a tarefa',
  'task.deleted': 'apagou a tarefa',
  'comment.created': 'comentou em',
  'link.added': 'adicionou um link em',
  'labels.updated': 'alterou etiquetas de',
  'dependency.added': 'adicionou dependência em',
  'sprint.created': 'criou a sprint',
  'sprint.started': 'iniciou a sprint',
  'sprint.closed': 'encerrou a sprint',
  'sprint.updated': 'atualizou a sprint',
  'column.created': 'criou a coluna',
  'column.updated': 'atualizou a coluna',
  'column.deleted': 'removeu a coluna',
};

let SPACES = DADOS.spaces || [];
let PROJECTS = DADOS.projects || [];
let LABELS = DADOS.labels || [];
let PODE_GERENCIAR_LABELS = !!DADOS.pode_gerenciar_labels;
let MEMBERS = DADOS.members || [];
let TEAMS = DADOS.teams || [];
let IS_ADMIN = !!DADOS.is_admin;
let USER = DADOS.user;

let currentProjectId = definirProjetoInicial();
let EDITING_SPACE_ID = null;
let SPACE_MODAL_MEMBERS = [];
let EDITING_PROJECT_ID = null;

let VIEW = 'board';
let BOARD = null;
let BACKLOG = null;
let SPRINTS = [];
let METRICS = null;
let ACTIVITY = [];
let FILTERS = { search: '', assignee: '', label: '', sprint: '', priority: '' };
let SAVED_FILTERS = [];
let NOTIFICATIONS = [];
let SELECTED_TASK_IDS = new Set();
let CALENDAR_CURSOR = new Date();
const COLLAPSED_TREE_TASKS = new Set();
let TREE_ZOOM = 1;
let TIMER_INTERVAL = null;
let GLOBAL_TIMER = null;
let GLOBAL_TIMER_INTERVAL = null;
let NOTIFICATION_POLL_INTERVAL = null;
let NOTIFICATIONS_INITIALIZED = false;
const NOTIFICATION_IDS_SEEN = new Set();
let NOTIFICATION_FILTER = 'all';
let NOTIFICATION_PREFS = { default: 'inapp', types: {} };
const BASE_TITLE = document.title;
const NOTIFICATION_TYPES = [
  ['assignment', 'Atribuições'],
  ['comment', 'Comentários e menções'],
  ['deadline_tomorrow', 'Prazos próximos'],
  ['deadline_overdue', 'Prazos vencidos'],
];
let IDLE_LAST_INTERACTION = Date.now();
let IDLE_WARNING_SHOWN = false;
const IDLE_LIMIT_MS = 15 * 60 * 1000;
let TASK_EDIT = null;
let TASK_CACHE = {};
let draggedTaskId = null;
let dragMoved = false;
let searchTimer = null;
let FILTER_PANEL_ABERTO = false;
let ULTIMO_PROJETO_CARREGADO = null;
const ESPACOS_EXPANDIDOS = new Set();
let SPACE_MEMBERS = [];

function $(id) { return document.getElementById(id); }

async function api(url, opts) {
  try {
    const r = await fetch(url, opts);
    let data = null;
    try { data = await r.json(); } catch (e) { /* resposta sem JSON */ }
    return { ok: r.ok, status: r.status, data };
  } catch (e) {
    return { ok: false, status: 0, data: null };
  }
}
const JSONHDR = { 'Content-Type': 'application/json' };
function base() { return '/api/workspace/' + encodeURIComponent(WS); }

// ─── Projeto inicial: URL → preferência local → escolha explícita ───────────
// Abrir uma área/projeto é apenas navegação: nunca cria vínculo de membro.

function mainApp() { return document.querySelector('.main-app'); }

function projetoStorageKey() {
  let uid = 'anon';
  if (USER && USER.id) uid = String(USER.id);
  return 'parahysas:projeto:' + WS + ':' + uid;
}

function projetoExiste(id) {
  let existe = false;
  if (id) {
    const encontrado = PROJECTS.find(p => p.id === id);
    existe = !!encontrado;
  }
  return existe;
}

function salvarPreferenciaProjeto(id) {
  try {
    if (id) {
      localStorage.setItem(projetoStorageKey(), String(id));
    } else {
      localStorage.removeItem(projetoStorageKey());
    }
  } catch (e) {
    // Armazenamento indisponível: a navegação continua funcionando.
  }
}

function preferenciaProjetoSalva() {
  let id = null;
  try {
    const raw = localStorage.getItem(projetoStorageKey());
    if (raw) id = Number(raw);
  } catch (e) {
    // Armazenamento indisponível: segue sem preferência salva.
  }
  if (!projetoExiste(id)) id = null;
  return id;
}

function definirProjetoInicial() {
  let id = null;
  if (DADOS && Number.isInteger(DADOS.initial_project_id)) {
    id = DADOS.initial_project_id;
  }
  if (!projetoExiste(id)) {
    id = preferenciaProjetoSalva();
  }
  if (!projetoExiste(id)) {
    id = null;
  }
  return id;
}

function atualizarUrlProjeto(id) {
  if (window.history && window.history.replaceState) {
    const url = new URL(window.location.href);
    if (id) {
      url.searchParams.set('projeto', String(id));
    } else {
      url.searchParams.delete('projeto');
    }
    window.history.replaceState(null, '', url.pathname + url.search + url.hash);
  }
}

function mostrarSecoesProjeto() {
  const escolha = $('view-escolha-area');
  const escolhaProjeto = $('view-escolha-projeto');
  if (escolha) escolha.hidden = true;
  if (escolhaProjeto) escolhaProjeto.hidden = true;
  ['board', 'list', 'tree', 'calendar', 'backlog', 'sprints', 'metrics', 'activity'].forEach(v => {
    const secao = $('view-' + v);
    if (secao) secao.hidden = (v !== VIEW);
  });
}

function selecionarProjeto(id) {
  const projeto = PROJECTS.find(p => p.id === id);
  if (projeto) {
    if (currentProjectId !== id || ULTIMO_PROJETO_CARREGADO !== id) {
      currentProjectId = id;
      ULTIMO_PROJETO_CARREGADO = null;
      SELECTED_TASK_IDS.clear();
      salvarPreferenciaProjeto(id);
      atualizarUrlProjeto(id);
      if (projeto.space_id) {
        ESPACOS_EXPANDIDOS.add(String(projeto.space_id));
      }
      const app = mainApp();
      if (app) app.classList.remove('sem-projeto');
      mostrarSecoesProjeto();
      renderSpacesSidebar();
      renderProjectHeader();
      carregarProjeto();
    }
  } else {
    toast('Projeto não encontrado.', true);
  }
}

function telaInicial() {
  const area = areaDoUsuario();
  if (area) {
    renderTelaEscolhaProjetos(area);
  } else {
    renderTelaEscolhaArea();
  }
}

function verProjetos() {
  const area = areaAtual();
  currentProjectId = null;
  ULTIMO_PROJETO_CARREGADO = null;
  BOARD = null;
  salvarPreferenciaProjeto(null);
  atualizarUrlProjeto(null);
  ESPACOS_EXPANDIDOS.clear();
  renderSpacesSidebar();
  renderProjectHeader();
  if (area) {
    renderTelaEscolhaProjetos(area);
  } else {
    telaInicial();
  }
}

function toIsoDate(d) {
  if (!d) return null;
  return String(d).slice(0, 10);
}
const ICON_PATHS = {
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
  plus: '<line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/>',
  grip: '<line x1="9" y1="5" x2="9" y2="19"/><line x1="15" y1="5" x2="15" y2="19"/>',
  trash: '<path d="M3 6h18"/><path d="M8 6V4h8v2"/><path d="M19 6l-1 14H6L5 6"/><line x1="10" y1="11" x2="10" y2="17"/><line x1="14" y1="11" x2="14" y2="17"/>',
  calendar: '<rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/>',
  link: '<path d="M10 13a5 5 0 0 0 7.07 0l2-2a5 5 0 0 0-7.07-7.07l-1 1"/><path d="M14 11a5 5 0 0 0-7.07 0l-2 2a5 5 0 0 0 7.07 7.07l1-1"/>',
  message: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
  check: '<polyline points="9 11 12 14 22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/>',
  x: '<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>',
  arrowRight: '<line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/>',
  chevronRight: '<polyline points="9 18 15 12 9 6"/>',
  chevronDown: '<polyline points="6 9 12 15 18 9"/>',
  users: '<path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
  inbox: '<polyline points="22 12 16 12 14 15 10 15 8 12 2 12"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/>',
  flag: '<path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/><line x1="4" y1="22" x2="4" y2="15"/>',
  zap: '<polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/>',
  activity: '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
  chart: '<line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/>'
};

function svgIcon(name, size) {
  const caminho = ICON_PATHS[name] || '';
  const lado = size || 14;
  return '<svg class="svg-icon" width="' + lado + '" height="' + lado + '" viewBox="0 0 24 24" aria-hidden="true">' + caminho + '</svg>';
}

function spaceById(id) { return SPACES.find(s => s.id === id) || null; }
function currentProject() { return PROJECTS.find(p => p.id === currentProjectId) || null; }
function memberById(id) { return MEMBERS.find(m => m.id === id) || null; }
function teamById(id) { return TEAMS.find(t => t.id === id) || null; }
function sprintById(id) { return SPRINTS.find(s => s.id === id) || null; }

// ─── Sidebar: Áreas & Projetos ──────────────────────────────────────────────

function agruparProjetosPorEspaco() {
  const grupos = { semEspaco: [] };
  PROJECTS.forEach(p => {
    const chave = p.space_id ? String(p.space_id) : 'semEspaco';
    if (!grupos[chave]) grupos[chave] = [];
    grupos[chave].push(p);
  });
  return grupos;
}

function renderProjetoLink(p) {
  const ativo = p.id === currentProjectId ? ' active' : '';
  const cor = p.color || '#3ddbd9';
  return '<button type="button" class="project-link' + ativo + '" data-select-proj="' + p.id + '">' +
    '<span class="project-dot" style="background:' + esc(cor) + '"></span>' +
    '<span class="project-link-name">' + esc(p.name) + '</span>' +
    '<span class="project-link-count">' + (p.task_count || 0) + '</span>' +
  '</button>';
}

function renderAcoesEspaco(spaceId) {
  let acoes = '';
  if (IS_ADMIN) {
    acoes = '<span class="space-actions">' +
      '<button type="button" class="sidebar-add-btn" data-add-proj-space="' + spaceId + '" title="Novo projeto nesta área" aria-label="Novo projeto nesta área">' + svgIcon('plus', 14) + '</button>' +
      '<button type="button" class="sidebar-add-btn" data-edit-space="' + spaceId + '" title="Editar área" aria-label="Editar área">' + svgIcon('settings', 14) + '</button>' +
    '</span>';
  }
  return acoes;
}

function renderIconeEspaco(espaco) {
  const icone = espaco && espaco.icon ? String(espaco.icon).trim() : '';
  let html;
  if (icone && ICON_PATHS[icone]) {
    html = svgIcon(icone, 14);
  } else if (icone) {
    html = esc(icone);
  } else {
    html = svgIcon('folder', 14);
  }
  return html;
}

function renderVazioEspaco(spaceId, texto) {
  let acao = '';
  if (IS_ADMIN) {
    acao = '<button type="button" class="btn btn-sm" data-empty-add-proj="' + spaceId + '">' +
      svgIcon('plus', 12) + ' Criar projeto</button>';
  }
  return '<div class="space-empty">' + texto + acao + '</div>';
}

function renderEspacoSidebar(espaco, projetos) {
  const chave = String(espaco.id);
  const recolhido = !ESPACOS_EXPANDIDOS.has(chave);
  const cor = espaco.color || 'var(--dim)';
  const ativo = projetos.some(p => p.id === currentProjectId) ? ' active' : '';
  const seta = '<span class="space-caret">' + svgIcon(recolhido ? 'chevronRight' : 'chevronDown', 14) + '</span>';
  let lista = renderVazioEspaco(espaco.id, 'Nenhum projeto nesta área.');
  if (recolhido) {
    lista = '';
  } else if (projetos.length) {
    lista = projetos.map(renderProjetoLink).join('');
  }
  return '<div class="space-item">' +
    '<div class="space-header' + ativo + '" data-toggle-space="' + esc(chave) + '" role="button" tabindex="0" aria-expanded="' + (recolhido ? 'false' : 'true') + '">' +
      seta +
      '<span class="space-icon" style="color:' + esc(cor) + '">' + renderIconeEspaco(espaco) + '</span>' +
      '<span class="space-name">' + esc(espaco.name) + '</span>' +
      renderAcoesEspaco(espaco.id) +
    '</div>' +
    '<div class="space-projects"' + (recolhido ? ' hidden' : '') + '>' + lista + '</div>' +
  '</div>';
}

function renderGeralSidebar(projetos) {
  const recolhido = !ESPACOS_EXPANDIDOS.has('geral');
  const ativo = projetos.some(p => p.id === currentProjectId) ? ' active' : '';
  const seta = '<span class="space-caret">' + svgIcon(recolhido ? 'chevronRight' : 'chevronDown', 14) + '</span>';
  let lista = renderVazioEspaco('', 'Nenhum projeto geral.');
  if (recolhido) {
    lista = '';
  } else if (projetos.length) {
    lista = projetos.map(renderProjetoLink).join('');
  }
  return '<div class="space-item">' +
    '<div class="space-header' + ativo + '" data-toggle-space="geral" role="button" tabindex="0" aria-expanded="' + (recolhido ? 'false' : 'true') + '">' +
      seta +
      '<span class="space-icon">' + svgIcon('folder', 14) + '</span>' +
      '<span class="space-name">Geral</span>' +
      renderAcoesEspaco('') +
    '</div>' +
    '<div class="space-projects"' + (recolhido ? ' hidden' : '') + '>' + lista + '</div>' +
  '</div>';
}

function renderSidebarVazia() {
  let acao = '<span class="sidebar-empty-hint">Peça a um administrador para criar a primeira área.</span>';
  if (IS_ADMIN) {
    acao = '<button type="button" class="btn btn-sm" data-empty-create-space>' + svgIcon('plus', 12) + ' Criar área</button>';
  }
  return '<div class="sidebar-empty">' +
    svgIcon('folder', 22) +
    '<p>Nenhuma área ou projeto ainda.</p>' +
    acao +
  '</div>';
}

function renderSpacesSidebar() {
  const container = $('spacesTree');
  const selSpace = $('projectSpaceSelect');
  if (container) {
    if (selSpace) {
      selSpace.innerHTML = '<option value="">Sem área (Geral)</option>' +
        SPACES.map(s => '<option value="' + s.id + '">' + esc(s.name) + '</option>').join('');
    }

    const grupos = agruparProjetosPorEspaco();
    let html = '';
    SPACES.forEach(s => { html += renderEspacoSidebar(s, grupos[String(s.id)] || []); });
    if (grupos.semEspaco.length) html += renderGeralSidebar(grupos.semEspaco);
    if (!SPACES.length && !PROJECTS.length) html = renderSidebarVazia();
    container.innerHTML = html;
  }
}

function alternarEspacoSidebar(chave) {
  if (ESPACOS_EXPANDIDOS.has(chave)) {
    ESPACOS_EXPANDIDOS.delete(chave);
  } else {
    ESPACOS_EXPANDIDOS.add(chave);
  }
  renderSpacesSidebar();
}

function renderProjectHeader() {
  const p = currentProject();
  const breadcrumbs = $('topbarBreadcrumbs');
  const taskButtons = ['btnTopNewTask', 'btnListNewTask', 'btnCalendarNewTask'];
  const ver = $('btnVerProjetos');
  if (!p) {
    $('currentContextTitle').textContent = 'Selecione um projeto';
    breadcrumbs.textContent = '';
    breadcrumbs.hidden = true;
    taskButtons.forEach(id => {
      const button = $(id);
      if (button) button.hidden = true;
    });
    if (ver) ver.hidden = true;
    return;
  }
  if (ver) ver.hidden = !areaAtual();
  taskButtons.forEach(id => {
    const button = $(id);
    if (button) button.hidden = false;
  });
  const sp = p.space_id ? spaceById(p.space_id) : null;
  $('currentContextTitle').textContent = p.name;
  const label = $('btnEditContextLabel');
  if (label) label.textContent = 'Configurar';
  if (sp) {
    breadcrumbs.textContent = sp.name;
    breadcrumbs.hidden = false;
  } else {
    breadcrumbs.textContent = '';
    breadcrumbs.hidden = true;
  }
}

// ─── Modal de Área ─────────────────────────────────────────────────────────

let SPACE_PICKER_SELECTED = new Set();
let SPACE_PICKER_QUERY = '';

function renderSpaceMemberPicker() {
  const list = $('spaceMemberPickerList');
  const count = $('spaceMemberPickerCount');
  const addMemberBtn = $('spaceMemberAddAsMember');
  const addManagerBtn = $('spaceMemberAddAsManager');
  if (!list || !count) return;
  const ids = new Set(SPACE_MODAL_MEMBERS.map(m => m.member_id));
  const q = SPACE_PICKER_QUERY.trim().toLowerCase();
  const disponiveis = MEMBERS.filter(m => {
    let ok = !ids.has(m.id);
    if (ok && q) {
      ok = (m.name || '').toLowerCase().includes(q);
    }
    return ok;
  });
  if (disponiveis.length) {
    list.innerHTML = disponiveis.map(m => {
      let checked = '';
      if (SPACE_PICKER_SELECTED.has(m.id)) checked = ' checked';
      return '<label class="member-picker-item">' +
        '<input type="checkbox" data-space-pick="' + m.id + '"' + checked + '>' +
        '<span>' + esc(m.name) + '</span>' +
      '</label>';
    }).join('');
  } else {
    let msg = 'Todas as pessoas já foram adicionadas.';
    if (q) msg = 'Nenhuma pessoa encontrada para essa busca.';
    list.innerHTML = '<div class="member-picker-empty">' + msg + '</div>';
  }
  count.textContent = SPACE_PICKER_SELECTED.size + ' selecionada(s)';
  const disabled = SPACE_PICKER_SELECTED.size === 0;
  if (addMemberBtn) addMemberBtn.disabled = disabled;
  if (addManagerBtn) addManagerBtn.disabled = disabled;
}

function renderSpaceModalMembers() {
  const list = $('spaceMemberPendingList');
  if (!list) return;
  if (SPACE_MODAL_MEMBERS.length) {
    list.innerHTML = SPACE_MODAL_MEMBERS.map(m => {
      const nome = m.name || (MEMBERS.find(x => x.id === m.member_id) || {}).name || 'Membro';
      let role = 'member';
      if (m.role === 'manager') role = 'manager';
      let selMember = ' selected';
      let selManager = '';
      if (role === 'manager') { selMember = ''; selManager = ' selected'; }
      return '<div class="space-member-row">' +
        '<span style="font-size:13px;">' + esc(nome) + '</span>' +
        '<span style="flex:1"></span>' +
        '<select class="input" data-space-modal-role="' + m.member_id + '" style="width:auto;min-width:120px;padding:4px 8px;font-size:12px;">' +
          '<option value="member"' + selMember + '>Membro</option>' +
          '<option value="manager"' + selManager + '>Gerente</option>' +
        '</select>' +
        '<button type="button" class="btn btn-sm btn-danger" data-space-modal-remove="' + m.member_id + '">Remover</button>' +
      '</div>';
    }).join('');
  } else {
    list.innerHTML = '<div class="empty" style="padding:12px;">Nenhuma pessoa adicionada.</div>';
  }
  renderSpaceMemberPicker();
}

async function carregarMembrosEspacoModal(spaceId) {
  if (!spaceId) { SPACE_MODAL_MEMBERS = []; renderSpaceModalMembers(); return; }
  const r = await api(base() + '/spaces/' + spaceId + '/members');
  SPACE_MODAL_MEMBERS = r.ok && Array.isArray(r.data) ? r.data.map(m => ({
    member_id: m.member_id, name: m.name, role: m.role === 'manager' ? 'manager' : 'member'
  })) : [];
  renderSpaceModalMembers();
}

function openCreateSpaceModal() {
  EDITING_SPACE_ID = null;
  SPACE_MODAL_MEMBERS = [];
  SPACE_PICKER_SELECTED = new Set();
  SPACE_PICKER_QUERY = '';
  const search = $('spaceMemberPickerSearch');
  if (search) search.value = '';
  $('spaceModalTitle').textContent = 'Nova Área';
  $('spaceName').value = '';
  $('spaceDescription').value = '';
  $('spaceColor').value = '#3ddbd9';
  $('spaceDelete').hidden = true;
  $('spaceOverlay').hidden = false;
  renderSpaceModalMembers();
  $('spaceName').focus();
}

async function openEditSpaceModal(spaceId) {
  const s = spaceById(spaceId);
  if (!s) return;
  EDITING_SPACE_ID = spaceId;
  SPACE_PICKER_SELECTED = new Set();
  SPACE_PICKER_QUERY = '';
  const search = $('spaceMemberPickerSearch');
  if (search) search.value = '';
  $('spaceModalTitle').textContent = 'Editar Área';
  $('spaceName').value = s.name || '';
  $('spaceDescription').value = s.description || '';
  $('spaceColor').value = s.color || '#3ddbd9';
  $('spaceDelete').hidden = false;
  $('spaceOverlay').hidden = false;
  await carregarMembrosEspacoModal(spaceId);
  $('spaceName').focus();
}

async function salvarEspaco() {
  const nome = $('spaceName').value.trim();
  if (!nome) { toast('O nome da área é obrigatório.', true); return; }
  const payload = {
    name: nome,
    description: $('spaceDescription').value.trim(),
    icon: 'folder',
    color: $('spaceColor').value,
  };

  if (EDITING_SPACE_ID) {
    const r = await api(base() + '/spaces/' + EDITING_SPACE_ID, {
      method: 'PATCH', headers: JSONHDR, body: JSON.stringify(payload),
    });
    if (!r.ok) { toast((r.data && r.data.erro) || 'Falha ao atualizar área.', true); return; }
    // sincroniza membros (add/update/remove) via API
    const atuais = await api(base() + '/spaces/' + EDITING_SPACE_ID + '/members');
    const atuaisArr = atuais.ok && Array.isArray(atuais.data) ? atuais.data : [];
    const atuaisIds = new Set(atuaisArr.map(m => m.member_id));
    const desejadosIds = new Set(SPACE_MODAL_MEMBERS.map(m => m.member_id));
    for (const m of SPACE_MODAL_MEMBERS) {
      await api(base() + '/spaces/' + EDITING_SPACE_ID + '/members', {
        method: 'POST', headers: JSONHDR,
        body: JSON.stringify({ member_id: m.member_id, role: m.role === 'manager' ? 'manager' : 'member' }),
      });
    }
    for (const m of atuaisArr) {
      if (!desejadosIds.has(m.member_id)) {
        await api(base() + '/spaces/' + EDITING_SPACE_ID + '/members/' + m.member_id, { method: 'DELETE' });
      }
    }
    const atualizado = await api(base() + '/spaces/' + EDITING_SPACE_ID);
    const idx = SPACES.findIndex(s => s.id === EDITING_SPACE_ID);
    if (idx >= 0) SPACES[idx] = atualizado.ok ? atualizado.data : r.data;
    toast('Área atualizada.');
  } else {
    payload.members = SPACE_MODAL_MEMBERS.map(m => ({ member_id: m.member_id, role: m.role === 'manager' ? 'manager' : 'member' }));
    const r = await api(base() + '/spaces', {
      method: 'POST', headers: JSONHDR, body: JSON.stringify(payload),
    });
    if (!r.ok) { toast((r.data && r.data.erro) || 'Falha ao criar área.', true); return; }
    SPACES.push(r.data);
    toast('Área criada.');
  }

  $('spaceOverlay').hidden = true;
  renderSpacesSidebar();
  renderProjectHeader();
}

function apagarEspaco() {
  if (EDITING_SPACE_ID) {
    const id = EDITING_SPACE_ID;
    confirmarAcao('Apagar esta área? Os projetos vinculados a ela serão movidos para Geral.', async () => {
      const r = await api(base() + '/spaces/' + id, { method: 'DELETE' });
      if (!r.ok) {
        toast((r.data && r.data.erro) || 'Falha ao apagar área.', true);
      } else {
        SPACES = SPACES.filter(s => s.id !== id);
        PROJECTS.forEach(p => { if (p.space_id === id) p.space_id = null; });
        $('spaceOverlay').hidden = true;
        toast('Área apagada.');
        renderSpacesSidebar();
        renderProjectHeader();
        carregarPessoasProjeto();
      }
    });
  }
}

// ─── Modal de Projeto ──────────────────────────────────────────────────────

function openCreateProjectModal(preSelectedSpaceId) {
  EDITING_PROJECT_ID = null;
  $('projectModalTitle').textContent = 'Novo Projeto';
  $('projectName').value = '';
  $('projectDescription').value = '';
  $('projectColor').value = '#3ddbd9';
  if ($('projectSpaceSelect')) {
    $('projectSpaceSelect').value = preSelectedSpaceId != null ? String(preSelectedSpaceId) : '';
  }
  $('projectDelete').hidden = true;
  $('projectOverlay').hidden = false;
  $('projectName').focus();
}

function openEditProjectModal() {
  const p = currentProject();
  if (!p) return;
  EDITING_PROJECT_ID = p.id;
  $('projectModalTitle').textContent = 'Configurar Projeto';
  $('projectName').value = p.name || '';
  $('projectDescription').value = p.description || '';
  $('projectColor').value = p.color || '#3ddbd9';
  if ($('projectSpaceSelect')) {
    $('projectSpaceSelect').value = p.space_id != null ? String(p.space_id) : '';
  }
  $('projectDelete').hidden = false;
  $('projectOverlay').hidden = false;
  $('projectName').focus();
}

async function salvarProjeto() {
  const nome = $('projectName').value.trim();
  if (!nome) { toast('O nome do projeto é obrigatório.', true); return; }
  const spaceIdVal = $('projectSpaceSelect') ? $('projectSpaceSelect').value : '';
  const payload = {
    name: nome,
    description: $('projectDescription').value.trim(),
    color: $('projectColor').value,
    space_id: spaceIdVal ? Number(spaceIdVal) : null,
  };

  let selecionadoAgora = false;
  if (EDITING_PROJECT_ID) {
    const r = await api(base() + '/projects/' + EDITING_PROJECT_ID, {
      method: 'PATCH', headers: JSONHDR, body: JSON.stringify(payload),
    });
    if (!r.ok) { toast((r.data && r.data.erro) || 'Falha ao atualizar projeto.', true); return; }
    const idx = PROJECTS.findIndex(p => p.id === EDITING_PROJECT_ID);
    if (idx >= 0) PROJECTS[idx] = Object.assign(PROJECTS[idx], r.data);
    toast('Projeto atualizado.');
  } else {
    const r = await api(base() + '/projects', {
      method: 'POST', headers: JSONHDR, body: JSON.stringify(payload),
    });
    if (!r.ok) { toast((r.data && r.data.erro) || 'Falha ao criar projeto.', true); return; }
    PROJECTS.push(r.data);
    selecionadoAgora = true;
    toast('Projeto criado.');
  }

  $('projectOverlay').hidden = true;
  if (selecionadoAgora) {
    selecionarProjeto(PROJECTS[PROJECTS.length - 1].id);
  } else {
    renderSpacesSidebar();
    renderProjectHeader();
    carregarProjeto();
  }
}

function apagarProjeto() {
  if (EDITING_PROJECT_ID) {
    const id = EDITING_PROJECT_ID;
    confirmarAcao('Apagar este projeto e todas as suas tarefas?', async () => {
      const r = await api(base() + '/projects/' + id, { method: 'DELETE' });
      if (!r.ok) {
        toast((r.data && r.data.erro) || 'Falha ao apagar projeto.', true);
      } else {
        PROJECTS = PROJECTS.filter(p => p.id !== id);
        currentProjectId = null;
        ULTIMO_PROJETO_CARREGADO = null;
        salvarPreferenciaProjeto(null);
        atualizarUrlProjeto(null);
        $('projectOverlay').hidden = true;
        toast('Projeto apagado.');
        renderSpacesSidebar();
        renderProjectHeader();
        telaInicial();
      }
    });
  }
}

// ─── Carregamento e Visões do Projeto ──────────────────────────────────────

function filtrosAtivos() {
  let total = 0;
  if (FILTERS.search) total += 1;
  if (FILTERS.assignee) total += 1;
  if (FILTERS.label) total += 1;
  if (FILTERS.sprint) total += 1;
  if (FILTERS.priority) total += 1;
  return total;
}

function sincronizarPainelFiltros() {
  const painel = $('filterPanel');
  const botao = $('btnToggleFilters');
  const largo = window.matchMedia('(min-width: 1200px)').matches;
  if (painel) painel.hidden = !largo && !FILTER_PANEL_ABERTO;
  if (botao) {
    botao.hidden = largo;
    botao.setAttribute('aria-expanded', FILTER_PANEL_ABERTO ? 'true' : 'false');
  }
}

function filtrosStorageKey() {
  let pid = 'none';
  if (currentProjectId) pid = String(currentProjectId);
  return 'parahysas:filtros:' + WS + ':' + pid;
}

function salvarFiltrosLocais() {
  if (!currentProjectId) return;
  try {
    localStorage.setItem(filtrosStorageKey(), JSON.stringify(FILTERS));
  } catch (e) {}
}

function carregarFiltrosLocais() {
  if (!currentProjectId) return;
  try {
    const raw = localStorage.getItem(filtrosStorageKey());
    if (!raw) return;
    const data = JSON.parse(raw);
    if (!data || typeof data !== 'object') return;
    ['search', 'assignee', 'label', 'sprint', 'priority'].forEach(k => {
      if (typeof data[k] === 'string') FILTERS[k] = data[k];
    });
  } catch (e) {}
}

function sincronizarInputsFiltros() {
  if ($('filterSearch')) $('filterSearch').value = FILTERS.search || '';
  if ($('filterAssignee')) $('filterAssignee').value = FILTERS.assignee || '';
  if ($('filterLabel')) $('filterLabel').value = FILTERS.label || '';
  if ($('filterSprint')) $('filterSprint').value = FILTERS.sprint || '';
  if ($('filterPriority')) $('filterPriority').value = FILTERS.priority || '';
}

function renderActiveFilterChips() {
  const container = $('activeFilterChips');
  if (!container) return;
  const chips = [];
  if (FILTERS.search) chips.push({ key: 'search', label: 'Busca: ' + FILTERS.search });
  if (FILTERS.assignee) {
    let nome = FILTERS.assignee;
    if (FILTERS.assignee === 'none') nome = 'Sem responsável';
    else {
      const partes = FILTERS.assignee.split(':');
      const tipo = partes[0];
      const id = Number(partes[1]);
      if (tipo === 'member') {
        const m = MEMBERS.find(x => x.id === id);
        if (m) nome = m.name;
      } else if (tipo === 'team') {
        const t = TEAMS.find(x => x.id === id);
        if (t) nome = t.name;
      }
    }
    chips.push({ key: 'assignee', label: 'Responsável: ' + nome });
  }
  if (FILTERS.priority) {
    const labels = { urgente: 'Urgente', alta: 'Alta', media: 'Média', baixa: 'Baixa' };
    chips.push({ key: 'priority', label: 'Prioridade: ' + (labels[FILTERS.priority] || FILTERS.priority) });
  }
  if (FILTERS.sprint) {
    let nome = FILTERS.sprint;
    if (FILTERS.sprint === 'none') nome = 'Sem sprint';
    else {
      const s = SPRINTS.find(x => String(x.id) === String(FILTERS.sprint));
      if (s) nome = s.name;
    }
    chips.push({ key: 'sprint', label: 'Sprint: ' + nome });
  }
  if (FILTERS.label) {
    const l = LABELS.find(x => String(x.id) === String(FILTERS.label));
    chips.push({ key: 'label', label: 'Etiqueta: ' + (l ? l.name : FILTERS.label) });
  }

  if (!chips.length) {
    container.hidden = true;
    container.innerHTML = '';
    return;
  }
  container.hidden = false;
  container.innerHTML = chips.map(c =>
    '<span class="active-filter-chip">' + esc(c.label) +
      '<button type="button" data-clear-filter="' + esc(c.key) + '" aria-label="Remover filtro">×</button>' +
    '</span>'
  ).join('');
}

function atualizarFiltrosUI() {
  const total = filtrosAtivos();
  const contador = $('filterCount');
  const limpar = $('filterClear');
  if (contador) {
    contador.textContent = total ? String(total) : '';
    contador.hidden = total === 0;
  }
  if (limpar) limpar.hidden = total === 0;
  renderActiveFilterChips();
  const btnMyTasks = $('btnMyTasks');
  if (btnMyTasks) {
    let ativo = false;
    if (USER && Array.isArray(MEMBERS)) {
      const meu = MEMBERS.find(m => m.user_id === USER.id);
      if (meu && FILTERS.assignee === 'member:' + meu.id) ativo = true;
    }
    btnMyTasks.classList.toggle('active', ativo);
    btnMyTasks.setAttribute('aria-pressed', ativo ? 'true' : 'false');
  }
  salvarFiltrosLocais();
  sincronizarPainelFiltros();
}

function limparFiltros() {
  FILTERS = { search: '', assignee: '', label: '', sprint: '', priority: '' };
  if ($('filterSearch')) $('filterSearch').value = '';
  if ($('filterAssignee')) $('filterAssignee').value = '';
  if ($('filterLabel')) $('filterLabel').value = '';
  if ($('filterSprint')) $('filterSprint').value = '';
  if ($('filterPriority')) $('filterPriority').value = '';
  atualizarFiltrosUI();
  carregarProjeto();
}

function atualizarFiltroSalvoUI() {
  const select = $('savedFilters');
  if (!select) return;
  const atual = select.value;
  let html = '<option value="">Filtros salvos</option>';
  html += SAVED_FILTERS.map(filtro => '<option value="' + filtro.id + '">' + esc(filtro.name) + '</option>').join('');
  select.innerHTML = html;
  if (SAVED_FILTERS.some(f => String(f.id) === String(atual))) select.value = atual;
  const del = $('btnDeleteSavedFilter');
  if (del) del.hidden = !select.value;
}

async function carregarFiltrosSalvos() {
  if (!USER) return;
  const r = await api(base() + '/filters');
  if (r.ok && Array.isArray(r.data)) {
    SAVED_FILTERS = r.data;
    atualizarFiltroSalvoUI();
  }
}

function aplicarFiltroSalvo(id) {
  const filtro = SAVED_FILTERS.find(item => item.id === Number(id));
  if (!filtro) return;
  const query = filtro.query || {};
  FILTERS = {
    search: query.search || '',
    assignee: query.assignee || '',
    label: query.label || '',
    sprint: query.sprint || '',
    priority: query.priority || '',
  };
  const campos = {
    filterSearch: FILTERS.search,
    filterAssignee: FILTERS.assignee,
    filterLabel: FILTERS.label,
    filterSprint: FILTERS.sprint,
    filterPriority: FILTERS.priority,
  };
  Object.keys(campos).forEach(chave => {
    const campo = $(chave);
    if (campo) campo.value = campos[chave];
  });
  atualizarFiltrosUI();
  carregarProjeto();
}

function iniciarSalvarFiltro() {
  const wrap = $('filterSaveWrap');
  const input = $('filterName');
  if (wrap) wrap.hidden = false;
  if (input) {
    input.value = '';
    input.focus();
  }
}

async function salvarFiltroAtual() {
  const input = $('filterName');
  const confirmar = $('btnConfirmSaveFilter');
  const nome = input ? input.value.trim() : '';
  if (!nome) {
    toast('Informe um nome para o filtro.', true);
  } else {
    const r = await api(base() + '/filters', {
      method: 'POST', headers: JSONHDR,
      body: JSON.stringify({ name: nome, query: FILTERS }),
    });
    if (!r.ok) {
      toast((r.data && r.data.erro) || 'Falha ao salvar filtro.', true);
    } else {
      const existente = SAVED_FILTERS.findIndex(item => item.id === r.data.id);
      if (existente >= 0) SAVED_FILTERS[existente] = r.data;
      else SAVED_FILTERS.push(r.data);
      atualizarFiltroSalvoUI();
      const wrap = $('filterSaveWrap');
      if (wrap) wrap.hidden = true;
      toast('Filtro salvo.');
    }
  }
}

function iconeNotificacao(tipo) {
  let icone = '🔔';
  if (tipo === 'assignment') icone = '📌';
  else if (tipo === 'comment') icone = '💬';
  else if (tipo === 'deadline_tomorrow') icone = '📅';
  else if (tipo === 'deadline_overdue') icone = '⏰';
  return icone;
}

function renderNotificacoes() {
  const lista = $('notificationList');
  const contador = $('notificationCount');
  if (lista && contador) {
    const naoLidas = NOTIFICATIONS.filter(item => !item.read).length;
    contador.hidden = naoLidas === 0;
    if (naoLidas > 0) {
      contador.textContent = String(naoLidas);
      document.title = '(' + naoLidas + ') ' + BASE_TITLE;
    } else {
      contador.textContent = '';
      document.title = BASE_TITLE;
    }
    document.querySelectorAll('[data-notification-filter]').forEach(botao => {
      const ativo = botao.dataset.notificationFilter === NOTIFICATION_FILTER;
      botao.classList.toggle('active', ativo);
    });

    let visiveis = NOTIFICATIONS;
    if (NOTIFICATION_FILTER === 'unread') {
      visiveis = NOTIFICATIONS.filter(item => !item.read);
    }
    let conteudo = '<div class="empty">Nenhuma notificação por aqui.</div>';
    if (NOTIFICATION_FILTER === 'unread' && !visiveis.length) {
      conteudo = '<div class="empty">Nenhuma notificação não lida.</div>';
    }
    if (visiveis.length) {
      conteudo = visiveis.map(item => {
        const payload = item.payload || {};
        const mensagem = payload.message || payload.title || 'Atualização em um projeto.';
        const partes = [];
        if (payload.actor) partes.push(esc(payload.actor));
        if (payload.project_title) partes.push(esc(payload.project_title));
        let meta = '';
        if (partes.length) meta = '<span class="notification-meta">' + partes.join(' · ') + '</span>';
        let classeItem = 'notification-item';
        if (!item.read) classeItem += ' unread';
        return '<button type="button" class="' + classeItem +
          '" data-notification-id="' + item.id + '">' +
          '<span class="notification-icone">' + iconeNotificacao(item.type) + '</span>' +
          '<span class="notification-corpo">' + esc(mensagem) + meta +
          '<small>' + fmtDataHora(item.created_at) + '</small></span>' +
          '</button>';
      }).join('');
    }
    lista.innerHTML = conteudo;
  }
}

async function carregarNotificacoes(mostrarPopup) {
  if (USER) {
    let url = base() + '/notifications';
    if (NOTIFICATION_FILTER === 'unread') url += '?unread_only=1';
    const r = await api(url);
    if (r.ok && Array.isArray(r.data)) {
      const novas = [];
      r.data.forEach(item => {
        if (!NOTIFICATION_IDS_SEEN.has(item.id)) {
          NOTIFICATION_IDS_SEEN.add(item.id);
          if (NOTIFICATIONS_INITIALIZED && !item.read) novas.push(item);
        }
      });
      NOTIFICATIONS = r.data;
      renderNotificacoes();
      if (mostrarPopup && novas.length) {
        const ultima = novas[0];
        const payload = ultima.payload || {};
        const mensagem = payload.message || payload.title || 'Você recebeu uma nova notificação.';
        window.setTimeout(() => toast('🔔 ' + mensagem), 1800);
      }
      NOTIFICATIONS_INITIALIZED = true;
    }
  }
}

function abrirDestinoNotificacao(payload) {
  let destino = '';
  if (payload && payload.task_id) destino = 'task';
  else if (payload && payload.project_id) destino = 'project';
  else if (payload && payload.team_id) destino = 'team';

  if (destino === 'task') {
    abrirTarefa(Number(payload.task_id));
  } else if (destino === 'project') {
    selecionarProjeto(Number(payload.project_id));
  } else if (destino === 'team') {
    window.location.href = '/workspace/' + encodeURIComponent(WS) + '/escala';
  } else {
    toast('Esta notificação não tem um destino disponível.', true);
  }
}

async function abrirNotificacao(item) {
  if (item) {
    const r = await api(
      base() + '/notifications/' + item.id + '/read', { method: 'POST' }
    );
    if (r.ok) item.read = true;
    renderNotificacoes();
    const painel = $('notificationPanel');
    if (painel) painel.hidden = true;
    abrirDestinoNotificacao(item.payload);
  }
}

async function abrirPreferenciasNotificacoes() {
  const r = await api(base() + '/notifications/preferences');
  if (!r.ok || !r.data) {
    toast('Não foi possível carregar as preferências.', true);
  } else {
    NOTIFICATION_PREFS = r.data;
    const select = $('notifPrefDefault');
    if (select) select.value = NOTIFICATION_PREFS.default || 'inapp';
    const tipos = $('notifPrefTypes');
    if (tipos) {
      tipos.innerHTML = NOTIFICATION_TYPES.map(item => {
        const atual = NOTIFICATION_PREFS.types[item[0]] || NOTIFICATION_PREFS.default || 'inapp';
        let opcoes = '';
        [['inapp', 'Site'], ['email', 'E-mail'], ['ambos', 'Site e e-mail'], ['off', 'Desativado']].forEach(opcao => {
          let selecionado = '';
          if (opcao[0] === atual) selecionado = ' selected';
          opcoes += '<option value="' + opcao[0] + '"' + selecionado + '>' + opcao[1] + '</option>';
        });
        return '<label class="field">' + esc(item[1]) +
          '<select data-notif-tipo="' + item[0] + '">' + opcoes + '</select></label>';
      }).join('');
    }
    const overlay = $('notificationPrefsOverlay');
    if (overlay) overlay.hidden = false;
  }
}

async function salvarPreferenciasNotificacoes() {
  const tipos = {};
  document.querySelectorAll('[data-notif-tipo]').forEach(select => {
    tipos[select.dataset.notifTipo] = select.value;
  });
  const padrao = $('notifPrefDefault');
  const dados = {
    default: padrao ? padrao.value : 'inapp',
    types: tipos,
  };
  const r = await api(base() + '/notifications/preferences', {
    method: 'PUT', headers: JSONHDR, body: JSON.stringify(dados),
  });
  if (!r.ok) {
    toast((r.data && r.data.erro) || 'Não foi possível salvar as preferências.', true);
  } else {
    NOTIFICATION_PREFS = r.data;
    const overlay = $('notificationPrefsOverlay');
    if (overlay) overlay.hidden = true;
    toast('Preferências salvas.');
  }
}

function formatarDuracaoGlobal(segundos) {
  const total = Math.max(0, Number(segundos || 0));
  const horas = Math.floor(total / 3600);
  const minutos = Math.floor((total % 3600) / 60);
  const segundosRestantes = total % 60;
  return String(horas).padStart(2, '0') + ':' + String(minutos).padStart(2, '0') + ':' + String(segundosRestantes).padStart(2, '0');
}

function segundosGlobalTimer() {
  let resultado = 0;
  if (GLOBAL_TIMER) {
    resultado = Number(GLOBAL_TIMER.accumulated_seconds || GLOBAL_TIMER.duration_seconds || 0);
    let emExecucao = true;
    if (GLOBAL_TIMER.status) emExecucao = GLOBAL_TIMER.status === 'running';
    const ancora = GLOBAL_TIMER.resumed_at || GLOBAL_TIMER.started_at;
    if (emExecucao && ancora) {
      const inicio = new Date(ancora).getTime();
      if (!Number.isNaN(inicio)) {
        resultado += Math.max(0, Math.floor((Date.now() - inicio) / 1000));
      }
    }
    resultado -= Number(GLOBAL_TIMER.idle_seconds || 0);
  }
  return Math.max(0, resultado);
}

function renderGlobalTimerTasks() {
  const select = $('globalTimerTask');
  const manual = $('timerManualTask');
  if (select || manual) {
    const tarefas = Object.values(TASK_CACHE).sort((a, b) => {
      return String(a.title).localeCompare(String(b.title));
    });
    let html = '<option value="">Selecione uma tarefa</option>';
    html += tarefas.map(tarefa => {
      return '<option value="' + tarefa.id + '">#' + tarefa.id + ' · ' + esc(tarefa.title) + '</option>';
    }).join('');
    if (select) {
      const atual = select.value;
      select.innerHTML = html;
      if (atual) select.value = atual;
    }
    if (manual) {
      const atual = manual.value;
      manual.innerHTML = html;
      if (atual) manual.value = atual;
    }
  }
}

function renderGlobalTimer() {
  const popup = $('globalTimerPopup');
  const display = $('globalTimerDisplay');
  const start = $('btnGlobalTimerStart');
  const stop = $('btnGlobalTimerStop');
  const select = $('globalTimerTask');
  const description = $('globalTimerDescription');
  const label = $('globalTimerLabel');
  if (popup && display && start && stop && select && description) {
    const segundos = segundosGlobalTimer();
    display.textContent = formatarDuracaoGlobal(segundos);
    const ativo = Boolean(GLOBAL_TIMER);
    const pausado = ativo && GLOBAL_TIMER.status === 'paused';
    start.hidden = ativo;
    stop.hidden = !ativo;
    const pause = $('btnGlobalTimerPause');
    const resume = $('btnGlobalTimerResume');
    if (pause) pause.hidden = !ativo || pausado;
    if (resume) resume.hidden = !ativo || !pausado;
    select.disabled = ativo;
    description.disabled = ativo;
    if (ativo) {
      select.value = String(GLOBAL_TIMER.task_id);
      description.value = GLOBAL_TIMER.description || '';
      if (label) label.textContent = formatarDuracaoGlobal(segundos);
    } else if (label) {
      label.textContent = 'Cronômetro';
    }
    const banner = $('timerIdleBanner');
    if (banner) {
      const parado = ativo && !pausado && !IDLE_WARNING_SHOWN &&
        (Date.now() - IDLE_LAST_INTERACTION) >= IDLE_LIMIT_MS;
      banner.hidden = !parado;
      if (parado) IDLE_WARNING_SHOWN = true;
    }
  }
}

async function carregarCronometroGlobal() {
  const r = await api(base() + '/time/active');
  if (r.ok) {
    GLOBAL_TIMER = r.data && r.data.id ? r.data : null;
    IDLE_LAST_INTERACTION = Date.now();
    IDLE_WARNING_SHOWN = false;
  }
  renderGlobalTimer();
  if (GLOBAL_TIMER && !GLOBAL_TIMER_INTERVAL) {
    GLOBAL_TIMER_INTERVAL = setInterval(renderGlobalTimer, 1000);
  }
  if (!GLOBAL_TIMER && GLOBAL_TIMER_INTERVAL) {
    clearInterval(GLOBAL_TIMER_INTERVAL);
    GLOBAL_TIMER_INTERVAL = null;
  }
}

async function iniciarCronometroGlobal() {
  if (!USER) {
    toast('Entre com uma conta Google para usar o cronômetro.', true);
  } else {
    const select = $('globalTimerTask');
    const description = $('globalTimerDescription');
    const taskId = select ? Number(select.value) : 0;
    if (!taskId) {
      toast('Selecione uma tarefa para iniciar o cronômetro.', true);
    } else {
      const r = await api(base() + '/tasks/' + taskId + '/time/start', {
        method: 'POST', headers: JSONHDR,
        body: JSON.stringify({ description: description ? description.value.trim() : '' }),
      });
      if (!r.ok) toast((r.data && r.data.erro) || 'Não foi possível iniciar o cronômetro.', true);
      else {
        await carregarCronometroGlobal();
        if (!GLOBAL_TIMER_INTERVAL) GLOBAL_TIMER_INTERVAL = setInterval(renderGlobalTimer, 1000);
      }
    }
  }
}

async function pararCronometroGlobal() {
  if (GLOBAL_TIMER) {
    const r = await api(
      base() + '/tasks/' + GLOBAL_TIMER.task_id + '/time/stop', { method: 'POST' }
    );
    if (!r.ok) toast((r.data && r.data.erro) || 'Não foi possível parar o cronômetro.', true);
    else {
      GLOBAL_TIMER = null;
      renderGlobalTimer();
      if (GLOBAL_TIMER_INTERVAL) {
        clearInterval(GLOBAL_TIMER_INTERVAL);
        GLOBAL_TIMER_INTERVAL = null;
      }
    }
  }
}

async function acionarCronometro(acao) {
  if (!GLOBAL_TIMER) {
    toast('Não há cronômetro ativo.', true);
  } else {
    const r = await api(base() + '/time/' + acao, { method: 'POST' });
    if (!r.ok) toast((r.data && r.data.erro) || 'Não foi possível atualizar o cronômetro.', true);
    else {
      await carregarCronometroGlobal();
      if (acao === 'pause') toast('Cronômetro pausado.');
      else toast('Cronômetro retomado.');
    }
  }
}

async function descartarTempoOcioso() {
  if (GLOBAL_TIMER) {
    const segundos = Math.max(
      0, Math.floor((Date.now() - IDLE_LAST_INTERACTION) / 1000)
    );
    const r = await api(base() + '/time/idle', {
      method: 'POST', headers: JSONHDR, body: JSON.stringify({ seconds: segundos }),
    });
    if (!r.ok) toast((r.data && r.data.erro) || 'Não foi possível descartar o tempo.', true);
    else {
      await carregarCronometroGlobal();
      toast('Tempo parado descartado.');
    }
  }
}

function abrirModalTempoManual() {
  const overlay = $('timerManualOverlay');
  renderGlobalTimerTasks();
  const campoData = $('timerManualDate');
  if (campoData) campoData.value = new Date().toISOString().slice(0, 10);
  if (overlay) overlay.hidden = false;
}

function fecharModalTempoManual() {
  const overlay = $('timerManualOverlay');
  if (overlay) overlay.hidden = true;
}

async function salvarTempoManual() {
  const select = $('timerManualTask');
  const campoData = $('timerManualDate');
  const campoMinutos = $('timerManualMinutes');
  const campoDescricao = $('timerManualDescription');
  const taskId = select ? Number(select.value) : 0;
  const minutos = campoMinutos ? Number(campoMinutos.value) : 0;
  if (!taskId) {
    toast('Selecione uma tarefa para lançar o tempo.', true);
  } else if (!minutos || minutos <= 0) {
    toast('Informe uma duração maior que zero.', true);
  } else {
    const r = await api(base() + '/tasks/' + taskId + '/time/manual', {
      method: 'POST', headers: JSONHDR,
      body: JSON.stringify({
        date: campoData ? campoData.value : '',
        duration_minutes: minutos,
        description: campoDescricao ? campoDescricao.value.trim() : '',
      }),
    });
    if (!r.ok) toast((r.data && r.data.erro) || 'Não foi possível lançar o tempo.', true);
    else {
      fecharModalTempoManual();
      toast('Tempo lançado.');
      const tabela = $('timesheetTable');
      if (tabela && tabela.innerHTML.trim()) carregarTimesheet();
    }
  }
}

function semanaAtual() {
  const hoje = new Date();
  const diaSemana = hoje.getDay() || 7;
  const inicio = new Date(hoje.getFullYear(), hoje.getMonth(), hoje.getDate() - diaSemana + 1, 12);
  const fim = new Date(inicio.getFullYear(), inicio.getMonth(), inicio.getDate() + 6, 12);
  return [inicio.toISOString().slice(0, 10), fim.toISOString().slice(0, 10)];
}

function queryTimesheet() {
  const inicio = $('timesheetStart');
  const fim = $('timesheetEnd');
  const usuario = $('timesheetUser');
  const params = new URLSearchParams();
  let valorInicio = '';
  let valorFim = '';
  if (inicio) valorInicio = inicio.value;
  if (fim) valorFim = fim.value;
  params.set('start', valorInicio);
  params.set('end', valorFim);
  if (usuario && usuario.value) params.set('user_id', usuario.value);
  return params.toString();
}

function horasTimesheet(segundos) {
  let total = 0;
  if (segundos) total = Math.max(0, Math.floor(Number(segundos)));
  let horas = 0;
  let minutos = 0;
  let restante = 0;
  if (total > 0) {
    horas = Math.floor(total / 3600);
    minutos = Math.floor((total % 3600) / 60);
    restante = total % 60;
  }
  return horas + 'h ' + String(minutos).padStart(2, '0') + 'm ' +
    String(restante).padStart(2, '0') + 's';
}

function iniciaisTimesheet(nome) {
  let ficha = '';
  if (nome) {
    const partes = String(nome).trim().split(/\s+/);
    if (partes.length) {
      ficha = partes[0].slice(0, 1).toUpperCase();
      if (partes.length > 1) ficha += partes[partes.length - 1].slice(0, 1).toUpperCase();
    }
  }
  return ficha || '·';
}

function periodoTimesheet() {
  let texto = 'Horas apontadas por pessoa, projeto e tarefa';
  const inicio = $('timesheetStart');
  const fim = $('timesheetEnd');
  let valorInicio = '';
  let valorFim = '';
  if (inicio) valorInicio = inicio.value;
  if (fim) valorFim = fim.value;
  if (valorInicio || valorFim) {
    texto = fmtData(valorInicio || valorFim);
    if (valorInicio && valorFim) texto += ' — ' + fmtData(valorFim);
  }
  return texto;
}

function renderTimesheetUsuarios() {
  const select = $('timesheetUser');
  if (select) {
    let html = '<option value="">Todas as pessoas</option>';
    const atual = select.value;
    if (USER && USER.id) {
      html += '<option value="' + USER.id + '">Minha conta</option>';
    }
    MEMBERS.forEach(membro => {
      const userId = membro.user_id;
      if (userId && userId !== (USER && USER.id)) {
        html += '<option value="' + userId + '">' + esc(membro.name) + '</option>';
      }
    });
    select.innerHTML = html;
    if (atual) select.value = atual;
  }
}

function agruparTimesheet(linhas) {
  const grupos = [];
  const indice = new Map();
  linhas.forEach(item => {
    const dia = item.date || '';
    let grupo = indice.get(dia);
    if (!grupo) {
      grupo = { data: dia, itens: [], total: 0 };
      indice.set(dia, grupo);
      grupos.push(grupo);
    }
    grupo.itens.push(item);
    grupo.total += Number(item.duration_seconds || 0);
  });
  return grupos;
}

function maiorDuracaoTimesheet(linhas) {
  let maior = 0;
  linhas.forEach(item => {
    const segundos = Number(item.duration_seconds || 0);
    if (segundos > maior) maior = segundos;
  });
  return maior;
}

function renderResumoTimesheet(linhas) {
  const resumo = $('timesheetSummary');
  if (resumo) {
    let total = 0;
    let manuais = 0;
    const pessoas = new Set();
    linhas.forEach(item => {
      total += Number(item.duration_seconds || 0);
      if (item.source === 'manual') manuais += 1;
      if (item.user_id) pessoas.add(item.user_id);
    });
    let percentual = 0;
    if (linhas.length) percentual = Math.round((manuais * 100) / linhas.length);
    const cronometro = linhas.length - manuais;
    resumo.innerHTML =
      '<div class="ts-stat info">' +
        '<span class="ts-stat-label">Horas registradas</span>' +
        '<span class="ts-stat-value">' + horasTimesheet(total) + '</span>' +
        '<span class="ts-stat-note">no período selecionado</span>' +
      '</div>' +
      '<div class="ts-stat purple">' +
        '<span class="ts-stat-label">Apontamentos</span>' +
        '<span class="ts-stat-value">' + linhas.length + '</span>' +
        '<span class="ts-stat-note">' + pessoas.size + ' pessoa(s) com registro</span>' +
      '</div>' +
      '<div class="ts-stat yellow">' +
        '<span class="ts-stat-label">Origem</span>' +
        '<span class="ts-stat-value">' + percentual + '%</span>' +
        '<span class="ts-stat-note">' + manuais + ' manual · ' + cronometro + ' cronômetro</span>' +
        '<span class="ts-source-track"><i style="width:' + percentual + '%"></i></span>' +
      '</div>';
    resumo.hidden = false;
  }
}

function montarTabelaTimesheet(linhas) {
  const grupos = agruparTimesheet(linhas);
  const maior = maiorDuracaoTimesheet(linhas);
  let total = 0;
  const partes = [];
  grupos.forEach(grupo => {
    total += grupo.total;
    partes.push(
      '<tr class="ts-day-row"><td colspan="7">' + esc(fmtData(grupo.data)) +
      '<span class="ts-day-total">' + horasTimesheet(grupo.total) + '</span></td></tr>'
    );
    grupo.itens.forEach(item => {
      const segundos = Number(item.duration_seconds || 0);
      let largura = 0;
      if (maior > 0) largura = Math.max(4, Math.round((segundos / maior) * 100));
      let origem = 'Cronômetro';
      let classeOrigem = 'timer';
      if (item.source === 'manual') {
        origem = 'Manual';
        classeOrigem = 'manual';
      }
      let descricao = item.description || 'Sem descrição';
      let titulo = '';
      if (item.description) titulo = ' title="' + esc(item.description) + '"';
      partes.push(
        '<tr>' +
        '<td data-label="Data">' + esc(fmtData(item.date)) + '</td>' +
        '<td data-label="Pessoa"><span class="ts-person">' +
          '<span class="ts-avatar">' + esc(iniciaisTimesheet(item.user_name)) + '</span>' +
          '<span>' + esc(item.user_name) + '</span></span></td>' +
        '<td data-label="Projeto"><span class="ts-project">' + esc(item.project_title) + '</span></td>' +
        '<td data-label="Tarefa"><span class="ts-task">#' + item.task_id + ' · ' + esc(item.task_title) + '</span></td>' +
        '<td data-label="Descrição"><span class="ts-desc"' + titulo + '>' + esc(descricao) + '</span></td>' +
        '<td data-label="Horas" class="ts-hours"><strong>' + horasTimesheet(segundos) + '</strong>' +
          '<span class="ts-bar"><i style="width:' + largura + '%"></i></span></td>' +
        '<td data-label="Origem"><span class="ts-pill ' + classeOrigem + '">' + origem + '</span></td>' +
        '</tr>'
      );
    });
  });
  return '<table class="ts-table"><thead><tr>' +
    '<th>Data</th><th>Pessoa</th><th>Projeto</th><th>Tarefa</th><th>Descrição</th><th>Horas</th><th>Origem</th>' +
    '</tr></thead><tbody>' + partes.join('') + '</tbody><tfoot><tr>' +
    '<th colspan="5">Total no período</th><th>' + horasTimesheet(total) + '</th><th></th>' +
    '</tr></tfoot></table>';
}

async function carregarTimesheet() {
  const tabela = $('timesheetTable');
  if (tabela) {
    const resumo = $('timesheetSummary');
    const periodo = $('timesheetPeriod');
    if (resumo) {
      resumo.hidden = true;
      resumo.innerHTML = '';
    }
    if (periodo) periodo.textContent = periodoTimesheet();
    tabela.innerHTML = '<div class="empty">Carregando apontamentos...</div>';
    const r = await api(base() + '/time/timesheet?' + queryTimesheet());
    if (!r.ok || !Array.isArray(r.data)) {
      tabela.innerHTML = '<div class="empty">Não foi possível carregar o timesheet.</div>';
    } else if (!r.data.length) {
      tabela.innerHTML = '<div class="empty">Nenhum apontamento no período.<br>Ajuste as datas ou lance tempo pelo cronômetro.</div>';
    } else {
      renderResumoTimesheet(r.data);
      tabela.innerHTML = montarTabelaTimesheet(r.data);
    }
  }
}

function abrirTimesheet() {
  const overlay = $('timesheetOverlay');
  const inicio = $('timesheetStart');
  const fim = $('timesheetEnd');
  const semana = semanaAtual();
  if (inicio && !inicio.value) inicio.value = semana[0];
  if (fim && !fim.value) fim.value = semana[1];
  renderTimesheetUsuarios();
  if (overlay) overlay.hidden = false;
  carregarTimesheet();
}

function exportarTimesheet() {
  window.location.href = base() + '/time/timesheet.csv?' + queryTimesheet();
}

function montarQueryFiltros() {
  const qs = new URLSearchParams();
  if (FILTERS.search) qs.set('search', FILTERS.search);
  if (FILTERS.assignee) {
    const partes = FILTERS.assignee.split(':');
    qs.set('assignee_type', partes[0]);
    if (partes[1]) qs.set('assignee_id', partes[1]);
  }
  if (FILTERS.label) qs.set('label_id', FILTERS.label);
  if (FILTERS.sprint === 'none') {
    qs.set('sprint', 'none');
  } else if (FILTERS.sprint) {
    qs.set('sprint_id', FILTERS.sprint);
  }
  if (FILTERS.priority) qs.set('priority', FILTERS.priority);
  return qs;
}

function renderVisaoAtual() {
  if (VIEW === 'board') renderBoard();
  else if (VIEW === 'list') renderTaskList();
  else if (VIEW === 'tree') renderTaskTree();
  else if (VIEW === 'calendar') renderCalendar();
  else if (VIEW === 'backlog') renderBacklog();
  else if (VIEW === 'sprints') renderSprints();
  else if (VIEW === 'metrics') carregarMetricas();
  else if (VIEW === 'activity') carregarAtividade();
}

function renderErroBoard() {
  const boardEl = $('board');
  const empty = $('boardEmpty');
  if (boardEl) boardEl.innerHTML = '';
  if (empty) {
    empty.hidden = false;
    empty.innerHTML = '<div class="empty-icon">' + svgIcon('inbox', 28) + '</div>' +
      '<h3>Não foi possível carregar o projeto</h3>' +
      '<p>Verifique a conexão e tente novamente.</p>' +
      '<button type="button" class="btn btn-primary btn-sm" data-retry-board>Tentar novamente</button>';
  }
  atualizarIndicadorRolagem();
}

async function carregarProjeto() {
  if (!currentProjectId) {
    renderBoardVazio();
  } else {
    const trocouProjeto = ULTIMO_PROJETO_CARREGADO !== currentProjectId;
    if (trocouProjeto) {
      carregarFiltrosLocais();
    }
    renderProjectHeader();
    renderFilterOptions();
    sincronizarInputsFiltros();
    atualizarFiltrosUI();
    if (VIEW === 'board' && (trocouProjeto || !BOARD)) renderBoardSkeleton();

    const qs = montarQueryFiltros();
    const [rBoard, rBacklog, rSprints] = await Promise.all([
      api(base() + '/projects/' + currentProjectId + '/board?' + qs.toString()),
      api(base() + '/projects/' + currentProjectId + '/backlog?' + qs.toString()),
      api(base() + '/projects/' + currentProjectId + '/sprints'),
      carregarLabelsArea(),
    ]);

    if (!rBoard.ok) {
      toast('Erro ao carregar projeto.', true);
      renderErroBoard();
    } else {
      BOARD = rBoard.data;
      BACKLOG = rBacklog.ok ? (rBacklog.data.tasks || []) : [];
      SPRINTS = rSprints.ok ? rSprints.data : [];

      TASK_CACHE = {};
      (BOARD.columns || []).forEach(c => (c.tasks || []).forEach(t => { TASK_CACHE[t.id] = t; }));
      (BACKLOG || []).forEach(t => { TASK_CACHE[t.id] = t; });
      renderGlobalTimerTasks();

      renderSprintsFiltro();
      sincronizarInputsFiltros();
      atualizarFiltrosUI();
      renderVisaoAtual();
      carregarPessoasProjeto();
      ULTIMO_PROJETO_CARREGADO = currentProjectId;
    }
  }
}

function membrosProjetoRelevantes() {
  let lista = MEMBERS;
  if (currentProject() && Array.isArray(SPACE_MEMBERS) && SPACE_MEMBERS.length) {
    lista = SPACE_MEMBERS.filter(sm => sm.is_relevant !== false).map(sm => ({
      id: sm.member_id,
      name: sm.name,
      color: sm.color,
      total: sm.total,
    }));
  }
  return lista;
}

function espacoLabelsAtual() {
  const projeto = currentProject();
  const espacoId = projeto ? projeto.space_id : null;
  return espacoId ? String(espacoId) : '';
}

function nomeEspacoLabelsAtual() {
  const projeto = currentProject();
  if (!projeto || !projeto.space_id) return 'Geral';
  const espaco = SPACES.find(s => String(s.id) === String(projeto.space_id));
  return espaco ? espaco.name : 'Geral';
}

function labelsDisponiveisNaTarefa(tarefa) {
  const lista = Array.isArray(LABELS) ? LABELS.slice() : [];
  const ids = new Set(lista.map(l => l.id));
  const antigas = tarefa && Array.isArray(tarefa.labels) ? tarefa.labels : [];
  antigas.forEach(l => {
    if (!ids.has(l.id)) {
      ids.add(l.id);
      lista.push(l);
    }
  });
  return lista;
}

function atualizarLabelsNoTaskModal() {
  const container = $('taskLabelsPick');
  if (!container) return;
  let selecionadas = new Set(Array.from(document.querySelectorAll('.label-check:checked')).map(el => Number(el.value)));
  if (selecionadas.size === 0 && TASK_EDIT && Array.isArray(TASK_EDIT.labels)) {
    selecionadas = new Set(TASK_EDIT.labels.map(l => l.id));
  }
  const disponiveis = labelsDisponiveisNaTarefa(TASK_EDIT);
  let html = '<span style="font-size:12px;color:var(--dim);">Nenhuma etiqueta nesta área.</span>';
  if (disponiveis.length) {
    html = disponiveis.map(l => {
      let marcado = '';
      if (selecionadas.has(l.id)) marcado = ' checked';
      return '<label style="display:inline-flex;align-items:center;gap:5px;font-size:12px;color:' + esc(l.color) + ';cursor:pointer;">' +
        '<input type="checkbox" class="label-check" value="' + l.id + '"' + marcado + '> ' +
        esc(l.name) + '</label>';
    }).join(' ');
  }
  container.innerHTML = html;
}

async function carregarLabelsArea() {
  const espaco = espacoLabelsAtual();
  const sufixo = espaco ? '?space_id=' + encodeURIComponent(espaco) : '';
  const [r, rPermissao] = await Promise.all([
    api(base() + '/labels' + sufixo),
    api(base() + '/labels/permissoes' + sufixo),
  ]);
  if (r.ok && Array.isArray(r.data)) {
    LABELS = r.data;
    if (FILTERS.label && !LABELS.some(l => String(l.id) === String(FILTERS.label))) {
      FILTERS.label = '';
    }
  }
  if (rPermissao.ok && rPermissao.data && typeof rPermissao.data.pode_gerenciar === 'boolean') {
    PODE_GERENCIAR_LABELS = rPermissao.data.pode_gerenciar;
  }
  renderFilterOptions();
  atualizarLabelsNoTaskModal();
  return r;
}

function renderLabelsModal() {
  const list = $('labelsList');
  const form = $('labelsAdminForm');
  const hint = $('labelsAdminHint');
  const titulo = $('labelsModalTitle');
  const descricao = $('labelsModalDescricao');
  const nomeEspaco = nomeEspacoLabelsAtual();
  if (titulo) titulo.textContent = 'Etiquetas · ' + nomeEspaco;
  if (descricao) descricao.textContent = 'Etiquetas da área ' + nomeEspaco + ' mais as etiquetas gerais. Elas aparecem nos cards, no filtro e no modal de tarefa.';
  if (!list) return;
  if (form) form.hidden = !PODE_GERENCIAR_LABELS;
  if (hint) hint.hidden = !!PODE_GERENCIAR_LABELS;

  if (!Array.isArray(LABELS) || !LABELS.length) {
    list.innerHTML = '<div class="member-picker-empty">Nenhuma etiqueta cadastrada nesta área.</div>';
  } else {
    list.innerHTML = LABELS.map(l => {
      const cor = esc(l.color || '#3ddbd9');
      const nome = esc(l.name || '');
      const escopo = l.space_id ? '' : '<span class="badge">Geral</span>';
      const podeEditar = PODE_GERENCIAR_LABELS && (l.space_id || IS_ADMIN);
      let acoes = '';
      if (podeEditar) {
        acoes = '<div style="display:flex;gap:6px;align-items:center;">' +
          '<input type="color" value="' + cor + '" data-label-color="' + l.id + '" title="Cor da etiqueta" style="width:34px;height:30px;padding:0;border:none;background:transparent;cursor:pointer;">' +
          '<button type="button" class="btn btn-sm" data-label-save="' + l.id + '">Salvar</button>' +
          '<button type="button" class="btn btn-sm btn-danger" data-label-del="' + l.id + '">Apagar</button>' +
        '</div>';
      }
      return '<div class="space-member-row" style="gap:10px;">' +
        '<span class="chip chip-label" style="color:' + cor + ';border-color:' + cor + ';">' + nome + '</span>' +
        escopo +
        '<span style="flex:1"></span>' +
        (podeEditar
          ? '<input class="input" value="' + nome + '" maxlength="40" data-label-name="' + l.id + '" style="max-width:220px;">'
          : '') +
        acoes +
      '</div>';
    }).join('');
  }
}

function abrirLabelsModal() {
  const overlay = $('labelsOverlay');
  if (!overlay) return;
  renderLabelsModal();
  overlay.hidden = false;
  const nome = $('labelFormName');
  if (nome && PODE_GERENCIAR_LABELS) nome.focus();
}

function fecharLabelsModal() {
  const overlay = $('labelsOverlay');
  if (overlay) overlay.hidden = true;
}

async function criarLabelArea() {
  if (!PODE_GERENCIAR_LABELS) return;
  const nameInput = $('labelFormName');
  const colorInput = $('labelFormColor');
  const btn = $('labelFormSubmit');
  if (!nameInput || !colorInput || !btn) return;
  const name = nameInput.value.trim();
  const color = colorInput.value || '#3ddbd9';
  if (!name) {
    toast('Informe o nome da etiqueta.', true);
    nameInput.focus();
    return;
  }
  btn.disabled = true;
  const espaco = espacoLabelsAtual();
  const corpo = { name, color };
  if (espaco) corpo.space_id = Number(espaco);
  const r = await api(base() + '/labels', {
    method: 'POST', headers: JSONHDR,
    body: JSON.stringify(corpo),
  });
  btn.disabled = false;
  if (!r.ok) {
    toast((r.data && r.data.erro) || 'Não foi possível criar a etiqueta.', true);
    return;
  }
  nameInput.value = '';
  await carregarLabelsArea();
  renderLabelsModal();
  toast('Etiqueta criada.');
}

async function salvarLabelArea(labelId) {
  if (!PODE_GERENCIAR_LABELS) return;
  const nameInput = document.querySelector('[data-label-name="' + labelId + '"]');
  const colorInput = document.querySelector('[data-label-color="' + labelId + '"]');
  if (!nameInput || !colorInput) return;
  const name = nameInput.value.trim();
  const color = colorInput.value || '#3ddbd9';
  if (!name) {
    toast('Nome da etiqueta é obrigatório.', true);
    return;
  }
  const r = await api(base() + '/labels/' + labelId, {
    method: 'PATCH', headers: JSONHDR,
    body: JSON.stringify({ name, color }),
  });
  if (!r.ok) {
    toast((r.data && r.data.erro) || 'Não foi possível atualizar a etiqueta.', true);
    return;
  }
  await carregarLabelsArea();
  renderLabelsModal();
  toast('Etiqueta atualizada.');
}

async function apagarLabelArea(labelId) {
  if (!PODE_GERENCIAR_LABELS) return;
  const label = LABELS.find(l => l.id === labelId);
  const nome = label ? label.name : 'esta etiqueta';
  if (!confirm('Apagar a etiqueta "' + nome + '"? Ela será removida das tarefas.')) return;
  const r = await api(base() + '/labels/' + labelId, { method: 'DELETE' });
  if (!r.ok) {
    toast((r.data && r.data.erro) || 'Não foi possível apagar a etiqueta.', true);
    return;
  }
  await carregarLabelsArea();
  renderLabelsModal();
  toast('Etiqueta apagada.');
}

function renderFilterOptions() {
  const assignee = $('filterAssignee');
  const atual = assignee.value;
  const pessoas = membrosProjetoRelevantes();
  let html = '<option value="">Todos</option><option value="none">Sem responsável</option>';
  html += '<optgroup label="Pessoas do projeto">';
  html += pessoas.map(m => '<option value="member:' + m.id + '">' + esc(m.name) + '</option>').join('');
  html += '</optgroup>';
  if (Array.isArray(TEAMS) && TEAMS.length) {
    html += '<optgroup label="Equipes de escala (legado)">';
    html += TEAMS.map(t => '<option value="team:' + t.id + '">' + esc(t.name) + '</option>').join('');
    html += '</optgroup>';
  }
  assignee.innerHTML = html;
  assignee.value = atual;

  const label = $('filterLabel');
  const labelAtual = label.value;
  label.innerHTML = '<option value="">Todas</option>' +
    LABELS.map(l => '<option value="' + l.id + '">' + esc(l.name) + '</option>').join('');
  label.value = labelAtual;
  atualizarFiltrosUI();
}

function renderSprintsFiltro() {
  const sprintSel = $('filterSprint');
  const atual = sprintSel.value;
  let html = '<option value="">Todas</option><option value="none">Sem sprint</option>';
  html += SPRINTS.map(s => '<option value="' + s.id + '">' + esc(s.name) + ' (' + SPRINT_LABEL[s.status] + ')</option>').join('');
  sprintSel.innerHTML = html;
  sprintSel.value = atual;
}

function switchView(view) {
  VIEW = view;
  document.querySelectorAll('.tab').forEach(tab => {
    const ativo = tab.dataset.view === view;
    tab.classList.toggle('active', ativo);
    tab.setAttribute('aria-selected', ativo ? 'true' : 'false');
  });
  ['board', 'list', 'tree', 'calendar', 'backlog', 'sprints', 'metrics', 'activity'].forEach(v => {
    const el = $('view-' + v);
    if (el) el.hidden = (v !== view);
  });
  renderVisaoAtual();
}

function meuMemberId() {
  let id = null;
  if (USER && USER.id && Array.isArray(MEMBERS)) {
    const membro = MEMBERS.find(m => m.user_id === USER.id);
    if (membro) id = membro.id;
  }
  return id;
}

function souMembroDaArea(espaco) {
  let sou = false;
  const meuId = meuMemberId();
  if (espaco && meuId && Array.isArray(espaco.members)) {
    sou = espaco.members.some(m => m.id === meuId);
  }
  return sou;
}

function areaDoUsuario() {
  let area = null;
  const meuId = meuMemberId();
  if (meuId && Array.isArray(SPACES)) {
    const encontrada = SPACES.find(s =>
      Array.isArray(s.members) && s.members.some(m => m.id === meuId)
    );
    if (encontrada) area = encontrada;
  }
  return area;
}

function areaAtual() {
  let area = areaDoUsuario();
  if (!area) {
    const projeto = currentProject();
    if (projeto && projeto.space_id) area = spaceById(projeto.space_id);
  }
  return area;
}

async function entrarNaArea(spaceId) {
  const botao = document.querySelector('[data-entrar-area="' + spaceId + '"]');
  if (botao) botao.disabled = true;
  const r = await api(base() + '/spaces/' + spaceId + '/members/eu', { method: 'POST', headers: JSONHDR });
  if (r.ok && r.data) {
    const espaco = SPACES.find(s => s.id === spaceId);
    if (espaco) {
      const membro = {
        id: r.data.member_id,
        name: r.data.name,
        color: r.data.color,
        role: r.data.role,
        is_lead: r.data.is_lead,
      };
      if (!Array.isArray(espaco.members)) espaco.members = [];
      if (!espaco.members.some(m => m.id === membro.id)) espaco.members.push(membro);
      espaco.members_count = espaco.members.length;
      if (!r.data.ja_era_membro) {
        toast('Você entrou na área ' + espaco.name + '.');
      }
    }
    const projetos = projetosDaArea(spaceId);
    if (projetos.length === 1) {
      selecionarProjeto(projetos[0].id);
    } else if (espaco) {
      renderTelaEscolhaProjetos(espaco);
    }
  } else {
    toast((r.data && r.data.erro) || 'Não foi possível entrar na área.', true);
    if (botao) botao.disabled = false;
  }
}

function renderCardEscolhaArea(espaco, projetos) {
  const nome = espaco ? espaco.name : 'Geral';
  const cor = espaco && espaco.color ? espaco.color : 'var(--dim)';
  const icone = espaco ? { icon: espaco.icon } : { icon: 'folder' };
  const chaveClique = projetos.length === 1 ? ' data-select-proj="' + projetos[0].id + '"' : '';
  const classeClique = projetos.length === 1 ? ' area-picker-card-clicavel' : '';
  let lista = '';
  if (projetos.length) {
    lista = projetos.map(p =>
      '<button type="button" class="area-picker-project" data-select-proj="' + p.id + '">' +
        '<span class="project-dot" style="background:' + esc(p.color || '#3ddbd9') + '"></span>' +
        '<span>' + esc(p.name) + '</span>' +
      '</button>'
    ).join('');
  } else {
    lista = '<span class="area-picker-empty">Nenhum projeto nesta área.</span>';
  }
  let acao = '';
  if (espaco && espaco.id && !areaDoUsuario()) {
    acao = '<div class="area-picker-card-footer">' +
      '<button type="button" class="area-picker-join" data-entrar-area="' + espaco.id + '">Entrar na área</button>' +
    '</div>';
  } else if (espaco && espaco.id) {
    let aviso = 'Você está em outra área';
    if (souMembroDaArea(espaco)) aviso = 'Você já está nesta área';
    acao = '<div class="area-picker-card-footer"><span class="area-picker-ja">' + aviso + '</span></div>';
  }
  return '<div class="area-picker-card' + classeClique + '"' + chaveClique + '>' +
    '<div class="area-picker-card-head">' +
      '<span class="area-picker-card-icon" style="color:' + esc(cor) + '">' + renderIconeEspaco(icone) + '</span>' +
      '<span class="area-picker-card-title">' + esc(nome) + '</span>' +
      '<span class="area-picker-card-count">' + projetos.length + '</span>' +
    '</div>' + lista + acao +
  '</div>';
}

function renderTelaEscolhaArea() {
  const picker = $('areaPicker');
  const tela = $('view-escolha-area');
  const grupos = agruparProjetosPorEspaco();
  let html = '';
  SPACES.forEach(s => {
    html += renderCardEscolhaArea(s, grupos[String(s.id)] || []);
  });
  if (grupos.semEspaco.length) {
    html += renderCardEscolhaArea(null, grupos.semEspaco);
  }
  if (picker) picker.innerHTML = html;
  document.querySelectorAll('.content-area > section').forEach(section => {
    section.hidden = section !== tela;
  });
  const app = mainApp();
  if (app) app.classList.add('sem-projeto');
  $('currentContextTitle').textContent = 'Escolha uma área';
  const breadcrumbs = $('topbarBreadcrumbs');
  breadcrumbs.textContent = '';
  breadcrumbs.hidden = true;
  const equipe = $('spaceTeamBar');
  if (equipe) equipe.hidden = true;
  const ver = $('btnVerProjetos');
  if (ver) ver.hidden = true;
}

function projetosDaArea(spaceId) {
  return PROJECTS.filter(p => String(p.space_id) === String(spaceId));
}

function renderCardProjetoEscolha(projeto) {
  const cor = projeto.color || '#3ddbd9';
  return '<div class="area-picker-card area-picker-card-clicavel" data-select-proj="' + projeto.id + '">' +
    '<div class="area-picker-card-head">' +
      '<span class="project-dot" style="background:' + esc(cor) + '"></span>' +
      '<span class="area-picker-card-title">' + esc(projeto.name) + '</span>' +
    '</div>' +
    '<span class="area-picker-empty">Clique para abrir o projeto</span>' +
  '</div>';
}

function renderTelaEscolhaProjetos(espaco) {
  const picker = $('projectPicker');
  const tela = $('view-escolha-projeto');
  const titulo = $('escolhaProjetoTitulo');
  const projetos = projetosDaArea(espaco.id);
  let html = projetos.map(renderCardProjetoEscolha).join('');
  if (!projetos.length) {
    html = '<div class="area-picker-card"><span class="area-picker-empty">Nenhum projeto nesta área ainda.</span></div>';
  }
  if (picker) picker.innerHTML = html;
  document.querySelectorAll('.content-area > section').forEach(section => {
    section.hidden = section !== tela;
  });
  const app = mainApp();
  if (app) app.classList.add('sem-projeto');
  $('currentContextTitle').textContent = espaco.name;
  if (titulo) titulo.textContent = 'Projetos da área ' + espaco.name;
  const breadcrumbs = $('topbarBreadcrumbs');
  breadcrumbs.textContent = '';
  breadcrumbs.hidden = true;
  const equipe = $('spaceTeamBar');
  if (equipe) equipe.hidden = true;
  const ver = $('btnVerProjetos');
  if (ver) ver.hidden = true;
}

function renderBoardVazio() {
  const boardEl = $('board');
  const empty = $('boardEmpty');
  const semAreas = SPACES.length === 0;
  if (boardEl) boardEl.innerHTML = '';
  if (empty) {
    let titulo = 'Nenhum projeto por aqui';
    let descricao = 'Crie um projeto para organizar tarefas, sprints e prazos.';
    let acao = '';
    if (semAreas) {
      titulo = 'Comece criando uma área';
      descricao = 'Crie uma área para organizar seus projetos e pessoas.';
      if (IS_ADMIN) {
        acao = '<button type="button" class="btn btn-primary btn-sm" data-create-first-space>' +
          svgIcon('plus', 12) + ' Nova área</button>';
      } else {
        acao = '<p>Peça a um administrador para criar a primeira área.</p>';
      }
    } else if (IS_ADMIN) {
      acao = '<button type="button" class="btn btn-primary btn-sm" data-create-first-project>' +
        svgIcon('plus', 12) + ' Criar primeiro projeto</button>';
    } else {
      acao = '<p>Peça a um administrador para criar o primeiro projeto.</p>';
    }
    empty.hidden = false;
    empty.innerHTML = '<div class="empty-icon">' + svgIcon('inbox', 28) + '</div>' +
      '<h3>' + titulo + '</h3>' +
      '<p>' + descricao + '</p>' +
      acao;
  }
  $('currentContextTitle').textContent = 'Nenhum projeto cadastrado';
  const breadcrumbs = $('topbarBreadcrumbs');
  breadcrumbs.textContent = '';
  breadcrumbs.hidden = true;
  const equipe = $('spaceTeamBar');
  if (equipe) equipe.hidden = true;
  const resumo = $('boardSummary');
  if (resumo) {
    resumo.textContent = semAreas ? 'Crie uma área para começar.' : 'Crie um projeto para começar.';
  }
  atualizarIndicadorRolagem();
}

function dicaArraste() {
  let dica = 'Arraste os cartões entre as colunas.';
  if (window.matchMedia('(pointer: coarse)').matches) {
    dica = 'Toque e segure um cartão para mover.';
  }
  return dica;
}

function atualizarResumoBoard() {
  const resumo = $('boardSummary');
  if (resumo) {
    const colunas = (BOARD && BOARD.columns) || [];
    let total = 0;
    let concluidas = 0;
    colunas.forEach(col => (col.tasks || []).forEach(t => {
      total += 1;
      if (t.completed_at) concluidas += 1;
    }));
    const ativos = filtrosAtivos();
    let texto = '';
    if (total === 0) {
      if (ativos) {
        texto = 'Nenhuma tarefa corresponde aos filtros atuais.';
      } else {
        texto = 'Nenhuma tarefa ainda. Use "Nova Tarefa" para começar.';
      }
    } else {
      texto = total + (total === 1 ? ' tarefa' : ' tarefas');
      if (concluidas) {
        texto += ' · ' + concluidas + (concluidas === 1 ? ' concluída' : ' concluídas');
      }
      if (ativos) {
        texto += ' · ' + ativos + (ativos === 1 ? ' filtro ativo' : ' filtros ativos');
      }
      texto += ' · ' + dicaArraste();
    }
    resumo.textContent = texto;
  }
}

function atualizarIndicadorRolagem() {
  const shell = $('boardShell');
  const board = $('board');
  if (shell && board) {
    shell.classList.toggle('pode-rolar', board.scrollWidth > board.clientWidth + 4);
  }
}

function renderBoardSkeleton() {
  const boardEl = $('board');
  const empty = $('boardEmpty');
  if (boardEl) {
    const coluna = '<div class="column">' +
      '<div class="column-head"><span class="skeleton-line" style="width:45%"></span></div>' +
      '<div class="column-body">' +
        '<div class="skeleton-card"></div>' +
        '<div class="skeleton-card"></div>' +
        '<div class="skeleton-card"></div>' +
      '</div>' +
    '</div>';
    boardEl.innerHTML = coluna + coluna + coluna + coluna;
  }
  if (empty) empty.hidden = true;
  const resumo = $('boardSummary');
  if (resumo) resumo.textContent = 'Carregando tarefas...';
  atualizarIndicadorRolagem();
}

function renderColuna(col) {
  const tarefas = col.tasks || [];
  let corpo = tarefas.map(renderCard).join('');
  if (!tarefas.length) {
    let botao = '';
    if (IS_ADMIN) {
      botao = '<button type="button" class="btn btn-sm" data-add-column="' + col.id + '">' +
        svgIcon('plus', 12) + ' Adicionar tarefa</button>';
    }
    corpo = '<div class="column-empty"><div>Arraste tarefas para cá.</div>' + botao + '</div>';
  }
  const quickAdd =
    '<div class="col-quick-add">' +
      '<button type="button" class="btn-quick-add" data-show-quick-add="' + col.id + '">' +
        svgIcon('plus', 12) + ' Nova tarefa rápida' +
      '</button>' +
      '<div class="quick-add-form" id="quickAddForm-' + col.id + '">' +
        '<textarea class="quick-add-input" id="quickAddInput-' + col.id + '" rows="2" placeholder="O que precisa ser feito? (Enter cria)"></textarea>' +
        '<div class="quick-add-actions">' +
          '<button type="button" class="btn btn-sm btn-ghost" data-cancel-quick-add="' + col.id + '">Cancelar</button>' +
          '<button type="button" class="btn btn-sm btn-primary" data-submit-quick-add="' + col.id + '">Criar</button>' +
        '</div>' +
      '</div>' +
    '</div>';

  return '<div class="column" data-column-id="' + col.id + '">' +
    '<div class="column-head">' +
      '<h3>' + esc(col.name) + '</h3>' +
      '<span class="col-count">' + tarefas.length + '</span>' +
      '<button type="button" class="icon-btn" data-add-column="' + col.id + '" title="Adicionar tarefa" aria-label="Adicionar tarefa em ' + esc(col.name) + '">' +
        svgIcon('plus', 14) +
      '</button>' +
    '</div>' +
    '<div class="column-body" data-drop-column="' + col.id + '">' + corpo + '</div>' +
    quickAdd +
  '</div>';
}

function renderBoard() {
  const boardEl = $('board');
  const empty = $('boardEmpty');
  if (empty) empty.hidden = true;
  if (boardEl) {
    const colunas = (BOARD && BOARD.columns) || [];
    if (!colunas.length) {
      boardEl.innerHTML = '<div class="empty" style="flex:1;">' +
        '<div class="empty-icon">' + svgIcon('inbox', 28) + '</div>' +
        '<h3>Sem colunas configuradas</h3>' +
        '<p>Este projeto ainda não tem colunas. Peça a um administrador para configurar o quadro.</p>' +
      '</div>';
    } else {
      boardEl.innerHTML = colunas.map(renderColuna).join('');
    }
  }
  atualizarResumoBoard();
  atualizarIndicadorRolagem();
}

function comoArray(valor) {
  let resultado = [];
  if (Array.isArray(valor)) resultado = valor;
  return resultado;
}

function cartaoArrastavel() {
  let permitido = true;
  if (window.matchMedia && window.matchMedia('(hover:none)').matches) permitido = false;
  return permitido;
}

function responsaveisDaTarefa(t) {
  const lista = [];
  const vistos = new Set();
  const candidatos = comoArray(t.assignees).concat(
    comoArray(t.assignee_member_ids).map(id => ({ type: 'member', id: id, name: 'Pessoa #' + id }))
  );
  if (t.assignee && t.assignee.type === 'member') candidatos.push(t.assignee);
  candidatos.forEach(item => {
    if (item && item.type === 'member' && item.id != null && !vistos.has(item.id)) {
      vistos.add(item.id);
      lista.push(item);
    }
  });
  return lista;
}

function htmlResponsaveis(t) {
  let html = '';
  const pessoas = responsaveisDaTarefa(t);
  if (pessoas.length) {
    html = pessoas.map(a =>
      '<span class="chip chip-assignee" title="Responsável">' + esc(a.name || ('#' + a.id)) + '</span>'
    ).join('');
  } else if (t.assignee && t.assignee.type === 'team') {
    html = '<span class="chip chip-assignee" title="Responsável (equipe)">' + esc(t.assignee.name) + '</span>';
  }
  return html;
}

function textoResponsaveis(t) {
  let texto = 'Sem responsável';
  const pessoas = responsaveisDaTarefa(t);
  if (pessoas.length) {
    texto = pessoas.map(a => a.name || ('#' + a.id)).join(', ');
  } else if (t.assignee && t.assignee.type === 'team') {
    texto = t.assignee.name;
  }
  return texto;
}

function renderCard(t) {
  const pMeta = PRIORITY_META[t.priority] || PRIORITY_META.media;
  const dot = '<span class="priority-dot" style="background:' + pMeta.color + '" title="Prioridade ' + esc(pMeta.label) + '"></span>';
  const doneClass = t.completed_at ? ' done' : '';

  let meta = htmlResponsaveis(t);
  if (t.labels && t.labels.length) {
    meta += t.labels.map(l =>
      '<span class="chip chip-label" style="color:' + esc(l.color) + '">' + esc(l.name) + '</span>'
    ).join('');
  }
  if (t.due_date) {
    const hojeStr = new Date().toISOString().slice(0, 10);
    let prazoClass = 'due';
    if (t.overdue) prazoClass += ' overdue';
    else if (t.due_date === hojeStr) prazoClass += ' today';
    meta += '<span class="' + prazoClass + '" title="Prazo final">' + svgIcon('calendar', 12) + ' ' + fmtData(t.due_date) + '</span>';
  }
  if (t.checklist_total) {
    const allDone = t.checklist_done === t.checklist_total;
    meta += '<span class="chip chip-checklist' + (allDone ? ' done' : '') + '" title="Checklist">' + svgIcon('check', 12) + ' ' + t.checklist_done + '/' + t.checklist_total + '</span>';
  }
  if (t.blocked_by && t.blocked_by.length) {
    meta += '<span class="chip chip-blocked" title="Bloqueada por ' + t.blocked_by.length + ' tarefa(s)">' + svgIcon('alert', 12) + ' Bloqueada</span>';
  }
  if (t.estimate) {
    meta += '<span class="chip chip-assignee" title="Estimativa">' + t.estimate + ' pts</span>';
  }
  if (t.link_count) {
    meta += '<span title="Links externos">' + svgIcon('link', 12) + ' ' + t.link_count + '</span>';
  }
  if (t.comment_count) {
    meta += '<span title="Comentários">' + svgIcon('message', 12) + ' ' + t.comment_count + '</span>';
  }

  const titulo = esc(t.title);
  return (
    '<div class="card" draggable="' + (cartaoArrastavel() ? 'true' : 'false') + '" data-task-id="' + t.id + '" tabindex="0" role="button" aria-label="Abrir tarefa: ' + titulo + '" title="' + titulo + '">' +
      '<div class="card-top">' +
        dot +
        '<div class="card-title' + doneClass + '">' + titulo + '</div>' +
        '<span class="card-grip" aria-hidden="true">' + svgIcon('grip', 14) + '</span>' +
      '</div>' +
      (meta ? '<div class="card-meta">' + meta + '</div>' : '') +
    '</div>'
  );
}

function renderBacklog() {
  const list = $('backlog');
  if (list) {
    if (!BACKLOG || !BACKLOG.length) {
      const ativos = filtrosAtivos();
      let mensagem = 'Backlog vazio. Crie tarefas para organizar demandas futuras.';
      let acao = '<button type="button" class="btn btn-primary btn-sm" data-empty-backlog>' +
        svgIcon('plus', 12) + ' Criar tarefa</button>';
      if (ativos) {
        mensagem = 'Nenhuma tarefa no backlog com os filtros atuais.';
        acao = '<button type="button" class="btn btn-sm" data-limpar-filtros>Limpar filtros</button>';
      }
      list.innerHTML = '<div class="empty">' +
        '<div class="empty-icon">' + svgIcon('inbox', 28) + '</div>' +
        '<h3>Backlog</h3>' +
        '<p>' + mensagem + '</p>' +
        acao +
      '</div>';
    } else {
      list.innerHTML = BACKLOG.map(t => {
        const pMeta = PRIORITY_META[t.priority] || PRIORITY_META.media;
        const dot = '<span class="priority-dot" style="background:' + pMeta.color + '"></span>';
        const resp = htmlResponsaveis(t);
        const prazo = t.due_date
          ? '<span class="due' + (t.overdue ? ' overdue' : '') + '">' + svgIcon('calendar', 12) + ' ' + fmtData(t.due_date) + '</span>'
          : '';
        const sprintOpts = '<option value="">Sem sprint</option>' +
          SPRINTS.filter(s => s.status !== 'closed').map(s =>
            '<option value="' + s.id + '"' + (s.id === t.sprint_id ? ' selected' : '') + '>' + esc(s.name) + '</option>'
          ).join('');

        return (
          '<div class="backlog-row" data-task-id="' + t.id + '">' +
            '<span class="drag-handle" aria-hidden="true">' + svgIcon('grip', 14) + '</span>' +
            dot +
            '<button type="button" class="title" data-open-task="' + t.id + '" title="' + esc(t.title) + '">' + esc(t.title) + '</button>' +
            resp + prazo +
            '<select data-sprint-task="' + t.id + '" aria-label="Sprint da tarefa">' + sprintOpts + '</select>' +
            '<button type="button" class="btn btn-sm" data-to-board="' + t.id + '">' +
              svgIcon('arrowRight', 12) + ' Board' +
            '</button>' +
          '</div>'
        );
      }).join('');
    }
  }
}

function tarefasDaLista() {
  const tarefas = [];
  const colunas = BOARD && BOARD.columns ? BOARD.columns : [];
  colunas.forEach(coluna => {
    (coluna.tasks || []).forEach(tarefa => {
      tarefa._columnName = coluna.name;
      tarefas.push(tarefa);
    });
  });
  (BACKLOG || []).forEach(tarefa => {
    tarefa._columnName = 'Backlog';
    tarefas.push(tarefa);
  });
  return tarefas;
}

function renderTaskList() {
  const container = $('taskList');
  if (!container) return;
  const tarefas = tarefasDaLista();
  if (!tarefas.length) {
    container.innerHTML = '<div class="empty"><h3>Nenhuma tarefa encontrada</h3><p>Ajuste os filtros ou crie uma nova tarefa.</p></div>';
  } else {
    const linhas = tarefas.map(tarefa => {
      const prioridade = PRIORITY_META[tarefa.priority] || PRIORITY_META.media;
      let prazo = '—';
      if (tarefa.due_date) prazo = fmtData(tarefa.due_date);
      if (tarefa.overdue) prazo = 'Atrasada · ' + prazo;
      const responsavel = textoResponsaveis(tarefa);
      return '<div class="task-list-row">' +
        '<input type="checkbox" class="task-list-check" data-select-task="' + tarefa.id + '"' + (SELECTED_TASK_IDS.has(tarefa.id) ? ' checked' : '') + ' aria-label="Selecionar ' + esc(tarefa.title) + '">' +
        '<button type="button" class="task-list-title" data-open-task="' + tarefa.id + '" title="' + esc(tarefa.title) + '">' + esc(tarefa.title) + '</button>' +
        '<span class="task-list-muted">' + esc(tarefa._columnName || '—') + '</span>' +
        '<span class="task-list-muted">' + esc(responsavel) + '</span>' +
        '<span class="chip" style="color:' + esc(prioridade.color) + '">' + esc(prioridade.label) + '</span>' +
        '<span class="task-list-muted' + (tarefa.overdue ? ' overdue' : '') + '">' + esc(prazo) + '</span>' +
      '</div>';
    }).join('');
    container.innerHTML = '<div class="task-list-head"><span></span><span>Tarefa</span><span>Status</span><span>Responsável</span><span>Prioridade</span><span>Prazo</span></div>' + linhas;
  }
  renderBulkOptions();
  atualizarBulkBar();
}

function renderBulkOptions() {
  const select = $('bulkStatus');
  if (!select) return;
  const atual = select.value;
  let html = '<option value="" selected disabled>Escolha um status</option>';
  const colunas = BOARD && BOARD.columns ? BOARD.columns : [];
  html += colunas.map(coluna => '<option value="' + coluna.id + '">' + esc(coluna.name) + '</option>').join('');
  select.innerHTML = html;
  select.value = atual;
}

function atualizarBulkBar() {
  const bar = $('bulkBar');
  const count = $('bulkCount');
  if (!bar || !count) return;
  const total = SELECTED_TASK_IDS.size;
  bar.hidden = total === 0;
  count.textContent = total + (total === 1 ? ' selecionada' : ' selecionadas');
}

function limparSelecaoTarefas() {
  SELECTED_TASK_IDS.clear();
  atualizarBulkBar();
  renderTaskList();
}

async function aplicarEdicaoEmMassa() {
  const changes = {};
  const status = $('bulkStatus');
  const prioridade = $('bulkPriority');
  const prazo = $('bulkDue');
  if (status && status.value) changes.column_id = Number(status.value);
  if (prioridade && prioridade.value) changes.priority = prioridade.value;
  if (prazo && prazo.value) changes.due_date = prazo.value;
  if (!Object.keys(changes).length) {
    toast('Escolha pelo menos uma alteração.', true);
  } else {
    const r = await api(base() + '/tasks/bulk-update', {
      method: 'POST', headers: JSONHDR,
      body: JSON.stringify({ task_ids: Array.from(SELECTED_TASK_IDS), changes }),
    });
    if (!r.ok) toast((r.data && r.data.erro) || 'Falha ao atualizar tarefas.', true);
    else {
      toast(r.data.updated.length + ' tarefa(s) atualizada(s).');
      limparSelecaoTarefas();
      carregarProjeto();
    }
  }
}

function renderCalendar() {
  const container = $('calendar');
  if (!container) return;
  const ano = CALENDAR_CURSOR.getFullYear();
  const mes = CALENDAR_CURSOR.getMonth();
  const ultimoDia = new Date(ano, mes + 1, 0);
  const mesTexto = String(mes + 1).padStart(2, '0');
  const nomeMes = '01/' + mesTexto + '/' + ano + ' – ' +
    String(ultimoDia.getDate()).padStart(2, '0') + '/' + mesTexto + '/' + ano;
  const monthLabel = $('calendarMonth');
  if (monthLabel) monthLabel.textContent = nomeMes;
  const tarefasPorData = {};
  tarefasDaLista().filter(tarefa => tarefa.due_date).forEach(tarefa => {
    if (!tarefasPorData[tarefa.due_date]) tarefasPorData[tarefa.due_date] = [];
    tarefasPorData[tarefa.due_date].push(tarefa);
  });
  const primeiroDia = new Date(ano, mes, 1);
  const inicio = new Date(ano, mes, 1 - primeiroDia.getDay());
  let html = ['Dom', 'Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb'].map(dia => '<div class="calendar-weekday">' + dia + '</div>').join('');
  const hoje = new Date();
  const hojeKey = hoje.getFullYear() + '-' + String(hoje.getMonth() + 1).padStart(2, '0') + '-' + String(hoje.getDate()).padStart(2, '0');
  for (let indice = 0; indice < 42; indice += 1) {
    const data = new Date(inicio);
    data.setDate(inicio.getDate() + indice);
    const chave = data.getFullYear() + '-' + String(data.getMonth() + 1).padStart(2, '0') + '-' + String(data.getDate()).padStart(2, '0');
    const fora = data.getMonth() !== mes;
    const classeHoje = chave === hojeKey ? ' today' : '';
    const classeFora = fora ? ' outside-month' : '';
    const tarefas = tarefasPorData[chave] || [];
    const itens = tarefas.map(tarefa => {
      const meta = PRIORITY_META[tarefa.priority] || PRIORITY_META.media;
      return '<div class="calendar-task">' +
        '<span class="priority-dot" style="background:' + esc(meta.color) + '"></span>' +
        '<button type="button" class="calendar-task-title" data-open-task="' + tarefa.id + '" title="' + esc(tarefa.title) + '">' + esc(tarefa.title) + '</button>' +
      '</div>';
    }).join('');
    html += '<div class="calendar-day' + classeFora + classeHoje + '">' +
      '<div class="calendar-day-head"><span>' + data.getDate() + '</span><span>' + (tarefas.length || '') + '</span></div>' + itens +
    '</div>';
  }
  container.innerHTML = html;
}

function renderTaskTree() {
  const container = $('taskTree');
  if (!container) return;
  const tarefas = tarefasDaLista();
  if (!tarefas.length) {
    container.innerHTML = '<div class="empty"><h3>Nenhuma tarefa encontrada</h3><p>Crie tarefas ou ajuste os filtros atuais.</p></div>';
  } else {
    const porId = {};
    const filhos = {};
    tarefas.forEach(tarefa => { porId[tarefa.id] = tarefa; });
    tarefas.forEach(tarefa => {
      if (tarefa.parent_task_id && porId[tarefa.parent_task_id]) {
        if (!filhos[tarefa.parent_task_id]) filhos[tarefa.parent_task_id] = [];
        filhos[tarefa.parent_task_id].push(tarefa);
      }
    });
    const raizes = tarefas.filter(tarefa => (!tarefa.parent_task_id || !porId[tarefa.parent_task_id]) && !tarefa.completed_at);
    if (!raizes.length) {
      container.innerHTML = '<div class="empty"><h3>Árvore concluída</h3><p>Todas as tarefas principais deste projeto foram concluídas.</p></div>';
    } else {
    const nodes = [];
    const edges = [];
    let proximaFolha = 0;
    const largura = 260;
    const altura = 88;
    const distanciaVertical = 150;

    function posicionar(tarefa, nivel, ancestrais) {
      const descendentes = filhos[tarefa.id] || [];
      const recolhida = COLLAPSED_TREE_TASKS.has(tarefa.id);
      const ciclo = ancestrais.has(tarefa.id);
      let filhosVisiveis = [];
      if (!recolhida && !ciclo) filhosVisiveis = descendentes;
      const novosAncestrais = new Set(ancestrais);
      novosAncestrais.add(tarefa.id);
      let x = 0;
      if (filhosVisiveis.length) {
        const posicoes = filhosVisiveis.map(filho => posicionar(filho, nivel + 1, novosAncestrais));
        x = (posicoes[0] + posicoes[posicoes.length - 1]) / 2;
        posicoes.forEach(posicao => edges.push({ parent: tarefa, childX: posicao, childY: (nivel + 1) * distanciaVertical }));
      } else {
        x = proximaFolha * largura;
        proximaFolha += 1;
      }
      nodes.push({ tarefa, x, y: nivel * distanciaVertical, hasChildren: descendentes.length > 0, collapsed: recolhida });
      return x;
    }

    raizes.forEach(raiz => posicionar(raiz, 0, new Set()));
    const maxX = Math.max(largura, (proximaFolha + 1) * largura);
    const maxY = Math.max(altura, (nodes.reduce((maior, node) => Math.max(maior, node.y), 0) + distanciaVertical + altura));
    const linha = (x1, y1, x2, y2) => {
      const meio = y1 + ((y2 - y1) / 2);
      return '<path class="tree-svg-edge" d="M ' + x1 + ' ' + y1 + ' V ' + meio + ' H ' + x2 + ' V ' + y2 + '"/>';
    };
    let svg = '<svg class="tree-svg" width="' + (maxX * TREE_ZOOM) + '" height="' + (maxY * TREE_ZOOM) + '" viewBox="0 0 ' + maxX + ' ' + maxY + '" role="img" aria-label="Árvore hierárquica de tarefas"><g>';
    edges.forEach(edge => {
      const parentNode = nodes.find(node => node.tarefa.id === edge.parent.id);
      if (parentNode) svg += linha(parentNode.x + 120, parentNode.y + altura, edge.childX + 120, edge.childY);
    });
    nodes.forEach(node => {
      const tarefa = node.tarefa;
      const prioridade = PRIORITY_META[tarefa.priority] || PRIORITY_META.media;
      const indicador = node.hasChildren ? (node.collapsed ? '+' : '−') : '';
      const titulo = String(tarefa.title || '');
      const linhas = [];
      let restante = titulo;
      while (restante.length > 28) {
        let corte = restante.lastIndexOf(' ', 28);
        if (corte < 1) corte = 28;
        linhas.push(restante.slice(0, corte));
        restante = restante.slice(corte).trim();
      }
      linhas.push(restante);
      const estado = tarefa.completed_at ? ' done' : '';
      svg += '<g class="tree-svg-node' + estado + '" data-open-task="' + tarefa.id + '">' +
        '<rect x="' + node.x + '" y="' + node.y + '" width="240" height="' + altura + '" rx="10"/>' +
        '<rect class="tree-svg-priority" x="' + node.x + '" y="' + node.y + '" width="5" height="' + altura + '" rx="3" style="fill:' + esc(prioridade.color) + '"/>' +
        '<text class="tree-svg-toggle" data-toggle-tree="' + tarefa.id + '" x="' + (node.x + 16) + '" y="' + (node.y + 23) + '">' + esc(indicador) + '</text>' +
        '<text class="tree-svg-title" x="' + (node.x + 32) + '" y="' + (node.y + 25) + '">' + linhas.slice(0, 3).map((texto, indice) => '<tspan x="' + (node.x + 32) + '" dy="' + (indice ? 17 : 0) + '">' + esc(texto) + '</tspan>').join('') + '</text>' +
        '<text class="tree-svg-meta" x="' + (node.x + 16) + '" y="' + (node.y + 75) + '">' + esc(tarefa._columnName || 'Backlog') + (tarefa.due_date ? ' · ' + esc(fmtData(tarefa.due_date)) : '') + '</text>' +
      '</g>';
    });
    svg += '</g></svg>';
    container.innerHTML = '<div class="tree-toolbar"><span>Zoom</span><button class="btn btn-sm" data-tree-action="zoom-out">−</button><button class="btn btn-sm" data-tree-action="zoom-reset">100%</button><button class="btn btn-sm" data-tree-action="zoom-in">+</button><button class="btn btn-sm" data-tree-action="zoom-fit">Ajustar</button></div><div class="tree-svg-viewport">' + svg + '</div>';
    }
  }
}

function renderSprints() {
  const grid = $('sprints');
  if (grid) {
    if (!SPRINTS || !SPRINTS.length) {
      grid.innerHTML = '<div class="empty" style="grid-column:1/-1;">' +
        '<div class="empty-icon">' + svgIcon('zap', 28) + '</div>' +
        '<h3>Nenhuma sprint</h3>' +
        '<p>Crie a primeira sprint no formulário acima para planejar o trabalho.</p>' +
        '<button type="button" class="btn btn-sm" data-focus-sprint>Ir para o formulário</button>' +
      '</div>';
    } else {
      grid.innerHTML = SPRINTS.map(s => {
        const total = s.task_count || 0;
        const done = s.done_count || 0;
        const pct = total ? Math.round((done / total) * 100) : 0;
        const datas = (s.starts_on ? fmtData(s.starts_on) : '—') + ' até ' + (s.ends_on ? fmtData(s.ends_on) : '—');

        let actions = '';
        if (s.status === 'planned') {
          actions = '<button type="button" class="btn btn-sm btn-primary" data-start-sprint="' + s.id + '">' + svgIcon('zap', 12) + ' Iniciar sprint</button>';
        } else if (s.status === 'active') {
          actions = '<button type="button" class="btn btn-sm btn-danger" data-close-sprint="' + s.id + '">Encerrar sprint</button>';
        }

        return (
          '<div class="sprint-card ' + s.status + '">' +
            '<div class="sprint-head">' +
              '<h3>' + esc(s.name) + '</h3>' +
              '<span class="status ' + s.status + '">' + SPRINT_LABEL[s.status] + '</span>' +
            '</div>' +
            (s.goal ? '<div style="font-size:12px;color:var(--dim);margin-bottom:8px;">' + esc(s.goal) + '</div>' : '') +
            '<div style="font:12px var(--mono);color:var(--dim);margin-bottom:8px;">' + datas + '</div>' +
            '<div class="progress"><span style="width:' + pct + '%"></span></div>' +
            (total === 0 ? '<div class="sprint-empty-hint">Arraste tarefas do backlog para planejar esta sprint.</div>' : '') +
            '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:10px;flex-wrap:wrap;">' +
              '<span style="font:12px var(--mono);color:var(--dim);">' + done + '/' + total + ' concluídas (' + pct + '%)</span>' +
              actions +
            '</div>' +
          '</div>'
        );
      }).join('');
    }
  }
}

function metricaNumero(valor) {
  let numero = Number(valor);
  if (!isFinite(numero)) numero = 0;
  return numero;
}

function metricaMaximo(valores) {
  let maximo = 0;
  for (let i = 0; i < valores.length; i += 1) {
    const atual = metricaNumero(valores[i]);
    if (atual > maximo) maximo = atual;
  }
  if (maximo <= 0) maximo = 1;
  return maximo;
}

function metricaPercentual(parte, total) {
  let valor = 0;
  if (total > 0) {
    valor = Math.max(0, Math.min(100, metricaNumero(parte) / total * 100));
  }
  return Math.round(valor * 10) / 10;
}

function metricaCor(valor, fallback) {
  let cor = fallback;
  if (typeof valor === 'string') {
    const candidata = valor.trim();
    if (/^#[0-9a-fA-F]{3,8}$/.test(candidata)) cor = candidata;
  }
  return cor;
}

function cartaoMetrica(titulo, selo, conteudo, classeExtra) {
  let classe = '';
  if (classeExtra) classe = ' ' + classeExtra;
  let badge = '';
  if (selo) badge = '<span class="badge-accent">' + esc(selo) + '</span>';
  return '<section class="chart-card' + classe + '">' +
    '<div class="chart-head"><h3>' + esc(titulo) + '</h3>' + badge + '</div>' +
    conteudo +
  '</section>';
}

function cartaoKpi(titulo, valor, detalhe, classeExtra) {
  let classe = '';
  if (classeExtra) classe = ' ' + classeExtra;
  return '<div class="kpi-card' + classe + '">' +
    '<span class="kpi-label">' + esc(titulo) + '</span>' +
    '<strong class="kpi-value">' + esc(valor) + '</strong>' +
    '<span class="kpi-detail">' + esc(detalhe) + '</span>' +
  '</div>';
}

function cabecalhoSecaoMetricas(titulo, descricao, selo) {
  let badge = '';
  if (selo) badge = '<span class="badge">' + esc(selo) + '</span>';
  return '<div class="metrics-section-head">' +
    '<div><h3>' + esc(titulo) + '</h3><p>' + esc(descricao) + '</p></div>' +
    badge +
  '</div>';
}

function barrasHorizontais(itens, opcoes) {
  let html = '';
  if (itens && itens.length) {
    const valores = [];
    for (let i = 0; i < itens.length; i += 1) {
      valores.push(metricaNumero(itens[i][opcoes.valor]));
    }
    const maximo = metricaMaximo(valores);
    let linhas = '';
    for (let i = 0; i < itens.length; i += 1) {
      const item = itens[i];
      const valor = metricaNumero(item[opcoes.valor]);
      const largura = metricaPercentual(valor, maximo);
      const rotulo = esc(item[opcoes.rotulo] || '—');
      const detalhe = esc(opcoes.detalhe(item));
      const cor = metricaCor(opcoes.cor(item), 'var(--cyan)');
      linhas += '<div class="hbar-row">' +
        '<span class="hbar-label" title="' + rotulo + '">' + rotulo + '</span>' +
        '<span class="hbar-track"><span class="hbar-fill" style="width:' + largura + '%;background:' + cor + '"></span></span>' +
        '<span class="hbar-value">' + detalhe + '</span>' +
      '</div>';
    }
    html = '<div class="hbar-list">' + linhas + '</div>';
  } else {
    html = '<div class="chart-empty">Sem dados para este gráfico.</div>';
  }
  return html;
}

function graficoThroughput(serie) {
  let html = '';
  const dias = Array.isArray(serie) ? serie : [];
  if (!dias.length) {
    html = '<div class="chart-empty">Sem entregas registradas no período.</div>';
  } else {
    const valores = [];
    let total = 0;
    for (let i = 0; i < dias.length; i += 1) {
      const valor = metricaNumero(dias[i].completed);
      valores.push(valor);
      total += valor;
    }
    const maximo = metricaMaximo(valores);
    let barras = '';
    for (let i = 0; i < dias.length; i += 1) {
      const altura = Math.max(2, metricaPercentual(valores[i], maximo));
      const data = fmtData(dias[i].date);
      barras += '<div class="vbar" title="' + esc(fmtData(dias[i].date)) + ': ' + valores[i] + ' concluídas">' +
        '<span class="vbar-fill" style="height:' + altura + '%"></span>' +
        '<span class="vbar-label">' + esc(data) + '</span>' +
      '</div>';
    }
    html = '<div class="vchart"><div class="vchart-bars">' + barras + '</div>' +
      '<div class="chart-foot"><span>' + esc(fmtData(dias[0].date)) + '</span>' +
      '<span>Máx. ' + maximo + '/dia · Total ' + total + '</span>' +
      '<span>' + esc(fmtData(dias[dias.length - 1].date)) + '</span>' +
      '</div></div>';
  }
  return html;
}

function graficoBurndown(serie, sprint) {
  let html = '';
  const dias = Array.isArray(serie) ? serie : [];
  if (!dias.length) {
    html = '<div class="chart-empty">Sem sprint ativa com prazo definido.</div>';
  } else {
    const valores = [];
    for (let i = 0; i < dias.length; i += 1) {
      valores.push(metricaNumero(dias[i].remaining));
    }
    const maximo = metricaMaximo(valores);
    const largura = 320;
    const altura = 110;
    let pontos = '';
    let ideal = '';
    for (let i = 0; i < dias.length; i += 1) {
      let x = 0;
      if (dias.length > 1) x = i / (dias.length - 1) * largura;
      let restanteIdeal = 0;
      if (dias.length > 1) restanteIdeal = dias.length - 1 - i;
      const y = altura - metricaPercentual(valores[i], maximo) / 100 * altura;
      const yIdeal = altura - metricaPercentual(restanteIdeal, dias.length - 1) / 100 * altura;
      let separador = '';
      if (i > 0) separador = ' ';
      pontos += separador + x.toFixed(1) + ',' + y.toFixed(1);
      ideal += separador + x.toFixed(1) + ',' + yIdeal.toFixed(1);
    }
    const area = 'M0,' + altura + ' L' + pontos.split(' ').join(' L') + ' L' + largura + ',' + altura + ' Z';
    const restante = valores[valores.length - 1];
    let nota = '';
    if (sprint && sprint.name) nota = '<div class="chart-note">' + esc(sprint.name) + '</div>';
    html = '<div class="linechart">' +
      '<svg viewBox="0 0 320 110" preserveAspectRatio="none" role="img" aria-label="Tarefas restantes na sprint">' +
        '<path class="lc-area" d="' + area + '"></path>' +
        '<polyline class="lc-ideal" points="' + ideal + '"></polyline>' +
        '<polyline class="lc-line" points="' + pontos + '"></polyline>' +
      '</svg>' +
      '<div class="chart-foot"><span>' + esc(fmtData(dias[0].date)) + '</span>' +
      '<span>' + restante + ' restante(s)</span>' +
      '<span>' + esc(fmtData(dias[dias.length - 1].date)) + '</span>' +
      '</div>' + nota +
    '</div>';
  }
  return html;
}

function graficoPrioridades(serie) {
  let html = '';
  const itens = Array.isArray(serie) ? serie : [];
  let total = 0;
  for (let i = 0; i < itens.length; i += 1) {
    total += metricaNumero(itens[i].count);
  }
  if (total <= 0) {
    html = '<div class="chart-empty">Sem tarefas por prioridade.</div>';
  } else {
    const circ = 314.2;
    let offset = 0;
    let arcos = '';
    let legenda = '';
    for (let i = 0; i < itens.length; i += 1) {
      const item = itens[i];
      const valor = metricaNumero(item.count);
      if (valor > 0) {
        const meta = PRIORITY_META[item.priority] || { label: item.priority, color: '#9a9aa4' };
        const comprimento = valor / total * circ;
        arcos += '<circle cx="60" cy="60" r="50" stroke="' + esc(meta.color) + '"' +
          ' stroke-dasharray="' + comprimento.toFixed(1) + ' ' + circ.toFixed(1) + '"' +
          ' stroke-dashoffset="' + (-offset).toFixed(1) + '"></circle>';
        legenda += '<li><span class="legend-dot" style="background:' + esc(meta.color) + '"></span>' +
          '<span>' + esc(meta.label) + '</span><b>' + valor + '</b></li>';
        offset += comprimento;
      }
    }
    html = '<div class="donut-layout">' +
      '<div class="donut-wrap"><svg class="donut" viewBox="0 0 120 120" role="img" aria-label="Distribuição por prioridade">' +
      '<circle class="donut-track" cx="60" cy="60" r="50"></circle>' + arcos +
      '</svg><div class="donut-center"><strong>' + total + '</strong><span>tarefas</span></div></div>' +
      '<ul class="donut-legend">' + legenda + '</ul></div>';
  }
  return html;
}

function cartaoPrazos(prazos, atrasadas) {
  const dados = prazos || {};
  const iminentes = Array.isArray(dados.upcoming) ? dados.upcoming : [];
  let itens = '';
  for (let i = 0; i < iminentes.length; i += 1) {
    const tarefa = iminentes[i];
    itens += '<li>' +
      '<span class="deadline-date">' + esc(fmtData(tarefa.due_date)) + '</span>' +
      '<span class="deadline-title" title="' + esc(tarefa.title) + '">' + esc(tarefa.title) + '</span>' +
      '<span class="deadline-project">' + esc(tarefa.priority) + '</span>' +
    '</li>';
  }
  if (!itens) itens = '<li class="chart-empty-inline">Nenhum prazo próximo.</li>';
  return '<div class="deadline-counts">' +
      '<div><strong class="text-red">' + esc(metricaNumero(atrasadas)) + '</strong><span>atrasadas</span></div>' +
      '<div><strong class="text-yellow">' + esc(metricaNumero(dados.soon)) + '</strong><span>vence em 7d</span></div>' +
      '<div><strong class="text-dim">' + esc(metricaNumero(dados.without_due)) + '</strong><span>sem prazo</span></div>' +
    '</div>' +
    '<ul class="deadline-list">' + itens + '</ul>';
}

function cartaoWip(wip, aging, dependencias) {
  const idade = aging || {};
  const dep = dependencias || {};
  let nota = 'Tarefa mais antiga: ' + metricaNumero(idade.oldest_days) + ' dia(s)';
  if (metricaNumero(dep.blocked) > 0) {
    nota += ' · ' + metricaNumero(dep.blocked) + ' bloqueada(s)';
  }
  return barrasHorizontais(wip || [], {
    valor: 'open',
    rotulo: 'name',
    cor: function () { return '#f1c21b'; },
    detalhe: function (item) {
      let texto = metricaNumero(item.open) + ' aberta(s)';
      if (metricaNumero(item.oldest_days) > 0) {
        texto += ' · ' + metricaNumero(item.oldest_days) + 'd';
      }
      return texto;
    },
  }) + '<div class="chart-note">' + esc(nota) + '</div>';
}

function cartaoPontualidade(pontualidade) {
  const dados = pontualidade || {};
  const noPrazo = metricaNumero(dados.on_time);
  const atrasados = metricaNumero(dados.late);
  const semPrazo = metricaNumero(dados.without_due);
  let base = noPrazo + atrasados + semPrazo;
  if (base <= 0) base = 1;
  return '<div class="stack-bar">' +
      '<span class="seg done" style="width:' + metricaPercentual(noPrazo, base) + '%"></span>' +
      '<span class="seg overdue" style="width:' + metricaPercentual(atrasados, base) + '%"></span>' +
      '<span class="seg muted" style="width:' + metricaPercentual(semPrazo, base) + '%"></span>' +
    '</div>' +
    '<ul class="donut-legend compact">' +
      '<li><span class="legend-dot done"></span><span>No prazo</span><b>' + noPrazo + '</b></li>' +
      '<li><span class="legend-dot overdue"></span><span>Com atraso</span><b>' + atrasados + '</b></li>' +
      '<li><span class="legend-dot muted"></span><span>Sem prazo</span><b>' + semPrazo + '</b></li>' +
    '</ul>';
}

function chipsEtiquetas(itens) {
  let html = '<div class="label-chips">';
  const etiquetas = Array.isArray(itens) ? itens : [];
  for (let i = 0; i < etiquetas.length; i += 1) {
    const etiqueta = etiquetas[i];
    const cor = metricaCor(etiqueta.color, 'var(--cyan)');
    html += '<span class="label-chip">' +
      '<span class="label-dot" style="background:' + cor + '"></span>' +
      esc(etiqueta.name) + ' <b>' + metricaNumero(etiqueta.count) + '</b>' +
    '</span>';
  }
  if (!etiquetas.length) {
    html += '<span class="chart-empty-inline">Nenhuma etiqueta em uso.</span>';
  }
  return html + '</div>';
}

function cartaoEsforco(esforco) {
  const dados = esforco || {};
  const horas = metricaNumero(dados.tracked_hours);
  const pontos = metricaNumero(dados.estimated_points);
  let nota = 'Sem registros de tempo neste projeto.';
  if (metricaNumero(dados.tasks_with_time) > 0) {
    nota = metricaNumero(dados.tasks_with_time) + ' tarefa(s) com tempo registrado';
  }
  const linhas = barrasHorizontais(dados.by_member || [], {
    valor: 'hours',
    rotulo: 'name',
    cor: function (item) { return item.color; },
    detalhe: function (item) { return metricaNumero(item.hours) + 'h'; },
  });
  return '<div class="effort-summary">' +
      '<div><strong>' + horas + 'h</strong><span>tempo registrado</span></div>' +
      '<div><strong>' + pontos + '</strong><span>pontos estimados</span></div>' +
    '</div>' + linhas + '<div class="chart-note">' + esc(nota) + '</div>';
}

function painelMetricasProjeto(dados) {
  const t = dados.totals || {};
  const total = metricaNumero(t.total);
  const taxaEntrega = metricaPercentual(t.done, total);
  const kpis =
    '<div class="metrics-kpis">' +
      cartaoKpi('Total de tarefas', total, 'no projeto', '') +
      cartaoKpi('Concluídas', metricaNumero(t.done), taxaEntrega + '% de entrega', 'ok') +
      cartaoKpi('Em aberto', metricaNumero(t.open), 'aguardando conclusão', 'info') +
      cartaoKpi('Atrasadas', metricaNumero(t.overdue), 'requer atenção', 'alert') +
    '</div>';

  let nomeSprint = 'sem sprint ativa';
  if (dados.active_sprint && dados.active_sprint.name) {
    nomeSprint = dados.active_sprint.name;
  }
  const throughput = cartaoMetrica(
    'Entregas por dia',
    'últimos ' + (dados.throughput || []).length + ' dias',
    graficoThroughput(dados.throughput),
    'wide'
  );
  let notaPrevisao = '';
  const previsao = dados.forecast || {};
  if (previsao.eta) {
    notaPrevisao = '<div class="chart-note">Previsão: ' + esc(fmtData(previsao.eta)) +
      ' · média ' + metricaNumero(previsao.average_per_day) + '/dia</div>';
  }
  const burndown = cartaoMetrica(
    'Burn-down da sprint',
    nomeSprint,
    graficoBurndown(dados.burndown, dados.active_sprint) + notaPrevisao,
    ''
  );
  const colunas = cartaoMetrica(
    'Fluxo por coluna',
    'kanban',
    barrasHorizontais(dados.by_column || [], {
      valor: 'count',
      rotulo: 'name',
      cor: function () { return '#3ddbd9'; },
      detalhe: function (item) { return metricaNumero(item.count) + ' tarefa(s)'; },
    }),
    ''
  );
  const prioridades = cartaoMetrica(
    'Prioridades',
    'distribuição',
    graficoPrioridades(dados.by_priority),
    ''
  );
  const carga = cartaoMetrica(
    'Carga de trabalho',
    'pessoas e equipes',
    barrasHorizontais(dados.workload || [], {
      valor: 'estimate',
      rotulo: 'name',
      cor: function (item) { return item.color; },
      detalhe: function (item) {
        return metricaNumero(item.estimate) + ' pts · ' + metricaNumero(item.count) + ' tarefa(s)';
      },
    }),
    ''
  );
  let cicloTexto = 'sem concluídas';
  if (dados.cycle_time_days !== null && dados.cycle_time_days !== undefined) {
    cicloTexto = 'tempo médio: ' + metricaNumero(dados.cycle_time_days) + ' dia(s)';
  }
  const velocidade = cartaoMetrica(
    'Velocidade das sprints',
    (dados.velocity || []).length + ' encerrada(s)',
    barrasHorizontais(dados.velocity || [], {
      valor: 'done',
      rotulo: 'name',
      cor: function () { return '#42be65'; },
      detalhe: function (item) { return metricaNumero(item.done) + ' concluídas'; },
    }) + '<div class="chart-note">' + cicloTexto + '</div>',
    ''
  );
  const prazos = cartaoMetrica(
    'Prazos e atenção',
    'próximos 7 dias',
    cartaoPrazos(dados.deadlines, t.overdue),
    ''
  );
  const wip = cartaoMetrica(
    'WIP e idade das tarefas',
    'gargalos',
    cartaoWip(dados.wip, dados.aging, dados.dependencies),
    ''
  );
  const pontualidade = cartaoMetrica(
    'Pontualidade',
    'entregas',
    cartaoPontualidade(dados.punctuality),
    ''
  );
  const etiquetas = cartaoMetrica(
    'Etiquetas',
    'distribuição',
    chipsEtiquetas(dados.by_label),
    ''
  );
  const esforco = cartaoMetrica(
    'Esforço registrado',
    'horas vs pontos',
    cartaoEsforco(dados.effort),
    ''
  );
  const semana = cartaoMetrica(
    'Entregas por dia da semana',
    'padrão da equipe',
    barrasHorizontais(dados.deliveries_by_weekday || [], {
      valor: 'count',
      rotulo: 'day',
      cor: function () { return '#be95ff'; },
      detalhe: function (item) { return metricaNumero(item.count) + ' entrega(s)'; },
    }),
    ''
  );
  const timesheetCard = cartaoMetrica(
    'Timesheet semanal',
    'horas por pessoa',
    '<div class="ts-metric">' +
      '<span class="ts-metric-icon" aria-hidden="true">' +
        '<svg class="svg-icon" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"></circle><path d="M12 7v5l3.5 2"></path></svg>' +
      '</span>' +
      '<span class="ts-metric-text"><strong>Apontamentos manuais e cronômetros</strong>' +
      '<span>Resumo por pessoa, projeto e tarefa, com exportação em CSV.</span></span>' +
      '<button type="button" class="btn btn-sm" data-open-timesheet>Abrir timesheet</button>' +
    '</div>',
    ''
  );

  const visaoGeral = '<section class="metrics-group" style="--group-accent: var(--cyan);">' +
    cabecalhoSecaoMetricas('Visão geral', 'Volume e ritmo de entrega do projeto', 'tempo real') +
    kpis +
    '<div class="metrics-charts">' + throughput + '</div>' +
  '</section>';
  const fluxoPrazos = '<section class="metrics-group" style="--group-accent: var(--yellow);">' +
    cabecalhoSecaoMetricas('Fluxo e prazos', 'Como o trabalho avança e onde ele se acumula', 'kanban e sprint') +
    '<div class="metrics-charts">' + burndown + prazos + wip + colunas + '</div>' +
  '</section>';
  const distribuicao = '<section class="metrics-group" style="--group-accent: var(--purple);">' +
    cabecalhoSecaoMetricas('Distribuição e qualidade', 'Prioridades, etiquetas e padrão das entregas', 'qualidade') +
    '<div class="metrics-charts">' + pontualidade + prioridades + etiquetas + semana + '</div>' +
  '</section>';
  const pessoasEsforco = '<section class="metrics-group" style="--group-accent: var(--green);">' +
    cabecalhoSecaoMetricas('Pessoas e esforço', 'Carga, tempo registrado e histórico de sprints', 'equipe') +
    '<div class="metrics-charts">' + carga + esforco + velocidade + timesheetCard + '</div>' +
  '</section>';

  return '<div class="metrics-dashboard">' + visaoGeral + fluxoPrazos +
    distribuicao + pessoasEsforco + '</div>';
}

async function carregarMetricas() {
  const container = $('metrics');
  if (container) {
    container.innerHTML = '<div class="empty">Carregando métricas...</div>';
    const r = await api(base() + '/projects/' + currentProjectId + '/metrics');
    if (!r.ok || !r.data) {
      container.innerHTML = '<div class="empty">' +
        '<div class="empty-icon">' + svgIcon('chart', 28) + '</div>' +
        '<h3>Erro ao carregar métricas</h3>' +
        '<p>Tente novamente em instantes.</p>' +
        '<button type="button" class="btn btn-sm" data-retry-metrics>Tentar novamente</button>' +
      '</div>';
    } else {
      const t = r.data.totals || {};
      if (!t.total) {
        container.innerHTML = '<div class="empty">' +
          '<div class="empty-icon">' + svgIcon('chart', 28) + '</div>' +
          '<h3>Sem dados ainda</h3>' +
          '<p>Crie tarefas para acompanhar o progresso do projeto.</p>' +
        '</div>';
      } else {
        container.innerHTML = painelMetricasProjeto(r.data);
      }
    }
  }
}

async function carregarAtividade() {
  const container = $('activity');
  if (container) {
    container.innerHTML = '<div class="empty">Carregando atividade...</div>';
    const r = await api(base() + '/projects/' + currentProjectId + '/activity');
    if (!r.ok || !r.data || !r.data.length) {
      container.innerHTML = '<div class="empty">' +
        '<div class="empty-icon">' + svgIcon('activity', 28) + '</div>' +
        '<h3>Nenhuma atividade</h3>' +
        '<p>As ações do projeto aparecerão aqui conforme a equipe trabalhar.</p>' +
      '</div>';
    } else {
      container.innerHTML = r.data.map(a => {
        const acao = ACTION_LABEL[a.action] || a.action;
        const ator = a.actor || a.actor_name || 'Alguém';
        const alvo = a.payload && a.payload.name ? ' ' + esc(a.payload.name) : '';
        return (
          '<div class="comment-box">' +
            '<div class="comment-meta"><strong>' + esc(ator) + '</strong> ' + esc(acao) + alvo + ' · ' + fmtDataHora(a.created_at) + '</div>' +
          '</div>'
        );
      }).join('');
    }
  }
}

// ─── Modal de Tarefa (Enxuto: Prazo final, sem horas e sem escala) ──────────

function novaTarefa(defaultColumnId) {
  TASK_EDIT = {
    id: null, isNew: true, defaultColumnId: defaultColumnId,
    title: '', description: '', priority: 'media',
    column_id: defaultColumnId, sprint_id: null,
     assignee_member_id: null, assignee_team_id: null,
     parent_task_id: null,
    due_date: null, labels: [], checklist: [], links: [], comments: [],
    version: 0,
  };
  $('taskModalTitle').textContent = 'Nova tarefa';
  $('taskModalMeta').textContent = '';
  $('taskDelete').hidden = true;
  renderTaskModal();
  $('taskOverlay').hidden = false;
  setTimeout(() => { const el = $('tTitle'); if (el) el.focus(); }, 30);
}

async function abrirTarefa(taskId) {
  const r = await api(base() + '/tasks/' + taskId);
  if (!r.ok) { toast((r.data && r.data.erro) || 'Tarefa não encontrada.', true); return; }
  TASK_EDIT = r.data;
  TASK_EDIT.isNew = false;
  $('taskModalTitle').textContent = 'Editar tarefa #' + taskId;
  $('taskModalMeta').textContent = 'versão ' + (r.data.version || 1);
  $('taskDelete').hidden = false;
  renderTaskModal();
  $('taskOverlay').hidden = false;
}

function fecharTarefa() {
  $('taskOverlay').hidden = true;
  TASK_EDIT = null;
  if (TIMER_INTERVAL) {
    clearInterval(TIMER_INTERVAL);
    TIMER_INTERVAL = null;
  }
}

function novaSubtarefa(parentTaskId) {
  const tarefaPai = TASK_CACHE[parentTaskId];
  let colunaPadrao = null;
  if (tarefaPai && tarefaPai.column_id) {
    colunaPadrao = tarefaPai.column_id;
  }
  novaTarefa(colunaPadrao);
  TASK_EDIT.parent_task_id = parentTaskId;
  const parent = $('tParent');
  if (parent) parent.value = String(parentTaskId);
  const title = $('taskModalTitle');
  if (title) title.textContent = 'Nova subtarefa';
}

function renderTaskModal() {
  const t = TASK_EDIT;
  if (!t) return;
  if (TIMER_INTERVAL) {
    clearInterval(TIMER_INTERVAL);
    TIMER_INTERVAL = null;
  }
  let tipo = 'none';
  if (t.assignee_team_id) tipo = 'team';
  else if ((t.assignee_member_ids || []).length || t.assignee_member_id) tipo = 'member';
  const pessoas = membrosProjetoRelevantes();
  const pessoasIds = new Set(pessoas.map(m => m.id));
  const selecionados = new Set(t.assignee_member_ids || []);
  if (t.assignee_member_id) selecionados.add(t.assignee_member_id);
  (t.assignees || []).forEach(a => {
    if (a && a.type === 'member') selecionados.add(a.id);
  });
  selecionados.forEach(id => {
    if (!pessoasIds.has(id)) {
      const atual = MEMBERS.find(m => m.id === id);
      if (atual) pessoas.push({ id: atual.id, name: atual.name, color: atual.color, total: atual.total });
      else {
        const info = (t.assignees || []).find(a => a && a.type === 'member' && a.id === id);
        if (info) pessoas.push({ id: info.id, name: info.name, color: info.color });
      }
    }
  });
  const membrosPick = pessoas.map(m => {
    let dispInfo = '';
    if (m.total != null) {
      dispInfo = ' <small style="color:var(--dim);">' + m.total + 'h livres/sem</small>';
    }
    const marcado = selecionados.has(m.id) ? ' checked' : '';
    return '<label class="assignee-pick-item">' +
      '<input type="checkbox" class="assignee-check" value="' + m.id + '"' + marcado + '>' +
      '<span>' + esc(m.name) + '</span>' + dispInfo + '</label>';
  }).join('') || '<div class="assignee-pick-empty">Nenhuma pessoa relevante neste projeto.</div>';
  const timesOpt = TEAMS.map(time =>
    '<option value="' + time.id + '"' + (time.id === t.assignee_team_id ? ' selected' : '') + '>' + esc(time.name) + '</option>'
  ).join('');
  const labelsPick = labelsDisponiveisNaTarefa(t).map(l => {
    const marcado = (t.labels || []).some(x => x.id === l.id);
    return '<label style="display:inline-flex;align-items:center;gap:5px;font-size:12px;color:' + esc(l.color) + ';cursor:pointer;">' +
      '<input type="checkbox" class="label-check" value="' + l.id + '"' + (marcado ? ' checked' : '') + '> ' +
      esc(l.name) + '</label>';
  }).join(' ') || '<span style="font-size:12px;color:var(--dim);">Nenhuma etiqueta nesta área.</span>';

  let extras = '';
  const subtarefas = t.subtasks || [];
  const subtarefasHtml = subtarefas.map(subtarefa =>
    '<div class="checklist-item' + (subtarefa.completed_at ? ' done' : '') + '" style="display:flex;align-items:center;gap:8px;">' +
      '<button type="button" class="task-list-title" data-open-subtask="' + subtarefa.id + '">' + esc(subtarefa.title) + '</button>' +
      '<span class="task-list-muted">' + esc(subtarefa.completed_at ? 'Concluída' : 'Aberta') + '</span>' +
    '</div>'
  ).join('');
  const progressoSubtarefas = t.subtasks_total ? ' (' + t.subtasks_done + '/' + t.subtasks_total + ')' : '';
  if (!t.isNew) {
    const checklist = (t.checklist || []).map(item =>
      '<div class="checklist-item' + (item.done ? ' done' : '') + '">' +
        '<input type="checkbox" data-check-item="' + item.id + '"' + (item.done ? ' checked' : '') + '> ' +
        '<span style="flex:1;">' + esc(item.text) + '</span>' +
        '<button type="button" class="icon-btn" data-del-check="' + item.id + '" title="Remover item" aria-label="Remover item">' + svgIcon('x', 12) + '</button>' +
      '</div>'
    ).join('') || '<div style="font-size:12px;color:var(--dim);">Sem itens.</div>';

    const links = (t.links || []).map(link =>
      '<div class="link-row">' +
        '<span class="link-icon" aria-hidden="true">' + svgIcon('link', 12) + '</span>' +
        '<a href="' + esc(link.url) + '" target="_blank" rel="noopener noreferrer">' + esc(link.title || link.url) + '</a>' +
        '<button type="button" class="icon-btn" data-del-link="' + link.id + '" title="Remover link" aria-label="Remover link">' + svgIcon('x', 12) + '</button>' +
      '</div>'
    ).join('') || '<div style="font-size:12px;color:var(--dim);">Nenhum link adicionado.</div>';

    const comentarios = (t.comments || []).map(c =>
      '<div class="comment-box">' +
        '<div class="comment-meta"><strong>' + esc(c.author) + '</strong> · ' + fmtDataHora(c.created_at) + '</div>' +
        '<div>' + (c.body_html || esc(c.body)) + '</div>' +
      '</div>'
    ).join('') || '<div style="font-size:12px;color:var(--dim);">Nenhum comentário ainda.</div>';

    // Dependências (Bloqueios)
    const blockedByItems = (t.blocked_by || []).map(b =>
      '<div class="checklist-item">' +
        '<span style="color:var(--red);font-weight:600;font-size:12px;">⚠️ Bloqueada por #' + b.id + '</span>: ' +
        '<span style="flex:1;font-size:12px;">' + esc(b.title) + '</span>' +
        '<button type="button" class="icon-btn" data-del-dep="' + b.id + '" title="Remover dependência">' + svgIcon('x', 12) + '</button>' +
      '</div>'
    ).join('');

    const outrasTarefasOpt = Object.values(TASK_CACHE)
      .filter(x => x.id !== t.id && !(t.blocked_by || []).some(b => b.id === x.id))
      .map(x => '<option value="' + x.id + '">#' + x.id + ' - ' + esc(x.title) + '</option>')
      .join('');

    const dependenciasHtml =
      '<div style="margin-top:12px;border-top:1px solid var(--line);padding-top:12px;">' +
        '<h4 style="margin:0 0 8px;font-size:12.5px;">Dependências (Bloqueios)</h4>' +
        (blockedByItems || '<div style="font-size:12px;color:var(--dim);">Nenhuma tarefa bloqueando esta.</div>') +
        (outrasTarefasOpt ?
          '<div style="display:flex;gap:6px;margin-top:6px;">' +
            '<select id="newDepTask" style="flex:1;font-size:12px;padding:5px 8px;background:var(--surface-2);color:var(--fg);border:1px solid var(--line);border-radius:4px;">' +
              '<option value="">Selecione uma tarefa que bloqueia esta...</option>' + outrasTarefasOpt +
            '</select>' +
            '<button class="btn btn-sm" id="btnAddDep">Bloquear</button>' +
          '</div>' : '') +
      '</div>';

    extras =
      '<div style="margin-top:12px;border-top:1px solid var(--line);padding-top:12px;">' +
        '<h4 style="margin:0 0 8px;font-size:12.5px;">Subtarefas' + progressoSubtarefas + '</h4>' +
        (subtarefasHtml || '<div style="font-size:12px;color:var(--dim);">Nenhuma subtarefa.</div>') +
        '<button class="btn btn-sm" id="btnAddSubtask" style="margin-top:6px;">Adicionar subtarefa</button>' +
      '</div>' +
      '<div style="margin-top:12px;border-top:1px solid var(--line);padding-top:12px;">' +
        '<h4 style="margin:0 0 8px;font-size:12.5px;">Checklist</h4>' +
        checklist +
        '<div style="display:flex;gap:6px;margin-top:6px;">' +
          '<input id="newCheck" placeholder="Novo item" style="flex:1;font-size:12px;padding:5px 8px;">' +
          '<button class="btn btn-sm" id="btnAddCheck">Adicionar</button>' +
        '</div>' +
      '</div>' +
      dependenciasHtml +
      '<div style="margin-top:12px;border-top:1px solid var(--line);padding-top:12px;">' +
        '<h4 style="margin:0 0 8px;font-size:12.5px;">Links externos</h4>' +
        links +
        '<div style="display:flex;gap:6px;margin-top:6px;">' +
          '<input id="newLinkTitle" placeholder="Título" style="width:120px;font-size:12px;padding:5px 8px;">' +
          '<input id="newLinkUrl" placeholder="https://..." style="flex:1;font-size:12px;padding:5px 8px;">' +
          '<button class="btn btn-sm" id="btnAddLink">Adicionar</button>' +
        '</div>' +
      '</div>' +
      '<div style="margin-top:12px;border-top:1px solid var(--line);padding-top:12px;">' +
        '<h4 style="margin:0 0 8px;font-size:12.5px;">Comentários (Markdown)</h4>' +
        comentarios +
        '<div style="display:flex;flex-direction:column;gap:6px;margin-top:8px;">' +
           '<textarea id="newComment" rows="2" placeholder="Escreva um comentário... Use @nome ou @email" style="font-size:12px;"></textarea>' +
          '<button class="btn btn-sm btn-primary" id="btnAddComment" style="align-self:flex-end;">Comentar</button>' +
        '</div>' +
      '</div>';
  }

  const cols = (BOARD && BOARD.columns) || [];
  const colOptions = '<option value="">Backlog</option>' + cols.map(c =>
    '<option value="' + c.id + '"' + (c.id === t.column_id ? ' selected' : '') + '>' + esc(c.name) + '</option>'
  ).join('');

  const sprintOptions = '<option value="">Sem sprint</option>' + SPRINTS.filter(s => s.status !== 'closed').map(s =>
    '<option value="' + s.id + '"' + (s.id === t.sprint_id ? ' selected' : '') + '>' + esc(s.name) + '</option>'
  ).join('');

  const prioridadeOptions = Object.keys(PRIORITY_META).map(p =>
    '<option value="' + p + '"' + (p === t.priority ? ' selected' : '') + '>' + PRIORITY_META[p].label + '</option>'
  ).join('');

  const parentOptions = Object.values(TASK_CACHE)
    .filter(x => x.id !== t.id)
    .map(x => '<option value="' + x.id + '"' + (x.id === t.parent_task_id ? ' selected' : '') + '>#' + x.id + ' - ' + esc(x.title) + '</option>')
    .join('');

  $('taskBody').innerHTML =
    '<div style="display:flex;flex-direction:column;gap:12px;">' +
      '<label class="field">Título<input id="tTitle" value="' + esc(t.title) + '" maxlength="180" placeholder="Nome da tarefa"></label>' +
      '<label class="field">Descrição (Markdown)<textarea id="tDescription" rows="4" placeholder="Detalhes, contexto, links...">' + esc(t.description || '') + '</textarea></label>' +
      '<div class="form-grid">' +
        '<label class="field">Coluna<select id="tColumn">' + colOptions + '</select></label>' +
        '<label class="field">Sprint<select id="tSprint">' + sprintOptions + '</select></label>' +
      '</div>' +
      '<div class="form-grid">' +
        '<label class="field">Prioridade<select id="tPriority">' + prioridadeOptions + '</select></label>' +
        '<label class="field">Responsáveis<select id="tAssigneeType">' +
          '<option value="none"' + (tipo === 'none' ? ' selected' : '') + '>Ninguém</option>' +
          '<option value="member"' + (tipo === 'member' ? ' selected' : '') + '>Pessoas do projeto</option>' +
          (tipo === 'team' ? '<option value="team" selected>Equipe de escala (legado)</option>' : '') +
        '</select></label>' +
      '</div>' +
      '<div class="form-grid">' +
        '<label class="field" id="wrapMember"' + (tipo === 'member' ? '' : ' hidden') + ' style="grid-column:1/-1;">Pessoas do projeto<div class="assignee-pick" id="tMembersPick">' + membrosPick + '</div></label>' +
        '<label class="field" id="wrapTeam"' + (tipo === 'team' ? '' : ' hidden') + '>Equipe de escala (legado)<select id="tTeam">' +
          '<option value="">Selecione</option>' + timesOpt + '</select></label>' +
        '<label class="field" style="grid-column:1/-1;">Prazo final (Data de término)<input id="tDue" type="date" value="' + esc(t.due_date || '') + '"></label>' +
      '</div>' +
      '<label class="field">Tarefa pai<select id="tParent"><option value="">Nenhuma (tarefa principal)</option>' + parentOptions + '</select></label>' +
      '<div class="field"><div style="display:flex;align-items:center;justify-content:space-between;gap:8px;"><span>Etiquetas</span><button type="button" class="btn btn-sm btn-ghost" id="btnTaskManageLabels">Gerenciar etiquetas</button></div><div id="taskLabelsPick" style="display:flex;gap:10px;flex-wrap:wrap;padding:4px 0;">' + labelsPick + '</div></div>' +
    '</div>' + extras;

  if (typeof normalizarCamposData === 'function') normalizarCamposData($('taskBody'));

  $('tAssigneeType').addEventListener('change', e => {
    $('wrapMember').hidden = e.target.value !== 'member';
    $('wrapTeam').hidden = e.target.value !== 'team';
  });
  const btnTaskManageLabels = $('btnTaskManageLabels');
  if (btnTaskManageLabels) btnTaskManageLabels.addEventListener('click', abrirLabelsModal);

  if (!t.isNew) {
    const body = $('taskBody');
    body.querySelectorAll('[data-check-item]').forEach(el => {
      el.addEventListener('change', () => atualizarCheck(Number(el.dataset.checkItem), el.checked));
    });
    body.querySelectorAll('[data-del-check]').forEach(el => {
      el.addEventListener('click', () => removerCheck(Number(el.dataset.delCheck)));
    });
    const addCheck = body.querySelector('#btnAddCheck');
    if (addCheck) addCheck.addEventListener('click', adicionarCheck);
    const addLink = body.querySelector('#btnAddLink');
    if (addLink) addLink.addEventListener('click', adicionarLink);
    body.querySelectorAll('[data-del-link]').forEach(el => {
      el.addEventListener('click', () => removerLink(Number(el.dataset.delLink)));
    });
    const addComment = body.querySelector('#btnAddComment');
    if (addComment) addComment.addEventListener('click', adicionarComentario);
    const addSubtask = body.querySelector('#btnAddSubtask');
    if (addSubtask) addSubtask.addEventListener('click', () => novaSubtarefa(t.id));
  }
}

function coletarCamposTarefa() {
  const t = TASK_EDIT || {};
  const tipo = $('tAssigneeType') ? $('tAssigneeType').value : 'none';
  const labelIds = [];
  document.querySelectorAll('.label-check:checked').forEach(el => labelIds.push(Number(el.value)));
  const memberIds = [];
  document.querySelectorAll('.assignee-check:checked').forEach(el => memberIds.push(Number(el.value)));
  const dados = {
    title: $('tTitle') ? $('tTitle').value : '',
    description: $('tDescription') ? $('tDescription').value : '',
    column_id: $('tColumn') && $('tColumn').value !== '' ? Number($('tColumn').value) : null,
    sprint_id: $('tSprint') && $('tSprint').value !== '' ? Number($('tSprint').value) : null,
    priority: $('tPriority') ? $('tPriority').value : 'media',
    due_date: toIsoDate($('tDue') ? $('tDue').value : ''),
    parent_task_id: $('tParent') && $('tParent').value !== '' ? Number($('tParent').value) : null,
    label_ids: labelIds,
    version: t.version || 1,
  };
  if (tipo === 'member') {
    dados.assignee_member_ids = memberIds;
  } else if (tipo === 'team') {
    dados.assignee_team_id = $('tTeam') && $('tTeam').value !== '' ? Number($('tTeam').value) : null;
  } else {
    dados.assignee_member_ids = [];
  }
  return dados;
}

async function salvarTarefa() {
  if (!TASK_EDIT) return;
  const dados = coletarCamposTarefa();
  if (!dados.title.trim()) { toast('O título é obrigatório.', true); return; }
  const labelIds = dados.label_ids;
  delete dados.label_ids;

  let taskId = TASK_EDIT.id;
  if (TASK_EDIT.isNew) {
    const r = await api(base() + '/projects/' + currentProjectId + '/tasks', {
      method: 'POST', headers: JSONHDR, body: JSON.stringify(dados),
    });
    if (!r.ok) { toast((r.data && r.data.erro) || 'Falha ao criar tarefa.', true); return; }
    taskId = r.data.id;
  } else {
    const r = await api(base() + '/tasks/' + taskId, {
      method: 'PATCH', headers: JSONHDR, body: JSON.stringify(dados),
    });
    if (!r.ok) { toast((r.data && r.data.erro) || 'Falha ao atualizar tarefa.', true); return; }
  }

  if (labelIds != null) {
    await api(base() + '/tasks/' + taskId + '/labels', {
      method: 'PUT', headers: JSONHDR, body: JSON.stringify({ label_ids: labelIds }),
    });
  }

  fecharTarefa();
  toast('Tarefa salva.');
  carregarProjeto();
}

function apagarTarefa() {
  if (TASK_EDIT && !TASK_EDIT.isNew) {
    const id = TASK_EDIT.id;
    confirmarAcao('Apagar esta tarefa?', async () => {
      const r = await api(base() + '/tasks/' + id, { method: 'DELETE' });
      if (!r.ok) {
        toast((r.data && r.data.erro) || 'Falha ao apagar tarefa.', true);
      } else {
        fecharTarefa();
        toast('Tarefa apagada.');
        carregarProjeto();
      }
    });
  }
}

async function adicionarCheck() {
  const inp = $('newCheck');
  if (!inp || !inp.value.trim()) return;
  const r = await api(base() + '/tasks/' + TASK_EDIT.id + '/checklist', {
    method: 'POST', headers: JSONHDR, body: JSON.stringify({ text: inp.value.trim() }),
  });
  if (!r.ok) { toast('Falha ao adicionar item.', true); return; }
  inp.value = '';
  await recarregarTarefaAtual();
}

async function atualizarCheck(id, done) {
  await api(base() + '/tasks/' + TASK_EDIT.id + '/checklist/' + id, {
    method: 'PATCH', headers: JSONHDR, body: JSON.stringify({ done }),
  });
  await recarregarTarefaAtual();
}

async function removerCheck(id) {
  await api(base() + '/tasks/' + TASK_EDIT.id + '/checklist/' + id, { method: 'DELETE' });
  await recarregarTarefaAtual();
}

async function adicionarLink() {
  const title = $('newLinkTitle') ? $('newLinkTitle').value.trim() : '';
  const url = $('newLinkUrl') ? $('newLinkUrl').value.trim() : '';
  if (!url) return;
  const r = await api(base() + '/tasks/' + TASK_EDIT.id + '/links', {
    method: 'POST', headers: JSONHDR, body: JSON.stringify({ title, url }),
  });
  if (!r.ok) { toast((r.data && r.data.erro) || 'Link inválido (use http:// ou https://).', true); return; }
  if ($('newLinkTitle')) $('newLinkTitle').value = '';
  if ($('newLinkUrl')) $('newLinkUrl').value = '';
  await recarregarTarefaAtual();
}

async function removerLink(id) {
  await api(base() + '/tasks/' + TASK_EDIT.id + '/links/' + id, { method: 'DELETE' });
  await recarregarTarefaAtual();
}

async function adicionarComentario() {
  const inp = $('newComment');
  if (!inp || !inp.value.trim()) return;
  const r = await api(base() + '/tasks/' + TASK_EDIT.id + '/comments', {
    method: 'POST', headers: JSONHDR, body: JSON.stringify({ body: inp.value.trim() }),
  });
  if (!r.ok) { toast('Falha ao comentar.', true); return; }
  inp.value = '';
  await recarregarTarefaAtual();
}

async function adicionarDependencia() {
  const sel = $('newDepTask');
  if (!sel || !sel.value) return;
  const depId = Number(sel.value);
  const r = await api(base() + '/tasks/' + TASK_EDIT.id + '/dependencies', {
    method: 'POST', headers: JSONHDR, body: JSON.stringify({ depends_on_task_id: depId }),
  });
  if (!r.ok) { toast((r.data && r.data.erro) || 'Falha ao vincular dependência.', true); return; }
  toast('Dependência adicionada.');
  await recarregarTarefaAtual();
}

async function removerDependencia(depId) {
  const r = await api(base() + '/tasks/' + TASK_EDIT.id + '/dependencies/' + depId, { method: 'DELETE' });
  if (!r.ok) { toast((r.data && r.data.erro) || 'Falha ao remover dependência.', true); return; }
  toast('Dependência removida.');
  await recarregarTarefaAtual();
}

async function recarregarTarefaAtual() {
  if (!TASK_EDIT || TASK_EDIT.isNew) return;
  const r = await api(base() + '/tasks/' + TASK_EDIT.id);
  if (r.ok) {
    TASK_EDIT = r.data;
    renderTaskModal();
  }
}

// ─── Pessoas do Projeto ────────────────────────────────────────────────────

function papelArea(sm) {
  if (sm && sm.role) return sm.role === 'manager' ? 'manager' : 'member';
  return sm && sm.is_lead ? 'manager' : 'member';
}

function renderSpaceMemberChip(sm) {
  const cor = sm.color || '#3ddbd9';
  const inicial = (sm.name || '?').trim().charAt(0).toUpperCase();
  const role = papelArea(sm);
  const badge = role === 'manager' ? '<span class="lead-badge">Gerente</span>' : '';
  return '<span class="member-avatar-chip" title="' + esc(sm.name) + '">' +
    '<span class="member-avatar-circle" style="background:' + esc(cor) + '">' + esc(inicial) + '</span>' +
    esc(sm.name) + badge +
  '</span>';
}

function espacoDoProjetoAtual() {
  const p = currentProject();
  let espaco = null;
  if (p && p.space_id) espaco = spaceById(p.space_id);
  return espaco;
}

async function carregarPessoasProjeto() {
  const barra = $('spaceTeamBar');
  const lista = $('spaceMemberAvatars');
  if (barra && lista) {
    const p = currentProject();
    if (!p) {
      barra.hidden = true;
      lista.innerHTML = '';
    } else {
      const r = await api(base() + '/projects/' + p.id + '/members');
      barra.hidden = false;
      SPACE_MEMBERS = r.ok && Array.isArray(r.data) ? r.data : [];
      const relevantes = SPACE_MEMBERS.filter(sm => sm.is_relevant !== false);
      if (relevantes.length) {
        lista.innerHTML = relevantes.map(renderSpaceMemberChip).join('');
      } else if (SPACE_MEMBERS.length) {
        lista.innerHTML = '<span style="font-size:12px;color:var(--dim);">Nenhuma pessoa marcada como relevante neste projeto</span>';
      } else {
        lista.innerHTML = '<span style="font-size:12px;color:var(--dim);">Nenhuma pessoa definida</span>';
      }
    }
  }
}

function renderSpaceMembersModal() {
  const lista = $('spaceMembersList');
  if (!lista) return;
  const p = currentProject();
  if (!p) {
    lista.innerHTML = '<div class="empty" style="padding:16px;">Selecione um projeto.</div>';
    return;
  }
  if (!SPACE_MEMBERS.length) {
    lista.innerHTML = '<div class="empty" style="padding:16px;">Nenhuma pessoa herdada da área. Adicione pessoas na área para vê-las aqui.</div>';
    return;
  }
  lista.innerHTML = SPACE_MEMBERS.map(sm => {
    const role = papelArea(sm);
    const relevante = sm.is_relevant !== false;
    const badge = role === 'manager' ? '<span class="lead-badge">Gerente</span>' : '<span class="lead-badge" style="opacity:.7">Membro</span>';
    return '<div class="space-member-row" style="opacity:' + (relevante ? '1' : '.55') + '">' +
      '<span class="member-avatar-chip" title="' + esc(sm.name) + '">' +
        '<span class="member-avatar-circle" style="background:' + esc(sm.color || '#3ddbd9') + '">' + esc((sm.name||'?').trim().charAt(0).toUpperCase()) + '</span>' +
        esc(sm.name) + badge +
      '</span>' +
      '<span style="flex:1"></span>' +
      '<label style="display:inline-flex;align-items:center;gap:6px;font-size:12px;color:var(--dim);cursor:pointer;">' +
        '<input type="checkbox" data-relevant-member="' + sm.member_id + '"' + (relevante ? ' checked' : '') + '> Relevante' +
      '</label>' +
    '</div>';
  }).join('');
}

async function abrirGerenciarEquipe() {
  const p = currentProject();
  if (!p) {
    toast('Selecione um projeto primeiro.', true);
    return;
  }
  $('spaceMembersTitle').textContent = 'Pessoas do projeto · ' + p.name;
  $('spaceMembersOverlay').hidden = false;
  const r = await api(base() + '/projects/' + p.id + '/members');
  SPACE_MEMBERS = r.ok && Array.isArray(r.data) ? r.data : [];
  renderSpaceMembersModal();
}



async function alternarRelevanciaMembroProjeto(memberId, isRelevant) {
  const p = currentProject();
  if (!p) return;
  const r = await api(base() + '/projects/' + p.id + '/members/' + memberId, {
    method: 'PATCH', headers: JSONHDR,
    body: JSON.stringify({ is_relevant: !!isRelevant }),
  });
  if (!r.ok) {
    toast((r.data && r.data.erro) || 'Falha ao atualizar relevância.', true);
  } else {
    const recarregado = await api(base() + '/projects/' + p.id + '/members');
    SPACE_MEMBERS = recarregado.ok && Array.isArray(recarregado.data) ? recarregado.data : SPACE_MEMBERS;
    renderSpaceMembersModal();
    carregarPessoasProjeto();
  }
}

// ─── Sprints ───────────────────────────────────────────────────────────────

async function criarSprint() {
  const nome = $('sprintName').value.trim();
  if (!nome) { toast('O nome da sprint é obrigatório.', true); return; }
  const payload = {
    name: nome,
    goal: $('sprintGoal').value.trim(),
    starts_on: toIsoDate($('sprintStart').value),
    ends_on: toIsoDate($('sprintEnd').value),
  };
  const r = await api(base() + '/projects/' + currentProjectId + '/sprints', {
    method: 'POST', headers: JSONHDR, body: JSON.stringify(payload),
  });
  if (!r.ok) { toast((r.data && r.data.erro) || 'Falha ao criar sprint.', true); return; }
  $('sprintName').value = '';
  $('sprintGoal').value = '';
  $('sprintStart').value = '';
  $('sprintEnd').value = '';
  toast('Sprint criada.');
  carregarProjeto();
}

async function iniciarSprint(id) {
  const r = await api(base() + '/projects/' + currentProjectId + '/sprints/' + id + '/start', { method: 'POST' });
  if (!r.ok) { toast((r.data && r.data.erro) || 'Falha ao iniciar sprint.', true); return; }
  toast('Sprint iniciada.');
  carregarProjeto();
}

function encerrarSprint(id) {
  confirmarAcao('Encerrar a sprint? Tarefas pendentes voltam para o backlog.', async () => {
    const r = await api(base() + '/projects/' + currentProjectId + '/sprints/' + id + '/close', {
      method: 'POST', headers: JSONHDR, body: JSON.stringify({}),
    });
    if (!r.ok) {
      toast((r.data && r.data.erro) || 'Falha ao encerrar sprint.', true);
    } else {
      toast('Sprint encerrada.');
      carregarProjeto();
    }
  });
}

// ─── Drag & Drop no Kanban ─────────────────────────────────────────────────

function limparEstadoArraste() {
  document.querySelectorAll('.column').forEach(c => c.classList.remove('drag-over'));
  document.querySelectorAll('.card.dragging').forEach(c => c.classList.remove('dragging'));
  draggedTaskId = null;
}

function bindDrag() {
  document.addEventListener('dragstart', e => {
    const card = e.target.closest('.card');
    if (!card) return;
    draggedTaskId = Number(card.dataset.taskId);
    dragMoved = false;
    card.classList.add('dragging');
    e.dataTransfer.setData('text/plain', String(draggedTaskId));
    e.dataTransfer.effectAllowed = 'move';
  });

  document.addEventListener('dragend', e => {
    const card = e.target.closest('.card');
    if (card) card.classList.remove('dragging');
    document.querySelectorAll('.column').forEach(c => c.classList.remove('drag-over'));
  });

  document.addEventListener('dragover', e => {
    const col = e.target.closest('.column');
    if (col) {
      e.preventDefault();
      col.classList.add('drag-over');
    }
  });

  document.addEventListener('dragleave', e => {
    const col = e.target.closest('.column');
    if (col && !col.contains(e.relatedTarget)) {
      col.classList.remove('drag-over');
    }
  });

  document.addEventListener('drop', async e => {
    const col = e.target.closest('.column');
    if (!col || !draggedTaskId) return;
    e.preventDefault();
    const taskId = draggedTaskId;
    const colId = Number(col.dataset.columnId);
    dragMoved = true;
    limparEstadoArraste();
    await moverTask(taskId, { column_id: colId });
    setTimeout(() => { dragMoved = false; }, 250);
  });
}

async function moverTask(taskId, payload) {
  const t = TASK_CACHE[taskId];
  const r = await api(base() + '/tasks/' + taskId + '/move', {
    method: 'POST',
    headers: JSONHDR,
    body: JSON.stringify(Object.assign({ version: t ? t.version : 1 }, payload)),
  });
  if (!r.ok) { toast((r.data && r.data.erro) || 'Falha ao mover tarefa.', true); return; }
  carregarProjeto();
}

// ─── Eventos e Inicialização ───────────────────────────────────────────────

function alternarSidebar() {
  const sidebar = $('appSidebar');
  const backdrop = $('sidebarBackdrop');
  if (sidebar) {
    const aberto = sidebar.classList.toggle('open');
    if (backdrop) backdrop.hidden = !aberto;
  }
}

function fecharSidebarMobile() {
  const sidebar = $('appSidebar');
  const backdrop = $('sidebarBackdrop');
  if (sidebar) sidebar.classList.remove('open');
  if (backdrop) backdrop.hidden = true;
}

function novaTarefaPrimeiraColuna() {
  const primeira = BOARD && BOARD.columns && BOARD.columns[0];
  novaTarefa(primeira ? primeira.id : null);
}

function estaDigitando() {
  const el = document.activeElement;
  let digitando = false;
  if (el) {
    const tag = el.tagName;
    digitando = tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el.isContentEditable;
  }
  return digitando;
}

function tratarAtalhos(e) {
  if (e.key === 'Escape') {
    if (!$('taskOverlay').hidden) {
      fecharTarefa();
    } else if (!$('spaceOverlay').hidden) {
      $('spaceOverlay').hidden = true;
    } else if (!$('projectOverlay').hidden) {
      $('projectOverlay').hidden = true;
    } else if (!$('spaceMembersOverlay').hidden) {
      $('spaceMembersOverlay').hidden = true;
    } else if (FILTER_PANEL_ABERTO) {
      FILTER_PANEL_ABERTO = false;
      atualizarFiltrosUI();
    } else {
      fecharSidebarMobile();
    }
  } else if (!estaDigitando() && !e.ctrlKey && !e.metaKey && !e.altKey) {
    if (e.key === 'n' || e.key === 'N') {
      e.preventDefault();
      novaTarefaPrimeiraColuna();
    } else if (e.key === '/') {
      e.preventDefault();
      $('filterSearch').focus();
      $('filterSearch').select();
    }
  }
}

function bindEvents() {
  $('sidebarToggle').addEventListener('click', alternarSidebar);
  const btnCollapse = $('btnCollapseSidebar');
  if (btnCollapse) {
    btnCollapse.addEventListener('click', () => {
      if (window.matchMedia('(max-width:768px)').matches) {
        fecharSidebarMobile();
      } else {
        document.querySelector('.layout')?.classList.toggle('sidebar-collapsed');
      }
    });
  }
  const backdrop = $('sidebarBackdrop');
  if (backdrop) backdrop.addEventListener('click', fecharSidebarMobile);
  if (typeof initAppSidebarSwitch === 'function') initAppSidebarSwitch();

  function tratarCliquePicker(e) {
    const entrada = e.target.closest('[data-entrar-area]');
    if (entrada) {
      entrarNaArea(Number(entrada.dataset.entrarArea));
    } else {
      const escolhido = e.target.closest('[data-select-proj]');
      if (escolhido) {
        selecionarProjeto(Number(escolhido.dataset.selectProj));
        fecharSidebarMobile();
      }
    }
  }
  const areaPicker = $('areaPicker');
  if (areaPicker) areaPicker.addEventListener('click', tratarCliquePicker);
  const projectPicker = $('projectPicker');
  if (projectPicker) projectPicker.addEventListener('click', tratarCliquePicker);
  const btnVerProjetos = $('btnVerProjetos');
  if (btnVerProjetos) btnVerProjetos.addEventListener('click', verProjetos);

  $('btnOpenSpaceModal').addEventListener('click', openCreateSpaceModal);
  $('spaceClose').addEventListener('click', () => { $('spaceOverlay').hidden = true; });
  $('spaceCancel').addEventListener('click', () => { $('spaceOverlay').hidden = true; });
  $('spaceSave').addEventListener('click', salvarEspaco);
  $('spaceDelete').addEventListener('click', apagarEspaco);
  function adicionarSelecionadosAreaModal(role) {
    const ids = Array.from(SPACE_PICKER_SELECTED);
    if (!ids.length) return;
    let papel = 'member';
    if (role === 'manager') papel = 'manager';
    ids.forEach(memberId => {
      if (!SPACE_MODAL_MEMBERS.some(m => m.member_id === memberId)) {
        const m = MEMBERS.find(x => x.id === memberId);
        let nome = 'Membro';
        if (m && m.name) nome = m.name;
        SPACE_MODAL_MEMBERS.push({ member_id: memberId, name: nome, role: papel });
      }
    });
    SPACE_PICKER_SELECTED = new Set();
    renderSpaceModalMembers();
  }
  const spaceMemberAddAsMember = $('spaceMemberAddAsMember');
  if (spaceMemberAddAsMember) spaceMemberAddAsMember.addEventListener('click', () => adicionarSelecionadosAreaModal('member'));
  const spaceMemberAddAsManager = $('spaceMemberAddAsManager');
  if (spaceMemberAddAsManager) spaceMemberAddAsManager.addEventListener('click', () => adicionarSelecionadosAreaModal('manager'));
  const spaceMemberPickerSearch = $('spaceMemberPickerSearch');
  if (spaceMemberPickerSearch) spaceMemberPickerSearch.addEventListener('input', e => {
    SPACE_PICKER_QUERY = e.target.value || '';
    renderSpaceMemberPicker();
  });
  const spaceMemberPickerList = $('spaceMemberPickerList');
  if (spaceMemberPickerList) spaceMemberPickerList.addEventListener('change', e => {
    const cb = e.target.closest('[data-space-pick]');
    if (cb) {
      const id = Number(cb.dataset.spacePick);
      if (cb.checked) SPACE_PICKER_SELECTED.add(id);
      else SPACE_PICKER_SELECTED.delete(id);
      renderSpaceMemberPicker();
    }
  });

  const spaceMemberPendingList = $('spaceMemberPendingList');
  if (spaceMemberPendingList) {
    spaceMemberPendingList.addEventListener('click', e => {
      const rem = e.target.closest('[data-space-modal-remove]');
      if (rem) {
        const id = Number(rem.dataset.spaceModalRemove);
        SPACE_MODAL_MEMBERS = SPACE_MODAL_MEMBERS.filter(m => m.member_id !== id);
        renderSpaceModalMembers();
      }
    });
    spaceMemberPendingList.addEventListener('change', e => {
      const roleSel = e.target.closest('[data-space-modal-role]');
      if (roleSel) {
        const id = Number(roleSel.dataset.spaceModalRole);
        const item = SPACE_MODAL_MEMBERS.find(m => m.member_id === id);
        if (item) item.role = roleSel.value === 'manager' ? 'manager' : 'member';
      }
    });
  }

  $('spacesTree').addEventListener('click', e => {
    const add = e.target.closest('[data-add-proj-space]');
    const edit = e.target.closest('[data-edit-space]');
    const vazio = e.target.closest('[data-empty-create-space]');
    const vazioProj = e.target.closest('[data-empty-add-proj]');
    const selecionar = e.target.closest('[data-select-proj]');
    const alternar = e.target.closest('[data-toggle-space]');
    if (add) {
      const spaceId = add.dataset.addProjSpace ? Number(add.dataset.addProjSpace) : null;
      openCreateProjectModal(spaceId);
    } else if (edit) {
      openEditSpaceModal(Number(edit.dataset.editSpace));
    } else if (vazio) {
      openCreateSpaceModal();
    } else if (vazioProj) {
      const spaceId = vazioProj.dataset.emptyAddProj ? Number(vazioProj.dataset.emptyAddProj) : null;
      openCreateProjectModal(spaceId);
    } else if (selecionar) {
      selecionarProjeto(Number(selecionar.dataset.selectProj));
      fecharSidebarMobile();
    } else if (alternar) {
      alternarEspacoSidebar(alternar.dataset.toggleSpace);
    }
  });

  $('spacesTree').addEventListener('keydown', e => {
    if (e.key === 'Enter' || e.key === ' ') {
      const alternar = e.target.closest('[data-toggle-space]');
      if (alternar && e.target === alternar) {
        e.preventDefault();
        alternarEspacoSidebar(alternar.dataset.toggleSpace);
      }
    }
  });

  const btnEditContext = $('btnEditContext');
  if (btnEditContext) btnEditContext.addEventListener('click', openEditProjectModal);
  const btnNewProject = $('btnNewProject');
  if (btnNewProject) {
    btnNewProject.addEventListener('click', () => openCreateProjectModal(null));
  }
  $('projectClose').addEventListener('click', () => { $('projectOverlay').hidden = true; });
  $('projectCancel').addEventListener('click', () => { $('projectOverlay').hidden = true; });
  $('projectSave').addEventListener('click', salvarProjeto);
  $('projectDelete').addEventListener('click', apagarProjeto);

  const btnGerenciarEquipe = $('btnManageSpaceMembers');
  if (btnGerenciarEquipe) btnGerenciarEquipe.addEventListener('click', abrirGerenciarEquipe);
  $('spaceMembersClose').addEventListener('click', () => { $('spaceMembersOverlay').hidden = true; });
  $('spaceMembersDone').addEventListener('click', () => { $('spaceMembersOverlay').hidden = true; });

  $('spaceMembersList').addEventListener('change', e => {
    const rel = e.target.closest('[data-relevant-member]');
    if (rel) alternarRelevanciaMembroProjeto(Number(rel.dataset.relevantMember), rel.checked);
  });
  $('spaceMembersOverlay').addEventListener('click', e => {
    if (e.target === $('spaceMembersOverlay')) $('spaceMembersOverlay').hidden = true;
  });

  const btnManageLabels = $('btnManageLabels');
  if (btnManageLabels) btnManageLabels.addEventListener('click', abrirLabelsModal);
  const labelsClose = $('labelsClose');
  if (labelsClose) labelsClose.addEventListener('click', fecharLabelsModal);
  const labelsDone = $('labelsDone');
  if (labelsDone) labelsDone.addEventListener('click', fecharLabelsModal);
  const labelsOverlay = $('labelsOverlay');
  if (labelsOverlay) labelsOverlay.addEventListener('click', e => {
    if (e.target === labelsOverlay) fecharLabelsModal();
  });
  const labelFormSubmit = $('labelFormSubmit');
  if (labelFormSubmit) labelFormSubmit.addEventListener('click', criarLabelArea);
  const labelFormName = $('labelFormName');
  if (labelFormName) labelFormName.addEventListener('keydown', e => {
    if (e.key === 'Enter') {
      e.preventDefault();
      criarLabelArea();
    }
  });
  const labelsList = $('labelsList');
  if (labelsList) labelsList.addEventListener('click', e => {
    const saveBtn = e.target.closest('[data-label-save]');
    if (saveBtn) {
      salvarLabelArea(Number(saveBtn.dataset.labelSave));
      return;
    }
    const delBtn = e.target.closest('[data-label-del]');
    if (delBtn) {
      apagarLabelArea(Number(delBtn.dataset.labelDel));
    }
  });

  $('btnTopNewTask').addEventListener('click', novaTarefaPrimeiraColuna);
  $('btnBacklogTask').addEventListener('click', () => novaTarefa(null));
  const listNewTask = $('btnListNewTask');
  if (listNewTask) listNewTask.addEventListener('click', novaTarefaPrimeiraColuna);

  document.querySelectorAll('.tab').forEach(tab => {
    tab.addEventListener('click', () => switchView(tab.dataset.view));
  });

  $('btnToggleFilters').addEventListener('click', () => {
    FILTER_PANEL_ABERTO = !FILTER_PANEL_ABERTO;
    atualizarFiltrosUI();
  });
  $('filterClear').addEventListener('click', limparFiltros);
  const btnMyTasks = $('btnMyTasks');
  if (btnMyTasks) btnMyTasks.addEventListener('click', () => {
    const meuId = (USER && Array.isArray(MEMBERS)) ? (MEMBERS.find(m => m.user_id === USER.id) || {}).id : null;
    if (!meuId) {
      toast('Seu usuário não está vinculado a um membro neste workspace.', true);
      return;
    }
    const valor = 'member:' + meuId;
    if (FILTERS.assignee === valor) FILTERS.assignee = '';
    else FILTERS.assignee = valor;
    if ($('filterAssignee')) $('filterAssignee').value = FILTERS.assignee;
    atualizarFiltrosUI();
    carregarProjeto();
  });
  const activeFilterChips = $('activeFilterChips');
  if (activeFilterChips) activeFilterChips.addEventListener('click', e => {
    const btn = e.target.closest('[data-clear-filter]');
    if (!btn) return;
    const key = btn.dataset.clearFilter;
    if (Object.prototype.hasOwnProperty.call(FILTERS, key)) FILTERS[key] = '';
    if (key === 'search' && $('filterSearch')) $('filterSearch').value = '';
    if (key === 'assignee' && $('filterAssignee')) $('filterAssignee').value = '';
    if (key === 'label' && $('filterLabel')) $('filterLabel').value = '';
    if (key === 'sprint' && $('filterSprint')) $('filterSprint').value = '';
    if (key === 'priority' && $('filterPriority')) $('filterPriority').value = '';
    atualizarFiltrosUI();
    carregarProjeto();
  });
  const savedFilters = $('savedFilters');
  if (savedFilters) {
    savedFilters.addEventListener('change', e => {
      const del = $('btnDeleteSavedFilter');
      if (del) del.hidden = !e.target.value;
      if (e.target.value) aplicarFiltroSalvo(e.target.value);
    });
  }
  const btnDeleteSavedFilter = $('btnDeleteSavedFilter');
  if (btnDeleteSavedFilter) btnDeleteSavedFilter.addEventListener('click', async () => {
    const select = $('savedFilters');
    if (!select || !select.value) return;
    const id = select.value;
    const filtro = SAVED_FILTERS.find(f => String(f.id) === String(id));
    const nome = filtro ? filtro.name : 'este filtro';
    if (!confirm('Excluir o filtro salvo "' + nome + '"?')) return;
    const r = await api(base() + '/filters/' + id, { method: 'DELETE' });
    if (!r.ok) {
      toast((r.data && r.data.erro) || 'Falha ao excluir filtro.', true);
      return;
    }
    SAVED_FILTERS = SAVED_FILTERS.filter(f => String(f.id) !== String(id));
    atualizarFiltroSalvoUI();
    select.value = '';
    btnDeleteSavedFilter.hidden = true;
    toast('Filtro salvo excluído.');
  });
  const saveFilter = $('btnSaveFilter');
  if (saveFilter) saveFilter.addEventListener('click', iniciarSalvarFiltro);
  const confirmSaveFilter = $('btnConfirmSaveFilter');
  if (confirmSaveFilter) confirmSaveFilter.addEventListener('click', salvarFiltroAtual);
  const filterName = $('filterName');
  if (filterName) {
    filterName.addEventListener('keydown', e => {
      if (e.key === 'Enter') salvarFiltroAtual();
      if (e.key === 'Escape') {
        const wrap = $('filterSaveWrap');
        if (wrap) wrap.hidden = true;
      }
    });
  }
  $('filterSearch').addEventListener('input', e => {
    FILTERS.search = e.target.value.trim();
    atualizarFiltrosUI();
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      carregarProjeto();
    }, 280);
  });
  $('filterAssignee').addEventListener('change', e => {
    FILTERS.assignee = e.target.value;
    carregarProjeto();
  });
  $('filterLabel').addEventListener('change', e => {
    FILTERS.label = e.target.value;
    carregarProjeto();
  });
  $('filterSprint').addEventListener('change', e => {
    FILTERS.sprint = e.target.value;
    carregarProjeto();
  });
  $('filterPriority').addEventListener('change', e => {
    FILTERS.priority = e.target.value;
    carregarProjeto();
  });

  $('board').addEventListener('click', async e => {
    if (dragMoved) return;
    const add = e.target.closest('[data-add-column]');
    const retry = e.target.closest('[data-retry-board]');
    const criar = e.target.closest('[data-create-first-project]');
    const criarArea = e.target.closest('[data-create-first-space]');
    const showQuick = e.target.closest('[data-show-quick-add]');
    const cancelQuick = e.target.closest('[data-cancel-quick-add]');
    const submitQuick = e.target.closest('[data-submit-quick-add]');

    if (showQuick) {
      const colId = showQuick.dataset.showQuickAdd;
      showQuick.style.display = 'none';
      const form = $('quickAddForm-' + colId);
      if (form) {
        form.classList.add('open');
        const inp = $('quickAddInput-' + colId);
        if (inp) { inp.focus(); }
      }
    } else if (cancelQuick) {
      const colId = cancelQuick.dataset.cancelQuickAdd;
      const form = $('quickAddForm-' + colId);
      if (form) form.classList.remove('open');
      const btn = document.querySelector('[data-show-quick-add="' + colId + '"]');
      if (btn) btn.style.display = '';
    } else if (submitQuick) {
      const colId = Number(submitQuick.dataset.submitQuickAdd);
      await executarQuickAdd(colId);
    } else if (add) {
      novaTarefa(Number(add.dataset.addColumn));
    } else if (retry) {
      carregarProjeto();
    } else if (criar) {
      openCreateProjectModal(null);
    } else if (criarArea) {
      openCreateSpaceModal();
    } else {
      const card = e.target.closest('[data-task-id]');
      if (card) abrirTarefa(Number(card.dataset.taskId));
    }
  });

  async function executarQuickAdd(colId) {
    const inp = $('quickAddInput-' + colId);
    if (!inp) return;
    const titulo = inp.value.trim();
    if (!titulo) return;
    const payload = {
      title: titulo,
      column_id: colId,
      priority: 'media',
    };
    const r = await api(base() + '/projects/' + currentProjectId + '/tasks', {
      method: 'POST', headers: JSONHDR, body: JSON.stringify(payload),
    });
    if (!r.ok) {
      toast((r.data && r.data.erro) || 'Falha ao criar tarefa rápida.', true);
    } else {
      inp.value = '';
      toast('Tarefa criada!');
      carregarProjeto();
    }
  }

  $('board').addEventListener('keydown', async e => {
    if (e.target.classList.contains('quick-add-input')) {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        const colId = Number(e.target.id.replace('quickAddInput-', ''));
        await executarQuickAdd(colId);
      } else if (e.key === 'Escape') {
        const colId = e.target.id.replace('quickAddInput-', '');
        const form = $('quickAddForm-' + colId);
        if (form) form.classList.remove('open');
        const btn = document.querySelector('[data-show-quick-add="' + colId + '"]');
        if (btn) btn.style.display = '';
      }
      return;
    }
    if (e.key === 'Enter') {
      const card = e.target.closest('[data-task-id]');
      if (card) {
        e.preventDefault();
        abrirTarefa(Number(card.dataset.taskId));
      }
    }
  });

  $('board').addEventListener('scroll', atualizarIndicadorRolagem);

  $('backlog').addEventListener('click', e => {
    if (dragMoved) return;
    const vazio = e.target.closest('[data-empty-backlog]');
    const limpar = e.target.closest('[data-limpar-filtros]');
    const abrir = e.target.closest('[data-open-task]');
    const boardBtn = e.target.closest('[data-to-board]');
    if (vazio) {
      novaTarefa(null);
    } else if (limpar) {
      limparFiltros();
    } else if (abrir) {
      abrirTarefa(Number(abrir.dataset.openTask));
    } else if (boardBtn) {
      const primeira = BOARD && BOARD.columns && BOARD.columns[0];
      if (primeira) {
        moverTask(Number(boardBtn.dataset.toBoard), { column_id: primeira.id });
      } else {
        toast('Crie uma coluna no projeto.', true);
      }
    }
  });

  $('backlog').addEventListener('change', async e => {
    const sel = e.target.closest('[data-sprint-task]');
    if (!sel) return;
    const id = Number(sel.dataset.sprintTask);
    const sprintId = sel.value ? Number(sel.value) : null;
    const r = await api(base() + '/tasks/' + id, {
      method: 'PATCH', headers: JSONHDR, body: JSON.stringify({ sprint_id: sprintId }),
    });
    if (!r.ok) {
      toast((r.data && r.data.erro) || 'Falha ao mover sprint.', true);
    } else {
      toast('Sprint atualizada.');
      carregarProjeto();
    }
  });

  const taskList = $('taskList');
  if (taskList) {
    taskList.addEventListener('click', e => {
      const abrir = e.target.closest('[data-open-task]');
      if (abrir) abrirTarefa(Number(abrir.dataset.openTask));
    });
    taskList.addEventListener('change', e => {
      const checkbox = e.target.closest('[data-select-task]');
      if (!checkbox) return;
      const taskId = Number(checkbox.dataset.selectTask);
      if (checkbox.checked) SELECTED_TASK_IDS.add(taskId);
      else SELECTED_TASK_IDS.delete(taskId);
      atualizarBulkBar();
    });
  }

  const bulkApply = $('btnApplyBulk');
  if (bulkApply) bulkApply.addEventListener('click', aplicarEdicaoEmMassa);
  const bulkClear = $('btnClearBulk');
  if (bulkClear) bulkClear.addEventListener('click', limparSelecaoTarefas);
  const calendar = $('calendar');
  if (calendar) {
    calendar.addEventListener('click', e => {
      const abrir = e.target.closest('[data-open-task]');
      if (abrir) abrirTarefa(Number(abrir.dataset.openTask));
    });
  }
  const calendarNewTask = $('btnCalendarNewTask');
  if (calendarNewTask) calendarNewTask.addEventListener('click', novaTarefaPrimeiraColuna);
  const treeNewTask = $('btnTreeNewTask');
  if (treeNewTask) treeNewTask.addEventListener('click', novaTarefaPrimeiraColuna);
  const taskTree = $('taskTree');
  if (taskTree) {
    taskTree.addEventListener('click', e => {
      const abrir = e.target.closest('[data-open-task]');
      const alternar = e.target.closest('[data-toggle-tree]');
      const acao = e.target.closest('[data-tree-action]');
      if (acao) {
        const tipo = acao.dataset.treeAction;
        if (tipo === 'zoom-in') TREE_ZOOM = Math.min(1.5, TREE_ZOOM + 0.1);
        else if (tipo === 'zoom-out') TREE_ZOOM = Math.max(0.5, TREE_ZOOM - 0.1);
        else if (tipo === 'zoom-reset') TREE_ZOOM = 1;
        else if (tipo === 'zoom-fit') TREE_ZOOM = 0.72;
        renderTaskTree();
      } else if (alternar) {
        const taskId = Number(alternar.dataset.toggleTree);
        if (COLLAPSED_TREE_TASKS.has(taskId)) COLLAPSED_TREE_TASKS.delete(taskId);
        else COLLAPSED_TREE_TASKS.add(taskId);
        renderTaskTree();
      } else if (abrir) {
        abrirTarefa(Number(abrir.dataset.openTask));
      }
    });
  }
  const calendarPrev = $('btnCalendarPrev');
  if (calendarPrev) calendarPrev.addEventListener('click', () => {
    CALENDAR_CURSOR = new Date(CALENDAR_CURSOR.getFullYear(), CALENDAR_CURSOR.getMonth() - 1, 1);
    renderCalendar();
  });
  const calendarNext = $('btnCalendarNext');
  if (calendarNext) calendarNext.addEventListener('click', () => {
    CALENDAR_CURSOR = new Date(CALENDAR_CURSOR.getFullYear(), CALENDAR_CURSOR.getMonth() + 1, 1);
    renderCalendar();
  });

  $('btnNewSprint').addEventListener('click', criarSprint);
  $('sprints').addEventListener('click', e => {
    const foco = e.target.closest('[data-focus-sprint]');
    const start = e.target.closest('[data-start-sprint]');
    const close = e.target.closest('[data-close-sprint]');
    if (foco) {
      $('sprintName').focus();
      $('sprintName').scrollIntoView({ block: 'center' });
    } else if (start) {
      iniciarSprint(Number(start.dataset.startSprint));
    } else if (close) {
      encerrarSprint(Number(close.dataset.closeSprint));
    }
  });

  $('metrics').addEventListener('click', e => {
    if (e.target.closest('[data-retry-metrics]')) carregarMetricas();
  });

  $('taskClose').addEventListener('click', fecharTarefa);
  $('taskCancel').addEventListener('click', fecharTarefa);
  $('taskSave').addEventListener('click', salvarTarefa);
  $('taskDelete').addEventListener('click', apagarTarefa);

  const notifications = $('btnNotifications');
  const notificationPanel = $('notificationPanel');
  if (notifications && notificationPanel) {
    notifications.addEventListener('click', () => {
      notificationPanel.hidden = !notificationPanel.hidden;
      notifications.setAttribute('aria-expanded', notificationPanel.hidden ? 'false' : 'true');
      if (!notificationPanel.hidden) carregarNotificacoes();
    });
    const closeNotifications = $('btnCloseNotifications');
    if (closeNotifications) closeNotifications.addEventListener('click', () => {
      notificationPanel.hidden = true;
      notifications.setAttribute('aria-expanded', 'false');
    });
    document.querySelectorAll('[data-notification-filter]').forEach(botao => {
      botao.addEventListener('click', async () => {
        NOTIFICATION_FILTER = botao.dataset.notificationFilter;
        await carregarNotificacoes(false);
      });
    });
    const readAll = $('btnReadAllNotifications');
    if (readAll) readAll.addEventListener('click', async () => {
      const r = await api(base() + '/notifications/read-all', { method: 'POST' });
      if (!r.ok) toast('Não foi possível marcar as notificações como lidas.', true);
      else {
        toast(r.data && r.data.updated ? r.data.updated + ' notificação(ões) marcada(s) como lidas.' : 'Nada para marcar como lido.');
        await carregarNotificacoes(false);
      }
    });
    const openPrefs = $('btnNotificationPrefs');
    if (openPrefs) openPrefs.addEventListener('click', abrirPreferenciasNotificacoes);
    const closePrefs = $('notifPrefClose');
    if (closePrefs) closePrefs.addEventListener('click', () => {
      const overlay = $('notificationPrefsOverlay');
      if (overlay) overlay.hidden = true;
    });
    const cancelPrefs = $('notifPrefCancel');
    if (cancelPrefs) cancelPrefs.addEventListener('click', () => {
      const overlay = $('notificationPrefsOverlay');
      if (overlay) overlay.hidden = true;
    });
    const savePrefs = $('notifPrefSave');
    if (savePrefs) savePrefs.addEventListener('click', salvarPreferenciasNotificacoes);

    const clearNotifications = $('btnClearNotifications');
    if (clearNotifications) clearNotifications.addEventListener('click', async () => {
      const confirmado = window.confirm('Apagar todas as notificações? Esta ação não pode ser desfeita.');
      if (confirmado) {
        const r = await api(base() + '/notifications', { method: 'DELETE' });
        if (!r.ok) toast('Não foi possível limpar as notificações.', true);
        else {
          NOTIFICATIONS = [];
          NOTIFICATION_IDS_SEEN.clear();
          renderNotificacoes();
          toast('Notificações limpas.');
        }
      }
    });
    $('notificationList').addEventListener('click', e => {
      const itemElement = e.target.closest('[data-notification-id]');
      if (!itemElement) return;
      const item = NOTIFICATIONS.find(notification => notification.id === Number(itemElement.dataset.notificationId));
      if (item) abrirNotificacao(item);
    });
  }

  const globalTimerButton = $('btnGlobalTimer');
  const globalTimerPopup = $('globalTimerPopup');
  if (globalTimerButton && globalTimerPopup) {
    globalTimerButton.addEventListener('click', async () => {
      globalTimerPopup.hidden = !globalTimerPopup.hidden;
      globalTimerButton.classList.toggle('active', !globalTimerPopup.hidden);
      if (!globalTimerPopup.hidden) {
        renderGlobalTimerTasks();
        await carregarCronometroGlobal();
      }
    });
    $('btnGlobalTimerClose').addEventListener('click', () => {
      globalTimerPopup.hidden = true;
      globalTimerButton.classList.remove('active');
    });
    const timerStart = $('btnGlobalTimerStart');
    const timerStop = $('btnGlobalTimerStop');
    const timerPause = $('btnGlobalTimerPause');
    const timerResume = $('btnGlobalTimerResume');
    const timerManual = $('btnGlobalTimerManual');
    const timerTimesheet = $('btnGlobalTimerTimesheet');
    if (timerStart) timerStart.addEventListener('click', iniciarCronometroGlobal);
    if (timerStop) timerStop.addEventListener('click', pararCronometroGlobal);
    if (timerPause) timerPause.addEventListener('click', () => acionarCronometro('pause'));
    if (timerResume) timerResume.addEventListener('click', () => acionarCronometro('resume'));
    if (timerManual) timerManual.addEventListener('click', abrirModalTempoManual);
    if (timerTimesheet) timerTimesheet.addEventListener('click', abrirTimesheet);
    const idleKeep = $('btnTimerIdleKeep');
    const idleDiscard = $('btnTimerIdleDiscard');
    if (idleKeep) idleKeep.addEventListener('click', () => {
      IDLE_LAST_INTERACTION = Date.now();
      IDLE_WARNING_SHOWN = false;
      renderGlobalTimer();
    });
    if (idleDiscard) idleDiscard.addEventListener('click', descartarTempoOcioso);
  }

  const manualClose = $('timerManualClose');
  const manualCancel = $('timerManualCancel');
  const manualSave = $('timerManualSave');
  if (manualClose) manualClose.addEventListener('click', fecharModalTempoManual);
  if (manualCancel) manualCancel.addEventListener('click', fecharModalTempoManual);
  if (manualSave) manualSave.addEventListener('click', salvarTempoManual);
  const manualOverlay = $('timerManualOverlay');
  if (manualOverlay) manualOverlay.addEventListener('click', e => {
    if (e.target === manualOverlay) fecharModalTempoManual();
  });

  const timesheetClose = $('timesheetClose');
  const timesheetFilter = $('timesheetFilter');
  const timesheetExport = $('timesheetExport');
  if (timesheetClose) timesheetClose.addEventListener('click', () => {
    const overlay = $('timesheetOverlay');
    if (overlay) overlay.hidden = true;
  });
  if (timesheetFilter) timesheetFilter.addEventListener('click', carregarTimesheet);
  if (timesheetExport) timesheetExport.addEventListener('click', exportarTimesheet);
  const timesheetOverlay = $('timesheetOverlay');
  if (timesheetOverlay) timesheetOverlay.addEventListener('click', e => {
    if (e.target === timesheetOverlay) timesheetOverlay.hidden = true;
  });
  document.addEventListener('click', e => {
    if (e.target.closest('[data-open-timesheet]')) abrirTimesheet();
  });

  $('taskBody').addEventListener('click', async e => {
    const btnAddDep = e.target.closest('#btnAddDep');
    const btnDelDep = e.target.closest('[data-del-dep]');
    const openSubtask = e.target.closest('[data-open-subtask]');
    if (openSubtask) {
      await abrirTarefa(Number(openSubtask.dataset.openSubtask));
    } else if (btnAddDep) {
      await adicionarDependencia();
    } else if (btnDelDep) {
      await removerDependencia(Number(btnDelDep.dataset.delDep));
    }
  });

  $('taskOverlay').addEventListener('click', e => {
    if (e.target === $('taskOverlay')) fecharTarefa();
  });
  $('spaceOverlay').addEventListener('click', e => {
    if (e.target === $('spaceOverlay')) $('spaceOverlay').hidden = true;
  });
  $('projectOverlay').addEventListener('click', e => {
    if (e.target === $('projectOverlay')) $('projectOverlay').hidden = true;
  });

  document.addEventListener('keydown', tratarAtalhos);
  window.addEventListener('resize', () => {
    sincronizarPainelFiltros();
    const shell = document.querySelector('.app-shell');
    if (window.matchMedia('(max-width: 768px)').matches) {
      if (shell) shell.classList.remove('sidebar-hidden');
    } else {
      fecharSidebarMobile();
    }
    atualizarIndicadorRolagem();
  });

  bindDrag();
  renderGlobalTimerTasks();
  carregarCronometroGlobal();
}

function init() {
  renderSpacesSidebar();
  renderProjectHeader();
  atualizarFiltrosUI();
  bindEvents();
  carregarFiltrosSalvos();
  carregarNotificacoes(false);
  if (USER) {
    NOTIFICATION_POLL_INTERVAL = setInterval(() => {
      if (!document.hidden) carregarNotificacoes(true);
    }, 15000);
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) carregarNotificacoes(true);
    });
    ['click', 'keydown', 'mousemove', 'touchstart'].forEach(evento => {
      document.addEventListener(evento, () => {
        IDLE_LAST_INTERACTION = Date.now();
        IDLE_WARNING_SHOWN = false;
      }, { passive: true });
    });
  }
  if (currentProjectId) {
    carregarProjeto();
  } else {
    telaInicial();
  }
}

init();
