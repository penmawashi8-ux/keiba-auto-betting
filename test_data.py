"""保存データと取得処理の健全性チェック: python3 -m unittest test_data"""
import glob, unittest

import enrich, notify
from racedata import clean_rows, read_csv


class DataTest(unittest.TestCase):
    def test_no_duplicate_races(self):
        for f in glob.glob('backtest_*.csv') + ['enriched.csv']:
            ids = [r['race_id'] for r in read_csv(f)]
            self.assertEqual(len(ids), len(set(ids)), f)

    def test_labels_match_notify(self):
        self.assertEqual(enrich.VENUE_MAP, notify.VENUE_MAP)
        rows = read_csv('backtest_all_enriched.csv')
        self.assertEqual({r['venue'] for r in rows}, set(notify.VENUE_MAP.values()))
        self.assertEqual({r['surface'] for r in rows}, {'芝', 'ダート', ''})

    def test_clean_rows_prefers_row_with_result(self):
        a = {'race_id': '1', 'winner': '', 'date': 'sat'}
        b = {'race_id': '1', 'winner': '5', 'date': 'sun'}
        self.assertEqual(clean_rows([a, b]), [b])

    def test_race_class(self):
        def page(t):
            return f'<a>G1</a><div class="RaceData02"><span>{t}</span></div>'
        for text, want in [('サラ系３歳以上５００万下', '1勝'), ('1000万下', '2勝'),
                           ('１６００万下', '3勝'), ('２勝クラス', '2勝'),
                           ('オープン', 'OP'), ('未勝利', '未勝利')]:
            self.assertEqual(enrich.parse_race_class(page(text)), want)


if __name__ == '__main__':
    unittest.main()
