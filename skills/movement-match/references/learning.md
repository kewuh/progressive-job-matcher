# How Movement Match learns

Movement Match scores every job honestly (`fitBase`, see `scoring.md`), then a small learning model nudges that score based on what the person actually does. Over a few weeks the list bends towards the kinds of roles that work for them.

## Where the signals come from

| Signal | How it's recorded | What it teaches |
|---|---|---|
| **Score arrows** on the dashboard (▲▼ moves 5 points, or click the score and type) | job `fitUser`, `fitEditedAt` | "This job deserves N points more or less." Strongest signal. |
| **Fit edits in the sheet** | daily run copies the Fit cell into `fitUser` (step 2) | Same as the arrows. |
| **Keep / Pass / stage moves** | job `status`, `movedAt`, `passReason`, `decision` | Kept or applied = a bit higher; passed = lower. |
| **Real application outcomes** found in Gmail (read-only) | `learning.outcomes[]` | Interviews = good; rejected without interview = aim differently. |

Jobs auto-archived by the daily run are *not* a "pass" signal. Undoing a decision on the dashboard restores the job's earlier `status` and clears `decision`, so it stops counting.

## The model (`scripts/fitlearn.py`)

Pure Python, no dependencies. A sparse ridge regression over simple features: seniority level, role family, the person's places (from `profile.places` or `profile.locationFilters`), organisation size, organisation name, source, salary band and title words.

```
python3 scripts/fitlearn.py train   --jobs-dir <jobs> --learning learning.json --profile profile.json --out model.json
python3 scripts/fitlearn.py predict --jobs-dir <jobs> --model model.json   --profile profile.json --out preds.json
```

- `<jobs>` is a folder with one JSON file per job (`id` included).
- Training targets: explicit edits `fitUser − fitBase` (weight 1); status moves shortlist +6, applied +8, interview +12, offer +15, passed −10; outcomes interviewed +10, offer +15, rejected without interview −8.
- It stays cautious while there's little data: the correction is multiplied by `confidence = n_eff / (n_eff + 8)` and capped at ±15 points. With a handful of examples, nudges are only a point or two.
- `preds.json` gives each job `{fitBase, delta, fit, reasons}`. `reasons` are the top factors pushing in the direction of the nudge, e.g. `"level: deputy director -0.5"`.

## Score fields on a job

- `fitBase`: Movement Match's own honest score. Never overwrite it once set, unless you deliberately re-score the job.
- `fitUser`: a score the person set themself; `null` or absent if they haven't. Never change it.
- `fitModelDelta`, `fitReasons`: the model's nudge and why.
- `fit`: what the dashboard and sheet show: `fitUser` if set, else `clamp(fitBase + fitModelDelta, 0, 100)`.

The dashboard shows a "Raised / Lowered N by your history" tag once a nudge reaches 2 points, and the job's details explain it in words.

## The `model` and `learning` docs

- `data/users/me/model`: `{version, trainedAt, nExamples, nEffective, counts, confidence, cap, weights, topUp[], topDown[]}`. The dashboard's "How it's learning" tab reads this.
- `data/users/me/learning`: `{updatedAt, outcomes[] {date, org, title, stage, result, level, orgType, family, location?, evidence}, fitEdits[] {date, jobId, title, org, from, to, via}, suggestions[]}`.
  - `stage` is one of `shortlisted | applied | interviewed | offer | passed | rejected_no_interview | not_selected_after_interview`.
  - `evidence` is the Gmail thread link, or "sheet" / "dashboard".
  - `suggestions` are plain-English profile changes for the person to approve (e.g. "Interviews are coming at manager level, not director level: consider ranking manager roles higher"). **Never edit the profile's prefs automatically.**

## Finding outcomes in Gmail (read-only)

Search since 2 days before the last run, excluding sent mail:

- confirmations: `("thank you for applying" OR "thanks for applying" OR "application received" OR "received your application" OR "your application for")`
- interviews: `(subject:interview OR "invite you to" OR "schedule a call" OR "next steps")` from employers, recruiters or applicant-tracking senders (greenhouse, lever, ashby, workable, jobvite, workday, bamboohr, rippling, smartrecruiters, calendly…)
- rejections: `("unfortunately" OR "not moving forward" OR "decided not to proceed" OR "other candidates" OR "regret to inform") (application OR candidacy OR role OR position)`

Skip anything that isn't about a job the person applied for (school admissions, shopping, banks, newsletters). Add each outcome once (match org + title + stage). Update the matching tracked job: confirmation → `applied`, interview → `interview`, rejection → `closed` with "Not selected (<date>)" in notes. Only ever move a job forward or close it. If an applied role isn't tracked, create it with source "Gmail: application confirmation".

During setup, offer a one-off backfill: search the last 3–6 months of mail the same way, so the model starts with real history.
