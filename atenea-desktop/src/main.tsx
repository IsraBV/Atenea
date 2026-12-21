import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import { TopDockView } from "./components/dock/TopDockView";
import "./styles/spatial-glass.css";

const isDockWindow = new URLSearchParams(window.location.search).get("view") === "dock";
if (isDockWindow) {
  document.documentElement.classList.add("is-dock");
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    {isDockWindow ? <TopDockView /> : <App />}
  </React.StrictMode>
);
