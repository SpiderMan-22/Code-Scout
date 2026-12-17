# Free hosting with Render

CodeScout is a Flask app, so it needs a web service rather than static-site hosting. The `render.yaml` file configures a free Render web service.

## Deploy

1. Push this repository to GitHub.
2. In Render, choose **New → Blueprint**, connect the GitHub repository, and deploy the Blueprint from `render.yaml`.
3. When Render asks for secret values, set `APP_USERNAME`, `APP_PASSWORD`, `OPENROUTER_API_KEY`, and `RENDER_API_KEY`. Also set `RENDER_WORKSPACE_ID` (the workspace ID is an identifier, not a secret). `GITHUB_TOKEN` is optional but helps with GitHub API limits. Keep the API keys in Render's environment settings; do not commit them or paste them into chat.
4. Open the generated `onrender.com` address and sign in with the app username and password you chose.

The first secure test creates a dedicated sandbox group and imports a Python runtime image. Each code test then runs in a fresh disposable microVM. The sandbox receives only the code and generated tests, has no app credentials, and has outbound networking blocked; dependency installs are limited to Python package hosts.

## Keys and settings

| Setting | Needed? | Purpose |
| --- | --- | --- |
| `OPENROUTER_API_KEY` | Yes | Lets CodeScout call the language model for request understanding and explanations/tests. |
| `RENDER_API_KEY` | Yes for secure test runs | Lets the app create and stop isolated test sandboxes. It stays in the app service and is never sent to a sandbox. |
| `RENDER_WORKSPACE_ID` | Yes for secure test runs | Identifies the Render workspace that owns the sandbox resources; it is not a secret. |
| `GITHUB_TOKEN` | No | Raises GitHub API search limits. Anonymous GitHub search works without it. |
| `APP_USERNAME` and `APP_PASSWORD` | Yes for the hosted site | Protects the single-user hosted app with sign-in; these are login credentials, not API keys. |

## Free-tier behavior

Render's free web services sleep after 15 minutes without traffic and can take about a minute to wake up. The service's local files are temporary: history and saved output can disappear when the service sleeps, restarts, or deploys. This setup does not include durable database storage.

The web service can use Render's free plan, but secure code tests use Render Sandboxes, which are billed separately by active CPU use and provisioned memory. The `1c-2g` sandbox plan is listed at $0.12 per CPU-hour plus $0.038 per hour for its 2 GB of provisioned memory. Sandboxes are not free; review [current sandbox pricing](https://render.com/docs/sandboxes-limits#compute-plans-and-billing) before adding the Render key.

## Keep the hosted app private

The app searches public repositories and tests extracted Python code and generated tests in Render Sandboxes. Keep the site private; the login gate is for personal use, not a public multi-user service. The app server still contains the OpenRouter and Render API keys, so never add those keys to sandbox environment variables.
