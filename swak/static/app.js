// Extras only: every page works without this file.

// The Appearance choice on the Settings page. theme.js applies it on every page.
function setUpTheme() {
  const section = document.querySelector("[data-theme-settings]");
  if (!section) return;
  const root = document.documentElement;
  section.hidden = false;
  section.querySelectorAll('input[name="theme"]').forEach((choice) => {
    choice.checked = choice.value === (root.dataset.theme || "system");
    choice.addEventListener("change", () => {
      try {
        if (choice.value === "system") {
          delete root.dataset.theme;
          localStorage.removeItem("swak-theme");
        } else {
          root.dataset.theme = choice.value;
          localStorage.setItem("swak-theme", choice.value);
        }
      } catch (error) {
        // Storage can be blocked. The theme still changes for this page.
      }
    });
  });
}

// <details> menus (the account menu) close on an outside click or Escape.
function setUpPopovers() {
  const menus = () => document.querySelectorAll("details[data-popover][open]");
  document.addEventListener("click", (event) => {
    menus().forEach((menu) => {
      if (!menu.contains(event.target)) menu.open = false;
    });
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    menus().forEach((menu) => {
      menu.open = false;
      menu.querySelector("summary").focus();
    });
  });
}

// "Are you sure?" in the app's own look (the browser's confirm box can't be styled).
// Answers true or false. Its main button says what the action does ("Delete meeting", "Run again").
let confirmDialog = null;
function ask(question, action, style) {
  const danger = style === "button-danger";
  if (typeof HTMLDialogElement !== "function") return Promise.resolve(confirm(question));
  if (!confirmDialog) {
    confirmDialog = document.createElement("dialog");
    confirmDialog.className = "confirm-dialog";
    confirmDialog.innerHTML =
      '<form method="dialog"><p class="confirm-question" id="confirm-question"></p>' +
      '<div class="form-actions"><button class="button button-quiet" value="cancel">Cancel</button>' +
      '<button class="button" value="ok" data-confirm-ok></button></div></form>';
    confirmDialog.setAttribute("aria-labelledby", "confirm-question");
    // A click on the dimmed page around it is a Cancel.
    confirmDialog.addEventListener("click", (event) => {
      if (event.target === confirmDialog) confirmDialog.close("cancel");
    });
    document.body.append(confirmDialog);
  }
  const ok = confirmDialog.querySelector("[data-confirm-ok]");
  confirmDialog.querySelector(".confirm-question").textContent = question;
  ok.textContent = action || "OK";
  ok.className = style ? `button ${style}` : "button";
  confirmDialog.classList.toggle("is-danger", danger);
  confirmDialog.returnValue = "";
  confirmDialog.showModal();
  // Deleting: Cancel has the focus, so Enter is the safe choice. Otherwise the action has it.
  (danger ? confirmDialog.querySelector('[value="cancel"]') : ok).focus();
  return new Promise((resolve) => {
    confirmDialog.addEventListener("close", () => resolve(confirmDialog.returnValue === "ok"), { once: true });
  });
}

// The words and colour of the button that was pressed, for the dialog's own button:
// red for a delete; otherwise the usual main button.
function actionOf(button) {
  const styles = ["button-danger"];
  return {
    action: button ? button.textContent.replace(/\s+/g, " ").trim() : "",
    style: (button && styles.find((style) => button.classList.contains(style))) || "",
  };
}

function setUpConfirm() {
  const approved = new WeakSet();
  document.querySelectorAll("form[data-confirm]").forEach((form) => {
    form.addEventListener("submit", async (event) => {
      if (approved.has(form)) return approved.delete(form);
      event.preventDefault();
      const submitter = event.submitter || form.querySelector('[type="submit"]');
      const { action, style } = actionOf(submitter);
      if (await ask(form.dataset.confirm, action, style)) {
        approved.add(form);
        form.requestSubmit(submitter && submitter.form === form ? submitter : undefined);
      }
    });
  });
  // One button of a form that needs asking first (Delete, beside Save).
  document.querySelectorAll("button[data-confirm-button]").forEach((button) => {
    button.addEventListener("click", async (event) => {
      if (approved.has(button)) return approved.delete(button);
      event.preventDefault();
      const { action, style } = actionOf(button);
      if (await ask(button.dataset.confirmButton, action, style)) {
        approved.add(button);
        button.click();
      }
    });
  });
}

// A select that saves itself (a role, a filter): no Save button needed.
function setUpAutoSubmit() {
  document.querySelectorAll("[data-auto-submit]").forEach((control) => {
    const button = control.form.querySelector("[data-auto-submit-button]");
    if (button) button.hidden = true;
    control.addEventListener("change", () => control.form.requestSubmit());
  });
}

// The Copy button beside a link or a box of text. It says "Copied" for a moment.
function setUpCopy() {
  document.querySelectorAll("[data-copy]").forEach((button) => {
    const field = document.getElementById(button.dataset.copy);
    const original = button.innerHTML;
    button.hidden = false;
    button.addEventListener("click", async () => {
      field.select();
      try {
        await navigator.clipboard.writeText(field.value);
      } catch (error) {
        document.execCommand("copy");
      }
      button.textContent = "Copied";
      setTimeout(() => (button.innerHTML = original), 1500);
    });
  });
}

// The print page's button (Print or save as PDF).
function setUpPrint() {
  const button = document.querySelector("[data-print]");
  if (!button) return;
  button.hidden = false;
  button.addEventListener("click", () => window.print());
}

function setUpToasts() {
  const leave = (toast) => {
    toast.classList.add("is-leaving");
    setTimeout(() => toast.remove(), 400);
  };
  document.querySelectorAll(".toast").forEach((toast) => {
    const close = toast.querySelector("[data-toast-close]");
    close.hidden = false;
    close.addEventListener("click", () => leave(toast));
    if (!toast.hasAttribute("data-toast-fade")) return;
    const wait = Number(toast.dataset.toastWait) || 6000;
    let timer = setTimeout(() => leave(toast), wait);
    const hold = () => clearTimeout(timer);
    const resume = () => {
      if (toast.matches(":hover") || toast.contains(document.activeElement)) return;
      clearTimeout(timer);
      timer = setTimeout(() => leave(toast), 4000);
    };
    toast.addEventListener("mouseenter", hold);
    toast.addEventListener("focusin", hold);
    toast.addEventListener("mouseleave", resume);
    toast.addEventListener("focusout", () => setTimeout(resume));
  });
}

// A Save button sleeps (grey) until something in its form changes.
function setUpWatchChanges() {
  document.querySelectorAll("button[data-watch-changes]").forEach((button) => {
    const form = button.form;
    if (!form) return;
    button.classList.add("is-idle");
    const wake = () => button.classList.remove("is-idle");
    form.addEventListener("input", wake);
    form.addEventListener("change", wake);
  });
}

// While Claude works, ask the server how it is going every 2 seconds; reload when it is done.
// (Without JavaScript the page says to reload it.)
function setUpStatusWatch() {
  const box = document.querySelector("[data-status-url]");
  if (!box) return;
  const words = box.querySelector("[data-status-words]");
  let misses = 0;
  const check = async () => {
    try {
      const response = await fetch(box.dataset.statusUrl, { headers: { Accept: "application/json" } });
      if (!response.ok) throw new Error(String(response.status));
      const state = await response.json();
      misses = 0;
      if (state.finished) return window.location.reload();
      if (words && state.attempts > 1) words.textContent = state.words || `Checking and fixing the answer (try ${state.attempts})...`;
    } catch (error) {
      misses += 1; // a lost connection: keep asking, a little slower
    }
    setTimeout(check, misses ? 5000 : 2000);
  };
  setTimeout(check, 2000);
}

// A line chip ("Line 12") lights up that document line and scrolls to it.
function setUpLineLinks() {
  document.addEventListener("click", (event) => {
    const link = event.target.closest("[data-line-link]");
    if (!link) return;
    const line = document.getElementById(`line-${link.dataset.lineLink}`);
    if (!line) return;
    event.preventDefault();
    // A line inside a folded part of the page (the match page's documents): unfold it first.
    for (let fold = line.closest("details"); fold; fold = fold.parentElement.closest("details")) fold.open = true;
    document.querySelectorAll(".lines li.is-lit").forEach((lit) => lit.classList.remove("is-lit"));
    line.classList.add("is-lit");
    line.scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "center" });
    history.replaceState(null, "", `#line-${link.dataset.lineLink}`);
  });
}

// The page the Send to Swak bookmark opens: the job comes in the address after "#" (which never
// reaches any server). It is kept in this tab (sessionStorage) so it survives logging in, and it
// fills the form. Nothing is saved until the person presses Save.
function setUpReceive() {
  const box = document.querySelector("[data-receive]");
  if (!box) return;
  const KEY = "swak-received-job";
  let data = null;
  if (location.hash.length > 1) {
    try {
      data = JSON.parse(decodeURIComponent(location.hash.slice(1)));
      sessionStorage.setItem(KEY, JSON.stringify(data));
    } catch (error) {
      // A broken address, or storage is blocked: the form still fills for this page.
    }
    history.replaceState(null, "", location.pathname); // the job's text doesn't stay in the address bar
  } else {
    try {
      data = JSON.parse(sessionStorage.getItem(KEY) || "null");
    } catch (error) {
      data = null;
    }
  }
  const form = box.querySelector("[data-receive-form]");
  if (!form) return; // not logged in yet: the job waits in this tab
  if (!data || !data.x) {
    box.querySelector("[data-receive-empty]").hidden = false;
    return;
  }
  form.hidden = false;
  // "Data Analyst | GCash | LinkedIn" -> "Data Analyst | GCash"; "(3) Data Analyst" -> "Data Analyst"
  const title = String(data.t || "")
    .replace(/\s*[|\-–]\s*(LinkedIn|JobStreet[^|]*|Indeed[^|]*|Kalibrr|Jobs ?DB)\s*$/i, "")
    .replace(/^\(\d+\)\s*/, "");
  // What is left is often "Job title | Company".
  const [jobTitle, company] = title.split(/\s+\|\s+/);
  form.elements.title.value = (jobTitle || title).slice(0, 160);
  if (company) form.elements.company.value = company.slice(0, 120);
  if (/^https?:\/\//.test(data.u || "")) {
    form.elements.url.value = String(data.u).slice(0, 500);
    box.querySelector("[data-receive-site]").textContent = new URL(data.u).hostname.replace(/^www\./, "");
  }
  form.elements.text.value = String(data.x).slice(0, 20000);
  const forget = () => {
    try {
      sessionStorage.removeItem(KEY);
    } catch (error) {
      // Nothing to forget.
    }
  };
  form.addEventListener("submit", forget);
  box.querySelector("[data-receive-cancel]").addEventListener("click", forget);
}

// Startup: every part looks for its own elements and does nothing if they aren't on the page.
// Phones: the Settings menu is one row that slides sideways; start it at the open page.
function setUpSettingsMenu() {
  const row = document.querySelector(".settings-menu ul");
  if (!row) return;
  // The right-edge fade says "there is more"; at the end of the row there isn't, so it goes.
  const markEnd = () => row.classList.toggle("at-end", row.scrollLeft + row.clientWidth >= row.scrollWidth - 4);
  row.addEventListener("scroll", markEnd, { passive: true });
  window.addEventListener("resize", markEnd);
  const current = row.querySelector('[aria-current="page"]');
  if (current && row.scrollWidth > row.clientWidth) {
    const gap = current.getBoundingClientRect().left - row.getBoundingClientRect().left;
    if (gap + current.offsetWidth > row.clientWidth) row.scrollLeft = gap - 16;
  }
  markEnd();
}

const setUps = [setUpToasts, setUpSettingsMenu, setUpWatchChanges, setUpTheme, setUpPopovers, setUpConfirm,
  setUpAutoSubmit, setUpCopy, setUpStatusWatch, setUpLineLinks, setUpPrint, setUpReceive];
document.addEventListener("DOMContentLoaded", () => setUps.forEach((setUp) => setUp()));
