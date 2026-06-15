#!/usr/bin/env python3
"""Unit tests for resilient clock-skew correction in edge_tts.drm.DRM.

These tests are self-contained: they do not hit the network. They mock the
403 ``ClientResponseError`` that Microsoft returns when the Sec-MS-GEC token
is out of its accepted time window, and exercise the skew-correction logic
directly. ``handle_client_response_error`` only reads ``error.headers``, so a
small ``Exception`` subclass that exposes ``headers``/``status`` is enough to
stand in for ``aiohttp.ClientResponseError`` (and it supports ``raise ... from``).

Run with:  python tests/test_drm_skew.py
       or:  python -m unittest tests.test_drm_skew
"""

import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

# Make the package importable without installing it.
sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
)

from edge_tts import drm  # noqa: E402
from edge_tts.drm import DRM, SkewAdjustmentError  # noqa: E402


class _FakeResponseError(Exception):
    """Minimal stand-in for aiohttp.ClientResponseError.

    Only ``headers`` is consulted by ``handle_client_response_error``; ``status``
    is included for realism. Being an ``Exception`` lets it be used as the cause
    in ``raise SkewAdjustmentError(...) from e``.
    """

    def __init__(self, headers, status=403):
        super().__init__("Forbidden")
        self.headers = headers
        self.status = status


def _server_date_offset_by(seconds):
    """Return an RFC 2616 Date header value offset from 'now' by ``seconds``.

    ``email.utils.format_datetime(..., usegmt=True)`` produces a locale-independent
    RFC-compliant value such as 'Tue, 15 Jun 2026 12:00:00 GMT'.
    """
    when = datetime.now(timezone.utc) + timedelta(seconds=seconds)
    return format_datetime(when, usegmt=True)


class ResilientClockSkewTest(unittest.TestCase):
    def setUp(self):
        # DRM holds skew state in class attributes (process-global), so reset
        # before each test to avoid cross-test contamination.
        DRM.clock_skew_seconds = 0.0
        DRM.last_known_good_skew_seconds = None
        # Preserve and restore the module-level conservative fallback so tests
        # that change it do not leak into others.
        self._orig_conservative = drm.CONSERVATIVE_SKEW_FALLBACK_SECONDS
        drm.CONSERVATIVE_SKEW_FALLBACK_SECONDS = 0.0

    def tearDown(self):
        drm.CONSERVATIVE_SKEW_FALLBACK_SECONDS = self._orig_conservative

    def test_large_skew_over_120s_is_corrected_from_date_header(self):
        """A >120s clock skew is corrected from the server Date header and
        remembered as the last known good correction."""
        offset = 600.0  # 10 minutes ahead — comfortably over the 120s threshold
        error = _FakeResponseError({"Date": _server_date_offset_by(offset)})

        DRM.handle_client_response_error(error)

        self.assertGreater(
            DRM.clock_skew_seconds,
            120.0,
            "skew correction should reflect the >120s server/client gap",
        )
        self.assertAlmostEqual(DRM.clock_skew_seconds, offset, delta=5.0)
        self.assertEqual(
            DRM.last_known_good_skew_seconds,
            DRM.clock_skew_seconds,
            "a successful correction must be recorded as last known good",
        )

    def test_missing_date_falls_back_to_last_known_good(self):
        """After a good correction, a later 403 whose response lacks a Date
        header must NOT hard-fail: it restores the last known good skew so the
        caller can retry (this is the exact Docker clock-jitter outage case)."""
        # First, a normal correction so we have a last known good value.
        DRM.handle_client_response_error(
            _FakeResponseError({"Date": _server_date_offset_by(600.0)})
        )
        good = DRM.last_known_good_skew_seconds
        self.assertIsNotNone(good)

        # Simulate the skew being perturbed before the next request.
        DRM.clock_skew_seconds = 0.0

        # A follow-up 403 with no Date header at all.
        DRM.handle_client_response_error(_FakeResponseError(None))

        self.assertEqual(
            DRM.clock_skew_seconds,
            good,
            "missing Date header should restore the last known good skew",
        )

    def test_no_date_and_no_history_raises_clear_error(self):
        """With no Date header and no prior correction and no conservative
        fallback, fail with an actionable error rather than a bare one."""
        with self.assertRaises(SkewAdjustmentError) as ctx:
            DRM.handle_client_response_error(_FakeResponseError(None))

        message = str(ctx.exception).lower()
        self.assertIn("clock", message)
        self.assertIn("ntp", message)

    def test_conservative_fallback_used_when_configured(self):
        """When a conservative fixed offset is configured and there is no last
        known good value, it is applied instead of raising."""
        drm.CONSERVATIVE_SKEW_FALLBACK_SECONDS = 90.0

        DRM.handle_client_response_error(_FakeResponseError(None))

        self.assertEqual(DRM.clock_skew_seconds, 90.0)

    def test_unparseable_date_reports_parse_failure(self):
        """An unparseable Date header with no fallback raises an error that
        explains the parse failure."""
        error = _FakeResponseError({"Date": "definitely not a date"})

        with self.assertRaises(SkewAdjustmentError) as ctx:
            DRM.handle_client_response_error(error)

        self.assertIn("could not be parsed", str(ctx.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
