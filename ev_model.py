"""3連複の的中確率モデル。2018〜2022年で調整し、2023年以降で採点する。

使い方: python3 ev_model.py   (要 numpy, scipy と cache/exotics)

比べるもの:
  単純計算   単勝オッズの確率を掛け合わせる（Harville式）
  補正計算   2・3着の確率の偏りを補正する（Harville + 割引）
  3連複/3連単 それぞれのオッズに織り込まれた確率
  合成       上の3つを重み付けして合わせたもの
"""
import glob, gzip, json
from itertools import combinations

import numpy as np
from scipy.optimize import minimize

TRAIN_END = '2022'


def load():
    races = []
    for path in sorted(glob.glob('cache/exotics/*.json.gz')):
        with gzip.open(path, 'rt') as f:
            d = json.load(f)
        win = {c[0]: o for c, o in d['win']}
        nums = sorted(win)
        idx = {h: i for i, h in enumerate(nums)}
        trio = {tuple(c): o for c, o in d['trio'] if all(h in idx for h in c)}
        tri = {}
        for c, o in d['trifecta']:
            k = tuple(sorted(c))
            tri[k] = tri.get(k, 0) + 1 / o
        combos = [c for c in combinations(nums, 3) if c in trio and c in tri]
        pays = {tuple(sorted(c)): y for c, y in d['pays']['Fuku3']}
        hit = [i for i, c in enumerate(combos) if c in pays]
        if not hit:
            continue
        odds = np.array([trio[c] for c in combos])
        q3 = np.array([tri[c] for c in combos])
        w = np.array([1 / win[h] for h in nums])
        races.append({'year': d['race_id'][:4], 'w': w / w.sum(), 'fav': win[min(win, key=win.get)],
                      'ix': np.array([[idx[h] for h in c] for c in combos]), 'odds': odds,
                      'hit': hit, 'pay': np.array([pays.get(c, 0) / 100 for c in combos]),
                      'lt': np.log(1 / odds / (1 / odds).sum()), 'l3': np.log(q3 / q3.sum())})
    return races


def harville(r, beta=1.0, a=1.0, b=1.0):
    """3頭が順不同で1〜3着に入る確率。beta=単勝の偏り, a,b=2・3着の割引。"""
    p = r['w'] ** beta
    p = p / p.sum()
    pa, pb = p ** a, p ** b
    total = 0
    for x, y, z in ((0, 1, 2), (0, 2, 1), (1, 0, 2), (1, 2, 0), (2, 0, 1), (2, 1, 0)):
        i, j, k = r['ix'][:, x], r['ix'][:, y], r['ix'][:, z]
        total = total + (p[i] * pa[j] / (pa.sum() - pa[i])
                         * pb[k] / (pb.sum() - pb[i] - pb[j]))
    return np.log(total / total.sum())


def softmax(x):
    e = np.exp(x - x.max())
    return e / e.sum()


def loss(races, logp):
    """当たり目に付けていた確率の対数損失。小さいほど正確。"""
    return float(np.mean([-np.mean(logp(r)[r['hit']]) for r in races]))


def main():
    races = load()
    train = [r for r in races if r['year'] <= TRAIN_END]
    test = [r for r in races if r['year'] > TRAIN_END]
    print(f'調整用 {len(train)}レース / 採点用 {len(test)}レース')

    h = minimize(lambda t: loss(train, lambda r: harville(r, *t)), [1, .9, .8],
                 method='Nelder-Mead', options={'maxiter': 120, 'xatol': 1e-3, 'fatol': 1e-5}).x
    for r in races:
        r['lh'] = harville(r, *h)

    def blend(t):
        return lambda r: np.log(softmax(t[0] * r['lh'] + t[1] * r['lt'] + t[2] * r['l3']) + 1e-300)
    w = minimize(lambda t: loss(train, blend(t)), [.3, .4, .3], method='Nelder-Mead',
                 options={'maxiter': 200, 'xatol': 1e-3, 'fatol': 1e-5}).x
    print(f'補正: beta={h[0]:.3f} 2着割引={h[1]:.3f} 3着割引={h[2]:.3f}')
    print(f'合成の重み: 補正計算={w[0]:.2f} 3連複={w[1]:.2f} 3連単={w[2]:.2f}')

    models = [('単純計算', harville), ('補正計算', lambda r: r['lh']),
              ('3連複オッズ', lambda r: r['lt']), ('3連単オッズ', lambda r: r['l3']), ('合成', blend(w))]
    base = np.array([-np.mean(r['lt'][r['hit']]) for r in test])
    print('\n[1] 予測の正確さ（採点用。対数損失は小さいほど良い）')
    for name, f in models:
        v = np.array([-np.mean(f(r)[r['hit']]) for r in test])
        d = v - base
        print(f'  {name:<8} {v.mean():.4f}  3連複オッズとの差 {d.mean():+.4f} '
              f'±{1.96 * d.std(ddof=1) / len(d) ** .5:.4f}')

    print('\n[2] 推定期待値ごとの実際の回収率（採点用、各100円、100倍以下の目）')
    bins = [(0, .6), (.6, .7), (.7, .8), (.8, .9), (.9, 1), (1, 1.1), (1.1, 9)]
    for name, f in models[:2] + models[-1:]:
        print(f'  {name}')
        for lo, hi in bins:
            n, back, pred, per = 0, 0., 0., []
            for r in test:
                ev = np.exp(f(r)) * r['odds']
                m = (ev >= lo) & (ev < hi) & (r['odds'] <= 100)
                if m.any():
                    n += m.sum(); back += r['pay'][m].sum(); pred += ev[m].sum()
                    per.append((r['pay'][m].sum(), m.sum()))
            if n:
                x = np.array(per); roi = back / n
                se = np.sqrt(((x[:, 0] - roi * x[:, 1]) ** 2).sum()) / n
                print(f'    期待値{lo:.1f}〜{hi:.1f}: {n:6d}点 予測{pred / n * 100:6.1f}%  '
                      f'実際{roi * 100:6.1f}% ±{196 * se:.1f}')


if __name__ == '__main__':
    main()
