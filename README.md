# FedTrade Directory — Autonomous SAM.gov Bid & Contractor Directory

A lightweight, API-first programmatic directory for **Commercial Building Trades & Facilities Maintenance** federal bids (`238220` HVAC/Plumbing, `238210` Electrical, `561720` Janitorial, `561210` Facilities Support).

- **Zero local installs required:** Deploy 100% through your web browser using GitHub + Vercel.
- **Zero scrapers:** Pulls directly from the official [SAM.gov Get Opportunities Public API](https://open.gsa.gov/api/get-opportunities-public-api/).
- **Self-serve monetization:** Uses hosted [Stripe Checkout](https://docs.stripe.com/payments/checkout/how-checkout-works) + verified webhooks to publish and expire featured vendor listings automatically.

---

## 15-Minute Browser-Only Setup Checklist

### Step 1: Create Your GitHub Repository
1. Go to [github.com/new](https://github.com/new) and create a new repository (e.g., `fedtrade-directory`).
2. Click **uploading an existing file** and drag all files/folders from this unzipped folder into the repository, then commit to `main`.

### Step 2: Add GitHub Actions Secrets
In your GitHub repo, go to **Settings → Secrets and variables → Actions → New repository secret**:
- `SAM_API_KEY` *(Required)* — Your free Public API Key from [SAM.gov](https://sam.gov/) Account Details. (Note: personal keys expire every 90 days; set a quarterly reminder to rotate it.)
- `GEMINI_API_KEY` *(Optional)* — A [Google AI Studio](https://aistudio.google.com/) API key if you want automatic 2-sentence plain-English bid summaries via Gemini Flash (~$1–$5/mo). Without it, the script uses clean structured summaries at $0 cost.
- `STRIPE_CHECKOUT_URL` *(Optional)* — Your Stripe Payment Link URL for the "Get Featured ($149/mo)" button.

### Step 3: Run Your First Live Sync
1. Go to the **Actions** tab in your GitHub repo.
2. Click **Daily SAM.gov Bid Sync** → **Run workflow**.
3. Wait ~15 seconds. It will fetch live federal solicitations across the 4 NAICS codes, update `data/bids.json`, and generate the static HTML pages in `public/`.
   - *Rate-limit note:* This workflow makes only **4 API requests per day** (1 per NAICS code with `limit=1000`), staying comfortably under SAM.gov's 10 requests/day personal key limit.

### Step 4: Deploy to Vercel
1. Go to [vercel.com/new](https://vercel.com/new) and import your GitHub repository.
2. Vercel automatically detects `vercel.json` (static output in `public/`, serverless webhook in `api/stripe-webhook.js`).
3. Add these **Environment Variables** in Vercel Project Settings:
   - `STRIPE_SECRET_KEY` — Your Stripe secret key (`sk_live_...` or `sk_test_...`).
   - `STRIPE_WEBHOOK_SECRET` — Generated in Step 5 (`whsec_...`).
   - `GITHUB_TOKEN` — A GitHub Fine-Grained Personal Access Token with **Contents: Read & Write** permission on this repo.
   - `GITHUB_REPO` — `your-github-username/fedtrade-directory`
4. Click **Deploy**. Every daily GitHub Actions commit automatically redeploys your live site.

### Step 5: Wire Up Self-Serve Featured Listings (Stripe)
1. In Stripe Dashboard, create a recurring Product (e.g., **Featured Contractor Listing — $149/month**) and generate a **Payment Link**.
2. Add three **Custom Fields** to the Payment Link (exact keys):
   - `company_name` (Text — Company Name)
   - `website_url` (Text — Company Website URL)
   - `naics_code` (Dropdown — `238220`, `238210`, `561720`, `561210`)
3. In Stripe **Developers → Webhooks → Add endpoint**:
   - Endpoint URL: `https://YOUR-DOMAIN.vercel.app/api/stripe-webhook`
   - Events to listen for: `checkout.session.completed` and `customer.subscription.deleted`
4. Copy the Signing Secret (`whsec_...`) into Vercel's `STRIPE_WEBHOOK_SECRET` env var and redeploy once.

---

## What the Site Lists
`scripts/build_site.py` lists a notice only when `scripts/bid_status.py` confirms all three: its type is `Solicitation` or `Combined Synopsis/Solicitation`, its response deadline has not passed anywhere (a date-only deadline is not assumed to close at midnight, so it is held from about 10:00 UTC the day before until noon UTC the day after), and its place of performance is a U.S. state, D.C. or territory. Expired, overseas, presolicitation and uncertain notices stay in `data/bids.json` and are not counted as open bids. Two separate sections, never counted as open: **Upcoming** (confirmed-U.S. presolicitations not known to be expired or archived, labeled "Not accepting bids yet") and **Check deadline on SAM.gov** (confirmed-U.S. solicitations whose reported date has no closing time or time zone and has not definitely passed). Published state pages are kept and all stay linked from the homepage; a state with nothing confirmed says "No confirmed open bids for XX in this snapshot." Run `python3 scripts/report_bid_status.py` to see each notice's classification.

## Weekly 10-Minute Human Gate
- New paid vendor submissions are saved with `"status": "pending_review"` in `data/featured_vendors.json` by default so link-spam cannot auto-publish. Change `"pending_review"` to `"active"` right in GitHub's web editor (or set `AUTO_APPROVE_VENDORS=true` in Vercel if you want instant auto-publish).
- Check Stripe's Dispute dashboard once a week to stay well below the 0.75% dispute threshold.
