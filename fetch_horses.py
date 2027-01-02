"""全レースの結果ページから、出走した全馬の成績を取得する。

使い方: python3 fetch_horses.py
サイトに負担をかけないよう毎秒約2.5件に抑え、エラーが続いたら休止、改善しなければ停止する。
途中で止めても再開できる。取得済み分は cache/horses.jsonl に追記され、
最後に horses_<年>.csv.gz（1行=1頭）へまとめる。
"""
import csv, gzip, json, os, threading, time
from concurrent.futures import ThreadPoolExecutor, as_completed

import netkeiba
from racedata import read_csv

CACHE = 'cache/horses.jsonl'
INTERVAL = 0.4          # 秒。全体でこの間隔より速くは送らない
PAUSE, MAX_PAUSES = 300, 3
_lock = threading.Lock()
_next = 0.0


def wait_turn():
    global _next
    with _lock:
        at = max(time.time(), _next)
        _next = at + INTERVAL
    time.sleep(max(0, at - time.time()))


def fetch(race_id):
    wait_turn()
    html = netkeiba.decode(netkeiba.get(
        f'{netkeiba.BASE}/race/result.html?race_id={race_id}', retries=1).content)
    info = netkeiba.parse_race_info(html)
    horses = netkeiba.parse_horses(html)
    if not horses or not any(h['rank'] == '1' for h in horses):
        raise ValueError('結果を読み取れません')
    pays = {k: [[list(c), y] for c, y in v.items()] for k, v in netkeiba.parse_result(html).items()}
    return {'race_id': race_id, 'info': info, 'horses': horses, 'pays': pays}


def read_cache():
    done = {}
    if os.path.exists(CACHE):
        with open(CACHE, encoding='utf-8') as f:
            for line in f:
                try:
                    d = json.loads(line)
                    done[d['race_id']] = d
                except ValueError:   # 中断で途切れた行
                    pass
    return done


def rows_of(race_id, date, i, horses, pays):
    """1レースの全馬を horses_<年>.csv.gz の形にする。"""
    place = {c[0]: y for c, y in pays.get('Fukusho', {}).items()}
    return [{'race_id': race_id, 'date': date, 'surface': i['surface'],
             'distance': i['distance'], 'going': i['going'], 'race_class': i['race_class'],
             **h, 'place_pay': place.get(int(h['num'] or 0), 0)} for h in horses]


def build(races, done):
    years = {}
    for r in races:
        d = done.get(r['race_id'])
        if d:
            pays = {k: {tuple(c): y for c, y in v} for k, v in d['pays'].items()}
            years.setdefault(r['date'][:4], []).extend(
                rows_of(r['race_id'], r['date'], d['info'], d['horses'], pays))
    for y, rows in sorted(years.items()):
        with gzip.open(f'horses_{y}.csv.gz', 'wt', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, fieldnames=rows[0].keys())
            w.writeheader()
            w.writerows(rows)
        print(f'horses_{y}.csv.gz: {len(rows)}頭')


if __name__ == '__main__':
    os.makedirs('cache', exist_ok=True)
    races = read_csv('backtest_all_enriched.csv')
    done = read_cache()
    todo = [r['race_id'] for r in reversed(races) if r['race_id'] not in done]
    print(f'target {len(races)} / todo {len(todo)}', flush=True)
    bad = pauses = 0
    with ThreadPoolExecutor(4) as ex, open(CACHE, 'a', encoding='utf-8') as out:
        for start in range(0, len(todo), 40):
            chunk = todo[start:start + 40]
            futures = {ex.submit(fetch, i): i for i in chunk}
            failed = 0
            for fu in as_completed(futures):
                try:
                    d = fu.result()
                    done[d['race_id']] = d
                    out.write(json.dumps(d, ensure_ascii=False) + '\n')
                except Exception as e:
                    failed += 1
                    print(f'error {futures[fu]}: {e}', flush=True)
            out.flush()
            bad += failed
            if failed > len(chunk) / 4:
                pauses += 1
                if pauses > MAX_PAUSES:
                    print('エラーが続くため停止します。時間を置いて再実行してください', flush=True)
                    break
                print(f'エラーが多いため{PAUSE}秒休止します', flush=True)
                time.sleep(PAUSE)
            else:
                pauses = 0
            if start % 400 == 0:
                print(f'{start + len(chunk)}/{len(todo)} error={bad}', flush=True)
    build(races, done)
    print(f'done error={bad}')
