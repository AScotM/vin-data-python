"""Offline regression tests. Run with python3 -m unittest -v."""

import contextlib
import csv
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main

# 49 CFR 565.15(c), Table VI, with the published check digit inserted.
SAMPLE = "1G4AH59H45G118341"
BUS = "1M8GDM9AXKP042788"


class VinChecks(unittest.TestCase):
    def test_published_example(self):
        self.assertEqual(main.calculate_check_digit(SAMPLE), "4")
        self.assertTrue(main.is_valid_vin(SAMPLE, True))

    def test_remainder_ten(self):
        self.assertEqual(main.calculate_check_digit(BUS), "X")

    def test_optional_check(self):
        for vin, expected in [("1HGCM82633A123456", "7"), ("WDBBA48D7KA093694", "5")]:
            self.assertTrue(main.is_valid_vin(vin))
            result = main.inspect_vin(vin, check_digit=True)
            self.assertFalse(result.valid)
            self.assertEqual(result.expected_digit, expected)

    def test_forbidden_characters(self):
        for char in "IOQioq_! Аſ０":
            with self.subTest(char=char):
                self.assertFalse(main.is_valid_vin(char + SAMPLE[1:]))

    def test_length(self):
        for raw in ("", SAMPLE[:-1], SAMPLE + "0", "ABC1234INVALID5678", None):
            self.assertFalse(main.is_valid_vin(raw))

    def test_sections_and_years(self):
        result = main.inspect_vin(SAMPLE.lower())
        self.assertEqual((result.wmi, result.vds, result.vis), ("1G4", "AH59H4", "5G118341"))
        self.assertEqual(result.possible_years, (2005, 2035))
        self.assertEqual(main.model_years(SAMPLE, True), (2005,))
        self.assertEqual(main.model_years(SAMPLE[:6] + "A" + SAMPLE[7:], True), (2035,))
        self.assertEqual(main.model_years(SAMPLE[:9] + "0" + SAMPLE[10:]), ())

    def test_unknown_wmi(self):
        result = main.inspect_vin("ZZZ" + SAMPLE[3:])
        self.assertTrue(result.valid)
        self.assertIsNone(result.manufacturer)

    def test_extraction_boundaries(self):
        self.assertEqual(main.extract_vins(f"({SAMPLE}), {BUS}."), [SAMPLE, BUS])
        self.assertEqual(main.extract_vins(f"_{SAMPLE} {BUS}1"), [])


class CommandTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def run_cli(self, *args, stdin="", code=0):
        out, err = io.StringIO(), io.StringIO()
        with (
            patch("sys.stdin", io.StringIO(stdin)),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            status = main.main(list(map(str, args)))
        self.assertEqual(status, code, err.getvalue())
        return out.getvalue(), err.getvalue()

    def test_duplicate_order(self):
        out, _ = self.run_cli("--format", "json", stdin=f"{SAMPLE}\n\n{SAMPLE.lower()}\n")
        report = json.loads(out)
        self.assertEqual(report["summary"]["duplicates"], 1)
        self.assertEqual(report["results"][1]["duplicate_of"], 1)
        self.assertEqual(report["results"][1]["line"], 3)

    def test_original_demo(self):
        text = "1HGCM82633A123456, WDBBA48D7KA093694 and ABC1234INVALID5678, 5YJSA1E26FF10130O"
        out, _ = self.run_cli("--extract", "--format", "json", stdin=text, code=1)
        self.assertEqual(json.loads(out)["summary"]["failed"], 2)

    def test_empty(self):
        _, err = self.run_cli("--extract", stdin="No VIN here", code=2)
        self.assertIn("No VIN", err)

    def test_text(self):
        out, _ = self.run_cli(SAMPLE, "--us-light", "--check-digit")
        self.assertIn("PASS", out)
        self.assertIn("2005", out)
        self.assertNotIn("2035", out)

    def test_custom_labels(self):
        db = self.root / "wmi.csv"
        db.write_text('wmi,manufacturer\n1G4,"Demo, Inc."\n', encoding="utf-8")
        out, _ = self.run_cli(SAMPLE, "--wmi-file", db, "--format", "csv")
        self.assertEqual(next(csv.DictReader(io.StringIO(out)))["manufacturer"], "Demo, Inc.")
        db.write_text("wmi,manufacturer\n1G4,A\n1g4,B\n")
        self.run_cli(SAMPLE, "--wmi-file", db, code=2)

    def test_file_round_trip(self):
        source = self.root / "input"
        source.write_text(SAMPLE + "\n" + BUS, encoding="utf-8-sig")
        target = self.root / "report.json"
        self.run_cli("-f", source, "-o", target, "--format", "json", "--check-digit")
        self.assertEqual(json.loads(target.read_text())["summary"]["passed"], 2)

    def test_output_collision(self):
        source = self.root / "input"
        source.write_text(SAMPLE)
        alias = self.root / "alias"
        os.link(source, alias)
        for dest in (source, alias):
            self.run_cli("-f", source, "-o", dest, code=2)
            self.assertEqual(source.read_text(), SAMPLE)

    def test_failed_export_preserves_original(self):
        target = self.root / "report"
        target.write_text("old")
        with patch.object(main, "write_report", side_effect=OSError("disk full")):
            self.run_cli(SAMPLE, "-o", target, code=2)
        self.assertEqual(target.read_text(), "old")

    def test_csv_prefix(self):
        out, _ = self.run_cli("=1+1", "--format", "csv", code=1)
        self.assertEqual(next(csv.DictReader(io.StringIO(out)))["original"], "'=1+1")


if __name__ == "__main__":
    unittest.main()
