# godot-asset-ledger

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
| `add <파일\|폴더\|glob>...` | 에셋 기록. 폴더는 안의 에셋 파일을 전부 추가하고, `--as-glob`을 주면 `폴더/**` 한 줄로 기록합니다. 중복은 건너뜁니다. |
| `scan [project]` | 장부와 프로젝트 대조 검사. 문제 있으면 종료코드 1. `--json` 기계용 출력, `--exclude 패턴`(반복 가능) 추가 제외. |
| `report [project]` | `STEAM_AI_DISCLOSURE.md`, `CREDITS.md`, `AUDIT.md` 생성 (`--out 폴더`로 위치 지정). 검사에서 문제가 나와도 파일은 생성되며, 문제 있으면 종료코드 1, 통과하면 0. |

모든 명령에 `--help`가 있고, `--version`으로 버전을 봅니다.

에셋 파일은 확장자로 찾습니다: `png jpg jpeg webp svg tga bmp hdr exr`
(텍스처), `glb gltf obj fbx stl dae`(모델), `wav ogg mp3 flac opus`(오디오),
`ttf otf`(폰트). `.godot/`와 `.git/`는 검사에서 항상 제외됩니다.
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
- `kind` — `texture`, `model`, `audio`, `font`, `other`, `mixed`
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

## 개발

```sh
python -m unittest discover -s tests -v
```

## 라이선스

MIT. [LICENSE](LICENSE)를 보세요. English: [README.md](README.md).
