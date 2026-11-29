const Stripe = require('stripe');

// Vercel requires raw body parsing to verify Stripe webhook signatures
module.exports.config = {
  api: {
    bodyParser: false,
  },
};

async function readRawBody(req) {
  const chunks = [];
  for await (const chunk of req) {
    chunks.push(typeof chunk === 'string' ? Buffer.from(chunk) : chunk);
  }
  return Buffer.concat(chunks);
}

async function updateGitHubVendors(mutateFn, commitMsg) {
  const repo = process.env.GITHUB_REPO; // format: owner/repo
  const token = process.env.GITHUB_TOKEN;
  const path = 'data/featured_vendors.json';
  const apiUrl = `https://api.github.com/repos/${repo}/contents/${path}`;
  const headers = {
    Authorization: `Bearer ${token}`,
    Accept: 'application/vnd.github+json',
    'User-Agent': 'FedTrade-Stripe-Webhook',
  };

  const getRes = await fetch(apiUrl, { headers });
  if (!getRes.ok) {
    throw new Error(`GitHub GET failed: ${getRes.status}`);
  }
  const fileData = await getRes.json();
  const decoded = JSON.parse(Buffer.from(fileData.content, 'base64').toString('utf8'));
  const updated = mutateFn(decoded);

  const putRes = await fetch(apiUrl, {
    method: 'PUT',
    headers: { ...headers, 'Content-Type': 'application/json' },
    body: JSON.stringify({
      message: commitMsg,
      content: Buffer.from(JSON.stringify(updated, null, 2) + '\n').toString('base64'),
      sha: fileData.sha,
    }),
  });

  if (!putRes.ok) {
    const errText = await putRes.text();
    throw new Error(`GitHub PUT failed: ${putRes.status} ${errText}`);
  }
}

function getCustomField(session, key) {
  const fields = session.custom_fields || [];
  const found = fields.find((f) => f.key === key);
  if (!found) return '';
  if (found.text && found.text.value) return found.text.value.trim();
  if (found.dropdown && found.dropdown.value) return found.dropdown.value.trim();
  return '';
}

module.exports = async function handler(req, res) {
  if (req.method !== 'POST') {
    return res.status(405).json({ error: 'Method not allowed' });
  }

  const stripe = new Stripe(process.env.STRIPE_SECRET_KEY);
  const sig = req.headers['stripe-signature'];
  const rawBody = await readRawBody(req);

  let event;
  try {
    event = stripe.webhooks.constructEvent(rawBody, sig, process.env.STRIPE_WEBHOOK_SECRET);
  } catch (err) {
    console.error('Webhook signature verification failed:', err.message);
    return res.status(400).send(`Webhook Error: ${err.message}`);
  }

  try {
    if (event.type === 'checkout.session.completed') {
      const session = event.data.object;
      const companyName = getCustomField(session, 'company_name') || session.customer_details?.name || 'New Featured Partner';
      const websiteUrl = getCustomField(session, 'website_url') || '';
      const naicsCode = getCustomField(session, 'naics_code') || 'ALL';
      const autoApprove = process.env.AUTO_APPROVE_VENDORS === 'true';

      await updateGitHubVendors(
        (doc) => {
          const vendors = Array.isArray(doc.vendors) ? doc.vendors : [];
          vendors.push({
            subscriptionId: session.subscription || session.id,
            companyName,
            websiteUrl,
            naicsCode,
            tagline: `Verified partner serving NAICS ${naicsCode} federal bidders.`,
            status: autoApprove ? 'active' : 'pending_review',
            createdAt: new Date().toISOString(),
          });
          return { vendors };
        },
        `feat: add featured vendor ${companyName}`
      );
    }

    if (event.type === 'customer.subscription.deleted') {
      const sub = event.data.object;
      await updateGitHubVendors(
        (doc) => {
          const vendors = (doc.vendors || []).map((v) =>
            v.subscriptionId === sub.id ? { ...v, status: 'expired' } : v
          );
          return { vendors };
        },
        `chore: expire featured vendor subscription ${sub.id}`
      );
    }

    return res.status(200).json({ received: true });
  } catch (err) {
    console.error('Webhook handler error:', err);
    return res.status(500).json({ error: 'Internal handler error' });
  }
};
