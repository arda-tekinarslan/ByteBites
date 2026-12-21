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
  var inputs = form.querySelectorAll("input[data-unit-price]");
  var total = form.querySelector("[data-total]");
  if (!inputs.length || !total) return;
  function refresh() {
    var amount = 0;
    inputs.forEach(function (input) {
      amount += Math.max(0, parseInt(input.value, 10) || 0) * Number(input.dataset.unitPrice);
    });
    total.textContent = amount.toFixed(2) + " TL";
  }
  form.querySelectorAll("[data-step]").forEach(function (button) {
    button.hidden = false;
    button.addEventListener("click", function () {
      var input = button.parentElement.querySelector("input[data-unit-price]");
      if (!input) return;
      var next = (parseInt(input.value, 10) || 0) + Number(button.dataset.step);
      input.value = Math.min(Number(input.max), Math.max(Number(input.min), next));
      refresh();
    });
  });
  total.parentElement.hidden = false;
  inputs.forEach(function (input) { input.addEventListener("input", refresh); });
  refresh();
});
