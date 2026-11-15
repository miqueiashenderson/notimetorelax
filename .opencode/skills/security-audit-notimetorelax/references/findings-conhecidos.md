# Achados conhecidos — baseline

Snapshot auditado: clone raso de `main` de
`https://github.com/miqueiashenderson/notimetorelax`, análise manual de
`main.py`, `database.py`, `extractor.py`, `requirements.txt`, `vercel.json`.
**Números de linha podem ter mudado** — reconfirme com `grep -n` antes de
citar no relatório final. Reconfirme também se cada item já foi corrigido.

---

## 1. [CRÍTICO] IDOR em `DELETE /api/workspace/{slug}/members/{member_id}`

- **CWE:** 639 (Authorization Bypass Through User-Controlled Key) / 862
  (Missing Authorization)
- **Local:** `main.py`, função `api_remove_member` (rota
  `DELETE /api/workspace/{slug}/members/{member_id}`); `database.py`, função
  `remove_member(member_id)`.
- **Descrição:** a rota valida se o chamador está autenticado no *workspace da
  URL* (`slug`), mas a função `remove_member` apaga o `Member` filtrando
  apenas por `id`, sem checar se esse `member_id` pertence a `workspace_id`
  do `ws` resolvido. Comparar com `update_own_extra_busy`, que faz o UPDATE
  corretamente com `WHERE id = :mid AND workspace_id = :wid AND
  user_id = :uid` — o padrão certo existe no próprio código, só não foi
  replicado no DELETE.
- **Exploração:** 1) criar um workspace próprio sem senha
  (`POST /api/workspace`, que fica com `_require_auth` sempre `True`);
  2) chamar `DELETE /api/workspace/<meu-slug>/members/<id>` iterando `id`
  (inteiro sequencial, fácil de adivinhar) — apaga membros de **qualquer**
  outro workspace, mesmo protegido por senha.
- **Impacto:** destruição de dados de terceiros (disponibilidade/integridade),
  sem relação de posse nenhuma. Se `GOOGLE_CLIENT_ID` não estiver configurado,
  nem exige login Google.
- **Correção sugerida:** mudar `remove_member(member_id)` para
  `remove_member(member_id, workspace_id)` e filtrar
  `filter_by(id=member_id, workspace_id=workspace_id)`; atualizar a chamada em
  `api_remove_member` para passar `ws.id`. Adicionar teste em
  `tests/test_database.py` cobrindo "não remove membro de outro workspace".

---

## 2. [ALTO] Assinatura HMAC de sessão truncada para 64 bits

- **Local:** `main.py`, `_make_session_token`, `_check_session`,
  `_make_user_session_token`, `_get_current_user`, `_current_user_id` — todos
  usam `hmac.new(...).hexdigest()[:16]` (16 hex chars = 8 bytes = 64 bits).
- **Descrição:** truncar o HMAC-SHA256 para 64 bits reduz bastante a margem de
  segurança contra forjamento offline, especialmente se `SESSION_SECRET`
  algum dia vazar parcialmente ou for fraco (ver achado 3). Não é
  imediatamente explorável hoje (força bruta de 64 bits ainda é cara), mas não
  segue prática recomendada (mínimo 128 bits).
- **Correção sugerida:** usar o hexdigest completo (64 chars) ou no mínimo
  `[:32]`.

## 3. [ALTO] `SESSION_SECRET` sem fallback seguro em produção

- **Local:** `main.py`, linha `SESSION_SECRET = os.environ.get("SESSION_SECRET")
  or secrets.token_hex(32)`.
- **Descrição:** se a variável de ambiente não estiver definida, cada processo
  gera um segredo novo em memória. Em ambiente serverless (Vercel) ou com
  múltiplas instâncias, isso quebra sessões de forma imprevisível entre
  invocações/instâncias, e mascara silenciosamente uma configuração de
  produção incorreta (o app "funciona" mas a segurança da sessão degrada).
- **Correção sugerida:** falhar o startup (ou logar erro alto) se
  `SESSION_SECRET` não estiver definido fora de um modo `DEBUG`/dev explícito.

## 4. [MÉDIO] Cookies sem `secure=True`

- **Local:** `main.py`, todos os `resp.set_cookie(...)` (`oauth_state`,
  `oauth_next`, `user_session`, `ws_{slug}` — ~5 ocorrências).
- **Descrição:** nenhum cookie define `secure=True`. Em produção atrás de
  HTTPS (Render/Vercel), isso deveria ser condicional a `secure=True` sempre
  que o app não estiver em `localhost`.
- **Correção sugerida:** adicionar `secure=not DEBUG` (ou detectar
  `request.url.scheme == "https"`) em todos os `set_cookie`.

## 5. [MÉDIO] Comparação de senha do workspace não é de tempo constante

- **Local:** `database.py`, `check_password` — usa `h == hashlib.pbkdf2_hmac(...).hex()`
  com `==` puro, enquanto o resto do código usa `hmac.compare_digest`
  consistentemente para tokens.
- **Descrição:** inconsistência de padrão; risco de side-channel de timing é
  baixo na prática (PBKDF2 já é lento), mas vale corrigir por defesa em
  profundidade e por consistência com o restante do código.
- **Correção sugerida:** trocar por `hmac.compare_digest(h, calculado)`.

## 6. [MÉDIO] Sem rate limiting / lockout em autenticação

- **Local:** `main.py`, `/api/workspace/{slug}/auth` (senha do workspace) e
  fluxo `/auth/google/*`.
- **Descrição:** nenhuma limitação de tentativas por IP/slug. Senhas de
  workspace tendem a ser fracas (times escolhem senhas simples), então força
  bruta online é viável sem mitigação nenhuma.
- **Correção sugerida:** rate limiting (ex. `slowapi`) + atraso progressivo ou
  bloqueio temporário por slug+IP.

## 7. [MÉDIO] Vazamento de detalhes de exceção interna ao cliente

- **Local:** `main.py`, middleware `ensure_db` — retorna
  `{"erro": f"Erro interno: {type(e).__name__}: {e}"}` em JSON, e injeta
  `str(e)` cru dentro de HTML (`f"<p>{msg}</p>"`) sem escaping, para rotas
  fora de `/api`.
- **Descrição:** duas questões: (a) vazamento de informação — mensagens de
  exceção do SQLAlchemy podem conter fragmentos de configuração/DSN; (b)
  possível XSS refletido se alguma mensagem de exceção algum dia carregar
  conteúdo influenciável por input do usuário sem sanitização, já que é
  interpolado direto no HTML sem passar pelo Jinja2 (que autoescapa por
  padrão).
- **Correção sugerida:** nunca expor `str(e)` cru; logar internamente
  (`logging.exception`) e devolver mensagem genérica ao cliente.

## 8. [MÉDIO] Ausência de cabeçalhos de segurança HTTP

- **Local:** `main.py` — nenhum middleware de headers (`X-Frame-Options`,
  `X-Content-Type-Options`, `Content-Security-Policy`,
  `Strict-Transport-Security`, `Referrer-Policy`).
- **Correção sugerida:** middleware simples adicionando esses headers em toda
  resposta (ou lib tipo `secure`).

## 9. [BAIXO] Sem defesa CSRF explícita

- **Local:** todos os endpoints `POST`/`PATCH`/`DELETE` em `main.py`.
- **Descrição:** mitigado parcialmente por `samesite="lax"` nos cookies (que
  bloqueia a maioria dos POSTs cross-site via fetch/form), mas não há token
  CSRF de dupla submissão como defesa em profundidade.
- **Correção sugerida:** considerar `samesite="strict"` onde a UX permitir, ou
  implementar CSRF token para o essencial (criação/remoção de dados).

## 10. [BAIXO] Enumeração de workspaces

- **Local:** `main.py`, `GET /api/workspace/{slug}/exists`.
- **Descrição:** sem rate limit, permite descobrir slugs válidos e se têm
  senha, viabilizando reconhecimento antes de um ataque de força bruta
  (achado 6).
- **Correção sugerida:** rate limit no endpoint.

## 11. [BAIXO] DoS via upload de PDF malicioso

- **Local:** `main.py`, `api_upload`; `extractor.py`, todo o parsing via
  `pypdf`.
- **Descrição:** há limite de 10 MB no tamanho do arquivo, mas nenhum limite
  de nº de páginas nem timeout na extração — um PDF manipulado (muitas
  páginas, streams comprimidos hostis) pode consumir CPU/memória
  desproporcional.
- **Correção sugerida:** limitar nº de páginas processadas, rodar a extração
  com timeout (ex. processo separado ou `signal.alarm` fora do event loop
  async), manter `pypdf` sempre atualizado.

## 12. [BAIXO] Sem auditoria automatizada de dependências no CI

- **Local:** `requirements.txt` — versões fixas, mas nenhuma pipeline de
  `pip-audit`/Dependabot visível no repositório clonado.
- **Correção sugerida:** adicionar `pip-audit` (ou Dependabot) ao CI.

## 13. [BAIXO] `redirect_uri` do Google dinâmico via `request.base_url`

- **Local:** `main.py`, `_google_redirect_uri`.
- **Descrição:** quando `GOOGLE_REDIRECT_URI` não está setado, o valor é
  derivado do `Host` visto pela aplicação. Atrás de proxy mal configurado
  (sem validação de `Host`/`X-Forwarded-Host`), isso pode gerar um
  `redirect_uri` inesperado — o risco prático é baixo porque o Google só
  aceita `redirect_uri`s cadastrados exatamente no console OAuth, mas é
  melhor prática fixar a variável em produção (o próprio README já recomenda
  isso).
- **Correção sugerida:** exigir `GOOGLE_REDIRECT_URI` explícito em produção;
  validar/whitelistar `Host` no proxy.

## 14. [INFORMATIVO] Dados pessoais de membros expostos sem senha (LGPD)

- **Descrição:** por design, um workspace sem senha expõe nome, curso e
  horário de aula de todos os membros a qualquer um com o link/slug. Isso é
  dado pessoal de estudante (LGPD, já que o projeto roda no Brasil/UFCG). Não
  é uma falha técnica, mas deve ser uma decisão consciente e comunicada aos
  usuários (ex. aviso "workspace sem senha é público"), e vale considerar
  minimização de dados exibidos (ex. não expor curso completo por padrão).
