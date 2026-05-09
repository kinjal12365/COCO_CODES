"""
LangFlow Integration (Optional Add-on)
Connects to a running LangFlow instance for AI-powered analysis flows.
Also includes a custom LangFlow component for Snowflake Cortex.
"""

import json
import requests


class LangFlowConnector:
    """Optional integration with LangFlow for AI-powered validation analysis."""

    def __init__(self, langflow_url: str = "http://localhost:7860", flow_id: str = None,
                 api_key: str = None):
        """
        Initialize LangFlow connector.

        Args:
            langflow_url: Base URL of the LangFlow instance
            flow_id: ID of the flow to run for analysis
            api_key: Optional API key for authenticated LangFlow instances
        """
        self.base_url = langflow_url.rstrip("/")
        self.flow_id = flow_id
        self.api_key = api_key

    def _headers(self) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def is_available(self) -> bool:
        """Check if LangFlow is running and reachable."""
        try:
            resp = requests.get(f"{self.base_url}/health", timeout=5)
            return resp.status_code == 200
        except Exception:
            return False

    def list_flows(self) -> list:
        """List available flows in the LangFlow instance."""
        try:
            resp = requests.get(
                f"{self.base_url}/api/v1/flows",
                headers=self._headers(),
                timeout=10,
            )
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            return [{"error": str(e)}]

    def run_analysis_flow(self, validation_results: dict, input_key: str = "input") -> dict:
        """
        Run a LangFlow flow with validation results as input.

        Args:
            validation_results: Dict containing validation test results
            input_key: The input key name expected by the flow

        Returns:
            Dict with the flow's output
        """
        if not self.flow_id:
            return {"error": "No flow_id configured"}

        payload = {
            "input_value": json.dumps(validation_results, default=str),
            "output_type": "chat",
            "input_type": "chat",
        }

        try:
            resp = requests.post(
                f"{self.base_url}/api/v1/run/{self.flow_id}",
                json=payload,
                headers=self._headers(),
                timeout=120,
            )
            resp.raise_for_status()
            return resp.json()
        except requests.exceptions.Timeout:
            return {"error": "LangFlow request timed out (120s)"}
        except requests.exceptions.ConnectionError:
            return {"error": "Cannot connect to LangFlow. Is it running?"}
        except Exception as e:
            return {"error": str(e)}

    def run_sql_generation_flow(self, description: str, dialect: str,
                                 table_info: dict) -> dict:
        """
        Run a LangFlow flow for custom SQL generation.

        Args:
            description: Natural language description of the validation
            dialect: Target SQL dialect
            table_info: Dict with table/column metadata

        Returns:
            Dict with generated SQL
        """
        if not self.flow_id:
            return {"error": "No flow_id configured"}

        input_data = {
            "task": "generate_validation_sql",
            "description": description,
            "dialect": dialect,
            "table_info": table_info,
        }

        payload = {
            "input_value": json.dumps(input_data),
            "output_type": "chat",
            "input_type": "chat",
        }

        try:
            resp = requests.post(
                f"{self.base_url}/api/v1/run/{self.flow_id}",
                json=payload,
                headers=self._headers(),
                timeout=60,
            )
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            return {"error": str(e)}


# ============================================================
# LANGFLOW CUSTOM COMPONENT (for import into LangFlow)
# Save this section as a separate file and upload to LangFlow
# ============================================================

LANGFLOW_CORTEX_COMPONENT_CODE = '''
"""
Snowflake Cortex LLM Component for LangFlow
Import this as a custom component in LangFlow to use Snowflake Cortex
as an LLM provider within your flows.

Usage:
1. In LangFlow UI, go to Components > Custom
2. Upload this file or paste the code
3. The "Snowflake Cortex LLM" component will appear in your component list
"""

from langflow.custom import Component
from langflow.io import MessageTextInput, Output, SecretStrInput, StrInput, DropdownInput
from langflow.schema import Data


class SnowflakeCortexLLM(Component):
    display_name = "Snowflake Cortex LLM"
    description = "Call Snowflake Cortex LLM models via REST API"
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


class SnowflakeCortexSQLTranslator(Component):
    display_name = "Cortex SQL Translator"
    description = "Translate SQL between dialects using Snowflake Cortex"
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
            "Return ONLY the translated SQL."
        )
        user_msg = (
            f"Translate from {self.source_dialect} to {self.target_dialect}:\\n\\n"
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
'''
