"""自動記録(paper.py)の確認: python3 -m unittest test_paper"""
import datetime as dt
import os
import tempfile
import unittest
from unittest import mock

import numpy as np

import features as F
import features2 as G
import netkeiba as N
import paper as P


def card_row(num, cls='HorseList', note=''):
    return (f'<tr class="{cls}" id="tr_{num}"><td class="Waku1 Txt_C"><span>1</span></td>'
            f'<td class="Umaban1 Txt_C">{num}</td><td class="HorseInfo"><a href="https://db.netkeiba.com/horse/20241{num:05d}">x</a></td>'
            f'<td class="Barei Txt_C">牝2</td>\n<td class="Txt_C">55.0</td>'
            f'<td class="Jockey"><a href="https://db.netkeiba.com/jockey/result/recent/01161/">y</a></td>'
            f'<td class="Trainer"><a href="https://db.netkeiba.com/trainer/result/recent/01047/">z</a></td>'
            f'<td class="Weight">\n476<small>(-2)</small></td><td>{note}</td></tr>')


class Parse(unittest.TestCase):
    def test_card(self):
        html = card_row(1) + card_row(2, 'HorseList Cancel', '除外') + '<tr class="HorseList"><td>1</td></tr>'
        a, b = N.parse_card(html)
        self.assertEqual(a, {'rank': '', 'waku': '1', 'num': '1', 'horse_id': '2024100001', 'sex_age': '牝2',
                             'carried': '55.0', 'jockey_id': '01161', 'trainer_id': '01047',
                             'weight': '476', 'weight_diff': '-2'})
        self.assertEqual(b['rank'], '除外')

    def test_exacta_payout(self):
        html = ('<tr class="Umatan"><td class="Result"><ul><li><span>12</span></li><li><span>3</span></li></ul></td>'
                '<td class="Payout"><span>1,230円</span></td></tr>')
        self.assertEqual(N.parse_result(html), {'Umatan': {(12, 3): 1230}})


class Odds(unittest.TestCase):
    def live(self, status, age):
        t = (P.now() - dt.timedelta(seconds=age)).strftime('%Y-%m-%d %H:%M:%S')
        with mock.patch.object(P, 'wait_turn'), mock.patch.object(N, 'odds_page', return_value=(status, t, {(1,): 2.0})):
            return P.live_odds('x')

    def test_only_fresh_live_odds_are_used(self):
        self.assertEqual(set(self.live('middle', 60)[0]), set(P.TYPES))
        for status, age in (('yoso', 60), ('result', 60), ('middle', 900)):
            with self.assertRaises(ValueError):
                self.live(status, age)


class Delay(unittest.TestCase):
    def test_later_start_is_returned_before_odds_are_read(self):
        html = '<div class="RaceData01">10:42発走 / ダ1800m</div>'
        with mock.patch.object(P, 'page', return_value=html), mock.patch.object(P, 'live_odds', side_effect=AssertionError):
            self.assertEqual(P.record(None, {'race_id': 'x', 'start': (10, 35)}, '20270104'), (10, 42))

    def test_loop_waits_for_the_new_start(self):
        clock, calls = [P.at('20270104', (12, 20))], []
        def record(model, race, day):
            calls.append(clock[0].strftime('%H:%M'))
            return (12, 52) if len(calls) == 1 else ({'race_id': 'x', 'start': '12:52', 'status': 'ok'}, [])
        fake = mock.Mock(sleep=lambda s: clock.__setitem__(0, clock[0] + dt.timedelta(seconds=s)))
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(P, 'now', lambda: clock[0]), \
                mock.patch.object(P, 'time', fake), mock.patch.object(P, 'settle'), mock.patch.object(P, 'Model'), \
                mock.patch.object(P, 'record', record), \
                mock.patch.object(P, 'race_list', return_value=[{'race_id': 'x', 'start': (12, 45), 'jump': False}]):
            old = os.getcwd()
            try:
                os.chdir(tmp)
                P.run()
                self.assertEqual([r['status'] for r in P.read('paper/races/20270104.csv')], ['ok'])
            finally:
                os.chdir(old)
        self.assertEqual(calls, ['12:40', '12:47'])


class Schedule(unittest.TestCase):
    def test_every_race_is_reached(self):
        """どの時刻に起動しても、引き継ぎを重ねて以後の全レースを記録でき、各実行は6時間に収まる"""
        day = '20270104'
        starts = [P.at(day, (9, 50)) + dt.timedelta(minutes=15 * i) for i in range(8)]
        starts += [P.at(day, (12, 10)) + dt.timedelta(minutes=15 * i) for i in range(18)]
        for m in range(-6 * 60, 15 * 60, 7):
            t, seen = P.at(day, (0, 0)) + dt.timedelta(minutes=m), set()
            first = t
            for _ in range(7):
                stop, more = P.end_time(t, day, starts)
                self.assertLess(stop - t, dt.timedelta(hours=5, minutes=50))
                if stop > P.at(day, P.MORNING):
                    seen |= {s for s in starts if (not more or s <= stop) and s - dt.timedelta(seconds=P.GIVE_UP) > t + dt.timedelta(minutes=5)}
                if not more:
                    break
                t = stop + dt.timedelta(minutes=1)
            self.assertFalse(more)
            self.assertEqual(seen, {s for s in starts if s > first + dt.timedelta(minutes=6)}, first)


class Target(unittest.TestCase):
    def pick(self, t, done=()):
        lists = {'20270104': [{'race_id': 'a', 'start': (9, 50), 'jump': False}, {'race_id': 'b', 'start': (16, 25), 'jump': False}],
                 '20270105': [{'race_id': 'c', 'start': (9, 50), 'jump': False}]}
        with mock.patch.object(P, 'race_list', lambda d: lists.get(d, [])), \
                mock.patch.object(P, 'read', lambda p: [{'race_id': r} for r in done]):
            return P.target(t)[0]

    def test_waits_from_the_evening_before(self):
        self.assertIsNone(self.pick(P.at('20270103', (17, 59))))
        self.assertEqual(self.pick(P.at('20270103', (18, 0))), '20270104')
        self.assertEqual(self.pick(P.at('20270104', (0, 5))), '20270104')
        self.assertEqual(self.pick(P.at('20270104', (12, 0)), 'a'), '20270104')
        self.assertIsNone(self.pick(P.at('20270104', (17, 0)), 'ab'))
        self.assertEqual(self.pick(P.at('20270104', (21, 0)), 'ab'), '20270105')
        self.assertIsNone(self.pick(P.at('20270105', (21, 0))))


class Settle(unittest.TestCase):
    def test_bet_results(self):
        ranks, pays = {1: '1', 2: '2', 3: '3', 4: '取消'}, {(1, 2): 1500}
        got = [P.settle_bet({'combo': c}, ranks, pays, {(1, 2): 15.0}) for c in ('1-2', '2-1', '1-4')]
        self.assertEqual([(b['result'], b['payout']) for b in got], [('hit', 1500), ('miss', 0), ('refund', '')])

    def test_summary(self):
        row = dict(race_id='r', start='10:00', recorded_at='09:55:10', prob='0.1', final_odds='8.0')
        with tempfile.TemporaryDirectory() as tmp:
            old = os.getcwd()
            try:
                os.chdir(tmp)
                P.write('paper/races/20270104.csv', [{'race_id': 'r', 'status': 'ok'}, {'race_id': 's', 'status': 'x'}], P.RACE_COLS)
                P.write('paper/bets/20270104.csv', [
                    {**row, 'combo': '1-2', 'odds': '10.0', 'ev': '1.2', 'result': 'hit', 'payout': 800},
                    {**row, 'combo': '1-3', 'odds': '20.0', 'ev': '1.1', 'result': 'miss', 'payout': 0},
                    {**row, 'combo': '1-4', 'odds': '20.0', 'ev': '1.5', 'result': 'refund', 'payout': ''}], P.BET_COLS)
                text = P.summary()
            finally:
                os.chdir(old)
        self.assertIn('記録できたレース 1 / 2', text)
        self.assertIn('2点 的中1', text)
        self.assertIn('（均等払戻の配分） 533.3%', text)        # 0.1×8 / (0.1+0.05)
        self.assertIn('（全部同じ金額） 400.0%', text)


class SameFeatures(unittest.TestCase):
    def test_live_features_equal_backtest(self):
        """結果を知らない当日用の計算が、検証で使った計算と同じ値になる"""
        raw = F.load(2019)
        day = sorted(raw['date'].unique())[-3]
        cut = raw[raw['date'] <= day].reset_index(drop=True)
        with mock.patch.object(F, 'load', lambda *a, **k: cut.copy()):
            want, _ = G.add(cut.copy(), F.build())
        want = want[want['date'] == day].reset_index(drop=True)
        past = cut[cut['date'] < day].reset_index(drop=True)
        past['spd'] = F.speed(past)
        s1, s2 = F.new_state(), G.new_state()
        d, _ = F.rows(past, s1)
        G.add(past, d[['race_id', 'num']], s2)
        today = cut[cut['date'] == day].reset_index(drop=True)
        for c in ('rank', 'time', 'last3f', 'passage', 'popular', 'place_pay'):
            today[c] = ''
        raw_cols = [c for c in today.columns if c in
                    ('race_id', 'date', 'surface', 'distance', 'going', 'race_class', 'rank', 'waku', 'num', 'horse_id', 'sex_age',
                     'carried', 'jockey_id', 'trainer_id', 'time', 'popular', 'odds', 'last3f', 'passage', 'weight', 'weight_diff', 'place_pay')]
        parts = []
        for _, g in today[raw_cols].groupby('race_id'):
            x = F.prepare(g.reset_index(drop=True))
            parts.append(G.add(x, F.finish(*F.rows(x, s1, update=False), live=True), s2, update=False)[0])
        import pandas as pd
        got = pd.concat(parts)
        got = got[got['race_id'].isin(want['race_id'])].sort_values(['race_id', 'num']).reset_index(drop=True)
        want = want.sort_values(['race_id', 'num']).reset_index(drop=True)
        cols = [c for c in F.columns(want) if c != 'rank3']
        self.assertGreater(len(want), 100)
        np.testing.assert_allclose(got[cols].astype(float), want[cols].astype(float))


if __name__ == '__main__':
    unittest.main()
