import pytest
from pipeline.lumi_pipeline import is_confirmation_affirmative


@pytest.mark.parametrize(
    "reply",
    [
        "yes",
        "Yes.",
        "yeah",
        "yes do it",
        "confirm",
        "haan",
        "han",
        "haan karo",
        "okay",
        "okay do it",
    ],
)
def test_confirmation_accepts_clear_affirmatives(reply):
    assert is_confirmation_affirmative(reply) is True


@pytest.mark.parametrize(
    "reply",
    [
        "no",
        "don't do it",
        "do not",
        "no, don't do it",
        "I'm not sure",
        "not sure",
        "no thanks",
        "nahi",
        "nahin",
        "mat karo",
        "cancel",
        "stop",
        "yes, but don't proceed",
        "haan, ruk jao",
        "",
        "   ",
        "maybe",
        "I think so",
    ],
)
def test_confirmation_rejects_negatives_contradictions_and_ambiguous(reply):
    assert is_confirmation_affirmative(reply) is False
