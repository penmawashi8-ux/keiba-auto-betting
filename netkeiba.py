"""netkeibaの取得と解析の共通処理"""
import re, threading, time, unicodedata

import requests

BASE = 'https://race.netkeiba.com'
# スマホのUser-Agentだと別構造のsp版へ転送されるため、PC版を指定する
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36',
    'Referer': BASE + '/',
}
VENUE_MAP = {
    '01': '札幌', '02': '函館', '03': '福島', '04': '新潟', '05': '東京',
    '06': '中山', '07': '中京', '08': '京都', '09': '阪神', '10': '小倉',
}
# 2019年5月までの旧クラス名も現在の区分にそろえる
CLASS_KEYWORDS = [
    ('新馬', '新馬'), ('未勝利', '未勝利'),
    ('1勝クラス', '1勝'), ('2勝クラス', '2勝'), ('3勝クラス', '3勝'),
    ('1600万下', '3勝'), ('1000万下', '2勝'), ('500万下', '1勝'),
    ('オープン', 'OP'),
]
_local = threading.local()


def get(url, retries=3):
    if not hasattr(_local, 'session'):
        _local.session = requests.Session()
        _local.session.headers.update(HEADERS)
    for i in range(retries):
        try:
            r = _local.session.get(url, timeout=20)
            r.raise_for_status()
            return r
        except requests.RequestException:
            if i == retries - 1:
                raise
            time.sleep(1 + 2 * i)


def decode(body):
    """以前はEUC-JP、現在はUTF-8。どちらでも読めるようにする。"""
    try:
        return body.decode('utf-8')
    except UnicodeDecodeError:
        return body.decode('euc-jp', errors='replace')


def race_ids_on(yyyymmdd):
    """その日に開催されるレースだけを返す（race_list.html は前後の日も含む）。"""
    html = decode(get(f'{BASE}/top/race_list_sub.html?kaisai_date={yyyymmdd}').content)
    return sorted({i for i in re.findall(r'race_id=(\d{12})', html) if i[:4] == yyyymmdd[:4]})


def _text(html):
    html = re.sub(r'<!--.*?-->', '', html, flags=re.DOTALL)
    return unicodedata.normalize('NFKC', re.sub(r'<[^>]+>', ' ', html))


def parse_race_info(html):
    info = {'surface': '', 'distance': 0, 'race_class': '', 'start': None, 'going': ''}
    m = re.search(r'class="RaceData01">(.*?)</div>', html, re.DOTALL)
    if m:
        text = _text(m.group(1))
        c = re.search(r'(芝|ダ|障)[^\d]*(\d{3,4})m', text)
        if c:
            info['surface'] = {'芝': '芝', 'ダ': 'ダート', '障': '障害'}[c.group(1)]
            info['distance'] = int(c.group(2))
        g = re.search(r'不良|稍重|稍|不|良|重', text.split('m', 1)[-1])
        if g:
            info['going'] = {'稍重': '稍', '不良': '不'}.get(g.group(), g.group())
        t = re.search(r'(\d{1,2}):(\d{2})\s*発走', text)
        if t:
            info['start'] = (int(t.group(1)), int(t.group(2)))
    m = re.search(r'class="RaceData02">(.*?)</div>', html, re.DOTALL)
    if m:
        text = _text(m.group(1)).replace(',', '')
        info['race_class'] = next((label for kw, label in CLASS_KEYWORDS if kw in text), '')
    return info


def parse_result(html):
    """単勝・複勝・3連複・3連単の払戻（100円あたり）。同着で的中が複数ある場合はすべて返す。"""
    pays = {}
    for name, size in (('Tansho', 1), ('Fukusho', 1), ('Fuku3', 3), ('Tan3', 3)):
        m = re.search(rf'<tr class="{name}">(.*?)</tr>', html, re.DOTALL)
        if not m:
            continue
        result, _, rest = m.group(1).partition('class="Payout"')
        nums = [int(n) for n in re.findall(r'<span>(\d+)</span>', result)]
        yen = [int(v.replace(',', '')) for v in
               re.findall(r'([\d,]+)円', rest.partition('</td>')[0])]
        combos = [tuple(nums[i:i + size]) for i in range(0, len(nums), size)]
        if yen and len(combos) == len(yen):
            pays[name] = dict(zip(combos, yen))
    return pays


def parse_horses(html):
    """結果ページの全馬の成績。取消・除外・中止の馬は rank が数字にならない。"""
    def find(pattern, text):
        m = re.search(pattern, text, re.DOTALL)
        return unicodedata.normalize('NFKC', m.group(1)).strip() if m else ''
    out = []
    for row in re.findall(r'<tr[^>]*HorseList[^>]*>.*?</tr>', html, re.DOTALL):
        if 'JockeyWeight' not in row:   # 同じページにある別表の行
            continue
        weight = re.search(r'<td class="Weight">\s*(\d+)?\s*(?:<small>\(([^)]*)\))?', row)
        out.append({
            'rank': find(r'<div class="Rank[^"]*">(.*?)</div>', row),
            'waku': find(r'<td class="Num Waku(\d)', row),
            'num': find(r'<td class="Num Txt_C">\s*<div>(\d+)</div>', row),
            'horse_id': find(r'/horse/(\w+)', row),
            'sex_age': find(r'<span class="Lgt_Txt Txt_C">(.*?)</span>', row),
            'carried': find(r'<span class="JockeyWeight">(.*?)</span>', row),
            'jockey_id': find(r'/jockey/(?:result/recent/)?(\w+)', row),
            'trainer_id': find(r'/trainer/(?:result/recent/)?(\w+)', row),
            'time': find(r'<span class="RaceTime">(.*?)</span>', row),
            'popular': find(r'<span class="OddsPeople">(.*?)</span>', row),
            'odds': find(r'<td class="Odds Txt_R">\s*<span[^>]*>(.*?)</span>', row),
            'last3f': find(r'<td class="Time[^"]*">\s*([\d.]+)\s*</td>', row),
            'passage': find(r'<td class="PassageRate">(.*?)</td>', row),
            'weight': (weight and weight.group(1)) or '',
            'weight_diff': (weight and weight.group(2)) or '',
        })
    return out


def race_result(race_id):
    return parse_result(decode(get(f'{BASE}/race/result.html?race_id={race_id}').content))


def race_info(race_id):
    return parse_race_info(decode(get(f'{BASE}/race/shutuba.html?race_id={race_id}').content))


def odds(race_id, bet_type):
    """bet_type: 1=単勝 7=3連複 8=3連単。{馬番のtuple: オッズ}"""
    data = get(f'{BASE}/api/api_get_jra_odds.html?race_id={race_id}'
               f'&type={bet_type}&action=update').json().get('data')
    if not isinstance(data, dict):
        return {}
    raw = (data.get('odds') or {}).get(str(bet_type)) or {}
    out = {}
    for k, v in raw.items():
        try:
            x = float(v[0].replace(',', ''))
        except (ValueError, IndexError):
            continue
        if x > 0:  # 取消馬は0や負の値
            out[tuple(int(k[i:i + 2]) for i in range(0, len(k), 2))] = x
    return out
