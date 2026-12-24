// Readings for the app's search: lets a song be found by typing its title, the writers' family
// names or its year in hiragana. Source: search-readings.json. Used by rebuild-manifest.js.
const fs = require('fs');
const path = require('path');

const READING = /([㐀-鿿豈-﫿々]+|[A-Za-z]+)\[([^\][]+)\]/g;

// Longest first, so 記念祭歌 is read as one word.
const YEAR_WORDS = [
  ['がん年度', 'がんねんど'],
  ['がん年', 'がんねん'],
  ['元年度', '1ねんど'],
  ['桜星会歌', 'おうせいかいか'],
  ['記念寄贈寮歌', 'きねんきぞうりょうか'],
  ['大東亜戦争', 'だいとうあせんそう'],
  ['札幌農学校', 'さっぽろのうがっこう'],
  ['記念祭歌', 'きねんさいか'],
  ['記念寮歌', 'きねんりょうか'],
  ['桜星会', 'おうせいかい'],
  ['卒業生', 'そつぎょうせい'],
  ['逍遙歌', 'しょうようか'],
  ['優勝歌', 'ゆうしょうか'],
  ['記念歌', 'きねんか'],
  ['恵迪寮', 'けいてきりょう'],
  ['百周年', 'ひゃくしゅうねん'],
  ['新々寮', 'しんしんりょう'],
  ['周年', 'しゅうねん'],
  ['年度', 'ねんど'],
  ['寮歌', 'りょうか'],
  ['寮々歌', 'りょうりょうか'],
  ['新寮', 'しんりょう'],
  ['閉寮', 'へいりょう'],
  ['開舎', 'かいしゃ'],
  ['開学', 'かいがく'],
  ['頌歌', 'しょうか'],
  ['校歌', 'こうか'],
  ['明治', 'めいじ'],
  ['大正', 'たいしょう'],
  ['昭和', 'しょうわ'],
  ['平成', 'へいせい'],
  ['令和', 'れいわ'],
  ['元年', '1ねん'],
  ['南', 'みなみ'],
  ['北', 'きた'],
  ['第', 'だい'],
  ['年', 'ねん'],
  ['回', 'かい'],
  ['期', 'き'],
  ['頃', 'ごろ'],
  ['贈', 'ぞう'],
];

const DIGITS = '〇一二三四五六七八九';

/** 四十五 -> 45, 百十 -> 110 (up to 999, which is all the year labels need). */
const kanjiNumbersToArabic = (text) =>
  text.replace(/[一二三四五六七八九十百]+/g, (word) => {
    let total = 0;
    let digit = 0;
    for (const char of word) {
      if (char === '百' || char === '十') {
        total += (digit || 1) * (char === '百' ? 100 : 10);
        digit = 0;
      } else {
        digit = DIGITS.indexOf(char);
      }
    }
    return String(total + digit);
  });

const yearKana = (label) => {
  let text = label;
  for (const [word, kana] of YEAR_WORDS) text = text.split(word).join(kana);
  return kanjiNumbersToArabic(text);
};

const loadReadings = (root) => {
  const { titles, surnames } = JSON.parse(fs.readFileSync(path.join(root, 'search-readings.json'), 'utf8'));
  // Longest first: 長谷部 before 長谷.
  const names = Object.keys(surnames).sort((left, right) => right.length - left.length);

  /** What the manifest carries for one song, and what is still missing a reading. */
  return ({ id, title, yearLabel, credits }) => {
    const missing = [];
    let titleRuby = titles[id];
    if (!titleRuby || titleRuby.replace(READING, '$1') !== title) {
      missing.push(`${id}: ${title}`);
      titleRuby = undefined;
    }

    // Some songs outside the years carry their title as the label; the title has its own readings.
    const kana = new Set(yearLabel === title ? [] : [yearKana(yearLabel)]);
    if (yearLabel.includes('元年')) kana.add(yearKana(yearLabel.replace('元年', 'がん年')));
    for (const credit of credits) {
      if (!/[君氏]|作歌|作曲/.test(credit)) continue;
      for (const person of credit.replace(/\s*(作歌|作曲|校閲|選曲).*$/, '').split('・')) {
        const surname = names.find((name) => person.trim().startsWith(name));
        if (surname) surnames[surname].forEach((reading) => kana.add(reading));
        else if (person.trim()) missing.push(`${id}: ${person.trim()}`);
      }
    }
    return { titleRuby, searchKana: [...kana], missing };
  };
};

module.exports = { loadReadings, yearKana, kanjiNumbersToArabic };
