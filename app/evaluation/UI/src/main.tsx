import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router";

import "./index.css";
import Layout, { LatestRun } from "./pages/Layout";
import JobPage from "./pages/JobPage";
import NewEvaluationPage from "./pages/NewEvaluationPage";
import RunPage from "./pages/RunPage";

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Routes>
          <Route element={<Layout />}>
            <Route index element={<LatestRun />} />
            <Route path="new" element={<NewEvaluationPage />} />
            <Route path="jobs/:jobId" element={<JobPage />} />
            <Route path="runs/:runId" element={<RunPage />} />
            <Route path="runs/:runId/:tab" element={<RunPage />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
