# Pre-Judge

Repo: <add GitHub URL>

## What I built and the problem it solves

Pre-Judge is a Streamlit app that gives a hackathon team a practice round before the real judging. You upload your demo video, two or three screenshots and your write-up. A panel of three AI judges (Cloud Architect, Product Manager, Developer Advocate; the panel is editable) scores the entry from 1 to 10 on the hackathon rubric: innovation, craft, usefulness and storytelling. It then returns a fix list where every fix takes under 10 minutes. After you apply fixes and run it again, the app shows how the score changed from the previous run.

The problem: in a 60-minute hackathon you get one shot at judging and no feedback before you submit. This gives you feedback while there is still time to act on it.

## How I built it

The hackathon was to build a fun, single-purpose app on Amazon Bedrock in 60 minutes.

- Amazon Bedrock Converse API, called with boto3 (`bedrock-runtime`).
- Amazon Nova 2 Lite (`us.amazon.nova-2-lite-v1:0`) reads the video, the screenshots and the text in a single call.
- Structured output through tool use: a forced `submit_scorecard` tool with a JSON schema, so the app receives a typed scorecard instead of parsing prose.
- Temperature 0.
- The overall score is averaged in code from the 12 judge scores (3 judges, 4 criteria), not asked of the model.
- Streamlit for the UI.
- Bedrock API key for authentication.

## One thing I learned or would build next

> **TODO (write this yourself before submitting):** one thing I learned or would build next.

## Screenshots

Add 2-3 screenshots here when publishing the page:

- [Screenshot 1: upload form]
- [Screenshot 2: scorecard results]
- [Screenshot 3: score change after a re-run]
