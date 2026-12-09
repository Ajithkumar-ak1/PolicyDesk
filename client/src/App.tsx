import { Navigate, Route, Routes } from 'react-router-dom'
import { AppShell, Can, RequireAuth } from './components/AppShell'
import HomePage from './pages/HomePage'
import LoginPage from './pages/LoginPage'
import HealthPage from './pages/HealthPage'
import ChatPage from './pages/ChatPage'
import MyQuestionsPage from './pages/MyQuestionsPage'
import AccountPage from './pages/AccountPage'
import AdminDocumentsPage from './pages/AdminDocumentsPage'
import AdminTicketsPage from './pages/AdminTicketsPage'
import AdminDashboardPage from './pages/AdminDashboardPage'
import AdminAccessPage from './pages/AdminAccessPage'

const guard = (perms: string[], el: React.ReactNode) => <Can perms={perms}>{el}</Can>

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<HomePage />} />
      <Route path="/home" element={<Navigate to="/" replace />} />
      <Route path="/login" element={<LoginPage />} />
      <Route path="/health" element={<HealthPage />} />
      <Route element={<RequireAuth />}>
        <Route element={<AppShell />}>
          <Route path="/chat" element={guard(['chat:ask'], <ChatPage />)} />
          <Route path="/my-questions" element={guard(['queries:read_own'], <MyQuestionsPage />)} />
          <Route path="/account" element={guard(['account:manage_own'], <AccountPage />)} />
          <Route path="/admin" element={guard(['documents:write'], <AdminDocumentsPage />)} />
          <Route path="/admin/tickets" element={guard(['tickets:read'], <AdminTicketsPage />)} />
          <Route path="/admin/dashboard" element={guard(['admin:stats'], <AdminDashboardPage />)} />
          <Route path="/admin/access" element={guard(['users:read', 'roles:read', 'audit:read'], <AdminAccessPage />)} />
        </Route>
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
