"""SubMaker module is used to generate subtitles from WordBoundary and SentenceBoundary events."""

from dataclasses import dataclass
from datetime import timedelta
from typing import List, Optional

from .srt_composer import Subtitle, compose
from .typing import TTSChunk

# Edge TTS reports time in ticks (1 tick = 100 nanoseconds).
# 10 ticks = 1 microsecond, which is timedelta's finest resolution.
_TICKS_PER_US = 10


@dataclass
class _RawCue:
    """Internal subtitle cue storing raw integer tick values.

    Storing ticks as integers avoids repeated float division (``offset / 10``)
    that would silently truncate sub-microsecond remainders on every word.
    Conversion to :class:`timedelta` is deferred to output time so that only
    one lossless integer division is performed per cue.
    """

    index: int
    start_ticks: int
    end_ticks: int
    content: str


def _ticks_to_timedelta(ticks: int) -> timedelta:
    """Convert an integer tick count to a :class:`timedelta`.

    Uses integer (floor) division so no floating-point rounding can
    introduce drift.  1 tick = 100 ns; ``timedelta`` resolution is 1 µs,
    so the maximum rounding error is 0.1 µs per conversion — well below
    the 1 ms resolution of the SRT format.
    """
    return timedelta(microseconds=ticks // _TICKS_PER_US)


class SubMaker:
    """
    SubMaker is used to generate subtitles from WordBoundary and SentenceBoundary messages.
    """

    def __init__(self) -> None:
        self.cues: List[_RawCue] = []
        self.type: Optional[str] = None

    def feed(self, msg: TTSChunk) -> None:
        """
        Feed a WordBoundary or SentenceBoundary message to the SubMaker object.

        The raw *offset* and *duration* values (in 100-nanosecond ticks) are
        stored as integers without any floating-point conversion.  The
        lossless conversion to :class:`timedelta` happens only when
        :meth:`get_srt` is called.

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

        # Round to nearest integer tick to eliminate any float representation
        # noise from upstream JSON parsing or arithmetic, then keep everything
        # in the integer domain.
        start_ticks = round(msg["offset"])
        end_ticks = start_ticks + round(msg["duration"])

        self.cues.append(
            _RawCue(
                index=len(self.cues) + 1,
                start_ticks=start_ticks,
                end_ticks=end_ticks,
                content=msg["text"],
            )
        )

    def get_srt(self) -> str:
        """
        Get the SRT formatted subtitles from the SubMaker object.

        Returns:
            str: The SRT formatted subtitles.
        """
        subtitles: List[Subtitle] = []
        for cue in self.cues:
            start = _ticks_to_timedelta(cue.start_ticks)
            end = _ticks_to_timedelta(cue.end_ticks)

            # sort_and_reindex silently drops subtitles whose start >= end.
            # Extremely short words (duration < 10 ticks = 1 µs) can land on
            # the same microsecond after integer division.  Nudge end by 1 µs
            # so these cues survive reindexing.
            if end <= start:
                end = start + timedelta(microseconds=1)

            subtitles.append(
                Subtitle(
                    index=cue.index,
                    start=start,
                    end=end,
                    content=cue.content,
                )
            )
        return compose(subtitles)

    def __str__(self) -> str:
        return self.get_srt()
