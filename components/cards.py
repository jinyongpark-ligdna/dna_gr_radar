import re
from html import escape

import streamlit as st


BUDGET_COMMITTEE_NAME = "예산결산특별위원회"
COMMITTEE_SHORT_NAMES = {
    "국회운영위원회": "운영위",
    "운영위원회": "운영위",
    "법제사법위원회": "법사위",
    "정무위원회": "정무위",
    "기획재정위원회": "기재위",
    "재정경제기획위원회": "기재위",
    "교육위원회": "교육위",
    "과학기술정보방송통신위원회": "과방위",
    "외교통일위원회": "외통위",
    "국방위원회": "국방위",
    "행정안전위원회": "행안위",
    "문화체육관광위원회": "문체위",
    "농림축산식품해양수산위원회": "농해수위",
    "산업통상자원중소벤처기업위원회": "산자중기위",
    "보건복지위원회": "복지위",
    "기후에너지환경노동위원회": "기환노위",
    "국토교통위원회": "국토위",
    "정보위원회": "정보위",
    "여성가족위원회": "여가위",
    "성평등가족위원회": "여가위",
}
STANDING_COMMITTEES = {
    "국회운영위원회",
    "법제사법위원회",
    "정무위원회",
    "재정경제기획위원회",
    "교육위원회",
    "과학기술정보방송통신위원회",
    "외교통일위원회",
    "국방위원회",
    "행정안전위원회",
    "문화체육관광위원회",
    "농림축산식품해양수산위원회",
    "산업통상자원중소벤처기업위원회",
    "보건복지위원회",
    "기후에너지환경노동위원회",
    "국토교통위원회",
    "정보위원회",
    "성평등가족위원회",
}
PARTY_COLORS = {
    "더불어민주당": "#2364d2",
    "국민의힘": "#d04444",
    "조국혁신당": "#1f3f8b",
    "개혁신당": "#e46d1f",
    "진보당": "#7c3bb5",
    "기본소득당": "#16845b",
    "사회민주당": "#d33f6a",
    "무소속": "#6b7280",
}
BADGE_COLORS = {
    "standing": ("#eaf7f1", "#16845b", "#c8eadc"),
    "budget": ("#fff1b8", "#7a4b00", "#f2d56b"),
    "term": ("#eef2f7", "#475569", "#d6dee9"),
    "gray": ("#f1f4f8", "#526078", "#dde5ef"),
}


def _text(value, fallback="-"):
    value = str(value or "").strip()
    return escape(value) if value else fallback


def _badge(label, tone="gray"):
    return f'<span class="gr-badge gr-badge-{tone}">{_text(label)}</span>'


def _hex_to_rgba(color, alpha):
    color = str(color or "").strip().lstrip("#")
    if len(color) != 6:
        return f"rgba(107, 114, 128, {alpha})"
    red = int(color[0:2], 16)
    green = int(color[2:4], 16)
    blue = int(color[4:6], 16)
    return f"rgba({red}, {green}, {blue}, {alpha})"


def render_badge(label, color_type, variant="soft"):
    if str(color_type).startswith("#"):
        if variant == "solid":
            background = color_type
            border = color_type
            text_color = "#ffffff"
            badge_class = "gr-badge-solid"
        else:
            background = _hex_to_rgba(color_type, 0.14)
            border = _hex_to_rgba(color_type, 0.28)
            text_color = color_type
            badge_class = "gr-badge-soft"
    else:
        background, text_color, border = BADGE_COLORS.get(color_type, BADGE_COLORS["gray"])
        badge_class = "gr-badge-soft"

    return (
        f'<span class="gr-badge {badge_class}" '
        f'style="background:{escape(background)};border-color:{escape(border)};color:{escape(text_color)};">'
        f'{_text(label)}</span>'
    )


def _normalize_committee_name(value):
    return re.sub(r"\s+", "", str(value or "").strip())


def _is_standing_committee(name):
    name = str(name or "").strip()
    if name in STANDING_COMMITTEES:
        return True
    return name.endswith("위원회") and "특별" not in name


def parse_committees(row):
    committees = []
    for field in ("CMIT_NM", "CMITS"):
        raw_value = str(row.get(field, "") or "")
        for value in re.split(r"[,/;\n\r]+", raw_value):
            name = re.sub(r"\s+", " ", value).strip()
            if name and name not in committees:
                committees.append(name)
    return committees


def get_primary_standing_committee(row):
    for committee in parse_committees(row):
        if _is_standing_committee(committee):
            return committee
    return ""


def get_committee_short_name(committee_name):
    committee_name = str(committee_name or "").strip()
    return COMMITTEE_SHORT_NAMES.get(committee_name, committee_name)


def has_budget_committee(row):
    return any(
        _normalize_committee_name(committee) == _normalize_committee_name(BUDGET_COMMITTEE_NAME)
        for committee in parse_committees(row)
    )


def get_party_color(party_name):
    return PARTY_COLORS.get(str(party_name or "").strip(), "#6b7280")


def get_member_role_in_selected_committee(row, selected_committee):
    if selected_committee == "전체":
        return ""
    return str(row.get("COMMITTEE_ROLE_DETAIL", "") or row.get("COMMITTEE_ROLE", "위원") or "위원")


def get_sort_key_for_all_members(row):
    return str(row.get("HG_NM", "") or row.get("HG_NM_CLEAN", "")).strip()


def get_sort_key_for_committee_view(row, selected_committee):
    if selected_committee == "전체":
        return (get_sort_key_for_all_members(row),)
    return (
        int(row.get("COMMITTEE_SORT_RANK", 6) or 6),
        get_sort_key_for_all_members(row),
    )


def _role_badge(row, selected_committee):
    role = get_member_role_in_selected_committee(row, selected_committee)
    if not role:
        return ""
    is_leadership_role = role in {"위원장", "여당 간사", "야당 간사", "간사"}
    label = "간사" if "간사" in role else "위원장" if role == "위원장" else "위원"
    variant = "solid" if is_leadership_role else "soft"
    return render_badge(label, get_party_color(row.get("POLY_NM", "")), variant)


def _term_badge(row):
    term = str(row.get("REELE_GBN_NM", "") or "").strip()
    return render_badge(term, "term", "soft") if term else ""


def _committee_badges(row):
    badges = []
    term_badge = _term_badge(row)
    if term_badge:
        badges.append(term_badge)
    primary_committee = get_primary_standing_committee(row)
    if primary_committee:
        badges.append(render_badge(get_committee_short_name(primary_committee), "standing", "soft"))
    if has_budget_committee(row):
        badges.append(render_badge("예산특위", "budget", "soft"))
    return '<div class="gr-badge-row">' + "".join(badges) + "</div>"


def _committee_view_badges(row, selected_committee):
    badges = [_role_badge(row, selected_committee)]
    term_badge = _term_badge(row)
    if term_badge:
        badges.append(term_badge)
    if has_budget_committee(row):
        badges.append(render_badge("예산특위", "budget", "soft"))
    return '<div class="gr-badge-row">' + "".join([badge for badge in badges if badge]) + "</div>"


def _photo_html(row, css_class="gr-photo"):
    photo_url = str(row.get("NAAS_PIC", "")).strip()
    name = str(row.get("HG_NM", "") or row.get("member_name", "") or "?").strip()
    initial = escape(name[:1] or "?")

    if photo_url:
        return f'<img class="{css_class}" src="{escape(photo_url)}" alt="{escape(name)}">'
    return f'<div class="gr-avatar">{initial}</div>'


def _format_member_schedule_date(value):
    if not value:
        return "-"
    try:
        return value.strftime("%Y.%m.%d")
    except AttributeError:
        return _text(value)


def _member_schedule_matches(schedule_df, row):
    member_name = str(row.get("HG_NM", "") or "").strip()
    member_code = str(row.get("MONA_CD", "") or "").strip()
    primary_committee = get_primary_standing_committee(row)

    if schedule_df.empty:
        return schedule_df

    mask = schedule_df["category"].astype(str).eq("본회의")

    if primary_committee:
        mask = mask | (
            schedule_df["category"].astype(str).eq("상임위")
            & schedule_df["committee"].astype(str).str.contains(primary_committee, regex=False, na=False)
        )

    if member_code:
        mask = mask | schedule_df["host_member_ids"].astype(str).str.contains(member_code, regex=False, na=False)
    if member_name:
        name_mask = schedule_df["host_member_names"].astype(str).str.contains(member_name, regex=False, na=False)
        text_mask = (
            schedule_df["title"].astype(str).str.contains(member_name, regex=False, na=False)
            | schedule_df["host"].astype(str).str.contains(member_name, regex=False, na=False)
            | schedule_df["agenda"].astype(str).str.contains(member_name, regex=False, na=False)
        )
        mask = mask | name_mask | text_mask

    return schedule_df[mask].sort_values(["date_parsed", "time"], na_position="last")


def _render_member_schedule_cards(schedule_df, row):
    related = _member_schedule_matches(schedule_df, row)
    if related.empty:
        st.info("연결된 일정이 아직 없습니다.")
        return

    for _, schedule in related.head(8).iterrows():
        st.markdown(
            f"""
            <article class="gr-member-schedule-card">
                <div class="gr-schedule-topline">
                    {_badge(schedule.get("category", ""), "blue" if schedule.get("category") == "본회의" else "green")}
                    <strong>{_format_member_schedule_date(schedule.get("date_parsed"))} {escape(str(schedule.get("time", "") or ""))}</strong>
                </div>
                <h3>{_text(schedule.get("title", ""))}</h3>
                <div class="gr-schedule-meta">
                    <div><span>위원회</span><strong>{_text(schedule.get("committee", ""))}</strong></div>
                    <div><span>장소</span><strong>{_text(schedule.get("location", ""))}</strong></div>
                    <div><span>주최</span><strong>{_text(schedule.get("host", ""))}</strong></div>
                </div>
            </article>
            """,
            unsafe_allow_html=True,
        )


def render_member_cards(filtered_df, selected_committee):
    if filtered_df.empty:
        st.warning("조건에 맞는 의원이 없습니다.")
        return

    card_cols = st.columns(4)

    for idx, row in filtered_df.reset_index(drop=True).iterrows():
        is_all_members_view = selected_committee == "전체"
        name = row.get("HG_NM", "")
        badge_html = (
            _committee_view_badges(row, selected_committee)
            if not is_all_members_view
            else _committee_badges(row)
        )
        party = row.get("POLY_NM", "")
        district = row.get("ORIG_NM", "")

        card_html = f"""
            <article class="gr-profile-card gr-profile-card-directory">
                <div class="gr-directory-photo-wrap">
                    {_photo_html(row, "gr-photo gr-directory-photo")}
                </div>
                <div class="gr-profile-summary gr-directory-summary">
                    <h3>{_text(name)}</h3>
                    {badge_html}
                    <p class="gr-member-party">{_text(party)}</p>
                    <p class="gr-member-district">{_text(district)}</p>
                </div>
            </article>
            """

        with card_cols[idx % 4]:
            st.markdown(card_html, unsafe_allow_html=True)

            if st.button("프로필 보기", key=f"member-detail-{idx}-{row.get('MONA_CD', name)}", use_container_width=True):
                st.session_state["selected_member_code"] = row.get("MONA_CD", "")
                st.session_state["selected_member_name"] = name


def render_member_detail(row):
    from services.data_loader import load_schedule

    committees = parse_committees(row)
    standing_committees = [name for name in committees if _is_standing_committee(name)]
    special_committees = [name for name in committees if not _is_standing_committee(name)]
    schedule_df = load_schedule()
    related_schedule = _member_schedule_matches(schedule_df, row)
    st.markdown(
        f"""
        <section class="gr-detail-shell">
            <div class="gr-detail-header">
                {_photo_html(row)}
                <div>
                    <div>{_badge(row.get("JOB_RES_NM", "국회의원"), "blue")}</div>
                    <h2>{_text(row.get("HG_NM", ""))}</h2>
                    <p>{_text(row.get("POLY_NM", ""))} · {_text(row.get("ORIG_NM", ""))}</p>
                </div>
            </div>
            <div class="gr-detail-kpis">
                <div><span>주최 행사</span><strong>{len(related_schedule[related_schedule["category"].astype(str).eq("의원실 행사")])}</strong></div>
                <div><span>향후 일정</span><strong>{len(related_schedule)}</strong></div>
                <div><span>소속 위원회</span><strong>{len(standing_committees)}</strong></div>
                <div><span>보좌진</span><strong>{sum(1 for field in ("STAFF", "SECRETARY", "SECRETARY2") if str(row.get(field, "") or "").strip())}</strong></div>
            </div>
        </section>
        """,
        unsafe_allow_html=True,
    )

    tab_basic, tab_committee, tab_staff, tab_schedule, tab_contact = st.tabs(
        ["기본정보", "위원회", "보좌진", "주요 일정", "연락처"]
    )

    with tab_basic:
        col1, col2, col3 = st.columns(3)
        col1.metric("정당", row.get("POLY_NM", "-"))
        col2.metric("지역구", row.get("ORIG_NM", "-"))
        col3.metric("선수", row.get("REELE_GBN_NM", "-"))
        if row.get("MEM_TITLE", ""):
            st.markdown(row.get("MEM_TITLE", "").replace("\r\n", "\n"))

    with tab_committee:
        standing_html = "".join(_badge(name, "blue") for name in standing_committees)
        special_html = "".join(
            _badge(name, "budget" if _normalize_committee_name(name) == _normalize_committee_name(BUDGET_COMMITTEE_NAME) else "gray")
            for name in special_committees
        )
        st.markdown(
            f"""
            <div class="gr-compact-list">
                <div><strong>대표 상임위</strong><span>{_text(get_primary_standing_committee(row))}</span></div>
                <div><strong>상임위원회</strong><span class="gr-detail-badges">{standing_html or "-"}</span></div>
                <div><strong>특별위원회</strong><span class="gr-detail-badges">{special_html or "-"}</span></div>
                <div><strong>예산결산특별위원회</strong><span>{'포함' if has_budget_committee(row) else '미포함'}</span></div>
                <div><strong>직책</strong><span>{_text(row.get("JOB_RES_NM", ""))}</span></div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with tab_staff:
        st.markdown(
            f"""
            <div class="gr-compact-list">
                <div><strong>보좌관</strong><span>{_text(row.get("STAFF", ""))}</span></div>
                <div><strong>선임비서관</strong><span>{_text(row.get("SECRETARY", ""))}</span></div>
                <div><strong>비서관</strong><span>{_text(row.get("SECRETARY2", ""))}</span></div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with tab_schedule:
        _render_member_schedule_cards(schedule_df, row)

    with tab_contact:
        st.markdown(
            f"""
            <div class="gr-compact-list">
                <div><strong>전화번호</strong><span>{_text(row.get("TEL_NO", ""))}</span></div>
                <div><strong>이메일</strong><span>{_text(row.get("E_MAIL", ""))}</span></div>
                <div><strong>홈페이지</strong><span>{_text(row.get("HOMEPAGE", ""))}</span></div>
                <div><strong>의원실</strong><span>{_text(row.get("ASSEM_ADDR", ""))}</span></div>
            </div>
            """,
            unsafe_allow_html=True,
        )


def render_staff_cards(result_df):
    if result_df.empty:
        st.warning("조건에 맞는 보좌진이 없습니다.")
        return

    card_cols = st.columns(4)

    for idx, row in result_df.reset_index(drop=True).iterrows():
        position = row.get("position", "")
        tone = "blue" if position == "보좌관" else "green" if position == "선임비서관" else "gray"

        with card_cols[idx % 4]:
            st.markdown(
                f"""
                <article class="gr-staff-card">
                    <div>{_badge(position, tone)}</div>
                    <h3>{_text(row.get("staff_name", ""))}</h3>
                    <p>{_text(row.get("member_name", ""))} 의원실</p>
                    <div class="gr-meta-grid">
                        <div><span>정당</span><strong>{_text(row.get("party", ""))}</strong></div>
                        <div><span>지역구</span><strong>{_text(row.get("district", ""))}</strong></div>
                        <div><span>상임위</span><strong>{_text(row.get("committee", ""))}</strong></div>
                        <div><span>이동 이력</span><strong>준비 중</strong></div>
                    </div>
                </article>
                """,
                unsafe_allow_html=True,
            )
