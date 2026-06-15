import json
import re
from datetime import date, timedelta
from html import escape

import pandas as pd
import streamlit as st

from components.layout import render_metric_card, render_page_header, render_section_title
from services.data_loader import load_personnel_data


def _safe_text(value, fallback="-"):
    value = "" if value is None else str(value).strip()
    return escape(value) if value else fallback


def _badge(label, tone="gray"):
    return f'<span class="gr-badge gr-badge-{tone}">{_safe_text(label)}</span>'


def _safe_df(loader):
    try:
        return loader()
    except Exception:
        return pd.DataFrame()


def _rerun():
    if hasattr(st, "rerun"):
        st.rerun()
    else:
        st.experimental_rerun()


def _go(page):
    st.session_state["selected_main"] = "인물"
    st.session_state["selected_middle"] = "정부"
    st.session_state["selected_page"] = page
    st.session_state["people_menu_open"] = True
    _rerun()


def _count_contains(df, keywords):
    if df.empty:
        return 0
    source_cols = [
        col
        for col in ["title", "organization", "law_name", "content", "person_name", "department", "position", "grade", "appointment_detail"]
        if col in df.columns
    ]
    if not source_cols:
        return 0
    text = df[source_cols].astype(str).agg(" ".join, axis=1)
    return int(text.map(lambda value: any(keyword in value for keyword in keywords)).sum())


def _nunique(df, column):
    if df.empty or column not in df.columns:
        return 0
    return df[column].astype(str).str.strip().replace("", pd.NA).dropna().nunique()


def _latest_date(df):
    if df.empty or "published_date" not in df.columns:
        return "-"
    parsed = pd.to_datetime(df["published_date"], errors="coerce")
    if parsed.notna().any():
        return parsed.max().strftime("%Y-%m-%d")
    values = [str(value).strip() for value in df["published_date"].tolist() if str(value).strip()]
    return max(values) if values else "-"


def _render_entry_card(title, caption, badge, tone):
    st.markdown(
        f"""
        <div class="gr-feature-panel gr-hub-panel">
            {_badge(badge, tone)}
            <h3>{_safe_text(title)}</h3>
            <p>{_safe_text(caption)}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    if st.button(f"{title} 보기", use_container_width=True, key=f"government::{title}"):
        _go("정부 인사")


def _display_change_type(row):
    value = str(row.get("change_type") or row.get("personnel_type") or "").strip()
    if "승진" in value:
        return "승진"
    if any(keyword in value for keyword in ["전보", "전입", "전출", "보직", "기관전보"]):
        return "전보"
    if any(keyword in value for keyword in ["퇴직", "면직"]):
        return "퇴직"
    if any(keyword in value for keyword in ["신규", "채용", "임용", "임명", "임함"]):
        return "신규채용"
    return value or "확인필요"


def _format_assignment(department, position, grade):
    role = " ".join([str(value).strip() for value in [department, position] if str(value or "").strip()])
    grade_text = str(grade or "").strip()
    if role and grade_text:
        return f"{role} / {grade_text}"
    return role or grade_text or "-"


def _after_assignment(row, change_type):
    if change_type == "퇴직":
        return "퇴직"
    return _format_assignment(
        row.get("new_department") or row.get("department") or row.get("organization"),
        row.get("new_position") or row.get("position"),
        row.get("new_grade") or row.get("grade"),
    )


def _change_tags(value):
    text = str(value or "").strip()
    if not text:
        return []
    try:
        parsed = json.loads(text)
        if isinstance(parsed, list):
            return [str(tag).strip() for tag in parsed if str(tag).strip()]
    except json.JSONDecodeError:
        pass
    return [tag.strip() for tag in re.split(r"[,/·|]+", text) if tag.strip()]


def _render_recent_changes(df):
    render_section_title("최근 인사동향", "신규채용, 승진, 전보, 퇴직 등 정부 인물 변동사항을 요약합니다.")
    if df.empty:
        st.info("정부 인사 데이터가 아직 없습니다. 정부 인사 상세 화면에서 데이터 새로고침 후 표시됩니다.")
        return

    recent_df = df.sort_values("published_date", ascending=False).head(8) if "published_date" in df.columns else df.head(8)
    for _, row in recent_df.iterrows():
        personnel_type = _display_change_type(row)
        person_name = row.get("person_name") or row.get("title")
        previous_department = row.get("previous_department")
        previous_position = row.get("previous_position")
        previous_grade = row.get("previous_grade")
        tags = _change_tags(row.get("change_tags"))
        appointment_date = row.get("effective_date") or row.get("published_date")
        source_url = str(row.get("original_url") or row.get("detail_url") or "").strip()

        with st.container(border=True):
            top_left, top_right = st.columns([0.72, 0.28])
            with top_left:
                st.markdown(f"**{person_name or '이름 없음'}**")
                st.caption(f"전: {_format_assignment(previous_department, previous_position, previous_grade)}")
                st.caption(f"후: {_after_assignment(row, personnel_type)}")
            with top_right:
                st.metric("변동유형", personnel_type or "확인필요")
            meta = " · ".join([value for value in [" · ".join(tags), str(appointment_date or "").strip()] if value])
            if meta:
                st.caption(meta)
            if source_url:
                st.link_button("원문", source_url, use_container_width=False)


personnel_df = _safe_df(load_personnel_data)

render_page_header(
    "Government People",
    "정부 인물",
    "부처, 고위공무원, 직위, 소관 분야 중심으로 정부 인사 변화를 추적합니다.",
)

minister_count = _count_contains(personnel_df, ["장관", "차관", "처장", "청장", "위원장", "본부장"])
director_count = _count_contains(personnel_df, ["실장", "국장", "고위공무원", "과장"])
recent_month_count = 0
if not personnel_df.empty and "published_date" in personnel_df.columns:
    parsed = pd.to_datetime(personnel_df["published_date"], errors="coerce").dt.date
    recent_month_count = int((parsed >= (date.today() - timedelta(days=30))).sum())

kpis = st.columns(4)
with kpis[0]:
    org_column = "department" if "department" in personnel_df.columns and _nunique(personnel_df, "department") else "organization"
    render_metric_card("부처/기관", f"{_nunique(personnel_df, org_column):,}개", "소속 기준", "blue")
with kpis[1]:
    render_metric_card("장차관급 신호", f"{minister_count:,}건", "직위 키워드 기준", "green")
with kpis[2]:
    render_metric_card("고위공무원 신호", f"{director_count:,}건", "실국장·과장 포함", "cyan")
with kpis[3]:
    render_metric_card("최근 30일", f"{recent_month_count:,}건", f"최근 발행 {_latest_date(personnel_df)}", "amber")

entry_cols = st.columns(4, gap="large")
with entry_cols[0]:
    _render_entry_card("부처", "발행기관과 소관 조직 기준으로 정부 인사 발령을 좁혀봅니다.", "기관", "blue")
with entry_cols[1]:
    _render_entry_card("고위공무원", "장차관, 실국장급, 고위공무원 키워드를 중심으로 관계 변화를 봅니다.", "직급", "green")
with entry_cols[2]:
    _render_entry_card("직위", "승진, 전보, 신규채용, 퇴직 등 인사 유형별로 탐색합니다.", "인사 유형", "cyan")
with entry_cols[3]:
    _render_entry_card("소관 분야", "근거법령과 발행기관을 함께 보며 업무 분야별 접점을 확장합니다.", "확장 구조", "amber")

_render_recent_changes(personnel_df)
