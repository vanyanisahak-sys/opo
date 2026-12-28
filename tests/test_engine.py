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


    def test_candidate_patch_is_verified_only_with_explicit_image_and_argv(self):
        from usiar.sandbox import SandboxResult
        class CandidateGateway:
            def configured_roles(self):
                return ["explorer", "theorist", "skeptic", "synthesizer"]
            def run_roles(self, prompts, payload):
                role = next(iter(prompts))
                if role in {"explorer", "theorist"}:
                    return {role: {"hypotheses": [], "experiments": [], "knowledge_gaps": []}}
                if role == "skeptic":
                    return {role: {"criticisms": [], "counter_hypotheses": [], "discriminating_experiments": [], "unknowns": []}}
                return {role: {"candidates": [{"summary": "Patch candidate", "mechanism": "test mechanism", "patch": "diff --git a/app.py b/app.py\\n--- a/app.py\\n+++ b/app.py\\n@@ -1 +1 @@\\n-old\\n+new\\n"}], "experiments": [], "uncertainties": [], "next_actions": []}}
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            project.mkdir()
            patch_result = SandboxResult("passed", 0, "tests passed", "", 0.1, ["pytest", "-q"], "isolated", True)
            case = ProblemCase(title="test repair", project_root=str(project))
            store = KnowledgeStore(Path(tmp) / "db.sqlite3")
            with patch("usiar.sandbox.DockerSandbox.run", return_value=patch_result) as run:
                report = ResearchEngine(store, gateway=CandidateGateway()).research(
                    case, verification_image="python:3.13-slim@sha256:" + "a" * 64,
                    verification_command=["pytest", "-q"],
                )
            run.assert_called_once()
            self.assertEqual(report.verification_results[0]["status"], "passed")
            self.assertEqual(report.candidates[0]["status"], "tests_passed_in_isolated_copy_not_fully_verified")
            self.assertEqual(len(report.learned_patterns), 1)
            saved = store.search("test mechanism")
            self.assertEqual(saved[0]["status"], "proposed")

    def test_verification_refuses_missing_test_argv(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = ProblemCase(title="test verification", project_root=tmp)
            with patch.dict("os.environ", {}, clear=True):
                with self.assertRaises(ValueError):
                    ResearchEngine(KnowledgeStore(Path(tmp) / "db.sqlite3")).research(
                        case, verification_image="python:3.13-slim@sha256:" + "a" * 64
                    )


    def test_external_detector_findings_are_used_for_knowledge_retrieval(self):
        class Detector:
            name = "synthetic-sarif-finding"
            def detect(self, case, profile):
                return [{"description": "unsafe tainted input reaches SQL query", "component": "src/db.py"}]
        class FakeGateway:
            def __init__(self):
                self.payload = None
            def configured_roles(self):
                return ["explorer", "theorist", "skeptic", "synthesizer"]
            def run_roles(self, prompts, payload):
                self.payload = payload
                role = next(iter(prompts))
                if role in {"explorer", "theorist"}:
                    return {role: {"hypotheses": [], "experiments": [], "knowledge_gaps": []}}
                if role == "skeptic":
                    return {role: {"criticisms": [], "counter_hypotheses": [], "discriminating_experiments": [], "unknowns": []}}
                return {role: {"candidates": [], "experiments": [], "uncertainties": [], "next_actions": []}}
        from usiar.plugins import PluginRegistry
        with tempfile.TemporaryDirectory() as tmp:
            store = KnowledgeStore(Path(tmp) / "db.sqlite3")
            store.add({"pattern_id": "sql-pattern", "title": "Tainted SQL input", "mechanism": "unsafe tainted input reaches SQL query", "problem": "unsafe SQL input", "solution": "use parameterized statements"})
            plugins = PluginRegistry()
            plugins.plugins["usiar.detectors"].append(Detector())
            gateway = FakeGateway()
            case = ProblemCase(title="Unrelated report title")
            ResearchEngine(store, gateway=gateway, plugins=plugins).research(case)
            retrieved_ids = {item["pattern_id"] for item in gateway.payload["retrieved_patterns"]}
            self.assertIn("sql-pattern", retrieved_ids)


    def test_cancellation_is_observed_between_research_stages(self):
        from usiar.engine import ResearchCancelled

        class FakeGateway:
            def __init__(self):
                self.calls = []

            def configured_roles(self):
                return ["explorer", "theorist", "skeptic", "synthesizer"]

            def run_roles(self, prompts, payload):
                self.calls.append(tuple(prompts))
                return {
                    role: {"hypotheses": [], "experiments": [], "knowledge_gaps": []}
                    for role in prompts
                }

        with tempfile.TemporaryDirectory() as tmp:
            gateway = FakeGateway()
            progress = []
            engine = ResearchEngine(KnowledgeStore(Path(tmp) / "db.sqlite3"), gateway=gateway)
            case = ProblemCase(title="Cancellation boundary test")

            with self.assertRaises(ResearchCancelled):
                engine.research(
                    case,
                    cancel_check=lambda: bool(progress and progress[-1] == "discovery"),
                    progress_callback=progress.append,
                )

            self.assertEqual(
                progress,
                ["profiling", "detectors", "retrieval", "discovery"],
            )
            # The explorer/theorist stage completed, but the skeptic stage
            # was never started after cancellation became visible.
            self.assertEqual(gateway.calls, [("explorer", "theorist")])

    def test_progress_callback_records_all_stages_when_models_are_unconfigured(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict("os.environ", {}, clear=True):
            progress = []
            case = ProblemCase(title="Progress boundary test")
            report = ResearchEngine(KnowledgeStore(Path(tmp) / "db.sqlite3")).research(
                case,
                cancel_check=lambda: False,
                progress_callback=progress.append,
            )

            self.assertEqual(report.status, "needs_model_or_more_evidence")
            self.assertEqual(
                progress,
                [
                    "profiling", "detectors", "retrieval", "discovery",
                    "skeptical_review", "synthesis", "verification",
                    "knowledge_persistence", "completed",
                ],
            )


    def test_sandbox_cancellation_aborts_research_without_learning_candidate(self):
        from usiar.engine import ResearchCancelled
        from usiar.sandbox import SandboxResult

        class CandidateGateway:
            def configured_roles(self):
                return ["explorer", "theorist", "skeptic", "synthesizer"]

            def run_roles(self, prompts, payload):
                role = next(iter(prompts))
                if role in {"explorer", "theorist"}:
                    return {role: {"hypotheses": [], "experiments": [], "knowledge_gaps": []}}
                if role == "skeptic":
                    return {role: {"criticisms": [], "counter_hypotheses": [], "discriminating_experiments": [], "unknowns": []}}
                return {role: {"candidates": [{"summary": "cancelled patch", "mechanism": "test mechanism", "patch": "diff --git a/app.py b/app.py\\n--- a/app.py\\n+++ b/app.py\\n@@ -1 +1 @@\\n-old\\n+new\\n"}], "experiments": [], "uncertainties": [], "next_actions": []}}

        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            project.mkdir()
            store = KnowledgeStore(Path(tmp) / "db.sqlite3")
            result = SandboxResult(
                "cancelled", None, "", "", 0.2, ["pytest", "-q"],
                "cancelled on request", True,
            )
            case = ProblemCase(title="Cancel sandbox research", project_root=str(project))
            with patch("usiar.sandbox.DockerSandbox.run", return_value=result):
                with self.assertRaises(ResearchCancelled):
                    ResearchEngine(store, gateway=CandidateGateway()).research(
                        case,
                        verification_image="python:3.13-slim@sha256:" + "a" * 64,
                        verification_command=["pytest", "-q"],
                        cancel_check=lambda: False,
                    )
            self.assertEqual(store.search("test mechanism"), [])



    def test_provider_request_cancellation_is_translated_into_research_cancellation(self):
        from usiar.engine import ResearchCancelled
        from usiar.providers import ChatGateway, ProviderCancelled

        class CancellableGateway(ChatGateway):
            def __init__(self):
                super().__init__()
                self.received_cancel_check = None

            def configured_roles(self):
                return ["explorer", "theorist", "skeptic", "synthesizer"]

            def run_roles(self, prompts, payload, cancel_check=None):
                self.received_cancel_check = cancel_check
                raise ProviderCancelled("cancelled provider request")

        with tempfile.TemporaryDirectory() as tmp:
            gateway = CancellableGateway()
            case = ProblemCase(title="Cancellation during model request")
            engine = ResearchEngine(KnowledgeStore(Path(tmp) / "db.sqlite3"), gateway=gateway)

            with self.assertRaises(ResearchCancelled):
                engine.research(case, cancel_check=lambda: False)

            self.assertTrue(callable(gateway.received_cancel_check))


if __name__ == "__main__":
    unittest.main()
