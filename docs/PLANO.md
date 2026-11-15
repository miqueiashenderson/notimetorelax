# NoTimeToRelax — Plano de Fluxo do Frontend, Segurança e Testes

Este documento consolida o que foi discutido: o redesenho do fluxo (landing → login → início → módulos), o estado dos achados de segurança, as correções imediatas, o plano de testes e os casos de borda de cada parte.

> **Revisão de 2026-11-11.** O documento foi conferido contra o código atual. Foram corrigidos status desatualizados (seção 2), acrescentados dois bloqueadores descobertos nesta revisão (seção 4.0), novos itens de segurança/dados (4.6 e 4.7), testes novos (seção 7) e ajustes na ordem de execução (seção 11). A suíte executada tinha **283 testes passando**.
>
> **Execução de 2026-11-11 (frontend e navegação).** Migração de `dashboard.html`, `escala.html`, `projetos.html` e `upload.html` para `base.html` concluída; `home.html` redesenhado; navegação desktop/mobile validada via Chromium/CDP em 1440x900 e 390x844; `script-src 'self'` ativo sem erros de CSP. A suíte fechou com **312 testes passando**. Itens que dependem de ação externa (rotação de credenciais, clone limpo real, PostgreSQL, aprovação visual em dispositivos físicos) continuam abertos e estão marcados abaixo.

Legenda de status: ✅ corrigido no código · ⚠️ parcial · ❌ aberto · ❓ não verificado (depende de comportamento ainda não testado)

---

## 1. Contexto e escopo

O NoTimeToRelax gera uma grade de disponibilidade a partir de comprovantes SIGAA (UFCG) e inclui um módulo de escala e um módulo de projetos com backlog, sprints, quadro Kanban e métricas. O uso principal é a equipe ParahyAsas AeroDesign.

O objetivo deste plano é:

1. Substituir o fluxo atual (login → tabela de disponibilidade) por uma página de início com navegação entre módulos.
2. Unificar o layout, o CSS e as funções utilitárias que hoje estão duplicados.
3. Fechar os achados de segurança que ainda estão abertos.
4. Definir testes e casos de borda para cada parte, de modo que a mudança possa ser validada antes de subir.

Fora de escopo nesta fase: notificações push, integração com Google Calendar via API, app nativo.

---

## 2. Estado dos achados de segurança

Base: `SECURITY_REPORT_2026-09-05.md`, comparado com o código enviado.

| ID | Achado | Status | Observação |
|---|---|---|---|
| A1 | IDOR no DELETE de membro | ✅ | `remove_member` filtra por `workspace_id`. Falta o teste de regressão (T-SEC-01). |
| A1b | Remoção de membro sem exigir admin | ❌ | `api_remove_member` (`main.py:1014-1025`) valida workspace e autenticação, mas não `_is_admin`. Qualquer membro apaga qualquer outro. Ver 4.6. |
| A2 | HMAC de sessão truncado | ✅ | `hexdigest()` completo. |
| A3 | `SESSION_SECRET` sem fallback seguro | ✅ | Falha na inicialização fora de `DEBUG`. Testar (T-SEC-05). |
| A4 | Cookies sem `Secure` | ✅ | `secure=not DEBUG` em todos os `set_cookie`. |
| A5 | Comparação de senha não constante | ✅ | `hmac.compare_digest`. |
| A6 | Sem rate limit em senha | ⚠️ | Limite de 10 req/60s por slug no `/auth`. Sem bloqueio progressivo. O contador é em memória: no Vercel, cada instância tem o seu. |
| A7 | Vazamento de exceção | ✅ | Mensagens genéricas e `logger.exception`. Confirmar que não há outros `str(e)` (T-SEC-08). |
| A8 | Headers de segurança ausentes | ✅ | `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, CSP, HSTS fora de DEBUG. |
| A9 | CSRF | ⚠️ | Existe `_is_same_origin` e `samesite=lax`. Testar mutações com `Origin` de outro domínio (T-SEC-10). |
| A10 | Enumeração de workspaces | ⚠️ | Rate limit de 60/min por IP, mas `/exists` ainda expõe `has_password`. |
| A11 | DoS via PDF (páginas, timeout) | ❌ | Não há limite de páginas nem timeout no `extractor.py`. O limite de 10 MB existe no upload, mas o parsing (`main.py:856-860`) roda de forma síncrona no event loop, segurando a função por até `maxDuration: 15`. Ver 4.0.3 e T-PDF-12. |
| A12 | Sem CI de auditoria | ❌ | Não há `.github/`. Acrescentar também T-DEP-01 (clone limpo) ao pipeline. |
| A13 | `redirect_uri` derivado do `Host` | ⚠️ | `_google_redirect_uri` (`main.py:199-204`) usa `GOOGLE_REDIRECT_URI` quando definido; sem ele, deriva de `request.base_url`. Exigir allowlist do host em produção. |
| A14 | LGPD: dados expostos em workspace sem senha | ❌ | Decisão de produto pendente. Comunicar na UI. |
| B15 | HTML injection em nomes | ❌ | Escape consistente em `projetos.js` e `escala.js`. **Ainda aberto em `dashboard.html:980`** (a linha 978 do relatório anterior mudou de conteúdo; ver 4.1). Validação server-side de tamanho e charset do nome não foi encontrada. |
| B16 | Validação de `busy` | ✅ | `isinstance` e checagem de itens no POST de membro. |
| B17 | CSV injection | ✅ | `_csv_safe` nos dois exports. |
| B18 | Dependências com CVE | ✅ | `pypdf==6.17.0` e `python-multipart==0.0.32`. Adicionar `pip-audit` (A12). |
| B19 | Segredos em arquivos locais | ❌ | Ver 4.2 — credenciais de produção apareceram em arquivos enviados ao chat. `.env.supabase` continua **não ignorado** e aparece como arquivo novo no Git. |
| NOVO-1 | Fallback de admin em projetos | ❌ | Confirmado. `_projetos_admin_ok` (`main.py:1602-1604`) libera tudo quando `GOOGLE_CLIENT_ID` está vazio e não há usuário. Em produção mal configurada, qualquer pessoa com o slug administra os projetos. O mesmo vale para `_require_google` global (`main.py:175-178`). |
| NOVO-2 | `.gitignore` não cobre `.env.supabase` | ❌ | Confirmado e agravado: o `.gitignore` só lista `.env`; `.env.supabase` está no `git status` como arquivo novo. Ver 4.3. |
| NOVO-3 | CSP com `unsafe-inline` | ⚠️ | Confirmado. `script-src` e `style-src` permitem inline; ainda há `<script>` inline em cinco templates e `onclick=` no dashboard. Remover depois de mover o JS inline (seção 5). |

---

## 3. Novo fluxo de navegação

### 3.1 Mapa de telas

```
/                         Landing (criar ou acessar workspace)
  └─ /workspace/{slug}    Entrada do workspace
       ├─ sem autenticação → /workspace/{slug}/login (senha)
       └─ autenticado → /workspace/{slug}/home

/workspace/{slug}/home    Início (NOVO)
  ├─ /workspace/{slug}          Disponibilidade (antigo dashboard)
  ├─ /workspace/{slug}/escala   Escala de trabalho
  ├─ /workspace/{slug}/projetos Projetos (Backlog, Sprints, Quadro, Métricas)
  └─ /workspace/{slug}/upload   Meu comprovante (onboarding)
```

> **Estado em 2026-11-11:** a rota `/home` e o `home.html` **não existem** ainda. O fluxo descrito nesta seção é proposta, não implementação.

### 3.2 Regras de redirecionamento

| Situação | Destino |
|---|---|
| Login por senha concluído | `/workspace/{slug}/home` (era `/workspace/{slug}`) |
| Login Google concluído com `next` | Respeitar `next`; sem `next`, ir para `/workspace/{slug}/home` |
| Acesso a `/workspace/{slug}` autenticado | Mantém disponibilidade (compatibilidade) |
| Acesso sem autenticação | Login (senha ou Google), com `next` preservado |
| Workspace inexistente | Landing com mensagem de erro |
| Link "Voltar" em `upload.html` e `escala.html` | `/workspace/{slug}/home` |

### 3.3 Regra de onboarding

- Se o usuário Google logado não tem registro de membro no workspace, a página Início mostra um aviso com link para `/upload`.
- Depois que o comprovante é salvo, o aviso some.
- O aviso é informativo: não bloqueia os módulos.

### 3.4 Página Início (`home.html`)

Elementos, em ordem:

1. Saudação com o primeiro nome do usuário (ou nenhuma saudação se não houver usuário).
2. Contagem de membros.
3. Aviso de onboarding (condicional).
4. Cards dos módulos: Disponibilidade, Escala, Projetos, Meu comprovante.
5. Seção "Minha semana" (fase 2): aulas, turnos e prazos dos próximos 7 dias.
6. Seção "Sprint atual" (fase 2): nome, dias restantes e progresso, a partir de `get_project_metrics`.

---

## 4. Correções imediatas (antes do redesenho)

### 4.0 Bloqueadores descobertos na revisão de 2026-11-11

#### 4.0.1 Página `/projetos` inoperante (P0, frontend)

`static/projetos.js` referencia IDs que não existem em `templates/projetos.html`. Como `init()` (`static/projetos.js:1152-1163`) chama `renderProjectHeader()` **antes** de `bindEvents()`, o primeiro `null.textContent` interrompe a inicialização inteira: Kanban, modais, drag-and-drop e carregamento do projeto nunca são ligados.

| Constante no JS | ID real no HTML | Linhas |
|---|---|---|
| `currentProjectTitle` | `currentContextTitle` | `projetos.js:230, 237, 484` vs `projetos.html:304` |
| `btnEditCurrentProject` | `btnEditContext` | `projetos.js:1052` vs `projetos.html:305` |
| `spaceIcon` | não existe | `projetos.js:247, 261, 274`; o modal só tem `spaceName`, `spaceDescription`, `spaceColor` (`projetos.html:426-432`) |

Ação:

- [x] Renomear os dois primeiros IDs no JS (ou no HTML) e remover/realocar `spaceIcon`.
- [ ] Adicionar teste de fumaça de navegador (T-FE-00) que abra a rota, espere `#board` e falhe em erro de console. *(Validação manual via Chromium/CDP em 2026-11-11 sem erros de console; automação de navegador pendente — Playwright não instalado.)*
- [x] Criar checagem estática de IDs: comparar `$('...')` de `projetos.js` com os `id="..."` do template, ignorando a lista explícita de IDs criados dinamicamente (`tTitle`, `tDescription`, `newCheck`, etc.). (`tests/test_static_ids.py`)

#### 4.0.2 Módulo de projetos fora do Git (P0, deploy)

`git ls-files` mostra que **não estão versionados**:

- `models_projects.py`, `projects_db.py`, `db_base.py`, `markdown_util.py`
- `static/` inteiro (`escala.js`, `projetos.js`)
- `templates/projetos.html`
- `tests/test_projects_api.py`
- `PLANO.md`, `SECURITY_REPORT_2026-09-05.md`, `.env.supabase`

Como `main.py:32` faz `import projects_db` no topo, um clone limpo **não inicia**. Mesmo que o deploy atual seja feito da working tree, qualquer build a partir do Git reproduz a falha. Além disso, `escala.html` referencia `/static/escala.js`, que retornaria 404 (o mount é condicional em `main.py:523`).

Ação:

- [ ] `git add` de todos os arquivos do módulo, de `static/`, de `templates/projetos.html` e dos testes. *(Nenhum commit/staging feito por decisão do usuário.)*
- [x] Decidir o destino de `PLANO.md` e `SECURITY_REPORT_2026-09-05.md` (mover para `docs/` ou não versionar). *(Movidos para `docs/`.)*
- [x] Confirmar que `.env` e `.env.supabase` estão ignorados **antes** de `git add -A`. *(`.gitignore` cobre `.env` e `.env.*`, exceto `.env.example`.)*
- [ ] Validar com clone limpo em `/tmp`: `pip install -r requirements.txt`, `pytest -q`, subir o servidor e abrir as telas.
- [x] Incluir T-DEP-01 no CI. *(`.github/workflows/ci.yml` verifica os arquivos do módulo.)*

#### 4.0.3 Parsing de PDF no event loop (P1)

`main.py:856-860` faz `await file.read()` e chama `extrair_de_pdf_bytes(content)` diretamente na rota `async`. O parsing é CPU-bound e bloqueia o event loop; com `maxDuration: 15`, um PDF grande ou malicioso derruba a concorrência da função.

Ação:

- [x] Executar a extração via `run_in_threadpool`/`asyncio.to_thread`. *(`asyncio.to_thread` com timeout em `main.py`.)*
- [x] Limitar páginas e tempo dentro de `extractor.py` (fecha A11). *(`MAX_PDF_PAGES=30`, `MAX_TEXTO=2_000_000`.)*
- [ ] Testar com T-PDF-12. *(Limites implementados; falta o teste automatizado do caso patológico.)*

### 4.1 XSS remanescente em `dashboard.html`, linha 980

Problema: nomes livres entram no `innerHTML` sem escape.

```js
// antes
<span><b>${free.length} livres:</b> ${free.map(m=>m.name).join(', ') || 'Ninguém'}</span>

// depois
<span><b>${free.length} livres:</b> ${free.map(m=>esc(m.name)).join(', ') || 'Ninguém'}</span>
```

Critério: T-SEC-02 deve passar.

### 4.2 Credenciais de produção

Arquivos `.env.supabase` e `.env` foram enviados ao chat com `DATABASE_URL`, `SESSION_SECRET` e `GOOGLE_CLIENT_SECRET`. Mesmo que o chat não seja público, os valores devem ser considerados expostos. Agravante: `.env.supabase` não é coberto pelo `.gitignore` atual e aparece como arquivo novo no `git status`.

Ações obrigatórias:

- [ ] Trocar a senha do banco no Supabase e atualizar `DATABASE_URL` no Vercel. *(Ação manual/externa — bloqueada para o agente.)*
- [ ] Gerar novo `SESSION_SECRET` (`openssl rand -hex 32`). Isso invalida todas as sessões ativas, o que é esperado. *(Ação manual/externa.)*
- [ ] Gerar novo `GOOGLE_CLIENT_SECRET` no Google Cloud Console. *(Ação manual/externa.)*
- [ ] Conferir no histórico do git que nenhum desses arquivos foi commitado (`git log --all -- '*env*'`). *(Verificação manual; requer histórico completo do repositório.)*

### 4.3 `.gitignore`

Substituir a linha `.env` por:

```
.env
.env.*
!.env.example
```

Criar um `.env.example` com os nomes das variáveis e valores vazios ou fictícios.

### 4.4 Fallback de admin em projetos (`_projetos_admin_ok`)

Hoje:

```python
return _is_admin(ws, user_id) or (not GOOGLE_CLIENT_ID and user_id is None)
```

Proposta: o modo demo só vale com `DEBUG=1` explícito.

```python
return _is_admin(ws, user_id) or (DEBUG and not GOOGLE_CLIENT_ID and user_id is None)
```

Critério: T-SEC-04.

O mesmo raciocínio vale para `_require_google` (`main.py:175-178`): hoje, sem `GOOGLE_CLIENT_ID`, toda rota autenticada é liberada. Em produção, isso deve ser impossível — validar no startup (`SESSION_SECRET`, `GOOGLE_CLIENT_ID`) e recusar subir com configuração insegura, em vez de degradar silenciosamente.

### 4.5 `alert()` e `confirm()` em `landing.html`

Substituir por mensagens inline (`.erro` e um pequeno modal ou bloco de confirmação). Não é bloqueante de segurança, mas é o principal ponto de quebra visual no fluxo de criação.

### 4.6 Exclusão de membro exige admin (A1b)

Hoje `api_remove_member` (`main.py:1014-1025`) permite que qualquer membro autenticado no workspace apague qualquer outro membro. Isso é inconsistente com a gestão de equipes, que exige `_is_admin` (`main.py:1128`).

Ação:

- [x] Exigir `_is_admin(ws, user_id)` na rota — ou permitir apenas a auto-remoção, se essa for a regra de produto. *(Admin remove qualquer um; usuário comum só o próprio vínculo.)*
- [x] Testar com T-ROLE-07 e T-ROLE-08. *(`tests/test_member_delete.py` cobre admin, auto-remoção e isolamento por workspace.)*

### 4.7 `upload.html` envia `force: true` e pode sobrescrever membro de outra pessoa

`templates/upload.html:367` envia `force: true`. Em `add_member` (`database.py:715-754`):

- se `user_id` coincide, atualiza o próprio registro (correto);
- se não, cai no fallback **por nome** e atualiza o registro existente, inclusive vinculando `user_id` se estiver vazio (`:749-750`).

Consequência: dois usuários com o mesmo nome no workspace — o segundo sobrescreve os horários do primeiro e pode assumir o vínculo. Isso responde ao T-UP-09 (não duplica: atualiza), mas cria um caso de borda de integridade.

Ação:

- [x] Com `force`, só atualizar quando `existing.user_id == user_id`; caso contrário, exigir confirmação explícita ou criar registro separado. *(Membro vinculado a outra conta nunca é sobrescrito; membro não vinculado pode ser reivindicado.)*
- [x] Testar com T-UP-12. *(`tests/test_database.py` cobre `user_id` distinto e reivindicação de membro sem vínculo.)*

### 4.8 Ajustes rápidos na landing (P2)

- [x] `createPassword` está como `type="text"` (`landing.html:257`); trocar para `type="password"`.
- [x] Evitar duplo submit: `onsubmit` e o listener global de `keydown` (`landing.html:306` e `:333-341`) podem chamar `criarWorkspace` duas vezes. Como `create_workspace` gera slug com sufixo (`database.py:458-465`), o usuário termina com dois workspaces. Desabilitar o botão enquanto a requisição estiver em andamento. *(Flag `creating` + botão desabilitado.)*
- [ ] Testar com T-FE-10. *(Comportamento implementado; teste automatizado de duplo submit pendente.)*

### 4.9 Dívidas técnicas do módulo de projetos (P1/P2)

Não são bloqueadores, mas afetam correção e desempenho:

- **`move_task` ignora `version`** (`projects_db.py:1527`): o frontend envia `version`, mas só `update_task` (`:1633`) valida. Alinhar o `move` ao mesmo lock otimista e testar com T-CONC-05.
- **N+1 no `get_board`** (`projects_db.py:1460-1464`): `tarefas_payload` roda ~5 consultas por coluna (labels, checklist, comentários, links, blocos). Chamar `_registros_tarefas` uma vez com todas as tarefas e distribuir no payload.
- **N+1 em `list_activity`** (`projects_db.py:2161-2174`): uma consulta de usuário por evento; resolver com join ou cache local.
- **`days` sem limite em métricas** (`main.py:1902`): limitar (ex.: 365) e retornar 400 acima disso; testar com T-VAL-09.
- **Automações sem validação** (`projects_db.py:2387-2405`): `conditions`/`actions` aceitam JSON arbitrário e `label_id` não é validado contra o workspace.
- **Funcionalidades sem UI**: automações, notificações, dependências, filtros salvos e watchers existem na API, mas não em `projetos.js`. Decidir por item: implementar nesta fase ou documentar como fora de escopo.
- **Qualidade**: `main.py` (~2.400 linhas) e `projects_db.py` (~2.500) sem routers; `func.cast(..., __import__("sqlalchemy").Integer)` deve ser substituído por import direto de `Integer`.

**Status em 2026-11-11:** `move_task` valida `version`; `get_board` e `list_activity` não fazem mais N+1; `days` limitado a 1–365; automações validam `label_id`/payload; funcionalidades sem UI foram registradas como fora de escopo em `docs/DECISIONS.md`; import de `Integer` é direto. A separação em routers permanece como dívida de organização (não bloqueante).

---

## 5. Frontend: componentes base e migração

### 5.1 Arquivos a criar

- `templates/base.html`: layout com barra lateral (desktop) e barra inferior (mobile), bloco `content`, bloco `scripts`.
- `static/base.css`: variáveis de cor unificadas, sidebar, responsivo, componentes `.card`, `.btn`, `.empty`, `.banner-warn`.
- `static/common.js`: `esc()` e `fetchJSON()`, substituindo as cópias em `dashboard.html`, `escala.js` e `projetos.js`.
- `templates/home.html`: página Início.

### 5.2 Paleta

Unificar em uma única paleta. Valores atuais divergem entre páginas:

| Página | `--bg` |
|---|---|
| dashboard, escala | `#141416` |
| projetos | `#121214` |
| landing, upload, workspace-login | `#161616` |

Decisão: `#141416` como padrão. Testar contraste (T-A11Y-03).

### 5.3 Migração por página

Checklist para cada template:

- [x] `dashboard.html` (Disponibilidade): estender `base.html`, remover CSS duplicado e `esc()` local, mover JS inline para `static/disponibilidade.js`, corrigir a interpolação sem escape em `:980`. *(Migrado; `esc()` vem de `common.js`; banners usam `showMessage` inline em vez de `alert`.)*
- [x] `escala.html`: estender `base.html`, trocar o `eyebrow` de navegação pela sidebar, remover `esc()` de `escala.js` e usar `common.js`. *(Migrado; `eyebrow` e botões duplicados removidos.)*
- [x] `projetos.html`: estender `base.html`. **Atenção:** a página tem sidebar própria de 270px (setores e projetos). Ela deve virar um painel secundário dentro de `.content`, não uma segunda barra lateral. Isso é o maior ponto de conflito de layout. *(Painel secundário de 240px dentro de `.content`; `.app-shell` com `height:calc(100vh - 48px)`; sidebar mobile via `#sidebarToggle`.)*
- [x] `upload.html`: estender `base.html`, reordenar o fluxo (seção 6), mover JS inline para `static/upload.js`. *(Fluxo PDF-first validado ponta a ponta com PDF sintético.)*
- [x] `landing.html`: manter layout próprio (não usa `base.html`), trocar `alert/confirm`. *(Layout próprio; `showConfirm`/`showError` inline; senha `type="password"`; redirect pós-criação/acesso para `/home`.)*
- [x] `workspace-login.html`: manter layout próprio. *(Validado em desktop e mobile.)*

### 5.4 Remoção de `unsafe-inline` da CSP

Pré-requisito: nenhum template com `<script>` ou `style=""` inline que dependa de `unsafe-inline`.

- [x] Mover todos os `<script>` inline para arquivos em `static/`. *(Nenhum `<script>` sem `src` nos templates; teste `test_navigation.py` verifica.)*
- [x] Para estilos, usar classes. Os `style="..."` inline gerados pelo JS (cores de avatar, `style="background:${m.color}"`) são o caso mais difícil. Opções: manter `style-src 'unsafe-inline'` só para estilos, ou usar `element.style.setProperty` via JS (que a CSP permite). *(Decisão registrada em `docs/DECISIONS.md`: `style-src 'unsafe-inline'` mantido; `script-src 'self'`.)*
- [x] Atualizar a CSP em `main.py` para `script-src 'self'` e testar (T-SEC-06). *(Ativo; validação CDP sem erros de CSP.)*

---

## 6. Onboarding do comprovante (`upload.html`)

### 6.1 Problema

O fluxo atual pede o nome antes do PDF, mas o nome já está no comprovante.

### 6.2 Fluxo proposto

1. Usuário solta o PDF (ou seleciona).
2. Backend extrai nome, curso e horários (`?preview=true`).
3. Frontend preenche o nome com o valor do PDF.
4. Se o PDF não tiver nome (extração falhou), o campo fica vazio e obrigatório.
5. Se o nome já foi digitado antes e difere do PDF, mostrar aviso de divergência (comportamento atual, mantido).
6. Confirmar e salvar.

### 6.3 Ponto a revisar

O `upload.html` envia `force: true` ao salvar. Isso ignora a verificação de conflito do backend. Comportamento atual: **atualiza** o registro existente (não duplica), primeiro por `user_id` e, na falta dele, por nome. O fallback por nome permite sobrescrever o registro de outra pessoa — ver 4.7. Testar com T-UP-09 e T-UP-12.

---

## 7. Plano de testes

Convenções: IDs `T-<área>-<nn>`. Prioridade: P0 (bloqueante), P1 (importante), P2 (desejável).

### 7.1 Testes automatizados (pytest) — backend

**Autenticação e redirecionamentos**

| ID | Prioridade | Cenário | Esperado |
|---|---|---|---|
| T-AUTH-01 | P0 | GET `/workspace/{slug}/home` sem Google, com Google configurado | Redireciona para `/auth/google/login?next=/workspace/{slug}/home` |
| T-AUTH-02 | P0 | GET `/home` com workspace protegido por senha, sem sessão | Redireciona para `/workspace/{slug}/login` |
| T-AUTH-03 | P0 | GET `/home` com workspace inexistente | 200 com landing e erro, ou 404 (escolher e documentar) |
| T-AUTH-04 | P0 | Login por senha correto | Cookie de sessão + redireciona para `/home` |
| T-AUTH-05 | P1 | Login por senha errado 10 vezes em 60s | 11ª tentativa recebe 429 |
| T-AUTH-06 | P1 | `next` com URL externa (`https://evil.com`) | Ignorar e ir para `/home` (open redirect) |
| T-AUTH-07 | P1 | `next` com `//evil.com` | Ignorar e ir para `/home` |
| T-AUTH-08 | P1 | Logout limpa cookies | Próxima requisição a `/home` redireciona para login |

**Página Início**

| ID | Prioridade | Cenário | Esperado |
|---|---|---|---|
| T-HOME-01 | P0 | Usuário logado sem registro de membro | Aviso de onboarding visível com link para `/upload` |
| T-HOME-02 | P0 | Usuário logado com registro de membro | Aviso de onboarding ausente |
| T-HOME-03 | P1 | Usuário sem nome Google (`google_name` vazio) | Saudação omitida, sem erro |
| T-HOME-04 | P1 | Nome com um só token ou com espaço inicial | Primeiro nome extraído sem erro |
| T-HOME-05 | P1 | Workspace com 0 membros | Contagem "0 membros", sem erro |
| T-HOME-06 | P1 | Dois usuários Google com mesmo nome | Cada um vê o próprio aviso (o vínculo é por `user_id`, não por nome) |

**Escala e projetos (regressão)**

| ID | Prioridade | Cenário | Esperado |
|---|---|---|---|
| T-REG-01 | P0 | Todas as rotas `/api/workspace/{slug}/...` existentes | Mesmo status e formato de resposta que antes da mudança |
| T-REG-02 | P0 | Suíte completa existente (`pytest -q`, **283 testes** em 2026-11-11) | Verde |
| T-REG-03 | P1 | Export CSV de disponibilidade e de escala | Cabeçalho, separador `;` e codificação UTF-8 com BOM (se aplicável) inalterados |
| T-REG-04 | P0 | Apagar workspace com setores, projetos, tarefas e notificações (SQLite) | Nenhuma linha órfã em `spaces`, `projects`, `tasks`, `notifications`, `saved_filters` |

**Higiene de repositório e deploy**

| ID | Prioridade | Cenário | Esperado |
|---|---|---|---|
| T-DEP-01 | P0 | `git clone` limpo em `/tmp` + `pip install -r requirements.txt` + `pytest -q` + subir o servidor | Arquivos do módulo e `static/` presentes; suíte verde; `/static/escala.js` responde 200; app inicia |

**Segurança (ver seção 2)**

| ID | Prioridade | Cenário | Esperado |
|---|---|---|---|
| T-SEC-01 | P0 | DELETE de membro com ID de outro workspace | 404 ou 403; membro de outro workspace permanece |
| T-SEC-02 | P0 | Nome de membro com `<img src=x onerror=alert(1)>` renderizado no dashboard | Texto literal na tela, nenhum elemento `img` criado (teste via Playwright) |
| T-SEC-03 | P0 | Título de tarefa e comentário com payloads HTML | Texto literal em quadro, backlog, detalhe da tarefa e atividades |
| T-SEC-04 | P0 | `GOOGLE_CLIENT_ID` vazio, `DEBUG=0`, sem usuário, chamada de criação de setor | 403 |
| T-SEC-05 | P0 | `DEBUG=0` e `SESSION_SECRET` ausente | Aplicação recusa iniciar |
| T-SEC-06 | P0 | Após remover `unsafe-inline`, navegar em todas as telas | Nenhum erro de CSP no console |
| T-SEC-07 | P1 | CSV de disponibilidade com nome `=HYPERLINK(...)`, `+1`, `-1`, `@x`, `\t=...`, `\r=...` | Todas as células iniciam com `'` |
| T-SEC-08 | P1 | Forçar exceção em cada rota de API | Resposta genérica, sem `str(e)`, log com traceback |
| T-SEC-09 | P1 | POST de membro com `busy` como objeto, string, lista de listas malformadas, índices fora de faixa | 400 em todos |
| T-SEC-10 | P1 | POST de mutação com `Origin: https://evil.com` | Rejeitado |
| T-SEC-11 | P1 | Cookies: `HttpOnly`, `Secure` (fora de DEBUG), `SameSite=lax` | Presentes |
| T-SEC-12 | P1 | Headers: CSP, X-Frame-Options, nosniff, Referrer-Policy, HSTS | Presentes |
| T-SEC-13 | P1 | POST de mutação **sem** header `Origin` | Decisão documentada e comportamento testado (hoje é aceito) |
| T-SEC-14 | P2 | `X-Forwarded-For` forjado em `/exists` e `/auth` | Não burla o rate limit por IP |

**IDOR em projetos (P0)**

Para cada tipo de recurso (setor, membro de setor, projeto, coluna, tarefa, comentário, checklist, link, label, sprint, regra de automação, filtro salvo, entrada de escala), criar recurso no workspace A e tentar ler, editar e apagar com sessão do workspace B. Esperado: 404 ou 403 em todas as operações.

| ID | Recurso |
|---|---|
| T-IDOR-01 | Setor (GET, PATCH, DELETE) |
| T-IDOR-02 | Membro de setor (POST, DELETE) |
| T-IDOR-03 | Projeto (GET, PATCH, DELETE, board, backlog, metrics, activity) |
| T-IDOR-04 | Coluna (PATCH, DELETE) |
| T-IDOR-05 | Tarefa (GET, PATCH, DELETE, move) |
| T-IDOR-06 | Comentário (DELETE) |
| T-IDOR-07 | Checklist e link de tarefa |
| T-IDOR-08 | Label (PATCH, DELETE) |
| T-IDOR-09 | Sprint (PATCH, start, close, mover tarefas para sprint de outro projeto) |
| T-IDOR-10 | Dependência entre tarefas de workspaces diferentes |
| T-IDOR-11 | Entrada de escala vinculada a tarefa de outro workspace |
| T-IDOR-12 | Regra de automação e filtro salvo |

**Validação de entrada (projetos)**

| ID | Cenário | Esperado |
|---|---|---|
| T-VAL-01 | Título vazio, só espaços, 181 caracteres | 400 ou truncamento documentado |
| T-VAL-02 | Data `2026-02-30`, `2026-13-01`, `ontem` | Tratado como inválido (`_data` retorna `False`) |
| T-VAL-03 | Estimativa negativa, `NaN`, `Infinity`, texto | Rejeitado (`_numero`) |
| T-VAL-04 | URL `javascript:alert(1)`, `data:`, `ftp://`, com espaço | Rejeitada (`url_segura`) |
| T-VAL-05 | Caracteres de controle (`\x00`, `\x1b`) no título | Removidos (`_texto`) |
| T-VAL-06 | Sprint com data fim anterior à data início | Decidir e documentar |
| T-VAL-07 | Dependência circular A→B→A | Rejeitada |
| T-VAL-08 | Tarefa dependendo de si mesma | Rejeitada |
| T-VAL-09 | `days=1000000` (ou negativo) nas métricas do projeto | 400 ou limite documentado; nunca loop/memória ilimitados |

**Métricas e sprints**

| ID | Cenário | Esperado |
|---|---|---|
| T-MET-01 | Projeto sem tarefas | Métricas zeradas, sem divisão por zero |
| T-MET-02 | Sprint sem data início ou fim | Burndown não quebra |
| T-MET-03 | Sprint com mais de 90 dias | Burndown limitado a 90 pontos (`len(burndown) < 90`) e comportamento documentado |
| T-MET-04 | Tarefa concluída sem `estimate` | Não entra no cálculo de pontos, sem erro |
| T-MET-05 | Tarefa com `due_date` no passado e `completed_at` preenchido | Não conta como atrasada |
| T-MET-06 | Iniciar sprint já iniciada | Erro ou no-op, documentado |
| T-MET-07 | Fechar sprint já fechada | Retorna `None` (já coberto em código), testar resposta HTTP |
| T-MET-08 | Fechar sprint com tarefas pendentes e `move_to_sprint_id` inválido | Tarefas vão para o backlog (`sprint_id = None`) |
| T-MET-09 | Fechar sprint com tarefas pendentes e destino válido | Tarefas vão para o destino e o retorno informa `moved_tasks` |
| T-MET-10 | `move` de tarefa com `version` divergente | 409 (após implementar a validação descrita em 7.4) |

**Extrator de PDF**

Requer fixtures reais anonimizadas (nome trocado, matrícula removida) cobrindo casos abaixo.

| ID | Cenário | Esperado |
|---|---|---|
| T-PDF-01 | Comprovante SIGAA válido com layout padrão | Nome, curso e horários extraídos |
| T-PDF-02 | Comprovante com letter-spacing (nome com espaços estranhos) | Nome correto via `texto_raw` |
| T-PDF-03 | PDF de imagem escaneada (sem texto) | `None`, sem exceção propagada |
| T-PDF-04 | PDF criptografado com senha | `None` |
| T-PDF-05 | PDF corrompido ou não-PDF com extensão `.pdf` | `None` |
| T-PDF-06 | PDF sem nome ou sem curso | Nome vazio → `extrair_completo` retorna `None` |
| T-PDF-07 | PDF com horários de turno sem cabeçalho de dias | Fallback 2 (códigos SIGAA) |
| T-PDF-08 | PDF de outra universidade | `None` ou resultado vazio, sem erro |
| T-PDF-09 | PDF com 500 páginas | Documentar limite. Hoje não há limite (A11). Testar tempo de resposta |
| T-PDF-10 | PDF de 10 MB exato e 10 MB + 1 byte | Aceito e rejeitado, respectivamente |
| T-PDF-11 | Acentuação: `Sáb`, `Ter`, nome com `ç` e `ã` | Normalizado em NFC |
| T-PDF-12 | PDF com muitas páginas ou extração lenta | Limite de páginas/tempo respeitado; requisição não bloqueia o event loop |

**Markdown (`markdown_util.py`)**

| ID | Entrada | Esperado |
|---|---|---|
| T-MD-01 | `<script>alert(1)</script>` | Escapado, nenhum `<script>` na saída |
| T-MD-02 | `[clique](javascript:alert(1))` | Texto literal, sem `<a>` |
| T-MD-03 | `[x](https://ok.com "t")` | Link válido |
| T-MD-04 | `[x](https://ok.com" onmouseover="alert(1))` | Sem atributo injetado |
| T-MD-05 | URL solta `https://exemplo.com/a_b*c*` | Âncora sem quebrar o `*` |
| T-MD-06 | Bloco de código sem fechamento | Fecha no fim do texto |
| T-MD-07 | Código inline com `**negrito**` dentro | Não aplica negrito |
| T-MD-08 | `***` e `---` | HR |
| T-MD-09 | Lista mista `-` e `1.` seguidas | Duas listas |
| T-MD-10 | Texto de 100 KB | Processa em tempo aceitável (medir) |
| T-MD-11 | `&amp;` digitado literalmente | Aparece como `&amp;` (dupla escape esperada), sem decodificar |
| T-MD-12 | Emoji e caracteres RTL | Renderizado sem quebrar |

**Autorização de membro vs. admin**

| ID | Cenário | Esperado |
|---|---|---|
| T-ROLE-01 | Membro comum tenta criar setor | 403 |
| T-ROLE-02 | Membro comum edita o próprio `extra_busy` | 200 |
| T-ROLE-03 | Membro comum edita `busy` de outro membro | 403 |
| T-ROLE-04 | Líder de equipe sem ser admin do workspace | Confirmar regra e testar |
| T-ROLE-05 | Dono do workspace removido de admins | Mantém acesso como dono |
| T-ROLE-06 | Co-dono (`is_workspace_admin`) | Acesso admin |
| T-ROLE-07 | Membro comum tenta `DELETE /members/{id}` | 403; membro permanece |
| T-ROLE-08 | Co-dono remove membro | 200 |

### 7.2 Testes de frontend (manual e Playwright)

**Navegação e fluxo**

| ID | Prioridade | Cenário |
|---|---|---|
| T-FE-00 | P0 | Abrir `/workspace/{slug}/projetos` | Sem erro no console; `#board` renderiza; criar/editar setor e projeto funcionam |
| T-FE-01 | P0 | Landing → criar workspace → entra em `/home` (ou em `/` se o fluxo mudar) |
| T-FE-02 | P0 | Landing → acessar workspace por link completo `https://.../workspace/slug` (o JS extrai o slug) |
| T-FE-03 | P0 | Landing → acessar com slug digitado com maiúsculas e acentos |
| T-FE-04 | P0 | Login por senha → `/home` |
| T-FE-05 | P0 | Clicar em cada item da sidebar: marca o item ativo corretamente |
| T-FE-06 | P0 | Em `/workspace/{slug}` (disponibilidade), item "Início" não fica ativo, "Disponibilidade" fica |
| T-FE-07 | P1 | Botão "Voltar" do navegador após troca de módulo mantém sessão |
| T-FE-08 | P1 | Deep link para `/projetos?project=3` e `/escala?team=2` preservado |
| T-FE-09 | P1 | Sair (`/auth/logout`) → volta para landing com mensagem |
| T-FE-10 | P1 | Criar workspace pressionando Enter no nome | Apenas um workspace criado; botão desabilita durante a requisição |

**Upload**

| ID | Prioridade | Cenário |
|---|---|---|
| T-UP-01 | P0 | Upload de comprovante válido com nome igual ao digitado → sem aviso, salva |
| T-UP-02 | P0 | Upload com nome diferente do PDF → aviso aparece, pode confirmar |
| T-UP-03 | P0 | Arquivo `.txt` renomeado para `.pdf` → erro claro |
| T-UP-04 | P0 | Arrastar e soltar e clicar: ambos funcionam |
| T-UP-05 | P1 | Arrastar vários arquivos → usa o primeiro, informa ao usuário |
| T-UP-06 | P1 | Enviar outro PDF após sucesso → reset limpo |
| T-UP-07 | P1 | Cancelar no preview → volta ao dropzone sem resíduos |
| T-UP-08 | P1 | Confirmar com rede caindo no meio → botão reabilita, mensagem clara |
| T-UP-09 | P1 | Mesmo membro envia de novo | Atualiza (não duplica); validar o caso de nome homônimo de outro usuário em T-UP-12 |
| T-UP-10 | P1 | Nome com 200 caracteres | Limite e mensagem |
| T-UP-11 | P2 | Dois cliques rápidos em "Confirmar" | Só um registro criado |
| T-UP-12 | P1 | Mesmo nome de outro usuário com `force: true` | Não sobrescreve o registro alheio; exige confirmação |

**Responsividade e acessibilidade**

| ID | Prioridade | Cenário |
|---|---|---|
| T-A11Y-01 | P0 | Largura 375px: barra inferior visível, conteúdo não fica atrás dela |
| T-A11Y-02 | P0 | Navegação só por teclado: foco visível em sidebar, cards, botões, modais |
| T-A11Y-03 | P1 | Contraste texto/fundo ≥ 4.5:1 para `--dim` (`#8d8d96`) sobre `--surface` (`#1c1c1f`). Verificar com ferramenta |
| T-A11Y-04 | P1 | Leitor de tela anuncia itens da sidebar e o item ativo (`aria-current="page"`) |
| T-A11Y-05 | P1 | Modais (tarefa, confirmação) têm foco preso e fecham com Esc |
| T-A11Y-06 | P2 | Tela em 1280px, 1920px e 2560px sem quebra |
| T-A11Y-07 | P1 | `safe-area-inset` em iPhone com notch: nada cortado |

**Estados vazios e de erro**

| ID | Prioridade | Cenário |
|---|---|---|
| T-EMP-01 | P1 | Workspace novo sem membros, sem projetos, sem escala: cada tela mostra estado vazio com orientação |
| T-EMP-02 | P1 | API retorna 500 em cada tela: mensagem amigável, sem tela branca |
| T-EMP-03 | P1 | Sem internet: aviso de conexão |
| T-EMP-04 | P2 | Lista com 500 tarefas: rolagem e desempenho aceitáveis |

**Regressão visual**

| ID | Prioridade | Cenário |
|---|---|---|
| T-VIS-01 | P1 | Capturas de tela de cada tela antes e depois da migração, comparadas pixel a pixel (Playwright `toHaveScreenshot`) |
| T-VIS-02 | P2 | Modo claro, se existir, ou ausência dele documentada |

### 7.3 Testes de carga e desempenho

| ID | Cenário | Meta |
|---|---|---|
| T-PERF-01 | Abrir `/home` com 50 membros | Tempo de resposta do servidor < 500 ms |
| T-PERF-02 | Abrir disponibilidade com 60 membros e 14×5 slots | Renderização < 1 s no cliente |
| T-PERF-03 | Board de projeto com 300 tarefas | Renderização < 1 s |
| T-PERF-04 | Cold start do Vercel após inatividade | Medir e documentar |
| T-PERF-05 | 20 usuários simultâneos no mesmo workspace editando escala | Sem perda de dados (conflitos resolvidos pelo `version`) |
| T-PERF-06 | Board com 6 colunas e 300 tarefas | Contagem de queries estável por carga (medir com `PERF_LOG=1`) |

### 7.4 Testes de concorrência

| ID | Cenário | Esperado |
|---|---|---|
| T-CONC-01 | Dois usuários editam a mesma tarefa (PATCH) | Um recebe conflito pelo `version` e recarrega |
| T-CONC-02 | Dois usuários escalam a mesma célula | Conflito tratado, sem entrada duplicada |
| T-CONC-03 | Dois usuários enviam o mesmo comprovante | Comportamento definido (T-UP-09, 4.7) |
| T-CONC-04 | Rate limit em instâncias serverless diferentes | Documentar que o limite é por instância e medir o efeito |
| T-CONC-05 | Dois usuários movem a mesma tarefa (POST `/move`) | Hoje o `version` é ignorado; após alinhar com `update_task`, um deve receber 409 |

---

## 8. Casos de borda por módulo

### 8.1 Disponibilidade e grade

- Membro sem nenhum horário (PDF de matrícula sem aulas): aparece como "livre em tudo"? Confirmar regra e testar.
- Horário em slot inexistente (índice 14 ou -1): deve ser descartado, não gravado.
- Dia de domingo ou sábado sem aulas: colunas presentes, sem erro.
- Membro com `extra_busy` que coincide com `busy`: contar uma vez.
- Remover um membro que está em uma equipe com escala ativa: `remove_member` limpa `team_members`, mas **não** limpa `space_members`, `watchers` nem `tasks.assignee_member_id`. As entradas de escala são por equipe (não por membro), então não ficam órfãs. Ver 8.6.
- Renomear membro com emoji ou nome muito longo: limite de exibição nas células (`name.split(' ')[0]`) não quebra com nome de uma palavra só.
- Nome com apóstrofo (`D'Ávila`): verificar em `onclick` ou atributos `data-` gerados pelo JS.

### 8.2 Escala

- Escalar equipe sem membros: aviso, não criar entrada vazia.
- Escalar horário com conflito e confirmar com `force`: registra e sinaliza.
- Arrastar bloco de 14 células sobre bloco existente: não sobrescreve sem confirmação.
- Apagar em lote com seleção vazia: no-op.
- Escala de 7 dias × 14 slots × N equipes: desempenho.

### 8.3 Projetos

- Excluir coluna com tarefas: comportamento atual é **mover as tarefas para o backlog** e limpar `completed_at` (`projects_db.py:799-817`). Testar que nenhuma tarefa é apagada.
- Excluir sprint: **não existe rota de exclusão**; só `PATCH`, `/start` e `/close`. Documentar que a sprint é encerrada, não apagada.
- Excluir setor com projetos: `delete_space` desassocia os projetos (`space_id = NULL`) e **não remove `space_members`** (`projects_db.py:311-330`) — membros do setor ficam órfãos. Corrigir e testar.
- Arquivar projeto com sprint ativa: decidir.
- Mover tarefa para coluna de outro projeto: rejeitar.
- Tarefa sem coluna (backlog) aparecendo no quadro: não deve aparecer.
- Atribuir tarefa a membro removido do setor: exibir sem erro, marcar como "sem responsável".
- Automação com ação que dispara automação (loop): limitar profundidade.
- Filtro salvo com `sprint_id` de sprint já apagada: ignorar, sem erro.
- Comentário editado por outra pessoa: só autor edita? Confirmar.

### 8.4 Autenticação e sessão

- Cookie de sessão expirado no meio de uma edição: a ação falha com mensagem para logar de novo, sem perder o texto digitado (idealmente salvo em `sessionStorage` antes de enviar).
- Trocar senha do workspace com sessões ativas: sessões antigas continuam válidas? Decidir.
- Login Google com e-mail diferente do cadastrado no membro: vínculo não é automático.
- Usuário removido do workspace com sessão ativa: próxima requisição retorna 403.
- Workspace de senha com mudança de slug: links antigos quebram, testar redirect.

### 8.5 Landing e criação

- Criar workspace com nome só com símbolos (`!!!`): slug vazio → erro claro.
- Nome com acentos e emoji: slug gerado sem caracteres problemáticos.
- Criar workspace com slug já existente: confirmação (hoje via `confirm()`, a trocar por UI).
- Criar com senha de um caractere ou vazia com espaços: definir mínimo.
- Enter no campo de slug quando o campo de nome também está preenchido: qual ação? Hoje `handleKey` escolhe criar se nome preenchido e slug vazio. Testar o caso com os dois preenchidos.

### 8.6 Exclusões e dados órfãos

Estado verificado em 2026-11-11:

- `delete_workspace` (`database.py:479-495`) limpa apenas `schedule_entries`, `team_members`, `teams`, `members` e `workspace_admins`. Não limpa `spaces`, `projects`, `tasks`, `comments`, `notifications`, `activity_events`, `saved_filters` nem `automation_rules`.
- Em PostgreSQL, os `ON DELETE CASCADE` dos modelos cobrem parte disso. Em SQLite, **não há `PRAGMA foreign_keys=ON` em nenhum ponto do projeto**, então as cascatas não são aplicadas — dev, testes e fallback local acumulam órfãos.
- `delete_project` (`projects_db.py:679-713`) limpa tarefas e satélites, mas não `notifications` nem `saved_filters`.
- `delete_space` (`projects_db.py:311-330`) não limpa `space_members`.
- `remove_member` (`database.py:773-781`) não limpa `space_members`, `watchers` nem `tasks.assignee_member_id`.

Ação:

- [x] Centralizar a limpeza em `delete_workspace` ou ativar FKs no SQLite (`connect_args={"check_same_thread": False}` + listener `PRAGMA foreign_keys=ON`). *(Listener `_ativar_fk_sqlite` + `projects_db.delete_workspace_data`.)*
- [x] Cobrir com T-REG-04. *(`test_delete_workspace_nao_deixa_orfaos_de_projetos` em `tests/test_projects_api.py`.)*
- [ ] Testar o mesmo cenário em PostgreSQL antes de considerar fechado. *(Sem instância PostgreSQL disponível no ambiente local.)*

---

## 9. Critérios de aceite

Uma entrega está pronta quando:

- [ ] Todos os itens P0 da seção 7 passam. *(Muitos testes de segurança/validação da seção 7 ainda não foram formalizados; ver Apêndice B.)*
- [ ] Nenhum item de seção 2 marcado como ❌ com impacto em produção. *(A1b fechado; A6 permanece ⚠️ por rate limit em memória.)*
- [x] `/workspace/{slug}/projetos` funcional, sem erro de console (T-FE-00). *(Corrigido `BACKLOG.data.tasks`; validado via CDP.)*
- [ ] Clone limpo do Git contém `static/`, `models_projects.py`, `projects_db.py`, `db_base.py`, `markdown_util.py` e `templates/projetos.html` (T-DEP-01). *(CI verifica os arquivos, mas os arquivos ainda não foram adicionados ao Git.)*
- [ ] Exclusões de workspace/membro/projeto/setor não deixam órfãos (T-REG-04, em SQLite e PostgreSQL). *(SQLite coberto; PostgreSQL pendente.)*
- [x] Remoção de membro exige admin (T-ROLE-07/08).
- [x] Extração de PDF tem limite de páginas/tempo e roda fora do event loop (T-PDF-12). *(Limites e `asyncio.to_thread` implementados; teste patológico pendente.)*
- [x] `days` das métricas tem limite superior (T-VAL-09). *(1–365; 400 fora do intervalo.)*
- [x] Decisão registrada sobre automações/notificações/dependências/filtros: UI nesta fase ou fora de escopo. *(`docs/DECISIONS.md`: somente API nesta fase.)*
- [x] A suíte `pytest -q` existente continua verde, com os testes novos adicionados. *(312 passed.)*
- [x] Nenhuma tela mostra erro de CSP no console após remover `unsafe-inline`. *(Com `script-src 'self'`; `style-src 'unsafe-inline'` mantido por decisão.)*
- [ ] Validação manual em celular (iOS e Android) e desktop nas quatro telas principais. *(Desktop e viewport mobile 390x844 validados via CDP; dispositivos físicos pendentes.)*
- [ ] Capturas de tela aprovadas para cada módulo migrado. *(Capturas geradas em `/tmp/opencode`; aprovação do usuário pendente.)*
- [ ] Credenciais rotacionadas (seção 4.2) e `.gitignore` atualizado. *(`.gitignore` atualizado; rotação é ação manual/externa.)*
- [x] Documentação do README atualizada: novo fluxo, variáveis de ambiente e comando de testes.

---

## 10. Riscos e premissas

| Risco | Impacto | Mitigação |
|---|---|---|
| Módulo de projetos e `static/` fora do Git | Deploy a partir do repositório não inicia (`import projects_db`) e `/static/escala.js` retorna 404 | 4.0.2 + T-DEP-01 |
| Página `/projetos` inoperante por IDs divergentes | Módulo novo indisponível | 4.0.1 + T-FE-00 |
| Exclusões deixam órfãos em SQLite | Dados inconsistentes e acúmulo silencioso | 8.6 + T-REG-04 |
| Parsing de PDF síncrono | Timeout e degradação da função serverless | 4.0.3 + T-PDF-12 |
| Templates de projetos com sidebar própria conflitam com `base.html` | Layout quebrado | Migrar `projetos.html` por último e testar em 375px e 1280px |
| Rate limit em memória no Vercel | Proteção fraca | Mover para armazenamento compartilhado (Supabase ou Redis) se for usado em produção |
| Remoção de `unsafe-inline` pode quebrar estilos gerados por JS | Cores de avatar e barras de progresso sumindo | Migrar para `setProperty` antes de remover a diretiva |
| Credenciais expostas | Acesso não autorizado ao banco | Seção 4.2 é pré-requisito de qualquer deploy |
| Escala e quadro com muitas tarefas | Lentidão no cliente | Medir (T-PERF-02, T-PERF-03, T-PERF-06) antes de otimizar |
| Templates `dashboard.html`, `escala.html`, `projetos.html` com JS inline grande | Migração arriscada | Migrar uma tela por vez, com captura de tela antes |

Premissas:

- Os templates do repositório correspondem ao código que se pretende colocar em produção. Confirmar a origem real do deploy (working tree ou Git) antes de fechar 4.0.2.
- O código de `database.py`, `projects_db.py`, `models_projects.py`, `static/escala.js` e `static/projetos.js` foi lido integralmente nesta revisão; as afirmações de linha vêm do estado de 2026-11-11.
- `Member.user_id` existe (`database.py`, FK para `users.id` com `ondelete="SET NULL"`); a premissa anterior sobre o campo estar ausente está resolvida.
- A suíte tem 283 testes passando; o README foi atualizado para ">280 testes".

---

## 11. Ordem de execução sugerida

0. **Higiene de repositório e deploy:** versionar o módulo e `static/`, decidir destino de `PLANO.md`/`SECURITY_REPORT`, validar clone limpo (4.0.2, T-DEP-01). Sem isso, nenhuma correção chega com segurança à produção.
0.1 **P0 de Projetos:** corrigir os três IDs, remover/realocar `spaceIcon` e adicionar o smoke test T-FE-00 (4.0.1). É barato e destrava o módulo novo; deve vir antes do redesenho para não mascarar o defeito com o layout novo.
1. **Segurança imediata:** seção 4 (credenciais, `.gitignore`, linha 980, admin fallback, A1b, `force` no upload). Um dia.
2. **Testes de regressão e de segurança P0:** escrever antes de mudar a interface, para ter linha de base. Inclui T-REG-01 a T-REG-04, T-SEC-01 a T-SEC-14, T-IDOR-01 a T-IDOR-12 e T-ROLE-07/08.
3. **Componentes base:** `base.html`, `base.css`, `common.js`. Sem mudar páginas ainda.
4. **Página Início e rota `/home`:** com testes T-AUTH e T-HOME.
5. **Migração de página por página:** Disponibilidade → Escala → Upload → Projetos. Captura de tela antes e depois de cada uma. `projetos.html` por último, por causa da sidebar própria.
6. **Remoção de `unsafe-inline`:** só depois que todas as páginas estiverem migradas.
7. **Onboarding do comprovante:** seção 6, com T-UP, incluindo o ajuste de `force` (4.7).
8. **Fase 2 de produto:** "Minha semana", sprint atual no Início, encontrar horário comum, calendário `.ics`. Antes, decidir 4.9 (automações/notificações/dependências/filtros na UI ou fora de escopo).
9. **Revisão final:** checklist da seção 9.

---

## Apêndice A — Modelo de registro de teste

Use este formato para registrar execução de testes manuais:

```
ID: T-FE-05
Data: AAAA-MM-DD
Ambiente: produção / preview / local (SQLite)
Navegador e dispositivo:
Resultado: passou / falhou / bloqueado
Evidência (captura ou log):
Observações:
```

---

## Apêndice B — Registro da revisão de 2026-11-11

### B.1 O que foi executado

| Verificação | Comando | Resultado |
|---|---|---|
| Suíte de testes | `DEBUG=1 venv/bin/python -m pytest -q` | **283 passed** (~15 s, Python 3.14) |
| Sintaxe do JS | `node --check static/projetos.js` e `static/escala.js` | OK — o defeito de `/projetos` é em tempo de execução, não de sintaxe |
| IDs do JS vs. template | comparação de `$('...')` com `id="..."` | 3 IDs reais ausentes em `projetos.js` (4.0.1); os demais são criados dinamicamente |
| IDs de `escala.js` vs. `escala.html` | mesma comparação | Nenhum ausente |
| Arquivos versionados | `git ls-files` | Módulo de projetos, `static/`, `templates/projetos.html`, testes e `PLANO.md` fora do Git (4.0.2) |
| Cascata em SQLite | busca por `PRAGMA foreign_keys` | Nenhuma ocorrência (8.6) |

### B.2 O que foi confirmado por leitura de código

- Remoção de membro sem admin (`main.py:1014-1025`).
- `delete_workspace` incompleto (`database.py:479-495`).
- `move_task` ignora `version` (`projects_db.py:1527`), enquanto `update_task` valida (`:1633`).
- `get_board` chama `tarefas_payload` por coluna (~5 consultas cada) (`projects_db.py:1460-1464`).
- Métricas aceitam `days` sem limite (`main.py:1902`).
- Parsing de PDF síncrono na rota (`main.py:856-860`).
- Landing: senha em `type="text"` e duplo caminho de submit (`landing.html:257`, `:306`, `:333-341`).
- `upload.html` envia `force: true` e o backend atualiza por nome quando não há `user_id` (`database.py:737-750`).
- `dashboard.html:980` ainda interpola `m.name` sem `esc`.
- `free`/`busy`: o bloco de `busy` já usa `esc`; só `free` está desprotegido.

### B.3 O que não foi verificado

- Navegador real e Playwright (nenhum teste E2E foi executado nesta revisão).
- Deploy em produção: não foi possível confirmar se o Vercel publica a working tree ou o repositório. Se publica o repositório, 4.0.2 é ainda mais crítico.
- Comportamento em PostgreSQL: as conclusões sobre cascata em produção são por leitura dos modelos (`ondelete="CASCADE"`), não por execução.
- Limite de tempo real do `maxDuration: 15` com PDFs grandes — não medido.

### B.4 Decisões que a revisão deixa em aberto

- `PLANO.md` e `SECURITY_REPORT_2026-09-05.md` devem ser versionados? Se sim, mover para `docs/`.
- Notificações, automações, dependências e filtros salvos entram na UI desta fase ou ficam fora de escopo?
- Remoção de membro: admin obrigatório ou auto-remoção permitida?


---

## Apêndice C — Execução de 2026-11-11 (frontend, navegação e validação)

### C.1 Verificações executadas

| Verificação | Comando/ferramenta | Resultado |
|---|---|---|
| Suíte de testes | `DEBUG=1 venv/bin/python -m pytest -q` | **312 passed** |
| Sintaxe dos scripts | `node --check static/*.js` | OK |
| Navegação desktop | Chromium headless + CDP, viewport 1440x900 | `/`, `/home`, `/escala`, `/projetos`, `/upload` sem overflow horizontal e sem erros de console |
| Navegação mobile | Chromium headless + CDP, viewport 390x844 | Sidebar oculta, bottombar visível; `#sidebarToggle` abre/fecha o painel de projetos |
| CSP | Console do navegador | `script-src 'self'` sem violações |
| Fluxo de criação/acesso | CDP + `static/landing.js` | Redireciona para `/workspace/{slug}/home` |
| Login por senha | CDP | Senha errada mostra erro inline; correta redireciona para `/home`; rotas protegidas redirecionam sem sessão |
| Upload PDF | CDP com PDF sintético SIGAA | Preview preenche nome/curso/horários e confirmação salva na grade |
| Escala | CDP | Criação de equipe e de bloco na grade funciona |
| Projetos | CDP | Kanban, backlog, sprints, métricas, atividade, criação de projeto/tarefa e modais funcionam |

### C.2 Correções relevantes desta execução

- `static/projetos.js`: `BACKLOG` passou a usar `rBacklog.data.tasks` (antes `forEach is not a function` quebrava a página).
- `static/projetos.js`: CTA "+ Novo projeto" no topbar e "+ Criar primeiro projeto" no estado vazio.
- `static/landing.js`: redirecionamento pós-criação/acesso para `/home` e guarda contra duplo submit.
- `static/disponibilidade.js`: removidos `alert()` de `saveExtraBusy`, mensagens inline via `showMessage`, escape em `bannerSlotStats`.
- Layout: removido `padding` duplicado de `body` nas páginas migradas; `:root` locais removidos; paleta unificada em `static/base.css`; `min-width:0` em `.content`.
- Projetos: `.project-sidebar` virou painel secundário de 240px; removida seção "VISÃO GERAL" duplicada.
- Navegação: removidos `eyebrow`/botões duplicados na escala e dashboard; upload aponta para `/home`.

### C.3 Pendências reais

- Formalizar testes de navegador (T-FE/T-UP/T-A11Y/T-VIS) — Playwright não instalado.
- Adicionar os testes T-SEC, T-IDOR, T-VAL, T-MET, T-PDF, T-MD, T-ROLE, T-AUTH e T-HOME restantes da seção 7.
- Validar em PostgreSQL e em clone limpo real.
- Rotacionar credenciais (Supabase, `SESSION_SECRET`, Google) — ação manual.
- Versionar os arquivos do módulo/estáticos e aprovar capturas de tela em dispositivos físicos.
