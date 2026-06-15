import re
from pathlib import Path

import pandas as pd
import streamlit as st


DATA_DIR = Path("data")
MEMBERS_FILE = DATA_DIR / "members_current.csv"
COMMITTEES_FILE = DATA_DIR / "committees_current.csv"
STAFF_FILE = DATA_DIR / "staff_master.csv"
SCHEDULE_FILE = DATA_DIR / "schedule.csv"
SCHEDULE_SUMMARY_FILE = DATA_DIR / "schedule_summary.csv"
BILLS_FILE = DATA_DIR / "bills_current.csv"
NEWS_KEYWORDS_FILE = DATA_DIR / "news_keywords_current.csv"
PERSONNEL_FILE = DATA_DIR / "government_personnel_current.csv"
PERSONNEL_EVENTS_FILE = DATA_DIR / "government_personnel_events.csv"
PERSONNEL_CURRENT_COLUMNS = [
    "record_id",
    "published_date",
    "title",
    "organization",
    "law_name",
    "personnel_type",
    "change_type",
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
    "effective_date",
    "content",
    "detail_url",
    "original_url",
    "updated_at",
    "parse_status",
]
PERSONNEL_COMPATIBILITY_COLUMNS = [
    "title",
    "organization",
    "law_name",
    "personnel_type",
    "change_type",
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
    "effective_date",
    "content",
    "published_date",
    "detail_url",
    "original_url",
    "parse_status",
]
PERSONNEL_EVENT_KEEP_COLUMNS = [
    "event_id",
    "source_record_id",
    "source_title",
    "source_url",
    "appointment_date",
    "person_name",
    "person_name_hanja",
    "previous_org_full",
    "previous_agency",
    "previous_department_1",
    "previous_department_2",
    "previous_department_3",
    "previous_department_4",
    "previous_position",
    "previous_grade",
    "previous_grade_level",
    "new_org_full",
    "new_agency",
    "new_department_1",
    "new_department_2",
    "new_department_3",
    "new_department_4",
    "new_position",
    "new_grade",
    "new_grade_level",
    "change_tags",
    "raw_text",
    "raw_summary",
    "confidence",
    "confidence_label",
    "needs_source_review",
]
SCHEDULE_COLUMNS = [
    "key",
    "category",
    "date",
    "time",
    "title",
    "committee",
    "host",
    "location",
    "agenda",
    "url",
    "source",
    "updated_at",
    "host_member_names",
    "host_member_ids",
    "host_members_json",
    "poster_url",
]
SAMPLE_SCHEDULE_TITLES = {
    "제22대 국회 본회의",
}


def clean_name(value):
    value = str(value).strip()
    value = re.sub(r"\s*\(.*?\)", "", value)
    return value.strip()


@st.cache_data(ttl=60 * 60 * 24)
def load_members():
    df = pd.read_csv(MEMBERS_FILE, encoding="utf-8-sig").fillna("")

    required_cols = [
        "HG_NM", "POLY_NM", "ORIG_NM",
        "CMIT_NM", "CMITS",
        "REELE_GBN_NM", "JOB_RES_NM",
        "TEL_NO", "E_MAIL", "HOMEPAGE",
        "STAFF", "SECRETARY", "SECRETARY2",
        "MEM_TITLE", "ASSEM_ADDR", "NAAS_PIC",
        "MONA_CD",
    ]

    for col in required_cols:
        if col not in df.columns:
            df[col] = ""

    df["HG_NM_CLEAN"] = df["HG_NM"].apply(clean_name)
    return df


@st.cache_data(ttl=60 * 60 * 24)
def load_committees():
    cdf = pd.read_csv(COMMITTEES_FILE, encoding="utf-8-sig").fillna("")

    cdf = cdf[
        cdf["CMT_DIV_CD"].astype(str).str.replace(".0", "", regex=False) == "1"
    ]

    committee_list = (
        cdf["COMMITTEE_NAME"]
        .astype(str)
        .str.strip()
        .loc[lambda s: s != ""]
        .drop_duplicates()
        .tolist()
    )

    return cdf, ["전체"] + committee_list


@st.cache_data(ttl=60 * 60 * 12)
def load_staff():
    df = pd.read_csv(STAFF_FILE, encoding="utf-8-sig").fillna("")

    required_cols = [
        "staff_name", "position", "member_name",
        "party", "district", "committee", "MONA_CD",
    ]

    for col in required_cols:
        if col not in df.columns:
            df[col] = ""

    return df


@st.cache_data(ttl=60 * 60 * 6)
def load_schedule():
    source_file = SCHEDULE_SUMMARY_FILE if SCHEDULE_SUMMARY_FILE.exists() else SCHEDULE_FILE
    if not source_file.exists():
        return pd.DataFrame(columns=SCHEDULE_COLUMNS + ["date_parsed"])

    try:
        df = pd.read_csv(source_file, encoding="utf-8-sig").fillna("")
    except pd.errors.EmptyDataError:
        return pd.DataFrame(columns=SCHEDULE_COLUMNS + ["date_parsed"])

    if "related_members" in df.columns and "host_member_names" not in df.columns:
        df["host_member_names"] = df["related_members"]
    if "memo" in df.columns and "agenda" not in df.columns:
        df["agenda"] = df["memo"]
    if "key" not in df.columns:
        def _legacy_series(column):
            if column in df.columns:
                return df[column].astype(str)
            return pd.Series([""] * len(df), index=df.index)

        df["key"] = (
            _legacy_series("date")
            + "|"
            + _legacy_series("time")
            + "|"
            + _legacy_series("title")
            + "|"
            + _legacy_series("location")
        )
    if "poster_url" not in df.columns:
        df["poster_url"] = ""

    for col in SCHEDULE_COLUMNS:
        if col not in df.columns:
            df[col] = ""

    df = df[SCHEDULE_COLUMNS].copy()
    df["category"] = df["category"].astype(str).replace(
        {
            "의원실 세미나": "의원실 행사",
            "의원실 행사": "의원실 행사",
            "기타 정치 일정": "기타",
            "본회의": "본회의",
            "상임위": "상임위",
            "기타": "기타",
        }
    )
    sample_mask = (
        df["date"].astype(str).eq("2026-06-01")
        & df["title"].astype(str).isin(SAMPLE_SCHEDULE_TITLES)
    )
    df = df[~sample_mask].copy()
    df["date_parsed"] = pd.to_datetime(df["date"], errors="coerce").dt.date
    return df


@st.cache_data(ttl=60 * 60 * 12)
def load_bills_data():
    if not BILLS_FILE.exists():
        return pd.DataFrame()
    try:
        return pd.read_csv(BILLS_FILE, encoding="utf-8-sig").fillna("")
    except pd.errors.EmptyDataError:
        return pd.DataFrame()


@st.cache_data(ttl=60 * 60 * 3)
def load_news_keywords_data():
    if not NEWS_KEYWORDS_FILE.exists():
        return pd.DataFrame()
    try:
        return pd.read_csv(NEWS_KEYWORDS_FILE, encoding="utf-8-sig").fillna("")
    except pd.errors.EmptyDataError:
        return pd.DataFrame()


@st.cache_data(ttl=60 * 60 * 6)
def load_government_personnel_current():
    if not PERSONNEL_FILE.exists():
        return pd.DataFrame(columns=PERSONNEL_CURRENT_COLUMNS)
    try:
        df = pd.read_csv(PERSONNEL_FILE, encoding="utf-8-sig").fillna("")
    except (pd.errors.EmptyDataError, UnicodeDecodeError, OSError):
        return pd.DataFrame(columns=PERSONNEL_CURRENT_COLUMNS)

    for col in PERSONNEL_CURRENT_COLUMNS:
        if col not in df.columns:
            df[col] = ""
    df = df[PERSONNEL_CURRENT_COLUMNS].copy()
    return _sort_personnel_df(df, "published_date")


@st.cache_data(ttl=60 * 60 * 6)
def load_government_personnel_events():
    if not PERSONNEL_EVENTS_FILE.exists():
        return pd.DataFrame()
    try:
        df = pd.read_csv(PERSONNEL_EVENTS_FILE, encoding="utf-8-sig").fillna("")
    except (pd.errors.EmptyDataError, UnicodeDecodeError, OSError):
        return pd.DataFrame()

    if df.empty:
        return pd.DataFrame()

    df = df.copy()
    for col in PERSONNEL_EVENT_KEEP_COLUMNS:
        if col not in df.columns:
            df[col] = ""
    for col in PERSONNEL_COMPATIBILITY_COLUMNS:
        if col not in df.columns:
            df[col] = ""

    source_title = _personnel_series(df, "source_title")
    person_name = _personnel_series(df, "person_name")
    personnel_type = _personnel_series(df, "personnel_type")
    generated_title = (person_name + " " + personnel_type).str.strip()
    df["title"] = source_title.where(source_title.str.strip().ne(""), generated_title)

    new_agency = _personnel_series(df, "new_agency")
    previous_agency = _personnel_series(df, "previous_agency")
    df["organization"] = new_agency.where(new_agency.str.strip().ne(""), previous_agency)

    raw_summary = _personnel_series(df, "raw_summary")
    raw_text = _personnel_series(df, "raw_text").str.slice(0, 300)
    df["content"] = raw_summary.where(raw_summary.str.strip().ne(""), raw_text)

    source_url = _personnel_series(df, "source_url")
    df["detail_url"] = source_url
    df["original_url"] = source_url
    df["law_name"] = _personnel_series(df, "law_name") if "law_name" in df.columns else ""
    df["published_date"] = _personnel_series(df, "published_date")
    df["personnel_type"] = personnel_type
    df["change_type"] = personnel_type
    df["person_name"] = person_name
    df["previous_department"] = _personnel_series(df, "previous_org_full")
    df["previous_position"] = _personnel_series(df, "previous_position")
    df["previous_grade"] = _personnel_series(df, "previous_grade")
    df["new_department"] = _personnel_series(df, "new_org_full")
    df["new_position"] = _personnel_series(df, "new_position")
    df["new_grade"] = _personnel_series(df, "new_grade")
    df["department"] = df["new_department"].where(
        _personnel_series(df, "new_org_full").str.strip().ne(""),
        df["previous_department"],
    )
    df["position"] = df["new_position"].where(
        _personnel_series(df, "new_position").str.strip().ne(""),
        df["previous_position"],
    )
    df["grade"] = df["new_grade"].where(
        _personnel_series(df, "new_grade").str.strip().ne(""),
        df["previous_grade"],
    )
    df["change_tags"] = _personnel_series(df, "change_tags")
    df["raw_appointment_text"] = _personnel_series(df, "raw_text")
    df["appointment_detail"] = _personnel_series(df, "appointment_detail").where(
        _personnel_series(df, "appointment_detail").str.strip().ne(""),
        df["content"],
    )
    df["effective_date"] = _personnel_series(df, "appointment_date").where(
        _personnel_series(df, "appointment_date").str.strip().ne(""),
        df["published_date"],
    )
    df["parse_status"] = _personnel_series(df, "parse_status")

    keep_columns = []
    for col in PERSONNEL_COMPATIBILITY_COLUMNS + PERSONNEL_EVENT_KEEP_COLUMNS:
        if col not in keep_columns:
            keep_columns.append(col)
    for col in keep_columns:
        if col not in df.columns:
            df[col] = ""

    df = df[keep_columns].copy()
    return _sort_personnel_df(df, "appointment_date", "published_date")


@st.cache_data(ttl=60 * 60 * 6)
def load_personnel_data():
    current_df = load_government_personnel_current()
    if not current_df.empty:
        return _ensure_personnel_compatibility_columns(current_df)

    events_df = load_government_personnel_events()
    if not events_df.empty:
        return _ensure_personnel_compatibility_columns(events_df)

    return _ensure_personnel_compatibility_columns(pd.DataFrame(columns=PERSONNEL_COMPATIBILITY_COLUMNS))


def _ensure_personnel_compatibility_columns(df):
    normalized = df.copy().fillna("")
    for col in PERSONNEL_COMPATIBILITY_COLUMNS:
        if col not in normalized.columns:
            normalized[col] = ""
    if "new_department" in normalized.columns:
        normalized["department"] = normalized["new_department"].where(
            normalized["new_department"].astype(str).str.strip().ne(""),
            normalized["department"],
        )
    if "new_position" in normalized.columns:
        normalized["position"] = normalized["new_position"].where(
            normalized["new_position"].astype(str).str.strip().ne(""),
            normalized["position"],
        )
    if "new_grade" in normalized.columns:
        normalized["grade"] = normalized["new_grade"].where(
            normalized["new_grade"].astype(str).str.strip().ne(""),
            normalized["grade"],
        )
    if "published_date_parsed" not in normalized.columns:
        normalized["published_date_parsed"] = pd.to_datetime(
            normalized["published_date"],
            errors="coerce",
        ).dt.date
    return normalized


def _personnel_series(df, column):
    if column in df.columns:
        return df[column].astype(str).fillna("")
    return pd.Series([""] * len(df), index=df.index, dtype=str)


def _sort_personnel_df(df, *date_columns):
    sorted_df = df.copy()
    for column in date_columns:
        if column not in sorted_df.columns:
            continue
        parsed = pd.to_datetime(sorted_df[column], errors="coerce")
        if parsed.notna().any():
            sorted_df["_personnel_sort_date"] = parsed
            sorted_df = sorted_df.sort_values("_personnel_sort_date", ascending=False, na_position="last")
            return sorted_df.drop(columns=["_personnel_sort_date"], errors="ignore").reset_index(drop=True)
    return df


def load_members_data():
    return load_members()


def load_staff_data():
    return load_staff()


def load_committees_data():
    return load_committees()


def load_schedule_data():
    return load_schedule()


def count_by_committee(df, committee_name):
    return len(
        df[
            df["CMITS"].astype(str).str.contains(committee_name, regex=False, na=False)
            |
            df["CMIT_NM"].astype(str).str.contains(committee_name, regex=False, na=False)
        ]
    )
