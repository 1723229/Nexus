"""Read installed ACP and CLI package metadata inside a disposable sandbox image."""

import json
import re
import shutil
import sys
from pathlib import Path


def manifest(path):
    try:
        with path.open(encoding="utf-8") as stream:
            data = json.loads(stream.read(256 * 1024))
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def version(value):
    return value if isinstance(value, str) and re.fullmatch(r"[0-9][0-9a-zA-Z.+-]{0,59}", value) else None


def inspect_adapter(binary, package, cli_package, version_field):
    executable = shutil.which(binary)
    if executable and not package:
        return {"installed": True, "adapter_version": None, "cli_version": None}
    if executable:
        for directory in Path(executable).resolve().parents:
            metadata = manifest(directory / "package.json")
            if metadata.get("name") == package:
                cli = manifest(directory / "node_modules" / cli_package / "package.json") if cli_package else {}
                return {
                    "installed": bool(cli) if cli_package else True,
                    "adapter_version": version(metadata.get("version")),
                    "cli_version": version(cli.get(version_field)),
                }
    return {"installed": False, "adapter_version": None, "cli_version": None}


if __name__ == "__main__":
    specs = json.loads(sys.argv[1])
    print(json.dumps({identifier: inspect_adapter(*spec) for identifier, spec in specs.items()}))
