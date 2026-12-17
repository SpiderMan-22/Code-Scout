# Free hosting with Render

CodeScout is a Flask app, so it needs a web service rather than static-site hosting. The `render.yaml` file configures a free Render web service.

## Deploy

1. Push this repository to GitHub.
2. In Render, choose **New → Blueprint**, connect the GitHub repository, and deploy the Blueprint from `render.yaml`.
3. When Render asks for secret values, set `APP_USERNAME`, `APP_PASSWORD`, `OPENROUTER_API_KEY`, and `RENDER_API_KEY`. Also set `RENDER_WORKSPACE_ID` (the workspace ID is an identifier, not a secret). `GITHUB_TOKEN` is optional but helps with GitHub API limits. Keep the API keys in Render's environment settings; do not commit them or paste them into chat.
4. Open the generated `onrender.com` address and sign in with the app username and password you chose. The current hosted setup uses one owner login until multi-user mode is enabled below.

The first secure test creates a dedicated sandbox group and imports a Python runtime image. Each code test then runs in a fresh disposable microVM. The sandbox receives only the code and generated tests, has no app credentials, and has outbound networking blocked; dependency installs are limited to Python package hosts.

## Keys and settings

| Setting | Needed? | Purpose |
| --- | --- | --- |
| `OPENROUTER_API_KEY` | Yes | Lets CodeScout call the language model for request understanding and explanations/tests. |
| `RENDER_API_KEY` | Yes for secure test runs | Lets the app create and stop isolated test sandboxes. It stays in the app service and is never sent to a sandbox. |
| `RENDER_WORKSPACE_ID` | Yes for secure test runs | Identifies the Render workspace that owns the sandbox resources; it is not a secret. |
| `GITHUB_TOKEN` | No | Raises GitHub API search limits. Anonymous GitHub search works without it. |
| `APP_USERNAME` and `APP_PASSWORD` | Yes | Owner account credentials. In multi-user mode, they bootstrap the owner/admin account and can reset its password on restart. |
| `ACCOUNT_AUTH_ENABLED` | No (defaults to `false`) | Set to `true` to switch from one shared login to separate accounts with owner approval. |
| `DATABASE_URL` | Yes for multi-user mode | Persistent PostgreSQL connection URI for user accounts, history, and saved output. |
| `APP_SESSION_SECRET` | Yes for multi-user mode | A long random secret used to protect sign-in sessions. |
| `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` | Optional | Enable Google sign-in. Without them, username/email and password sign-in still works. |

## Free-tier behavior

There is no fixed number of days for the free web service, but availability depends on Render's free-plan limits. It spins down after 15 minutes without inbound traffic and usually takes about a minute to wake up. Render also grants 750 free instance-hours per workspace per calendar month; free services can be suspended for the rest of the month if the workspace uses all included hours. The app's local files are temporary, so history and saved output can disappear when it sleeps, restarts, or deploys.

The web service can use Render's free plan, but secure code tests use Render Sandboxes, which are billed separately by active CPU use and provisioned memory. The `1c-2g` sandbox plan is listed at $0.12 per CPU-hour plus $0.038 per hour for its 2 GB of provisioned memory. Sandboxes are not free; review [current sandbox pricing](https://render.com/docs/sandboxes-limits#compute-plans-and-billing) before adding the Render key.

## Multi-user accounts (optional)

The current shared login can be upgraded to separate accounts. Friends can register with an email, username, and a password they choose themselves, or sign in with Google. New accounts stay pending until the owner approves them from **Manage access**. The owner sees usernames and email addresses, never their passwords. Each approved account has its own history and saved output. The pages and navigation adapt to phone screens as well as desktop screens.

Searches are limited to 10 per hour per signed-in account by default to help contain shared API and sandbox usage. You can change this with `SEARCH_RATE_LIMIT` in the service environment.

Account data needs a persistent PostgreSQL database. Render's free Postgres expires after 30 days, so use a database provider with a free tier that fits the project's needs (the steps below use Supabase). Supabase's free projects can pause after a week of low activity; its documentation says the data remains and a paused project can be restored for up to a year. Review each provider's current limits before storing data you need to keep.

### 1. Create a persistent database

1. Create a Supabase project and open its database connection settings.
2. Copy the PostgreSQL connection URI from the session pooler settings. Keep its database password private.
3. In Render → `codescout` → **Environment**, add `DATABASE_URL` with that URI.

### 2. Enable individual accounts

In Render → `codescout` → **Environment**, add:

| Variable | Value |
| --- | --- |
| `ACCOUNT_AUTH_ENABLED` | `true` |
| `DATABASE_URL` | Supabase PostgreSQL session-pooler URI |
| `APP_SESSION_SECRET` | A long, random secret generated for this app |

Keep the existing `APP_USERNAME` and `APP_PASSWORD` values. On the first request after the database is connected, CodeScout creates the owner account from those values. Sign in with them, then approve friends at `/admin/users`. Existing file-based history is not automatically imported into the new database.

For account mode, the owner username must be 3–32 letters, numbers, dots, underscores, or hyphens; the owner password must be at least 12 characters; and `APP_SESSION_SECRET` must be at least 32 characters. Changing `APP_PASSWORD` and restarting the service resets the owner password.

### 3. Optional Google sign-in

1. In Google Cloud, create a Web application OAuth client.
2. Add this exact authorized redirect URI: `https://codescout-pt8q.onrender.com/auth/google/callback`.
3. Add `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` to the Render service environment.
4. Set the OAuth audience to External if friends use personal Google accounts. Google may show a consent or testing warning while the app is unpublished.

Google login asks only for basic identity information (Google account ID, name, and email). New Google users also appear as pending until you approve them. To revoke access, sign in as owner and use **Manage access**.

Friends should never send you their passwords. They create their own password and you approve their account, or they use Google sign-in. For password sign-ups, approve only accounts you can identify; Google sign-in verifies the email with Google.

## Keep service credentials private

The app searches public repositories and tests extracted Python code and generated tests in Render Sandboxes. The app server holds the OpenRouter and Render API keys; never add those keys to sandbox environment variables or expose them to user accounts.
