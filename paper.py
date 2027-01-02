"""お金を賭けずに、締切前のオッズで馬単の買い目を記録し、結果と照合する。

  python3 paper.py check     今日の開催と未照合の日があるか（GitHub Actions用）
  python3 paper.py run       開催日に待機し、各レースの発走5分前に記録する
  python3 paper.py settle    終わった日の結果を取得し、paper/summary.txt を作る

購入は一切しない。記録は paper/bets（期待値1以上の馬単）と paper/races（全レースの記録の成否）。

記録を始める前に決めた判定（結果を見て変えないこと）:
  対象: 記録時点の推定期待値が1.1以上の馬単すべて。配分は記録時点のオッズの逆数に比例（均等払戻）。
        払戻は実際の確定払戻金で計算する。記録後に取消・除外が出た買い目は返還とし、集計から除く。
  時期: 対象の的中が160回に達した時点で一度だけ判定する。それまでの数字は途中経過で、合否ではない。
  合格: 開催日単位のブートストラップ95%区間の下限が100%を超えること。
モデルは paper_model/（その年より前のデータだけで学習）。年の途中では学習し直さない。
"""
import csv
import datetime as dt
import glob
import gzip
import json
import os
import subprocess
import sys
import time

import netkeiba as N
from fetch_horses import wait_turn

JST = dt.timezone(dt.timedelta(hours=9))
LEAD, GIVE_UP = 300, 60             # 発走の何秒前に記録を始め、何秒前に諦めるか
MAX_AGE = 300                       # これより古いオッズは使わない（秒）
JOB_LIMIT = 340 * 60                # Actionsの上限6時間より前に次の実行へ引き継ぐ
MORNING = (6, 50)                   # 早く起動した実行はこの時刻に引き継ぐ（ここからなら昼休みまで届く）
EVENING = (18, 0)                   # この時刻以降に起動した実行は、翌日の開催を待つ
RECORD_EV, MAIN_EV, GOAL_HITS = 1.0, 1.1, 160
TYPES = {'win': 1, 'quinella': 4, 'exacta': 6, 'trio': 7, 'trifecta': 8}
RACE_COLS = ['race_id', 'start', 'recorded_at', 'odds_time', 'status', 'runners', 'bets', 'main_bets']
BET_COLS = ['race_id', 'start', 'recorded_at', 'combo', 'odds', 'prob', 'ev', 'result', 'final_odds', 'payout']


def now():
    return dt.datetime.now(JST)


def read(path):
    if not os.path.exists(path):
        return []
    with open(path, newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def write(path, rows, cols):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.tmp', 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    os.replace(path + '.tmp', path)


def page(url):
    wait_turn()
    return N.decode(N.get(url, retries=1).content)


def race_list(day):
    wait_turn()
    return N.parse_race_list(N.decode(N.get(f'{N.BASE}/top/race_list_sub.html?kaisai_date={day}').content))


# ---- 予想 ----

class Model:
    """day より前の成績だけを集計し、当日のレースの買い目を計算する。"""
    def __init__(self, day):
        import lightgbm as lgb
        import features as F
        import features2 as G
        self.meta = json.load(open('paper_model/meta.json', encoding='utf-8'))
        if self.meta['year'] != int(day[:4]):
            raise SystemExit(f'{day[:4]}年用のモデルがありません（paper_train.py で作成してください）')
        self.trees = []
        for i in (0, 1):
            with gzip.open(f'paper_model/win{i}.txt.gz', 'rt') as f:
                self.trees.append(lgb.Booster(model_str=f.read()))
        raw = F.load(extra=sorted(glob.glob('paper/results/*.csv.gz')), before=day)
        self.last_day = raw['date'].max()
        raw['spd'] = F.speed(raw)
        self.state, self.state2 = F.new_state(), G.new_state()
        d, feats = F.rows(raw, self.state)
        G.add(raw, d[['race_id', 'num']], self.state2)

    def scores(self, card, info, race_id, day, win):
        """(馬番, 単勝の市場確率, 勝率補正値, 特徴量)"""
        import pandas as pd
        import features as F
        import features2 as G
        rows = [{'race_id': race_id, 'date': day, **{k: info[k] for k in ('surface', 'distance', 'going', 'race_class')},
                 **h, 'time': '', 'popular': '', 'last3f': '', 'passage': '', 'place_pay': '',
                 'odds': win.get((int(h['num']),), '')} for h in card]
        raw = F.prepare(pd.DataFrame(rows))
        if raw['odds'].isna().any():
            raise ValueError('単勝オッズの無い馬がいます')
        m, _ = G.add(raw, F.finish(*F.rows(raw, self.state, update=False), live=True), self.state2, update=False)
        x = m[self.meta['columns']]
        return [int(v) for v in m['num']], m['market'].values, sum(t.predict(x) for t in self.trees) / 2, m

    def bets(self, card, info, race_id, day, odds):
        import numpy as np
        import ticket_model as T
        import ticket_model2 as T2
        nums, market, s, _ = self.scores(card, info, race_id, day, odds['win'])
        if len(nums) < 5:
            raise ValueError('5頭未満は対象外')
        o = {k: [[*c, v] for c, v in odds[k].items()] for k in T.KINDS}
        (a, b), X, price = T.inputs(nums, market, s, o)['exacta']
        z = X[:, T2.COLS] @ np.array(self.meta['exacta_weights'])
        p = np.exp(z - z.max())
        p /= p.sum()
        out = [{'combo': f'{nums[i]}-{nums[j]}', 'odds': float(v), 'prob': float(q), 'ev': float(q * v)}
               for i, j, q, v in zip(a, b, p, price)]
        return sorted((x for x in out if x['ev'] >= RECORD_EV), key=lambda x: -x['ev'])


def live_odds(race_id):
    """発売中の全券種のオッズと、そのうち一番古い更新時刻。"""
    out, times = {}, []
    for name, t in TYPES.items():
        wait_turn()
        status, at, o = N.odds_page(race_id, t, retries=1)
        if status != 'middle' or not o:
            raise ValueError(f'発売中のオッズがありません({name}: {status})')
        out[name] = o
        times.append(dt.datetime.strptime(at, '%Y-%m-%d %H:%M:%S').replace(tzinfo=JST))
    age = (now() - min(times)).total_seconds()
    if age > MAX_AGE:
        raise ValueError(f'オッズが古い({age:.0f}秒前)')
    return out, min(times)


def record(model, race, day):
    """1レースを記録する。(レースの行, 買い目の行) か、発走が遅れていれば新しい発走時刻を返す。"""
    rid = race['race_id']
    html = page(f'{N.BASE}/race/shutuba.html?race_id={rid}')
    info = N.parse_race_info(html)
    if info['start'] and info['start'] > race['start']:
        return info['start']
    card = [h for h in N.parse_card(html) if not h['rank']]
    if not card:
        raise ValueError('出馬表を読めません')
    odds, at = live_odds(rid)
    bets = model.bets(card, info, rid, day, odds)
    stamp, start = now().strftime('%H:%M:%S'), '%02d:%02d' % race['start']
    rows = [{'race_id': rid, 'start': start, 'recorded_at': stamp, **b, 'odds': f"{b['odds']:.1f}",
             'prob': f"{b['prob']:.6f}", 'ev': f"{b['ev']:.4f}"} for b in bets]
    return ({'race_id': rid, 'start': start, 'recorded_at': stamp, 'odds_time': at.strftime('%H:%M:%S'),
             'status': 'ok', 'runners': len(card), 'bets': len(bets),
             'main_bets': sum(b['ev'] >= MAIN_EV for b in bets)}, rows)


# ---- 当日の進行 ----

def at(day, hm):
    return dt.datetime.strptime(day, '%Y%m%d').replace(hour=hm[0], minute=hm[1], tzinfo=JST)


def end_time(started, day, starts):
    """この実行をいつ終えるか。全レースに届かなければ、届く範囲で一番長い空き時間の初めに引き継ぐ。"""
    limit = started + dt.timedelta(seconds=JOB_LIMIT)
    finish = starts[-1] + dt.timedelta(minutes=25)
    if finish <= limit:
        return finish, False
    morning = at(day, MORNING)
    if started < morning:
        return min(limit, morning), True
    gaps = [(b - a, a) for a, b in zip(starts, starts[1:])
            if a >= started and a + dt.timedelta(minutes=1) <= limit]
    # 夕方まで届くように、後半だけを候補にする
    late = [g for g in gaps if finish - g[1] <= dt.timedelta(seconds=JOB_LIMIT)]
    return (max(late or gaps)[1] + dt.timedelta(seconds=30), True) if gaps else (limit, True)


def push(message):
    """paper/ の変更だけをコミットして送る。Actionsの外では何もしない。"""
    if not os.environ.get('GITHUB_ACTIONS'):
        return
    git = lambda *a: subprocess.run(['git', *a], check=True)
    git('add', 'paper')
    if subprocess.run(['git', 'diff', '--staged', '--quiet']).returncode == 0:
        pass                            # 新しい変更は無いが、前回送れなかったコミットが残っていれば送る
    else:
        git('commit', '-qm', message)
    for i in range(5):
        try:
            git('pull', '-q', '--rebase', 'origin', 'main')
            git('push', '-q', 'origin', 'HEAD:main')
            return
        except subprocess.CalledProcessError:
            subprocess.run(['git', 'rebase', '--abort'], stderr=subprocess.DEVNULL)
            time.sleep(3 + 5 * i)
    print('送信できませんでした。次の機会に再試行します', flush=True)


def handoff():
    if os.environ.get('GITHUB_ACTIONS'):
        subprocess.run(['gh', 'workflow', 'run', 'paper.yml', '--ref', 'main'], check=True)
    print('次の実行へ引き継ぎます', flush=True)


def target(t):
    """(記録する開催日, そのレース)。今日の残りが無く EVENING を過ぎていれば、明日の開催を待つ。

    GitHubの定期実行は3〜6時間、ひどい日は半日以上遅れる。前日の夜から待てば、
    その間に一度でも起動した時点で翌日の全レースに届く。
    """
    days = [t] + ([t + dt.timedelta(days=1)] if (t.hour, t.minute) >= EVENING else [])
    for d in days:
        day = d.strftime('%Y%m%d')
        races = [r for r in race_list(day) if not r['jump']]
        done = {r['race_id'] for r in read(f'paper/races/{day}.csv')}
        if races and t < at(day, races[-1]['start']) and any(r['race_id'] not in done for r in races):
            return day, races
    return None, []


def run():
    started = now()
    day, races = target(started)
    settle(day or started.strftime('%Y%m%d'))
    if not day:
        print('記録するレースはありません')
        return
    stop, more = end_time(started, day, [at(day, r['start']) for r in races])
    print(f'{day} {len(races)}レース 終了予定{stop:%H:%M} 引き継ぎ{more}', flush=True)
    rpath, bpath = f'paper/races/{day}.csv', f'paper/bets/{day}.csv'
    done, bets = read(rpath), read(bpath)
    todo = [r for r in races if r['race_id'] not in {d['race_id'] for d in done}]
    if todo and at(day, MORNING) < stop:
        model = Model(day)
        print(f'準備完了（成績は{model.last_day}まで）', flush=True)
        sent = now()
        while todo:
            race = min(todo, key=lambda r: (r['start'], r['race_id']))
            start = at(day, race['start'])
            wake = start - dt.timedelta(seconds=LEAD)
            if more and start > stop:
                break
            if (wake - now()).total_seconds() > 180 and (now() - sent).total_seconds() > 2700:
                push(f'paper {day}')
                sent = now()
            time.sleep(max(0, (wake - now()).total_seconds()))
            error, got, tries = '間に合わず', None, 0
            while got is None and tries < 4 and (start - now()).total_seconds() > GIVE_UP:
                tries += 1
                try:
                    got = record(model, race, day)
                except Exception as e:
                    error = f'{type(e).__name__}: {e}'[:200].replace('\n', ' ')
                    print(race['race_id'], error, flush=True)
                    time.sleep(40)
            if isinstance(got, tuple) and isinstance(got[0], int):      # 発走時刻が遅くなった
                race['start'] = got
                continue
            todo.remove(race)
            row, rows = got or ({'race_id': race['race_id'], 'start': '%02d:%02d' % race['start'],
                                 'recorded_at': now().strftime('%H:%M:%S'), 'status': error}, [])
            done.append(row)
            bets += rows
            write(rpath, done, RACE_COLS)
            write(bpath, bets, BET_COLS)
            print(row, flush=True)
        push(f'paper {day}')
    time.sleep(max(0, (stop - now()).total_seconds()))
    if more:
        handoff()
    else:
        settle((now() + dt.timedelta(days=1)).strftime('%Y%m%d'))


# ---- 結果の照合 ----

def days_to_settle(before):
    """結果をまだ取得していない日。成績データの続きから before の前日まで。"""
    have = [os.path.basename(f)[:8] for f in glob.glob('paper/results/*.csv.gz')]
    last = json.load(open('paper_model/meta.json', encoding='utf-8'))['history_until']
    empty = set(json.load(open('paper/no_race_days.json'))) if os.path.exists('paper/no_race_days.json') else set()
    d, end, out = dt.datetime.strptime(last, '%Y%m%d'), dt.datetime.strptime(before, '%Y%m%d'), []
    while (d := d + dt.timedelta(days=1)) < end:
        s = d.strftime('%Y%m%d')
        if s not in have and s not in empty:
            out.append(s)
    return out, empty


def settle_bet(b, ranks, pays, final):
    a, c = (int(x) for x in b['combo'].split('-'))
    if {ranks.get(a), ranks.get(c)} & {'取消', '除外', None}:
        b['result'], b['payout'] = 'refund', ''
    else:
        b['payout'] = pays.get((a, c), 0)
        b['result'] = 'hit' if b['payout'] else 'miss'
    b['final_odds'] = final.get((a, c), '')
    return b


def settle_day(day):
    """その日の全レースの成績を保存し、買い目に結果を書き込む。開催が無ければ False。"""
    from fetch_horses import rows_of
    races = race_list(day)
    if not races:
        return False
    bets, rows = read(f'paper/bets/{day}.csv'), []
    for race in races:
        rid = race['race_id']
        html = page(f'{N.BASE}/race/result.html?race_id={rid}')
        horses, pays = N.parse_horses(html), N.parse_result(html)
        if not horses or not any(h['rank'] == '1' for h in horses) or 'Umatan' not in pays:
            age = (now() - at(day, (0, 0))).days
            if age >= 4:                # 数日たっても結果が無ければ、行われなかったレースとみなす
                print(f'{rid}: 結果なし（中止とみなす）', flush=True)
                for b in bets:
                    if b['race_id'] == rid:
                        b['result'] = 'refund'
                continue
            raise ValueError(f'{rid}: 結果がまだ読めません')
        rows += rows_of(rid, day, N.parse_race_info(html), horses, pays)
        mine = [b for b in bets if b['race_id'] == rid]
        if mine:
            wait_turn()
            status, _, final = N.odds_page(rid, 6, retries=1)
            if status != 'result':
                raise ValueError(f'{rid}: 確定オッズがまだありません({status})')
            ranks = {int(h['num']): h['rank'] for h in horses}
            for b in mine:
                settle_bet(b, ranks, pays['Umatan'], final)
    if bets:
        write(f'paper/bets/{day}.csv', bets, BET_COLS)
    if rows:
        os.makedirs('paper/results', exist_ok=True)
        tmp = f'paper/results/{day}.tmp'
        with gzip.open(tmp, 'wt', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, fieldnames=rows[0].keys())
            w.writeheader()
            w.writerows(rows)
        os.replace(tmp, f'paper/results/{day}.csv.gz')
    return bool(rows)


def settle(before):
    days, empty = days_to_settle(before)
    for day in days:
        try:
            if not settle_day(day):
                empty.add(day)
                os.makedirs('paper', exist_ok=True)
                json.dump(sorted(empty), open('paper/no_race_days.json', 'w'))
            print(f'照合 {day}', flush=True)
        except Exception as e:          # 次の実行でやり直す
            print(f'照合できず {day}: {e}', flush=True)
    if days:
        os.makedirs('paper', exist_ok=True)
        open('paper/summary.txt', 'w', encoding='utf-8').write(summary() + '\n')
        push(f'paper settle {before}')


def roi(bets, dutch):
    """(回収率, 下限, 上限)。開催日単位の復元抽出。"""
    import numpy as np
    days = sorted({b['day'] for b in bets})
    st, back = np.zeros(len(days)), np.zeros(len(days))
    for b in bets:
        i, s = days.index(b['day']), 1 / float(b['odds']) if dutch else 1
        st[i] += s
        back[i] += s * float(b['payout']) / 100
    k = np.random.default_rng(0).integers(0, len(days), (5000, len(days)))
    lo, hi = np.percentile(back[k].sum(1) / st[k].sum(1), [2.5, 97.5])
    return back.sum() / st.sum(), lo, hi


def summary():
    import numpy as np
    bets = [{**b, 'day': os.path.basename(f)[:8]} for f in sorted(glob.glob('paper/bets/*.csv')) for b in read(f)]
    races = [r for f in sorted(glob.glob('paper/races/*.csv')) for r in read(f)]
    ok = [r for r in races if r['status'] == 'ok']
    out = [f'記録できたレース {len(ok)} / {len(races)}',
           '（賭けていない記録。オッズは発走約5分前、払戻は確定払戻金）']
    done = [b for b in bets if b['result'] in ('hit', 'miss')]
    for name, t in ((f'期待値{MAIN_EV}以上（判定対象）', MAIN_EV), (f'期待値{RECORD_EV:g}以上（参考）', RECORD_EV)):
        x = [b for b in done if float(b['ev']) >= t]
        hits = sum(b['result'] == 'hit' for b in x)
        out += ['', f'■馬単 {name}: {len(x)}点 的中{hits}']
        if not x:
            continue
        for label, dutch in (('均等払戻の配分', True), ('全部同じ金額', False)):
            v = roi(x, dutch)
            out.append(f'  回収率（{label}） {v[0]:.1%} [{v[1]:.0%}〜{v[2]:.0%}]')
        f = [b for b in x if b['final_odds']]
        if f:
            w = np.array([1 / float(b['odds']) for b in f])
            fin = np.array([float(b['final_odds']) for b in f])
            q = np.array([float(b['prob']) for b in f])
            out.append(f'  確定オッズ÷記録時オッズの中央値 {np.median(fin * w):.3f}')
            out.append(f'  推定期待値（配分で加重） 記録時 {(w * q / w).sum() / w.sum():.3f} → 確定オッズ {(w * q * fin).sum() / w.sum():.3f}')
        if t == MAIN_EV:
            out.append(f'  判定まで的中あと{GOAL_HITS - hits}回（それまでの数字は途中経過）' if hits < GOAL_HITS
                       else '  的中160回に到達。到達した日までの記録で一度だけ判定する')
    return '\n'.join(out)


def check():
    """Actionsで重い準備をする前に、することがあるかだけを調べる。"""
    today = now().strftime('%Y%m%d')
    day, races = target(now())
    unsettled = [f for f in glob.glob('paper/races/*.csv')
                 if os.path.basename(f)[:8] < today and not os.path.exists(f'paper/results/{os.path.basename(f)[:8]}.csv.gz')]
    work = bool(day or unsettled)
    print(f'記録する開催日 {day} {len(races)}レース 未照合{len(unsettled)}日 作業{work}')
    if os.environ.get('GITHUB_OUTPUT'):
        open(os.environ['GITHUB_OUTPUT'], 'a').write(f'work={str(work).lower()}\n')


if __name__ == '__main__':
    {'check': check, 'run': run, 'settle': lambda: settle(now().strftime('%Y%m%d'))}[sys.argv[1]]()
