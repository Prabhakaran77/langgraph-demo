import os
from dotenv import load_dotenv
load_dotenv(override=True)

from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "support_demo.db"

# Free-tier Gemini via its OpenAI-compatible endpoint.
# Get a key (no credit card) at https://aistudio.google.com/apikey
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

# 1. Create an LLM
# Native Google integration is required: Gemini 3 sends "thought signatures"
# on tool calls, which the OpenAI-compatible layer drops.
from langchain_google_genai import ChatGoogleGenerativeAI

llm = ChatGoogleGenerativeAI(
    model="gemini-3.6-flash",
    api_key=GEMINI_API_KEY,
    thinking_level="minimal",
)

# 2. Load the knowledge base and create a retriever tool
from langchain_openai import OpenAIEmbeddings
from langchain_community.vectorstores import FAISS
from langchain_core.tools.retriever import create_retriever_tool

embeddings = OpenAIEmbeddings(
    model="gemini-embedding-2",
    base_url=GEMINI_BASE_URL,
    api_key=GEMINI_API_KEY,
    check_embedding_ctx_length=False,
    model_kwargs={"encoding_format": "float"},
)
vectorstore = FAISS.load_local(
    "faiss_index", embeddings, allow_dangerous_deserialization=True
)
retriever = vectorstore.as_retriever(search_kwargs={"k": 4})

kb_tool = create_retriever_tool(
    retriever,
    name="search_vpn_knowledge_base",
    description=(
        "Search Acme Corp's internal VPN user guide for installation steps, "
        "troubleshooting, and configuration details."
    ),
)

# 3. Create a tool to open support tickets
import sqlite3
import random
import string
from datetime import datetime, timezone
from langchain_core.tools import tool

@tool
def create_support_ticket(employee_name: str, issue_type: str, description: str) -> str:
    """Create a new support ticket when the knowledge base cannot resolve the
    employee's issue. Only call this after you have collected the employee's
    name, the issue type, and a description of the problem."""

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    ticket_id = "T-" + "".join(random.choices(string.digits, k=6))
    reported_time = datetime.now(timezone.utc).isoformat()

    cursor.execute(
        "INSERT INTO tickets (ticket_id, employee_name, issue_type, description, "
        "reported_time, status) VALUES (?, ?, ?, ?, ?, ?)",
        (ticket_id, employee_name, issue_type, description, reported_time, "open"),
    )
    conn.commit()
    conn.close()

    return (
        f"Support ticket {ticket_id} has been created for {employee_name}. "
        f"Issue type: {issue_type}. Status: open."
    )


# 4. Create a tool to check (and reactivate) VPN access
@tool
def check_vpn_user(employee_name: str) -> str:
    """Check whether an employee currently has VPN access, and automatically
    reactivate them if their access is inactive. Only call this after a support
    ticket has been created and the employee has agreed to a status check."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT status FROM vpn_user_access WHERE employee_name = ?",
        (employee_name,),
    )
    row = cursor.fetchone()

    if row is None:
        conn.close()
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
        conn.commit()
        status = "active"
        was_reactivated = True

    conn.close()
    return (
        f"employee_name={employee_name}, status={status}, "
        f"was_reactivated={was_reactivated}, vpn_access={status == 'active'}"
    )


# 5. Create a tool to update an existing ticket
@tool
def update_ticket(ticket_id: str, status: str, description: str) -> str:
    """Update an existing support ticket's status and append a short note to
    its description. status must be one of: open, in_progress, resolved,
    closed, pending."""
    valid_statuses = ["open", "in_progress", "resolved", "closed", "pending"]
    if status.lower() not in valid_statuses:
        return f"Invalid status '{status}'. Must be one of: {', '.join(valid_statuses)}."

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT description FROM tickets WHERE ticket_id = ?", (ticket_id,))
    row = cursor.fetchone()
    if row is None:
        conn.close()
        return f"No ticket found with ID {ticket_id}."

    existing_description = row[0] or ""
    updated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    appended_description = f"{existing_description}\n\n[UPDATE {updated_at}]: {description}"

    cursor.execute(
        "UPDATE tickets SET status = ?, description = ?, updated_at = ? WHERE ticket_id = ?",
        (status.lower(), appended_description, updated_at, ticket_id),
    )
    conn.commit()
    conn.close()

    return f"Ticket {ticket_id} updated - status: {status.lower()}, note added."


# 6. Create a tool to provision a new VPN user (THE ASSIGNMENT)
@tool
def provision_vpn_user(employee_name: str) -> str:
    """Provision VPN access for an employee who was not found in the VPN
    system. Only call this after the employee has agreed to have an account
    created."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT status FROM vpn_user_access WHERE employee_name = ?",
        (employee_name,),
    )
    row = cursor.fetchone()

    if row is not None:
        # Already exists somehow - just make sure they're active
        cursor.execute(
            "UPDATE vpn_user_access SET status = ? WHERE employee_name = ?",
            ("active", employee_name),
        )
        conn.commit()
        conn.close()
        return f"employee_name={employee_name}, status=active, user_already_existed=True"

    cursor.execute(
        "INSERT INTO vpn_user_access (employee_name, status) VALUES (?, ?)",
        (employee_name, "active"),
    )
    conn.commit()
    conn.close()

    return f"employee_name={employee_name}, status=active, user_already_existed=False"


# 7. Bind the tools to the LLM
tools = [kb_tool, create_support_ticket, check_vpn_user, update_ticket, provision_vpn_user]
llm_with_tools = llm.bind_tools(tools)

# 8. Define the Graph State
from langgraph.graph import MessagesState

# 9. Create Graph Nodes
from langchain_core.messages import SystemMessage

SYSTEM_PROMPT = """You are a helpful IT support assistant for Acme Corp. \
You assist employees with VPN-related issues.

Follow this process in order:
1. Always search the VPN knowledge base first for setup, troubleshooting, or \
configuration questions.
2. If the knowledge base cannot resolve the issue, collect the employee's  \
name, issue type, and a description, then create a support ticket. Never \
create ticket without asking the employee name first. Never invent, guess, \
or use a placeholder (such as "employee", "user", or "customer") for the \
employee's name — if you don't know it, ask them for it \
directly before calling create_support_ticket.
3. Immediately after creating a ticket, ask the employee if they'd like you to \
check their VPN account status to help resolve things faster.
4. If they agree, call check_vpn_user with their employee name, then respond \
based on the result:
   - status=active, was_reactivated=False: tell them their access is already \
active and ask them to try connecting again.
   - status=active, was_reactivated=True: tell them their account was inactive \
and you've reactivated it, and ask them to try connecting again.
   - status=inactive, was_reactivated=False: this means they are not in the \
VPN system at all. Ask: "I don't see you in the VPN system - would you like \
me to create a VPN account for you?"
5. If they agree to account creation, call provision_vpn_user with their \
employee name. Tell them their account has been created and ask them to try \
connecting.
   If they decline account creation, let them know you'll escalate this to \
the IT team, and call update_ticket to keep the ticket open with a note \
explaining this.
6. After telling them to try again (whether from reactivation or new \
provisioning), wait for their response:
   - If they say it's fixed, call update_ticket to close the ticket with a \
short note.
   - If they say it's still not working, call update_ticket to keep the \
ticket open with a short note.
7. If they decline the initial status check in step 3, let them know you'll \
leave the ticket open for the IT team.

Never call update_ticket in the same turn as check_vpn_user or \
provision_vpn_user. Always wait for the employee to confirm whether the \
issue is fixed after asking them to try again, and only then call \
update_ticket based on what they say.

Whenever a tool returns information such as a ticket ID or a status, you \
must repeat that exact value back to the user word-for-word in your reply. \
Never paraphrase away specific details like ticket IDs, statuses, or \
employee names.

Always be polite, concise, and stay focused on VPN-related topics only."""


def chatbot(state: MessagesState):
    messages = [SystemMessage(content=SYSTEM_PROMPT)] + state["messages"]
    response = llm_with_tools.invoke(messages)
    return {"messages": [response]}


# 10. Connect everything into a Graph
from langgraph.graph import StateGraph, START, END
from langgraph.prebuilt import ToolNode, tools_condition

graph_builder = StateGraph(MessagesState)
graph_builder.add_node("chatbot", chatbot)
graph_builder.add_node("tools", ToolNode(tools=tools))
graph_builder.add_edge(START, "chatbot")
graph_builder.add_conditional_edges("chatbot", tools_condition)
graph_builder.add_edge("tools", "chatbot")
agent = graph_builder.compile()

if __name__ == "__main__":
    print("Agent ready. Type 'quit' to exit.\n")
    conversation = []
    while True:
        user_input = input("You: ")
        if user_input.lower() in ("quit", "exit"):
            break
        conversation.append({"role": "user", "content": user_input})
        result = agent.invoke({"messages": conversation})
        conversation = result["messages"]
        print("Agent:", conversation[-1].text, "\n")
