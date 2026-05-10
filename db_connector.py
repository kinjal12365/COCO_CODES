"""
Unified Database Connection Layer
Supports: Snowflake, Oracle, SQL Server via SQLAlchemy
Snowflake auth methods: externalbrowser (SSO), password, key-pair
"""

import pandas as pd
from sqlalchemy import create_engine, text, inspect
from urllib.parse import quote_plus


class DatabaseConnector:
    """Unified database connector supporting Snowflake, Oracle, and SQL Server."""

    SUPPORTED_TYPES = ("snowflake", "oracle", "sqlserver", "sqlite")
    SNOWFLAKE_AUTH_METHODS = ("externalbrowser", "password", "keypair")

    def __init__(self, db_type: str, **kwargs):
        """
        Initialize database connector.

        Args:
            db_type: One of 'snowflake', 'oracle', 'sqlserver'
            kwargs: Connection parameters specific to the db_type

        Snowflake kwargs:
            account, user, database, schema, warehouse, role (optional)
            auth_method: 'externalbrowser' (SSO), 'password', or 'keypair'
            password: required if auth_method='password'
            private_key_path: required if auth_method='keypair'

        Oracle kwargs:
            host, port, service_name, user, password

        SQL Server kwargs:
            host, port, database, user, password, driver (optional)

        SQLite kwargs:
            database: path to DB file, or ':memory:' for in-memory (default)
        """
        self.db_type = db_type.lower().strip()
        if self.db_type not in self.SUPPORTED_TYPES:
            raise ValueError(f"Unsupported db_type: '{db_type}'. Must be one of {self.SUPPORTED_TYPES}")

        self.params = kwargs
        self._validate_params()
        self.engine = self._create_engine()

    def _validate_params(self):
        """Validate required parameters are not empty."""
        if self.db_type == "snowflake":
            auth_method = self.params.get("auth_method", "externalbrowser")
            required = ["account", "user", "database"]
            if auth_method == "password":
                required.append("password")
            elif auth_method == "keypair":
                required.append("private_key_path")
            elif auth_method == "pat":
                required.append("pat_token")
            # externalbrowser doesn't need password or token
        elif self.db_type == "oracle":
            required = ["host", "service_name", "user", "password"]
        elif self.db_type == "sqlserver":
            required = ["host", "database", "user", "password"]
        elif self.db_type == "sqlite":
            required = []  # no required params for in-memory
        else:
            required = []

        missing = [k for k in required if not self.params.get(k)]
        if missing:
            raise ValueError(f"Missing required fields for {self.db_type}: {', '.join(missing)}")

    def _create_engine(self):
        """Build SQLAlchemy engine based on db_type."""
        if self.db_type == "snowflake":
            return self._create_snowflake_engine()
        elif self.db_type == "oracle":
            return self._create_oracle_engine()
        elif self.db_type == "sqlserver":
            return self._create_sqlserver_engine()
        elif self.db_type == "sqlite":
            return self._create_sqlite_engine()

    def _create_snowflake_engine(self):
        account = self.params["account"]
        user = self.params["user"]
        database = self.params["database"]
        schema = self.params.get("schema", "PUBLIC")
        warehouse = self.params.get("warehouse", "")
        role = self.params.get("role", "")
        auth_method = self.params.get("auth_method", "oauth_code")

        self._use_direct_connector = False

        if auth_method == "oauth_code":
            # OAuth Authorization Code flow (same as Cortex CLI uses)
            # Opens browser for consent, caches token for reuse
            import snowflake.connector

            conn_params = {
                "account": account,
                "user": user,
                "database": database,
                "schema": schema,
                "authenticator": "OAUTH_AUTHORIZATION_CODE",
                "client_store_temporary_credential": True,
            }
            if warehouse:
                conn_params["warehouse"] = warehouse
            if role:
                conn_params["role"] = role

            self._snowflake_conn = snowflake.connector.connect(**conn_params)
            self._use_direct_connector = True
            return None

        elif auth_method == "externalbrowser":
            # Browser-based SSO (SAML) - requires IDP configuration
            import snowflake.connector

            conn_params = {
                "account": account,
                "user": user,
                "database": database,
                "schema": schema,
                "authenticator": "externalbrowser",
            }
            if warehouse:
                conn_params["warehouse"] = warehouse
            if role:
                conn_params["role"] = role

            self._snowflake_conn = snowflake.connector.connect(**conn_params)
            self._use_direct_connector = True
            return None

        elif auth_method == "pat":
            # Programmatic Access Token
            import snowflake.connector

            pat_token = self.params.get("pat_token", "")
            conn_params = {
                "account": account,
                "user": user,
                "database": database,
                "schema": schema,
                "authenticator": "oauth",
                "token": pat_token,
            }
            if warehouse:
                conn_params["warehouse"] = warehouse
            if role:
                conn_params["role"] = role

            self._snowflake_conn = snowflake.connector.connect(**conn_params)
            self._use_direct_connector = True
            return None

        elif auth_method == "keypair":
            from cryptography.hazmat.primitives import serialization
            from cryptography.hazmat.backends import default_backend

            private_key_path = self.params["private_key_path"]
            private_key_passphrase = self.params.get("private_key_passphrase", None)

            with open(private_key_path, "rb") as key_file:
                p_key = serialization.load_pem_private_key(
                    key_file.read(),
                    password=private_key_passphrase.encode() if private_key_passphrase else None,
                    backend=default_backend(),
                )

            pkb = p_key.private_bytes(
                encoding=serialization.Encoding.DER,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption(),
            )

            url = f"snowflake://{user}@{account}/{database}/{schema}"
            connect_args = {"private_key": pkb}
            if warehouse:
                connect_args["warehouse"] = warehouse
            if role:
                connect_args["role"] = role
            return create_engine(url, connect_args=connect_args)

        else:
            # Password authentication
            password = quote_plus(self.params["password"])
            url = f"snowflake://{user}:{password}@{account}/{database}/{schema}"
            connect_args = {}
            if warehouse:
                connect_args["warehouse"] = warehouse
            if role:
                connect_args["role"] = role
            return create_engine(url, connect_args=connect_args)

    def _create_oracle_engine(self):
        host = self.params["host"]
        port = self.params.get("port", 1521)
        service_name = self.params["service_name"]
        user = self.params["user"]
        password = quote_plus(self.params["password"])

        url = f"oracle+oracledb://{user}:{password}@{host}:{port}/?service_name={service_name}"
        return create_engine(url)

    def _create_sqlserver_engine(self):
        host = self.params["host"]
        port = self.params.get("port", 1433)
        database = self.params["database"]
        user = self.params["user"]
        password = quote_plus(self.params["password"])
        driver = self.params.get("driver", "ODBC Driver 18 for SQL Server")

        driver_encoded = quote_plus(driver)
        url = (
            f"mssql+pyodbc://{user}:{password}@{host}:{port}/{database}"
            f"?driver={driver_encoded}&TrustServerCertificate=yes"
        )
        return create_engine(url)

    def _create_sqlite_engine(self):
        database = self.params.get("database", ":memory:")
        if database == ":memory:":
            # For in-memory SQLite, use StaticPool to share the same connection
            from sqlalchemy.pool import StaticPool
            return create_engine(
                "sqlite://",
                connect_args={"check_same_thread": False},
                poolclass=StaticPool,
            )
        else:
            return create_engine(f"sqlite:///{database}")

    def execute_query(self, sql: str) -> pd.DataFrame:
        """Execute a SQL query and return results as a pandas DataFrame."""
        if getattr(self, '_use_direct_connector', False):
            # Use snowflake-connector-python directly
            cursor = self._snowflake_conn.cursor()
            cursor.execute(sql)
            columns = [desc[0] for desc in cursor.description]
            rows = cursor.fetchall()
            cursor.close()
            return pd.DataFrame(rows, columns=columns)
        else:
            with self.engine.connect() as conn:
                result = conn.execute(text(sql))
                columns = list(result.keys())
                rows = result.fetchall()
                return pd.DataFrame(rows, columns=columns)

    def execute_statement(self, sql: str):
        """Execute a DDL/DML statement (CREATE TABLE, INSERT, etc.) without returning results."""
        if getattr(self, '_use_direct_connector', False):
            cursor = self._snowflake_conn.cursor()
            cursor.execute(sql)
            cursor.close()
        else:
            with self.engine.connect() as conn:
                conn.execute(text(sql))
                conn.commit()

    def test_connection(self) -> tuple:
        """
        Test if the connection is alive.
        Returns (True, "OK") on success or (False, "error message") on failure.
        """
        try:
            test_sql = "SELECT 1 FROM DUAL" if self.db_type == "oracle" else "SELECT 1"
            if getattr(self, '_use_direct_connector', False):
                cursor = self._snowflake_conn.cursor()
                cursor.execute(test_sql)
                cursor.close()
            else:
                with self.engine.connect() as conn:
                    conn.execute(text(test_sql))
            return True, "OK"
        except Exception as e:
            return False, str(e)

    def get_dialect(self) -> str:
        """Return the dialect identifier."""
        dialect_map = {
            "snowflake": "snowflake",
            "oracle": "oracle",
            "sqlserver": "mssql",
            "sqlite": "sqlite",
        }
        return dialect_map[self.db_type]

    def get_table_columns(self, schema: str, table: str) -> pd.DataFrame:
        """Get column metadata using SQLAlchemy inspector."""
        insp = inspect(self.engine)
        columns = insp.get_columns(table, schema=schema)
        rows = []
        for col in columns:
            rows.append({
                "COLUMN_NAME": col["name"],
                "DATA_TYPE": str(col["type"]),
                "IS_NULLABLE": "YES" if col.get("nullable", True) else "NO",
            })
        return pd.DataFrame(rows)

    def close(self):
        """Dispose of the engine connection pool or close direct connection."""
        if getattr(self, '_use_direct_connector', False):
            if hasattr(self, '_snowflake_conn') and self._snowflake_conn:
                self._snowflake_conn.close()
        elif self.engine:
            self.engine.dispose()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
