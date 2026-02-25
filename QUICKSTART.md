# Quick Start Guide

## Getting Started with Your Full-Stack React + Vite App

### Prerequisites
- Node.js (v18 or higher recommended)
- npm (comes with Node.js)

### Installation

1. **Install dependencies:**
   ```bash
   npm install
   ```

### Running the Application

#### Option 1: Frontend Only (Recommended for development)

Start the Vite dev server:
```bash
npm run dev
```

Visit `http://localhost:3000` in your browser.

#### Option 2: Full Stack (Frontend + Backend)

**Terminal 1 - Frontend:**
```bash
npm run dev
```

**Terminal 2 - Backend:**
```bash
npm run server
```

- Frontend: `http://localhost:3000`
- Backend API: `http://localhost:5000/api`

### Testing the Application

1. **Test the login form:**
   - Enter an email (e.g., `user@example.com`)
   - Enter a password
   - Click "Connexion" button
   - The form validates input client-side

2. **Test API connection (when backend is running):**
   - Open browser console (F12)
   - Make a test API call:
   ```javascript
   fetch('/api/health').then(r => r.json()).then(console.log)
   ```

### Project Structure Overview

```
roads/
├── src/                    # Frontend React code
│   ├── components/         # React components
│   ├── services/          # API services
│   ├── App.tsx            # Main app
│   ├── main.tsx           # Entry point
│   └── index.css          # Global styles
├── server/                # Backend Express code
│   └── index.js          # API server
├── public/               # Static assets
└── package.json          # Dependencies
```

### Next Steps

1. **Customize the backend:**
   - Edit `server/index.js`
   - Add database connections
   - Implement real authentication

2. **Connect frontend to backend:**
   - Uncomment the API call in `LoginPage.tsx`
   - Use the `api` service from `src/services/api.ts`

3. **Add new features:**
   - Create new components in `src/components/`
   - Add new API endpoints in `server/index.js`
   - Update routes as needed

### Common Commands

```bash
# Development
npm run dev          # Start frontend dev server
npm run server       # Start backend server

# Production
npm run build        # Build for production
npm run preview      # Preview production build

# Code quality
npm run lint         # Run ESLint
```

### Troubleshooting

**Port already in use:**
- Frontend: Change port in `vite.config.ts`
- Backend: Change PORT in `server/index.js` or set PORT env variable

**Dependencies issues:**
```bash
rm -rf node_modules package-lock.json
npm install
```

**TypeScript errors:**
```bash
npx tsc --noEmit
```

### Learn More

- [Vite Documentation](https://vitejs.dev/)
- [React Documentation](https://react.dev/)
- [Express.js Documentation](https://expressjs.com/)
- [TypeScript Documentation](https://www.typescriptlang.org/)

---

Happy coding! 🚀
