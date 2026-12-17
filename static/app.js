// Small helpers only: every form and link also works without JavaScript.

// A select marked data-autosubmit sends its form as soon as the choice changes.
document.querySelectorAll("[data-autosubmit]").forEach(function (select) {
  select.addEventListener("change", function () {
    select.form.requestSubmit();
  });
});

// On a phone the filters start closed, so the food is the first thing on the screen.
var filters = document.querySelector("details.filters");
if (filters && window.matchMedia("(max-width: 900px)").matches) filters.open = false;
