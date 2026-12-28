# Merged by tgeval_lite/merge_unit_tests.py — do not edit
# arm: raw | row: django__django-15790-213 | units: 2 | planned: 3

# ─────────────────────────────────────────────
# unit: django/core/checks/templates.py::check_setting_app_dirs_loaders  (0000_00.py)
import pytest

from django.conf import settings
from django.core.checks.templates import check_setting_app_dirs_loaders, E001


def test_check_setting_app_dirs_loaders__unit_1(monkeypatch):
    # contract: "return [E001] if any((conf.get('APP_DIRS') and 'loaders' in conf.get('OPTIONS', {}) for conf in settings.TEMPLATES)) else []"
    # normal case: a template config with APP_DIRS=True and 'loaders' in OPTIONS
    monkeypatch.setattr(settings, "TEMPLATES", [
        {"APP_DIRS": True, "OPTIONS": {"loaders": ["django.template.loaders.filesystem.Loader"]}}
    ])
    result = check_setting_app_dirs_loaders(app_configs=None)
    # contract: "return [E001] if ..."
    assert result == [E001]


def test_check_setting_app_dirs_loaders__unit_2(monkeypatch):
    # contract: "else []" when no template config satisfies the condition
    # boundary pair: empty TEMPLATES list
    monkeypatch.setattr(settings, "TEMPLATES", [])
    result = check_setting_app_dirs_loaders(app_configs=None)
    assert result == []


def test_check_setting_app_dirs_loaders__unit_3(monkeypatch):
    # contract: "else []" when TEMPLATES has a config without APP_DIRS or without 'loaders' in OPTIONS
    # traced from code: conf.get('APP_DIRS') is falsy, so condition fails
    monkeypatch.setattr(settings, "TEMPLATES", [
        {"APP_DIRS": False, "OPTIONS": {"loaders": ["django.template.loaders.filesystem.Loader"]}}
    ])
    result = check_setting_app_dirs_loaders(app_configs=None)
    assert result == []

# ─────────────────────────────────────────────
# unit: django/core/checks/templates.py::check_for_template_tags_with_the_same_name  (0000_02.py)
from django.core.checks.templates import check_for_template_tags_with_the_same_name
from collections import defaultdict

def _make_templates_cfg(libraries=None):
    """Return a single-template dict suitable for insertion into TEMPLATES."""
    if libraries is None:
        libraries = {}
    return {'BACKEND': 'django.template.backends.django.DjangoTemplates', 'OPTIONS': {'libraries': libraries}}

def test_check_for_template_tags_with_the_same_name__unit_1(monkeypatch):
    monkeypatch.setattr(settings, 'TEMPLATES', [_make_templates_cfg({'foo': 'path.to.foo'})])
    monkeypatch.setattr('django.core.checks.templates.get_template_tag_modules', lambda: {'bar': 'path.to.bar'})
    errors = check_for_template_tags_with_the_same_name(app_configs=())
    assert errors == []

def test_check_for_template_tags_with_the_same_name__unit_2(monkeypatch):
    monkeypatch.setattr(settings, 'TEMPLATES', [_make_templates_cfg({'foo': 'path.to.foo.v1'}), _make_templates_cfg({'foo': 'path.to.foo.v2'})])
    monkeypatch.setattr('django.core.checks.templates.get_template_tag_modules', lambda: {'bar': 'path.to.bar'})
    errors = check_for_template_tags_with_the_same_name(app_configs=())
    assert len(errors) == 1
    err = errors[0]
    assert err.id == 'E003'
    assert 'foo' in err.msg
    assert 'path.to.foo.v1' in err.msg
    assert 'path.to.foo.v2' in err.msg

def test_check_for_template_tags_with_the_same_name__unit_3(monkeypatch):
    monkeypatch.setattr(settings, 'TEMPLATES', [_make_templates_cfg({'baz': 'path.to.baz'})])
    monkeypatch.setattr('django.core.checks.templates.get_template_tag_modules', lambda: {'baz': 'path.to.baz.v1', 'baz2': 'path.to.baz.v1'})
    errors = check_for_template_tags_with_the_same_name(app_configs=())
    assert len(errors) == 1
    err = errors[0]
    assert err.id == 'E003'
    assert 'baz' in err.msg

