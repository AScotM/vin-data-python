# VIN Data Python 2.0.0

Inspect modern VINs locally with Python 3.10 or later. The program uses only
the standard library. All runtime code and the starter WMI table live in
main.py. No installation, account, API key or network access is required.

## Quick start

```bash
python3 main.py 1G4AH59H45G118341
python3 main.py --check-digit --us-light 1G4AH59H45G118341
python3 main.py --help
python3 -m unittest -v
```

The second command checks the published US example. Expect PASS, digit 4
and model year 2005. Without the vehicle class assumption, the possible
years for code 5 are 2005 and 2035.

## Input and output

Supply individual VINs as arguments or one VIN per nonblank UTF-8 line.
With no arguments, piped input is read from standard input. In an interactive
terminal, use --file - to enter lines and finish with Ctrl+D.

```bash
python3 main.py --file examples/vins.txt --check-digit
python3 main.py -f examples/vins.txt --format json -o report.json
python3 main.py -f examples/vins.txt --format csv -o report.csv
echo 'Vehicle identifier 1M8GDM9AXKP042788.' | python3 main.py --extract
```

The example file contains three records and two distinct VINs. Every row
is retained. Duplicate references use one-based record numbers. The line
field records the original input line or argument number.

- Default line mode preserves spaces and punctuation so errors are visible.
  ASCII lowercase letters are accepted. Invalid records show up to five issues.
- --extract searches prose for standalone 16–18 character ASCII alphanumeric
  tokens. This includes common length errors and can pick up unrelated words.
  Use line mode when you need every malformed value reported.
- --format accepts text, json and csv. The JSON report includes totals and
  the original inputs. CSV joins possible years with a vertical bar and adds
  an apostrophe to formula-like strings for spreadsheet use.
- --output replaces a regular file after a successful write. Use a different
  path from the input or WMI file. Avoid redirecting the shell to an input file.
  A report is still written when individual VINs fail validation.
- The batch and report are kept in memory. Split very large inputs into files.

## Interpreting a pass

The default checks 17 ASCII letters or digits and rejects I, O and Q.
The optional --check-digit adds the US position 9 calculation. It also
accepts X as the check digit for remainder 10. Only use this option when
the applicable VIN scheme uses that calculation.

A pass confirms the selected checks only. It cannot establish that the VIN
was issued, that a vehicle is genuine or that it meets every market rule.
The tool does not look up registrations, titles or vehicle histories.

The report uses WMI for positions 1–3, VDS for 4–9 including position 9,
and VIS for 10–17. Position 10 is interpreted as a possible US model-year
code. Years are candidates within 1980–2039, including future years.
Unassigned codes yield no year. Production dates are not inferred.

Use --us-light only for US passenger cars and multipurpose passenger vehicles
or trucks within the 10,000 lb GVWR threshold. Position 7 then selects the
1980–2009 cycle for digits or 2010–2039 for letters. This option only changes
the displayed year candidates.

## Editing the manufacturer labels

The small built-in MANUFACTURERS dictionary is a starting point, not a
complete registry. Unknown codes leave the manufacturer empty in JSON and
CSV and do not cause validation failure. Labels can refer to a make or group.

```bash
python3 main.py --wmi-file examples/manufacturers.csv -f examples/vins.txt
```

Use a UTF-8 CSV with header wmi,manufacturer and one unique code per row.
CSV entries override built-in labels. Six-character keys combine positions
1–3 and 12–14 for extended identifiers and take priority over three-character
keys. Quote any label containing a comma.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | All records passed the selected checks |
| 1 | At least one record failed |
| 2 | Input, options, database or output error, or no candidates |

## Python use

The old vinpy7.py demonstration has been replaced by main.py. Importing the
module prints nothing. The two original helper names remain available.

```python
from main import extract_vins, inspect_vin, is_valid_vin

for vin in extract_vins("Vehicle 1G4AH59H45G118341"):
    print(is_valid_vin(vin, check_digit=True))
    print(inspect_vin(vin).possible_years)
```

The Python helper extract_vins returns 17-character tokens only. The CLI
--extract mode also reports tokens that are one character short or long.

## References

- [49 CFR 565.13, VIN characters and general requirements](https://www.law.cornell.edu/cfr/text/49/565.13)
- [49 CFR 565.15, check digit example and year codes](https://www.law.cornell.edu/cfr/text/49/565.15)
- [NHTSA vPIC manufacturer information](https://vpic.nhtsa.dot.gov/)

## License

GNU General Public License version 3. See LICENSE.
