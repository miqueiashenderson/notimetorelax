# Roteiro completo de auditoria — NoTimeToRelax

Adaptado do OWASP ASVS às particularidades reais do projeto (FastAPI sem
framework de auth pronto, cookies HMAC caseiros, upload de PDF, OAuth Google).
Cada fase indica o que checar, como checar, e a qual achado do
`findings-conhecidos.md` ela se relaciona (quando aplicável).

## Fase 0 — Preparação

- [ ] Trabalhar em branch separada; nunca rodar testes destrutivos contra a
      instância de produção (Render/Vercel) — só contra `127.0.0.1`.
- [ ] Confirmar `.env` não está commitado (`git log --all --full-history -- .env`)
      e está no `.gitignore`.
- [ ] Subir ambiente local: `python3 -m venv venv && source venv/bin/activate
      && pip install -r requirements.txt`.
- [ ] Rodar `pytest -q` (suíte já existe em `tests/`) para ter uma baseline
      verde antes de mexer em qualquer coisa.

## Fase 1 — Arquitetura e superfície de ataque (ASVS V1)

- [ ] Mapear todas as rotas (`grep -n "@app\."  main.py`) e classificar cada
      uma por: exige Google? exige senha de workspace? é IDOR-sensível
      (recebe um ID que precisa pertencer a um dono)?
- [ ] Para cada rota que recebe `member_id`, `workspace_id` ou `user_id` na URL
      ou no corpo, verificar explicitamente se a query no banco filtra por
      **todos** os campos de posse relevantes (não só existência do registro).
      → é exatamente o padrão do achado 1 (IDOR no DELETE).
- [ ] Verificar `render.yaml`/`vercel.json`/painel do provedor: quais env vars
      são obrigatórias, quais têm default inseguro se ausentes.

## Fase 2 — Autenticação (ASVS V2)

- [ ] OAuth Google: `state` é gerado com `secrets.token_urlsafe` e comparado
      com `hmac.compare_digest` — confirmar que continua assim após qualquer
      mudança.
- [ ] Confirmar que `code`/`state` não vazam em logs (`httpx` não loga por
      padrão, mas checar se algum middleware de log foi adicionado depois).
- [ ] Senha de workspace: confirmar hashing (`pbkdf2_hmac`, 100_000 iterações)
      ainda é o mecanismo, e se não foi rebaixado sem querer. Considerar migrar
      para Argon2id se o projeto crescer.
- [ ] Testar login/logout manualmente e confirmar que `auth_logout` limpa
      corretamente o cookie `user_session` (`delete_cookie`).

## Fase 3 — Sessão e cookies (ASVS V3)

- [ ] Rodar o servidor local e inspecionar cookies (`curl -i` ou DevTools):
      `HttpOnly` presente? `SameSite` presente? `Secure` presente (esperado
      **ausente** em local, mas confirmar que existe lógica condicional para
      produção — achado 4)?
- [ ] Confirmar `SESSION_TTL` (30 dias) é aceitável para o modelo de ameaça do
      produto; se não, reduzir e/ou implementar renovação deslizante.
- [ ] Verificar truncamento do HMAC (achado 2) e o fallback de
      `SESSION_SECRET` (achado 3) — testar cenário sem a env var definida.

## Fase 4 — Controle de acesso (ASVS V4) — foco principal

- [ ] Reproduzir o IDOR do achado 1 manualmente em ambiente local (não em
      produção): criar workspace A sem senha, criar workspace B com um
      membro, e tentar deletar o membro de B autenticado só em A.
- [ ] Repetir esse raciocínio para toda rota que recebe um ID: existe alguma
      outra rota com o mesmo padrão de "checa auth do workspace da URL, mas
      não filtra a query pelo `workspace_id` correspondente"? (ex.: revisar
      `get_member`, qualquer uso futuro de `member_id` isolado).
- [ ] Confirmar que `update_own_extra_busy` continua sendo o padrão de
      referência (filtro por `workspace_id` E `owner_user_id` na mesma query)
      e replicar esse padrão nas correções.

## Fase 5 — Testes dinâmicos manuais (com servidor local rodando)

```bash
# Headers de segurança (achado 8) — hoje deve faltar quase tudo:
curl -sI http://127.0.0.1:8000/ | grep -iE "content-security-policy|x-frame|x-content-type|strict-transport"

# Vazamento de erro (achado 7) — force um erro de banco (ex. DATABASE_URL inválida)
# e confirme se a resposta expõe detalhes internos:
curl -s http://127.0.0.1:8000/api/workspace/algum-slug/members

# Enumeração de workspace (achado 10):
curl -s http://127.0.0.1:8000/api/workspace/slug-que-nao-existe/exists
curl -s http://127.0.0.1:8000/api/workspace/slug-que-existe/exists

# IDOR de remoção de membro (achado 1) — reproduzir em ambiente local/dados de teste:
curl -s -X POST http://127.0.0.1:8000/api/workspace \
  -d "name=Workspace-Teste-Atacante"
# pegue o slug retornado, depois:
curl -s -X DELETE http://127.0.0.1:8000/api/workspace/<slug-atacante>/members/<id-de-outro-workspace>
```

- [ ] Testar upload de um PDF grande/malformado (dentro do limite de 10 MB,
      mas com muitas páginas) e observar tempo de resposta e uso de memória
      (achado 11).
- [ ] Testar múltiplas tentativas seguidas de senha errada em
      `/api/workspace/{slug}/auth` e confirmar ausência de rate limit
      (achado 6).

## Fase 6 — Configuração e segredos (ASVS V14)

- [ ] Conferir no provedor de deploy (Render/Vercel) que `SESSION_SECRET`,
      `GOOGLE_CLIENT_SECRET`, `DATABASE_URL` estão definidos e não aparecem em
      nenhum log de build.
- [ ] Rodar a varredura de segredos do `scripts/security_scan.sh` no histórico
      completo do git, não só no working tree.

## Fase 7 — Dependências e supply chain

- [ ] `pip-audit -r requirements.txt` (script já faz isso).
- [ ] Checar CVEs recentes especificamente para `pypdf` (parsing de arquivo
      não confiável é a maior superfície de ataque de terceiros do projeto).

## Fase 8 — Relatório final

Gerar `SECURITY_REPORT_<data>.md` com:

1. Resumo executivo (1 parágrafo, para quem não vai ler os detalhes).
2. Tabela de achados: `# | Severidade | CWE | Arquivo:linha | Descrição curta`.
3. Detalhamento por achado (descrição, impacto, PoC quando aplicável,
   recomendação, esforço estimado de correção).
4. Plano de remediação priorizado (o que corrigir primeiro e por quê — o
   achado 1 é sempre primeiro, é destruição de dado de terceiro).
5. Observação LGPD (achado 14) separada do restante, já que é uma decisão de
   produto e não um bug.
