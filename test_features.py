"""特徴量に未来の情報が混ざっていないことの確認。python3 -m unittest test_features"""
import unittest
from unittest import mock

import numpy as np

import features as F
import features2 as G


class NoLeak(unittest.TestCase):
    def test_result_of_the_day_and_later_do_not_matter(self):
        raw = F.load(2022)
        day = sorted(raw['date'].unique())[60]
        cut = raw[raw['date'] <= day].reset_index(drop=True)
        fake = cut.copy()
        today = (fake['date'] == day).values
        rng = np.random.default_rng(0)
        # 当日の結果にあたる列だけを、レース内で入れ替える
        for _, i in fake[today].groupby('race_id').groups.items():
            j = rng.permutation(i)
            for c in ('rank', 'rank_n', 'sec', 'last3f', 'l3_gap', 'first_pos', 'win', 'place', 'place_pay'):
                fake.loc[i, c] = cut.loc[j, c].values
        built = []
        for data in (raw, cut, fake):
            with mock.patch.object(F, 'load', lambda *_a, data=data: data.copy()):
                b, new = G.add(data.copy(), F.build())
            built.append(b[b['date'] == day].reset_index(drop=True))
        cols = [c for c in F.columns(built[0]) if c != 'rank3']
        self.assertTrue(set(new) <= set(cols))
        self.assertGreater(len(built[0]), 100)
        for other in built[1:]:
            np.testing.assert_allclose(built[0][cols].astype(float), other[cols].astype(float))
        self.assertFalse((built[0]['win'] == built[2]['win']).all())


if __name__ == '__main__':
    unittest.main()
