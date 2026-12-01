"""SecretMasker: plain replacement, nested values and secrets split across streamed chunks."""

from src.infrastructure.acp.security import REDACTED, SecretMasker

SECRET = "sk-live-12345"


def stream(masker: SecretMasker, chunks: list[str]) -> str:
    mask = masker.stream()
    return "".join(mask.feed(chunk) for chunk in chunks) + mask.flush()


def test_a_known_secret_is_replaced():
    assert SecretMasker([SECRET]).mask("key " + SECRET + " here") == "key " + REDACTED + " here"


def test_values_shorter_than_four_characters_are_ignored():
    assert SecretMasker(["abc", ""]).mask("abc") == "abc"


def test_the_longest_secret_wins_over_its_prefix():
    assert SecretMasker(["secret", "secret-long"]).mask("secret-long") == REDACTED


def test_nested_values_are_masked_and_other_types_pass_through():
    masked = SecretMasker([SECRET]).mask_value({"a": [SECRET, 1, ("x " + SECRET,)], "b": None, "c": True})

    assert masked == {"a": [REDACTED, 1, ("x " + REDACTED,)], "b": None, "c": True}


def test_a_secret_split_at_any_point_across_two_chunks_is_masked():
    masker = SecretMasker([SECRET])
    text = "token: " + SECRET
    for cut in range(8, len(text)):
        assert stream(masker, [text[:cut], text[cut:]]) == "token: " + REDACTED


def test_a_secret_split_across_many_chunks_is_masked():
    assert stream(SecretMasker([SECRET]), list("use " + SECRET + " now")) == "use " + REDACTED + " now"


def test_text_without_a_secret_comes_out_unchanged():
    assert stream(SecretMasker([SECRET]), ["Hello ", "wor", "ld"]) == "Hello world"


def test_a_possible_secret_start_is_held_until_the_stream_ends():
    mask = SecretMasker([SECRET]).stream()

    assert mask.feed("abc sk-li") == "abc "
    assert mask.flush() == "sk-li"


def test_a_held_start_that_turns_out_to_be_ordinary_text_is_released():
    mask = SecretMasker([SECRET]).stream()

    assert mask.feed("see sk-") == "see "
    assert mask.feed("ready") == "sk-ready"
