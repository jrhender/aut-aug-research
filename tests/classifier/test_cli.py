import json

import pytest

from h1.classifier.cli import _parser, expected_sha256, main, parse_model_args
from h1.classifier.dataset import DRAW_SHA256, file_sha256

_RECORD = {
    "record_type": "sample",
    "sample_id": "aaa",
    "conversation_hash": "h1",
    "shard": "s",
    "n_turns": 2,
    "primary_task_id": "3924",
    "primary_task_statement": "Prepare reports",
    "gwa_id": "4.A.1.a.1",
    "gwa_name": "Getting Information",
    "n_matched_tasks": 3,
    "model": "gpt-4o-mini",
    "timestamp": "2024-11-25 06:12:57",
    "toxic": False,
    "redacted": False,
    "draw_order": 0,
    "conversation": [{"role": "user", "content": "why?"}],
}


def _write_draw(tmp_path, n=1):
    path = tmp_path / "sample.jsonl"
    records = [dict(_RECORD, sample_id=f"s{i}", draw_order=i) for i in range(n)]
    header = {"record_type": "header", "seed": 1, "n_selected": n}
    path.write_text(
        "\n".join([json.dumps(header)] + [json.dumps(r) for r in records]) + "\n",
        encoding="utf-8",
    )
    return path


def _always(content: str):
    from inspect_ai.model import ModelOutput

    def respond(*_args, **_kwargs):
        return ModelOutput.from_content(model="mockllm/model", content=content)

    return respond


def _argv(tmp_path, draw, **overrides):
    args = [
        "--sample", str(draw),
        "--out", str(tmp_path / "classifier_labels.jsonl"),
        "--model", "mockllm/model",
        "--log-dir", str(tmp_path / "logs"),
        "--no-verify-hash",
    ]
    for key, value in overrides.items():
        args += [f"--{key.replace('_', '-')}", str(value)]
    return args


def _run(tmp_path, content, **overrides):
    """Drive main() with a stubbed model injected, not a CLI flag."""
    draw = _write_draw(tmp_path)
    return main(
        _argv(tmp_path, draw, **overrides),
        model_args={"custom_outputs": _always(content)},
    )


def test_writes_labels_and_exits_zero(tmp_path):
    assert _run(tmp_path, "<answer>Learning</answer>") == 0
    lines = (tmp_path / "classifier_labels.jsonl").read_text(encoding="utf-8").splitlines()
    header = json.loads(lines[0])
    record = json.loads(lines[1])
    assert header["record_type"] == "header"
    assert header["prompt_version"]
    assert header["renderer_version"]
    assert header["draw_sha256"]
    assert record["label"] == "Learning"
    assert record["sample_id"] == "s0"


def test_exits_non_zero_when_parse_failures_exceed_the_threshold(tmp_path):
    assert _run(tmp_path, "no tags at all") == 1


def _failing(_args, _tools, _choice, _config):
    raise RuntimeError("upstream is down")


def test_a_sample_that_never_scored_is_reported_and_fails_the_run(tmp_path, capsys):
    """An eval failure is not a label, and not something to drop quietly.

    A sample whose generate() dies -- rate limit, transport error, a
    context-window overflow on the long tail -- arrives with no score. Calling
    it `parse_error` would put an instrument failure in the label vocabulary;
    skipping it silently would let a run that lost samples look complete. It is
    named on stderr and the run fails however few there are.
    """
    draw = _write_draw(tmp_path, n=2)
    exit_code = main(
        _argv(tmp_path, draw, threshold=1.0),
        model_args={"custom_outputs": _failing},
    )

    assert exit_code == 1
    stderr = capsys.readouterr().err
    assert "produced no score" in stderr
    assert "not parse_error" in stderr
    # The run is over threshold-free, so the only thing that can fail it is the
    # missing scores -- and no sample may be labelled `parse_error` on the way.
    body = (tmp_path / "classifier_labels.jsonl").read_text(encoding="utf-8")
    assert "parse_error" not in body


def test_a_run_that_did_not_cover_the_whole_draw_is_rejected(
    tmp_path, capsys, monkeypatch
):
    """Spec section 5.1: this component classifies the *full* draw.

    Inspect abandons an eval once enough samples error, so a failed run comes
    back with a log shorter than the draw and *no exception* -- observed for
    real: a 296-sample draw returned a 27-sample log. A short label file would
    quietly become a set of reveal-phase exclusions, the outcome section 5.1
    refuses, so the shortfall fails the run on its own.

    The eval runs for real here; only its log is truncated afterwards, so this
    pins the arithmetic against a genuine Inspect log object rather than a
    hand-built double.
    """
    import h1.classifier.cli as cli_module

    draw = _write_draw(tmp_path, n=3)
    real_eval = cli_module.inspect_ai.eval

    def truncating_eval(*args, **kwargs):
        logs = real_eval(*args, **kwargs)
        logs[0].samples = logs[0].samples[:1]  # 1 of the draw's 3
        return logs

    monkeypatch.setattr(cli_module.inspect_ai, "eval", truncating_eval)
    exit_code = main(
        _argv(tmp_path, draw),
        model_args={"custom_outputs": _always("<answer>Learning</answer>")},
    )

    assert exit_code == 1
    stderr = capsys.readouterr().err
    assert "never reached 2 of the draw's 3 samples" in stderr
    # The one sample that did run is still written -- a short run is rejected,
    # not discarded.
    lines = (tmp_path / "classifier_labels.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2


def test_the_label_file_is_still_written_when_the_run_is_rejected(tmp_path):
    """Exit 1 means 'do not import this', not 'there is nothing to diagnose'."""
    _run(tmp_path, "no tags at all")
    lines = (tmp_path / "classifier_labels.jsonl").read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[1])
    assert record["label"] == "parse_error"
    assert record["raw_completion"] == "no tags at all"


def test_a_high_threshold_tolerates_the_failures(tmp_path):
    assert _run(tmp_path, "no tags at all", threshold=1.0) == 0


def test_model_args_parse_as_json_with_a_string_fallback():
    """The arguments worth passing are structured -- a dict and a list."""
    parsed = parse_model_args(
        [
            'provider={"order":["Anthropic"],"allow_fallbacks":false}',
            'models=["anthropic/claude-sonnet-5"]',
            "some_flag=plain-string",
        ]
    )
    assert parsed["provider"] == {"order": ["Anthropic"], "allow_fallbacks": False}
    assert parsed["models"] == ["anthropic/claude-sonnet-5"]
    assert parsed["some_flag"] == "plain-string"


def test_a_model_arg_without_a_value_is_rejected():
    with pytest.raises(ValueError, match="KEY=VALUE"):
        parse_model_args(["provider"])


def test_model_args_reach_the_header_so_a_pinned_backend_is_provable(tmp_path):
    """Pinning routing you cannot later prove you pinned is not pinning.

    OpenRouter picks an upstream per request, so `model_id` alone does not say
    what served a run. The header has to carry the routing constraint or the
    run is as unattributable as an unpinned one.
    """
    draw = _write_draw(tmp_path)
    main(
        _argv(tmp_path, draw)
        + ["--model-arg", 'provider={"order":["Anthropic"],"allow_fallbacks":false}'],
        model_args={"custom_outputs": _always("<answer>Learning</answer>")},
    )
    header = json.loads(
        (tmp_path / "classifier_labels.jsonl").read_text(encoding="utf-8").splitlines()[0]
    )
    assert header["model_params"]["model_args"]["provider"] == {
        "order": ["Anthropic"],
        "allow_fallbacks": False,
    }


def test_credential_shaped_model_args_are_redacted_from_the_header(tmp_path):
    """The header is a shared provenance artifact; an api_key must not ride in."""
    draw = _write_draw(tmp_path)
    main(
        _argv(tmp_path, draw) + ["--model-arg", "api_key=sk-not-a-real-secret"],
        model_args={"custom_outputs": _always("<answer>Learning</answer>")},
    )
    body = (tmp_path / "classifier_labels.jsonl").read_text(encoding="utf-8")
    header = json.loads(body.splitlines()[0])
    assert header["model_params"]["model_args"]["api_key"] == "<redacted>"
    assert "sk-not-a-real-secret" not in body


def test_refuses_to_overwrite(tmp_path):
    _run(tmp_path, "<answer>Learning</answer>")
    with pytest.raises(FileExistsError):
        _run(tmp_path, "<answer>Learning</answer>")


def test_expect_sha256_accepts_a_matching_draw(tmp_path):
    draw = tmp_path / "draw.jsonl"
    draw.write_text('{"record_type": "header"}\n', encoding="utf-8")
    digest = file_sha256(draw)
    args = _parser().parse_args(
        ["--sample", str(draw), "--out", "x.jsonl", "--model", "mockllm/model",
         "--expect-sha256", digest]
    )
    assert expected_sha256(args) == digest


def test_expect_sha256_overrides_the_h1_default(tmp_path):
    args = _parser().parse_args(
        ["--sample", "d.jsonl", "--out", "x.jsonl", "--model", "mockllm/model",
         "--expect-sha256", "abc123"]
    )
    assert expected_sha256(args) == "abc123"


def test_no_verify_hash_wins_over_expect_sha256():
    args = _parser().parse_args(
        ["--sample", "d.jsonl", "--out", "x.jsonl", "--model", "mockllm/model",
         "--expect-sha256", "abc123", "--no-verify-hash"]
    )
    assert expected_sha256(args) is None


def test_default_is_still_the_h1_draw():
    args = _parser().parse_args(
        ["--sample", "d.jsonl", "--out", "x.jsonl", "--model", "mockllm/model"]
    )
    assert expected_sha256(args) == DRAW_SHA256
