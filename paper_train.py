"""自動記録(paper.py)で使うモデルを作る。

使い方: python3 paper_train.py 2027
検証と同じ手順（ticket_scores2.py）で、対象年より前の年だけを使って学習し、paper_model/ に保存する。
先に `python3 ticket_scores2.py build` と、2022年以降の各年の `python3 ticket_scores2.py 年`、
`python3 fetch_odds_all.py 2022 <前年>` が必要。
"""
import gzip
import json
import os
import pickle
import sys

import pandas as pd

import horse_model as H
import horse_model2 as M
import ticket_model as T
import ticket_model2 as T2
from ticket_scores2 import CACHE, columns

OUT = 'paper_model'


def main(year):
    m, old, new = pickle.load(open(CACHE, 'rb'))
    cols = columns(old, new)
    part = lambda ys: H.Races(m[m['year'].isin(ys)].sort_values(['date', 'race_id', 'num']).reset_index(drop=True))
    first = max(2018, year - 6)
    tr, st, al = part(range(first, year - 1)), part([year - 1]), part(range(first, year))
    os.makedirs(OUT, exist_ok=True)
    trees = []
    for top3 in (0, 1):
        n = M.train(tr, st, cols, top3, 0, 4).best_iteration
        text = M.train(al, None, cols, top3, 1, 4, rounds=n).model_to_string()
        with gzip.GzipFile(f'{OUT}/win{top3}.txt.gz', 'wb', mtime=0) as f:
            f.write(text.encode())
        trees.append(n)
    races = [r for y in range(2022, year) for r in T.load(y, y, pd.read_pickle(f'cache/scores2_{y}.pkl'))]
    w = T.fit(T.Set(races, 'exacta'), T2.COLS)
    meta = {'year': year, 'trained_on': [first, year - 1], 'trees': trees, 'columns': cols,
            'history_until': m['date'].max(), 'exacta_weights': [float(x) for x in w], 'weight_races': len(races)}
    json.dump(meta, open(f'{OUT}/meta.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print({k: v for k, v in meta.items() if k != 'columns'}, len(cols))


if __name__ == '__main__':
    main(int(sys.argv[1]))
