"""처음 한 번만 실행: config.json에 넣을 값 찾기.
- R-ONE: 주간 아파트 매매·전세 가격지수 통계표 ID 후보 출력(전 페이지)
- ECOS: 100대 지표 이름 전체 출력(ecos_pick 매칭 확인용)"""
import os, json, urllib.request, urllib.parse


def get_json(url, params=None):
    if params: url += "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=40) as r:
        raw = r.read().decode("utf-8")
    try:
        return json.loads(raw)
    except Exception:
        raise RuntimeError("JSON 아님: " + raw[:300])


print("=== R-ONE 주간 아파트 통계표 후보 ===")
try:
    rows, page = [], 1
    while page <= 20:
        j = get_json("https://www.reb.or.kr/r-one/openapi/SttsApiTbl.do",
                     {"KEY": os.environ["RONE_KEY"], "Type": "json", "pIndex": page, "pSize": 1000})
        if "SttsApiTbl" not in j:
            print("응답:", json.dumps(j, ensure_ascii=False)[:300]); break
        body = j["SttsApiTbl"]
        total = body[0]["head"][0]["list_total_count"]
        rows += body[1]["row"]
        if len(rows) >= total: break
        page += 1
    print(f"(전체 통계표 {len(rows)}개 조회)")
    from collections import Counter
    print("주기 코드 분포:", Counter(r.get("DTACYCLE_CD") for r in rows))
    print("필드 예시:", json.dumps(rows[0], ensure_ascii=False)[:400])
    for r in rows:
        n = r.get("STATBL_NM", "")
        if "(주)" in n or "주간" in n or r.get("DTACYCLE_CD") == "WK":
            print("주간?", r.get("STATBL_ID"), n, r.get("DTACYCLE_CD"))
    hits = [r for r in rows if "아파트" in r.get("STATBL_NM", "") and "가격" in r.get("STATBL_NM", "")
            and ("(주)" in r.get("STATBL_NM", "") or "주간" in r.get("STATBL_NM", "")
                 or "WK" in json.dumps(r, ensure_ascii=False))]
    if not hits:
        hits = [r for r in rows if "아파트" in r.get("STATBL_NM", "") and "가격지수" in r.get("STATBL_NM", "")]
        print("(주간 표시가 붙은 표가 없어 아파트 가격지수 표 전체를 출력)")
    for r in hits[:80]:
        print(r.get("STATBL_ID"), r.get("STATBL_NM"), r.get("DTACYCLE_CD", ""))
except Exception as e:
    print("자동 조회 실패:", e)

print("\n=== ECOS 100대 지표 이름 ===")
try:
    j = get_json(f"https://ecos.bok.or.kr/api/KeyStatisticList/{os.environ['ECOS_KEY']}/json/kr/1/200")
    if "KeyStatisticList" not in j:
        print("ECOS 응답:", json.dumps(j, ensure_ascii=False)[:300])
    else:
        for r in j["KeyStatisticList"]["row"]:
            print(f"[{r.get('CLASS_NAME')}] {r.get('KEYSTAT_NAME')} = {r.get('DATA_VALUE')} {r.get('UNIT_NAME')}")
except Exception as e:
    print("ECOS 조회 실패:", e)
