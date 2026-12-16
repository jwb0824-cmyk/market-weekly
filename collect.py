"""주간 시장 흐름 수집기 — AI 호출 없음(토큰 0).
매주 금요일 GitHub Actions에서 돌아 숫자를 모으고
data/latest.md(텔레그램용), data/for_claude.md(해석용 압축본), data/history.jsonl(누적)을 갱신한다."""
import json, os, datetime as dt, urllib.request, urllib.parse
from pathlib import Path

KST = dt.timezone(dt.timedelta(hours=9))
TODAY = dt.datetime.now(KST).date()
ROOT = Path(__file__).parent
DATA = ROOT / "data"; DATA.mkdir(exist_ok=True)
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
NOTES = []  # 수집 실패 기록 — 메시지에 그대로 노출해 빈칸이 조용히 넘어가지 않게


def get_json(url, params=None, timeout=60, tries=3):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    import time
    for i in range(tries):  # 서버가 연결을 끊는 경우가 있어 재시도
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception:
            if i == tries - 1: raise
            time.sleep(3 * (i + 1))


# ---------- 한국은행 ECOS: 100대 지표(최신값) ----------
def ecos():
    key = os.environ.get("ECOS_KEY")
    if not key:
        NOTES.append("ECOS 키 없음"); return {}, {}
    try:
        j = get_json(f"https://ecos.bok.or.kr/api/KeyStatisticList/{key}/json/kr/1/200")
        if "KeyStatisticList" not in j:
            raise RuntimeError(j.get("RESULT", {}).get("MESSAGE", str(j)[:150]))
        rows = j["KeyStatisticList"]["row"]
    except Exception as e:
        NOTES.append(f"ECOS 실패: {e}"); return {}, {}
    allv = {r["KEYSTAT_NAME"].strip(): {"v": r.get("DATA_VALUE"), "unit": r.get("UNIT_NAME"),
                                        "cycle": r.get("CYCLE")} for r in rows}
    picks = {}
    for label, toks in CFG["ecos_pick"].items():
        hit = next((n for n in allv if all(t in n for t in toks)), None)
        if hit: picks[label] = {**allv[hit], "name": hit}
        else: NOTES.append(f"ECOS '{label}' 이름 매칭 실패 → config 수정 필요")
    return allv, picks


# ---------- 한국부동산원 R-ONE: 주간 아파트 지수 ----------
def rone_series(statbl_id):
    key = os.environ.get("RONE_KEY")
    rows, page = [], 1
    while True:
        j = get_json("https://www.reb.or.kr/r-one/openapi/SttsApiTblData.do",
                     {"KEY": key, "Type": "json", "STATBL_ID": statbl_id, "DTACYCLE_CD": "WK",
                      "START_WRTTIME": f"{TODAY.year - 1}01", "pIndex": page, "pSize": 300}, timeout=20, tries=1)
        if "RESULT" in j:
            raise RuntimeError(j["RESULT"].get("MESSAGE"))
        body = j["SttsApiTblData"]
        total = body[0]["head"][0]["list_total_count"]
        rows += body[1]["row"]
        if len(rows) >= total: break
        page += 1
    reg, kw = CFG["rone"]["region"], CFG["rone"]["item_keyword"]
    sel = [r for r in rows if (r.get("CLS_NM") or "").strip() == reg and kw in (r.get("ITM_NM") or kw)]
    if not sel:
        regs = sorted({(r.get("CLS_NM") or r.get("CLS_FULLNM") or "?") for r in rows})[:15]
        NOTES.append(f"R-ONE '{reg}' 행 없음 — 행 {len(rows)}개, 지역 예시 {regs}, 필드 {json.dumps(rows[0], ensure_ascii=False)[:250] if rows else '없음'}")
    sel.sort(key=lambda r: str(r.get("WRTTIME_IDTFR_ID")))
    return [(str(r.get("WRTTIME_IDTFR_ID")), float(r["DTA_VAL"])) for r in sel if r.get("DTA_VAL") not in (None, "")]


def weekly_stats(series):
    """지수 시계열 → 최신 주간 변동률, 직전 주, n주 연속, 몇 주 만에 최대폭"""
    ch = [(series[i][0], (series[i][1] / series[i - 1][1] - 1) * 100) for i in range(1, len(series))]
    if len(ch) < 2: return None
    last, prev = ch[-1][1], ch[-2][1]
    sign = (last > 0) - (last < 0)
    streak = 0
    for _, c in reversed(ch):
        if ((c > 0) - (c < 0)) == sign: streak += 1
        else: break
    gap = None  # 최근 값보다 같은 방향으로 더 컸던 주가 몇 주 전인지
    for k, (_, c) in enumerate(reversed(ch[:-1]), 1):
        if sign != 0 and c * sign >= abs(last):
            gap = k; break
    return {"week": ch[-1][0], "chg": round(last, 2), "prev": round(prev, 2),
            "streak": streak, "dir": {1: "상승", -1: "하락", 0: "보합"}[sign],
            "max_in_weeks": gap, "recent8": [round(c, 2) for _, c in ch[-8:]]}


def rone():
    if not os.environ.get("RONE_KEY"):
        NOTES.append("R-ONE 키 없음"); return {}
    out = {}
    for label, k in (("매매", "sale_statbl_id"), ("전세", "jeonse_statbl_id")):
        sid = CFG["rone"].get(k)
        if not sid:
            NOTES.append(f"R-ONE {label} 통계표ID 미설정"); continue
        try:
            st = weekly_stats(rone_series(sid))
            if st: out[label] = st
            else: NOTES.append(f"R-ONE {label} 데이터 부족")
        except Exception as e:
            NOTES.append(f"R-ONE {label} 실패: {e}")
    return out


# ---------- 금융투자협회(공공데이터포털): 예탁금·신용융자 ----------
def to_jo(v):
    v = float(v)
    if v >= 1e12: return v / 1e12        # 원 단위
    if v >= 1e7: return v / 1e6          # 백만원 단위
    return v / 1e4                       # 억원 단위


def kofia_one(op, field):
    key = os.environ.get("DATAGO_KEY")
    j = get_json(f"https://apis.data.go.kr/1160100/service/GetKofiaStatisticsInfoService/{op}",
                 {"serviceKey": key, "resultType": "json", "numOfRows": 40, "pageNo": 1,
                  "beginBasDt": (TODAY - dt.timedelta(days=35)).strftime("%Y%m%d")})
    items = j["response"]["body"]["items"]["item"]
    items = items if isinstance(items, list) else [items]
    items.sort(key=lambda x: x["basDt"])
    if field not in items[-1]:
        raise KeyError(f"필드 '{field}' 없음. 실제 필드: {list(items[-1].keys())}")
    last = items[-1]
    wk = next((x for x in reversed(items) if
               dt.datetime.strptime(x["basDt"], "%Y%m%d").date() <= dt.datetime.strptime(last["basDt"], "%Y%m%d").date() - dt.timedelta(days=7)), items[0])
    m4 = items[0]
    return {"date": last["basDt"], "jo": round(to_jo(last[field]), 2),
            "wk_chg_jo": round(to_jo(last[field]) - to_jo(wk[field]), 2),
            "m1_chg_jo": round(to_jo(last[field]) - to_jo(m4[field]), 2)}


def kofia():
    if not os.environ.get("DATAGO_KEY"):
        NOTES.append("공공데이터포털 키 없음"); return {}
    c, out = CFG["kofia"], {}
    for label, op, f in (("투자자예탁금", c["fund_trend_operation"], c["deposit_field"]),
                         ("신용융자", c["credit_operation"], c["credit_field"])):
        if not op:
            NOTES.append(f"{label} 오퍼레이션명 미설정"); continue
        try: out[label] = kofia_one(op, f)
        except Exception as e: NOTES.append(f"{label} 실패: {e}")
    return out


# ---------- 지난주 기록과 비교 ----------
def last_record():
    p = DATA / "history.jsonl"
    if not p.exists(): return None
    recs = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    recs = [r for r in recs if r.get("date") != str(TODAY)]  # 같은 날 재실행분은 비교 대상에서 제외
    return recs[-1] if recs else None


def fnum(x):
    try: return float(str(x).replace(",", ""))
    except: return None


def build():
    allv, picks = ecos()
    re_, kf = rone(), kofia()
    prev = last_record()
    lines = [f"[주간 흐름 {TODAY.month}/{TODAY.day}]", "■ 서울 아파트(부동산원 주간)"]
    for k, s in re_.items():
        extra = f", {s['max_in_weeks']}주 만에 최대폭" if s["max_in_weeks"] and s["max_in_weeks"] >= 4 else ""
        if s["max_in_weeks"] is None and s["dir"] != "보합": extra = ", 집계 기간 내 최대폭"
        lines.append(f"{k} {s['chg']:+.2f}% (전주 {s['prev']:+.2f}%, {s['streak']}주 연속 {s['dir']}{extra})")
    lines.append("■ 금리·환율·증시(한은 ECOS)")
    for k, p in picks.items():
        diff = ""
        if prev and k in prev.get("ecos_pick", {}):
            a, b = fnum(p["v"]), fnum(prev["ecos_pick"][k]["v"])
            if a is not None and b is not None and b:
                diff = f" (전주 대비 {a - b:+.2f})" if "금리" in k or "국고" in k or "회사채" in k else f" (전주 대비 {(a / b - 1) * 100:+.2f}%)"
        u = p.get('unit') or ''
        if '=' in u: u = ''  # '1980.01.04=100' 같은 기준시점 표기는 단위가 아니라서 생략
        lines.append(f"{k} {p['v']}{u}{diff}")
    lines.append("■ 돈의 흐름(금투협)")
    for k, v in kf.items():
        lines.append(f"{k} {v['jo']:.1f}조 (1주 {v['wk_chg_jo']:+.1f}조, 약 1달 {v['m1_chg_jo']:+.1f}조, {v['date']} 기준)")
    if NOTES: lines += ["■ 수집 메모", *[f"- {n}" for n in NOTES]]
    latest = "\n".join(lines)

    rec = {"date": str(TODAY), "ecos_pick": picks, "rone": re_, "kofia": kf, "notes": NOTES}
    hp = DATA / "history.jsonl"
    old = [l for l in hp.read_text(encoding="utf-8").splitlines() if l.strip()] if hp.exists() else []
    old = [l for l in old if json.loads(l).get("date") != str(TODAY)]  # 같은 날 기록은 덮어쓰기
    hp.write_text("\n".join(old + [json.dumps(rec, ensure_ascii=False)]) + "\n", encoding="utf-8")
    (DATA / "ecos_all_latest.json").write_text(json.dumps(allv, ensure_ascii=False, indent=1), encoding="utf-8")
    (DATA / "latest.md").write_text(latest, encoding="utf-8")

    # Claude 해석용 압축본: 이번 주 숫자 + 최근 8주 서울 변동률 + 직전 4주 기록 요약만
    hist = [json.loads(l) for l in (DATA / "history.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()][-5:-1]
    comp = [latest, "", "■ 서울 최근 8주 변동률(%)"]
    for k, s in re_.items(): comp.append(f"{k}: {s['recent8']}")
    comp.append("■ 직전 4주 기록")
    for h in hist:
        comp.append(f"{h['date']}: " + ", ".join(f"{k} {v['v']}" for k, v in h.get("ecos_pick", {}).items())
                    + " | " + ", ".join(f"{k} {v['jo']}조" for k, v in h.get("kofia", {}).items()))
    (DATA / "for_claude.md").write_text("\n".join(comp), encoding="utf-8")
    return latest


def telegram(text):
    tok, cid = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not (tok and cid): print("텔레그램 설정 없음 — 발송 생략"); return
    data = urllib.parse.urlencode({"chat_id": cid, "text": text}).encode()
    urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/sendMessage", data=data, timeout=30)


if __name__ == "__main__":
    msg = build()
    print(msg)
    telegram(msg)
