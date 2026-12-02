/**
 * A Cloudflare Worker with a Cron Trigger (wrangler.toml) that starts the snapshot workflow on
 * GitHub through workflow_dispatch. It has no routes: the schedule is its only way in.
 */
export default {
  async scheduled(controller, env, ctx) {
    ctx.waitUntil(dispatch(env));
  },
};

async function dispatch(env) {
  const response = await fetch(
    `https://api.github.com/repos/${env.REPO}/actions/workflows/${env.WORKFLOW}/dispatches`,
    {
      method: 'POST',
      headers: {
        Accept: 'application/vnd.github+json',
        Authorization: `Bearer ${env.GITHUB_TOKEN}`,
        'Content-Type': 'application/json',
        'User-Agent': 'hawaiidiff-snapshot-cron',
        'X-GitHub-Api-Version': '2022-11-28',
      },
      body: JSON.stringify({ ref: env.REF }),
    },
  );
  // 204 when the run is queued; anything else fails the invocation so it shows in the logs
  if (response.status !== 204) {
    throw new Error(`workflow_dispatch failed: ${response.status} ${await response.text()}`);
  }
}
