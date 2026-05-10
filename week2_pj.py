import pyupbit
import pandas as pd
import sqlite3
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from datetime import datetime, timedelta
import time
import warnings
import requests

# 경고 메시지 숨기기
warnings.filterwarnings('ignore')

# 한글 폰트 설정
plt.rcParams['font.family'] = 'DejaVu Sans'
plt.rcParams['axes.unicode_minus'] = False


# ================================================================
# 데이터 수집
class UpbitDataCollector:
 
    def __init__(self, tickers, count=30):
        # count   = 가져올 일봉 개수 (기본값 30 → 최근 30일치)
        self.tickers = tickers
        self.count   = count
 
        self.urls = {
            "ohlcv":   "https://api.upbit.com/v1/candles/days",
            "current": "https://api.upbit.com/v1/ticker"
        }
 
        self.headers = {"accept": "application/json"}

    # ── 일봉 ─────────────────────────────────────────────────────
    def get_ohlcv_data(self, ticker):
 
        params = {
            "market": ticker,    # 어떤 코인인지
            "count":  self.count # 몇 개 가져올지
        }
 
        response = requests.get(
            self.urls["ohlcv"],   # 요청 보낼 주소
            headers=self.headers, # 공통 헤더
            params=params,        # 조건(파라미터)
            timeout=10            # 10초 안에 응답 없으면 포기
        )

        response.raise_for_status()

        raw = response.json()     # 서버 응답을 파이썬 리스트/딕셔너리로 변환

        df = pd.DataFrame(raw)    # 리스트를 표(DataFrame)로 변환

        df = df.rename(columns={
            "candle_date_time_kst":      "date",
            "opening_price":             "open",
            "high_price":                "high",
            "low_price":                 "low",
            "trade_price":               "close",
            "candle_acc_trade_volume":   "volume"
        })

        df = df[["date", "open", "high", "low", "close", "volume"]]

        df["date"] = pd.to_datetime(df["date"])

        df = df.sort_values("date").reset_index(drop=True)

        df["ticker"] = ticker

        return df
 
    # ── 현재가 ─────────────────────────────────────────────────────
    def get_current_prices(self):
 
        params = {
            "markets": ",".join(self.tickers)
        }
 
        try:
            response = requests.get(
                self.urls["current"],
                headers=self.headers,
                params=params,
                timeout=10
            )
            response.raise_for_status()
 
            raw = response.json()
 
            prices = {}
            for item in raw:
                prices[item["market"]] = item["trade_price"]  # 리스트 → 딕셔너리
            return prices
 
        except Exception as e:
            print(f"  현재가 조회 실패: {e}")
            return {}

    # ── 전체 데이터 ─────────────────────────────────────────────────────
    def collect_all(self):
 
        print("\n=== 데이터 수집 시작 ===")
 
        # 현재가 출력
        prices = self.get_current_prices()
        if prices:
            print("현재가:")
            for ticker, price in prices.items():
                print(f"  {ticker}: {price:,} KRW")
 
        # OHLCV 수집
        print("\nOHLCV 수집 중...")
        frames = []
 
        for ticker in self.tickers:
            print(f"  {ticker} ...")
            df = self.get_ohlcv_data(ticker)
            if df is not None:
                frames.append(df)
            time.sleep(0.2)
 
        combined = pd.concat(frames)
 
        combined.index.name = 'date'
        combined = combined.reset_index(drop=True)
 
        print(f"\n수집 완료: {len(combined)}개 행")
        return combined
 

# 조회할 코인 목록
TICKERS = ['KRW-BTC', 'KRW-ETH', 'KRW-XRP', 'KRW-ADA', 'KRW-DOGE']

# 수집 실행 및 df 저장
collector = UpbitDataCollector(TICKERS)
raw = collector.collect_all()                 
 
 
# ================================================================
# 계산(종가-시가 GAP, 5일 이동평균선&결측치 처리)
 
def add_indicators(df):
  
    df = df.copy()
 
    # 종가 - 시가 ─────────────────────────────────────────────────
    df['price_change'] = df['close'] - df['open']
    df['price_change_pct'] = (df['price_change'] / df['open'] * 100).round(2) # .round(2) = 소수점 둘째 자리 반올림
    df['high_low_gap'] = df['high'] - df['low']
 
    # 5일 이동평균선 ───────────────────────────────────────────────
    df['ma5'] = (
        df.groupby('ticker')['close'] 
          .transform(lambda x: x.rolling(5, min_periods=1).mean())
    )
 
    # 결측치 처리 ──────────────────────────────────────────────────
    null_count = df['ma5'].isnull().sum()
    if null_count > 0:
        print(f"  결측치 {null_count}개 발견 → ffill 처리")
        df['ma5'] = df['ma5'].fillna(method='ffill')
        # ffill = 바로 앞 행의 값으로 채우기 (forward fill)
    else:
        pass
    return df
 
data = add_indicators(raw)
print(data[['date', 'ticker', 'open', 'close', 'price_change', 'price_change_pct', 'ma5', 'high_low_gap']].head(10))
 
 
# ================================================================
# DB 저장 & 불러오기

DB_PATH   = 'crypto_data.db'
SAVE_COLS = ['date', 'ticker', 'open', 'high', 'low', 'close',
             'volume', 'price_change', 'price_change_pct', 'high_low_gap', 'ma5']
 
# ── save ─────────────────────────────────────────────────────
def save_to_db(df):
 
    with sqlite3.connect(DB_PATH) as conn:
 
        df[SAVE_COLS].to_sql(
            'crypto_ohlcv',
            conn,
            if_exists='replace', 
            index=False
        )
 
    print(f"{len(df)}개 행 → {DB_PATH} SAVED")

# ── load ─────────────────────────────────────────────────────
def load_from_db():
 
    with sqlite3.connect(DB_PATH) as conn:
        return pd.read_sql(
            "SELECT * FROM crypto_ohlcv ORDER BY date, ticker",
            conn
        )
 
 
save_to_db(data)
 
db_data = load_from_db()
print(f"\n{len(db_data)}개 행 불러옴")
print(db_data.head())