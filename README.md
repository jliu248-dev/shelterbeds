# ShelterBeds

ShelterBeds is a web app for finding and holding emergency shelter beds near Santa Clara University. Shelter staff post their open beds, and people looking for a bed can hold one for 60 minutes. The app also includes an AI search that accepts requests in different languages.

**Live site:** https://shelterbeds-547685877202.us-west1.run.app

> **Status on November 30, 2026:** The public site works, but it's running an older version than `main`, and AI search isn't turned on there. See [Known limitations](#known-limitations). This is a class project, so please don't enter real personal information. If you need shelter in Santa Clara County, call or text **211**. In an emergency, call **911**.

Built for OMIS 107 at Santa Clara University by Akhil Chakka, Justin Liu and Satviki Gutta.

## Contents

- [Problem](#problem)
- [Features](#features)
- [Roles](#roles)
- [Workflows](#workflows)
- [Architecture](#architecture)
- [Back-end logic](#back-end-logic)
- [Local setup](#local-setup)
- [Configuration](#configuration)
- [Deployment](#deployment)
- [Testing](#testing)
- [Security review](#security-review)
- [Known limitations](#known-limitations)
- [Team contributions](#team-contributions)

## Problem

People looking for a shelter bed, and those helping them, may have to call or visit shelters one by one. Open beds change often, shelters have different rules, and a bed may be gone by the time someone arrives.

ShelterBeds puts shelter information and staff-reported bed counts in one place. A temporary hold sets a bed aside in the app while someone travels to the shelter. This only works if shelters take part and keep their counts current.

## Features

- **Shelter directory:** browse shelter details, reviews and directions without an account.
- **Bed counts:** staff manage groups such as "Men 18+" with total and open beds. Update times are shown in Pacific time.
- **Bed holds:** a seeker can have one active hold at a time. It lasts 60 minutes, and they can cancel it.
- **Check-in:** staff can check in people with active holds at their own shelter.
- **AI search ("Find a bed"):** type or say what you need. Claude identifies needs such as a pet or family size and replies in your language. Python code then finds matching shelters.
- **Distance sorting:** results can use the device's location. If a shelter has no exact map position, its city center is used when known, and the distance is marked `~`.
- **Reviews:** a seeker can post one review per shelter. Reviews don't show email addresses. They're labeled "Verified guest," but the app doesn't check that the reviewer stayed there.
- **Staff approval:** an admin approves staff accounts and can link each one to a shelter.

## Roles

| Role | How they get access | What they can do |
|---|---|---|
| **Visitor** | No account | View shelters and reviews |
| **Seeker** | Signs up and is approved automatically | View beds, use AI search, manage their own holds, and write or delete their own reviews |
| **Shelter staff** | Signs up, then waits for admin approval | View beds and use AI search. Once linked to a shelter, edit its details, manage its beds and check people in |
| **Admin** | First account is created with `seed_admin.py` | Approve staff, link them to shelters, manage any shelter, check people in and delete any review |

Nobody can sign up as an admin. Permissions are checked on the server, not just by hiding buttons.

## Workflows

**Staff setup**
1. A staff member registers, and their account starts as `pending`.
2. An admin approves the account and links it to a shelter.
3. The staff member adds bed groups and keeps the counts up to date.

**Holding a bed**
1. A seeker logs in and chooses an open bed from **Beds** or **Find a bed**.
2. The app creates a 60-minute hold and lowers the open count by one.
3. The hold ends in one of three ways:

| What happens | Hold status | Open beds |
|---|---|---|
| Staff check the person in | `confirmed` | Stay the same because the bed is being used |
| The seeker cancels | `cancelled` | Go up by one, but never above the total |
| 60 minutes pass | `expired` | Go up by one at the next cleanup, but never above the total |

Cleanup runs when someone opens a beds page or the server processes an AI search, so a bed may be released after the 60-minute mark.

**AI search**
1. The user types or says what they need and can choose to share their location.
2. Claude turns the request into structured needs.
3. Python checks those needs against shelter information and open beds.
4. The app shows up to five matches. Seekers without an active hold can hold a bed from the results.

## Architecture

```mermaid
flowchart LR
    U["User's browser"] -->|HTTPS| R["Google Cloud Run<br/>gunicorn and Flask"]
    R -->|SQLAlchemy| D[("Neon Postgres")]
    R -->|"Request text, when AI search is on"| C["Claude API"]
    G["GitHub Actions"] -->|"Tests and deploys main"| R
```

| Part | Technology |
|---|---|
| Web app | Python, Flask, Jinja, HTML and CSS, with JavaScript mainly for AI search |
| Database | Neon Postgres for the live app and SQLite for local development, using SQLAlchemy |
| Database changes | Alembic through Flask-Migrate |
| Login and forms | Flask-Login, Flask-WTF and Werkzeug password hashing |
| AI | Claude API, using `claude-opus-5-5` by default |
| Location and voice | Browser Geolocation API and Web Speech API |
| Hosting and deployment | Docker, Google Cloud Run and GitHub Actions |

### Project structure

```text
app/
  auth/         Registration, login and logout
  admin/        Staff approval
  shelters/     Shelter pages, editing, photos and reviews
  beds/         Bed counts and holds
  intake/       AI request handling and shelter matching
  main/         Home page and dashboard
  models/       Database tables
  templates/    HTML pages
  static/       CSS, JavaScript and images
  decorators.py Login, approval and role checks
migrations/     Database change history
tests/          Automated tests
config.py       App settings
```

### Data model

```mermaid
erDiagram
    SHELTERS ||--o{ BED_TYPES : has
    SHELTERS ||--o{ REVIEWS : receives
    SHELTERS o|--o{ USERS : employs
    BED_TYPES ||--o{ HOLDS : has
    USERS ||--o{ HOLDS : places
    USERS ||--o{ REVIEWS : writes
```

- `bed_types` stores groups of beds, not individual beds. The database requires `0 <= available <= total`.
- `users.shelter_id` links a staff member to their shelter.
- Bed group names must be unique within a shelter, and each user can write one review per shelter.

## Back-end logic

### From "Hold a bed" to confirmation

1. The browser sends `POST /beds/types/<id>/hold` with the session cookie and a CSRF token.
2. Flask checks the CSRF token, and the app releases any expired holds. It then checks that the user is an approved seeker.
3. `place_hold()` locks the user's row in Postgres and checks for an active hold, so double-clicking can't create two. SQLite doesn't support this row lock.
4. The app takes a bed with one conditional update:

   ```sql
   UPDATE bed_types
   SET available = available - 1
   WHERE id = :id AND available > 0;
   ```

   If it changes no rows, there are no beds left. This is designed to stop two people from getting the last bed.
5. The bed count and new hold are saved in the same transaction, so either both are saved or neither is.
6. The server redirects to **My holds**. Refreshing that page doesn't submit the hold again.

Canceling, checking in and expiring a hold only work while its status is `active`. This is designed to stop the same bed from being released twice. The code is in [`app/beds/holds.py`](app/beds/holds.py).

### From an AI request to shelter matches

```mermaid
sequenceDiagram
    participant B as Browser
    participant F as Flask server
    participant C as Claude API
    participant D as Database
    B->>F: POST /intake/match (text and optional location)
    F->>F: Check CSRF, login, approval, text, API key and rate limit
    F->>C: Send text, instructions and answer format
    C-->>F: Return language, needs, reply and translated labels
    F->>D: Release expired holds and load shelters and beds
    F->>F: Remove clear conflicts and sort matches
    F-->>B: Return reply and up to 5 matches
```

1. **Check the request:** text is required and limited to 1,000 characters. The app allows 10 requests per minute per session, but this limit can be bypassed (see [Security review](#security-review)).
2. **Understand it:** [`app/intake/ai.py`](app/intake/ai.py) asks Claude for a fixed answer format. The app doesn't add account details, device location or shelter data, but the person's text may contain personal information.
3. **Find matches:** [`app/intake/matching.py`](app/intake/matching.py) uses regular Python rules:
   - It removes full bed groups and clear conflicts with gender, age or family needs. If someone has a pet, it also removes shelters that don't allow pets.
   - It keeps unclear matches, such as when the person's gender is unknown.
   - If someone has a pet, pet-friendly shelters come first. Results are then sorted by distance, if available, and number of open beds.
4. **Show the results:** shelter names and bed counts come from the database, not Claude. The browser adds results as text, not HTML. If Claude flags a safety concern, the page shows 911 and 988.

**Errors:** Claude connection, rate-limit and API errors show a message suggesting the user try again, browse beds or call 211, depending on the error. Each attempt can take up to 30 seconds, with up to two retries. Regular bed browsing and holds don't depend on Claude.

## Local setup

You'll need Git and Python. **Python 3.14** is recommended because the tests and Docker image use it. Python 3.9 doesn't work with some of the required packages.

1. Download the project and create a virtual environment:

   ```bash
   git clone https://github.com/jliu248-dev/shelterbeds.git
   cd shelterbeds
   python3.14 -m venv .venv
   source .venv/bin/activate
   ```

   In Windows PowerShell, use these for the last two commands:

   ```powershell
   py -3.14 -m venv .venv
   .venv\Scripts\Activate.ps1
   ```

2. Install the packages and create your settings file:

   ```bash
   pip install -r requirements-dev.txt
   cp .env.example .env
   ```

3. Generate a secret key:

   ```bash
   python -c "import secrets; print(secrets.token_hex(32))"
   ```

   In `.env`, use it for `SECRET_KEY`. Also set your own `ADMIN_EMAIL` and `ADMIN_PASSWORD`. Leave `DATABASE_URL` blank to use SQLite. **Don't commit `.env`.**

4. Create the database, admin account and starting shelters:

   ```bash
   flask db upgrade
   python seed_admin.py
   python seed_shelters.py
   ```

5. Start the app:

   ```bash
   flask run --port 5001
   ```

6. Open http://127.0.0.1:5001. Port 5001 avoids a common conflict with AirPlay on Macs.

The starting data has seven shelters but **no bed groups**. To try holds, log in as the admin, open **Beds**, choose **Manage beds** for a shelter and add a group. Then register as a seeker. Only use made-up bed counts locally.

AI search needs your own Claude API key in `.env`, and searches may cost money. Set a spending limit first, then restart the app after adding the key. Voice input works in browsers that support the Web Speech API, such as Chrome, Edge and Safari.

## Configuration

Local settings go in `.env`. For the live app, GitHub Actions passes the app's secrets to Cloud Run. Never put real values in the code, README, screenshots or commits.

| Variable | Purpose | Local | Live app |
|---|---|---|---|
| `FLASK_APP` | Tells Flask which app to run | `wsgi.py` | Set in Docker |
| `APP_ENV` | Sets the environment; production requires a secret key and HTTPS-only cookies | `development` | `production` |
| `SECRET_KEY` | Signs login sessions and CSRF tokens | Recommended; an insecure default is used if blank | Required |
| `DATABASE_URL` | Database connection | Leave blank for SQLite | Needed to save data in Postgres; **the app doesn't enforce this** |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | Used by `seed_admin.py` to create an admin | Needed for that script | Not needed by the running app |
| `ANTHROPIC_API_KEY` | Turns on AI search | Optional | Optional |
| `INTAKE_MODEL` | Changes the Claude model | Optional | Optional; not set by the deploy workflow |
| `INTAKE_USER_HOURLY_LIMIT` | AI searches allowed per user per hour | `5` | Optional |
| `INTAKE_USER_DAILY_LIMIT` | AI searches allowed per user per day | `15` | Optional |
| `INTAKE_SITE_DAILY_LIMIT` | AI searches allowed across the whole site per day, to cap API spend | `100` | Optional |
| `UPLOAD_FOLDER` | Changes where photos are saved | Optional | Optional; the default location is temporary |
| `PORT` | Port used by gunicorn | Not used by `flask run` | Set by Cloud Run; Docker defaults to `8080` |

## Deployment

**Public URL:** https://shelterbeds-547685877202.us-west1.run.app

The deployment workflow is in [`.github/workflows/ci-cd.yml`](.github/workflows/ci-cd.yml):

1. Every pull request runs the tests.
2. Every push or merge to `main` runs them again.
3. If they pass, GitHub Actions deploys the `shelterbeds` service to Cloud Run in `us-west1`.
4. When a container starts, it runs `flask db upgrade`, then starts gunicorn. If the database update fails, the app doesn't start.

### First-time setup

1. Create a Neon Postgres database.
2. Create a Google Cloud project with billing turned on. Enable the Cloud Run, Cloud Build and Artifact Registry APIs.
3. Create a service account for GitHub Actions with permission to deploy from source. Give it only the access it needs. See Google's [source deployment guide](https://cloud.google.com/run/docs/deploying-source-code).
4. In GitHub, go to **Settings → Secrets and variables → Actions** and add:

   | Secret | Value |
   |---|---|
   | `GCP_SA_KEY` | Service account key in JSON format |
   | `SECRET_KEY` | New random value, different from your local one |
   | `DATABASE_URL` | Neon connection string |
   | `ANTHROPIC_API_KEY` | Optional Claude API key; leave it out to keep AI search off |

   **Before adding the Claude key, fix the AI usage limits and set a spending limit.** Delete any downloaded copy of the service account key after saving it in GitHub. The workflow doesn't name a Google Cloud project, so make sure the key belongs to the right one.

5. Merge a pull request into `main` and wait for both the test and deploy jobs to pass. The first deployment creates the tables when it starts.
6. Add the first admin and shelters from a trusted computer. Temporarily set the live `DATABASE_URL`, `ADMIN_EMAIL` and a strong, unique `ADMIN_PASSWORD` in `.env`. **These scripts change the live database, so double-check the connection first:**

   ```bash
   python seed_admin.py
   python seed_shelters.py
   ```

   Remove the live values from `.env` right away. Running the scripts again won't create duplicates. They also won't reset the password for an existing admin.

### After each deployment

1. Open the URL from the deploy job and check that it matches the public URL.
2. Check for a visible change from the new version. **A passing deploy job doesn't prove that visitors are seeing it.**
3. In Cloud Run, check which revision gets the traffic. If there's a problem, check the logs.
4. Test the home page, shelter list and login.

**Be careful with rollbacks:** an older version may not start if the database has a migration it doesn't recognize. We reproduced this on SQLite. Check for database changes first. If there are any, deploy a fix that keeps the migration files.

## Testing

Run the automated tests:

```bash
python -m pytest -v
```

**Result on November 30, 2026: all 35 test cases passed** on commit `2251975`, using Python 3.15.2. GitHub Actions uses Python 3.14, and its tests also passed for that commit. The tests use temporary in-memory databases and fake AI responses, so they don't change live data or cost money.

### Automated tests

| Area | Cases | What they check |
|---|---:|---|
| [Holds](tests/test_holds.py) | 10 | Holding, full beds, the one-hold limit, canceling, check-in, expiry, missing holds and permissions |
| [AI search](tests/test_intake.py) | 25 | Matching, pets, distance, location privacy, bad input, access, API errors and the normal rate limit |

### Extra scenario checks

We used Claude Code to run these checks with temporary scripts and in-memory SQLite databases on November 30, 2026. The scripts aren't part of the automated tests. CSRF protection was turned off for most checks and tested separately.

| Scenario | Result |
|---|---|
| Register as a seeker or staff member | **Pass:** seekers are approved, and staff are pending |
| Change the form data to register as an admin | **Pass:** rejected |
| Use a short password, invalid email or existing email | **Pass:** rejected |
| Open Beds as pending staff | **Pass:** redirected to the dashboard |
| Approve staff and link them to a shelter as an admin | **Pass** |
| Open an admin page or approve staff as a seeker | **Pass:** blocked with 403 |
| Edit another shelter, or update or delete its beds, as staff | **Pass:** blocked with 403 |
| Place a hold as staff | **Pass:** blocked with 403 |
| Enter more open beds than the total | **Pass:** rejected |
| Reuse a bed group name with different capitalization | **Pass:** rejected |
| Have two seekers try for the last bed, one after the other | **Pass:** only one hold was created, and the count stayed at 0 |
| Delete a bed group with an active hold | **Pass:** blocked |
| Post a second review or delete someone else's review | **Pass:** both blocked |
| Put a script in a review | **Pass:** shown as text, with no email displayed |
| Upload a fake image or one over 5 MB | **Pass:** both rejected |
| Use a `javascript:` website link | **Pass:** rejected |
| Send a login form without a CSRF token | **Pass:** rejected with 400 |
| Use a login redirect to another website | **Pass:** ignored; a link within the app still worked |
| Start in production without `SECRET_KEY` | **Pass:** the app refused to start |
| Reuse an old cookie to get around the AI limit | **Fail:** the request was allowed |
| Reuse a copied login cookie after logging out | **Fail:** the copied cookie still worked |
| Delete a user who has holds directly from the database | **Fail:** blocked because each hold must have a user |
| Start the version before AI search after the newest migration | **Fail:** `Can't locate revision` |

### Live site checks

We checked the live site without logging in on November 30, 2026, at about 8:45 p.m. Pacific time.

| Check | Result |
|---|---|
| Home page, shelter list, one shelter page, login and registration | **Pass:** all returned 200 |
| Unknown page | **Pass:** returned 404 |
| Dashboard, beds, holds, AI search, shelter editing and admin approval pages | **Pass:** all redirected to login |
| Session cookie | **Pass:** marked `Secure`, `HttpOnly` and `SameSite=Lax` |
| First home page load | **Slow:** about 31.6 seconds; the cause wasn't confirmed |
| Two later home page loads | **Pass:** about 0.3–0.4 seconds each |
| Matches the newest version of `main` | **Fail:** the PR 4 footer and PR 6 CSS fix were missing |

### Not tested

- Real Claude responses, including translation and safety concern detection
- Truly simultaneous holds, or our automated tests and scenario checks on Postgres
- Browser layout, voice input or accessibility with automated tests
- Features that require login on the live site during these checks
- Heavy traffic, backups and restoring data

## Security review

This is a student review using Claude Code to inspect the code, run the checks above and search the Git history. **It isn't a professional security audit.** We didn't review Google Cloud or Neon account settings or scan packages for known vulnerabilities.

### Protections in place

- **Passwords:** stored as salted scrypt hashes, not plain text.
- **Permissions:** checked on the server. Logged-out users couldn't open protected pages or use any of the 10 protected actions we tested.
- **Forms:** CSRF protection covers changes, and input is checked on the server.
- **Database queries:** SQLAlchemy uses query parameters to help prevent SQL injection.
- **Displayed text:** Jinja escapes user text, and AI results are added as text instead of HTML.
- **Photos:** the app checks the size, extension and first bytes of each file, then gives it a random name. These checks don't guarantee that the file is a safe, complete image.
- **Cookies:** the session cookie is hidden from JavaScript and only sent over HTTPS in production.
- **Secrets:** real values are kept out of Git. We searched the Git history up to November 30 for common types of keys and database passwords. We found only a placeholder database address, but this can't prove there are no secrets.

### Findings

None of these issues has been fixed yet. The risk levels are our estimates.

| Risk | Finding | Planned fix |
|---|---|---|
| **High** | The AI limit is stored in a cookie and can be bypassed. Anyone can create a seeker account without verifying their email, which could lead to unexpected API costs. | Keep AI search off on the live site until there are per-account and IP limits on the server, a daily cap and an API spending limit. |
| **High** | Hold history can connect an email address to a shelter stay. There's no data retention policy or way for users to delete their accounts. | Limit database access, add access logs, set retention rules and build safe account deletion. |
| **Medium** | Failed logins aren't limited, and there's no two-step login or password reset. | Limit login attempts, add secure password resets and require two-step login for staff and admins. |
| **Medium** | A copied session cookie can still work after logout. "Remember me" cookies last up to a year. | Use sessions that can be canceled on the server and shorten the "Remember me" period. |
| **Medium** | GitHub uses a long-lived Google Cloud key, and app secrets are passed as regular Cloud Run environment variables. | Use Workload Identity Federation and Google Secret Manager. |
| **Medium** | `main` doesn't require reviews or passing tests before a merge. | Turn on branch protection. |
| **Low** | The app doesn't set some recommended browser security headers, such as a Content Security Policy. | Add and test those headers. |
| **Low** | There's no history of who changed bed counts, shelter details or staff approvals. | Add an audit log. |
| **Low** | One package, `psycopg[binary]`, has no set version, and packages aren't scanned for known vulnerabilities. | Set its version and add a package scan to GitHub Actions. |

**Privacy:** we don't save device location or AI request text in our database. Location is sent to our server for that search. When AI search is on, the request text is sent to Anthropic, which has its own data policies. Some browsers may also send voice audio to their speech service. The app should explain this before users submit a request.

**If a key leaks:** cancel it with the service that issued it, create a new one, update the GitHub secret and redeploy. Then check for unusual activity. Deleting the key from Git isn't enough.

## Known limitations

### Live site

- **Older version:** on November 30, the live CSS and JavaScript matched PR 5, even though the deploy jobs for PRs 4 and 6 had passed. Someone with Google Cloud access needs to check the project and revision traffic. We haven't confirmed the cause.
- **Emergency banner:** the live site doesn't have the PR 6 fix. If AI search were turned on, the 911/988 banner could appear after every successful search. **Keep AI search off until the fix is live.**
- **AI search is off:** the live page said the assistant wasn't set up when we last viewed it while logged in on November 30. Regular browsing and holds don't need AI.
- **Reliability:** earlier on November 30, the site returned 500 and 503 errors. It's back up, but we haven't confirmed the cause. The first page load can also be slow.
- **Temporary photos:** uploaded photos can be lost when Cloud Run replaces a container. They should be moved to cloud storage.
- **Database setting:** if `DATABASE_URL` is missing, the live app uses temporary SQLite storage, so data can be lost.
- **Testing and monitoring:** we don't have a staging site or automatic alerts. Running database updates at startup can stop the app from starting and make rollbacks harder.

### App

- **Bed counts:** they depend on staff updates. If staff save a count while someone places a hold, they can overwrite the new count.
- **After check-in:** when someone leaves, staff must update the bed count themselves.
- **Hold expiry:** cleanup only runs when someone opens a beds page or the server processes an AI search. There's no background timer.
- **Hold history:** deleting a bed group also deletes its past holds. We don't save the check-in time.
- **Matching:** it uses shelter descriptions and bed group names, so it can't confirm eligibility. Group size and accessibility needs are identified but aren't used for matching.
- **Shelter data:** the starting data has no exact map positions or pet policies. Shelter details were checked against public sources on November 9, 2026, and may have changed.
- **AI mistakes:** Claude may misunderstand a request or miss an emergency. The 911/988 banner isn't a replacement for emergency help. Some invalid AI responses may also cause a general server error.
- **Missing features:** there are no email notifications, caseworker accounts or connections to shelter systems. Staff can't be rejected or removed through the app.

## Team contributions

| Member | Main contributions | Pull requests |
|---|---|---|
| **Akhil Chakka** | Bed and hold database tables, beds page, staff bed management and Pacific time display. Also AI search, including location, voice, matching and its 25 test cases, plus the hidden alert fix. | Opened [2](https://github.com/jliu248-dev/shelterbeds/pull/2), [5](https://github.com/jliu248-dev/shelterbeds/pull/5) and [6](https://github.com/jliu248-dev/shelterbeds/pull/6). Tested and merged [3](https://github.com/jliu248-dev/shelterbeds/pull/3). Merged [1](https://github.com/jliu248-dev/shelterbeds/pull/1) and [4](https://github.com/jliu248-dev/shelterbeds/pull/4). |
| **Justin Liu** | Repository and app base, including login, roles, admin approval, shelter pages, reviews, photos, design, starting data and Docker. Also the Postgres driver, GitHub Actions and Cloud Run deployment workflow. | Opened [1](https://github.com/jliu248-dev/shelterbeds/pull/1) and [4](https://github.com/jliu248-dev/shelterbeds/pull/4). Merged [6](https://github.com/jliu248-dev/shelterbeds/pull/6). |
| **Satviki Gutta** | Placing, canceling and expiring holds, the My holds page, staff check-in and 10 hold test cases. Also found the time zone bug while reviewing PR 2. | Opened [3](https://github.com/jliu248-dev/shelterbeds/pull/3). Reviewed and merged [2](https://github.com/jliu248-dev/shelterbeds/pull/2). Merged [5](https://github.com/jliu248-dev/shelterbeds/pull/5). |

Justin's commits appear as `Ana` and `jliu248-dev`. PR 4's footer commit is listed under `Claude`. Commit counts don't show how much work each person did because the size of each commit varies.

**AI use:** Claude Code wrote most of the code from our prompts. We also used it for debugging, tests, security checks and documentation, including this README. We chose the features, divided the work and used pull requests to combine our changes. The app's optional AI search uses the Claude API, which is separate from Claude Code.
