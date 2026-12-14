"""Opt-in live Gemini/FAISS integration checks.

These make real API calls and are skipped unless ``RUN_LIVE_TESTS=1`` is set
and a ``GEMINI_API_KEY`` is available. The normal suite stays deterministic.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from dotenv import load_dotenv
from langchain_core.messages import HumanMessage

# Load the local .env so the opt-in live checks can see GEMINI_API_KEY.
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("RUN_LIVE_TESTS") != "1" or not os.getenv("GEMINI_API_KEY"),
        reason="set RUN_LIVE_TESTS=1 and GEMINI_API_KEY to run live checks",
    ),
]


def test_live_gemini_chat_and_faiss_retrieval():
    import tech_support_agent as app

    response = app.llm.invoke("Reply with the single word OK.")
    text = getattr(response, "content", "")
    assert "OK" in str(text)

    documents = app.vectorstore.similarity_search(
        "How do I install the VPN client on Windows?", k=1
    )
    assert documents
    assert documents[0].page_content.strip()


def test_live_end_to_end_graph_uses_retrieval_and_judge():
    import tech_support_agent as app

    result = app.agent.invoke(
        {
            "messages": [
                HumanMessage(content="How do I install the VPN client on Windows?")
            ]
        },
        config=app.run_config(run_name="live-integration-test"),
    )

    assert result["execution_status"] == "completed"
    assert result["evaluation"]["verification_status"] == "verified"
    assert result["evaluation"]["passed"] is True
    assert any(
        record.get("tool") == "search_vpn_knowledge_base"
        and record.get("success")
        for record in result.get("tool_results", [])
    )
    assert result["final_response"].strip()
