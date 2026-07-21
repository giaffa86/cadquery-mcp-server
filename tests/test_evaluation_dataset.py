"""Evaluation dataset and metric contract tests."""

import unittest

from evaluations.evaluate import load_cases


class EvaluationDatasetTests(unittest.TestCase):
    def test_dataset_has_at_least_thirty_complete_cases(self) -> None:
        cases = load_cases()
        self.assertGreaterEqual(len(cases), 30)
        self.assertTrue(any(case["expected_status"] == "PASS" for case in cases))
        self.assertTrue(any(case["expected_status"] == "FAIL" for case in cases))
        self.assertTrue(
            any(case["expected_status"] == "INCONCLUSIVE" for case in cases)
        )
        self.assertTrue(any(case["expected_status"] == "ERROR" for case in cases))

    def test_dataset_contains_near_positive_negative_pairs(self) -> None:
        cases = {case["id"]: case for case in load_cases()}
        self.assertEqual(
            cases["primitive_box_pass"]["model_source"],
            cases["primitive_box_wrong_x"]["model_source"],
        )
        self.assertNotEqual(
            cases["primitive_box_pass"]["expected_status"],
            cases["primitive_box_wrong_x"]["expected_status"],
        )


if __name__ == "__main__":
    unittest.main()
