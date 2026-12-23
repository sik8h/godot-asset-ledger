# godot-asset-ledger

[English](https://github.com/sik8h/godot-asset-ledger/blob/main/README.md) · [한국어](https://github.com/sik8h/godot-asset-ledger/blob/main/README.ko.md) · [日本語](https://github.com/sik8h/godot-asset-ledger/blob/main/README.ja.md) · [简体中文](https://github.com/sik8h/godot-asset-ledger/blob/main/README.zh.md) · [Español](https://github.com/sik8h/godot-asset-ledger/blob/main/README.es.md)

Godot 게임에 들어간 에셋마다 출처를 기록하는 장부 도구입니다. 장부에서
Steam·itch.io AI 고지문 초안, 크레딧·라이선스 목록, 누락 검사 보고서를
자동으로 뽑아냅니다.

Steam과 itch.io는 출시하는 모든 게임에 AI 생성 콘텐츠가 무엇인지 서로 다른
분류로 묻습니다.
출시 직전에 기억으로 짜내면 틀리기 쉽습니다. 이 도구는 프로젝트 안에
`asset-ledger.json` 파일 하나로 장부를 유지합니다. 에셋마다(또는 폴더
단위 glob으로) 종류, AI 생성 여부, 사용 도구·모델, 라이선스, 크레딧을
기록해 두면, 출시 때 필요한 문서가 그 장부에서 나옵니다.

- **단일 파일, Python 표준라이브러리만 사용.** 의존성·계정·클라우드·
  수집(telemetry)이 없습니다.
- **Steamworks에 접속하지 않습니다.** 자격증명을 보관하지 않고 아무것도
  제출하지 않습니다. 초안은 직접 읽고 고쳐서 붙여 넣으셔야 합니다.
- **기록한 대로만 보고합니다.** 기록된 라이선스가 진짜인지 검증하지
  않으며, 법률 자문이 아닙니다.

## 3분 퀵스타트

Python 3.9 이상이 필요합니다. 이 저장소를 받은 뒤 Godot 프로젝트
폴더에서 실행합니다.

```sh
# 1. 장부 만들기
python /path/to/asset_ledger.py init .

# 2. 에셋 기록 (파일, 폴더 일괄, glob 모두 가능)
python /path/to/asset_ledger.py add assets/textures --origin ai-generated \
    --tool Tripo --model v2.5 --license "Commercial use (tool terms)"
python /path/to/asset_ledger.py add assets/music/theme.ogg \
    --origin third-party --license "CC-BY-4.0" \
    --credit "Music by Example" --source-url "https://example.com/theme"
python /path/to/asset_ledger.py add "assets/ui/**" --origin self-made \
    --license "All rights reserved (own work)"

# 3. 검사: 장부에 없는 파일, 라이선스 빈 기록, AI인데 도구·모델이 빈
#    기록, 없는 파일을 가리키는 기록, 같은 경로 중복 기록. 문제가 있으면
#    종료코드 1이라 CI에 그대로 넣을 수 있습니다.
python /path/to/asset_ledger.py scan .

# 4. STEAM_AI_DISCLOSURE.md, ITCH_AI_DISCLOSURE.md, CREDITS.md, AUDIT.md 생성.
#    검사에서 문제가 나와도 파일은 생성되지만, 그 경우 종료코드는
#    1입니다(검사 통과 시 0).
python /path/to/asset_ledger.py report .
```

먼저 동봉된 예제로 시험해 보세요(예제 에셋 파일은 텍스트 자리표시자이며,
이 도구는 에셋 내용을 읽지 않습니다).

```sh
cd example-project
python ../asset_ledger.py scan .
python ../asset_ledger.py report .
```

## 명령

| 명령 | 하는 일 |
|---|---|
| `init [project]` | 빈 `asset-ledger.json` 생성 (`--force`로 덮어쓰기). `--scan`은 프로젝트 에셋 파일을 폴더 단위 glob 항목으로 묶어 미리 채웁니다(출처 `third-party`, 라이선스 빈칸, 확인용 TODO 메모). `--exclude 패턴`은 `scan`과 같습니다. |
| `add <파일\|폴더\|glob>...` | 에셋 기록. 폴더는 안의 에셋 파일을 전부 추가하고, `--as-glob`을 주면 `폴더/**` 한 줄로 기록합니다. 중복은 건너뜁니다. `--from-csv 파일`은 `export-csv`로 뽑은 CSV 행을 가져옵니다(빈 칸은 다른 `add` 옵션으로 채움). `--from-attribution 파일`은 기존 마크다운 크레딧 표(ATTRIBUTION.md 형식)에서 행을 가져옵니다. |
| `export-csv [project]` | 장부를 스프레드시트 편집용 CSV로 내보내기 (`--out 파일`, 기본 `asset-ledger.csv`, `-`는 표준출력). `add --from-csv`로 다시 가져옵니다. 파일 맨 앞에 UTF-8 BOM이 붙어 있어 엑셀에서 한글 등 비ASCII 문자가 깨지지 않으며, `add --from-csv`는 BOM이 있어도 없어도 읽습니다. |
| `scan [project]` | 장부와 프로젝트 대조 검사. 문제 있으면 종료코드 1. `--json` 기계용 출력, `--exclude 패턴`(반복 가능) 추가 제외. `--format github`은 CI용 GitHub Actions `::error` 주석을 문제마다 한 줄씩 출력합니다. 인식하는 SPDX 표기 109종과 `WITH` 예외 표기 19종에 가깝지만 정확하지 않은 라이선스 표기(예: `MIT License`, `CC BY`, `GPL-3.0`)는 올바른 표기를 제안하는 경고를 내며, `--strict-license`를 주면 그 경고를 문제로 세어 종료코드 1이 됩니다. `--write-baseline 파일`은 현재 문제를 알려진 문제로 JSON에 기록하고 종료코드 0으로 끝납니다. 이후 `--baseline 파일`은 알려진 문제를 보고만 하고 실패시키지 않으며, 새 문제만 종료코드 1로 실패시키고, 사라진 문제는 해결됨으로 보고합니다. 파일은 있으나 에셋 파일이 없는 글롭 항목은 경고만 냅니다(실패 아님; `--json`의 `empty_entries`, GitHub 형식 `::warning`, 기준선에도 기록). 머리말은 프로젝트 폴더명만 표시하고, `--show-path`는 전체 경로를, `--no-show-path`는 설정보다 우선해 폴더명만 표시합니다. |
| `report [project]` | `STEAM_AI_DISCLOSURE.md`, `ITCH_AI_DISCLOSURE.md`, `CREDITS.md`, `AUDIT.md` 생성 (`--out 폴더`로 위치 지정). 검사에서 문제가 나와도 파일은 생성되며, 문제 있으면 종료코드 1, 통과하면 0. `--format html`을 주면 마크다운 4종 대신 감사 결과·항목 목록·AI 고지 요약을 담은 단일 파일 `ASSET_LEDGER_REPORT.html`(외부 자원 없음)을 생성합니다. `--format json`을 주면 마크다운 4종 대신 스크립트와 CI용 단일 파일 `ASSET_LEDGER_REPORT.json`(스키마 버전이 있는 감사 결과·통계·AI 고지 요약·항목 목록)을 생성합니다. `--no-notes`는 모든 형식에서 장부 메모를 빼고, 없으면 TODO 표시가 있는 메모에 대해 stderr 경고를 냅니다. 글롭 항목은 실제 파일 수를 병기하고, `kind: mixed` 항목은 확장자 기반 종류 분포 추정치를 병기합니다. 확정 답변 `--live-generated yes|no`와 `--store-ai yes|no`를 모두 주면(실시간 생성이 `yes`면 `--guardrails TEXT`, 스토어 AI가 `yes`면 `--store-ai-details TEXT`도 필요) 확인란 자리표시자가 없는 확정본 `ai-disclosure.md`도 생성합니다. 두 답변이 모두 확정되지 않으면 작업지 초안만 생성합니다. `--format json`에서는 `ai_disclosure`에 확정 답변 필드 `live_generated`, `store_ai`, `guardrails`, `store_ai_details`도 들어가며, 미확정은 `null`입니다. `ITCH_AI_DISCLOSURE.md`는 기록된 AI 항목을 itch.io의 Graphics / Sound / Text & Dialog 영역으로 매핑합니다(font/other와 종류 분포를 모르는 mixed는 수동 분류 필요로 따로 표시하며 추측하지 않습니다). Code는 장부에 기록되지 않으므로 `--itch-code yes|no`(또는 설정 키 `itch_code`)로 답해야 하며, 답하지 않으면 확인란으로 남고 AI 미사용 단정은 하지 않습니다. JSON 보고서에도 같은 답변이 `itch_disclosure`(`uses_ai`, `categories`, `unmapped_paths`, 미확정 시 `code`/`uses_ai`는 `null`)로 들어갑니다. 붙여넣기 블록은 Code 답변과 수동 분류 항목 배정이 끝나기 전에는 내지 않아 완결된 영역 목록을 미리 단정하지 않으며, `unmapped_paths`가 비어 있지 않은 동안 미결정 에셋 카테고리는 `false`가 아니라 `null`입니다. `--format html`에도 `--itch-code` 답변을 포함한 같은 itch.io 요약이 들어갑니다. |
| `merge 다른장부` | 다른 장부를 이 프로젝트 장부에 병합합니다. 새 경로는 추가하고 동일 항목은 건너뛰며, 같은 경로의 충돌은 보고하고 기존 항목을 유지합니다(충돌 있으면 종료코드 1). `--dry-run`은 쓰지 않고 보고만, `--json`은 기계용 출력입니다. |
| `diff 다른장부` | 쓰지 않고 다른 장부와 이 프로젝트 장부를 비교합니다. 상대에만 있는 항목, 이쪽에만 있는 항목, 필드별 변경을 표시합니다. 동일하면 종료코드 0, 다르면 1이며 `--json`은 기계용 출력입니다. |
| `remove <경로>...` | 경로 또는 glob으로 기록 항목을 삭제합니다(정확히 일치하는 항목 우선, 없으면 대소문자 무시). 장부에 없는 경로는 경고하고 종료코드 1이 되지만, 기록된 항목은 그대로 삭제됩니다. `--dry-run`은 쓰지 않고 보고만 합니다. |
| `update <경로>` | 기록 항목의 필드를 바꿉니다: `--new-path`, `--kind`, `--origin`, `--tool`, `--model`, `--license`, `--credit`, `--source-url`, `--human-edited`/`--no-human-edited`, `--notes`. 지정한 옵션만 바뀌고, 빈 문자열(`''`)을 주면 텍스트 필드가 비워집니다. `--dry-run`은 쓰지 않고 보고만 합니다. |
| `list [project]` | 기록된 항목을 표로 표시하고 표시/전체 건수를 보여줍니다. 필터는 조합할 수 있습니다: `--origin`, `--kind`, `--tool 텍스트`와 `--license 텍스트`(대소문자 무시 부분 문자열), `--missing-license`, `--ai`(AI 출처만), 그리고 증거 필터 `--missing-credit`(크레딧 빈 항목), `--attribution-required yes|no|unknown`(`unknown`=미결정), `--missing-license-checked-on`(라이선스 확인일 미기록). `--json`은 `{count, total, entries}`를 출력합니다. |
| `stats [project]` | 장부 통계 표시: 항목 수, 출처·종류·도구·라이선스별 분포, AI 비율, 인간 편집 비율, 파일 커버리지. 정보용이라 커버리지가 모자라도 종료코드 0이며, `--json`은 기계용 출력, `--exclude 패턴`은 `scan`과 같습니다. 비율은 항목 기준과 파일 기준을 함께 표시하고(`--json`의 `by_file`, `ai_files`, `ai_file_share`), 종류별 분포도 파일 기준(`by_kind_files`)이 있어 `mixed` 항목을 추정 종류로 나눕니다. |
| `completion bash\|zsh\|powershell` | 선택한 셸용 자동완성 스크립트 출력(명령·옵션·선택값). 설치 방법은 스크립트 맨 위 주석에 있습니다. |

모든 명령에 `--help`가 있고, `--version`으로 버전을 봅니다.

선택 기본값은 프로젝트 루트의 `asset-ledger.config.json`에 둘 수 있습니다: `exclude`(디렉터리 이름·glob 목록), `strict_license`(`true`/`false`, `scan` 기본값), `report_format`(`md`·`html`·`json`, `report` 기본값). 명령줄 옵션이 우선하되, `--exclude`는 설정 목록에 추가됩니다. 알 수 없는 키나 잘못된 타입은 조용히 무시하지 않고 오류(종료코드 2)입니다. `show_path`(`true`/`false`)는 `scan`/`stats` 머리말에 폴더명 대신 전체 프로젝트 경로를 표시할지 정합니다. `live_generated`/`store_ai`(`true`/`false`)와 `guardrails`/`store_ai_details`(문자열)는 확정 고지 답변을 제공하고, `itch_code`(`true`/`false`)는 itch.io Code 확정 답변을 제공하며, 명령줄 옵션이 우선합니다.

모든 파일 쓰기는 원자적으로 이뤄지고 잘못된 장부는 쓰기 전에 거부되므로, 명령이 실패해도 기존 장부가 잘려 나가지 않습니다.

에셋 파일은 확장자로 찾습니다: `png jpg jpeg webp svg tga bmp hdr exr`
(텍스처), `glb gltf obj fbx stl dae`(모델), `wav ogg mp3 flac opus`(오디오),
`ttf otf`(폰트), `po translation`(현지화). `txt`/`md`는 검사 대상이 아니지만(메모가 검사를 가득 채움) 명시적으로 추가하면 `text`로 판정됩니다. 게임에 실리는 `csv`/`json` 서사·현지화 데이터는 `--kind text` 또는 `--kind localization`으로 명시해 기록하세요. `.godot/`와 `.git/`는 검사에서 항상 제외됩니다.
`--exclude`에 슬래시 없는 이름(예: `--exclude vendor`)을 주면 깊이와
무관하게 그 이름의 폴더를 제외하므로 `a/vendor/`도 제외됩니다.

`report`, `export-csv`, `scan --write-baseline`은 직접 만든 `CREDITS.md`처럼 이 도구가 쓰지 않은 파일을 덮어쓰지 않습니다. 종료코드 2로 멈추고 어떤 파일도 바꾸지 않습니다. 예전에 이 도구가 만든 파일은 그대로 다시 생성되며, 그래도 덮어쓰려면 `--force`를 주세요.

### 실행 예시

동봉된 `example-project/`(항목 6개, 에셋 파일 6개)의 실제 출력입니다. 문제가 없으면 종료 코드 0이고, 미기록 파일 1개를 추가한 같은 프로젝트는 종료 코드 1이라 기록하기 전까지 CI가 실패합니다.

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

`report`는 `STEAM_AI_DISCLOSURE.md`, `ITCH_AI_DISCLOSURE.md`, `CREDITS.md`, `AUDIT.md`를 쓰며, 고지문 초안의 붙여넣기 블록은 다음과 같습니다:

```text
This game contains content created with the help of AI tools that ships with the game and is consumed by players, in the following areas:

- model assets (1 recorded item(s): 1 AI-generated), created with the help of ExampleGen3D (model(s): v2.5).
- texture assets (2 recorded item(s): 1 AI-generated, 1 AI-assisted), created with the help of ExampleGen (model(s): v1); 1 item(s) were further edited by a human before shipping.

All content created with the help of AI tools was reviewed by the developer before release and follows the same content rules as the rest of the game.

The game contains no illegal or infringing content, and its store page and marketing materials accurately represent the game.
```

## 장부 형식

`asset-ledger.json`은 버전 관리에 커밋하는 것을 전제로 합니다.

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

- `path` — 프로젝트 기준 상대 경로 또는 glob(`*`, `?`, `[...]`, 깊이
  무제한 `**`).
- `kind` — `texture`, `model`, `audio`, `font`, `text`, `localization`, `other`, `mixed`
  (추가할 때 확장자로 자동 판정).
- `origin` — `ai-generated`(AI 생성), `ai-assisted`(AI 보조),
  `self-made`(직접 제작), `third-party`(외부 에셋).
- `tool` / `model` — AI 출처면 `scan`이 빈 값을 문제로 잡습니다.
- `license` — 모든 기록에서 `scan`이 빈 값을 문제로 잡습니다.
- `credit`, `source_url`, `human_edited`, `notes` — 해당하면 기록.
- `license_checked_on` / `attribution_required` — 선택 증거 필드:
  라이선스를 마지막으로 확인한 날짜(`YYYY-MM-DD`, 빈 값=미기록)와
  크레딧 표시 의무 여부(`true`/`false`, `null`=미결정). 표시 의무인데
  `credit`가 비어 있으면 `scan`이 문제로 보고합니다. `add`/`update`의
  `--license-checked-on`, `--attribution-required yes/no/unknown` 또는
  같은 이름의 CSV 열로 기록합니다.

## 고지문 초안이 다루는 범위

`STEAM_AI_DISCLOSURE.md`는 사전 생성 AI 콘텐츠(게임에 실려 플레이어가
보거나 듣는 것)를 종류·도구별로 묶어 붙여 넣기용 초안과 그 근거 기록을
만듭니다. 실시간 생성 항목은 따로 확인란을 두어, 게임 실행 중 AI가
콘텐츠를 만드는지, 만든다면 불법 콘텐츠 방지 장치가 무엇인지 적게 합니다.

두 답변이 모두 확정되면 `ai-disclosure.md`가 검토 후 제출할 확정본이며, [steam-release-doctor](https://github.com/sik8h/steam-release-doctor)에 `--ai-disclosure`로 그대로 넘겨 출시 전 검사를 할 수 있습니다.

`ITCH_AI_DISCLOSURE.md`는 같은 장부로 itch.io 고지 필드에 답합니다:
yes/no와 Graphics / Sound / Text & Dialog / Code 영역, 프로젝트 페이지
설명 붙여넣기 초안을 만듭니다. 두 스토어의 분류가 다르므로(Steam은
플레이어가 소비하는 콘텐츠 중심, itch.io는 Code도 물음) 각 스토어는
자기 초안으로 답하세요.

두 스토어 규칙 모두 바뀝니다. 제출 전에 Steamworks 콘텐츠 설문과
itch.io 고지의 현행 문서를 반드시 확인하고, 초안은 직접 고치세요.
이 도구는 법률 자문이 아닙니다.

## Godot 에디터 플러그인 (시제품)

선택 사항인 에디터 래퍼가
[`addons/godot_asset_ledger/`](https://github.com/sik8h/godot-asset-ledger/tree/main/addons/godot_asset_ledger)에 있습니다.
**Asset Ledger** 하단 패널에 **Add**·**Scan**·**Report**·**HTML Report**·**Stats**·**List** 조작을 추가하고, CLI
출력과 종료코드를 패널에 표시합니다. 정본 인터페이스는 위 명령줄
도구이며, 플러그인은 그것을 호출할 뿐입니다.

Godot 4 프로젝트에서 시험하려면:

1. `addons/godot_asset_ledger/`를 프로젝트의 `addons/` 폴더에 복사합니다.
2. `asset_ledger.py`를 프로젝트 루트(`res://asset_ledger.py`)나
   `res://addons/godot_asset_ledger/asset_ledger.py`에 복사합니다.
3. **프로젝트 → 프로젝트 설정 → 플러그인**에서
   **Godot Asset Ledger**를 켭니다.
4. **Asset Ledger** 하단 패널을 엽니다. **Python** 칸을 비우면
   Windows에서는 `python`, 그 외에서는 `python3`를 쓰며, 실행 파일
   이름이나 절대 경로를 직접 넣을 수도 있습니다. **Script** 칸을
   비우면 `asset_ledger.py`를 자동으로 찾고, `res://` 경로 또는
   절대 경로를 직접 넣을 수도 있습니다. 두 값은 에디터 설정에
   저장됩니다.
5. 에셋을 기록하려면 프로젝트 상대 경로·폴더·glob(`res://` 접두사도
   가능)을 넣고 **Origin**을 고른 뒤 **License**를 입력하고 **Add**를
   누릅니다(Path나 License 칸에서 Enter를 눌러도 됩니다). 결과는 패널
   출력에 표시됩니다.
6. **Scan**을 눌러 프로젝트를 검사하거나, **Report**를 눌러 프로젝트
   루트에 `STEAM_AI_DISCLOSURE.md`, `ITCH_AI_DISCLOSURE.md`, `CREDITS.md`, `AUDIT.md`를
   생성합니다. **HTML Report**는 대신 프로젝트 루트에 단일 파일
   `ASSET_LEDGER_REPORT.html`을 생성하고 경로를 패널에 표시하며,
   **Open HTML** 버튼이 활성화돼 브라우저로 열 수 있습니다.
   **Stats**는 장부 통계(항목 수, 출처·종류·도구·라이선스 분포, AI
   비율, 파일 커버리지)를 패널 출력에 표시합니다. **List**는 장부 항목
   전체(경로·종류·출처·도구·라이선스)를 패널 출력에 표시합니다.

Python 3.9 이상이 설치돼 있어야 합니다. 시제품이라 `OS.execute`로
명령을 실행하므로 CLI가 끝날 때까지 에디터가 기다립니다. 장부 생성과
편집은 당분간 CLI(`init`, `export-csv`, 패널에 없는 `--tool`·`--model`
같은 `add` 옵션)로 하세요.

## 자주 묻는 질문

**법률 자문인가요?**
아닙니다. 이 도구는 본인이 기록한 내용을 문서 초안으로 바꿀 뿐입니다.
Steam 규칙이나 라이선스를 대신 해석하지 않으며, 특정 에셋을 출시해도
되는지 판단해 주지 않습니다. 애매한 경우는 Steamworks 현행 문서를
확인하고, 필요하면 변호사와 상담하세요.

**Steamworks에 자동으로 제출하나요?**
아닙니다. Steamworks에 접속하지 않고, 자격증명을 보관하지 않으며,
아무것도 제출하지 않습니다. `report`는 로컬에 Markdown 파일만 만들고,
초안은 직접 읽고 고쳐서 콘텐츠 설문에 붙여 넣으셔야 합니다.

**기록된 라이선스가 진짜인지 확인하나요?**
아닙니다. `scan`은 라이선스 칸이 채워졌는지만 검사하고, 그 내용이
사실인지는 검사하지 않습니다. 영수증·라이선스 원문·도구 약관 같은
근거를 보관하는 일은 여전히 본인 몫입니다.

**Godot 에디터 플러그인인가요?**
핵심 도구는 에디터 밖에서 프로젝트 폴더를 읽는 독립 명령줄
프로그램입니다. 선택 사항인 시제품 에디터 래퍼가
`addons/godot_asset_ledger/`에 들어 있으며, 하단 패널에서 CLI의
`add`·`scan`·`report` 명령을 실행합니다.

**기존 프로젝트에는 어떻게 도입하나요?**
`init` 후 `scan`을 실행하면 기록 없는 에셋 파일이 전부 나열되어, 남은
작업 목록을 한 번에 볼 수 있습니다. `add`로 폴더 단위로 기록하고
(크고 균일한 폴더는 `--as-glob`), `scan`이 통과할 때까지 반복한 뒤
`asset-ledger.json`을 프로젝트와 함께 커밋하세요. 그다음부터는 새
에셋이 들어올 때마다 기록을 추가하고, CI에서 `scan`을 돌려 기록 없는
에셋이 빌드를 실패시키게 하면 됩니다.

## 한계

- 탐지는 파일 확장자와 경로만으로 합니다. 에셋 내용을 읽지 않으므로
  파일이 실제로 AI로 만들어졌는지는 알 수 없고, 특이한 확장자의
  에셋은 직접 기록하지 않으면 놓칩니다.
- 장부의 완성도는 기록의 완성도와 같습니다. `scan` 통과는 탐지된 모든
  파일에 채워진 기록이 있다는 뜻이지, 기록이 옳다거나 고지가 완전하다는
  뜻이 아닙니다.
- 고지문 초안은 양식을 만들 당시 이해한 사전 생성/실시간 생성 구분을
  따릅니다. Steam 문구는 시간이 지나며 바뀌고, 공개 문서로 명확히
  정해지지 않은 경우도 있으므로, 초안은 출발점으로만 쓰고 제출 전에
  현행 Steamworks 콘텐츠 설문과 대조하세요.
- 프로젝트 폴더 밖에 있는 상점 페이지·홍보 에셋은 장부에 직접 기록한
  경우에만 다뤄집니다.

## 개발

```sh
python -m unittest discover -s tests -v
```

## 라이선스

MIT. [LICENSE](https://github.com/sik8h/godot-asset-ledger/blob/main/LICENSE)를 보세요. English: [README.md](https://github.com/sik8h/godot-asset-ledger/blob/main/README.md).
