#!/usr/bin/env python3
"""Fill missing Compose subnets without overlapping any bridge on this daemon."""

import ipaddress
import json
import os
import re
import subprocess
import sys
from pathlib import Path

KEYS = ("NEXUS_INTERNAL_SUBNET", "NEXUS_SANDBOX_SUBNET")


def select(taken, configured):
    occupied = [ipaddress.ip_network(cidr, strict=False) for cidr in taken]
    pinned = [ipaddress.ip_network(cidr, strict=False) for cidr in configured.values() if cidr]
    if len(pinned) == 2 and pinned[0].overlaps(pinned[1]):
        raise ValueError("The internal and sandbox subnets overlap.")
    occupied.extend(pinned)
    result = {}
    for name in KEYS:
        if configured[name]:
            continue
        for index in range(240, 255):
            candidate = ipaddress.ip_network(f"172.31.{index}.0/24")
            if not any(candidate.overlaps(other) for other in occupied):
                occupied.append(candidate)
                result[name] = str(candidate)
                break
        else:
            raise ValueError(f"No free Nexus subnet on this daemon. Set {name} explicitly.")
    return result


def docker_subnets():
    ids = subprocess.check_output(["docker", "network", "ls", "-q", "--no-trunc"], text=True).split()
    for start in range(0, len(ids), 100):
        networks = json.loads(subprocess.check_output(["docker", "network", "inspect", *ids[start:start + 100]], text=True))
        for network in networks:
            for config in network.get("IPAM", {}).get("Config") or []:
                if config.get("Subnet"):
                    yield config["Subnet"]


def fill(path: Path) -> None:
    # Read only these dotenv keys; no shell expansion or evaluation of archived content.
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    names = re.compile(r"^\s*(?:export\s+)?(" + "|".join(KEYS) + r")\s*=\s*(.*)$")
    values = {}
    for line in lines:
        if match := names.match(line):
            values[match[1]] = match[2].split("#", 1)[0].strip().strip("\"'")
    configured = {key: os.environ.get(key, values.get(key, "")) for key in KEYS}
    updates = select(docker_subnets() if not all(configured.values()) else (), configured)
    if not updates:
        return
    preserved = [line for line in lines if not (match := names.match(line)) or match[1] not in updates]
    preserved.extend(f"{key}={value}" for key, value in updates.items())
    path.write_text("\n".join(preserved) + "\n", encoding="utf-8")


if __name__ == "__main__":
    try:
        fill(Path(sys.argv[1]))
    except (ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
