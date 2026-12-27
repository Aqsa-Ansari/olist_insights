import pandas as pd

from app.grounding import ungrounded_numbers

DF = pd.DataFrame({"state": ["SP", "PR", "MG"], "n": [1849, 349, 244], "rev": [1153528.05, 987765.0, 111798.36]})


def test_state_codes_are_not_read_as_units():
    assert not ungrounded_numbers("SP has 1,849 sellers, PR has 349, MG has 244.", DF)


def test_rounding_units_dates_and_percentages():
    text = "About 1.15 million on 2016-10-16, roughly 988k, and 112 thousand. The change was 26%."
    assert not ungrounded_numbers(text, DF, "growth = -26.0")


def test_invented_numbers_are_reported():
    assert ungrounded_numbers("There were 5,000 sellers and 72% were late.", DF) == ["5,000", "72%"]
