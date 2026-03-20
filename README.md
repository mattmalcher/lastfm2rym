# Last.fm Loved Tracks → RYM Rating Queue

Turn your Last.fm loved tracks into a ranked album queue for rating on [RateYourMusic](https://rateyourmusic.com).

## Setup

```bash
pip install -r requirements.txt
```

## Usage

```bash
python app.py --user YOUR_LASTFM_USERNAME --key YOUR_LASTFM_API_KEY
```

Then open [http://localhost:5000](http://localhost:5000) in your browser (it opens automatically).

Get a free Last.fm API key at https://www.last.fm/api/account/create

### Options

| Flag | Description |
|------|-------------|
| `--user` / `-u` | Last.fm username (required) |
| `--key` / `-k` | Last.fm API key (required) |
| `--port` / `-p` | Port to run on (default: 5000) |
| `--no-browser` | Don't auto-open the browser |

## Features

- Fetches all loved tracks via the Last.fm API (paginated)
- Groups tracks by album + artist
- Ranks albums by number of loved tracks (most → highest priority)
- Shows each loved track name so you remember why you loved the album
- Direct "Rate on RYM" link for each album (opens RateYourMusic search)
- Mark albums as rated; state persists in `rated_state.json` across sessions
- Filter view: All / To Rate / Rated
- Tracks with no album metadata collected separately at the bottom

## How it works

1. Script fetches your complete loved tracks list from `user.getlovedtracks`
2. Groups by `(artist, album)` key
3. Sorts albums by loved-track count descending
4. Serves a local web UI at `localhost:5000`
5. Rated state saved to `rated_state.json` in the working directory
