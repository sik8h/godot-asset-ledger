# godot-asset-ledger

[English](https://github.com/sik8h/godot-asset-ledger/blob/main/README.md) · [한국어](https://github.com/sik8h/godot-asset-ledger/blob/main/README.ko.md) · [日本語](https://github.com/sik8h/godot-asset-ledger/blob/main/README.ja.md) · [简体中文](https://github.com/sik8h/godot-asset-ledger/blob/main/README.zh.md) · [Español](https://github.com/sik8h/godot-asset-ledger/blob/main/README.es.md)

Godot ゲームのすべてのアセットがどこから来たかを記録し、その記録から
Steam・itch.io の AI 開示文の下書き、クレジット一覧、監査レポートを生成します。

Steam と itch.io は、リリースするすべてのゲームに対して、AI 生成コンテンツが
何を含むかを異なる分類で申告するよう求めます。提出直前に記憶を頼りに答えると、
開示内容が間違いやすくなります。このツールは、プロジェクト内に
プレーンな JSON 台帳（`asset-ledger.json`）を保持します。各アセット
（または glob でまとめたアセット群）について、種類、AI で作ったかどうか、
使用したツールとモデル、ライセンス、クレジット表記を記録しておくと、
リリース時に必要な文書がその台帳から生成されます。

- **単一ファイル、Python 標準ライブラリのみ。** 依存関係、アカウント、
  クラウド、テレメトリはありません。
- **Steamworks には一切触れません。** 認証情報を保持せず、何も提出
  しません。下書きを読んで編集し、自分で貼り付けてください。
- **記録された内容をそのまま報告するだけです。** 記録されたライセンスが
  本物かどうかは検証しません。法律上の助言ではありません。

## クイックスタート（3分）

Python 3.9 以上が必要です。このリポジトリをクローンまたはダウンロードし、
Godot プロジェクトのディレクトリから実行します。

```sh
# 1. 台帳を作成
python /path/to/asset_ledger.py init .

# 2. アセットを記録（ファイル、フォルダ一括、glob のいずれも可）
python /path/to/asset_ledger.py add assets/textures --origin ai-generated \
    --tool Tripo --model v2.5 --license "Commercial use (tool terms)"
python /path/to/asset_ledger.py add assets/music/theme.ogg \
    --origin third-party --license "CC-BY-4.0" \
    --credit "Music by Example" --source-url "https://example.com/theme"
python /path/to/asset_ledger.py add "assets/ui/**" --origin self-made \
    --license "All rights reserved (own work)"

# 3. 監査: 未記録ファイル、ライセンスが空の記録、AI なのにツール/モデルが
#    空の記録、存在しないファイルを指す記録、重複した記録。
#    問題があれば終了コード 1 なので、そのまま CI に組み込めます。
python /path/to/asset_ledger.py scan .

# 4. STEAM_AI_DISCLOSURE.md、ITCH_AI_DISCLOSURE.md、CREDITS.md、AUDIT.md を生成。
#    監査で問題が見つかってもファイルは書き出されますが、
#    その場合の終了コードは 1 です（合格時は 0）。
python /path/to/asset_ledger.py report .
```

まず同梱のサンプルで試してください（サンプルのアセットファイルは
テキストのプレースホルダです。このツールはパスと来歴の記録を扱い、
アセットの中身は読みません）。

```sh
cd example-project
python ../asset_ledger.py scan .
python ../asset_ledger.py report .
```

## コマンド

| コマンド | 内容 |
|---|---|
| `init [project]` | 空の `asset-ledger.json` を作成（`--force` で上書き）。`--scan` はプロジェクトのアセットファイルをフォルダ単位の glob 項目にまとめて事前に埋めます（由来 `third-party`、ライセンス空欄、確認用 TODO メモ）。`--exclude パターン` は `scan` と同じです。 |
| `add <ファイル\|フォルダ\|glob>...` | アセットを記録。フォルダを指定すると中のアセットファイルをすべて追加し、`--as-glob` を付けると `フォルダ/**` の1件として記録します。重複はスキップされます。`--from-csv ファイル` は `export-csv` で書き出した CSV の行を取り込みます（空欄は他の `add` オプションで補完）。`--from-attribution ファイル` は、既存の `ATTRIBUTION.md` などの Markdown 表（`File|Source|Author|License` とその一般的な変形）から記録を取り込みます。重複はスキップされ、解釈できない行は行番号で報告されて終了コード 1 になります。 |
| `export-csv [project]` | 台帳を表計算ソフト編集用の CSV に書き出し（`--out ファイル`、既定 `asset-ledger.csv`、`-` で標準出力）。`add --from-csv` で再取り込みできます。 |
| `scan [project]` | プロジェクトと台帳を照合して監査。問題があれば終了コード 1。`--json` で機械可読な出力、`--exclude パターン`（繰り返し可）で追加の除外。`--format github` は CI 向けに GitHub Actions の `::error` 注釈を問題ごとに 1 行出力します。認識する SPDX 表記 109 種（加えて `WITH` 例外表記 19 種）に近いが正確でないライセンス表記（例: `MIT License`、`CC BY`、`GPL-3.0`）は正しい表記を提案する警告を出し、`--strict-license` を付けるとその警告を問題として数え終了コード 1 になります。`--write-baseline ファイル` は現在の問題を既知の問題として JSON に記録し、終了コード 0 で終わります。その後 `--baseline ファイル` を使うと、既知の問題は報告のみで失敗せず、新しい問題だけが終了コード 1 になり、消えた問題は解決済みとして報告されます。 ファイルはあるがアセットファイルがない glob 項目は警告のみです（失敗にはなりません。`--json` の `empty_entries`、GitHub 形式の `::warning`、ベースラインにも記録）。ヘッダーはプロジェクトのフォルダ名のみを表示し、`--show-path` でフルパス、`--no-show-path` で設定より優先してフォルダ名のみを表示します。 |
| `report [project]` | `STEAM_AI_DISCLOSURE.md`、`ITCH_AI_DISCLOSURE.md`、`CREDITS.md`、`AUDIT.md` を書き出し（`--out フォルダ` で出力先を指定）。監査で問題が見つかってもファイルは書き出され、問題があれば終了コード 1、合格すれば 0。`--format html` を指定すると、Markdown 4 ファイルの代わりに、監査結果・項目一覧・AI 開示の要約を含む単一ファイル `ASSET_LEDGER_REPORT.html`（外部リソースなし）を書き出します。`--format json` を指定すると、Markdown 4 ファイルの代わりに、スクリプトと CI 向けの単一ファイル `ASSET_LEDGER_REPORT.json`（スキーマバージョン付きの監査結果・統計・AI 開示の要約・項目一覧）を書き出します。 `--no-notes` は全形式で台帳メモを省略し、付けない場合は TODO マーカーのあるメモに stderr 警告を出します。glob 項目は実際のファイル数を併記し、`kind: mixed` 項目は拡張子による種類分布の推定を併記します。確定回答 `--live-generated yes|no` と `--store-ai yes|no` の両方を指定すると（ライブ生成が `yes` の場合は `--guardrails TEXT`、ストア AI が `yes` の場合は `--store-ai-details TEXT` も必要）、確認欄のプレースホルダーがない確定版 `ai-disclosure.md` も書き出します。両方の回答が確定していない場合は、作業用下書きだけを書き出します。`--format json` では、`ai_disclosure` に確定回答フィールド `live_generated`、`store_ai`、`guardrails`、`store_ai_details` も含まれ、未確定の場合は `null` です。`ITCH_AI_DISCLOSURE.md` は記録された AI 項目を itch.io の Graphics / Sound / Text & Dialog 領域に対応付けます（font/other と種類分布が不明な mixed は 手動分類が必要として別に示し、推測しません）。Code は台帳に記録されないため `--itch-code yes|no`（または設定キー `itch_code`）で答えてください。答えない場合は確認欄のまま残ります。JSON レポートにも同じ回答が `itch_disclosure` として含まれます。貼り付け用ブロックは Code への回答と手動カテゴリ項目の割り当てが終わるまで出さず、完全な領域リストを先に断定しません。`unmapped_paths` が空でない間、未決定のアセットカテゴリは `false` ではなく `null` です。`--format html` にも `--itch-code` の回答を含む同じ itch.io 要約が入ります。 |
| `merge 他の台帳` | 別の台帳をこのプロジェクトの台帳にマージします。新しいパスは追加され、同一の項目はスキップされ、同じパスの競合は報告されて既存の項目が保持されます（競合があれば終了コード 1）。`--dry-run` は書き込まずに報告のみ、`--json` は機械可読な出力です。 |
| `diff 他の台帳` | 書き込まずに別の台帳とこのプロジェクトの台帳を比較します。相手にのみある項目、こちらにのみある項目、フィールドごとの変更を表示します。同一なら終了コード 0、異なれば 1、`--json` は機械可読な出力です。 |
| `remove <パス>...` | パスまたは glob で記録項目を削除します（完全一致を優先し、なければ大文字小文字を区別しません）。台帳にないパスは警告され終了コード 1 になりますが、記録済みの項目は削除されます。`--dry-run` は書き込まずに報告のみです。 |
| `update <パス>` | 記録項目のフィールドを変更します: `--new-path`、`--kind`、`--origin`、`--tool`、`--model`、`--license`、`--credit`、`--source-url`、`--human-edited`/`--no-human-edited`、`--notes`。指定したオプションだけが変わり、空文字列（`''`）でテキストフィールドを空にできます。`--dry-run` は書き込まずに報告のみです。 |
| `list [project]` | 記録済み項目を表で表示し、表示件数/総件数を示します。フィルタは組み合わせ可能です: `--origin`、`--kind`、`--tool テキスト` と `--license テキスト`（大文字小文字を区別しない部分文字列）、`--missing-license`、`--ai`（AI 由来のみ）、および証拠フィルタ `--missing-credit`（クレジットが空）、`--attribution-required yes|no|unknown`（`unknown`=未決定）、`--missing-license-checked-on`（ライセンス確認日が未記録）。`--json` は `{count, total, entries}` を出力します。 |
| `stats [project]` | 台帳の統計を表示: 項目数、由来・種類・ツール・ライセンス別の分布、AI 比率、人間編集の比率、ファイルカバレッジ。情報用なのでカバレッジ不足でも終了コード 0、`--json` は機械可読な出力、`--exclude パターン` は `scan` と同じです。 割合は項目基準とファイル基準の両方を表示し（`--json` の `by_file`、`ai_files`、`ai_file_share`）、種類別分布にもファイル基準（`by_kind_files`）があり `mixed` 項目を推定種類に分割します。 |
| `completion bash\|zsh\|powershell` | 選択したシェル用の補完スクリプトを出力（コマンド・オプション・選択値）。インストール方法はスクリプト冒頭のコメントにあります。 |

すべてのコマンドで `--help` が使え、`--version` でバージョンを表示します。

任意のデフォルトはプロジェクトルートの `asset-ledger.config.json` に置けます: `exclude`（ディレクトリ名・glob のリスト）、`strict_license`（`true`/`false`、`scan` のデフォルト）、`report_format`（`md`・`html`・`json`、`report` のデフォルト）。コマンドラインオプションが優先されますが、`--exclude` は設定リストに追加されます。不明なキーや型の誤りは黙って無視せずエラー（終了コード 2）になります。 `show_path`（`true`/`false`）は `scan`/`stats` のヘッダーにフォルダ名の代わりにプロジェクトのフルパスを表示するかを決めます。`live_generated`/`store_ai`（`true`/`false`）と `guardrails`/`store_ai_details`（文字列）は確定した Steam 開示回答を、`itch_code`（`true`/`false`）は確定した itch.io Code 回答を提供し、コマンドラインオプションが優先されます。

すべてのファイル書き込みはアトミックに行われ、不正な台帳は書き込み前に拒否されるため、コマンドが失敗しても既存の台帳が切り捨てられることはありません。

アセットファイルは拡張子で検出します: `png jpg jpeg webp svg tga bmp hdr
exr`（テクスチャ）、`glb gltf obj fbx stl dae`（モデル）、
`wav ogg mp3 flac opus`（オーディオ）、`ttf otf`（フォント）、`po translation`（ローカライズ）。`txt`/`md` はスキャン対象外ですが（メモで埋まってしまうため）、明示的に追加すると `text` と判定されます。同梱する `csv`/`json` のテキスト・ローカライズデータは `--kind text` または `--kind localization` で明示して記録してください。
`.godot/` と `.git/` はスキャンから常に除外されます。
`--exclude` にスラッシュのない名前（例: `--exclude vendor`）を指定すると、
深さに関係なくその名前のフォルダを除外するため、`a/vendor/` も除外されます。

`report`、`export-csv`、`scan --write-baseline` は、手書きの `CREDITS.md` のように自分が書き出していないファイルを上書きしません。終了コード 2 で停止し、どのファイルも変更しません。以前の出力の再生成はこれまでどおり可能で、それでも置き換える場合は `--force` を指定してください。

### 実行例

同梱の `example-project/`（項目6件、アセットファイル6件）の実際の出力です。問題がなければ終了コード0、未記録ファイルを1件追加した同じプロジェクトは終了コード1となり、記録するまでCIが失敗します。

```console
$ godot-asset-ledger scan example-project
project: example-project
asset files found: 6
ledger entries: 6
unrecorded asset files: 0
entries with empty license: 0
AI entries missing tool or model: 0
entries pointing at missing files: 0
duplicate entries (same path recorded more than once): 0
entries matching no asset files (warnings, not counted as problems): 0
license spelling warnings (not counted as problems; --strict-license fails): 0
result: OK, no problems
```

```console
$ godot-asset-ledger scan example-fail
project: example-fail
asset files found: 7
ledger entries: 6
unrecorded asset files: 1
  - assets/textures/unrecorded.png
entries with empty license: 0
AI entries missing tool or model: 0
entries pointing at missing files: 0
duplicate entries (same path recorded more than once): 0
entries matching no asset files (warnings, not counted as problems): 0
license spelling warnings (not counted as problems; --strict-license fails): 0
result: FAIL, 1 problem(s)
```

```console
$ godot-asset-ledger stats example-project
project: example-project
ledger entries: 6 (0 glob)
by origin:
  ai-generated: 2 (33.3%) (by files: 2, 33.3%)
  ai-assisted: 1 (16.7%) (by files: 1, 16.7%)
  self-made: 1 (16.7%) (by files: 1, 16.7%)
  third-party: 2 (33.3%) (by files: 2, 33.3%)
by kind:
  texture: 3 (50.0%)
  model: 1 (16.7%)
  audio: 1 (16.7%)
  font: 1 (16.7%)
  text: 0 (0.0%)
  localization: 0 (0.0%)
  other: 0 (0.0%)
  mixed: 0 (0.0%)
by tool:
  (not recorded): 3 (50.0%)
  ExampleGen: 2 (33.3%)
  ExampleGen3D: 1 (16.7%)
by license:
  Commercial use (tool terms): 3 (50.0%)
  All rights reserved (own work): 1 (16.7%)
  CC-BY-4.0: 1 (16.7%)
  OFL-1.1: 1 (16.7%)
AI entries: 3 (50.0% of entries; by files: 3, 50.0% of asset files)
human-edited entries: 1 (16.7% of entries; 1 of 3 AI entries, 33.3%)
asset files found: 6
recorded asset files: 6 (100.0% coverage, 0 unrecorded)
```

```console
$ godot-asset-ledger list --ai example-project
path                        kind     origin        tool          model  license
--------------------------  -------  ------------  ------------  -----  ---------------------------
assets/models/crate.glb     model    ai-generated  ExampleGen3D  v2.5   Commercial use (tool terms)
assets/textures/ground.jpg  texture  ai-assisted   ExampleGen    v1     Commercial use (tool terms)
assets/textures/hero.png    texture  ai-generated  ExampleGen    v1     Commercial use (tool terms)
3 entries of 6 entries shown
```

`report` は `STEAM_AI_DISCLOSURE.md`、`ITCH_AI_DISCLOSURE.md`、`CREDITS.md`、`AUDIT.md` を書き出し、開示文の下書きの貼り付け用ブロックは次のとおりです:

```text
This game contains content created with the help of AI tools that ships with the game and is consumed by players, in the following areas:

- model assets (1 recorded item(s): 1 AI-generated), created with the help of ExampleGen3D (model(s): v2.5).
- texture assets (2 recorded item(s): 1 AI-generated, 1 AI-assisted), created with the help of ExampleGen (model(s): v1); 1 item(s) were further edited by a human before shipping.

All content created with the help of AI tools was reviewed by the developer before release and follows the same content rules as the rest of the game.

The game contains no illegal or infringing content, and its store page and marketing materials accurately represent the game.
```

## 台帳の形式

`asset-ledger.json` はバージョン管理にコミットすることを前提としています。

```json
{
  "schema_version": 1,
  "project": "my-game",
  "entries": [
    {
      "path": "assets/textures/hero.png",
      "kind": "texture",
      "origin": "ai-generated",
      "tool": "Tripo",
      "model": "v2.5",
      "license": "Commercial use (tool terms)",
      "credit": "",
      "source_url": "",
      "human_edited": true,
      "notes": "Repainted the face by hand."
    }
  ]
}
```

- `path` — プロジェクト相対のファイルパス、または glob（`*`、`?`、
  `[...]`、任意の深さの `**`）。
- `kind` — `texture`、`model`、`audio`、`font`、`text`、`localization`、`other`、`mixed`
  （追加時に拡張子から自動判定）。
- `origin` — `ai-generated`（AI 生成）、`ai-assisted`（AI 補助）、
  `self-made`（自作）、`third-party`（外部アセット）。
- `tool` / `model` — AI 由来の場合、`scan` が空の値を問題として報告します。
- `license` — すべての記録について、`scan` が空の値を問題として報告します。
- `credit`、`source_url`、`human_edited`、`notes` — 該当する場合に記録。
- `license_checked_on` / `attribution_required` — 任意の証拠フィールド:
  ライセンスを最後に確認した日付（`YYYY-MM-DD`、空=未記録）と、
  クレジット表示が必要かどうか（`true`/`false`、`null`=未決定）。
  表示が必要なのに `credit` が空の場合、`scan` が問題として報告します。
  `add`/`update` の `--license-checked-on`、
  `--attribution-required yes/no/unknown`、または同名の CSV 列で記録します。

## 開示文の下書きが扱う範囲

`STEAM_AI_DISCLOSURE.md` は、事前生成 AI コンテンツ（ゲームに同梱され、
プレイヤーが見たり聞いたりするもの）を種類とツールごとにまとめ、
貼り付け可能な下書きと、その根拠となる記録を生成します。
ライブ生成については別途確認欄があり、ゲームの実行中に AI が
コンテンツを生成するかどうか、生成する場合は違法なコンテンツを防ぐ
仕組みを記述するよう求めます。

両方の回答が確定すると、`ai-disclosure.md` が確認して提出するための確定版になり、[steam-release-doctor](https://github.com/sik8h/steam-release-doctor) に `--ai-disclosure` でそのまま渡してリリース前チェックもできます。

Steam のルールは変わります。提出前に Steamworks コンテンツ調査の
現行ドキュメントを必ず確認し、下書きは自分で編集してください。
このツールは法律上の助言ではありません。

## Godot エディタプラグイン（試作品）

任意のエディタラッパーが
[`addons/godot_asset_ledger/`](https://github.com/sik8h/godot-asset-ledger/tree/main/addons/godot_asset_ledger) にあります。
**Asset Ledger** という下部パネルが追加され、**Add**、**Scan**、**Report**、**HTML Report**、**Stats**、**List** の操作で CLI を実行し、その出力と終了コードをパネルに表示します。
上記のコマンドラインツールが正式なインターフェースであり、
プラグインはそれを呼び出すだけです。

Godot 4 プロジェクトで試すには:

1. `addons/godot_asset_ledger/` をプロジェクトの `addons/` フォルダに
   コピーします。
2. `asset_ledger.py` をプロジェクトルート（`res://asset_ledger.py`）
   または `res://addons/godot_asset_ledger/asset_ledger.py` に
   コピーします。
3. **プロジェクト → プロジェクト設定 → プラグイン** で
   **Godot Asset Ledger** を有効化します。
4. **Asset Ledger** 下部パネルを開きます。**Python** を空欄にすると
   Windows では `python`、それ以外では `python3` を使います。
   実行ファイル名や絶対パスを入力することもできます。**Script** を
   空欄にすると `asset_ledger.py` を自動検出し、`res://` パスや
   絶対パスを入力することもできます。どちらの値もエディタ設定に
   保存されます。
5. アセットを記録するには、プロジェクト相対パス、フォルダ、または
   glob（`res://` 接頭辞も可）を入力し、**Origin** を選び、
   **License** を入力して **Add** をクリックします（Path または
   License 欄で Enter を押しても可）。結果はパネルの出力に表示されます。
6. **Scan** でプロジェクトを監査するか、**Report** で
   `STEAM_AI_DISCLOSURE.md`、`ITCH_AI_DISCLOSURE.md`、`CREDITS.md`、`AUDIT.md` を
   プロジェクトルートに生成します。**HTML Report** は代わりに
   単一の自己完結ファイル `ASSET_LEDGER_REPORT.html` をプロジェクト
   ルートに生成し、そのパスをパネルに表示して、ブラウザで開く
   **Open HTML** を有効化します。**Stats** は台帳の統計（項目数、
   由来・種類・ツール・ライセンス別の分布、AI 比率、ファイル
   カバレッジ）をパネルの出力に表示します。**List** は台帳の全項目
   （パス・種類・由来・ツール・ライセンス）をパネルの出力に表示します。

Python 3.9+ がインストールされている必要があります。これは試作品です。
コマンドは `OS.execute` で実行されるため、CLI が終わるまでエディタは
待ちます。台帳の作成と編集は当面 CLI（`init`、`export-csv`、パネルにない
`--tool`/`--model` などの `add` オプション）で行ってください。

## よくある質問

**これは法律上の助言ですか？**
いいえ。このツールは、あなた自身の記録を下書き文書に変換するだけです。
Steam のルールやライセンスを代わりに解釈することはなく、特定の
アセットを出荷してよいかどうかも判断できません。境界が曖昧な場合は、
Steamworks の現行ドキュメントを確認し、必要に応じて弁護士に
相談してください。

**Steamworks に何か自動で送信しますか？**
いいえ。Steamworks に接続することは一切なく、認証情報も保持せず、
何も送信しません。`report` はローカルに Markdown ファイルを
書き出すだけです。下書きを読んで編集し、コンテンツ調査に
自分で貼り付けてください。

**記録されたライセンスが本物かどうか検証しますか？**
いいえ。`scan` が確認するのはライセンス欄が入力されているかどうかで、
その主張が真実かどうかではありません。各記録の根拠（領収書、
ライセンス文、ツールの利用規約）を保管するのは、引き続き
あなたの仕事です。

**Godot エディタのプラグインですか？**
中核は、エディタの外からプロジェクトフォルダを読む独立した
コマンドラインプログラムです。任意の試作品エディタラッパーが
`addons/godot_asset_ledger/` に含まれており、下部パネルから CLI の
`add`、`scan`、`report` コマンドを実行するだけです。

**既存プロジェクトにはどう導入しますか？**
`init` を実行し、次に `scan` を実行してください。記録のない
アセットファイルがすべて一覧表示され、残作業の全体像が一度に
分かります。`add` でフォルダごとに記録し（大きく均一なフォルダには
`--as-glob` を使います）、`scan` が通るまで繰り返して、
`asset-ledger.json` をプロジェクトと一緒にコミットしてください。
それ以降は、新しいアセットがプロジェクトに入るたびに記録を追加し、
CI で `scan` を実行して、記録のないアセットがあればビルドを
失敗させてください。

## 制限事項

- 検出はファイルの拡張子とパスだけに基づきます。このツールは
  アセットの中身を一切読まないため、ファイルが実際に AI で
  作られたかどうかは分からず、珍しい拡張子のアセットは手で
  記録しない限り見落とします。
- 台帳の完全さは、あなたの記録の完全さまでです。`scan` が通ることは、
  検出されたすべてのファイルに入力済みの記録があるという意味であり、
  記録が正しいことや、開示が完全であることを意味しません。
- 開示文の下書きは、テンプレート作成時点で理解されていた
  事前生成／ライブ生成の区分に従います。Steam の文言は時間とともに
  変わり、公開ドキュメントで明確に定まっていないケースもあります。
  下書きは出発点として扱い、提出前に Steamworks コンテンツ調査の
  現行版と照合してください。
- プロジェクトフォルダの外にあるストアページやマーケティング用の
  アセットは、あなた自身が台帳に記録した場合にのみ対象になります。

## 開発

```sh
python -m unittest discover -s tests -v
```

## ライセンス

MIT。[LICENSE](https://github.com/sik8h/godot-asset-ledger/blob/main/LICENSE) を参照してください。
