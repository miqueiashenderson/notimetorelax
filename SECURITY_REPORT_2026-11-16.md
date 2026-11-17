# Relatório de Auditoria de Segurança — NoTimeToRelax

Data: 2026-11-16
Escopo: `main.py`, `database.py`, `projects_db.py`, `models_projects.py`, `extractor.py`, `app/services/email.py`, `templates/`, `static/`, `requirements.txt`, `vercel.json` e configuração de ambiente.
Método: revisão manual guiada por `.opencode/skills/security-audit-notimetorelax/`, reconferência dos achados de `docs/SECURITY_REPORT_2026-09-05.md`, varredura de padrões perigosos (`rg`), `bash scripts/security_scan.sh` (somente o fallback de segredos rodou) e testes dinâmicos locais com `TestClient`/SQLite.
Ambiente dos testes: **exclusivamente local** (`127.0.0.1`/TestClient, SQLite temporário). Nenhum teste foi feito contra produção.

Estados: ✅ confirmado por leitura de código · 🔴 confirmado dinamicamente em ambiente local · ⚠️ parcialmente mitigado.

> Observação: o relatório anterior (`docs/SECURITY_REPORT_2026-09-05.md`) tinha 19 achados. A maior parte foi corrigida desde então. A seção 5 lista o que foi reconferido como **fechado**, para evitar reincidência de relato.

---

## 1. Resumo executivo

O núcleo de autenticação e os achados críticos anteriores estão corrigidos: o IDOR do `DELETE` de membro, o HMAC truncado, o `SESSION_SECRET` obrigatório em produção, os cookies `Secure`, o escape de HTML no nome de membro, a validação de `busy`, a mitigação de CSV injection e os CVEs de `pypdf`/`python-multipart` já não se aplicam ao estado atual do repositório.

A auditoria de hoje encontrou **1 falha de autorização confirmada dinamicamente** (vínculo tarefa↔escala sem exigir gerência da equipe) e **5 problemas de robustez/privacidade** que merecem correção antes de considerar o sistema pronto para produção:

- **Médio** — qualquer membro cria/vincula/desvincula blocos da escala, mesmo sem ser admin ou líder da equipe (confirmado: `200` em vez de `403`).
- **Médio** — nomes compostos só por pontuação/acentos geram **slug vazio**, criando workspaces inacessíveis e órfãos.
- **Médio** — o rate limit da senha é por *slug*, permitindo que qualquer usuário Google autenticado bloqueie o login de um workspace inteiro.
- **Médio** — não há rate limit na criação de workspaces (crescimento ilimitado de banco e squatting de slugs).
- **Médio** — o e-mail Google de quem registra tempo é devolvido a **qualquer membro** do workspace.
- **Médio** — qualquer usuário autenticado com acesso a um workspace sem dono pode **reivindicá-lo** e depois **excluí-lo**.

Não foram encontrados padrões de SQL injection, execução de comando, `eval`/`exec`/`pickle`, template injection ou XSS direto nos pontos revisados. O Markdown é escapado antes da renderização, os templates usam `|tojson` e o frontend usa `esc()`/`textContent` na maior parte dos fluxos.

---

## 2. Tabela de achados

| # | Severidade | CWE | Local | Achado | Estado |
|---|-----------|-----|-------|--------|--------|
| 1 | Médio | CWE-862 / 639 | `main.py:2431-2465`; `projects_db.py:2443-2535` | Vínculo tarefa↔escala sem checar gerência da equipe | 🔴 |
| 2 | Médio | CWE-20 / 706 | `database.py:380-385,493-505`; `main.py:819-834`; `static/landing.js:46-74`; `static/common.js:100-106` | Slug vazio cria workspace inacessível/órfão | 🔴 |
| 3 | Médio | CWE-307 / 400 | `main.py:976` | Rate limit de senha por slug permite lockout de terceiros | ✅ |
| 4 | Médio | CWE-770 | `main.py:819-834` | Criação de workspace sem rate limit | ✅ |
| 5 | Médio | CWE-200 | `projects_db.py:3113-3130` (`3128`); `main.py:2467-2472`; `projects_db.py:1604-1640` | E-mail Google exposto a qualquer membro via apontamentos de tempo | ✅ |
| 6 | Médio | CWE-639 / 269 | `main.py:1668-1683`; `database.py:538-549`; `templates/dashboard.html:474-482`; `static/disponibilidade.js:542-561` | Sequestro de workspace sem dono por qualquer usuário autenticado | ✅ |
| 7 | Baixo | CWE-200 | `main.py:837-849` | Enumeração não autenticada de workspaces (`/exists`) | ✅ |
| 8 | Baixo | CWE-20 / 116 | `projects_db.py:62-68`; `app/services/email.py:178` | Título com quebra de linha quebra o e-mail de atribuição | ✅ |
| 9 | Baixo | CWE-20 | `projects_db.py:427-430` | `team_id` de setor aceito sem validar que a equipe é do workspace | ✅ |
| 10 | Informativo | CWE-312 | `.env`, `.env.supabase` (locais) | Credenciais reais no disco, mas fora do versionamento | ✅ |

---

## 3. Detalhamento

### 1. [MÉDIO] Vínculo tarefa↔escala sem autorização de gerência — CWE-862/639

- **Local:** `main.py:2431-2465` (`api_link_task_schedule`, `api_unlink_task_schedule`); lógica em `projects_db.py:2443-2535`.
- **Descrição:** as rotas de escala normais exigem `_can_manage_team` (`main.py:1320-1340`, `1487-1498`, `1549-1562`), mas os endpoints usados pelo modal de tarefa só chamam `_load_authed_ws`. `create_schedule_for_task` e `link_schedule_entry` também não recebem o usuário para checar permissão. Resultado: **qualquer membro do workspace** cria um bloco em nome de qualquer equipe, ou vincula/desvincula um bloco existente a uma tarefa.
- **PoC local (TestClient, SQLite):**
  1. Workspace sem dono; usuário comum vinculado a um membro (não admin, não líder).
  2. `POST /api/workspace/{slug}/tasks/{task_id}/schedule` com `{"team_id": X, "day": 1, "slot": 1}` → **HTTP 200**, bloco criado.
  3. `POST .../schedule` com `{"entry_id": E}` → **HTTP 200**, bloco vinculado.
  4. O esperado era `403`, como já ocorre em `POST /api/workspace/{slug}/schedule`.
- **Impacto:** integridade da escala e da atribuição de trabalho. Um membro comum pode sobrescrever planejamento da equipe, gerar conflitos e poluir o histórico de atividade.
- **Recomendação:** em `api_link_task_schedule`/`api_unlink_task_schedule`, carregar a equipe do bloco (ou o `team_id` do corpo) e aplicar `_can_manage_team(ws, team, user_id)` antes de chamar a camada de dados. Adicionar testes de regressão para membro comum (403) e líder/admin (200).

### 2. [MÉDIO] Slug vazio gera workspace inacessível e órfão — CWE-20/706

- **Local:** `database.py:380-385` (`slugify`), `database.py:493-505` (`create_workspace`), `main.py:819-834` (`api_create_workspace`), `static/landing.js:46-74`, `static/common.js:100-106`.
- **Descrição:** `slugify` remove tudo que não for `\w`, espaço ou hífen. Nomes só com pontuação, símbolos ou caracteres não-ASCII (ex.: `!!!`, `###`, `日本語`) resultam em string vazia. `create_workspace` aceita esse resultado e grava `slug=""`. A partir daí:
  - o workspace fica em `/workspace//home`, uma URL que não resolve para a rota;
  - o botão de acesso no `landing.js` monta `/workspace//home` e falha;
  - novas criações com o mesmo tipo de nome recebem `-1`, `-2`, etc., gerando registros órfãos e confusos.
- **PoC local (SQLite temporário):**
  - `slugify("!!!")` → `""`
  - `slugify("###")` → `""`
  - `slugify("日本語")` → `""`
  - `create_workspace("!!!")` → `slug == ""`
  - `create_workspace("###")` → `slug == "-1"`; outra → `"-2"`
- **Impacto:** criação de registros inutilizáveis, acúmulo de lixo no banco e experiência quebrada. Também facilita squatting involuntário de slugs.
- **Recomendação:** validar no servidor (`api_create_workspace`) que `slugify(name)` não é vazio; se for, devolver `400` com mensagem clara ("Use ao menos uma letra ou número no nome"). No `landing.js`, bloquear o envio quando o slug calculado for vazio. Opcional: exigir `[a-z0-9]` no resultado e limitar comprimento.

### 3. [MÉDIO] Rate limit de senha por slug permite lockout de terceiros — CWE-307/400

- **Local:** `main.py:976` — `_rate_limit(f"auth:{slug}", limit=10, window=60)`.
- **Descrição:** a chave do limitador é apenas o slug, não o IP. Qualquer usuário Google autenticado (e, portanto, qualquer pessoa com conta Google) pode disparar 10 tentativas por minuto contra um workspace e manter o login por senha bloqueado indefinidamente. O limitador é em memória e por processo, então em múltiplas instâncias o ataque é ainda mais fácil e o bloqueio é inconsistente.
- **Impacto:** negação de serviço direcionada ao login de um workspace. Não permite adivinhar a senha (o limite funciona para isso), mas impede o uso legítimo.
- **Recomendação:** compor a chave com IP e slug (`auth:{slug}:{ip}`) e aplicar um segundo limite mais folgado só por slug (proteção distribuída). Em produção com proxy, garantir `TRUST_PROXY=1` para que `_client_ip` use `X-Forwarded-For` corretamente; caso contrário todos os clientes compartilham o IP do proxy (ver item 7). Considerar armazenamento compartilhado (Redis) se houver mais de uma instância.

### 4. [MÉDIO] Criação de workspace sem rate limit — CWE-770

- **Local:** `main.py:819-834` (`api_create_workspace`).
- **Descrição:** `POST /api/workspace` exige login Google, mas não tem limite de requisições. Um usuário autenticado pode criar workspaces em massa, consumindo banco, memória do limitador e espaço de slugs. Como o slug é derivado do nome, também é possível ocupar previamente slugs desejados (`-1`, `-2`, ...).
- **Impacto:** crescimento descontrolado de dados e squatting de nomes.
- **Recomendação:** aplicar `_rate_limit(f"create:{user_id}", limit=5, window=3600)` e/ou limite por IP. Opcional: limite de workspaces por usuário.

### 5. [MÉDIO] E-mail Google exposto a qualquer membro via apontamentos de tempo — CWE-200

- **Local:** `projects_db.py:3113-3130`, especialmente `3128` (`dados["user_email"] = user.google_email`); exposto por `main.py:2467-2472` (`GET /api/workspace/{slug}/tasks/{task_id}/time`) e por `get_task_detail` (`projects_db.py:1604-1640`).
- **Descrição:** a lista de apontamentos de tempo de uma tarefa devolve `user_name` e `user_email` de cada usuário. Qualquer membro do workspace (inclusive em workspace sem senha) consegue ler o e-mail de todos os demais que registraram tempo. O `user_name` já é suficiente para a UI; o e-mail não é necessário.
- **Impacto:** exposição de dado pessoal (LGPD) sem finalidade funcional clara. Facilita coleta de endereços para phishing.
- **Recomendação:** remover `user_email` do payload público (manter apenas `user_name`/`user_id`). Se for necessário para exportação administrativa, devolver apenas para admin e documentar a finalidade.

### 6. [MÉDIO] Sequestro de workspace sem dono — CWE-639/269

- **Local:** `main.py:1668-1683` (`api_claim_workspace`); `database.py:538-549` (`claim_workspace`); UI em `templates/dashboard.html:474-482` e `static/disponibilidade.js:542-561`.
- **Descrição:** workspaces antigos podem ter `owner_id IS NULL`. O endpoint `/claim` exige apenas `_require_google` + `_require_auth` (que é sempre verdadeiro para workspace sem senha) e grava o usuário atual como dono. Como o dono pode excluir o workspace (`DELETE /api/workspace/{slug}`), **qualquer usuário Google que conheça o slug pode tomar o workspace e apagá-lo**.
- **Impacto:** perda de dados de um workspace legítimo. O painel "Criador não vinculado" aparece para qualquer visitante e convida ao claim.
- **Recomendação:** restringir o claim a um critério forte (ex.: token de convite, confirmação por e-mail cadastrado, ou ação manual do operador). Enquanto isso, exigir que o workspace tenha senha e que o usuário a conheça, e não exibir o painel de claim para todos. Registrar auditoria de quem reivindicou.

### 7. [BAIXO] Enumeração não autenticada de workspaces — CWE-200

- **Local:** `main.py:837-849` (`GET /api/workspace/{slug}/exists`).
- **Descrição:** sem autenticação, devolve `exists`, `slug`, `name` e `has_password`. Há rate limit de 60/min por IP (`main.py:839`), mas o endpoint continua permitindo descobrir nomes de workspaces e quais são protegidos por senha.
- **Impacto:** apoio a ataques direcionados (escolher alvos sem senha) e vazamento de nomes de equipes/projetos.
- **Recomendação:** devolver apenas `{"exists": bool}` ou exigir autenticação. Se precisar manter para o fluxo de criação, aplicar limite mais restrito e não retornar `name`/`has_password`.
- **Observação operacional:** se o deploy estiver atrás de proxy sem `TRUST_PROXY=1`, `_client_ip` retorna o IP do proxy e o limite de 60/min passa a ser **global**, derrubando `/exists` para todos. Conferir a configuração do Render/Vercel.

### 8. [BAIXO] Título com quebra de linha quebra o e-mail de atribuição — CWE-20/116

- **Local:** `projects_db.py:62-68` (`_texto` preserva `\n` e `\r`); `app/services/email.py:178` (`subject = f"[NoTimeToRelax] Tarefa atribuída: {task_title}"`).
- **Descrição:** o título da tarefa é sanitizado para caracteres de controle, mas quebras de linha permanecem. Ao montar o cabeçalho `Subject` com `\n`, o `email` levanta `HeaderParseError`, o envio falha e a notificação por e-mail é perdida.
- **PoC local (isolado):** atribuir `"Oi\nBcc: vitima@example.com"` a um `MIMEMultipart` → `HeaderParseError: header value appears to contain an embedded header`.
- **Impacto:** falha funcional de notificação; **não** é injeção de cabeçalho, porque a biblioteca rejeita o valor.
- **Recomendação:** normalizar `task_title` para uma linha no assunto (substituir `\r`/`\n` por espaço) ou usar `email.header.Header`. Vale também remover quebras de linha de títulos na camada de dados.

### 9. [BAIXO] `team_id` de setor aceito sem validar o workspace — CWE-20

- **Local:** `projects_db.py:427-430` (`update_space`).
- **Descrição:** `if "team_id" in data: espaco.team_id = int(t_id) if t_id else None` não confirma que a equipe pertence ao mesmo workspace. Um admin de um workspace pode gravar o ID de uma equipe de outro workspace.
- **Impacto:** inconsistência de dados; não há vazamento direto porque as consultas filtram por `workspace_id`, mas a UI pode exibir referência inválida.
- **Recomendação:** validar `Team.id == t_id and Team.workspace_id == workspace_id` antes de gravar; devolver erro se não existir.

### 10. [INFORMATIVO] Credenciais reais em arquivos locais — CWE-312

- **Local:** `.env` e `.env.supabase` no diretório de trabalho.
- **Verificação:** ambos estão no `.gitignore` e **nunca foram versionados** (`git log --all -- .env .env.supabase` vazio). Os valores não são reproduzidos neste relatório.
- **Recomendação:** manter fora do versionamento; usar SQLite/credenciais de teste em desenvolvimento; rotacionar se houver qualquer chance de compartilhamento; garantir segredos distintos por ambiente.

---

## 4. Plano de remediação priorizado

1. **Item 1 — autorização no vínculo tarefa↔escala (Médio).** Falha de autorização confirmada dinamicamente; correção pequena, com padrão já existente (`_can_manage_team`). Adicionar testes.
2. **Item 2 — slug vazio (Médio).** Validação server-side em `api_create_workspace` + bloqueio no `landing.js`. Evita registros inutilizáveis.
3. **Item 6 — claim de workspace (Médio).** Antes de tudo, restringir o claim; hoje permite tomar e apagar workspace alheio.
4. **Item 5 — remover e-mail do payload de tempo (Médio).** Correção de uma linha, reduz exposição de dado pessoal.
5. **Item 3 — rate limit de auth por slug+IP (Médio).** Evita lockout direcionado; ajustar `TRUST_PROXY` em produção.
6. **Item 4 — rate limit na criação de workspace (Médio).** Barato e evita abuso de recursos.
7. **Item 7 — minimizar `/exists` (Baixo).** Reduz enumeração.
8. **Item 8 — normalizar assunto de e-mail (Baixo).** Evita perda silenciosa de notificações.
9. **Item 9 — validar `team_id` de setor (Baixo).** Integridade de dados.

---

## 5. Reconferência do relatório anterior (fechados)

Os itens abaixo foram reconferidos no código atual e **não devem ser reabertos** sem nova evidência:

- **IDOR no `DELETE` de membro (Crítico)** — `remove_member` agora filtra por `workspace_id` (`database.py`), e a rota valida o workspace.
- **HMAC truncado (Alto)** — usa digest completo.
- **`SESSION_SECRET` sem fallback seguro (Alto)** — produção sem segredo recusa inicialização (`main.py:45-54`).
- **Cookies sem `Secure` (Médio)** — `secure=not DEBUG` em todos os `set_cookie`.
- **Comparação de senha não constante (Médio)** — `hmac.compare_digest`.
- **Vazamento de exceção interna (Médio)** — respostas genéricas com `logger.exception`.
- **Headers de segurança (Médio)** — middleware com CSP, `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy` e HSTS.
- **`busy` sem validação (Médio)** — validação de lista de pares `[int,int]` em `api_add_member`.
- **CSV injection (Médio)** — `_csv_safe` neutraliza `= + - @`.
- **Injeção de HTML no nome de membro (Alto)** — sanitização server-side + `esc()`/`textContent` no frontend.
- **CVEs de `pypdf`/`python-multipart` (Alto)** — `requirements.txt` fixa `pypdf==6.17.0` e `python-multipart==0.0.32`.
- **DoS via PDF (Baixo/Alto)** — `MAX_PDF_PAGES=30`, limite de 10 MB, timeout de 12 s e extração fora do event loop.
- **Sem rate limit em auth e `/exists`** — ambos agora têm limitador (mas ver itens 3 e 7 para os ajustes necessários).
- **`redirect_uri` dinâmico** — `GOOGLE_REDIRECT_URI` obrigatório fora de `DEBUG`.

Itens de produto/LGPD (workspace sem senha expõe nome, curso e horários) permanecem como decisão consciente, já documentados no relatório anterior.

---

## 6. Notas de execução

- `pip-audit`, `bandit`, `ruff`, `gitleaks` e `semgrep` **não estão instalados** no ambiente. `bash scripts/security_scan.sh` executou apenas o fallback de segredos. Não foi possível confirmar CVEs por ferramenta automatizada nesta rodada.
- Testes dinâmicos: `TestClient` local com SQLite temporário. O teste temporário de autorização foi removido após a confirmação. A suíte de regressão foi executada antes da auditoria: **323 passed**.
- Nenhum código de produção foi alterado nesta auditoria. O commit local `cf79074` (correção do `PAGE_DATA.slug` em `static/disponibilidade.js`) ainda precisa de `git push` e redeploy para chegar à produção.
- Nenhum segredo real é reproduzido neste relatório.

---

## 7. Correções aplicadas em 2026-11-17

Os 9 achados foram corrigidos e cobertos por testes de regressão:

| # | Correção | Arquivos |
|---|----------|----------|
| 1 | `_can_manage_team` aplicado no vínculo/desvínculo tarefa↔escala; valida bloco e equipe antes da mutação | `main.py` |
| 2 | `slugify` vazio rejeitado com `400` no servidor e no `landing.js`; `create_workspace` devolve `None` para slug vazio | `main.py`, `database.py`, `static/landing.js` |
| 3 | Rate limit de senha agora usa `slug + IP` | `main.py` |
| 4 | Limite de 5 criações de workspace por usuário/hora | `main.py` |
| 5 | `user_email` removido do payload de apontamentos de tempo | `projects_db.py` |
| 6 | Claim exige workspace com senha e sessão válida; painel só aparece quando há senha | `main.py`, `templates/dashboard.html` |
| 7 | `/exists` devolve apenas `{"exists": bool}` | `main.py`, `static/landing.js` |
| 8 | Assunto do e-mail normalizado para uma linha | `app/services/email.py` |
| 9 | `team_id` de setor validado contra o workspace na rota e na camada de dados | `main.py`, `projects_db.py` |

Testes: `DEBUG=1 venv/bin/python -m pytest -q` → **333 passed**. Inclui novos testes de autorização da escala (membro comum 403 / líder 200), claim, slug vazio, payload de `/exists`, assunto de e-mail e `team_id` cross-workspace. O `conftest.py` agora limpa o rate limiter entre testes.

### 7.1 Criação de workspace: link editável, senha gerenciável e sucesso

Pacote de melhorias aplicado sobre a mesma base:

- **Slug unificado:** Python e JavaScript convertem `_` em `-`, removem acentos e limitam o link a 40 caracteres. Nomes de rotas (`api`, `auth`, `workspace`, `home`, `upload` etc.) são reservados.
- **Sem sufixo automático:** colisão de link deixa de gerar `-1`/`-2` e retorna `409` com mensagem para escolher outro.
- **Link editável:** o formulário mostra o link derivado do nome, permite edição e verifica disponibilidade com debounce em `/api/workspace/{slug}/exists`.
- **Senha opcional mais segura:** mínimo de 8 caracteres, confirmação no formulário e aviso claro de que sem senha qualquer pessoa com o link entra.
- **Gestão pelo criador:** `PATCH /api/workspace/{slug}/settings` (owner-only) define ou remove a senha. O dashboard ganhou o painel “Privacidade do workspace”.
- **Tela de sucesso:** após criar, o usuário vê o link final, o estado de privacidade e botões para abrir, copiar ou criar outro workspace.
- **Validação server-side:** nome até 80 caracteres, slug válido e senha mínima também são checados no backend, independentemente do JavaScript.

Testes: `DEBUG=1 venv/bin/python -m pytest -q` → **348 passed**, incluindo criação com slug explícito, link reservado, colisão `409`, senha curta, definição/remoção de senha pelo owner e bloqueio de não-owner.

**Risco residual conhecido:** trocar a senha não invalida sessões `ws_<slug>` já emitidas; elas expiram pelo TTL normal. Se for necessário revogar acesso imediatamente após a troca, incluir o hash da senha (ou um `session_version`) no token de sessão.

