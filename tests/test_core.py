import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from reposhuttle import (
    AppState,
    CommandRunner,
    ConfigStore,
    CopierError,
    CopierHTTPServer,
    CopyRequest,
    MigrationService,
    ValidationError,
    parse_repository_list,
    require_json_boolean,
)


class RepositoryListTests(unittest.TestCase):
    def test_accepts_supported_formats_ignores_comments_and_deduplicates(self):
        source = """
        # projects to copy
        alpha
        SourceUser/beta
        https://github.com/SourceUser/gamma.git
        git@github.com:SourceUser/delta.git
        alpha # duplicate
        """

        self.assertEqual(
            parse_repository_list(source, "SourceUser"),
            ["alpha", "beta", "gamma", "delta"],
        )

    def test_rejects_repository_from_another_owner(self):
        with self.assertRaisesRegex(ValidationError, "does not match"):
            parse_repository_list("SomeoneElse/project", "SourceUser")

    def test_rejects_invalid_repository_name(self):
        with self.assertRaisesRegex(ValidationError, "invalid repository"):
            parse_repository_list("not a repository", "SourceUser")


class JSONInputTests(unittest.TestCase):
    def test_rejects_string_that_looks_like_false(self):
        with self.assertRaisesRegex(ValidationError, "JSON boolean"):
            require_json_boolean({"copy_all": "false"}, "copy_all")


class ConfigStoreTests(unittest.TestCase):
    def test_default_construction_uses_resolved_config_root(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            with mock.patch(
                "reposhuttle.default_config_root",
                return_value=root,
            ):
                store = ConfigStore()

            self.assertEqual(store.env_path, root / ".env")
            self.assertEqual(store.repository_path, root / "repositories.txt")

    def test_saves_and_loads_tokens_without_exposing_them_in_public_config(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            store = ConfigStore(root)

            store.save_tokens("source-secret", "destination-secret")

            self.assertEqual(
                store.load_tokens(),
                ("source-secret", "destination-secret"),
            )
            self.assertEqual(
                store.public_config(),
                {
                    "source_token_configured": True,
                    "destination_token_configured": True,
                },
            )

            if os.name != "nt":
                self.assertEqual(store.env_path.stat().st_mode & 0o777, 0o600)


class CommandRunnerTests(unittest.TestCase):
    def test_token_is_passed_only_through_environment(self):
        completed = mock.Mock(returncode=0, stdout="")
        logs = []
        runner = CommandRunner(logs.append)

        with mock.patch("subprocess.run", return_value=completed) as run:
            runner.git(["fetch", "--all"], token="top-secret-token")

        command = run.call_args.args[0]
        environment = run.call_args.kwargs["env"]
        self.assertNotIn("top-secret-token", " ".join(command))
        self.assertNotIn("top-secret-token", "\n".join(logs))
        self.assertEqual(environment["GITHUB_COPIER_TOKEN"], "top-secret-token")


class MigrationServiceTests(unittest.TestCase):
    def test_empty_repository_is_created_without_attempting_an_invalid_push(self):
        source_api = mock.Mock()
        source_api.authenticated_user.return_value = "SourceUser"
        source_api.repository.return_value = {
            "name": "empty-project",
            "visibility": "private",
            "default_branch": None,
            "archived": False,
        }
        destination_api = mock.Mock()
        destination_api.authenticated_user.return_value = "DestinationUser"
        destination_api.repository_exists.return_value = False

        runner = mock.Mock()
        runner.git.return_value = mock.Mock(returncode=1, stdout="")
        state = AppState()
        service = MigrationService(state)
        service.runner = runner

        with mock.patch(
            "reposhuttle.GitHubAPI",
            side_effect=[source_api, destination_api],
        ):
            service.execute(
                CopyRequest(
                    "source-token",
                    "destination-token",
                    "empty-project",
                )
            )

        self.assertEqual(state.snapshot()["phase"], "complete")
        destination_api.create_repository.assert_called_once()
        commands = [call.args[0] for call in runner.git.call_args_list]
        self.assertNotIn(
            [
                "push",
                "--mirror",
                "https://github.com/DestinationUser/empty-project.git",
            ],
            commands,
        )

    def test_second_source_git_failure_prevents_any_destination_creation(self):
        source_api = mock.Mock()
        source_api.authenticated_user.return_value = "SourceUser"
        source_api.repository.return_value = {
            "name": "project",
            "visibility": "private",
            "default_branch": "main",
            "archived": False,
        }
        destination_api = mock.Mock()
        destination_api.authenticated_user.return_value = "DestinationUser"
        destination_api.repository_exists.return_value = False

        runner = mock.Mock()
        runner.git.side_effect = [
            mock.Mock(returncode=0, stdout=""),
            CopierError("source Git access denied"),
        ]
        state = AppState()
        service = MigrationService(state)
        service.runner = runner

        with mock.patch(
            "reposhuttle.GitHubAPI",
            side_effect=[source_api, destination_api],
        ):
            service.execute(
                CopyRequest(
                    "source-token",
                    "destination-token",
                    "project-one\nproject-two",
                )
            )

        self.assertEqual(state.snapshot()["phase"], "failed")
        destination_api.create_repository.assert_not_called()

    def test_nonempty_repository_runs_lfs_and_mirror_steps_in_order(self):
        source_api = mock.Mock()
        source_api.authenticated_user.return_value = "SourceUser"
        source_api.repository.return_value = {
            "name": "project",
            "visibility": "private",
            "default_branch": "main",
            "archived": False,
        }
        destination_api = mock.Mock()
        destination_api.authenticated_user.return_value = "DestinationUser"
        destination_api.repository_exists.return_value = False

        def git_result(arguments, **_kwargs):
            if arguments[0] == "show-ref":
                return mock.Mock(returncode=0, stdout="")
            if arguments[0] == "for-each-ref":
                return mock.Mock(returncode=0, stdout="abc refs/heads/main\n")
            if arguments[0] == "ls-remote" and "--refs" in arguments:
                return mock.Mock(returncode=0, stdout="abc refs/heads/main\n")
            return mock.Mock(returncode=0, stdout="")

        runner = mock.Mock()
        runner.git.side_effect = git_result
        chronology = mock.Mock()
        chronology.attach_mock(runner.git, "git")
        chronology.attach_mock(destination_api.create_repository, "create")

        state = AppState()
        service = MigrationService(state)
        service.runner = runner

        with mock.patch(
            "reposhuttle.GitHubAPI",
            side_effect=[source_api, destination_api],
        ):
            service.execute(
                CopyRequest("source-token", "destination-token", "project")
            )

        events = chronology.mock_calls
        fetch_index = next(
            index
            for index, call in enumerate(events)
            if call[0] == "git" and call.args[0][:2] == ["lfs", "fetch"]
        )
        create_index = next(
            index for index, call in enumerate(events) if call[0] == "create"
        )
        mirror_index = next(
            index
            for index, call in enumerate(events)
            if call[0] == "git" and call.args[0][:2] == ["push", "--mirror"]
        )
        lfs_push_index = next(
            index
            for index, call in enumerate(events)
            if call[0] == "git" and call.args[0][:2] == ["lfs", "push"]
        )

        self.assertLess(fetch_index, create_index)
        self.assertLess(create_index, mirror_index)
        self.assertLess(mirror_index, lfs_push_index)
        self.assertEqual(state.snapshot()["phase"], "complete")

    def test_existing_destination_stops_before_any_git_or_creation(self):
        source_api = mock.Mock()
        source_api.authenticated_user.return_value = "SourceUser"
        source_api.repository.return_value = {
            "name": "project",
            "visibility": "private",
        }
        destination_api = mock.Mock()
        destination_api.authenticated_user.return_value = "DestinationUser"
        destination_api.repository_exists.return_value = True

        runner = mock.Mock()
        state = AppState()
        service = MigrationService(state)
        service.runner = runner

        with mock.patch(
            "reposhuttle.GitHubAPI",
            side_effect=[source_api, destination_api],
        ):
            service.execute(
                CopyRequest("source-token", "destination-token", "project")
            )

        self.assertEqual(state.snapshot()["phase"], "failed")
        runner.git.assert_not_called()
        destination_api.create_repository.assert_not_called()


class AppStateTests(unittest.TestCase):
    def test_public_snapshot_contains_progress_but_never_tokens(self):
        state = AppState()
        state.begin(total=3, source_owner="SourceUser", destination_owner="DestUser")
        state.log("Starting")

        snapshot = state.snapshot()

        self.assertTrue(snapshot["running"])
        self.assertEqual(snapshot["total"], 3)
        self.assertEqual(snapshot["source_owner"], "SourceUser")
        self.assertNotIn("source_token", snapshot)
        self.assertNotIn("destination_token", snapshot)

    def test_reservation_prevents_a_second_job_during_token_validation(self):
        state = AppState()
        state.reserve()

        with self.assertRaisesRegex(RuntimeError, "already running"):
            state.reserve()


class LocalHTTPAPITests(unittest.TestCase):
    def test_config_requires_request_key_and_never_returns_saved_tokens(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            config = ConfigStore(Path(temporary_directory))
            config.save_tokens("source-secret", "destination-secret")
            try:
                server = CopierHTTPServer(("127.0.0.1", 0), config, AppState())
            except PermissionError:
                self.skipTest("the execution sandbox blocks localhost sockets")
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base_url = f"http://127.0.0.1:{server.server_address[1]}"

            try:
                with self.assertRaises(urllib.error.HTTPError) as context:
                    urllib.request.urlopen(f"{base_url}/api/config")
                self.assertEqual(context.exception.code, 403)

                request = urllib.request.Request(
                    f"{base_url}/api/config",
                    headers={"X-Copier-Key": server.request_key},
                )
                with urllib.request.urlopen(request) as response:
                    payload = response.read().decode("utf-8")

                self.assertIn('"source_token_configured": true', payload)
                self.assertNotIn("source-secret", payload)
                self.assertNotIn("destination-secret", payload)

                invalid_request = urllib.request.Request(
                    f"{base_url}/api/start",
                    data=json.dumps(
                        {
                            "repository_text": "project",
                            "copy_all": "false",
                        }
                    ).encode("utf-8"),
                    method="POST",
                    headers={
                        "Content-Type": "application/json",
                        "X-Copier-Key": server.request_key,
                    },
                )
                with self.assertRaises(urllib.error.HTTPError) as invalid_context:
                    urllib.request.urlopen(invalid_request)
                self.assertEqual(invalid_context.exception.code, 400)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
