import Keycloak from "/keycloak.js";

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

class SessionExpiredError extends Error {}

let config;
let keycloak;
let timer;
let busy = false;

async function main() {
  try {
    config = await loadConfig();
    keycloak = new Keycloak({
      url: config.keycloak_url,
      realm: config.keycloak_realm,
      clientId: config.client_id,
    });
    await keycloak.init({
      pkceMethod: "S256",
      checkLoginIframe: false,
    });
    if (keycloak.authenticated) {
      await beginOnboarding();
    } else {
      showSignedOut();
    }
  } catch (error) {
    showError(error);
  }
}

async function loadConfig() {
  const response = await fetch("/api/portal/config");
  if (!response.ok) {
    throw new Error("Could not load the sign-in configuration.");
  }
  return response.json();
}

function redirectUri() {
  return `${window.location.origin}/`;
}

function show(section) {
  for (const candidate of [elements.signedOut, elements.signedIn, elements.error]) {
    candidate.hidden = candidate !== section;
  }
}

function showSignedOut() {
  clearTimeout(timer);
  show(elements.signedOut);
}

function showError(error) {
  clearTimeout(timer);
  elements.errorMessage.textContent =
    error?.message || "An unexpected error occurred. Please try again.";
  show(elements.error);
}

function handleError(error) {
  if (error instanceof SessionExpiredError) {
    showSignedOut();
    return;
  }
  showError(error);
}

async function api(path, options = {}) {
  if (!keycloak?.authenticated || !keycloak.token) {
    throw new SessionExpiredError("Please sign in again.");
  }
  try {
    await keycloak.updateToken(30);
  } catch {
    throw new SessionExpiredError("Your session expired. Please sign in again.");
  }
  const response = await fetch(path, {
    ...options,
    headers: {
      ...(options.headers || {}),
      Authorization: `Bearer ${keycloak.token}`,
    },
  });
  if (response.status === 401) {
    throw new SessionExpiredError("Your session expired. Please sign in again.");
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(body.detail || "The request could not be completed.");
  }
  return body;
}

async function beginOnboarding() {
  show(elements.signedIn);
  elements.statusMessage.textContent = "Starting your account…";
  elements.mailAddress.textContent =
    keycloak.tokenParsed?.preferred_username || "your mailbox";
  setSteps("account");
  if (await ensure()) {
    poll();
  }
}

async function ensure() {
  if (busy) return false;
  busy = true;
  try {
    const status = await api("/api/mail/onboarding/ensure", { method: "POST" });
    render(status);
    return true;
  } catch (error) {
    handleError(error);
    return false;
  } finally {
    busy = false;
  }
}

function setSteps(stage) {
  const order = ["account", "storage", "ready"];
  const index = order.indexOf(stage);
  const stepElements = {
    account: elements.stepAccount,
    storage: elements.stepStorage,
    ready: elements.stepReady,
  };
  for (const [position, name] of order.entries()) {
    const element = stepElements[name];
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
  elements.statusMessage.textContent =
    "Creating your private storage and mail service…";
}

async function poll() {
  clearTimeout(timer);
  try {
    const status = await api("/api/mail/onboarding/status");
    render(status);
    if (status.ready || status.status === "failed") return;
    timer = setTimeout(poll, STATUS_POLL_MS);
  } catch (error) {
    handleError(error);
  }
}

async function signIn() {
  if (!keycloak) {
    window.location.reload();
    return;
  }
  await keycloak.login({ redirectUri: redirectUri() });
}

async function createAccount() {
  if (!keycloak) {
    window.location.reload();
    return;
  }
  await keycloak.register({ redirectUri: redirectUri() });
}

async function signOut() {
  clearTimeout(timer);
  if (!keycloak?.authenticated) {
    showSignedOut();
    return;
  }
  try {
    await keycloak.logout({ redirectUri: redirectUri() });
  } catch {
    showSignedOut();
  }
}

elements.signIn.addEventListener("click", signIn);
elements.createAccount.addEventListener("click", createAccount);
elements.retry.addEventListener("click", async () => {
  if (!keycloak?.authenticated) {
    showSignedOut();
    return;
  }
  show(elements.signedIn);
  if (await ensure()) {
    poll();
  }
});
elements.signOut.addEventListener("click", signOut);

main();
