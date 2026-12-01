# Setting up Movement Match

Work through these steps with the user. Ask questions in small batches, propose sensible defaults, and keep moving. Setup usually takes 15–30 minutes.

## 1. Build the profile (the most important step)

Ask the user for:

1. **Their resume or LinkedIn summary.** Ask them to paste it or attach the file. If they keep resumes in Google Drive, you may read them (read-only) with their permission.
2. **What they want:** job types and titles, levels (be generous: include one level below and above), sectors and causes, salary floor if any.
3. **Where:** home city, whether remote is fine, any second cities. Ask if some places should score a bit lower.
4. **Dealbreakers:** e.g. no corporate marketing, no relocation, no fixed-term.
5. **Where their odds are best:** past interviews and rejections tell you a lot. If they've applied to jobs before, ask which ones got interviews. Small and mid-sized organizations often respond better than famous institutions.
6. **Pronouns**, and any personal topics the scan should never read about (e.g. medical, legal, immigration, family).

Write the profile doc (see `templates/profile.example.json`):

- `summary`: 150–300 words, specific, with numbers. This is what every job is scored against.
- `prefs`: locations, levels, must-haves, dealbreakers, best-odds organization types, and "BE EXPANSIVE" unless they want a tight list.
- `locations` (plain text) and `places`: 1–4 dashboard filter buttons, e.g. `{"key": "nyc", "label": "NYC or remote", "match": ["new york", "nyc", "brooklyn", "new jersey"], "remote": true, "default": true}`. `match` terms are lowercase; terms of 3 letters or fewer (like `dc` or `uk`) only match as whole words. Mark the home area `default: true` so the job list opens filtered to it.
- `queries`: 8–15 short search phrases covering their titles, skills and causes.

Show them the summary and prefs and ask them to correct anything.

## 2. Publish the dashboard

Publish `assets/dashboard.html` as a new artifact with the Artifact tool, with capabilities:

```json
{"db": {}, "user": {}, "sample": {}, "mcp": {"servers": [{"server": "<their web-search connector name>", "tools": ["web_search", "web_fetch"]}]}}
```

The dashboard calls a web-search connector named in the constant `SEARCH_SERVER` near the top of its script (default `"Parallel Search"`). If the user's search connector has a different name or different tool names, change that constant and the tool names in `fetchPages` and the search handler before publishing. If they have no search connector, publish without `mcp`; the daily run still works, only the "Find new jobs" button won't.

Then write the profile doc and an initial config doc (including `dashboardUrl`, the new artifact's link) to `data/users/me` with ArtifactData. Give the user the artifact link. All their data stays private to them: each person who opens a Movement Match dashboard only ever sees their own `data/users/<their id>` documents.

Until the profile is written, the dashboard shows a welcome screen telling the person to ask Claude to set them up.

## 3. Create the tracker sheet

Ask the user to create a blank Google Sheet (sheets.new), rename the first tab to `Jobs`, and paste you the link. Don't create it yourself: Movement Match only writes to a sheet the user made. Take the ID from the URL (between `/d/` and `/edit`).

Write the header row:

`Status, Fit, Title, Organization, Location, Salary, Posted, Closes (deadline), Still open?, Source, Found, Why it fits, Notes, Link, ID, Contacts`

(write it to `Jobs!A1:P1`). Save `sheetId`, `sheetTab` ("Jobs"), `sheetUrl` and `sheetColumns` in config. Tell them they can edit Status, Fit and Notes in the sheet, add their own rows (Title + Link, ID blank), and delete rows they don't care about; the daily run picks those changes up.

## 4. Choose sources

Start from a starter pack: `templates/starter-sources-us.json` and/or `templates/starter-sources-uk.json`, depending on where they want to work. Show them the boards, organisations and newsletters in the pack, let them drop any, fill in `{query}`/`{city}` placeholders with their own terms, and merge the rest into config. For each newsletter they want, tell them how to subscribe (`howToJoin`); add its sender to `config.email.jobListSenders` and an `emailLists` entry (`{match, name}`) once they've joined. Then go through `references/sources.md` with them for anything else:

- **Email:** which job newsletters, alerts and listservs they already get (or should sign up for). Record sender addresses and Google Groups addresses in `config.email`. Suggest a Gmail label (e.g. "Jobs") for anything else they want read.
- **Live boards:** organizations they'd love to work for. For each, find the careers page; if it's on Greenhouse, Lever, Ashby, Rippling or UltiPro, add it to `liveBoards` (these are read completely every day). Otherwise add it to `orgWatch` with its careers URL.
- **Watchlist pages:** job boards and searches for their field (`watch[]`).
- **Bluesky:** job-board and organization accounts in their field (`bluesky.handles`); accounts that only post jobs go in `announceAllHandles` too.
- **Filters:** set `filters.titleInclude`, `titleExclude` and `locationInclude` (regex fragments) to match their field and places. These only pre-filter live boards; scoring still decides.

Aim for 10–30 live boards and orgs to start. Tell them they can add more any time from the dashboard's **Sources** tab (Add a source), without asking you.

## 4b. Backfill application history (recommended)

With their permission, search the last 3–6 months of Gmail (read-only) for application confirmations, interview invitations and rejections, as described in `references/learning.md`, and record them in the `learning` doc. Show them the list and ask them to correct it. This gives the learning model real history from day one; past interviews are the best guide to where their odds are good.

## 5. Schedule the daily run

Create a daily scheduled task at a time that suits them (outside 6–9am US Pacific is less busy). Keep its prompt **short**, so improvements to this skill reach every run:

```
Run my Movement Match daily scan. Use the movement-match skill and follow references/daily-run.md exactly, including the ground rules in SKILL.md.
Dashboard: <artifact URL>
Person: <first name>, pronouns <pronouns>
Nobody is watching: work autonomously and end with a short summary.
```

If the scheduled task can't load skills, paste the full contents of `references/daily-run.md` and the ground rules into the prompt instead, with the dashboard URL at the top.

Which tool to use depends on where they run Claude:

- **Claude Code on the web / cloud session:** `create_trigger` (a fresh session each day is fine; all state is in the database).
- **Claude desktop app (Cowork):** a scheduled task in the app.
- **Anywhere else:** tell them to say "run my job scan" each morning.

If the scheduled task needs connectors (Gmail, Sheets, web search), make sure they're attached to it, and tell the user if any couldn't be. Save the time in `config.schedule`.

## 6. First run

Offer to run the daily scan now so they see results. Afterwards, walk them through the dashboard and the sheet, and ask what looks wrong: bad matches mean the profile or prefs need tightening; missing jobs mean a source is missing.

## 7. Optional: contacts

Offer to flag jobs where they know someone: they upload their LinkedIn data export and you follow `references/linkedin-contacts.md`. It takes about 10 minutes, mostly waiting for LinkedIn's email.

## 8. Optional: LinkedIn on their computer

If they use the Claude desktop app with Claude in Chrome and are signed in to LinkedIn, offer the browser scan in `references/linkedin-browser-scan.md`. It runs as a scheduled task on their own computer and adds rows to the sheet.
