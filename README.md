# PlayStation Japan Library

A static website listing every PlayStation game released in Japan (PS1, PS2, PSP, PS3, Vita, PS4 and PS5), with cover art.

## View it

Open `site/index.html` directly in a browser, or serve it:

```sh
cd site && python -m http.server 8417   # http://127.0.0.1:8417
```

Features: pages of 10, 20 or 30 games, or "All" with scrolling (use the ← → keys to change page); a YouTube search link on every game, plus a second one using the Japanese title in the details panel; a tab for each platform with counts, search by title, alternate title, serial, publisher or developer (press `/`), sorting, a year filter, "with cover only" and "include demos" toggles, and a details panel per game with every edition, its serials and disc count. The filters are kept in the URL, so you can bookmark a view.

**My list:** press the bookmark under a game (or "Add to my list" in its details panel) to save games you want to try. The **My list** tab shows them; mark a game as tried from its details panel, and tried games move to the end. The list is saved in your browser (localStorage), so it stays across visits but not across browsers or devices. Use **Export** and **Import** on the My list tab to move it.

## Rebuild the data

```sh
python scripts/build_data.py
```

The script needs only the Python standard library. It writes `site/data/games.js`. Downloads are cached in `.cache/`; delete that folder to pull fresh data.

| Platform | Game list | Covers |
|---|---|---|
| PS1, PS2 | [niemasd/GameDB-PSX / PS2](https://github.com/niemasd) (NTSC-J) | [xlenore/psx-covers, ps2-covers](https://github.com/xlenore), falling back to [libretro-thumbnails](https://github.com/libretro-thumbnails) |
| PSP | niemasd/GameDB-PSP plus the Redump list from libretro-database | libretro-thumbnails |
| PS3 | [GameTDB](https://www.gametdb.com/PS3) (NTSC-J) | GameTDB |
| Vita, PS4, PS5 | English Wikipedia game lists (rows with a JP release date) | Wikipedia article images |

**Japanese titles** come from IGDB (below) where it has one. For other games the build looks up each release's serial in [Redump](http://redump.org)'s Japanese disc lists (PS1, PS2, PSP, PS3) and in GameTDB (PS3). For Vita, PS4 and PS5, it uses the title of the Japanese Wikipedia article that the game's English article links to. The Suruga-ya and Yahoo! Auctions links appear only for games with a Japanese title.

### IGDB enrichment (optional)

If IGDB credentials are set, the build also matches each game against [IGDB](https://www.igdb.com) by title and alternate names. It then adds:
- Japanese titles (日本語), which you can search;
- Japanese covers where IGDB has them, plus a fallback cover if the main one fails to load;
- missing Japanese release dates, publishers and genres;
- for PS3, Vita, PS4 and PS5: games IGDB lists as released in Japan that are missing from the base lists. Only main games, remakes, remasters and ports are added; DLC, bundles and packs are left out.

Put the credentials in a `.env` file in the project root (it is gitignored), or set them as environment variables:

```
IGDB_CLIENT_ID=...
IGDB_CLIENT_SECRET=...
```

IGDB responses are cached in `.cache/igdb_v2_platform_*.json` and `.cache/igdb_lineage.json`.

### Re-releases

Each game gets one card, under its **original** release. Its re-releases are listed under it:
- **Same platform:** discs, limited editions, and budget or reprint lines such as PlayStation the Best, PSone Books, "Konami the Best", Best Price and Reprint. Any edition dated 6+ months after the original also counts as a re-release.
- **Newer platform:** the same game re-released later, such as PS1 or PS2 Classics on PS3, PSP or Vita, Archives on PS4, and ports. This uses IGDB's port links and needs IGDB credentials. Only PS1, PS2 and PSP originals are matched this way, and the re-release must be at least a year later, so simultaneous multi-platform launches stay separate.

Cards with re-releases show a ↻ marker with the count and platforms. The details panel lists the original release first, then the re-releases. To also list a game under the newer platforms it was re-released on, turn on **Re-releases in platform tabs**. To open a game directly, use `index.html#open=<exact title>`.

Images are loaded from the source sites. A cover that is missing or fails to load is shown as a title placeholder.

### Known gaps
- Title matching between sources is by name, so a few games may be matched to the wrong IGDB entry or appear twice under different spellings.
- PSP: about 30% still have no cover, and many have no date. PS1 and PS2: about 10% have no date.
- IGDB counts "Portable" ports (e.g. *Princess Maker 4 Portable*) as ports, so they are listed as re-releases of the original rather than as separate games.

## Hosting on GitHub Pages

The site is static, so GitHub Pages can serve it as is.

1. Create an **empty public** repository on github.com (no README or license, so the first push goes through cleanly).
2. Push this project to it (`git remote add origin https://github.com/<you>/<repo>.git`, then `git push -u origin main`).
3. In the repository, open **Settings → Pages** and set **Source** to **GitHub Actions**.

`.github/workflows/pages.yml` then publishes the `site/` folder on every push to `main`. The site is served at `https://<you>.github.io/<repo>/`.

### Optional: weekly data refresh

`.github/workflows/update-data.yml` rebuilds the data every Monday. You can also run it from the **Actions** tab. If anything changed, it commits the new `games.js`, and the site redeploys.

To enable it, add two repository secrets under **Settings → Secrets and variables → Actions**: `IGDB_CLIENT_ID` and `IGDB_CLIENT_SECRET`. Without these secrets the job is skipped. It also refuses to commit a build that lost more than 5% of the games, for example because a source site was down. Never commit `.env`; it is gitignored.
