"""
============================================
AI SMART MONEY SCANNER v13
============================================
v12 → v13 핵심 변경:
직설적 매매 지시 시스템으로 전면 개편

[변경 내용]
1. 5단계 → 3단계 액션으로 단순화
   BUY NOW / WAIT / PASS

2. 종합 추천 출력 → 즉시 실행 가능한 매매 지시서로 변환
   - 지금 사세요 / 기다리세요 / 지금은 보지 마세요

3. 포트폴리오 진단 → 지금 팔아야 하나? 그대로 들고 있나? 직접 지시

4. 애널리스트 가이드 → 오늘 뭘 사고 뭘 팔지 한 줄 지시로 변환

5. 신뢰도 기반 확신도 표시 (★★★ / ★★☆ / ★☆☆)
============================================
"""

import requests
import pandas as pd
import feedparser
import logging
import yfinance as yf
from datetime import datetime, timezone, timedelta
from pykrx import stock as pykrx_stock
import warnings
warnings.filterwarnings("ignore", category=FutureWarning)

import google.generativeai as genai
import json
import re
from bs4 import BeautifulSoup
from email.utils import parsedate_to_datetime

# ─────────────────────────────────────────
# API KEY 설정
# ─────────────────────────────────────────
GEMINI_API_KEY = "AIzaSyDC2Ow6QnvEiZl56WTvDjSfnzKaHuKBjJ8"
DART_API_KEY   = "bef1a803dd7cf97da25a4010e0b2624d49f9fe40"

genai.configure(api_key=GEMINI_API_KEY)

# ─────────────────────────────────────────
# 보유 종목
# ─────────────────────────────────────────
MY_PORTFOLIO = [
  "두산에너빌리티",
  "한화오션",
  "포스코퓨처엠"
]

# ─────────────────────────────────────────
# 보조 안전망 MAP
# ─────────────────────────────────────────
FALLBACK_SECTOR_MAP = {
  "방산":    ["한화에어로스페이스", "LIG넥스원", "현대로템", "한화오션", "빅텍"],
  "원전":    ["두산에너빌리티", "한전기술", "보성파워텍"],
  "조선":    ["HD현대중공업", "삼성중공업", "한화오션"],
  "2차전지": ["LG에너지솔루션", "삼성SDI", "포스코퓨처엠"],
  "반도체":  ["삼성전자", "SK하이닉스", "한미반도체"],
  "바이오":  ["삼성바이오로직스", "셀트리온", "유한양행"],
  "재건축":  ["대우건설", "GS건설", "현대건설", "DL이앤씨"],
  "드론":    ["한화시스템", "LIG넥스원", "휴니드", "오르비텍"],
  "수소":    ["효성첨단소재", "일진하이솔루스", "코오롱인더"],
  "K뷰티":   ["아모레퍼시픽", "LG생활건강", "코스맥스", "한국콜마"],
}

logging.basicConfig(level=logging.ERROR, format="%(asctime)s [%(levelname)s] %(message)s")

def print_progress(current, total, prefix="진행"):
  filled = int(30 * current / total)
  bar    = "█" * filled + "░" * (30 - filled)
  print(f"\r{prefix}: [{bar}] {int(current/total*100)}%", end="", flush=True)

def get_exchange_rate():
  try:
    soup = BeautifulSoup(
      requests.get("https://finance.naver.com/marketindex/", timeout=3).text,
      'html.parser'
    )
    return soup.select_one("#exchangeList .value").text
  except:
    return "1,450.00"

def load_krx_stock_map():
  try:
    import FinanceDataReader as fdr
    df = fdr.StockListing('KRX')
    return dict(zip(df['Name'], df['Code']))
  except:
    return {
      "삼성전자": "005930", "SK하이닉스": "000660",
      "LG에너지솔루션": "373220", "현대차": "005380",
      "POSCO홀딩스": "005490", "네이버": "035420",
      "삼성바이오로직스": "207940", "셀트리온": "068270",
      "두산에너빌리티": "034020", "한화오션": "042660",
      "한화에어로스페이스": "012450", "LIG넥스원": "079550",
      "현대로템": "064350", "포스코퓨처엠": "003670",
      "DN오토모티브": "007340", "대우건설": "047040",
      "HD현대중공업": "329180", "삼성중공업": "010140",
      "HMM": "011200", "한미반도체": "042700",
      "아모레퍼시픽": "090430", "LG생활건강": "051900",
      "현대건설": "000720", "GS건설": "006360",
      "휴니드": "005870", "코오롱인더": "120110",
      "한화시스템": "272210", "오르비텍": "046120",
      "유한양행": "000100", "한미약품": "128940",
      "효성첨단소재": "298050", "코스맥스": "192820",
      "삼성전기": "009150", "에스티팜": "237690",
      "에이디테크놀로지": "200710", "위닉스": "044340",
      "경동나비엔": "009450", "DL이앤씨": "375500",
      "HD현대에너지솔루션": "322000", "레인보우로보틱스": "277810",
      "두산로보틱스": "454910", "NAVER": "035420",
      "카카오": "035720", "한국전력": "015760",
      "S-Oil": "010950", "대한항공": "003490",
      "흥아해운": "003280", "팬오션": "028670",
      "SK이노베이션": "096770", "에코프로비엠": "247540",
      "보성파워텍": "006910",
    }

TICKER_MAP = load_krx_stock_map()

# 캐시
_cache_stock_data = {}
_cache_tech       = {}
_cache_supply     = {}


# ═══════════════════════════════════════════════════
# ① 뉴스 수집
# ═══════════════════════════════════════════════════
def collect_news():
  rss_urls = [
    "https://news.google.com/rss/search?q=주식+급등+OR+상장+OR+실적+when:3h&hl=ko&gl=KR&ceid=KR:ko",
    "https://news.google.com/rss/search?q=수주+OR+독점+OR+흑자전환+when:3h&hl=ko&gl=KR&ceid=KR:ko",
    "https://news.google.com/rss/search?q=공시+OR+IR+OR+기업설명회+when:3h&hl=ko&gl=KR&ceid=KR:ko",
    "https://news.google.com/rss/search?q=국무회의+OR+예산+OR+정부지원+when:6h&hl=ko&gl=KR&ceid=KR:ko",
    "https://news.google.com/rss/search?q=금리+OR+환율+OR+수출+when:6h&hl=ko&gl=KR&ceid=KR:ko",
    "https://news.google.com/rss/search?q=전쟁+OR+방산+OR+이란+OR+중동+when:6h&hl=ko&gl=KR&ceid=KR:ko",
    "https://news.google.com/rss/search?q=홍수+OR+태풍+OR+가뭄+OR+폭염+when:6h&hl=ko&gl=KR&ceid=KR:ko",
    "https://news.google.com/rss/search?q=반도체+OR+AI+OR+HBM+when:12h&hl=ko&gl=KR&ceid=KR:ko",
    "https://news.google.com/rss/search?q=2차전지+OR+전기차+OR+배터리+when:12h&hl=ko&gl=KR&ceid=KR:ko",
    "https://news.google.com/rss/search?q=조선+OR+해운+OR+LNG+when:12h&hl=ko&gl=KR&ceid=KR:ko",
  ]
  news, collected = [], 0
  total = len(rss_urls) * 10
  print("\n📡 뉴스 수집 중")
  for url in rss_urls:
    for entry in feedparser.parse(url).entries[:10]:
      pub = getattr(entry, 'published', '') or getattr(entry, 'pubDate', '')
      date_str = ""
      if pub:
        try:
          date_str = parsedate_to_datetime(pub).astimezone(
            timezone(timedelta(hours=9))).strftime("%m.%d %H:%M")
        except:
          pass
      news.append({"title": entry.title, "link": entry.link, "date": date_str})
      collected += 1
      print_progress(collected, total, "📡 뉴스 수집")
  print(" ✓ 완료!\n")
  return news


# ═══════════════════════════════════════════════════
# ② DART 공시
# ═══════════════════════════════════════════════════
def collect_dart_disclosures():
  if not DART_API_KEY or "입력" in DART_API_KEY:
    return []
  today = datetime.now().strftime("%Y%m%d")
  KEYWORDS = [
    "수주", "계약", "자사주", "유상증자", "합병", "인수",
    "흑자", "영업이익", "배당", "상장", "특허", "위탁생산",
  ]
  try:
    data = requests.get(
      "https://opendart.fss.or.kr/api/list.json",
      params={
        "crtfc_key": DART_API_KEY, "bgn_de": today, "end_de": today,
        "sort": "date", "sort_mth": "desc", "page_no": 1, "page_count": 100,
      },
      timeout=5,
    ).json()
    result = [
      {
        "title": f"[공시] {i['corp_name']}: {i['report_nm']}",
        "link":  f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={i.get('rcept_no','')}",
        "date":  i.get("rcept_dt", ""),
        "corp":  i["corp_name"],
      }
      for i in data.get("list", [])
      if any(k in i.get("report_nm", "") for k in KEYWORDS)
    ]
    print(f"📋 DART 공시 {len(result)}건 수집")
    return result
  except Exception as e:
    logging.error(f"DART 실패: {e}")
    return []


# ═══════════════════════════════════════════════════
# ③ API 키명 자동 탐지
# ═══════════════════════════════════════════════════
_detected_keys = {}

def detect_api_keys(code="005930"):
  global _detected_keys
  if _detected_keys:
    return
  headers = {
    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_3 like Mac OS X)",
    "Referer":    f"https://m.stock.naver.com/domestic/stock/{code}/total",
  }
  try:
    res   = requests.get(
      f"https://m.stock.naver.com/api/stock/{code}/integration",
      headers=headers, timeout=5,
    ).json()
    items = {item['key']: item['value'] for item in res.get('totalInfos', [])}
    for c in ["거래대금", "거래대금(억)", "대금", "거래대금(만원)"]:
      if c in items:
        _detected_keys["trading_value_key"] = c
        break
    for k in ["PER", "추정PER", "P/E"]:
      if k in items:
        _detected_keys["per_key"] = k
        break
    for k in ["외인소진율", "외국인소진율", "외국인보유율"]:
      if k in items:
        _detected_keys["foreigner_key"] = k
        break
    for k in ["시총", "시가총액", "MarketCap"]:
      if k in items:
        _detected_keys["market_cap_key"] = k
        break
    print(f"\n🔧 API 키 자동 탐지 완료:")
    for k, v in _detected_keys.items():
      print(f"   {k}: '{v}' (예: {items.get(v,'')})")
    if "trading_value_key" not in _detected_keys:
      print("\n⚠️  거래대금 키 미탐지. 실제 키 전체:")
      for k, v in items.items():
        print(f"   '{k}': '{v}'")
  except Exception as e:
    logging.error(f"API 키 탐지 실패: {e}")


# ═══════════════════════════════════════════════════
# ④ 거래대금 파싱
# ═══════════════════════════════════════════════════
def parse_trading_value(tv_str):
  if not tv_str or tv_str == "N/A":
    return "N/A", 0
  digits = int(''.join(filter(str.isdigit, tv_str)) or 0)
  if digits == 0:
    return "N/A", 0
  if "백만" in tv_str:
    eok = digits // 100
  elif "억" in tv_str:
    eok = digits
  elif "만" in tv_str:
    eok = digits // 10000
  elif digits > 100_000_000:
    eok = digits // 100_000_000
  elif digits > 100_000:
    eok = digits // 100
  else:
    eok = digits
  return f"{eok:,}억", eok


# ═══════════════════════════════════════════════════
# ⑤ 주식 기본 데이터 (캐시)
# ═══════════════════════════════════════════════════
def get_stock_data(code):
  if code in _cache_stock_data:
    return _cache_stock_data[code]
  data = {
    "price": None, "per": "N/A", "foreigner_rate": "N/A",
    "market_cap": "N/A", "trading_value": "N/A", "trading_value_raw": 0,
  }
  headers = {
    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_3 like Mac OS X)",
    "Referer":    f"https://m.stock.naver.com/domestic/stock/{code}/total",
  }
  try:
    basic = requests.get(
      f"https://m.stock.naver.com/api/stock/{code}/basic",
      headers=headers, timeout=5,
    ).json()
    ps = basic.get('closePrice', '0') or '0'
    data["price"] = int(ps.replace(",", "")) if ps not in ('0', '') else None
    integ = requests.get(
      f"https://m.stock.naver.com/api/stock/{code}/integration",
      headers=headers, timeout=5,
    ).json()
    info = {item['key']: item['value'] for item in integ.get('totalInfos', [])}
    per_key        = _detected_keys.get("per_key",        "PER")
    foreigner_key  = _detected_keys.get("foreigner_key",  "외인소진율")
    market_cap_key = _detected_keys.get("market_cap_key", "시총")
    tv_key         = _detected_keys.get("trading_value_key", "")
    data["per"]           = info.get(per_key, info.get("추정PER", "N/A"))
    data["foreigner_rate"] = info.get(foreigner_key, "N/A")
    data["market_cap"]    = info.get(market_cap_key, "N/A")
    tv_str = ""
    if tv_key:
      tv_str = info.get(tv_key, "")
    if not tv_str:
      for c in ["거래대금", "거래대금(억)", "대금", "거래대금(만원)"]:
        tv_str = info.get(c, "")
        if tv_str:
          break
    display, raw = parse_trading_value(tv_str)
    data["trading_value"]     = display
    data["trading_value_raw"] = raw
  except Exception as e:
    logging.error(f"주식 데이터 실패 {code}: {e}")
    try:
      hist = yf.Ticker(code + ".KS").history(period="1d")
      if not hist.empty:
        data["price"] = int(hist["Close"].iloc[-1])
    except:
      pass
  _cache_stock_data[code] = data
  return data


# ═══════════════════════════════════════════════════
# ⑥ 수급 데이터 (캐시 / pykrx 전일 기준)
# ═══════════════════════════════════════════════════
def get_supply_demand(code):
  if code in _cache_supply:
    return _cache_supply[code]
  result = {
    "foreigner_net": 0, "institution_net": 0, "individual_net": 0,
    "smart_money": False, "foreigner_days": 0,
    "short_ratio": "N/A", "score": 0, "signals": [],
  }
  try:
    yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y%m%d")
    from_date = (datetime.now() - timedelta(days=20)).strftime("%Y%m%d")
    df = pykrx_stock.get_market_trading_value_by_date(from_date, yesterday, code)
    if df is not None and not df.empty:
      latest = df.iloc[-1]
      result["foreigner_net"]   = int(latest.get("외국인",   0))
      result["institution_net"] = int(latest.get("기관합계", 0))
      result["individual_net"]  = int(latest.get("개인",     0))
      fn, iin = result["foreigner_net"], result["institution_net"]
      if fn > 0 and iin > 0:
        result["smart_money"] = True
        result["signals"].append("💎 기관+외인 동시 순매수")
        result["score"] += 40
      elif iin > 0:
        result["signals"].append("🏦 기관 단독 순매수")
        result["score"] += 15
      elif fn > 0:
        result["signals"].append("🔵 외인 단독 순매수")
        result["score"] += 10
      cnt = 0
      for i in range(len(df) - 1, -1, -1):
        if df.iloc[i].get("외국인", 0) > 0:
          cnt += 1
        else:
          break
      result["foreigner_days"] = cnt
      if cnt >= 3:
        result["signals"].append(f"🔵 외인 {cnt}일 연속")
        result["score"] += min(cnt * 5, 25)
  except Exception as e:
    logging.error(f"pykrx 수급 실패 {code}: {e}")
  try:
    yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y%m%d")
    from_date = (datetime.now() - timedelta(days=10)).strftime("%Y%m%d")
    sdf = pykrx_stock.get_shorting_balance_by_date(from_date, yesterday, code)
    if sdf is not None and not sdf.empty:
      sr = sdf["공매도비율"].iloc[-1]
      result["short_ratio"] = f"{sr:.1f}%"
      if sr > 5:
        result["signals"].append(f"⚠️ 공매도 {sr:.1f}%")
        result["score"] -= 10
  except:
    pass
  _cache_supply[code] = result
  return result


# ═══════════════════════════════════════════════════
# ⑦ ATR
# ═══════════════════════════════════════════════════
def calculate_atr(data, period=14):
  try:
    if len(data) < period:
      return None
    tr = pd.concat([
      data['High'] - data['Low'],
      abs(data['High'] - data['Close'].shift()),
      abs(data['Low']  - data['Close'].shift()),
      ], axis=1).max(axis=1)
    return tr.ewm(span=period, adjust=False).mean().iloc[-1]
  except:
    return None


# ═══════════════════════════════════════════════════
# ⑧ 기술적 분석 (캐시)
# ═══════════════════════════════════════════════════
def technical_analysis(code):
  if code in _cache_tech:
    return _cache_tech[code]
  try:
    data = yf.Ticker(code + ".KS").history(period="90d")
    if data.empty or len(data) < 26:
      result = {"score": 0, "signals": [], "atr": None}
      _cache_tech[code] = result
      return result
    signals, score = [], 0
    cur = data["Close"].iloc[-1]
    avg30 = data["Volume"][-30:].mean()
    rv    = data["Volume"].iloc[-1]
    if   rv > avg30 * 2.0: signals.append(f"거래량 폭증 ({rv/avg30:.1f}배)"); score += 35
    elif rv > avg30 * 1.5: signals.append(f"거래량 급증 ({rv/avg30:.1f}배)"); score += 25
    elif rv > avg30:        signals.append("거래량 증가");                      score += 10
    ma5, ma20, ma60 = (
      data["Close"][-5:].mean(),
      data["Close"][-20:].mean(),
      data["Close"][-60:].mean(),
    )
    if   ma5 > ma20 > ma60 and cur > ma5: signals.append("3선 정배열 (5>20>60)"); score += 30
    elif ma5 > ma20 and cur > ma5:         signals.append("골든크로스 (5>20)");   score += 20
    elif cur > ma5:                        signals.append("5일선 위");            score += 8
    d   = data["Close"].diff()
    ag  = d.where(d > 0, 0).ewm(alpha=1/14, adjust=False).mean()
    al  = (-d.where(d < 0, 0)).ewm(alpha=1/14, adjust=False).mean()
    rsi = (100 - 100 / (1 + ag / al)).iloc[-1]
    if   rsi < 30:       signals.append(f"RSI 과매도 ({rsi:.1f})");      score += 20
    elif 40 < rsi < 60:  signals.append(f"RSI 중립 ({rsi:.1f})");        score += 15
    elif 60 <= rsi < 70: signals.append(f"RSI 강세 ({rsi:.1f})");        score += 10
    elif rsi >= 70:      signals.append(f"RSI 과매수 ({rsi:.1f}) 주의"); score -= 5
    macd = (data["Close"].ewm(span=12, adjust=False).mean()
            - data["Close"].ewm(span=26, adjust=False).mean())
    sig  = macd.ewm(span=9, adjust=False).mean()
    hist = macd - sig
    if   hist.iloc[-1] > 0 and hist.iloc[-2] <= 0:
      signals.append("MACD 골든크로스"); score += 25
    elif macd.iloc[-1] > sig.iloc[-1] and hist.iloc[-1] > 0:
      signals.append("MACD 강세");       score += 20
    elif hist.iloc[-1] > hist.iloc[-2] and hist.iloc[-1] < 0:
      signals.append("MACD 수렴");       score += 10
    bm, bs = data["Close"][-20:].mean(), data["Close"][-20:].std()
    bu, bl = bm + 2*bs, bm - 2*bs
    bw     = (bu - bl) / bm
    if   cur > bu:  signals.append("볼밴 상단 돌파"); score += 20
    elif cur < bl:  signals.append("볼밴 하단 (반등)"); score += 15
    elif cur > bm:  signals.append("볼밴 중단 위");  score += 8
    if bw < 0.05:   signals.append("볼밴 수축 (대변동 임박)"); score += 10
    direction = data["Close"].diff().apply(
      lambda x: 1 if x > 0 else (-1 if x < 0 else 0)
    )
    obv = (data["Volume"] * direction).cumsum()
    if   obv.iloc[-5:].mean() > obv.iloc[-20:-5].mean() * 1.05:
      signals.append("OBV 상승 (매집)"); score += 25
    elif obv.iloc[-5:].mean() < obv.iloc[-20:-5].mean() * 0.95:
      signals.append("OBV 하락 (분산)"); score -= 10
    chg = (cur - data["Close"].iloc[-5]) / data["Close"].iloc[-5] * 100
    if   chg > 10: signals.append(f"5일 급등 {chg:.1f}%"); score += 15
    elif chg > 5:  signals.append(f"5일 상승 {chg:.1f}%"); score += 8
    result = {"score": score, "signals": signals, "atr": calculate_atr(data)}
    _cache_tech[code] = result
    return result
  except Exception as e:
    logging.error(f"기술적 분석 실패 {code}: {e}")
    result = {"score": 0, "signals": [], "atr": None}
    _cache_tech[code] = result
    return result


# ═══════════════════════════════════════════════════
# ⑨ ATR 목표가/손절가
# ═══════════════════════════════════════════════════
def calc_target_stop(price, atr):
  if atr and atr > 0:
    tgt   = price + atr * 3.0
    stp   = price - atr * 2.0
    t_pct = (tgt - price) / price * 100
    s_pct = (stp - price) / price * 100
    return int(tgt), int(stp), t_pct, s_pct, int(atr)
  else:
    return int(price * 1.20), int(price * 0.90), 20.0, -10.0, 0


# ═══════════════════════════════════════════════════
# ⑩ 확신도 → 별점 변환
# ═══════════════════════════════════════════════════
def score_to_stars(score):
  if score >= 160:  return "★★★ (강력 추천)"
  elif score >= 120: return "★★☆ (추천)"
  else:              return "★☆☆ (참고)"

def score_to_action(score):
  """종합점수 → 직설적 매매 지시"""
  if score >= 160:  return "🟢 지금 사세요"
  elif score >= 120: return "🟡 눌림목 기다리세요"
  else:              return "⚪ 지금은 보지 마세요"


# ═══════════════════════════════════════════════════
# ⑪ 뉴스 언급 종목 선처리
# ═══════════════════════════════════════════════════
def extract_mentioned_stocks(news):
  all_text = " ".join(n["title"] for n in news)
  mentioned = []
  for name in TICKER_MAP.keys():
    if re.search(re.escape(name), all_text):
      mentioned.append(name)
  for stocks in FALLBACK_SECTOR_MAP.values():
    for s in stocks:
      if s not in mentioned and s in TICKER_MAP:
        mentioned.append(s)
  return list(dict.fromkeys(mentioned))


# ═══════════════════════════════════════════════════
# ⑫ AI 통합 1-pass 분석
# ═══════════════════════════════════════════════════
def ai_integrated_analysis(news, mentioned_stocks):
  print("🤖 AI 통합 분석 중 (테마추출+종목발굴+추천 1-pass)")
  print_progress(10, 100, "🤖 AI 분석")
  news_text = "".join(
    f"{i}. {('['+n['date']+'] ') if n.get('date') else ''}{n['title']}\n"
    for i, n in enumerate(news[:80], 1)
  )
  stock_pool = ", ".join(mentioned_stocks)
  print_progress(30, 100, "🤖 AI 분석")
  prompt = f"""
[Persona] 대한민국 최고 기관 트레이딩 데스크 수석 애널리스트.
[환율] {get_exchange_rate()}원

[임무] 아래 뉴스를 분석하여 3가지를 동시에 수행하라.

=== TASK 1: 오늘의 핵심 테마 추출 ===
뉴스에서 주식시장에 영향을 줄 테마/이슈를 자유롭게 추출하라.
사전에 정해진 카테고리 없이 뉴스 맥락을 보고 직접 판단하라.
한글/영문/약어 모두 맥락으로 이해하라.

=== TASK 2: 테마별 수혜 종목 동적 발굴 ===
아래 종목 풀에서 각 테마의 수혜종목을 선택하라.
풀에 없어도 뉴스에서 명확히 언급된 상장 종목은 자유롭게 추가하라.
[종목 풀]
{stock_pool}

=== TASK 3: 최종 종목 추천 ===
테마 수혜종목 + 뉴스 직접 언급 종목을 종합하여 매수 추천 리스트 작성.
신뢰도(confidence)는 뉴스 근거 강도로 판단. 중소형주도 적극 발굴하라.

[뉴스]
{news_text}

반드시 아래 JSON만 반환 (다른 텍스트 절대 금지):
{{
  "themes": [
    {{
      "theme_name": "테마명 (구체적으로)",
      "description": "왜 이 테마가 오늘 중요한지 한 줄 설명",
      "beneficiary_stocks": ["종목명1", "종목명2", "종목명3"]
    }}
  ],
  "recommendations": [
    {{
      "stock": "종목명",
      "theme": "해당 테마명",
      "reason": "추천 근거 (뉴스 기반 구체적으로)",
      "easy_explanation": "초보자용 비유 설명 2-3문장",
      "confidence": 80
    }}
  ]
}}
"""
  print_progress(60, 100, "🤖 AI 분석")
  try:
    response = genai.GenerativeModel("gemini-2.0-flash").generate_content(prompt)
    text = response.text.strip()
    for tag in ["```json", "```"]:
      if tag in text:
        text = text.split(tag)[1].split("```")[0]
    result = json.loads(text)
    print_progress(100, 100, "🤖 AI 분석")
    print(" ✓ 완료!\n")
    return result
  except Exception as e:
    logging.error(f"AI 통합 분석 실패: {e}")
    print_progress(100, 100, "🤖 AI 분석")
    print(" ✗ 실패\n")
    return {"themes": [], "recommendations": []}


# ═══════════════════════════════════════════════════
# ⑬ 보조 안전망
# ═══════════════════════════════════════════════════
def apply_fallback_map(news, ai_found_stocks):
  all_text = " ".join(n["title"] for n in news)
  fallback = {}
  for keyword, stocks in FALLBACK_SECTOR_MAP.items():
    if keyword in all_text:
      for s in stocks:
        if s in TICKER_MAP and s not in ai_found_stocks:
          fallback.setdefault(s, []).append(f"안전망[{keyword}]")
  if fallback:
    print(f"   🛡️  안전망 보완 종목 {len(fallback)}개 추가")
  return fallback


# ═══════════════════════════════════════════════════
# ⑭ AI 포트폴리오 진단 → 직설적 지시
# ═══════════════════════════════════════════════════
def ai_portfolio_analysis(portfolio, news):
  print("🤖 포트폴리오 진단 중...")
  news_text = "".join(
    f"{i}. {('['+n['date']+'] ') if n.get('date') else ''}{n['title']}\n"
    for i, n in enumerate(news[:30], 1)
  )
  prompt = f"""
[Persona] 대한민국 최고 기관 트레이딩 데스크 수석 애널리스트.
[환율] {get_exchange_rate()}원

[보유 포트폴리오]
{chr(10).join([f'- {n}' for n in portfolio])}

[최근 뉴스]
{news_text}

보유 종목별로 아래 중 하나로만 판단하라:
- STRONG BUY: 지금 당장 추가 매수
- BUY: 오늘 중으로 추가 매수
- HOLD: 그대로 보유, 아무것도 하지 말 것
- SELL: 오늘 중으로 일부 매도
- STRONG SELL: 즉시 전량 매도

JSON만 반환:
[{{"stock":"종목명","action":"HOLD","reason":"판단 근거 (구체적으로, 모호한 표현 금지)","target_pct":15,"stop_pct":-7}}]
"""
  try:
    text = genai.GenerativeModel("gemini-2.0-flash").generate_content(prompt).text.strip()
    for tag in ["```json", "```"]:
      if tag in text:
        text = text.split(tag)[1].split("```")[0]
    return json.loads(text)
  except:
    return []


# ═══════════════════════════════════════════════════
# ⑮ 포트폴리오 출력 (직설적 지시)
# ═══════════════════════════════════════════════════
def portfolio_check(portfolio, news):
  ai_result = ai_portfolio_analysis(portfolio, news)

  print("\n" + "━" * 60)
  print("📂 내 보유 종목 — 지금 뭘 해야 하나?")
  print("━" * 60)

  ACTION_LABEL = {
    "STRONG BUY":  "🔥 지금 당장 추가로 사세요",
    "BUY":         "📈 오늘 추가 매수하세요",
    "HOLD":        "📌 그대로 들고 계세요",
    "SELL":        "⚠️  오늘 일부 파세요",
    "STRONG SELL": "🚨 지금 즉시 전량 파세요",
  }

  portfolio_summary = []

  for a in ai_result:
    name   = a.get("stock", "")
    action = a.get("action", "HOLD")
    reason = a.get("reason", "")
    if name not in TICKER_MAP:
      continue
    code = TICKER_MAP[name]
    sd   = get_stock_data(code)
    if sd["price"] is None:
      continue
    p = sd["price"]

    label = ACTION_LABEL.get(action, "📌 그대로 들고 계세요")
    print(f"\n▶ {name} ({code})")
    print(f"   지시: {label}")
    print(f"   현재가: {p:,}원 | 거래대금: {sd['trading_value']} | 시총: {sd['market_cap']}")

    sup = get_supply_demand(code)
    tech = technical_analysis(code)
    tgt, stp, t_pct, s_pct, atr_int = calc_target_stop(p, tech.get("atr"))

    print(f"   목표가: {tgt:,}원 (+{t_pct:.1f}%) → 손절가: {stp:,}원 ({s_pct:.1f}%)")

    if sup["signals"]:
      print(f"   수급: {' | '.join(sup['signals'])}")
    if tech["signals"]:
      print(f"   기술: {' | '.join(tech['signals'][:3])}")

    print(f"   이유: {reason}")

    portfolio_summary.append({
      "name": name, "action": action, "label": label,
      "price": p, "target": tgt, "stop": stp,
      "t_pct": t_pct, "s_pct": s_pct, "reason": reason,
    })

  print()
  return portfolio_summary


# ═══════════════════════════════════════════════════
# ⑯ 종합 스코어링 → 직설적 매매 지시서
# ═══════════════════════════════════════════════════
def comprehensive_recommend(ai_result, fallback_stocks):
  print("📊 종합 분석 중")
  print_progress(10, 100, "📊 종합 분석")

  candidates = {}
  for rec in ai_result.get("recommendations", []):
    name = rec.get("stock", "")
    conf = rec.get("confidence", 50)
    if name in TICKER_MAP:
      candidates[name] = {
        "score":   conf * 0.7,
        "sources": [f"AI추천[{rec.get('theme','')}] 신뢰도{conf}%"],
      }
  for theme in ai_result.get("themes", []):
    tn = theme.get("theme_name", "")
    for name in theme.get("beneficiary_stocks", []):
      if name in TICKER_MAP:
        if name in candidates:
          candidates[name]["score"]  += 20
          candidates[name]["sources"].append(f"수혜[{tn}]")
        else:
          candidates[name] = {"score": 20, "sources": [f"수혜[{tn}]"]}
  for name, tags in fallback_stocks.items():
    if name in TICKER_MAP:
      if name in candidates:
        candidates[name]["score"]  += 15
        candidates[name]["sources"].extend(tags)
      else:
        candidates[name] = {"score": 15, "sources": tags}

  results, total, processed = [], len(candidates), 0

  for name, data in candidates.items():
    code = TICKER_MAP[name]
    sd   = get_stock_data(code)
    if sd["price"] is None:
      processed += 1
      continue
    if sd["trading_value_raw"] > 0 and sd["trading_value_raw"] < 500:
      processed += 1
      print_progress(10 + int((processed / max(total, 1)) * 90), 100, "📊 종합 분석")
      continue
    tech   = technical_analysis(code)
    supply = get_supply_demand(code)
    fs, fsg = 0, []
    try:
      pv = float(str(sd["per"]).replace("배", "").replace(",", ""))
      if   pv < 0:  fs -= 15; fsg.append(f"적자 ({pv:.1f}배)")
      elif pv < 10: fs += 20; fsg.append(f"저PER ({pv:.1f}배)")
      elif pv < 15: fs += 10; fsg.append(f"적정PER ({pv:.1f}배)")
      elif pv > 30: fs -=  5; fsg.append(f"고PER ({pv:.1f}배)")
    except:
      pass
    mc = sd["market_cap"]
    if mc != "N/A" and "조" in mc:
      try:
        cj = float(mc.replace("조", "").split()[0].replace(",", ""))
        if   cj >= 1:   fs += 15; fsg.append(f"대형주 ({mc})")
        elif cj >= 0.5: fs += 10; fsg.append(f"중형주 ({mc})")
      except:
        pass
    fr = sd["foreigner_rate"]
    if fr != "N/A":
      try:
        fp = float(fr.replace("%", "").replace(",", ""))
        if   fp >= 30: fs += 15; fsg.append(f"외인 고보유 ({fp:.1f}%)")
        elif fp >= 20: fs += 10
        elif fp >= 10: fs +=  5
      except:
        pass
    total_score = data["score"] + tech["score"] + fs + supply["score"]
    results.append({
      "name": name, "code": code,
      "price": sd["price"], "per": sd["per"],
      "foreigner_rate": sd["foreigner_rate"],
      "market_cap": sd["market_cap"],
      "trading_value": sd["trading_value"],
      "score": total_score,
      "sources": data["sources"],
      "signals": tech["signals"],
      "fundamental_signals": fsg,
      "supply_signals": supply["signals"],
      "smart_money": supply["smart_money"],
      "foreigner_net": supply["foreigner_net"],
      "institution_net": supply["institution_net"],
      "short_ratio": supply["short_ratio"],
      "atr": tech.get("atr"),
    })
    processed += 1
    print_progress(10 + int((processed / max(total, 1)) * 90), 100, "📊 종합 분석")

  print_progress(100, 100, "📊 종합 분석")
  print(" ✓ 완료!\n")
  results.sort(key=lambda x: x["score"], reverse=True)

  # ── 직설적 매매 지시서 출력 ──
  print("\n" + "═" * 60)
  print("🎯 오늘의 매매 지시서")
  print("═" * 60)

  buy_now   = [r for r in results if r["score"] >= 160]
  wait      = [r for r in results if 120 <= r["score"] < 160]
  pass_list = [r for r in results if r["score"] < 120]

  # ── 지금 사세요 ──
  print(f"\n🟢 지금 사세요 ({len(buy_now[:5])}종목)")
  print("─" * 50)
  for i, r in enumerate(buy_now[:5], 1):
    tgt, stp, t_pct, s_pct, atr_int = calc_target_stop(r["price"], r.get("atr"))
    smart = " 💎스마트머니" if r.get("smart_money") else ""
    stars = score_to_stars(r["score"])
    print(f"\n  {i}. {r['name']} ({r['code']}){smart}  {stars}")
    print(f"     현재가  : {int(r['price']):,}원")
    print(f"     목표가  : {tgt:,}원 (+{t_pct:.1f}%)")
    print(f"     손절가  : {stp:,}원 ({s_pct:.1f}%) ← 이 가격 깨지면 즉시 매도")
    print(f"     거래대금: {r['trading_value']}")
    if r.get("supply_signals"):
      print(f"     수급    : {' | '.join(r['supply_signals'])}")
    top_signals = r["signals"][:3]
    if top_signals:
      print(f"     기술    : {' | '.join(top_signals)}")
    print(f"     이유    : {', '.join(r['sources'][:2])}")

  # ── 기다리세요 ──
  print(f"\n\n🟡 눌림목 기다리세요 ({len(wait[:5])}종목)")
  print("─" * 50)
  print("  아직 진입 타이밍 아님. 조정 후 재확인 필요.")
  for i, r in enumerate(wait[:5], 1):
    tgt, stp, t_pct, s_pct, atr_int = calc_target_stop(r["price"], r.get("atr"))
    print(f"\n  {i}. {r['name']} ({r['code']})")
    print(f"     현재가 {int(r['price']):,}원 | 목표가 {tgt:,}원 (+{t_pct:.1f}%) | 손절가 {stp:,}원")
    print(f"     이유: {', '.join(r['sources'][:1])}")

  # ── 지금은 보지 마세요 ──
  if pass_list:
    names = ", ".join([r["name"] for r in pass_list[:8]])
    print(f"\n\n⚪ 지금은 보지 마세요")
    print("─" * 50)
    print(f"  {names}")
    print("  (근거 부족 또는 기술적 신호 미약)")

  print()
  return results


# ═══════════════════════════════════════════════════
# ⑰ 애널리스트 최종 지시 (완전 직설적)
# ═══════════════════════════════════════════════════
def analyst_final_directive(results, ai_result, portfolio_summary, news):
  print("\n" + "═" * 60)
  print("📢 오늘 최종 매매 지시 (AI 애널리스트)")
  print("═" * 60 + "\n")

  top5 = [
    {
      "name":        r["name"],
      "price":       r["price"],
      "score":       r["score"],
      "action":      score_to_action(r["score"]),
      "smart_money": r.get("smart_money", False),
      "target":      calc_target_stop(r["price"], r.get("atr"))[0],
      "stop":        calc_target_stop(r["price"], r.get("atr"))[1],
      "t_pct":       calc_target_stop(r["price"], r.get("atr"))[2],
      "s_pct":       calc_target_stop(r["price"], r.get("atr"))[3],
      "reason":      ", ".join(r["sources"][:2]),
    }
    for r in results[:5]
  ]

  themes_summary = "\n".join(
    f"- {t['theme_name']}: {t['description']}"
    for t in ai_result.get("themes", [])[:5]
  )

  portfolio_detail = "\n".join([
    f"- {p['name']}: {p['label']} | 현재가 {p['price']:,}원 → 목표 {p['target']:,}원 (+{p['t_pct']:.1f}%) / 손절 {p['stop']:,}원 ({p['s_pct']:.1f}%) | {p['reason']}"
    for p in portfolio_summary
  ]) if portfolio_summary else "없음"

  news_summary = "".join(
    f"{i}. {('['+n['date']+'] ') if n.get('date') else ''}{n['title']}\n"
    for i, n in enumerate(news[:15], 1)
  )

  prompt = f"""
[Persona] 대한민국 최고 기관 트레이딩 데스크 수석 애널리스트.

[절대 규칙]
1. "~할 수 있습니다", "~가능성이 있습니다", "~주시하세요" 같은 모호한 표현 절대 금지.
2. 모든 문장은 "사세요", "파세요", "들고 계세요", "하지 마세요" 처럼 직접 지시로 끝낼 것.
3. 제공된 현재가·목표가·손절가 숫자 그대로 인용할 것. 다른 숫자 절대 사용 금지.
4. 불필요한 수식어, 인사, 감탄사 금지. 바로 본론부터 시작.

[환율] {get_exchange_rate()}원

[오늘의 테마]
{themes_summary}

[매수 추천 TOP 5]
{chr(10).join([
    f"{i+1}. {s['name']} | 현재가: {s['price']:,}원 | 목표가: {s['target']:,}원 (+{s['t_pct']:.1f}%) | 손절가: {s['stop']:,}원 ({s['s_pct']:.1f}%) | {'💎스마트머니' if s['smart_money'] else ''}"
    for i, s in enumerate(top5)
  ])}

[보유 종목 진단]
{portfolio_detail}

[최근 뉴스]
{news_summary}

아래 구조로 직접 지시만 출력하라:

■ 오늘 시장 한 줄 요약
(한 문장으로)

■ 지금 당장 사야 할 종목
→ [종목명] [현재가]원에 사세요. 목표가 [목표가]원, 손절가 [손절가]원입니다. (이유 한 줄)
(TOP3만, 없으면 "오늘 신규 매수 없습니다" 출력)

■ 내 보유 종목 지시
→ [종목명]: [지금 사세요/들고 계세요/오늘 파세요] — 이유 한 줄
(모든 보유 종목 포함)

■ 오늘 절대 하지 말 것
→ (1~2가지 구체적 행동 금지 사항)

■ 내일 아침 체크할 것
→ (2~3가지 구체적 확인 포인트)
"""

  print("🤖 최종 지시 생성 중...", end="", flush=True)
  try:
    resp = genai.GenerativeModel("gemini-2.0-flash").generate_content(prompt)
    print(" ✓\n")
    print(resp.text)
  except Exception as e:
    print(f" ✗ 실패: {e}")
  print("\n" + "═" * 60)


# ═══════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════
if __name__ == "__main__":
  print("""
============================================
AI SMART MONEY SCANNER v13
============================================
""")
  # 0. API 키 탐지
  print("🔧 API 구조 자동 탐지 중...")
  detect_api_keys()

  # 1. 뉴스 수집
  news = collect_news()
  print(f"📰 뉴스 {len(news)}개 수집 완료\n")
  for i, n in enumerate(news[:5], 1):
    ds = f"[{n['date']}] " if n.get('date') else ""
    print(f"{i}. {ds}{n['title'][:70]}...")

  # 2. DART 공시
  print("\n📋 DART 공시 수집 중...")
  dart = collect_dart_disclosures()
  if dart:
    news = dart + news
    print(f"   → 공시 {len(dart)}건 추가됨\n")
  else:
    print("   → DART API 키 없음 (건너뜀)\n")

  # 3. 뉴스 언급 종목 선처리
  print("🔍 뉴스 언급 종목 선처리 중...")
  mentioned_stocks = extract_mentioned_stocks(news)
  print(f"   → {len(mentioned_stocks)}개 종목 추출\n")

  # 4. AI 통합 분석
  ai_result = ai_integrated_analysis(news, mentioned_stocks)

  ai_found = set()
  for rec in ai_result.get("recommendations", []):
    ai_found.add(rec.get("stock", ""))
  for theme in ai_result.get("themes", []):
    for s in theme.get("beneficiary_stocks", []):
      ai_found.add(s)

  print(f"✅ AI 테마 {len(ai_result.get('themes',[]))}개, 종목 {len(ai_found)}개 발굴\n")

  # 5. 안전망
  print("🛡️  안전망 보완 중...")
  fallback = apply_fallback_map(news, ai_found)

  # 6. 포트폴리오 진단 (직설적)
  portfolio_summary = portfolio_check(MY_PORTFOLIO, news)

  # 7. 종합 추천 → 매매 지시서
  results = comprehensive_recommend(ai_result, fallback)

  # 8. 최종 지시
  analyst_final_directive(results, ai_result, portfolio_summary, news)

  print("\n⚠️  이 지시는 참고용이며 투자 손익의 책임은 본인에게 있습니다.")