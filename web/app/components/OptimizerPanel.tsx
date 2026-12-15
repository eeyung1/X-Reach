"use client";

import { FormEvent, useRef, useState } from "react";

type ThreadTweetDraft = {
  key: string;
  text: string;
  mediaAttached: boolean;
};

type OptimizeTweetAnalysis = {
  index: number;
  hook_strength: number;
  drop_off_risk: number;
  reply_valid: boolean;
  findings: string[];
};

type OptimizeThreadReport = {
  pacing_score: number;
  hook_score: number;
  drop_off_risk: number;
  overall_score: number;
  chain_valid: boolean;
  tweet_count: number;
  tweets: OptimizeTweetAnalysis[];
  pacing_findings: string[];
  chain_errors: string[];
};

type OptimizeHookAlternative = {
  rank: number;
  strategy: string;
  text: string;
  score: number;
};

type OptimizeStructuralEdit = {
  edit_type: string;
  tweet_indices: number[];
  reason: string;
  before: string[];
  after: string | null;
};

type OptimizeRankedRewrites = {
  original_hook: string;
  hook_alternatives: OptimizeHookAlternative[];
  structural_edits: OptimizeStructuralEdit[];
  ranking_source: "heuristic" | "rust_scorer";
  scorer_error: string | null;
};

type OptimizeFormatRecommendation = {
  format: "single_post" | "thread";
  reason: string;
  single_post_score: number;
  thread_score: number;
  single_post_text: string;
};

type OptimizeResponse = {
  thread_report: OptimizeThreadReport;
  ranked_rewrites: OptimizeRankedRewrites;
  format_recommendation: OptimizeFormatRecommendation;
  model_limitations: string[];
};

const MAX_THREAD_TWEETS = 25;
const MAX_TWEET_CHARS = 280;

// Mirrors the rest of the app: relative requests through the gateway, with an
// optional NEXT_PUBLIC_API_URL prefix for deployments that call the API directly.
const API_BASE = (process.env.NEXT_PUBLIC_API_URL ?? "").replace(/\/+$/, "");

function clampPercent(value: number): number {
  return Math.min(100, Math.max(0, Number.isFinite(value) ? value : 0));
}

function riskBand(risk: number): "low" | "medium" | "high" {
  if (risk >= 65) return "high";
  if (risk >= 35) return "medium";
  return "low";
}

function errorDetail(payload: unknown): string | null {
  if (!payload || typeof payload !== "object") return null;
  const detail = (payload as Record<string, unknown>).detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) =>
        item && typeof item === "object" && typeof (item as Record<string, unknown>).msg === "string"
          ? String((item as Record<string, unknown>).msg)
          : null,
      )
      .filter(Boolean);
    return messages.length ? messages.join("; ") : null;
  }
  return null;
}

export default function OptimizerPanel() {
  const nextTweetKey = useRef(2);
  const [tweets, setTweets] = useState<ThreadTweetDraft[]>([
    { key: "tweet-1", text: "", mediaAttached: false },
  ]);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState(
    "Draft a thread to score its flow, spot drop-off, and rank stronger hooks.",
  );
  const [result, setResult] = useState<OptimizeResponse | null>(null);

  function updateTweet(index: number, patch: Partial<ThreadTweetDraft>) {
    setTweets((current) =>
      current.map((tweet, tweetIndex) =>
        tweetIndex === index ? { ...tweet, ...patch } : tweet,
      ),
    );
  }

  function addTweet() {
    if (tweets.length >= MAX_THREAD_TWEETS) return;
    const key = `tweet-${nextTweetKey.current}`;
    nextTweetKey.current += 1;
    setTweets((current) => [...current, { key, text: "", mediaAttached: false }]);
  }

  function removeTweet(index: number) {
    setTweets((current) =>
      current.length <= 1 ? current : current.filter((_, tweetIndex) => tweetIndex !== index),
    );
  }

  function moveTweet(index: number, direction: -1 | 1) {
    setTweets((current) => {
      const target = index + direction;
      if (target < 0 || target >= current.length) return current;
      const reordered = [...current];
      [reordered[index], reordered[target]] = [reordered[target], reordered[index]];
      return reordered;
    });
  }

  function applyHook(hook: string) {
    setTweets((current) =>
      current.map((tweet, index) => (index === 0 ? { ...tweet, text: hook } : tweet)),
    );
    setNotice("Hook copied into tweet 1. Re-run the optimizer to compare the new flow.");
  }

  async function optimizeThread(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const emptyIndex = tweets.findIndex(
      (tweet) => !tweet.text.trim() && !tweet.mediaAttached,
    );
    if (emptyIndex >= 0) {
      setNotice(`Tweet ${emptyIndex + 1} needs text or attached media.`);
      return;
    }

    setBusy(true);
    setResult(null);
    setNotice("Scoring thread flow and ranking rewrites…");
    try {
      const response = await fetch(`${API_BASE}/api/v1/optimize`, {
        method: "POST",
        headers: { Accept: "application/json", "Content-Type": "application/json" },
        body: JSON.stringify({
          tweets: tweets.map((tweet) => ({
            text: tweet.text,
            media_attached: tweet.mediaAttached,
          })),
        }),
      });
      const payload = (await response.json().catch(() => null)) as
        | OptimizeResponse
        | null;
      if (!response.ok) {
        throw new Error(
          errorDetail(payload) ?? `Optimize failed with status ${response.status}.`,
        );
      }
      if (
        !payload?.thread_report ||
        !Number.isFinite(payload.thread_report.overall_score) ||
        !payload.format_recommendation?.format ||
        !Array.isArray(payload.ranked_rewrites?.hook_alternatives)
      ) {
        throw new Error("Optimizer response is incomplete.");
      }
      setResult(payload);
      setNotice("Thread review complete. Nothing was published.");
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "The optimizer request failed.");
    } finally {
      setBusy(false);
    }
  }

  const report = result?.thread_report;
  const rewrites = result?.ranked_rewrites;
  const format = result?.format_recommendation;

  return (
    <section className="optimizer-panel panel" aria-labelledby="optimizer-title">
      <div className="panel-heading optimizer-heading">
        <div>
          <span className="step">03 / THREAD OPTIMIZER</span>
          <h2 id="optimizer-title">Thread composer &amp; optimizer</h2>
        </div>
        <span className="optimizer-mode">ADVISORY · NO POSTING</span>
      </div>

      <p className="optimizer-intro">
        Build the thread in posting order: tweet 1 is the hook and each later tweet is a
        self-reply. The optimizer scores pacing, flags drop-off, ranks hook alternatives,
        and recommends a single post or a thread.
      </p>

      <form onSubmit={optimizeThread}>
        <div className="thread-composer">
          {tweets.map((tweet, index) => (
            <div className="thread-tweet" key={tweet.key}>
              <div className="thread-tweet-topline">
                <span className="thread-tweet-index">
                  {String(index + 1).padStart(2, "0")}
                </span>
                <span>{index === 0 ? "HOOK" : "SELF-REPLY"}</span>
                <div className="thread-tweet-actions">
                  <button
                    type="button"
                    disabled={index === 0}
                    onClick={() => moveTweet(index, -1)}
                    aria-label={`Move tweet ${index + 1} earlier`}
                  >
                    ↑
                  </button>
                  <button
                    type="button"
                    disabled={index === tweets.length - 1}
                    onClick={() => moveTweet(index, 1)}
                    aria-label={`Move tweet ${index + 1} later`}
                  >
                    ↓
                  </button>
                  <button
                    type="button"
                    disabled={tweets.length === 1}
                    onClick={() => removeTweet(index)}
                    aria-label={`Remove tweet ${index + 1}`}
                  >
                    ×
                  </button>
                </div>
              </div>
              <label className="sr-only" htmlFor={`thread-tweet-${tweet.key}`}>
                Tweet {index + 1} text
              </label>
              <textarea
                id={`thread-tweet-${tweet.key}`}
                value={tweet.text}
                maxLength={MAX_TWEET_CHARS}
                disabled={busy}
                onChange={(event) => updateTweet(index, { text: event.target.value })}
                placeholder={
                  index === 0
                    ? "Open with the line that earns the next tap…"
                    : "Add the next beat of the thread…"
                }
              />
              <div className="thread-tweet-meta">
                <label className="thread-media-toggle">
                  <input
                    type="checkbox"
                    checked={tweet.mediaAttached}
                    disabled={busy}
                    onChange={(event) =>
                      updateTweet(index, { mediaAttached: event.target.checked })
                    }
                  />
                  Media attached to this tweet
                </label>
                <span>
                  {tweet.text.length} / {MAX_TWEET_CHARS}
                </span>
              </div>
            </div>
          ))}
        </div>

        <div className="thread-composer-footer">
          <button
            className="alert-secondary-button"
            type="button"
            disabled={busy || tweets.length >= MAX_THREAD_TWEETS}
            onClick={addTweet}
          >
            + Add tweet
          </button>
          <span>
            {tweets.length} / {MAX_THREAD_TWEETS} tweets
          </span>
          <button className="analyze-button" type="submit" disabled={busy}>
            {busy ? "Optimizing…" : "Optimize thread"}
            <span aria-hidden="true">↗</span>
          </button>
        </div>
      </form>

      <p className="optimizer-notice" role="status">
        {notice}
      </p>

      {result && report && rewrites && format && (
        <div className="optimizer-results" aria-live="polite">
          <div className="optimizer-score-row">
            <div
              className="score-ring"
              style={{
                background: `radial-gradient(closest-side, #111916 84%, transparent 86% 99%), conic-gradient(var(--green) 0 ${clampPercent(report.overall_score)}%, #334137 ${clampPercent(report.overall_score)}% 100%)`,
              }}
            >
              <div>
                <strong>{report.overall_score.toFixed(1)}</strong>
                <span>FLOW</span>
              </div>
            </div>
            <div className="optimizer-score-copy">
              <span>THREAD FLOW SCORE</span>
              <strong>{report.overall_score.toFixed(1)}</strong>
              <small>
                Heuristic attention estimate across {report.tweet_count}{" "}
                {report.tweet_count === 1 ? "tweet" : "tweets"} · not a reach forecast
              </small>
              <div className="optimizer-metrics">
                <span>PACING {report.pacing_score.toFixed(1)}</span>
                <span>HOOK {report.hook_score.toFixed(1)}</span>
                <span>AVG DROP-OFF {report.drop_off_risk.toFixed(1)}</span>
                <span className={report.chain_valid ? "is-good" : "is-warn"}>
                  {report.chain_valid ? "CHAIN VALID" : "CHAIN ISSUES"}
                </span>
              </div>
            </div>
          </div>

          {(report.pacing_findings.length > 0 || report.chain_errors.length > 0) && (
            <div className="optimizer-subsection">
              <div className="tweak-title">
                <span>PACING &amp; CHAIN NOTES</span>
                <span>
                  {report.pacing_findings.length + report.chain_errors.length} FOUND
                </span>
              </div>
              <ul className="optimizer-finding-list">
                {report.pacing_findings.map((finding, index) => (
                  <li key={`pacing-${index}`}>
                    <span aria-hidden="true">→</span>
                    {finding}
                  </li>
                ))}
                {report.chain_errors.map((error, index) => (
                  <li className="is-error" key={`chain-${index}`}>
                    <span aria-hidden="true">!</span>
                    {error}
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="optimizer-subsection">
            <div className="tweak-title">
              <span>PER-TWEET DROP-OFF</span>
              <span>{report.tweets.length} TWEETS</span>
            </div>
            <ul className="thread-report-list">
              {report.tweets.map((tweet) => {
                const band = riskBand(tweet.drop_off_risk);
                return (
                  <li className={`thread-report-item risk-${band}`} key={tweet.index}>
                    <div className="thread-report-head">
                      <span>#{tweet.index + 1}</span>
                      <span>HOOK {tweet.hook_strength.toFixed(0)}</span>
                      <span className="thread-report-risk">
                        DROP-OFF {tweet.drop_off_risk.toFixed(0)} · {band.toUpperCase()}
                      </span>
                      {!tweet.reply_valid && (
                        <span className="thread-report-invalid">REPLY CHAIN</span>
                      )}
                    </div>
                    <div
                      className="thread-risk-track"
                      role="img"
                      aria-label={`Drop-off risk ${tweet.drop_off_risk.toFixed(0)} out of 100`}
                    >
                      <span style={{ width: `${clampPercent(tweet.drop_off_risk)}%` }} />
                    </div>
                    {tweet.findings.length > 0 && (
                      <ul className="thread-report-findings">
                        {tweet.findings.map((finding, index) => (
                          <li key={`${tweet.index}-${index}`}>
                            <span aria-hidden="true">!</span>
                            {finding}
                          </li>
                        ))}
                      </ul>
                    )}
                  </li>
                );
              })}
            </ul>
          </div>

          <div className="optimizer-subsection">
            <div className="tweak-title">
              <span>RANKED HOOK ALTERNATIVES</span>
              <span>
                {rewrites.ranking_source === "rust_scorer" ? "RUST SCORER" : "HEURISTIC"}
              </span>
            </div>
            <p className="optimizer-original-hook">
              Current hook: {rewrites.original_hook || "No hook text submitted."}
            </p>
            {rewrites.scorer_error && (
              <p className="optimizer-warning">
                Rust scorer unavailable, ranked heuristically: {rewrites.scorer_error}
              </p>
            )}
            {rewrites.hook_alternatives.length ? (
              <div className="hook-alternatives">
                {rewrites.hook_alternatives.map((alternative) => (
                  <article className="hook-alternative" key={`${alternative.rank}-${alternative.strategy}`}>
                    <div className="hook-alternative-top">
                      <span className="hook-rank">#{alternative.rank}</span>
                      <span>{alternative.strategy.replaceAll("_", " ")}</span>
                      <strong>{alternative.score.toFixed(1)}</strong>
                    </div>
                    <p>{alternative.text}</p>
                    <button
                      type="button"
                      className="hook-use-button"
                      onClick={() => applyHook(alternative.text)}
                    >
                      USE AS HOOK
                    </button>
                  </article>
                ))}
              </div>
            ) : (
              <p className="optimizer-empty">
                No stronger hook alternatives were found for this draft.
              </p>
            )}

            {rewrites.structural_edits.length > 0 && (
              <div className="structural-edits">
                {rewrites.structural_edits.map((edit, index) => (
                  <div className="structural-edit" key={`${edit.edit_type}-${index}`}>
                    <div className="structural-edit-top">
                      <span>{edit.edit_type.replaceAll("_", " ")}</span>
                      <span>
                        TWEET{edit.tweet_indices.length === 1 ? "" : "S"}{" "}
                        {edit.tweet_indices.map((tweetIndex) => tweetIndex + 1).join(", ")}
                      </span>
                    </div>
                    <p>{edit.reason}</p>
                    {edit.before.length > 0 && (
                      <blockquote>{edit.before.join(" / ")}</blockquote>
                    )}
                    {edit.after && <strong>→ {edit.after}</strong>}
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="format-card">
            <div className="placement-top">
              <span>FORMAT RECOMMENDATION</span>
              <span className="placement-icon">↗</span>
            </div>
            <strong>{format.format.replaceAll("_", " ")}</strong>
            <p>{format.reason}</p>
            <div className="format-scores">
              <div>
                <span>SINGLE POST</span>
                <strong>{format.single_post_score.toFixed(1)}</strong>
              </div>
              <div>
                <span>THREAD</span>
                <strong>{format.thread_score.toFixed(1)}</strong>
              </div>
            </div>
            {format.single_post_text && (
              <p className="format-single-post">{format.single_post_text}</p>
            )}
          </div>

          <section
            className="limitation-section"
            aria-labelledby="optimizer-limitations-title"
          >
            <div className="tweak-title" id="optimizer-limitations-title">
              <span>MODEL LIMITATIONS</span>
              <span>READ BEFORE USE</span>
            </div>
            <ul>
              {result.model_limitations.map((limitation) => (
                <li key={limitation}>{limitation}</li>
              ))}
            </ul>
          </section>
        </div>
      )}
    </section>
  );
}
