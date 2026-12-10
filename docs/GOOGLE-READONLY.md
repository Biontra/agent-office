# Local read-only Google connection

The optional Mac profile reads the primary Google calendar and Gmail inbox via an
existing `gog` desktop authorization. It is disabled unless
`OFFICE_GOOGLE_READ_ACCOUNT` is set. It accepts read requests from loopback
only, rejects forwarded requests, and keeps the returned calendar and mail
data out of prompts, conversation storage, and browser caches.

Use a desktop OAuth client you control with the Calendar and Gmail APIs enabled.
Keep the JSON outside the repository with owner-only file permissions. Use this
specific named profile so an unrelated account or token is not silently reused:

```sh
gog --client=agent-office-readonly auth credentials set /path/to/private-client.json
gog --client=agent-office-readonly auth add you@example.com \
  --services=gmail,calendar --readonly --gmail-scope=readonly
OFFICE_GOOGLE_READ_ACCOUNT=you@example.com OFFICE_SCHEDULER=0 \
  uv run uvicorn ui.app:app --host 127.0.0.1 --port 8767 --no-proxy-headers
```

Do not put this profile behind a public tunnel or reverse proxy. The Gmail path
returns recent subjects and senders, not a full-message generated summary.
Calendar reads and Gmail queries cannot write into either Google account.
The normal product's model connection and other specialist workflows are
separate. Google may require consent again if the test authorization expires.

### Local source questions

In the private Google profile, short agenda and inbox questions use the
connected account without calling a model. An unspecified agenda day means
today in Istanbul; a singular most-recent inbox request returns one sender
and subject, not the message body.

Optional `OFFICE_LOCAL_READ_COURSE_DIR` and `OFFICE_LOCAL_READ_REPOS` supply
local-only lookups. The first points at the selected folder of PDF or text
notes and returns matching filenames and page numbers. The second is a
comma-separated list of local Git roots and returns verified repository names.
These lookups do not pass content to a model or substitute unrelated samples.
