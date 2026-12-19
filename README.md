# LabForense 0.4.2

Laboratorio local para organizar investigaciones, orientar búsquedas, importar y examinar datos/documentos, ejecutar análisis, simular escenarios y documentar resultados reproducibles.

**No es un sistema de certificación forense.** Los hashes detectan discrepancias respecto de una referencia; no demuestran autenticidad, autoría, veracidad ni admisibilidad judicial.

## Qué incluye realmente

- Proyectos separados con objetivo, disciplina, jurisdicción, periodo, preguntas y notas.
- Asistente determinista de planificación de investigación, basado en catálogo local de fuentes. Genera fuentes candidatas, subpreguntas, vacíos de información y consultas `site:` / `filetype:`. No consulta Internet.
- Registro de fuentes, metadatos, licencias, limitaciones, método de adquisición y dependencia entre fuentes.
- Preservación de originales con SHA-256 y verificación antes de análisis. El nombre almacenado se sanea (tildes, espacios y símbolos pasan a `_`); el nombre tal como llegó queda en los metadatos del archivo y en el evento `ARTIFACT_INGESTED` de la bitácora (`filename_as_uploaded`).
- Ingesta: CSV, XLSX, JSON, Parquet, PDF, TXT, SRT, VTT y DOCX. PDF/DOCX/TXT/SRT/VTT/JSON se pueden extraer a derivados con referencias de página cuando procede. PDF escaneado se marca como `requiere_ocr`; no incluye OCR.
- **Lector del texto extraído** (pestaña «Archivos y documentos»): líneas numeradas como `sed -n 'Np'`, búsqueda, salto a una línea, descarga del TXT derivado (bytes idénticos a los registrados), cita con localizador exacto y SHA-256 del original y del derivado, y vinculación del fragmento como evidencia de una afirmación.
- **Avisos de lo que la extracción no recupera**: en DOCX (notas al pie y finales, encabezados y pies, comentarios, cuadros de texto, cambios controlados, controles de contenido, numeración automática, orden de las tablas) y en PDF (páginas sin texto). Se muestran al extraer y en el lector, y quedan en la bitácora junto con la versión de la aplicación y de la biblioteca usada.
- **Matriz de afirmaciones y revisión de huecos** (pestaña «Hipótesis y ACH»): muestra por afirmación la evidencia registrada a favor y en contra con su localizador, y lista incoherencias de lo registrado (afirmación sin evidencia, corroboración de un solo origen, evidencia a favor y en contra, ACH con una sola hipótesis, etc.). Es orientación determinista: no lee las fuentes ni decide qué vale como prueba.
- Perfil de calidad: filas, columnas, nulos, vacíos, valores únicos, duplicados exactos y tipos aparentes. Lectura y perfil se mantienen en una caché temporal limitada a 2 conjuntos y 5 minutos, identificada por SHA-256 y parámetros; el hash se verifica en cada interacción.
- Agregación decimal con separadores seleccionados explícitamente; no adivina formatos. Moneda y porcentaje requieren habilitación explícita.
- Correlación de Pearson, regresión lineal descriptiva, prueba t de Welch (dos grupos independientes; supuestos a revisar) y comparación de tablas mediante clave única elegida.
- Escenarios base/optimista/pesimista, sensibilidad univariada y Monte Carlo con semilla fija; distribuciones fija, uniforme, triangular, normal y PERT.
- Evaluador de fórmulas con AST restringido; nunca ejecuta `eval`, `exec` ni código del usuario.
- Registro de afirmaciones A–F, hipótesis, relaciones de evidencia y matriz ACH básica.
- Bitácora SHA-256 encadenada, exportación de ancla, CLI independiente, respaldo ZIP con SHA256SUMS y restauración segura a directorio vacío.
- Informes JSON, Markdown, HTML y PDF. El CSV del informe es una exportación derivada con neutralización de fórmulas para visualización en hojas de cálculo; no reemplaza los originales.
- Incluye el código recuperado de LabForense 0.3 en `legacy_0_3/` como referencia preservada. El ZIP 0.3 original no estaba disponible en la sesión; no se afirma equivalencia binaria del paquete completo.

## Requisitos

- Python 3.11 o posterior, 64 bits.
- 8 GB RAM como mínimo orientativo para uso moderado; 16 GB recomendados para libros de cálculo y tablas mayores.
- Aproximadamente 1 GB de espacio libre para entorno y dependencias, además del espacio de tus datos. El consumo exacto depende de las ruedas y paquetes resueltos.
- No requiere GPU, IA, API, servidor permanente ni Internet después de instalar las dependencias.

## Ubuntu Linux

Extrae el ZIP en una carpeta separada. En la terminal:

```bash
cd ~/Descargas/LabForense-0.4
bash iniciar.sh --solo-instalar
bash iniciar.sh
```

Abre `http://127.0.0.1:8501`. Detén con `Ctrl+C`.

La primera instalación necesita Internet para descargar los paquetes Python fijados. Las funciones principales no descargan nada al abrir la app ni al entrar a un módulo. Para iniciar en una máquina completamente desconectada, primero hay que preparar un entorno/rueda de dependencias en esa máquina o en otra compatible.

## GitHub Codespaces

1. Mantén en el repositorio únicamente el código y la configuración. No subas bases, originales, informes privados, respaldos ni secretos.
2. El archivo `.devcontainer/devcontainer.json` define `LABFORENSE_DATA` como `${containerWorkspaceFolder}/.labforense-data` y configura el puerto 8501 con visibilidad `private`.
3. Ejecuta `bash iniciar.sh`. En Codespaces, el script establece automáticamente `.labforense-data/` como directorio de datos cuando no existe una ruta explícita, crea la carpeta y muestra la ruta seleccionada. No necesitas ejecutar `export LABFORENSE_DATA=...` manualmente.
4. Si inicias Streamlit directamente, `app/main.py` aplica la misma ruta predeterminada cuando detecta `CODESPACES=true`. Una variable `LABFORENSE_DATA` explícita siempre tiene prioridad.
5. Mantén el puerto 8501 en **Private** y utiliza únicamente datos sintéticos.

La carpeta `.labforense-data/` está excluida de Git mediante `.gitignore`. Esto evita que Git la incluya automáticamente en commits, pero no cifra los archivos ni impide que alguien los copie manualmente. Los datos permanecen en el almacenamiento del Codespace; no son una copia de seguridad del repositorio. Si eliminas el Codespace, puedes perderlos. Genera respaldos independientes y protégelos. Codespaces es un entorno de desarrollo, no un depósito de evidencia real.

## Uso junto con otra versión de LabForense (0.3 y derivadas)

La 0.3 y sus derivadas guardan sus datos en `proyectos/` con una base `labforense.sqlite3` de esquema distinto. Esta versión **no abre ni modifica** una base que no creó: si `LABFORENSE_DATA` apunta a una carpeta así, la aplicación muestra el motivo y no escribe nada (la 0.4.0 y la 0.4.1 añadían tablas a esa base sin avisar).

- Usa una carpeta de datos distinta para cada aplicación y no definas `LABFORENSE_DATA` de forma global para ambas.
- Las cifras que cuentan las produce la aplicación que las calculó; esta versión solo las lee. El JSON de resultado `{"columnas": [...], "filas": [[...]]}` se lee como tabla y conserva cada dígito (los números del JSON ya no pasan por `float`).
- Un informe `.md` no se puede incorporar: guárdalo como `.txt` (los bytes, y por tanto el SHA-256, no cambian) o incorpora el JSON. Un respaldo `.zip` tampoco se incorpora.
- El ancla de bitácora de la 0.3 (`sequence`, `event_hash`, `exportada_utc`) no sirve para verificar la bitácora de esta versión (exige `"format": "labforense/anchor/1"`); se verifica cada una con su propia aplicación.
- Si ejecutas SQL sobre una tabla importada, suma con `CAST(columna AS DECIMAL(38,2))`; un `CAST ... AS DOUBLE` da resultados inexactos sin avisar (por ejemplo `0.30000000000000004`).
- Variables de entorno distintas: `LABFORENSE_OPERATOR` (esta versión) y `LABFORENSE_RESPONSABLE` (la 0.3 y derivadas).

## Datos y privacidad

En Ubuntu, el valor predeterminado sigue siendo `~/LabForenseData`; se puede cambiar mediante `LABFORENSE_DATA=/ruta/privada`. En Codespaces, el valor predeterminado es `.labforense-data/` dentro del workspace. La aplicación no envía telemetría ni archivos a servicios externos por defecto.

Los originales se almacenan como archivos separados; las extracciones son derivados. La marca de solo lectura es lógica/operativa y no equivale a almacenamiento WORM. El respaldo ZIP no está cifrado: protegerlo mediante cifrado del disco o medio de almacenamiento.

## CLI sin Streamlit

Verificar originales y bitácora (ejemplo en Ubuntu; en Codespaces utiliza `--data-dir .labforense-data`):

```bash
.venv/bin/python -m app.cli verify --data-dir "$HOME/LabForenseData"
```

La salida `VALIDA_SIN_ANCLA` significa que la cadena es internamente coherente, pero no permite detectar el recorte final. Para contrastar con una ancla guardada fuera del almacén:

```bash
.venv/bin/python -m app.cli verify --data-dir "$HOME/LabForenseData" --anchor /ruta/externa/labforense_anchor.json
```

Crear respaldo:

```bash
.venv/bin/python -m app.cli backup --data-dir "$HOME/LabForenseData" --output /ruta/externa/labforense_backup.zip
```

Restaurar sin sobrescribir a carpeta nueva/vacía:

```bash
.venv/bin/python -m app.cli restore --backup /ruta/externa/labforense_backup.zip --destination "$HOME/LabForenseRestaurado"
```

Migrar una base 0.3 (solo después de hacer copia independiente del directorio original):

```bash
.venv/bin/python -m app.cli migrate-03 --source /ruta/a/datos_0.3 --data-dir "$HOME/LabForenseData"
```

La migración crea proyectos 0.4 nuevos, vuelve a verificar cada original y copia una instantánea de la base 0.3; no modifica el directorio de origen. Revisar el informe de errores antes de usar la copia migrada.

## Límites funcionales heredados de la versión 0.4

- Tablas: máximo 20 MB por original y 250 000 filas para vista/profiling en esta implementación; el límite real de memoria depende de la estructura de datos. Si se supera, reduzca/particione el archivo en una copia derivada y registre el procedimiento.
- Correlación y regresión son análisis descriptivos básicos. No realizan diagnóstico estadístico exhaustivo ni inferencia causal.
- Simulación usa distribuciones genéricas y una fórmula matemática acotada. No determina si los supuestos son realistas.
- PDF escaneado requiere OCR externo; no se instala ni ejecuta OCR en esta versión.
- No hay IA generativa, modelos, embeddings, crawler, scraping ni consulta web automática. Es una decisión para mantener el núcleo ligero y utilizable sin API ni descargas de modelos. ArteCrawl permanece independiente; aquí se registran fuentes y se importan manualmente los archivos adquiridos. El asistente de búsqueda genera consultas y recomienda portales desde un catálogo local, sin afirmar que haya consultado o verificado esas páginas.
- No incluye firma digital, sellado de tiempo externo, cifrado propio ni garantía de cadena de custodia legal.
- La extracción de DOCX se hace con python-docx: toma párrafos y tablas del cuerpo (las tablas se añaden al final del TXT, no en su posición) y no recupera notas al pie, encabezados, comentarios, cuadros de texto ni cambios controlados; tampoco la numeración automática de Word. Los avisos son una revisión heurística del paquete; que no haya avisos no garantiza una extracción completa.
- El lector cuenta líneas separadas solo por salto `\n`; un TXT con retornos de carro (`\r\n`) se normaliza a `\n` en el derivado. La búsqueda del lector no cruza saltos de línea.
- La revisión de huecos solo ve lo registrado. «Corroboración de un solo origen» usa el grupo de dependencia que tú asignas a cada fuente; no prueba independencia real ni su ausencia.
- El catálogo de fuentes es una guía inicial; sus portales/URLs deben comprobarse en cada investigación y sus fichas/documentos concretos deben registrarse.

## Dependencias y lock

`requirements.txt` fija las versiones directas. `requirements-lock.txt` es un lock directo, no un lock transitivo con hashes. En esta sesión el acceso DNS a PyPI falló, de modo que no fue posible resolver todas las dependencias transitivas ni producir hashes de ruedas reproducibles. No presentar ese archivo como `pip --require-hashes` completo. Cuando se tenga acceso a PyPI, generar un lock total con `pip-compile --generate-hashes` siguiendo las notas de `requirements-lock.txt`.

## Pruebas

En Codespaces, pytest se incorpora durante la preparación del entorno. En Ubuntu, instala las dependencias de prueba una sola vez desde el entorno virtual:

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

La suite de esta revisión tiene 87 pruebas (42 anteriores y 45 nuevas, incluidas 5 de interfaz con el motor de pruebas de Streamlit). Las pruebas usan datos sintéticos y temporales. Un test unitario no sustituye una prueba de Codespaces real ni una validación en el hardware del usuario.
