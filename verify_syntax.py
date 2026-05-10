"""Syntax verification script - validates all modules parse correctly."""
import ast
import sys

files = [
    'db_connector.py',
    'sql_dialect.py',
    'cortex_ai.py',
    'langflow_integration.py',
    'langflow_cortex_component.py',
    'validation_engine.py',
    'metadata_extractor.py',
    'demo_data.py',
    'app.py',
]

all_ok = True
for f in files:
    try:
        with open(f, 'r') as fh:
            ast.parse(fh.read())
        print(f"{f}: OK")
    except SyntaxError as e:
        print(f"{f}: SYNTAX ERROR - {e}")
        all_ok = False

if all_ok:
    print("\nAll files parse successfully - no syntax errors!")
else:
    print("\nSome files have syntax errors!")
    sys.exit(1)
