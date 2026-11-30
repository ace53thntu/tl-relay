document.addEventListener("click", function (event) {
  var button = event.target.closest(".copy");
  if (!button) return;
  var block = button.parentElement.querySelector("pre");
  if (!block || !navigator.clipboard) return;
  navigator.clipboard.writeText(block.textContent).then(function () {
    var label = button.textContent;
    button.textContent = "Copied";
    setTimeout(function () { button.textContent = label; }, 1500);
  });
});

document.addEventListener("click", function (event) {
  var button = event.target.closest(".copy-prompt");
  if (!button) return;
  var template = button.nextElementSibling;
  if (!template || !navigator.clipboard) return;
  navigator.clipboard.writeText(template.content.textContent).then(function () {
    var label = button.textContent;
    button.textContent = "Copied";
    setTimeout(function () { button.textContent = label; }, 1500);
  });
});

(function () {
  var root = document.documentElement;
  if (!root.hasAttribute("data-lang")) return;
  var buttons = document.querySelectorAll("[data-set-lang]");
  Array.prototype.forEach.call(buttons, function (b) {
    var code = b.getAttribute("data-set-lang");
    try {
      var name = new Intl.DisplayNames([code], { type: "language" }).of(code);
      b.textContent = name.charAt(0).toLocaleUpperCase(code) + name.slice(1);
    } catch (e) {}
  });
  function apply(code) {
    root.setAttribute("data-lang", code);
    root.setAttribute("lang", code);
    Array.prototype.forEach.call(buttons, function (b) {
      b.setAttribute("aria-pressed", String(b.getAttribute("data-set-lang") === code));
    });
    var h1 = document.querySelector("main h1");
    var shown = h1 && (h1.querySelector('span[data-lang="' + code + '"]') || h1);
    if (shown) document.title = shown.textContent.trim();
  }
  var saved = null;
  try { saved = localStorage.getItem("plan-lang"); } catch (e) {}
  var valid = Array.prototype.some.call(buttons, function (b) {
    return b.getAttribute("data-set-lang") === saved;
  });
  apply(valid ? saved : "en");
  document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-set-lang]");
    if (!button) return;
    var code = button.getAttribute("data-set-lang");
    apply(code);
    try { localStorage.setItem("plan-lang", code); } catch (e) {}
  });
})();
