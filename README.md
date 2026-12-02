# Pre-Judge

A practice round before your hackathon submission goes to the real judges.

## What Pre-Judge is

Pre-Judge is a Streamlit app. You upload your hackathon demo video, 2-3 screenshots and your write-up. A panel of AI judges scores the project against the hackathon rubric and tells you what to fix. Every fix takes under 10 minutes.

- Judges: the sidebar starts with Cloud Architect, Product Manager and Developer Advocate. You can edit or remove them, or add more (up to 5) from presets (Security Reviewer, First-time User, Skeptical CTO) or write your own, for example the real judges' roles.
- Rubric: innovation, craft, usefulness, storytelling. Each is scored 1-10. The judging rules sent to every judge and the host are editable in the sidebar, so you can paste in another event's criteria; the four score names stay fixed.
- Roast level: Gentle, Spicy or Savage. It changes the tone of the feedback, not the scores. Jokes point at a real problem in the project, never the builder, and every problem comes with a fix.
- Output: a headline verdict and the one fix to do first, a video timeline, and from each judge four scores, a short roast, what worked, its top two fixes and anything missing from the write-up.

### The problem

In a 60-minute hackathon you get one shot at judging, and no feedback before it. You don't find out that your demo buried the point, or that your write-up skipped a required section, until the scores are in. Pre-Judge gives you that feedback while you can still fix it.

## How it works

- Streamlit UI.
- Amazon Bedrock Converse API (boto3 `bedrock-runtime`).
- Every call uses Amazon Nova 2 Lite (`us.amazon.nova-2-lite-v1:0`) in a three-stage pipeline:
  1. Video analyst: one call, the only one that sees the video. Returns a summary, a timestamped timeline, whether the problem is clear in the first 15 seconds, whether the app is shown working, and video feedback.
  2. Judges: one call per judge, run in parallel. Each gets its own persona, the shared judging rules (the rubric), the analyst's report, the screenshots and the write-up.
  3. Host: one text-only call that reads every judge's result and returns a one-line verdict, the single fix to do first, and a merged list of missing write-up items.
- Sending the video once and giving judges the analyst's report keeps a run fast and cheap. Separate calls keep the judges independent of each other.
- Structured output uses tool use. Every call forces a tool with a JSON schema, so the app gets typed data instead of parsing prose.
- The overall score is the average of every judge's four scores, computed in code, not by a model.
- Each run is kept in session state, so re-running after fixes shows the score change.
- Auth is a Bedrock API key in the `AWS_BEARER_TOKEN_BEDROCK` env var, loaded from `.env`.

## How to run it

```
python -m venv .venv && source .venv/bin/activate   # optional
pip install -r requirements.txt
cp .env.example .env    # then paste your Bedrock API key into .env
streamlit run app.py
```

Limits:

- Video: mp4, mov, webm or mkv, up to 25 MB.
- Screenshots: png, jpg, jpeg or webp. Upload 2 or 3.
- Model access to Amazon Nova 2 Lite must be enabled in us-east-1.
- Judges: up to 5 per run.

## Screenshots

Pre-Judge reviewing a mock submission ("Sidequest Supper") with five judges at Spicy roast level. A 54-second recording of the full run is in [docs/demo.mp4](docs/demo.mp4).

Upload form:

![Upload form with video, screenshots and write-up loaded](docs/01-upload-form.png)

Verdict, overall score and the fix to do first:

![Verdict headline, overall score, Fix this first card and criterion bars](docs/02-verdict.png)

Judge cards:

![One card per judge with roast, scores, what worked and what to improve](docs/03-judges.png)

Video recap from the analyst:

![Video summary, timeline and video feedback](docs/04-video-recap.png)
