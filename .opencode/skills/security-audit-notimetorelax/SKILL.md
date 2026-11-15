---
name: security-audit-notimetorelax
description: Auditoria de segurança do repositório NoTimeToRelax (FastAPI + SQLAlchemy + Jinja2 + OAuth Google + upload/parsing de PDF, deploy Render/Vercel). Use sempre que o usuário pedir para auditar, revisar segurança, "hardenizar", procurar vulnerabilidades, preparar para produção, ou investigar um incidente neste projeto.
license: MIT
---

# Auditoria de segurança — NoTimeToRelax

Você é responsável por conduzir (ou continuar) uma auditoria de segurança séria
neste repositório. Não é um exercício acadêmico: já existe pelo menos um achado
crítico confirmado (IDOR em `DELETE /api/workspace/{slug}/members/{member_id}`,
ver `references/findings-conhecidos.md`). Trate o projeto como se fosse para
produção real, porque ele lida com dados de estudantes (nome, curso, horário de
aula) via SIGAA/UFCG.

## Stack e superfície de ataque

- Backend: FastAPI (`main.py`), sem middleware de segurança (CORS/headers) hoje.
- Sessão: cookies HMAC caseiros (`ws_{slug}`, `user_session`) — não é JWT nem
  lib de sessão testada, então trate qualquer código de auth em `main.py` como
  "escrito à mão" e revise com mais rigor do que revisaria uma lib madura.
- Persistência: SQLAlchemy (SQLite local ou Postgres via `DATABASE_URL`,
  tipicamente Supabase). ORM + `text()` parametrizado — SQLi não é a prioridade
  aqui, controle de acesso (IDOR) é.
- Autenticação externa: OAuth 2.0 Google (`/auth/google/*`).
- Entrada não confiável mais perigosa: upload de PDF (`extractor.py`, via
  `pypdf`), processado antes de qualquer autenticação forte se o workspace não
  tiver senha.
- Deploy: Render (`render.yaml`, não versionado neste snapshot) ou Vercel
  (`vercel.json`) — variáveis de ambiente sensíveis (`SESSION_SECRET`,
  `GOOGLE_CLIENT_SECRET`, `DATABASE_URL`) vivem só no provedor.

## Metodologia (siga nesta ordem)

1. **Recon rápido** — rode `git log -5 --oneline`, `git diff` contra o que está
   descrito em `references/findings-conhecidos.md` para saber se o código já
   mudou desde o baseline. Números de linha citados podem estar desatualizados;
   reconfirme com `grep -n` antes de reportar.
2. **Scan automatizado** — execute `bash scripts/security_scan.sh`. Ele roda
   `pip-audit`, `bandit`, `ruff --select S` e uma varredura de segredos, cada
   um pulado com aviso se a ferramenta não estiver instalada (não instale nada
   sem avisar o usuário antes, e nunca instale globalmente sem `--user` ou
   venv).
3. **Revisão manual guiada** — abra
   `references/findings-conhecidos.md` e confirme, um a um, se cada achado
   ainda procede no código atual. Priorize por severidade. Este arquivo é o
   ponto de partida, não a lista final: procure ativamente por problemas novos
   nos mesmos padrões (autorização por `workspace_id`/`user_id`, cookies,
   tratamento de erro, validação de entrada).
4. **Checklist completo (ASVS adaptado)** — para uma passada completa e
   estruturada por camada (arquitetura, autenticação, sessão, controle de
   acesso, validação, tratamento de erro, comunicação, arquivos, config), use
   `references/checklist-asvs.md`. Isso é o "roteiro" propriamente dito.
5. **Validação dinâmica manual** — quando fizer sentido (servidor local
   rodando), valide achados com requisições reais (curl/httpx), não só leitura
   de código. Exemplos de comandos estão em `checklist-asvs.md`, Fase 5.
6. **Relatório** — gere `SECURITY_REPORT_<data>.md` na raiz do projeto com:
   tabela de achados (severidade, CWE, arquivo:linha, descrição, PoC quando
   aplicável, recomendação), e um plano de remediação priorizado no fim.
7. **Correção** — só edite código de correção depois de o usuário aprovar
   quais achados corrigir. Cada correção = um diff pequeno e revisável, nunca
   um "hardening geral" de uma vez só. Nunca commite segredos, nunca gere ou
   exponha um `SESSION_SECRET`/`GOOGLE_CLIENT_SECRET` real em texto, e nunca
   apague ou sobrescreva dados do banco durante a auditoria.

## Regras não-negociáveis

- Nunca execute testes de força bruta, DoS ou scans contra a instância de
  produção real do projeto (Render/Vercel) — toda validação dinâmica é contra
  `127.0.0.1` local.
- Nunca invente um achado sem apontar arquivo:linha real. Se não tiver certeza,
  marque como "a confirmar" em vez de reportar como fato.
- Classifique severidade com critério (Crítico = perda/vazamento de dados de
  terceiros ou bypass total de auth; Alto = compromete confidencialidade ou
  integridade de forma significativa mas com pré-condição; Médio = enfraquece
  defesa em profundidade; Baixo = boas práticas; Informativo = observação, ex.
  LGPD).
- Sempre escreva o relatório final em português.
