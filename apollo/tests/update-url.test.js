'use strict';
// Tests fwURL() in wled00/data/update.htm (run: node --test apollo/tests/*.test.js)
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const html = fs.readFileSync(path.join(__dirname, '../../wled00/data/update.htm'), 'utf8');
const src = html.match(/function fwURL\(repo, asset\) \{[\s\S]*?\n\t\t\}\n/);
assert.ok(src, 'fwURL() not found in update.htm');
const fwURL = new Function(`${src[0]}; return fwURL;`)();

const asset = (repo, tag, name) => ({
  name,
  size: 1304816,
  browser_download_url: `https://github.com/${repo}/releases/download/${tag}/${name}`,
});

test('MLED-1 downloads from Apollo Pages', () => {
  const a = asset('ApolloAutomation/MLED-1', 'v16.0.1', 'WLED_16.0.1_Apollo_MLED-1.bin');
  assert.strictEqual(fwURL('ApolloAutomation/MLED-1', a),
    'https://apolloautomation.github.io/MLED-1/firmware/WLED_16.0.1_Apollo_MLED-1.bin');
});

test('repo match ignores case', () => {
  const a = asset('ApolloAutomation/MLED-1', 'v16.0.2', 'WLED_16.0.2_Apollo_MLED-1.bin');
  assert.strictEqual(fwURL('apolloautomation/mled-1', a),
    'https://apolloautomation.github.io/MLED-1/firmware/WLED_16.0.2_Apollo_MLED-1.bin');
});

test('URL uses the asset name from the latest release', () => {
  const a = asset('ApolloAutomation/MLED-1', 'v16.0.1-1', 'WLED_16.0.1-1_Apollo_MLED-1.bin');
  assert.match(fwURL('ApolloAutomation/MLED-1', a), /\/firmware\/WLED_16\.0\.1-1_Apollo_MLED-1\.bin$/);
});

test('upstream WLED keeps download.wled.me', () => {
  const a = asset('wled/WLED', 'v16.0.1', 'WLED_16.0.1_ESP32.bin');
  assert.strictEqual(fwURL('wled/WLED', a),
    'https://download.wled.me/wled/WLED/releases/download/v16.0.1/WLED_16.0.1_ESP32.bin');
});

test('other forks keep upstream behaviour', () => {
  const a = asset('someone/WLED', 'v1.0.0', 'WLED_1.0.0_X.bin');
  assert.strictEqual(fwURL('someone/WLED', a),
    'https://download.wled.me/someone/WLED/releases/download/v1.0.0/WLED_1.0.0_X.bin');
});

test('both download sites use fwURL()', () => {
  assert.strictEqual((html.match(/'https:\/\/download\.wled\.me'/g) || []).length, 1);
  assert.strictEqual((html.match(/fwURL\((data|info)\.repo, asset\)/g) || []).length, 2);
});
