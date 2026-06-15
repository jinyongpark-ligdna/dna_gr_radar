from __future__ import annotations

import json
from datetime import date, timedelta
from html import escape

import pandas as pd
import streamlit as st

from components.layout import render_metric_card, render_page_header, render_section_title
from data_updater import update_personnel_data
from services.data_loader import load_personnel_data


MINISTER_KEYWORDS = ["장관", "차관", "처장", "청장", "본부장", "위원장", "실장"]
DIRECTOR_KEYWORDS = ["실장", "국장", "관", "고위공무원", "과장"]
PERSONNEL_TYPES = ["전체", "신규채용", "승진", "전보", "퇴직", "전직", "전출", "전입", "정년퇴직", "명예퇴직", "추서", "임용", "기타"]


def _safe_text(value, fallback="-"):
    value = "" if value is None else str(value).strip()
    return escape(value) if value else fallback


def _badge(label, tone="gray"):
    return f'<span class="gr-badge gr-badge-{tone}">{_safe_text(label)}</span>'


def _source_actions(row):
    links = []
    if str(row.get("detail_url", "")).strip():
        links.append(f'<a class="gr-schedule-action" href="{_safe_text(row.get("detail_url"))}" target="_blank" rel="noopener noreferrer">상세</a>')
    if str(row.get("original_url", "")).strip():
        links.append(f'<a class="gr-schedule-action" href="{_safe_text(row.get("original_url"))}" target="_blank" rel="noopener noreferrer">원문</a>')
    return " ".join(links)


def _tone_for_type(label):
    return {
        "신규채용": "green",
        "승진": "blue",
        "전직": "cyan",
        "전보": "cyan",
        "전출": "amber",
        "전입": "green",
        "정년퇴직": "gray",
        "명예퇴직": "gray",
        "추서": "amber",
        "임용": "green",
        "퇴직": "gray",
    }.get(str(label), "gray")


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


def _text_blob(df):
    source_cols = [
        col
        for col in [
            "title",
            "organization",
            "law_name",
            "content",
            "person_name",
            "department",
            "position",
            "grade",
            "previous_department",
            "previous_position",
            "previous_grade",
            "new_department",
            "new_position",
            "new_grade",
            "change_tags",
            "raw_appointment_text",
            "appointment_detail",
        ]
        if col in df.columns
    ]
    if not source_cols:
        return pd.Series([""] * len(df), index=df.index, dtype=str)
    return df[source_cols].astype(str).agg(" ".join, axis=1)


def _filter_rank_scope(df, scope):
    if df.empty:
        return df
    selected_page = st.session_state.get("selected_page", "")
    keywords = []
    if "장차관" in selected_page or scope == "장차관":
        keywords = MINISTER_KEYWORDS
    elif "실국장" in selected_page or scope == "실국장급":
        keywords = DIRECTOR_KEYWORDS
    if not keywords:
        return df
    text = _text_blob(df)
    return df[text.map(lambda value: any(keyword in value for keyword in keywords))].copy()


def _apply_filters(df, query, org, law, type_filter, rank_scope):
    result = _filter_rank_scope(df, rank_scope)
    if result.empty:
        return result

    text = _text_blob(result)
    if query:
        result = result[text.str.contains(query, case=False, regex=False, na=False)].copy()
        text = _text_blob(result) if not result.empty else pd.Series(dtype=str)
    if org:
        result = result[result["organization"].astype(str).str.contains(org, case=False, regex=False, na=False)].copy()
    if law:
        result = result[result["law_name"].astype(str).str.contains(law, case=False, regex=False, na=False)].copy()
    if type_filter != "전체":
        display_type = result.apply(_display_change_type, axis=1)
        result = result[display_type.eq(type_filter)].copy()
    return result


def _latest_text(df):
    if df.empty:
        return "-"
    parsed = pd.to_datetime(df["published_date"], errors="coerce")
    if parsed.notna().any():
        return parsed.max().strftime("%Y-%m-%d")
    return str(df["published_date"].astype(str).max() or "-")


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


def _render_personnel_cards(df):
    if df.empty:
        st.info("조건에 맞는 정부 인사 데이터가 아직 없습니다. 기간을 넓히거나 데이터 새로고침을 실행해 주세요.")
        return

    for _, row in df.head(40).iterrows():
        personnel_type = _display_change_type(row)
        person_name = str(row.get("person_name", "")).strip()
        previous_department = row.get("previous_department")
        previous_position = row.get("previous_position")
        previous_grade = row.get("previous_grade")
        new_grade = row.get("new_grade") or row.get("grade")
        tags = _change_tags(row.get("change_tags"))
        appointment_date = row.get("effective_date") or row.get("published_date")
        appointment_detail = str(row.get("appointment_detail") or row.get("content") or "").strip()
        content = str(row.get("content", "")).strip()
        if len(content) > 260:
            content = content[:260].rstrip() + "..."

        if person_name:
            with st.container(border=True):
                top_left, top_right = st.columns([0.72, 0.28])
                with top_left:
                    st.markdown(f"### {person_name}")
                    st.caption(f"전: {_format_assignment(previous_department, previous_position, previous_grade)}")
                    st.caption(f"후: {_after_assignment(row, personnel_type)}")
                with top_right:
                    st.metric("변동유형", personnel_type or "확인필요")
                if tags:
                    st.caption("태그: " + " · ".join(tags))
                meta_cols = st.columns(2)
                meta_cols[0].metric("발령일", appointment_date or "-")
                meta_cols[1].metric("신 직급", new_grade or "-")
                if appointment_detail:
                    st.write(appointment_detail)
                if str(row.get("detail_url", "")).strip() or str(row.get("original_url", "")).strip():
                    action_cols = st.columns(2)
                    if str(row.get("detail_url", "")).strip():
                        action_cols[0].link_button("상세", str(row.get("detail_url")).strip(), use_container_width=True)
                    if str(row.get("original_url", "")).strip():
                        action_cols[1].link_button("원문", str(row.get("original_url")).strip(), use_container_width=True)
        else:
            with st.container(border=True):
                st.markdown(f"### {row.get('title') or '제목 없음'}")
                st.caption(f"{row.get('organization') or '-'} · {row.get('published_date') or '-'}")
                st.write(content or "상세 내용은 원문에서 확인해 주세요.")
                meta_cols = st.columns(3)
                meta_cols[0].metric("발행기관", row.get("organization") or "-")
                meta_cols[1].metric("근거법령", row.get("law_name") or "-")
                meta_cols[2].metric("파싱상태", row.get("parse_status") or "fallback")
                if str(row.get("detail_url", "")).strip() or str(row.get("original_url", "")).strip():
                    action_cols = st.columns(2)
                    if str(row.get("detail_url", "")).strip():
                        action_cols[0].link_button("상세", str(row.get("detail_url")).strip(), use_container_width=True)
                    if str(row.get("original_url", "")).strip():
                        action_cols[1].link_button("원문", str(row.get("original_url")).strip(), use_container_width=True)


def render_government_personnel_page():
    selected_page = st.session_state.get("selected_page", "정부 인사")
    default_scope = "장차관" if "장차관" in selected_page else "실국장급" if "실국장" in selected_page else "전체"

    render_page_header(
        "Government Personnel",
        "정부 인사 레이더",
        "국가공무원 5급 이상 인사 발령을 발행일·기관·법령·유형 기준으로 추적합니다.",
    )

    today = date.today()
    filters, results = st.columns([0.28, 0.72])
    with filters:
        st.markdown('<div class="gr-filter-panel"><h3>검색 조건</h3><p>관보 인사 발령을 기간과 키워드로 좁혀봅니다.</p></div>', unsafe_allow_html=True)
        start_date = st.date_input("발행 시작일", value=today - timedelta(days=30))
        end_date = st.date_input("발행 종료일", value=today)
        rank_scope = st.selectbox("직급 범위", ["전체", "장차관", "실국장급"], index=["전체", "장차관", "실국장급"].index(default_scope))
        type_filter = st.selectbox("인사 유형", PERSONNEL_TYPES)
        query = st.text_input("제목/내용 검색", value="")
        org = st.text_input("발행기관", value="")
        law = st.text_input("근거법령", value="")
        if st.button("정부 인사 새로고침", use_container_width=True):
            with st.spinner("정부 인사 API를 확인하고 있습니다."):
                status = update_personnel_data(
                    force=True,
                    req_from=start_date.strftime("%Y%m%d"),
                    req_to=end_date.strftime("%Y%m%d"),
                    search=query,
                    pblcn_search=org,
                    law_nm_search=law,
                )
            st.cache_data.clear()
            if status.get("status") == "success":
                st.success("정부 인사 데이터가 업데이트되었습니다.")
            else:
                st.warning(status.get("message", "업데이트에 실패해 기존 데이터를 사용합니다."))
            st.rerun()

    df = load_personnel_data()
    filtered_df = _apply_filters(df, query, org, law, type_filter, rank_scope)
    if not filtered_df.empty:
        filtered_df = filtered_df.sort_values(["published_date", "updated_at"], ascending=False)

    with results:
        cols = st.columns(4)
        with cols[0]:
            render_metric_card("전체 인사", f"{len(df):,}건", "저장된 정부 인사", "blue")
        with cols[1]:
            render_metric_card("검색 결과", f"{len(filtered_df):,}건", "현재 조건 기준", "green")
        with cols[2]:
            change_types = filtered_df.apply(_display_change_type, axis=1) if not filtered_df.empty else pd.Series(dtype=str)
            render_metric_card("승진/임용", f"{change_types.isin(['승진', '신규채용']).sum() if not filtered_df.empty else 0:,}건", "관계 형성 신호", "cyan")
        with cols[3]:
            render_metric_card("최근 발행", _latest_text(filtered_df), "결과 내 최신일", "amber")

        render_section_title("정부 인사 목록", "신규채용·승진·전보·퇴직 등 관계 변화 신호를 먼저 확인합니다.")
        _render_personnel_cards(filtered_df)


render_government_personnel_page()
