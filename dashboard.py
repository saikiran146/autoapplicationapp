"""
Auto Job Application — Web Dashboard
Run: streamlit run dashboard.py
"""
import base64
import hashlib
import json
import os
import re as _re
import secrets
import sqlite3
import sys
import tempfile
import urllib.parse
from collections import Counter
from datetime import datetime, date
from pathlib import Path

import requests

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

DB_PATH = Path("jobs.db")

st.set_page_config(
    page_title="Auto Job Applier",
    page_icon="💼",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown("""
<style>
    [data-testid="stSidebar"] { background: #0f172a; }
    [data-testid="stSidebar"] * { color: #e2e8f0 !important; }
    [data-testid="stSidebar"] .stSelectbox label,
    [data-testid="stSidebar"] .stMultiSelect label,
    [data-testid="stSidebar"] .stSlider label { color: #94a3b8 !important; }
    .metric-card {
        border-radius: 12px; padding: 18px 22px; color: white; margin-bottom: 6px;
    }
    .metric-label { font-size: 11px; opacity: 0.75; text-transform: uppercase; letter-spacing: 1px; }
    .metric-value { font-size: 32px; font-weight: 700; margin-top: 2px; }
    .metric-sub   { font-size: 11px; opacity: 0.65; margin-top: 3px; }
    .ats-bar-wrap { background:#e5e7eb; border-radius:999px; height:8px; width:100%; margin-top:4px; }
    .ats-bar      { border-radius:999px; height:8px; }
    .job-card     { border:1px solid #e5e7eb; border-radius:10px; padding:14px 18px; margin-bottom:10px; }
    .job-title    { font-size:15px; font-weight:600; color:#1e3a5f; }
    .job-meta     { font-size:12px; color:#6b7280; margin-top:2px; }
    .tag          { display:inline-block; background:#eff6ff; color:#2563eb; border-radius:999px;
                    padding:2px 10px; font-size:11px; margin-right:4px; margin-top:4px; }
    .kw-missing   { display:inline-block; background:#fff7ed; color:#ea580c; border-radius:999px;
                    padding:2px 10px; font-size:11px; margin-right:4px; margin-top:4px; }
    table { width:100%; }
    th { background:#1e3a5f !important; color:white !important; padding:8px 10px; text-align:left; }
    td { padding:7px 10px; border-bottom:1px solid #e5e7eb; font-size:13px; }
    tr:hover td { background:#f0f9ff; }
    a  { color:#2563eb !important; text-decoration:none; }
</style>
""", unsafe_allow_html=True)


# ── Helpers ────────────────────────────────────────────────────────────────────
def ats_color(score):
    if score is None:
        return "#9ca3af"
    if score >= 80:
        return "#16a34a"
    if score >= 60:
        return "#d97706"
    return "#dc2626"


def ats_bar(score):
    if score is None:
        return ""
    color = ats_color(score)
    return (f'<div class="ats-bar-wrap">'
            f'<div class="ats-bar" style="width:{score}%;background:{color}"></div>'
            f'</div>')


@st.cache_data(ttl=15)
def load_db() -> pd.DataFrame:
    if not DB_PATH.exists():
        return pd.DataFrame()
    with sqlite3.connect(DB_PATH) as conn:
        df = pd.read_sql_query("SELECT * FROM jobs ORDER BY created_at DESC", conn)
    if df.empty:
        return df
    df["missing_keywords"] = df["missing_keywords"].apply(lambda x: json.loads(x) if x else [])
    df["missing_count"] = df["missing_keywords"].apply(len)
    df["posted_at"]  = pd.to_datetime(df["posted_at"],  errors="coerce")
    df["created_at"] = pd.to_datetime(df["created_at"], errors="coerce")
    df["applied_at"] = pd.to_datetime(df["applied_at"], errors="coerce")
    df["date"]       = df["created_at"].dt.date
    df["ats_score"]  = pd.to_numeric(df["ats_score"],   errors="coerce")
    return df


def rescore_jobs(df: pd.DataFrame, resume_path: Path) -> pd.DataFrame:
    """Re-score all jobs in parallel (up to 10 concurrent Claude calls)."""
    import sys
    from concurrent.futures import ThreadPoolExecutor, as_completed
    sys.path.insert(0, str(Path(__file__).parent))
    from ats.scorer import score as ats_score_fn

    rows = list(df.iterrows())
    total = len(rows)
    results = {}
    completed = 0

    prog = st.progress(0, text=f"Scoring 0/{total} jobs against your resume...")
    prog_placeholder = st.empty()

    def _score_row(item):
        _, row = item
        try:
            s, missing = ats_score_fn(resume_path, row["title"], row["description"] or "")
        except Exception:
            s, missing = 0.0, []
        return row["job_id"], s, missing

    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = {pool.submit(_score_row, item): item for item in rows}
        for fut in as_completed(futures):
            completed += 1
            job_id, s, missing = fut.result()
            results[job_id] = (s, missing)
            prog.progress(completed / total,
                          text=f"Scoring {completed}/{total} jobs... ({total - completed} left)")

    prog.empty()
    prog_placeholder.empty()

    def _apply(row):
        if row["job_id"] in results:
            s, missing = results[row["job_id"]]
            row["ats_score"] = s
            row["missing_keywords"] = missing
            row["missing_count"] = len(missing)
        return row

    df = df.apply(_apply, axis=1)
    return df


# ── Rezi helpers ───────────────────────────────────────────────────────────────
@st.cache_data(ttl=60)
def _load_rezi_resumes() -> list[dict]:
    try:
        sys.path.insert(0, str(Path(__file__).parent))
        from ats.rezi_client import list_resumes
        return list_resumes()
    except Exception:
        return []


def _get_rezi_skills(resume_id: str) -> dict:
    from ats.rezi_client import get_resume
    data = get_resume(resume_id)
    return data.get("data", {}).get("skills", data.get("skills", {}))


def _push_to_rezi(resume_id: str, keywords: list[str]) -> tuple[int, list[str]]:
    """Add keywords to a Rezi resume's skills section. Returns (added_count, added_list)."""
    from ats.rezi_client import get_resume, update_skills, new_skill_key
    resume = get_resume(resume_id)
    current = resume.get("data", {}).get("skills", resume.get("skills", {}))
    existing = {v.get("skill", "").lower() for v in current.values() if isinstance(v, dict)}
    max_idx = max((v.get("index", 0) for v in current.values() if isinstance(v, dict)), default=0)
    new_entries: dict = {}
    added: list[str] = []
    for i, kw in enumerate(keywords):
        if kw.lower() not in existing:
            new_entries[new_skill_key()] = {"skill": kw, "index": max_idx + i + 1, "hide": False}
            added.append(kw)
    if new_entries:
        update_skills(resume_id, new_entries)
    return len(added), added


# ── Inline job fetcher (works on Streamlit Cloud — no Selenium) ────────────────
def _fetch_jobs_inline(resume_path=None) -> tuple[int, int]:
    """
    Run jobspy-based scrapers (LinkedIn IE, Indeed IE, Glassdoor) inline.
    Scores each job and saves to DB. Returns (total_found, new_saved).
    """
    sys.path.insert(0, str(Path(__file__).parent))
    from scrapers.google_jobs_scraper import GoogleJobsScraper
    from scrapers.indeed_ie_scraper import IndeedIEScraper
    from scrapers.glassdoor_scraper import GlassdoorScraper
    from config import config
    from db.database import db
    from ats import scorer as ats_scorer, visa_scorer

    scraper_list = [
        GoogleJobsScraper(),   # LinkedIn via jobspy
        IndeedIEScraper(),     # Indeed via jobspy
        GlassdoorScraper(),    # Glassdoor via jobspy
    ]

    bar = st.progress(0, text="Starting scrapers…")
    all_jobs, seen_ids = [], set()

    for i, scraper in enumerate(scraper_list):
        bar.progress(i / len(scraper_list),
                     text=f"Scraping {scraper.source_name} for DevOps / SRE / Cloud jobs…")
        try:
            jobs = scraper.fetch_jobs(
                config.JOB_TITLES, config.JOB_LOCATION, config.HOURS_LOOKBACK
            )
            for job in jobs:
                if job.job_id not in seen_ids:
                    seen_ids.add(job.job_id)
                    all_jobs.append(job)
        except Exception as e:
            st.warning(f"{scraper.source_name} failed: {e}")

    existing_ids = {a["job_id"] for a in db.get_today_applications()}
    new_jobs = [j for j in all_jobs if j.job_id not in existing_ids]

    res_path = resume_path or (config.RESUME_PATH if config.RESUME_PATH.exists() else None)

    bar.progress(0.75, text=f"Scoring {len(new_jobs)} new jobs with Claude AI…")
    for idx, job in enumerate(new_jobs):
        try:
            if res_path:
                s, missing = ats_scorer.score(res_path, job.title, job.description)
                job.ats_score = s
                job.missing_keywords = missing
        except Exception:
            job.ats_score = 0.0
            job.missing_keywords = []
        try:
            ve, sp, vn = visa_scorer.score(job.title, job.description, job.location)
            job.visa_eligible, job.sponsorship, job.visa_notes = ve, sp, vn
        except Exception:
            pass
        db.save(job)
        bar.progress(0.75 + 0.25 * (idx + 1) / max(len(new_jobs), 1))

    bar.empty()
    return len(all_jobs), len(new_jobs)


_rezi_enabled = bool(os.getenv("REZI_API_TOKEN"))

_REZI_AUTH_SERVER  = "https://api.rezi.ai"
_REZI_AUTH_URL     = f"{_REZI_AUTH_SERVER}/oauth/authorize"
_REZI_TOKEN_URL    = f"{_REZI_AUTH_SERVER}/oauth/token"
_REZI_REGISTER_URL = f"{_REZI_AUTH_SERVER}/oauth/register"
_REZI_REDIRECT     = "http://localhost:8501/"


def _pkce_pair() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()
    ).rstrip(b"=").decode()
    return verifier, challenge


def _rezi_register_client() -> str:
    """Dynamic client registration — returns client_id."""
    r = requests.post(
        _REZI_REGISTER_URL,
        json={
            "client_name": "AutoJobApp Dashboard",
            "redirect_uris": [_REZI_REDIRECT],
            "grant_types": ["authorization_code"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
            "scope": "resumes",
        },
        timeout=10,
    )
    r.raise_for_status()
    return r.json()["client_id"]


def _rezi_exchange_code(code: str, client_id: str, verifier: str) -> str:
    """Exchange auth code for access token — returns the token string."""
    r = requests.post(
        _REZI_TOKEN_URL,
        data={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": client_id,
            "code_verifier": verifier,
            "redirect_uri": _REZI_REDIRECT,
        },
        timeout=10,
    )
    r.raise_for_status()
    return r.json()["access_token"]


def _save_rezi_token(token: str):
    env_path = Path(".env")
    text = env_path.read_text() if env_path.exists() else ""
    if "REZI_API_TOKEN=" in text:
        text = _re.sub(r"^REZI_API_TOKEN=.*$", f"REZI_API_TOKEN={token}",
                       text, flags=_re.MULTILINE)
    else:
        text = text.rstrip("\n") + f"\nREZI_API_TOKEN={token}\n"
    env_path.write_text(text)
    os.environ["REZI_API_TOKEN"] = token

# ── Sidebar ────────────────────────────────────────────────────────────────────
with st.sidebar:
    st.markdown("## 💼 Auto Job Applier")
    st.markdown("---")

    # ── Resume upload ──────────────────────────────────────────────────────────
    st.markdown("### 📄 Resume")
    uploaded = st.file_uploader(
        "Upload your resume (PDF or DOCX)",
        type=["pdf", "docx"],
        help="Scores all jobs against your uploaded resume using Claude AI",
    )
    use_uploaded = False
    tmp_resume_path = None
    if uploaded:
        suffix = Path(uploaded.name).suffix
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
        tmp.write(uploaded.read())
        tmp.flush()
        tmp_resume_path = Path(tmp.name)
        st.success(f"✅ {uploaded.name}")
        use_uploaded = True

    st.markdown("---")

    # ── Fetch + Apply buttons ──────────────────────────────────────────────────
    st.markdown("### 🚀 Actions")
    st.caption("Searches: DevOps · Cloud · SRE · Platform · Infrastructure")

    fetch_clicked = st.button(
        "🔍 Fetch Fresh Jobs",
        use_container_width=True,
        help="Scrapes LinkedIn, Indeed & Glassdoor for DevOps/SRE/Cloud jobs in Ireland",
    )
    if fetch_clicked:
        try:
            total, new = _fetch_jobs_inline(tmp_resume_path)
            st.success(f"Done! Found {total} jobs ({new} new). Refreshing…")
            st.cache_data.clear()
            st.rerun()
        except Exception as e:
            st.error(f"Fetch failed: {e}")

    # Apply button — local only (needs Chrome/Selenium)
    _is_cloud = bool(os.getenv("STREAMLIT_SHARING_MODE") or os.getenv("STCLOUD"))
    if not _is_cloud:
        apply_clicked = st.button(
            "⚡ Apply to Eligible Jobs",
            use_container_width=True,
            type="primary",
            help="Auto-applies to LinkedIn Easy Apply jobs (requires local Chrome)",
        )
        if apply_clicked:
            if not use_uploaded and not Path("resume/resume.docx").exists():
                st.error("Upload your resume first.")
            else:
                import subprocess
                resume_args = ["--resume", str(tmp_resume_path)] if use_uploaded and tmp_resume_path else []
                log_box = st.empty()
                with st.spinner("Applying to eligible jobs…"):
                    result = subprocess.run(
                        [sys.executable, "main.py"] + resume_args,
                        capture_output=True, text=True, timeout=600,
                    )
                lines = [l for l in (result.stdout or result.stderr or "").splitlines()
                         if "INFO" in l or "WARNING" in l or "ERROR" in l]
                log_box.code("\n".join(lines[-40:]), language="text")
                st.success("Done!") if result.returncode == 0 else st.warning("Finished with errors.")
                st.cache_data.clear()
                st.rerun()
    else:
        st.info("Auto-Apply requires local Chrome. Run `python main.py` on your laptop.", icon="ℹ️")

    st.markdown("---")

    # ── Date picker & filters (only when data exists) ──────────────────────────
    all_data = load_db()
    _has_data = not all_data.empty

    if _has_data:
        available_dates = sorted(all_data["date"].dropna().unique(), reverse=True)
        date_options = ["All dates"] + [str(d) for d in available_dates]
        selected_date_str = st.selectbox("📅 Report Date", date_options)
        if selected_date_str == "All dates":
            df_day = all_data.copy()
        else:
            df_day = all_data[all_data["date"] == date.fromisoformat(selected_date_str)].copy()

        st.markdown("---")
        st.markdown("### 🔍 Filters")
        location_search = st.text_input("📍 Location contains", placeholder="e.g. Remote, Dublin")
        role_search = st.text_input("🧑‍💻 Role / Title contains", placeholder="e.g. DevOps, Cloud")
        sources = df_day["source"].unique().tolist()
        source_filter = st.multiselect("🌐 Source", sources, default=sources)
        statuses = df_day["status"].unique().tolist()
        status_filter = st.multiselect("📌 Status", statuses, default=statuses)
        min_ats = st.slider("Min ATS Score (%)", 0, 100, 0)
    else:
        df_day = pd.DataFrame()
        selected_date_str = "—"
        location_search = role_search = ""
        source_filter = status_filter = []
        min_ats = 0

    st.markdown("---")
    if st.button("🔄 Refresh", use_container_width=True):
        st.cache_data.clear()
        st.rerun()

    # ── Rescore button ─────────────────────────────────────────────────────────
    rescore_triggered = False
    if use_uploaded and _has_data:
        if st.button("🤖 Re-score All Jobs with This Resume", use_container_width=True, type="primary"):
            rescore_triggered = True

    # ── Rezi OAuth callback handler ────────────────────────────────────────────
    _qp = st.query_params
    if "code" in _qp and "_rezi_client_id" in st.session_state:
        with st.spinner("Completing Rezi authorisation…"):
            try:
                token = _rezi_exchange_code(
                    _qp["code"],
                    st.session_state["_rezi_client_id"],
                    st.session_state["_rezi_pkce_verifier"],
                )
                _save_rezi_token(token)
                st.session_state.pop("_rezi_client_id", None)
                st.session_state.pop("_rezi_pkce_verifier", None)
                st.query_params.clear()
                st.rerun()
            except Exception as e:
                st.error(f"Rezi auth failed: {e}")

    # ── Rezi resume selector ───────────────────────────────────────────────────
    st.markdown("---")
    st.markdown("### 🎯 Rezi Resume")

    rezi_now_enabled = bool(os.getenv("REZI_API_TOKEN"))
    if not rezi_now_enabled:
        st.caption("Connect your Rezi account to sync skills to your cloud resume.")
        if st.button("🔗 Connect Rezi Account", use_container_width=True, type="primary"):
            with st.spinner("Registering app with Rezi…"):
                try:
                    verifier, challenge = _pkce_pair()
                    client_id = _rezi_register_client()
                    st.session_state["_rezi_client_id"] = client_id
                    st.session_state["_rezi_pkce_verifier"] = verifier
                    params = urllib.parse.urlencode({
                        "response_type": "code",
                        "client_id": client_id,
                        "redirect_uri": _REZI_REDIRECT,
                        "code_challenge": challenge,
                        "code_challenge_method": "S256",
                        "scope": "resumes",
                    })
                    st.session_state["_rezi_auth_url"] = f"{_REZI_AUTH_URL}?{params}"
                except Exception as e:
                    st.error(f"Registration failed: {e}")

        if "_rezi_auth_url" in st.session_state:
            st.link_button(
                "Open Rezi authorisation page",
                st.session_state["_rezi_auth_url"],
                use_container_width=True,
            )
            st.caption("After approving, you'll be redirected back here automatically.")
    else:
        rezi_list = _load_rezi_resumes()
        if rezi_list:
            rezi_labels = [
                f"{r.get('name', 'Unnamed')} — {r.get('jobTitle', '')}" for r in rezi_list
            ]
            rezi_ids = [r.get("id") for r in rezi_list]
            rezi_sel_idx = st.selectbox(
                "Select resume to push keywords to",
                range(len(rezi_labels)),
                format_func=lambda i: rezi_labels[i],
                key="rezi_select",
            )
            st.session_state["_rezi_resume_id"] = rezi_ids[rezi_sel_idx]
            st.caption(f"ID: `{rezi_ids[rezi_sel_idx]}`")
        else:
            st.warning("No Rezi resumes found — check your token.")
            st.session_state.pop("_rezi_resume_id", None)
        if st.button("Disconnect Rezi", use_container_width=True):
            _save_rezi_token("")
            st.rerun()


# ── Re-score if resume uploaded and button clicked ─────────────────────────────
if rescore_triggered and tmp_resume_path and not df_day.empty:
    with st.spinner("Claude is scoring all jobs against your resume..."):
        df_day = rescore_jobs(df_day, tmp_resume_path)
    st.success("Re-scoring complete! Scores below reflect your uploaded resume.")

# ── Apply filters ──────────────────────────────────────────────────────────────
df = df_day.copy()
if not df.empty:
    if location_search:
        df = df[df["location"].str.contains(location_search, case=False, na=False)]
    if role_search:
        df = df[df["title"].str.contains(role_search, case=False, na=False)]
    if source_filter:
        df = df[df["source"].isin(source_filter)]
    if status_filter:
        df = df[df["status"].isin(status_filter)]
    df = df[df["ats_score"].fillna(0) >= min_ats]


# ── Header ─────────────────────────────────────────────────────────────────────
st.markdown(f"## 💼 Job Application Dashboard — {selected_date_str}")
if use_uploaded:
    st.info(f"📄 Scores shown for uploaded resume: **{uploaded.name}**")

if df_day.empty:
    st.info("No jobs fetched yet. Use **Fetch Fresh Jobs** in the sidebar to pull today's listings, or upload a resume and paste a job description below to scan it.")
else:
    active_filters = []
    if location_search: active_filters.append(f"📍 {location_search}")
    if role_search:     active_filters.append(f"🧑‍💻 {role_search}")
    filter_label = "  ·  ".join(active_filters) if active_filters else "All jobs"
    st.caption(f"Showing **{len(df)}** of {len(df_day)} jobs · {filter_label}")


# ── Summary metrics ────────────────────────────────────────────────────────────
total      = len(df_day)
applied    = len(df_day[df_day["status"] == "applied"])   if not df_day.empty else 0
manual     = len(df_day[df_day["status"] == "manual_required"]) if not df_day.empty else 0
failed     = len(df_day[df_day["status"] == "failed"])    if not df_day.empty else 0
avg_ats    = df_day["ats_score"].mean() if not df_day.empty else 0
high_match = len(df_day[df_day["ats_score"] >= 80])       if not df_day.empty else 0

c1,c2,c3,c4,c5,c6 = st.columns(6)
cards = [
    (c1, "Total Jobs",       total,      "Fetched today",     "#1e3a5f,#2563eb"),
    (c2, "Applied",          applied,    "Auto-submitted",    "#14532d,#16a34a"),
    (c3, "Manual Required",  manual,     "External apply",    "#78350f,#d97706"),
    (c4, "Failed",           failed,     "Apply errors",      "#7f1d1d,dc2626"),
    (c5, "Avg ATS Score",    f"{avg_ats:.0f}%", "Resume match","#1e1b4b,#7c3aed"),
    (c6, "High Match ≥80%",  high_match, "Auto-apply eligible","#064e3b,#059669"),
]
for col, label, value, sub, grad in cards:
    g1, g2 = grad.split(",")
    with col:
        st.markdown(
            f'<div class="metric-card" style="background:linear-gradient(135deg,#{g1},#{g2})">'
            f'<div class="metric-label">{label}</div>'
            f'<div class="metric-value">{value}</div>'
            f'<div class="metric-sub">{sub}</div></div>',
            unsafe_allow_html=True,
        )

st.markdown("---")

# ── Charts ─────────────────────────────────────────────────────────────────────
col_a, col_b, col_c = st.columns([1, 1.5, 1.2])
color_map = {"applied":"#16a34a","manual_required":"#d97706","failed":"#dc2626",
             "skipped":"#9ca3af","fetched":"#3b82f6"}

with col_a:
    st.markdown("#### Application Status")
    sc = df_day["status"].value_counts().reset_index()
    sc.columns = ["Status","Count"]
    fig = px.pie(sc, names="Status", values="Count", color="Status",
                 color_discrete_map=color_map, hole=0.45)
    fig.update_traces(textposition="inside", textinfo="percent+label")
    fig.update_layout(showlegend=False, margin=dict(t=5,b=5,l=5,r=5), height=260)
    st.plotly_chart(fig, use_container_width=True)

with col_b:
    st.markdown("#### ATS Score Distribution")
    scores = df["ats_score"].dropna()
    fig2 = go.Figure(go.Histogram(x=scores, nbinsx=20,
                                   marker_color="#3b82f6", marker_line_color="white",
                                   marker_line_width=0.5))
    fig2.add_vline(x=80, line_dash="dash", line_color="#dc2626",
                   annotation_text="80% threshold", annotation_position="top right")
    fig2.update_layout(xaxis_title="ATS Score (%)", yaxis_title="# Jobs",
                       showlegend=False, margin=dict(t=5,b=30,l=30,r=10), height=260)
    st.plotly_chart(fig2, use_container_width=True)

with col_c:
    st.markdown("#### Jobs by Source")
    sc2 = df_day.groupby("source").size().reset_index(name="count")
    fig3 = px.bar(sc2, x="count", y="source", orientation="h",
                  color="source", color_discrete_sequence=px.colors.qualitative.Bold,
                  text="count")
    fig3.update_traces(textposition="outside")
    fig3.update_layout(showlegend=False, xaxis_title="", yaxis_title="",
                       margin=dict(t=5,b=30,l=10,r=30), height=260)
    st.plotly_chart(fig3, use_container_width=True)

# ── Location breakdown ─────────────────────────────────────────────────────────
if not df.empty:
    with st.expander("📍 Location Breakdown", expanded=False):
        # Normalize locations: Remote / Country / City
        def norm_loc(loc):
            if not isinstance(loc, str): return "Unknown"
            l = loc.lower()
            if "remote" in l: return "Remote"
            return loc.split(",")[-1].strip() if "," in loc else loc
        loc_df = df.copy()
        loc_df["norm_loc"] = loc_df["location"].apply(norm_loc)
        lc = loc_df.groupby("norm_loc").size().reset_index(name="count").sort_values("count", ascending=False)
        fig_loc = px.bar(lc.head(15), x="norm_loc", y="count",
                         color="count", color_continuous_scale="Blues", text="count")
        fig_loc.update_layout(xaxis_title="Location", yaxis_title="# Jobs",
                               coloraxis_showscale=False,
                               margin=dict(t=5,b=50,l=30,r=10), height=280)
        st.plotly_chart(fig_loc, use_container_width=True)

st.markdown("---")

# ── Job Listings Tabs ──────────────────────────────────────────────────────────
st.markdown("### 📋 Job Listings")

# ── Live JD vs Resume Scan ─────────────────────────────────────────────────────
st.markdown("#### 🔬 Live Job Description Scanner")
jd_col1, jd_col2 = st.columns([1, 1])

with jd_col1:
    jd_input = st.text_area(
        "Paste a Job Description here to scan against your resume",
        height=180,
        placeholder="Paste any job description text here...",
    )
    jd_title = st.text_input("Job Title (optional)", placeholder="e.g. Senior Python Developer")

with jd_col2:
    if st.button("🤖 Scan JD vs Resume", type="primary", use_container_width=True):
        if not jd_input.strip():
            st.warning("Please paste a job description first.")
        else:
            resume_to_use = tmp_resume_path or Path("resume/resume.docx")
            if not resume_to_use.exists():
                st.error("No resume found. Upload one in the sidebar or place it in `resume/resume.docx`.")
            else:
                import sys; sys.path.insert(0, str(Path(__file__).parent))
                from ats.scorer import score as ats_score_fn
                with st.spinner("Analyzing with Claude AI..."):
                    try:
                        ats_val, missing = ats_score_fn(resume_to_use, jd_title or "Job", jd_input)
                        st.session_state["scan_score"]   = ats_val
                        st.session_state["scan_missing"] = missing
                        st.session_state["scan_resume"]  = resume_to_use
                        st.session_state["scan_jd"]      = jd_input
                        st.session_state["scan_title"]   = jd_title or "Job"
                        st.session_state.pop("scan_opt_result", None)
                    except Exception as e:
                        st.error(f"Scoring failed: {e}")

    # Show results if we have them
    if "scan_score" in st.session_state:
        ats_val = st.session_state["scan_score"]
        missing = st.session_state["scan_missing"]
        color   = ats_color(ats_val)

        col_s, col_m = st.columns(2)
        with col_s:
            st.markdown(
                f'<div style="text-align:center;padding:20px;border-radius:12px;'
                f'background:{color}20;border:2px solid {color}">'
                f'<div style="font-size:48px;font-weight:700;color:{color}">{ats_val:.0f}%</div>'
                f'<div style="color:{color};font-weight:600">ATS Score</div>'
                f'<div style="font-size:12px;color:#6b7280;margin-top:4px">'
                f'{"✅ Above threshold" if ats_val >= 80 else "⚠️ Below 80%"}'
                f'</div></div>',
                unsafe_allow_html=True,
            )
        with col_m:
            st.markdown("**Missing Keywords:**")
            if missing:
                for kw in missing[:15]:
                    st.markdown(f'<span class="kw-missing">{kw}</span>', unsafe_allow_html=True)
            else:
                st.success("No critical keywords missing!")

        # ── Optimize resume button ─────────────────────────────────────────
        if missing and ats_val < 100:
            st.markdown("---")
            opt_col, rezi_col = st.columns(2)

            with opt_col:
                if st.button("✨ Add Missing Keywords to Local Resume & Re-score",
                             use_container_width=True, type="secondary"):
                    resume_to_use = st.session_state["scan_resume"]
                    sys.path.insert(0, str(Path(__file__).parent))
                    from ats.resume_modifier import modify_resume
                    from ats.scorer import score as ats_score_fn
                    with st.spinner("Adding keywords to resume Skills section..."):
                        try:
                            prev_score = st.session_state["scan_score"]
                            optimized_path = modify_resume(
                                resume_to_use,
                                st.session_state["scan_missing"],
                                "jd_scan_optimized"
                            )
                            new_score, new_missing = ats_score_fn(
                                optimized_path,
                                st.session_state["scan_title"],
                                st.session_state["scan_jd"]
                            )
                            st.session_state["scan_score"]   = new_score
                            st.session_state["scan_missing"] = new_missing
                            st.session_state["scan_resume"]  = optimized_path
                            st.session_state["scan_opt_result"] = {
                                "prev": prev_score,
                                "new": new_score,
                                "path": str(optimized_path),
                            }
                        except Exception as e:
                            st.error(f"Optimization failed: {e}")

            with rezi_col:
                rezi_id = st.session_state.get("_rezi_resume_id")
                rezi_btn_label = "🚀 Push Missing Keywords to Rezi" if rezi_id else "🚀 Push to Rezi (select resume in sidebar)"
                if st.button(rezi_btn_label, use_container_width=True,
                             type="primary", disabled=not bool(rezi_id)):
                    with st.spinner("Pushing keywords to Rezi resume..."):
                        try:
                            n, added = _push_to_rezi(rezi_id, st.session_state["scan_missing"])
                            _load_rezi_resumes.clear()
                            if n:
                                st.session_state["rezi_push_result"] = {
                                    "count": n, "added": added, "resume_id": rezi_id
                                }
                            else:
                                st.info("All keywords already exist in your Rezi resume.")
                        except Exception as e:
                            st.error(f"Rezi push failed: {e}")

        # Show persistent optimization result banner
        if "scan_opt_result" in st.session_state:
            r = st.session_state["scan_opt_result"]
            delta = r["new"] - r["prev"]
            sign = "+" if delta >= 0 else ""
            st.success(
                f"Resume optimized! Score: **{r['prev']:.0f}% → {r['new']:.0f}%** "
                f"({sign}{delta:.0f}%)"
            )
            st.caption(f"Optimized resume saved to: `{r['path']}`")

        if "rezi_push_result" in st.session_state:
            pr = st.session_state["rezi_push_result"]
            st.success(
                f"Pushed **{pr['count']} keyword(s)** to Rezi: "
                + ", ".join(f"`{k}`" for k in pr["added"])
            )
            st.caption(f"Rezi resume ID: `{pr['resume_id']}`")

st.markdown("---")

# ── Job cards in tabs ──────────────────────────────────────────────────────────
tab_all, tab_high, tab_applied_t, tab_manual_t, tab_failed_t = st.tabs([
    f"All ({len(df)})",
    f"High Match ≥80% ({len(df[df['ats_score'] >= 80])})",
    f"Applied ({len(df[df['status']=='applied'])})",
    f"Manual Required ({len(df[df['status']=='manual_required'])})",
    f"Failed ({len(df[df['status']=='failed'])})",
])


def render_job_cards(data: pd.DataFrame, show_apply_link: bool = False):
    if data.empty:
        st.info("No jobs in this category.")
        return

    # Sort by ATS score descending
    data = data.sort_values("ats_score", ascending=False)

    # Search within tab
    q = st.text_input("Search within results", placeholder="company, title...",
                      key=f"search_{id(data)}")
    if q:
        mask = (data["title"].str.contains(q, case=False, na=False) |
                data["company"].str.contains(q, case=False, na=False))
        data = data[mask]

    st.caption(f"{len(data)} jobs shown")

    for _, row in data.iterrows():
        score = row["ats_score"]
        color = ats_color(score)
        score_str = f"{score:.0f}%" if pd.notna(score) else "—"
        missing = row["missing_keywords"] if isinstance(row["missing_keywords"], list) else []
        status = row["status"]
        status_colors = {"applied":"#16a34a","manual_required":"#d97706",
                         "failed":"#dc2626","skipped":"#9ca3af","fetched":"#3b82f6"}
        s_color = status_colors.get(status, "#6b7280")

        with st.container():
            st.markdown(
                f'<div class="job-card">'
                f'<div style="display:flex;justify-content:space-between;align-items:start">'
                f'<div>'
                f'<div class="job-title">{row["title"]}</div>'
                f'<div class="job-meta">🏢 {row["company"]} &nbsp;·&nbsp; '
                f'📍 {row["location"]} &nbsp;·&nbsp; 🌐 {row["source"]} &nbsp;·&nbsp; '
                f'🕐 {str(row["posted_at"])[:10] if pd.notna(row["posted_at"]) else "—"}'
                f'</div>'
                f'</div>'
                f'<div style="text-align:right;min-width:90px">'
                f'<div style="font-size:24px;font-weight:700;color:{color}">{score_str}</div>'
                f'<div style="font-size:11px;color:#6b7280">ATS Score</div>'
                f'<div style="font-size:11px;font-weight:600;color:{s_color}">{status.replace("_"," ").title()}</div>'
                f'</div></div>'
                f'{ats_bar(score)}'
                f'</div>',
                unsafe_allow_html=True,
            )

            inner_cols = st.columns([2, 1])
            with inner_cols[0]:
                if missing:
                    st.markdown("**Missing keywords:**")
                    kw_html = "".join(f'<span class="kw-missing">{k}</span>' for k in missing[:10])
                    st.markdown(kw_html, unsafe_allow_html=True)
                tags = []
                if row.get("is_remote"): tags.append("Remote")
                if row.get("apply_type"): tags.append(row["apply_type"].replace("_"," ").title())
                if tags:
                    st.markdown("".join(f'<span class="tag">{t}</span>' for t in tags),
                                unsafe_allow_html=True)

            with inner_cols[1]:
                if row.get("url"):
                    st.markdown(
                        f'<a href="{row["url"]}" target="_blank">'
                        f'<button style="background:#2563eb;color:white;border:none;border-radius:8px;'
                        f'padding:8px 16px;cursor:pointer;width:100%;font-size:13px">🔗 Apply / View</button></a>',
                        unsafe_allow_html=True,
                    )
                if row.get("resume_used") and str(row["resume_used"]) != "nan":
                    rname = Path(str(row["resume_used"])).name
                    st.caption(f"📄 {rname}")

            st.markdown("<hr style='margin:6px 0;border:none;border-top:1px solid #f1f5f9'>",
                        unsafe_allow_html=True)


with tab_all:
    render_job_cards(df)

with tab_high:
    render_job_cards(df[df["ats_score"] >= 80])

with tab_applied_t:
    render_job_cards(df[df["status"] == "applied"])

with tab_manual_t:
    st.info("These jobs require manual application. Click **Apply / View** to open the job posting.")
    render_job_cards(df[df["status"] == "manual_required"], show_apply_link=True)

with tab_failed_t:
    st.warning("These applications encountered errors. Re-run the pipeline or apply manually.")
    render_job_cards(df[df["status"] == "failed"])

st.markdown("---")

# ── Top Missing Keywords ────────────────────────────────────────────────────────
st.markdown("### 🎯 Resume Gap Analysis")
st.caption("Most common skills missing from your resume across all jobs")

all_missing = []
for kws in df["missing_keywords"]:
    if isinstance(kws, list): all_missing.extend(kws)

if all_missing:
    kw_counts = Counter(all_missing).most_common(25)
    kw_df = pd.DataFrame(kw_counts, columns=["Keyword", "Frequency"])
    fig_kw = px.bar(kw_df, x="Frequency", y="Keyword", orientation="h",
                    color="Frequency", color_continuous_scale="Reds",
                    text="Frequency")
    fig_kw.update_traces(textposition="outside")
    fig_kw.update_layout(
        yaxis={"categoryorder": "total ascending"},
        showlegend=False, coloraxis_showscale=False,
        margin=dict(t=5, b=30, l=180, r=40),
        height=max(300, len(kw_df) * 24),
    )
    st.plotly_chart(fig_kw, use_container_width=True)
    st.caption("💡 Add these skills to your resume to significantly increase your ATS scores.")
else:
    st.info("No missing keywords recorded yet.")

# ── Historical trend ────────────────────────────────────────────────────────────
if len(available_dates) > 1:
    st.markdown("---")
    st.markdown("### 📈 Daily Activity Trend")
    trend = all_data.groupby(["date","status"]).size().reset_index(name="count")
    fig_t = px.bar(trend, x="date", y="count", color="status",
                   color_discrete_map=color_map, barmode="stack")
    fig_t.update_layout(height=260, margin=dict(t=5,b=30,l=30,r=10),
                         legend=dict(orientation="h",yanchor="bottom",y=1,xanchor="right",x=1))
    st.plotly_chart(fig_t, use_container_width=True)

# ── Rezi Resume Manager ────────────────────────────────────────────────────────
if _rezi_enabled:
    st.markdown("---")
    st.markdown("### 🎯 Rezi Resume Manager")
    st.caption("View and manage skills in your Rezi cloud resume")

    rezi_list = _load_rezi_resumes()
    if not rezi_list:
        st.warning("No Rezi resumes found. Check your REZI_API_TOKEN.")
    else:
        tab_labels = [f"{r.get('name','Unnamed')} — {r.get('jobTitle','')}" for r in rezi_list]
        rezi_tabs = st.tabs(tab_labels)

        for tab, resume_meta in zip(rezi_tabs, rezi_list):
            with tab:
                rid = resume_meta.get("id")
                rcol1, rcol2 = st.columns([2, 1])

                with rcol1:
                    st.markdown(f"**Name:** {resume_meta.get('name','—')}")
                    st.markdown(f"**Job Title:** {resume_meta.get('jobTitle','—')}")
                    st.markdown(f"**Last Updated:** {str(resume_meta.get('updatedAt','—'))[:10]}")

                with rcol2:
                    if st.button("🔄 Load Skills", key=f"load_{rid}", use_container_width=True):
                        with st.spinner("Fetching skills from Rezi..."):
                            try:
                                skills_dict = _get_rezi_skills(rid)
                                skill_names = sorted(
                                    [v.get("skill", "") for v in skills_dict.values()
                                     if isinstance(v, dict) and not v.get("hide") and v.get("skill")],
                                    key=lambda s: s.lower()
                                )
                                st.session_state[f"rezi_skills_{rid}"] = skill_names
                            except Exception as e:
                                st.error(f"Failed to load skills: {e}")

                if f"rezi_skills_{rid}" in st.session_state:
                    skill_names = st.session_state[f"rezi_skills_{rid}"]
                    st.markdown(f"**Current Skills ({len(skill_names)}):**")
                    cols = st.columns(3)
                    for i, sk in enumerate(skill_names):
                        cols[i % 3].markdown(
                            f'<span class="tag">{sk}</span>', unsafe_allow_html=True
                        )

                    st.markdown("---")
                    st.markdown("**Add custom keywords to this resume:**")
                    custom_input = st.text_input(
                        "Keywords (comma-separated)",
                        placeholder="e.g. ArgoCD, Vault, OWASP",
                        key=f"custom_kw_{rid}",
                    )
                    if st.button("➕ Push to Rezi", key=f"push_custom_{rid}", type="primary"):
                        raw = [k.strip() for k in custom_input.split(",") if k.strip()]
                        if not raw:
                            st.warning("Enter at least one keyword.")
                        else:
                            with st.spinner(f"Pushing {len(raw)} keyword(s) to Rezi..."):
                                try:
                                    n, added = _push_to_rezi(rid, raw)
                                    _load_rezi_resumes.clear()
                                    st.session_state.pop(f"rezi_skills_{rid}", None)
                                    if n:
                                        st.success(f"Added **{n}** keyword(s): " + ", ".join(f"`{k}`" for k in added))
                                    else:
                                        st.info("All keywords already exist in this resume.")
                                except Exception as e:
                                    st.error(f"Rezi push failed: {e}")

# ── Footer ──────────────────────────────────────────────────────────────────────
st.markdown("---")
st.markdown(
    f'<div style="text-align:center;color:#9ca3af;font-size:12px">'
    f'Auto Job Applier · Last updated {datetime.now().strftime("%H:%M:%S")} · '
    f'Auto-refreshes every 15s</div>',
    unsafe_allow_html=True,
)
