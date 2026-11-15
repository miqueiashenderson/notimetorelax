# Decisões de produto (NoTimeToRelax)

- Automações, notificações, dependências, filtros salvos e watchers permanecem **apenas na API** nesta fase; UI dedicada fica fora de escopo até nova demanda.
- `style-src 'unsafe-inline'` é mantido por causa dos estilos inline gerados pelo JS (cores de avatar); apenas `script-src` foi restrito a `'self'`.
- Exclusão de membro: administrador pode remover qualquer integrante; usuário comum pode remover apenas o próprio vínculo.
- Upload com `force`: nunca sobrescreve membro vinculado a outra conta; registros não vinculados podem ser reivindicados.
- `X-Forwarded-For` só é confiável com `TRUST_PROXY=1`.
- Mutação sem header `Origin` é aceita (documentado, T-SEC-13).
- Criação e acesso de workspace redirecionam para `/workspace/{slug}/home`; `/workspace/{slug}` continua sendo a Disponibilidade por compatibilidade.
- Navegação principal fica em `templates/base.html`: sidebar no desktop e bottombar no mobile. A sidebar própria de Projetos é um painel secundário dentro de `.content`, não uma segunda barra lateral.
- `landing.html` e `workspace-login.html` mantêm layout próprio (não estendem `base.html`).