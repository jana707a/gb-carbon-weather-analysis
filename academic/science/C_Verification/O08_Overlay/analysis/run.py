"""Run only the new V59 Supplement calculations on prepared, verified input files."""
from argparse import ArgumentParser
from pathlib import Path

from actual_overlay import overlay
from r3_cases import diagnose
from i03_usage import reconcile

parser = ArgumentParser(description=__doc__)
parser.add_argument('prepared', type=Path)
parser.add_argument('new_output_directory', type=Path)
args = parser.parse_args()
prepared, output = args.prepared.resolve(), args.new_output_directory.resolve()
if output.is_relative_to(prepared / 'input') or output.is_relative_to(prepared / 'technical') or output.is_relative_to(prepared / 'frozen'):
    parser.error('Choose an output path separate from the verified originals')
output.mkdir(parents=True, exist_ok=False)
overlay(prepared, output)
diagnose(prepared, output)
reconcile(prepared, output)
print('PASS: focused calculations and cross-checks')
