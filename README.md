# GR Radar

국회의원·보좌진 인사정보 기반 대관 네트워킹 프로토타입입니다.

## 실행 방법

```bash
streamlit run app.py
```

## 보좌진 인사동향 모니터링

`pages/02_보좌진_검색.py`는 보좌진 인사동향 중심 화면으로 동작합니다. 앱 실행 시 `data/staff_snapshots/`에 스냅샷이 없으면 현재 `data/staff_master.csv`를 기준으로 최초 스냅샷을 생성하고, 직전 스냅샷과 최신 스냅샷을 비교해 `data/staff_events.csv`를 생성 또는 갱신합니다.

비교 로직은 `staff_monitor.py`에 분리되어 있습니다. 신규, 퇴직/해고 추정, 의원실 이동 추정, 직급변경 및 승진 추정을 생성하며, 동명이인 가능성이 있는 이동은 `LOW/MEDIUM/HIGH` 신뢰도와 "동명이인 가능성 있음" 표시로 구분합니다. 모든 결과는 확정 인사가 아니라 스냅샷 비교 기반 추정값으로 표시됩니다.

## 파일 구조

```text
app.py
components/
  cards.py
  layout.py
pages/
  00_홈_대시보드.py
  01_의원_검색.py
  02_보좌진_검색.py
  03_부처_페이지.py
  04_일정_페이지.py
  05_법안_페이지.py
  06_알림센터.py
services/
  committee_service.py
  data_loader.py
data/
  committees_current.csv
  members_current.csv
  members_master.csv
  members_photo.csv
  schedule.csv
  staff_master.csv
```

부처, 법안, 알림센터는 아직 데이터 연동 없이 “향후 구현 예정” 화면만 표시합니다.

## 일정 데이터 갱신

일정 페이지는 `data/schedule.csv`를 읽습니다. Google Spreadsheet 또는 Apps Script에서 일정 데이터를 정리할 때 아래 컬럼 순서를 맞춘 뒤 CSV로 내려받아 교체하면 됩니다.

```text
date,time,title,category,location,host,committee,related_members,source,memo
```

`category`는 `본회의`, `상임위`, `의원실 세미나`, `기타 정치 일정` 값을 권장합니다. 파일이 없거나 비어 있어도 앱은 “등록된 일정이 없습니다” 상태로 표시됩니다.
