// App.store: games, bars and people, with every change applied on this phone
// first and sent to the server through the outbox (Core.outbox).
//
// A game on screen is three layers:
//   base      the last copy the server gave us
//   pending   this phone's changes still waiting in the outbox
//   drafts    score taps from the last half second, not yet queued
// applyOp() below is the client's copy of the rules in app/games.py, and
// standings() of app/scoring.py. Keep them in step with the server.
//
// Events (Core.on):
//   game:local {id}    what this phone knows changed: redraw from memory
//   game:remote {id?}  the server has something newer: fetch again
//   games:changed      the list of games may have changed
//   bars:changed       the bar directory may have changed
(() => {
  const OPS_PATH = /^\/api\/games\/([0-9a-f-]{36})\/ops$/;
  const BAR_PATH = /^\/api\/bars\/([0-9a-f-]{36})$/;
  const DRAFT_MS = 550;

  // The owner's house rules, from the paper scorecards. New games start with these.
  const HOUSE_RULES = [
    { label: "Get ID taken", strokes: 10 },
    { label: "Home before 10pm", strokes: 5 },
    { label: "Skip a hole", strokes: 4 },
    { label: "Throw up", strokes: 3 },
  ];
  // From "Pub Golf: the reddit guide". Offered in Setup, not added by default.
  const GUIDE_RULES = [
    { label: "Spill a drink", strokes: 3 },
    { label: "Bathroom on a water hazard", strokes: 2 },
    { label: "Failed bunker", strokes: 2 },
    { label: "Out of bounds", strokes: 3 },
    { label: "Over the time limit", strokes: 2 },
    { label: "Didn't finish the hole", strokes: 3 },
    { label: "Not drinking in a hole", strokes: 4 },
    { label: "Refused a drink or kicked out", strokes: 5 },
    { label: "Not drinking with your partner", strokes: 3 },
    { label: "Arguing with the caddie", strokes: 5 },
    { label: "Cheating", strokes: 10 },
    { label: "Fighting", strokes: 20 },
  ];
  const WATER_RULE = GUIDE_RULES[1];
  const BUNKER_RULE = GUIDE_RULES[2];

  // The guide's drinks list: the stronger or bigger the drink, the higher the par.
  const DRINKS = [
    { group: "Beer, ale & cider", drinks: [
      { label: "Pint (2–4%)", par: 2 }, { label: "Pint (4–6%)", par: 3 },
      { label: "Pint (6–8%)", par: 4 }, { label: "Pint (8%+)", par: 5 },
      { label: "Half pint (2–4%)", par: 1 }, { label: "Half pint (4–6%)", par: 2 }, { label: "Half pint (6%+)", par: 3 },
      { label: "Bottle (2–4%)", par: 1 }, { label: "Bottle (4–6%)", par: 2 }, { label: "Bottle (6%+)", par: 3 },
    ] },
    { group: "Shots & mixers", drinks: [
      { label: "Single shot", par: 1 }, { label: "Double shot", par: 2 }, { label: "Triple shot", par: 3 },
      { label: "Single & mixer", par: 1 }, { label: "Double & mixer", par: 2 }, { label: "Triple & mixer", par: 3 },
    ] },
    { group: "Wine & spritzers", drinks: [
      { label: "Wine, 125 ml", par: 1 }, { label: "Wine, 175 ml", par: 2 }, { label: "Wine, 250 ml", par: 3 },
      { label: "Spritzer, 125 ml", par: 1 }, { label: "Spritzer, 175 ml", par: 2 }, { label: "Spritzer, 250 ml", par: 3 },
    ] },
    { group: "Par fives", drinks: [
      { label: "Pint + double shot", par: 5 }, { label: "Pint + two single shots", par: 5 },
      { label: "Pint + wine (175 ml)", par: 5 }, { label: "Bottle (6%+) + wine + shot", par: 5 },
    ] },
  ];

  const now = () => Math.floor(Date.now() / 1000);
  const clone = (value) => JSON.parse(JSON.stringify(value));
  const me = () => {
    const user = Core.session.user;
    return user ? (user.display_name || user.username) : null;
  };

  // --- what we remember -----------------------------------------------------------
  const docs = new Map();      // game id -> { doc, offline }
  const drafts = new Map();    // "game|player|hole" -> { gameId, op, label, timer }
  let barList = null;          // last /api/bars answer (server copy)
  let barsOffline = false;
  let peopleData = null;       // last /api/crew/people answer
  let barIndex = new Map();    // bar id -> bar, including this phone's unsent changes
  let userIndex = new Map();   // user id -> user

  function forget() {
    docs.clear();
    // Drafts of the user who just left stay in localStorage: they are sent if
    // that user signs in again on this phone.
    for (const draft of drafts.values()) clearTimeout(draft.timer);
    drafts.clear();
    barList = null;
    peopleData = null;
    barIndex = new Map();
    userIndex = new Map();
  }

  // --- the rules, client side -----------------------------------------------------
  // The thing an op changes: the same answer as fence_key() in app/games.py.
  function fenceKey(gameId, op) {
    const kind = op.type;
    if (kind.startsWith("game.")) return `game:${gameId}`;
    if (kind === "holes.order") return `holes:${gameId}`;
    if (kind === "hole.put") return `hole:${op.hole.id}`;
    if (kind === "hole.tab") return `tab:${op.hole_id}`;
    if (kind === "player.put") return `player:${op.player.id}`;
    if (kind === "rule.put") return `rule:${op.rule.id}`;
    if (kind === "score.set") return `score:${op.player_id}:${op.hole_id}`;
    return `${kind.split(".")[0]}:${op.id}`;
  }

  function holeFrom(input, position, before) {
    const barId = input.bar_id || null;
    const bar = barId ? barIndex.get(barId) : null;
    const same = before && before.bar_id === barId ? before : null;
    return {
      id: input.id, position, bar_id: barId, bar_name: input.bar_name || "", drink: input.drink || "",
      par: input.par === undefined ? 3 : input.par, water: !!input.water, bunker: !!input.bunker, note: input.note || "",
      lat: bar ? bar.lat : (same ? same.lat : null),
      lng: bar ? bar.lng : (same ? same.lng : null),
      address: bar ? bar.address : (same ? same.address : null),
      // Editing a hole leaves its tab alone.
      tab_cents: before && typeof before.tab_cents === "number" ? before.tab_cents : null,
      tab_paid_by: before ? before.tab_paid_by || null : null,
      tab_payer: before ? before.tab_payer || null : null,
    };
  }

  function playerFrom(input, position) {
    const user = input.user_id ? userIndex.get(input.user_id) : null;
    return { id: input.id, name: input.name, user_id: input.user_id || null, position,
      username: user ? user.username : null, display_name: user ? user.display_name : null };
  }

  const nextPosition = (rows) => rows.reduce((max, row) => Math.max(max, row.position || 0), 0) + 1;

  // Apply one op to a game document (or to null, for game.create). Changes doc
  // in place and returns it. An op the server would refuse or ignore does nothing.
  function applyOp(doc, op, gameId) {
    const at = now();
    if (op.type === "game.create") {
      if (doc) return doc;
      return {
        id: gameId, title: op.title, status: "planned", play_date: op.play_date || "", notes: op.notes || "",
        forfeit: op.forfeit || "", caddie: op.caddie || "", rev: 0, started_at: null, finished_at: null,
        created_at: at, updated_at: at, created_by: me(),
        holes: (op.holes || []).map((hole, i) => holeFrom(hole, i + 1)),
        players: (op.players || []).map((player, i) => playerFrom(player, i + 1)),
        rules: (op.rules || []).map((rule, i) => ({ id: rule.id, label: rule.label, strokes: rule.strokes, position: i + 1 })),
        scores: [], penalties: [],
      };
    }
    if (!doc || doc.deleted) return doc;
    const hasHole = (id) => doc.holes.some((h) => h.id === id);
    const hasPlayer = (id) => doc.players.some((p) => p.id === id);
    switch (op.type) {
      case "game.update":
        for (const key of ["title", "play_date", "notes", "forfeit", "caddie"]) {
          if (op[key] !== null && op[key] !== undefined) doc[key] = op[key];
        }
        break;
      case "game.status":
        if (op.status === doc.status) break;
        if (op.status === "live") { doc.started_at = doc.started_at || at; doc.finished_at = null; }
        else if (op.status === "finished") { doc.started_at = doc.started_at || at; doc.finished_at = at; }
        else { doc.started_at = null; doc.finished_at = null; }
        doc.status = op.status;
        break;
      case "game.delete":
        doc.deleted = true;
        break;
      case "hole.put": {
        const index = doc.holes.findIndex((h) => h.id === op.hole.id);
        if (index === -1) doc.holes.push(holeFrom(op.hole, nextPosition(doc.holes)));
        else doc.holes[index] = holeFrom(op.hole, doc.holes[index].position, doc.holes[index]);
        break;
      }
      case "hole.delete":
        doc.holes = doc.holes.filter((h) => h.id !== op.id);
        doc.scores = doc.scores.filter((s) => s.hole_id !== op.id);
        break;
      case "hole.tab": {
        // A field left out keeps its value; null clears it.
        const hole = doc.holes.find((h) => h.id === op.hole_id);
        if (!hole) break;
        const payer = op.paid_by ? doc.players.find((p) => p.id === op.paid_by) : null;
        if (op.paid_by && !payer && op.paid_by !== hole.tab_paid_by) break;    // the server refuses a removed player
        if (op.cents !== undefined) hole.tab_cents = op.cents;
        if (op.paid_by !== undefined) {
          hole.tab_paid_by = op.paid_by;
          hole.tab_payer = op.paid_by ? (payer ? payer.name : hole.tab_payer || null) : null;
        }
        break;
      }
      case "holes.order": {
        const known = new Set(doc.holes.map((h) => h.id));
        const wanted = [...new Set(op.ids.filter((id) => known.has(id)))];
        const named = new Set(wanted);
        const order = wanted.concat(doc.holes.map((h) => h.id).filter((id) => !named.has(id)));
        const byId = new Map(doc.holes.map((h) => [h.id, h]));
        doc.holes = order.map((id, i) => ({ ...byId.get(id), position: i + 1 }));
        break;
      }
      case "player.put": {
        const index = doc.players.findIndex((p) => p.id === op.player.id);
        if (index === -1) doc.players.push(playerFrom(op.player, nextPosition(doc.players)));
        else doc.players[index] = playerFrom(op.player, doc.players[index].position);
        break;
      }
      case "player.delete":
        doc.players = doc.players.filter((p) => p.id !== op.id);
        doc.scores = doc.scores.filter((s) => s.player_id !== op.id);
        doc.penalties = doc.penalties.filter((p) => p.player_id !== op.id);
        break;
      case "rule.put": {
        const rule = doc.rules.find((r) => r.id === op.rule.id);
        if (rule) { rule.label = op.rule.label; rule.strokes = op.rule.strokes; }
        else doc.rules.push({ id: op.rule.id, label: op.rule.label, strokes: op.rule.strokes, position: nextPosition(doc.rules) });
        break;
      }
      case "rule.delete":
        doc.rules = doc.rules.filter((r) => r.id !== op.id);
        break;
      case "score.set": {
        if (!hasPlayer(op.player_id) || !hasHole(op.hole_id)) break;
        let cell = doc.scores.find((s) => s.player_id === op.player_id && s.hole_id === op.hole_id);
        if (!cell) {
          cell = { player_id: op.player_id, hole_id: op.hole_id, strokes: null, note: "", updated_at: at };
          doc.scores.push(cell);
        }
        if (op.strokes !== undefined) cell.strokes = op.strokes;      // left out: a note on its own
        if (op.note !== null && op.note !== undefined) cell.note = op.note;
        cell.updated_at = at;
        if (cell.strokes === null && !cell.note) doc.scores = doc.scores.filter((s) => s !== cell);
        break;
      }
      case "penalty.add":
        if (!hasPlayer(op.player_id) || (op.hole_id && !hasHole(op.hole_id))) break;
        if (doc.penalties.some((p) => p.id === op.id)) break;
        doc.penalties.push({ id: op.id, player_id: op.player_id, hole_id: op.hole_id || null, label: op.label,
          strokes: op.strokes, note: op.note || "", created_at: at, by: me() });
        break;
      case "penalty.delete":
        doc.penalties = doc.penalties.filter((p) => p.id !== op.id);
        break;
      default:
        break;
    }
    doc.updated_at = at;
    return doc;
  }

  // The leaderboard: the same sums and order as app/scoring.py.
  function standings(doc) {
    const par = new Map(doc.holes.map((h) => [h.id, h.par]));
    const rows = new Map(doc.players.map((p) => [p.id,
      { player_id: p.id, name: p.name, strokes: 0, penalties: 0, to_par: 0, total: 0, played: 0 }]));
    for (const s of doc.scores) {
      const row = rows.get(s.player_id);
      if (!row || s.strokes === null || s.strokes === undefined || !par.has(s.hole_id)) continue;
      row.strokes += s.strokes;
      row.to_par += s.strokes - par.get(s.hole_id);
      row.played += 1;
    }
    for (const pen of doc.penalties) {
      const row = rows.get(pen.player_id);
      if (!row || (pen.hole_id !== null && !par.has(pen.hole_id))) continue;
      row.penalties += pen.strokes;
      row.to_par += pen.strokes;
    }
    const ordered = [...rows.values()];
    for (const row of ordered) {
      row.total = row.strokes + row.penalties;
      row.started = row.played > 0 || row.penalties !== 0;
    }
    const lower = (s) => s.toLowerCase();
    ordered.sort((a, b) => (a.started === b.started ? 0 : a.started ? -1 : 1) || a.to_par - b.to_par
      || b.played - a.played || (lower(a.name) < lower(b.name) ? -1 : lower(a.name) > lower(b.name) ? 1 : 0));
    let rank = 0;
    ordered.forEach((row, index) => {
      if (!row.started) { row.rank = null; return; }
      if (index === 0 || ordered[index - 1].to_par !== row.to_par) rank = index + 1;
      row.rank = rank;
    });
    // "T2" when a rank is shared.
    const counts = new Map();
    for (const row of ordered) if (row.rank) counts.set(row.rank, (counts.get(row.rank) || 0) + 1);
    for (const row of ordered) row.tied = !!row.rank && counts.get(row.rank) > 1;
    return ordered;
  }

  // What the games list shows for one game: the same shape as _summary() in app/games.py.
  function summaryOf(doc) {
    const table = standings(doc);
    const started = table.filter((r) => r.started);
    const pick = (r) => ({ name: r.name, to_par: r.to_par, total: r.total });
    const played = new Set(doc.scores.filter((s) => s.strokes !== null).map((s) => s.hole_id));
    return {
      id: doc.id, title: doc.title, status: doc.status, play_date: doc.play_date, rev: doc.rev,
      started_at: doc.started_at, finished_at: doc.finished_at, created_at: doc.created_at,
      updated_at: doc.updated_at, created_by: doc.created_by,
      hole_count: doc.holes.length, player_count: doc.players.length, holes_played: played.size,
      bars: doc.holes.map((h) => h.bar_name).filter(Boolean).slice(0, 3),
      leader: started.length ? pick(started[0]) : null,
      last: started.length > 1 ? pick(started[started.length - 1]) : null,
    };
  }

  // --- reading a game ---------------------------------------------------------------
  const scoreOf = (doc, playerId, holeId) =>
    doc.scores.find((s) => s.player_id === playerId && s.hole_id === holeId) || null;

  // A player's penalties: on one hole (holeId), on the round (null), or all (undefined).
  function penaltiesOf(doc, playerId, holeId) {
    const holes = new Set(doc.holes.map((h) => h.id));
    return doc.penalties.filter((p) => p.player_id === playerId
      && (holeId === undefined ? (p.hole_id === null || holes.has(p.hole_id)) : p.hole_id === holeId));
  }

  const holeDone = (doc, hole) => doc.players.length > 0 && doc.players.every((p) => {
    const cell = scoreOf(doc, p.id, hole.id);
    return cell && cell.strokes !== null;
  });

  // The hole the group is on: the first one somebody still has to finish.
  function currentHoleIndex(doc) {
    const index = doc.holes.findIndex((hole) => !holeDone(doc, hole));
    return index === -1 ? Math.max(0, doc.holes.length - 1) : index;
  }

  // --- the outbox, by game and bar ---------------------------------------------------
  async function pendingItems() {
    const games = new Map();
    const bars = [];
    for (const item of await Core.outbox.pending()) {
      const game = OPS_PATH.exec(item.path);
      if (game) {
        if (!games.has(game[1])) games.set(game[1], []);
        games.get(game[1]).push(item.body);
        continue;
      }
      const bar = BAR_PATH.exec(item.path);
      if (bar) bars.push({ id: bar[1], method: item.method, body: item.body });
    }
    return { games, bars };
  }

  function draftOps(gameId) {
    return [...drafts.values()].filter((d) => d.gameId === gameId).map((d) => d.op);
  }

  function layered(base, ops, gameId) {
    let doc = base ? clone(base) : null;
    for (const op of ops) doc = applyOp(doc, op, gameId);
    return doc;
  }

  function keep(id, doc, offline) {
    const have = docs.get(id);
    // A copy we already advanced past (our own changes were confirmed meanwhile) is newer.
    if (have && (offline || have.doc.rev > doc.rev)) { have.offline = offline; return; }
    docs.set(id, { doc, offline });
  }

  // One game, as it should look on this phone right now.
  //   { game, pending, offline, missing }   game is null when it doesn't exist (any more)
  // Throws only when there is nothing at all to show (first load, no network, no saved copy).
  async function game(id, { refresh = true } = {}) {
    let problem = null;
    let gone = false;
    if (refresh || !docs.has(id)) {
      try {
        const { data, fromCache } = await Core.api.get(`/api/games/${id}`);
        keep(id, data.game, fromCache);
      } catch (err) {
        if (err.status === 404) { docs.delete(id); gone = true; }
        else { problem = err; if (docs.has(id)) docs.get(id).offline = true; }
      }
    }
    const { games } = await pendingItems();
    const waiting = games.get(id) || [];
    const entry = docs.get(id);
    const doc = layered(entry ? entry.doc : null, waiting.concat(draftOps(id)), id);
    if (!doc) {
      if (problem && !gone) throw problem;
      return { game: null, pending: waiting.length, offline: false, missing: true };
    }
    if (doc.deleted) return { game: null, pending: waiting.length, offline: false, missing: true };
    return { game: doc, pending: waiting.length, missing: false,
      offline: !navigator.onLine || (entry ? !!entry.offline : !!problem) };
  }

  // Every game, newest first: { games: [summary + unsynced], offline }.
  async function games() {
    let list = [];
    let offline = false;
    let problem = null;
    try {
      const { data, fromCache } = await Core.api.get("/api/games");
      list = data.games;
      offline = fromCache;
    } catch (err) {
      problem = err;
      offline = true;
    }
    const { games: waiting } = await pendingItems();
    if (problem && !waiting.size) throw problem;
    const byId = new Map(list.map((g) => [g.id, { ...g, unsynced: false }]));
    for (const [id, ops] of waiting) {
      const entry = docs.get(id);
      const base = entry ? entry.doc : null;
      const known = byId.get(id);
      if (!base && known) {
        // No full copy here: show the server's line, adjusted for what a summary can show.
        const line = { ...known, unsynced: true };
        for (const op of ops) {
          if (op.type === "game.update" && op.title) line.title = op.title;
          if (op.type === "game.status") line.status = op.status;
          if (op.type === "game.delete") line.deleted = true;
        }
        if (line.deleted) byId.delete(id); else byId.set(id, line);
        continue;
      }
      const doc = layered(base, ops, id);
      if (!doc || doc.deleted) { byId.delete(id); continue; }
      byId.set(id, { ...summaryOf(doc), unsynced: true });
    }
    const all = [...byId.values()].sort((a, b) => (b.created_at - a.created_at) || (a.id < b.id ? -1 : 1));
    return { games: all, offline: offline || !navigator.onLine };
  }

  // --- the tab ----------------------------------------------------------------------
  // What each hole's drinks cost and who paid: one row per hole, the total, and
  // what each payer has put in. A payer who was removed from the game keeps
  // their name (tab_payer comes from the server).
  function tabOf(doc) {
    const names = new Map(doc.players.map((p) => [p.id, p.name]));
    const rows = doc.holes.map((hole, i) => ({
      hole, number: i + 1,
      cents: typeof hole.tab_cents === "number" ? hole.tab_cents : null,
      paid_by: hole.tab_paid_by || null,
      payer: hole.tab_paid_by ? (names.get(hole.tab_paid_by) || hole.tab_payer || "Someone") : null,
    }));
    const payers = new Map();
    let total = 0;
    for (const row of rows) {
      if (row.cents !== null) total += row.cents;
      if (!row.paid_by) continue;
      const entry = payers.get(row.paid_by) || { id: row.paid_by, name: row.payer, cents: 0, rounds: 0 };
      entry.cents += row.cents || 0;
      entry.rounds += 1;
      payers.set(row.paid_by, entry);
    }
    return {
      rows, total,
      any: rows.some((row) => row.cents !== null || row.paid_by),
      payers: [...payers.values()].sort((a, b) => (b.cents - a.cents) || (b.rounds - a.rounds) || a.name.localeCompare(b.name)),
    };
  }

  // --- changing a game ---------------------------------------------------------------
  // Queue one change. It shows at once and is sent when the network allows.
  async function op(gameId, body, label) {
    await Core.outbox.enqueue({ method: "POST", path: `/api/games/${gameId}/ops`, body,
      entity: fenceKey(gameId, body), label: label || body.type });
    Core.emit("game:local", { id: gameId });
    Core.emit("games:changed", {});
  }

  // A score tap. Shown at once; queued when the tapping stops, so tapping "+"
  // four times sends one change, not four.
  //
  // Until it is in the outbox a draft is also kept in localStorage, which is
  // written at once (the outbox's IndexedDB is not): a reload, or the phone
  // closing the app half a second after a tap, must not lose the tap. What is
  // left there is queued the next time the app starts.
  const DRAFTS_KEY = "drafts";
  const DRAFT_MAX_AGE = 24 * 3600;
  let draftSerial = 0;

  function savedDrafts() {
    try {
      const all = JSON.parse(App.util.storage.get(DRAFTS_KEY, "{}"));
      return all && typeof all === "object" && !Array.isArray(all) ? all : {};
    } catch (err) {
      return {};
    }
  }

  function saveDraft(draft) {
    const all = savedDrafts();
    if (draft.op) all[draft.key] = { gameId: draft.gameId, label: draft.label, op: draft.op, n: draft.n, at: now(),
      user: Core.session.user ? Core.session.user.id : null };
    App.util.storage.set(DRAFTS_KEY, JSON.stringify(all));
  }

  function unsaveDraft(draft) {
    const all = savedDrafts();
    if (!(draft.key in all) || (all[draft.key] && all[draft.key].n) !== draft.n) return;   // a newer tap took its place
    delete all[draft.key];
    if (Object.keys(all).length) App.util.storage.set(DRAFTS_KEY, JSON.stringify(all));
    else App.util.storage.remove(DRAFTS_KEY);
  }

  function scoreSoon(gameId, playerId, holeId, strokes, label) {
    const key = `${gameId}|${playerId}|${holeId}`;
    const before = drafts.get(key);
    if (before) clearTimeout(before.timer);
    const draft = { gameId, key, label, n: `${Date.now()}-${++draftSerial}`,
      op: { type: "score.set", player_id: playerId, hole_id: holeId, strokes } };
    draft.timer = setTimeout(() => flushDraft(key), DRAFT_MS);
    drafts.set(key, draft);
    saveDraft(draft);
    Core.emit("game:local", { id: gameId });
  }

  function flushDraft(key) {
    const draft = drafts.get(key);
    if (!draft) return Promise.resolve();
    clearTimeout(draft.timer);
    // The draft stays visible until the outbox has it, so the number never flickers back.
    return op(draft.gameId, draft.op, draft.label)
      .then(() => unsaveDraft(draft))
      .catch((err) => { Core.ui.toast(`That score wasn't saved: ${Core.ui.errorMessage(err)}`, "error"); })
      .finally(() => {
        if (drafts.get(key) === draft) drafts.delete(key);
        Core.emit("game:local", { id: draft.gameId });
      });
  }

  // Taps the app didn't live to queue last time (see scoreSoon).
  let recovering = false;
  async function recoverDrafts() {
    const user = Core.session.user;
    if (!user || recovering) return;
    recovering = true;
    try {
      const all = savedDrafts();
      for (const [key, saved] of Object.entries(all)) {
        if (drafts.has(key)) continue;                             // being tapped right now
        const valid = saved && typeof saved === "object" && saved.op && saved.op.type === "score.set" && saved.gameId;
        const fresh = valid && now() - (saved.at || 0) <= DRAFT_MAX_AGE;
        const mine = valid && saved.user === user.id;
        if (mine && fresh) await op(saved.gameId, saved.op, saved.label);
        // Someone else's fresh draft waits for them; everything else is done with.
        if (mine || !fresh) unsaveDraft({ key, n: valid ? saved.n : all[key] && all[key].n });
      }
    } catch (err) {
      /* still saved: tried again at the next start */
    } finally {
      recovering = false;
    }
  }

  function flushDrafts() {
    return Promise.all([...drafts.keys()].map(flushDraft));
  }

  // --- bars ---------------------------------------------------------------------------
  function barsWith(pending) {
    const byId = new Map((barList || []).map((bar) => [bar.id, { ...bar, unsynced: false }]));
    for (const change of pending) {
      if (change.method === "DELETE") { byId.delete(change.id); continue; }
      const before = byId.get(change.id);
      byId.set(change.id, { id: change.id, games: before ? before.games : 0, updated_at: now(),
        name: change.body.name, address: change.body.address || "",
        lat: change.body.lat === undefined ? null : change.body.lat,
        lng: change.body.lng === undefined ? null : change.body.lng,
        notes: change.body.notes || "", unsynced: true });
    }
    const lower = (bar) => bar.name.toLowerCase();
    const all = [...byId.values()].sort((a, b) => (lower(a) < lower(b) ? -1 : lower(a) > lower(b) ? 1 : 0));
    barIndex = byId;
    return all;
  }

  // The bar directory: { bars: [bar + unsynced], offline }.
  async function bars({ refresh = true } = {}) {
    let problem = null;
    if (refresh || !barList) {
      try {
        const { data, fromCache } = await Core.api.get("/api/bars");
        barList = data.bars;
        barsOffline = fromCache;
      } catch (err) {
        problem = err;
        barsOffline = true;
      }
    }
    const { bars: pending } = await pendingItems();
    if (problem && !barList && !pending.length) throw problem;
    return { bars: barsWith(pending), offline: barsOffline || !navigator.onLine };
  }

  // Add or change a bar. bar: { id?, name, address, lat, lng, notes }. Returns its id.
  async function saveBar(bar) {
    const id = bar.id || Core.uuid();
    const body = { name: bar.name.trim(), address: (bar.address || "").trim(), notes: (bar.notes || "").trim(),
      lat: bar.lat === undefined ? null : bar.lat, lng: bar.lng === undefined ? null : bar.lng };
    await Core.outbox.enqueue({ method: "PUT", path: `/api/bars/${id}`, body, entity: `bar:${id}`,
      label: `Save bar "${body.name}"` });
    barsWith((await pendingItems()).bars);
    Core.emit("bars:changed", {});
    return id;
  }

  async function deleteBar(bar) {
    await Core.outbox.enqueue({ method: "DELETE", path: `/api/bars/${bar.id}`, entity: `bar:${bar.id}`,
      label: `Delete bar "${bar.name}"` });
    Core.emit("bars:changed", {});
  }

  // --- people -------------------------------------------------------------------------
  // Everyone with an account, and names used for players before:
  //   { users: [{id, username, display_name, is_admin, is_owner, created_at, games}],
  //     names: [{name, user_id, games}], offline }
  async function people({ refresh = true } = {}) {
    let offline = false;
    if (refresh || !peopleData) {
      try {
        const { data, fromCache } = await Core.api.get("/api/crew/people");
        peopleData = data;
        offline = fromCache;
      } catch (err) {
        if (!peopleData) throw err;
        offline = true;
      }
    }
    userIndex = new Map(peopleData.users.map((user) => [user.id, user]));
    return { ...peopleData, offline };
  }

  // --- keeping a screen up to date ------------------------------------------------------
  // Calls draw(result, err) now and after every change.
  //   load(refresh) -> result     events: { name: (detail) => "local" | "remote" | null }
  // A "local" change (a tap on this phone) is drawn at once, even while a
  // fetch is still on its way; only one fetch runs at a time.
  function watch(load, draw, events) {
    let stopped = false;
    let counter = 0;          // every load gets a number...
    let drawn = 0;            // ...and an older load never paints over a newer one
    let fetching = false;
    let fetchAgain = false;
    let timer = null;
    async function show(refresh) {
      const seq = ++counter;
      try {
        const result = await load(refresh);
        if (stopped) return;
        if (seq < drawn) { if (refresh) show(false); return; }   // what we fetched is in memory now: redraw with it
        drawn = seq;
        draw(result, null);
      } catch (err) {
        if (stopped || seq < drawn) return;
        drawn = seq;
        draw(null, err);
      }
    }
    async function fetchNow() {
      if (stopped) return;
      if (fetching) { fetchAgain = true; return; }
      fetching = true;
      try {
        await show(true);
      } finally {
        fetching = false;
        if (fetchAgain && !stopped) { fetchAgain = false; fetchNow(); }
      }
    }
    const later = () => { clearTimeout(timer); timer = setTimeout(fetchNow, 250); };
    const offs = Object.entries(events).map(([name, kind]) => Core.on(name, (detail) => {
      const what = kind(detail || {});
      if (what === "local") show(false);
      else if (what === "remote") later();
    }));
    // Without a live connection, look again now and then.
    const poll = setInterval(() => {
      if (document.visibilityState === "visible" && navigator.onLine && !(App.live && App.live.connected)) fetchNow();
    }, 20000);
    const ready = fetchNow();
    return {
      ready,
      refresh: fetchNow,
      redraw: () => show(false),
      stop() { stopped = true; clearTimeout(timer); clearInterval(poll); offs.forEach((off) => off()); },
    };
  }

  // draw(view, err): view is what game() returns; err is set when nothing could be loaded.
  function watchGame(id, draw) {
    return watch((refresh) => game(id, { refresh }), draw, {
      "game:local": (d) => (d.id === id ? "local" : null),
      "game:remote": (d) => (!d.id || d.id === id ? "remote" : null),
      "bars:changed": () => "local",
    });
  }

  function watchGames(draw) {
    return watch(() => games(), draw, {
      "games:changed": () => "local",
      "game:remote": () => "remote",
    });
  }

  function watchBars(draw) {
    return watch((refresh) => bars({ refresh }), draw, {
      "bars:changed": () => "local",
      "bars:remote": () => "remote",
    });
  }

  // --- wiring ---------------------------------------------------------------------------
  Core.on("outbox:applied", ({ item, data }) => {
    const gameMatch = OPS_PATH.exec(item.path);
    if (gameMatch) {
      const id = gameMatch[1];
      const entry = docs.get(id);
      const rev = data && typeof data.rev === "number" ? data.rev : 0;
      let behind = !data || data.status !== "applied";
      if (entry) {
        // Our change is on the server: fold it into our copy, so it never flickers away.
        if (rev > entry.doc.rev + 1) behind = true;     // someone else changed it meanwhile
        applyOp(entry.doc, item.body, id);
        entry.doc.rev = Math.max(entry.doc.rev, rev);
        if (entry.doc.deleted) docs.delete(id);
      } else if (item.body.type === "game.create") {
        const doc = applyOp(null, item.body, id);
        doc.rev = rev;
        docs.set(id, { doc, offline: false });
      } else {
        behind = true;
      }
      Core.emit("game:local", { id });
      Core.emit("games:changed", {});
      if (behind) Core.emit("game:remote", { id });
      return;
    }
    if (BAR_PATH.test(item.path)) {
      barList = null;                         // fetch again: the server's copy changed
      Core.emit("bars:remote", {});
      Core.emit("game:remote", {});           // holes show the bar's name and place
    }
  });

  Core.on("outbox:refused", (entry) => {
    const gameMatch = OPS_PATH.exec(entry.item.path);
    if (gameMatch) {
      Core.emit("game:local", { id: gameMatch[1] });
      Core.emit("game:remote", { id: gameMatch[1] });
      Core.emit("games:changed", {});
    } else if (BAR_PATH.test(entry.item.path)) {
      Core.emit("bars:changed", {});
      Core.emit("bars:remote", {});
    }
  });

  // From the live stream (static/app/live.js).
  Core.on("live:game", ({ id, rev }) => {
    const entry = docs.get(id);
    if (!entry || rev > entry.doc.rev) Core.emit("game:remote", { id });
  });
  Core.on("live:bars", () => { Core.emit("bars:remote", {}); Core.emit("game:remote", {}); });
  Core.on("live:resync", () => { Core.emit("game:remote", {}); Core.emit("bars:remote", {}); });

  let lastUser = Core.session.user ? Core.session.user.id : null;
  Core.on("auth:changed", ({ user }) => {
    const id = user ? user.id : null;
    if (id !== lastUser) forget();
    lastUser = id;
    recoverDrafts();
  });
  Core.on("app:ready", recoverDrafts);

  // Don't lose the last taps when the app is put away.
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") flushDrafts(); });
  window.addEventListener("pagehide", () => { flushDrafts(); });

  App.store = {
    HOUSE_RULES, GUIDE_RULES, WATER_RULE, BUNKER_RULE, DRINKS,
    fenceKey, applyOp, standings, summaryOf, scoreOf, penaltiesOf, holeDone, currentHoleIndex, tabOf,
    game, games, op, scoreSoon, flushDrafts, bars, saveBar, deleteBar, people,
    watchGame, watchGames, watchBars,
  };
})();
