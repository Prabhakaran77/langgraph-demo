"""Build or refresh the runtime FAISS knowledge-base index from the corpus.

The old version of this script indexed only ``vpn_user_guide.pdf``. The runtime
retriever therefore kept answering from the PDF even after the Markdown/HTML
resources changed. This command now indexes every document in
``corpus/manifest.yaml`` with the same embedding configuration the runtime uses
for queries, writes a corpus fingerprint beside the index, and keeps a backup of
the previous index before replacing it.

Examples:
    python build_knowledge_base.py
    python build_knowledge_base.py --check
    python build_knowledge_base.py --strategy recursive --chunk-size 1200
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from support_agent.rag.faiss_index import (
    DEFAULT_BATCH_SIZE,
    DEFAULT_EMBEDDING_MODEL,
    DEFAULT_INDEX_DIR,
    DEFAULT_MANIFEST_PATH,
    DEFAULT_STRATEGY,
    build_runtime_embeddings,
    index_freshness,
    refresh_faiss_index,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", default=DEFAULT_MANIFEST_PATH)
    parser.add_argument("--index-dir", default=DEFAULT_INDEX_DIR)
    parser.add_argument("--strategy", default=DEFAULT_STRATEGY)
    parser.add_argument("--chunk-size", type=int, default=None)
    parser.add_argument("--chunk-overlap", type=int, default=None)
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument(
        "--check",
        action="store_true",
        help="report whether the saved index matches the corpus and model",
    )
    parser.add_argument(
        "--no-backup",
        action="store_true",
        help="replace the index without keeping a timestamped backup",
    )
    parser.add_argument(
        "--no-dotenv",
        action="store_true",
        help="do not load .env (use exported environment variables only)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if not args.no_dotenv:
        load_dotenv(override=True)
    manifest = Path(args.manifest)
    index_dir = Path(args.index_dir)

    if args.check:
        model = (
            os.getenv("GEMINI_EMBEDDING_MODEL") or DEFAULT_EMBEDDING_MODEL
        ).strip()
        fresh, reason = index_freshness(
            index_dir, manifest, embedding_model=model
        )
        print(
            json.dumps(
                {
                    "fresh": fresh,
                    "reason": reason,
                    "index_dir": str(index_dir),
                    "manifest": str(manifest),
                    "embedding_model": model,
                },
                indent=2,
            )
        )
        return 0 if fresh else 1

    if args.chunk_size is not None and args.chunk_size <= 0:
        print("chunk size must be greater than 0", file=sys.stderr)
        return 2
    if (
        args.chunk_size is not None
        and args.chunk_overlap is not None
        and args.chunk_overlap >= args.chunk_size
    ):
        print("chunk overlap must be smaller than chunk size", file=sys.stderr)
        return 2

    try:
        embeddings = build_runtime_embeddings()
        report = refresh_faiss_index(
            manifest_path=manifest,
            index_dir=index_dir,
            strategy=args.strategy,
            chunk_size=args.chunk_size,
            chunk_overlap=args.chunk_overlap,
            embeddings=embeddings,
            batch_size=args.batch_size,
            backup=not args.no_backup,
        )
    except Exception as exc:  # noqa: BLE001 - CLI reports a safe failure
        message = str(exc)
        for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY"):
            value = os.getenv(name)
            if value:
                message = message.replace(value, "[redacted]")
        print(
            f"index refresh failed: {type(exc).__name__}: {message[:400]}",
            file=sys.stderr,
        )
        return 1
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
