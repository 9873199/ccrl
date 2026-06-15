"""SubMaker module is used to generate subtitles from WordBoundary and SentenceBoundary events."""

from datetime import timedelta
from typing import List, Optional, Tuple

from .srt_composer import Subtitle, compose
from .typing import TTSChunk

# Offsets and durations from the TTS service are expressed in 100-nanosecond
# "ticks" (the .NET time unit). There are 10 ticks in a microsecond.
TICKS_PER_MICROSECOND = 10


def _ticks_to_timedelta(ticks: float) -> timedelta:
    """Convert a 100-nanosecond tick count to a timedelta, rounded to the
    nearest microsecond using integer arithmetic (round half up).

    Working in integer ticks until this single, final conversion avoids the
    precision loss of dividing each offset by 10 as a float in
    ``timedelta(microseconds=ticks / 10)``.
    """
    return timedelta(
        microseconds=(int(ticks) + TICKS_PER_MICROSECOND // 2) // TICKS_PER_MICROSECOND
    )


class SubMaker:
    """
    SubMaker is used to generate subtitles from WordBoundary and SentenceBoundary messages.
    """

    def __init__(self) -> None:
        # Raw (offset, duration, text) records kept in integer ticks. The
        # conversion to timedelta is deferred to get_srt() so that no precision
        # is lost while cues accumulate.
        self.cues: List[Tuple[float, float, str]] = []
        self.type: Optional[str] = None

    def feed(self, msg: TTSChunk) -> None:
        """
        Feed a WordBoundary or SentenceBoundary message to the SubMaker object.

        Args:
            msg (dict): The WordBoundary or SentenceBoundary message.

        Returns:
            None
        """
        if msg["type"] not in ("WordBoundary", "SentenceBoundary"):
            raise ValueError(
                "Invalid message type, expected 'WordBoundary' or 'SentenceBoundary'."
            )

        if self.type is None:
            self.type = msg["type"]
        elif self.type != msg["type"]:
            raise ValueError(
                f"Expected message type '{self.type}', but got '{msg['type']}'."
            )

        self.cues.append((msg["offset"], msg["duration"], msg["text"]))

    def get_srt(self) -> str:
        """
        Get the SRT formatted subtitles from the SubMaker object.

        Returns:
            str: The SRT formatted subtitles.
        """
        subtitles: List[Subtitle] = []
        for index, (offset, duration, text) in enumerate(self.cues, start=1):
            start = _ticks_to_timedelta(offset)
            end = _ticks_to_timedelta(offset + duration)
            # A word short enough to round to the same microsecond as its start
            # would have start == end, which sort_and_reindex silently skips.
            # Keep such cues by giving them the smallest representable duration.
            if duration > 0 and end <= start:
                end = start + timedelta(microseconds=1)
            subtitles.append(
                Subtitle(index=index, start=start, end=end, content=text)
            )
        return compose(subtitles)

    def __str__(self) -> str:
        return self.get_srt()
