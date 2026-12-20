"""Optional email alert to counselors when a crisis alert is raised.

Off unless SMTP settings are in .env (see .env.example). Works with Gmail using an App password.
Privacy by design: the email only says THAT a student needs attention, with their name and a link.
It never contains what the student wrote; the counselor reads that after logging in.
Sending runs in a background thread so the student's page never waits for, or fails because of, email.
"""
import os
import smtplib
import sys
import threading
from email.message import EmailMessage


def settings():
    host = os.environ.get("SMTP_HOST", "").strip()
    to = [a.strip() for a in os.environ.get("ALERT_EMAIL_TO", "").split(",") if a.strip()]
    if not host or not to:
        return None
    user = os.environ.get("SMTP_USER", "").strip()
    return {"host": host, "port": int(os.environ.get("SMTP_PORT", "587") or 587), "user": user,
            "password": os.environ.get("SMTP_PASSWORD", ""), "to": to,
            "sender": os.environ.get("ALERT_EMAIL_FROM", "").strip() or user,
            "app_url": os.environ.get("APP_URL", "").strip().rstrip("/")}


def enabled():
    return settings() is not None


def build_message(cfg, student_name, student_id, source, when):
    msg = EmailMessage()
    msg["Subject"] = f"MindTrack: crisis alert for {student_name}"
    msg["From"] = cfg["sender"]
    msg["To"] = ", ".join(cfg["to"])
    link = f"{cfg['app_url']}/counselor/students/{student_id}" if cfg["app_url"] else "the MindTrack counselor page"
    msg.set_content(
        f"A new crisis alert was raised for {student_name} ({'from the chat' if source == 'chat' else 'from a check-in'}) at {when}.\n\n"
        f"Please log in and follow up today: {link}\n\n"
        "For privacy, this email does not include what the student wrote.\n"
        "Helplines to share: Befrienders KL 03-7627 2929 (24 hours), Talian Kasih 15999, Emergency 999.\n")
    return msg


def send(msg, cfg):
    if cfg["port"] == 465:  # SSL from the start (some providers use this port)
        server = smtplib.SMTP_SSL(cfg["host"], cfg["port"], timeout=15)
    else:                   # 587 (Gmail): plain connection upgraded with STARTTLS
        server = smtplib.SMTP(cfg["host"], cfg["port"], timeout=15)
    with server as s:
        s.ehlo()
        if s.has_extn("starttls"):
            s.starttls()
            s.ehlo()
        if cfg["user"]:
            s.login(cfg["user"], cfg["password"])
        s.send_message(msg)


def crisis_alert(student_name, student_id, source, when, background=True):
    """Email the counselors about a new crisis alert. Returns False when email is not set up."""
    cfg = settings()
    if cfg is None:
        return False
    msg = build_message(cfg, student_name, student_id, source, when)

    def run():
        try:
            send(msg, cfg)
        except Exception as e:  # email must never break the app; log it for the developer
            print(f"[MindTrack] Crisis email could not be sent: {e}", file=sys.stderr, flush=True)

    if background:
        threading.Thread(target=run, daemon=True).start()
    else:
        run()
    return True
