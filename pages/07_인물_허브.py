from html import escape
from pathlib import Path

import pandas as pd
import streamlit as st

from components.layout import render_metric_card, render_page_header, render_section_title
from services.data_loader import load_members, load_personnel_data, load_staff


STAFF_EVENTS_FILE = Path("data") / "staff_events.csv"
STAFF_CHANGES_FILE = Path("data") / "staff_changes.csv"


def _safe_text(value, fallback="-"):
    value = "" if value is None else str(value).strip()
    return escape(value) if value else fallback


def _badge(label, tone="gray"):
    return f'<span class="gr-badge gr-badge-{tone}">{_safe_text(label)}</span>'


def _safe_df(loader):
    try:
        df = loader()
    except Exception:
        return pd.DataFrame()
    return df if isinstance(df, pd.DataFrame) else pd.DataFrame()


def _series(df, column):
    if isinstance(df, pd.DataFrame) and column in df.columns:
        return df[column].fillna("").astype(str)
    return pd.Series([""] * len(df), index=df.index if isinstance(df, pd.DataFrame) else None)


def _rerun():
    if hasattr(st, "rerun"):
        st.rerun()
    else:
        st.experimental_rerun()


def _go(main, middle, page):
    st.session_state["selected_main"] = main
    st.session_state["selected_middle"] = middle
    st.session_state["selected_page"] = page
    st.session_state["people_menu_open"] = True
    _rerun()


def _load_recent_staff_changes():
    if STAFF_CHANGES_FILE.exists():
        try:
            df = pd.read_csv(STAFF_CHANGES_FILE, encoding="utf-8-sig").fillna("")
            if not df.empty:
                for col in ["name", "change_type", "change_date", "after_org", "related_committee"]:
                    if col not in df.columns:
                        df[col] = ""
                return df.rename(
                    columns={
                        "change_type": "type",
                        "change_date": "date",
                        "after_org": "target",
                    }
                )
        except (OSError, pd.errors.EmptyDataError):
            pass

    if STAFF_EVENTS_FILE.exists():
        try:
            df = pd.read_csv(STAFF_EVENTS_FILE, encoding="utf-8-sig").fillna("")
            if not df.empty:
                event_labels = {
                    "NEW": "신규 채용",
                    "EXIT": "퇴직",
                    "MOVE": "의원실 이동",
                    "MOVE_HIGH": "의원실 이동",
                    "MOVE_MEDIUM": "의원실 이동",
                    "MOVE_POSSIBLE": "의원실 이동 가능성",
                    "ROLE_CHANGE": "직책 변경",
                    "PROMOTION": "승진",
                }
                event_type = _series(df, "event_type")
                after_member = _series(df, "after_member_name")
                before_member = _series(df, "before_member_name")
                return pd.DataFrame(
                    {
                        "name": _series(df, "staff_name"),
                        "type": event_type.map(event_labels).fillna(event_type),
                        "date": _series(df, "event_date"),
                        "target": after_member.where(after_member.str.strip() != "", before_member),
                        "related_committee": _series(df, "committee"),
                    }
                )
        except (OSError, pd.errors.EmptyDataError):
            pass

    return pd.DataFrame(columns=["name", "type", "date", "target", "related_committee"])


def _latest_date(df, column):
    if df.empty or column not in df.columns:
        return "데이터 없음"
    parsed = pd.to_datetime(df[column], errors="coerce")
    if parsed.notna().any():
        return parsed.max().strftime("%Y-%m-%d")
    values = [value.strip() for value in _series(df, column).tolist() if value.strip()]
    return max(values) if values else "데이터 없음"


def _value_counts(df, column, limit=3):
    if df.empty or column not in df.columns:
        return []
    counts = _series(df, column).str.strip().replace("", pd.NA).dropna().value_counts().head(limit)
    return [f"{_safe_text(label)} {int(count):,}건" for label, count in counts.items()]


def _recent_staff_items(staff_changes, limit=3):
    if staff_changes.empty:
        return []
    sort_col = "date" if "date" in staff_changes.columns else None
    recent = staff_changes.sort_values(sort_col, ascending=False).head(limit) if sort_col else staff_changes.head(limit)
    items = []
    for _, row in recent.iterrows():
        name = _safe_text(row.get("name"), "이름 없음")
        change_type = _safe_text(row.get("type"), "변동")
        target = _safe_text(row.get("target"), "의원실 정보 없음")
        items.append(f"{name} · {change_type} · {target}")
    return items


def _recent_government_items(government_df, limit=3):
    if government_df.empty:
        return []
    recent = government_df.sort_values("published_date", ascending=False).head(limit) if "published_date" in government_df.columns else government_df.head(limit)
    items = []
    for _, row in recent.iterrows():
        name = _safe_text(row.get("person_name") or row.get("title"), "이름 없음")
        department = _safe_text(row.get("department") or row.get("organization"), "기관 정보 없음")
        change_type = _safe_text(row.get("change_type") or row.get("personnel_type"), "인사")
        items.append(f"{name} · {department} · {change_type}")
    return items


def _contact_items(staff_changes, government_df):
    items = []
    if not staff_changes.empty:
        priority_types = {"신규 채용", "의원실 이동", "의원실 이동 가능성", "승진", "직책 변경"}
        source = staff_changes.copy()
        if "type" in source.columns:
            source = source[source["type"].astype(str).isin(priority_types)]
        for _, row in source.head(2).iterrows():
            name = str(row.get("name", "")).strip()
            if name:
                items.append(f"{_safe_text(name)} · {_safe_text(row.get('target'), '의원실')} 확인")
    if not government_df.empty:
        for _, row in government_df.head(2).iterrows():
            name = str(row.get("person_name", "") or row.get("title", "")).strip()
            department = str(row.get("department", "") or row.get("organization", "")).strip()
            if name or department:
                items.append(f"{_safe_text(name or department)} · 최근 인사 발령 확인")
    return items[:3]


def _status_label(is_ready, ready_label="감지됨", empty_label="데이터 없음"):
    return ready_label if is_ready else empty_label


def _card(title, status, tone, metric, metric_label, why, action, items=None):
    items = items or []
    if items:
        body = "".join(f"<li>{item}</li>" for item in items[:4])
    else:
        body = "<li>데이터 없음</li>"
    st.markdown(
        f"""
        <div class="gr-feature-panel gr-hub-panel gr-radar-card">
            <div class="gr-radar-card-top">
                {_badge(status, tone)}
                <strong>{_safe_text(metric)}</strong>
            </div>
            <h3>{_safe_text(title)}</h3>
            <p class="gr-radar-metric">{_safe_text(metric_label)}</p>
            <ul>{body}</ul>
            <div class="gr-radar-note">
                <span>왜 봐야 하는지</span>
                <p>{_safe_text(why)}</p>
            </div>
            <div class="gr-radar-note">
                <span>추천 액션</span>
                <p>{_safe_text(action)}</p>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _shortcut_card(title, status, tone, metric, metric_label, why, action, button_label, target):
    _card(title, status, tone, metric, metric_label, why, action, [metric_label])
    if st.button(button_label, use_container_width=True, type="primary", key=f"hub-shortcut::{target}"):
        if target == "assembly":
            _go("인물", "국회", "국회")
        else:
            _go("인물", "정부", "정부")


st.markdown(
    """
    <style>
    .gr-radar-card {
      min-height: 310px;
      display: flex;
      flex-direction: column;
      gap: .65rem;
    }
    .gr-radar-card-top {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: .75rem;
    }
    .gr-radar-card-top strong {
      color: var(--gr-ink);
      font-size: 1.15rem;
      line-height: 1;
      white-space: nowrap;
    }
    .gr-radar-card h3 {
      margin-top: .1rem;
    }
    .gr-radar-card ul {
      min-height: 4.4rem;
      margin: 0;
      padding-left: 1.05rem;
      color: var(--gr-muted);
      font-size: .84rem;
      line-height: 1.5;
    }
    .gr-radar-metric {
      margin: -.35rem 0 0 !important;
      color: var(--gr-subtle) !important;
      font-weight: 700;
    }
    .gr-radar-note {
      padding: .62rem .7rem;
      background: var(--gr-surface-soft);
      border: 1px solid #edf1f7;
      border-radius: 6px;
    }
    .gr-radar-note span {
      display: block;
      margin-bottom: .18rem;
      color: var(--gr-ink);
      font-size: .75rem;
      font-weight: 760;
    }
    .gr-radar-note p {
      margin: 0;
      font-size: .82rem;
      line-height: 1.45;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


members_df = _safe_df(load_members)
staff_df = _safe_df(load_staff)
government_df = _safe_df(load_personnel_data)
staff_changes = _load_recent_staff_changes()

staff_change_count = len(staff_changes)
government_change_count = len(government_df)
committee_items = _value_counts(staff_changes, "related_committee")
department_items = _value_counts(government_df, "organization")
contact_items = _contact_items(staff_changes, government_df)

render_page_header(
    "People Hub",
    "국회·정부 인물 변화 통합 레이더",
    "국회 보좌진, 정부 인사, 유관 상임위와 부처 변화를 한 화면에서 먼저 감지합니다.",
)

metric_cols = st.columns(4)
with metric_cols[0]:
    render_metric_card("국회의원", f"{len(members_df):,}명", "현역 의원 프로필", "blue")
with metric_cols[1]:
    render_metric_card("보좌진", f"{len(staff_df):,}명", "의원실 인력", "green")
with metric_cols[2]:
    render_metric_card("정부 인사", f"{government_change_count:,}건", "관보 기반 인사 발령", "cyan")
with metric_cols[3]:
    render_metric_card("최근 변동", f"{staff_change_count + government_change_count:,}건", "국회·정부 통합 신호", "amber")

render_section_title("통합 레이더", "실제 수집 데이터가 있는 신호만 요약하고, 미연동 영역은 상태를 분명히 표시합니다.")

top_cols = st.columns(3, gap="large")
with top_cols[0]:
    _card(
        "국회 보좌진 변동 요약",
        _status_label(staff_change_count > 0),
        "blue" if staff_change_count else "gray",
        f"{staff_change_count:,}건",
        f"최근 기준 {_latest_date(staff_changes, 'date')}",
        "보좌진 변동은 의원실 접촉선 변경과 신규 관계 형성 시점을 알려줍니다.",
        "변동 인물의 의원실, 상임위, 기존 접촉 이력을 확인하세요.",
        _recent_staff_items(staff_changes),
    )
with top_cols[1]:
    _card(
        "정부 인사 변동 요약",
        _status_label(government_change_count > 0),
        "green" if government_change_count else "gray",
        f"{government_change_count:,}건",
        f"최근 발행 {_latest_date(government_df, 'published_date')}",
        "부처 인사 발령은 담당자, 의사결정 라인, 협의 창구가 바뀌는 신호입니다.",
        "발행기관과 인사 유형을 확인하고 담당 부처 접촉 계획을 갱신하세요.",
        _recent_government_items(government_df),
    )
with top_cols[2]:
    related_items = committee_items + department_items
    _card(
        "유관 상임위/유관 부처 인물 변화",
        "감지됨" if related_items else "데이터 없음",
        "cyan" if related_items else "gray",
        f"{len(related_items):,}개",
        "상임위·부처별 변화 축",
        "사안별로 봐야 할 국회 상임위와 정부 부처의 변화가 한곳에 모입니다.",
        "변화가 많은 상임위·부처부터 담당자 목록과 일정 영향을 점검하세요.",
        related_items,
    )

bottom_cols = st.columns(3, gap="large")
with bottom_cols[0]:
    _card(
        "접촉 필요 인물",
        "감지됨" if contact_items else "데이터 없음",
        "amber" if contact_items else "gray",
        f"{len(contact_items):,}명",
        "변동 기반 우선 확인 대상",
        "최근 이동·임용·승진 신호가 있는 인물은 관계 재정비가 필요한 접점입니다.",
        "담당자가 기존 접촉 기록을 확인한 뒤 첫 연락 또는 업데이트 메시지를 준비하세요.",
        contact_items,
    )
with bottom_cols[1]:
    _shortcut_card(
        "국회 인물 메인 바로가기",
        "연동 완료" if not members_df.empty or not staff_df.empty else "데이터 없음",
        "blue" if not members_df.empty or not staff_df.empty else "gray",
        f"{len(members_df) + len(staff_df):,}명",
        "의원·보좌진·상임위 탐색",
        "국회 접점은 의원, 보좌진, 상임위가 함께 움직여야 맥락이 보입니다.",
        "국회 인물 메인에서 의원 검색 또는 보좌진 변동 상세로 이동하세요.",
        "국회 인물 메인으로 이동",
        "assembly",
    )
with bottom_cols[2]:
    _shortcut_card(
        "정부 인물 메인 바로가기",
        "연동 완료" if not government_df.empty else "연동 예정",
        "green" if not government_df.empty else "gray",
        f"{government_change_count:,}건",
        "부처·직위·인사 유형 탐색",
        "정부 인물 변화는 부처 협의 창구와 정책 실행 라인의 변화를 보여줍니다.",
        "정부 인물 메인에서 부처, 직위, 인사 유형별 상세를 확인하세요.",
        "정부 인물 메인으로 이동",
        "government",
    )
