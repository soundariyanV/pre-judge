import html
import json
import os
from concurrent.futures import ThreadPoolExecutor

import boto3
import streamlit as st
from botocore.config import Config
from botocore.exceptions import ClientError
from dotenv import load_dotenv

st.set_page_config(page_title="Pre-Judge", layout="wide")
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


CSS = """<style>
:root {
  --pj-ink: #1C1917; --pj-muted: #6B645B; --pj-line: #E2DCD2; --pj-card: #FFFFFF;
  --pj-accent: #C2410C; --pj-accent-soft: #FDF1E7; --pj-track: #EDE8DF;
  --pj-good: #2F7D4F; --pj-ok: #B7791F; --pj-low: #B42318;
  --pj-serif: "Source Serif 4", "Source Serif Pro", "Source Serif", Georgia, serif;
}
.block-container { max-width: 1180px; padding-top: 2.75rem; padding-bottom: 4rem; }
.pj-eyebrow, .pj-label {
  font-size: .7rem; letter-spacing: .13em; text-transform: uppercase; font-weight: 700; color: var(--pj-muted);
}
.pj-eyebrow { color: var(--pj-accent); }
.pj-title {
  font-family: var(--pj-serif); font-size: 3.5rem; line-height: 1.05; font-weight: 700;
  letter-spacing: -.02em; margin: .25rem 0 .6rem; color: var(--pj-ink);
}
.pj-lede { font-size: 1.08rem; line-height: 1.55; color: var(--pj-muted); max-width: 44rem; margin: 0; }
.pj-steps { display: grid; grid-template-columns: repeat(3, 1fr); gap: .75rem; margin: 1.5rem 0 .75rem; }
.pj-step { border: 1px solid var(--pj-line); border-radius: .8rem; padding: .85rem 1rem; background: var(--pj-card); }
.pj-step b { display: block; margin-bottom: .2rem; font-size: .7rem; letter-spacing: .13em; text-transform: uppercase; color: var(--pj-accent); }
.pj-step span { font-size: .93rem; line-height: 1.45; color: var(--pj-ink); }
.pj-stephead { display: flex; align-items: center; gap: .6rem; font-family: var(--pj-serif); font-size: 1.45rem; font-weight: 700; margin: 1rem 0 .35rem; }
.pj-stephead span {
  display: inline-flex; align-items: center; justify-content: center; width: 1.65rem; height: 1.65rem; border-radius: 999px;
  background: var(--pj-ink); color: #fff; font-family: inherit; font-size: .85rem;
}
.pj-card {
  background: var(--pj-card); border: 1px solid var(--pj-line); border-radius: .9rem; padding: 1.25rem 1.35rem;
  box-shadow: 0 1px 2px rgba(28, 25, 23, .04);
}
.pj-headline {
  font-family: var(--pj-serif); font-size: 1.85rem; line-height: 1.3; font-style: italic; color: var(--pj-ink);
  border-left: 4px solid var(--pj-accent); padding: .15rem 0 .15rem 1.15rem; margin: .25rem 0 1.5rem;
}
.pj-top { display: grid; grid-template-columns: minmax(230px, 1fr) 2.2fr; gap: 1rem; align-items: stretch; }
.pj-score-num { font-family: var(--pj-serif); font-size: 4.2rem; font-weight: 700; line-height: 1; margin: .5rem 0 .6rem; }
.pj-score-num span { font-size: 1.15rem; font-weight: 400; color: var(--pj-muted); margin-left: .35rem; }
.pj-delta { display: inline-block; font-size: .8rem; font-weight: 600; border-radius: 999px; padding: .15rem .65rem; margin-bottom: .55rem; }
.pj-delta.up { background: #E7F4EC; color: var(--pj-good); }
.pj-delta.down { background: #FBEAE8; color: var(--pj-low); }
.pj-delta.flat { background: var(--pj-track); color: var(--pj-muted); }
.pj-meta { font-size: .83rem; color: var(--pj-muted); line-height: 1.6; }
.pj-fix { background: var(--pj-accent-soft); border-color: #F3D3BC; }
.pj-fix .pj-label { color: var(--pj-accent); }
.pj-fix-text { font-size: 1.18rem; line-height: 1.5; margin: .5rem 0 .9rem; color: var(--pj-ink); }
.pj-chip {
  display: inline-block; font-size: .74rem; line-height: 1.5; border: 1px solid var(--pj-line); border-radius: 999px;
  padding: .05rem .55rem; color: var(--pj-muted); background: #fff; margin-right: .35rem; white-space: nowrap;
}
.pj-grid4 { display: grid; grid-template-columns: repeat(4, 1fr); gap: .75rem; margin: 1rem 0 1.25rem; }
.pj-crit { padding: .9rem 1.1rem; }
.pj-crit-top { display: flex; justify-content: space-between; align-items: baseline; }
.pj-crit-top b { font-family: var(--pj-serif); font-size: 1.55rem; }
.pj-bar { height: 6px; border-radius: 999px; background: var(--pj-track); overflow: hidden; margin-top: .55rem; }
.pj-bar i { display: block; height: 100%; border-radius: 999px; }
.pj-bar i.good, .pj-badge.good { background: var(--pj-good); }
.pj-bar i.ok, .pj-badge.ok { background: var(--pj-ok); }
.pj-bar i.low, .pj-badge.low { background: var(--pj-low); }
.pj-judges { display: grid; grid-template-columns: repeat(auto-fit, minmax(310px, 1fr)); gap: 1rem; margin-bottom: 1.25rem; }
.pj-judge-head { display: flex; justify-content: space-between; align-items: flex-start; gap: .75rem; }
.pj-judge-name { font-family: var(--pj-serif); font-size: 1.28rem; font-weight: 700; line-height: 1.2; }
.pj-badge { color: #fff; font-weight: 700; font-size: .95rem; border-radius: .55rem; padding: .15rem .55rem; white-space: nowrap; }
.pj-roast { font-style: italic; line-height: 1.55; color: #3F3A33; border-left: 3px solid var(--pj-line); padding-left: .85rem; margin: .95rem 0; }
.pj-mini { display: grid; grid-template-columns: repeat(4, 1fr); gap: .4rem; margin: 0 0 1.05rem; }
.pj-mini div { background: #F7F4EE; border-radius: .55rem; padding: .45rem .3rem; text-align: center; }
.pj-mini b { display: block; font-family: var(--pj-serif); font-size: 1.2rem; line-height: 1.1; }
.pj-mini span { font-size: .66rem; letter-spacing: .04em; color: var(--pj-muted); }
.pj-list { margin: .35rem 0 1rem; padding-left: 1.1rem; }
.pj-list li { font-size: .93rem; line-height: 1.5; margin-bottom: .4rem; color: var(--pj-ink); }
.pj-list:last-child { margin-bottom: 0; }
.pj-summary { font-size: 1.02rem; line-height: 1.6; max-width: 52rem; margin: 0 0 .8rem; }
.pj-pill { display: inline-block; border-radius: 999px; padding: .2rem .75rem; font-size: .82rem; font-weight: 600; margin: 0 .4rem .9rem 0; }
.pj-pill.yes { background: #E7F4EC; color: var(--pj-good); }
.pj-pill.no { background: #FBEAE8; color: var(--pj-low); }
.pj-pill.unknown { background: var(--pj-track); color: var(--pj-muted); }
.pj-grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 1rem; margin-bottom: 1.25rem; }
.pj-row { display: grid; grid-template-columns: 3.4rem 1fr; gap: .8rem; padding: .55rem 0; border-top: 1px solid var(--pj-line); font-size: .93rem; line-height: 1.5; }
.pj-row:first-of-type { border-top: 0; margin-top: .35rem; }
.pj-time { font-family: ui-monospace, "SF Mono", Menlo, monospace; font-size: .8rem; font-weight: 600; color: var(--pj-accent); padding-top: .12rem; }
.pj-empty { font-size: .9rem; color: var(--pj-muted); margin-top: .5rem; }
.stButton button[kind="primary"] { padding: .7rem 1rem; font-size: 1rem; font-weight: 600; }
@media (max-width: 900px) {
  .pj-steps, .pj-top, .pj-grid2 { grid-template-columns: 1fr; }
  .pj-grid4 { grid-template-columns: 1fr 1fr; }
}
</style>"""


def esc(value):
    return html.escape(" ".join(str("" if value is None else value).replace("*", "").split()))


def tone(score):
    return "good" if score >= 7 else "ok" if score >= 4 else "low"


def show(markup):
    st.markdown(markup, unsafe_allow_html=True)


def judge_card(j):
    r = j["result"]
    avg = judge_avg(r)
    parts = ['<div class="pj-card">', '<div class="pj-judge-head">',
             f'<div class="pj-judge-name">{esc(j.get("persona", "Judge"))}</div>']
    if avg is not None:
        parts.append(f'<div class="pj-badge {tone(avg)}">{avg:.1f}</div>')
    parts.append("</div>")
    if r.get("roast"):
        parts.append(f'<div class="pj-roast">{esc(r["roast"])}</div>')
    parts.append('<div class="pj-mini">')
    for c in CRITERIA:
        s = to_score(r.get(c))
        parts.append(f'<div><b>{int(round(s)) if s is not None else "-"}</b><span>{c.capitalize()}</span></div>')
    parts.append("</div>")
    worked = (r.get("worked") or [])[:2]
    if worked:
        parts.append('<div class="pj-label">What worked</div><ul class="pj-list">')
        parts += [f"<li>{esc(w)}</li>" for w in worked]
        parts.append("</ul>")
    fixes = [f for f in (r.get("improvements") or []) if isinstance(f, dict)][:2]
    if fixes:
        parts.append('<div class="pj-label">To improve</div><ul class="pj-list">')
        parts += [
            f'<li>{esc(f.get("fix", ""))} <span class="pj-chip">{esc(f.get("criterion", "-"))} · '
            f'{esc(f.get("minutes", "?"))} min</span></li>'
            for f in fixes
        ]
        parts.append("</ul>")
    parts.append("</div>")
    return "".join(parts)


def rows_card(label, rows, text_key, empty):
    parts = [f'<div class="pj-card"><div class="pj-label">{label}</div>']
    parts += [
        f'<div class="pj-row"><span class="pj-time">{esc(r.get("timestamp", "?"))}</span>'
        f'<span>{esc(r.get(text_key, ""))}</span></div>'
        for r in rows
    ]
    if not rows:
        parts.append(f'<div class="pj-empty">{empty}</div>')
    parts.append("</div>")
    return "".join(parts)


def render(runs):
    run = runs[-1]
    verdict = run.get("verdict") if isinstance(run.get("verdict"), dict) else {}
    analysis = run.get("analysis") if isinstance(run.get("analysis"), dict) else {}
    judged = [j for j in (run.get("judged") or []) if isinstance(j, dict) and isinstance(j.get("result"), dict)]

    st.divider()
    st.header("The verdict")
    headline = str(verdict.get("headline") or "").strip().strip('"“”').strip()
    if headline:
        show(f'<div class="pj-headline">&ldquo;{esc(headline)}&rdquo;</div>')

    overall = run.get("overall", 0.0)
    top = ['<div class="pj-top"><div class="pj-card"><div class="pj-label">Overall score</div>',
           f'<div class="pj-score-num">{overall:.1f}<span>/ 10</span></div>']
    if len(runs) > 1:
        delta = round(overall - runs[-2].get("overall", 0.0), 1)
        kind = "up" if delta > 0 else "down" if delta < 0 else "flat"
        top.append(f'<div class="pj-delta {kind}">{delta:+.1f} since last run</div>')
    top.append(f'<div class="pj-meta">{len(judged)} judge{"s" if len(judged) != 1 else ""} · '
               f'{esc(run.get("roast_level", ""))} roast</div>')
    if len(runs) > 1:
        history = " &rarr; ".join(f"{r.get('overall', 0.0):.1f}" for r in runs)
        top.append(f'<div class="pj-meta">Run history: {history}</div>')
    top.append("</div>")
    first = verdict.get("fix_first")
    if isinstance(first, dict) and first.get("fix"):
        top.append(
            '<div class="pj-card pj-fix"><div class="pj-label">Fix this first</div>'
            f'<div class="pj-fix-text">{esc(first.get("fix"))}</div>'
            f'<span class="pj-chip">{esc(first.get("criterion", "-"))}</span>'
            f'<span class="pj-chip">about {esc(first.get("minutes", "?"))} min</span></div>'
        )
    top.append("</div>")
    show("".join(top))

    tiles = ['<div class="pj-grid4">']
    for c in CRITERIA:
        vals = [s for s in (to_score(j["result"].get(c)) for j in judged) if s is not None]
        avg = sum(vals) / len(vals) if vals else 0.0
        tiles.append(
            f'<div class="pj-card pj-crit"><div class="pj-crit-top"><span class="pj-label">{c.capitalize()}</span>'
            f'<b>{avg:.1f}</b></div><div class="pj-bar"><i class="{tone(avg)}" '
            f'style="width:{min(100, max(0, avg * 10)):.0f}%"></i></div></div>'
        )
    tiles.append("</div>")
    show("".join(tiles))

    if judged:
        st.subheader("The judges")
        show('<div class="pj-judges">' + "".join(judge_card(j) for j in judged) + "</div>")

    st.subheader("Video recap")
    if analysis.get("summary"):
        show(f'<p class="pj-summary">{esc(analysis["summary"])}</p>')
    pills = []
    for key, label in (("problem_clear_in_first_15s", "Problem clear in the first 15 seconds"),
                       ("shows_app_working", "Shows the app working")):
        value = analysis.get(key)
        kind, word = ("yes", "yes") if value is True else ("no", "no") if value is False else ("unknown", "unclear")
        pills.append(f'<span class="pj-pill {kind}">{label}: {word}</span>')
    show("<div>" + "".join(pills) + "</div>")
    timeline = [t for t in (analysis.get("timeline") or []) if isinstance(t, dict)]
    notes = [n for n in (analysis.get("feedback") or []) if isinstance(n, dict)]
    show('<div class="pj-grid2">'
         + rows_card("Timeline", timeline, "what_happens", "No timeline was returned.")
         + rows_card("Video feedback", notes, "note", "No video problems flagged.")
         + "</div>")

    st.subheader("Missing from the write-up")
    missing = [m for m in (verdict.get("missing_items") or []) if str(m).strip()]
    if missing:
        show('<div class="pj-card"><ul class="pj-list">' + "".join(f"<li>{esc(m)}</li>" for m in missing) + "</ul></div>")
    else:
        show('<span class="pj-pill yes">Nothing missing</span>')


# ---- Sidebar: roast level and judges ----
if "judges" not in st.session_state:
    st.session_state.judges = [{"id": i, "role": r, "cares": c} for i, (r, c) in enumerate(DEFAULT_JUDGES)]
    st.session_state.next_judge_id = len(DEFAULT_JUDGES)
if "runs" not in st.session_state:
    st.session_state.runs = []

st.html(CSS)
st.sidebar.markdown('<div class="pj-eyebrow">Panel settings</div>', unsafe_allow_html=True)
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
        if st.button("Remove", key=f"remove_{j['id']}", type="tertiary", disabled=len(st.session_state.judges) <= 1):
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
show(
    '<div class="pj-eyebrow">Practice round · Built on Amazon Bedrock</div>'
    '<div class="pj-title">Pre-Judge</div>'
    '<p class="pj-lede">Face an AI judging panel before your hackathon submission reaches the real one. '
    'Get scores, a roast, and fixes you can make in under ten minutes.</p>'
    '<div class="pj-steps">'
    '<div class="pj-step"><b>1 · Analyst</b><span>One model watches your demo video and writes a timestamped report.</span></div>'
    '<div class="pj-step"><b>2 · Judges</b><span>Each judge scores your submission from their own point of view.</span></div>'
    '<div class="pj-step"><b>3 · Host</b><span>A host reads the panel and picks the one fix to do first.</span></div>'
    '</div>'
)

if not os.environ.get("AWS_BEARER_TOKEN_BEDROCK", "").strip():
    st.warning("No Bedrock API key found. Paste your key into .env as AWS_BEARER_TOKEN_BEDROCK and restart the app.")

demo_col, writeup_col = st.columns(2, gap="large")
with demo_col:
    show('<div class="pj-stephead"><span>1</span>Your demo</div>')
    video = st.file_uploader("Demo video (required, max 25 MB)", type=["mp4", "mov", "webm", "mkv"])
    shots = st.file_uploader(
        "Screenshots (required, 2-3)", type=["png", "jpg", "jpeg", "webp"], accept_multiple_files=True
    )
with writeup_col:
    show('<div class="pj-stephead"><span>2</span>Your write-up</div>')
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
