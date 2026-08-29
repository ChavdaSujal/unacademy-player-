const PLAYER_ORIGIN = 'https://player.uacdn.net';
const UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36';

exports.handler = async function(event, context) {
  const url = event.queryStringParameters && event.queryStringParameters.url;
  if (!url) {
    return { statusCode: 400, body: 'Missing URL parameter' };
  }

  const reqHeaders = {
    'User-Agent': UA,
    'Origin': PLAYER_ORIGIN,
    'Referer': `${PLAYER_ORIGIN}/`
  };

  const range = event.headers && (event.headers.range || event.headers.Range);
  if (range) reqHeaders['Range'] = range;

  try {
    const res = await fetch(url, { headers: reqHeaders });
    const ab = await res.arrayBuffer();
    const buf = Buffer.from(ab);

    const resHeaders = {
      'Access-Control-Allow-Origin': '*',
      'Content-Type': res.headers.get('content-type') || 'application/octet-stream',
      'Accept-Ranges': 'bytes'
    };
    if (res.headers.has('content-range')) resHeaders['Content-Range'] = res.headers.get('content-range');
    if (res.headers.has('content-length')) resHeaders['Content-Length'] = res.headers.get('content-length');

    return {
      statusCode: res.status,
      headers: resHeaders,
      body: buf.toString('base64'),
      isBase64Encoded: true
    };
  } catch (err) {
    return { statusCode: 500, body: 'Proxy Error: ' + err.message };
  }
};
