import sys
import os
import json
import hashlib
import shutil
import requests
import re
import urllib.parse
import webbrowser
import platform
import subprocess

try:
    from send2trash import send2trash
except ImportError:
    send2trash = None

from PyQt6.QtCore import Qt, QThread, pyqtSignal, QSize, QTimer, QFileSystemWatcher
from PyQt6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QFileDialog, QTabWidget, QLabel,
    QFrame, QLineEdit, QSplitter, QCheckBox,
    QGraphicsOpacityEffect, QListWidget, QListWidgetItem,
    QComboBox, QMenu, QInputDialog, QMessageBox, QStackedWidget,
    QAbstractItemView, QListView
)
from PyQt6.QtGui import QPixmap, QShortcut, QKeySequence

# ==========================================
# CONFIGURATION
# ==========================================
TMDB_API_KEY = os.getenv("TMDB_API_KEY", "d20523bc6225b384b83b6b391033081f")
OMDB_API_KEY = os.getenv("OMDB_API_KEY", "YOUR_OMDB_KEY_HERE")

DATA_FILE = "localflix_data.json"
CACHE_DIR = "poster_cache"

GENRE_MAP = {
    28: "Action", 12: "Adventure", 16: "Animation", 35: "Comedy", 80: "Crime",
    99: "Documentary", 18: "Drama", 10751: "Family", 14: "Fantasy", 36: "History",
    27: "Horror", 10402: "Music", 9648: "Mystery", 10749: "Romance", 878: "Sci-Fi",
    10770: "TV Movie", 53: "Thriller", 10752: "War", 37: "Western",
    10759: "Action & Adventure", 10762: "Kids", 10763: "News", 10764: "Reality",
    10765: "Sci-Fi & Fantasy", 10766: "Soap", 10767: "Talk", 10768: "War & Politics"
}

RELEASE_NOISE_RE = re.compile(
    r'\b(1080p|720p|2160p|4k|bluray|blu-ray|brrip|webrip|web-dl|hdrip|dvdrip|'
    r'x264|x265|hevc|aac|dts|remux|extended|directors cut|unrated|proper|repack)\b.*',
    re.IGNORECASE
)


def open_path_native(path):
    if not os.path.exists(path):
        return
    if platform.system() == "Windows":
        os.startfile(path)
    elif platform.system() == "Darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def clean_folder_query(raw_name):
    """Extract (clean_title, year_str) from typical local folder naming styles."""
    year_match = re.search(r'[\(\[\.\s]((?:19|20)\d{2})[\)\]\.\s]?', raw_name)
    year = year_match.group(1) if year_match else ""
    cleaned = re.sub(r'[\(\[\.\s](?:19|20)\d{2}[\)\]\.\s]?.*', '', raw_name)
    cleaned = RELEASE_NOISE_RE.sub('', cleaned)
    cleaned = re.sub(r'[._]+', ' ', cleaned).strip(" -_")
    if not cleaned:
        cleaned = re.sub(r'\(\d{4}\)', '', raw_name).strip()
    return cleaned, year


# ==========================================
# THREADS
# ==========================================
class LoaderThread(QThread):
    finished = pyqtSignal(str, dict, str)

    def __init__(self, query, path_key, manual_id=None):
        super().__init__()
        self.query = query
        self.path_key = path_key
        self.manual_id = manual_id

    def run(self):
        os.makedirs(CACHE_DIR, exist_ok=True)
        session = requests.Session()
        details = {}
        metadata = {}
        cache_path = ""

        try:
            if self.manual_id:
                url = (
                    f"https://api.themoviedb.org/3/find/{self.manual_id}"
                    f"?api_key={TMDB_API_KEY}&external_source=imdb_id"
                )
                res = session.get(url, timeout=8).json()
                for media_type in ('movie_results', 'tv_results'):
                    if res.get(media_type):
                        details = res[media_type][0]
                        details['media_type'] = media_type.split('_')[0]
                        break
            else:
                clean_name, year = clean_folder_query(self.query)
                encoded = urllib.parse.quote(clean_name)
                url = f"https://api.themoviedb.org/3/search/multi?api_key={TMDB_API_KEY}&query={encoded}"
                if year:
                    url += f"&year={year}"
                res = session.get(url, timeout=8).json()
                results = [r for r in res.get('results', []) if r.get('media_type') in ('movie', 'tv')]

                # Fallback: retry without year constraint if filtered search returned nothing
                if not results and year:
                    fallback_url = f"https://api.themoviedb.org/3/search/multi?api_key={TMDB_API_KEY}&query={encoded}"
                    res = session.get(fallback_url, timeout=8).json()
                    results = [r for r in res.get('results', []) if r.get('media_type') in ('movie', 'tv')]

                if results:
                    details = results[0]

            if details:
                item_type = details.get('media_type', 'movie')
                item_id = details.get('id')

                det_url = (
                    f"https://api.themoviedb.org/3/{item_type}/{item_id}"
                    f"?api_key={TMDB_API_KEY}&append_to_response=videos,external_ids,credits"
                )
                det_res = session.get(det_url, timeout=8).json()
                details.update(det_res)

                p_path = details.get('poster_path')
                videos = details.get('videos', {}).get('results', [])
                trailer_url = ""
                for v in videos:
                    if v.get('type') == 'Trailer' and v.get('site') == 'YouTube':
                        trailer_url = f"https://www.youtube.com/watch?v={v.get('key')}"
                        break

                credits = details.get('credits', {})
                cast_names = [m.get('name', '') for m in credits.get('cast', [])[:10] if m.get('name')]
                crew_names = [
                    m.get('name', '') for m in credits.get('crew', [])
                    if m.get('job') in ('Director', 'Producer') and m.get('name')
                ]
                people = list(dict.fromkeys(cast_names + crew_names))

                imdb_id = details.get('external_ids', {}).get('imdb_id') or details.get('imdb_id', '')
                imdb_rating = float(details.get('vote_average') or 0.0)
                rt_rating = 0

                if imdb_id and OMDB_API_KEY and OMDB_API_KEY != "YOUR_OMDB_KEY_HERE":
                    try:
                        omdb_url = f"https://www.omdbapi.com/?i={imdb_id}&apikey={OMDB_API_KEY}"
                        omdb_data = session.get(omdb_url, timeout=5).json()
                        raw_imdb = omdb_data.get('imdbRating')
                        if raw_imdb and raw_imdb != "N/A":
                            imdb_rating = float(raw_imdb)
                        for r in omdb_data.get('Ratings', []):
                            if r.get('Source') == 'Rotten Tomatoes':
                                rt_val = r.get('Value', '').replace('%', '').strip()
                                if rt_val.isdigit():
                                    rt_rating = int(rt_val)
                    except Exception:
                        pass

                g_ids = details.get('genre_ids', [])
                if not g_ids and 'genres' in details:
                    g_ids = [g['id'] for g in details['genres']]

                genres = [GENRE_MAP[gid] for gid in g_ids if gid in GENRE_MAP]
                release_date = details.get('release_date') or details.get('first_air_date') or ""
                year_str = release_date[:4] if len(release_date) >= 4 else "Unknown"

                runtime = details.get('runtime')
                if not runtime:
                    ep_times = details.get('episode_run_time') or []
                    runtime = ep_times[0] if ep_times else 0

                metadata = {
                    "rating": float(details.get('vote_average') or 0.0),
                    "imdb_rating": imdb_rating,
                    "rt_rating": rt_rating,
                    "overview": details.get('overview') or "No overview descriptions found.",
                    "runtime": int(runtime or 0),
                    "genres": genres if genres else ["Unknown"],
                    "language": (details.get('original_language') or 'en').upper(),
                    "year": year_str,
                    "trailer_url": trailer_url,
                    "poster_path": p_path,
                    "people": people
                }

                if p_path:
                    safe_name = "".join(c for c in self.query if c.isalnum()).lower()[:40]
                    path_hash = hashlib.md5(self.path_key.encode("utf-8")).hexdigest()[:8]
                    cache_path = os.path.join(CACHE_DIR, f"{safe_name}_{path_hash}.jpg")
                    if not os.path.exists(cache_path) or os.path.getsize(cache_path) == 0:
                        img_resp = session.get(f"https://image.tmdb.org/t/p/w300{p_path}", timeout=10)
                        if img_resp.status_code == 200 and img_resp.content:
                            tmp_img = f"{cache_path}.tmp"
                            with open(tmp_img, "wb") as f:
                                f.write(img_resp.content)
                            os.replace(tmp_img, cache_path)
                    if os.path.exists(cache_path):
                        metadata["local_poster"] = cache_path

        except Exception as e:
            print(f"Error fetching {self.query}: {e}")
        finally:
            session.close()

        final_img = cache_path if (cache_path and os.path.exists(cache_path)) else ""
        self.finished.emit(final_img, metadata, self.path_key)


# ==========================================
# WIDGETS
# ==========================================
class PlaylistFolderWidget(QFrame):
    clicked = pyqtSignal(str)
    deleteRequested = pyqtSignal(str)

    def __init__(self, name, count):
        super().__init__()
        self.name = name
        self.count = count
        self.setObjectName("playlistCard")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setProperty("hovered", False)
        self.setFixedSize(165, 220)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(f"{self.name} — {self.count} item(s)\nClick to open, right-click to delete")
        self.setStyleSheet("""
            QFrame#playlistCard { background: #1c1c1c; border-radius: 12px; border: 1px solid #333; }
            QFrame#playlistCard:hover, QFrame#playlistCard[hovered="true"] {
                border: 2px solid #e50914;
                background: #282828;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 15, 10, 15)

        icon_label = QLabel("🎬")
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label.setStyleSheet("font-size: 50px; border: none; background: transparent;")

        self.title_label = QLabel(self.name)
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_label.setWordWrap(True)
        self.title_label.setStyleSheet("font-size: 14px; font-weight: bold; color: #fff; border: none; background: transparent;")

        self.count_label = QLabel(f"{self.count} Items")
        self.count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.count_label.setStyleSheet("font-size: 11px; color: #e50914; font-weight: bold; border: none; background: transparent;")

        layout.addWidget(icon_label)
        layout.addWidget(self.title_label)
        layout.addWidget(self.count_label)

    def enterEvent(self, event):
        self.setProperty("hovered", True)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.setProperty("hovered", False)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()
        super().leaveEvent(event)

    def sizeHint(self):
        return self.size()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.name)

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu { background: #222; color: #fff; border: 1px solid #444; } "
            "QMenu::item:selected { background: #e50914; }"
        )
        act_del = menu.addAction("Delete Playlist")
        action = menu.exec(event.globalPos())
        if action == act_del:
            self.deleteRequested.emit(self.name)


class StableListWidgetItem(QListWidgetItem):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._title = ""
        self._date = 0.0
        self._imdb = 0.0
        self._rt = 0
        self._sort_mode = 1
        self._sort_descending = True

    def setMediaData(self, title, date, imdb, rt):
        self._title = title.lower()
        self._date = date
        self._imdb = imdb
        self._rt = rt

    def setSortSettings(self, mode, descending):
        self._sort_mode = mode
        self._sort_descending = descending

    def __lt__(self, other):
        if self._sort_mode == 0:
            a, b = self._title, other._title
        elif self._sort_mode == 1:
            a, b = self._date, other._date
        elif self._sort_mode == 2:
            a, b = self._imdb, other._imdb
        else:
            a, b = self._rt, other._rt

        if a == b:
            return self._title < other._title
        return (a > b) if self._sort_descending else (a < b)


class MediaWidget(QFrame):
    clicked = pyqtSignal(object)
    dataLoaded = pyqtSignal(object)
    watchedChanged = pyqtSignal()
    requestDelete = pyqtSignal(object)
    requestAddToCollection = pyqtSignal(object)
    requestRemoveFromCollection = pyqtSignal(object, str)
    requestBulkDelete = pyqtSignal(list)
    requestBulkAddToCollection = pyqtSignal(list)
    requestBulkRemoveFromCollection = pyqtSignal(list, str)

    def __init__(self, name, path, is_watched=False, cached_data=None, cat="movies", current_playlist=""):
        super().__init__()
        self.name = name
        self.path = path
        self.cat = cat
        self.current_playlist = current_playlist
        self.has_metadata = False
        self.sync_attempted = False
        self.view_mode = 0
        self.list_item = None
        self.owner_list = None
        self.current_pixmap_path = ""
        self.poster_path_remote = ""

        self.rating = 0.0
        self.imdb_rating = 0.0
        self.rt_rating = 0
        self.overview = "No description available."
        self.genres = []
        self.language = "N/A"
        self.year = "N/A"
        self.runtime = 0
        self.trailer_url = ""
        self.people = []

        try:
            if os.path.exists(path):
                self.date_modified = max(os.path.getctime(path), os.path.getmtime(path))
            else:
                self.date_modified = 0.0
        except Exception:
            self.date_modified = 0.0

        self.init_ui(is_watched)

        if cached_data:
            self.apply_cached_data(cached_data)
        else:
            self.img_label.setText("Not Loaded")

    def init_ui(self, is_watched):
        self.setObjectName("mediaCard")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setProperty("selected", False)
        self.setProperty("hovered", False)

        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(6, 6, 6, 6)
        self.layout.setSpacing(6)

        self.setFixedSize(165, 280)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(self.name)
        self.setStyleSheet("""
            QFrame#mediaCard {
                background: #181818;
                border-radius: 8px;
                border: 2px solid #282828;
            }
            QFrame#mediaCard:hover, QFrame#mediaCard[hovered="true"] {
                border: 2px solid #e50914;
                background: #282828;
            }
            QFrame#mediaCard[selected="true"] {
                border: 2px solid #46d369;
                background: #1c2b21;
            }
            QFrame#mediaCard[selected="true"][hovered="true"] {
                border: 2px solid #72f592;
                background: #233829;
            }
        """)

        self.img_container = QWidget()
        self.img_container.setFixedSize(149, 208)
        self.img_container.setStyleSheet("background: transparent;")

        self.img_label = QLabel(self.img_container)
        self.img_label.setFixedSize(149, 208)
        self.img_label.setStyleSheet("background: #2a2a2a; border-radius: 6px; color: #999; font-size: 11px;")
        self.img_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # Dim only the poster image when watched so card borders/hover stay crisp
        self.img_opacity = QGraphicsOpacityEffect(self.img_label)
        self.img_label.setGraphicsEffect(self.img_opacity)

        self.check = QCheckBox(self.img_container)
        self.check.setChecked(is_watched)
        self.check.move(121, 8)
        self.check.setStyleSheet("""
            QCheckBox::indicator {
                width: 20px; height: 20px;
                background: rgba(0,0,0,0.75);
                border: 1px solid #666;
                border-radius: 4px;
            }
            QCheckBox::indicator:hover { border: 1px solid #e50914; }
            QCheckBox::indicator:checked { background: #e50914; border: 1px solid #e50914; }
        """)
        self.check.stateChanged.connect(lambda: self.watchedChanged.emit())

        self.title_label = QLabel(self.name)
        self.title_label.setWordWrap(True)
        self.title_label.setStyleSheet("font-size: 11px; font-weight: bold; color: #fff; background: transparent;")
        self.title_label.setFixedHeight(28)

        self.rating_label = QLabel("...")
        self.rating_label.setStyleSheet("color: #e50914; font-size: 10px; font-weight: bold; background: transparent;")

        self.layout.addWidget(self.img_container)
        self.layout.addWidget(self.title_label)
        self.layout.addWidget(self.rating_label)

        self.update_visuals(is_watched)

    def enterEvent(self, event):
        self.setProperty("hovered", True)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.setProperty("hovered", False)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()
        super().leaveEvent(event)

    def needs_sync(self):
        if not self.has_metadata:
            return True
        if self.poster_path_remote and (not self.current_pixmap_path or not os.path.exists(self.current_pixmap_path)):
            return True
        return False

    def set_view_mode(self, mode):
        self.view_mode = mode
        if mode == 0:
            self.setFixedSize(165, 280)
            self.layout.setDirection(QVBoxLayout.Direction.TopToBottom)
            self.img_container.show()
            self.img_container.setFixedSize(149, 208)
            self.img_label.setFixedSize(149, 208)
            self.check.move(121, 8)
            self.title_label.show()
            self.rating_label.show()
        elif mode == 1:
            self.setFixedSize(500, 100)
            self.layout.setDirection(QHBoxLayout.Direction.LeftToRight)
            self.img_container.show()
            self.img_container.setFixedSize(60, 85)
            self.img_label.setFixedSize(60, 85)
            self.check.move(35, 5)
            self.title_label.show()
            self.rating_label.show()
        else:
            self.setFixedSize(500, 45)
            self.layout.setDirection(QHBoxLayout.Direction.LeftToRight)
            self.img_container.hide()
            self.title_label.show()
            self.rating_label.show()

        if mode != 2 and self.current_pixmap_path and os.path.exists(self.current_pixmap_path):
            pix = QPixmap(self.current_pixmap_path).scaled(
                self.img_label.width(), self.img_label.height(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation
            )
            self.img_label.setPixmap(pix)

    def sizeHint(self):
        return self.size()

    def set_selected_visual(self, selected):
        if self.property("selected") != selected:
            self.setProperty("selected", selected)
            self.style().unpolish(self)
            self.style().polish(self)
            self.update()

    def get_selected_widgets(self):
        if not self.owner_list:
            return [self]
        widgets = [self.owner_list.itemWidget(it) for it in self.owner_list.selectedItems()]
        widgets = [w for w in widgets if w is not None]
        return widgets if widgets else [self]

    def trigger_sync(self, manual_id=None):
        self.img_label.setPixmap(QPixmap())
        self.img_label.setText("Syncing...")
        self.thr = LoaderThread(self.name, self.path, manual_id)
        self.thr.finished.connect(self.apply_data)
        self.thr.start()

    def update_visuals(self, watched):
        self.img_opacity.setOpacity(0.45 if watched else 1.0)
        self.title_label.setStyleSheet(
            f"font-size: 11px; font-weight: bold; color: {'#888' if watched else '#fff'}; background: transparent;"
        )

    def apply_cached_data(self, metadata):
        self._populate_fields(metadata.get("local_poster", ""), metadata)

    def apply_data(self, img_path, metadata, path_key):
        self.sync_attempted = True
        if metadata:
            self._populate_fields(img_path, metadata)
        else:
            if not self.has_metadata:
                self.img_label.setText("Not Found")
        # Always emit so batch sync queue advances and never deadlocks
        self.dataLoaded.emit((self, metadata or {}, path_key))

    def _populate_fields(self, img_path, metadata):
        self.has_metadata = True
        self.current_pixmap_path = img_path or ""
        self.poster_path_remote = metadata.get("poster_path") or ""

        if img_path and os.path.exists(img_path):
            pixmap = QPixmap(img_path).scaled(
                self.img_label.width(), self.img_label.height(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation
            )
            self.img_label.setPixmap(pixmap)
            self.img_label.setText("")
        else:
            self.img_label.setPixmap(QPixmap())
            self.img_label.setText("No Poster")

        self.rating = float(metadata.get('rating') or 0.0)
        self.imdb_rating = float(metadata.get('imdb_rating') or 0.0)
        self.rt_rating = int(metadata.get('rt_rating') or 0)
        self.overview = metadata.get('overview') or ""
        self.runtime = int(metadata.get('runtime') or 0)
        self.genres = metadata.get('genres') or ["Unknown"]
        self.language = metadata.get('language') or "N/A"
        self.year = metadata.get('year') or "N/A"
        self.trailer_url = metadata.get('trailer_url') or ""
        self.people = metadata.get('people') or []

        rat_txt = f"IMDb {self.imdb_rating:.1f}" if self.imdb_rating > 0 else f"TMDB {self.rating:.1f}"
        if self.rt_rating > 0:
            rat_txt += f" | RT {self.rt_rating}%"
        self.rating_label.setText(f"{rat_txt} | {self.runtime}m")

        tooltip = f"{self.name}\n{rat_txt} | {self.year} | {self.runtime}m"
        if self.overview:
            tooltip += f"\n\n{self.overview[:280]}{'...' if len(self.overview) > 280 else ''}"
        self.setToolTip(tooltip)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            mods = event.modifiers()
            if self.owner_list and self.list_item:
                if mods & Qt.KeyboardModifier.ControlModifier:
                    self.list_item.setSelected(not self.list_item.isSelected())
                    self.owner_list.setCurrentItem(self.list_item)
                    return
                elif mods & Qt.KeyboardModifier.ShiftModifier:
                    cur_row = self.owner_list.currentRow()
                    target_row = self.owner_list.row(self.list_item)
                    if cur_row < 0:
                        cur_row = target_row
                    lo, hi = sorted((cur_row, target_row))
                    for i in range(lo, hi + 1):
                        it = self.owner_list.item(i)
                        if it and not it.isHidden():
                            it.setSelected(True)
                    self.owner_list.setCurrentRow(target_row)
                    return
                else:
                    self.owner_list.clearSelection()
                    self.list_item.setSelected(True)
                    self.owner_list.setCurrentItem(self.list_item)
            self.clicked.emit(self)

    def contextMenuEvent(self, event):
        if self.owner_list and self.list_item and not self.list_item.isSelected():
            self.owner_list.clearSelection()
            self.list_item.setSelected(True)
            self.owner_list.setCurrentItem(self.list_item)

        selected = self.get_selected_widgets()

        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu { background: #222; color: #fff; border: 1px solid #444; font-size: 12px; }
            QMenu::item { padding: 6px 20px; }
            QMenu::item:selected { background: #e50914; }
        """)

        if len(selected) > 1:
            if self.cat == "collections":
                act_bulk_remove = menu.addAction(f"Remove {len(selected)} Items from Playlist")
                action = menu.exec(event.globalPos())
                if action == act_bulk_remove:
                    self.requestBulkRemoveFromCollection.emit(selected, self.current_playlist)
            else:
                act_bulk_add = menu.addAction(f"Add {len(selected)} Items to Collection...")
                act_bulk_delete = menu.addAction(f"Delete {len(selected)} Items (Recycle Bin)")
                action = menu.exec(event.globalPos())
                if action == act_bulk_add:
                    self.requestBulkAddToCollection.emit(selected)
                elif action == act_bulk_delete:
                    self.requestBulkDelete.emit(selected)
            return

        act_add_col = None
        act_rem_col = None

        if self.cat == "collections":
            act_rem_col = menu.addAction(f"Remove from Playlist '{self.current_playlist}'")
        else:
            act_add_col = menu.addAction("Add to Collection Playlist...")

        act_change = menu.addAction("Fetch/Fix Metadata (IMDb ID)")
        act_sub = menu.addAction("Download Sinhala Subtitles")
        act_folder = menu.addAction("Open Folder Location")
        act_delete = menu.addAction("Delete Folder (Move to Recycle Bin)")

        action = menu.exec(event.globalPos())

        if act_add_col and action == act_add_col:
            self.requestAddToCollection.emit(self)
        elif act_rem_col and action == act_rem_col:
            self.requestRemoveFromCollection.emit(self, self.current_playlist)
        elif action == act_change:
            raw_id, ok = QInputDialog.getText(self, "Manual Match", "Enter IMDb ID or URL (e.g., tt1234567):")
            if ok and raw_id.strip():
                match = re.search(r'(tt\d+)', raw_id.strip())
                imdb_id = match.group(1) if match else raw_id.strip()
                self.trigger_sync(manual_id=imdb_id)
        elif action == act_sub:
            clean_name = re.sub(r'\(\d{4}\)', '', self.name).strip()
            query = urllib.parse.quote(f"{clean_name} sinhala subtitles download")
            webbrowser.open(f"https://www.google.com/search?q={query}")
        elif action == act_folder:
            open_path_native(self.path)
        elif action == act_delete:
            self.requestDelete.emit(self)


class LocalFlix(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("LocalFlix")
        self.resize(1600, 950)
        self.setStyleSheet("background: #141414; color: #E5E5E5; font-family: 'Segoe UI', Arial, sans-serif;")

        self.view_mode_state = 0
        self.data = {
            "directories": {"movies": [], "tv": [], "franchises": []},
            "collections": {},
            "watched": [],
            "metadata": {}
        }
        self.all_widgets = {"movies": [], "tv": [], "franchises": [], "collections": []}
        self.active_playlist_name = ""
        self.currently_viewed_path = ""

        # Sync queue state
        self.MAX_CONCURRENT_SYNC = 4
        self.sync_queue = []
        self.sync_active_paths = set()
        self.sync_total = 0
        self.sync_done = 0
        self.sync_failed = 0
        self.sync_is_silent = False
        self._dirty = False

        # Live filesystem watcher for real-time folder additions/removals
        self.fs_watcher = QFileSystemWatcher(self)
        self.fs_watcher.directoryChanged.connect(self._on_watched_dir_changed)
        self._fs_debounce = QTimer(self)
        self._fs_debounce.setSingleShot(True)
        self._fs_debounce.setInterval(450)
        self._fs_debounce.timeout.connect(self._sync_filesystem_changes)

        self.load_db()
        self.init_ui()
        self.build_library()
        self._register_watched_dirs()

        # Real-time auto-sync of missing posters/metadata right after window opens
        QTimer.singleShot(150, lambda: self.sync_missing_metadata(silent=True))

    def init_ui(self):
        main_lay = QVBoxLayout(self)
        main_lay.setContentsMargins(0, 0, 0, 0)
        main_lay.setSpacing(0)

        # 1. HEADER
        head = QFrame()
        head.setFixedHeight(75)
        head.setStyleSheet("background: #000000; border-bottom: 1px solid #222;")
        h_lay = QHBoxLayout(head)
        h_lay.setContentsMargins(20, 0, 20, 0)
        h_lay.setSpacing(10)

        logo = QLabel("LocalFlix")
        logo.setStyleSheet("color: #e50914; font-size: 26px; font-weight: 900; letter-spacing: 1px;")

        self.stats = QLabel("Watched: 0 / 0")
        self.stats.setStyleSheet("font-size: 12px; color: #aaa; margin-right: 10px;")

        self.search = QLineEdit()
        self.search.setPlaceholderText("🔍 Search titles, actors, directors...")
        self.search.setFixedWidth(240)
        self.search.setClearButtonEnabled(True)
        self.search.setStyleSheet(
            "padding: 6px 10px; background: #222; border-radius: 4px; border: 1px solid #333; color: white;"
        )
        self._search_debounce = QTimer(self)
        self._search_debounce.setSingleShot(True)
        self._search_debounce.setInterval(200)
        self._search_debounce.timeout.connect(self.filter_and_sort_ui)
        self.search.textChanged.connect(lambda: self._search_debounce.start())

        combo_style = """
            QComboBox { background: #222; color: white; border: 1px solid #333; padding: 5px; border-radius: 4px; min-width: 90px; font-size: 12px;}
            QComboBox QAbstractItemView { background: #222; color: white; selection-background-color: #e50914; }
        """

        self.filter_genre = QComboBox()
        self.filter_genre.addItem("All Genres")
        self.filter_genre.setStyleSheet(combo_style)
        self.filter_genre.currentIndexChanged.connect(self.filter_and_sort_ui)

        self.filter_language = QComboBox()
        self.filter_language.addItem("All Languages")
        self.filter_language.setStyleSheet(combo_style)
        self.filter_language.currentIndexChanged.connect(self.filter_and_sort_ui)

        self.filter_year = QComboBox()
        self.filter_year.addItem("All Years")
        self.filter_year.setStyleSheet(combo_style)
        self.filter_year.currentIndexChanged.connect(self.filter_and_sort_ui)

        self.filter_duration = QComboBox()
        self.filter_duration.addItems(["All Durations", "Short (< 90m)", "Medium (90m - 150m)", "Long (> 150m)"])
        self.filter_duration.setStyleSheet(combo_style)
        self.filter_duration.currentIndexChanged.connect(self.filter_and_sort_ui)

        # Default sort: Date Added (Descending)
        self.sort_by = QComboBox()
        self.sort_by.addItems(["Sort: Title", "Sort: Date Added", "Sort: IMDb Rating", "Sort: Rotten Tomatoes"])
        self.sort_by.setCurrentIndex(1)
        self.sort_by.setStyleSheet(combo_style)
        self.sort_by.currentIndexChanged.connect(self.filter_and_sort_ui)

        self.sort_order = QComboBox()
        self.sort_order.addItems(["Ascending", "Descending"])
        self.sort_order.setCurrentIndex(1)
        self.sort_order.setStyleSheet(combo_style)
        self.sort_order.currentIndexChanged.connect(self.filter_and_sort_ui)

        btn_style = (
            "QPushButton { background: #333; color: white; padding: 6px 12px; border-radius: 4px; "
            "font-weight: bold; border: none; font-size: 11px;} "
            "QPushButton:hover { background: #e50914; } "
            "QPushButton:disabled { background: #222; color: #777; }"
        )

        self.view_btn = QPushButton("⊞ Grid View")
        self.view_btn.setStyleSheet(btn_style)
        self.view_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.view_btn.clicked.connect(self.toggle_view_mode)

        self.sync_now_btn = QPushButton("Sync Not Loaded")
        self.sync_now_btn.setStyleSheet(btn_style)
        self.sync_now_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sync_now_btn.clicked.connect(lambda: self.sync_missing_metadata(silent=False))

        h_lay.addWidget(logo)
        h_lay.addWidget(self.stats)
        h_lay.addStretch()
        h_lay.addWidget(self.search)
        h_lay.addWidget(self.filter_genre)
        h_lay.addWidget(self.filter_language)
        h_lay.addWidget(self.filter_year)
        h_lay.addWidget(self.filter_duration)
        h_lay.addWidget(self.sort_by)
        h_lay.addWidget(self.sort_order)
        h_lay.addWidget(self.view_btn)
        h_lay.addWidget(self.sync_now_btn)

        main_lay.addWidget(head)

        # 1b. SELECTION / BULK ACTIONS BAR
        self.selection_bar = QFrame()
        self.selection_bar.setFixedHeight(48)
        self.selection_bar.setStyleSheet("background: #1f1f1f; border-bottom: 2px solid #e50914;")
        sb_lay = QHBoxLayout(self.selection_bar)
        sb_lay.setContentsMargins(20, 0, 20, 0)
        sb_lay.setSpacing(10)

        self.selection_count_label = QLabel("0 selected")
        self.selection_count_label.setStyleSheet("color: #fff; font-weight: bold; font-size: 13px;")

        hint = QLabel("Ctrl+Click or drag a rectangle to select more • Shift+Click for a range")
        hint.setStyleSheet("color: #888; font-size: 11px;")

        self.sel_move_btn = QPushButton("＋ Add to Playlist")
        self.sel_move_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sel_move_btn.setStyleSheet(btn_style)
        self.sel_move_btn.clicked.connect(self.bulk_action_move)

        self.sel_delete_btn = QPushButton("🗑 Delete Selected")
        self.sel_delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sel_delete_btn.setStyleSheet(
            "QPushButton { background: #7a0d13; color: white; padding: 6px 12px; border-radius: 4px; "
            "font-weight: bold; border: none; font-size: 11px;} QPushButton:hover { background: #e50914; }"
        )
        self.sel_delete_btn.clicked.connect(self.bulk_action_delete)

        self.sel_clear_btn = QPushButton("✕ Clear")
        self.sel_clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sel_clear_btn.setStyleSheet(btn_style)
        self.sel_clear_btn.clicked.connect(self.clear_all_selections)

        sb_lay.addWidget(self.selection_count_label)
        sb_lay.addWidget(hint)
        sb_lay.addStretch()
        sb_lay.addWidget(self.sel_move_btn)
        sb_lay.addWidget(self.sel_delete_btn)
        sb_lay.addWidget(self.sel_clear_btn)

        self.selection_bar.hide()
        main_lay.addWidget(self.selection_bar)

        # 2. MAIN HUB CONTENT
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setStyleSheet("QSplitter::handle { background: #222; width: 2px; }")

        self.tabs = QTabWidget()
        self.tabs.setStyleSheet("""
            QTabWidget::pane { border: none; background: #141414; }
            QTabBar::tab { background: #141414; color: #aaa; padding: 12px 24px; font-size: 14px; font-weight: bold; border: none;}
            QTabBar::tab:selected { border-bottom: 3px solid #e50914; color: white; background: #1f1f1f; }
        """)

        self.m_list = self.create_flow_list("movies")
        self.t_list = self.create_flow_list("tv")
        self.f_list = self.create_flow_list("franchises")

        self.collections_stack = QStackedWidget()
        self.c_grid_list = self.create_flow_list()
        self.collections_stack.addWidget(self.c_grid_list)

        self.col_sub_view = QWidget()
        col_sub_layout = QVBoxLayout(self.col_sub_view)
        col_sub_layout.setContentsMargins(10, 10, 10, 10)

        nav_bar = QHBoxLayout()
        self.back_btn = QPushButton("← Back to Playlists")
        self.back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_btn.setStyleSheet(
            "QPushButton { background: #333; color: white; padding: 6px 14px; font-weight: bold; "
            "border-radius: 4px; border: none; } QPushButton:hover { background: #e50914; }"
        )
        self.back_btn.clicked.connect(lambda: self.collections_stack.setCurrentIndex(0))

        self.current_playlist_title = QLabel("Playlist")
        self.current_playlist_title.setStyleSheet("font-size: 18px; font-weight: bold; color: #e50914;")

        nav_bar.addWidget(self.back_btn)
        nav_bar.addWidget(self.current_playlist_title)
        nav_bar.addStretch()

        self.c_items_list = self.create_flow_list("collections")
        col_sub_layout.addLayout(nav_bar)
        col_sub_layout.addWidget(self.c_items_list)

        self.collections_stack.addWidget(self.col_sub_view)

        self.tabs.addTab(self.m_list, "Movies")
        self.tabs.addTab(self.t_list, "TV Shows")
        self.tabs.addTab(self.f_list, "Extras")
        self.tabs.addTab(self.collections_stack, "Collections")
        self.tabs.currentChanged.connect(lambda _: self.clear_all_selections())
        self.collections_stack.currentChanged.connect(lambda _: self.clear_all_selections())

        self.split.addWidget(self.tabs)

        self.side = QFrame()
        self.side.setMinimumWidth(300)
        self.side.setMaximumWidth(600)
        self.side.setStyleSheet("background: #181818; border-left: 1px solid #262626;")
        s_lay = QVBoxLayout(self.side)
        s_lay.setContentsMargins(20, 20, 20, 20)
        s_lay.setSpacing(15)

        close_btn = QPushButton("✕ CLOSE")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(
            "background: transparent; color: #888; text-align: right; font-weight: bold; font-size: 14px; border: none;"
        )
        close_btn.clicked.connect(self._close_side_panel)
        s_lay.addWidget(close_btn)

        self.side_title = QLabel("Select a Title")
        self.side_title.setWordWrap(True)
        self.side_title.setStyleSheet("font-size: 24px; font-weight: bold; color: #fff;")
        s_lay.addWidget(self.side_title)

        meta_layout = QHBoxLayout()
        self.side_rating = QLabel("")
        self.side_rating.setStyleSheet("color: #46d369; font-weight: bold; font-size: 14px;")
        self.side_status = QLabel("")
        self.side_status.setStyleSheet(
            "color: #aaa; font-size: 13px; background: #2f2f2f; padding: 2px 6px; border-radius: 3px;"
        )
        meta_layout.addWidget(self.side_rating)
        meta_layout.addWidget(self.side_status)
        meta_layout.addStretch()
        s_lay.addLayout(meta_layout)

        self.side_desc = QLabel("Explore your local stash. Select any item to see metadata details.")
        self.side_desc.setWordWrap(True)
        self.side_desc.setStyleSheet("font-size: 14px; color: #cccccc; line-height: 20px;")
        s_lay.addWidget(self.side_desc)
        s_lay.addStretch()

        self.trailer_btn = QPushButton("▶ WATCH TRAILER")
        self.trailer_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.trailer_btn.setMinimumHeight(45)
        self.trailer_btn.setStyleSheet(
            "QPushButton { background: #333; color: white; border-radius: 4px; font-weight: bold; "
            "font-size: 14px; border: none;} QPushButton:hover { background: #444; }"
        )
        self.trailer_btn.hide()
        s_lay.addWidget(self.trailer_btn)

        self.open_btn = QPushButton("📂 OPEN FOLDER")
        self.open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_btn.setMinimumHeight(60)
        self.open_btn.setStyleSheet("""
            QPushButton { background: #e50914; color: white; border-radius: 4px; font-weight: bold; font-size: 15px; border: none; letter-spacing: 0.5px; }
            QPushButton:hover { background: #f40a16; }
        """)
        s_lay.addWidget(self.open_btn)

        self.split.addWidget(self.side)
        self.side.hide()
        self.split.setSizes([1200, 400])
        main_lay.addWidget(self.split)

        # 3. FOOTER
        foot = QFrame()
        foot.setFixedHeight(45)
        foot.setStyleSheet("background: #000000; border-top: 1px solid #222;")
        f_lay = QHBoxLayout(foot)
        f_lay.setContentsMargins(20, 0, 20, 0)

        for cat in ["movies", "tv", "franchises"]:
            btn = QPushButton(f"+ ADD {cat.upper()} FOLDER")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(
                "QPushButton { background: transparent; color: #999; font-size: 11px; font-weight: bold; "
                "border: none; padding: 5px 10px; } QPushButton:hover { color: #e50914; }"
            )
            btn.clicked.connect(lambda ch, x=cat: self.add_dir(x))
            f_lay.addWidget(btn)

        btn_col = QPushButton("+ CREATE COLLECTION PLAYLIST")
        btn_col.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_col.setStyleSheet(
            "QPushButton { background: transparent; color: #999; font-size: 11px; font-weight: bold; "
            "border: none; padding: 5px 10px; } QPushButton:hover { color: #e50914; }"
        )
        btn_col.clicked.connect(self.create_collection)
        f_lay.addWidget(btn_col)

        main_lay.addWidget(foot)

        QShortcut(QKeySequence("Ctrl+A"), self, activated=self.select_all_current_tab)
        QShortcut(QKeySequence(Qt.Key.Key_Delete), self, activated=self.handle_delete_key)
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, activated=self.clear_all_selections)

    def _close_side_panel(self):
        self.currently_viewed_path = ""
        self.side.hide()

    # ----------------------------------------------------------------
    # LIVE DIRECTORY WATCHING (REAL-TIME LIBRARY UPDATES)
    # ----------------------------------------------------------------
    def _register_watched_dirs(self):
        existing = self.fs_watcher.directories()
        if existing:
            self.fs_watcher.removePaths(existing)
        valid_dirs = [
            p for cat in ("movies", "tv", "franchises")
            for p in self.data["directories"].get(cat, [])
            if os.path.isdir(p)
        ]
        if valid_dirs:
            self.fs_watcher.addPaths(valid_dirs)

    def _on_watched_dir_changed(self, _path):
        self._fs_debounce.start()

    def _sync_filesystem_changes(self):
        changed = False
        for cat in ("movies", "tv", "franchises"):
            disk_paths = set()
            for root in self.data["directories"].get(cat, []):
                if os.path.isdir(root):
                    for entry in os.listdir(root):
                        full = os.path.join(root, entry)
                        if os.path.isdir(full):
                            disk_paths.add(full)
            ui_paths = {d["widget"].path for d in self.all_widgets[cat]}
            if disk_paths != ui_paths:
                self.refresh_category(cat)
                changed = True
        if changed:
            self.refresh_playlist_counts()
            self.sync_missing_metadata(silent=True)

    # ----------------------------------------------------------------
    # COLLECTIONS & LIBRARY ACTIONS
    # ----------------------------------------------------------------
    def create_collection(self):
        name, ok = QInputDialog.getText(self, "New Collection Playlist", "Enter Collection Name:")
        if ok and name.strip():
            col_name = name.strip()
            if col_name not in self.data["collections"]:
                self.data["collections"][col_name] = []
                self.save_db()
                self.refresh_playlist_counts()
                self.update_stats()

    def delete_playlist(self, name):
        reply = QMessageBox.question(
            self, "Delete Playlist",
            f"Are you sure you want to delete playlist '{name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            if name in self.data["collections"]:
                del self.data["collections"][name]
                self.save_db()
                self.refresh_playlist_counts()
                self.update_stats()
                if self.collections_stack.currentIndex() == 1 and self.active_playlist_name == name:
                    self.active_playlist_name = ""
                    self.collections_stack.setCurrentIndex(0)

    def add_movie_to_collection(self, widget):
        if not self.data["collections"]:
            QMessageBox.information(
                self, "No Collections",
                "No playlists found. Create one using '+ CREATE COLLECTION PLAYLIST' at the bottom."
            )
            return

        collections_list = list(self.data["collections"].keys())
        chosen, ok = QInputDialog.getItem(
            self, "Add to Collection Playlist", "Select Playlist:", collections_list, 0, False
        )

        if ok and chosen:
            if widget.path not in self.data["collections"][chosen]:
                self.data["collections"][chosen].append(widget.path)
                self.save_db()
                QMessageBox.information(self, "Success", f"Added '{widget.name}' to Playlist '{chosen}'!")
                self.refresh_playlist_counts()

    def remove_movie_from_collection(self, widget, playlist_name):
        if playlist_name in self.data["collections"] and widget.path in self.data["collections"][playlist_name]:
            self.data["collections"][playlist_name].remove(widget.path)
            self.save_db()
            self.open_playlist_folder(playlist_name)
            self.refresh_playlist_counts()

    def delete_item(self, widget):
        reply = QMessageBox.question(
            self, "Delete Item",
            f"Are you sure you want to move '{widget.name}' to the System Recycle Bin?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            try:
                if os.path.exists(widget.path):
                    if send2trash:
                        send2trash(widget.path)
                    else:
                        if os.path.isdir(widget.path):
                            shutil.rmtree(widget.path)
                        else:
                            os.remove(widget.path)
                self.remove_path_from_library(widget.path, widget.name)
                self.save_db()
                self.refresh_playlist_counts()
                self.update_stats()
                if self.side.isVisible() and self.currently_viewed_path == widget.path:
                    self._close_side_panel()
                QMessageBox.information(self, "Deleted", f"Moved '{widget.name}' to Recycle Bin.")
            except Exception as e:
                QMessageBox.critical(self, "Error", f"Could not delete item: {e}")

    def remove_path_from_library(self, target_path, item_name=""):
        """Remove all matching widgets across every tab & open collection."""
        lw_map = {
            "movies": self.m_list,
            "tv": self.t_list,
            "franchises": self.f_list,
            "collections": self.c_items_list
        }
        for cat, lw in lw_map.items():
            to_remove = [d for d in self.all_widgets.get(cat, []) if d["widget"].path == target_path]
            for entry in to_remove:
                row = lw.row(entry["list_item"])
                lw.removeItemWidget(entry["list_item"])
                lw.takeItem(row)
                self.all_widgets[cat].remove(entry)

        self.data["metadata"].pop(target_path, None)
        if item_name and item_name in self.data["watched"]:
            self.data["watched"].remove(item_name)
        for col in self.data["collections"].values():
            if target_path in col:
                col.remove(target_path)

    # ----------------------------------------------------------------
    # MULTI-SELECT: BULK ACTIONS
    # ----------------------------------------------------------------
    def on_selection_changed(self, cat):
        for item_data in self.all_widgets.get(cat, []):
            item_data["widget"].set_selected_visual(item_data["list_item"].isSelected())
        self.update_selection_bar()

    def get_active_list_and_cat(self):
        idx = self.tabs.currentIndex()
        if idx == 0:
            return self.m_list, "movies"
        if idx == 1:
            return self.t_list, "tv"
        if idx == 2:
            return self.f_list, "franchises"
        if idx == 3 and self.collections_stack.currentIndex() == 1:
            return self.c_items_list, "collections"
        return None, None

    def update_selection_bar(self):
        lw, cat = self.get_active_list_and_cat()
        count = len(lw.selectedItems()) if lw else 0
        if count == 0:
            self.selection_bar.hide()
            return
        self.selection_count_label.setText(f"{count} selected")
        self.sel_move_btn.setText("↩ Remove from Playlist" if cat == "collections" else "＋ Add to Playlist")
        self.selection_bar.show()

    def select_all_current_tab(self):
        lw, _ = self.get_active_list_and_cat()
        if lw:
            lw.selectAll()

    def clear_all_selections(self):
        for lw in (self.m_list, self.t_list, self.f_list, self.c_items_list):
            lw.blockSignals(True)
            lw.clearSelection()
            lw.blockSignals(False)
        for cat in ("movies", "tv", "franchises", "collections"):
            for item_data in self.all_widgets.get(cat, []):
                item_data["widget"].set_selected_visual(False)
        self.selection_bar.hide()

    def handle_delete_key(self):
        lw, _ = self.get_active_list_and_cat()
        if lw and lw.selectedItems():
            self.bulk_action_delete()

    def get_selected_widgets_for_active(self):
        lw, cat = self.get_active_list_and_cat()
        if not lw:
            return [], None
        widgets = [w for w in (lw.itemWidget(it) for it in lw.selectedItems()) if w is not None]
        return widgets, cat

    def bulk_action_move(self):
        widgets, cat = self.get_selected_widgets_for_active()
        if not widgets:
            return
        if cat == "collections":
            self.bulk_remove_from_collection(widgets, self.active_playlist_name)
        else:
            self.bulk_add_to_collection(widgets)

    def bulk_action_delete(self):
        widgets, cat = self.get_selected_widgets_for_active()
        if not widgets:
            return
        if cat == "collections":
            self.bulk_remove_from_collection(widgets, self.active_playlist_name)
        else:
            self.bulk_delete_items(widgets)

    def bulk_add_to_collection(self, widgets):
        if not widgets:
            return
        if not self.data["collections"]:
            QMessageBox.information(
                self, "No Collections",
                "No playlists found. Create one using '+ CREATE COLLECTION PLAYLIST' at the bottom."
            )
            return
        collections_list = list(self.data["collections"].keys())
        chosen, ok = QInputDialog.getItem(
            self, "Add to Collection Playlist",
            f"Select playlist for {len(widgets)} item(s):", collections_list, 0, False
        )
        if ok and chosen:
            added = 0
            for w in widgets:
                if w.path not in self.data["collections"][chosen]:
                    self.data["collections"][chosen].append(w.path)
                    added += 1
            self.save_db()
            self.clear_all_selections()
            self.refresh_playlist_counts()
            QMessageBox.information(self, "Success", f"Added {added} item(s) to Playlist '{chosen}'!")

    def bulk_remove_from_collection(self, widgets, playlist_name):
        if not widgets or playlist_name not in self.data["collections"]:
            return
        reply = QMessageBox.question(
            self, "Remove Items",
            f"Remove {len(widgets)} item(s) from playlist '{playlist_name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        for w in widgets:
            if w.path in self.data["collections"][playlist_name]:
                self.data["collections"][playlist_name].remove(w.path)
        self.save_db()
        self.open_playlist_folder(playlist_name)
        self.refresh_playlist_counts()

    def bulk_delete_items(self, widgets):
        if not widgets:
            return
        preview = ", ".join(w.name for w in widgets[:5])
        if len(widgets) > 5:
            preview += f", and {len(widgets) - 5} more"
        reply = QMessageBox.question(
            self, "Delete Items",
            f"Move {len(widgets)} item(s) to the System Recycle Bin?\n\n{preview}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        for lw in (self.m_list, self.t_list, self.f_list, self.c_items_list):
            lw.setUpdatesEnabled(False)
        errors = []
        for w in widgets:
            try:
                if os.path.exists(w.path):
                    if send2trash:
                        send2trash(w.path)
                    else:
                        if os.path.isdir(w.path):
                            shutil.rmtree(w.path)
                        else:
                            os.remove(w.path)
                self.remove_path_from_library(w.path, w.name)
                if self.side.isVisible() and self.currently_viewed_path == w.path:
                    self._close_side_panel()
            except Exception as e:
                errors.append(f"{w.name}: {e}")
        for lw in (self.m_list, self.t_list, self.f_list, self.c_items_list):
            lw.setUpdatesEnabled(True)
        self.save_db()
        self.refresh_playlist_counts()
        self.update_stats()
        self.selection_bar.hide()
        if errors:
            QMessageBox.critical(self, "Some items failed", "\n".join(errors))
        else:
            QMessageBox.information(self, "Deleted", f"Moved {len(widgets)} item(s) to Recycle Bin.")

    def create_flow_list(self, cat=None):
        lw = QListWidget()
        lw.setViewMode(QListWidget.ViewMode.IconMode)
        lw.setResizeMode(QListWidget.ResizeMode.Adjust)
        lw.setMovement(QListView.Movement.Static)
        lw.setFlow(QListView.Flow.LeftToRight)
        lw.setWrapping(True)
        lw.setGridSize(QSize(177, 292))
        lw.setSpacing(10)
        lw.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        lw.setUniformItemSizes(True)
        lw.setMouseTracking(True)
        lw.viewport().setMouseTracking(True)
        lw.setStyleSheet("""
            QListWidget { background: #141414; border: none; padding: 15px; }
            QListWidget::item { background: transparent; border: none; }
            QListWidget::item:selected { background: transparent; }
            QListWidget::item:hover { background: transparent; }
            QScrollBar:vertical { background: #141414; width: 10px; margin: 0; }
            QScrollBar::handle:vertical { background: #3a3a3a; border-radius: 5px; min-height: 30px; }
            QScrollBar::handle:vertical:hover { background: #e50914; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
        """)
        lw.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        if cat:
            lw.itemSelectionChanged.connect(lambda c=cat: self.on_selection_changed(c))
        return lw

    def toggle_view_mode(self):
        self.view_mode_state = (self.view_mode_state + 1) % 3

        if self.view_mode_state == 0:
            self.view_btn.setText("⊞ Grid View")
        elif self.view_mode_state == 1:
            self.view_btn.setText("☰ List View")
        else:
            self.view_btn.setText("≡ Compact View")

        target_lists = {
            "movies": self.m_list,
            "tv": self.t_list,
            "franchises": self.f_list,
            "collections": self.c_items_list
        }

        for lw in target_lists.values():
            lw.setUpdatesEnabled(False)
            if self.view_mode_state == 0:
                lw.setViewMode(QListWidget.ViewMode.IconMode)
                lw.setFlow(QListView.Flow.LeftToRight)
                lw.setWrapping(True)
                lw.setGridSize(QSize(177, 292))
            else:
                lw.setViewMode(QListWidget.ViewMode.ListMode)
                lw.setFlow(QListView.Flow.TopToBottom)
                lw.setWrapping(False)
                lw.setGridSize(QSize())

        for item_structures in self.all_widgets.values():
            for item_data in item_structures:
                item_data["widget"].set_view_mode(self.view_mode_state)
                item_data["list_item"].setSizeHint(item_data["widget"].sizeHint())

        for lw in target_lists.values():
            lw.setUpdatesEnabled(True)

    # ----------------------------------------------------------------
    # METADATA & POSTER SYNC (REAL-TIME + MANUAL BUTTON)
    # ----------------------------------------------------------------
    def sync_missing_metadata(self, silent=False):
        if self.sync_active_paths or self.sync_queue:
            return

        # Deduplicate by path so an item in both Movies and Collections isn't fetched twice
        seen_paths = set()
        queue = []
        for cat in ("movies", "tv", "franchises", "collections"):
            for item_data in self.all_widgets.get(cat, []):
                w = item_data["widget"]
                if w.path not in seen_paths and w.needs_sync():
                    seen_paths.add(w.path)
                    queue.append(w)

        if not queue:
            if not silent:
                QMessageBox.information(self, "Sync", "All library items already have metadata and posters loaded.")
            return

        self.sync_queue = queue
        self.sync_total = len(self.sync_queue)
        self.sync_done = 0
        self.sync_failed = 0
        self.sync_is_silent = silent
        self.sync_now_btn.setEnabled(False)
        self._fill_sync_queue()

    def _fill_sync_queue(self):
        while len(self.sync_active_paths) < self.MAX_CONCURRENT_SYNC and self.sync_queue:
            widget = self.sync_queue.pop(0)
            if widget.path in self.sync_active_paths:
                continue
            self.sync_active_paths.add(widget.path)
            widget.trigger_sync()

        if self.sync_total:
            self.sync_now_btn.setText(f"Syncing {self.sync_done}/{self.sync_total}...")

        if not self.sync_queue and not self.sync_active_paths and self.sync_total:
            done_count = self.sync_done
            fail_count = self.sync_failed
            was_silent = self.sync_is_silent

            self.sync_now_btn.setText("Sync Not Loaded")
            self.sync_now_btn.setEnabled(True)
            self.sync_total = 0
            self.sync_done = 0
            self.sync_failed = 0

            if self._dirty:
                self.save_db()
                self._dirty = False

            if not was_silent:
                msg = f"Finished syncing {done_count} item(s)."
                if fail_count:
                    msg += f"\n{fail_count} item(s) could not be matched automatically (right-click -> Fetch/Fix Metadata)."
                QMessageBox.information(self, "Sync Complete", msg)

    def handle_metadata_loaded(self, payload):
        widget, metadata, path_key = payload
        is_batch = path_key in self.sync_active_paths

        if metadata:
            self.data["metadata"][path_key] = metadata
            if is_batch:
                self._dirty = True
            else:
                self.save_db()

            # Mirror updated metadata & poster to any duplicate card (e.g. open Collection)
            for cat in ("movies", "tv", "franchises", "collections"):
                for item_data in self.all_widgets.get(cat, []):
                    w = item_data["widget"]
                    if w.path == path_key:
                        if w is not widget:
                            w.apply_cached_data(metadata)
                        item_data["list_item"].setMediaData(w.name, w.date_modified, w.imdb_rating, w.rt_rating)

            self.update_filter_menus(widget)
            self.filter_and_sort_ui()

            if self.side.isVisible() and self.currently_viewed_path == path_key:
                self.show_details(widget)
        else:
            if is_batch:
                self.sync_failed += 1

        if is_batch:
            self.sync_active_paths.discard(path_key)
            self.sync_done += 1
            self._fill_sync_queue()

    def add_dir(self, cat):
        p = QFileDialog.getExistingDirectory(self, "Select Folder Source")
        if p and p not in self.data["directories"][cat]:
            self.data["directories"][cat].append(p)
            self.save_db()
            self._register_watched_dirs()
            self.refresh_category(cat)
            self.sync_missing_metadata(silent=True)

    def build_library(self):
        lists = [self.m_list, self.t_list, self.f_list, self.c_grid_list]
        for lw in lists:
            lw.setUpdatesEnabled(False)
            lw.clear()
        self.all_widgets = {"movies": [], "tv": [], "franchises": [], "collections": []}

        self.populate_list(self.m_list, "movies")
        self.populate_list(self.t_list, "tv")
        self.populate_list(self.f_list, "franchises")
        self.populate_playlists_grid()

        for lw in lists:
            lw.setUpdatesEnabled(True)
        self.filter_and_sort_ui()

    def refresh_category(self, cat):
        lw_map = {"movies": self.m_list, "tv": self.t_list, "franchises": self.f_list}
        lw = lw_map[cat]
        lw.setUpdatesEnabled(False)
        lw.clear()
        self.all_widgets[cat] = []
        self.populate_list(lw, cat)
        lw.setUpdatesEnabled(True)
        self.filter_and_sort_ui()

    def refresh_playlist_counts(self):
        self.c_grid_list.setUpdatesEnabled(False)
        self.c_grid_list.clear()
        self.populate_playlists_grid()
        self.c_grid_list.setUpdatesEnabled(True)

    def _wire_media_widget(self, item_widget, list_widget, cat):
        item_widget.clicked.connect(self.show_details)
        item_widget.dataLoaded.connect(self.handle_metadata_loaded)
        item_widget.watchedChanged.connect(lambda n=item_widget.name, w=item_widget: self.update_watched(n, w))
        item_widget.requestDelete.connect(self.delete_item)
        if cat == "collections":
            item_widget.requestRemoveFromCollection.connect(self.remove_movie_from_collection)
            item_widget.requestBulkRemoveFromCollection.connect(self.bulk_remove_from_collection)
        else:
            item_widget.requestAddToCollection.connect(self.add_movie_to_collection)
            item_widget.requestBulkDelete.connect(self.bulk_delete_items)
            item_widget.requestBulkAddToCollection.connect(self.bulk_add_to_collection)

        list_item = StableListWidgetItem(list_widget)
        list_item.setSizeHint(item_widget.sizeHint())
        list_item.setMediaData(item_widget.name, item_widget.date_modified, item_widget.imdb_rating, item_widget.rt_rating)

        list_widget.setItemWidget(list_item, item_widget)
        item_widget.list_item = list_item
        item_widget.owner_list = list_widget
        item_widget.set_view_mode(self.view_mode_state)
        list_item.setSizeHint(item_widget.sizeHint())
        self.all_widgets[cat].append({"list_item": list_item, "widget": item_widget, "title": item_widget.name.lower()})
        return item_widget

    def populate_list(self, list_widget, cat):
        for path in self.data["directories"][cat]:
            if os.path.exists(path):
                for f in sorted(os.listdir(path)):
                    full_path = os.path.join(path, f)
                    if os.path.isdir(full_path):
                        cached_data = self.data["metadata"].get(full_path)
                        item_widget = MediaWidget(
                            f, full_path, f in self.data["watched"], cached_data, cat=cat
                        )
                        self._wire_media_widget(item_widget, list_widget, cat)
                        if cached_data:
                            self.update_filter_menus(item_widget)

    def populate_playlists_grid(self):
        for col_name, item_paths in self.data["collections"].items():
            valid_paths = [p for p in item_paths if os.path.exists(p)]
            folder_widget = PlaylistFolderWidget(col_name, len(valid_paths))
            folder_widget.clicked.connect(self.open_playlist_folder)
            folder_widget.deleteRequested.connect(self.delete_playlist)

            list_item = QListWidgetItem(self.c_grid_list)
            list_item.setSizeHint(folder_widget.sizeHint())
            self.c_grid_list.setItemWidget(list_item, folder_widget)

    def open_playlist_folder(self, playlist_name):
        self.active_playlist_name = playlist_name
        self.c_items_list.setUpdatesEnabled(False)
        self.c_items_list.clear()
        self.all_widgets["collections"] = []
        self.current_playlist_title.setText(f"📁 {playlist_name}")

        item_paths = self.data["collections"].get(playlist_name, [])
        for full_path in item_paths:
            if os.path.exists(full_path):
                f = os.path.basename(full_path)
                cached_data = self.data["metadata"].get(full_path)
                item_widget = MediaWidget(
                    f, full_path, f in self.data["watched"],
                    cached_data, cat="collections", current_playlist=playlist_name
                )
                self._wire_media_widget(item_widget, self.c_items_list, "collections")

        self.c_items_list.setUpdatesEnabled(True)
        self.collections_stack.setCurrentIndex(1)
        self.filter_and_sort_ui()

    def update_filter_menus(self, widget):
        for genre in widget.genres:
            if self.filter_genre.findText(genre) == -1:
                self.filter_genre.addItem(genre)
        if widget.language and widget.language != "N/A" and self.filter_language.findText(widget.language) == -1:
            self.filter_language.addItem(widget.language)
        if widget.year and widget.year not in ("Unknown", "N/A") and self.filter_year.findText(widget.year) == -1:
            selected_year = self.filter_year.currentText()
            self.filter_year.addItem(widget.year)
            years = [self.filter_year.itemText(i) for i in range(1, self.filter_year.count())]
            years.sort(reverse=True)
            self.filter_year.blockSignals(True)
            while self.filter_year.count() > 1:
                self.filter_year.removeItem(1)
            for y in years:
                self.filter_year.addItem(y)
            restored_idx = self.filter_year.findText(selected_year)
            self.filter_year.setCurrentIndex(restored_idx if restored_idx >= 0 else 0)
            self.filter_year.blockSignals(False)

    def filter_and_sort_ui(self):
        search_txt = self.search.text().lower()
        sort_by_criteria = self.sort_by.currentIndex()
        reverse_order = (self.sort_order.currentIndex() == 1)
        target_genre = self.filter_genre.currentText()
        target_lang = self.filter_language.currentText()
        target_year = self.filter_year.currentText()
        target_duration = self.filter_duration.currentText()

        list_attr_map = {
            "movies": self.m_list,
            "tv": self.t_list,
            "franchises": self.f_list,
            "collections": self.c_items_list
        }

        for cat, item_structures in self.all_widgets.items():
            target_list_widget = list_attr_map[cat]

            for item_data in item_structures:
                list_item = item_data["list_item"]
                widget = item_data["widget"]
                list_item.setSortSettings(sort_by_criteria, reverse_order)

                people_str = " ".join(widget.people).lower() if widget.people else ""
                match_search = (search_txt in item_data["title"]) or (search_txt in people_str)
                match_genre = (target_genre == "All Genres") or (target_genre in widget.genres)
                match_lang = (target_lang == "All Languages") or (widget.language == target_lang)
                match_year = (target_year == "All Years") or (widget.year == target_year)

                match_dur = True
                if target_duration == "Short (< 90m)":
                    match_dur = 0 < widget.runtime < 90
                elif target_duration == "Medium (90m - 150m)":
                    match_dur = 90 <= widget.runtime <= 150
                elif target_duration == "Long (> 150m)":
                    match_dur = widget.runtime > 150

                list_item.setHidden(not (match_search and match_genre and match_lang and match_year and match_dur))

            target_list_widget.sortItems(Qt.SortOrder.AscendingOrder)
        self.update_stats()

    def update_watched(self, name, widget):
        is_now_watched = widget.check.isChecked()
        if is_now_watched:
            if name not in self.data["watched"]:
                self.data["watched"].append(name)
        else:
            if name in self.data["watched"]:
                self.data["watched"].remove(name)

        # Keep duplicate cards across tabs/collections synchronized
        for cat in ("movies", "tv", "franchises", "collections"):
            for item_data in self.all_widgets.get(cat, []):
                w = item_data["widget"]
                if w.path == widget.path:
                    w.check.blockSignals(True)
                    w.check.setChecked(is_now_watched)
                    w.check.blockSignals(False)
                    w.update_visuals(is_now_watched)

        self.save_db()
        self.update_stats()
        if self.side.isVisible() and self.currently_viewed_path == widget.path:
            self.side_status.setText("WATCHED" if is_now_watched else "UNWATCHED")

    def update_stats(self):
        primary_items = [
            i["widget"] for cat in ("movies", "tv", "franchises")
            for i in self.all_widgets[cat]
        ]
        total = len(primary_items)
        watched_count = sum(1 for w in primary_items if w.check.isChecked())
        self.stats.setText(f"Watched: {watched_count} / {total}")

        m_count = sum(1 for i in self.all_widgets["movies"] if not i["list_item"].isHidden())
        t_count = sum(1 for i in self.all_widgets["tv"] if not i["list_item"].isHidden())
        f_count = sum(1 for i in self.all_widgets["franchises"] if not i["list_item"].isHidden())
        c_count = len(self.data["collections"])

        self.tabs.setTabText(0, f"Movies ({m_count})")
        self.tabs.setTabText(1, f"TV Shows ({t_count})")
        self.tabs.setTabText(2, f"Extras ({f_count})")
        self.tabs.setTabText(3, f"Collections ({c_count})")

    def show_details(self, widget):
        self.currently_viewed_path = widget.path
        self.side.show()
        self.side_title.setText(widget.name)

        rat_txt = f"IMDb {widget.imdb_rating:.1f}" if widget.imdb_rating > 0 else f"TMDB {widget.rating:.1f}"
        if widget.rt_rating > 0:
            rat_txt += f" | RT {widget.rt_rating}%"
        self.side_rating.setText(f"{rat_txt} | {widget.runtime} min")

        self.side_status.setText("WATCHED" if widget.check.isChecked() else "UNWATCHED")
        cast_info = f"<br><b>Cast/Crew:</b> {', '.join(widget.people[:5])}" if widget.people else ""
        meta_info = (
            f"<b>Year:</b> {widget.year} | <b>Language:</b> {widget.language}<br>"
            f"<b>Genres:</b> {', '.join(widget.genres)}{cast_info}<br><br>{widget.overview}"
        )
        self.side_desc.setText(meta_info)

        if widget.trailer_url:
            self.trailer_btn.show()
            try:
                self.trailer_btn.clicked.disconnect()
            except Exception:
                pass
            self.trailer_btn.clicked.connect(lambda: webbrowser.open(widget.trailer_url))
        else:
            self.trailer_btn.hide()

        try:
            self.open_btn.clicked.disconnect()
        except Exception:
            pass
        self.open_btn.clicked.connect(lambda: open_path_native(widget.path))

    def save_db(self):
        tmp_file = f"{DATA_FILE}.tmp"
        with open(tmp_file, 'w', encoding='utf-8') as f:
            json.dump(self.data, f, indent=4, ensure_ascii=False)
        os.replace(tmp_file, DATA_FILE)

    def load_db(self):
        if os.path.exists(DATA_FILE) or os.path.exists("media_config.json"):
            file_to_load = DATA_FILE if os.path.exists(DATA_FILE) else "media_config.json"
            try:
                with open(file_to_load, 'r', encoding='utf-8') as f:
                    loaded = json.load(f)

                if "directories" not in loaded:
                    self.data["directories"]["movies"] = loaded.get("movies", [])
                    self.data["directories"]["tv"] = loaded.get("tv", [])
                    self.data["directories"]["franchises"] = loaded.get("franchises", [])
                    self.data["watched"] = loaded.get("watched", [])
                    self.data["collections"] = loaded.get("collections", {})
                else:
                    self.data = loaded
                    self.data.setdefault("directories", {"movies": [], "tv": [], "franchises": []})
                    for k in ("movies", "tv", "franchises"):
                        self.data["directories"].setdefault(k, [])
                    self.data.setdefault("collections", {})
                    self.data.setdefault("watched", [])
                    self.data.setdefault("metadata", {})
            except Exception as e:
                print(f"Error loading database: {e}")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = LocalFlix()
    win.show()
    sys.exit(app.exec())