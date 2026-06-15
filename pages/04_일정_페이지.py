import calendar
import json
from datetime import date, datetime, timedelta
from html import escape
from urllib.parse import quote

import pandas as pd
import streamlit as st

from services.data_loader import DATA_DIR, load_schedule


CATEGORIES = ["전체", "본회의", "상임위", "의원실 행사", "기자회견", "기타"]
SCHEDULE_LIST_PREVIEW_COUNT = 10
CATEGORY_ICONS = {
    "본회의": "🏛️",
    "상임위": "📋",
    "의원실 행사": "🎤",
    "기자회견": "📣",
    "기타": "📌",
}
CATEGORY_TONES = {
    "본회의": "blue",
    "상임위": "green",
    "의원실 행사": "amber",
    "기자회견": "cyan",
    "기타": "gray",
}
COMMITTEE_SHORT_NAMES = {
    "국방위원회": "국방위",
    "정무위원회": "정무위",
    "법제사법위원회": "법사위",
    "기획재정위원회": "기재위",
    "재정경제기획위원회": "기재위",
    "외교통일위원회": "외통위",
    "산업통상자원중소벤처기업위원회": "산자중기위",
    "환경노동위원회": "환노위",
    "기후에너지환경노동위원회": "기환노위",
    "국토교통위원회": "국토위",
    "교육위원회": "교육위",
    "과학기술정보방송통신위원회": "과방위",
    "농림축산식품해양수산위원회": "농해수위",
    "보건복지위원회": "복지위",
    "문화체육관광위원회": "문체위",
    "행정안전위원회": "행안위",
    "정보위원회": "정보위",
    "여성가족위원회": "여가위",
    "성평등가족위원회": "여가위",
    "운영위원회": "운영위",
    "국회운영위원회": "운영위",
}
META_FILE = DATA_DIR / "schedule_meta.json"


def text(value, fallback="-"):
    value = str(value or "").strip()
    return escape(value) if value else fallback


def normalize_category(value):
    value = str(value or "").strip()
    if value in {"본회의", "상임위", "의원실 행사", "기타"}:
        return value
    if "의원실" in value or "세미나" in value or "간담회" in value:
        return "의원실 행사"
    if "기타" in value:
        return "기타"
    return value or "기타"


def committee_short_name(value):
    value = str(value or "").strip()
    if not value:
        return ""
    return COMMITTEE_SHORT_NAMES.get(value, value.replace("위원회", "위"))


def selected_query_value(key, fallback=""):
    value = st.query_params.get(key, fallback)
    if isinstance(value, list):
        return value[0] if value else fallback
    return value or fallback


def add_months(month_start, amount):
    month = month_start.month - 1 + amount
    year = month_start.year + month // 12
    month = month % 12 + 1
    return date(year, month, 1)


def parse_month(value):
    try:
        return datetime.strptime(value, "%Y-%m").date().replace(day=1)
    except (TypeError, ValueError):
        return date.today().replace(day=1)


def month_range(month_start):
    last_day = calendar.monthrange(month_start.year, month_start.month)[1]
    return month_start, month_start.replace(day=last_day)


def month_df(schedule_df, month_start):
    start, end = month_range(month_start)
    return schedule_df[
        schedule_df["date_parsed"].notna()
        & (schedule_df["date_parsed"] >= start)
        & (schedule_df["date_parsed"] <= end)
    ].copy()


def category_counts(schedule_df):
    return {
        category: int((schedule_df["category"] == category).sum())
        for category in CATEGORIES
        if category != "전체"
    }


def read_meta():
    if not META_FILE.exists():
        return {
            "last_updated_at": "업데이트 기록 없음",
            "previous_counts": {},
            "current_counts": {},
            "last_success": None,
            "error_message": "",
        }
    try:
        return json.loads(META_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {
            "last_updated_at": "업데이트 기록 없음",
            "previous_counts": {},
            "current_counts": {},
            "last_success": False,
            "error_message": "메타 파일을 읽을 수 없습니다.",
        }


def should_auto_refresh(meta):
    last_updated = str(meta.get("last_updated_at", "")).strip()
    if not last_updated or last_updated == "업데이트 기록 없음":
        return True
    parsed = pd.to_datetime(last_updated, errors="coerce")
    if pd.isna(parsed):
        return True
    return datetime.now() - parsed.to_pydatetime() > timedelta(hours=1)


def refresh_schedule_data():
    from schedule_loader import refresh_schedule

    refreshed = refresh_schedule()
    refreshed["category"] = refreshed["category"].apply(normalize_category)
    refreshed["date_parsed"] = pd.to_datetime(refreshed["date"], errors="coerce").dt.date
    return refreshed


def delta_label(category, current_count, meta):
    previous_counts = meta.get("previous_counts", {}) or {}
    previous_count = int(previous_counts.get(category, current_count) or 0)
    diff = current_count - previous_count
    if diff > 0:
        return f"최종 업데이트 대비 ▲ {diff}건"
    if diff < 0:
        return f"최종 업데이트 대비 ▼ {abs(diff)}건"
    return "최종 업데이트 대비 변동없음"


def render_page_hero(meta):
    st.markdown(
        f"""
        <section class="gr-schedule-hero">
            <div>
                <p class="gr-kicker">Agenda Monitoring</p>
                <h1>국회 일정</h1>
                <p>본회의·상임위·의원실 행사·기타 일정을 한눈에 확인합니다.</p>
                <span>마지막 업데이트: {text(meta.get("last_updated_at", "업데이트 기록 없음"))}</span>
            </div>
        </section>
        """,
        unsafe_allow_html=True,
    )


def render_month_nav(month_start):
    prev_month = add_months(month_start, -1).strftime("%Y-%m")
    next_month = add_months(month_start, 1).strftime("%Y-%m")
    today_month = date.today().strftime("%Y-%m")
    today_date = date.today().isoformat()
    current_label = f"{month_start.year}년 {month_start.month}월"
    st.markdown(
        f"""
        <div class="gr-month-switcher">
            <a class="gr-month-icon" href="?month={prev_month}" aria-label="이전 월">‹</a>
            <strong>{current_label}</strong>
            <a class="gr-month-icon" href="?month={next_month}" aria-label="다음 월">›</a>
            <a class="gr-month-today" href="?month={today_month}&date={today_date}">오늘</a>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_kpi_cards(month_schedule_df, month_start, meta):
    counts = category_counts(month_schedule_df)
    st.markdown(
        f"""
        <div class="gr-section-title">
            <h2>{month_start.month}월 주요 일정</h2>
            <p>카드를 클릭하면 해당 유형 일정 목록으로 바로 좁혀집니다.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    cols = st.columns(4)
    for idx, category in enumerate(["본회의", "상임위", "의원실 행사", "기타"]):
        tone = CATEGORY_TONES[category]
        count = counts.get(category, 0)
        diff_text = delta_label(category, count, meta)
        href = f"?month={month_start:%Y-%m}&category={quote(category)}"
        with cols[idx]:
            st.markdown(
                f"""
                <a class="gr-kpi-link-card gr-kpi-link-{tone}" href="{href}">
                    <span>{CATEGORY_ICONS[category]} {category}</span>
                    <strong>{count:,}건</strong>
                    <small>{escape(diff_text)}</small>
                </a>
                """,
                unsafe_allow_html=True,
            )


def render_calendar(month_schedule_df, month_start, selected_date):
    today = date.today()
    month_calendar = calendar.Calendar(firstweekday=0).monthdatescalendar(month_start.year, month_start.month)
    by_day = {day: day_df for day, day_df in month_schedule_df.groupby("date_parsed")}
    selected_day = pd.to_datetime(selected_date, errors="coerce")
    selected_day = selected_day.date() if pd.notna(selected_day) else None

    st.markdown(
        """
        <div class="gr-section-title">
            <h2>월간 캘린더</h2>
            <p>일정 제목은 하단 카드 목록에서 확인합니다.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.markdown('<div class="gr-calendar-weekdays"><span>월</span><span>화</span><span>수</span><span>목</span><span>금</span><span>토</span><span>일</span></div>', unsafe_allow_html=True)
    for week in month_calendar:
        cols = st.columns(7, gap="small")
        for idx, day in enumerate(week):
            day_schedule = by_day.get(day, pd.DataFrame())
            categories = []
            if not day_schedule.empty:
                categories = [
                    category
                    for category in ["본회의", "상임위", "의원실 행사", "기자회견", "기타"]
                    if category in set(day_schedule["category"])
                ]
            icon_html = "".join(f"<span>{CATEGORY_ICONS[category]}</span>" for category in categories)
            count_text = f"{len(day_schedule)}건" if len(day_schedule) else ""
            is_current_month = day.month == month_start.month
            class_name = "gr-calendar-day"
            if not is_current_month:
                class_name += " gr-calendar-muted"
            if day == today:
                class_name += " gr-calendar-today"
            if day == selected_day:
                class_name += " gr-calendar-selected"
            if categories and is_current_month:
                content = f"""
                    <a class="{class_name} gr-calendar-day-link" href="?month={month_start:%Y-%m}&date={day.isoformat()}">
                        <strong>{day.day}</strong>
                        <div class="gr-calendar-icons">{icon_html}</div>
                        <span class="gr-calendar-count">{count_text}</span>
                        {'<small>Today</small>' if day == today else ''}
                    </a>
                """
            else:
                content = f"""
                    <div class="{class_name}">
                        <strong>{day.day}</strong>
                        <div class="gr-calendar-icons">{icon_html}</div>
                        <span class="gr-calendar-count">{count_text}</span>
                        {'<small>Today</small>' if day == today else ''}
                    </div>
                """
            with cols[idx]:
                st.markdown(content, unsafe_allow_html=True)


def filtered_schedule(schedule_df, month_start, selected_category, selected_date, keyword):
    result = month_df(schedule_df, month_start)
    if selected_category != "전체":
        result = result[result["category"] == selected_category]
    if selected_date:
        target = pd.to_datetime(selected_date, errors="coerce")
        if pd.notna(target):
            result = result[result["date_parsed"] == target.date()]
    if keyword.strip():
        key = keyword.strip()
        search_cols = ["title", "category", "location", "host", "committee", "agenda"]
        mask = pd.Series(False, index=result.index)
        for col in search_cols:
            mask = mask | result[col].astype(str).str.contains(key, case=False, na=False)
        result = result[mask]
    return result.sort_values(["date_parsed", "time", "category", "title"], na_position="last")


def badge_html(row):
    category = str(row.get("category", "")).strip()
    tone = CATEGORY_TONES.get(category, "gray")
    badges = [f'<span class="gr-badge gr-badge-{tone}">{text(category)}</span>']
    if category == "상임위":
        short_name = committee_short_name(row.get("committee", ""))
        if short_name:
            badges.append(f'<span class="gr-badge gr-badge-gray">{text(short_name)}</span>')
    badges.append(f'<span class="gr-badge gr-badge-gray">{text(d_day_label(row.get("date_parsed")), "")}</span>')
    return '<div class="gr-schedule-badges">' + "".join(badges) + "</div>"


def d_day_label(value):
    if pd.isna(value):
        return ""
    diff = (value - date.today()).days
    if diff == 0:
        return "D-Day"
    if diff > 0:
        return f"D-{diff}"
    return "종료"


def poster_html(row):
    poster_url = str(row.get("poster_url", "") or "").strip()
    if not poster_url:
        return ""
    return f'<div class="gr-schedule-poster"><img src="{escape(poster_url)}" alt=""></div>'


def render_schedule_card(row):
    category = str(row.get("category", "")).strip()
    parsed_date = row.get("date_parsed")
    date_text = parsed_date.strftime("%Y.%m.%d") if pd.notna(parsed_date) else text(row.get("date", ""))
    url = str(row.get("url", "") or "").strip()
    agenda = str(row.get("agenda", "") or "").strip()
    host = str(row.get("host", "") or "").strip()
    has_poster = bool(str(row.get("poster_url", "") or "").strip())
    card_class = "gr-schedule-card gr-schedule-card-media" if has_poster else "gr-schedule-card"
    meta_items = [
        ("날짜", date_text),
        ("시간", row.get("time", "")),
        ("장소", row.get("location", "")),
    ]
    meta_html = "".join(
        f"<div><span>{escape(label)}</span><strong>{text(value)}</strong></div>"
        for label, value in meta_items
    )
    host_html = ""
    if category in {"의원실 행사", "기타"} and host:
        host_html = f'<p class="gr-schedule-host">주최: {text(host)}</p>'
    action_html = ""
    if url:
        action_html = f'<a class="gr-schedule-action" href="{escape(url)}" target="_blank" rel="noopener noreferrer">상세정보 보기</a>'

    st.markdown(
        f"""
        <article class="{card_class}">
            {poster_html(row)}
            <div class="gr-schedule-body">
                <div class="gr-schedule-topline">{badge_html(row)}</div>
                <h3>{text(row.get("title", ""))}</h3>
                {host_html}
                {f'<p class="gr-schedule-agenda">{text(agenda, "")}</p>' if agenda else ''}
                <div class="gr-schedule-meta">{meta_html}</div>
                <div class="gr-schedule-actions">{action_html}</div>
            </div>
        </article>
        """,
        unsafe_allow_html=True,
    )


def schedule_list_state_key(month_start, selected_category, selected_date, keyword):
    return "|".join(
        [
            month_start.strftime("%Y-%m"),
            str(selected_category or ""),
            str(selected_date or ""),
            str(keyword or "").strip(),
        ]
    )


def is_schedule_list_expanded(state_key):
    if st.session_state.get("schedule_list_state_key") != state_key:
        st.session_state["schedule_list_state_key"] = state_key
        st.session_state["schedule_list_expanded"] = False
    return bool(st.session_state.get("schedule_list_expanded", False))


def render_schedule_list(result_df, state_key):
    expanded = is_schedule_list_expanded(state_key)
    has_more = len(result_df) > SCHEDULE_LIST_PREVIEW_COUNT
    display_df = result_df if expanded or not has_more else result_df.head(SCHEDULE_LIST_PREVIEW_COUNT)

    for _, row in display_df.reset_index(drop=True).iterrows():
        render_schedule_card(row)

    if not has_more:
        return

    remaining_count = len(result_df) - SCHEDULE_LIST_PREVIEW_COUNT
    if expanded:
        if st.button("접기", use_container_width=True, key=f"schedule-collapse::{state_key}"):
            st.session_state["schedule_list_expanded"] = False
            st.rerun()
    elif st.button(f"더보기 ({remaining_count:,}건)", use_container_width=True, key=f"schedule-more::{state_key}"):
        st.session_state["schedule_list_expanded"] = True
        st.rerun()


meta = read_meta()
auto_refresh_message = ""
if should_auto_refresh(meta) and "schedule_auto_refresh_attempted" not in st.session_state:
    st.session_state["schedule_auto_refresh_attempted"] = True
    try:
        refresh_schedule_data()
        meta = read_meta()
    except Exception as exc:
        auto_refresh_message = f"일정 수집에 실패하여 기존 데이터를 표시 중입니다. {exc}"
        meta = read_meta()

schedule_df = load_schedule()
schedule_df["category"] = schedule_df["category"].apply(normalize_category)

query_month = selected_query_value("month", date.today().strftime("%Y-%m"))
month_start = parse_month(query_month)
query_category = selected_query_value(
    "category",
    st.session_state.get("schedule_menu_category", "전체"),
)
query_date = selected_query_value("date", "")
if query_category not in CATEGORIES:
    query_category = "전체"

month_schedule_df = month_df(schedule_df, month_start)

render_page_hero(meta)

top_left, top_right = st.columns([0.78, 0.22], gap="large")
with top_right:
    if st.button("일정 새로고침", use_container_width=True):
        try:
            refreshed_df = refresh_schedule_data()
            st.success(f"{len(refreshed_df):,}건의 일정을 저장했습니다.")
            st.rerun()
        except Exception as exc:
            st.error(f"일정 수집에 실패했습니다. 기존 데이터를 표시합니다. {exc}")

if auto_refresh_message:
    st.warning(auto_refresh_message)
elif meta.get("last_success") is False and meta.get("error_message"):
    st.warning(f"일정 수집에 실패하여 기존 데이터를 표시 중입니다. {meta.get('error_message')}")

render_kpi_cards(month_schedule_df, month_start, meta)

with st.container():
    render_month_nav(month_start)
    render_calendar(month_schedule_df, month_start, query_date)

filter_cols = st.columns([0.25, 0.75], gap="large")
with filter_cols[0]:
    selected_category = st.selectbox("일정 유형", CATEGORIES, index=CATEGORIES.index(query_category))
    keyword = st.text_input("키워드 검색", placeholder="일정명, 장소, 주최, 안건 검색")
    if query_date:
        if st.button("선택 날짜 해제", use_container_width=True):
            st.query_params["month"] = month_start.strftime("%Y-%m")
            st.rerun()

result_df = filtered_schedule(schedule_df, month_start, selected_category, query_date, keyword)
detail_title = "일정 목록"
if query_date:
    detail_title = f"{query_date} 일정"
elif selected_category != "전체":
    detail_title = f"{selected_category} 일정"

with filter_cols[1]:
    st.markdown(
        f"""
        <div class="gr-results-toolbar">
            <div><strong>{escape(detail_title)}</strong><br><span>선택된 날짜 또는 유형에 맞는 일정 카드입니다.</span></div>
            <span>{len(result_df):,} results</span>
        </div>
        """,
        unsafe_allow_html=True,
    )
    if result_df.empty:
        st.info("등록된 일정이 없습니다.")
    else:
        state_key = schedule_list_state_key(month_start, selected_category, query_date, keyword)
        render_schedule_list(result_df, state_key)
