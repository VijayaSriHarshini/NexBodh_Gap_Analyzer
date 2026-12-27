"""Pure-stdlib Email OTP sender for Nexbodh Forgot Password flow (TLS SMTP).

Supports Gmail SMTP (smtp.gmail.com:587 with a Google App Password) or any standard SMTP server.
Env vars:
  SMTP_HOST  (default: smtp.gmail.com)
  SMTP_PORT  (default: 587)
  SMTP_USER  (required — sender email address)
  SMTP_PASS  (required — SMTP password or Gmail 16-char App Password)
  SMTP_FROM  (optional — defaults to SMTP_USER)
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import smtplib
from email.message import EmailMessage

from fastapi import HTTPException

OTP_TTL_SECONDS = 600       # 10 minutes
RESET_TOKEN_TTL_SECONDS = 600
MAX_OTP_ATTEMPTS = 5


def get_smtp_config() -> dict:
    host = os.environ.get("SMTP_HOST", "smtp.gmail.com").strip() or "smtp.gmail.com"
    try:
        port = int(os.environ.get("SMTP_PORT", "587").strip() or "587")
    except ValueError:
        port = 587
    user = os.environ.get("SMTP_USER", "").strip()
    password = os.environ.get("SMTP_PASS", "").replace(" ", "").strip()
    sender = os.environ.get("SMTP_FROM", "").strip() or user
    return {"host": host, "port": port, "user": user, "pass": password, "from": sender}


def is_smtp_configured() -> bool:
    cfg = get_smtp_config()
    return bool(cfg["user"] and cfg["pass"])


def generate_otp() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_otp(email: str, otp: str, salt: str) -> str:
    raw = f"{email.strip().lower()}:{salt}:{otp.strip()}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def verify_otp_hash(email: str, otp: str, salt: str, expected_hash: str) -> bool:
    actual = hash_otp(email, otp, salt)
    return hmac.compare_digest(actual, expected_hash or "")


def send_otp_email(to_email: str, otp: str, user_name: str = "") -> None:
    """Send a crisp branded 6-digit password reset OTP email via SMTP TLS."""
    cfg = get_smtp_config()
    if not (cfg["user"] and cfg["pass"]):
        raise HTTPException(
            status_code=503,
            detail="Email OTP service is not configured on the server yet. Please configure SMTP_USER and SMTP_PASS.",
        )

    greeting = f"Hi {user_name}," if user_name else "Hi,"
    msg = EmailMessage()
    msg["Subject"] = f"{otp} is your Nexbodh Password Reset OTP"
    msg["From"] = f"Nexbodh <{cfg['from']}>"
    msg["To"] = to_email

    msg.set_content(
        f"{greeting}\n\n"
        f"Your 6-digit OTP to reset your Nexbodh password is: {otp}\n\n"
        "This code expires in 10 minutes. Do not share it with anyone.\n"
        "If you did not request a password reset, you can safely ignore this email.\n\n"
        "— Nexbodh Team"
    )
    msg.add_alternative(
        f"""\
<!doctype html>
<html>
  <body style="font-family:Inter,Arial,sans-serif;background:#f4f7f6;padding:24px;color:#141e24;">
    <div style="max-width:460px;margin:0 auto;background:#ffffff;border-radius:14px;padding:28px;border:1px solid #e2e8f0;">
      <div style="font-weight:800;font-size:20px;color:#0d5c54;margin-bottom:8px;">Nexbodh</div>
      <h2 style="margin:0 0 12px 0;font-size:18px;">Password Reset OTP</h2>
      <p style="margin:0 0 16px 0;font-size:14px;line-height:1.5;">{greeting}<br/>Use this 6-digit verification code to reset your Nexbodh password:</p>
      <div style="font-size:32px;font-weight:800;letter-spacing:8px;text-align:center;background:#edf7f5;color:#0d5c54;padding:16px;border-radius:10px;border:1px solid #b8e0d8;margin-bottom:16px;">{otp}</div>
      <p style="margin:0 0 8px 0;font-size:12.5px;color:#5f6c72;">This OTP expires in <strong>10 minutes</strong> and can only be used once. Do not share it with anyone.</p>
      <p style="margin:0;font-size:12px;color:#7a8890;">If you didn't request this, you can safely ignore this email.</p>
    </div>
  </body>
</html>
""",
        subtype="html",
    )

    try:
        if cfg["port"] == 465:
            with smtplib.SMTP_SSL(cfg["host"], cfg["port"], timeout=15) as server:
                server.login(cfg["user"], cfg["pass"])
                server.send_message(msg)
        else:
            with smtplib.SMTP(cfg["host"], cfg["port"], timeout=15) as server:
                server.ehlo()
                server.starttls()
                server.ehlo()
                server.login(cfg["user"], cfg["pass"])
                server.send_message(msg)
    except smtplib.SMTPAuthenticationError as exc:
        raise HTTPException(
            status_code=502,
            detail="Email server authentication failed. Check SMTP_USER and SMTP_PASS (use a Gmail App Password).",
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail="Could not send OTP email right now. Please try again in a moment.",
        ) from exc
