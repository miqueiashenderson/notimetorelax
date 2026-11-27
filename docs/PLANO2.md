# NoTimeToRelax — Plano de Finalização (PLANO2)

Revisão de **2026-11-26**. Este documento complementa o `docs/PLANO.md` (que data de 2026-11-11 e está parcialmente desatualizado) e registra o que falta para considerar o site pronto para uso/produção.

## 1. Contexto

Estado atual da árvore de trabalho:

- Os 5 commits citados na revisão anterior (`9cede49`, `b05c686`, `4b08b61`, `76b2e23`, `94bad01`) e os commits de labels por área, notificações e cronômetro já foram enviados ao `origin/main`.
- **391 testes passando**; `node --check` e `py_compile` limpos.
- Início e Métricas reformulados; card de Prioridades refeito; estatística de conclusão duplicada removida do cabeçalho.
- Grade de disponibilidade com `position: sticky` no cabeçalho e na coluna de horário, destaque de fim de semana e legenda reorganizada.
- Nomenclatura adotada: **Workspace > Área > Projeto > Tarefa**, **Pessoas do projeto**, **Equipes de escala**.
- Validação visual no Chromium em 1440 px, 900 px e 390 px: sem overflow horizontal; painel de notificações, cronômetro, modais e timesheet presentes.

Legenda: `[ ]` a fazer · `[x]` feito · `(P0)` bloqueador de go-live · `(P1)` valor alto · `(P2)` acabamento.

---

## 2. Bloco 0 — Fechar a base (P0)

Antes de qualquer feature nova, tirar o código do estado "funciona na minha máquina".

- [x] **(P0)** Fazer push dos commits locais.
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

**Estado anterior:** `Notification` em `models_projects.py:481`; API em `main.py:2672-2695`; polling de 15 s em `static/projetos.js:3646`; renderização em `renderNotificacoes()` (`projetos.js:803`); clique abre a tarefa (`projetos.js:845`); "Limpar" apaga tudo (`projects_db.py:3712`); e-mail disparado apenas na atribuição (`projects_db.py:17`).

**Status: implementado em 2026-11-26.**

Na ordem de prioridade:

- [x] **(P1)** "Marcar todas como lidas" e filtro **não lidas**; "Limpar" agora pede confirmação.
- [x] **(P1)** Preferências por `workspace_id + user_id + tipo` e canal: site, e-mail, ambos ou desativado. Padrão: atribuição em ambos; demais tipos só no site. E-mail continua restrito à atribuição nesta rodada.
- [x] **(P1)** Notificações mais ricas: ícone por tipo, ator, projeto e **deep link** para tarefa/projeto/escala.
- [x] **(P1)** Alertas automáticos de prazo: "vence amanhã" e "venceu", verificados preguiçosamente no `GET /notifications`, no máximo 1x/dia e com `dedupe_key`.
- [x] **(P2)** Deduplicação dos alertas de prazo por `tarefa:tipo:data`.
- [x] **(P2)** Polling pausado quando `document.hidden`; badge no título da aba.
- [ ] **(P2)** Digest diário/semanal por e-mail.

**Testes adicionados:** `tests/test_notificacoes_melhorias.py` cobre marcação em lote escoped por `workspace_id`/`user_id`, preferências no disparo, payload rico com ator e projeto, exclusão escoped e alertas de prazo sem duplicata. A validação CDP confirmou o deep link abrindo a tarefa e o badge no título.

### 3.3 Melhorar a ideia de cronômetro (P1)

**Estado anterior:** `TimeEntry` em `models_projects.py:545`; endpoints `time/start` e `time/stop` em `main.py:2621/2643`; lógica em `projects_db.py:3652` e `projects_db.py:3727`; apenas um cronômetro ativo por usuário/workspace (`projects_db.py:3675`); popup global em `templates/projetos.html:808`; total de horas em `projects_db.py:3013`.

**Status: implementado em 2026-11-26.**

- [x] **(P1)** Pausa/retomada preservando o total (`status`, `accumulated_seconds`, `resumed_at`) e **lançamento manual** de tempo (com data e duração).
- [x] **(P1)** Editar/excluir apontamento existente, restrito ao dono, com registro de atividade.
- [x] **(P1)** Detecção de ocioso: aviso após 15 minutos sem interação e opção de descartar o tempo parado via `POST /time/idle`.
- [x] **(P1)** Timesheet semanal por pessoa com export CSV, usando `_csv_safe` e delimiter `;`; card em **Métricas → Pessoas e esforço**.
- [ ] **(P2)** Comparação **estimado × real** no card de Esforço — decidir se `estimate` vira horas ou se entra campo separado de estimativa em horas.
- [ ] **(P2)** Arredondamento configurável (ex.: 15 min); o limite máximo por apontamento já existe na validação (1–1440 min).
- [ ] **(P2)** Atalho de teclado e mini-widget fixo que não colida com a bottom nav no mobile.
- [x] **(P2)** Unificação das superfícies de timer: IDs órfãos `timerDescription` / `timerLive` removidos de `tests/test_static_ids.py`.
- [x] **(P2)** Timesheet reformulado: cards de resumo, agrupamento por dia, avatar/pills e layout em cards no mobile, sem alterar a API.
- [x] **(P2)** Durações do timesheet em `Hh MMm SSs` na UI; CSV mantém decimais para planilhas com cabeçalho `Horas (decimal)`.

**Testes adicionados:** `tests/test_cronometro_melhorias.py` cobre pausa/retomada preservando o total, lance manual com duração inválida, edição/exclusão por dono, ocioso não contabilizado, timesheet/CSV sem fórmula injetável e timesheet de outra pessoa exigindo admin.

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

1. **Bloco 0 completo** — push e documentação resolvidos; restam backup/restore, deploy e headers/CSP.
2. **Labels por área (item 3.4)** — entregues antes de volumes grandes de etiquetas.
3. **Notificações itens 1-3 e melhorias aplicáveis** — concluídos em 2026-11-26.
4. **Cronômetro itens 1-3** — concluídos em 2026-11-26; fecha o ciclo de apontamento de horas, que alimenta o pedido de RH.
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
- Nenhuma data nova em formato ISO na UI — usar `| data`, `| data_hora`, `fmtData`, `fmtDataHora` ou `normalizarCamposData` nos inputs de data (máscara `DD/MM/AAAA` com valor ISO por trás).
- Nenhuma ação de gerente/liberação de label acessível a membro comum.
- Commit atômico com mensagem descrevendo o valor entregue, não só o arquivo mexido.
