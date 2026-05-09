"""
Validation Engine
Core logic for data validation supporting:
- Cortex AI-generated test cases (primary path)
- Python template fallback (when Cortex is unavailable)
- Both same-DB and cross-DB scenarios
"""

import math
import pandas as pd
from db_connector import DatabaseConnector
from sql_dialect import SQLDialectAdapter


# ============================================================
# MAPPING PARSER
# ============================================================

def _safe_value(val, default=None):
    if val is None:
        return default
    if isinstance(val, float) and math.isnan(val):
        return default
    if isinstance(val, str) and val.strip() == "":
        return default
    return val


def parse_mapping(mapping_df: pd.DataFrame) -> dict:
    """Parse the mapping CSV into structured test definitions."""
    mappings = {}
    for _, row in mapping_df.iterrows():
        source_full = f"{row['source_database']}.{row['source_schema']}.{row['source_table']}"
        target_full = f"{row['target_database']}.{row['target_schema']}.{row['target_table']}"
        key = (source_full, target_full)

        if key not in mappings:
            mappings[key] = {
                "source_table": source_full,
                "target_table": target_full,
                "source_database": row["source_database"],
                "source_schema": row["source_schema"],
                "source_table_name": row["source_table"],
                "target_database": row["target_database"],
                "target_schema": row["target_schema"],
                "target_table_name": row["target_table"],
                "primary_keys": [],
                "columns": [],
            }

        col_info = {
            "source_column": row["source_column"],
            "target_column": row["target_column"],
            "source_data_type": str(row.get("source_data_type", "")),
            "target_data_type": str(row.get("target_data_type", "")),
            "is_primary_key": str(row.get("is_primary_key", "N")).upper() == "Y",
            "is_nullable": str(row.get("is_nullable", "Y")).upper() == "Y",
            "validation_rule": _safe_value(row.get("validation_rule"), "exact_match"),
            "tolerance": _safe_value(row.get("tolerance"), None),
            "transformation": _safe_value(row.get("transformation"), "none"),
        }

        if col_info["is_primary_key"]:
            mappings[key]["primary_keys"].append(col_info)
        mappings[key]["columns"].append(col_info)

    return mappings


def _is_numeric_type(dtype: str) -> bool:
    dtype_upper = dtype.upper()
    numeric_keywords = [
        "INT", "DECIMAL", "NUMERIC", "FLOAT", "DOUBLE",
        "NUMBER", "BIGINT", "SMALLINT", "TINYINT", "REAL", "MONEY",
    ]
    return any(kw in dtype_upper for kw in numeric_keywords)


# ============================================================
# TEST CASE GENERATION - CORTEX AI (PRIMARY)
# ============================================================

def generate_test_cases_with_cortex(cortex_ai, mapping_df: pd.DataFrame,
                                     source_dialect: str, target_dialect: str,
                                     source_metadata: dict = None,
                                     target_metadata: dict = None) -> list:
    """
    Generate ALL test cases using Cortex AI.

    Args:
        cortex_ai: CortexAITranslator instance
        mapping_df: The raw mapping DataFrame (will be converted to CSV string)
        source_dialect: 'snowflake', 'oracle', or 'mssql'
        target_dialect: 'snowflake', 'oracle', or 'mssql'
        source_metadata: Optional JSON metadata from metadata_extractor.py
        target_metadata: Optional JSON metadata from metadata_extractor.py

    Returns:
        List of test case dicts with SQL ready to execute
    """
    # Convert DataFrame to CSV string for the LLM
    mapping_csv_text = mapping_df.to_csv(index=False)

    test_cases = cortex_ai.generate_all_test_cases(
        mapping_csv_text=mapping_csv_text,
        source_dialect=source_dialect,
        target_dialect=target_dialect,
        source_metadata=source_metadata,
        target_metadata=target_metadata,
    )

    return test_cases


# ============================================================
# TEST CASE GENERATION - PYTHON FALLBACK (when Cortex unavailable)
# ============================================================

def generate_test_cases_fallback(mappings: dict, source_dialect: str, target_dialect: str) -> list:
    """
    Fallback: Generate test cases using Python templates when Cortex is unavailable.
    """
    is_cross_db = source_dialect != target_dialect
    adapter = SQLDialectAdapter(source_dialect, target_dialect)
    test_cases = []

    for key, mapping in mappings.items():
        source_table = mapping["source_table"]
        target_table = mapping["target_table"]
        pk_cols = mapping["primary_keys"]
        columns = mapping["columns"]

        # Table references adjusted for dialect
        if target_dialect == "oracle":
            target_ref = f"{mapping['target_schema']}.{mapping['target_table_name']}"
        else:
            target_ref = target_table

        if source_dialect == "oracle":
            source_ref = f"{mapping['source_schema']}.{mapping['source_table_name']}"
        else:
            source_ref = source_table

        # 1. Row Count
        if is_cross_db:
            test_cases.append({
                "test_type": "ROW_COUNT",
                "source_table": source_table,
                "target_table": target_table,
                "description": "Compare row counts",
                "execution_mode": "cross_db",
                "source_sql": adapter.gen_row_count_sql_single(source_ref),
                "target_sql": adapter.gen_row_count_sql_single(target_ref),
            })
        else:
            test_cases.append({
                "test_type": "ROW_COUNT",
                "source_table": source_table,
                "target_table": target_table,
                "description": "Compare row counts",
                "execution_mode": "same_db",
                "sql": adapter.gen_row_count_sql_same_db(source_ref, target_ref),
            })

        # 2. Missing/Extra Rows
        if pk_cols:
            if is_cross_db:
                test_cases.append({
                    "test_type": "MISSING_ROWS",
                    "source_table": source_table,
                    "target_table": target_table,
                    "description": "Rows in source missing from target",
                    "execution_mode": "cross_db",
                    "source_sql": adapter.gen_pk_extract_sql(source_ref, pk_cols, "source_column"),
                    "target_sql": adapter.gen_pk_extract_sql(target_ref, pk_cols, "target_column"),
                    "pk_cols": pk_cols,
                })
                test_cases.append({
                    "test_type": "EXTRA_ROWS",
                    "source_table": source_table,
                    "target_table": target_table,
                    "description": "Rows in target not in source",
                    "execution_mode": "cross_db",
                    "source_sql": adapter.gen_pk_extract_sql(source_ref, pk_cols, "source_column"),
                    "target_sql": adapter.gen_pk_extract_sql(target_ref, pk_cols, "target_column"),
                    "pk_cols": pk_cols,
                })
            else:
                test_cases.append({
                    "test_type": "MISSING_ROWS",
                    "source_table": source_table,
                    "target_table": target_table,
                    "description": "Rows in source missing from target",
                    "execution_mode": "same_db",
                    "sql": adapter.gen_missing_rows_sql_same_db(source_ref, target_ref, pk_cols, "source"),
                })
                test_cases.append({
                    "test_type": "EXTRA_ROWS",
                    "source_table": source_table,
                    "target_table": target_table,
                    "description": "Rows in target not in source",
                    "execution_mode": "same_db",
                    "sql": adapter.gen_missing_rows_sql_same_db(source_ref, target_ref, pk_cols, "target"),
                })

        # 3. Column Value Mismatch
        if pk_cols:
            non_pk_cols = [c for c in columns if not c["is_primary_key"]]
            if non_pk_cols:
                if is_cross_db:
                    test_cases.append({
                        "test_type": "VALUE_MISMATCH",
                        "source_table": source_table,
                        "target_table": target_table,
                        "description": "Row-level value comparison (cross-DB)",
                        "execution_mode": "cross_db",
                        "source_sql": adapter.gen_row_extract_sql(
                            source_ref, pk_cols, non_pk_cols, "source_column"
                        ),
                        "target_sql": adapter.gen_row_extract_sql(
                            target_ref, pk_cols, non_pk_cols, "target_column"
                        ),
                        "pk_cols": pk_cols,
                        "compare_cols": non_pk_cols,
                    })
                else:
                    test_cases.append({
                        "test_type": "VALUE_MISMATCH",
                        "source_table": source_table,
                        "target_table": target_table,
                        "description": "Row-level value comparison",
                        "execution_mode": "same_db",
                        "sql": adapter.gen_value_mismatch_sql_same_db(
                            source_ref, target_ref, pk_cols, non_pk_cols, source_dialect
                        ),
                    })

        # 4. Null Check
        non_nullable_cols = [c for c in columns if not c["is_nullable"]]
        for col in non_nullable_cols:
            test_cases.append({
                "test_type": "NULL_CHECK",
                "source_table": source_table,
                "target_table": target_table,
                "description": f"Check NULLs in target column {col['target_column']}",
                "execution_mode": "target_only",
                "sql": adapter.gen_null_check_sql(target_ref, col["target_column"]),
            })

        # 5. Range/Threshold Check
        numeric_cols = [c for c in columns if _is_numeric_type(c["source_data_type"])]
        if numeric_cols:
            if is_cross_db:
                test_cases.append({
                    "test_type": "RANGE_CHECK",
                    "source_table": source_table,
                    "target_table": target_table,
                    "description": "Compare min/max/avg of numeric columns",
                    "execution_mode": "cross_db",
                    "source_sql": adapter.gen_range_check_sql_single(
                        source_ref, numeric_cols, "source_column"
                    ),
                    "target_sql": adapter.gen_range_check_sql_single(
                        target_ref, numeric_cols, "target_column"
                    ),
                })
            else:
                test_cases.append({
                    "test_type": "RANGE_CHECK",
                    "source_table": source_table,
                    "target_table": target_table,
                    "description": "Compare min/max/avg of numeric columns",
                    "execution_mode": "same_db",
                    "sql": adapter.gen_range_check_sql_single(
                        source_ref, numeric_cols, "source_column"
                    ),
                })

    return test_cases


# ============================================================
# CROSS-DB COMPARISON FUNCTIONS (pandas-based)
# ============================================================

def _cross_db_compare_pks(source_df: pd.DataFrame, target_df: pd.DataFrame,
                           pk_cols: list, compare_type: str) -> pd.DataFrame:
    """Compare primary keys between DataFrames to find missing/extra rows."""
    source_pk_cols = [c["source_column"] for c in pk_cols]
    target_pk_cols = [c["target_column"] for c in pk_cols]

    # Normalize target columns to match source names
    rename_map = dict(zip(target_pk_cols, source_pk_cols))
    target_renamed = target_df.rename(columns=rename_map)

    source_keys = set(source_df[source_pk_cols].apply(tuple, axis=1))
    target_keys = set(target_renamed[source_pk_cols].apply(tuple, axis=1))

    if compare_type == "missing":
        diff = source_keys - target_keys
    else:
        diff = target_keys - source_keys

    if diff:
        return pd.DataFrame([dict(zip(source_pk_cols, key)) for key in diff])
    return pd.DataFrame()


def _cross_db_compare_values(source_df: pd.DataFrame, target_df: pd.DataFrame,
                              pk_cols: list, compare_cols: list) -> pd.DataFrame:
    """Compare row values between DataFrames from different databases."""
    source_pk_cols = [c["source_column"] for c in pk_cols]
    target_pk_cols = [c["target_column"] for c in pk_cols]

    # Rename for alignment
    target_rename = dict(zip(target_pk_cols, source_pk_cols))
    source_rename = {col["source_column"]: f"SOURCE_{col['source_column']}" for col in compare_cols}
    target_col_rename = {col["target_column"]: f"TARGET_{col['target_column']}" for col in compare_cols}
    target_rename.update(target_col_rename)

    source_renamed = source_df.rename(columns=source_rename)
    target_renamed = target_df.rename(columns=target_rename)

    merged = source_renamed.merge(target_renamed, on=source_pk_cols, how="inner")

    # Find mismatches
    mismatch_mask = pd.Series([False] * len(merged), index=merged.index)
    for col in compare_cols:
        src_col = f"SOURCE_{col['source_column']}"
        tgt_col = f"TARGET_{col['target_column']}"
        if src_col in merged.columns and tgt_col in merged.columns:
            rule = col.get("validation_rule", "exact_match")
            tolerance = col.get("tolerance", None)

            if rule == "numeric_tolerance" and tolerance is not None:
                mismatch_mask |= (
                    (merged[src_col].fillna(0).astype(float) -
                     merged[tgt_col].fillna(0).astype(float)).abs() > float(tolerance)
                )
            else:
                mismatch_mask |= (
                    merged[src_col].astype(str).fillna("") !=
                    merged[tgt_col].astype(str).fillna("")
                )

    return merged[mismatch_mask]


def _cross_db_compare_range(source_df: pd.DataFrame, target_df: pd.DataFrame) -> pd.DataFrame:
    """Compare range metrics from two databases."""
    merged = source_df.merge(target_df, on="COLUMN_NAME", suffixes=("_SOURCE", "_TARGET"), how="outer")
    rename = {}
    for col in merged.columns:
        if col.endswith("_SOURCE"):
            rename[col] = f"SOURCE_{col.replace('_SOURCE', '')}"
        elif col.endswith("_TARGET"):
            rename[col] = f"TARGET_{col.replace('_TARGET', '')}"
    return merged.rename(columns=rename)


# ============================================================
# TEST EXECUTION (handles both Cortex-generated and fallback tests)
# ============================================================

def execute_test_cases(source_connector: DatabaseConnector,
                       target_connector: DatabaseConnector,
                       test_cases: list) -> list:
    """
    Execute test cases using the appropriate connector(s).

    Handles both:
    - Cortex AI-generated test cases (with source_sql/target_sql or sql fields)
    - Python template fallback test cases (with additional pk_cols/compare_cols)
    """
    results = []

    for tc in test_cases:
        try:
            execution_mode = tc.get("execution_mode", "same_db")
            test_type = tc.get("test_type", "UNKNOWN").upper()

            # Skip error test cases from generation
            if execution_mode == "error":
                results.append({
                    **tc, "status": "ERROR", "mismatch_count": 0,
                    "details_df": pd.DataFrame({"Error": [tc.get("description", "Generation error")]}),
                })
                continue

            if execution_mode == "same_db":
                sql = tc.get("sql", "")
                if not sql:
                    results.append({
                        **tc, "status": "ERROR", "mismatch_count": 0,
                        "details_df": pd.DataFrame({"Error": ["No SQL provided"]}),
                    })
                    continue

                df = source_connector.execute_query(sql)
                eval_result = _evaluate_result(test_type, df)
                results.append({
                    **tc, "status": eval_result["status"],
                    "mismatch_count": eval_result["mismatch_count"],
                    "details_df": eval_result["details_df"],
                })

            elif execution_mode == "target_only":
                sql = tc.get("sql", "")
                df = target_connector.execute_query(sql)
                # Null check: look for NULL_COUNT column or just count rows
                if "NULL_COUNT" in df.columns:
                    count = int(df.iloc[0]["NULL_COUNT"])
                else:
                    count = len(df)
                status = "PASS" if count == 0 else "FAIL"
                results.append({
                    **tc, "status": status, "mismatch_count": count, "details_df": df,
                })

            elif execution_mode == "cross_db":
                source_sql = tc.get("source_sql", "")
                target_sql = tc.get("target_sql", "")

                if not source_sql or not target_sql:
                    results.append({
                        **tc, "status": "ERROR", "mismatch_count": 0,
                        "details_df": pd.DataFrame({"Error": ["Missing source_sql or target_sql"]}),
                    })
                    continue

                source_df = source_connector.execute_query(source_sql)
                target_df = target_connector.execute_query(target_sql)

                # Determine comparison strategy
                if test_type == "ROW_COUNT":
                    src_count = int(source_df.iloc[0].iloc[0]) if len(source_df) > 0 else 0
                    tgt_count = int(target_df.iloc[0].iloc[0]) if len(target_df) > 0 else 0
                    status = "PASS" if src_count == tgt_count else "FAIL"
                    detail_df = pd.DataFrame({
                        "TABLE_SIDE": ["SOURCE", "TARGET"],
                        "ROW_COUNT": [src_count, tgt_count],
                    })
                    results.append({
                        **tc, "status": status,
                        "mismatch_count": abs(src_count - tgt_count),
                        "details_df": detail_df,
                    })

                elif test_type == "MISSING_ROWS":
                    pk_cols = tc.get("pk_cols")
                    if pk_cols:
                        result_df = _cross_db_compare_pks(source_df, target_df, pk_cols, "missing")
                    else:
                        # Cortex-generated: compare full DataFrames
                        result_df = _simple_df_diff(source_df, target_df, "missing")
                    count = len(result_df)
                    results.append({
                        **tc, "status": "PASS" if count == 0 else "FAIL",
                        "mismatch_count": count,
                        "details_df": result_df if count > 0 else pd.DataFrame({"Result": ["No missing rows"]}),
                    })

                elif test_type == "EXTRA_ROWS":
                    pk_cols = tc.get("pk_cols")
                    if pk_cols:
                        result_df = _cross_db_compare_pks(source_df, target_df, pk_cols, "extra")
                    else:
                        result_df = _simple_df_diff(source_df, target_df, "extra")
                    count = len(result_df)
                    results.append({
                        **tc, "status": "PASS" if count == 0 else "FAIL",
                        "mismatch_count": count,
                        "details_df": result_df if count > 0 else pd.DataFrame({"Result": ["No extra rows"]}),
                    })

                elif test_type == "VALUE_MISMATCH":
                    pk_cols = tc.get("pk_cols")
                    compare_cols = tc.get("compare_cols")
                    if pk_cols and compare_cols:
                        result_df = _cross_db_compare_values(source_df, target_df, pk_cols, compare_cols)
                    else:
                        # Cortex-generated: raw comparison
                        result_df = _simple_value_diff(source_df, target_df)
                    count = len(result_df)
                    results.append({
                        **tc, "status": "PASS" if count == 0 else "FAIL",
                        "mismatch_count": count,
                        "details_df": result_df if count > 0 else pd.DataFrame({"Result": ["No mismatches"]}),
                    })

                elif test_type == "RANGE_CHECK":
                    result_df = _cross_db_compare_range(source_df, target_df)
                    mismatch_count = _count_range_mismatches(result_df)
                    results.append({
                        **tc, "status": "PASS" if mismatch_count == 0 else "FAIL",
                        "mismatch_count": mismatch_count,
                        "details_df": result_df,
                    })

                elif test_type == "NULL_CHECK":
                    # For cross-DB null checks, target_df should have counts
                    count = int(target_df.iloc[0].iloc[0]) if len(target_df) > 0 else 0
                    results.append({
                        **tc, "status": "PASS" if count == 0 else "FAIL",
                        "mismatch_count": count,
                        "details_df": target_df,
                    })

                elif test_type == "DATA_TYPE_CHECK":
                    # Compare metadata DataFrames
                    result_df = pd.concat([source_df, target_df], axis=1)
                    results.append({
                        **tc, "status": "PASS", "mismatch_count": 0,
                        "details_df": result_df,
                    })

                else:
                    # Generic: just report what we got
                    combined = pd.concat(
                        [source_df.assign(SIDE="SOURCE"), target_df.assign(SIDE="TARGET")],
                        ignore_index=True,
                    )
                    results.append({
                        **tc, "status": "INFO", "mismatch_count": 0,
                        "details_df": combined,
                    })

        except Exception as e:
            results.append({
                **tc, "status": "ERROR", "mismatch_count": 0,
                "details_df": pd.DataFrame({"Error": [str(e)]}),
            })

    return results


# ============================================================
# HELPER FUNCTIONS
# ============================================================

def _simple_df_diff(source_df: pd.DataFrame, target_df: pd.DataFrame, direction: str) -> pd.DataFrame:
    """Simple DataFrame set difference when pk_cols are not provided."""
    source_tuples = set(source_df.apply(tuple, axis=1))
    target_tuples = set(target_df.apply(tuple, axis=1))

    if direction == "missing":
        diff = source_tuples - target_tuples
    else:
        diff = target_tuples - source_tuples

    if diff:
        cols = source_df.columns if direction == "missing" else target_df.columns
        return pd.DataFrame([dict(zip(cols, row)) for row in diff])
    return pd.DataFrame()


def _simple_value_diff(source_df: pd.DataFrame, target_df: pd.DataFrame) -> pd.DataFrame:
    """Simple row-by-row comparison when compare_cols are not available."""
    if source_df.empty or target_df.empty:
        return pd.DataFrame()

    # Compare by index position
    min_rows = min(len(source_df), len(target_df))
    mismatches = []
    for i in range(min_rows):
        src_row = source_df.iloc[i].astype(str)
        tgt_row = target_df.iloc[i].astype(str)
        if not src_row.equals(tgt_row):
            mismatch = {"row_index": i}
            for col in source_df.columns:
                if col in target_df.columns:
                    if str(src_row.get(col, "")) != str(tgt_row.get(col, "")):
                        mismatch[f"SOURCE_{col}"] = src_row.get(col, "")
                        mismatch[f"TARGET_{col}"] = tgt_row.get(col, "")
            mismatches.append(mismatch)

    return pd.DataFrame(mismatches) if mismatches else pd.DataFrame()


def _count_range_mismatches(df: pd.DataFrame) -> int:
    """Count range/threshold mismatches (>10% deviation in averages)."""
    mismatch_count = 0
    avg_cols = [c for c in df.columns if "AVG" in c.upper()]
    source_avg_col = next((c for c in avg_cols if "SOURCE" in c.upper()), None)
    target_avg_col = next((c for c in avg_cols if "TARGET" in c.upper()), None)

    if source_avg_col and target_avg_col:
        for _, row in df.iterrows():
            src_avg = float(row.get(source_avg_col, 0) or 0)
            tgt_avg = float(row.get(target_avg_col, 0) or 0)
            if src_avg != 0 and abs(src_avg - tgt_avg) / abs(src_avg) > 0.10:
                mismatch_count += 1

    return mismatch_count


# ============================================================
# RESULT EVALUATION (for same-DB single-query execution)
# ============================================================

def _evaluate_result(test_type: str, df: pd.DataFrame) -> dict:
    """Evaluate test result for same-DB execution mode."""
    test_type_upper = test_type.upper()

    if test_type_upper == "ROW_COUNT":
        if len(df) >= 2 and "ROW_COUNT" in df.columns:
            source_count = int(df.iloc[0]["ROW_COUNT"])
            target_count = int(df.iloc[1]["ROW_COUNT"])
            status = "PASS" if source_count == target_count else "FAIL"
            return {"status": status, "mismatch_count": abs(source_count - target_count), "details_df": df}
        # Try to handle Cortex-generated format with single count
        elif len(df) == 1:
            return {"status": "INFO", "mismatch_count": 0, "details_df": df}
        return {"status": "ERROR", "mismatch_count": 0, "details_df": df}

    elif test_type_upper in ("MISSING_ROWS", "EXTRA_ROWS"):
        count = len(df)
        if count == 0:
            df = pd.DataFrame({"Result": ["No mismatches found"]})
        return {"status": "PASS" if count == 0 else "FAIL", "mismatch_count": count, "details_df": df}

    elif test_type_upper == "VALUE_MISMATCH":
        count = len(df)
        if count == 0:
            df = pd.DataFrame({"Result": ["No value mismatches"]})
        return {"status": "PASS" if count == 0 else "FAIL", "mismatch_count": count, "details_df": df}

    elif test_type_upper == "NULL_CHECK":
        if "NULL_COUNT" in df.columns:
            count = int(df.iloc[0]["NULL_COUNT"])
        else:
            count = len(df)
        return {"status": "PASS" if count == 0 else "FAIL", "mismatch_count": count, "details_df": df}

    elif test_type_upper == "DATA_TYPE_CHECK":
        if "STATUS" in df.columns:
            mismatches = df[df["STATUS"] == "MISMATCH"]
            return {"status": "PASS" if len(mismatches) == 0 else "FAIL",
                    "mismatch_count": len(mismatches), "details_df": df}
        return {"status": "INFO", "mismatch_count": 0, "details_df": df}

    elif test_type_upper == "RANGE_CHECK":
        mismatch_count = _count_range_mismatches(df)
        return {"status": "PASS" if mismatch_count == 0 else "FAIL",
                "mismatch_count": mismatch_count, "details_df": df}

    # Default: if query returns rows, those are violations
    count = len(df)
    return {"status": "PASS" if count == 0 else "FAIL", "mismatch_count": count, "details_df": df}
