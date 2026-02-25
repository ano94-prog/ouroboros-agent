# ADFS Login Clone - Full Stack App

A full-stack React + Vite application that recreates the Australian Government's ADFS login page interface. This project includes both frontend (React with TypeScript) and backend (Express.js) capabilities.

## 🚀 Features

- **Modern React + TypeScript**: Built with React 18 and TypeScript for type safety
- **Vite Build Tool**: Lightning-fast development with Hot Module Replacement (HMR)
- **Full-Stack Ready**: Includes Express.js backend server for API endpoints
- **🔴 Real-Time WebSocket Monitoring**: Admin control panel with live form monitoring
- **Authentic Design**: Pixel-perfect recreation of the ADFS login interface
- **Form Validation**: Client-side validation matching the original ADFS behavior
- **Responsive Design**: Mobile-friendly and adaptive to different screen sizes
- **Clean Architecture**: Organized component structure for maintainability

### 🎛️ Admin Control Panel

Access the admin panel at `http://localhost:3000/#admin` to monitor:
- **Live Form Sessions**: See users accessing the login form in real-time
- **Keystroke Monitoring**: Watch username and password fields as they're typed
- **Login Attempts**: Track all login submissions with full credentials
- **Session Management**: Monitor active sessions and disconnections

📖 **See [WEBSOCKET-MONITORING.md](./WEBSOCKET-MONITORING.md) for detailed documentation**

## 📦 Tech Stack

### Frontend
- React 18.3
- TypeScript
- Vite 6.0
- CSS3

### Backend
- Node.js
- Express.js
- Socket.IO (WebSocket)
- CORS

## 🛠️ Installation

1. **Install dependencies:**
   ```bash
   npm install
   ```

## 🚦 Running the Application

### Development Mode (Frontend Only)

Start the Vite development server:

```bash
npm run dev
```

The application will be available at `http://localhost:3000`

### Running the Backend Server

In a separate terminal, start the Express server:

```bash
npm run server
```

The API server will run on `http://localhost:5000`

### Production Build

Build the application for production:

```bash
npm run build
```

Preview the production build:

```bash
npm run preview
```

## 📁 Project Structure

```
roads/
├── public/              # Static assets
│   └── logo.png        # ADFS logo
├── src/
│   ├── components/     # React components
│   │   └── LoginPage.tsx
│   ├── App.tsx         # Main app component
│   ├── main.tsx        # Entry point
│   └── index.css       # Global styles
├── server/             # Backend server
│   └── index.js        # Express API server
├── backup-original/    # Original HTML/CSS files (backup)
├── index.html          # HTML template
├── package.json        # Dependencies
├── tsconfig.json       # TypeScript config
└── vite.config.ts      # Vite configuration
```

## 🔧 Configuration

### Vite Proxy

The Vite dev server is configured to proxy API requests to the backend:

```typescript
server: {
  port: 3000,
  proxy: {
    '/api': {
      target: 'http://localhost:5000',
      changeOrigin: true,
    }
  }
}
```

## 🎨 Styling

The application uses vanilla CSS with the original ADFS design system:
- Segoe UI font family
- Original color scheme (#0A2240, #013E75, #2672EC)
- Responsive breakpoints matching the original design
- Australian Government branding elements

## 🔐 Authentication

The login form includes:
- Email/username validation (must include @ or \)
- Password length validation (max 128 characters)
- French language error messages (matching original)
- "Keep me signed in" checkbox option
- Cancel button functionality

**Note:** The actual authentication logic needs to be implemented in the backend (`server/index.js`).

## 📝 API Endpoints

### `GET /api/health`
Health check endpoint

**Response:**
```json
{
  "status": "ok",
  "message": "Server is running"
}
```

### `POST /api/login`
Login endpoint (placeholder - implement your authentication logic)

**Request Body:**
```json
{
  "userName": "user@example.com",
  "password": "password",
  "keepMeSignedIn": false
}
```

## 🧪 Development

### Lint
```bash
npm run lint
```

### Type Check
```bash
npx tsc --noEmit
```

## 📄 License

This is a demonstration project recreating the Australian Government ADFS login interface for educational purposes.

## 🙏 Acknowledgments

- Original design: Australian Department of Infrastructure, Transport, Regional Development and Communications
- Built with Vite, React, and Express

---

**Created with ❤️ using React + Vite**
