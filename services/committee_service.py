import re

from services.data_loader import clean_name


GOVERNING_PARTY = "더불어민주당"
INDEPENDENT_PARTY_NAMES = {"무소속", ""}


def _extract_name_and_party(value):
    value = str(value or "").strip()
    match = re.match(r"\s*(.*?)\s*\((.*?)\)\s*$", value)
    if match:
        return clean_name(match.group(1)), match.group(2).strip()
    return clean_name(value), ""


def _is_governing_party(party_name):
    return str(party_name or "").strip() == GOVERNING_PARTY


def _is_independent_or_other(party_name):
    return str(party_name or "").strip() in INDEPENDENT_PARTY_NAMES


def get_committee_role(name, selected_committee, committees_df):
    if selected_committee == "전체":
        return "위원"

    target = committees_df[
        committees_df["COMMITTEE_NAME"].astype(str) == selected_committee
    ]

    if target.empty:
        return "위원"

    row = target.iloc[0]

    chair_name = clean_name(row.get("HG_NM", ""))
    secretary_names = [
        clean_name(x)
        for x in str(row.get("HG_NM_LIST", "")).split(",")
        if clean_name(x)
    ]

    if name == chair_name:
        return "위원장"

    if name in secretary_names:
        return "간사"

    return "위원"


def get_committee_role_detail(name, party_name, selected_committee, committees_df):
    if selected_committee == "전체":
        return "위원"

    target = committees_df[
        committees_df["COMMITTEE_NAME"].astype(str) == selected_committee
    ]

    if target.empty:
        return "위원"

    row = target.iloc[0]
    chair_name, _ = _extract_name_and_party(row.get("HG_NM", ""))
    secretary_entries = [
        _extract_name_and_party(x)
        for x in str(row.get("HG_NM_LIST", "")).split(",")
        if clean_name(x)
    ]

    if name == chair_name:
        return "위원장"

    for secretary_name, secretary_party in secretary_entries:
        if name == secretary_name:
            if _is_governing_party(secretary_party or party_name):
                return "여당 간사"
            return "야당 간사"

    return "위원"


def committee_view_rank(role, party_name):
    party_name = str(party_name or "").strip()

    if role == "위원장":
        return 1
    if role == "여당 간사":
        return 2
    if role == "야당 간사":
        return 3
    if _is_independent_or_other(party_name):
        return 6
    if _is_governing_party(party_name):
        return 4
    return 5


def role_rank(role):
    if role == "위원장":
        return 1
    if role == "간사":
        return 2
    return 3
