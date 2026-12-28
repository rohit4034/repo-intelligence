# GitHub connection

Repository Intelligence connects an already signed-in account to a GitHub App. This is not GitHub sign-in. Public URL imports continue to work without a connection.

1. Register a GitHub App under your GitHub developer settings. Set the homepage to `https://repo-intelligence.shiptek.space` and the callback URL to `https://repo-intelligence.shiptek.space/app/github/callback`.
2. Set repository permissions to **Contents: Read-only**. Metadata read access is included. Leave account and organization permissions unset. Disable webhooks; this version imports on demand. Keep user access token expiration enabled.
3. Install the app on selected repositories. Copy the app's installation URL, client ID, and a newly generated client secret into the backend service environment:

   ```text
   GITHUB_CLIENT_ID=<GitHub App client ID>
   GITHUB_CLIENT_SECRET=<GitHub App client secret>
   GITHUB_INSTALL_URL=https://github.com/apps/<app-slug>/installations/new
   PUBLIC_APP_URL=https://repo-intelligence.shiptek.space
   ```

   Store secrets in `/etc/repo-intelligence/backend.env`, never in Git or chat. `GITHUB_CREDENTIALS_KEY` accepts a separate persistent Fernet key; otherwise the existing `AI_CREDENTIALS_KEY` encrypts connection credentials. Back up the chosen encryption key separately from the database.

4. Restart the backend. Open Settings → GitHub connection → Choose repositories, then Connect GitHub. Authorization uses a ten-minute, single-use, session-bound state and S256 PKCE. The server exchanges the code and encrypts access/refresh tokens. Expired access tokens refresh server-side.
5. Open Import repository → Browse repositories. Choose a private repository and confirm that its source and generated results may be shared with everyone in this workspace. Viewers cannot import. Imported source may be sent to the workspace's configured embedding and explanation providers, as with public imports.

Connection records belong to the signed-in account. Jobs store an account reference, never a token. The worker resolves credentials when processing, so disconnecting also prevents queued private imports. Only the account that supplied a connection can retry its private import. Git clone uses an ephemeral askpass script; tokens never appear in clone arguments, repository URLs, or saved artifacts. No dependencies or repository code are executed.

Disconnect removes local credentials and pending authorization states. Imported projects remain workspace resources. Revoke the app in GitHub Settings to remove GitHub-side authorization; uninstall it to remove repository access. Organization policies may require an administrator to approve installation.

Live authorization requires the registered App credentials. Mocked authorization, token rotation, cross-account rejection, private clone isolation, consent, and browser interaction are covered by tests; those checks do not establish that a real installation is configured.

References: [GitHub App user authorization](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-a-user-access-token-for-a-github-app), [token refresh](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/refreshing-user-access-tokens).

## Personal access token (no GitHub App needed)

Settings -> GitHub connection also accepts a fine-grained personal access token:
create one at https://github.com/settings/personal-access-tokens/new with access to
the private repositories you want and **Contents: Read-only**, paste it in the
token field, and Connect. The token is validated against GitHub, encrypted with
the same credential key, never returned to the browser, and used for repository
listing and private clone exactly like the OAuth connection. Disconnect removes
it; revoke it in GitHub Settings to invalidate it there.
