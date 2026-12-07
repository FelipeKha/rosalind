((window, document) => {
  "use strict";

  const DOMAIN = "rosalind.test";
  const RESERVED = new Set([
    "admin",
    "postmaster",
    "abuse",
    "hostmaster",
    "webmaster",
    "security",
    "root",
    "noreply",
    "no-reply",
  ]);

  function init() {
    const form = document.getElementById("kc-register-form");
    if (!form) {
      return;
    }
    const email = form.querySelector('input[name="email"]');
    if (!email || !email.parentElement) {
      return;
    }

    const label = form.querySelector('label[for="email"]');
    const wrapper = email.parentElement;
    const existing = (email.value || "").trim();
    const localPart = existing.includes("@") ? existing.split("@")[0] : existing;

    // Keep the server-validated email field in the form, but drive it from the
    // local-part input shown to the user.
    email.type = "hidden";
    email.required = false;
    email.removeAttribute("aria-required");
    email.setAttribute("autocomplete", "off");
    email.setAttribute("aria-hidden", "true");
    email.style.display = "none";

    const group = document.createElement("div");
    group.className = "kc-mailbox-address";

    const input = document.createElement("input");
    input.type = "text";
    input.id = "mailboxLocalPart";
    input.className = email.className;
    input.required = true;
    input.maxLength = 64;
    input.pattern = "[a-z0-9][a-z0-9._-]{0,63}";
    input.title =
      "Lowercase letters, numbers, dots, underscores, or hyphens.";
    input.autocomplete = "username";
    input.placeholder = email.getAttribute("placeholder") || "alice";
    input.value = localPart;
    input.setAttribute("aria-required", "true");
    input.style.flex = "1 1 auto";
    input.style.minWidth = "0";
    if (email.getAttribute("aria-invalid") === "true") {
      input.setAttribute("aria-invalid", "true");
    }
    if (email.hasAttribute("aria-describedby")) {
      input.setAttribute("aria-describedby", email.getAttribute("aria-describedby"));
    }

    const suffix = document.createElement("span");
    suffix.className = "kc-mailbox-domain";
    suffix.textContent = "@" + DOMAIN;
    suffix.style.whiteSpace = "nowrap";

    group.style.display = "flex";
    group.style.alignItems = "center";
    group.style.gap = "0.25rem";
    group.appendChild(input);
    group.appendChild(suffix);

    wrapper.insertBefore(group, email);
    if (label) {
      label.setAttribute("for", input.id);
    }

    function normalize() {
      const value = input.value.trim().toLowerCase();
      input.value = value;
      input.setCustomValidity(
        RESERVED.has(value) ? "This mailbox name is reserved." : ""
      );
    }

    input.addEventListener("input", normalize);
    input.addEventListener("blur", normalize);

    form.addEventListener("submit", () => {
      normalize();
      if (!input.checkValidity()) {
        return;
      }
      email.value = input.value + "@" + DOMAIN;
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})(window, document);
