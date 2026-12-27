import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from usiar.contracts import ProblemCase
from usiar.engine import ResearchEngine
from usiar.knowledge import KnowledgeStore


class ResearchEngineTests(unittest.TestCase):
    def test_no_provider_does_not_fabricate_diagnosis(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = KnowledgeStore(Path(tmp) / "db.sqlite3")
            case = ProblemCase(title="Unexpected invoice total", expected_behavior="sum line items", observed_behavior="total differs")
            with patch.dict("os.environ", {}, clear=True):
                report = ResearchEngine(store).research(case)
            self.assertEqual(report.status, "needs_model_or_more_evidence")
            self.assertEqual(report.hypotheses, [])
            self.assertIn("No model role is configured; no AI diagnosis", " ".join(report.uncertainties))

    def test_case_requires_title(self):
        with self.assertRaises(ValueError):
            ProblemCase.from_dict({"observed_behavior": "wrong"})

    def test_case_rejects_invalid_observation_shape(self):
        with self.assertRaises(ValueError):
            ProblemCase.from_dict({"title": "bad", "observations": "not-a-list"})

    def test_synthesizer_receives_research_and_skeptic_findings(self):
        class FakeGateway:
            def __init__(self):
                self.calls = []
            def configured_roles(self):
                return ["explorer", "theorist", "skeptic", "synthesizer"]
            def run_roles(self, prompts, payload):
                self.calls.append((list(prompts), payload))
                role = next(iter(prompts))
                if role == "explorer":
                    return {"explorer": {"hypotheses": [{"statement": "A hypothesis", "mechanism": "a mechanism"}], "experiments": [], "knowledge_gaps": []}}
                if role == "theorist":
                    return {"theorist": {"hypotheses": [], "experiments": [], "knowledge_gaps": []}}
                if role == "skeptic":
                    self.assertion = payload["initial_findings"]["explorer"]["hypotheses"][0]["statement"]
                    return {"skeptic": {"criticisms": ["Could be a confounder"], "counter_hypotheses": [], "discriminating_experiments": [], "unknowns": []}}
                self.assertion = payload["research_findings"]["explorer"]["hypotheses"][0]["statement"]
                if "skeptical_review" not in payload:
                    raise AssertionError("synthesizer did not receive skeptical review")
                return {"synthesizer": {"candidates": [{"summary": "Candidate", "mechanism": "test mechanism"}], "experiments": [], "uncertainties": [], "next_actions": []}}
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeGateway()
            case = ProblemCase(title="Unknown failure", expected_behavior="expected", observed_behavior="actual")
            report = ResearchEngine(KnowledgeStore(Path(tmp) / "db.sqlite3"), gateway=fake).research(case)
            self.assertEqual(report.status, "candidates_proposed_not_verified")
            self.assertEqual(fake.calls[-1][0], ["synthesizer"])
            self.assertEqual(fake.assertion, "A hypothesis")


    def test_explicit_source_context_opt_in_passes_ranked_redacted_file(self):
        class ContextGateway:
            def __init__(self):
                self.payloads = []
            def configured_roles(self):
                return ["explorer", "theorist", "skeptic", "synthesizer"]
            def run_roles(self, prompts, payload):
                self.payloads.append(payload)
                role = next(iter(prompts))
                if role in {"explorer", "theorist"}:
                    return {role: {"hypotheses": [], "experiments": [], "knowledge_gaps": []}}
                if role == "skeptic":
                    return {role: {"criticisms": [], "counter_hypotheses": [], "discriminating_experiments": [], "unknowns": []}}
                return {role: {"candidates": [], "experiments": [], "uncertainties": [], "next_actions": []}}
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            project.mkdir()
            source = project / "user_service.py"
            source.write_text('API_KEY="top-secret-token-value-123"\\ndef update_user(): return True\\n')
            gateway = ContextGateway()
            case = ProblemCase(title="user update mismatch", expected_behavior="update user", observed_behavior="update failed", project_root=str(project))
            ResearchEngine(KnowledgeStore(Path(tmp) / "db.sqlite3"), gateway=gateway).research(case, include_source_context=True)
            context = gateway.payloads[0]["source_context"]
            self.assertTrue(context)
            self.assertEqual(context[0]["path"], "user_service.py")
            self.assertNotIn("top-secret-token-value-123", context[0]["content"])


if __name__ == "__main__":
    unittest.main()
