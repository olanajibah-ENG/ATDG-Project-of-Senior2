from django.test import SimpleTestCase, override_settings
from unittest.mock import patch
from django.conf import settings
from django.core.checks.templates import check_setting_app_dirs_loaders, E001
from django.core.checks.templates import check_for_template_tags_with_the_same_name
from collections import defaultdict

def _make_templates_cfg(libraries=None):
    """Return a single-template dict suitable for insertion into TEMPLATES."""
    if libraries is None:
        libraries = {}
    return {'BACKEND': 'django.template.backends.django.DjangoTemplates', 'OPTIONS': {'libraries': libraries}}


class HeldoutTests(SimpleTestCase):
    def test_check_setting_app_dirs_loaders__unit_1(self):
        with override_settings(TEMPLATES=[{'APP_DIRS': True, 'OPTIONS': {'loaders': ['django.template.loaders.filesystem.Loader']}}]):
            result = check_setting_app_dirs_loaders(app_configs=None)
            assert result == [E001]

    def test_check_setting_app_dirs_loaders__unit_2(self):
        with override_settings(TEMPLATES=[]):
            result = check_setting_app_dirs_loaders(app_configs=None)
            assert result == []

    def test_check_setting_app_dirs_loaders__unit_3(self):
        with override_settings(TEMPLATES=[{'APP_DIRS': False, 'OPTIONS': {'loaders': ['django.template.loaders.filesystem.Loader']}}]):
            result = check_setting_app_dirs_loaders(app_configs=None)
            assert result == []

    def test_check_for_template_tags_with_the_same_name__unit_1(self):
        with override_settings(TEMPLATES=[_make_templates_cfg({'foo': 'path.to.foo'})]), patch('django.core.checks.templates.get_template_tag_modules', lambda: [('bar', 'path.to.bar')]):
            errors = check_for_template_tags_with_the_same_name(app_configs=())
            assert errors == []

    def test_check_for_template_tags_with_the_same_name__unit_2(self):
        with override_settings(TEMPLATES=[_make_templates_cfg({'foo': 'path.to.foo.v1'}), _make_templates_cfg({'foo': 'path.to.foo.v2'})]), patch('django.core.checks.templates.get_template_tag_modules', lambda: {'bar': 'path.to.bar'}):
            errors = check_for_template_tags_with_the_same_name(app_configs=())
            assert len(errors) == 1
            err = errors[0]
            assert err.id == 'E003'
            assert 'foo' in err.msg
            assert 'path.to.foo.v1' in err.msg
            assert 'path.to.foo.v2' in err.msg

    def test_check_for_template_tags_with_the_same_name__unit_3(self):
        with override_settings(TEMPLATES=[_make_templates_cfg({'baz': 'path.to.baz'})]), patch('django.core.checks.templates.get_template_tag_modules', lambda: {'baz': 'path.to.baz.v1', 'baz2': 'path.to.baz.v1'}):
            errors = check_for_template_tags_with_the_same_name(app_configs=())
            assert len(errors) == 1
            err = errors[0]
            assert err.id == 'E003'
            assert 'baz' in err.msg
