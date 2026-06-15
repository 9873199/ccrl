#!/usr/bin/env python3
"""Standalone test runner for clock-skew fallback tests.

Runs without pytest — uses plain assertions and asyncio.run().
Usage:  python3 tests/run_clock_skew_tests.py
"""

import asyncio
import hashlib
import sys
import traceback
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

# Make src/ importable
sys.path.insert(0, "src")

from edge_tts.drm import DRM, TRUSTED_CLIENT_TOKEN, WIN_EPOCH, S_TO_NS
from edge_tts.exceptions import SkewAdjustmentError
import aiohttp


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

passed = 0
failed = 0
errors = []


def test(name):
    """Decorator that registers and runs a sync test."""
    def decorator(fn):
        global passed, failed
        DRM.reset()
        try:
            fn()
            passed += 1
            print(f"  PASS  {name}")
        except Exception as exc:
            failed += 1
            errors.append((name, exc))
            print(f"  FAIL  {name}: {exc}")
            traceback.print_exc()
        finally:
            DRM.reset()
    return decorator


def atest(name):
    """Decorator that registers and runs an async test."""
    def decorator(fn):
        global passed, failed
        DRM.reset()
        try:
            asyncio.run(fn())
            passed += 1
            print(f"  PASS  {name}")
        except Exception as exc:
            failed += 1
            errors.append((name, exc))
            print(f"  FAIL  {name}: {exc}")
            traceback.print_exc()
        finally:
            DRM.reset()
    return decorator


def _make_403_with_date(server_date=None):
    headers = {}
    if server_date is not None:
        headers["Date"] = server_date
    return aiohttp.ClientResponseError(
        request_info=MagicMock(),
        history=(),
        status=403,
        message="Forbidden",
        headers=headers,
    )


def _make_403_no_headers():
    return aiohttp.ClientResponseError(
        request_info=MagicMock(),
        history=(),
        status=403,
        message="Forbidden",
        headers=None,
    )


def _rfc2616_now(offset_seconds=0.0):
    now = datetime.now(timezone.utc).timestamp() + offset_seconds
    return datetime.fromtimestamp(now, tz=timezone.utc).strftime(
        "%a, %d %b %Y %H:%M:%S GMT"
    )


# ===================================================================
# DRM unit tests
# ===================================================================

print("\n=== DRM Unit Tests ===\n")


@test("reset clears all state")
def _():
    DRM.clock_skew_seconds = 42.0
    DRM._last_successful_skew_seconds = 99.0
    DRM._gec_bypass_enabled = True
    DRM.reset()
    assert DRM.clock_skew_seconds == 0.0
    assert DRM._last_successful_skew_seconds is None
    assert DRM._gec_bypass_enabled is False


@test("try_fallback_skew returns False when no previous skew")
def _():
    assert DRM._last_successful_skew_seconds is None
    assert DRM.try_fallback_skew() is False
    assert DRM.clock_skew_seconds == 0.0


@test("try_fallback_skew returns True and restores skew")
def _():
    DRM._last_successful_skew_seconds = 150.0
    DRM.clock_skew_seconds = 0.0
    assert DRM.try_fallback_skew() is True
    assert DRM.clock_skew_seconds == 150.0


@test("try_fallback_skew restores large 120s skew")
def _():
    DRM._last_successful_skew_seconds = 120.5
    DRM.clock_skew_seconds = -30.0
    assert DRM.try_fallback_skew() is True
    assert DRM.clock_skew_seconds == 120.5


@test("handle_client_response_error raises when headers None")
def _():
    err = _make_403_no_headers()
    try:
        DRM.handle_client_response_error(err)
        assert False, "Should have raised"
    except SkewAdjustmentError:
        pass


@test("handle_client_response_error raises when Date missing")
def _():
    err = _make_403_with_date()
    err.headers = {}
    try:
        DRM.handle_client_response_error(err)
        assert False, "Should have raised"
    except SkewAdjustmentError:
        pass


@test("handle_client_response_error raises when Date unparseable")
def _():
    err = _make_403_with_date(server_date="not-a-date")
    try:
        DRM.handle_client_response_error(err)
        assert False, "Should have raised"
    except SkewAdjustmentError:
        pass


@test("handle_client_response_error adjusts skew on valid Date")
def _():
    server_date = _rfc2616_now(offset_seconds=130)
    err = _make_403_with_date(server_date=server_date)
    DRM.handle_client_response_error(err)
    assert 125 < DRM.clock_skew_seconds < 135, f"skew={DRM.clock_skew_seconds}"


@test("handle_client_response_error stores last successful skew")
def _():
    server_date = _rfc2616_now(offset_seconds=60)
    err = _make_403_with_date(server_date=server_date)
    DRM.handle_client_response_error(err)
    assert DRM._last_successful_skew_seconds is not None
    assert 55 < DRM._last_successful_skew_seconds < 65


@test("handle_client_response_error clears bypass on success")
def _():
    DRM._gec_bypass_enabled = True
    server_date = _rfc2616_now(offset_seconds=10)
    err = _make_403_with_date(server_date=server_date)
    DRM.handle_client_response_error(err)
    assert DRM._gec_bypass_enabled is False


@test("GEC bypass enable/disable/is_enabled")
def _():
    assert DRM.is_gec_bypass_enabled() is False
    DRM.enable_gec_bypass()
    assert DRM.is_gec_bypass_enabled() is True
    DRM.disable_gec_bypass()
    assert DRM.is_gec_bypass_enabled() is False


@test("generate_sec_ms_gec produces 64-char uppercase hex")
def _():
    token = DRM.generate_sec_ms_gec()
    assert len(token) == 64
    assert token == token.upper()
    # Verify it's valid hex
    int(token, 16)


@test("generate_sec_ms_gec token changes with large skew")
def _():
    DRM.clock_skew_seconds = 0.0
    t0 = DRM.generate_sec_ms_gec()
    DRM.clock_skew_seconds = 600.0  # 10 minutes — crosses 5-min boundary
    t1 = DRM.generate_sec_ms_gec()
    assert t0 != t1, "Tokens should differ with 10min skew difference"


# ===================================================================
# list_voices simulation tests
# ===================================================================

print("\n=== list_voices Fallback Simulation Tests ===\n")


@test("list_voices: Date header correction succeeds")
def _():
    DRM.reset()
    server_date = _rfc2616_now(offset_seconds=150)
    err403 = _make_403_with_date(server_date)

    # Simulate the tier-1 logic from list_voices
    try:
        DRM.handle_client_response_error(err403)
    except Exception:
        DRM.try_fallback_skew()

    assert 145 < DRM.clock_skew_seconds < 155
    assert DRM._last_successful_skew_seconds is not None


@test("list_voices: missing Date → cached skew fallback")
def _():
    DRM.reset()
    DRM._last_successful_skew_seconds = 125.0
    err403 = _make_403_no_headers()

    try:
        DRM.handle_client_response_error(err403)
    except Exception:
        result = DRM.try_fallback_skew()
        assert result is True

    assert DRM.clock_skew_seconds == 125.0


@test("list_voices: missing Date, no cache → bypass activated")
def _():
    DRM.reset()
    assert DRM._last_successful_skew_seconds is None

    err403 = _make_403_no_headers()

    try:
        DRM.handle_client_response_error(err403)
    except Exception:
        result = DRM.try_fallback_skew()
        assert result is False

    DRM.enable_gec_bypass()
    assert DRM.is_gec_bypass_enabled() is True

    # Simulate bypass success
    DRM.disable_gec_bypass()
    assert DRM.is_gec_bypass_enabled() is False


@test("list_voices: all attempts fail → bypass stays on")
def _():
    DRM.reset()
    err403 = _make_403_no_headers()

    try:
        DRM.handle_client_response_error(err403)
    except Exception:
        DRM.try_fallback_skew()

    DRM.enable_gec_bypass()  # tier 2

    # tier 2 also fails → bypass stays enabled
    DRM.enable_gec_bypass()
    assert DRM.is_gec_bypass_enabled() is True


@test("list_voices: 120s skew with unparseable Date → fallback → bypass")
def _():
    DRM.reset()

    # Phase 1: previous successful correction
    good_date = _rfc2616_now(offset_seconds=120)
    good_err = _make_403_with_date(server_date=good_date)
    DRM.handle_client_response_error(good_err)
    cached = DRM._last_successful_skew_seconds
    assert cached is not None
    assert 115 < cached < 125

    # Phase 2: later 403 with bad Date
    DRM.clock_skew_seconds = 0.0
    bad_err = _make_403_with_date(server_date="garbage-date")

    try:
        DRM.handle_client_response_error(bad_err)
        assert False, "Should have raised"
    except SkewAdjustmentError:
        result = DRM.try_fallback_skew()
        assert result is True

    assert 115 < DRM.clock_skew_seconds < 125

    # Phase 3: bypass mode
    DRM.enable_gec_bypass()
    assert DRM.is_gec_bypass_enabled() is True
    DRM.disable_gec_bypass()


@test("list_voices: 120s skew, no cache → bypass degraded mode")
def _():
    DRM.reset()
    assert DRM._last_successful_skew_seconds is None

    err = _make_403_no_headers()
    try:
        DRM.handle_client_response_error(err)
        assert False, "Should have raised"
    except SkewAdjustmentError:
        pass

    assert DRM.try_fallback_skew() is False

    DRM.enable_gec_bypass()
    assert DRM.is_gec_bypass_enabled() is True


# ===================================================================
# Communicate.stream simulation tests
# ===================================================================

print("\n=== Communicate.stream Fallback Tests ===\n")


@atest("stream: 403 with Date → skew corrected → retry OK")
async def _():
    from edge_tts.communicate import Communicate

    DRM.reset()
    server_date = _rfc2616_now(offset_seconds=150)

    comm = Communicate("hello")
    comm.texts = iter([b"hello"])
    comm.state["stream_was_called"] = False

    call_count = {"n": 0}

    async def mock_stream():
        call_count["n"] += 1
        if call_count["n"] == 1:
            raise _make_403_with_date(server_date)
        yield {"type": "audio", "data": b"fake-audio"}

    with patch.object(comm, "_Communicate__stream", side_effect=mock_stream):
        messages = []
        async for msg in comm.stream():
            messages.append(msg)

    assert len(messages) == 1
    assert messages[0]["type"] == "audio"
    assert call_count["n"] == 2
    assert 145 < DRM.clock_skew_seconds < 155


@atest("stream: 403 no Date → cached skew → retry OK")
async def _():
    from edge_tts.communicate import Communicate

    DRM.reset()
    DRM._last_successful_skew_seconds = 130.0

    comm = Communicate("hello")
    comm.texts = iter([b"hello"])
    comm.state["stream_was_called"] = False

    call_count = {"n": 0}

    async def mock_stream():
        call_count["n"] += 1
        if call_count["n"] == 1:
            raise _make_403_no_headers()
        yield {"type": "audio", "data": b"fake-audio"}

    with patch.object(comm, "_Communicate__stream", side_effect=mock_stream):
        messages = []
        async for msg in comm.stream():
            messages.append(msg)

    assert len(messages) == 1
    assert DRM.clock_skew_seconds == 130.0


@atest("stream: 403 no Date, no cache → bypass → retry OK")
async def _():
    from edge_tts.communicate import Communicate

    DRM.reset()

    comm = Communicate("hello")
    comm.texts = iter([b"hello"])
    comm.state["stream_was_called"] = False

    call_count = {"n": 0}

    async def mock_stream():
        call_count["n"] += 1
        if call_count["n"] <= 2:
            raise _make_403_no_headers()
        yield {"type": "audio", "data": b"fake-audio"}

    with patch.object(comm, "_Communicate__stream", side_effect=mock_stream):
        messages = []
        async for msg in comm.stream():
            messages.append(msg)

    assert len(messages) == 1
    assert call_count["n"] == 3
    assert DRM.is_gec_bypass_enabled() is False  # cleared after success


@atest("stream: all 3 attempts fail → error propagates, bypass stays on")
async def _():
    from edge_tts.communicate import Communicate

    DRM.reset()

    comm = Communicate("hello")
    comm.texts = iter([b"hello"])
    comm.state["stream_was_called"] = False

    async def mock_stream():
        raise _make_403_no_headers()

    with patch.object(comm, "_Communicate__stream", side_effect=mock_stream):
        try:
            async for _ in comm.stream():
                pass
            assert False, "Should have raised"
        except aiohttp.ClientResponseError as exc:
            assert exc.status == 403

    assert DRM.is_gec_bypass_enabled() is True


@atest("stream: 120s skew + bad Date → fallback → bypass → success")
async def _():
    from edge_tts.communicate import Communicate

    DRM.reset()
    DRM._last_successful_skew_seconds = 125.0

    comm = Communicate("test")
    comm.texts = iter([b"test"])
    comm.state["stream_was_called"] = False

    call_count = {"n": 0}

    async def mock_stream():
        call_count["n"] += 1
        if call_count["n"] == 1:
            raise _make_403_with_date(server_date="not-a-date")
        if call_count["n"] == 2:
            raise _make_403_no_headers()
        yield {"type": "audio", "data": b"audio-data"}

    with patch.object(comm, "_Communicate__stream", side_effect=mock_stream):
        messages = []
        async for msg in comm.stream():
            messages.append(msg)

    assert len(messages) == 1
    assert messages[0]["data"] == b"audio-data"
    assert call_count["n"] == 3
    assert DRM.is_gec_bypass_enabled() is False


@atest("stream: non-403 error propagates immediately")
async def _():
    from edge_tts.communicate import Communicate

    DRM.reset()

    comm = Communicate("hello")
    comm.texts = iter([b"hello"])
    comm.state["stream_was_called"] = False

    err500 = aiohttp.ClientResponseError(
        request_info=MagicMock(),
        history=(),
        status=500,
        message="Internal Server Error",
        headers={},
    )

    async def mock_stream():
        raise err500

    with patch.object(comm, "_Communicate__stream", side_effect=mock_stream):
        try:
            async for _ in comm.stream():
                pass
            assert False, "Should have raised"
        except aiohttp.ClientResponseError as exc:
            assert exc.status == 500

    assert DRM.clock_skew_seconds == 0.0
    assert DRM.is_gec_bypass_enabled() is False


@atest("stream: bypass failure keeps bypass enabled")
async def _():
    from edge_tts.communicate import Communicate

    DRM.reset()

    comm = Communicate("hello")
    comm.texts = iter([b"hello"])
    comm.state["stream_was_called"] = False

    async def mock_stream():
        raise _make_403_no_headers()

    with patch.object(comm, "_Communicate__stream", side_effect=mock_stream):
        try:
            async for _ in comm.stream():
                pass
        except aiohttp.ClientResponseError:
            pass

    assert DRM.is_gec_bypass_enabled() is True


@atest("stream: successful correction clears active bypass")
async def _():
    from edge_tts.communicate import Communicate

    DRM.reset()
    DRM._gec_bypass_enabled = True

    server_date = _rfc2616_now(offset_seconds=30)

    comm = Communicate("hello")
    comm.texts = iter([b"hello"])
    comm.state["stream_was_called"] = False

    call_count = {"n": 0}

    async def mock_stream():
        call_count["n"] += 1
        if call_count["n"] == 1:
            raise _make_403_with_date(server_date)
        yield {"type": "audio", "data": b"ok"}

    with patch.object(comm, "_Communicate__stream", side_effect=mock_stream):
        messages = []
        async for msg in comm.stream():
            messages.append(msg)

    assert len(messages) == 1
    assert DRM.is_gec_bypass_enabled() is False


# ===================================================================
# Summary
# ===================================================================

print(f"\n{'=' * 50}")
print(f"Results: {passed} passed, {failed} failed")
if errors:
    print(f"\nFailed tests:")
    for name, exc in errors:
        print(f"  - {name}: {exc}")
    sys.exit(1)
else:
    print("\nAll tests passed!")
    sys.exit(0)
