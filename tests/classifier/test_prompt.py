import pytest

from h1.app import NONE_GUIDANCE, PATTERN_DEFINITIONS, RATING_INSTRUCTIONS
from h1.classifier.prompt import PROMPT_PATH, load_prompt, prompt_version, user_message


def test_asset_carries_the_rater_facing_text_verbatim():
    """The rating screen and the classifier must read the same words.

    app.py holds its own copies of these sentences. Two independently
    maintained copies of the instrument drift silently, and the resulting
    rater/classifier disagreement is an artifact rather than a finding.
    """
    text = load_prompt()
    assert NONE_GUIDANCE in text
    for sentence in RATING_INSTRUCTIONS:
        assert sentence in text
    for name, definition in PATTERN_DEFINITIONS.items():
        assert f"- {name} - {definition}" in text


def test_asset_preserves_the_published_oddities():
    text = load_prompt()
    assert "most appears most frequently" in text
    assert "most representative of the user's response" in text


def test_asset_drops_the_page_number_artifact():
    assert "\n25\n" not in load_prompt()


def test_prompt_version_is_twelve_hex_characters():
    version = prompt_version()
    assert len(version) == 12
    assert all(c in "0123456789abcdef" for c in version)


def test_prompt_version_tracks_content(tmp_path):
    a = tmp_path / "a.txt"
    b = tmp_path / "b.txt"
    a.write_text("Human: {conversation}\n\nAssistant:", encoding="utf-8")
    b.write_text("Human: {conversation} \n\nAssistant:", encoding="utf-8")
    assert prompt_version(a) == prompt_version(a)
    assert prompt_version(a) != prompt_version(b)


def test_user_message_strips_the_completion_markers():
    message = user_message("Human: hi\n\nAssistant: hello")
    assert not message.startswith("Human: Consider")
    assert message.startswith("Consider the following conversation:")
    assert not message.rstrip().endswith("Assistant:")


def test_user_message_substitutes_the_conversation():
    message = user_message("Human: hi\n\nAssistant: hello")
    assert "<conversation>\nHuman: hi\n\nAssistant: hello\n</conversation>" in message
    assert "{conversation}" not in message


def test_user_message_leaves_braces_in_the_transcript_alone():
    """Transcripts contain code. str.format would explode on a bare brace."""
    message = user_message("Human: {'a': 1}\n\nAssistant: ok")
    assert "{'a': 1}" in message


def test_user_message_rejects_an_asset_without_the_placeholder(tmp_path):
    broken = tmp_path / "broken.txt"
    broken.write_text("Human: nothing here\n\nAssistant:", encoding="utf-8")
    with pytest.raises(ValueError, match="conversation"):
        user_message("x", broken)


def test_prompt_path_points_at_the_asset():
    assert PROMPT_PATH.name == "aei_collaboration_pattern.txt"
    assert PROMPT_PATH.is_file()
