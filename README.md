# Pre-Judge

A practice round before your hackathon submission goes to the real judges.

## What Pre-Judge is

Pre-Judge is a Streamlit app. You upload your hackathon demo video, 2-3 screenshots and your write-up. A panel of three AI judges scores the project against the hackathon rubric and returns a prioritized fix list. Every fix takes under 10 minutes.

- Judges: Cloud Architect, Product Manager, Developer Advocate. You can edit them in the sidebar.
- Rubric: innovation, craft, usefulness, storytelling. Each is scored 1-10.
- Output: scores and a reaction from each judge, notes on the video, screenshots and write-up, a list of missing items, and up to 5 fixes.

### The problem

In a 60-minute hackathon you get one shot at judging, and no feedback before it. You don't find out that your demo buried the point, or that your write-up skipped a required section, until the scores are in. Pre-Judge gives you that feedback while you can still fix it.

## How it works

- Streamlit UI.
- Amazon Bedrock Converse API (boto3 `bedrock-runtime`).
- Amazon Nova 2 Lite (`us.amazon.nova-2-lite-v1:0`) reads the video, images and text in one call.
- Structured output uses tool use. The call forces a `submit_scorecard` tool whose JSON schema is the scorecard: per-judge scores and reaction, video notes with timestamps, screenshot notes, write-up notes, missing items, and up to 5 fixes.
- The overall score is the average of the 12 judge scores (3 judges x 4 criteria), computed in code.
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

## Screenshots

_Screenshot 1: upload form - add image here_

_Screenshot 2: judge scorecard - add image here_

_Screenshot 3: prioritized fix list and score change - add image here_
