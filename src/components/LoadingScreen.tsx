import { useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import './LoadingScreen.css';

interface LoadingScreenProps {
    duration?: number;
}

const LoadingScreen = ({ duration = 8000 }: LoadingScreenProps) => {
    const navigate = useNavigate();

    useEffect(() => {
        const timer = setTimeout(() => {
            navigate('/verification');
        }, duration);

        return () => clearTimeout(timer);
    }, [navigate, duration]);

    return (
        <div className="loading-screen">
            <div className="loading-container">
                <div className="loading-spinner"></div>
                <h2 className="loading-text">Authenticating your credentials...</h2>
                <p className="loading-subtext">Please wait while we verify your information</p>
                <div className="loading-bar">
                    <div className="loading-progress"></div>
                </div>
            </div>
        </div>
    );
};

export default LoadingScreen;
