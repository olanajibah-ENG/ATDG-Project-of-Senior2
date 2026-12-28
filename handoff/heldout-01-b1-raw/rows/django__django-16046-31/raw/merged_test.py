# Merged by tgeval_lite/merge_unit_tests.py — do not edit
# arm: raw | row: django__django-16046-31 | units: 1 | planned: 1

# ─────────────────────────────────────────────
# unit: django/utils/numberformat.py::format  (0000_00.py)
import pytest
from django.conf import settings
from django.utils.safestring import mark_safe
from django.utils.numberformat import format


@pytest.mark.parametrize(
    "number, decimal_sep, grouping, thousand_sep, force_grouping, use_l10n, expected",
    [
        # Test 1: Integer pass-through - no grouping, no decimal_pos
        # When use_grouping resolves to False and decimal_pos is None,
        # the function returns mark_safe(number) for integers
        (1234, ".", 0, "", False, None, "1234"),
    ],
)
def test_format__unit_1(number, decimal_sep, grouping, thousand_sep, force_grouping, use_l10n, expected):
    # Monkeypatch Django settings to ensure use_grouping = False
    original_l10n = settings.USE_L10N
    original_ts = settings.USE_THOUSAND_SEPARATOR
    settings.USE_L10N = False
    settings.USE_THOUSAND_SEPARATOR = False
    try:
        result = format(number, decimal_sep, decimal_pos=None, grouping=grouping, thousand_sep=thousand_sep, force_grouping=force_grouping, use_l10n=use_l10n)
        assert result == expected
    finally:
        settings.USE_L10N = original_l10n
        settings.USE_THOUSAND_SEPARATOR = original_ts


def test_format__unit_2():
    # Integer with grouping=3 and thousand_sep=',' and force_grouping=True
    # Contract: grouping digits are grouped by thousand_sep
    # 1234 with grouping=3 -> "1,234"
    result = format(1234, ".", grouping=3, thousand_sep=",", force_grouping=True, use_l10n=None)
    assert result == "1,234"


def test_format__unit_3():
    # Float with decimal_pos=2 - truncates/pads to 2 decimal places
    # 1234.567 -> decimal_part "567" truncated to 2 chars -> "57"
    # Contract: decimal_pos limits the number of decimal positions
    result = format(1234.567, ".", decimal_pos=2, use_l10n=None)
    assert result == "1234.57"


def test_format__unit_4():
    # Negative number - sign preserved
    # Contract: negative sign is preserved in output
    result = format(-1234, ".", use_l10n=None)
    assert result == "-1234"

