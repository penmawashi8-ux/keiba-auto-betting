"""バックテストCSVの共通処理（読み書き・重複除去・表記の正規化）"""
import csv

TURF, DIRT = '芝', 'ダート'


def read_csv(path):
    with open(path, newline='', encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


def write_csv(path, rows, fieldnames=None):
    with open(path, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=fieldnames or list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def clean_rows(rows):
    """race_idごとに1行へまとめる。

    旧backtest.pyは土曜・日曜の両方で週末の全レースを取得していたため、
    同じレースが2行ある。結果を取得できた行を優先し、同条件なら先の行を残す。
    """
    best = {}
    for r in rows:
        if r.get('surface') == '\u82dd':  # 「芝」の誤字(苝)
            r['surface'] = TURF
        if r.get('venue') == '\u9623\u795e':  # 「阪神」の誤字
            r['venue'] = '阪神'
        old = best.get(r['race_id'])
        if old is None or (not old['winner'] and r['winner']):
            best[r['race_id']] = r
    return [best[k] for k in sorted(best)]


def load_races(path):
    """分析用: 重複を除き、結果が取れなかったレースも除いて返す。"""
    return [r for r in clean_rows(read_csv(path)) if r['winner'] and r['win_odds']]
