// Project filter on the home page (the buttons only appear when JavaScript runs).
document.querySelectorAll(".rail-filters").forEach(function (nav) {
  var buttons = nav.querySelectorAll("button[data-filter]");
  var runs = document.querySelectorAll(".run[data-cat]");
  buttons.forEach(function (button) {
    button.addEventListener("click", function () {
      var cat = button.getAttribute("data-filter");
      buttons.forEach(function (b) { b.setAttribute("aria-pressed", String(b === button)); });
      runs.forEach(function (run) { run.hidden = !!cat && run.getAttribute("data-cat") !== cat; });
    });
  });
});
