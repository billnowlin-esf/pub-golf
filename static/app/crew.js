// Crew: who uses the app, how to invite more people, and the activity log
// anyone signed in can read. Also App.crew for other screens:
//   App.crew.describe(event)              -> { text, sub } a log event as a sentence
//   App.crew.history({ gameId, title })   opens a sheet with one game's history
(() => {
  const { h, ui } = Core;
  const U = App.util;

  // Remembered for the session, so coming back to Crew opens where you left off.
  let lastTab = "people";
  let lastScope = "";

  const SCOPES = [
    { value: "", label: "All" },
    { value: "games", label: "Games" },
    { value: "people", label: "People" },
    { value: "system", label: "System" },
  ];

  // Account names by id, from the last people list: for events that name another user.
  const userNames = new Map();
  function rememberUsers(users) {
    for (const user of users || []) userNames.set(user.id, user.display_name || user.username);
  }

  const inviteUrl = () => location.origin + "/#/register";

  // --- describing events -----------------------------------------------------------

  const has = (v) => v !== null && v !== undefined && v !== "";
  const quote = (s) => `“${s}”`;
  const possessive = (name) => (/s$/i.test(name) ? `${name}’` : `${name}’s`);
  const cap = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);
  const list = (items) => (items.length < 2 ? items.join("") : `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`);

  function holeText(d, withBar = true) {
    if (!has(d.hole)) return "";
    return `hole ${d.hole}` + (withBar && has(d.bar) ? ` (${d.bar})` : "");
  }

  function seasonLabel(value) {
    const seasons = (App.theme && App.theme.SEASONS) || [];
    const found = seasons.find((s) => s.value === value);
    return found ? found.label : String(value);
  }

  function someone(id) {
    return userNames.get(id) || "someone";
  }

  function valueText(v) {
    if (v === null || v === undefined) return "none";
    if (Array.isArray(v)) return v.map(valueText).join(", ");
    if (typeof v === "object") { try { return JSON.stringify(v); } catch (e) { return String(v); } }
    if (v === true) return "yes";
    if (v === false) return "no";
    return String(v);
  }

  // Anything without wording of its own: the event's name and everything in its detail.
  function fallback(event, skip) {
    const d = event.detail || {};
    const pairs = Object.keys(d).filter((k) => k !== "game_id" && !skip.has(k)).map((k) => `${k.replace(/_/g, " ")}: ${valueText(d[k])}`);
    return { text: cap(String(event.event || "event").replace(/_/g, " ")), extra: pairs.join(" · ") };
  }

  const GAME_FIELDS = { title: "name", play_date: "date", notes: "notes", forfeit: "forfeit", caddie: "caddie" };

  // event -> the sentence. d is event.detail. Return a string, or { text, extra }.
  const WORDING = {
    // games
    game_created: () => "Created the game",
    game_updated: (d) => {
      const changed = Array.isArray(d.changed) ? d.changed : [];
      if (changed.length === 1 && changed[0] === "title") return "Renamed the game";
      if (!changed.length) return "Updated the game";
      return `Changed the game’s ${list(changed.map((f) => GAME_FIELDS[f] || f.replace(/_/g, " ")))}`;
    },
    game_started: () => "Teed off",
    game_finished: () => "Finished the round",
    game_reopened: () => "Reopened the round",
    game_back_to_planning: () => "Moved the game back to planning",
    game_deleted: () => "Deleted the game",
    game_change_refused: (d) => `A change was refused: ${d.reason || "no reason given"}`,
    score_set: (d) => ({
      text: `${d.player} took ${d.strokes} on ${holeText(d)}` + (has(d.par) ? `, par ${d.par}` : ""),
      extra: has(d.note) ? quote(d.note) : "",
    }),
    score_noted: (d) => ({ text: `Wrote a note for ${d.player} on ${holeText(d, false)}`, extra: has(d.note) ? quote(d.note) : "" }),
    score_cleared: (d) => ({ text: `Cleared ${possessive(d.player)} score on ${holeText(d, false)}`, extra: has(d.note) ? quote(d.note) : "" }),
    penalty_added: (d) => ({
      text: `${d.player}: ${U.signed(Number(d.strokes) || 0)} ${d.penalty}` + (has(d.hole) ? ` (${holeText(d, false)})` : ""),
      extra: has(d.note) ? quote(d.note) : "",
    }),
    penalty_removed: (d) => `Took back ${possessive(d.player)} ${U.signed(Number(d.strokes) || 0)} ${d.penalty}`,
    player_added: (d) => `Added ${d.player}`,
    player_changed: (d) => (has(d.was) && d.was !== d.player ? `Renamed ${d.was} to ${d.player}` : `Updated ${d.player}`),
    player_removed: (d) => `Removed ${d.player}`,
    hole_added: (d) => `Added hole ${d.hole}` + (has(d.bar) ? `: ${d.bar}` : "") + (has(d.par) ? `, par ${d.par}` : ""),
    hole_changed: (d) => `Changed hole ${d.hole}` + (has(d.bar) ? `: ${d.bar}` : "") + (has(d.par) ? `, par ${d.par}` : ""),
    tab_set: (d) => `Tab for ${holeText(d)}: ` + [has(d.cents) ? U.money(Number(d.cents)) : null,
      has(d.payer) ? `${d.payer} paid` : null].filter(Boolean).join(", "),
    tab_cleared: (d) => `Cleared the tab for ${holeText(d)}`,
    hole_removed: (d) => `Removed hole ${d.hole}` + (has(d.bar) ? ` (${d.bar})` : ""),
    holes_reordered: () => "Changed the order of the holes",
    rule_added: (d) => `Added ${Number(d.strokes) < 0 ? "the reward" : "the penalty"} ${quote(d.rule)} (${U.signed(Number(d.strokes) || 0)})`,
    rule_changed: (d) => `Changed ${quote(d.rule)} to ${U.signed(Number(d.strokes) || 0)}`,
    rule_removed: (d) => `Removed ${quote(d.rule)} from the penalties`,
    // bars
    bar_added: (d) => `Added ${d.bar} to the bars`,
    bar_changed: (d) => (has(d.was) ? `Renamed the bar ${d.was} to ${d.bar}` : `Updated the bar ${d.bar}`),
    bar_deleted: (d) => `Removed ${d.bar} from the bars`,
    bar_change_refused: (d) => `A bar change was refused: ${d.reason || "no reason given"}`,
    // settings
    theme_changed: (d) => (d.theme === "none" ? "Turned the festive theme off" : `Switched the festive theme to ${seasonLabel(d.theme)}`),
    // people
    registered: () => "Joined",
    login: () => "Signed in",
    logout: () => "Signed out",
    login_failed: (d) => (d.known_user ? "Tried to sign in with the wrong password" : "Someone tried to sign in with an unknown username"),
    password_changed: () => "Changed their password",
    password_change_failed: () => "Tried to change their password, but the current one was wrong",
    signed_out_everywhere: () => "Signed out on every device",
    account_deleted: () => "An account was deleted",
    account_delete_failed: () => "Tried to delete their account, but the password was wrong",
    account_delete_refused: () => "Tried to delete the owner’s account",
    admin_granted: (d) => `Made ${someone(d.target_user_id)} an admin`,
    admin_revoked: (d) => `Took away ${possessive(someone(d.target_user_id))} admin rights`,
    owner_change_refused: () => "Tried to take away the owner’s admin rights",
    bootstrapped_owner: () => "Became the owner",
    bootstrap_failed: () => "Tried to become the owner with the wrong setup password",
    // system
    started: (d) => "The app started" + (has(d.version) ? ` (version ${d.version})` : ""),
    startup_failed: () => "The app failed to start",
    backup_failed: () => "A backup failed",
    bootstrap_password_still_set: () => "The owner setup password is still set on the server",
    rate_limited: () => "Too many requests at once, so some were turned away",
    outdated_client_refused: () => "An out-of-date copy of the app was asked to update",
    cross_origin_refused: () => "Refused a request from another website",
    database_reset: () => "The test database was reset",
    map_upstream_failed: () => "The map service didn’t answer",
  };

  // The sentence for an event, and a second line (the game, any note).
  //   options.inGame: leave the game's title out (the history sheet shows one game).
  function describe(event, options = {}) {
    const d = (event && event.detail) || {};
    let text = "";
    let extra = "";
    const words = event && WORDING[event.event];
    if (words) {
      try {
        const out = words(d);
        if (typeof out === "string") text = out;
        else if (out) { text = out.text; extra = out.extra || ""; }
      } catch (err) {
        text = "";
      }
    }
    if (!text || /\bundefined\b/.test(text)) {
      // No wording, or the detail wasn't what was expected: show it all instead.
      const fb = fallback(event || {}, new Set(["game"]));
      text = fb.text;
      extra = fb.extra;
    }
    const parts = [];
    if (!options.inGame && has(d.game)) parts.push(d.game);
    if (extra) parts.push(extra);
    return { text, sub: parts.join(" · ") };
  }

  // --- one row of the log ----------------------------------------------------------

  function whoOf(event) {
    if (event.who) return event.who;
    if (event.user_id) return "Someone";
    return ["auth", "account", "admin", "game", "bars", "settings"].includes(event.category) ? "Someone" : "System";
  }

  function logRow(event, inGame) {
    const { text, sub } = describe(event, { inGame });
    const who = whoOf(event);
    const level = event.level === "error" ? "bad" : event.level === "warning" ? "warn" : "";
    const face = who === "System"
      ? h("span", { class: "pg-avatar sm pg-log-system", "aria-hidden": "true" }, U.icon("phone"))
      : U.avatar(who, "sm");
    const time = h("time", { class: "pg-log-time", datetime: new Date(event.at * 1000).toISOString(),
      title: Core.formatTime(event.at), dataset: { at: String(event.at) } }, U.ago(event.at));
    return h("li", { class: "pg-log-item" + (level ? " pg-log-" + level : ""), dataset: { eventId: String(event.id) } },
      h("div", { class: "pg-row pg-log-row" },
        face,
        h("span", { class: "pg-row-main wrap" },
          h("strong", {}, text),
          h("small", {},
            level ? h("span", { class: "pg-chip pg-log-level " + level }, level === "bad" ? "Error" : "Warning") : null,
            h("span", { class: "pg-log-who" }, who), sub ? ` · ${sub}` : "", " · ", time))));
  }

  // --- a pageable, live list of events ---------------------------------------------
  // query: { scope, gameId }. Returns { el, stop }. Loads the first page right away.
  function logList({ scope, gameId, inGame, emptyTitle, emptyText }) {
    const notices = h("div", { class: "pg-log-notices" });
    const items = h("ul", { class: "pg-list pg-log" });
    const more = U.button("Show older", { kind: "soft", icon: "down", block: true, onclick: () => loadOlder() });
    const moreWrap = h("div", { class: "pg-log-more pg-hidden" }, more);
    const box = h("div", { class: "pg-log-box" }, h("p", { class: "pg-loading" }, "Loading…"));
    const el = h("div", { class: "pg-log-wrap" }, notices, box);
    const seen = new Set();
    let nextBefore = null;
    let stopped = false;
    let loaded = false;
    let busy = false;

    const path = (beforeId) => {
      const q = new URLSearchParams({ limit: "50" });
      if (scope) q.set("scope", scope);
      if (gameId) q.set("game_id", gameId);
      if (beforeId) q.set("before_id", String(beforeId));
      return "/api/crew/log?" + q.toString();
    };

    const setOffline = (offline) => {
      Core.clear(notices);
      if (offline) notices.append(U.notice("Offline: showing the last copy.", "warn"));
    };

    const showMore = () => {
      moreWrap.classList.toggle("pg-hidden", !nextBefore);
      more.disabled = false;
    };

    const drawEmpty = () => {
      if (items.children.length) return;
      Core.clear(box).append(U.empty("clock", emptyTitle || "Nothing here yet", emptyText));
    };

    const showError = (err) => {
      Core.clear(notices);
      Core.clear(box).append(h("div", { class: "pg-stack" }, U.notice(ui.errorMessage(err), "warn"),
        h("div", { class: "pg-actions" }, U.button("Try again", { kind: "soft", icon: "undo", onclick: () => first() }))));
    };

    async function first() {
      if (busy) return;
      busy = true;
      Core.clear(box).append(h("p", { class: "pg-loading" }, "Loading…"));
      try {
        const { data, fromCache } = await Core.api.get(path());
        if (stopped) return;
        seen.clear();
        Core.clear(items);
        for (const event of data.events) { seen.add(event.id); items.append(logRow(event, inGame)); }
        nextBefore = data.next_before_id;
        loaded = true;
        setOffline(fromCache);
        Core.clear(box).append(items, moreWrap);
        showMore();
        drawEmpty();
      } catch (err) {
        if (!stopped) showError(err);
      } finally {
        busy = false;
      }
    }

    async function loadOlder() {
      if (busy || !nextBefore) return;
      busy = true;
      more.disabled = true;
      try {
        const { data, fromCache } = await Core.api.get(path(nextBefore));
        if (stopped) return;
        for (const event of data.events) {
          if (seen.has(event.id)) continue;
          seen.add(event.id);
          items.append(logRow(event, inGame));
        }
        nextBefore = data.next_before_id;
        if (fromCache) setOffline(true);
      } catch (err) {
        if (!stopped) ui.toast(ui.errorMessage(err), "error");
      } finally {
        busy = false;
        if (!stopped) showMore();
      }
    }

    // New events go on top; pages already loaded stay. Keeps what's on screen still.
    async function refresh() {
      if (busy || stopped) return;
      if (!loaded) { first(); return; }
      busy = true;
      try {
        const { data, fromCache } = await Core.api.get(path());
        if (stopped) return;
        setOffline(fromCache);
        const fresh = data.events.filter((event) => !seen.has(event.id));
        if (!fresh.length) return;
        const newestKnown = Math.max(0, ...seen);
        if (data.next_before_id && data.events.every((event) => event.id > newestKnown)) {
          // More happened than one page holds: start again from the top.
          busy = false;
          await first();
          return;
        }
        const scroller = el.closest(".pg-sheet-body");
        const top = items.getBoundingClientRect().top;
        const before = items.offsetHeight;
        const rows = fresh.map((event) => { seen.add(event.id); return logRow(event, inGame); });
        if (items.parentNode !== box) Core.clear(box).append(items, moreWrap);
        items.prepend(...rows);
        showMore();
        // If the list's top is scrolled away, keep the rows being read where they were.
        if (top < 0) {
          const delta = items.offsetHeight - before;
          if (scroller) scroller.scrollTop += delta;
          else window.scrollBy(0, delta);
        }
      } catch (err) {
        // Quiet: the list on screen is still right, just not the newest.
      } finally {
        busy = false;
      }
    }

    const soon = U.debounce(() => refresh(), 800);
    const offs = ["live:game", "live:resync", "live:bars"].map((name) => Core.on(name, (detail) => {
      if (gameId && name === "live:game" && detail && detail.id && detail.id !== gameId) return;
      if (gameId && name === "live:bars") return;
      soon();
    }));
    if (!gameId) offs.push(Core.on("live:theme", () => soon()));
    // "5 min ago" moves on by itself.
    const tick = setInterval(() => {
      for (const time of items.querySelectorAll("time[data-at]")) time.textContent = U.ago(Number(time.dataset.at));
    }, 60000);

    first();
    return {
      el,
      stop() { stopped = true; soon.cancel(); clearInterval(tick); offs.forEach((off) => off()); },
    };
  }

  // --- people ------------------------------------------------------------------------

  function showQr(url) {
    U.sheet({
      title: "Scan to join",
      className: "pg-crew-qr-sheet",
      render(body) {
        let code = null;
        try {
          code = App.qr.svg(url, { size: 260, margin: 4, label: "QR code for the invite link" });
        } catch (err) {
          code = null;
        }
        body.append(
          code ? h("div", { class: "pg-crew-qr" }, code) : U.notice("This link is too long for a QR code. Share it instead.", "warn"),
          h("p", { class: "pg-crew-link" }, url),
          h("p", { class: "pg-hint pg-crew-center" }, "Point a phone camera at this."));
      },
    });
  }

  function inviteCard() {
    const url = inviteUrl();
    const copy = async () => {
      if (await U.copyText(url)) ui.toast("Link copied.");
      else ui.toast("Couldn't copy. Press and hold the link to copy it.", "error");
    };
    const share = async () => {
      try {
        await U.share({ title: APP_INFO.name, text: "Join our pub golf crew", url });
      } catch (err) {
        ui.toast(ui.errorMessage(err), "error");
      }
    };
    return h("section", { class: "pg-card pg-crew-invite" },
      h("h2", {}, U.icon("plus"), "Invite people"),
      h("div", { class: "pg-stack" },
        h("p", { class: "pg-crew-lead" }, "Anyone with the link can make their own account and join in."),
        h("p", { class: "pg-crew-link" }, url),
        h("div", { class: "pg-crew-invite-actions" },
          U.button("Share invite", { kind: "primary", icon: "share", onclick: share }),
          U.button("Copy link", { kind: "soft", icon: "copy", onclick: copy }),
          U.button("Show QR code", { kind: "soft", icon: "qr", onclick: () => showQr(url) }))));
  }

  function personRow(user, me) {
    const name = user.display_name || user.username;
    const chips = [];
    if (me && user.id === me.id) chips.push(h("span", { class: "pg-chip accent" }, "You"));
    if (user.is_admin) chips.push(h("span", { class: "pg-chip" }, "Admin"));
    const games = Number(user.games) || 0;
    return h("li", {}, h("div", { class: "pg-row" },
      U.avatar(name),
      h("span", { class: "pg-row-main" },
        h("strong", {}, name),
        h("small", {}, `@${user.username}` + (games ? ` · ${U.plural(games, "game")}` : ""))),
      chips.length ? h("span", { class: "pg-row-end pg-crew-chips" }, chips) : null));
  }

  function nameRow(entry) {
    const games = Number(entry.games) || 0;
    return h("li", {}, h("div", { class: "pg-row" },
      U.avatar(entry.name),
      h("span", { class: "pg-row-main" },
        h("strong", {}, entry.name),
        h("small", {}, games ? `Played ${U.plural(games, "game")}` : "No games yet"))));
  }

  function peoplePanel() {
    const body = h("div", { class: "pg-stack" }, h("p", { class: "pg-loading" }, "Loading…"));
    const el = h("div", { class: "pg-stack" }, inviteCard(), body);
    let stopped = false;

    async function load() {
      Core.clear(body).append(h("p", { class: "pg-loading" }, "Loading…"));
      let result;
      try {
        result = await App.store.people({ refresh: true });
      } catch (err) {
        if (stopped) return;
        Core.clear(body).append(U.notice(ui.errorMessage(err), "warn"),
          h("div", { class: "pg-actions" }, U.button("Try again", { kind: "soft", icon: "undo", onclick: load })));
        return;
      }
      if (stopped) return;
      rememberUsers(result.users);
      const me = Core.session.user;
      const users = result.users || [];
      const guests = (result.names || []).filter((n) => n.user_id === null || n.user_id === undefined);
      Core.clear(body);
      if (result.offline) body.append(U.notice("Offline: showing the last copy.", "warn"));
      body.append(h("section", { class: "pg-card pg-card-flush" },
        h("h2", {}, "Everyone with an account", h("span", { class: "pg-count" }, String(users.length))),
        users.length
          ? h("ul", { class: "pg-list" }, users.map((user) => personRow(user, me)))
          : h("p", { class: "pg-hint pg-crew-pad" }, "No one yet.")));
      if (guests.length) {
        body.append(h("section", { class: "pg-card pg-card-flush" },
          h("h2", {}, "Played without an account", h("span", { class: "pg-count" }, String(guests.length))),
          h("ul", { class: "pg-list" }, guests.map(nameRow)),
          h("p", { class: "pg-hint pg-crew-pad pg-crew-foot" },
            "Got an account now? Link the player to it from the game’s Setup.")));
      }
    }

    load();
    return { el, stop() { stopped = true; } };
  }

  // --- activity ------------------------------------------------------------------------

  function activityPanel() {
    const holder = h("div", {});
    let current = null;
    const scopeBar = h("div", { class: "pg-chips pg-log-scope", role: "group", "aria-label": "Show" });
    const drawScopes = () => {
      Core.clear(scopeBar).append(...SCOPES.map((s) => {
        const on = s.value === lastScope;
        return h("button", { type: "button", class: "pg-chip" + (on ? " accent" : ""), "aria-pressed": on ? "true" : "false",
          onclick: () => {
            if (on) return;
            lastScope = s.value;
            drawScopes();
            start();
          } }, s.label);
      }));
    };
    const empties = {
      "": "What people do in the app shows up here.",
      games: "Games, bars and theme changes show up here.",
      people: "Sign-ups, sign-ins and account changes show up here.",
      system: "Server starts and problems show up here.",
    };
    function start() {
      if (current) current.stop();
      current = logList({ scope: lastScope, emptyText: empties[lastScope] });
      Core.clear(holder).append(h("section", { class: "pg-card pg-card-flush pg-log-card" }, current.el));
    }
    // People need names for "Made Seamus an admin": fetch them quietly if we don't have them.
    if (!userNames.size) App.store.people({ refresh: false }).then((r) => rememberUsers(r.users)).catch(() => {});
    drawScopes();
    start();
    return { el: h("div", { class: "pg-stack" }, scopeBar, holder), stop() { if (current) current.stop(); } };
  }

  // --- the screen ------------------------------------------------------------------------

  Core.router.add("/crew", {
    title: "Crew",
    access: "user",
    nav: { label: "Crew", order: 20 },
    render(view) {
      let panel = null;
      const holder = h("div", {});
      const show = (tab) => {
        lastTab = tab;
        if (panel) panel.stop();
        panel = tab === "activity" ? activityPanel() : peoplePanel();
        Core.clear(holder).append(panel.el);
      };
      const tabs = U.segmented({
        options: [{ value: "people", label: "People", icon: "users" }, { value: "activity", label: "Activity", icon: "clock" }],
        value: lastTab, label: "Crew", className: "pg-crew-tabs", onChange: (value) => { if (value !== lastTab) show(value); },
      });
      view.append(h("div", { class: "pg-stack" },
        h("header", { class: "pg-head" }, h("h1", {}, "Crew")),
        tabs,
        holder));
      show(lastTab);
      return () => { if (panel) panel.stop(); };
    },
  });

  // One game's history, in a sheet.
  function history({ gameId, title } = {}) {
    let logs = null;
    return U.sheet({
      title: title || "History",
      className: "pg-log-sheet",
      onClose: () => { if (logs) logs.stop(); },
      render(body) {
        if (!gameId) {
          body.append(U.empty("clock", "Nothing has happened yet."));
          return;
        }
        logs = logList({ gameId, inGame: true, emptyTitle: "Nothing has happened yet.",
          emptyText: "Scores, penalties and changes to this game show up here." });
        body.append(logs.el);
      },
    });
  }

  App.crew = { describe, history };
})();
