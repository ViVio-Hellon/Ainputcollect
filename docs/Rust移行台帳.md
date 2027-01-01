# Rust 移行台帳（アイカス実績照会 VER2.6.3 → VER3.0.0）

- 対象: Ainputcollect（app_id `nlm.ainput-collect`）だけ。窓だけのツールで、ブラウザ版は無い。共有の日次ファイルは読むだけ
- 移す前の姿: ブランチ `before-rust`（Python 版 VER2.6.3）。見本を作った道具はコミット `c3a0c80` の `tests/golden/`
- 手本: all-lines-graph-analysis（作り）・python-business-tools-launcher（連携契約 v1）。どちらも読んだだけ

## 1. 機能と移した先

| 機能 | 前（Python） | いま（Rust / 画面） | 確かめ方 |
| --- | --- | --- | --- |
| 期間を選んで取り込む（カレンダー・62日まで・進み具合） | app/services/collect.py, desktop/tab_import.py, calendar_picker.py | core/src/collect.rs, jobs.rs, web/tabs.js, dates.js | 見本・画面 |
| 日次ファイル（xlsx）を読む。書き込み中なら4回まで試す | app/repositories | core/src/xlsx.rs, source_files.rs | 見本 |
| キャンセル一覧・理由付き登録・詳細30項目・空欄ロットの埋め方 | cancels.py, detail.py | cancels.rs, detail.rs | 見本・画面 |
| 端末ごと（件数・絞り込み・分けて CSV） | terminals.py | terminals.rs | 見本・画面 |
| 格納シート（全部）・107列の表 | tab_sheet.py, sheet.py | web/tabs.js, parts.js | 画面 |
| ロット履歴 | lot_history.py | lot_history.rs | 見本・画面 |
| CSV（決めた保存先へ直接書く） | csv_store.py | csv_store.rs | 見本（1バイトも違わない） |
| 印刷の紙（HTML を書いて、ふだんのブラウザーの印刷の窓で刷る） | printing.py | printing.rs | 見本（1バイトも違わない） |
| 設定（4つの置き場所） | places.py, user_settings.py | places.rs, config.rs | 見本・画面・引き継ぎ |
| 端末IDマスタ | terminal_master.py | master.rs | 見本・画面・引き継ぎ |
| ログ・なぜなぜシート・ログの CSV | event_log.py, event_rules.py, ops.py | event_log.rs, event_rules.rs, ops.rs | 見本・画面・引き継ぎ |
| 起動・停止・多重起動 | start_app.py, launch_guard.py, process_manager.py, control.py | launch.rs, instance.rs, control.rs, legacy.rs, src-tauri/src/main.rs | 契約の確認 |
| VBA の結果との比較 | tools/compare_with_vba.py | compare.rs（`AinputCollect.exe --compare-vba`） | 前の道具と同じ入力で結果を突き合わせた（6通り） |

## 2. データ（置き場所も形も変えていない）

| もの | 場所 |
| --- | --- |
| 日次ファイル（読むだけ） | `config/ainput.json` の `source_dir` |
| この端末の設定 | `%LOCALAPPDATA%\AinputCollect\settings.json` |
| 端末IDマスタ | 「設定」で決めた場所の `端末IDマスタ.csv`（既定はアプリの `config`） |
| ログ・なぜなぜ | `<ログの置き場所>\AinputCollect\*.jsonl` |
| 取込の記録・前回の起動 | `%LOCALAPPDATA%\AinputCollect\cache\jobs.json`・`runtime\前回の起動.json` |
| CSV・印刷の紙 | `ドキュメント\アイカス実績照会`（CSV は「設定」で変えられる） |

DB は無い。ブラウザーの localStorage に残している値も無い。
新しくできるのは、窓の部品（WebView2）の作業用 `%LOCALAPPDATA%\jp.ainput-collect.desktop` と、契約の `runtime\state.json` など。

## 3. 外とのつながり

共有フォルダー（日次ファイルは読むだけ。設定でログ・CSV・マスタを向けたときだけそこへ書く）／ふだんのブラウザー（印刷の紙を開く）／
エクスプローラー（フォルダーを開く）／業務ツール統合ランチャー（連携契約 v1）。通信はしない（ポートを開かない）。

## 4. 見本との突き合わせ

- 答え・ファイル: 1833件。Python 版に同じ入力を渡した答え（取込・一覧・CSV・紙・ログ・マスタ・日付）と全件一致（`core/tests/golden.rs`）。
  コミット `c3a0c80` の題の「1838件」は書き間違い
- 日付・文字の計算（画面側）: 54件一致（`web/test/dates.mjs`）
- 窓: Python 版の窓を45場面動かして控えた言葉・ボタンの使える/使えない・表の中身・知らせと一致（`web/test/ui.mjs`）
- Windows の Actions（本物の exe）: 見本との一致・標準出力・Start.vbs と ×・ポートを開かない・連携契約 v1・45場面の操作・
  前の版からの引き継ぎ（前の版が動いている間の起動と停止、Python の無い PATH での起動、前の版のファイルを変えないこと）
- Windows で流して見つけ、直したもの: 埋め込むひな形の改行（CRLF になり紙の中身が変わっていた）・ドライブ名の無い場所の扱い（6章）
- 窓の中へつなぐ口は、試験のあいだだけ Actions の PC のレジストリで開く。製品は開かない
- 見本は作り物のデータだけ。実データ・作業者名は入れていない

## 5. 自分で決めたこと

| 決めたこと | 理由 |
| --- | --- |
| 版は 3.0.0。exe は `AinputCollect.exe`、`config` は exe の隣 | ローカル領域・ログのツール名と同じ名前 |
| 取込中・未保存で止めなかったときの戻り値を 2 → **3** | 連携契約 v1 のとおり |
| 端末IDマスタの直しかけ・なぜなぜの書きかけも「未保存」とし、`--stop` は 3 | 契約のとおり。開いただけでは数えない |
| `--browser` は受けず、契約の `error`（config_error）を返す | 窓だけのツール |
| contract_check は `-Modes desktop`・`-Strict` なし。「確かめていない」が「別モードの起動」1件だけであることを試験の側で確かめる | モードが1つのツールは必ず1件残るため |
| 前の版が動いていたら新しい窓は始めず、前の版の窓を前に出す。`--stop` は前の版も止める | 同じデータの持ち主を2つにしない |
| Microsoft Store 版の Python で使っていた端末は、設定とログを一度だけ写す（ある物は上書きしない・元は消さない） | Windows が書き込み先を別の場所へ移していて、exe からは見えないため。手本と同じやり方 |
| 前の版の `pycache`・細かい記録（`ainput_*.log`）は消さない・写さない | 既存のデータを消さない |
| 別の窓だった「格納シートと同じ表」「なぜなぜシート」は、窓の中の動かせる小窓 | 窓は1つにした（ほかの場所を押すとき、小窓を開いたままにできるのは同じ） |
| 「コードの場所」「例外」「トレースバック」には Rust 側の場所とエラーの文が入る | Python の中身は無くなったため |
| 前にあった `config/app.json` は無くし、値を中へ入れた | 現場で変える値ではない（ログのツール名は `AinputCollect` のまま） |
| Windows の試験は、手で起動するかコミットの題に `[windows]` があるときだけ | 非公開リポジトリの利用枠 |

## 6. Python 版の誤りと思う点

- 「設定」で、ドライブ名の無い場所（`\データ` など）も使える場所として受け付ける。どのドライブかが起動のしかたで変わるので、断るほうがよいと思う。
  いまの動き（Python 3.12 まで）に合わせて受け付けたままにした（Python 3.13 からは断る。標準の判定が変わったため）

ほかはなし（違いが出て、見本のほうを変えたものは無い）。

## 7. 実機待ち

1. ラインPC に WebView2 ランタイムがあるか（Windows 11 と、更新している Windows 10 には入っている。無ければ窓が出ず、その旨の知らせが出る）
2. 実データ（2024/07・2026/10 の日次ファイル）での取込と、VBA との比較（手順は docs/運用手順.md 9章）
3. 共有フォルダー `\\Nlmfanago02d\…` の読み取りと、書き込み中（毎朝 07:13〜07:18 ごろ）の動き
4. プリンターでの印刷（100% で端が切れないか）
5. 共有フォルダーから exe を起動したときの Windows の警告（SmartScreen）の有無
6. 統合ランチャーからの起動・状態・停止（ランチャー側の登録は、このリポジトリの外）
