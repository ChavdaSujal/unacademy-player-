const zlib = require('zlib');

const PLAYER_ORIGIN = 'https://player.uacdn.net';
const UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36';

function parseTarget(inputStr) {
  const s = (inputStr || '').trim();
  if (s.includes('/lesson-raw/')) {
    const m = s.match(/\/lesson-raw\/([A-Za-z0-9]+)/);
    if (m) {
      const uid = m[1].toUpperCase();
      return {
        type: 'direct_media',
        media_uid: uid,
        class_uid: uid,
        media_url: `https://uamedia.uacdn.net/lesson-raw/${uid}/output.webm`,
        data_url: `https://player.uacdn.net/lesson-raw/${uid}/data.json`,
        title: `Lesson ${uid}`,
        educator: 'Educator'
      };
    }
  }

  for (const marker of ['/class/', '/lesson/']) {
    if (s.includes(marker)) {
      const rest = s.split(marker)[1];
      const parts = rest.split(/[\/&?#]/);
      if (parts.length >= 2 && isValidUid(parts[1])) return { type: 'class_uid', class_uid: parts[1].toUpperCase() };
      if (parts.length >= 1 && isValidUid(parts[0])) return { type: 'class_uid', class_uid: parts[0].toUpperCase() };
    }
  }

  if (s.includes('liveclass=')) {
    const part = s.split('liveclass=')[1].split('&')[0].split('#')[0];
    if (isValidUid(part)) return { type: 'class_uid', class_uid: part.toUpperCase() };
  }

  if (isValidUid(s)) {
    if (s.length >= 16) {
      return {
        type: 'direct_media',
        media_uid: s.toUpperCase(),
        class_uid: s.toUpperCase(),
        media_url: `https://uamedia.uacdn.net/lesson-raw/${s.toUpperCase()}/output.webm`,
        data_url: `https://player.uacdn.net/lesson-raw/${s.toUpperCase()}/data.json`,
        title: `Lesson ${s.toUpperCase()}`,
        educator: 'Educator'
      };
    }
    return { type: 'class_uid', class_uid: s.toUpperCase() };
  }

  throw new Error('Invalid URL or UID');
}

function isValidUid(s) {
  return s && s.length >= 6 && /^[a-zA-Z0-9]+$/.test(s);
}

exports.handler = async function(event, context) {
  if (event.httpMethod === 'OPTIONS') {
    return {
      statusCode: 200,
      headers: {
        'Access-Control-Allow-Origin': '*',
        'Access-Control-Allow-Headers': '*',
        'Access-Control-Allow-Methods': '*'
      },
      body: ''
    };
  }

  try {
    const body = event.body ? JSON.parse(event.body) : {};
    const url = body.url || '';
    const token = body.token || process.env.UNACADEMY_TOKEN || '';

    if (!url) {
      return {
        statusCode: 400,
        headers: { 'Content-Type': 'application/json', 'Access-Control-Allow-Origin': '*' },
        body: JSON.stringify({ error: 'URL required' })
      };
    }

    const parsed = parseTarget(url);
    let meta = {};

    if (parsed.type === 'direct_media') {
      meta = {
        class_uid: parsed.media_uid,
        media_uid: parsed.media_uid,
        title: `Lesson ${parsed.media_uid}`,
        educator: 'Educator',
        media_host: 'uamedia.uacdn.net',
        data_host: 'player.uacdn.net',
        webm_file: 'output.webm',
        media_url: `https://uamedia.uacdn.net/lesson-raw/${parsed.media_uid}/output.webm`,
        data_url: `https://player.uacdn.net/lesson-raw/${parsed.media_uid}/data.json`,
        duration_sec: 0,
        duration_min: 0
      };
    } else {
      const uid = parsed.class_uid;
      const headers = {
        'Authorization': token ? `Bearer ${token.trim()}` : '',
        'Accept': 'application/json, text/plain, */*',
        'Origin': PLAYER_ORIGIN,
        'Referer': `${PLAYER_ORIGIN}/`,
        'User-Agent': UA
      };

      const [detRes, repRes] = await Promise.all([
        fetch(`https://api.unacademy.com/v1/uplus/classes/${uid}/details/`, { headers }),
        fetch(`https://unacademy.com/api/v1/uplus/classes/${uid}/replay_token/?include_meta_json=1`, { headers })
      ]);

      if (!detRes.ok || !repRes.ok) {
        throw new Error(`API fetch failed: details=${detRes.status}, replay=${repRes.status}`);
      }

      const details = await detRes.json();
      const replay = await repRes.json();

      let media_uid = '';
      const vUrl = details.video_url || details.videoUrl || '';
      if (vUrl.includes('uid=')) {
        media_uid = vUrl.split('uid=')[1].split('&')[0].split('#')[0];
      }

      const cfg = replay.domain_config || {};
      const media_host = cfg.media_domain || 'uamedia.uacdn.net';
      const data_host = cfg.data_domain || 'player.uacdn.net';
      const metaJson = replay.meta_json || {};
      const webm_file = (metaJson.webm_video_file || {}).file || 'output.webm';

      let duration = 0;
      if (metaJson.range && typeof metaJson.range === 'object') {
        const keys = Object.keys(metaJson.range).map(Number).filter(n => !isNaN(n));
        if (keys.length > 0) duration = Math.max(...keys) / 1e6;
      }
      if (duration === 0) duration = Number(details.video_duration || 0);

      const author = details.author || {};
      const educator = author.name || `${author.first_name || ''} ${author.last_name || ''}`.trim() || 'Educator';

      meta = {
        class_uid: uid,
        media_uid,
        title: details.name || uid,
        educator,
        duration_sec: duration,
        duration_min: Math.round((duration / 60) * 10) / 10,
        media_url: media_uid ? `https://${media_host}/lesson-raw/${media_uid}/${webm_file}` : '',
        data_url: media_uid ? `https://${data_host}/lesson-raw/${media_uid}/data.json` : ''
      };
    }

    let eventsList = [];
    if (meta.data_url) {
      try {
        const dataRes = await fetch(meta.data_url, {
          headers: {
            'User-Agent': UA,
            'Origin': PLAYER_ORIGIN,
            'Referer': `${PLAYER_ORIGIN}/`
          }
        });
        if (dataRes.ok) {
          const ab = await dataRes.arrayBuffer();
          const buf = Buffer.from(ab);
          let text = '';
          try {
            text = zlib.gunzipSync(buf).toString('utf-8');
          } catch (e) {
            text = buf.toString('utf-8');
          }
          const raw = JSON.parse(text);
          if (Array.isArray(raw)) {
            for (const chunk of raw) {
              if (Array.isArray(chunk)) eventsList.push(...chunk);
              else if (typeof chunk === 'object') eventsList.push(chunk);
            }
          }
        }
      } catch (e) {
        console.error('data.json fetch error:', e);
      }
    }

    const slides = {};
    const slideChanges = [];
    const strokesBySlide = {};
    const laserPointers = [];

    let currentSlideId = 1;
    let penColor = '#2C3844';
    let penMode = 'marker';
    let penScale = 1.0;
    let eraserScale = 1.0;
    let openStroke = null;

    for (const ev of eventsList) {
      const plugin = ev.plugin || '';
      const rawB = ev.data || {};
      const inner = (rawB.data && typeof rawB.data === 'object' ? rawB.data : rawB) || {};
      const kind = inner.e || '';
      const pTime = ev.p_time || 0;
      const tSec = pTime / 1e6;

      if (plugin === 'dcn') {
        if (kind === 'as') {
          const sId = inner.i;
          const sUrl = inner.u;
          if (sId !== undefined && sUrl && !slides[sId]) {
            slides[sId] = {
              id: sId,
              url: sUrl,
              first_seen_sec: tSec,
              background: inner.bc || '#000000'
            };
          }
        } else if (kind === 'sc') {
          const sId = inner.s;
          if (sId !== undefined) {
            currentSlideId = sId;
            slideChanges.push({ t_us: pTime, slide_id: sId });
          }
        } else if (kind === 'cc' && inner.c) {
          penColor = inner.c;
        } else if (kind === 'mc' && inner.m) {
          penMode = inner.m;
        } else if (kind === 'pstc' && inner.s) {
          penScale = parseFloat(inner.s) || 1.0;
        } else if (kind === 'estc' && inner.s) {
          eraserScale = parseFloat(inner.s) || 1.0;
        }
      } else if (plugin === 'cw') {
        const targetSlide = rawB.id !== undefined ? rawB.id : currentSlideId;
        if (!strokesBySlide[targetSlide]) strokesBySlide[targetSlide] = [];

        if (kind === 'd') {
          const pt = inner.p;
          if (pt && typeof pt === 'object' && 'x' in pt && 'y' in pt) {
            const mode = inner.mode || penMode;
            const w = (eraserScale * 44 * (mode === 'eraser' ? 1 : 0) || (mode === 'highlighter' ? 24 : 3.8)) * penScale;
            openStroke = {
              start_us: pTime,
              end_us: pTime,
              mode,
              color: penColor,
              width: Math.round(w * 10) / 10,
              pts: [[Math.round(pt.x * 10000) / 10000, Math.round(pt.y * 10000) / 10000]]
            };
            laserPointers.push({ t_us: pTime, x: Math.round(pt.x * 10000) / 10000, y: Math.round(pt.y * 10000) / 10000 });
          }
        } else if (kind === 'm') {
          const pt = inner.p;
          if (pt && typeof pt === 'object' && 'x' in pt && 'y' in pt) {
            if (openStroke) {
              openStroke.pts.push([Math.round(pt.x * 10000) / 10000, Math.round(pt.y * 10000) / 10000]);
              openStroke.end_us = pTime;
            }
            laserPointers.push({ t_us: pTime, x: Math.round(pt.x * 10000) / 10000, y: Math.round(pt.y * 10000) / 10000 });
          }
        } else if (kind === 'u') {
          const pt = inner.p;
          if (openStroke) {
            if (pt && typeof pt === 'object' && 'x' in pt && 'y' in pt) {
              openStroke.pts.push([Math.round(pt.x * 10000) / 10000, Math.round(pt.y * 10000) / 10000]);
            }
            openStroke.end_us = pTime;
            strokesBySlide[targetSlide].push(openStroke);
            openStroke = null;
          }
          if (pt && typeof pt === 'object' && 'x' in pt && 'y' in pt) {
            laserPointers.push({ t_us: pTime, x: Math.round(pt.x * 10000) / 10000, y: Math.round(pt.y * 10000) / 10000 });
          }
        } else if (kind === 'p') {
          const pt = inner.p;
          if (pt && typeof pt === 'object' && 'x' in pt && 'y' in pt) {
            laserPointers.push({ t_us: pTime, x: Math.round(pt.x * 10000) / 10000, y: Math.round(pt.y * 10000) / 10000 });
          }
        } else if (kind === 'ea') {
          strokesBySlide[targetSlide] = [];
          openStroke = null;
        }
      }
    }

    return {
      statusCode: 200,
      headers: {
        'Content-Type': 'application/json',
        'Access-Control-Allow-Origin': '*'
      },
      body: JSON.stringify({
        status: 'ok',
        meta,
        slides,
        slide_changes: slideChanges,
        strokes_by_slide: strokesBySlide,
        laser_pointers: laserPointers,
        stream_url: meta.media_url ? `/api/proxy/media?url=${encodeURIComponent(meta.media_url)}` : ''
      })
    };
  } catch (err) {
    return {
      statusCode: 500,
      headers: { 'Content-Type': 'application/json', 'Access-Control-Allow-Origin': '*' },
      body: JSON.stringify({ error: err.message })
    };
  }
};
