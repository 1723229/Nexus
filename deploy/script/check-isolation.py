#!/usr/bin/env python3
"""Reject conflicting Compose identities and writable data on the local Docker daemon."""

import json
import subprocess
import sys
from pathlib import Path


def docker_json(*args):
    return json.loads(subprocess.check_output(["docker", *args], text=True))


def overlaps(one, other):
    first, second = Path(one).resolve(), Path(other).resolve()
    return first == second or first in second.parents or second in first.parents


def environment(container):
    return dict(line.split("=", 1) for line in container["Config"].get("Env") or [] if "=" in line)


def check(config, *, starting, replacing=False):
    project = config["name"]
    api = config["services"]["api"]["environment"]
    deployment = api["SANDBOX_DEPLOYMENT"]
    network = config["networks"]["sandbox"]["name"]
    data = {
        mount["source"]
        for service in config["services"].values()
        for mount in service.get("volumes", [])
        if mount["type"] == "bind" and mount["target"] != "/var/run/docker.sock"
    }
    networks = [item["name"] for item in config["networks"].values() if not item.get("external", False)]
    conflicts = set()

    network_ids = subprocess.check_output(["docker", "network", "ls", "-q", "--no-trunc"], text=True).split()
    if network_ids:
        for existing in docker_json("network", "inspect", *network_ids):
            name = existing["Name"]
            owner = (existing.get("Labels") or {}).get("com.docker.compose.project")
            if name in networks and owner != project:
                conflicts.add(f"Docker network {name} belongs to {owner or 'another application'}")

    identifiers = subprocess.check_output(["docker", "ps", "-aq"], text=True).split()
    containers = []
    for offset in range(0, len(identifiers), 100):
        containers.extend(docker_json("container", "inspect", *identifiers[offset : offset + 100]))
    existing_identities = set()
    working_directory = Path.cwd().resolve()
    for container in containers:
        labels = container["Config"].get("Labels") or {}
        if labels.get("com.docker.compose.project") != project:
            continue
        name = container["Name"].lstrip("/")
        owner_directory = labels.get("com.docker.compose.project.working_dir")
        if not owner_directory or Path(owner_directory).resolve() != working_directory:
            conflicts.add(
                f"{name} uses Compose project {project} from {owner_directory or 'an unknown directory'}. "
                "Use the original checkout or set a distinct COMPOSE_PROJECT_NAME."
            )
            continue
        if labels.get("com.docker.compose.service") in {"api", "worker"}:
            env = environment(container)
            existing = (env.get("SANDBOX_DEPLOYMENT", deployment), env.get("SANDBOX_NETWORK", network))
            existing_identities.add(existing)
            if starting and not replacing and container["State"]["Running"] and existing != (deployment, network):
                name = container["Name"].lstrip("/")
                conflicts.add(f"{name} uses an older sandbox identity. Stop it before changing settings.")
    if not starting:
        if len(existing_identities) > 1:
            conflicts.add(f"{project} has inconsistent sandbox identities")
        elif existing_identities:
            deployment, network = next(iter(existing_identities))

    for container in containers:
        name = container["Name"].lstrip("/")
        labels = container["Config"].get("Labels") or {}
        other_project = labels.get("com.docker.compose.project")
        service = labels.get("com.docker.compose.service")
        if other_project == project:
            continue
        if other_project and service in {"api", "worker"}:
            env = environment(container)
            if env.get("SANDBOX_DEPLOYMENT") == deployment:
                conflicts.add(f"{name} ({other_project}) uses sandbox deployment {deployment}")
            if env.get("SANDBOX_NETWORK") == network:
                conflicts.add(f"{name} ({other_project}) uses sandbox network {network}")
        if labels.get("nexus.deployment") == deployment and not other_project:
            attached = container["NetworkSettings"].get("Networks") or {}
            if network in attached:
                continue
            conflicts.add(f"{name} uses sandbox deployment {deployment} outside network {network}")
        if starting:
            for mount in container["Mounts"]:
                if mount["Type"] == "bind" and any(overlaps(mount["Source"], path) for path in data):
                    conflicts.add(f"{name} ({other_project or 'standalone'}) mounts overlapping data at {mount['Source']}")

    return sorted(conflicts), deployment, network


if __name__ == "__main__":
    mode = sys.argv[1]
    starting = mode != "stop"
    conflicts, deployment, network = check(json.load(sys.stdin), starting=starting, replacing=mode == "restore")
    if conflicts:
        print("Nexus deployment isolation check failed:", file=sys.stderr)
        print(*conflicts, sep="\n", file=sys.stderr)
        sys.exit(1)
    if not starting:
        print(deployment, network)
