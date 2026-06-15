"""DRM module is used to handle DRM operations with clock skew correction.
Currently the only DRM operation is generating the Sec-MS-GEC token value
used in all API requests to Microsoft Edge's online text-to-speech service."""

import hashlib
import secrets
from datetime import datetime as dt
from datetime import timezone as tz
from typing import Dict, Optional

import aiohttp

from .constants import TRUSTED_CLIENT_TOKEN
from .exceptions import SkewAdjustmentError

WIN_EPOCH = 11644473600
S_TO_NS = 1e9

# Conservative clock-skew correction (in seconds) applied only as a last resort,
# when the server Date header is unusable AND no prior correction has succeeded.
# 0.0 means "make no blind guess"; set this if your environment has a known,
# typical drift you want to compensate for so a single jitter cannot take the
# service down. It never bypasses the Sec-MS-GEC token itself.
CONSERVATIVE_SKEW_FALLBACK_SECONDS = 0.0


class DRM:
    """
    Class to handle DRM operations with clock skew correction.
    """

    clock_skew_seconds: float = 0.0

    # The last skew correction (as a total ``clock_skew_seconds`` value) that was
    # computed from a real server Date header. Used as a fallback when a later
    # response lacks a usable Date header, so one clock jitter does not cause a
    # hard outage. ``None`` means no correction has succeeded yet.
    last_known_good_skew_seconds: Optional[float] = None

    @staticmethod
    def adj_clock_skew_seconds(skew_seconds: float) -> None:
        """
        Adjust the clock skew in seconds in case the system clock is off.

        This method updates the `clock_skew_seconds` attribute of the DRM class
        to the specified number of seconds.

        Args:
            skew_seconds (float): The number of seconds to adjust the clock skew to.

        Returns:
            None
        """
        DRM.clock_skew_seconds += skew_seconds

    @staticmethod
    def get_unix_timestamp() -> float:
        """
        Gets the current timestamp in Unix format with clock skew correction.

        Returns:
            float: The current timestamp in Unix format with clock skew correction.
        """
        return dt.now(tz.utc).timestamp() + DRM.clock_skew_seconds

    @staticmethod
    def parse_rfc2616_date(date: str) -> Optional[float]:
        """
        Parses an RFC 2616 date string into a Unix timestamp.

        This function parses an RFC 2616 date string into a Unix timestamp.

        Args:
            date (str): RFC 2616 date string to parse.

        Returns:
            Optional[float]: Unix timestamp of the parsed date string, or None if parsing failed.
        """
        try:
            return (
                dt.strptime(date, "%a, %d %b %Y %H:%M:%S %Z")
                .replace(tzinfo=tz.utc)
                .timestamp()
            )
        except ValueError:
            return None

    @staticmethod
    def handle_client_response_error(e: aiohttp.ClientResponseError) -> None:
        """
        Handle a client response error by correcting the clock skew.

        When the server response carries a usable ``Date`` header, the skew is
        recomputed from it and remembered as the last known good correction.

        When the ``Date`` header is missing or unparseable, a single clock
        jitter must not take the service down, so this method degrades
        gracefully instead of failing immediately:

        1. Re-apply the last skew correction that worked, if there is one.
        2. Otherwise apply ``CONSERVATIVE_SKEW_FALLBACK_SECONDS`` if configured.
        3. Otherwise raise ``SkewAdjustmentError`` with an actionable message.

        In cases 1 and 2 the method returns so the caller can retry the request
        with the adjusted token. It never bypasses the Sec-MS-GEC token itself.

        Args:
            e (aiohttp.ClientResponseError): The client response error to handle.

        Returns:
            None
        """
        reason = "the server response had no Date header"
        if e.headers is not None:
            server_date = e.headers.get("Date", None)
            if isinstance(server_date, str):
                server_date_parsed = DRM.parse_rfc2616_date(server_date)
                if isinstance(server_date_parsed, float):
                    client_date = DRM.get_unix_timestamp()
                    DRM.adj_clock_skew_seconds(server_date_parsed - client_date)
                    # Remember the now-aligned skew so we can fall back to it if
                    # a later response lacks a usable Date header.
                    DRM.last_known_good_skew_seconds = DRM.clock_skew_seconds
                    return
                reason = f"the server Date header could not be parsed: {server_date!r}"

        # No usable server date. Rather than hard-failing on a single jitter,
        # restore the last correction that worked, or a conservative configured
        # offset, so the caller can still retry with a best-effort token.
        if DRM.last_known_good_skew_seconds is not None:
            DRM.clock_skew_seconds = DRM.last_known_good_skew_seconds
            return
        if CONSERVATIVE_SKEW_FALLBACK_SECONDS:
            DRM.clock_skew_seconds = CONSERVATIVE_SKEW_FALLBACK_SECONDS
            return

        raise SkewAdjustmentError(
            f"Could not adjust for clock skew: {reason} and no previous skew "
            "correction is available. The host clock is likely wrong; sync it "
            "(for example via NTP)."
        ) from e

    @staticmethod
    def generate_sec_ms_gec() -> str:
        """
        Generates the Sec-MS-GEC token value.

        This function generates a token value based on the current time in Windows file time format
        adjusted for clock skew, and rounded down to the nearest 5 minutes. The token is then hashed
        using SHA256 and returned as an uppercased hex digest.

        Returns:
            str: The generated Sec-MS-GEC token value.

        See Also:
            https://github.com/rany2/edge-tts/issues/290#issuecomment-2464956570
        """

        # Get the current timestamp in Unix format with clock skew correction
        ticks = DRM.get_unix_timestamp()

        # Switch to Windows file time epoch (1601-01-01 00:00:00 UTC)
        ticks += WIN_EPOCH

        # Round down to the nearest 5 minutes (300 seconds)
        ticks -= ticks % 300

        # Convert the ticks to 100-nanosecond intervals (Windows file time format)
        ticks *= S_TO_NS / 100

        # Create the string to hash by concatenating the ticks and the trusted client token
        str_to_hash = f"{ticks:.0f}{TRUSTED_CLIENT_TOKEN}"

        # Compute the SHA256 hash and return the uppercased hex digest
        return hashlib.sha256(str_to_hash.encode("ascii")).hexdigest().upper()

    @staticmethod
    def generate_muid() -> str:
        """
        Generates a random MUID.

        Returns:
            str: The generated MUID.
        """
        return secrets.token_hex(16).upper()

    @staticmethod
    def headers_with_muid(headers: Dict[str, str]) -> Dict[str, str]:
        """
        Returns a copy of the given headers with the MUID header added.

        Args:
            headers (dict): The original headers.

        Returns:
            dict: The headers with the MUID header added.
        """
        combined_headers = headers.copy()
        assert "Cookie" not in combined_headers
        combined_headers["Cookie"] = f"muid={DRM.generate_muid()};"
        return combined_headers
