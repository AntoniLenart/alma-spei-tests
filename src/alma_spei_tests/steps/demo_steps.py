"""Reusable steps for the synthetic demo data (``bb seed-demo``, ``bb source-fixtures``)."""

from pathlib import Path

from alma_spei_tests.orchestration import CommandResult, SeedResult, Stack
from alma_spei_tests.steps import step


@step("Run seed-demo with {username} as the audit actor")
def seed_demo(stack: Stack, username: str) -> SeedResult:
    return stack.seed_demo(username)


@step("Generate the synthetic master and tax files into {directory}")
def generate_source_fixtures(stack: Stack, directory: Path) -> CommandResult:
    return stack.source_fixtures(directory)
