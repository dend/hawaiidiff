/**
 * Cloudflare Pages Function for /cameras/*: a link to one snapshot (?a=stem) or a comparison
 * (?a=stem&b=stem&mode=wipe|blink|diff) gets preview tags for that snapshot instead of the
 * newest, so a shared link shows what was shared. Link previews (chat apps, social sites) read
 * these tags without running the page's scripts. The camera's share.json, written by the build
 * (layouts/cameras/single.html), maps each snapshot to its 1200 x 630 image and its time.
 * Anything else passes through unchanged.
 */
const MODES = { wipe: 'Wipe', blink: 'Blink', diff: 'Difference' };

class SetContent {
  constructor(value) {
    this.value = value;
  }

  element(element) {
    element.setAttribute('content', this.value);
  }
}

export async function onRequest(context) {
  const response = await context.next();
  const url = new URL(context.request.url);
  const stemA = url.searchParams.get('a');
  const id = url.pathname.split('/')[2];
  if (!stemA || !id || !(response.headers.get('content-type') || '').includes('text/html')) {
    return response;
  }

  let share;
  try {
    const found = await context.env.ASSETS.fetch(new URL(`/cameras/${id}/share.json`, url));
    if (!found.ok) {
      return response;
    }
    share = await found.json();
  } catch (error) {
    return response;
  }
  const a = share.frames?.[stemA];
  if (!a) {
    return response;
  }
  const mode = MODES[url.searchParams.get('mode')];
  const b = mode ? share.frames[url.searchParams.get('b')] : null;

  const title = b ? `${share.name}: ${a.full} and ${b.full}` : `${share.name}, ${a.full}`;
  const description = b
    ? `${mode} comparison of two snapshots from the ${share.name} camera on Mauna Kea.`
    : `A snapshot from the ${share.name} camera on Mauna Kea.`;
  const alt = `${share.name}, ${a.full}`;

  return new HTMLRewriter()
    .on('meta[property="og:image"]', new SetContent(new URL(a.og, url).href))
    .on('meta[property="og:image:alt"]', new SetContent(alt))
    .on('meta[name="twitter:image:alt"]', new SetContent(alt))
    .on('meta[property="og:title"]', new SetContent(title))
    .on('meta[property="og:description"]', new SetContent(description))
    .on('meta[property="og:url"]', new SetContent(url.href))
    .transform(response);
}
