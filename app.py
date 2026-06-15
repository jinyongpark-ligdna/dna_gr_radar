import json
import runpy
from pathlib import Path

import streamlit as st

from components.layout import configure_page, render_page_header, render_placeholder_page
from components.ui_helpers import action_tags, demo_badge, empty_state, status_badge
from data_updater import update_all_data


ROOT_DIR = Path(__file__).resolve().parent
UPDATE_LOG_FILE = ROOT_DIR / "data" / "update_log.json"

DEFAULT_SELECTION = ("홈", "", "Morning Radar")

PAGE_ROUTES = {
    ("홈", "", "Morning Radar"): {"label": "Morning Radar", "page_path": "pages/00_홈_대시보드.py"},
    ("일정", "", "통합 캘린더"): {"label": "통합 캘린더", "page_path": "pages/04_일정_페이지.py"},
    ("일정", "", "국회 일정"): {"label": "국회 일정", "page_path": "pages/04_일정_페이지.py"},
    ("인물", "", "의원"): {"label": "의원", "page_path": "pages/01_의원_검색.py"},
    ("인물", "", "보좌진"): {"label": "보좌진", "page_path": "pages/02_보좌진_검색.py"},
    ("인물", "", "정부 인사"): {"label": "정부 인사", "page_path": "pages/03_부처_페이지.py"},
    ("데이터", "", "업데이트 현황"): {"label": "업데이트 현황", "page_path": "pages/10_설정_데이터_관리.py"},
    # Compatibility routes used by existing in-page navigation helpers.
    ("Dash Board", "", "홈"): {"label": "Dash Board", "page_path": "pages/00_홈_대시보드.py"},
    ("인물", "", "인물"): {"label": "인물", "page_path": "pages/07_인물_허브.py"},
    ("인물", "국회", "국회"): {"label": "국회", "page_path": "pages/08_국회_인물_메인.py"},
    ("인물", "국회", "의원"): {"label": "의원", "page_path": "pages/01_의원_검색.py"},
    ("인물", "국회", "보좌진"): {"label": "보좌진", "page_path": "pages/02_보좌진_검색.py"},
    ("인물", "정부", "정부"): {"label": "정부", "page_path": "pages/09_정부_인물_메인.py"},
    ("인물", "정부", "정부 인사"): {"label": "정부 인사", "page_path": "pages/03_부처_페이지.py"},
    ("일정", "", "일정"): {"label": "일정", "page_path": "pages/04_일정_페이지.py"},
    ("설정/데이터 관리", "", "설정/데이터 관리"): {
        "label": "설정/데이터 관리",
        "page_path": "pages/10_설정_데이터_관리.py",
    },
}

SCHEDULE_CATEGORY_BY_ROUTE = {
    ("일정", "", "일정"): "",
}


def _rerun():
    if hasattr(st, "rerun"):
        st.rerun()
    else:
        st.experimental_rerun()


def _ensure_menu_state():
    if "selected_main" not in st.session_state:
        st.session_state["selected_main"] = DEFAULT_SELECTION[0]
    if "selected_middle" not in st.session_state:
        st.session_state["selected_middle"] = DEFAULT_SELECTION[1]
    if "selected_page" not in st.session_state:
        st.session_state["selected_page"] = DEFAULT_SELECTION[2]
    if "people_menu_open" not in st.session_state:
        st.session_state["people_menu_open"] = st.session_state["selected_main"] == "인물"

    route_key = (
        st.session_state.get("selected_main"),
        st.session_state.get("selected_middle"),
        st.session_state.get("selected_page"),
    )
    if route_key not in PAGE_ROUTES:
        _select_menu(*DEFAULT_SELECTION)


def _select_menu(main, middle, page):
    st.session_state["selected_main"] = main
    st.session_state["selected_middle"] = middle
    st.session_state["selected_page"] = page

    if main == "인물":
        st.session_state["people_menu_open"] = True
    if main in {"일정", "인물", "입법·정책", "데이터"}:
        st.session_state[_section_open_key(main)] = True

    route_key = (main, middle, page)
    if route_key in SCHEDULE_CATEGORY_BY_ROUTE and SCHEDULE_CATEGORY_BY_ROUTE[route_key]:
        schedule_category = SCHEDULE_CATEGORY_BY_ROUTE[route_key]
        st.session_state["schedule_menu_category"] = schedule_category
        st.query_params["category"] = schedule_category
        if "date" in st.query_params:
            del st.query_params["date"]
    else:
        st.session_state.pop("schedule_menu_category", None)


def _is_selected(main, middle="", page=""):
    return (
        st.session_state.get("selected_main") == main
        and st.session_state.get("selected_middle") == middle
        and st.session_state.get("selected_page") == page
    )


def _is_section_selected(main, middle=""):
    if st.session_state.get("selected_main") != main:
        return False
    if middle:
        return st.session_state.get("selected_middle") == middle
    return True


def _sidebar_button(label, main, middle, page, selected=None, key_suffix=None):
    selected = _is_selected(main, middle, page) if selected is None else selected
    button_type = "primary" if selected else "secondary"
    if st.sidebar.button(
        label,
        key=f"menu::{key_suffix or label}::{main}::{middle}::{page}",
        type=button_type,
        use_container_width=True,
    ):
        _select_menu(main, middle, page)
        _rerun()


def _section_open_key(section):
    return f"sidebar_section_open::{section}"


def _is_sidebar_section_open(section):
    key = _section_open_key(section)
    if key not in st.session_state:
        st.session_state[key] = _is_section_selected(section)
    return bool(st.session_state[key])


def _sidebar_section_toggle(icon, section):
    is_open = _is_sidebar_section_open(section)
    chevron = "▼" if is_open else "▶"
    if st.sidebar.button(
        f"{chevron} {icon} {section}",
        key=f"menu::section-toggle::{section}",
        type="secondary",
        use_container_width=True,
    ):
        st.session_state[_section_open_key(section)] = not is_open
        _rerun()


def _sidebar_muted_item(label, caption="준비 중"):
    st.sidebar.markdown(
        f"""
        <div class="gr-sidebar-muted-item">
            <span>{label}</span>
            <small>{caption}</small>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _format_sidebar_timestamp(value):
    text = str(value or "").strip()
    if not text:
        return "-"
    return text.replace("-", ".")[:16]


def _latest_update_from(log_data, keys):
    timestamps = [
        str(log_data.get(key, {}).get("last_updated", "")).strip()
        for key in keys
        if isinstance(log_data.get(key), dict)
    ]
    timestamps = [timestamp for timestamp in timestamps if timestamp]
    if not timestamps:
        return "-"
    return _format_sidebar_timestamp(max(timestamps))


def _load_sidebar_update_summary():
    try:
        log_data = json.loads(UPDATE_LOG_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        log_data = {}
    return {
        "국회": _latest_update_from(log_data, ["members", "staff", "committees", "schedule", "bills"]),
        "정부": _latest_update_from(log_data, ["personnel"]),
    }


def _render_sidebar_update_panel():
    updates = _load_sidebar_update_summary()
    rows = "".join(
        f"<div><span>{label}</span><strong>{timestamp}</strong></div>"
        for label, timestamp in updates.items()
    )
    st.sidebar.markdown(
        f"""
        <div class="gr-sidebar-divider"></div>
        <div class="gr-sidebar-update">
            <p>🔄 마지막 업데이트</p>
            {rows}
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_sidebar_menu():
    _ensure_menu_state()

    st.sidebar.markdown('<div class="gr-sidebar-brand">GR Radar</div>', unsafe_allow_html=True)

    _sidebar_button("🏠 Morning Radar", "홈", "", "Morning Radar", key_suffix="Morning Radar")

    st.sidebar.markdown('<div class="gr-sidebar-divider"></div>', unsafe_allow_html=True)

    _sidebar_section_toggle("📅", "일정")
    if _is_sidebar_section_open("일정"):
        _sidebar_button("통합 캘린더", "일정", "", "통합 캘린더")
        _sidebar_button("국회 일정", "일정", "", "국회 일정")
        _sidebar_muted_item("정부 일정")

    st.sidebar.markdown('<div class="gr-sidebar-divider"></div>', unsafe_allow_html=True)

    _sidebar_section_toggle("👥", "인물")
    if _is_sidebar_section_open("인물"):
        _sidebar_button("의원", "인물", "", "의원")
        _sidebar_button("보좌진", "인물", "", "보좌진")
        _sidebar_button("정부 인사", "인물", "", "정부 인사")

    st.sidebar.markdown('<div class="gr-sidebar-divider"></div>', unsafe_allow_html=True)

    _sidebar_section_toggle("📑", "입법·정책")
    if _is_sidebar_section_open("입법·정책"):
        _sidebar_muted_item("의안 모니터링")
        _sidebar_muted_item("유관 법안")
        _sidebar_muted_item("정부 정책·보도자료")

    st.sidebar.markdown('<div class="gr-sidebar-divider"></div>', unsafe_allow_html=True)

    _sidebar_section_toggle("🗄", "데이터")
    if _is_sidebar_section_open("데이터"):
        _sidebar_button("업데이트 현황", "데이터", "", "업데이트 현황")
        _sidebar_muted_item("데이터 출처")
        _sidebar_muted_item("수집 로그")

    _render_sidebar_update_panel()


def render_breadcrumb():
    main = st.session_state["selected_main"]
    middle = st.session_state["selected_middle"]
    page = st.session_state["selected_page"]
    parts = [main]
    if middle:
        parts.append(middle)
    if page and page not in {main, middle}:
        parts.append(page)
    st.markdown(
        f'<div class="gr-breadcrumb">현재 화면: {" &gt; ".join(parts)}</div>',
        unsafe_allow_html=True,
    )


def _run_page(page_path):
    runpy.run_path(str(ROOT_DIR / page_path), run_name="__main__")


def _render_coming_soon(main, middle, page):
    location = " > ".join([part for part in [main, middle, page] if part])
    render_placeholder_page("준비 중입니다", f"{location} 화면은 현재 준비 중입니다.")


def _render_settings_data_management():
    render_page_header(
        "Operations",
        "설정/데이터 관리",
        "대관 레이더의 데이터 원천, 연동 상태, 업데이트 기준을 관리하기 위한 준비 화면입니다.",
    )

    status_badge("원문 확인 필요", render=True)
    st.info("이번 단계에서는 기능을 붙이지 않고, 다음 구현 범위와 운영 기준만 정리합니다.")
    st.markdown(
        """
        <div class="gr-compact-list">
            <div><strong>데이터 원천 관리</strong><span>의원, 보좌진, 일정, 정부 인사 데이터의 출처와 갱신 기준 관리</span></div>
            <div><strong>API 연동 상태</strong><span>국회·정부·외부 API 연결 상태와 인증 정보 점검</span></div>
            <div><strong>업데이트 로그</strong><span>자동 수집, 수동 갱신, 실패 이력과 마지막 성공 시각 확인</span></div>
            <div><strong>데모 데이터 표시 기준</strong><span>실데이터와 예시 데이터가 섞이지 않도록 표시 규칙 관리</span></div>
            <div><strong>수동 업로드/CSV 관리</strong><span>CSV 업로드, 임시 보정, 원천 파일 교체 흐름 관리</span></div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.markdown(
        f"""
        <div class="gr-feature-panel">
            <span>{demo_badge()}</span>
            <h3>데모 데이터 표시 기준</h3>
            <p>MOCK_, SAMPLE_, DEMO_ 접두사가 붙은 상수나 fallback 데이터는 화면에 표시될 때 이 배지를 함께 노출합니다.</p>
            <div class="gr-badge-row">{action_tags(["API 연결", "CSV 업로드", "원문 확인"])}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    empty_state(
        "데이터 관리 기능은 아직 연결되지 않았습니다.",
        "다음 단계에서 원천 관리, 연동 상태, 업데이트 로그, 수동 업로드 흐름을 순서대로 붙일 수 있습니다.",
        ["API 연결", "CSV 업로드", "원문 확인"],
    )


def route_page():
    main = st.session_state["selected_main"]
    middle = st.session_state["selected_middle"]
    page = st.session_state["selected_page"]
    route_key = (main, middle, page)

    route = PAGE_ROUTES.get(route_key)
    if route:
        page_path = route.get("page_path")
        if page_path:
            _run_page(page_path)
            return
        if route.get("render_key") == "settings_data_management":
            _render_settings_data_management()
            return

    _render_coming_soon(main, middle, page)


def run_startup_update_check():
    if st.session_state.get("startup_update_checked"):
        return
    st.session_state["startup_update_checked"] = True
    try:
        st.session_state["startup_update_result"] = update_all_data(force=False)
    except Exception as exc:
        st.session_state["startup_update_error"] = str(exc)


def render_app():
    run_startup_update_check()
    render_sidebar_menu()
    render_breadcrumb()
    route_page()


configure_page()

if hasattr(st, "navigation") and hasattr(st, "Page"):
    try:
        current_page = st.navigation(
            [st.Page(render_app, title="GR Radar", default=True)],
            position="hidden",
        )
    except TypeError:
        current_page = st.navigation([st.Page(render_app, title="GR Radar", default=True)])
    current_page.run()
else:
    render_app()
