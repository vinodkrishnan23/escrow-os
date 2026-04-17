import { Navigate, Route, Routes } from "react-router-dom";
import Header from "./components/Header.jsx";
import Login from "./pages/Login.jsx";
import DealList from "./pages/DealList.jsx";
import DealOverview from "./pages/DealOverview.jsx";
import ExtractionReview from "./pages/ExtractionReview.jsx";
import Accounts from "./pages/Accounts.jsx";
import Chat from "./pages/Chat.jsx";
import Requests from "./pages/Requests.jsx";
import Compliance from "./pages/Compliance.jsx";
import Audit from "./pages/Audit.jsx";

function PrivateRoute({ children }) {
  const t = localStorage.getItem("access_token");
  if (!t) return <Navigate to="/login" replace />;
  return children;
}

export default function App() {
  return (
    <div className="app-shell">
      <Header />
      <main className="app-main">
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route
            path="/deals"
            element={
              <PrivateRoute>
                <DealList />
              </PrivateRoute>
            }
          />
          <Route
            path="/deals/:dealId/overview"
            element={
              <PrivateRoute>
                <DealOverview />
              </PrivateRoute>
            }
          />
          <Route
            path="/deals/:dealId/extraction"
            element={
              <PrivateRoute>
                <ExtractionReview />
              </PrivateRoute>
            }
          />
          <Route
            path="/deals/:dealId/accounts"
            element={
              <PrivateRoute>
                <Accounts />
              </PrivateRoute>
            }
          />
          <Route
            path="/deals/:dealId/requests"
            element={
              <PrivateRoute>
                <Requests />
              </PrivateRoute>
            }
          />
          <Route
            path="/deals/:dealId/compliance"
            element={
              <PrivateRoute>
                <Compliance />
              </PrivateRoute>
            }
          />
          <Route
            path="/deals/:dealId/chat"
            element={
              <PrivateRoute>
                <Chat />
              </PrivateRoute>
            }
          />
          <Route
            path="/deals/:dealId/audit"
            element={
              <PrivateRoute>
                <Audit />
              </PrivateRoute>
            }
          />
          <Route path="/" element={<Navigate to="/deals" replace />} />
        </Routes>
      </main>
    </div>
  );
}
