"""改良した勝率モデル(ticket_scores2.py)による、全券種の期待値モデル。

使い方:
  python3 ticket_model2.py          2024〜2026年で年ごとの交差検証（開発用）
  python3 ticket_model2.py --final  2024〜2026年で重みを決め、2022〜2023年で採点（ticket_result2.txt）

採点前に決めた主な判定（2024〜2026年の結果だけを見て決定。2022〜2023年の馬券の成績は未確認）:
  馬単・推定期待値1.1以上の全買い目を均等払戻で買う。95%区間の下限が100%を超えれば合格。
  それ以外の券種・条件は参考扱いとし、良い結果が出ても合格とはしない。

勝率モデルは常に対象年より前の年だけで学習する。買い目の重み6個だけは2024〜2026年で決めて
2022〜2023年に当てはめる。オッズは確定オッズ。
"""
import sys

import numpy as np
import pandas as pd
from scipy.optimize import minimize

import horse_model as H
import ticket_model as T

COLS = T.SETS['＋勝率補正']


class WinBets:
    def __init__(self, r):
        self.odds, self.y, self.idx, self.start = r.d['odds'].values, r.y, r.idx, r.first
        self.date = r.d['date'].values[r.first]
        self.fav = np.minimum.reduceat(self.odds, r.first)


def win_fit(rs):
    return minimize(lambda w: np.mean([r.losses(r.softmax(w[0] * r.market + w[1] * r.d['s'].values)).mean() for r in rs]),
                    [1, .8], method='Nelder-Mead').x


def main(final):
    fit_years = (2024, 2025, 2026)
    test_years = (2022, 2023) if final else fit_years
    S = {y: pd.read_pickle(f'cache/scores2_{y}.pkl') for y in set(fit_years + test_years)}
    R = {y: T.load(y, y, s) for y, s in sorted(S.items())}
    out = ['レース数 ' + str({y: len(R[y]) for y in test_years})]
    W = {y: H.Races(s.sort_values(['date', 'race_id', 'num']).reset_index(drop=True)) for y, s in S.items()}
    result = {'単勝': []}
    for y in test_years:
        r = W[y]
        w = win_fit([W[k] for k in fit_years if k != y])
        result['単勝'].append((WinBets(r), r.softmax(w[0] * r.market + w[1] * r.d['s'].values)))
    for kind, (jp, _) in T.KINDS.items():
        parts, diff = [], []
        for y in test_years:
            A = T.Set([r for q in fit_years if q != y for r in R[q]], kind)
            B = T.Set(R[y], kind)
            w, w0 = T.fit(A, COLS), T.fit(A, [0, 1])
            p = B.prob(w, COLS)
            diff.append(-np.log(p[B.hit]) + np.log(B.prob(w0, [0, 1])[B.hit]))
            B.X = None
            parts.append((B, p))
        x = np.concatenate(diff)
        out.append(f'{jp}: オッズのみとの対数損失の差 {x.mean():+.4f}±{1.96 * x.std() / len(x) ** .5:.4f}  重み{np.round(w, 2)}')
        result[jp] = parts
    for jp, parts in result.items():
        j = T.Joined(parts)
        ev = j.p * j.odds
        year = j.date[j.idx].astype(str).astype('U4')
        out.append(f'\n■{jp}')
        for lo, hi in ((.7, .8), (.8, .9), (.9, 1), (1, 1.1), (1.1, 1.2), (1.2, 1.4), (1.4, 99)):
            out.append(T.show(f'EV{lo}〜{hi}', j, (ev >= lo) & (ev < hi)))
        for t in (1, 1.1):
            out.append(T.show(f'EV{t}以上', j, ev >= t))
            out.append(T.show(f'EV{t}以上・100倍以下', j, (ev >= t) & (j.odds <= 100)))
            for y in test_years:
                out.append(T.show(f'　EV{t}以上 {y}年', j, (ev >= t) & (year == str(y))))
    if final:
        m = result['馬単']
        j = T.Joined(m)
        r = T.returns(j, j.p * j.odds >= 1.1, True)
        out.insert(0, f'主な判定: {"合格" if r[1] > 1 else "不合格"}  馬単 EV1.1以上 均等払戻 {r[0]:.1%} [{r[1]:.1%}〜{r[2]:.1%}] {r[3]}点 的中{r[4]}\n')
    return '\n'.join(out)


if __name__ == '__main__':
    final = '--final' in sys.argv
    text = main(final)
    print(text)
    open('ticket_result2.txt' if final else 'ticket_dev2.txt', 'w', encoding='utf-8').write(text + '\n')
