# LabForense 0.3

Laboratorio local para registrar archivos CSV, analizarlos y poder demostrar después **qué archivo se analizó, con qué operación y qué resultado dio**. Funciona en Ubuntu Linux y en GitHub Codespaces.

**Lo que no hace:** no prueba autenticidad ni autoría, no es cadena de custodia legal y un hash coincidente solo significa "estos son los mismos bytes que se registraron".

## En GitHub Codespaces

> En Codespaces usa **solo datos sintéticos** (inventados).

1. Abre un Codespace (puede ser el que ya usas) y arrastra `LabForense-0.3.zip` al explorador de archivos de la izquierda.
2. En la terminal, ejecuta estos comandos:

   ```bash
   mv LabForense-0.3.zip /workspaces/    # saca el ZIP de tu repositorio actual
   cd /workspaces                        # carpeta que Codespaces conserva
   unzip LabForense-0.3.zip              # crea LabForense-0.3/ sin tocar tu 0.2
   cd LabForense-0.3
   bash iniciar.sh                       # prepara el entorno y arranca
   ```

3. Abre la pestaña **PORTS**, entra al puerto que indique la terminal (normalmente 8501) y déjalo en **Private**. Si tu 0.2 está abierta en el 8501, la 0.3 usará el 8502.

## En Ubuntu Linux

Con el ZIP en `Descargas`:

```bash
cd ~
unzip ~/Descargas/LabForense-0.3.zip   # crea ~/LabForense-0.3, separada de tu 0.1
cd ~/LabForense-0.3
bash iniciar.sh
```

Abre en el navegador la dirección que aparece (normalmente `http://127.0.0.1:8501`). Para detener la app: `Ctrl+C`.

Si dice que no puede crear el entorno: `sudo apt update && sudo apt install python3-venv` y repite `bash iniciar.sh`.

**Qué hace `iniciar.sh`:** la primera vez crea `.venv/` dentro de esta carpeta y descarga las librerías fijadas en `requirements-lock.txt` (unos 150 MB; ocupan cerca de 500 MB). No usa `sudo`, no toca tu `.venv` de la 0.1 ni el de la 0.2. Las siguientes veces arranca directamente. Requiere Python 3.11 o superior (probado con 3.11, 3.13 y 3.14.2).

## Cómo se usa

1. **Crear investigación** (panel izquierdo).
2. **Adquirir CSV:** el original se guarda en solo lectura y se registra su SHA-256.
3. **Analizar CSV:** elige codificación, delimitador, columnas y **separador decimal**; la app no adivina los dos últimos. Descarga el resultado y el manifiesto.
4. **Bitácora:** verifica la cadena y **descarga el ancla**. Guárdala fuera del equipo: sin ella no se puede detectar que alguien borró los últimos eventos.
5. **Diagnóstico:** verifica todos los archivos y descarga un respaldo ZIP.

Para probar, usa `tests/datos/muestra_sintetica.csv` (tu muestra de la 0.2). Agrupando por `categoria`, sumando `importe` con **Punto**, debe salir: Obras **0.30** y Servicios **10000000000000001.30**.

## Reglas de lectura

| Caso | Qué hace la app |
|---|---|
| Fila con más o menos campos que el encabezado | Se detiene y dice la línea |
| Líneas vacías | Las omite y dice cuántas |
| `00123`, `'texto'`, filas que empiezan con `#` | Se conservan tal cual, como texto |
| Celda vacía | Se cuenta como vacía |
| `N/D`, `NA`, `n/a`, `null`, `none`, `nd` | Se cuenta como no disponible |
| Otro texto en la columna sumada | No se suma; se avisa con ejemplos |
| `1.234` con separador **Coma** | Mil doscientos treinta y cuatro |
| `1.234` con separador **Punto** | Uno coma doscientos treinta y cuatro |
| `1e5`, `$10`, `(10)`, `10 %` | No se suman; se avisa |
| Exportar resultado a CSV | Antepone `'` a textos que Excel ejecutaría como fórmula |

Límites: 20 MB por archivo, 2 000 000 de filas, 500 columnas, 100 000 categorías y 38 dígitos exactos.

## Tus datos

Todo queda en `datos/` (excluida de Git). La 0.3 **no abre** bases de la 0.1 ni de la 0.2 y no las modifica. No está cifrada y el ZIP de respaldo tampoco.

Para revisar un respaldo sin tocar lo actual:

```bash
unzip respaldo_labforense_FECHA.zip -d ~/revision       # extrae en una carpeta nueva
cd ~/revision && sha256sum -c SHA256SUMS                # comprueba cada archivo
LABFORENSE_DATA=~/revision bash ~/LabForense-0.3/iniciar.sh   # abre esa copia
```

## Pruebas

```bash
bash iniciar.sh --solo-instalar                      # si aún no preparaste el entorno
.venv/bin/python -m pip install -r requirements-dev.txt   # añade pytest solo aquí
.venv/bin/python -m pytest -q                        # usa datos inventados en carpetas temporales
```

## Auditorías de tus versiones anteriores

Ver `auditoria/AUDITORIA.md`. Los dos scripts trabajan sobre **copias temporales** y datos inventados:

```bash
~/LabForense/.venv/bin/python -I auditoria/reproducir_0_1.py ~/LabForense/app/main.py
python -B -P auditoria/probar_alpha.py /workspaces/LabForense-0.2-Alpha
```

El primero se ejecuta en Ubuntu (0.1) y el segundo en tu Codespace (0.2 Alpha).
