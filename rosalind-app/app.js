const STATUS_POLL_MS = 2000;

const elements = {
  signedOut: document.getElementById("signed-out"),
  signedIn: document.getElementById("signed-in"),
  error: document.getElementById("error"),
  signIn: document.getElementById("sign-in"),
  createAccount: document.getElementById("create-account"),
  retry: document.getElementById("retry"),
  signOut: document.getElementById("sign-out"),
  mailAddress: document.getElementById("mail-address"),
  statusMessage: document.getElementById("status-message"),
  errorMessage: document.getElementById("error-message"),
  stepAccount: document.getElementById("step-account"),
  stepStorage: document.getElementById("step-storage"),
  stepReady: document.getElementById("step-ready"),
};

let config;
let keycloak;
let timer;
let busy = false;

async function main() {
  try {
    config = await fetch("/api/portal/config").then((response) => {
      if (!response.ok) throw new Error("Could not load portal configuration");
      return response.json();
    });
    await loadKeycloak();
    if (keycloak.authenticated) {
      await beginOnboarding();
    } else {
      show(elements.signedOut);
    }
  } catch (error) {
    showError(error);
  }
}

function loadKeycloak() {
  return new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = `${config.keycloak_url}/js/keycloak.js`;
    script.async = true;
    script.onload = async () => {
      try {
        keycloak = new Keycloak({
          url: config.keycloak_url,
          realm: config.keycloak_realm,
          clientId: config.client_id,
        });
        await keycloak.init({
          onLoad: "check-sso",
          pkceMethod: "S256",
          checkLoginIframe: false,
        });
        resolve();
      } catch (error) {
        reject(error);
      }
    };
    script.onerror = () => reject(new Error("Could not load Keycloak"));
    document.head.appendChild(script);
  });
}

function redirectUri() {
  return `${window.location.origin}/`;
}

function show(section) {
  for (const candidate of [elements.signedOut, elements.signedIn, elements.error]) {
    candidate.hidden = candidate !== section;
  }
}

function showError(error) {
  clearTimeout(timer);
  elements.errorMessage.textContent =
    error?.message || "An unexpected error occurred. Please try again.";
  show(elements.error);
}

async function api(path, options = {}) {
  await keycloak.updateToken(30);
  const response = await fetch(path, {
    ...options,
    headers: {
      ...(options.headers || {}),
      Authorization: `Bearer ${keycloak.token}`,
    },
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(body.detail || "The request could not be completed");
  }
  return body;
}

async function beginOnboarding() {
  show(elements.signedIn);
  elements.statusMessage.textContent = "Starting your account…";
  elements.mailAddress.textContent = keycloak.tokenParsed?.preferred_username || "your mailbox";
  setSteps("account");
  await ensure();
  poll();
}

async function ensure() {
  if (busy) return;
  busy = true;
  try {
    const status = await api("/api/mail/onboarding/ensure", { method: "POST" });
    render(status);
  } finally {
    busy = false;
  }
}

function setSteps(stage) {
  const order = ["account", "storage", "ready"];
  const index = order.indexOf(stage);
  for (const [position, name] of order.entries()) {
    const element = { account: elements.stepAccount, storage: elements.stepStorage, ready: elements.stepReady }[name];
    element.classList.toggle("done", position < index || stage === "ready");
    element.classList.toggle("active", position === index && stage !== "ready");
  }
}

function render(status) {
  if (status.mail_address) {
    elements.mailAddress.textContent = status.mail_address;
  }
  if (status.ready) {
    setSteps("ready");
    elements.statusMessage.textContent = "Your mailbox is ready. Opening webmail…";
    const target = status.bulwark_url || config.bulwark_url;
    window.location.replace(target);
    return;
  }
  if (status.status === "failed") {
    showError(new Error(status.failure_message || "Mailbox provisioning failed."));
    return;
  }
  if (status.status === "suspended" || status.status === "deleting") {
    showError(new Error(`Your mailbox is currently ${status.status}.`));
    return;
  }
  setSteps(status.status === "requested" ? "account" : "storage");
  elements.statusMessage.textContent = "Creating your private storage and mail service…";
}

async function poll() {
  clearTimeout(timer);
  try {
    const status = await api("/api/mail/onboarding/status");
    render(status);
    if (status.ready || status.status === "failed") return;
    timer = setTimeout(poll, STATUS_POLL_MS);
  } catch (error) {
    showError(error);
  }
}

elements.signIn.addEventListener("click", () => keycloak.login({ redirectUri: redirectUri() }));
elements.createAccount.addEventListener("click", () => keycloak.register({ redirectUri: redirectUri() }));
elements.retry.addEventListener("click", async () => {
  show(elements.signedIn);
  try {
    await ensure();
    poll();
  } catch (error) {
    showError(error);
  }
});
elements.signOut.addEventListener("click", () => keycloak.logout({ redirectUri: redirectUri() }));

main();
