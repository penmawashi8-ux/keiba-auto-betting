"""全券種の買い目ごとに的中確率と期待値を計算するモデル。

使い方:
  python3 ticket_scores.py           勝率補正値を作る
  python3 ticket_model.py            2024年だけで開発（前半で調整し後半で採点、その逆も）
  python3 ticket_model.py --final    2024年で調整し、2025〜2026年で採点（ticket_result.txt に保存）

買い目の確率 = その券種のオッズ、他の券種のオッズ、単勝から計算した確率、勝率モデルの補正を
重み付けして合わせたもの。ある券種だけで売れすぎている買い目は、他の券種との食い違いに表れる。
採点前に決めた主な判定（2024年の途中結果だけを見て決定。2025〜2026年は未使用）:
  3連複・推定期待値1以上の全買い目を均等払戻で買う。95%区間の下限が100%を超えれば合格。
  それ以外の券種・条件は参考扱いとし、良い結果が出ても合格とはしない。

オッズは確定オッズ。ワイドは取得のみで、まだ使っていない。
"""
import glob, gzip, json, os, sys
from itertools import combinations
from multiprocessing import Pool

import numpy as np
import pandas as pd
from scipy.optimize import minimize

KINDS = {'quinella': ('馬連', .775), 'exacta': ('馬単', .75), 'trio': ('3連複', .75), 'trifecta': ('3連単', .725)}
NAMES = ['自券種', '自券種^2', '単勝から計算', '勝率補正', '他券種1', '他券種2']
S = R3 = None


def harville3(p):
    """P[i,j,k] = i→j→k で決まる確率"""
    n = len(p)
    a = p[:, None] * p[None] / (1 - p)[:, None]
    rest = 1 - p[:, None] - p[None]
    np.fill_diagonal(rest, 1)
    t = a[:, :, None] * p[None, None] / np.maximum(rest, 1e-9)[:, :, None]
    i = np.arange(n)
    t[i, i, :] = t[i, :, i] = t[:, i, i] = 0
    return t / t.sum()


def views(t):
    """3連単の確率表から各券種の確率表を作る"""
    e = t.sum(2)
    u = sum(t.transpose(p) for p in ((0, 1, 2), (0, 2, 1), (1, 0, 2), (1, 2, 0), (2, 0, 1), (2, 1, 0)))
    return {'quinella': e + e.T, 'exacta': e, 'trio': u, 'trifecta': t}


def table(rows, k, pos, n, ordered):
    t = np.zeros((n,) * k)
    for *c, o in rows:
        if all(h in pos for h in c) and o > 0:
            ix = tuple(pos[h] for h in c)
            t[ix] = o
            if not ordered:
                from itertools import permutations
                for q in permutations(ix):
                    t[q] = o
    return t


def race(path):
    rid = os.path.basename(path)[:12]
    g, top = S.get(rid), R3.get(rid)
    if g is None or top is None:
        return None
    with gzip.open(path, 'rt') as f:
        o = json.load(f)
    nums = [int(x) for x in g['num']]
    if len(nums) < 5:
        return None
    X = inputs(nums, g['market'].values, g['s'].values, o)
    pos = {h: i for i, h in enumerate(nums)}
    t3 = [pos[h] for h in top]
    hit = {'quinella': tuple(sorted(t3[:2])), 'exacta': tuple(t3[:2]), 'trio': tuple(sorted(t3)), 'trifecta': tuple(t3)}
    out = {}
    for k, (ix, x, odds) in X.items():
        y = np.all([a == h for a, h in zip(ix, hit[k])], axis=0)
        if y.sum() != 1:
            return None
        out[k] = (x.astype('f4'), odds.astype('f4'), int(np.argmax(y)))
    return rid, g['date'].iloc[0], float(g['odds'].min()), out


def inputs(nums, w, s, o):
    """馬番・単勝の市場確率・勝率補正値・各券種のオッズから、{券種: (買い目の位置, 入力, オッズ)} を作る。"""
    n = len(nums)
    pos = {h: i for i, h in enumerate(nums)}
    T = {k: table(o[k], m, pos, n, k in ('exacta', 'trifecta'))
         for k, m in (('quinella', 2), ('exacta', 2), ('trio', 3), ('trifecta', 3))}
    Q = {k: np.divide(1, v, out=np.zeros_like(v), where=v > 0) for k, v in T.items()}
    for k in Q:
        div = {'quinella': 2, 'trio': 6}.get(k, 1)
        Q[k] = Q[k] / Q[k].sum() * div
    base = views(harville3(w / w.sum()))
    m = w * np.exp(.75 * s)
    mod = views(harville3(m / m.sum()))
    tri = views(Q['trifecta'])
    trio_q = Q['trio'].sum(2)                       # その2頭が3着以内に入る確率
    other = {'quinella': (tri['quinella'], Q['exacta'] + Q['exacta'].T), 'exacta': (tri['exacta'], Q['quinella'] * base['exacta'] / np.maximum(base['quinella'], 1e-12)),
             'trio': (tri['trio'], None), 'trifecta': (Q['trio'] * base['trifecta'] / np.maximum(base['trio'], 1e-12), None)}
    ij = np.array(list(combinations(range(n), 2))).T
    ijk = np.array(list(combinations(range(n), 3))).T
    ii, jj = np.where(~np.eye(n, dtype=bool))
    a, b, c = np.where(T['trifecta'] > 0)
    idx = {'quinella': tuple(ij), 'exacta': (ii, jj), 'trio': tuple(ijk), 'trifecta': (a, b, c)}
    out = {}
    for k, ix in idx.items():
        ok = T[k][ix] > 0
        ix = tuple(x[ok] for x in ix)
        lg = lambda q: np.log(np.maximum(q[ix], 1e-9))
        own = lg(Q[k])
        o1, o2 = other[k]
        if k == 'trio':                             # 馬連から見た3頭の組の強さ
            z = Q['quinella']
            e2 = (np.log(np.maximum(z[ix[0], ix[1]], 1e-9)) + np.log(np.maximum(z[ix[0], ix[2]], 1e-9))
                  + np.log(np.maximum(z[ix[1], ix[2]], 1e-9))) / 2
        elif k == 'trifecta':                       # 馬単から見た1・2着の強さ
            e2 = np.log(np.maximum(Q['exacta'][ix[0], ix[1]], 1e-9)) - np.log(np.maximum(base['exacta'][ix[0], ix[1]], 1e-12)) + lg(base['trifecta'])
        else:
            e2 = lg(o2)
        X = np.stack([own, own ** 2 / 10, lg(base[k]), lg(mod[k]) - lg(base[k]), lg(o1), e2], 1)
        out[k] = (ix, X, T[k][ix])
    return out


def load(y0, y1, scores=None):
    global S, R3
    import features as F
    s = scores if scores is not None else pd.read_pickle('cache/scores.pkl')
    s = s[s['date'].str[:4].astype(int).between(y0, y1) & (s['surf'] < 2)]
    S = {r: g for r, g in s.groupby('race_id')}
    R3 = {}
    d = pd.concat([pd.read_csv(f'horses_{y}.csv.gz', dtype=str, usecols=['race_id', 'num', 'rank']) for y in range(y0, y1 + 1)])
    for r, g in d[d['rank'].isin(['1', '2', '3'])].groupby('race_id'):
        g = g.sort_values('rank')
        if list(g['rank']) == ['1', '2', '3']:      # 3着以内の同着は除く
            R3[r] = [int(x) for x in g['num']]
    files = [f for f in sorted(glob.glob('cache/odds/*.json.gz')) if os.path.basename(f)[:12] in S]
    with Pool(4) as p:
        return [r for r in p.imap(race, files, 16) if r]


class Set:
    def __init__(self, races, kind):
        self.X = np.concatenate([r[3][kind][0] for r in races]).astype('f8')
        self.odds = np.concatenate([r[3][kind][1] for r in races])
        size = np.array([len(r[3][kind][1]) for r in races])
        self.start = np.r_[0, size.cumsum()[:-1]]
        self.idx = np.repeat(np.arange(len(races)), size)
        self.hit = self.start + np.array([r[3][kind][2] for r in races])
        self.y = np.zeros(len(self.odds))
        self.y[self.hit] = 1
        self.date = np.array([r[1] for r in races])
        self.fav = np.array([r[2] for r in races])

    def prob(self, w, cols):
        s = self.X[:, cols] @ w
        s -= np.maximum.reduceat(s, self.start)[self.idx]
        e = np.exp(s)
        return e / np.add.reduceat(e, self.start)[self.idx]


def fit(d, cols):
    n = len(d.start)
    def f(w):
        p = d.prob(w, cols)
        return -np.log(np.maximum(p[d.hit], 1e-300)).mean(), d.X[:, cols].T @ (p - d.y) / n
    return minimize(f, np.r_[1.0, np.zeros(len(cols) - 1)], jac=True, method='L-BFGS-B').x


def returns(d, mask, weight):
    """(回収率, 下限, 上限, 点数, 的中)。開催日単位の復元抽出。weight=True は均等払戻。"""
    if not mask.any():
        return None
    st = 1 / d.odds[mask] if weight else np.ones(mask.sum())
    back = st * d.y[mask] * d.odds[mask]
    _, inv = np.unique(d.date[d.idx[mask]], return_inverse=True)
    a, b = np.bincount(inv, back), np.bincount(inv, st)
    i = np.random.default_rng(0).integers(0, len(a), (1000, len(a)))
    lo, hi = np.percentile(a[i].sum(1) / b[i].sum(1), [2.5, 97.5])
    return a.sum() / b.sum(), lo, hi, int(mask.sum()), int(d.y[mask].sum())


def show(name, d, mask):
    u, e = returns(d, mask, False), returns(d, mask, True)
    if u is None:
        return f'  {name}: 該当なし'
    return (f'  {name}: {u[3]:7d}点 的中{u[4]:5d} 均等買い{u[0]:6.1%} [{u[1]:.0%}〜{u[2]:.0%}]'
            f'  均等払戻{e[0]:6.1%} [{e[1]:.0%}〜{e[2]:.0%}]')


class Joined:
    """交差検証の採点結果をつなげたもの"""
    def __init__(self, parts):
        self.odds = np.concatenate([d.odds for d, _ in parts]); self.y = np.concatenate([d.y for d, _ in parts])
        off = np.cumsum([0] + [len(d.start) for d, _ in parts])
        self.idx = np.concatenate([d.idx + o for (d, _), o in zip(parts, off)])
        self.date = np.concatenate([d.date for d, _ in parts]); self.fav = np.concatenate([d.fav for d, _ in parts])
        self.p = np.concatenate([p for _, p in parts])


SETS = {'自券種のみ': [0, 1], '他券種も': [0, 1, 2, 4, 5], '＋勝率補正': [0, 1, 2, 3, 4, 5]}


def report(pairs, years=None):
    out = []
    for kind, (jp, back) in KINDS.items():
        out.append(f'\n■{jp}（控除後 {back:.1%}）')
        base = None
        for name, cols in SETS.items():
            parts, ws = [], []
            for a, b in pairs:
                A, B = Set(a, kind), Set(b, kind)
                w = fit(A, cols)
                ws.append(w); parts.append((B, B.prob(w, cols)))
            j = Joined(parts)
            l = np.concatenate([-np.log(p[d.hit]) for d, p in parts])
            base = l if base is None else base
            x = l - base
            out.append(f' {name}: 対数損失{l.mean():.4f} 差{x.mean():+.4f}±{1.96 * x.std() / len(x) ** .5:.4f} 重み{[dict(zip([NAMES[c] for c in cols], np.round(w, 2).tolist())) for w in ws][0]}')
        ev = j.p * j.odds
        for lo, hi in ((.7, .8), (.8, .9), (.9, 1), (1, 1.1), (1.1, 1.3), (1.3, 99)):
            out.append(show(f'EV{lo}〜{hi}', j, (ev >= lo) & (ev < hi)))
        for cap in (50, 9e9):
            m = (ev >= 1) & (j.odds <= cap)
            out.append(show('EV1以上' + (f'・{cap}倍以下' if cap < 1e9 else ''), j, m))
            for y in years or []:
                out.append(show(f'　{y}年', j, m & np.char.startswith(j.date[j.idx].astype(str), str(y))))
        out.append(show('EV1以上・本命1.9倍以下', j, (ev >= 1) & (j.fav[j.idx] <= 1.9)))
    return '\n'.join(out)


if __name__ == '__main__':
    if '--final' in sys.argv:
        a, b = load(2024, 2024), load(2025, 2026)
        text = f'調整 2024年{len(a)}レース / 採点 2025〜2026年{len(b)}レース\n' + report([(a, b)], (2025, 2026))
        open('ticket_result.txt', 'w', encoding='utf-8').write(text + '\n')
    else:
        r = sorted(load(2024, 2024), key=lambda r: r[1])
        h = len(r) // 2
        text = f'2024年のみ {len(r)}レース\n' + report([(r[:h], r[h:]), (r[h:], r[:h])])
    print(text)
