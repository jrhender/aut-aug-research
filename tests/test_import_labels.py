"""The importer, and the pre-registration of the revealed run.

Each of classifier spec section 8's five rules is a way for the reveal phase to
be quietly wrong, so each gets a test that the importer refuses the bad file
rather than one that it accepts the good one.
"""

import json

import pytest

from h1.db import connect, load_sample, reveal_run_id, set_reveal_run
from h1.import_labels import import_labels, read_label_file

DRAW_SHA = "bcf3e812d96cb2357b66d14b0498d4c2722870f07631543185ac6c5885823bc9"


def _sample_file(tmp_path, n=5):
    path = tmp_path / "sample.jsonl"
    lines = [json.dumps({"record_type": "header", "seed": 20260805})]
    for i in range(n):
        lines.append(
            json.dumps(
                {
                    "record_type": "sample",
                    "sample_id": f"s{i}",
                    "conversation_hash": f"h{i}",
                    "conversation": [{"role": "user", "content": f"msg {i}"}],
                    "n_turns": 1,
                    "primary_task_id": "101",
                    "primary_task_statement": "Debug software.",
                    "gwa_id": "4.A.3.b.1",
                    "gwa_name": "Interacting With Computers",
                    "n_matched_tasks": 1,
                    "draw_order": i,
                    "model": "m",
                    "timestamp": "2024-01-01",
                    "toxic": False,
                    "redacted": False,
                }
            )
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _store(tmp_path, n=5, judged=True):
    """A store with the draw loaded and, by default, a complete blind phase."""
    conn = connect(tmp_path / "r.sqlite")
    load_sample(conn, _sample_file(tmp_path, n), batch_size=n)
    for i in range(n):
        conn.execute(
            "INSERT INTO assignments (rater_id, sample_id, phase, display_order)"
            " VALUES ('alice', ?, 'blind', ?)",
            (f"s{i}", i),
        )
        if judged:
            conn.execute(
                "INSERT INTO judgments (rater_id, sample_id, phase, label,"
                " confidence, note, started_at, submitted_at, harness_version)"
                " VALUES ('alice', ?, 'blind', 'Directive', 'high', '', 't', 't', '0.1.0')",
                (f"s{i}",),
            )
    conn.commit()
    return conn


def _label_file(tmp_path, *, name="labels.jsonl", labels=None, run_id="run1",
                model_id="openrouter/openai/gpt-5.6-luna-pro",
                prompt_version="ee587f1ca019", draw_sha256=None, records=None):
    """A well-formed label file, unless a caller deliberately breaks one."""
    header = {
        "record_type": "header",
        "model_id": model_id,
        "model_params": {"temperature": 0.0},
        "prompt_version": prompt_version,
        "renderer_version": "1.0.0",
        "run_id": run_id,
        "draw_sha256": draw_sha256 or DRAW_SHA,
        "inspect_version": "0.3.252",
        "h1_version": "0.1.0",
        "written_at": "2026-08-10T16:48:11+00:00",
    }
    if records is None:
        labels = labels or {"s0": "Directive", "s1": "Learning"}
        records = [
            {
                "record_type": "label",
                "sample_id": sample_id,
                "label": label,
                "model_id": model_id,
                "prompt_version": prompt_version,
                "run_id": run_id,
                "thinking": "because",
                "raw_completion": None,
            }
            for sample_id, label in labels.items()
        ]
    path = tmp_path / name
    path.write_text(
        "\n".join(json.dumps(r) for r in [header, *records]) + "\n", encoding="utf-8"
    )
    return path


def _sha_of(conn):
    return conn.execute(
        "SELECT value FROM run_config WHERE key = 'sample_sha256'"
    ).fetchone()[0]


def _matching(tmp_path, conn, **kwargs):
    """A label file whose draw hash matches the store's loaded draw."""
    return _label_file(tmp_path, draw_sha256=_sha_of(conn), **kwargs)


# --- the happy path ---------------------------------------------------------


def test_imports_labels_and_the_run_provenance(tmp_path):
    conn = _store(tmp_path)
    result = import_labels(conn, _matching(tmp_path, conn))

    assert result["imported"] == 2
    assert dict(
        conn.execute("SELECT sample_id, label FROM classifier_labels")
    ) == {"s0": "Directive", "s1": "Learning"}

    run = conn.execute("SELECT * FROM classifier_runs").fetchone()
    assert run["run_id"] == "run1"
    assert run["model_id"] == "openrouter/openai/gpt-5.6-luna-pro"
    assert run["renderer_version"] == "1.0.0"
    assert json.loads(run["model_params"]) == {"temperature": 0.0}
    assert run["imported_at"]


def test_several_judges_coexist(tmp_path):
    """The point of the run dimension: two labels for one conversation."""
    conn = _store(tmp_path)
    import_labels(conn, _matching(tmp_path, conn))
    import_labels(
        conn,
        _matching(
            tmp_path,
            conn,
            name="labels2.jsonl",
            run_id="run2",
            model_id="openrouter/openai/gpt-5.6-terra",
            labels={"s0": "Learning", "s1": "Learning"},
        ),
    )
    assert dict(
        conn.execute(
            "SELECT run_id, label FROM classifier_labels WHERE sample_id = 's0'"
        )
    ) == {"run1": "Directive", "run2": "Learning"}


# --- rule 1: parse_error is skipped, not imported ---------------------------


def test_parse_error_rows_are_skipped_and_reported(tmp_path):
    conn = _store(tmp_path)
    result = import_labels(
        conn,
        _matching(
            tmp_path,
            conn,
            labels={"s0": "Directive", "s1": "parse_error", "s2": "Learning"},
        ),
    )

    assert result["skipped_parse_error"] == 1
    assert result["skipped_sample_ids"] == ["s1"]
    # They leave the denominator: 3 records, 2 usable labels.
    assert result["imported"] == 2 and result["phase2_denominator"] == 2
    assert "parse_error" not in {
        row[0] for row in conn.execute("SELECT label FROM classifier_labels")
    }
    # No row at all, so the phase-2 gate refuses the sample with no special case.
    assert not conn.execute(
        "SELECT 1 FROM classifier_labels WHERE sample_id = 's1'"
    ).fetchall()


# --- rule 2: import after the blind phase -----------------------------------


def test_refuses_while_the_blind_phase_is_unfinished(tmp_path):
    conn = _store(tmp_path, judged=False)
    with pytest.raises(ValueError, match="blind phase is not complete"):
        import_labels(conn, _matching(tmp_path, conn))
    assert conn.execute("SELECT count(*) FROM classifier_runs").fetchone()[0] == 0


def test_the_blind_phase_check_can_be_overridden(tmp_path):
    conn = _store(tmp_path, judged=False)
    import_labels(conn, _matching(tmp_path, conn), allow_incomplete_blind=True)
    assert conn.execute("SELECT count(*) FROM classifier_labels").fetchone()[0] == 2


# --- rule 3: one run imported once ------------------------------------------


def test_refuses_to_import_the_same_run_twice(tmp_path):
    conn = _store(tmp_path)
    path = _matching(tmp_path, conn)
    import_labels(conn, path)
    with pytest.raises(ValueError, match="already imported"):
        import_labels(conn, path)
    assert conn.execute("SELECT count(*) FROM classifier_labels").fetchone()[0] == 2


# --- rule 4: None survives --------------------------------------------------


def test_none_labels_are_imported_like_any_other(tmp_path):
    conn = _store(tmp_path)
    result = import_labels(
        conn, _matching(tmp_path, conn, labels={"s0": "None", "s1": "Directive"})
    )
    assert result["imported"] == 2
    assert conn.execute(
        "SELECT label FROM classifier_labels WHERE sample_id = 's0'"
    ).fetchone()[0] == "None"


# --- rule 5: the file against itself and the store --------------------------


def test_refuses_a_run_against_a_different_draw(tmp_path):
    conn = _store(tmp_path)
    with pytest.raises(ValueError, match="unjoinable"):
        import_labels(conn, _label_file(tmp_path, draw_sha256="f" * 64))
    assert conn.execute("SELECT count(*) FROM classifier_runs").fetchone()[0] == 0


@pytest.mark.parametrize("field", ["model_id", "prompt_version", "run_id"])
def test_refuses_a_record_disagreeing_with_the_header(tmp_path, field):
    conn = _store(tmp_path)
    records = [
        {
            "record_type": "label",
            "sample_id": "s0",
            "label": "Directive",
            "model_id": "m",
            "prompt_version": "p",
            "run_id": "run1",
        },
        {
            "record_type": "label",
            "sample_id": "s1",
            "label": "Learning",
            "model_id": "m",
            "prompt_version": "p",
            "run_id": "run1",
            field: "something-else",
        },
    ]
    path = _label_file(
        tmp_path,
        draw_sha256=_sha_of(conn),
        model_id="m",
        prompt_version="p",
        records=records,
    )
    with pytest.raises(ValueError, match="disagrees with the header"):
        import_labels(conn, path)
    assert conn.execute("SELECT count(*) FROM classifier_labels").fetchone()[0] == 0


def test_refuses_a_sample_id_not_in_the_draw(tmp_path):
    conn = _store(tmp_path)
    with pytest.raises(ValueError, match="not in this store's draw"):
        import_labels(
            conn, _matching(tmp_path, conn, labels={"s0": "Directive", "nope": "Learning"})
        )
    assert conn.execute("SELECT count(*) FROM classifier_labels").fetchone()[0] == 0


def test_refuses_a_repeated_sample_id(tmp_path):
    conn = _store(tmp_path)
    records = [
        {
            "record_type": "label",
            "sample_id": "s0",
            "label": label,
            "model_id": "openrouter/openai/gpt-5.6-luna-pro",
            "prompt_version": "ee587f1ca019",
            "run_id": "run1",
        }
        for label in ("Directive", "Learning")
    ]
    path = _label_file(tmp_path, draw_sha256=_sha_of(conn), records=records)
    with pytest.raises(ValueError, match="more than once"):
        import_labels(conn, path)


def test_refuses_a_label_outside_the_vocabulary(tmp_path):
    conn = _store(tmp_path)
    with pytest.raises(ValueError, match="not a permitted label"):
        import_labels(conn, _matching(tmp_path, conn, labels={"s0": "unclear"}))


def test_refuses_a_store_with_no_draw(tmp_path):
    conn = connect(tmp_path / "empty.sqlite")
    with pytest.raises(ValueError, match="no sample loaded"):
        import_labels(conn, _label_file(tmp_path))


# --- file structure ---------------------------------------------------------


def test_reports_a_file_that_does_not_cover_the_draw(tmp_path):
    """A short label file is otherwise indistinguishable from a complete one."""
    conn = _store(tmp_path, n=5)
    result = import_labels(conn, _matching(tmp_path, conn, labels={"s0": "Directive"}))
    assert result["draw_size"] == 5 and result["uncovered"] == 4


def test_read_label_file_rejects_a_missing_header(tmp_path):
    path = tmp_path / "bad.jsonl"
    path.write_text(json.dumps({"record_type": "label", "sample_id": "s0"}) + "\n")
    with pytest.raises(ValueError, match="not a header"):
        read_label_file(path)


def test_read_label_file_rejects_a_header_with_no_labels(tmp_path):
    conn = _store(tmp_path)
    path = _label_file(tmp_path, draw_sha256=_sha_of(conn), records=[])
    with pytest.raises(ValueError, match="no labels"):
        read_label_file(path)


def test_read_label_file_rejects_a_record_missing_columns(tmp_path):
    records = [{"record_type": "label", "sample_id": "s0", "label": "Directive"}]
    path = _label_file(tmp_path, records=records)
    with pytest.raises(ValueError, match="missing"):
        read_label_file(path)


def test_dry_run_validates_and_writes_nothing(tmp_path):
    conn = _store(tmp_path)
    result = import_labels(conn, _matching(tmp_path, conn), dry_run=True)
    assert result["imported"] == 2
    assert conn.execute("SELECT count(*) FROM classifier_labels").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM classifier_runs").fetchone()[0] == 0


# --- the revealed run is pre-registered -------------------------------------


def test_set_reveal_run_records_the_choice(tmp_path):
    conn = _store(tmp_path)
    import_labels(conn, _matching(tmp_path, conn))
    set_reveal_run(conn, "run1")
    assert reveal_run_id(conn) == "run1"


def test_reveal_run_is_immutable(tmp_path):
    conn = _store(tmp_path)
    import_labels(conn, _matching(tmp_path, conn))
    import_labels(
        conn,
        _matching(tmp_path, conn, name="l2.jsonl", run_id="run2", labels={"s0": "None"}),
    )
    set_reveal_run(conn, "run1")
    with pytest.raises(ValueError, match="immutable"):
        set_reveal_run(conn, "run2")
    assert reveal_run_id(conn) == "run1"


def test_re_registering_the_same_run_is_a_no_op(tmp_path):
    conn = _store(tmp_path)
    import_labels(conn, _matching(tmp_path, conn))
    set_reveal_run(conn, "run1")
    set_reveal_run(conn, "run1")
    assert conn.execute(
        "SELECT count(*) FROM run_config WHERE key = 'reveal_run_id'"
    ).fetchone()[0] == 1


def test_refuses_to_reveal_a_run_with_no_labels(tmp_path):
    conn = _store(tmp_path)
    with pytest.raises(ValueError, match="no classifier run"):
        set_reveal_run(conn, "run-that-was-never-imported")
    assert reveal_run_id(conn) is None
