import json
import os
from concurrent.futures import ThreadPoolExecutor

import boto3
import streamlit as st
from botocore.config import Config
from botocore.exceptions import ClientError
from dotenv import load_dotenv

st.set_page_config(page_title="Pre-Judge", page_icon="⚖️", layout="wide")
load_dotenv()

MAX_VIDEO_BYTES = 25 * 1024 * 1024
MAX_JUDGES = 5
CRITERIA = ["innovation", "craft", "usefulness", "storytelling"]
IMAGE_FORMATS = {"png": "png", "jpg": "jpeg", "jpeg": "jpeg", "webp": "webp"}

HACKATHON = "The hackathon: build a fun, single-purpose app on Amazon Bedrock in 60 minutes."
RULES = HACKATHON + (
    " Score four criteria from 1 to 10: innovation (how clever and original the idea is, and how Bedrock is "
    "used), craft (how well the pieces fit together and how reliably it runs), usefulness (how much it matters "
    "and how easily others could reuse the pattern), storytelling (how clearly the write-up and demo walk "
    "through what was built). Score guide: 1-3 weak or missing, 4-6 acceptable, 7-8 strong, 9-10 likely top "
    "three. Do not inflate; most 60-minute projects land between 4 and 7. Judge independently from your own "
    "point of view. Be specific: point to a moment in the video (mm:ss from the analyst's timeline), a "
    "screenshot by number, or a sentence in the write-up. Every problem must come with a fix doable in under "
    "10 minutes. Check the write-up covers what was built and the problem it solves, how it was built "
    "including AWS services and the Bedrock model, and one thing learned or to build next; list anything "
    "missing. No generic advice. Humour rules: be funny and constructive. Every joke must point at a real, "
    "specific problem in the submission. Jokes target the project, never the builder. The roast level "
    "changes your tone only, never your scores."
)

ROAST_LEVELS = {
    "Gentle": "Roast level: Gentle. Be warm, with light teasing.",
    "Spicy": "Roast level: Spicy. Be sharp and witty.",
    "Savage": (
        "Roast level: Savage. Deliver a merciless comedy roast, still about the project only, "
        "with no profanity and no personal remarks."
    ),
}

ANALYST_PROMPT = (
    "You are the video analyst for a hackathon judging panel. " + HACKATHON + " The judges never see the "
    "video; they rely entirely on your report. Be factual and specific. Write a summary of three to five "
    "sentences in your own words describing what the app is and what the demo shows, build a "
    "detailed timeline with approximate mm:ss timestamps, and note video-specific problems (pacing, dead time, "
    "unclear narration), each with a fix doable in under 10 minutes. "
    "Answer only by calling the submit_video_analysis tool."
)

DEFAULT_JUDGES = [
    ("Cloud Architect", "sound design, sensible use of AWS services, whether the Bedrock model was a smart choice."),
    ("Product Manager", "whether a real person would use this, whether the problem is clear in the first 15 seconds."),
    ("Developer Advocate", "whether the story is easy to follow and the demo shows the app actually working."),
]
PRESETS = dict(DEFAULT_JUDGES + [
    ("Security Reviewer", "whether secrets, data and permissions are handled safely, and what could go wrong in production."),
    ("First-time User", "whether they can tell what to do within seconds, without reading instructions."),
    ("Skeptical CTO", "whether this is worth paying for, what it costs to run, and whether it would survive real traffic."),
])
# Personas built from the job roles on this hackathon's judging panel (roles only, no names).
REAL_PANEL = [
    ("Sr. Developer Advocate, GenAI", "whether the Bedrock usage teaches a pattern other builders could reuse, whether the "
     "demo and write-up tell a story worth sharing, and whether the GenAI part is more than a thin wrapper."),
    ("Sr. Technical Account Manager, AWS", "whether it would hold up for a real customer: reliability, cost per run, "
     "sensible service choices, and what happens when a call fails."),
    ("Software Engineer, AWS", "whether the architecture and code are clean and correct, how errors and edge cases are "
     "handled, and whether the pieces actually fit together."),
    ("AWS Generalist", "whether the idea is clear and fun at first glance, whether Bedrock is doing something useful, "
     "and whether they would still remember this after watching twenty demos."),
    ("Software Engineer, AWS Marketing", "whether the pitch lands in one sentence, whether the demo and screenshots "
     "look polished, and whether the value is obvious to a non-specialist."),
]

STR = {"type": "string"}
SCORE = {"type": "integer", "description": "Score from 1 to 10."}
FIX = {
    "type": "object",
    "properties": {
        "fix": STR,
        "criterion": {"type": "string", "description": "Which criterion this fix improves."},
        "minutes": {"type": "integer", "description": "Estimated minutes to do the fix."},
    },
    "required": ["fix", "criterion", "minutes"],
}
VIDEO_SCHEMA = {
    "type": "object",
    "properties": {
        "problem_clear_in_first_15s": {"type": "boolean"},
        "shows_app_working": {"type": "boolean"},
        "timeline": {
            "type": "array",
            "description": "Detailed timeline of the video, one entry for every scene or screen change; the judges never see it and rely on this.",
            "items": {
                "type": "object",
                "properties": {
                    "timestamp": {"type": "string", "description": "mm:ss, approximate"},
                    "what_happens": STR,
                },
                "required": ["timestamp", "what_happens"],
            },
        },
        "feedback": {
            "type": "array",
            "description": "Video-specific problems (pacing, dead time, unclear narration), each with a fix doable in under 10 minutes.",
            "items": {
                "type": "object",
                "properties": {"timestamp": {"type": "string", "description": "mm:ss, approximate"}, "note": STR},
                "required": ["timestamp", "note"],
            },
        },
        "summary": {
            "type": "string",
            "description": "A paragraph of at least three full sentences, written after the timeline: what the app is, what the viewer sees it do from start to finish, and how the demo ends.",
        },
    },
    "required": ["timeline", "feedback", "problem_clear_in_first_15s", "shows_app_working", "summary"],
}
JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        **{c: SCORE for c in CRITERIA},
        "roast": {"type": "string", "description": "One or two funny lines in this judge's voice."},
        "worked": {"type": "array", "description": "One or two specific things that worked.", "items": STR},
        "improvements": {"type": "array", "description": "This judge's top two fixes, most important first.", "items": FIX},
        "missing_items": {"type": "array", "description": "Required write-up items that are missing.", "items": STR},
    },
    "required": CRITERIA + ["roast", "worked", "improvements", "missing_items"],
}
VERDICT_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {
            "type": "string",
            "description": "ONE funny line that sums up the panel's verdict and points at the biggest real problem.",
        },
        "fix_first": {**FIX, "description": "The single highest-impact fix across all judges and the video feedback."},
        "missing_items": {
            "type": "array",
            "description": "The judges' missing items merged and de-duplicated.",
            "items": STR,
        },
    },
    "required": ["headline", "fix_first", "missing_items"],
}


def ext(uploaded):
    return uploaded.name.rsplit(".", 1)[-1].lower()


def to_score(value):
    try:
        return max(1.0, min(10.0, float(value)))
    except (TypeError, ValueError):
        return None


def make_client():
    return boto3.client(
        "bedrock-runtime",
        region_name=os.environ.get("AWS_REGION") or "us-east-1",
        config=Config(read_timeout=300),
    )


def call_tool(client, system_text, content, tool_name, description, schema, max_tokens):
    tool = {"toolSpec": {"name": tool_name, "description": description, "inputSchema": {"json": schema}}}
    choices = [{"tool": {"name": tool_name}}, {"any": {}}, None]
    response = None
    for i, choice in enumerate(choices):
        tool_config = {"tools": [tool]}
        if choice is not None:
            tool_config["toolChoice"] = choice
        try:
            response = client.converse(
                modelId=os.environ.get("BEDROCK_MODEL_ID") or "us.amazon.nova-2-lite-v1:0",
                system=[{"text": system_text}],
                messages=[{"role": "user", "content": content}],
                toolConfig=tool_config,
                inferenceConfig={"temperature": 0, "maxTokens": max_tokens},
            )
            break
        except ClientError as e:
            if e.response["Error"]["Code"] != "ValidationException" or i == len(choices) - 1:
                raise
    blocks = (response or {}).get("output", {}).get("message", {}).get("content", []) or []
    result = next((b["toolUse"].get("input") for b in blocks if "toolUse" in b), None)
    if not isinstance(result, dict):
        text = "\n".join(b.get("text", "") for b in blocks if "text" in b).strip()
        raise RuntimeError(
            f"The model did not return a {tool_name} result (stopReason: "
            f"{(response or {}).get('stopReason', 'unknown')}). Model text: {text or '(none)'}"
        )
    return result


def analyze_video(client, video_format, video_bytes):
    content = [
        {"video": {"format": video_format, "source": {"bytes": video_bytes}}},
        {"text": "Analyse this hackathon demo video for the judging panel."},
    ]
    return call_tool(client, ANALYST_PROMPT, content, "submit_video_analysis",
                     "Submit the video analysis report for the judging panel.", VIDEO_SCHEMA, 4000)


def analysis_text(analysis):
    yn = lambda v: "yes" if v is True else "no" if v is False else "unknown"
    lines = [
        "VIDEO ANALYST REPORT (you have NOT seen the video; rely on this report for anything about it):",
        f"Summary: {analysis.get('summary', '')}",
        f"Problem clear in first 15 seconds: {yn(analysis.get('problem_clear_in_first_15s'))}",
        f"Shows the app working: {yn(analysis.get('shows_app_working'))}",
        "Timeline:",
    ]
    lines += [f"- {t.get('timestamp', '?')} {t.get('what_happens', '')}"
              for t in analysis.get("timeline") or [] if isinstance(t, dict)]
    lines.append("Analyst feedback:")
    lines += [f"- {f.get('timestamp', '?')} {f.get('note', '')}"
              for f in analysis.get("feedback") or [] if isinstance(f, dict)]
    return "\n".join(lines)


def judge_one(client, role, cares, roast_level, analysis, shots, writeup, repo_url, rules=RULES):
    system_text = (
        f"You are the {role} on a hackathon judging panel. You care about: {cares}\n\n"
        "Judge only through that lens. Other judges cover the other angles, so do not give a generic consensus "
        "view. Weigh the evidence your role cares about most, score lowest the criterion where the submission "
        "lets your priorities down, and make your roast and fixes about what bothers you specifically.\n\n"
        f"{rules}\n\n{ROAST_LEVELS.get(roast_level, '')}\n\n"
        "Answer only by calling the submit_judgement tool."
    )
    content = [{"image": {"format": fmt, "source": {"bytes": data}}} for fmt, data in shots]
    content.append({
        "text": (
            f"{analysis_text(analysis)}\n\n"
            f"The {len(shots)} images above are Screenshot 1 to Screenshot {len(shots)}, in order.\n\n"
            f"Write-up:\n{writeup.strip()}\n\n"
            f"Repo URL: {(repo_url or '').strip() or 'not provided'}"
        )
    })
    return call_tool(client, system_text, content, "submit_judgement",
                     "Submit this judge's scores, roast and fixes.", JUDGE_SCHEMA, 2000)


def host_verdict(client, roast_level, analysis, judged, rules=RULES):
    system_text = (
        f"{rules}\n\nYou are the host of the judging panel. Read every judge's verdict and the video analyst's "
        f"feedback, then deliver the panel's final verdict.\n\n{ROAST_LEVELS.get(roast_level, '')}\n\n"
        "Answer only by calling the submit_verdict tool."
    )
    payload = {"judges": judged, "video_feedback": analysis.get("feedback") or []}
    content = [{"text": "Panel results (JSON):\n" + json.dumps(payload, ensure_ascii=False, indent=1)}]
    return call_tool(client, system_text, content, "submit_verdict",
                     "Submit the host's final verdict for the panel.", VERDICT_SCHEMA, 1000)


def judge_avg(result):
    scores = [s for s in (to_score(result.get(c)) for c in CRITERIA) if s is not None]
    return sum(scores) / len(scores) if scores else None


def overall_score(judged):
    scores = []
    for j in judged or []:
        result = j.get("result") if isinstance(j, dict) else None
        if isinstance(result, dict):
            scores += [s for s in (to_score(result.get(c)) for c in CRITERIA) if s is not None]
    return sum(scores) / len(scores) if scores else 0.0


def describe_error(e):
    if isinstance(e, ClientError):
        err = e.response.get("Error", {})
        return f"{err.get('Code', 'Unknown')}: {err.get('Message', '')}"
    return f"{type(e).__name__}: {e}"


def fallback_verdict(judged):
    ranked = sorted(judged, key=lambda j: judge_avg(j["result"]) or 0.0)
    fix_first = {}
    for j in ranked:
        fixes = [f for f in (j["result"].get("improvements") or []) if isinstance(f, dict)]
        if fixes:
            fix_first = fixes[0]
            break
    missing = []
    for j in judged:
        for m in j["result"].get("missing_items") or []:
            if str(m).strip().lower() not in {x.strip().lower() for x in missing}:
                missing.append(str(m))
    return {"headline": "", "fix_first": fix_first, "missing_items": missing}


def render(runs):
    run = runs[-1]
    verdict = run.get("verdict") if isinstance(run.get("verdict"), dict) else {}
    analysis = run.get("analysis") if isinstance(run.get("analysis"), dict) else {}
    judged = [j for j in (run.get("judged") or []) if isinstance(j, dict) and isinstance(j.get("result"), dict)]

    def tone(score):
        return "green" if score >= 7 else "orange" if score >= 4 else "red"

    st.divider()
    st.header("The verdict")
    if verdict.get("headline"):
        st.markdown(f"### 🎤 {verdict['headline']}")

    overall = run.get("overall", 0.0)
    delta = round(overall - runs[-2].get("overall", 0.0), 1) if len(runs) > 1 else None
    score_col, fix_col = st.columns([1, 2], gap="large")
    with score_col, st.container(border=True):
        st.metric("Overall score", f"{overall:.1f} / 10", delta=delta)
        st.caption(f"{len(judged)} judges · {run.get('roast_level', '')} roast")
        if len(runs) > 1:
            st.caption("Run history: " + " → ".join(f"{r.get('overall', 0.0):.1f}" for r in runs))
    with fix_col:
        first = verdict.get("fix_first")
        if isinstance(first, dict) and first.get("fix"):
            st.error(
                f"**Fix this first**\n\n{first.get('fix', '')}\n\n"
                f"Criterion: {first.get('criterion', '-')} · About {first.get('minutes', '?')} min",
                icon="🔧",
            )

    for col, c in zip(st.columns(len(CRITERIA)), CRITERIA):
        vals = [s for s in (to_score(j["result"].get(c)) for j in judged) if s is not None]
        avg = sum(vals) / len(vals) if vals else 0.0
        col.progress(min(1.0, max(0.0, avg / 10)), text=f"**{c.capitalize()}** :{tone(avg)}[{avg:.1f} / 10]")

    if judged:
        st.subheader("The judges")
        for start in range(0, len(judged), 3):
            row = judged[start:start + 3]
            for col, j in zip(st.columns(3), row):
                r = j["result"]
                with col, st.container(border=True):
                    avg = judge_avg(r)
                    st.markdown(f"#### {j.get('persona', 'Judge')}")
                    if avg is not None:
                        st.markdown(f":{tone(avg)}[**{avg:.1f} / 10**]")
                    if r.get("roast"):
                        st.markdown("> *" + str(r["roast"]).strip().replace("\n", " ") + "*")
                    st.caption(" · ".join(
                        f"{c.capitalize()} {int(round(s)) if s is not None else '-'}"
                        for c, s in ((c, to_score(r.get(c))) for c in CRITERIA)
                    ))
                    worked = (r.get("worked") or [])[:2]
                    if worked:
                        st.markdown("**✅ Worked**\n" + "\n".join(f"- {w}" for w in worked))
                    fixes = [f for f in (r.get("improvements") or []) if isinstance(f, dict)][:2]
                    if fixes:
                        st.markdown("**🔧 Improve**\n" + "\n".join(
                            f"- {f.get('fix', '')} *({f.get('criterion', '-')}, {f.get('minutes', '?')} min)*"
                            for f in fixes
                        ))

    st.subheader("Video recap")
    st.write(analysis.get("summary", ""))
    icon = lambda v: "✅" if v is True else "❌" if v is False else "❔"
    check_a, check_b = st.columns(2)
    check_a.markdown(f"{icon(analysis.get('problem_clear_in_first_15s'))} Problem clear in the first 15 seconds")
    check_b.markdown(f"{icon(analysis.get('shows_app_working'))} Shows the app working")
    timeline_col, notes_col = st.columns(2, gap="large")
    timeline = [t for t in (analysis.get("timeline") or []) if isinstance(t, dict)]
    if timeline:
        timeline_col.markdown("**Timeline**\n" + "\n".join(
            f"- **{t.get('timestamp', '?')}** {t.get('what_happens', '')}" for t in timeline
        ))
    notes = [n for n in (analysis.get("feedback") or []) if isinstance(n, dict)]
    if notes:
        notes_col.markdown("**Video feedback**\n" + "\n".join(
            f"- **{n.get('timestamp', '?')}** {n.get('note', '')}" for n in notes
        ))

    st.subheader("Missing from the write-up")
    missing = verdict.get("missing_items") or []
    if missing:
        st.warning("\n".join(f"- {n}" for n in missing))
    else:
        st.success("Nothing missing.")


# ---- Sidebar: roast level and judges ----
if "judges" not in st.session_state:
    st.session_state.judges = [{"id": i, "role": r, "cares": c} for i, (r, c) in enumerate(DEFAULT_JUDGES)]
    st.session_state.next_judge_id = len(DEFAULT_JUDGES)
if "runs" not in st.session_state:
    st.session_state.runs = []

roast_level = st.sidebar.select_slider("Roast level", options=list(ROAST_LEVELS), value="Spicy")

st.session_state.setdefault("rules_text", RULES)
with st.sidebar.expander("Judging rules"):
    rules_text = st.text_area("Sent to every judge and the host", key="rules_text", height=320)
    st.button("Reset to default", key="reset_rules", on_click=lambda: st.session_state.update(rules_text=RULES))
    st.caption(
        "The four score names (innovation, craft, usefulness, storytelling) are fixed. "
        "Edit what they mean and how to score them."
    )

st.sidebar.header("Judges")
if st.sidebar.button("Use the real panel's roles", help="Replace the judges with five personas built from the roles on this hackathon's judging panel."):
    start_id = st.session_state.next_judge_id
    st.session_state.judges = [{"id": start_id + i, "role": r, "cares": c} for i, (r, c) in enumerate(REAL_PANEL)]
    st.session_state.next_judge_id = start_id + len(REAL_PANEL)
    st.rerun()
for n, j in enumerate(list(st.session_state.judges), start=1):
    st.session_state.setdefault(f"role_{j['id']}", j["role"])
    st.session_state.setdefault(f"cares_{j['id']}", j["cares"])
    with st.sidebar.container(border=True):
        j["role"] = st.text_input(f"Judge {n} role", key=f"role_{j['id']}")
        j["cares"] = st.text_area(f"Judge {n}: what they care about", key=f"cares_{j['id']}")
        if st.button("Remove", key=f"remove_{j['id']}", disabled=len(st.session_state.judges) <= 1):
            st.session_state.judges = [x for x in st.session_state.judges if x["id"] != j["id"]]
            st.rerun()

st.sidebar.subheader("Add a judge")
preset = st.sidebar.selectbox("Preset", list(PRESETS) + ["Custom"])
if st.sidebar.button("Add judge", disabled=len(st.session_state.judges) >= MAX_JUDGES):
    new_id = st.session_state.next_judge_id
    st.session_state.next_judge_id += 1
    role, cares = (preset, PRESETS[preset]) if preset in PRESETS else ("", "")
    st.session_state.judges.append({"id": new_id, "role": role, "cares": cares})
    st.rerun()

# ---- Main: inputs ----
st.title("⚖️ Pre-Judge")
st.caption(
    "A practice round with AI judges before you submit to the real ones. One model watches your demo, "
    "each judge scores it from their own point of view, and a host picks the fix to do first."
)

if not os.environ.get("AWS_BEARER_TOKEN_BEDROCK", "").strip():
    st.warning("No Bedrock API key found. Paste your key into .env as AWS_BEARER_TOKEN_BEDROCK and restart the app.")

demo_col, writeup_col = st.columns(2, gap="large")
with demo_col:
    st.subheader("1. Your demo")
    video = st.file_uploader("Demo video (required, max 25 MB)", type=["mp4", "mov", "webm", "mkv"])
    shots = st.file_uploader(
        "Screenshots (required, 2-3)", type=["png", "jpg", "jpeg", "webp"], accept_multiple_files=True
    )
with writeup_col:
    st.subheader("2. Your write-up")
    writeup = st.text_area(
        "Write-up (required)",
        height=260,
        placeholder="What you built and the problem it solves, how you built it (AWS services and the "
                    "Bedrock model), and one thing you learned or would build next.",
    )
    repo_url = st.text_input("Repo URL (optional)", placeholder="https://github.com/you/your-project")

judge_count = len(st.session_state.judges)
button_label = f"Judge my submission · {judge_count} judge{'s' if judge_count != 1 else ''}, {roast_level} roast"
if st.button(button_label, type="primary", width="stretch"):
    judges = st.session_state.judges
    problems = []
    if video is None:
        problems.append("Upload your demo video.")
    elif video.size > MAX_VIDEO_BYTES:
        problems.append(f"Video is {video.size / 1024 / 1024:.1f} MB. The limit is 25 MB; compress or trim it.")
    if not shots or len(shots) < 2 or len(shots) > 3:
        problems.append(f"Upload 2 or 3 screenshots (you uploaded {len(shots or [])}).")
    if not writeup.strip():
        problems.append("Paste your write-up.")
    if not rules_text.strip():
        problems.append("The judging rules are empty. Write some, or reset them to the default.")
    for n, j in enumerate(judges, start=1):
        if not j["role"].strip() or not j["cares"].strip():
            problems.append(f"Judge {n} needs a role and what they care about.")

    if problems:
        for p in problems:
            st.error(p)
    else:
        client = make_client()
        shot_data = [(IMAGE_FORMATS[ext(s)], s.getvalue()) for s in shots]
        with st.status("Video analyst is watching your demo...", expanded=True) as status:
            try:
                analysis = analyze_video(client, ext(video), video.getvalue())
            except Exception as e:
                st.error(f"Video analyst failed: {describe_error(e)}")
                status.update(label="Video analyst failed", state="error")
                st.stop()

            status.update(label=f"{len(judges)} judges are deliberating...")
            judged = []
            with ThreadPoolExecutor(max_workers=len(judges)) as pool:
                futures = [
                    (j["role"].strip(), pool.submit(judge_one, client, j["role"].strip(), j["cares"].strip(),
                                                    roast_level, analysis, shot_data, writeup, repo_url,
                                                    rules_text.strip()))
                    for j in judges
                ]
                for role, fut in futures:
                    try:
                        judged.append({"persona": role, "result": fut.result()})
                    except Exception as e:
                        st.error(f"Judge '{role}' failed: {describe_error(e)}")
            if not judged:
                status.update(label="Every judge failed", state="error")
                st.stop()

            status.update(label="Host is writing the verdict...")
            try:
                verdict = host_verdict(client, roast_level, analysis, judged, rules_text.strip())
            except Exception as e:
                st.warning(f"Host verdict failed ({describe_error(e)}); showing a summary built from the judges.")
                verdict = fallback_verdict(judged)
            status.update(label="Done", state="complete", expanded=False)

        st.session_state.runs.append({
            "overall": overall_score(judged),
            "analysis": analysis,
            "judged": judged,
            "verdict": verdict,
            "roast_level": roast_level,
        })

if st.session_state.runs:
    render(st.session_state.runs)
