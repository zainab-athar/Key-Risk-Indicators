"""Does a breach notification actually get delivered, and is the outcome recorded honestly?

The point of these tests is one rule: NEVER record a notification as delivered unless a
transport accepted it. An alerting feature that logs success while sending nothing is worse
than no alerting, because everyone then assumes somebody was told. So the assertions here
are mostly about the STATUS that comes back - queued is not sent, a failure is recorded
rather than raised, and a dry run changes nothing.

No database, no network, no mail server. The SMTP transport is exercised against a stub
that records what it was handed.
"""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.config import NotifySettings                          # noqa: E402
from stage6_tracking import notify                              # noqa: E402


def an_event(**over):
    event = {
        "event_id": "BE-20260828-001",
        "indicator_id": "IAM-KRI-008",
        "period_end": "2026-07-31",
        "observed_value": 14.0,
        "unit": "percent",
        "recorded_band": "red",
        "effective_band": "red",
        "escalation_trigger": "single_red",
        "amber_run": 0,
        "requires_reassessment": 1,
        "reassessment_reason": "A Red on this indicator carries regulatory impact.",
        "breach_action": "Escalate to the IAM Forum within one business day.",
        "escalation_route": "IAM Forum; STRM dashboard; Red breaches to STRM.",
        "breach_owner": "Head of IAM",
        "residual_risk_consequence": "Unremediated privileged access persists.",
        "status": "open",
        "notification_status": "pending",
        "notification_attempts": 0,
    }
    event.update(over)
    return event


def settings(**over):
    base = {"transport": "outbox", "default_to": ["strm@bank.example"],
            "smtp_host": None, "smtp_port": 587, "smtp_user": None,
            "smtp_password": None, "smtp_from": None, "smtp_use_tls": True,
            "smtp_use_ssl": False, "smtp_timeout": 20.0}
    base.update(over)
    return NotifySettings(**base)


# =====================================================================================
class MessageContent(unittest.TestCase):
    """What the recipient actually reads."""

    def test_the_message_names_the_indicator_period_and_value(self):
        body = notify.render(an_event())
        self.assertIn("IAM-KRI-008", body)
        self.assertIn("2026-07-31", body)
        self.assertIn("14.0", body)
        self.assertIn("RED", body)

    def test_the_message_carries_the_breach_action_and_escalation_route(self):
        """The escalation route is prose that cannot be parsed into mailboxes, so if it is
        not in the body the recipient has no idea who else must be told."""
        body = notify.render(an_event())
        self.assertIn("IAM Forum", body)
        self.assertIn("one business day", body)
        self.assertIn("Head of IAM", body)

    def test_a_missing_field_says_so_rather_than_printing_nothing(self):
        body = notify.render(an_event(residual_risk_consequence=None))
        self.assertIn("NOT RECORDED", body)

    def test_the_reassessment_obligation_appears_when_it_is_required(self):
        body = notify.render(an_event())
        self.assertIn("5x5", body)
        self.assertIn("regulatory impact", body)

    def test_no_reassessment_text_when_none_is_required(self):
        body = notify.render(an_event(requires_reassessment=0, reassessment_reason=None))
        self.assertNotIn("5x5", body)

    def test_a_persistent_amber_escalation_says_so_not_a_single_red(self):
        body = notify.render(an_event(recorded_band="amber",
                                      escalation_trigger="persistent_amber", amber_run=3))
        self.assertIn("3 consecutive amber", body)
        self.assertNotIn("a single Red reading", body)

    def test_the_message_tells_the_reader_how_to_acknowledge(self):
        body = notify.render(an_event())
        self.assertIn("breaches --ack BE-20260828-001", body)

    def test_the_subject_carries_the_band_and_the_indicator(self):
        line = notify.subject(an_event())
        self.assertIn("RED", line)
        self.assertIn("IAM-KRI-008", line)


# =====================================================================================
class Recipients(unittest.TestCase):

    def test_the_configured_distribution_list_is_used(self):
        self.assertEqual(["strm@bank.example"],
                         notify.recipients_for(an_event(), settings()))

    def test_a_breach_owner_that_is_an_address_is_added(self):
        to = notify.recipients_for(an_event(breach_owner="ciso@bank.example"), settings())
        self.assertIn("ciso@bank.example", to)
        self.assertIn("strm@bank.example", to)

    def test_a_breach_owner_that_is_a_job_title_is_not_guessed_at(self):
        """"Head of IAM" is not an address. Inventing one would send governance mail into
        a black hole and record it as sent."""
        to = notify.recipients_for(an_event(breach_owner="Head of IAM"), settings())
        self.assertEqual(["strm@bank.example"], to)

    def test_an_unconfirmed_placeholder_marker_is_stripped_from_the_address(self):
        to = notify.recipients_for(
            an_event(breach_owner="ciso@bank.example [** UNCONFIRMED **]"), settings())
        self.assertIn("ciso@bank.example", to)

    def test_the_same_address_is_not_added_twice(self):
        to = notify.recipients_for(an_event(breach_owner="strm@bank.example"), settings())
        self.assertEqual(1, len(to))


# =====================================================================================
class OutboxTransport(unittest.TestCase):
    """The default. Its entire job is to be honest about not having delivered anything."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.original = notify.OUTBOX
        notify.OUTBOX = self.tmp

    def tearDown(self):
        notify.OUTBOX = self.original
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_the_outbox_records_QUEUED_and_never_SENT(self):
        status, detail, to = notify.notify(an_event(), settings(transport="outbox"))
        self.assertEqual(notify.QUEUED, status)
        self.assertNotEqual(notify.SENT, status)

    def test_the_detail_says_in_words_that_it_was_not_delivered(self):
        """A reader of the register must not have to know what "queued" implies."""
        _, detail, _ = notify.notify(an_event(), settings(transport="outbox"))
        self.assertIn("NOT delivered", detail)

    def test_a_file_is_actually_written_and_contains_the_message(self):
        notify.notify(an_event(), settings(transport="outbox"))
        path = os.path.join(self.tmp, "BE-20260828-001.txt")
        self.assertTrue(os.path.exists(path))
        with open(path, encoding="utf-8") as fh:
            content = fh.read()
        self.assertIn("IAM-KRI-008", content)
        self.assertIn("To: strm@bank.example", content)
        self.assertIn("Subject:", content)

    def test_the_outbox_queues_even_with_no_recipients_configured(self):
        """Losing the message because nobody set NOTIFY_TO would be the worst outcome. The
        file is still written so the breach is recoverable."""
        status, _, to = notify.notify(an_event(breach_owner="Head of IAM"),
                                      settings(default_to=[]))
        self.assertEqual(notify.QUEUED, status)
        self.assertEqual([], to)
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "BE-20260828-001.txt")))


# =====================================================================================
class StubSMTP:
    """Stands in for smtplib.SMTP. Records what it was asked to do."""
    instances = []

    def __init__(self, host, port, timeout=None, context=None):
        self.host, self.port = host, port
        self.messages, self.started_tls, self.logged_in = [], False, None
        self.refuse = {}
        StubSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def starttls(self, context=None):
        self.started_tls = True

    def login(self, user, password):
        self.logged_in = (user, password)

    def send_message(self, message):
        self.messages.append(message)
        return self.refuse


class BrokenSMTP:
    def __init__(self, *a, **k):
        raise OSError("Connection refused")


class SmtpTransport(unittest.TestCase):

    def setUp(self):
        StubSMTP.instances = []
        self.original = notify.smtplib.SMTP
        notify.smtplib.SMTP = StubSMTP

    def tearDown(self):
        notify.smtplib.SMTP = self.original

    def cfg(self, **over):
        base = {"transport": "smtp", "smtp_host": "mail.bank.example",
                "smtp_from": "uc33@bank.example"}
        base.update(over)
        return settings(**base)

    def test_a_successful_send_records_SENT(self):
        status, detail, to = notify.notify(an_event(), self.cfg())
        self.assertEqual(notify.SENT, status)
        self.assertIn("strm@bank.example", detail)

    def test_the_message_reaches_the_server_with_subject_and_body(self):
        notify.notify(an_event(), self.cfg())
        sent = StubSMTP.instances[0].messages[0]
        self.assertIn("IAM-KRI-008", sent["Subject"])
        self.assertEqual("strm@bank.example", sent["To"])
        self.assertEqual("uc33@bank.example", sent["From"])
        self.assertIn("Head of IAM", sent.get_content())

    def test_tls_is_started_when_configured(self):
        notify.notify(an_event(), self.cfg(smtp_use_tls=True))
        self.assertTrue(StubSMTP.instances[0].started_tls)

    def test_credentials_are_used_only_when_a_user_is_configured(self):
        notify.notify(an_event(), self.cfg())
        self.assertIsNone(StubSMTP.instances[0].logged_in)
        notify.notify(an_event(), self.cfg(smtp_user="svc", smtp_password="pw"))
        self.assertEqual(("svc", "pw"), StubSMTP.instances[1].logged_in)

    def test_smtp_with_no_host_configured_records_FAILED_not_SENT(self):
        status, detail, _ = notify.notify(an_event(), self.cfg(smtp_host=None))
        self.assertEqual(notify.FAILED, status)
        self.assertIn("SMTP_HOST", detail)

    def test_smtp_with_no_recipients_records_FAILED_not_SENT(self):
        """Sending to nobody must not be reported as a successful notification."""
        status, detail, _ = notify.notify(an_event(breach_owner="Head of IAM"),
                                         self.cfg(default_to=[]))
        self.assertEqual(notify.FAILED, status)
        self.assertIn("NOTIFY_TO", detail)

    def test_an_unreachable_server_is_RECORDED_as_FAILED_and_does_not_raise(self):
        """One dead mail server must not stop the rest of the register being notified."""
        notify.smtplib.SMTP = BrokenSMTP
        status, detail, _ = notify.notify(an_event(), self.cfg())
        self.assertEqual(notify.FAILED, status)
        self.assertIn("Connection refused", detail)

    def test_a_recipient_the_server_refuses_is_FAILED_not_SENT(self):
        def refusing(*a, **k):
            stub = StubSMTP(*a, **k)
            stub.refuse = {"strm@bank.example": (550, b"unknown user")}
            return stub
        notify.smtplib.SMTP = refusing
        status, detail, _ = notify.notify(an_event(), self.cfg())
        self.assertEqual(notify.FAILED, status)
        self.assertIn("refused", detail)


# =====================================================================================
class TransportSelection(unittest.TestCase):

    def test_transport_none_records_SKIPPED_and_sends_nothing(self):
        status, detail, _ = notify.notify(an_event(), settings(transport="none"))
        self.assertEqual(notify.SKIPPED, status)
        self.assertIn("nothing is sent", detail.lower())

    def test_an_unknown_transport_is_FAILED_and_names_the_valid_ones(self):
        """Silently falling back to a working transport would send governance mail the
        operator did not ask for; silently sending nothing would be worse."""
        status, detail, _ = notify.notify(an_event(), settings(transport="teams"))
        self.assertEqual(notify.FAILED, status)
        self.assertIn("outbox", detail)
        self.assertIn("smtp", detail)

    def test_a_dry_run_sends_nothing_even_with_a_live_transport(self):
        StubSMTP.instances = []
        original = notify.smtplib.SMTP
        notify.smtplib.SMTP = StubSMTP
        try:
            status, detail, to = notify.notify(
                an_event(), settings(transport="smtp", smtp_host="mail.bank.example"),
                dry_run=True)
        finally:
            notify.smtplib.SMTP = original
        self.assertEqual(notify.SKIPPED, status)
        self.assertIn("would send", detail)
        self.assertEqual([], StubSMTP.instances, "a dry run must not open a connection")

    def test_a_dry_run_still_reports_who_it_would_have_gone_to(self):
        _, detail, to = notify.notify(an_event(), settings(), dry_run=True)
        self.assertEqual(["strm@bank.example"], to)
        self.assertIn("strm@bank.example", detail)


# =====================================================================================
class WhatGetsRetried(unittest.TestCase):
    """The retry rule, tested as the SQL predicate that implements it.

    A FAILED notification must be attempted again - a mail server that was down when the
    breach was raised must not mean nobody is ever told. A SENT or QUEUED one must not,
    because re-sending the same breach on every run trains people to ignore it.
    """

    def setUp(self):
        from stage6_tracking import breach
        self.breach = breach

    def _predicate(self):
        import inspect
        return inspect.getsource(self.breach.pending_notification)

    def test_pending_and_failed_are_retried(self):
        sql = self._predicate()
        self.assertIn("'pending'", sql)
        self.assertIn("'failed'", sql)

    def test_sent_and_queued_are_not_resent(self):
        sql = self._predicate()
        self.assertNotIn("'sent'", sql)
        self.assertNotIn("'queued'", sql)

    def test_closed_breaches_are_not_notified(self):
        self.assertIn("status <> 'closed'", self._predicate())

    def test_recording_an_outcome_increments_the_attempt_count(self):
        """Without this, a repeatedly failing notification looks like a first attempt
        forever and nobody escalates the delivery problem itself."""
        import inspect
        sql = inspect.getsource(self.breach.record_notification)
        self.assertIn("notification_attempts + 1", sql)


if __name__ == "__main__":
    unittest.main(verbosity=2)
