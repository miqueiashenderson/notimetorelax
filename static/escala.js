'use strict';

// Dados injetados pelo template em <script id="escala-data">.
const DADOS_ESCALA = JSON.parse(document.getElementById('escala-data').textContent);

const ALL_DAYS = ["Seg","Ter","Qua","Qui","Sex","Sáb","Dom"];
const DAY_FULL = {"Seg":"Segunda-feira","Ter":"Terça-feira","Qua":"Quarta-feira","Qui":"Quinta-feira","Sex":"Sexta-feira","Sáb":"Sábado","Dom":"Domingo"};
const SLOTS = DADOS_ESCALA.slots || [];
const STATUS_ORDER = ["planejado","em_andamento","concluido"];
const STATUS_META = {
  planejado:    {label:"Planejado"},
  em_andamento: {label:"Em andamento"},
  concluido:    {label:"Concluído"},
};

const WORKSPACE = DADOS_ESCALA.workspace;
let MEMBERS = DADOS_ESCALA.members || [];
let TEAMS = DADOS_ESCALA.teams || [];
let TEAM_ADD_TARGET = null;
let TEAM_ADD_SELECTED = new Set();
const EXPANDED_TEAMS_KEY = `escala_expanded_teams_${WORKSPACE.slug || 'ws'}`;
let EXPANDED_TEAMS = new Set();
try {
  const raw = JSON.parse(localStorage.getItem(EXPANDED_TEAMS_KEY) || '[]');
  if(Array.isArray(raw)) EXPANDED_TEAMS = new Set(raw.map(Number).filter(Number.isFinite));
} catch(_) { EXPANDED_TEAMS = new Set(); }
function saveExpandedTeams(){
  try { localStorage.setItem(EXPANDED_TEAMS_KEY, JSON.stringify(Array.from(EXPANDED_TEAMS))); } catch(_) {}
}
function textoNomeEquipe(valor){
  const texto = valor == null ? '' : String(valor);
  return texto.replace(/(\\r)?\\n/g, '').trim();
}
let SCHEDULE = DADOS_ESCALA.schedule || [];
const USER = DADOS_ESCALA.user;
const IS_OWNER = DADOS_ESCALA.is_owner;
const IS_ADMIN = DADOS_ESCALA.is_admin;
let ADMINS = DADOS_ESCALA.admins;
let LEADING = new Set(DADOS_ESCALA.leading_team_ids || []);

let selectedTeams = new Set(TEAMS.map(t => t.id));
let showWeekend = SCHEDULE.some(e => e.day >= 5);
let modalEntryId = null;
let eraseMode = false;
let MY_TEAMS = new Set();

function computeMyTeams(){
  const ids = new Set();
  if(USER && USER.id != null){
    TEAMS.forEach(t => {
      let mine = false;
      const members = Array.isArray(t.members) ? t.members : [];
      members.forEach(m => {
        if(m.user_id === USER.id){
          mine = true;
        }
      });
      if(mine){
        ids.add(t.id);
      }
    });
  }
  MY_TEAMS = ids;
}

function isMyTeam(teamId){
  return MY_TEAMS.has(teamId);
}

function teamById(id){ return TEAMS.find(t => t.id === id) || null; }
function canManageTeam(id){ return IS_ADMIN || LEADING.has(id); }
function manageAny(){ return IS_ADMIN || LEADING.size > 0; }
function manageableTeams(){ return TEAMS.filter(t => canManageTeam(t.id)); }
function getDays(){ return showWeekend ? ALL_DAYS : ALL_DAYS.slice(0,5); }

async function api(url, opts){
  try{
    const r = await fetch(url, opts);
    let data = null;
    try{ data = await r.json(); }catch(e){}
    return {ok:r.ok, status:r.status, data};
  }catch(e){
    return {ok:false, status:0, data:null};
  }
}
const JSONHDR = {'Content-Type':'application/json'};

// ─── Diálogo e aviso próprios (evita que o navegador bloqueie confirm/alert) ──

function uiDialog(opts){
  opts = opts || {};
  return new Promise(resolve => {
    const ov = document.getElementById('dialogOverlay');
    const titleEl = document.getElementById('dialogTitle');
    const msgEl = document.getElementById('dialogMsg');
    const input = document.getElementById('dialogInput');
    const ok = document.getElementById('dialogOk');
    const cancel = document.getElementById('dialogCancel');
    const isPrompt = opts.input !== undefined;

    titleEl.textContent = opts.title || 'Confirmar';
    msgEl.textContent = opts.message || '';
    msgEl.hidden = !opts.message;
    if(isPrompt){
      input.hidden = false;
      input.value = opts.input == null ? '' : String(opts.input);
    } else {
      input.hidden = true;
      input.value = '';
    }
    ok.textContent = opts.okLabel || 'Confirmar';
    ok.className = 'btn' + (opts.okClass || ' btn-primary') + (opts.danger ? ' btn-danger' : '');

    function cleanup(val){
      ov.classList.remove('show');
      ok.onclick = null; cancel.onclick = null; ov.onclick = null;
      input.onkeydown = null;
      document.removeEventListener('keydown', onKey);
      resolve(val);
    }
    function cancelVal(){ cleanup(isPrompt ? null : false); }
    function confirmVal(){ cleanup(isPrompt ? input.value : true); }
    function onKey(e){
      if(e.key === 'Escape') cancelVal();
      else if(e.key === 'Enter' && !isPrompt) confirmVal();
    }
    ok.onclick = confirmVal;
    cancel.onclick = cancelVal;
    ov.onclick = (e) => { if(e.target === ov) cancelVal(); };
    input.onkeydown = (e) => { if(e.key === 'Enter') confirmVal(); };
    document.addEventListener('keydown', onKey);
    ov.classList.add('show');
    if(isPrompt) setTimeout(() => { input.focus(); input.select(); }, 10);
  });
}
function uiConfirm(message, opts){ return uiDialog(Object.assign({message}, opts || {})); }
function uiPrompt(message, value, opts){ return uiDialog(Object.assign({message, input:value}, opts || {})); }

let _toastTimer = null;
function uiToast(msg, kind){
  const t = document.getElementById('toast');
  if(!t) return;
  t.textContent = msg;
  t.className = 'toast show' + (kind ? ' toast-' + kind : '');
  clearTimeout(_toastTimer);
  _toastTimer = setTimeout(() => { t.className = 'toast'; }, 3600);
}

async function refresh(){
  const base = `/api/workspace/${WORKSPACE.slug}`;
  const [t, s] = await Promise.all([api(`${base}/teams`), api(`${base}/schedule`)]);
  if(t.ok && Array.isArray(t.data)) TEAMS = t.data;
  if(s.ok && Array.isArray(s.data)) SCHEDULE = s.data;
  const ids = new Set(TEAMS.map(x => x.id));
  selectedTeams = new Set([...selectedTeams].filter(id => ids.has(id)));
  if(!selectedTeams.size && TEAMS.length && !window.__filtersTouched) selectedTeams = ids;
  renderAll();
}

function updateMyTeamsButton(){
  const myBtn = document.getElementById('btnMyTeams');
  if(myBtn){
    const hasMine = MY_TEAMS.size > 0;
    let title = 'Você não faz parte de nenhuma equipe';
    if(hasMine){
      title = 'Mostrar apenas as equipes em que você participa';
    }
    myBtn.disabled = !hasMine;
    myBtn.title = title;
  }
}

function renderAll(){ computeMyTeams(); renderTeams(); renderFilters(); renderGrid(); renderAdmins(); updateMyTeamsButton(); }

// Atualizações locais do estado (evitam um GET completo a cada escrita).
function upsertEntries(novas){
  if(!Array.isArray(novas) || !novas.length) return;
  const byId = new Map(SCHEDULE.map(e => [e.id, e]));
  novas.forEach(e => { if(e && e.id != null) byId.set(e.id, e); });
  SCHEDULE = [...byId.values()];
}
function removeEntries(ids){
  const s = new Set(ids);
  SCHEDULE = SCHEDULE.filter(e => !s.has(e.id));
}

// Atualiza TEAMS localmente a partir do payload de uma equipe (POST/PATCH).
function upsertTeam(team){
  if(!team || team.id == null) return;
  const idx = TEAMS.findIndex(t => t.id === team.id);
  if(idx >= 0) TEAMS[idx] = team;
  else TEAMS.push(team);
  computeMyTeams();
}
function removeTeamLocal(teamId){
  TEAMS = TEAMS.filter(t => t.id !== teamId);
  selectedTeams.delete(teamId);
  SCHEDULE = SCHEDULE.filter(e => e.team_id !== teamId);
  computeMyTeams();
}

// ─── Equipes ────────────────────────────────────────────────────────────────

function renderTeams(){
  const box = document.getElementById('teamsBox');
  if(!box) return;
  box.innerHTML = '';
  document.getElementById('createTeamForm').hidden = !IS_ADMIN;
  document.getElementById('readOnlyNote').hidden = manageAny();

  if(!TEAMS.length){
    const p = document.createElement('p');
    p.className = 'muted';
    p.textContent = IS_ADMIN
      ? 'Nenhuma equipe criada ainda. Use o campo acima para criar a primeira.'
      : 'Nenhuma equipe criada ainda.';
    box.appendChild(p);
    return;
  }

  TEAMS.forEach(t => {
    const card = document.createElement('div');
    card.className = 'team-card';
    const mine = isMyTeam(t.id);
    if(mine){
      card.classList.add('my-team');
    }

    const head = document.createElement('div');
    head.className = 'team-head';
    const dot = document.createElement('span');
    dot.className = 'team-dot';
    dot.style.background = t.color;
    const nm = document.createElement('span');
    nm.className = 'team-name';
    nm.textContent = textoNomeEquipe(t.name);
    nm.title = textoNomeEquipe(t.name);
    head.append(dot, nm);
    if(mine){
      const badge = document.createElement('span');
      badge.className = 'my-team-badge';
      badge.textContent = 'Sua equipe';
      head.appendChild(badge);
    }
    const count = document.createElement('span');
    count.className = 'team-count';
    let integrantesLabel = 'integrantes';
    if(t.members.length === 1){
      integrantesLabel = 'integrante';
    }
    count.textContent = `${t.members.length} ${integrantesLabel}`;
    head.appendChild(count);
    const collapsed = !EXPANDED_TEAMS.has(t.id);
    const collapseBtn = document.createElement('button');
    collapseBtn.type = 'button';
    collapseBtn.className = 'team-collapse-btn';
    collapseBtn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
    collapseBtn.title = collapsed ? 'Expandir equipe' : 'Minimizar equipe';
    collapseBtn.textContent = collapsed ? '▸ Expandir' : '▾ Minimizar';
    collapseBtn.onclick = () => {
      if(EXPANDED_TEAMS.has(t.id)) EXPANDED_TEAMS.delete(t.id);
      else EXPANDED_TEAMS.add(t.id);
      saveExpandedTeams();
      renderTeams();
    };
    head.appendChild(collapseBtn);
    card.appendChild(head);
    card.classList.toggle('collapsed', collapsed);

    const list = document.createElement('div');
    list.className = 'team-members';
    if(!t.members.length){
      const p = document.createElement('span');
      p.className = 'muted';
      p.textContent = 'Sem integrantes';
      list.appendChild(p);
    }
    t.members.forEach(m => {
      const row = document.createElement('div');
      row.className = 'team-member';
      const main = document.createElement('div');
      main.className = 'team-member-main';
      const md = document.createElement('span');
      md.className = 'avatar-dot';
      md.style.background = m.color;
      const mn = document.createElement('span');
      mn.className = 'team-mname';
      mn.textContent = m.name + (USER && m.user_id === USER.id ? ' (você)' : '');
      main.append(md, mn);
      if(m.is_leader){
        const tag = document.createElement('span');
        tag.className = 'leader-tag';
        tag.textContent = 'líder';
        main.appendChild(tag);
      }
      row.appendChild(main);
      if(canManageTeam(t.id)){
        const actions = document.createElement('span');
        actions.className = 'team-member-actions';
        if(IS_ADMIN){
          const lb = document.createElement('button');
          lb.className = 'mini-btn';
          lb.type = 'button';
          lb.textContent = m.is_leader ? 'remover líder' : 'tornar líder';
          lb.onclick = () => setLeader(t.id, m.member_id, !m.is_leader);
          actions.appendChild(lb);
        }
        const rm = document.createElement('button');
        rm.className = 'mini-btn danger';
        rm.type = 'button';
        rm.textContent = 'remover';
        rm.onclick = () => removeMemberFromTeam(t.id, m.member_id, m.name);
        actions.appendChild(rm);
        row.appendChild(actions);
      }
      list.appendChild(row);
    });
    card.appendChild(list);

    if(canManageTeam(t.id)){
      const avail = MEMBERS.filter(m => !t.members.some(tm => tm.member_id === m.id));
      const addRow = document.createElement('div');
      addRow.className = 'team-add';
      const btn = document.createElement('button');
      btn.className = 'btn';
      btn.type = 'button';
      btn.textContent = avail.length ? 'Adicionar integrantes' : 'Todos já estão na equipe';
      btn.disabled = !avail.length;
      btn.onclick = () => openTeamMembersModal(t.id);
      addRow.appendChild(btn);
      card.appendChild(addRow);
    }

    if(IS_ADMIN){
      const ctl = document.createElement('div');
      ctl.className = 'team-ctl';
      const ren = document.createElement('button');
      ren.className = 'mini-btn';
      ren.textContent = 'renomear';
      ren.onclick = () => renameTeam(t);
      const del = document.createElement('button');
      del.className = 'mini-btn danger';
      del.textContent = 'apagar equipe';
      del.onclick = () => removeTeam(t);
      ctl.append(ren, del);
      card.appendChild(ctl);
    }

    box.appendChild(card);
  });
}

// ─── Administradores do workspace (criador + co-donos) ──────────────────────

function adminUserIds(){
  return new Set((ADMINS && ADMINS.admins ? ADMINS.admins : []).map(a => a.user_id));
}
function isOwnerUser(uid){
  return ADMINS && ADMINS.owner_id != null && uid === ADMINS.owner_id;
}

function renderAdmins(){
  const box = document.getElementById('adminsBox');
  if(!box) return;
  box.innerHTML = '';

  const chips = [];
  if(ADMINS && ADMINS.owner){
    chips.push({name: ADMINS.owner.name, color: ADMINS.owner.color, badge: 'criador', memberId: ADMINS.owner.member_id, removable: false});
  }
  (ADMINS && ADMINS.admins ? ADMINS.admins : []).forEach(a => {
    chips.push({name: a.name, color: a.color, badge: 'co-dono', memberId: a.member_id, removable: true});
  });

  chips.forEach(c => {
    const chip = document.createElement('span');
    chip.className = 'team-member';
    chip.style.border = '1px solid var(--line)';
    chip.style.borderRadius = '6px';
    chip.style.padding = '5px 9px';
    const dot = document.createElement('span');
    dot.className = 'avatar-dot';
    dot.style.background = c.color || 'var(--cyan)';
    const nm = document.createElement('span');
    nm.className = 'team-mname';
    nm.textContent = c.name || 'Usuário';
    const tag = document.createElement('span');
    tag.className = 'leader-tag';
    tag.textContent = c.badge;
    chip.append(dot, nm, tag);
    if(c.removable && IS_OWNER && c.memberId != null){
      const rm = document.createElement('button');
      rm.className = 'mini-btn danger';
      rm.textContent = 'remover';
      rm.onclick = () => demoteAdmin(c.memberId, c.name);
      chip.appendChild(rm);
    }
    box.appendChild(chip);
  });

  const addBox = document.getElementById('adminsAdd');
  if(!addBox) return;
  if(!IS_OWNER){ addBox.hidden = true; return; }

  const uids = adminUserIds();
  const disponiveis = MEMBERS.filter(m => m.user_id && !isOwnerUser(m.user_id) && !uids.has(m.user_id));
  const pick = document.getElementById('adminPick');
  const btn = document.getElementById('btnAddAdmin');
  pick.innerHTML = '';
  const opt0 = document.createElement('option');
  opt0.value = '';
  opt0.textContent = disponiveis.length ? 'Escolher integrante com conta…' : 'Nenhum integrante com conta disponível';
  pick.appendChild(opt0);
  disponiveis.forEach(m => {
    const o = document.createElement('option');
    o.value = String(m.id);
    o.textContent = m.name + (m.course ? ' · ' + m.course : '');
    pick.appendChild(o);
  });
  pick.disabled = !disponiveis.length;
  btn.disabled = !disponiveis.length;
  addBox.hidden = false;
}

async function promoteAdmin(memberId){
  const res = await api(`/api/workspace/${WORKSPACE.slug}/admins`, {
    method:'POST', headers:JSONHDR, body:JSON.stringify({member_id:memberId})
  });
  if(!res.ok || (res.data && res.data.erro)){
    uiToast((res.data && res.data.erro) || 'Não foi possível promover.', 'erro');
    return;
  }
  ADMINS = res.data;
  renderAdmins();
  renderTeams();
  uiToast('Co-dono adicionado.');
}

async function demoteAdmin(memberId, name){
  if(!await uiConfirm(`Remover ${name} do cargo de co-dono?`, {title:'Remover co-dono', okLabel:'Remover', danger:true})) return;
  const res = await api(`/api/workspace/${WORKSPACE.slug}/admins/${memberId}`, {method:'DELETE'});
  if(!res.ok || (res.data && res.data.erro)){
    uiToast((res.data && res.data.erro) || 'Não foi possível remover.', 'erro');
    return;
  }
  ADMINS = res.data;
  renderAdmins();
  renderTeams();
  uiToast('Co-dono removido.');
}

function renderFilters(){
  const box = document.getElementById('teamFilters');
  if(!box) return;
  box.innerHTML = '';
  if(!TEAMS.length){
    const p = document.createElement('span');
    p.className = 'muted';
    p.textContent = 'Sem equipes para filtrar.';
    box.appendChild(p);
    return;
  }
  TEAMS.forEach(t => {
    const b = document.createElement('button');
    b.className = 'btn btn-filter';
    if(selectedTeams.has(t.id)){
      b.classList.add('active');
    }
    const mine = isMyTeam(t.id);
    if(mine){
      b.classList.add('my-team-filter');
      b.title = 'Você faz parte desta equipe';
    }
    const dot = document.createElement('span');
    dot.className = 'avatar-dot';
    dot.style.background = t.color;
    b.appendChild(dot);
    b.appendChild(document.createTextNode(' ' + textoNomeEquipe(t.name)));
    if(mine){
      const pill = document.createElement('span');
      pill.className = 'my-team-pill';
      pill.textContent = 'Sua';
      b.appendChild(pill);
    }
    b.onclick = () => {
      window.__filtersTouched = true;
      if(selectedTeams.has(t.id)){
        selectedTeams.delete(t.id);
      } else {
        selectedTeams.add(t.id);
      }
      renderFilters();
      renderGrid();
    };
    box.appendChild(b);
  });
  updateMyTeamsButton();
}

function renderGrid(){
  const table = document.getElementById('schedGrid');
  if(!table) return;
  CELL_MAP.clear();
  table.innerHTML = '';
  const days = getDays();
  const canManageAny = manageableTeams().length > 0;

  const porCelula = new Map();
  for(let i = 0; i < SCHEDULE.length; i++){
    const e = SCHEDULE[i];
    if(!selectedTeams.has(e.team_id)) continue;
    const k = `${e.day},${e.slot}`;
    let list = porCelula.get(k);
    if(!list){
      list = [];
      porCelula.set(k, list);
    }
    list.push(e);
  }

  const thead = document.createElement('tr');
  const th0 = document.createElement('th');
  th0.className = 'time-col';
  th0.textContent = 'Horário';
  thead.appendChild(th0);
  days.forEach(d => {
    const th = document.createElement('th');
    if(d === 'Sáb' || d === 'Dom') th.className = 'weekend';
    th.textContent = d;
    thead.appendChild(th);
  });
  table.appendChild(thead);

  SLOTS.forEach((slotLabel, s) => {
    const row = document.createElement('tr');
    const timeTd = document.createElement('td');
    timeTd.className = 'time-col';
    timeTd.textContent = slotLabel;
    row.appendChild(timeTd);

    days.forEach(dayLabel => {
      const d = ALL_DAYS.indexOf(dayLabel);
      const td = document.createElement('td');
      td.className = 'cell';
      td.dataset.d = String(d);
      td.dataset.s = String(s);
      CELL_MAP.set(`${d},${s}`, td);
      const entries = porCelula.get(`${d},${s}`) || [];

      if(canManageAny){
        td.classList.add('addable');
        td.title = 'Clique para adicionar, ou arraste para selecionar vários horários';
        const addBtn = document.createElement('button');
        addBtn.type = 'button';
        addBtn.className = 'cell-add';
        addBtn.textContent = '+';
        addBtn.title = 'Adicionar equipe neste horário';
        addBtn.setAttribute('aria-label', 'Adicionar equipe neste horário');
        addBtn.addEventListener('pointerdown', ev => ev.stopPropagation());
        addBtn.addEventListener('click', ev => {
          ev.stopPropagation();
          openBulkModal([[d, s]]);
        });
        td.appendChild(addBtn);
      }

      if(!entries.length){
        const empty = document.createElement('div');
        empty.className = 'cell-empty';
        empty.textContent = '·';
        td.appendChild(empty);
      } else {
        entries.forEach(e => td.appendChild(buildChip(e)));
      }
      row.appendChild(td);
    });
    table.appendChild(row);
  });

  const hint = document.getElementById('gridHint');
  if(hint){
    if(!canManageAny){
      hint.textContent = 'Somente leitura.';
    } else if(eraseMode){
      hint.textContent = '🗑 Modo apagar: arraste sobre os blocos para apagá-los.';
      hint.style.color = 'var(--magenta)';
    } else {
      hint.textContent = 'Clique ou arraste células para escalar; arraste o ⠿ de um bloco para estendê-lo; use + para adicionar outra equipe ao horário.';
      hint.style.color = '';
    }
  }
}

function buildChip(e){
  const team = teamById(e.team_id);
  const mine = team ? isMyTeam(team.id) : false;
  const chip = document.createElement('div');
  chip.className = 'sched-chip st-' + e.status;
  if(mine){
    chip.classList.add('my-team');
  }
  chip.style.borderLeftColor = team ? team.color : '#888';

  const nm = document.createElement('span');
  nm.className = 'sched-team';
  let teamLabel = 'Equipe removida';
  if(team){
    teamLabel = textoNomeEquipe(team.name);
  }
  nm.textContent = teamLabel;
  chip.appendChild(nm);

  if(mine){
    const myTag = document.createElement('span');
    myTag.className = 'my-team-chip-tag';
    myTag.textContent = 'Sua equipe';
    chip.appendChild(myTag);
  }

  if(e.task){
    const tk = document.createElement('span');
    tk.className = 'sched-task';
    tk.textContent = e.task;
    chip.appendChild(tk);
  }

  const st = document.createElement('span');
  st.className = 'sched-status st-' + e.status;
  st.textContent = (STATUS_META[e.status] || {label:e.status}).label;
  chip.appendChild(st);

  if(e.conflicts && e.conflicts.length){
    const w = document.createElement('span');
    w.className = 'sched-warn';
    w.textContent = '⚠ ' + e.conflicts.length + ' em conflito';
    w.title = 'Com aula/compromisso: ' + e.conflicts.map(c => c.name).join(', ');
    chip.appendChild(w);
  }

  if(canManageTeam(e.team_id)){
    chip.classList.add('editable');
    chip.dataset.entryId = String(e.id);
    let title = 'Clique para editar ou arraste o ⠿ para estender a vários horários';
    if(mine){
      title = 'Sua equipe. ' + title;
    }
    chip.title = title;
    const handle = document.createElement('span');
    handle.className = 'drag-handle';
    handle.textContent = '⠿';
    chip.appendChild(handle);
  } else if(mine){
    chip.title = 'Você faz parte desta equipe';
  }
  return chip;
}

// ─── Arrastar (estilo Excel) ────────────────────────────────────────────────

let dragState = null;
const dragHintEl = document.getElementById('dragHint');
const CELL_MAP = new Map();
let lastHighlighted = [];
let dragRafId = null;
let lastDragEv = null;
let hintSize = null;

function visibleDays(){ return getDays(); }

function rectCells(aD, aS, bD, bS){
  const days = visibleDays();
  const minD = Math.min(aD, bD), maxD = Math.max(aD, bD);
  const minS = Math.min(aS, bS), maxS = Math.max(aS, bS);
  const cells = [];
  for(let d = minD; d <= maxD; d++){
    if(!days.includes(ALL_DAYS[d])) continue;
    for(let s = minS; s <= maxS; s++) cells.push([d, s]);
  }
  return cells;
}

function cellEl(d, s){
  return CELL_MAP.get(`${d},${s}`) || document.querySelector(`td.cell[data-d="${d}"][data-s="${s}"]`);
}

function clearHighlights(){
  if(lastHighlighted.length){
    for(let i = 0; i < lastHighlighted.length; i++){
      lastHighlighted[i].classList.remove('drop-target', 'erase');
    }
    lastHighlighted = [];
  }
}

function paintHighlight(cells, mode){
  clearHighlights();
  for(let i = 0; i < cells.length; i++){
    const el = cellEl(cells[i][0], cells[i][1]);
    if(el){
      el.classList.add('drop-target');
      if(mode === 'erase') el.classList.add('erase');
      lastHighlighted.push(el);
    }
  }
}

function showDragHint(ev, text){
  if(!dragHintEl) return;
  dragHintEl.textContent = text;
  dragHintEl.style.display = 'block';
  if(!hintSize){
    hintSize = { w: dragHintEl.offsetWidth || 160, h: dragHintEl.offsetHeight || 30 };
  }
  let x = ev.clientX + 14;
  let y = ev.clientY + 14;
  if(x + hintSize.w > window.innerWidth - 6) x = ev.clientX - hintSize.w - 14;
  if(x < 6) x = 6;
  if(y + hintSize.h > window.innerHeight - 6) y = ev.clientY - hintSize.h - 14;
  if(y < 6) y = 6;
  dragHintEl.style.left = x + 'px';
  dragHintEl.style.top = y + 'px';
}

function hideDragHint(){
  hintSize = null;
  if(dragHintEl) dragHintEl.style.display = 'none';
}

function startDrag(ev, state){
  if(ev.button !== undefined && ev.button !== 0) return;
  if(ev.pointerType !== 'touch') ev.preventDefault();
  state.startX = ev.clientX;
  state.startY = ev.clientY;
  state.curD = state.anchorD;
  state.curS = state.anchorS;
  state.moved = false;
  dragState = state;
  window.addEventListener('pointermove', onDragMove);
  window.addEventListener('pointerup', onDragEnd, {once:true});
  window.addEventListener('pointercancel', onDragEnd, {once:true});
}

function onGridPointerDown(ev){
  if(ev.button !== undefined && ev.button !== 0) return;
  const chipEl = ev.target.closest('.sched-chip.editable');
  if(chipEl && !eraseMode){
    const entryId = Number(chipEl.dataset.entryId);
    const entry = SCHEDULE.find(x => x.id === entryId);
    if(entry && canManageTeam(entry.team_id)){
      ev.stopPropagation();
      startDrag(ev, {
        mode: 'paint',
        entryId: entry.id,
        anchorD: entry.day,
        anchorS: entry.slot,
        payload: {team_id: entry.team_id, task: entry.task, status: entry.status},
      });
      return;
    }
  }

  const td = ev.target.closest('td.cell');
  if(td && td.dataset.d !== undefined && td.dataset.s !== undefined){
    if(ev.target.closest('.sched-chip') && !eraseMode) return;
    if(!manageableTeams().length) return;
    const d = Number(td.dataset.d);
    const s = Number(td.dataset.s);
    startDrag(ev, {mode: eraseMode ? 'erase' : 'select', anchorD: d, anchorS: s});
  }
}

function onDragMove(ev){
  lastDragEv = ev;
  if(!dragRafId){
    dragRafId = requestAnimationFrame(processDragMove);
  }
}

function processDragMove(){
  dragRafId = null;
  const ev = lastDragEv;
  if(!dragState || !ev) return;
  if(!dragState.moved){
    const dx = ev.clientX - dragState.startX;
    const dy = ev.clientY - dragState.startY;
    if(Math.abs(dx) < 6 && Math.abs(dy) < 6) return;
    dragState.moved = true;
    document.body.classList.add('dragging');
  }
  const el = document.elementFromPoint(ev.clientX, ev.clientY);
  const td = el && el.closest ? el.closest('td.cell') : null;
  if(!td || td.dataset.d === undefined) return;
  const d = Number(td.dataset.d), s = Number(td.dataset.s);
  if(dragState.curD === d && dragState.curS === s){
    let acao = 'Selecionados';
    if(dragState.mode === 'paint') acao = 'Estender para';
    else if(dragState.mode === 'erase') acao = 'Apagar de';
    const count = rectCells(dragState.anchorD, dragState.anchorS, d, s).length;
    showDragHint(ev, `${acao} ${count} horário${count === 1 ? '' : 's'}`);
    return;
  }
  dragState.curD = d;
  dragState.curS = s;
  const cells = rectCells(dragState.anchorD, dragState.anchorS, d, s);
  paintHighlight(cells, dragState.mode);
  let acao = 'Selecionados';
  if(dragState.mode === 'paint') acao = 'Estender para';
  else if(dragState.mode === 'erase') acao = 'Apagar de';
  showDragHint(ev, `${acao} ${cells.length} horário${cells.length === 1 ? '' : 's'}`);
}

function onDragEnd(ev){
  if(dragRafId){
    cancelAnimationFrame(dragRafId);
    dragRafId = null;
  }
  lastDragEv = null;
  window.removeEventListener('pointermove', onDragMove);
  window.removeEventListener('pointerup', onDragEnd);
  window.removeEventListener('pointercancel', onDragEnd);
  const st = dragState;
  dragState = null;
  document.body.classList.remove('dragging');
  clearHighlights();
  hideDragHint();
  if(!st) return;

  if(!st.moved){
    if(st.mode === 'paint'){
      const e = SCHEDULE.find(x => x.id === st.entryId);
      if(e) openEntryModal(e);
    } else if(st.mode === 'erase'){
      eraseCells([[st.anchorD, st.anchorS]]);
    } else {
      openBulkModal([[st.anchorD, st.anchorS]]);
    }
    return;
  }

  const cells = rectCells(st.anchorD, st.anchorS, st.curD, st.curS);
  if(!cells.length) return;
  if(st.mode === 'paint'){
    bulkCreate(st.payload.team_id, st.payload.task, st.payload.status, cells);
  } else if(st.mode === 'erase'){
    eraseCells(cells);
  } else {
    openBulkModal(cells);
  }
}

function entriesInCells(cells){
  const keys = new Set(cells.map(([d, s]) => d + ',' + s));
  return SCHEDULE.filter(e =>
    keys.has(e.day + ',' + e.slot) &&
    selectedTeams.has(e.team_id) &&
    canManageTeam(e.team_id)
  );
}

async function eraseCells(cells){
  const alvo = entriesInCells(cells);
  if(!alvo.length){
    hideDragHint();
    return;
  }
  const rotulo = alvo.length === 1 ? '1 entrada' : `${alvo.length} entradas`;
  const ok = await uiConfirm(`Apagar ${rotulo} da escala?`, {
    title: 'Apagar da escala', okLabel: 'Apagar', danger: true,
  });
  if(!ok) return;
  const res = await api(`/api/workspace/${WORKSPACE.slug}/schedule/bulk-delete`, {
    method:'POST', headers:JSONHDR, body:JSON.stringify({ids: alvo.map(e => e.id)})
  });
  if(!res.ok || (res.data && res.data.erro)){
    uiToast((res.data && res.data.erro) || 'Não foi possível apagar.', 'erro');
    return;
  }
  removeEntries(alvo.map(e => e.id));
  renderGrid();
  uiToast(`${rotulo} apagada${alvo.length === 1 ? '' : 's'}.`);
}

// ─── Modal ──────────────────────────────────────────────────────────────────

const overlay = document.getElementById('entryOverlay');
const mTeam = document.getElementById('mTeam');
const mTeamField = document.getElementById('mTeamField');
const mTeamsField = document.getElementById('mTeamsField');
const mTeamsBox = document.getElementById('mTeamsBox');
const mDay = document.getElementById('mDay');
const mSlot = document.getElementById('mSlot');
const mTask = document.getElementById('mTask');
const mStatus = document.getElementById('mStatus');
const btnDeleteEntry = document.getElementById('btnDeleteEntry');
let modalCells = null;

function fillSelect(sel, items){
  sel.innerHTML = '';
  items.forEach(it => {
    const o = document.createElement('option');
    o.value = String(it.value);
    o.textContent = it.label;
    sel.appendChild(o);
  });
}

function fillTeamsPicker(items, selectedIds){
  mTeamsBox.innerHTML = '';
  if(!items.length){
    const p = document.createElement('span');
    p.className = 'team-pick-empty';
    p.textContent = 'Nenhuma equipe editável.';
    mTeamsBox.appendChild(p);
  }
  items.forEach(it => {
    const label = document.createElement('label');
    label.className = 'team-pick';
    const input = document.createElement('input');
    input.type = 'checkbox';
    input.value = String(it.value);
    input.checked = selectedIds.has(it.value);
    const dot = document.createElement('span');
    dot.className = 'avatar-dot';
    dot.style.background = it.color || 'var(--cyan)';
    const name = document.createElement('span');
    name.textContent = it.label;
    label.append(input, dot, name);
    mTeamsBox.appendChild(label);
  });
}

function selectedTeamIds(){
  const ids = [];
  mTeamsBox.querySelectorAll('input[type="checkbox"]:checked').forEach(el => {
    ids.push(Number(el.value));
  });
  return ids;
}

function conflictMsg(data){
  const nomes = (data.conflicts || []).map(c => c.name).join(', ');
  return `${nomes} têm aula/compromisso em horário(s) selecionado(s). Escalar mesmo assim?`;
}

function prepareModalFields(){
  const options = manageableTeams().map(t => ({value:t.id, label:textoNomeEquipe(t.name), color:t.color}));
  if(!options.length){
    uiToast('Você ainda não pode editar nenhuma equipe.', 'erro');
    return null;
  }
  fillSelect(mTeam, options);
  fillSelect(mDay, ALL_DAYS.map((lbl, i) => ({value:i, label:DAY_FULL[lbl]})));
  fillSelect(mSlot, SLOTS.map((lbl, i) => ({value:i, label:lbl})));
  fillSelect(mStatus, STATUS_ORDER.map(s => ({value:s, label:STATUS_META[s].label})));
  return options;
}

function openEntryModal(entry){
  modalEntryId = entry.id;
  modalCells = null;
  const options = prepareModalFields();
  if(!options) return;
  mTeamField.hidden = false;
  mTeamsField.hidden = true;
  document.getElementById('whenFields').hidden = false;
  document.getElementById('whenInfo').hidden = true;
  document.getElementById('modalTitle').textContent = 'Editar entrada da escala';
  mTeam.value = String(entry.team_id);
  mDay.value = String(entry.day);
  mSlot.value = String(entry.slot);
  mTask.value = entry.task || '';
  mStatus.value = entry.status;
  btnDeleteEntry.hidden = false;
  overlay.classList.add('show');
}

function openBulkModal(cells){
  modalEntryId = null;
  modalCells = cells.slice();
  const options = prepareModalFields();
  if(!options) return;
  mTeamField.hidden = true;
  mTeamsField.hidden = false;
  document.getElementById('whenFields').hidden = true;
  const info = document.getElementById('whenInfo');
  if(cells.length === 1){
    const [d, s] = cells[0];
    info.textContent = `${DAY_FULL[ALL_DAYS[d]]} · ${SLOTS[s]}`;
  } else {
    const ds = cells.map(c => c[0]), ss = cells.map(c => c[1]);
    const d0 = Math.min(...ds), d1 = Math.max(...ds);
    const s0 = Math.min(...ss), s1 = Math.max(...ss);
    info.textContent = `${ALL_DAYS[d0]} ${SLOTS[s0]} → ${ALL_DAYS[d1]} ${SLOTS[s1]} (${cells.length} horários)`;
  }
  info.hidden = false;
  const n = cells.length;
  document.getElementById('modalTitle').textContent =
    n === 1 ? 'Nova entrada na escala' : `Novo bloco — ${n} horários`;

  // Pré-seleciona a primeira equipe que ainda não está no bloco, para que
  // adicionar outra equipe a um horário ocupado seja imediato.
  const chaves = new Set(cells.map(c => c[0] + ',' + c[1]));
  const presentes = new Set();
  SCHEDULE.forEach(e => {
    if(chaves.has(e.day + ',' + e.slot)) presentes.add(e.team_id);
  });
  const padrao = new Set();
  const primeiraDisponivel = options.find(t => !presentes.has(t.value));
  if(primeiraDisponivel) padrao.add(primeiraDisponivel.value);
  fillTeamsPicker(options, padrao);
  mTask.value = '';
  mStatus.value = 'planejado';
  btnDeleteEntry.hidden = true;
  overlay.classList.add('show');
}

function closeModal(){
  overlay.classList.remove('show');
  modalEntryId = null;
  modalCells = null;
}

async function saveEntry(){
  if(!modalEntryId && !modalCells) return;
  const task = mTask.value;
  const status = mStatus.value;
  const base = `/api/workspace/${WORKSPACE.slug}`;
  let url, method, payload;
  if(modalEntryId){
    const team_id = Number(mTeam.value);
    url = `${base}/schedule/${modalEntryId}`;
    method = 'PATCH';
    payload = {team_id, task, status, day:Number(mDay.value), slot:Number(mSlot.value)};
  } else {
    const team_ids = selectedTeamIds();
    if(!team_ids.length){
      uiToast('Selecione pelo menos uma equipe.', 'erro');
      return;
    }
    url = `${base}/schedule/bulk`;
    method = 'POST';
    payload = {team_ids, task, status, cells: modalCells.slice()};
  }

  const btn = document.getElementById('btnSaveEntry');
  btn.disabled = true;
  let res = await api(url, {method, headers:JSONHDR, body:JSON.stringify(payload)});
  if(res.status === 409 && res.data && res.data.needs_confirm){
    if(await uiConfirm(conflictMsg(res.data), {title:'Conflito de horário', okLabel:'Escalar mesmo assim'})){
      payload.force = true;
      res = await api(url, {method, headers:JSONHDR, body:JSON.stringify(payload)});
    } else {
      btn.disabled = false;
      return;
    }
  }
  btn.disabled = false;
  if(!res.ok || (res.data && res.data.erro)){
    uiToast((res.data && res.data.erro) || 'Não foi possível salvar.', 'erro');
    return;
  }
  // Atualiza só a grade, sem refazer GET(/teams) nem GET(/schedule).
  if(modalEntryId){
    if(res.data && res.data.id != null) upsertEntries([res.data]);
  } else if(res.data && Array.isArray(res.data.entries)){
    upsertEntries(res.data.entries);
  }
  closeModal();
  renderGrid();
}

async function bulkCreate(team_id, task, status, cells, force){
  const payload = {team_id, task, status, cells, force: !!force};
  const res = await api(`/api/workspace/${WORKSPACE.slug}/schedule/bulk`, {
    method:'POST', headers:JSONHDR, body:JSON.stringify(payload)
  });
  if(res.status === 409 && res.data && res.data.needs_confirm){
    if(await uiConfirm(conflictMsg(res.data), {title:'Conflito de horário', okLabel:'Escalar mesmo assim'})){
      return bulkCreate(team_id, task, status, cells, true);
    }
    return;
  }
  if(!res.ok || (res.data && res.data.erro)){
    uiToast((res.data && res.data.erro) || 'Não foi possível salvar o bloco.', 'erro');
    return;
  }
  if(res.data && Array.isArray(res.data.entries)) upsertEntries(res.data.entries);
  renderGrid();
}

async function deleteEntry(){
  if(!modalEntryId) return;
  if(!await uiConfirm('Apagar esta entrada da escala?', {title:'Apagar entrada', okLabel:'Apagar', danger:true})) return;
  const res = await api(`/api/workspace/${WORKSPACE.slug}/schedule/${modalEntryId}`, {method:'DELETE'});
  if(!res.ok || (res.data && res.data.erro)){
    uiToast((res.data && res.data.erro) || 'Não foi possível apagar.', 'erro');
    return;
  }
  removeEntries([modalEntryId]);
  closeModal();
  renderGrid();
  uiToast('Entrada apagada.');
}

// ─── Ações de equipe ────────────────────────────────────────────────────────

async function createTeam(){
  const input = document.getElementById('newTeamName');
  const name = input.value.trim();
  if(!name){ uiToast('Informe o nome da equipe.', 'erro'); return; }
  const res = await api(`/api/workspace/${WORKSPACE.slug}/teams`, {
    method:'POST', headers:JSONHDR, body:JSON.stringify({name})
  });
  if(!res.ok || (res.data && res.data.erro)){
    uiToast((res.data && res.data.erro) || 'Não foi possível criar a equipe.', 'erro');
    return;
  }
  input.value = '';
  if(res.data && res.data.id){
    selectedTeams.add(res.data.id);
    upsertTeam(res.data);
    renderTeams();
    renderFilters();
    renderGrid();
    updateMyTeamsButton();
  }
  uiToast(`Equipe "${name}" criada.`);
}

async function renameTeam(team){
  const name = await uiPrompt('Novo nome da equipe', textoNomeEquipe(team.name), {title:'Renomear equipe', okLabel:'Salvar'});
  if(name === null) return;
  if(!name.trim()){ uiToast('Nome inválido.', 'erro'); return; }
  const res = await api(`/api/workspace/${WORKSPACE.slug}/teams/${team.id}`, {
    method:'PATCH', headers:JSONHDR, body:JSON.stringify({name:name.trim()})
  });
  if(!res.ok || (res.data && res.data.erro)){ uiToast((res.data&&res.data.erro)||'Erro ao renomear.', 'erro'); return; }
  upsertTeam(res.data);
  renderTeams();
  renderFilters();
  renderGrid();
}

async function removeTeam(team){
  if(!await uiConfirm(`Apagar a equipe "${textoNomeEquipe(team.name)}"? As entradas da escala dela também serão removidas.`, {title:'Apagar equipe', okLabel:'Apagar', danger:true})) return;
  const res = await api(`/api/workspace/${WORKSPACE.slug}/teams/${team.id}`, {method:'DELETE'});
  if(!res.ok || (res.data && res.data.erro)){ uiToast((res.data&&res.data.erro)||'Erro ao apagar.', 'erro'); return; }
  removeTeamLocal(team.id);
  renderTeams();
  renderFilters();
  renderGrid();
  uiToast(`Equipe "${textoNomeEquipe(team.name)}" apagada.`);
}

function closeTeamMembersModal(){
  const overlay = document.getElementById('teamMembersOverlay');
  if(overlay) overlay.classList.remove('show');
  TEAM_ADD_TARGET = null;
  TEAM_ADD_SELECTED = new Set();
  const search = document.getElementById('teamMembersSearch');
  if(search) search.value = '';
}

function renderTeamMembersPicker(){
  const list = document.getElementById('teamMembersList');
  const count = document.getElementById('teamMembersCount');
  if(!list) return;
  const team = TEAMS.find(t => t.id === TEAM_ADD_TARGET);
  const q = (document.getElementById('teamMembersSearch')?.value || '').trim().toLowerCase();
  const avail = MEMBERS.filter(m => !(team?.members || []).some(tm => tm.member_id === m.id));
  const filtered = q ? avail.filter(m => (m.name || '').toLowerCase().includes(q)) : avail;
  list.innerHTML = '';
  if(!filtered.length){
    const empty = document.createElement('div');
    empty.className = 'muted';
    empty.style.fontSize = '12px';
    empty.textContent = avail.length ? 'Nenhuma pessoa encontrada.' : 'Todos já estão na equipe.';
    list.appendChild(empty);
  } else {
    filtered.forEach(m => {
      const label = document.createElement('label');
      label.className = 'member-pick-item';
      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.checked = TEAM_ADD_SELECTED.has(m.id);
      cb.onchange = () => {
        if(cb.checked) TEAM_ADD_SELECTED.add(m.id);
        else TEAM_ADD_SELECTED.delete(m.id);
        if(count) count.textContent = TEAM_ADD_SELECTED.size + ' selecionada(s)';
      };
      const span = document.createElement('span');
      span.textContent = m.name;
      label.append(cb, span);
      list.appendChild(label);
    });
  }
  if(count) count.textContent = TEAM_ADD_SELECTED.size + ' selecionada(s)';
}

function openTeamMembersModal(teamId){
  const team = TEAMS.find(t => t.id === teamId);
  if(!team) return;
  TEAM_ADD_TARGET = teamId;
  TEAM_ADD_SELECTED = new Set();
  const overlay = document.getElementById('teamMembersOverlay');
  const subtitle = document.getElementById('teamMembersSubtitle');
  if(subtitle) subtitle.textContent = 'Selecione as pessoas para adicionar à equipe "' + textoNomeEquipe(team.name) + '".';
  const search = document.getElementById('teamMembersSearch');
  if(search) search.value = '';
  renderTeamMembersPicker();
  if(overlay) overlay.classList.add('show');
  if(search) search.focus();
}

async function addMemberToTeam(teamId, memberId, opts = {}){
  const res = await api(`/api/workspace/${WORKSPACE.slug}/teams/${teamId}/members`, {
    method:'POST', headers:JSONHDR, body:JSON.stringify({member_id:memberId})
  });
  if(!res.ok || (res.data && res.data.erro)){
    if(!opts.silent) uiToast((res.data&&res.data.erro)||'Erro ao adicionar.', 'erro');
    return false;
  }
  upsertTeam(res.data);
  if(!opts.silent){
    renderTeams();
    renderFilters();
    renderGrid();
    updateMyTeamsButton();
  }
  return true;
}

async function removeMemberFromTeam(teamId, memberId, name){
  if(!await uiConfirm(`Remover ${name} da equipe?`, {title:'Remover integrante', okLabel:'Remover', danger:true})) return;
  const res = await api(`/api/workspace/${WORKSPACE.slug}/teams/${teamId}/members/${memberId}`, {method:'DELETE'});
  if(!res.ok || (res.data && res.data.erro)){ uiToast((res.data&&res.data.erro)||'Erro ao remover.', 'erro'); return; }
  const t = TEAMS.find(x => x.id === teamId);
  if(t && Array.isArray(t.members)){
    t.members = t.members.filter(m => m.member_id !== memberId);
    computeMyTeams();
    renderTeams();
    renderFilters();
    renderGrid();
    updateMyTeamsButton();
  } else {
    await refresh();
  }
}

async function setLeader(teamId, memberId, isLeader){
  const res = await api(`/api/workspace/${WORKSPACE.slug}/teams/${teamId}/leaders/${memberId}`, {
    method:'PATCH', headers:JSONHDR, body:JSON.stringify({is_leader:isLeader})
  });
  if(!res.ok || (res.data && res.data.erro)){ uiToast((res.data&&res.data.erro)||'Erro ao alterar líder.', 'erro'); return; }
  if(res.data && res.data.id){
    upsertTeam(res.data);
    renderTeams();
    renderFilters();
    renderGrid();
    updateMyTeamsButton();
  } else {
    await refresh();
  }
}

// ─── Eventos ────────────────────────────────────────────────────────────────

document.getElementById('schedGrid')?.addEventListener('pointerdown', onGridPointerDown);
document.getElementById('btnCreateTeam')?.addEventListener('click', createTeam);
document.getElementById('newTeamName')?.addEventListener('keydown', e => { if(e.key === 'Enter') createTeam(); });
document.getElementById('btnAddAdmin')?.addEventListener('click', () => {
  const pick = document.getElementById('adminPick');
  if(pick && pick.value) promoteAdmin(Number(pick.value));
});
document.getElementById('btnSaveEntry')?.addEventListener('click', saveEntry);
document.getElementById('btnDeleteEntry')?.addEventListener('click', deleteEntry);
document.getElementById('btnCancelEntry')?.addEventListener('click', closeModal);
overlay?.addEventListener('click', e => { if(e.target === overlay) closeModal(); });
document.addEventListener('keydown', e => { if(e.key === 'Escape') closeModal(); });

document.getElementById('btnAllTeams')?.addEventListener('click', () => {
  window.__filtersTouched = true;
  selectedTeams = new Set(TEAMS.map(t => t.id));
  renderFilters(); renderGrid();
});
document.getElementById('btnMyTeams')?.addEventListener('click', () => {
  window.__filtersTouched = true;
  if(MY_TEAMS.size === 0){
    uiToast('Você não faz parte de nenhuma equipe.', 'erro');
  } else {
    const ids = new Set();
    MY_TEAMS.forEach(id => {
      if(TEAMS.some(t => t.id === id)){
        ids.add(id);
      }
    });
    selectedTeams = ids;
    renderFilters();
    renderGrid();
  }
});
document.getElementById('btnNoTeams')?.addEventListener('click', () => {
  window.__filtersTouched = true;
  selectedTeams = new Set();
  renderFilters(); renderGrid();
});
document.getElementById('btnWeekend')?.addEventListener('click', (ev) => {
  showWeekend = !showWeekend;
  ev.currentTarget.classList.toggle('active', showWeekend);
  renderGrid();
});

if(document.getElementById('btnWeekend')){
  document.getElementById('btnWeekend').classList.toggle('active', showWeekend);
}

const btnErase = document.getElementById('btnErase');
if(btnErase){
  btnErase.hidden = !manageableTeams().length;
  btnErase.addEventListener('click', () => setEraseMode(!eraseMode));
}

function setEraseMode(on){
  eraseMode = !!on;
  document.body.classList.toggle('erasing', eraseMode);
  if(btnErase){
    btnErase.classList.toggle('active', eraseMode);
    btnErase.hidden = !manageableTeams().length;
  }
  renderGrid();
}

const teamMembersOverlay = document.getElementById('teamMembersOverlay');
const teamMembersSearch = document.getElementById('teamMembersSearch');
const teamMembersCancel = document.getElementById('teamMembersCancel');
const teamMembersConfirm = document.getElementById('teamMembersConfirm');
if(teamMembersSearch){
  teamMembersSearch.addEventListener('input', renderTeamMembersPicker);
}
if(teamMembersCancel){
  teamMembersCancel.addEventListener('click', closeTeamMembersModal);
}
if(teamMembersOverlay){
  teamMembersOverlay.addEventListener('click', (e) => {
    if(e.target === teamMembersOverlay) closeTeamMembersModal();
  });
}
if(teamMembersConfirm){
  teamMembersConfirm.addEventListener('click', async () => {
    const teamId = TEAM_ADD_TARGET;
    const ids = Array.from(TEAM_ADD_SELECTED);
    if(!teamId || !ids.length){ closeTeamMembersModal(); return; }
    teamMembersConfirm.disabled = true;
    let ok = 0;
    for(const memberId of ids){
      const added = await addMemberToTeam(teamId, memberId, {silent:true});
      if(added) ok += 1;
    }
    teamMembersConfirm.disabled = false;
    closeTeamMembersModal();
    renderTeams();
    renderFilters();
    renderGrid();
    updateMyTeamsButton();
    if(ok) uiToast(ok === 1 ? 'Integrante adicionado.' : ok + ' integrantes adicionados.');
  });
}

document.addEventListener('keydown', e => {
  if(e.key === 'Escape' && eraseMode) setEraseMode(false);
  if(e.key === 'Escape'){
    const ov = document.getElementById('teamMembersOverlay');
    if(ov && ov.classList.contains('show')) closeTeamMembersModal();
  }
});

renderAll();
