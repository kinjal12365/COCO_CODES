"""
Snowflake Cortex LLM Components for LangFlow
Import this as a custom component in LangFlow to use Snowflake Cortex
as an LLM provider within your validation flows.

Usage:
1. In LangFlow UI, go to Components > Custom
2. Upload this file
3. "Snowflake Cortex LLM" and "Cortex SQL Translator" components will appear
"""

from langflow.custom import Component
from langflow.io import MessageTextInput, Output, SecretStrInput, StrInput, DropdownInput
from langflow.schema import Data


class SnowflakeCortexLLM(Component):
    """Call Snowflake Cortex LLM models via REST API."""

    display_name = "Snowflake Cortex LLM"
    description = "Call Snowflake Cortex LLM models via REST API (OpenAI-compatible)"
    icon = "snowflake"

    inputs = [
        StrInput(
            name="account_url",
            display_name="Snowflake Account URL",
            info="e.g., https://myaccount.snowflakecomputing.com",
            required=True,
        ),
        SecretStrInput(
            name="pat_token",
            display_name="PAT Token",
            info="Programmatic Access Token for Snowflake",
            required=True,
        ),
        DropdownInput(
            name="model",
            display_name="Model",
            options=[
                "claude-3-5-sonnet",
                "claude-3-5-haiku",
                "llama3.1-70b",
                "llama3.1-405b",
                "mistral-large2",
                "snowflake-arctic",
            ],
            value="claude-3-5-sonnet",
        ),
        MessageTextInput(
            name="system_prompt",
            display_name="System Prompt",
            value="You are a helpful SQL and data validation assistant.",
        ),
        MessageTextInput(
            name="user_prompt",
            display_name="User Prompt",
            required=True,
        ),
    ]

    outputs = [
        Output(display_name="Response", name="response", method="run_model"),
    ]

    def run_model(self) -> Data:
        from openai import OpenAI

        client = OpenAI(
            api_key=self.pat_token,
            base_url=f"{self.account_url.rstrip('/')}/api/v2/cortex/v1",
        )

        response = client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": self.system_prompt},
                {"role": "user", "content": self.user_prompt},
            ],
            temperature=0,
            max_tokens=4096,
        )

        result_text = response.choices[0].message.content
        return Data(value=result_text)


class CortexSQLTranslator(Component):
    """Translate SQL between dialects (Snowflake, Oracle, SQL Server) using Cortex."""

    display_name = "Cortex SQL Translator"
    description = "Translate SQL between Snowflake, Oracle, and SQL Server dialects"
    icon = "snowflake"

    inputs = [
        StrInput(
            name="account_url",
            display_name="Snowflake Account URL",
            required=True,
        ),
        SecretStrInput(
            name="pat_token",
            display_name="PAT Token",
            required=True,
        ),
        DropdownInput(
            name="source_dialect",
            display_name="Source Dialect",
            options=["Snowflake", "Oracle", "SQL Server"],
            value="Snowflake",
        ),
        DropdownInput(
            name="target_dialect",
            display_name="Target Dialect",
            options=["Snowflake", "Oracle", "SQL Server"],
            value="Oracle",
        ),
        MessageTextInput(
            name="sql_input",
            display_name="SQL to Translate",
            required=True,
        ),
    ]

    outputs = [
        Output(display_name="Translated SQL", name="translated_sql", method="translate"),
    ]

    def translate(self) -> Data:
        from openai import OpenAI

        client = OpenAI(
            api_key=self.pat_token,
            base_url=f"{self.account_url.rstrip('/')}/api/v2/cortex/v1",
        )

        system_msg = (
            "You are a SQL dialect translator. "
            "Translate the given SQL exactly, preserving logic. "
            "Handle dialect-specific functions correctly. "
            "Return ONLY the translated SQL, no explanation."
        )
        user_msg = (
            f"Translate from {self.source_dialect} to {self.target_dialect}:\n\n"
            f"{self.sql_input}"
        )

        response = client.chat.completions.create(
            model="claude-3-5-sonnet",
            messages=[
                {"role": "system", "content": system_msg},
                {"role": "user", "content": user_msg},
            ],
            temperature=0,
            max_tokens=4096,
        )

        return Data(value=response.choices[0].message.content.strip())


class CortexValidationAnalyzer(Component):
    """Analyze data validation results using Snowflake Cortex AI."""

    display_name = "Cortex Validation Analyzer"
    description = "AI-powered analysis of data validation test results"
    icon = "snowflake"

    inputs = [
        StrInput(
            name="account_url",
            display_name="Snowflake Account URL",
            required=True,
        ),
        SecretStrInput(
            name="pat_token",
            display_name="PAT Token",
            required=True,
        ),
        MessageTextInput(
            name="results_json",
            display_name="Validation Results (JSON)",
            info="JSON string of validation results to analyze",
            required=True,
        ),
    ]

    outputs = [
        Output(display_name="Analysis", name="analysis", method="analyze"),
    ]

    def analyze(self) -> Data:
        from openai import OpenAI

        client = OpenAI(
            api_key=self.pat_token,
            base_url=f"{self.account_url.rstrip('/')}/api/v2/cortex/v1",
        )

        system_msg = (
            "You are a data validation analyst. Given validation test results, provide:\n"
            "1. Summary of data quality issues\n"
            "2. Potential root causes\n"
            "3. Recommended remediation actions\n"
            "Be specific and actionable. Keep under 500 words."
        )

        response = client.chat.completions.create(
            model="claude-3-5-sonnet",
            messages=[
                {"role": "system", "content": system_msg},
                {"role": "user", "content": self.results_json},
            ],
            temperature=0,
            max_tokens=2048,
        )

        return Data(value=response.choices[0].message.content)
