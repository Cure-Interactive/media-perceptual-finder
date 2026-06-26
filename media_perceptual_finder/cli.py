from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from .config import MediaPerceptualFinderConfig, load_config, save_config
from .database import MediaPerceptualFinderDatabase
from .indexer import MediaIndexer
from .logging_setup import configure_logging, get_logger
from .search import MATCH_MODES, export_search_results, find_originals, keyword_search, search_by_image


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
    search_parser.add_argument(
        "--match-mode",
        choices=sorted(MATCH_MODES),
        default="hash",
        help="hash is fastest; features/crop can find resized or cropped images; combined uses both.",
    )
    search_parser.add_argument("--min-feature-similarity", type=float, default=0.20)
    search_parser.add_argument("--csv", default="")

    originals_parser = subparsers.add_parser("find-originals", help="Recommend likely originals for a folder.")
    originals_parser.add_argument("folder")
    originals_parser.add_argument("--limit", type=int, default=5)
    originals_parser.add_argument(
        "--match-mode",
        choices=sorted(MATCH_MODES),
        default="hash",
        help="hash is fastest; features/crop can find resized or cropped images; combined uses both.",
    )
    originals_parser.add_argument("--min-feature-similarity", type=float, default=0.20)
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
    config_parser.add_argument("--set-max-archive-entry-mb", type=int, default=None)
    config_parser.add_argument("--set-max-image-megapixels", type=int, default=None, help="0 disables the limit.")
    config_parser.add_argument("--set-min-image-width", type=int, default=None, help="0 disables the minimum.")
    config_parser.add_argument("--set-min-image-height", type=int, default=None, help="0 disables the minimum.")
    config_parser.add_argument("--set-commit-interval", type=int, default=None, help="0 commits only at the end.")
    config_parser.add_argument("--set-max-feature-candidates", type=int, default=None, help="0 disables the limit.")
    config_parser.add_argument("--index-images", action=argparse.BooleanOptionalAction, default=None)
    config_parser.add_argument("--index-videos", action=argparse.BooleanOptionalAction, default=None)
    config_parser.add_argument("--index-archives", action=argparse.BooleanOptionalAction, default=None)
    config_parser.add_argument("--skip-common-cache-dirs", action=argparse.BooleanOptionalAction, default=None)
    config_parser.add_argument("--prefer-high-resolution", action=argparse.BooleanOptionalAction, default=None)
    config_parser.add_argument("--only-larger-originals", action=argparse.BooleanOptionalAction, default=None)
    config_parser.add_argument("--show-result-thumbnails", action=argparse.BooleanOptionalAction, default=None)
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
            results = search_by_image(
                db,
                args.query,
                keyword=args.keyword,
                limit=args.limit,
                match_mode=args.match_mode,
                min_feature_similarity=args.min_feature_similarity,
                prefer_high_resolution=config.prefer_high_resolution,
                max_feature_candidates=config.max_feature_candidates,
            )
            logger.info("Image search returned %s results for %s", len(results), args.query)
            for result in results:
                record = result.record
                dims = f"{record.width or '?'}x{record.height or '?'}"
                print(f"{result.similarity:.3f}\t{result.match_type}\t{dims}\t{record.size}\t{record.path}")
            if args.csv:
                export_search_results(args.csv, results)
                logger.info("Exported image search CSV: %s", args.csv)
            return 0
        if args.command == "find-originals":
            matches = find_originals(
                db,
                args.folder,
                args.limit,
                match_mode=args.match_mode,
                min_feature_similarity=args.min_feature_similarity,
                prefer_high_resolution=config.prefer_high_resolution,
                only_larger_than_query=config.only_larger_originals,
                max_feature_candidates=config.max_feature_candidates,
            )
            logger.info("Original finder matched %s query files in %s", len(matches), args.folder)
            flat = []
            for query, results in matches.items():
                print(query)
                for result in results:
                    flat.append(result)
                    print(f"  {result.original_score:.1f}\t{result.similarity:.3f}\t{result.match_type}\t{result.record.path}")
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
    if args.set_max_archive_entry_mb is not None:
        config.max_archive_entry_mb = max(1, args.set_max_archive_entry_mb)
        changed = True
    if args.set_max_image_megapixels is not None:
        config.max_image_megapixels = max(0, args.set_max_image_megapixels)
        changed = True
    if args.set_min_image_width is not None:
        config.min_image_width = max(0, args.set_min_image_width)
        changed = True
    if args.set_min_image_height is not None:
        config.min_image_height = max(0, args.set_min_image_height)
        changed = True
    if args.set_commit_interval is not None:
        config.commit_interval = max(0, args.set_commit_interval)
        changed = True
    if args.set_max_feature_candidates is not None:
        config.max_feature_candidates = max(0, args.set_max_feature_candidates)
        changed = True
    for attr in [
        "index_images",
        "index_videos",
        "index_archives",
        "skip_common_cache_dirs",
        "prefer_high_resolution",
        "only_larger_originals",
        "show_result_thumbnails",
    ]:
        value = getattr(args, attr)
        if value is not None:
            setattr(config, attr, bool(value))
            changed = True
    return changed


if __name__ == "__main__":
    raise SystemExit(main())
