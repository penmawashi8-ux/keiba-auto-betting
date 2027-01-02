"""horse_model.py の改良版。1〜3着の並びすべてから学び、features2.py の項目を加える。"""
import lightgbm as lgb
import numpy as np

import horse_model as H

STAGE = (1.0, .6, .4)       # 1着・2着・3着の学習上の重み
SHRINK = (1.0, .88, .80)    # 2・3着では市場の確率を割り引く


def order_columns(r):
    """各馬が1・2・3着かどうか（同着のあるレースは1着だけ使う）"""
    k = r.d['rank3'].values
    r.stage = []
    gone = np.zeros(len(k), bool)
    for s in (1, 2, 3):
        y = (k == s).astype(float)
        one = np.bincount(r.idx, y, r.n) == 1
        r.stage.append((y, one[r.idx], ~gone))
        gone = gone | (k == s)


def train(tr, va, cols, top3, seed=0, threads=4, params=None, rounds=3000):
    for r in filter(None, (tr, va)):
        if not hasattr(r, 'stage'):
            order_columns(r)

    def objective(pred, data):
        r = data.races
        f = pred - r.market
        g, h = np.zeros_like(f), np.zeros_like(f)
        for (y, ok, left), w, c in list(zip(r.stage, STAGE, SHRINK))[:3 if top3 else 1]:
            s = np.where(left, c * r.market + f, -1e9)
            p = r.softmax(s) * left * ok
            g += w * (p - y * ok)
            h += w * p * (1 - p)
        return g, np.maximum(h, 1e-6)

    def metric(pred, data):
        r = data.races
        return 'loss', r.losses(r.softmax(pred)).mean(), False

    sets = []
    for r in filter(None, (tr, va)):
        s = lgb.Dataset(r.d[cols], label=r.y, init_score=r.market, free_raw_data=False)
        s.races = r
        sets.append(s)
    q = {**H.PARAMS, **(params or {}), 'objective': objective, 'seed': seed, 'num_threads': threads}
    if va is None:
        return lgb.train(q, sets[0], rounds)
    return lgb.train(q, sets[0], rounds, valid_sets=[sets[1]], feval=metric,
                     callbacks=[lgb.early_stopping(150, verbose=False)])
