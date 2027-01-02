"""期待値モデル用に、馬連・馬単・3連複・3連単の確定オッズを取得して cache/odds/ に保存する。

使い方: python3 fetch_odds_all.py [開始年 終了年]   (省略時は2024〜2026年)
無作為な順に取るので、途中までの分でも偏りのない標本になる。毎秒約2.5件、再開可能。
"""
import gzip, json, os, random, sys, time
from concurrent.futures import ThreadPoolExecutor

import netkeiba
from fetch_horses import MAX_PAUSES, PAUSE, wait_turn
from racedata import read_csv

OUT = 'cache/odds'
TYPES = {'quinella': 4, 'exacta': 6, 'trio': 7, 'trifecta': 8}


def fetch(race_id):
    data = {}
    for name, t in TYPES.items():
        wait_turn()
        o = netkeiba.odds(race_id, t)
        if not o:
            raise ValueError(f'{name}のオッズがありません')
        data[name] = [[*c, v] for c, v in o.items()]
    path = f'{OUT}/{race_id}.json.gz'
    with gzip.open(path + '.tmp', 'wt') as f:
        json.dump(data, f, separators=(',', ':'))
    os.replace(path + '.tmp', path)


def safe(race_id):
    try:
        fetch(race_id)
        return True
    except Exception as e:
        print(f'error {race_id}: {e}', flush=True)
        return False


if __name__ == '__main__':
    os.makedirs(OUT, exist_ok=True)
    y0, y1 = sys.argv[1:3] if len(sys.argv) > 2 else ('2024', '2026')
    ids = sorted({r['race_id'] for r in read_csv('backtest_all_enriched.csv')
                  if y0 <= r['date'][:4] <= y1 and r['surface'] != '障害'})
    random.Random(0).shuffle(ids)
    ids = [i for i in ids if not os.path.exists(f'{OUT}/{i}.json.gz')]
    print(f'todo {len(ids)}', flush=True)
    bad = pauses = 0
    with ThreadPoolExecutor(4) as ex:
        for s in range(0, len(ids), 40):
            r = list(ex.map(safe, ids[s:s + 40]))
            bad += r.count(False)
            if r.count(False) > len(r) / 4:
                pauses += 1
                if pauses > MAX_PAUSES:
                    print('エラーが続くため停止します', flush=True)
                    break
                time.sleep(PAUSE)
            else:
                pauses = 0
            if s % 200 == 0:
                print(f'{s + len(r)}/{len(ids)} error={bad}', flush=True)
    print(f'done error={bad}')
