import calendar
from datetime import date, datetime
from html import escape
from pathlib import Path

import pandas as pd
import streamlit as st

from data_updater import compare_dataframes, load_update_log
from services.data_loader import (
    load_bills_data,
    load_government_personnel_current,
    load_members,
    load_schedule,
)
from services.dashboard_today import (
    GOVERNMENT_PERSONNEL_DEPARTMENTS,
    build_today_dashboard_data,
)
from staff_monitor import (
    compare_staff_snapshots,
    load_latest_staff_snapshot,
    load_previous_staff_snapshot,
    load_staff_events,
)


ASSEMBLY_SCHEDULE_TYPES = ["본회의", "상임위", "의원실 행사", "기자회견"]
GOVERNMENT_ORGS = ["국방부", "방사청", "산업부", "외교부", "기재부", "기타"]
RELATED_TAGS = ["방산", "국방", "예산", "조달", "수출", "규제"]
MEMBERS_MASTER_FILE = Path("data") / "members_master.csv"
STAFF_EVENT_GROUPS = {
    "NEW": "new",
    "EXIT": "exit",
    "MOVE": "move",
    "MOVE_HIGH": "move",
    "MOVE_MEDIUM": "move",
    "MOVE_POSSIBLE": "move",
}
LEADERSHIP_ROLES = ("위원장", "간사")
SOURCE_STATUS_ITEMS = [
    ("국회 일정 데이터", "schedule"),
    ("국회 의안정보", "bills"),
    ("국회 인물정보", "members"),
    ("정부 보도자료", "news_keywords"),
    ("정부 인사/관보", "personnel"),
]


def _safe_text(value, fallback="-"):
    if value is None:
        return fallback
    if pd.isna(value):
        return fallback
    text = str(value).strip()
    return escape(text) if text else fallback


def _safe_df(loader):
    try:
        df = loader()
    except Exception:
        return pd.DataFrame()
    if df is None:
        return pd.DataFrame()
    return df.fillna("") if isinstance(df, pd.DataFrame) else pd.DataFrame()


def _today():
    return date.today()


def _today_text():
    return _today().strftime("%Y.%m.%d")


def _now_text():
    return datetime.now().strftime("%Y.%m.%d %H:%M")


def _date_series(df, *columns):
    for column in columns:
        if column in df.columns:
            return pd.to_datetime(df[column], errors="coerce").dt.date
    return pd.Series([pd.NaT] * len(df), index=df.index)


def _today_rows(df, *date_columns):
    if df.empty:
        return df
    normalized = df.copy()
    normalized["_dashboard_date"] = _date_series(normalized, *date_columns)
    return normalized[normalized["_dashboard_date"].eq(_today())].copy()


def _event_date_series(series):
    values = series.fillna("").astype(str).str.strip()
    compact_ts = pd.to_datetime(values, format="%Y%m%d_%H%M%S", errors="coerce")
    compact_day = pd.to_datetime(values, format="%Y%m%d", errors="coerce")
    dashed_day = pd.to_datetime(values, format="%Y-%m-%d", errors="coerce")
    return compact_ts.fillna(compact_day).fillna(dashed_day).dt.date


def _rows_for_date(df, selected_date):
    if df.empty:
        return df
    normalized = df.copy()
    normalized["_dashboard_date"] = _date_series(normalized, "date_parsed", "date")
    return normalized[normalized["_dashboard_date"].eq(selected_date)].copy()


def _month_rows(df, month_start):
    if df.empty:
        return df
    normalized = df.copy()
    normalized["_dashboard_date"] = _date_series(normalized, "date_parsed", "date")
    if normalized["_dashboard_date"].isna().all():
        return normalized.iloc[0:0].copy()
    last_day = calendar.monthrange(month_start.year, month_start.month)[1]
    month_end = month_start.replace(day=last_day)
    return normalized[
        normalized["_dashboard_date"].notna()
        & normalized["_dashboard_date"].ge(month_start)
        & normalized["_dashboard_date"].le(month_end)
    ].copy()


def _count_rows(df):
    return 0 if df is None or df.empty else int(len(df))


def _update_happened_today(update_log, *keys):
    if not isinstance(update_log, dict):
        return False
    for key in keys:
        entry = update_log.get(key, {})
        updated_at = entry.get("last_updated") if isinstance(entry, dict) else ""
        parsed = pd.to_datetime(updated_at, errors="coerce")
        if not pd.isna(parsed) and parsed.date() == _today():
            return True
    return False


def _schedule_kind(value):
    text = str(value or "")
    if "정부" in text or any(org in text for org in GOVERNMENT_ORGS):
        return "government"
    return "assembly"


def _scope_rows(df, scope):
    if df.empty or scope == "all" or "category" not in df.columns:
        return df
    scoped = df.copy()
    kinds = scoped["category"].apply(_schedule_kind)
    if scope == "government":
        return scoped[kinds.eq("government")].copy()
    return scoped[kinds.eq("assembly")].copy()


def _query_value(name, fallback=""):
    value = st.query_params.get(name, fallback)
    if isinstance(value, list):
        return value[0] if value else fallback
    return value or fallback


def _selected_scope():
    scope = _query_value("schedule_scope", "all")
    return scope if scope in {"all", "assembly", "government"} else "all"


def _selected_date():
    raw_date = _query_value("schedule_date", _today().isoformat())
    parsed = pd.to_datetime(raw_date, errors="coerce")
    if pd.isna(parsed):
        return _today()
    return parsed.date()


def _add_months(value, months):
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return value.replace(year=year, month=month, day=day)


def _badge(label, tone="gray"):
    return f'<span class="home-badge home-badge-{tone}">{_safe_text(label)}</span>'


def _calendar_category_label(value):
    text = str(value or "").strip()
    if _schedule_kind(text) == "government":
        return "정부"
    if "본회의" in text:
        return "본회의"
    if "상임" in text:
        return "상임위"
    if "기자" in text:
        return "기자회견"
    return "의원실 행사"


def _schedule_category_rank(value):
    text = str(value or "").strip()
    if "본회의" in text:
        return 0
    if "상임" in text:
        return 1
    if "의원실" in text:
        return 2
    if "기자회견" in text or "기자" in text:
        return 3
    if _schedule_kind(text) == "government" or "정부" in text:
        return 10
    return 20


def _sort_schedule_rows(df):
    if df.empty:
        return df
    ordered = df.copy()
    ordered["_category_rank"] = ordered.get("category", "").apply(_schedule_category_rank)
    sort_columns = ["_category_rank"]
    if "time" in ordered.columns:
        ordered["_time_rank"] = ordered["time"].astype(str).str.strip()
        sort_columns.append("_time_rank")
    if "title" in ordered.columns:
        sort_columns.append("title")
    return ordered.sort_values(sort_columns).drop(
        columns=[column for column in ["_category_rank", "_time_rank"] if column in ordered.columns]
    )


def _calendar_summary_chips(day_df, scope):
    if day_df.empty:
        return ""

    summary = {}
    for _, row in day_df.iterrows():
        category = row.get("category", "")
        kind = _schedule_kind(category)
        label = _calendar_category_label(category)
        key = (kind, label)
        summary[key] = summary.get(key, 0) + 1

    items = []
    for (kind, label), count in sorted(
        summary.items(), key=lambda item: (_schedule_category_rank(item[0][1]), item[0][0], item[0][1])
    ):
        tone = "green" if kind == "government" else "navy"
        prefix = ""
        if scope == "all":
            badge = "정" if kind == "government" else "국"
            prefix = f'<span class="home-calendar-kind home-calendar-kind-{tone}">{badge}</span>'
        items.append(
            f'<li>{prefix}<span>{_safe_text(label)}·{int(count):,}건</span></li>'
        )
    return "".join(items)


def _compact_html(html):
    return "\n".join(line.strip() for line in str(html).splitlines() if line.strip())


def _metric_bar_item(label, value, assembly_count=0, government_count=0):
    return _compact_html(f"""
    <div class="home-summary-item">
        <span>{_safe_text(label)}</span>
        <strong>{int(value):,}건</strong>
        <small>국회 {int(assembly_count):,} / 정부 {int(government_count):,}</small>
    </div>
    """)


def _empty(message):
    return f'<div class="home-empty">{_safe_text(message)}</div>'


def _panel(title, body, subtitle=""):
    return _compact_html(f"""
    <section class="home-panel">
        <div class="home-panel-head">
            <div>
                <h2>{_safe_text(title)}</h2>
                {f"<p>{_safe_text(subtitle)}</p>" if subtitle else ""}
            </div>
        </div>
        {body}
    </section>
    """)


def load_dashboard_staff_events():
    try:
        events = load_staff_events()
    except Exception:
        events = pd.DataFrame()
    if isinstance(events, pd.DataFrame) and not events.empty:
        return events.fillna("")

    try:
        previous_snapshot = load_previous_staff_snapshot()
        latest_snapshot = load_latest_staff_snapshot()
        return compare_staff_snapshots(previous_snapshot, latest_snapshot).fillna("")
    except Exception:
        return pd.DataFrame()


def summarize_staff_personnel_events(events_df):
    counts = {"new": 0, "move": 0, "exit": 0, "total": 0}
    if events_df is None or events_df.empty or "event_date" not in events_df.columns:
        return counts

    today_events = events_df.copy()
    today_events["_dashboard_date"] = _event_date_series(today_events["event_date"])
    today_events = today_events[today_events["_dashboard_date"].eq(_today())]
    if today_events.empty or "event_type" not in today_events.columns:
        return counts

    event_groups = today_events["event_type"].astype(str).map(STAFF_EVENT_GROUPS)
    counts["new"] = int(event_groups.eq("new").sum())
    counts["move"] = int(event_groups.eq("move").sum())
    counts["exit"] = int(event_groups.eq("exit").sum())
    counts["total"] = counts["new"] + counts["move"] + counts["exit"]
    return counts


def _load_members_master():
    if not MEMBERS_MASTER_FILE.exists():
        return pd.DataFrame()
    try:
        return pd.read_csv(MEMBERS_MASTER_FILE, encoding="utf-8-sig").fillna("")
    except (pd.errors.EmptyDataError, UnicodeDecodeError, OSError):
        return pd.DataFrame()


def _member_key_columns(df):
    if isinstance(df, pd.DataFrame) and "MONA_CD" in df.columns:
        return ["MONA_CD"]
    return ["HG_NM", "ORIG_NM", "POLY_NM"]


def _member_committee_text(df):
    values = pd.Series([""] * len(df), index=df.index, dtype=str)
    for column in ["CMITS", "CMIT_NM"]:
        if column in df.columns:
            values = values.where(values.str.strip().ne(""), df[column].fillna("").astype(str).str.strip())
    return values


def _is_leadership_role(value):
    text = str(value or "").strip()
    return any(role in text for role in LEADERSHIP_ROLES)


def summarize_member_personnel_changes(current_df, update_log):
    counts = {"committee_change": 0, "leadership_appointment": 0, "total": 0}
    if current_df is None or current_df.empty or not _update_happened_today(update_log, "members", "committees"):
        return counts

    master_df = _load_members_master()
    if master_df.empty:
        return counts

    key_columns = _member_key_columns(current_df)
    if not all(column in master_df.columns for column in key_columns):
        return counts

    compare_columns = list(dict.fromkeys(key_columns + ["HG_NM", "CMIT_NM", "CMITS", "JOB_RES_NM"]))
    old_compare = master_df[[column for column in compare_columns if column in master_df.columns]].copy()
    new_compare = current_df[[column for column in compare_columns if column in current_df.columns]].copy()
    diff = compare_dataframes(old_compare, new_compare, key_columns)
    if diff["updated_count"] == 0:
        return counts

    old_norm = old_compare.fillna("").drop_duplicates(key_columns, keep="last").set_index(key_columns)
    new_norm = new_compare.fillna("").drop_duplicates(key_columns, keep="last").set_index(key_columns)
    common_index = old_norm.index.intersection(new_norm.index)
    if len(common_index) == 0:
        return counts

    old_common = old_norm.loc[common_index].reset_index()
    new_common = new_norm.loc[common_index].reset_index()
    old_committee = _member_committee_text(old_common)
    new_committee = _member_committee_text(new_common)
    counts["committee_change"] = int((
        old_committee.str.strip().ne(new_committee.str.strip())
        & new_committee.str.strip().ne("")
    ).sum())

    old_roles = old_common["JOB_RES_NM"].fillna("").astype(str) if "JOB_RES_NM" in old_common.columns else pd.Series([""] * len(old_common))
    new_roles = new_common["JOB_RES_NM"].fillna("").astype(str) if "JOB_RES_NM" in new_common.columns else pd.Series([""] * len(new_common))
    counts["leadership_appointment"] = int((
        new_roles.map(_is_leadership_role)
        & old_roles.ne(new_roles)
    ).sum())
    counts["total"] = counts["committee_change"] + counts["leadership_appointment"]
    return counts


def render_home_styles():
    st.markdown(
        """
        <style>
        .block-container { max-width: 1720px; }
        .home-dashboard { display: grid; gap: 1rem; color: #152033; }
        .home-top {
            display: flex; align-items: flex-start; justify-content: space-between; gap: 1rem;
            padding: 1.25rem 1.35rem; background: #fff; border: 1px solid #dfe5ef;
            border-radius: 8px; box-shadow: 0 10px 24px rgba(21,32,51,.05);
        }
        .home-top h1 { margin: 0 0 .35rem; font-size: 1.7rem; line-height: 1.25; color: #0c1424; }
        .home-top p { margin: 0; color: #62708a; font-size: .96rem; }
        .home-top-meta { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: .45rem; min-width: 260px; }
        .home-meta-pill, .home-icon-cell {
            display: inline-flex; align-items: center; justify-content: center; min-height: 2rem;
            padding: .3rem .65rem; border: 1px solid #dfe5ef; border-radius: 8px;
            background: #f9fafc; color: #526078; font-size: .8rem; font-weight: 720;
        }
        .home-icon-cell { width: 2rem; padding: 0; font-size: 1rem; }
        .home-summary {
            display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: .65rem;
            padding: .75rem; background: #fff; border: 1px solid #dfe5ef; border-radius: 8px;
            box-shadow: 0 10px 24px rgba(21,32,51,.04);
        }
        .home-summary-item { min-width: 0; padding: .45rem .65rem; border-right: 1px solid #edf1f7; }
        .home-summary-item:last-child { border-right: 0; display: flex; align-items: center; justify-content: center; }
        .home-summary-item span { display: block; color: #62708a; font-size: .78rem; font-weight: 760; }
        .home-summary-item strong { display: block; margin-top: .15rem; color: #0c1424; font-size: 1.38rem; line-height: 1.1; }
        .home-summary-item small { display: block; margin-top: .18rem; color: #8a96aa; font-size: .76rem; }
        .home-source-link { color: #0f3c7b !important; font-size: .84rem; font-weight: 780; }
        .home-main-grid, .home-bottom-grid {
            display: grid; grid-template-columns: minmax(0, 1.45fr) minmax(360px, .55fr);
            gap: 1rem; align-items: stretch;
        }
        .home-panel {
            min-width: 0; padding: 1rem; background: #fff; border: 1px solid #dfe5ef;
            border-radius: 8px; box-shadow: 0 10px 24px rgba(21,32,51,.05);
        }
        .home-panel-head { display: flex; justify-content: space-between; align-items: flex-start; gap: .7rem; margin-bottom: .85rem; }
        .home-panel h2 { margin: 0; font-size: 1.05rem; color: #0c1424; line-height: 1.3; }
        .home-panel p { margin: .18rem 0 0; color: #62708a; font-size: .82rem; }
        .home-filter-group { display: flex; flex-wrap: wrap; gap: .35rem; margin-bottom: .55rem; }
        .home-filter-label { width: 4.8rem; color: #62708a; font-size: .76rem; font-weight: 780; padding-top: .28rem; }
        .home-filter-row { display: flex; flex-wrap: wrap; gap: .35rem; flex: 1; min-width: 0; }
        .home-badge {
            display: inline-flex; align-items: center; min-height: 1.5rem; max-width: 100%;
            padding: .16rem .5rem; border-radius: 6px; border: 1px solid #dde5ef;
            background: #f1f4f8; color: #526078; font-size: .74rem; font-weight: 760; white-space: nowrap;
        }
        .home-badge-navy { color: #0f3c7b; background: #eef4fb; border-color: #cddbed; }
        .home-badge-green { color: #16845b; background: #eaf7f1; border-color: #c8eadc; }
        .home-badge-orange { color: #b7791f; background: #fff5dd; border-color: #f4dda7; }
        .home-badge-red { color: #c74a4a; background: #fff0f0; border-color: #f3d1d1; }
        .home-scope-tabs {
            display: inline-flex; gap: .35rem; padding: .28rem; margin-bottom: .75rem;
            background: #f6f8fb; border: 1px solid #dfe5ef; border-radius: 8px;
        }
        .home-scope-tab {
            display: inline-flex; align-items: center; justify-content: center; min-height: 1.9rem;
            padding: .32rem .7rem; border: 1px solid transparent; border-radius: 6px;
            color: #526078 !important; font-size: .8rem; font-weight: 780; text-decoration: none !important;
        }
        .home-scope-tab-active {
            color: #fff !important; background: #0f3c7b; border-color: #0f3c7b;
        }
        .home-scope-tab-all.home-scope-tab-active {
            background: #152033; border-color: #152033;
        }
        .home-scope-tab-green.home-scope-tab-active {
            background: #16845b; border-color: #16845b;
        }
        .home-month-title {
            display: grid; grid-template-columns: 2.4rem minmax(0, 1fr) 2.4rem;
            align-items: center; min-height: 2.4rem;
            margin-top: .85rem; color: #0c1424; font-size: 1.08rem; font-weight: 820;
        }
        .home-month-title strong { text-align: center; }
        .home-month-nav {
            display: inline-flex; align-items: center; justify-content: center;
            width: 2.05rem; height: 2.05rem; border: 1px solid #dfe5ef; border-radius: 6px;
            color: #526078 !important; background: #fff; text-decoration: none !important;
            font-size: 1rem; font-weight: 820;
        }
        .home-month-nav:hover { color: #0f3c7b !important; border-color: #0f3c7b; background: #eef4fb; }
        .home-month-nav-next { justify-self: end; }
        .home-month-weekdays,
        .home-month-week {
            display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: .4rem;
            min-width: 0;
        }
        .home-month-weekdays { margin-bottom: .4rem; }
        .home-month-weekdays span {
            color: #62708a; font-size: .76rem; font-weight: 780; text-align: center;
        }
        .home-month-grid { display: grid; gap: .4rem; }
        .home-month-day {
            box-sizing: border-box; min-width: 0; max-width: 100%;
            min-height: 112px; padding: .58rem; border: 1px solid #dfe5ef; border-radius: 8px;
            background: #fff; overflow: hidden;
        }
        .home-month-link {
            display: block; min-width: 0; max-width: 100%; overflow: hidden;
            color: inherit !important; text-decoration: none !important;
        }
        .home-month-link:hover .home-month-day {
            border-color: #0f3c7b; box-shadow: 0 10px 20px rgba(15,60,123,.08);
        }
        .home-month-muted { background: #f6f8fb; opacity: .48; }
        .home-month-sunday { background: #fff7fb; border-color: #f5d4e4; }
        .home-month-saturday { background: #f3fbff; border-color: #cfe8f7; }
        .home-month-muted.home-month-sunday,
        .home-month-muted.home-month-saturday { opacity: .54; }
        .home-month-weekdays span:first-child { color: #c74a73; }
        .home-month-weekdays span:last-child { color: #2277a8; }
        .home-month-today { border-color: #0f3c7b; box-shadow: inset 0 0 0 1px #0f3c7b; }
        .home-month-selected { background: #eef4fb; border-color: #0f3c7b; box-shadow: inset 0 0 0 1px #0f3c7b; }
        .home-month-date { display: flex; justify-content: space-between; gap: .35rem; align-items: center; }
        .home-month-date strong { color: #0c1424; font-size: .86rem; }
        .home-month-date span {
            color: #0f3c7b; background: #eef4fb; border: 1px solid #cddbed;
            border-radius: 6px; padding: .08rem .32rem; font-size: .68rem; font-weight: 780;
        }
        .home-month-events {
            display: grid; justify-items: stretch; gap: .22rem;
            box-sizing: border-box;
            width: 100%; min-width: 0; max-width: 100%; overflow: hidden;
            margin: .48rem 0 0 !important; padding: 0 !important; list-style: none !important;
        }
        .home-month-events li {
            display: flex; align-items: center; justify-content: flex-start; gap: .16rem;
            box-sizing: border-box; justify-self: stretch;
            width: 100%; min-width: 0; max-width: 100%;
            margin: 0 !important; padding: 0 !important; list-style: none !important;
            color: #152033; font-size: .64rem; line-height: 1.25; overflow: hidden;
        }
        .home-month-events li span:last-child {
            display: block; flex: 1 1 auto; min-width: 0; max-width: 100%;
            overflow: hidden; text-overflow: clip; white-space: nowrap;
        }
        .home-calendar-kind {
            display: inline-flex; align-items: center; justify-content: center;
            flex: 0 0 .86rem; width: .86rem; height: .86rem; border-radius: 4px;
            color: #fff; font-size: .56rem; font-weight: 820;
        }
        .home-calendar-kind-navy { background: #0f3c7b; }
        .home-calendar-kind-green { background: #16845b; }
        }
        .home-month-day small {
            display: block; margin-top: .28rem; color: #62708a; font-size: .7rem; font-weight: 760;
        }
        .home-empty { padding: .95rem; color: #62708a; background: #fff; border: 1px dashed #c9d3e2; border-radius: 8px; font-size: .86rem; }
        .home-schedule-list { display: grid; gap: .55rem; }
        .home-schedule-panel {
            height: 820px; max-height: 820px;
            display: flex; flex-direction: column; overflow: hidden;
        }
        .home-schedule-panel .home-panel-head { flex: 0 0 auto; }
        .home-schedule-category-list {
            flex: 1 1 auto;
            min-height: 0; overflow-y: auto; padding-right: .18rem;
            display: grid; gap: .6rem;
        }
        .home-schedule-category {
            border: 1px solid #dfe5ef; border-radius: 8px; background: #fff;
            overflow: visible;
        }
        .home-schedule-category-head {
            display: flex; align-items: center; justify-content: space-between; gap: .5rem;
            padding: .56rem .7rem; background: #f9fafc; border-bottom: 1px solid #edf1f7;
        }
        .home-schedule-category-head strong { color: #0c1424; font-size: .9rem; }
        .home-schedule-category-head span { color: #62708a; font-size: .76rem; font-weight: 780; }
        .home-schedule-more {
            display: flex; flex-direction: column;
            padding: .35rem .7rem .62rem; border-top: 1px solid #edf1f7;
        }
        .home-schedule-preview { padding: 0 .7rem .28rem; }
        .home-schedule-more summary {
            display: flex; align-items: center; justify-content: center; min-height: 1.9rem;
            cursor: pointer; color: #0f3c7b; background: #eef4fb; border: 1px solid #cddbed;
            border-radius: 6px; font-size: 0; font-weight: 820; list-style: none; order: 2;
        }
        .home-schedule-more summary::before { content: attr(data-more-label); font-size: .78rem; }
        .home-schedule-more[open] summary::before { content: attr(data-collapse-label); }
        .home-schedule-more summary::-webkit-details-marker { display: none; }
        .home-schedule-more[open] summary { margin-top: .4rem; }
        .home-schedule-more .home-schedule-list { order: 1; }
        .home-selected-date {
            display: inline-flex; align-items: center; min-height: 1.7rem; margin-bottom: .45rem;
            padding: .18rem .55rem; color: #0f3c7b; background: #eef4fb; border: 1px solid #cddbed;
            border-radius: 6px; font-size: .78rem; font-weight: 780;
        }
        .home-schedule-item {
            display: grid; grid-template-columns: 3.55rem minmax(0, 1fr); gap: .55rem;
            padding: .46rem 0; border-bottom: 1px solid #edf1f7;
        }
        .home-schedule-item:last-child { border-bottom: 0; }
        .home-time { color: #0c1424; font-size: .8rem; font-weight: 820; }
        .home-schedule-stack { display: grid; gap: .48rem; }
        .home-schedule-entry { min-width: 0; }
        .home-schedule-entry + .home-schedule-entry { padding-top: .48rem; border-top: 1px solid #edf1f7; }
        .home-schedule-body strong { display: block; color: #152033; font-size: .84rem; line-height: 1.28; }
        .home-schedule-body small { display: block; margin-top: .12rem; color: #62708a; font-size: .72rem; line-height: 1.25; }
        .home-radar-card {
            padding: .9rem; margin-bottom: .7rem; border: 1px solid #dfe5ef; border-radius: 8px;
            background: #fff; box-shadow: 0 8px 18px rgba(21,32,51,.04);
        }
        .home-radar-card:last-child { margin-bottom: 0; }
        .home-radar-card h3 { margin: 0 0 .65rem; color: #0c1424; font-size: .96rem; }
        .home-personnel-group { display: grid; gap: .45rem; margin-top: .65rem; }
        .home-personnel-group:first-of-type { margin-top: 0; }
        .home-personnel-group > strong { color: #152033; font-size: .82rem; }
        .home-personnel-dept-list { display: grid; gap: .5rem; }
        .home-personnel-dept {
            border: 1px solid #edf1f7; border-radius: 8px; background: #f9fafc; overflow: hidden;
        }
        .home-personnel-dept-head {
            display: flex; align-items: center; justify-content: space-between; gap: .5rem;
            padding: .55rem .65rem;
        }
        .home-personnel-dept-head strong { color: #0c1424; font-size: .84rem; }
        .home-personnel-dept-head span { color: #526078; font-size: .78rem; font-weight: 820; }
        .home-personnel-list {
            display: grid; gap: .42rem; margin: 0 !important; padding: .05rem .65rem .65rem 1.25rem !important;
        }
        .home-personnel-item { color: #152033; font-size: .78rem; line-height: 1.3; }
        .home-personnel-item strong { display: block; font-size: .78rem; }
        .home-personnel-item small { display: block; margin-top: .08rem; color: #62708a; font-size: .72rem; line-height: 1.28; }
        .home-count-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: .45rem; }
        .home-count { min-width: 0; padding: .55rem; background: #f9fafc; border: 1px solid #edf1f7; border-radius: 8px; }
        .home-count span { display: block; color: #62708a; font-size: .75rem; font-weight: 760; }
        .home-count strong { display: block; margin-top: .12rem; color: #0c1424; font-size: 1.05rem; }
        .home-tag-row { display: flex; flex-wrap: wrap; gap: .35rem; margin-top: .7rem; }
        .home-source-grid { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: .65rem; }
        .home-source-card { min-width: 0; padding: .75rem; background: #fff; border: 1px solid #dfe5ef; border-radius: 8px; }
        .home-source-card strong { display: block; color: #0c1424; font-size: .86rem; }
        .home-source-card span { display: block; margin-top: .35rem; color: #62708a; font-size: .76rem; }
        @media (max-width: 1100px) {
            .home-summary, .home-source-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
            .home-main-grid, .home-bottom-grid { grid-template-columns: 1fr; }
            .home-top { flex-direction: column; }
            .home-top-meta { justify-content: flex-start; min-width: 0; }
        }
        @media (max-width: 640px) {
            .home-summary, .home-source-grid, .home-count-grid { grid-template-columns: 1fr; }
            .home-summary-item { border-right: 0; border-bottom: 1px solid #edf1f7; }
            .home-summary-item:last-child { border-bottom: 0; justify-content: flex-start; }
            .home-schedule-item { grid-template-columns: 1fr; gap: .25rem; }
            .home-month-day { min-height: 74px; padding: .42rem; }
            .home-month-events li,
            .home-month-day small { display: none; }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def summarize_data(schedule_df, bills_df, personnel_df, members_df, update_log):
    today_schedule = _today_rows(schedule_df, "date_parsed", "date")
    today_bills = _today_rows(bills_df, "propose_date", "date", "updated_at")
    today_dashboard = build_today_dashboard_data(_today())
    government_personnel_summary = today_dashboard.get("government_radar", {}).get("personnel", {})
    government_personnel_total = sum(
        int((government_personnel_summary.get(department, {}) or {}).get("count", 0) or 0)
        for department in GOVERNMENT_PERSONNEL_DEPARTMENTS
    )
    member_personnel = summarize_member_personnel_changes(members_df, update_log)
    staff_personnel = summarize_staff_personnel_events(load_dashboard_staff_events())
    assembly_personnel_total = member_personnel["total"] + staff_personnel["total"]

    assembly_schedule_count = 0
    government_schedule_count = 0
    if not today_schedule.empty and "category" in today_schedule.columns:
        kinds = today_schedule["category"].apply(_schedule_kind)
        assembly_schedule_count = int(kinds.eq("assembly").sum())
        government_schedule_count = int(kinds.eq("government").sum())
    else:
        assembly_schedule_count = _count_rows(today_schedule)

    return {
        "today_schedule": today_schedule,
        "today_bills": today_bills,
        "today_personnel": pd.DataFrame(),
        "government_radar": today_dashboard.get("government_radar", {}),
        "member_personnel": member_personnel,
        "staff_personnel": staff_personnel,
        "schedule_total": _count_rows(today_schedule),
        "assembly_schedule": assembly_schedule_count,
        "government_schedule": government_schedule_count,
        "personnel_total": assembly_personnel_total + government_personnel_total,
        "assembly_personnel": assembly_personnel_total,
        "government_personnel": government_personnel_total,
        "policy_total": _count_rows(today_bills),
        "assembly_policy": _count_rows(today_bills),
        "government_policy": 0,
    }


def render_header(update_log):
    latest_values = [
        item.get("last_updated")
        for item in update_log.values()
        if isinstance(item, dict) and item.get("last_updated")
    ]
    latest_update = max(latest_values) if latest_values else "확인 전"
    st.markdown(
        _compact_html(f"""
        <div class="home-top">
            <div>
                <h1>안녕하세요, GR팀님!</h1>
                <p>오늘 {_today_text()} 기준 국회·정부 주요 일정과 변동사항을 확인하세요.</p>
            </div>
            <div class="home-top-meta">
                <span class="home-meta-pill">최종 업데이트 {_safe_text(latest_update)}</span>
                <span class="home-meta-pill">오늘 {_today_text()}</span>
                <span class="home-icon-cell" title="알림">!</span>
                <span class="home-icon-cell" title="사용자">U</span>
            </div>
        </div>
        """),
        unsafe_allow_html=True,
    )


def render_summary_bar(summary):
    html = _compact_html(f"""
    <div class="home-summary">
        {_metric_bar_item("오늘 일정", summary["schedule_total"], summary["assembly_schedule"], summary["government_schedule"])}
        {_metric_bar_item("오늘 인사 변동", summary["personnel_total"], summary["assembly_personnel"], summary["government_personnel"])}
        {_metric_bar_item("오늘 입법·정책", summary["policy_total"], summary["assembly_policy"], summary["government_policy"])}
        <div class="home-summary-item"><a class="home-source-link" href="#data-sources">데이터 출처 보기</a></div>
    </div>
    """)
    st.markdown(html, unsafe_allow_html=True)


def render_month_calendar(schedule_df, scope, selected_date):
    month_start = selected_date.replace(day=1)
    prev_month = _add_months(month_start, -1)
    next_month = _add_months(month_start, 1)
    month_df = _scope_rows(_month_rows(schedule_df, month_start), scope)
    grouped = {}
    if not month_df.empty:
        for day_value, day_df in month_df.groupby("_dashboard_date"):
            grouped[day_value] = day_df.sort_values("time") if "time" in day_df.columns else day_df

    weekday_header = "".join(f"<span>{day}</span>" for day in ["일", "월", "화", "수", "목", "금", "토"])
    weeks = []
    for week in calendar.Calendar(firstweekday=6).monthdatescalendar(month_start.year, month_start.month):
        days = []
        for day_value in week:
            day_df = grouped.get(day_value, pd.DataFrame())
            classes = ["home-month-day"]
            if day_value.weekday() == 6:
                classes.append("home-month-sunday")
            if day_value.weekday() == 5:
                classes.append("home-month-saturday")
            if day_value.month != month_start.month:
                classes.append("home-month-muted")
            if day_value == _today():
                classes.append("home-month-today")
            if day_value == selected_date:
                classes.append("home-month-selected")

            event_html = ""
            if not day_df.empty:
                chips = _calendar_summary_chips(day_df, scope)
                event_html = f'<ul class="home-month-events">{chips}</ul>'

            day_href = f"?schedule_scope={scope}&schedule_date={day_value.isoformat()}"
            days.append(
                _compact_html(
                    f"""
                    <a class="home-month-link" href="{day_href}">
                        <div class="{' '.join(classes)}">
                            <div class="home-month-date">
                                <strong>{day_value.day}</strong>
                                {f"<span>{len(day_df)}건</span>" if not day_df.empty else ""}
                            </div>
                            {event_html}
                        </div>
                    </a>
                    """
                )
            )
        weeks.append('<div class="home-month-week">' + "".join(days) + "</div>")

    empty_hint = _empty("이번 달에 표시할 일정이 없습니다.") if month_df.empty else ""
    return _compact_html(
        f"""
        <div class="home-month-title">
            <a class="home-month-nav" href="?schedule_scope={scope}&schedule_date={prev_month.isoformat()}" title="이전 월">‹</a>
            <strong>{month_start.year}.{month_start.month:02d}</strong>
            <a class="home-month-nav home-month-nav-next" href="?schedule_scope={scope}&schedule_date={next_month.isoformat()}" title="다음 월">›</a>
        </div>
        <div class="home-month-weekdays">{weekday_header}</div>
        <div class="home-month-grid">{"".join(weeks)}</div>
        {empty_hint}
        """
    )


def render_calendar_panel(schedule_df, scope, selected_date):
    all_class = "home-scope-tab home-scope-tab-all home-scope-tab-active" if scope == "all" else "home-scope-tab home-scope-tab-all"
    assembly_class = "home-scope-tab home-scope-tab-active" if scope == "assembly" else "home-scope-tab"
    government_class = (
        "home-scope-tab home-scope-tab-green home-scope-tab-active"
        if scope == "government"
        else "home-scope-tab home-scope-tab-green"
    )
    scope_tabs = _compact_html(
        f"""
        <div class="home-scope-tabs">
            <a class="{all_class}" href="?schedule_scope=all&schedule_date={selected_date.isoformat()}">통합</a>
            <a class="{assembly_class}" href="?schedule_scope=assembly&schedule_date={selected_date.isoformat()}">국회</a>
            <a class="{government_class}" href="?schedule_scope=government&schedule_date={selected_date.isoformat()}">정부</a>
        </div>
        """
    )
    body = scope_tabs + render_month_calendar(schedule_df, scope, selected_date)
    st.markdown(_panel("통합 캘린더", body), unsafe_allow_html=True)


def _schedule_rows_html(rows_df, category_label):
    if rows_df.empty:
        return ""

    rows = []
    for time_value, group_df in rows_df.groupby(rows_df["time"].astype(str).str.strip(), sort=False):
        entries = []
        for _, row in group_df.iterrows():
            entries.append(
                f"""
                <div class="home-schedule-entry">
                    <strong>{_safe_text(row.get("title"), "제목 없음")}</strong>
                    <small>{_safe_text(row.get("location") or row.get("host") or row.get("committee"), "장소/기관 미정")}</small>
                </div>
                """
            )
        rows.append(
            f"""
            <div class="home-schedule-item">
                <div class="home-time">{_safe_text(time_value, "시간 미정")}</div>
                <div class="home-schedule-body home-schedule-stack">{"".join(entries)}</div>
            </div>
            """
        )
    return '<div class="home-schedule-list">' + "".join(rows) + "</div>"


def render_today_schedule_panel(schedule_rows, selected_date):
    date_label = selected_date.strftime("%Y.%m.%d")
    if schedule_rows.empty:
        empty_message = "오늘 표시할 일정이 없습니다." if selected_date == _today() else "선택한 날짜에 표시할 일정이 없습니다."
        body = _empty(empty_message)
    else:
        display_rows = schedule_rows.copy()
        if "time" in display_rows.columns:
            display_rows = _sort_schedule_rows(display_rows)
        else:
            display_rows["time"] = "시간 미정"
            display_rows = _sort_schedule_rows(display_rows)

        category_series = (
            display_rows["category"]
            if "category" in display_rows.columns
            else pd.Series([""] * len(display_rows), index=display_rows.index)
        )
        display_rows["_category_label"] = category_series.apply(_calendar_category_label)
        category_order = ["본회의", "상임위", "의원실 행사", "기자회견", "정부", "기타"]
        sections = []
        for category_label in category_order:
            category_df = display_rows[display_rows["_category_label"].eq(category_label)].copy()
            if category_df.empty:
                continue

            preview_df = category_df.head(3)
            more_df = category_df.iloc[3:]
            preview_html = _schedule_rows_html(preview_df, category_label)
            more_html = ""
            if not more_df.empty:
                more_html = _compact_html(
                    f"""
                    <details class="home-schedule-more">
                        <summary data-more-label="더보기 ({len(more_df):,}건)" data-collapse-label="접기">더보기 ({len(more_df):,}건)</summary>
                        {_schedule_rows_html(more_df, category_label)}
                    </details>
                    """
                )

            sections.append(
                _compact_html(
                    f"""
                    <section class="home-schedule-category">
                        <div class="home-schedule-category-head">
                            <strong>{_safe_text(category_label)}</strong>
                            <span>{len(category_df):,}건</span>
                        </div>
                        <div class="home-schedule-preview">{preview_html}</div>
                        {more_html}
                    </section>
                    """
                )
            )
        body = '<div class="home-schedule-category-list">' + "".join(sections) + "</div>"

    st.markdown(
        _compact_html(
            f"""
            <section class="home-panel home-schedule-panel">
                <div class="home-panel-head">
                    <div><h2>{_safe_text(f"{date_label} 일정")}</h2></div>
                </div>
                {body}
            </section>
            """
        ),
        unsafe_allow_html=True,
    )


def _count_block(label, value=0):
    return f'<div class="home-count"><span>{_safe_text(label)}</span><strong>{int(value):,}건</strong></div>'


def _personnel_item_html(item):
    name = _safe_text(item.get("name"), "-")
    role = _safe_text(item.get("role"), "-")
    change_type = _safe_text(item.get("change_type"), "-")
    subtext = item.get("affiliation") or item.get("detail") or item.get("effective_date") or ""
    return _compact_html(f"""
    <li class="home-personnel-item">
        <strong>{name} / {role} / {change_type}</strong>
        {f"<small>{_safe_text(subtext)}</small>" if str(subtext or "").strip() else ""}
    </li>
    """)


def _government_personnel_department_html(department, data):
    count = int((data or {}).get("count", 0) or 0)
    items = (data or {}).get("items", []) or []
    item_html = "".join(_personnel_item_html(item) for item in items)
    return _compact_html(f"""
    <section class="home-personnel-dept">
        <div class="home-personnel-dept-head">
            <strong>{_safe_text(department)}</strong>
            <span>{count:,}건</span>
        </div>
        {f'<ul class="home-personnel-list">{item_html}</ul>' if item_html else ""}
    </section>
    """)


def render_assembly_radar(summary):
    member_personnel = summary.get("member_personnel", {})
    staff_personnel = summary.get("staff_personnel", {})
    has_personnel = int(member_personnel.get("total", 0) or 0) + int(staff_personnel.get("total", 0) or 0) > 0
    personnel_counts = f"""
        <div class="home-personnel-group">
            <strong>국회의원</strong>
            <div class="home-count-grid">
                {_count_block("상임위 변경", member_personnel.get("committee_change", 0))}
                {_count_block("위원장/간사 선임", member_personnel.get("leadership_appointment", 0))}
            </div>
        </div>
        <div class="home-personnel-group">
            <strong>보좌진</strong>
            <div class="home-count-grid">
                {_count_block("신규", staff_personnel.get("new", 0))}
                {_count_block("이동", staff_personnel.get("move", 0))}
                {_count_block("퇴직", staff_personnel.get("exit", 0))}
            </div>
        </div>
    """
    personnel_body = f"""
    <div class="home-radar-card">
        <h3>인사 변동</h3>
        {_empty("오늘 인사 변동 없음") if not has_personnel else ""}
        {personnel_counts}
    </div>
    """
    bill_body = f"""
    <div class="home-radar-card">
        <h3>입법 동향</h3>
        <div class="home-count-grid">
            {_count_block("오늘 신규 발의", summary["assembly_policy"])}
            {_count_block("유관 법안")}
            {_count_block("상태 변경")}
        </div>
        <div class="home-tag-row">{"".join(_badge(tag, "navy") for tag in RELATED_TAGS)}</div>
    </div>
    """
    st.markdown(_panel("국회 레이더", personnel_body + bill_body), unsafe_allow_html=True)


def render_government_radar(summary):
    government_personnel = summary.get("government_radar", {}).get("personnel", {})
    government_personnel_total = sum(
        int((government_personnel.get(department, {}) or {}).get("count", 0) or 0)
        for department in GOVERNMENT_PERSONNEL_DEPARTMENTS
    )
    government_personnel_body = "".join(
        _government_personnel_department_html(department, government_personnel.get(department, {}))
        for department in GOVERNMENT_PERSONNEL_DEPARTMENTS
    )
    personnel_body = f"""
    <div class="home-radar-card">
        <h3>정부 인사</h3>
        {_empty("오늘 정부 인사 변동 없음") if government_personnel_total == 0 else ""}
        <div class="home-personnel-dept-list">{government_personnel_body}</div>
    </div>
    """
    policy_body = f"""
    <div class="home-radar-card">
        <h3>정책·보도자료</h3>
        <div class="home-count-grid">
            {_count_block("보도자료")}
            {_count_block("정책 발표")}
            {_count_block("행정예고")}
            {_count_block("입법예고")}
        </div>
    </div>
    """
    st.markdown(_panel("정부 레이더", personnel_body + policy_body), unsafe_allow_html=True)


def render_source_status(update_log):
    cards = []
    for label, key in SOURCE_STATUS_ITEMS:
        item = update_log.get(key, {}) if isinstance(update_log, dict) else {}
        updated_at = item.get("last_updated") if isinstance(item, dict) else ""
        status = item.get("status") if isinstance(item, dict) else ""
        status_label = "확인 전"
        tone = "gray"
        if status == "success":
            status_label = "정상"
            tone = "green"
        elif status == "failed":
            status_label = "데이터 없음"
            tone = "red"
        cards.append(
            f"""
            <div class="home-source-card">
                <strong>{_safe_text(label)}</strong>
                <span>업데이트: {_safe_text(updated_at, "확인 전")}</span>
                <span>{_badge(status_label, tone)}</span>
            </div>
            """
        )
    body = '<div class="home-source-grid">' + "".join(cards) + "</div>"
    st.markdown('<div id="data-sources"></div>', unsafe_allow_html=True)
    st.markdown(_panel("데이터 출처 현황", body), unsafe_allow_html=True)


def render_home_dashboard():
    render_home_styles()
    schedule_df = _safe_df(load_schedule)
    bills_df = _safe_df(load_bills_data)
    personnel_df = _safe_df(load_government_personnel_current)
    members_df = _safe_df(load_members)
    try:
        update_log = load_update_log()
    except Exception:
        update_log = {}

    summary = summarize_data(schedule_df, bills_df, personnel_df, members_df, update_log)
    selected_scope = _selected_scope()
    selected_date = _selected_date()
    selected_schedule = _scope_rows(_rows_for_date(schedule_df, selected_date), selected_scope)

    st.markdown('<main class="home-dashboard">', unsafe_allow_html=True)
    render_header(update_log)
    render_summary_bar(summary)

    left, right = st.columns([1.45, 0.55], gap="medium")
    with left:
        render_calendar_panel(schedule_df, selected_scope, selected_date)
    with right:
        render_today_schedule_panel(selected_schedule, selected_date)

    radar_left, radar_right = st.columns([1.45, 0.55], gap="medium")
    with radar_left:
        render_assembly_radar(summary)
    with radar_right:
        render_government_radar(summary)

    render_source_status(update_log)
    st.markdown("</main>", unsafe_allow_html=True)


render_home_dashboard()
