#!/usr/bin/env python3
"""Offline VIN format checks, optional US check digit and batch reporting."""

import argparse
import csv
import json
import os
import re
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

VERSION = "2.0.0"

# Position 9 has zero weight because it holds the check digit itself.
# See 49 CFR 565.15(c), Tables III through VI.
WEIGHTS = (8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2)
LETTER_GROUPS = {
    1: "AJ",
    2: "BKS",
    3: "CLT",
    4: "DMU",
    5: "ENV",
    6: "FW",
    7: "GPX",
    8: "HY",
    9: "RZ",
}
VALUES = {str(n): n for n in range(10)}
for value, letters in LETTER_GROUPS.items():
    for letter in letters:
        VALUES[letter] = value

YEAR_CODES = "ABCDEFGHJKLMNPRSTVWXY123456789"

# A small set of manufacturer or make labels. Extend it with --wmi-file.
MANUFACTURERS = {
    "1G4": "General Motors / Buick",
    "1HG": "Honda",
    "1M8": "Motor Coach Industries",
    "2HG": "Honda",
    "5YJ": "Tesla",
    "JTD": "Toyota",
    "WAU": "Audi",
    "WBA": "BMW",
    "WDB": "Mercedes-Benz",
    "WVW": "Volkswagen",
    "YV1": "Volvo Cars",
}

# Keep I, O and Q during extraction so validation can explain their rejection.
# Unicode word boundaries prevent matching part of a longer identifier.
CANDIDATE = re.compile(r"(?<!\w)[A-Za-z0-9]{16,18}(?!\w)")


@dataclass
class Result:
    line: int
    original: str
    vin: str
    valid: bool
    errors: list[str]
    duplicate_of: int | None = None
    wmi: str | None = None
    manufacturer: str | None = None
    vds: str | None = None
    vis: str | None = None
    year_code: str | None = None
    possible_years: tuple[int, ...] = ()
    check_digit: str | None = None
    expected_digit: str | None = None


def normalize(raw: str) -> str:
    """Uppercase ASCII only. Never convert a Unicode lookalike to a VIN letter."""
    return raw.upper() if raw.isascii() else raw


def extract_vins(text: str) -> list[str]:
    """Compatibility helper returning standalone 17-character candidates."""
    return [word for word in CANDIDATE.findall(text) if len(word) == 17]


def format_errors(vin: str) -> list[str]:
    errors = []
    if len(vin) != 17:
        errors.append(f"Expected 17 characters, received {len(vin)}")
    for position, char in enumerate(vin, start=1):
        if char in "IOQ":
            errors.append(f"Position {position} contains forbidden letter {char}")
        elif char not in VALUES:
            errors.append(f"Position {position} contains invalid character {char!a}")
        if len(errors) == 5:
            break
    return errors


def calculate_check_digit(vin: str) -> str:
    """Calculate the ninth character from the other sixteen characters."""
    vin = normalize(vin)
    if format_errors(vin):
        raise ValueError("Check digit calculation requires a correctly formatted VIN")
    total = sum(VALUES[char] * weight for char, weight in zip(vin, WEIGHTS))
    remainder = total % 11
    return "X" if remainder == 10 else str(remainder)


def model_years(vin: str, light_vehicle: bool = False) -> tuple[int, ...]:
    """Interpret position 10 within the two US model-year cycles 1980–2039."""
    code = vin[9]
    if code not in YEAR_CODES:
        return ()
    offset = YEAR_CODES.index(code)
    earlier = 1980 + offset
    later = 2010 + offset
    if light_vehicle:
        return (earlier,) if vin[6].isdigit() else (later,)
    return earlier, later


def load_manufacturers(path: Path | None) -> dict[str, str]:
    labels = MANUFACTURERS.copy()
    if path is None:
        return labels

    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        if next(reader, None) != ["wmi", "manufacturer"]:
            raise ValueError("Expected CSV header wmi,manufacturer")
        seen = set()
        for row in reader:
            if not row:
                continue
            if len(row) != 2:
                raise ValueError(f"WMI line {reader.line_num} needs two fields")
            code = normalize(row[0].strip())
            name = row[1].strip()
            if len(code) not in (3, 6) or any(c not in VALUES for c in code) or not name:
                raise ValueError(f"Invalid WMI entry on line {reader.line_num}")
            if code in seen:
                raise ValueError(f"Duplicate WMI {code} on line {reader.line_num}")
            labels[code] = name
            seen.add(code)
    return labels


def inspect_vin(
    raw: str, *, check_digit=False, light_vehicle=False, manufacturers=None, line=1
) -> Result:
    vin = normalize(raw)
    errors = format_errors(vin)
    result = Result(line, raw, vin, False, errors)
    if errors:
        return result

    labels = MANUFACTURERS if manufacturers is None else manufacturers
    result.wmi = vin[:3]
    result.vds = vin[3:9]
    result.vis = vin[9:]
    # Low-volume identifiers can use positions 12–14 in addition to the WMI.
    extended = vin[:3] + vin[11:14]
    result.manufacturer = labels.get(extended, labels.get(result.wmi))
    result.year_code = vin[9]
    result.possible_years = model_years(vin, light_vehicle)

    if check_digit:
        result.check_digit = vin[8]
        result.expected_digit = calculate_check_digit(vin)
        if result.check_digit != result.expected_digit:
            errors.append(f"Position 9 is {vin[8]}, expected {result.expected_digit}")

    result.valid = not errors
    return result


def is_valid_vin(vin: str, check_digit=False) -> bool:
    return isinstance(vin, str) and inspect_vin(vin, check_digit=check_digit).valid


def input_lines(args):
    """Default to one candidate per nonblank line. Keep malformed input intact."""
    if args.vins:
        yield from enumerate(args.vins, 1)
        return
    if args.file and args.file != "-":
        with open(args.file, encoding="utf-8-sig") as stream:
            for number, line in enumerate(stream, 1):
                yield number, line.rstrip("\r\n")
        return
    for number, line in enumerate(sys.stdin, 1):
        yield number, line.rstrip("\r\n")


def inspect_batch(args):
    labels = load_manufacturers(args.wmi_file)
    results = []
    first_seen = {}
    for number, text in input_lines(args):
        if not args.vins and not text.strip():
            continue
        candidates = CANDIDATE.findall(text) if args.extract else [text]
        for raw in candidates:
            result = inspect_vin(
                raw,
                line=number,
                manufacturers=labels,
                check_digit=args.check_digit,
                light_vehicle=args.us_light,
            )
            index = len(results) + 1
            result.duplicate_of = first_seen.get(result.vin)
            first_seen.setdefault(result.vin, index)
            results.append(result)
    return results


def summary(results):
    passed = sum(result.valid for result in results)
    duplicates = sum(result.duplicate_of is not None for result in results)
    return {
        "total": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "unique": len(results) - duplicates,
        "duplicates": duplicates,
    }


def write_text(stream, results, args):
    mode = "format and US check digit" if args.check_digit else "format only"
    print(f"VIN Data {VERSION}  |  {mode}", file=stream)
    for index, result in enumerate(results, 1):
        status = "PASS" if result.valid else "FAIL"
        print(f"\n[{index}] {status}  {result.vin!a}  (line {result.line})", file=stream)
        if result.duplicate_of is not None:
            print(f"  Duplicate of record {result.duplicate_of}", file=stream)
        if result.wmi:
            print(f"  WMI {result.wmi}    VDS {result.vds}    VIS {result.vis}", file=stream)
            print(f"  Manufacturer     {result.manufacturer or 'Unknown'}", file=stream)
            years = " or ".join(map(str, result.possible_years))
            print(f"  US year code     {result.year_code}  ({years or 'unassigned'})", file=stream)
        if result.expected_digit:
            print(
                f"  Check digit      {result.check_digit}  (expected {result.expected_digit})",
                file=stream,
            )
        for error in result.errors:
            print(f"  - {error}", file=stream)
    print(
        "\n" + "   ".join(f"{key}={value}" for key, value in summary(results).items()), file=stream
    )


def csv_cell(value):
    # Quote spreadsheet formula prefixes in untrusted input. JSON retains exact strings.
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def write_report(stream, results, args):
    if args.format == "text":
        write_text(stream, results, args)
    elif args.format == "json":
        report = {
            "version": VERSION,
            "check_digit_enabled": args.check_digit,
            "us_light": args.us_light,
            "summary": summary(results),
            "results": [asdict(item) for item in results],
        }
        json.dump(report, stream, indent=2)
        stream.write("\n")
    else:
        writer = csv.DictWriter(stream, fieldnames=list(Result.__annotations__))
        writer.writeheader()
        for result in results:
            row = asdict(result)
            row["possible_years"] = "|".join(map(str, result.possible_years))
            row["errors"] = " | ".join(result.errors)
            writer.writerow({key: csv_cell(value) for key, value in row.items()})


def save_report(args, results):
    if not args.output or args.output == "-":
        write_report(sys.stdout, results, args)
        sys.stdout.flush()
        return

    target = Path(args.output)
    for source in (args.file, args.wmi_file):
        if not source or source == "-":
            continue
        if target.resolve() == Path(source).resolve() or (
            target.exists() and target.samefile(source)
        ):
            raise ValueError("Choose an output file distinct from the input and WMI files")
    if target.exists() and not target.is_file():
        raise ValueError("Output must be a regular file")

    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=target.parent, delete=False
        ) as stream:
            temporary = Path(stream.name)
            write_report(stream, results, args)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def build_parser():
    parser = argparse.ArgumentParser(description="Inspect modern 17-character VINs offline.")
    parser.add_argument("vins", nargs="*", metavar="VIN", help="one or more individual identifiers")
    parser.add_argument("-f", "--file", help="UTF-8 input file or - for stdin")
    parser.add_argument(
        "--extract",
        action="store_true",
        help="scan prose for standalone 16–18 character candidates",
    )
    parser.add_argument(
        "--check-digit", action="store_true", help="verify the US position 9 check digit"
    )
    parser.add_argument(
        "--us-light",
        action="store_true",
        help="use position 7 to narrow US light vehicle model years",
    )
    parser.add_argument(
        "--wmi-file", type=Path, help="local CSV to extend or override manufacturer labels"
    )
    parser.add_argument("--format", choices=("text", "json", "csv"), default="text")
    parser.add_argument("-o", "--output", help="report file or - for stdout")
    parser.add_argument("--version", action="version", version=VERSION)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.vins and args.file:
        parser.error("use either VIN arguments or --file")
    if not args.vins and not args.file and sys.stdin.isatty():
        parser.print_help()
        return 2
    try:
        results = inspect_batch(args)
        if not results:
            raise ValueError("No VIN candidates found")
        save_report(args, results)
    except (OSError, ValueError, csv.Error, RuntimeError) as exc:
        print(f"vin-data: {exc}", file=sys.stderr)
        return 2
    return 0 if all(item.valid for item in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
