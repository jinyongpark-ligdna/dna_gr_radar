from pathlib import Path

import streamlit as st


ROOT_DIR = Path(__file__).resolve().parents[1]
STYLE_FILE = ROOT_DIR / "static" / "styles.css"


def configure_page():
    st.set_page_config(page_title="GR Radar", page_icon="GR", layout="wide")
    load_design_system()


def load_design_system():
    if STYLE_FILE.exists():
        st.markdown(
            f"<style>{STYLE_FILE.read_text(encoding='utf-8')}</style>",
            unsafe_allow_html=True,
        )


def render_page_header(kicker, title, subtitle):
    st.markdown(
        f"""
        <section class="gr-page-header">
            <div>
                <p class="gr-kicker">{kicker}</p>
                <h1>{title}</h1>
                <p>{subtitle}</p>
            </div>
            <span class="gr-live-pill">Live workspace</span>
        </section>
        """,
        unsafe_allow_html=True,
    )


def render_metric_card(label, value, detail="", tone="default"):
    st.markdown(
        f"""
        <div class="gr-kpi-card gr-kpi-{tone}">
            <span>{label}</span>
            <strong>{value}</strong>
            <small>{detail}</small>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_section_title(title, caption=""):
    st.markdown(
        f"""
        <div class="gr-section-title">
            <h2>{title}</h2>
            <p>{caption}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_placeholder_page(title, caption):
    render_page_header("Roadmap", title, caption)

    col1, col2, col3 = st.columns([1.1, 1, 1])
    with col1:
        st.markdown(
            """
            <div class="gr-feature-panel">
                <span class="gr-badge gr-badge-blue">설계 중</span>
                <h3>업무 흐름에 맞춘 CRM 모듈</h3>
                <p>데이터 연동 전에도 동일한 제품 톤과 정보 구조를 유지하도록 준비된 화면입니다.</p>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with col2:
        st.markdown(
            """
            <div class="gr-compact-list">
                <div><strong>데이터 소스</strong><span>CSV 구조 유지</span></div>
                <div><strong>권한/알림</strong><span>후속 연동 예정</span></div>
                <div><strong>상세 화면</strong><span>CRM 뷰 확장 가능</span></div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with col3:
        st.markdown(
            """
            <div class="gr-timeline-card">
                <span>Next</span>
                <h3>모니터링 자동화</h3>
                <p>의원, 부처, 일정, 법안 단위로 추적 대상을 묶는 구조를 적용할 수 있습니다.</p>
            </div>
            """,
            unsafe_allow_html=True,
        )
