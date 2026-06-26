from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QThread, Signal, Qt
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QCheckBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPushButton,
    QProgressBar,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from media_perceptual_finder.actions import copy_records, open_containing_folder
from media_perceptual_finder.app_info import (
    APP_DISPLAY_NAME,
    APP_ID,
    APP_USER_MODEL_ID,
    ORGANIZATION_DOMAIN,
    ORGANIZATION_NAME,
)
from media_perceptual_finder.archives import ArchiveReader
from media_perceptual_finder.config import MediaPerceptualFinderConfig, load_config, save_config
from media_perceptual_finder.database import MediaPerceptualFinderDatabase
from media_perceptual_finder.indexer import MediaIndexer
from media_perceptual_finder.logging_setup import configure_logging, get_logger, source_root
from media_perceptual_finder.models import MediaRecord, SearchResult
from media_perceptual_finder.search import export_search_results, find_originals, keyword_search, search_by_image

try:
    from PySide6.QtGui import QIcon, QPixmap
except ImportError:  # pragma: no cover
    QIcon = None
    QPixmap = None

def set_windows_app_user_model_id(app_id: str) -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(str(app_id))
    except Exception:
        return


def application_icon():
    if QIcon is None:
        return None
    for path in (source_root() / "icon.ico", source_root() / "icon.png"):
        if path.is_file():
            icon = QIcon(str(path))
            if not icon.isNull():
                return icon
    return None


class IndexWorker(QThread):
    log = Signal(str)
    progress = Signal(int, int, str)
    finished_stats = Signal(str)

    def __init__(self, config: MediaPerceptualFinderConfig, roots: list[str]):
        super().__init__()
        self.config = config
        self.roots = roots

    def run(self) -> None:
        logger = get_logger("gui.index")
        logger.info("Index worker started roots=%s", self.roots)
        db = MediaPerceptualFinderDatabase(self.config.database_path)
        try:
            stats = MediaIndexer(
                db,
                self.config,
                self.log.emit,
                self.isInterruptionRequested,
                self.progress.emit,
            ).index_roots(self.roots)
            status = "Stopped" if stats.cancelled else "Finished"
            self.finished_stats.emit(
                f"{status}. Scanned {stats.scanned}; indexed {stats.indexed}; skipped {stats.skipped}; errors {stats.errors}"
            )
            logger.info("Index worker %s stats=%s", status.lower(), stats)
        except Exception:
            logger.exception("Index worker failed")
            self.finished_stats.emit("Indexing failed. See log for details.")
        finally:
            db.close()


class DropLineEdit(QLineEdit):
    dropped = Signal(str)

    def __init__(self, placeholder: str):
        super().__init__()
        self.setPlaceholderText(placeholder)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event):  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):  # noqa: N802
        urls = event.mimeData().urls()
        if urls:
            path = urls[0].toLocalFile()
            self.setText(path)
            self.dropped.emit(path)


class MediaPerceptualFinderWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.logger = get_logger("gui")
        self.config = load_config()
        self.worker: IndexWorker | None = None
        self.last_image_results: list[SearchResult] = []
        self.last_keyword_records: list[MediaRecord] = []
        self.setWindowTitle(APP_DISPLAY_NAME)
        icon = application_icon()
        if icon is not None:
            self.setWindowIcon(icon)
        self.resize(1100, 760)
        self.log_panel = QTextEdit()
        self.log_panel.setReadOnly(True)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.index_tab(), "Index")
        self.tabs.addTab(self.image_search_tab(), "Search by Image")
        self.tabs.addTab(self.originals_tab(), "Original Finder")
        self.tabs.addTab(self.keyword_tab(), "Keyword Search")
        self.tabs.addTab(self.supported_tab(), "Supported")
        self.tabs.addTab(self.settings_tab(), "Settings")
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.addWidget(self.tabs, 4)
        layout.addWidget(QLabel("Log"))
        layout.addWidget(self.log_panel, 1)
        self.setCentralWidget(root)

    def index_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        self.roots_list = QListWidget()
        self.refresh_roots()
        buttons = QHBoxLayout()
        add = QPushButton("Add Root")
        remove = QPushButton("Remove Selected")
        self.scan_button = QPushButton("Start Indexing")
        self.stop_button = QPushButton("Stop Indexing")
        self.stop_button.setEnabled(False)
        self.index_progress = QProgressBar()
        self.index_status = QLabel("Idle")
        self.index_progress.setRange(0, 1)
        self.index_progress.setValue(0)
        add.clicked.connect(self.add_root)
        remove.clicked.connect(self.remove_root)
        self.scan_button.clicked.connect(self.start_indexing)
        self.stop_button.clicked.connect(self.stop_indexing)
        buttons.addWidget(add)
        buttons.addWidget(remove)
        buttons.addWidget(self.scan_button)
        buttons.addWidget(self.stop_button)
        layout.addWidget(self.roots_list)
        layout.addLayout(buttons)
        layout.addWidget(self.index_status)
        layout.addWidget(self.index_progress)
        return widget

    def image_search_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        row = QHBoxLayout()
        self.image_query = DropLineEdit("Drop or choose a query image")
        self.image_crop_match = QCheckBox("Crop/resize")
        browse = QPushButton("Browse")
        search = QPushButton("Search")
        browse.clicked.connect(lambda: self.pick_file(self.image_query))
        search.clicked.connect(self.run_image_search)
        self.image_query.dropped.connect(lambda _path: self.run_image_search())
        row.addWidget(self.image_query)
        row.addWidget(self.image_crop_match)
        row.addWidget(browse)
        row.addWidget(search)
        self.image_results = QListWidget()
        actions = QHBoxLayout()
        open_folder = QPushButton("Open Folder")
        copy = QPushButton("Copy Selected")
        export = QPushButton("Export CSV")
        open_folder.clicked.connect(lambda: self.open_selected(self.image_results))
        copy.clicked.connect(lambda: self.copy_selected(self.image_results))
        export.clicked.connect(self.export_image_results)
        actions.addWidget(open_folder)
        actions.addWidget(copy)
        actions.addWidget(export)
        layout.addLayout(row)
        layout.addLayout(actions)
        layout.addWidget(self.image_results)
        return widget

    def keyword_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        row = QHBoxLayout()
        self.keyword_query = QLineEdit()
        self.keyword_query.setPlaceholderText("project screenshot source highres render trailer")
        search = QPushButton("Search")
        search.clicked.connect(self.run_keyword_search)
        row.addWidget(self.keyword_query)
        row.addWidget(search)
        self.keyword_results = QListWidget()
        actions = QHBoxLayout()
        open_folder = QPushButton("Open Folder")
        copy = QPushButton("Copy Selected")
        export = QPushButton("Export CSV")
        open_folder.clicked.connect(lambda: self.open_selected(self.keyword_results))
        copy.clicked.connect(lambda: self.copy_selected(self.keyword_results))
        export.clicked.connect(self.export_keyword_results)
        actions.addWidget(open_folder)
        actions.addWidget(copy)
        actions.addWidget(export)
        layout.addLayout(row)
        layout.addLayout(actions)
        layout.addWidget(self.keyword_results)
        return widget

    def originals_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        row = QHBoxLayout()
        self.originals_folder = QLineEdit()
        self.originals_folder.setPlaceholderText("Choose folder of current images")
        self.originals_crop_match = QCheckBox("Crop/resize")
        browse = QPushButton("Browse")
        run = QPushButton("Find Originals")
        browse.clicked.connect(self.pick_folder)
        run.clicked.connect(self.run_originals)
        row.addWidget(self.originals_folder)
        row.addWidget(self.originals_crop_match)
        row.addWidget(browse)
        row.addWidget(run)
        self.originals_results = QListWidget()
        layout.addLayout(row)
        layout.addWidget(self.originals_results)
        return widget

    def settings_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        self.db_path = QLineEdit(self.config.database_path)
        self.seven_zip_path = QLineEdit(self.config.seven_zip_path)
        self.ffmpeg_path = QLineEdit(self.config.ffmpeg_path)
        self.ffprobe_path = QLineEdit(self.config.ffprobe_path)
        self.max_workers = QLineEdit(str(self.config.max_index_workers))
        self.max_archive_entry_mb = QLineEdit(str(self.config.max_archive_entry_mb))
        self.max_image_megapixels = QLineEdit(str(self.config.max_image_megapixels))
        self.min_image_width = QLineEdit(str(self.config.min_image_width))
        self.min_image_height = QLineEdit(str(self.config.min_image_height))
        self.commit_interval = QLineEdit(str(self.config.commit_interval))
        self.max_feature_candidates = QLineEdit(str(self.config.max_feature_candidates))
        self.index_images = QCheckBox("Index images")
        self.index_images.setChecked(self.config.index_images)
        self.index_videos = QCheckBox("Index videos")
        self.index_videos.setChecked(self.config.index_videos)
        self.index_archives = QCheckBox("Index archives")
        self.index_archives.setChecked(self.config.index_archives)
        self.skip_common_cache_dirs = QCheckBox("Skip common cache/dev folders")
        self.skip_common_cache_dirs.setChecked(self.config.skip_common_cache_dirs)
        self.prefer_high_resolution = QCheckBox("Prefer high-resolution matches")
        self.prefer_high_resolution.setChecked(self.config.prefer_high_resolution)
        self.only_larger_originals = QCheckBox("Original Finder: only show candidates at least as large as the query")
        self.only_larger_originals.setChecked(self.config.only_larger_originals)
        self.show_result_thumbnails = QCheckBox("Show thumbnails in results")
        self.show_result_thumbnails.setChecked(self.config.show_result_thumbnails)
        save = QPushButton("Save Settings")
        save.clicked.connect(self.save_settings)
        for label, line in [
            ("Database", self.db_path),
            ("7-Zip", self.seven_zip_path),
            ("ffmpeg", self.ffmpeg_path),
            ("ffprobe", self.ffprobe_path),
            ("Index worker threads (0 = automatic)", self.max_workers),
            ("Max archive entry MB", self.max_archive_entry_mb),
            ("Max image megapixels (0 = no limit)", self.max_image_megapixels),
            ("Min image width (0 = no minimum)", self.min_image_width),
            ("Min image height (0 = no minimum)", self.min_image_height),
            ("Commit interval while indexing (0 = end only)", self.commit_interval),
            ("Max crop/resize candidates (0 = no limit)", self.max_feature_candidates),
        ]:
            layout.addWidget(QLabel(label))
            layout.addWidget(line)
        for checkbox in [
            self.index_images,
            self.index_videos,
            self.index_archives,
            self.skip_common_cache_dirs,
            self.prefer_high_resolution,
            self.only_larger_originals,
            self.show_result_thumbnails,
        ]:
            layout.addWidget(checkbox)
        layout.addWidget(save)
        layout.addStretch()
        return widget

    def supported_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        text = QTextEdit()
        text.setReadOnly(True)
        text.setPlainText(
            "\n".join(
                [
                    "Images",
                    "  - Indexes png, jpg, jpeg, webp, avif, gif, bmp, tiff, and tga.",
                    "  - Finds resized, recompressed, or format-changed whole-image matches with perceptual hashes.",
                    "  - Finds cropped or harder resized matches when Crop/resize is enabled.",
                    "",
                    "Videos",
                    "  - Indexes mp4, mov, mkv, webm, avi, wmv, flv, mpg, mpeg, and m4v.",
                    "  - Uses ffprobe metadata and an ffmpeg representative frame for visual matching.",
                    "  - Video matching is frame-based, not full multi-frame video similarity.",
                    "",
                    "Archives",
                    "  - Reads zip archives directly.",
                    "  - Reads tar, gz, bz2, xz, tgz, tbz2, and txz where Python tar support applies.",
                    "  - Reads 7z, rar, and other configured formats through 7-Zip.",
                    "  - Crop/resize matching currently applies to normal image files, not virtual archive entries.",
                    "",
                    "Search Modes",
                    "  - Fast hash search is the default for normal whole-image matching.",
                    "  - Crop/resize search uses OpenCV feature matching and is slower.",
                    "  - Combined search returns the stronger result from both methods.",
                    "  - Results promote higher-resolution candidates among similarly strong matches.",
                    "",
                    "Safety",
                    "  - Indexing stores metadata, dimensions, hashes, and checksums in SQLite.",
                    "  - Full file coverage is enabled by default.",
                    "  - Settings can opt out of videos, archives, cache/dev folders, small images, and very large image hashing.",
                    "  - Original files are not deleted or modified.",
                    "  - Copy and export actions only run when you choose them.",
                ]
            )
        )
        layout.addWidget(text)
        return widget

    def refresh_roots(self) -> None:
        if hasattr(self, "roots_list"):
            self.roots_list.clear()
            self.roots_list.addItems(self.config.scan_roots)

    def add_root(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Add scan root")
        if folder and folder not in self.config.scan_roots:
            self.config.scan_roots.append(folder)
            save_config(self.config)
            self.logger.info("Added scan root: %s", folder)
            self.refresh_roots()

    def remove_root(self) -> None:
        for item in self.roots_list.selectedItems():
            self.logger.info("Removed scan root: %s", item.text())
            self.config.scan_roots.remove(item.text())
        save_config(self.config)
        self.refresh_roots()

    def start_indexing(self) -> None:
        if self.worker and self.worker.isRunning():
            return
        self.index_progress.setRange(0, 0)
        self.index_progress.setValue(0)
        self.index_status.setText("Counting candidate files...")
        self.scan_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.logger.info("Starting indexing roots=%s", self.config.scan_roots)
        self.worker = IndexWorker(self.config, self.config.scan_roots)
        self.worker.log.connect(self.log)
        self.worker.progress.connect(self.update_index_progress)
        self.worker.finished_stats.connect(self.index_finished)
        self.worker.finished.connect(self.index_thread_finished)
        self.worker.start()

    def stop_indexing(self) -> None:
        if self.worker and self.worker.isRunning():
            self.worker.requestInterruption()
            self.stop_button.setEnabled(False)
            self.log("Stopping indexing after the current file...")
            self.logger.info("Stop indexing requested")

    def index_finished(self, message: str) -> None:
        self.index_progress.setRange(0, 1)
        self.index_progress.setValue(1)
        self.index_status.setText(message)
        self.reset_index_controls()
        self.log(message)

    def index_thread_finished(self) -> None:
        self.reset_index_controls()

    def reset_index_controls(self) -> None:
        self.scan_button.setEnabled(True)
        self.stop_button.setEnabled(False)

    def update_index_progress(self, current: int, total: int, path: str) -> None:
        if total <= 0:
            self.index_progress.setRange(0, 1)
            self.index_progress.setValue(0)
            self.index_status.setText("No candidate files found")
            return
        self.index_progress.setRange(0, total)
        self.index_progress.setValue(min(current, total))
        self.index_status.setText(f"{current}/{total}  {Path(path).name}")

    def run_image_search(self) -> None:
        path = self.image_query.text().strip()
        if not path:
            return
        self.logger.info("Image search started query=%s", path)
        db = MediaPerceptualFinderDatabase(self.config.database_path)
        try:
            match_mode = "combined" if self.image_crop_match.isChecked() else "hash"
            results = search_by_image(
                db,
                path,
                limit=100,
                match_mode=match_mode,
                prefer_high_resolution=self.config.prefer_high_resolution,
                max_feature_candidates=self.config.max_feature_candidates,
            )
            self.logger.info("Image search finished results=%s query=%s", len(results), path)
            self.last_image_results = results
            self.image_results.clear()
            for result in results:
                record = result.record
                dims = f"{record.width or '?'}x{record.height or '?'}"
                self.add_record_item(
                    self.image_results,
                    record,
                    f"{result.similarity:.3f}  {result.match_type}  {dims}  {record.size}  {record.path}",
                )
        finally:
            db.close()

    def run_keyword_search(self) -> None:
        db = MediaPerceptualFinderDatabase(self.config.database_path)
        try:
            records = keyword_search(db, self.keyword_query.text().strip())
            self.logger.info("Keyword search results=%s keyword=%s", len(records), self.keyword_query.text().strip())
            self.last_keyword_records = records
            self.keyword_results.clear()
            for record in records:
                dims = f"{record.width or '?'}x{record.height or '?'}"
                self.add_record_item(
                    self.keyword_results,
                    record,
                    f"{record.media_type}  {dims}  {record.size}  {record.path}",
                )
        finally:
            db.close()

    def run_originals(self) -> None:
        folder = self.originals_folder.text().strip()
        if not folder:
            return
        self.logger.info("Original finder started folder=%s", folder)
        db = MediaPerceptualFinderDatabase(self.config.database_path)
        try:
            match_mode = "combined" if self.originals_crop_match.isChecked() else "hash"
            matches = find_originals(
                db,
                folder,
                match_mode=match_mode,
                prefer_high_resolution=self.config.prefer_high_resolution,
                only_larger_than_query=self.config.only_larger_originals,
                max_feature_candidates=self.config.max_feature_candidates,
            )
            self.logger.info("Original finder finished query_files=%s folder=%s", len(matches), folder)
            self.originals_results.clear()
            for query, results in matches.items():
                self.originals_results.addItem(query)
                for result in results:
                    self.originals_results.addItem(
                        f"  {result.original_score:.1f}  {result.similarity:.3f}  {result.match_type}  {result.record.path}"
                    )
        finally:
            db.close()

    def pick_file(self, target: QLineEdit) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose image")
        if path:
            target.setText(path)

    def pick_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose folder")
        if path:
            self.originals_folder.setText(path)

    def save_settings(self) -> None:
        self.config.database_path = self.db_path.text().strip()
        self.config.seven_zip_path = self.seven_zip_path.text().strip()
        self.config.ffmpeg_path = self.ffmpeg_path.text().strip()
        self.config.ffprobe_path = self.ffprobe_path.text().strip()
        self.config.max_index_workers = self.read_nonnegative_int(self.max_workers, 0)
        self.config.max_archive_entry_mb = max(1, self.read_nonnegative_int(self.max_archive_entry_mb, 512))
        self.config.max_image_megapixels = self.read_nonnegative_int(self.max_image_megapixels, 0)
        self.config.min_image_width = self.read_nonnegative_int(self.min_image_width, 0)
        self.config.min_image_height = self.read_nonnegative_int(self.min_image_height, 0)
        self.config.commit_interval = self.read_nonnegative_int(self.commit_interval, 500)
        self.config.max_feature_candidates = self.read_nonnegative_int(self.max_feature_candidates, 0)
        self.config.index_images = self.index_images.isChecked()
        self.config.index_videos = self.index_videos.isChecked()
        self.config.index_archives = self.index_archives.isChecked()
        self.config.skip_common_cache_dirs = self.skip_common_cache_dirs.isChecked()
        self.config.prefer_high_resolution = self.prefer_high_resolution.isChecked()
        self.config.only_larger_originals = self.only_larger_originals.isChecked()
        self.config.show_result_thumbnails = self.show_result_thumbnails.isChecked()
        save_config(self.config)
        self.log("Settings saved")
        self.logger.info("Settings saved")

    def read_nonnegative_int(self, field: QLineEdit, default: int) -> int:
        try:
            value = max(0, int(field.text().strip() or str(default)))
        except ValueError:
            value = default
        field.setText(str(value))
        return value

    def add_record_item(self, list_widget: QListWidget, record: MediaRecord, text: str) -> None:
        item = QListWidgetItem(text)
        item.setData(Qt.ItemDataRole.UserRole, record)
        if self.config.show_result_thumbnails and QPixmap is not None and record.media_type == "image" and not record.archive_path:
            pixmap = QPixmap(record.path)
            if not pixmap.isNull():
                item.setIcon(QIcon(pixmap.scaled(96, 96, Qt.AspectRatioMode.KeepAspectRatio)))
        list_widget.addItem(item)

    def selected_records(self, list_widget: QListWidget) -> list[MediaRecord]:
        records: list[MediaRecord] = []
        for item in list_widget.selectedItems():
            record = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(record, MediaRecord):
                records.append(record)
        return records

    def open_selected(self, list_widget: QListWidget) -> None:
        records = self.selected_records(list_widget)
        if records:
            open_containing_folder(records[0])

    def copy_selected(self, list_widget: QListWidget) -> None:
        records = self.selected_records(list_widget)
        if not records:
            return
        folder = QFileDialog.getExistingDirectory(self, "Choose output folder")
        if not folder:
            return
        reader = ArchiveReader(self.config.seven_zip_path, self.config.max_archive_entry_mb * 1024 * 1024)
        log_path = copy_records(records, folder, reader)
        self.log(f"Copy log: {log_path}")
        self.logger.info("Copied selected records count=%s output=%s log=%s", len(records), folder, log_path)

    def export_image_results(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export image results", "media-perceptual-finder-results.csv", "CSV (*.csv)")
        if path:
            export_search_results(path, self.last_image_results)
            self.log(f"Exported: {path}")
            self.logger.info("Exported image results: %s rows=%s", path, len(self.last_image_results))

    def export_keyword_results(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export keyword results", "media-perceptual-finder-keyword-results.csv", "CSV (*.csv)")
        if path:
            rows = [SearchResult(record, 0.0, 0, 0.0) for record in self.last_keyword_records]
            export_search_results(path, rows)
            self.log(f"Exported: {path}")
            self.logger.info("Exported keyword results: %s rows=%s", path, len(rows))

    def log(self, message: str) -> None:
        self.log_panel.append(message)
        self.logger.info(message)


def main() -> int:
    log_path = configure_logging("gui")
    set_windows_app_user_model_id(APP_USER_MODEL_ID)
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_EnableHighDpiScaling, True)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_ID)
    app.setApplicationDisplayName(APP_DISPLAY_NAME)
    app.setOrganizationName(ORGANIZATION_NAME)
    app.setOrganizationDomain(ORGANIZATION_DOMAIN)
    icon = application_icon()
    if icon is not None:
        app.setWindowIcon(icon)
    window = MediaPerceptualFinderWindow()
    window.log(f"Log file: {log_path}")
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
