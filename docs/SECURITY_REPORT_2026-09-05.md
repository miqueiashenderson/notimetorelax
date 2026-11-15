# Relatório de Auditoria de Segurança — NoTimeToRelax

Data: 2026-09-05
Escopo: `main.py`, `database.py`, `extractor.py`, `templates/`, `requirements.txt`, `vercel.json`, `.env` (local).
Método: `scripts/security_scan.sh` (pip-audit/bandit/ruff/gitleaks/semgrep — nenhum instalado, só o fallback de segredos rodou), revisão manual guiada por `references/findings-conhecidos.md` e `references/checklist-asvs.md`, e testes dinâmicos manuais **exclusivamente contra `127.0.0.1:8765`** (nunca contra produção).

Estados de verificação: ✅ confirmado no código atual (não corrigido), 🔴 confirmado dinamicamente em ambiente local, ⚠️ parcialmente mitigado no código atual.

---

## 1. Resumo executivo

O NoTimeToRelax processa dados pessoais de estudantes (nome, curso, horário de aula via SIGAA) e tem **um achado Crítico ativo e explorável**: um IDOR em `DELETE /api/workspace/{slug}/members/{member_id}` que permite apagar membros de **qualquer** workspace autenticando-se em qualquer outro workspace sem senha — reproduzido em ambiente local sem nenhum login. Além dele, a auditoria confirmou os 14 achados do baseline e encontrou **3 achados novos relevantes**: injeção de HTML persistida no nome de membro (renderizado via `innerHTML` no dashboard, com santização/redirecionamento explorável), ausência de validação de tipo do campo `busy` (um único POST envenena o workspace inteiro, derrubando dashboard/API/CSV) e dependências com CVEs de DoS publicadas (`pypdf 4.2.0` e `python-multipart 0.0.12`) alcançáveis sem autenticação. As sessões são cookies HMAC caseiros com assinatura truncada para 64 bits e `SESSION_SECRET` com fallback silencioso — padrões que devem ser corrigidos em produção.

---

## 2. Tabela de achados

| # | Severidade | CWE | Arquivo:linha | Descrição curta |
|---|-----------|-----|---------------|-----------------|
| 1 | Crítico | CWE-639 / 862 | `main.py:543-555`, `database.py:373-380` | IDOR no DELETE de membro — remove membro de outro workspace sem checar posse 🔴 |
| 15 | Alto | CWE-79 / 80 | `main.py:454,507`; `templates/dashboard.html:679,734-735,737,915-916,953-956`; `templates/upload.html:322` | Injeção de HTML persistida em nome de membro renderizado via `innerHTML` 🔴 |
| 18 | Alto | CWE-400 / 789 | `requirements.txt:3,6` | `pypdf 4.2.0` e `python-multipart 0.0.12` com CVEs de DoS publicadas, alcançáveis sem auth |
| 2 | Alto | CWE-347 | `main.py:41,51,66,76,100` | Assinatura HMAC de sessão truncada para 64 bits |
| 3 | Alto | CWE-798 / 209 | `main.py:20` | `SESSION_SECRET` sem fallback seguro em produção (segredo trocado por processo) |
| 7 | Médio | CWE-209 / 79 | `main.py:133-150`, `database.py:39` | Vazamento de detalhes de exceção interna ao cliente (JSON e HTML sem escaping) 🔴 |
| 16 | Médio | CWE-20 / 770 | `main.py:498-510`; `database.py:131-132,141` | `busy` sem validação de tipo — um POST envenena o workspace inteiro (500 em dashboard/API/CSV) 🔴 |
| 4 | Médio | CWE-614 | `main.py:193,194,253-256,345-348,482-485` | Cookies de sessão sem `Secure=True` 🔴 |
| 6 | Médio | CWE-307 | `main.py:467-486` | Sem rate limit / lockout em senha de workspace 🔴 (5 tentativas sem bloqueio) |
| 5 | Médio | CWE-208 | `database.py:164-169` | Comparação de senha não constante |
| 8 | Médio | CWE-693 | `main.py` (ausência) | Sem cabeçalhos de segurança HTTP (CSP, X-Frame-Options, HSTS, etc.) 🔴 |
| 9 | Baixo | CWE-352 | `main.py` (todos POST/PATCH/DELETE) | Sem token CSRF explícito (mitigado parcialmente por `samesite=lax`) |
| 10 | Baixo | CWE-200 | `main.py:352-362` | Enumeração de workspaces (existência + `has_password`) 🔴 |
| 11 | Baixo→Alto | CWE-400 | `main.py:418-464`; `extractor.py:39-76` | DoS via PDF: sem limite de páginas/timeout; elevado por CVEs do `pypdf` (ver #18) |
| 12 | Baixo | CWE-1357 | `requirements.txt`; ausência de `.github/` | Sem auditoria automatizada de dependências no CI |
| 17 | Médio | CWE-1236 | `main.py:388-406` | CSV injection via nome de membro iniciando com `=`/`+`/`-`/`@` 🔴 |
| 13 | Baixo | CWE-601 / 16 | `main.py:111-115` | `redirect_uri` do Google derivado de `Host` quando não configurado |
| 14 | Informativo | LGPD | `main.py:269-290,365-375` | Dados pessoais de membros expostos sem senha (decisão de produto) |
| 19 | Informativo | CWE-312 | `.env` (gitignored) | Segredos reais (Supabase, Google OAuth, SESSION_SECRET) em arquivo local — não versionado |

---

## 3. Detalhamento por achado

### A. Confirmados do baseline (`findings-conhecidos.md`) — todos seguem procedendo

#### A1. [CRÍTICO] IDOR em `DELETE /api/workspace/{slug}/members/{member_id}` — CWE-639/862
- **Local:** `main.py:543-555` (`api_remove_member`) e `database.py:373-380` (`remove_member`).
- **Descrição:** a rota valida auth do workspace da URL (`_require_auth(request, ws)`, `main.py:550`), mas `remove_member(member_id)` apaga filtrando **só por `id`**, sem `workspace_id`. O próprio código mostra o padrão correto em `update_own_extra_busy` (`database.py:280-296`): `WHERE id AND workspace_id AND user_id`.
- **PoC local:** 1) `POST /api/workspace` cria workspace «Atacante» sem senha; 2) membro `id=1` criado no workspace «Turma Vítima» (com senha); 3) `DELETE /api/workspace/atacante/members/1` **sem nenhum cookie** → `HTTP 200`, membro de «Turma Vítima» apagado.
- **Recomendação:** `remove_member(member_id, workspace_id)` com `filter_by(id=..., workspace_id=...)`; passar `ws.id`. Teste em `tests/` ("não remove membro de outro workspace"). Esforço: pequeno.

#### A2. [ALTO] HMAC de sessão truncado para 64 bits — CWE-347
- `main.py:41,51,66,76,100` usam `hexdigest()[:16]` (8 bytes). Não é explorável hoje, mas reduz a margem contra forjamento se `SESSION_SECRET` vazar parcialmente. Usar digest completo ou `[:32]`.

#### A3. [ALTO] `SESSION_SECRET` sem fallback seguro — CWE-798/209
- `main.py:20`: `os.environ.get("SESSION_SECRET") or secrets.token_hex(32)`. Em Vercel/instâncias múltiplas, segredo muda por invocação → sessões quebram e a config errada fica mascarada. Falhar no startup (ou logar erro alto) fora de modo dev explícito.

#### A4. [MÉDIO] Cookies sem `secure=True` — CWE-614
- `set_cookie` em `main.py:193,194,253-256,345-348,482-485`; nenhum define `secure`. **Confirmado dinamicamente:** `Set-Cookie: ws_audit-alvo-1=...; HttpOnly; Max-Age=2592000; Path=/; SameSite=lax` (sem `Secure`).
- Recomendação: `secure=not DEBUG` (ou detectar `request.url.scheme == "https"`).

#### A5. [MÉDIO] `check_password` não constante — CWE-208
- `database.py:167` usa `h == ...` em vez de `hmac.compare_digest`. Impacto prático baixo (PBKDF2 já lento); corrigir por consistência.

#### A6. [MÉDIO] Sem rate limit / lockout — CWE-307
- `main.py:467-486` (auth de workspace) e fluxo OAuth. **Confirmado dinamicamente:** 5 requisições seguidas com senha errada → todas `HTTP 401`, sem atraso/bloqueio. Recomendação: `slowapi` + atraso progressivo/bloqueio por slug+IP.

#### A7. [MÉDIO] Vazamento de exceção interna — CWE-209/79
- `main.py:146-150` devolve `Erro interno: {type(e).__name__}: {e}` em JSON; `main.py:133-145` injeta `str(e)` no HTML sem escaping (`main.py:142`). **Confirmado dinamicamente:** `{"erro":"Erro interno: TypeError: unsupported operand type(s) for +: 'dict' and 'list'"}`. Logar (`logging.exception`) e devolver mensagem genérica.

#### A8. [MÉDIO] Ausência de headers de segurança — CWE-693
- **Confirmado dinamicamente:** `curl -sI http://127.0.0.1:8765/` não retorna `Content-Security-Policy`, `X-Frame-Options`, `X-Content-Type-Options`, `Strict-Transport-Security` nem `Referrer-Policy`.

#### A9. [BAIXO] Sem CSRF explícito — CWE-352
- Mitigado por `samesite="lax"` nos cookies de sessão. Considerar `samesite="strict"` ou token de dupla submissão para mutações essenciais.

#### A10. [BAIXO] Enumeração de workspaces — CWE-200
- `main.py:352-362` (`/api/workspace/{slug}/exists`). **Confirmado:** retorna `exists`, `slug`, `name`, `has_password` sem auth e sem rate limit. Rate limit no endpoint.

#### A11. [BAIXO] DoS via PDF — CWE-400
- `main.py:418-464`: limite de 10 MB, mas sem limite de páginas e sem timeout; o parsing roda no event loop async (bloqueia o servidor). Elevado para **Alto** por causa das CVEs do `pypdf` (ver #18). Recomendação: limitar páginas, rodar extração com timeout, atualizar `pypdf`.

#### A12. [BAIXO] Sem auditoria de dependências no CI — CWE-1357
- Nenhum `.github/` no repo; `requirements.txt` com pins fixos. Adicionar `pip-audit` / Dependabot.

#### A13. [BAIXO] `redirect_uri` dinâmico — CWE-601/16
- `main.py:111-115`: derivado de `request.base_url` quando `GOOGLE_REDIRECT_URI` ausente. Risco prático baixo (Google valida o cadastro), mas fixar em produção e validar `Host`.

#### A14. [INFORMATIVO] LGPD — dados pessoais sem senha
- Por design, workspace sem senha expõe nome/curso/horários a qualquer pessoa com o slug. Decisão consciente a comunicar aos usuários; considerar minimização de dados exibidos.

### B. Novos

#### B15. [ALTO] Injeção de HTML persistida no nome de membro — CWE-79/80
- **Local:** nomes gravados sem sanitarização HTML em `main.py:454` (upload) e `main.py:507` (`api_add_member`, com `title_case` apenas); renderizados no `dashboard.html` via `innerHTML` com `m.name` nas linhas `679, 734-735, 737, 818-834, 915-916, 953-956` (dados entram por `tojson`, `dashboard.html:636`); também `upload.html:322` (`aviso.innerHTML` com `pdfName`).
- **PoC local:** `POST /api/workspace/{w}/members` com `nome = "<meta http-equiv=refresh content=0;url=https://evil.example>"` → armazenado como `<meta Http-equiv=refresh Content=0;url=https://evil.example>` (estrutura preservada; atributos HTML são case-insensitive) e `GET /api/workspace/{w}/members` confirma o valor cru no banco. No dashboard, o `innerHTML` cria o elemento → **redirect silencioso** de todos os visitantes do workspace para site do atacante; `<iframe src=data:text/html,<script>...` também é aceito. O `title_case` degrada (mas não elimina) execução direta de JS no mesmo domínio (capitaliza identificadores); o impacto prático é phishing/redirecionamento/adulteração de página.
- **Recomendação:** (1) sanitizar/validar nome server-side (tamanho máx., charset) antes de gravar; (2) no cliente, renderizar `m.name` com `textContent`/`createTextNode` em vez de `innerHTML`. Esforço: pequeno-médio.

#### B16. [MÉDIO] Validar tipo/intervalo de `busy` em `POST /api/workspace/{slug}/members` — CWE-20/770
- **Local:** `main.py:501` (`busy = body.get("busy", [])`, sem validação de tipo nem de itens); `database.py:131-132` (`get_all_busy` soma `list + list`) e `database.py:141` (`to_dict`).
- **PoC local:** `POST .../members` com `"busy":{"chave":"valor"}` → membro é **gravado**, mas o próprio POST retorna 500 e daí em diante `GET members`, `GET export.csv` e o dashboard **devolvem 500 para o workspace inteiro** (todo membro vira veneno). Um único request (sem auth quando o workspace não tem senha e o Google não está configurado) derruba a disponibilidade do workspace e ainda vaza o `TypeError` (#7).
- **Recomendação:** validar `busy`/`extra_busy` como lista de pares `[int,int]` dentro de faixas (dia 0-6, slot 0-13) antes de gravar; rejeitar com 400 em caso contrário. Esforço: pequeno.

#### B17. [MÉDIO] CSV injection no export — CWE-1236
- **Local:** `main.py:388-406` (nomes concatenados em células do CSV sem neutralizar `=+-@`).
- **PoC local:** membro com nome `=HYPERLINK("http://evil.example")` → célula do CSV gerado contém exatamente `=hyperlink("http://evil.example")`; ao abrir no Excel/LibreOffice pode executar fórmula.
- **Recomendação:** prefixar células que começam com `= + - @` com `'` (ou aspas duplas) ou escapar com `\t`. Esforço: pequeno.

#### B18. [ALTO] Dependências com CVEs de DoS publicadas
- **`pypdf==4.2.0`** (`requirements.txt:6`) é afetado por CVEs de DoS (exaustão de RAM/tempo) publicadas em 2026, todas corrigidas em versões recentes: `CVE-2026-41312` (FlateDecode predictor → RAM), `CVE-2026-41313` (trailer `/Size` → longos tempos), `CVE-2026-41314` (dimensões de imagem → RAM), `CVE-2026-57204` (stream sem `/Length` → RAM); fixes em 6.10.2/6.13.3+, e outras listadas para versões até 6.15.0. O app parseia PDFs de origem não confiável (upload) alcançável sem auth em workspace sem senha e **no event loop async** (`main.py:442`).
- **`python-multipart==0.0.12`** (`requirements.txt:3`) é afetado por `CVE-2024-53981` (fix em 0.0.18): request multipart com dados antes do primeiro boundary trava o event loop (CPU alta) — alcançável em `POST /api/workspace` (multipart, sem auth) e upload.
- **Recomendação:** atualizar `pypdf` (≥6.10.2 de preferência mais recente) e `python-multipart` (≥0.0.18), e rodar `pip-audit` no CI. Esforço: pequeno.

#### B19. [INFORMATIVO] Segredos reais em `.env` local — CWE-312
- `.env` contém `DATABASE_URL` (Supabase), `GOOGLE_CLIENT_SECRET` e `SESSION_SECRET` reais. **Verificado:** arquivo está no `.gitignore` e **não existe no histórico do git** (`git log --all --full-history -- .env` vazio). Valores não são reproduzidos neste relatório. Recomendações: (a) não usar credenciais de produção em dev local (usar SQLite em dev); (b) rotacionar se houver chance de ter sido compartilhado; (c) garantir `SESSION_SECRET`/`GOOGLE_CLIENT_SECRET` distintos por ambiente.

---

## 4. Plano de remediação priorizado

1. **A1 — IDOR no DELETE (Crítico).** Primeiro: destruição de dado de terceiro reproduzível no estado atual. Correção pequena e o padrão correto já existe em `update_own_extra_busy`. Adicionar teste.
2. **B15 — Injeção de HTML persistida.** Alto, atinge todos os visitantes de um workspace. Validar nome server-side + eliminar `innerHTML` com dados de membro.
3. **B18 — Dependências com CVE (Alto).** Atualizar `pypdf` e `python-multipart`; adicionar `pip-audit` no CI.
4. **A3 + A2 — Sessão:** exigir `SESSION_SECRET` em produção e parar de truncar o HMAC (defesa em profundidade sobre a base de auth inteira).
5. **B16 — Validação de `busy`:** evita envenenamento do workspace (DoS de integridade).
6. **A7 — Erros:** não expor `str(e)` ao cliente.
7. **A4 + A8 — Cookies `secure` e headers de segurança** (barato e cobre a camada de transporte).
8. **A6 — Rate limit** em auth de workspace e `/exists`.
9. **A5 — `hmac.compare_digest`** em `check_password`.
10. **B17 — Neutralizar fórmulas no CSV.**
11. **A9/A10/A11/A13 — CSRF (strict), rate limit em `/exists`, limites de PDF (páginas/timeout), `GOOGLE_REDIRECT_URI` fixa.**
12. **A12 — CI com auditoria de dependências.**
13. **A14/A19 — Decisões LGPD e de segredos** — separadas, são de produto/config.

## 5. Observação LGPD

Workspaces sem senha expõem nome, curso e horário de aulas de estudantes a qualquer pessoa com o slug (item A14). É uma decisão de produto, não um bug técnico, mas deve ser comunicada claramente na UI ("workspace sem senha é público") e vale considerar minimizar os dados exibidos (ex.: ocultar curso completo).

---

### Notas de execução
- Ferramentas automatizadas (`pip-audit`, `bandit`, `ruff`, `gitleaks`, `semgrep`) **não estão instaladas**; apenas o fallback de segredos do `scripts/security_scan.sh` rodou. A checagem de CVEs foi feita manualmente (seção B18).
- Nenhuma correção foi aplicada. Testes dinâmicos rodaram apenas em `127.0.0.1:8765`, com `DATABASE_URL`/`GOOGLE_*` neutros (SQLite local). O banco SQLite local usado nos testes foi inspecionado e restaurado ao estado anterior (workspaces pré-existentes `projeto-x` e `teste-vercel` intactos).
- Baseline de testes: `pytest -q` → **103 passed** (verde) antes e depois da auditoria.