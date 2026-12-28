# Google Workspace MCP Server — Docker Guide

This guide describes how to run the [Google Workspace MCP server](https://github.com/taylorwilsdon/google_workspace_mcp)
(taylorwilsdon's upstream project) locally in a Docker container using your personal
`@gmail.com` account. This is the **server** the `gws` entry in your overlay's
`registry/local/connections/servers.yaml` points at — an external tool, **not** part of the Mitos repo.

> **Credential note.** Both `client_secret.json` and the server's `.env` file belong to the
> **Docker server** — they live inside your `google_workspace_mcp` checkout, never inside Mitos.
> Mitos itself holds no Google credentials: it reaches Google Workspace only by calling this
> running MCP server.

---

## Step 1: Configure your Google Cloud Project & OAuth Client

1. Open the [Google Cloud Console](https://console.cloud.google.com/) and create or select a project.
2. **Enable the required Google Workspace APIs** (**APIs & Services → Library**): enable the APIs
   for the services you plan to use:
   - Google Drive API
   - Google Docs API
   - Google Sheets API
   - Google Slides API
   - Google Calendar API
   - Gmail API
   - People API (Contacts)
   - Google Tasks API
   - Google Forms API
3. **Configure Google Auth Platform (`Branding` & `Audience`):**
   - Under **Google Auth Platform → Branding**, fill in the required fields (App name, User support
     email, and Developer contact email; if you upload an App logo or publish an External app,
     fill in the App domain links and Authorized domains as well).
   - **Avoid 7-day token expiration:** Under **Google Auth Platform → Audience**, External projects
     default to **Testing**, where Google automatically expires refresh tokens every **7 days**.
     To get persistent refresh tokens for personal single-user use, click **Publish app** to switch
     to **In production** before authenticating in Step 4 (you do **not** need to submit
     **Verification Center** for personal use under Google's 100-user unverified cap — you will
     simply click through the unverified-app prompt once during login). Alternatively, when creating
     a brand-new project strictly for the single Google account that owns it, selecting the
     **Personal** audience type avoids both verification and the 7-day expiry.
4. **Create OAuth 2.0 Client credentials** (**Google Auth Platform → Clients → Create client**):
   - Select **Desktop app**, or **Web application** with Authorized redirect URI
     `http://localhost:8000/oauth2callback`.
   - Download the OAuth client JSON file (you will save it as `client_secret.json` inside the
     server directory in Step 2).

---

## Step 2: Clone the upstream server, configure `.env`, and start the container

The server lives in its **own upstream repository** — clone it separately (not inside your Mitos
checkout):

```bash
git clone https://github.com/taylorwilsdon/google_workspace_mcp
cd google_workspace_mcp
```

1. **Place `client_secret.json` in `google_workspace_mcp/client_secret.json` before starting Docker:**
   Upstream's `docker-compose.yml` bind-mounts `./client_secret.json:/app/client_secret.json:ro`.
   > **Important:** Make sure `client_secret.json` exists as a file in `google_workspace_mcp/`
   > *before* running `docker compose up`. If the host path is missing, Docker automatically
   > creates an empty `client_secret.json/` **directory** on the host and container startup fails
   > with `not a directory: Are you trying to mount a directory onto a file`. (If you prefer
   > passing `GOOGLE_OAUTH_CLIENT_ID` and `GOOGLE_OAUTH_CLIENT_SECRET` via `.env` instead of a
   > JSON file, remove the `./client_secret.json` volume line from `docker-compose.yml`.)

2. **Create `google_workspace_mcp/.env`** (loaded automatically via `env_file: .env` in upstream's
   `docker-compose.yml`):
   ```bash
   # Port and bind address inside the container (Dockerfile CMD passes --transport streamable-http)
   WORKSPACE_MCP_PORT=8000
   PORT=8000
   WORKSPACE_MCP_HOST=0.0.0.0

   # Local HTTP OAuth callback (OAUTHLIB_INSECURE_TRANSPORT=1 is required for non-HTTPS localhost)
   GOOGLE_OAUTH_REDIRECT_URI=http://localhost:8000/oauth2callback
   OAUTHLIB_INSECURE_TRANSPORT=1

   # Default Google account for single-user authentication
   USER_GOOGLE_EMAIL=user@example.com

   # Progressive tool loading: core (essential tools), extended, or complete.
   # Dockerfile CMD expands TOOL_TIER / TOOLS; setting WORKSPACE_MCP_* as well covers CLI/plugin paths.
   TOOL_TIER=core
   WORKSPACE_MCP_TOOL_TIER=core

   # Optional: restrict which service tool groups load. Leave unset for tier default.
   # TOOLS="gmail drive calendar"              # space-separated (expanded into --tools by Dockerfile)
   # WORKSPACE_MCP_TOOLS=gmail,drive,calendar  # comma-separated (non-Docker CLI/plugin env fallback)

   # Optional: inline OAuth client credentials if not mounting ./client_secret.json
   # GOOGLE_OAUTH_CLIENT_ID=your-client-id.apps.googleusercontent.com
   # GOOGLE_OAUTH_CLIENT_SECRET=your-client-secret
   ```

3. **Build and start the container:**
   ```bash
   docker compose up --build -d
   ```

---

## Step 3: Define and deploy the server in Mitos

Any MCP-compatible client can connect to the running server:

* **Endpoint**: `http://localhost:8000/mcp`
* **Transport**: `streamable-http` or `http`

Mitos ships no default server, so the `gws` definition lives in **your** overlay. Add it to
`registry/local/connections/servers.yaml` (merge it into the file if you already have one), then
name it in each machine profile that should reach the server:

```yaml
# registry/local/machines/<machine-name>.yaml
document_store: gws
```

```yaml
servers:
  gws:
    description: Google Workspace suite — the source of truth for user data.
    alias: gws-mcp-local
    repo: https://github.com/taylorwilsdon/google_workspace_mcp
    transport: streamable-http
    url: http://localhost:8000/mcp
    urls: {}                      # per-machine addresses, e.g. {my-laptop: http://192.168.1.20:8000/mcp}
    hosted_on: []                 # machines that run the server, if any are defined
    # The folder an implementation's return records are published into, and the folder
    # external evaluation harnesses read. Set it per install in
    # registry/local/connections/servers.yaml; empty here because a folder id is
    # one person's data, never a default.
    returns_container: ""
    # How the backend-agnostic `mcp` connector enumerates this store's documents for
    # knowledge-graph init: the MCP tool to call, optional default scope/query, and how the
    # tool's returned fields map onto the lean graph shape. The connector calls `list_tool`
    # over this server's `url` (no second OAuth) and reads each result's fields per `fields`.
    # `webUrl` is stored as schema:url in the graph — not synthesized from the id — so the
    # stored link works for any store, not just Google Drive.
    graph_enum:
      list_tool: search_drive_files
      query_syntax: google-drive       # activates Drive-specific query construction (folder parents,
                                       # mimeType filter, recursive BFS); omit for the generic path
      query_arg: query                 # the tool argument that carries a folder/name scope
      default_query: ""               # sent when no --folder-id/--query is given; empty = broad listing
      fields:
        id: id
        name: name
        dateModified: modifiedTime
        webUrl: webViewLink            # stored as schema:url; drive_url falls back to Drive open-link
        type: mimeType                 # stored as schema:additionalType (friendly form, e.g. "spreadsheet")
      # google_workspace_mcp returns search_drive_files results as human-readable text, not JSON.
      # Each item line looks like: - Name: "file" (ID: <id>, ..., Modified: <date>, ...) Link: <url>
      # text_fields maps each raw field name to a one-capture-group regex that extracts it from a line.
      text_fields:
        id: 'ID: ([^\s,)]+)'
        name: 'Name: "([^"]+)"'
        modifiedTime: 'Modified: ([^,)]+)'
        webViewLink: 'Link: (\S+)'
        mimeType: 'Type: ([^\s,)]+)'
      # Pagination: request up to 1000 per page and follow nextPageToken until exhausted.
      page_size_arg: page_size           # argument name that sets results per call (server default: 10)
      page_size: 1000                    # request the maximum per call; server may cap lower
      page_token_arg: page_token         # argument name for the continuation token
      text_next_token: 'nextPageToken: (\S+)'  # regex to extract the token from the text response
    tools:
      calendar: [list_calendars, get_events, manage_event]
      contacts: [list_contacts, get_contact, search_contacts]
      docs: [get_doc_content, create_doc, modify_doc_text, import_to_google_doc]
      drive:
        [
          search_drive_files,
          get_drive_file_content,
          get_drive_file_download_url,
          get_drive_shareable_link,
          create_drive_file,
          create_drive_folder,
        ]
      forms: [create_form, get_form]
      gmail:
        [search_gmail_messages, get_gmail_message_content, get_gmail_messages_content_batch]
      sheets:
        [read_sheet_values, modify_sheet_values, create_spreadsheet, import_to_google_sheets]
      slides: [create_presentation, get_presentation, import_to_google_slides]
      tasks: [list_tasks, get_task, manage_task]
```

Notes on the entry:

- `alias: gws-mcp-local` is the entry name Claude Desktop and Antigravity list the server under, and
  the prefix its tools carry there. Keep it if your tools were already named that way.
- `query_syntax: google-drive` makes the generic `mcp` connector build Drive-specific queries
  (folder parents, `mimeType` filter, recursive BFS) and lets the console open a document that has no
  stored link in Drive. Without it, scope is passed verbatim through `query_arg`.
- Set `urls:` for a machine that reaches the server over the LAN and `hosted_on:` for the machine that
  runs it.

For Mitos-managed tools you do **not** copy any client config by hand: `./mitos deploy --machine <name>`
(or `./mitos deploy --machine <name> --lane connections`) renders the `gws` server into each tool's
native MCP config (for Antigravity, a surgical `json_merge` into `~/.gemini/config`; for Claude Code,
`~/.claude.json`; for Claude Desktop, `claude_desktop_config.json`; for Codex, `config.toml`; and for
targets configuring whole-file MCP JSON, a rendered configuration file). Only configure a client
manually if Mitos doesn't manage it.

---

## Step 4: Complete the Google OAuth flow

> **MUST be done from a browser that can reach `localhost:8000` on the server machine.**
>
> The server's OAuth callback redirects to `http://localhost:8000/oauth2callback`. If you are
> completing this step from a different PC (for example, the server runs on a headless Linux host),
> open an SSH port-forwarding tunnel on the machine running your browser first:
> ```bash
> ssh -L 8000:localhost:8000 <user>@<server-ip>
> ```
> Keep that SSH session open while authorizing — the `localhost:8000` redirect in your local browser
> will tunnel back to the container on the remote server.

`google_workspace_mcp` authenticates **lazily on the first tool request** — it does **not** print an
authorization URL at container startup. To trigger and complete the initial login:

1. **Trigger a tool call against the server** — call any `gws` tool (such as `list_calendars` or
   `start_google_auth`) from a connected AI client, or run `./mitos connect --stage`.
2. Copy the `Authorization URL` from the tool's response (also recorded in `docker compose logs gws_mcp`
   once a request has triggered it):
   ```text
   **ACTION REQUIRED: Google Authentication Needed for Google ...**
   1. Open this URL in your browser to authorize ... access:
      Authorization URL: https://accounts.google.com/o/oauth2/auth?...
   ```
3. **Paste the URL into your browser** and sign in with your configured `USER_GOOGLE_EMAIL`.
4. If your app is **In production** without formal Google verification, click
   **Advanced → Go to \<App Name\> (unsafe)**.
5. **IMPORTANT**: On the permissions screen, grant **all requested scopes** — do not uncheck
   any boxes before clicking **Continue**. For knowledge-graph init specifically, the server
   needs at minimum:
   - **Google Drive** — "See and download all your Google Drive files" (`drive.readonly`)
     — required for `search_drive_files` to list and return file metadata.
   - **Google Drive files** — "See, edit, create, and delete only the specific Google Drive
     files you use with this app" (`drive.file`) — included in the upstream server's full
     scope request.

   The upstream server requests all Workspace scopes at once (Calendar, Gmail, Drive, Docs,
   etc.). If you uncheck Drive, `search_drive_files` will return an authorization error and
   `./mitos connect` will fail.
6. Once you click **Continue**, the browser redirects to `http://localhost:8000/oauth2callback` and
   shows a success page. The container exchanges the code for tokens and saves them in the
   persistent `store_creds` Docker volume (`/app/store_creds`), then you can retry your command.

> **Token persistence & rotating out of `Testing` mode.** If your Google Auth Platform project is
> **In production** (or uses the **Personal** audience), the saved refresh token renews silently
> without recurring re-authentication (unless you change your Google password while Gmail scopes are
> granted, leave the token unused for 6 months, or revoke it under
> [Google Account → Third-party apps & services](https://myaccount.google.com/connections)). Any
> token minted *before* publishing out of **Testing** retains its original 7-day expiry — clear
> `/app/store_creds/*.json` (`docker exec gws_mcp sh -c 'rm -f /app/store_creds/*.json' && docker restart gws_mcp`)
> or revoke the connection once after publishing to mint a permanent token.

---

## Step 5: Verify the server is running

You can verify container health and authenticated tool execution:

* Open `http://localhost:8000/health` (or run `curl -f http://localhost:8000/health`) to confirm a
  healthy HTTP status response.
* Re-run your initial tool call (e.g. `list_calendars` or `search_drive_files`) to confirm it
  succeeds without an authentication prompt.

---

## Using this server for knowledge-graph init

Once the server is running and OAuth is complete, Mitos can index a project's documents into
its knowledge graph by **reusing this server** — no second OAuth, no extra credentials.

**Prerequisite — install `requests` on the machine running `./mitos connect`:**
```bash
build/.venv/bin/python -m pip install requests   # Linux/macOS venv
# build\.venv\Scripts\python.exe -m pip install requests   # Windows venv
```
`requests` is an optional dep (kept out of `requirements.txt` to keep the compiler lean) that
the MCP connector lazy-imports. The connector raises a clear error if it is missing.

**`./mitos connect` must run on the same machine as the MCP server** (or any machine that can
reach `http://localhost:8000/mcp`). The server holds the OAuth token — callers just POST to
the MCP endpoint and the server authenticates to Google on their behalf. If the server is on
a remote machine, point `url:` (or the machine's entry under `urls:`) in your
`registry/local/connections/servers.yaml` at its reachable address.

**Staged discovery — enumerate on the server machine, review on any PC:**

Everything travels on **one channel** — your private mitos-local overlay repo. `inbox/` now
lives inside `registry/local/inbox/`, so `./mitos sync` carries the staging file along with
project manifests and identity. No changes to the public-track repo are needed.

1. On the machine running the GWS server, create the project manifest and push the overlay:
   ```bash
   ./mitos project add <slug> --document-store gws
   cd registry/local
   git add -A
   git commit -m "add <slug> project"
   cd ../..
   ./mitos sync --machine <this-machine> push
   ```
   On your review PC, pull the overlay so the project is known there too:
   ```bash
   ./mitos sync --machine <review-machine> pull
   ```

2. Still on the server machine, stage the Drive file listing:
   ```bash
   ./mitos connect --project <slug> --stage
   ```
   *Note: You can omit `--project <slug>` to stage all documents without assigning them to a project first (this writes to `unassigned.json`):*
   ```bash
   ./mitos connect --stage
   ```
   This writes `registry/local/inbox/staging/<slug>.json` (or `unassigned.json`) — the Drive file list with IDs,
   names, dates, and web links. It does **not** propose anything yet. Running `--stage` again
   with a *different* `--folder-id`/`--query` adds that scope as a second watched listing in the
   same file rather than replacing the first; re-running the SAME scope refreshes just that one
   listing. See [connectors/README.md](README.md#watching-more-than-one-folder-or-query).

3. Push the staging file via the overlay so the review PC can pull it:
   ```bash
   cd registry/local
   git add -A
   git commit -m "stage: <slug> document listing"
   cd ../..
   ./mitos sync --machine <this-machine> push
   ```
   On your review PC:
   ```bash
   ./mitos sync --machine <review-machine> pull
   ```

4. On the review PC, open the operator console and curate:
   ```bash
   ./mitos review
   ```
   → Projects view → select the project (or switch Discovery to **Unassigned** when staging without `--project`) → tick the documents you want → **Add selected (n)** → **Propose all to inbox** → accept the inbox candidate → `registry/local/graph/<slug>.jsonld` is written.

Alternatively, skip `--stage` to propose all enumerated files at once:
```bash
./mitos connect --project <slug>
```

To map a folder **and everything nested inside it**, add `--folder-id <id> --recursive` (works
with or without `--stage`):
```bash
./mitos connect --project <slug> --folder-id <id> --recursive
```

This MCP server is the only way Mitos reaches Google Workspace — it holds no Google credentials
of its own. Run the server (Steps 1–5 above) before mapping any Drive folder.
