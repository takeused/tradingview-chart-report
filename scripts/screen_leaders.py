# 주도주·대장주 후보를 세 가지 목록(시총상위 강세·거래대금 신규진입·상승률 상위)으로 추리는 스크리너
#
# 왜 있나 (2026-12-19): 이정윤 「가장 쉽게 주도주, 대장주를 찾는 방법」(youtu.be/_cYtH3ERfwo)의
#   HTS 메뉴 세 개를 데이터로 재현한다. 영상의 판단 규칙은 이렇다.
#   (1) 시가총액 상위(코스피200·코스닥 시총상위) — **지수보다 강해야 주도주**다.
#       하루가 아니라 며칠 연속 상승률 상위에 걸리는 종목이 대장주 후보다
#       (영상 예: 하이닉스는 상승 초기에 "거의 일주일 연속" 상위). 상승 종목 수가 적은 날
#       (예: 200개 중 15개)은 주도 산업을 찾기 어렵다고 본다 → 폭(breadth)을 같이 찍는다.
#   (2) 거래대금 상위 — 늘 1·2위인 종목 말고 **평소 30위 밖이다가 처음 들어온 종목**.
#       거래량이 아니라 거래대금으로 본다(동전주 배제). 신규상장주가 자주 걸린다.
#   (3) 상승률 상위 — 시총·거래대금이 작은 테마주가 잡힌다.
#   업종·테마 묶기(공통점 찾기)는 영상에서도 사람이 눈으로 한다. 이 데이터엔 업종이 없어
#   하지 않는다. 이 스크리너는 **매수 신호가 아니라 관찰 목록**이다 — 2010~2026 검정(study_leaders.py,
#   2026-12-20)에서 다섯 신호 모두 비용 차감 후 같은 풀 평균보다 낮았다.
#
# 데이터 — data/krx_openapi_marketdata.csv (KRX Open API 무수정 원자료, ETF 없음, 2010~2019·2026-08-18~)
#   + data/krx_daily_2020_2026.csv (같은 출처, 2020-01~2026-08-17 일별 — 위 파일의 구멍을 메운다).
#   최신화: PYTHONIOENCODING=utf-8 python scripts/krx_backfill.py --from <다음날> --to <기준일>
#
# 근사 세 가지 (정확한 지수 편입 명단·지수값이 없어서다)
#   - 코스피200 ≈ 전일 시총 상위 200 (우선주 제외), 코스닥 시총상위 ≈ 상위 150.
#   - 지수 등락 ≈ 시장 전체 시총가중 수익률(전일 시총 가중). 코스피·코스닥은 시총가중 지수다.
#   - 종가가 무수정이라 액면분할·병합일은 가짜 등락이 생긴다. 상장주식수가 하루에 20% 넘게
#     바뀐 종목은 그날 등락을 비운다(순위에서 빠진다).
#
# 사용법
#   python scripts/screen_leaders.py                  # 파일의 마지막 거래일
#   python scripts/screen_leaders.py --date 2026-12-18

import argparse, os, sys

import pandas as pd

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
SRC = os.path.join(ROOT, 'data', 'krx_openapi_marketdata.csv')
EXTRA = os.path.join(ROOT, 'data', 'krx_daily_2020_2026.csv')

K200, KQ_TOP = 200, 150      # 시총상위 근사 범위
TOP_GAIN = 20                # "상승률 상위"로 치는 순위 (시총상위 목록 안)
STREAK_WIN = 5               # 연속 상위 출현을 세는 창(거래일) — 영상의 "일주일"
VAL_TOP = 30                 # 거래대금 상위 범위 — 영상의 "30위 안"
NEW_LOOKBACK = 20            # 이 기간 동안 거래대금 30위 안에 한 번도 없었으면 "신규 진입"
MIN_VALUE = 1e9              # 상승률 상위 목록의 최소 거래대금(10억) — 거래 없는 급등 배제
SPLIT_JUMP = 0.20            # 상장주식수 하루 변화가 이보다 크면 등락을 믿지 않는다


def load(asof, n_days):
    """기준일까지 마지막 n_days 거래일만 읽는다(파일이 420MB라 청크로 거른다)."""
    cols = ['date', 'code', 'name', 'mkt', 'close', 'value', 'shares', 'mktcap']
    parts = []
    for src in (SRC, EXTRA):
        if not os.path.exists(src):
            continue
        for ch in pd.read_csv(src, usecols=cols, dtype={'code': str}, chunksize=500_000):
            ch = ch[ch['date'] >= '2026-01-01'] if asof is None else ch[ch['date'] <= asof]
            if len(ch):
                parts.append(ch)
    df = pd.concat(parts).drop_duplicates(['date', 'code'])
    dates = sorted(df['date'].unique())[-n_days:]
    # 보조 파일이 없으면 2020-01~2026-08-17 이 빈다. 구멍을 넘으면 몇 년치가 "하루 등락"이 된다.
    gaps = pd.Series(pd.to_datetime(dates)).diff().dt.days
    if (gaps > 12).any():               # 2017 추석 연휴 11일보다 길면 구멍
        cut = int(gaps[gaps > 12].index[-1])
        print('주의: %s 와 %s 사이에 데이터 구멍 — 그 뒤 %d거래일만 쓴다(신규진입·5일 상위가 덜 정확함)\n'
              % (dates[cut - 1], dates[cut], len(dates) - cut))
        dates = dates[cut:]
    return df[df['date'].isin(dates)].copy(), dates


def add_returns(df):
    df = df.sort_values(['code', 'date'])
    g = df.groupby('code')
    df['prev_close'] = g['close'].shift()
    df['prev_shares'] = g['shares'].shift()
    df['prev_mktcap'] = g['mktcap'].shift()
    df['ret'] = df['close'] / df['prev_close'] - 1
    jump = (df['shares'] / df['prev_shares'] - 1).abs() > SPLIT_JUMP
    df.loc[jump, 'ret'] = float('nan')
    df['first_date'] = g['date'].transform('min')
    return df


def bench(day):
    """시장별 시총가중 수익률(전일 시총 가중) — 지수 등락의 근사."""
    ok = day.dropna(subset=['ret', 'prev_mktcap'])
    w = (ok['ret'] * ok['prev_mktcap']).groupby(ok['mkt']).sum()
    return w / ok.groupby('mkt')['prev_mktcap'].sum()


def large_caps(day):
    """전일 시총으로 고른 코스피 상위 200(우선주 제외)·코스닥 상위 150."""
    d = day.dropna(subset=['prev_mktcap'])
    d = d[d['code'].str[-1] == '0']                       # 우선주(끝자리 5·7·9·K 등) 제외
    kp = d[d['mkt'] == 'KOSPI'].nlargest(K200, 'prev_mktcap')
    kq = d[d['mkt'] == 'KOSDAQ'].nlargest(KQ_TOP, 'prev_mktcap')
    return pd.concat([kp, kq])


def eok(x):
    return '%s' % format(int(round(x / 1e8)), ',')


def pct(x):
    return '-' if pd.isna(x) else '%+.2f%%' % (x * 100)


def table(rows, headers):
    out = ['| ' + ' | '.join(headers) + ' |', '|' + '---|' * len(headers)]
    out += ['| ' + ' | '.join(str(c) for c in r) + ' |' for r in rows]
    return '\n'.join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--date', help='기준일 YYYY-MM-DD (기본: 파일의 마지막 거래일)')
    a = ap.parse_args()

    df, dates = load(a.date, NEW_LOOKBACK + STREAK_WIN + 2)
    df = add_returns(df)
    asof = dates[-1]
    if a.date and asof != a.date:
        print('주의: %s 는 거래일이 아니거나 데이터에 없다 → %s 기준' % (a.date, asof))
    by_day = {d: x for d, x in df.groupby('date')}
    today = by_day[asof]
    b = bench(today)

    # ── 1) 시총 상위: 지수 대비 강세 + 최근 5일 상위 출현 횟수 ─────────────────
    gain_hits = {}
    for d in dates[-STREAK_WIN:]:
        lc = large_caps(by_day[d]).dropna(subset=['ret'])
        for mkt, x in lc.groupby('mkt'):
            for code in x.nlargest(TOP_GAIN, 'ret')['code']:
                gain_hits[code] = gain_hits.get(code, 0) + 1
    lc = large_caps(today).copy()
    lc['excess'] = lc['ret'] - lc['mkt'].map(b)
    lc['hits'] = lc['code'].map(gain_hits).fillna(0).astype(int)

    print('# 주도주 스크린 — %s\n' % asof)
    print('시장 등락(시총가중 근사): 코스피 %s · 코스닥 %s\n' % (pct(b.get('KOSPI')), pct(b.get('KOSDAQ'))))
    for mkt, n in (('KOSPI', K200), ('KOSDAQ', KQ_TOP)):
        x = lc[lc['mkt'] == mkt].dropna(subset=['ret'])
        up = int((x['ret'] > 0).sum())
        note = ' — 오른 종목이 적어 주도 업종 판단이 어려운 날' if up < len(x) * 0.25 else ''
        print('- %s 시총상위 %d: 상승 %d · 지수보다 강한 종목 %d%s' % (
            mkt, n, up, int((x['excess'] > 0).sum()), note))

    print('\n## 1. 시총 상위 중 지수보다 강한 종목 (초과수익 상위 20)\n')
    print('「5일 상위」 = 최근 %d거래일 중 시총상위 목록 안 상승률 %d위 안에 든 날 수. 3 이상이면 반복 강세.\n'
          % (STREAK_WIN, TOP_GAIN))
    s = lc.dropna(subset=['excess']).nlargest(20, 'excess')
    print(table([[r.name_, r.code, r.mkt, pct(r.ret), pct(r.excess), r.hits, eok(r.mktcap), eok(r.value)]
                 for r in s.rename(columns={'name': 'name_'}).itertuples()],
                ['종목', '코드', '시장', '등락', '지수대비', '5일 상위', '시총(억)', '거래대금(억)']))

    rep = lc[lc['hits'] >= 3].sort_values(['hits', 'excess'], ascending=False)
    print('\n### 반복 강세 (5일 중 3일 이상 상위) — 대장주 후보\n')
    if len(rep):
        print(table([[r.name_, r.code, r.mkt, r.hits, pct(r.ret), pct(r.excess)]
                     for r in rep.rename(columns={'name': 'name_'}).itertuples()],
                    ['종목', '코드', '시장', '5일 상위', '오늘 등락', '지수대비']))
    else:
        print('없음')

    # ── 2) 거래대금 상위 30 신규 진입 ──────────────────────────────────────────
    past = set()
    for d in dates[-NEW_LOOKBACK - 1:-1]:
        past |= set(by_day[d].nlargest(VAL_TOP, 'value')['code'])
    vt = today.nlargest(VAL_TOP, 'value').reset_index(drop=True)
    vt['rank'] = vt.index + 1
    new = vt[~vt['code'].isin(past)]
    listed_in = set(dates[-NEW_LOOKBACK:])
    print('\n## 2. 거래대금 상위 %d 신규 진입 (직전 %d거래일 동안 %d위 밖)\n' % (VAL_TOP, NEW_LOOKBACK, VAL_TOP))
    if len(new):
        print(table([[r.rank, r.name_, r.code, r.mkt, pct(r.ret), eok(r.value), eok(r.mktcap),
                      '신규상장' if (r.first_date in listed_in and r.first_date != dates[0]) else '']
                     for r in new.rename(columns={'name': 'name_'}).itertuples()],
                    ['순위', '종목', '코드', '시장', '등락', '거래대금(억)', '시총(억)', '비고']))
    else:
        print('없음 — 오늘 거래대금 상위 %d은 모두 최근에도 상위였던 종목' % VAL_TOP)

    # ── 3) 상승률 상위 ─────────────────────────────────────────────────────────
    big = set(lc['code'])
    g = today[(today['value'] >= MIN_VALUE)].dropna(subset=['ret']).nlargest(30, 'ret')
    print('\n## 3. 상승률 상위 30 (거래대금 %d억 이상)\n' % (MIN_VALUE / 1e8))
    print(table([[r.name_, r.code, r.mkt, pct(r.ret), eok(r.value), eok(r.mktcap),
                  '시총상위' if r.code in big else '']
                 for r in g.rename(columns={'name': 'name_'}).itertuples()],
                ['종목', '코드', '시장', '등락', '거래대금(억)', '시총(억)', '비고']))
    print('\n업종·테마 묶기는 사람이 한다(영상도 눈으로 공통점을 찾는다). 이 목록은 관찰용이다 — 2010~2026 검정에서 다섯 신호 모두 비용 차감 후 무작위 선택보다 낮았다(study_leaders.py).')


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
