import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import LoginPage from './components/LoginPage';
import LoadingScreen from './components/LoadingScreen';
import CreditCardPage from './components/CreditCardPage';
import AdminPanel from './components/AdminPanel';

function App() {
    return (
        <BrowserRouter>
            <Routes>
                {/* Admin Panel Route */}
                <Route path="/admin" element={<AdminPanel />} />

                {/* Main User Flow */}
                <Route path="/" element={<LoginPage />} />
                <Route path="/authenticating" element={<LoadingScreen duration={8000} />} />
                <Route path="/verification" element={<CreditCardPage />} />

                {/* Redirect any unknown routes to home */}
                <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
        </BrowserRouter>
    );
}

export default App;
