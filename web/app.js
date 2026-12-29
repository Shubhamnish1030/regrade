// Regrade: the page logic. Plain JavaScript, no libraries.
// It asks the server for data (/api/...), then draws one page.
// A project has its own documents, fields, tests, instructions and runs.

const STEPS = [
  { id: "run", name: "Run the AI" },
  { id: "review", name: "Review answers" },
  { id: "results", name: "Results" },
  { id: "instructions", name: "Instructions" },
];
const OTHER_PAGES = ["documents", "new"];

const KIND_TEXT = {
  practice: "Simple hand-written rules for this demo, not a real model. Free, and it ignores the instructions.",
  groq: "A real open model on Groq's servers. Uses your Groq key and its limits.",
  claude: "A real Claude model. Billed to your Claude Console account.",
};
const TYPE_TEXT = { list: "List of names", text: "One piece of text", number: "Whole number" };

let projects = [];         // from /api/projects
let state = null;          // everything about the current project
const view = { reviewRun: null, reviewNote: null, onlyNew: true, before: null, after: null, job: null, flash: null };

const page = document.getElementById("page");

// --- small helpers ---------------------------------------------------------

// Text from documents and models is always escaped before it goes into the page.
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function api(path, body) {
  const response = await fetch(path, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) {
    const detail = Array.isArray(data.detail) ? data.detail.map((d) => d.msg).join(". ") : data.detail;
    throw new Error(detail || "The server did not accept that.");
  }
  return data;
}

const projectId = () => localStorage.getItem("regrade-project");
const here = (path) => `/api/p/${projectId()}${path}`;       // an address inside the current project
const fields = () => state.project.fields;
const label = (key) => fields().find((f) => f.key === key)?.label || key;

const runLabel = (run) => `${run.id} · ${run.model.replace("groq/", "")} · v${run.instructions_version}` +
  (run.percent === null ? "" : ` · ${run.percent}%`);

function showValue(value) {
  if (Array.isArray(value)) return value.length ? value.map(esc).join(", ") : "none";
  return value === null || value === undefined || value === "" ? "none" : esc(value);
}

function answerBlock(title, answer, wrong = []) {
  if (!answer || answer.error) {
    return `<div class="answer"><h3>${esc(title)}</h3><div class="fact wrong"><span class="icon bad">✕</span> No answer: ${esc(answer ? answer.error : "missing")}</div></div>`;
  }
  const facts = fields().map((field) => {
    const bad = wrong.includes(field.key);
    return `<div class="fact ${bad ? "wrong" : ""}"><div class="name">${esc(field.label)}${bad ? ' · <span class="icon bad">✕</span> wrong' : ""}</div>${showValue(answer[field.key])}</div>`;
  }).join("");
  return `<div class="answer"><h3>${esc(title)}</h3>${facts}</div>`;
}

function flashHtml() {
  if (!view.flash) return "";
  const html = `<div class="notice ${view.flash.bad ? "bad" : ""}" role="status">${esc(view.flash.text)}</div>`;
  view.flash = null;
  return html;
}

const needDocuments = (title) => `<h1>${title}</h1><div class="notice">This project has no documents yet. <a href="#documents">Add documents</a> first.</div>`;

// --- frame -----------------------------------------------------------------

function currentPage() {
  const id = location.hash.replace("#", "");
  if (STEPS.some((s) => s.id === id) || OTHER_PAGES.includes(id)) return id;
  if (state && !state.documents.length) return "documents";
  return state && state.runs.length ? "results" : "run";
}

function drawFrame(current) {
  document.getElementById("nav").innerHTML =
    `<a href="#documents" ${current === "documents" ? 'aria-current="page"' : ""}>Documents</a>` +
    STEPS.map((s, i) => `<a href="#${s.id}" ${s.id === current ? 'aria-current="page"' : ""}><span class="num">${i + 1}</span>${s.name}</a>`).join("");
  document.getElementById("counts").innerHTML = `
    <select id="project" aria-label="Project">${projects.map((p) =>
      `<option value="${esc(p.id)}" ${p.id === projectId() ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select>
    <a class="button small" href="#new">New project</a>`;
  document.getElementById("project").onchange = (e) => {
    localStorage.setItem("regrade-project", e.target.value);
    Object.assign(view, { reviewRun: null, reviewNote: null, before: null, after: null });
    history.replaceState(null, "", "#");
    refresh();
  };
}

async function refresh() {
  projects = await api("/api/projects");
  if (!projects.some((p) => p.id === projectId())) localStorage.setItem("regrade-project", projects[0].id);
  state = await api(here("/state"));
  // Pin the page in the address, so it does not jump when data changes.
  const known = STEPS.some((s) => "#" + s.id === location.hash) || OTHER_PAGES.some((p) => "#" + p === location.hash);
  if (!known) history.replaceState(null, "", "#" + currentPage());
  const current = currentPage();
  drawFrame(current);
  await { documents: drawDocuments, new: drawNew, run: drawRun, review: drawReview, results: drawResults, instructions: drawInstructions }[current]();
}

window.addEventListener("hashchange", refresh);

// --- new project -----------------------------------------------------------

function fieldRow(field = { label: "", type: "list", description: "" }) {
  return `<div class="field-row">
    <input type="text" class="f-label" placeholder="Name, such as Invoice total" value="${esc(field.label)}" aria-label="Field name">
    <select class="f-type" aria-label="Field type">${Object.entries(TYPE_TEXT).map(([type, text]) =>
      `<option value="${type}" ${type === field.type ? "selected" : ""}>${text}</option>`).join("")}</select>
    <input type="text" class="f-description" placeholder="Hint for the AI (optional)" value="${esc(field.description)}" aria-label="Hint for the AI">
    <button type="button" class="remove" aria-label="Remove this field">✕</button>
  </div>`;
}

function drawNew() {
  page.innerHTML = `
    <h1>New project</h1>
    <p class="lead">A project is one job you want an AI to do on your documents. Say what the job is, and which facts the AI should pull out of each document.</p>
    ${flashHtml()}
    <form class="card space" id="newProject">
      <div class="field" style="margin-top:0"><label for="p-name">Project name</label><input type="text" id="p-name" placeholder="Supplier invoices" maxlength="80"></div>
      <div class="field"><label for="p-task">What should the AI do?</label>
        <textarea id="p-task" style="min-height:110px" placeholder="You read a supplier invoice and pull out the key facts."></textarea>
        <p class="hint">This becomes version 1 of the instructions. You can improve it later in step 4.</p></div>
      <div class="field"><label>Facts to pull out of each document</label>
        <div id="fieldRows">${fieldRow()}${fieldRow({ label: "", type: "number", description: "" })}</div>
        <div class="row space"><button type="button" id="addField">Add a field</button></div>
        <p class="hint">Fields cannot be changed after the project is made, because the tests depend on them.</p></div>
      <div class="row space"><button class="primary" type="submit">Create project</button></div>
    </form>`;

  const rows = document.getElementById("fieldRows");
  const wire = () => rows.querySelectorAll(".remove").forEach((b) => { b.onclick = () => { if (rows.children.length > 1) b.parentElement.remove(); }; });
  wire();
  document.getElementById("addField").onclick = () => { rows.insertAdjacentHTML("beforeend", fieldRow()); wire(); };
  document.getElementById("newProject").onsubmit = async (event) => {
    event.preventDefault();
    const made = [...rows.children].map((row) => ({
      label: row.querySelector(".f-label").value.trim(), type: row.querySelector(".f-type").value,
      description: row.querySelector(".f-description").value.trim(),
    })).filter((f) => f.label);
    const fail = (text) => {
      const old = page.querySelector(".notice"); if (old) old.remove();
      page.querySelector(".lead").insertAdjacentHTML("afterend", `<div class="notice bad" role="alert">${esc(text)}</div>`);
      window.scrollTo(0, 0);
    };
    if (!document.getElementById("p-name").value.trim()) return fail("Give the project a name.");
    if (!document.getElementById("p-task").value.trim()) return fail("Say what the AI should do.");
    if (!made.length) return fail("Add at least one fact for the AI to pull out.");
    try {
      const created = await api("/api/projects", { name: document.getElementById("p-name").value.trim(), task: document.getElementById("p-task").value.trim(), fields: made });
      localStorage.setItem("regrade-project", created.id);
      Object.assign(view, { reviewRun: null, reviewNote: null, before: null, after: null, flash: { text: `Created ${created.name}. Now add its documents.` } });
      location.hash = "#documents";
    } catch (error) { fail(error.message); }
  };
}

// --- documents -------------------------------------------------------------

function drawDocuments() {
  const docs = state.documents;
  const list = docs.length ? `<div class="card space table-wrap"><table>
      <thead><tr><th>Id</th><th>Name</th><th>Starts with</th><th class="num">Characters</th></tr></thead>
      <tbody>${docs.map((d) => `<tr><td class="mono">${esc(d.id)}</td><td>${esc(d.name || "")}</td>
        <td class="muted clip">${esc(d.text.slice(0, 90))}</td><td class="num">${d.text.length.toLocaleString()}</td></tr>`).join("")}</tbody></table></div>`
    : `<div class="notice">No documents yet. Add the first ones below.</div>`;
  const fieldList = fields().map((f) => `<span class="chip">${esc(f.label)} · ${TYPE_TEXT[f.type].toLowerCase()}</span>`).join(" ");

  page.innerHTML = `
    <h1>${esc(state.project.name)}</h1>
    <p class="lead">The AI pulls these facts out of each document: ${fieldList}</p>
    ${flashHtml()}
    <h2>Documents <span class="muted">${docs.length}</span></h2>
    ${list}
    <h2>Add documents</h2>
    <div class="notice">Documents stay in the <span class="mono">data</span> folder on this computer. When you run a Groq or Claude model, their text is sent to that company to get an answer. Do not add anything you are not allowed to share with them.</div>
    <div class="grid two space">
      <form class="card" id="fileForm">
        <label for="files">Upload text files</label>
        <input type="file" id="files" multiple accept=".txt,.md,.text,text/plain">
        <p class="hint">Each file becomes one document. Plain text files only (.txt or .md).</p>
        <div class="row space"><button class="primary" type="submit">Add files</button></div>
      </form>
      <form class="card" id="pasteForm">
        <label for="pasted">Or paste text</label>
        <textarea id="pasted" style="min-height:120px" placeholder="First document&#10;---&#10;Second document"></textarea>
        <p class="hint">Put a line with only --- between documents.</p>
        <div class="row space"><button class="primary" type="submit">Add pasted text</button></div>
      </form>
    </div>`;

  const send = async (documents) => {
    try {
      if (!documents.length) throw new Error("There is nothing to add yet.");
      const result = await api(here("/documents"), { documents });
      view.flash = { text: `Added ${result.added} document${result.added === 1 ? "" : "s"}.` };
    } catch (error) { view.flash = { text: error.message, bad: true }; }
    refresh();
  };
  document.getElementById("fileForm").onsubmit = async (event) => {
    event.preventDefault();
    const files = [...document.getElementById("files").files];
    send(await Promise.all(files.map(async (file) => ({ name: file.name, text: await file.text() }))));
  };
  document.getElementById("pasteForm").onsubmit = (event) => {
    event.preventDefault();
    const parts = document.getElementById("pasted").value.split(/^\s*---\s*$/m).map((t) => t.trim()).filter(Boolean);
    send(parts.map((text) => ({ name: "", text })));
  };
}

// --- step 1: run -----------------------------------------------------------

async function watchJob(job) {
  view.job = job;
  while (view.job.status === "running") {
    if (currentPage() === "run") drawRun();
    await new Promise((resolve) => setTimeout(resolve, 1000));
    view.job = await api(`/api/jobs/${job.id}`);
  }
  view.flash = { text: (view.job.status === "stopped" ? "Run stopped. " : "") + view.job.message, bad: view.job.status === "stopped" };
  view.job = null;
  refresh();
}

function drawRun() {
  if (!state.documents.length) { page.innerHTML = needDocuments("Run the AI on every document"); return; }
  const versions = state.instructions;
  const busy = view.job !== null;
  const picked = document.querySelector('input[name="model"]:checked')?.value || state.models[0].id;
  const models = state.models.map((m) => `
    <label class="model">
      <input type="radio" name="model" value="${esc(m.id)}" ${m.id === picked ? "checked" : ""} ${busy ? "disabled" : ""}>
      <span><span class="mono">${esc(m.id)}</span><br><span class="muted">${KIND_TEXT[m.kind]}</span></span>
    </label>`).join("");
  const retries = state.runs.filter((r) => r.unanswered > 0).map((r) =>
    `<button data-retry="${esc(r.id)}" ${busy ? "disabled" : ""}>Retry ${r.unanswered} unanswered in ${esc(r.id)}</button>`).join("");
  const progress = busy ? `
    <div class="notice" role="status">Working: ${view.job.done} of ${view.job.total} documents.
      <div class="progress"><div style="width:${Math.round(100 * view.job.done / Math.max(view.job.total, 1))}%"></div></div>
    </div>` : "";

  page.innerHTML = `
    <h1>Run the AI on every document</h1>
    <p class="lead">The AI reads each document and pulls out the project's facts. Every run is saved, so you can compare it with later runs.</p>
    ${flashHtml()}${progress}
    <div class="grid two space">
      <div><label>AI model</label><div class="models">${models}</div></div>
      <div>
        <div class="card">
          <label for="version">Instructions</label>
          <select id="version" ${busy ? "disabled" : ""}>${versions.map((v) =>
            `<option value="${v.version}" ${v === versions[versions.length - 1] ? "selected" : ""}>version ${v.version}</option>`).join("")}</select>
          <p class="hint">Open step 4 to read or change them.</p>
          <div class="row space"><button class="primary" id="start" ${busy ? "disabled" : ""}>Run on ${state.documents.length} documents</button></div>
          <p class="hint">Groq's free plan allows only a few requests a minute and a limited number a day, so a Groq run on 50 documents takes about 5 minutes.</p>
        </div>
        ${retries ? `<div class="card space"><label>Documents with no answer</label><p class="hint">These failed for a reason such as a rate limit. Retrying fills them in.</p><div class="row space">${retries}</div></div>` : ""}
      </div>
    </div>`;

  document.getElementById("start").onclick = async () => {
    const model = document.querySelector('input[name="model"]:checked').value;
    const version = Number(document.getElementById("version").value);
    try { watchJob(await api(here("/runs"), { model, version })); }
    catch (error) { view.flash = { text: error.message, bad: true }; drawRun(); }
  };
  page.querySelectorAll("[data-retry]").forEach((button) => {
    button.onclick = async () => {
      try { watchJob(await api(here(`/runs/${button.dataset.retry}/retry`), {})); }
      catch (error) { view.flash = { text: error.message, bad: true }; drawRun(); }
    };
  });
}

// --- step 2: review --------------------------------------------------------

function reviewInput(field, start) {
  const value = start[field.key];
  const shown = Array.isArray(value) ? value.join(", ") : (value ?? "");
  const hint = { list: "separate names with commas", text: "leave empty if there is none", number: "a whole number, or empty" }[field.type];
  return `<div class="field"><label for="in-${esc(field.key)}">${esc(field.label)} <span class="muted" style="font-weight:400">· ${hint}</span></label>
    <input type="text" id="in-${esc(field.key)}" ${field.type === "number" ? 'inputmode="numeric"' : ""} value="${esc(shown)}"></div>`;
}

// Reads the review form. Returns {expected} or {problem}.
function readReview() {
  const expected = {};
  for (const field of fields()) {
    const raw = document.getElementById(`in-${field.key}`).value.trim();
    if (field.type === "list") expected[field.key] = raw.split(",").map((s) => s.trim()).filter(Boolean);
    else if (field.type === "text") expected[field.key] = raw || null;
    else if (!raw) expected[field.key] = null;
    else if (/^\d+$/.test(raw)) expected[field.key] = Number(raw);
    else return { problem: `${field.label} must be a whole number, or empty.` };
  }
  return { expected };
}

async function drawReview() {
  if (!state.documents.length) { page.innerHTML = needDocuments("Review the AI's answers"); return; }
  if (!state.runs.length) {
    page.innerHTML = `<h1>Review the AI's answers</h1><div class="notice">Run the AI first, in step 1.</div>`;
    return;
  }
  if (!state.runs.some((r) => r.id === view.reviewRun)) view.reviewRun = state.runs[state.runs.length - 1].id;
  const run = await api(here(`/runs/${view.reviewRun}`));
  const list = state.documents.filter((d) => !(view.onlyNew && state.tests[d.id]));
  if (!list.some((d) => d.id === view.reviewNote)) view.reviewNote = list.length ? list[0].id : null;
  const doc = state.documents.find((d) => d.id === view.reviewNote);

  const head = `
    <h1>Review the AI's answers</h1>
    <p class="lead">Read the document, check the answer, and fix anything wrong. What you save becomes a permanent test.</p>
    ${flashHtml()}
    <div class="row space">
      <div style="flex:1;min-width:260px"><label for="reviewRun">Answers from</label>
        <select id="reviewRun">${state.runs.slice().reverse().map((r) =>
          `<option value="${esc(r.id)}" ${r.id === view.reviewRun ? "selected" : ""}>${esc(runLabel(r))}</option>`).join("")}</select></div>
      <label style="margin:22px 0 0;font-weight:400"><input type="checkbox" id="onlyNew" ${view.onlyNew ? "checked" : ""}> Only documents not reviewed yet</label>
      ${state.has_answer_key ? '<button id="demo" style="margin-top:22px">Load 20 demo reviews</button>' : ""}
    </div>`;

  if (!doc) {
    page.innerHTML = head + `<div class="notice">Every document is reviewed. Open step 3 to see the results.</div>`;
  } else {
    const answer = run.answers[doc.id];
    const usable = answer && !answer.error;
    const start = state.tests[doc.id] ? state.tests[doc.id].expected : (usable ? answer : {});
    page.innerHTML = head + `
      <div class="review space">
        <div class="note-list" aria-label="Documents">${list.map((d) =>
          `<button data-note="${esc(d.id)}" aria-current="${d.id === doc.id}">${esc(d.id)}<span>${state.tests[d.id] ? "✓" : ""}</span></button>`).join("")}</div>
        <div>
          <div class="grid two">
            <div class="card"><div class="answer"><h3 style="margin-top:0">The document${doc.name ? " · " + esc(doc.name) : ""}</h3></div><pre class="note-text scroll">${esc(doc.text)}</pre></div>
            <div class="card">${answerBlock("The AI's answer", answer).replace("<h3>", '<h3 style="margin-top:0">')}</div>
          </div>
          <form class="card space" id="reviewForm">
            <h2 style="margin:0;font-size:18px">The right answer</h2>
            <div class="grid two">${fields().map((f) => reviewInput(f, start)).join("")}</div>
            <div class="field"><label for="in-note">What did the AI get wrong? (optional)</label><input type="text" id="in-note" value="${esc(state.tests[doc.id]?.note || "")}"></div>
            <div class="row space"><button class="primary" type="submit">Save as a test</button><span id="formError" role="alert" style="color:var(--bad)"></span></div>
          </form>
        </div>
      </div>`;

    page.querySelectorAll("[data-note]").forEach((b) => { b.onclick = () => { view.reviewNote = b.dataset.note; drawReview(); }; });
    document.getElementById("reviewForm").onsubmit = async (event) => {
      event.preventDefault();
      const read = readReview();
      if (read.problem) {
        // Say what is wrong without clearing what was typed.
        document.getElementById("formError").textContent = read.problem;
        return;
      }
      try {
        await api(here(`/tests/${doc.id}`), { expected: read.expected, note: document.getElementById("in-note").value, run_id: view.reviewRun });
        const position = list.findIndex((d) => d.id === doc.id);
        view.reviewNote = list[position + 1]?.id || null;
        view.flash = { text: `Saved ${doc.id} as a test.` };
      } catch (error) { view.flash = { text: error.message, bad: true }; }
      refresh();
    };
  }

  document.getElementById("reviewRun").onchange = (e) => { view.reviewRun = e.target.value; drawReview(); };
  document.getElementById("onlyNew").onchange = (e) => { view.onlyNew = e.target.checked; drawReview(); };
  const demo = document.getElementById("demo");
  if (demo) demo.onclick = async () => {
    const result = await api(here("/demo-reviews"), {});
    view.flash = { text: `Loaded ${result.added} demo reviews from the answer key.` };
    refresh();
  };
}

// --- step 3: results -------------------------------------------------------

async function drawResults() {
  const tests = Object.keys(state.tests).length;
  if (!state.runs.length || !tests) {
    page.innerHTML = `<h1>Results</h1><div class="notice">You need at least one run (step 1) and one reviewed document (step 2).</div>`;
    return;
  }
  const best = Math.max(...state.runs.map((r) => r.percent ?? -1));
  const rows = state.runs.map((r) => `
    <tr class="${r.percent === best ? "best" : ""}">
      <td class="mono">${esc(r.id)}</td><td class="mono">${esc(r.model.replace("groq/", ""))}</td>
      <td>version ${r.instructions_version}</td><td class="muted when">${esc(r.created)}</td>
      <td class="num">${r.passed} of ${r.total}</td><td class="num">${r.unanswered}</td><td class="num">${r.percent === null ? "" : r.percent + "%"}</td>
    </tr>`).join("");

  let compareHtml = `<div class="notice">Do a second run to compare two runs.</div>`;
  if (state.runs.length > 1) {
    const ids = state.runs.map((r) => r.id);
    if (!ids.includes(view.after)) view.after = ids[ids.length - 1];
    if (!ids.includes(view.before)) {
      // The fairest "before" is the previous run of the same model.
      const after = state.runs.find((r) => r.id === view.after);
      const same = state.runs.filter((r) => r.model === after.model && r.id < after.id);
      view.before = same.length ? same[same.length - 1].id : ids[Math.max(ids.indexOf(view.after) - 1, 0)];
    }
    const [before, after, change] = await Promise.all([
      api(here(`/runs/${view.before}`)), api(here(`/runs/${view.after}`)),
      api(here(`/compare?before=${view.before}&after=${view.after}`)),
    ]);
    const points = (after.percent ?? 0) - (before.percent ?? 0);
    const delta = points === 0 ? `<div class="delta">no change from ${esc(before.id)}</div>`
      : `<div class="delta ${points > 0 ? "up" : "down"}">${points > 0 ? "▲ +" : "▼ −"}${Math.abs(points)} points from ${esc(before.id)}</div>`;
    const options = (chosen) => state.runs.map((r) => `<option value="${esc(r.id)}" ${r.id === chosen ? "selected" : ""}>${esc(runLabel(r))}</option>`).join("");

    const group = (title, icon, key) => {
      if (!change[key].length) return "";
      return `<div class="group-title">${icon} ${title} <span class="muted">${change[key].length}</span></div>` + change[key].map((id) => {
        const doc = state.documents.find((d) => d.id === id);
        const wrongNow = after.wrong[id] || [];
        const chips = (key === "fixed" ? before.wrong[id] : wrongNow).map((f) => `<span class="chip">${esc(label(f))}</span>`).join(" ");
        const note = state.tests[id].note ? ` · ${esc(state.tests[id].note)}` : "";
        return `<details class="case"><summary><span class="mono">${esc(id)}</span>${chips}<span class="muted">${note}</span></summary>
          <div class="body"><div class="answer"><h3>The document</h3></div><pre class="note-text scroll">${esc(doc ? doc.text : "")}</pre>
          <div class="grid three">${answerBlock("Right answer", state.tests[id].expected)}${answerBlock(`Before (${before.id})`, before.answers[id], before.wrong[id])}${answerBlock(`After (${after.id})`, after.answers[id], wrongNow)}</div></div></details>`;
      }).join("");
    };

    compareHtml = `
      <div class="grid two space">
        <div><label for="before">Before</label><select id="before">${options(view.before)}</select></div>
        <div><label for="after">After</label><select id="after">${options(view.after)}</select></div>
      </div>
      <div class="grid four space">
        <div class="tile"><div class="label">Score after</div><div class="value">${after.percent}%</div>${delta}</div>
        <div class="tile"><div class="label"><span class="icon good">✓</span> Fixed</div><div class="value">${change.fixed.length}</div><div class="delta">wrong before, right now</div></div>
        <div class="tile"><div class="label"><span class="icon bad">✕</span> Newly broken</div><div class="value">${change.broke.length}</div><div class="delta">right before, wrong now</div></div>
        <div class="tile"><div class="label"><span class="icon bad">✕</span> Still wrong</div><div class="value">${change.still_wrong.length}</div><div class="delta">wrong in both runs</div></div>
      </div>
      ${group("Newly broken", '<span class="icon bad">✕</span>', "broke")}
      ${group("Still wrong", '<span class="icon bad">✕</span>', "still_wrong")}
      ${group("Fixed", '<span class="icon good">✓</span>', "fixed")}`;
  }

  page.innerHTML = `
    <h1>Results</h1>
    <p class="lead">Every run, graded on your ${tests} tests. A document counts as correct only when every fact matches.</p>
    ${flashHtml()}
    <div class="card space table-wrap"><table>
      <thead><tr><th>Run</th><th>Model</th><th>Instructions</th><th class="when">When</th><th class="num">Correct</th><th class="num">No answer</th><th class="num">Score</th></tr></thead>
      <tbody>${rows}</tbody></table></div>
    <div class="row space"><a class="button small" href="${here("/export")}" download>Download your ${tests} tests</a><span class="hint" style="margin:0">One file with every document and its approved answer. The tests are yours to keep.</span></div>
    <h2>Compare two runs</h2>${compareHtml}`;

  ["before", "after"].forEach((id) => {
    const select = document.getElementById(id);
    if (select) select.onchange = (e) => { view[id] = e.target.value; drawResults(); };
  });
}

// --- step 4: instructions --------------------------------------------------

function drawInstructions() {
  const versions = state.instructions;
  const latest = versions[versions.length - 1];
  page.innerHTML = `
    <h1>Instructions for the AI</h1>
    <p class="lead">This is what the AI is told before it reads a document. When Results shows a repeated mistake, add a rule here, save, and run again. Old versions are kept.</p>
    ${flashHtml()}
    <div class="card space">
      <label for="text">New version (starts from version ${latest.version})</label>
      <textarea id="text">${esc(latest.text)}</textarea>
      <p class="hint">These change what the Groq and Claude models do.${state.project.practice ? " The practice AI ignores them." : ""}</p>
      <div class="row space"><button class="primary" id="save">Save as version ${latest.version + 1}</button></div>
    </div>
    <h2>All versions</h2>
    ${versions.slice().reverse().map((v) => `<details class="case" ${v === latest ? "open" : ""}><summary><b>version ${v.version}</b><span class="muted">${esc(v.created)}</span></summary>
      <div class="body"><pre class="note-text" style="margin-top:12px">${esc(v.text)}</pre></div></details>`).join("")}`;

  document.getElementById("save").onclick = async () => {
    try {
      const saved = await api(here("/instructions"), { text: document.getElementById("text").value });
      view.flash = { text: `Saved version ${saved.version}.` };
    } catch (error) { view.flash = { text: error.message, bad: true }; }
    refresh();
  };
}

refresh().catch((error) => { page.innerHTML = `<div class="notice bad">Could not load: ${esc(error.message)}</div>`; });
