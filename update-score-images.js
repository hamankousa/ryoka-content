// Adds score.imageUrls to manifest.json without touching anything else.
const fs = require('fs');
const path = require('path');
const { scoreImageUrls } = require('./score-images');

const manifestPath = path.join(__dirname, 'manifest.json');
const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
let withImages = 0;
for (const song of manifest.songs) {
  const urls = scoreImageUrls(song.id);
  if (urls.length > 0) {
    song.score = { ...song.score, imageUrls: urls };
    withImages += 1;
  } else if (song.score) {
    delete song.score.imageUrls;
  }
}
fs.writeFileSync(manifestPath, JSON.stringify(manifest, null, 2) + '\n', 'utf8');
console.log(`score images listed for ${withImages}/${manifest.songs.length} songs`);
