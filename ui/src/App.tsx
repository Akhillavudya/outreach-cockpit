import { Navigate, Route, Routes } from "react-router-dom";
import { Shell } from "@/components/Shell";
import { Dashboard } from "@/pages/Dashboard";
import { Generate } from "@/pages/Generate";
import { Leads } from "@/pages/Leads";
import { Replies } from "@/pages/Replies";
import { Send } from "@/pages/Send";

export function App() {
  return (
    <Routes>
      <Route element={<Shell />}>
        <Route index element={<Dashboard />} />
        <Route path="generate" element={<Generate />} />
        {/* :city lands in phase C; the route exists now so a link from a
            finished run has somewhere to point. */}
        <Route path="leads" element={<Leads />} />
        <Route path="leads/:city" element={<Leads />} />
        <Route path="send" element={<Send />} />
        <Route path="replies" element={<Replies />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
