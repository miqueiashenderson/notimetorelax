# Configuração de e-mail — NoTimeToRelax

Este guia explica como configurar o envio de e-mails automáticos quando uma
tarefa é atribuída a uma pessoa ou equipe.

## Como o envio funciona

Os usuários não precisam configurar SMTP individualmente.

```text
Usuário atribui tarefa
        ↓
NoTimeToRelax identifica os e-mails Google dos responsáveis
        ↓
Servidor usa uma única conta SMTP remetente
        ↓
Responsáveis recebem o e-mail
```

Para receber o e-mail, o membro precisa estar vinculado a uma conta Google no
workspace. O servidor da aplicação é o único lugar que precisa das credenciais
SMTP.

## Variáveis necessárias

```env
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=notificacoes@seudominio.com
SMTP_PASSWORD=senha-de-app-ou-senha-smtp
EMAIL_FROM=notificacoes@seudominio.com
```

### Descrição

| Variável | Descrição |
|---|---|
| `SMTP_HOST` | Servidor SMTP do provedor de e-mail. |
| `SMTP_PORT` | Porta SMTP. O projeto usa STARTTLS e normalmente utiliza `587`. |
| `SMTP_USER` | Conta usada para autenticar no servidor SMTP. |
| `SMTP_PASSWORD` | Senha SMTP ou senha de aplicativo. |
| `EMAIL_FROM` | Endereço exibido como remetente. Se omitido, usa `SMTP_USER`. |

## Gmail

Não use a senha normal da conta Google.

### 1. Ativar autenticação em duas etapas

Na conta Google remetente:

1. Abra as configurações da Conta Google;
2. entre em **Segurança**;
3. ative a **Verificação em duas etapas**.

### 2. Criar uma senha de app

1. Na área de Segurança, abra **Senhas de app**;
2. crie uma senha para o NoTimeToRelax;
3. copie a senha gerada;
4. use essa senha em `SMTP_PASSWORD`.

Exemplo:

```env
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=notimetorelax@gmail.com
SMTP_PASSWORD=xxxx xxxx xxxx xxxx
EMAIL_FROM=notimetorelax@gmail.com
```

Não coloque aspas obrigatoriamente. Caso a senha possua caracteres especiais,
verifique o formato aceito pelo ambiente onde as variáveis serão cadastradas.

## Desenvolvimento local

Crie ou edite o arquivo `.env` na raiz do projeto:

```env
DEBUG=1
SESSION_SECRET=chave-local-de-desenvolvimento
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=notimetorelax@gmail.com
SMTP_PASSWORD=senha-de-app
EMAIL_FROM=notimetorelax@gmail.com
```

Depois reinicie o servidor:

```bash
DEBUG=1 venv/bin/uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

O arquivo `.env` não deve ser commitado.

## Vercel

No painel da Vercel:

1. abra o projeto;
2. acesse **Settings**;
3. abra **Environment Variables**;
4. crie as cinco variáveis SMTP;
5. selecione o ambiente correto: Production, Preview ou Development;
6. salve;
7. faça um novo deploy.

Configure, por exemplo:

```text
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=notimetorelax@gmail.com
SMTP_PASSWORD=senha-de-app
EMAIL_FROM=notimetorelax@gmail.com
```

As variáveis não são enviadas para o navegador e não aparecem na interface.

## Outros provedores

Também é possível utilizar serviços como:

- Amazon SES;
- Brevo;
- Mailgun;
- SendGrid;
- Zoho Mail;
- servidor SMTP próprio.

Consulte os dados SMTP do provedor e ajuste:

```env
SMTP_HOST=servidor-do-provedor
SMTP_PORT=587
SMTP_USER=usuario-do-provedor
SMTP_PASSWORD=credencial-do-provedor
EMAIL_FROM=remetente@seudominio.com
```

O serviço atual utiliza SMTP com STARTTLS.

## Quem recebe as mensagens

### Pessoa responsável

O sistema procura:

```text
Member.user_id → User.google_email
```

Se o membro estiver vinculado a uma conta Google, ele recebe o e-mail.

### Equipe responsável

O sistema procura todos os integrantes vinculados à equipe. Cada integrante
com `google_email` recebe uma mensagem.

Membros sem conta Google vinculada não recebem o e-mail, pois não existe um
endereço confiável associado a eles.

## Quando o e-mail é enviado

O e-mail é enviado quando:

- uma tarefa nova já é criada com responsável;
- uma tarefa existente recebe uma pessoa responsável;
- uma tarefa existente recebe uma equipe responsável;
- a atribuição muda de uma pessoa/equipe para outra.

O e-mail não é reenviado ao editar apenas:

- título;
- descrição;
- prioridade;
- prazo;
- status;
- labels.

## Como testar

1. Configure o SMTP no ambiente;
2. reinicie a aplicação ou faça novo deploy;
3. confirme que dois membros possuem contas Google vinculadas;
4. crie uma tarefa;
5. atribua a tarefa a uma pessoa ou equipe;
6. confira a caixa de entrada e o spam dos destinatários;
7. confira os logs da aplicação.

Mensagens esperadas no log:

```text
[EMAIL] Enviado: [NoTimeToRelax] Tarefa atribuída: ...
```

Se o SMTP não estiver configurado, o log informará que o envio foi ignorado,
mas a tarefa continuará sendo salva normalmente.

## Segurança

- Nunca commite `.env`;
- nunca coloque `SMTP_PASSWORD` no frontend;
- use uma conta remetente exclusiva;
- prefira senha de aplicativo;
- não use a senha pessoal do Google;
- limite o acesso às variáveis na Vercel;
- troque a senha de app se ela for exposta;
- evite usar credenciais de produção no ambiente local;
- monitore limites de envio do provedor.

## Limitações atuais

O envio atual é síncrono e possui estas limitações:

- não há fila externa de e-mails;
- não há retry automático;
- não há histórico persistente de mensagens enviadas;
- uma falha SMTP não impede a criação da tarefa;
- o sistema registra a falha no log.

Para equipes maiores, o próximo passo recomendado é usar uma fila de tarefas
com Redis ou um provedor transacional de e-mail.
