# 주도주 스크리너(screen_leaders.py) 신호를 2010~ 매일 재현해 이후 수익률을 잰다
#
# 왜 있나 (2026-12-19): 스크리너는 영상(이정윤, youtu.be/_cYtH3ERfwo)의 규칙을 옮긴 관찰
#   목록이고 검정된 적이 없다. 제1원칙대로 **비용 차감 후 벤치마크 대비 초과수익**만 본다.
#
# 신호 (screen_leaders.py 와 같은 정의 — --check 로 하루치를 대조한다)
#   rep    시총상위(코스피 200·코스닥 150, 전일 시총, 우선주 제외) 안 상승률 20위에 최근 5일 중 3일 이상
#   ex20   시총상위 안 지수대비 초과수익 상위 20
#   vnew   거래대금 30위 신규 진입(직전 20일 30위 밖), 상장 20일 넘은 종목
#   vipo   같은 조건, 상장 20일 이내 신규상장주
#   gain   상승률 상위 30(거래대금 10억 이상)
#   gain_nl  gain 중 상한가(근접) 제외 — 상한가는 종가에 살 물량이 없다
#
# 벤치마크 — 같은 날 같은 풀의 동일가중 평균(rep·ex20 은 시총상위 풀, 나머지는 거래대금 10억
#   이상 전 종목). 풀에서 같은 수를 무작위로 뽑았을 때의 기대값이 곧 이 평균이다(무작위 대조군).
# 진입 — L=0 은 신호일 종가(신호가 종가로 계산되므로 실제로는 못 산다 → 낙관적 상한),
#   L=1 은 다음 날 종가(실행 가능). 이 데이터엔 시가가 없어 "익일 시가" 진입은 못 잰다.
# 상장폐지 — 마지막 거래 종가에 청산한 것으로 본다(실제 정리매매가가 더 낮으면 낙관적).
# t 는 Newey-West(시차 = 보유기간+진입지연-1)로 겹치는 창을 보정한다.
#
# 사용법
#   python scripts/study_leaders.py --check 2026-12-18     # 스크리너와 신호 대조
#   python scripts/study_leaders.py                        # 전 기간 검정 + 자산곡선 PNG

import argparse, math, os, sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from backtest import round_trip_cost

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
SRC = os.path.join(ROOT, 'data', 'krx_openapi_marketdata.csv')
# 2020-01 ~ 2026-08-17 일별분. 기존 파일들은 이 구간이 금요일(주간)뿐이라 따로 받았다(krx_backfill --out).
EXTRA = os.path.join(ROOT, 'data', 'krx_daily_2020_2026.csv')
GAP_DAYS = 12     # 달력일 간격이 이보다 크면 데이터 구멍(2017 추석 연휴가 11일) — 구간을 끊어 따로 계산한다
COST = round_trip_cost() / 100          # 왕복 비용(소수)
HS, LAGS = (1, 5, 20), (0, 1)
PERIODS = [('2010-2016', '2010', '2016-12-31'), ('2017-2021', '2017', '2021-12-31'),
           ('2022-2026', '2022', '2026-12-31')]


def load():
    cols = ['date', 'code', 'mkt', 'close', 'value', 'shares', 'mktcap']
    df = pd.concat([pd.read_csv(f, usecols=cols, dtype={'code': str}) for f in (SRC, EXTRA)
                    if os.path.exists(f)]).drop_duplicates(['date', 'code'])
    df = df[df['close'] > 0]
    return df


def wide(df):
    W = {k: df.pivot(index='date', columns='code', values=k).astype(float)
         for k in ('close', 'value', 'shares', 'mktcap')}
    W['kospi'] = df.assign(k=(df['mkt'] == 'KOSPI').astype(float)).pivot(index='date', columns='code', values='k')
    return W


def segments(df):
    """거래일을 달력 간격 GAP_DAYS 초과 지점에서 끊는다. 구멍을 넘는 등락은 하루 등락이 아니다."""
    d = sorted(df['date'].unique())
    gaps = pd.Series(pd.to_datetime(d)).diff().dt.days.fillna(0).values
    out, cur = [], []
    for x, g in zip(d, gaps):
        if g > GAP_DAYS and cur:
            out.append(cur)
            cur = []
        cur.append(x)
    out.append(cur)
    return out


def rank_desc(x):
    return x.rank(axis=1, ascending=False, method='first')


def signals(W):
    C, V, S, M, K = W['close'], W['value'], W['shares'], W['mktcap'], W['kospi']
    ret = C / C.shift() - 1
    ret[(S / S.shift() - 1).abs() > 0.20] = np.nan
    prevM = M.shift()
    common = pd.Series(C.columns.str[-1] == '0', index=C.columns)
    base = prevM.loc[:, common]                    # 우선주(코드 끝자리 != '0') 제외
    kp = base.where(K.loc[:, common] == 1)
    kq = base.where(K.loc[:, common] == 0)
    lc = ((rank_desc(kp) <= 200) | (rank_desc(kq) <= 150)).reindex(columns=C.columns, fill_value=False)

    ok = ret.notna() & prevM.notna()
    wr = (ret * prevM).where(ok)
    pm = prevM.where(ok)
    bk = (wr.where(K == 1).sum(1) / pm.where(K == 1).sum(1))
    bq = (wr.where(K == 0).sum(1) / pm.where(K == 0).sum(1))
    bench = pd.DataFrame(np.where(K == 1, bk.values[:, None], bq.values[:, None]),
                         index=C.index, columns=C.columns)
    excess = ret - bench

    r_lc = ret.where(lc)
    top = (rank_desc(r_lc.where(K == 1)) <= 20) | (rank_desc(r_lc.where(K == 0)) <= 20)
    hits = top.astype(float).rolling(5, min_periods=1).sum()
    sig = {}
    sig['rep'] = (hits >= 3) & lc & ret.notna()
    sig['ex20'] = rank_desc(excess.where(lc)) <= 20

    vtop = (rank_desc(V.where(V > 0)) <= 30)
    past = vtop.astype(float).shift().rolling(20, min_periods=1).max().fillna(0) > 0
    age = C.notna().cumsum()                       # 데이터상 거래일 수(1 = 첫날)
    newv = vtop & ~past
    sig['vnew'] = newv & (age > 20)
    sig['vipo'] = newv & (age <= 20)
    sig['gain'] = rank_desc(ret.where(V >= 1e9)) <= 30
    # 상한가 종목은 종가에 매도 물량이 없어 L=0 진입이 사실상 안 된다. 2015-06-15 에 15%→30%.
    lim = pd.Series(np.where(C.index >= '2015-06-15', 0.30, 0.15), index=C.index)
    sig['gain_nl'] = sig['gain'] & ret.lt(lim - 0.005, axis=0)

    pools = {'rep': lc & ret.notna(), 'ex20': lc & ret.notna()}
    liq = (V >= 1e9) & C.notna()
    for k in ('vnew', 'vipo', 'gain', 'gain_nl'):
        pools[k] = liq
    return sig, pools, ret, excess, hits, bench


def forward(ret, L, h):
    """t 에 신호 → t+L 종가 진입 → h 거래일 보유. 폐지 후는 0 수익(마지막 종가 청산)."""
    lr = np.log1p(ret).fillna(0.0)
    cum = lr.cumsum()
    f = cum.shift(-(L + h)) - cum.shift(-L)
    return np.expm1(f)


def nw_t(x, lag):
    x = np.asarray(x, float)
    n = len(x)
    if n < 30:
        return float('nan')
    e = x - x.mean()
    v = (e @ e) / n
    for k in range(1, lag + 1):
        v += 2 * (1 - k / (lag + 1)) * (e[k:] @ e[:-k]) / n
    return x.mean() / math.sqrt(v / n)


def daily_excess(sig, pool, fwd):
    """날짜별 (신호 종목 평균 - 풀 평균), 신호 종목 로그 평균 - 풀 로그 평균, 종목 수."""
    valid = fwd.notna()
    s, p = sig & valid, pool & valid
    ms = fwd.where(s).mean(1)
    mp = fwd.where(p).mean(1)
    ls = np.log1p(fwd.where(s)).mean(1)
    lp = np.log1p(fwd.where(p)).mean(1)
    n = s.sum(1)
    d = pd.DataFrame({'ex': ms - mp, 'lex': ls - lp, 'n': n}).dropna()
    return d[d['n'] > 0]


def check(W, day):
    """스크리너가 그날 찍는 목록과 여기서 만든 신호가 같은지 본다."""
    import subprocess
    sig, *_ = signals(W)
    out = subprocess.run([sys.executable, os.path.join(ROOT, 'scripts', 'screen_leaders.py'), '--date', day],
                         capture_output=True, text=True, encoding='utf-8').stdout
    sec = {'ex20': '## 1.', 'rep': '### 반복', 'vnew_vipo': '## 2.', 'gain': '## 3.'}
    parts, cur = {}, None
    for line in out.splitlines():
        for k, h in sec.items():
            if line.startswith(h):
                cur = k
        if cur and line.startswith('| ') and not line.startswith('| 종목') and not line.startswith('| 순위'):
            cells = [c.strip() for c in line.strip('|').split('|')]
            code = cells[2] if cur == 'vnew_vipo' else cells[1]
            parts.setdefault(cur, set()).add(code)
    mine = {k: set(sig[k].columns[sig[k].loc[day].fillna(False).values.astype(bool)]) for k in sig}
    mine['vnew_vipo'] = mine.pop('vnew') | mine.pop('vipo')
    allok = True
    for k in sec:
        a, b = parts.get(k, set()), mine.get(k, set())
        ok = a == b
        allok &= ok
        print('%-10s 스크리너 %2d · 검정 %2d · %s%s' % (k, len(a), len(b), '일치' if ok else '불일치',
              '' if ok else '  스크리너만 %s / 검정만 %s' % (sorted(a - b), sorted(b - a))))
    return 0 if allok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', metavar='DATE')
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding='utf-8')
    df = load()
    if a.check:
        seg = [s for s in segments(df) if s[0] <= a.check <= s[-1]][0]
        return check(wide(df[df['date'].isin(seg)]), a.check)

    segs = segments(df)
    runs = []                                       # 구간별 (sig, pools, ret, 시작일)
    for seg in segs:
        if len(seg) < 60:
            continue
        sig, pools, ret, *_ = signals(wide(df[df['date'].isin(seg)]))
        runs.append((sig, pools, ret, seg[25]))     # 20일 신규진입 창이 찰 때부터
    ndays = sum(len(r[2]) - 25 for r in runs)
    print('주도주 신호 검정 — 구간 %s · %d거래일 · %d종목(폐지 포함) · 왕복비용 %.2f%%'
          % (', '.join('%s~%s' % (r[3], r[2].index[-1]) for r in runs), ndays,
             df['code'].nunique(), COST * 100))
    print('초과 = 신호 종목 평균 - 같은 풀 동일가중 평균 (무작위 추출의 기대값). 순초과 = 초과 - 왕복비용.\n')
    hdr = '%-5s %2s %3s %7s %8s %6s %8s %7s %6s  %s' % (
        '신호', 'L', 'h', '일평균수', '초과%', 't', '순초과%', '로그초과%', '승률', '국면별 순초과% (' + ' / '.join(p[0] for p in PERIODS) + ')')
    print(hdr)
    curves = {}
    for L in LAGS:
        for h in HS:
            fwds = []
            for sig, pools, ret, start in runs:
                fwd = forward(ret, L, h)
                fwd.iloc[-(L + h):] = np.nan        # 구간 끝(구멍·최신일)을 넘는 창
                fwds.append((sig, pools, fwd, start))
            for k in runs[0][0]:
                d = pd.concat([daily_excess(s[k], p[k], f).loc[st:] for s, p, f, st in fwds])
                net = d['ex'] - COST
                regs = []
                for _, p0, p1 in PERIODS:
                    x = net[(net.index >= p0) & (net.index <= p1)]
                    regs.append('%+.2f' % (x.mean() * 100) if len(x) else '-')
                print('%-5s %2d %3d %7.1f %+8.3f %6.2f %+8.3f %+7.3f %5.1f%%  %s' % (
                    k, L, h, d['n'].mean(), d['ex'].mean() * 100, nw_t(d['ex'], h + L - 1),
                    net.mean() * 100, d['lex'].mean() * 100, (net > 0).mean() * 100, ' / '.join(regs)))
                if L == 1 and h == 5:
                    curves[k] = net.iloc[::5]       # 겹치지 않는 주간 표본
        print()

    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    plt.rcParams['font.family'] = 'Malgun Gothic'
    plt.rcParams['axes.unicode_minus'] = False
    from matplotlib.ticker import FuncFormatter
    fig, axes = plt.subplots(1, 2, figsize=(14, 5), sharey=False)
    for ax, (ttl, add) in zip(axes, (('비용 전 (초과만)', COST), ('비용 차감 후 (왕복 %.2f%%/주)' % (COST * 100), 0.0))):
        for k, x in curves.items():
            eq = np.exp(np.log1p((x + add).clip(lower=-0.99)).cumsum())
            ax.plot(pd.to_datetime(eq.index), eq.values, label='%s (최종 %.3g배)' % (k, eq.iloc[-1]))
        ax.axhline(1, color='gray', lw=0.8)
        ax.set_yscale('log')
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: '%g' % v))
        ax.set_title(ttl)
        ax.legend(fontsize=8)
    fig.suptitle('주도주 신호 — 같은 풀 평균 대비 초과 누적 (다음날 종가 진입, 5일 보유, 주간 비중첩)')
    png = os.path.join(ROOT, 'data', 'study_leaders_equity.png')
    fig.tight_layout()
    fig.savefig(png, dpi=110)
    print('자산곡선:', png)
    return 0


if __name__ == '__main__':
    sys.exit(main())
