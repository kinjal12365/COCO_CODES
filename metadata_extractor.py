"""
Metadata Extractor Script
Run this on your on-prem Oracle or SQL Server to extract table/column metadata
into a JSON file that the validation tool can consume.

Usage:
    python metadata_extractor.py --db-type oracle --host 192.168.1.100 --port 1521 \
        --service-name ORCL --user myuser --password mypass \
        --schema HR --tables EMPLOYEES,DEPARTMENTS --output metadata.json

    python metadata_extractor.py --db-type sqlserver --host 192.168.1.200 --port 1433 \
        --database MyDB --user sa --password mypass \
        --schema dbo --tables Orders,Customers --output metadata.json
"""

import argparse
import json
import sys

try:
    from sqlalchemy import create_engine, text, inspect
    from urllib.parse import quote_plus
except ImportError:
    print("ERROR: sqlalchemy is required. Install with: pip install sqlalchemy oracledb pyodbc")
    sys.exit(1)


def create_oracle_engine(host, port, service_name, user, password):
    password_enc = quote_plus(password)
    url = f"oracle+oracledb://{user}:{password_enc}@{host}:{port}/?service_name={service_name}"
    return create_engine(url)


def create_sqlserver_engine(host, port, database, user, password, driver="ODBC Driver 18 for SQL Server"):
    password_enc = quote_plus(password)
    driver_enc = quote_plus(driver)
    url = (
        f"mssql+pyodbc://{user}:{password_enc}@{host}:{port}/{database}"
        f"?driver={driver_enc}&TrustServerCertificate=yes"
    )
    return create_engine(url)


def extract_metadata_oracle(engine, schema, tables):
    """Extract metadata from Oracle using ALL_TAB_COLUMNS."""
    metadata = {"db_type": "oracle", "schema": schema, "tables": {}}

    with engine.connect() as conn:
        for table in tables:
            table_upper = table.upper()
            schema_upper = schema.upper()

            # Get columns
            result = conn.execute(text(
                f"SELECT COLUMN_NAME, DATA_TYPE, DATA_LENGTH, DATA_PRECISION, "
                f"DATA_SCALE, NULLABLE, COLUMN_ID "
                f"FROM ALL_TAB_COLUMNS "
                f"WHERE OWNER = :schema AND TABLE_NAME = :table "
                f"ORDER BY COLUMN_ID"
            ), {"schema": schema_upper, "table": table_upper})

            columns = []
            for row in result:
                col = {
                    "column_name": row[0],
                    "data_type": row[1],
                    "data_length": row[2],
                    "data_precision": row[3],
                    "data_scale": row[4],
                    "is_nullable": "YES" if row[5] == "Y" else "NO",
                    "ordinal_position": row[6],
                }
                columns.append(col)

            # Get primary keys
            pk_result = conn.execute(text(
                f"SELECT cols.COLUMN_NAME "
                f"FROM ALL_CONSTRAINTS cons "
                f"JOIN ALL_CONS_COLUMNS cols ON cons.CONSTRAINT_NAME = cols.CONSTRAINT_NAME "
                f"  AND cons.OWNER = cols.OWNER "
                f"WHERE cons.CONSTRAINT_TYPE = 'P' "
                f"  AND cons.OWNER = :schema AND cons.TABLE_NAME = :table "
                f"ORDER BY cols.POSITION"
            ), {"schema": schema_upper, "table": table_upper})
            primary_keys = [row[0] for row in pk_result]

            # Get row count
            count_result = conn.execute(text(
                f"SELECT COUNT(*) FROM {schema_upper}.{table_upper}"
            ))
            row_count = count_result.scalar()

            # Get sample data (first 5 rows)
            sample_result = conn.execute(text(
                f"SELECT * FROM {schema_upper}.{table_upper} "
                f"FETCH FIRST 5 ROWS ONLY"
            ))
            sample_cols = list(sample_result.keys())
            sample_rows = [dict(zip(sample_cols, row)) for row in sample_result]

            metadata["tables"][table_upper] = {
                "columns": columns,
                "primary_keys": primary_keys,
                "row_count": row_count,
                "sample_data": sample_rows,
            }

    return metadata


def extract_metadata_sqlserver(engine, schema, tables, database):
    """Extract metadata from SQL Server using INFORMATION_SCHEMA."""
    metadata = {"db_type": "sqlserver", "database": database, "schema": schema, "tables": {}}

    with engine.connect() as conn:
        for table in tables:
            # Get columns
            result = conn.execute(text(
                f"SELECT COLUMN_NAME, DATA_TYPE, CHARACTER_MAXIMUM_LENGTH, "
                f"NUMERIC_PRECISION, NUMERIC_SCALE, IS_NULLABLE, ORDINAL_POSITION "
                f"FROM INFORMATION_SCHEMA.COLUMNS "
                f"WHERE TABLE_SCHEMA = :schema AND TABLE_NAME = :table "
                f"ORDER BY ORDINAL_POSITION"
            ), {"schema": schema, "table": table})

            columns = []
            for row in result:
                col = {
                    "column_name": row[0],
                    "data_type": row[1],
                    "character_max_length": row[2],
                    "numeric_precision": row[3],
                    "numeric_scale": row[4],
                    "is_nullable": row[5],
                    "ordinal_position": row[6],
                }
                columns.append(col)

            # Get primary keys
            pk_result = conn.execute(text(
                f"SELECT KU.COLUMN_NAME "
                f"FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS TC "
                f"JOIN INFORMATION_SCHEMA.KEY_COLUMN_USAGE KU "
                f"  ON TC.CONSTRAINT_NAME = KU.CONSTRAINT_NAME "
                f"WHERE TC.CONSTRAINT_TYPE = 'PRIMARY KEY' "
                f"  AND KU.TABLE_SCHEMA = :schema AND KU.TABLE_NAME = :table "
                f"ORDER BY KU.ORDINAL_POSITION"
            ), {"schema": schema, "table": table})
            primary_keys = [row[0] for row in pk_result]

            # Get row count
            count_result = conn.execute(text(
                f"SELECT COUNT(*) FROM [{schema}].[{table}]"
            ))
            row_count = count_result.scalar()

            # Get sample data (first 5 rows)
            sample_result = conn.execute(text(
                f"SELECT TOP 5 * FROM [{schema}].[{table}]"
            ))
            sample_cols = list(sample_result.keys())
            sample_rows = [dict(zip(sample_cols, row)) for row in sample_result]

            metadata["tables"][table] = {
                "columns": columns,
                "primary_keys": primary_keys,
                "row_count": row_count,
                "sample_data": sample_rows,
            }

    return metadata


def main():
    parser = argparse.ArgumentParser(
        description="Extract table metadata from Oracle/SQL Server for the validation tool"
    )
    parser.add_argument("--db-type", required=True, choices=["oracle", "sqlserver"],
                        help="Database type")
    parser.add_argument("--host", required=True, help="Database host")
    parser.add_argument("--port", type=int, help="Database port (default: 1521 for Oracle, 1433 for SQL Server)")
    parser.add_argument("--user", required=True, help="Username")
    parser.add_argument("--password", required=True, help="Password")
    parser.add_argument("--schema", required=True, help="Schema/Owner name")
    parser.add_argument("--tables", required=True, help="Comma-separated list of table names")
    parser.add_argument("--output", default="metadata.json", help="Output JSON file path")

    # Oracle-specific
    parser.add_argument("--service-name", help="Oracle service name (required for Oracle)")

    # SQL Server-specific
    parser.add_argument("--database", help="Database name (required for SQL Server)")
    parser.add_argument("--driver", default="ODBC Driver 18 for SQL Server",
                        help="ODBC driver name")

    args = parser.parse_args()

    # Set default ports
    if args.port is None:
        args.port = 1521 if args.db_type == "oracle" else 1433

    tables = [t.strip() for t in args.tables.split(",")]

    print(f"Connecting to {args.db_type} at {args.host}:{args.port}...")

    try:
        if args.db_type == "oracle":
            if not args.service_name:
                print("ERROR: --service-name is required for Oracle")
                sys.exit(1)
            engine = create_oracle_engine(args.host, args.port, args.service_name,
                                          args.user, args.password)
            metadata = extract_metadata_oracle(engine, args.schema, tables)

        elif args.db_type == "sqlserver":
            if not args.database:
                print("ERROR: --database is required for SQL Server")
                sys.exit(1)
            engine = create_sqlserver_engine(args.host, args.port, args.database,
                                            args.user, args.password, args.driver)
            metadata = extract_metadata_sqlserver(engine, args.schema, tables, args.database)

        engine.dispose()

        # Write output
        with open(args.output, "w") as f:
            json.dump(metadata, f, indent=2, default=str)

        print(f"Metadata extracted successfully!")
        print(f"  Tables: {len(metadata['tables'])}")
        for tname, tinfo in metadata["tables"].items():
            print(f"    - {tname}: {len(tinfo['columns'])} columns, "
                  f"{tinfo['row_count']} rows, PKs: {tinfo['primary_keys']}")
        print(f"  Output: {args.output}")

    except Exception as e:
        print(f"ERROR: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
