"""勝率モデル(horse_model)を3連複に使うと、オッズだけの計算より良くなるかの検証。

使い方: python3 trio_model.py （cache/exotics が必要）
勝率モデルは2019〜2022年だけで作る。3連複の重みは2023〜2024年、採点は2025年。
対象は1番人気が3倍未満のレース中心（cache/exotics の範囲）で、全レースの代表ではない。
"""
import glob
import gzip
import json

import numpy as np
from scipy.optimize import minimize

import ev_model as E
import features as F
import horse_model as H


def main():
    d = F.build(2025)
    cols = H.select(d)
    part = lambda a, b: H.Races(d[d['year'].between(a, b)].sort_values(['date', 'race_id', 'num']).reset_index(drop=True))
    tr, st, new = part(2019, 2021), part(2022, 2022), part(2023, 2025)
    s = np.mean([H.train(tr, st, cols, True, k).predict(new.d[cols]) for k in range(3)], 0)
    score = {}
    for rid, n, v in zip(new.d['race_id'], new.d['num'].astype(int), s):
        score.setdefault(rid, {})[n] = v

    files = sorted(glob.glob('cache/exotics/*.json.gz'))
    races = []
    for path in files:
        if not '2023' <= path.split('/')[-1][:4] <= '2025':
            continue
        with gzip.open(path, 'rt') as f:
            j = json.load(f)
        races.append((j['race_id'], sorted(c[0] for c, _ in j['win'])))
    wanted = dict(races)
    data = []
    original = E.glob.glob
    try:
        for rid, nums in wanted.items():
            if rid not in score or any(n not in score[rid] for n in nums):
                continue
            E.glob.glob = lambda *_a, rid=rid: [p for p in files if rid in p]
            for r in E.load():
                r['s'] = np.array([score[rid][n] for n in nums])
                data.append(r)
    finally:
        E.glob.glob = original
    fit = [r for r in data if r['year'] <= '2024']
    test = [r for r in data if r['year'] == '2025']
    print(f'重み決定 {len(fit)}レース / 採点 {len(test)}レース（対象 {len(wanted)}レース）')

    for r in data:
        r['lh'] = E.harville(r, .785, 1.057, 1.116)        # ev_model.py の調整結果
        w = r['w'] ** 1.05 * np.exp(.75 * r['s'])          # horse_model.py で決めた重み
        r['lm'] = E.harville({'w': w / w.sum(), 'ix': r['ix']}, .785, 1.057, 1.116)

    def blend(t):
        def f(r):
            x = t[0] * r['lh'] + t[1] * r['lt'] + t[2] * r['l3']
            if len(t) > 3:
                x = x + t[3] * (r['lm'] - r['lh'])
            return np.log(E.softmax(x) + 1e-300)
        return f

    opt = lambda x0: minimize(lambda t: E.loss(fit, blend(t)), x0, method='Nelder-Mead',
                              options={'maxiter': 500, 'xatol': 1e-3, 'fatol': 1e-5}).x
    a = opt([.25, 1.39, -.52])
    b = opt([*a, .5])
    print(f'重み オッズのみ {np.round(a, 2)} / モデル込み {np.round(b, 2)}')
    per = lambda f: np.array([-np.mean(f(r)[r['hit']]) for r in test])
    x = per(blend(b)) - per(blend(a))
    print(f'対数損失 3連複オッズ {per(lambda r: r["lt"]).mean():.4f} オッズ合成 {per(blend(a)).mean():.4f} '
          f'モデル込み {per(blend(b)).mean():.4f} 差{x.mean():+.4f}±{1.96 * x.std() / len(x) ** .5:.4f}')
    for name, f in (('オッズ合成', blend(a)), ('モデル込み', blend(b))):
        print(name)
        for lo, hi in ((0, .7), (.7, .8), (.8, .9), (.9, 1), (1, 1.1), (1.1, 9)):
            rows = []
            for r in test:
                ev = np.exp(f(r)) * r['odds']
                m = (ev >= lo) & (ev < hi) & (r['odds'] <= 100)
                if m.any():
                    rows.append((r['pay'][m].sum(), m.sum(), (r['pay'][m] > 0).sum()))
            if rows:
                v = np.array(rows, float)
                roi = v[:, 0].sum() / v[:, 1].sum()
                se = np.sqrt(((v[:, 0] - roi * v[:, 1]) ** 2).sum()) / v[:, 1].sum()
                print(f'  EV{lo:.1f}〜{hi:.1f}: {len(v)}レース {v[:, 1].sum():.0f}点 的中{v[:, 2].sum():.0f} '
                      f'回収率{roi:.1%} ±{196 * se:.1f}')


if __name__ == '__main__':
    main()
