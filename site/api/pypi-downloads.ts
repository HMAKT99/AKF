import type { VercelRequest, VercelResponse } from '@vercel/node';

// pypistats.org sends no CORS headers, so the browser cannot call it directly.
const PYPI_STATS = 'https://pypistats.org/api/packages/akf/recent';

export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (req.method !== 'GET') {
    return res.status(405).json({ error: 'Method not allowed' });
  }
  // pypistats updates once a day; cache for an hour at the edge.
  res.setHeader('Cache-Control', 's-maxage=3600, stale-while-revalidate=86400');
  res.setHeader('Access-Control-Allow-Origin', '*');

  try {
    const r = await fetch(PYPI_STATS);
    if (!r.ok) return res.status(502).json({ error: 'pypistats unavailable' });
    const data = await r.json();
    return res.status(200).json({ lastMonth: data?.data?.last_month ?? null });
  } catch {
    return res.status(502).json({ error: 'pypistats unavailable' });
  }
}
