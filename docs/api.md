# Local HTTP API · R6

All JSON endpoints use the local server origin and a browser session cookie. Secrets are read from .env on server startup and never accepted through the UI.

| Endpoint | Behavior |
| --- | --- |
| GET /api/health | Build and server liveness; no AI call |
| GET /api/bootstrap | Themes, data counts, local configuration readiness; no provider authentication request |
| GET /api/games?mode=sample\|ai\|live | Current catalog, available without provider credentials |
| POST /api/matches | mode, query, themes (max 3), platform, play_style; returns hidden-title tickets |
| POST /api/reveal | ticket; exposes selected game, sources and that game's conversation |
| POST /api/open/{mode}/{id} | Opens a known game directly without a recommendation call |
| POST /api/chat | ticket, question (max 1000), refresh_sources (default false); cited answer |
| GET/POST /api/saved | List saved games / save a revealed ticket |
| DELETE /api/saved/{mode}/{id} | Remove a saved game |

Sample matches and sample chat do not use AI. Sample-AI and live-AI requests require local configuration and optional packages. Live chat reuses saved documents unless refresh_sources=true. Explicit refresh performs bounded external selection and indexing before RAG; it needs WIKI_USER_AGENT.

Errors are JSON with a safe error string. Configuration/data conflicts use 409, invalid inputs 422, upstream failures 502 (with provider status in the safe message). Unknown internal failures use a generic 500 without raw exception bodies. Paid requests are not automatically retried. A busy global job slot rejects concurrent match/chat requests. Match results are cached per session and settings/data identity for 10 minutes.
