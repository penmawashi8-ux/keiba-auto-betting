"""features.py に、相手の強さ・展開・着差・乗り替わりなどを加えた特徴量。

どれも「その開催日より前」の結果だけを使う。
"""
from collections import defaultdict, deque

import numpy as np
import pandas as pd

import features as F


def new_state():
    return {'elo': defaultdict(float), 'cnt': defaultdict(int), 'surf': defaultdict(float),
            'past': defaultdict(lambda: deque(maxlen=6)), 'people': defaultdict(float),
            'rest': defaultdict(lambda: [0.0, 0.0])}


def add(raw, d, state=None, update=True):
    """raw=F.load() の全出走馬、d=F.build() の結果。d に列を足して返す。

    state はそれまでの集計。update=True なら日ごとに結果を加えていく。
    """
    state = new_state() if state is None else state
    raw = raw.copy()
    g = raw.groupby('race_id')
    raw['behind'] = (raw['sec'] - g['sec'].transform('min')) / raw['distance'] * 1600
    raw['r3'] = g['last3f'].rank()
    raw['front'] = (raw['first_pos'] - 1) / (raw['n'] - 1).clip(lower=1)
    R = list(raw.itertuples(index=False))
    elo = state['elo']                  # 実力指数（対戦相手の強さを反映）
    cnt, surf, past, rest = state['cnt'], state['surf'], state['past'], state['rest']
    people = state['people']            # 騎手・調教師の「市場の期待以上に上位へ来たか」（新しい結果を重く）
    out = [None] * len(R)
    for _, idx in raw.groupby('date', sort=True).indices.items():
        races = defaultdict(list)
        for i in idx:
            races[R[i].race_id].append(i)
        for ids in races.values():
            for i in ids:
                r = R[i]
                h = past[r.horse_id]
                f = {'elo': elo[r.horse_id], 'elo_s': elo[r.horse_id] + surf[r.horse_id, r.surf],
                     'jp': people['j', r.jockey_id], 'tp': people['t', r.trainer_id]}
                b = [x['behind'] for x in h if x['behind'] == x['behind']]
                f['beh1'] = b[-1] if b else np.nan
                f['beh_min'] = min(b) if b else np.nan
                f['beh_w'] = np.average(b, weights=0.7 ** np.arange(len(b))[::-1]) if b else np.nan
                v = [x['front'] for x in h if x['front'] == x['front']]
                f['style'] = np.average(v, weights=0.7 ** np.arange(len(v))[::-1]) if v else np.nan
                f['r3_w'] = np.mean([x['r3'] for x in h]) if h else np.nan
                f['res1'] = h[-1]['res'] if h else np.nan          # 前走の「人気からの上振れ」
                f['res_w'] = np.mean([x['res'] for x in h]) if h else np.nan
                f['jchg'] = people['j', r.jockey_id] - people['j', h[-1]['j']] if h else np.nan
                f['field1'] = h[-1]['field'] if h else np.nan      # 前走の相手の強さ
                gap = r.day - h[-1]['day'] if h else 999
                k = ('t', r.trainer_id, 0 if gap < 21 else 1 if gap < 60 else 2 if gap < 999 else 3)
                f['trest'] = rest[k][0] / (rest[k][1] + 60)
                f['wchg'] = r.weight - np.mean([x['w'] for x in h]) if h else np.nan
                f['ndays'] = sum(r.day - x['day'] <= 90 for x in h)
                f['best_d'] = min((abs(r.distance - x['dist']) for x in h if x['top']), default=np.nan)
                f['dirt_switch'] = (r.surf - h[-1]['surf']) if h else 0
                out[i] = f
            st = [out[i]['style'] for i in ids if out[i]['style'] == out[i]['style']]
            lead = sum(x < .15 for x in st) / max(len(ids), 1)     # 先行馬の多さ=速い展開になりやすい
            e = np.array([out[i]['elo_s'] for i in ids])
            for i, x in zip(ids, e):
                f = out[i]
                f['lead'] = lead
                f['pace_fit'] = (f['style'] - .5) * lead
                f['elo_r'], f['elo_top'] = x - e.mean(), x - e.max()
        for ids in races.values() if update else ():
            n = len(ids)
            if n < 2:
                continue
            e = np.array([elo[R[i].horse_id] + surf[R[i].horse_id, R[i].surf] for i in ids])
            rk = np.array([R[i].rank_n if R[i].rank_n == R[i].rank_n else n for i in ids])
            # 総当たりの勝敗に直した実力指数の更新
            exp = (1 / (1 + np.exp(e[None] - e[:, None]))).sum(1) - .5
            act = ((rk[:, None] < rk[None]) + .5 * (rk[:, None] == rk[None])).sum(1) - .5
            mk = np.array([R[i].market for i in ids])
            er = pd.Series(-mk).rank().values
            for a, i in enumerate(ids):
                r = R[i]
                d_ = (act[a] - exp[a]) / (n - 1)
                k = .9 if cnt[r.horse_id] < 4 else .5
                elo[r.horse_id] += k * d_
                surf[r.horse_id, r.surf] += k * .4 * d_
                cnt[r.horse_id] += 1
                res = (er[a] - rk[a]) / n
                for key, s in ((('j', r.jockey_id), .01), (('t', r.trainer_id), .01)):
                    people[key] += s * (res - people[key])
                h = past[r.horse_id]
                gap = r.day - h[-1]['day'] if h else 999
                q = rest['t', r.trainer_id, 0 if gap < 21 else 1 if gap < 60 else 2 if gap < 999 else 3]
                q[0] += res
                q[1] += 1
                h.append({'behind': min(r.behind, 8) if r.behind == r.behind else np.nan, 'front': r.front,
                          'r3': (r.r3 - 1) / (n - 1) if r.r3 == r.r3 else .5, 'res': res, 'j': r.jockey_id,
                          'field': e.mean(), 'day': r.day, 'w': r.weight, 'dist': r.distance,
                          'top': rk[a] <= 3, 'surf': r.surf})
    x = pd.DataFrame(out)
    new = list(x.columns)
    x['race_id'], x['num'] = raw['race_id'].values, raw['num'].values
    x['rank3'] = raw['rank_n'].where(raw['rank_n'] <= 3).values
    m = d.merge(x, on=['race_id', 'num'], how='left', validate='1:1')
    rel = {}
    for c in ('beh1', 'beh_w', 'beh_min', 'style', 'jp', 'tp', 'r3_w', 'res_w', 'field1', 'jchg', 'trest'):
        rel[c + '_r'] = m[c] - m.groupby('race_id')[c].transform('mean')
    return pd.concat([m, pd.DataFrame(rel)], axis=1), new + list(rel)
