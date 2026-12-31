from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_DIR = REPO_ROOT / "skills" / "ai-shifu-course-creator" / "scripts"
SCRIPT_PATH = SCRIPT_DIR / "shifu-cli.py"
sys.path.insert(0, str(SCRIPT_DIR))

# The repository test workflow installs requests, while python-dotenv is only a
# runtime dependency of the deployment CLI. Stub its two imported functions so
# these transport-free unit tests stay self-contained.
if "dotenv" not in sys.modules:
    dotenv_stub = types.ModuleType("dotenv")
    dotenv_stub.load_dotenv = lambda **_kwargs: None
    dotenv_stub.set_key = lambda *_args, **_kwargs: None
    dotenv_stub.dotenv_values = lambda *_args, **_kwargs: {}
    sys.modules["dotenv"] = dotenv_stub

spec = importlib.util.spec_from_file_location("course_creator_cli", SCRIPT_PATH)
if spec is None or spec.loader is None:
    raise RuntimeError(f"Could not load {SCRIPT_PATH}")
course_creator_cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(course_creator_cli)


class CreditSceneTests(unittest.TestCase):
    def test_credit_detail_describes_current_scenes_and_preserves_numeric_filters(self):
        cli = course_creator_cli
        parser = cli.build_parser()
        help_output = io.StringIO()
        with contextlib.redirect_stdout(help_output), self.assertRaises(SystemExit) as exit_info:
            parser.parse_args(["credit-detail", "--help"])
        self.assertEqual(exit_info.exception.code, 0)
        help_text = " ".join(help_output.getvalue().split())
        scenes = {1202: "preview", 1203: "learn", 1204: "tryout", 1205: "publish",
                  1206: "profile", 1207: "gateway", 1208: "system", 1209: "debug"}
        table = (SCRIPT_DIR.parent / "references/analytics/tables.md").read_text(encoding="utf-8")
        for code, name in scenes.items():
            self.assertIn(f"{code} {name}", help_text)
            self.assertIn(f"| `{code}` | `{name}` |", table)
        reference = (SCRIPT_DIR.parent / "references/cli/cli-reference.md").read_text(encoding="utf-8")
        self.assertIn("../analytics/tables.md#credit-usage-scenes", reference)
        self.assertIn("`1202` through `1209`", reference)
        self.assertIn("1201", help_text)
        self.assertNotIn("1201 debug", help_text)
        codes = [1201, *scenes]
        args = parser.parse_args(["credit-detail", "course", "--scene", ",".join(map(str, codes))])
        response = {"code": 0, "data": {"rows": [{"usage_scene": code} for code in codes]}}
        output = io.StringIO()
        with (
            mock.patch.object(cli, "resolve_auth", return_value=("origin", "token")),
            mock.patch.object(cli, "api_credit_detail", return_value=(True, response)) as fetch,
            contextlib.redirect_stdout(output),
        ):
            cli.cmd_credit_detail(args)
        fetch.assert_called_once_with("origin", "token", {"shifu_bid": "course", "usage_scene": codes})
        self.assertEqual(json.loads(output.getvalue()), response)


class UpdateCheckEnvironmentTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(tmp)
        self.env_file = self.root / ".env"
        self.template = self.root / ".env.example"
        self.enterContext(mock.patch.dict(course_creator_cli.os.environ, {}, clear=True))
        self.enterContext(mock.patch.object(course_creator_cli, "ENV_FILE", self.env_file))
        self.enterContext(mock.patch.object(course_creator_cli, "ENV_EXAMPLE_FILE", self.template))
        self.load_env = self.enterContext(mock.patch.object(
            course_creator_cli, "load_env", wraps=course_creator_cli.load_env,
        ))
        self.ensure_env_file = self.enterContext(mock.patch.object(
            course_creator_cli, "ensure_env_file", wraps=course_creator_cli.ensure_env_file,
        ))
        self.load_dotenv = self.enterContext(mock.patch.object(course_creator_cli, "load_dotenv"))
        self.profile_store = self.enterContext(mock.patch.object(course_creator_cli, "profile_store"))
        self.resolve_context = self.enterContext(mock.patch.object(course_creator_cli, "resolve_context"))
        self.result = {"status": "latest", "source": "network"}
        self.check = self.enterContext(mock.patch.object(
            course_creator_cli, "check_for_update", return_value=self.result,
        ))
        self.automatic = self.enterContext(mock.patch.object(
            course_creator_cli, "_maybe_check_for_updates",
        ))

    def assert_update_commands_ignore_platform_environment(self):
        dev_url = "http://127.0.0.1:8088/skill-manifests/test.json"
        for arguments, expected in (
            (("check-update",), {}),
            (("check-update", "--dev-manifest-url", dev_url), {
                "manifest_url": dev_url, "allow_loopback": True,
            }),
        ):
            with (
                self.subTest(arguments=arguments),
                mock.patch.object(sys, "argv", ["shifu-cli.py", *arguments]),
                contextlib.redirect_stdout(io.StringIO()) as output,
                contextlib.redirect_stderr(io.StringIO()) as error,
            ):
                self.check.reset_mock()
                course_creator_cli.main()
                self.assertEqual(json.loads(output.getvalue()), self.result)
                self.assertEqual(error.getvalue(), "")
                self.check.assert_called_once_with(**expected)
                self.load_env.assert_not_called()
                self.ensure_env_file.assert_not_called()
                self.load_dotenv.assert_not_called()
                self.profile_store.assert_not_called()
                self.resolve_context.assert_not_called()
                self.automatic.assert_not_called()
                self.assertEqual(dict(course_creator_cli.os.environ), {})

    def test_update_check_works_without_env_in_read_only_installation(self):
        self.template.write_text("SHIFU_BASE_URL=cn\n", encoding="utf-8")
        with mock.patch.object(
            course_creator_cli.shutil, "copyfile", side_effect=PermissionError("read-only installation"),
        ) as copyfile:
            self.assert_update_commands_ignore_platform_environment()
        copyfile.assert_not_called()
        self.assertFalse(self.env_file.exists())
        self.assertEqual(list(self.root.iterdir()), [self.template])

    def test_update_check_does_not_load_existing_invalid_platform_environment(self):
        invalid_env = "SHIFU_BASE_URL=http://invalid.example\nSHIFU_TOKEN=unused-token\n"
        self.env_file.write_text(invalid_env, encoding="utf-8")
        self.load_dotenv.side_effect = ValueError("invalid platform environment")
        self.profile_store.side_effect = course_creator_cli.profiles.ProfileError("invalid profile")
        self.assert_update_commands_ignore_platform_environment()
        self.assertEqual(self.env_file.read_text(encoding="utf-8"), invalid_env)
        self.assertEqual(list(self.root.iterdir()), [self.env_file])


class AutomaticUpdateCommandTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = self.root / "process-config"
        self.enterContext(mock.patch.dict(
            course_creator_cli.os.environ, {"AI_SHIFU_CONFIG_DIR": str(self.config)}, clear=True,
        ))
        self.load_env = self.enterContext(mock.patch.object(course_creator_cli, "load_env"))
        self.store = self.enterContext(mock.patch.object(course_creator_cli, "profile_store"))
        self.context = self.enterContext(mock.patch.object(
            course_creator_cli, "resolve_context",
            return_value=types.SimpleNamespace(base_url="https://platform.example", name="saved"),
        ))
        self.automatic = self.enterContext(mock.patch.object(
            course_creator_cli, "automatic_check_for_update", return_value=None,
        ))
        self.notice = {
            "status": "update_recommended", "latest": "9.0.0",
            "update_url": "https://github.com/ai-shifu/skills/releases/tag/v9.0.0",
        }

    def run_cli(self, *arguments):
        with (
            mock.patch.object(sys, "argv", ["shifu-cli.py", *arguments]),
            contextlib.redirect_stdout(io.StringIO()) as output,
            contextlib.redirect_stderr(io.StringIO()) as errors,
        ):
            course_creator_cli.main()
        return output.getvalue(), errors.getvalue()

    def test_valid_commands_check_before_environment_loading_and_preserve_stdout(self):
        # Keep main and its notice wrapper real; command handlers stand in for
        # existing business operations whose stdout must remain untouched.
        for arguments, handler in (
            (("site",), "cmd_site"),
            (("profile", "list"), "cmd_profile"),
            (("build", "--course-dir", str(self.root)), "cmd_build"),
            (("list",), "cmd_list"),
            (("verify",), "cmd_verify"),
        ):
            for _ in range(2):
                with self.subTest(arguments=arguments):
                    events = []
                    payload = {"command": arguments[0], "value": "business result"}

                    def lookup(directory):
                        events.append("update")
                        self.assertEqual(directory, self.config)
                        return self.notice

                    def dispatch(_args):
                        events.append("handler")
                        print(json.dumps(payload))

                    self.automatic.reset_mock()
                    self.automatic.side_effect = lookup
                    self.load_env.side_effect = lambda: events.append("environment")
                    with mock.patch.object(course_creator_cli, handler, side_effect=dispatch):
                        output, errors = self.run_cli(*arguments)
                    self.assertEqual(json.loads(output), payload)
                    self.assertEqual(events[0], "update")
                    self.assertEqual(events[-1], "handler")
                    self.assertIn("environment", events)
                    self.automatic.assert_called_once_with(self.config)
                    self.assertEqual(len(errors.splitlines()), 1)
                    self.assertIn(self.notice["latest"], errors)
                    self.assertIn(self.notice["update_url"], errors)

    def test_automatic_failures_do_not_change_business_results_or_exit_codes(self):
        for failure in (RuntimeError("offline"), OSError("read-only user directory")):
            with self.subTest(failure=failure):
                self.automatic.side_effect = failure
                with mock.patch.object(
                    course_creator_cli, "cmd_site", side_effect=lambda _args: print('{"value":7}'),
                ):
                    output, errors = self.run_cli("site")
                self.assertEqual(json.loads(output), {"value": 7})
                self.assertEqual(errors, "")
                with (
                    mock.patch.object(course_creator_cli, "cmd_site", side_effect=SystemExit(4)),
                    mock.patch.object(sys, "argv", ["shifu-cli.py", "site"]),
                    contextlib.redirect_stdout(io.StringIO()) as output,
                    contextlib.redirect_stderr(io.StringIO()) as errors,
                    self.assertRaises(SystemExit) as exit_result,
                ):
                    course_creator_cli.main()
                self.assertEqual(exit_result.exception.code, 4)
                self.assertEqual(output.getvalue(), "")
                self.assertEqual(errors.getvalue(), "")

    def test_no_notice_for_unchanged_or_skipped_automatic_results(self):
        for result in (None, {"status": "latest"}, {"status": "check_skipped"}):
            with self.subTest(result=result), mock.patch.object(
                course_creator_cli, "cmd_site", side_effect=lambda _args: print('{"value":7}'),
            ):
                self.automatic.return_value = result
                output, errors = self.run_cli("site")
                self.assertEqual(json.loads(output), {"value": 7})
                self.assertEqual(errors, "")

    def test_explicit_checks_bypass_automatic_schedule_and_query_each_time(self):
        dev_url = "http://127.0.0.1:8088/skill-manifests/test.json"
        for arguments, expected in (
            (("check-update",), {}),
            (("check-update", "--dev-manifest-url", dev_url), {
                "manifest_url": dev_url, "allow_loopback": True,
            }),
        ):
            with self.subTest(arguments=arguments), mock.patch.object(
                course_creator_cli, "check_for_update",
                side_effect=[{"latest": "1.0.0"}, {"latest": "9.0.0"}],
            ) as explicit:
                results = [self.run_cli(*arguments) for _ in range(2)]
                self.assertEqual([json.loads(output) for output, _ in results], [
                    {"latest": "1.0.0"}, {"latest": "9.0.0"},
                ])
                self.assertEqual([errors for _, errors in results], ["", ""])
                self.assertEqual(explicit.call_args_list, [mock.call(**expected), mock.call(**expected)])
                self.automatic.assert_not_called()
                self.load_env.assert_not_called()
                self.store.assert_not_called()

    def test_help_and_invalid_arguments_do_not_start_automatic_checks(self):
        for arguments, code in (
            ((), 1), (("--help",), 0), (("site", "--help"), 0),
            (("unknown-command",), 2), (("check-update", "--force"), 2),
        ):
            with self.subTest(arguments=arguments), self.assertRaises(SystemExit) as result:
                self.run_cli(*arguments)
            self.assertEqual(result.exception.code, code)
        self.automatic.assert_not_called()
        self.load_env.assert_not_called()
        self.store.assert_not_called()

    def test_automatic_state_uses_process_configuration_before_dotenv_or_profiles(self):
        dotenv_root = self.root / "dotenv-config"
        for environment, expected in (
            ({"AI_SHIFU_CONFIG_DIR": str(self.config)}, self.config),
            ({"XDG_CONFIG_HOME": str(self.config)}, self.config / "ai-shifu"),
        ):
            with self.subTest(environment=environment), mock.patch.dict(
                course_creator_cli.os.environ, environment, clear=True,
            ):
                self.load_env.reset_mock()
                self.store.reset_mock()
                self.context.reset_mock()
                self.automatic.reset_mock()

                def lookup(directory):
                    self.assertEqual(directory, expected)
                    self.load_env.assert_not_called()
                    self.store.assert_not_called()
                    self.context.assert_not_called()

                self.automatic.side_effect = lookup
                self.load_env.side_effect = lambda: course_creator_cli.os.environ.setdefault(
                    "AI_SHIFU_CONFIG_DIR", str(dotenv_root),
                )
                with mock.patch.object(
                    course_creator_cli, "cmd_site", side_effect=lambda _args: print('{"value":7}'),
                ):
                    output, errors = self.run_cli("site")
                self.assertEqual(json.loads(output), {"value": 7})
                self.assertEqual(errors, "")
                self.automatic.assert_called_once_with(expected)


class CourseCreatorSiteTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(tmp)
        self.enterContext(mock.patch.dict(
            course_creator_cli.os.environ,
            {"AI_SHIFU_CONFIG_DIR": tmp}, clear=True,
        ))
        self.enterContext(mock.patch.object(course_creator_cli, "load_env"))
        self.enterContext(mock.patch.object(course_creator_cli, "_maybe_check_for_updates"))
        self.enterContext(mock.patch.object(course_creator_cli, "ENV_FILE", self.root / "skill.env"))
        self.get = self.enterContext(mock.patch.object(course_creator_cli.requests, "get"))
        self.post = self.enterContext(mock.patch.object(course_creator_cli.requests, "post"))

    def run_cli(self, *arguments):
        with (
            mock.patch.object(sys, "argv", ["shifu-cli.py", *arguments]),
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            course_creator_cli.main()
        return output.getvalue()

    def test_first_run_requires_choice_without_network_or_credentials(self):
        result = json.loads(self.run_cli("site"))
        self.assertEqual(result, {
            "status": "selection_required", "profile": None,
            "base_url": None, "contact_url": None,
        })
        self.assertFalse((self.root / "settings.json").exists())
        self.get.assert_not_called()
        self.post.assert_not_called()

    def test_official_choices_persist_and_drive_platform_and_contact_urls(self):
        for site in ("cn", "com"):
            with self.subTest(site=site):
                result = json.loads(self.run_cli("site", "--set", site))
                self.assertEqual(result["base_url"], f"https://app.ai-shifu.{site}")
                self.assertEqual(result["contact_url"], f"https://ai-shifu.{site}/contact.html")
                self.assertEqual(json.loads(self.run_cli("site")), result)
                with (
                    mock.patch.object(course_creator_cli, "cmd_verify") as verify,
                    mock.patch.object(course_creator_cli, "cmd_login") as login,
                ):
                    self.run_cli("verify")
                    verify.assert_called_once()
                    login.assert_not_called()
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    course_creator_cli._print_verification_urls(
                        course_creator_cli.profile_store().resolve(environ={}).base_url, "course", True,
                    )
                self.assertIn(f"https://app.ai-shifu.{site}/c/course", output.getvalue())
        self.assertEqual((self.root / "settings.json").stat().st_mode & 0o777, 0o600)
        self.get.assert_not_called()
        self.post.assert_not_called()

    def test_custom_url_is_normalized_and_uses_official_contact(self):
        result = json.loads(self.run_cli("site", "--url", " https://school.example:8443/ "))
        self.assertEqual(result["base_url"], "https://school.example:8443")
        self.assertEqual(result["contact_url"], "https://ai-shifu.com/contact.html")
        self.assertEqual(course_creator_cli.profile_store().resolve(environ={}).base_url, result["base_url"])

    def test_temporary_site_setup_requires_explicit_profile_without_mutation(self):
        self.run_cli("profile", "set", "saved", "--base-url", "cn")
        before = (self.root / "settings.json").read_bytes()
        for environment in (
            {"SHIFU_BASE_URL": "com", "SHIFU_TOKEN": "temporary"},
            {"SHIFU_BASE_URL": "com"}, {"SHIFU_TOKEN": "temporary"},
        ):
            for selection in (("--set", "com"), ("--url", "https://school.example")):
                with self.subTest(environment=environment, selection=selection), mock.patch.dict(
                    course_creator_cli.os.environ, environment,
                ):
                    with self.assertRaises(SystemExit) as exc:
                        self.run_cli("site", *selection)
                    self.assertEqual(exc.exception.code, 4)
                    self.assertEqual((self.root / "settings.json").read_bytes(), before)
        with mock.patch.dict(course_creator_cli.os.environ, {
            "SHIFU_BASE_URL": "com", "SHIFU_TOKEN": "temporary",
        }):
            result = json.loads(self.run_cli("site", "--set", "com", "--profile", "saved"))
        self.assertEqual(result["profile"], "saved")
        self.assertEqual(result["base_url"], "https://app.ai-shifu.com")
        self.get.assert_not_called()
        self.post.assert_not_called()

    def test_temporary_site_setup_does_not_create_a_default(self):
        with mock.patch.dict(course_creator_cli.os.environ, {
            "SHIFU_BASE_URL": "com", "SHIFU_TOKEN": "temporary",
        }):
            with self.assertRaises(SystemExit) as exc:
                self.run_cli("site", "--set", "cn")
        self.assertEqual(exc.exception.code, 4)
        self.assertFalse((self.root / "settings.json").exists())

    def test_explicit_profile_ignores_temporary_environment_configuration(self):
        self.run_cli("site", "--set", "com")
        original = (self.root / "settings.json").read_bytes()
        with mock.patch.dict(course_creator_cli.os.environ, {
            "SHIFU_BASE_URL": "https://app.ai-shifu.cn/", "SHIFU_TOKEN": "temporary",
        }):
            self.assertEqual(json.loads(self.run_cli("site"))["base_url"], course_creator_cli.SITE_URLS["cn"])
            result = json.loads(self.run_cli("site", "--profile", "default"))
            self.assertEqual(result["base_url"], course_creator_cli.SITE_URLS["com"])
        self.assertEqual((self.root / "settings.json").read_bytes(), original)

    def test_blank_override_uses_remembered_site(self):
        self.run_cli("site", "--set", "com")
        for value in ("", "   "):
            with mock.patch.dict(course_creator_cli.os.environ, {"SHIFU_BASE_URL": value}):
                self.assertEqual(course_creator_cli.profile_store().resolve().base_url, course_creator_cli.SITE_URLS["com"])

    def test_invalid_custom_addresses_are_rejected_without_saving(self):
        for url in ("", "school.example", "https://", "http://school.example", "https://user:secret@school.example", "https://school.example?q=1", "https://school.example#x", "https://school.example:bad", "https://school.example?", "https://school.example#", "https://school.example:0", "https://school example"):
            with self.subTest(url=url), self.assertRaises(SystemExit) as error:
                self.run_cli("site", "--url", url)
            self.assertEqual(error.exception.code, 4)
            self.assertFalse((self.root / "settings.json").exists())
        self.get.assert_not_called()
        self.post.assert_not_called()

    def test_loopback_development_address_is_allowed(self):
        result = json.loads(self.run_cli("site", "--url", "http://127.0.0.1:5000/"))
        self.assertEqual(result["base_url"], "http://127.0.0.1:5000")

    def test_all_platform_commands_stop_before_dispatch_without_site(self):
        for command in ("verify", "login", "list", "publish"):
            arguments = (command, "course") if command == "publish" else (command,)
            with self.subTest(command=command), self.assertRaises(SystemExit) as error:
                self.run_cli(*arguments)
            self.assertEqual(error.exception.code, 4)
        self.get.assert_not_called()
        self.post.assert_not_called()

    def test_local_build_and_update_check_do_not_require_selection(self):
        with (
            mock.patch.object(course_creator_cli, "cmd_build") as build,
            mock.patch.object(course_creator_cli, "cmd_check_update") as update,
        ):
            self.run_cli("build", "--course-dir", str(self.root))
            self.run_cli("check-update")
        build.assert_called_once()
        update.assert_called_once()
        self.assertFalse((self.root / "settings.json").exists())

    def test_update_check_commands_use_selected_release_source(self):
        dev_url = "http://127.0.0.1:8088/skill-manifests/test.json"
        result = {"status": "latest", "source": "network"}
        for arguments, expected in (
            (("check-update",), {}),
            (("check-update", "--dev-manifest-url", dev_url), {
                "manifest_url": dev_url, "allow_loopback": True,
            }),
        ):
            with self.subTest(arguments=arguments), mock.patch.object(
                course_creator_cli, "check_for_update", return_value=result,
            ) as check:
                self.assertEqual(json.loads(self.run_cli(*arguments)), result)
                check.assert_called_once_with(**expected)
        self.assertEqual(list(self.root.iterdir()), [])
        self.get.assert_not_called()
        self.post.assert_not_called()

    def test_update_check_rejects_removed_force_flag(self):
        with (
            self.assertRaises(SystemExit) as error,
            contextlib.redirect_stderr(io.StringIO()) as stderr,
            mock.patch.object(course_creator_cli, "check_for_update") as check,
        ):
            self.run_cli("check-update", "--force")
        self.assertEqual(error.exception.code, 2)
        self.assertIn("unrecognized arguments: --force", stderr.getvalue())
        check.assert_not_called()
        pull = course_creator_cli.build_parser().parse_args([
            "pull", "course", "--course-dir", str(self.root), "--force",
        ])
        self.assertTrue(pull.force)

    def test_existing_unbound_credentials_are_not_sent_to_new_site(self):
        legacy = self.root / "credentials.json"
        legacy.write_text(json.dumps({"token": "test-token"}))
        self.run_cli("site", "--set", "com")
        context = course_creator_cli.profile_store().resolve(environ={})
        self.assertEqual(context.token, "")
        self.assertEqual(json.loads(legacy.read_text())["token"], "test-token")
        self.get.assert_not_called()
        self.post.assert_not_called()

    def test_same_site_setup_preserves_existing_credentials_and_settings(self):
        self.run_cli("site", "--set", "cn")
        context = course_creator_cli.profile_store().resolve(environ={})
        course_creator_cli.save_token("test-token", context)
        self.run_cli("site", "--set", "cn")
        with self.assertRaises(SystemExit):
            self.run_cli("site", "--set", "com")
        self.assertEqual(course_creator_cli.profile_store().resolve().base_url, course_creator_cli.SITE_URLS["cn"])
        self.assertEqual(course_creator_cli.profile_store().load_token(context), "test-token")

    def configure_profiles(self):
        self.run_cli("profile", "set", "日常", "--base-url", "CN")
        self.run_cli("profile", "set", "测试 环境", "--base-url", "https://school.example:8443/academy/")
        store = course_creator_cli.profile_store()
        first = store.resolve(name="日常", environ={})
        second = store.resolve(name="测试 环境", environ={})
        store.save_token(first, "daily-token")
        store.save_token(second, "school-token")
        return first, second

    def test_named_profile_selection_is_per_invocation_and_handles_global_flag(self):
        first, second = self.configure_profiles()
        with mock.patch.object(course_creator_cli, "_fetch_all_courses", return_value=[]) as fetch:
            self.run_cli("list")
            self.run_cli("--profile", "测试 环境", "list")
            self.run_cli("list", "--profile", "测试 环境")
            self.run_cli("list")
        self.assertEqual(fetch.call_args_list, [
            mock.call(first.base_url, "daily-token"),
            mock.call(second.base_url, "school-token"),
            mock.call(second.base_url, "school-token"),
            mock.call(first.base_url, "daily-token"),
        ])
        self.assertEqual(json.loads(self.run_cli("profile", "default")), {"default_profile": "日常"})

    def test_environment_mode_is_temporary_and_cannot_override_explicit_profile(self):
        first, second = self.configure_profiles()
        original = (self.root / "settings.json").read_bytes()
        with mock.patch.dict(course_creator_cli.os.environ, {
            "SHIFU_BASE_URL": "https://temporary.example", "SHIFU_TOKEN": "temporary-token",
        }), mock.patch.object(course_creator_cli, "_fetch_all_courses", return_value=[]) as fetch:
            self.run_cli("list")
            self.run_cli("list", "--profile", "测试 环境")
            self.run_cli("list", "--profile", "日常", "--token", "one-off")
        self.assertEqual(fetch.call_args_list, [
            mock.call("https://temporary.example", "temporary-token"),
            mock.call(second.base_url, "school-token"),
            mock.call(first.base_url, "one-off"),
        ])
        self.assertEqual((self.root / "settings.json").read_bytes(), original)
        self.assertEqual(course_creator_cli.profile_store().load_token(first), "daily-token")

    def test_incomplete_temporary_configuration_never_borrows_a_saved_token(self):
        self.configure_profiles()
        for override in ({"SHIFU_BASE_URL": "https://school.example"}, {"SHIFU_TOKEN": "external"}):
            with mock.patch.dict(course_creator_cli.os.environ, override), \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
                self.run_cli("list")
            self.assertEqual(raised.exception.code, 4)
        self.get.assert_not_called()

    def test_unknown_profile_and_duplicate_flags_fail_without_fallback(self):
        self.configure_profiles()
        for args in (("list", "--profile", "missing"),
                     ("--profile", "日常", "list", "--profile", "测试 环境"),
                     ("list", "--profile", "日常", "--profile", "日常")):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.run_cli(*args)
        self.get.assert_not_called()
        self.post.assert_not_called()

    def test_independent_browser_authorization_and_logout(self):
        first, second = self.configure_profiles()
        with mock.patch.object(course_creator_cli, "_login_post", side_effect=[
            {"data": {"device_code": "first-device", "user_code": "111", "verification_uri": "https://app.ai-shifu.cn/approve", "expires_in": 600}},
            {"data": {"device_code": "second-device", "user_code": "222", "verification_uri": "https://school.example/approve", "expires_in": 600}},
        ]):
            printed = self.run_cli("login")
            self.assertIn("--profile", printed)
            self.assertIn("日常", printed)
            self.run_cli("login", "--profile", "测试 环境")
        self.run_cli("profile", "default", "测试 环境")
        with mock.patch.object(course_creator_cli, "_poll_device_authorization", side_effect=[
            ("approved", "new-first"), ("approved", "new-second"),
        ]) as poll:
            self.run_cli("login", "--wait", "--profile", "日常")
            self.assertTrue(course_creator_cli.pending_auth_path(second).exists())
            self.run_cli("login", "--wait", "--profile", "测试 环境")
        self.assertEqual(poll.call_args_list, [mock.call(first.base_url, "first-device"), mock.call(second.base_url, "second-device")])
        self.run_cli("logout", "--profile", "日常")
        self.assertFalse(course_creator_cli.credentials_path(first).exists())
        self.assertEqual(course_creator_cli.profile_store().load_token(second), "new-second")
        self.assertEqual(course_creator_cli.profile_store().default_profile(), "测试 环境")

    def test_login_rejects_a_profile_changed_during_authorization(self):
        store = course_creator_cli.profile_store()
        context = store.set_profile("Demo", "cn")

        def authorize(*_args):
            # Model another process committing a URL change during the request.
            store.set_profile("Demo", "com")
            return {"data": {
                "device_code": "stale-device-code", "user_code": "OLD-CODE",
                "verification_uri": "https://app.ai-shifu.cn/login/device",
            }}

        with (mock.patch.object(course_creator_cli, "_login_post", side_effect=authorize),
              mock.patch.object(sys, "argv", ["shifu-cli.py", "login", "--profile", "Demo"]),
              contextlib.redirect_stdout(io.StringIO()) as stdout,
              contextlib.redirect_stderr(io.StringIO()) as stderr,
              self.assertRaises(SystemExit) as raised):
            course_creator_cli.main()

        self.assertEqual(raised.exception.code, 4)
        self.assertIn("changed", stderr.getvalue())
        self.assertNotIn("OLD-CODE", stdout.getvalue())
        self.assertFalse(store.pending_auth_path(context).exists())
        self.assertEqual(store.resolve("Demo", environ={}).base_url, course_creator_cli.SITE_URLS["com"])

    def test_login_wait_does_not_restore_a_logged_out_profile(self):
        store = course_creator_cli.profile_store()
        for change_url in (False, True):
            with self.subTest(change_url=change_url):
                context = store.set_profile(f"Demo-{change_url}", "cn")
                store.save_pending_auth(context, {
                    "base_url": context.base_url, "device_code": "original-request",
                })

                def poll(*_args):
                    store.logout(context)
                    if change_url:
                        store.set_profile(context.name, "com")
                    return "approved", "stale-token"

                with (mock.patch.object(course_creator_cli, "_poll_device_authorization", side_effect=poll),
                      mock.patch.object(sys, "argv", ["shifu-cli.py", "login", "--wait", "--profile", context.name]),
                      contextlib.redirect_stdout(io.StringIO()) as stdout,
                      contextlib.redirect_stderr(io.StringIO()),
                      self.assertRaises(SystemExit) as raised):
                    course_creator_cli.main()
                self.assertEqual(raised.exception.code, 4)
                self.assertNotIn("Authorization complete", stdout.getvalue())
                self.assertFalse(store.credentials_path(context).exists())
                self.assertFalse(store.pending_auth_path(context).exists())

    def test_login_wait_preserves_a_replacement_request(self):
        store = course_creator_cli.profile_store()
        for status in ("approved", "denied", "expired"):
            with self.subTest(status=status):
                context = store.set_profile(f"Demo-{status}", "cn")
                store.save_pending_auth(context, {
                    "base_url": context.base_url, "device_code": "original-request",
                })
                replacement = {"base_url": context.base_url, "device_code": "replacement-request"}

                def poll(*_args):
                    store.save_pending_auth(context, replacement)
                    return status, "stale-token" if status == "approved" else ""

                with (mock.patch.object(course_creator_cli, "_poll_device_authorization", side_effect=poll),
                      contextlib.redirect_stderr(io.StringIO()),
                      self.assertRaises(SystemExit) as raised):
                    self.run_cli("login", "--wait", "--profile", context.name)
                self.assertEqual(raised.exception.code, 4)
                self.assertFalse(store.credentials_path(context).exists())
                self.assertEqual(course_creator_cli.profiles.read_private_json(
                    store.pending_auth_path(context)), replacement)

    def test_logout_recovers_from_invalid_local_credentials(self):
        first, second = self.configure_profiles()
        course_creator_cli.credentials_path(first).write_text("broken")
        self.run_cli("logout", "--profile", "日常")
        self.assertFalse(course_creator_cli.credentials_path(first).exists())
        self.assertEqual(course_creator_cli.profile_store().load_token(second), "school-token")

    def test_missing_named_token_prompts_for_that_profile_without_fallback(self):
        first, second = self.configure_profiles()
        course_creator_cli.credentials_path(second).unlink()
        with mock.patch.object(sys, "argv", ["shifu-cli.py", "verify", "--profile", "测试 环境"]), \
                contextlib.redirect_stdout(io.StringIO()) as output, self.assertRaises(SystemExit) as raised:
            course_creator_cli.main()
        self.assertEqual(raised.exception.code, 1)
        self.assertIn("--profile='测试 环境'", output.getvalue())
        self.get.assert_not_called()
        self.assertEqual(course_creator_cli.profile_store().load_token(first), "daily-token")

    def test_temporary_browser_login_never_creates_pending_state(self):
        self.configure_profiles()
        with mock.patch.dict(course_creator_cli.os.environ, {
            "SHIFU_BASE_URL": "https://temporary.example", "SHIFU_TOKEN": "temporary-token",
        }), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            self.run_cli("login")
        self.assertEqual(raised.exception.code, 4)
        self.post.assert_not_called()
        self.assertEqual(list(self.root.rglob("pending-device-auth.json")), [])

    def test_network_errors_are_not_reported_as_local_file_errors(self):
        self.configure_profiles()
        for failure in (course_creator_cli.requests.ConnectionError("service unavailable"),
                        course_creator_cli.requests.Timeout("request timed out")):
            with self.subTest(failure=type(failure).__name__), contextlib.redirect_stderr(io.StringIO()) as output:
                self.get.side_effect = failure
                with self.assertRaises(SystemExit) as exc:
                    self.run_cli("list", "--profile", "日常")
                self.assertEqual(exc.exception.code, 1)
                self.assertIn("Network request failed", output.getvalue())
                self.assertNotIn("Local configuration", output.getvalue())

    def test_local_file_errors_keep_the_local_diagnostic(self):
        self.configure_profiles()
        with mock.patch.object(course_creator_cli, "cmd_list", side_effect=OSError("disk failure")), contextlib.redirect_stderr(io.StringIO()) as output:
            with self.assertRaises(SystemExit) as exc:
                self.run_cli("list", "--profile", "日常")
        self.assertEqual(exc.exception.code, 1)
        self.assertIn("Local configuration or file operation failed", output.getvalue())
        self.assertNotIn("Network request failed", output.getvalue())

    def test_profile_list_exposes_presence_not_credentials(self):
        self.configure_profiles()
        output = self.run_cli("profile", "list")
        self.assertNotIn("daily-token", output)
        self.assertNotIn("school-token", output)
        rows = json.loads(output)["profiles"]
        self.assertEqual([row["name"] for row in rows], ["日常", "测试 环境"])
        self.assertEqual([row["default"] for row in rows], [True, False])
        self.assertTrue(all(row["credentials_present"] for row in rows))

    def test_login_continuation_round_trips_arbitrary_profile_names(self):
        for name in ("-demo", "客户 A", "客户'B", "a/b"):
            context = course_creator_cli.profile_store().set_profile(name, "cn")
            with mock.patch.object(course_creator_cli.platform, "system", return_value="Linux"):
                hint = course_creator_cli._login_instruction(context, wait=True)
            command = hint.removeprefix("Run `").removesuffix("`")
            args = course_creator_cli.build_parser().parse_args(course_creator_cli.shlex.split(command)[1:])
            self.assertEqual(args.profile, name)
            self.assertTrue(args.wait)


class CourseCreatorVerificationUrlTests(unittest.TestCase):
    def setUp(self):
        self.base_url = "https://school.example/academy"
        self.enterContext(mock.patch.object(
            course_creator_cli, "resolve_auth",
            return_value=(self.base_url, "test-token"),
        ))
        self.api = self.enterContext(mock.patch.object(course_creator_cli, "api"))
        self.api_safe = self.enterContext(mock.patch.object(course_creator_cli, "api_safe"))

    def test_link_output_has_labels_and_course_preview_without_explanations(self):
        for base_url in (
            "https://app.ai-shifu.cn",
            "https://app.ai-shifu.com",
            self.base_url,
        ):
            for published in (False, True):
                with self.subTest(base_url=base_url, published=published):
                    with contextlib.redirect_stdout(io.StringIO()) as output:
                        course_creator_cli._print_verification_urls(
                            base_url, "course", include_published=published,
                        )
                    expected = (
                        f"  Admin console:    {base_url}/shifu/course\n"
                        f"  Preview URL:      {base_url}/c/course?preview=true\n"
                    )
                    if published:
                        expected += f"  Published URL:    {base_url}/c/course\n"
                    self.assertEqual(output.getvalue(), expected)
        self.api.assert_not_called()
        self.api_safe.assert_not_called()

    def test_whole_course_show_still_includes_learner_url_without_publish_check(self):
        self.api_safe.return_value = {"name": "Draft course"}
        self.api.return_value = [{"bid": "lesson", "name": "First lesson"}]
        with contextlib.redirect_stdout(io.StringIO()) as output:
            course_creator_cli.cmd_show(types.SimpleNamespace(
                shifu_bid="course", outline_bid=None,
            ))
        result = output.getvalue()
        self.assertIn("Outline tree:\n- [lesson] First lesson\n", result)
        self.assertIn(f"  Admin console:    {self.base_url}/shifu/course\n", result)
        self.assertIn(f"  Preview URL:      {self.base_url}/c/course?preview=true\n", result)
        self.assertIn(f"  Published URL:    {self.base_url}/c/course\n", result)

    def test_empty_course_show_prints_admin_and_preview_urls_without_learner_url(self):
        self.api_safe.return_value = {"name": "Empty course"}
        self.api.return_value = []
        with contextlib.redirect_stdout(io.StringIO()) as output:
            course_creator_cli.cmd_show(types.SimpleNamespace(
                shifu_bid="course", outline_bid=None,
            ))
        self.assertEqual(
            output.getvalue(),
            "Course: Empty course\n"
            "BID:    course\n\n"
            "No outlines found.\n"
            f"  Admin console:    {self.base_url}/shifu/course\n"
            f"  Preview URL:      {self.base_url}/c/course?preview=true\n",
        )

    def test_lesson_show_prints_only_revision_and_content(self):
        self.api.return_value = {"revision": 7, "data": "Lesson content"}
        with contextlib.redirect_stdout(io.StringIO()) as output:
            course_creator_cli.cmd_show(types.SimpleNamespace(
                shifu_bid="course", outline_bid="lesson",
            ))
        self.assertEqual(output.getvalue(), "# Revision: 7\n\nLesson content\n")
        self.api_safe.assert_not_called()

    def test_publish_prints_learner_url_only_after_success(self):
        for succeeds in (False, True):
            with self.subTest(succeeds=succeeds):
                self.api.side_effect = None if succeeds else RuntimeError("Publish failed")
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    if succeeds:
                        course_creator_cli.cmd_publish(types.SimpleNamespace(shifu_bid="course"))
                    else:
                        with self.assertRaisesRegex(RuntimeError, "Publish failed"):
                            course_creator_cli.cmd_publish(types.SimpleNamespace(shifu_bid="course"))
                if succeeds:
                    self.assertEqual(
                        output.getvalue(),
                        "Published: course\n"
                        f"  Admin console:    {self.base_url}/shifu/course\n"
                        f"  Preview URL:      {self.base_url}/c/course?preview=true\n"
                        f"  Published URL:    {self.base_url}/c/course\n",
                    )
                else:
                    self.assertEqual(output.getvalue(), "")


class CourseCreatorCliBaseUrlTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(tmp)
        self.enterContext(mock.patch.dict(course_creator_cli.os.environ,
                                         {"AI_SHIFU_CONFIG_DIR": tmp}, clear=True))
        self.enterContext(mock.patch.object(course_creator_cli, "ENV_FILE", self.root / "skill.env"))
        self.context = course_creator_cli.profile_store().set_profile("例子", "https://example.test")

    def test_env_example_documents_base_url_and_token(self):
        env_example = SCRIPT_DIR.parent / ".env.example"
        content = env_example.read_text(encoding="utf-8")

        self.assertIn("\nSHIFU_BASE_URL=\n", content)
        self.assertIn("SHIFU_TOKEN=", content)

    def test_load_env_copies_the_template_when_env_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env_file = root / ".env"
            env_example = root / ".env.example"
            template = (
                "SHIFU_BASE_URL=https://app.ai-shifu.cn\n"
                "SHIFU_TOKEN=\n"
            )
            env_example.write_text(template, encoding="utf-8")

            with (
                mock.patch.object(course_creator_cli, "ENV_FILE", env_file),
                mock.patch.object(
                    course_creator_cli, "ENV_EXAMPLE_FILE", env_example
                ),
                mock.patch.object(course_creator_cli, "load_dotenv") as load_dotenv,
            ):
                course_creator_cli.load_env()

            self.assertEqual(env_file.read_text(encoding="utf-8"), template)
            self.assertEqual(env_file.stat().st_mode & 0o777, 0o600)
            load_dotenv.assert_called_once_with(
                dotenv_path=env_file, override=False
            )

    def test_load_env_never_replaces_an_existing_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env_file = root / ".env"
            env_example = root / ".env.example"
            existing = (
                "SHIFU_BASE_URL=https://custom.example\n"
                "SHIFU_TOKEN=existing-token\n"
            )
            env_file.write_text(existing, encoding="utf-8")
            env_example.write_text(
                "SHIFU_BASE_URL=https://app.ai-shifu.cn\nSHIFU_TOKEN=\n",
                encoding="utf-8",
            )

            with (
                mock.patch.object(course_creator_cli, "ENV_FILE", env_file),
                mock.patch.object(
                    course_creator_cli, "ENV_EXAMPLE_FILE", env_example
                ),
                mock.patch.object(course_creator_cli, "load_dotenv") as load_dotenv,
            ):
                course_creator_cli.load_env()

            self.assertEqual(env_file.read_text(encoding="utf-8"), existing)
            load_dotenv.assert_called_once_with(
                dotenv_path=env_file, override=False
            )

    def test_load_env_fails_clearly_when_the_template_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env_file = root / ".env"
            env_example = root / ".env.example"

            with (
                mock.patch.object(course_creator_cli, "ENV_FILE", env_file),
                mock.patch.object(
                    course_creator_cli, "ENV_EXAMPLE_FILE", env_example
                ),
                self.assertRaises(SystemExit) as raised,
                contextlib.redirect_stderr(io.StringIO()) as stderr,
            ):
                course_creator_cli.load_env()

            self.assertEqual(raised.exception.code, 1)
            self.assertIn("missing environment template", stderr.getvalue())

    def test_login_starts_device_authorization_on_custom_base_url(self):
        args = types.SimpleNamespace(wait=False, timeout=120, _profile_context=self.context)
        with (
            mock.patch.dict(
                course_creator_cli.os.environ,
                {"SHIFU_BASE_URL": "https://example.test/", "AI_SHIFU_CONFIG_DIR": str(self.root)},
                clear=True,
            ),
            mock.patch.object(
                course_creator_cli,
                "_login_post",
                return_value={
                    "code": 0,
                    "data": {
                        "device_code": "secret-device-code",
                        "user_code": "AC4-7HK",
                        "verification_uri_complete": "https://example.test/login/device?code=AC4-7HK",
                        "interval": 5,
                        "expires_in": 600,
                    },
                },
            ) as login_post,
            mock.patch("webbrowser.open") as open_browser,
            contextlib.redirect_stdout(io.StringIO()) as stdout,
        ):
            course_creator_cli.cmd_login(args)

        called_base_url, called_path, payload, _ = login_post.call_args[0]
        self.assertEqual(called_base_url, "https://example.test")
        self.assertEqual(called_path, "/api/user/device/authorize")
        self.assertIn("device_name", payload)
        self.assertIn("device_os", payload)
        self.assertIn("client_version", payload)
        self.assertNotIn("registration_attribution", payload)

        printed = stdout.getvalue()
        open_browser.assert_not_called()
        self.assertIn("https://example.test/login/device?code=AC4-7HK", printed)
        self.assertIn("AC4-7HK", printed)
        # The device code can be exchanged for a token, so it must stay on disk
        # and out of the calling agent's transcript.
        self.assertNotIn("secret-device-code", printed)
        stored = course_creator_cli.profiles.read_private_json(course_creator_cli.pending_auth_path(self.context))
        self.assertEqual(stored["device_code"], "secret-device-code")

    def test_login_prints_plain_verification_uri_and_pairing_code(self):
        with (
            mock.patch.object(
                course_creator_cli,
                "_login_post",
                return_value={"data": {
                    "device_code": "secret-device-code",
                    "user_code": "AC4-7HK",
                    "verification_uri": "https://example.test/login/device",
                }},
            ) as login_post,
            mock.patch("webbrowser.open") as open_browser,
            contextlib.redirect_stdout(io.StringIO()) as stdout,
        ):
            course_creator_cli._start_device_authorization(self.context)

        printed = stdout.getvalue()
        self.assertIn("  https://example.test/login/device\n", printed)
        self.assertIn("Pairing code: AC4-7HK", printed)
        self.assertNotIn("secret-device-code", printed)
        self.assertEqual(login_post.call_count, 1)
        stored = course_creator_cli.profiles.read_private_json(course_creator_cli.pending_auth_path(self.context))
        self.assertEqual(stored["device_code"], "secret-device-code")
        open_browser.assert_not_called()

    def test_login_wait_saves_the_token_once_approved(self):
        args = types.SimpleNamespace(wait=True, timeout=30, _profile_context=self.context)
        store = course_creator_cli.profile_store()
        store.save_pending_auth(self.context, {
            "device_code": "secret-device-code", "user_code": "AC4-7HK",
            "interval": 1, "expires_at": course_creator_cli.time.time() + 600,
            "base_url": self.context.base_url,
        })
        with (
            mock.patch.dict(
                course_creator_cli.os.environ,
                {"SHIFU_BASE_URL": "https://example.test/", "AI_SHIFU_CONFIG_DIR": str(self.root)},
                clear=True,
            ),
            mock.patch.object(
                course_creator_cli,
                "_poll_device_authorization",
                return_value=("approved", "new-token"),
            ) as poll,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            course_creator_cli.cmd_login(args)

        poll.assert_called_once_with("https://example.test", "secret-device-code")
        self.assertEqual(store.load_token(self.context), "new-token")
        self.assertFalse(store.pending_auth_path(self.context).exists())

    def test_login_wait_reports_a_denied_request(self):
        args = types.SimpleNamespace(wait=True, timeout=30, _profile_context=self.context)
        store = course_creator_cli.profile_store()
        store.save_pending_auth(self.context, {
            "device_code": "secret", "interval": 1, "base_url": self.context.base_url,
        })
        with (
            mock.patch.object(
                course_creator_cli,
                "_poll_device_authorization",
                return_value=("denied", ""),
            ),
            contextlib.redirect_stdout(io.StringIO()),
            self.assertRaises(SystemExit) as exit_ctx,
        ):
            course_creator_cli.cmd_login(args)

        self.assertEqual(exit_ctx.exception.code, 1)
        self.assertFalse(store.credentials_path(self.context).exists())
        self.assertFalse(store.pending_auth_path(self.context).exists())

    def test_login_wait_without_a_pending_request_fails_clearly(self):
        args = types.SimpleNamespace(wait=True, timeout=30, _profile_context=self.context)
        with (
            mock.patch.object(course_creator_cli.profiles, "read_private_json", return_value=None),
            contextlib.redirect_stdout(io.StringIO()) as stdout,
            self.assertRaises(SystemExit) as exit_ctx,
        ):
            course_creator_cli.cmd_login(args)

        self.assertEqual(exit_ctx.exception.code, 1)
        self.assertIn("login", stdout.getvalue())

    def test_plaintext_base_url_is_refused(self):
        """Authorization carries credentials, so it must not go over http."""
        with self.assertRaisesRegex(course_creator_cli.profiles.ProfileError, "HTTPS"):
            course_creator_cli.profiles.normalize_base_url("http://example.test")

    def test_loopback_may_stay_plaintext_for_local_development(self):
        for url in ("http://localhost:5800", "http://127.0.0.1:5800"):
            self.assertEqual(course_creator_cli.profiles.normalize_base_url(url), url)

    def test_https_base_url_is_accepted(self):
        url = "https://app.ai-shifu.cn"
        self.assertEqual(course_creator_cli.profiles.normalize_base_url(url), url)

    def test_wait_refuses_a_device_code_issued_by_another_host(self):
        """The device code belongs to the host that issued it."""
        args = types.SimpleNamespace(wait=True, timeout=30, _profile_context=self.context)
        with (
            mock.patch.dict(
                course_creator_cli.os.environ,
                {"SHIFU_BASE_URL": "https://other.example"},
                clear=True,
            ),
            mock.patch.object(
                course_creator_cli.profiles,
                "read_private_json",
                return_value={
                    "device_code": "secret",
                    "base_url": "https://original.example",
                    "interval": 1,
                },
            ),
            mock.patch.object(
                course_creator_cli, "_poll_device_authorization"
            ) as poll,
            contextlib.redirect_stdout(io.StringIO()),
            self.assertRaises(SystemExit) as exit_ctx,
        ):
            course_creator_cli.cmd_login(args)

        self.assertEqual(exit_ctx.exception.code, 1)
        poll.assert_not_called()

    def test_credentials_end_up_owner_only(self):
        """The credential file is owner-only, however permissive the umask."""
        original_umask = course_creator_cli.os.umask(0o000)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp) / "credentials.json"
                course_creator_cli._write_private_json(target, {"token": "secret"})
                self.assertEqual(target.stat().st_mode & 0o777, 0o600)
                # Rewriting an existing file must not leave it wider either.
                course_creator_cli._write_private_json(target, {"token": "second"})
                self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        finally:
            course_creator_cli.os.umask(original_umask)

    def test_credentials_are_moved_into_place_rather_than_written_in_situ(self):
        """The mode is only safe if the file is private before it holds data.

        Checking the final mode cannot show that: writing in place and then
        chmod-ing also ends at 0600, while leaving the secret readable in
        between. This asserts the implementation instead.
        """
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "credentials.json"
            real_replace = course_creator_cli.os.replace
            with mock.patch.object(
                course_creator_cli.os, "replace", wraps=real_replace
            ) as replace:
                course_creator_cli._write_private_json(target, {"token": "secret"})

            replace.assert_called_once()
            source = replace.call_args[0][0]
            self.assertNotEqual(str(source), str(target))
            self.assertEqual(json.loads(target.read_text())["token"], "secret")

    def test_macos_is_named_the_way_its_owner_would(self):
        """The approval page must not show the Darwin kernel version."""
        with (
            mock.patch.object(course_creator_cli.platform, "system", return_value="Darwin"),
            mock.patch.object(course_creator_cli.platform, "release", return_value="25.5.0"),
            mock.patch.object(
                course_creator_cli.platform, "mac_ver", return_value=("15.5", "", "")
            ),
        ):
            self.assertEqual(course_creator_cli._friendly_os_name(), "macOS 15.5")

    def test_linux_prefers_the_distribution_name(self):
        with (
            mock.patch.object(course_creator_cli.platform, "system", return_value="Linux"),
            mock.patch.object(
                course_creator_cli.platform,
                "freedesktop_os_release",
                return_value={"PRETTY_NAME": "Ubuntu 24.04.1 LTS"},
            ),
        ):
            self.assertEqual(
                course_creator_cli._friendly_os_name(), "Ubuntu 24.04.1 LTS"
            )

    def test_os_name_falls_back_without_failing_login(self):
        with (
            mock.patch.object(course_creator_cli.platform, "system", return_value="Linux"),
            mock.patch.object(
                course_creator_cli.platform,
                "freedesktop_os_release",
                side_effect=OSError("no os-release"),
            ),
            mock.patch.object(course_creator_cli.platform, "release", return_value="6.8.0"),
        ):
            self.assertEqual(course_creator_cli._friendly_os_name(), "Linux 6.8.0")

    def test_credentials_live_outside_the_skill_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(
                course_creator_cli.os.environ,
                {"AI_SHIFU_CONFIG_DIR": tmp},
                clear=True,
            ):
                context = course_creator_cli.profile_store().set_profile("名称", "cn")
                course_creator_cli.save_token("stored-token", context)
                self.assertEqual(course_creator_cli.profile_store().load_token(context), "stored-token")
                path = course_creator_cli.credentials_path(context)

            self.assertTrue(str(path).startswith(tmp))
            # Owner-only permissions: the file holds a live credential.
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_unknown_legacy_origin_is_preserved_without_guessing(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text("SHIFU_TOKEN=legacy-token\n", encoding="utf-8")
            config_dir = Path(tmp) / "config"

            with (
                mock.patch.dict(
                    course_creator_cli.os.environ,
                    {"AI_SHIFU_CONFIG_DIR": str(config_dir)},
                    clear=True,
                ),
                mock.patch.object(course_creator_cli, "ENV_FILE", env_file),
                mock.patch.object(course_creator_cli.profiles, "dotenv_values",
                                  return_value={"SHIFU_TOKEN": "legacy-token"}),
            ):
                course_creator_cli.profile_store().migrate_legacy({})
                self.assertEqual(course_creator_cli.profile_store().list_profiles(), [])
            self.assertIn("legacy-token", env_file.read_text())

    def test_migration_never_rewrites_an_exported_token(self):
        """A SHIFU_TOKEN the user exported is theirs; only the .env is migrated."""
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp) / "config"
            missing_env = Path(tmp) / "absent.env"

            with (
                mock.patch.dict(
                    course_creator_cli.os.environ,
                    {
                        "AI_SHIFU_CONFIG_DIR": str(config_dir),
                        "SHIFU_TOKEN": "exported-token",
                    },
                    clear=True,
                ),
                mock.patch.object(course_creator_cli, "ENV_FILE", missing_env),
            ):
                course_creator_cli.profile_store().migrate_legacy(dict(course_creator_cli.os.environ))
                self.assertEqual(course_creator_cli.profile_store().list_profiles(), [])
            self.assertFalse((config_dir / "settings.json").exists())
            self.assertFalse((config_dir / "profiles").exists())


class CourseCreatorCliPaginationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.first_page = [
            {
                "bid": "course-1",
                "name": "第一门课",
                "status": "draft",
                "updated_at": "2026-07-13T08:00:00Z",
            },
            {
                "bid": "course-2",
                "name": "第二门课",
                "status": "draft",
                "updated_at": "2026-07-13T07:00:00Z",
            },
        ]
        self.second_page = [
            {
                "bid": "course-3",
                "name": "跟 AI 学 AI 通识",
                "status": "published",
                "updated_at": "2026-07-12T08:00:00Z",
            }
        ]
        self.requested_paths: list[str] = []

    def fake_course_list_api(self, _base_url, _token, method, path, **_kwargs):
        self.assertEqual(method, "get")
        self.requested_paths.append(path)
        if path == "/shifus?page_index=1&page_size=2":
            return {
                "page": 1,
                "page_size": 2,
                "total": 3,
                "page_count": 2,
                "items": self.first_page,
            }
        if path == "/shifus?page_index=2&page_size=2":
            return {
                "page": 2,
                "page_size": 2,
                "total": 3,
                "page_count": 2,
                "items": self.second_page,
            }
        self.fail(f"Unexpected API path: {path}")

    def test_list_includes_courses_from_later_pages(self):
        args = types.SimpleNamespace(token="token")

        with (
            mock.patch.object(
                course_creator_cli, "resolve_auth", return_value=("base", "token")
            ),
            mock.patch.object(
                course_creator_cli, "COURSE_LIST_PAGE_SIZE", 2
            ),
            mock.patch.object(
                course_creator_cli, "api", side_effect=self.fake_course_list_api
            ),
            mock.patch.object(
                course_creator_cli, "_fetch_shifu_title", return_value=None
            ),
            mock.patch.object(course_creator_cli.requests, "Session"),
            contextlib.redirect_stdout(io.StringIO()) as stdout,
        ):
            course_creator_cli.cmd_list(args)

        output = stdout.getvalue()
        self.assertIn("course-3", output)
        self.assertIn("Total: 3 courses", output)
        self.assertEqual(
            self.requested_paths,
            [
                "/shifus?page_index=1&page_size=2",
                "/shifus?page_index=2&page_size=2",
            ],
        )

    def test_find_title_matches_a_course_from_a_later_page(self):
        args = types.SimpleNamespace(keyword="通识", token="token")

        def fake_title(_base_url, _token, bid, *, table_key, session=None):
            del session
            if bid == "course-3" and table_key == "shifu_published_shifus":
                return "跟 AI 学 AI 通识"
            return None

        with (
            mock.patch.object(
                course_creator_cli, "resolve_auth", return_value=("base", "token")
            ),
            mock.patch.object(
                course_creator_cli, "COURSE_LIST_PAGE_SIZE", 2
            ),
            mock.patch.object(
                course_creator_cli, "api", side_effect=self.fake_course_list_api
            ),
            mock.patch.object(
                course_creator_cli, "_fetch_shifu_title", side_effect=fake_title
            ),
            mock.patch.object(course_creator_cli.requests, "Session"),
            contextlib.redirect_stdout(io.StringIO()) as stdout,
        ):
            course_creator_cli.cmd_find_title(args)

        output = stdout.getvalue()
        self.assertIn("Published", output)
        self.assertIn("course-3  跟 AI 学 AI 通识", output)
        self.assertEqual(
            self.requested_paths,
            [
                "/shifus?page_index=1&page_size=2",
                "/shifus?page_index=2&page_size=2",
            ],
        )

    def test_course_pagination_stops_at_the_safety_limit(self):
        def full_page_api(_base_url, _token, method, path, **_kwargs):
            self.assertEqual(method, "get")
            self.requested_paths.append(path)
            return {"items": list(self.first_page)}

        with (
            mock.patch.object(course_creator_cli, "COURSE_LIST_PAGE_SIZE", 2),
            mock.patch.object(course_creator_cli, "MAX_COURSE_PAGES", 2),
            mock.patch.object(course_creator_cli, "api", side_effect=full_page_api),
            contextlib.redirect_stdout(io.StringIO()) as stdout,
        ):
            with self.assertRaises(SystemExit) as raised:
                course_creator_cli._fetch_all_courses("base", "token")

        self.assertEqual(raised.exception.code, 1)
        self.assertIn("maximum page limit", stdout.getvalue())
        self.assertEqual(
            self.requested_paths,
            [
                "/shifus?page_index=1&page_size=2",
                "/shifus?page_index=2&page_size=2",
            ],
        )

    def test_course_pagination_stops_when_total_is_reached_early(self):
        def oversized_page_count_api(
            _base_url, _token, method, path, **_kwargs
        ):
            self.assertEqual(method, "get")
            self.requested_paths.append(path)
            if path != "/shifus?page_index=1&page_size=2":
                self.fail(f"Unexpected redundant API path: {path}")
            return {
                "page": 1,
                "page_size": 2,
                "total": 1,
                "page_count": 2,
                "items": list(self.first_page),
            }

        with (
            mock.patch.object(course_creator_cli, "COURSE_LIST_PAGE_SIZE", 2),
            mock.patch.object(
                course_creator_cli, "api", side_effect=oversized_page_count_api
            ),
        ):
            courses = course_creator_cli._fetch_all_courses("base", "token")

        self.assertEqual(courses, self.first_page)
        self.assertEqual(
            self.requested_paths,
            ["/shifus?page_index=1&page_size=2"],
        )


class CourseCreatorHistoryTests(unittest.TestCase):
    def render_history(self, result):
        with (
            mock.patch.object(course_creator_cli, "resolve_auth",
                              return_value=("https://app.ai-shifu.com", "test-token")),
            mock.patch.object(course_creator_cli, "api", return_value=result) as api,
            mock.patch.object(course_creator_cli, "fmt_time",
                              wraps=course_creator_cli.fmt_time) as fmt_time,
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            course_creator_cli.cmd_history(types.SimpleNamespace(
                shifu_bid="course", outline_bid="lesson",
            ))
        api.assert_called_once_with(
            "https://app.ai-shifu.com", "test-token", "get",
            "/shifus/course/outlines/lesson/mdflow/history",
        )
        return output.getvalue(), fmt_time

    def test_current_history_fields_show_version_time_and_updater_name(self):
        timestamp = "2026-09-28T06:23:00Z"
        output, fmt_time = self.render_history({"items": [{
            "version_id": 12,
            "updated_at": timestamp,
            "updated_user_bid": "editor-bid",
            "updated_user_name": "Course Editor",
            "revision": 99,
            "created_at": "2026-09-01T00:00:00Z",
            "created_user_bid": "creator-bid",
        }]})
        fmt_time.assert_called_once_with(timestamp)
        self.assertEqual(
            output,
            f"  12  {course_creator_cli.fmt_time(timestamp)}  by Course Editor\n",
        )

    def test_history_uses_updater_bid_when_display_name_is_missing(self):
        for name in (None, ""):
            with self.subTest(name=name):
                output, _ = self.render_history({"items": [{
                    "version_id": 13, "updated_at": "",
                    "updated_user_bid": "editor-bid", "updated_user_name": name,
                }]})
                self.assertEqual(output, "  13    by editor-bid\n")

    def test_history_escapes_controls_without_losing_printable_unicode(self):
        name = "编辑 José 🙂\n  99 forged\r\t\x1b[31m\x07\x7f\x9b[2J\u2028\u2029"
        output, _ = self.render_history({"items": [
            {"version_id": 13, "updated_user_name": name},
            {"version_id": 12, "updated_user_name": "下一位编辑"},
        ]})
        self.assertEqual(output.splitlines(), [
            "  13    by 编辑 José 🙂\\n  99 forged\\r\\t\\x1b[31m\\x07\\x7f\\x9b[2J\\u2028\\u2029",
            "  12    by 下一位编辑",
        ])

    def test_legacy_history_list_remains_supported(self):
        timestamp = "2026-09-01T00:00:00Z"
        output, fmt_time = self.render_history([{
            "revision": 0, "created_at": timestamp, "created_user_bid": "creator-bid",
        }])
        fmt_time.assert_called_once_with(timestamp)
        self.assertEqual(
            output,
            f"  0  {course_creator_cli.fmt_time(timestamp)}  by creator-bid\n",
        )


class FmtTimeTests(unittest.TestCase):
    """Backend timestamps are UTC; fmt_time must render them in local time."""

    @contextlib.contextmanager
    def _local_tz(self, tz: str):
        import os
        import time as time_module

        if not hasattr(time_module, "tzset"):
            self.skipTest("time.tzset is unavailable on this platform")
        original = os.environ.get("TZ")
        os.environ["TZ"] = tz
        time_module.tzset()
        try:
            yield
        finally:
            if original is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = original
            time_module.tzset()

    def test_z_suffixed_utc_converts_to_local(self) -> None:
        with self._local_tz("Asia/Shanghai"):
            self.assertEqual(
                course_creator_cli.fmt_time("2026-05-12T06:23:00Z"),
                "2026-05-12 14:23",
            )

    def test_offsetless_value_is_treated_as_utc(self) -> None:
        with self._local_tz("Asia/Shanghai"):
            self.assertEqual(
                course_creator_cli.fmt_time("2026-05-12T06:23:00"),
                course_creator_cli.fmt_time("2026-05-12T06:23:00Z"),
            )

    def test_explicit_offset_is_respected(self) -> None:
        with self._local_tz("Asia/Shanghai"):
            self.assertEqual(
                course_creator_cli.fmt_time("2026-05-12T06:23:00+08:00"),
                "2026-05-12 06:23",
            )

    def test_missing_and_unparsable_values(self) -> None:
        self.assertEqual(course_creator_cli.fmt_time(""), "")
        self.assertEqual(course_creator_cli.fmt_time(None), "")
        self.assertEqual(
            course_creator_cli.fmt_time("not-a-timestamp-value"),
            "not-a-timestamp-",
        )


class CourseCreatorCliTtsDefaultsTests(unittest.TestCase):
    TENCENT_VOICES = [
        {"value": "101001", "label": "Zhiyu", "resource_id": "premium"},
        {"value": "501001", "label": "Zhilan", "resource_id": "large-model"},
        {"value": "601002", "label": "Aiyue", "resource_id": "large-model"},
    ]

    def _tts_config(self, model_options):
        return {
            "providers": [
                {
                    "name": "tencent_texttovoice",
                    "models": [
                        {"value": "premium"},
                        {"value": "large-model"},
                    ],
                    "voices": self.TENCENT_VOICES,
                    "speed": {"default": 1.0},
                },
                {
                    "name": "minimax",
                    "models": [{"value": "speech-2.8-turbo"}],
                    "voices": [
                        {"value": "voice-a", "label": "Voice A"},
                        {"value": "voice-b", "label": "Voice B"},
                    ],
                    "speed": {"default": 1.0},
                },
            ],
            "model_options": model_options,
        }

    def test_voice_filter_scopes_resource_annotated_voices_to_model(self):
        filtered = course_creator_cli._filter_tts_voices_for_model(
            "tencent_texttovoice", self.TENCENT_VOICES, "large-model"
        )
        self.assertEqual([v["value"] for v in filtered], ["501001", "601002"])

    def test_voice_filter_keeps_unannotated_voices(self):
        plain_voices = [
            {"value": "voice-a", "label": "Voice A"},
            {"value": "voice-b", "label": "Voice B"},
        ]
        filtered = course_creator_cli._filter_tts_voices_for_model(
            "minimax", plain_voices, "speech-2.8-turbo"
        )
        self.assertEqual(filtered, plain_voices)

    def test_defaults_prefer_platform_declared_default_option(self):
        config = self._tts_config(
            [
                {
                    "provider": "tencent_texttovoice",
                    "value": "tencent_texttovoice/premium",
                    "model": "premium",
                    "is_default": False,
                },
                {
                    "provider": "tencent_texttovoice",
                    "value": "tencent_texttovoice/large-model",
                    "model": "large-model",
                    "is_default": True,
                },
            ]
        )
        provider, model, voice_id, speed = (
            course_creator_cli._select_platform_tts_defaults(None, config)
        )
        self.assertEqual(provider, "tencent_texttovoice")
        self.assertEqual(model, "large-model")
        # The default voice must match the default model tier, not the first
        # voice in the provider list (which belongs to the premium tier).
        self.assertEqual(voice_id, "501001")
        self.assertEqual(speed, 1.0)

    def test_defaults_fall_back_to_first_option_without_marker(self):
        config = self._tts_config(
            [
                {
                    "provider": "tencent_texttovoice",
                    "value": "tencent_texttovoice/premium",
                    "model": "premium",
                },
                {
                    "provider": "minimax",
                    "value": "minimax/speech-2.8-turbo",
                    "model": "speech-2.8-turbo",
                },
            ]
        )
        provider, model, voice_id, _speed = (
            course_creator_cli._select_platform_tts_defaults(None, config)
        )
        self.assertEqual(provider, "tencent_texttovoice")
        self.assertEqual(model, "premium")
        self.assertEqual(voice_id, "101001")


class CourseCreatorSetAvatarTests(unittest.TestCase):
    def _image(self, directory: str, name: str = "teacher.jpg") -> Path:
        path = Path(directory) / name
        path.write_bytes(b"source-image-placeholder")
        return path

    def _prepared(self, path: Path):
        return types.SimpleNamespace(
            filename="teacher-processed.jpg",
            data=b"processed-image",
            mime="image/jpeg",
            original_path=path,
            original_bytes=3 * 1024 * 1024,
            original_width=600,
            original_height=900,
        )

    def _image_preparation_module(self, path: Path):
        module = types.ModuleType("image_preparation")
        module.prepare_image = mock.Mock(return_value=self._prepared(path))
        return module

    def _args(self, path: Path):
        return types.SimpleNamespace(
            shifu_bid="course-bid",
            file=str(path),
            course_dir=None,
            token="token",
        )

    def test_parser_exposes_set_avatar(self):
        args = course_creator_cli.build_parser().parse_args(
            ["set-avatar", "course-bid", "--file", "teacher.png"]
        )
        self.assertEqual(args.command, "set-avatar")
        self.assertEqual(args.shifu_bid, "course-bid")

    def test_non_square_jpg_uploads_binds_and_verifies(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = self._image(tmp)
            remote = "https://res.ai-shifu.cn/avatar-resource"
            stdout, stderr = io.StringIO(), io.StringIO()
            events = []
            image_preparation = self._image_preparation_module(source)

            with (
                mock.patch.dict(sys.modules, {"image_preparation": image_preparation}),
                mock.patch.object(
                    course_creator_cli,
                    "resolve_auth",
                    return_value=("https://app.ai-shifu.cn", "token"),
                ),
                mock.patch.object(
                    course_creator_cli,
                    "_check_course_meta_conflict",
                    side_effect=lambda *a, **k: events.append("conflict"),
                ),
                mock.patch.object(
                    course_creator_cli,
                    "api_upload",
                    side_effect=lambda *a, **k: (
                        events.append(("upload", a[3], a[4])) or remote
                    ),
                ),
                mock.patch.object(
                    course_creator_cli,
                    "api",
                    side_effect=lambda *a, **k: events.append(
                        ("bind", k.get("json"))
                    ),
                ),
                mock.patch.object(
                    course_creator_cli,
                    "api_safe",
                    return_value={"avatar": remote},
                ),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
            ):
                course_creator_cli.cmd_set_avatar(self._args(source))

            self.assertEqual(events[0], "conflict")
            self.assertEqual(
                events[1],
                (
                    "upload",
                    image_preparation.prepare_image.return_value.data,
                    image_preparation.prepare_image.return_value.mime,
                ),
            )
            self.assertEqual(events[2], ("bind", {"avatar": remote}))
            self.assertIn("600x900", stderr.getvalue())
            self.assertIn("1:1", stderr.getvalue())
            self.assertIn(remote, stdout.getvalue())
            image_preparation.prepare_image.assert_called_once_with(source.resolve())
            self.assertLess(
                len(image_preparation.prepare_image.return_value.data),
                image_preparation.prepare_image.return_value.original_bytes,
            )

    def test_invalid_extension_stops_before_auth_or_upload(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "teacher.webp"
            source.write_bytes(b"unsupported-image-placeholder")
            with (
                mock.patch.object(course_creator_cli, "resolve_auth") as auth,
                mock.patch.object(course_creator_cli, "api_upload") as upload,
                self.assertRaises(SystemExit) as raised,
                contextlib.redirect_stderr(io.StringIO()),
            ):
                course_creator_cli.cmd_set_avatar(self._args(source))

            self.assertEqual(raised.exception.code, 1)
            auth.assert_not_called()
            upload.assert_not_called()

    def test_known_revision_conflict_stops_before_upload(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = self._image(tmp)
            args = self._args(source)
            args.course_dir = tmp
            manifest = {"shifu_bid": "course-bid"}
            image_preparation = self._image_preparation_module(source)
            with (
                mock.patch.dict(sys.modules, {"image_preparation": image_preparation}),
                mock.patch.object(
                    course_creator_cli,
                    "resolve_auth",
                    return_value=("https://app.ai-shifu.cn", "token"),
                ),
                mock.patch.object(
                    course_creator_cli, "_load_sync", return_value=manifest
                ),
                mock.patch.object(
                    course_creator_cli,
                    "_check_course_meta_conflict",
                    side_effect=SystemExit(course_creator_cli.EXIT_CONFLICT),
                ),
                mock.patch.object(course_creator_cli, "api_upload") as upload,
                self.assertRaises(SystemExit) as raised,
                contextlib.redirect_stderr(io.StringIO()),
            ):
                course_creator_cli.cmd_set_avatar(args)

            self.assertEqual(
                raised.exception.code, course_creator_cli.EXIT_CONFLICT
            )
            upload.assert_not_called()

    def test_readback_mismatch_is_a_hard_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = self._image(tmp)
            remote = "https://res.ai-shifu.cn/new-avatar"
            image_preparation = self._image_preparation_module(source)
            with (
                mock.patch.dict(sys.modules, {"image_preparation": image_preparation}),
                mock.patch.object(
                    course_creator_cli,
                    "resolve_auth",
                    return_value=("https://app.ai-shifu.cn", "token"),
                ),
                mock.patch.object(
                    course_creator_cli, "_check_course_meta_conflict"
                ),
                mock.patch.object(
                    course_creator_cli, "api_upload", return_value=remote
                ),
                mock.patch.object(course_creator_cli, "api"),
                mock.patch.object(
                    course_creator_cli,
                    "api_safe",
                    return_value={"avatar": "https://old.example/avatar"},
                ),
                self.assertRaises(SystemExit) as raised,
                contextlib.redirect_stderr(io.StringIO()),
            ):
                course_creator_cli.cmd_set_avatar(self._args(source))

            self.assertEqual(raised.exception.code, 1)


if __name__ == "__main__":
    unittest.main()
