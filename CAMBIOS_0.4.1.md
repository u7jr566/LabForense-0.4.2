# LabForense 0.4.1 — cambios incluidos

Esta es una actualización de configuración y trazabilidad del paquete LabForense 0.4. No pretende añadir capacidades nuevas de investigación ni certificar evidencia.

## Problema corregido

En el paquete original, `.devcontainer/devcontainer.json` ya establecía `LABFORENSE_DATA` como `${containerWorkspaceFolder}/.labforense-data` y `.gitignore` ya excluía esa carpeta. Sin embargo, si la variable no llegaba al proceso, `app/main.py` utilizaba `~/LabForenseData`. Además, `iniciar.sh` no definía por sí mismo la ruta de Codespaces. Esa diferencia permitía que la interfaz indicara `/home/codespace/LabForenseData` aunque el README describiera `.labforense-data/`.

## Solución aplicada

1. `app/config.py` centraliza la regla: variable explícita primero; de lo contrario, `.labforense-data/` en Codespaces y `~/LabForenseData` en Ubuntu.
2. `iniciar.sh` establece automáticamente el valor predeterminado en Codespaces y crea la carpeta antes del arranque.
3. `app/main.py` utiliza el mismo resolvedor, de modo que el inicio directo de Streamlit sigue la misma regla.
4. Se mantiene intacta la configuración de puerto privado y `remoteEnv` que ya existían en `.devcontainer/devcontainer.json`.
5. Se mantiene la exclusión de `.labforense-data/` en `.gitignore`.
6. Se añadieron tres pruebas unitarias de configuración y documentación para actualizar un Codespace existente.

## Motivo

La ruta de datos no debe depender de que el usuario recuerde un comando `export` en una terminal concreta. Una sola regla aplicada tanto al lanzador como a la aplicación reduce errores y hace coherentes las rutas documentadas y mostradas en pantalla. Se conserva la posibilidad de establecer una carpeta explícita por variable de entorno.

## Alcance y límites

- Esta modificación no cifra la base SQLite ni los documentos.
- Excluir una carpeta de Git no equivale a cifrarla ni a protegerla de toda forma de copia.
- No se cambió el modelo de adquisición, el almacenamiento de originales, las funciones analíticas ni la matriz ACH.
- La nueva versión necesita una prueba de ejecución en el Codespace real del usuario después de reemplazar el código.
