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

// Click (or Enter on) a figure in a write-up to read it large: diagram labels are small in the column.
(function () {
  var figures = document.querySelectorAll(".psec-body figure.image img, .intro-rest figure.image img, .project-hero.image img");
  if (!figures.length || typeof HTMLDialogElement !== "function") { return; }
  var dialog = document.createElement("dialog");
  dialog.className = "zoom";
  var big = document.createElement("img");
  dialog.appendChild(big);
  document.body.appendChild(dialog);
  dialog.addEventListener("click", function () { dialog.close(); });
  figures.forEach(function (img) {
    function open() {
      big.src = img.currentSrc || img.src;
      big.alt = img.alt;
      dialog.setAttribute("aria-label", img.alt || "크게 본 그림");
      dialog.showModal();
      dialog.scrollTo(0, 0);
    }
    img.classList.add("zoomable");
    img.tabIndex = 0;
    img.setAttribute("role", "button");
    img.setAttribute("aria-label", (img.alt ? img.alt + " — " : "") + "크게 보기");
    img.addEventListener("click", open);
    img.addEventListener("keydown", function (event) {
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); open(); }
    });
  });
})();
