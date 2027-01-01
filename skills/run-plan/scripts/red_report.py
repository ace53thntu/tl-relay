from __future__ import annotations
import json
import os
from typing import NamedTuple


class ReportError(Exception):
    pass


class Case(NamedTuple):
    file: str
    name: str
    outcome: str
    message: str


class Report(NamedTuple):
    cases: list
    load_failures: dict


ASSERTION_STARTS = ("AssertionError", "Error: expected ", "TestingLibraryElementError: Unable to find ",
                    "Error: Unable to find an element ", "Error: Unable to find an accessible element ",
                    "Error: Unable to find a label with ", 'Error: Unable to find role="',
                    "TestingLibraryElementError: Found a label with the text of: ", "Error: Found a label with the text of: ")
_RANK = {"skipped": 0, "passed": 1, "assertion": 2, "thrown": 3}


def _first_line(text: str) -> str:
    for line in text.splitlines():
        if line.strip():
            return line
    return ""


def _is_assertion(message: str) -> bool:
    return message.startswith(ASSERTION_STARTS) or (
        message.startswith("Error: promise resolved ") and "instead of rejecting" in message)


def _case_outcome(status: str, failures: list) -> tuple[str, str]:
    if status == "passed":
        return "passed", ""
    if status == "pending":
        return "thrown", "the test did not finish"
    if status != "failed":
        return "skipped", ""
    assertion = next((message for message in failures if _is_assertion(message)), None)
    if assertion is not None:
        return "assertion", _first_line(assertion)[:300]
    return "thrown", _first_line(failures[0])[:300] if failures else ""


def _parse_result(result: object, root: str, cases: dict, load_failures: dict) -> None:
    if not isinstance(result, dict):
        raise ReportError("test result is not an object")
    name = result.get("name")
    status = result.get("status")
    assertions = result.get("assertionResults")
    message = result.get("message", "")
    if not isinstance(name, str) or not name or not isinstance(status, str) or not isinstance(assertions, list) \
            or not isinstance(message, str):
        raise ReportError("test result is missing a name, status, assertionResults or message")
    file = os.path.relpath(name, root)
    failed = False
    for assertion in assertions:
        if not isinstance(assertion, dict):
            raise ReportError("assertion result is not an object")
        full_name = assertion.get("fullName")
        case_status = assertion.get("status")
        failures = assertion.get("failureMessages", [])
        if not isinstance(full_name, str) or not isinstance(case_status, str) or not isinstance(failures, list) \
                or any(item is not None and not isinstance(item, str) for item in failures):
            raise ReportError("assertion result is missing a fullName, status or failureMessages")
        outcome, case_message = _case_outcome(case_status, [item or "" for item in failures])
        if outcome in ("assertion", "thrown"):
            failed = True
        key = (file, full_name)
        existing = cases.get(key)
        if existing is None or _RANK[outcome] > _RANK[existing.outcome]:
            cases[key] = Case(file, full_name, outcome, case_message)
    if status == "failed" and not failed:
        load_failures[file] = _first_line(message) or "the file failed without a message"


def parse(text: str, root: str) -> Report:
    try:
        data = json.loads(text)
    except (ValueError, TypeError) as exc:
        raise ReportError(f"cannot read the report as JSON: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("testResults"), list):
        raise ReportError("report has no testResults list")
    cases: dict = {}
    load_failures: dict = {}
    for result in data["testResults"]:
        _parse_result(result, root, cases, load_failures)
    return Report(list(cases.values()), load_failures)
