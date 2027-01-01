import csv, sys
from concurrent.futures import ThreadPoolExecutor, as_completed

import netkeiba

def dist_band(distance):
    for limit, label in [(1200, 'sprint(~1200)'), (1600, 'mile(1201-1600)'),
                         (2000, 'middle(1601-2000)'), (2400, 'long(2001-2400)')]:
        if distance <= limit:
            return label
    return 'ultralong(2401~)'

def fetch_race_meta(race_id):
    meta = {'race_id': race_id, 'venue': netkeiba.VENUE_MAP.get(race_id[4:6], ''),
            'surface': '', 'distance': 0, 'dist_band': '', 'race_class': ''}
    try:
        info = netkeiba.race_info(race_id)
        # 障害レースは平地の分析から外すため surface を空にしておく
        meta['surface'] = '' if info['surface'] == '障害' else info['surface']
        meta['distance'] = info['distance']
        meta['dist_band'] = dist_band(info['distance']) if info['distance'] else ''
        meta['race_class'] = info['race_class']
    except Exception as e:
        print(f'  [WARN] {race_id}: {e}')
    return meta

def run(input_csv, output_csv):
    rows = []
    with open(input_csv, encoding='utf-8-sig') as f:
        rows = list(csv.DictReader(f))
    print(f'input: {len(rows)} rows')

    race_ids = list(dict.fromkeys(r['race_id'] for r in rows))
    print(f'unique race_ids: {len(race_ids)} -> fetching meta...')

    meta = {}
    with ThreadPoolExecutor(max_workers=6) as ex:
        futures = {ex.submit(fetch_race_meta, rid): rid for rid in race_ids}
        done = 0
        for future in as_completed(futures):
            result = future.result()
            meta[result['race_id']] = result
            done += 1
            if done % 100 == 0:
                print(f'  {done}/{len(race_ids)} done...')

    print('meta fetch complete')

    fieldnames = list(rows[0].keys()) + ['venue', 'surface', 'distance', 'dist_band', 'race_class']
    # remove old meta columns if already present
    existing = list(rows[0].keys())
    if 'surface' in existing:
        fieldnames = existing
    with open(output_csv, 'w', newline='', encoding='utf-8-sig') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            m = meta.get(row['race_id'], {})
            row['venue']      = m.get('venue', '')
            row['surface']    = m.get('surface', '')
            row['distance']   = m.get('distance', 0)
            row['dist_band']  = m.get('dist_band', '')
            row['race_class'] = m.get('race_class', '')
            writer.writerow(row)

    print(f'saved: {output_csv} ({len(rows)} rows)')

if __name__ == '__main__':
    inp = sys.argv[1] if len(sys.argv) > 1 else 'backtest_result.csv'
    out = sys.argv[2] if len(sys.argv) > 2 else inp.replace('.csv', '_enriched.csv')
    run(inp, out)
