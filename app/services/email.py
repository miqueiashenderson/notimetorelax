"""
Serviço de envio de e-mail para notificações do sistema.

Configuração via variáveis de ambiente:
  SMTP_HOST      – servidor SMTP (ex: smtp.gmail.com)
  SMTP_PORT      – porta SMTP (padrão: 587)
  SMTP_USER      – usuário/e-mail remetente
  SMTP_PASSWORD  – senha ou app-password
  EMAIL_FROM     – endereço "De" (padrão: SMTP_USER)
  EMAIL_ENABLED  – "true" para habilitar (padrão: "false" se SMTP_HOST não definido)
"""

import logging
import os
import smtplib
from html import escape
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

logger = logging.getLogger("notimetorelax.email")

SMTP_HOST = os.environ.get("SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("SMTP_PORT", 587))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
EMAIL_FROM = os.environ.get("EMAIL_FROM", SMTP_USER)


def _smtp_configured() -> bool:
    return bool(SMTP_HOST and SMTP_USER and SMTP_PASSWORD)


def send_email(to: str | list[str], subject: str, html: str, text: str | None = None) -> bool:
    """
    Envia um e-mail HTML (com fallback plaintext opcional).

    Retorna True em caso de sucesso, False em caso de erro ou SMTP não configurado.
    """
    recipients = [to] if isinstance(to, str) else to
    if not recipients:
        return False

    if not _smtp_configured():
        logger.info(
            "[EMAIL] SMTP não configurado — e-mail não enviado. "
            "Para: %s | Assunto: %s",
            ", ".join(recipients),
            subject,
        )
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = EMAIL_FROM
    msg["To"] = ", ".join(recipients)

    if text:
        msg.attach(MIMEText(text, "plain", "utf-8"))
    msg.attach(MIMEText(html, "html", "utf-8"))

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as server:
            server.ehlo()
            server.starttls()
            server.login(SMTP_USER, SMTP_PASSWORD)
            server.sendmail(EMAIL_FROM, recipients, msg.as_string())
        logger.info("[EMAIL] Enviado: %s → %s", subject, ", ".join(recipients))
        return True
    except Exception as exc:  # noqa: BLE001
        logger.error("[EMAIL] Falha ao enviar '%s' para %s: %s", subject, recipients, exc)
        return False


# ---------------------------------------------------------------------------
# Templates de notificação
# ---------------------------------------------------------------------------

def _html_base(title: str, body: str, workspace_url: str = "") -> str:
    cta = (
        f'<p style="margin-top:24px">'
        f'<a href="{workspace_url}" style="background:#4f46e5;color:#fff;'
        f'padding:10px 20px;border-radius:6px;text-decoration:none;font-weight:600">'
        f'Ver no sistema →</a></p>'
    ) if workspace_url else ""
    return f"""
<!DOCTYPE html>
<html lang="pt-BR">
<head><meta charset="UTF-8"><title>{title}</title></head>
<body style="font-family:sans-serif;color:#1f2937;background:#f9fafb;padding:0;margin:0">
  <div style="max-width:600px;margin:40px auto;background:#fff;border-radius:12px;
              box-shadow:0 2px 8px rgba(0,0,0,.08);overflow:hidden">
    <div style="background:#4f46e5;padding:24px 32px">
      <h1 style="color:#fff;margin:0;font-size:1.25rem">NoTimeToRelax</h1>
    </div>
    <div style="padding:32px">
      <h2 style="margin-top:0">{title}</h2>
      {body}
      {cta}
    </div>
    <div style="background:#f3f4f6;padding:16px 32px;font-size:.8rem;color:#6b7280;text-align:center">
      Este é um e-mail automático — não responda a esta mensagem.
    </div>
  </div>
</body>
</html>
"""


def notify_new_task(
    recipients: list[str],
    task_title: str,
    task_description: str,
    space_name: str,
    workspace_url: str = "",
) -> bool:
    """Notifica membros do setor sobre nova tarefa criada."""
    if not recipients:
        return False

    subject = f"[NoTimeToRelax] Nova tarefa no setor \"{space_name}\""
    desc_html = f"<p>{escape(task_description)}</p>" if task_description else ""
    body = f"""
        <p>Uma nova tarefa foi adicionada ao setor <strong>{space_name}</strong>:</p>
        <div style="background:#f3f4f6;border-left:4px solid #4f46e5;
                    padding:12px 16px;border-radius:0 8px 8px 0;margin:16px 0">
          <strong style="font-size:1rem">{escape(task_title)}</strong>
          {desc_html}
        </div>
        <p>Acesse o sistema para ver detalhes e atribuições.</p>
    """
    html = _html_base(f"Nova tarefa: {task_title}", body, workspace_url)
    text = f"Nova tarefa no setor {space_name}: {task_title}\n\n{task_description or ''}\n\n{workspace_url}"
    return send_email(recipients, subject, html, text)


def notify_space_member_added(
    recipient: str,
    member_name: str,
    space_name: str,
    is_lead: bool = False,
    workspace_url: str = "",
) -> bool:
    """Notifica membro adicionado a um setor."""
    cargo = "Gerente" if is_lead else "Membro"
    subject = f"[NoTimeToRelax] Você foi adicionado ao setor \"{space_name}\""
    body = f"""
        <p>Olá, <strong>{member_name}</strong>!</p>
        <p>Você foi adicionado ao setor <strong>{space_name}</strong>
           com o cargo de <strong>{cargo}</strong>.</p>
        <p>A partir de agora você receberá notificações sobre as atividades deste setor.</p>
    """
    html = _html_base(f"Bem-vindo ao setor {space_name}", body, workspace_url)
    text = f"Olá {member_name}, você foi adicionado ao setor {space_name} como {cargo}.\n{workspace_url}"
    return send_email(recipient, subject, html, text)


def notify_task_assigned(
    recipients: list[str],
    task_title: str,
    task_description: str = "",
    project_name: str = "",
    workspace_url: str = "",
) -> bool:
    """Notifica cada responsável quando uma tarefa é atribuída."""
    resultado = False
    if recipients:
        titulo_seguro = escape(task_title)
        projeto_seguro = escape(project_name)
        descricao_segura = escape(task_description)
        contexto = f" no projeto <strong>{projeto_seguro}</strong>" if project_name else ""
        body = f"""
            <p>Você recebeu uma nova tarefa{contexto}:</p>
            <div style="background:#f3f4f6;border-left:4px solid #4f46e5;
                        padding:12px 16px;border-radius:0 8px 8px 0;margin:16px 0">
              <strong style="font-size:1rem">{titulo_seguro}</strong>
              <p>{descricao_segura}</p>
            </div>
            <p>Acesse o sistema para acompanhar o trabalho.</p>
        """
        assunto = " ".join(str(task_title).split())
        subject = f"[NoTimeToRelax] Tarefa atribuída: {assunto}"
        html = _html_base(f"Tarefa atribuída: {titulo_seguro}", body, workspace_url)
        text = f"Tarefa atribuída: {task_title}\nProjeto: {project_name}\n\n{task_description}\n{workspace_url}"
        resultado = send_email(recipients, subject, html, text)
    return resultado
