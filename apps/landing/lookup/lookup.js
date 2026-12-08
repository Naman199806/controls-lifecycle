/*
 * Free part lookup (brief 80). Calls GET {api}/public/parts/lookup?q=... and renders the result with DOM
 * methods only (textContent, never HTML strings). The API base comes from <meta name="racklore-api">.
 * States: idle, loading, found, not-found (shows the notify form), rate-limited, error.
 */
(function () {
  "use strict";

  var API_PATH = "/public/parts/lookup";
  var ALLOWED = /^[A-Za-z0-9 ./_+\-]+$/;
  var MAX_LEN = 40;
  var STATUS = {
    active: "Active",
    active_mature: "Active Mature",
    end_of_life: "End of Life",
    discontinued: "Discontinued",
    unknown: "Unknown"
  };
  var VERDICT = {
    compatible: "Compatible by rule",
    not_compatible: "Not compatible by rule",
    needs_review: "Needs review"
  };
  var LINK_KIND = {
    drop_in: "Listed by the vendor as a drop-in successor",
    needs_program_change: "Successor, needs a program change",
    needs_rewire: "Successor, needs rewiring",
    needs_migration: "Successor, needs a migration"
  };

  var meta = document.querySelector('meta[name="racklore-api"]');
  var apiBase = meta ? meta.getAttribute("content").replace(/\/+$/, "") : "";
  var form = document.getElementById("lookup-form");
  var input = document.getElementById("q");
  var results = document.getElementById("results");
  var notify = document.getElementById("notify");
  var notifyPart = document.getElementById("notify-part");
  var notifyCompany = document.getElementById("notify-company");
  var baseTitle = document.title;
  var current = 0;

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function link(href, text) {
    var a = el("a", "lk-link", text);
    if (/^https?:\/\//i.test(href)) {
      a.href = href;
      a.rel = "noopener nofollow";
      a.target = "_blank";
    }
    return a;
  }

  function pill(status) {
    var key = STATUS[status] ? status : "unknown";
    var p = el("span", "lk-pill st-" + key);
    p.appendChild(el("span", "lk-dot"));
    p.appendChild(document.createTextNode(STATUS[key]));
    return p;
  }

  function catalogLabel(item) {
    return item.series ? item.catalog_number + "/" + item.series : item.catalog_number;
  }

  function show(nodes, state) {
    results.textContent = "";
    results.setAttribute("data-state", state);
    results.setAttribute("aria-busy", state === "loading" ? "true" : "false");
    nodes.forEach(function (n) { results.appendChild(n); });
  }

  function message(cls, title, body) {
    var box = el("div", "lk-msg " + cls);
    box.appendChild(el("p", "lk-msg-title", title));
    if (body) box.appendChild(el("p", null, body));
    return box;
  }

  function loading() {
    var card = el("div", "lk-card lk-skeleton");
    card.setAttribute("aria-label", "Loading");
    for (var i = 0; i < 4; i++) card.appendChild(el("div", "lk-skel-line"));
    show([card], "loading");
  }

  function fact(dl, term, value) {
    var row = el("div");
    row.appendChild(el("dt", null, term));
    row.appendChild(el("dd", "tabular", value || "Not published"));
    dl.appendChild(row);
  }

  function verdictBlock(v) {
    var box = el("div", "lk-verdict v-" + v.result);
    var head = el("p", "lk-verdict-head");
    head.appendChild(el("span", "lk-trust", v.label || "Rule verdict"));
    head.appendChild(el("strong", null, VERDICT[v.result] || "Needs review"));
    box.appendChild(head);
    if (v.reasons && v.reasons.length) {
      var ul = el("ul", "lk-reasons");
      v.reasons.forEach(function (r) { ul.appendChild(el("li", null, r)); });
      box.appendChild(ul);
    }
    (v.citations || []).forEach(function (c) {
      var cite = el("p", "lk-cite");
      cite.appendChild(el("span", null, "Rule " + c.rule_id + ": "));
      cite.appendChild(link(c.source_url, c.synthetic ? "Source (example data)" : "Source"));
      box.appendChild(cite);
      if (c.quote) box.appendChild(el("blockquote", "lk-quote", c.quote));
    });
    return box;
  }

  function replacementItem(r) {
    var li = el("li", "lk-rep");
    var head = el("div", "lk-rep-head");
    head.appendChild(el("span", "mono lk-cat", catalogLabel(r)));
    if (r.status) head.appendChild(pill(r.status));
    li.appendChild(head);
    var how = el("p", "lk-muted");
    how.appendChild(document.createTextNode((LINK_KIND[r.link.kind] || "Documented successor") + ". "));
    how.appendChild(link(r.link.source_url, "Source"));
    li.appendChild(how);
    li.appendChild(verdictBlock(r.verdict));
    return li;
  }

  function partCard(p) {
    var card = el("article", "lk-card");
    var head = el("div", "lk-card-head");
    var name = el("div");
    name.appendChild(el("h2", "mono lk-cat", catalogLabel(p)));
    name.appendChild(el("p", "lk-muted", p.manufacturer + (p.description ? " · " + p.description : "")));
    head.appendChild(name);
    head.appendChild(pill(p.status));
    card.appendChild(head);

    var dl = el("dl", "lk-facts");
    fact(dl, "Last time buy", p.last_time_buy);
    fact(dl, "End of service", p.end_of_service);
    fact(dl, "Last checked", p.last_checked);
    card.appendChild(dl);

    var src = el("div", "lk-source");
    src.appendChild(el("span", "lk-label", "Cited source"));
    src.appendChild(link(p.source.url, p.source.url));
    if (p.source.quote) src.appendChild(el("blockquote", "lk-quote", p.source.quote));
    card.appendChild(src);

    var reps = el("section", "lk-reps");
    reps.appendChild(el("h3", null, "Replacements"));
    if (p.replacements && p.replacements.length) {
      var ul = el("ul");
      p.replacements.forEach(function (r) { ul.appendChild(replacementItem(r)); });
      reps.appendChild(ul);
    } else {
      reps.appendChild(el("p", "lk-muted", "No documented replacement in our catalog yet."));
    }
    card.appendChild(reps);
    return card;
  }

  function setNotify(part) {
    notify.hidden = !part;
    if (part) {
      notifyPart.textContent = part;
      notifyCompany.value = "Part lookup: " + part;
    }
  }

  function render(data) {
    if (data.found) {
      setNotify(null);
      document.title = data.query + " lifecycle status | Racklore";
      show(data.results.map(partCard), "found");
    } else {
      document.title = data.query + " not in catalog yet | Racklore";
      show([message("not-found", "No confirmed lifecycle fact for " + data.query + " yet",
        "Nothing is shown until a person has confirmed it against a cited source.")], "not-found");
      setNotify(data.query);
    }
  }

  function lookup(raw) {
    var q = raw.trim();
    if (!q || q.length > MAX_LEN || !ALLOWED.test(q)) {
      setNotify(null);
      show([message("error", "Check the catalog number",
        "Use up to " + MAX_LEN + " letters, digits, spaces and - / . _ +")], "error");
      return;
    }
    if (!apiBase) {
      show([message("error", "Lookup is not available right now", "Please try again later.")], "error");
      return;
    }
    var ticket = ++current;
    loading();
    fetch(apiBase + API_PATH + "?q=" + encodeURIComponent(q), { method: "GET", credentials: "omit", mode: "cors" })
      .then(function (res) {
        if (ticket !== current) return null;
        if (res.status === 429) {
          var wait = parseInt(res.headers.get("Retry-After") || "60", 10);
          setNotify(null);
          show([message("rate-limited", "Too many lookups",
            "Please wait about " + wait + " seconds and try again.")], "rate-limited");
          return null;
        }
        return res.json().then(function (body) {
          if (ticket !== current) return;
          if (!res.ok) {
            var rid = body && body.error ? body.error.request_id : null;
            var msg = body && body.error ? body.error.message : "The lookup failed.";
            setNotify(null);
            show([message("error", "The lookup failed", msg + (rid ? " Request ID: " + rid : ""))], "error");
            return;
          }
          render(body);
        });
      })
      .catch(function () {
        if (ticket !== current) return;
        setNotify(null);
        show([message("error", "Could not reach the lookup service", "Check your connection and try again.")], "error");
      });
  }

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var q = input.value.trim();
    var url = new URL(window.location.href);
    url.searchParams.set("q", q);
    window.history.replaceState(null, "", url.toString());
    document.title = baseTitle;
    lookup(q);
  });

  var initial = new URLSearchParams(window.location.search).get("q");
  if (initial) {
    input.value = initial.slice(0, MAX_LEN);
    lookup(initial);
  }
})();
