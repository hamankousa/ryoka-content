// Rebuilds the song lists the app reads:
//
// - manifest.v2.json: what the app reads from now on. Lists only files that exist, each with
//   its size and SHA-256, so the app can check a download and skip a song's missing parts
//   (no vocal, no piano, no score).
//   A song may also carry the melody a program wrote down from its vocal recording
//   (audio/transcribed/<id>.midi, see docs/transcribed-melody.md): transcribedMidiUrl with its
//   size, hash and how sure it is (transcribedConfidence, from audio/transcribed/index.json).
// - manifest.json: the older format, kept for app builds already installed. Those require every
//   URL (vocal, piano, lyrics, score PDF) on every song and stop loading the whole list when one
//   is missing, so this file keeps naming them even when the file does not exist.
//
// Both the title and the people of a song also get their readings (titleRuby, searchKana, from
// search-readings.json) in manifest.v2.json, so the app can find a song typed in hiragana.
//
// updatedAt of a song only moves when its files change (a file added, removed or with other
// content), so rebuilding on a fresh checkout does not mark every song as updated in the app.
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const { scoreImageUrls } = require('./score-images');
const { loadReadings } = require('./search-readings');

const root = __dirname;
const manifestPath = path.join(root, 'manifest.json');
const manifestV2Path = path.join(root, 'manifest.v2.json');
const lyricsDir = path.join(root, 'lyrics');
const vocalDir = path.join(root, 'audio', 'vocal');
const transcribedIndexPath = path.join(root, 'audio', 'transcribed', 'index.json');

const readJsonIfExists = (filePath) =>
  fs.existsSync(filePath) ? JSON.parse(fs.readFileSync(filePath, 'utf8')) : null;

const existing = readJsonIfExists(manifestPath) || { songs: [] };
const existingMap = new Map((existing.songs || []).map((song) => [song.id, song]));
const existingV2 = readJsonIfExists(manifestV2Path);
const existingV2Map = new Map(((existingV2 && existingV2.songs) || []).map((song) => [song.id, song]));
const nowIso = new Date().toISOString();
// How sure each transcribed melody is, written by the transcription tool next to the files.
const transcribedIndex = (readJsonIfExists(transcribedIndexPath) || {}).songs || {};
const CONFIDENCE_WORDS = ['high', 'medium', 'low'];

const eraOrder = ['m', 't', 's', 'h', 'r', 'a'];
const eraRank = (id) => {
  const key = (id || '').charAt(0).toLowerCase();
  const idx = eraOrder.indexOf(key);
  return idx === -1 ? eraOrder.length : idx;
};

const splitId = (id) => {
  const match = String(id).match(/^([a-zA-Z]+)(\d+)([a-zA-Z]*)$/);
  if (!match) {
    return { num: Number.MAX_SAFE_INTEGER, suffix: id };
  }
  return { num: Number(match[2]), suffix: match[3] || '' };
};

const decodeHtmlEntities = (value) =>
  String(value)
    .replace(/&nbsp;/gi, ' ')
    .replace(/&lt;/gi, '<')
    .replace(/&gt;/gi, '>')
    .replace(/&amp;/gi, '&')
    .replace(/&quot;/gi, '"')
    .replace(/&#39;/gi, "'");

const stripTagsToText = (htmlLike) =>
  decodeHtmlEntities(String(htmlLike).replace(/<[^>]+>/g, ' '))
    .replace(/\s+/g, ' ')
    .trim();

const extractRoleBlock = (html, role) => {
  const escapedRole = role.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const pattern = new RegExp(
    `<([a-zA-Z0-9:-]+)[^>]*\\bdata-role\\s*=\\s*["']${escapedRole}["'][^>]*>([\\s\\S]*?)<\\/\\1>`,
    'i'
  );
  const match = html.match(pattern);
  return match ? match[2] : null;
};

const parseV2Metadata = (html) => {
  const yearBlock = extractRoleBlock(html, 'yearLabel');
  const titleBlock = extractRoleBlock(html, 'title');
  if (!yearBlock && !titleBlock) {
    return null;
  }

  const yearLabel = stripTagsToText(yearBlock || '');
  const title = stripTagsToText(titleBlock || '') || yearLabel;

  const creditsBlock = extractRoleBlock(html, 'credits');
  const credits = [];
  if (creditsBlock) {
    const ddMatches = [...creditsBlock.matchAll(/<dd\b[^>]*>([\s\S]*?)<\/dd>/gi)];
    if (ddMatches.length > 0) {
      for (const match of ddMatches) {
        const text = stripTagsToText(match[1]);
        if (text) {
          credits.push(text);
        }
      }
    } else {
      const itemMatches = [
        ...creditsBlock.matchAll(
          /<div\b[^>]*class\s*=\s*["'][^"']*\bcredit-item\b[^"']*["'][^>]*>([\s\S]*?)<\/div>/gi
        ),
      ];
      for (const match of itemMatches) {
        const text = stripTagsToText(match[1]);
        if (text) {
          credits.push(text);
        }
      }
    }
  }

  return {
    yearLabel,
    title,
    credits,
  };
};

const normalizeBodyLines = (html) => {
  const bodyMatch = html.match(/<body[^>]*>([\s\S]*?)<\/body>/i);
  const body = bodyMatch ? bodyMatch[1] : html;
  const lineified = body
    .replace(/<\s*br\s*\/?\s*>/gi, '\n')
    .replace(/<\s*\/p\s*>/gi, '\n')
    .replace(/<\s*p[^>]*>/gi, '\n');

  const stripped = lineified
    .replace(/<[^>]+>/g, '')
    .replace(/&nbsp;/g, ' ')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&amp;/g, '&');

  return stripped
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
};

const isLyricStart = (line) => /^[\(（]?[0-9０-９]+[\)）]?[\.．]/.test(line);
const isParenthesized = (line) => /^\(.*\)$/.test(line) || /^（.*）$/.test(line);
const parseV1Metadata = (html, id) => {
  const lines = normalizeBodyLines(html);
  const yearLabel = lines[0] || id;
  const title = lines[1] || yearLabel;

  const credits = [];
  for (const line of lines.slice(2)) {
    if (isLyricStart(line)) break;
    if (!line || isParenthesized(line)) continue;
    credits.push(line);
  }

  return {
    yearLabel,
    title,
    credits,
  };
};

const normalizeAltLabel = (value) => {
  const map = {
    'taiko-nashi': '太鼓なし',
    guitar: 'ギター',
    old: '旧録音',
  };
  if (map[value]) return map[value];
  return value.replace(/[-_]/g, ' ');
};
const collectVocalAlternates = (songId) => {
  if (!fs.existsSync(vocalDir)) return [];
  const prefix = `${songId}__alt_`;
  const files = fs
    .readdirSync(vocalDir)
    .filter((name) => name.startsWith(prefix) && name.endsWith('.mp3'))
    .sort((a, b) => a.localeCompare(b, 'ja'));

  return files.map((name) => {
    const suffix = name.slice(prefix.length, -'.mp3'.length);
    return {
      id: suffix,
      label: normalizeAltLabel(suffix),
      mp3Url: `audio/vocal/${name}`,
    };
  });
};

const files = fs
  .readdirSync(lyricsDir)
  .filter((name) => name.endsWith('.html') && !name.startsWith('_'));
files.sort((leftName, rightName) => {
  const left = path.basename(leftName, '.html');
  const right = path.basename(rightName, '.html');

  const rankDiff = eraRank(left) - eraRank(right);
  if (rankDiff !== 0) return rankDiff;

  const l = splitId(left);
  const r = splitId(right);
  if (l.num !== r.num) return l.num - r.num;

  const suffixDiff = l.suffix.localeCompare(r.suffix, 'ja');
  if (suffixDiff !== 0) return suffixDiff;

  return left.localeCompare(right, 'ja');
});

// A file of this folder, given as a path relative to it (as the manifest lists it).
// Returns its size and hash, or null when it is not there.
const describeFile = (relativePath) => {
  if (typeof relativePath !== 'string' || /^[a-z][a-z0-9+.-]*:|^\/|(^|\/)\.\.(\/|$)/i.test(relativePath)) {
    return null;
  }
  const fullPath = path.join(root, relativePath);
  if (!fs.existsSync(fullPath) || !fs.statSync(fullPath).isFile()) {
    return null;
  }
  const bytes = fs.readFileSync(fullPath);
  if (bytes.length === 0) {
    return null;
  }
  return {
    sizeBytes: bytes.length,
    sha256: crypto.createHash('sha256').update(bytes).digest('hex'),
  };
};

const readingsOf = loadReadings(root);
const missingReadings = [];
const missing = [];
const describeOrNote = (id, relativePath) => {
  const info = describeFile(relativePath);
  if (!info) {
    missing.push(`${id}: ${relativePath}`);
  }
  return info;
};

// Every file of a song with its content, to see whether anything changed since the last build.
// The transcribed melody is left out on purpose: the app never saves it (it always plays it
// from this site), so a new or changed one must not mark saved songs as "updated".
const fingerprint = (song) => {
  const entries = [];
  const add = (url, sha256) => {
    if (url) entries.push(`${url}=${sha256 || ''}`);
  };
  const audio = song.audio || {};
  add(audio.vocalMp3Url, audio.vocalSha256);
  add(audio.pianoMp3Url, audio.pianoSha256);
  for (const alternate of audio.vocalAlternates || []) add(alternate.mp3Url, alternate.sha256);
  add(song.lyrics && song.lyrics.htmlUrl, song.lyrics && song.lyrics.sha256);
  const score = song.score || {};
  add(score.pdfUrl, score.sha256);
  (score.imageUrls || []).forEach((url, index) => add(url, (score.imageSha256 || [])[index]));
  return entries.sort().join('\n');
};

const pickUpdatedAt = (id, nextSong) => {
  const previousV2 = existingV2Map.get(id);
  if (previousV2) {
    return fingerprint(previousV2) === fingerprint(nextSong) ? previousV2.updatedAt : nowIso;
  }
  // First build with file hashes: keep the date the song already had.
  const previous = existingMap.get(id);
  if (previous && previous.updatedAt) {
    return previous.updatedAt;
  }
  return nowIso;
};

const songs = files.map((name, index) => {
  const id = path.basename(name, '.html');
  const current = existingMap.get(id) || {};
  const currentAudio = current.audio || {};
  const html = fs.readFileSync(path.join(lyricsDir, name), 'utf8');
  const v2 = parseV2Metadata(html);
  const v1 = parseV1Metadata(html, id);
  const yearLabel = v2 ? v2.yearLabel || v1.yearLabel : v1.yearLabel;
  const title = v2 ? v2.title || v1.title : v1.title;
  const credits = v2 ? v2.credits : v1.credits;

  const readings = readingsOf({ id, title, yearLabel, credits });
  missingReadings.push(...readings.missing);

  const vocalUrl = currentAudio.vocalMp3Url || `audio/vocal/${id}.mp3`;
  const pianoUrl = currentAudio.pianoMp3Url || `audio/piano/${id}.midi`;
  const lyricsUrl = `lyrics/${id}.html`;
  const pdfUrl = `score/${id}.pdf`;
  const imageUrls = scoreImageUrls(id);

  const vocal = describeOrNote(id, vocalUrl);
  const piano = describeOrNote(id, pianoUrl);
  const lyrics = describeFile(lyricsUrl);
  const pdf = describeOrNote(id, pdfUrl);
  const images = imageUrls.map((url) => describeFile(url));
  // Only for songs with a vocal recording: the melody is made from it.
  const transcribedUrl = `audio/transcribed/${id}.midi`;
  const transcribed = vocal ? describeFile(transcribedUrl) : null;
  const transcribedConfidence = (transcribedIndex[id] || {}).confidence;
  const vocalAlternates = collectVocalAlternates(id)
    .map((alternate) => ({ alternate, info: describeFile(alternate.mp3Url) }))
    .filter(({ info }) => info)
    .map(({ alternate, info }) => ({ ...alternate, ...info }));

  const wantedSource = currentAudio.defaultSource || 'vocal';
  const available = { vocal: Boolean(vocal), piano: Boolean(piano) };
  const defaultSource = available[wantedSource]
    ? wantedSource
    : available.vocal
      ? 'vocal'
      : available.piano
        ? 'piano'
        : undefined;

  const v2Song = {
    id,
    title,
    ...(readings.titleRuby ? { titleRuby: readings.titleRuby } : {}),
    yearLabel,
    credits,
    searchKana: readings.searchKana,
    updatedAt: '',
    audio: {
      ...(vocal ? { vocalMp3Url: vocalUrl, vocalSizeBytes: vocal.sizeBytes, vocalSha256: vocal.sha256 } : {}),
      ...(piano ? { pianoMp3Url: pianoUrl, pianoSizeBytes: piano.sizeBytes, pianoSha256: piano.sha256 } : {}),
      ...(vocalAlternates.length > 0 ? { vocalAlternates } : {}),
      ...(transcribed
        ? {
            transcribedMidiUrl: transcribedUrl,
            transcribedSizeBytes: transcribed.sizeBytes,
            transcribedSha256: transcribed.sha256,
            ...(CONFIDENCE_WORDS.includes(transcribedConfidence) ? { transcribedConfidence } : {}),
          }
        : {}),
      ...(defaultSource ? { defaultSource } : {}),
    },
    lyrics: { htmlUrl: lyricsUrl, ...lyrics },
    score: {
      ...(pdf ? { pdfUrl, sizeBytes: pdf.sizeBytes, sha256: pdf.sha256 } : {}),
      ...(imageUrls.length > 0 && images.every(Boolean)
        ? {
            imageUrls,
            imageSizeBytes: images.map((info) => info.sizeBytes),
            imageSha256: images.map((info) => info.sha256),
          }
        : {}),
    },
    order: index + 1,
  };
  v2Song.updatedAt = pickUpdatedAt(id, v2Song);

  // The older format: every URL present, as installed app builds require.
  const legacySong = {
    id,
    title,
    yearLabel,
    credits,
    updatedAt: v2Song.updatedAt,
    audio: {
      vocalMp3Url: vocalUrl,
      pianoMp3Url: pianoUrl,
      ...(vocalAlternates.length > 0
        ? { vocalAlternates: vocalAlternates.map(({ id: altId, label, mp3Url }) => ({ id: altId, label, mp3Url })) }
        : {}),
      defaultSource: currentAudio.defaultSource || 'vocal',
    },
    lyrics: { htmlUrl: lyricsUrl },
    score: {
      pdfUrl,
      ...(v2Song.score.imageUrls ? { imageUrls: v2Song.score.imageUrls } : {}),
    },
    order: index + 1,
  };

  return { v2Song, legacySong };
});

const v2Songs = songs.map(({ v2Song }) => v2Song);
const legacySongs = songs.map(({ legacySong }) => legacySong);

// The data version only moves when something in the list changed.
const unchanged =
  existingV2 &&
  JSON.stringify(existingV2.songs) === JSON.stringify(v2Songs) &&
  JSON.stringify(existing.songs) === JSON.stringify(legacySongs);
const version = unchanged ? existingV2.version : nowIso.slice(0, 10);

fs.writeFileSync(manifestV2Path, JSON.stringify({ version, songs: v2Songs }, null, 2) + '\n', 'utf8');
fs.writeFileSync(manifestPath, JSON.stringify({ version, songs: legacySongs }, null, 2) + '\n', 'utf8');
console.log(`Updated manifest.v2.json and manifest.json with ${songs.length} songs (version ${version}).`);
console.log(`Songs with a transcribed melody: ${v2Songs.filter((song) => song.audio.transcribedMidiUrl).length}`);
if (missing.length > 0) {
  console.log(`Not in manifest.v2.json (no such file): ${missing.length}`);
  for (const line of missing) console.log(`  ${line}`);
}
if (missingReadings.length > 0) {
  console.log(`No reading in search-readings.json (not found when typed in hiragana): ${missingReadings.length}`);
  for (const line of missingReadings) console.log(`  ${line}`);
}
