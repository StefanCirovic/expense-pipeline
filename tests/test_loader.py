from decimal import Decimal

import pytest

from pipeline.loader import save_results
from pipeline.models import Decision, Result

RESULT = Result("1", "meal", Decimal("22"), Decision.APPROVED, "Lunch, within policy.")


def test_results_are_saved_without_leftovers(tmp_path):
    path = tmp_path / "results.csv"
    save_results(path, [RESULT])
    assert path.read_text(encoding="utf-8") == (
        'id,category,amount_eur,decision,reasoning\n1,meal,22.00,APPROVED,"Lunch, within policy."\n'
    )
    assert list(tmp_path.iterdir()) == [path]


def test_an_interrupted_save_keeps_the_previous_results(tmp_path):
    path = tmp_path / "results.csv"
    save_results(path, [RESULT])
    before = path.read_bytes()
    with pytest.raises(AttributeError):
        save_results(path, [RESULT, None])
    assert path.read_bytes() == before
