import os

import boto3
import streamlit as st
from botocore.config import Config
from botocore.exceptions import ClientError
from dotenv import load_dotenv

st.set_page_config(page_title="Pre-Judge", page_icon="⚖️", layout="wide")
load_dotenv()

MAX_VIDEO_BYTES = 25 * 1024 * 1024
CRITERIA = ["innovation", "craft", "usefulness", "storytelling"]
IMAGE_FORMATS = {"png": "png", "jpg": "jpeg", "jpeg": "jpeg", "webp": "webp"}

SYSTEM_PROMPT = (
    "You are a panel of three hackathon judges reviewing a submission before it goes to the real judges. "
    "Predict how it will score and tell the builder exactly what to fix. The hackathon: build a fun, "
    "single-purpose app on Amazon Bedrock in 60 minutes. Each judge scores four criteria from 1 to 10: "
    "innovation (how clever and original the idea is, and how Bedrock is used), craft (how well the pieces "
    "fit together and how reliably it runs), usefulness (how much it matters and how easily others could "
    "reuse the pattern), storytelling (how clearly the write-up and demo walk through what was built). "
    "Score guide: 1-3 weak or missing, 4-6 acceptable, 7-8 strong, 9-10 likely top three. Do not inflate; "
    "most 60-minute projects land between 4 and 7. Each judge scores independently and may disagree. "
    "Be specific: point to a moment in the video (mm:ss, approximate), a screenshot by number, or a "
    "sentence in the write-up. Every problem must come with a fix doable in under 10 minutes. Check the "
    "write-up covers what was built and the problem it solves, how it was built including AWS services and "
    "the Bedrock model, and one thing learned or to build next; list anything missing. No generic advice. "
    "Answer only by calling the submit_scorecard tool."
)

DEFAULT_JUDGES = [
    ("Cloud Architect", "sound design, sensible use of AWS services, whether the Bedrock model was a smart choice."),
    ("Product Manager", "whether a real person would use this, whether the problem is clear in the first 15 seconds."),
    ("Developer Advocate", "whether the story is easy to follow and the demo shows the app actually working."),
]

SCORE = {"type": "integer", "description": "Score from 1 to 10."}
SCHEMA = {
    "type": "object",
    "properties": {
        "judges": {
            "type": "array",
            "description": "One entry per judge, in the order given.",
            "items": {
                "type": "object",
                "properties": {
                    "persona": {"type": "string"},
                    "innovation": SCORE,
                    "craft": SCORE,
                    "usefulness": SCORE,
                    "storytelling": SCORE,
                    "reaction": {"type": "string", "description": "One sentence."},
                },
                "required": ["persona", "innovation", "craft", "usefulness", "storytelling", "reaction"],
            },
        },
        "video_notes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "timestamp": {"type": "string", "description": "mm:ss, approximate"},
                    "note": {"type": "string"},
                },
                "required": ["timestamp", "note"],
            },
        },
        "screenshot_notes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"screenshot_number": {"type": "integer"}, "note": {"type": "string"}},
                "required": ["screenshot_number", "note"],
            },
        },
        "writeup_notes": {"type": "array", "items": {"type": "string"}},
        "missing_items": {
            "type": "array",
            "description": "Required write-up items that are missing.",
            "items": {"type": "string"},
        },
        "fixes": {
            "type": "array",
            "description": "Fixes, most important first. Maximum 5.",
            "items": {
                "type": "object",
                "properties": {
                    "fix": {"type": "string"},
                    "criterion": {"type": "string", "description": "Which criterion this fix improves."},
                    "minutes": {"type": "integer", "description": "Estimated minutes to do the fix."},
                },
                "required": ["fix", "criterion", "minutes"],
            },
        },
    },
    "required": ["judges", "video_notes", "screenshot_notes", "writeup_notes", "missing_items", "fixes"],
}
TOOL = {
    "toolSpec": {
        "name": "submit_scorecard",
        "description": "Submit the panel's scorecard and fix list for the hackathon submission.",
        "inputSchema": {"json": SCHEMA},
    }
}


def ext(uploaded):
    return uploaded.name.rsplit(".", 1)[-1].lower()


def to_score(value):
    try:
        return max(1.0, min(10.0, float(value)))
    except (TypeError, ValueError):
        return None


def judge(system_text, content):
    client = boto3.client(
        "bedrock-runtime",
        region_name=os.environ.get("AWS_REGION") or "us-east-1",
        config=Config(read_timeout=300),
    )
    choices = [{"tool": {"name": "submit_scorecard"}}, {"any": {}}, None]
    for i, choice in enumerate(choices):
        tool_config = {"tools": [TOOL]}
        if choice is not None:
            tool_config["toolChoice"] = choice
        try:
            return client.converse(
                modelId=os.environ.get("BEDROCK_MODEL_ID") or "us.amazon.nova-2-lite-v1:0",
                system=[{"text": system_text}],
                messages=[{"role": "user", "content": content}],
                toolConfig=tool_config,
                inferenceConfig={"temperature": 0, "maxTokens": 4000},
            )
        except ClientError as e:
            if e.response["Error"]["Code"] != "ValidationException" or i == len(choices) - 1:
                raise


def overall_score(card):
    scores = []
    for j in card.get("judges") or []:
        if isinstance(j, dict):
            scores += [s for s in (to_score(j.get(c)) for c in CRITERIA) if s is not None]
    return sum(scores) / len(scores) if scores else 0.0


def render(runs):
    run = runs[-1]
    card = run["card"]
    judges = [j for j in (card.get("judges") or []) if isinstance(j, dict)]

    st.divider()
    st.header("Scorecard")
    delta = round(run["overall"] - runs[-2]["overall"], 1) if len(runs) > 1 else None
    st.metric("Overall score (out of 10)", f"{run['overall']:.1f} / 10", delta=delta)
    if len(runs) > 1:
        st.caption("Run history: " + " → ".join(f"{r['overall']:.1f}" for r in runs))

    for c in CRITERIA:
        vals = [s for s in (to_score(j.get(c)) for j in judges) if s is not None]
        avg = sum(vals) / len(vals) if vals else 0.0
        st.progress(min(1.0, max(0.0, avg / 10)), text=f"{c.capitalize()}: {avg:.1f} / 10")

    if judges:
        st.subheader("Judges")
        for col, j in zip(st.columns(len(judges)), judges):
            with col:
                st.markdown(f"**{j.get('persona', 'Judge')}**")
                for c in CRITERIA:
                    s = to_score(j.get(c))
                    st.write(f"{c.capitalize()}: {int(round(s)) if s is not None else '-'} / 10")
                st.caption(str(j.get("reaction", "")))

    fixes = [f for f in (card.get("fixes") or []) if isinstance(f, dict)][:5]
    if fixes:
        first = fixes[0]
        st.error(
            f"**Fix this first**\n\n{first.get('fix', '')}\n\n"
            f"Criterion: {first.get('criterion', '-')} · About {first.get('minutes', '?')} min"
        )
        if len(fixes) > 1:
            st.subheader("Then fix")
            for n, f in enumerate(fixes[1:], start=2):
                st.markdown(
                    f"{n}. {f.get('fix', '')} *({f.get('criterion', '-')}, {f.get('minutes', '?')} min)*"
                )

    st.subheader("Video notes")
    for n in card.get("video_notes") or []:
        if isinstance(n, dict):
            st.markdown(f"- **{n.get('timestamp', '?')}** {n.get('note', '')}")
    st.subheader("Screenshot notes")
    for n in card.get("screenshot_notes") or []:
        if isinstance(n, dict):
            st.markdown(f"- **Screenshot {n.get('screenshot_number', '?')}** {n.get('note', '')}")
    st.subheader("Write-up notes")
    for n in card.get("writeup_notes") or []:
        st.markdown(f"- {n}")
    st.subheader("Missing items")
    missing = card.get("missing_items") or []
    for n in missing:
        st.markdown(f"- {n}")
    if not missing:
        st.caption("Nothing missing.")


# ---- Sidebar: judge personas ----
st.sidebar.header("Judges")
personas = []
for i, (role, cares) in enumerate(DEFAULT_JUDGES, start=1):
    r = st.sidebar.text_input(f"Judge {i} role", value=role, key=f"role_{i}")
    c = st.sidebar.text_area(f"Judge {i}: what they care about", value=cares, key=f"cares_{i}")
    personas.append((r, c))

# ---- Main: inputs ----
st.title("⚖️ Pre-Judge")
st.caption("A practice round with three AI judges before you submit to the real ones.")

if not os.environ.get("AWS_BEARER_TOKEN_BEDROCK", "").strip():
    st.warning("No Bedrock API key found. Paste your key into .env as AWS_BEARER_TOKEN_BEDROCK and restart the app.")

video = st.file_uploader("Demo video (required, max 25 MB)", type=["mp4", "mov", "webm", "mkv"])
shots = st.file_uploader(
    "Screenshots (required, 2-3)", type=["png", "jpg", "jpeg", "webp"], accept_multiple_files=True
)
writeup = st.text_area("Write-up (required)", height=220)
repo_url = st.text_input("Repo URL (optional)")

if "runs" not in st.session_state:
    st.session_state.runs = []

if st.button("Judge my submission", type="primary"):
    problems = []
    if video is None:
        problems.append("Upload your demo video.")
    elif video.size > MAX_VIDEO_BYTES:
        problems.append(f"Video is {video.size / 1024 / 1024:.1f} MB. The limit is 25 MB; compress or trim it.")
    if not shots or len(shots) < 2 or len(shots) > 3:
        problems.append(f"Upload 2 or 3 screenshots (you uploaded {len(shots or [])}).")
    if not writeup.strip():
        problems.append("Paste your write-up.")

    if problems:
        for p in problems:
            st.error(p)
    else:
        system_text = SYSTEM_PROMPT + "\n\nThe judges:\n" + "\n".join(
            f"{i}. {r}: {c}" for i, (r, c) in enumerate(personas, start=1)
        )
        content = [{"video": {"format": ext(video), "source": {"bytes": video.getvalue()}}}]
        for s in shots:
            content.append({"image": {"format": IMAGE_FORMATS[ext(s)], "source": {"bytes": s.getvalue()}}})
        content.append({
            "text": (
                f"The {len(shots)} screenshots above are numbered 1 to {len(shots)} in the order given "
                f"(Screenshot 1 is the first image).\n\n"
                f"Write-up:\n{writeup.strip()}\n\n"
                f"Repo URL: {repo_url.strip() or 'not provided'}"
            )
        })

        response = None
        with st.spinner("The judges are watching your demo..."):
            try:
                response = judge(system_text, content)
            except ClientError as e:
                err = e.response.get("Error", {})
                st.error(f"Bedrock call failed: {err.get('Code', 'Unknown')}: {err.get('Message', '')}")
            except Exception as e:
                st.error(f"Bedrock call failed: {type(e).__name__}: {e}")

        if response is not None:
            blocks = response.get("output", {}).get("message", {}).get("content", []) or []
            card = next((b["toolUse"].get("input") for b in blocks if "toolUse" in b), None)
            if not isinstance(card, dict):
                text = "\n".join(b.get("text", "") for b in blocks if "text" in b).strip()
                st.error(
                    f"The model did not return a scorecard (stopReason: {response.get('stopReason', 'unknown')}). "
                    f"Model text: {text or '(none)'}"
                )
            else:
                st.session_state.runs.append({"overall": overall_score(card), "card": card})

if st.session_state.runs:
    render(st.session_state.runs)
