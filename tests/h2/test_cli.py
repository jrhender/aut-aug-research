import json

import pytest

from h1.classifier.dataset import file_sha256
from h2.aei import METRIC, PERIOD
from h2.cli import cli

AEI_HEADER = (
    "date_start,date_end,geo_id,geo_level,category_name,hierarchy_level,"
    "metric_id,value,node_name,node_external_id\n"
)


def _write_draw(tmp_path):
    path = tmp_path / "h2_sample.jsonl"
    lines = [
        {"record_type": "header", "seed": 1},
        {
            "record_type": "sample",
            "sample_id": "s1",
            "primary_task_id": "T",
            "task_rank": 0,
            "n_turns": 2,
        },
    ]
    path.write_text("\n".join(json.dumps(line) for line in lines) + "\n", encoding="utf-8")
    return path


def _write_labels(tmp_path, draw_sha256):
    path = tmp_path / "h2_labels.jsonl"
    lines = [
        {"record_type": "header", "draw_sha256": draw_sha256},
        {"record_type": "label", "sample_id": "s1", "label": "Learning"},
    ]
    path.write_text("\n".join(json.dumps(line) for line in lines) + "\n", encoding="utf-8")
    return path


def _write_aei_csv(tmp_path):
    path = tmp_path / "aei.csv"
    row = (
        f"{PERIOD},2026-06-01,GLOBAL,global,onet,0,{METRIC},80.0,Some task,T\n"
    )
    path.write_text(AEI_HEADER + row, encoding="utf-8")
    return path


def test_h2_analyze_accepts_labels_matching_the_draw_hash(tmp_path, capsys):
    draw_path = _write_draw(tmp_path)
    labels_path = _write_labels(tmp_path, file_sha256(draw_path))
    aei_path = _write_aei_csv(tmp_path)

    rc = cli(
        [
            "--labels",
            str(labels_path),
            "--sample",
            str(draw_path),
            "--aei-csv",
            str(aei_path),
        ]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["comparator"].endswith(f"metric {METRIC}")


def test_h2_analyze_refuses_labels_produced_against_a_different_draw(tmp_path):
    draw_path = _write_draw(tmp_path)
    labels_path = _write_labels(tmp_path, "0" * 64)
    aei_path = _write_aei_csv(tmp_path)

    with pytest.raises(SystemExit) as exit_info:
        cli(
            [
                "--labels",
                str(labels_path),
                "--sample",
                str(draw_path),
                "--aei-csv",
                str(aei_path),
            ]
        )
    message = str(exit_info.value)
    assert "0" * 64 in message
    assert file_sha256(draw_path) in message


def test_h2_analyze_no_verify_hash_skips_the_check(tmp_path):
    draw_path = _write_draw(tmp_path)
    labels_path = _write_labels(tmp_path, "0" * 64)
    aei_path = _write_aei_csv(tmp_path)

    rc = cli(
        [
            "--labels",
            str(labels_path),
            "--sample",
            str(draw_path),
            "--aei-csv",
            str(aei_path),
            "--no-verify-hash",
        ]
    )
    assert rc == 0
