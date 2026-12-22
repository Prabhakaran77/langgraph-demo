"""Ingest the M4 corpus into PostgreSQL + pgvector.

Examples:
    python ingest_corpus.py --dry-run
    python ingest_corpus.py --embedding-provider fake
    python ingest_corpus.py --embedding-provider ollama
    python ingest_corpus.py --stats
    python ingest_corpus.py --allow-live   # only after keys are rotated

The CLI does not read ``.env`` unless ``--load-dotenv`` is passed. This keeps
offline work explicit and prevents accidental use of an unrotated key.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from support_agent.rag.embeddings import build_embedding_provider
from support_agent.rag.ingest import ingest_manifest
from support_agent.rag.settings import ConfigurationError, RagSettings
from support_agent.rag.store import PgVectorStore


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--manifest", default="corpus/manifest.yaml", help="corpus manifest path"
    )
    parser.add_argument(
        "--strategy",
        default=None,
        choices=["fixed", "recursive", "heading", "sentence", "semantic"],
    )
    parser.add_argument("--schema", default=None)
    parser.add_argument("--dimension", type=int, default=None)
    parser.add_argument(
        "--embedding-provider",
        choices=["fake", "gemini", "ollama"],
        default=None,
    )
    parser.add_argument(
        "--allow-live",
        action="store_true",
        help="permit live provider calls; requires rotated keys",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--stats", action="store_true")
    parser.add_argument("--load-dotenv", action="store_true")
    parser.add_argument("--report-dir", default="reports/ingestion")
    return parser


def _settings(args: argparse.Namespace) -> RagSettings:
    if args.load_dotenv:
        from dotenv import load_dotenv

        load_dotenv(override=False)
    environ = dict(os.environ)
    if args.dry_run:
        # A dry run never touches PostgreSQL or an embedding provider, even if
        # the shell or .env selects pgvector without a reachable database.
        environ["RETRIEVAL_BACKEND"] = "faiss"
        environ["DATABASE_URL"] = ""
    if args.embedding_provider:
        # Set the provider before parsing so its default model and dimension
        # (for example Ollama nomic-embed-text at 768) are applied.
        environ["EMBEDDING_PROVIDER"] = args.embedding_provider
    settings = RagSettings.from_env(environ)
    changes = {}
    if args.schema:
        changes["schema"] = args.schema
    if args.dimension:
        changes["embedding_dim"] = args.dimension
    if args.strategy:
        changes["strategy"] = args.strategy
    if args.allow_live:
        changes["allow_live_calls"] = True
    if changes:
        settings = settings.with_overrides(**changes)
    return settings


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        settings = _settings(args)
    except ConfigurationError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 2

    if args.dry_run:
        # Offline inspection must work without a database or an embedding key.
        report = ingest_manifest(
            args.manifest,
            store=None,
            embedder=None,
            strategy=settings.strategy,
            dry_run=True,
            report_dir=args.report_dir,
        )
        print(json.dumps(report, indent=2))
        return 0

    if not settings.database_url:
        print(
            "configuration error: DATABASE_URL is required for pgvector; "
            "export it or pass --load-dotenv",
            file=sys.stderr,
        )
        return 2

    store = PgVectorStore(
        settings.database_url,
        schema=settings.schema,
        dimension=settings.embedding_dim,
    )
    if args.stats:
        try:
            print(json.dumps(store.stats(), indent=2))
            return 0
        except Exception as exc:
            print(f"stats failed: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 1

    try:
        store.migrate()
    except Exception as exc:
        print(f"migration failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    try:
        embedder = build_embedding_provider(settings)
    except Exception as exc:
        print(f"embedding provider blocked: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    try:
        report = ingest_manifest(
            args.manifest,
            store=store,
            embedder=embedder,
            strategy=settings.strategy,
            dry_run=False,
            report_dir=args.report_dir,
        )
    except Exception as exc:  # noqa: BLE001 - report provider/store failures
        print(f"ingestion failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(
        json.dumps(
            {
                "run_id": report["run_id"],
                "status": report["status"],
                "documents": report["document_count"],
                "chunks": report["chunk_count"],
                "embedding_tokens": report["embedding_tokens"],
                "errors": len(report["errors"]),
            },
            indent=2,
        )
    )
    return 0 if report["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
