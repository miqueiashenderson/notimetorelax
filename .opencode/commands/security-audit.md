---
description: Roda a auditoria de segurança completa do NoTimeToRelax e gera um relatório
agent: build
---

Use a skill `security-audit-notimetorelax` para conduzir uma auditoria de
segurança completa deste repositório.

Passos obrigatórios, nesta ordem:

1. Rode `bash scripts/security_scan.sh` (na raiz do repo) e leia toda a saída.
2. Abra `.opencode/skills/security-audit-notimetorelax/references/findings-conhecidos.md`
   e confirme, um por um, se cada achado ainda procede no código atual — os
   números de linha podem ter mudado, reconfirme com `grep -n`.
3. Siga o roteiro completo em
   `.opencode/skills/security-audit-notimetorelax/references/checklist-asvs.md`,
   fase por fase, incluindo os testes dinâmicos manuais da Fase 5 (contra
   `127.0.0.1`, nunca contra produção).
4. Procure ativamente por achados novos que sigam os mesmos padrões de risco
   (autorização por `workspace_id`/`user_id`, cookies, tratamento de erro,
   validação de entrada em uploads) — a lista conhecida é o piso, não o teto.
5. Gere `SECURITY_REPORT_<data-de-hoje>.md` na raiz do projeto, seguindo o
   formato da Fase 8 do roteiro.
6. **Não corrija nada ainda.** Termine listando os achados por severidade e
   perguntando ao usuário quais quer corrigir agora.

Argumentos extras do usuário (se houver, priorize-os): $ARGUMENTS
