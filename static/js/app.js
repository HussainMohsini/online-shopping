/* Progressive enhancement only: every page works without JavaScript. */
(function () {
  "use strict";

  // Mobile navigation toggle.
  var toggle = document.querySelector("[data-nav-toggle]");
  var links = document.querySelector("[data-nav-links]");
  if (toggle && links) {
    toggle.addEventListener("click", function () {
      var open = links.classList.toggle("open");
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
    });
  }

  // Dismissible notifications.
  document.querySelectorAll("[data-dismiss]").forEach(function (button) {
    button.addEventListener("click", function () {
      var alert = button.closest(".alert");
      if (alert) { alert.remove(); }
    });
  });

  // Loading state + double-submit protection on form submit.
  document.querySelectorAll("form").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      if (form.dataset.submitting === "1") {
        event.preventDefault();
        return;
      }
      var message = form.getAttribute("data-confirm");
      if (message && !window.confirm(message)) {
        event.preventDefault();
        return;
      }
      form.dataset.submitting = "1";
      var submitter = event.submitter;
      if (submitter) {
        submitter.classList.add("is-loading");
        submitter.setAttribute("aria-busy", "true");
        // Disable after the browser has captured the submitter's name/value.
        window.setTimeout(function () { submitter.disabled = true; }, 0);
      }
    });
  });

  // Restore buttons when returning via the back/forward cache.
  window.addEventListener("pageshow", function (event) {
    if (!event.persisted) { return; }
    document.querySelectorAll("form").forEach(function (form) {
      delete form.dataset.submitting;
      form.querySelectorAll(".is-loading").forEach(function (button) {
        button.classList.remove("is-loading");
        button.disabled = false;
      });
    });
  });
})();
