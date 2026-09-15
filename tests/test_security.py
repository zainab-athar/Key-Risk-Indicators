"""API authentication, identity attribution and rate limiting.

The point of the whole system is an audit trail: which human accepted which indicator, and
who committed to which threshold. That is worthless if the signature is self-asserted, and
it WAS - `reviewer` and `chosen_by` were free text in the request body, so anyone who could
reach the port could record a governance decision under any name. These tests pin the
replacement: the recorded name comes from the authenticated principal and the body value is
ignored.

Rate limiting is tested alongside it because the two model-backed routes are a COST surface
as well as an audit one: one search is one model call and one duplicate scan is roughly a
dozen.

No server is started - these exercise the units directly, so the suite stays offline.
"""
import unittest

from api.errors import ValidationError
from api.security import (ANONYMOUS, API_KEY_HEADER, Authenticator, Principal, RateLimiter,
                          RateLimitedError, UnauthorisedError, attribute)

_KEYS = {"k-alpha": "a.khan", "k-beta": "z.athar"}


class KeyAuthentication(unittest.TestCase):
    def setUp(self):
        self.auth = Authenticator(keys=dict(_KEYS))

    def test_a_valid_key_resolves_to_its_principal(self):
        self.assertEqual(self.auth.resolve("k-alpha"), Principal("a.khan", True))

    def test_surrounding_whitespace_in_the_header_is_tolerated(self):
        self.assertEqual(self.auth.resolve("  k-alpha  ").name, "a.khan")

    def test_a_missing_header_is_rejected(self):
        with self.assertRaises(UnauthorisedError) as caught:
            self.auth.resolve(None)
        self.assertEqual(caught.exception.status_code, 401)

    def test_an_empty_header_is_rejected(self):
        with self.assertRaises(UnauthorisedError):
            self.auth.resolve("")

    def test_an_unrecognised_key_is_rejected(self):
        with self.assertRaises(UnauthorisedError):
            self.auth.resolve("k-not-issued")

    def test_the_rejection_advertises_the_scheme(self):
        # a 401 with no WWW-Authenticate leaves a client guessing how to authenticate
        with self.assertRaises(UnauthorisedError) as caught:
            self.auth.resolve(None)
        self.assertEqual(caught.exception.headers.get("WWW-Authenticate"), API_KEY_HEADER)

    def test_the_key_itself_never_appears_in_the_client_facing_message(self):
        with self.assertRaises(UnauthorisedError) as caught:
            self.auth.resolve("k-secret-value")
        self.assertNotIn("k-secret-value", str(caught.exception))

    def test_a_key_with_no_principal_name_still_works(self):
        auth = Authenticator(keys={"k-plain": ""})
        self.assertTrue(auth.resolve("k-plain").authenticated)


class OpenMode(unittest.TestCase):
    """No API_KEYS configured - a localhost pilot, and it must be obvious that it is one."""

    def setUp(self):
        self.auth = Authenticator(keys={})

    def test_it_reports_that_authentication_is_disabled(self):
        self.assertFalse(self.auth.enabled)
        self.assertEqual(self.auth.principal_count, 0)

    def test_every_caller_is_anonymous_and_unauthenticated(self):
        principal = self.auth.resolve(None)
        self.assertEqual(principal.name, ANONYMOUS)
        self.assertFalse(principal.authenticated)
        self.assertTrue(principal.is_anonymous)

    def test_a_presented_key_does_not_confer_authentication(self):
        # with no keys configured there is nothing to check a key against, so presenting
        # one must not be mistaken for having proved anything
        self.assertFalse(self.auth.resolve("k-anything").authenticated)


class IdentityAttribution(unittest.TestCase):
    def test_the_authenticated_principal_overrides_the_request_body(self):
        principal = Principal("a.khan", True)
        self.assertEqual(attribute(principal, "the CEO", "reviewer"), "a.khan",
                         "a signature in an audit trail may not be self-asserted")

    def test_a_matching_body_value_is_accepted_unchanged(self):
        self.assertEqual(attribute(Principal("a.khan", True), "a.khan", "reviewer"),
                         "a.khan")

    def test_an_omitted_body_value_is_fine_when_authenticated(self):
        self.assertEqual(attribute(Principal("a.khan", True), None, "reviewer"), "a.khan")

    def test_in_open_mode_a_submitted_name_is_marked_unverified(self):
        recorded = attribute(Principal(ANONYMOUS, False), "a.khan", "reviewer")
        self.assertIn("a.khan", recorded)
        self.assertIn("unverified", recorded,
                      "an unproven name must never read like an authenticated one")

    def test_in_open_mode_an_omitted_name_is_refused(self):
        # otherwise a decision lands in the trail signed by nobody at all
        with self.assertRaises(ValidationError) as caught:
            attribute(Principal(ANONYMOUS, False), None, "reviewer")
        self.assertEqual(caught.exception.status_code, 422)
        self.assertIn("reviewer", str(caught.exception))

    def test_a_whitespace_only_name_counts_as_omitted(self):
        with self.assertRaises(ValidationError):
            attribute(Principal(ANONYMOUS, False), "   ", "chosen_by")


class RateLimiting(unittest.TestCase):
    def test_calls_within_the_limit_are_allowed(self):
        limiter = RateLimiter(limit=3, window_seconds=60)
        for _ in range(3):
            limiter.check("a.khan", "search")

    def test_the_call_past_the_limit_is_refused(self):
        limiter = RateLimiter(limit=2, window_seconds=60)
        limiter.check("a.khan", "search")
        limiter.check("a.khan", "search")
        with self.assertRaises(RateLimitedError) as caught:
            limiter.check("a.khan", "search")
        self.assertEqual(caught.exception.status_code, 429)

    def test_the_refusal_says_when_to_retry(self):
        # a 429 without Retry-After gives a client no way to back off correctly
        limiter = RateLimiter(limit=1, window_seconds=60)
        limiter.check("a.khan", "search")
        with self.assertRaises(RateLimitedError) as caught:
            limiter.check("a.khan", "search")
        retry_after = caught.exception.headers.get("Retry-After")
        self.assertTrue(retry_after and retry_after.isdigit(), retry_after)

    def test_principals_are_counted_separately(self):
        limiter = RateLimiter(limit=1, window_seconds=60)
        limiter.check("a.khan", "search")
        limiter.check("z.athar", "search")          # must not be affected by a.khan

    def test_buckets_are_counted_separately(self):
        # exhausting the search budget must not block a duplicate scan
        limiter = RateLimiter(limit=1, window_seconds=60)
        limiter.check("a.khan", "search")
        limiter.check("a.khan", "duplicate_scan")

    def test_a_limit_of_zero_disables_the_check(self):
        limiter = RateLimiter(limit=0, window_seconds=60)
        for _ in range(50):
            limiter.check("a.khan", "search")

    def test_expired_hits_stop_counting(self):
        # a zero-length window means every previous hit is already outside it
        limiter = RateLimiter(limit=1, window_seconds=0)
        for _ in range(5):
            limiter.check("a.khan", "search")


class RoutesRequireAPrincipal(unittest.TestCase):
    """Auth is declared on the ROUTER, so a new route cannot silently be added without it."""

    def test_every_api_route_except_health_requires_a_principal(self):
        from api.app import create_app

        unprotected = []
        for route in create_app().routes:
            path = str(getattr(route, "path", ""))
            if not getattr(route, "methods", None) or not path.startswith("/api"):
                continue
            declared = str(getattr(route, "dependant", ""))
            deps = str([getattr(d.call, "__name__", "") for d in route.dependant.dependencies])
            if "current_principal" not in declared and "current_principal" not in deps:
                unprotected.append(f"{sorted(route.methods)} {path}")
        # /api/health is deliberately open: a load-balancer probe has no key to present,
        # and a readiness check that returns 401 is useless. It exposes no risk, indicator
        # or decision data.
        self.assertEqual(unprotected, ["['GET'] /api/health"],
                         f"unexpected unauthenticated route(s): {unprotected}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
