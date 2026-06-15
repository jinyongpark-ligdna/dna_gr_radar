from html import escape

import streamlit as st


STATUS_BADGE_TONES = {
    "확정": "green",
    "추정": "amber",
    "주의": "amber",
    "위험": "red",
    "원문 확인 필요": "blue",
}

ACTION_TAG_TONES = {
    "연락 필요": "red",
    "메모 업데이트": "blue",
    "보류": "gray",
    "동명이인 확인": "amber",
    "사전자료 준비": "green",
    "API 연결": "blue",
    "CSV 업로드": "green",
    "원문 확인": "amber",
}


def _clean_text(value, fallback="-"):
    value = "" if value is None else str(value).strip()
    return escape(value) if value else fallback


def _badge_html(label, tone="gray"):
    return f'<span class="gr-badge gr-badge-{tone}">{_clean_text(label)}</span>'


def demo_badge(render=False):
    """Use whenever MOCK_, SAMPLE_, or DEMO_ data is rendered on screen."""
    html = _badge_html("데모 데이터", "amber")
    if render:
        st.markdown(html, unsafe_allow_html=True)
    return html


def status_badge(status, render=False):
    label = _clean_text(status, "상태 확인 필요")
    tone = STATUS_BADGE_TONES.get(str(status).strip(), "gray")
    html = _badge_html(label, tone)
    if render:
        st.markdown(html, unsafe_allow_html=True)
    return html


def action_tags(tags, render=False):
    if tags is None:
        values = []
    elif isinstance(tags, str):
        values = [tags]
    else:
        values = [str(tag) for tag in tags if str(tag).strip()]

    html = '<span class="gr-badge gr-badge-gray">액션 없음</span>'
    if values:
        html = " ".join(_badge_html(tag, ACTION_TAG_TONES.get(tag, "gray")) for tag in values)

    if render:
        st.markdown(f'<div class="gr-badge-row">{html}</div>', unsafe_allow_html=True)
    return html


def empty_state(title, description=None, actions=None):
    action_html = action_tags(actions) if actions else ""
    description_html = f"<br>{_clean_text(description, '')}" if description else ""
    actions_html = f'<div class="gr-badge-row" style="margin-top:.65rem;">{action_html}</div>' if action_html else ""
    st.markdown(
        f"""
        <div class="gr-empty-state">
            <strong>{_clean_text(title)}</strong>{description_html}
            {actions_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


def has_demo_items(items):
    return any(isinstance(item, dict) and item.get("_is_demo") for item in (items or []))


def mark_demo_items(items):
    return [{**item, "_is_demo": True} if isinstance(item, dict) else item for item in (items or [])]
