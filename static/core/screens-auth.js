// Sign in, register, and the first-admin bootstrap. While no admin exists
// (and ADMIN_BOOTSTRAP_PASSWORD is set), signed-in users see "Admin setup".
(() => {
  const { h, ui } = Core;

  Core.router.add("/sign-in", {
    title: "Sign in",
    access: "guest",
    render(view) {
      const form = h("form", { class: "core-form", novalidate: true },
        ui.field("Username", { name: "username", autocomplete: "username", required: true, autocapitalize: "none" }),
        ui.field("Password", { name: "password", type: "password", autocomplete: "current-password", required: true }),
        h("div", { class: "core-actions" }, h("button", { class: "core-button", type: "submit" }, "Sign in")));
      form.addEventListener("submit", (e) => {
        e.preventDefault();
        const { username, password } = ui.values(form);
        ui.submitting(form, async () => {
          await Core.session.signIn(username.trim(), password);
          ui.toast("Signed in.");
        });
      });
      view.append(ui.section(`Sign in to ${APP_INFO.name}`, form,
        h("p", {}, "No account yet? ", h("a", { href: "#/register" }, "Create one"), ".")));
    },
  });

  Core.router.add("/register", {
    title: "Create account",
    access: "guest",
    render(view) {
      const form = h("form", { class: "core-form", novalidate: true },
        ui.field("Username", { name: "username", autocomplete: "username", required: true, autocapitalize: "none",
          pattern: "[A-Za-z0-9_.\\-]{3,32}", hint: "3 to 32 letters, digits, dots, dashes or underscores." }),
        ui.field("Display name (optional)", { name: "display_name", maxlength: 40, autocomplete: "nickname" }),
        ui.field("Password", { name: "password", type: "password", autocomplete: "new-password", required: true,
          minlength: 10, hint: "At least 10 characters." }),
        h("div", { class: "core-actions" }, h("button", { class: "core-button", type: "submit" }, "Create account")));
      form.addEventListener("submit", (e) => {
        e.preventDefault();
        const v = ui.values(form);
        ui.submitting(form, async () => {
          await Core.session.register(v.username.trim(), v.password, v.display_name.trim());
          ui.toast("Account created.");
        });
      });
      view.append(ui.section("Create an account", form,
        h("p", {}, "Already have one? ", h("a", { href: "#/sign-in" }, "Sign in"), ".")));
    },
  });

  Core.router.add("/admin/setup", {
    title: "Admin setup",
    access: "user",
    nav: { label: "Admin setup", order: 80, visible: (user) => Core.session.bootstrapAvailable && !user.is_admin },
    async render(view) {
      await Core.session.checkBootstrap();
      if (!Core.session.bootstrapAvailable) {
        view.append(ui.section("Admin setup", h("p", {}, "An admin already exists, or bootstrapping is turned off on this server.")));
        return;
      }
      const form = h("form", { class: "core-form", novalidate: true },
        ui.field("Bootstrap password", { name: "bootstrap_password", type: "password", autocomplete: "off", required: true,
          hint: "The ADMIN_BOOTSTRAP_PASSWORD variable set on the server." }),
        h("div", { class: "core-actions" }, h("button", { class: "core-button", type: "submit" }, "Become admin")));
      form.addEventListener("submit", (e) => {
        e.preventDefault();
        ui.submitting(form, async () => {
          await Core.session.bootstrap(ui.values(form).bootstrap_password);
          ui.toast("You're now the admin and the protected owner.");
          Core.router.go("/admin");
        });
      });
      view.append(ui.section("Claim admin",
        h("p", {}, "No admin exists yet. The first account to enter the bootstrap password becomes admin and the "
          + "protected owner, which can't be demoted or deleted."), form));
    },
  });
})();
