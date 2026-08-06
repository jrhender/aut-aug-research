from pathlib import Path

import pytest

from h1.onet import gwa_id_from_dwa, load_crosswalk


def test_gwa_is_the_five_component_prefix():
    assert gwa_id_from_dwa("4.A.2.a.1.I01.D01") == "4.A.2.a.1"
    assert gwa_id_from_dwa("4.A.1.a.1.I03.D12") == "4.A.1.a.1"


@pytest.mark.parametrize(
    "bad",
    [
        "4.A.2.a.1",          # a GWA, not a DWA
        "4.A.2.a.1.I01",      # an IWA, not a DWA
        "4.A.2.a.1.I01.D01.X",  # too many components
        "4.A.2.a.1.X01.D01",  # sixth component is not an IWA
        "4.A.2.a.1.I01.X01",  # seventh component is not a DWA
        "",
    ],
)
def test_malformed_ids_raise(bad):
    with pytest.raises(ValueError):
        gwa_id_from_dwa(bad)


def _write_onet_fixture(root: Path) -> Path:
    d = root / "onet"
    d.mkdir()
    (d / "Task Statements.txt").write_text(
        "O*NET-SOC Code\tTask ID\tTask\n"
        "15-1252.00\t101\tDebug and fix software errors.\n"
        "15-1252.00\t102\tWrite marketing copy.\n"
        "29-1141.00\t103\tAdminister patient care.\n",
        encoding="utf-8",
    )
    (d / "Tasks to DWAs.txt").write_text(
        "O*NET-SOC Code\tTask ID\tDWA ID\n"
        # task 101: two DWAs under 4.A.3.b.1, one under 4.A.2.b.2 -> majority wins
        "15-1252.00\t101\t4.A.3.b.1.I05.D01\n"
        "15-1252.00\t101\t4.A.3.b.1.I05.D02\n"
        "15-1252.00\t101\t4.A.2.b.2.I01.D01\n"
        # task 102: one DWA under each -> tie, lowest GWA ID wins
        "15-1252.00\t102\t4.A.3.b.1.I05.D01\n"
        "15-1252.00\t102\t4.A.2.b.2.I01.D01\n"
        # task 103 has no DWA rows at all
        ,
        encoding="utf-8",
    )
    (d / "Content Model Reference.txt").write_text(
        "Element ID\tElement Name\tDescription\n"
        "4.A.3.b.1\tInteracting With Computers\tx\n"
        "4.A.2.b.2\tThinking Creatively\ty\n",
        encoding="utf-8",
    )
    return d


def test_crosswalk_assigns_task_to_majority_gwa(tmp_path):
    cw = load_crosswalk(_write_onet_fixture(tmp_path))
    assert cw.task_to_gwa["101"] == "4.A.3.b.1"


def test_crosswalk_breaks_ties_by_lowest_gwa_id(tmp_path):
    cw = load_crosswalk(_write_onet_fixture(tmp_path))
    assert cw.task_to_gwa["102"] == "4.A.2.b.2"


def test_tasks_without_dwas_are_absent_not_guessed(tmp_path):
    cw = load_crosswalk(_write_onet_fixture(tmp_path))
    assert "103" not in cw.task_to_gwa


def test_crosswalk_exposes_names_and_statements(tmp_path):
    cw = load_crosswalk(_write_onet_fixture(tmp_path))
    assert cw.gwa_names["4.A.3.b.1"] == "Interacting With Computers"
    assert cw.task_statements["101"] == "Debug and fix software errors."
