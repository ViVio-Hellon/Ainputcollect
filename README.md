# アイカス実績照会 — VER1.0.0

Excel VBA のツール「アイカス実績.xlsm」（Aインプット履歴のキャンセル照会）を、
**Python の標準ライブラリだけ**で動くブラウザーのツールに移したものです。
ラインPCに追加パッケージ（Flask など）を入れずに動きます（Python 3.9 以上）。

| できること | 元の VBA |
| --- | --- |
| 年月を入れて、その月の日次ファイル（Aインプット履歴一覧_YYYYMMDD.xlsx）を取り込む | 取込ボタン（集約・取込みコピー） |
| 区分が `ｷｬﾝｾﾙ` の行の一覧と、選んだ行の詳細30項目を見る | 格納シート・フォーム ALoad のコンボ |
| ロットNOで全部の日から探し、登録・キャンセル・2梱包目以降の行を新しい順に並べる | 摘出ボタン（摘出シート） |
| 一覧・履歴を CSV に保存する（ブラウザーのダウンロードは使わず、決まったフォルダーへ書く） | （なし） |

解析と移植の方針は [docs/VBA解析と移植計画.md](docs/VBA解析と移植計画.md)、
配置・起動・困ったときは [docs/運用手順.md](docs/運用手順.md) にあります。

## VBA と変えたところ（決めたこと）

| # | 内容 |
| --- | --- |
| Q1 | ロット履歴の並びを、登録ごとに**年月日・時分秒の新しい順**にした（VBA は不良BOX1の枚数で並んでいた） |
| Q2 | ロット履歴で 00時台の時刻も `00:03:50` と出す。続き行の年月日・時分秒は空欄（VBA は `350`・`20  .  .  `） |
| Q3 | 年月の入力をやめたら何もしない（VBA は前回の AllReports.xlsx を取り込んでいた） |
| Q5 | **AllReports.xlsx を作らない。** 共有サーバーには書き込まず、日次ファイルを読むだけ |
| Q10 | 値は**元の書式のまま**見せる（VBA では Excel が `00001` を `1` に変えていた）。詳細30項目の `0.0`・`0.000`・ゼロは空欄の決まりはそのまま |
| Q9 | 読めないファイルがあれば取込を止め、ファイル名を出す（VBA と同じく止める。前に取り込んだ月は残す） |
| Q11 | ロットNOが空のときは探さない |
| Q12 | キャンセル一覧に無いロットを入れたら「一覧にありません」と出す（VBA は見出し行が出ていた） |
| — | ロット履歴の A列の見出しを「SEQ」と出す（VBA は空欄） |

Q4（年月の範囲はファイル名の日付で選ぶ）は VBA のまま。202407 は 20240701〜20240731 のファイルで、
記録はおおよそ 06/30 07時〜07/30 07時です。画面の上の帯に実際の期間を出します。

## 起動

| ファイル | 使う場面 |
| --- | --- |
| `Start.vbs` | ふだんの起動。ダブルクリックするとブラウザーに画面が開きます |
| `start.bat` | 起動しないときの診断。原因がコンソールに出ます（`--check` で確認だけ） |
| `stop.bat` | このアプリだけを止めます（戻り値 0 / 1 / 2。業務ツール統合ランチャーが読む） |

- 2回起動しても多重起動せず、開いている画面につながります
- 画面（タブ）を閉じると、しばらくして Python も終わります
- ログ・進捗の記録は `%LOCALAPPDATA%\AinputCollect` に置きます（アプリのフォルダーには書きません）
- 待ち受けは `127.0.0.1` の 8733（使用中なら 8736 まで）。python-web-tools（8713・8723）と重なりません

## 設定

`config/ainput.json`（業務の値。VBA 標準モジュールの定数にあたる）

| キー | 既定 | 意味 |
| --- | --- | --- |
| `source_dir` | `\\Nlmfanago02d\日軽稲沢\Aインプット実績` | 日次ファイルの置き場所（読むだけ） |
| `file_prefix` | `Aインプット履歴一覧_` | ファイル名の頭 |
| `sheet_name` | `Aインプットログ` | 読むシート |
| `cancel_text` | `ｷｬﾝｾﾙ` | 区分（B列）がこれと一致する行をキャンセルとして集める |
| `export_dir` | 空（= ドキュメント\アイカス実績照会） | CSV の保存先 |

`config/app.json` はアプリという入れ物の値（アプリID・表示名・版・ポート・監視レベル）です。

## ファイル構成

```
Start.vbs / start.bat / stop.bat   起動・診断・停止（CP932 + CRLF）
start_app.py      起動の開始点（環境確認 → 多重起動の判定 → 待ち受け → ブラウザー）
launch_guard.py   多重起動の防止・既存インスタンスの判定・版の入れ替え
process_manager.py 安全な停止（正常終了の要求 → 照合してから PID）
server.py         待ち受け（wsgiref ＋ スレッド）と待機画面からの引き継ぎ
loading.html      起動待機画面
app_core/         共通部品（python-web-tools から: app_config・logging_utils・jobs・idle_exit・text_input、新規: web）
app/
  routes/         system（health・alive・shutdown）・api（取込・一覧・履歴・CSV）・pages
  services/       collect（集約）・cancels（格納）・detail（30項目）・lot_history（摘出）・formats・headers・state
  repositories/   xlsx_reader（zipfile + xml.etree）・source_files（共有の読み方）・csv_store
  models/         columns（109列の定義）
  templates/ static/
config/           app.json・ainput.json
docs/             解析と移植計画・運用手順
tools/            VBA との突き合わせ（比較用CSV出力.bas・compare_with_vba.py）
tests/            unittest（試験用の xlsx は tests/_xlsx_factory.py が作る）
```

python-web-tools（梱包資材総合ツール）は Flask と waitress が前提でラインPCでは動かないため、
その上には載せず、標準ライブラリだけで動く部品と決まりごと（起動・停止・進捗・ランチャー連携・
CSV・エラーの形）を持ってきています。Web の待ち受け（`server.py`・`app_core/web.py`）だけは新しく書きました。

## 試験

```bash
# リポジトリの直下で（Python 3.9 以上。追加インストール不要）
python -m unittest discover -s tests -t . -v

# 受け取った実データ（2024/06/30〜08/03 の10ファイル）でも確かめる。実データはリポジトリに入れない
AINPUT_SAMPLE_DIR=/path/to/samples python -m unittest tests.test_real_samples -v
```

- 試験はローカル領域と CSV の保存先を一時フォルダーに替えて動くので、本番の `%LOCALAPPDATA%` を汚しません
- Python 3.9 / 3.11 / 3.13 で通ることを確かめています

## VBA との突き合わせ（検証計画 T7）

1. アイカス実績.xlsm に `tools/比較用CSV出力.bas` を取り込む（VBE の［ファイルのインポート］）
2. VBA でいつもどおり取込（と摘出）をしてから、マクロ「比較用CSV出力」を実行する
   → ブックと同じフォルダに `比較用_格納.csv`・`比較用_摘出.csv` ができる
3. 同じ月を Python で比べる

```bash
python tools/compare_with_vba.py --month 202407 --kakuno 比較用_格納.csv
python tools/compare_with_vba.py --month 202407 --tekishutsu 比較用_摘出.csv --lot H6082A0
```

数値は数値として比べ（Excel が `00001` を `1` に変えた分を吸収）、摘出は並べ替えを直したので行の集まりとして比べます。
VBA が直していなかった表示（00時台の時刻・続き行の日時）は、そろえて比べた件数を出します。

## まだ確かめていないこと

- **キャンセル行を含む実データ**（受け取ったサンプルには `ｷｬﾝｾﾙ` が1行も無い）。いまは同じ形で作った試験用のファイルで確かめています（Q6）
- アイカス実績.xlsm のほかのシート・起動シートのボタン・提供されていないモジュール（Q7）
- VBA の出力（格納・摘出シート）との突き合わせ（比較用の CSV を VBA 側で出して差分0を確かめる。T7）
- Windows の実機での起動・停止（この版は Linux で確かめた）
