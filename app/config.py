"""Runtime configuration for LabForense.

The explicit LABFORENSE_DATA environment variable always wins. In GitHub
Codespaces, the safe default is a hidden workspace directory excluded by Git.
On a normal local machine, preserve the historical ~/LabForenseData default.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Mapping


def resolve_data_dir(
    environ: Mapping[str, str] | None = None,
    workspace_root: str | Path | None = None,
    home_dir: str | Path | None = None,
) -> Path:
    """Return the configured data directory without creating it.

    Priority:
      1. LABFORENSE_DATA, when explicitly supplied.
      2. <workspace>/.labforense-data inside GitHub Codespaces.
      3. ~/LabForenseData on other environments.

    ``workspace_root`` and ``home_dir`` are injectable for deterministic tests.
    """
    env = os.environ if environ is None else environ
    configured = env.get("LABFORENSE_DATA", "").strip()
    if configured:
        return Path(configured).expanduser()

    is_codespaces = env.get("CODESPACES", "").strip().lower() in {"true", "1", "yes"}
    if is_codespaces:
        root = (
            Path(workspace_root).expanduser()
            if workspace_root is not None
            else Path(__file__).resolve().parents[1]
        )
        return root / ".labforense-data"

    home = Path(home_dir).expanduser() if home_dir is not None else Path.home()
    return home / "LabForenseData"
