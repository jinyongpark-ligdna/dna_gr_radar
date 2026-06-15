import requests
import pandas as pd
from pathlib import Path

API_KEY = "643e98bafca440ae8eb80cfda95de0f5"
Path("data").mkdir(exist_ok=True)


def fetch_one_page(service_id, params):
    url = f"https://open.assembly.go.kr/portal/openapi/{service_id}"
    response = requests.get(url, params=params)
    response.raise_for_status()
    return response.json()


def fetch_api(service_id, params):
    data = fetch_one_page(service_id, params)

    if "RESULT" in data:
        raise Exception(data["RESULT"])

    rows = data[service_id][1]["row"]
    return pd.DataFrame(rows)


def fetch_allnamember_all_pages():
    all_rows = []
    page = 1
    page_size = 1000

    while True:
        params = {
            "KEY": API_KEY,
            "Type": "json",
            "pIndex": page,
            "pSize": page_size,
        }

        data = fetch_one_page("ALLNAMEMBER", params)

        if "RESULT" in data:
            code = data["RESULT"].get("CODE")
            if code == "INFO-200":
                break
            raise Exception(data["RESULT"])

        rows = data["ALLNAMEMBER"][1].get("row", [])
        if not rows:
            break

        all_rows.extend(rows)
        print(f"ALLNAMEMBER {page}페이지 수집: {len(rows)}명")

        if len(rows) < page_size:
            break

        page += 1

    return pd.DataFrame(all_rows)


# 1. 22대 현직 의원 기준 데이터
master = fetch_api(
    "nwvrqwxyaytdsfvhu",
    {
        "KEY": API_KEY,
        "Type": "json",
        "pIndex": 1,
        "pSize": 300,
        "AGE": 22,
    },
)

master.to_csv("data/members_master.csv", index=False, encoding="utf-8-sig")


# 2. 역대 의원 사진 데이터 전체 수집
photo = fetch_allnamember_all_pages()
photo.to_csv("data/members_photo.csv", index=False, encoding="utf-8-sig")


# 3. 의원 고유코드 기준 병합
merged = master.merge(
    photo[["NAAS_CD", "NAAS_PIC"]],
    left_on="MONA_CD",
    right_on="NAAS_CD",
    how="left",
)

merged.to_csv("data/members_current.csv", index=False, encoding="utf-8-sig")


# 4. 검증
print("22대 기준 의원 수:", len(master))
print("사진 데이터 수:", len(photo))
print("최종 병합 수:", len(merged))
print("사진 매칭 성공:", merged["NAAS_PIC"].notna().sum())
print("사진 매칭 실패:", merged["NAAS_PIC"].isna().sum())

if merged["NAAS_PIC"].isna().sum() > 0:
    print("\n사진 매칭 실패 의원:")
    print(merged.loc[merged["NAAS_PIC"].isna(), ["HG_NM", "MONA_CD"]].head(50))

# 5. 현재 위원회 정보 수집
committee = fetch_api(
    "nxrvzonlafugpqjuh",
    {
        "KEY": API_KEY,
        "Type": "json",
        "pIndex": 1,
        "pSize": 300,
    },
)

committee.to_csv("data/committees_current.csv", index=False, encoding="utf-8-sig")

print("위원회 정보 수:", len(committee))
print(committee[["CMT_DIV_NM", "COMMITTEE_NAME", "HG_NM", "HG_NM_LIST", "CURR_CNT"]].head())