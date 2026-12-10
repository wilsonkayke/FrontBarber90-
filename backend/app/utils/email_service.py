import os

import resend


def send_reset_email(to_email: str, reset_link: str):
    """Envia o link de redefinição ao destinatário solicitado (A-01). Não registra chave, link nem token."""
    api_key = os.getenv("RESEND_API_KEY")
    if not api_key:
        raise RuntimeError("RESEND_API_KEY não configurada")
    resend.api_key = api_key

    params = {
        "from": "onboarding@resend.dev",
        "to": to_email,
        "subject": "Redefinição de senha",
        "html": f"""
            <h2>Redefinição de senha</h2>
            <p>Clique no link abaixo para redefinir sua senha:</p>
            <a href="{reset_link}">Redefinir senha</a>
        """,
    }

    return resend.Emails.send(params)
