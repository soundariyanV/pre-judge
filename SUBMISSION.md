# Pre-Judge

A practice round with AI judges before your hackathon submission reaches the real ones.

Repo: https://github.com/soundariyanV/pre-judge

## What I built and the problem it solves

In a 60-minute hackathon you get one shot at judging and no feedback before you submit. You find out that your demo buried the point, or that your write-up skipped a required section, only when the scores are in.

Pre-Judge gives you that feedback while you can still act on it. You upload your demo video, two or three screenshots and your write-up. A panel of AI judges scores the entry on this hackathon's four criteria (innovation, craft, usefulness, storytelling), roasts it, and tells you what to fix. Every fix is sized to take under 10 minutes.

- **The panel is yours to set.** Edit the judges, add up to five, or load personas built from the roles on the real judging panel.
- **Funny, but useful.** A roast level (Gentle, Spicy, Savage) changes the tone, never the scores. Every joke has to point at a real problem and come with a fix.
- **One fix to do first.** A host reads the whole panel and picks the single highest-impact change.
- **See the score move.** Run it again after a fix and the score shows its change from the last run.

## How I built it

Everything runs on **Amazon Bedrock** through the **Converse API** (boto3 `bedrock-runtime`), using **Amazon Nova 2 Lite** (`us.amazon.nova-2-lite-v1:0`) in three stages:

1. **Video analyst, one call.** The only call that sees the video. It returns a timestamped timeline, a summary, and video-specific feedback.
2. **Judges, one call each, in parallel.** Each judge gets its own persona, the shared judging rules, the analyst's report, the screenshots and the write-up. Separate calls keep the judges independent, so they disagree where their priorities differ.
3. **Host, one call.** Reads every judge's result and returns a one-line verdict, the fix to do first, and what is missing from the write-up.

Design choices that made it reliable:

- **The video is sent once.** Judges work from the analyst's report, so a five-judge run on a 60-second video is seven Bedrock calls and finished in about 20 seconds in my tests.
- **Structured output through tool use.** Every call is forced to answer through a tool with a JSON schema, so the app gets typed data and never parses prose.
- **The score is computed in code**, as the average of every judge's four scores, not by a model.
- **Failures degrade, not crash.** If one judge fails the others still report, and if the host fails the app falls back to the lowest-scoring judge's top fix.

The pattern is reusable beyond hackathons: one model summarises the heavy input once, several personas review it in parallel, and a host merges the results. Swapping the rubric and the personas, which are plain text, turns it into a pitch-deck, design or code review panel.

Built with Streamlit, and authenticated with a Bedrock API key.

## One thing I learned or would build next

> **TODO (write this yourself before submitting):** one thing I learned or would build next.

## Screenshots

The screenshots show Pre-Judge reviewing a mock submission, "Sidequest Supper", with the real panel's roles at Spicy roast level.

1. `docs/01-upload-form.png`: the upload form with the video, screenshots and write-up loaded, and five judges in the sidebar.
2. `docs/02-verdict.png`: the verdict, with the host's headline, overall score, "Fix this first" and a bar per criterion.
3. `docs/03-judges.png`: the judge cards, each with a roast, scores, what worked and what to improve.

Optional demo video: `docs/demo.mp4` (44 seconds, a full run from upload to results).
