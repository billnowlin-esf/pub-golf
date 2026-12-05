// Games: the round being played, the ones planned, and past scorecards.
// Also where a new game starts.
(() => {
  const { h, ui } = Core;
  const U = App.util;

  const STATUS = { planned: "Planned", live: "Live", finished: "Final" };

  function meta(game) {
    const parts = [];
    if (game.play_date) parts.push(U.formatDay(game.play_date));
    parts.push(U.plural(game.hole_count, "hole"));
    parts.push(U.plural(game.player_count, "player"));
    return parts.join(" · ");
  }

  function hero(game) {
    const bar = h("span", {});
    bar.style.width = `${game.hole_count ? Math.round((game.holes_played / game.hole_count) * 100) : 0}%`;
    return h("a", { class: "pg-hero", href: `#/games/${game.id}` },
      h("div", { class: "pg-hero-top" },
        h("span", { class: "pg-chip live" }, "Live"),
        game.unsynced ? h("span", { class: "pg-chip" }, U.icon("cloudOff"), "Not synced yet") : null),
      h("div", {},
        h("h2", {}, game.title),
        h("p", { class: "pg-hero-where" },
          `${game.holes_played} of ${U.plural(game.hole_count, "hole")} played · ${U.plural(game.player_count, "player")}`)),
      h("div", { class: "pg-progress" }, bar),
      game.leader
        ? h("div", { class: "pg-hero-foot" }, U.avatar(game.leader.name, "sm"), h("span", {}, `${game.leader.name} leads`),
          h("span", { class: "pg-topar" }, U.toPar(game.leader.to_par)))
        : h("div", { class: "pg-hero-foot" }, h("span", { class: "pg-hero-go" }, "Open the scorecard", U.icon("right"))));
  }

  function card(game) {
    const side = [];
    if (game.status === "finished" && game.leader) {
      side.push(h("span", { class: "pg-winner" }, U.icon("trophy"), `${game.leader.name} ${U.toPar(game.leader.to_par)}`));
    } else {
      side.push(h("span", { class: "pg-chip" + (game.status === "planned" ? " accent" : "") }, STATUS[game.status] || game.status));
    }
    if (game.unsynced) side.push(h("span", { class: "pg-chip warn" }, U.icon("cloudOff"), "Not synced"));
    return h("li", {}, h("a", { class: "pg-game-card", href: `#/games/${game.id}` },
      h("h3", {}, game.title),
      h("p", {}, meta(game)),
      game.bars.length ? h("p", {}, game.bars.join(", ") + (game.hole_count > game.bars.length ? "…" : "")) : null,
      h("div", { class: "pg-game-side" }, side)));
  }

  // Title, date, and what to start from. Makes the game and opens it.
  function newGame(games) {
    U.sheet({
      title: "New game",
      render(body, close) {
        const copyFrom = h("select", { name: "copy", "aria-label": "Start from" },
          h("option", { value: "" }, "A blank course"),
          games.map((g) => h("option", { value: g.id }, `Copy “${g.title}”`)));
        const withPlayers = h("input", { type: "checkbox", name: "players", checked: true });
        const playersRow = h("label", { class: "pg-toggle pg-hidden" }, withPlayers,
          h("span", {}, "Bring the players too", h("small", {}, "Everyone starts again at zero.")));
        copyFrom.addEventListener("change", () => playersRow.classList.toggle("pg-hidden", !copyFrom.value));
        const form = h("form", { class: "pg-form", novalidate: true },
          ui.field("Name", { name: "title", required: true, maxlength: 80, autocomplete: "off",
            placeholder: "Murphy’s birthday pub golf" }),
          ui.field("Date", { name: "play_date", type: "date", value: U.today() }),
          games.length ? h("div", { class: "core-field" }, h("label", {}, "Start from"), copyFrom) : null,
          games.length ? playersRow : null,
          h("div", { class: "pg-actions pg-actions-end" },
            U.button("Create game", { kind: "primary", type: "submit", icon: "check" })));
        form.addEventListener("submit", (e) => {
          e.preventDefault();
          ui.submitting(form, async () => {
            const values = ui.values(form);
            const title = values.title.trim();
            if (!title) throw new Error("Give the game a name.");
            const id = Core.uuid();
            const op = { type: "game.create", title, play_date: values.play_date || "", holes: [], players: [],
              rules: App.store.HOUSE_RULES.map((rule) => ({ id: Core.uuid(), ...rule })) };
            if (values.copy) {
              const { game } = await App.store.game(values.copy);
              if (!game) throw new Error("That game is gone, so it can't be copied.");
              op.holes = game.holes.map((hole) => ({ id: Core.uuid(), bar_id: hole.bar_id, bar_name: hole.bar_name,
                drink: hole.drink, par: hole.par, water: hole.water, bunker: hole.bunker, note: hole.note }));
              op.rules = game.rules.map((rule) => ({ id: Core.uuid(), label: rule.label, strokes: rule.strokes }));
              op.forfeit = game.forfeit;
              if (withPlayers.checked) {
                op.players = game.players.map((p) => ({ id: Core.uuid(), name: p.name, user_id: p.user_id }));
              }
            }
            await App.store.op(id, op, `Create game “${title}”`);
            close();
            App.util.go(`/games/${id}`);
          });
        });
        body.append(form);
        form.elements.title.focus();
      },
    });
  }

  Core.router.add("/", {
    title: "Games",
    access: "user",
    nav: { label: "Games", order: 0 },
    render(view) {
      let games = [];
      const add = U.button("New game", { kind: "primary", icon: "plus", onclick: () => newGame(games) });
      const body = h("div", { class: "pg-stack" }, h("p", { class: "pg-loading" }, "Loading…"));
      view.append(h("div", { class: "pg-stack" }, h("header", { class: "pg-head" }, h("h1", {}, "Games"), add), body));

      const watcher = App.store.watchGames((result, err) => {
        Core.clear(body);
        if (err) {
          body.append(U.notice(ui.errorMessage(err), "warn"));
          return;
        }
        games = result.games;
        if (result.offline) body.append(U.notice("Offline: showing the last copy.", "warn"));
        if (!games.length) {
          body.append(h("div", { class: "pg-card" }, U.empty("flag", "No games yet",
            "Plan a round: pick the bars, set a par for each drink, and add your crew.",
            U.button("Plan a game", { kind: "primary", icon: "plus", onclick: () => newGame(games) }))));
          return;
        }
        const live = games.filter((g) => g.status === "live");
        const planned = games.filter((g) => g.status === "planned");
        const past = games.filter((g) => g.status === "finished");
        for (const game of live) body.append(hero(game));
        if (planned.length) {
          body.append(h("h2", { class: "pg-section-title" }, "Planned"), h("ul", { class: "pg-cards" }, planned.map(card)));
        }
        if (past.length) {
          body.append(h("h2", { class: "pg-section-title" }, "Past rounds"), h("ul", { class: "pg-cards" }, past.map(card)));
        }
      });
      return () => watcher.stop();
    },
  });
})();
