import "./styles.css";
import "./Paper.css";
import { StrictMode } from "react";
import { createRoot, hydrateRoot } from "react-dom/client";
import { Landing } from "./Landing";
import { Privacy } from "./Privacy";

const root = document.getElementById("root")!;
const preview = new URLSearchParams(location.search).get("preview");

async function render() {
  const privacy = root.dataset.page === "privacy";
  const experiment = privacy ? null
    : preview === "southbank" ? (await import("./Southbank")).Southbank
    : preview === "basement" ? (await import("./Basement")).Basement
    : preview === "archive" ? (await import("./Archive")).Archive
    : null;
  const Site = experiment ?? (privacy ? Privacy : Landing);
  const app = <StrictMode><Site /></StrictMode>;
  if (!experiment && root.firstElementChild) hydrateRoot(root, app);
  else createRoot(root).render(app);
}
void render();
