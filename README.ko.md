# godot-asset-ledger

[English](README.md) · [한국어](README.ko.md) · [日本語](README.ja.md) · [简体中文](README.zh.md) · [Español](README.es.md)

Godot 게임에 들어간 에셋마다 출처를 기록하는 장부 도구입니다. 장부에서
Steam AI 고지문 초안, 크레딧·라이선스 목록, 누락 검사 보고서를 자동으로
뽑아냅니다.

Steam은 출시하는 모든 게임에 AI 생성 콘텐츠가 무엇인지 설문으로 묻습니다.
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
    --origin third-party --license "CC-BY 4.0" \
    --credit "Music by Example" --source-url "https://example.com/theme"
python /path/to/asset_ledger.py add "assets/ui/**" --origin self-made \
    --license "All rights reserved (own work)"

# 3. 검사: 장부에 없는 파일, 라이선스 빈 기록, AI인데 도구·모델이 빈
#    기록, 없는 파일을 가리키는 기록, 같은 경로 중복 기록. 문제가 있으면
#    종료코드 1이라 CI에 그대로 넣을 수 있습니다.
python /path/to/asset_ledger.py scan .

# 4. STEAM_AI_DISCLOSURE.md, CREDITS.md, AUDIT.md 생성.
#    검사에서 문제가 나와도 파일은 생성되지만, 그 경우 종료코드는
#    1입니다(검사 통과 시 0).
python /path/to/asset_ledger.py report .
```

먼저 동봉된 예제로 시험해 보세요.

```sh
cd example-project
python ../asset_ledger.py scan .
python ../asset_ledger.py report .
```

## 명령

| 명령 | 하는 일 |
|---|---|
| `init [project]` | 빈 `asset-ledger.json` 생성 (`--force`로 덮어쓰기). |
| `add <파일\|폴더\|glob>...` | 에셋 기록. 폴더는 안의 에셋 파일을 전부 추가하고, `--as-glob`을 주면 `폴더/**` 한 줄로 기록합니다. 중복은 건너뜁니다. `--from-csv 파일`은 `export-csv`로 뽑은 CSV 행을 가져옵니다(빈 칸은 다른 `add` 옵션으로 채움). |
| `export-csv [project]` | 장부를 스프레드시트 편집용 CSV로 내보내기 (`--out 파일`, 기본 `asset-ledger.csv`, `-`는 표준출력). `add --from-csv`로 다시 가져옵니다. 파일 맨 앞에 UTF-8 BOM이 붙어 있어 엑셀에서 한글 등 비ASCII 문자가 깨지지 않으며, `add --from-csv`는 BOM이 있어도 없어도 읽습니다. |
| `scan [project]` | 장부와 프로젝트 대조 검사. 문제 있으면 종료코드 1. `--json` 기계용 출력, `--exclude 패턴`(반복 가능) 추가 제외. |
| `report [project]` | `STEAM_AI_DISCLOSURE.md`, `CREDITS.md`, `AUDIT.md` 생성 (`--out 폴더`로 위치 지정). 검사에서 문제가 나와도 파일은 생성되며, 문제 있으면 종료코드 1, 통과하면 0. |

모든 명령에 `--help`가 있고, `--version`으로 버전을 봅니다.

에셋 파일은 확장자로 찾습니다: `png jpg jpeg webp svg tga bmp hdr exr`
(텍스처), `glb gltf obj fbx stl dae`(모델), `wav ogg mp3 flac opus`(오디오),
`ttf otf`(폰트), `po translation`(현지화). `txt`/`md`는 검사 대상이 아니지만(메모가 검사를 가득 채움) 명시적으로 추가하면 `text`로 판정됩니다. 게임에 실리는 `csv`/`json` 서사·현지화 데이터는 `--kind text` 또는 `--kind localization`으로 명시해 기록하세요. `.godot/`와 `.git/`는 검사에서 항상 제외됩니다.
`--exclude`에 슬래시 없는 이름(예: `--exclude vendor`)을 주면 깊이와
무관하게 그 이름의 폴더를 제외하므로 `a/vendor/`도 제외됩니다.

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

## 고지문 초안이 다루는 범위

`STEAM_AI_DISCLOSURE.md`는 사전 생성 AI 콘텐츠(게임에 실려 플레이어가
보거나 듣는 것)를 종류·도구별로 묶어 붙여 넣기용 초안과 그 근거 기록을
만듭니다. 실시간 생성 항목은 따로 확인란을 두어, 게임 실행 중 AI가
콘텐츠를 만드는지, 만든다면 불법 콘텐츠 방지 장치가 무엇인지 적게 합니다.

Steam 규칙은 바뀝니다. 제출 전에 Steamworks 콘텐츠 설문의 현행 문서를
반드시 확인하고, 초안은 직접 고치세요. 이 도구는 법률 자문이 아닙니다.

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
아닙니다. 에디터 밖에서 프로젝트 폴더를 읽는 독립 명령줄 도구입니다.
켜야 할 에디터 패널이나 플러그인이 없고, 이 도구의 어떤 부분도 게임에
실리지 않습니다.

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

MIT. [LICENSE](LICENSE)를 보세요. English: [README.md](README.md).
