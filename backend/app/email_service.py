from __future__ import annotations

import os
import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import quote


def email_delivery_configured() -> bool:
    required = (
        "AI_AGENT_WORLD_PUBLIC_BASE_URL",
        "AI_AGENT_WORLD_SMTP_HOST",
        "AI_AGENT_WORLD_SMTP_USERNAME",
        "AI_AGENT_WORLD_SMTP_PASSWORD",
        "AI_AGENT_WORLD_SMTP_FROM",
    )
    return all(os.getenv(name, "").strip() for name in required)


def send_auth_link(recipient: str, purpose: str, token: str) -> None:
    if purpose not in {"verify", "reset"}:
        raise ValueError("Unsupported authentication email purpose")
    if not email_delivery_configured():
        raise RuntimeError("Email delivery is not configured")

    host = os.environ["AI_AGENT_WORLD_SMTP_HOST"].strip()
    username = os.environ["AI_AGENT_WORLD_SMTP_USERNAME"].strip()
    password = os.environ["AI_AGENT_WORLD_SMTP_PASSWORD"]
    sender = os.environ["AI_AGENT_WORLD_SMTP_FROM"].strip()
    base_url = os.environ["AI_AGENT_WORLD_PUBLIC_BASE_URL"].strip().rstrip("/")
    try:
        port = int(os.getenv("AI_AGENT_WORLD_SMTP_PORT", "587"))
    except ValueError as exc:
        raise RuntimeError("SMTP port configuration is invalid") from exc
    if not 1 <= port <= 65535 or not base_url.startswith(("https://", "http://")):
        raise RuntimeError("Email delivery configuration is invalid")

    action = "verify" if purpose == "verify" else "reset"
    label = "Verify your AI AGENT WORLD email" if purpose == "verify" else "Reset your AI AGENT WORLD password"
    url = f"{base_url}/?{action}={quote(token, safe='')}"
    message = EmailMessage()
    message["Subject"] = label
    message["From"] = sender
    message["To"] = recipient
    message.set_content(
        f"{label}.\n\nOpen this one-time link to continue:\n{url}\n\n"
        "If you did not request this, you can ignore this message. "
        "The link expires automatically."
    )

    try:
        if os.getenv("AI_AGENT_WORLD_SMTP_USE_SSL", "false").strip().lower() in {"1", "true", "yes"}:
            with smtplib.SMTP_SSL(host, port, timeout=15, context=ssl.create_default_context()) as client:
                client.login(username, password)
                client.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=15) as client:
                client.ehlo()
                client.starttls(context=ssl.create_default_context())
                client.ehlo()
                client.login(username, password)
                client.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        raise RuntimeError("The authentication email could not be delivered") from exc
