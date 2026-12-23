# godot-asset-ledger

[English](https://github.com/sik8h/godot-asset-ledger/blob/main/README.md) · [한국어](https://github.com/sik8h/godot-asset-ledger/blob/main/README.ko.md) · [日本語](https://github.com/sik8h/godot-asset-ledger/blob/main/README.ja.md) · [简体中文](https://github.com/sik8h/godot-asset-ledger/blob/main/README.zh.md) · [Español](https://github.com/sik8h/godot-asset-ledger/blob/main/README.es.md)

记录 Godot 游戏中每个素材的来源，并把这份记录转换成 Steam 和 itch.io 的 AI
披露声明草稿、致谢名单和审计报告。

Steam 和 itch.io 要求每一款发布的游戏以不同的分类申报其包含的 AI 生成内容。在提交时凭记忆
回答，正是披露出错的原因。本工具在项目内维护一份纯 JSON 台账
（`asset-ledger.json`）：为每个素材（或用 glob 批量表示的一组素材）
记录它是什么、是否由 AI 制作、使用的工具和模型、许可证以及致谢
署名。发布时，提交周所需的文档即可从台账生成。

- **单文件，仅用 Python 标准库。** 无依赖、无账号、无云服务、无遥测。
- **绝不接触 Steamworks。** 不保存任何凭据，不提交任何内容。
  请自行阅读草稿、修改后粘贴。
- **只报告你的记录，别无其他。** 不验证所记录的许可证是否真实，
  本工具不构成法律建议。

## 快速开始（3 分钟）

需要 Python 3.9 或更高版本。克隆或下载本仓库，然后在你的 Godot
项目目录中运行：

```sh
# 1. 创建台账
python /path/to/asset_ledger.py init .

# 2. 记录素材（文件、整个文件夹，或 glob 均可）
python /path/to/asset_ledger.py add assets/textures --origin ai-generated \
    --tool Tripo --model v2.5 --license "Commercial use (tool terms)"
python /path/to/asset_ledger.py add assets/music/theme.ogg \
    --origin third-party --license "CC-BY-4.0" \
    --credit "Music by Example" --source-url "https://example.com/theme"
python /path/to/asset_ledger.py add "assets/ui/**" --origin self-made \
    --license "All rights reserved (own work)"

# 3. 审计：未记录的文件、许可证为空的记录、AI 素材却缺少工具/模型
#    的记录、指向不存在文件的记录、重复记录。
#    发现问题时退出码为 1，可直接接入 CI。
python /path/to/asset_ledger.py scan .

# 4. 生成 STEAM_AI_DISCLOSURE.md、ITCH_AI_DISCLOSURE.md、CREDITS.md、AUDIT.md。
#    即使审计发现问题，文件仍会写出，但此时退出码为 1
#    （审计通过时为 0）。
python /path/to/asset_ledger.py report .
```

先在附带的示例上试一试（示例中的素材文件是文本占位文件；
本工具跟踪路径和来源记录，从不读取素材内容）：

```sh
cd example-project
python ../asset_ledger.py scan .
python ../asset_ledger.py report .
```

## 命令

| 命令 | 作用 |
|---|---|
| `init [project]` | 创建空的 `asset-ledger.json`（`--force` 覆盖）。`--scan` 会按文件夹把项目资产文件分组为 glob 条目预先填充（来源 `third-party`、许可证留空、附待确认 TODO 备注）；`--exclude 模式` 与 `scan` 相同。 |
| `add <文件\|文件夹\|glob>...` | 记录素材。指定文件夹会添加其中全部素材文件；加 `--as-glob` 则记录为一条 `文件夹/**`。重复项会被跳过。`--from-csv 文件` 导入 `export-csv` 写出的 CSV 行（空单元格用其他 `add` 选项补齐）。`--from-attribution 文件` 从现有的 `ATTRIBUTION.md` 等 Markdown 表格（`File|Source|Author|License` 及其常见变体）导入记录；重复项会被跳过，无法解析的行会按行号报告，退出码为 1。 |
| `export-csv [project]` | 将台账导出为 CSV 以便用电子表格编辑（`--out 文件`，默认 `asset-ledger.csv`，`-` 输出到标准输出）。可用 `add --from-csv` 重新导入。 |
| `scan [project]` | 将项目与台账对照审计。发现问题退出码为 1。`--json` 输出机器可读结果，`--exclude 模式`（可重复）追加排除项。`--format github` 为 CI 输出 GitHub Actions `::error` 注释（每个问题一行）。接近所识别的 109 种 SPDX 写法（另含 19 种 `WITH` 例外写法）但不准确的许可证写法（例如 `MIT License`、`CC BY`、`GPL-3.0`）会产生警告并建议正确写法；加上 `--strict-license` 后这些警告计为问题（退出码 1）。`--write-baseline 文件` 会把当前问题作为已知问题记录到 JSON 中，并以退出码 0 结束。之后使用 `--baseline 文件` 时，已知问题只报告而不导致失败，只有新问题会使退出码为 1，消失的问题会报告为已解决。 匹配到文件但没有资产文件的 glob 条目只会警告（不会失败；`--json` 中的 `empty_entries`、GitHub 格式的 `::warning`，也会记入基线）。标题只显示项目文件夹名；`--show-path` 显示完整路径，`--no-show-path` 优先于配置只显示文件夹名。 |
| `report [project]` | 写出 `STEAM_AI_DISCLOSURE.md`、`ITCH_AI_DISCLOSURE.md`、`CREDITS.md` 和 `AUDIT.md`（`--out 目录` 指定位置）。即使审计发现问题也会写出文件；有问题退出码为 1，通过为 0。指定 `--format html` 时，改为写出单个自包含文件 `ASSET_LEDGER_REPORT.html`（审计结果、条目列表和 AI 披露摘要；无外部资源），而不是四个 Markdown 文件。 指定 `--format json` 时，改为写出供脚本和 CI 使用的单个文件 `ASSET_LEDGER_REPORT.json`（带架构版本的审计结果、统计、AI 披露摘要和条目列表），而不是四个 Markdown 文件。 `--no-notes` 会在所有格式中省略台账备注；不加时，带 TODO 标记的备注会输出 stderr 警告。glob 条目会标注实际文件数，`kind: mixed` 条目会标注按扩展名估算的种类分布。同时给出确定答案 `--live-generated yes|no` 和 `--store-ai yes|no` 时（实时生成为 `yes` 时还需 `--guardrails TEXT`，商店 AI 为 `yes` 时还需 `--store-ai-details TEXT`），还会写出没有确认栏占位符的确定版 `ai-disclosure.md`；两个答案未全部确定时，只写出工作表草稿。在 `--format json` 中，`ai_disclosure` 还包含确定答案字段 `live_generated`、`store_ai`、`guardrails` 和 `store_ai_details`，未确定时为 `null`。`ITCH_AI_DISCLOSURE.md` 将记录的 AI 条目映射到 itch.io 的 Graphics / Sound / Text & Dialog 领域（font/other 以及种类分布未知的 mixed 会单列为需要手动分类，不会猜测）。Code 不记录在台账中，请用 `--itch-code yes|no`（或配置键 `itch_code`）回答；不回答时保留为确认项。JSON 报告中也包含同样的答案，位于 `itch_disclosure`。粘贴块会等到 Code 已回答且每个手动分类项都已分配后才给出，不会提前断言完整的领域列表；当 `unmapped_paths` 非空时，未决定的资产类别为 `null`，而不是 `false`。`--format html` 也包含同样的 itch.io 摘要，包括 `--itch-code` 的回答。 |
| `merge 其他台账` | 将另一个台账合并到本项目台账：新增路径会被添加，相同条目会被跳过，同一路径的冲突会被报告并保留现有条目（有冲突时退出码为 1）。`--dry-run` 只报告不写入；`--json` 输出机器可读结果。 |
| `diff 其他台账` | 不写入地将另一个台账与本项目台账比较：显示仅在对方、仅在本方以及逐字段的变更。相同时退出码为 0，不同为 1；`--json` 输出机器可读结果。 |
| `remove <路径>...` | 按路径或 glob 删除已记录条目（优先精确匹配，否则不区分大小写）。台账中没有的路径会警告并使退出码为 1，但已记录的条目仍会被删除。`--dry-run` 只报告不写入。 |
| `update <路径>` | 修改已记录条目的字段：`--new-path`、`--kind`、`--origin`、`--tool`、`--model`、`--license`、`--credit`、`--source-url`、`--human-edited`/`--no-human-edited`、`--notes`。只有给出的选项会改变；空字符串（`''`）可清空文本字段。`--dry-run` 只报告不写入。 |
| `list [project]` | 以表格列出已记录条目，并显示显示数/总数。过滤条件可组合：`--origin`、`--kind`、`--tool 文本` 与 `--license 文本`（不区分大小写的子串）、`--missing-license`、`--ai`（仅 AI 来源），以及证据过滤条件 `--missing-credit`（credit 为空）、`--attribution-required yes|no|unknown`（`unknown`=未决定）、`--missing-license-checked-on`（未记录许可证核查日期）。`--json` 输出 `{count, total, entries}`。 |
| `stats [project]` | 显示台账统计：条目数、按来源/种类/工具/许可证的分布、AI 占比、人工编辑占比和文件覆盖率。仅供参考（覆盖不全也退出码 0）；`--json` 输出机器可读结果，`--exclude 模式` 与 `scan` 相同。 占比同时按条目和按文件显示（`--json` 中的 `by_file`、`ai_files`、`ai_file_share`），种类分布也有按文件版本（`by_kind_files`），会把 `mixed` 条目按估算种类拆分。 |
| `completion bash\|zsh\|powershell` | 输出所选 shell 的补全脚本（命令、选项和可选值）。安装说明在脚本开头的注释中。 |

每个命令都支持 `--help`；`--version` 显示版本。

可选默认值可放在项目根目录的 `asset-ledger.config.json` 中：`exclude`（目录名/glob 列表）、`strict_license`（`true`/`false`，`scan` 的默认值）和 `report_format`（`md`、`html` 或 `json`，`report` 的默认值）。命令行选项优先，但 `--exclude` 会追加到配置列表。未知键或类型错误会报错（退出码 2），不会被静默忽略。 `show_path`（`true`/`false`）决定 `scan`/`stats` 标题显示完整项目路径还是只显示文件夹名。`live_generated`/`store_ai`（`true`/`false`）和 `guardrails`/`store_ai_details`（字符串）提供确定的 Steam 披露答案，`itch_code`（`true`/`false`）提供确定的 itch.io Code 答案；命令行选项优先。

所有文件写入都是原子性的，格式错误的台账会在写入前被拒绝，因此命令失败也不会截断你现有的台账。

素材文件按扩展名识别：`png jpg jpeg webp svg tga bmp hdr exr`（纹理）、
`glb gltf obj fbx stl dae`（模型）、`wav ogg mp3 flac opus`（音频）、
`ttf otf`（字体）、`po translation`（本地化）。`txt`/`md` 不参与扫描（笔记会淹没扫描结果），但显式添加时识别为 `text`。随游戏发布的 `csv`/`json` 文本或本地化数据，请用 `--kind text` 或 `--kind localization` 显式记录。`.godot/` 和 `.git/` 始终排除在扫描之外。
`--exclude` 传入不带斜杠的名称（如 `--exclude vendor`）时，
会排除任意深度的同名文件夹，因此 `a/vendor/` 也会被排除。

`report`、`export-csv` 和 `scan --write-baseline` 不会覆盖并非由本工具写出的文件（例如手写的 `CREDITS.md`）：它们以退出码 2 停止，且不改动任何文件。重新生成以前的输出不受影响；如确需替换，请加 `--force`。

### 运行示例

以下是随附 `example-project/`（6 条记录、6 个资产文件）的真实输出。审计无问题时退出码为 0；同一项目多出一个未记录文件时退出码为 1，在记录之前 CI 会失败。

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

`report` 会写出 `STEAM_AI_DISCLOSURE.md`、`ITCH_AI_DISCLOSURE.md`、`CREDITS.md` 和 `AUDIT.md`；披露草稿中可直接粘贴的文本块如下：

```text
This game contains content created with the help of AI tools that ships with the game and is consumed by players, in the following areas:

- model assets (1 recorded item(s): 1 AI-generated), created with the help of ExampleGen3D (model(s): v2.5).
- texture assets (2 recorded item(s): 1 AI-generated, 1 AI-assisted), created with the help of ExampleGen (model(s): v1); 1 item(s) were further edited by a human before shipping.

All content created with the help of AI tools was reviewed by the developer before release and follows the same content rules as the rest of the game.

The game contains no illegal or infringing content, and its store page and marketing materials accurately represent the game.
```

## 台账格式

`asset-ledger.json` 设计为提交到版本控制系统：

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

- `path` — 项目相对文件路径，或 glob（`*`、`?`、`[...]`、
  任意深度的 `**`）。
- `kind` — `texture`、`model`、`audio`、`font`、`text`、`localization`、`other` 或 `mixed`
  （添加时按扩展名自动识别）。
- `origin` — `ai-generated`（AI 生成）、`ai-assisted`（AI 辅助）、
  `self-made`（自制）或 `third-party`（第三方素材）。
- `tool` / `model` — AI 来源时，`scan` 会把空值报告为问题。
- `license` — 对每条记录，`scan` 都会把空值报告为问题。
- `credit`、`source_url`、`human_edited`、`notes` — 视情况记录。
- `license_checked_on` / `attribution_required` — 可选证据字段：
  上次核查许可证的日期（`YYYY-MM-DD`，空=未记录），以及是否必须
  显示署名（`true`/`false`，`null`=未决定）。若必须署名但 `credit`
  为空，`scan` 会报告问题。可用 `add`/`update` 的
  `--license-checked-on`、`--attribution-required yes/no/unknown`
  或同名 CSV 列记录。

## 披露草稿涵盖的范围

`STEAM_AI_DISCLOSURE.md` 将预生成 AI 内容（随游戏发布、玩家能看到
或听到的素材）按种类和工具分组，生成可直接粘贴的草稿及其背后的
记录。实时生成内容另有确认栏，要求你确认游戏运行时是否用 AI
生成内容，若是，则描述防止非法内容的防护措施。

两个答案都确定后，`ai-disclosure.md` 就是可供检查并据此提交的确定版；也可以通过 `--ai-disclosure` 原样传给 [steam-release-doctor](https://github.com/sik8h/steam-release-doctor) 做发布前检查。

Steam 的规则会变化。提交前务必查阅 Steamworks 内容调查的现行文档，
并自行修改草稿。本工具不构成法律建议。

## Godot 编辑器插件（原型）

一个可选的编辑器包装位于
[`addons/godot_asset_ledger/`](https://github.com/sik8h/godot-asset-ledger/tree/main/addons/godot_asset_ledger)。它添加一个
**Asset Ledger** 底部面板，带 **Add**、**Scan**、**Report**、**HTML Report**、**Stats** 和 **List** 控件，并在面板中
显示 CLI 的输出和退出码。上面的命令行工具仍是正式接口；插件只是
调用它。

在 Godot 4 项目中试用：

1. 把 `addons/godot_asset_ledger/` 复制到项目的 `addons/` 文件夹。
2. 把 `asset_ledger.py` 复制到项目根目录（`res://asset_ledger.py`）
   或 `res://addons/godot_asset_ledger/asset_ledger.py`。
3. 在**项目 → 项目设置 → 插件**中启用 **Godot Asset Ledger**。
4. 打开 **Asset Ledger** 底部面板。**Python** 留空时，Windows 上使用
   `python`，其他系统使用 `python3`；也可以输入可执行文件名或绝对
   路径。**Script** 留空时自动检测 `asset_ledger.py`，也可以输入其
   `res://` 路径或绝对路径。两个值都保存在编辑器设置中。
5. 要记录资产，输入其项目相对路径、文件夹或 glob（接受 `res://`
   前缀），选择 **Origin**，输入 **License**，然后点击 **Add**
   （或在 Path 或 License 字段按 Enter）。结果会显示在面板输出中。
6. 点击 **Scan** 审计项目，或点击 **Report** 在项目根目录生成
   `STEAM_AI_DISCLOSURE.md`、`ITCH_AI_DISCLOSURE.md`、`CREDITS.md` 和 `AUDIT.md`。**HTML Report**
   则在项目根目录生成单个自包含文件 `ASSET_LEDGER_REPORT.html`，在面板中
   显示其路径，并启用 **Open HTML** 以便在浏览器中打开。**Stats** 在面板
   输出中显示台账统计（条目数、按来源/种类/工具/许可证的分布、AI 占比和
   文件覆盖率）。**List** 在面板输出中显示台账的全部条目（路径、种类、
   来源、工具、许可证）。

需要安装 Python 3.9+。这是原型：命令通过 `OS.execute` 运行，编辑器会
等到 CLI 结束。台账的创建和编辑暂时请用 CLI（`init`、`export-csv`，以及面板未
提供的 `--tool`/`--model` 等 `add` 选项）完成。

## 常见问题

**这是法律建议吗？**
不是。本工具只是把你自己的记录转换成草稿文档。它不会替你解读
Steam 的规则或任何许可证，也无法判断某个素材是否可以发布。
遇到界限不清的情况，请查阅 Steamworks 的现行文档，必要时
咨询律师。

**它会自动向 Steamworks 提交任何内容吗？**
不会。它从不连接 Steamworks，不保存任何凭据，也不提交任何
内容。`report` 只是在本地写入 Markdown 文件；请你阅读草稿、
自行修改，再粘贴到内容调查中。

**它会验证记录的许可证是否真实吗？**
不会。`scan` 检查的是许可证字段是否已填写，而不是该说法
是否属实。保管每条记录背后的证据（收据、许可证文本、
工具条款）仍然是你的工作。

**它是 Godot 编辑器插件吗？**
核心是一个独立的命令行程序，从编辑器外部读取你的项目文件夹。
`addons/godot_asset_ledger/` 中附带一个可选的原型编辑器包装；它只是
从底部面板运行 CLI 的 `add`、`scan` 和 `report` 命令。

**如何在现有项目中采用它？**
先运行 `init`，再运行 `scan`：所有没有记录的素材文件都会被
列出，一次就能看清全部待办。按文件夹用 `add` 逐个记录
（对大型且统一的文件夹使用 `--as-glob`），反复运行 `scan`
直到通过，然后把 `asset-ledger.json` 与项目一起提交。此后，
每当有新素材进入项目就添加一条记录，并在 CI 中运行 `scan`，
让未记录的素材使构建失败。

## 限制

- 检测仅依据文件扩展名和路径。本工具从不读取素材内容，因此
  无法判断文件是否真的由 AI 制作；扩展名不常见的素材若不
  手动记录就会被漏掉。
- 台账的完整程度只取决于你的记录。`scan` 通过意味着每个被
  检测到的文件都有一条已填写的记录——并不意味着记录正确，
  也不意味着你的披露完整。
- 披露草稿遵循模板编写时所理解的预生成／实时生成划分。
  Steam 的措辞会随时间变化，有些情况在公开文档中也没有
  明确结论，因此请把草稿当作起点，提交前与 Steamworks
  内容调查的现行版本核对。
- 位于项目文件夹之外的商店页面和营销素材，只有在你亲自
  把它们记录进台账时才会被涵盖。

## 开发

```sh
python -m unittest discover -s tests -v
```

## 许可证

MIT。见 [LICENSE](https://github.com/sik8h/godot-asset-ledger/blob/main/LICENSE)。
