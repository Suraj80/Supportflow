import React from "react";
import ReactDOM from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import App from "./App";
import { AuthProvider } from "./AuthProvider";
import ChatPage from "./ChatPage";
import "./styles.css";

const queryClient = new QueryClient();

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      {window.location.pathname.startsWith("/chat/") ? (
        <ChatPage />
      ) : (
        <AuthProvider><App /></AuthProvider>
      )}
    </QueryClientProvider>
  </React.StrictMode>,
);
