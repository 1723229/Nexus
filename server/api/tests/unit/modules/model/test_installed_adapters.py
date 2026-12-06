"""Reported versions should come from the chosen sandbox filesystem."""

import json

from src.infrastructure.sandbox.inspect_adapters import inspect_adapter


def test_installed_metadata_comes_from_the_executable_package(tmp_path, monkeypatch):
    pkg = tmp_path / "adapter"
    executable = pkg / "bin" / "acp"
    executable.parent.mkdir(parents=True)
    executable.touch()
    executable.chmod(0o755)
    monkeypatch.setenv("PATH", str(executable.parent))
    (pkg / "package.json").write_text(json.dumps({"name": "@demo/adapter", "version": "1.2.3"}))
    cli = pkg / "node_modules" / "@demo" / "cli"
    cli.mkdir(parents=True)
    (cli / "package.json").write_text(json.dumps({"version": "4.5.6"}))
    assert inspect_adapter("acp", "@demo/adapter", "@demo/cli", "version") == {
        "installed": True,
        "adapter_version": "1.2.3",
        "cli_version": "4.5.6",
    }
    assert not inspect_adapter("acp", "@other/adapter", "@demo/cli", "version")["installed"]
    assert not inspect_adapter("missing", "@demo/adapter", "@demo/cli", "version")["installed"]
