"""
Cortex AI Integration
Uses Snowflake Cortex REST API (via OpenAI SDK) for:
- Full test case and SQL query generation from mapping CSV + metadata
- SQL dialect translation
- AI-powered validation result analysis
"""

import json


class CortexAITranslator:
    """Snowflake Cortex LLM integration - generates ALL validation SQL and test cases."""

    SYSTEM_PROMPT_GENERATE_TESTS = """You are a data validation SQL expert.
Given a source-target column mapping and optional metadata (column types, PKs, sample data),
generate a comprehensive set of validation test cases as SQL queries.

For each source-target table pair, generate these test types:
1. ROW_COUNT - Compare row counts between source and target
2. MISSING_ROWS - Find rows in source that are missing from target (using PKs)
3. EXTRA_ROWS - Find rows in target that don't exist in source (using PKs)
4. VALUE_MISMATCH - Compare column values for matched rows (using PKs to join)
5. NULL_CHECK - Find unexpected NULLs in non-nullable target columns
6. DATA_TYPE_CHECK - Validate data types are compatible
7. RANGE_CHECK - Compare min/max/avg of numeric columns

IMPORTANT DIALECT RULES:
- Snowflake: Use CAST(col AS VARCHAR), INFORMATION_SCHEMA.COLUMNS, DB.SCHEMA.TABLE format
- Oracle: Use CAST(col AS VARCHAR2(4000)), ALL_TAB_COLUMNS, SCHEMA.TABLE format, FROM DUAL for bare SELECTs
- SQL Server (T-SQL): Use CAST(col AS NVARCHAR(MAX)), INFORMATION_SCHEMA.COLUMNS, DB.SCHEMA.TABLE format, TOP N (not LIMIT)

Return a JSON array of test cases with this structure:
[
  {
    "test_type": "ROW_COUNT",
    "description": "Compare row counts between source and target",
    "source_sql": "SELECT COUNT(*) AS ROW_COUNT FROM ...",
    "target_sql": "SELECT COUNT(*) AS ROW_COUNT FROM ...",
    "execution_mode": "cross_db" or "same_db",
    "sql": "combined SQL if same_db (optional)"
  }
]

If source and target are on the SAME database type, use JOINs in a single "sql" field.
If they are on DIFFERENT database types, provide separate "source_sql" and "target_sql".

Return ONLY the JSON array, no explanation or markdown."""

    SYSTEM_PROMPT_TRANSLATE = """You are a SQL dialect translation expert.
Given SQL in the source dialect, translate it to the target dialect exactly.
Preserve the logic. Handle dialect-specific functions:
- Snowflake CAST(x AS VARCHAR) -> Oracle CAST(x AS VARCHAR2(4000)) -> SQL Server CAST(x AS NVARCHAR(MAX))
- Snowflake ILIKE -> Oracle/SQL Server UPPER(...) LIKE UPPER(...)
- Snowflake INFORMATION_SCHEMA -> Oracle ALL_TAB_COLUMNS
- Snowflake DATEADD -> Oracle ADD_MONTHS/interval -> SQL Server DATEADD
- Oracle requires FROM DUAL for bare SELECTs
- SQL Server uses TOP N instead of LIMIT N
Return ONLY the translated SQL, no explanation or markdown formatting."""

    SYSTEM_PROMPT_ANALYZE = """You are a data validation analyst.
Given validation test results (pass/fail counts, mismatches, data types),
provide a concise analysis including:
1. Summary of data quality issues found
2. Potential root causes for mismatches
3. Recommended actions to resolve issues
Keep the response under 500 words. Be specific and actionable."""

    SYSTEM_PROMPT_CUSTOM_VALIDATION = """You are a SQL expert.
Given a natural language description of a data validation rule and the target SQL dialect,
generate a SQL query that implements the validation.
The query should return rows that FAIL the validation (violations).
Return ONLY the SQL query, no explanation."""

    def __init__(self, account_url: str, pat_token: str, model: str = "claude-3-5-sonnet"):
        """
        Initialize Cortex AI.

        Args:
            account_url: Snowflake account URL (e.g., https://myaccount.snowflakecomputing.com)
            pat_token: Programmatic Access Token for authentication
            model: Model to use (default: claude-3-5-sonnet)
        """
        self.account_url = account_url.rstrip("/")
        self.pat_token = pat_token
        self.model = model
        self.client = None
        self._init_client()

    def _init_client(self):
        """Initialize OpenAI client pointed at Cortex REST API."""
        try:
            from openai import OpenAI
            self.client = OpenAI(
                api_key=self.pat_token,
                base_url=f"{self.account_url}/api/v2/cortex/v1",
            )
        except ImportError:
            raise ImportError(
                "The 'openai' package is required for Cortex AI integration. "
                "Install it with: pip install openai"
            )

    def _call_llm(self, system_prompt: str, user_prompt: str, max_tokens: int = 8192) -> str:
        """Make a call to the Cortex LLM."""
        if not self.client:
            raise RuntimeError("Cortex AI client not initialized")

        response = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0,
            max_tokens=max_tokens,
        )
        return response.choices[0].message.content.strip()

    def _strip_code_blocks(self, text: str) -> str:
        """Remove markdown code block formatting if present."""
        if text.startswith("```"):
            lines = text.split("\n")
            lines = [l for l in lines if not l.startswith("```")]
            text = "\n".join(lines)
        return text.strip()

    # ================================================================
    # FULL TEST CASE GENERATION (PRIMARY FUNCTION)
    # ================================================================

    def generate_all_test_cases(self, mapping_csv_text: str, source_dialect: str,
                                 target_dialect: str, source_metadata: dict = None,
                                 target_metadata: dict = None) -> list:
        """
        Generate ALL validation test cases and SQL using Cortex AI.

        Args:
            mapping_csv_text: The mapping CSV content as a string
            source_dialect: 'snowflake', 'oracle', or 'mssql'
            target_dialect: 'snowflake', 'oracle', or 'mssql'
            source_metadata: Optional JSON metadata for source (from metadata_extractor.py)
            target_metadata: Optional JSON metadata for target (from metadata_extractor.py)

        Returns:
            List of test case dicts with SQL queries ready to execute
        """
        dialect_names = {
            "snowflake": "Snowflake SQL",
            "oracle": "Oracle PL/SQL",
            "mssql": "Microsoft SQL Server T-SQL",
        }
        source_name = dialect_names.get(source_dialect, source_dialect)
        target_name = dialect_names.get(target_dialect, target_dialect)

        is_cross_db = source_dialect != target_dialect

        # Build the user prompt with all context
        user_prompt = f"""Generate validation test cases for the following migration:

SOURCE DATABASE: {source_name}
TARGET DATABASE: {target_name}
CROSS-DATABASE MODE: {"YES - generate separate source_sql and target_sql" if is_cross_db else "NO - generate combined sql with JOINs"}

COLUMN MAPPING (CSV):
{mapping_csv_text}
"""

        if source_metadata:
            user_prompt += f"""
SOURCE METADATA (extracted from on-prem database):
{json.dumps(source_metadata, indent=2, default=str)}
"""

        if target_metadata:
            user_prompt += f"""
TARGET METADATA (extracted from on-prem database):
{json.dumps(target_metadata, indent=2, default=str)}
"""

        user_prompt += """
Generate the complete set of validation test cases as a JSON array.
Each test case must have: test_type, description, execution_mode, and the appropriate SQL fields.
"""

        result = self._call_llm(self.SYSTEM_PROMPT_GENERATE_TESTS, user_prompt, max_tokens=16384)
        result = self._strip_code_blocks(result)

        try:
            test_cases = json.loads(result)
            if not isinstance(test_cases, list):
                raise ValueError("Expected a JSON array")

            # Normalize test case structure
            normalized = []
            for tc in test_cases:
                normalized_tc = {
                    "test_type": tc.get("test_type", "UNKNOWN"),
                    "description": tc.get("description", ""),
                    "execution_mode": tc.get("execution_mode", "cross_db" if is_cross_db else "same_db"),
                    "source_table": tc.get("source_table", ""),
                    "target_table": tc.get("target_table", ""),
                }
                if "sql" in tc:
                    normalized_tc["sql"] = tc["sql"]
                if "source_sql" in tc:
                    normalized_tc["source_sql"] = tc["source_sql"]
                if "target_sql" in tc:
                    normalized_tc["target_sql"] = tc["target_sql"]
                normalized.append(normalized_tc)

            return normalized

        except (json.JSONDecodeError, ValueError) as e:
            # If JSON parsing fails, return a single error test case
            return [{
                "test_type": "GENERATION_ERROR",
                "description": f"Cortex AI returned invalid JSON: {str(e)}",
                "execution_mode": "error",
                "raw_response": result,
                "source_table": "",
                "target_table": "",
            }]

    # ================================================================
    # SQL TRANSLATION
    # ================================================================

    def translate_sql(self, sql: str, source_dialect: str, target_dialect: str) -> str:
        """Translate SQL from one dialect to another using Cortex LLM."""
        dialect_names = {
            "snowflake": "Snowflake SQL",
            "oracle": "Oracle PL/SQL",
            "mssql": "Microsoft SQL Server T-SQL",
        }
        source_name = dialect_names.get(source_dialect, source_dialect)
        target_name = dialect_names.get(target_dialect, target_dialect)

        user_prompt = (
            f"Translate the following {source_name} query to {target_name}:\n\n"
            f"```sql\n{sql}\n```"
        )
        result = self._call_llm(self.SYSTEM_PROMPT_TRANSLATE, user_prompt)
        return self._strip_code_blocks(result)

    # ================================================================
    # CUSTOM VALIDATION
    # ================================================================

    def generate_custom_validation(self, description: str, dialect: str,
                                    table_name: str, columns: list) -> str:
        """Generate a custom validation SQL query from natural language."""
        dialect_names = {
            "snowflake": "Snowflake SQL",
            "oracle": "Oracle PL/SQL",
            "mssql": "Microsoft SQL Server T-SQL",
        }
        dialect_name = dialect_names.get(dialect, dialect)

        user_prompt = (
            f"Target dialect: {dialect_name}\n"
            f"Table: {table_name}\n"
            f"Available columns: {', '.join(columns)}\n\n"
            f"Validation rule: {description}\n\n"
            f"Generate a SQL query that returns rows violating this rule."
        )
        result = self._call_llm(self.SYSTEM_PROMPT_CUSTOM_VALIDATION, user_prompt)
        return self._strip_code_blocks(result)

    # ================================================================
    # RESULTS ANALYSIS
    # ================================================================

    def analyze_results(self, results_summary: dict) -> str:
        """AI-powered analysis of validation results."""
        user_prompt = (
            f"Analyze these data validation results:\n\n"
            f"{json.dumps(results_summary, indent=2, default=str)}"
        )
        return self._call_llm(self.SYSTEM_PROMPT_ANALYZE, user_prompt)

    # ================================================================
    # HEALTH CHECK
    # ================================================================

    def is_available(self) -> bool:
        """Check if Cortex AI is reachable."""
        try:
            self._call_llm("Reply with only the word 'ok'", "Test", max_tokens=10)
            return True
        except Exception:
            return False


class CortexAIviaSQL:
    """
    Cortex AI integration via SQL (SNOWFLAKE.CORTEX.COMPLETE).
    Uses an existing DatabaseConnector to call Cortex - no separate credentials needed.
    """

    SYSTEM_PROMPT_GENERATE_TESTS = CortexAITranslator.SYSTEM_PROMPT_GENERATE_TESTS
    SYSTEM_PROMPT_TRANSLATE = CortexAITranslator.SYSTEM_PROMPT_TRANSLATE
    SYSTEM_PROMPT_ANALYZE = CortexAITranslator.SYSTEM_PROMPT_ANALYZE
    SYSTEM_PROMPT_CUSTOM_VALIDATION = CortexAITranslator.SYSTEM_PROMPT_CUSTOM_VALIDATION

    def __init__(self, connector, model: str = "claude-3-5-sonnet"):
        """
        Initialize Cortex AI via SQL.

        Args:
            connector: A DatabaseConnector instance connected to Snowflake
            model: Model to use (default: claude-3-5-sonnet)
        """
        self.connector = connector
        self.model = model

    def _call_llm(self, system_prompt: str, user_prompt: str, max_tokens: int = 4096) -> str:
        """Call Cortex COMPLETE via SQL."""
        # Escape single quotes in prompts for SQL
        sys_escaped = system_prompt.replace("'", "''")
        user_escaped = user_prompt.replace("'", "''")

        sql = f"""
SELECT SNOWFLAKE.CORTEX.COMPLETE(
    '{self.model}',
    [
        {{'role': 'system', 'content': '{sys_escaped}'}},
        {{'role': 'user', 'content': '{user_escaped}'}}
    ],
    {{
        'temperature': 0,
        'max_tokens': {min(max_tokens, 4096)}
    }}
) AS response
"""
        df = self.connector.execute_query(sql)
        if df.empty:
            raise RuntimeError("Cortex COMPLETE returned no results")

        # Parse the response - it returns a JSON string
        response_raw = str(df.iloc[0]["RESPONSE"])
        try:
            response_json = json.loads(response_raw)
            # Extract the message content from the response
            if "choices" in response_json:
                return response_json["choices"][0]["messages"].strip()
            elif "messages" in response_json:
                return response_json["messages"].strip()
            elif "message" in response_json:
                return response_json["message"].strip()
            else:
                return response_raw.strip()
        except (json.JSONDecodeError, KeyError, IndexError):
            # If it's just plain text, return as-is
            return response_raw.strip()

    def _strip_code_blocks(self, text: str) -> str:
        """Remove markdown code block formatting if present."""
        if text.startswith("```"):
            lines = text.split("\n")
            lines = [l for l in lines if not l.startswith("```")]
            text = "\n".join(lines)
        return text.strip()

    def generate_all_test_cases(self, mapping_csv_text: str, source_dialect: str,
                                 target_dialect: str, source_metadata: dict = None,
                                 target_metadata: dict = None) -> list:
        """Generate ALL validation test cases using Cortex AI via SQL."""
        dialect_names = {
            "snowflake": "Snowflake SQL",
            "oracle": "Oracle PL/SQL",
            "mssql": "Microsoft SQL Server T-SQL",
        }
        source_name = dialect_names.get(source_dialect, source_dialect)
        target_name = dialect_names.get(target_dialect, target_dialect)
        is_cross_db = source_dialect != target_dialect

        user_prompt = f"""Generate validation test cases for the following migration:

SOURCE DATABASE: {source_name}
TARGET DATABASE: {target_name}
CROSS-DATABASE MODE: {"YES - generate separate source_sql and target_sql" if is_cross_db else "NO - generate combined sql with JOINs"}

COLUMN MAPPING (CSV):
{mapping_csv_text}
"""
        if source_metadata:
            user_prompt += f"\nSOURCE METADATA:\n{json.dumps(source_metadata, indent=2, default=str)}\n"
        if target_metadata:
            user_prompt += f"\nTARGET METADATA:\n{json.dumps(target_metadata, indent=2, default=str)}\n"

        user_prompt += "\nGenerate the complete set of validation test cases as a JSON array."

        result = self._call_llm(self.SYSTEM_PROMPT_GENERATE_TESTS, user_prompt, max_tokens=4096)
        result = self._strip_code_blocks(result)

        try:
            test_cases = json.loads(result)
            if not isinstance(test_cases, list):
                raise ValueError("Expected a JSON array")

            normalized = []
            for tc in test_cases:
                normalized_tc = {
                    "test_type": tc.get("test_type", "UNKNOWN"),
                    "description": tc.get("description", ""),
                    "execution_mode": tc.get("execution_mode", "cross_db" if is_cross_db else "same_db"),
                    "source_table": tc.get("source_table", ""),
                    "target_table": tc.get("target_table", ""),
                }
                if "sql" in tc:
                    normalized_tc["sql"] = tc["sql"]
                if "source_sql" in tc:
                    normalized_tc["source_sql"] = tc["source_sql"]
                if "target_sql" in tc:
                    normalized_tc["target_sql"] = tc["target_sql"]
                normalized.append(normalized_tc)
            return normalized

        except (json.JSONDecodeError, ValueError) as e:
            return [{
                "test_type": "GENERATION_ERROR",
                "description": f"Cortex AI returned invalid JSON: {str(e)}",
                "execution_mode": "error",
                "raw_response": result,
                "source_table": "",
                "target_table": "",
            }]

    def translate_sql(self, sql: str, source_dialect: str, target_dialect: str) -> str:
        """Translate SQL between dialects."""
        dialect_names = {
            "snowflake": "Snowflake SQL",
            "oracle": "Oracle PL/SQL",
            "mssql": "Microsoft SQL Server T-SQL",
        }
        user_prompt = (
            f"Translate from {dialect_names.get(source_dialect, source_dialect)} "
            f"to {dialect_names.get(target_dialect, target_dialect)}:\n\n```sql\n{sql}\n```"
        )
        result = self._call_llm(self.SYSTEM_PROMPT_TRANSLATE, user_prompt)
        return self._strip_code_blocks(result)

    def analyze_results(self, results_summary: dict) -> str:
        """AI-powered analysis of validation results."""
        user_prompt = f"Analyze these data validation results:\n\n{json.dumps(results_summary, indent=2, default=str)}"
        return self._call_llm(self.SYSTEM_PROMPT_ANALYZE, user_prompt)

    def is_available(self) -> bool:
        """Check if Cortex AI is reachable via SQL."""
        try:
            sql = f"SELECT SNOWFLAKE.CORTEX.COMPLETE('{self.model}', 'Reply with ok') AS response"
            df = self.connector.execute_query(sql)
            return not df.empty
        except Exception:
            return False
