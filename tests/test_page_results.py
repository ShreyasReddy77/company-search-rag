"""The numbers that the page is built from, made again from the saved reports and records."""

from company_search.page_results import PAGE_FILE, as_saved, page_results


def test_the_page_has_the_numbers_of_the_saved_reports() -> None:
    assert PAGE_FILE.read_text(encoding="utf-8") == as_saved(page_results())
