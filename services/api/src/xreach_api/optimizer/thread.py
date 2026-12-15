"""Deterministic thread-flow analysis for multi-post drafts.

This module scores a thread using only tweet text, per-tweet media flags and
optional self-reply metadata. It performs no network access and never loads a
model, so identical input always produces identical output. Scores are floats
in the closed range ``0..100``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

# Pacing bands (character counts) and thread-length heuristics.
IDEAL_TWEET_MIN_CHARS = 90
IDEAL_TWEET_MAX_CHARS = 280
HOOK_MAX_CHARS = 120
IDEAL_THREAD_TWEETS = (3, 10)
MAX_RECOMMENDED_TWEETS = 15

_QUESTION_STARTS = (
    "why ",
    "how ",
    "what ",
    "when ",
    "who ",
    "where ",
    "which ",
    "do ",
    "does ",
    "did ",
    "can ",
    "should ",
    "is ",
    "are ",
    "will ",
)
_CONTRAST_MARKERS = (
    "but ",
    "yet ",
    "however",
    "instead",
    "most people",
    "everyone",
    "nobody",
    "no one",
    "actually",
    "the truth is",
)
_CURIOSITY_MARKERS = (
    "secret",
    "mistake",
    "stop ",
    "here's",
    "here is",
    "the reason",
    "because",
    "never ",
    "always ",
    "warning",
    "pro tip",
    "thread",
)
_IMPERATIVE_STARTS = (
    "stop",
    "try",
    "imagine",
    "read",
    "watch",
    "remember",
    "consider",
    "avoid",
    "use ",
    "don't",
    "never",
)
_CONTINUATION_CUES = ("...", ":", "↓", "next", "below", "here's", "thread", "🧵")
_CTA_MARKERS = (
    "reply",
    "comment",
    "share",
    "follow",
    "bookmark",
    "repost",
    "retweet",
    "what do you think",
    "dm ",
)

_HOOK_BASE = 45.0


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _first_line(text: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped
    return ""


def _is_shouting(line: str) -> bool:
    letters = [char for char in line if char.isalpha()]
    if not letters:
        return False
    uppercase = sum(1 for char in letters if char.isupper())
    return "!!!" in line or uppercase / len(letters) > 0.9


def _contains_any(text: str, markers: Sequence[str]) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in markers)


def _starts_with_any(text: str, prefixes: Sequence[str]) -> bool:
    lowered = text.lower()
    return any(lowered.startswith(prefix) for prefix in prefixes)


@dataclass(frozen=True)
class ThreadTweet:
    """A single tweet in a thread.

    ``has_media`` is the media flag for the tweet. ``tweet_id`` and
    ``in_reply_to_tweet_id`` are optional; when present they let the analyzer
    verify that the thread is a valid linear self-reply chain.
    """

    text: str
    has_media: bool = False
    tweet_id: str | None = None
    in_reply_to_tweet_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.text, str):
            raise TypeError("text must be a string")
        if not isinstance(self.has_media, bool):
            raise TypeError("has_media must be a bool")
        for name in ("tweet_id", "in_reply_to_tweet_id"):
            value = getattr(self, name)
            if value is not None and not isinstance(value, str):
                raise TypeError(f"{name} must be a string or None")

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "ThreadTweet":
        """Build a tweet from a mapping, tolerating media flag aliases."""
        if "text" not in value:
            raise ValueError("tweet mapping requires a 'text' key")
        has_media = bool(value.get("has_media", False))
        media_types = value.get("media_types") or value.get("media") or ()
        if media_types:
            has_media = True
        return cls(
            text=value["text"],
            has_media=has_media,
            tweet_id=value.get("tweet_id"),
            in_reply_to_tweet_id=value.get("in_reply_to_tweet_id"),
        )


@dataclass(frozen=True)
class TweetAnalysis:
    """Per-tweet scores and diagnostics."""

    index: int
    hook_strength: float
    drop_off_risk: float
    reply_valid: bool
    findings: tuple[str, ...] = ()

    def to_payload(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "hook_strength": round(self.hook_strength, 2),
            "drop_off_risk": round(self.drop_off_risk, 2),
            "reply_valid": self.reply_valid,
            "findings": list(self.findings),
        }


@dataclass(frozen=True)
class ThreadReport:
    """Aggregate thread-flow report.

    ``pacing_score``, ``hook_score`` and ``overall_score`` are higher-is-better.
    ``drop_off_risk`` is the mean per-tweet risk where higher is worse.
    """

    pacing_score: float
    hook_score: float
    drop_off_risk: float
    overall_score: float
    chain_valid: bool
    tweet_count: int
    tweets: tuple[TweetAnalysis, ...]
    pacing_findings: tuple[str, ...] = ()
    chain_errors: tuple[str, ...] = ()

    def to_payload(self) -> dict[str, Any]:
        return {
            "pacing_score": round(self.pacing_score, 2),
            "hook_score": round(self.hook_score, 2),
            "drop_off_risk": round(self.drop_off_risk, 2),
            "overall_score": round(self.overall_score, 2),
            "chain_valid": self.chain_valid,
            "tweet_count": self.tweet_count,
            "tweets": [tweet.to_payload() for tweet in self.tweets],
            "pacing_findings": list(self.pacing_findings),
            "chain_errors": list(self.chain_errors),
        }


def _hook_strength(tweet: ThreadTweet) -> float:
    line = _first_line(tweet.text)
    if not line:
        return 0.0

    score = _HOOK_BASE
    if line.endswith("?") or _starts_with_any(line, _QUESTION_STARTS):
        score += 14.0
    if any(char.isdigit() for char in line):
        score += 9.0
    if _contains_any(line, _CONTRAST_MARKERS):
        score += 9.0
    if _contains_any(line, _CURIOSITY_MARKERS):
        score += 9.0
    if _starts_with_any(line, _IMPERATIVE_STARTS):
        score += 8.0
    if tweet.has_media:
        score += 7.0

    length = len(line)
    if length <= HOOK_MAX_CHARS:
        score += 6.0
    else:
        score -= min(20.0, (length - HOOK_MAX_CHARS) * 0.25)
    if length < 20:
        score -= 10.0
    if _is_shouting(line):
        score -= 6.0
    return _clamp(score)


def _drop_off_risk(
    tweet: ThreadTweet,
    index: int,
    total: int,
    hook: float,
    reply_valid: bool,
    previous_text: str | None,
) -> float:
    risk = 8.0
    if total > 1:
        risk += index / (total - 1) * 22.0

    length = len(tweet.text.strip())
    if length > IDEAL_TWEET_MAX_CHARS:
        risk += min(28.0, (length - IDEAL_TWEET_MAX_CHARS) * 0.2)
    if length < 25:
        risk += 12.0

    risk += (100.0 - hook) * 0.30

    if index == 0 and not tweet.has_media:
        risk += 8.0
    if (
        index > 0
        and not tweet.has_media
        and previous_text is not None
        and not _contains_any(previous_text, _CONTINUATION_CUES)
    ):
        risk += 6.0
    if index == total - 1 and not _contains_any(tweet.text, _CTA_MARKERS):
        risk += 8.0
    if not reply_valid:
        risk += 15.0
    return _clamp(risk)


def _validate_chain(
    tweets: Sequence[ThreadTweet],
) -> tuple[bool, tuple[str, ...], set[int]]:
    """Validate the self-reply chain, returning errors and invalid indices.

    Missing reply metadata is treated as an implicit reply to the previous
    tweet, so a plain list of tweets is a valid positional chain. Explicit
    metadata that contradicts a linear self-reply chain is an error.
    """
    if not tweets:
        return False, ("thread has no tweets",), set()

    errors: list[str] = []
    invalid: set[int] = set()

    positions: dict[str, int] = {}
    for index, tweet in enumerate(tweets):
        if tweet.tweet_id is None:
            continue
        if tweet.tweet_id in positions:
            errors.append(f"tweet {index} reuses tweet_id {tweet.tweet_id!r}")
            invalid.add(index)
            invalid.add(positions[tweet.tweet_id])
        else:
            positions[tweet.tweet_id] = index

    if tweets[0].in_reply_to_tweet_id is not None:
        errors.append("first tweet must be the root, not a reply")
        invalid.add(0)

    for index in range(1, len(tweets)):
        tweet = tweets[index]
        parent = tweet.in_reply_to_tweet_id
        if parent is None:
            continue
        if tweet.tweet_id is not None and parent == tweet.tweet_id:
            errors.append(f"tweet {index} replies to itself")
            invalid.add(index)
            continue
        if parent not in positions:
            errors.append(f"tweet {index} replies to unknown tweet {parent!r}")
            invalid.add(index)
            continue
        parent_index = positions[parent]
        if parent_index >= index:
            errors.append(f"tweet {index} replies forward to tweet {parent_index}")
            invalid.add(index)
        elif parent_index != index - 1:
            errors.append(
                f"tweet {index} replies to tweet {parent_index}, "
                "breaking the linear chain"
            )
            invalid.add(index)

    return (not errors), tuple(errors), invalid


def _pacing_score(
    tweets: Sequence[ThreadTweet], first_hook: float
) -> tuple[float, tuple[str, ...]]:
    count = len(tweets)
    if count == 0:
        return 0.0, ("thread has no tweets",)

    findings: list[str] = []
    lengths = [len(tweet.text.strip()) for tweet in tweets]

    in_band = sum(
        IDEAL_TWEET_MIN_CHARS <= length <= IDEAL_TWEET_MAX_CHARS
        for length in lengths
    )
    length_component = in_band / count * 100.0
    if in_band < count:
        findings.append(
            f"{count - in_band} tweet(s) fall outside the "
            f"{IDEAL_TWEET_MIN_CHARS}-{IDEAL_TWEET_MAX_CHARS} character "
            "pacing band"
        )

    if count == 1:
        count_component = 30.0
        findings.append("a single tweet is not yet a thread")
    elif count == 2:
        count_component = 70.0
    elif IDEAL_THREAD_TWEETS[0] <= count <= IDEAL_THREAD_TWEETS[1]:
        count_component = 100.0
    elif count > MAX_RECOMMENDED_TWEETS:
        count_component = max(10.0, 100.0 - (count - IDEAL_THREAD_TWEETS[1]) * 8.0)
        findings.append("thread is long; trimming it may protect attention")
    else:
        count_component = max(40.0, 100.0 - (count - IDEAL_THREAD_TWEETS[1]) * 8.0)
        findings.append("thread runs past the comfortable length band")

    media_indices = [index for index, tweet in enumerate(tweets) if tweet.has_media]
    if not media_indices:
        media_component = 40.0
        findings.append("no media in the thread; visuals can lift retention")
    else:
        early = sum(1 for index in media_indices if index < max(1, count // 2))
        media_component = min(100.0, 60.0 + early * 20.0)
        if count >= 4 and len(media_indices) == count:
            media_component -= 10.0

    mean = sum(lengths) / count
    variance = sum((length - mean) ** 2 for length in lengths) / count
    std_dev = math.sqrt(variance)
    consistency_component = _clamp(100.0 - std_dev / max(1.0, mean) * 120.0)
    if std_dev > mean * 0.5:
        findings.append("tweet lengths vary widely; pacing feels uneven")

    components = (
        length_component,
        count_component,
        first_hook,
        media_component,
        consistency_component,
    )
    return sum(components) / len(components), tuple(findings)


def _coerce(tweets: Sequence[ThreadTweet | Mapping[str, Any]]) -> tuple[ThreadTweet, ...]:
    coerced: list[ThreadTweet] = []
    for tweet in tweets:
        if isinstance(tweet, ThreadTweet):
            coerced.append(tweet)
        elif isinstance(tweet, Mapping):
            coerced.append(ThreadTweet.from_mapping(tweet))
        else:
            raise TypeError("tweets must be ThreadTweet instances or mappings")
    return tuple(coerced)


def analyze_thread(
    tweets: Sequence[ThreadTweet | Mapping[str, Any]],
) -> ThreadReport:
    """Score a thread for pacing, hooks, drop-off risk and chain validity."""
    thread = _coerce(tweets)
    chain_valid, chain_errors, invalid = _validate_chain(thread)

    hooks = [_hook_strength(tweet) for tweet in thread]
    per_tweet: list[TweetAnalysis] = []
    for index, tweet in enumerate(thread):
        previous_text = thread[index - 1].text if index > 0 else None
        reply_valid = index not in invalid
        hook = hooks[index]
        risk = _drop_off_risk(
            tweet,
            index,
            len(thread),
            hook,
            reply_valid,
            previous_text,
        )
        findings: list[str] = []
        if risk >= 60.0:
            findings.append("high drop-off risk; shorten or add a visual")
        if hook < 40.0:
            findings.append("weak hook; lead with a sharper first line")
        if not reply_valid:
            findings.append("reply chain is invalid at this tweet")
        per_tweet.append(
            TweetAnalysis(
                index=index,
                hook_strength=hook,
                drop_off_risk=risk,
                reply_valid=reply_valid,
                findings=tuple(findings),
            )
        )

    first_hook = hooks[0] if hooks else 0.0
    pacing_score, pacing_findings = _pacing_score(thread, first_hook)
    hook_score = sum(hooks) / len(hooks) if hooks else 0.0
    mean_risk = (
        sum(item.drop_off_risk for item in per_tweet) / len(per_tweet)
        if per_tweet
        else 100.0
    )
    overall = _clamp(
        0.35 * pacing_score + 0.35 * hook_score + 0.30 * (100.0 - mean_risk)
    )

    return ThreadReport(
        pacing_score=pacing_score,
        hook_score=hook_score,
        drop_off_risk=mean_risk,
        overall_score=overall,
        chain_valid=chain_valid,
        tweet_count=len(thread),
        tweets=tuple(per_tweet),
        pacing_findings=pacing_findings,
        chain_errors=chain_errors,
    )
