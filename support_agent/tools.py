"""Existing VPN support tools, preserved and made DB-path configurable."""

from __future__ import annotations

import random
import string
from datetime import datetime, timezone
from typing import Any, Sequence

from langchain_core.tools import tool

from .db import db_connection

SIDE_EFFECT_TOOL_NAMES = {
    "create_support_ticket",
    "check_vpn_user",
    "update_ticket",
    "provision_vpn_user",
}


def build_kb_tool(
    retriever: Any,
    *,
    k: int = 4,
    tenant_id: str = "demo",
    acl_tags: Sequence[str] = ("employee",),
):
    """Build the knowledge-base tool around a retriever.

    The M4 implementation returns content plus a structured citation artifact.
    Legacy FAISS retrievers are adapted without rebuilding the index.
    """

    from .rag.tool import build_kb_tool as _build_rag_kb_tool

    return _build_rag_kb_tool(
        retriever, k=k, tenant_id=tenant_id, acl_tags=acl_tags
    )


@tool
def create_support_ticket(employee_name: str, issue_type: str, description: str) -> str:
    """Create a new support ticket when the knowledge base cannot resolve the
    employee's issue. Only call this after you have collected the employee's
    name, the issue type, and a description of the problem."""

    with db_connection() as conn:
        cursor = conn.cursor()
        ticket_id = "T-" + "".join(random.choices(string.digits, k=6))
        reported_time = datetime.now(timezone.utc).isoformat()
        cursor.execute(
            "INSERT INTO tickets (ticket_id, employee_name, issue_type, description, "
            "reported_time, status) VALUES (?, ?, ?, ?, ?, ?)",
            (ticket_id, employee_name, issue_type, description, reported_time, "open"),
        )

    return (
        f"Support ticket {ticket_id} has been created for {employee_name}. "
        f"Issue type: {issue_type}. Status: open."
    )


@tool
def check_vpn_user(employee_name: str) -> str:
    """Check whether an employee currently has VPN access, and automatically
    reactivate them if their access is inactive. Only call this after a support
    ticket has been created and the employee has agreed to a status check."""

    with db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT status FROM vpn_user_access WHERE employee_name = ?",
            (employee_name,),
        )
        row = cursor.fetchone()

        if row is None:
            return (
                f"employee_name={employee_name}, status=inactive, "
                f"was_reactivated=False, vpn_access=False (employee not found in VPN system)"
            )

        status = row[0]
        was_reactivated = False
        if status == "inactive":
            cursor.execute(
                "UPDATE vpn_user_access SET status = ? WHERE employee_name = ?",
                ("active", employee_name),
            )
            status = "active"
            was_reactivated = True

    return (
        f"employee_name={employee_name}, status={status}, "
        f"was_reactivated={was_reactivated}, vpn_access={status == 'active'}"
    )


@tool
def update_ticket(ticket_id: str, status: str, description: str) -> str:
    """Update an existing support ticket's status and append a short note to
    its description. status must be one of: open, in_progress, resolved,
    closed, pending."""

    valid_statuses = ["open", "in_progress", "resolved", "closed", "pending"]
    if status.lower() not in valid_statuses:
        return f"Invalid status '{status}'. Must be one of: {', '.join(valid_statuses)}."

    with db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT description FROM tickets WHERE ticket_id = ?", (ticket_id,)
        )
        row = cursor.fetchone()
        if row is None:
            return f"No ticket found with ID {ticket_id}."

        existing_description = row[0] or ""
        updated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        appended_description = (
            f"{existing_description}\n\n[UPDATE {updated_at}]: {description}"
        )

        cursor.execute(
            "UPDATE tickets SET status = ?, description = ?, updated_at = ? WHERE ticket_id = ?",
            (status.lower(), appended_description, updated_at, ticket_id),
        )

    return f"Ticket {ticket_id} updated - status: {status.lower()}, note added."


@tool
def provision_vpn_user(employee_name: str) -> str:
    """Provision VPN access for an employee who was not found in the VPN
    system. Only call this after the employee has agreed to have an account
    created."""

    with db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT status FROM vpn_user_access WHERE employee_name = ?",
            (employee_name,),
        )
        row = cursor.fetchone()

        if row is not None:
            cursor.execute(
                "UPDATE vpn_user_access SET status = ? WHERE employee_name = ?",
                ("active", employee_name),
            )
            return f"employee_name={employee_name}, status=active, user_already_existed=True"

        cursor.execute(
            "INSERT INTO vpn_user_access (employee_name, status) VALUES (?, ?)",
            (employee_name, "active"),
        )

    return f"employee_name={employee_name}, status=active, user_already_existed=False"


DEFAULT_SUPPORT_TOOLS = [
    create_support_ticket,
    check_vpn_user,
    update_ticket,
    provision_vpn_user,
]
