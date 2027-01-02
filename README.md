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
| `fetch_odds_all.py` | 馬連・馬単・3連複・3連単の確定オッズを `cache/odds/` に取得（既定は2024年以降、`2022 2023` のように年を指定可、途中再開可） |
| `ticket_scores.py` / `ticket_model.py` | 全券種の買い目ごとの期待値モデル（`--final` で2025〜2026年を採点、結果は `ticket_result.txt`。決めておいた3連複の基準は不合格） |
| `features2.py` / `horse_model2.py` | 実力指数・展開などの特徴量を追加し、1〜3着から学ぶ改良版の勝率モデル |
| `ticket_scores2.py` / `ticket_model2.py` | 改良版の期待値モデル。勝率モデルは対象年より前の年だけで学習。開発結果（2024〜2026年）は `ticket_dev2.txt`、2022〜2023年の採点（`--final`）は `ticket_result2.txt`。決めておいた馬単の基準は不合格（120.0%、95%区間73〜177%、的中18） |
| `test_features.py` | 特徴量に未来の情報が混ざっていないことの確認 |
| `test_web.js` | 購入まわりの安全確認: `node test_web.js` |
| `fetch_horses.py` | 全馬の成績を取得し `horses_<年>.csv.gz` を作る（途中再開可） |
| `paper_train.py` | 自動記録用のモデルを作り `paper_model/` に保存（年に1回） |
| `paper.py` / `test_paper.py` | 賭けずに、発走約5分前のオッズで馬単の買い目を記録し結果と照合する / そのテスト |

## 自動記録（賭けない）
`.github/workflows/paper.yml` が開催日に `paper.py` を動かす。購入も通知もしない。

- `paper/summary.txt`: 途中経過。見るのは基本的にここだけ
- `paper/races/<日付>.csv`: 全レースの記録の成否（取り逃しも残す）
- `paper/bets/<日付>.csv`: 推定期待値1以上の馬単と、その結果
- `paper/results/<日付>.csv.gz`: 全馬の成績（次の開催日の予想に使う）

判定の条件は `paper.py` の冒頭に固定してある。**的中160回に達するまでの数字は途中経過で、合否ではない。**
年が変わったら、その年用のモデルを `paper_train.py` で作り直すまで記録は止まる。
