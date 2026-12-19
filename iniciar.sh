#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

# Codespaces data must live in the workspace, not in /home/codespace by default.
# Respect an explicit LABFORENSE_DATA value (for example, one set by devcontainer.json).
if [ "${CODESPACES:-}" = "true" ]; then
  export LABFORENSE_DATA="${LABFORENSE_DATA:-$PWD/.labforense-data}"
  mkdir -p "$LABFORENSE_DATA"
  echo "Directorio de datos de Codespaces: $LABFORENSE_DATA"
fi

PYTHON="${PYTHON:-python3}"
if ! command -v "$PYTHON" >/dev/null 2>&1; then echo "No se encontró $PYTHON"; exit 1; fi
if ! "$PYTHON" -c 'import sys; sys.exit(sys.version_info < (3,11))'; then echo "Se requiere Python 3.11 o superior."; exit 1; fi
MARKER=".venv/.labforense-requirements-hash"
HASH="$(sha256sum requirements.txt | awk '{print $1}')"
if [ ! -x .venv/bin/python ] || [ "$(cat "$MARKER" 2>/dev/null || true)" != "$HASH" ]; then
  echo "Preparando entorno Python aislado. Esta primera instalación requiere Internet y descarga las dependencias fijadas."
  "$PYTHON" -m venv .venv
  .venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt
  printf '%s\n' "$HASH" > "$MARKER"
fi
if [ "${1:-}" = "--solo-instalar" ]; then echo "Preparación terminada."; exit 0; fi
PORT="${PUERTO:-8501}"
OPTS=(--server.headless true --server.port "$PORT")
if [ "${CODESPACES:-}" = "true" ]; then
  OPTS+=(--server.address 0.0.0.0 --browser.serverAddress localhost)
  echo "GitHub Codespaces: mantén el puerto $PORT en Private y utiliza solo datos sintéticos."
else
  OPTS+=(--server.address 127.0.0.1 --server.allowedHosts localhost --server.allowedHosts 127.0.0.1)
  echo "Abre http://127.0.0.1:$PORT. Detén la aplicación con Ctrl+C."
fi
exec .venv/bin/python -m streamlit run app/main.py "${OPTS[@]}"
