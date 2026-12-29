# ChessTournamentWebSite

Real-time chess and round-robin tournament web application built with Django, Django Channels (WebSockets), `python-chess`, `chessboard.js`, `chess.js`, and UIkit.

## Features

- Live 1v1 chess games over WebSockets with server-side move validation (`python-chess`), pawn promotion dialog, spectator view, draw offers, and resignation.
- Timed games with increment (`1+0`, `3+2`, `5+0`, `10+0`, `10+2`), automatic flagging, and insufficient mating material checks on timeout.
- Automatic game end detection for checkmate, stalemate, insufficient material, threefold repetition, and the fifty-move rule.
- Round-robin tournaments using Berger pairings (balanced white/black colors for even and odd rosters), automatic tournament completion, and standings with Sonneborn-Berger tiebreaks.
- Post-game and freeform board analysis (`/analisi/` and `/analisi/<game_id>`) with move history replay, keyboard navigation, and FEN display.
- Player accounts, online presence indicator, match history, and win/draw/loss records.

## Setup

```bash
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

`daphne` is listed first in `INSTALLED_APPS`, so `runserver` serves both HTTP and WebSockets directly using an in-memory channel layer by default.

Optional environment variables:

- `DJANGO_SECRET_KEY`: secret key for production
- `DJANGO_DEBUG`: `True` (default) or `False`
- `DJANGO_ALLOWED_HOSTS`: comma-separated hostnames
- `REDIS_URL`: Redis connection string to switch Channels from `InMemoryChannelLayer` to `channels_redis`

## Tests

```bash
python manage.py test
```
