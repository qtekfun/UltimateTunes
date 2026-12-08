// SPDX-FileCopyrightText: 2026 UltimateTunes contributors
// SPDX-License-Identifier: GPL-3.0-or-later
// Sync an iPod nano from the "iPods" page, with nothing installed: the browser opens the iPod's
// drive (File System Access), a worker works out the new library, and this file writes it. The
// order is what keeps the iPod safe: the music first, the library files after it (iTunesCDB
// last among them, as the worker lists them), deletions at the end. The library files that are
// about to change are kept first, in this browser's private storage, and put back if a write
// fails. Everything is delegated from `document`: the page is swapped in and out by HTMX.
(() => {
  "use strict";

  const LIBRARY_FOLDERS = ["Device", "iTunes", "Artwork"];
  const BACKUP = "ipod-backup";
  let worker = null;
  let calls = new Map();
  let sequence = 0;
  let current = null; // the chosen iPod, from "choose" until the next one
  let busy = false;
  let csrf = "";

  const panel = () => document.querySelector("[data-ipod-sync]");
  const part = (name) => panel() && panel().querySelector(`[data-${name}]`);

  // The user may browse elsewhere while it syncs (the music keeps playing), so the panel and its
  // parts can be gone: texts are remembered, and every change to the page is optional.
  const texts = new Map();

  function show(name, visible) {
    const found = part(name);
    if (found) found.hidden = !visible;
  }

  function write(name, text) {
    const found = part(name);
    if (found) found.textContent = text;
  }

  function message(key) {
    const found = panel() && panel().querySelector(`[data-message="${key}"]`);
    if (found) texts.set(key, found.textContent);
    return texts.get(key) || key;
  }

  function say(text) {
    const status = part("status");
    if (status) status.textContent = text;
  }

  function rememberTexts() {
    panel().querySelectorAll("[data-message]").forEach((found) => message(found.dataset.message));
  }

  function count(stage, done, total) {
    const bar = part("progress");
    if (bar) {
      bar.hidden = !total;
      bar.max = total || 1;
      bar.value = done;
    }
    say(total ? `${message(stage)} ${done}/${total}` : message(stage));
  }

  // -------------------------------------------------------------- worker

  function ask(name, args, transfer) {
    if (!worker) {
      worker = new Worker("/web/static/ipod-worker.js", { type: "module" });
      worker.onmessage = ({ data }) => {
        if (data.progress) {
          count(...data.progress);
          return;
        }
        const pending = calls.get(data.id);
        calls.delete(data.id);
        if (data.error) pending.reject(new Error(data.error));
        else pending.resolve(data.result);
      };
      worker.onerror = () => {
        calls.forEach((pending) => pending.reject(new Error(message("no-engine"))));
        calls = new Map();
        worker = null;
      };
    }
    return new Promise((resolve, reject) => {
      sequence += 1;
      calls.set(sequence, { resolve, reject });
      worker.postMessage({ id: sequence, name, args }, transfer || []);
    });
  }

  // -------------------------------------------------------------- the server

  async function server(url, body) {
    const options = { credentials: "same-origin", headers: { Accept: "application/json" } };
    if (body !== undefined) {
      options.method = "POST";
      options.headers["Content-Type"] = "application/json";
      options.headers["X-CSRF-Token"] = csrf;
      options.body = JSON.stringify(body);
    }
    const response = await fetch(url, options);
    if (!response.ok) {
      const error = new Error(`${message("server")} (${response.status})`);
      error.status = response.status;
      throw error;
    }
    return response;
  }

  // A report carries the play counts the sync took off the iPod, so it is kept until the server
  // has it. Sending one twice changes nothing.
  const reportsKey = (device) => `ut-ipod-reports-${device}`;

  async function sendReports(device) {
    const kept = JSON.parse(localStorage.getItem(reportsKey(device)) || "[]");
    while (kept.length) {
      try {
        await server(`/web/ipods/sync/devices/${encodeURIComponent(device)}/report`, kept[0]);
      } catch (error) {
        if (error.status !== 400) break; // not reachable now: try again next time
      }
      kept.shift();
      localStorage.setItem(reportsKey(device), JSON.stringify(kept));
    }
    return kept.length === 0;
  }

  function keepReport(device, report) {
    const kept = JSON.parse(localStorage.getItem(reportsKey(device)) || "[]");
    localStorage.setItem(reportsKey(device), JSON.stringify([...kept, report]));
  }

  // The list of iPods under the panel is made by the server: fetch it again after a change.
  async function refreshList() {
    const response = await fetch("/web/ipods", { credentials: "same-origin" });
    if (!response.ok) return;
    const fresh = new DOMParser()
      .parseFromString(await response.text(), "text/html")
      .querySelector("[data-ipod-list]");
    const old = document.querySelector("[data-ipod-list]");
    if (!fresh || !old) return;
    const list = document.adoptNode(fresh);
    old.replaceWith(list);
    if (window.htmx) window.htmx.process(list);
  }

  const manifestOf = async (device) =>
    (await server(`/web/ipods/sync/devices/${encodeURIComponent(device)}/manifest`)).text();

  // -------------------------------------------------------------- the iPod's files

  async function folderAt(root, parts, create) {
    let folder = root;
    for (const name of parts) folder = await folder.getDirectoryHandle(name, { create });
    return folder;
  }

  async function fileAt(root, path, create) {
    const parts = path.split("/");
    const name = parts.pop();
    return (await folderAt(root, parts, create)).getFileHandle(name, { create });
  }

  async function readFile(root, path) {
    try {
      return await (await (await fileAt(root, path, false)).getFile()).arrayBuffer();
    } catch (error) {
      if (error.name === "NotFoundError") return null;
      throw error;
    }
  }

  async function writeFile(root, path, data) {
    const writable = await (await fileAt(root, path, true)).createWritable();
    await writable.write(data);
    await writable.close();
  }

  async function removeFile(root, path) {
    const parts = path.split("/");
    const name = parts.pop();
    try {
      await (await folderAt(root, parts, false)).removeEntry(name);
    } catch (error) {
      if (error.name !== "NotFoundError") throw error;
    }
  }

  async function* filesUnder(folder, prefix) {
    for await (const [name, handle] of folder.entries()) {
      if (name.startsWith(".")) continue; // our temporaries and other systems' leftovers
      const path = `${prefix}/${name}`;
      if (handle.kind === "directory") yield* filesUnder(handle, path);
      else yield [path, handle];
    }
  }

  async function sha256(data) {
    const digest = await crypto.subtle.digest("SHA-256", data);
    return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
  }

  // -------------------------------------------------------------- choose and compare

  async function copyIntoWorker(root) {
    let control;
    try {
      control = await root.getDirectoryHandle("iPod_Control");
    } catch (_error) {
      throw new Error(message("not-ipod"));
    }
    await ask("reset");
    for await (const [folderName, folder] of control.entries()) {
      if (folder.kind !== "directory") continue;
      const prefix = `iPod_Control/${folderName}`;
      const wanted = LIBRARY_FOLDERS.includes(folderName);
      if (!wanted && folderName !== "Music") continue;
      for await (const [path, handle] of filesUnder(folder, prefix)) {
        if (!wanted) {
          await ask("put", { path }); // the music is only needed by name
          continue;
        }
        const bytes = new Uint8Array(await (await handle.getFile()).arrayBuffer());
        await ask("put", { path, bytes }, [bytes.buffer]);
      }
    }
  }

  async function compare() {
    const replaceAll = part("replace-all").checked; // before waiting: the page may change
    const manifest = await manifestOf(current.device);
    // A new iPod, or one with nothing ticked: there is nothing to offer, least of all a removal.
    if (!JSON.parse(manifest).tracks.length) {
      current.plan = null;
      show("summary", false);
      say(message("nothing"));
      return;
    }
    const plan = await ask("plan", { manifest, replaceAll });
    current.plan = plan;
    write("added", plan.add);
    write("removed", plan.remove);
    write("kept", plan.keep);
    write("waiting", plan.waiting);
    write("failed", plan.failed);
    show("failures", plan.failed > 0);
    write("lines", plan.lines.join("\n"));
    show("details", plan.lines.length > 0);
    show("summary", true);
    const waiting = plan.waiting > 0 && (replaceAll || !plan.add);
    // With nothing to change, syncing still brings back what was played on the iPod.
    const same = !plan.add && !plan.remove;
    say(message(waiting ? "wait" : same ? "up-to-date" : "ready"));
  }

  async function choose() {
    if (!window.showDirectoryPicker) {
      say(message("unsupported"));
      return;
    }
    let root;
    try {
      root = await window.showDirectoryPicker({ id: "ipod", mode: "readwrite" });
    } catch (error) {
      if (error.name === "AbortError") return;
      throw error;
    }
    show("summary", false);
    count("loading", 0, 0);
    await ask("load");
    count("reading", 0, 0);
    await copyIntoWorker(root);
    const found = await ask("device");
    const answer = await server("/web/ipods/sync/devices", {
      name: "iPod", model: found.model, deviceKey: found.deviceKey,
    });
    const device = (await answer.json()).id;
    current = { root, device, sizes: found.sizes };
    show("restore", false);
    await sendReports(device);
    // A new iPod is not in the list yet; one that is there may hold unsaved choices.
    if (!document.getElementById(`h-${device}`)) await refreshList();
    if (await unfinished()) {
      show("restore", true);
      count("interrupted", 0, 0);
      return;
    }
    await compare();
  }

  // -------------------------------------------------------------- covers

  // The browser scales the covers itself: far quicker than doing it in the worker.
  async function drawCover(id, sizes) {
    const response = await fetch(`/web/cover/${encodeURIComponent(id)}`, {
      credentials: "same-origin",
    });
    if (!response.ok) {
      if (response.status !== 429 && response.status < 500) return; // there is no cover
      throw Object.assign(new Error(`${message("server")} (${response.status})`),
        { status: response.status });
    }
    const picture = await createImageBitmap(await response.blob());
    const side = Math.min(picture.width, picture.height);
    const pixels = sizes.map((size) => {
      const canvas = new OffscreenCanvas(size, size);
      const context = canvas.getContext("2d");
      context.imageSmoothingQuality = "high";
      context.drawImage(
        picture, (picture.width - side) / 2, (picture.height - side) / 2, side, side,
        0, 0, size, size);
      const rgba = context.getImageData(0, 0, size, size).data;
      const rgb = new Uint8Array(size * size * 3);
      for (let from = 0, to = 0; from < rgba.length; from += 4, to += 3) {
        rgb[to] = rgba[from];
        rgb[to + 1] = rgba[from + 1];
        rgb[to + 2] = rgba[from + 2];
      }
      return rgb;
    });
    picture.close();
    await ask("cover", { id, sizes, pixels });
  }

  async function covers(manifest) {
    const adding = new Set(current.plan.adding);
    const wanted = [...new Set(JSON.parse(manifest).tracks
      .filter((t) => adding.has(t.id) && t.coverArt)
      .map((t) => t.coverArt))];
    for (const [number, id] of wanted.entries()) {
      count("covers", number + 1, wanted.length);
      await retried(() => drawCover(id, current.sizes));
    }
  }

  // -------------------------------------------------------------- backup

  async function backupFolder() {
    const own = await navigator.storage.getDirectory();
    return folderAt(own, [BACKUP, current.device], true);
  }

  // Marks a backup whose sync has not ended: after a pulled cable or a closed tab, the next
  // choice of that iPod offers to put the library back before anything else.
  const UNFINISHED = "unfinished";

  async function keepBackup(paths, music) {
    const folder = await backupFolder();
    const kept = [];
    for (const path of paths) {
      const data = await readFile(current.root, path);
      if (data !== null) await writeFile(folder, `files/${path}`, data);
      kept.push({ path, existed: data !== null });
    }
    await writeFile(folder, "index.json", JSON.stringify({ files: kept, music }));
  }

  // From here until `finished`, the iPod's library is half old and half new.
  const started = async () => writeFile(await backupFolder(), UNFINISHED, "");

  const finished = async () => removeFile(await backupFolder(), UNFINISHED);
  const unfinished = async () => (await readFile(await backupFolder(), UNFINISHED)) !== null;

  async function putBackup() {
    const folder = await backupFolder();
    const index = await readFile(folder, "index.json");
    if (index === null) throw new Error(message("no-backup"));
    const { files: kept, music } = JSON.parse(new TextDecoder().decode(index));
    // The other way round: what was written last (the database that points at the rest) first.
    for (const [number, entry] of [...kept].reverse().entries()) {
      count("restoring", number + 1, kept.length);
      if (entry.existed) {
        await writeFile(current.root, entry.path, await readFile(folder, `files/${entry.path}`));
      } else {
        await removeFile(current.root, entry.path);
      }
    }
    // The songs that sync added: the restored library does not know them.
    for (const path of music) await removeFile(current.root, path);
    await finished();
  }

  // -------------------------------------------------------------- write

  // Hundreds of downloads take long enough for the network to blink (Wi-Fi, a VPN, a new
  // interface) or for a proxy to say "slow down" (429), and one failure would undo them all: try
  // again before giving up. Any other answer that says no (4xx) is not tried again.
  const RETRY_AFTER_MS = [1000, 3000, 10000, 30000];

  async function retried(task) {
    for (let attempt = 0; ; attempt += 1) {
      try {
        return await task();
      } catch (error) {
        const refused = error.status < 500 && error.status !== 429;
        if (attempt === RETRY_AFTER_MS.length || refused) throw error;
        await new Promise((resolve) => setTimeout(resolve, RETRY_AFTER_MS[attempt]));
      }
    }
  }

  // Songs of a sync that stopped while copying stay on the iPod, and the next one does not
  // download them again. Those it no longer wants are deleted, but only while the iPod's library
  // is the one they were copied next to: then nothing can be pointing at them.
  const PARTIAL = "partial.json";

  async function keepLeftovers(music) {
    const folder = await backupFolder();
    const library = await sha256(await readFile(current.root, "iPod_Control/iTunes/iTunesCDB"));
    const old = await readFile(folder, PARTIAL);
    const before = old === null ? null : JSON.parse(new TextDecoder().decode(old));
    if (before && before.library === library) {
      const wanted = new Set(music);
      for (const path of before.music.filter((p) => !wanted.has(p))) {
        await removeFile(current.root, path);
      }
    }
    await writeFile(folder, PARTIAL, JSON.stringify({ library, music }));
  }

  const forgetLeftovers = async () => removeFile(await backupFolder(), PARTIAL);

  async function copyTrack(track) {
    const there = await readFile(current.root, track.path);
    if (there !== null && there.byteLength === track.size
      && (await sha256(there)) === track.sha256) return; // copied by an earlier attempt
    const url = `/web/ipods/sync/tracks/${encodeURIComponent(track.trackId)}`;
    const data = await retried(async () => (await server(url)).arrayBuffer());
    if (data.byteLength !== track.size || (await sha256(data)) !== track.sha256) {
      throw new Error(message("bad-download"));
    }
    await writeFile(current.root, track.path, data);
    const written = await (await fileAt(current.root, track.path, false)).getFile();
    if (written.size !== track.size) throw new Error(message("bad-write"));
  }

  async function writeLibrary(paths) {
    for (const [number, path] of paths.entries()) {
      count("writing", number + 1, paths.length);
      const data = await ask("get", { path });
      const expected = await sha256(data);
      await writeFile(current.root, path, data);
      if ((await sha256(await readFile(current.root, path))) !== expected) {
        throw new Error(message("bad-write"));
      }
    }
  }

  async function apply() {
    if (!current || !current.plan) return; // nothing was compared: there is nothing to apply
    // The same guard as the command line's --allow-shrink: ask before taking most of them off.
    const { remove, keep } = current.plan;
    if (remove > keep && !window.confirm(`${message("shrink")} ${remove}`)) return;
    const replaceAll = part("replace-all").checked; // before waiting: the page may change
    const manifest = await manifestOf(current.device);
    await covers(manifest);
    const todo = await ask("build", { manifest, replaceAll });

    // Library files that are about to be written or deleted; never the music.
    const library = todo.library;
    const dropped = todo.delete.filter((p) => !p.startsWith("iPod_Control/Music/"));
    count("backing-up", 0, 0);
    await keepBackup([...library, ...dropped], todo.music.map((track) => track.path));

    // New music first. If this fails the iPod's library is still the old one.
    await keepLeftovers(todo.music.map((track) => track.path));
    for (const [number, track] of todo.music.entries()) {
      count("copying", number + 1, todo.music.length);
      await copyTrack(track);
    }
    await started();
    try {
      await writeLibrary(library);
      for (const path of dropped) await removeFile(current.root, path);
    } catch (error) {
      await putBackup();
      throw error;
    }
    await finished();
    await forgetLeftovers();
    // Only now: nothing on the iPod points at these any more.
    const gone = todo.delete.filter((p) => p.startsWith("iPod_Control/Music/"));
    for (const [number, path] of gone.entries()) {
      count("removing", number + 1, gone.length);
      await removeFile(current.root, path);
    }
    if (todo.report) {
      keepReport(current.device, {
        ...todo.report, finishedAt: new Date().toISOString().replace(/\.\d+Z$/, "Z"),
      });
    }
    const sent = await sendReports(current.device);
    if (sent) await refreshList();
    current.plan = null;
    show("summary", false);
    // Once songs are gone the old library would list files that no longer exist.
    show("restore", gone.length === 0);
    const done = sent ? "done" : "done-unsent";
    count(done, 0, 0);
    await offerTheRest(done);
  }

  // Copies keep being made while a sync runs: read the iPod again, and leave "Sync now" in sight
  // when there is something else to apply, so that nobody has to choose the iPod once more.
  async function offerTheRest(done) {
    let plan = null;
    try {
      await copyIntoWorker(current.root);
      await compare();
      ({ plan } = current);
    } catch (_error) {
      // The sync itself is done; choosing the iPod again will say what is wrong now.
    }
    const more = Boolean(plan && (plan.add || plan.remove));
    if (!more) {
      current.plan = null;
      show("summary", false);
    }
    const next = more ? "more" : plan && plan.waiting ? "wait" : null;
    say(next ? `${message(done)} ${message(next)}` : message(done));
  }

  // -------------------------------------------------------------- events

  async function restore() {
    await putBackup();
    current.plan = null; // compared with the library that has just been taken back
    show("summary", false);
    show("restore", false);
    count("restored", 0, 0);
  }

  // A sync that failed has already changed the worker's copy of the iPod: read the iPod again,
  // so that "Sync now" carries on from what is really there.
  async function reread() {
    try {
      await copyIntoWorker(current.root);
      if (await unfinished()) throw new Error(message("interrupted"));
      await compare();
    } catch (_error) {
      current.plan = null;
      show("summary", false);
      if (await unfinished()) show("restore", true);
    }
  }

  const ACTIONS = { choose, apply, restore };

  async function run(name) {
    if (busy) return;
    busy = true;
    csrf = panel().dataset.csrf;
    rememberTexts();
    panel().querySelectorAll("button, input").forEach((control) => { control.disabled = true; });
    try {
      await ACTIONS[name]();
    } catch (error) {
      const why = error.name === "QuotaExceededError" ? message("full") : error.message;
      if (name === "apply" && current) await reread();
      const again = name === "apply" && current && current.plan ? ` ${message("again")}` : "";
      say(`${message("failed")} ${why}${again}`);
    } finally {
      busy = false;
      const bar = part("progress");
      if (bar) bar.hidden = true;
      if (panel()) {
        panel().querySelectorAll("button, input").forEach((control) => {
          const blocked = control.matches("[data-apply]") && current && current.plan
            && part("replace-all").checked && current.plan.waiting > 0;
          control.disabled = Boolean(blocked);
        });
      }
    }
  }

  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-ipod-sync] [data-action]");
    if (button) run(button.dataset.action);
  });
  document.addEventListener("change", (event) => {
    if (event.target.matches("[data-ipod-sync] [data-replace-all]") && current && !busy) {
      run("compare");
    }
  });
  ACTIONS.compare = compare;

  // The song and album pickers of an iPod: typing leaves in sight only what matches.
  const plain = (text) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
  document.addEventListener("input", (event) => {
    const box = event.target.closest("[data-filter]");
    if (!box) return;
    const wanted = plain(box.value.trim());
    box.parentElement.querySelectorAll(".choice").forEach((choice) => {
      choice.hidden = !plain(choice.textContent).includes(wanted);
    });
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && event.target.closest("[data-filter]")) event.preventDefault();
  });
  window.addEventListener("beforeunload", (event) => {
    if (busy) event.preventDefault();
  });
})();
