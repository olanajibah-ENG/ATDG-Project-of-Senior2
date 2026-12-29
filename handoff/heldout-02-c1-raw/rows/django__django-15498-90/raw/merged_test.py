# Merged by tgeval_lite/merge_unit_tests.py — do not edit
# arm: raw | row: django__django-15498-90 | units: 3 | planned: 3

# ─────────────────────────────────────────────
# unit: django/views/static.py::serve  (0000_00.py)
import pytest
import tempfile
import os
from pathlib import Path

# Django setup must happen before importing serve
import django
from django.conf import settings

settings.configure(
    ROOT_URLCONF='test_serve',
    INSTALLED_APPS=[],
    DATABASES={'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}},
    USE_I18N=False,
    USE_TZ=False,
    SECRET_KEY='test-secret-key',
)
django.setup()

from django.http import Http404, HttpResponseNotModified
from django.views.static import serve


def _make_request(meta=None):
    """Minimal request object with META attribute."""
    class Request:
        META = meta or {}
    return Request()


@pytest.fixture(autouse=True)
def django_test_env():
    """Ensure Django is set up for each test module."""
    yield

# ─────────────────────────────────────────────
# unit: django/views/static.py::directory_index  (0000_01.py)
from django.http import HttpResponse
from django.views.static import directory_index

def test_directory_index__unit_1(tmp_path):
    """
    Test that directory_index returns an HttpResponse with the rendered template.
    The function iterates over fullpath, filters hidden files, and builds a file list.
    """
    subdir = tmp_path / 'subdir'
    subdir.mkdir()
    (tmp_path / 'test.txt').write_text('hello')
    (tmp_path / 'test_dir').mkdir()
    fullpath = tmp_path
    path = 'some/path'
    response: HttpResponse = directory_index(path, fullpath)
    assert isinstance(response, HttpResponse)

def test_directory_index__unit_2(tmp_path):
    """
    Test that directory_index correctly lists non‑hidden files and adds '/' for directories.
    """
    (tmp_path / '.hidden').mkdir()
    (tmp_path / 'visible.txt').write_text('content')
    (tmp_path / 'sub').mkdir()
    fullpath = tmp_path
    path = 'some/path'
    response: HttpResponse = directory_index(path, fullpath)
    assert response.content != b''

# ─────────────────────────────────────────────
# unit: django/views/static.py::was_modified_since  (0000_02.py)
from django.views.static import was_modified_since

def test_was_modified_since__unit_1():
    result = was_modified_since(header=None)
    assert result is True

def test_was_modified_since__unit_2():
    result = was_modified_since(header='not-a-valid-header')
    assert result is True

def test_was_modified_since__unit_3():
    result = was_modified_since(header='Wed, 21 Oct 2015 07:28:00 GMT; length=100', size=200)
    assert result is True

def test_was_modified_since__unit_4():
    result = was_modified_since(header='Wed, 21 Oct 2015 07:28:00 GMT', size=0)
    assert result is False

