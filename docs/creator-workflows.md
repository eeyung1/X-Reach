# Creator workflows and sample prompts

This guide is for creators who want better posts, not a lesson in ranking
systems. Every workflow below uses plain language and maps to the optimizer
described in [optimizer.md](optimizer.md).

> X-Reach gives you a second opinion before you post. It does not guarantee
> reach, and it cannot see the live feed's final ranking decision. Treat its
> scores as a checklist, not a promise.

---

## What you need

- Your draft text (up to 280 characters per tweet).
- A note of whether each tweet has an image or video attached.
- Two minutes to read the report and pick one or two fixes.

You do **not** need follower counts, analytics exports, or any technical setup
to use the workflows below.

---

## The five-minute pre-flight

Run this before any post that matters.

1. **Write the hook first.** One sentence: what does the reader get?
2. **Paste the draft** into the optimizer.
3. **Read the drop-off warnings** before the score. The warning names the tweet
   where readers leave.
4. **Take one ranked rewrite**, not all of them. Rewriting everything flattens
   your voice.
5. **Re-run once.** Stop when the warnings you care about are gone. More passes
   rarely help.

---

## Workflow 1: One idea, one post

**Use when:** you have a single insight, joke, or observation.

**Sample prompt**

> Here is my draft: "Shipping on Friday is fine if you can roll back in 30
> seconds. Here's the checklist we use." Should this be one post or a thread?

**What to do with the answer**

- If the format recommendation says `single_post`, tighten the hook and post it.
- If the warnings say the second half is doing too much, cut it and save it for
  a follow-up.

---

## Workflow 2: A long idea that might be a thread

**Use when:** you have more than one beat, but you are not sure the idea earns a
thread.

**Sample prompt**

> Turn this into the shortest thread that still makes sense. Keep my voice.
> Draft: "We spent six months measuring what makes replies get seen. The
> surprise: length barely mattered. What mattered was whether the first line
> gave people a reason to keep reading. Here are the three patterns that
> actually moved the needle..."

**What to do with the answer**

- Check the **self-reply chain** section first. A thread with an invalid chain is
  really a list of unrelated posts.
- Look at **hook strength** for tweet 1 and **drop-off risk** for tweet 2. The
  bridge between the hook and the payoff is where most threads die.
- Use `suggested_single_post` as a fallback if the thread feels padded.

---

## Workflow 3: Fix a thread that sags in the middle

**Use when:** the thread starts strong and then loses energy.

**Sample prompt**

> This thread starts well but tweet 3 feels flat. Give me ranked rewrites that
> keep the argument moving, and tell me which tweet to cut if I have to cut one.

**What to do with the answer**

- Fix the highest `drop_off_risk` tweet first.
- Prefer `structural_edit` rewrites over pure rephrasing when the problem is
  pacing; a prettier version of a redundant tweet is still redundant.
- If two adjacent tweets repeat each other, merge them.

---

## Workflow 4: Join a live conversation

**Use when:** you want to reply to a fast-moving post.

**Sample prompt**

> I want to reply to a viral post about hiring. Here is my reply: "The best
> interview question is the one where the candidate corrects your premise."
> Make it punchier without making it rude, and tell me if it reads as a reply
> to a reply.

**What to do with the answer**

- Keep replies aimed at the **root post**, never at another reply. Nested
  replies are widely excluded from recommendation surfaces.
- Keep it short. The reply competes inside someone else's conversation view.
- Use the hook warnings, not the thread score, for a single reply.

---

## Workflow 5: Learn from what actually happened

**Use when:** a post has been live for a day or a week and you want to know
whether your instincts are improving.

1. Register the draft before posting (this is the telemetry flow, not the
   optimizer).
2. Link the published post to the draft.
3. Record the 24-hour and 7-day numbers.
4. Compare the observed result with the baseline you supplied.

The summary endpoint reports **Creator Lift Delta**: the average percent change
in 24-hour impressions versus your baseline, across posts with a recorded
baseline. It is a personal trend line, not a leaderboard. See
[compliance.md](compliance.md) for what is stored and for how long.

---

## Prompt library

Copy-paste starting points. Replace the bracketed parts.

| Goal | Sample prompt |
| --- | --- |
| Decide format | "Should [draft] be one post or a thread? Explain the trade-off in one sentence." |
| Sharpen the hook | "Give me three hook alternatives for [draft] that keep the same promise but start with the reader's problem." |
| Cut padding | "Which tweet in [thread] adds the least? Propose a merge that keeps the argument intact." |
| Fix the bridge | "Tweet 2 is where people leave. Rewrite it as a bridge that earns tweet 3." |
| Make a reply land | "Is [reply] a valid direct reply to the root post, or does it read as a reply to a reply?" |
| Match media to text | "I have an image on tweet 3. Should it move to tweet 1, or does the text carry the hook on its own?" |
| De-risk tone | "Rewrite [draft] so it is direct without being hostile. Keep it under 280 characters." |
| Post-mortem | "Here are my 24h numbers and my baseline. What is one thing I should change next time?" |

---

## How to read the numbers without over-trusting them

| Signal | What it means | What it does not mean |
| --- | --- | --- |
| Thread Flow Score (0-100) | Relative attention estimate for this thread | Probability of going viral |
| Hook Strength (0-100) | How well a tweet opens | Predicted likes |
| Drop-off Risk (low/medium/high) | Where readers are likely to leave | A guaranteed loss of views |
| Model Score | Weighted action propensities from the local scorer | Impressions or reach |
| Model Score Percentile | Rank within a configured historical reference set | A forecast of distribution |
| Creator Lift Delta | Your observed change versus your own baseline | A comparison to other creators |

The percentile is only shown when a calibration set is configured, and it is a
rank, not a probability. Uncalibrated scores are still useful for comparing two
drafts side by side.

---

## Practical habits that beat any score

- **One idea per post.** If the hook needs a paragraph, it is a thread.
- **Put the payoff early.** The first line is the only line every reader sees.
- **Make the second tweet a bridge.** It should add information, not restate the
  first tweet.
- **End with an easy question.** One-line answers get more replies than essays.
- **Do not stuff links in the hook.** Save references for the last reply.
- **Read your draft out loud.** If you stumble, the reader will too.

---

## Privacy and data

Drafts you register for telemetry, outcome numbers, and alert webhook settings
are stored in the API database. Media files are not stored by the optimizer.
What is stored, why, and the proposed retention periods are documented in
[compliance.md](compliance.md). Do not paste other people's private
information into any tool.

## Related documentation

- [Optimizer API contract](optimizer.md)
- [Compliance and data retention](compliance.md)
- [API service README](../services/api/README.md)
- [Project README](../README.md)
