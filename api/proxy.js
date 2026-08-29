const PLAYER_ORIGIN = 'https://player.uacdn.net';
const UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36';

module.exports = async function(req, res) {
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'GET, HEAD, OPTIONS');
  res.setHeader('Access-Control-Allow-Headers', '*');

  if (req.method === 'OPTIONS') {
    return res.status(200).end();
  }

  const url = req.query.url;
  if (!url) {
    return res.status(400).send('Missing URL parameter');
  }

  const reqHeaders = {
    'User-Agent': UA,
    'Origin': PLAYER_ORIGIN,
    'Referer': `${PLAYER_ORIGIN}/`
  };

  const range = req.headers.range;
  if (range) reqHeaders['Range'] = range;

  try {
    const upstream = await fetch(url, { headers: reqHeaders });
    const ab = await upstream.arrayBuffer();
    const buf = Buffer.from(ab);

    res.setHeader('Content-Type', upstream.headers.get('content-type') || 'application/octet-stream');
    res.setHeader('Accept-Ranges', 'bytes');
    if (upstream.headers.has('content-range')) res.setHeader('Content-Range', upstream.headers.get('content-range'));
    if (upstream.headers.has('content-length')) res.setHeader('Content-Length', upstream.headers.get('content-length'));

    return res.status(upstream.status).send(buf);
  } catch (err) {
    return res.status(500).send('Proxy Error: ' + err.message);
  }
};
