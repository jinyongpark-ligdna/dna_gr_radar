from datetime import date
from html import escape, unescape
from pathlib import Path
import re

import pandas as pd
import streamlit as st

from components.layout import render_metric_card, render_page_header, render_section_title
from services.data_loader import load_committees, load_members, load_schedule, load_staff


STAFF_EVENTS_FILE = Path("data") / "staff_events.csv"
STAFF_CHANGES_FILE = Path("data") / "staff_changes.csv"

TARGET_COMMITTEES = [
    ("국방위", ["국방위원회", "국방위"]),
    ("정무위", ["정무위원회", "정무위"]),
    ("기재위", ["기획재정위원회", "재정경제기획위원회", "기재위"]),
    ("산자중기위", ["산업통상자원중소벤처기업위원회", "산업통상자원위원회", "지식경제위원회", "산자중기위"]),
    ("기환노위", ["기후에너지환경노동위원회", "환경노동위원회", "기환노위", "환노위"]),
    ("외통위", ["외교통일위원회", "외통위"]),
]


def _safe_text(value, fallback="-"):
    value = "" if value is None else str(value).strip()
    if not value or _has_html_fragment(value):
        return fallback
    return escape(value)


def _has_html_fragment(value):
    value = str(value or "")
    decoded_value = unescape(value)
    return bool(re.search(r"</?[a-zA-Z][^>]*>", value) or re.search(r"</?[a-zA-Z][^>]*>", decoded_value))


def _safe_int(value):
    try:
        if pd.isna(value):
            return 0
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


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


def _go(page):
    st.session_state["selected_main"] = "인물"
    st.session_state["selected_middle"] = "국회"
    st.session_state["selected_page"] = page
    st.session_state["people_menu_open"] = True
    _rerun()


def _committee_count(committees_df):
    if committees_df.empty or "COMMITTEE_NAME" not in committees_df.columns:
        return 0
    return _series(committees_df, "COMMITTEE_NAME").str.strip().replace("", pd.NA).dropna().nunique()


def _load_staff_changes():
    if STAFF_CHANGES_FILE.exists():
        try:
            df = pd.read_csv(STAFF_CHANGES_FILE, encoding="utf-8-sig").fillna("")
            if not df.empty:
                for col in ["name", "change_type", "change_date", "after_org", "related_committee"]:
                    if col not in df.columns:
                        df[col] = ""
                return df
        except (OSError, pd.errors.EmptyDataError):
            pass

    if STAFF_EVENTS_FILE.exists():
        try:
            df = pd.read_csv(STAFF_EVENTS_FILE, encoding="utf-8-sig").fillna("")
            if not df.empty:
                labels = {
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
                return pd.DataFrame(
                    {
                        "name": _series(df, "staff_name"),
                        "change_type": event_type.map(labels).fillna(event_type),
                        "change_date": _series(df, "event_date"),
                        "after_org": _series(df, "after_member_name"),
                        "related_committee": _series(df, "committee"),
                    }
                )
        except (OSError, pd.errors.EmptyDataError):
            pass

    return pd.DataFrame(columns=["name", "change_type", "change_date", "after_org", "related_committee"])


def _committee_mask(df, aliases):
    if df.empty:
        return pd.Series(False, index=df.index)
    source_cols = [col for col in ["CMIT_NM", "CMITS", "committee", "related_committee"] if col in df.columns]
    if not source_cols:
        return pd.Series(False, index=df.index)
    text = df[source_cols].fillna("").astype(str).agg(" ".join, axis=1)
    mask = pd.Series(False, index=df.index)
    for alias in aliases:
        mask = mask | text.str.contains(alias, regex=False, na=False)
    return mask


def _committee_rows(members_df, staff_df, changes_df):
    rows = []
    for short_name, aliases in TARGET_COMMITTEES:
        member_count = int(_committee_mask(members_df, aliases).sum())
        staff_count = int(_committee_mask(staff_df, aliases).sum())
        change_count = int(_committee_mask(changes_df, aliases).sum()) if not changes_df.empty else 0
        rows.append(
            {
                "name": short_name,
                "member_count": member_count,
                "staff_count": staff_count,
                "change_count": change_count,
            }
        )
    return rows


def _staff_change_top(changes_df, limit=5):
    if changes_df.empty or "after_org" not in changes_df.columns:
        return []
    source = changes_df.copy()
    source["office"] = _series(source, "after_org").str.strip()
    source = source[source["office"] != ""]
    if source.empty:
        return []
    counts = source["office"].value_counts().head(limit)
    rows = []
    for office, count in counts.items():
        recent = source[source["office"] == office].sort_values("change_date", ascending=False).head(1)
        detail = ""
        if not recent.empty:
            row = recent.iloc[0]
            detail = f"{_safe_text(row.get('change_type'), '변동')} · {_safe_text(row.get('change_date'), '날짜 없음')}"
        rows.append({"office": office, "count": int(count), "detail": detail})
    return rows


def _today_schedule_offices(schedule_df, limit=5):
    if schedule_df.empty:
        return []
    today = date.today()
    if "date_parsed" in schedule_df.columns:
        source = schedule_df[schedule_df["date_parsed"] == today].copy()
    elif "date" in schedule_df.columns:
        parsed = pd.to_datetime(schedule_df["date"], errors="coerce").dt.date
        source = schedule_df[parsed == today].copy()
    else:
        return []
    if source.empty:
        return []

    rows = []
    for _, row in source.head(limit).iterrows():
        hosts = str(row.get("host_member_names", "") or row.get("host", "") or "").strip()
        title = str(row.get("title", "") or "").strip()
        time = str(row.get("time", "") or "").strip()
        if hosts or title:
            rows.append(
                {
                    "office": hosts or "의원실 정보 없음",
                    "count": 1,
                    "detail": f"{time} · {title}".strip(" ·"),
                }
            )
    return rows


def _new_management_offices(members_df, staff_df, limit=5):
    if members_df.empty:
        return []
    mask = pd.Series(False, index=members_df.index)
    for _, aliases in TARGET_COMMITTEES:
        mask = mask | _committee_mask(members_df, aliases)
    target_members = members_df[mask].copy()
    if target_members.empty:
        return []
    if "REELE_GBN_NM" in target_members.columns:
        freshman = target_members[_series(target_members, "REELE_GBN_NM").str.contains("초선", regex=False, na=False)].copy()
        if not freshman.empty:
            target_members = freshman

    staff_counts = {}
    if not staff_df.empty and "member_name" in staff_df.columns:
        staff_counts = _series(staff_df, "member_name").str.strip().value_counts().to_dict()

    rows = []
    for _, row in target_members.head(limit).iterrows():
        name = str(row.get("HG_NM", "") or "").strip()
        committee = _committee_short(row.get("CMITS") or row.get("CMIT_NM"))
        if name:
            rows.append(
                {
                    "office": f"{name} 의원실",
                    "count": int(staff_counts.get(name, 0)),
                    "detail": f"{_safe_text(row.get('POLY_NM'))} · {_safe_text(committee, '상임위 없음')}",
                }
            )
    return rows


def _committee_short(value):
    text = str(value or "").strip()
    if not text:
        return ""
    for short_name, aliases in TARGET_COMMITTEES:
        if any(alias in text for alias in aliases):
            return short_name
    return text.replace("위원회", "위")


def _section_note(why, action):
    st.markdown(
        f"""
        <div class="gr-assembly-note">
            <div><strong>왜 봐야 하는지</strong><span>{_safe_text(why)}</span></div>
            <div><strong>추천 액션</strong><span>{_safe_text(action)}</span></div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_status_list(rows, empty_label="데이터 없음"):
    if not rows:
        st.markdown(f'<div class="gr-empty-state">{_safe_text(empty_label)}</div>', unsafe_allow_html=True)
        return
    html = []
    for row in rows:
        html.append(
            f"""
            <div>
                <strong>{_safe_text(row.get("office"))}<br>{_badge(str(row.get("count", 0)) + "건", "blue")}</strong>
                <span>{_safe_text(row.get("detail"))}</span>
            </div>
            """
        )
    st.markdown(f'<div class="gr-compact-list">{"".join(html)}</div>', unsafe_allow_html=True)


def _render_committee_grid(rows):
    if not rows:
        st.markdown('<div class="gr-empty-state">데이터 없음</div>', unsafe_allow_html=True)
        return

    for start in range(0, len(rows), 3):
        cols = st.columns(3, gap="small")
        for col, row in zip(cols, rows[start:start + 3]):
            name = _safe_text(row.get("name"), "상임위")
            member_count = _safe_int(row.get("member_count"))
            staff_count = _safe_int(row.get("staff_count"))
            change_count = _safe_int(row.get("change_count"))
            with col:
                st.metric(name, f"{member_count:,}명")
                st.caption(f"보좌진 {staff_count:,}명 · 변동 {change_count:,}건")


def _shortcut_card(title, caption, badge, tone, button_label, target_page, key_suffix):
    st.markdown(
        f"""
        <div class="gr-feature-panel gr-hub-panel gr-assembly-shortcut">
            {_badge(badge, tone)}
            <h3>{_safe_text(title)}</h3>
            <p>{_safe_text(caption)}</p>
            <div class="gr-radar-note">
                <span>왜 봐야 하는지</span>
                <p>{_safe_text("상세 검색 화면에서 의원실 단위 정보를 바로 확인할 수 있습니다.")}</p>
            </div>
            <div class="gr-radar-note">
                <span>추천 액션</span>
                <p>{_safe_text("필터를 적용해 우선 관리 대상 의원실부터 확인하세요.")}</p>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    if st.button(button_label, use_container_width=True, type="primary", key=f"assembly-main::{key_suffix}"):
        _go(target_page)


st.markdown(
    """
    <style>
    .gr-priority-copy {
      margin: -.4rem 0 1rem;
      padding: .85rem 1rem;
      color: var(--gr-muted);
      background: var(--gr-surface);
      border: 1px solid var(--gr-line);
      border-radius: var(--gr-radius);
      font-size: .9rem;
      line-height: 1.55;
    }
    .gr-assembly-note {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: .65rem;
      margin: -.2rem 0 .75rem;
    }
    .gr-assembly-note div {
      min-width: 0;
      padding: .72rem .82rem;
      background: var(--gr-surface);
      border: 1px solid var(--gr-line);
      border-radius: var(--gr-radius);
      box-shadow: 0 8px 20px rgba(21, 32, 51, 0.04);
    }
    .gr-assembly-note strong {
      display: block;
      margin-bottom: .24rem;
      color: var(--gr-ink);
      font-size: .78rem;
    }
    .gr-assembly-note span {
      display: block;
      color: var(--gr-muted);
      font-size: .82rem;
      line-height: 1.45;
    }
    .gr-assembly-shortcut {
      min-height: 280px;
      display: flex;
      flex-direction: column;
      gap: .62rem;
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
      color: var(--gr-muted);
      font-size: .82rem;
      line-height: 1.45;
    }
    @media (max-width: 720px) {
      .gr-assembly-note {
        grid-template-columns: 1fr;
      }
    }
    </style>
    """,
    unsafe_allow_html=True,
)


members_df = _safe_df(load_members)
staff_df = _safe_df(load_staff)
schedule_df = _safe_df(load_schedule)
try:
    committees_df, committee_list = load_committees()
except Exception:
    committees_df, committee_list = pd.DataFrame(), ["전체"]
changes_df = _load_staff_changes()

committee_rows = _committee_rows(members_df, staff_df, changes_df)
staff_top_rows = _staff_change_top(changes_df)
today_schedule_rows = _today_schedule_offices(schedule_df)
new_office_rows = _new_management_offices(members_df, staff_df)

render_page_header(
    "Assembly People",
    "의원실 관리 우선순위",
    "유관 상임위, 보좌진 변동, 오늘 일정 신호를 묶어 먼저 확인할 의원실을 정리합니다.",
)

st.markdown(
    """
    <div class="gr-priority-copy">
        국회 인물 메인은 단순 검색 입구가 아니라, 오늘 확인해야 할 의원실을 좁히는 작업 화면입니다.
        유관 상임위와 보좌진 변화, 일정 연결 여부를 함께 보고 접촉 우선순위를 잡습니다.
    </div>
    """,
    unsafe_allow_html=True,
)

party_count = _series(members_df, "POLY_NM").str.strip().replace("", pd.NA).dropna().nunique() if not members_df.empty else 0
district_count = _series(members_df, "ORIG_NM").str.strip().replace("", pd.NA).dropna().nunique() if not members_df.empty else 0
target_member_count = sum(row["member_count"] for row in committee_rows)

kpis = st.columns(4)
with kpis[0]:
    render_metric_card("유관 상임위 의원", f"{target_member_count:,}명", "6개 우선 상임위 기준", "blue")
with kpis[1]:
    render_metric_card("보좌진", f"{len(staff_df):,}명", "의원실 인력 DB", "green")
with kpis[2]:
    render_metric_card("상임위", f"{_committee_count(committees_df):,}개", "전체 상임위 필터 기준", "cyan")
with kpis[3]:
    render_metric_card("정당/지역구", f"{party_count:,}/{district_count:,}", "정당·지역구 탐색축", "amber")

render_section_title("1. 유관 상임위 현황", "국방위, 정무위, 기재위, 산자중기위, 기환노위, 외통위를 약어 기준으로 봅니다.")
_section_note(
    "상임위별 의원실 규모와 보좌진 분포는 관리 우선순위의 기본 축입니다.",
    "의원 수가 많거나 보좌진 변동이 있는 상임위부터 담당자 현황을 확인하세요.",
)
_render_committee_grid(committee_rows)

main_cols = st.columns(3, gap="large")
with main_cols[0]:
    render_section_title("2. 최근 보좌진 변동 의원실 TOP", "보좌진 스냅샷에서 변동이 잡힌 의원실을 우선 표시합니다.")
    _section_note(
        "보좌진 변동은 기존 접촉선이 끊기거나 새 접점이 생기는 신호입니다.",
        "상위 의원실의 변경 인물과 담당 업무를 보좌진 인사동향에서 확인하세요.",
    )
    _render_status_list(staff_top_rows)
with main_cols[1]:
    render_section_title("3. 오늘 일정과 연결된 의원실", "오늘 일정 CSV에 연결된 주최 의원실을 표시합니다.")
    _section_note(
        "오늘 일정은 당일 접촉 명분과 현장 대응 필요성을 알려줍니다.",
        "일정 제목과 주최 의원실을 확인하고 회의·행사 전후 접촉을 준비하세요.",
    )
    _render_status_list(today_schedule_rows)
with main_cols[2]:
    render_section_title("4. 신규 관리 필요 의원실", "유관 상임위 내 초선 의원실을 우선 관리 후보로 표시합니다.")
    _section_note(
        "초선·신규 접점은 관계 형성 비용이 낮고 초기 정보 정리가 중요합니다.",
        "의원 프로필과 보좌진 구성을 확인해 관리 카드에 반영하세요.",
    )
    _render_status_list(new_office_rows)

shortcut_cols = st.columns(2, gap="large")
with shortcut_cols[0]:
    render_section_title("5. 의원 검색 바로가기", "")
    _shortcut_card(
        "의원 검색",
        "의원명, 정당, 지역구, 상임위원회 기준으로 의원실을 좁혀봅니다.",
        "프로필",
        "blue",
        "의원 검색으로 이동",
        "의원",
        "members",
    )
with shortcut_cols[1]:
    render_section_title("6. 보좌진 인사동향 바로가기", "")
    _shortcut_card(
        "보좌진 인사동향",
        "현재 보좌진 목록과 스냅샷 기반 인사변동을 함께 확인합니다.",
        "인사동향",
        "green",
        "보좌진 인사동향으로 이동",
        "보좌진",
        "staff",
    )
