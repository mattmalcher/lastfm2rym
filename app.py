"""
Last.fm Loved Tracks → RYM Rating Queue
A local Flask web server that fetches your Last.fm loved tracks,
groups them by album, and presents a rating queue with RYM search links.
"""

import argparse
import json
import os
import sys
import time
import urllib.parse
import webbrowser
from threading import Timer

import requests
from flask import Flask, jsonify, render_template, request

app = Flask(__name__)

# ---------------------------------------------------------------------------
# Configuration / state
# ---------------------------------------------------------------------------

LASTFM_API_BASE = "https://ws.audioscrobbler.com/2.0/"
STATE_FILE = "rated_state.json"

# Runtime config set from CLI args
config = {
    "username": None,
    "api_key": None,
}

# In-memory album data (populated on first request)
_album_data = None


# ---------------------------------------------------------------------------
# Last.fm fetching
# ---------------------------------------------------------------------------

def fetch_loved_tracks(username: str, api_key: str) -> list[dict]:
    """Fetch all loved tracks for a user, paginating through all pages."""
    tracks = []
    page = 1
    total_pages = None

    print(f"Fetching loved tracks for {username}...")

    while True:
        params = {
            "method": "user.getlovedtracks",
            "user": username,
            "api_key": api_key,
            "format": "json",
            "limit": 200,
            "page": page,
        }

        try:
            resp = requests.get(LASTFM_API_BASE, params=params, timeout=15)
            resp.raise_for_status()
            data = resp.json()
        except requests.exceptions.RequestException as e:
            print(f"Error fetching page {page}: {e}", file=sys.stderr)
            raise

        if "error" in data:
            msg = data.get("message", "Unknown Last.fm API error")
            print(f"Last.fm API error {data['error']}: {msg}", file=sys.stderr)
            raise RuntimeError(f"Last.fm API error: {msg}")

        loved = data.get("lovedtracks", {})
        if total_pages is None:
            attr = loved.get("@attr", {})
            total_pages = int(attr.get("totalPages", 1))
            total_tracks = int(attr.get("total", 0))
            print(f"  {total_tracks} loved tracks across {total_pages} page(s).")

        page_tracks = loved.get("track", [])
        if isinstance(page_tracks, dict):
            page_tracks = [page_tracks]  # single-result edge case

        tracks.extend(page_tracks)
        print(f"  Fetched page {page}/{total_pages} ({len(page_tracks)} tracks)")

        if page >= total_pages:
            break

        page += 1
        time.sleep(0.25)  # be polite to the API

    return tracks


def group_by_album(tracks: list[dict]) -> tuple[list[dict], list[dict]]:
    """
    Group tracks by (artist, album).
    Returns (albums_sorted, unmatched_tracks).
    albums_sorted is sorted descending by loved track count.
    """
    album_map: dict[tuple, dict] = {}
    unmatched: list[dict] = []

    for track in tracks:
        artist_name = ""
        if isinstance(track.get("artist"), dict):
            artist_name = track["artist"].get("name", "").strip()
        elif isinstance(track.get("artist"), str):
            artist_name = track["artist"].strip()

        track_name = track.get("name", "").strip()

        # Last.fm loved tracks sometimes include album info
        album_name = ""
        if isinstance(track.get("album"), dict):
            album_name = track["album"].get("#text", "").strip()
        elif isinstance(track.get("album"), str):
            album_name = track["album"].strip()

        if not album_name:
            unmatched.append({"artist": artist_name, "track": track_name})
            continue

        key = (artist_name.lower(), album_name.lower())
        if key not in album_map:
            album_map[key] = {
                "artist": artist_name,
                "album": album_name,
                "tracks": [],
                "rym_url": build_rym_url(artist_name, album_name),
            }
        album_map[key]["tracks"].append(track_name)

    albums = list(album_map.values())
    albums.sort(key=lambda a: len(a["tracks"]), reverse=True)
    return albums, unmatched


def build_rym_url(artist: str, album: str) -> str:
    query = f"{artist} {album}"
    encoded = urllib.parse.quote_plus(query)
    return f"https://rateyourmusic.com/search?searchterm={encoded}&searchtype=l"


# ---------------------------------------------------------------------------
# State persistence
# ---------------------------------------------------------------------------

def load_state() -> dict:
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE) as f:
            return json.load(f)
    return {"rated": []}


def save_state(state: dict) -> None:
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


# ---------------------------------------------------------------------------
# Album data (lazy-loaded, cached in memory)
# ---------------------------------------------------------------------------

def get_album_data() -> dict:
    global _album_data
    if _album_data is not None:
        return _album_data

    username = config["username"]
    api_key = config["api_key"]

    if not username or not api_key:
        raise RuntimeError("Username and API key must be provided.")

    tracks = fetch_loved_tracks(username, api_key)
    albums, unmatched = group_by_album(tracks)

    print(f"\nFound {len(albums)} albums, {len(unmatched)} unmatched tracks.")
    print(f"Starting local server at http://localhost:5000\n")

    _album_data = {
        "albums": albums,
        "unmatched": unmatched,
        "total_tracks": len(tracks),
    }
    return _album_data


# ---------------------------------------------------------------------------
# Flask routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html", username=config["username"])


@app.route("/api/albums")
def api_albums():
    try:
        data = get_album_data()
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 500
    except requests.exceptions.RequestException as e:
        return jsonify({"error": f"Network error: {e}"}), 502

    state = load_state()
    rated_set = set(state.get("rated", []))

    albums_out = []
    for i, alb in enumerate(data["albums"]):
        key = _album_key(alb)
        albums_out.append({
            "id": key,
            "rank": i + 1,
            "artist": alb["artist"],
            "album": alb["album"],
            "loved_count": len(alb["tracks"]),
            "tracks": alb["tracks"],
            "rym_url": alb["rym_url"],
            "rated": key in rated_set,
        })

    return jsonify({
        "albums": albums_out,
        "unmatched": data["unmatched"],
        "total_tracks": data["total_tracks"],
        "rated_count": len(rated_set),
    })


@app.route("/api/rate", methods=["POST"])
def api_rate():
    body = request.get_json(force=True)
    album_id = body.get("id")
    rated = bool(body.get("rated", True))

    if not album_id:
        return jsonify({"error": "Missing album id"}), 400

    state = load_state()
    rated_set = set(state.get("rated", []))

    if rated:
        rated_set.add(album_id)
    else:
        rated_set.discard(album_id)

    state["rated"] = list(rated_set)
    save_state(state)

    data = get_album_data()
    return jsonify({"rated_count": len(rated_set), "total": len(data["albums"])})


def _album_key(alb: dict) -> str:
    return f"{alb['artist'].lower()}|||{alb['album'].lower()}"


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def open_browser():
    webbrowser.open("http://localhost:5000")


def main():
    parser = argparse.ArgumentParser(
        description="Last.fm Loved Tracks → RYM Rating Queue"
    )
    parser.add_argument("--user", "-u", required=True, help="Last.fm username")
    parser.add_argument("--key", "-k", required=True, help="Last.fm API key")
    parser.add_argument("--port", "-p", type=int, default=5000, help="Port (default 5000)")
    parser.add_argument(
        "--no-browser", action="store_true", help="Don't auto-open the browser"
    )
    args = parser.parse_args()

    config["username"] = args.user
    config["api_key"] = args.key

    # Pre-fetch data before starting server so errors surface immediately
    try:
        get_album_data()
    except (RuntimeError, requests.exceptions.RequestException) as e:
        print(f"\nError: {e}", file=sys.stderr)
        sys.exit(1)

    if not args.no_browser:
        Timer(0.5, open_browser).start()

    app.run(host="127.0.0.1", port=args.port, debug=False)


if __name__ == "__main__":
    main()
