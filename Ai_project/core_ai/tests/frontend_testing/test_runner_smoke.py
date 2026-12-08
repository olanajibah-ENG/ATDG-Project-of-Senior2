"""F6 standalone smoke crawl and check tests."""

from frontend_runner.modes.smoke import cap_crawl_urls, CHECK_NAMES


def test_smoke_check_names_are_exact():
    assert len(CHECK_NAMES) == 8
    assert set(CHECK_NAMES) == {
        "page_loads", "not_blank", "title_present", "no_js_errors",
        "no_failed_requests", "no_broken_images", "no_horizontal_overflow", "broken_links",
    }


def test_depth_zero_visits_only_root():
    assert cap_crawl_urls("https://example.com/", ["https://example.com/a"], 0, 10) == ["https://example.com/"]


def test_50_links_stop_at_ten():
    links = [f"https://example.com/page{i}" for i in range(50)]
    urls = cap_crawl_urls("https://example.com/", links, 1, 10)
    assert len(urls) == 10
    assert urls[0] == "https://example.com/"


def test_cross_origin_links_are_excluded():
    links = ["https://other.example/page1", "https://example.com/page1"]
    urls = cap_crawl_urls("https://example.com/", links, 1, 10)
    assert "https://other.example/page1" not in urls
