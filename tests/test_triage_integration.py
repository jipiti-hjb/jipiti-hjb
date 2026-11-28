import unittest

from jipiti.service import AssessmentService
from jipiti.triage import CalibrationArtifact, CalibratedTriage, FEATURE_NAMES
from tests.test_service import parsed_case


class TriageIntegrationTests(unittest.TestCase):
    def test_supplied_artifact_is_used_by_assessment_service(self):
        # Numerical fixture only: this is not a trained model or a performance claim.
        artifact = CalibrationArtifact(
            schema_version="unit-test", calibration_split_size=1,
            feature_names=FEATURE_NAMES, intercept=3.0,
            weights=(0.0, 0.0, 0.0, 0.0), green_threshold=0.9,
            yellow_threshold=0.5, calibration_case_ids=("CAL-ONLY",),
        )
        result = AssessmentService(triage=CalibratedTriage(artifact)).assess(
            parsed_case("Pacient bez komplikací.")
        )

        self.assertEqual(result.traffic_light, "Green")
        self.assertGreater(result.correctness_probability, 0.9)
        self.assertLessEqual(result.correctness_probability, 1.0)
        self.assertEqual(result.conformal_cluster, "{0, I}")
        self.assertIn("kalibrovaná", result.explanation_cs)


if __name__ == "__main__":
    unittest.main()
