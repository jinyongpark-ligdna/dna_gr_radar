from html import escape, unescape
import re

import pandas as pd
import streamlit as st

from components.cards import render_staff_cards
from components.layout import render_metric_card, render_page_header
from data_updater import get_last_update_status
from services.data_loader import load_staff
from staff_monitor import (
    ensure_staff_monitor_files,
    load_latest_staff_snapshot,
    load_previous_staff_snapshot,
    load_staff_events,
)


EVENT_LABELS = {
    "NEW": "신규",
    "EXIT": "퇴직/해고 추정",
    "MOVE": "이동 추정",
    "MOVE_HIGH": "이동 추정",
    "MOVE_MEDIUM": "이동 추정",
    "MOVE_POSSIBLE": "이동 가능성",
    "ROLE_CHANGE": "직급변경",
    "PROMOTION": "승진 추정",
}

EVENT_TONES = {
    "NEW": "green",
    "EXIT": "red",
    "MOVE": "blue",
    "MOVE_HIGH": "blue",
    "MOVE_MEDIUM": "blue",
    "MOVE_POSSIBLE": "amber",
    "ROLE_CHANGE": "amber",
    "PROMOTION": "cyan",
}

ALLOWED_BADGE_TONES = {"gray", "green", "red", "blue", "amber", "cyan"}

ACTION_TONES = {
    "관계 신규 등록 필요": "green",
    "연락처 확인 필요": "blue",
    "의원실 담당자 변경 가능성": "amber",
    "축하/인사 메시지 검토": "cyan",
    "관계 상태 확인 필요": "red",
    "동명이인 확인 필요": "red",
    "담당 이력 확인": "gray",
}


def _text(value, fallback="-"):
    value = str(value or "").strip()
    return escape(value) if value else fallback


def _default_event_note(event_type):
    event_type = str(event_type or "")
    if event_type == "NEW":
        return "직전 스냅샷에 없는 신규 보좌진으로 감지되었습니다."
    if event_type == "EXIT":
        return "직전 스냅샷 대비 현재 명단에서 제외된 인물입니다."
    if event_type.startswith("MOVE"):
        return "소속 또는 직급 변동 가능성이 감지되었습니다."
    return "추가 확인이 필요한 인사 변동입니다."


def _has_html_fragment(value):
    decoded_value = unescape(value)
    return bool(re.search(r"</?[a-zA-Z][^>]*>", value) or re.search(r"</?[a-zA-Z][^>]*>", decoded_value))


def _clean_event_note(note, event_type):
    value = str(note or "").strip()
    if not value or _has_html_fragment(value):
        return _text(_default_event_note(event_type), "")
    return _text(value, "")


def _clean_event_text(value, fallback="-"):
    value = str(value or "").strip()
    if not value or _has_html_fragment(value):
        return _text(fallback, "")
    return _text(value, fallback)


def _badge(label, tone="gray"):
    safe_tone = tone if tone in ALLOWED_BADGE_TONES else "gray"
    return f'<span class="gr-badge gr-badge-{safe_tone}">{_text(label)}</span>'


def _event_group(event_type):
    if event_type == "NEW":
        return "신규"
    if event_type == "EXIT":
        return "퇴직"
    if str(event_type).startswith("MOVE"):
        return "이동"
    if event_type in {"ROLE_CHANGE", "PROMOTION"}:
        return "승진·직급변경"
    return "기타"


def _event_badge(event_type):
    return _badge(EVENT_LABELS.get(event_type, event_type), EVENT_TONES.get(event_type, "gray"))


def _confidence_badge(confidence):
    tone = {"HIGH": "green", "MEDIUM": "amber", "LOW": "red"}.get(str(confidence), "gray")
    return _badge(f"신뢰도 {confidence or '-'}", tone)


def _action_badges(row):
    event_type = str(row.get("event_type", ""))
    confidence = str(row.get("event_confidence", ""))
    note = str(row.get("note", ""))
    actions = []
    if event_type == "NEW":
        actions.extend(["관계 신규 등록 필요", "연락처 확인 필요"])
    elif event_type.startswith("MOVE"):
        actions.extend(["의원실 담당자 변경 가능성", "연락처 확인 필요"])
    elif event_type in {"PROMOTION", "ROLE_CHANGE"}:
        actions.append("축하/인사 메시지 검토")
    elif event_type == "EXIT":
        actions.append("관계 상태 확인 필요")
    if "동명이인" in note or confidence in {"LOW", "MEDIUM"}:
        actions.append("동명이인 확인 필요")
    if not actions:
        actions.append("담당 이력 확인")
    return actions


def _prepare_events(staff_df):
    ensure_staff_monitor_files(staff_df)
    previous_snapshot = load_previous_staff_snapshot()
    latest_snapshot = load_latest_staff_snapshot()
    events = load_staff_events()
    return events, previous_snapshot, latest_snapshot


def _parse_event_dates(series):
    values = series.astype(str).str.strip()
    compact_ts = pd.to_datetime(values, format="%Y%m%d_%H%M%S", errors="coerce")
    compact_day = pd.to_datetime(values, format="%Y%m%d", errors="coerce")
    dashed_day = pd.to_datetime(values, format="%Y-%m-%d", errors="coerce")
    return compact_ts.fillna(compact_day).fillna(dashed_day)


def _filter_by_period(df, period):
    if df.empty or period == "전체":
        return df
    event_dates = _parse_event_dates(df["event_date"])
    latest_date = event_dates.max()
    if pd.isna(latest_date):
        return df
    days = 0 if period == "오늘" else 6 if period == "최근 7일" else 29
    start_date = latest_date - pd.Timedelta(days=days)
    return df[event_dates >= start_date].copy()


def _render_event_cards(events_df):
    if events_df.empty:
        st.info("선택한 조건에 해당하는 인사변동 이벤트가 없습니다.")
        return

    cols = st.columns(2)
    for idx, row in events_df.reset_index(drop=True).iterrows():
        event_type = str(row.get("event_type", ""))
        note = str(row.get("note", ""))
        duplicate_badge = _badge("동명이인 가능성 있음", "red") if "동명이인" in note else ""
        before_member = row.get("before_member_name", "")
        after_member = row.get("after_member_name", "")
        before_role = row.get("before_role", "")
        after_role = row.get("after_role", "")
        member_flow = f"{before_member or '-'} → {after_member or '-'}"
        role_flow = f"{before_role or '-'} → {after_role or '-'}"
        action_badges = " ".join(
            _badge(label, ACTION_TONES.get(label, "gray")) for label in _action_badges(row)
        )
        card_html = f"""
        <article class="gr-event-card">
            <div class="gr-event-topline">
                <div class="gr-badge-row">
                    {_event_badge(event_type)}
                    {_confidence_badge(row.get("event_confidence", ""))}
                    {duplicate_badge}
                </div>
                <strong>{_clean_event_text(row.get("event_date", ""), "날짜 확인 필요")}</strong>
            </div>
            <h3>{_clean_event_text(row.get("staff_name", ""), "보좌진명 확인 필요")}</h3>
            <div class="gr-meta-grid">
                <div><span>소속</span><strong>{_clean_event_text(member_flow, "소속 확인 필요")}</strong></div>
                <div><span>직급</span><strong>{_clean_event_text(role_flow, "직급 확인 필요")}</strong></div>
                <div><span>정당</span><strong>{_clean_event_text(row.get("party", ""), "-")}</strong></div>
                <div><span>지역구</span><strong>{_clean_event_text(row.get("district", ""), "-")}</strong></div>
            </div>
            <div class="gr-badge-row" style="margin-top:.75rem;">{action_badges}</div>
            <p>{_clean_event_note(note, event_type)}</p>
        </article>
        """

        with cols[idx % 2]:
            st.markdown(card_html, unsafe_allow_html=True)


def _render_member_summary(events_df):
    recent = _filter_by_period(events_df, "최근 30일")
    if recent.empty:
        st.info("최근 30일 기준 의원실별 인사변동 집계가 아직 없습니다.")
        return

    target_member = recent["after_member_name"].where(
        recent["after_member_name"].astype(str).str.strip() != "",
        recent["before_member_name"],
    )
    summary = recent.assign(member_name=target_member, event_group=recent["event_type"].map(_event_group))
    summary = summary[summary["member_name"].astype(str).str.strip() != ""]
    if summary.empty:
        st.info("의원실별로 집계할 수 있는 이벤트가 아직 없습니다.")
        return

    pivot = pd.pivot_table(
        summary,
        index="member_name",
        columns="event_group",
        values="staff_name",
        aggfunc="count",
        fill_value=0,
    ).reset_index()
    for col in ["신규", "퇴직", "이동", "승진·직급변경"]:
        if col not in pivot.columns:
            pivot[col] = 0
    pivot["전체"] = pivot[["신규", "퇴직", "이동", "승진·직급변경"]].sum(axis=1)
    pivot = pivot.sort_values("전체", ascending=False).head(10)
    pivot = pivot.rename(columns={"member_name": "의원실", "전체": "최근 변동"})
    st.dataframe(
        pivot[["의원실", "최근 변동", "신규", "퇴직", "이동", "승진·직급변경"]],
        use_container_width=True,
        hide_index=True,
    )


staff_df = load_staff()
events_df, previous_snapshot, latest_snapshot = _prepare_events(staff_df)
staff_update_status = get_last_update_status("staff") or {}

render_page_header(
    "Staff Movement Monitor",
    "보좌진 인사동향",
    "신규 채용, 퇴직/해고, 의원실 이동, 직급 변경을 스냅샷 비교로 추정해 보여줍니다.",
)

st.info("이 화면의 인사변동은 날짜별 보좌진 스냅샷을 비교해 만든 추정 결과입니다. 동명이인 가능성이 있는 이동은 신뢰도와 별도 배지로 표시합니다.")

latest_snapshot_time = "-"
if not latest_snapshot.empty:
    latest_snapshot_time = str(latest_snapshot["snapshot_date"].max())
last_update_time = str(staff_update_status.get("last_updated", "-") or "-")
new_event_count = int(staff_update_status.get("new_event_count", 0) or 0)
total_event_count = len(events_df)

today_events = events_df.copy()
if not today_events.empty and latest_snapshot_time != "-":
    today_events = today_events[today_events["event_date"].astype(str).eq(latest_snapshot_time)]

kpi_cols = st.columns(5)
with kpi_cols[0]:
    render_metric_card("이번 신규 이벤트", f"{new_event_count:,}건", "마지막 업데이트 기준", "blue")
with kpi_cols[1]:
    render_metric_card("누적 감지 이벤트", f"{total_event_count:,}건", "staff_events.csv 기준", "green")
with kpi_cols[2]:
    render_metric_card("마지막 스냅샷", latest_snapshot_time, "staff_snapshots", "cyan")
with kpi_cols[3]:
    render_metric_card("마지막 업데이트", last_update_time, "update_log.json", "amber")
with kpi_cols[4]:
    render_metric_card("데이터 소스", "events/snapshots", "staff_events.csv / staff_snapshots", "blue")

if events_df.empty:
    st.info("현재 스냅샷 대비 감지된 보좌진 변동은 없습니다.")
elif new_event_count == 0:
    st.info("이번 업데이트에서 새로 감지된 변동은 없습니다. 아래에는 최근 감지된 보좌진 변동 이력이 표시됩니다.")

if previous_snapshot.empty:
    st.warning("현재 스냅샷이 1개뿐이라 아직 직전 데이터와 비교할 수 없습니다. 다음 수집분이 저장되면 인사변동 이벤트가 자동 생성됩니다.")

st.markdown(
    """
    <div class="gr-section-title">
        <h2>인사변동 이벤트</h2>
        <p>필터를 조합해 최근 변동과 동명이인 가능성을 함께 확인합니다.</p>
    </div>
    """,
    unsafe_allow_html=True,
)

filter_cols = st.columns([0.17, 0.2, 0.18, 0.18, 0.27])
with filter_cols[0]:
    period = st.selectbox("기간", ["오늘", "최근 7일", "최근 30일", "전체"], index=1)
with filter_cols[1]:
    selected_event = st.selectbox("이벤트 유형", ["전체", "신규", "퇴직", "이동", "승진·직급변경"])
with filter_cols[2]:
    party_options = ["전체"] + sorted([x for x in events_df["party"].astype(str).unique() if x.strip()]) if not events_df.empty else ["전체"]
    selected_party = st.selectbox("정당", party_options)
with filter_cols[3]:
    member_values = pd.Series(dtype=str)
    if not events_df.empty:
        member_values = pd.concat([events_df["before_member_name"], events_df["after_member_name"]]).astype(str)
    member_options = ["전체"] + sorted([x for x in member_values.unique() if x.strip()])
    selected_member = st.selectbox("의원명", member_options)
with filter_cols[4]:
    keyword = st.text_input("검색어", placeholder="보좌진명 또는 의원명")

committee_filter = "전체"
if not events_df.empty and "committee" in events_df.columns and events_df["committee"].astype(str).str.strip().any():
    committee_options = ["전체"] + sorted([x for x in events_df["committee"].astype(str).unique() if x.strip()])
    committee_filter = st.selectbox("상임위원회", committee_options)

filtered_events = _filter_by_period(events_df, period)
if selected_event != "전체" and not filtered_events.empty:
    filtered_events = filtered_events[filtered_events["event_type"].map(_event_group).eq(selected_event)]
if selected_party != "전체" and not filtered_events.empty:
    filtered_events = filtered_events[filtered_events["party"].astype(str).eq(selected_party)]
if selected_member != "전체" and not filtered_events.empty:
    filtered_events = filtered_events[
        filtered_events["before_member_name"].astype(str).eq(selected_member)
        | filtered_events["after_member_name"].astype(str).eq(selected_member)
    ]
if committee_filter != "전체" and not filtered_events.empty:
    filtered_events = filtered_events[filtered_events["committee"].astype(str).eq(committee_filter)]
if keyword.strip() and not filtered_events.empty:
    key = keyword.strip()
    filtered_events = filtered_events[
        filtered_events["staff_name"].astype(str).str.contains(key, case=False, na=False)
        | filtered_events["before_member_name"].astype(str).str.contains(key, case=False, na=False)
        | filtered_events["after_member_name"].astype(str).str.contains(key, case=False, na=False)
    ]

filtered_events = filtered_events.sort_values("event_date", ascending=False) if not filtered_events.empty else filtered_events

st.markdown(
    f"""
    <div class="gr-results-toolbar">
        <div><strong>탐지 이벤트</strong><br><span>확정 인사가 아닌 스냅샷 비교 기반 추정 이벤트입니다.</span></div>
        <span>{len(filtered_events):,} results</span>
    </div>
    """,
    unsafe_allow_html=True,
)
_render_event_cards(filtered_events.head(40))

st.markdown(
    """
    <div class="gr-section-title">
        <h2>의원실별 최근 인사변동</h2>
        <p>최근 30일 기준 변동 건수가 많은 의원실 상위 10개입니다. 해석은 “최근 변동 많음” 수준으로만 참고하세요.</p>
    </div>
    """,
    unsafe_allow_html=True,
)
_render_member_summary(events_df)

st.markdown(
    """
    <div class="gr-section-title">
        <h2>현재 보좌진 목록</h2>
        <p>기존 보좌진 검색 기능은 하단에서 그대로 사용할 수 있습니다.</p>
    </div>
    """,
    unsafe_allow_html=True,
)

list_col, result_col = st.columns([0.24, 0.76], gap="large")
with list_col:
    st.markdown(
        """
        <aside class="gr-filter-panel">
            <h3>목록 필터</h3>
            <p>이름, 의원실, 직급, 정당, 지역구, 상임위 기준으로 현재 보좌진을 찾습니다.</p>
        </aside>
        """,
        unsafe_allow_html=True,
    )
    staff_keyword = st.text_input("목록 검색", placeholder="보좌진 이름, 의원명, 직급, 상임위원회, 정당 검색")
    position_list = ["전체"] + sorted([x for x in staff_df["position"].astype(str).unique() if x.strip()])
    selected_position = st.selectbox("직급", position_list)

result_df = staff_df.copy()
if selected_position != "전체":
    result_df = result_df[result_df["position"].astype(str) == selected_position]
if staff_keyword.strip():
    key = staff_keyword.strip()
    result_df = result_df[
        result_df["staff_name"].astype(str).str.contains(key, case=False, na=False)
        | result_df["member_name"].astype(str).str.contains(key, case=False, na=False)
        | result_df["position"].astype(str).str.contains(key, case=False, na=False)
        | result_df["committee"].astype(str).str.contains(key, case=False, na=False)
        | result_df["party"].astype(str).str.contains(key, case=False, na=False)
        | result_df["district"].astype(str).str.contains(key, case=False, na=False)
    ]

with result_col:
    st.markdown(
        f"""
        <div class="gr-results-toolbar">
            <div><strong>현재 보좌진 인물 카드</strong><br><span>의원실, 직급, 정당, 상임위 정보를 기존 카드 형태로 정리했습니다.</span></div>
            <span>{len(result_df):,} results</span>
        </div>
        """,
        unsafe_allow_html=True,
    )
    render_staff_cards(result_df)
