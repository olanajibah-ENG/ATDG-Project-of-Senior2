"""Shared setup of the F6 frontend_testing tests.

Django is set up once — the API view tests import DRF views which need the
app registry (same pattern as tests/test_generation/conftest.py). No test
may reach a real language model or real Redis/Mongo; those are patched
per-test.
"""
import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "Ai_project.settings")

import django  # noqa: E402

django.setup()
