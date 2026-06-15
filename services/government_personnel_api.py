import json
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlencode
from urllib.request import Request, urlopen

import pandas as pd

try:
    import requests
except Exception:
    requests = None


BASE_URL = "https://apis.data.go.kr/1741000/ApiPersonnelService/getApiPersonnelList"

CURRENT_COLUMNS = [
    "record_id",
    "published_date",
    "title",
    "organization",
    "law_name",
    "personnel_type",
    "content",
    "detail_url",
    "original_url",
    "updated_at",
]

FIELD_CANDIDATES = {
    "record_id": ["record_id", "cntntSeqNo", "id", "seq", "sn", "personnelId", "docId", "ntceNo", "DOC_ID", "DOCID", "no", "nttId"],
    "published_date": ["published_date", "hopePblictDt", "pubDate", "publishDate", "regDate", "date", "wrtDt", "PUB_DT", "PUBLISH_DT", "REG_DT", "DATE", "ANNOUNCE_DT"],
    "title": ["title", "cntntSj", "sj", "subject", "docTitle", "personnelTitle", "TITLE", "DOC_TITLE", "SUBJECT", "SJ"],
    "organization": ["organization", "pblcnInstNm", "org", "orgName", "deptName", "agency", "ministry", "ORG_NM", "ORGNM", "DEPT_NM", "AGENCY_NM", "MINISTRY_NM"],
    "law_name": ["law_name", "basisLawNm", "lawName", "basisLaw", "relLaw", "LAW_NM", "REL_LAW_NM"],
    "personnel_type": ["personnel_type", "cmplatSeNm", "themaSe", "type", "personnelType", "category", "appointmentType", "PERSONNEL_TYPE", "APPOINTMENT_TYPE", "HR_TYPE"],
    "content": ["content", "rvsnRsnMainCn", "cn", "body", "text", "detail", "rawContent", "originalText", "CONTENT", "CN", "BODY", "TEXT", "DETAIL", "RAW_CONTENT"],
    "detail_url": ["detail_url", "pdfFilePath", "detailUrl", "url", "link", "DETAIL_URL", "URL", "LINK"],
    "original_url": ["original_url", "pdfFilePath", "originalUrl", "fileUrl", "pdfUrl", "ORIGINAL_URL", "FILE_URL", "PDF_URL"],
}

DEBUG_REQUEST_STYLES = (
    ("actual_default", "_type", "json"),
    ("swagger_type_json", "type", "JSON"),
    ("optional_xml", "_type", "xml"),
)
ERROR_ONLY_FIELDS = {"resultcode", "resultmsg", "returnreasoncode", "errmsg"}


def get_api_key():
    try:
        for name in (
            "GOVERNMENT_PERSONNEL_API_KEY",
            "GR_RADAR_GOVERNMENT_PERSONNEL_API_KEY",
            "DATA_GO_KR_API_KEY",
            "PUBLIC_DATA_API_KEY",
            "SERVICE_KEY",
        ):
            value = os.environ.get(name, "").strip()
            if value:
                return value
    except Exception:
        return ""
    return ""


def build_personnel_api_url(
    page_no=1,
    page_size=100,
    req_from="2026.03.01",
    req_to=None,
    response_type="json",
    search="",
    pblcn_search="",
    law_nm_search="",
    **params,
):
    try:
        page_size = params.pop("num_of_rows", page_size)
        response_type = params.pop("result_type", response_type)
        service_key = params.pop("service_key", None)
        response_type_param = params.pop("response_type_param", "_type")
        query = _build_personnel_api_params(
            page_no=page_no,
            page_size=page_size,
            req_from=req_from,
            req_to=req_to,
            response_type=response_type,
            search=search,
            pblcn_search=pblcn_search,
            law_nm_search=law_nm_search,
            service_key=service_key,
            response_type_param=response_type_param,
        )
        return f"{BASE_URL}?{urlencode(query, safe='%')}"
    except Exception:
        return BASE_URL


def fetch_government_personnel_page(
    page_no=1,
    page_size=100,
    req_from="2026.03.01",
    req_to=None,
    response_type="json",
    search="",
    pblcn_search="",
    law_nm_search="",
    **kwargs,
):
    try:
        if not get_api_key():
            return {"_error": "API key not configured", "_raw_text": ""}

        page_size = kwargs.pop("num_of_rows", page_size)
        response_type = kwargs.pop("result_type", response_type)
        response_type_param = kwargs.pop("response_type_param", "_type")
        url = build_personnel_api_url(
            page_no=page_no,
            page_size=page_size,
            req_from=req_from,
            req_to=req_to,
            response_type=response_type,
            search=search,
            pblcn_search=pblcn_search,
            law_nm_search=law_nm_search,
            response_type_param=response_type_param,
        )
        raw_text = _read_url(url)
        if not raw_text:
            return {"_empty_response": True, "_raw_text": ""}

        payload = _parse_response_text(raw_text, response_type=response_type)
        if isinstance(payload, dict):
            payload["_raw_text"] = raw_text
        return payload
    except Exception as exc:
        return {"_error": str(exc), "_raw_text": ""}


def debug_government_personnel_api(
    page_no=1,
    page_size=3,
    req_from="2026.03.01",
    req_to=None,
    search="",
    pblcn_search="",
    law_nm_search="",
    **kwargs,
):
    result = {
        "api_key_configured": bool(get_api_key()),
        "base_url": BASE_URL,
        "calls": [],
    }
    try:
        if not get_api_key():
            return result

        page_size = kwargs.pop("num_of_rows", page_size)
        req_from, req_to = _normalize_request_dates(req_from=req_from, req_to=req_to)
        for request_style, response_type_param, response_type in DEBUG_REQUEST_STYLES:
            request_params = _build_personnel_api_params(
                page_no=page_no,
                page_size=page_size,
                req_from=req_from,
                req_to=req_to,
                response_type=response_type,
                search=search,
                pblcn_search=pblcn_search,
                law_nm_search=law_nm_search,
                response_type_param=response_type_param,
            )
            call = {
                "param_style": request_style,
                "request_params": _mask_request_params(request_params),
                "ok": False,
                "status_code": "",
                "error": "",
                "content_type": "",
                "url": "",
                "response_head": "",
                "response_length": 0,
                "result_code": "",
                "result_msg": "",
                "parsed_json": False,
                "parsed_xml": False,
                "item_count": 0,
                "columns": CURRENT_COLUMNS[:],
            }
            try:
                url = build_personnel_api_url(
                    page_no=page_no,
                    page_size=page_size,
                    req_from=req_from,
                    req_to=req_to,
                    response_type=response_type,
                    search=search,
                    pblcn_search=pblcn_search,
                    law_nm_search=law_nm_search,
                    response_type_param=response_type_param,
                )
                call["url"] = _mask_api_key(url)
                response = _read_url_with_meta(url)
                raw_text = response.get("text", "")
                call["status_code"] = response.get("status_code", "")
                call["error"] = response.get("error", "")
                call["content_type"] = response.get("content_type", "")
                call["response_length"] = len(raw_text or "")
                call["response_head"] = _mask_api_key(raw_text[:500]) if raw_text else "<EMPTY RESPONSE>"

                payload = _parse_response_text(raw_text, response_type=response_type)
                call["parsed_json"] = _payload_parsed_as_json(payload)
                call["parsed_xml"] = bool(isinstance(payload, dict) and payload.get("_xml_parsed"))
                call["result_code"], call["result_msg"] = _extract_result_code_msg(payload)
                df = normalize_api_response(payload)

                call["item_count"] = int(len(df))
                call["columns"] = df.columns.tolist()
                call["ok"] = str(call["status_code"]) == "200" and call["item_count"] > 0
            except Exception as exc:
                call["error"] = str(exc)
            result["calls"].append(call)
    except Exception as exc:
        result["error"] = str(exc)
    return result


def fetch_government_personnel_all(
    max_pages=10,
    page_size=100,
    req_from="2026.03.01",
    req_to=None,
    response_type="json",
    search="",
    pblcn_search="",
    law_nm_search="",
    num_of_rows=None,
):
    payloads = []
    try:
        if num_of_rows is not None:
            page_size = num_of_rows
        for page_no in range(1, int(max_pages) + 1):
            payload = fetch_government_personnel_page(
                page_no=page_no,
                page_size=page_size,
                req_from=req_from,
                req_to=req_to,
                response_type=response_type,
                search=search,
                pblcn_search=pblcn_search,
                law_nm_search=law_nm_search,
            )
            payloads.append(payload)
            if _is_error_payload(payload):
                break
            if _is_last_page(payload, page_size):
                break
    except Exception:
        return payloads
    return payloads


def normalize_api_item(item):
    now = datetime.now().isoformat(timespec="seconds")
    row = {column: "" for column in CURRENT_COLUMNS}
    row["updated_at"] = now

    try:
        if not isinstance(item, dict):
            row["record_id"] = _make_fallback_record_id(str(item))
            row["content"] = _clean_text(item)
            return row

        for target, candidates in FIELD_CANDIDATES.items():
            row[target] = _safe_item_get(item, candidates)

        if not row["record_id"]:
            seed = "|".join(
                [
                    row.get("published_date", ""),
                    row.get("title", ""),
                    row.get("organization", ""),
                    row.get("content", "")[:200],
                ]
            )
            row["record_id"] = _make_fallback_record_id(seed)
    except Exception:
        return {column: row.get(column, "") for column in CURRENT_COLUMNS}
    return {column: row.get(column, "") for column in CURRENT_COLUMNS}


def normalize_api_response(payload):
    try:
        if isinstance(payload, list):
            rows = []
            for entry in payload:
                if isinstance(entry, dict) and "_raw_text" in entry:
                    rows.extend(_normalize_item_node(entry))
                else:
                    rows.extend(_normalize_item_node(entry))
            return _to_current_dataframe(rows)

        if isinstance(payload, dict) and "_raw_text" in payload:
            payload = {key: value for key, value in payload.items() if key != "_raw_text"}

        if _is_error_only_payload(payload):
            return _to_current_dataframe([])

        item_nodes = _find_item_nodes(payload)
        rows = []
        for node in item_nodes:
            rows.extend(_normalize_item_node(node))

        if not rows and isinstance(payload, dict) and _looks_like_item(payload):
            rows.append(normalize_api_item(payload))

        if not rows and isinstance(payload, dict) and _has_error_fields(payload):
            return _to_current_dataframe([])

        return _to_current_dataframe(rows)
    except Exception:
        return _to_current_dataframe([])


def fetch_and_normalize_government_personnel(
    max_pages=10,
    page_size=100,
    req_from="2026.03.01",
    req_to=None,
    response_type="json",
    search="",
    pblcn_search="",
    law_nm_search="",
    num_of_rows=None,
):
    try:
        if num_of_rows is not None:
            page_size = num_of_rows
        payloads = fetch_government_personnel_all(
            max_pages=max_pages,
            page_size=page_size,
            req_from=req_from,
            req_to=req_to,
            response_type=response_type,
            search=search,
            pblcn_search=pblcn_search,
            law_nm_search=law_nm_search,
        )
        return normalize_api_response(payloads)
    except Exception:
        return _to_current_dataframe([])


def _read_url(url):
    try:
        if requests is not None:
            response = requests.get(url, timeout=20)
            response.raise_for_status()
            return response.text

        request = Request(url, headers={"User-Agent": "GR-Radar/1.0"})
        with urlopen(request, timeout=20) as response:
            return response.read().decode("utf-8", errors="replace")
    except HTTPError as exc:
        try:
            return exc.read().decode("utf-8", errors="replace")
        except Exception:
            return f"HTTP error: {exc}"
    except (URLError, TimeoutError) as exc:
        return f"Request error: {exc}"
    except Exception as exc:
        return f"Request failed: {exc}"


def _read_url_with_meta(url):
    meta = {"text": "", "status_code": "", "content_type": "", "error": ""}
    try:
        if requests is not None:
            response = requests.get(url, timeout=20)
            meta["status_code"] = response.status_code
            meta["content_type"] = response.headers.get("content-type", "")
            meta["text"] = response.text
            if not response.ok:
                meta["error"] = f"HTTP {response.status_code}"
            return meta

        request = Request(url, headers={"User-Agent": "GR-Radar/1.0"})
        with urlopen(request, timeout=20) as response:
            meta["status_code"] = getattr(response, "status", "")
            meta["content_type"] = response.headers.get("content-type", "")
            meta["text"] = response.read().decode("utf-8", errors="replace")
            return meta
    except HTTPError as exc:
        meta["status_code"] = exc.code
        meta["content_type"] = exc.headers.get("content-type", "") if exc.headers else ""
        try:
            meta["text"] = exc.read().decode("utf-8", errors="replace")
        except Exception:
            meta["text"] = ""
        meta["error"] = f"HTTP {exc.code}"
    except (URLError, TimeoutError) as exc:
        meta["error"] = f"Request error: {exc}"
    except Exception as exc:
        meta["error"] = f"Request failed: {exc}"
    return meta


def _normalize_request_dates(req_from=None, req_to=None):
    try:
        if req_to:
            req_to_text = _format_request_date(req_to)
            req_to_date = datetime.strptime(req_to_text, "%Y.%m.%d")
        else:
            req_to_date = datetime.now()
            req_to_text = req_to_date.strftime("%Y.%m.%d")

        if req_from:
            req_from_text = _format_request_date(req_from)
        else:
            req_from_text = "2026.03.01"
        return req_from_text, req_to_text
    except Exception:
        today = datetime.now()
        return "2026.03.01", today.strftime("%Y.%m.%d")


def _format_request_date(value):
    text = _clean_text(value)
    if not text:
        return ""
    digits = re.sub(r"\D", "", text)
    if len(digits) >= 8:
        return f"{digits[:4]}.{digits[4:6]}.{digits[6:8]}"
    return text


def _build_personnel_api_params(
    page_no=1,
    page_size=100,
    req_from="2026.03.01",
    req_to=None,
    response_type="json",
    search="",
    pblcn_search="",
    law_nm_search="",
    service_key=None,
    response_type_param="_type",
):
    req_from, req_to = _normalize_request_dates(req_from=req_from, req_to=req_to)
    query = {
        "serviceKey": get_api_key() if service_key is None else service_key,
        "pageNo": page_no,
        "pageSize": page_size,
        "reqFrom": req_from,
        "reqTo": req_to,
    }
    query[response_type_param or "_type"] = response_type or "json"
    optional = {
        "search": search,
        "pblcnSearch": pblcn_search,
        "lawNmSearch": law_nm_search,
    }
    for key, value in optional.items():
        if _clean_text(value):
            query[key] = value
    return query


def _debug_service_key_variants():
    key = get_api_key()
    try:
        return [
            ("raw_key", key),
            ("quoted_key", quote(key, safe="")),
            ("unquoted_key", unquote(key)),
        ]
    except Exception:
        return [("raw_key", key)]


def _parse_response_text(raw_text, response_type="JSON"):
    text = _clean_text(raw_text)
    if not text:
        return {"_empty_response": True}

    if str(response_type).upper() == "JSON":
        try:
            return json.loads(raw_text)
        except Exception:
            pass
        return _parse_xml_response(raw_text)

    if str(response_type).upper() == "XML":
        parsed_xml = _parse_xml_response(raw_text)
        if not (isinstance(parsed_xml, dict) and parsed_xml.get("_parse_error")):
            return parsed_xml
        try:
            return json.loads(raw_text)
        except Exception:
            return parsed_xml

    try:
        return json.loads(raw_text)
    except Exception:
        return _parse_xml_response(raw_text)


def _parse_xml_response(raw_text):
    try:
        root = ET.fromstring(raw_text)
        return {
            "_xml_parsed": True,
            "xml_root": _xml_element_to_value(root),
        }
    except Exception as exc:
        return {"_parse_error": str(exc)}


def _xml_element_to_value(element):
    children = list(element)
    if not children:
        return _clean_text(element.text)

    result = {}
    grouped = {}
    for child in children:
        tag = _strip_xml_namespace(child.tag)
        grouped.setdefault(tag, []).append(_xml_element_to_value(child))

    for tag, values in grouped.items():
        result[tag] = values[0] if len(values) == 1 else values
    return result


def _strip_xml_namespace(tag):
    text = str(tag)
    if "}" in text:
        return text.rsplit("}", 1)[-1]
    return text


def _safe_item_get(item, candidates):
    try:
        lowered = {str(key).lower(): key for key in item.keys()}
        for candidate in candidates:
            if candidate in item:
                value = _clean_text(item.get(candidate))
                if value:
                    return value
            lowered_key = lowered.get(candidate.lower())
            if lowered_key is not None:
                value = _clean_text(item.get(lowered_key))
                if value:
                    return value
    except Exception:
        return ""
    return ""


def _clean_text(value):
    try:
        if value is None:
            return ""
        if pd.isna(value):
            return ""
    except Exception:
        pass

    try:
        if isinstance(value, (dict, list)):
            text = json.dumps(value, ensure_ascii=False)
        else:
            text = str(value)
    except Exception:
        return ""

    text = " ".join(text.replace("\r", "\n").replace("\t", " ").split())
    if text.lower() in {"nan", "none", "nat"}:
        return ""
    return text


def _find_item_nodes(value):
    nodes = []
    try:
        if isinstance(value, dict):
            for key, child in value.items():
                key_lower = str(key).lower()
                if key_lower == "items":
                    if isinstance(child, dict) and any(str(child_key).lower() in {"item", "row", "data", "list"} for child_key in child.keys()):
                        nodes.extend(_find_item_nodes(child))
                    else:
                        nodes.append(child)
                    continue
                if key_lower in {"item", "row", "data", "list"}:
                    nodes.append(child)
                    continue
                nodes.extend(_find_item_nodes(child))
        elif isinstance(value, list):
            for child in value:
                nodes.extend(_find_item_nodes(child))
    except Exception:
        return nodes
    return nodes


def _normalize_item_node(node):
    rows = []
    try:
        if isinstance(node, list):
            for entry in node:
                rows.extend(_normalize_item_node(entry))
        elif isinstance(node, dict):
            if _is_metadata_only_node(node):
                return rows
            if _looks_like_item(node):
                rows.append(normalize_api_item(node))
            else:
                nested = _find_item_nodes(node)
                for entry in nested:
                    rows.extend(_normalize_item_node(entry))
    except Exception:
        return rows
    return rows


def _looks_like_item(value):
    try:
        if not isinstance(value, dict):
            return False
        keys = {str(key).lower() for key in value.keys()}
        candidates = set()
        for names in FIELD_CANDIDATES.values():
            candidates.update(name.lower() for name in names)
        return bool(keys & candidates)
    except Exception:
        return False


def _has_error_fields(value):
    try:
        if not isinstance(value, dict):
            return False
        keys = {str(key).lower() for key in value.keys()}
        if keys & ERROR_ONLY_FIELDS:
            return True
        return any(_has_error_fields(child) for child in value.values())
    except Exception:
        return False


def _payload_parsed_as_json(payload):
    return isinstance(payload, (dict, list)) and not (
        isinstance(payload, dict)
        and (
            payload.get("_xml_parsed")
            or payload.get("_parse_error")
            or payload.get("_empty_response")
        )
    )


def _extract_result_code_msg(payload):
    try:
        code = _find_first_text(payload, {"resultcode", "returnreasoncode"})
        msg = _find_first_text(payload, {"resultmsg", "errmsg"})
        return code, msg
    except Exception:
        return "", ""


def _find_first_text(value, names):
    try:
        if isinstance(value, dict):
            for key, child in value.items():
                if str(key).lower() in names:
                    return _clean_text(child)
                found = _find_first_text(child, names)
                if found:
                    return found
        elif isinstance(value, list):
            for child in value:
                found = _find_first_text(child, names)
                if found:
                    return found
    except Exception:
        return ""
    return ""


def _is_metadata_only_node(value):
    try:
        if not isinstance(value, dict):
            return False
        keys = {str(key).lower() for key in value.keys()}
        metadata_keys = {
            "header",
            "body",
            "response",
            "resultcode",
            "resultmsg",
            "returnreasoncode",
            "errmsg",
            "pageno",
            "page_no",
            "page",
            "pagesize",
            "page_size",
            "numofrows",
            "num_of_rows",
            "totalcount",
            "total_count",
            "totalcnt",
            "_xml_parsed",
            "_empty_response",
            "_parse_error",
        }
        return bool(keys) and keys.issubset(metadata_keys)
    except Exception:
        return False


def _is_error_only_payload(value):
    try:
        if not isinstance(value, dict):
            return False
        if _find_item_nodes(value):
            return False
        keys = {str(key).lower() for key in value.keys()}
        if keys and keys.issubset(ERROR_ONLY_FIELDS | {"header", "response", "body"}):
            return _has_error_fields(value)
        return _has_error_fields(value) and not _looks_like_item(value)
    except Exception:
        return False


def _mask_api_key(text):
    try:
        masked = str(text or "")
        for _, key in _debug_service_key_variants():
            if key:
                masked = masked.replace(key, "***")
        return re.sub(r"(?i)(serviceKey=)[^&\s]+", r"\1***", masked)
    except Exception:
        return str(text or "")


def _mask_request_params(params):
    try:
        masked = dict(params or {})
        if "serviceKey" in masked:
            masked["serviceKey"] = "***"
        return masked
    except Exception:
        return {"serviceKey": "***"}


def _to_current_dataframe(rows):
    try:
        if not rows:
            rows = []
        df = pd.DataFrame(rows)
        for column in CURRENT_COLUMNS:
            if column not in df.columns:
                df[column] = ""
        return df[CURRENT_COLUMNS]
    except Exception:
        return pd.DataFrame(columns=CURRENT_COLUMNS)


def _is_error_payload(payload):
    try:
        return isinstance(payload, dict) and bool(payload.get("_error"))
    except Exception:
        return True


def _is_last_page(payload, page_size):
    try:
        total_count = _find_first_int(payload, {"totalcount", "total_count", "totalcnt"})
        page_no = _find_first_int(payload, {"pageno", "page_no", "page"})
        if total_count and page_no:
            return page_no * int(page_size) >= total_count

        rows = len(_normalize_item_node(payload))
        return rows == 0 or rows < int(page_size)
    except Exception:
        return False


def _find_first_int(value, names):
    try:
        if isinstance(value, dict):
            for key, child in value.items():
                if str(key).lower() in names:
                    try:
                        return int(child)
                    except Exception:
                        continue
                found = _find_first_int(child, names)
                if found:
                    return found
        elif isinstance(value, list):
            for child in value:
                found = _find_first_int(child, names)
                if found:
                    return found
    except Exception:
        return 0
    return 0


def _make_fallback_record_id(seed):
    try:
        import hashlib

        text = _clean_text(seed) or datetime.now().isoformat(timespec="microseconds")
        return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]
    except Exception:
        return datetime.now().strftime("%Y%m%d%H%M%S%f")


def _stringify(value):
    try:
        return json.dumps(value, ensure_ascii=False)
    except Exception:
        try:
            return str(value)
        except Exception:
            return ""


if __name__ == "__main__":
    if not get_api_key():
        print("API key not configured")
    else:
        print(json.dumps(debug_government_personnel_api(page_no=1, page_size=3), ensure_ascii=False, indent=2))
