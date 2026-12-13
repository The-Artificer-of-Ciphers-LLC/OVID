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

3. Select the TV series from the TMDB `/search/multi` results (or enter `tv:<tmdb_id>` / a TMDB TV URL directly), and confirm or override the **Content type** (`movie` / `tv_series` / `special`) if needed.
4. Enter the **Season** up front (pre-filled from the disc volume label when detected, e.g. `S5 D1`; or enter `complete` / leave blank). **Edition name** defaults to `Season N` (or `Season N (<variant>)` if you enter a release variant like `Remastered`), and **Total discs** / **Disc number** (pre-filled from the volume label when no existing set overrides it) filter out full sets and conflicting seasons automatically.
5. Confirm the pre-filled **Season number** (use `0` for Specials, or `s`/`skip` to skip episode mapping) and **Starting episode number** (defaults to `1`, or the next unmapped episode across prior discs in the set).
6. `ovid` fetches the season's episodes from TMDB and proposes duration- and structure-matched `SxxEyy` mappings for playable titles (filtering out short menus, bonus documentaries, and Play-All composites). Any remaining episode-length unmapped titles on the disc appear in the table as `(unmapped)` so you can see their Title numbers without guessing, and any shorter unmapped bonus/menu titles are summarized below the table.
7. **Accept, combine/split, edit, or skip** the proposed mappings (`[a/c/m/e/s/u/#]`):
   - **`a`** (default) — accept the current mappings and continue.
   - **`c #`** (aliases: **`combine #`**, **`split #`**, **`toggle #`**; or bare `c` to be prompted) — toggle a single Title `#` between 1-episode (`SxxEyy`) and 2-episode (`SxxEyy-Ezz`), automatically shifting subsequent titles and refreshing TMDB episode names (e.g. `c 0`).
   - **`m #`** (aliases: **`dup #`**, **`composite #`**; or bare `m` to be prompted) — toggle Title `#` as a non-consuming combined/Play-All duplicate (`[combined]` / `[play_all]`), keeping subsequent titles starting at the same episode number (e.g. `m 0` makes Title `0` `S01E01-E02 [combined]` while Title `1` stays `S01E01` and Title `2` stays `S01E02`). Multi-episode titles whose episodes are all covered by single-episode titles are also tagged automatically.
   - **`#=1-2`** or **`# 1-2`** (also `#=1` / `# 1`, `#=s` / `# s`) — set an explicit episode range on Title `#` inline (or drop it with `s`), refreshing TMDB metadata and re-cascading subsequent titles (e.g. `0=1-2` or `2 1`).
   - **`#`** (or `t #`) — edit Title `#` interactively.
   - **`x #`** (or `d #`) — drop one or more titles (`x 0`, `x 0 2 4`, `x 0,2,4`, or `x 3-4`) and cascade remaining titles down.
   - **`p same`** / **`p drop`** (aliases: **`pairs same`**, **`pairs drop`**) — when alternate-cut twin pairs are detected, re-run proposals to map each twin pair to the same episode (`p same`) or drop the alternate cuts (`p drop`), and carry that choice forward to subsequent discs.
   - **`u`** / **`r`** — undo the last change (`u`) or reset all mappings to the initial proposals (`r`).
   - **`e`** — full row-by-row edit mode (`s`/`-` to skip/clear a title, `b` to go back, and cascading episode defaults); after editing, `ovid` re-displays the updated table for final confirmation before submitting. If no TMDB credentials are configured, enter `season_number`, `episode_number`, and `episode_name` manually.
   - **`l`** (alias: **`list`**) — re-render the table showing **all** disc titles (including shorter unmapped bonus/menu titles) as `(unmapped)` rows without changing your current mappings.
   - **`s`** — skip episode mapping.
   - **`?`** — show inline command examples.

   For example, if Title `0` is a two-part premiere proposed as `S01E01`: enter `c 0` (or `0=1-2`) to combine it into `S01E01-E02` and shift Title `1` to `S01E03`, or `u` to undo if you change your mind, then `a` to accept.
8. For multi-disc TV sets (`Total discs > 1`), `ovid` automatically searches for an open matching set, shows imported disc slots, carries forward the season, next starting episode, and (after a one-time Disc 2 confirmation) your Disc 1 layout pattern across discs, and ejects after every disc (including the final disc; pass `--no-eject` to keep the tray closed).

See [CLI Reference (`ovid-client`)](cli-reference.md) for all `ovid scan` flags.

---

## Handling 2-part combined & Play-All titles

When a single disc title contains a standalone two-part episode (roughly 1.65–2.35× the typical episode runtime with no matching individual episode titles on the disc), `ovid scan --wizard` proposes a combined range such as `S01E01-E02` by setting both `episode_number` and `episode_end_number`:

- **Single episode:** `season_number = 1`, `episode_number = 1`, `episode_end_number = null` → `S01E01`.
- **Two-part combined episode:** `season_number = 1`, `episode_number = 1`, `episode_end_number = 2` → `S01E01-E02`.
- **Play-All / composite titles:** When a disc includes both individual episode titles and a Play-All or combined title covering those same episodes, `ovid` maps the individual episodes sequentially without shifting their episode numbers and labels the composite title (`[play_all]` or `[combined]`). ARM omits redundant composite duplicates when all constituent episodes are already present.

You can also enter or adjust `episode_end_number` manually in the wizard or in the Web UI Episode Mapper.

---

## Multi-disc layout detection & `--tv-layout`

Some TV box sets author every disc with the same structural quirks—for example, including two matching-duration alternate cuts per episode, or pairing a two-part combined title with individual episode titles:

- **Automatic alternate-cut twin detection on Disc 1:** When `ovid scan --wizard` scans Disc 1 and detects size-2 clusters of episode-length titles with matching durations and chapter counts, it displays a hint noting the detected alternate-cut pairs and suggesting `p same` / `p drop` (or carrying your mapping pattern over to later discs).
- **Bonus Features "Play All" & unpaired outlier filtering:** Titles whose clips compose multiple shorter bonus featurettes ("Bonus Features Play All") are excluded automatically, and on discs with 2+ detected twin pairs, unpaired duration outliers outside ±15% of the paired median runtime are filtered out so stray featurettes or specials do not shift episode numbers.
- **One-time Disc 2 carry-over prompt:** From your accepted Disc 1 mappings, `ovid` infers how you handled alternate-cut pairs and combined/long titles. On Disc 2, it prompts once:

  ```text
  Apply Disc 1 layout pattern (...)? [Y/n]
  ```

  - Answering **`Y`** (default) applies that layout pattern automatically across **Disc 2..N** without re-prompting.
  - Answering **`n`** clears the carried-over pattern for the rest of the session so Disc 3+ will not ask again.
- **Pre-selecting a pattern with `--tv-layout`:** Pass `--tv-layout` to `ovid scan --wizard` with one or more comma-separated modes to apply a layout pattern immediately from Disc 1:
  - Alternate cuts: `drop-alternates` (skip the second title in each pair), `same-episode-alternates` (map both titles to the same episode without consuming the next), or `separate-alternates` (map as separate episodes).
  - Combined / long titles: `combined-dup` (keep as a non-consuming combined duplicate), `drop-combined` (skip unmatched combined titles), or `consume-combined` (consume a 2-episode range).

  ```bash
  ovid scan --wizard --tv-layout drop-alternates,combined-dup /dev/sr0
  ```

---

## Option 2: Map or edit episodes in the Web UI

1. Sign in at [oviddb.org](https://oviddb.org) and open the disc page (`/disc/<fingerprint>`).
2. View existing `S01E01` / `S01E01–E02` badges and episode names in the **Titles** table. For `unverified` discs, the original submitter and admins can also view and edit titles inline directly on the disc page without filing a dispute.
3. Use the inline **Episode Mapper** (with `Duration` column, `All` / `Mapped` / `Unmapped` filters, and `combined_episode` / `play_all` title types) to set or update `season_number`, `episode_number`, `episode_end_number`, `episode_name`, `title_type`, and an optional `edit_note`.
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
