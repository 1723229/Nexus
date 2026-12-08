"""Exercise Compose's deployment identities and the start script against Docker."""

import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

DEPLOY = Path(__file__).resolve().parents[1]
IMAGE = "redis:7-alpine"


def command(*args, cwd=None, env=None, check=True):
    return subprocess.run(args, cwd=cwd, env=env, check=check, capture_output=True, text=True, timeout=30)


@unittest.skipUnless(shutil.which("docker") and shutil.which("bash"), "requires Linux and Docker")
class DeploymentIsolation(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory(prefix="nexus-isolation-")
        self.addCleanup(self.work.cleanup)
        self.root = Path(self.work.name).resolve()
        self.deploy = self.root / "deploy"
        self.deploy.mkdir()
        shutil.copytree(DEPLOY / "script", self.deploy / "script")
        shutil.copy(DEPLOY / "docker-compose.yml", self.deploy)
        shutil.copy(DEPLOY / ".env.example", self.deploy)
        self.stack = "nexus-qa-" + uuid4().hex[:12]
        self.env = {
            **{key: value for key, value in os.environ.items() if not key.startswith("COMPOSE_")},
            "COMPOSE_PROJECT_NAME": self.stack,
            "SANDBOX_IMAGE": IMAGE,
        }
        (self.deploy / ".env").write_text(
            "DOCKER_VOLUME_DIRECTORY=.\nSECRET_KEY=disposable-secret-for-compose-test\n"
            "POSTGRES_PASSWORD=disposable-postgres-password\nDOCKER_GID=0\n"
            f"NEXUS_DATA_DIR={self.deploy / 'data/nexus'}\n"
            "NEXUS_INTERNAL_SUBNET=192.0.2.0/26\nNEXUS_SANDBOX_SUBNET=192.0.2.64/26\n"
            f"SANDBOX_IMAGE={IMAGE}\n"
        )

    def config(self, name):
        result = command("docker", "compose", "-p", name, "config", "--format", "json", cwd=self.deploy, env=self.env)
        return json.loads(result.stdout)

    def network(self, name, project):
        command("docker", "network", "create", "--label", f"com.docker.compose.project={project}", name)
        self.addCleanup(lambda: command("docker", "network", "rm", name, check=False))

    def guard(self, mode, **overrides):
        config = command("docker", "compose", "config", "--format", "json", cwd=self.deploy, env={**self.env, **overrides})
        return subprocess.run(
            (sys.executable, str(self.deploy / "script/check-isolation.py"), mode),
            input=config.stdout,
            cwd=self.deploy,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def container(self, name, *, directory=None, service="api", running=False):
        labels = ["--label", f"com.docker.compose.project={self.stack}", "--label", f"com.docker.compose.service={service}"]
        if directory is not None:
            labels.extend(("--label", f"com.docker.compose.project.working_dir={directory}"))
        args = ["run", "-d"] if running else ["create"]
        command("docker", *args, "--pull", "never", "--name", name, *labels, IMAGE)
        self.addCleanup(lambda: command("docker", "rm", "-fv", name, check=False))

    def test_same_project_name_from_another_checkout_refuses_start_stop_and_restore(self):
        other = self.root / "different" / "deploy"
        other.mkdir(parents=True)
        name = self.stack + "-foreign-web"
        self.container(name, directory=other, service="web", running=True)
        for mode in ("start", "stop", "restore"):
            with self.subTest(mode=mode):
                result = self.guard(mode)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(str(other), result.stderr)
                self.assertIn("distinct COMPOSE_PROJECT_NAME", result.stderr)
        stopped = command("bash", "script/stop.sh", cwd=self.deploy, env=self.env, check=False)
        self.assertEqual(stopped.returncode, 1, stopped.stdout + stopped.stderr)
        self.assertEqual(command("docker", "inspect", "--format", "{{.State.Running}}", name).stdout.strip(), "true")

    def test_same_name_without_a_working_directory_is_not_proof_of_ownership(self):
        self.container(self.stack + "-unknown", service="postgres")
        result = self.guard("stop")
        self.assertEqual(result.returncode, 1)
        self.assertIn("unknown directory", result.stderr)

    def test_legacy_compose_environment_can_stop_its_own_container(self):
        env = self.deploy / ".env"
        env.write_text("\n".join(line for line in env.read_text().splitlines() if "_SUBNET=" not in line) + "\n")
        fixture = self.deploy / "legacy-compose.yml"
        fixture.write_text(f"services:\n  api:\n    image: {IMAGE}\n    pull_policy: never\n")
        compose = ("docker", "compose", "--project-directory", str(self.deploy), "-p", self.stack, "-f", str(fixture))
        self.addCleanup(lambda: command(*compose, "down", "-v", cwd=self.deploy, env=self.env, check=False))
        command(*compose, "up", "-d", "--no-build", cwd=self.deploy, env=self.env)
        identifier = command(*compose, "ps", "-q", "api", cwd=self.deploy, env=self.env).stdout.strip()
        self.assertTrue(identifier)
        result = command("bash", "script/stop.sh", cwd=self.deploy, env=self.env, check=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        stopped = command("docker", "inspect", "--format", "{{.State.Running}}", identifier, check=False)
        self.assertTrue(stopped.returncode != 0 or stopped.stdout.strip() == "false")

    def test_compose_project_names_scope_sandboxes(self):
        first = self.config(self.stack)
        second = self.config(self.stack + "-other")
        for setting in ("SANDBOX_DEPLOYMENT", "SANDBOX_NETWORK"):
            first_api = first["services"]["api"]["environment"][setting]
            second_api = second["services"]["api"]["environment"][setting]
            self.assertNotEqual(first_api, second_api)
            self.assertEqual(first_api, first["services"]["worker"]["environment"][setting])
        self.assertNotEqual(first["networks"]["sandbox"]["name"], second["networks"]["sandbox"]["name"])

    def test_explicit_sandbox_network_must_belong_to_the_same_project(self):
        name = self.stack + "-shared"
        self.network(name, self.stack + "-other")

        result = self.guard("start", SANDBOX_NETWORK=name)

        self.assertEqual(result.returncode, 1)
        self.assertIn(f"Docker network {name} belongs to {self.stack}-other", result.stderr)

    def test_explicit_sandbox_deployment_cannot_be_reused_in_another_network(self):
        other = self.stack + "-other"
        fixture = self.stack + "-fixture"
        command(
            "docker", "create", "--pull", "never", "--name", fixture,
            "--label", f"com.docker.compose.project={other}",
            "--label", "com.docker.compose.service=api",
            "--env", f"SANDBOX_DEPLOYMENT={self.stack}",
            "--env", f"SANDBOX_NETWORK={other}-sandbox",
            IMAGE,
        )
        self.addCleanup(lambda: command("docker", "rm", "-v", fixture, check=False))

        result = self.guard("start")

        self.assertEqual(result.returncode, 1)
        self.assertIn(f"{fixture} ({other}) uses sandbox deployment {self.stack}", result.stderr)

    def test_start_refuses_another_projects_bind_mount_before_building(self):
        if command("docker", "image", "inspect", IMAGE, check=False).returncode:
            self.skipTest(f"requires the local {IMAGE} image")
        data = self.deploy / "data" / "postgres"
        data.mkdir(parents=True)
        name = self.stack + "-fixture"
        command(
            "docker", "create", "--pull", "never", "--name", name,
            "--label", f"com.docker.compose.project={self.stack}-other",
            "--label", f"nexus.qa={self.stack}",
            "--mount", f"type=bind,source={data},target=/var/lib/postgresql/data",
            IMAGE,
        )
        self.addCleanup(lambda: command("docker", "rm", "-v", name, check=False))
        # Fail before a build or `compose up`, even when inspecting the fixture is the only conflict.
        fake_bin = self.root / "bin"
        fake_bin.mkdir()
        marker = self.root / "compose-up-called"
        docker = fake_bin / "docker"
        docker.write_text(
            "#!/bin/bash\n"
            'if [[ "$1" == compose && " $* " == *" up "* ]]; then\n'
            '    touch "$NEXUS_QA_UP_MARKER"\n    exit 99\nfi\n'
            'exec "$NEXUS_QA_REAL_DOCKER" "$@"\n'
        )
        docker.chmod(0o755)
        result = command(
            "bash", "script/start.sh", cwd=self.deploy, check=False,
            env={
                **self.env,
                "PATH": f"{fake_bin}:{self.env['PATH']}",
                "NEXUS_QA_UP_MARKER": str(marker),
                "NEXUS_QA_REAL_DOCKER": shutil.which("docker"),
            },
        )
        self.assertFalse(marker.exists(), result.stdout + result.stderr)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(name, result.stderr)
        self.assertIn("postgres", result.stderr)

    @unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() == 0, "restore requires root")
    def test_restore_checks_the_archived_network_before_stopping_or_moving_data(self):
        name = self.stack + "-occupied"
        self.network(name, self.stack + "-other")
        live_env = self.deploy / ".env"
        original_env = live_env.read_text()
        live_data = self.deploy / "data"
        live_data.mkdir()
        (live_data / "current").write_text("current data")

        archive_dir = self.root / "archived"
        archive_dir.mkdir()
        (archive_dir / ".env").write_text(original_env + f"SANDBOX_NETWORK={name}\n")
        (archive_dir / "data").mkdir()
        archive = self.root / "backup.tar.gz"
        with tarfile.open(archive, "w:gz") as bundle:
            bundle.add(archive_dir / ".env", arcname=".env")
            bundle.add(archive_dir / "data", arcname="data")

        # The fixture has no application containers. Record a stop request
        # without letting the script start or stop services outside the test.
        marker = self.root / "stop-called"
        stop = self.deploy / "script/stop.sh"
        stop.write_text('#!/bin/bash\n: > "$NEXUS_QA_STOP_MARKER"\n')
        stop.chmod(0o755)
        result = command(
            "bash", "script/restore.sh", str(archive), cwd=self.deploy, check=False,
            env={**self.env, "NEXUS_QA_STOP_MARKER": str(marker)},
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"Docker network {name} belongs to {self.stack}-other", result.stderr)
        self.assertFalse(marker.exists(), result.stdout)
        self.assertEqual(live_env.read_text(), original_env)
        self.assertEqual((live_data / "current").read_text(), "current data")

    @unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() == 0, "restore requires root")
    def test_legacy_archive_passes_preflight_without_changing_live_env(self):
        current = self.deploy / ".env"
        original = current.read_text()
        archive_dir = self.root / "archived"
        archive_dir.mkdir()
        (archive_dir / "data").mkdir()
        (archive_dir / ".env").write_text("\n".join(line for line in original.splitlines() if "_SUBNET=" not in line) + "\n")
        archive = self.root / "legacy.tar.gz"
        with tarfile.open(archive, "w:gz") as bundle:
            bundle.add(archive_dir / ".env", arcname=".env")
            bundle.add(archive_dir / "data", arcname="data")
        # Check the real Compose and Docker preflight; stop before modifying the test deployment.
        stop = self.deploy / "script/stop.sh"
        stop.write_text("#!/bin/bash\nexit 42\n")
        stop.chmod(0o755)
        result = command("bash", "script/restore.sh", str(archive), cwd=self.deploy, env=self.env, check=False)
        self.assertEqual(result.returncode, 42, result.stdout + result.stderr)
        self.assertEqual(current.read_text(), original)

    def test_upgrade_runs_the_backup_from_a_fresh_checkout(self):
        backup = self.deploy / "script/backup.sh"
        backup.write_text("#!/bin/bash\nprintf 'backup fixture ran\\n'\nexit 42\n")
        backup.chmod(0o644)

        result = command("bash", "script/upgrade.sh", cwd=self.deploy, env=self.env, check=False)

        self.assertEqual(result.returncode, 42, result.stdout + result.stderr)
        self.assertIn("backup fixture ran", result.stdout)


if __name__ == "__main__":
    unittest.main()
