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
