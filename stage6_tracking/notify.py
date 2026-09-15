"""Delivering a breach notification, and recording honestly what was delivered.

    python main.py breaches --notify          send anything outstanding
    python main.py breaches --notify --dry-run   show what would be sent

WHY A TRANSPORT LAYER RATHER THAN JUST smtplib. The register already knew who had to act
on each breach; what was missing was getting the message to them. That last step depends
entirely on the bank's own mail infrastructure, which this project cannot assume. So the
sending is a pluggable transport with three sinks:

    outbox  (default)  writes each notification to exports/breach_notifications/ as a
                       durable file, and records it as QUEUED - not as delivered. An
                       operator or a scheduled job posts them on. This is the honest
                       default: nothing is claimed to have arrived.
    smtp               sends by email when SMTP_HOST and NOTIFY_TO are configured, and
                       records SENT with the recipients and the server's response.
    none               records SKIPPED. For a machine that must not send anything.

THE RULE THIS FILE OBEYS: never record a notification as delivered unless a transport
actually accepted it. An alerting feature that logs success while sending nothing is worse
than having no alerting at all, because everybody then assumes somebody was told. Every
outcome - queued, sent, failed, skipped - is written to the breach row with its detail, so
"was anyone actually notified about this breach?" has an answer.
"""
from __future__ import annotations

import datetime as dt
import os
import smtplib
import ssl
from email.message import EmailMessage

from core.config import notify_settings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTBOX = os.path.join(ROOT, "exports", "breach_notifications")

# Delivery outcomes. Stored on the breach row so the register can be filtered by them.
QUEUED, SENT, FAILED, SKIPPED = "queued", "sent", "failed", "skipped"


def recipients_for(event, settings=None):
    """Who this breach goes to.

    The escalation route recorded on the threshold is prose - "IAM Forum; STRM dashboard;
    Red breaches to STRM and applicable risk committee" - not an address list, so it cannot
    be parsed into mailboxes. It is carried in the message BODY, where a human reads it,
    and the actual delivery goes to the configured distribution list. Guessing an address
    from a forum name would send governance mail to nobody, silently.
    """
    settings = settings or notify_settings()
    to = list(settings.default_to)
    owner = (event or {}).get("breach_owner") or ""
    # a breach owner recorded as an email address is used as well; a placeholder name is not
    if "@" in owner:
        cleaned = owner.split("[")[0].strip()
        if cleaned and cleaned not in to:
            to.append(cleaned)
    return to


def render(event):
    """The message. Plain text on purpose - it has to be readable in any client."""
    lines = [
        "BREACH: %s  period ending %s" % (event["indicator_id"], event["period_end"]),
        "",
        "Recorded value : %s %s" % (event.get("observed_value"), event.get("unit") or ""),
        "Status         : %s" % str(event.get("effective_band") or "").upper(),
    ]
    if event.get("escalation_trigger") == "persistent_amber":
        lines.append("Trigger        : escalated to Red after %s consecutive amber "
                     "period(s)" % event.get("amber_run"))
    else:
        lines.append("Trigger        : a single Red reading")
    lines += ["", "WHAT MUST HAPPEN"]
    for label, key in (("Breach action        ", "breach_action"),
                       ("Escalate to          ", "escalation_route"),
                       ("Accountable          ", "breach_owner"),
                       ("Residual-risk impact ", "residual_risk_consequence")):
        value = event.get(key)
        lines.append("  %s: %s" % (label, value if value else "NOT RECORDED - assign it"))
    if event.get("requires_reassessment"):
        lines += ["",
                  "A 5x5 IMPACT AND LIKELIHOOD REASSESSMENT IS REQUIRED before this breach",
                  "can be closed.",
                  "  " + str(event.get("reassessment_reason") or "")]
    lines += [
        "",
        "This breach was raised automatically from a recorded value. It remains OPEN until",
        "a named person acknowledges it:",
        "    python main.py breaches --ack %s --by \"your name\"" % event["event_id"],
        "",
        "Reference: %s" % event["event_id"],
    ]
    return "\n".join(lines)


def subject(event):
    band = str(event.get("effective_band") or "").upper()
    return "[UC-33 %s] %s - period ending %s" % (band, event["indicator_id"],
                                                 event["period_end"])


# ---------------------------------------------------------------- transports
def _send_outbox(event, to, settings):
    """Write the notification where something else can pick it up. Records QUEUED."""
    os.makedirs(OUTBOX, exist_ok=True)
    path = os.path.join(OUTBOX, "%s.txt" % event["event_id"])
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(("To: %s\n" % ", ".join(to)) if to
                 else "To: (no recipients configured - set NOTIFY_TO)\n")
        fh.write("Subject: %s\n\n" % subject(event))
        fh.write(render(event))
        fh.write("\n")
    return QUEUED, ("written to %s. NOT delivered - the outbox transport queues for "
                    "collection. Set NOTIFY_TRANSPORT=smtp to send."
                    % os.path.relpath(path, ROOT))


def _send_smtp(event, to, settings):
    """Send by email. Records SENT only if the server accepted it."""
    if not settings.smtp_host:
        return FAILED, "NOTIFY_TRANSPORT=smtp but SMTP_HOST is not set"
    if not to:
        return FAILED, "NOTIFY_TRANSPORT=smtp but no recipients are configured (NOTIFY_TO)"

    message = EmailMessage()
    message["From"] = settings.smtp_from or settings.smtp_user or "uc33@localhost"
    message["To"] = ", ".join(to)
    message["Subject"] = subject(event)
    message.set_content(render(event))

    try:
        if settings.smtp_use_ssl:
            server = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port,
                                      timeout=settings.smtp_timeout,
                                      context=ssl.create_default_context())
        else:
            server = smtplib.SMTP(settings.smtp_host, settings.smtp_port,
                                  timeout=settings.smtp_timeout)
        with server:
            if settings.smtp_use_tls and not settings.smtp_use_ssl:
                server.starttls(context=ssl.create_default_context())
            if settings.smtp_user:
                server.login(settings.smtp_user, settings.smtp_password)
            refused = server.send_message(message)
        if refused:
            return FAILED, "the server refused: %s" % refused
        return SENT, "delivered to %s via %s" % (", ".join(to), settings.smtp_host)
    except Exception as exc:                                   # noqa: BLE001
        # A failure must be RECORDED, not raised: one unreachable mail server must not stop
        # the rest of the register being notified, and the failure has to be visible later.
        return FAILED, "%s: %s" % (type(exc).__name__, str(exc)[:200])


TRANSPORTS = {"outbox": _send_outbox, "smtp": _send_smtp}


def notify(event, settings=None, dry_run=False):
    """Deliver one breach notification. Returns (status, detail, recipients)."""
    settings = settings or notify_settings()
    to = recipients_for(event, settings)

    if settings.transport == "none":
        return SKIPPED, "NOTIFY_TRANSPORT=none - nothing is sent from this machine", to
    if dry_run:
        return SKIPPED, ("dry run: would send to %s via %s"
                         % (", ".join(to) or "(no recipients)", settings.transport)), to

    sender = TRANSPORTS.get(settings.transport)
    if sender is None:
        return FAILED, ("unknown NOTIFY_TRANSPORT %r - expected one of outbox, smtp, none"
                        % settings.transport), to
    status, detail = sender(event, to, settings)
    return status, detail, to
