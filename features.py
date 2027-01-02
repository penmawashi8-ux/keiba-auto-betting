"""全馬データ(horses_<年>.csv.gz)から、各レースの発走前にわかる特徴量を作る。

成績の集計はすべて「そのレースの開催日より前」の結果だけを使う。
同じ日の他レースの結果も使わない。馬体重・馬場状態・枠は当日の発走前に公表される値。
"""
import glob
from collections import defaultdict, deque

import numpy as np
import pandas as pd

CLASS_LEVEL = {'新馬': 0, '未勝利': 1, '1勝': 2, '2勝': 3, '3勝': 4,
               'オープン': 5, 'OP': 5, 'L': 5, 'G3': 6, 'G2': 7, 'G1': 8}
GOING = {'良': 0, '稍': 1, '重': 2, '不': 3}
PAST = 5
HISTORY = ['rest', 'dlv', 'ddist', 'dcar', 'same_jockey', 'same_surf', 'spd_avg', 'fin_avg', 'mkt_avg',
           'l3_avg', 'pos_avg', 'spd_max', 'spd_fit']
NOT_FEATURES = {'race_id', 'date', 'num', 'horse_id', 'odds', 'win', 'place', 'place_pay', 'year', 'market'}


def seconds(t):
    try:
        m, s = t.split(':') if ':' in t else ('0', t)
        return int(m) * 60 + float(s)
    except (ValueError, AttributeError):
        return np.nan


def load(max_year=None, extra=(), before=None):
    """extra=追加で読むCSV、before=この開催日より前だけを使う（YYYYMMDD）"""
    files = [f for f in sorted(glob.glob('horses_*.csv.gz'))
             if max_year is None or int(f[7:11]) <= max_year]
    d = pd.concat([pd.read_csv(f, dtype=str, keep_default_na=False) for f in [*files, *extra]], ignore_index=True)
    return prepare(d if before is None else d[d['date'] < before])


def prepare(d):
    """CSVの文字列を数値に直し、レース内の値を足す。"""
    d = d.copy()
    for c in ('distance', 'waku', 'num', 'carried', 'popular', 'odds', 'last3f',
              'weight', 'weight_diff', 'place_pay'):
        d[c] = pd.to_numeric(d[c], errors='coerce')
    d['rank_n'] = pd.to_numeric(d['rank'], errors='coerce')
    d = d[~d['rank'].isin(['取消', '除外'])].copy()      # 中止は出走扱い（馬券は外れ）
    d['sec'] = d['time'].map(seconds)
    d['lv'] = d['race_class'].map(CLASS_LEVEL)
    d['go'] = d['going'].map(GOING)
    d['surf'] = d['surface'].map({'芝': 0, 'ダート': 1, 'ダ': 1, '障害': 2, '障': 2})
    missing = d[['surf', 'lv', 'go']].isna().mean()
    if (missing > 0.01).any():              # 表記の変化に気づかず学習しないように止める
        raise ValueError(f'未対応の表記があります: {missing.to_dict()}')
    d['venue'] = d['race_id'].str[4:6].astype(int)
    d['sex'] = d['sex_age'].str[0].map({'牡': 0, '牝': 1, 'セ': 2})
    d['age'] = pd.to_numeric(d['sex_age'].str[1:], errors='coerce')
    d['day'] = (pd.to_datetime(d['date'], format='%Y%m%d') - pd.Timestamp('2000-01-01')).dt.days
    d['first_pos'] = pd.to_numeric(d['passage'].str.split('-').str[0], errors='coerce')
    g = d.groupby('race_id')
    d['n'] = g['num'].transform('size')
    inv = 1 / d['odds']
    d['market'] = inv / inv.groupby(d['race_id']).transform('sum')
    d['l3_gap'] = d['last3f'] - g['last3f'].transform('mean')
    d['win'] = (d['rank_n'] == 1).astype(int)
    d['place'] = (d['place_pay'] > 0).astype(int)
    return d.sort_values(['date', 'race_id', 'num']).reset_index(drop=True)


def speed(d):
    """走破時計を、同じ競馬場・距離の過去の基準時計とその日の馬場差で直した指数（大きいほど速い）。"""
    hist, out = defaultdict(lambda: [0.0, 0]), np.full(len(d), np.nan)
    key = list(zip(d['venue'], d['surf'], d['distance']))
    sec, dist, race = d['sec'].values, d['distance'].values, d['race_id'].values
    for _, idx in d.groupby('date', sort=True).indices.items():
        raw = {}
        for i in idx:
            s, c = hist[key[i]]
            if c >= 100 and sec[i] == sec[i]:
                raw[i] = (s / c - sec[i]) / dist[i] * 1600
        groups = defaultdict(lambda: defaultdict(list))
        for i, v in raw.items():
            groups[key[i][:2]][race[i]].append(v)
        # 馬場差: 当日同じ競馬場・芝ダ別の、レースごとの中央値の平均（半分だけ引く=レース水準差を残す）
        bias = {k: np.mean([np.median(x) for x in v.values()]) * len(v) / (len(v) + 3) for k, v in groups.items()}
        for i, v in raw.items():
            out[i] = v - bias[key[i][:2]]
        for i in idx:
            if sec[i] == sec[i]:
                h = hist[key[i]]
                h[0] += sec[i]
                h[1] += 1
    return np.clip(out, -12, 12)


def new_state():
    return defaultdict(lambda: deque(maxlen=PAST)), defaultdict(lambda: np.zeros(4))


def build(max_year=None):
    d = load(max_year)
    d['spd'] = speed(d)
    return finish(*rows(d, new_state()))


def rows(d, state, update=True):
    """state（それまでの集計）から特徴量を作る。update=True なら日ごとに結果を state へ加える。"""
    past, tot = state                          # tot: 出走, 勝ち, 複勝, 市場の期待勝ち数
    feats = [None] * len(d)
    R = list(d.itertuples(index=False))

    def rate(key, name, f, prior=50):
        n, w, p, e = tot[key] if key in tot else (0, 0, 0, 0)
        f[name + '_win'] = (w + prior * 0.07) / (n + prior)
        f[name + '_plc'] = (p + prior * 0.21) / (n + prior)
        f[name + '_ae'] = (w + prior * 0.07) / (e + prior * 0.07)   # 人気の割に勝っているか

    for _, idx in d.groupby('date', sort=True).indices.items():
        for i in idx:
            r = R[i]
            h = past.get(r.horse_id, ())
            f = {'runs': tot[('h', r.horse_id)][0] if ('h', r.horse_id) in tot else 0.0}
            for k in (1, 2, 3):
                p = h[-k] if len(h) >= k else None
                f[f'fin{k}'] = p['fin'] if p else np.nan
                f[f'spd{k}'] = p['spd'] if p else np.nan
                f[f'mkt{k}'] = p['mkt'] if p else np.nan
                f[f'l3{k}'] = p['l3'] if p else np.nan
                f[f'pos{k}'] = p['pos'] if p else np.nan
            if h:
                last = h[-1]
                f['rest'] = r.day - last['day']
                f['dlv'] = r.lv - last['lv']
                f['ddist'] = r.distance - last['dist']
                f['dcar'] = r.carried - last['car']
                f['same_jockey'] = int(r.jockey_id == last['jockey'])
                f['same_surf'] = int(r.surf == last['surf'])
                for c in ('spd', 'fin', 'mkt', 'l3', 'pos'):
                    v = [x[c] for x in h if x[c] == x[c]]
                    f[c + '_avg'] = np.mean(v) if v else np.nan
                v = [x['spd'] for x in h if x['spd'] == x['spd']]
                f['spd_max'] = max(v) if v else np.nan
                v = [x['spd'] for x in h if x['spd'] == x['spd'] and x['surf'] == r.surf and abs(x['dist'] - r.distance) <= 200]
                f['spd_fit'] = np.mean(v) if v else np.nan
            rate(('h', r.horse_id), 'horse', f, 5)
            rate(('hs', r.horse_id, r.surf), 'hsurf', f, 5)
            rate(('hg', r.horse_id, r.surf, r.go >= 2), 'hgo', f, 5)
            rate(('j', r.jockey_id), 'jky', f)
            rate(('jv', r.jockey_id, r.venue, r.surf), 'jven', f)
            rate(('t', r.trainer_id), 'trn', f)
            rate(('tl', r.trainer_id, r.lv), 'tcls', f)
            rate(('jt', r.jockey_id, r.trainer_id), 'jt', f, 20)
            rate(('w', r.venue, r.surf, r.distance, r.waku), 'waku', f, 100)
            feats[i] = f
        for i in idx if update else ():     # 当日分は全レースの特徴量を作り終えてから加える
            r = R[i]
            x = np.array([1, r.win, r.place, r.market if r.market == r.market else 0.07])
            for k in (('h', r.horse_id), ('hs', r.horse_id, r.surf), ('hg', r.horse_id, r.surf, r.go >= 2),
                      ('j', r.jockey_id), ('jv', r.jockey_id, r.venue, r.surf), ('t', r.trainer_id),
                      ('tl', r.trainer_id, r.lv), ('jt', r.jockey_id, r.trainer_id),
                      ('w', r.venue, r.surf, r.distance, r.waku)):
                tot[k] += x
            past[r.horse_id].append({
                'fin': (r.rank_n - 1) / max(r.n - 1, 1) if r.rank_n == r.rank_n else 1.0,
                'spd': r.spd, 'mkt': np.log(r.market) + np.log(r.n), 'l3': r.l3_gap,
                'pos': (r.first_pos - 1) / max(r.n - 1, 1), 'day': r.day, 'lv': r.lv,
                'dist': r.distance, 'car': r.carried, 'jockey': r.jockey_id, 'surf': r.surf})
    return d, feats


def finish(d, feats, live=False):
    """レース内の相対値を足して表にする。live=True は結果がまだ無い当日のレース。"""
    f = pd.DataFrame(feats, index=d.index)
    for c in set(HISTORY) - set(f.columns):     # 全馬が初出走のレース
        f[c] = np.nan
    base = d[['race_id', 'date', 'num', 'horse_id', 'odds', 'market', 'win', 'place', 'place_pay',
              'n', 'venue', 'surf', 'distance', 'go', 'lv', 'waku', 'sex', 'age', 'carried',
              'weight', 'weight_diff']]
    out = pd.concat([base, f], axis=1)
    # レース内での相対値（相手との比較が本質のため）
    for c in ('spd1', 'spd_avg', 'spd_max', 'spd_fit', 'fin_avg', 'mkt_avg', 'mkt1', 'l3_avg', 'pos_avg',
              'jky_win', 'trn_win', 'horse_win', 'carried', 'weight'):
        out[c + '_r'] = out[c] - out.groupby('race_id')[c].transform('mean')
    out['year'] = out['date'].str[:4].astype(int)
    if live:
        return out.reset_index(drop=True)
    # オッズ欠損・勝ち馬1頭でないレース（同着）は学習と採点から外す
    ok = out.groupby('race_id')['win'].transform('sum').eq(1) & out.groupby('race_id')['odds'].transform(lambda s: s.gt(0).all())
    return out[ok].reset_index(drop=True)


def columns(d):
    return [c for c in d.columns if c not in NOT_FEATURES]
