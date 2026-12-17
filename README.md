# 🎬 LocalFlix

<div align="center">

**Desktop media library manager for local movies, TV shows, and extras with PyQt6 and TMDb metadata**

![Python](https://img.shields.io/badge/Python-3.8%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)
![UI](https://img.shields.io/badge/UI-PyQt6-41CD52?style=for-the-badge)
![Metadata](https://img.shields.io/badge/Metadata-TMDb%20%26%20OMDb-E50914?style=for-the-badge)
![Status](https://img.shields.io/badge/App-LocalFlix-1F6FEB?style=for-the-badge)

</div>

---

## ✨ Features

* **Organized Media Libraries:** Manage **Movies**, **TV Shows**, and **Extras** folders alongside custom **Collections** playlists
* **Automatic & Manual Metadata Sync:** Fetches posters, release years, runtimes, genres, languages, cast/crew, trailers, and ratings via TMDb (plus optional OMDb IMDb/Rotten Tomatoes scores), or match manually by IMDb ID (`tt...`)
* **Real-Time Folder Watching:** Automatically detects new or removed media folders in watched directories and syncs missing metadata
* **Search, Filtering & Sorting:** Filter by genre, language, release year, or duration (`< 90m`, `90m - 150m`, `> 150m`), search titles or people, and sort by Title, Date Added, IMDb Rating, or Rotten Tomatoes
* **Multiple View Modes & Watch Tracking:** Switch between **Grid View**, **List View**, and **Compact View**, mark items as watched, and inspect details in the side panel
* **Multi-Select & Safe Deletion:** Select multiple items with `Ctrl+Click`, `Shift+Click`, `Ctrl+A`, or drag selection to add to playlists or move folders to the Recycle Bin (`send2trash` with filesystem fallback)[cite: 4]

---

## 📦 Prerequisites

Before running **LocalFlix**, make sure you have:

1. **Python 3.8+** installed (`python --version`)
2. **TMDb API Key** (a default key is included in the script, or set `TMDB_API_KEY` as an environment variable) and an optional **OMDb API Key** (`OMDB_API_KEY`)[cite: 4]

---

## 🚀 Installation

### 1. Clone or Download the Repository

```bash
git clone [https://github.com/Omeex/LocalFlix-Cinema-App.git](https://github.com/Omeex/LocalFlix-Cinema-App.git)
cd LocalFlix-Cinema-App
```

*(Or download the ZIP from GitHub, extract it, and open a terminal inside the folder.)*[cite: 5]

### 2. Install Python Dependencies

```bash
pip install PyQt6 requests Send2Trash
```

*(If your main script file is named `netflix_ultimate_v9.py`, keep it in the project directory as cloned.)*[cite: 4]

### 3. Optional Environment Variables for API Keys

```bash
# Windows (Command Prompt)
set TMDB_API_KEY=your_tmdb_api_key
set OMDB_API_KEY=your_omdb_api_key

# Windows (PowerShell)
$env:TMDB_API_KEY="your_tmdb_api_key"
$env:OMDB_API_KEY="your_omdb_api_key"

# macOS / Linux
export TMDB_API_KEY="your_tmdb_api_key"
export OMDB_API_KEY="your_omdb_api_key"
```[cite: 4]

---

## ▶️ How to Run

Start the application from the repository folder:

```bash
python netflix_ultimate_v9.py
```

### Quick Start Inside the App

1. Use the bottom bar to click **+ ADD MOVIES FOLDER**, **+ ADD TV FOLDER**, or **+ ADD FRANCHISES FOLDER** and select your media root folder
2. Click **Sync Not Loaded** in the top bar (or right-click an item -> **Fetch/Fix Metadata (IMDb ID)**) if any title needs manual matching
3. Click any item to view details and open its folder, or use **+ CREATE COLLECTION PLAYLIST** to group titles[cite: 4]

---

## 📂 Data & Cache Files

When run, **LocalFlix** creates and updates local files in the working directory:

* `localflix_data.json` — stores added folder paths, collections, watched status, and cached metadata
* `poster_cache/` — stores downloaded poster images locally[cite: 4]

---

## 🛠️ Troubleshooting

* **Missing module (`PyQt6` or `requests`):** Run `pip install PyQt6 requests Send2Trash` in the same Python environment used to run the script
* **Metadata or poster not found automatically:** Right-click the item card -> **Fetch/Fix Metadata (IMDb ID)** and enter its IMDb ID (such as `tt1234567`) or IMDb URL
* **Recycle Bin fallback:** If `send2trash` is not installed, item deletion falls back to standard file/folder removal[cite: 4]

---

## ⚠️ Disclaimer

This tool is intended for organizing personal media libraries. Metadata is retrieved from third-party APIs (TMDb / OMDb), and users are responsible for complying with applicable laws and API terms of service[cite: 4].
