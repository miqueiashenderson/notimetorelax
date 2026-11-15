---
description: Corrige um achado específico do relatório de segurança, com diff pequeno e revisável
agent: build
---

Corrija apenas o achado indicado abaixo, referenciando
`.opencode/skills/security-audit-notimetorelax/references/findings-conhecidos.md`
(ou o `SECURITY_REPORT_*.md` mais recente, se existir e for mais atual) para
os detalhes técnicos.

Regras:

- Uma correção por vez. Não aproveite para "arrumar mais coisas" no mesmo
  diff.
- Se a correção envolve mudança de assinatura de função (ex.: `remove_member`
  passando a exigir `workspace_id`), atualize todos os call sites e os testes
  em `tests/`.
- Adicione ou ajuste um teste em `tests/` que comprove a correção (ex.: para
  o IDOR, um teste que tenta deletar um membro de outro workspace e espera
  falha).
- Nunca gere, exponha ou commite um valor real de `SESSION_SECRET`,
  `GOOGLE_CLIENT_SECRET` ou `DATABASE_URL`.
- Rode `pytest -q` no final e mostre o resultado.

Achado a corrigir: $ARGUMENTS
