from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from .config import MediaPerceptualFinderConfig, load_config, save_config
from .database import MediaPerceptualFinderDatabase
from .indexer import MediaIndexer
from .logging_setup import configure_logging, get_logger
from .search import export_search_results, find_originals, keyword_search, search_by_image


def main(argv: list[str] | None = None) -> int:
    log_path = configure_logging("cli")
    logger = get_logger("cli")
    logger.info("CLI started")
    parser = argparse.ArgumentParser(prog="media-perceptual-finder")
    parser.add_argument("--config", help="Path to config JSON.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    index_parser = subparsers.add_parser("index", help="Index configured scan roots or explicit paths.")
    index_parser.add_argument("paths", nargs="*", help="Files or folders to index.")

    search_parser = subparsers.add_parser("search-image", help="Find visually similar indexed media.")
    search_parser.add_argument("query")
    search_parser.add_argument("--keyword", default="")
    search_parser.add_argument("--limit", type=int, default=25)
    search_parser.add_argument("--csv", default="")

    originals_parser = subparsers.add_parser("find-originals", help="Recommend likely originals for a folder.")
    originals_parser.add_argument("folder")
    originals_parser.add_argument("--limit", type=int, default=5)
    originals_parser.add_argument("--csv", default="")

    export_parser = subparsers.add_parser("export-results", help="Export keyword search results to CSV.")
    export_parser.add_argument("csv_path")
    export_parser.add_argument("--keyword", default="")
    export_parser.add_argument("--type", choices=["image", "video"], action="append")

    config_parser = subparsers.add_parser("config", help="Show or update media-perceptual-finder configuration.")
    config_parser.add_argument("--add-root", action="append", default=[])
    config_parser.add_argument("--remove-root", action="append", default=[])
    config_parser.add_argument("--set-seven-zip", default="")
    config_parser.add_argument("--set-ffmpeg", default="")
    config_parser.add_argument("--set-ffprobe", default="")
    config_parser.add_argument("--set-db", default="")
    config_parser.add_argument("--set-workers", type=int, default=None, help="Index worker threads; 0 means automatic.")
    config_parser.add_argument("--show", action="store_true")

    args = parser.parse_args(argv)
    logger.info("Command: %s", args.command)
    logger.info("Log file: %s", log_path)
    config_path = Path(args.config).expanduser() if args.config else None
    config = load_config(config_path)

    if args.command == "config":
        changed = update_config_from_args(config, args)
        if changed:
            save_config(config, config_path)
            logger.info("Configuration saved")
        print(json.dumps(asdict(config), indent=2))
        return 0

    db = MediaPerceptualFinderDatabase(config.database_path)
    try:
        if args.command == "index":
            roots = args.paths or config.scan_roots
            stats = MediaIndexer(db, config, log_cli_message).index_roots(roots)
            print(f"scanned={stats.scanned} indexed={stats.indexed} skipped={stats.skipped} errors={stats.errors}")
            logger.info("Index stats: %s", stats)
            return 0
        if args.command == "search-image":
            results = search_by_image(db, args.query, keyword=args.keyword, limit=args.limit)
            logger.info("Image search returned %s results for %s", len(results), args.query)
            for result in results:
                record = result.record
                dims = f"{record.width or '?'}x{record.height or '?'}"
                print(f"{result.similarity:.3f}\t{dims}\t{record.size}\t{record.path}")
            if args.csv:
                export_search_results(args.csv, results)
                logger.info("Exported image search CSV: %s", args.csv)
            return 0
        if args.command == "find-originals":
            matches = find_originals(db, args.folder, args.limit)
            logger.info("Original finder matched %s query files in %s", len(matches), args.folder)
            flat = []
            for query, results in matches.items():
                print(query)
                for result in results:
                    flat.append(result)
                    print(f"  {result.original_score:.1f}\t{result.similarity:.3f}\t{result.record.path}")
            if args.csv:
                export_search_results(args.csv, flat)
                logger.info("Exported originals CSV: %s", args.csv)
            return 0
        if args.command == "export-results":
            records = keyword_search(db, args.keyword, media_types=args.type)
            rows = []
            for record in records:
                from .models import SearchResult

                rows.append(SearchResult(record, 0.0, 0, 0.0))
            export_search_results(args.csv_path, rows)
            print(f"exported={len(rows)}")
            logger.info("Exported keyword results CSV: %s rows=%s", args.csv_path, len(rows))
            return 0
    finally:
        db.close()
    return 1


def log_cli_message(message: str) -> None:
    print(message)
    get_logger("index").info(message)


def update_config_from_args(config: MediaPerceptualFinderConfig, args: argparse.Namespace) -> bool:
    changed = False
    for root in args.add_root:
        value = str(Path(root).expanduser())
        if value not in config.scan_roots:
            config.scan_roots.append(value)
            changed = True
    for root in args.remove_root:
        value = str(Path(root).expanduser())
        if value in config.scan_roots:
            config.scan_roots.remove(value)
            changed = True
    if args.set_seven_zip:
        config.seven_zip_path = args.set_seven_zip
        changed = True
    if args.set_ffmpeg:
        config.ffmpeg_path = args.set_ffmpeg
        changed = True
    if args.set_ffprobe:
        config.ffprobe_path = args.set_ffprobe
        changed = True
    if args.set_db:
        config.database_path = args.set_db
        changed = True
    if args.set_workers is not None:
        config.max_index_workers = max(0, args.set_workers)
        changed = True
    return changed


if __name__ == "__main__":
    raise SystemExit(main())
