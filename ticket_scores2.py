"""改良版の勝率補正値を年ごとに作る（cache/scores2_<年>.pkl）。

使い方: python3 ticket_scores2.py 年   （先に python3 ticket_scores2.py build）
学習には対象年より前の年だけを使う。後の年も入れると成績が不当に良く出ることを確認した
（2025年の対数損失の改善が -0.0081 → -0.0109）ため、過去だけに限定している。
前年で木の本数を決めたあと、前年も加えて学習し直す。
"""
import pickle
import sys

import numpy as np

import features as F
import features2 as G
import horse_model as H
import horse_model2 as M

CACHE = 'cache/f2.pkl'


def columns(old, new):
    return old + [c for c in new if c.endswith('_r')] + [
        'elo_top', 'lead', 'pace_fit', 'best_d', 'ndays', 'wchg', 'res1', 'beh1', 'field1', 'dirt_switch']


def main(year):
    m, old, new = pickle.load(open(CACHE, 'rb'))
    cols = columns(old, new)
    part = lambda ys: H.Races(m[m['year'].isin(ys)].sort_values(['date', 'race_id', 'num']).reset_index(drop=True))
    first = max(2018, year - 6)
    tr, st, al, te = part(range(first, year - 1)), part([year - 1]), part(range(first, year)), part([year])
    s = 0
    for top3 in (0, 1):
        n = M.train(tr, st, cols, top3, 0, 2).best_iteration
        s = s + M.train(al, None, cols, top3, 1, 2, rounds=n).predict(te.d[cols]) / 2
    te.d[['race_id', 'date', 'num', 'odds', 'market', 'surf', 'lv', 'n', 'win']].assign(s=s).to_pickle(f'cache/scores2_{year}.pkl')
    l = te.losses(te.softmax(1.03 * te.market + .85 * s)) - te.losses(te.softmax(1.03 * te.market))
    if year >= 2024:
        print(year, f'{l.mean():+.4f}±{1.96 * l.std() / len(l) ** .5:.4f}')


if __name__ == '__main__':
    if sys.argv[1] == 'build':
        d = F.build()
        m, new = G.add(F.load(), d)
        pickle.dump((m[m['surf'] < 2].reset_index(drop=True), H.select(d), new), open(CACHE, 'wb'))
    else:
        main(int(sys.argv[1]))
