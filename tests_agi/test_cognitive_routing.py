"""Tests pour le routage cognitif multi-modèles et la calibration d'effort par phase."""
from __future__ import annotations

from dataclasses import replace
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "application"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from agi_core.cognitive_routing import (  # noqa: E402
    COGNITIVE_PHASES,
    EFFORT_LEVELS,
    infer_cognitive_phase,
    resolve_cognitive_route,
)
from agi_core.llm_gateway import LLMGateway  # noqa: E402
from agi_core.mission_agent import AutonomousMissionAgent  # noqa: E402
from agi_core.mission_protocol import ARG_SCHEMAS, tool_response_schema, validate_args  # noqa: E402
from agi_core.runtime_policy import RuntimePolicy, model_options  # noqa: E402
from application.agent_registry import AGENTS, get_agent  # noqa: E402


REAL_OLLAMA_CATALOG = (
    {"name": "qwen3-vl:8b-instruct", "size": 5 * 1024**3},
    {"name": "qwen3-vl:8b", "size": 5 * 1024**3},
    {"name": "orcarouter/Qwen3.8-27B-Uncensored:latest", "size": 16 * 1024**3},
    {"name": "qwen3-coder:30b", "size": 17 * 1024**3},
    {"name": "deepseek-r1:32b", "size": 18 * 1024**3},
    {"name": "qwen3-vl:30b", "size": 18 * 1024**3},
    {"name": "qwen3-coder-next:q4_K_M", "size": 48 * 1024**3},
    {"name": "nomic-embed-text:latest", "size": 300 * 1024**2},
)


class CognitiveRoutingUnitTests(unittest.TestCase):
    def test_infer_all_four_phases_and_effort_levels(self) -> None:
        self.assertEqual(infer_cognitive_phase(task="Discover and read workspace files")[0], "research")
        self.assertEqual(infer_cognitive_phase(task="Design architecture and plan steps")[0], "reflection")
        self.assertEqual(infer_cognitive_phase(task="Audit and verify all unit tests with z3")[0], "test")
        self.assertEqual(infer_cognitive_phase(task="Fix bug and patch regression root cause")[0], "correction")

        self.assertEqual(infer_cognitive_phase(call_site="_review_completion"), ("reflection", "high"))
        self.assertEqual(infer_cognitive_phase(call_site="_propose_completion_audit"), ("test", "high"))
        self.assertEqual(infer_cognitive_phase(call_site="_recover_stagnation"), ("correction", "max"))

        for phase in COGNITIVE_PHASES:
            for effort in EFFORT_LEVELS:
                p, e = infer_cognitive_phase(explicit_phase=phase, explicit_effort=effort)
                self.assertEqual((p, e), (phase, effort))

    def test_effort_calibration_across_all_levels(self) -> None:
        low_res = resolve_cognitive_route("fixture:local", "research", "low")
        med_res = resolve_cognitive_route("fixture:local", "research", "medium")
        high_ref = resolve_cognitive_route("fixture:local", "reflection", "high")
        max_cor = resolve_cognitive_route("fixture:local", "correction", "max")
        test_high = resolve_cognitive_route("fixture:local", "test", "high")

        self.assertFalse(low_res.think)
        self.assertEqual(low_res.temperature, 0.15)
        self.assertLess(low_res.num_predict, med_res.num_predict)
        self.assertTrue(high_ref.think)
        self.assertGreater(high_ref.num_predict, med_res.num_predict)
        self.assertEqual(test_high.temperature, 0.0)
        self.assertTrue(max_cor.think)
        self.assertEqual(max_cor.temperature, 0.05)
        self.assertGreaterEqual(max_cor.num_predict, 8192)

    def test_offline_fallback_on_fixture_preserves_parent_model(self) -> None:
        route = resolve_cognitive_route("fixture:local", "reflection", "high", installed_models=())
        self.assertEqual(route.model, "fixture:local")
        self.assertEqual(route.route_source, "offline_parent_fallback")
        self.assertTrue(route.think)
        self.assertEqual(route.effort, "high")

    def test_real_catalog_differentiates_models_and_respects_ram_and_anti_confirmation(self) -> None:
        ram_30g = 30 * 1024**3

        # 1. Research low picks fast 8b instruct, never embedding model
        r_research = resolve_cognitive_route(
            "orcarouter/Qwen3.8-27B-Uncensored:latest",
            "research",
            "low",
            installed_models=REAL_OLLAMA_CATALOG,
            available_ram_bytes=ram_30g,
        )
        self.assertIn("8b", r_research.model)
        self.assertNotIn("embed", r_research.model)
        self.assertFalse(r_research.think)

        # 2. Reflection high picks deep reasoning model (deepseek-r1:32b)
        r_reflect = resolve_cognitive_route(
            "qwen3-vl:8b",
            "reflection",
            "high",
            installed_models=REAL_OLLAMA_CATALOG,
            available_ram_bytes=ram_30g,
        )
        self.assertEqual(r_reflect.model, "deepseek-r1:32b")
        self.assertTrue(r_reflect.think)

        # 3. Test high avoids parent_model to avoid self-confirmation bias
        r_test_diff = resolve_cognitive_route(
            "qwen3-coder:30b",
            "test",
            "high",
            installed_models=REAL_OLLAMA_CATALOG,
            avoid_model="qwen3-coder:30b",
            available_ram_bytes=ram_30g,
        )
        self.assertNotEqual(r_test_diff.model, "qwen3-coder:30b")
        self.assertIn(r_test_diff.model, {"deepseek-r1:32b", "orcarouter/Qwen3.8-27B-Uncensored:latest"})
        self.assertEqual(r_test_diff.temperature, 0.0)

        # 4. Correction max on 30 GiB RAM picks qwen3-coder:30b rather than ~48 GiB coder-next
        r_corr_30g = resolve_cognitive_route(
            "qwen3-vl:8b",
            "correction",
            "max",
            installed_models=REAL_OLLAMA_CATALOG,
            available_ram_bytes=ram_30g,
        )
        self.assertEqual(r_corr_30g.model, "qwen3-coder:30b")

        # 5. If 64 GiB RAM or coder-next already loaded, coder-next can be selected
        r_corr_loaded = resolve_cognitive_route(
            "qwen3-vl:8b",
            "correction",
            "max",
            installed_models=REAL_OLLAMA_CATALOG,
            loaded_models=("qwen3-coder-next:q4_K_M",),
            available_ram_bytes=ram_30g,
        )
        self.assertIn(r_corr_loaded.model, {"qwen3-coder:30b", "qwen3-coder-next:q4_K_M"})

    def test_runtime_policy_model_options_backwards_compat_and_effort(self) -> None:
        with patch.dict(os.environ, {"AURORA_MODEL_OPTIONS": "{}"}):
            self.assertEqual(model_options(), {})
            self.assertEqual(RuntimePolicy.model_options(), {})
            high_opts = RuntimePolicy.model_options(4096, effort="high", extra_options={"temperature": 0.0})
            self.assertEqual(high_opts["num_ctx"], 4096)
            self.assertEqual(high_opts["temperature"], 0.0)
            self.assertEqual(high_opts["num_predict"], 4096)

    def test_spawn_agent_protocol_schema_has_optional_cognitive_fields(self) -> None:
        props = ARG_SCHEMAS["spawn_agent"]["properties"]
        self.assertIn("phase", props)
        self.assertIn("effort", props)
        self.assertIn("model", props)
        self.assertEqual(ARG_SCHEMAS["spawn_agent"]["required"], ["checks"])
        validate_args("spawn_agent", {
            "task": "Verify output",
            "phase": "test",
            "effort": "high",
            "model": "qwen3-coder:30b",
            "checks": [{"kind": "file", "path": "out.txt"}],
        })
        schema = tool_response_schema(["Done"])
        spawn_branches = [b["properties"]["args"] for b in schema["oneOf"] if b["properties"]["tool"]["const"] == "spawn_agent"]
        self.assertEqual(len(spawn_branches), 2)
        for branch in spawn_branches:
            self.assertIn("phase", branch["properties"])
            self.assertIn("effort", branch["properties"])
            self.assertIn("model", branch["properties"])
            self.assertNotIn("phase", branch["required"])
            self.assertNotIn("effort", branch["required"])
            self.assertNotIn("model", branch["required"])

    def test_agent_registry_enriches_every_agent_with_cognitive_metadata(self) -> None:
        self.assertGreaterEqual(len(AGENTS), 90)
        for name, details in AGENTS.items():
            with self.subTest(agent=name):
                self.assertIn(details.get("cognitive_phase"), COGNITIVE_PHASES)
                self.assertIn(details.get("effort_level"), EFFORT_LEVELS)
                self.assertTrue(isinstance(details.get("preferred_model"), str) and details["preferred_model"])
        self.assertEqual(get_agent("code-fidelity-auditor")["cognitive_phase"], "test")
        self.assertEqual(get_agent("3d-quality-rescuer")["cognitive_phase"], "correction")
        self.assertEqual(get_agent("3d-quality-rescuer")["effort_level"], "max")
        self.assertEqual(get_agent("aurora-orchestrator")["cognitive_phase"], "reflection")
        self.assertEqual(get_agent("conversation-web-factchecker")["cognitive_phase"], "research")


class CognitiveRoutingAgentTests(unittest.IsolatedAsyncioTestCase):
    async def test_gateway_options_override_and_chat_chunks_compat(self) -> None:
        gw = LLMGateway("http://127.0.0.1:11434")
        captured = []

        async def fake_chat_chunks(messages, model=None, *, session=None, on_metrics=None, response_format=None, thinking=None, options_override=None):
            captured.append((model, thinking, options_override))
            yield "ok"

        with patch.object(gw, "chat_chunks", fake_chat_chunks):
            out = await gw.generate("sys", "usr", "qwen3-coder:30b", thinking=True, options_override={"temperature": 0.05})
        self.assertEqual(out, "ok")
        self.assertEqual(captured, [("qwen3-coder:30b", True, {"temperature": 0.05})])

    async def test_spawn_agent_routes_subagent_with_real_catalog_and_explicit_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir, \
             patch.dict(os.environ, {"AURORA_DATA_DIR": str(Path(tmp_dir) / "runtime")}):
            root = Path(tmp_dir)
            (root / "out.txt").write_text("verified", encoding="utf-8")
            parent = AutonomousMissionAgent("mis_cog", "Orchestrate", str(root), "orcarouter/Qwen3.8-27B-Uncensored:latest")
            parent.policy = replace(parent.policy, request_audit=False)
            parent._emit = AsyncMock()
            parent._plan({"steps": ["Delegate"], "criteria": ["Output exists"]})

            seen_children = []

            async def fake_child_run(child, *, worker=False):
                seen_children.append((child.agent_name, child.model, child.cognitive_phase, child.effort_level, child.route_source))
                child.state["status"] = "completed"
                child.state["executed_tools"] = ["read_file"]
                return "Done"

            catalog_names = [m["name"] for m in REAL_OLLAMA_CATALOG]
            # Le choix dépend de la RAM totale de l'hôte : on fixe celle du poste de référence (30,5 Go), sinon
            # une machine de CI à 16 Go écarte le modèle de 17 Go et le test mesure la machine, pas le routage.
            import psutil
            poste = psutil.virtual_memory()._replace(total=int(30.5 * 1024**3))
            with patch.object(parent.gateway, "get_available_models", AsyncMock(return_value=catalog_names)), \
                 patch.object(AutonomousMissionAgent, "run", fake_child_run), \
                 patch("psutil.virtual_memory", return_value=poste):
                res1 = await parent._execute(
                    "spawn_agent",
                    {
                        "task": "Inspect files quickly",
                        "phase": "research",
                        "effort": "low",
                        "checks": [{"kind": "file", "path": "out.txt", "criterion": "Output exists"}],
                    },
                )
                res2 = await parent._execute(
                    "spawn_agent",
                    {
                        "task": "Audit output integrity",
                        "agent": "code-fidelity-auditor",
                        "checks": [{"kind": "file", "path": "out.txt", "criterion": "Output exists"}],
                    },
                )
                res3 = await parent._execute(
                    "spawn_agent",
                    {
                        "task": "Explicit model task",
                        "model": "deepseek-r1:32b",
                        "phase": "reflection",
                        "effort": "max",
                        "checks": [{"kind": "file", "path": "out.txt", "criterion": "Output exists"}],
                    },
                )

            self.assertTrue(res1["passed"] and res2["passed"] and res3["passed"])
            self.assertEqual(seen_children[0][2], "research")
            self.assertEqual(seen_children[0][3], "low")
            self.assertIn("8b", seen_children[0][1])

            self.assertEqual(seen_children[1][0], "code-fidelity-auditor")
            self.assertEqual(seen_children[1][2], "test")
            self.assertEqual(seen_children[1][1], "qwen3-coder:30b")

            self.assertEqual(seen_children[2][1], "deepseek-r1:32b")
            self.assertEqual(seen_children[2][3], "max")
            self.assertEqual(seen_children[2][4], "requested")

    async def test_legacy_mocks_for_chat_chunks_and_generate_do_not_regress(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir, \
             patch.dict(os.environ, {"AURORA_DATA_DIR": str(Path(tmp_dir) / "runtime")}):
            root = Path(tmp_dir)
            (root / "out.txt").write_text("42", encoding="utf-8")
            agent = AutonomousMissionAgent("mis_legacy", "Write out.txt", str(root), "orcarouter/Qwen3.8-27B-Uncensored:latest")
            agent._emit = AsyncMock()
            agent._review_completion = AsyncMock(return_value={"approved": True, "unmet": [], "reason": "ok", "issues": []})

            # Legacy stub without **kwargs for gateway.generate (only 3 positional args + response_format)
            async def legacy_generate(system, user, model, response_format=None):
                return json.dumps({
                    "tool": "verify",
                    "args": {"checks": [{"kind": "text", "path": "out.txt", "equals": "42", "criterion": "File saved"}]},
                })

            replies = iter([
                {"tool": "set_plan", "args": {"steps": ["Verify"], "criteria": ["File saved"]}},
                {"tool": "verify", "args": {"checks": [{"kind": "text", "path": "out.txt", "equals": "42", "criterion": "File saved"}]}},
                {"tool": "finish", "args": {"message": "Verified"}},
                {"tool": "finish", "args": {"message": "Verified"}},
            ])

            async def legacy_chat_chunks(messages):
                yield json.dumps(next(replies))

            catalog_names = [m["name"] for m in REAL_OLLAMA_CATALOG]
            with patch.object(agent.gateway, "get_available_models", AsyncMock(return_value=catalog_names)), \
                 patch.object(agent, "_chat_chunks", legacy_chat_chunks), \
                 patch.object(agent.gateway, "generate", legacy_generate):
                res = await agent.run()
            self.assertEqual(res, "Verified")
            audit_starts = [c.args[1] for c in agent._emit.call_args_list if c.args[0] == "request_audit_start"]
            self.assertEqual(len(audit_starts), 1)
            self.assertEqual(audit_starts[0]["cognitive_phase"], "test")
            self.assertNotEqual(audit_starts[0]["model"], agent.model)

    async def test_review_completion_and_stagnation_recovery_use_differentiated_routes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir, \
             patch.dict(os.environ, {"AURORA_DATA_DIR": str(Path(tmp_dir) / "runtime")}):
            root = Path(tmp_dir)
            (root / "out.txt").write_text("42", encoding="utf-8")
            agent = AutonomousMissionAgent("mis_phases", "Write out.txt", str(root), "qwen3-vl:8b")
            agent._emit = AsyncMock()
            agent._plan({"steps": ["Write and verify"], "criteria": ["File saved"]})
            agent.state["evidence"] = [{"id": "ev_1", "tool": "read_file", "ok": False, "result": {"error": "File missing"}}]

            calls = []

            async def fake_generate(system, user, model, *, response_format=None, thinking=None, options_override=None):
                calls.append((model, thinking, options_override))
                if "Review whether the proposed completion" in system:
                    return json.dumps({"approved": True, "unmet": [], "reason": "ok", "issues": []})
                return json.dumps({
                    "request_quote": "Write out.txt",
                    "evidence_ids": ["ev_1"],
                    "hypothesis": "Need to read out.txt",
                    "expected_observation": "File exists",
                    "next_action": {"tool": "read_file", "args": {"path": "out.txt"}},
                })

            catalog_names = [m["name"] for m in REAL_OLLAMA_CATALOG]
            with patch.object(agent.gateway, "get_available_models", AsyncMock(return_value=catalog_names)), \
                 patch.object(agent.gateway, "generate", fake_generate):
                verdict = await agent._review_completion("Done")
                recovery = await agent._recover_stagnation([])

            self.assertTrue(verdict["approved"])
            self.assertEqual(calls[0][0], "deepseek-r1:32b")
            self.assertTrue(calls[0][1])

            self.assertEqual(recovery["cognitive_phase"], "correction")
            self.assertEqual(recovery["effort"], "max")
            self.assertEqual(recovery["model"], "qwen3-coder:30b")
            self.assertEqual(calls[1][0], "qwen3-coder:30b")
            self.assertTrue(calls[1][1])


if __name__ == "__main__":
    unittest.main()
