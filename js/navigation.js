(function () {
  "use strict";

  const navigation = document.querySelector(".primary-nav");
  const menuToggle = document.querySelector(".menu-toggle");

  if (!navigation || !menuToggle) return;

  const menuOpenLabel = "إغلاق القائمة";
  const menuClosedLabel = "فتح القائمة";

  function setMenuOpen(isOpen) {
    navigation.classList.toggle("is-open", isOpen);
    menuToggle.setAttribute("aria-expanded", String(isOpen));
    menuToggle.setAttribute("aria-label", isOpen ? menuOpenLabel : menuClosedLabel);
  }

  setMenuOpen(false);
  document.querySelectorAll(".primary-nav a").forEach(function (link) {
    link.addEventListener("click", function () {
      setMenuOpen(false);
    });
  });

  menuToggle.addEventListener("click", function (event) {
    const expanded = event.currentTarget.getAttribute("aria-expanded") === "true";
    setMenuOpen(!expanded);
  });
}());
