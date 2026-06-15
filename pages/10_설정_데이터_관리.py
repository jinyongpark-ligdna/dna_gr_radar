from pathlib import Path

import pandas as pd
import streamlit as st

from components.layout import render_metric_card, render_page_header, render_section_title
from data_updater import (
    load_update_log,
    update_bills_data,
    update_committees_data,
    update_members_data,
    update_personnel_data,
    update_schedule_data,
    update_staff_data,
)


DATA_DIR = Path("data")

DATASETS = [
    {
        "key": "members",
        "name": "국회의원",
        "file": DATA_DIR / "members_current.csv",
        "cycle": "일 1회",
        "updater": update_members_data,
        "refresh_enabled": True,
    },
    {
        "key": "staff",
        "name": "보좌진",
        "file": DATA_DIR / "staff_master.csv",
        "cycle": "일 1회",
        "updater": update_staff_data,
        "refresh_enabled": True,
    },
    {
        "key": "committees",
        "name": "상임위원회",
        "file": DATA_DIR / "committees_current.csv",
        "cycle": "일 1회",
        "updater": update_committees_data,
        "refresh_enabled": True,
    },
    {
        "key": "schedule",
        "name": "일정",
        "file": DATA_DIR / "schedule_summary.csv",
        "cycle": "1시간마다",
        "updater": update_schedule_data,
        "refresh_enabled": True,
    },
    {
        "key": "personnel",
        "name": "정부 인사",
        "file": DATA_DIR / "government_personnel_current.csv",
        "cycle": "일 1회",
        "updater": update_personnel_data,
        "refresh_enabled": True,
    },
    {
        "key": "bills",
        "name": "법안",
        "file": DATA_DIR / "bills_current.csv",
        "cycle": "일 1회",
        "updater": update_bills_data,
        "refresh_enabled": True,
    },
    {
        "key": "news_keywords",
        "name": "뉴스/키워드",
        "file": DATA_DIR / "news_keywords_current.csv",
        "cycle": "추후 연동",
        "updater": None,
        "refresh_enabled": False,
    },
]


def _safe_update_log():
    try:
        log = load_update_log()
        return log if isinstance(log, dict) else {}
    except Exception:
        return {}


def _int_value(value):
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _file_status(path):
    try:
        if not path.exists():
            return "데이터 파일 없음"
        if path.stat().st_size == 0:
            return "빈 데이터 파일"
        return "파일 확인"
    except OSError:
        return "데이터 파일 확인 실패"


def _build_row(dataset, log):
    item = log.get(dataset["key"], {}) if isinstance(log, dict) else {}
    file_state = _file_status(dataset["file"])
    has_log = bool(item)

    raw_status = str(item.get("status", "")).strip() if has_log else "unlinked"
    status = {"success": "성공", "failed": "실패", "unlinked": "상태 로그 미연동"}.get(raw_status, raw_status)
    if file_state != "파일 확인":
        status = file_state

    message = str(item.get("message", "")).strip() if has_log else "업데이트 로그 없음"
    if raw_status == "failed" and message:
        error_message = message
    elif file_state != "파일 확인":
        error_message = file_state
    elif not has_log:
        error_message = "업데이트 로그 없음"
    else:
        error_message = ""

    return {
        "key": dataset["key"],
        "데이터명": dataset["name"],
        "최종 업데이트 시간": item.get("last_updated", "업데이트 로그 없음"),
        "신규 건수": _int_value(item.get("added")),
        "수정 건수": _int_value(item.get("updated")),
        "삭제 건수": _int_value(item.get("deleted")),
        "성공/실패 상태": status or "상태 로그 미연동",
        "오류 메시지": error_message or "-",
        "권장 수집 주기": dataset["cycle"],
        "데이터 파일": str(dataset["file"]),
        "_raw_status": raw_status,
        "_dataset": dataset,
    }


def _status_callout(row):
    raw_status = str(row.get("_raw_status", ""))
    status = str(row["성공/실패 상태"])
    if raw_status == "success" and status == "성공":
        st.success("성공")
    elif raw_status == "failed" or "없음" in status or "실패" in status:
        st.error(status)
    elif "미연동" in status:
        st.warning(status)
    else:
        st.info(status)


def _refresh_dataset(dataset):
    if not dataset.get("refresh_enabled") or dataset.get("updater") is None:
        st.info("수집 로직 연동 예정")
        return
    try:
        with st.spinner(f"{dataset['name']} 데이터를 새로고침하고 있습니다."):
            result = dataset["updater"](force=True)
        if isinstance(result, dict) and result.get("status") == "failed":
            st.error(result.get("message", "새로고침 실패"))
        else:
            st.success(f"{dataset['name']} 새로고침이 완료되었습니다.")
        st.cache_data.clear()
    except Exception as exc:
        st.error(f"새로고침 중 오류가 발생했습니다: {exc}")


def render_summary(rows):
    total = len(rows)
    success_count = sum(1 for row in rows if row["성공/실패 상태"] == "성공")
    failed_count = sum(1 for row in rows if row["성공/실패 상태"] == "실패")
    missing_count = sum(1 for row in rows if "데이터 파일 없음" in row["성공/실패 상태"])

    cols = st.columns(4)
    with cols[0]:
        render_metric_card("관리 데이터", f"{total:,}개", "대상 데이터 원천", "blue")
    with cols[1]:
        render_metric_card("성공", f"{success_count:,}개", "업데이트 로그 기준", "green")
    with cols[2]:
        render_metric_card("실패", f"{failed_count:,}개", "오류 메시지 확인 필요", "red")
    with cols[3]:
        render_metric_card("파일 없음", f"{missing_count:,}개", "CSV 존재 여부 기준", "amber")


def render_status_table(rows):
    table_df = pd.DataFrame(
        [
            {
                key: value
                for key, value in row.items()
                if not key.startswith("_") and key not in {"key", "데이터 파일"}
            }
            for row in rows
        ]
    )
    try:
        st.dataframe(table_df, use_container_width=True, hide_index=True)
    except TypeError:
        st.dataframe(table_df, use_container_width=True)


def render_dataset_cards(rows):
    for row in rows:
        dataset = row["_dataset"]
        with st.container():
            top_left, top_right = st.columns([0.74, 0.26])
            with top_left:
                st.subheader(row["데이터명"])
                st.caption(f"권장 수집 주기: {row['권장 수집 주기']} · 파일: {dataset['file'].name}")
            with top_right:
                _status_callout(row)

            metric_cols = st.columns(4)
            with metric_cols[0]:
                st.metric("신규", row["신규 건수"])
            with metric_cols[1]:
                st.metric("수정", row["수정 건수"])
            with metric_cols[2]:
                st.metric("삭제", row["삭제 건수"])
            with metric_cols[3]:
                st.metric("최종 업데이트", row["최종 업데이트 시간"])

            if row["오류 메시지"] != "-":
                st.warning(row["오류 메시지"])
            else:
                st.caption("오류 메시지 없음")

            if st.button(
                f"{row['데이터명']} 수동 새로고침",
                key=f"refresh::{row['key']}",
                use_container_width=True,
            ):
                _refresh_dataset(dataset)
            st.markdown("---")


def render_settings_data_management():
    render_page_header(
        "Operations",
        "설정/데이터 관리",
        "데이터 원천별 업데이트 상태, 오류, 권장 수집 주기와 수동 새로고침을 확인합니다.",
    )

    log = _safe_update_log()
    if not log:
        st.warning("업데이트 로그 없음")

    rows = [_build_row(dataset, log) for dataset in DATASETS]

    render_summary(rows)
    render_section_title("데이터 상태 표", "실제 업데이트 로그가 있으면 우선 사용하고, 없으면 안전한 기본값을 표시합니다.")
    render_status_table(rows)
    render_section_title("데이터별 관리 카드", "각 데이터 원천의 상태와 수동 새로고침을 확인합니다.")
    render_dataset_cards(rows)


render_settings_data_management()
