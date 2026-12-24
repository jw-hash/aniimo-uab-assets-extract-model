"use strict";

const $ = id => document.getElementById(id);
const token = document.querySelector('meta[name="aniimo-token"]').content;
const {t, language} = window.ANI_I18N;
const locale = language === "zh-CN" ? "zh-CN" : "en-US";
const pathFields = ["input-dir", "output-dir", "asset-platform"];
const active = new Set(["queued", "pending", "running", "cancelling", "canceling"]);
const labels = {queued:"Queued",pending:"Pending",running:"Running",cancelling:"Cancelling",canceling:"Cancelling",cancelled:"Cancelled",canceled:"Cancelled",succeeded:"Succeeded",success:"Succeeded",complete:"Completed",completed:"Completed",done:"Completed",failed:"Failed",error:"Failed",interrupted:"Interrupted"};
const state = { characters:null, selected:new Set(), jobs:[], jobId:"", stream:null, nextEvent:0, results:false, browser:null, browseSeq:0, jobSeq:0, resultSeq:0, pathSeq:0, charSeq:0, timer:null, reconnect:null, drawerTrigger:null, mobile:false };
const CHAR_VIEW_KEY = "aniimo-char-view", CHAR_THUMB_KEY = "aniimo-char-thumb";
const CHAR_THUMB_MIN = 56, CHAR_THUMB_MAX = 180, CHAR_THUMB_DEFAULT = 96;
let charView = "grid", charThumb = CHAR_THUMB_DEFAULT;
try {
  if (localStorage.getItem(CHAR_VIEW_KEY) === "list") charView = "list";
  const savedThumb = Number(localStorage.getItem(CHAR_THUMB_KEY));
  if (Number.isFinite(savedThumb) && savedThumb >= CHAR_THUMB_MIN && savedThumb <= CHAR_THUMB_MAX) charThumb = Math.round(savedThumb);
} catch (_) {}

function element(tag, text, className) {
  const el = document.createElement(tag);
  if (text !== undefined && text !== null) el.textContent = text;
  if (className) el.className = className;
  return el;
}
function notice(message, failure = false) {
  const target = $("notice"); target.textContent = message; target.hidden = !message; target.classList.toggle("error", failure);
}
function readable(value) {
  if (value == null || value === "") return "—";
  if (typeof value === "boolean") return t(value ? "Available" : "Unavailable");
  if (Array.isArray(value)) return value.map(readable).join("\n") || "—";
  if (typeof value === "object") return Object.entries(value).map(([key, val]) => `${key}${language === "zh-CN" ? "：" : ": "}${readable(val)}`).join("\n") || "—";
  return String(value);
}
function filesize(bytes) {
  if (bytes == null || bytes === "" || !Number.isFinite(Number(bytes))) return "";
  let n = Number(bytes);
  const units = ["B", "KiB", "MiB", "GiB", "TiB"];
  let unit = 0;
  while (n >= 1024 && unit < units.length - 1) { n /= 1024; unit++; }
  return `${n.toLocaleString(locale, {maximumFractionDigits:1})} ${units[unit]}`;
}
function date(value) {
  if (value == null || value === "") return "";
  const dt = new Date(typeof value === "number" && Math.abs(value) < 1e12 ? value * 1000 : value);
  return Number.isNaN(dt.valueOf()) ? String(value) : dt.toLocaleString(locale, {hour12:false});
}
function localURL(value) {
  if (!value || typeof value !== "string") return "";
  try { const url = new URL(value, location.href); return url.origin === location.origin && ["http:", "https:"].includes(url.protocol) ? url.href : ""; }
  catch { return ""; }
}
async function api(path, payload) {
  const options = payload === undefined ? {} : {method:"POST", headers:{"Content-Type":"application/json", "X-Token":token}, body:JSON.stringify(payload)};
  const response = await fetch(path, {...options, cache:"no-store"});
  let data;
  try { data = await response.json(); }
  catch { throw new Error(t("The server did not return valid data (HTTP {status}).", {status:response.status})); }
  if (!response.ok) throw new Error(readable(data?.error ?? data?.message ?? data?.detail ?? `HTTP ${response.status}`));
  return data;
}
async function withButton(button, fn, failed = error => notice(error.message, true)) {
  button.disabled = true;
  try { return await fn(); }
  catch (error) { failed(error); }
  finally { button.disabled = false; }
}
function paths() { return {input_dir:$("input-dir").value.trim(), output_dir:$("output-dir").value.trim(), asset_platform:$("asset-platform").value}; }
function validPaths() { return ["input-dir", "output-dir"].every(id => $(id).reportValidity() && ($(id).value.trim() || (notice(t("Enter valid directories."), true), false))); }
function setConnection(message, mode) { const target = $("connection"); target.textContent = message; target.className = `connection ${mode}`; }
async function refreshEnv(useDefaults = false) {
  await withButton($("refresh-env"), async () => {
    const env = await api("/api/env");
    setConnection(t("Connected"), "ok");
    const pairs = [[t("Platform"),env.platform], [t("Version"),env.version], ["Python",env.python], ["Blender",env.blender || t("Blender not detected (some workflows require it)")], [t("Dependencies"),env.dependencies && Object.fromEntries(Object.entries(env.dependencies).map(([name, version]) => [name, version || t("Not installed")]))]];
    $("env-data").replaceChildren(...pairs.flatMap(([key,value]) => [element("dt",key),element("dd",readable(value))]));
    const roots = Array.isArray(env.roots) ? env.roots : env.roots ? [env.roots] : [];
    $("roots").replaceChildren(...roots.map(root => element("li", readable(root?.path ?? root))));
    $("roots-details").hidden = !roots.length;
    state.mobile = Boolean(env.mobile);
    $("workers").max = state.mobile ? 2 : 16;
    $("workers").placeholder = t(state.mobile ? "1 (default)" : "2 (default)");
    $("mobile-hint").textContent = state.mobile
      ? t("Android: enter a readable client directory and a writable output directory on this machine. Another app's private directory is usually inaccessible; select a legally exported readable copy. Browsing does not request system permissions.")
      : t("Browsing shows only directories accessible to the server and never uploads files from this device. On Android, enter a readable client directory available to the local service.");
    if (useDefaults) {
      if (!$("input-dir").value && !env.mobile && env.defaults?.input_dir) $("input-dir").value = env.defaults.input_dir;
    }
  }, error => {
    setConnection(t("Environment check failed"), "error");
    $("env-data").replaceChildren(element("dt", t("Error")), element("dd", error.message, "error"));
  });
}

function markPathsChanged() {
  state.pathSeq++;
  state.charSeq++;
  $("check-result").textContent = "";
  $("check-warnings").hidden = true;
  state.characters = null;
  state.selected.clear();
  renderCharacters();
}
async function checkPaths() {
  if (!validPaths()) return;
  const seq = ++state.pathSeq;
  $("check-result").textContent = t("Checking…");
  $("check-warnings").hidden = true;
  await withButton($("check-paths"), async () => {
    const result = await api("/api/check", paths());
    if (seq !== state.pathSeq) return;
    $("check-result").textContent = [result.ok ? t("Check passed") : t("Check failed"), filesize(result.free_bytes) && t("Free {size}", {size:filesize(result.free_bytes)}), result.project && t("Project {project}", {project:readable(result.project)})].filter(Boolean).join(" · ");
    const warnings = Array.isArray(result.warnings) ? result.warnings : result.warnings ? [result.warnings] : [];
    $("check-warnings").replaceChildren(...warnings.map(message => element("li",readable(message))));
    $("check-warnings").hidden = !warnings.length;
  }, error => { if (seq === state.pathSeq) $("check-result").textContent = error.message; });
}

async function browse(path) {
  const session = state.browser;
  if (!session) return;
  const seq = ++state.browseSeq;
  $("browse-status").textContent = t("Reading directories…");
  $("browse-select").disabled = $("browse-parent").disabled = true;
  $("browse-dirs").replaceChildren();
  try {
    const data = await api("/api/browse", {path});
    if (seq !== state.browseSeq || state.browser !== session) return;
    session.current = data.path || "";
    session.parent = data.parent;
    $("browse-path").value = session.current;
    $("browse-select").disabled = !session.current;
    $("browse-parent").disabled = data.parent == null || data.parent === data.path;
    const dirs = Array.isArray(data.dirs) ? data.dirs : [];
    $("browse-status").textContent = dirs.length ? (session.current ? t("{n} directories", {n:dirs.length}) : t("{n} directories · Choose an accessible root", {n:dirs.length})) : t("No subdirectories to display.");
    $("browse-dirs").replaceChildren(...dirs.map(dir => {
      const button = element("button", `▸ ${dir.name || dir.path}`);
      button.type = "button";
      button.addEventListener("click", () => browse(dir.path));
      return button;
    }));
  } catch (error) {
    if (seq !== state.browseSeq || state.browser !== session) return;
    $("browse-status").textContent = error.message;
    if (path) {
      const roots = element("button", t("View accessible roots"));
      roots.type = "button";
      roots.addEventListener("click", () => browse(""));
      $("browse-dirs").append(roots);
    }
  }
}
function openBrowser(target) {
  state.browser = {target};
  const path = $(target).value.trim();
  $("browse-path").value = path;
  $("browse-dialog").showModal();
  browse(path);
}
function visibleCharacters() {
  const query = $("character-search").value.trim().toLowerCase();
  return (state.characters || []).filter(character => `${character.name ?? ""} ${character.id}`.toLowerCase().includes(query));
}
function updateCharacterCount() {
  $("select-characters").disabled = !visibleCharacters().length;
  $("clear-characters").disabled = !state.selected.size;
  $("character-count").textContent = state.characters === null ? t("Not loaded") : t("Selected {n} / {total}", {n:state.selected.size, total:state.characters.length});
  updatePipelineSummary();
}
function setCharacterView(view, persist = true) {
  charView = view === "list" ? "list" : "grid";
  const target = $("characters");
  target.classList.toggle("grid-view", charView === "grid");
  target.classList.toggle("list-view", charView === "list");
  target.dataset.view = charView;
  $("char-view-grid").setAttribute("aria-pressed", String(charView === "grid"));
  $("char-view-list").setAttribute("aria-pressed", String(charView === "list"));
  if (persist) { try { localStorage.setItem(CHAR_VIEW_KEY, charView); } catch (_) {} }
}
function setCharacterThumb(value, persist = true) {
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return;
  charThumb = Math.round(Math.max(CHAR_THUMB_MIN, Math.min(CHAR_THUMB_MAX, parsed)));
  document.documentElement.style.setProperty("--char-thumb", `${charThumb}px`);
  const slider = $("char-thumb-size");
  slider.value = String(charThumb);
  slider.setAttribute("aria-valuetext", `${charThumb} px`);
  $("char-thumb-size-value").textContent = `${charThumb} px`;
  if (persist) { try { localStorage.setItem(CHAR_THUMB_KEY, String(charThumb)); } catch (_) {} }
}
function initCharacterControls() {
  setCharacterView(charView, false);
  setCharacterThumb(charThumb, false);
}
function renderCharacters() {
  const visible = visibleCharacters();
  updateCharacterCount();
  if (!visible.length) {
    $("characters").replaceChildren(element("p", state.characters === null ? t("No characters to display") : state.characters.length ? t("No matching characters.") : t("No available characters for this path. Scan or build an index first."), "empty"));
    return;
  }
  $("characters").replaceChildren(...visible.map(character => {
    const id = String(character.id), label = element("label", null, "character"), input = element("input");
    input.type = "checkbox"; input.checked = state.selected.has(id);
    input.setAttribute("aria-label", character.name ? `${character.name} (${id})` : id);
    label.dataset.characterId = id;
    label.classList.toggle("selected", input.checked);
    input.addEventListener("change", () => {
      if (input.checked) state.selected.add(id); else state.selected.delete(id);
      label.classList.toggle("selected", input.checked);
      updateCharacterCount();
    });
    label.append(input);
    const media = element("span", null, "character-media");
    media.setAttribute("aria-hidden", "true");
    const image = localURL(character.image);
    if (image) {
      const img = element("img"); img.alt = ""; img.loading = "lazy"; img.src = image;
      img.addEventListener("error", () => { img.remove(); media.classList.add("no-image"); media.textContent = "◈"; });
      media.append(img);
    } else { media.classList.add("no-image"); media.textContent = "◈"; }
    label.append(media);
    const info = element("span", null, "character-info");
    const count = value => Array.isArray(value) ? value.length : value ?? "—";
    info.append(element("strong",character.name || id),element("small",`${id} · ${t("Meshes {meshes} · Animations {clips}", {meshes:count(character.meshes), clips:count(character.clips)})}`));
    label.append(info);
    return label;
  }));
}
async function loadCharacters() {
  if (!validPaths()) return;
  const seq = ++state.charSeq;
  $("character-count").textContent = t("Loading characters…");
  await withButton($("load-characters"), async () => {
    const data = await api("/api/characters", paths());
    if (seq !== state.charSeq) return;
    state.characters = Array.isArray(data.characters) ? data.characters.filter(character => character?.id != null) : [];
    const available = new Set(state.characters.map(character => String(character.id)));
    state.selected = new Set([...state.selected].filter(id => available.has(id)));
    renderCharacters();
    if (data.indexed === false) $("character-count").append(t(" · Resource index not built"));
  }, error => { if (seq === state.charSeq) $("character-count").textContent = error.message; });
}

function pipeline() { const selected = document.querySelector('input[name="pipeline"]:checked'); return selected.value === "custom" ? $("custom-pipeline").value : selected.value; }
function scenarioName() {
  const selected = document.querySelector('input[name="pipeline"]:checked');
  return selected.value === "custom" ? $("custom-pipeline").selectedOptions[0].textContent : selected.closest("label").querySelector("strong").textContent;
}
// The GLB workflow always embeds the skeleton and animations and cannot write
// other output formats. Keep these switches visible but disabled while it is
// selected, and clear any earlier choices so no stale option leaks into a job.
const GLB_BLOCKED_OPTIONS = ["no_anim", "fbx", "blend", "pack_textures", "compress_blend", "shell_fur", "fbx_bake_fur"];
function applyGlbOptionState(glb) {
  for (const field of document.querySelectorAll("[data-option]")) {
    if (!GLB_BLOCKED_OPTIONS.includes(field.dataset.option)) continue;
    const label = field.closest("label");
    if (glb) {
      field.checked = false;
      field.disabled = true;
      field.title = t("Not available for GLB export");
      if (label) { label.classList.add("option-disabled"); label.title = t("Not available for GLB export"); }
    } else {
      field.disabled = false;
      field.removeAttribute("title");
      if (label) { label.classList.remove("option-disabled"); label.removeAttribute("title"); }
    }
  }
}
function updatePipelineSummary() {
  const value = document.querySelector('input[name="pipeline"]:checked').value;
  $("custom-scene").hidden = value !== "custom";
  const glb = value === "glb";
  $("glb-hint").hidden = !glb;
  applyGlbOptionState(glb);
  $("submit-summary").textContent = `${scenarioName()} · ${state.selected.size ? t("Selected {n} characters", {n:state.selected.size}) : t("All characters")}`;
}
function config() {
  const options = {};
  for (const field of document.querySelectorAll("[data-option]")) {
    if (field.disabled) continue;
    const key = field.dataset.option, value = field.value.trim();
    if (field.type === "checkbox") { if (field.checked) options[key] = true; }
    else if (value) options[key] = field.type === "number" ? field.valueAsNumber : field.hasAttribute("data-boolean") ? value === "true" : value;
  }
  const selectedPipeline = pipeline();
  if (selectedPipeline === "glb") for (const key of GLB_BLOCKED_OPTIONS) delete options[key];
  return {...paths(), pipeline:selectedPipeline, characters:[...state.selected], jobs:$("workers").value ? $("workers").valueAsNumber : state.mobile ? 1 : 2, options};
}

function drawer(show) {
  const desktop = window.matchMedia("(min-width:1051px)").matches;
  if (desktop) {
    $("drawer").hidden = false;
    $("drawer-scrim").hidden = true;
    document.querySelector("main").inert = document.querySelector(".topbar").inert = false;
    document.body.classList.toggle("log-collapsed", !show);
    $("open-drawer").setAttribute("aria-expanded", String(show));
    return;
  }
  if (show && $("drawer").hidden) state.drawerTrigger = document.activeElement;
  $("drawer").hidden = $("drawer-scrim").hidden = !show;
  $("open-drawer").setAttribute("aria-expanded", String(show));
  $("drawer").setAttribute("role", "dialog");
  $("drawer").setAttribute("aria-modal", "true");
  document.querySelector("main").inert = show;
  document.querySelector(".topbar").inert = show;
  document.body.classList.toggle("drawing", show);
  if (show) $("close-drawer").focus(); else if (state.drawerTrigger instanceof HTMLElement) state.drawerTrigger.focus();
}
function endpoint(id, action = "") { return `/api/jobs/${encodeURIComponent(id)}${action ? `/${action}` : ""}`; }
function statusLabel(job) { return t(labels[job.status] || job.status || "Unknown status"); }
function jobTitle(job) { return `${statusLabel(job)} · ${job.config?.pipeline || t("Task")} · ${job.id} · ${date(job.created)}`; }
function rememberJob(job) {
  if (!job?.id) throw new Error(t("The server did not return a job ID."));
  state.jobSeq++;
  const id = String(job.id);
  state.jobs = [job, ...state.jobs.filter(item => String(item.id) !== id)];
  renderJobs(id);
  selectJob(id, true);
}
function renderJobs(preferred = state.jobId) {
  const opts = state.jobs.map(job => {
    const opt = element("option", jobTitle(job)); opt.value = String(job.id); return opt;
  });
  if (!opts.length) { const opt = element("option", t("No tasks yet")); opt.value = ""; opts.push(opt); }
  $("jobs").replaceChildren(...opts);
  $("jobs").value = opts.some(opt => opt.value === preferred) ? preferred : opts[0].value;
}
async function refreshJobs() {
  const seq = ++state.jobSeq;
  const data = await api("/api/jobs");
  if (seq !== state.jobSeq) return;
  state.jobs = Array.isArray(data.jobs) ? data.jobs.filter(job => job?.id != null) : [];
  renderJobs();
  selectJob($("jobs").value);
}
function ensurePolling() {
  if (state.jobs.some(job => active.has(job.status))) {
    if (!state.timer) state.timer = setTimeout(() => {
      state.timer = null;
      refreshJobs().catch(() => ensurePolling());
    }, 1700);
  } else if (state.timer) { clearTimeout(state.timer); state.timer = null; }
}
function showJob(job) {
  $("job-overview").hidden = !job;
  if (!job) return;
  $("job-status").textContent = statusLabel(job);
  $("job-stage").textContent = job.stage ? t("Stage: {stage}", {stage:readable(job.stage)}) : "";
  const progress = job.progress;
  const raw = typeof progress === "object" && progress ? (progress.percent ?? progress.value ?? (progress.total ? 100 * progress.current / progress.total : null)) : progress;
  const value = Number(raw);
  if (raw != null && raw !== "" && Number.isFinite(value)) $("job-progress").value = Math.max(0, Math.min(100, value));
  else if (active.has(job.status)) $("job-progress").removeAttribute("value");
  else $("job-progress").value = ["succeeded","success","complete","completed","done"].includes(job.status) ? 100 : 0;
  $("job-summary").textContent = [job.project && t("Project {project}", {project:readable(job.project)}), job.created && t("Created {time}", {time:date(job.created)}), job.started && t("Started {time}", {time:date(job.started)}), job.ended && t("Ended {time}", {time:date(job.ended)}), (typeof raw === "number" && Number.isFinite(raw)) && t("Progress {value}%", {value:raw.toFixed(0)})].filter(Boolean).join(" · ");
  $("job-error").hidden = !job.error;
  $("job-error").textContent = job.error ? readable(job.error) : "";
  $("cancel-job").hidden = !active.has(job.status);
  $("cancel-job").disabled = ["cancelling", "canceling"].includes(job.status);
  $("retry-job").hidden = active.has(job.status);
  $("download-log").hidden = false;
  $("download-log").href = endpoint(state.jobId, "log");
  $("download-log").download = `aniimo-${state.jobId}.log`;
}
function selectJob(id, force = false) {
  const changed = id !== state.jobId || force;
  state.jobId = id;
  showJob(state.jobs.find(job => String(job.id) === id));
  if (changed) {
    closeStream();
    state.nextEvent = 0;
    $("log").replaceChildren();
    $("stream-status").textContent = id ? t("Connecting to log…") : t("Select a task");
    if (id) streamLog(id);
    if (state.results) loadResults();
  }
  ensurePolling();
}
function closeStream() {
  if (state.stream) { state.stream.close(); state.stream = null; }
  if (state.reconnect) { clearTimeout(state.reconnect); state.reconnect = null; }
}
function addLine(event) {
  if (!event || typeof event !== "object") return;
  const seq = Number(event.seq);
  if (Number.isFinite(seq) && seq > 0) {
    if (seq <= state.nextEvent) return;
    state.nextEvent = seq;
  }
  const log = $("log"), row = element("div", null, "log-line");
  const level = String(event.level || "info");
  row.dataset.level = level.toLowerCase();
  const metadata = [date(event.ts), event.stage, level.toUpperCase()].filter(Boolean).map(value => `[${value}]`).join(" ");
  row.append(element("span", metadata, "log-meta"), document.createTextNode(` ${String(event.line ?? "")}`));
  log.append(row);
  while (log.childElementCount > 1600) log.firstElementChild.remove();
  if ($("follow-log").checked) log.scrollTop = log.scrollHeight;
}
function streamLog(id, after = 0) {
  const source = new EventSource(`${endpoint(id, "events")}?after=${after}`);
  state.stream = source;
  const current = () => state.stream === source && state.jobId === id;
  source.onopen = () => { if (current()) $("stream-status").textContent = t("Live connection · last 1600 lines"); };
  source.onmessage = message => {
    if (!current()) return;
    try { addLine(JSON.parse(message.data)); } catch { addLine({line:message.data}); }
  };
  source.addEventListener("done", () => {
    if (!current()) return;
    closeStream();
    $("stream-status").textContent = t("Log finished · last 1600 lines");
    refreshJobs().catch(() => {});
    if (state.results) loadResults();
  });
  source.onerror = () => {
    if (!current()) return;
    source.close(); state.stream = null;
    $("stream-status").textContent = t("Log connection interrupted · retrying");
    state.reconnect = setTimeout(() => { state.reconnect = null; if (state.jobId === id && !state.stream) streamLog(id, state.nextEvent); }, 1500);
  };
}
function tab(results) {
  state.results = results;
  $("log-panel").hidden = results;
  $("results-panel").hidden = !results;
  $("show-log").setAttribute("aria-pressed", String(!results));
  $("show-results").setAttribute("aria-pressed", String(results));
  if (results) loadResults();
  else if ($("follow-log").checked) $("log").scrollTop = $("log").scrollHeight;
}
async function loadResults() {
  const seq = ++state.resultSeq, id = state.jobId;
  $("result-chars").replaceChildren(); $("result-files").replaceChildren();
  $("results-summary").textContent = id ? t("Loading outputs…") : t("Select a task to inspect its output.");
  if (!id) return;
  try {
    const data = await api(endpoint(id, "results"));
    if (seq !== state.resultSeq || id !== state.jobId) return;
    const files = Array.isArray(data.files) ? data.files : [], characters = Array.isArray(data.characters) ? data.characters : [];
    $("results-summary").textContent = files.length || characters.length ? t("{files} files · {characters} characters{truncated}", {files:files.length, characters:characters.length, truncated:data.truncated ? t(" · List reached display limit") : ""}) : t("No output yet. A running job may create files later.");
    if (characters.length) {
      const list = element("ul");
      characters.forEach(character => {
        const clips = Array.isArray(character.clips)
          ? `${t("{n} animation clips", {n:character.clips.length})}${character.clips.length ? `${language === "zh-CN" ? "（" : " ("}${character.clips.map(item => item?.name ?? item?.id ?? readable(item)).join(language === "zh-CN" ? "、" : ", ")}${language === "zh-CN" ? "）" : ")"}` : ""}`
          : t("Animations {value}", {value:readable(character.clips)});
        list.append(element("li", `${character.id}${language === "zh-CN" ? "：" : ": "}${clips}`));
      });
      $("result-chars").append(element("h3", t("Character animations")), list);
    }
    for (const file of files) {
      const row = element("li"), url = localURL(file.url), name = file.path || t("Untitled file");
      if (url) { const link = element("a", name); link.href = url; link.download = ""; row.append(link); }
      else row.append(element("span", name));
      row.append(element("span",filesize(file.size),"file-size"));
      $("result-files").append(row);
    }
  } catch (error) { if (seq === state.resultSeq && id === state.jobId) $("results-summary").textContent = t("Unable to read outputs: {error}", {error:error.message}); }
}

pathFields.forEach(id => $(id).addEventListener(id === "asset-platform" ? "change" : "input", markPathsChanged));
document.querySelectorAll("[data-browse]").forEach(button => button.addEventListener("click", () => openBrowser(button.dataset.browse)));
$("browse-path-form").addEventListener("submit", event => { event.preventDefault(); browse($("browse-path").value.trim()); });
$("browse-parent").addEventListener("click", () => { if (state.browser) browse(state.browser.parent); });
$("browse-select").addEventListener("click", () => {
  if (!state.browser?.current) return;
  $(state.browser.target).value = state.browser.current;
  markPathsChanged();
  $("browse-dialog").close();
});
$("close-browser").addEventListener("click", () => $("browse-dialog").close());
$("browse-dialog").addEventListener("close", () => { state.browser = null; });
$("refresh-env").addEventListener("click", () => refreshEnv());
$("check-paths").addEventListener("click", checkPaths);
$("load-characters").addEventListener("click", loadCharacters);
$("character-search").addEventListener("input", renderCharacters);
$("select-characters").addEventListener("click", () => { visibleCharacters().forEach(character => state.selected.add(String(character.id))); renderCharacters(); });
$("clear-characters").addEventListener("click", () => { state.selected.clear(); renderCharacters(); });
$("char-view-grid").addEventListener("click", () => setCharacterView("grid"));
$("char-view-list").addEventListener("click", () => setCharacterView("list"));
$("char-thumb-size").addEventListener("input", event => setCharacterThumb(event.target.value));
$("char-thumb-size").addEventListener("change", event => setCharacterThumb(event.target.value));
document.querySelectorAll('[name="pipeline"], #custom-pipeline').forEach(input => input.addEventListener("change", updatePipelineSummary));
$("workflow").addEventListener("submit", event => {
  event.preventDefault();
  if (!validPaths()) return;
  withButton($("submit-job"), async () => {
    const result = await api("/api/jobs", config());
    rememberJob(result.job || result);
    notice(t("Job submitted."));
    tab(false); drawer(true);
  });
});
$("workflow").addEventListener("invalid", event => { const details = event.target.closest("details"); if (details) details.open = true; }, true);
$("open-drawer").addEventListener("click", () => { drawer(true); refreshJobs().catch(error => { $("stream-status").textContent = error.message; }); });
$("close-drawer").addEventListener("click", () => drawer(false));
$("drawer-scrim").addEventListener("click", () => drawer(false));
document.addEventListener("keydown", event => {
  if ($("drawer").hidden || $("browse-dialog").open) return;
  if (event.key === "Escape") { event.preventDefault(); drawer(false); }
  if (event.key === "Tab") {
    const focusable = [...$("drawer").querySelectorAll("button:not(:disabled), select:not(:disabled), a[href], input:not(:disabled), [tabindex='0']")].filter(el => el.getClientRects().length);
    if (event.shiftKey && document.activeElement === focusable[0]) { event.preventDefault(); focusable.at(-1)?.focus(); }
    else if (!event.shiftKey && document.activeElement === focusable.at(-1)) { event.preventDefault(); focusable[0]?.focus(); }
  }
});
$("jobs").addEventListener("change", () => selectJob($("jobs").value));
$("refresh-jobs").addEventListener("click", () => withButton($("refresh-jobs"), async () => { await refreshJobs(); if (state.results) await loadResults(); }, error => { $("stream-status").textContent = error.message; }));
$("cancel-job").addEventListener("click", () => withButton($("cancel-job"), async () => { const id = state.jobId; await api(endpoint(id, "cancel"), {}); await refreshJobs(); }, error => { $("job-error").textContent = error.message; $("job-error").hidden = false; }));
$("retry-job").addEventListener("click", () => withButton($("retry-job"), async () => { const result = await api(endpoint(state.jobId, "retry"), {}); rememberJob(result.job || result); tab(false); }, error => { $("job-error").textContent = error.message; $("job-error").hidden = false; }));
$("show-log").addEventListener("click", () => tab(false));
$("show-results").addEventListener("click", () => tab(true));
$("follow-log").addEventListener("change", () => { if ($("follow-log").checked) $("log").scrollTop = $("log").scrollHeight; });
// Collapse cards without hiding their configured inputs from the form state.
document.querySelectorAll(".node>header").forEach(header => {
  const node = header.closest(".node");
  const toggle = element("button", "−");
  toggle.type = "button"; toggle.className = "node-toggle"; toggle.title = t("Collapse / expand node");
  toggle.setAttribute("aria-label", t("Collapse or expand node")); toggle.setAttribute("aria-expanded", "true");
  header.append(toggle);
  toggle.addEventListener("click", event => {
    event.stopPropagation();
    const collapsed = node.classList.toggle("collapsed");
    toggle.textContent = collapsed ? "+" : "−"; toggle.setAttribute("aria-expanded", String(!collapsed));
  });
  // Desktop: drag from the original layout position. Use absolute deltas so
  // layout changes under the pointer cannot feed back into the movement.
  let offsetX = 0, offsetY = 0, drag = null;
  const paintNode = () => { node.style.transform = offsetX || offsetY ? `translate(${offsetX}px, ${offsetY}px)` : ""; };
  header.addEventListener("dblclick", event => {
    if (event.target.closest("button")) return;
    offsetX = offsetY = 0; node.style.zIndex = ""; paintNode();
  });
  header.addEventListener("pointerdown", event => {
    if (window.matchMedia("(max-width:1050px)").matches || event.button !== 0 || event.target.closest("button")) return;
    event.preventDefault();
    drag = {id:event.pointerId, x:event.clientX, y:event.clientY, originX:offsetX, originY:offsetY};
    window.addEventListener("pointermove", moveDrag, true);
    window.addEventListener("pointerup", endDrag, true);
    window.addEventListener("pointercancel", endDrag, true);
    window.addEventListener("blur", endDrag);
  });
  function moveDrag(event) {
    if (!drag || event.pointerId !== drag.id) return;
    const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
    if (!node.classList.contains("dragging") && Math.abs(dx) + Math.abs(dy) < 5) return;
    offsetX = drag.originX + dx; offsetY = drag.originY + dy;
    node.classList.add("dragging"); paintNode();
  }
  function endDrag(event) {
    if (!drag || (event?.pointerId !== undefined && event.pointerId !== drag.id)) return;
    drag = null; node.classList.remove("dragging");
    window.removeEventListener("pointermove", moveDrag, true);
    window.removeEventListener("pointerup", endDrag, true);
    window.removeEventListener("pointercancel", endDrag, true);
    window.removeEventListener("blur", endDrag);
  }
});

// Resize nodes from a bottom-right grip. Pointer deltas are absolute from the
// pointer-down position and the node's layout width/height, so a prior header
// drag (a CSS translate) cannot skew the result. Sizes persist per stable
// heading id and apply only on desktop (>=1051px).
const NODE_SIZE_KEY = "aniimo-node-sizes";
const NODE_MIN_WIDTH = 260, NODE_MIN_HEIGHT = 120, NODE_VIEWPORT_MARGIN = 24;
const nodeDesktop = window.matchMedia("(min-width:1051px)");
function loadNodeSizes() {
  try {
    const data = JSON.parse(localStorage.getItem(NODE_SIZE_KEY) || "{}");
    if (!data || typeof data !== "object" || Array.isArray(data)) return {};
    const sizes = {};
    for (const [key, size] of Object.entries(data)) {
      if (!size || typeof size !== "object") continue;
      const width = Number(size.width), height = Number(size.height);
      if (Number.isFinite(width) && Number.isFinite(height) && width >= NODE_MIN_WIDTH && height >= NODE_MIN_HEIGHT) sizes[key] = {width: Math.round(width), height: Math.round(height)};
    }
    return sizes;
  } catch (_) { return {}; }
}
let nodeSizes = loadNodeSizes();
function saveNodeSizes() { try { localStorage.setItem(NODE_SIZE_KEY, JSON.stringify(nodeSizes)); } catch (_) {} }
function nodeKey(node) { return node.getAttribute("aria-labelledby") || node.querySelector("h2[id]")?.id || ""; }
function clampNodeSize(width, height) {
  const maxWidth = Math.max(NODE_MIN_WIDTH, window.innerWidth - NODE_VIEWPORT_MARGIN);
  const maxHeight = Math.max(NODE_MIN_HEIGHT, window.innerHeight - NODE_VIEWPORT_MARGIN);
  return {width: Math.round(Math.max(NODE_MIN_WIDTH, Math.min(maxWidth, width))), height: Math.round(Math.max(NODE_MIN_HEIGHT, Math.min(maxHeight, height)))};
}
function applyNodeSize(node, size) {
  if (!size) return;
  const next = clampNodeSize(size.width, size.height);
  node.style.width = `${next.width}px`;
  node.style.height = `${next.height}px`;
  node.classList.add("resized");
}
function clearNodeSize(node) { node.style.width = ""; node.style.height = ""; node.classList.remove("resized"); }
function resetNodeSize(node) {
  clearNodeSize(node);
  const key = nodeKey(node);
  if (key && Object.hasOwn(nodeSizes, key)) { delete nodeSizes[key]; saveNodeSizes(); }
}
function applyStoredNodeSizes() {
  if (!nodeDesktop.matches) return;
  for (const node of document.querySelectorAll(".node")) {
    const size = nodeSizes[nodeKey(node)];
    if (size) applyNodeSize(node, size);
  }
}
function initNodeResizing() {
  for (const node of document.querySelectorAll(".node")) {
    const key = nodeKey(node);
    if (!key) continue;
    const handle = element("button", null, "node-resize");
    handle.type = "button";
    handle.dataset.nodeResize = key;
    handle.title = t("Drag to resize; double-click to reset");
    handle.setAttribute("aria-label", t("Resize {name}", {name: node.querySelector("h2")?.textContent || key}));
    node.append(handle);
    let resize = null;
    const restoreBefore = current => {
      if (current.before) applyNodeSize(node, current.before); else clearNodeSize(node);
    };
    const cleanupResize = () => {
      window.removeEventListener("pointermove", move, true);
      window.removeEventListener("pointerup", up, true);
      window.removeEventListener("pointercancel", cancel, true);
      window.removeEventListener("keydown", escapeDrag, true);
      window.removeEventListener("blur", blur);
      node.classList.remove("resizing");
      document.body.classList.remove("node-resizing");
    };
    const finishResize = save => {
      const current = resize;
      if (!current) return;
      resize = null;
      cleanupResize();
      if (save && current.moved) { nodeSizes[key] = {width: current.width, height: current.height}; saveNodeSizes(); }
    };
    function move(event) {
      if (!resize || event.pointerId !== resize.id) return;
      const dx = event.clientX - resize.x, dy = event.clientY - resize.y;
      if (!resize.moved && Math.abs(dx) + Math.abs(dy) < 3) return;
      resize.moved = true;
      const next = clampNodeSize(resize.originWidth + dx, resize.originHeight + dy);
      resize.width = next.width; resize.height = next.height;
      node.style.width = `${next.width}px`;
      node.style.height = `${next.height}px`;
      node.classList.add("resized", "resizing");
    }
    function up(event) { if (resize && event.pointerId === resize.id) finishResize(true); }
    function cancel(event) { if (resize && event.pointerId === resize.id) { restoreBefore(resize); finishResize(false); } }
    function blur() { if (resize) finishResize(true); }
    function escapeDrag(event) {
      if (!resize || event.key !== "Escape") return;
      event.preventDefault(); event.stopPropagation();
      restoreBefore(resize); finishResize(false);
    }
    handle.addEventListener("pointerdown", event => {
      if (!nodeDesktop.matches || event.button !== 0 || resize) return;
      event.stopPropagation();
      const rect = node.getBoundingClientRect();
      const before = nodeSizes[key] ? {...nodeSizes[key]} : null;
      resize = {id:event.pointerId, x:event.clientX, y:event.clientY, originWidth:rect.width, originHeight:rect.height, width:rect.width, height:rect.height, moved:false, before};
      node.classList.add("resizing");
      document.body.classList.add("node-resizing");
      window.addEventListener("pointermove", move, true);
      window.addEventListener("pointerup", up, true);
      window.addEventListener("pointercancel", cancel, true);
      window.addEventListener("keydown", escapeDrag, true);
      window.addEventListener("blur", blur);
    });
    handle.addEventListener("dblclick", event => {
      event.preventDefault(); event.stopPropagation();
      if (nodeDesktop.matches) resetNodeSize(node);
    });
    handle.addEventListener("keydown", event => {
      if (!nodeDesktop.matches) return;
      if (event.key === "Escape" || event.key === "Home") {
        event.preventDefault(); event.stopPropagation();
        resetNodeSize(node); return;
      }
      const step = {ArrowRight:[1, 0], ArrowLeft:[-1, 0], ArrowDown:[0, 1], ArrowUp:[0, -1]}[event.key];
      if (!step) return;
      event.preventDefault(); event.stopPropagation();
      const rect = node.getBoundingClientRect(), delta = event.shiftKey ? 40 : 16;
      const next = clampNodeSize(rect.width + step[0] * delta, rect.height + step[1] * delta);
      applyNodeSize(node, next);
      nodeSizes[key] = next; saveNodeSizes();
    });
  }
  applyStoredNodeSizes();
}

// Drag the sidebar edge, or use keyboard arrows. Width is kept in this browser.
const logWidth = {min:300, max:640};
function setLogWidth(value) {
  const width = Math.round(Math.max(logWidth.min, Math.min(logWidth.max, Math.min(value, window.innerWidth * .56))));
  document.documentElement.style.setProperty("--log-w", `${width}px`);
  $("log-resizer").setAttribute("aria-valuenow", String(width));
  try { localStorage.setItem("aniimo-log-width", String(width)); } catch (_) {}
}
try {
  const saved = Number(localStorage.getItem("aniimo-log-width"));
  if (saved >= logWidth.min && saved <= logWidth.max) setLogWidth(saved);
} catch (_) {}
$("log-resizer").addEventListener("pointerdown", event => {
  event.preventDefault(); $("log-resizer").setPointerCapture(event.pointerId);
  const move = e => setLogWidth(window.innerWidth - e.clientX);
  const up = () => { $("log-resizer").removeEventListener("pointermove", move); $("log-resizer").removeEventListener("pointerup", up); };
  $("log-resizer").addEventListener("pointermove", move); $("log-resizer").addEventListener("pointerup", up);
});
$("log-resizer").addEventListener("keydown", event => {
  if (!["ArrowLeft", "ArrowRight", "Home"].includes(event.key)) return;
  event.preventDefault();
  const width = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--log-w")) || 390;
  setLogWidth(event.key === "Home" ? 390 : width + (event.key === "ArrowLeft" ? 16 : -16));
});
let wasDesktop = window.matchMedia("(min-width:1051px)").matches;
window.addEventListener("resize", () => {
  const desktop = nodeDesktop.matches;
  if (desktop) {
    applyStoredNodeSizes();
    if (!document.body.classList.contains("log-collapsed")) drawer(true);
  } else {
    for (const node of document.querySelectorAll(".node")) clearNodeSize(node);
    if (wasDesktop) drawer(false);
  }
  wasDesktop = desktop;
});

initCharacterControls();
initNodeResizing();
updatePipelineSummary();
$("language-toggle").textContent = language === "zh-CN" ? "English" : "中文";
$("language-toggle").addEventListener("click", () => {
  const next = language === "en" ? "zh-CN" : "en";
  try { localStorage.setItem("aniimo-lang", next); } catch (_) {}
  const url = new URL(location.href); url.searchParams.set("lang", next); location.href = url.href;
});
drawer(window.matchMedia("(min-width:1051px)").matches);
refreshEnv(true);
refreshJobs().catch(() => {});
