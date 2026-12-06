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
      Core.clear(list).append(...mine.map((pen) => h("li", { class: pen.strokes < 0 ? "reward" : null },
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
      Core.clear(chips).append(...rules.map((rule) => h("button", { type: "button",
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
      Core.clear(now);
      if (strokes !== null) now.append(h("strong", { class: "pg-tone-" + U.scoreTone(strokes, hole.par) }, String(strokes)));
      now.append(h("span", {}, strokes === null ? "No score yet" : U.scoreName(strokes, hole.par)));
      where.textContent = `${holeTitle(hole, number)} · par ${hole.par}${hole.drink ? ` · ${hole.drink}` : ""}`;
      const top = Math.max(10, hole.par + 4, strokes || 0);
      const refocus = U.holdFocus(pad);
      Core.clear(pad).append(...Array.from({ length: top }, (_, i) => i + 1).map((n) => h("button", { type: "button",
        class: (n === hole.par ? "par" : "") + (n === strokes ? " on" : ""), "aria-pressed": n === strokes ? "true" : "false",
        "aria-label": `${n} ${n === 1 ? "stroke" : "strokes"}`, onclick: () => set(n) }, String(n))));
      refocus();
      clear.classList.toggle("pg-hidden", strokes === null || !live);
      penalties.update(game);
      note.readOnly = !live;
      if (document.activeElement !== note) note.value = cell ? cell.note : "";
      Core.clear(locked);
      if (!live) {
        locked.append(U.notice(game.status === "finished" ? "This round is finished. Reopen it to change scores."
          : "Scores open up when the round starts.", "info", "clock"));
      }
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
      Core.clear(people).append(...options.map((o) => h("button", { type: "button",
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
      Core.clear(summary).append(
        h("span", { class: "pg-chip accent" }, row.started ? `${U.toPar(row.to_par)} to par` : "Not started"),
        h("span", { class: "pg-chip" }, U.plural(row.strokes, "stroke")),
        row.penalties ? h("span", { class: "pg-chip " + (row.penalties > 0 ? "bad" : "good") },
          `penalties ${U.signed(row.penalties)}`) : null,
        h("span", { class: "pg-chip" }, `${row.played} of ${U.plural(game.holes.length, "hole")}`));
      Core.clear(holes).append(...game.holes.map((hole, i) => {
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

  function stepper(state, game, player, hole, strokes) {
    let current = strokes;       // counts on by itself, so fast taps never wait for a redraw
    const out = h("output", { class: "pg-stepper-value" });
    const less = U.iconButton("minus", `One less for ${player.name}`, { kind: "pg-stepper-btn" });
    const more = U.iconButton("plus", `One more for ${player.name}`, { kind: "pg-stepper-btn" });
    const number = game.holes.indexOf(hole) + 1;
    const show = () => {
      out.textContent = current === null ? "–" : String(current);
      out.className = "pg-stepper-value pg-tone-" + U.scoreTone(current, hole.par);
      less.disabled = current === null;
      more.disabled = current !== null && current >= 99;
    };
    const set = (next) => {
      current = next;
      show();
      U.vibrate();
      S.scoreSoon(game.id, player.id, hole.id, next,
        next === null ? `Clear ${player.name}'s score on hole ${number}` : `${player.name}: ${next} on hole ${number}`);
    };
    less.addEventListener("click", () => set(current === null || current <= 1 ? null : current - 1));
    more.addEventListener("click", () => set(current === null ? 1 : current + 1));
    show();
    return h("div", { class: "pg-stepper", role: "group", "aria-label": `${player.name}'s strokes` }, less, out, more);
  }

  // One small chip on the hole card: tap it to say what the drinks cost and who paid.
  function tabChip(state, game, hole) {
    const row = S.tabOf(game).rows.find((r) => r.hole.id === hole.id);
    const text = tabText(row);
    return h("button", { type: "button", class: "pg-chip pg-tab-chip" + (text ? " set" : ""),
      "aria-label": `Tab for hole ${row.number}: ${text || "not added yet"}`, onclick: () => tabSheet(state, hole.id) },
    U.icon("receipt"), text || "Add the tab");
  }

  function playTab(page, state) {
    let shownHole = null;
    // A redraw builds the new screen off the page and swaps it in at once. The page is never
    // empty or short in between, so it keeps its place: emptying it first sent iPhones back to
    // the top after every + or −.
    function update(game) {
      const strip = page.querySelector(".pg-holes");
      const scroll = strip ? strip.scrollLeft : null;
      const top = window.scrollY;
      queueMicrotask(U.holdFocus(page));    // after this redraw, give the focus back to the same control
      const box = document.createDocumentFragment();
      const settle = fill(box, game, scroll);
      page.replaceChildren(box);
      if (settle) settle();
      if (Math.abs(window.scrollY - top) > 1) window.scrollTo(0, top);
    }
    function fill(box, game, scroll) {
      if (!game.holes.length || !game.players.length) {
        box.append(h("div", { class: "pg-card" }, U.empty("flag", "Not ready to play yet",
          !game.holes.length ? "Add the bars and drinks for this course first." : "Add the players first.",
          U.button("Open setup", { kind: "primary", icon: "sliders", onclick: () => state.go("setup") }))));
        return;
      }
      if (game.status === "planned") {
        box.append(h("div", { class: "pg-big-action" },
          h("h2", {}, "Ready to tee off?"),
          h("p", {}, `${U.plural(game.holes.length, "hole")} and ${U.plural(game.players.length, "player")}. `
            + "Anyone signed in can keep score for anyone."),
          U.button("Start the round", { kind: "primary", block: true, icon: "play", onclick: () => setStatus(state, "live") })));
        return;
      }
      const live = game.status === "live";
      let index = game.holes.findIndex((x) => x.id === state.holeId);
      if (index === -1) index = S.currentHoleIndex(game);
      const hole = game.holes[index];
      state.holeId = hole.id;
      const pick = (id) => { state.holeId = id; lastHole.set(game.id, id); state.draw(); };

      if (!live) {
        box.append(U.notice("This round is finished. Reopen it from the ⋯ menu to change scores.", "info", "trophy"));
      }
      const pills = h("nav", { class: "pg-holes", "aria-label": "Holes" }, game.holes.map((x, i) =>
        h("button", { type: "button", class: "pg-hole-pill" + (x.id === hole.id ? " on" : "") + (S.holeDone(game, x) ? " done" : ""),
          "aria-label": `Hole ${i + 1}, ${holeTitle(x, i + 1)}`, "aria-current": x.id === hole.id ? "true" : null,
          onclick: () => pick(x.id) }, String(i + 1))));
      box.append(pills);

      box.append(h("section", { class: "pg-hole-card" },
        h("p", { class: "pg-kicker" }, `Hole ${index + 1} of ${game.holes.length}`),
        h("h2", {}, hole.bar_name || "No bar yet"),
        h("p", { class: "pg-drink" }, hole.drink || "Any drink"),
        h("div", { class: "pg-par" }, h("small", {}, "Par"), h("strong", {}, String(hole.par))),
        h("div", { class: "pg-hole-extra" }, hazards(hole),
          located(hole) ? h("a", { class: "pg-chip accent", href: App.map.directionsUrl(hole), target: "_blank", rel: "noopener" },
            U.icon("walk"), "Directions") : null,
          tabChip(state, game, hole),
          hole.note ? h("p", { class: "pg-note" }, hole.note) : null)));

      const table = new Map(S.standings(game).map((r) => [r.player_id, r]));
      let scored = 0;
      box.append(h("ul", { class: "pg-players" }, game.players.map((player) => {
        const cell = S.scoreOf(game, player.id, hole.id);
        const strokes = cell ? cell.strokes : null;
        if (strokes !== null) scored += 1;
        const row = table.get(player.id);
        const pens = S.penaltiesOf(game, player.id, hole.id);
        return h("li", {},
          h("button", { type: "button", class: "pg-player-main", "aria-label": `${player.name}: penalties, rewards and notes`,
            onclick: () => scoreSheet(state, player.id, hole.id) },
          U.avatar(player.name),
          h("span", { class: "pg-player-text" }, h("strong", {}, player.name),
            h("small", {},
              h("span", {}, row.started ? `${U.toPar(row.to_par)} thru ${row.played}` : "Not started"),
              pens.map((p) => h("span", { class: "pen" + (p.strokes < 0 ? " reward" : "") }, `${U.signed(p.strokes)} ${p.label}`)),
              cell && cell.note ? h("span", {}, "· note") : null))),
          live ? stepper(state, game, player, hole, strokes)
            : h("span", { class: "pg-stepper-value pg-tone-" + U.scoreTone(strokes, hole.par) }, strokes === null ? "–" : String(strokes)));
      })));

      const last = index === game.holes.length - 1;
      box.append(h("p", { class: "pg-hole-status" }, `${scored} of ${game.players.length} scored on this hole`
        + (live ? " · tap a name for penalties and notes" : "")));
      box.append(h("div", { class: "pg-hole-nav" },
        U.button(index === 0 ? "First hole" : `Hole ${index}`, { icon: "left", disabled: index === 0,
          onclick: () => pick(game.holes[index - 1].id) }),
        last && live
          ? U.button("Finish the round", { kind: "primary", icon: "trophy", onclick: () => setStatus(state, "finished") })
          : U.button(last ? "Last hole" : `Hole ${index + 2}`, { kind: scored === game.players.length ? "primary" : "soft",
            icon: "right", disabled: last, onclick: () => pick(game.holes[index + 1].id) })));

      // Once it is on the page: keep the hole strip where it was; when the hole changes, bring
      // its pill into view.
      const same = shownHole === hole.id && scroll !== null;
      shownHole = hole.id;
      return () => {
        if (same) { pills.scrollLeft = scroll; return; }
        const on = pills.querySelector(".on");
        if (on) pills.scrollLeft = Math.max(0, on.offsetLeft - pills.clientWidth / 2 + on.offsetWidth / 2);
      };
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
      Core.clear(box);
      if (!game.players.length) {
        box.append(h("div", { class: "pg-card" }, U.empty("trophy", "No players yet", "Add the players and the board fills in.",
          U.button("Open setup", { kind: "primary", icon: "sliders", onclick: () => state.go("setup") }))));
        return;
      }
      const table = S.standings(game);
      const winner = winnerCard(game, table);
      if (winner) box.append(winner);
      box.append(h("section", { class: "pg-card pg-card-flush" },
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
        box.append(h("section", { class: "pg-card pg-card-flush" }, h("h2", {}, "Scorecard"), scorecard(state, game, table),
          h("p", { class: "pg-legend" }, h("span", {}, h("i", {}), "under par"), h("span", {}, h("i", { class: "over" }), "over par"),
            h("span", {}, "small numbers are penalties"))));
        box.querySelector(".pg-scroll").scrollLeft = scroll;
        if (game.status !== "planned") box.append(tabCard(state, game));
      }
      if (game.forfeit && game.status !== "finished") {
        box.append(h("p", { class: "pg-hint" }, `Forfeit for last place: ${game.forfeit}`));
      }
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

      function draw(result, err) {
        if (!result) {
          unmount();
          tabBar.classList.add("pg-hidden");
          Core.clear(head).append(h("a", { class: "pg-back", href: "#/", "aria-label": "Back to games" }, U.icon("left")),
            h("h1", {}, "Game"));
          Core.clear(notices);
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
          Core.clear(head).append(h("a", { class: "pg-back", href: "#/", "aria-label": "Back to games" }, U.icon("left")),
            h("h1", {}, "Game"));
          Core.clear(notices);
          Core.clear(content).append(h("div", { class: "pg-card" }, U.empty("flag", "This game is gone",
            "It was deleted, or the link is wrong.", h("a", { class: "pg-btn pg-btn-primary", href: "#/" }, "Back to games"))));
          return;
        }
        document.title = `${game.title} · ${APP_INFO.shortName}`;
        const status = STATUS[game.status] || STATUS.planned;
        Core.clear(head).append(
          h("a", { class: "pg-back", href: "#/", "aria-label": "Back to games" }, U.icon("left")),
          h("h1", {}, game.title),
          h("span", { class: "pg-chip" + status.tone }, status.label),
          U.iconButton("more", "More", { onclick: () => gameMenu(state) }));
        Core.clear(notices);
        if (result.offline) {
          notices.append(U.notice(result.pending ? "Offline. Your changes are saved on this phone and sync when you're back."
            : "Offline: showing the last copy.", "warn"));
        }
        if (!state.tab) state.tab = defaultTab(game);
        tabBar.classList.remove("pg-hidden");
        tabs.select(state.tab);
        if (!mounted || mounted.name !== state.tab) {
          unmount();
          Core.clear(content);
          mounted = { name: state.tab, tab: makers[state.tab](content, state) };
        }
        mounted.tab.update(game);
        if (state.sheet) state.sheet.redraw();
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
