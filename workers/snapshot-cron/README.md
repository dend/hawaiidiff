# Snapshot cron

A Cloudflare Worker that starts **Fetch Camera Snapshots** every 20 minutes. GitHub's `schedule`
trigger is best effort: under load it delays or drops runs, and this repository's 20-minute
schedule was starting only every 5 to 14 hours. Cloudflare Cron Triggers run on time, and the
Worker starts the workflow through `workflow_dispatch`.

## Setup

1. Create a fine-grained GitHub token for `dend/hawaiidiff` only, with **Actions: Read and
   write** and nothing else.
2. From this folder, sign in to Cloudflare and deploy:

   ```sh
   npx wrangler login
   npx wrangler deploy
   npx wrangler secret put GITHUB_TOKEN
   ```

The Worker has no URL. To check it, open it in the Cloudflare dashboard: **Settings > Trigger
Events** lists the cron, and **Observability** shows each invocation, with the GitHub response
when a dispatch fails. Each successful dispatch appears in the repository's Actions tab as a
`workflow_dispatch` run of Fetch Camera Snapshots.

When the token expires, make a new one and run `npx wrangler secret put GITHUB_TOKEN` again.
