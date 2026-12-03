"""Convenience entry point for the autonomous VPN support agent.

The implementation lives in :mod:`tech_support_agent`; this module keeps the
conventional ``python main.py`` entry point working without duplicating the
LLM/FAISS wiring.
"""

from tech_support_agent import main

if __name__ == "__main__":
    main()
