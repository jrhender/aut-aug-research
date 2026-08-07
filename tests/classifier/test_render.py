import pytest

from h1.classifier.render import RENDERER_VERSION, render_conversation


def test_renders_alternating_turns_in_the_prompts_own_convention():
    turns = [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "hi"},
    ]
    assert render_conversation(turns) == "Human: hello\n\nAssistant: hi"


def test_renders_a_single_turn():
    assert render_conversation([{"role": "user", "content": "hello"}]) == "Human: hello"


def test_consecutive_same_role_turns_are_kept_in_sequence():
    turns = [
        {"role": "user", "content": "one"},
        {"role": "user", "content": "two"},
    ]
    assert render_conversation(turns) == "Human: one\n\nHuman: two"


def test_newlines_inside_content_survive_exactly():
    """The rater sees these breaks rendered; the classifier must see them too.

    Collapsing single newlines turned 36% of the frozen draw into run-ons on
    the rating screen, worst case 405 lines of source as one paragraph. That
    was fixed on the rater side with breaks=True. The classifier side must not
    acquire the mirror-image defect.
    """
    content = "line one\nline two\n\n\tindented\n"
    rendered = render_conversation([{"role": "user", "content": content}])
    assert rendered == f"Human: {content}"
    assert "line one\nline two" in rendered


def test_unicode_and_markup_pass_through_untouched():
    content = "<script>ok</script> — naïve 日本語 \\n literal"
    assert render_conversation([{"role": "user", "content": content}]) == f"Human: {content}"


def test_empty_content_is_allowed():
    turns = [{"role": "user", "content": ""}, {"role": "assistant", "content": "hi"}]
    assert render_conversation(turns) == "Human: \n\nAssistant: hi"


def test_unsupported_role_fails_loudly():
    with pytest.raises(ValueError, match="system"):
        render_conversation([{"role": "system", "content": "x"}])


def test_empty_conversation_fails_loudly():
    with pytest.raises(ValueError, match="empty"):
        render_conversation([])


def test_missing_role_fails_loudly():
    with pytest.raises(ValueError):
        render_conversation([{"content": "x"}])


def test_rendering_is_stable_across_calls():
    turns = [{"role": "user", "content": "a\nb"}]
    assert render_conversation(turns) == render_conversation(turns)


def test_renderer_version_is_recorded():
    assert isinstance(RENDERER_VERSION, str)
    assert RENDERER_VERSION
