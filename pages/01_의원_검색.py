from html import escape
from pathlib import Path

import pandas as pd
import streamlit as st

from components.cards import (
    get_primary_standing_committee,
    get_sort_key_for_all_members,
    get_sort_key_for_committee_view,
    parse_committees,
)
from components.layout import render_metric_card, render_page_header, render_section_title
from services.committee_service import (
    committee_view_rank,
    get_committee_role,
    get_committee_role_detail,
)
from services.data_loader import (
    load_bills_data,
    load_committees,
    load_members,
    load_news_keywords_data,
    load_schedule,
    load_staff,
)


STAFF_EVENTS_FILE = Path("data") / "staff_events.csv"
STAFF_CHANGES_FILE = Path("data") / "staff_changes.csv"
TARGET_COMMITTEES = {
    "국방위": ["국방위원회", "국방위"],
    "정무위": ["정무위원회", "정무위"],
    "기재위": ["기획재정위원회", "재정경제기획위원회", "기재위"],
    "산자중기위": ["산업통상자원중소벤처기업위원회", "산업통상자원위원회", "지식경제위원회", "산자중기위"],
    "기환노위": ["기후에너지환경노동위원회", "환경노동위원회", "기환노위", "환노위"],
    "외통위": ["외교통일위원회", "외통위"],
}
COMMITTEE_SHORT_NAMES = {
    "국방위원회": "국방위",
    "정무위원회": "정무위",
    "기획재정위원회": "기재위",
    "재정경제기획위원회": "기재위",
    "산업통상자원중소벤처기업위원회": "산자중기위",
    "산업통상자원위원회": "산자중기위",
    "지식경제위원회": "산자중기위",
    "기후에너지환경노동위원회": "기환노위",
    "환경노동위원회": "기환노위",
    "외교통일위원회": "외통위",
}


def _text(value, fallback="-"):
    value = "" if value is None else str(value).strip()
    return escape(value) if value else fallback


def _badge(label, tone="gray"):
    return f'<span class="gr-badge gr-badge-{tone}">{_text(label)}</span>'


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
    st.session_state["people_menu_open"] = main == "인물"
    _rerun()


def _committee_short(value):
    value = str(value or "").strip()
    if not value:
        return ""
    for full_name, short_name in COMMITTEE_SHORT_NAMES.items():
        if full_name in value:
            return short_name
    if value in TARGET_COMMITTEES:
        return value
    return value.replace("위원회", "위")


def _committee_label(value):
    value = str(value or "").strip()
    if value == "전체":
        return "전체"
    return _committee_short(value)


def _resolve_committee(short_name, committee_options):
    aliases = TARGET_COMMITTEES.get(short_name, [short_name])
    for option in committee_options:
        option_text = str(option or "")
        if any(alias in option_text for alias in aliases):
            return option
    return aliases[0]


def _committee_text(row):
    return " ".join(str(row.get(col, "") or "") for col in ["CMIT_NM", "CMITS"])


def _target_committee_badge(row):
    text = _committee_text(row)
    for short_name, aliases in TARGET_COMMITTEES.items():
        if any(alias in text for alias in aliases):
            return _badge(f"유관도 {short_name}", "green")
    return ""


def _member_role(row, selected_committee, committees_df):
    name = row.get("HG_NM_CLEAN", "") or row.get("HG_NM", "")
    party = row.get("POLY_NM", "")
    committee = selected_committee if selected_committee != "전체" else get_primary_standing_committee(row)
    if not committee:
        return "위원"
    return get_committee_role_detail(name, party, committee, committees_df)


def _photo_html(row, css_class="gr-photo gr-directory-photo"):
    photo_url = str(row.get("NAAS_PIC", "") or "").strip()
    name = str(row.get("HG_NM", "") or "?").strip()
    if photo_url:
        return f'<img class="{css_class}" src="{escape(photo_url)}" alt="{escape(name)}">'
    return f'<div class="gr-avatar">{escape(name[:1] or "?")}</div>'


def _load_staff_changes():
    if STAFF_CHANGES_FILE.exists():
        try:
            df = pd.read_csv(STAFF_CHANGES_FILE, encoding="utf-8-sig").fillna("")
            if not df.empty:
                for col in ["name", "change_type", "change_date", "after_org", "before_org", "related_committee"]:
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
                        "before_org": _series(df, "before_member_name"),
                        "related_committee": _series(df, "committee"),
                    }
                )
        except (OSError, pd.errors.EmptyDataError):
            pass
    return pd.DataFrame(columns=["name", "change_type", "change_date", "after_org", "before_org", "related_committee"])


def _member_staff(staff_df, row):
    if staff_df.empty or "member_name" not in staff_df.columns:
        return pd.DataFrame()
    name = str(row.get("HG_NM", "") or "").strip()
    code = str(row.get("MONA_CD", "") or "").strip()
    mask = _series(staff_df, "member_name").str.strip().eq(name)
    if code and "MONA_CD" in staff_df.columns:
        mask = mask | _series(staff_df, "MONA_CD").str.strip().eq(code)
    return staff_df[mask].copy()


def _member_schedule(schedule_df, row):
    if schedule_df.empty:
        return pd.DataFrame()
    name = str(row.get("HG_NM", "") or "").strip()
    code = str(row.get("MONA_CD", "") or "").strip()
    primary_committee = get_primary_standing_committee(row)
    mask = pd.Series(False, index=schedule_df.index)
    for col in ["host_member_names", "host", "title", "agenda"]:
        if name and col in schedule_df.columns:
            mask = mask | _series(schedule_df, col).str.contains(name, regex=False, na=False)
    if code and "host_member_ids" in schedule_df.columns:
        mask = mask | _series(schedule_df, "host_member_ids").str.contains(code, regex=False, na=False)
    if primary_committee and "committee" in schedule_df.columns:
        mask = mask | _series(schedule_df, "committee").str.contains(primary_committee, regex=False, na=False)
    result = schedule_df[mask].copy()
    if "date_parsed" in result.columns:
        return result.sort_values(["date_parsed", "time"], na_position="last")
    if "date" in result.columns:
        result["_date_sort"] = pd.to_datetime(result["date"], errors="coerce")
        return result.sort_values(["_date_sort", "time"], na_position="last")
    return result


def _member_bills(bills_df, row):
    if bills_df.empty:
        return pd.DataFrame()
    name = str(row.get("HG_NM", "") or "").strip()
    primary_committee = get_primary_standing_committee(row)
    mask = pd.Series(False, index=bills_df.index)
    for col in ["proposer", "bill_name", "committee"]:
        if col in bills_df.columns:
            if name:
                mask = mask | _series(bills_df, col).str.contains(name, regex=False, na=False)
            if primary_committee and col == "committee":
                mask = mask | _series(bills_df, col).str.contains(primary_committee, regex=False, na=False)
    return bills_df[mask].copy()


def _member_news(news_df, row):
    if news_df.empty:
        return pd.DataFrame()
    name = str(row.get("HG_NM", "") or "").strip()
    primary_committee = get_primary_standing_committee(row)
    mask = pd.Series(False, index=news_df.index)
    for col in ["person", "name", "keyword", "committee"]:
        if col in news_df.columns:
            if name:
                mask = mask | _series(news_df, col).str.contains(name, regex=False, na=False)
            if primary_committee and col == "committee":
                mask = mask | _series(news_df, col).str.contains(primary_committee, regex=False, na=False)
    return news_df[mask].copy()


def _member_staff_changes(changes_df, row):
    if changes_df.empty:
        return pd.DataFrame()
    name = str(row.get("HG_NM", "") or "").strip()
    mask = pd.Series(False, index=changes_df.index)
    for col in ["after_org", "before_org"]:
        if name and col in changes_df.columns:
            mask = mask | _series(changes_df, col).str.contains(name, regex=False, na=False)
    return changes_df[mask].copy()


def _recent_change_badges(schedule_rows, bill_rows, staff_change_rows, news_rows):
    badges = []
    if not schedule_rows.empty:
        badges.append(_badge("일정", "blue"))
    if not bill_rows.empty:
        badges.append(_badge("법안", "cyan"))
    if not staff_change_rows.empty:
        badges.append(_badge("보좌진", "green"))
    if not news_rows.empty:
        badges.append(_badge("뉴스", "amber"))
    if not badges:
        badges.append(_badge("데이터 없음", "gray"))
    return '<div class="gr-badge-row">' + "".join(badges) + "</div>"


def _safe_date_text(value):
    if value is None or str(value).strip() == "":
        return "-"
    try:
        if pd.notna(value) and hasattr(value, "strftime"):
            return value.strftime("%Y.%m.%d")
    except TypeError:
        pass
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.notna(parsed):
        return parsed.strftime("%Y.%m.%d")
    return _text(value)


def _first_non_empty(*values):
    for value in values:
        if value is None:
            continue
        try:
            if pd.isna(value):
                continue
        except (TypeError, ValueError):
            pass
        if str(value).strip():
            return value
    return ""


def _empty_state(label):
    st.markdown(f'<div class="gr-empty-state">{_text(label)}</div>', unsafe_allow_html=True)


def _list_rows(rows, empty_label="데이터 없음"):
    if not rows:
        _empty_state(empty_label)
        return
    html = "".join(
        f"<div><strong>{_text(title)}</strong><span>{_text(detail)}</span></div>"
        for title, detail in rows
    )
    st.markdown(f'<div class="gr-compact-list">{html}</div>', unsafe_allow_html=True)


def _render_member_cards(filtered_df, selected_committee, committees_df, schedule_df, bills_df, staff_changes_df, news_df):
    if filtered_df.empty:
        st.warning("조건에 맞는 의원이 없습니다.")
        return

    card_cols = st.columns(4)
    for idx, row in filtered_df.reset_index(drop=True).iterrows():
        role = _member_role(row, selected_committee, committees_df)
        primary_committee = get_primary_standing_committee(row)
        schedule_rows = _member_schedule(schedule_df, row)
        bill_rows = _member_bills(bills_df, row)
        staff_change_rows = _member_staff_changes(staff_changes_df, row)
        news_rows = _member_news(news_df, row)
        relevance = _target_committee_badge(row)
        recent_badges = _recent_change_badges(schedule_rows, bill_rows, staff_change_rows, news_rows)
        card_html = f"""
            <article class="gr-profile-card gr-profile-card-directory gr-member-priority-card">
                <div class="gr-directory-photo-wrap">
                    {_photo_html(row)}
                </div>
                <div class="gr-profile-summary gr-directory-summary">
                    <h3>{_text(row.get("HG_NM"))}</h3>
                    <p class="gr-member-party">{_text(row.get("POLY_NM"), "정당 데이터 없음")}</p>
                    <p class="gr-member-district">{_text(row.get("ORIG_NM"), "지역구 데이터 없음")}</p>
                    <div class="gr-card-facts">
                        <div><span>선수</span><strong>{_text(row.get("REELE_GBN_NM"), "데이터 없음")}</strong></div>
                        <div><span>대표 상임위</span><strong>{_text(_committee_short(primary_committee), "데이터 없음")}</strong></div>
                        <div><span>상임위 역할</span><strong>{_text(role, "위원")}</strong></div>
                    </div>
                    <div class="gr-badge-row">{relevance or ""}</div>
                    <p class="gr-card-label">최근 변화</p>
                    {recent_badges}
                </div>
            </article>
        """
        with card_cols[idx % 4]:
            st.markdown(card_html, unsafe_allow_html=True)
            if st.button("프로필 보기", key=f"member-detail-{idx}-{row.get('MONA_CD', row.get('HG_NM', ''))}", use_container_width=True):
                st.session_state["selected_member_code"] = row.get("MONA_CD", "")
                st.session_state["selected_member_name"] = row.get("HG_NM", "")
                _rerun()


def _render_member_detail(row, selected_committee, committees_df, staff_df, schedule_df, bills_df, staff_changes_df, news_df):
    primary_committee = get_primary_standing_committee(row)
    committees = parse_committees(row)
    staff_rows = _member_staff(staff_df, row)
    schedule_rows = _member_schedule(schedule_df, row)
    bill_rows = _member_bills(bills_df, row)
    staff_change_rows = _member_staff_changes(staff_changes_df, row)
    news_rows = _member_news(news_df, row)
    role = _member_role(row, selected_committee, committees_df)

    st.markdown(
        f"""
        <section class="gr-detail-shell">
            <div class="gr-detail-header">
                {_photo_html(row, "gr-photo")}
                <div>
                    <div class="gr-badge-row">{_badge("국회의원", "blue")}{_target_committee_badge(row)}</div>
                    <h2>{_text(row.get("HG_NM"))}</h2>
                    <p>{_text(row.get("POLY_NM"), "정당 데이터 없음")} · {_text(row.get("ORIG_NM"), "지역구 데이터 없음")}</p>
                </div>
            </div>
            <div class="gr-detail-kpis">
                <div><span>대표 상임위</span><strong>{_text(_committee_short(primary_committee), "데이터 없음")}</strong></div>
                <div><span>상임위 역할</span><strong>{_text(role, "위원")}</strong></div>
                <div><span>보좌진</span><strong>{len(staff_rows):,}</strong></div>
                <div><span>최근 변화</span><strong>{len(schedule_rows) + len(bill_rows) + len(staff_change_rows) + len(news_rows):,}</strong></div>
            </div>
        </section>
        """,
        unsafe_allow_html=True,
    )

    action_cols = st.columns(3)
    with action_cols[0]:
        if st.button("관련 보좌진", use_container_width=True, key="detail-go-staff"):
            st.session_state["staff_member_filter"] = row.get("HG_NM", "")
            _go("인물", "국회", "보좌진")
    with action_cols[1]:
        if st.button("관련 일정", use_container_width=True, key="detail-go-schedule"):
            _go("일정", "", "일정")
    with action_cols[2]:
        st.button("관련 법안/정책", use_container_width=True, disabled=True, help="법안/정책 화면은 연동 예정입니다.")

    tab_basic, tab_staff, tab_schedule, tab_issue, tab_changes, tab_action = st.tabs(
        ["기본 정보", "보좌진 정보", "최근 일정", "관련 법안/이슈", "최근 보좌진 변동", "관리 메모/추천 액션"]
    )

    with tab_basic:
        committee_badges = "".join(_badge(_committee_short(name), "blue") for name in committees if str(name).strip())
        rows = [
            ("이름", row.get("HG_NM", "")),
            ("정당", row.get("POLY_NM", "")),
            ("지역구", row.get("ORIG_NM", "")),
            ("선수", row.get("REELE_GBN_NM", "")),
            ("대표 상임위", _committee_short(primary_committee) or "데이터 없음"),
            ("상임위 역할", role or "위원"),
            ("의원실", row.get("ASSEM_ADDR", "")),
            ("연락처", row.get("TEL_NO", "")),
            ("이메일", row.get("E_MAIL", "")),
        ]
        html = "".join(
            f'<div><strong>{_text(label)}</strong><span>{_text(value, "데이터 없음")}</span></div>'
            for label, value in rows
        )
        st.markdown(f'<div class="gr-compact-list">{html}</div>', unsafe_allow_html=True)
        st.markdown(
            f"""
            <div class="gr-compact-list">
                <div><strong>소속 상임위</strong><span class="gr-detail-badges">{committee_badges or _text("데이터 없음")}</span></div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with tab_staff:
        if staff_rows.empty:
            _empty_state("보좌진 정보 데이터 없음")
        else:
            rows = []
            for _, staff in staff_rows.iterrows():
                rows.append((staff.get("staff_name", ""), f"{staff.get('position', '')} · {_committee_short(staff.get('committee', '')) or '상임위 데이터 없음'}"))
            _list_rows(rows)

    with tab_schedule:
        if schedule_rows.empty:
            _empty_state("데이터 없음")
        else:
            rows = []
            for _, schedule in schedule_rows.head(8).iterrows():
                rows.append(
                    (
                        schedule.get("title", ""),
                        f"{_safe_date_text(_first_non_empty(schedule.get('date_parsed'), schedule.get('date')))} {schedule.get('time', '')} · {_committee_short(schedule.get('committee', '')) or schedule.get('category', '')}",
                    )
                )
            _list_rows(rows)

    with tab_issue:
        issue_rows = []
        if not bill_rows.empty:
            for _, bill in bill_rows.head(5).iterrows():
                issue_rows.append((bill.get("bill_name", "법안명 없음"), f"{_safe_date_text(bill.get('propose_date'))} · {_committee_short(bill.get('committee', '')) or '위원회 데이터 없음'}"))
        if not news_rows.empty:
            for _, news in news_rows.head(5).iterrows():
                title = news.get("keyword", "") or news.get("person", "") or "뉴스 키워드"
                issue_rows.append((title, f"{_safe_date_text(news.get('published_at'))} · {news.get('risk_level', '이슈')}"))
        _list_rows(issue_rows, "연동 예정" if bills_df.empty and news_df.empty else "데이터 없음")

    with tab_changes:
        if staff_change_rows.empty:
            _empty_state("데이터 없음")
        else:
            rows = []
            for _, change in staff_change_rows.head(8).iterrows():
                rows.append(
                    (
                        change.get("name", "보좌진"),
                        f"{change.get('change_type', '변동')} · {_safe_date_text(change.get('change_date'))} · {change.get('after_org') or change.get('before_org')}",
                    )
                )
            _list_rows(rows)

    with tab_action:
        action_rows = [
            ("관리 메모", "연동 예정"),
            ("추천 액션", "상임위 역할, 보좌진 구성, 최근 일정이 있는지 확인한 뒤 접촉 우선순위를 정하세요."),
            ("다음 확인", "보좌진 변동과 일정이 함께 잡힌 경우 담당자 연락처를 먼저 업데이트하세요."),
        ]
        _list_rows(action_rows)


st.markdown(
    """
    <style>
    .gr-quick-filter-row {
      display: grid;
      grid-template-columns: repeat(6, minmax(0, 1fr));
      gap: .45rem;
      margin: -.25rem 0 1rem;
    }
    .gr-card-facts {
      display: grid;
      gap: .35rem;
      margin: .5rem 0;
    }
    .gr-card-facts div {
      display: flex;
      justify-content: space-between;
      gap: .55rem;
      padding-bottom: .32rem;
      border-bottom: 1px solid #edf1f7;
      color: var(--gr-muted);
      font-size: .78rem;
    }
    .gr-card-facts strong {
      max-width: 58%;
      color: var(--gr-text);
      text-align: right;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .gr-card-label {
      margin: .15rem 0 .25rem !important;
      color: var(--gr-subtle) !important;
      font-size: .74rem !important;
      font-weight: 760;
    }
    .gr-member-priority-card {
      min-height: 430px;
    }
    @media (max-width: 1000px) {
      .gr-quick-filter-row {
        grid-template-columns: repeat(3, minmax(0, 1fr));
      }
    }
    @media (max-width: 640px) {
      .gr-quick-filter-row {
        grid-template-columns: 1fr;
      }
    }
    </style>
    """,
    unsafe_allow_html=True,
)


members_df = _safe_df(load_members)
try:
    committees_df, committee_list = load_committees()
except Exception:
    committees_df, committee_list = pd.DataFrame(), ["전체"]
staff_df = _safe_df(load_staff)
schedule_df = _safe_df(load_schedule)
bills_df = _safe_df(load_bills_data)
news_df = _safe_df(load_news_keywords_data)
staff_changes_df = _load_staff_changes()

for required_col in ["HG_NM", "HG_NM_CLEAN", "POLY_NM", "ORIG_NM", "CMITS", "CMIT_NM", "MONA_CD", "REELE_GBN_NM"]:
    if required_col not in members_df.columns:
        members_df[required_col] = ""

render_page_header(
    "People Intelligence",
    "의원 검색",
    "상임위, 정당, 지역구, 이름으로 관리 대상을 빠르게 찾을 수 있습니다.",
)

if "member_committee_filter" not in st.session_state:
    st.session_state["member_committee_filter"] = "전체"

render_section_title("유관 상임위 빠른 필터", "우선 관리 상임위를 약어 기준으로 바로 좁혀봅니다.")
quick_cols = st.columns(6)
for idx, short_name in enumerate(TARGET_COMMITTEES):
    with quick_cols[idx]:
        if st.button(short_name, use_container_width=True, key=f"quick-committee::{short_name}"):
            st.session_state["member_committee_filter"] = _resolve_committee(short_name, committee_list)

if st.session_state.get("member_committee_filter") not in committee_list:
    st.session_state["member_committee_filter"] = "전체"

filter_col, result_col = st.columns([0.28, 0.72], gap="large")

with filter_col:
    st.markdown(
        """
        <aside class="gr-filter-panel">
            <h3>필터</h3>
            <p>상임위, 정당, 지역구, 이름으로 관리 대상을 빠르게 찾을 수 있습니다.</p>
        </aside>
        """,
        unsafe_allow_html=True,
    )

    selected_committee = st.selectbox(
        "상임위원회",
        committee_list,
        key="member_committee_filter",
        format_func=_committee_label,
    )

    party_values = _series(members_df, "POLY_NM").str.strip()
    party_list = ["전체"] + sorted([x for x in party_values.unique() if x])
    selected_party = st.selectbox("정당", party_list)

    search_keyword = st.text_input(
        "검색",
        placeholder="의원명, 지역구, 정당 검색",
    )

filtered_df = members_df.copy()

if selected_committee != "전체":
    filtered_df = filtered_df[
        _series(filtered_df, "CMITS").str.contains(selected_committee, regex=False, na=False)
        |
        _series(filtered_df, "CMIT_NM").str.contains(selected_committee, regex=False, na=False)
    ]

if selected_party != "전체":
    filtered_df = filtered_df[_series(filtered_df, "POLY_NM") == selected_party]

if search_keyword.strip():
    keyword = search_keyword.strip()
    mask = pd.Series(False, index=filtered_df.index)
    for col in ["HG_NM", "ORIG_NM", "POLY_NM", "CMITS", "CMIT_NM"]:
        mask = mask | _series(filtered_df, col).str.contains(keyword, case=False, na=False)
    filtered_df = filtered_df[mask]

if selected_committee == "전체":
    filtered_df = filtered_df.loc[
        sorted(filtered_df.index, key=lambda idx: get_sort_key_for_all_members(filtered_df.loc[idx]))
    ]
else:
    filtered_df = filtered_df.copy()
    filtered_df["COMMITTEE_ROLE"] = _series(filtered_df, "HG_NM_CLEAN").apply(
        lambda name: get_committee_role(name, selected_committee, committees_df)
    )
    filtered_df["COMMITTEE_ROLE_DETAIL"] = filtered_df.apply(
        lambda row: get_committee_role_detail(
            row.get("HG_NM_CLEAN", ""),
            row.get("POLY_NM", ""),
            selected_committee,
            committees_df,
        ),
        axis=1,
    )
    filtered_df["COMMITTEE_SORT_RANK"] = filtered_df.apply(
        lambda row: committee_view_rank(
            row.get("COMMITTEE_ROLE_DETAIL", ""),
            row.get("POLY_NM", ""),
        ),
        axis=1,
    )
    filtered_df = filtered_df.loc[
        sorted(
            filtered_df.index,
            key=lambda idx: get_sort_key_for_committee_view(filtered_df.loc[idx], selected_committee),
        )
    ]

with result_col:
    metric_cols = st.columns(3)
    with metric_cols[0]:
        render_metric_card("전체 의원", f"{len(members_df):,}명", "현역 의원 데이터", "blue")
    with metric_cols[1]:
        render_metric_card("현재 표시", f"{len(filtered_df):,}명", "현재 조건 기준", "green")
    with metric_cols[2]:
        render_metric_card("선택 상임위", _committee_label(selected_committee), "상임위 역할 우선 정렬", "amber")

    selected_code = st.session_state.get("selected_member_code", "")
    selected_name = st.session_state.get("selected_member_name", "")
    selected_rows = filtered_df[
        (_series(filtered_df, "MONA_CD") == str(selected_code))
        |
        (_series(filtered_df, "HG_NM") == str(selected_name))
    ]
    if not selected_rows.empty:
        _render_member_detail(
            selected_rows.iloc[0],
            selected_committee,
            committees_df,
            staff_df,
            schedule_df,
            bills_df,
            staff_changes_df,
            news_df,
        )

    st.markdown(
        f"""
        <div class="gr-results-toolbar">
            <div><strong>의원 프로필</strong><br><span>사진, 정당, 지역구, 선수, 상임위 역할과 최근 변화 신호를 함께 확인합니다.</span></div>
            <span>{len(filtered_df):,} results</span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    _render_member_cards(filtered_df, selected_committee, committees_df, schedule_df, bills_df, staff_changes_df, news_df)
