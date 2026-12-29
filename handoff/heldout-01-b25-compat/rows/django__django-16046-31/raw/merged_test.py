from django.test import SimpleTestCase, override_settings
from django.conf import settings
from django.utils.safestring import mark_safe
from django.utils.numberformat import format


class HeldoutTests(SimpleTestCase):
    def test_format__unit_1(self):
        number, decimal_sep, grouping, thousand_sep, force_grouping, use_l10n, expected = (1234, '.', 0, '', False, None, '1234')
        import warnings as _local_warnings
        from django.utils.deprecation import RemovedInDjango50Warning as _local_warning
        with override_settings(), _local_warnings.catch_warnings():
            _local_warnings.filterwarnings('ignore', message=r'^The USE_L10N setting is deprecated\.', category=_local_warning)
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

    def test_format__unit_2(self):
        result = format(1234, '.', grouping=3, thousand_sep=',', force_grouping=True, use_l10n=None)
        assert result == '1,234'

    def test_format__unit_3(self):
        result = format(1234.567, '.', decimal_pos=2, use_l10n=None)
        assert result == '1234.56'

    def test_format__unit_4(self):
        result = format(-1234, '.', use_l10n=None)
        assert result == '-1234'
