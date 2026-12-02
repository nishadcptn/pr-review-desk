import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App, { applySavedTheme } from "./App";
import { ToastProvider } from "./components/ui";
import { SessionProvider } from "./session";
import Login from "./pages/Login";
import "@fontsource-variable/geist";
import "@fontsource-variable/geist-mono";
import "./index.css";

applySavedTheme();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <ToastProvider>
        <SessionProvider signedOut={(config) => <Login config={config} />}>
          <App />
        </SessionProvider>
      </ToastProvider>
    </BrowserRouter>
  </StrictMode>,
);
