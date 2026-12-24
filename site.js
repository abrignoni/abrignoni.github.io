const themeButton = document.getElementById('theme-toggle');
const root = document.documentElement;
themeButton.setAttribute('aria-pressed', root.classList.contains('dark'));
themeButton.addEventListener('click', () => {
  const dark = root.classList.toggle('dark');
  themeButton.setAttribute('aria-pressed', dark);
  try { localStorage.setItem('theme', dark ? 'dark' : 'light'); } catch {}
});

// Both pages show four entries, newest first. When blog posts fill all four, the last
// spot goes to the newest featured.json item. Either source can fail independently.
(async function showFeatured() {
  const list = document.getElementById('featured-list');
  const sources = [
    'https://raw.githubusercontent.com/abrignoni/leapps-website/main/blog/posts/index.json',
    '/featured.json'
  ];
  const [blog, extras] = await Promise.all(sources.map(async url => {
    try {
      const response = await fetch(url);
      if (response.ok) return await response.json();
    } catch { /* Keep the static fallback if both feeds are unavailable. */ }
  }));
  const posts = blog?.posts ?? blog;
  const sorted = (Array.isArray(posts) ? posts : [])
    .filter(post => post?.slug)
    .map(post => ({
      ...post,
      title: post.title || post.slug,
      kind: 'Blog',
      url: 'https://leapps.org/blog-post.html?post=' + encodeURIComponent(post.slug)
    }))
    .concat(Array.isArray(extras?.items) ? extras.items : [])
    .filter(item => typeof item?.title === 'string' && /^https:\/\//.test(item.url)
      && /^\d{4}-\d{2}-\d{2}$/.test(item.date))
    .sort((a, b) => b.date.localeCompare(a.date));
  const items = sorted.slice(0, 4);
  const isExtra = item => !item.slug;
  if (items.length === 4 && !items.some(isExtra)) items[3] = sorted.find(isExtra) || items[3];
  if (!items.length) return;

  function append(parent, className, text) {
    const span = document.createElement('span');
    span.className = className;
    span.textContent = text;
    parent.append(span);
    return span;
  }

  const cards = items.map((item, index) => {
    const card = document.createElement('a');
    card.className = 'feat';
    card.href = item.url;
    card.target = '_blank';
    card.rel = 'noopener noreferrer';
    const meta = append(card, 'feat-top', item.kind || '');
    if (!index) append(meta, 'badge', 'New');
    const date = new Date(item.date + 'T00:00:00Z');
    append(meta, 'feat-date', date.toLocaleDateString('en-US', {
      month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC'
    }));
    append(card, 'feat-title', item.title);
    if (item.excerpt) append(card, 'feat-sub', item.excerpt);
    return card;
  });
  list.replaceChildren(...cards);
  list.className = 'feat-grid';
  const section = document.getElementById('featured-posts');
  if (section) section.hidden = false;
})();
