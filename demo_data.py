"""
Demo Data Setup
Creates sample source data in SQLite (in-memory) and target data in Snowflake
with deliberate mismatches to demonstrate the validation tool.
"""

import pandas as pd
from db_connector import DatabaseConnector


# ============================================================
# SAMPLE DATA DEFINITIONS
# ============================================================

SOURCE_EMPLOYEES = [
    (1, "Alice Johnson", 101, 75000.00, "2020-01-15"),
    (2, "Bob Smith", 102, 82000.00, "2019-06-20"),
    (3, "Charlie Brown", 101, 68000.50, "2021-03-10"),
    (4, "Diana Prince", 103, 95000.00, "2018-11-01"),
    (5, "Eve Davis", 102, 71000.00, "2022-07-22"),
    (6, "Frank Miller", 101, 64000.00, "2020-09-14"),
    (7, "Grace Lee", 103, 88000.00, "2019-02-28"),
    (8, "Hank Wilson", 102, 77000.00, "2021-08-05"),
    (9, "Ivy Chen", 101, 72000.00, "2023-01-10"),
    (10, "Jack Taylor", 103, 91000.00, "2017-04-18"),
]

SOURCE_DEPARTMENTS = [
    (101, "Engineering", "New York"),
    (102, "Marketing", "San Francisco"),
    (103, "Finance", "Chicago"),
]

# Target data with deliberate differences for demo:
# - Employee ID 9 is MISSING from target (demonstrates MISSING_ROWS)
# - Employee ID 11 is EXTRA in target (demonstrates EXTRA_ROWS)
# - Employee ID 3 has a salary mismatch: 68000.50 -> 69000.00 (demonstrates VALUE_MISMATCH)
# - Employee ID 5 has a NULL name in target (demonstrates NULL_CHECK)

TARGET_EMPLOYEES = [
    (1, "Alice Johnson", 101, 75000.00, "2020-01-15"),
    (2, "Bob Smith", 102, 82000.00, "2019-06-20"),
    (3, "Charlie Brown", 101, 69000.00, "2021-03-10"),      # salary mismatch
    (4, "Diana Prince", 103, 95000.00, "2018-11-01"),
    (5, None, 102, 71000.00, "2022-07-22"),                  # NULL name
    (6, "Frank Miller", 101, 64000.00, "2020-09-14"),
    (7, "Grace Lee", 103, 88000.00, "2019-02-28"),
    (8, "Hank Wilson", 102, 77000.00, "2021-08-05"),
    # ID 9 missing
    (10, "Jack Taylor", 103, 91000.00, "2017-04-18"),
    (11, "Karen White", 102, 73000.00, "2024-02-01"),        # extra row
]

TARGET_DEPARTMENTS = [
    (101, "Engineering", "New York"),
    (102, "Marketing", "San Francisco"),
    (103, "Finance", "Chicago"),
]


# ============================================================
# SQLITE SOURCE SETUP
# ============================================================

def setup_demo_sqlite() -> DatabaseConnector:
    """Create an in-memory SQLite database with demo source data."""
    conn = DatabaseConnector(db_type="sqlite", database=":memory:")

    conn.execute_statement("""
        CREATE TABLE EMPLOYEES (
            ID INTEGER PRIMARY KEY,
            NAME TEXT NOT NULL,
            DEPARTMENT_ID INTEGER NOT NULL,
            SALARY REAL NOT NULL,
            HIRE_DATE TEXT NOT NULL
        )
    """)

    for emp in SOURCE_EMPLOYEES:
        conn.execute_statement(
            f"INSERT INTO EMPLOYEES (ID, NAME, DEPARTMENT_ID, SALARY, HIRE_DATE) "
            f"VALUES ({emp[0]}, '{emp[1]}', {emp[2]}, {emp[3]}, '{emp[4]}')"
        )

    conn.execute_statement("""
        CREATE TABLE DEPARTMENTS (
            ID INTEGER PRIMARY KEY,
            NAME TEXT NOT NULL,
            LOCATION TEXT NOT NULL
        )
    """)

    for dept in SOURCE_DEPARTMENTS:
        conn.execute_statement(
            f"INSERT INTO DEPARTMENTS (ID, NAME, LOCATION) "
            f"VALUES ({dept[0]}, '{dept[1]}', '{dept[2]}')"
        )

    return conn


# ============================================================
# SNOWFLAKE TARGET SETUP
# ============================================================

def setup_demo_snowflake_target(sf_connector: DatabaseConnector, database: str, schema: str):
    """Create demo target tables in Snowflake with deliberate mismatches."""
    # Create schema if it doesn't exist
    sf_connector.execute_statement(f"CREATE SCHEMA IF NOT EXISTS {database}.{schema}")
    sf_connector.execute_statement(f"USE SCHEMA {database}.{schema}")

    # Drop and recreate EMPLOYEES
    sf_connector.execute_statement(f"DROP TABLE IF EXISTS {database}.{schema}.EMPLOYEES")
    sf_connector.execute_statement(f"""
        CREATE TABLE {database}.{schema}.EMPLOYEES (
            ID INTEGER PRIMARY KEY,
            NAME VARCHAR(100),
            DEPARTMENT_ID INTEGER NOT NULL,
            SALARY NUMBER(10,2) NOT NULL,
            HIRE_DATE DATE NOT NULL
        )
    """)

    for emp in TARGET_EMPLOYEES:
        name_val = f"'{emp[1]}'" if emp[1] is not None else "NULL"
        sf_connector.execute_statement(
            f"INSERT INTO {database}.{schema}.EMPLOYEES (ID, NAME, DEPARTMENT_ID, SALARY, HIRE_DATE) "
            f"VALUES ({emp[0]}, {name_val}, {emp[2]}, {emp[3]}, '{emp[4]}')"
        )

    # Drop and recreate DEPARTMENTS
    sf_connector.execute_statement(f"DROP TABLE IF EXISTS {database}.{schema}.DEPARTMENTS")
    sf_connector.execute_statement(f"""
        CREATE TABLE {database}.{schema}.DEPARTMENTS (
            ID INTEGER PRIMARY KEY,
            NAME VARCHAR(100) NOT NULL,
            LOCATION VARCHAR(100) NOT NULL
        )
    """)

    for dept in TARGET_DEPARTMENTS:
        sf_connector.execute_statement(
            f"INSERT INTO {database}.{schema}.DEPARTMENTS (ID, NAME, LOCATION) "
            f"VALUES ({dept[0]}, '{dept[1]}', '{dept[2]}')"
        )


# ============================================================
# MAPPING CSV GENERATOR
# ============================================================

def get_demo_mapping_df(source_db: str, source_schema: str,
                         target_db: str, target_schema: str) -> pd.DataFrame:
    """Return a pre-built mapping DataFrame for the demo tables."""
    rows = [
        # EMPLOYEES table mapping
        {
            "source_database": source_db, "source_schema": source_schema,
            "source_table": "EMPLOYEES", "source_column": "ID",
            "source_data_type": "INTEGER",
            "target_database": target_db, "target_schema": target_schema,
            "target_table": "EMPLOYEES", "target_column": "ID",
            "target_data_type": "INTEGER",
            "is_primary_key": "Y", "is_nullable": "N",
            "validation_rule": "exact_match", "tolerance": "", "transformation": "none",
        },
        {
            "source_database": source_db, "source_schema": source_schema,
            "source_table": "EMPLOYEES", "source_column": "NAME",
            "source_data_type": "TEXT",
            "target_database": target_db, "target_schema": target_schema,
            "target_table": "EMPLOYEES", "target_column": "NAME",
            "target_data_type": "VARCHAR",
            "is_primary_key": "N", "is_nullable": "N",
            "validation_rule": "exact_match", "tolerance": "", "transformation": "none",
        },
        {
            "source_database": source_db, "source_schema": source_schema,
            "source_table": "EMPLOYEES", "source_column": "DEPARTMENT_ID",
            "source_data_type": "INTEGER",
            "target_database": target_db, "target_schema": target_schema,
            "target_table": "EMPLOYEES", "target_column": "DEPARTMENT_ID",
            "target_data_type": "INTEGER",
            "is_primary_key": "N", "is_nullable": "N",
            "validation_rule": "exact_match", "tolerance": "", "transformation": "none",
        },
        {
            "source_database": source_db, "source_schema": source_schema,
            "source_table": "EMPLOYEES", "source_column": "SALARY",
            "source_data_type": "REAL",
            "target_database": target_db, "target_schema": target_schema,
            "target_table": "EMPLOYEES", "target_column": "SALARY",
            "target_data_type": "NUMBER",
            "is_primary_key": "N", "is_nullable": "N",
            "validation_rule": "exact_match", "tolerance": "", "transformation": "none",
        },
        {
            "source_database": source_db, "source_schema": source_schema,
            "source_table": "EMPLOYEES", "source_column": "HIRE_DATE",
            "source_data_type": "TEXT",
            "target_database": target_db, "target_schema": target_schema,
            "target_table": "EMPLOYEES", "target_column": "HIRE_DATE",
            "target_data_type": "DATE",
            "is_primary_key": "N", "is_nullable": "N",
            "validation_rule": "exact_match", "tolerance": "", "transformation": "none",
        },
        # DEPARTMENTS table mapping
        {
            "source_database": source_db, "source_schema": source_schema,
            "source_table": "DEPARTMENTS", "source_column": "ID",
            "source_data_type": "INTEGER",
            "target_database": target_db, "target_schema": target_schema,
            "target_table": "DEPARTMENTS", "target_column": "ID",
            "target_data_type": "INTEGER",
            "is_primary_key": "Y", "is_nullable": "N",
            "validation_rule": "exact_match", "tolerance": "", "transformation": "none",
        },
        {
            "source_database": source_db, "source_schema": source_schema,
            "source_table": "DEPARTMENTS", "source_column": "NAME",
            "source_data_type": "TEXT",
            "target_database": target_db, "target_schema": target_schema,
            "target_table": "DEPARTMENTS", "target_column": "NAME",
            "target_data_type": "VARCHAR",
            "is_primary_key": "N", "is_nullable": "N",
            "validation_rule": "exact_match", "tolerance": "", "transformation": "none",
        },
        {
            "source_database": source_db, "source_schema": source_schema,
            "source_table": "DEPARTMENTS", "source_column": "LOCATION",
            "source_data_type": "TEXT",
            "target_database": target_db, "target_schema": target_schema,
            "target_table": "DEPARTMENTS", "target_column": "LOCATION",
            "target_data_type": "VARCHAR",
            "is_primary_key": "N", "is_nullable": "N",
            "validation_rule": "exact_match", "tolerance": "", "transformation": "none",
        },
    ]
    return pd.DataFrame(rows)
