# Optimizer API: `POST /api/v1/optimize`

**Status: planned contract.** The endpoint is defined by Milestone 9 backlog tasks
31 (`task-thread-flow-analyzer`), 32 (`task-rewrite-engine`) and 33
(`task-optimize-endpoint`). This document packages the intended contract for
creators and integrators. Field names and limits are proposals until task 33
lands; if the implementation differs, update this file in the same change.

The optimizer reviews a **draft thread** and answers three questions:

1. How well does the thread hold attention, tweet by tweet?
2. What are the strongest rewrites, ranked?
3. Should this ship as a single post or as a thread?

It is an advisory tool. It does not predict impressions, virality or
distribution, and it does not post anything to X.

---

## Endpoint summary

| Property | Value |
| --- | --- |
| Method and path | `POST /api/v1/optimize` |
| Request body | JSON `ThreadOptimizeRequest` |
| Success response | `200 OK` with `OptimizeResponse` |
| Validation failure | `422 Unprocessable Entity` |
| Existing endpoints | `/api/v1/analyze` and `/api/v1/placement` are unchanged |

The analyzer is deterministic: it performs no network calls and downloads no
models. Rewrite ranking uses the existing Rust scorer when it is available and
falls back to deterministic heuristics when it is not, so the endpoint does not
fail just because the scorer is unavailable.

---

## Request: `ThreadOptimizeRequest`

```json
{
  "tweets": [
    {
      "text": "Most creators think the algorithm hates them. It doesn't. It just can't read their first line.",
      "media_attached": false
    },
    {
      "text": "Here is the pre-flight check I run before every post:",
      "media_attached": false
    },
    {
      "text": "1. Put the payoff in the first 8 words.\n2. Make tweet 2 a bridge, not a restatement.\n3. End on a question people can answer in one line.",
      "media_attached": true
    }
  ]
}
```

### `ThreadTweet`

| Field | Type | Required | Rules (proposed) | Meaning |
| --- | --- | --- | --- | --- |
| `text` | string | yes | `max_length=280`; may be empty only when media is attached | The tweet text exactly as it would be posted |
| `media_attached` | boolean | no (default `false`) | - | Whether an image or video is attached to this tweet |

### Request-level rules (proposed)

- `tweets` must contain at least 1 and at most 25 entries.
- At least one tweet must have non-blank text or `media_attached: true`.
- Unknown fields are rejected (`extra="forbid"`), matching the rest of the API.
- Tweets are ordered as they would be posted: index 0 is the hook, and each
  later tweet is a self-reply to the previous one.
- Only text and a media flag are analyzed. No media file is uploaded or stored
  by this endpoint.

---

## Response: `OptimizeResponse`

```json
{
  "thread_report": {
    "thread_flow_score": 72.5,
    "pacing": {
      "tweet_count": 3,
      "average_words": 24.7,
      "longest_tweet_words": 34,
      "rhythm_notes": [
        "Tweet 1 is longer than tweet 0; consider moving detail into a later reply."
      ]
    },
    "tweets": [
      {
        "index": 0,
        "hook_strength": 81.0,
        "drop_off_risk": "low",
        "warnings": []
      },
      {
        "index": 1,
        "hook_strength": 54.0,
        "drop_off_risk": "medium",
        "warnings": ["Tweet 1 restates tweet 0 instead of adding new information."]
      },
      {
        "index": 2,
        "hook_strength": 76.0,
        "drop_off_risk": "low",
        "warnings": ["Media is attached to the closing tweet; the hook has no visual."]
      }
    ],
    "self_reply_chain": {
      "valid": true,
      "issues": []
    }
  },
  "ranked_rewrites": [
    {
      "rank": 1,
      "tweet_index": 1,
      "kind": "structural_edit",
      "original": "Here is the pre-flight check I run before every post:",
      "rewrite": "Here is the 30-second check that catches the mistakes I used to make after posting:",
      "rationale": "Adds a concrete payoff and a time cost, so the second tweet earns the click into the thread.",
      "projected_model_score": 0.184,
      "scoring_source": "rust-core"
    },
    {
      "rank": 2,
      "tweet_index": 0,
      "kind": "hook_alternative",
      "original": "Most creators think the algorithm hates them. It doesn't. It just can't read their first line.",
      "rewrite": "Your first line is the only part of the post the algorithm reliably reads. Here is how to write it.",
      "rationale": "Leads with the reader's problem and a promise, and keeps the curiosity gap open.",
      "projected_model_score": null,
      "scoring_source": "heuristic"
    }
  ],
  "format_recommendation": {
    "recommended_format": "thread",
    "rationale": "Three short beats with a list payoff read better as a thread; the hook is strong enough to carry a reply chain.",
    "suggested_single_post": "Your first line is the only part of the post the algorithm reliably reads. Put the payoff in the first 8 words, make the next line a bridge, and end with a one-line question."
  },
  "model_limitations": [
    "Thread Flow Score is a heuristic attention estimate, not a probability of reach or engagement.",
    "Hook strength and drop-off risk are rule-based signals over text and media flags; no audience data is used.",
    "Model scores compare weighted action propensities; they do not predict impressions, virality, or distribution.",
    "Live ranking parameters, account state, audience response, and platform changes are outside this model."
  ]
}
```

### `ThreadReport`

| Field | Type | Meaning |
| --- | --- | --- |
| `thread_flow_score` | float, `0-100` | Composite attention score for the whole thread. Heuristic; not a reach forecast |
| `pacing` | `PacingReport` | Length and rhythm summary |
| `tweets` | list of `TweetFlowReport` | One entry per submitted tweet, in order |
| `self_reply_chain` | `SelfReplyChainReport` | Whether the thread is a valid self-reply chain |

### `PacingReport`

| Field | Type | Meaning |
| --- | --- | --- |
| `tweet_count` | integer | Number of tweets analyzed |
| `average_words` | float | Mean word count across tweets |
| `longest_tweet_words` | integer | Word count of the longest tweet |
| `rhythm_notes` | list of strings | Human-readable pacing observations |

### `TweetFlowReport`

| Field | Type | Meaning |
| --- | --- | --- |
| `index` | integer, `>= 0` | Position in the submitted thread |
| `hook_strength` | float, `0-100` | How strongly this tweet opens (curiosity, specificity, payoff) |
| `drop_off_risk` | `"low" \| "medium" \| "high"` | Likelihood that readers skip the rest of the thread here |
| `warnings` | list of strings | Specific, actionable issues for this tweet |

### `SelfReplyChainReport`

| Field | Type | Meaning |
| --- | --- | --- |
| `valid` | boolean | Whether the sequence is a clean author self-reply chain |
| `issues` | list of strings | Problems such as a missing bridge or a tweet that reads as a reply to someone else |

### `RankedRewrite`

| Field | Type | Meaning |
| --- | --- | --- |
| `rank` | integer, `>= 1` | 1 is the strongest suggestion |
| `tweet_index` | integer or null | Target tweet; `null` for a whole-thread edit |
| `kind` | `"hook_alternative" \| "structural_edit" \| "format_change"` | Rewrite category |
| `original` | string or null | Text being replaced, when the rewrite targets one tweet |
| `rewrite` | string | Suggested replacement text or structural instruction |
| `rationale` | string | Why this rewrite should help |
| `projected_model_score` | float or null | Local Rust scorer output for the rewrite, when the scorer is available |
| `scoring_source` | `"rust-core" \| "heuristic"` | How the rewrite was ranked |

`projected_model_score` is a model score, not a percentile or an impression
forecast. It is comparable only within this response.

### `FormatRecommendation`

| Field | Type | Meaning |
| --- | --- | --- |
| `recommended_format` | `"single_post" \| "thread"` | Recommended packaging |
| `rationale` | string | Why that format fits this draft |
| `suggested_single_post` | string or null | A condensed single-post version when `single_post` is recommended |

All responses include `model_limitations`, mirroring `/api/v1/analyze`.

---

## Reading the output

- **Thread Flow Score** is a relative attention estimate from 0 to 100. Use it
  to compare drafts, not to predict views.
- **Hook strength** is per tweet. The first tweet matters most, but a strong
  hook followed by a weak bridge still loses readers.
- **Drop-off risk** flags the tweet where readers are most likely to leave.
  Fix the highest-risk tweet before polishing anything else.
- **Ranked rewrites** are alternatives, not obligations. Take the rationale,
  not necessarily the exact wording.
- **Format recommendation** answers "one post or a thread?" before you spend
  time writing replies.

## Error responses

| Status | When |
| --- | --- |
| `422` | Empty `tweets`, more than the allowed maximum, text over 280 characters, no text or media anywhere, or unknown fields |

Validation errors follow the existing FastAPI detail format: a list of
`{"loc": [...], "msg": "...", "type": "..."}` entries.

## Open contract questions

These are deliberately unresolved and belong to task 33:

- Final maximum thread length (25 is proposed).
- Whether the request should accept an optional `intent` or `audience` hint.
- Exact naming of `thread_flow_score`, `hook_strength` and `drop_off_risk`.
- Whether `format_recommendation` should always include
  `suggested_single_post`, or only when `single_post` wins.
- Whether rewrite ranking should expose the raw scorer components.

## Related documentation

- [Creator workflows and sample prompts](creator-workflows.md)
- [Compliance and data retention](compliance.md)
- [API service README](../services/api/README.md)
- [Project README](../README.md)
