from app.services import email as email_service


def test_assunto_de_atribuicao_remove_quebras_de_linha(monkeypatch):
    capturado = {}

    def fake_send(recipients, subject, html, text=None):
        capturado["subject"] = subject
        return True

    monkeypatch.setattr(email_service, "send_email", fake_send)
    enviado = email_service.notify_task_assigned(
        ["aluno@example.com"],
        "Oi\nBcc: vitima@example.com",
        "Descrição",
        "Projeto",
        "https://exemplo.test/workspace/cc",
    )
    assert enviado is True
    assert "\n" not in capturado["subject"]
    assert "Bcc: vitima@example.com" in capturado["subject"]
