/* Talkwise in a browser (iPhone, or any phone or computer): the same screens as the Android app, with the Android-only parts left out.
   app.js talks to "window.Native"; on Android that is the app itself, here this file answers the same calls with the browser's own features.
   What is not possible here: picking up call recordings by itself (a browser cannot see them). People add each recording by hand. */
"use strict";
(function () {
  const store = {
    get(k) { try { return localStorage.getItem("dtek_" + k) || ""; } catch (e) { return ""; } },
    set(k, v) { try { localStorage.setItem("dtek_" + k, v); } catch (e) { /* private mode */ } },
    del(k) { try { localStorage.removeItem("dtek_" + k); } catch (e) { /* private mode */ } },
  };
  const server = location.origin;
  const allPerms = { audio: true, callLog: true, notifications: true, battery: true };
  const ua = navigator.userAgent || "";
  const brand = /iPhone|iPad|iPod/.test(ua) ? "iPhone" : /Android/.test(ua) ? "Android browser" : "Browser";

  async function http(a) {
    const headers = { Accept: "application/json" };
    const token = store.get("token");
    if (token) headers.Authorization = "Bearer " + token;
    const init = { method: a.method, headers };
    if (a.body !== undefined) { headers["Content-Type"] = "application/json; charset=utf-8"; init.body = a.body; }
    try {
      const res = await fetch(server + a.path, init);
      return { status: res.status, body: await res.text() };
    } catch (e) {
      return { status: 0, body: JSON.stringify({ detail: "Cannot reach the server. Check your internet." }) };
    }
  }

  // the person picks a recording from Files or Voice Memos; it is sent as it is (must run inside the tap that asked for it)
  function pickRecording() {
    return new Promise((resolve, reject) => {
      const input = document.createElement("input");
      input.type = "file";
      input.accept = "audio/*,video/mp4,.m4a,.mp3,.aac,.wav,.amr,.awb,.3gp,.ogg,.opus,.caf,.mp4";
      input.style.display = "none";
      document.body.appendChild(input);
      let done = false;
      const finish = (fn) => { if (done) return; done = true; input.remove(); fn(); };
      input.onchange = async () => {
        const file = input.files && input.files[0];
        if (!file) return finish(() => resolve({ id: null }));
        const form = new FormData();
        form.append("contact_name", "");
        form.append("phone", "");
        form.append("direction", "");
        form.append("duration", "0");
        form.append("started_at", new Date(file.lastModified || Date.now()).toISOString());
        form.append("audio", file, file.name || "recording.m4a");
        try {
          const res = await fetch(server + "/api/app/calls", { method: "POST", headers: { Authorization: "Bearer " + store.get("token") }, body: form });
          const text = await res.text();
          let data = {};
          try { data = JSON.parse(text); } catch (e) { /* not JSON */ }
          if (res.status !== 202) return finish(() => reject(new Error(typeof data.detail === "string" ? data.detail.slice(0, 200) : "The recording could not be sent (" + res.status + ").")));
          finish(() => resolve({ id: data.id }));
        } catch (e) {
          finish(() => reject(new Error("Cannot reach the server. Check your internet.")));
        }
      };
      input.addEventListener("cancel", () => finish(() => resolve({ id: null })));
      input.click();
    });
  }

  async function saveFile(a) {
    const res = await fetch(server + "/api/app/calls/" + encodeURIComponent(a.callId) + "/file/" + encodeURIComponent(a.kind), { headers: { Authorization: "Bearer " + store.get("token") } });
    if (!res.ok) throw new Error("The file is not ready yet.");
    const blob = await res.blob();
    const name = (a.name || "Talkwise call") + "." + a.kind;
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = name;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
    return { uri: url, mime: blob.type, name };
  }

  const handlers = {
    config: async () => ({
      server, token: store.get("token"), user: store.get("user"), brand, model: "web", sdk: 0, folder: "", recFolder: "", recWatch: false,
      watching: true, autoSave: false, perms: allPerms, launchCallId: null, web: true,
    }),
    http,
    setSession: async (a) => { store.set("token", a.token); store.set("user", a.user); return {}; },
    signOut: async () => { store.del("token"); store.del("user"); return {}; },
    setServer: async () => ({}),
    perms: async () => allPerms,
    requestPerms: async () => allPerms,
    checkUpdate: async () => ({ available: false, current: "web" }),
    updateCached: async () => ({ available: false, current: "web" }),
    pickRecording: async () => pickRecording(),
    pickRecordings: async () => ({ files: [] }),  // the browser picks one file at a time with pickRecording; these two exist only on the phone
    uploadPicked: async () => ({ id: null }),
    saveFile,
    openFile: async () => ({}),
    whatsapp: async (a) => { window.open(a.link, "_blank", "noopener"); return {}; },
    openUrl: async (a) => { window.open(a.url, "_blank", "noopener"); return {}; },
    copy: async (a) => { try { await navigator.clipboard.writeText(a.text); } catch (e) { /* the page says "copied" anyway; nothing to do */ } return {}; },
    syncNow: async () => ({ message: "Use Add a recording to send a call." }),
    diagnose: async () => ({}),
  };

  // Native.call(id, method, argsJson) answers later through window.__cb(id, ok, json), like the Android app does.
  window.Native = {
    call(id, method, args) {
      const run = handlers[method];
      let a = {};
      try { a = args ? JSON.parse(args) : {}; } catch (e) { a = {}; }
      // pickRecording must start its file chooser inside the tap, so it is called now, not after a delay
      const started = run ? run(a) : Promise.resolve({});
      Promise.resolve(started).then(
        (r) => window.__cb(id, true, JSON.stringify(r || {})),
        (e) => window.__cb(id, false, e && e.message ? e.message : "Something went wrong."),
      );
    },
  };
})();
