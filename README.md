# CoD Team Scheduler

A Discord practice scheduler for four players, an optional coach and a team manager. The manager can open `/manager` to see who has supplied a baseline, what time off affects this week, and which practice blocks have enough players. Players enter their own hours inside Discord. A single bot application can serve multiple teams.

## Start here, Tyler

Use your **personal test server first**. You can create the application, invite it, open the wizard and preview branding by yourself. To test by yourself, open **Roster and access** and select **Use my account for all four**. The wizard fills all four player roles with your Discord account and sets you as manager if the manager list is empty. Leave the coach empty, review and activate. Run **/setup** once, choose a Scrims window and open **/schedule**. In this mode, your one baseline and any time off apply to all four slots. The schedule identifies this as a solo test. To switch to a real team, use **/admin roster** to assign four different players and save the reviewed roster.

**First milestone:** create the application and copy its Application ID. This number identifies the app in its invite link. The bot token is a separate credential that belongs in the host's secret settings.

### 1. Create your Discord application

1. Sign in to the [Discord Developer Portal](https://discord.com/developers/applications) using the account that manages your test server.
2. Choose **New Application**, enter **CoD Team Scheduler**, and click **Create**. On **General Information**, copy **Application ID**. You can share that number to get a ready-made invite link.
3. Under **Bot**, choose a neutral icon if you have one. Leave all three privileged gateway intents off. The bot receives guild events, reads the IDs returned by Discord's member picker, and can fetch a single guild member by ID. Its gateway configuration only requests the ordinary Guilds intent.
4. Leave **Interactions Endpoint URL** empty. The running worker receives commands over Discord's gateway connection.

The application's global username and avatar are shared across installations. The wizard gives each team its own nickname, embed name, colour, logo and footer. If an external image disappears, the team name and schedule text remain readable. Change the logo to **server** to use the server icon.

### 2. Invite it to your personal server

1. On the application's **Installation** page, enable **Guild Install**. Choose **Discord Provided Link**.
2. Under **Default Install Settings → Guild Install**, select the scopes **bot** and **applications.commands**.
3. Select **View Channels**, **Send Messages**, **Embed Links**, **Attach Files**, **Read Message History**, **Use Application Commands** (sometimes shown as **Use Slash Commands**), and **Change Nickname**. Change Nickname lets the bot set its own team nickname. The bot does not need Administrator.
4. Save. Copy the **Install Link**, open it in the browser, choose **Add to Server**, select your personal server, and authorize. The same link works later for Vanity X. If your server is missing from the list, check that you are signed in with the account that owns it or has Manage Server there.

You should see the bot in the member list. **Offline** is expected until the host starts it. Commands are registered when the worker signs in. Discord's [installation walkthrough](https://docs.discord.com/developers/quick-start/getting-started) shows the portal screens.

### 3. Put the bot online with Railway

The stack is Python 3.12, discord.py, and SQLite on a persistent volume. Python provides timezone handling and can render the later image grid. For a pilot, one worker and one attached database volume keep deployment and backups simple.

The proposed always-on host is **Railway Hobby**. Its base is **US$5/month with $5 of usage included**. Usage above that increases the bill. Choose this plan when you are ready for hosting charges. [Railway pricing](https://docs.railway.com/pricing)

1. Download this package, right-click the ZIP on Windows and choose **Extract All**. Open the folder containing `Dockerfile`, `bot.py` and `README.md`.
2. Sign in to [GitHub](https://github.com/new), create a **private** repository called `cod-team-scheduler`, and choose **uploading an existing file** on the new repository's page. Drag in the extracted files and the `tests` directory. Keep `Dockerfile`, `requirements.txt`, `railway.toml`, and the Python modules at the repository root. Use **Commit changes**. Upload the source files only. The example environment file contains empty variable names.
3. Sign in to [Railway](https://railway.com/dashboard). Create a project and choose **Deploy from GitHub repo**. Give Railway access to this repository and select it. Railway detects the Dockerfile. If an initial run stops before you configure the token and volume, continue below.
4. In the project canvas, add a **Volume**, attach it to the scheduler service, and enter **/data** for its mount path. In the service's **Variables**, add `DATABASE_PATH` with value `/data/scheduler.sqlite3`. This file holds every team's settings across deployments. Keep one service replica attached to the volume. [Railway volumes](https://docs.railway.com/volumes/reference)
5. Have the service's **Variables** page open. In the Discord portal, open **Bot → Reset Token**, complete the account verification if prompted, then copy the token directly into a Railway variable named `DISCORD_TOKEN`. Keep it out of chat, source files and screenshots.
6. Apply the staged changes and choose **Deploy**. Keep **Serverless / App Sleeping** disabled. The bot is a persistent worker and needs no public domain or HTTP port. The Docker build runs the included tests before the worker starts.
7. Open the latest deployment's logs. Look for **Online in 1 server(s).** If you hosted before inviting, it can initially say **0**. In Discord open your server, check the bot's status and type `/setup-server`. Seeing the private **Team identity** screen verifies that a real interaction reached the running worker.

### 4. Set up your test team in Discord

1. Create a private text channel, for example **#practice-schedule**. Give the roster and staff access. Give the bot View Channel, Send Messages, Embed Links and Attach Files in that channel. People who can read the channel can read a summary you deliberately post there.
2. As server owner or admin, run **/setup-server**. Pick the test team name and optional short name. Select colours, logo, footer and nickname. View the sample schedule header before continuing.
3. Use the member picker for the four players. Assign the current roles Main AR, Flex, Entry SMG and Support SMG. You can assign a separate coach account or leave the slot empty. Choose a manager, who may be a player, the coach or a separate staff member. Optionally designate additional bot admins. Duplicate player roles require an extra confirmation.
4. Pick the scheduling channel, team timezone, start of week, slot length and reminder settings. Thirty-minute slots are a good starting point. The reminder settings are saved for Phase 2. You can test a message manually in Phase 1.
5. Review the complete configuration and choose **Activate scheduler**. Verify the branded welcome message and bot nickname. If the bot reports a nickname permission issue, grant **Change Nickname** to the bot role and save the branding again.
6. Each assigned person runs **/setup** in the chosen channel. Each chooses their timezone, days, local start/end times and activities, reviews their normal week and presses **Save baseline**. The wizard supports one starting window per selected day. Use **/baseline add** for extra windows. Re-running personal setup replaces that member's normal week after review.
7. Open **/manager**. Look for the assigned accounts and their roles, missing baselines, ranked windows, coach status and the recommended next action. **/reminders test** posts a manual test message mentioning this team's pending members. Its buttons open private baseline or time-off flows. The manual nudge sends a DM to each member still pending and reports delivery failures.

### 5. Verify a real practice window

For the multi-person example below, use four distinct players and a coach. Use a day still ahead in the current team week, or use **/schedule week:next** if it is the last day of the week. This example assumes everyone enters the times in the same timezone.

| Enter in Discord | What you should see |
| --- | --- |
| All four players enter 7–10 p.m. for Scrims. Coach enters 8–9 p.m. | The day view shows 4/4 projected players throughout, with coach coverage changing at 8 and 9. Attendees show baseline, unconfirmed. |
| Entry SMG runs /out for 8–9 p.m. with a private test reason. | That hour drops to 3/4, names Entry SMG as missing, and shows the coach separately. Other hours retain their four players. |
| Manager posts the summary. A player opens /who and selects the same day and activity. | Team views show counts, roles, coach status and time-off dates. The private reason appears only in the authorized personal time-off view. |
| Entry SMG cancels the entry in /timeoff. | A fresh /schedule or /manager restores the overlap. |
| Someone outside the roster and staff runs /schedule. | Their command receives a private access refusal. |
| Restart the Railway service with its volume attached. | The roster, branding, baselines and remaining time off survive. |

Once your personal test passes, invite the **same application** to Vanity X. Use **/setup-server** there to enter its actual branding, scheduling channel, four current player roles, manager and coach if applicable. Ask the team to confirm any role changes. Repeat the checks and change the personal server's colour. Verify that a fresh Vanity X embed still uses Vanity X's own colour and roster. This two-server sign-off is the gate for automated weekly confirmations and reminders.

## Commands for everyday use

| Command | What it does |
| --- | --- |
| /setup | Set the member's timezone and normal week. |
| /baseline view, add, edit, remove | View normal hours, maintain multiple windows per day, or remove a day's windows to mark it unavailable. Discord shows the subcommands when you type /baseline. |
| /out, /timeoff | Enter future dates, full days or partial hours. Review, edit or cancel privately. Managers and admins can use the optional member picker to correct a roster member's entry. |
| /schedule | Open a private week overview with the strongest block per day for the selected activity. Choose a day for all blocks. Use week:next for the coming week and public:True to post the overview. |
| /who | Open today's detailed blocks, then choose any day and practice type. Each block lists players, missing roles and coach coverage. |
| /manager | See pending members, missing baselines, this week's time off and upcoming windows. Send manual nudges or post a weekly summary. |
| /admin status | Review server activation, branding, configuration, member responses and schedule. |
| /admin branding | Change the team name, logo, colours, footer or nickname. Preview before saving. |
| /admin activities | Add, rename, recolour, deactivate or remove activities. Set playing quorum, coach requirement and typical duration. Saved windows protect an activity from deletion. |
| /admin roster | Replace a player or coach, move a role, or change manager access. Review the complete lineup before saving. Past assignments and member availability are retained. |
| /reminders settings, /reminders test | Change the channel or scheduling defaults, or send one branded test post. Discord shows both choices under /reminders. |
| /setup-server | Resume first-run setup or revise an existing configuration. Active settings stay in use until the draft is activated. |

### Reading the numbers

**4/4 projected, 0 confirmed** means four players' standing availability covers a block. The coach has a separate status. Time off overrides normal hours and saved weekly snapshots. A partially covered slot counts a player only if the full slot is covered. Per-member timezone conversion uses real instants, including daylight-saving transitions.

An empty coach slot appears as **Coach unassigned**. Scrims can qualify on player availability alone. An activity configured to require a coach, such as VOD Review, still needs coach coverage to qualify. The manager view prefers blocks meeting the selected activity's quorum, minimum duration and required coach coverage. Within those it ranks player count, confirmation, preferred coach coverage and duration. If nothing qualifies, it shows the strongest near-misses. A coach who can join only part of a long scrim is labelled unavailable for the full block; the day details show exactly when the coach can attend.

In this phase, **baseline, unconfirmed** is expected. A full week of recorded time off marks that person out. A partial absence changes only the covered slots. One-tap weekly Confirm/Adjust, recurring reminders, the automatic 24-hour follow-up and deadline summaries belong to Phase 2. A manual DM reply does not become a weekly confirmation inside the bot.

## Local development and verification

Use Python 3.12. In PowerShell opened in the source directory:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m unittest discover -s tests -v
```

To test a Discord connection locally, use a separate development bot token. Set it as a session-only environment variable, then start the worker. Run just one instance per token. PowerShell 7 can read a masked value without placing it in shell history:

```powershell
$env:DISCORD_TOKEN = Read-Host 'Development bot token' -MaskInput
.\.venv\Scripts\python bot.py
```

The default development database is `data/scheduler.sqlite3`. Set `DATABASE_PATH` to change its location. The worker reads process environment variables. The `.env.example` file is a list of names. All team settings live in the database.

The storage and scheduling tests use temporary SQLite files, synthetic Discord IDs and two differently branded guilds. With the runtime dependency installed, the Discord tests also load the real command tree, exercise private screens, and serialize Discord components without logging in. Each actual Discord interaction, member DM permission, nickname write, deployment and server isolation check still needs to be verified in the live pilot.

### Troubleshooting

| Symptom | What to check |
| --- | --- |
| Bot is in the member list but offline | Railway service logs, token variable, attached volume and latest deployment status. |
| Bot is online but slash commands are missing | Guild Install scopes include applications.commands and bot. Members have Use Application Commands in the channel. Reopen Discord and check command registration logs. |
| Wizard shows the wrong server or role | Start the command in the intended server. Select people by current Discord account and review the role summary. |
| Cannot activate | Fill all four player slots with four distinct members or use **Use my account for all four**, assign a manager and select a channel, reminder day and time. Read the channel-permissions notice on the review screen. |
| A private flow expired | Reopen the command. Server setup resumes from its last saved step. Personal availability changes commit at the review screen. |
| A member did not receive the nudge | Read the manager's delivery result. The member may have disabled direct messages from members of this server. |
| Bot token needs rotation | Go to the Developer Portal → application → Bot → Reset Token. Put the replacement in Railway's DISCORD_TOKEN variable, deploy the change, then check the online status. |
