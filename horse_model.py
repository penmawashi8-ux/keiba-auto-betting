"""全馬データによる勝率モデル。単勝オッズだけの予測を上回れるかを検証する。

使い方:
  python3 horse_model.py          開発用（最新2年を使わない）
  python3 horse_model.py --final  最新2年での最終採点（horse_result.txt に保存）

年の使い分け: 学習 → 早期終了の判定 → 合成の重みと買う基準の決定 → 採点 をすべて別の年で行う。
オッズは確定オッズなので、実際に買う時点では誤差がさらに加わる。
"""
import sys

import lightgbm as lgb
import numpy as np
from scipy.optimize import minimize

import features as F

# 設定と項目の絞り込みは、2023・2024年の対数損失だけを見て5案から選んだ（回収率では選んでいない）
PARAMS = {'learning_rate': 0.02, 'num_leaves': 8, 'min_data_in_leaf': 500, 'feature_fraction': 0.5,
          'bagging_fraction': 0.8, 'bagging_freq': 1, 'lambda_l2': 20, 'verbose': -1, 'num_threads': 4}

EXTRA = ['rest', 'dlv', 'ddist', 'runs', 'same_jockey', 'surf', 'lv', 'n', 'age', 'sex', 'distance',
         'weight_diff', 'waku', 'spd_fit', 'pos_avg']


def select(d):
    return [c for c in F.columns(d) if c.endswith(('_r', '_ae'))] + EXTRA


class Races:
    """レース順に並んだ行を、レースごとの確率に直すための索引。"""
    def __init__(self, d):
        self.d = d
        _, self.first, self.idx = np.unique(d['race_id'].values, return_index=True, return_inverse=True)
        self.n = len(self.first)
        self.win = d['win'].values == 1
        self.y = d['win'].values
        self.market = np.log(d['market'].values)

    def softmax(self, s):
        m = np.full(self.n, -np.inf)
        np.maximum.at(m, self.idx, s)
        e = np.exp(s - m[self.idx])
        return e / np.bincount(self.idx, e, self.n)[self.idx]

    def losses(self, p):
        out = np.zeros(self.n)
        out[self.idx[self.win]] = -np.log(np.clip(p[self.win], 1e-9, 1))
        return out


def train(tr, va, cols, offset, seed=0):
    """レース内で1頭だけ勝つ形（条件付きロジット）の勾配ブースティング。"""
    def objective(pred, data):
        r = data.races
        p = r.softmax(pred)
        return p - r.y, np.maximum(p * (1 - p), 1e-6)

    def metric(pred, data):
        r = data.races
        return 'loss', r.losses(r.softmax(pred)).mean(), False

    sets = []
    for r in (tr, va):
        s = lgb.Dataset(r.d[cols], label=r.y, init_score=r.market if offset else None, free_raw_data=False)
        s.races = r
        sets.append(s)
    return lgb.train({**PARAMS, 'objective': objective, 'seed': seed}, sets[0], 3000, valid_sets=[sets[1]],
                     feval=metric, callbacks=[lgb.early_stopping(100, verbose=False)])


def blend_fit(r, scores):
    f = lambda w: r.losses(r.softmax(sum(a * s for a, s in zip(w, scores)))).mean()
    return minimize(f, [1.0] + [0.1] * (len(scores) - 1), method='Nelder-Mead').x


def boot(d, value, B=2000):
    """開催日単位の復元抽出による95%区間（(合計払戻, 点数)の比）。"""
    g = d.assign(v=value).groupby('date')['v'].agg(['sum', 'size']).values
    if len(g) < 2:
        return np.nan, np.nan
    i = np.random.default_rng(0).integers(0, len(g), (B, len(g)))
    s = g[i].sum(1)
    return np.percentile(s[:, 0] / s[:, 1], [2.5, 97.5])


def roi_line(d, name):
    if not len(d):
        return f'  {name}: 該当なし'
    w, pl = d['win'] * d['odds'], d['place_pay'] / 100
    a, b = boot(d, w)
    c, e = boot(d, pl)
    return (f'  {name}: {len(d):6d}点 的中{d["win"].mean():6.1%} 単勝{w.mean():6.1%} [{a:.0%}〜{b:.0%}]'
            f'  複勝{pl.mean():6.1%} [{c:.0%}〜{e:.0%}]')


def run(final):
    d = F.build()
    years = sorted(int(y) for y in d['year'].unique())
    test = years[-2:] if final else years[-3:-2]
    rest = [y for y in years if y < test[0]]
    fit_y, stop_y, train_y = rest[-1], rest[-2], rest[:-2]
    if not final and len(rest) < 3:
        sys.exit('年数が足りません')
    train_y = train_y[1:] if len(train_y) > 2 else train_y     # 最初の年は過去成績を貯めるだけ
    cols = select(d)
    part = lambda ys: Races(d[d['year'].isin(ys)].sort_values(['date', 'race_id', 'num']).reset_index(drop=True))
    tr, st, ft, te = part(train_y), part([stop_y]), part([fit_y]), part(test)
    out = [f'学習{train_y} 早期終了{stop_y} 重み決定{fit_y} 採点{test}',
           f'採点: {te.n}レース {len(te.d)}頭 / 特徴量{len(cols)}個', '']

    plain = [train(tr, st, cols, False, s) for s in range(3)]
    off = [train(tr, st, cols, True, s) for s in range(3)]
    score = lambda ms, r: np.mean([m.predict(r.d[cols]) for m in ms], 0)
    S = {k: (score(plain, r), score(off, r)) for k, r in (('ft', ft), ('te', te))}
    variants = {
        'オッズのみ': lambda r, s: [r.market],
        'オッズ＋独自勝率': lambda r, s: [r.market, s[0]],
        'オッズを土台に補正': lambda r, s: [r.market, s[1]],
    }
    P, W = {}, {}
    for k, fn in variants.items():
        W[k] = blend_fit(ft, fn(ft, S['ft']))
        for n, r in (('ft', ft), ('te', te)):
            P[k, n] = r.softmax(sum(a * x for a, x in zip(W[k], fn(r, S[n]))))
    P['独自勝率のみ', 'te'] = te.softmax(S['te'][0])

    base = te.losses(P['オッズのみ', 'te'])
    out.append('対数損失（小さいほど良い。差はオッズのみとの比較、±は95%区間）')
    for k in ('独自勝率のみ', 'オッズのみ', 'オッズ＋独自勝率', 'オッズを土台に補正'):
        l = te.losses(P[k, 'te'])
        x = l - base
        out.append(f'  {k}: {l.mean():.4f} 差{x.mean():+.4f}±{1.96 * x.std() / len(x) ** .5:.4f}'
                   + (f' 重み{np.round(W[k], 2)}' if k in W else ''))
    out.append(f'  木の数: 独自{[m.best_iteration for m in plain]} 補正{[m.best_iteration for m in off]}')
    imp = sorted(zip(sum(m.feature_importance('gain') for m in off), cols), reverse=True)[:12]
    out.append('  補正で効いた項目: ' + ', '.join(c for _, c in imp))

    for k in ('オッズのみ', 'オッズ＋独自勝率', 'オッズを土台に補正'):
        ev = P[k, 'te'] * te.d['odds'].values
        out += ['', f'推定EV別の単勝・複勝回収率（{k}）']
        for lo, hi in ((0, .7), (.7, .8), (.8, .9), (.9, 1), (1, 1.1), (1.1, 1.2), (1.2, 99)):
            out.append(roi_line(te.d[(ev >= lo) & (ev < hi)], f'EV{lo:.1f}〜{hi:.1f}'))

    # 買う基準は重み決定の年だけで選ぶ（300点以上で回収率最大）
    out += ['', '買う基準を前年で選び、採点年にそのまま適用']
    for k in ('オッズ＋独自勝率', 'オッズを土台に補正'):
        best = None
        for cap in (10, 30, 1000):
            for t in (.9, .95, 1, 1.05, 1.1, 1.15, 1.2):
                m = (P[k, 'ft'] * ft.d['odds'].values >= t) & (ft.d['odds'].values <= cap)
                if m.sum() >= 300:
                    v = (ft.d['win'] * ft.d['odds'])[m].mean()
                    best = max(best or (0,), (v, t, cap, m.sum()))
        if best:
            v, t, cap, c = best
            m = (P[k, 'te'] * te.d['odds'].values >= t) & (te.d['odds'].values <= cap)
            out.append(f' {k}: EV{t}以上・{cap}倍以下（前年 {c}点 {v:.1%}）')
            out.append(roi_line(te.d[m], '採点年'))
            for y in test:
                out.append(roi_line(te.d[m & (te.d['year'] == y)], f'{y}'))
    return '\n'.join(out)


if __name__ == '__main__':
    final = '--final' in sys.argv
    text = run(final)
    print(text)
    if final:
        open('horse_result.txt', 'w', encoding='utf-8').write(text + '\n')
