# Contexto para continuar la conversación — LabForense y proyecto de investigación

Fecha de corte: 14 de diciembre de 2026.

## A. Estado técnico de LabForense

- El usuario trabaja en GitHub Codespaces con el repositorio/carpeta `/workspaces/LabForense-0.4`.
- Aplicación original: LabForense 0.4 (Streamlit, SQLite y módulos de análisis).
- En el Codespace original, Python fue `3.14.2`; `pytest` informó `39 passed in 1.14s`; `curl -i http://127.0.0.1:8501/_stcore/health` respondió `HTTP/1.1 200 OK`. La interfaz abrió correctamente.
- El primer arranque mostraba `/home/codespace/LabForenseData`, aunque el README y `.devcontainer/devcontainer.json` apuntaban a `.labforense-data`. El usuario ejecutó manualmente `export LABFORENSE_DATA="$PWD/.labforense-data"` y confirmó que la interfaz pasó a mostrar `/workspaces/LabForense-0.4/.labforense-data`.
- En el ZIP original, `.devcontainer/devcontainer.json` ya definía `remoteEnv.LABFORENSE_DATA` como `${containerWorkspaceFolder}/.labforense-data`, y `.gitignore` ya excluía `.labforense-data/`. La inconsistencia era que `iniciar.sh` no fijaba el valor por sí mismo y `app/main.py` recurría a `Path.home()/LabForenseData` si la variable no llegaba al proceso.
- Se preparó LabForense 0.4.1 para: (i) establecer por defecto la ruta del workspace desde `iniciar.sh` en Codespaces; (ii) usar un resolvedor común `app/config.py` desde `app/main.py` incluso cuando se inicia Streamlit directamente; (iii) mantener la prioridad de cualquier `LABFORENSE_DATA` explícita; (iv) conservar en Ubuntu el valor anterior `~/LabForenseData`; (v) añadir pruebas unitarias específicas de resolución de ruta; (vi) actualizar README, validación y notas de actualización.
- La carpeta `.labforense-data/` no está incluida en el ZIP y debe permanecer excluida de Git. La nueva configuración reduce errores de ruta, pero no cifra los datos.
- **Pendiente después de entregar el ZIP:** actualizar el Codespace del usuario conservando `.labforense-data/`; arrancar con `bash iniciar.sh`; comprobar que la terminal y la barra lateral muestran `/workspaces/LabForense-0.4/.labforense-data`; ejecutar `pytest` (se esperan 42 pruebas si todas las dependencias están presentes) y volver a consultar el endpoint health. La versión 0.4.1 aún necesita validación real en el Codespace del usuario.
- Codespaces es un entorno de desarrollo en la nube, no un depósito de evidencia real. En este entorno solo se deben usar datos sintéticos. `.gitignore` no proporciona cifrado y no evita una copia manual o un `git add -f`. El ZIP de respaldo de la aplicación no está cifrado.

## B. Objetivo de investigación que plantea el usuario

Primera pieza documental: obtener la transcripción exacta de un video de Dr. Augusto Tandazo en el que analiza un documento/informe del Comité de Derechos Humanos de la ONU relacionado con el caso Sobornos. El usuario corrigió expresamente el enlace: la referencia audiovisual que quiere analizar es `https://www.facebook.com/share/v/1A7d1eLzCE/`. Un enlace de YouTube mencionado anteriormente NO fue confirmado como el video correcto y debe descartarse. No existe aún una transcripción comprobada ni se ha verificado el contenido audiovisual del enlace de Facebook. Solicitar el archivo de video/audio o subtítulos SRT/VTT si no es posible recuperar el video.

El usuario quiere primero extraer fielmente el análisis del expositor y después construir un tema de investigación a partir de sus aportes, contrastando sus afirmaciones con el documento original de la ONU, el expediente y las fuentes jurídicas pertinentes. No tratar al expositor como autoridad infalible. Separar citas/transcripción, hechos documentados, alegaciones, interpretaciones, inferencias y vacíos.

## C. Línea temática más amplia sugerida por el usuario

El usuario plantea investigar la calidad y accesibilidad de la educación en Ecuador, la desigualdad tecnológica (computadoras, dispositivos, conectividad y herramientas para estudiar) y su posible relación con la vulnerabilidad territorial frente al narcotráfico y la minería ilegal. También quiere examinar prioridades de gasto público, beneficios a grandes empresas, posibles sociedades fachada y economías criminales, así como posibles beneficiarios internacionales (menciona EE. UU. y China).

Estas son preguntas e hipótesis de investigación, NO hechos establecidos. No afirmar que gobiernos, empresas concretas o países se benefician de economías criminales sin trazar transacciones, propiedad/beneficiarios finales, contratos, concesiones, flujos financieros, decisiones y evidencia independiente. No inferir que la falta de educación causa criminalidad; examinar asociación, mecanismos alternativos y factores de confusión (pobreza, empleo, coerción, presencia estatal, corrupción, violencia, geografía, servicios públicos).

Otra hipótesis planteada: que Google Analytics pudiera tener acceso a causas o expedientes judiciales ecuatorianos. Aún no está demostrada. Distinguir entre medición de visitas a páginas públicas y acceso a bases de datos internas o expedientes no públicos. Para comprobarlo se necesitaría análisis técnico autorizado de scripts, solicitudes de red, parámetros transmitidos, cookies, eventos, políticas de privacidad y arquitectura de los portales del Consejo de la Judicatura/SATJE. No afirmar acceso de Google a expedientes solo por la presencia de un script de analítica.

## D. Estándar de trabajo solicitado

- Enfoque OSINT/DFIR y análisis jurídico-documental crítico.
- No confirmar por defecto la hipótesis del usuario.
- Separar hechos, declaraciones atribuidas, inferencias, hipótesis y especulación.
- Identificar fuentes primarias, autores/instituciones, fechas de publicación y consulta, URL original y limitaciones.
- No inventar transcripciones, citas, hashes, URLs, archivos ni verificaciones.
- Buscar evidencia contraria y explicaciones alternativas.
- Preservar los archivos originales y analizar derivados; recordar que SHA-256 verifica igualdad de bytes frente a una referencia, no autenticidad, autoría, veracidad ni admisibilidad judicial.
- LabForense 0.4 no tiene crawler, scraping, OCR integrado, IA generativa ni consulta web automática; su planificador es local/determinista y las fuentes deben adquirirse y registrarse manualmente.

## E. Próximas tareas

1. Descargar e instalar el ZIP LabForense 0.4.1 en el Codespace, actualizando los archivos de código pero preservando `.labforense-data/`.
2. Validar ruta, tests, UI y endpoint de salud en el Codespace real.
3. Crear un proyecto de prueba con datos sintéticos; no cargar expedientes reales en Codespaces.
4. Obtener el video correcto de Facebook (o archivo local/subtítulos) y producir transcripción literal con marcas de tiempo, incertidumbres y separación de hablantes.
5. Obtener y analizar el documento primario del Comité de Derechos Humanos de la ONU relacionado con el caso Sobornos; confrontar cada afirmación de Tandazo con el texto.
6. Diseñar, después de esa extracción, la investigación mayor sobre educación, desigualdad tecnológica, economías criminales, gobernanza, empresas y flujos financieros en Ecuador.
