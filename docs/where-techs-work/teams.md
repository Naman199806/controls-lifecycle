# Microsoft Teams

Two pieces, both installed by your Teams admin: a **line panel tab** in the line's channel, and the **Racklore
bot**, which answers when a tech @mentions it. The bot posts only replies in the asker's thread.

## Line panel tab

1. In Racklore, create a **line** panel link. Allowed sites: `https://teams.microsoft.com` and
   `https://teams.cloud.microsoft` (the new Teams client). If the tab stays blank, the browser console names
   the framing origin: add that one.
2. In the channel: **+** (Add a tab) > **Website** (or your organization's approved web tab app) > paste the
   link > name it "Racklore".

## The bot

### Azure / Teams admin, once

1. Create an **Azure Bot** resource (multi-tenant or single-tenant) and note its **Microsoft App ID** and a
   client secret.
2. Messaging endpoint: `https://<racklore api>/chat/teams/messages`. Enable the Microsoft Teams channel.
3. Upload the app package built from [teams-manifest.json](teams-manifest.json) (replace the
   `00000000-...b0b0` ids with the App ID and add your icons), and add the app to the team that holds the line
   channels.

### Racklore host (env vars, never in the database)

```
TEAMS_APP_ID=<Microsoft App ID>          # the audience checked on every request
TEAMS_APP_PASSWORD=<client secret>       # to get a Bot Connector token for replies
TEAMS_APP_TENANT=botframework.com        # or your tenant id for a single-tenant bot
CHAT_WEB_BASE_URL=https://<racklore web> # for "Open in Racklore" links
```

### Racklore, per plant

Where techs work > **Teams and Slack** > Connect workspace: platform Microsoft Teams, workspace id = your
Microsoft Entra **tenant id**. Then **Link channel**: the channel id (`19:...@thread.tacv2`, from "Get link to
channel") and the line.

## How a request is checked

Every request from Teams carries a JWT signed by the Bot Framework. Racklore checks it with the Bot Framework's
published keys: RS256 signature, issuer `https://api.botframework.com`, audience = `TEAMS_APP_ID`, not
expired, and the token's `serviceUrl` equal to the activity's. Replies go only to Bot Connector hosts
(`smba.trafficmanager.net`, `*.botframework.com`, government clouds).

## What it does

- A tech writes `@Racklore F214 on robot 4` in a linked channel. In a channel, Teams delivers only messages
  that @mention the bot.
- Racklore replies to that message (Bot Connector `POST /v3/conversations/{id}/activities/{replyToId}`) with
  the cited fix, the spare on the shelf and an "Open in Racklore" link.
- Messages in 1:1 or group chats, and channels not linked to a line, get no answer about machines.
