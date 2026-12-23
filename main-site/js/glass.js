// What is liquid glass here: the header, the search suggestions, the dialogs
// and the detail sheet. The search box, filters and cards stay plain.

import { startGlass } from "./glass-page.js";

startGlass({
  lens: [".app-header", ".search-suggestions", ".modal", "#detail-sheet"],
});
