# godot-asset-ledger

[English](https://github.com/sik8h/godot-asset-ledger/blob/main/README.md) · [한국어](https://github.com/sik8h/godot-asset-ledger/blob/main/README.ko.md) · [日本語](https://github.com/sik8h/godot-asset-ledger/blob/main/README.ja.md) · [简体中文](https://github.com/sik8h/godot-asset-ledger/blob/main/README.zh.md) · [Español](https://github.com/sik8h/godot-asset-ledger/blob/main/README.es.md)

Registra de dónde vino cada recurso de tu juego en Godot y convierte
ese registro en borradores de divulgación de IA para Steam e itch.io, una lista
de créditos y un informe de auditoría.

Steam e itch.io piden a cada juego que se publica que declare, con
categorías distintas, qué contenido generado por IA incluye. Responder de memoria en el momento de enviar
es como las divulgaciones salen mal. Esta herramienta mantiene un
registro JSON simple (`asset-ledger.json`) dentro de tu proyecto: para
cada recurso (o grupo de recursos con un glob) anotas qué es, si lo
hizo una IA, con qué herramienta y modelo, su licencia y su línea de
crédito. Al publicar, el registro genera los documentos que exige la
semana de envío.

- **Un solo archivo, solo la biblioteca estándar de Python.** Sin
  dependencias, sin cuenta, sin nube, sin telemetría.
- **Nunca toca Steamworks.** No guarda credenciales ni envía nada.
  Lees el borrador, lo editas y lo pegas tú mismo.
- **Solo informa de tus registros, nada más.** No verifica que una
  licencia registrada sea auténtica y no es asesoramiento legal.

## Inicio rápido (3 minutos)

Requiere Python 3.9 o superior. Clona o descarga este repositorio y,
desde el directorio de tu proyecto de Godot:

```sh
# 1. Crear el registro
python /path/to/asset_ledger.py init .

# 2. Registrar recursos (archivo, carpeta completa o un glob)
python /path/to/asset_ledger.py add assets/textures --origin ai-generated \
    --tool Tripo --model v2.5 --license "Commercial use (tool terms)"
python /path/to/asset_ledger.py add assets/music/theme.ogg \
    --origin third-party --license "CC-BY-4.0" \
    --credit "Music by Example" --source-url "https://example.com/theme"
python /path/to/asset_ledger.py add "assets/ui/**" --origin self-made \
    --license "All rights reserved (own work)"

# 3. Auditar: archivos sin registrar, licencias vacías, registros de IA
#    sin herramienta/modelo, registros que apuntan a archivos que no
#    existen y registros duplicados. Código de salida 1 si hay
#    problemas, así que encaja directamente en CI.
python /path/to/asset_ledger.py scan .

# 4. Generar STEAM_AI_DISCLOSURE.md, ITCH_AI_DISCLOSURE.md, CREDITS.md y AUDIT.md.
#    Los archivos se escriben aunque la auditoría falle, pero en ese
#    caso el código de salida es 1 (0 si la auditoría pasa).
python /path/to/asset_ledger.py report .
```

Pruébalo primero con el ejemplo incluido (sus archivos de recursos son
marcadores de texto; la herramienta sigue rutas y registros de
procedencia y nunca lee el contenido de los recursos):

```sh
cd example-project
python ../asset_ledger.py scan .
python ../asset_ledger.py report .
```

## Comandos

| Comando | Qué hace |
|---|---|
| `init [project]` | Crea un `asset-ledger.json` vacío (`--force` para sobrescribir). `--scan` lo prellena desde los archivos de recursos del proyecto, agrupados por carpeta como entradas glob (origen `third-party`, licencia en blanco, notas TODO por revisar); `--exclude PATRÓN` como en `scan`. |
| `add <archivo\|carpeta\|glob>...` | Registra recursos. Una carpeta añade todos los archivos de recursos que contiene; `--as-glob` la registra como una sola entrada `carpeta/**`. Los duplicados se omiten. `--from-csv ARCHIVO` importa filas de un CSV escrito por `export-csv` (las celdas vacías se completan con las demás opciones de `add`). `--from-attribution ARCHIVO` importa registros desde una tabla Markdown existente, como un `ATTRIBUTION.md` (`File|Source|Author|License` y variantes habituales); los duplicados se omiten y las filas que no se pueden interpretar se informan por número de línea, con código de salida 1. |
| `export-csv [project]` | Exporta el registro a CSV para editarlo en una hoja de cálculo (`--out ARCHIVO`, por defecto `asset-ledger.csv`; `-` para la salida estándar). Se reimporta con `add --from-csv`. |
| `scan [project]` | Audita el proyecto contra el registro. Código de salida 1 si encuentra problemas. `--json` para salida legible por máquina, `--exclude PATRÓN` (repetible) para exclusiones extra. `--format github` imprime anotaciones `::error` de GitHub Actions (una por problema) para CI. Las licencias cercanas a uno de los 109 identificadores SPDX reconocidos (más 19 identificadores de excepción `WITH`) pero no exactas (p. ej. `MIT License`, `CC BY`, `GPL-3.0`) generan un aviso con la grafía sugerida; `--strict-license` cuenta esos avisos como problemas (código de salida 1). `--write-baseline ARCHIVO` registra los problemas actuales como conocidos en JSON y termina con código de salida 0; después, `--baseline ARCHIVO` informa de los problemas conocidos sin hacer fallar la auditoría, solo falla con problemas nuevos (código de salida 1) e informa de los problemas desaparecidos como resueltos. Las entradas glob que coinciden con archivos pero no con ningún archivo de recurso producen una advertencia (nunca un fallo; `empty_entries` en `--json`, `::warning` en formato GitHub, registrado en las líneas base). El encabezado muestra solo el nombre de la carpeta del proyecto; `--show-path` muestra la ruta completa y `--no-show-path` anula la configuración. |
| `report [project]` | Escribe `STEAM_AI_DISCLOSURE.md`, `ITCH_AI_DISCLOSURE.md`, `CREDITS.md` y `AUDIT.md` (`--out DIR` para elegir dónde). Los archivos se escriben aunque la auditoría falle; código de salida 1 si hay problemas, 0 si pasa. Con `--format html` escribe un único archivo autocontenido `ASSET_LEDGER_REPORT.html` (auditoría, lista de entradas y resumen de divulgación de IA; sin recursos externos) en lugar de los cuatro archivos Markdown. Con `--format json` escribe un único archivo `ASSET_LEDGER_REPORT.json` (auditoría con versión de esquema, estadísticas, resumen de divulgación de IA y lista de entradas) para scripts y CI, en lugar de los cuatro archivos Markdown. `--no-notes` omite las notas del registro en todos los formatos; sin él, las notas con marcas TODO imprimen una advertencia en stderr. Las entradas glob muestran cuántos archivos reales cubren, y las entradas `kind: mixed` muestran una distribución estimada por tipo según la extensión. Con ambas respuestas confirmadas, `--live-generated yes|no` y `--store-ai yes|no` (además de `--guardrails TEXT` si la generación en vivo es `yes` y `--store-ai-details TEXT` si la IA de la tienda es `yes`), también escribe la versión confirmada `ai-disclosure.md`, sin marcadores de lista de comprobación; sin ambas respuestas, solo escribe el borrador de trabajo. En `--format json`, `ai_disclosure` también incluye los campos de respuestas confirmadas `live_generated`, `store_ai`, `guardrails` y `store_ai_details` (`null` cuando no están confirmadas). `ITCH_AI_DISCLOSURE.md` asigna las entradas de IA registradas a las áreas Graphics / Sound / Text & Dialog de itch.io (font/other y las entradas mixed sin distribución conocida se listan como pendientes de categoría manual, nunca se adivinan). Code no se registra en el registro: respóndelo con `--itch-code yes|no` (o la clave de configuración `itch_code`); sin respuesta queda como elemento de confirmación. El informe JSON lleva las mismas respuestas en `itch_disclosure`. El bloque listo para pegar se retiene hasta responder Code y asignar cada elemento de categoría manual, para no afirmar antes de tiempo una lista completa de áreas; mientras `unmapped_paths` no esté vacío, las categorías de recursos sin decidir son `null`, no `false`. `--format html` lleva el mismo resumen de itch.io, incluida la respuesta de `--itch-code`. |
| `merge OTRO_REGISTRO` | Fusiona otro registro en el de este proyecto: las rutas nuevas se añaden, las entradas idénticas se omiten y los conflictos de la misma ruta se informan conservando la entrada existente (código de salida 1 si hay algún conflicto). `--dry-run` informa sin escribir; `--json` para salida legible por máquina. |
| `diff OTRO_REGISTRO` | Compara otro registro con el de este proyecto sin escribir: entradas solo en el otro, solo en este y cambios campo a campo. Código de salida 0 si son idénticos, 1 si difieren; `--json` para salida legible por máquina. |
| `remove <ruta>...` | Elimina entradas registradas por ruta o glob (coincidencia exacta o, en su defecto, sin distinguir mayúsculas). Las rutas que no están en el registro generan un aviso (código de salida 1), pero las registradas se eliminan igualmente. `--dry-run` informa sin escribir. |
| `update <ruta>` | Cambia campos de una entrada registrada: `--new-path`, `--kind`, `--origin`, `--tool`, `--model`, `--license`, `--credit`, `--source-url`, `--human-edited`/`--no-human-edited`, `--notes`. Solo cambian las opciones indicadas; una cadena vacía (`''`) limpia un campo de texto. `--dry-run` informa sin escribir. |
| `list [project]` | Lista las entradas registradas en una tabla, con el recuento mostrado/total. Los filtros se combinan: `--origin`, `--kind`, `--tool TEXTO` y `--license TEXTO` (subcadena sin distinción de mayúsculas), `--missing-license`, `--ai` (solo orígenes de IA) y los filtros de evidencia `--missing-credit` (credit vacío), `--attribution-required yes|no|unknown` (`unknown` = sin decidir) y `--missing-license-checked-on` (sin fecha de comprobación de licencia registrada). `--json` imprime `{count, total, entries}`. |
| `stats [project]` | Muestra estadísticas del registro: número de entradas, distribución por origen/tipo/herramienta/licencia, proporción de IA, proporción editada por humanos y cobertura de archivos. Solo informativo (código 0 aunque la cobertura sea incompleta); `--json` para salida legible por máquina, `--exclude PATRÓN` como en `scan`. Las proporciones se muestran por entradas y por archivos (`by_file`, `ai_files`, `ai_file_share` en `--json`), y la distribución por tipo también tiene versión por archivos (`by_kind_files`) que divide las entradas `mixed` por tipo estimado. |
| `completion bash\|zsh\|powershell` | Imprime un script de autocompletado para el shell elegido (comandos, opciones y valores). Las instrucciones de instalación están en el comentario inicial del script. |

`--help` funciona en cada comando; `--version` muestra la versión.

Los valores predeterminados opcionales pueden ir en `asset-ledger.config.json`, en la raíz del proyecto: `exclude` (lista de nombres de directorio/globs), `strict_license` (`true`/`false`, predeterminado de `scan`) y `report_format` (`md`, `html` o `json`, predeterminado de `report`). Las opciones de línea de comandos tienen prioridad, excepto `--exclude`, que se añade a la lista de la configuración. Las claves desconocidas o los tipos incorrectos son un error (código 2), no se ignoran en silencio. `show_path` (`true`/`false`) define si los encabezados de `scan`/`stats` muestran la ruta completa del proyecto en lugar de solo el nombre de la carpeta. `live_generated`/`store_ai` (`true`/`false`) y `guardrails`/`store_ai_details` (cadenas) proporcionan las respuestas confirmadas de divulgación de Steam, e `itch_code` (`true`/`false`) la respuesta confirmada de Code de itch.io; las opciones de línea de comandos tienen prioridad.

Todas las escrituras de archivos son atómicas y un registro mal formado se rechaza antes de escribir nada, así que un comando que falla nunca trunca tu registro existente.

Los archivos de recursos se detectan por extensión: `png jpg jpeg webp
svg tga bmp hdr exr` (textura), `glb gltf obj fbx stl dae` (modelo),
`wav ogg mp3 flac opus` (audio), `ttf otf` (fuente), `po translation` (localización). `txt`/`md` no se escanean (las notas inundarían cada escaneo), pero se detectan como `text` al añadirlos explícitamente; registra los datos `csv`/`json` de narrativa o localización que se incluyan en el juego con `--kind text` o `--kind localization`. `.godot/` y
`.git/` siempre se excluyen de los escaneos. Un patrón `--exclude` sin
barra (p. ej. `--exclude vendor`) coincide con ese nombre a cualquier
profundidad, así que también excluye `a/vendor/`.

`report`, `export-csv` y `scan --write-baseline` nunca reemplazan un archivo que no escribieron, como un `CREDITS.md` hecho a mano: se detienen con código de salida 2 y no tocan ningún archivo. Regenerar salidas anteriores funciona como siempre; usa `--force` para reemplazarlo de todos modos.

### Ejemplo de salida

Salida real del `example-project/` incluido (6 entradas, 6 archivos de recursos). Una auditoría sin problemas termina con código 0; el mismo proyecto con un archivo sin registrar añadido termina con código 1, así que CI falla hasta registrarlo.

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

`report` escribe `STEAM_AI_DISCLOSURE.md`, `ITCH_AI_DISCLOSURE.md`, `CREDITS.md` y `AUDIT.md`; el bloque listo para pegar del borrador de divulgación dice:

```text
This game contains content created with the help of AI tools that ships with the game and is consumed by players, in the following areas:

- model assets (1 recorded item(s): 1 AI-generated), created with the help of ExampleGen3D (model(s): v2.5).
- texture assets (2 recorded item(s): 1 AI-generated, 1 AI-assisted), created with the help of ExampleGen (model(s): v1); 1 item(s) were further edited by a human before shipping.

All content created with the help of AI tools was reviewed by the developer before release and follows the same content rules as the rest of the game.

The game contains no illegal or infringing content, and its store page and marketing materials accurately represent the game.
```

## Formato del registro

`asset-ledger.json` está pensado para guardarse en el control de
versiones junto al proyecto:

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

- `path` — una ruta de archivo relativa al proyecto o un glob (`*`,
  `?`, `[...]`, `**` para cualquier profundidad).
- `kind` — `texture`, `model`, `audio`, `font`, `text`, `localization`, `other` o `mixed`
  (detectado automáticamente por la extensión al añadir).
- `origin` — `ai-generated` (generado por IA), `ai-assisted`
  (asistido por IA), `self-made` (hecho por ti) o `third-party`
  (recurso externo).
- `tool` / `model` — obligatorios según `scan` para orígenes de IA.
- `license` — obligatoria según `scan` para cada registro.
- `credit`, `source_url`, `human_edited`, `notes` — según corresponda.
- `license_checked_on` / `attribution_required` — campos de evidencia
  opcionales: la fecha (`YYYY-MM-DD`) en que comprobaste la licencia por
  última vez (vacío = sin registrar) y si hay que mostrar el crédito
  (`true`/`false`, `null` = sin decidir). Si el crédito es obligatorio pero
  `credit` está vacío, `scan` lo reporta como problema. Se registran con
  `--license-checked-on` y `--attribution-required yes/no/unknown` en
  `add`/`update`, o con las columnas CSV del mismo nombre.

## Qué cubre el borrador de divulgación

`STEAM_AI_DISCLOSURE.md` agrupa el contenido de IA pregenerado
(recursos que se incluyen en el juego y que los jugadores ven u oyen)
por tipo y herramienta, y produce un borrador listo para pegar junto
con los registros que lo respaldan. Una sección aparte de generación
en vivo te pide confirmar si el juego genera contenido con IA mientras
se ejecuta y, si es así, describir las medidas que impiden contenido
ilegal.

Cuando ambas respuestas están confirmadas, `ai-disclosure.md` es la divulgación final para revisar y enviar; también puede pasarse tal cual a [steam-release-doctor](https://github.com/sik8h/steam-release-doctor) con `--ai-disclosure` para una comprobación previa al lanzamiento.

Las reglas de Steam cambian. Consulta siempre la documentación
vigente de la encuesta de contenido de Steamworks antes de enviar y
edita el borrador tú mismo. Esta herramienta no es asesoramiento legal.

## Complemento del editor de Godot (prototipo)

Un envoltorio opcional para el editor vive en
[`addons/godot_asset_ledger/`](https://github.com/sik8h/godot-asset-ledger/tree/main/addons/godot_asset_ledger). Añade un
panel inferior **Asset Ledger** con controles **Add**, **Scan**, **Report**, **HTML Report**, **Stats** y **List**, y
muestra la salida y el código de salida de la CLI en el panel. La
herramienta de línea de comandos anterior sigue siendo la interfaz
principal; el complemento solo la llama.

Para probarlo en un proyecto de Godot 4:

1. Copia `addons/godot_asset_ledger/` en la carpeta `addons/` de tu
   proyecto.
2. Copia `asset_ledger.py` en la raíz del proyecto
   (`res://asset_ledger.py`) o en
   `res://addons/godot_asset_ledger/asset_ledger.py`.
3. Activa **Godot Asset Ledger** en
   **Proyecto → Configuración del proyecto → Complementos**.
4. Abre el panel inferior **Asset Ledger**. Deja **Python** vacío para
   usar `python` en Windows o `python3` en el resto, o escribe un
   nombre de ejecutable o una ruta absoluta. Deja **Script** vacío para
   detectar `asset_ledger.py` automáticamente, o escribe su ruta
   `res://` o absoluta. Ambos valores se guardan en los ajustes del
   editor.
5. Para registrar un recurso, escribe su ruta relativa al proyecto,
   carpeta o glob (se acepta el prefijo `res://`), elige un **Origin**,
   escribe una **License** y haz clic en **Add** (o pulsa Enter en el
   campo Path o License). El resultado aparece en la salida del panel.
6. Haz clic en **Scan** para auditar el proyecto, o en **Report** para
   generar `STEAM_AI_DISCLOSURE.md`, `ITCH_AI_DISCLOSURE.md`, `CREDITS.md` y `AUDIT.md` en la
   raíz del proyecto. **HTML Report** genera en su lugar un único
   archivo autocontenido `ASSET_LEDGER_REPORT.html` en la raíz del
   proyecto, muestra su ruta en el panel y activa **Open HTML** para
   abrirlo en el navegador. **Stats** muestra las estadísticas del
   registro (número de entradas, distribución por origen/tipo/herramienta/
   licencia, proporción de IA y cobertura de archivos) en la salida del
   panel. **List** muestra todas las entradas del registro (ruta, tipo,
   origen, herramienta, licencia) en la salida del panel.

Debe estar instalado Python 3.9+. Es un prototipo: los comandos se
ejecutan mediante `OS.execute`, así que el editor espera hasta que la
CLI termina. Por ahora crea y edita el registro con la CLI (`init`,
`export-csv` y las opciones de `add` que el panel no expone, como
`--tool`/`--model`).

## Preguntas frecuentes

**¿Esto es asesoramiento legal?**
No. La herramienta convierte tus propios registros en documentos
borrador. No interpreta por ti las reglas de Steam ni ninguna
licencia, y no puede decirte si un recurso concreto puede
publicarse. En los casos dudosos, consulta la documentación
vigente de Steamworks y, si hace falta, a un abogado.

**¿Envía algo a Steamworks automáticamente?**
No. Nunca se conecta a Steamworks, no guarda credenciales y no
envía nada. `report` solo escribe archivos Markdown en local;
tú lees el borrador, lo editas y lo pegas en la encuesta de
contenido.

**¿Verifica que una licencia registrada sea auténtica?**
No. `scan` comprueba que el campo de licencia esté rellenado,
no que la afirmación sea cierta. Guardar las pruebas detrás de
cada registro (recibos, textos de licencia, términos de la
herramienta) sigue siendo tu trabajo.

**¿Es un complemento del editor de Godot?**
El núcleo es un programa de línea de comandos independiente que lee la
carpeta de tu proyecto desde fuera del editor. Se incluye un envoltorio
opcional en prototipo para el editor en
`addons/godot_asset_ledger/`; solo ejecuta los comandos `add`, `scan` y
`report` de la CLI desde un panel inferior.

**¿Cómo lo adopto en un proyecto existente?**
Ejecuta `init` y después `scan`: todos los archivos de recursos
sin registro aparecerán en una lista, con lo que verás todo el
trabajo pendiente de una vez. Registra los recursos carpeta a
carpeta con `add` (usa `--as-glob` para carpetas grandes y
uniformes), repite `scan` hasta que pase y guarda
`asset-ledger.json` en el repositorio junto al proyecto. A
partir de ahí, añade un registro cada vez que entre un recurso
nuevo y ejecuta `scan` en CI para que los recursos sin registrar
hagan fallar la compilación.

## Limitaciones

- La detección se basa solo en la extensión y la ruta del
  archivo. La herramienta nunca lee el contenido de los
  recursos, así que no puede saber si un archivo fue hecho
  realmente con IA, y los recursos con extensiones poco
  habituales se pasan por alto si no los registras a mano.
- El registro es tan completo como tus anotaciones. Que `scan`
  pase significa que cada archivo detectado tiene un registro
  rellenado, no que los registros sean correctos ni que tu
  divulgación esté completa.
- El borrador de divulgación sigue la división entre contenido
  pregenerado y generado en vivo tal como se entendía cuando se
  escribió la plantilla. La redacción de Steam cambia con el
  tiempo y algunos casos no están claros en la documentación
  pública, así que trata el borrador como un punto de partida y
  verifícalo con la encuesta de contenido vigente de Steamworks
  antes de enviarlo.
- Los recursos de la página de la tienda y de marketing que
  viven fuera de la carpeta del proyecto solo quedan cubiertos
  si los registras tú mismo en el registro.

## Desarrollo

```sh
python -m unittest discover -s tests -v
```

## Licencia

MIT. Consulta [LICENSE](https://github.com/sik8h/godot-asset-ledger/blob/main/LICENSE).
