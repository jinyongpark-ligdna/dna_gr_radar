from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zlib
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import urlopen

import pandas as pd


DATA_DIR = Path("data")
UPDATE_LOG_FILE = DATA_DIR / "update_log.json"

MEMBERS_FILE = DATA_DIR / "members_current.csv"
STAFF_FILE = DATA_DIR / "staff_master.csv"
COMMITTEES_FILE = DATA_DIR / "committees_current.csv"
SCHEDULE_FILE = DATA_DIR / "schedule_summary.csv"
BILLS_FILE = DATA_DIR / "bills_current.csv"
NEWS_KEYWORDS_FILE = DATA_DIR / "news_keywords_current.csv"
STAFF_CHANGES_FILE = DATA_DIR / "staff_changes.csv"
PERSONNEL_FILE = DATA_DIR / "government_personnel_current.csv"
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
DEFAULT_PERSONNEL_API_URLS = [
    "https://apis.data.go.kr/1741000/ApiPersonnelService/getApiPersonnelList",
    "https://apis.data.go.kr/1741000/getApiPersonnelList/getApiPersonnelList",
    "https://apis.data.go.kr/1741000/GwanboPersonnelService/getApiPersonnelList",
    "https://apis.data.go.kr/1741000/GwanboPersonnel/getApiPersonnelList",
    "https://apis.data.go.kr/1741000/gwanboPersonnelService/getApiPersonnelList",
    "https://apis.data.go.kr/1741000/gwanboPersonnel/getApiPersonnelList",
]
DEFAULT_PERSONNEL_SERVICE_KEY = "c42dc4191add541ec448d577fdd8d892a37dd6998e58893b0aa2a684102c84a7"

UPDATE_INTERVALS = {
    "members": 24,
    "staff": 12,
    "committees": 24,
    "schedule": 6,
    "bills": 12,
    "news_keywords": 3,
    "personnel": 6,
}

DATA_LABELS = {
    "members": "의원 데이터",
    "staff": "보좌진 데이터",
    "committees": "상임위 데이터",
    "schedule": "일정 데이터",
    "bills": "법안 데이터",
    "news_keywords": "뉴스/키워드 데이터",
    "personnel": "정부 인사 데이터",
}

RISK_KEYWORDS = [
    "방산",
    "방위산업",
    "국방",
    "AI",
    "인공지능",
    "클라우드",
    "사이버",
    "보안",
    "공정위",
    "하도급",
    "원가",
    "입찰",
    "수출통제",
    "기술보호",
    "중대재해",
    "노동",
    "환경",
]

ROLE_RANK = {
    "인턴": 1,
    "비서": 2,
    "비서관": 3,
    "선임비서관": 4,
    "보좌관": 5,
}


def _now() -> datetime:
    return datetime.now()


def _now_text() -> str:
    return _now().strftime("%Y-%m-%d %H:%M:%S")


def _read_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    try:
        return pd.read_csv(path, encoding="utf-8-sig").fillna("")
    except (pd.errors.EmptyDataError, UnicodeDecodeError, OSError):
        return pd.DataFrame()


def _write_csv(path: Path, df: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8-sig")


def _text(value: object) -> str:
    return str(value or "").strip()


def _clean_staff_name(value: object) -> str:
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    text = str(value).strip()
    if text.lower() in {"", "nan", "none", "null"}:
        return ""
    text = re.sub(r"\([^)]*\)", "", text)
    text = re.sub(r"（[^）]*）", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return "" if text.lower() in {"nan", "none", "null"} else text


def _split_staff_names(value: object) -> list[str]:
    text = _clean_staff_name(value)
    if not text:
        return []
    names: list[str] = []
    seen: set[str] = set()
    for raw_name in re.split(r"[,，;\n\r/·]+", text):
        name = _clean_staff_name(raw_name)
        if name and name not in seen:
            names.append(name)
            seen.add(name)
    return names


def _api_key() -> str:
    value = os.getenv("ASSEMBLY_API_KEY", "").strip()
    if value:
        return value
    secrets_file = Path(".streamlit") / "secrets.toml"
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


def _secret_value(*names: str) -> str:
    for name in names:
        value = os.getenv(name, "").strip()
        if value:
            return value

    secrets_file = Path(".streamlit") / "secrets.toml"
    if secrets_file.exists():
        try:
            import tomllib

            secrets = tomllib.loads(secrets_file.read_text(encoding="utf-8"))
            for name in names:
                value = str(secrets.get(name, "")).strip()
                if value:
                    return value
        except Exception:
            pass

    try:
        import streamlit as st

        for name in names:
            value = str(st.secrets.get(name, "")).strip()
            if value:
                return value
    except Exception:
        pass
    return ""


def _personnel_api_key() -> str:
    return _secret_value("PERSONNEL_SERVICE_KEY", "PUBLIC_DATA_SERVICE_KEY") or DEFAULT_PERSONNEL_SERVICE_KEY


def _personnel_api_urls() -> list[str]:
    configured = _secret_value("PERSONNEL_API_URL")
    urls = [configured] if configured else []
    for url in DEFAULT_PERSONNEL_API_URLS:
        if url and url not in urls:
            urls.append(url)
    return urls


def _date_variants(value: str) -> list[str]:
    text = _text(value)
    if len(text) == 8 and text.isdigit():
        dashed = f"{text[:4]}-{text[4:6]}-{text[6:]}"
        return [text, dashed]
    if len(text) == 10 and text[4] == "-" and text[7] == "-":
        compact = text.replace("-", "")
        return [text, compact]
    return [text]


def _request_open_assembly(service_id: str, params: dict[str, object], max_pages: int = 10) -> pd.DataFrame:
    api_key = _api_key()
    if not api_key:
        raise RuntimeError("ASSEMBLY_API_KEY가 설정되어 있지 않아 공개 API 업데이트를 건너뜁니다.")

    rows: list[dict[str, object]] = []
    page_size = int(params.get("pSize", 1000))
    base_params = {**params, "KEY": api_key, "Type": "json", "pSize": page_size}
    for page in range(1, max_pages + 1):
        query = urlencode({**base_params, "pIndex": page})
        url = f"https://open.assembly.go.kr/portal/openapi/{service_id}?{query}"
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "GR Radar data updater"})
            with urlopen(request, timeout=10) as response:
                payload = json.loads(response.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"{service_id} API 요청 실패: HTTP {exc.code}") from exc

        if "RESULT" in payload:
            code = payload["RESULT"].get("CODE")
            if code == "INFO-200":
                break
            raise RuntimeError(str(payload["RESULT"]))

        service_payload = payload.get(service_id, [])
        if len(service_payload) < 2:
            break
        page_rows = service_payload[1].get("row", []) or []
        if not page_rows:
            break
        rows.extend(page_rows)
        if len(page_rows) < page_size:
            break

    return pd.DataFrame(rows)


def _flatten_xml_item(item: ET.Element) -> dict[str, str]:
    row: dict[str, str] = {}
    for child in list(item):
        row[child.tag] = _text(child.text)
    return row


def _extract_personnel_items(payload: object) -> list[dict[str, object]]:
    if isinstance(payload, list):
        rows: list[dict[str, object]] = []
        for item in payload:
            rows.extend(_extract_personnel_items(item))
        return rows
    if not isinstance(payload, dict):
        return []

    for key in ["item", "items", "row", "rows", "list", "data"]:
        value = payload.get(key)
        if isinstance(value, list):
            return [row for row in value if isinstance(row, dict)]
        if isinstance(value, dict):
            nested = _extract_personnel_items(value)
            if nested:
                return nested

    for value in payload.values():
        nested = _extract_personnel_items(value)
        if nested:
            return nested
    return []


def _first_value(row: dict[str, object], names: list[str]) -> str:
    lowered = {str(key).lower(): value for key, value in row.items()}
    for name in names:
        if name in row and _text(row.get(name)):
            return _text(row.get(name))
        value = lowered.get(name.lower())
        if _text(value):
            return _text(value)
    return ""


def _personnel_type(text: str) -> str:
    for label in ["신규채용", "승진", "전직", "전보", "전출", "전입", "정년퇴직", "명예퇴직", "추서"]:
        if label in text:
            return label
    if "퇴직" in text:
        return "퇴직"
    if "임용" in text:
        return "임용"
    return "기타"


PERSONNEL_GRADES = [
    "일반직고위공무원",
    "고위공무원",
    "관리관",
    "이사관",
    "부이사관",
    "서기관",
    "기술서기관",
    "행정사무관",
    "행정주사",
    "경무관",
    "총경",
    "경정",
    "경감",
    "소방정",
    "소방령",
    "검사",
    "부장검사",
    "차장검사",
]
PERSONNEL_POSITION_SUFFIXES = [
    "담당관",
    "본부장",
    "센터장",
    "장관",
    "차관",
    "청장",
    "차장",
    "국장",
    "과장",
    "팀장",
    "서장",
    "실장",
]
PERSONNEL_ORG_SUFFIXES = [
    "식품의약품안전처",
    "경찰청",
    "소방청",
    "위원회",
    "관리소",
    "지원센터",
    "사업본부",
    "연수원",
    "본부",
    "부",
    "처",
    "청",
    "원",
]

def _clean_pdf_text(value: str) -> str:
    value = re.sub(r'[\x00-\x1f\x7f-\x9f]', '', str(value or ''))
    value = value.replace('㬋', '특').replace('叕', '·').replace('ᵾ', '등')
    return re.sub(r'\s+', ' ', value).strip()

def _download_personnel_pdf(original_url: str) -> bytes:
    if not original_url:
        return b''
    import http.cookiejar
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    html = opener.open(urllib.request.Request(original_url, headers={'User-Agent': 'GR Radar data updater'}), timeout=20).read().decode('utf-8', errors='replace')
    marker = '/user/common/ofcttCntntDownload.do;jsessionid='
    start = html.find(marker)
    if start < 0:
        return b''
    end = html.find(chr(39), start)
    if end < 0:
        end = html.find(chr(34), start)
    endpoint = html[start:end]
    toc_id = (parse_qs(urlparse(original_url).query).get('tocId') or [''])[0]
    if not endpoint or not toc_id:
        return b''
    data = urlencode({'cntnt_seq_no': toc_id}).encode()
    req = urllib.request.Request('https://www.gwanbo.go.kr' + endpoint, data=data, headers={'User-Agent': 'GR Radar data updater', 'Content-Type': 'application/x-www-form-urlencoded', 'Referer': original_url})
    return opener.open(req, timeout=30).read()

def _unescape_pdf_string(raw: bytes) -> bytes:
    out = bytearray(); i = 0
    while i < len(raw):
        if raw[i] != 92 or i + 1 >= len(raw):
            out.append(raw[i]); i += 1; continue
        nxt = raw[i + 1]
        if nxt in b'nrtbf':
            out.append({110:10,114:13,116:9,98:8,102:12}[nxt]); i += 2
        elif nxt in b'()\\':
            out.append(nxt); i += 2
        else:
            out.append(nxt); i += 2
    return bytes(out)

def _extract_text_from_personnel_pdf(pdf: bytes) -> str:
    cmap = {}; streams = []
    for match in re.finditer(rb'stream\r?\n(.*?)\r?\nendstream', pdf, re.S):
        stream = match.group(1)
        try: stream = zlib.decompress(stream)
        except Exception: pass
        streams.append(stream)
        if b'begincmap' not in stream:
            continue
        for source, target in re.findall(rb'<([0-9A-Fa-f]{4})>\s*<([0-9A-Fa-f]{4,6})>', stream):
            try: cmap[int(source, 16)] = chr(int(target, 16))
            except ValueError: pass
        for source, end, target in re.findall(rb'<([0-9A-Fa-f]{4})>\s*<([0-9A-Fa-f]{4})>\s*<([0-9A-Fa-f]{4,6})>', stream):
            start_code = int(source, 16); end_code = int(end, 16); target_code = int(target, 16)
            for code in range(start_code, end_code + 1):
                try: cmap[code] = chr(target_code + code - start_code)
                except ValueError: pass
    def dec(raw: bytes) -> str:
        data = _unescape_pdf_string(raw)
        return ''.join(cmap.get(int.from_bytes(data[i:i+2], 'big'), ' ') for i in range(0, len(data)-1, 2))
    pieces = []
    for stream in streams:
        for m in re.finditer(rb'\((?:\\.|[^\\)])*\)\s*Tj', stream):
            token = m.group(0); pieces.append(dec(token[1:token.rfind(b')')]))
    return _clean_pdf_text(''.join(pieces))

def _split_department_position(text: str) -> tuple[str, str]:
    text = _clean_pdf_text(text)
    text = re.sub(r'^(정부인사발령|인사발령)+', '', text)
    text = re.sub(r'(?:에보함|보함|근무를명함|에임함|임함)$', '', text)
    text = re.sub(r'\s+', '', text)
    if not text:
        return '', ''

    for suffix in sorted(PERSONNEL_POSITION_SUFFIXES, key=len, reverse=True):
        if not text.endswith(suffix) or len(text) <= len(suffix):
            continue

        if suffix == "청장" and text[:-1].endswith("청"):
            return text[:-1], suffix

        stem = text[: -len(suffix)]
        org_end = 0
        for org_suffix in sorted(PERSONNEL_ORG_SUFFIXES, key=len, reverse=True):
            match = re.search(rf".+?{re.escape(org_suffix)}", stem)
            if match and (not org_end or match.end() < org_end):
                org_end = match.end()
        if org_end and org_end < len(text):
            return text[:org_end], text[org_end:]
        return stem, suffix

    org_match = re.match(r'(.+?(?:경찰청|경찰대학|경찰학교|위원회|관리소|지원센터|사업본부|연수원|본부|부|처|청|원))(.*)', text)
    if not org_match:
        return text, ''
    return org_match.group(1), org_match.group(2)


def _grade_pattern() -> str:
    return "|".join(sorted((re.escape(grade) for grade in PERSONNEL_GRADES), key=len, reverse=True))


def _extract_new_grade(detail: str) -> str:
    compact = re.sub(r"\s+", "", _clean_pdf_text(detail))
    match = re.search(rf"(?P<grade>{_grade_pattern()})에임함", compact)
    return match.group("grade") if match else ""


def _extract_new_assignment(detail: str) -> str:
    compact = re.sub(r"\s+", "", _clean_pdf_text(detail))
    grade_match = re.search(rf"(?:{_grade_pattern()})에임함", compact)
    search_start = grade_match.end() if grade_match else 0
    move_match = re.search(r"(?P<assignment>.+?)에보함", compact[search_start:])
    if move_match:
        return _clean_pdf_text(move_match.group("assignment"))
    duty_match = re.search(r"(?P<assignment>.+?)근무를명함", compact[search_start:])
    return _clean_pdf_text(duty_match.group("assignment")) if duty_match else ""


def _explicit_retirement(compact_text: str) -> bool:
    if any(keyword in compact_text for keyword in ["퇴직", "정년퇴직", "명예퇴직", "의원면직", "면직", "해임", "파면"]):
        return True
    if "원에의하여그직을면함" in compact_text:
        return False
    return "그직을면함" in compact_text or "직을면함" in compact_text


def _change_tags_from_text(previous_grade: str, new_grade: str, detail: str) -> list[str]:
    compact = re.sub(r"\s+", "", _clean_pdf_text(detail))
    tags: list[str] = []
    has_grade_appointment = bool(re.search(rf"(?:{_grade_pattern()})에임함", compact))
    if "승진" in detail or (has_grade_appointment and (not previous_grade or not new_grade or previous_grade != new_grade)):
        tags.append("승진")
    if any(keyword in compact for keyword in ["전보", "전입", "전출", "보직", "근무를명함", "기관전보", "에보함"]):
        tags.append("전보")
    if not tags and _explicit_retirement(compact):
        tags.append("퇴직")
    return tags


def _change_type_from_tags(tags: list[str], fallback: object = "") -> str:
    if "승진" in tags:
        return "승진"
    if "전보" in tags:
        return "전보"
    if "퇴직" in tags:
        return "퇴직"
    return _personnel_change_type(fallback) or "확인필요"


def _encode_change_tags(tags: object) -> str:
    if isinstance(tags, list):
        return json.dumps([_text(tag) for tag in tags if _text(tag)], ensure_ascii=False)
    value = _text(tags)
    if not value:
        return ""
    if value.startswith("["):
        return value
    return json.dumps([value], ensure_ascii=False)


def _decode_change_tags(value: object) -> list[str]:
    if isinstance(value, list):
        return [_text(tag) for tag in value if _text(tag)]
    text = _text(value)
    if not text:
        return []
    try:
        parsed = json.loads(text)
        if isinstance(parsed, list):
            return [_text(tag) for tag in parsed if _text(tag)]
    except json.JSONDecodeError:
        pass
    return [_text(tag) for tag in re.split(r"[,/·|]+", text) if _text(tag)]

def _personnel_rows_from_pdf(base_row: dict[str, object]) -> list[dict[str, object]]:
    original_url = _text(base_row.get('original_url'))
    if not original_url:
        return []
    try:
        text = _extract_text_from_personnel_pdf(_download_personnel_pdf(original_url))
    except Exception:
        return []
    if not text:
        return []
    compact = re.sub(r'\s+', '', text)
    grade_pattern = _grade_pattern()
    row_pattern = re.compile(rf'(?P<before>[가-힣0-9·㬋ᵾ叕]+?)(?P<grade>{grade_pattern})(?P<name>[가-힣]{{2,4}})\([^)]*\)(?P<detail>.*?)(?P<date>20\d{{2}}\.\d{{1,2}}\.\d{{1,2}}\.)')
    rows = []
    seen = set()
    for index, match in enumerate(row_pattern.finditer(compact), start=1):
        before = _clean_pdf_text(match.group('before'))[-80:]
        previous_department, previous_position = _split_department_position(before)
        previous_grade = match.group('grade')
        detail = _clean_pdf_text(match.group('detail'))
        detail = re.sub(r'[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]{1,6}', '', detail)
        new_grade = _extract_new_grade(detail)
        new_department, new_position = _split_department_position(_extract_new_assignment(detail))
        change_tags = _change_tags_from_text(previous_grade, new_grade, detail)
        change_type = _change_type_from_tags(change_tags, detail)
        name = match.group('name')
        key = (name, previous_grade, match.group('date'))
        if key in seen:
            continue
        seen.add(key)
        personnel_type = change_type or _personnel_type(detail)
        rows.append({
            **base_row,
            'record_id': str(base_row.get('record_id')) + '-' + str(index),
            'published_date': base_row.get('published_date') or match.group('date').rstrip('.'),
            'department': new_department or previous_department,
            'grade': new_grade or previous_grade,
            'position': new_position or previous_position,
            'previous_department': previous_department,
            'previous_position': previous_position,
            'previous_grade': previous_grade,
            'new_department': new_department,
            'new_position': new_position,
            'new_grade': new_grade,
            'change_tags': _encode_change_tags(change_tags),
            'raw_appointment_text': " ".join([before, previous_grade, name, detail, match.group('date')]).strip(),
            'person_name': name,
            'appointment_detail': detail or base_row.get('title', ''),
            'effective_date': match.group('date').rstrip('.'),
            'personnel_type': personnel_type,
            'change_type': change_type,
            'parse_status': 'structured_pdf',
        })
    return rows

def _personnel_parse_status(row: dict[str, object]) -> str:
    if any(_text(row.get(field)) for field in ['department', 'grade', 'position', 'person_name', 'appointment_detail']):
        return 'structured'
    return 'needs_pdf_parse'


def _personnel_change_type(text: object) -> str:
    value = _text(text)
    if not value:
        return ""
    compact = re.sub(r"\s+", "", value)
    if value in {"기타", "인사", "확인필요"}:
        return "확인필요"
    if "원에의하여그직을면함" in compact and "에임함" not in compact:
        return "확인필요"

    promotion_grade_pattern = _grade_pattern()
    has_grade_appointment = bool(re.search(rf"(?:{promotion_grade_pattern})에임함", compact))
    if "승진" in value or has_grade_appointment:
        return "승진"

    if any(keyword in compact for keyword in ["전보", "전입", "전출", "보직", "근무를명함", "기관전보", "에보함"]):
        return "전보"

    retirement_keywords = ["퇴직", "정년퇴직", "명예퇴직", "의원면직", "해임", "파면"]
    dismissal_without_promotion = (
        "면직" in compact
        or ("그직을면함" in compact and "원에의하여그직을면함" not in compact)
        or ("직을면함" in compact and "원에의하여그직을면함" not in compact)
    )
    if any(keyword in compact for keyword in retirement_keywords) or dismissal_without_promotion:
        return "퇴직"

    if any(keyword in compact for keyword in ["신규", "채용", "임용", "임명", "임함"]):
        return "신규채용"
    return value or "확인필요"


def _personnel_department_from_row(row: dict[str, object]) -> str:
    for key in ["new_department", "department", "new_org_full", "previous_department", "previous_org_full", "organization"]:
        value = _text(row.get(key))
        if value:
            return value
    parts = []
    for key in ["new_agency", "new_department_1", "new_department_2", "new_department_3", "new_department_4"]:
        value = _text(row.get(key))
        if value:
            parts.append(value)
    if parts:
        return " ".join(parts)
    parts = []
    for key in ["previous_agency", "previous_department_1", "previous_department_2", "previous_department_3", "previous_department_4"]:
        value = _text(row.get(key))
        if value:
            parts.append(value)
    return " ".join(parts)


def _personnel_position_from_row(row: dict[str, object]) -> str:
    return _text(row.get("new_position")) or _text(row.get("position")) or _text(row.get("previous_position"))


def _personnel_grade_from_row(row: dict[str, object]) -> str:
    return _text(row.get("new_grade")) or _text(row.get("grade")) or _text(row.get("previous_grade"))


def _ensure_personnel_person_fields(row: dict[str, object]) -> dict[str, object]:
    row = dict(row)
    row["previous_department"] = _text(row.get("previous_department")) or _text(row.get("previous_org_full"))
    row["previous_position"] = _text(row.get("previous_position"))
    row["previous_grade"] = _text(row.get("previous_grade"))
    row["new_department"] = _text(row.get("new_department")) or _text(row.get("new_org_full"))
    row["new_position"] = _text(row.get("new_position"))
    row["new_grade"] = _text(row.get("new_grade"))
    if not row["new_department"] and _text(row.get("department")):
        row["new_department"] = _text(row.get("department"))
    if not row["new_position"] and _text(row.get("position")):
        row["new_position"] = _text(row.get("position"))
    if not row["new_grade"] and _text(row.get("grade")):
        row["new_grade"] = _text(row.get("grade"))

    tags = _decode_change_tags(row.get("change_tags"))
    if not tags:
        tags = _change_tags_from_text(
            row["previous_grade"],
            row["new_grade"],
            _text(row.get("appointment_detail")) or _text(row.get("content")) or _text(row.get("personnel_type")),
        )
    is_retirement = "퇴직" in tags or "퇴직" in _text(row.get("change_type")) or "면직" in _text(row.get("personnel_type"))
    change_type = _text(row.get("change_type"))
    if not change_type or change_type in {"기타", "인사", "확인필요"}:
        change_type = _change_type_from_tags(tags,
            _text(row.get("appointment_detail")) or _text(row.get("content")) or _text(row.get("personnel_type"))
        )
    row["change_tags"] = _encode_change_tags(tags or ([change_type] if change_type and change_type != "확인필요" else []))
    row["change_type"] = change_type
    row["personnel_type"] = _text(row.get("personnel_type")) or change_type
    if row["personnel_type"] in {"기타", "인사", "확인필요"} and change_type != "확인필요":
        row["personnel_type"] = change_type
    row["person_name"] = _text(row.get("person_name"))
    if is_retirement:
        row["new_department"] = ""
        row["new_position"] = ""
        row["new_grade"] = ""
    row["department"] = _personnel_department_from_row(row)
    row["position"] = _personnel_position_from_row(row)
    row["grade"] = _personnel_grade_from_row(row)
    row["appointment_detail"] = _text(row.get("appointment_detail")) or _text(row.get("content")) or _text(row.get("title"))
    row["raw_appointment_text"] = _text(row.get("raw_appointment_text")) or _text(row.get("raw_text")) or row["appointment_detail"]
    row["effective_date"] = _text(row.get("effective_date")) or _text(row.get("appointment_date")) or _text(row.get("published_date"))
    row["parse_status"] = _text(row.get("parse_status")) or _personnel_parse_status(row)
    return row


def _parser_event_to_current_row(base_row: dict[str, object], event: dict[str, object], index: int) -> dict[str, object]:
    row = {
        **base_row,
        "record_id": f"{_text(base_row.get('record_id')) or 'personnel'}-parsed-{index}",
        "published_date": _text(event.get("published_date")) or _text(base_row.get("published_date")),
        "title": _text(event.get("source_title")) or _text(base_row.get("title")),
        "organization": _text(event.get("new_agency")) or _text(event.get("previous_agency")) or _text(base_row.get("organization")),
        "personnel_type": _text(event.get("personnel_type")) or _text(base_row.get("personnel_type")),
        "person_name": _text(event.get("person_name")),
        "previous_department": _text(event.get("previous_org_full")) or _personnel_department_from_row({
            "previous_agency": event.get("previous_agency"),
            "previous_department_1": event.get("previous_department_1"),
            "previous_department_2": event.get("previous_department_2"),
            "previous_department_3": event.get("previous_department_3"),
            "previous_department_4": event.get("previous_department_4"),
        }),
        "previous_position": _text(event.get("previous_position")),
        "previous_grade": _text(event.get("previous_grade")),
        "new_department": _text(event.get("new_org_full")) or _personnel_department_from_row(event),
        "new_position": _text(event.get("new_position")),
        "new_grade": _text(event.get("new_grade")),
        "change_tags": _encode_change_tags(event.get("change_tags")),
        "appointment_detail": _text(event.get("appointment_detail")) or _text(event.get("raw_summary")),
        "effective_date": _text(event.get("appointment_date")) or _text(base_row.get("published_date")),
        "content": _text(event.get("raw_text")) or _text(base_row.get("content")),
        "raw_appointment_text": _text(event.get("raw_text")) or _text(base_row.get("content")),
        "detail_url": _text(event.get("source_url")) or _text(base_row.get("detail_url")),
        "original_url": _text(event.get("source_url")) or _text(base_row.get("original_url")),
        "parse_status": "structured_parser" if _text(event.get("person_name")) else "fallback_parser",
    }
    tags = _decode_change_tags(row.get("change_tags"))
    row["change_type"] = _change_type_from_tags(tags, _text(event.get("personnel_type")) or row["appointment_detail"])
    return _ensure_personnel_person_fields(row)


def _parse_personnel_rows_with_parser(rows: list[dict[str, object]]) -> tuple[list[dict[str, object]], dict[str, int]]:
    stats = {
        "collected_count": len(rows),
        "parser_success_count": 0,
        "person_record_count": 0,
        "fallback_record_count": 0,
    }
    try:
        from services.government_personnel_parser import normalize_government_personnel_rows
    except Exception as exc:
        print(f"[정부 인사 파서] government_personnel_parser.py import 실패: {exc}")
        normalized = [_ensure_personnel_person_fields(row) for row in rows]
        stats["person_record_count"] = sum(1 for row in normalized if _text(row.get("person_name")))
        stats["fallback_record_count"] = len(normalized) - stats["person_record_count"]
        return normalized, stats

    parsed_rows: list[dict[str, object]] = []
    for base_index, row in enumerate(rows, start=1):
        base_row = _ensure_personnel_person_fields(row)
        if _text(base_row.get("person_name")):
            parsed_rows.append(base_row)
            continue
        try:
            events = normalize_government_personnel_rows([base_row])
        except Exception:
            events = []
        structured_events = [event for event in events if _text(event.get("person_name"))]
        if structured_events:
            stats["parser_success_count"] += len(structured_events)
            for event_index, event in enumerate(structured_events, start=1):
                parsed_rows.append(_parser_event_to_current_row(base_row, event, (base_index * 1000) + event_index))
        else:
            parsed_rows.append(base_row)

    stats["person_record_count"] = sum(1 for row in parsed_rows if _text(row.get("person_name")))
    stats["parser_success_count"] = max(stats["parser_success_count"], stats["person_record_count"])
    stats["fallback_record_count"] = len(parsed_rows) - stats["person_record_count"]
    person_rows = [row for row in parsed_rows if _text(row.get("person_name"))]
    promotion_rows = [row for row in person_rows if _display_tag_match(row, "승진")]
    transfer_rows = [row for row in person_rows if _display_tag_match(row, "전보")]
    promotion_transfer_rows = [row for row in person_rows if _display_tag_match(row, "승진") and _display_tag_match(row, "전보")]
    retirement_rows = [row for row in person_rows if _display_tag_match(row, "퇴직")]
    previous_success = sum(
        1
        for row in person_rows
        if _text(row.get("previous_department")) or _text(row.get("previous_position")) or _text(row.get("previous_grade"))
    )
    new_success = sum(
        1
        for row in person_rows
        if _text(row.get("new_department")) or _text(row.get("new_position")) or _text(row.get("new_grade"))
    )
    denominator = max(len(person_rows), 1)
    stats.update(
        {
            "promotion_count": len(promotion_rows),
            "transfer_count": len(transfer_rows),
            "promotion_transfer_count": len(promotion_transfer_rows),
            "retirement_count": len(retirement_rows),
            "previous_success_rate": round(previous_success / denominator * 100, 1),
            "new_success_rate": round(new_success / denominator * 100, 1),
        }
    )
    return parsed_rows, stats


def _display_tag_match(row: dict[str, object], tag: str) -> bool:
    tags = _decode_change_tags(row.get("change_tags"))
    return tag in tags or tag in _text(row.get("change_type")) or tag in _text(row.get("personnel_type"))

def _normalize_personnel_df(raw_df: pd.DataFrame) -> pd.DataFrame:
    normalized_rows: list[dict[str, object]] = []
    for idx, raw_row in raw_df.fillna("").iterrows():
        row = raw_row.to_dict()
        title = _first_value(row, ["title", "sj", "ttl", "gwanboSj", "cntntSj", "관보제목", "제목"])
        organization = _first_value(row, ["pblcnInst", "pblcnSearch", "pblcnOrg", "pblcnInstNm", "publisher", "deptNm", "organNm", "발행기관", "기관명"])
        law_name = _first_value(row, ["lawNm", "lawNmSearch", "lawName", "basisLawNm", "근거법령", "법령명"])
        published_date = _first_value(row, ["pblcnDt", "pblcnDate", "pblcnYmd", "hopePblictDt", "reqDt", "date", "발행일자", "발행일"])
        content = _first_value(row, ["content", "cn", "cntntCn", "personnelCn", "detail", "본문", "내용", "인사내용"])
        detail_url = _first_value(row, ["detailUrl", "dtlUrl", "link", "url", "cntntUrl", "상세URL"])
        original_url = _first_value(row, ["originalUrl", "orginlUrl", "fileUrl", "pdfUrl", "pdfFilePath", "atchFileUrl", "원문URL"])
        record_id = _first_value(row, ["id", "seq", "docId", "noticeId", "gwanboId", "cntntSeqNo", "관리번호"]) or f"personnel-{idx + 1}"
        combined_text = " ".join([title, organization, law_name, content])
        personnel_type = _personnel_type(combined_text)
        if personnel_type == "기타":
            personnel_type = _first_value(row, ["cmplatSeNm"]) or personnel_type
        if original_url.startswith("/"):
            original_url = f"https://www.gwanbo.go.kr{original_url}"

        normalized = {
            "record_id": record_id,
            "published_date": published_date,
            "title": title or content[:80],
            "organization": organization,
            "law_name": law_name,
            "personnel_type": personnel_type,
            "change_type": _personnel_change_type(personnel_type or content or title),
            "person_name": _first_value(row, ["person_name", "name", "성명", "이름"]),
            "department": _first_value(row, ["department", "dept", "소속", "부서"]),
            "position": _first_value(row, ["position", "직위", "보직"]),
            "grade": _first_value(row, ["grade", "직급", "계급"]),
            "previous_department": _first_value(row, ["previous_department", "previous_org_full", "전소속"]),
            "previous_position": _first_value(row, ["previous_position", "전직위"]),
            "previous_grade": _first_value(row, ["previous_grade", "전직급"]),
            "new_department": _first_value(row, ["new_department", "new_org_full", "신소속"]),
            "new_position": _first_value(row, ["new_position", "신직위"]),
            "new_grade": _first_value(row, ["new_grade", "신직급"]),
            "change_tags": _first_value(row, ["change_tags"]),
            "raw_appointment_text": _first_value(row, ["raw_appointment_text", "raw_text", "원문텍스트"]),
            "appointment_detail": _first_value(row, ["appointment_detail", "인사내용", "detail", "content"]),
            "effective_date": _first_value(row, ["effective_date", "appointment_date", "발령일", "임용일"]) or published_date,
            "content": content,
            "detail_url": detail_url,
            "original_url": original_url,
            "updated_at": _now_text(),
            "parse_status": "",
        }
        normalized = _ensure_personnel_person_fields(normalized)
        pdf_rows = _personnel_rows_from_pdf(normalized)
        if pdf_rows:
            normalized_rows.extend(_ensure_personnel_person_fields(pdf_row) for pdf_row in pdf_rows)
        else:
            normalized_rows.append({**normalized, **{f"raw_{key}": value for key, value in row.items()}})

    if not normalized_rows:
        return pd.DataFrame(columns=PERSONNEL_CURRENT_COLUMNS)
    parsed_rows, stats = _parse_personnel_rows_with_parser(normalized_rows)
    print(f"[정부 인사] 수집 건수: {stats['collected_count']:,}")
    print(f"[정부 인사] 파싱 성공 건수: {stats['parser_success_count']:,}")
    print(f"[정부 인사] 사람 단위 레코드 수: {stats['person_record_count']:,}")
    print(f"[정부 인사] Fallback 레코드 수: {stats['fallback_record_count']:,}")
    print(f"[정부 인사] 승진 수: {stats.get('promotion_count', 0):,}")
    print(f"[정부 인사] 전보 수: {stats.get('transfer_count', 0):,}")
    print(f"[정부 인사] 승진+전보 수: {stats.get('promotion_transfer_count', 0):,}")
    print(f"[정부 인사] 퇴직 수: {stats.get('retirement_count', 0):,}")
    print(f"[정부 인사] previous_* 추출 성공률: {stats.get('previous_success_rate', 0):.1f}%")
    print(f"[정부 인사] new_* 추출 성공률: {stats.get('new_success_rate', 0):.1f}%")
    return pd.DataFrame(parsed_rows).drop_duplicates("record_id", keep="last")


def _request_personnel_api(
    req_from: str,
    req_to: str,
    search: str = "",
    pblcn_search: str = "",
    law_nm_search: str = "",
    page_size: int = 100,
    max_pages: int = 10,
) -> pd.DataFrame:
    service_key = _personnel_api_key()
    if not service_key:
        raise RuntimeError("정부 인사 API 인증키가 설정되어 있지 않습니다.")

    errors: list[str] = []
    for base_url in _personnel_api_urls():
        rows: list[dict[str, object]] = []
        for type_param in ["_type", "type"]:
            response_type = "json"
            for req_from_value in _date_variants(req_from):
                for req_to_value in _date_variants(req_to):
                    rows = []
                    try:
                        for page in range(1, max_pages + 1):
                            request_params = {
                                "serviceKey": service_key,
                                "pageNo": page,
                                "pageSize": page_size,
                                "reqFrom": req_from_value,
                                "reqTo": req_to_value,
                                "search": search,
                                "pblcnSearch": pblcn_search,
                                "lawNmSearch": law_nm_search,
                                type_param: response_type,
                            }
                            query = urlencode(request_params, safe="%")
                            request = urllib.request.Request(f"{base_url}?{query}", headers={"User-Agent": "GR Radar data updater"})
                            with urlopen(request, timeout=15) as response:
                                body = response.read().decode("utf-8", errors="replace").strip()

                            try:
                                payload = json.loads(body)
                                page_rows = _extract_personnel_items(payload)
                            except json.JSONDecodeError:
                                root = ET.fromstring(body)
                                page_rows = [_flatten_xml_item(item) for item in root.findall(".//item")]

                            if not page_rows:
                                break
                            rows.extend(page_rows)
                            if len(page_rows) < page_size:
                                break
                    except urllib.error.HTTPError as exc:
                        body = exc.read().decode("utf-8", errors="replace")[:220].strip()
                        errors.append(f"{base_url} ({type_param}, {req_from_value}~{req_to_value}): HTTP {exc.code} {body}")
                        continue
                    except Exception as exc:
                        errors.append(f"{base_url} ({type_param}, {req_from_value}~{req_to_value}): {exc}")
                        continue

                    return _normalize_personnel_df(pd.DataFrame(rows))

    sample = " / ".join(errors[:4])
    raise RuntimeError(sample or "정부 인사 API 응답을 가져오지 못했습니다.")


def load_update_log() -> dict:
    if not UPDATE_LOG_FILE.exists():
        return {}
    try:
        return json.loads(UPDATE_LOG_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def save_update_log(log: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPDATE_LOG_FILE.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")


def get_last_update_status(data_name: str | None = None):
    log = load_update_log()
    if data_name:
        return log.get(data_name, {})
    return log


def should_update_data(data_name: str, interval_hours: int) -> bool:
    item = load_update_log().get(data_name, {})
    last_updated = item.get("last_updated", "")
    if not last_updated:
        return True
    parsed = pd.to_datetime(last_updated, errors="coerce")
    if pd.isna(parsed):
        return True
    return _now() - parsed.to_pydatetime() >= timedelta(hours=interval_hours)


def _status_entry(data_name: str, status: str, diff: dict | None = None, message: str = "") -> dict:
    diff = diff or {}
    return {
        "last_updated": _now_text(),
        "status": status,
        "added": int(diff.get("added_count", 0) or 0),
        "updated": int(diff.get("updated_count", 0) or 0),
        "deleted": int(diff.get("deleted_count", 0) or 0),
        "message": message or f"{DATA_LABELS.get(data_name, data_name)} 업데이트 {status}",
    }


def _save_one_log(data_name: str, entry: dict) -> dict:
    log = load_update_log()
    log[data_name] = entry
    save_update_log(log)
    return entry


def _normalize_key_df(df: pd.DataFrame, key_columns: list[str]) -> pd.DataFrame:
    normalized = df.copy().fillna("")
    for col in key_columns:
        if col not in normalized.columns:
            normalized[col] = ""
    if normalized.empty:
        normalized["_compare_key"] = pd.Series(dtype=str)
        normalized["_row_hash"] = pd.Series(dtype=str)
        return normalized
    normalized["_compare_key"] = normalized[key_columns].astype(str).apply(lambda row: "|".join(row), axis=1)
    value_columns = [col for col in normalized.columns if col != "_compare_key"]
    normalized["_row_hash"] = normalized[value_columns].astype(str).apply(lambda row: "|".join(row), axis=1)
    normalized = normalized[normalized["_compare_key"].astype(str).str.strip() != ""]
    return normalized.drop_duplicates("_compare_key", keep="last")


def compare_dataframes(old_df: pd.DataFrame, new_df: pd.DataFrame, key_columns: list[str]) -> dict:
    old_norm = _normalize_key_df(old_df, key_columns)
    new_norm = _normalize_key_df(new_df, key_columns)

    old_keys = set(old_norm["_compare_key"]) if not old_norm.empty else set()
    new_keys = set(new_norm["_compare_key"]) if not new_norm.empty else set()
    added_keys = new_keys - old_keys
    deleted_keys = old_keys - new_keys
    common_keys = old_keys & new_keys

    old_hashes = old_norm.set_index("_compare_key")["_row_hash"].to_dict() if not old_norm.empty else {}
    new_hashes = new_norm.set_index("_compare_key")["_row_hash"].to_dict() if not new_norm.empty else {}
    updated_keys = {key for key in common_keys if old_hashes.get(key) != new_hashes.get(key)}

    added_rows = new_norm[new_norm["_compare_key"].isin(added_keys)].drop(columns=["_compare_key", "_row_hash"], errors="ignore")
    updated_rows = new_norm[new_norm["_compare_key"].isin(updated_keys)].drop(columns=["_compare_key", "_row_hash"], errors="ignore")
    deleted_rows = old_norm[old_norm["_compare_key"].isin(deleted_keys)].drop(columns=["_compare_key", "_row_hash"], errors="ignore")

    return {
        "added_count": len(added_rows),
        "updated_count": len(updated_rows),
        "deleted_count": len(deleted_rows),
        "added_rows": added_rows,
        "updated_rows": updated_rows,
        "deleted_rows": deleted_rows,
    }


def _key_columns(df: pd.DataFrame, preferred: list[str], fallback: list[str]) -> list[str]:
    return preferred if all(col in df.columns for col in preferred) else fallback


def _record_success(data_name: str, old_df: pd.DataFrame, new_df: pd.DataFrame, path: Path, key_columns: list[str], message: str) -> dict:
    diff = compare_dataframes(old_df, new_df, key_columns)
    _write_csv(path, new_df)
    return _save_one_log(data_name, _status_entry(data_name, "success", diff, message))


def _record_failed(data_name: str, message: str) -> dict:
    return _save_one_log(data_name, _status_entry(data_name, "failed", {}, f"마지막 업데이트 실패, 기존 데이터 사용 중: {message}"))


def update_members_data(force: bool = False) -> dict:
    data_name = "members"
    if not force and not should_update_data(data_name, UPDATE_INTERVALS[data_name]):
        return get_last_update_status(data_name)
    old_df = _read_csv(MEMBERS_FILE)
    try:
        new_df = _request_open_assembly("nwvrqwxyaytdsfvhu", {"AGE": 22, "pSize": 300}, max_pages=1)
        key_columns = _key_columns(new_df, ["MONA_CD"], ["HG_NM", "ORIG_NM", "POLY_NM"])
        return _record_success(data_name, old_df, new_df, MEMBERS_FILE, key_columns, "의원 데이터 업데이트 완료")
    except Exception as exc:
        return _record_failed(data_name, str(exc))


def update_committees_data(force: bool = False) -> dict:
    data_name = "committees"
    if not force and not should_update_data(data_name, UPDATE_INTERVALS[data_name]):
        return get_last_update_status(data_name)
    old_df = _read_csv(COMMITTEES_FILE)
    try:
        new_df = _request_open_assembly("nxrvzonlafugpqjuh", {"pSize": 300}, max_pages=1)
        key_columns = _key_columns(new_df, ["COMMITTEE_NAME", "HG_NM"], ["committee_name", "member_name"])
        return _record_success(data_name, old_df, new_df, COMMITTEES_FILE, key_columns, "상임위 데이터 업데이트 완료")
    except Exception as exc:
        return _record_failed(data_name, str(exc))


def _role_rank(role: str) -> int:
    for label, rank in ROLE_RANK.items():
        if label in _text(role):
            return rank
    return 0


def _staff_col(df: pd.DataFrame, *names: str) -> str:
    for name in names:
        if name in df.columns:
            return name
    return ""


def _build_staff_changes(old_df: pd.DataFrame, new_df: pd.DataFrame) -> pd.DataFrame:
    if old_df.empty and new_df.empty:
        return pd.DataFrame(columns=["change_date", "change_type", "name", "before_org", "after_org", "before_position", "after_position", "related_member", "related_committee"])

    name_col = _staff_col(new_df, "staff_name", "name") or _staff_col(old_df, "staff_name", "name")
    office_col = _staff_col(new_df, "member_name", "office") or _staff_col(old_df, "member_name", "office")
    position_col = _staff_col(new_df, "position", "staff_role") or _staff_col(old_df, "position", "staff_role")
    committee_col = _staff_col(new_df, "committee") or _staff_col(old_df, "committee")
    if not name_col:
        return pd.DataFrame()

    key_columns = [col for col in [name_col, office_col, position_col] if col]
    diff = compare_dataframes(old_df, new_df, key_columns)
    changes: list[dict[str, str]] = []
    today = _now().strftime("%Y-%m-%d")

    for _, row in diff["added_rows"].iterrows():
        changes.append(
            {
                "change_date": today,
                "change_type": "신규 채용",
                "name": _text(row.get(name_col)),
                "before_org": "",
                "after_org": _text(row.get(office_col)),
                "before_position": "",
                "after_position": _text(row.get(position_col)),
                "related_member": _text(row.get(office_col)),
                "related_committee": _text(row.get(committee_col)),
            }
        )

    for _, row in diff["deleted_rows"].iterrows():
        changes.append(
            {
                "change_date": today,
                "change_type": "퇴직",
                "name": _text(row.get(name_col)),
                "before_org": _text(row.get(office_col)),
                "after_org": "",
                "before_position": _text(row.get(position_col)),
                "after_position": "",
                "related_member": _text(row.get(office_col)),
                "related_committee": _text(row.get(committee_col)),
            }
        )

    if not old_df.empty and not new_df.empty and office_col:
        old_by_name = old_df.fillna("").drop_duplicates(name_col, keep="last").set_index(name_col)
        new_by_name = new_df.fillna("").drop_duplicates(name_col, keep="last").set_index(name_col)
        for name in set(old_by_name.index) & set(new_by_name.index):
            before = old_by_name.loc[name]
            after = new_by_name.loc[name]
            before_office = _text(before.get(office_col))
            after_office = _text(after.get(office_col))
            before_position = _text(before.get(position_col))
            after_position = _text(after.get(position_col))
            before_committee = _text(before.get(committee_col))
            after_committee = _text(after.get(committee_col))
            if before_office and after_office and before_office != after_office:
                change_type = "상임위 관련 이동" if before_committee != after_committee else "의원실 이동"
            elif before_position != after_position and _role_rank(after_position) > _role_rank(before_position):
                change_type = "승진"
            elif before_committee != after_committee:
                change_type = "상임위 관련 이동"
            else:
                continue
            changes.append(
                {
                    "change_date": today,
                    "change_type": change_type,
                    "name": _text(name),
                    "before_org": before_office,
                    "after_org": after_office,
                    "before_position": before_position,
                    "after_position": after_position,
                    "related_member": after_office or before_office,
                    "related_committee": after_committee or before_committee,
                }
            )

    return pd.DataFrame(changes).drop_duplicates() if changes else pd.DataFrame()


def _build_staff_master_from_members(members_df: pd.DataFrame) -> pd.DataFrame:
    columns = ["staff_name", "position", "member_name", "party", "district", "committee", "MONA_CD"]
    if members_df.empty:
        return pd.DataFrame(columns=columns)

    role_fields = [
        ("STAFF", "보좌관"),
        ("SECRETARY", "선임비서관"),
        ("SECRETARY2", "비서관"),
    ]
    rows: list[dict[str, str]] = []
    for _, member in members_df.fillna("").iterrows():
        member_name = _clean_staff_name(member.get("HG_NM"))
        if not member_name:
            continue
        committee = _text(member.get("CMITS")) or _text(member.get("CMIT_NM"))
        base = {
            "member_name": member_name,
            "party": _text(member.get("POLY_NM")),
            "district": _text(member.get("ORIG_NM")),
            "committee": committee,
            "MONA_CD": _text(member.get("MONA_CD")),
        }
        for field, position in role_fields:
            for staff_name in _split_staff_names(member.get(field)):
                rows.append(
                    {
                        "staff_name": staff_name,
                        "position": position,
                        **base,
                    }
                )

    staff_df = pd.DataFrame(rows, columns=columns)
    if staff_df.empty:
        return pd.DataFrame(columns=columns)
    staff_df = staff_df[
        staff_df["staff_name"].astype(str).str.strip().ne("")
        & staff_df["member_name"].astype(str).str.strip().ne("")
    ].copy()
    staff_df = staff_df.drop_duplicates(["MONA_CD", "position", "staff_name"], keep="first")
    return staff_df[columns].reset_index(drop=True)


def _expected_staff_rows_from_members(members_df: pd.DataFrame) -> pd.DataFrame:
    return _build_staff_master_from_members(members_df)


def _validate_staff_master_from_members(members_df: pd.DataFrame, staff_df: pd.DataFrame) -> list[dict[str, str]]:
    expected = _expected_staff_rows_from_members(members_df)
    if expected.empty:
        print("[staff_master 검증] members_current.csv에서 전개할 보좌진 데이터가 없습니다.")
        return []

    actual = staff_df.fillna("").copy()
    for col in ["staff_name", "position", "member_name", "MONA_CD"]:
        if col not in actual.columns:
            actual[col] = ""

    expected_keys = expected[["MONA_CD", "position", "staff_name", "member_name"]].astype(str).apply(tuple, axis=1)
    actual_key_set = set(actual[["MONA_CD", "position", "staff_name", "member_name"]].astype(str).apply(tuple, axis=1))
    missing_rows = expected.loc[[key not in actual_key_set for key in expected_keys]].copy()

    missing: list[dict[str, str]] = []
    if not missing_rows.empty:
        for _, row in missing_rows.iterrows():
            missing.append(
                {
                    "member_name": _text(row.get("member_name")),
                    "MONA_CD": _text(row.get("MONA_CD")),
                    "position": _text(row.get("position")),
                    "staff_name": _text(row.get("staff_name")),
                }
            )
        print("[staff_master 검증] 원본에는 있으나 staff_master.csv에 없는 보좌진:")
        for row in missing:
            print(
                f"- {row['member_name']}({row['MONA_CD']}) "
                f"{row['position']} {row['staff_name']}"
            )
    else:
        print("[staff_master 검증] 원본 대비 누락 보좌진 없음")
    return missing


def _print_staff_master_validation_log(members_df: pd.DataFrame, staff_df: pd.DataFrame) -> list[dict[str, str]]:
    total_count = len(staff_df)
    max_staff_count = 0
    if not staff_df.empty and "MONA_CD" in staff_df.columns:
        max_staff_count = int(staff_df.groupby("MONA_CD").size().max())

    ahn_mask = pd.Series(False, index=staff_df.index)
    if not staff_df.empty:
        if "MONA_CD" in staff_df.columns:
            ahn_mask = ahn_mask | staff_df["MONA_CD"].astype(str).eq("XEF29171")
        if "member_name" in staff_df.columns:
            ahn_mask = ahn_mask | staff_df["member_name"].astype(str).eq("안호영")
    ahn_staff = staff_df[ahn_mask].copy() if not staff_df.empty else pd.DataFrame()
    ahn_list = []
    if not ahn_staff.empty:
        ahn_list = [
            f"{row.get('staff_name', '')}({row.get('position', '')})"
            for _, row in ahn_staff.iterrows()
        ]
    has_seong = bool(
        not ahn_staff.empty
        and ahn_staff["staff_name"].astype(str).str.strip().eq("성도영").any()
    )

    print(f"[staff_master 생성] 전체 보좌진 행 수: {total_count:,}")
    print(f"[staff_master 생성] 의원별 최대 보좌진 수: {max_staff_count:,}")
    print(f"[staff_master 생성] 안호영 의원실 보좌진 목록: {', '.join(ahn_list) if ahn_list else '데이터 없음'}")
    print(f"[staff_master 생성] 성도영 포함 여부: {'예' if has_seong else '아니오'}")
    return _validate_staff_master_from_members(members_df, staff_df)


def _empty_staff_changes_df() -> pd.DataFrame:
    return pd.DataFrame(columns=["change_date", "change_type", "name", "before_org", "after_org", "before_position", "after_position", "related_member", "related_committee"])


def _staff_events_to_changes(events_df: pd.DataFrame) -> pd.DataFrame:
    if events_df.empty:
        return _empty_staff_changes_df()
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
    rows = []
    for _, event in events_df.fillna("").iterrows():
        rows.append(
            {
                "change_date": _text(event.get("event_date")),
                "change_type": labels.get(_text(event.get("event_type")), _text(event.get("event_type"))),
                "name": _text(event.get("staff_name")),
                "before_org": _text(event.get("before_member_name")),
                "after_org": _text(event.get("after_member_name")),
                "before_position": _text(event.get("before_role")),
                "after_position": _text(event.get("after_role")),
                "related_member": _text(event.get("after_member_name")) or _text(event.get("before_member_name")),
                "related_committee": _text(event.get("committee")),
            }
        )
    return pd.DataFrame(rows, columns=_empty_staff_changes_df().columns).drop_duplicates().reset_index(drop=True)


def update_staff_data(force: bool = False) -> dict:
    data_name = "staff"
    if not force and not should_update_data(data_name, UPDATE_INTERVALS[data_name]):
        return get_last_update_status(data_name)
    old_df = _read_csv(STAFF_FILE)
    try:
        members_df = _read_csv(MEMBERS_FILE)
        new_df = _build_staff_master_from_members(members_df)
        missing_rows = _print_staff_master_validation_log(members_df, new_df)
        key_columns = ["staff_name", "member_name", "position", "MONA_CD"]
        diff = compare_dataframes(old_df, new_df, key_columns)
        _write_csv(STAFF_FILE, new_df)

        from staff_monitor import (
            EVENT_COLUMNS,
            compare_staff_snapshots,
            load_staff_events,
            load_latest_staff_snapshot,
            load_previous_staff_snapshot,
            merge_staff_events,
            save_staff_events,
            save_staff_snapshot_if_changed,
        )

        snapshot_path, snapshot_created = save_staff_snapshot_if_changed(new_df)
        previous_snapshot = load_previous_staff_snapshot()
        latest_snapshot = load_latest_staff_snapshot()
        existing_events = load_staff_events()
        new_events = pd.DataFrame(columns=EVENT_COLUMNS)

        if previous_snapshot.empty or latest_snapshot.empty:
            events = existing_events if not existing_events.empty else save_staff_events(pd.DataFrame(columns=EVENT_COLUMNS))
            message = "보좌진 데이터 업데이트 완료 - 초기 스냅샷 생성, 비교 대상 없음"
        elif not snapshot_created:
            if existing_events.empty:
                detected_events = compare_staff_snapshots(previous_snapshot, latest_snapshot)
                events, new_events = merge_staff_events(detected_events)
                message = "보좌진 데이터 업데이트 완료 - 실질 변경 없음, 기존 이벤트 파일 복구"
            else:
                events = existing_events
                message = "보좌진 데이터 업데이트 완료 - 실질 변경 없음, 신규 감지 이벤트 없음"
        else:
            detected_events = compare_staff_snapshots(previous_snapshot, latest_snapshot)
            events, new_events = merge_staff_events(detected_events)
            if new_events.empty:
                message = "보좌진 데이터 업데이트 완료 - 신규 감지 이벤트 없음"
            else:
                message = f"보좌진 데이터 업데이트 완료 - 신규 보좌진 변동 {len(new_events):,}건 감지"

        _write_csv(STAFF_CHANGES_FILE, _staff_events_to_changes(events))

        if missing_rows:
            message += f" (누락 의심 {len(missing_rows):,}건 확인 필요)"
        entry = _status_entry(data_name, "success", diff, message)
        entry["snapshot_path"] = str(snapshot_path or "")
        entry["new_event_count"] = int(len(new_events))
        entry["total_event_count"] = int(len(events))
        entry["event_count"] = int(len(events))
        return _save_one_log(data_name, entry)
    except Exception as exc:
        return _record_failed(data_name, str(exc))


def update_schedule_data(force: bool = False) -> dict:
    data_name = "schedule"
    if not force and not should_update_data(data_name, UPDATE_INTERVALS[data_name]):
        return get_last_update_status(data_name)
    old_df = _read_csv(SCHEDULE_FILE)
    try:
        if not force and not _api_key():
            diff = compare_dataframes(old_df, old_df, ["date", "time", "title"] if not old_df.empty else ["key"])
            return _save_one_log(
                data_name,
                _status_entry(
                    data_name,
                    "failed",
                    diff,
                    "마지막 업데이트 실패, 기존 데이터 사용 중: ASSEMBLY_API_KEY가 없어 자동 일정 업데이트를 건너뜁니다.",
                ),
            )
        from schedule_loader import refresh_schedule

        new_df = refresh_schedule()
        key_columns = _key_columns(new_df, ["date", "time", "title"], ["key"])
        return _record_success(data_name, old_df, new_df, SCHEDULE_FILE, key_columns, "일정 데이터 업데이트 완료")
    except Exception as exc:
        return _record_failed(data_name, str(exc))


def _risk_flag(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    result = df.copy().fillna("")
    text = result.astype(str).agg(" ".join, axis=1)
    result["risk_keyword_matched"] = text.map(lambda value: ", ".join([kw for kw in RISK_KEYWORDS if kw.lower() in value.lower()]))
    result["risk_level"] = result["risk_keyword_matched"].map(lambda value: "높음" if value else "낮음")
    return result


def update_bills_data(force: bool = False) -> dict:
    data_name = "bills"
    if not force and not should_update_data(data_name, UPDATE_INTERVALS[data_name]):
        return get_last_update_status(data_name)
    old_df = _read_csv(BILLS_FILE)
    try:
        new_df = old_df.copy()
        if new_df.empty:
            new_df = pd.DataFrame(columns=["bill_id", "bill_name", "proposer", "propose_date", "committee", "risk_keyword_matched", "risk_level"])
        new_df = _risk_flag(new_df)
        key_columns = _key_columns(new_df, ["bill_id"], ["bill_name", "proposer", "propose_date"])
        return _record_success(data_name, old_df, new_df, BILLS_FILE, key_columns, "법안 데이터 업데이트 구조 확인 완료")
    except Exception as exc:
        return _record_failed(data_name, str(exc))


def update_news_keywords_data(force: bool = False) -> dict:
    data_name = "news_keywords"
    if not force and not should_update_data(data_name, UPDATE_INTERVALS[data_name]):
        return get_last_update_status(data_name)
    old_df = _read_csv(NEWS_KEYWORDS_FILE)
    try:
        new_df = old_df.copy()
        if new_df.empty:
            new_df = pd.DataFrame(columns=["keyword", "person", "committee", "source", "published_at", "risk_keyword_matched", "risk_level"])
        new_df = _risk_flag(new_df)
        key_columns = _key_columns(new_df, ["keyword", "person", "published_at"], ["keyword", "source"])
        return _record_success(data_name, old_df, new_df, NEWS_KEYWORDS_FILE, key_columns, "뉴스/키워드 데이터 업데이트 구조 확인 완료")
    except Exception as exc:
        return _record_failed(data_name, str(exc))


def update_personnel_data(
    force: bool = False,
    req_from: str | None = None,
    req_to: str | None = None,
    search: str = "",
    pblcn_search: str = "",
    law_nm_search: str = "",
) -> dict:
    data_name = "personnel"
    if not force and not should_update_data(data_name, UPDATE_INTERVALS[data_name]):
        return get_last_update_status(data_name)
    old_df = _read_csv(PERSONNEL_FILE)
    try:
        today = _now().date()
        req_to = req_to or today.strftime("%Y%m%d")
        req_from = req_from or (today - timedelta(days=30)).strftime("%Y%m%d")
        new_df = _request_personnel_api(req_from, req_to, search, pblcn_search, law_nm_search)
        key_columns = _key_columns(new_df, ["record_id"], ["published_date", "title", "organization"])
        message = f"정부 인사 데이터 업데이트 완료 ({req_from}~{req_to})"
        return _record_success(data_name, old_df, new_df, PERSONNEL_FILE, key_columns, message)
    except Exception as exc:
        return _record_failed(data_name, str(exc))


def update_government_personnel_data(max_pages: int = 5, num_of_rows: int = 100) -> dict:
    data_name = "personnel"
    try:
        from services.government_personnel_api import fetch_and_normalize_government_personnel
    except Exception as exc:
        message = f"정부 인사 API helper import 실패: {exc}"
        print(message)
        return _status_entry(data_name, "failed", {}, message)

    try:
        new_df = fetch_and_normalize_government_personnel(max_pages=max_pages, num_of_rows=num_of_rows)
    except Exception as exc:
        message = f"정부 인사 API 호출 실패: {exc}"
        print(message)
        return _status_entry(data_name, "failed", {}, message)

    if new_df is None or new_df.empty:
        message = "정부 인사 API 결과가 비어 있어 current.csv를 수정하지 않습니다."
        print(message)
        return _status_entry(data_name, "failed", {}, message)

    new_df = _ensure_personnel_current_columns(new_df)
    if new_df.empty:
        message = "정규화된 정부 인사 신규 데이터가 0행이어서 current.csv를 수정하지 않습니다."
        print(message)
        return _status_entry(data_name, "failed", {}, message)
    if _is_personnel_api_fallback_only(new_df):
        message = "정부 인사 API 호출/파싱 실패 fallback만 반환되어 current.csv를 수정하지 않습니다."
        print(message)
        return _status_entry(data_name, "failed", {}, message)

    try:
        old_df = _read_personnel_current_csv()
        old_count = len(old_df)
        new_count = len(new_df)
        merged_df = pd.concat([old_df, new_df], ignore_index=True)
        merged_df = _ensure_personnel_current_columns(merged_df)
        merged_df = _dedupe_personnel_current_rows(merged_df)
        merged_count = len(merged_df)

        if new_count == 0:
            message = "저장 직전 신규 데이터가 0행이어서 current.csv를 수정하지 않습니다."
            print(message)
            return _status_entry(data_name, "failed", {}, message)

        print(f"[정부 인사 API] 기존 행 수: {old_count:,}")
        print(f"[정부 인사 API] 신규 행 수: {new_count:,}")
        print(f"[정부 인사 API] 저장 전 병합 행 수: {len(old_df) + new_count:,}")
        _write_personnel_current_csv_safely(merged_df[PERSONNEL_CURRENT_COLUMNS])
        print(f"[정부 인사 API] 저장 후 행 수: {merged_count:,}")

        diff = compare_dataframes(old_df, merged_df, ["record_id"])
        return _save_one_log(
            data_name,
            _status_entry(
                data_name,
                "success",
                diff,
                f"정부 인사 API 업데이트 완료 ({old_count:,} -> {merged_count:,} rows)",
            ),
        )
    except Exception as exc:
        message = f"정부 인사 current.csv 저장 실패, 기존 파일은 수정하지 않았습니다: {exc}"
        print(message)
        return _status_entry(data_name, "failed", {}, message)


def _read_personnel_current_csv() -> pd.DataFrame:
    if not PERSONNEL_FILE.exists():
        return pd.DataFrame(columns=PERSONNEL_CURRENT_COLUMNS)
    try:
        df = pd.read_csv(PERSONNEL_FILE, encoding="utf-8-sig").fillna("")
    except (pd.errors.EmptyDataError, OSError, UnicodeDecodeError) as exc:
        print(f"[정부 인사 API] 기존 current.csv 읽기 실패, 빈 데이터로 시작합니다: {exc}")
        return pd.DataFrame(columns=PERSONNEL_CURRENT_COLUMNS)
    return _ensure_personnel_current_columns(df)


def _ensure_personnel_current_columns(df: pd.DataFrame) -> pd.DataFrame:
    try:
        normalized = df.copy().fillna("")
    except Exception:
        return pd.DataFrame(columns=PERSONNEL_CURRENT_COLUMNS)

    for column in PERSONNEL_CURRENT_COLUMNS:
        if column not in normalized.columns:
            normalized[column] = ""
    return normalized[PERSONNEL_CURRENT_COLUMNS].fillna("")


def _write_personnel_current_csv_safely(df: pd.DataFrame) -> None:
    PERSONNEL_FILE.parent.mkdir(parents=True, exist_ok=True)
    temp_path = PERSONNEL_FILE.with_suffix(".csv.tmp")
    df[PERSONNEL_CURRENT_COLUMNS].to_csv(temp_path, index=False, encoding="utf-8-sig")
    temp_path.replace(PERSONNEL_FILE)


def _is_personnel_api_fallback_only(df: pd.DataFrame) -> bool:
    if df.empty:
        return True
    normalized = _ensure_personnel_current_columns(df)
    title_values = normalized["title"].astype(str).str.strip()
    content_values = normalized["content"].astype(str).str.strip()
    fallback_titles = title_values.isin(["API response fallback", "API response unavailable"])
    error_content = content_values.str.contains(
        "API key not configured|JSON parse failed|Request error|Request failed|HTTP error|Empty API response|No item found",
        case=False,
        regex=True,
        na=False,
    )
    return bool((fallback_titles | error_content).all())


def _dedupe_personnel_current_rows(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df[PERSONNEL_CURRENT_COLUMNS]

    deduped = _ensure_personnel_current_columns(df)
    record_id = deduped["record_id"].astype(str).str.strip()
    with_record_id = deduped[record_id.ne("")].drop_duplicates("record_id", keep="last")
    without_record_id = deduped[record_id.eq("")].copy()

    if not without_record_id.empty:
        without_record_id["_fallback_key"] = without_record_id.apply(_personnel_fallback_key, axis=1)
        without_record_id = without_record_id.drop_duplicates("_fallback_key", keep="last").drop(
            columns=["_fallback_key"],
            errors="ignore",
        )

    return pd.concat([with_record_id, without_record_id], ignore_index=True)[PERSONNEL_CURRENT_COLUMNS]


def _personnel_fallback_key(row: pd.Series) -> str:
    return "|".join(
        [
            _text(row.get("title")),
            _text(row.get("published_date")),
            _text(row.get("organization")),
            _text(row.get("content"))[:80],
        ]
    )


def update_all_data(force: bool = False) -> dict:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    results = {}
    updaters = {
        "members": update_members_data,
        "staff": update_staff_data,
        "committees": update_committees_data,
        "schedule": update_schedule_data,
        "bills": update_bills_data,
        "news_keywords": update_news_keywords_data,
        "personnel": update_personnel_data,
    }
    for data_name, updater in updaters.items():
        try:
            results[data_name] = updater(force=force)
        except Exception as exc:
            results[data_name] = _record_failed(data_name, str(exc))
    return results
