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

// Reservation form: minus / plus buttons and the live total. Without JavaScript the
// number field alone does the same job.
document.querySelectorAll("[data-booking]").forEach(function (form) {
  var input = form.querySelector("input[name=quantity]");
  var total = form.querySelector("[data-total]");
  function refresh() {
    var amount = Math.max(1, parseInt(input.value, 10) || 1);
    total.textContent = (amount * parseFloat(form.dataset.booking)).toFixed(2) + " TL";
  }
  form.querySelectorAll("[data-step]").forEach(function (button) {
    button.hidden = false;
    button.addEventListener("click", function () {
      var next = (parseInt(input.value, 10) || 1) + Number(button.dataset.step);
      input.value = Math.min(Number(input.max), Math.max(1, next));
      refresh();
    });
  });
  total.parentElement.hidden = false;
  input.addEventListener("input", refresh);
  refresh();
});
