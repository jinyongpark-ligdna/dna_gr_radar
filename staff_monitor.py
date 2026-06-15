from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd


DATA_DIR = Path("data")
STAFF_MASTER_FILE = DATA_DIR / "staff_master.csv"
SNAPSHOT_DIR = DATA_DIR / "staff_snapshots"
EVENTS_FILE = DATA_DIR / "staff_events.csv"

SNAPSHOT_COLUMNS = [
    "snapshot_date",
    "staff_name",
    "member_name",
    "mona_cd",
    "party",
    "district",
    "committee",
    "staff_role",
    "staff_grade",
    "source",
    "collected_at",
]

EVENT_COLUMNS = [
    "event_date",
    "event_type",
    "event_confidence",
    "staff_name",
    "before_member_name",
    "after_member_name",
    "before_mona_cd",
    "after_mona_cd",
    "before_role",
    "after_role",
    "party",
    "district",
    "committee",
    "note",
]

ROLE_RANK = {
    "인턴": 1,
    "비서": 2,
    "비서관": 3,
    "선임비서관": 4,
    "보좌관": 5,
}


def _today() -> str:
    return datetime.now().strftime("%Y%m%d")


def _timestamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _read_csv(path: Path, columns: list[str]) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=columns)
    try:
        df = pd.read_csv(path, encoding="utf-8-sig").fillna("")
    except (pd.errors.EmptyDataError, UnicodeDecodeError, OSError):
        return pd.DataFrame(columns=columns)
    for col in columns:
        if col not in df.columns:
            df[col] = ""
    return df[columns].copy()


def _clean(value: object) -> str:
    return str(value or "").strip()


def _normalize_staff_df(df: pd.DataFrame, snapshot_date: str | None = None) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=SNAPSHOT_COLUMNS)

    source = df.copy().fillna("")
    rename_map = {
        "MONA_CD": "mona_cd",
        "position": "staff_role",
        "role": "staff_role",
        "rank": "staff_grade",
        "staff_rank": "staff_grade",
        "grade": "staff_grade",
    }
    source = source.rename(columns={k: v for k, v in rename_map.items() if k in source.columns})

    for col in SNAPSHOT_COLUMNS:
        if col not in source.columns:
            source[col] = ""

    if snapshot_date:
        source["snapshot_date"] = snapshot_date
    source["snapshot_date"] = source["snapshot_date"].replace("", snapshot_date or _today())
    source["staff_grade"] = source["staff_grade"].where(source["staff_grade"].astype(str).str.strip() != "", source["staff_role"])
    source["source"] = source["source"].replace("", "staff_master.csv")
    source["collected_at"] = source["collected_at"].replace("", _now_text())

    normalized = source[SNAPSHOT_COLUMNS].copy()
    for col in SNAPSHOT_COLUMNS:
        normalized[col] = normalized[col].map(_clean)
    return normalized.drop_duplicates().reset_index(drop=True)


def _load_staff_master_snapshot(snapshot_date: str | None = None) -> pd.DataFrame:
    if not STAFF_MASTER_FILE.exists():
        return pd.DataFrame(columns=SNAPSHOT_COLUMNS)
    try:
        df = pd.read_csv(STAFF_MASTER_FILE, encoding="utf-8-sig").fillna("")
    except (pd.errors.EmptyDataError, UnicodeDecodeError):
        return pd.DataFrame(columns=SNAPSHOT_COLUMNS)
    return _normalize_staff_df(df, snapshot_date or _today())


def _snapshot_files() -> list[Path]:
    if not SNAPSHOT_DIR.exists():
        return []
    return sorted(SNAPSHOT_DIR.glob("staff_snapshot_*.csv"))


def _snapshot_compare_frame(df: pd.DataFrame) -> pd.DataFrame:
    normalized = _normalize_staff_df(df)
    compare_cols = [
        "staff_name",
        "member_name",
        "mona_cd",
        "party",
        "district",
        "committee",
        "staff_role",
        "staff_grade",
        "source",
    ]
    for col in compare_cols:
        if col not in normalized.columns:
            normalized[col] = ""
    return normalized[compare_cols].fillna("").astype(str).sort_values(compare_cols).reset_index(drop=True)


def snapshots_equal(left_df: pd.DataFrame, right_df: pd.DataFrame) -> bool:
    return _snapshot_compare_frame(left_df).equals(_snapshot_compare_frame(right_df))


def save_staff_snapshot(staff_df: pd.DataFrame | None = None, snapshot_date: str | None = None) -> Path:
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    snapshot_date = snapshot_date or _timestamp()
    snapshot = _normalize_staff_df(
        staff_df if staff_df is not None else _load_staff_master_snapshot(snapshot_date),
        snapshot_date,
    )
    path = SNAPSHOT_DIR / f"staff_snapshot_{snapshot_date}.csv"
    snapshot.to_csv(path, index=False, encoding="utf-8-sig")
    return path


def save_staff_snapshot_if_changed(staff_df: pd.DataFrame | None = None) -> tuple[Path | None, bool]:
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    snapshot = _normalize_staff_df(staff_df if staff_df is not None else _load_staff_master_snapshot(), _timestamp())
    files = _snapshot_files()
    if files:
        latest = _read_csv(files[-1], SNAPSHOT_COLUMNS)
        if snapshots_equal(latest, snapshot):
            return files[-1], False
    path = SNAPSHOT_DIR / f"staff_snapshot_{snapshot['snapshot_date'].iloc[0] if not snapshot.empty else _timestamp()}.csv"
    snapshot.to_csv(path, index=False, encoding="utf-8-sig")
    return path, True


def ensure_staff_monitor_files(staff_df: pd.DataFrame | None = None) -> None:
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    if not _snapshot_files():
        save_staff_snapshot(staff_df=staff_df, snapshot_date=_timestamp())
    if not EVENTS_FILE.exists():
        pd.DataFrame(columns=EVENT_COLUMNS).to_csv(EVENTS_FILE, index=False, encoding="utf-8-sig")


def load_latest_staff_snapshot() -> pd.DataFrame:
    files = _snapshot_files()
    if not files:
        ensure_staff_monitor_files()
        files = _snapshot_files()
    if not files:
        return pd.DataFrame(columns=SNAPSHOT_COLUMNS)
    return _read_csv(files[-1], SNAPSHOT_COLUMNS)


def load_previous_staff_snapshot() -> pd.DataFrame:
    files = _snapshot_files()
    if len(files) < 2:
        return pd.DataFrame(columns=SNAPSHOT_COLUMNS)
    return _read_csv(files[-2], SNAPSHOT_COLUMNS)


def _identity_key(row: pd.Series) -> tuple[str, str, str]:
    return (
        _clean(row.get("staff_name")),
        _clean(row.get("mona_cd")),
        _clean(row.get("staff_role")),
    )


def _office_key(row: pd.Series) -> tuple[str, str]:
    return (_clean(row.get("staff_name")), _clean(row.get("mona_cd")))


def _role_rank(role: str) -> int:
    role = _clean(role)
    for label, rank in ROLE_RANK.items():
        if label in role:
            return rank
    return 0


def _same_name_duplicate_note(previous_df: pd.DataFrame, latest_df: pd.DataFrame, name: str) -> str:
    prev_count = previous_df[previous_df["staff_name"].astype(str).eq(name)]["mona_cd"].nunique()
    latest_count = latest_df[latest_df["staff_name"].astype(str).eq(name)]["mona_cd"].nunique()
    return "동명이인 가능성 있음" if max(prev_count, latest_count) > 1 else ""


def classify_staff_event(before: pd.Series | None, after: pd.Series | None, event_type: str, confidence: str) -> dict[str, str]:
    before = before if before is not None else pd.Series(dtype=object)
    after = after if after is not None else pd.Series(dtype=object)
    event_date = _clean(after.get("snapshot_date")) or _clean(before.get("snapshot_date")) or _today()
    before_role = _clean(before.get("staff_role") or before.get("staff_grade"))
    after_role = _clean(after.get("staff_role") or after.get("staff_grade"))
    event_label = event_type
    if event_type == "ROLE_CHANGE" and _role_rank(after_role) > _role_rank(before_role):
        event_label = "PROMOTION"

    return {
        "event_date": event_date,
        "event_type": event_label,
        "event_confidence": confidence,
        "staff_name": _clean(after.get("staff_name")) or _clean(before.get("staff_name")),
        "before_member_name": _clean(before.get("member_name")),
        "after_member_name": _clean(after.get("member_name")),
        "before_mona_cd": _clean(before.get("mona_cd")),
        "after_mona_cd": _clean(after.get("mona_cd")),
        "before_role": before_role,
        "after_role": after_role,
        "party": _clean(after.get("party")) or _clean(before.get("party")),
        "district": _clean(after.get("district")) or _clean(before.get("district")),
        "committee": _clean(after.get("committee")) or _clean(before.get("committee")),
        "note": "",
    }


def compare_staff_snapshots(previous_df: pd.DataFrame, latest_df: pd.DataFrame) -> pd.DataFrame:
    previous = _normalize_staff_df(previous_df)
    latest = _normalize_staff_df(latest_df)
    if previous.empty or latest.empty:
        return pd.DataFrame(columns=EVENT_COLUMNS)

    previous_keys = {_identity_key(row): idx for idx, row in previous.iterrows()}
    latest_keys = {_identity_key(row): idx for idx, row in latest.iterrows()}
    removed_keys = [key for key in previous_keys if key not in latest_keys]
    added_keys = [key for key in latest_keys if key not in previous_keys]

    events: list[dict[str, str]] = []
    used_removed: set[tuple[str, str, str]] = set()
    used_added: set[tuple[str, str, str]] = set()

    for removed_key in removed_keys:
        before = previous.loc[previous_keys[removed_key]]
        name = _clean(before.get("staff_name"))
        removed_role = _clean(before.get("staff_role"))
        candidates = []
        for added_key in added_keys:
            if added_key in used_added:
                continue
            after = latest.loc[latest_keys[added_key]]
            if _clean(after.get("staff_name")) != name:
                continue
            role_same = _clean(after.get("staff_role")) == removed_role
            office_changed = _clean(after.get("mona_cd")) != _clean(before.get("mona_cd"))
            if not office_changed:
                continue
            candidates.append((added_key, after, role_same))

        if not candidates:
            continue

        same_role_candidates = [item for item in candidates if item[2]]
        chosen_key, after, role_same = (same_role_candidates or candidates)[0]
        confidence = "LOW"
        move_type = "MOVE_POSSIBLE"
        if role_same:
            same_role_count = len(same_role_candidates)
            confidence = "HIGH" if same_role_count == 1 else "MEDIUM"
            move_type = "MOVE_HIGH" if confidence == "HIGH" else "MOVE_MEDIUM"

        event = classify_staff_event(before, after, move_type, confidence)
        notes = ["이동 추정"]
        duplicate_note = _same_name_duplicate_note(previous, latest, name)
        if duplicate_note:
            notes.append(duplicate_note)
        if confidence == "LOW":
            notes.append("이름만 동일해 이동 확정 불가")
        event["note"] = " · ".join(notes)
        events.append(event)
        used_removed.add(removed_key)
        used_added.add(chosen_key)

    for added_key in added_keys:
        if added_key in used_added:
            continue
        after = latest.loc[latest_keys[added_key]]
        event = classify_staff_event(None, after, "NEW", "HIGH")
        event["note"] = "직전 스냅샷에 없는 조합"
        events.append(event)

    for removed_key in removed_keys:
        if removed_key in used_removed:
            continue
        before = previous.loc[previous_keys[removed_key]]
        event = classify_staff_event(before, None, "EXIT", "HIGH")
        event["note"] = "최신 스냅샷에서 사라진 조합"
        events.append(event)

    previous_offices = {_office_key(row): idx for idx, row in previous.iterrows()}
    latest_offices = {_office_key(row): idx for idx, row in latest.iterrows()}
    for office_key, prev_idx in previous_offices.items():
        if office_key not in latest_offices:
            continue
        before = previous.loc[prev_idx]
        after = latest.loc[latest_offices[office_key]]
        before_role = _clean(before.get("staff_role") or before.get("staff_grade"))
        after_role = _clean(after.get("staff_role") or after.get("staff_grade"))
        if before_role == after_role:
            continue
        event = classify_staff_event(before, after, "ROLE_CHANGE", "HIGH")
        event["note"] = "동일 의원실 내 직급 변경 추정"
        events.append(event)

    if not events:
        return pd.DataFrame(columns=EVENT_COLUMNS)
    result = pd.DataFrame(events)
    for col in EVENT_COLUMNS:
        if col not in result.columns:
            result[col] = ""
    return result[EVENT_COLUMNS].drop_duplicates().reset_index(drop=True)


def normalize_staff_events(events_df: pd.DataFrame | None = None) -> pd.DataFrame:
    events = events_df.copy() if isinstance(events_df, pd.DataFrame) else pd.DataFrame(columns=EVENT_COLUMNS)
    for col in EVENT_COLUMNS:
        if col not in events.columns:
            events[col] = ""
    return events[EVENT_COLUMNS].fillna("").reset_index(drop=True)


def _event_key(row: pd.Series) -> tuple[str, str, str, str, str, str]:
    before_label = _clean(row.get("before_mona_cd")) or _clean(row.get("before_member_name"))
    after_label = _clean(row.get("after_mona_cd")) or _clean(row.get("after_member_name"))
    member_name = _clean(row.get("after_member_name")) or _clean(row.get("before_member_name"))
    return (
        _clean(row.get("event_date")),
        _clean(row.get("event_type")),
        _clean(row.get("staff_name")),
        before_label,
        after_label,
        member_name,
    )


def dedupe_staff_events(events_df: pd.DataFrame | None = None) -> pd.DataFrame:
    events = normalize_staff_events(events_df)
    if events.empty:
        return pd.DataFrame(columns=EVENT_COLUMNS)
    events["_event_key"] = events.apply(_event_key, axis=1)
    events = events.drop_duplicates("_event_key", keep="last").drop(columns="_event_key")
    return events[EVENT_COLUMNS].reset_index(drop=True)


def save_staff_events(events_df: pd.DataFrame | None = None) -> pd.DataFrame:
    ensure_staff_monitor_files()
    events = dedupe_staff_events(events_df)
    events.to_csv(EVENTS_FILE, index=False, encoding="utf-8-sig")
    return events


def merge_staff_events(new_events_df: pd.DataFrame | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    ensure_staff_monitor_files()
    existing = load_staff_events()
    new_events = dedupe_staff_events(new_events_df)
    if new_events.empty:
        return existing, pd.DataFrame(columns=EVENT_COLUMNS)

    existing_keys = set(existing.apply(_event_key, axis=1)) if not existing.empty else set()
    truly_new = new_events[[key not in existing_keys for key in new_events.apply(_event_key, axis=1)]].copy()
    combined = dedupe_staff_events(pd.concat([existing, new_events], ignore_index=True))
    combined.to_csv(EVENTS_FILE, index=False, encoding="utf-8-sig")
    return combined, truly_new[EVENT_COLUMNS].reset_index(drop=True)


def update_staff_events(previous_df: pd.DataFrame | None = None, latest_df: pd.DataFrame | None = None) -> pd.DataFrame:
    ensure_staff_monitor_files()
    previous = previous_df if previous_df is not None else load_previous_staff_snapshot()
    latest = latest_df if latest_df is not None else load_latest_staff_snapshot()
    new_events = compare_staff_snapshots(previous, latest)
    combined, _ = merge_staff_events(new_events)
    return combined


def load_staff_events() -> pd.DataFrame:
    ensure_staff_monitor_files()
    return _read_csv(EVENTS_FILE, EVENT_COLUMNS)
