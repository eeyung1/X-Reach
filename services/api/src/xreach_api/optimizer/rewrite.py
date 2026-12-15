"""Ranked hook alternatives and structural rewrites for draft threads.

The engine is deterministic and offline. It turns a thread (a sequence of
tweets with text and a media flag) into three products:

* ranked hook alternatives for the first tweet,
* structural edits (split, merge, move links/media, consolidate),
* a single-post versus self-reply-thread recommendation.

Candidates are ranked with the existing Rust scorer integration
(:mod:`xreach_api.rust_scorer`) when a scorer is supplied. If the scorer is
unavailable or returns an unusable result, ranking silently degrades to a
transparent text heuristic and the failure is reported in ``scorer_error``.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Protocol, Sequence

from ..rust_scorer import ScorerUnavailable

TWEET_LIMIT = 280
MAX_THREAD_TWEETS = 100

_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_HASHTAG_RE = re.compile(r"(?<!\w)#\w+")
_SENTENCE_BOUNDARY_RE = re.compile(r"[.!?](?:\s|$)")

# Conservative filler phrases: removing them makes a hook more direct without
# changing its meaning.
_FILLERS = (
    "in my opinion",
    "i think",
    "i believe",
    "honestly",
    "basically",
    "actually",
    "really",
    "very",
    "imo",
)

_EDIT_ORDER = {
    "split_tweet": 0,
    "move_link": 1,
    "move_media_to_hook": 2,
    "add_hook_text": 3,
    "merge_tweets": 4,
    "consolidate_thread": 5,
}


class Scorer(Protocol):
    """Minimal shape shared by :class:`~xreach_api.rust_scorer.RustScorer`."""

    def score(
        self,
        candidate: Mapping[str, Any],
        score_calibration: Mapping[str, Any] | None = None,
        *,
        reach_calibration: Mapping[str, Any] | None = None,
    ) -> Mapping[str, Any]: ...


@dataclass(frozen=True)
class TweetDraft:
    """One tweet in a draft thread."""

    text: str
    has_media: bool = False

    @classmethod
    def from_value(cls, value: Any) -> TweetDraft:
        if isinstance(value, cls):
            return value
        if isinstance(value, str):
            return cls(text=value)
        if isinstance(value, Mapping):
            text = value.get("text", "")
            if not isinstance(text, str):
                raise TypeError("tweet text must be a string")
            has_media = value.get("has_media", value.get("media_attached", False))
            if not isinstance(has_media, bool):
                raise TypeError("tweet media flag must be a boolean")
            return cls(text=text, has_media=has_media)
        raise TypeError(
            "each tweet must be a TweetDraft, a mapping with text/media, or a string"
        )


@dataclass(frozen=True)
class HookAlternative:
    """A rewrite of the first tweet, ranked against its siblings."""

    rank: int
    strategy: str
    text: str
    score: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "rank": self.rank,
            "strategy": self.strategy,
            "text": self.text,
            "score": self.score,
        }


@dataclass(frozen=True)
class StructuralEdit:
    """A suggested change to the shape of the thread."""

    edit_type: str
    tweet_indices: tuple[int, ...]
    reason: str
    before: tuple[str, ...]
    after: str | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "edit_type": self.edit_type,
            "tweet_indices": list(self.tweet_indices),
            "reason": self.reason,
            "before": list(self.before),
            "after": self.after,
        }


@dataclass(frozen=True)
class FormatRecommendation:
    """Whether the draft should ship as one post or a self-reply thread."""

    format: str
    reason: str
    single_post_score: float
    thread_score: float
    single_post_text: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "format": self.format,
            "reason": self.reason,
            "single_post_score": self.single_post_score,
            "thread_score": self.thread_score,
            "single_post_text": self.single_post_text,
        }


@dataclass(frozen=True)
class RewriteReport:
    """Complete rewrite analysis for one draft thread."""

    original_hook: str
    hook_alternatives: tuple[HookAlternative, ...]
    structural_edits: tuple[StructuralEdit, ...]
    format_recommendation: FormatRecommendation
    ranking_source: str
    scorer_error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "original_hook": self.original_hook,
            "hook_alternatives": [item.as_dict() for item in self.hook_alternatives],
            "structural_edits": [item.as_dict() for item in self.structural_edits],
            "format_recommendation": self.format_recommendation.as_dict(),
            "ranking_source": self.ranking_source,
            "scorer_error": self.scorer_error,
        }


def rewrite_thread(
    tweets: Sequence[TweetDraft | Mapping[str, Any] | str],
    *,
    scorer: Scorer | None = None,
) -> RewriteReport:
    """Analyze a draft thread and return ranked rewrites.

    ``tweets`` must contain at least one tweet. Each tweet may be a
    :class:`TweetDraft`, a mapping with ``text`` and ``has_media`` (or
    ``media_attached``), or a plain string. A scorer such as
    :class:`xreach_api.rust_scorer.RustScorer` may be supplied to rank
    candidates with the Rust value model; without one the engine uses its
    local heuristic.
    """

    drafts = _normalize_tweets(tweets)
    hook = drafts[0]

    alternatives = _hook_alternatives(hook)
    single_text = _single_post_candidate(drafts)
    thread_text = _clean(hook.text) or single_text
    any_media = any(tweet.has_media for tweet in drafts)

    scoring_items: list[tuple[str, bool]] = [
        (text, hook.has_media) for _, text in alternatives
    ]
    scoring_items.append((single_text, any_media))
    scoring_items.append((thread_text, hook.has_media))

    scores, scorer_error = _score_batch(scorer, scoring_items)
    if scores is None:
        ranking_source = "heuristic"
        scores = [
            round(_hook_score(text, has_media), 3)
            for text, has_media in scoring_items
        ]
    else:
        ranking_source = "rust_scorer"

    hook_scores = scores[: len(alternatives)]
    single_score = scores[len(alternatives)]
    thread_score = scores[len(alternatives) + 1]

    ranked = sorted(
        (
            HookAlternative(rank=0, strategy=strategy, text=text, score=score)
            for (strategy, text), score in zip(alternatives, hook_scores)
        ),
        key=lambda alternative: (-alternative.score, alternative.text),
    )
    ranked_alternatives = tuple(
        HookAlternative(
            rank=rank,
            strategy=alternative.strategy,
            text=alternative.text,
            score=alternative.score,
        )
        for rank, alternative in enumerate(ranked, start=1)
    )

    return RewriteReport(
        original_hook=_clean(hook.text),
        hook_alternatives=ranked_alternatives,
        structural_edits=tuple(_structural_edits(drafts)),
        format_recommendation=_recommend_format(
            drafts,
            single_text=single_text,
            single_score=single_score,
            thread_score=thread_score,
            ranking_source=ranking_source,
        ),
        ranking_source=ranking_source,
        scorer_error=scorer_error,
    )


def _normalize_tweets(
    tweets: Sequence[TweetDraft | Mapping[str, Any] | str],
) -> tuple[TweetDraft, ...]:
    if isinstance(tweets, (str, bytes)) or isinstance(tweets, Mapping):
        raise TypeError("tweets must be a sequence of tweets, not a single value")
    if not isinstance(tweets, Iterable):
        raise TypeError("tweets must be an iterable of tweets")
    items = list(tweets)
    if not items:
        raise ValueError("thread must contain at least one tweet")
    if len(items) > MAX_THREAD_TWEETS:
        raise ValueError(f"thread cannot contain more than {MAX_THREAD_TWEETS} tweets")
    drafts = tuple(TweetDraft.from_value(item) for item in items)
    if not any(draft.text.strip() or draft.has_media for draft in drafts):
        raise ValueError("thread must contain text or media")
    return drafts


def _collapse_whitespace(text: str) -> str:
    return " ".join(text.split())


def _capitalize_first(text: str) -> str:
    for index, character in enumerate(text):
        if character.isalpha():
            return f"{text[:index]}{character.upper()}{text[index + 1:]}"
        return text
    return text


def _clean(text: str) -> str:
    cleaned = _collapse_whitespace(text)
    cleaned = re.sub(r"\s+([,.;:!?])", r"\1", cleaned)
    cleaned = re.sub(r"([,;:])\1+", r"\1", cleaned)
    cleaned = cleaned.strip(" ,;:")
    return _capitalize_first(cleaned)


def _normalized_key(text: str) -> str:
    return _collapse_whitespace(text).casefold()


def _strip_fillers(text: str) -> str | None:
    result = text
    for filler in _FILLERS:
        pattern = rf"(?i)(?<!\w){re.escape(filler)}(?!\w)\s*,?\s*"
        result = re.sub(pattern, "", result)
    if result == text:
        return None
    return _clean(result) or None


def _drop_hashtags(text: str) -> str | None:
    result = _HASHTAG_RE.sub("", text)
    if result == text:
        return None
    return _clean(result) or None


def _drop_urls(text: str) -> str | None:
    result = _URL_RE.sub("", text)
    if result == text:
        return None
    return _clean(result) or None


def _first_sentence(text: str) -> str | None:
    stripped = text.strip()
    match = _SENTENCE_BOUNDARY_RE.search(stripped)
    if match is None or match.end() >= len(stripped):
        return None
    sentence = stripped[: match.end()].strip()
    if len(sentence) < 15:
        return None
    return sentence


def _hook_score(text: str, has_media: bool = False) -> float:
    cleaned = _collapse_whitespace(text)
    if not cleaned:
        return 25.0 if has_media else 0.0
    score = 50.0
    length = len(cleaned)
    if 30 <= length <= 120:
        score += 10
    elif length < 20:
        score -= 15
    elif length > 280:
        score -= 20
    elif length > 200:
        score -= 10
    if "?" in cleaned:
        score += 4
    if any(character.isdigit() for character in cleaned):
        score += 6
    score -= min(len(_HASHTAG_RE.findall(cleaned)) * 8, 16)
    if _URL_RE.search(cleaned):
        score -= 10
    lowered = cleaned.lower()
    if any(re.search(rf"\b{re.escape(filler)}\b", lowered) for filler in _FILLERS):
        score -= 6
    words = re.findall(r"[A-Za-z]{3,}", cleaned)
    if words:
        uppercase = sum(1 for word in words if word.isupper())
        if uppercase / len(words) > 0.4:
            score -= 5
    if cleaned.startswith("I "):
        score -= 4
    if "\n" in text:
        score -= 5
    if has_media:
        score += 4
    if cleaned.endswith(".") and cleaned.count(".") == 1 and "?" not in cleaned:
        score += 2
    return max(0.0, min(100.0, score))


def _hook_alternatives(hook: TweetDraft) -> list[tuple[str, str]]:
    text = _collapse_whitespace(hook.text)
    if not text:
        return []
    seen = {_normalized_key(text)}
    alternatives: list[tuple[str, str]] = []

    def add(strategy: str, value: str | None) -> None:
        if value is None:
            return
        cleaned = _clean(value)
        key = _normalized_key(cleaned)
        if not cleaned or key in seen:
            return
        seen.add(key)
        alternatives.append((strategy, cleaned))

    add("strip_filler", _strip_fillers(text))
    add("first_sentence", _first_sentence(text))
    add("drop_hashtags", _drop_hashtags(text))
    add("drop_link", _drop_urls(text))

    polished = text
    for transform in (_strip_fillers, _drop_hashtags, _drop_urls, _first_sentence):
        polished = transform(polished) or polished
    add("polished", polished)

    return alternatives


def _split_text(text: str, limit: int) -> list[str]:
    remaining = text.strip()
    chunks: list[str] = []
    while len(remaining) > limit:
        window = remaining[:limit]
        cut = max(window.rfind(" "), window.rfind("\n"))
        if cut < limit // 2:
            cut = limit
        chunks.append(remaining[:cut].strip())
        remaining = remaining[cut:].strip()
    if remaining:
        chunks.append(remaining)
    return chunks


def _structural_edits(tweets: tuple[TweetDraft, ...]) -> list[StructuralEdit]:
    edits: list[StructuralEdit] = []
    count = len(tweets)

    if not tweets[0].text.strip():
        source = next(
            (
                index
                for index, tweet in enumerate(tweets[1:], start=1)
                if tweet.text.strip()
            ),
            None,
        )
        if source is not None:
            edits.append(
                StructuralEdit(
                    edit_type="add_hook_text",
                    tweet_indices=(0, source),
                    reason=(
                        "the hook tweet has no text; promote the strongest line "
                        "into the hook"
                    ),
                    before=tuple(tweet.text for tweet in tweets[: source + 1]),
                    after=_clean(tweets[source].text),
                )
            )

    for index, tweet in enumerate(tweets):
        text = tweet.text.strip()
        if len(text) > TWEET_LIMIT:
            chunks = _split_text(text, TWEET_LIMIT)
            edits.append(
                StructuralEdit(
                    edit_type="split_tweet",
                    tweet_indices=(index,),
                    reason=(
                        f"tweet {index + 1} is {len(text)} characters, over the "
                        f"{TWEET_LIMIT}-character limit"
                    ),
                    before=(text,),
                    after="\n\n".join(chunks) if len(chunks) > 1 else None,
                )
            )

    link_indices = tuple(
        index for index, tweet in enumerate(tweets) if _URL_RE.search(tweet.text)
    )
    if link_indices:
        if count == 1:
            edits.append(
                StructuralEdit(
                    edit_type="move_link",
                    tweet_indices=(0,),
                    reason=(
                        "external links in the only post are down-ranked; move the "
                        "link to a self-reply or your bio"
                    ),
                    before=(tweets[0].text,),
                    after=_drop_urls(tweets[0].text),
                )
            )
        else:
            offenders = tuple(index for index in link_indices if index != count - 1)
            if offenders:
                edits.append(
                    StructuralEdit(
                        edit_type="move_link",
                        tweet_indices=offenders,
                        reason=(
                            "external links outside the final tweet can suppress "
                            "reach; keep the hook link-free and place links last"
                        ),
                        before=tuple(tweets[index].text for index in offenders),
                        after=(
                            _drop_urls(tweets[offenders[0]].text)
                            if len(offenders) == 1
                            else None
                        ),
                    )
                )

    media_indices = tuple(
        index for index, tweet in enumerate(tweets) if tweet.has_media
    )
    if count > 1 and media_indices and 0 not in media_indices:
        edits.append(
            StructuralEdit(
                edit_type="move_media_to_hook",
                tweet_indices=(0, media_indices[0]),
                reason=(
                    "media in the hook raises dwell time; move or duplicate the "
                    "strongest media into tweet 1"
                ),
                before=(tweets[0].text, tweets[media_indices[0]].text),
                after=None,
            )
        )

    for index in range(count - 1):
        first, second = tweets[index], tweets[index + 1]
        if first.has_media or second.has_media:
            continue
        first_text, second_text = first.text.strip(), second.text.strip()
        if not first_text or not second_text:
            continue
        merged = f"{first_text} {second_text}"
        if len(merged) <= TWEET_LIMIT and min(len(first_text), len(second_text)) < 80:
            edits.append(
                StructuralEdit(
                    edit_type="merge_tweets",
                    tweet_indices=(index, index + 1),
                    reason=(
                        "adjacent short tweets fit in one post; merging removes a "
                        "drop-off point"
                    ),
                    before=(first.text, second.text),
                    after=_clean(merged),
                )
            )

    if count > 5:
        weak = tuple(
            index
            for index, tweet in enumerate(tweets)
            if len(tweet.text.strip()) < 80 and not tweet.has_media
        )
        if weak:
            edits.append(
                StructuralEdit(
                    edit_type="consolidate_thread",
                    tweet_indices=weak,
                    reason=(
                        f"thread has {count} tweets; merge or cut low-signal tweets "
                        "to reduce drop-off"
                    ),
                    before=tuple(tweets[index].text for index in weak),
                    after=None,
                )
            )

    edits.sort(
        key=lambda edit: (_EDIT_ORDER.get(edit.edit_type, 99), edit.tweet_indices)
    )
    return edits


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return f"{cut}…" if cut else text[:limit]


def _single_post_candidate(tweets: tuple[TweetDraft, ...]) -> str:
    if len(tweets) == 1:
        return _clean(tweets[0].text)
    parts: list[str] = []
    for index, tweet in enumerate(tweets):
        text = _clean(tweet.text)
        if not text:
            continue
        parts.append(text if index == 0 else (_first_sentence(text) or text))
    combined = " ".join(parts).strip()
    return _truncate(combined, TWEET_LIMIT)


def _recommend_format(
    tweets: tuple[TweetDraft, ...],
    *,
    single_text: str,
    single_score: float,
    thread_score: float,
    ranking_source: str,
) -> FormatRecommendation:
    count = len(tweets)
    if count == 1:
        length = len(tweets[0].text.strip())
        if length <= TWEET_LIMIT:
            return FormatRecommendation(
                format="single_post",
                reason="the draft fits a single post; a one-tweet thread adds no value",
                single_post_score=single_score,
                thread_score=thread_score,
                single_post_text=single_text,
            )
        return FormatRecommendation(
            format="thread",
            reason=(
                f"the draft is {length} characters, so it must be split into a "
                "self-reply thread"
            ),
            single_post_score=single_score,
            thread_score=thread_score,
            single_post_text=single_text,
        )

    if not any(tweet.text.strip() for tweet in tweets):
        return FormatRecommendation(
            format="thread",
            reason="multiple media items need a thread to stay within one post",
            single_post_score=single_score,
            thread_score=thread_score,
            single_post_text=single_text,
        )

    margin = (
        max(0.5, abs(single_score) * 0.05)
        if ranking_source == "rust_scorer"
        else 3.0
    )
    if thread_score > single_score + margin:
        return FormatRecommendation(
            format="thread",
            reason=(
                f"{count} tweets carry multiple beats; a self-reply thread "
                "preserves them"
            ),
            single_post_score=single_score,
            thread_score=thread_score,
            single_post_text=single_text,
        )
    reason = (
        f"the content condenses to one post; a {count}-tweet thread adds friction "
        "without extra beats"
    )
    if single_text.endswith("…"):
        reason += " (the condensed post is trimmed, so cut the weakest lines)"
    return FormatRecommendation(
        format="single_post",
        reason=reason,
        single_post_score=single_score,
        thread_score=thread_score,
        single_post_text=single_text,
    )


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _estimate_predictions(text: str, has_media: bool) -> dict[str, float]:
    """Map text features onto action propensities for the Rust value model."""

    base = _hook_score(text, has_media) / 100.0
    question = "?" in text
    link = bool(_URL_RE.search(text))
    dwell = _clamp(0.15 + 0.65 * base + (0.05 if has_media else 0.0))
    return {
        "favorite": round(_clamp(0.03 + 0.22 * base), 6),
        "reply": round(_clamp(0.02 + 0.15 * base + (0.08 if question else 0.0)), 6),
        "retweet": round(_clamp(0.01 + 0.10 * base), 6),
        "photo_expand": round(
            _clamp(0.02 + (0.20 if has_media else 0.0) + 0.08 * base), 6
        ),
        "video_open": round(
            _clamp(0.01 + (0.15 if has_media else 0.0) + 0.05 * base), 6
        ),
        "click": round(_clamp(0.02 + 0.12 * base + (0.05 if link else 0.0)), 6),
        "open_link": round(_clamp(0.01 + (0.10 if link else 0.0) + 0.05 * base), 6),
        "share": round(_clamp(0.01 + 0.08 * base), 6),
        "dwell": round(dwell, 6),
        "quote": round(_clamp(0.005 + 0.05 * base), 6),
        "follow_author": round(_clamp(0.005 + 0.04 * base), 6),
        "dwell_seconds": round(1.5 + 9.0 * dwell, 6),
        "not_dwelled": round(_clamp(0.35 - 0.25 * base), 6),
        "not_interested": round(_clamp(0.12 - 0.10 * base), 6),
        "block_author": 0.001,
        "mute_author": 0.001,
        "report": 0.001,
    }


def _candidate_payload(text: str, has_media: bool) -> dict[str, Any]:
    return {
        "predictions": _estimate_predictions(text, has_media),
        "author_id": 0,
        "is_reply": False,
        "is_retweet": False,
        "is_mutual_follow_author": False,
        "visibility_labels": [],
        "has_nsfw_media": False,
        "has_untrusted_external_url": bool(_URL_RE.search(text)),
        "oon_multiplier": 1.0,
    }


def _final_score(result: Mapping[str, Any]) -> float:
    if not isinstance(result, Mapping):
        raise TypeError("scorer returned a non-mapping result")
    value = result.get("final_score")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("scorer returned an invalid final_score")
    score = float(value)
    if not math.isfinite(score):
        raise ValueError("scorer returned a non-finite final_score")
    return score


def _score_batch(
    scorer: Scorer | None,
    items: Iterable[tuple[str, bool]],
) -> tuple[list[float] | None, str | None]:
    if scorer is None:
        return None, None
    scores: list[float] = []
    try:
        for text, has_media in items:
            candidate = _candidate_payload(text, has_media)
            scores.append(_final_score(scorer.score(candidate)))
    except (ScorerUnavailable, KeyError, TypeError, ValueError, OSError) as error:
        return None, str(error) or error.__class__.__name__
    return scores, None


__all__ = [
    "FormatRecommendation",
    "HookAlternative",
    "RewriteReport",
    "Scorer",
    "StructuralEdit",
    "TweetDraft",
    "rewrite_thread",
]
