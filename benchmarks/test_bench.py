"""Checks for the platform-independent parts; no browser needed."""
import contextlib
import io
import json
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

import bench
import flags
import pages
import report
from cdp import CDPError


def result(label, value, cpu="x"):
    samples = [{"browser": label, "metric": "startup_warm", "unit": "ms", "value": v}
               for v in (value - 1, value, value + 10)]
    return {"complete": True, "system": {"cpu": cpu}, "settings": {"settle": 30},
            "browsers": {label: {}}, "summary": bench.summarise(samples)}


class Tests(unittest.TestCase):
    def compare(self, *results, extra=()):
        with tempfile.TemporaryDirectory() as directory:
            paths = []
            for index, data in enumerate(results):
                paths.append(str(Path(directory, f"{index}.json")))
                Path(paths[-1]).write_text(json.dumps(data), "utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                bench.main(["compare", *paths, *extra])
            return output.getvalue()

    def test_summary_uses_median(self):
        row = result("a", 100)["summary"][0]
        self.assertEqual((row["n"], row["median"], row["min"], row["max"]),
                         (3, 100, 99, 110))

    def test_poll_retries_until_the_page_is_ready(self):
        replies = [CDPError("context destroyed"), False, True]

        def evaluate(condition, session):
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

        browser = mock.Mock()
        browser.cdp.evaluate = evaluate
        browser.tree.process.poll.return_value = None
        run = bench.Run(None, None, None)
        self.assertTrue(run.poll(browser, "s", "done", 5))
        self.assertEqual(replies, [])
        replies.append(False)
        self.assertFalse(run.poll(browser, "s", "done", 0))

    def test_tab_page_completion_needs_no_frame(self):
        self.assertIn("benchmarkDone", pages.TAB_PAGE)
        self.assertNotIn("requestAnimationFrame", pages.TAB_PAGE)

    def test_memory_totals_split_by_process_type(self):
        processes = {1: {"private_bytes": 5, "private_working_set": 3, "working_set": 9},
                     2: {"private_bytes": 7, "private_working_set": 4, "working_set": 9}}
        totals = bench.total_memory(processes, {1: "browser", 3: "renderer"})
        self.assertEqual(totals["private_working_set"], 7)
        self.assertEqual(totals["browser_private_working_set"], 3)
        self.assertEqual(totals["unlisted_private_working_set"], 4)
        self.assertEqual(totals["untracked_processes"], 1)
        del processes[2]["private_working_set"]
        self.assertNotIn("private_working_set", bench.total_memory(processes, {}))

    def test_gpu_memory_sums_only_the_browser_tree(self):
        text = ("pid_1_luid_0x0_0x1_phys_0 100 10\r\n"
                "pid_1_luid_0x0_0x2_phys_0 5 1\r\npid_9_luid_0x0_0x1_phys_0 7 7\r\n")
        self.assertEqual(bench.gpu_memory(text, {1, 2}),
                         {"dedicated": 105, "shared": 11})
        self.assertIsNone(bench.gpu_memory("", {1}))

    def test_flag_variants_merge_features_into_one_switch(self):
        args = flags.arguments("chrome.exe", list(flags.VARIANTS), [], 5)
        options = bench.parser().parse_args(args)
        self.assertEqual(options.browser[0][0], "baseline")
        combined = [a for label, a in options.browser_arg_for if label == "all"]
        names = [a.split("=")[0] for a in combined]
        self.assertEqual(len(names), len(set(names)))
        for label, arg in options.browser_arg_for:
            name, value = arg.split("=", 1)
            merged = next(a for a in combined if a.startswith(name + "="))
            self.assertLessEqual(set(value.split(",")),
                                 set(merged.split("=", 1)[1].split(",")), label)
        self.assertEqual(options.iterations, 5)

    def test_flag_screening_is_one_run_and_validation_is_five(self):
        def parse(*argv):
            with mock.patch.object(bench, "main") as run:
                run.return_value = None
                flags.main(["chrome.exe", *argv])
            options = bench.parser().parse_args(run.call_args.args[0])
            return options.iterations, [label for label, _ in options.browser]

        self.assertEqual(parse(), (1, [*flags.QUICK, "control"]))
        self.assertNotIn("spare", flags.QUICK)
        self.assertNotIn("all", flags.QUICK)
        self.assertEqual(parse("--validate", "tiles"), (5, ["baseline", "tiles"]))
        self.assertEqual(parse("--iterations", "3"), (3, [*flags.QUICK, "control"]))

    def test_short_screen_groups_every_screened_flag(self):
        def switches(labels):
            return {v for label in labels for a in flags.VARIANTS[label]
                    for v in a.split("=", 1)[1].split(",")}

        self.assertEqual(switches(flags.SHORT), switches(flags.QUICK))
        with mock.patch.object(bench, "main", return_value=None) as run:
            flags.main(["chrome.exe", "--short"])
        options = bench.parser().parse_args(run.call_args.args[0])
        self.assertEqual([label for label, _ in options.browser],
                         ["baseline", "gpu", "renderer", "control"])
        self.assertEqual((options.early, options.late), (60, 330))

    def test_memory_page_keeps_existing_workload_hash(self):
        self.assertNotIn("/session", pages.ROUTES)

    def test_screening_separates_renderer_and_gpu_savings(self):
        def rows(label, renderer, total, switch=100):
            return [{"browser": label, "metric": m, "median": v} for m, v in (
                (flags.RENDERER[0], renderer), (flags.GPU[0], total),
                ("memory_tab_switch_max", switch))]

        summary = (rows("baseline", 500, 700) + rows("control", 520, 705)
                   + rows("heap", 450, 700) + rows("webgl", 505, 650, 200))
        found = {k: (v["renderer"], v["gpu"], v["slower"])
                 for k, v in flags.verdicts(summary).items()}
        self.assertEqual(found, {"heap": (True, False, False),
                                 "webgl": (False, True, True)})

    def test_report_marks_gpu_results_indicative_on_software_rendering(self):
        rows = [{"browser": b, "metric": m, "median": v}
                for b, v in (("baseline", 500), ("control", 505), ("heap", 450))
                for m in (flags.RENDERER[0], flags.GPU[0])]
        data = {"complete": True, "summary": rows,
                "system": {"cpu": "EPYC", "logical_cpus": 4, "ram_bytes": 2**34},
                "browsers": {"baseline": {"gl_renderer": "Microsoft Basic Render"}}}
        text = report.report(data, "1024x768")
        self.assertIn("software rendering", text)
        self.assertIn("| heap | yes | saving (-52) | indicative: saving (-52) |", text)
        data.update(complete=False, error="boom", summary=[])
        self.assertIn("boom", report.report(data, "unknown"))

    def test_compare_rejects_older_schema(self):
        old, new = result("stock", 100), result("fork", 80)
        new["schema"] = 2
        with self.assertRaises(SystemExit):
            self.compare(old, new)

    def test_compare_reports_change_from_first(self):
        self.assertIn("-20.0%", self.compare(result("stock", 100), result("fork", 80)))

    def test_compare_rejects_other_machine_unless_forced(self):
        runs = result("stock", 100), result("fork", 80, cpu="y")
        with self.assertRaises(SystemExit):
            self.compare(*runs)
        self.assertIn("-20.0%", self.compare(*runs, extra=["--force"]))

    def test_server_serves_each_loopback_address_and_logs(self):
        server = pages.Server()
        try:
            url = server.url("/tab", "t1", "127.0.0.2")
            with urllib.request.urlopen(url) as response:
                self.assertEqual(response.status, 200)
            self.assertIn("127.0.0.2", server.log[-1])
            self.assertIn("/tab?id=t1", server.log[-1])
        finally:
            server.close()

    def test_browser_arg_for_needs_a_known_label(self):
        with tempfile.NamedTemporaryFile() as exe:
            with self.assertRaisesRegex(SystemExit, "no browser labelled"):
                bench.main(["run", "--browser", f"on={exe.name}",
                            "--browser-arg-for", "off=--x"], backend=object())

    def test_server_records_ready_pages(self):
        server = pages.Server()
        try:
            urllib.request.urlopen(server.url("/ready", "t1")).close()
            server.wait_ready(["t1"], 5)
            with self.assertRaises(TimeoutError):
                server.wait_ready(["t2"], 0.1)
        finally:
            server.close()


if __name__ == "__main__":
    unittest.main()
