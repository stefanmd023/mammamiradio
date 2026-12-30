"""Regression guards for the custom speech cast rows."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ADMIN_HTML = Path(__file__).resolve().parents[2] / "mammamiradio" / "web" / "templates" / "admin.html"


def test_custom_tts_controls_have_responsive_rows():
    html = ADMIN_HTML.read_text()
    assert 'id="customTtsCast" class="custom-tts-cast"' in html
    note = (
        "Leave a voice field blank to keep that character's original TTS provider and voice, "
        "even when a custom speech server is configured."
    )
    assert html.index(note) < html.index('id="customTtsCast"')
    assert "grid-template-columns: minmax(0, 1fr) minmax(0, 1.4fr) auto;" in html
    assert ".custom-tts-row { grid-template-columns: minmax(0, 1fr) auto;" in html
    assert ".custom-tts-name { grid-column: 1 / -1; }" in html
    assert ".custom-tts-row .input { min-width: 0; min-height: 44px; }" in html


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js unavailable")
@pytest.mark.parametrize("managed", [False, True])
def test_custom_tts_cast_owns_its_controls_and_preview(managed):
    html = ADMIN_HTML.read_text()
    start = html.index("function customTtsConnection()")
    end = html.index("async function discoverCompatibleTts(", start)
    # Execute the real loader with a tiny DOM double to verify row ownership,
    # accessible input labels, preserved values and the actual preview closure.
    script = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
class Element {
  constructor(tag) { this.tag = tag; this.children = []; this.attributes = {}; this.dataset = {}; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  setAttribute(name, value) { this.attributes[name] = value; }
}
const fields = ['customTtsUrl', 'customTtsModel', 'customTtsKey',
  'customTtsClearKey', 'customTtsEnvNote', 'customTtsCast'];
const elements = Object.fromEntries(fields.map(id => [id, new Element('div')]));
const ttsEl = id => elements[id];
const document = { createElement: tag => new Element(tag) };
const rows = [
  {category:'hosts', name:'Host A', default_engine:'edge', default_voice:'long-default-id', voice:'voice-a'},
  {category:'hosts', name:'Host B', default_engine:'elevenlabs', default_voice:'another-id', voice:''},
  {category:'ads', name:'Ad A', default_engine:'edge', default_voice:'ad-id', voice:'voice-b'},
  {category:'sweeper', name:'Station voice', default_engine:'edge', default_voice:'station-id', voice:''},
];
const managed = process.argv[1] === 'true';
const apiResponse = async () => ({response:{ok:true}, payload:{
  endpoint:'http://speech/v1', model:'model', characters:rows,
  environment_fields:managed?['endpoint','model','api_key']:[]
}});
let customTtsLoaded = false, customTtsRows = [], status, audition;
const ttsStatus = value => { status = value; };
const previewCompatibleTts = (button, voice) => { audition = [button.attributes['aria-label'], voice]; };
(async () => {
  const connection = await eval(fs.readFileSync(0, 'utf8') + '\nloadCompatibleTts().then(()=>customTtsConnection)');
  assert.equal(status, '');
  assert.equal(customTtsLoaded, true);
  for(const name of ['customTtsUrl','customTtsModel','customTtsKey','customTtsClearKey'])
    assert.equal(elements[name].disabled, managed);
  elements.customTtsKey.value='proposed';
  assert.deepEqual(connection(), managed?{}:{endpoint:'http://speech/v1',model:'model',api_key:'proposed'});
  assert.equal(elements.customTtsEnvNote.hidden, !managed);
  assert.equal(elements.customTtsCast.children.length, 3);
  assert.equal(customTtsRows.length, 4);
  const items = elements.customTtsCast.children.flatMap(group => group.children.slice(1));
  assert.equal(items.length, rows.length);
  for (const [i, item] of items.entries()) {
    assert.equal(item.className, 'custom-tts-row');
    const [label, input, button] = item.children;
    assert.equal(item.children.length, 3);
    assert.equal(label.htmlFor, input.id);
    assert.equal(label.children[0].textContent, rows[i].name);
    assert.equal(label.children[1].title, rows[i].default_voice);
    assert.ok(!label.children[1].textContent.includes(rows[i].default_voice));
    assert.equal(input.attributes.list, 'customTtsVoices');
    assert.equal(input.value, rows[i].voice);
    assert.equal(button.textContent, 'Preview');
    assert.equal(button.attributes['aria-label'], 'Preview ' + rows[i].name);
    assert.equal(customTtsRows[i].input, input);
    input.value = 'new-voice-' + i;
    button.onclick();
    assert.deepEqual(audition, ['Preview ' + rows[i].name, input.value]);
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
"""
    result = subprocess.run(
        ["node", "-e", script, str(managed).lower()],
        input=html[start:end],
        text=True,
        capture_output=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0, result.stderr
