import re
import hashlib
from datetime import datetime
from pathlib import Path

import pandas as pd


SOURCE_FILE = Path("data", "government_personnel_current.csv").as_posix()

RANK_MAP = {
    "경감": 3,
    "경정": 4,
    "총경": 5,
    "경무관": 6,
    "치안감": 7,
    "치안정감": 8,
    "치안총감": 9,
    "소방정감": 8,
    "소방총감": 9,
    "서기관": 4,
    "기술서기관": 4,
    "행정사무관": 4,
    "행정주사": 3,
    "부이사관": 5,
    "이사관": 6,
    "관리관": 7,
    "일반직고위공무원": 7,
    "차관급": 8,
    "장관급": 9,
    "국무위원": 9,
    "검사": 4,
    "부장검사": 5,
    "차장검사": 6,
    "소방령": 4,
    "소방정": 5,
    "보건연구관": 4,
    "공업연구관": 4,
    "농업연구관": 4,
    "농촌지도관": 4,
    "과학기술서기관": 4,
}

RANK_PATTERN = "|".join(sorted((re.escape(k) for k in RANK_MAP), key=len, reverse=True))
PERSON_PATTERN = r"[가-힣]{2,5}"


def safe_get(record, candidates, default=""):
    """Read the first usable value from dict-like records or pandas Series."""
    try:
        if record is None:
            return default

        for key in candidates:
            value = default
            if isinstance(record, pd.Series):
                if key in record.index:
                    value = record.get(key, default)
            elif isinstance(record, dict):
                value = record.get(key, default)
            elif hasattr(record, "get"):
                value = record.get(key, default)

            normalized = normalize_raw_text(value)
            if normalized:
                return normalized
    except Exception:
        return default
    return default


def normalize_raw_text(value):
    try:
        if value is None:
            return ""
        if pd.isna(value):
            return ""
    except Exception:
        pass

    try:
        text = str(value)
    except Exception:
        return ""

    text = text.replace("\r", "\n").replace("\t", " ")
    text = re.sub(r"\s+", " ", text).strip()
    if text.lower() in {"nan", "none", "nat"}:
        return ""
    return text


def extract_date_from_text(text):
    text = normalize_raw_text(text)
    if not text:
        return ""

    patterns = [
        r"(?P<y>20\d{2}|19\d{2})\s*[.\-/년]\s*(?P<m>\d{1,2})\s*[.\-/월]\s*(?P<d>\d{1,2})\s*\.?\s*일?",
        r"(?P<y>20\d{2}|19\d{2})(?P<m>\d{2})(?P<d>\d{2})",
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            try:
                date_value = datetime(
                    int(match.group("y")),
                    int(match.group("m")),
                    int(match.group("d")),
                )
                return date_value.strftime("%Y-%m-%d")
            except Exception:
                return ""
    return ""


def extract_term_from_text(text):
    text = normalize_raw_text(text)
    result = {"term_start": "", "term_end": ""}
    if not text:
        return result

    try:
        date_matches = re.findall(
            r"(?:20\d{2}|19\d{2})\s*[.\-/년]\s*\d{1,2}\s*[.\-/월]\s*\d{1,2}\s*\.?\s*일?",
            text,
        )
        if "임기" in text and date_matches:
            result["term_start"] = extract_date_from_text(date_matches[0])
            if len(date_matches) > 1:
                result["term_end"] = extract_date_from_text(date_matches[1])
    except Exception:
        return {"term_start": "", "term_end": ""}
    return result


def parse_grade_and_name(text):
    text = normalize_raw_text(text)
    result = {
        "grade": "",
        "grade_level": "",
        "person_name": "",
        "person_name_hanja": "",
    }
    if not text:
        return result

    try:
        hanja_match = re.search(rf"(?P<name>{PERSON_PATTERN})\s*[\(（](?P<hanja>[一-龥ㆍ·]+)[\)）]", text)
        if hanja_match:
            result["person_name"] = hanja_match.group("name")
            result["person_name_hanja"] = hanja_match.group("hanja")

        rank_before_name = re.search(rf"(?P<grade>{RANK_PATTERN})\s+(?P<name>{PERSON_PATTERN})", text)
        if rank_before_name:
            result["grade"] = rank_before_name.group("grade")
            result["person_name"] = result["person_name"] or rank_before_name.group("name")
        else:
            rank_match = re.search(rf"(?P<grade>{RANK_PATTERN})", text)
            if rank_match:
                result["grade"] = rank_match.group("grade")

            if not result["person_name"]:
                name_match = re.search(rf"(?<![가-힣])(?P<name>{PERSON_PATTERN})(?![가-힣])", text)
                if name_match and name_match.group("name") not in RANK_MAP:
                    result["person_name"] = name_match.group("name")

        if result["grade"]:
            result["grade_level"] = RANK_MAP.get(result["grade"], "")
    except Exception:
        return {
            "grade": "",
            "grade_level": "",
            "person_name": "",
            "person_name_hanja": "",
        }
    return result


def split_org_position(value):
    full = normalize_raw_text(value)
    result = {
        "org_full": full,
        "agency": "",
        "department_1": "",
        "department_2": "",
        "department_3": "",
        "department_4": "",
        "position": "",
    }
    if not full:
        return result

    try:
        cleaned = re.sub(r"\s*(근무를\s*명함|에\s*보함|보함|근무|임명|임함)\s*$", "", full).strip()
        cleaned = re.sub(r"^(전\s+|현\s+)", "", cleaned).strip()
        cleaned = re.sub(r"\s+", " ", cleaned)
        if not cleaned:
            return result

        compact = re.sub(r"\s+", "", cleaned)
        suffixes = ("담당관", "본부장", "센터장", "장관", "차관", "청장", "차장", "국장", "과장", "팀장", "서장", "실장")
        org_suffixes = ("식품의약품안전처", "경찰청", "소방청", "위원회", "관리소", "지원센터", "사업본부", "연수원", "본부", "부", "처", "청", "원")
        for suffix in sorted(suffixes, key=len, reverse=True):
            if not compact.endswith(suffix) or len(compact) <= len(suffix):
                continue
            if suffix == "청장" and compact[:-1].endswith("청"):
                result["agency"] = compact[:-1]
                result["position"] = suffix
                return result
            stem = compact[: -len(suffix)]
            org_end = 0
            for org_suffix in sorted(org_suffixes, key=len, reverse=True):
                match = re.search(rf".+?{re.escape(org_suffix)}", stem)
                if match and (not org_end or match.end() < org_end):
                    org_end = match.end()
            if org_end and org_end < len(compact):
                result["agency"] = compact[:org_end]
                result["department_1"] = compact[org_end:]
                result["position"] = suffix
                return result
            result["agency"] = stem
            result["position"] = suffix
            return result

        tokens = [token for token in cleaned.split(" ") if token]
        if not tokens:
            return result

        result["agency"] = tokens[0]
        if len(tokens) == 1:
            return result

        position_words = (
            "관",
            "장",
            "위원",
            "차장",
            "실장",
            "국장",
            "부장",
            "과장",
            "단장",
            "본부장",
            "심의관",
            "담당관",
            "대변인",
            "비서관",
            "처장",
            "청장",
            "차관",
            "장관",
        )
        last = tokens[-1]
        has_position = last.endswith(position_words)
        middle_tokens = tokens[1:-1] if has_position else tokens[1:]

        for index, token in enumerate(middle_tokens[:4], start=1):
            result[f"department_{index}"] = token
        if has_position:
            result["position"] = last
    except Exception:
        return {
            "org_full": full,
            "agency": "",
            "department_1": "",
            "department_2": "",
            "department_3": "",
            "department_4": "",
            "position": "",
        }
    return result


def split_org_hierarchy(value):
    return split_org_position(value)


def make_event_id(event):
    try:
        seed_parts = [
            normalize_raw_text(event.get("source_record_id", "")),
            normalize_raw_text(event.get("appointment_date", "")),
            normalize_raw_text(event.get("person_name", "")),
            normalize_raw_text(event.get("previous_org_full", "")),
            normalize_raw_text(event.get("new_org_full", "")),
            normalize_raw_text(event.get("personnel_type", "")),
            normalize_raw_text(event.get("raw_text", ""))[:200],
        ]
        seed = "|".join(seed_parts)
        return hashlib.sha1(seed.encode("utf-8")).hexdigest()[:16]
    except Exception:
        fallback = f"government-personnel-{datetime.now().strftime('%Y%m%d%H%M%S%f')}"
        return hashlib.sha1(fallback.encode("utf-8")).hexdigest()[:16]


def parse_government_personnel_record(record):
    try:
        raw_text = safe_get(record, ["content", "raw_content", "text", "body", "description", "title"])
        source_title = safe_get(record, ["title", "source_title", "document_title", "name"])
        source_url = safe_get(record, ["original_url", "detail_url", "source_url", "url", "link", "href"])
        published_date = safe_get(record, ["published_date", "pub_date", "date", "created_at", "updated_at"])
        source_record_id = safe_get(record, ["record_id", "id", "source_id"])
        source_page = safe_get(record, ["source_page", "page", "page_no", "page_number"])
        appointment_date = extract_date_from_text(raw_text) or extract_date_from_text(published_date)
        term = extract_term_from_text(raw_text)

        parsed = _parse_personnel_text(raw_text)
        event = _base_event(
            source_record_id=source_record_id,
            source_page=source_page,
            source_title=source_title,
            source_url=source_url,
            published_date=extract_date_from_text(published_date) or published_date,
            appointment_date=appointment_date,
            raw_text=raw_text,
            term_start=term.get("term_start", ""),
            term_end=term.get("term_end", ""),
        )
        event.update(parsed)
        _finalize_event(event)
        return [event]
    except Exception:
        try:
            raw_text = safe_get(record, ["content", "raw_content", "text", "body", "description", "title"])
            source_title = safe_get(record, ["title", "source_title", "document_title", "name"])
            source_url = safe_get(record, ["original_url", "detail_url", "source_url", "url", "link", "href"])
            published_date = safe_get(record, ["published_date", "pub_date", "date", "created_at", "updated_at"])
            source_record_id = safe_get(record, ["record_id", "id", "source_id"])
            fallback = _base_event(
                source_record_id=source_record_id,
                source_page="",
                source_title=source_title,
                source_url=source_url,
                published_date=extract_date_from_text(published_date) or published_date,
                appointment_date=extract_date_from_text(raw_text) or extract_date_from_text(published_date),
                raw_text=raw_text,
                term_start="",
                term_end="",
            )
            fallback["personnel_type"] = "확인필요"
            fallback["appointment_detail"] = "파싱 실패"
            _finalize_event(fallback)
            return [fallback]
        except Exception:
            fallback = _base_event("", "", "", "", "", "", "", "", "")
            fallback["personnel_type"] = "확인필요"
            fallback["appointment_detail"] = "파싱 실패"
            _finalize_event(fallback)
            return [fallback]


def normalize_government_personnel_rows(df):
    try:
        if df is None:
            return []
        if isinstance(df, pd.DataFrame):
            events = []
            for _, row in df.iterrows():
                events.extend(parse_government_personnel_record(row))
            return events
        if isinstance(df, list):
            events = []
            for row in df:
                events.extend(parse_government_personnel_record(row))
            return events
    except Exception:
        return []
    return []


def _parse_personnel_text(raw_text):
    text = normalize_raw_text(raw_text)
    result = {
        "person_name": "",
        "person_name_hanja": "",
        "previous_org_full": "",
        "previous_agency": "",
        "previous_department_1": "",
        "previous_department_2": "",
        "previous_department_3": "",
        "previous_department_4": "",
        "previous_position": "",
        "previous_grade": "",
        "previous_grade_level": "",
        "new_org_full": "",
        "new_agency": "",
        "new_department_1": "",
        "new_department_2": "",
        "new_department_3": "",
        "new_department_4": "",
        "new_position": "",
        "new_grade": "",
        "new_grade_level": "",
        "personnel_type": "확인필요",
        "promotion_flag": False,
        "transfer_flag": False,
        "retirement_flag": False,
        "appointment_detail": "",
    }
    if not text:
        result["appointment_detail"] = "원문 없음"
        return result

    try:
        body = re.sub(
            r"(?:20\d{2}|19\d{2})\s*[.\-/년]\s*\d{1,2}\s*[.\-/월]\s*\d{1,2}\s*\.?\s*일?",
            " ",
            text,
        )
        body = re.sub(r"\s+", " ", body).strip(" /")
        parts = [part.strip() for part in re.split(r"\s*/\s*|[\n\r]+", body) if part.strip()]

        if len(parts) >= 3:
            _parse_slash_parts(parts, result)
        else:
            _parse_sentence(body, result)

        _classify_personnel_type(text, result)
        result["appointment_detail"] = _make_appointment_detail(result, text)
    except Exception:
        result["personnel_type"] = "확인필요"
        result["appointment_detail"] = "파싱 실패"
    return result


def _parse_slash_parts(parts, result):
    previous_org = ""
    previous_grade = ""
    person_name = ""
    person_hanja = ""
    new_grade = ""
    new_org = ""

    for part in parts:
        grade_name = parse_grade_and_name(part)
        has_action = bool(re.search(r"(임함|보함|명함|면함|임명)", part))
        has_space = bool(re.search(r"\s", part))
        if part in RANK_MAP or (grade_name["grade"] == part and len(part) <= 10):
            previous_grade = previous_grade or grade_name["grade"]
            continue
        if not has_action and has_space and not grade_name["grade"] and not previous_org:
            previous_org = part
            continue
        if (
            grade_name["person_name"]
            and not person_name
            and not has_action
            and not has_space
            and grade_name["person_name"] not in RANK_MAP
        ):
            person_name = grade_name["person_name"]
            person_hanja = grade_name["person_name_hanja"]
            previous_grade = previous_grade or grade_name["grade"]
            continue
        if re.search(r"에\s*임함", part):
            rank_match = re.search(rf"(?P<grade>{RANK_PATTERN})\s*에\s*임함", part)
            if rank_match:
                new_grade = rank_match.group("grade")
            continue
        if re.search(r"(근무를\s*명함|에\s*보함)", part):
            new_org = re.sub(r"\s*(근무를\s*명함|에\s*보함)\s*$", "", part).strip()
            continue
        if not previous_org:
            previous_org = part

    if not person_name:
        for part in parts:
            grade_name = parse_grade_and_name(part)
            if (
                grade_name["person_name"]
                and grade_name["person_name"] not in RANK_MAP
                and not re.search(r"\s", part)
            ):
                person_name = grade_name["person_name"]
                person_hanja = grade_name["person_name_hanja"]
                previous_grade = previous_grade or grade_name["grade"]
                break

    _apply_org(result, "previous", previous_org)
    _apply_org(result, "new", new_org)
    result["previous_grade"] = previous_grade
    result["previous_grade_level"] = RANK_MAP.get(previous_grade, "") if previous_grade else ""
    result["new_grade"] = new_grade
    result["new_grade_level"] = RANK_MAP.get(new_grade, "") if new_grade else ""
    result["person_name"] = person_name
    result["person_name_hanja"] = person_hanja


def _parse_sentence(text, result):
    match = re.search(
        rf"(?P<previous_org>.+?)\s+(?P<previous_grade>{RANK_PATTERN})\s+(?P<name>{PERSON_PATTERN})(?:\s*[\(（](?P<hanja>[一-龥ㆍ·]+)[\)）])?\s+(?P<rest>.+)",
        text,
    )
    if match:
        result["person_name"] = match.group("name")
        result["person_name_hanja"] = match.group("hanja") or ""
        result["previous_grade"] = match.group("previous_grade")
        result["previous_grade_level"] = RANK_MAP.get(result["previous_grade"], "")
        _apply_org(result, "previous", match.group("previous_org"))
        rest = match.group("rest")
    else:
        grade_name = parse_grade_and_name(text)
        result["person_name"] = grade_name["person_name"]
        result["person_name_hanja"] = grade_name["person_name_hanja"]
        result["previous_grade"] = grade_name["grade"]
        result["previous_grade_level"] = grade_name["grade_level"]
        rest = text

    new_grade_match = re.search(rf"(?P<grade>{RANK_PATTERN})\s*에\s*임함", rest)
    if new_grade_match:
        result["new_grade"] = new_grade_match.group("grade")
        result["new_grade_level"] = RANK_MAP.get(result["new_grade"], "")

    new_org_match = re.search(r"(?P<org>[가-힣A-Za-z0-9ㆍ·\s]+?)\s*(?:에\s*보함|근무를\s*명함)", rest)
    if new_org_match:
        org = new_org_match.group("org")
        if result["new_grade"]:
            org = re.sub(rf"^.*?{re.escape(result['new_grade'])}\s*에\s*임함\s*", "", org).strip()
        _apply_org(result, "new", org)


def _apply_org(result, prefix, value):
    org = split_org_position(value)
    result[f"{prefix}_org_full"] = org["org_full"]
    result[f"{prefix}_agency"] = org["agency"]
    result[f"{prefix}_department_1"] = org["department_1"]
    result[f"{prefix}_department_2"] = org["department_2"]
    result[f"{prefix}_department_3"] = org["department_3"]
    result[f"{prefix}_department_4"] = org["department_4"]
    result[f"{prefix}_position"] = org["position"]


def _classify_personnel_type(text, result):
    compact = re.sub(r"\s+", "", normalize_raw_text(text))
    previous_level = _to_int(result.get("previous_grade_level", ""))
    new_level = _to_int(result.get("new_grade_level", ""))
    has_promotion = bool(previous_level and new_level and previous_level < new_level)
    has_grade_appointment = bool(re.search(rf"(?:{RANK_PATTERN})에임함", compact))
    has_position_move = "에보함" in compact or "근무를명함" in compact
    has_explicit_retirement = any(
        keyword in compact
        for keyword in ["퇴직", "정년퇴직", "명예퇴직", "의원면직", "면직", "해임", "파면"]
    )
    has_dismissal = (
        "면직" in compact
        or ("그직을면함" in compact and "원에의하여그직을면함" not in compact)
        or ("직을면함" in compact and "원에의하여그직을면함" not in compact)
    )

    change_tags = []
    if "승진" in text or has_promotion or has_grade_appointment:
        change_tags.append("승진")
    if has_position_move:
        change_tags.append("전보")
    if not change_tags and (has_explicit_retirement or has_dismissal):
        change_tags.append("퇴직")

    if "승진" in change_tags:
        personnel_type = "승진+보직이동" if "전보" in change_tags else "승진"
    elif "국무위원에 임함" in text or "장관에 보함" in text:
        personnel_type = "정무직임명"
    elif "위원에 임함" in text or "상임위원" in text:
        personnel_type = "위원임명"
    elif "전보" in change_tags:
        personnel_type = "기관전보" if "근무를명함" in compact else "보직이동"
    elif "퇴직" in change_tags:
        personnel_type = "면직"
    elif "임명" in text:
        personnel_type = "임명"
    else:
        personnel_type = "확인필요"

    result["personnel_type"] = personnel_type
    result["change_tags"] = change_tags
    result["promotion_flag"] = "승진" in change_tags
    result["transfer_flag"] = "전보" in change_tags
    result["retirement_flag"] = "퇴직" in change_tags


def _base_event(
    source_record_id,
    source_page,
    source_title,
    source_url,
    published_date,
    appointment_date,
    raw_text,
    term_start,
    term_end,
):
    return {
        "event_id": "",
        "source_record_id": source_record_id,
        "source_file": SOURCE_FILE,
        "source_page": source_page,
        "source_title": source_title,
        "source_url": source_url,
        "published_date": published_date,
        "appointment_date": appointment_date,
        "person_name": "",
        "person_name_hanja": "",
        "previous_org_full": "",
        "previous_agency": "",
        "previous_department_1": "",
        "previous_department_2": "",
        "previous_department_3": "",
        "previous_department_4": "",
        "previous_position": "",
        "previous_grade": "",
        "previous_grade_level": "",
        "new_org_full": "",
        "new_agency": "",
        "new_department_1": "",
        "new_department_2": "",
        "new_department_3": "",
        "new_department_4": "",
        "new_position": "",
        "new_grade": "",
        "new_grade_level": "",
        "personnel_type": "확인필요",
        "promotion_flag": False,
        "transfer_flag": False,
        "retirement_flag": False,
        "appointment_detail": "",
        "term_start": term_start,
        "term_end": term_end,
        "confidence": 0.0,
        "confidence_label": "낮음",
        "needs_source_review": True,
        "raw_summary": "",
        "raw_text": raw_text,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "is_demo": False,
    }


def _finalize_event(event):
    confidence = 0.0
    if event.get("person_name"):
        confidence += 0.25
    if event.get("previous_org_full") or event.get("previous_position"):
        confidence += 0.15
    if event.get("new_org_full") or event.get("new_position"):
        confidence += 0.20
    if event.get("previous_grade") or event.get("new_grade"):
        confidence += 0.15
    if event.get("previous_agency") or event.get("new_agency"):
        confidence += 0.10
    if event.get("appointment_date"):
        confidence += 0.10
    if event.get("personnel_type") != "확인필요":
        confidence += 0.05

    confidence = min(1.0, round(confidence, 2))
    event["confidence"] = confidence
    if confidence >= 0.75:
        event["confidence_label"] = "높음"
    elif confidence >= 0.45:
        event["confidence_label"] = "보통"
    else:
        event["confidence_label"] = "낮음"

    event["needs_source_review"] = (
        confidence < 0.75
        or not event.get("person_name")
        or event.get("personnel_type") == "확인필요"
    )
    event["raw_summary"] = _make_raw_summary(event)
    event["event_id"] = make_event_id(event)


def _make_appointment_detail(result, raw_text):
    parts = []
    if result.get("previous_org_full"):
        parts.append(result["previous_org_full"])
    if result.get("previous_grade"):
        parts.append(result["previous_grade"])
    if result.get("person_name"):
        parts.append(result["person_name"])
    if result.get("new_grade"):
        parts.append(f"{result['new_grade']}에 임함")
    if result.get("new_org_full"):
        if "근무를 명함" in raw_text:
            parts.append(f"{result['new_org_full']} 근무를 명함")
        else:
            parts.append(f"{result['new_org_full']}에 보함")
    return " / ".join(parts) or normalize_raw_text(raw_text)[:200]


def _make_raw_summary(event):
    summary_parts = [
        event.get("person_name", ""),
        event.get("personnel_type", ""),
        event.get("previous_org_full", ""),
        event.get("new_org_full", ""),
        event.get("appointment_date", ""),
    ]
    return " | ".join([part for part in summary_parts if part])


def _to_int(value):
    try:
        if value == "":
            return 0
        return int(value)
    except Exception:
        return 0


if __name__ == "__main__":
    samples = [
        {
            "record_id": "sample-1",
            "title": "경찰청 인사",
            "content": "경찰청 국가수사본부 수사국 경제범죄수사과장 / 총경 / 박찬우 / 경무관에 임함 / 서울특별시경찰청 광역수사단장에 보함 / 2026. 4. 20.",
        },
        {
            "record_id": "sample-2",
            "title": "방위사업청 인사",
            "content": "방위사업청 기반전력사업본부 화력사업부장 / 일반직고위공무원 / 김호성 / 산업통상부 근무를 명함 / 2026. 4. 8.",
        },
        {
            "record_id": "sample-3",
            "title": "기획예산처 인사",
            "content": "기획예산처 부이사관 박창환 일반직고위공무원에 임함 기획예산처 예산실 예산총괄심의관에 보함 2026. 4. 17.",
        },
    ]

    for sample in samples:
        for parsed_event in parse_government_personnel_record(sample):
            print(parsed_event)
