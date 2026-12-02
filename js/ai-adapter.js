(function (root) {
  "use strict";

  root.MirsadAI = {
    isConfigured: false,
    async explain() {
      throw new Error("خدمة الذكاء الاصطناعي غير موصولة في هذا النموذج الأولي.");
    }
  };
}(typeof window !== "undefined" ? window : globalThis));
