from pathlib import Path

from app.config import resolve_data_dir


def test_codespaces_defaults_to_hidden_workspace_directory(tmp_path):
    actual = resolve_data_dir(
        environ={"CODESPACES": "true"},
        workspace_root=tmp_path,
        home_dir=tmp_path / "home",
    )
    assert actual == tmp_path / ".labforense-data"


def test_explicit_data_directory_takes_precedence_in_codespaces(tmp_path):
    custom = tmp_path / "private-data"
    actual = resolve_data_dir(
        environ={"CODESPACES": "true", "LABFORENSE_DATA": str(custom)},
        workspace_root=tmp_path,
    )
    assert actual == custom


def test_non_codespaces_keeps_historical_home_directory_default(tmp_path):
    actual = resolve_data_dir(
        environ={},
        workspace_root=tmp_path / "workspace",
        home_dir=tmp_path / "home",
    )
    assert actual == tmp_path / "home" / "LabForenseData"
