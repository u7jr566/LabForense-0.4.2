# Antes de utilizar LabForense 0.4.2

1. Lee `CAMBIOS_0.4.2.md`: explica qué cambia respecto de la 0.4.1, por qué, cómo actualizar y cómo comprobar.
2. Para actualizar un Codespace existente, detén Streamlit con `Ctrl+C` y conserva `.labforense-data/`; el ZIP no contiene esa carpeta.
3. Extrae los archivos del ZIP sobre la carpeta del proyecto (siempre después de respaldar datos existentes) y comprueba los hashes con `sha256sum -c SHA256SUMS`.
4. Ejecuta `bash iniciar.sh`. Comprueba que la terminal y la barra lateral indiquen `<workspace>/.labforense-data`.
5. Ejecuta `.venv/bin/python -m pytest -q`; la suite de esta revisión tiene 87 pruebas.
6. Utiliza únicamente datos sintéticos en Codespaces.

`ACTUALIZACION_0.4.1.md` y `CAMBIOS_0.4.1.md` se conservan como historial. Consulta `CONTEXTO_CONTINUACION.md` para continuar el trabajo de investigación en otra conversación.
