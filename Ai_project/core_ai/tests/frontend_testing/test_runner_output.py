"""F6 runner output and crawl contract tests."""

from frontend_runner.modes.smoke import CHECK_NAMES, _normalized, _safe_slug


def test_eight_smoke_check_names():
    assert CHECK_NAMES == (
        "page_loads", "not_blank", "title_present", "no_js_errors",
        "no_failed_requests", "no_broken_images", "no_horizontal_overflow", "broken_links",
    )


def test_output_filename_helpers():
    assert _safe_slug("https://example.com/about") == "about"
    assert _safe_slug("https://example.com/") == "home"


def test_fragment_is_removed():
    assert _normalized("https://example.com/page?a=1#section") == "https://example.com/page?a=1"
