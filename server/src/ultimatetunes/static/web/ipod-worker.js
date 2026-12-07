// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later
// Runs the iPod sync code (our Python package, with Pyodide) on a copy of the iPod's library in
// memory. It never touches the network after loading, nor the iPod: ipod-sync.js does both.
// A module worker, so that its long work does not freeze the page.
import { loadPyodide } from "/web/ipod-runtime/pyodide.mjs";

const GLUE = `
import json, shutil
from pathlib import Path
from ultimatetunes_ipod import browser
from ultimatetunes_ipod.itunes.artwork_writer import RawImage

VOLUME, STATE = Path("/ipod"), Path("/state")
covers = {}
tracks = {}

def reset():
    for folder in (VOLUME, STATE):
        shutil.rmtree(folder, ignore_errors=True)
    VOLUME.mkdir()
    covers.clear()
    tracks.clear()

def device():
    found = browser.device(VOLUME)
    found["sizes"] = browser.thumbnail_sizes(found["model"])
    return json.dumps(found)

def add_cover(cover_id, sizes, pixels):
    images = [RawImage(side, side, bytes(data.to_py())) for side, data in zip(sizes, pixels)]
    covers[cover_id] = RawImage(images[0].width, images[0].height, images[0].rgb, tuple(images))

def plan(manifest, replace_all):
    shadow = browser.Shadow(VOLUME, STATE, replace_all=replace_all, allow_shrink=True)
    return json.dumps(browser.plan(shadow, manifest))

def build(manifest, replace_all, progress):
    shadow = browser.Shadow(VOLUME, STATE, replace_all=replace_all, allow_shrink=True)
    wanted = {t["id"]: t.get("coverArt") for t in json.loads(manifest)["tracks"]}
    return json.dumps(browser.build(
        shadow, manifest, lambda track: covers.get(wanted.get(track)), progress))
`;

let python = null;

async function load() {
  if (python) return;
  const pyodide = await loadPyodide({ indexURL: "/web/ipod-runtime/" });
  const package_ = await fetch("/web/ipod-runtime/ultimatetunes_ipod.zip", { cache: "no-cache" });
  if (!package_.ok) throw new Error("the sync code could not be loaded");
  pyodide.unpackArchive(await package_.arrayBuffer(), "zip", { extractDir: "/app" });
  pyodide.runPython("import sys; sys.path.insert(0, '/app')");
  pyodide.runPython(GLUE);
  python = pyodide;
}

const call = (name, ...args) => python.globals.get(name)(...args);

const OPERATIONS = {
  async load() { await load(); },
  reset() { call("reset"); },
  // A file of the iPod; without bytes it is only there by name (the music).
  put({ path, bytes }) {
    const full = "/ipod/" + path;
    python.FS.mkdirTree(full.slice(0, full.lastIndexOf("/")));
    python.FS.writeFile(full, bytes || new Uint8Array(0));
  },
  get({ path }) { return python.FS.readFile("/ipod/" + path); },
  device() { return JSON.parse(call("device")); },
  cover({ id, sizes, pixels }) { call("add_cover", id, python.toPy(sizes), pixels); },
  plan({ manifest, replaceAll }) { return JSON.parse(call("plan", manifest, replaceAll)); },
  build({ manifest, replaceAll }) {
    const progress = (stage, done, total) => self.postMessage({ progress: [stage, done, total] });
    return JSON.parse(call("build", manifest, replaceAll, progress));
  },
};

self.onmessage = async ({ data }) => {
  const { id, name, args } = data;
  try {
    self.postMessage({ id, result: await OPERATIONS[name](args || {}) });
  } catch (error) {
    // The last line of a Python traceback says what happened.
    const lines = String(error.message || error).trim().split("\n");
    self.postMessage({ id, error: lines[lines.length - 1] });
  }
};
