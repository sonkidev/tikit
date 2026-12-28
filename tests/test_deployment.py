"""Exercise the deployment entry point with local Git and a fake Docker CLI."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/deploy-main.sh"
ORIGIN = "https://github.com/sonkidev/tikit.git"
REQUIRED = ("git", "bash", "flock", "realpath")


MOCK_DOCKER = """#!/usr/bin/env python3
import json
import os
import subprocess
import sys

args = sys.argv[1:]
with open(os.environ["DOCKER_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(args) + "\\n")
if args[0] == "inspect":
    template = args[2]
    if "working_dir" in template:
        print(os.environ["CHECKOUT"])
    elif "config_files" in template:
        print(os.environ["CHECKOUT"] + "/compose.yaml")
    elif "Health.Status" in template:
        print(os.getenv("HEALTH", "healthy"))
    elif template == "{{.Image}}":
        print("sha256:" + "a" * 64)
    elif template == "{{.State.Running}} {{.State.Restarting}}":
        print("true false")
    else:
        raise SystemExit(2)
elif args[0] == "compose":
    # Skip the fixed project directory, project name, env file and config.
    assert args[1:9] == [
        "--project-directory", os.environ["CHECKOUT"], "--project-name", "tikit",
        "--env-file", os.environ["CHECKOUT"] + "/.env",
        "-f", os.environ["CHECKOUT"] + "/compose.yaml",
    ]
    command = args[9:]
    if command[0] == "ps":
        print(("b" if command[-1] == "bot" else "c") * 64)
    elif command == ["config", "--quiet"]:
        pass
    elif command == ["build", "bot"]:
        if os.getenv("FAIL_BUILD"):
            raise SystemExit(9)
        if os.getenv("ADVANCE_SHA"):
            subprocess.run(
                ["git", "--git-dir", os.environ["BARE"], "update-ref",
                 "refs/heads/main", os.environ["ADVANCE_SHA"]],
                check=True,
            )
    elif command == [
        "up", "-d", "--no-deps", "--no-build", "--wait",
        "--wait-timeout", "60", "bot"
    ]:
        pass
    else:
        raise SystemExit(2)
else:
    raise SystemExit(2)
"""


@unittest.skipUnless(
    os.name == "posix"
    and hasattr(os, "geteuid")
    and os.geteuid() != 0
    and all(shutil.which(tool) for tool in REQUIRED),
    "Requires a non-root Linux Git/Bash/flock/realpath environment",
)
class DeploymentTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="tikit-deploy-test-")
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name).resolve()
        self.source = self.base / "source"
        self.bare = self.base / "remote.git"
        self.checkout = self.base / "checkout"
        self.log = self.base / "docker.log"
        self.bin = self.base / "bin"
        self.bin.mkdir()
        docker = self.bin / "docker"
        docker.write_text(MOCK_DOCKER, encoding="utf-8")
        docker.chmod(0o700)
        sleep = self.bin / "sleep"
        sleep.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
        sleep.chmod(0o700)

        self.git("init", "-b", "main", str(self.source), cwd=self.base)
        self.git("config", "user.email", "test@example.invalid", cwd=self.source)
        self.git("config", "user.name", "Deployment fixture", cwd=self.source)
        (self.source / ".gitignore").write_text(".env\n")
        (self.source / "compose.yaml").write_text("services: {}\n")
        (self.source / "version").write_text("old\n")
        self.git("add", ".", cwd=self.source)
        self.git("commit", "-m", "Initial revision", cwd=self.source)
        self.old = self.git("rev-parse", "HEAD", cwd=self.source)
        self.git("clone", "--bare", str(self.source), str(self.bare), cwd=self.base)
        self.git("clone", str(self.bare), str(self.checkout), cwd=self.base)
        self.git("remote", "set-url", "origin", ORIGIN, cwd=self.checkout)
        self.git("config", f"url.{self.bare}.insteadOf", ORIGIN, cwd=self.checkout)
        self.git("config", "protocol.file.allow", "always", cwd=self.checkout)
        (self.checkout / ".env").write_text("BOT_TOKEN=synthetic-test-value\n")
        self.new = self.commit("new", "main")

    def git(self, *args, cwd):
        result = subprocess.run(
            ["git", *args], cwd=cwd, check=True, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        return result.stdout.strip()

    def commit(self, value, branch):
        (self.source / "version").write_text(value + "\n")
        self.git("commit", "-am", value, cwd=self.source)
        sha = self.git("rev-parse", "HEAD", cwd=self.source)
        self.git("push", str(self.bare), f"HEAD:refs/heads/{branch}", cwd=self.source)
        return sha

    def deploy(self, sha, **overrides):
        env = dict(
            os.environ,
            PATH=os.pathsep.join([str(self.bin), os.environ["PATH"]]),
            SSH_ORIGINAL_COMMAND=f"deploy {sha}",
            DOCKER_LOG=str(self.log),
            CHECKOUT=str(self.checkout),
            BARE=str(self.bare),
            **overrides,
        )
        return subprocess.run(
            ["bash", str(SCRIPT), str(self.checkout), "tikit"], env=env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            timeout=30,
        )

    def actions(self):
        if not self.log.exists():
            return []
        return [
            args[9:] for args in map(json.loads, self.log.read_text().splitlines())
            if args[0] == "compose"
        ]

    def test_success_targets_only_bot_and_preserves_env(self):
        result = self.deploy(self.new)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.checkout), self.new)
        self.assertEqual((self.checkout / ".env").read_text(), "BOT_TOKEN=synthetic-test-value\n")
        actions = self.actions()
        build = ["build", "bot"]
        deploy = ["up", "-d", "--no-deps", "--no-build", "--wait", "--wait-timeout", "60", "bot"]
        self.assertLess(actions.index(build), actions.index(deploy))
        self.assertEqual([args for args in actions if args[0] in ("up", "down", "build")], [build, deploy])

    def test_rejects_malformed_ssh_command(self):
        result = self.deploy(self.new + "; whoami")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.actions(), [])

    def test_skips_stale_sha(self):
        result = self.deploy(self.old)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Skipping superseded", result.stdout)
        self.assertEqual(self.actions(), [])

    def test_rejects_dirty_checkout(self):
        (self.checkout / "version").write_text("local modifications")
        self.assertNotEqual(self.deploy(self.new).returncode, 0)
        self.assertEqual(self.actions(), [])
        self.assertEqual((self.checkout / "version").read_text(), "local modifications")

    def test_build_failure_restores_source_without_restart(self):
        result = self.deploy(self.new, FAIL_BUILD="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.checkout), self.old)
        self.assertIn(["build", "bot"], self.actions())
        self.assertFalse(any(args[0] == "up" for args in self.actions()))

    def test_new_push_during_build_never_restarts_stale_version(self):
        later = self.commit("later", "later")
        result = self.deploy(self.new, ADVANCE_SHA=later)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Skipping superseded main commit after build", result.stdout)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.checkout), self.old)
        self.assertFalse(any(args[0] == "up" for args in self.actions()))

    def test_unhealthy_database_blocks_deploy(self):
        result = self.deploy(self.new, HEALTH="unhealthy")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("MongoDB is not healthy", result.stderr)
        self.assertNotIn(["build", "bot"], self.actions())
