// Apply the theme saved on this device before first paint (loaded
// synchronously in <head>, so it runs before the page renders).
(function () {
    var root = document.documentElement;
    if (root.dataset.themeSource === "server") return;
    var allowed = {
        palette: ["graphite", "midnight", "slate", "plum", "moss", "paper"],
        mode: ["light", "dark", "system"],
        density: ["compact", "comfortable"]
    };
    try {
        Object.keys(allowed).forEach(function (axis) {
            var value = localStorage.getItem("relay." + axis);
            if (value && allowed[axis].indexOf(value) !== -1) root.dataset[axis] = value;
        });
    } catch (e) {}
})();
