const PAGE_DATA = JSON.parse(document.getElementById('disponibilidade-data').textContent);

function showMessage(msg, isError){
  let box = document.getElementById('pageMsg');
  if(!box){
    box = document.createElement('div');
    box.id = 'pageMsg';
    const wrap = document.querySelector('.wrap');
    if(wrap){
      wrap.insertBefore(box, wrap.firstChild);
    }
  }
  if(box){
    if(isError){
      box.className = 'erro';
    } else {
      box.className = 'banner-warn';
    }
    box.textContent = msg;
    box.style.display = 'block';
    clearTimeout(showMessage._timer);
    showMessage._timer = setTimeout(()=>{ box.style.display = 'none'; }, 4500);
  }
}

function copiarLink(btn){
  const url = window.location.origin + '/workspace/' + PAGE_DATA.slug;
  if(navigator.clipboard && navigator.clipboard.writeText){
    navigator.clipboard.writeText(url).then(()=>{
      const oldHtml = btn.innerHTML;
      btn.innerHTML = 'Link copiado!';
      btn.style.borderColor = 'var(--green)';
      btn.style.color = 'var(--green)';
      setTimeout(()=>{
        btn.innerHTML = oldHtml;
        btn.style.borderColor = '';
        btn.style.color = '';
      }, 2500);
    }).catch(()=>{
      prompt('Copie o link do workspace:', url);
    });
  } else {
    prompt('Copie o link do workspace:', url);
  }
}

const ALL_DAYS = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"];
const DAY_NAMES_FULL = {
  "Seg": "Segunda-feira",
  "Ter": "Terça-feira",
  "Qua": "Quarta-feira",
  "Qui": "Quinta-feira",
  "Sex": "Sexta-feira",
  "Sáb": "Sábado",
  "Dom": "Domingo"
};

const SLOTS = PAGE_DATA.slots;

let MEMBERS = PAGE_DATA.members;
let USER = PAGE_DATA.user;
let WORKSPACE = PAGE_DATA.workspace;
const active = new Set(MEMBERS.map(m=>m.name));

// Detectar se há ocupações no Sábado (d=5) ou Domingo (d=6)
let showWeekend = MEMBERS.some(m => (m.busy || []).concat(m.extra_busy || []).some(b => b[0] === 5 || b[0] === 6));
let currentViewMode = 'summary'; // 'summary', 'free', 'busy'
let only100Mode = false;
let selectedSlotData = null;

// Estado de edição de horários extras
let myMember = null;
let editing = false;
let draftExtra = new Set();
let draftRemoved = new Set();

function getDays(){
  return showWeekend ? ALL_DAYS : ["Seg", "Ter", "Qua", "Qui", "Sex"];
}

function isClassBusy(m, d, s){
  return (m.busy || []).some(b => b[0]===d && b[1]===s);
}

function isExtraBusy(m, d, s){
  return (m.extra_busy || []).some(b => b[0]===d && b[1]===s);
}

function isRemovedClass(m, d, s){
  return (m.removed_busy || []).some(b => b[0]===d && b[1]===s);
}

function isBusy(m, d, s){
  return isClassBusy(m, d, s) || isExtraBusy(m, d, s);
}

function busyReason(m, d, s){
  return isClassBusy(m, d, s) ? 'aula' : 'outro compromisso';
}

function renderMembers(){
  const box = document.getElementById('members');
  if(!box) return;
  box.innerHTML = '';
  MEMBERS.forEach(m=>{
    const chip = document.createElement('div');
    chip.className = 'chip' + (active.has(m.name)?'':' off');
    const isMine = USER && m.user_id === USER.id;
    chip.innerHTML = `<span class="dot" style="background:${m.color}"></span>${esc(m.name)}${isMine ? ' (você)' : ''}`;
    chip.title = active.has(m.name) ? 'Clique para desativar este membro da grade' : 'Clique para ativar este membro na grade';
    chip.onclick = ()=>{
      active.has(m.name) ? active.delete(m.name) : active.add(m.name);
      renderMembers();
      renderGrid();
      if(selectedSlotData) refreshSlotBanner();
    };
    box.appendChild(chip);
  });
}

function colorForRatio(r){
  const stops = [
    [0.0,[58,22,32]],[0.2,[92,30,46]],[0.4,[122,42,60]],
    [0.6,[141,107,26]],[0.8,[63,122,74]],[1.0,[66,190,101]],
  ];
  for(let i=0;i<stops.length-1;i++){
    const [r0,c0]=stops[i], [r1,c1]=stops[i+1];
    if(r>=r0 && r<=r1){
      const t=(r-r0)/(r1-r0||1);
      const c=c0.map((v,idx)=>Math.round(v+(c1[idx]-v)*t));
      return `rgb(${c[0]},${c[1]},${c[2]})`;
    }
  }
  return `rgb(66,190,101)`;
}

function setViewMode(mode){
  currentViewMode = mode;
  document.querySelectorAll('.btn-view').forEach(b => b.classList.remove('active'));
  if(mode==='summary') document.getElementById('btnViewSummary')?.classList.add('active');
  if(mode==='free') document.getElementById('btnViewFree')?.classList.add('active');
  if(mode==='busy') document.getElementById('btnViewBusy')?.classList.add('active');
  renderGrid();
}

function toggleOnly100(){
  only100Mode = !only100Mode;
  document.getElementById('btnOnly100')?.classList.toggle('active', only100Mode);
  renderGrid();
}

function toggleWeekend(){
  showWeekend = !showWeekend;
  document.getElementById('btnToggleWeekend')?.classList.toggle('active', showWeekend);
  renderGrid();
}

const tooltip = document.getElementById('gridTooltip');

function showTooltip(e, dayLabel, timeLabel, free, busy, total, d, s){
  if(!tooltip) return;
  const ratio = total > 0 ? Math.round((free.length / total) * 100) : 0;
  
  let freeTags = free.length ? free.map(m=>`<span class="tt-item free"><span class="avatar-dot" style="background:${m.color}"></span>${esc(m.name)}</span>`).join('') : '<span style="color:var(--dim);font-size:11px;">Nenhum</span>';
  let busyTags = busy.length ? busy.map(m=>`<span class="tt-item busy"><span class="avatar-dot busy ${isExtraBusy(m,d,s) ? 'extra' : ''}" style="background:${m.color}"></span>${esc(m.name)} <span style="color:var(--dim);font-size:10px;">(${busyReason(m,d,s)})</span></span>`).join('') : '<span style="color:var(--dim);font-size:11px;">Ninguém ocupado</span>';

  tooltip.innerHTML = `
    <div class="tt-head">${DAY_NAMES_FULL[dayLabel] || dayLabel} · ${timeLabel}</div>
    <div class="tt-stats">Disponibilidade: <b>${free.length} de ${total} livres (${ratio}%)</b></div>
    <div class="tt-bar"><div class="tt-bar-fill" style="width:${ratio}%"></div></div>
    <div class="tt-section">
      <div class="tt-title free">Livres (${free.length})</div>
      <div class="tt-tags">${freeTags}</div>
    </div>
    <div class="tt-section">
      <div class="tt-title busy">Ocupados (${busy.length})</div>
      <div class="tt-tags">${busyTags}</div>
    </div>
  `;

  tooltip.style.display = 'block';
  positionTooltip(e);
}

function positionTooltip(e){
  if(!tooltip || tooltip.style.display === 'none') return;
  const x = e.clientX + 16;
  const y = e.clientY + 16;
  const rect = tooltip.getBoundingClientRect();
  const maxX = window.innerWidth - rect.width - 20;
  const maxY = window.innerHeight - rect.height - 20;
  tooltip.style.left = Math.min(x, maxX) + 'px';
  tooltip.style.top = Math.min(y, maxY) + 'px';
}

function hideTooltip(){
  if(tooltip) tooltip.style.display = 'none';
}

function renderGrid(){
  const table = document.getElementById('grid');
  if(!table) return;
  table.innerHTML = '';

  const days = getDays();
  const thead = document.createElement('tr');
  thead.innerHTML = '<th class="time-col">Horário</th>' + days.map(d=>{
    const isWk = d==='Sáb' || d==='Dom';
    return `<th class="${isWk ? 'weekend' : ''}">${d}</th>`;
  }).join('');
  table.appendChild(thead);

  const pool = MEMBERS.filter(m=>active.has(m.name));
  const total = pool.length || 1;

  SLOTS.forEach((slotLabel, s)=>{
    const row = document.createElement('tr');
    const timeTd = document.createElement('td');
    timeTd.className = 'time-col';
    timeTd.textContent = slotLabel;
    row.appendChild(timeTd);

    days.forEach(dayLabel=>{
      const d = ALL_DAYS.indexOf(dayLabel);
      const free = pool.filter(m=>!isBusy(m,d,s));
      const busy = pool.filter(m=>isBusy(m,d,s));
      const freeCount = free.length;
      const busyCount = busy.length;
      const ratio = pool.length ? (freeCount / pool.length) : 0;

      const td = document.createElement('td');
      td.className = 'cell';
      if (d >= 5) td.classList.add('weekend-cell');
      td.style.background = pool.length ? colorForRatio(ratio) : '#202024';

      if (only100Mode && (freeCount < pool.length || pool.length === 0)) {
        td.classList.add('dimmed');
      }

      // Renderizar conteúdo de acordo com o modo
      if (!pool.length) {
        td.innerHTML = `<div class="cell-status"><span style="color:var(--dim)">—</span></div>`;
      } else if (currentViewMode === 'summary') {
        let contentHtml = '';
        if (freeCount === pool.length) {
          contentHtml = `
            <div class="cell-status">
              <span class="badge-full-free">100% LIVRE</span>
              <div class="avatar-row">${free.map(m=>`<span class="avatar-dot" style="background:${m.color}" title="${esc(m.name)} (livre)"></span>`).join('')}</div>
            </div>`;
        } else if (freeCount === 0) {
          contentHtml = `
            <div class="cell-status">
              <span class="badge-full-busy">0 LIVRES</span>
              <div class="avatar-row">${busy.map(m=>`<span class="avatar-dot busy ${isExtraBusy(m,d,s) ? 'extra' : ''}" style="background:${m.color}" title="${esc(m.name)} (${busyReason(m,d,s)})"></span>`).join('')}</div>
            </div>`;
        } else {
          contentHtml = `
            <div class="cell-status">
              <div class="badge-mixed">
                <span class="badge-free-text">${freeCount}</span>
                <span class="badge-busy-text">${busyCount}</span>
              </div>
              <div class="avatar-row">
                ${free.map(m=>`<span class="avatar-dot" style="background:${m.color}" title="${esc(m.name)} (livre)"></span>`).join('')}
              </div>
            </div>`;
        }
        td.innerHTML = contentHtml;
      } else if (currentViewMode === 'free') {
        if (freeCount === 0) {
          td.innerHTML = `<div class="cell-status"><span class="badge-full-busy">Ninguém livre</span></div>`;
        } else {
          let html = `<div class="name-list-cell">`;
          free.slice(0, 3).forEach(m => {
            html += `<span class="name-tag" style="border-left:2px solid ${m.color}"><span class="avatar-dot" style="background:${m.color}"></span>${esc(m.name.split(' ')[0])}</span>`;
          });
          if (free.length > 3) html += `<span style="font-size:8.5px;color:var(--dim);text-align:center;">+${free.length-3} outros</span>`;
          html += `</div>`;
          td.innerHTML = html;
        }
      } else if (currentViewMode === 'busy') {
        if (busyCount === 0) {
          td.innerHTML = `<div class="cell-status"><span class="badge-full-free">Ninguém ocupado</span></div>`;
        } else {
          let html = `<div class="name-list-cell">`;
          busy.slice(0, 3).forEach(m => {
            const extra = isExtraBusy(m, d, s);
            html += `<span class="name-tag" style="border-left:2px solid ${extra ? '#ff9f43' : '#ff6b6b'}"><span class="avatar-dot busy ${extra ? 'extra' : ''}" style="background:${m.color}"></span>${esc(m.name.split(' ')[0])} <span style="color:var(--dim);font-size:8px;">(${busyReason(m,d,s)})</span></span>`;
          });
          if (busy.length > 3) html += `<span style="font-size:8.5px;color:var(--dim);text-align:center;">+${busy.length-3} outros</span>`;
          html += `</div>`;
          td.innerHTML = html;
        }
      }

      // Marcações do modo de edição de horários extras
      if (editing) {
        td.classList.add('editing');
        const key = d + ',' + s;
        if (draftRemoved.has(key)) {
          td.classList.add('removed-editing');
          td.innerHTML += '<div class="removed-marker">×</div>';
        }
        if (draftExtra.has(key)) td.innerHTML += '<div class="extra-marker"></div>';
      }

      // Hover Tooltip
      td.onmouseenter = (e)=>showTooltip(e, dayLabel, slotLabel, free, busy, pool.length, d, s);
      td.onmousemove = (e)=>positionTooltip(e);
      td.onmouseleave = ()=>hideTooltip();

      // Clique para ação rápida / edição de horários extras
      td.onclick = ()=>{
        if (editing && myMember) {
          const key = d + ',' + s;
          if (draftRemoved.has(key)) {
            // aula apagada: clicar de novo restaura
            draftRemoved.delete(key);
          } else if (isClassBusy(myMember, d, s)) {
            // aula do PDF/SIGAA: clicar apaga o bloco
            draftRemoved.add(key);
          } else {
            // célula livre: alterna compromisso extra
            draftExtra.has(key) ? draftExtra.delete(key) : draftExtra.add(key);
          }
          renderGrid();
          return;
        }
        document.querySelectorAll('.cell.selected').forEach(c=>c.classList.remove('selected'));
        td.classList.add('selected');
        selectedSlotData = { dayLabel, slotLabel, d, s, free, busy, total: pool.length };
        refreshSlotBanner();
        showDetail(d, s, slotLabel);
      };

      row.appendChild(td);
    });
    table.appendChild(row);
  });
}

function refreshSlotBanner(){
  const banner = document.getElementById('quickActionBanner');
  if(!banner || !selectedSlotData) return;
  const { dayLabel, slotLabel, d, s } = selectedSlotData;
  const pool = MEMBERS.filter(m=>active.has(m.name));
  const free = pool.filter(m=>!isBusy(m,d,s));
  const busy = pool.filter(m=>isBusy(m,d,s));
  
  selectedSlotData.free = free;
  selectedSlotData.busy = busy;
  selectedSlotData.total = pool.length;

  document.getElementById('bannerSlotTitle').textContent = `${DAY_NAMES_FULL[dayLabel] || dayLabel} às ${slotLabel}`;
  document.getElementById('bannerSlotStats').innerHTML = `
    <span><b>${free.length} livres:</b> ${free.map(m=>esc(m.name)).join(', ') || 'Ninguém'}</span>
    <span><b>${busy.length} ocupados:</b> ${busy.map(m=>`${esc(m.name)} (${busyReason(m, d, s)})`).join(', ') || 'Ninguém'}</span>
  `;
  banner.classList.add('show');
}

function closeBanner(){
  const banner = document.getElementById('quickActionBanner');
  if(banner) banner.classList.remove('show');
  document.querySelectorAll('.cell.selected').forEach(c=>c.classList.remove('selected'));
  selectedSlotData = null;
}

function copySlotMeetingInfo(btn){
  if(!selectedSlotData) return;
  const { dayLabel, slotLabel, d, s, free, busy } = selectedSlotData;
  const text = `Reunião da Equipe — ${DAY_NAMES_FULL[dayLabel] || dayLabel} (${slotLabel})
Disponíveis (${free.length}): ${free.map(m=>m.name).join(', ') || 'Ninguém'}
Ocupados (${busy.length}): ${busy.map(m=>`${esc(m.name)} (${busyReason(m, d, s)})`).join(', ') || 'Ninguém'}
Link da grade: ${window.location.origin}/workspace/${PAGE_DATA.slug}`;

  if(navigator.clipboard && navigator.clipboard.writeText){
    navigator.clipboard.writeText(text).then(()=>{
      const oldHtml = btn.innerHTML;
      btn.innerHTML = 'Detalhes copiados!';
      setTimeout(()=>btn.innerHTML = oldHtml, 2500);
    }).catch(()=>prompt('Copie a mensagem:', text));
  } else {
    prompt('Copie a mensagem:', text);
  }
}

function showDetail(d,s,label){
  const pool = MEMBERS.filter(m=>active.has(m.name));
  const free = pool.filter(m=>!isBusy(m,d,s));
  const busy = pool.filter(m=>isBusy(m,d,s));

  document.getElementById('detailHead').textContent = `${DAY_NAMES_FULL[ALL_DAYS[d]] || ALL_DAYS[d]} · ${label}`;
  document.getElementById('freeList').innerHTML = free.map(m=>
    `<li><span class="dot" style="background:${m.color}"></span>${esc(m.name)}</li>`).join('') || '<li style="color:var(--dim)">ninguém livre</li>';
  document.getElementById('busyList').innerHTML = busy.map(m=>
    `<li><span class="dot" style="background:${m.color}"></span>${esc(m.name)} <span style="color:var(--dim);font-size:11px;">(${busyReason(m,d,s)})</span></li>`).join('') || '<li style="color:var(--dim)">ninguém ocupado</li>';
  document.getElementById('detail').classList.add('show');
}

// ─── Edição de Horários Extras ──────────────────────────────────────────────

function showEditBar(){
  const bar = document.getElementById('editBar');
  if(bar) bar.style.display = 'block';
}

function hideEditBar(){
  const bar = document.getElementById('editBar');
  if(bar) bar.style.display = 'none';
}

function startEdit(){
  if(!myMember) return;
  editing = true;
  const who = document.getElementById('editBarWho');
  if(who) who.textContent = myMember.name + ' (você)';
  draftExtra = new Set((myMember.extra_busy || []).map(b => b[0] + ',' + b[1]));
  draftRemoved = new Set((myMember.removed_busy || []).map(b => b[0] + ',' + b[1]));
  const btnSave = document.getElementById('btnSaveExtra');
  if(btnSave) btnSave.disabled = false;
  showEditBar();
  renderGrid();
}

function endEdit(){
  editing = false;
  draftExtra = new Set();
  draftRemoved = new Set();
  const btnSave = document.getElementById('btnSaveExtra');
  if(btnSave) btnSave.disabled = false;
  hideEditBar();
  renderGrid();
}

function saveExtraBusy(){
  if(!myMember) return;
  const arr = [...draftExtra].map(key => key.split(',').map(Number));
  const removed = [...draftRemoved].map(key => key.split(',').map(Number));
  const btnEl = document.getElementById('btnSaveExtra');
  if(btnEl) btnEl.disabled = true;
  fetch(`/api/workspace/${encodeURIComponent(PAGE_DATA.slug)}/members/${myMember.id}/busy`, {
    method:'PATCH',
    headers:{'Content-Type':'application/json'},
    body: JSON.stringify({ extra_busy: arr, removed_busy: removed })
  })
  .then(r => r.json())
  .then(data => {
    if(data.erro){
      showMessage(data.erro, true);
      if(btnEl) btnEl.disabled = false;
      return;
    }
    const idx = MEMBERS.findIndex(m => m.id === myMember.id);
    if(idx >= 0){
      MEMBERS[idx].extra_busy = data.extra_busy || [];
      MEMBERS[idx].busy = data.busy || [];
      MEMBERS[idx].removed_busy = data.removed_busy || [];
      if(typeof data.total === 'number') MEMBERS[idx].total = data.total;
      myMember = MEMBERS[idx];
    }
    showWeekend = MEMBERS.some(m => (m.busy || []).concat(m.extra_busy || []).some(b => b[0] === 5 || b[0] === 6));
    const btnToggleWeekend = document.getElementById('btnToggleWeekend');
    if(btnToggleWeekend) btnToggleWeekend.classList.toggle('active', showWeekend);
    endEdit();
    renderMembers();
  })
  .catch(() => {
    showMessage('Erro ao salvar. Tente novamente.', true);
    if(btnEl) btnEl.disabled = false;
  });
}

document.getElementById('selectAll')?.addEventListener('click', ()=>{
  MEMBERS.forEach(m=>active.add(m.name));
  renderMembers();
  renderGrid();
  if(selectedSlotData) refreshSlotBanner();
});

document.getElementById('selectNone')?.addEventListener('click', ()=>{
  active.clear();
  renderMembers();
  renderGrid();
  if(selectedSlotData) refreshSlotBanner();
});

// Inicialização
if(document.getElementById('btnToggleWeekend')){
  document.getElementById('btnToggleWeekend').classList.toggle('active', showWeekend);
}

if(USER && MEMBERS.length){
  myMember = MEMBERS.find(m => m.user_id === USER.id) || null;
}
const btnEditExtra = document.getElementById('btnEditExtra');
const btnSaveExtra = document.getElementById('btnSaveExtra');
const btnCancelEdit = document.getElementById('btnCancelEdit');
if(btnEditExtra){
  btnEditExtra.style.display = myMember ? 'inline-flex' : 'none';
  btnEditExtra.title = myMember ? 'Marque horários em que você está ocupado por outro motivo ou apague aulas que mudaram de horário' : '';
  btnEditExtra.addEventListener('click', startEdit);
}
if(btnSaveExtra) btnSaveExtra.addEventListener('click', saveExtraBusy);
if(btnCancelEdit) btnCancelEdit.addEventListener('click', endEdit);

function showDeleteWorkspacePanel(){
  const panel = document.getElementById('deleteWorkspacePanel');
  if(panel) panel.hidden = false;
}

function deleteWorkspace(){
  const btn = document.getElementById('btnDeleteWorkspace');
  const nome = WORKSPACE && WORKSPACE.name ? WORKSPACE.name : 'este workspace';
  confirmarAcao(
    `Apagar o workspace "${nome}" e todos os integrantes? Essa ação não pode ser desfeita.`,
    function(){
      if(btn) btn.disabled = true;
      fetch(`/api/workspace/${encodeURIComponent(PAGE_DATA.slug)}`, {method:'DELETE'})
        .then(r => r.json().then(data => ({ok: r.ok, data})))
        .then(({ok, data}) => {
          if(!ok || data.erro){
            showMessage(data.erro || 'Não foi possível apagar o workspace.', true);
            if(btn) btn.disabled = false;
          } else {
            window.location.href = '/';
          }
        })
        .catch(() => {
          showMessage('Erro ao apagar o workspace. Tente novamente.', true);
          if(btn) btn.disabled = false;
        });
    }
  );
}

const btnDeleteWorkspace = document.getElementById('btnDeleteWorkspace');
if(btnDeleteWorkspace){
  btnDeleteWorkspace.addEventListener('click', deleteWorkspace);
}

function atualizarPainelPrivacidade(protegido){
  WORKSPACE.has_password = protegido;
  const status = document.getElementById('privacyStatus');
  if(status){
    if(protegido){
      status.textContent = 'Este workspace está protegido por senha. Só entra quem souber a senha.';
    } else {
      status.textContent = 'Este workspace está aberto: qualquer pessoa com o link entra.';
    }
  }
  const btnRemove = document.getElementById('btnRemovePrivacy');
  if(btnRemove){
    btnRemove.hidden = !protegido;
  }
}

function salvarPrivacidade(){
  const senhaEl = document.getElementById('privacyPassword');
  const confirmEl = document.getElementById('privacyPasswordConfirm');
  const btn = document.getElementById('btnSavePrivacy');
  const senha = senhaEl ? senhaEl.value : '';
  const confirmacao = confirmEl ? confirmEl.value : '';
  let erro = null;
  if(senha.length < 8){
    erro = 'A senha deve ter ao menos 8 caracteres.';
  } else if(senha !== confirmacao){
    erro = 'As senhas não coincidem.';
  }
  if(erro){
    showMessage(erro, true);
  } else {
    if(btn) btn.disabled = true;
    fetch(`/api/workspace/${encodeURIComponent(PAGE_DATA.slug)}/settings`, {
      method:'PATCH',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({ password: senha })
    })
    .then(r => r.json().then(data => ({ok: r.ok, data})))
    .then(({ok, data}) => {
      if(!ok || data.erro){
        showMessage(data.erro || 'Não foi possível salvar a senha.', true);
      } else {
        if(senhaEl) senhaEl.value = '';
        if(confirmEl) confirmEl.value = '';
        atualizarPainelPrivacidade(true);
        showMessage('Senha do workspace atualizada.', false);
      }
      if(btn) btn.disabled = false;
    })
    .catch(() => {
      showMessage('Erro ao salvar a senha. Tente novamente.', true);
      if(btn) btn.disabled = false;
    });
  }
}

function removerPrivacidade(){
  const btn = document.getElementById('btnRemovePrivacy');
  confirmarAcao(
    'Remover a senha do workspace? Qualquer pessoa com o link poderá entrar.',
    function(){
      if(btn) btn.disabled = true;
      fetch(`/api/workspace/${encodeURIComponent(PAGE_DATA.slug)}/settings`, {
        method:'PATCH',
        headers:{'Content-Type':'application/json'},
        body: JSON.stringify({ remove_password: true })
      })
      .then(r => r.json().then(data => ({ok: r.ok, data})))
      .then(({ok, data}) => {
        if(!ok || data.erro){
          showMessage(data.erro || 'Não foi possível remover a senha.', true);
        } else {
          atualizarPainelPrivacidade(false);
          showMessage('Senha removida. O workspace voltou a ser aberto.', false);
        }
        if(btn) btn.disabled = false;
      })
      .catch(() => {
        showMessage('Erro ao remover a senha. Tente novamente.', true);
        if(btn) btn.disabled = false;
      });
    }
  );
}

const btnSavePrivacy = document.getElementById('btnSavePrivacy');
if(btnSavePrivacy){
  btnSavePrivacy.addEventListener('click', salvarPrivacidade);
}

const btnRemovePrivacy = document.getElementById('btnRemovePrivacy');
if(btnRemovePrivacy){
  btnRemovePrivacy.addEventListener('click', removerPrivacidade);
}

const btnClaim = document.getElementById('btnClaimOwner');
if(btnClaim){
  btnClaim.addEventListener('click', ()=>{
    btnClaim.disabled = true;
    fetch(`/api/workspace/${encodeURIComponent(PAGE_DATA.slug)}/claim`, {method:'POST'})
      .then(r => r.json())
      .then(data => {
        if(data.erro){
          showMessage(data.erro, true);
          btnClaim.disabled = false;
        } else {
          WORKSPACE = data;
          document.getElementById('claimPanel')?.remove();
          showDeleteWorkspacePanel();
        }
      })
      .catch(() => {
        showMessage('Erro ao vincular. Tente novamente.', true);
        btnClaim.disabled = false;
      });
  });
}

renderMembers();
renderGrid();

document.addEventListener('DOMContentLoaded', function(){
  const b1 = document.getElementById('btnViewSummary');
  if (b1) { b1.addEventListener('click', function(){ setViewMode('summary'); }); }
  const b2 = document.getElementById('btnViewFree');
  if (b2) { b2.addEventListener('click', function(){ setViewMode('free'); }); }
  const b3 = document.getElementById('btnViewBusy');
  if (b3) { b3.addEventListener('click', function(){ setViewMode('busy'); }); }
  const b4 = document.getElementById('btnOnly100');
  if (b4) { b4.addEventListener('click', toggleOnly100); }
  const b5 = document.getElementById('btnToggleWeekend');
  if (b5) { b5.addEventListener('click', toggleWeekend); }
  document.querySelectorAll('[data-action="copy-link"]').forEach(function(btn){
    btn.addEventListener('click', function(){ copiarLink(btn); });
  });
  document.querySelectorAll('[data-action="copy-slot"]').forEach(function(btn){
    btn.addEventListener('click', function(){ copySlotMeetingInfo(btn); });
  });
  const cb = document.getElementById('btnCloseBanner');
  if (cb) { cb.addEventListener('click', closeBanner); }
});
