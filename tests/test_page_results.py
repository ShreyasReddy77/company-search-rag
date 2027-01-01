"""The numbers that the page is built from, made again from the saved reports and records."""

from company_search.page_results import PAGE_FILE, SEALED_OURS, as_saved, page_results
from company_search.report import real_facts
from company_search.run_eval import RUNS, read_records


def test_the_page_has_the_numbers_of_the_saved_reports() -> None:
    assert PAGE_FILE.read_text(encoding="utf-8") == as_saved(page_results())


def test_the_answers_that_missed_everything_are_counted() -> None:
    answered = [
        record
        for record in read_records(RUNS / SEALED_OURS)
        if record.asked_as == "allowed" and record.outcome == "answered"
    ]
    no_fact = [
        record
        for record in answered
        if record.gold_document_ids and real_facts(record).isdisjoint(record.stated_facts or [])
    ]
    not_in_the_data = [record for record in answered if not record.gold_document_ids]

    results = page_results()
    assert results["answers with none of the facts"] == f"{len(no_fact)} of 340"
    assert results["not in the data, but answered"] == f"{len(not_in_the_data)} of 20"
