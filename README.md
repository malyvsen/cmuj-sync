# cmuj-sync

One-way calendar sync from UJ Collegium Medicum public schedules to Google Calendar.

The UJ CM schedule pages are hard to follow on a phone. This tool reads the public timetable and mirrors events into a Google Calendar, so the schedule shows up alongside everything else.

One-way only: edits in Google Calendar never flow back.

## Use

```sh
cmuj-sync fetch --source neurology-rozpis-wl-8-11
cmuj-sync parse --source neurology --group 8A
cmuj-sync push --source neurology --group 8A --dry-run
cmuj-sync push --source neurology --group 8A
```

## Google Calendar setup

Pushing needs a Google Cloud project with the Calendar API enabled and a Desktop-app OAuth client whose JSON is saved as `~/.config/cmuj-sync/credentials.json` (the `token.json` created on first run lives next to it; both stay local). The app stays in testing mode, so add your Google account under test users in the Cloud Console. Only the `calendar.events` scope is requested.
