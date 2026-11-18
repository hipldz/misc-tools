import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from dashboard import __version__
from dashboard.cli import build_parser, main, parse_args
from dashboard.web import serve
from tests.helpers import repository, cleanup_fixture


class CliTests(unittest.TestCase):
    def test_browser_option_is_a_flag(self):
        self.assertFalse(parse_args([]).no_open)
        self.assertTrue(parse_args(["--no-open"]).no_open)

    def test_cli_rejects_unknown_names_and_flag_values(self):
        for argv in (["--no-browser"], ["--no-brower"], ["--defaut-path", "."],
                     ["--no-o"], ["--no-open=false"], ["--no-open", "true"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                parse_args(argv)
            self.assertEqual(error.exception.code, 2)

    def test_browser_options_control_startup(self):
        for argv, opens_browser in (([], True), (["--no-open"], False)):
            with self.subTest(argv=argv):
                app, tasks = Mock(), Mock()
                app.extensions = {"tasks": tasks}
                with patch("dashboard.web.create_app", return_value=app), patch("dashboard.web.threading.Timer") as timer:
                    serve(parse_args(argv))
                self.assertEqual(timer.called, opens_browser)
                if opens_browser:
                    timer.return_value.start.assert_called_once_with()
                app.run.assert_called_once_with(host="127.0.0.1", port=8765, threaded=True, use_reloader=False)
                tasks.close.assert_called_once_with()

    def test_help_lists_supported_options(self):
        help_text = build_parser().format_help()
        for option in ("--no-open", "--default-path", "--version"):
            self.assertIn(option, help_text)
        self.assertEqual(parse_args([]).default_paths, [])
        self.assertEqual(parse_args(["--default-path", "."]).default_paths, ["."])

    def test_multiple_default_paths(self):
        self.assertEqual(parse_args(["--default-path", "one", "--default-path", "two"]).default_paths, ["one", "two"])

    def test_version_exits_successfully(self):
        for option in ("--version", "-V"):
            output = io.StringIO()
            with contextlib.redirect_stdout(output), self.assertRaises(SystemExit) as error:
                main([option])
            self.assertEqual(error.exception.code, 0)
            self.assertIn(__version__, output.getvalue())

    def test_port_range_is_validated(self):
        for port in ("0", "-1", "65536", "abc"):
            with self.subTest(port=port), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                parse_args(["--port", port])
            self.assertEqual(error.exception.code, 2)
        for port in (1, 8765, 65535):
            self.assertEqual(parse_args(["--port", str(port)]).port, port)

    def test_startup_sync_options(self):
        args = parse_args(["--sync-interval", "300", "--git-proxy", "http://127.0.0.1:7890", "--fetch-workers", "2", "--no-open", "--default-path", "."])
        self.assertEqual(args.sync_interval, 300)
        self.assertEqual(args.fetch_workers, 2)
        self.assertTrue(args.no_open)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parse_args(["--fetch-workers", "0"])

    def test_snapshot_cli_round_trip_requires_explicit_import_force(self):
        temporary = tempfile.mkdtemp(prefix="gfd-cli-")
        try:
            repo = repository(temporary)
            file = repo / "README.md"
            file.write_text("snapshot contents", encoding="utf-8")
            archive = Path(temporary) / "snapshot.zip"
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(["--export", str(repo), "--output", str(archive)]), 0)
                self.assertEqual(main(["--export", str(repo), "--output", str(archive)]), 2)
                file.write_text("different", encoding="utf-8")
                self.assertEqual(main(["--import", str(repo), str(archive)]), 2)
                self.assertEqual(main(["--import", str(repo), str(archive), "--force"]), 0)
            self.assertEqual(file.read_text(encoding="utf-8"), "snapshot contents")
        finally:
            cleanup_fixture(temporary)
