"""3連複・3連単の最終オッズ、着順、払戻を取得して cache/exotics/ に保存する。

使い方: python3 fetch_exotics.py backtest_all_enriched.csv [並列数]
対象は「1番人気1.5倍以下の全レース」と、比較用の「1番人気2.0〜2.9倍」から無作為抽出。
取得済みのレースは飛ばすので、途中で止めても再開できる。
"""
import gzip, json, os, random, sys
from concurrent.futures import ThreadPoolExecutor

import netkeiba
from racedata import load_races

CACHE = 'cache/exotics'
CONTROL_RACES = 800


def targets(path):
    races = [r for r in load_races(path) if int(r['num_horses']) >= 6]
    strong = [r['race_id'] for r in races if float(r['top1_odds']) <= 1.5]
    control = sorted(r['race_id'] for r in races if 2.0 <= float(r['top1_odds']) < 3.0)
    control = random.Random(0).sample(control, min(CONTROL_RACES, len(control)))
    return strong + control


def fetch(race_id):
    path = f'{CACHE}/{race_id}.json.gz'
    if os.path.exists(path):
        return True
    try:
        order, pays = netkeiba.race_result(race_id)
        data = {'race_id': race_id, 'order': order,
                'pays': {k: [[list(c), y] for c, y in v.items()] for k, v in pays.items()}}
        for name, t in (('win', 1), ('trio', 7), ('trifecta', 8)):
            data[name] = [[list(c), o] for c, o in netkeiba.odds(race_id, t).items()]
        if not (data['win'] and data['trio'] and data['trifecta']
                and 'Fuku3' in pays and 'Tan3' in pays):
            print(f'incomplete {race_id}', flush=True)
            return False
        with gzip.open(path + '.tmp', 'wt') as f:
            json.dump(data, f)
        os.replace(path + '.tmp', path)
        return True
    except Exception as e:
        print(f'error {race_id}: {e}', flush=True)
        return False


if __name__ == '__main__':
    os.makedirs(CACHE, exist_ok=True)
    ids = targets(sys.argv[1] if len(sys.argv) > 1 else 'backtest_all_enriched.csv')
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 6
    print(f'target: {len(ids)} races', flush=True)
    with ThreadPoolExecutor(workers) as ex:
        ok = 0
        for i, good in enumerate(ex.map(fetch, ids), 1):
            ok += good
            if i % 200 == 0:
                print(f'{i}/{len(ids)} ok={ok}', flush=True)
    print(f'done ok={ok}/{len(ids)}')
