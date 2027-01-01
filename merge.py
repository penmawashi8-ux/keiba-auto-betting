import glob, os, re, sys

from racedata import clean_rows, read_csv, write_csv


def find_files(mode):
    if mode == 'enriched':
        return sorted(glob.glob('backtest_20*_enriched.csv'))
    # 'backtest_20*.csv' だと _enriched.csv まで拾うので年だけの名前に限定する
    files = sorted(f for f in glob.glob('backtest_20*.csv')
                   if re.fullmatch(r'backtest_\d{4}\.csv', f))
    # 2025年だけは backtest_result.csv という名前で保存されている
    if 'backtest_2025.csv' not in files and os.path.exists('backtest_result.csv'):
        files.append('backtest_result.csv')
    return files


def merge(mode):
    out = 'backtest_all_enriched.csv' if mode == 'enriched' else 'backtest_all.csv'
    rows = []
    for f in find_files(mode):
        file_rows = read_csv(f)
        rows.extend(file_rows)
        print(f'  {f}: {len(file_rows)} rows')
    if not rows:
        print('no data')
        sys.exit(1)
    merged = clean_rows(rows)
    write_csv(out, merged)
    print(f'merged: {len(rows)} rows -> {len(merged)} races -> {out}')


if __name__ == '__main__':
    merge(sys.argv[1] if len(sys.argv) > 1 else 'raw')
