import "./styles.css";
import { StrictMode } from "react";
import { createRoot, hydrateRoot } from "react-dom/client";
import { Landing } from "./Landing";
import { Privacy } from "./Privacy";

const root = document.getElementById("root")!;
const page = root.dataset.page === "privacy" ? <Privacy /> : <Landing />;
const app = <StrictMode>{page}</StrictMode>;
if (root.firstElementChild) hydrateRoot(root, app);
else createRoot(root).render(app);
