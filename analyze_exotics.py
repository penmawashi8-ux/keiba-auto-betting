"""本命が強いレースで、3連単と3連複のどちらが割安かを検証する。

使い方: python3 analyze_exotics.py   (先に fetch_exotics.py を実行)

買い方は「均等払戻」で比べる。1レースの投資額を1とし、どの目が当たっても
払戻が同じになるよう 1/オッズ に比例して配分する。点数の違いや、
大穴1本の的中に結果が左右されにくい。
"""
import csv, glob, gzip, json, math, os
from itertools import combinations, permutations

CACHE = 'cache/exotics'
OUT = 'exotics_summary.csv'
TOPS = (3, 4, 5)   # 相手に選ぶ頭数（単勝人気順）
EV_LEVELS = (0.8, 0.9, 1.0, 1.1)
BANDS = [('1.1倍以下', 1.0, 1.1), ('1.2〜1.3倍', 1.2, 1.3), ('1.4〜1.5倍', 1.4, 1.5),
         ('1.5倍以下 計', 1.0, 1.5), ('2.0〜2.9倍(比較用)', 2.0, 2.9)]


def dutch(tickets, odds, pays):
    """均等払戻で買ったときの回収率(1=100%)。売られていない目は除く。"""
    stake = {t: 1 / odds[t] for t in tickets if t in odds}
    total = sum(stake.values())
    if not total:
        return None
    return sum(stake[t] * pays[t] / 100 for t in stake if t in pays) / total


def analyze_race(d):
    win = {c[0]: o for c, o in d['win']}
    trio = {tuple(c): o for c, o in d['trio']}
    tri = {tuple(c): o for c, o in d['trifecta']}
    pays = {k: {tuple(c): y for c, y in v} for k, v in d['pays'].items()}
    ranked = sorted(win, key=lambda h: (win[h], h))
    fav, others = ranked[0], ranked[1:]
    fuku3 = {tuple(sorted(c)): y for c, y in pays['Fuku3'].items()}
    tan3 = pays['Tan3']
    # 着順は3連単の的中目から求める（同着なら良いほうの着順）
    place = min((c.index(fav) + 1 for c in tan3 if fav in c), default=99)

    row = {'race_id': d['race_id'], 'fav': fav, 'fav_odds': win[fav], 'fav_place': place}

    # 各券種のオッズに織り込まれた「本命の確率」
    s1 = sum(1 / o for o in win.values())
    s3 = sum(1 / o for o in tri.values())
    st = sum(1 / o for o in trio.values())
    row['p1_win'] = 1 / win[fav] / s1
    for i in range(3):
        row[f'p{i+1}_tri'] = sum(1 / o for c, o in tri.items() if c[i] == fav) / s3
    row['p123_trio'] = sum(1 / o for c, o in trio.items() if fav in c) / st

    for k in TOPS:
        opp = others[:k]
        pairs = list(combinations(opp, 2))
        row[f'trio_{k}'] = dutch([tuple(sorted((fav, *p))) for p in pairs], trio, fuku3)
        orders = list(permutations(opp, 2))
        row[f'first_{k}'] = dutch([(fav, a, b) for a, b in orders], tri, tan3)
        row[f'second_{k}'] = dutch([(a, fav, b) for a, b in orders], tri, tan3)
        row[f'third_{k}'] = dutch([(a, b, fav) for a, b in orders], tri, tan3)
        row[f'box_{k}'] = dutch([t for p in pairs for t in permutations((fav, *p))], tri, tan3)
        # 同じ3頭の組を、3連複1点と3連単6点(均等払戻)で買ったときのオッズ比
        ratios = []
        for p in pairs:
            key = tuple(sorted((fav, *p)))
            perms = [tri.get(t) for t in permutations(key)]
            if key in trio and all(perms):
                ratios.append(trio[key] * sum(1 / o for o in perms))
        row[f'ratio_{k}'] = sum(ratios) / len(ratios) if ratios else None
    # 3連単のオッズを「正しい確率」とみなし、期待値が基準以上の3連複だけを買う
    prob = {}
    for c, o in tri.items():
        key = tuple(sorted(c))
        prob[key] = prob.get(key, 0) + 1 / o / s3
    for th in EV_LEVELS:
        picks = [c for c, o in trio.items() if fav in c and o <= 100 and o * prob.get(c, 0) >= th]
        row[f'ev_{th}'] = dutch(picks, trio, fuku3)
        row[f'evn_{th}'] = len(picks)
    return row


def mean_ci(values):
    v = [x for x in values if x is not None]
    n = len(v)
    m = sum(v) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in v) / max(1, n - 1))
    return m, 1.96 * sd / math.sqrt(n), n


def pct(values):
    m, e, _ = mean_ci(values)
    return f'{m*100:6.1f}% ±{e*100:4.1f}'


def report(rows):
    for label, lo, hi in BANDS:
        sub = [r for r in rows if lo - 1e-9 <= r['fav_odds'] <= hi + 1e-9]
        if len(sub) < 2:
            continue
        print(f'\n{"=" * 72}\n1番人気 {label}: {len(sub)}レース\n{"=" * 72}')
        print('[1] 本命の確率: オッズに織り込まれた値と実際（実際÷織込が1未満なら買われすぎ）')
        for name, key, hit in (
                ('単勝  1着', 'p1_win', lambda r: r['fav_place'] == 1),
                ('3連単 1着', 'p1_tri', lambda r: r['fav_place'] == 1),
                ('3連単 2着', 'p2_tri', lambda r: r['fav_place'] == 2),
                ('3連単 3着', 'p3_tri', lambda r: r['fav_place'] == 3),
                ('3連複 3着内', 'p123_trio', lambda r: r['fav_place'] <= 3)):
            imp = mean_ci([r[key] for r in sub])[0]
            act, err, _ = mean_ci([float(hit(r)) for r in sub])
            print(f'  {name:<9} 織込{imp*100:5.1f}%  実際{act*100:5.1f}% ±{err*100:.1f}  '
                  f'実際÷織込={act/imp:.3f} (±{err/imp:.3f})')
        print('[2] 回収率（均等払戻、±は95%誤差）')
        for k in TOPS:
            print(f'  相手: 単勝2〜{k+1}番人気')
            for name, key in (('3連複 本命軸', 'trio'), ('3連単 本命1着固定', 'first'),
                              ('3連単 本命2着固定', 'second'), ('3連単 本命3着固定', 'third'),
                              ('3連単 本命軸マルチ', 'box')):
                print(f'    {name:<12} {pct([r[f"{key}_{k}"] for r in sub])}')
            diff = [r[f'trio_{k}'] - r[f'first_{k}'] for r in sub
                    if r[f'trio_{k}'] is not None and r[f'first_{k}'] is not None]
            print(f'    差(3連複−1着固定) {pct(diff)}')
            print(f'    同じ3頭のオッズ比 3連複÷3連単6点 = '
                  f'{mean_ci([r[f"ratio_{k}"] for r in sub])[0]:.3f}')
        print('[3] 3連単オッズから見て割安な本命軸3連複だけを買う（100倍以下、最終オッズ）')
        for th in EV_LEVELS:
            v = [r[f'ev_{th}'] for r in sub if r[f'ev_{th}'] is not None]
            if len(v) > 1:
                n = sum(r[f'evn_{th}'] for r in sub) / len(v)
                print(f'  推定期待値{th:.1f}以上: {len(v):4d}レース 平均{n:4.1f}点  回収率 {pct(v)}')


def main():
    rows = []
    for path in sorted(glob.glob(f'{CACHE}/*.json.gz')):
        with gzip.open(path, 'rt') as f:
            rows.append(analyze_race(json.load(f)))
    if rows:
        with open(OUT, 'w', newline='', encoding='utf-8-sig') as f:
            w = csv.DictWriter(f, fieldnames=rows[0].keys())
            w.writeheader()
            w.writerows({k: round(v, 4) if isinstance(v, float) else v for k, v in r.items()}
                        for r in rows)
    elif os.path.exists(OUT):   # オッズの生データが無ければ保存済みの集計から再計算
        with open(OUT, encoding='utf-8-sig') as f:
            for r in csv.DictReader(f):
                rows.append({k: (v if k == 'race_id' else float(v) if v else None)
                             for k, v in r.items()})
    print(f'{len(rows)}レース  (理論上の控除後: 単勝80% / 3連複75% / 3連単72.5%)')
    report(rows)


if __name__ == '__main__':
    main()
