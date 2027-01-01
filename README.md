# keiba-auto-betting
競馬馬券自動購入アプリ - iPhone Safari対応

## バックテスト
| ファイル | 役割 |
|---|---|
| `netkeiba.py` | netkeibaの取得・解析（全スクリプト共通） |
| `backtest.py` / `enrich.py` / `merge.py` | 単勝の成績を取得 / 条件を付与 / 年別を統合 |
| `racedata.py` | CSVの読み書き。分析は必ず `load_races` で重複を除いて読む |
| `analyze*.py` | 単勝1番人気の条件別集計 |
| `check_conditions.py` | `notify.py` の通知条件を年別に検証 |
| `fetch_exotics.py` / `analyze_exotics.py` | 3連複・3連単の取得 / 比較（結果は `exotics_result.txt`） |
| `test_data.py` | データと解析のテスト: `python3 -m unittest test_data` |
| `ev_model.py` | 3連複の的中確率と期待値の計算を、調整用と採点用に年を分けて検証（結果は `ev_result.txt`） |
| `features.py` | 発走前にわかる特徴量を作る（馬体重・馬場は当日発表の値） |
| `horse_model.py` | 単勝オッズを補正する勝率モデル。`--final` の結果は `horse_result.txt`（要 numpy, scipy, pandas, lightgbm） |
| `trio_model.py` | 勝率モデルを3連複に使えるかの検証。結果は `trio_result.txt` |
| `rule_search.py` | 本命のオッズ帯×買い目の人気の総当たり。結果は `rule_result.txt` |
| `fetch_odds_all.py` | 2024年以降の全券種の確定オッズを `cache/odds/` に取得（途中再開可） |
| `ticket_scores.py` / `ticket_model.py` | 全券種の買い目ごとの期待値モデル（`--final` で2025〜2026年を採点、結果は `ticket_result.txt`。決めておいた3連複の基準は不合格） |
| `test_features.py` | 特徴量に未来の情報が混ざっていないことの確認 |
| `test_web.js` | 購入まわりの安全確認: `node test_web.js` |
| `fetch_horses.py` | 全馬の成績を取得し `horses_<年>.csv.gz` を作る（途中再開可） |
