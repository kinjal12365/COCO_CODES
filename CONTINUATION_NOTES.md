# Cortex Data Validation Tool - Continuation Notes

## Project Location
```
C:\Users\2418017\validation_tool\
```

## How to Run
```bash
cd C:\Users\2418017\validation_tool
python -m streamlit run app.py
# Opens at http://localhost:8501
```

## What's Working (Tested)
- [x] Snowflake-to-Snowflake validation (fully tested, working)
- [x] OAuth Authorization Code authentication (same as Cortex CLI - opens browser)
- [x] Cortex AI test case + SQL generation via `SNOWFLAKE.CORTEX.COMPLETE()`
- [x] Model: `claude-4-sonnet` (confirmed working, default)
- [x] Other models available: `llama3.3-70b`, `llama3.1-70b`, `mistral-large`
- [x] Python template fallback when Cortex is unavailable
- [x] Excel report download
- [x] Results summary with PASS/FAIL/ERROR highlighting
- [x] **SQLite (Demo) mode** - in-memory SQLite as source, Snowflake as target
- [x] Cross-DB test case generation (SQLite → Snowflake) via Cortex AI + fallback
- [x] Demo data with deliberate mismatches for validation demo

## SQLite Demo Mode (NEW)
### Setup
- Source: SQLite in-memory (created via "Setup Demo Data" button)
- Target: `KINJAL_KANJILAL_COGNIZANT_COM_DB.TEST_SCHEMA` (EMPLOYEES + DEPARTMENTS)
- Mapping CSV: `demo_mapping.csv` (auto-generated or manually uploaded)
- App runs on port 8502 (8501 was already in use)

### Demo Data - Deliberate Mismatches
| Issue | Details |
|-------|---------|
| Missing row | Employee ID=9 (Ivy Chen) not in Snowflake target |
| Extra row | Employee ID=11 (Karen White) only in Snowflake target |
| Salary mismatch | Employee ID=3: 68000.50 (source) vs 69000.00 (target) |
| NULL violation | Employee ID=5 NAME is NULL in target |

### New/Modified Files for Demo
| File | Change |
|------|--------|
| `demo_data.py` | NEW - sample data setup (SQLite source + Snowflake target) |
| `db_connector.py` | Added SQLite support (StaticPool for in-memory persistence) |
| `sql_dialect.py` | Added SQLite dialect (CAST AS TEXT, plain table refs) |
| `validation_engine.py` | Added SQLite table ref handling in fallback generator |
| `app.py` | Added "SQLite (Demo)" source option, demo setup UI, session state for SQLite conn |
| `demo_mapping.csv` | Pre-built mapping CSV for demo tables |

### How to Run Demo
1. `python -m streamlit run app.py --server.port 8502`
2. Select "SQLite (Demo)" as source, "Snowflake" as target
3. Fill Snowflake target connection (account, user, DB, schema=TEST_SCHEMA, warehouse)
4. Click "Setup Demo Data" (creates in-memory SQLite source)
5. Upload `demo_mapping.csv` or use auto-generated mapping
6. Click "Generate Test Cases" → "Run Validation"

## What's Pending (To Test Tomorrow)
- [ ] Oracle (on-prem) to Snowflake
- [ ] SQL Server (on-prem) to Snowflake
- [ ] Snowflake to Oracle/SQL Server
- [ ] Both on-prem (Oracle <-> SQL Server)
- [ ] Metadata extractor script (`metadata_extractor.py`) on actual Oracle/SQL Server
- [ ] LangFlow integration (optional)
- [ ] Cross-DB pandas comparison (missing rows, value mismatches)

## Snowflake Connection Details
| Field | Value |
|-------|-------|
| Auth Method | OAuth (Browser) |
| Account | `mw09187.ap-south-1.aws` |
| Username | `KINJAL_KANJILAL_COGNIZANT_COM` |
| Database | `KINJAL_KANJILAL_COGNIZANT_COM_DB` |
| Schema | `PUBLIC` |
| Warehouse | `DEMO_WH` |
| Role | `KINJAL_KANJILAL_COGNIZANT_COM_ROLE` |

## Cortex AI Settings
| Field | Value |
|-------|-------|
| Mode | Use Snowflake Connection (Recommended) |
| Model | `claude-4-sonnet` |

## Architecture
```
Streamlit UI (app.py)
    |
    v
[DatabaseConnector] -- OAuth via snowflake-connector-python
    |         |
    v         v
Source DB    Target DB
(Snowflake/  (Snowflake/
 Oracle/      Oracle/
 SQL Server)  SQL Server)
    |
    v
[Cortex AI via SQL] -- SNOWFLAKE.CORTEX.COMPLETE('claude-4-sonnet', ...)
    |
    v
[Validation Engine] -- cross-DB pandas compare or same-DB SQL JOINs
    |
    v (optional)
[LangFlow] -- AI orchestration flows
```

## File Structure
| File | Purpose |
|------|---------|
| `app.py` | Streamlit UI with scenario selection, connection forms, demo mode |
| `cortex_ai.py` | Cortex AI integration (REST API + SQL-based via COMPLETE()) |
| `db_connector.py` | Unified SQLAlchemy + native connector (OAuth, password, key-pair, SQLite) |
| `validation_engine.py` | Core validation logic (Cortex-generated + fallback templates) |
| `sql_dialect.py` | Python template fallback for SQL generation |
| `demo_data.py` | Demo data setup (SQLite source + Snowflake target with mismatches) |
| `demo_mapping.csv` | Pre-built mapping CSV for demo tables |
| `metadata_extractor.py` | CLI script to run on-prem Oracle/SQL Server for metadata JSON |
| `langflow_integration.py` | Optional LangFlow REST API connector |
| `langflow_cortex_component.py` | Custom LangFlow components for Cortex |
| `requirements.txt` | Dependencies |
| `verify_syntax.py` | Syntax check utility |

## Key Decisions Made
1. **Cortex AI generates all SQL** - not Python templates (templates are fallback only)
2. **OAuth Authorization Code** - same auth as Cortex CLI (`connections.toml`)
3. **SQLAlchemy** for Oracle/SQL Server connectivity
4. **LangFlow** is optional add-on (not core)
5. **Cross-DB mode** uses pandas for comparison (separate queries, merge in Python)
6. **Same-DB mode** uses SQL JOINs (single query)

## For On-Prem Testing
Run this on the machine that can reach Oracle/SQL Server:
```bash
# Oracle
python metadata_extractor.py --db-type oracle \
    --host <ORACLE_HOST> --port 1521 --service-name <SERVICE> \
    --user <USER> --password <PASS> \
    --schema <SCHEMA> --tables TABLE1,TABLE2 \
    --output source_metadata.json

# SQL Server
python metadata_extractor.py --db-type sqlserver \
    --host <MSSQL_HOST> --port 1433 --database <DB> \
    --user <USER> --password <PASS> \
    --schema dbo --tables TABLE1,TABLE2 \
    --output target_metadata.json
```
Then upload the JSON in the Streamlit sidebar under "On-Prem Metadata".

## Known Issues / Notes
- `claude-3-5-sonnet` is NOT available on this account (use `claude-4-sonnet`)
- `externalbrowser` (SAML SSO) doesn't work - account has no SAML IDP configured
- Password auth failed - likely MFA blocking; OAuth is the only working method
- `max_tokens` capped at 4096 for Cortex SQL calls (some models have lower limits)
- Streamlit must be run via `python -m streamlit run app.py` (not `streamlit run`)

### SQLite Demo - Known Bugs (TO FIX)
1. **VALUE_MISMATCH shows 10 mismatches instead of 1**
   - Root cause: `_simple_value_diff()` in `validation_engine.py` (line ~561) uses `astype(str)` comparison
   - SQLite REAL `68000.5` vs Snowflake NUMBER `68000.00` are different as strings → every row mismatches on SALARY
   - Fix: Add `_normalize_value()` function that tries `float()` conversion before string comparison, and normalizes `68000.5` == `68000.50`. Also strip surrounding quotes from date strings.
2. **NULL_CHECK returns ERROR instead of FAIL(1)**
   - Employee ID=5 has NULL NAME in Snowflake target, should be caught
   - Need to check what SQL Cortex generated for NULL_CHECK - likely a syntax issue or wrong table reference
   - Workaround: use Python template fallback (checkbox in sidebar) instead of Cortex AI

## Dependencies (Already Installed)
```
streamlit, pandas, openpyxl, sqlalchemy, snowflake-sqlalchemy,
oracledb, pyodbc, openai, requests, snowflake-connector-python
```

## Git Status
- Repo initialized at `C:\Users\2418017\validation_tool\.git`
- Initial commit: `fc838b5`
- All source files committed
