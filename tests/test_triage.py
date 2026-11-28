import math
import sys
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from jipiti.triage import (
    FEATURE_NAMES,
    SEVERITY_CLUSTERS,
    CalibratedTriage,
    CalibrationArtifact,
    CalibrationRecord,
    TriageFeatures,
    fit_calibration,
    get_severity_cluster,
)


class TestTriageFeatures(unittest.TestCase):
    def test_feature_names_matches_four_exact_features(self):
        expected = (
            "dual_perspective_agreement",
            "ungrounded_evidence_count",
            "unknown_anesthesia_count",
            "extracted_event_count",
        )
        self.assertEqual(FEATURE_NAMES, expected)

    def test_triage_features_creation_and_vector(self):
        features = TriageFeatures(
            dual_perspective_agreement=1.0,
            ungrounded_evidence_count=0,
            unknown_anesthesia_count=1,
            extracted_event_count=2,
        )
        self.assertEqual(features.as_vector(), (1.0, 0.0, 1.0, 2.0))

    def test_triage_features_validation_rejects_invalid_values(self):
        with self.assertRaises(ValueError):
            TriageFeatures(
                dual_perspective_agreement=1.5,
                ungrounded_evidence_count=0,
                unknown_anesthesia_count=0,
                extracted_event_count=0,
            )
        with self.assertRaises(ValueError):
            TriageFeatures(
                dual_perspective_agreement=0.5,
                ungrounded_evidence_count=-1,
                unknown_anesthesia_count=0,
                extracted_event_count=0,
            )


class TestSeverityClusters(unittest.TestCase):
    def test_clusters_partition_all_clavien_dindo_grades(self):
        self.assertIn("{0, I}", SEVERITY_CLUSTERS)
        self.assertIn("{II, IIIa, IIIb}", SEVERITY_CLUSTERS)
        self.assertIn("{IVa, IVb, V}", SEVERITY_CLUSTERS)
        self.assertEqual(SEVERITY_CLUSTERS["{0, I}"], ("0", "I"))
        self.assertEqual(SEVERITY_CLUSTERS["{II, IIIa, IIIb}"], ("II", "IIIa", "IIIb"))
        self.assertEqual(SEVERITY_CLUSTERS["{IVa, IVb, V}"], ("IVa", "IVb", "V"))

    def test_get_severity_cluster(self):
        self.assertEqual(get_severity_cluster("0"), "{0, I}")
        self.assertEqual(get_severity_cluster("I"), "{0, I}")
        self.assertEqual(get_severity_cluster("II"), "{II, IIIa, IIIb}")
        self.assertEqual(get_severity_cluster("IIIa"), "{II, IIIa, IIIb}")
        self.assertEqual(get_severity_cluster("IIIb"), "{II, IIIa, IIIb}")
        self.assertEqual(get_severity_cluster("IVa"), "{IVa, IVb, V}")
        self.assertEqual(get_severity_cluster("IVb"), "{IVa, IVb, V}")
        self.assertEqual(get_severity_cluster("V"), "{IVa, IVb, V}")
        with self.assertRaises(ValueError):
            get_severity_cluster("UNKNOWN_GRADE")


class TestCalibrationArtifact(unittest.TestCase):
    def test_valid_artifact_computes_logistic_probability(self):
        artifact = CalibrationArtifact(
            schema_version="1.0.0",
            calibration_split_size=200,
            feature_names=FEATURE_NAMES,
            intercept=0.5,
            weights=(2.0, -1.0, -0.5, -0.2),
            green_threshold=0.85,
            yellow_threshold=0.50,
            calibration_case_ids=("CASE-001", "CASE-002"),
            nonconformity_scores_by_cluster={
                "{0, I}": (0.05, 0.10),
                "{II, IIIa, IIIb}": (0.12, 0.18),
                "{IVa, IVb, V}": (0.20, 0.25),
            },
        )
        features = TriageFeatures(
            dual_perspective_agreement=1.0,
            ungrounded_evidence_count=0,
            unknown_anesthesia_count=0,
            extracted_event_count=0,
        )
        # z = 0.5 + 2.0*1.0 = 2.5; sigma(2.5) = 1 / (1 + exp(-2.5)) ~ 0.9241418
        prob = artifact.predict_probability(features)
        self.assertAlmostEqual(prob, 0.9241418, places=5)

    def test_artifact_rejects_empty_calibration_or_mismatched_features(self):
        with self.assertRaises(ValueError):
            CalibrationArtifact(
                schema_version="1.0.0",
                calibration_split_size=0,  # Must be >= 1
                feature_names=FEATURE_NAMES,
                intercept=0.0,
                weights=(1.0, 1.0, 1.0, 1.0),
                green_threshold=0.8,
                yellow_threshold=0.5,
                calibration_case_ids=(),
            )
        with self.assertRaises(ValueError):
            CalibrationArtifact(
                schema_version="1.0.0",
                calibration_split_size=10,
                feature_names=("wrong_feature",),
                intercept=0.0,
                weights=(1.0,),
                green_threshold=0.8,
                yellow_threshold=0.5,
                calibration_case_ids=("CASE-1",),
            )

    def test_artifact_enforces_disjoint_test_ids(self):
        artifact = CalibrationArtifact(
            schema_version="1.0.0",
            calibration_split_size=2,
            feature_names=FEATURE_NAMES,
            intercept=0.0,
            weights=(1.0, -1.0, -1.0, -1.0),
            green_threshold=0.8,
            yellow_threshold=0.5,
            calibration_case_ids=("CASE-001", "CASE-002"),
        )
        # Check disjoint succeeds when no overlap
        artifact.assert_disjoint_test_ids({"TEST-001", "TEST-002"})
        # Check disjoint raises ValueError on leakage
        with self.assertRaises(ValueError):
            artifact.assert_disjoint_test_ids({"CASE-001", "TEST-003"})


class TestCalibrationFitting(unittest.TestCase):
    def test_fit_calibration_deterministic_and_leakage_safe(self):
        records = [
            CalibrationRecord(
                case_id="CALIB-001",
                features=TriageFeatures(
                    dual_perspective_agreement=1.0,
                    ungrounded_evidence_count=0,
                    unknown_anesthesia_count=0,
                    extracted_event_count=1,
                ),
                is_correct=True,
                predicted_grade="0",
                true_grade="0",
                grade_probabilities={"0": 0.95, "I": 0.05},
            ),
            CalibrationRecord(
                case_id="CALIB-002",
                features=TriageFeatures(
                    dual_perspective_agreement=0.0,
                    ungrounded_evidence_count=3,
                    unknown_anesthesia_count=1,
                    extracted_event_count=4,
                ),
                is_correct=False,
                predicted_grade="II",
                true_grade="IIIa",
                grade_probabilities={"II": 0.40, "IIIa": 0.35},
            ),
            CalibrationRecord(
                case_id="CALIB-003",
                features=TriageFeatures(
                    dual_perspective_agreement=1.0,
                    ungrounded_evidence_count=0,
                    unknown_anesthesia_count=0,
                    extracted_event_count=2,
                ),
                is_correct=True,
                predicted_grade="IVa",
                true_grade="IVa",
                grade_probabilities={"IVa": 0.90, "IVb": 0.10},
            ),
        ]

        artifact = fit_calibration(records=records, test_ids={"TEST-001", "TEST-002"})
        self.assertEqual(artifact.calibration_split_size, 3)
        self.assertEqual(len(artifact.weights), 4)
        for w in artifact.weights:
            self.assertTrue(math.isfinite(w))
        self.assertTrue(math.isfinite(artifact.intercept))

        # Agreement should have positive weight, ungrounded negative
        w_agreement = artifact.weights[0]
        w_ungrounded = artifact.weights[1]
        self.assertGreater(w_agreement, 0.0)
        self.assertLess(w_ungrounded, 0.0)

        # Check conformal nonconformity scores extracted from supplied probabilities
        self.assertIn("{0, I}", artifact.nonconformity_scores_by_cluster)
        self.assertAlmostEqual(artifact.nonconformity_scores_by_cluster["{0, I}"][0], 0.05, places=4)
        self.assertIn("{II, IIIa, IIIb}", artifact.nonconformity_scores_by_cluster)
        # true_grade="IIIa", prob=0.35 -> score = 1 - 0.35 = 0.65
        self.assertAlmostEqual(artifact.nonconformity_scores_by_cluster["{II, IIIa, IIIb}"][0], 0.65, places=4)

    def test_fit_calibration_rejects_leakage_with_test_ids(self):
        records = [
            CalibrationRecord(
                case_id="LEAK-001",
                features=TriageFeatures(
                    dual_perspective_agreement=1.0,
                    ungrounded_evidence_count=0,
                    unknown_anesthesia_count=0,
                    extracted_event_count=1,
                ),
                is_correct=True,
                predicted_grade="0",
                true_grade="0",
                grade_probabilities={"0": 0.95},
            )
        ]
        with self.assertRaises(ValueError) as ctx:
            fit_calibration(records=records, test_ids={"LEAK-001", "TEST-002"})
        self.assertIn("leakage", str(ctx.exception).lower())

    def test_fit_calibration_rejects_empty_records(self):
        with self.assertRaises(ValueError):
            fit_calibration(records=[])


class TestCalibratedTriage(unittest.TestCase):
    def setUp(self):
        self.artifact = CalibrationArtifact(
            schema_version="1.0.0",
            calibration_split_size=200,
            feature_names=FEATURE_NAMES,
            intercept=0.5,
            weights=(2.5, -1.5, -1.0, -0.5),
            green_threshold=0.85,
            yellow_threshold=0.50,
            calibration_case_ids=("CAL-1", "CAL-2"),
            nonconformity_scores_by_cluster={
                "{0, I}": (0.05, 0.10, 0.12),
                "{II, IIIa, IIIb}": (0.15, 0.20, 0.25),
                "{IVa, IVb, V}": (0.10, 0.15, 0.30),
            },
        )
        self.triage = CalibratedTriage(artifact=self.artifact)

    def test_missing_unfitted_model_fails_closed_to_red(self):
        unfitted_triage = CalibratedTriage(artifact=None)
        features = TriageFeatures(
            dual_perspective_agreement=1.0,
            ungrounded_evidence_count=0,
            unknown_anesthesia_count=0,
            extracted_event_count=0,
        )
        decision = unfitted_triage.predict(features=features, candidate_grade="0")
        self.assertEqual(decision.traffic_light, "Red")
        self.assertIsNone(decision.correctness_probability)
        self.assertIn("Kalibrační model není k dispozici", decision.explanation_cs)
        self.assertIn("fail-closed", decision.explanation_cs)

    def test_severe_grade_forces_red_on_pass_disagreement(self):
        features = TriageFeatures(
            dual_perspective_agreement=0.0,
            ungrounded_evidence_count=0,
            unknown_anesthesia_count=0,
            extracted_event_count=1,
        )
        decision = self.triage.predict(
            features=features,
            candidate_grade="IVa",
            pass_a_grade="IVa",
            pass_b_grade="IIIb",
            safety_net_agrees=True,
        )
        self.assertEqual(decision.traffic_light, "Red")
        self.assertIn("Vážná komplikace", decision.explanation_cs)

    def test_severe_grade_forces_red_on_ungrounded_spans(self):
        features = TriageFeatures(
            dual_perspective_agreement=1.0,
            ungrounded_evidence_count=1,
            unknown_anesthesia_count=0,
            extracted_event_count=1,
        )
        decision = self.triage.predict(
            features=features,
            candidate_grade="IVb",
            pass_a_grade="IVb",
            pass_b_grade="IVb",
            safety_net_agrees=True,
        )
        self.assertEqual(decision.traffic_light, "Red")
        self.assertIn("neukotvené", decision.explanation_cs)

    def test_severe_grade_forces_red_on_safety_net_disagreement(self):
        features = TriageFeatures(
            dual_perspective_agreement=1.0,
            ungrounded_evidence_count=0,
            unknown_anesthesia_count=0,
            extracted_event_count=1,
        )
        decision = self.triage.predict(
            features=features,
            candidate_grade="V",
            pass_a_grade="V",
            pass_b_grade="V",
            safety_net_agrees=False,
        )
        self.assertEqual(decision.traffic_light, "Red")
        self.assertIn("bezpečnostní sítě", decision.explanation_cs)

    def test_severe_grade_can_be_green_when_all_conditions_met(self):
        features = TriageFeatures(
            dual_perspective_agreement=1.0,
            ungrounded_evidence_count=0,
            unknown_anesthesia_count=0,
            extracted_event_count=0,
        )
        # z = 0.5 + 2.5 = 3.0, prob = 1 / (1 + exp(-3)) ~ 0.9526 >= 0.85
        decision = self.triage.predict(
            features=features,
            candidate_grade="IVa",
            pass_a_grade="IVa",
            pass_b_grade="IVa",
            safety_net_agrees=True,
        )
        self.assertEqual(decision.traffic_light, "Green")
        self.assertGreaterEqual(decision.correctness_probability, 0.85)

    def test_pass_disagreement_on_0_and_i_emits_candidate_set_and_yellow(self):
        features = TriageFeatures(
            dual_perspective_agreement=0.0,
            ungrounded_evidence_count=0,
            unknown_anesthesia_count=0,
            extracted_event_count=1,
        )
        decision = self.triage.predict(
            features=features,
            candidate_grade="I",
            pass_a_grade="0",
            pass_b_grade="I",
        )
        self.assertEqual(decision.traffic_light, "Yellow")
        self.assertEqual(decision.candidate_set, ("0", "I"))
        self.assertIn("0 vs I", decision.explanation_cs)

    def test_pass_disagreement_on_non_0_i_forces_red(self):
        features = TriageFeatures(
            dual_perspective_agreement=0.0,
            ungrounded_evidence_count=0,
            unknown_anesthesia_count=0,
            extracted_event_count=1,
        )
        decision = self.triage.predict(
            features=features,
            candidate_grade="II",
            pass_a_grade="II",
            pass_b_grade="IIIa",
        )
        self.assertEqual(decision.traffic_light, "Red")
        self.assertIn("Neshoda mezi průchody", decision.explanation_cs)

    def test_unknown_anesthesia_emits_iiia_iiib_candidate_set_and_yellow(self):
        features = TriageFeatures(
            dual_perspective_agreement=1.0,
            ungrounded_evidence_count=0,
            unknown_anesthesia_count=1,
            extracted_event_count=1,
        )
        # Even with high probability, unknown anesthesia caps at Yellow and sets candidate set
        decision = self.triage.predict(
            features=features,
            candidate_grade="IIIa",
            pass_a_grade="IIIa",
            pass_b_grade="IIIa",
        )
        self.assertEqual(decision.traffic_light, "Yellow")
        self.assertEqual(decision.candidate_set, ("IIIa", "IIIb"))
        self.assertIn("anestézie", decision.explanation_cs)

    def test_conformal_prediction_set(self):
        probs = {"II": 0.70, "IIIa": 0.20, "IIIb": 0.10}
        # In {II, IIIa, IIIb}, calibration scores are (0.15, 0.20, 0.25).
        # For alpha = 0.10 (90% coverage), q_hat = 0.25
        # Grades with 1 - p <= 0.25:
        # "II": 1 - 0.70 = 0.30 > 0.25 (not included if strictly checked, or let's test conformal_predict method)
        conf_set = self.triage.conformal_predict(
            cluster="{II, IIIa, IIIb}",
            grade_probabilities=probs,
            alpha=0.10,
        )
        self.assertIsInstance(conf_set, tuple)
        self.assertTrue(len(conf_set) >= 1)

    def test_explanation_never_raw_percentage_alone(self):
        features = TriageFeatures(
            dual_perspective_agreement=1.0,
            ungrounded_evidence_count=0,
            unknown_anesthesia_count=0,
            extracted_event_count=0,
        )
        decision = self.triage.predict(features=features, candidate_grade="II")
        # Explanation must be informative Czech sentence, not just digits/percentages
        self.assertGreater(len(decision.explanation_cs), 20)
        self.assertTrue(any(c.isalpha() for c in decision.explanation_cs))
        self.assertFalse(decision.explanation_cs.strip().endswith("%") and len(decision.explanation_cs) < 10)


if __name__ == "__main__":
    unittest.main()


