"""Tests for the ranked thread rewrite engine."""

from __future__ import annotations

import json

import pytest

from xreach_api.optimizer.rewrite import (
    RewriteReport,
    TweetDraft,
    rewrite_thread,
)
from xreach_api.rust_scorer import ScorerUnavailable

LONG_TWEET = "This sentence explains one detail of the topic. " * 14


class RecordingScorer:
    """Scorer stub that records payloads and derives a score from them."""

    def __init__(self, score_fn=None, error: Exception | None = None):
        self.calls: list[dict] = []
        self._score_fn = score_fn or (lambda candidate: 1.0)
        self._error = error

    def score(self, candidate, score_calibration=None, *, reach_calibration=None):
        self.calls.append(candidate)
        if self._error is not None:
            raise self._error
        return {"final_score": self._score_fn(candidate), "weighted_score": 0.0}


class SequenceScorer:
    """Scorer stub returning pre-set scores in call order."""

    def __init__(self, scores):
        self._scores = list(scores)
        self.calls: list[dict] = []

    def score(self, candidate, score_calibration=None, *, reach_calibration=None):
        self.calls.append(candidate)
        return {"final_score": self._scores[len(self.calls) - 1]}


class InvalidScorer:
    def score(self, candidate, score_calibration=None, *, reach_calibration=None):
        return {}


def test_rejects_empty_and_blank_threads():
    for tweets in ([], [{"text": "   "}], [{"text": "", "has_media": False}]):
        with pytest.raises(ValueError):
            rewrite_thread(tweets)


def test_rejects_bare_string_as_thread():
    with pytest.raises(TypeError):
        rewrite_thread("just one tweet")  # type: ignore[arg-type]


def test_rejects_single_mapping_as_thread():
    with pytest.raises(TypeError):
        rewrite_thread({"text": "hook"})  # type: ignore[arg-type]


def test_accepts_tweet_drafts_mappings_and_media_alias():
    report = rewrite_thread(
        [
            TweetDraft(text="Hook line", has_media=True),
            {"text": "Second line", "media_attached": False},
        ]
    )
    assert isinstance(report, RewriteReport)
    assert report.original_hook == "Hook line"


def test_accepts_media_only_tweet():
    report = rewrite_thread([{"text": "", "has_media": True}])
    assert isinstance(report, RewriteReport)
    assert report.format_recommendation.format == "single_post"


def test_hook_alternatives_are_ranked_and_distinct():
    hook = "I think this is really the BEST #growth hack ever http://example.com"
    report = rewrite_thread([hook])
    alternatives = report.hook_alternatives

    assert alternatives
    assert [item.rank for item in alternatives] == list(
        range(1, len(alternatives) + 1)
    )
    scores = [item.score for item in alternatives]
    assert scores == sorted(scores, reverse=True)
    assert {"strip_filler", "drop_hashtags", "drop_link"} <= {
        item.strategy for item in alternatives
    }
    assert all(item.text != report.original_hook for item in alternatives)


def test_heuristic_ranking_without_scorer():
    report = rewrite_thread(
        ["A plain hook that is long enough to be interesting and clear."]
    )
    assert report.ranking_source == "heuristic"
    assert report.scorer_error is None


def test_rust_scorer_ranks_when_available():
    scorer = RecordingScorer(lambda candidate: candidate["predictions"]["dwell"])
    report = rewrite_thread(["I think this is really great #tips"], scorer=scorer)

    assert report.ranking_source == "rust_scorer"
    assert report.scorer_error is None
    assert len(scorer.calls) == len(report.hook_alternatives) + 2
    scores = [item.score for item in report.hook_alternatives]
    assert scores == sorted(scores, reverse=True)
    for candidate in scorer.calls:
        predictions = candidate["predictions"]
        assert {"favorite", "dwell", "reply", "not_dwelled"} <= set(predictions)
        assert 0.0 <= predictions["dwell"] <= 1.0
        assert candidate["oon_multiplier"] == 1.0
        assert candidate["visibility_labels"] == []


def test_scorer_payload_flags_untrusted_links():
    scorer = RecordingScorer()
    rewrite_thread(["Read the writeup at https://example.com/paper"], scorer=scorer)
    assert any(candidate["has_untrusted_external_url"] for candidate in scorer.calls)


def test_scorer_failure_degrades_to_heuristic():
    scorer = RecordingScorer(error=ScorerUnavailable("scorer binary missing"))
    report = rewrite_thread(["I think this is really great #tips"], scorer=scorer)

    assert report.ranking_source == "heuristic"
    assert report.scorer_error is not None
    assert "scorer binary missing" in report.scorer_error
    assert report.hook_alternatives


def test_invalid_scorer_output_degrades_to_heuristic():
    report = rewrite_thread(
        ["I think this is really great #tips"], scorer=InvalidScorer()
    )
    assert report.ranking_source == "heuristic"
    assert report.scorer_error


def test_split_long_tweet():
    report = rewrite_thread([LONG_TWEET])
    splits = [
        edit for edit in report.structural_edits if edit.edit_type == "split_tweet"
    ]
    assert splits and splits[0].tweet_indices == (0,)
    assert splits[0].after and "\n\n" in splits[0].after
    assert report.format_recommendation.format == "thread"


def test_move_link_out_of_hook():
    report = rewrite_thread(
        [
            "Great writeup https://example.com/paper",
            "Key finding: the effect is large.",
        ]
    )
    moves = [edit for edit in report.structural_edits if edit.edit_type == "move_link"]
    assert moves and moves[0].tweet_indices == (0,)
    assert "http" not in (moves[0].after or "")


def test_single_post_link_suggests_self_reply():
    report = rewrite_thread(["Read this https://example.com"])
    moves = [edit for edit in report.structural_edits if edit.edit_type == "move_link"]
    assert moves and moves[0].tweet_indices == (0,)


def test_merge_short_adjacent_tweets():
    report = rewrite_thread(["Short first line.", "And a short second line."])
    merges = [
        edit for edit in report.structural_edits if edit.edit_type == "merge_tweets"
    ]
    assert merges
    assert merges[0].tweet_indices == (0, 1)
    assert "Short first line." in (merges[0].after or "")


def test_media_in_later_tweet_suggests_moving_to_hook():
    report = rewrite_thread(
        [
            "Hook with no media",
            {"text": "Follow-up with the chart", "has_media": True},
        ]
    )
    edits = [
        edit
        for edit in report.structural_edits
        if edit.edit_type == "move_media_to_hook"
    ]
    assert edits and edits[0].tweet_indices == (0, 1)


def test_long_thread_suggests_consolidation():
    report = rewrite_thread(
        [
            "Opening hook that is specific and sets up the thread.",
            "Second beat with enough detail to be worth keeping around.",
            "Third beat continues the argument with a concrete example.",
            "Tiny.",
            "Fifth beat adds nuance and a counterpoint to the argument.",
            "Sixth beat closes the loop with a takeaway for the reader.",
        ]
    )
    edits = [
        edit
        for edit in report.structural_edits
        if edit.edit_type == "consolidate_thread"
    ]
    assert edits and 3 in edits[0].tweet_indices


def test_empty_hook_promotes_next_tweet():
    report = rewrite_thread(
        [{"text": "", "has_media": True}, "The actual hook line."]
    )
    edits = [
        edit for edit in report.structural_edits if edit.edit_type == "add_hook_text"
    ]
    assert edits and edits[0].after == "The actual hook line."


def test_single_post_for_short_draft():
    recommendation = rewrite_thread(
        ["A compact hook that fits one post."]
    ).format_recommendation
    assert recommendation.format == "single_post"
    assert recommendation.single_post_text


def test_thread_for_overlong_single_tweet():
    recommendation = rewrite_thread([LONG_TWEET]).format_recommendation
    assert recommendation.format == "thread"


def test_thread_for_multi_beat_thread():
    recommendation = rewrite_thread(
        [
            "The hook makes a bold claim about thread pacing and reach.",
            "The second tweet supplies the evidence and a concrete number.",
            "The third tweet turns the evidence into an actionable checklist.",
        ]
    ).format_recommendation
    assert recommendation.format == "thread"


def test_single_post_for_redundant_thread():
    recommendation = rewrite_thread(
        [
            "One solid hook that already says the whole thing clearly.",
            "Thanks!",
        ]
    ).format_recommendation
    assert recommendation.format == "single_post"


def test_format_recommendation_uses_scorer():
    thread = [
        "Opening hook that is specific and sets up the thread.",
        "Second beat with enough detail to be worth keeping around.",
    ]
    baseline = rewrite_thread(thread)
    alternative_count = len(baseline.hook_alternatives)

    favor_single = SequenceScorer([1.0] * alternative_count + [90.0, 10.0])
    single_report = rewrite_thread(thread, scorer=favor_single)
    assert single_report.format_recommendation.format == "single_post"
    assert single_report.format_recommendation.single_post_score == 90.0
    assert single_report.format_recommendation.thread_score == 10.0

    favor_thread = SequenceScorer([1.0] * alternative_count + [10.0, 90.0])
    thread_report = rewrite_thread(thread, scorer=favor_thread)
    assert thread_report.format_recommendation.format == "thread"


def test_report_is_deterministic_and_serializable():
    tweets = ["I think this is really great #tips", "Second beat with more detail."]
    first = rewrite_thread(tweets).as_dict()
    second = rewrite_thread(tweets).as_dict()
    assert first == second
    json.dumps(first)
