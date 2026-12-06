// One game: #/games/<id>. Four tabs:
//   Play   the hole being played: one row per player, tap + for every sip
//   Board  the leaderboard and the full scorecard
//   Map    the course on the map, with the walk between holes
//   Setup  course, players, penalties (static/app/setup.js)
// Extras (penalties, rewards, notes) live in a sheet behind each player's name,
// so the scoring screen stays clear. Everything works offline (App.store).
(() => {
  const { h, ui } = Core;
  const U = App.util;
  const S = App.store;

  const TABS = [
    { value: "play", label: "Play", icon: "flag" },
    { value: "board", label: "Board", icon: "trophy" },
    { value: "map", label: "Map", icon: "map" },
    { value: "setup", label: "Setup", icon: "sliders" },
  ];
  const STATUS = {
    planned: { label: "Planned", tone: " accent" },
    live: { label: "Live", tone: " live" },
    finished: { label: "Final", tone: "" },
  };
  const FAR_METERS = 800;            // a walk worth a warning when planning
  const lastTab = new Map();         // game id -> tab, while the app stays open
  const lastHole = new Map();        // game id -> hole id

  const report = (err) => ui.toast(ui.errorMessage(err), "error");
  const defaultTab = (game) => ({ planned: "setup", live: "play", finished: "board" }[game.status] || "play");
  const holeTitle = (hole, number) => hole.bar_name || `Hole ${number}`;
  const located = (hole) => typeof hole.lat === "number" && typeof hole.lng === "number";

  function send(game, op, label) {
    return S.op(game.id, op, label).catch(report);
  }

  // --- status changes ---------------------------------------------------------------
  async function setStatus(state, status) {
    const game = state.view.game;
    if (status === "finished") {
      const missing = game.holes.reduce((n, hole) => n + game.players.filter((p) => {
        const cell = S.scoreOf(game, p.id, hole.id);
        return !cell || cell.strokes === null;
      }).length, 0);
      const question = missing
        ? `${U.plural(missing, "score")} still missing. Finish the round anyway? You can reopen it later.`
        : "Finish the round? You can reopen it later.";
      if (!(await ui.confirm(question, { confirmLabel: "Finish" }))) return;
    }
    if (status === "planned" && !(await ui.confirm("Move this game back to planning? The scores stay.",
      { confirmLabel: "Back to planning" }))) return;
    await S.flushDrafts();
    const label = { live: game.status === "finished" ? "Reopen" : "Start", finished: "Finish", planned: "Back to planning" }[status];
    await send(game, { type: "game.status", status }, `${label} “${game.title}”`);
    state.tab = defaultTab({ status });
    lastTab.set(game.id, state.tab);
    state.draw();
  }

  async function removeGame(state) {
    const game = state.view.game;
    if (!(await ui.confirm(`Delete “${game.title}” and its scorecard? This can't be undone.`,
      { confirmLabel: "Delete", danger: true }))) return;
    await send(game, { type: "game.delete" }, `Delete “${game.title}”`);
    ui.toast("Game deleted.");
    Core.router.go("/");
  }

  function shareStandings(game) {
    const rows = S.standings(game).filter((r) => r.started);
    const lines = rows.map((r) => `${r.tied ? "T" : ""}${r.rank}. ${r.name} ${U.toPar(r.to_par)} (${r.total})`);
    const head = `${game.title}${game.status === "finished" ? ", final" : ""}`;
    U.share({ title: game.title, text: lines.length ? `${head}\n${lines.join("\n")}` : head });
  }

  function gameMenu(state) {
    const game = state.view.game;
    U.menu(game.title, [
      game.status === "planned" && { label: "Start the round", icon: "play", onclick: () => setStatus(state, "live") },
      game.status === "live" && { label: "Finish the round", icon: "trophy", onclick: () => setStatus(state, "finished") },
      game.status === "finished" && { label: "Reopen the round", icon: "undo", hint: "To fix a score",
        onclick: () => setStatus(state, "live") },
      { label: "Share the standings", icon: "share", onclick: () => shareStandings(game) },
      App.crew && App.crew.history && { label: "History", icon: "clock", hint: "Who changed what",
        onclick: () => App.crew.history({ gameId: game.id, title: "History" }) },
      game.status === "live" && { label: "Back to planning", icon: "undo", onclick: () => setStatus(state, "planned") },
      { label: "Delete game", icon: "trash", danger: true, onclick: () => removeGame(state) },
    ]);
  }

  // --- penalties and rewards ----------------------------------------------------------
  // For one player, on one hole (holeId) or on the whole round (null).
  function penaltyBox(state, playerId, holeId) {
    const list = h("ul", { class: "pg-penalty-list" });
    const chips = h("div", { class: "pg-chips" });
    const what = h("input", { type: "text", maxlength: 80, placeholder: "What happened?", "aria-label": "Penalty or reward" });
    let strokes = 1;
    const amount = U.stepper({ value: 1, min: -50, max: 50, label: "strokes", format: U.signed,
      onChange: (value) => { strokes = value; } });
    const custom = h("details", { class: "pg-more" },
      h("summary", {}, U.icon("plus"), "Something else"),
      h("div", { class: "pg-stack" }, what,
        h("div", { class: "pg-par-row" }, h("span", {}, "Strokes", h("small", {}, "Below zero is a reward.")), amount),
        U.button("Add it", { kind: "soft", onclick: () => {
          const game = state.view.game;
          const player = game && game.players.find((p) => p.id === playerId);
          const label = what.value.trim();
          if (!player || !label || !strokes) { what.focus(); return; }
          add(game, player, { label, strokes });
          what.value = "";
          custom.open = false;
        } })));

    function add(game, player, rule) {
      U.vibrate();
      send(game, { type: "penalty.add", id: Core.uuid(), player_id: player.id, hole_id: holeId, label: rule.label,
        strokes: rule.strokes, note: "" }, `${player.name}: ${U.signed(rule.strokes)} ${rule.label}`);
    }

    function update(game) {
      const player = game.players.find((p) => p.id === playerId);
      if (!player) return;
      const mine = S.penaltiesOf(game, playerId, holeId);
      U.fill(list, mine.map((pen) => h("li", { class: pen.strokes < 0 ? "reward" : null },
        h("span", {}, `${U.signed(pen.strokes)} ${pen.label}`, pen.by ? h("small", {}, ` · ${pen.by}`) : null),
        U.iconButton("x", `Remove ${pen.label}`, { onclick: () => send(game, { type: "penalty.delete", id: pen.id },
          `Remove “${pen.label}” from ${player.name}`) }))));
      list.classList.toggle("pg-hidden", !mine.length);
      const rules = game.rules.map((r) => ({ label: r.label, strokes: r.strokes }));
      const hole = holeId ? game.holes.find((x) => x.id === holeId) : null;
      const has = (rule) => rules.some((r) => r.label.toLowerCase() === rule.label.toLowerCase());
      // A hole's own hazards come with their penalty, without cluttering every other hole.
      if (hole && hole.bunker && !has(S.BUNKER_RULE)) rules.unshift(S.BUNKER_RULE);
      if (hole && hole.water && !has(S.WATER_RULE)) rules.unshift(S.WATER_RULE);
      U.fill(chips, rules.map((rule) => h("button", { type: "button",
        class: "pg-chip pg-rule-chip" + (rule.strokes < 0 ? " reward" : ""), onclick: () => add(game, player, rule) },
      rule.label, h("b", {}, U.signed(rule.strokes)))));
    }

    return { el: h("div", { class: "pg-stack pg-edit-only" }, chips, custom), list, update };
  }

  // --- the sheet behind a player's name: score, penalties, note -------------------------
  function scoreSheet(state, playerId, holeId) {
    const first = state.view.game;
    const player = first.players.find((p) => p.id === playerId);
    const number = first.holes.findIndex((x) => x.id === holeId) + 1;
    if (!player || !number) return;
    if (state.sheet) state.sheet.close();
    let me = null;
    let savedNote = null;

    const now = h("div", { class: "pg-score-now" });
    const where = h("p", { class: "pg-hint pg-center" });
    const pad = h("div", { class: "pg-pad pg-edit-only", role: "group", "aria-label": "Strokes" });
    const clear = U.button("Clear the score", { kind: "ghost", small: true, onclick: () => set(null) });
    const penalties = penaltyBox(state, playerId, holeId);
    const note = h("textarea", { maxlength: 200, rows: 2, placeholder: "Anything worth remembering", "aria-label": "Note" });
    const locked = h("div", {});

    function set(strokes) {
      const game = state.view.game;
      if (!game) return;
      U.vibrate();
      S.scoreSoon(game.id, playerId, holeId, strokes,
        strokes === null ? `Clear ${player.name}'s score on hole ${number}` : `${player.name}: ${strokes} on hole ${number}`);
    }

    async function saveNote() {
      const game = state.view && state.view.game;
      if (!game || game.status !== "live") return;
      const cell = S.scoreOf(game, playerId, holeId);
      const text = note.value.trim();
      if (text === (savedNote === null ? (cell ? cell.note : "") : savedNote)) return;
      savedNote = text;
      // No strokes field: the note must not touch a score another phone may have changed.
      await send(game, { type: "score.set", player_id: playerId, hole_id: holeId, note: text },
        `Note for ${player.name} on hole ${number}`);
    }
    note.addEventListener("change", saveNote);

    function redraw() {
      const game = state.view && state.view.game;
      const hole = game && game.holes.find((x) => x.id === holeId);
      if (!game || !hole || !game.players.some((p) => p.id === playerId)) { me.close(); return; }
      const live = game.status === "live";
      const cell = S.scoreOf(game, playerId, holeId);
      const strokes = cell ? cell.strokes : null;
      me.body.classList.toggle("pg-readonly", !live);
      U.fill(now, strokes !== null ? h("strong", { class: "pg-tone-" + U.scoreTone(strokes, hole.par) }, String(strokes)) : null,
        h("span", {}, strokes === null ? "No score yet" : U.scoreName(strokes, hole.par)));
      where.textContent = `${holeTitle(hole, number)} · par ${hole.par}${hole.drink ? ` · ${hole.drink}` : ""}`;
      const top = Math.max(10, hole.par + 4, strokes || 0);
      const refocus = U.holdFocus(pad);
      U.fill(pad, Array.from({ length: top }, (_, i) => i + 1).map((n) => h("button", { type: "button",
        class: (n === hole.par ? "par" : "") + (n === strokes ? " on" : ""), "aria-pressed": n === strokes ? "true" : "false",
        "aria-label": `${n} ${n === 1 ? "stroke" : "strokes"}`, onclick: () => set(n) }, String(n))));
      refocus();
      clear.classList.toggle("pg-hidden", strokes === null || !live);
      penalties.update(game);
      note.readOnly = !live;
      if (document.activeElement !== note) note.value = cell ? cell.note : "";
      U.fill(locked, live ? null : U.notice(game.status === "finished" ? "This round is finished. Reopen it to change scores."
        : "Scores open up when the round starts.", "info", "clock"));
    }

    U.sheet({
      title: `${player.name} · hole ${number}`,
      onClose: () => { saveNote().catch(report); if (state.sheet === me) state.sheet = null; },
      render(body, close) {
        me = { close, redraw, body };
        state.sheet = me;
        body.append(locked, now, where, pad, h("div", { class: "pg-actions pg-actions-center" }, clear),
          h("h3", {}, "Penalties and rewards"), penalties.list, penalties.el,
          h("h3", {}, "Note"), note,
          U.button("Done", { kind: "primary", block: true, onclick: close }));
        redraw();
      },
    });
  }

  // --- the tab: what a hole's drinks cost and who paid -----------------------------------
  const tabText = (row) => [row.cents !== null ? U.money(row.cents) : null, row.payer ? `${row.payer} paid` : null]
    .filter(Boolean).join(" · ");

  function tabSheet(state, holeId) {
    const first = state.view.game;
    const start = S.tabOf(first).rows.find((row) => row.hole.id === holeId);
    if (!start) return;
    if (state.sheet) state.sheet.close();
    let me = null;
    let payer = start.paid_by;
    const amount = h("input", { type: "text", inputmode: "decimal", autocomplete: "off", maxlength: 12, placeholder: "0.00",
      "aria-label": "How much, in dollars", value: start.cents === null ? "" : (start.cents / 100).toFixed(2).replace(/\.00$/, "") });
    const people = h("div", { class: "pg-chips", role: "group", "aria-label": "Who paid" });
    const problem = h("p", { class: "core-error", role: "alert" });

    function drawPeople() {
      const game = state.view && state.view.game;
      const row = game && S.tabOf(game).rows.find((r) => r.hole.id === holeId);
      if (!row) { me.close(); return; }
      const options = game.players.map((p) => ({ id: p.id, name: p.name }));
      // Someone who paid and was later removed from the game stays on the tab.
      if (payer && !options.some((o) => o.id === payer)) options.push({ id: payer, name: row.payer || "Someone" });
      const refocus = U.holdFocus(people);
      U.fill(people, options.map((o) => h("button", { type: "button",
        class: "pg-chip pg-payer" + (o.id === payer ? " on" : ""), "aria-pressed": o.id === payer ? "true" : "false",
        "data-focus": `payer:${o.id}`,
        onclick: () => { payer = o.id === payer ? null : o.id; U.vibrate(); drawPeople(); } }, o.name)));
      refocus();
    }

    async function save() {
      const game = state.view && state.view.game;
      const row = game && S.tabOf(game).rows.find((r) => r.hole.id === holeId);
      if (!row) { me.close(); return; }
      const cents = U.parseMoney(amount.value);
      if (Number.isNaN(cents) || cents > 1000000) {
        problem.textContent = "Type an amount like 42.50, up to $10,000.";
        amount.focus();
        return;
      }
      // Only what changed is sent, so two phones can fill in the amount and the payer separately.
      const op = { type: "hole.tab", hole_id: holeId };
      if (cents !== row.cents) op.cents = cents;
      if (payer !== row.paid_by) op.paid_by = payer;
      if ("cents" in op || "paid_by" in op) {
        const after = { cents, payer: payer ? (game.players.find((p) => p.id === payer) || { name: row.payer }).name : null };
        await send(game, op, `Tab for hole ${row.number}: ${tabText(after) || "cleared"}`);
      }
      me.close();
    }

    U.sheet({
      title: `Tab · hole ${start.number}`,
      onClose: () => { if (state.sheet === me) state.sheet = null; },
      render(body, close) {
        me = { close, redraw: drawPeople, body };
        state.sheet = me;
        const form = h("form", { class: "pg-form", novalidate: true },
          h("p", { class: "pg-hint" }, `What the drinks at ${holeTitle(start.hole, start.number)} cost, and who picked it up.`),
          h("label", { class: "pg-money" }, h("span", { "aria-hidden": "true" }, "$"), amount),
          problem,
          h("h3", {}, "Who paid?"),
          people,
          h("div", { class: "pg-actions pg-actions-end" },
            start.cents !== null || start.paid_by
              ? U.button("Clear", { kind: "ghost", onclick: () => { amount.value = ""; payer = null; save().catch(report); } }) : null,
            U.button("Save", { kind: "primary", type: "submit", icon: "check" })));
        form.addEventListener("submit", (e) => { e.preventDefault(); save().catch(report); });
        amount.addEventListener("input", () => { problem.textContent = ""; });
        body.append(form);
        drawPeople();
        if (start.cents === null) amount.focus();
      },
    });
  }

  // The tab on the Board: every hole, the total, and what each payer has put in.
  function tabCard(state, game) {
    const tab = S.tabOf(game);
    return h("section", { class: "pg-card pg-card-flush pg-tab-card" },
      h("h2", {}, "The tab"),
      h("ul", { class: "pg-list" }, tab.rows.map((row) => h("li", {},
        h("button", { type: "button", class: "pg-row", "aria-label": `Tab for hole ${row.number}, ${holeTitle(row.hole, row.number)}: `
            + (tabText(row) || "not added yet"), onclick: () => tabSheet(state, row.hole.id) },
          h("span", { class: "pg-num-pill" }, String(row.number)),
          h("span", { class: "pg-row-main" }, h("strong", {}, holeTitle(row.hole, row.number)),
            h("small", {}, row.payer ? `${row.payer} paid` : (row.cents !== null ? "Nobody down as paying yet" : "Tap to add"))),
          h("span", { class: "pg-row-end pg-tab-amount" + (row.cents === null ? " none" : "") },
            row.cents !== null ? U.money(row.cents) : U.icon("plus")))))),
      tab.any ? h("div", { class: "pg-tab-total" },
        h("p", {}, h("span", {}, "Total"), h("strong", {}, U.money(tab.total))),
        tab.payers.map((payer) => h("p", { class: "payer" },
          h("span", {}, `${payer.name} · ${U.plural(payer.rounds, "round")}`), h("span", {}, U.money(payer.cents))))) : null);
  }

  // --- the sheet behind a leaderboard row: one player's round ------------------------------
  function playerSheet(state, playerId) {
    const first = state.view.game;
    const player = first.players.find((p) => p.id === playerId);
    if (!player) return;
    if (state.sheet) state.sheet.close();
    let me = null;
    const summary = h("div", { class: "pg-chips" });
    const holes = h("ul", { class: "pg-list" });
    const round = penaltyBox(state, playerId, null);

    function redraw() {
      const game = state.view && state.view.game;
      if (!game || !game.players.some((p) => p.id === playerId)) { me.close(); return; }
      me.body.classList.toggle("pg-readonly", game.status !== "live");
      const row = S.standings(game).find((r) => r.player_id === playerId);
      U.fill(summary,
        h("span", { class: "pg-chip accent" }, row.started ? `${U.toPar(row.to_par)} to par` : "Not started"),
        h("span", { class: "pg-chip" }, U.plural(row.strokes, "stroke")),
        row.penalties ? h("span", { class: "pg-chip " + (row.penalties > 0 ? "bad" : "good") },
          `penalties ${U.signed(row.penalties)}`) : null,
        h("span", { class: "pg-chip" }, `${row.played} of ${U.plural(game.holes.length, "hole")}`));
      U.fill(holes, game.holes.map((hole, i) => {
        const cell = S.scoreOf(game, playerId, hole.id);
        const strokes = cell ? cell.strokes : null;
        const pens = S.penaltiesOf(game, playerId, hole.id);
        const extra = pens.map((p) => `${U.signed(p.strokes)} ${p.label}`).concat(cell && cell.note ? [`“${cell.note}”`] : []);
        return h("li", {}, h("button", { type: "button", class: "pg-row",
          onclick: () => { me.close(); scoreSheet(state, playerId, hole.id); } },
        h("span", { class: "pg-num-pill" }, String(i + 1)),
        h("span", { class: "pg-row-main" }, h("strong", {}, holeTitle(hole, i + 1)),
          h("small", {}, [`Par ${hole.par}`].concat(extra).join(" · "))),
        h("span", { class: "pg-row-end" },
          h("span", { class: "pg-sc-score " + U.scoreTone(strokes, hole.par) }, strokes === null ? "·" : String(strokes)))));
      }));
      round.update(game);
    }

    U.sheet({
      title: player.name,
      onClose: () => { if (state.sheet === me) state.sheet = null; },
      render(body, close) {
        me = { close, redraw, body };
        state.sheet = me;
        body.append(summary, h("h3", {}, "Hole by hole"), holes,
          h("h3", {}, "Round penalties and rewards"),
          h("p", { class: "pg-hint" }, "For things that aren't about one hole, like heading home early."),
          round.list, round.el);
        redraw();
      },
    });
  }

  // --- Play ----------------------------------------------------------------------------
  function hazards(hole) {
    return [
      hole.water ? h("span", { class: "pg-chip warn" }, U.icon("drop"), "Water hazard: no bathroom") : null,
      hole.bunker ? h("span", { class: "pg-chip warn" }, U.icon("shot"), "Bunker: a shot, in one") : null,
    ];
  }

  // The − n + beside a name. It stays in the page while scores change: set() shows a
  // score that came from a redraw, and a tap counts on from whatever is showing.
  function stepper(game, player, hole, number) {
    let current = null;          // counts on by itself, so fast taps never wait for a redraw
    const out = h("output", { class: "pg-stepper-value" });
    const less = U.iconButton("minus", `One less for ${player.name}`, { kind: "pg-stepper-btn" });
    const more = U.iconButton("plus", `One more for ${player.name}`, { kind: "pg-stepper-btn" });
    const show = () => {
      out.textContent = current === null ? "–" : String(current);
      out.className = "pg-stepper-value pg-tone-" + U.scoreTone(current, hole.par);
      less.disabled = current === null;
      more.disabled = current !== null && current >= 99;
    };
    const tap = (next) => {
      current = next;
      show();
      U.vibrate();
      S.scoreSoon(game.id, player.id, hole.id, next,
        next === null ? `Clear ${player.name}'s score on hole ${number}` : `${player.name}: ${next} on hole ${number}`);
    };
    less.addEventListener("click", () => tap(current === null || current <= 1 ? null : current - 1));
    more.addEventListener("click", () => tap(current === null ? 1 : current + 1));
    show();
    return {
      el: h("div", { class: "pg-stepper", role: "group", "aria-label": `${player.name}'s strokes` }, less, out, more),
      set(strokes) { if (strokes !== current) { current = strokes; show(); } },
    };
  }

  // One small chip on the hole card: tap it to say what the drinks cost and who paid.
  function tabChip(state, game, hole) {
    const row = S.tabOf(game).rows.find((r) => r.hole.id === hole.id);
    const text = tabText(row);
    return h("button", { type: "button", class: "pg-chip pg-tab-chip" + (text ? " set" : ""),
      "aria-label": `Tab for hole ${row.number}: ${text || "not added yet"}`, onclick: () => tabSheet(state, hole.id) },
    U.icon("receipt"), text || "Add the tab");
  }

  // The Play screen is built once and then kept. A redraw (after every tap, and
  // whenever another phone changes something) only touches the pieces whose
  // content changed: a new score changes some text, never the buttons. The page
  // keeps its height and its place, and a second tap lands on the same button.
  function playTab(box, state) {
    let stage = null;          // which screen is up: nothing to play yet, ready to start, or the round
    let round = null;
    const pick = (id) => { state.holeId = id; lastHole.set(state.id, id); state.draw(); };

    // One player's line on a hole. It lasts as long as the player's name and the hole do.
    function playerRow(game, player, hole, number, live) {
      const line = h("small", {});
      const step = live ? stepper(game, player, hole, number) : null;
      const value = live ? null : h("span", {});
      const li = h("li", {},
        h("button", { type: "button", class: "pg-player-main", "aria-label": `${player.name}: penalties, rewards and notes`,
          onclick: () => scoreSheet(state, player.id, hole.id) },
        U.avatar(player.name),
        h("span", { class: "pg-player-text" }, h("strong", {}, player.name), line)),
        live ? step.el : value);
      let lineKey = null;
      let valueKey;
      return {
        li,
        update(strokes, standing, pens, noted) {
          const summary = standing && standing.started ? `${U.toPar(standing.to_par)} thru ${standing.played}` : "Not started";
          const key = JSON.stringify([summary, pens.map((p) => [p.strokes, p.label]), noted]);
          if (key !== lineKey) {
            lineKey = key;
            U.fill(line, h("span", {}, summary),
              pens.map((p) => h("span", { class: "pen" + (p.strokes < 0 ? " reward" : "") }, `${U.signed(p.strokes)} ${p.label}`)),
              noted ? h("span", {}, "· note") : null);
          }
          if (step) { step.set(strokes); return; }
          if (strokes === valueKey) return;
          valueKey = strokes;
          value.className = "pg-stepper-value pg-tone-" + U.scoreTone(strokes, hole.par);
          value.textContent = strokes === null ? "–" : String(strokes);
        },
      };
    }

    function roundParts(live) {
      const pills = h("nav", { class: "pg-holes", "aria-label": "Holes" });
      const card = h("section", { class: "pg-hole-card" });
      const list = h("ul", { class: "pg-players" });
      const status = h("p", { class: "pg-hole-status" });
      const nav = h("div", { class: "pg-hole-nav" });
      const rows = new Map();     // player id -> { key, row }
      const keys = {};
      const changed = (name, key) => { if (keys[name] === key) return false; keys[name] = key; return true; };
      let shownHole = null;

      function update(game) {
        let index = game.holes.findIndex((x) => x.id === state.holeId);
        if (index === -1) index = S.currentHoleIndex(game);
        const hole = game.holes[index];
        state.holeId = hole.id;

        if (changed("pills", JSON.stringify(game.holes.map((x, i) => [x.id, holeTitle(x, i + 1)])))) {
          U.fill(pills, game.holes.map((x, i) => h("button", { type: "button", class: "pg-hole-pill",
            "aria-label": `Hole ${i + 1}, ${holeTitle(x, i + 1)}`, onclick: () => pick(x.id) }, String(i + 1))));
        }
        game.holes.forEach((x, i) => {
          const pill = pills.children[i];
          const on = x.id === hole.id;
          pill.classList.toggle("on", on);
          pill.classList.toggle("done", S.holeDone(game, x));
          if (!on) pill.removeAttribute("aria-current");
          else if (pill.getAttribute("aria-current") !== "true") pill.setAttribute("aria-current", "true");
        });

        const tab = tabText(S.tabOf(game).rows.find((r) => r.hole.id === hole.id));
        const directions = located(hole) ? App.map.directionsUrl(hole) : null;
        if (changed("card", JSON.stringify([hole.id, index, game.holes.length, hole.bar_name, hole.drink, hole.par, hole.water,
          hole.bunker, hole.note, directions, tab]))) {
          U.fill(card,
            h("p", { class: "pg-kicker" }, `Hole ${index + 1} of ${game.holes.length}`),
            h("h2", {}, hole.bar_name || "No bar yet"),
            h("p", { class: "pg-drink" }, hole.drink || "Any drink"),
            h("div", { class: "pg-par" }, h("small", {}, "Par"), h("strong", {}, String(hole.par))),
            h("div", { class: "pg-hole-extra" }, hazards(hole),
              directions ? h("a", { class: "pg-chip accent", href: directions, target: "_blank", rel: "noopener" },
                U.icon("walk"), "Directions") : null,
              tabChip(state, game, hole),
              hole.note ? h("p", { class: "pg-note" }, hole.note) : null));
        }

        const table = new Map(S.standings(game).map((r) => [r.player_id, r]));
        let scored = 0;
        game.players.forEach((player, i) => {
          const cell = S.scoreOf(game, player.id, hole.id);
          const strokes = cell ? cell.strokes : null;
          if (strokes !== null) scored += 1;
          const key = JSON.stringify([player.name, hole.id, hole.par, index]);
          let entry = rows.get(player.id);
          if (!entry || entry.key !== key) {
            const row = playerRow(game, player, hole, index + 1, live);
            if (entry) list.replaceChild(row.li, entry.row.li);
            entry = { key, row };
            rows.set(player.id, entry);
          }
          entry.row.update(strokes, table.get(player.id), S.penaltiesOf(game, player.id, hole.id), !!(cell && cell.note));
          // Only a line that is new, or out of order, is moved.
          if (list.children[i] !== entry.row.li) list.insertBefore(entry.row.li, list.children[i] || null);
        });
        const playing = new Set(game.players.map((p) => p.id));
        for (const [id, entry] of rows) {
          if (!playing.has(id)) { entry.row.li.remove(); rows.delete(id); }
        }

        const text = `${scored} of ${game.players.length} scored on this hole` + (live ? " · tap a name for penalties and notes" : "");
        if (status.textContent !== text) status.textContent = text;

        const last = index === game.holes.length - 1;
        const everyone = scored === game.players.length;
        const before = index > 0 ? game.holes[index - 1].id : null;
        const after = last ? null : game.holes[index + 1].id;
        if (changed("nav", JSON.stringify([index, before, after, everyone]))) {
          U.fill(nav,
            U.button(index === 0 ? "First hole" : `Hole ${index}`, { icon: "left", disabled: index === 0, onclick: () => pick(before) }),
            last && live
              ? U.button("Finish the round", { kind: "primary", icon: "trophy", onclick: () => setStatus(state, "finished") })
              : U.button(last ? "Last hole" : `Hole ${index + 2}`, { kind: everyone ? "primary" : "soft",
                icon: "right", disabled: last, onclick: () => pick(after) }));
        }

        // The hole strip stays where it is; when the hole changes, bring its pill into view.
        if (shownHole !== hole.id) {
          const on = pills.querySelector(".on");
          if (on) pills.scrollLeft = Math.max(0, on.offsetLeft - pills.clientWidth / 2 + on.offsetWidth / 2);
        }
        shownHole = hole.id;
      }

      return {
        update,
        parts: [live ? null : U.notice("This round is finished. Reopen it from the ⋯ menu to change scores.", "info", "trophy"),
          pills, card, list, status, nav],
      };
    }

    function update(game) {
      queueMicrotask(U.holdFocus(box));     // if a redraw replaces the control that has the focus, give it back
      const ready = game.holes.length && game.players.length;
      const next = !ready ? `empty ${game.holes.length ? "players" : "holes"}`
        : game.status === "planned" ? `planned ${game.holes.length} ${game.players.length}` : `round ${game.status}`;
      if (next !== stage) {
        stage = next;
        round = null;
        if (!ready) {
          U.fill(box, h("div", { class: "pg-card" }, U.empty("flag", "Not ready to play yet",
            !game.holes.length ? "Add the bars and drinks for this course first." : "Add the players first.",
            U.button("Open setup", { kind: "primary", icon: "sliders", onclick: () => state.go("setup") }))));
        } else if (game.status === "planned") {
          U.fill(box, h("div", { class: "pg-big-action" },
            h("h2", {}, "Ready to tee off?"),
            h("p", {}, `${U.plural(game.holes.length, "hole")} and ${U.plural(game.players.length, "player")}. `
              + "Anyone signed in can keep score for anyone."),
            U.button("Start the round", { kind: "primary", block: true, icon: "play", onclick: () => setStatus(state, "live") })));
        } else {
          round = roundParts(game.status === "live");
          U.fill(box, round.parts);
        }
      }
      if (round) round.update(game);
    }
    return { update, destroy() {} };
  }

  // --- Board ---------------------------------------------------------------------------
  function winnerCard(game, table) {
    const started = table.filter((r) => r.started);
    if (game.status !== "finished" || !started.length) return null;
    const winners = started.filter((r) => r.rank === 1).map((r) => r.name);
    const last = started[started.length - 1];
    const names = winners.length > 2 ? `${winners.slice(0, -1).join(", ")} and ${winners[winners.length - 1]}`
      : winners.join(" and ");
    return h("section", { class: "pg-winner-card" }, U.icon("trophy"),
      h("h2", {}, winners.length > 1 ? `${names} tie for the win` : `${names} wins`),
      h("p", {}, `${U.toPar(started[0].to_par)} to par, ${U.plural(started[0].total, "stroke")}`),
      started.length > 1 && last.rank !== 1 && game.forfeit ? h("p", {}, `Forfeit for ${last.name}: ${game.forfeit}`) : null);
  }

  function scorecard(state, game, table) {
    const live = game.status === "live";
    const byId = new Map(table.map((r) => [r.player_id, r]));
    const roundPens = (player) => S.penaltiesOf(game, player.id, null).reduce((n, p) => n + p.strokes, 0);
    const anyRound = game.players.some((p) => S.penaltiesOf(game, p.id, null).length);
    const cellFor = (player, hole) => {
      const cell = S.scoreOf(game, player.id, hole.id);
      const strokes = cell ? cell.strokes : null;
      const pens = S.penaltiesOf(game, player.id, hole.id).reduce((n, p) => n + p.strokes, 0);
      const inner = [
        h("span", { class: "pg-sc-score " + U.scoreTone(strokes, hole.par) }, strokes === null ? "·" : String(strokes)),
        pens ? h("span", { class: "pg-sc-pen" + (pens < 0 ? " reward" : "") }, U.signed(pens)) : null,
      ];
      return h("td", {}, h("button", { type: "button", "aria-label": `${player.name}, hole ${game.holes.indexOf(hole) + 1}: `
        + (strokes === null ? "no score" : `${strokes}`), onclick: () => scoreSheet(state, player.id, hole.id) }, inner));
    };
    const foot = (label, value, cls) => h("tr", { class: cls || null }, h("th", { class: "pg-sc-hole", scope: "row" }, label),
      h("td", {}, cls === "total" ? String(game.holes.reduce((n, x) => n + x.par, 0)) : ""),
      game.players.map((p) => h("td", {}, value(byId.get(p.id), p))));
    return h("div", { class: "pg-scroll" }, h("table", { class: "pg-scorecard" + (live ? "" : " pg-readonly") },
      h("thead", {}, h("tr", {}, h("th", { class: "pg-sc-hole", scope: "col" }, "Hole"), h("th", { scope: "col" }, "Par"),
        game.players.map((p) => h("th", { scope: "col" }, h("span", { class: "pg-sc-name" }, U.avatar(p.name, "sm"),
          h("span", {}, p.name)))))),
      h("tbody", {}, game.holes.map((hole, i) => h("tr", {},
        h("th", { class: "pg-sc-hole", scope: "row" }, h("span", {}, h("b", {}, String(i + 1)), holeTitle(hole, i + 1)),
          hole.drink ? h("small", {}, hole.drink) : null),
        h("td", {}, String(hole.par)),
        game.players.map((p) => cellFor(p, hole))))),
      h("tfoot", {},
        anyRound ? foot("Round penalties", (row, p) => { const n = roundPens(p); return n ? U.signed(n) : ""; }) : null,
        foot("Total", (row) => (row.started ? String(row.total) : "–"), "total"),
        foot("To par", (row) => (row.started ? U.toPar(row.to_par) : "–")))));
  }

  function boardTab(box, state) {
    function update(game) {
      const old = box.querySelector(".pg-scroll");
      const scroll = old ? old.scrollLeft : 0;
      if (!game.players.length) {
        U.fill(box, h("div", { class: "pg-card" }, U.empty("trophy", "No players yet", "Add the players and the board fills in.",
          U.button("Open setup", { kind: "primary", icon: "sliders", onclick: () => state.go("setup") }))));
        return;
      }
      // Built first and put on the page in one step, so the page never stands half empty.
      const parts = [];
      const table = S.standings(game);
      parts.push(winnerCard(game, table));
      parts.push(h("section", { class: "pg-card pg-card-flush" },
        h("ol", { class: "pg-ranks" }, table.map((row) => h("li", {},
          h("button", { type: "button", class: "pg-rank-row" + (row.rank === 1 ? " lead" : ""),
            onclick: () => playerSheet(state, row.player_id) },
          h("span", { class: "pg-rank" }, row.rank === 1 ? U.icon("trophy") : (row.rank ? `${row.tied ? "T" : ""}${row.rank}` : "–")),
          U.avatar(row.name),
          h("span", { class: "pg-row-main wrap" }, h("strong", {}, row.name),
            h("small", {}, row.started
              ? [row.played === game.holes.length ? "All holes played" : `Thru ${row.played}`, U.plural(row.total, "stroke"),
                row.penalties ? `penalties ${U.signed(row.penalties)}` : null].filter(Boolean).join(" · ")
              : "Not started")),
          h("span", { class: "pg-topar pg-tone-" + (row.started ? (row.to_par < 0 ? "under" : row.to_par > 0 ? "over" : "par") : "none") },
            row.started ? U.toPar(row.to_par) : "–")))))));
      if (game.holes.length) {
        parts.push(h("section", { class: "pg-card pg-card-flush" }, h("h2", {}, "Scorecard"), scorecard(state, game, table),
          h("p", { class: "pg-legend" }, h("span", {}, h("i", {}), "under par"), h("span", {}, h("i", { class: "over" }), "over par"),
            h("span", {}, "small numbers are penalties"))));
        if (game.status !== "planned") parts.push(tabCard(state, game));
      }
      if (game.forfeit && game.status !== "finished") {
        parts.push(h("p", { class: "pg-hint" }, `Forfeit for last place: ${game.forfeit}`));
      }
      U.fill(box, parts);
      const wide = box.querySelector(".pg-scroll");
      if (wide) wide.scrollLeft = scroll;
    }
    return { update, destroy() {} };
  }

  // --- Map -----------------------------------------------------------------------------
  function mapTab(box, state) {
    const holder = h("div", {});
    const locate = U.iconButton("locate", "Show where I am", { kind: "pg-map-locate" });
    const mapBox = h("div", { class: "pg-map-box" }, holder, locate);
    const list = h("div", { class: "pg-stack" });
    box.append(mapBox, list);
    let map = null;
    let fittedFor = "";
    locate.addEventListener("click", () => {
      if (!map) return;
      map.locate().then((here) => map.setView(here, 16), (err) => ui.toast(err.message, "error"));
    });

    function update(game) {
      const places = game.holes.filter(located);
      mapBox.classList.toggle("pg-hidden", !places.length);
      if (places.length && !map) {
        map = App.map.create(holder);
        map.onPinClick((pin) => { state.holeId = pin.id; lastHole.set(game.id, pin.id); state.draw(); });
      }
      const current = game.holes.find((x) => x.id === state.holeId) || game.holes[S.currentHoleIndex(game)];
      if (map) {
        const key = places.map((x) => `${x.id}:${x.lat},${x.lng}`).join("|");
        map.setRoute(places);
        map.setPins(game.holes.map((hole, i) => (located(hole) ? { id: hole.id, lat: hole.lat, lng: hole.lng, label: i + 1,
          title: `Hole ${i + 1}: ${holeTitle(hole, i + 1)}`,
          kind: game.status !== "planned" && S.holeDone(game, hole) ? "done" : "hole",
          active: !!current && current.id === hole.id } : null)).filter(Boolean), { fit: key !== fittedFor });
        fittedFor = key;
      }
      Core.clear(list);
      if (!game.holes.length) {
        list.append(h("div", { class: "pg-card" }, U.empty("map", "No course yet", "Add holes in Setup and they show up here.",
          U.button("Open setup", { kind: "primary", icon: "sliders", onclick: () => state.go("setup") }))));
        return;
      }
      if (!places.length) {
        list.append(U.notice("None of these bars has a place on the map yet. Give them one on the Bars tab.", "info", "map"));
      }
      let total = 0;
      let previous = null;
      const rows = game.holes.map((hole, i) => {
        let leg = null;
        if (located(hole) && previous) {
          const meters = App.map.distanceMeters(previous, hole);
          total += meters;
          leg = h("span", { class: "pg-leg" + (meters > FAR_METERS ? " far" : "") }, U.icon("walk"),
            `${U.distance(meters)}, about ${U.walkMinutes(meters)} min on foot`);
        }
        if (located(hole)) previous = hole;
        return h("li", {},
          h("span", { class: "pg-num-pill" + (current && current.id === hole.id ? " on" : "") }, String(i + 1)),
          h("span", { class: "pg-row-main" }, h("strong", {}, holeTitle(hole, i + 1)),
            h("small", {}, located(hole) ? (hole.address || "On the map") : "Not on the map yet")),
          located(hole) ? h("a", { class: "pg-icon-btn", href: App.map.directionsUrl(hole), target: "_blank", rel: "noopener",
            "aria-label": `Directions to ${holeTitle(hole, i + 1)}`, title: "Directions" }, U.icon("external")) : h("span", {}),
          leg);
      });
      list.append(h("section", { class: "pg-card pg-card-flush" }, h("ol", { class: "pg-route" }, rows)));
      if (total) {
        list.append(h("p", { class: "pg-hint" },
          `The whole route is about ${U.distance(total)}: ${U.walkMinutes(total)} minutes of walking, before the drinks slow you down.`));
      }
    }
    return { update, destroy() { if (map) map.destroy(); map = null; } };
  }

  // --- the screen ------------------------------------------------------------------------
  Core.router.add("/games/:id", {
    title: "Game",
    access: "user",
    render(view, { id }) {
      const head = h("header", { class: "pg-game-head" });
      const notices = h("div", { class: "pg-stack" });
      const tabs = U.segmented({ options: TABS, value: "play", label: "Sections", className: "pg-game-tabs",
        onChange: (value) => state.go(value) });
      const tabBar = h("div", { class: "pg-tabs pg-hidden" }, tabs);
      const content = h("div", { class: "pg-stack" }, h("p", { class: "pg-loading" }, "Loading…"));
      view.append(h("div", { class: "pg-stack" }, head, notices, tabBar, content));

      let mounted = null;      // { name, tab }
      const state = {
        id, view: null, sheet: null, tab: lastTab.get(id) || null, holeId: lastHole.get(id) || null,
        go(tab) { state.tab = tab; lastTab.set(id, tab); state.draw(); window.scrollTo(0, 0); },
        draw() { draw(state.view, null); },
      };
      const makers = { play: playTab, board: boardTab, map: mapTab,
        setup: (box, st) => App.setup.tab(box, st, { setStatus: (status) => setStatus(st, status), remove: () => removeGame(st) }) };

      function unmount() {
        if (mounted) mounted.tab.destroy();
        mounted = null;
      }

      // The header and the notices are only rebuilt when they say something new,
      // so a score tap leaves everything above the list alone.
      let headKey = null;
      let noticeKey = null;
      const setHead = (key, build) => { if (key !== headKey) { headKey = key; U.fill(head, build()); } };
      const setNotice = (text) => { if (text !== noticeKey) { noticeKey = text; U.fill(notices, text ? U.notice(text, "warn") : null); } };
      const plainHead = () => setHead("plain", () => [
        h("a", { class: "pg-back", href: "#/", "aria-label": "Back to games" }, U.icon("left")), h("h1", {}, "Game")]);

      // Make a change without moving the page: what is under a finger stays under it.
      // The section's top edge is put back where it was, whether the page lost its
      // place or something above the section (a notice) came or went.
      function inPlace(change) {
        const scrolled = window.scrollY > 0;
        const top = content.getBoundingClientRect().top;
        change();
        const moved = content.getBoundingClientRect().top - top;
        if (scrolled && Math.abs(moved) >= 1) window.scrollBy(0, moved);
      }

      function draw(result, err) {
        if (!result) {
          if (state.view && state.view.game && mounted) {
            // The game is on the screen: leave it there and say what went wrong.
            const message = err ? ui.errorMessage(err) : "Couldn't load the latest changes.";
            inPlace(() => setNotice(message));
            if (err) console.info("game redraw failed", err);
            return;
          }
          unmount();
          tabBar.classList.add("pg-hidden");
          plainHead();
          setNotice("");
          Core.clear(content).append(U.notice(err ? ui.errorMessage(err) : "Loading…", "warn"),
            U.button("Try again", { icon: "undo", onclick: () => watcher.refresh() }));
          return;
        }
        state.view = result;
        const game = result.game;
        if (!game) {
          unmount();
          if (state.sheet) state.sheet.close();
          tabBar.classList.add("pg-hidden");
          plainHead();
          setNotice("");
          Core.clear(content).append(h("div", { class: "pg-card" }, U.empty("flag", "This game is gone",
            "It was deleted, or the link is wrong.", h("a", { class: "pg-btn pg-btn-primary", href: "#/" }, "Back to games"))));
          return;
        }
        if (!state.tab) state.tab = defaultTab(game);
        const show = () => {
          if (document.title !== `${game.title} · ${APP_INFO.shortName}`) document.title = `${game.title} · ${APP_INFO.shortName}`;
          const status = STATUS[game.status] || STATUS.planned;
          setHead(JSON.stringify([game.title, game.status]), () => [
            h("a", { class: "pg-back", href: "#/", "aria-label": "Back to games" }, U.icon("left")),
            h("h1", {}, game.title),
            h("span", { class: "pg-chip" + status.tone }, status.label),
            U.iconButton("more", "More", { onclick: () => gameMenu(state) })]);
          setNotice(!result.offline ? "" : result.pending
            ? "Offline. Your changes are saved on this phone and sync when you're back." : "Offline: showing the last copy.");
          tabBar.classList.remove("pg-hidden");
          tabs.select(state.tab);
          if (!mounted || mounted.name !== state.tab) {
            unmount();
            Core.clear(content);
            mounted = { name: state.tab, tab: makers[state.tab](content, state) };
          }
          mounted.tab.update(game);
          if (state.sheet) state.sheet.redraw();
        };
        // A redraw of the section that is already up is no reason for the page to move.
        if (mounted && mounted.name === state.tab) inPlace(show);
        else show();
      }

      const watcher = S.watchGame(id, draw);
      return () => {
        watcher.stop();
        S.flushDrafts();
        if (state.sheet) state.sheet.close();
        unmount();
      };
    },
  });
})();
