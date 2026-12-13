# How to map TV series episodes

Map individual DVD, Blu-ray, and 4K UHD disc titles to TV series episodes (`SxxEyy`) using `ovid-client`, the Web UI, and ARM.

---

## Option 1: Map episodes while scanning (`ovid scan --wizard`)

1. Set a TMDB credential so `ovid` can fetch season episode lists and runtimes:

   ```bash
   export TMDB_ACCESS_TOKEN="your_tmdb_read_access_token"
   # or: export TMDB_API_KEY="your_tmdb_v3_api_key"
   ```

2. Run the interactive scan wizard on your drive, ISO, or folder:

   ```bash
   ovid scan --wizard /dev/sr0
   ```

3. Select the TV series from the TMDB `/search/multi` results (or enter `tv:<tmdb_id>` / a TMDB TV URL directly).
4. When prompted for a **Season number**, enter `1`, `2`, etc. (use `0` for Specials).
5. `ovid` fetches the season's episodes from TMDB and proposes duration-matched `SxxEyy` mappings for playable titles (filtering out short menus and extras).
6. **Accept, edit, or skip** each proposed mapping before submitting. If no TMDB credentials are configured, enter `season_number`, `episode_number`, and `episode_name` manually.
7. For multi-disc TV sets (`Total discs > 1`), `ovid` ejects after each disc and prompts for the next disc in sequence.

See [CLI Reference (`ovid-client`)](cli-reference.md) for all `ovid scan` flags.

---

## Handling 2-part combined episodes

When a single disc title contains a two-part episode (roughly 2× the typical episode runtime), `ovid scan --wizard` proposes a combined range such as `S01E01-E02` by setting both `episode_number` and `episode_end_number`:

- **Single episode:** `season_number = 1`, `episode_number = 1`, `episode_end_number = null` → `S01E01`.
- **Two-part combined episode:** `season_number = 1`, `episode_number = 1`, `episode_end_number = 2` → `S01E01-E02`.

You can also enter or adjust `episode_end_number` manually in the wizard or in the Web UI Episode Mapper.

---

## Option 2: Map or edit episodes in the Web UI

1. Sign in at [oviddb.org](https://oviddb.org) and open the disc page (`/disc/<fingerprint>`).
2. View existing `S01E01` / `S01E01–E02` badges and episode names in the **Titles** table.
3. Use the inline **Episode Mapper** to set or update `season_number`, `episode_number`, `episode_end_number`, `episode_name`, `title_type`, and an optional `edit_note`.
4. Submit to save via `PATCH /v1/disc/{fingerprint}/titles`. Every change is recorded in **Edit History**.
5. Open the parent box set page (`/set/<id>`) to view `Season N` and `episode_range` badges across all discs in the set.

See [How to use the OVID web UI](web-guide.md) for more Web UI tasks, or [API Reference](api-reference.md) for `PATCH /v1/disc/{fingerprint}/titles` details.

---

## Integrating episode codes with ARM

When ARM queries OVID through `arm/identify_ovid.py`, mapped TV discs include an `"episodes"` list on the extracted result, sorted by `title_index`. Each entry provides:

- `episode_code` (`"S01E01"` or `"S01E01-E02"`)
- `season_number`, `episode_number`, `episode_end_number`
- `episode_name`, `tmdb_episode_id`, and `duration_secs`

Unmapped discs return `"episodes": []`. See [How to integrate OVID with ARM](arm-integration.md) for setup and payload details.
