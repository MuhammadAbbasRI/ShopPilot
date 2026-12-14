# server
Owner: Abdul Hannan
The one app that joins every part, the Docker image, and the test server that updates on every push.

## How it works
We all work from different places and internet connections, so the server does not run on anyone's
laptop. It runs on Azure and has one public address that works from anywhere: for Meta's WhatsApp,
for the dashboard, and for all our phones.

```
your laptop ──git push──> GitHub ──GitHub Actions──> tests ──> Docker image ──> Azure test server
(localhost:8000)                                                                https://<name>.azurewebsites.net
```

1. Build and test your part on your own laptop.
2. `git pull`, then `git push` to `main`.
3. GitHub Actions runs the tests. If they pass, it builds the Docker image and puts it on Azure.
4. About 2 minutes later, `https://<test server>/health` shows your commit id under `version`.
   If the tests fail, nothing is deployed and the old version keeps running. The Actions tab shows what failed.

## Run it on your laptop
From the repo root (not from inside a folder), once:
```
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
```
Then every time:
```
.venv\Scripts\activate
py -m uvicorn server.main:app --reload --port 8000     # open http://localhost:8000/health
py -m pytest                                           # run the tests
```
WhatsApp settings go in a `.env` file in the repo root (it is in .gitignore, never push it).
Without them the bot is switched off and `/health` says which settings are missing.

## Adding your part
- Mount your FastAPI app or router in `server/main.py`, as the bot is mounted at `/bot`.
- Import with the folder name, because the server runs from the repo root: `from bot.messages import msg`,
  not `from messages import msg`.
- Add the libraries you need to `requirements.txt`, with their version.
- Put your tests in a `tests` folder inside your part and add that folder to `testpaths` in `pytest.ini`.
- Secrets (tokens, passwords, keys) never go in the repo. They go in Azure as App Settings (step 4 below).

## One-time Azure setup
Do these in order. Steps marked **Sarab** need the repo owner, because only the owner of a personal
repo can change its settings and secrets.

1. **Anyone with push access:** push this folder to `main`. The *Test and deploy* action runs, builds the
   image and saves it in GitHub Packages. The deploy step is skipped until step 6.
2. **Sarab:** on GitHub, open the profile page, *Packages*, *shoppilot*, *Package settings*,
   *Change visibility*, set it to **Public**. Azure can then pull the image without a password.
   The image holds no secrets, and the repo is public already.
3. **Hannan, in the Azure portal with Azure for Students:** *Create a resource*, *Web App*.
   - Resource group: new, `shoppilot`
   - Name: `shoppilot-test` (or any free name)
   - Publish: **Container**, Operating System: **Linux**
   - Region: the nearest one Azure for Students allows (for example Central India or UAE North).
     If it refuses a region, pick another.
   - Pricing plan: **Basic B1**, about USD 13 a month from the student credit. Free F1 may not offer
     containers, and it sleeps when idle, which would make WhatsApp replies slow.
   - Container tab: Image source **Other container registries**, Access type **Public**,
     Registry server URL `https://ghcr.io`, Image and tag `sarab-rehman-1918/shoppilot:latest`.
   - Create, then open the app's URL and add `/health`. It should say `"status": "ok"`.
4. **Hannan:** in the web app, *Settings*, *Environment variables*, *App settings*, add
   `WEBSITES_PORT` = `8000`, then *Apply*. Under *Configuration*, *General settings*, turn
   **Always on** on, and turn **SCM Basic Auth Publishing Credentials** on. Save.
5. **Hannan:** *Overview*, *Download publish profile*. This file is a password: do not push it or
   paste it in a group chat. Send it to Sarab directly and delete your copy after step 6.
6. **Sarab:** on GitHub, repo *Settings*, *Secrets and variables*, *Actions*:
   - *Secrets* tab, new secret `AZURE_WEBAPP_PUBLISH_PROFILE`, paste the whole publish profile file.
   - *Variables* tab, new variable `AZURE_WEBAPP_NAME` = the web app name from step 3.
7. **Anyone:** *Actions*, *Test and deploy*, *Run workflow* on `main` (or just push). The deploy step
   now runs and waits until `/health` shows the new commit.
8. **Hannan:** *Cost Management*, *Budgets*: add a budget of USD 30 for the subscription with an email
   alert at 80%, so the student credit never runs out by surprise.

## WhatsApp on the test server (Sarab, Week 2)
Add `WA_VERIFY_TOKEN`, `WA_APP_SECRET`, `WA_ACCESS_TOKEN` and `WA_PHONE_NUMBER_ID` as App Settings
(step 4). `/health` then shows `"bot": "on at /bot/webhook"`. In the Meta app, set the callback URL to
`https://<test server>/bot/webhook`.

## When something goes wrong
- Red cross in the Actions tab: open the run, then the step that failed. Usually a test, or a library missing
  from `requirements.txt`.
- `/health` shows an old version: in Azure, *Log stream* shows why the new container did not start.
- Bot is `off`: one of the WA_ App Settings is missing or empty. `/health` names it.
