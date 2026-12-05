"""Read a version-pinned SkillHub package, validating every file before use."""

import base64
import hashlib
import io
import json
import os
import sys
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

package = json.loads(sys.stdin.read())
cache = os.environ.get("NEXUS_E2E_SKILLHUB_CACHE")
archive = None
if not cache:
    with urlopen(package["skill"]["url"], timeout=45) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != package["skill"]["archiveSha256"]:
        raise ValueError("SkillHub archive differs from the tested release")
    archive = ZipFile(io.BytesIO(data))
result = []
for item in package["skill"]["files"]:
    name = item["path"]
    if not name or Path(name).is_absolute() or ".." in Path(name).parts:
        raise ValueError("Invalid manifest path")
    data = (
        (Path(cache) / package["slug"] / name).read_bytes()
        if cache
        else archive.read(name)
    )
    if len(data) != item["bytes"] or hashlib.sha256(data).hexdigest() != item["sha256"]:
        raise ValueError(f"Invalid content for {package['slug']}/{name}")
    result.append(
        {
            "path": name,
            "content_base64": base64.b64encode(data).decode("ascii"),
            "mode": 0o755 if name.endswith((".py", ".sh")) else 0o644,
        }
    )
print(json.dumps(result))
