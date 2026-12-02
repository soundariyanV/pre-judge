# Pre-Judge

Repo: https://github.com/soundariyanV/pre-judge

## What I built and the problem it solves

Pre-Judge is a Streamlit app that gives a hackathon team a practice round before the real judging. You upload your demo video, two or three screenshots and your write-up. A panel of AI judges scores the entry from 1 to 10 on the hackathon rubric: innovation, craft, usefulness and storytelling. The panel starts with a Cloud Architect, a Product Manager and a Developer Advocate; you can edit them or add up to five, such as the real judges' roles. Each judge gives a short roast, what worked and two fixes that take under 10 minutes. A roast level (Gentle, Spicy or Savage) changes the tone, not the scores. After you apply fixes and run it again, the app shows how the score changed from the previous run.

The problem: in a 60-minute hackathon you get one shot at judging and no feedback before you submit. This gives you feedback while there is still time to act on it.

## How I built it

The hackathon was to build a fun, single-purpose app on Amazon Bedrock in 60 minutes.

- Amazon Bedrock Converse API, called with boto3 (`bedrock-runtime`).
- Amazon Nova 2 Lite (`us.amazon.nova-2-lite-v1:0`) in three stages. A video analyst call is the only one that sees the video and returns a timestamped report. One call per judge then runs in parallel with that report, the screenshots and the write-up. A final host call reads every judge's result and picks the one fix to do first.
- Sending the video once keeps each run fast and cheap, and separate calls keep the judges independent of each other.
- Structured output through tool use: every call forces a tool with a JSON schema, so no prose parsing.
- The overall score is averaged in code from every judge's scores.
- Streamlit for the UI.
- Bedrock API key for authentication.

## One thing I learned or would build next

> **TODO (write this yourself before submitting):** one thing I learned or would build next.

## Screenshots

Add 2-3 screenshots here when publishing the page:

- [Screenshot 1: upload form]
- [Screenshot 2: scorecard results]
- [Screenshot 3: score change after a re-run]
