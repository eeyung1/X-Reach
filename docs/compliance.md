# Compliance and data retention (launch gate)

**Status: OPEN launch gate. This document does not claim that compliance is
solved.** It records what the system stores today, why, a proposed retention
policy, and the decisions that still need an owner before launch.

This is an engineering summary, not legal advice. NDPR-related conclusions need
review by the project owner and, where appropriate, a qualified data protection
professional. The Nigeria Data Protection Regulation (NDPR, 2019) and the
Nigeria Data Protection Act (NDPA, 2023) are the reference regime assumed here;
the owner should confirm which obligations apply to the deployment.

---

## What is stored today

The API persists state in a single SQLite database at `XREACH_DATABASE_PATH`
(default `/tmp/xreach.sqlite3`). In the Compose deployment it lives on the
`/data` volume so it survives container restarts. The database uses WAL mode and
restricted file permissions because it contains webhook secrets.

| Table | Stored content | Source |
| --- | --- | --- |
| `drafts` | `draft_id`, `creator_id`, optional 24h impression baseline, full draft payload JSON (text, media types, content hash, model score, percentile, local topic codes), `recorded_at` | `POST /api/v1/telemetry/drafts` |
| `attributions` | `draft_id`, `published_tweet_id`, publication payload JSON (surface, timestamps, conversation and reply IDs), `recorded_at` | `POST /api/v1/telemetry/publications` |
| `outcome_snapshots` | `draft_id`, horizon, `published_tweet_id`, `observed_at`, outcome payload JSON (impressions, likes, replies, reposts, quotes, bookmarks, profile visits, follows, video views) | `POST /api/v1/telemetry/outcomes` |
| `creator_baselines` | `creator_id`, log-normal distribution parameters, observation count, format breakdown | Radar archive ingest |
| `alert_rules` | Rule JSON (thresholds, SimCluster filters) | `PUT /api/v1/alerts` |
| `alert_webhooks` | Webhook URL, **secret**, delivery format | `PUT /api/v1/alerts` |

Other data handling worth recording:

- **In memory only:** the radar event ring (recent seeds) is process-local and
  is lost on restart. It is not written to the database.
- **Not stored by the optimizer:** `/api/v1/optimize` accepts text and media
  flags only. It does not receive or persist media files.
- **Media uploads to `/api/v1/analyze`:** processed in the request; the public
  API payload intentionally omits embeddings and raw features. Draft telemetry
  stores media *types*, not the files themselves.
- **Environment and logs:** ingest and admin tokens live in environment
  variables. Application logs can contain tweet IDs in warning and exception
  messages.

### Who can appear in the data

- The **creator** who registers a draft (`creator_id`, account context).
- **Published post identifiers** and conversation IDs.
- **Third parties** whose text or handle may appear inside a draft or alert
  payload.
- **Webhook operators**, whose endpoint URL and secret are stored.

---

## Why it is stored

| Purpose | Data used |
| --- | --- |
| Score comparison and calibration | Draft text, model score, percentile, local topic codes |
| Closed-loop attribution (draft to published post) | Draft ID, published tweet ID, publication context |
| Measuring Creator Lift Delta | Baseline impressions, 24h/7d outcome snapshots |
| Personal trend reporting | Creator baseline distribution |
| Reply-timing alerts | Alert rules, webhook targets |

There is no advertising or resale use in the current codebase.

---

## Retention proposal

**Proposed, pending owner sign-off. No purge job or deletion endpoint exists
today**, so these periods cannot yet be enforced automatically.

| Data | Proposed default | Rationale | Configurable |
| --- | --- | --- | --- |
| Raw draft text and draft payloads | 30 days after registration | Shortest period that still supports a post-mortem | `XREACH_RETENTION_DRAFT_DAYS` (proposed) |
| Attributions | 90 days | Needed to link outcomes to drafts | `XREACH_RETENTION_ATTRIBUTION_DAYS` (proposed) |
| Outcome snapshots (24h/7d) | 13 months | Covers a year of seasonal comparison, then ages out | `XREACH_RETENTION_OUTCOME_DAYS` (proposed) |
| Creator baselines | Until erasure request | Aggregate distribution, not raw text | Deletion endpoint (proposed) |
| Alert webhooks and rules | Until the operator removes them | Operational configuration | `PUT /api/v1/alerts` |
| Database backups | 30 days | Recovery window | Deployment policy |
| Application logs | 14 days | Debugging window | Deployment policy |

Retention principles behind the proposal:

1. Keep identifiers longer than content. Aggregate outcomes can outlive raw text.
2. Delete on request first, age out second.
3. Never copy production data into test fixtures without redaction.

---

## Open decisions (launch gate)

Each item needs an explicit decision and an owner before launch. Unchecked means
open.

- [ ] **Lawful basis** for processing draft text, creator IDs, and third-party text.
- [ ] **Privacy notice** written in plain language and shown before telemetry is enabled.
- [ ] **Consent or opt-in** flow for telemetry, and a one-step opt-out.
- [ ] **Data subject access and erasure** procedure, including a deletion API and
      confirmation that cascade deletes remove drafts, attributions and outcomes.
- [ ] **Retention enforcement**: a scheduled purge job with tests, not just a table in this document.
- [ ] **Encryption at rest** for the database, especially webhook secrets, or a
      decision to store only a secret reference.
- [ ] **Cross-border transfer** decision if the database or backups leave the
      deployment host.
- [ ] **Pseudonymization** decision for `creator_id` and `account_id`.
- [ ] **Data protection impact assessment** (DPIA) for profiling-style scoring.
- [ ] **Breach notification** runbook and owner contact.
- [ ] **Age policy** and handling of content involving minors.
- [ ] **Third-party personal data** in drafts: guidance to creators and a takedown path.
- [ ] **Model improvement** decision: whether stored data may be used to calibrate
      shared models, and how that is disclosed.
- [ ] **Webhook secrecy**: rotation policy and what the operator is told about it.
- [ ] **Retention review** scheduled after launch with real usage volumes.

---

## Launch gate checklist

- [ ] All open decisions above are resolved or explicitly accepted by the owner.
- [ ] Retention is enforced by code, with a test that proves old rows are removed.
- [ ] Deletion is exercised end to end on a copy of the production schema.
- [ ] The privacy notice matches what the code actually stores.
- [ ] The database is not shipped with sample or real creator data.
- [ ] A named owner is responsible for data protection questions after launch.

Until these are checked, treat NDPR/data retention as **unresolved** and do not
represent the product as compliant.

---

## Related documentation

- [Optimizer API contract](optimizer.md)
- [Creator workflows](creator-workflows.md)
- [API service README](../services/api/README.md)
- [Project README](../README.md)
