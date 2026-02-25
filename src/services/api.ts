/**
 * API Service
 * 
 * This file contains all API calls to the backend server.
 * Update the BASE_URL if your backend runs on a different port.
 */

const BASE_URL = '/api'; // Uses Vite proxy in development

interface LoginRequest {
    userName: string;
    password: string;
    keepMeSignedIn: boolean;
}

interface LoginResponse {
    success: boolean;
    message: string;
    token?: string;
    user?: {
        email: string;
        name: string;
    };
}

interface HealthResponse {
    status: string;
    message: string;
}

/**
 * Check if the backend server is running
 */
export const checkHealth = async (): Promise<HealthResponse> => {
    try {
        const response = await fetch(`${BASE_URL}/health`);
        if (!response.ok) {
            throw new Error('Server health check failed');
        }
        return await response.json();
    } catch (error) {
        console.error('Health check error:', error);
        throw error;
    }
};

/**
 * Attempt to log in with the provided credentials
 */
export const login = async (data: LoginRequest): Promise<LoginResponse> => {
    try {
        const response = await fetch(`${BASE_URL}/login`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
            },
            body: JSON.stringify(data),
        });

        const result = await response.json();

        if (!response.ok) {
            throw new Error(result.message || 'Login failed');
        }

        return result;
    } catch (error) {
        console.error('Login error:', error);
        throw error;
    }
};

// Export all API functions
export const api = {
    checkHealth,
    login,
};

export default api;
