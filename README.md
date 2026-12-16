# Valorant Esports (VLR.gg) – LEDMatrix plugin

Rotates through live scores, recent results and upcoming matches from VLR.gg.
Follow specific teams (highlighted in yellow) and/or filter by tournament.

## Install (development)
Copy this folder to `plugin-repos/vlr-valorant` on the Pi (folder name must equal
the manifest `id`), restart the display service, then enable it in the web UI.

## Data source
VLR.gg has no official API. This plugin uses the community **vlrggapi**
(`/match?q=live_score|results|upcoming`). The public instance is shared and may be
slow, rate-limited or disappear, so self-hosting your own is recommended;
set its address in `api_base_url`.

## Config
- `favorite_teams` – e.g. `["Sentinels", "Paper Rex"]` (partial, case-insensitive)
- `favorites_only` – hide matches without a favorite
- `event_filters` – e.g. `["Champions", "Masters"]`
- `show_live / show_recent / show_upcoming`, `max_matches_per_type`
- `seconds_per_match`, `live_update_interval`, `schedule_update_interval`, `timezone`
