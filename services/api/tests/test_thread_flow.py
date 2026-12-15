import json

import pytest
from xreach_api.optimizer.thread import (
    ThreadTweet,
    analyze_thread,
)


def _filler(length: int) -> str:
    base = "Steady pacing keeps readers moving through the thread. "
    return (base * (length // len(base) + 1))[:length]


def _thread(*texts: str, media: tuple[bool, ...] | None = None) -> list[ThreadTweet]:
    flags = media or tuple(False for _ in texts)
    return [
        ThreadTweet(text=text, has_media=flag)
        for text, flag in zip(texts, flags, strict=True)
    ]


def test_analysis_is_deterministic():
    tweets = _thread(
        "Why do most threads fail? Here is the 3-part reason.",
        _filler(140),
        _filler(160),
        media=(True, False, True),
    )

    first = analyze_thread(tweets).to_payload()
    second = analyze_thread(tweets).to_payload()

    assert first == second


def test_hook_strength_rewards_a_sharp_opening():
    strong = analyze_thread(
        [ThreadTweet("Why do 90% of threads fail? Here is the reason.")]
    ).tweets[0]
    weak = analyze_thread([ThreadTweet("I think this is fine maybe.")]).tweets[0]

    assert strong.hook_strength > weak.hook_strength


def test_media_flag_boosts_hook_strength():
    text = "A short opening line about threads"
    without_media = analyze_thread([ThreadTweet(text)]).tweets[0]
    with_media = analyze_thread([ThreadTweet(text, has_media=True)]).tweets[0]

    assert with_media.hook_strength > without_media.hook_strength


def test_long_opening_line_lowers_hook_strength():
    short = analyze_thread([ThreadTweet("A concise opening line.")]).tweets[0]
    long = analyze_thread([ThreadTweet("word " * 60)]).tweets[0]

    assert short.hook_strength > long.hook_strength


def test_pacing_prefers_a_balanced_thread():
    balanced = _thread(*[_filler(150) for _ in range(4)], media=(True, False, False, True))
    lopsided = _thread("tiny", _filler(600), "also small", "x")

    assert analyze_thread(balanced).pacing_score > analyze_thread(lopsided).pacing_score


def test_drop_off_risk_rises_with_position():
    report = analyze_thread(_thread(*[_filler(160) for _ in range(5)]))

    assert report.tweets[-1].drop_off_risk > report.tweets[0].drop_off_risk


def test_long_tweet_has_higher_drop_off_risk():
    short = analyze_thread(_thread("A normal length tweet " + _filler(80), _filler(120)))
    long = analyze_thread(_thread(_filler(600), _filler(120)))

    assert long.tweets[0].drop_off_risk > short.tweets[0].drop_off_risk


def test_linear_self_reply_chain_is_valid():
    report = analyze_thread(
        [
            ThreadTweet("root", tweet_id="t0"),
            ThreadTweet("reply one", tweet_id="t1", in_reply_to_tweet_id="t0"),
            ThreadTweet("reply two", tweet_id="t2", in_reply_to_tweet_id="t1"),
        ]
    )

    assert report.chain_valid is True
    assert report.chain_errors == ()
    assert all(tweet.reply_valid for tweet in report.tweets)


def test_broken_linear_chain_is_invalid():
    report = analyze_thread(
        [
            ThreadTweet("root", tweet_id="t0"),
            ThreadTweet("reply one", tweet_id="t1", in_reply_to_tweet_id="t0"),
            ThreadTweet("skips one", tweet_id="t2", in_reply_to_tweet_id="t0"),
        ]
    )

    assert report.chain_valid is False
    assert any("linear chain" in error for error in report.chain_errors)
    assert report.tweets[2].reply_valid is False


def test_root_must_not_be_a_reply():
    report = analyze_thread(
        [
            ThreadTweet("root", tweet_id="t0", in_reply_to_tweet_id="elsewhere"),
            ThreadTweet("reply", tweet_id="t1", in_reply_to_tweet_id="t0"),
        ]
    )

    assert report.chain_valid is False
    assert any("root" in error for error in report.chain_errors)


@pytest.mark.parametrize(
    ("tweets", "fragment"),
    [
        (
            [
                ThreadTweet("root", tweet_id="t0"),
                ThreadTweet("self", tweet_id="t1", in_reply_to_tweet_id="t1"),
            ],
            "itself",
        ),
        (
            [
                ThreadTweet("root", tweet_id="t0"),
                ThreadTweet("ghost", tweet_id="t1", in_reply_to_tweet_id="missing"),
            ],
            "unknown",
        ),
        (
            [
                ThreadTweet("root", tweet_id="t0"),
                ThreadTweet("dupe", tweet_id="t0", in_reply_to_tweet_id="t0"),
            ],
            "reuses",
        ),
    ],
)
def test_chain_errors_are_reported(tweets, fragment):
    report = analyze_thread(tweets)

    assert report.chain_valid is False
    assert any(fragment in error for error in report.chain_errors)


def test_plain_tweets_form_an_implicit_positional_chain():
    report = analyze_thread(_thread("one", "two", "three"))

    assert report.chain_valid is True
    assert report.chain_errors == ()


def test_empty_thread_is_reported_without_crashing():
    report = analyze_thread([])

    assert report.tweet_count == 0
    assert report.chain_valid is False
    assert report.overall_score == 0.0
    assert report.tweets == ()


def test_single_tweet_is_valid_but_not_yet_a_thread():
    report = analyze_thread([ThreadTweet("Just one post.")])

    assert report.tweet_count == 1
    assert report.chain_valid is True
    assert any("not yet a thread" in finding for finding in report.pacing_findings)


def test_payload_is_json_serializable():
    report = analyze_thread(
        _thread("Why threads stall", _filler(150), _filler(200), media=(True, False, True))
    )

    payload = report.to_payload()

    assert json.loads(json.dumps(payload))["tweet_count"] == 3
    assert len(payload["tweets"]) == 3


def test_scores_stay_within_bounds():
    samples = [
        [],
        [ThreadTweet("short")],
        _thread(*[_filler(150) for _ in range(4)]),
        _thread("x" * 900, "", "medium " * 40),
    ]

    for tweets in samples:
        report = analyze_thread(tweets)
        scores = [
            report.pacing_score,
            report.hook_score,
            report.drop_off_risk,
            report.overall_score,
        ]
        scores.extend(tweet.hook_strength for tweet in report.tweets)
        scores.extend(tweet.drop_off_risk for tweet in report.tweets)
        assert all(0.0 <= score <= 100.0 for score in scores)


def test_mappings_are_accepted_including_media_aliases():
    report = analyze_thread(
        [
            {"text": "root line", "tweet_id": "t0"},
            {"text": "reply line", "media_types": ["image"], "in_reply_to_tweet_id": "t0"},
        ]
    )

    assert report.tweet_count == 2
    assert report.tweets[1].hook_strength > 0
    assert report.chain_valid is True


def test_analysis_makes_no_network_calls(monkeypatch):
    import socket

    def _blocked(*args, **kwargs):
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket, "socket", _blocked)

    report = analyze_thread(_thread("first line", _filler(150), media=(True, False)))

    assert report.tweet_count == 2
