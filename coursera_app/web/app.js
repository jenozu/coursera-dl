// The whole interface: plain JavaScript, no framework, no requests outside this computer.
// Text from the server only ever reaches the page through textContent.
"use strict";

const TYPES = {
  video: "Videos",
  subtitle: "Subtitles",
  pdf: "PDFs",
  reading: "Reading pages",
  notebook: "Notebooks",
  other: "Other files",
};

const FILE_ERRORS = {
  expired: "the address had expired",
  auth_expired: "sign-in expired",
  network_error: "network problem",
  timeout: "the server stopped responding",
  too_slow: "the transfer was too slow",
  incomplete: "the file arrived incomplete",
  size_mismatch: "the file size did not match",
  bad_range: "could not continue the partial file",
  bad_response: "unreadable reply",
  unverifiable_length: "the server did not say how big the file is",
  rate_limited: "Coursera asked us to slow down",
  path_outside_output: "unsafe file path",
  storage_error: "could not write the file",
  path_too_long: "the file path is too long",
  unverified: "kept the existing file; it could not be checked",
};

const HINTS = {
  course_access_denied: "Check that your account can open this course on coursera.org.",
  course_not_found: "Check the address and that your account is enrolled.",
  network: "Check your internet connection, then retry.",
  disk_full: "Free some space or choose another folder in Settings, then retry.",
  path_too_long: "Choose a download folder with a shorter path in Settings.",
  storage_error: "Check folder permissions or choose another folder in Settings.",
  rate_limited: "Wait a few minutes before retrying.",
  partial_course: "Retry to fetch the rest.",
  engine_error: "See data/logs/app.log for details.",
};

// Events are stored as status or error codes.
const EVENTS = {
  queued: "added to the queue",
  crawling: "reading the course",
  downloading: "downloading files",
  done: "completed",
  done_with_errors: "completed with problems",
  cancelled: "cancelled",
  interrupted: "interrupted",
  paused: "paused",
  "paused: auth": "paused until you sign in again",
  resumed: "resumed",
  course_busy: "waiting: the course is in use",
  auth_expired: "sign-in expired",
  course_access_denied: "access to the course was refused",
  course_not_found: "course not found",
  network: "network problem",
  disk_full: "the disk is full",
  path_too_long: "a file path is too long",
  storage_error: "could not write to the download folder",
  rate_limited: "Coursera asked us to slow down",
};

const ACTIVE = ["queued", "crawling", "downloading"];

const state = {
  token: "",
  view: "dashboard",
  jobs: new Map(),
  auth: null,
  courses: [],
  coursesLoaded: false,
  settings: null,
  chosen: null, // {slug, name}
  materials: null,
  logs: [],
};

const $ = (id) => document.getElementById(id);

/** Build an element. Children are elements or strings (inserted as text). */
function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (key in el) el[key] = value;
    else el.setAttribute(key, value);
  }
  el.append(...children.filter((c) => c !== null && c !== undefined && c !== false));
  return el;
}

function size(bytes) {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const i = Math.min(Math.floor(Math.log10(bytes) / 3), units.length - 1);
  return `${(bytes / 1000 ** i).toFixed(i ? 1 : 0)} ${units[i]}`;
}

const eventText = (message) => EVENTS[message] || message;

/** The engine names folders "01@welcome" and files "01@.mp4". */
const tidy = (path) => path.replaceAll("@.", ".").replaceAll("@", " ");

/** Database times are UTC without a zone. */
function when(value) {
  if (!value) return "";
  const date = typeof value === "number"
    ? new Date(value * 1000)
    : new Date(`${value.replace(" ", "T")}Z`);
  return date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

function toast(message, hint = "", kind = "error") {
  const el = h("div", { className: `toast ${kind}` },
    h("strong", {}, message), hint ? h("span", {}, hint) : null);
  el.append(h("button", { type: "button", className: "link", onclick: () => el.remove() }, "Dismiss"));
  $("toasts").append(el);
  setTimeout(() => el.remove(), kind === "error" ? 12000 : 4000);
}

async function api(path, { method = "GET", body } = {}) {
  const headers = { Authorization: `Bearer ${state.token}` };
  if (method !== "GET") headers["Content-Type"] = "application/json";
  let response;
  try {
    response = await fetch(`/api${path}`, {
      method, headers, body: method === "GET" ? undefined : JSON.stringify(body || {}),
    });
  } catch {
    throw { message: "The app is not responding.", hint: "Is the launcher window still open?" };
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401 && data.error?.code === "bad_token") lockOut();
    throw data.error || { message: `The request failed (${response.status}).` };
  }
  return data;
}

/** Run an action for a button: disable it meanwhile and show any error. */
async function act(button, work) {
  if (button) button.disabled = true;
  try {
    await work();
  } catch (error) {
    toast(error.message || "Something went wrong.", error.hint);
  } finally {
    if (button) button.disabled = false;
  }
}

function lockOut() {
  sessionStorage.removeItem("token");
  document.body.replaceChildren(h("main", { className: "gate" },
    h("h1", {}, "Open the app from its launcher"),
    h("p", {}, "This page needs the link shown in the Coursera Downloader window. " +
      "Each time the app starts it makes a new one.")));
}

// ---------- navigation ----------

function show(view) {
  state.view = view;
  for (const section of document.querySelectorAll(".view")) {
    section.hidden = section.id !== `view-${view}`;
  }
  for (const tab of document.querySelectorAll(".tabs button")) {
    if (tab.dataset.view === view) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  }
  if (view === "courses") loadCourses(false);
  if (view === "library") loadLibrary();
  if (view === "settings") loadSettings();
  if (view === "activity") renderLog();
}

// ---------- connection ----------

function renderAuth() {
  const auth = state.auth;
  if (!auth) return;
  const pill = $("connection");
  const source = auth.source === "manual" ? "pasted value" : auth.source;
  let label = "Not connected";
  let tone = "off";
  let text = "You are not connected to Coursera.";
  if (auth.state === "expired") {
    [label, tone] = ["Session expired", "bad"];
    text = "Your Coursera session has expired. Sign in at coursera.org again, then connect.";
  } else if (auth.state === "connected") {
    if (auth.last_check === "valid") {
      [label, tone, text] = ["Connected", "good", `Connected using your ${source} sign-in.`];
    } else {
      [label, tone] = ["Not verified", "warn"];
      text = "Coursera could not be reached to check your sign-in. Use Check now to try again.";
    }
  }
  if (auth.state === "connected" && auth.last_check === "valid") connectError();
  pill.textContent = label;
  pill.className = `pill ${tone}`;
  $("connection-text").textContent = text;
  $("check").disabled = $("disconnect").disabled = auth.state === "not_connected";

  const banner = $("banner");
  banner.hidden = !(auth.state === "expired" || auth.paused_jobs);
  if (!banner.hidden) {
    const count = auth.paused_jobs;
    const paused = count ? ` ${count} download${count > 1 ? "s are" : " is"} paused.` : "";
    banner.replaceChildren(
      h("span", {}, `Your sign-in needs renewing.${paused}`),
      h("button", { type: "button", onclick: () => show("connection") }, "Reconnect"));
  }

  const connected = auth.state === "connected";
  $("courses-locked").hidden = connected;
  $("courses-body").hidden = !connected;
  $("courses-refresh").hidden = !connected;
  if (!connected) {
    state.coursesLoaded = false;
    state.courses = [];
  } else if (state.view === "courses") {
    loadCourses(false);
  }
}

/** The reason for a failed connection, kept on the page after the toast has gone. */
function connectError(message = "", hint = "") {
  const el = $("connect-error");
  el.hidden = !message;
  el.textContent = [message, hint].filter(Boolean).join(" ");
}

/** Show why Coursera did not confirm a sign-in. */
function checkFailed(auth) {
  const expired = auth.result === "expired";
  const message = auth.detail?.message ||
    (expired ? "Coursera did not accept that sign-in." : "Coursera could not be reached.");
  const hint = auth.detail?.hint || (expired
    ? "Sign in at coursera.org again, then retry."
    : "Check your connection, then use Check now.");
  connectError(message, hint);
  toast(message, hint);
}

async function connect(body, button) {
  connectError();
  await act(button, async () => {
    let auth;
    try {
      auth = await api("/auth/connect", { method: "POST", body });
    } catch (error) {
      connectError(error.message, error.hint);
      throw error;
    }
    state.auth = auth;
    state.coursesLoaded = false;
    renderAuth();
    if (auth.result === "valid") {
      toast("Connected to Coursera.", "", "good");
      show("courses");
    } else {
      checkFailed(auth);
    }
  });
}

// ---------- courses ----------

async function loadCourses(refresh, button) {
  if (state.auth?.state !== "connected") return;
  if (state.coursesLoaded && !refresh) return;
  state.coursesLoaded = true;
  $("course-empty").hidden = false;
  $("course-empty").textContent = "Loading your courses…";
  await act(button, async () => {
    try {
      state.courses = (await api(`/courses${refresh ? "?refresh=true" : ""}`)).courses;
    } catch (error) {
      state.coursesLoaded = false;
      $("course-empty").textContent = "Your courses could not be loaded.";
      throw error;
    }
    renderCourses();
  });
}

function renderCourses() {
  const wanted = $("course-search").value.trim().toLowerCase();
  const found = state.courses.filter(
    (c) => !wanted || `${c.name} ${c.slug}`.toLowerCase().includes(wanted));
  $("course-list").replaceChildren(...found.map((course) => h("li", {},
    h("div", { className: "grow" },
      h("strong", {}, course.name), h("span", { className: "muted" }, course.slug)),
    h("button", {
      type: "button",
      "aria-label": `Choose ${course.name}`,
      onclick: () => choose(course.slug, course.name),
    }, "Choose"))));
  $("course-empty").hidden = found.length > 0;
  $("course-empty").textContent = state.courses.length
    ? "No course matches that search."
    : "Your account lists no current courses. You can still paste a course address above.";
}

function typeChecks(container, selected, onchange) {
  container.replaceChildren(...Object.entries(TYPES).map(([value, label]) => h("label", {},
    h("input", { type: "checkbox", value, checked: selected.includes(value), onchange }),
    ` ${label}`)));
}

const ticked = (container) => [...container.querySelectorAll("input:checked")].map((i) => i.value);

async function choose(slug, name) {
  if (!state.settings) {
    try {
      state.settings = await api("/settings");
    } catch (error) {
      toast(error.message, error.hint);
      return;
    }
  }
  state.chosen = { slug, name };
  state.materials = null;
  $("chosen-title").textContent = name || slug;
  typeChecks($("chosen-types"), state.settings.default_types);
  $("picker").hidden = true;
  $("chosen").hidden = false;
  $("chosen-title").focus();
}

async function submit(body, button) {
  await act(button, async () => {
    await api("/downloads", { method: "POST", body });
    toast("Added to downloads.", "", "good");
    $("chosen").hidden = true;
    $("address").value = "";
    show("dashboard");
  });
}

async function pickFiles(button) {
  const slug = state.chosen.slug;
  button.textContent = "Reading the course… this can take a while";
  await act(button, async () => {
    const listing = await api("/courses/materials", { method: "POST", body: { slug } });
    if (state.chosen?.slug !== slug) return; // another course was chosen meanwhile
    state.materials = listing;
    renderPicker();
    if (listing.partial) toast("Part of this course could not be read.", "The list is incomplete.");
  });
  button.textContent = "Choose individual files…";
}

function renderPicker() {
  const wanted = ticked($("chosen-types"));
  const folders = new Map();
  for (const file of state.materials.files) {
    const parts = file.path.split("/");
    const name = parts.pop();
    const folder = tidy(parts.join(" / ")) || "Course";
    if (!folders.has(folder)) folders.set(folder, []);
    folders.get(folder).push({ ...file, name });
  }
  $("pick-list").replaceChildren(...[...folders].map(([folder, files]) => h("fieldset", {},
    h("legend", {}, folder),
    ...files.map((file) => h("label", {},
      h("input", {
        type: "checkbox", value: file.id, checked: wanted.includes(file.kind),
        onchange: countPicked,
      }),
      ` ${tidy(file.name)} `, h("span", { className: "tag" }, TYPES[file.kind]))))));
  $("picker").hidden = false;
  countPicked();
}

function countPicked() {
  const count = ticked($("pick-list")).length;
  $("pick-count").textContent = `${count} of ${state.materials.files.length} files selected`;
  $("download-picked").disabled = count === 0;
}

function pickAll(value) {
  for (const input of $("pick-list").querySelectorAll("input")) input.checked = value;
  countPicked();
}

function downloadPicked(button) {
  const items = ticked($("pick-list"));
  const chosen = new Set(items);
  const types = new Set(state.materials.files.filter((f) => chosen.has(f.id)).map((f) => f.kind));
  // Reading pages are written while the course is read, so they are not in the file list.
  if (ticked($("chosen-types")).includes("reading")) types.add("reading");
  submit({ slug: state.chosen.slug, types: [...types], items }, button);
}

// ---------- downloads and history ----------

const finished = (job) => !ACTIVE.includes(job.status);

function badge(job) {
  if (job.paused === "auth") return ["Paused: sign-in needed", "bad"];
  if (job.paused === "user") return ["Paused", "warn"];
  if (job.waiting === "course_busy") return ["Waiting: course in use", "warn"];
  return {
    queued: ["Waiting", "off"],
    crawling: ["Reading course", "info"],
    downloading: ["Downloading", "info"],
    done: ["Completed", "good"],
    done_with_errors: ["Completed with problems", "warn"],
    failed: ["Failed", "bad"],
    cancelled: ["Cancelled", "off"],
    interrupted: ["Interrupted", "warn"],
  }[job.status];
}

function jobAction(id, name, label, className = "") {
  return h("button", {
    type: "button",
    className,
    onclick: (event) => act(event.currentTarget, async () => {
      if (name === "remove") await api(`/downloads/${id}`, { method: "DELETE" });
      else await api(`/downloads/${id}/${name}`, { method: "POST" });
      if (name === "remove") {
        state.jobs.delete(id);
        renderJobs();
      }
    }),
  }, label);
}

function buttonsFor(job) {
  if (!finished(job)) {
    return [
      job.paused ? jobAction(job.id, "resume", "Resume", "primary")
        : jobAction(job.id, "pause", "Pause"),
      jobAction(job.id, "cancel", "Cancel"),
    ];
  }
  const retry = {
    done_with_errors: "Retry",
    failed: "Retry",
    cancelled: "Download again",
    interrupted: "Resume",
  }[job.status];
  return [
    retry ? jobAction(job.id, "retry", retry, "primary") : null,
    jobAction(job.id, "remove", "Remove from history", "link"),
  ];
}

const cards = new Map(); // job id -> {root, update}

function makeCard(id) {
  const title = h("h3");
  const status = h("span", { className: "badge" });
  const summary = h("p", { className: "muted" });
  const bar = h("progress", { max: 1 });
  const current = h("p", { className: "current muted" });
  const problem = h("p", { className: "problem" });
  const actions = h("div", { className: "row" });
  const detail = h("div", { className: "detail" });
  const files = h("details", {}, h("summary", {}, "Files and log"), detail);
  const root = h("article", { className: "card" },
    h("div", { className: "card-head" }, title, status),
    summary, bar, current, problem, actions, files);
  let shown = "";

  async function loadDetail() {
    try {
      const data = await api(`/downloads/${id}`);
      const list = data.items.map((item) => h("li", {},
        h("span", { className: "grow" }, tidy(item.rel_path)),
        h("span", { className: `tag ${item.status}` },
          item.error_code ? `${item.status}: ${FILE_ERRORS[item.error_code] || item.error_code}`
            : item.status)));
      detail.replaceChildren(
        list.length ? h("ul", { className: "files" }, ...list)
          : h("p", { className: "muted" }, "No files yet."),
        h("ul", { className: "log" }, ...data.events.map((e) => h("li", { className: e.level },
          h("time", {}, when(e.ts)), h("span", {}, eventText(e.message))))));
    } catch (error) {
      detail.replaceChildren(h("p", { className: "problem" }, error.message));
    }
  }
  files.addEventListener("toggle", () => files.open && loadDetail());

  function update(job) {
    title.textContent = job.title || job.slug;
    const [label, tone] = badge(job);
    status.textContent = label;
    status.className = `badge ${tone}`;

    const done = (job.files.done || 0) + (job.files.skipped || 0);
    const failed = job.files.failed || 0;
    const parts = [job.types.map((t) => TYPES[t]).join(", ")];
    if (job.selected !== null) parts.push(`${job.selected} chosen files`);
    if (job.total_files) parts.push(`${done} of ${job.total_files} files`);
    if (job.files.skipped) parts.push(`${job.files.skipped} already there`);
    if (failed) parts.push(`${failed} failed`);
    if (job.bytes_done) parts.push(size(job.bytes_done));
    if (finished(job) && job.finished_at) parts.push(when(job.finished_at));
    summary.textContent = parts.join(" · ");

    bar.hidden = finished(job) || (job.status === "queued" && !job.total_files);
    if (job.status === "crawling") bar.removeAttribute("value");
    else if (job.total_files) {
      const part = job.current?.bytes_total
        ? job.current.bytes_done / job.current.bytes_total : 0;
      bar.value = Math.min(1, (done + failed + part) / job.total_files);
    } else bar.value = 0;
    bar.setAttribute("aria-label", `Progress of ${job.title || job.slug}`);

    current.hidden = !job.current || job.status !== "downloading";
    if (job.current) {
      const total = job.current.bytes_total ? ` of ${size(job.current.bytes_total)}` : "";
      current.textContent =
        `${tidy(job.current.path.split("/").pop())} (${size(job.current.bytes_done)}${total})`;
    }

    const message = job.error_msg || (failed ? "Some files failed. Open Files to see which." : "");
    problem.hidden = !message || job.status === "cancelled";
    problem.textContent = [message, HINTS[job.error_code]].filter(Boolean).join(" ");

    // Buttons are rebuilt only when what they offer changes, so that focus is not lost.
    const key = `${job.status}|${job.paused}`;
    if (key !== shown) {
      shown = key;
      actions.replaceChildren(...buttonsFor(job).filter(Boolean));
      if (files.open) loadDetail();
    }
  }
  return { root, update };
}

function renderList(container, jobs) {
  const roots = jobs.map((job) => {
    if (!cards.has(job.id)) cards.set(job.id, makeCard(job.id));
    const card = cards.get(job.id);
    card.update(job);
    return card.root;
  });
  // Move only what is out of place.
  roots.forEach((root, i) => {
    if (container.children[i] !== root) container.insertBefore(root, container.children[i] || null);
  });
  while (container.children.length > roots.length) container.lastChild.remove();
}

function renderJobs() {
  const jobs = [...state.jobs.values()].sort((a, b) => a.id - b.id);
  const active = jobs.filter((j) => !finished(j));
  const past = jobs.filter(finished).reverse();
  for (const id of cards.keys()) if (!state.jobs.has(id)) cards.delete(id);
  renderList($("active"), active);
  renderList($("history"), past);
  $("active-empty").hidden = active.length > 0;
  $("history-empty").hidden = past.length > 0;

  const running = active.filter((j) => j.status !== "queued").length;
  const paused = active.filter((j) => j.paused).length;
  $("stat-running").textContent = running;
  $("stat-paused").textContent = paused;
  $("stat-waiting").textContent = active.length - running - paused;
  $("stat-done").textContent = past.filter((j) => j.status === "done").length;
  $("count-active").textContent = active.length;
  $("count-active").hidden = active.length === 0;
  document.title = running ? "Downloading… · Coursera Downloader" : "Coursera Downloader";
}

// ---------- library ----------

async function loadLibrary() {
  await act(null, async () => {
    const data = await api("/library");
    const free = data.disk ? ` · ${size(data.disk.free)} free` : "";
    $("library-folder").textContent = `${data.folder}${free}`;
    $("library-empty").hidden = data.courses.length > 0;
    $("library").replaceChildren(...data.courses.map(libraryCard));
  });
}

function libraryCard(course) {
  const name = state.courses.find((c) => c.slug === course.slug)?.name || course.slug;
  const detail = h("div", { className: "detail" });
  const files = h("details", {}, h("summary", {}, "Files"), detail);
  files.addEventListener("toggle", () => files.open && act(null, async () => {
    const data = await api(`/library/${encodeURIComponent(course.slug)}`);
    detail.replaceChildren(h("ul", { className: "files" }, ...data.files.map((f) => h("li", {},
      h("span", { className: "grow" }, tidy(f.path)),
      h("span", { className: f.missing ? "tag failed" : "tag" },
        f.missing ? "missing" : size(f.size))))));
  }));
  return h("article", { className: "card" },
    h("div", { className: "card-head" },
      h("h3", {}, name),
      course.missing ? h("span", { className: "badge warn" }, `${course.missing} missing`) : null),
    h("p", { className: "muted" },
      `${course.files - course.missing} files · ${size(course.size)} · updated ${when(course.updated)}`),
    h("div", { className: "row" },
      h("button", {
        type: "button",
        onclick: (e) => act(e.currentTarget, () =>
          api("/library/open", { method: "POST", body: { slug: course.slug } })),
      }, "Open folder"),
      h("button", {
        type: "button",
        onclick: async (e) => {
          const button = e.currentTarget;
          await act(button, async () => {
            state.settings = await api("/settings");
            await submit({ slug: course.slug, types: state.settings.default_types, refresh: true },
              button);
          });
        },
      }, course.missing ? "Get missing files" : "Check for new files")),
    files);
}

// ---------- settings ----------

async function loadSettings() {
  await act(null, async () => renderSettings(await api("/settings")));
}

function renderSettings(settings) {
  state.settings = settings;
  $("set-folder").value = settings.download_dir;
  $("set-folder").disabled = settings.download_dir_locked;
  const free = settings.disk ? `${size(settings.disk.free)} free on that disk.` : "";
  $("set-folder-note").textContent = settings.download_dir_locked
    ? `Set by the COURSERA_DOWNLOAD_DIR environment variable. ${free}`
    : `Give the full path. Files already downloaded are not moved. ${free}`;
  typeChecks($("set-types"), settings.default_types);
  $("set-timeout").value = settings.crawl_timeout_minutes;
}

function saveSettings(event) {
  event.preventDefault();
  const body = {
    default_types: ticked($("set-types")),
    crawl_timeout_minutes: Number($("set-timeout").value),
  };
  if (!$("set-folder").disabled) body.download_dir = $("set-folder").value;
  act(event.submitter, async () => {
    renderSettings(await api("/settings", { method: "PUT", body }));
    toast("Settings saved.", "", "good");
  });
}

// ---------- activity ----------

function renderLog() {
  if (state.view !== "activity") return;
  const level = $("log-level").value;
  const rows = state.logs.filter((e) => !level || e.level === level).slice(-300).reverse();
  $("log").replaceChildren(...rows.map((e) => {
    const job = state.jobs.get(e.job_id);
    return h("li", { className: e.level },
      h("time", {}, when(e.ts)),
      h("span", {}, job ? `${job.title || job.slug}: ${eventText(e.message)}`
        : eventText(e.message)));
  }));
  $("log-empty").hidden = rows.length > 0;
}

// ---------- live updates ----------

function handle(name, data) {
  if (name === "snapshot") {
    state.jobs = new Map(data.jobs.map((j) => [j.id, j]));
    state.auth = data.auth;
    state.logs = [];
    renderAuth();
  } else if (name === "job.updated") {
    const before = state.jobs.get(data.id);
    state.jobs.set(data.id, data);
    if (state.view === "library" && data.status !== before?.status && finished(data)) loadLibrary();
  } else if (name === "job.removed") {
    state.jobs.delete(data.id);
  } else if (name === "auth.changed") {
    state.auth = data;
    renderAuth();
  } else if (name === "log") {
    state.logs.push(data);
    if (state.logs.length > 1000) state.logs.shift();
  }
}

/** Read the event stream with fetch, so that the token stays out of the address. */
async function listen() {
  let delay = 500;
  while (state.token) {
    try {
      const response = await fetch("/api/events", {
        headers: { Authorization: `Bearer ${state.token}` },
      });
      if (response.status === 401) return lockOut();
      if (!response.ok) throw new Error(String(response.status));
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
      let buffer = "";
      delay = 500;
      document.body.classList.remove("offline");
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += value;
        const messages = buffer.split("\n\n");
        buffer = messages.pop();
        let changed = false;
        for (const message of messages) {
          const name = /^event: (.*)$/m.exec(message);
          const data = /^data: (.*)$/m.exec(message);
          if (name && data) {
            handle(name[1], JSON.parse(data[1]));
            changed = true;
          }
        }
        if (changed) {
          renderJobs();
          renderLog();
        }
      }
    } catch {
      // the app stopped or is restarting: try again below
    }
    document.body.classList.add("offline");
    $("connection").textContent = "App not running";
    $("connection").className = "pill bad";
    await new Promise((resolve) => setTimeout(resolve, delay));
    delay = Math.min(delay * 2, 5000);
  }
}

// ---------- start ----------

function start() {
  const fromLink = new URLSearchParams(location.hash.slice(1)).get("token");
  if (fromLink) {
    sessionStorage.setItem("token", fromLink);
    history.replaceState(null, "", location.pathname);
  }
  window.addEventListener("hashchange", () => location.hash.includes("token=") && location.reload());
  state.token = sessionStorage.getItem("token") || "";
  if (!state.token) return lockOut();

  for (const el of document.querySelectorAll("[data-view]")) {
    el.addEventListener("click", () => show(el.dataset.view));
  }
  $("browser-form").addEventListener("submit", (event) => {
    event.preventDefault();
    connect({ browser: $("browser").value }, event.submitter);
  });
  $("cauth-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const cauth = $("cauth").value.trim();
    $("cauth").value = "";
    if (cauth) connect({ cauth }, event.submitter);
  });
  $("check").addEventListener("click", (e) => act(e.currentTarget, async () => {
    connectError();
    state.auth = await api("/auth/check", { method: "POST" });
    renderAuth();
    if (state.auth.result && state.auth.result !== "valid") checkFailed(state.auth);
  }));
  $("disconnect").addEventListener("click", (e) => act(e.currentTarget, async () => {
    connectError();
    state.auth = await api("/auth/disconnect", { method: "POST" });
    $("chosen").hidden = true;
    renderAuth();
  }));
  $("courses-refresh").addEventListener("click", (e) => loadCourses(true, e.currentTarget));
  $("course-search").addEventListener("input", renderCourses);
  $("address-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const value = $("address").value.trim();
    if (value) choose(value, state.courses.find((c) => c.slug === value)?.name);
  });
  $("chosen-close").addEventListener("click", () => { $("chosen").hidden = true; });
  $("download-all").addEventListener("click", (e) => {
    const types = ticked($("chosen-types"));
    if (!types.length) return toast("Tick at least one kind of file.");
    submit({ slug: state.chosen.slug, types }, e.currentTarget);
  });
  $("pick-files").addEventListener("click", (e) => pickFiles(e.currentTarget));
  $("pick-all").addEventListener("click", () => pickAll(true));
  $("pick-none").addEventListener("click", () => pickAll(false));
  $("download-picked").addEventListener("click", (e) => downloadPicked(e.currentTarget));
  $("open-root").addEventListener("click", (e) => act(e.currentTarget, () =>
    api("/library/open", { method: "POST" })));
  $("settings-form").addEventListener("submit", saveSettings);
  $("log-level").addEventListener("change", renderLog);

  show("dashboard");
  listen();
}

start();
