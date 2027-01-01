import json
import pathlib
import sys
import unittest

SKILLS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILLS / "run-plan" / "scripts"))
import red_report

REPORT = (SKILLS / "tests" / "fixtures" / "red_check" / "vitest4.json").read_text()


class RedReportTest(unittest.TestCase):
    def outcomes(self, text):
        return {(c.file, c.name): c.outcome for c in red_report.parse(text, "/work/shop").cases}

    def test_each_case_gets_one_outcome(self):
        file = "src/cart/__tests__/total.test.ts"
        self.assertEqual(self.outcomes(REPORT), {
            (file, "cart total adds the lines"): "passed",
            (file, "cart total applies the discount"): "assertion",
            (file, "cart total rounds the tax"): "thrown",
            (file, "cart total uses the mocked rate"): "thrown",
            (file, "cart total keeps the currency"): "skipped"})

    def test_a_file_without_results_is_a_load_failure(self):
        report = red_report.parse(REPORT, "/work/shop")
        self.assertEqual(report.load_failures, {
            "src/cart/__tests__/coupon.test.ts": "Cannot find module '/src/cart/coupon' imported from "
                                                 "/work/shop/src/cart/__tests__/coupon.test.ts"})

    def test_a_failed_file_with_only_passed_cases_is_a_load_failure(self):
        text = json.dumps({"testResults": [{"name": "/work/shop/a.test.ts", "status": "failed", "message": "afterAll broke",
                                            "assertionResults": [{"fullName": "a", "status": "passed"}]}]})
        self.assertEqual(red_report.parse(text, "/work/shop").load_failures, {"a.test.ts": "afterAll broke"})

    def test_two_cases_with_one_name_keep_the_worst_outcome(self):
        def case(*messages):
            return {"fullName": "a", "status": "failed" if messages else "passed", "failureMessages": list(messages)}

        text = json.dumps({"testResults": [{"name": "/work/shop/a.test.ts", "status": "failed", "assertionResults": [
            case("AssertionError: x"), case("TypeError: y"), case()]}]})
        self.assertEqual(self.outcomes(text), {("a.test.ts", "a"): "thrown"})

    def test_the_message_is_the_first_line_of_the_failure(self):
        cases = {c.name: c.message for c in red_report.parse(REPORT, "/work/shop").cases}
        self.assertEqual(cases.get("cart total applies the discount"), "AssertionError: expected 100 to be 90 // Object.is equality")

    def test_a_failure_without_an_assertion_error(self):
        for messages, expected in (
                (['Error: promise resolved "1" instead of rejecting\n    at a.test.ts:3:1'], ("assertion", 'Error: promise resolved "1" instead of rejecting')),
                (['Error: promise rejected "Error: x" instead of resolving'], ("thrown", 'Error: promise rejected "Error: x" instead of resolving')),
                ([None], ("thrown", "")), ([], ("thrown", "")), (["\nboom"], ("thrown", "boom"))):
            text = json.dumps({"testResults": [{"name": "/work/shop/a.test.ts", "status": "failed", "assertionResults": [
                {"fullName": "a", "status": "failed", "failureMessages": messages}]}]})
            with self.subTest(messages):
                self.assertEqual([(c.outcome, c.message) for c in red_report.parse(text, "/work/shop").cases], [expected])

    def test_a_matcher_that_fails_after_a_promise_is_an_assertion(self):
        for message, expected in (
                ("Error: expected 100 to be 90 // Object.is equality", "assertion"),
                ("Error: expected [Function] to throw error including 'x' but got 'y'", "assertion"),
                ("Error: expectation missing", "thrown"), ("TypeError: expected 1 argument", "thrown")):
            text = json.dumps({"testResults": [{"name": "/work/shop/a.test.ts", "status": "failed", "assertionResults": [
                {"fullName": "a", "status": "failed", "failureMessages": [message]}]}]})
            with self.subTest(message):
                self.assertEqual(self.outcomes(text), {("a.test.ts", "a"): expected})

    def test_a_testing_library_query_without_a_match_is_an_assertion(self):
        for message, expected in (
                ("TestingLibraryElementError: Unable to find an element with the text: Save", "assertion"),
                ('Error: Unable to find role="button" and name "Save"', "assertion"),
                ("TestingLibraryElementError: Found a label with the text of: Email, however no form control was found", "assertion"),
                ("Error: Found a label with the text of: Email, however no form control was found", "assertion"),
                ("TestingLibraryElementError: Found multiple elements with the text: Save", "thrown"),
                ("Error: Unable to find a price for the item", "thrown")):
            text = json.dumps({"testResults": [{"name": "/work/shop/a.test.ts", "status": "failed", "assertionResults": [
                {"fullName": "a", "status": "failed", "failureMessages": [message]}]}]})
            with self.subTest(message):
                self.assertEqual(self.outcomes(text), {("a.test.ts", "a"): expected})

    def test_a_case_that_never_finished_is_thrown(self):
        text = json.dumps({"testResults": [{"name": "/work/shop/a.test.ts", "status": "passed", "assertionResults": [
            {"fullName": "a", "status": "pending", "failureMessages": []}, {"fullName": "b", "status": "todo"}]}]})
        self.assertEqual([(c.outcome, c.message) for c in red_report.parse(text, "/work/shop").cases],
                         [("thrown", "the test did not finish"), ("skipped", "")])

    def test_a_load_failure_always_has_a_message(self):
        text = json.dumps({"testResults": [{"name": "/work/shop/a.test.ts", "status": "failed", "message": "", "assertionResults": []}]})
        self.assertEqual(red_report.parse(text, "/work/shop").load_failures, {"a.test.ts": "the file failed without a message"})

    def test_text_that_is_no_report_raises(self):
        for text in ("", "{}", '{"testResults": [{}]}', "[]"):
            with self.subTest(text), self.assertRaises(red_report.ReportError):
                red_report.parse(text, "/work/shop")


if __name__ == "__main__":
    unittest.main()
