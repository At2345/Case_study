import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App.jsx";
import PublicReturnPortal from "./pages/PublicReturnPortal.jsx";
import "./index.css";

// Customers open /portal/returns/<token> without logging in; everything else is the Trading Hub.
const portal = window.location.pathname.match(/^\/portal\/returns\/([A-Za-z0-9_-]+)\/?$/);

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    {portal ? <PublicReturnPortal token={portal[1]} /> : <App />}
  </React.StrictMode>
);
