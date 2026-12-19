# Cambios de LabForense 0.4.2 respecto de la 0.4.1

Base: el ZIP `LabForense-0.4.1.zip` que entregaste (SHA-256 `fe46e6f56e0c489a9727f0a1c74a0734c4b3edb07849333bdcec6798affd8fb9`; sus 42 hashes declarados coincidieron al recibirlo). Fecha: 15 de diciembre de 2026 (revisión final del código: 18 de diciembre).

## En una frase

La 0.4.2 corrige tres defectos que reproduje ejecutando la 0.4.0/0.4.1 y añade lo mínimo que faltaba para trabajar un documento largo sin salir de la aplicación: lector con cita exacta, avisos de lo que la extracción no recupera y una matriz de afirmaciones con revisión de huecos. No cambia el esquema de la base, el formato de la bitácora ni el del ancla, las dependencias ni el arranque.

## Qué se comprobó y dónde

Todo lo marcado «ejecutado» lo corrí yo en un entorno de pruebas en la nube (Linux, Python 3.13.18, Streamlit 1.68.0, DuckDB 2.0.0, PyArrow 26.0.1, python-docx 1.2.0, pypdf 5.9.0, pytest 9.0.2). **No se ejecutó en tu Codespace** (Python 3.14.2 según tu `VALIDACION.md`). Lo marcado «leído» es lectura del código, sin ejecutarlo. Detalle en `VALIDACION.md`.

## 1. Defectos corregidos

| # | Defecto | Evidencia | Corrección | Archivos |
|---|---|---|---|---|
| 1 | Si `LABFORENSE_DATA` apunta a la carpeta de datos de otra aplicación (la 0.3 y derivadas guardan `labforense.sqlite3` y `proyectos/`), la 0.4.0 y la 0.4.1 abrían esa base y le añadían tablas sin avisar. | Ejecutado con el código 0.3 recuperado en `legacy_0_3/` (ancestro de B, no B mismo): la huella de la base cambió (`6222fab8…` → `73743f46…`), se añadieron 15 objetos, se crearon `projects/`, `backups/` e `imports/`, y la segunda apertura falló con `KeyError 'questions'`. En la 0.4.2 la misma prueba rechaza la carpeta y la base queda con la misma huella. | `Store` comprueba, antes de crear nada, que una base existente sea suya (tabla `schema_meta`). Si no lo es, o no es SQLite, lanza un error explicado y no escribe. Una base vacía o de 0 bytes se inicializa como nueva. | `app/store.py`, `app/main.py` |
| 2 | Los números de un JSON se leían como `float`: `10000000000000001.30` pasaba a `1.0000000000000002e+16` y `0.30` a `0.3`. Además el JSON de resultado `{"columnas": […], "filas": […]}` se convertía en una tabla de 2 columnas por 1 fila. | Ejecutado con la 0.4.1: pérdida de dígitos y estructura. En la 0.4.2 el mismo resultado queda en 7 columnas por 2 filas y cada dígito se conserva. | `json.loads(..., parse_float=Decimal)`; el JSON `columnas`/`filas` se lee como tabla; una lista bajo la clave `eventos` (bitácora exportada) da una fila por evento. Si las filas son irregulares se usa el lector general, como antes. | `app/tabular.py` |
| 3 | Un TXT que no está en UTF-8 (por ejemplo, Windows-1252) mostraba al extraer solo el mensaje técnico del códec, sin decir qué hacer. | Ejecutado con la 0.4.1: `'utf-8' codec can't decode byte 0xf1 in position 2: invalid continuation byte` (la interfaz lo muestra tal cual). | Error claro: dice que no es UTF-8, en qué posición, que el original no se tocó y que hay que incorporar una copia UTF-8 como archivo nuevo. | `app/documents.py` |

## 2. Funciones añadidas

| # | Función | Para qué | Archivos |
|---|---|---|---|
| 4 | **Lector del texto extraído** (pestaña «Archivos y documentos»). Líneas numeradas como `sed -n 'Np'`, búsqueda sin distinguir mayúsculas pero distinguiendo tildes (si no halla nada y sí ignorando las tildes, lo avisa), salto a una coincidencia o a una línea, «Anterior / Siguiente», descarga del TXT derivado (bytes idénticos a los registrados) y cita con localizador (líneas y, si el texto trae marcas de página, página), SHA-256 del original y SHA-256 del derivado. El fragmento puede vincularse como evidencia de una afirmación; el localizador queda guardado. Antes de mostrar nada verifica el SHA-256 del original y el del derivado; si alguno no coincide, se niega. | En la 0.4.1, tras extraer solo aparecía «Texto extraído: N caracteres» y el texto no se veía (ejecutado). La evaluación de otra IA que adjuntaste (atribuida; no la pude verificar) describe que hubo que leer el TXT con `sed` en la terminal. Con una transcripción real de 68 KB que aportaste (una copia con los mismos bytes y extensión `.txt`, porque la aplicación no admite `.md`) el número de línea de la pantalla coincidió con `sed -n 'Np'` en 9 de 9 líneas comprobadas, pero la búsqueda de `tambien` no encontraba `también` (12 apariciones) y respondía solo «Sin coincidencias»: por eso el lector ahora dice que distingue tildes y avisa cuántas coincidencias habría ignorándolas (ejecutado: `exp11` y `exp12` del paquete de evidencia). | `app/reader.py` (lógica pura), `app/ui_extras.py`, `app/documents.py` (`read_extracted_text`), `app/main.py` |
| 5 | **Avisos de lo que la extracción no recupera.** DOCX: notas al pie y finales, comentarios, encabezados y pies, cuadros de texto, cambios controlados (insertado/eliminado), controles de contenido, numeración automática y tablas (se añaden al final del TXT, no en su posición). PDF: páginas sin texto extraíble. Se muestran al extraer y en el lector, y quedan en el evento `DOCUMENT_TEXT_EXTRACTED` de la bitácora junto con la versión de la aplicación y de la biblioteca. | Ejecutado con python-docx 1.2.0: `paragraph.text` omite notas al pie, comentarios, encabezados, texto insertado, cuadros de texto y números de lista. Es una revisión heurística del paquete: que no haya avisos no garantiza una extracción completa. Si el propio análisis del paquete falla (por ejemplo, una parte interna con el CRC dañado), lo dice con un aviso en lugar de abortar la extracción o de mostrar «sin avisos». En la revisión final medí que mi primer diseño de este análisis tenía coste cuadrático con DOCX hostiles pero bien formados (37 a 45 KB tardaban entre 11 y 123 segundos); el diseño final recorre cada parte una sola vez (menos de 0,2 s con esos mismos archivos; `exp9` en el paquete de evidencia) y 4 pruebas nuevas fallan con el diseño anterior. | `app/documents.py` |
| 6 | **Matriz de afirmaciones y revisión de huecos** (pestaña «Hipótesis y ACH»). Por afirmación: clase A–F, confianza, evidencia que apoya, evidencia que contradice, localizador. Revisión determinista de lo registrado: afirmación sin evidencia, A/B sin evidencia que apoye, corroboración de un solo origen (según el grupo de dependencia que asignas a cada fuente), evidencia a favor y en contra a la vez, clasificación con evidencia contraria, «contradicha» sin evidencia contraria, confianza ALTA sin justificación, ACH con una sola hipótesis o sin evidencia discriminante, archivos sin vincular y datos pendientes. | Ya existían en 0.4.1 las tablas `claims`, `claim_evidence` y `ach_rows`, pero la pestaña mostraba filas planas y el campo `dependency_group` no se usaba (leído en el código). No decide qué vale como prueba ni lee las fuentes. | `app/review.py`, `app/ui_extras.py`, `app/main.py` |
| 7 | **Subtítulos SRT y VTT** aceptados como texto; se extraen sin cambiar un byte. | Fase siguiente anunciada en `CONTEXTO_CONTINUACION.md` (transcripción de video). No interpreta tiempos ni hablantes. | `app/store.py`, `app/documents.py`, `app/main.py` |
| 8 | **Nombre tal como llegó.** El nombre almacenado sigue saneado (tildes, espacios y símbolos pasan a `_`); el nombre original queda en los metadatos del archivo y en el evento `ARTIFACT_INGESTED` (`filename_as_uploaded`), sin partes de ruta. | `Transcripción video Tandazo.txt` se guardaba como `Transcripci_n_video_Tandazo.txt` sin dejar rastro del original. | `app/store.py` |
| 9 | **Texto de la pestaña «Integridad».** Muestra «HASH COINCIDENTE» / «HASH DISTINTO» y una nota: «No acredita autenticidad, autoría, veracidad ni validez jurídica. El registro está en la misma carpeta de datos: guarda el ancla fuera de ella.» | Solo cambia lo que se lee en pantalla. El valor interno sigue siendo `CORRECTO` / `MODIFICADO`; la CLI y las comprobaciones previas al análisis no cambian. | `app/main.py` |

## 3. Qué NO cambia

- Esquema SQLite (misma `schema_meta`), formato de la bitácora encadenada, formato del ancla (`labforense/anchor/1`), códigos de salida de la CLI.
- `requirements.txt`, `requirements-lock.txt`, `iniciar.sh`, `.devcontainer/`, `.gitignore`, `.streamlit/config.toml`, `app/config.py` y `legacy_0_3/`.
- `CONTEXTO_CONTINUACION.md`, `CAMBIOS_0.4.1.md` y `ACTUALIZACION_0.4.1.md` se conservan como historial.
- Comprobado (ejecutado, ambos sentidos): una carpeta de datos creada con la 0.4.1 se abre con la 0.4.2 y al revés, con cadena válida (`VALIDA_SIN_ANCLA`; con un ancla anterior, `VALIDA_CON_ANCLA_PARCIAL` tras eventos nuevos) y originales `CORRECTO`.

## 4. Cambios de comportamiento que conviene conocer

- Una carpeta de datos con una base ajena ya no se abre: la aplicación explica el motivo y se detiene. Usa una carpeta distinta por aplicación y no definas `LABFORENSE_DATA` de forma global.
- Un JSON con números como `0.30` o `10000000000000001.30` ahora se lee con esos dígitos exactos; antes se redondeaban.
- Los eventos nuevos `DOCUMENT_TEXT_EXTRACTED` llevan un campo `extraction`, y `ARTIFACT_INGESTED` puede llevar `filename_as_uploaded`. Un verificador de bitácora de otra versión no necesita entenderlos: la cadena se calcula sobre el texto guardado de cada evento (comprobado con la 0.4.1).
- Un DOCX con una parte interna dañada que python-docx no lee (por ejemplo, un `word/footnotes.xml` huérfano con el CRC alterado) se extrae igualmente y muestra el aviso «No se pudo revisar el paquete DOCX…»; la 0.4.1 lo extraía sin decir nada.
- El lector cuenta líneas separadas por `\n`; un TXT con `\r\n` se guarda normalizado a `\n` en el derivado (ya ocurría en 0.4.1).
- La búsqueda del lector no distingue mayúsculas pero sí tildes: `tambien` no encuentra `también`. Si la búsqueda exacta no halla nada y sí ignorando las tildes (o con la tilde descompuesta), la pantalla lo avisa con el número de coincidencias; lo que se muestra y se cita no cambia.

## 5. Cómo actualizar

1. Detén Streamlit con `Ctrl+C`. Conserva `.labforense-data/`; el ZIP no la contiene.
2. Antes de sobrescribir, copia fuera del Codespace el respaldo (`python -m app.cli backup …`) y el ancla de bitácora si ya tienes datos.
3. Extrae el ZIP sobre la carpeta del proyecto y ejecuta `sha256sum -c SHA256SUMS` (todas las líneas deben terminar en `OK`).
4. `bash iniciar.sh` y `.venv/bin/python -m pytest -q`: deben indicar 87 pruebas aprobadas. En tu Codespace (Python 3.14.2) no las he ejecutado; si alguna falla, ese resultado es el dato que falta.

## 6. Cómo comprobarlo a mano (10 minutos, solo datos sintéticos)

1. «Archivos y documentos»: incorpora un TXT o DOCX sintético, pulsa «Extraer texto / actualizar extracción». Debe aparecer «Lector del texto extraído» con líneas numeradas. Busca una palabra, salta a una coincidencia, descarga el TXT y compara `sha256sum` de lo descargado con el SHA-256 «texto derivado» que muestra la pantalla: deben ser iguales.
2. En el lector elige un rango de líneas: debe aparecer la cita con ambos SHA-256. En «Hipótesis y ACH» registra una afirmación, vuelve y vincula el fragmento como evidencia; la matriz debe mostrar el localizador.
3. Un DOCX con una nota al pie o un comentario debe mostrar el aviso correspondiente al extraer.
4. Carpeta ajena: crea una carpeta con una base SQLite cualquiera llamada `labforense.sqlite3`, ejecuta `LABFORENSE_DATA=<esa carpeta> bash iniciar.sh`, y comprueba que la aplicación se detiene con un mensaje y que `sha256sum labforense.sqlite3` es el mismo antes y después.
5. «Integridad»: debe verse «HASH COINCIDENTE» y la nota sobre lo que no acredita.
6. Antes de nada, en tu repositorio: `ls -la .devcontainer .streamlit .gitignore` y `git check-ignore -v .labforense-data/`. Los volcados de texto que recibí omiten los archivos ocultos; tu `VALIDACION.md` indica Python 3.14.2 mientras `.devcontainer/devcontainer.json` pide la imagen 3.13, lo que sugiere (inferencia, no comprobada) que esa configuración no estaba en vigor en tu Codespace.

## 7. Recomendado y no aplicado

| Prioridad | Cambio | Beneficio | Esfuerzo | Riesgo | Cómo probarlo |
|---|---|---|---|---|---|
| 1 | Lock transitivo con hashes (`pip-compile --generate-hashes`) y `pip install --require-hashes` en `iniciar.sh`. | Reproducibilidad real del entorno. | Bajo, pero necesita acceso a PyPI. | Bajo; puede fallar en una versión nueva de Python si no hay ruedas. | Entorno limpio con la versión de Python objetivo. |
| 2 | Tablas del DOCX en su posición. | El texto se lee en el orden del documento. | Medio. | Medio: cambia el TXT derivado y su hash; hay que versionar la extracción. | Comparar derivados antes/después en un DOCX con tablas. |
| 3 | Transcripciones con marcas de tiempo y hablante (SRT/VTT interpretados, citas por minuto). | Citar «minuto 38» en vez de «línea 912». | Medio-alto. | Medio: más formatos y más casos límite. | Archivos SRT/VTT reales sintéticos con varios hablantes. |
| 4 | Categorías procedimentales por intervención (autor, Estado, Comité, decisión, opinión individual, terceros, investigador). | Distinguir quién dice qué en un dictamen. | Medio: cambia el esquema. | Medio: migración de datos existentes. | Prueba de migración con datos de 0.4.1. |
| 5 | Comparación DOCX frente a PDF alineada por párrafos. | Detectar variantes entre versiones del mismo documento. | Alto. | Medio. | Dos versiones sintéticas con variantes conocidas. |
| 6 | Selector de formatos de informe (hoy cada ejecución genera 5). | Menos archivos que revisar. | Bajo. | Bajo. | Generar informe y listar archivos. |
| 7 | La CLI `verify` devuelve 0 para `VALIDA_SIN_ANCLA`. | Una verificación sin ancla no debería parecer una verificación completa. | Bajo. | Medio: cambia un código de salida que otros scripts pueden usar. | Pruebas de la CLI con y sin ancla. |
| 8 | Reemplazar `use_container_width` por `width="stretch"` en `app/main.py` y permitir `.md`. | Evitar avisos de obsolescencia de Streamlit; poder incorporar informes Markdown (hoy hay que renombrarlos a `.txt`). | Bajo. | Bajo. | Prueba de interfaz y suite. |
| 9 | Preguntas de investigación jerárquicas (hoy es un campo de texto). | Seguimiento por pregunta. | Alto: cambia el esquema. | Medio. | Migración y pruebas de interfaz. |

Observación sobre un consejo recibido: en el texto de otra IA que adjuntaste se recomendaba no construir la 0.4.2 hasta terminar el caso. Lo tomé como una opinión sobre prioridades, no como una instrucción. Los cambios de arriba son los mínimos que justificó una comprobación ejecutada o una necesidad que tú mismo describiste; no hay que adoptarlos para terminar el caso, y la 0.4.1 sigue funcionando como hasta ahora salvo en lo descrito en 1.

## 8. Límites

- Lo ejecutado se ejecutó fuera de tu Codespace. Falta la prueba real en tu entorno (Python 3.14.2, Codespaces).
- No tuve B (el otro código) completo: sus archivos `app/core.py` y `requirements-lock.txt` no estaban en el volcado. La comprobación de la carpeta de datos ajena usó el código 0.3 recuperado como sustituto de su ancestro.
- Las pruebas de interfaz usan el motor de pruebas de Streamlit, no un navegador.
- La búsqueda del lector es literal: no encuentra una frase partida entre dos líneas ni variantes de comillas, guiones o espacios; el aviso solo cubre las tildes.
- Nada de esto evalúa la admisibilidad jurídica de ninguna prueba ni sustituye una revisión pericial.
