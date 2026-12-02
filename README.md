# cmuj-sync

One-way calendar sync from UJ Collegium Medicum public schedules to Google Calendar.

The UJ CM schedule pages are hard to follow on a phone. This tool reads the public timetable and mirrors events into a Google Calendar, so the schedule shows up alongside everything else.

One-way only: edits in Google Calendar never flow back.

## Use

Put your identity in `.state/student.yaml`:

```yaml
year: IV
group: 8A
# Whole ćwiczeniowa group union ("8.1") or one Podgrupa ("8.1.1"); quote it.
# Omit when no covering Interna source.
interna_subgroup: "8.1"
```

```sh
cmuj-sync run --dry-run
cmuj-sync run
```

## Google Calendar setup

Pushing needs a Google Cloud project with the Calendar API enabled and a Desktop-app OAuth client whose JSON is saved as `.state/credentials.json` in the repo root (the `token.json` created on first run lives next to it; both stay local via `.gitignore`). The app stays in testing mode, so add your Google account under test users in the Cloud Console. Runs use (and create if needed) a `CMUJ` calendar by default; `--calendar-id` overrides it. The full `calendar` scope is requested, so existing users re-auth once on next run.

## Local schedule files

Some departments share schedules by direct send instead of a public link. Drop such exports into the gitignored `data/<academic-year-with-dashes>/<subject-slug>/` folder (e.g. `data/2026-2027/neurologia/rozpis-wl-1-2.xlsx`, originally `Rozpis zajęć z grupami WL 2 i 1 (4).xlsx`) and pin them with a `file:` registry URL. A missing local file only fails the groups that file covers.
