# NoTimeToRelax

Grade de disponibilidade semanal da sua equipe, gerada automaticamente a partir de comprovantes de matrícula do SIGAA (UFCG).

Cada membro envia o PDF do seu comprovante, o sistema extrai os horários de aula, e monta um heatmap interativo mostrando quem está livre em cada horário da semana. Além disso, conta com módulo completo de escala de trabalho por equipes com edição estilo planilha (arrastar/soltar e operações em lote).

## Stack

| Camada | Tecnologia |
|---|---|
| Backend | Python 3.12+ / FastAPI / Uvicorn |
| ORM / Banco | SQLAlchemy (PostgreSQL / Supabase em produção; SQLite em dev/testes) |
| PDF | pypdf (extração de fluxos de texto com suporte a letter-spacing SIGAA) |
| Frontend | Jinja2 + HTML5 / CSS3 / Vanilla JavaScript |
| Deploy / Infra | Vercel Serverless (`vercel.json`) + Supabase (Connection Pooler modo transaction) |

## Uso

1. Acesse a landing page e crie um workspace com o nome da sua equipe (senha opcional).
2. Compartilhe o link do workspace com os membros.
3. Cada membro envia o PDF do comprovante de matrícula (SIGAA) em **Meu comprovante**.
4. A página **Início** (`/workspace/{slug}/home`) reúne os módulos: Disponibilidade,
   Escala, Projetos e Meu comprovante. O heatmap e a escala são atualizados
   imediatamente após o upload.

## Estrutura do Projeto

```
notimetorelax/
├── main.py              # Aplicação FastAPI, middlewares, endpoints e rotas de API
├── database.py          # Modelos SQLAlchemy (Workspace, Member, Team, ScheduleEntry)
├── models_projects.py   # Modelos de setores, projetos, tarefas, sprints e métricas
├── projects_db.py       # Regras de negócio do módulo de projetos
├── extractor.py         # Parsing robusto de PDF do comprovante SIGAA
├── templates/
│   ├── base.html        # Layout base (sidebar desktop + bottombar mobile)
│   ├── landing.html     # Página inicial (criar / acessar workspace)
│   ├── home.html        # Início com os módulos do workspace
│   ├── dashboard.html   # Heatmap de disponibilidade
│   ├── upload.html      # Upload de PDF e pré-visualização
│   ├── escala.html      # Escala de trabalho por equipes (grade interativa)
│   └── projetos.html    # Kanban, backlog, sprints, métricas e atividade
├── static/              # Ativos estáticos (base.css, common.js e scripts por página)
├── tools/
│   ├── benchmark.py     # Benchmark automatizado de latência e contagem de queries
│   └── query_counter.py # Contador de queries SQL via eventos do SQLAlchemy
├── tests/               # Suíte de testes com pytest (>300 testes)
├── vercel.json          # Configuração de build, região e runtime no Vercel
└── requirements.txt     # Dependências Python do projeto
```

## Variáveis de Ambiente

Configure um arquivo `.env` na raiz do projeto para desenvolvimento local ou defina no painel do Vercel/Supabase:

| Variável | Obrigatória | Padrão / Exemplo | Observação |
|---|---|---|---|
| `DATABASE_URL` | Sim em produção | `postgresql://postgres.[ref]:[pass]@aws-0-[region].pooler.supabase.com:6543/postgres` | Utilize o pooler do Supabase (porta 6543, modo transaction). Se ausente em dev, utiliza SQLite local em `data/horariolivre.db`. |
| `DB_POOL` | Não | `queue` (dev) / `null` (serverless) | Em serverless (Vercel), utilize `null` para desabilitar pool local de conexões e delegar ao pooler do Supabase. |
| `SESSION_SECRET` | Sim em produção | String secreta (32+ bytes) | Chave HMAC para assinatura de cookies de sessão. Em modo `DEBUG=1`, gera um segredo efêmero automático; em produção sem segredo, recusa inicialização por segurança. |
| `DEBUG` | Não | `0` (produção) / `1` (dev) | Ativa recarregamento e mensagens detalhadas. Mantenha desativado em produção. |
| `GOOGLE_CLIENT_ID` | Sim para auth | `xxx.apps.googleusercontent.com` | OAuth 2.0 Client ID do Google Cloud Console. |
| `GOOGLE_CLIENT_SECRET` | Sim para auth | `GOCSPX-xxx` | OAuth 2.0 Client Secret do Google Cloud Console. |
| `GOOGLE_REDIRECT_URI` | Opcional | `https://seu-dominio.vercel.app/auth/google/callback` | Necessário se a aplicação estiver atrás de proxy reverso/CDN com terminação SSL externa. |
| `SMTP_HOST` | Opcional | `smtp.gmail.com` | Servidor SMTP para envio de avisos de atribuição de tarefas. |
| `SMTP_PORT` | Opcional | `587` | Porta SMTP com STARTTLS. |
| `SMTP_USER` | Opcional | `noreply@dominio.com` | Usuário da conta remetente. |
| `SMTP_PASSWORD` | Opcional | Senha de app | Senha SMTP ou App Password; nunca use a senha pessoal do Google. |
| `EMAIL_FROM` | Opcional | Igual a `SMTP_USER` | Endereço exibido como remetente. |

## Login Google

Quando as credenciais Google estão configuradas, o sistema exige login com conta Google para criar ou gerenciar workspaces e vincular integrantes. Os horários de aula extraídos do SIGAA são vinculados ao perfil do usuário, permitindo registrar compromissos extras e sincronizar disponibilidade entre diferentes equipes.

Para configurar os e-mails automáticos de atribuição de tarefas, consulte
[`docs/README_EMAIL.md`](docs/README_EMAIL.md).

### E-mails de atribuição

Quando uma tarefa é atribuída a uma pessoa ou equipe, o sistema procura os
`google_email` dos integrantes vinculados e envia um aviso para cada endereço.
Para habilitar o envio, configure `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER` e
`SMTP_PASSWORD`. No Gmail, use uma App Password com autenticação em duas
etapas; o login Google do usuário não é utilizado como senha SMTP.

## Escala de Trabalho por Equipes

Na rota `/workspace/{slug}/escala`, o criador e os líderes do workspace organizam as atividades:
- **Equipes e Líderes:** Grupos criados com integrantes do workspace; o proprietário pode delegar liderança de equipes.
- **Várias equipes no mesmo horário:** cada célula pode receber uma ou mais equipes; no modal de criação, marque todas as equipes que trabalham naquele bloco.
- **Edição em Grade (Arrastar / Bloco):** Arraste células vazias para alocar blocos de horários ou arraste o marcador `⠿` de uma entrada existente para estendê-la. O botão `+` da célula adiciona outra equipe a um horário já ocupado.
- **Apagar em Lote:** Modo de apagar (`🗑 Apagar blocos`) permite seleção por arrasto para remoção em massa.
- **Detecção de Conflitos:** Ao escalar um horário, o sistema sinaliza (⚠) se algum membro da equipe possui aula ou atividade conflitante, permitindo confirmação expressa (`force`).

## Desenvolvimento Local

```bash
# 1. Clonar e preparar ambiente virtual
git clone https://github.com/miqueiashenderson/notimetorelax.git
cd notimetorelax
python3 -m venv venv
source venv/bin/activate

# 2. Instalar dependências
pip install -r requirements.txt pytest

# 3. Rodar os testes
DEBUG=1 venv/bin/python -m pytest -q

# 4. Iniciar servidor de desenvolvimento
DEBUG=1 uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

## Deploy (Vercel + Supabase)

1. Crie um projeto no **Supabase** (preferencialmente região `sa-east-1` São Paulo).
2. Obtenha a URL de conexão do **Connection Pooler** (modo Transaction, porta `6543`).
3. Importe o repositório no **Vercel**.
4. Configure as variáveis de ambiente no Vercel:
   - `DATABASE_URL`: URL do connection pooler (porta 6543).
   - `DB_POOL`: `null`.
   - `SESSION_SECRET`: Chave aleatória gerada com `openssl rand -hex 32`.
   - `GOOGLE_CLIENT_ID` e `GOOGLE_CLIENT_SECRET`.
5. O arquivo `vercel.json` já direciona as rotas para o runtime Python na região `gru1` (São Paulo).
