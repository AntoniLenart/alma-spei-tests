"""API tests for the synthetic master and tax sample files of ``bb source-fixtures`` (task 63).

The dev generator writes four fictional files - the master database and the
1.5% tax list, each as CSV and XLSX - for testing the parsers without any real
data. The module runs it twice into temporary folders (the generator needs no
database) and checks that the files are identical, marked as synthetic, cover
the edge cases of the card and stage as their own source with only valid rows.
"""

from pathlib import Path
from typing import Any

import allure
import pytest
from assertpy import assert_that, soft_assertions

from alma_spei_tests.clients import AlmaSpeiApi
from alma_spei_tests.config import Settings
from alma_spei_tests.constants import CsvSeparator, ImportSource, RowState
from alma_spei_tests.data.sources import MASTER_YEARS, TAX_FIRST_DATA_ROW
from alma_spei_tests.orchestration import Stack
from alma_spei_tests.steps import demo_steps, imports_steps
from alma_spei_tests.testbase import BaseApiTest

#: The generated files, by name, with their source.
FIXTURES: dict[str, str] = {
    "synthetic-master.csv": ImportSource.MASTER,
    "synthetic-master.xlsx": ImportSource.MASTER,
    "synthetic-tax.csv": ImportSource.TAX,
    "synthetic-tax.xlsx": ImportSource.TAX,
}
#: How each file says it is synthetic.
SYNTHETIC_MARKERS: dict[str, str] = {
    ImportSource.MASTER: "SYNTETYCZNE",
    ImportSource.TAX: "DANE SYNTETYCZNE",
}
#: Staged rows per source: one master profile; a couple and an anonymous tax entry.
ROWS_PER_SOURCE: dict[str, int] = {ImportSource.MASTER: 1, ImportSource.TAX: 2}
#: The master sample leaves 2023 empty on purpose; the other years are observed.
EMPTY_YEAR = 2023
OBSERVED_YEARS = sorted(set(MASTER_YEARS) - {EMPTY_YEAR})
#: The CSV files are UTF-8 with ';' between columns.
ENCODING = "utf-8"
#: File suffixes of the two formats.
CSV_SUFFIX = ".csv"
XLSX_SUFFIX = ".xlsx"
#: How many generator runs the module makes, to compare their bytes.
RUNS = 2


@pytest.fixture(scope="module")
def generated(stack: Stack, settings: Settings, tmp_path_factory: Any) -> list[Path]:
    """Two runs of the generator into fresh folders, on the orchestrated app checkout."""
    if not settings.orchestrate:
        pytest.skip("the generator runs in the app checkout of the orchestrated stack")
    folders = []
    for run in range(RUNS):
        folder = tmp_path_factory.mktemp(f"source-fixtures-{run}")
        result = demo_steps.generate_source_fixtures(stack, folder)
        assert_that(result.returncode).described_as(
            f"bb source-fixtures should succeed (stderr: {result.stderr[-300:]})"
        ).is_zero()
        folders.append(folder)
    return folders


@allure.feature("Synthetic source files")
class TestGeneratedFiles(BaseApiTest):
    def test_two_runs_write_the_same_four_files_byte_for_byte(self, generated: list[Path]):
        # 1. Run the generator twice (fixture)
        # 2. Verification: both runs wrote the four files, with identical bytes
        first, second = generated
        with soft_assertions():
            for folder in generated:
                assert_that(sorted(p.name for p in folder.iterdir())).described_as(
                    "every run should write the master and tax files as CSV and XLSX"
                ).is_equal_to(sorted(FIXTURES))
            for name in FIXTURES:
                assert_that((first / name).read_bytes()).described_as(
                    f"{name} should be the same byte for byte on every run"
                ).is_equal_to((second / name).read_bytes())

    @pytest.mark.parametrize("source", [ImportSource.MASTER, ImportSource.TAX])
    def test_the_csv_files_say_they_are_synthetic(self, generated: list[Path], source: str):
        # 1. Read the generated CSV of the master database or the tax list
        # 2. Verification: it labels its data as synthetic
        text = (generated[0] / file_name(source, CSV_SUFFIX)).read_text(ENCODING)
        assert_that(text).described_as(
            "the sample should label its invented data as synthetic"
        ).contains(SYNTHETIC_MARKERS[source])


@pytest.fixture(scope="module")
def staged(api: AlmaSpeiApi, generated: list[Path]) -> dict[str, list[dict[str, Any]]]:
    """Each generated file of the first run uploaded once as its source: its staged rows.

    The generator writes the same bytes on every run, so a file can only be staged once.
    """
    rows = {}
    for name, source in FIXTURES.items():
        separator = CsvSeparator.SEMICOLON if name.endswith(CSV_SUFFIX) else None
        content = (generated[0] / name).read_bytes()
        body = imports_steps.upload_staged(api, name, content, separator=separator, source=source)
        rows[name] = imports_steps.read_rows(api, body["batch"]["id"]).json()["rows"]
    return rows


@allure.feature("Synthetic source files")
class TestGeneratedFilesImport(BaseApiTest):
    @pytest.mark.parametrize("name", list(FIXTURES))
    def test_each_file_stages_as_its_source_with_only_valid_rows(
        self, staged: dict[str, list[dict[str, Any]]], name: str
    ):
        # 1. Upload each generated file as its own source (fixture)
        # 2. Verification: it is staged with the expected number of rows, all valid
        rows = staged[name]
        with soft_assertions():
            assert_that(len(rows)).described_as(f"{name} should stage its sample rows").is_equal_to(
                ROWS_PER_SOURCE[FIXTURES[name]]
            )
            assert_that({row["validation-state"] for row in rows}).described_as(
                f"every row of {name} should be valid"
            ).is_equal_to({RowState.VALID})

    def test_the_master_sample_keeps_the_yearly_observations(
        self, staged: dict[str, list[dict[str, Any]]]
    ):
        # 1. Read the staged rows of the generated master CSV (fixture)
        # 2. Verification: its profile keeps observations of 2021-2025, without the year
        #    left empty on purpose
        (row,) = staged[file_name(ImportSource.MASTER, CSV_SUFFIX)]
        years = sorted({o["year"] for o in row["payload"]["observations"] if "year" in o})
        assert_that(years).described_as(
            "the yearly columns 2021-2025 should stay observations, except the empty one"
        ).is_equal_to(OBSERVED_YEARS)

    def test_the_tax_sample_has_a_couple_and_an_anonymous_entry(
        self, staged: dict[str, list[dict[str, Any]]]
    ):
        # 1. Read the staged rows of the generated tax XLSX (fixture)
        # 2. Verification: the first entry has a taxpayer and a spouse apart; the second has
        #    no personal data but an amount
        couple, anonymous = staged[file_name(ImportSource.TAX, XLSX_SUFFIX)]
        with soft_assertions():
            assert_that(couple["row-number"]).described_as(
                "the data should start right under the header"
            ).is_equal_to(TAX_FIRST_DATA_ROW)
            assert_that(couple["payload"]).described_as(
                "the first entry should keep the taxpayer and the spouse apart"
            ).contains_key("taxpayer", "spouse")
            assert_that(anonymous["payload"]).described_as(
                "the anonymous entry should have no taxpayer or spouse"
            ).does_not_contain_key("taxpayer", "spouse")
            assert_that(anonymous["payload"].get("amount")).described_as(
                "the anonymous entry should still have its amount"
            ).is_not_none()


def file_name(source: str, suffix: str) -> str:
    return next(n for n, s in FIXTURES.items() if s == source and n.endswith(suffix))
