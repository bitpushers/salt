// console.FEATURES.8 — selecting a feature loads its detail into the right pane
// without leaving the page. console.FEATURES.6 — resizable, collapsible list.
(function () {
  "use strict";

  var split = document.getElementById("split");
  if (!split) return;

  var left = document.getElementById("pane-left");
  var splitter = document.getElementById("splitter");
  var detailBody = document.getElementById("detail-body");
  var detailEmpty = document.getElementById("detail-empty");
  var collapseBtn = document.getElementById("collapse-left");
  var expandBtn = document.getElementById("expand-left");
  var links = Array.prototype.slice.call(split.querySelectorAll(".feature-link"));

  function markActive(id) {
    links.forEach(function (link) {
      link.classList.toggle("active", link.dataset.featureId === id);
    });
  }

  function showPlaceholder() {
    detailBody.hidden = true;
    detailBody.innerHTML = "";
    detailEmpty.hidden = false;
    markActive(null);
  }

  function loadDetail(id, push) {
    if (!id) return;
    fetch("/features/" + encodeURIComponent(id) + "?fragment=1", {
      headers: { "X-Requested-With": "fetch" },
    })
      .then(function (response) {
        if (!response.ok) throw new Error("HTTP " + response.status);
        return response.text();
      })
      .then(function (html) {
        detailBody.innerHTML = html;
        detailBody.hidden = false;
        detailEmpty.hidden = true;
        detailBody.scrollTop = 0;
        markActive(id);
        if (push) {
          var url = "/features?feature=" + encodeURIComponent(id);
          history.pushState({ feature: id }, "", url);
        }
      })
      .catch(function () {
        detailBody.innerHTML = '<p class="empty">Could not load that feature.</p>';
        detailBody.hidden = false;
        detailEmpty.hidden = true;
      });
  }

  links.forEach(function (link) {
    link.addEventListener("click", function (event) {
      // Keep the href for no-JS; intercept for the pane.
      event.preventDefault();
      loadDetail(link.dataset.featureId, true);
    });
  });

  window.addEventListener("popstate", function () {
    var id = new URLSearchParams(window.location.search).get("feature");
    if (id) loadDetail(id, false);
    else showPlaceholder();
  });

  // console.FEATURES.7 / .6 — restore any saved width.
  try {
    var saved = window.localStorage.getItem("salt.listWidth");
    if (saved) left.style.width = saved;
  } catch (e) {
    /* localStorage unavailable */
  }

  function clampWidth(width) {
    var max = Math.max(160, split.clientWidth - 200);
    return Math.max(80, Math.min(width, max));
  }

  if (splitter && left) {
    var dragging = false;
    var startX = 0;
    var startWidth = 0;

    splitter.addEventListener("mousedown", function (event) {
      dragging = true;
      startX = event.clientX;
      startWidth = left.getBoundingClientRect().width;
      document.body.classList.add("resizing");
      event.preventDefault();
    });

    window.addEventListener("mousemove", function (event) {
      if (!dragging) return;
      left.style.width = clampWidth(startWidth + (event.clientX - startX)) + "px";
    });

    window.addEventListener("mouseup", function () {
      if (!dragging) return;
      dragging = false;
      document.body.classList.remove("resizing");
      try {
        window.localStorage.setItem("salt.listWidth", left.style.width);
      } catch (e) {
        /* ignore */
      }
    });

    splitter.addEventListener("keydown", function (event) {
      if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
      event.preventDefault();
      var delta = event.key === "ArrowLeft" ? -16 : 16;
      left.style.width = clampWidth(left.getBoundingClientRect().width + delta) + "px";
    });
  }

  if (collapseBtn && expandBtn) {
    collapseBtn.addEventListener("click", function () {
      split.classList.add("collapsed");
      expandBtn.hidden = false;
      collapseBtn.blur();
    });
    expandBtn.addEventListener("click", function () {
      split.classList.remove("collapsed");
      expandBtn.hidden = true;
    });
  }

  // console.FEATURES.8 — a feature named in the URL is loaded on arrival.
  var initial = new URLSearchParams(window.location.search).get("feature");
  if (initial) loadDetail(initial, false);
})();
