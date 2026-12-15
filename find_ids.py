"""처음 한 번만 실행: config.json에 넣을 값 찾기.
- R-ONE: 주간 아파트 매매·전세 가격지수 통계표 ID 후보 출력
- ECOS: 100대 지표 이름 전체 출력(ecos_pick 매칭 확인용)"""
import os, json, urllib.request, urllib.parse


def get_json(url, params=None):
    if params: url += "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=40) as r:
        return json.loads(r.read().decode("utf-8"))


print("=== R-ONE 주간 아파트 통계표 후보 ===")
try:
    j = get_json("https://www.reb.or.kr/r-one/openapi/SttsApiTbl.do",
                 {"KEY": os.environ["RONE_KEY"], "Type": "json", "pIndex": 1, "pSize": 1000})
    rows = j["SttsApiTbl"][1]["row"]
    for r in rows:
        n = r.get("STATBL_NM", "")
        if "주" in n and "아파트" in n and ("매매" in n or "전세" in n):
            print(r.get("STATBL_ID"), n)
except Exception as e:
    print("자동 조회 실패:", e)
    print("→ R-ONE 사이트에서 '주간 아파트 매매가격지수' 통계표를 열면 주소창/통계표 정보에 STATBL_ID(예: A_2024_00xxx)가 보입니다.")

print("\n=== ECOS 100대 지표 이름 ===")
try:
    j = get_json(f"https://ecos.bok.or.kr/api/KeyStatisticList/{os.environ['ECOS_KEY']}/json/kr/1/200")
    for r in j["KeyStatisticList"]["row"]:
        print(f"[{r.get('CLASS_NAME')}] {r.get('KEYSTAT_NAME')} = {r.get('DATA_VALUE')} {r.get('UNIT_NAME')}")
except Exception as e:
    print("ECOS 조회 실패:", e)
