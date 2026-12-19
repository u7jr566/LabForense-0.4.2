# Actualización de LabForense 0.4.0 a 0.4.1

## Qué corrige

La versión 0.4.1 unifica la selección del directorio de datos. En GitHub Codespaces, el valor predeterminado es `<workspace>/.labforense-data`; en Ubuntu conserva `~/LabForenseData`. Una variable `LABFORENSE_DATA` definida explícitamente siempre tiene prioridad.

La configuración se aplica en dos puntos: `iniciar.sh` establece y crea la ruta antes de arrancar Streamlit; `app/config.py` y `app/main.py` aplican el mismo criterio como respaldo cuando Streamlit se inicia directamente. `.devcontainer/devcontainer.json` ya definía esta ruta mediante `remoteEnv`, y `.gitignore` ya excluía `.labforense-data/`; se conservaron.

## Cómo actualizar un Codespace existente

1. Detén Streamlit con `Ctrl+C` en la terminal donde corre.
2. Haz una copia de seguridad independiente de `.labforense-data/` si ya contiene datos que deseas conservar.
3. Actualiza los archivos de código con los de este paquete, sin borrar `.labforense-data/`. La carpeta de datos no se incluye en este ZIP.
4. Abre una terminal en la raíz del proyecto y ejecuta:

   ```bash
   bash iniciar.sh
   ```

5. La terminal debe mostrar `Directorio de datos de Codespaces: .../.labforense-data`. La aplicación debe mostrar la misma ruta en la barra lateral.
6. En una segunda terminal, verifica la ruta y el filtro Git:

   ```bash
   printf 'LABFORENSE_DATA=%s\n' "$LABFORENSE_DATA"
   git check-ignore -v .labforense-data/
   ```

   Nota: `LABFORENSE_DATA` estará definida en la terminal que lanzó `iniciar.sh`. Una terminal nueva puede recibir la variable desde `devcontainer.json`; si el Codespace fue creado antes de esa configuración, el arranque mediante `iniciar.sh` sigue estableciendo la ruta para el proceso de la aplicación.

No ejecutes `git add -f` sobre `.labforense-data/`. No subas bases de datos, originales, informes privados, respaldos ni secretos al repositorio.

## Precaución

`.gitignore` solo controla lo que Git incorpora normalmente; no cifra ni protege frente a copias manuales. Codespaces no debe utilizarse como almacenamiento de evidencia real.
