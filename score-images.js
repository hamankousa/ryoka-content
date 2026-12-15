// Lists the page images made by render-score-images.sh for one song.
const fs = require('fs');
const path = require('path');

const imgDir = path.join(__dirname, 'score', 'img');

function scoreImageUrls(id) {
  const urls = [];
  for (let n = 1; fs.existsSync(path.join(imgDir, `${id}-${n}.png`)); n += 1) {
    urls.push(`score/img/${id}-${n}.png`);
  }
  return urls;
}

module.exports = { scoreImageUrls };
