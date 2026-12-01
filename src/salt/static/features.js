// console.FEATURES.8 — selecting a feature loads its detail into the right pane
// without leaving the page. console.FEATURES.6 — resizable, collapsible list.
// console.DETAIL.6 — the Specify section is an inline spec editor.
(function () {
  "use strict";

  var detailBody = document.getElementById("detail-body");
  var currentId = null;
  var pendingNotice = "";

  function reloadCurrent() {
    if (detailBody && currentId) loadDetail(currentId, false);
    else window.location.reload();
  }

  function featureIdFrom(root) {
    var ps = root.querySelector && root.querySelector(".phase-sections");
    return ps ? ps.getAttribute("data-feature-id") : "";
  }

  // console.DETAIL.8 — a small, dependency-free spec highlighter. It colours the
  // three parts an ACID is built from (feature name, GROUP key, requirement number)
  // plus structural keys, comments, strings and booleans.
  var SPEC_KEYWORDS = {
    feature: 1, components: 1, constraints: 1, name: 1, product: 1, draft: 1,
    description: 1, requirements: 1, note: 1, deprecated: 1, replaced_by: 1,
  };

  function escHtml(s) {
    return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }

  function highlightValue(value) {
    if (/^\s*$/.test(value)) return "";
    if (/^(true|false)\s*$/.test(value)) {
      return '<span class="tok-bool">' + escHtml(value) + "</span>";
    }
    return escHtml(value).replace(/"[^"]*"/g, function (m) {
      return '<span class="tok-string">' + m + "</span>";
    });
  }

  function highlightLine(line, state) {
    if (/^\s*#/.test(line)) {
      return {
        html: escHtml(line).replace(/^(\s*)(#.*)$/, function (m, ws, c) {
          return ws + '<span class="tok-comment">' + c + "</span>";
        }),
        top: state.top,
      };
    }
    var m = line.match(/^(\s*)([A-Za-z_][\w-]*|\d+):(\s*)(.*)$/);
    if (!m) {
      var plain = escHtml(line).replace(
        /\b([a-z][a-z0-9-]*\.[A-Z][A-Z0-9_]*\.\d+)\b/g,
        '<span class="tok-acid">$1</span>'
      );
      return { html: plain, top: state.top };
    }
    var indent = m[1], key = m[2], gap = m[3], value = m[4];
    var top = state.top;
    if (indent.length === 0 && SPEC_KEYWORDS[key]) top = key;
    var keyClass = "tok-key";
    if (/^\d+$/.test(key)) keyClass = "tok-acid-num";
    else if (/^[A-Z][A-Z0-9_]*$/.test(key)) keyClass = "tok-acid-group";
    var valueHtml;
    if (top === "feature" && key === "name") {
      valueHtml = '<span class="tok-acid-feature">' + escHtml(value) + "</span>";
    } else {
      valueHtml = highlightValue(value);
    }
    return {
      html: escHtml(indent) + '<span class="' + keyClass + '">' + escHtml(key) + "</span>:" + gap + valueHtml,
      top: top,
    };
  }

  function highlightSpec(text) {
    var state = { top: null };
    return text
      .split("\n")
      .map(function (line) {
        var r = highlightLine(line, state);
        state.top = r.top;
        return r.html;
      })
      .join("\n");
  }

  // console.DETAIL.6 — load the spec file into the editor; save validates + persists.
  function initSpecEditor(root) {
    var wrap = root.querySelector(".spec-editor-wrap");
    if (!wrap || wrap.dataset.wired) return;
    wrap.dataset.wired = "1";

    var featureId = featureIdFrom(root);
    var editor = wrap.querySelector(".spec-editor");
    var pre = wrap.querySelector(".spec-highlight");
    var status = wrap.querySelector(".spec-status");
    var saveBtn = wrap.querySelector(".spec-save");
    var validateBtn = wrap.querySelector(".spec-validate");
    var caretBtn = wrap.querySelector(".spec-caret");
    var menu = wrap.querySelector(".spec-menu");
    var menuApprove = wrap.querySelector(".spec-menu-item");

    function setStatus(text) {
      if (status) status.textContent = text;
    }

    function syncScroll() {
      if (!pre) return;
      pre.scrollTop = editor.scrollTop;
      pre.scrollLeft = editor.scrollLeft;
    }

    function updateHighlight() {
      if (!pre) return;
      pre.innerHTML = highlightSpec(editor.value) || " ";
      syncScroll();
    }

    editor.addEventListener("input", updateHighlight);
    editor.addEventListener("scroll", syncScroll);

    fetch("/api/spec/" + encodeURIComponent(featureId))
      .then(function (r) {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.json();
      })
      .then(function (data) {
        editor.value = data.content;
        updateHighlight();
        if (pendingNotice) {
          setStatus(pendingNotice);
          pendingNotice = "";
        }
      })
      .catch(function (e) {
        setStatus("Could not load spec (" + e.message + ").");
      });

    // console.DETAIL.12 / console.DETAIL.13 — Save, Validate, and the split
    // Validate menu's "Validate, save, and approve".
    function closeMenu() {
      if (menu) menu.hidden = true;
      if (caretBtn) caretBtn.setAttribute("aria-expanded", "false");
    }

    function submit(action, doneText) {
      setStatus(action === "save" ? "Saving…" : "Working…");
      closeMenu();
      fetch("/api/spec/" + encodeURIComponent(featureId), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content: editor.value, action: action }),
      })
        .then(function (r) {
          return r.json().then(function (body) {
            return { ok: r.ok, status: r.status, body: body };
          });
        })
        .then(function (res) {
          if (!res.ok) {
            throw new Error(res.body.detail || res.body.error || "HTTP " + res.status);
          }
          setStatus(doneText + " ✓");
          pendingNotice = doneText + " ✓";
          reloadCurrent();
        })
        .catch(function (e) {
          setStatus("Error: " + e.message);
        });
    }

    if (saveBtn) {
      saveBtn.addEventListener("click", function () {
        submit("save", "Saved");
      });
    }
    if (validateBtn) {
      validateBtn.addEventListener("click", function () {
        submit("validate", "Validated");
      });
    }
    if (menuApprove) {
      menuApprove.addEventListener("click", function () {
        submit("approve", "Validated and approved");
      });
    }
    if (caretBtn && menu) {
      caretBtn.addEventListener("click", function () {
        var open = menu.hidden;
        menu.hidden = !open;
        caretBtn.setAttribute("aria-expanded", open ? "true" : "false");
      });
      // One document-level listener per page, so fragment reloads don't stack up.
      if (!document.__specMenuWired) {
        document.__specMenuWired = true;
        document.addEventListener("click", function (event) {
          var openMenu = document.querySelector(".spec-menu:not([hidden])");
          if (!openMenu) return;
          var target = event.target;
          if (openMenu.contains(target)) return;
          if (target.closest && target.closest(".spec-caret")) return;
          openMenu.hidden = true;
          var caret = document.querySelector('.spec-caret[aria-expanded="true"]');
          if (caret) caret.setAttribute("aria-expanded", "false");
        });
        document.addEventListener("keydown", function (event) {
          if (event.key !== "Escape") return;
          var openMenu = document.querySelector(".spec-menu:not([hidden])");
          if (!openMenu) return;
          openMenu.hidden = true;
          var caret = document.querySelector('.spec-caret[aria-expanded="true"]');
          if (caret) caret.setAttribute("aria-expanded", "false");
        });
      }
    }
  }

  // console.DETAIL.5 — gate sections carry their own Approve/Reject controls.
  function initGates(root) {
    var featureId = featureIdFrom(root);
    Array.prototype.forEach.call(root.querySelectorAll(".gate-actions"), function (form) {
      if (form.dataset.wired) return;
      form.dataset.wired = "1";
      var gate = form.getAttribute("data-gate");
      var note = form.querySelector("input[name=note]");
      var status = form.querySelector(".gate-status");
      Array.prototype.forEach.call(form.querySelectorAll(".gate-btn"), function (btn) {
        btn.addEventListener("click", function () {
          var decision = btn.getAttribute("data-decision");
          if (status) status.textContent = "Recording…";
          fetch("/api/approvals", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              feature: featureId,
              gate: gate,
              decision: decision,
              note: note ? note.value : "",
            }),
          })
            .then(function (r) {
              if (!r.ok) throw new Error("HTTP " + r.status);
              return r.json();
            })
            .then(function () {
              if (status) status.textContent = "Recorded ✓";
              reloadCurrent();
            })
            .catch(function (e) {
              if (status) status.textContent = "Error: " + e.message;
            });
        });
      });
    });
  }

  // console.DETAIL.9 — the phase sections are a single-open accordion: all start
  // collapsed, and on entry only the first phase that is not complete is expanded.
  // console.DETAIL.11 — clicking a phase in the timeline opens that one and closes the rest.
  function markActivePhase(scope, name) {
    Array.prototype.forEach.call(scope.querySelectorAll(".phase-step"), function (step) {
      step.classList.toggle("active", step.getAttribute("data-phase") === name);
    });
  }

  function scrollPhaseIntoView(section) {
    var pane = section.closest ? section.closest(".pane-detail") : null;
    if (!pane) {
      section.scrollIntoView({ block: "start" });
      return;
    }
    var track = document.querySelector(".phase-track-wrap");
    var offset = track ? track.getBoundingClientRect().height : 0;
    var top =
      section.getBoundingClientRect().top -
      pane.getBoundingClientRect().top +
      pane.scrollTop -
      offset -
      8;
    pane.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
  }

  function initAccordions(root) {
    var wrap = root.querySelector(".phase-sections");
    if (!wrap || wrap.dataset.accordionsWired) return;
    wrap.dataset.accordionsWired = "1";

    var sections = Array.prototype.slice.call(wrap.querySelectorAll(".phase-section"));

    // One open at a time — this covers summary clicks as well as timeline clicks.
    sections.forEach(function (section) {
      section.addEventListener("toggle", function () {
        if (!section.open) return;
        sections.forEach(function (other) {
          if (other !== section) other.open = false;
        });
        markActivePhase(root, section.getAttribute("data-phase"));
      });
    });

    // On entry: collapse everything, then open only the first incomplete phase.
    var firstOpen = null;
    sections.forEach(function (section) {
      section.open = false;
      if (!firstOpen && !section.classList.contains("state-done")) firstOpen = section;
    });
    if (firstOpen) {
      firstOpen.open = true;
      markActivePhase(root, firstOpen.getAttribute("data-phase"));
    } else {
      markActivePhase(root, null);
    }
  }

  function initPhaseJump(root) {
    var wrap = root.querySelector(".phase-sections");
    var track = root.querySelector(".phase-track");
    if (!wrap || !track || wrap.dataset.jumpWired) return;
    wrap.dataset.jumpWired = "1";

    Array.prototype.forEach.call(track.querySelectorAll(".phase-jump"), function (btn) {
      btn.addEventListener("click", function () {
        var name = btn.getAttribute("data-phase");
        var target = null;
        Array.prototype.forEach.call(wrap.querySelectorAll(".phase-section"), function (section) {
          var match = section.getAttribute("data-phase") === name;
          section.open = match;
          if (match) target = section;
        });
        markActivePhase(root, name);
        if (target) scrollPhaseIntoView(target);
      });
    });
  }

  function initDetail(root) {
    initSpecEditor(root);
    initGates(root);
    initAccordions(root);
    initPhaseJump(root);
  }

  function loadDetail(id, push) {
    if (!id || !detailBody) return;
    currentId = id;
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
        var empty = document.getElementById("detail-empty");
        if (empty) empty.hidden = true;
        detailBody.scrollTop = 0;
        markActive(id);
        initDetail(detailBody);
        if (push) {
          history.pushState({ feature: id }, "", "/features?feature=" + encodeURIComponent(id));
        }
      })
      .catch(function () {
        detailBody.innerHTML = '<p class="empty">Could not load that feature.</p>';
        detailBody.hidden = false;
      });
  }

  function markActive(id) {
    Array.prototype.forEach.call(document.querySelectorAll(".feature-link"), function (link) {
      link.classList.toggle("active", link.dataset.featureId === id);
    });
  }

  var split = document.getElementById("split");
  if (!split) {
    // Standalone /features/<id> page: the detail is server-rendered; just wire it.
    initDetail(document);
    return;
  }

  var left = document.getElementById("pane-left");
  var splitter = document.getElementById("splitter");
  var detailEmpty = document.getElementById("detail-empty");
  var collapseBtn = document.getElementById("collapse-left");
  var expandBtn = document.getElementById("expand-left");

  Array.prototype.forEach.call(split.querySelectorAll(".feature-link"), function (link) {
    link.addEventListener("click", function (event) {
      event.preventDefault();
      loadDetail(link.dataset.featureId, true);
    });
  });

  window.addEventListener("popstate", function () {
    var id = new URLSearchParams(window.location.search).get("feature");
    if (id) loadDetail(id, false);
    else if (detailBody && detailEmpty) {
      detailBody.hidden = true;
      detailBody.innerHTML = "";
      detailEmpty.hidden = false;
      currentId = null;
      markActive(null);
    }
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
