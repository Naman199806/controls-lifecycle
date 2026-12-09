# Slack

The Racklore bot answers when a tech @mentions it in a line channel, and replies only in that message's
thread. Installed by your Slack workspace admin from [slack-manifest.yml](slack-manifest.yml).

## Slack admin, once

1. api.slack.com > **Create New App** > **From an app manifest** > paste `slack-manifest.yml` (set
   `request_url` to `https://<racklore api>/chat/slack/events`).
2. Install to the workspace. Copy the **Bot User OAuth Token** (`xoxb-...`) and, under Basic Information, the
   **Signing Secret**.
3. Invite the bot to each line channel: `/invite @Racklore`.

## Racklore host (env vars, never in the database)

```
SLACK_SIGNING_SECRET=<signing secret>     # every request is verified with it
SLACK_BOT_TOKEN=xoxb-...                  # default bot token
CHAT_SLACK_TOKEN_<NAME>=xoxb-...          # optional: a second workspace's token, named on its install
CHAT_WEB_BASE_URL=https://<racklore web>
```

## Racklore, per plant

Where techs work > **Teams and Slack** > Connect workspace: platform Slack, workspace id = the **team id**
(`T...`). Then **Link channel**: the channel id (`C...`, from the channel's details) and the line.

## How a request is checked

Slack's documented signature: `v0=` + HMAC-SHA256 of `v0:<X-Slack-Request-Timestamp>:<raw body>` with the
signing secret, compared in constant time, and the timestamp within 5 minutes. Unsigned or stale requests get
401. A Slack retry of the same event (same `event_id`) is answered once.

## What it does, with which permissions

| Scope | Used for |
|---|---|
| `app_mentions:read` | receiving `app_mention` events: the bot answers only when asked |
| `chat:write` | `chat.postMessage` with `thread_ts`: the one reply, in the asker's thread |
| `users:read` | `users.info`: the asker's display name for the question log |

No `channels:history`: the bot does not read the channel. Messages from bots are ignored. A channel not
linked to a line gets a one-line "not linked yet" reply.
