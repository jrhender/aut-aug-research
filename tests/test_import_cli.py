"""The importer's command line: exit codes, and what a dry run promises."""

import json

import pytest

from h1.db import connect, reveal_run_id
from h1.import_cli import main
from tests.test_import_labels import _label_file, _sha_of, _store


@pytest.fixture
def store(tmp_path):
    conn = _store(tmp_path)
    conn.close()
    return tmp_path / "r.sqlite"


def _labels(tmp_path, db, **kwargs):
    conn = connect(db)
    path = _label_file(tmp_path, draw_sha256=_sha_of(conn), **kwargs)
    conn.close()
    return path


def test_imports_and_reports(tmp_path, store, capsys):
    assert main([str(_labels(tmp_path, store)), "--db", str(store)]) == 0
    out = capsys.readouterr().out
    assert "run1" in out and "imported 2 labels" in out

    conn = connect(store)
    assert conn.execute("SELECT count(*) FROM classifier_labels").fetchone()[0] == 2


def test_a_refused_file_exits_non_zero_and_writes_nothing(tmp_path, store, capsys):
    bad = _label_file(tmp_path, draw_sha256="f" * 64)
    assert main([str(bad), "--db", str(store)]) == 1
    assert "unjoinable" in capsys.readouterr().err

    conn = connect(store)
    assert conn.execute("SELECT count(*) FROM classifier_runs").fetchone()[0] == 0


def test_dry_run_writes_nothing(tmp_path, store, capsys):
    assert main([str(_labels(tmp_path, store)), "--db", str(store), "--dry-run"]) == 0
    assert "dry run: nothing written" in capsys.readouterr().out

    conn = connect(store)
    assert conn.execute("SELECT count(*) FROM classifier_labels").fetchone()[0] == 0


def test_dry_run_catches_two_files_claiming_one_run_id(tmp_path, store, capsys):
    """The store cannot catch this during a dry run, so the CLI must."""
    first = _labels(tmp_path, store)
    second = _labels(tmp_path, store, name="second.jsonl", labels={"s2": "Learning"})
    code = main([str(first), str(second), "--db", str(store), "--dry-run"])
    assert code == 1
    assert "also claimed by" in capsys.readouterr().err


def test_set_reveal_run_after_importing(tmp_path, store, capsys):
    assert main([str(_labels(tmp_path, store)), "--db", str(store)]) == 0
    assert main(["--db", str(store), "--set-reveal-run", "run1"]) == 0
    assert "immutable" in capsys.readouterr().out
    assert reveal_run_id(connect(store)) == "run1"


def test_set_reveal_run_refuses_an_unimported_run(tmp_path, store, capsys):
    assert main(["--db", str(store), "--set-reveal-run", "nope"]) == 1
    assert "no classifier run" in capsys.readouterr().err


def test_dry_run_does_not_register_the_revealed_run(tmp_path, store, capsys):
    main([str(_labels(tmp_path, store)), "--db", str(store)])
    assert main(["--db", str(store), "--set-reveal-run", "run1", "--dry-run"]) == 0
    assert "would register" in capsys.readouterr().out
    assert reveal_run_id(connect(store)) is None


def test_a_missing_database_is_an_error_not_a_new_store(tmp_path, capsys):
    """`connect` creates what it opens, so a typo'd path would otherwise
    produce an empty store and a confusing 'no sample loaded'."""
    missing = tmp_path / "nope.sqlite"
    assert main([str(_label_file(tmp_path)), "--db", str(missing)]) == 1
    assert "no such database" in capsys.readouterr().err
    assert not missing.exists()


def test_nothing_to_do_is_a_usage_error(tmp_path, store):
    with pytest.raises(SystemExit) as exit_info:
        main(["--db", str(store)])
    assert exit_info.value.code == 2


def test_report_names_skipped_parse_errors(tmp_path, store, capsys):
    path = _labels(
        tmp_path, store, labels={"s0": "Directive", "s1": "parse_error"}
    )
    assert main([str(path), "--db", str(store)]) == 0
    out = capsys.readouterr().out
    assert "skipped 1 parse_error" in out
    assert "['s1']" in out
    assert json.dumps({"Directive": 1}) in out
