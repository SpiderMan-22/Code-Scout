# Free hosting with Render

CodeScout is a Flask app, so it needs a web service rather than static-site hosting. The `render.yaml` file configures a free Render web service.

## Deploy

1. Push this repository to GitHub.
2. In Render, choose **New → Blueprint**, connect the GitHub repository, and deploy the Blueprint from `render.yaml`.
3. When Render asks for secret values, set `APP_USERNAME`, `APP_PASSWORD`, and `OPENROUTER_API_KEY`. `GITHUB_TOKEN` is optional but helps with GitHub API limits. Keep these values in Render's environment settings; do not commit them.
4. Open the generated `onrender.com` address and sign in with the app username and password you chose.

## Free-tier behavior

Render's free web services sleep after 15 minutes without traffic and can take about a minute to wake up. The service's local files are temporary: history and saved output can disappear when the service sleeps, restarts, or deploys. This setup does not include durable database storage.

## Keep the hosted app private

The app searches public repositories and executes extracted Python code and generated tests while checking results. The repository filter is not a security sandbox. The login gate blocks anonymous visitors, but it does not isolate that code from the hosted app. Use this deployment only for personal testing; do not share the address or credentials as a public multi-user service. A safer public service needs code execution isolated from the web app and its secrets.
