# Auditoría: LabForense 0.1, tu 0.2 Alpha y la 0.3

Fecha: 2026-12-12. Todo se comprobó con **datos inventados en un entorno Linux de prueba** (Python 3.13.18, DuckDB 2.0.0, Streamlit 1.68.0). **Nada se ejecutó en tu Ubuntu ni en tu Codespace**, y tus versiones no se modificaron.

## Resultado corto

- **0.1:** 16 fallos reproducidos y 1 no observado (`salida_reproduccion_0_1.txt`).
- **0.2 Alpha:** resuelve lo más grave (registro atómico, escritores simultáneos, sumas exactas, analizar lo verificado, filas mal formadas). Quedan pendientes los puntos de la sección "Qué corregir" (`salida_alpha.txt`).
- **0.3:** cada punto de la tabla tiene una prueba automática en `tests/test_core.py`.

## Comparación

✅ correcto · ❌ falla · ⚠ parcial · — no se probó

| ID | Problema | 0.1 | 0.2 Alpha | 0.3 | Prueba en 0.3 |
|---|---|---|---|---|---|
| LF-01 | Queda un registro a medias si algo falla | ❌ | ✅ | ✅ | `test_lf01…` |
| LF-02 | Carpetas o proyectos huérfanos | ❌ | ⚠ queda una carpeta parcial | ✅ | `test_lf02…` |
| LF-05 | Borrar los últimos eventos no se detecta | ❌ | ❌ | ✅ con ancla guardada fuera | `test_lf05…` |
| LF-06 | Dos escritores rompen la cadena | ❌ | ✅ | ✅ | `test_lf06…` |
| LF-07 | La bitácora no permite reproducir un análisis | ❌ | ❌ | ✅ | `test_lf07…` |
| LF-11 | Sumas inexactas o infinitas | ❌ | ✅ | ✅ | `test_lf11…` |
| LF-13 | Se analizan bytes distintos a los verificados | ❌ | ✅ | ✅ | `test_lf13…` |
| LF-19 | Fila que empieza con `#` | ❌ desaparece | ⚠ bloquea un CSV válido | ✅ | `test_lf19…` |
| LF-20 | Fila mal formada se acepta | ❌ | ✅ | ✅ | `test_lf20_lf21…` |
| LF-21 | Líneas antes del encabezado se descartan | ❌ | ✅ | ✅ | `test_lf20_lf21…` |
| LF-22 | CSV de Excel en español (Windows-1252) | ❌ | ❌ | ✅ | `test_lf22…` |
| LF-23 | `1.234` (mil) se lee como decimal | ❌ | ❌ | ✅ tú eliges | `test_lf23…` |
| LF-24 | Desaparecen apóstrofos de los datos | ❌ | ❌ | ✅ | `test_apostrofos…` |
| N-01 | Categoría sin números muestra suma `0` | — | ❌ | ✅ muestra `—` | `test_lf11c…` |
| N-02 | Rechaza comillas `""` válidas lejos del inicio | — | ❌ | ✅ | `test_comillas_dobles…` |
| R-C | Memoria con muchísimas categorías | — | ❌ 1,37 GB | ✅ rechaza más de 100 000 | `test_limites…` |

## Qué corregir en tu 0.2 Alpha, si prefieres seguir con la tuya

Antes de tocar nada, copia `database/` y `projects/` a otra carpeta. En orden de importancia:

1. **LF-23:** pregunta el separador decimal; no dejes que `1.234` se interprete solo.
2. **N-03 / LF-19 / N-02:** lee el CSV una sola vez con el módulo `csv` de Python en modo estricto y entrega esas filas, como texto, a DuckDB. Así los dos lectores no pueden discrepar. `csv.Sniffer` es la causa de N-02.
3. **LF-05:** muestra y permite guardar el último número de evento y su hash (el "ancla"), y compáralo al verificar.
4. **LF-07:** guarda en cada evento el SHA-256 de entrada y resultado, las versiones y el SQL.
5. **LF-22:** ofrece elegir la codificación (UTF-8 o Windows-1252).
6. **N-01:** muestra `—` cuando no hay ningún valor válido.
7. **R-A / R-C:** borra la carpeta del proyecto si su creación falla; limita el número de categorías.
8. **Interfaz:** `st.rerun()` justo después de `st.success(...)` hace que el mensaje con el SHA-256 desaparezca. Cambia `use_container_width=True` por `width="stretch"`.
9. **SQLite en modo WAL** (`app/core.py`, línea 152): las versiones 3.7.0 a 3.51.2 tienen un fallo [raro pero capaz de corromper la base](https://sqlite.org/howtocorrupt.html). Con un solo usuario, cambia `"PRAGMA journal_mode = WAL"` por `"PRAGMA journal_mode = DELETE"`. Tu versión: `python -c "import sqlite3; print(sqlite3.sqlite_version)"`.

### Antes de tu próximo commit

Tu 0.2 guarda `database/` y `projects/` dentro del repositorio. Este comando solo lee y te muestra qué se subiría:

```bash
ls -a && git status --short
```

Si aparecen esas carpetas, añádelas a `.gitignore`. En la exportación que enviaste no figuran `.devcontainer/` ni `.streamlit/`; con `ls -a` verás si de verdad están en tu repositorio.

### La duda del BOM

Resuelta. El archivo de 306 bytes es la **descarga de la tabla de vista previa** (Streamlit le añade 3 bytes de marca BOM), no tu original. Sin esos 3 bytes mide 303 y su SHA-256 es `0f7fbbf2…1612`, el mismo que quedó registrado. Tu app no alteró el archivo.

## Decisión sobre plataformas

1. **Codespaces y Ubuntu:** es lo que entrega la 0.3.
2. **Hugging Face:** más adelante y solo como demostración con datos inventados. Hoy un Space de Streamlit requiere el [SDK Docker](https://huggingface.co/docs/hub/en/spaces-sdks-streamlit), y habría que revisar privacidad y almacenamiento.
3. **Palantir:** ahora no. Las altas en línea del nivel gratuito para desarrolladores [están en pausa](https://community.palantir.com/t/a-quick-update-on-aip-developer-tier/7404), y además habría que rehacer la app.

## Límites de la 0.3

- La cadena de hashes no lleva firma: quien controle `datos/` puede reescribirla entera. Solo el ancla guardada fuera lo delata.
- Sin cifrado y sin usuarios ni contraseñas: quien pueda abrir el puerto puede usarla.
- No certifica autenticidad, cadena de custodia ni validez judicial.
- El `devcontainer.json` y el reenvío de puertos de Codespaces no se han probado en un Codespace real. El modo Codespaces de `iniciar.sh` sí se probó aquí simulando su variable de entorno.
