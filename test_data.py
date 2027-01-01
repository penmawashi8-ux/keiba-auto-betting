"""保存データと取得処理の健全性チェック: python3 -m unittest test_data"""
import glob, unittest

import netkeiba
from analyze_exotics import dutch
from racedata import clean_rows, read_csv


class DataTest(unittest.TestCase):
    def test_no_duplicate_races(self):
        for f in glob.glob('backtest_*.csv') + ['enriched.csv']:
            ids = [r['race_id'] for r in read_csv(f)]
            self.assertEqual(len(ids), len(set(ids)), f)

    def test_labels(self):
        rows = read_csv('backtest_all_enriched.csv')
        self.assertEqual({r['venue'] for r in rows}, set(netkeiba.VENUE_MAP.values()))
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
            self.assertEqual(netkeiba.parse_race_info(page(text))['race_class'], want)

    def test_race_info_both_encodings(self):
        html = ('<div class="RaceData01"> 14:25発走 /<!-- <span class="Turf"> -->'
                '<span> ダ1800m</span> 右</div><div class="RaceData02">２勝クラス</div>')
        want = {'surface': 'ダート', 'distance': 1800, 'race_class': '2勝', 'start': (14, 25), 'going': ''}
        for enc in ('utf-8', 'euc-jp'):
            self.assertEqual(netkeiba.parse_race_info(netkeiba.decode(html.encode(enc))), want)

    def test_dutch_pays_equally(self):
        # オッズ4倍と12倍に3:1で配分すると、どちらが当たっても3倍になる
        odds = {'a': 4.0, 'b': 12.0}
        self.assertAlmostEqual(dutch(['a', 'b'], odds, {'a': 400}), 3.0)
        self.assertAlmostEqual(dutch(['a', 'b'], odds, {'b': 1200}), 3.0)
        self.assertEqual(dutch(['a', 'b'], odds, {'c': 999}), 0)

    def test_horses_include_all_runners(self):
        def row(cls, rank, num, odds):
            return (f'<tr class="{cls}HorseList"><div class="Rank">{rank}</div>'
                    f'<td class="Num Waku1"> <div>1</div><td class="Num Txt_C"><div>{num}</div>'
                    f'<span class="JockeyWeight">55.0</span>'
                    f'<td class="Odds Txt_R"> <span >{odds}</span></td></tr>')
        html = (row('FirstDisplay ', 1, 7, '4.2') + row('', 9, 3, '88.0')
                + row('Torikeshi ', '除外', 5, '') + '<tr class="HorseList"><input></tr>')
        got = [(h['rank'], h['num'], h['odds']) for h in netkeiba.parse_horses(html)]
        self.assertEqual(got, [('1', '7', '4.2'), ('9', '3', '88.0'), ('除外', '5', '')])


if __name__ == '__main__':
    unittest.main()
