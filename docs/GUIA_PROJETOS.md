# Guia funcional do módulo de Projetos

Este documento descreve as ferramentas disponíveis no módulo de Projetos, como
aplicá-las no dia a dia e o estado atual de cada recurso.

## Como acessar

1. Abra o workspace.
2. No menu principal, selecione **Projetos**.
3. Use o botão das três barras para abrir o seletor de setores e projetos.
4. Selecione um projeto na árvore.

A navegação contextual fica fechada por padrão para não ocupar espaço na tela.

## Hierarquia do trabalho

```text
Workspace
└── Setor / Espaço
    └── Projeto
        ├── Tarefa
        │   └── Subtarefas
        └── Sprint
```

### Setores / Espaços

**Estado:** disponível na interface.

Use setores para representar áreas da equipe, por exemplo:

- Aviônica;
- Estruturas;
- Comercial;
- Gestão;
- Software.

Para criar:

1. Abra o seletor pelas três barras.
2. Clique em **+** ao lado de “Setores & Espaços”.
3. Informe nome, descrição e cor.
4. Salve.

Um setor também pode ter membros e líderes próprios.

### Projetos

**Estado:** disponível na interface.

Para criar:

1. Clique em **Novo projeto** no topo.
2. Informe nome, setor, descrição e cor.
3. Salve.

Um projeto representa uma entrega ou iniciativa concreta, por exemplo:

- Sistema de telemetria;
- Asa 2026;
- Processo seletivo;
- Site da equipe.

## Visões do projeto

### Board / Kanban

**Estado:** disponível na interface.

Colunas padrão:

- A fazer;
- Em andamento;
- Revisão;
- Concluído.

Como aplicar:

1. Crie uma tarefa rapidamente pelo botão **+ Nova tarefa** dentro da coluna;
2. ou clique em **Nova Tarefa** no cabeçalho;
3. arraste o cartão entre as colunas;
4. abra o cartão para editar detalhes.

Ao mover uma tarefa para uma coluna marcada como concluída, o sistema registra
automaticamente a conclusão.

### Lista

**Estado:** disponível na interface.

A lista exibe título, status, responsável, prioridade e prazo.

Use essa visão para revisar rapidamente o trabalho da equipe e abrir uma tarefa
sem precisar navegar pelo quadro.

### Backlog

**Estado:** disponível na interface.

O backlog contém tarefas ainda não colocadas em uma coluna do board.

Para aplicar:

1. Abra a aba **Backlog**;
2. crie uma tarefa no backlog;
3. associe a uma sprint, se necessário;
4. clique em **Board** para mover a tarefa para a primeira coluna.

### Sprints

**Estado:** disponível na interface.

Uma sprint possui nome, objetivo, data de início e data de fim.

Fluxo recomendado:

1. Crie a sprint;
2. coloque tarefas do backlog nela;
3. clique em **Iniciar sprint**;
4. acompanhe o progresso;
5. ao terminar, clique em **Encerrar sprint**.

As tarefas abertas podem ser movidas para outra sprint ou voltar ao backlog.

### Métricas

**Estado:** disponível na interface.

As métricas atuais incluem:

- total de tarefas;
- tarefas concluídas;
- tarefas abertas;
- tarefas atrasadas;
- distribuição por coluna;
- distribuição por prioridade;
- throughput;
- burndown da sprint ativa;
- velocidade de sprints encerradas;
- tempo médio de ciclo;
- carga estimada por pessoa/equipe.

### Atividade

**Estado:** disponível na interface.

Registra ações importantes, como:

- criação e edição de projeto;
- criação e movimentação de tarefa;
- comentários;
- alterações de sprint;
- alterações de coluna;
- dependências.

## Tarefas

### Campos principais

**Estado:** disponível na interface.

Uma tarefa pode conter:

- título;
- descrição em Markdown seguro;
- coluna/status;
- sprint;
- prioridade;
- pessoa responsável;
- equipe responsável;
- prazo;
- labels;
- tarefa pai;
- subtarefas.

### Subtarefas

**Estado:** disponível na interface.

Para criar uma subtarefa:

1. Abra a tarefa pai;
2. clique em **Adicionar subtarefa**;
3. informe os dados;
4. salve.

A subtarefa herda automaticamente a coluna/status da tarefa pai. O painel da
tarefa mostra a quantidade de subtarefas concluídas e permite abrir cada uma.

O backend impede que uma tarefa seja pai de si mesma ou que seja criado um
ciclo de tarefas.

### Checklist

**Estado:** disponível na interface.

Use checklist para passos pequenos que não precisam de responsável, prazo ou
status próprios.

Exemplo:

```text
☐ Conferir conectores
☐ Testar continuidade
☑ Fotografar montagem
```

Use subtarefas quando cada etapa precisar ser gerenciada separadamente.

### Comentários

**Estado:** disponível na interface.

Comentários aceitam Markdown básico e são registrados na atividade. Ao comentar,
o usuário passa a acompanhar a tarefa automaticamente e os responsáveis podem
receber uma notificação.

Para mencionar alguém, use `@nome` ou `@email`. A conta precisa estar vinculada
a um membro do workspace para receber a notificação.

### Links externos

**Estado:** disponível na interface.

Adicione links para documentos, repositórios, planilhas ou ferramentas externas.
Somente URLs `http` e `https` são aceitas.

### Dependências

**Estado:** disponível na interface.

Use dependências para indicar que uma tarefa está bloqueada por outra.

Exemplo:

```text
Comprar componentes → Montar circuito → Testar circuito
```

No painel da tarefa, selecione a tarefa que bloqueia a atual e clique em
**Bloquear**.

## Filtros e acompanhamento

### Filtros

**Estado:** disponível na interface.

É possível filtrar por:

- busca textual;
- pessoa responsável;
- equipe;
- prioridade;
- sprint;
- label.

### Filtros salvos

**Estado:** disponível na interface para criar e aplicar.

Fluxo:

1. Aplique os filtros desejados;
2. clique em **Salvar filtro**;
3. informe um nome, como “Minhas tarefas atrasadas”;
4. reutilize o filtro no seletor **Filtros salvos**.

O filtro fica privado para o usuário que o criou.

### Notificações

**Estado:** disponível na interface.

O sino no topo mostra notificações não lidas. Atualmente as principais origens
são:

- atribuição de tarefa;
- comentário em tarefa acompanhada;
- comentário em tarefa atribuída;
- notificações geradas por regras internas.

Clique na notificação para marcá-la como lida e abrir a tarefa relacionada.

### E-mail ao designar responsável

**Estado:** disponível no backend e disparado automaticamente.

Ao designar uma pessoa, o e-mail Google vinculado ao membro recebe um aviso.
Ao designar uma equipe, cada integrante da equipe que possui conta Google
vinculada recebe o aviso.

Para habilitar o envio real, configure no ambiente:

```text
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=remetente@dominio.com
SMTP_PASSWORD=senha_de_app
EMAIL_FROM=remetente@dominio.com
```

Sem SMTP configurado, o sistema registra a tentativa no log e continua criando
a tarefa normalmente. A atribuição não depende do envio do e-mail.

## Integração com a escala

### Vincular tarefa a bloco da escala

**Estado:** disponível na API; interface dedicada no painel da tarefa ainda é
limitada.

O vínculo permite relacionar uma tarefa com um bloco de trabalho de uma equipe.
Isso é útil para transformar o planejamento em execução.

Exemplo:

```text
Tarefa: Montar chicote elétrico
Bloco: terça-feira, 14h
Equipe: Aviônica
```

## Recursos disponíveis somente na API

Estes recursos existem no backend, mas ainda não possuem uma interface completa
no módulo de Projetos:

| Recurso | Endpoint principal | Estado |
|---|---|---|
| Automações | `/projects/{id}/automations` | Apenas API |
| Filtros salvos | `/filters` | UI para criar/aplicar; exclusão ainda sem botão |
| Notificações | `/notifications` | UI disponível |
| Vínculo com escala | `/tasks/{id}/schedule` | API/interface parcial |
| Observadores | modelo `watchers` | acompanhamento automático por comentário |

## Recursos ainda não implementados

Estas ferramentas foram identificadas como próximas melhorias:

- calendário de tarefas;
- edição em massa;
- anexos de arquivos;
- subtarefas com ordenação específica no board;
- permissões individuais por projeto;
- templates de projeto;
- menções em comentários;
- regras de automação configuráveis pela interface;
- dashboard consolidado de equipe;
- caixa de entrada de tarefas.

O controle de tempo já está disponível no painel da tarefa, com cronômetro por
usuário e histórico dos lançamentos.

## Fluxo recomendado para a equipe

### Planejamento semanal

1. Criar ou revisar o projeto;
2. listar demandas no backlog;
3. definir prioridades;
4. criar uma sprint;
5. atribuir responsáveis;
6. revisar conflitos com a escala;
7. iniciar a sprint.

### Execução diária

1. Cada membro usa os filtros salvos para localizar suas tarefas;
2. atualiza o status no board;
3. registra bloqueios como dependências;
4. usa comentários para decisões;
5. usa checklist para passos menores;
6. registra o bloco de trabalho na escala quando aplicável.

### Encerramento

1. Mover tarefas concluídas para **Concluído**;
2. revisar tarefas atrasadas;
3. encerrar a sprint;
4. analisar métricas;
5. mover tarefas pendentes para a próxima sprint ou backlog.

## Validação atual

A suíte automatizada atual possui **319 testes passando**, cobrindo CRUD,
permissões, tarefas, subtarefas, comentários, checklist, labels, dependências,
sprints, métricas, filtros, notificações, escala e navegação.

Validação adicional realizada:

```bash
node --check static/projetos.js
git diff --check
```
