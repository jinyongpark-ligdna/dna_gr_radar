from pathlib import Path
import re
import sys
import urllib.request
import zlib
from urllib.parse import parse_qs, urlencode, urlparse

import pandas as pd


ROOT_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT_DIR / "data"
CURRENT_FILE = DATA_DIR / "government_personnel_current.csv"
EVENTS_FILE = DATA_DIR / "government_personnel_events.csv"

EVENT_COLUMNS = [
    "event_id",
    "source_record_id",
    "source_file",
    "source_page",
    "source_title",
    "source_url",
    "published_date",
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
    "personnel_type",
    "promotion_flag",
    "transfer_flag",
    "retirement_flag",
    "appointment_detail",
    "term_start",
    "term_end",
    "confidence",
    "confidence_label",
    "needs_source_review",
    "raw_summary",
    "raw_text",
    "created_at",
    "is_demo",
]


def main() -> None:
    parser = _load_parser()
    if parser is None:
        return

    current_df = _read_current_csv()
    if current_df is None or current_df.empty:
        print("current rows: 0")
        print("government_personnel_current.csv is missing or empty")
        return

    print(f"current rows: {len(current_df):,}")

    parse_df = _expand_current_rows_with_pdf_text(current_df)
    if len(parse_df) != len(current_df):
        print(f"pdf-expanded rows: {len(parse_df):,}")

    try:
        parsed_events = parser.normalize_government_personnel_rows(parse_df)
    except Exception as exc:
        print(f"parser failed: {exc}")
        return

    events_df = _ensure_event_columns(pd.DataFrame(parsed_events))
    if events_df.empty:
        print("parsed event rows: 0")
        print("no parsed events; events.csv was not saved")
        return

    print(f"parsed event rows: {len(events_df):,}")

    existing_df = _read_existing_events_csv()
    existing_count = len(existing_df)
    print(f"existing event rows: {existing_count:,}")

    merged_df = pd.concat([existing_df, events_df], ignore_index=True)
    merged_df = _dedupe_events(_ensure_event_columns(merged_df))
    print(f"saved event rows: {len(merged_df):,}")
    print(f"output path: {EVENTS_FILE}")

    try:
        _write_events_csv_safely(merged_df)
    except Exception as exc:
        print(f"failed to save events.csv: {exc}")


def _load_parser():
    try:
        if str(ROOT_DIR) not in sys.path:
            sys.path.insert(0, str(ROOT_DIR))
        from services import government_personnel_parser

        return government_personnel_parser
    except Exception as exc:
        print(f"parser import failed: {exc}")
        return None


def _expand_current_rows_with_pdf_text(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for _, row in df.iterrows():
        base = row.fillna("").to_dict()
        pdf_rows = _personnel_records_from_pdf(base)
        if pdf_rows:
            rows.extend(pdf_rows)
        else:
            rows.append(base)
    return pd.DataFrame(rows)


def _personnel_records_from_pdf(base: dict) -> list[dict]:
    pdf_url = _text(base.get("original_url")) or _text(base.get("detail_url"))
    if not pdf_url:
        return []

    try:
        pdf_bytes = _download_personnel_pdf(pdf_url)
        pdf_text = _extract_text_from_pdf(pdf_bytes)
    except Exception:
        return []

    if not pdf_text:
        return []

    return _records_from_personnel_text(base, pdf_text)


def _download_personnel_pdf(url: str) -> bytes:
    if not url:
        return b""

    opener = urllib.request.build_opener()
    request = urllib.request.Request(url, headers={"User-Agent": "GR-Radar/1.0"})
    first_response = opener.open(request, timeout=30)
    first_bytes = first_response.read()
    content_type = first_response.headers.get("content-type", "")
    if first_bytes.startswith(b"%PDF") or "pdf" in content_type.lower():
        return first_bytes

    html = first_bytes.decode("utf-8", errors="replace")
    download_path = _find_gwanbo_download_path(html)
    toc_id = (parse_qs(urlparse(url).query).get("tocId") or [""])[0]
    if not download_path or not toc_id:
        return b""

    data = urlencode({"cntnt_seq_no": toc_id}).encode("utf-8")
    download_url = f"https://www.gwanbo.go.kr{download_path}"
    download_request = urllib.request.Request(
        download_url,
        data=data,
        headers={
            "User-Agent": "GR-Radar/1.0",
            "Content-Type": "application/x-www-form-urlencoded",
            "Referer": url,
        },
    )
    return opener.open(download_request, timeout=30).read()


def _find_gwanbo_download_path(html: str) -> str:
    match = re.search(r"['\"](?P<path>/user/common/ofcttCntntDownload\.do[^'\"]+)['\"]", html or "")
    if not match:
        return ""
    return match.group("path").replace("&amp;", "&")


def _extract_text_from_pdf(pdf_bytes: bytes) -> str:
    if not pdf_bytes:
        return ""

    cmap: dict[int, str] = {}
    streams = []
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf_bytes, re.S):
        stream = match.group(1)
        try:
            stream = zlib.decompress(stream)
        except Exception:
            pass
        streams.append(stream)
        if b"begincmap" in stream:
            cmap.update(_extract_pdf_cmap(stream))

    if not cmap:
        return ""

    pieces = []
    for stream in streams:
        if b"Tj" not in stream:
            continue
        for match in re.finditer(rb"\((?:\\.|[^\\)])*\)\s*Tj", stream):
            token = match.group(0)
            raw = token[1 : token.rfind(b")")]
            value = _decode_pdf_text_token(raw, cmap)
            if value.strip():
                pieces.append(value)
    return _clean_pdf_text("".join(pieces))


def _extract_pdf_cmap(stream: bytes) -> dict[int, str]:
    cmap = {}
    for source, target in re.findall(rb"<([0-9A-Fa-f]{4})>\s*<([0-9A-Fa-f]{4,6})>", stream):
        try:
            cmap[int(source, 16)] = chr(int(target, 16))
        except ValueError:
            pass
    for source, end, target in re.findall(
        rb"<([0-9A-Fa-f]{4})>\s*<([0-9A-Fa-f]{4})>\s*<([0-9A-Fa-f]{4,6})>",
        stream,
    ):
        try:
            start_code = int(source, 16)
            end_code = int(end, 16)
            target_code = int(target, 16)
            for code in range(start_code, end_code + 1):
                cmap[code] = chr(target_code + code - start_code)
        except ValueError:
            pass
    return cmap


def _decode_pdf_text_token(raw: bytes, cmap: dict[int, str]) -> str:
    data = _unescape_pdf_string(raw)
    chars = []
    for index in range(0, len(data) - 1, 2):
        chars.append(cmap.get(int.from_bytes(data[index : index + 2], "big"), " "))
    return "".join(chars)


def _unescape_pdf_string(raw: bytes) -> bytes:
    result = bytearray()
    index = 0
    while index < len(raw):
        current = raw[index]
        if current != 92 or index + 1 >= len(raw):
            result.append(current)
            index += 1
            continue

        nxt = raw[index + 1]
        if nxt in b"nrtbf":
            result.append({110: 10, 114: 13, 116: 9, 98: 8, 102: 12}[nxt])
            index += 2
        elif nxt in b"()\\":
            result.append(nxt)
            index += 2
        elif 48 <= nxt <= 55:
            octal = bytes([nxt])
            cursor = index + 2
            while cursor < len(raw) and len(octal) < 3 and 48 <= raw[cursor] <= 55:
                octal += bytes([raw[cursor]])
                cursor += 1
            result.append(int(octal, 8))
            index = cursor
        else:
            result.append(nxt)
            index += 2
    return bytes(result)


def _records_from_personnel_text(base: dict, pdf_text: str) -> list[dict]:
    compact = re.sub(r"\s+", "", _clean_pdf_text(pdf_text))
    if not compact:
        return []

    grade_pattern = "|".join(
        map(
            re.escape,
            [
                "일반직고위공무원",
                "고위공무원",
                "부이사관",
                "서기관",
                "기술서기관",
                "경무관",
                "총경",
                "경정",
                "경감",
            ],
        )
    )
    pattern = re.compile(
        rf"(?P<before>[가-힣0-9·ㆍ]+?)(?P<grade>{grade_pattern})(?P<name>[가-힣]{{2,4}})"
        rf"(?:\([^)]*\))?(?P<detail>.*?)(?P<date>20\d{{2}}\.\d{{1,2}}\.\d{{1,2}}\.)"
    )

    records = []
    seen = set()
    for index, match in enumerate(pattern.finditer(compact), start=1):
        name = match.group("name")
        grade = match.group("grade")
        date_text = match.group("date")
        key = (name, grade, date_text, match.group("before")[-40:])
        if key in seen:
            continue
        seen.add(key)

        before = _clean_pdf_text(match.group("before"))[-100:]
        detail = _clean_pdf_text(match.group("detail"))
        content = " / ".join(
            part
            for part in [
                before,
                grade,
                name,
                detail,
                date_text,
            ]
            if part
        )
        record = dict(base)
        record["record_id"] = f"{_text(base.get('record_id')) or 'personnel'}-{index}"
        record["content"] = content
        record["raw_content"] = pdf_text
        record["published_date"] = _text(base.get("published_date")) or date_text.rstrip(".")
        records.append(record)
    return records


def _clean_pdf_text(value: str) -> str:
    text = re.sub(r"[\x00-\x1f\x7f-\x9f]", "", str(value or ""))
    text = text.replace("㬋", "특").replace("叕", "·").replace("ᵾ", "등")
    return re.sub(r"\s+", " ", text).strip()


def _read_current_csv() -> pd.DataFrame | None:
    if not CURRENT_FILE.exists():
        return None
    try:
        return pd.read_csv(CURRENT_FILE, encoding="utf-8-sig").fillna("")
    except pd.errors.EmptyDataError:
        return pd.DataFrame()
    except OSError as exc:
        print(f"failed to read current.csv: {exc}")
        return None


def _read_existing_events_csv() -> pd.DataFrame:
    if not EVENTS_FILE.exists():
        return pd.DataFrame(columns=EVENT_COLUMNS)
    try:
        return _ensure_event_columns(pd.read_csv(EVENTS_FILE, encoding="utf-8-sig").fillna(""))
    except pd.errors.EmptyDataError:
        return pd.DataFrame(columns=EVENT_COLUMNS)
    except OSError as exc:
        print(f"failed to read existing events.csv; starting from parsed events only: {exc}")
        return pd.DataFrame(columns=EVENT_COLUMNS)


def _ensure_event_columns(df: pd.DataFrame) -> pd.DataFrame:
    try:
        normalized = df.copy().fillna("")
    except Exception:
        return pd.DataFrame(columns=EVENT_COLUMNS)

    for column in EVENT_COLUMNS:
        if column not in normalized.columns:
            normalized[column] = ""
    return normalized[EVENT_COLUMNS].fillna("")


def _dedupe_events(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df[EVENT_COLUMNS]

    normalized = _ensure_event_columns(df)
    event_id = normalized["event_id"].astype(str).str.strip()

    with_event_id = normalized[event_id.ne("")].drop_duplicates("event_id", keep="last")
    without_event_id = normalized[event_id.eq("")].copy()
    if not without_event_id.empty:
        without_event_id["_fallback_key"] = without_event_id.apply(_fallback_event_key, axis=1)
        without_event_id = without_event_id.drop_duplicates("_fallback_key", keep="last").drop(
            columns=["_fallback_key"],
            errors="ignore",
        )

    return pd.concat([with_event_id, without_event_id], ignore_index=True)[EVENT_COLUMNS]


def _fallback_event_key(row: pd.Series) -> str:
    return "|".join(
        [
            _text(row.get("raw_text")),
            _text(row.get("source_title")),
            _text(row.get("person_name")),
            _text(row.get("appointment_date")),
        ]
    )


def _text(value: object) -> str:
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def _write_events_csv_safely(df: pd.DataFrame) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    temp_path = EVENTS_FILE.with_suffix(".csv.tmp")
    df[EVENT_COLUMNS].to_csv(temp_path, index=False, encoding="utf-8-sig")
    temp_path.replace(EVENTS_FILE)


if __name__ == "__main__":
    main()
