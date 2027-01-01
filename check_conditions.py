"""notify.py の通知条件を、重複除去済みデータで検証する。

年別の回収率と、95%信頼区間（レース単位のブートストラップ）を表示する。
"""
import random, sys

from notify import CONDITIONS
from racedata import load_races


def matches(cond, r):
    return ((not cond['venue'] or r['venue'] == cond['venue'])
            and r['surface'] == cond['surface']
            and cond['dist_min'] <= int(r['distance']) <= cond['dist_max']
            and r['race_class'] == cond['race_class']
            and float(r['top1_odds']) >= cond['min_odds'])


def interval(pays, n=2000, seed=1):
    rng = random.Random(seed)
    means = sorted(sum(rng.choices(pays, k=len(pays))) / len(pays) for _ in range(n))
    return means[int(n * .025)], means[int(n * .975)]


def run(path):
    races = load_races(path)
    for c in CONDITIONS:
        sub = [r for r in races if matches(c, r)]
        print(c['label'])
        if not sub:
            print('  該当なし')
            continue
        pays = [int(r['top1_payout']) for r in sub]
        lo, hi = interval(pays)
        print(f'  {len(sub)}R 的中{sum(p > 0 for p in pays)} 回収率{sum(pays)/len(pays):.1f}% '
              f'(95%区間 {lo:.0f}〜{hi:.0f}%) 損益{sum(pays) - 100*len(pays):+,}円')
        for y in sorted({r['date'][:4] for r in sub}):
            p = [int(r['top1_payout']) for r in sub if r['date'][:4] == y]
            print(f'    {y}: {len(p):3d}R {sum(p)/len(p):6.1f}%')


if __name__ == '__main__':
    run(sys.argv[1] if len(sys.argv) > 1 else 'backtest_all_enriched.csv')
