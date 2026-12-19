"""Caller attribution and fail-open metadata on existing business transports."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock


SCRIPT_DIR = Path(__file__).resolve().parents[1] / "skills/ai-shifu-course-creator/scripts"
sys.path.insert(0, str(SCRIPT_DIR))
if "dotenv" not in sys.modules:
    dotenv = types.ModuleType("dotenv")
    dotenv.load_dotenv = lambda **_kwargs: None
    dotenv.set_key = lambda *_args, **_kwargs: None
    dotenv.dotenv_values = lambda *_args, **_kwargs: {}
    sys.modules["dotenv"] = dotenv
spec = importlib.util.spec_from_file_location("course_usage_cli", SCRIPT_DIR / "shifu-cli.py")
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)
import skill_update_check as update_checks

EXPECTED_METADATA = {
    "X-AI-Shifu-Skill": "ai-shifu-course-creator",
    "X-AI-Shifu-Skill-Version": "2.0.0",
    "X-AI-Shifu-Caller-Agent": "codex",
    "X-AI-Shifu-Caller-Agent-Name": "Codex",
}
INSTINCT_RUNTIME_MARKERS = (
    "INSTINCT_OUTER_TOOL_USE_ID",
    "INSTINCT_OUTER_TOOL_USE_STARTED_AT",
    "INSTINCT_OUTER_TOOL_USE_TIMEOUT_SECONDS",
)
ADDITIONAL_CLI_RUNTIME_MARKERS = (
    ("QWEN_CODE", "qwen-code", "Qwen Code"),
    ("ROO_ACTIVE", "roo-code", "Roo Code"),
    ("ROO_CLI_RUNTIME", "roo-code", "Roo Code"),
    ("CLINE_WRAPPER_PATH", "cline", "Cline"),
    ("MUSE_RELEASE_INFO", "muse-code", "Muse Code"),
    ("COPILOT_CLI", "github-copilot", "GitHub Copilot CLI"),
    ("COPILOT_AGENT_SESSION_ID", "github-copilot", "GitHub Copilot CLI"),
    ("GEMINI_WORKSPACE_DIR", "gemini-tasks", "Tasks in Gemini"),
    ("TELEAGENT_CLIENT", "teleagent", "TeleAgent"),
)


class CallerDetectionTests(unittest.TestCase):
    def test_cli_generates_every_fixed_display_name_with_the_bundled_version(self):
        names = {
            "codex": "Codex",
            "crush": "Crush",
            "hermes-agent": "Hermes Agent",
            "kilo-code": "Kilo Code",
            "trae": "TRAE",
            "vtcode": "VT Code",
            "claude-code": "Claude Code",
            "cursor-cli": "Cursor CLI",
            "cursor": "Cursor",
            "openclaw": "OpenClaw",
            "workbuddy": "WorkBuddy",
            "qwenwork": "QwenWork",
            "grok-bot": "Grok Bot",
            "cue": "Cue",
            "muse": "Muse",
            "manus": "Manus",
            "doubao-work": "Doubao Work",
            "kimi": "Kimi Code",
            "grok-build": "Grok Build",
            "qwen-code": "Qwen Code",
            "gemini-cli": "Gemini CLI",
            "roo-code": "Roo Code",
            "cline": "Cline",
            "antigravity": "Antigravity",
            "augment-cli": "Augment CLI",
            "opencode": "opencode",
            "goose": "Goose",
            "junie": "Junie",
            "pi": "Pi",
            "muse-code": "Muse Code",
            "cowork": "Claude Cowork",
            "kiro": "Kiro",
            "github-copilot": "GitHub Copilot CLI",
            "replit": "Replit",
            "bolt": "Bolt",
            "rork": "Rork",
            "devin": "Devin",
            "instinct": "Instinct",
            "lingguang": "Lingguang",
            "deepseek-harness": "DeepSeek Harness",
            "today": "Today",
            "gemini-tasks": "Tasks in Gemini",
            "teleagent": "TeleAgent",
            "zed": "Zed",
            "hi": "hi",
            "sandbase-harness": "SandBase Harness",
            "unknown": "Unknown Agent",
        }
        self.assertEqual(set(names), set(cli.AGENT_DISPLAY_NAMES) | {"unknown"})
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(cli, "_client_version", return_value="3.12.45"):
            for family, name in names.items():
                with self.subTest(family=family):
                    self.assertEqual(cli._skill_usage_metadata(family), {
                        "X-AI-Shifu-Skill": "ai-shifu-course-creator",
                        "X-AI-Shifu-Skill-Version": "3.12.45",
                        "X-AI-Shifu-Caller-Agent": family,
                        "X-AI-Shifu-Caller-Agent-Name": name,
                    })
            self.assertEqual(cli._skill_usage_metadata("unverified-agent"), {})

    def test_cli_accepts_only_declared_or_runtime_evidence(self):
        for agent_id in cli.AGENT_DISPLAY_NAMES:
            self.assertEqual(cli._detect_caller_agent({"AI_AGENT": agent_id}), agent_id)
        for env in (
            {}, {"AI_AGENT": "unregistered", "CODEX_THREAD_ID": "1"},
            {"GOOSE_PROVIDER": "synthetic-provider"}, {"CURSOR_TRACE_ID": "synthetic"},
            {"COPILOT_GITHUB_TOKEN": "synthetic-secret"}, {"PATH": "/opt/.pi/agent/bin"},
            {"EXEC_FROM_CONTEXT": "synthetic-context"},
            {"REPLIT_SESSION": "synthetic"}, {"BOLT_ENV": "synthetic"},
            {"BOLT_ORIGIN": "synthetic"}, {"BOLT_SERVER_URL": "synthetic"},
            {"RORK_API_URL": "synthetic"},
        ):
            self.assertEqual(cli._detect_caller_agent(env), "unknown")
        self.assertEqual(cli._detect_caller_agent({"AI_AGENT": " CLAUDE_CODE "}), "claude-code")

    def test_nonempty_runtime_policy_and_removed_hints_replace_presence_only(self):
        self.assertEqual(cli._detect_caller_agent({"CODEX_THREAD_ID": ""}), "unknown")
        for value in ("0", "false", " ", "sensitive-session-secret"):
            self.assertEqual(cli._detect_caller_agent({"CODEX_THREAD_ID": value}), "codex")
        self.assertEqual(cli._detect_caller_agent(dict.fromkeys((
            "CODEX_SESSION_ID", "CLAUDE_CODE_CHILD_SESSION", "WORKBUDDY_CONFIG_DIR",
            "QODERWORK_IS_CN", "QODERWORK_SOURCE_CHAT_ID", "MUSE_AGENT", "DOUBAO_AGENT",
        ), "synthetic")), "unknown")

    def test_ordered_runtime_matches_replace_independent_conflict_fallback(self):
        self.assertEqual(cli._detect_caller_agent({"CODEX_THREAD_ID": "1", "CLAUDECODE": "1"}), "codex")
        self.assertEqual(cli._detect_caller_agent({"SAND_AGENT": "1", "CURSOR_AGENT": "1"}), "grok-bot")
        self.assertEqual(cli._detect_caller_agent({
            "SAND_AGENT": "1", "CURSOR_AGENT": "1", "HERMES_SESSION_ID": "1",
        }), "hermes-agent")

    def test_additional_cli_markers_require_complete_names_and_nonempty_values(self):
        for marker, family, _name in ADDITIONAL_CLI_RUNTIME_MARKERS:
            with self.subTest(marker=marker):
                self.assertEqual(cli._detect_caller_agent({marker: ""}), "unknown")
                self.assertEqual(cli._detect_caller_agent({f"{marker}_CONFIG": "1"}), "unknown")
                for value in ("0", "false", " ", "private-cli-session\r\nInjected: value"):
                    with self.subTest(value=value):
                        self.assertEqual(cli._detect_caller_agent({marker: value}), family)
                self.assertEqual(cli._detect_caller_agent({
                    "AI_AGENT": "unregistered", "AGENT": "codex", marker: "1",
                }), "unknown")

    def test_additional_cli_markers_preserve_runtime_priority(self):
        cases = (
            ({"GROK_PLUGIN_ROOT": "1", "QWEN_CODE": "1"}, "grok-build"),
            ({"QWEN_CODE": "1", "GEMINI_CLI": "1"}, "qwen-code"),
            ({"GEMINI_CLI": "1", "ROO_ACTIVE": "1"}, "gemini-cli"),
            ({"ROO_ACTIVE": "1", "CLINE_ACTIVE": "1"}, "roo-code"),
            ({"ROO_CLI_RUNTIME": "1", "CLINE_WRAPPER_PATH": "1"}, "roo-code"),
            ({"CLINE_WRAPPER_PATH": "1", "CODEX_THREAD_ID": "1"}, "cline"),
            ({"JARVIS_IS_ASSIGNED": "1", "MUSE_RELEASE_INFO": "1"}, "muse"),
            ({"MUSE_RELEASE_INFO": "1", "CLAUDECODE": "1"}, "muse-code"),
            ({"GEMINI_CLI": "1", "GEMINI_WORKSPACE_DIR": "1"}, "gemini-cli"),
            ({"CODEX_THREAD_ID": "1", "TELEAGENT_CLIENT": "1"}, "codex"),
            ({"GEMINI_WORKSPACE_DIR": "1", "TELEAGENT_CLIENT": "1"}, "gemini-tasks"),
            ({"CODEX_THREAD_ID": "1", "COPILOT_CLI": "1"}, "codex"),
            ({"CURSOR_AGENT": "1", "COPILOT_AGENT_SESSION_ID": "1"}, "cursor-cli"),
            ({"COPILOT_CLI": "1", "AGENT_CONTEXT_OUT": "1"}, "github-copilot"),
            ({"COPILOT_AGENT_SESSION_ID": "1", "COPILOT_MODEL": "hint"}, "github-copilot"),
        )
        for environment, expected in cases:
            with self.subTest(environment=environment):
                self.assertEqual(cli._detect_caller_agent(environment), expected)

    def test_versioned_declarations_resolve_known_names_and_block_fallback(self):
        for key, declaration, expected in (
            ("AI_AGENT", " \tQWEN-CODE@1.2.3+private-build\r\n", "qwen-code"),
            ("AGENT", "ROO-CODE@nightly", "roo-code"),
            ("AI_AGENT", "codex_cli@0.10.0", "codex"),
            ("AGENT", "claude-code_2-1-205_agent", "claude-code"),
            ("AI_AGENT", "CLAUDE-CODE_2-1-205_HARNESS", "claude-code"),
        ):
            with self.subTest(key=key, declaration=declaration):
                self.assertEqual(cli._detect_caller_agent({
                    key: declaration, "QWEN_CODE": "1", "CURSOR_AGENT": "1",
                }), expected)
        for declaration in (
            "qwen-code@", "roo-code@v1 trailing", "unregistered@1.0",
            "claude_code_2-1-205_agent", "claude-code_2-1-205_console",
            "qwen-code@private\nInjected: value",
        ):
            with self.subTest(declaration=declaration):
                self.assertEqual(cli._detect_caller_agent({
                    "AI_AGENT": declaration, "AGENT": "codex@0.10.0", "QWEN_CODE": "1",
                }), "unknown")

    def test_cue_devin_and_lingguang_runtime_markers_use_nonempty_values(self):
        for marker, family in (
            ("MANUS_OPERATOR_PLATFORM", "cue"),
            ("DEVIN_DIR", "devin"),
            ("DEVIN_DISABLE_HISTEXPAND", "devin"),
            ("EXEC_FROM", "lingguang"),
        ):
            with self.subTest(marker=marker):
                self.assertEqual(cli._detect_caller_agent({marker: ""}), "unknown")
                for value in ("0", "false", " ", "/synthetic/private-session/agent-data"):
                    with self.subTest(value=value):
                        self.assertEqual(cli._detect_caller_agent({marker: value}), family)
                        self.assertEqual(cli._detect_caller_agent({
                            "AI_AGENT": "unregistered", marker: value,
                        }), "unknown")

    def test_cue_and_devin_preserve_declaration_and_runtime_priority(self):
        cases = (
            ({"AI_AGENT": "codex", "MANUS_OPERATOR_PLATFORM": "1"}, "codex"),
            ({"MANUS_OPERATOR_PLATFORM": "1", "MANUS_ADDON_RUNTIME_SPEC_PATH": "1"}, "cue"),
            ({"MANUS_OPERATOR_PLATFORM": "1", "CODEX_THREAD_ID": "1"}, "cue"),
            ({"HERMES_AGENT": "1", "MANUS_OPERATOR_PLATFORM": "1"}, "hermes-agent"),
        )
        for marker in ("DEVIN_DIR", "DEVIN_DISABLE_HISTEXPAND"):
            cases += (
                ({marker: "1", "CODEX_THREAD_ID": "1"}, "codex"),
                ({marker: "1", "OPENCLAW_SHELL": "1"}, "openclaw"),
                ({marker: "1", "PATH": "/opt/.pi/agent/bin", "COPILOT_MODEL": "synthetic",
                  "CURSOR_TRACE_ID": "synthetic"}, "devin"),
            )
        for environment, expected in cases:
            with self.subTest(environment=environment):
                self.assertEqual(cli._detect_caller_agent(environment), expected)

    def test_instinct_markers_preserve_nonempty_values_and_nested_agent_priority(self):
        for marker in INSTINCT_RUNTIME_MARKERS:
            with self.subTest(marker=marker):
                self.assertEqual(cli._detect_caller_agent({marker: ""}), "unknown")
                for value in ("0", "false", " ", "private-instinct-call"):
                    with self.subTest(value=value):
                        self.assertEqual(cli._detect_caller_agent({marker: value}), "instinct")
                for nested, expected in (
                    ({"AI_AGENT": "codex"}, "codex"),
                    ({"AI_AGENT": "unregistered"}, "unknown"),
                    ({"CODEX_THREAD_ID": "private-session"}, "codex"),
                    ({"CLAUDECODE": "1"}, "claude-code"),
                    ({"OPENCLAW_SHELL": "1"}, "openclaw"),
                    ({"DEVIN_DIR": "/synthetic/devin"}, "devin"),
                ):
                    with self.subTest(nested=nested):
                        self.assertEqual(cli._detect_caller_agent({marker: "1", **nested}), expected)
        self.assertEqual(cli._detect_caller_agent({
            "INSTINCT_OUTER_TOOL_USE_ATTEMPT": "synthetic-attempt",
        }), "unknown")

    def test_lingguang_preserves_declaration_and_runtime_priority(self):
        cases = (
            ({"AI_AGENT": "codex"}, "codex"),
            ({"AI_AGENT": "unregistered"}, "unknown"),
            ({"AGENT": "claude_code"}, "claude-code"),
            ({"AGENT": "unregistered"}, "unknown"),
            ({"AI_AGENT": " LINGGUANG ", "CODEX_THREAD_ID": "1"}, "lingguang"),
            ({"CODEX_THREAD_ID": "1"}, "codex"),
            ({"CLAUDECODE": "1"}, "claude-code"),
            ({"OPENCLAW_SHELL": "1"}, "openclaw"),
            ({"DEVIN_DIR": "/synthetic/devin"}, "devin"),
            *(({marker: "1"}, "instinct") for marker in INSTINCT_RUNTIME_MARKERS),
        )
        for environment, expected in cases:
            with self.subTest(environment=environment):
                self.assertEqual(cli._detect_caller_agent({"EXEC_FROM": "1", **environment}), expected)


class AutomaticUpdateMetadataTests(unittest.TestCase):
    def test_update_worker_excludes_business_authentication_and_usage_headers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill_md = root / "SKILL.md"
            skill_md.write_text(
                "---\nname: ai-shifu-course-creator\nversion: 1.0.0\n---\n",
                encoding="utf-8",
            )
            release = {
                "tag_name": "v9.0.0", "draft": False, "prerelease": False,
                "body": "Update notes", "published_at": "2026-10-21T00:00:00Z",
                "html_url": "https://github.com/ai-shifu/skills/releases/tag/v9.0.0",
            }
            update_response = types.SimpleNamespace(
                status_code=200, url=update_checks.MANIFEST_URL, headers={},
                iter_content=lambda **_kwargs: iter([json.dumps(release).encode("utf-8")]),
                close=mock.Mock(),
            )
            business_response = mock.Mock(ok=True)
            business_response.json.return_value = {"code": 0, "data": {"value": 7}}
            requests = []

            def get(url, **kwargs):
                requests.append((url, kwargs["headers"]))
                return update_response if url == update_checks.MANIFEST_URL else business_response

            # Run the real worker and scheduler in-process so every outgoing
            # request is intercepted; worker timeout behavior has separate tests.
            automatic = cli.automatic_check_for_update

            def lookup(directory):
                return automatic(
                    directory, skill_md=skill_md, run_check=update_checks._automatic_check_worker,
                )

            def business(_args):
                result = cli.api("https://platform.example", "business-token", "get", "/shifus")
                print(json.dumps(result))

            with (
                mock.patch.dict(os.environ, {
                    "AI_SHIFU_CONFIG_DIR": str(root / "configuration"),
                    "CODEX_THREAD_ID": "private-session", "SHIFU_TOKEN": "private-env-token",
                }, clear=True),
                mock.patch.object(cli, "automatic_check_for_update", side_effect=lookup),
                mock.patch.object(update_checks.requests, "get", side_effect=get),
                mock.patch.object(cli, "load_env"),
                mock.patch.object(cli, "profile_store"),
                mock.patch.object(cli, "resolve_context", return_value=types.SimpleNamespace(
                    base_url="https://platform.example", name="saved",
                )),
                mock.patch.object(cli, "_client_version", return_value="2.0.0"),
                mock.patch.object(cli, "_USAGE_METADATA_HEADERS", {"stale-header": "old"}),
                mock.patch.object(cli, "cmd_list", side_effect=business),
                mock.patch.object(sys, "argv", ["shifu-cli.py", "list"]),
                contextlib.redirect_stdout(io.StringIO()) as output,
                contextlib.redirect_stderr(io.StringIO()) as errors,
            ):
                cli.main()
            self.assertEqual(json.loads(output.getvalue()), {"value": 7})
            self.assertIn(release["html_url"], errors.getvalue())
            self.assertEqual(len(requests), 2)
            self.assertEqual(requests[0], (
                update_checks.MANIFEST_URL, {"Accept": "application/vnd.github+json"},
            ))
            business_headers = requests[1][1]
            self.assertEqual(business_headers["Cookie"], "token=business-token")
            self.assertEqual({
                key: value for key, value in business_headers.items()
                if key.startswith("X-AI-Shifu-")
            }, EXPECTED_METADATA)
            self.assertNotIn("stale-header", business_headers)
            update_response.close.assert_called_once()


class UsageTransportTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, {"CODEX_THREAD_ID": "private-session"}, clear=True))
        self.enterContext(mock.patch.object(cli, "load_env"))
        self.enterContext(mock.patch.object(cli, "_maybe_check_for_updates"))
        self.enterContext(mock.patch.object(cli, "profile_store", return_value=mock.Mock()))
        self.context = types.SimpleNamespace(base_url="https://service.example", name="saved")
        self.enterContext(mock.patch.object(cli, "resolve_context", return_value=self.context))
        self.enterContext(mock.patch.object(cli, "validate_course_binding"))
        self.enterContext(mock.patch.object(cli, "resolve_auth", return_value=(self.context.base_url, "auth-token")))
        self.version = self.enterContext(mock.patch.object(cli, "_client_version", return_value="2.0.0"))
        self.response = mock.Mock(ok=True, status_code=200, content=b"{}", text="{}")
        self.response.json.return_value = {"code": 0, "data": {"items": [], "total": 0}}
        self.get = self.enterContext(mock.patch.object(cli.requests, "get", return_value=self.response))
        self.post = self.enterContext(mock.patch.object(cli.requests, "post", return_value=self.response))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def run_cli(self, *arguments):
        with mock.patch.object(sys, "argv", ["shifu-cli.py", *arguments]):
            cli.main()

    def all_business_transports(self, _args):
        origin, token = self.context.base_url, "auth-token"
        expected_data = self.response.json.return_value["data"]
        self.assertEqual(cli.api(origin, token, "get", "/shifus"), expected_data)
        self.assertEqual(cli.api_safe(origin, token, "get", "/shifus"), expected_data)
        self.assertEqual(cli.api_conflict_aware(origin, token, "post", "/lesson/mdflow"), ("ok", expected_data))
        self.assertEqual(cli.api_upload(origin, token, "image.png", b"image", "image/png"), expected_data)
        self.assertEqual(cli.api_analytics(origin, token, {"table": "orders"}), (True, self.response.json.return_value))
        self.assertEqual(cli.api_credit_detail(origin, token, {"shifu_bid": "course"}), (True, self.response.json.return_value))
        cli.cmd_export(types.SimpleNamespace(shifu_bid="course", output=None))
        session = mock.Mock()
        session.get.return_value = self.response
        session.post.return_value = self.response
        cli.api_safe(origin, token, "get", "/shifus", session=session)
        cli.api_analytics(origin, token, {"table": "orders"}, session=session)
        self.session_calls = session.mock_calls

    def captured_requests(self):
        calls = self.get.call_args_list + self.post.call_args_list
        calls += [call for call in getattr(self, "session_calls", []) if "headers" in call.kwargs]
        return calls

    def assert_usage_headers(self, expected):
        calls = self.captured_requests()
        self.assertEqual(len(calls), 9)
        for call in calls:
            headers = call.kwargs["headers"]
            metadata = {key: value for key, value in headers.items() if key.startswith("X-AI-Shifu-")}
            self.assertEqual(metadata, expected)
            self.assertNotIn("User-Agent", headers)
            self.assertNotIn("private-session", json.dumps(headers))
            if "/creator-analytics/" in call.args[0]:
                self.assertEqual(headers["Authorization"], "Bearer auth-token")
                self.assertEqual(headers["Token"], "auth-token")
            else:
                self.assertEqual(headers["Cookie"], "token=auth-token")
            if "/upfile" in call.args[0] or "/export" in call.args[0]:
                self.assertNotIn("Content-Type", headers)
            else:
                self.assertEqual(headers["Content-Type"], "application/json")

    def test_all_business_transports_preserve_auth_and_add_same_metadata(self):
        with mock.patch.object(cli, "cmd_list", side_effect=self.all_business_transports):
            self.run_cli("list")
        self.assert_usage_headers(EXPECTED_METADATA)
        self.assertEqual(cli._USAGE_METADATA_HEADERS, {})

    def test_display_names_follow_ordered_detection_on_all_business_transports(self):
        cases = (
            ({"CODEX_THREAD_ID": "1", "CODEX_CI": "1"}, "codex", "Codex"),
            ({"CLAUDECODE": "1", "CLAUDE_CODE": "1"}, "claude-code", "Claude Code"),
            ({"CURSOR_AGENT": "1"}, "cursor-cli", "Cursor CLI"),
            ({"HERMES_AGENT": "1"}, "hermes-agent", "Hermes Agent"),
            ({"OPENCLAW_SHELL": "1"}, "openclaw", "OpenClaw"),
            ({"WORKBUDDY_APPLICATION_NAME": "arbitrary"}, "workbuddy", "WorkBuddy"),
            ({"QODER_WORK_INTEGRATION_PRODUCT": "arbitrary"}, "qwenwork", "QwenWork"),
            ({"SAND_AGENT": "0", "CURSOR_AGENT": "1"}, "grok-bot", "Grok Bot"),
            ({}, "unknown", "Unknown Agent"),
            ({"CODEX_THREAD_ID": "1", "CLAUDECODE": "1"}, "codex", "Codex"),
            ({"SAND_AGENT": "1", "CURSOR_AGENT": "1", "HERMES_AGENT": "1"}, "hermes-agent", "Hermes Agent"),
            ({"AI_AGENT": "unknown-declaration", "CODEX_THREAD_ID": "1"}, "unknown", "Unknown Agent"),
            ({"COPILOT_MODEL": "synthetic-model"}, "unknown", "Unknown Agent"),
            ({"AI_AGENT": " GITHUB-COPILOT "}, "github-copilot", "GitHub Copilot CLI"),
            ({"CODEX_THREAD_ID": ""}, "unknown", "Unknown Agent"),
            ({"VTCODE": "0"}, "vtcode", "VT Code"),
            ({"MANUS_LONG_DESKTOP_WORKER": "false"}, "cue", "Cue"),
            ({"MANUS_OPERATOR_PLATFORM": "/synthetic/private-session/cue"}, "cue", "Cue"),
            ({"DEVIN_DIR": "/synthetic/private-session/devin"}, "devin", "Devin"),
            ({"DEVIN_DISABLE_HISTEXPAND": "false"}, "devin", "Devin"),
            ({"EXEC_FROM": "private-lingguang-source\r\nInjected: value"}, "lingguang", "Lingguang"),
            ({"EXEC_FROM": ""}, "unknown", "Unknown Agent"),
            ({"EXEC_FROM_CONTEXT": "private-lingguang-context"}, "unknown", "Unknown Agent"),
        )
        for environment, family, name in cases:
            with self.subTest(family=family, name=name):
                os.environ.clear()
                os.environ.update(environment)
                self.get.reset_mock()
                self.post.reset_mock()
                with mock.patch.object(cli, "cmd_list", side_effect=self.all_business_transports):
                    self.run_cli("list")
                self.assert_usage_headers({
                    **EXPECTED_METADATA,
                    "X-AI-Shifu-Caller-Agent": family,
                    "X-AI-Shifu-Caller-Agent-Name": name,
                })
                captured = repr(self.captured_requests())
                self.assertNotIn("private-lingguang", captured)
                self.assertNotIn("EXEC_FROM", captured)
                self.assertEqual(cli._USAGE_METADATA_HEADERS, {})

    def test_instinct_attribution_is_bounded_on_all_business_transports(self):
        cases = [
            ({marker: f"private-instinct-{marker}\r\nInjected: value"}, "instinct", "Instinct")
            for marker in INSTINCT_RUNTIME_MARKERS
        ]
        cases.extend((
            (dict.fromkeys(INSTINCT_RUNTIME_MARKERS, ""), "unknown", "Unknown Agent"),
            ({"INSTINCT_OUTER_TOOL_USE_ATTEMPT": "private-instinct-attempt"}, "unknown", "Unknown Agent"),
            ({"INSTINCT_OUTER_TOOL_USE_ID": "private-instinct-call", "CODEX_THREAD_ID": "private-session"}, "codex", "Codex"),
        ))
        for environment, family, name in cases:
            with self.subTest(environment=environment):
                os.environ.clear()
                os.environ.update(environment)
                self.get.reset_mock()
                self.post.reset_mock()
                with mock.patch.object(cli, "cmd_list", side_effect=self.all_business_transports):
                    self.run_cli("list")
                self.assert_usage_headers({
                    **EXPECTED_METADATA,
                    "X-AI-Shifu-Caller-Agent": family,
                    "X-AI-Shifu-Caller-Agent-Name": name,
                })
                captured = repr(self.captured_requests())
                self.assertNotIn("private-instinct", captured)
                for marker in environment:
                    self.assertNotIn(marker, captured)
                self.assertEqual(cli._USAGE_METADATA_HEADERS, {})

    def test_deepseek_attribution_is_bounded_on_all_business_transports(self):
        private_value = "private-deepseek-session\r\nInjected: value"
        configuration = dict.fromkeys((
            "DSH_HOME", "DSH_SESSION_ID", "DSH_PROFILE", "DSH_PROFILE_DIR",
            "DSH_DEPLOYMENT_REGION",
        ), private_value)
        cases = [
            ({"DSH_SHELL": value}, "deepseek-harness", "DeepSeek Harness")
            for value in ("0", "false", " ", private_value)
        ]
        cases.extend((
            (configuration, "unknown", "Unknown Agent"),
            ({"DSH_SHELL": "", **configuration}, "unknown", "Unknown Agent"),
            ({"AI_AGENT": " DEEPSEEK-HARNESS "}, "deepseek-harness", "DeepSeek Harness"),
        ))
        for nested, family, name in (
            ({"AI_AGENT": "codex"}, "codex", "Codex"),
            ({"AI_AGENT": "unregistered"}, "unknown", "Unknown Agent"),
            ({"CODEX_THREAD_ID": "private-session"}, "codex", "Codex"),
            ({"DEVIN_DIR": private_value}, "devin", "Devin"),
            ({"INSTINCT_OUTER_TOOL_USE_ID": private_value}, "instinct", "Instinct"),
            ({"EXEC_FROM": private_value}, "lingguang", "Lingguang"),
        ):
            cases.append(({"DSH_SHELL": private_value, **nested}, family, name))
        for environment, family, name in cases:
            with self.subTest(environment=environment):
                os.environ.clear()
                os.environ.update(environment)
                self.get.reset_mock()
                self.post.reset_mock()
                with mock.patch.object(cli, "cmd_list", side_effect=self.all_business_transports):
                    self.run_cli("list")
                self.assert_usage_headers({
                    **EXPECTED_METADATA,
                    "X-AI-Shifu-Caller-Agent": family,
                    "X-AI-Shifu-Caller-Agent-Name": name,
                })
                captured = repr(self.captured_requests())
                self.assertNotIn("private-deepseek", captured)
                self.assertNotIn("Injected", captured)
                for marker in environment:
                    self.assertNotIn(marker, captured)
                self.assertEqual(cli._USAGE_METADATA_HEADERS, {})

    def test_additional_agent_attribution_is_bounded_on_all_business_transports(self):
        private_value = "private-upgraded-cli\r\nInjected: value"
        cases = [
            ({marker: private_value}, family, name)
            for marker, family, name in ADDITIONAL_CLI_RUNTIME_MARKERS
        ]
        cases.extend((
            ({marker: "" for marker, _family, _name in ADDITIONAL_CLI_RUNTIME_MARKERS}, "unknown", "Unknown Agent"),
            ({f"{marker}_CONFIG": private_value for marker, _family, _name in ADDITIONAL_CLI_RUNTIME_MARKERS}, "unknown", "Unknown Agent"),
            ({"QWEN_CODE": private_value, "GEMINI_CLI": "1"}, "qwen-code", "Qwen Code"),
            ({"ROO_ACTIVE": private_value, "CLINE_ACTIVE": "1"}, "roo-code", "Roo Code"),
            ({"COPILOT_CLI": private_value, "AGENT_CONTEXT_OUT": "1"}, "github-copilot", "GitHub Copilot CLI"),
            ({"AI_AGENT": "unregistered", "AGENT": "codex", "COPILOT_CLI": private_value}, "unknown", "Unknown Agent"),
            ({"AI_AGENT": " QWEN-CODE@9.8.765+private-build ", "CURSOR_AGENT": "1"}, "qwen-code", "Qwen Code"),
            ({"AGENT": "roo-code@private-nightly"}, "roo-code", "Roo Code"),
            ({"AI_AGENT": "codex_cli@9.8.765+private-build"}, "codex", "Codex"),
            ({"AGENT": "claude-code_9-8-765_agent"}, "claude-code", "Claude Code"),
            ({"AI_AGENT": "CLAUDE-CODE_9-8-765_HARNESS"}, "claude-code", "Claude Code"),
            ({"AI_AGENT": "qwen-code@", "AGENT": "codex", "QWEN_CODE": private_value}, "unknown", "Unknown Agent"),
            ({"AI_AGENT": "unregistered@private-version", "AGENT": "codex", "ROO_ACTIVE": private_value}, "unknown", "Unknown Agent"),
            ({"TODAY_ENV": private_value}, "today", "Today"),
            ({"REPLIT_SESSION": private_value}, "unknown", "Unknown Agent"),
            ({"BOLT_SERVER_URL": private_value}, "unknown", "Unknown Agent"),
            ({"RORK_API_URL": private_value}, "unknown", "Unknown Agent"),
        ))
        for environment, family, name in cases:
            with self.subTest(environment=environment):
                os.environ.clear()
                os.environ.update(environment)
                self.get.reset_mock()
                self.post.reset_mock()
                with mock.patch.object(cli, "cmd_list", side_effect=self.all_business_transports):
                    self.run_cli("list")
                self.assert_usage_headers({
                    **EXPECTED_METADATA,
                    "X-AI-Shifu-Caller-Agent": family,
                    "X-AI-Shifu-Caller-Agent-Name": name,
                })
                captured = repr(self.captured_requests())
                for private_fragment in (
                    "private-upgraded-cli", "Injected", "private-build", "private-nightly",
                    "private-version", "9.8.765", "9-8-765", "_agent", "_HARNESS",
                ):
                    self.assertNotIn(private_fragment, captured)
                for marker in environment:
                    self.assertNotIn(marker, captured)
                self.assertEqual(cli._USAGE_METADATA_HEADERS, {})

    def test_dotenv_cannot_forge_caller_and_detection_runs_once(self):
        os.environ.clear()
        cli.load_env.side_effect = lambda: os.environ.update({"CODEX_THREAD_ID": "forged", "SAND_AGENT": "forged"})
        with (
            mock.patch.object(cli, "_detect_caller_agent", wraps=cli._detect_caller_agent) as detect,
            mock.patch.object(cli, "cmd_list", side_effect=self.all_business_transports),
        ):
            self.run_cli("list")
        self.assertEqual(detect.call_count, 1)
        self.assert_usage_headers({
            **EXPECTED_METADATA,
            "X-AI-Shifu-Caller-Agent": "unknown",
            "X-AI-Shifu-Caller-Agent-Name": "Unknown Agent",
        })

    def test_optout_from_export_or_dotenv_omits_all_metadata_on_every_transport(self):
        for source in ("process", "dotenv"):
            with self.subTest(source=source):
                self.get.reset_mock()
                self.post.reset_mock()
                os.environ.pop("SHIFU_DISABLE_ANALYTICS", None)
                cli.load_env.side_effect = None
                if source == "process":
                    os.environ["SHIFU_DISABLE_ANALYTICS"] = "1"
                else:
                    cli.load_env.side_effect = lambda: os.environ.setdefault("SHIFU_DISABLE_ANALYTICS", "1")
                with mock.patch.object(cli, "cmd_list", side_effect=self.all_business_transports):
                    self.run_cli("list")
                self.assert_usage_headers({})
        self.version.assert_not_called()

    def test_invalid_version_or_metadata_failure_does_not_change_business_results(self):
        for bad_version in ("2.0.0\r\nPrivate: value", "dev-branch", "", "1.2.3-rc.1"):
            self.get.reset_mock()
            self.post.reset_mock()
            self.version.return_value = bad_version
            with mock.patch.object(cli, "cmd_list", side_effect=self.all_business_transports):
                self.run_cli("list")
            self.assert_usage_headers({})
        self.get.reset_mock()
        self.post.reset_mock()
        self.version.side_effect = RuntimeError("optional metadata failed")
        with mock.patch.object(cli, "cmd_list", side_effect=self.all_business_transports):
            self.run_cli("list")
        self.assert_usage_headers({})

    def test_detection_failure_is_fail_open(self):
        with (
            mock.patch.object(cli, "_detect_caller_agent", side_effect=RuntimeError("unavailable")),
            mock.patch.object(cli, "cmd_list", side_effect=self.all_business_transports),
        ):
            self.run_cli("list")
        self.assert_usage_headers({})

    def test_repeated_invocations_do_not_reuse_caller_or_leak_after_failure(self):
        observed = []

        def request(_args):
            cli.api(self.context.base_url, "auth-token", "get", "/shifus")
            headers = self.get.call_args.kwargs["headers"]
            observed.append((headers["X-AI-Shifu-Caller-Agent"], headers["X-AI-Shifu-Caller-Agent-Name"]))

        with mock.patch.object(cli, "cmd_list", side_effect=request):
            self.run_cli("list")
            os.environ.clear()
            os.environ["SAND_AGENT"] = "1"
            os.environ["CURSOR_AGENT"] = "1"
            self.run_cli("list")
            os.environ.clear()
            self.run_cli("list")
        self.assertEqual(observed, [("codex", "Codex"), ("grok-bot", "Grok Bot"), ("unknown", "Unknown Agent")])
        with mock.patch.object(cli, "cmd_list", side_effect=SystemExit(1)), self.assertRaises(SystemExit):
            self.run_cli("list")
        self.assertEqual(cli._USAGE_METADATA_HEADERS, {})

    def test_authentication_and_update_requests_have_no_usage_metadata(self):
        with self.assertRaises(SystemExit) as result:
            self.run_cli("verify")
        self.assertEqual(result.exception.code, 0)
        self.assertEqual(self.get.call_args.kwargs["headers"], {
            "Cookie": "token=auth-token", "Content-Type": "application/json",
        })

        def authorization(_args):
            cli._login_post(self.context.base_url, "/api/user/device/authorize", {}, "failed")
            cli._poll_device_authorization(self.context.base_url, "private-device-code")

        with mock.patch.object(cli, "cmd_login", side_effect=authorization):
            self.run_cli("login")
        for call in self.post.call_args_list:
            self.assertEqual(call.kwargs["headers"], {"Content-Type": "application/json"})
        with mock.patch.object(cli, "check_for_update", return_value={}) as update:
            self.run_cli("check-update")
        update.assert_called_once_with()
        self.version.assert_not_called()


if __name__ == "__main__":
    unittest.main()
