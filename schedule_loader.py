import csv
import hashlib
import json
import os
import shutil
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

import pandas as pd


DATA_DIR = Path(__file__).resolve().parent / "data"
OUTPUT_FILE = DATA_DIR / "schedule_summary.csv"
META_FILE = DATA_DIR / "schedule_meta.json"
DEFAULT_API_BASE_URL = "https://open.assembly.go.kr/portal/openapi"
REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/125.0 Safari/537.36"
    ),
    "Accept": "application/json,text/plain,*/*",
    "Referer": "https://open.assembly.go.kr/",
}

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

API_TASKS = (
    {
        "category": "본회의",
        "code": "nekcaiymatialqlxr",
        "unit_filter": True,
        "source": "국회 본회의 일정",
    },
    {
        "category": "상임위",
        "code": "nrsldhjpaemrmolla",
        "unit_filter": True,
        "source": "국회 위원회 일정",
    },
    {
        "category": "기타",
        "code": "nfcoioopazrwmjrgs",
        "unit_filter": False,
        "source": "국회 행사 일정",
    },
    {
        "category": "기자회견",
        "code": "npbzvuwvasdqldskm",
        "unit_filter": False,
        "source": "국회 기자회견 일정",
        "year_param": "TAKING_DATE",
    },
)

MEMBER_EVENT_KEYWORDS = (
    "의원",
    "국회의원",
    "의원실",
    "토론회",
    "정책토론회",
    "간담회",
    "정책간담회",
    "세미나",
    "정책세미나",
)

SAMPLE_SCHEDULE_TITLES = {"제22대 국회 본회의"}


def _today():
    return date.today()


def _now_text():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _api_key():
    value = os.getenv("ASSEMBLY_API_KEY", "").strip()
    if value:
        return value

    secrets_file = Path(__file__).resolve().parent / ".streamlit" / "secrets.toml"
    if secrets_file.exists():
        try:
            import tomllib

            value = tomllib.loads(secrets_file.read_text(encoding="utf-8")).get("ASSEMBLY_API_KEY", "")
            if str(value).strip():
                return str(value).strip()
        except Exception:
            pass

    try:
        import streamlit as st

        return str(st.secrets.get("ASSEMBLY_API_KEY", "")).strip()
    except Exception:
        return ""


def _api_base_url():
    return os.getenv("ASSEMBLY_API_BASE_URL", DEFAULT_API_BASE_URL).rstrip("/")


def _clean_text(value):
    return str(value or "").strip()


def _compact_date(value):
    value = _clean_text(value)
    if not value:
        return ""

    parsed = pd.to_datetime(value, errors="coerce")
    if pd.notna(parsed):
        return parsed.strftime("%Y%m%d")

    digits = "".join(ch for ch in value if ch.isdigit())
    return digits[:8] if len(digits) >= 8 else ""


def _iso_date(value):
    compact = _compact_date(value)
    if len(compact) != 8:
        return ""
    return f"{compact[:4]}-{compact[4:6]}-{compact[6:8]}"


def _compact_time(value):
    value = _clean_text(value)
    if not value:
        return ""

    parsed = pd.to_datetime(value, errors="coerce")
    if pd.notna(parsed):
        return parsed.strftime("%H%M")

    digits = "".join(ch for ch in value if ch.isdigit())
    if len(digits) == 3:
        return f"0{digits}"
    if len(digits) >= 4:
        return digits[:4]
    return ""


def _display_time(value):
    compact = _compact_time(value)
    if len(compact) == 4:
        return f"{compact[:2]}:{compact[2:]}"
    return _clean_text(value)


def _stable_key(*parts):
    raw = "|".join(_clean_text(part) for part in parts)
    normalized = "".join(ch for ch in raw if ch.isalnum() or "\uac00" <= ch <= "\ud7a3")
    if normalized:
        return normalized[:140]
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _schedule_key(row):
    if isinstance(row, pd.Series):
        getter = row.get
    else:
        getter = row.get
    return _stable_key(
        getter("date", ""),
        getter("time", ""),
        getter("category", ""),
        getter("title", ""),
        getter("location", ""),
    )


def _apply_schedule_keys(df):
    if df.empty:
        return df.reindex(columns=SCHEDULE_COLUMNS)
    keyed_df = df.reindex(columns=SCHEDULE_COLUMNS).fillna("").copy()
    keyed_df["key"] = keyed_df.apply(_schedule_key, axis=1)
    return keyed_df


def _load_members():
    members_file = DATA_DIR / "members_current.csv"
    if not members_file.exists():
        return pd.DataFrame()
    return pd.read_csv(members_file, encoding="utf-8-sig").fillna("")


def _match_members(text, members):
    if members.empty or not text:
        return [], [], "[]"

    matches = []
    for _, member in members.iterrows():
        name = _clean_text(member.get("HG_NM"))
        code = _clean_text(member.get("MONA_CD"))
        if name and name in text:
            matches.append(
                {
                    "name": name,
                    "mona_cd": code,
                    "party": _clean_text(member.get("POLY_NM")),
                    "district": _clean_text(member.get("ORIG_NM")),
                }
            )

    unique = {item["mona_cd"] or item["name"]: item for item in matches}
    values = list(unique.values())
    names = [item["name"] for item in values]
    ids = [item["mona_cd"] for item in values if item["mona_cd"]]
    return names, ids, json.dumps(values, ensure_ascii=False)


def _classify_etc(title, host, agenda):
    text = f"{title} {host} {agenda}"
    if any(keyword in text for keyword in MEMBER_EVENT_KEYWORDS):
        return "의원실 행사"
    return "기타"


def _extract_rows_and_total(payload, code):
    data = json.loads(payload)
    if code not in data or len(data[code]) < 2:
        return [], 0
    head = data[code][0].get("head", []) if isinstance(data[code][0], dict) else []
    total_count = 0
    for item in head:
        if "list_total_count" in item:
            total_count = int(item.get("list_total_count") or 0)
            break
    return data[code][1].get("row", []) or [], total_count


def _request_rows(code, api_key, unit_filter=False, p_size=100, max_pages=30, extra_params=None):
    rows = []
    page = 1

    while True:
        params = {
            "KEY": api_key,
            "Type": "json",
            "pIndex": page,
            "pSize": p_size,
        }
        if unit_filter:
            params["UNIT_CD"] = "100022"
        if extra_params:
            params.update(extra_params)

        url = f"{_api_base_url()}/{code}?{urlencode(params)}"
        try:
            request = urllib.request.Request(url, headers=REQUEST_HEADERS)
            with urlopen(request, timeout=30) as response:
                payload = response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")[:500]
            masked_url = url.replace(api_key, "<KEY>")
            raise RuntimeError(f"{code} API 요청 실패: HTTP {exc.code}. {body}. URL={masked_url}") from exc

        page_rows, total_count = _extract_rows_and_total(payload, code)
        if not page_rows:
            break

        rows.extend(page_rows)
        if len(page_rows) < p_size:
            break
        if total_count and page * p_size >= total_count:
            break
        if page >= max_pages:
            break
        page += 1

    return rows


def _map_row(task, item, members):
    code = task["code"]
    now = _now_text()

    if code == "nekcaiymatialqlxr":
        row_date = _iso_date(item.get("MEETTING_DATE"))
        row_time = _display_time(item.get("MEETTING_TIME"))
        title = _clean_text(item.get("TITLE"))
        committee = _clean_text(item.get("UNIT_NM"))
        agenda = _clean_text(item.get("CONTS"))
        host = "국회사무처"
        location = "국회 본회의장"
        url = _clean_text(item.get("LINK_URL"))
        key = _stable_key(row_date, row_time, item.get("MEETINGSESSION"), item.get("CHA"), title)
        category = "본회의"
    elif code == "nrsldhjpaemrmolla":
        row_date = _iso_date(item.get("MEETING_DATE"))
        row_time = _display_time(item.get("MEETING_TIME"))
        title = _clean_text(item.get("TITLE"))
        committee = _clean_text(item.get("COMMITTEE_NAME") or item.get("UNIT_NM"))
        agenda = _clean_text(item.get("ANGUN"))
        host = committee
        location = "국회"
        url = _clean_text(item.get("LINK_URL2"))
        key = _stable_key(committee, row_date, row_time, agenda, item.get("DEGREE"))
        category = "상임위"
    elif code == "npbzvuwvasdqldskm":
        row_date = _iso_date(item.get("TAKING_DATE"))
        row_time = _display_time(item.get("OPEN_TIME"))
        title = _clean_text(item.get("TITLE"))
        committee = ""
        agenda = _clean_text(item.get("REC_TIME"))
        host = _clean_text(item.get("PERSON"))
        location = "국회 소통관"
        url = _clean_text(item.get("LINK_URL"))
        key = _stable_key(row_date, row_time, "기자회견", title, location)
        category = "기자회견"
    else:
        row_date = _iso_date(item.get("SDATE"))
        row_time = _display_time(item.get("STIME"))
        title = _clean_text(item.get("TITLE"))
        committee = ""
        agenda = _clean_text(item.get("DESCRIPTION"))
        host = _clean_text(item.get("NAME"))
        location = _clean_text(item.get("LOCATION"))
        url = _clean_text(item.get("LINK"))
        poster_url = _clean_text(item.get("IMGLINK") or item.get("image") or item.get("poster") or item.get("img_url"))
        key = _stable_key(row_date, row_time, title, location)
        category = _classify_etc(title, host, agenda)
    if code != "nfcoioopazrwmjrgs":
        poster_url = ""

    names, ids, members_json = _match_members(f"{title} {host} {agenda}", members)
    return {
        "key": key,
        "category": category,
        "date": row_date,
        "time": row_time,
        "title": title,
        "committee": committee,
        "host": host,
        "location": location,
        "agenda": agenda,
        "url": url,
        "source": task["source"],
        "updated_at": now,
        "host_member_names": ", ".join(names),
        "host_member_ids": ", ".join(ids),
        "host_members_json": members_json,
        "poster_url": poster_url,
    }


def _read_existing_summary():
    if not OUTPUT_FILE.exists():
        return pd.DataFrame(columns=SCHEDULE_COLUMNS)
    try:
        return pd.read_csv(OUTPUT_FILE, encoding="utf-8-sig").fillna("")
    except pd.errors.EmptyDataError:
        return pd.DataFrame(columns=SCHEDULE_COLUMNS)


def _read_meta():
    if not META_FILE.exists():
        return {}
    try:
        return json.loads(META_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _counts(df):
    if df.empty or "category" not in df.columns:
        return {"본회의": 0, "상임위": 0, "의원실 행사": 0, "기자회견": 0, "기타": 0}
    return {
        category: int((df["category"].astype(str) == category).sum())
        for category in ("본회의", "상임위", "의원실 행사", "기자회견", "기타")
    }


def _counts_text(counts):
    return " / ".join(
        f"{category} {int(counts.get(category, 0))}건"
        for category in ("본회의", "상임위", "의원실 행사", "기자회견", "기타")
    )


def _backup_output_file():
    if not OUTPUT_FILE.exists():
        return None
    backup_path = OUTPUT_FILE.with_name(f"{OUTPUT_FILE.stem}_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}{OUTPUT_FILE.suffix}")
    shutil.copy2(OUTPUT_FILE, backup_path)
    return backup_path


def _write_meta(current_df, success=True, error_message=""):
    previous_meta = _read_meta()
    current_counts = _counts(current_df)
    meta = {
        "last_updated_at": _now_text(),
        "previous_counts": previous_meta.get("current_counts", current_counts),
        "current_counts": current_counts,
        "last_success": bool(success),
        "error_message": error_message,
    }
    META_FILE.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


def _filter_valid_rows(df, start, end):
    if df.empty:
        return df.reindex(columns=SCHEDULE_COLUMNS)

    df = df.reindex(columns=SCHEDULE_COLUMNS).fillna("")
    parsed_dates = pd.to_datetime(df["date"], errors="coerce").dt.date
    df = df[parsed_dates.notna()].copy()
    parsed_dates = pd.to_datetime(df["date"], errors="coerce").dt.date
    df = df[(parsed_dates >= start) & (parsed_dates <= end)].copy()
    df = df[~((df["date"].astype(str) == "2026-06-01") & df["title"].astype(str).isin(SAMPLE_SCHEDULE_TITLES))]
    return df


def _merge_schedule_rows(existing_df, incoming_df):
    existing_df = _apply_schedule_keys(existing_df)
    incoming_df = _apply_schedule_keys(incoming_df)

    if existing_df.empty:
        merged = incoming_df.copy()
    elif incoming_df.empty:
        merged = existing_df.copy()
    else:
        merged = pd.concat([existing_df, incoming_df], ignore_index=True)

    if merged.empty:
        return merged.reindex(columns=SCHEDULE_COLUMNS)

    parsed_dates = pd.to_datetime(merged["date"], errors="coerce")
    merged = merged[parsed_dates.notna()].copy()
    merged = merged[
        ~(
            (merged["date"].astype(str) == "2026-06-01")
            & merged["title"].astype(str).isin(SAMPLE_SCHEDULE_TITLES)
        )
    ]
    merged = _apply_schedule_keys(merged)
    merged = merged.drop_duplicates(subset=["key"], keep="last")
    return merged.sort_values(["date", "time", "category"], na_position="last")


def refresh_schedule(days=60, lookback_days=14):
    api_key = _api_key()
    if not api_key:
        existing = _read_existing_summary()
        _write_meta(existing, success=False, error_message="ASSEMBLY_API_KEY가 설정되어 있지 않습니다.")
        raise RuntimeError("ASSEMBLY_API_KEY가 설정되어 있지 않습니다.")

    start = _today() - timedelta(days=lookback_days)
    end = _today() + timedelta(days=days)
    members = _load_members()
    rows = []

    try:
        for task in API_TASKS:
            extra_param_values = [None]
            if task.get("year_param"):
                extra_param_values = [
                    {task["year_param"]: str(year)}
                    for year in range(start.year, end.year + 1)
                ]

            for extra_params in extra_param_values:
                task_rows = _request_rows(
                    task["code"],
                    api_key,
                    task["unit_filter"],
                    p_size=300 if task.get("year_param") else 100,
                    max_pages=10 if task.get("year_param") else 30,
                    extra_params=extra_params,
                )
                for item in task_rows:
                    mapped = _map_row(task, item, members)
                    parsed_date = pd.to_datetime(mapped["date"], errors="coerce")
                    if pd.isna(parsed_date):
                        continue
                    if start <= parsed_date.date() <= end:
                        rows.append(mapped)

        existing = _read_existing_summary()
        new_df = pd.DataFrame(rows, columns=SCHEDULE_COLUMNS)
        new_df = _filter_valid_rows(new_df, start, end)
        new_df = _apply_schedule_keys(new_df)
        new_df = new_df.drop_duplicates(subset=["key"], keep="last")
        before_counts = _counts(existing)
        merged_df = _merge_schedule_rows(existing, new_df)
        after_counts = _counts(merged_df)

        OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
        backup_path = _backup_output_file()
        if backup_path:
            print(f"backup saved to {backup_path}")
        print(f"before: {_counts_text(before_counts)}")
        print(f"incoming: {_counts_text(_counts(new_df))}")
        print(f"after: {_counts_text(after_counts)}")
        merged_df.to_csv(OUTPUT_FILE, index=False, encoding="utf-8-sig", quoting=csv.QUOTE_MINIMAL)
        _write_meta(merged_df, success=True, error_message="")
        return merged_df
    except Exception as exc:
        existing = _read_existing_summary()
        _write_meta(existing, success=False, error_message=str(exc))
        raise


def main():
    result = refresh_schedule()
    print(f"saved {len(result)} schedules to {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
