# Blog + Assets API

Django 5.2 + Django REST Framework, data in **MongoDB Atlas** (via `django-mongodb-backend`),
uploaded files in **Cloudflare R2** (via `django-storages` S3 backend).

## Setup

```bash
cd blog-api
source .venv/bin/activate          # project-only Python 3.11 env (recreate: python3.11 -m venv .venv && pip install -r requirements.txt)
cp .env.example .env               # then fill in MONGODB_URI and the R2_* values
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver

# second terminal: background worker for bulk uploads (needs Redis: brew install redis && brew services start redis)
celery -A config worker -l info -P threads -c 4
```

### Bulk uploads (direct to R2 + queue)
Admin → Assets → **Bulk upload**: photos go straight from the browser to R2 (4 in parallel, with progress bars).
When the transfer finishes the files are put on the Celery queue in batches (`BULK_UPLOAD_BATCH_SIZE`), and the
worker verifies each file in R2 and creates its Asset record. You can leave the page at that point;
**Assets → Bulk upload jobs** shows progress, per-file errors, and a *Re-queue* button if Redis/the worker was down.

One-time R2 setup: the bucket must allow browser uploads (CORS). Run `python manage.py r2_cors`; if your R2 token
can't change bucket settings, it prints the JSON to paste into Cloudflare → R2 → bucket → Settings → CORS Policy.
Add your production admin URL to `ADMIN_ORIGINS` when you deploy.

Batches are handed to the queue *while* the browser is still uploading (every 25 files), so work starts right away
and nothing already uploaded is lost if the tab is closed. Each file has a 2-minute timeout and 2 retries.
Up to `BULK_UPLOAD_MAX_FILES` (default 2000) files per upload.

If the upload tab was closed or got stuck, open the job and click **Recover**: files that reached R2 are processed,
the rest are marked failed. `python manage.py cleanup_bulk_uploads` does the same for jobs idle over an hour.
Deleting a job also deletes its not-yet-processed files from R2.

After changing task code, restart the worker (Ctrl+C, then start it again).

If `R2_BUCKET` is empty, uploads are saved to `./media/` instead, which is handy for local dev.

### MongoDB Atlas (free M0)
Create cluster → Database Access: add user → Network Access: add your IP → Connect → Drivers → copy URI into `MONGODB_URI`.

### Cloudflare R2
Create bucket → R2 → Manage API tokens → *Object Read & Write* for that bucket → copy Account ID, Access Key ID, Secret.
For public file URLs, enable the bucket's **r2.dev** public URL (or connect a custom domain) and put its host in `R2_PUBLIC_DOMAIN`.
Leave it empty to keep the bucket private and get signed, expiring URLs.

## Deploying on Vercel

Set these Environment Variables in the Vercel project (Settings → Environment Variables), then redeploy:

- `SECRET_KEY` (a new long random value), `DEBUG=false`
- `MONGODB_URI`, and all `R2_*` values from your `.env`
- `ALLOWED_HOSTS` with any custom domain you add (the `*.vercel.app` domains of the deployment are trusted automatically through Vercel's `VERCEL_URL` / `VERCEL_PROJECT_PRODUCTION_URL` variables)
- `CORS_ALLOWED_ORIGINS` with the websites' origins (e.g. `https://www.presidentcrown.com`)
- `ADMIN_ORIGINS` with `https://<your-api-domain>`, then run `python manage.py r2_cors` once so the admin can upload straight to R2

Atlas: Vercel has no fixed IPs, so Network Access needs `0.0.0.0/0` (access is still protected by the database user and password).

Static files (admin CSS, the Markdown editor) are served by WhiteNoise. Bulk upload *processing* needs a Celery worker and Redis, which Vercel can't run; run the worker elsewhere (e.g. a small VM or Railway/Render) with the same env vars, or upload with the single-asset form.

## Websites

One backend serves many websites. Everything (blog posts, blog categories/tags, assets, asset categories) belongs to a website.

Admin workflow (`/admin/`):
1. **Websites → Add**: name + slug (the slug is used in API URLs and as the R2 folder).
2. **Blog → Categories / Tags**: pick the website; categories have a description.
3. **Assets → Asset categories** and **Asset types** (per website). They are linked both ways: a category can contain many types, and a type can belong to many categories (e.g. category *25mm Buckle* → types *Turning*, *Rolling*; type *Turning* → categories *20mm*, *25mm*, *32mm*). Edit the links from either page. **Assets → Bulk upload** to pick a website (+ optional category and type) and upload many photos at once, or **Assets → Add** for a single file (optionally pick a category and one of its types) (stored in R2 at `<site-slug>/YYYY/MM/`). Copy the URL from the asset page to use in posts.
4. **Blog → Posts**: pick the website, paste the body as **Markdown** (see below), set status to Published and a publish date (future dates stay hidden until then).

### Writing posts (Markdown)

Ask your AI tool for Markdown (or use its *Copy as Markdown*) and paste it into **Body**. The editor shows a live preview rendered by the server, exactly as the website will show it.

- Headings, lists, **bold**, links, tables, fenced code, footnotes (`[^1]`) and `> quotes` all work.
- **Insert asset** (photo icon in the toolbar) searches this website's assets and inserts `![alt](asset:S-1771)`. You can also type it yourself: `asset:<code>` uses the asset's file name without extension (or its id). Unknown codes block saving with an error listing them.
- YouTube, Vimeo and Google Maps `<iframe>` embeds may be pasted as raw HTML.
- Everything is sanitized to plain structure: colours, fonts, classes, inline styles, `<style>` and `<script>` are removed, so each website applies its own theme.
- Excerpt, reading time and the table of contents are filled in automatically on save. After renaming or replacing assets, run `python manage.py render_posts [--site <slug>]`.

Older posts written in the rich-text editor are kept with **Format = HTML** (under *Legacy HTML*) and are sanitized the same way.

Category, tag and cover must belong to the same website as the post (enforced in admin and API).

## API

Asset lists are paginated **20 per page** (`?page=2`, `?page_size=` up to 100) and return
`count`, `page`, `page_size`, `total_pages`, `next`, `previous`, `results`. Filters accept comma-separated
slugs, e.g. `?category=pin-buckle&type=35-mm,40-mm`. Each asset includes `code` (file name without extension),
`category_name` and `type_name`. Results are ordered newest first, with a stable tiebreak.

All content is scoped by website slug. Reads are public (published posts only); writes need auth.

| Endpoint | Notes |
|---|---|
| `GET /api/sites/` | Active websites |
| `/api/sites/<site>/posts/` | List (12 per page, `?page=` `?page_size=` up to 100): `slug, title, excerpt, cover{url,alt}, category{slug,name}, tags, published_at, reading_minutes`. `?category=` `?tag=` `?search=`, `?status=` (staff) |
| `/api/sites/<site>/posts/<slug>/` | Adds `content_html` (sanitized, ready to inject), `toc` `[{id,text,level}]`, `author` (display name), `tags_detail`, `cover_detail`, `adjacent{previous,next}`. Raw `body`/`format`/`status` only for staff |
| `/api/sites/<site>/categories/`, `/tags/` | Read: everyone. Write: staff |
| `/api/sites/<site>/assets/` | Multipart upload with `file` (+ `category`, `type` slugs, `alt_text`). `?category=` `?type=` `?mime=image/`. Delete removes the R2 object |
| `/api/sites/<site>/assets/facets/` | Counts for filter UIs: `categories` (respecting `?type=`), `types` linked to `?category=` (with counts), `total` |
| `/api/sites/<site>/asset-categories/` | `types`: list of type slugs; `?type=<slug>`. Read: everyone. Write: staff |
| `/api/sites/<site>/asset-types/` | `categories`: list of category slugs; `?category=<slug>`. Read: everyone. Write: staff |
| `POST /api/auth/token/` | `username`, `password` → `{"token": ...}`; send `Authorization: Token <token>` |

Example:
```bash
curl http://127.0.0.1:8000/api/sites/my-site/posts/?category=news
TOKEN=$(curl -s -d username=admin -d password=pass http://127.0.0.1:8000/api/auth/token/ | python -c 'import sys,json;print(json.load(sys.stdin)["token"])')
curl -H "Authorization: Token $TOKEN" -F file=@cover.png -F category=banners http://127.0.0.1:8000/api/sites/my-site/assets/
```

Note: `prefetch_related()` is not supported by the MongoDB backend; use `select_related()` only.
