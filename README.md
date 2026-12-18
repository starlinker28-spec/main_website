# Seed2Sapling website

The full S2S site: hand-coded static HTML + one shared stylesheet. No framework, no npm,
no build step. Open `index.html` in a browser and it works; upload the folder to a static
host and it works.

- **Preview (team feedback):** https://s2s-site-preview.netlify.app (non-indexable copy)
- **Launch target:** the existing AWS bucket behind s2seducation.com

## Layout

```
index.html                  homepage
school-partnerships.html    how a partnership works (5-step journey)
offerings.html              index of all offerings, hub-and-spoke map
offerings/*.html            22 offering pages, one shared 7-part template
madlabs / about / media / reflections / careers / contact / privacy .html
css/s2s.css                 the entire design system (tokens at the top)
images/                     all assets + _dims.json (intrinsic sizes)
sitemap.xml, robots.txt     for the real domain only, not the preview
_BUILD_GUIDE.md             THE MANUAL: design rules, exemplar pages, self-checks
_components.html            component reference sheet (not a site page)
```

## Rules that are not optional

Read `_BUILD_GUIDE.md` before editing. The short version:

- Colours come from the `:root` tokens in `css/s2s.css`. Never introduce a hex.
- Headings are Marcellus weight 400, body is Alegreya Sans. No other fonts, no icon fonts.
- No external resources except the one Google Fonts link per page and YouTube embeds.
- Copy is final (it comes from the approved content pack). Do not reword.
- No em dashes, no prices, no "30+ schools", nothing invented (quotes, stats, filenames).
- Every `<img>` has real `width`/`height` (see `images/_dims.json`) and a real `alt`.
- Check every change at 1440px and 390px before committing.

## Known placeholders (deliberate, do not "fix")

- `YOUTUBE_ID_PENDING` in 4 video embeds - awaiting uploads.
- Careers apply links, ebook links, privacy copy, press-coverage section - awaiting content.

## Form backend

The contact and homepage forms post to `/api/enquiry`, a small Python service in
`backend/` that runs on the same Lightsail box as nginx. It saves each enquiry to SQLite
and emails the team. Setup, viewing enquiries and backups: `backend/README.md`.
Do not copy `backend/` into the web root.

## Deploying

Preview deploys run from Janani's machine (`website/deploy-preview.py`, one command,
publishes to the Netlify URL above with search engines blocked). The AWS launch uploads
this folder as-is, minus `README.md`, the two underscore files, `backend/` and `.git`.
