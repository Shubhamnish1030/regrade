// Regrade: the page logic. Plain JavaScript, no libraries.
// It asks the server for data (/api/...), then draws one of four steps.

const STEPS = [
  { id: "run", name: "Run the AI" },
  { id: "review", name: "Review answers" },
  { id: "results", name: "Results" },
  { id: "instructions", name: "Instructions" },
];

const KIND_TEXT = {
  practice: "Simple hand-written rules, not a real model. Free, and it ignores the instructions.",
  groq: "A real open model on Groq's servers. Uses your Groq key and its limits.",
  claude: "A real Claude model. Billed to your Claude Console account.",
};

let state = null;          // everything from /api/state
const view = { reviewRun: null, reviewNote: null, onlyNew: true, before: null, after: null, job: null, flash: null };

const page = document.getElementById("page");

// --- small helpers ---------------------------------------------------------

// Text from notes and models is always escaped before it goes into the page.
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function api(path, body) {
  const response = await fetch(path, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "The server did not accept that.");
  return data;
}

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
  const facts = state.fields.map((field) => {
    const bad = wrong.includes(field);
    return `<div class="fact ${bad ? "wrong" : ""}"><div class="name">${esc(state.labels[field])}${bad ? ' · <span class="icon bad">✕</span> wrong' : ""}</div>${showValue(answer[field])}</div>`;
  }).join("");
  return `<div class="answer"><h3>${esc(title)}</h3>${facts}</div>`;
}

function flashHtml() {
  if (!view.flash) return "";
  const html = `<div class="notice ${view.flash.bad ? "bad" : ""}" role="status">${esc(view.flash.text)}</div>`;
  view.flash = null;
  return html;
}

// --- frame -----------------------------------------------------------------

function currentStep() {
  const id = location.hash.replace("#", "");
  if (STEPS.some((s) => s.id === id)) return id;
  return state.runs.length ? "results" : "run";
}

function drawFrame(step) {
  document.getElementById("nav").innerHTML = STEPS.map((s, i) =>
    `<a href="#${s.id}" ${s.id === step ? 'aria-current="page"' : ""}><span class="num">${i + 1}</span>${s.name}</a>`).join("");
  document.getElementById("counts").innerHTML =
    `<b>${state.documents.length}</b> notes · <b>${Object.keys(state.tests).length}</b> tests · <b>${state.runs.length}</b> runs`;
}

async function refresh() {
  state = await api("/api/state");
  // Pin the step in the address, so the page does not jump when data changes.
  if (!STEPS.some((s) => "#" + s.id === location.hash)) history.replaceState(null, "", "#" + currentStep());
  const step = currentStep();
  drawFrame(step);
  await { run: drawRun, review: drawReview, results: drawResults, instructions: drawInstructions }[step]();
}

window.addEventListener("hashchange", refresh);

// --- step 1: run -----------------------------------------------------------

async function watchJob(job) {
  view.job = job;
  while (view.job.status === "running") {
    if (currentStep() === "run") drawRun();
    await new Promise((resolve) => setTimeout(resolve, 1000));
    view.job = await api(`/api/jobs/${job.id}`);
  }
  view.flash = { text: (view.job.status === "stopped" ? "Run stopped. " : "") + view.job.message, bad: view.job.status === "stopped" };
  view.job = null;
  refresh();
}

function drawRun() {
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
    <div class="notice" role="status">Working: ${view.job.done} of ${view.job.total} notes.
      <div class="progress"><div style="width:${Math.round(100 * view.job.done / Math.max(view.job.total, 1))}%"></div></div>
    </div>` : "";

  page.innerHTML = `
    <h1>Run the AI on every note</h1>
    <p class="lead">The AI reads each note and pulls out four facts. Every run is saved, so you can compare it with later runs.</p>
    ${flashHtml()}${progress}
    <div class="grid two space">
      <div><label>AI model</label><div class="models">${models}</div></div>
      <div>
        <div class="card">
          <label for="version">Instructions</label>
          <select id="version" ${busy ? "disabled" : ""}>${versions.map((v) =>
            `<option value="${v.version}" ${v === versions[versions.length - 1] ? "selected" : ""}>version ${v.version}</option>`).join("")}</select>
          <p class="hint">Open step 4 to read or change them.</p>
          <div class="row space"><button class="primary" id="start" ${busy ? "disabled" : ""}>Run on ${state.documents.length} notes</button></div>
          <p class="hint">Groq's free plan allows only a few requests a minute, so a Groq run takes about 5 minutes.</p>
        </div>
        ${retries ? `<div class="card space"><label>Notes with no answer</label><p class="hint">These failed for a reason such as a rate limit. Retrying fills them in.</p><div class="row space">${retries}</div></div>` : ""}
      </div>
    </div>`;

  document.getElementById("start").onclick = async () => {
    const model = document.querySelector('input[name="model"]:checked').value;
    const version = Number(document.getElementById("version").value);
    try { watchJob(await api("/api/runs", { model, version })); }
    catch (error) { view.flash = { text: error.message, bad: true }; drawRun(); }
  };
  page.querySelectorAll("[data-retry]").forEach((button) => {
    button.onclick = async () => {
      try { watchJob(await api(`/api/runs/${button.dataset.retry}/retry`, {})); }
      catch (error) { view.flash = { text: error.message, bad: true }; drawRun(); }
    };
  });
}

// --- step 2: review --------------------------------------------------------

async function drawReview() {
  if (!state.runs.length) {
    page.innerHTML = `<h1>Review the AI's answers</h1><div class="notice">Run the AI first, in step 1.</div>`;
    return;
  }
  if (!state.runs.some((r) => r.id === view.reviewRun)) view.reviewRun = state.runs[state.runs.length - 1].id;
  const run = await api(`/api/runs/${view.reviewRun}`);
  const list = state.documents.filter((d) => !(view.onlyNew && state.tests[d.id]));
  if (!list.some((d) => d.id === view.reviewNote)) view.reviewNote = list.length ? list[0].id : null;
  const doc = state.documents.find((d) => d.id === view.reviewNote);

  const head = `
    <h1>Review the AI's answers</h1>
    <p class="lead">Read the note, check the answer, and fix anything wrong. What you save becomes a permanent test.</p>
    ${flashHtml()}
    <div class="row space">
      <div style="flex:1;min-width:260px"><label for="reviewRun">Answers from</label>
        <select id="reviewRun">${state.runs.slice().reverse().map((r) =>
          `<option value="${esc(r.id)}" ${r.id === view.reviewRun ? "selected" : ""}>${esc(runLabel(r))}</option>`).join("")}</select></div>
      <label style="margin:22px 0 0;font-weight:400"><input type="checkbox" id="onlyNew" ${view.onlyNew ? "checked" : ""}> Only notes not reviewed yet</label>
      <button id="demo" style="margin-top:22px">Load 20 demo reviews</button>
    </div>`;

  if (!doc) {
    page.innerHTML = head + `<div class="notice">Every note is reviewed. Open step 3 to see the results.</div>`;
  } else {
    const answer = run.answers[doc.id];
    const usable = answer && !answer.error;
    const start = state.tests[doc.id] ? state.tests[doc.id].expected : (usable ? answer : {});
    const text = (field) => esc((start[field] || []).join(", "));
    page.innerHTML = head + `
      <div class="review space">
        <div class="note-list" aria-label="Notes">${list.map((d) =>
          `<button data-note="${esc(d.id)}" aria-current="${d.id === doc.id}">${esc(d.id)}<span>${state.tests[d.id] ? "✓" : ""}</span></button>`).join("")}</div>
        <div>
          <div class="grid two">
            <div class="card"><div class="answer"><h3 style="margin-top:0">The note</h3></div><pre class="note-text">${esc(doc.text)}</pre></div>
            <div class="card">${answerBlock("The AI's answer", answer).replace("<h3>", '<h3 style="margin-top:0">')}</div>
          </div>
          <form class="card space" id="reviewForm">
            <h2 style="margin:0;font-size:18px">The right answer</h2>
            <p class="hint">Separate names with commas. Leave follow-up empty if there is none.</p>
            <div class="grid two">
              <div class="field"><label for="f1">${esc(state.labels.current_medications)}</label><input type="text" id="f1" value="${text("current_medications")}"></div>
              <div class="field"><label for="f2">${esc(state.labels.stopped_medications)}</label><input type="text" id="f2" value="${text("stopped_medications")}"></div>
              <div class="field"><label for="f3">${esc(state.labels.allergies)}</label><input type="text" id="f3" value="${text("allergies")}"></div>
              <div class="field"><label for="f4">${esc(state.labels.follow_up_days)}</label><input type="text" id="f4" inputmode="numeric" value="${esc(start.follow_up_days ?? "")}"></div>
            </div>
            <div class="field"><label for="f5">What did the AI get wrong? (optional)</label><input type="text" id="f5" value="${esc(state.tests[doc.id]?.note || "")}"></div>
            <div class="row space"><button class="primary" type="submit">Save as a test</button><span id="formError" role="alert" style="color:var(--bad)"></span></div>
          </form>
        </div>
      </div>`;

    page.querySelectorAll("[data-note]").forEach((b) => { b.onclick = () => { view.reviewNote = b.dataset.note; drawReview(); }; });
    document.getElementById("reviewForm").onsubmit = async (event) => {
      event.preventDefault();
      const names = (id) => document.getElementById(id).value.split(",").map((s) => s.trim()).filter(Boolean);
      const days = document.getElementById("f4").value.trim();
      if (days && !/^\d+$/.test(days)) {
        // Say what is wrong without clearing what was typed.
        document.getElementById("formError").textContent = "Follow-up must be a whole number of days, or empty.";
        return;
      }
      try {
        await api(`/api/tests/${doc.id}`, {
          expected: { current_medications: names("f1"), stopped_medications: names("f2"), allergies: names("f3"), follow_up_days: days ? Number(days) : null },
          note: document.getElementById("f5").value, run_id: view.reviewRun,
        });
        const position = list.findIndex((d) => d.id === doc.id);
        view.reviewNote = list[position + 1]?.id || null;
        view.flash = { text: `Saved ${doc.id} as a test.` };
      } catch (error) { view.flash = { text: error.message, bad: true }; }
      refresh();
    };
  }

  document.getElementById("reviewRun").onchange = (e) => { view.reviewRun = e.target.value; drawReview(); };
  document.getElementById("onlyNew").onchange = (e) => { view.onlyNew = e.target.checked; drawReview(); };
  document.getElementById("demo").onclick = async () => {
    const result = await api("/api/demo-reviews", {});
    view.flash = { text: `Loaded ${result.added} demo reviews from the answer key.` };
    refresh();
  };
}

// --- step 3: results -------------------------------------------------------

async function drawResults() {
  const tests = Object.keys(state.tests).length;
  if (!state.runs.length || !tests) {
    page.innerHTML = `<h1>Results</h1><div class="notice">You need at least one run (step 1) and one reviewed note (step 2).</div>`;
    return;
  }
  const best = Math.max(...state.runs.map((r) => r.percent ?? -1));
  const rows = state.runs.map((r) => `
    <tr class="${r.percent === best ? "best" : ""}">
      <td class="mono">${esc(r.id)}</td><td class="mono">${esc(r.model.replace("groq/", ""))}</td>
      <td>version ${r.instructions_version}</td><td class="muted when">${esc(r.created)}</td>
      <td class="num">${r.passed} of ${r.total}</td><td class="num">${r.unanswered}</td><td class="num">${r.percent}%</td>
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
      api(`/api/runs/${view.before}`), api(`/api/runs/${view.after}`),
      api(`/api/compare?before=${view.before}&after=${view.after}`),
    ]);
    const points = after.percent - before.percent;
    const delta = points === 0 ? `<div class="delta">no change from ${esc(before.id)}</div>`
      : `<div class="delta ${points > 0 ? "up" : "down"}">${points > 0 ? "▲ +" : "▼ −"}${Math.abs(points)} points from ${esc(before.id)}</div>`;
    const options = (chosen) => state.runs.map((r) => `<option value="${esc(r.id)}" ${r.id === chosen ? "selected" : ""}>${esc(runLabel(r))}</option>`).join("");

    const group = (title, icon, key) => {
      if (!change[key].length) return "";
      return `<div class="group-title">${icon} ${title} <span class="muted">${change[key].length}</span></div>` + change[key].map((id) => {
        const doc = state.documents.find((d) => d.id === id);
        const wrongNow = after.wrong[id] || [];
        const chips = (key === "fixed" ? before.wrong[id] : wrongNow).map((f) => `<span class="chip">${esc(state.labels[f])}</span>`).join(" ");
        const note = state.tests[id].note ? ` · ${esc(state.tests[id].note)}` : "";
        return `<details class="case"><summary><span class="mono">${esc(id)}</span>${chips}<span class="muted">${note}</span></summary>
          <div class="body"><div class="answer"><h3>The note</h3></div><pre class="note-text">${esc(doc.text)}</pre>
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
    <p class="lead">Every run, graded on your ${tests} tests. A note counts as correct only when all four facts match.</p>
    ${flashHtml()}
    <div class="card space table-wrap"><table>
      <thead><tr><th>Run</th><th>Model</th><th>Instructions</th><th class="when">When</th><th class="num">Correct</th><th class="num">No answer</th><th class="num">Score</th></tr></thead>
      <tbody>${rows}</tbody></table></div>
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
    <p class="lead">This is what the AI is told before it reads a note. When Results shows a repeated mistake, add a rule here, save, and run again. Old versions are kept.</p>
    ${flashHtml()}
    <div class="card space">
      <label for="text">New version (starts from version ${latest.version})</label>
      <textarea id="text">${esc(latest.text)}</textarea>
      <p class="hint">The practice AI ignores these. They change what the Groq and Claude models do.</p>
      <div class="row space"><button class="primary" id="save">Save as version ${latest.version + 1}</button></div>
    </div>
    <h2>All versions</h2>
    ${versions.slice().reverse().map((v) => `<details class="case" ${v === latest ? "open" : ""}><summary><b>version ${v.version}</b><span class="muted">${esc(v.created)}</span></summary>
      <div class="body"><pre class="note-text" style="margin-top:12px">${esc(v.text)}</pre></div></details>`).join("")}`;

  document.getElementById("save").onclick = async () => {
    try {
      const saved = await api("/api/instructions", { text: document.getElementById("text").value });
      view.flash = { text: `Saved version ${saved.version}.` };
    } catch (error) { view.flash = { text: error.message, bad: true }; }
    refresh();
  };
}

refresh().catch((error) => { page.innerHTML = `<div class="notice bad">Could not load: ${esc(error.message)}</div>`; });
