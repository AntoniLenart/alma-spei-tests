"""Bring the Alma Spei stack up fresh for a test session, and tear it down.

Lifecycle (``up``):

  1. preflight the toolchain;
  2. ``bb init`` in the app repo so the ``.secrets`` files exist, and
     ``npm ci --ignore-scripts`` when ``node_modules`` is missing (the
     frontend build needs the locked React packages);
  3. ``docker compose down -v`` then ``up -d --wait db`` under a dedicated
     compose project + host port, giving a clean DB volume each session
     (the role-bootstrap init script only runs on a fresh volume);
  4. ``clojure -M:migrate up`` with migration credentials;
  5. provision the QA administrator (``provision_admin.clj``) and keep its
     one-time temporary password in memory - the ``api`` fixture rotates it;
  6. ``clojure -M:ui ... release app`` to compile the frontend assets;
  7. start the backend (``clojure -M:run``) serving API + assets on loopback,
     in the app's synthetic import mode unless ``ALMA_TEST_SYNTHETIC_IMPORTS=0``
     (imports can only be committed with its labelled test backup receipts);
  8. poll ``/api/health/ready`` until it reports 200.

Teardown (``down``) stops the backend process and removes the DB volume.

All subprocesses inherit the current environment plus the Alma_* overrides so
the backend, migrator and compose all agree on ports and credentials. Backend
stdout/stderr is captured to ``reports/stack/backend.log`` for debugging.
"""

import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from alma_spei_tests.config import Settings
from alma_spei_tests.constants import TEMPORARY_PASSWORD_MIN_LENGTH
from alma_spei_tests.logging_setup import get_logger
from alma_spei_tests.orchestration import toolchain

log = get_logger("orchestration")

PROVISION_SCRIPT = Path(__file__).with_name("provision_admin.clj")

#: ``:key value`` pairs of the EDN map the seed-demo loader prints.
_EDN_PAIR = re.compile(r":([a-z-]+) :?([\w-]+)")


class StackError(RuntimeError):
    """Raised when the stack cannot be brought up or becomes unhealthy."""


@dataclass(frozen=True)
class CommandResult:
    """Outcome of one app command run against the stack (never raises on failure)."""

    returncode: int
    stdout: str
    stderr: str


@dataclass(frozen=True)
class SeedResult(CommandResult):
    """Outcome of one run of the app's synthetic-data loader (``bb seed-demo``)."""

    @property
    def summary(self) -> dict[str, str]:
        """The EDN map printed on success, e.g. ``{"status": "loaded", "donors": "20"}``."""
        lines = [line for line in self.stdout.splitlines() if line.strip()]
        return dict(_EDN_PAIR.findall(lines[-1])) if lines else {}


class Stack:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._backend: subprocess.Popen | None = None
        self._backend_log: Path | None = None
        #: Set by up() when it provisioned the admin; None with ALMA_NO_ORCHESTRATION.
        self.admin_temporary_password: str | None = None

    # --- environment ----------------------------------------------------------
    def _base_env(self) -> dict[str, str]:
        """App/migrator/compose env: ports + the single app secret source."""
        env = dict(os.environ)
        env["ALMA_DB_PORT"] = str(self.settings.db_port)
        env["ALMA_HTTP_PORT"] = str(self.settings.http_port)
        env["ALMA_HTTP_HOST"] = self.settings.http_host
        env["ALMA_DB_HOST"] = self.settings.db_host
        env["ALMA_DB_NAME"] = self.settings.db_name
        env["ALMA_DB_PASSWORD_FILE"] = str(self.settings.app_password_file)
        # Isolate from a dev stack sharing the app repo's compose file.
        env["COMPOSE_PROJECT_NAME"] = self.settings.compose_project
        env["ALMA_SYNTHETIC_IMPORTS"] = "true" if self.settings.synthetic_imports else "false"
        return env

    def _migration_env(self) -> dict[str, str]:
        env = self._base_env()
        env["ALMA_MIGRATION_USER"] = self.settings.migration_user
        env["ALMA_MIGRATION_PASSWORD_FILE"] = str(self.settings.migration_password_file)
        return env

    # --- process helpers ------------------------------------------------------
    def _run(
        self, args: list[str], env: dict[str, str], step: str
    ) -> subprocess.CompletedProcess[str]:
        log.info("stack: %s -> %s", step, " ".join(args))
        result = subprocess.run(
            _resolved(args),
            cwd=self.settings.app_repo,
            env=env,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise StackError(
                f"Stack step failed: {step}\n"
                f"command: {' '.join(args)}\n"
                f"exit code: {result.returncode}\n"
                f"stderr (tail):\n{result.stderr[-2000:]}"
            )
        return result

    def _compose(self, *args: str) -> list[str]:
        s = self.settings
        return [
            s.docker_cmd,
            "compose",
            "-p",
            s.compose_project,
            "-f",
            str(s.compose_file),
            *args,
        ]

    # --- lifecycle ------------------------------------------------------------
    def up(self):
        if not self.settings.orchestrate:
            log.info("stack: ALMA_NO_ORCHESTRATION set; assuming app at %s", self.settings.base_url)
            self._wait_ready()
            return

        toolchain.check(self.settings)

        self._backend_log = self._prepare_log_file()

        # 2. secrets
        self._run([self.settings.bb_cmd, "init"], self._base_env(), "bb init (secrets)")
        if not (self.settings.app_repo / "node_modules").is_dir():
            self._run(
                [self.settings.npm_cmd, "ci", "--ignore-scripts"],
                self._base_env(),
                "npm ci (frontend dependencies)",
            )

        # 3. fresh database
        self._run(
            self._compose("down", "-v", "--remove-orphans"), self._base_env(), "compose down -v"
        )
        self._run(self._compose("up", "-d", "--wait", "db"), self._base_env(), "compose up db")

        # 4. migrations
        self._run(
            [self.settings.clojure_cmd, "-Srepro", "-M:migrate", "up"],
            self._migration_env(),
            "migrate up",
        )

        # 5. QA administrator
        self.admin_temporary_password = self._provision_admin()

        # 6. compiled frontend assets
        self._run(
            [
                self.settings.clojure_cmd,
                "-Srepro",
                "-M:ui",
                "-m",
                "shadow.cljs.devtools.cli",
                "release",
                "app",
            ],
            self._base_env(),
            "frontend release build",
        )

        # 7. backend
        self._start_backend()

        # 8. readiness
        self._wait_ready()
        log.info("stack: ready at %s", self.settings.base_url)

    def _provision_admin(self) -> str:
        env = self._base_env()
        env["ALMA_QA_ADMIN_USERNAME"] = self.settings.admin_username
        env["ALMA_QA_ADMIN_DISPLAY_NAME"] = self.settings.admin_display_name
        result = self._run(
            [self.settings.clojure_cmd, "-Srepro", "-M", str(PROVISION_SCRIPT)],
            env,
            "provision QA admin",
        )
        lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        password = lines[-1] if lines else ""
        if len(password) < TEMPORARY_PASSWORD_MIN_LENGTH:  # never log the value itself
            raise StackError("QA admin provisioning printed no temporary password.")
        return password

    def _prepare_log_file(self) -> Path:
        stack_dir = _repo_reports_dir() / "stack"
        stack_dir.mkdir(parents=True, exist_ok=True)
        return stack_dir / "backend.log"

    def _start_backend(self):
        assert self._backend_log is not None
        log.info("stack: starting backend -> %s", self._backend_log)
        handle = self._backend_log.open("w", encoding="utf-8")
        self._backend = subprocess.Popen(
            _resolved([self.settings.clojure_cmd, "-Srepro", "-M:run"]),
            cwd=self.settings.app_repo,
            env=self._base_env(),
            stdout=handle,
            stderr=subprocess.STDOUT,
        )

    def _wait_ready(self):
        url = f"{self.settings.base_url}/api/health/ready"
        deadline = time.monotonic() + self.settings.readiness_timeout_s
        last_error: str = "no attempt made"
        while time.monotonic() < deadline:
            if self._backend is not None and self._backend.poll() is not None:
                raise StackError(
                    f"Backend process exited early (code {self._backend.returncode}). "
                    f"See {self._backend_log}."
                )
            try:
                with urllib.request.urlopen(url, timeout=5) as resp:  # noqa: S310 (loopback only)
                    if resp.status == 200:
                        return
                    last_error = f"HTTP {resp.status}"
            except (urllib.error.URLError, OSError, TimeoutError) as exc:
                last_error = str(exc)
            time.sleep(1.0)
        raise StackError(
            f"App not ready at {url} within {self.settings.readiness_timeout_s}s "
            f"(last: {last_error}). See {self._backend_log}."
        )

    def restart_backend(self):
        """Stop and restart just the backend process, then wait for readiness.

        Used by disruptive tests. No-op's cleanly when orchestration is off
        (there is no process we own to restart).
        """
        if not self.settings.orchestrate:
            raise StackError(
                "Cannot restart backend: orchestration is disabled (ALMA_NO_ORCHESTRATION)."
            )
        log.info("stack: restarting backend")
        self._stop_backend()
        self._start_backend()
        self._wait_ready()

    def seed_demo(self, username: str) -> SeedResult:
        """Run the synthetic-data loader with ``username`` as its audit actor.

        The same command ``bb seed-demo`` runs, with the stack's database settings.
        A non-zero exit is returned rather than raised, so tests can check refusals.
        """
        args = [self.settings.clojure_cmd, "-Srepro", "-M:seed-demo", username]
        log.info("stack: seed-demo -> %s", " ".join(args))
        result = subprocess.run(
            _resolved(args),
            cwd=self.settings.app_repo,
            env=self._base_env(),
            capture_output=True,
            text=True,
        )
        return SeedResult(result.returncode, result.stdout, result.stderr)

    def source_fixtures(self, directory: Path) -> CommandResult:
        """Run ``bb source-fixtures`` to write the synthetic master and tax files to ``directory``.

        The generator needs no database; a non-zero exit is returned rather than raised.
        """
        return self._command(
            [self.settings.bb_cmd, "source-fixtures", str(directory)], self._utf8_env()
        )

    def bootstrap_admin(self, username: str, display_name: str) -> CommandResult:
        """Run the app's first-administrator bootstrap again, for another account.

        The same service call that provisioned the QA administrator; the app must
        refuse it now that an account exists.
        """
        env = self._utf8_env()
        env["ALMA_QA_ADMIN_USERNAME"] = username
        env["ALMA_QA_ADMIN_DISPLAY_NAME"] = display_name
        return self._command(
            [self.settings.clojure_cmd, "-Srepro", "-M", str(PROVISION_SCRIPT)], env
        )

    def create_admin_without_terminal(self) -> CommandResult:
        """The command behind ``bb create-admin``, with no console attached."""
        args = [self.settings.clojure_cmd, "-Srepro", "-M:create-admin"]
        return self._command(args, self._utf8_env())

    def _utf8_env(self) -> dict[str, str]:
        """The stack env with the JVM writing UTF-8, so Polish messages decode everywhere."""
        env = self._base_env()
        env["JAVA_TOOL_OPTIONS"] = "-Dstdout.encoding=UTF-8 -Dstderr.encoding=UTF-8"
        return env

    def _command(self, args: list[str], env: dict[str, str]) -> CommandResult:
        log.info("stack: %s", " ".join(args))
        result = subprocess.run(
            _resolved(args),
            cwd=self.settings.app_repo,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
        return CommandResult(result.returncode, result.stdout, result.stderr)

    def _stop_backend(self):
        if self._backend is None:
            return
        self._backend.terminate()
        try:
            self._backend.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self._backend.kill()
            self._backend.wait(timeout=10)
        self._backend = None

    def down(self):
        if not self.settings.orchestrate:
            return
        log.info("stack: tearing down")
        self._stop_backend()
        try:
            self._run(
                self._compose("down", "-v", "--remove-orphans"), self._base_env(), "compose down -v"
            )
        except StackError as exc:  # teardown must not mask test results
            log.warning("stack: teardown issue (ignored): %s", exc)


def _resolved(args: list[str]) -> list[str]:
    """Resolve the executable via PATH/PATHEXT so Windows shims (``npm.cmd``) launch."""
    return [shutil.which(args[0]) or args[0], *args[1:]]


def _repo_reports_dir() -> Path:
    from alma_spei_tests.config import REPO_ROOT

    return REPO_ROOT / "reports"
