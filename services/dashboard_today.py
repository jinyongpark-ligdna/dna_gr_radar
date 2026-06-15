from __future__ import annotations

from datetime import date

import pandas as pd

from services.data_loader import (
    load_government_personnel_events,
    load_personnel_data,
)


GOVERNMENT_PERSONNEL_DEPARTMENTS = ["국방부", "방사청", "산업부", "외교부", "기재부", "기타"]
GOVERNMENT_PERSONNEL_DATE_COLUMNS = [
    "effective_date",
    "date",
    "published_date",
    "created_at",
    "appointment_date",
    "updated_at",
]
GOVERNMENT_PERSONNEL_TEXT_COLUMNS = [
    "department",
    "organization",
    "org_name",
    "ministry",
    "agency",
    "source_title",
    "title",
    "new_department",
    "previous_department",
]


def _empty_government_personnel_summary() -> dict[str, dict[str, object]]:
    return {
        department: {"count": 0, "items": []}
        for department in GOVERNMENT_PERSONNEL_DEPARTMENTS
    }


def _safe_text(value: object) -> str:
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def _series(df: pd.DataFrame, column: str) -> pd.Series:
    if isinstance(df, pd.DataFrame) and column in df.columns:
        return df[column].fillna("").astype(str)
    return pd.Series([""] * len(df), index=df.index if isinstance(df, pd.DataFrame) else None, dtype=str)


def _first_non_empty(row: pd.Series, columns: list[str]) -> str:
    for column in columns:
        value = _safe_text(row.get(column, ""))
        if value:
            return value
    return ""


def _date_series(df: pd.DataFrame) -> pd.Series:
    if df is None or df.empty:
        return pd.Series(dtype=object)

    parsed = pd.Series([pd.NaT] * len(df), index=df.index)
    for column in GOVERNMENT_PERSONNEL_DATE_COLUMNS:
        if column not in df.columns:
            continue
        values = _series(df, column).str.strip()
        column_dates = pd.to_datetime(values, errors="coerce")
        parsed = parsed.fillna(column_dates)
    return parsed.dt.date


def _load_government_personnel_for_dashboard() -> pd.DataFrame:
    try:
        events_df = load_government_personnel_events()
    except Exception:
        events_df = pd.DataFrame()
    if isinstance(events_df, pd.DataFrame) and not events_df.empty:
        return events_df.fillna("")

    try:
        fallback_df = load_personnel_data()
    except Exception:
        fallback_df = pd.DataFrame()
    return fallback_df.fillna("") if isinstance(fallback_df, pd.DataFrame) else pd.DataFrame()


def _department_bucket(row: pd.Series) -> str:
    text = " ".join(
        _safe_text(row.get(column, ""))
        for column in GOVERNMENT_PERSONNEL_TEXT_COLUMNS
    )
    if "국방부" in text:
        return "국방부"
    if "방위사업청" in text or "방사청" in text:
        return "방사청"
    if "산업통상자원부" in text or "산업부" in text:
        return "산업부"
    if "외교부" in text:
        return "외교부"
    if "기획재정부" in text or "기재부" in text:
        return "기재부"
    return "기타"


def _government_personnel_item(row: pd.Series) -> dict[str, str]:
    name = _first_non_empty(row, ["person_name", "name"])
    role = _first_non_empty(row, ["position", "new_position", "grade", "new_grade"])
    change_type = _first_non_empty(row, ["change_type", "personnel_type"])
    affiliation = _first_non_empty(row, ["department", "organization", "new_department", "agency", "ministry"])
    detail = _first_non_empty(row, ["appointment_detail", "raw_summary", "content", "raw_appointment_text"])
    effective_date = _first_non_empty(row, ["effective_date", "appointment_date", "published_date", "date"])
    return {
        "name": name,
        "role": role,
        "change_type": change_type,
        "affiliation": affiliation,
        "detail": detail,
        "effective_date": effective_date,
    }


def build_government_personnel_summary(today: date | None = None) -> dict[str, dict[str, object]]:
    summary = _empty_government_personnel_summary()
    target_date = today or date.today()
    personnel_df = _load_government_personnel_for_dashboard()
    if personnel_df.empty:
        return summary

    personnel_df = personnel_df.copy().fillna("")
    personnel_df["_dashboard_date"] = _date_series(personnel_df)
    if personnel_df["_dashboard_date"].isna().all():
        return summary

    today_df = personnel_df[personnel_df["_dashboard_date"].eq(target_date)].copy()
    if today_df.empty:
        return summary

    today_df["_department_bucket"] = today_df.apply(_department_bucket, axis=1)
    for department in GOVERNMENT_PERSONNEL_DEPARTMENTS:
        rows = today_df[today_df["_department_bucket"].eq(department)].copy()
        summary[department]["count"] = int(len(rows))
        summary[department]["items"] = [
            _government_personnel_item(row)
            for _, row in rows.head(5).iterrows()
        ]
    return summary


def build_today_dashboard_data(today: date | None = None) -> dict[str, object]:
    return {
        "government_radar": {
            "personnel": build_government_personnel_summary(today),
        },
    }
