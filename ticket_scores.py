"""期待値モデル用の勝率補正値を作る（cache/scores.pkl）。

2024年分は2019〜2022年、2025・2026年分は2019〜2023年の成績だけで学習したモデルの値。
"""
import numpy as np
import pandas as pd

import features as F
import horse_model as H


def main():
    d = F.build()
    cols = H.select(d)
    part = lambda a, b: H.Races(d[d['year'].between(a, b)].sort_values(['date', 'race_id', 'num']).reset_index(drop=True))
    out = []
    for train_to, years in ((2022, (2024, 2024)), (2023, (2025, 2026))):
        tr, st, te = part(2019, train_to - 1), part(train_to, train_to), part(*years)
        s = np.mean([H.train(tr, st, cols, True, k).predict(te.d[cols]) for k in range(5)], 0)
        out.append(te.d[['race_id', 'date', 'num', 'odds', 'market', 'surf', 'lv', 'n']].assign(s=s))
    pd.concat(out).to_pickle('cache/scores.pkl')


if __name__ == '__main__':
    main()
