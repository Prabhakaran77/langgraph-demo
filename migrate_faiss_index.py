"""Migrate the legacy FAISS index to complete authorization metadata.

This is an offline operation: the vector index is copied byte-for-byte, the
docstore metadata is rewritten, and no embedding provider or network call is
made.

Examples:
    python migrate_faiss_index.py --manifest corpus/manifest.yaml
    python migrate_faiss_index.py --manifest corpus/manifest.yaml --apply
    python migrate_faiss_index.py --rollback faiss_index.backup-... --journal ...
    python migrate_faiss_index.py --recover faiss_index.migration-....json
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from support_agent.rag.faiss_migration import (
    MigrationError,
    migrate,
    recover_migration,
    rollback_migration,
)


def _default_report_path() -> str:
    date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return f"reports/rag/faiss_metadata_migration_{date}.json"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", default="corpus/manifest.yaml")
    parser.add_argument("--source", default="faiss_index")
    parser.add_argument("--document-id", default=None)
    parser.add_argument("--candidate", default=None)
    parser.add_argument("--backup", default=None)
    parser.add_argument("--journal", default=None)
    parser.add_argument("--report", default=None)
    parser.add_argument(
        "--embedding-model",
        default=None,
        help=(
            "optional legacy model name to record as inferred; the legacy "
            "index does not store its embedding model"
        ),
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="perform the journaled cutover after validation (default: dry run)",
    )
    parser.add_argument(
        "--rollback",
        default=None,
        metavar="BACKUP_DIR",
        help="restore a preserved backup directory",
    )
    parser.add_argument(
        "--recover",
        default=None,
        metavar="JOURNAL",
        help="recover an interrupted cutover from its journal",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.rollback:
            result = rollback_migration(
                backup_dir=args.rollback,
                target_dir=args.source,
                journal_path=args.journal,
            )
            print(json.dumps(result, indent=2))
            return 0

        if args.recover:
            result = recover_migration(args.recover)
            print(json.dumps(result, indent=2))
            return 0

        report_path = args.report or _default_report_path()
        report = migrate(
            manifest_path=args.manifest,
            source_dir=args.source,
            document_id=args.document_id,
            candidate_dir=args.candidate,
            backup_dir=args.backup,
            journal_path=args.journal,
            report_path=report_path,
            embedding_model=args.embedding_model,
            apply=args.apply,
        )
        summary = {
            "dry_run": report["dry_run"],
            "report": str(Path(report_path).resolve()),
            "source": report["source"],
            "candidate": report["candidate"],
            "metadata": {
                "coverage": report["metadata"]["coverage"],
                "tenant_id": report["metadata"]["tenant_id"],
                "acl_tags": report["metadata"]["acl_tags"],
                "tenant_id_source": report["metadata"]["tenant_id_source"],
                "acl_tags_source": report["metadata"]["acl_tags_source"],
                "section_source": report["metadata"]["section_source"],
                "embedding_model": report["metadata"]["embedding_model"],
                "embedding_model_verified": report["metadata"][
                    "embedding_model_verified"
                ],
            },
            "validation": {
                "vector_values": report["validation"]["vector_values"],
                "retrieval_parity": report["validation"]["retrieval_parity"],
                "adapter_contract": report["validation"]["adapter_contract"]["ok"],
            },
            "cutover": report["cutover"],
            "backup": report.get("backup"),
            "rollback_command": report.get("rollback_command"),
        }
        print(json.dumps(summary, indent=2))
        return 0
    except MigrationError as exc:
        print(f"migration error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(
            f"migration failed: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
