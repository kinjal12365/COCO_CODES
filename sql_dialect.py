"""
SQL Dialect Adapter
Generates dialect-correct SQL for validation queries across Snowflake, Oracle, and SQL Server.
"""


class SQLDialectAdapter:
    """Generates SQL queries adapted to the target database dialect."""

    CAST_TO_STRING = {
        "snowflake": "CAST({col} AS VARCHAR)",
        "oracle": "CAST({col} AS VARCHAR2(4000))",
        "mssql": "CAST({col} AS NVARCHAR(MAX))",
        "sqlite": "CAST({col} AS TEXT)",
    }

    COALESCE_STRING = {
        "snowflake": "COALESCE(CAST({col} AS VARCHAR), '')",
        "oracle": "COALESCE(CAST({col} AS VARCHAR2(4000)), ' ')",
        "mssql": "COALESCE(CAST({col} AS NVARCHAR(MAX)), '')",
        "sqlite": "COALESCE(CAST({col} AS TEXT), '')",
    }

    # Schema.Table reference format
    # Snowflake: DATABASE.SCHEMA.TABLE
    # Oracle: SCHEMA.TABLE (owner-based)
    # SQL Server: DATABASE.SCHEMA.TABLE

    def __init__(self, source_dialect: str, target_dialect: str):
        """
        Args:
            source_dialect: 'snowflake', 'oracle', or 'mssql'
            target_dialect: 'snowflake', 'oracle', or 'mssql'
        """
        self.source_dialect = source_dialect
        self.target_dialect = target_dialect
        self.is_cross_db = source_dialect != target_dialect

    def _cast_to_string(self, col: str, dialect: str) -> str:
        return self.COALESCE_STRING[dialect].format(col=col)

    def _table_ref(self, database: str, schema: str, table: str, dialect: str) -> str:
        """Build fully-qualified table reference based on dialect."""
        if dialect == "oracle":
            # Oracle uses OWNER.TABLE (schema = owner)
            return f"{schema}.{table}"
        elif dialect == "sqlite":
            # SQLite uses plain table names
            return table
        else:
            # Snowflake and SQL Server use DB.SCHEMA.TABLE
            return f"{database}.{schema}.{table}"

    # ================================================================
    # SAME-DB QUERIES (can use JOINs)
    # ================================================================

    def gen_row_count_sql_same_db(self, source: str, target: str) -> str:
        """Row count comparison when both tables are on the same database."""
        return (
            f"SELECT 'SOURCE' AS TABLE_SIDE, COUNT(*) AS ROW_COUNT FROM {source}\n"
            f"UNION ALL\n"
            f"SELECT 'TARGET' AS TABLE_SIDE, COUNT(*) AS ROW_COUNT FROM {target}"
        )

    def gen_missing_rows_sql_same_db(self, source: str, target: str, pk_cols: list, direction: str) -> str:
        """Missing/extra rows detection when on the same database."""
        pk_join = " AND ".join(
            [f"s.{c['source_column']} = t.{c['target_column']}" for c in pk_cols]
        )

        if direction == "source":
            pk_select = ", ".join([f"s.{c['source_column']}" for c in pk_cols])
            return (
                f"SELECT {pk_select}\n"
                f"FROM {source} s\n"
                f"LEFT JOIN {target} t ON {pk_join}\n"
                f"WHERE t.{pk_cols[0]['target_column']} IS NULL"
            )
        else:
            pk_select = ", ".join([f"t.{c['target_column']}" for c in pk_cols])
            return (
                f"SELECT {pk_select}\n"
                f"FROM {target} t\n"
                f"LEFT JOIN {source} s ON {pk_join}\n"
                f"WHERE s.{pk_cols[0]['source_column']} IS NULL"
            )

    def gen_value_mismatch_sql_same_db(self, source: str, target: str,
                                        pk_cols: list, columns: list, dialect: str) -> str:
        """Column value comparison when on the same database."""
        pk_join = " AND ".join(
            [f"s.{c['source_column']} = t.{c['target_column']}" for c in pk_cols]
        )
        pk_select = ", ".join([f"s.{c['source_column']}" for c in pk_cols])

        comparisons = []
        for col in columns:
            src_col = col["source_column"]
            tgt_col = col["target_column"]
            rule = col.get("validation_rule", "exact_match")
            tolerance = col.get("tolerance", None)

            if rule == "numeric_tolerance" and tolerance is not None:
                comparisons.append(
                    f"ABS(COALESCE(s.{src_col}, 0) - COALESCE(t.{tgt_col}, 0)) > {tolerance}"
                )
            else:
                src_cast = self._cast_to_string(f"s.{src_col}", dialect)
                tgt_cast = self._cast_to_string(f"t.{tgt_col}", dialect)
                comparisons.append(f"{src_cast} != {tgt_cast}")

        where_clause = " OR ".join(comparisons)

        detail_cols = ", ".join(
            [f"s.{c['source_column']} AS SOURCE_{c['source_column']}, "
             f"t.{c['target_column']} AS TARGET_{c['target_column']}"
             for c in columns]
        )

        return (
            f"SELECT {pk_select}, {detail_cols}\n"
            f"FROM {source} s\n"
            f"INNER JOIN {target} t ON {pk_join}\n"
            f"WHERE {where_clause}"
        )

    # ================================================================
    # CROSS-DB QUERIES (separate queries, compare in Python)
    # ================================================================

    def gen_row_count_sql_single(self, table: str) -> str:
        """Row count for a single table."""
        return f"SELECT COUNT(*) AS ROW_COUNT FROM {table}"

    def gen_pk_extract_sql(self, table: str, pk_columns: list, column_key: str = "source_column") -> str:
        """Extract all primary key values from a table for set comparison."""
        cols = ", ".join([c[column_key] for c in pk_columns])
        return f"SELECT {cols} FROM {table} ORDER BY {cols}"

    def gen_row_extract_sql(self, table: str, pk_cols: list, all_cols: list,
                            column_key: str = "source_column") -> str:
        """Extract all rows for pandas-based comparison."""
        cols = list(set(
            [c[column_key] for c in pk_cols] + [c[column_key] for c in all_cols]
        ))
        col_str = ", ".join(cols)
        return f"SELECT {col_str} FROM {table}"

    # ================================================================
    # METADATA QUERIES
    # ================================================================

    def gen_metadata_sql(self, dialect: str, database: str, schema: str, table: str) -> str:
        """Generate metadata query appropriate to the dialect."""
        if dialect == "oracle":
            return (
                f"SELECT COLUMN_NAME, DATA_TYPE, NULLABLE AS IS_NULLABLE\n"
                f"FROM ALL_TAB_COLUMNS\n"
                f"WHERE OWNER = '{schema.upper()}' AND TABLE_NAME = '{table.upper()}'\n"
                f"ORDER BY COLUMN_ID"
            )
        elif dialect == "mssql":
            return (
                f"SELECT COLUMN_NAME, DATA_TYPE, IS_NULLABLE\n"
                f"FROM {database}.INFORMATION_SCHEMA.COLUMNS\n"
                f"WHERE TABLE_SCHEMA = '{schema}' AND TABLE_NAME = '{table}'\n"
                f"ORDER BY ORDINAL_POSITION"
            )
        else:  # snowflake
            return (
                f"SELECT COLUMN_NAME, DATA_TYPE, IS_NULLABLE\n"
                f"FROM {database}.INFORMATION_SCHEMA.COLUMNS\n"
                f"WHERE TABLE_SCHEMA = '{schema}' AND TABLE_NAME = '{table}'\n"
                f"ORDER BY ORDINAL_POSITION"
            )

    def gen_metadata_sql_sqlite(self, table: str) -> str:
        """Generate metadata query for SQLite using PRAGMA."""
        return f"PRAGMA table_info({table})"

    # ================================================================
    # NULL CHECK & RANGE QUERIES (single-table)
    # ================================================================

    def gen_null_check_sql(self, table: str, column: str) -> str:
        """Check for NULLs in a column."""
        return f"SELECT COUNT(*) AS NULL_COUNT FROM {table} WHERE {column} IS NULL"

    def gen_range_check_sql_single(self, table: str, columns: list, column_key: str = "source_column") -> str:
        """Generate min/max/avg for numeric columns on a single table."""
        metrics = []
        for col in columns:
            col_name = col[column_key]
            metrics.append(
                f"SELECT '{col_name}' AS COLUMN_NAME, "
                f"MIN({col_name}) AS MIN_VAL, "
                f"MAX({col_name}) AS MAX_VAL, "
                f"AVG(CAST({col_name} AS FLOAT)) AS AVG_VAL "
                f"FROM {table}"
            )
        return "\nUNION ALL\n".join(metrics)
