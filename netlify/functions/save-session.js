// Practice log stored in the GitHub repo as data/sessions.json, read and written through this function
// so every device (laptop, tablet, phone) sees the same log. The GitHub token never reaches the browser.
//
//   GET  /.netlify/functions/save-session           → the whole log (JSON array)
//   POST { action: "save",         session }         → add or replace one entry (a session or a song run)
//   POST { action: "save_many",    sessions: [...] } → add or replace several entries in one commit
//   POST { action: "delete",       id }              → remove one entry
//   POST { action: "update_goals", goals }           → goals, stored as the entry with id "__goals__"
//
// Environment variables (Netlify → Site configuration → Environment variables):
//   GITHUB_TOKEN  fine-grained token with "Contents: Read and write" on the repo
//   GITHUB_REPO   e.g. "yasseralizadeh/GuitarTracker"
//   GITHUB_BRANCH optional, default "main"

const FILE_PATH = "data/sessions.json";
const JSON_HEADERS = { "Content-Type": "application/json", "Cache-Control": "no-store", "Access-Control-Allow-Origin": "*" };
const reply = (statusCode, obj) => ({ statusCode, headers: JSON_HEADERS, body: JSON.stringify(obj) });

exports.handler = async (event) => {
  const TOKEN = process.env.GITHUB_TOKEN;
  const REPO = process.env.GITHUB_REPO;
  const BRANCH = process.env.GITHUB_BRANCH || "main";
  if (event.httpMethod === "OPTIONS") {
    return { statusCode: 204, headers: { ...JSON_HEADERS, "Access-Control-Allow-Methods": "GET, POST", "Access-Control-Allow-Headers": "Content-Type" }, body: "" };
  }
  if (!TOKEN || !REPO) return reply(500, { error: "Netlify is missing GITHUB_TOKEN or GITHUB_REPO" });

  const api = `https://api.github.com/repos/${REPO}/contents/${FILE_PATH}`;
  const gh = {
    Authorization: `Bearer ${TOKEN}`,
    Accept: "application/vnd.github+json",
    "Content-Type": "application/json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "guitar-practice-tracker",
  };

  async function readLog() {
    const res = await fetch(`${api}?ref=${encodeURIComponent(BRANCH)}`, { headers: gh });
    if (res.status === 404) return { sha: undefined, list: [] };
    if (!res.ok) throw new Error(`GitHub read failed (${res.status}): ${(await res.text()).slice(0, 200)}`);
    const data = await res.json();
    let text;
    if (data.content) text = Buffer.from(data.content, "base64").toString("utf8");
    else {                                   // files over 1 MB come back without content: fetch the raw blob
      const raw = await fetch(data.git_url, { headers: { ...gh, Accept: "application/vnd.github.raw" } });
      text = await raw.text();
    }
    let list = [];
    try { list = JSON.parse(text || "[]"); } catch { list = []; }
    return { sha: data.sha, list: Array.isArray(list) ? list : [] };
  }

  if (event.httpMethod === "GET") {
    try { return reply(200, (await readLog()).list); }
    catch (e) { return reply(502, { error: e.message }); }
  }
  if (event.httpMethod !== "POST") return reply(405, { error: "Method not allowed" });

  let body;
  try { body = JSON.parse(event.body || "{}"); } catch { return reply(400, { error: "Invalid JSON" }); }

  const apply = (list) => {
    const upsert = (e) => { list = list.filter((s) => s.id !== e.id); list.push(e); };
    if (body.action === "save") {
      if (!body.session || !body.session.id || !body.session.date) throw Object.assign(new Error("Invalid entry"), { code: 400 });
      upsert(body.session);
    } else if (body.action === "save_many") {
      const items = Array.isArray(body.sessions) ? body.sessions.filter((e) => e && e.id && e.date) : [];
      if (!items.length) throw Object.assign(new Error("Nothing to save"), { code: 400 });
      items.forEach(upsert);
    } else if (body.action === "delete") {
      list = list.filter((s) => s.id !== body.id);
    } else if (body.action === "update_goals") {
      upsert({ id: "__goals__", ...body.goals });
    } else throw Object.assign(new Error("Unknown action"), { code: 400 });
    return list;
  };

  // Two devices (or a session and a song run) can save at the same moment; GitHub then rejects the
  // stale write with 409, so re-read and try again.
  for (let attempt = 0; attempt < 4; attempt++) {
    let cur;
    try { cur = await readLog(); } catch (e) { return reply(502, { error: e.message }); }
    let next;
    try { next = apply(cur.list.slice()); } catch (e) { return reply(e.code || 400, { error: e.message }); }
    const put = await fetch(api, {
      method: "PUT",
      headers: gh,
      body: JSON.stringify({
        // no "[skip netlify]": netlify.toml's ignore rule skips data-only commits instead (a skip tag on the newest
        // commit could swallow an app update pushed seconds before it)
        message: `practice log: ${body.action}`,
        content: Buffer.from(JSON.stringify(next, null, 2)).toString("base64"),
        branch: BRANCH,
        ...(cur.sha ? { sha: cur.sha } : {}),
      }),
    });
    if (put.ok) return reply(200, { ok: true, count: next.length });
    if (put.status === 409 || put.status === 422) { await new Promise((r) => setTimeout(r, 250 + attempt * 400)); continue; }
    return reply(502, { error: `GitHub write failed (${put.status}): ${(await put.text()).slice(0, 200)}` });
  }
  return reply(503, { error: "GitHub was busy; try again" });
};
