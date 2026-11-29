document.addEventListener("relay:theme", function () {
    document.getElementById("appearance-status").textContent = "Saved.";
});
document.addEventListener("relay:theme-save-failed", function () {
    document.getElementById("appearance-status").textContent = "Couldn't save to your account. It still applies on this device.";
});
