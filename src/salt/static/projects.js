// console.NAV.6 — the active-project typeahead: filter as you type, switch on choice.
// console.NAV.7 — the field starts on the most recently used project (the cookie value
// that the server rendered into the input), so no extra state is kept here.
(function () {
  "use strict";

  var picker = document.querySelector(".project-picker");
  if (!picker) return;

  var input = picker.querySelector(".project-input");
  var list = picker.querySelector(".project-list");
  if (!input || !list) return;

  var projects = (picker.getAttribute("data-projects") || "").split("|").filter(Boolean);
  var active = -1;

  function hide() {
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
  }

  function choose(name) {
    if (projects.indexOf(name) === -1) return;
    input.value = name;
    hide();
    // Switch immediately; the server sets the cookie and redirects to Features.
    window.location.assign("/project?project=" + encodeURIComponent(name));
  }

  function highlight(items) {
    items.forEach(function (li, i) {
      li.classList.toggle("active", i === active);
      if (i === active) li.scrollIntoView({ block: "nearest" });
    });
  }

  function render(query) {
    var q = (query || "").toLowerCase();
    var matches = projects.filter(function (p) {
      return p.toLowerCase().indexOf(q) !== -1;
    });
    list.innerHTML = "";
    matches.forEach(function (name) {
      var li = document.createElement("li");
      li.setAttribute("role", "option");
      li.dataset.name = name;
      li.textContent = name;
      if (name === input.value) li.classList.add("selected");
      li.addEventListener("mousedown", function (event) {
        event.preventDefault();
        choose(name);
      });
      list.appendChild(li);
    });
    active = matches.indexOf(input.value);
    list.hidden = matches.length === 0;
    input.setAttribute("aria-expanded", list.hidden ? "false" : "true");
  }

  input.addEventListener("focus", function () {
    input.select();
    render("");
  });

  input.addEventListener("input", function () {
    render(input.value);
  });

  input.addEventListener("click", function () {
    if (list.hidden) render(input.value);
  });

  input.addEventListener("keydown", function (event) {
    var items = Array.prototype.slice.call(list.querySelectorAll("li"));
    if (event.key === "ArrowDown") {
      event.preventDefault();
      if (list.hidden) render(input.value);
      items = Array.prototype.slice.call(list.querySelectorAll("li"));
      if (items.length) {
        active = Math.min(active + 1, items.length - 1);
        highlight(items);
      }
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      items = Array.prototype.slice.call(list.querySelectorAll("li"));
      if (items.length) {
        active = Math.max(active - 1, 0);
        highlight(items);
      }
    } else if (event.key === "Enter") {
      if (!list.hidden && items[active]) {
        event.preventDefault();
        choose(items[active].dataset.name);
      } else {
        choose(input.value);
      }
    } else if (event.key === "Escape") {
      hide();
      input.blur();
    }
  });

  input.addEventListener("blur", function () {
    // Let a mousedown on an option win before the list disappears.
    window.setTimeout(hide, 150);
  });

  document.addEventListener("click", function (event) {
    if (!picker.contains(event.target)) hide();
  });
})();
