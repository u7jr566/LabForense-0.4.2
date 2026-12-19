# Registro de validación de LabForense 0.4.2

Fecha: 15 de diciembre de 2026; revisión final del código el 18 de diciembre. Las comprobaciones se hicieron entre el 13 y el 18 de diciembre; las del código final (después de endurecer el análisis de DOCX y de añadir el aviso de tildes del lector) se repitieron el 18 de diciembre, hora de Ecuador.

## Dónde se ejecutó y dónde no

Todo lo «ejecutado» de este registro se corrió en un contenedor Linux en la nube con Python 3.13.18, Streamlit 1.68.0, DuckDB 2.0.0, PyArrow 26.0.1, openpyxl 3.1.5, pypdf 5.9.0, python-docx 1.2.0, reportlab 4.4.9 y pytest 9.0.2. **No es tu Codespace** (Python 3.14.2 según el registro de la 0.4.0 que aparece más abajo) ni una instalación de Ubuntu de escritorio.

## Ejecutado en ese entorno

| Comprobación | Resultado |
|---|---|
| `sha256sum -c SHA256SUMS` del ZIP 0.4.1 recibido (archivos ocultos incluidos) | 42 de 42 coinciden |
| Suite de la 0.4.0 y de la 0.4.1 en el mismo entorno | 39 y 42 pruebas aprobadas |
| Suite de la 0.4.2 (`python -m pytest -q`) | **87 pruebas aprobadas** (42 anteriores y 45 nuevas) |
| `python -m compileall -q app tests` | correcto |
| Pruebas nuevas contra la 0.4.1, antes de aplicar las correcciones | fallaron donde debían: carpeta ajena (no lanzaba error), redondeo de números JSON, SRT/VTT no admitidos, TXT no UTF-8 con mensaje técnico. Las 4 pruebas del nombre original se añadieron después y no se corrieron contra la 0.4.1; allí los metadatos quedan vacíos (ver compatibilidad) |
| Arranque de la interfaz con el motor de pruebas de Streamlit (datos sintéticos) | sin excepciones; nueve pestañas; clic en cinco botones («Ejecutar consulta SQL», «Verificar bitácora local», «Calcular suma agrupada», «Guardar perfil reproducible», «Generar paquete de informes») sin excepciones ni errores de interfaz |
| Servidor Streamlit real | `/_stcore/health` responde 200 y `GET /` responde 200 |
| Carpeta de datos ajena (código 0.3 recuperado en `legacy_0_3/`, ancestro de B, como sustituto de B) | 0.4.0 y 0.4.1: la base cambió de huella (`6222fab8…` → `73743f46…`), se añadieron 15 objetos y se crearon `projects/`, `backups/`, `imports/`; la segunda apertura falló con `KeyError 'questions'`. 0.4.2: error explicado, misma huella, 0 objetos nuevos, 0 carpetas nuevas |
| Resultado JSON de B con `0.30` y `10000000000000001.30` | 0.4.1: 2 columnas por 1 fila y dígitos redondeados. 0.4.2: 7 columnas por 2 filas, dígitos intactos. `.md` y `.zip` siguen sin admitirse |
| Lector con un texto sintético de 239 líneas | búsqueda encuentra la línea 115; la vista salta a la 112; la cita incluye ambos SHA-256; la evidencia queda con el localizador `Texto derivado, línea 115 [derivado SHA-256 aa7528ce3619d570…]`; «Siguiente» avanza de la 1 a la 81 |
| Lector con una transcripción real de 68 KB aportada por quien encargó este trabajo (`exp11`, 18 de diciembre). Llegó como `.md`, que la aplicación no admite (rechazo con un mensaje claro); se probó una copia con los mismos bytes y extensión `.txt` | Ingesta 0,002 s y extracción 0,003 s; el texto derivado es idéntico al original y su SHA-256 coincide con el registrado; 212 líneas (110 vacías; la más larga, 2 231 caracteres); el número de línea de la pantalla coincide con `sed -n 'Np'` en 9 de 9 líneas comprobadas; extracción, búsqueda, cita (también de la línea más larga, sin recorte) y vínculo de evidencia en la interfaz, sin excepciones. Hallazgo: la búsqueda distingue tildes y `tambien` daba 0 resultados sin avisar (`también`: 12 apariciones en 11 líneas). Con el aviso añadido el 18 de diciembre la pantalla dice que, ignorando las tildes, habría 12 coincidencias en 11 líneas (también con la tilde descompuesta); una palabra ausente sigue respondiendo «Sin coincidencias en este texto.» |
| Pruebas ampliadas del aviso de tildes (una de funciones y una de interfaz; el total sigue en 87) contra el lector anterior | fallan con el lector anterior (no existía `accent_hint` y la pantalla decía solo «Sin coincidencias») y pasan con el actual |
| Coste de las funciones de búsqueda con un texto sintético de 20 MB (`exp12`, 104 857 líneas; no mide la interfaz) | búsqueda exacta 0,11 s; aviso de tildes 0,5 s |
| Un texto derivado alterado en disco | el lector se niega a mostrarlo (prueba de interfaz) |
| Compatibilidad entre versiones (datos creados con una y abiertos con la otra, en ambos sentidos, con un nombre con tildes y espacios) | cadena válida, `VALIDA_CON_ANCLA_PARCIAL` tras eventos nuevos con un ancla anterior, originales `CORRECTO`. En la 0.4.1 los metadatos del archivo quedan vacíos; en la 0.4.2 llevan `filename_as_uploaded` |
| DOCX hostiles pero bien formados (`exp9` y 4 pruebas nuevas, 17 de diciembre): estilos autocerrados sin `</w:style>`, `<w:t ` sin cerrar en una parte huérfana, `numId` de 5 000 cifras, parte huérfana con el CRC alterado | Primer diseño del análisis (regex con `.*?`): 45 KB tardaban 10,9 s y 37 KB tardaban 123 s (tiempo cuadrático: ×4 al duplicar), un `numId` de más de 4 300 cifras lanzaba `ValueError` y el CRC dañado abortaba la extracción con `BadZipFile`. Diseño final: 0,002 s y 0,164 s con los mismos tamaños (crecimiento lineal en las mediciones: hasta 8 000 estilos y 80 000 `<w:t `), el `numId` se cuenta, y el CRC dañado se extrae con un aviso. Las 4 pruebas nuevas fallan con el diseño anterior y pasan con el final |
| Repetición de los experimentos 1 a 8 sobre el código final (18 de diciembre, con el aviso de tildes) | mismas salidas que las del 17 de diciembre: exp5, exp6 y exp7 idénticas byte a byte; el resto, salvo identificadores aleatorios, marcas de tiempo y huellas de bases con identificadores aleatorios. `exp9` no se repitió: `app/documents.py` tiene el mismo SHA-256 que cuando se midió |
| Extracción de DOCX con python-docx 1.2.0 | `paragraph.text` omite notas al pie, comentarios, encabezados, texto insertado, cuadros de texto y números de lista; los avisos nuevos los detectan en documentos sintéticos |

## No ejecutado o no comprobado

- En tu Codespace con Python 3.14.2: la suite de 87 pruebas y la interfaz allí quedan pendientes. Es el dato que falta.
- Un navegador real: la interfaz se probó con el motor de pruebas de Streamlit y con una petición HTTP al servidor, no con Chrome; el aspecto visual no se revisó.
- B (el otro código): su volcado no incluía `app/core.py` ni `requirements-lock.txt`, de modo que no se pudo ejecutar. Los resultados de la carpeta ajena usan el código 0.3 recuperado.
- DOCX y PDF reales de terceros: las pruebas usan documentos sintéticos. Los avisos de extracción son una revisión heurística del paquete.
- Rendimiento de la interfaz con textos muy grandes (el límite de archivo es 20 MB): solo medí las funciones de búsqueda (`exp12`); no medí el dibujo de la pantalla ni la extracción de un PDF o DOCX de ese tamaño.
- No se consultó Internet: ninguna conclusión de este registro depende de páginas externas.

## Avisos que siguen apareciendo (no son errores)

Streamlit 1.68.0 avisa de que `use_container_width` está en desuso y de que una columna de valores frecuentes del perfil mezcla tipos y se convierte a texto. Ambos avisos salen idénticos con la 0.4.0 y la 0.4.1 (misma salida del arranque). La migración de `use_container_width` está en la lista de recomendaciones no aplicadas de `CAMBIOS_0.4.2.md`.

## Cómo repetirlo

```bash
bash iniciar.sh --solo-instalar
.venv/bin/python -m pip install -r requirements-dev.txt
sha256sum -c SHA256SUMS
.venv/bin/python -m compileall -q app tests
.venv/bin/python -m pytest -q
```

Las pruebas usan datos sintéticos y carpetas temporales. La prueba de Monte Carlo usa semilla fija (123).

## Política de datos

Las pruebas utilizan datos sintéticos o temporales. No se incluyeron datos reales ni credenciales en este paquete. La aplicación no consulta servicios externos por defecto y no descarga modelos de IA.

---

# Registro de validación de LabForense 0.4.1

Fecha de revisión de configuración: 14 de diciembre de 2026.

## Cambios de esta revisión

- Se incorporó `app/config.py` como punto único para resolver el directorio de datos.
- En GitHub Codespaces, cuando no hay `LABFORENSE_DATA` explícita, el valor predeterminado es `<workspace>/.labforense-data`.
- En Ubuntu y otros entornos locales se conserva `~/LabForenseData`.
- Una variable `LABFORENSE_DATA` configurada explícitamente siempre tiene prioridad.
- `iniciar.sh` establece y crea automáticamente el directorio predeterminado en Codespaces, sin exigir un `export` manual.
- `app/main.py` utiliza el mismo resolvedor, también como respaldo para el inicio directo de Streamlit.
- Se conserva la configuración existente de `.devcontainer/devcontainer.json` (`remoteEnv`) y la exclusión de `.labforense-data/` en `.gitignore`.
- Se añadieron tres pruebas unitarias específicas para la resolución del directorio de datos.

## Comprobaciones ejecutadas durante esta revisión

Entorno de construcción de esta revisión: Python 3.13.5 y pytest 9.0.2.

- `python -m compileall -q app`: correcto.
- `bash -n iniciar.sh`: correcto.
- Validación JSON de `.devcontainer/devcontainer.json`: correcta.
- Prueba de exclusión Git de `.labforense-data/` en un repositorio temporal: correcta.
- `python -m pytest -q`: **42 pruebas pasaron** en 2.10 segundos.

## Validaciones realizadas previamente por el usuario en su Codespace con la versión 0.4.0

- Python 3.14.2.
- `pytest`: 39 pruebas pasaron en 1.14 segundos.
- `http://127.0.0.1:8501/_stcore/health`: respuesta HTTP 200 OK.
- La interfaz Streamlit abrió correctamente.
- Después de exportar manualmente `LABFORENSE_DATA="$PWD/.labforense-data"`, la interfaz mostró `/workspaces/LabForense-0.4/.labforense-data`.

Estas comprobaciones pertenecen a la versión 0.4.0 ejecutada por el usuario, no a la 0.4.1.

## Limitaciones de esta revisión

- No se desplegó ni ejecutó LabForense 0.4.1 dentro del Codespace real del usuario. La prueba de la nueva ruta allí queda pendiente.
- El entorno de construcción de esta revisión no tenía Streamlit, DuckDB ni PyArrow instalados; por eso no se declara una nueva prueba de interfaz, endpoint Streamlit, consulta DuckDB ni lectura Parquet.
- Las pruebas unitarias no son una auditoría de seguridad ni una validación pericial/legal.
- `.gitignore` evita la inclusión accidental por operaciones Git ordinarias, pero no cifra los datos ni impide una copia manual o el uso de `git add -f`.
- Codespaces es un entorno de desarrollo en la nube y no debe utilizarse como almacenamiento de evidencia real.

## Política de datos

Las pruebas utilizan datos sintéticos o temporales. No se incluyeron datos reales ni credenciales en este paquete. La aplicación no consulta servicios externos por defecto y no descarga modelos de IA.
