# NoTimeToRelax — Plano de Finalização (PLANO2)

Revisão de **2026-11-24**. Este documento complementa o `docs/PLANO.md` (que data de 2026-11-11 e está parcialmente desatualizado) e registra o que falta para considerar o site pronto para uso/produção.

## 1. Contexto

Estado atual da árvore de trabalho:

- **5 commits locais ainda não enviados** ao `origin/main`:
  - `9cede49` — gráficos no Início e na aba Métricas (SVG/CSS puro)
  - `b05c686` — tendência, prazos, WIP, esforço e etiquetas nos dashboards
  - `4b08b61` — datas em DD/MM/AAAA e painéis reorganizados
  - `76b2e23` — grade de disponibilidade com cabeçalho e horário fixos
  - `94bad01` — remoção do botão "Gerenciar" duplicado
- **369 testes passando**; `node --check` e `py_compile` limpos.
- Início e Métricas reformulados; card de Prioridades refeito; estatística de conclusão duplicada removida do cabeçalho.
- Grade de disponibilidade com `position: sticky` no cabeçalho e na coluna de horário, destaque de fim de semana e legenda reorganizada.
- Nomenclatura adotada: **Workspace > Área > Projeto > Tarefa**, **Pessoas do projeto**, **Equipes de escala**.

Legenda: `[ ]` a fazer · `[x]` feito · `(P0)` bloqueador de go-live · `(P1)` valor alto · `(P2)` acabamento.

---

## 2. Bloco 0 — Fechar a base (P0)

Antes de qualquer feature nova, tirar o código do estado "funciona na minha máquina".

- [ ] **(P0)** Fazer push dos 5 commits locais.
- [ ] **(P0)** Reauditoria curta de segurança e **atualização dos documentos**:
  - `SECURITY_REPORT_2026-11-16.md` marca como aberto o vínculo tarefa↔escala sem autorização, mas o código já chama `_can_manage_team` em `main.py:2568`, `main.py:2580` e `main.py:2605`.
  - `docs/PLANO.md` (2026-11-11) ainda marca como ❌ itens já resolvidos: `.gitignore` cobre `.env.*`, existe CI em `.github/workflows/ci.yml` e `extractor.py` tem `MAX_PDF_PAGES` / `PDF_PARSE_TIMEOUT`.
  - Resultado esperado: um único documento de referência com o estado real, para não gerar falso alarme na hora do go-live.
- [ ] **(P0)** Backup/restore: testar restauração de um dump em ambiente limpo (SQLite local e PostgreSQL de produção).
- [ ] **(P0)** Revisão de deploy (Render/Vercel): `SESSION_SECRET`, `GOOGLE_CLIENT_ID/SECRET/REDIRECT_URI`, `maxDuration` do parsing de PDF e rate limits em memória (não confiáveis em serverless).
- [ ] **(P0)** Confirmar em produção os headers de segurança e o CSP sem `unsafe-inline`.

**Critério de pronto:** remoto atualizado, docs verdadeiros, restore testado, deploy com configuração validada.

---

## 3. Bloco 1 — Os três itens já planejados

### 3.1 Buscar melhorias advindas da Capitania e de Recursos Humanos (P1)

Tratar como **levantamento de requisitos**, não como feature.

- [ ] Roteiro de 30 min com cada área, com três perguntas fixas:
  1. O que vocês fazem hoje em planilha/e-mail por causa do sistema?
  2. Qual informação vocês precisam e não conseguem ver?
  3. Qual tarefa repetitiva mais consome tempo?
- [ ] Consolidar numa matriz **valor × esforço**, com no máximo 3 quick wins.
- [ ] Transformar os quick wins em issues com critério de aceite antes de implementar.
- [ ] Validar o resultado com as duas áreas antes de fechar o bloco.

> Sugestão de rápida vitória decorrente desse levantamento: relatório de horas por pessoa/área e alerta de prazo — itens que já aparecem como lacunas nos blocos 3.2 e 3.3.

### 3.2 Melhoria do sistema de notificação (P1)

**Estado atual:** `Notification` em `models_projects.py:481`; API em `main.py:2672-2695`; polling de 15 s em `static/projetos.js:3646`; renderização em `renderNotificacoes()` (`projetos.js:803`); clique abre a tarefa (`projetos.js:845`); "Limpar" apaga tudo (`projects_db.py:3712`); e-mail disparado apenas na atribuição (`projects_db.py:17`).

Na ordem de prioridade:

- [ ] **(P1)** "Marcar todas como lidas" e filtro **não lidas** (hoje só existe "Limpar", que é destrutivo).
- [ ] **(P1)** Preferências por tipo e canal (in-app / e-mail / ambos).
- [ ] **(P1)** Notificações mais ricas: ícone por tipo, ator, projeto e **deep link** para tarefa/projeto/escala.
- [ ] **(P1)** Alertas automáticos de prazo: "vence amanhã", "venceu", lembrete de sprint — hoje não há job.
- [ ] **(P2)** Deduplicação/agrupamento (várias menções no mesmo comentário viram um item).
- [ ] **(P2)** Parar o polling quando `document.hidden` e atualizar o badge no título da aba.
- [ ] **(P2)** Digest diário/semanal por e-mail.

**Testes a adicionar:** marcação em lote escoped por `workspace_id` e `user_id`; preferências respeitadas no disparo; deep link com tarefa inexistente não quebra a UI; alertas de prazo não duplicam.

### 3.3 Melhorar a ideia de cronômetro (P1)

**Estado atual:** `TimeEntry` em `models_projects.py:545`; endpoints `time/start` e `time/stop` em `main.py:2621/2643`; lógica em `projects_db.py:3652` e `projects_db.py:3727`; apenas um cronômetro ativo por usuário/workspace (`projects_db.py:3675`); popup global em `templates/projetos.html:808`; total de horas em `projects_db.py:3013`.

- [ ] **(P1)** Pausa/retomada e **lançamento manual** de tempo (com data e duração).
- [ ] **(P1)** Editar/excluir apontamento existente, com registro de atividade.
- [ ] **(P1)** Detecção de ocioso: avisar após N minutos sem interação e oferecer descartar o tempo parado.
- [ ] **(P1)** Timesheet semanal por pessoa com export CSV (reaproveitar `_csv_safe`).
- [ ] **(P2)** Comparação **estimado × real** no card de Esforço — decidir se `estimate` vira horas ou se entra campo separado de estimativa em horas.
- [ ] **(P2)** Arredondamento configurável (ex.: 15 min) e limite máximo por apontamento.
- [ ] **(P2)** Atalho de teclado e mini-widget fixo que não colida com a bottom nav no mobile.
- [ ] **(P2)** Unificar as superfícies de timer: remover os IDs órfãos `timerDescription` / `timerLive` da lista `dinamicos` em `tests/test_static_ids.py:17` e evitar dois fluxos concorrentes.

**Testes a adicionar:** pausa/retomada preserva o total; lance manual não cria entrada negativa; editar/excluir respeita `user_id` e `workspace_id`; ocioso não contabiliza; CSV sem fórmula injetável.

### 3.4 Labels (etiquetas) por área — validado em 2026-11-26 (P1)

**Motivação:** labels com escopo de workspace inteiro geram uma lista grande e irrelevante para quem trabalha em uma área específica.

**Estado atual:** `Label` com `workspace_id` e unique `(workspace_id, name)` (`models_projects.py:302`); lista carregada globalmente no bootstrap (`main.py:1827`), no `get_project` (`main.py:2031`), no `GET /labels` e no `set_task_labels` (`projects_db.py:2619`); `LABELS` global no front (`projetos.js:40`) usado por filtro, picker da tarefa e modal de admin; `by_label` aparece nas Métricas do projeto e no Início (`projects_db.py:3239/3437`).

**Decisões validadas com o usuário:**

| Decisão | Escolha |
|---|---|
| Labels já existentes | Manter como **Geral** (`space_id = NULL`), preservando os vínculos das tarefas |
| Permissão de gerenciar | **Gerentes da área + administradores** |
| Modal de labels | Aberto no **contexto da área do projeto atual**, sem seletor |
| Etiquetas iguais em áreas distintas | `by_label` **apenas nas Métricas do projeto**; remover do Início |

**Status: implementado em 2026-11-26.**

**Desenho:**

- [x] Adicionar `space_id` nullable em `Label`; `NULL` representa "Geral"/legado. O `UNIQUE` virou `(workspace_id, space_id, name)`; no SQLite a tabela foi reconstruída preservando `task_labels`, e a migração é idempotente.
- [x] Manter a checagem de nome duplicado na aplicação (`workspace_id + space_id + name`): SQLite/Postgres tratam `NULL` como distinto em `UNIQUE`.
- [x] `list_labels(workspace_id, space_id)` devolve as etiquetas **gerais + as da área**; projetos sem área usam `space_id = NULL` e veem só as gerais. Manter as gerais visíveis preserva a edição das tarefas legadas em projetos que passaram a ter área.
- [x] `create_label`, `update_label` e `delete_label` validam a permissão: admin ou gerente da área (`SpaceMember.role == 'manager'`). Etiquetas gerais ficam só com administradores.
- [x] `set_task_labels` valida cada `label_id` contra o `workspace_id` **e** o `space_id` do projeto da tarefa — etiqueta de outra área recebe 400.
- [x] Endpoints e bootstrap recebem/expõem o escopo da área; `GET /labels/permissoes` informa se a área pode ser gerenciada; `LABELS` é recarregado a cada troca de projeto.
- [x] Modal de labels, filtro e picker da tarefa mostram as etiquetas da área do projeto atual mais as gerais; etiquetas já aplicadas e fora do escopo continuam aparecendo no picker para não serem perdidas.
- [x] Padronizar o termo **Etiquetas** na UI (hoje convivem "labels" e "etiquetas").
- [x] Remover `by_label` do dashboard do Início; manter em Métricas do projeto.

**Testes adicionados:** `tests/test_labels_por_area.py` cobre escopo por área, mesmo nome em áreas distintas, projeto sem área, rejeição 400 em `set_task_labels`, desassociação ao apagar área, gerente vs. membro comum, etiqueta de outra área e migração legada. `tests/test_home.py` garante que o Início não traz `by_label`.

---

## 4. Bloco 2 — Acabamento (P2)

- [ ] **Busca global** — o `filterSearch` (`templates/projetos.html:642`) filtra só tarefas do projeto aberto; buscar tarefas, projetos, pessoas e labels do workspace inteiro, com atalho único.
- [ ] **Export/import de projetos e apontamentos** — hoje existem apenas os CSVs de disponibilidade (`main.py:894`) e escala (`main.py:1631`).
- [ ] **Acessibilidade**: foco visível, navegação por teclado no board, ARIA nos diálogos e contraste; drag permanece desktop.
- [ ] **Observabilidade**: logs estruturados e report de erro centralizado (hoje só `logger.exception`).
- [ ] **Onboarding guiado** de primeiro projeto, primeira área e primeiros membros — hoje só existe "Criar primeiro projeto" (`static/projetos.js:1273`).
- [ ] **Limpeza de dívida leve**: duplicidade de `common.js` em `projetos.html` e revisão final dos docs antigos.
- [ ] **Smoke E2E no CI**: login → home → disponibilidade → projetos → métricas, em desktop e mobile.

---

## 5. Ordem de execução recomendada

1. **Bloco 0 completo** — nada de novo antes disso.
2. **Notificações itens 1-3** — ganho de uso imediato e mexe pouco no modelo de dados.
3. **Cronômetro itens 1-3** — fecha o ciclo de apontamento de horas, que alimenta diretamente o pedido de RH.
4. **Labels por área (item 3.4)** — mudança de modelo; fazer antes de ganhar volumes grandes de etiquetas.
5. **Quick wins da Capitania/RH** — priorizados pela matriz do item 3.1.
6. **Bloco 2** — acabamento e sustentação.

## 6. Fora de escopo

- Notificações push do navegador (Web Push/VAPID).
- Integração com Google Calendar via API.
- Aplicativo nativo.

## 7. Definição de pronto para cada item

- Código com teste automatizado cobrindo o fluxo principal e o caso de erro.
- `node --check` + `py_compile` + suíte pytest passando.
- Verificação visual no Chromium em **1440 px, 900 px e 390 px**, sem overflow horizontal.
- Nenhuma data nova em formato ISO na UI — usar `| data`, `| data_hora`, `fmtData` ou `fmtDataHora`.
- Nenhuma ação de gerente/liberação de label acessível a membro comum.
- Commit atômico com mensagem descrevendo o valor entregue, não só o arquivo mexido.
