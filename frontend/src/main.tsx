import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import AdminApp from "./Admin";
import OpenInvitePage from "./OpenInvite";
import "./styles.css";
import "./admin.css";

const path = window.location.pathname.replace(/\/+$/, "");
const invite = new URLSearchParams(window.location.search).get("invite");
if (path === "/admin" || path === "/open") {
  const Page = path === "/admin" ? AdminApp : OpenInvitePage;
  createRoot(document.getElementById("root")!).render(
    <StrictMode><Page /></StrictMode>,
  );
} else if (!path && invite !== null) {
  window.location.replace(`/open?invite=${encodeURIComponent(invite)}`);
} else {
  window.location.replace("https://quenya.co.uk/");
}
